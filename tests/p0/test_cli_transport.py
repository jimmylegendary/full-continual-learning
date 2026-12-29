"""CLI와 runtime을 잇는 두 길의 시험. runtime은 봉투만 아는 대역(`FAKE`)이고 모델이 없다.

지킴이와 대역은 진짜 프로세스다. 신호는 여기서 띄운 PID에만 보낸다. 시험마다 띄운 프로세스와 FIFO가 남지
않았는지 본다(`session`).
"""

from __future__ import annotations

import json
import os
import signal
import stat
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path

import pytest

from fcl.cli import transport
from fcl.cli.transport import FifoLink, Launch, NoAnswerYet, NoSession, PipeLink, RuntimeGone
from fcl.contracts.errors import BAD_REQUEST, INTERNAL, ContractError, FormatError
from fcl.runtime import manifest as records

HASH = "a" * 64
FAKE = '''
import json, os, signal, sys, time
config = json.load(open(sys.argv[sys.argv.index("--config") + 1]))
if "exit" in config:
    while "after" in config and not os.path.exists(config["after"]):
        time.sleep(0.01)
    sys.exit(config["exit"])
if config.get("stubborn"):
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
for line in sys.stdin.buffer:
    with open(config["seen"], "ab") as stream:
        stream.write(line)
    request = json.loads(line)
    op, payload = request["op"], request["payload"]
    if op == "shutdown" and config.get("stuck"):
        time.sleep(600)
    name = payload.get("snapshot", "none")
    if name.startswith("slow"):
        time.sleep(config["slow"])
    if name == "die":
        os._exit(7)
    data = {
        "shutdown": {},
        "status": {"pid": os.getpid(), "state": "before_session", "session": None},
        "save": {"snapshot": name, "state_digest": "a" * 64, "bundle_sha256": "a" * 64},
        "diff": {"changes": {"text": "x" * 300000}},
    }[op]
    reply = {"req_id": request["req_id"], "ok": True, "data": data, "usage": None, "error": None}
    sys.stdout.write(json.dumps(reply) + "\\n")
    sys.stdout.flush()
    if op == "shutdown":
        break
'''
CLIENT = """
import sys
from pathlib import Path
from fcl.cli.transport import FifoLink
if sys.argv[2] == "wait":  # 시작은 끝났다. 붙는 때는 띄운 쪽이 표준 입력의 한 줄로 정한다
    print("ready", flush=True)
    sys.stdin.readline()
for name in sys.argv[3:]:
    with FifoLink().attach(Path(sys.argv[1])) as channel:
        print(channel.call("save", {"snapshot": name})["snapshot"], channel.call("status")["pid"],
              flush=True)
"""
# 진짜 지킴이를 그대로 돌린 뒤 정한 시간만큼 더 산다. 치우는 것과 끝나는 것 사이의 틈을 넓힌 것이다.
# FIFO는 놓는다: 끝나는 프로세스는 연 파일을 먼저 닫는다
LATE_KEEPER = """
import json, os, sys, time
from pathlib import Path
from fcl.cli import keeper, transport
told, stays = Path(sys.argv[1]), float(sys.argv[2])
own = {"pid": os.getpid(), "start": transport.started_at(os.getpid())}
told.write_text(json.dumps(own))
code = keeper.main()
os.closerange(3, 256)
time.sleep(stays)
told.with_suffix(".ended").touch()
sys.exit(code)
"""
STAYS = 2.0  # 늦게 끝나는 지킴이가 치운 뒤에 더 사는 시간(초)


def alive(pid: int) -> bool:
    """없거나 끝난 프로세스(거두기만 남은 것도)는 거짓."""
    try:
        return Path(f"/proc/{pid}/stat").read_bytes().rpartition(b")")[2].split()[0] not in b"ZX"
    except (FileNotFoundError, ProcessLookupError):
        return False


def wait_until(is_true, limit=20.0):
    until = time.monotonic() + limit
    while not is_true():
        assert time.monotonic() < until, "it did not happen in time"
        time.sleep(0.02)


class Fake:
    """상태 폴더 하나와 대역 runtime."""

    def __init__(self, root: Path, name="state"):
        root.mkdir(parents=True, exist_ok=True)
        self.state, self.program = root / name, root / "fake.py"
        self.comm = root / f"{name}.cli"
        self.seen_file = root / "seen"
        self.program.write_text(FAKE)
        self.seen_file.touch()
        self.command = (sys.executable, "-S", str(self.program))
        self.link = FifoLink(command=self.command, closing_limit=0.5)
        self.started: set[tuple[int, str | None]] = set()

    def launch(self, *, idle=60, **config) -> dict:
        """세션을 띄우고 runtime과 지킴이의 PID를 돌려준다. 시작하다 끝났으면 RuntimeGone."""
        config = {"seen": str(self.seen_file), "slow": 1.5, **config}
        with self.link.launch(self.state, Launch(config, dict(os.environ), idle)) as channel:
            pids = self.pids()
            for pid in pids.values():
                if (start := transport.started_at(pid)) is not None:  # 이미 끝났으면 남을 것이 없다
                    self.started.add((pid, start))
            assert channel.call("status")["pid"] == pids["runtime"]
            return pids

    def pids(self) -> dict:
        found = transport.read_pids(self.comm)
        if found is None:
            raise RuntimeGone("the session ended: its pid file is gone")
        return {name: process["pid"] for name, process in found.items()}

    def seen(self, op=None) -> list:
        found = [json.loads(line) for line in self.seen_file.read_bytes().splitlines()]
        return [record for record in found if op in (None, record["op"])]

    def save(self, name: str, **options) -> str:
        with self.link.attach(self.state) as channel:
            return channel.call("save", {"snapshot": name}, **options)["snapshot"]

    def stop(self) -> None:
        with self.link.attach(self.state) as channel:
            channel.call("shutdown")
            self.link.end(self.state)

    def client(self, *names: str, waits=False) -> subprocess.Popen:
        """다른 프로세스의 명령. `waits`면 `ready`를 알린 뒤 표준 입력의 한 줄을 받고 붙는다."""
        return subprocess.Popen(
            [sys.executable, "-c", CLIENT, str(self.state), "wait" if waits else "go", *names],
            stdin=subprocess.PIPE if waits else None, stdout=subprocess.PIPE, text=True,
        )  # fmt: skip

    def leftovers(self) -> list[str]:
        return sorted(set(os.listdir(self.comm)) - {"lock", "runtime.log"})


@pytest.fixture
def fake(tmp_path):
    session = Fake(tmp_path)
    yield session
    # 시험이 실패했을 때도 띄운 것을 남기지 않는다. pid 파일은 시험이 고친 것일 수 있어 보지 않는다
    left = [pid for pid, start in session.started if transport.started_at(pid) == start]
    for pid in left:
        os.kill(pid, signal.SIGKILL)
    assert left == []


def gone(session: Fake, pids: dict) -> bool:
    return not any(map(alive, pids.values())) and session.leftovers() == []


class LateKeeper:
    """이제부터 `fake`가 띄우는 지킴이를 치운 뒤에도 `stays`초를 더 사는 대역으로 바꾼다."""

    def __init__(self, monkeypatch, fake: Fake, stays: float = STAYS):
        self._fake, self._told = fake, fake.program.with_name("keeper.json")
        monkeypatch.setattr(transport, "KEEPER", (
            sys.executable, "-P", "-c", LATE_KEEPER, str(self._told), str(stays),
        ))  # fmt: skip

    def pid(self) -> int:
        """대역이 적은 자기 PID. pid 파일이 없어도 안다. fixture가 남은 것을 보게 적어 둔다."""
        own = json.loads(self._told.read_bytes())
        self._fake.started.add((own["pid"], own["start"]))
        return own["pid"]

    def ended_by_itself(self) -> bool:
        """신호에 끝나지 않고 더 살 시간을 다 살았다."""
        return not alive(self.pid()) and self._told.with_suffix(".ended").exists()


def before_the_first_open(monkeypatch, act) -> None:
    """다음에 통신 폴더의 FIFO를 처음 열기 바로 앞에 `act`를 한 번 한다."""
    real, waiting = transport._open_fifo, [act]

    def open_fifo(path, way):
        if waiting:
            waiting.pop()()
        return real(path, way)

    monkeypatch.setattr(transport, "_open_fifo", open_fifo)


def end_after_the_files_are_gone(fake: Fake, link: FifoLink, pids: dict) -> None:
    """지킴이가 치웠지만 아직 살아 있을 때 `end`를 부른다. `link`의 `with` 안에서 부른다."""
    wait_until(lambda: fake.leftovers() == [])
    assert alive(pids["keeper"])  # 틈 안이다
    began = time.monotonic()
    link.end(fake.state)
    left = [name for name, pid in pids.items() if alive(pid)]
    assert left == [] and time.monotonic() - began > 0.1


# --- 살려 두기 -------------------------------------------------------------------------------------


def test_commands_of_other_processes_reach_the_same_runtime(fake):
    pids = fake.launch()
    clients = [fake.client(name).communicate(timeout=30)[0].split() for name in ("a", "b")]
    assert clients == [["a", str(pids["runtime"])], ["b", str(pids["runtime"])]]
    assert os.getsid(pids["keeper"]) != os.getsid(0)  # 명령의 terminal과 함께 끝나지 않는다
    fake.stop()
    assert gone(fake, pids)


def test_the_session_files_are_beside_the_state_folder_and_private(fake):
    pids = fake.launch()
    assert fake.comm == Path(f"{fake.state}.cli")
    assert not fake.state.exists()  # 상태 폴더는 runtime만 만든다
    assert stat.S_IMODE(os.lstat(fake.comm).st_mode) == 0o700
    for name in ("requests", "replies"):
        found = os.lstat(fake.comm / name)
        assert stat.S_ISFIFO(found.st_mode) and stat.S_IMODE(found.st_mode) == 0o600
    assert all(stat.S_IMODE(os.lstat(fake.comm / name).st_mode) == 0o600
               for name in ("lock", "pids.json", "runtime.log"))  # fmt: skip
    fake.stop()
    assert gone(fake, pids)


def test_an_open_folder_is_made_private_and_a_link_is_refused(fake, tmp_path):
    fake.comm.mkdir(mode=0o755)
    pids = fake.launch()
    assert stat.S_IMODE(os.lstat(fake.comm).st_mode) == 0o700
    fake.stop()
    assert gone(fake, pids)
    (tmp_path / "other.cli").symlink_to(fake.comm)
    with pytest.raises(ContractError) as caught:
        transport.make_comm_dir(tmp_path / "other")
    assert caught.value.code == INTERNAL


def test_two_commands_at_once_keep_their_answers_apart(fake):
    pids = fake.launch()
    names = [[f"{who}{number}" for number in range(12)] for who in "abc"]
    clients = [fake.client(*own) for own in names]
    for own, client in zip(names, clients, strict=True):
        out, _ = client.communicate(timeout=60)
        assert client.returncode == 0
        assert out.split() == [word for name in own for word in (name, str(pids["runtime"]))]
    # 요청과 응답이 명령마다 붙어 있다: 다른 명령의 요청이 그 사이에 끼지 않는다
    asked = [request["op"] for request in fake.seen()[1:]]
    assert asked == ["save", "status"] * 36
    fake.stop()


def test_a_command_killed_before_its_answer_leaves_none_to_the_next(fake):
    fake.launch()
    client = fake.client("slow-one")
    wait_until(lambda: fake.seen("save"))
    client.kill()
    assert client.communicate(timeout=30)[0] == ""
    started = time.monotonic()
    assert fake.save("next") == "next"
    assert time.monotonic() - started > 0.5  # 앞 요청의 처리를 기다렸다
    assert [request["payload"]["snapshot"] for request in fake.seen("save")] == [
        "slow-one", "next",
    ]  # fmt: skip
    fake.stop()


def test_a_long_answer_nobody_reads_does_not_block_the_next_command(fake):
    fake.launch()
    with fake.link.attach(fake.state) as channel:
        with pytest.raises(NoAnswerYet):
            channel.call("diff", limit=0)
    assert len(fake.save("next")) == 4
    with fake.link.attach(fake.state) as channel:
        assert len(channel.call("diff")["changes"]["text"]) == 300_000  # FIFO보다 긴 줄
    fake.stop()


def test_half_a_request_of_a_killed_command_is_dropped(fake):
    fake.launch()
    with open(fake.comm / "requests", "wb", buffering=0) as stream:
        stream.write(b'{"req_id":"torn","op":"sa')
    assert fake.save("next", limit=20) == "next"
    assert [request["op"] for request in fake.seen()] == ["status", "save"]
    fake.stop()


# --- 끝내기 ----------------------------------------------------------------------------------------


def test_the_end_waits_for_a_keeper_that_outlives_its_pid_file(monkeypatch, fake):
    late = LateKeeper(monkeypatch, fake)
    pids = fake.launch()
    assert late.pid() == pids["keeper"]
    link = FifoLink()  # 세션을 연 명령과 끝내는 명령은 다른 것이다
    with link.attach(fake.state) as channel:
        channel.call("shutdown")
        end_after_the_files_are_gone(fake, link, pids)
    assert late.ended_by_itself()


def test_the_end_after_a_runtime_died_in_the_opening_waits_for_the_keeper(monkeypatch, fake):
    late = LateKeeper(monkeypatch, fake)
    config = {"seen": str(fake.seen_file)}
    with fake.link.launch(fake.state, Launch(config, dict(os.environ), 60)) as channel:
        pids = fake.pids()
        assert late.pid() == pids["keeper"]
        with pytest.raises(RuntimeGone):
            channel.call("save", {"snapshot": "die"})
        end_after_the_files_are_gone(fake, fake.link, pids)
    assert late.ended_by_itself()


def test_the_processes_are_read_before_the_fifos_are_opened(monkeypatch, fake):
    """채널이 열렸다면 그 앞에 읽은 pid 파일은 있었다. 연 뒤에는 벌써 지워졌을 수 있다."""
    late = LateKeeper(monkeypatch, fake)
    pids = fake.launch()
    assert late.pid() == pids["keeper"]
    before_the_first_open(monkeypatch, (fake.comm / "pids.json").unlink)
    link = FifoLink()
    with link.attach(fake.state) as channel:
        assert fake.leftovers() == ["replies", "requests"]
        channel.call("shutdown")
        link.end(fake.state)
        assert gone(fake, pids)
    assert late.ended_by_itself()


def test_remembering_the_processes_changes_no_command(fake):
    pids = fake.launch()
    path = fake.comm / "pids.json"
    kept = path.read_bytes()
    path.write_text("{}")
    assert fake.save("unreadable") == "unreadable"
    path.unlink()
    assert fake.save("missing") == "missing"
    path.mkdir()  # 여는 것부터 실패한다
    assert fake.save("folder") == "folder"
    path.rmdir()
    path.write_bytes(kept)
    fake.stop()
    assert gone(fake, pids)


# --- 죽은 runtime ----------------------------------------------------------------------------------


def test_a_dead_runtime_is_told_in_time_and_leaves_nothing(fake):
    pids = fake.launch()
    os.kill(pids["runtime"], signal.SIGKILL)
    started = time.monotonic()
    with pytest.raises((NoSession, RuntimeGone)):
        fake.save("late")
    assert time.monotonic() - started < 10
    wait_until(lambda: gone(fake, pids))
    with pytest.raises(NoSession):
        fake.save("later")


def test_a_runtime_that_dies_in_a_request_fails_that_command(fake):
    pids = fake.launch()
    with pytest.raises(RuntimeGone) as caught:
        fake.save("die")
    assert caught.value.code == INTERNAL
    wait_until(lambda: gone(fake, pids))


def test_a_dead_keeper_is_told_at_once_and_its_runtime_ends(fake):
    pids = fake.launch()
    os.kill(pids["keeper"], signal.SIGKILL)
    wait_until(lambda: not alive(pids["keeper"]))
    with fake.client("late") as client:  # 읽는 쪽이 없는 FIFO를 열며 멈춰 있지 않는다
        try:
            assert client.wait(10) == 1
        finally:
            client.kill()
    with pytest.raises(RuntimeGone):
        fake.save("late")
    wait_until(lambda: not alive(pids["runtime"]))  # 입력의 끝을 봤다
    assert fake.leftovers() == ["pids.json", "replies", "requests"]
    again = fake.launch()  # 죽은 세션이 남긴 것을 치우고 연다
    assert not set(again.values()) & set(pids.values())
    fake.stop()
    assert gone(fake, again)


def test_a_reused_pid_is_told_by_its_start_time(fake):
    fake.comm.mkdir(mode=0o700)
    own = {"pid": os.getpid(), "start": transport.started_at(os.getpid())}
    transport.write_atomically(fake.comm / "pids.json", {"keeper": own, "runtime": own})
    with pytest.raises(FormatError, match="a live session"):
        fake.launch()
    boot, _, ticks = own["start"].rpartition(":")
    for start in (f"{boot}:{int(ticks) + 1}", f"other-boot:{ticks}"):
        other = {**own, "start": start}  # 번호는 살아 있는 남의 프로세스의 것이다
        assert transport.is_alive(own) and not transport.is_alive(other)
        transport.write_atomically(fake.comm / "pids.json", {"keeper": other, "runtime": other})
        pids = fake.launch()
        fake.stop()
        assert gone(fake, pids)


def test_a_state_folder_has_one_session(fake):
    pids = fake.launch()
    for link in (fake.link, PipeLink(command=fake.command)):
        with pytest.raises(FormatError, match="a live session"), ExitStack() as opened:
            opened.enter_context(link.launch(fake.state, Launch({}, dict(os.environ), 60)))
    assert fake.save("still") == "still"
    fake.stop()
    assert gone(fake, pids)


def failed_start(fake: Fake, late: LateKeeper, **config) -> None:
    """시작하다 끝난 runtime. 어느 때에 알았든 RuntimeGone이고 남는 것이 없다."""
    with pytest.raises(RuntimeGone):
        fake.launch(exit=3, **config)
    keeper = late.pid()
    # 채널이 열린 뒤에 알았으면 지킴이는 스스로 끝나는 중이다
    wait_until(lambda: not any(alive(pid) for pid, _ in fake.started))
    assert not alive(keeper) and fake.leftovers() == []
    assert "exit code 3" in (fake.comm / "runtime.log").read_text()


def test_a_runtime_that_does_not_start_is_an_error(monkeypatch, fake):
    """때를 정하지 않는다: 아래의 세 갈래 가운데 어느 것으로도 간다."""
    failed_start(fake, LateKeeper(monkeypatch, fake, stays=0))


def test_a_runtime_that_ended_before_the_channel_opened(monkeypatch, fake):
    before_the_first_open(monkeypatch, lambda: wait_until(lambda: fake.leftovers() == []))
    monkeypatch.setattr(fake, "pids", lambda: pytest.fail("the channel was opened"))
    failed_start(fake, LateKeeper(monkeypatch, fake, stays=0))


def test_a_runtime_that_ended_before_the_first_request(monkeypatch, fake, tmp_path):
    """pid 파일은 읽었고, 거기 적힌 runtime은 시작 시각을 묻기 앞에 끝났다."""
    late, real, seen = LateKeeper(monkeypatch, fake, stays=0), fake.pids, []

    def pids() -> dict:
        seen.append(real())
        (tmp_path / "end").touch()
        wait_until(lambda: not alive(seen[0]["runtime"]))
        return seen[0]

    monkeypatch.setattr(fake, "pids", pids)
    failed_start(fake, late, after=str(tmp_path / "end"))
    assert len(seen) == 1 and seen[0]["keeper"] == late.pid()


def test_a_runtime_whose_pid_file_is_gone_after_the_opening(monkeypatch, fake, tmp_path):
    late, real, called = LateKeeper(monkeypatch, fake, stays=0), fake.pids, []

    def pids() -> dict:
        called.append(late.pid())
        (tmp_path / "end").touch()
        wait_until(lambda: fake.leftovers() == [])
        return real()

    monkeypatch.setattr(fake, "pids", pids)
    failed_start(fake, late, after=str(tmp_path / "end"))
    assert len(called) == 1


def test_a_failed_start_returns_after_its_keeper_ended(monkeypatch, fake):
    late = LateKeeper(monkeypatch, fake)
    # 지킴이가 READY를 알리고 바로 치운 뒤에 채널을 연다
    before_the_first_open(monkeypatch, lambda: wait_until(lambda: fake.leftovers() == []))
    with pytest.raises(RuntimeGone):
        fake.launch(exit=3)
    left = alive(late.pid())
    assert not left and late.ended_by_itself()
    assert fake.leftovers() == []


def test_a_pid_file_that_cannot_be_read_is_not_taken_for_no_session(fake):
    fake.comm.mkdir(mode=0o700)
    (fake.comm / "pids.json").write_text("{}")
    with pytest.raises(ContractError) as caught:
        fake.launch()
    assert caught.value.code == INTERNAL
    (fake.comm / "pids.json").unlink()


def test_a_state_folder_without_a_session(fake):
    with pytest.raises(NoSession) as caught:
        fake.save("none")
    assert caught.value.code == BAD_REQUEST
    assert not fake.comm.exists()


# --- 긴 경로 ---------------------------------------------------------------------------------------


def test_a_long_path_works(tmp_path):
    deep = tmp_path.joinpath(*("d" * 200 for _ in range(4)))
    session = Fake(deep, name="s" * 251)
    assert len(str(session.comm / "requests")) > 1000
    pids = session.launch()
    assert session.save("far") == "far"
    session.stop()
    assert gone(session, pids)


# --- 유휴 상한 --------------------------------------------------------------------------------------


def test_an_idle_session_ends_by_itself(fake):
    pids = fake.launch(idle=1)
    assert fake.save("a") == "a"
    done = time.monotonic()
    wait_until(lambda: gone(fake, pids))
    assert 0.9 < time.monotonic() - done < 10
    assert [request["op"] for request in fake.seen()] == ["status", "save", "shutdown"]


def test_a_very_long_idle_timeout_is_kept(fake):
    pids = fake.launch(idle=10**12)
    time.sleep(0.3)
    assert fake.save("later") == "later" and fake.pids() == pids
    fake.stop()


def test_a_request_in_work_is_not_idle(fake):
    pids = fake.launch(idle=1, slow=3)
    assert fake.save("slow") == "slow"
    done = time.monotonic()
    wait_until(lambda: gone(fake, pids))
    assert time.monotonic() - done > 0.9


def test_the_request_of_a_killed_command_is_finished_before_the_idle_end(fake):
    # 명령의 프로세스가 시작하는 시간은 유휴 창에 들지 않는다: 준비된 뒤에 세션을 연다
    with fake.client("slow", waits=True) as client:
        try:
            assert client.stdout.readline() == "ready\n"
            pids = fake.launch(idle=1, slow=3)
            print("go", file=client.stdin, flush=True)
            wait_until(lambda: fake.seen("save"))
            began = time.monotonic()
        finally:
            client.kill()  # 잠금은 풀렸고 요청은 아직 처리하는 중이다
    wait_until(lambda: gone(fake, pids))
    assert time.monotonic() - began > 3.9  # 처리하는 3초는 유휴가 아니다. 그 뒤로 1초를 센다
    assert [request["op"] for request in fake.seen()] == ["status", "save", "shutdown"]
    assert "exit code 0" in (fake.comm / "runtime.log").read_text()


def test_a_command_that_holds_the_lock_is_not_idle(fake):
    pids = fake.launch(idle=1)
    with fake.link.attach(fake.state) as channel:
        time.sleep(3)  # 채점처럼 runtime에 묻지 않고 도는 명령
        assert channel.call("save", {"snapshot": "a"})["snapshot"] == "a"
        time.sleep(2.5)
        assert all(map(alive, pids.values()))
    done = time.monotonic()
    wait_until(lambda: gone(fake, pids))
    assert time.monotonic() - done > 0.9  # 명령이 끝난 때부터 다시 센다


def test_a_runtime_that_ignores_the_idle_shutdown_is_ended(fake):
    pids = fake.launch(idle=1, stuck=True)
    wait_until(lambda: gone(fake, pids))
    assert [request["op"] for request in fake.seen()] == ["status", "shutdown"]


def test_only_the_child_that_ignores_a_term_signal_is_killed(fake):
    child = transport.spawn_runtime(
        {"seen": str(fake.seen_file), "stubborn": True, "stuck": True}, dict(os.environ),
        command=fake.command,
    )  # fmt: skip
    child.stdin.write(b'{"req_id":"q","op":"shutdown","payload":{}}\n')
    wait_until(lambda: fake.seen("shutdown"))
    assert transport.end_child(child, 0.3) == -signal.SIGKILL


# --- pipe의 길 --------------------------------------------------------------------------------------


def test_the_pipe_link_keeps_one_child_and_makes_no_fifo(monkeypatch, fake):
    monkeypatch.setattr(transport, "LAUNCH_LIMIT", 0.1)
    link = PipeLink(command=fake.command)
    launch = Launch({"seen": str(fake.seen_file), "slow": 0}, dict(os.environ))
    with link.launch(fake.state, launch) as channel:
        pid = channel.call("status")["pid"]
    assert pid == link.pid(fake.state) and link.states == (fake.state,)
    with link.attach(fake.state) as channel:
        assert channel.call("save", {"snapshot": "a"})["snapshot"] == "a"
        with pytest.raises(FormatError, match="using this state folder"):  # 낱 명령은 끼지 못한다
            fake.launch()
        with pytest.raises(NoSession):
            fake.save("b")
        assert sorted(os.listdir(fake.comm)) == ["lock"]
        channel.call("shutdown")
        link.end(fake.state)
    assert not alive(pid) and link.states == ()
    with pytest.raises(NoSession), link.attach(fake.state):
        pass


def test_the_pipe_link_tells_a_dead_child(fake):
    link = PipeLink(command=fake.command)
    with link.launch(fake.state, Launch({"seen": str(fake.seen_file)}, dict(os.environ))) as channel:
        with pytest.raises(RuntimeGone):
            channel.call("save", {"snapshot": "die"})
        link.end(fake.state)


# --- 넘기는 환경 -------------------------------------------------------------------------------------


def test_the_world_folder_is_left_out_of_the_environment():
    given = {
        "PWD": "/x", "OLDPWD": "/y", "PYTHONPATH": "/w/world", "TMPDIR": "k=/w/world/learner:/z",
        "LD_LIBRARY_PATH": "/w/world2", "HOME": "/w", "PATH": "/bin",
    }  # fmt: skip
    kept = transport.runtime_environ(given, [Path("/w/world")])
    assert kept == {"LD_LIBRARY_PATH": "/w/world2", "HOME": "/w", "PATH": "/bin"}


def test_only_the_listed_variables_reach_the_runtime():
    listed = {
        "PATH": "/bin", "HOME": "/h", "PYTHONPATH": "/c", "PYTHONDONTWRITEBYTECODE": "1",
        "OMP_NUM_THREADS": "2", "CUBLAS_WORKSPACE_CONFIG": ":4096:8", "CUDA_VISIBLE_DEVICES": "0",
        "HF_HUB_OFFLINE": "1", "FCL_RESULTS_DIR": "/r",
    }  # fmt: skip
    others = {
        "PWD": "/p", "OLDPWD": "/o", "W": "/w/world", "FCL_CLI_GOLD": "/w/world/oracle",
        "FCL_RUN_DIR": "/r/1", "SSH_AUTH_SOCK": "/s", "SHELL": "/bin/sh",
    }  # fmt: skip
    # `session resume`처럼 가릴 폴더를 모를 때도 목록 밖의 이름은 넘어가지 않는다
    assert transport.runtime_environ({**listed, **others}) == listed
    # run manifest가 이름과 값을 남기는 것(KS-05)은 runtime에 닿아야 남는다
    assert set(records.ENV_ALLOWLIST) <= transport.PASSED_ENV


def test_the_config_reaches_the_runtime_through_memory_only(fake):
    fake.launch(model_dir="/somewhere/models/secret-name")
    pid = fake.pids()["runtime"]
    argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    number = argv[argv.index(b"--config") + 1].rpartition(b"/")[2].decode()
    config = json.loads(Path(f"/proc/{pid}/fd/{number}").read_bytes())
    assert config["model_dir"] == "/somewhere/models/secret-name"
    kept = sorted(os.listdir(fake.comm))
    assert kept == ["lock", "pids.json", "replies", "requests", "runtime.log"]
    for name in ("lock", "pids.json", "runtime.log"):
        assert b"secret-name" not in (fake.comm / name).read_bytes(), name
    fake.stop()

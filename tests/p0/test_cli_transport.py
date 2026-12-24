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
for name in sys.argv[2:]:
    with FifoLink().attach(Path(sys.argv[1])) as channel:
        print(channel.call("save", {"snapshot": name})["snapshot"], channel.call("status")["pid"],
              flush=True)
"""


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
        """세션을 띄우고 runtime과 지킴이의 PID를 돌려준다."""
        config = {"seen": str(self.seen_file), "slow": 1.5, **config}
        with self.link.launch(self.state, Launch(config, dict(os.environ), idle)) as channel:
            pids = self.pids()
            self.started |= {(pid, transport.started_at(pid)) for pid in pids.values()}
            assert channel.call("status")["pid"] == pids["runtime"]
            return pids

    def pids(self) -> dict:
        return {name: found["pid"] for name, found in transport.read_pids(self.comm).items()}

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

    def client(self, *names: str) -> subprocess.Popen:
        return subprocess.Popen([sys.executable, "-c", CLIENT, str(self.state), *names],
                                stdout=subprocess.PIPE, text=True)  # fmt: skip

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


def test_a_runtime_that_does_not_start_is_an_error(fake):
    with pytest.raises(RuntimeGone):
        fake.launch(exit=3)
    wait_until(lambda: fake.leftovers() == [])
    assert "exit code 3" in (fake.comm / "runtime.log").read_text()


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
    pids = fake.launch(idle=1, slow=3)
    client = fake.client("slow")
    wait_until(lambda: fake.seen("save"))
    began = time.monotonic()
    client.kill()  # 잠금은 풀렸고 요청은 아직 처리하는 중이다
    client.communicate(timeout=30)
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

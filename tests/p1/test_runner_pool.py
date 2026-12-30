"""프로세스로 나눈 실행, 재개, 인스턴스가 바뀐 뒤의 나머지, 정답 파일을 여는 것을 막는 것.

판정 세계 하나를 소형 모델로 돈다. 채점은 등록한 구성의 세계만 받으므로 줄이지 않는다. 실행기와 자식과
채점은 모두 실제 프로세스다.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

import pytest

from experiments.p1.spk1.common import rows, shard
from experiments.p1.spk1.common.codehash import REPO_ROOT
from experiments.p1.spk1.common.shard import ShardInvalid
from experiments.p1.spk1.runner import __main__ as command
from experiments.p1.spk1.runner import child, pool
from tests.p1.test_runner_files import (
    CAL,
    MAIN,
    Place,
    contents,
    counts,
    driver,
    environment,
    results,
)

TEXT, CONTROL, WRITE = SHARDS = [
    "spk1_s135_empty_general-text", f"spk1_s135_{MAIN}_control", f"spk1_s135_{MAIN}_write_k1",
]  # fmt: skip
# 시험의 시간을 줄이려고 누적 판독과 같은 표면의 생성을 뺀다. 쓰기와 가지는 모두 있다.
SHORT = ("--skip-optional", 3)


@pytest.fixture(scope="module")
def place(tmp_path_factory) -> Place:
    found = Place(tmp_path_factory.mktemp("place"))
    found.settings_file = found.settings("settings")
    return found


def start(place: Place, out: Path | None, *more, patches=(), **variables) -> subprocess.Popen:
    argv = place.argv("judge", out, "--settings", place.settings_file, *more)
    return subprocess.Popen(
        [*driver(place, *patches), *argv], cwd=REPO_ROOT, env=environment(**variables),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )  # fmt: skip


def finish(process: subprocess.Popen, code: int = 0) -> tuple[list[dict], str]:
    """(표준 출력의 JSON 줄들, 표준 오류)."""
    shown, errors = process.communicate(timeout=900)
    assert process.returncode == code, errors
    return [json.loads(line) for line in shown.splitlines()], errors


def ran(lines: list[dict]) -> list[str]:
    return [one["shard_id"] for one in lines if "shard_id" in one and not one["skipped"]]


def result(folder: Path) -> dict:
    """result.json에서 run의 이름과 시각에 기대는 것을 뺀 것."""

    def strip(record):
        if isinstance(record, dict):
            left = {k: v for k, v in record.items() if k not in ("manifest_sha256", "run_folder")}
            return {name: strip(value) for name, value in left.items()}
        return [strip(one) for one in record] if isinstance(record, list) else record

    return strip(json.loads((folder / "result.json").read_bytes()))


def host_judge(place: Place, out: Path, *runs: Path) -> dict:
    """host에서 회수한 run 폴더들을 모아 채점한다."""
    calibration = place.settings_file.parent / "calibration.json"
    code, _ = pool.judge(
        "judge", "--settings", str(place.settings_file), "--worlds-dir", str(place.worlds),
        "--general-text", str(place.text), "--calibration", str(calibration),
        f"--weights=s135={place.tiny}", "--out", str(out), *map(str, runs),
    )  # fmt: skip
    assert code == 0
    return result(out)


def children(pid: int) -> list[int]:
    try:
        text = Path(f"/proc/{pid}/task/{pid}/children").read_text()
    except FileNotFoundError:
        return []
    return [int(one) for one in text.split()]


def gone(pid: int) -> bool:
    """끝났는가(거둬지기를 기다리는 것도 끝난 것이다)."""
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0]
    except (FileNotFoundError, ProcessLookupError):
        return True
    return state in "ZX"


def wait_until(condition, seconds: float = 60.0) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "it did not happen in time"
        time.sleep(0.05)


# --- 하나와 둘 ---------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def once(place) -> Path:
    """프로세스 하나로 한 번에 돈 것. 쓰는 곳을 보려고 HOME과 TMPDIR을 빈 폴더로 준다."""
    status = ["git", "-C", str(REPO_ROOT), "status", "--porcelain", "--ignored"]
    before = subprocess.run(status, capture_output=True, check=True).stdout
    present = {path.name for path in place.root.iterdir()}
    folders = {name: place.root / name.lower() for name in ("HOME", "TMPDIR")}
    for folder in folders.values():
        folder.mkdir()
    out = place.root / "once"
    variables = {name: str(folder) for name, folder in folders.items()}
    lines, _ = finish(start(place, out, *SHORT, "--procs", 1, **variables))
    assert ran(lines) == SHARDS
    # 모든 출력이 준 폴더 안에만 있다.
    assert [list(folder.iterdir()) for folder in folders.values()] == [[], []]
    assert {path.name for path in place.root.iterdir()} == present | {"home", "tmpdir", "once"}
    assert subprocess.run(status, capture_output=True, check=True).stdout == before
    assert {path.name for path in out.iterdir()} == {*SHARDS, "judge", "stage.json"}
    return out


def test_two_processes_give_what_one_gives(place, once, tmp_path):
    lines, _ = finish(start(place, tmp_path / "two", *SHORT, "--procs", 2))
    assert sorted(ran(lines)) == sorted(SHARDS)
    found = contents(tmp_path / "two", SHARDS)
    assert found == contents(once, SHARDS)
    assert sum(name.endswith("branch.safetensors") for name in found) == 56
    assert sum(name.endswith("meta.json") for name in found) == 88
    assert sum("/answers/" in name for name in found) == 2
    assert result(tmp_path / "two/judge") == result(once / "judge")


# --- 재개 -------------------------------------------------------------------------------------


def test_what_was_left_out_is_marked_as_not_run(once):
    skipped = ["누적 판독의 틀린 조각", "같은 표면", "누적 판독"]
    assert json.loads((once / "stage.json").read_bytes())["not_run"] == skipped
    assert counts(once, WRITE)["done"]["write_steps"] == 88  # 누적 쓰기는 빼지 않는다
    (cell,) = json.loads((once / "judge/result.json").read_bytes())["cells"]
    text = json.dumps(cell["readings"], ensure_ascii=False) + (
        once / "judge/tables.md"
    ).read_text(encoding="utf-8")
    assert "NOT RUN" in text and cell["problems"] == []


def test_a_killed_run_goes_on_from_its_finished_shards(place, once, tmp_path):
    """원격 작업의 자리(FCL_RESULTS_DIR)에서 죽인 run을 같은 결과 폴더의 다른 run이 잇는다."""
    first, second = (tmp_path / run / "results" for run in ("run-1", "run-2"))
    first.mkdir(parents=True)
    second.mkdir(parents=True)
    process = start(place, None, *SHORT, FCL_RESULTS_DIR=str(first))
    line = json.loads(process.stdout.readline())
    assert (line["shard_id"], line["status"]) == (TEXT, "OK")
    models = children(process.pid)
    assert len(models) == 1
    process.kill()
    process.communicate()
    wait_until(lambda: all(map(gone, models)))
    before = contents(first, [TEXT], without=())

    argv = [*SHORT, "--resume-run", "run-1"]
    lines, _ = finish(start(place, None, *argv, FCL_RESULTS_DIR=str(second)))
    assert lines[0]["copied"] == [TEXT] and ran(lines) == [CONTROL, WRITE]
    assert contents(second, [TEXT], without=()) == before == contents(first, [TEXT], without=())
    assert contents(second, SHARDS) == contents(once, SHARDS)
    assert result(second / "judge") == result(once / "judge")


def test_the_rest_is_run_on_another_instance(place, once, tmp_path, capsys):
    """앞 인스턴스에서 빈 가지의 shard 둘만 끝났다. 나머지를 다른 결과 폴더에서 돌고 모아 읽는다."""
    first, second = tmp_path / "one/run", tmp_path / "two/run"
    lines, _ = finish(start(place, first, *SHORT, "--procs", 2, "--shards", TEXT, CONTROL))
    assert lines[-1]["scored"] is False and lines[-1]["remaining"] == [WRITE]
    assert not (first / "judge").exists()

    remaining = ["plan", "--settings", str(place.settings_file), "--remaining-from", str(first)]
    assert command.main(remaining) == 0
    left = capsys.readouterr().out.split()
    assert left == [WRITE]
    lines, _ = finish(start(place, second, *SHORT, "--shards", *left))
    assert ran(lines) == [WRITE]
    found = [set(shard.collect([run]).finished) for run in (first, second)]
    assert not found[0] & found[1] and len(found[0] | found[1]) == 3
    assert host_judge(place, tmp_path / "judged", first, second) == result(once / "judge")
    assert command.main([*remaining, str(second)]) == 0 and capsys.readouterr().out.split() == []

    # 한 층 위의 폴더를 준 것을 「모두 남았다」로 읽지 않는다. 다른 설정의 run도 받지 않는다.
    assert command.main([*remaining[:-1], str(first.parent)]) == 2
    assert "no shard folder" in capsys.readouterr().err
    other = place.settings(f"{tmp_path.name}-other", eta="10")
    assert command.main(["plan", "--settings", str(other), *remaining[3:]]) == 2
    assert "other settings" in capsys.readouterr().err

    # DONE이 있어도 파일이 바뀌었으면 OK가 아니다.
    (path,) = (second / WRITE / "results/answers").iterdir()
    path.write_bytes(path.read_bytes()[:-1])
    assert command.main([*remaining, str(second)]) == 0
    assert capsys.readouterr().out.split() == [WRITE]


# --- 자식이 죽을 때 ------------------------------------------------------------------------------


def altered(*lines: str) -> str:
    """`child.main`을 부르기 전에 `lines`를 도는 자식."""
    code = "\n".join(
        [
            "import os, sys, time",
            "from experiments.p1.spk1.runner import child, shards",
            "print('pid', os.getpid(), os.getsid(0), file=sys.stderr, flush=True)",
            *lines,
            "sys.exit(child.main())",
        ]
    )
    return f"pool.CHILD = [sys.executable, '-c', {code!r}]"


SLOW = "shards.Runner.run = lambda self, name: time.sleep(600)"
# 대조 shard의 자식은 다른 자식이 일감을 받은 뒤에 죽는다. 먼저 죽으면 다른 자식이 뜨기도 전에 정리된다.
DIES = """
def run(self, name):
    started = self.out / 'started'
    if 'control' not in name:
        started.touch()
        time.sleep(600)
    while not started.exists():
        time.sleep(0.05)
    os._exit(7)
shards.Runner.run = run
"""


def shown(errors: str) -> list[tuple[int, int]]:
    """자식마다의 (pid, session)."""
    lines = [line.split() for line in errors.splitlines() if line.startswith("pid ")]
    return [(int(pid), int(session)) for _, pid, session in lines]


def test_a_child_that_dies_ends_the_run(place, tmp_path):
    process = start(place, tmp_path / "run", "--procs", 2, patches=[altered(DIES)])
    session = os.getsid(process.pid)
    _, errors = finish(process, code=1)
    found = shown(errors)
    assert len(found) == 2 and all(gone(pid) for pid, _ in found)
    assert {one for _, one in found} == {session} == {os.getsid(0)}  # 새 세션이 아니다
    assert "exit code 7" in errors and not (tmp_path / "run/judge").exists()


def test_a_child_that_stops_with_an_error_ends_the_run(place, tmp_path):
    broken = "shards.Runner.load = lambda self, base: 1 / 0"
    process = start(place, tmp_path / "run", "--procs", 2, patches=[altered(broken)])
    _, errors = finish(process, code=1)
    assert "ZeroDivisionError" in errors and all(gone(pid) for pid, _ in shown(errors))


@pytest.mark.parametrize("number, code", [(signal.SIGTERM, 143), (signal.SIGKILL, -9)])
def test_a_run_that_is_stopped_leaves_no_child(number, code, place, tmp_path):
    process = start(place, tmp_path / "run", "--procs", 2, patches=[altered(SLOW)])
    wait_until(lambda: len(children(process.pid)) == 2 or process.poll() is not None)
    models = children(process.pid)
    # 자식이 일감을 받을 때까지 기다린다.
    lines = [process.stderr.readline() for _ in range(2)]
    assert len(models) == 2 and all(line.startswith("pid ") for line in lines)
    time.sleep(0.5)
    process.send_signal(number)
    process.communicate(timeout=30)
    assert process.returncode == code
    wait_until(lambda: all(map(gone, models)), 15)


# --- 재는 쪽의 유한하지 않은 값 --------------------------------------------------------------


def spoiled_child(method: str) -> str:
    """`shards.Body`의 그 일에서 첫 forward 하나의 logit이 NaN인 자식."""
    return altered(f"""
original = shards.Body.{method}
def spoiled(self):
    def nan(model, arguments, output):
        handle.remove()
        output.logits.fill_(float('nan'))
    handle = self.loaded.model.register_forward_hook(nan)
    original(self)
shards.Body.{method} = spoiled
""")


def kept_rows(run: Path, shard_id: str) -> int:
    """닫힌 폴더에 남은 행의 수. 파일이 없으면 0이다."""
    name, schema = f"answers/{shard_id}.jsonl", "answer"
    if "general-text" in shard_id:
        name, schema = "general_text.jsonl", "general_text"
    path = results(run, shard_id) / name
    return len(rows.read_rows(path, schema)) if path.is_file() else 0


EMPTY = "빈 가지의 일반 글 perplexity가 유한하지 않다"
ONE_BASE = "{}: base의 본 판정 생성 1개에서 첫 답 자리 logit이 유한하지 않다"


@pytest.mark.parametrize(
    "shard_id, method, why, kept",
    [(TEXT, "empty_text", EMPTY, 32), (CONTROL, "control", ONE_BASE.format(MAIN), 1760)],
    ids=["empty branch", "control"],
)
def test_a_judgement_shard_that_was_measured_wrong_is_run_again(
    shard_id, method, why, kept, place, once, tmp_path, capsys
):
    """나머지 둘은 끝나 있다. 그 shard만 INVALID로 닫히고, 채점하지 않고, 이으면 그 shard만 다시 돈다."""
    for name in SHARDS:
        if name != shard_id:
            shutil.copytree(once / name, tmp_path / "two" / name)
    broken, last = tmp_path / "broken", tmp_path / "last"
    given = [*SHORT, "--resume-run", "two"]
    lines, _ = finish(start(place, broken, *given, patches=[spoiled_child(method)]), code=1)
    assert ran(lines) == [shard_id]
    done = json.loads((broken / shard_id / "DONE").read_bytes())
    assert (done["status"], done["reason"]) == ("INVALID", why)
    assert kept_rows(broken, shard_id) == kept
    stage = json.loads((broken / "stage.json").read_bytes())
    assert stage["failed"] == [f"{shard_id}: {why}"] and stage["remaining"] == [shard_id]
    assert stage["scored"] is False and not (broken / "judge").exists()
    # 그 폴더를 그대로 판정해도 순서 1이고 같은 까닭이다.
    (cell,) = host_judge(place, tmp_path / "judged", broken)["cells"]
    assert cell["order"] == 1 and any(one.endswith(why) for one in cell["problems"])

    capsys.readouterr()
    remaining = ["plan", "--settings", str(place.settings_file), "--remaining-from", str(broken)]
    assert command.main(remaining) == 0 and capsys.readouterr().out.split() == [shard_id]
    lines, _ = finish(start(place, last, *SHORT, "--resume-run", "broken"))
    assert ran(lines) == [shard_id]
    assert sorted(lines[0]["copied"]) == sorted(set(SHARDS) - {shard_id})
    assert result(last / "judge") == result(once / "judge")


CAL_SHARDS = {"empty_text": TEXT, "control": f"spk1_s135_{CAL}_control"}


@pytest.mark.parametrize(
    "method, why, kept",
    [("empty_text", EMPTY, 32), ("control", ONE_BASE.format(CAL), 400)],
    ids=["empty branch", "control"],
)
def test_a_calibration_shard_that_was_measured_wrong_stops_before_the_writes(
    method, why, kept, place, tmp_path
):
    made = place.argv("settings", tmp_path / "set", "--phase", "calibration", "--k", 1,
                      "--aux-batch", 8)  # fmt: skip
    assert command.main(made) == 0

    def calibrate(run: str, *more, patches=(), code=0) -> list[dict]:
        argv = place.argv("calibrate", tmp_path / run, "--settings",
                          tmp_path / "set/settings-calibration.json", "--procs", 2,
                          *more)  # fmt: skip
        process = subprocess.Popen(
            [*driver(place, *patches), *argv], cwd=REPO_ROOT, env=environment(),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )  # fmt: skip
        return finish(process, code)[0]

    lines = calibrate("broken", patches=[spoiled_child(method)], code=1)
    broken, shard_id = tmp_path / "broken", CAL_SHARDS[method]
    done = json.loads((broken / shard_id / "DONE").read_bytes())
    assert (done["status"], done["reason"]) == ("INVALID", why)
    assert kept_rows(broken, shard_id) == kept
    assert sorted(ran(lines)) == sorted(CAL_SHARDS.values())  # 쓰기 shard가 하나도 없다
    assert {one.name for one in broken.iterdir()} == {*CAL_SHARDS.values(), "stage.json"}
    stage = json.loads((broken / "stage.json").read_bytes())
    assert stage["failed"] == [f"{shard_id}: {why}"] and stage["finished_shards"] == 1
    if method == "control":
        return  # 잇는 것은 한 번만 본다. 쓰기의 η를 끝까지 돈다.
    lines = calibrate("last", "--resume-run", "broken")
    (other,) = set(CAL_SHARDS.values()) - {shard_id}
    assert lines[0]["copied"] == [other]
    assert ran(lines)[0] == shard_id and other not in ran(lines)
    assert (tmp_path / "last/calibration.json").is_file() and lines[-1]["failed"] == []


# --- 정답이 있는 파일 ------------------------------------------------------------------------------

# 열기에 실패한 것을 삼키고 계속 도는 코드라도 그 shard는 INVALID다.
OPENS = """
original = shards.Body.empty_text
def opened(self):
    original(self)
    try:
        open(os.path.join(self.runner.worlds_dir, 'toy1-main-2000/oracle.jsonl')).read()
    except Exception as error:
        print('blocked:', type(error).__name__, file=sys.stderr, flush=True)
shards.Body.empty_text = opened
"""


def test_a_model_process_that_opens_the_answers_is_invalid(place, tmp_path):
    out = tmp_path / "run"
    process = start(place, out, "--shards", TEXT, patches=[altered(OPENS)])
    lines, errors = finish(process, code=1)
    why = "모델을 돌리는 프로세스가 oracle.jsonl을(를) 열려고 했다"
    assert (lines[0]["shard_id"], lines[0]["status"], lines[0]["reason"]) == (TEXT, "INVALID", why)
    assert "blocked: ShardInvalid" in errors and lines[-1]["failed"] == [f"{TEXT}: {why}"]
    assert json.loads((out / TEXT / "DONE").read_bytes())["status"] == "INVALID"
    assert not (out / "judge").exists()


def test_the_three_files_are_blocked(tmp_path):
    guard = child.Guard()
    for name in ("oracle.jsonl", "world.json", "checks.json"):
        for path in (str(tmp_path / name), os.fsencode(tmp_path / name)):
            with pytest.raises(ShardInvalid, match=name):
                guard("open", (path, "r", 0))
            assert guard.take() == name and guard.take() is None
        link = tmp_path / f"link-{name}"
        link.symlink_to(tmp_path / name)
        with pytest.raises(ShardInvalid):
            guard("open", (str(link), "r", 0))
        guard.take()
    for allowed in (str(tmp_path / "pieces.jsonl"), 3):
        guard("open", (allowed, "r", 0))
    guard("import", ("oracle.jsonl",))
    assert guard.take() is None


def test_the_environment_of_a_child(monkeypatch):
    monkeypatch.setenv("OMP_NUM_THREADS", "7")
    found = pool.environment(3)
    assert {name: found[name] for name in (
        "PYTHONHASHSEED", "CUBLAS_WORKSPACE_CONFIG", "OMP_NUM_THREADS", "TOKENIZERS_PARALLELISM"
    )} == {
        "PYTHONHASHSEED": "0", "CUBLAS_WORKSPACE_CONFIG": ":4096:8", "OMP_NUM_THREADS": "3",
        "TOKENIZERS_PARALLELISM": "false",
    }  # fmt: skip

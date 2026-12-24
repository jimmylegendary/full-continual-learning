"""SPK-1 첫 부분의 리허설을 줄인 규모(판정 세계 하나, k 하나, 누적 판독 없음)로 돈다.

같은 명령을 하위 프로세스로 부른다. 무작위 초기화 소형 모델의 출력이라 근거가 아니다. 규격의 규모는
시험이 아니라 `rehearse`를 직접 불러 확인한다.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

import pytest

from experiments.p1.spk1 import rehearse
from experiments.p1.spk1.common import codehash, ids, rows, shard
from experiments.p1.spk1.judge import eta as eta_rules
from experiments.p1.spk1.judge import settings as formats
from experiments.p1.spk1.runner import __main__ as command
from experiments.p1.spk1.runner import pool
from experiments.p1.spk1.runner.world import World
from fcl.runtime import manifest as runtime
from tests.p1.test_runner_stages import FakePool, Real, code, commit, here, never, scores

SHAPE = ["--world-seeds", "2000", "--k", "1", "--skip-optional", "3"]
WORLD = "toy1-main-2000"
WRITE_SHARD = f"spk1_s135_{WORLD}_write_k1"
SETTINGS = "experiments/p1/spk1/settings"
BASES = ("s135", "s360")
__all__ = ["code"]  # 빌려 온 fixture


def process(*arguments, **more) -> subprocess.CompletedProcess:
    environment = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run(
        [sys.executable, "-m", *map(str, arguments)],
        cwd=codehash.REPO_ROOT, env=environment, capture_output=True, text=True, timeout=900,
        **more,
    )  # fmt: skip


def load(path: Path):
    return json.loads(path.read_bytes())


@pytest.fixture(scope="module")
def first(tmp_path_factory) -> Path:
    """중단 없이 끝까지 돈 리허설."""
    out = tmp_path_factory.mktemp("uninterrupted") / "run"
    done = process("experiments.p1.spk1.rehearse", "--out", out, *SHAPE)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
    assert "리허설(근거 아님). 줄인 것" in done.stdout
    return out


def test_the_reduced_rehearsal_passes_its_own_checks(first):
    record = load(first / "rehearsal.json")
    assert record["problems"] == [] and record["counts_as_evidence"] is False
    assert record["mark"] == "리허설(근거 아님)"
    assert record["reduced"] == {"world_seeds": [2000], "k": [1], "skip_optional": 3}

    # 판정 단계의 수(README.md 8절의 식을 세계 하나, k 하나, 누적 판독 없이)
    judgement = record["judgement"]
    expected = {
        "write_steps": 88, "generations": 3520, "general_text": 544,
        "function_check": 6, "reconstruction": 40, "restore_check": 112,
    }  # fmt: skip
    assert judgement["planned"] == judgement["done"] == expected
    assert judgement["not_done_by_divergence"] == {} and len(judgement["shards"]) == 3
    assert judgement["stored_branches"] == {"with_tensors": 56, "planned": 56}
    main, aux = judgement["generation"]["main"], judgement["generation"]["aux"]
    assert main["generate_calls"] == main["questions"] and aux["generate_calls"] < aux["questions"]
    assert record["verdicts"]["auxiliary_batch"] == 8
    assert record["verdicts"]["auxiliary_equivalence"] == "직렬과의 동등성 미확인"

    # 보정 단계의 수는 따로다. η마다 쓰기 shard 하나가 쓰기 10, 생성 200, 일반 글 128이다.
    calibration = record["calibration"]
    etas = len(calibration["shards"]) - 2
    assert etas >= 7
    assert calibration["planned"] == calibration["done"] == {
        "write_steps": 10 * etas, "generations": 400 + 200 * etas, "general_text": 128 * etas,
        "empty_general_text": 32, "function_check": 2 * (etas + 2),
    }  # fmt: skip
    assert calibration["stopped_at_gate"] == ["s135"]
    assert calibration["note"] == "리허설이라 관문 뒤의 경로도 돈다"

    # 쓰기가 실제로 들어갔고, 답 행의 가지가 그 조건의 가지이며, 저장한 가지가 같은 답을 낸다.
    written = record["write_check"]
    assert written["piece_loss"]["k=1"]["loss_lower_after_write"] > 0
    assert written["main_write_answers_differing_from_base"] > 0
    assert written["distinct_main_write_outputs"] > 1
    assert record["wiring"]["misrouted"] == 0
    assert record["wiring"]["checked_rows"] == dict.fromkeys(("base", "ctx", "write", "wrong"), 880)
    asked = record["asked_again"]
    assert asked["asked"] == {"write": 20, "wrong": 20} and asked["different_from_first"] == 0
    assert asked["distinct_outputs"] > 1

    verdicts = record["verdicts"]
    assert verdicts["whole"] == verdicts["table_D"] == "NOT RUN"
    assert [row["order"].isdigit() for row in verdicts["table_A"]] == [True]
    assert verdicts["rejudge_equal"] is True and verdicts["unfinished"] == {}


def test_the_outputs_are_listed_with_their_hashes(first):
    listed = {}
    for line in (first / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split("  ", 1)
        listed[name] = digest
    present = {p.relative_to(first).as_posix() for p in first.rglob("*") if p.is_file()}
    assert set(listed) == present - {"SHA256SUMS"}
    for name, digest in listed.items():
        assert hashlib.sha256((first / name).read_bytes()).hexdigest() == digest, name
    assert {"tiny/model.safetensors", "general_text.jsonl", "scores.jsonl",
            "settings-judgement/settings-judgement.json", "calibrate-1/calibration.json",
            "judge-1/judge/result.json", "judge-1/judge/tables.md"} <= set(listed)  # fmt: skip


def test_a_finished_folder_and_another_shape_are_not_overwritten(first, tmp_path):
    done = process("experiments.p1.spk1.rehearse", "--out", first, *SHAPE)
    assert done.returncode == 2 and "already finished" in done.stderr
    other = tmp_path / "other"
    other.mkdir()
    (other / "shape.json").write_text("{}")
    done = process("experiments.p1.spk1.rehearse", "--out", other, *SHAPE)
    assert done.returncode == 2 and "another shape" in done.stderr
    assert not (other / "tiny").exists()


# --- 중단과 재개 --------------------------------------------------------------------------


def descendants(pid: int) -> set[int]:
    found = set()
    try:
        for task in Path(f"/proc/{pid}/task").iterdir():
            for child in map(int, (task / "children").read_text().split()):
                found |= {child} | descendants(child)
    except FileNotFoundError:
        pass
    return found


def alive(pid: int) -> bool:
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(") ", 1)[1].split()[0]
    except FileNotFoundError:
        return False
    return state != "Z"


def interrupt_at_the_first_judged_shard(out: Path, log: Path) -> None:
    """리허설을 판정 단계의 첫 shard가 끝난 뒤에 SIGKILL로 끊는다. 띄운 것만 끝낸다."""
    with open(log, "w") as sink:
        child = subprocess.Popen(
            [sys.executable, "-m", "experiments.p1.spk1.rehearse", "--out", str(out), *SHAPE],
            cwd=codehash.REPO_ROOT, stdout=subprocess.PIPE, stderr=sink, text=True,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )  # fmt: skip
        judging = False
        for line in child.stdout:
            sink.write(line)
            judging = judging or "판정 실행, 채점, 판정" in line
            if judging and '"shard_id"' in line:
                break
        else:
            child.wait()
            pytest.fail("the judgement stage ended before a shard was reported")
        started = descendants(child.pid)
        os.kill(child.pid, signal.SIGKILL)
        child.wait()
        child.stdout.close()
    deadline = time.monotonic() + 60
    while any(map(alive, started)):
        assert time.monotonic() < deadline, "a process started by the rehearsal is still running"
        time.sleep(0.2)


def stripped(result: Path) -> dict:
    """run 폴더의 이름과 shard manifest의 hash(시각이 든다)를 뺀 result.json."""
    record = load(result)
    record["runs"] = sorted(record["runs"])
    return record


@pytest.fixture(scope="module")
def resumed(first, tmp_path_factory) -> tuple[Path, str]:
    """판정 단계에서 끊고(`judge-1`) 같은 명령으로 이은(`judge-2`) 리허설과 이은 명령의 표준 출력."""
    folder = tmp_path_factory.mktemp("interrupted")
    out = folder / "run"
    out.mkdir()
    for name in ("tiny", "worlds", "settings-calibration", "calibrate-1", "settings-judgement"):
        shutil.copytree(first / name, out / name)
    for name in ("general_text.jsonl", "shape.json"):
        shutil.copyfile(first / name, out / name)
    interrupt_at_the_first_judged_shard(out, folder / "interrupted.log")
    assert not (out / "judge-1/judge").exists() and not (out / "rehearsal.json").exists()

    done = process("experiments.p1.spk1.rehearse", "--out", out, *SHAPE)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
    return out, done.stdout


def test_an_interrupted_and_resumed_run_gives_the_same_result(first, resumed):
    out, printed = resumed
    assert '"copied": ["spk1_' in printed
    record = load(out / "rehearsal.json")
    assert record["judgement"]["run"] == "judge-2" and record["problems"] == []
    assert len(record["sessions"]) == 2
    log = [json.loads(line) for line in (out / "commands.jsonl").read_text().splitlines()]
    resumed = [one["argv"] for one in log if "--resume-run" in one["argv"]]
    assert [argv[argv.index("--resume-run") + 1] for argv in resumed] == ["judge-1"]

    assert stripped(out / "judge-2/judge/result.json") == stripped(
        first / "judge-1/judge/result.json"
    )
    for shard_id in record["judgement"]["shards"]:
        name = f"{shard_id}/results/answers/{shard_id}.jsonl"
        if (first / "judge-1" / name).is_file():
            assert (out / "judge-2" / name).read_bytes() == (first / "judge-1" / name).read_bytes()


def score(worlds: Path, out: Path, *runs: Path) -> subprocess.CompletedProcess:
    module = "experiments.p1.spk1.judge"
    return process(module, "score", "--worlds-dir", worlds, "--out", out, *runs)


def remaining(rehearsal: Path, *runs: Path) -> subprocess.CompletedProcess:
    return process(
        "experiments.p1.spk1.runner", "plan",
        "--settings", rehearsal / "settings-judgement/settings-judgement.json",
        "--skip-optional", "3", "--remaining-from", *runs,
    )  # fmt: skip


def test_the_interrupted_run_and_its_continuation_are_not_given_together(first, resumed, tmp_path):
    """RUNBOOK (g): `--resume-run`으로 이은 run은 마지막 하나만 준다."""
    out, printed = resumed
    both = out / "judge-1", out / "judge-2"
    refused = score(out / "worlds", tmp_path / "both.jsonl", *both)
    assert refused.returncode == 2 and "finished twice" in refused.stderr
    assert not (tmp_path / "both.jsonl").exists()
    refused = remaining(out, *both)
    assert refused.returncode == 2 and "finished twice" in refused.stderr
    assert refused.stdout == ""

    scored = score(out / "worlds", tmp_path / "last.jsonl", both[1])
    assert scored.returncode == 0, scored.stderr
    lines = (tmp_path / "last.jsonl").read_text().splitlines()
    assert lines and lines == (first / "scores.jsonl").read_text().splitlines()
    left = remaining(out, both[1])
    assert left.returncode == 0 and left.stdout.split() == [], left.stderr
    # 끊긴 run 하나만 주면 남은 것이 있다(위의 빈 목록이 언제나 비는 것이 아니다).
    left = remaining(out, both[0])
    ended = [one.name for one in rehearse.shard_folders(both[0]) if not shard.shard_problems(one)]
    assert left.returncode == 0 and ended
    everything = {one.name for one in rehearse.shard_folders(both[1])}
    assert set(left.stdout.split()) == everything - set(ended) != set()

    (copied,) = [json.loads(line)["copied"] for line in printed.splitlines() if '"copied"' in line]
    assert copied == ended


# --- 설정과 출력이 바뀐 것 ------------------------------------------------------------------


def judge_command(first: Path, settings: Path, out: Path) -> subprocess.CompletedProcess:
    return process(
        "experiments.p1.spk1.runner", "judge", "--settings", settings, "--rehearsal",
        "--base-dir", f"tiny={first / 'tiny'}", "--worlds-dir", first / "worlds",
        "--general-text", first / "general_text.jsonl", "--skip-optional", "3", "--out", out,
    )  # fmt: skip


def other_digest(text: str) -> str:
    return ("0" if text[0] != "0" else "1") + text[1:]


CHANGES = {
    "world": lambda record: record["worlds"].update(
        {WORLD: other_digest(record["worlds"][WORLD])}
    ),
    "code": lambda record: record.update(code_sha256=other_digest(record["code_sha256"])),
    "general text": lambda record: record["general_text"].update(
        sha256=other_digest(record["general_text"]["sha256"])
    ),
    "weights": lambda record: record["bases"]["s135"]["files"].update(
        {"model.safetensors": other_digest(record["bases"]["s135"]["files"]["model.safetensors"])}
    ),
    "calibration": lambda record: record.update(
        calibration_sha256=other_digest(record["calibration_sha256"])
    ),
}


# 바꾼 것 -> 거부의 까닭이 그것을 부르는 말
NAMED = {
    "world": (f"세계 {WORLD}",),
    "code": ("코드 경로의 내용 hash",),
    "general text": ("일반 글",),
    "weights": ("s135의 가중치와 tokenizer 파일", "s135의 파일"),
    "calibration": ("the calibration file",),
}


@pytest.mark.parametrize("name", CHANGES)
def test_one_changed_hash_of_the_settings_is_refused_before_the_model(name, first, tmp_path):
    folder = tmp_path / "settings"
    shutil.copytree(first / "settings-judgement", folder)
    path = folder / "settings-judgement.json"
    record = load(path)
    CHANGES[name](record)
    path.write_text(json.dumps(record))
    done = judge_command(first, path, tmp_path / "out")
    assert done.returncode == 2, done.stdout + done.stderr
    assert not list((tmp_path / "out").glob("spk1_*"))
    # 까닭마다 바꾼 항목을 말하고, 바꾸지 않은 넷은 어디에도 없다.
    reasons = done.stderr.strip().removeprefix("error: Refused: ").split("; ")
    assert all(any(word in reason for word in NAMED[name]) for reason in reasons), reasons
    others = [word for other in NAMED if other != name for word in NAMED[other]]
    assert not [word for word in others if word in done.stderr], reasons


def test_a_shard_whose_output_changed_is_not_judged(first, tmp_path):
    run = tmp_path / "judge-1"
    shutil.copytree(first / "judge-1", run, ignore=shutil.ignore_patterns("judge", "stage.json"))
    path = run / WRITE_SHARD / "results/answers" / f"{WRITE_SHARD}.jsonl"
    path.write_bytes(path.read_bytes().replace(b'"output":"', b'"output":" ', 1))
    done = process(
        "experiments.p1.spk1.judge", "judge",
        "--settings", first / "settings-judgement/settings-judgement.json",
        "--worlds-dir", first / "worlds", "--general-text", first / "general_text.jsonl",
        "--calibration", first / "settings-judgement/calibration.json",
        "--out", tmp_path / "judged", run,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    result = load(tmp_path / "judged/result.json")
    assert WRITE_SHARD in result["unfinished"] and WRITE_SHARD not in result["runs"]
    assert all(WRITE_SHARD not in cell["run_ids"] for cell in result["cells"])


# --- 대조가 실제로 어긋남을 잡는가 ----------------------------------------------------------


def test_swapped_write_and_wrong_rows_are_seen(first):
    world = World(first / "worlds" / WORLD)
    folder = first / "judge-1" / WRITE_SHARD
    found, sources = rehearse.answers(folder), rehearse.written_pieces(folder)
    assert rehearse.misrouted(world, found, sources) == []
    turned = {"write": "wrong", "wrong": "write"}
    swapped = [{**row, "condition": turned.get(row["condition"], row["condition"])} for row in found]
    wrong_rows = sum(row["condition"] in turned for row in found)
    assert len(rehearse.misrouted(world, swapped, sources)) == wrong_rows == 1760
    named = [{**row, "branch_id": found[-1]["branch_id"] or "x"} for row in found[:1]]
    named[0]["condition"] = "base"
    assert rehearse.misrouted(world, named, sources)  # base의 행에는 가지가 없다


def test_the_snapshot_rows_are_checked_against_their_context(first):
    world = World(first / "worlds" / WORLD)
    context = world.contexts[0]
    other = world.neighbour(context)
    pieces = world.plan["context_pieces"][context][:5]
    branch = ids.branch_id(context, "s135", ids.SITE_DOWN_ALL_R8, "0" * 12, 1, 0, "v5")

    def rows_of(owner: str, condition: str) -> list[dict]:
        question = world.asked(owner, "v5", "diff")[0]
        return [
            {"question_id": question, "reading": "v5", "condition": condition, "branch_id": branch}
        ]

    def sources(_):
        return pieces

    assert rehearse.misrouted(world, rows_of(context, "write"), sources) == []
    assert rehearse.misrouted(world, rows_of(other, "wrong"), sources) == []
    assert rehearse.misrouted(world, rows_of(other, "write"), sources)
    assert rehearse.misrouted(world, rows_of(context, "wrong"), sources)


# --- 거둔 run의 배선 검사(`--wiring`) --------------------------------------------------------


def wiring(worlds: Path, *runs: Path) -> subprocess.CompletedProcess:
    return process("experiments.p1.spk1.rehearse", "--wiring", *runs, "--worlds-dir", worlds)


def report_of(done: subprocess.CompletedProcess, code: int) -> dict:
    assert done.returncode == code, done.stdout + done.stderr
    (line,) = done.stdout.splitlines()
    return json.loads(line)


@pytest.fixture(scope="module")
def cumulative(first, tmp_path_factory) -> Path:
    """줄인 리허설이 빼는 누적 판독까지 물은 write shard 하나의 run 폴더(같은 설정, 같은 세계)."""
    out = tmp_path_factory.mktemp("cumulative") / "judge-1"
    done = process(
        "experiments.p1.spk1.runner", "judge",
        "--settings", first / "settings-judgement/settings-judgement.json", "--rehearsal",
        "--base-dir", f"tiny={first / 'tiny'}", "--worlds-dir", first / "worlds",
        "--general-text", first / "general_text.jsonl", "--shards", WRITE_SHARD, "--out", out,
    )  # fmt: skip
    assert done.returncode == 0, done.stdout + done.stderr
    return out


def answer_file(run: Path) -> Path:
    return run / WRITE_SHARD / "results/answers" / f"{WRITE_SHARD}.jsonl"


def branch_record(run: Path, branch_id: str) -> Path:
    return run / WRITE_SHARD / "results/branches" / branch_id / "meta.json"


def counted(run: Path) -> Counter:
    """답 파일에서 따로 센 조건마다의 행 수."""
    return Counter(
        json.loads(line)["condition"]
        for path in run.glob("spk1_*/results/answers/*.jsonl")
        for line in path.read_text("utf-8").split("\n") if line
    )  # fmt: skip


def reseal(folder: Path) -> None:
    """고친 출력에 맞춰 사본의 DONE을 다시 쓴다. 시험에만 있는 길이다."""
    done = runtime.read_done(folder)
    outputs, irregular = runtime.hash_outputs(folder / "results")
    (folder / "DONE").unlink()
    kept = {name: done[name] for name in ("run_id", "exit_code", "status", "finished_at", "reason")}
    runtime.write_done(folder, **kept, outputs=outputs, irregular=irregular)


def copied_run(source: Path, target: Path) -> Path:
    return shutil.copytree(source, target, ignore=shutil.ignore_patterns("judge", "stage.json"))


def picked(run: Path, reading: str, condition: str) -> dict:
    """그 판독과 조건의 첫 본 질문의 행."""
    for row in rehearse.answers(run / WRITE_SHARD):
        kind = row["question_id"].rpartition("/")[2]
        if (row["reading"], row["condition"], kind) == (reading, condition, "diff"):
            return row
    raise AssertionError((reading, condition))


def rename_branch(run: Path, row: dict, branch_id: str) -> None:
    """행 하나의 가지 id만 바꾼다. 다른 자리와 다른 행의 bytes는 그대로다."""
    path = answer_file(run)
    old, name = (json.dumps(one).encode() for one in (row["branch_id"], branch_id))
    lines, changed = path.read_bytes().split(b"\n"), 0
    for number, line in enumerate(lines):
        if line and json.loads(line) == row:
            new = line.replace(old, name)
            assert json.loads(new) == {**row, "branch_id": branch_id} != row
            lines[number], changed = new, changed + 1
    assert changed == 1
    path.write_bytes(b"\n".join(lines))


def test_the_wiring_of_a_collected_run_is_checked_without_a_model(first, tmp_path):
    run = first / "judge-1"
    before = {path: path.stat().st_mtime_ns for path in first.rglob("*")}
    found = report_of(wiring(first / "worlds", run), 0)
    assert found == {
        "checked_rows": counted(run), "misrouted": 0, "first_misrouted": [],
        "rows_without_branch_record": 0, "shards_not_checked": [],
    }  # fmt: skip
    assert found["checked_rows"] == dict.fromkeys(ids.CONDITIONS, 880)
    # 리허설의 끝이 적은 것과 같고, 거기의 모양은 둘뿐이다.
    recorded = load(first / "rehearsal.json")["wiring"]
    assert recorded == {name: found[name] for name in ("checked_rows", "misrouted")}
    assert before == {path: path.stat().st_mtime_ns for path in first.rglob("*")}
    script = (
        "import sys; from experiments.p1.spk1 import rehearse; code = rehearse.main(sys.argv[1:]); "
        "sys.exit(code or 'torch' in sys.modules)"
    )
    done = subprocess.run(
        [sys.executable, "-c", script, "--wiring", run, "--worlds-dir", first / "worlds"],
        cwd=codehash.REPO_ROOT, capture_output=True, text=True, timeout=900,
    )  # fmt: skip
    assert report_of(done, 0) == found


def test_the_wiring_of_the_cumulative_readings_is_checked(first, cumulative):
    found = report_of(wiring(first / "worlds", cumulative), 0)
    assert found["checked_rows"] == counted(cumulative) and found["misrouted"] == 0
    assert found["checked_rows"]["write"] > 880 and found["rows_without_branch_record"] == 0


def other_context(row: dict) -> str:
    """쓰기 조건의 행: 다른 context의 같은 번호 가지."""
    context = ids.parse_branch_id(row["branch_id"]).context
    number = (ids.parse_context_id(context)[1] + 1) % ids.CONTEXTS
    return row["branch_id"].replace(context, ids.context_id(WORLD, number), 1)


def own_piece(row: dict) -> str:
    """틀린 조각 조건의 행: 그 질문 자기 조각의 가지."""
    context = ids.parse_branch_id(row["branch_id"]).context
    return row["branch_id"].replace(context, ids.parse_question_id(row["question_id"]).context, 1)


def other_snapshot(row: dict) -> str:
    """누적 판독의 행: 다른 판독의 snapshot."""
    return row["branch_id"].removesuffix("/v5") + "/v6"


def other_piece(row: dict) -> str:
    """같은 context의 다른 조각의 가지."""
    head, _, number = row["branch_id"].rpartition("/solo-p")
    return f"{head}/solo-p{int(number) % ids.ORIGINAL_PIECES + 1}"


def third_context(row: dict) -> str:
    """자기 context도 이웃 context도 아닌 곳의 가지."""
    context = ids.parse_branch_id(row["branch_id"]).context
    used = {context, ids.parse_question_id(row["question_id"]).context}
    third = min({ids.context_id(WORLD, number) for number in range(ids.CONTEXTS)} - used)
    return row["branch_id"].replace(context, third, 1)


# 이름 -> (판독, 조건, 바꾼 가지, 행의 형식 검사도 통과하는가). 가지의 context나 판독이 조건과 맞지 않는
# 앞의 셋은 형식 검사도 거부한다. 그래도 배선 검사가 질문을 말한다. 뒤의 셋은 형식에 맞는다.
REROUTED = {
    "write from another context": ("solo", "write", other_context, False),
    "wrong from its own piece": ("solo", "wrong", own_piece, False),
    "v5 from the v6 snapshot": ("v5", "write", other_snapshot, False),
    "write from another piece": ("solo", "write", other_piece, True),
    "wrong from a third context": ("solo", "wrong", third_context, True),
    "v5 wrong from a third context": ("v5", "wrong", third_context, True),
}


@pytest.mark.parametrize("name", REROUTED)
def test_one_rerouted_answer_is_named(name, first, cumulative, tmp_path):
    reading, condition, change, well_formed = REROUTED[name]
    run = copied_run(first / "judge-1" if reading == "solo" else cumulative, tmp_path / "run")
    row = picked(run, reading, condition)
    branch_id = change(row)
    assert branch_record(run, branch_id).is_file()  # 실제로 있는 가지다
    rename_branch(run, row, branch_id)

    # DONE을 맞추지 않으면 끝난 shard가 아니다. 보지 않고 그 이름을 적는다.
    assert shard.shard_problems(run / WRITE_SHARD)
    found = report_of(wiring(first / "worlds", run), 0)
    assert found["shards_not_checked"] == [WRITE_SHARD] and found["misrouted"] == 0
    shutil.move(run / WRITE_SHARD, tmp_path / WRITE_SHARD)
    assert found["checked_rows"] == counted(run)  # 나머지 shard의 행만 셌다
    shutil.move(tmp_path / WRITE_SHARD, run / WRITE_SHARD)

    reseal(run / WRITE_SHARD)
    assert shard.shard_problems(run / WRITE_SHARD) == []
    if well_formed:
        rows.read_rows(answer_file(run), "answer")
    else:
        with pytest.raises(rows.RowError):
            rows.read_rows(answer_file(run), "answer")
    found = report_of(wiring(first / "worlds", run), 1)
    assert found["misrouted"] == 1 and found["checked_rows"] == counted(run)
    (named,) = found["first_misrouted"]
    assert named.startswith(f"{row['question_id']} {reading} {condition}: ")
    assert found["shards_not_checked"] == []


def test_a_branch_recorded_with_another_piece_is_named_and_a_missing_record_is_counted(
    first, tmp_path
):
    """채점이 보지 않는 것: 가지의 id는 맞고 meta.json이 적은 쓴 조각이 다르다."""
    run = copied_run(first / "judge-1", tmp_path / "run")
    branch_id = picked(run, "solo", "write")["branch_id"]
    path = branch_record(run, branch_id)
    asked = sum(one["branch_id"] == branch_id for one in rehearse.answers(run / WRITE_SHARD))
    assert asked > 10
    meta = load(path)
    (piece,) = meta["source_root_ids"]
    context, number = ids.parse_piece_id(piece)
    meta["source_root_ids"] = [ids.piece_id(context, number % ids.ORIGINAL_PIECES + 1)]
    path.write_text(json.dumps(meta))
    reseal(run / WRITE_SHARD)
    scored = score(first / "worlds", tmp_path / "scores.jsonl", run)
    assert scored.returncode == 0, scored.stderr
    found = report_of(wiring(first / "worlds", run), 1)
    assert found["misrouted"] == asked and len(found["first_misrouted"]) == 10
    assert all(branch_id in one for one in found["first_misrouted"])

    path.unlink()
    reseal(run / WRITE_SHARD)
    found = report_of(wiring(first / "worlds", run), 0)
    assert found["rows_without_branch_record"] == asked and found["misrouted"] == 0
    assert found["checked_rows"] == counted(run)


def test_what_cannot_be_read_is_not_a_passed_check(first, resumed, tmp_path):
    out, _ = resumed
    worlds, run = first / "worlds", first / "judge-1"
    # 끝난 shard가 겹치는 두 run은 고르지 않는다. 채점과 같은 말로 멈춘다.
    done = wiring(out / "worlds", out / "judge-1", out / "judge-2")
    assert (done.returncode, done.stdout) == (2, "") and "finished twice" in done.stderr
    assert report_of(wiring(out / "worlds", out / "judge-2"), 0)["checked_rows"] == counted(run)
    for given in ([worlds, tmp_path / "absent"], [worlds, first], [tmp_path, run]):
        done = wiring(*given)
        assert (done.returncode, done.stdout) == (2, ""), given
        assert done.stderr.startswith("error: ")

    # 배선은 맞고 형식만 틀린 행은 1이 아니라 2다.
    changed = copied_run(run, tmp_path / "run")
    path = answer_file(changed)
    payload = path.read_bytes()
    path.write_bytes(payload.replace(b'"stop_reason":"length"', b'"stop_reason":"other"', 1))
    assert path.read_bytes() != payload
    reseal(changed / WRITE_SHARD)
    done = wiring(worlds, changed)
    assert (done.returncode, done.stdout) == (2, "") and "RowError" in done.stderr


@pytest.mark.parametrize(
    "more",
    [["--out", "x"], ["--out=x"], ["--procs", "2"], ["--world-seeds", "2000"], ["--k", "1"],
     ["--skip-optional", "0"], ["--reask", "x"]],
    ids=" ".join,
)  # fmt: skip
def test_the_wiring_check_takes_no_argument_of_the_rehearsal(more, capsys):
    pair = ["--wiring", "run", "--worlds-dir", "worlds"]
    for argv in ([*pair, *more], [*pair[:2], *more], [*pair[2:], *more], pair[:2], pair[2:]):
        with pytest.raises(SystemExit) as stopped:
            rehearse.main(argv)
        assert stopped.value.code == 2 and "--wiring and --worlds-dir" in capsys.readouterr().err


def test_answers_from_another_branch_are_seen_when_asked_again(first, tmp_path):
    request = load(first / "reask-1.request.json")
    folder = first / "judge-1" / WRITE_SHARD / "results/branches"
    others = sorted(
        path.parent for path in folder.rglob("branch.safetensors")
        if path.parent != Path(request["branch"]) and path.parent.name.startswith("solo-")
    )  # fmt: skip
    changed = {**request, "branch": str(others[0]), "out": str(tmp_path / "answers.json")}
    path = tmp_path / "request.json"
    path.write_text(json.dumps(changed))
    done = process("experiments.p1.spk1.rehearse", "--reask", path)
    assert done.returncode == 0, done.stderr
    assert rehearse.different_answers(request["rows"], load(tmp_path / "answers.json"))


# --- 리허설 표시가 없으면 관문이 판정을 막는다 -----------------------------------------------


def test_without_the_rehearsal_mark_the_gate_of_this_result_stops_the_judgement(
    first, code, tmp_path, monkeypatch, capsys
):
    """리허설의 보정 결과를 실제 실행의 것처럼 적으면 판정 실행이 거부된다."""
    measured = load(first / "calibrate-1/calibration.json")
    one = measured["bases"]["s135"]
    assert one["gate"]["conditions"]
    assert eta_rules.chosen_etas(one, [1], rehearsal=True) != eta_rules.STOPPED_AT_GATE
    assert eta_rules.chosen_etas(one, [1], rehearsal=False) == eta_rules.STOPPED_AT_GATE

    real = Real(tmp_path / "real", code)
    here(monkeypatch, code)
    monkeypatch.setattr(pool, "run", FakePool(code, scores()))
    stage = tmp_path / "stage"
    assert command.main(real.argv("settings", stage / "c", "--phase", "calibration")) == 0
    settings = stage / "c/settings-calibration.json"
    assert command.main(real.argv("calibrate", stage / "run", "--settings", settings)) == 0
    made = real.argv(
        "settings", stage / "j", "--phase", "judgement", "--settings", settings,
        "--calibration", stage / "run/calibration.json",
    )  # fmt: skip
    assert command.main(made) == 0

    root = tmp_path / "repository"
    shutil.copytree(code, root)
    folder = root / SETTINGS
    shutil.copytree(stage / "j", folder)
    calibration = load(folder / "calibration.json")
    calibration["bases"] = dict.fromkeys(BASES, one)
    payload = json.dumps(calibration).encode()
    (folder / "calibration.json").write_bytes(payload)
    chosen = load(folder / "settings-judgement.json")
    chosen["calibration_sha256"] = hashlib.sha256(payload).hexdigest()
    (folder / "settings-judgement.json").write_text(json.dumps(chosen))
    commit(root)

    here(monkeypatch, root)
    monkeypatch.setattr(pool, "run", never)
    capsys.readouterr()
    argv = real.argv("judge", tmp_path / "out", "--settings", folder / "settings-judgement.json")
    assert command.main(argv) == 2
    # 다른 대조는 모두 통과한다. 거부한 까닭은 두 기반의 관문뿐이다.
    error = capsys.readouterr().err.strip().removeprefix("error: Refused: ").split("; ")
    assert [one.split(", the settings have")[0] for one in error] == [
        f"{base}: the calibration gives {eta_rules.STOPPED_AT_GATE}" for base in BASES
    ]
    assert not list((tmp_path / "out").glob("spk1_*"))

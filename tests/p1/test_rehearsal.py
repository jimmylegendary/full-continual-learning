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
from pathlib import Path

import pytest

from experiments.p1.spk1 import rehearse
from experiments.p1.spk1.common import codehash, ids
from experiments.p1.spk1.judge import eta as eta_rules
from experiments.p1.spk1.judge import settings as formats
from experiments.p1.spk1.runner import __main__ as command
from experiments.p1.spk1.runner import pool
from experiments.p1.spk1.runner.world import World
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


def test_an_interrupted_and_resumed_run_gives_the_same_result(first, tmp_path):
    out = tmp_path / "run"
    out.mkdir()
    for name in ("tiny", "worlds", "settings-calibration", "calibrate-1", "settings-judgement"):
        shutil.copytree(first / name, out / name)
    for name in ("general_text.jsonl", "shape.json"):
        shutil.copyfile(first / name, out / name)
    interrupt_at_the_first_judged_shard(out, tmp_path / "interrupted.log")
    assert not (out / "judge-1/judge").exists() and not (out / "rehearsal.json").exists()

    done = process("experiments.p1.spk1.rehearse", "--out", out, *SHAPE)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
    assert '"copied": ["spk1_' in done.stdout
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

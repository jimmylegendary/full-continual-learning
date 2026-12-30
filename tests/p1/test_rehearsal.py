"""SPK-1 첫 부분과 되풀이의 리허설을 줄인 규모(판정 세계 하나, k 하나, 누적 판독 없음)로 돈다.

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
from experiments.p1.spk1.judge import runs
from experiments.p1.spk1.judge import settings as formats
from experiments.p1.spk1.runner import __main__ as command
from experiments.p1.spk1.runner import pool
from experiments.p1.spk1.runner.world import World
from fcl.runtime import manifest as runtime
from tests.p1.test_runner_stages import FakePool, Real, code, commit, here, never, scores

SHAPE = ["--world-seeds", "2000", "--k", "1", "--skip-optional", "3"]
WORLD = "toy1-main-2000"
WRITE_SHARD = f"spk1_s135_{WORLD}_write_k1"
REPEATED = "toy1-main-2003"
REPEATED_SHARD = f"spk1_s135_{REPEATED}_write_k1"
MARK = "리허설(근거 아님)"
DIAGNOSTIC = "진단 실행: NOT RUN(증강 (나)의 절차가 등록되지 않음)"
WITHOUT_SUCCESS = "리허설이라 성공이 아닌 칸도 되풀이한다"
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
            "judge-1/judge/result.json", "judge-1/judge/tables.md", "overall-judgement.json",
            f"worlds/{REPEATED}/checks.json", f"check-{REPEATED}.json",
            "settings-repeat/settings-repeat.json", "repeat-plan-1.json", "repeat-1/stage.json",
            "repeat-1/judge/result.json", "repeat-1/judge/tables.md",
            f"repeat-1/{REPEATED_SHARD}/results/answers/{REPEATED_SHARD}.jsonl",
            "scores-repeat.jsonl", "rejudge-repeat/result.json", "rejudge-repeat/tables.md",
            "overall-repeat.json"} <= set(listed)  # fmt: skip


def test_a_finished_folder_and_another_shape_are_not_overwritten(first, tmp_path):
    done = process("experiments.p1.spk1.rehearse", "--out", first, *SHAPE)
    assert done.returncode == 2 and "already finished" in done.stderr
    other = tmp_path / "other"
    other.mkdir()
    (other / "shape.json").write_text("{}")
    done = process("experiments.p1.spk1.rehearse", "--out", other, *SHAPE)
    assert done.returncode == 2 and "another shape" in done.stderr
    assert not (other / "tiny").exists()


# --- 되풀이 -----------------------------------------------------------------------------


def called(command: dict) -> tuple[str, str, int]:
    """(모듈의 끝 이름, 첫 인자, 종료 코드)."""
    _, module, first, *_ = command["argv"]
    return module.rpartition(".")[2], first, command["exit"]


AFTER_THE_REPEAT_IS_PLANNED = [
    ("runner", "repeat", 0), ("judge", "score", 0), ("judge", "judge", 0),
    ("stages", "--results", 1),
]  # fmt: skip


def test_the_repeat_is_rehearsed_after_the_judgement(first):
    record = load(first / "rehearsal.json")
    assert [called(one) for one in record["commands"]][-10:] == [
        ("rehearse", "--reask", 0), ("stages", "--results", 1), ("toy_world", "generate", 0),
        ("toy_world", "check", 0), ("runner", "settings", 0), ("runner", "plan", 0),
        *AFTER_THE_REPEAT_IS_PLANNED,
    ]  # fmt: skip
    *_, judged, worlds, _, settings, _, repeat, _, again, both = [
        one["argv"] for one in record["commands"]
    ]
    results = [str(first / run / "judge/result.json") for run in ("judge-1", "repeat-1")]
    given = ["--base", "undecided", "--ol1-measured", "no"]
    assert judged[2:] == ["--results", results[0], *given]
    assert both[2:] == ["--results", *results, *given]
    assert "--repeat-worlds" in worlds and worlds[worlds.index("--seeds") + 1] == "2003"
    assert {"--rehearsal", "--repeat-without-success"} <= set(settings)
    assert settings[settings.index("--world-seeds") + 1] == "2003"
    for argv in (repeat, again):
        assert argv[argv.index("--settings") + 1].endswith("settings-repeat/settings-repeat.json")

    # README.md 8절의 되풀이 행을 세계 하나, 칸 하나로: 쓰기 40k, 생성 800 × (2 + 2c),
    # 일반 글 256c + 32
    found = record["repeat"]
    expected = {
        "write_steps": 40, "generations": 3200, "general_text": 288,
        "function_check": 6, "reconstruction": 40, "restore_check": 16,
    }  # fmt: skip
    assert found["planned"] == found["done"] == expected and len(found["shards"]) == 3
    assert found["stored_branches"] == {"with_tensors": 8, "planned": 8}
    assert found["wiring"] == {"checked_rows": dict.fromkeys(ids.CONDITIONS, 800), "misrouted": 0}
    (cell,) = found["cells"]
    assert (cell["cell"]["base"], cell["cell"]["k"], cell["worlds"]) == ("s135", 1, [REPEATED])
    assert found["whole"] == "NOT RUN" and found["rejudge_equal"] is True
    assert (found["diagnostic_run"], found["without_success"]) == (DIAGNOSTIC, WITHOUT_SUCCESS)
    assert found["note"] == (
        "모으기의 정상 경로(예비 성공 뒤의 되풀이)는 리허설에서 돌지 않는다. "
        "합성 입력의 시험이 맡는다."
    )
    # 판정 세계가 셋보다 적다. 판정만 주어도, 되풀이와 함께 주어도 세계의 까닭으로 멈춘다.
    for name in ("overall_judgement", "overall_repeat"):
        assert found[name]["exit"] == 1 and found[name]["whole"] is None
        assert "결과가 쓴 세계가" in found[name]["stop"]


def edit(path: Path, change) -> None:
    record = load(path)
    change(record)
    path.write_text(json.dumps(record, ensure_ascii=False))


@pytest.fixture
def copied(first, tmp_path) -> Path:
    """되풀이의 대조가 읽는 것만 옮긴 사본."""
    out = tmp_path / "copy"
    for name in (f"worlds/{REPEATED}", "settings-judgement", "settings-repeat", "judge-1/judge",
                 "repeat-1", "rejudge-repeat"):  # fmt: skip
        shutil.copytree(first / name, out / name)
    for name in ("scores-repeat.jsonl", "repeat-plan-1.json"):
        shutil.copyfile(first / name, out / name)
    return out


def repeat_problems(out: Path) -> list[str]:
    planned = load(out / "repeat-plan-1.json")["repeat"]
    judged = out / "judge-1/judge/result.json"
    return rehearse.repeat_report(out, out / "repeat-1", judged, planned)[1]


def test_the_unchanged_copy_has_no_problem(copied):
    assert repeat_problems(copied) == []


def in_both(change):
    """실행기가 낸 결과와 다시 낸 결과를 똑같이 바꾼다. 그러면 둘의 대조에는 걸리지 않는다."""

    def apply(out: Path) -> None:
        for folder in ("repeat-1/judge", "rejudge-repeat"):
            edit(out / folder / "result.json", change)

    return apply


def in_file(name: str, change):
    return lambda out: edit(out / name, change)


def in_tables(change):
    def apply(out: Path) -> None:
        path = out / "repeat-1/judge/tables.md"
        path.write_text(change(path.read_text("utf-8")), "utf-8")

    return apply


def lines_of(name: str, change):
    """tables.md의 표 하나에서 판정이 적힌 줄을 바꾼다."""

    def apply(text: str) -> str:
        head, title, rest = text.partition(f"**표 {name}. ")
        lines = rest.split("\n")
        row = [n for n, one in enumerate(lines) if one.startswith("| ")][2]  # 머리와 줄 다음
        lines[row] = change(lines[row])
        return head + title + "\n".join(lines)

    return in_tables(apply)


def unmarked_score(out: Path) -> None:
    path = out / "scores-repeat.jsonl"
    lines = path.read_text("utf-8").split("\n")
    record = json.loads(lines[5])
    record["mark"] = None
    lines[5] = json.dumps(record, ensure_ascii=False)
    path.write_text("\n".join(lines), "utf-8")


def repeated_cell(**changes):
    return lambda record: record["repeats"][0].update(changes)


def not_run_row(line: str) -> str:
    return "| " + " | ".join(["NOT RUN"] * (line.count(" | ") + 1)) + " |"


BOTH = ("repeat-1/judge", "rejudge-repeat")
COUNTS = f"repeat-1/{REPEATED_SHARD}/results/counts.json"
OTHER_CELL = {"base": "s135", "k": 3, "site": "down-all-r8", "augmentation": "none",
              "write_method": "untrained"}  # fmt: skip
# 이름 -> (사본에서 바꾸는 것, 나와야 하는 까닭들의 일부. 다른 까닭은 없다)
WRONG = {
    "the counts of the run": (
        in_file("repeat-1/stage.json", lambda one: one["done"].update(generations=3199)),
        ["계획한 수와 다르다"],
    ),
    "the counts of a shard": (
        in_file(COUNTS, lambda one: one["done"].update(generations=1599)),
        ["shard에 적힌 수가 계획과 다르다"],
    ),
    "the plan": (
        in_file("repeat-plan-1.json", lambda one: one["repeat"]["counts"].update(write_steps=41)),
        ["계획한 수와 다르다", "shard에 적힌 수가 계획과 다르다"],
    ),
    "a failed shard": (
        in_file("repeat-1/stage.json", lambda one: one.update(failed=["x"])),
        ["계획한 shard가 모두 OK로 끝나지 않았다"],
    ),
    "another cell": (
        in_both(repeated_cell(cell=OTHER_CELL)),
        ["되풀이 결과의 칸이 설정의 칸과 다르다", "판정 결과에 그 칸이 하나가 아니다(0개)"],
    ),
    "no cell": (
        in_both(lambda one: one.update(repeats=[])),
        [
            "되풀이 결과의 칸이 설정의 칸과 다르다",
            *(f"{name}: 표 D에 되풀이한 칸의 판정이 없다" for name in BOTH),
        ],
    ),
    "a world of the judgement": (
        in_both(lambda one: one["repeats"][0].update(by_world={WORLD: {}})),
        [f"s135, k = 1: 되풀이가 쓴 세계가 설정의 세계가 아니다: ['{WORLD}']"],
    ),
    "one more world": (
        in_both(lambda one: one["repeats"][0]["by_world"].update({"toy1-main-2004": {}})),
        ["되풀이가 쓴 세계가 설정의 세계가 아니다"],
    ),
    "another step size": (
        in_both(lambda one: one["repeats"][0]["identity"].update(eta="7")),
        ["되풀이의 식별 값이 판정과 다르다: η"],
    ),
    "another identity in the judgement": (
        in_file(
            "judge-1/judge/result.json",
            lambda one: one["cells"][0]["identity"].update(code_sha256="0" * 64),
        ),
        ["되풀이의 식별 값이 판정과 다르다: 코드 경로의 내용 hash"],
    ),
    "table D that was not run": (
        lines_of("D", not_run_row),
        [
            "repeat-1/judge: 표 D에 되풀이한 칸의 판정이 없다",
            "repeat-1/judge: 표 D의 판정에 리허설 표시가 없다",
        ],
    ),
    "table D without the mark": (
        lines_of("D", lambda line: line.replace(f"; {MARK}", "")),
        ["repeat-1/judge: 표 D의 판정에 리허설 표시가 없다"],
    ),
    **{
        f"table {name} with a value": (
            lines_of(name, lambda line: line.replace("NOT RUN", "0.500", 1)),
            [f"repeat-1/judge: 표 {name}가 NOT RUN이 아니다"],
        )
        for name in "ABC"
    },
    "the whole judged": (
        in_both(lambda one: one["whole"].update(result="성공")),
        [f"{name}: 판정 세계의 칸이나 묶음이 있거나 SPK-1 전체가" for name in BOTH],
    ),
    "a judgement made again that differs": (
        in_file("rejudge-repeat/result.json", lambda one: one["repeats"][0].update(order=11)),
        ["다시 채점하고 판정한 되풀이의 result.json이 처음과 다르다"],
    ),
    "a diagnostic run in the result": (
        in_both(lambda one: one["repeat_run"].update(diagnostic_run="진단 실행: 성공")),
        [f"{name}: 진단 실행이나 성공이 아닌 칸을 되풀이했다는 글이 없다" for name in BOTH],
    ),
    "no word of the cells without a success": (
        in_tables(lambda text: text.replace(f"- {WITHOUT_SUCCESS}\n", "")),
        ["repeat-1/judge: 진단 실행이나 성공이 아닌 칸을 되풀이했다는 글이 없다"],
    ),
    "no diagnostic run in the summary": (
        in_file("repeat-1/stage.json", lambda one: one.pop("diagnostic_run")),
        ["되풀이의 stage.json에 진단 실행의 글이 없다"],
    ),
    "the settings without the mark": (
        in_file("settings-repeat/settings-repeat.json", lambda one: one.update(rehearsal=False)),
        ["리허설 표시가 없다: settings-repeat.json"],
    ),
    "the calibration without the mark": (
        in_file("settings-judgement/calibration.json", lambda one: one.update(rehearsal=False)),
        ["리허설 표시가 없다: calibration.json"],
    ),
    "the summary without the mark": (
        in_file("repeat-1/stage.json", lambda one: one.update(counts_as_evidence=True)),
        ["리허설 표시가 없다: stage.json"],
    ),
    "the result without the mark": (
        in_both(lambda one: one.update(mark=None)),
        [f"리허설 표시가 없다: {name}/result.json" for name in BOTH],
    ),
    "the result that counts as evidence": (
        in_both(lambda one: one.update(counts_as_evidence=True)),
        [f"리허설 표시가 없다: {name}/result.json" for name in BOTH],
    ),
    "a score without the mark": (unmarked_score, ["리허설 표시가 없다: scores-repeat.jsonl"]),
}


@pytest.mark.parametrize("name", WRONG)
def test_one_changed_value_of_the_repeat_is_seen(name, copied):
    change, expected = WRONG[name]
    change(copied)
    problems = repeat_problems(copied)
    assert len(problems) == len(expected), problems
    assert all(part in one for part, one in zip(expected, problems, strict=True)), problems


NAMES_OF_E = ("135M 첫 부분", "360M 첫 부분", "SPK-1 전체")


def test_every_result_of_table_e_is_not_run(copied):
    """고치지 않은 표에는 문제가 없다(`test_the_unchanged_copy_has_no_problem`). 결과 열을 하나씩, 그리고 모두."""
    path = copied / "repeat-1/judge/tables.md"
    before = path.read_text("utf-8")
    told = [f"repeat-1/judge: 표 E의 {name}의 결과가 NOT RUN이 아니다: 성공" for name in NAMES_OF_E]
    every = before
    for name, problem in zip(NAMES_OF_E, told, strict=True):
        row, changed = f"\n| {name} | NOT RUN |", f"\n| {name} | 성공 |"
        assert before.count(row) == 1
        path.write_text(before.replace(row, changed), "utf-8")
        assert repeat_problems(copied) == [problem]
        every = every.replace(row, changed)
    path.write_text(every, "utf-8")
    assert repeat_problems(copied) == told


def test_a_table_e_that_is_missing_is_a_problem(copied):
    path = copied / "repeat-1/judge/tables.md"
    text = path.read_text("utf-8")
    path.write_text(text.replace("**표 E. 묶은 결과**", "**표 F. 묶은 결과**"), "utf-8")
    assert repeat_problems(copied) == ["repeat-1/judge: 표 E에 줄이 없다"]


def judged_again(out: Path, name: str) -> None:
    """사본의 되풀이 run을 지금의 파일로 판정해 `name` 폴더의 결과를 바꾼다."""
    shutil.rmtree(out / name)
    done = process(
        "experiments.p1.spk1.judge", "judge",
        "--settings", out / "settings-repeat/settings-repeat.json", "--worlds-dir", out / "worlds",
        "--general-text", out / "general_text.jsonl",
        "--calibration", out / "settings-judgement/calibration.json",
        "--weights", f"s135={out / 'tiny'}", "--out", out / name, out / "repeat-1",
    )  # fmt: skip
    assert done.returncode == 0, done.stderr


def test_a_repeated_cell_that_is_invalid_is_a_problem(first, copied):
    """되풀이 write shard에서 일반 글의 행 하나가 빠졌다. 봉인은 맞고 stage.json도 모두 OK다."""
    shutil.copytree(first / "tiny", copied / "tiny")
    shutil.copyfile(first / "general_text.jsonl", copied / "general_text.jsonl")
    judged_again(copied, "repeat-1/judge")
    assert repeat_problems(copied) == []  # 깨뜨리지 않으면 다시 판정해도 문제가 없다

    path = copied / "repeat-1" / REPEATED_SHARD / "results/general_text.jsonl"
    lines = path.read_bytes().splitlines(keepends=True)
    path.write_bytes(b"".join(lines[:-1]))
    reseal(copied / "repeat-1" / REPEATED_SHARD)
    for name in BOTH:
        judged_again(copied, name)
    (cell,) = load(copied / "repeat-1/judge/result.json")["repeats"]
    assert cell["order"] == 1 and cell["problems"]
    assert repeat_problems(copied) == [
        f"s135, k = 1: 되풀이의 판정이 INVALID다: {'; '.join(cell['problems'])}"
    ]


def test_every_identity_value_is_compared(copied):
    settings = load(copied / "settings-repeat/settings-repeat.json")
    judged = load(copied / "judge-1/judge/result.json")
    repeated = load(copied / "repeat-1/judge/result.json")
    assert rehearse.repeat_cell_problems(settings, judged, repeated) == []
    identity = repeated["repeats"][0]["identity"]
    assert set(identity) == set(runs.IDENTITY)
    for key, what in runs.IDENTITY.items():
        for other in ("another", None):
            kept, identity[key] = identity[key], other
            assert rehearse.repeat_cell_problems(settings, judged, repeated) == [
                f"s135, k = 1: 되풀이의 식별 값이 판정과 다르다: {what}"
            ]
            identity[key] = kept


def test_an_answer_of_another_branch_in_the_repeat_is_a_problem(copied):
    run = copied / "repeat-1"
    row = picked(run, "solo", "write", REPEATED_SHARD)
    rename_branch(run, row, other_piece(row), REPEATED_SHARD)
    (problem,) = repeat_problems(copied)
    assert problem.startswith(f"{row['question_id']} solo write: ")


# --- 전체 판정의 기대 ----------------------------------------------------------------------

SEEDS = (2000, 2001, 2002)
WORLDS_STOP = (
    "판정 세계: 단계 1, 135M, 전 층 r8, 학습 없는 쓰기, 증강 없음, k = {k}: 결과가 쓴 세계가 "
    "['toy1-main-2000', 'toy1-main-2001', 'toy1-main-2002']이 아니다: ['toy1-main-2000']"
)
REPEAT_STOP = (
    "단계 1, 135M, 전 층 r8, 학습 없는 쓰기, 증강 없음, k = 1: "
    "판정 세계의 판정이 판정 불가(표본)인데 되풀이의 판정이 판정 불가(표본)이다"
)


def test_the_expected_stop_follows_from_the_worlds_of_the_judgement():
    for seeds in (SEEDS[:1], SEEDS[:2]):
        for repeated in (False, True):
            words = rehearse.expected_stop(seeds, repeated=repeated)
            assert "결과가 쓴 세계가" in words
            assert all(word in WORLDS_STOP for word in words)
            assert not all(word in REPEAT_STOP for word in words)
    assert rehearse.expected_stop(SEEDS, repeated=False) == ()
    words = rehearse.expected_stop(SEEDS, repeated=True)
    assert words == ("판정 세계의 판정이", "되풀이의 판정이")
    assert [rehearse.repeat_seeds(SEEDS[:n]) for n in (1, 2, 3)] == [
        [2003], [2003, 2004], [2003, 2004, 2005],
    ]  # fmt: skip


def outcome(code: int, stop: str | None, **changes) -> dict:
    return {"exit": code, "output": {"stop": stop, "mark": MARK, "counts_as_evidence": False,
                                     **changes}}  # fmt: skip


@pytest.mark.parametrize(
    "seeds, repeated, good, others",
    [
        (SEEDS[:1], True, (1, WORLDS_STOP.format(k=1)),
         [(0, None), (1, None), (1, REPEAT_STOP), (0, WORLDS_STOP.format(k=1)),
          (1, f"{WORLDS_STOP.format(k=1)}; 판정 세계: 다른 까닭"),
          (1, WORLDS_STOP.format(k=1).replace("판정 세계: ", "되풀이: "))]),
        (SEEDS[:2], False, (1, "; ".join(WORLDS_STOP.format(k=k) for k in (1, 3, 10))),
         [(0, None), (1, "다른 까닭")]),
        (SEEDS, True, (1, REPEAT_STOP),
         [(0, None), (1, WORLDS_STOP.format(k=1)), (1, "되풀이의 설정이 판정과 다르다: η")]),
        (SEEDS, False, (0, None), [(1, REPEAT_STOP), (1, None), (0, REPEAT_STOP)]),
    ],
)  # fmt: skip
def test_an_overall_judgement_that_ends_otherwise_is_a_problem(seeds, repeated, good, others):
    words = rehearse.expected_stop(seeds, repeated=repeated)
    assert rehearse.overall_problems("overall", outcome(*good), words) == []
    for other in others:
        (problem,) = rehearse.overall_problems("overall", outcome(*other), words)
        assert problem.startswith("overall: 기대(") and f"종료 코드 {other[0]}" in problem
    for changes in ({"mark": None}, {"counts_as_evidence": True}):
        found = rehearse.overall_problems("overall", outcome(*good, **changes), words)
        assert found == ["리허설 표시가 없다: overall"]


def test_a_problem_of_the_repeat_fails_the_rehearsal(first, tmp_path):
    """끝난 것은 다시 돌지 않고 대조만 다시 한다. 바꾼 둘이 problems에 있고 종료 코드는 1이다."""
    out = tmp_path / "run"
    shutil.copytree(first, out, ignore=shutil.ignore_patterns("rehearsal.json", "SHA256SUMS"))
    before = len((out / "commands.jsonl").read_text().splitlines())
    edit(out / "repeat-1/stage.json", lambda one: one.update(counts_as_evidence=True))
    edit(out / "overall-repeat.json", lambda one: one.update(outcome(0, None)))
    done = process("experiments.p1.spk1.rehearse", "--out", out, *SHAPE)
    assert done.returncode == 1, done.stdout[-3000:] + done.stderr[-3000:]
    record = load(out / "rehearsal.json")
    assert [called(one) for one in record["commands"][before:]] == [("runner", "plan", 0)] * 2
    marked, stopped = record["problems"]
    assert marked == "리허설 표시가 없다: stage.json"
    assert stopped.startswith("overall-repeat: 기대(")
    assert all(f"어긋남: {one}" in done.stdout for one in record["problems"])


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


def interrupt_at_the_first_shard(out: Path, log: Path, step: str, named: str = "spk1_") -> None:
    """리허설을 `step`이라고 말한 뒤 이름에 `named`가 있는 첫 shard가 끝나면 SIGKILL로 끊는다. 띄운 것만
    끝낸다."""
    with open(log, "w") as sink:
        child = subprocess.Popen(
            [sys.executable, "-m", "experiments.p1.spk1.rehearse", "--out", str(out), *SHAPE],
            cwd=codehash.REPO_ROOT, stdout=subprocess.PIPE, stderr=sink, text=True,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )  # fmt: skip
        reached = False
        for line in child.stdout:
            sink.write(line)
            reached = reached or f"[rehearse] {step}" in line
            if reached and '"shard_id"' in line and named in line:
                break
        else:
            child.wait()
            pytest.fail("the stage ended before a shard was reported")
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
    interrupt_at_the_first_shard(out, folder / "interrupted.log", "판정 실행, 채점, 판정")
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


def test_a_repeat_that_was_interrupted_goes_on_to_the_same_result(first, tmp_path):
    """되풀이 실행에서 끊고(`repeat-1`) 같은 명령으로 잇는다(`repeat-2`). 앞 단계는 건너뛴다."""
    out = tmp_path / "run"
    kept = shutil.ignore_patterns(
        "repeat-1", "repeat-plan-1.json", "scores-repeat.jsonl", "rejudge-repeat",
        "overall-repeat.json", "rehearsal.json", "SHA256SUMS", "commands.jsonl", "sessions.jsonl",
    )  # fmt: skip
    shutil.copytree(first, out, ignore=kept)
    interrupt_at_the_first_shard(out, tmp_path / "log", "되풀이 실행, 채점, 판정")
    assert not (out / "repeat-1/judge").exists() and not (out / "rehearsal.json").exists()
    (out / "rejudge-repeat").mkdir()  # 다시 판정하다 끊긴 것
    shutil.copyfile(first / "rejudge-repeat/result.json", out / "rejudge-repeat/result.json")

    done = process("experiments.p1.spk1.rehearse", "--out", out, *SHAPE)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
    assert '"copied": ["spk1_' in done.stdout
    record = load(out / "rehearsal.json")
    assert record["problems"] == [] and len(record["sessions"]) == 2
    assert (record["judgement"]["run"], record["repeat"]["run"]) == ("judge-1", "repeat-2")
    assert record["aborted"] == ["rejudge-repeat.aborted-1"]
    plans = [("runner", "plan", 0)] * 2
    assert [called(one) for one in record["commands"]] == [
        *plans, *plans, *AFTER_THE_REPEAT_IS_PLANNED,
    ]  # fmt: skip
    argv = record["commands"][4]["argv"]
    assert argv[argv.index("--resume-run") + 1] == "repeat-1"

    assert stripped(out / "repeat-2/judge/result.json") == stripped(
        first / "repeat-1/judge/result.json"
    )
    for shard_id in record["repeat"]["shards"]:
        name = f"{shard_id}/results/answers/{shard_id}.jsonl"
        before = first / "repeat-1" / name
        if before.is_file():
            assert (out / "repeat-2" / name).read_bytes() == before.read_bytes()


def called_again(first: Path, out: Path, *without: str) -> Path:
    """끝난 리허설에서 마지막 기록과 `without`이 없는 사본. 같은 명령을 다시 부를 수 있다."""
    ended = "rehearsal.json", "SHA256SUMS", "commands.jsonl", "sessions.jsonl"
    return shutil.copytree(first, out, ignore=shutil.ignore_patterns(*ended, *without))


def test_a_calibration_that_was_interrupted_after_a_write_goes_on(first, tmp_path):
    """보정에서 쓰기 shard가 하나 이상 끝난 뒤 끊고(`calibrate-1`) 같은 명령으로 잇는다(`calibrate-2`).

    보정 결과가 byte까지 같으므로 뒤 단계의 것은 그대로 쓴다.
    """
    out = called_again(first, tmp_path / "run", "calibrate-1")
    interrupt_at_the_first_shard(out, tmp_path / "log", "보정과 관문", "_write_")
    assert not (out / "calibrate-1/calibration.json").exists()
    done = process("experiments.p1.spk1.rehearse", "--out", out, *SHAPE)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
    record = load(out / "rehearsal.json")
    assert record["problems"] == [] and record["calibration"]["run"] == "calibrate-2"
    (copied,) = [json.loads(line)["copied"] for line in done.stdout.splitlines()
                 if '"copied"' in line]  # fmt: skip
    assert [name for name in copied if "_write_" in name]

    before, after = first / "calibrate-1", out / "calibrate-2"
    assert (after / "calibration.json").read_bytes() == (before / "calibration.json").read_bytes()
    stages = [load(folder / "stage.json") for folder in (before, after)]
    for name in ("finished_shards", "planned", "done", "not_done"):
        assert stages[0][name] == stages[1][name], name
    assert stages[1]["finished_shards"] == len(rehearse.shard_folders(after))


@pytest.mark.parametrize("run", ["calibrate-1", "judge-1", "repeat-1"])
def test_a_finished_run_whose_file_changed_is_not_taken_silently(run, first, tmp_path):
    """끝난 run 폴더의 답 하나가 바뀌었다. 다시 부른 리허설은 그것을 다시 돌지 않고 말한다."""
    out = called_again(first, tmp_path / "run")
    path = sorted((out / run).glob("spk1_*_write_*/results/answers/*.jsonl"))[0]
    before = path.read_bytes()
    path.write_bytes(before.replace(b'"output":"', b'"output":" ', 1))
    assert path.read_bytes() != before
    done = process("experiments.p1.spk1.rehearse", "--out", out, *SHAPE)
    assert done.returncode == 1, done.stdout[-3000:] + done.stderr[-3000:]
    folder = path.parents[2].name
    problems = load(out / "rehearsal.json")["problems"]
    assert len([one for one in problems if one.startswith(f"{run}/{folder}: ")]) == 1, problems
    assert "mismatched" in problems[0] and f"answers/{path.name}" in problems[0]
    assert not list(out.glob("*-2"))  # 새 run 폴더가 없다


def test_an_unchanged_rehearsal_called_again_passes(first, tmp_path):
    out = called_again(first, tmp_path / "run")
    done = process("experiments.p1.spk1.rehearse", "--out", out, *SHAPE)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
    assert load(out / "rehearsal.json")["problems"] == []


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


def branch_folder(run: Path, name: str, checked: bool, tensors: bool) -> None:
    folder = run / WRITE_SHARD / "results/branches" / name
    folder.mkdir(parents=True)
    (folder / "meta.json").write_text(json.dumps({"restore_check": {} if checked else None}))
    if tensors:
        (folder / "branch.safetensors").write_bytes(b"")


@pytest.mark.parametrize(
    "tensors, planned, problems",
    [
        ((True, True), 2, []),
        ((True, False), 2, ["텐서를 저장한 가지: 2, 파일 1, 계획 2"]),
        ((True, True), 3, ["텐서를 저장한 가지: 2, 파일 2, 계획 3"]),
    ],
    ids=["as planned", "a missing file", "another number"],
)
def test_the_stored_branches_are_counted_by_hand(tensors, planned, problems, tmp_path):
    """복원 검사를 적은 가지 둘과 적지 않은 가지 하나."""
    for number, one in enumerate(tensors):
        branch_folder(tmp_path, f"stored-{number}", True, one)
    branch_folder(tmp_path, "not-stored", False, False)
    report, found = rehearse.stored_report([tmp_path / WRITE_SHARD], planned)
    assert found == problems and report == {"with_tensors": sum(tensors), "planned": planned}


@pytest.mark.parametrize("calls", [4, 3])
def test_the_main_generations_are_one_by_one_by_hand(calls, tmp_path):
    """본 판정 질문 넷에 생성 호출이 넷이나 셋이다. 다른 수는 모두 계획과 같다."""
    folder = tmp_path / WRITE_SHARD / "results"
    folder.mkdir(parents=True)
    done = {"done": {"generations": 4}, "not_done": {}, "planned": {"generations": 4}}
    main = {"questions": 4, "generate_calls": calls, "forward_calls": 9}
    (folder / "counts.json").write_text(json.dumps({**done, "counters": {"main": main}}))
    (tmp_path / "stage.json").write_text(json.dumps({**done, "finished_shards": 1}))
    planned = {"counts": {"generations": 4}, "outside": {}, "shard_count": 1,
               "stored_branches": {"s135": 0}}  # fmt: skip
    problems = rehearse.run_report(tmp_path, planned)[1]
    assert problems == ([] if calls == 4 else ["본 판정 생성이 하나씩이 아니다"])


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


def answer_file(run: Path, shard_id: str = WRITE_SHARD) -> Path:
    return run / shard_id / "results/answers" / f"{shard_id}.jsonl"


def branch_record(run: Path, branch_id: str, shard_id: str = WRITE_SHARD) -> Path:
    return run / shard_id / "results/branches" / branch_id / "meta.json"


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


def picked(run: Path, reading: str, condition: str, shard_id: str = WRITE_SHARD) -> dict:
    """그 판독과 조건의 첫 본 질문의 행."""
    for row in rehearse.answers(run / shard_id):
        kind = row["question_id"].rpartition("/")[2]
        if (row["reading"], row["condition"], kind) == (reading, condition, "diff"):
            return row
    raise AssertionError((reading, condition))


def rename_branch(run: Path, row: dict, branch_id: str, shard_id: str = WRITE_SHARD) -> None:
    """행 하나의 가지 id만 바꾼다. 다른 자리와 다른 행의 bytes는 그대로다."""
    path = answer_file(run, shard_id)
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


# 이름 -> v5 가지의 기록에 적힌 조각들에서 바꾼 것(번호는 1부터, 6은 정정이다)
OTHER_PIECES = {
    "one piece": lambda pieces: pieces[:1],
    "the correction too": lambda pieces: pieces,
    "no piece": lambda pieces: [],
    "another order": lambda pieces: [pieces[1], pieces[0], *pieces[2:5]],
}


@pytest.mark.parametrize("name", OTHER_PIECES)
def test_a_snapshot_recorded_with_other_pieces_is_misrouted(name, first, cumulative, tmp_path):
    """v5의 행은 다섯 조각을 차례로 쓴 가지의 답이어야 한다. v6의 여섯 조각은 그대로 맞는다."""
    run = copied_run(cumulative, tmp_path / "run")
    branch_id = picked(run, "v5", "write")["branch_id"]
    context = ids.parse_branch_id(branch_id).context
    pieces = [f"{context}/{one}" for one in ("p1", "p2", "p3", "p4", "p5", "r1")]
    path = branch_record(run, branch_id)
    meta = load(path)
    assert meta["source_root_ids"] == pieces[:5]
    last = load(branch_record(run, branch_id.removesuffix("/v5") + "/v6"))
    assert last["source_root_ids"] == pieces
    asked = sum(row["branch_id"] == branch_id for row in rehearse.answers(run / WRITE_SHARD))
    meta["source_root_ids"] = OTHER_PIECES[name](pieces)
    path.write_text(json.dumps(meta))
    reseal(run / WRITE_SHARD)
    found = report_of(wiring(first / "worlds", run), 1)
    assert found["misrouted"] == asked > 10 and found["rows_without_branch_record"] == 0
    assert all(branch_id in one for one in found["first_misrouted"])

    path.unlink()  # 기록이 없으면 앞처럼 센다
    reseal(run / WRITE_SHARD)
    found = report_of(wiring(first / "worlds", run), 0)
    assert (found["misrouted"], found["rows_without_branch_record"]) == (0, asked)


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


def test_the_wiring_of_a_repeat_is_checked(first, tmp_path):
    """되풀이의 shard에는 본 판정의 행만 있다. 세계 폴더는 되풀이 세계의 것만 준다."""
    worlds = tmp_path / "worlds"
    shutil.copytree(first / "worlds" / REPEATED, worlds / REPEATED)
    found = report_of(wiring(worlds, first / "repeat-1"), 0)
    assert found == {
        "checked_rows": dict.fromkeys(ids.CONDITIONS, 800), "misrouted": 0, "first_misrouted": [],
        "rows_without_branch_record": 0, "shards_not_checked": [],
    }  # fmt: skip
    assert found["checked_rows"] == counted(first / "repeat-1")

    run = copied_run(first / "repeat-1", tmp_path / "run")
    row = picked(run, "solo", "write", REPEATED_SHARD)
    branch_id = other_piece(row)
    assert branch_record(run, branch_id, REPEATED_SHARD).is_file()  # 실제로 있는 가지다
    rename_branch(run, row, branch_id, REPEATED_SHARD)
    found = report_of(wiring(worlds, run), 0)
    assert found["shards_not_checked"] == [REPEATED_SHARD] and found["misrouted"] == 0
    assert found["checked_rows"] == {"base": 800, "ctx": 800}

    reseal(run / REPEATED_SHARD)
    found = report_of(wiring(worlds, run), 1)
    assert found["misrouted"] == 1 and found["shards_not_checked"] == []
    assert found["checked_rows"] == dict.fromkeys(ids.CONDITIONS, 800)
    assert found["first_misrouted"][0].startswith(f"{row['question_id']} solo write: ")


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

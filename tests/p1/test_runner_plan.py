"""`plan`: shard 목록과 호출 수가 README.md 8절의 표와 같은가, 시간의 어림을 언제 내는가."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from experiments.p1.spk1.common import codehash, ids
from experiments.p1.spk1.judge import eta
from experiments.p1.spk1.runner import __main__ as command
from experiments.p1.spk1.runner import plan
from tests.p1.test_world_common import table

README = (codehash.REPO_ROOT / "experiments/p1/spk1/README.md").read_text(encoding="utf-8")
COSTS = README[README.index("## 8. ") :]
BASES = ["s135", "s360"]
WORLDS = [f"toy1-main-{seed}" for seed in (2000, 2001, 2002)]


def number(cell: str) -> int:
    return int(re.match(r"[\d,]+", cell).group().replace(",", ""))


def show(capsys, *arguments) -> dict:
    assert command.main(["plan", *map(str, arguments)]) == 0
    return json.loads(capsys.readouterr().out)


def triple(found: dict) -> tuple[int, int, int]:
    return tuple(found["counts"][name] for name in plan.COUNTED)


# --- 수 ----------------------------------------------------------------------------------


def test_the_totals_are_those_of_the_readme(capsys):
    found = show(capsys)
    rows = {row[0]: tuple(map(number, row[1:])) for row in table(README, "합계")[:3]}
    assert list(rows.values()) == [
        (7392, 112800, 9280), (1960, 9200, 5376), (2520, 11600, 6912),
    ]  # fmt: skip
    seven, nine = found["calibration"]
    assert (seven["etas"], nine["etas"]) == (7, 9)
    assert [triple(one) for one in (found["judgement"], seven, nine)] == list(rows.values())
    assert found["judgement"]["shard_count"] == len(found["judgement"]["shards"]) == 26
    # 보정: 기반마다 일반 글, 대조, k 셋 × η의 수
    assert (seven["shard_count"], nine["shard_count"]) == (2 * (2 + 21), 2 * (2 + 27))


def test_the_plan_of_one_base(capsys):
    found = show(capsys, "--bases", "s135")["judgement"]
    assert triple(found) == (3696, 56400, 4640) and found["shard_count"] == 13


def test_the_rows_of_the_table_of_one_base_and_one_world():
    rows = {row[0]: number(row[2]) for row in table(README, "항목(기반 하나, 판정 세계 하나)")}
    write = {k: plan.shard_counts(f"spk1_s135_{WORLDS[0]}_write_k{k}", "judgement") for k in
             (1, 3, 10)}  # fmt: skip
    control = plan.shard_counts(f"spk1_s135_{WORLDS[0]}_control", "judgement")
    assert sum(one["write_steps"] for one in write.values()) == (
        rows["쓰기: 조각 직후"] + rows["쓰기: 누적"]
    )
    assert control["generations"] == rows["생성: 쓰기 없음"] + rows["생성: 문맥에 넣기"]
    each = rows["생성: 쓰기(k마다)"] + rows["생성: 틀린 조각(k마다)"]
    assert {one["generations"] for one in write.values()} == {each} == {2840 + 1880}
    assert control["generations"] + 3 * each == rows["생성 합"]
    texts = sum(one["general_text"] for one in write.values())
    assert texts == rows["일반 글 forward(256 token)"]
    assert sum(one["reconstruction"] for one in write.values()) == rows["조각의 재현 forward"]


def test_the_calls_outside_the_table_are_shown_apart(capsys):
    found = show(capsys)
    assert found["judgement"]["outside"] == {
        "function_check": 2 * 26, "restore_check": 2 * 1008, "reconstruction": 2 * 3 * 120,
    }  # fmt: skip
    for one in found["calibration"]:
        assert one["outside"] == {
            "function_check": 2 * one["shard_count"], "empty_general_text": 64,
        }  # fmt: skip
        assert "empty_general_text" not in one["counts"]
    (row,) = [r for r in table(COSTS, "항목") if r[0] == "보정의 빈 가지 일반 글 기준"]
    assert number(row[2]) == 64


def test_the_stored_branches(capsys):
    """기반마다 세계 3 × k 3 × (누적 48 + 조각 직후 8)."""
    assert show(capsys)["judgement"]["stored_branches"] == dict.fromkeys(BASES, 504)
    assert plan.stored_branches(f"spk1_s135_{WORLDS[0]}_write_k3") == 56
    assert plan.stored_branches("spk1_s135_toy1-cal-1000_write_k3_eta0p1") == 0
    assert plan.stored_branches(f"spk1_s135_{WORLDS[0]}_control") == 0


def test_a_part_of_the_plan(capsys):
    found = show(capsys, "--bases", "s360", "--world-seeds", 2001, "--k", 3)["judgement"]
    assert found["shards"] == [
        "spk1_s360_empty_general-text", f"spk1_s360_{WORLDS[1]}_control",
        f"spk1_s360_{WORLDS[1]}_write_k3",
    ]  # fmt: skip
    assert triple(found) == (264, 1800 + 2840 + 4720, 32 + 512)


@pytest.mark.parametrize(
    "skip, control, write", [(0, 4640, 4720), (1, 4640, 3720), (2, 3040, 2920), (3, 1760, 1760)]
)
def test_what_is_left_out_for_the_budget(skip, control, write):
    """README.md 8절의 순서로만 뺀다. 쓰기, 일반 글, 저장하는 가지는 그대로다."""
    full = plan.shard_counts(f"spk1_s135_{WORLDS[0]}_write_k3", "judgement")
    found = plan.shard_counts(f"spk1_s135_{WORLDS[0]}_write_k3", "judgement", skip=skip)
    base = plan.shard_counts(f"spk1_s135_{WORLDS[0]}_control", "judgement", skip=skip)
    assert (base["generations"], found["generations"]) == (control, write)
    assert {**found, "generations": 0} == {**full, "generations": 0}
    for condition in ids.CONDITIONS:
        assert plan.asks("judgement", ("solo", "diff"), condition, skip)
    names = "누적 판독의 틀린 조각, 같은 표면, 누적 판독"
    assert ", ".join(plan.SKIP_ORDER) == names and f"{names}의 순서로 생성을 뺀다" in README


def test_every_step_size_the_rule_can_ask_for_is_known():
    found = plan.reachable_etas()
    for start in ("0.0001", "0.001", "0.01", "1", "100", "1000", "10000"):
        for factor in (1, *eta.NARROW):
            assert float(eta.Decimal(start) * factor) in found
    # 십의 거듭제곱 아홉과, 그 0.3배와 3배(서로 겹쳐 열)
    assert len(found) == 9 + 10


def test_the_repeat_worlds_are_for_a_later_round(capsys):
    assert command.main(["plan", "--world-seeds", "2003"]) == 2
    assert "뒤 라운드" in capsys.readouterr().err
    assert command.main(["plan", "--world-seeds", "1000"]) == 2


def test_the_plan_does_not_load_torch():
    code = (
        "import sys; from experiments.p1.spk1.runner.__main__ import main; main(['plan']);"
        "sys.exit('torch' in sys.modules or 'transformers' in sys.modules)"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=codehash.REPO_ROOT, capture_output=True)
    assert done.returncode == 0


# --- 시간의 어림 ---------------------------------------------------------------------------

SECONDS = {"write_step": 0.5, "generation": 0.25, "general_text": 0.125}


def measurement(**changes) -> dict:
    rows = [
        {
            "item": item, "base": base, "revision": ids.BASES[base].revision, "dtype": "fp32",
            "device": "cuda", "batch": 1, "repeats": 50, "discarded": False,
            "counts_as_evidence": True, "seconds": seconds, **changes,
        }
        for base in BASES
        for item, seconds in SECONDS.items()
    ]  # fmt: skip
    return {"counts_as_evidence": True, "rows": rows}


def with_measurement(capsys, tmp_path: Path, record, *more) -> dict:
    path = tmp_path / "measured.json"
    path.write_text(record if isinstance(record, str) else json.dumps(record))
    return show(capsys, "--measurement", path, *more)["judgement"]


def test_an_estimate_is_only_from_a_measurement_that_counts(capsys, tmp_path):
    found = with_measurement(capsys, tmp_path, measurement())
    one = 3696 * 0.5 + 56400 * 0.25 + 4640 * 0.125
    assert found["time"]["어림"] == dict.fromkeys(BASES, round(one))
    assert "어림" in found["time"]["note"] and triple(found) == (7392, 112800, 9280)
    assert "time" not in show(capsys)["judgement"]


def _rehearsal():
    return {**measurement(), "counts_as_evidence": False}


def _without_the_mark():
    record = measurement()
    del record["counts_as_evidence"]
    return record


def _row_without_the_mark():
    record = measurement()
    del record["rows"][4]["counts_as_evidence"]
    return record


def _of_a_tiny_model():
    return measurement(revision=ids.TINY_MODEL_REVISION, counts_as_evidence=False)


REFUSED = {
    "리허설": (_rehearsal, "counts_as_evidence"),
    "소형 모델": (_of_a_tiny_model, "revision"),
    "표시가 빠졌다": (_without_the_mark, "counts_as_evidence"),
    "행의 표시가 빠졌다": (_row_without_the_mark, "counts_as_evidence"),
    "버린 측정": (lambda: measurement(discarded=True), "버린 측정"),
    "버렸는지 모른다": (lambda: measurement(discarded=None), "버린 측정"),
    "revision이 다르다": (lambda: measurement(revision="1" * 40), "revision"),
    "GPU가 아니다": (lambda: measurement(device="cpu"), "GPU"),
    "반복을 줄였다": (lambda: measurement(repeats=5), "반복"),
    "fp16이다": (lambda: measurement(dtype="fp16"), "fp32"),
    "행이 없다": (lambda: {"counts_as_evidence": True, "rows": []}, "0개"),
    "JSON이 아니다": (lambda: "not json", "counts_as_evidence"),
}


@pytest.mark.parametrize("what", REFUSED)
def test_no_estimate_from_anything_else(what, capsys, tmp_path):
    make, why = REFUSED[what]
    found = with_measurement(capsys, tmp_path, make())
    assert set(found["time"]) == {"refused"} and why in " ".join(found["time"]["refused"])
    assert triple(found) == (7392, 112800, 9280)


def test_only_the_bases_of_the_plan_need_a_measurement(capsys, tmp_path):
    record = measurement()
    record["rows"] = [row for row in record["rows"] if row["base"] == "s135"]
    found = with_measurement(capsys, tmp_path, record, "--bases", "s135")
    assert list(found["time"]["어림"]) == ["s135"]
    assert "refused" in with_measurement(capsys, tmp_path, record)["time"]


# --- 문서 --------------------------------------------------------------------------------


def test_the_documents_do_not_depend_on_a_batch_check():
    criteria = (codehash.REPO_ROOT / "experiments/p1/spk1/criteria.md").read_text(encoding="utf-8")
    for text in (README, criteria):
        assert "batch 동등성" not in text and "batch 대조" not in text
    assert "하나씩 한다(batch 1, padding 없음)" in README
    assert "본 판정 생성은 1로 정해져 있다" in README

"""옮긴 예측의 확인과 합치기(docs/22 C4). 세계는 ex-f1과 ex-f2의 실제 파일이다.

문서 렌더링의 `base`는 in에서 F1-q2를, near에서 F1-q1·q4·q5를 물은 뒤 뒤 칸으로 옮긴다. 고장은 정상 run의
`carried.jsonl`을 고쳐 심는다: 그 파일은 `DONE` 뒤에 생기므로 목록에 없다.
"""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from fcl.bench.arms import carry
from fcl.bench.eval import report, score
from fcl.contracts import canon, scoring
from fcl.contracts.errors import LEDGER_MISMATCH, ContractError
from tests.p0.test_eval_score import (
    Breaking,
    Harness,
    append,
    copy_run,
    counted,
    edit_json,
    f1,
    good,
    good_base,
    play,
    rows_of,
    scored,
    worlds,
)

__all__ = ["f1", "good", "good_base", "worlds"]  # 함께 쓰는 fixture

CARRIED = [
    ("F1-q2", "near", "in"),
    ("F1-q1", "over2", "near"),
    ("F1-q2", "over2", "in"),
    ("F1-q4", "over2", "near"),
    ("F1-q5", "over2", "near"),
]


def write_lines(run, lines):
    """형식 검사 없이 쓴다."""
    names = ("item_id", "tier", "source_tier")
    data = b"".join(canon.json_bytes(dict(zip(names, line))) + b"\n" for line in lines)
    (run / "carried.jsonl").write_bytes(data)


def test_the_carried_answers_are_scored_in_the_later_tier(tmp_path, f1):
    run = play(tmp_path, f1, arm="base", answers={"F1-q1": "glowed", "F1-q5": "rang"})
    lines = [json.loads(line) for line in (run / "carried.jsonl").read_bytes().splitlines()]
    assert [(line["item_id"], line["tier"], line["source_tier"]) for line in lines] == CARRIED
    result, meta = scored(run, f1)
    # q1과 q5의 틀린 답이 over2에서도 틀리다. 그 밖은 정답이다
    assert counted(result) == {
        "in": {"combine": (1, 1)},
        "near": {"recall": (0, 1), "combine": (1, 1), "transfer": (1, 1), "unknown": (0, 1)},
        "over2": {"recall": (0, 1), "combine": (1, 1), "revise": (2, 2), "transfer": (1, 1),
                  "unknown": (1, 2)},
    }  # fmt: skip
    assert result["ledger_match"] is True and result["invalid_reasons"] == []
    assert result["carried_sha256"] == canon.sha256_file(run / "carried.jsonl")
    assert meta["carried_items"] == {"near": 1, "over2": 4}
    assert (meta["evidence_eligible"], meta["question_match"]) == (True, True)
    append(run, f1, tmp_path / "ledger.tsv")
    assert rows_of(tmp_path / "ledger.tsv")[0]["status"] == "OK"


@pytest.mark.parametrize("mode", ["gen", "choice-pmi"])
def test_only_the_tier_of_a_carried_prediction_changes(tmp_path, f1, mode):
    run = play(tmp_path, f1, arm="base", mode=mode, answers={"F1-q2": ("", "shrank")}
               if mode == "gen" else None)  # fmt: skip
    outcome = score.evaluate(run, f1 / "oracle", mode)
    world = score.World(f1, "doc")
    own = scoring.read_predictions(run / scoring.PREDICTIONS_FILE)
    made, reasons = score.merge_carried(
        outcome.run, world, carry.read_carried(run / "carried.jsonl"), own, chat_template=False
    )
    assert reasons == []
    first = own[0]
    assert (first.item_id, first.tier) == ("F1-q2", "in")
    assert made[0] == replace(first, tier="near") and made[2] == replace(first, tier="over2")
    assert (first.retry_texts != ()) == (mode == "gen")
    assert (first.logprobs_by_option is not None) == (mode == "choice-pmi")


def without(*dropped):
    return [line for line in CARRIED if line not in dropped]


FAULTS = {
    # F1-q3은 near에서 묻지 않는다
    "item not asked there": ([*CARRIED[1:], ("F1-q3", "over2", "near")], "near 칸에서 묻는 문항"),
    # near의 F1-q2는 옮겨서 생긴 것이다
    "middle tier": ([*without(CARRIED[2]), ("F1-q2", "over2", "near")], "carried.jsonl을 쓸 수 없음"),
    "middle tier alone": (
        [*without(CARRIED[0], CARRIED[2]), ("F1-q2", "over2", "near")],
        "near 칸에 runtime의 예측이 없음",
    ),
    "same tier": ([*without(CARRIED[0]), ("F1-q2", "near", "near")], "carried.jsonl을 쓸 수 없음"),
    "empty": ([], "carried.jsonl을 쓸 수 없음"),
}


@pytest.mark.parametrize(("lines", "reason"), FAULTS.values(), ids=FAULTS)
def test_a_wrong_line_is_invalid(tmp_path, f1, good_base, lines, reason):
    run = copy_run(good_base, tmp_path)
    write_lines(run, lines)
    result, meta = scored(run, f1, code=3)
    assert any(reason in found for found in result["invalid_reasons"])
    assert result["carried_sha256"] == canon.sha256_file(run / "carried.jsonl")
    assert meta["evidence_eligible"] is False


def test_the_source_needs_an_answer_of_the_runtime(tmp_path, f1):
    run = play(tmp_path, f1, arm="base", backend=Breaking)  # near의 F1-q4가 실패했다
    result, _ = scored(run, f1, code=3)
    reasons = result["invalid_reasons"]
    assert "옮긴 기록의 4번째 줄(F1-q4): 가져온 near 칸에 runtime의 예측이 없음" in reasons
    assert [result["tiers"][tier]["missing"] for tier in ("near", "over2")] == [["F1-q4"]] * 2


def test_an_item_that_was_asked_again_is_not_carried(tmp_path, f1):
    harness = Harness(tmp_path, f1, arm="base")
    planned = harness.asked_in
    harness.asked_in = lambda tier: [*planned(tier), *(["F1-q1"] if tier == "over2" else [])]
    result, meta = scored(harness.play(), f1, code=3)
    reasons = result["invalid_reasons"]
    assert "옮긴 기록의 2번째 줄(F1-q1): over2 칸에 runtime의 예측이 따로 있음" in reasons
    assert meta["ledger_checks"]["asked_items"] is True
    assert meta["carried_items"] == {"near": 1, "over2": 3}


def test_an_arm_that_reads_the_pieces_carries_nothing(tmp_path, f1, good):
    run = copy_run(good, tmp_path)
    write_lines(run, [("F1-q2", "near", "in")])
    result, _ = scored(run, f1, code=3)
    assert "옮긴 기록의 1번째 줄(F1-q2): 예측을 옮기지 않는 arm임" in result["invalid_reasons"]


def test_a_dropped_line_leaves_a_missing_item(tmp_path, f1, good_base):
    run = copy_run(good_base, tmp_path)
    write_lines(run, without(CARRIED[3]))
    result, meta = scored(run, f1, code=3)
    assert result["tiers"]["over2"]["missing"] == ["F1-q4"]
    assert "MISSING_ITEMS" in result["invalid_reasons"]
    assert meta["ledger_checks"]["asked_items"] is False


def test_the_two_requests_are_compared_byte_by_byte(f1, good_base):
    def request(arm, pieces, question, mode, *, chat_template):
        """칸마다 다른 bytes를 내는 시험용 함수. 실제 `base`의 요청은 칸이 달라도 같다."""
        return b"%d %s" % (len(pieces), question.item_id.encode())

    outcome = score.evaluate(good_base, f1 / "oracle", "gen", request=request)
    reasons = outcome.result["invalid_reasons"]
    assert sum("두 칸의 요청이 byte로 같지 않음" in reason for reason in reasons) == len(CARRIED)
    assert score.evaluate(good_base, f1 / "oracle", "gen").result["invalid_reasons"] == []


def test_a_tier_that_could_be_carried_whole_is_asked_again(tmp_path, worlds):
    """ex-f2의 관측 렌더링은 near와 over2의 문항이 같다."""
    run = play(tmp_path, worlds / "ex_f2", arm="base", rendering="obs")
    result, meta = scored(run, worlds / "ex_f2")
    assert result["ledger_match"] is True
    # in 칸의 문항은 F2-q5 하나다(F2-q4의 근거는 p06까지라 near부터다)
    assert meta["carried_items"] == {"near": 1} and meta["reasked_tiers"] == ["over2"]


def _partial_reask(tmp_path, worlds):
    world = worlds / "ex_f2"
    harness = Harness(tmp_path, world, arm="base", rendering="obs")
    planned = harness.asked_in
    destination = planned("over2")
    assert "F2-q4" in destination and "F2-q4" in planned("near")
    harness.asked_in = lambda tier: [
        item for item in planned(tier) if (tier, item) != ("over2", "F2-q4")
    ]
    run = harness.play()
    rows = list(carry.read_carried(run / carry.CARRIED_FILE))
    carry.write_carried(run / carry.CARRIED_FILE, [*rows, carry.Carried("F2-q4", "over2", "near")])
    return run, world


def test_partial_carry_in_an_all_reasked_tier_is_invalid(tmp_path, worlds):
    run, world = _partial_reask(tmp_path, worlds)
    outcome = score.evaluate(run, world / "oracle", "gen")
    assert any("옮김 계획에 없는" in reason for reason in outcome.result["invalid_reasons"])
    assert outcome.meta["ledger_checks"]["asked_items"] is False
    assert outcome.result["carried_sha256"] == canon.sha256_file(run / "carried.jsonl")
    active = copy_run(run, tmp_path / "active")
    (active / "DONE").unlink()
    interim = score.evaluate(active, world / "oracle", "gen", interim=True)
    assert "over2" not in interim.result["tiers"]


def test_rejected_rows_do_not_count_as_carried_in_score_or_report(tmp_path, worlds):
    run, world = _partial_reask(tmp_path, worlds)
    _, meta = scored(run, world, code=3)
    assert meta["carried_items"] == {"near": 1}
    assert report.describe_run(run)["tiers"]["over2"]["carried_items"] == 0
    assert score.evaluate(run, world / "oracle", "gen").carried == {"near": ["F2-q5"]}


def test_report_rejects_a_count_added_for_a_rejected_carry(tmp_path, worlds):
    run, world = _partial_reask(tmp_path, worlds)
    _, meta = scored(run, world, code=3)
    assert meta["carried_items"] == {"near": 1}
    original = report.describe_run(run)
    assert original["tiers"]["over2"]["carried_items"] == 0

    sealed = {
        name: (run / name).read_bytes()
        for name in ("result.json", "DONE", "carried.jsonl")
    }
    edit_json(run / score.SCORE_META_FILE, carried_items__over2=1)

    with pytest.raises(ContractError) as rejected:
        report.describe_run(run)
    assert (rejected.value.code, rejected.value.message) == (
        LEDGER_MISMATCH, "report: score metadata does not match the verified score",
    )
    assert {name: (run / name).read_bytes() for name in sealed} == sealed


def test_old_partial_carry_score_cannot_be_reused(tmp_path, worlds):
    run, world = _partial_reask(tmp_path, worlds)
    scored(run, world, code=3)
    edit_json(run / score.SCORE_META_FILE, schema_version="fcl.score-meta/v2")
    with pytest.raises(score.ScoringFilesFormatError, match="schema_version"):
        score.check_scored(score.integrity.open_run(run))

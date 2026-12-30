"""η를 고르는 규칙과 보정 관문(criteria.md 4절)."""

from __future__ import annotations

import copy
import itertools
import json
import math
from decimal import Decimal as D
from fractions import Fraction as F

import pytest

from experiments.p1.spk1.common import ids
from experiments.p1.spk1.judge import eta
from experiments.p1.spk1.judge.score import World
from tests.p1 import test_judge_common as common
from tests.p1.test_judge_common import (
    CAL_SEEDS,
    answer,
    make_world,
    output_of,
    text_rows,
    value_or_error,
)

INF = math.inf


def one(value: str, ppl: float, correct=50, logprob=-2.0, diverged=()) -> eta.Candidate:
    """`ppl`은 ΔPPL이다(+2%는 0.02)."""
    return eta.Candidate(D(value), correct, 200, logprob, 1 + ppl, tuple(diverged))


def drive(outcome) -> tuple[eta.Step, list[str]]:
    """규칙이 돌리라는 것을 돌려 가며 끝까지 간다. (마지막 상태, 돌린 순서)."""
    results, order = {}, []
    for _ in range(10):
        state = eta.step(results)
        if not state.to_run:
            return state, order
        for value in state.to_run:
            text = eta.decimal_text(value)
            order.append(text)
            results[value] = outcome(text)
    raise AssertionError("the rule does not end")


FIRST = ["0.01", "0.1", "1", "10", "100"]


def test_the_first_grid_and_the_two_factors_are_decimal():
    assert [eta.decimal_text(value) for value in eta.FIRST_GRID] == FIRST
    state, order = drive(lambda text: one(text, 0, correct=90 if text == "0.1" else 50))
    assert order == [*FIRST, "0.03", "0.3"]
    assert D("0.1") * eta.NARROW[1] == D("0.3") and 0.1 * 3 != 0.3
    assert ids.write_settings(eta=float("0.3"))["eta"] == 0.3
    assert eta.decimal_text(state.chosen.eta) == "0.1"


def test_a_tie_of_the_perplexity_widens_toward_the_smaller_step():
    ppl = {"0.01": 0.02, "100": 0.02, "0.001": 0.005}
    state, order = drive(lambda text: one(text, ppl.get(text, 0.03)))
    assert order == [*FIRST, "0.001", "0.0001", "0.0003", "0.003"]
    assert (eta.decimal_text(state.chosen.eta), state.branch) == ("0.001", "가")


def test_a_diverged_branch_breaks_a_tie_of_the_accuracy():
    def outcome(text):
        if text == "0.1":
            return one(text, 0.0, correct=80, logprob=-INF, diverged=["b"])
        return one(text, 0.0, correct=80 if text == "1" else 40)

    state, order = drive(outcome)
    assert eta.decimal_text(state.chosen.eta) == "1"
    assert order == [*FIRST, "0.3", "3"]


def test_without_a_finite_perplexity_the_smallest_step_is_chosen():
    state, order = drive(lambda text: one(text, INF, logprob=-INF))
    assert order == [*FIRST, "0.001", "0.0001", "0.00003", "0.0003"]
    assert (eta.decimal_text(state.chosen.eta), state.branch) == ("0.00003", "다")


@pytest.mark.parametrize(
    "best, tail",
    [
        ("1", ["0.3", "3"]),  # 가운데: 7개
        ("100", ["1000", "30", "300"]),  # 한 번 넓히기: 8개
        ("0.01", ["0.001", "0.003", "0.03"]),
        ("1000", ["1000", "10000", "300", "3000"]),  # 두 번 넓히기: 9개
        ("10000", ["1000", "10000", "3000", "30000"]),
        ("0.0001", ["0.001", "0.0001", "0.00003", "0.0003"]),
    ],
)
def test_the_steps_that_are_run(best, tail):
    """정답률이 `best`에서 가장 높고 거기서 멀수록(자릿수로) 낮은 결과."""
    peak = math.log10(float(best))
    state, order = drive(
        lambda text: one(text, 0, 100 - round(9 * abs(math.log10(float(text)) - peak)))
    )
    assert order == [*FIRST, *tail]
    assert eta.decimal_text(state.chosen.eta) == best


def test_the_rule_reads_accuracy_then_logprob_then_the_smaller_step():
    best = eta.best([one("1", 0.0, 80, -2.0), one("10", 0.01, 81, -9.0), one("100", 0.02, 99)])
    assert (best[0].eta, best[1]) == (D("10"), "가")
    assert eta.best([one("1", 0, 80, -2.0), one("10", 0, 80, -1.0)])[0].eta == D("10")
    assert eta.best([one("10", 0, 80, -2.0), one("1", 0, 80, -2.0)])[0].eta == D("1")
    assert eta.best([one("10", 0, 80, -INF), one("1", 0, 80, -INF)])[0].eta == D("1")
    # (나)는 정답률을 보지 않는다
    assert eta.best([one("1", 0.05, 199), one("10", 0.04, 1)]) == (one("10", 0.04, 1), "나")
    assert eta.best([one("10", 0.04), one("1", 0.04), one("0.1", INF)])[0].eta == D("1")
    # 1.01은 조건을 채운다
    assert eta.Candidate(D("1"), 1, 200, -1.0, 1.01).passed
    assert not eta.Candidate(D("1"), 1, 200, -1.0, 1.0100000000000002).passed


def test_the_choice_without_the_perplexity_condition_is_kept_separately():
    strong = {"100": 150, "10": 120}

    def outcome(text):
        return one(text, 0.5 if float(text) >= 10 else 0.0, correct=strong.get(text, 60))

    state, _ = drive(outcome)
    assert (eta.decimal_text(state.chosen.eta), state.chosen.correct) == ("0.00003", 60)
    without = state.without_perplexity
    assert (eta.decimal_text(without.eta), without.accuracy) == ("100", F(3, 4))


def test_the_result_does_not_depend_on_the_order_and_ignores_unplanned_steps():
    state, order = drive(lambda text: one(text, 0, correct=90 if text == "1" else 50))
    results = {D(text): one(text, 0, correct=90 if text == "1" else 50) for text in order}
    results[D("7")] = one("7", 0, correct=200)
    for turned in (results, dict(reversed(results.items()))):
        again = eta.step(turned)
        assert (again.chosen, again.unplanned) == (state.chosen, (D("7"),))
        assert again.without_perplexity == state.without_perplexity


def test_only_the_missing_steps_are_asked_for():
    results = {D(text): one(text, 0) for text in ("0.01", "1", "100")}
    assert eta.step(results).to_run == (D("0.1"), D("10"))
    assert eta.step(results).chosen is None


# --- 관문 ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "base, ctx, failed, conditions",
    [
        (46, 160, 0, ["바닥이 높다"]),
        (20, 59, 0, ["천장이 낮다", "이름 없는 바닥 위의 천장이 낮다"]),
        (20, 69, 0, ["이름 없는 바닥 위의 천장이 낮다"]),
        (20, 160, 41, ["형식이 맞지 않는다"]),
        (45, 85, 40, []),
        (45, 84, 0, ["천장이 낮다"]),
        (0, 70, 0, []),
    ],
)
def test_the_gate(base, ctx, failed, conditions):
    assert eta.Gate(200, base, ctx, failed).conditions == conditions


# --- 행에서 셈하기 -------------------------------------------------------------------------

CAL = make_world(1000, "cal", 2)
QUESTIONS = [question for questions in CAL.main.values() for question in questions]


def control(base=20, ctx=160, failed=0) -> list[dict]:
    """앞의 `base`, `ctx`개를 맞히고 `ctx`의 마지막 `failed`개는 형식 실패다."""
    found = []
    for n, question in enumerate(QUESTIONS):
        for condition, count in (("base", base), ("ctx", ctx)):
            label = "correct" if n < count else "other"
            if condition == "ctx" and n >= 200 - failed:
                label = "format_fail"
            output = output_of(CAL, question, label)
            found.append(answer(question, "solo", condition, None, output))
    return found


def test_the_gate_reads_the_two_hundred_main_questions():
    found = eta.gate(CAL, control(46, 160, 7))
    assert (found.questions, found.base, found.ctx, found.ctx_format_fail) == (200, 46, 160, 7)


@pytest.mark.parametrize("condition", ["base", "ctx"])
def test_the_gate_stops_at_a_control_answer_with_nonfinite_logits(condition):
    rows = control()
    row = next(row for row in rows if row["condition"] == condition)
    row["first_logits_finite"] = False
    with pytest.raises(eta.MeasurementError, match=condition):
        eta.gate(CAL, rows)


def test_the_gate_needs_every_answer():
    with pytest.raises(eta.Incomplete):
        eta.gate(CAL, control()[:-1])


def branches(value: str) -> dict[str, str]:
    found = {}
    for piece in CAL.main:
        context, number = ids.parse_piece_id(piece)
        found[piece] = ids.branch_id(
            context, "s135", "down-all-r8", common.write_hash(value), 1, CAL_SEEDS[1000],
            f"solo-p{number}",
        )  # fmt: skip
    return found


def written(correct=60, value="0.1", ratios=(1.0, 1.0, 1.0, 1.0)) -> dict:
    """`eta.candidate`의 인자. 앞의 `correct`개를 맞히고 정답의 log-prob은 -3이다."""
    mine = branches(value)
    rows = [
        answer(
            question, "solo", "write", mine[CAL.questions[question]["pieces"]["solo"][0]],
            output_of(CAL, question, "correct" if n < correct else "rival"),
        )
        for n, question in enumerate(QUESTIONS)
    ]  # fmt: skip
    planned = CAL.plan["general_text_pieces"]
    texts = [
        row
        for piece, ratio in zip(planned, ratios, strict=True)
        for total in [common.total_for(ratio) if math.isfinite(ratio) else INF]
        for row in text_rows(mine[piece], total)
    ]
    return {
        "world": CAL, "eta": D(value), "branches": mine,
        "metas": {branch: {"diverged": False} for branch in mine.values()},
        "answers": rows, "general_text": texts, "empty_total": 0.0,
    }  # fmt: skip


def test_the_four_calibration_branches_of_the_perplexity():
    assert [piece.split("/", 1)[1] for piece in CAL.plan["general_text_pieces"]] == [
        "c0/p1", "c0/p3", "c1/p2", "c1/p4",
    ]  # fmt: skip
    from tests.p1.test_world_common import CAL as NAME
    from tests.p1.test_world_common import world

    assert World(world(NAME)).plan["general_text_pieces"] == CAL.plan["general_text_pieces"]


def listed_otherwise(change) -> World:
    """plan.json의 일반 글을 잴 조각의 목록만 고친 보정 세계."""
    records = copy.deepcopy(common.make_records(1000, "cal", len(CAL.contexts)))
    change(records["plan.json"]["general_text_pieces"])
    return World(records)


@pytest.mark.parametrize(
    "change", [lambda pieces: pieces.append(f"{CAL.id}/c0/r1"), lambda pieces: pieces.pop()]
)
def test_the_ratio_is_that_of_the_registered_branches_whatever_the_plan_lists(change):
    """정정 조각에는 조각 직후 가지가 없다. 목록이 다른 것은 세계를 읽을 때 문제가 된다."""
    given = {**written(ratios=(1.0, 1.0, 1.0, 1.04)), "world": listed_otherwise(change)}
    assert eta.candidate(**given).mean_ratio == pytest.approx(1.01, abs=1e-12)


def test_a_candidate_counts_answers_logprobs_and_the_mean_ratio():
    found = eta.candidate(**written(60, ratios=(1.0, 1.0, 1.0, 1.04)))
    assert (found.correct, found.questions, found.accuracy) == (60, 200, F(3, 10))
    assert found.mean_logprob == -3.0
    assert found.mean_ratio == pytest.approx(1.01, abs=1e-12)
    assert found.diverged == ()


def test_the_larger_of_the_two_forms_is_the_log_probability():
    given = written()
    row = given["answers"][0]
    value = CAL.oracle[row["question_id"]]["answer"]
    row["value_logprobs"] = {**row["value_logprobs"], value: {"lower": -5.0, "capital": -1.0}}
    assert eta.candidate(**given).mean_logprob == pytest.approx((-1.0 - 3.0 * 199) / 200)
    row["value_logprobs"][value] = {"lower": None, "capital": -1.0}
    assert eta.candidate(**given).mean_logprob == -INF


def test_a_calibration_branch_that_diverged_while_writing():
    """질문 20개가 오답이고 평균 log-prob은 −∞다. 네 가지에 들 때만 ΔPPL이 +∞다."""
    for piece, ratio in (("c0/p1", INF), ("c0/p2", 1.0)):
        given = written(200)
        branch = given["branches"][f"{CAL.id}/{piece}"]
        given["metas"][branch] = {"diverged": True}
        given["answers"] = [row for row in given["answers"] if row["branch_id"] != branch]
        given["general_text"] = [r for r in given["general_text"] if r["branch_id"] != branch]
        found = eta.candidate(**given)
        assert (found.correct, found.questions) == (180, 200)
        assert (found.mean_logprob, found.mean_ratio) == (-INF, ratio)
        assert found.diverged == (branch,)


def test_a_calibration_branch_that_diverged_in_a_written_answer():
    given = written(200)
    given["answers"][5]["first_logits_finite"] = False
    found = eta.candidate(**given)
    assert (found.correct, found.mean_logprob, found.mean_ratio) == (180, -INF, INF)


def test_a_nonfinite_text_of_a_calibration_branch_is_an_infinite_ratio():
    found = eta.candidate(**written(ratios=(1.0, INF, 1.0, 1.0)))
    assert (found.mean_ratio, found.diverged, found.passed) == (INF, (), False)


def test_ratios_whose_sum_is_beyond_float64_have_an_infinite_mean():
    given = written()
    large = {given["branches"][piece] for piece in CAL.plan["general_text_pieces"][:2]}
    for row in given["general_text"]:
        if row["branch_id"] in large and row["window"] == 0:
            row["nll_sum"] = 8160 * 709.5  # 비율 약 1.36e308
    found = value_or_error(eta.candidate, **given)
    assert isinstance(found, eta.Candidate), found
    assert (found.mean_ratio, found.diverged, found.passed) == (INF, (), False)


def test_an_incomplete_calibration_is_not_a_result():
    given = written()
    given["answers"].pop()
    with pytest.raises(eta.Incomplete):
        eta.candidate(**given)
    given = written()
    given["general_text"].pop()
    with pytest.raises(eta.Incomplete):
        eta.candidate(**given)


def test_the_choice_stops_at_a_nonfinite_text_of_the_empty_branch():
    given = {**written(), "empty_total": INF}
    with pytest.raises(eta.MeasurementError):
        eta.candidate(**given)


# --- 보정 결과 파일 -----------------------------------------------------------------------


def test_the_step_sizes_are_computed_again_from_the_calibration_file():
    def outcome(k):
        best = {1: "1", 3: "0.1"}[k]
        return lambda text: one(text, INF if float(text) > 5 else 0, 90 if text == best else 50)

    results = {}
    for k in (1, 3):
        order = drive(outcome(k))[1]
        results[k] = {D(text): outcome(k)(text) for text in order}
    record = eta.calibration_record(eta.Gate(200, 20, 160, 0), results)
    record = json.loads(json.dumps(record, allow_nan=False))
    assert eta.chosen_etas(record, [1, 3]) == {1: "1", 3: "0.1"}
    assert [record["k"][k]["chosen"] for k in ("1", "3")] == ["1", "0.1"]
    assert record["k"]["1"]["candidates"][-1]["mean_ratio"] == 1.0
    assert None in [c["mean_ratio"] for c in record["k"]["1"]["candidates"]]
    assert record["k"]["1"]["without_perplexity"]["correct"] == 90

    # 적힌 결론을 바꿔도 다시 셈한 값은 같고, 바탕의 수를 바꾸면 달라진다.
    record["k"]["1"]["chosen"] = "100"
    assert eta.chosen_etas(record, [1, 3])[1] == "1"
    for candidate in record["k"]["1"]["candidates"]:
        candidate["correct"] = 99 if candidate["eta"] == "0.1" else 1
    with pytest.raises(eta.Incomplete):  # 0.1을 좁혀 본 값이 없다
        eta.chosen_etas(record, [1])


def test_a_base_that_stopped_at_the_gate_has_no_step_size():
    values = [*FIRST, "0.3", "3"]
    results = {1: {D(v): one(v, 0, 90 if v == "1" else 50) for v in values}}
    stopped = eta.calibration_record(eta.Gate(200, 46, 160, 0), {})
    assert stopped["gate"]["conditions"] == ["바닥이 높다"]
    assert eta.chosen_etas(stopped, [1]) == "보정 단계에서 걸림"
    ran_anyway = eta.calibration_record(eta.Gate(200, 0, 0, 200), results)
    assert eta.chosen_etas(ran_anyway, [1]) == "보정 단계에서 걸림"
    assert eta.chosen_etas(ran_anyway, [1], rehearsal=True) == {1: "1"}


@pytest.mark.parametrize("k", ["1", "3"])
def test_the_values_of_every_step_count_are_read(k):
    """판정이 쓰지 않는 k의 값이나, 관문에 걸린 기반의 값이라도 말이 되지 않으면 거부한다."""
    values = [*FIRST, "0.3", "3"]
    results = {n: {D(v): one(v, 0, 90 if v == "1" else 50) for v in values} for n in (1, 3)}
    for gate in (eta.Gate(200, 20, 160, 0), eta.Gate(200, 46, 160, 0)):
        record = eta.calibration_record(gate, results)
        eta.chosen_etas(record, [1])
        record["k"][k]["candidates"][2]["questions"] = 0
        with pytest.raises(eta.RecordError, match=f"k = {k}, η 1: 문항 수가 0이다"):
            eta.chosen_etas(record, [1])


def test_a_gate_is_read_from_its_counts():
    gate = eta.Gate(200, 46, 160, 0)
    record = eta.calibration_record(gate, {})
    assert eta.read_gate(record) == gate
    for written in ([], ["천장이 낮다"], ["바닥이 높다", "천장이 낮다"], None):
        with pytest.raises(eta.RecordError, match="개수에서 다시 낸 걸린 조건"):
            eta.read_gate({**record, "gate": {**record["gate"], "conditions": written}})
    for broken in ({}, {"gate": None}, {"gate": {}}):
        with pytest.raises(eta.RecordError):
            eta.read_gate(broken)


def test_every_combination_of_outcomes_gives_one_step_size():
    """5번의 규칙은 어떤 보정 결과에서도 값 하나를 낸다."""
    kinds = [(0.0, 80), (0.0, 40), (0.05, 80), (INF, 0)]
    for picks in itertools.product(range(4), repeat=5):
        def outcome(text):
            place = FIRST.index(text) if text in FIRST else len(text) % 5
            ppl, correct = kinds[picks[place]]
            return one(text, ppl, correct, -INF if ppl == INF else -2.0)

        state, order = drive(outcome)
        assert state.chosen is not None and 7 <= len(order) == len(set(order)) <= 9

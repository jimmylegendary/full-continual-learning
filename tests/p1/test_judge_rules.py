"""칸 하나의 판정: criteria.md 3절의 순서표와 표시, 5.1절의 묶음, 5.4절의 읽기 갈림."""

from __future__ import annotations

import dataclasses
import itertools
from fractions import Fraction as F

import pytest

from experiments.p1.spk1.common import ids
from experiments.p1.spk1.judge import readings, rules, stats
from experiments.p1.spk1.judge.cell import observe
from experiments.p1.spk1.judge.score import World
from tests.p1.test_judge_common import SEEDS, Sheet, flags, judge, make_records

GOOD = (4, 32, 24, 4)


def rhos(result: dict) -> tuple:
    return tuple(result["estimates"][name] for name in stats.RHOS)


# --- 수를 글자로 적은 표 ------------------------------------------------------------------

# 40문항의 맞힌 수 (base, ctx, write, wrong) -> 순서와 세 ρ, D, D_이름. 손으로 셈한 값이다.
TABLE = [
    ((4, 16, 10, 4), 11, (F(1, 2), F(1, 2), F(1, 4)), F(3, 10), F(1, 5)),
    ((4, 16, 12, 4), 10, (F(2, 3), F(2, 3), F(1, 2)), F(3, 10), F(1, 5)),
    ((4, 14, 12, 4), 10, (F(4, 5), F(4, 5), F(2, 3)), F(1, 4), F(3, 20)),
    ((8, 32, 14, 8), 11, (F(1, 4), F(1, 4), F(1, 4)), F(3, 5), F(3, 5)),
    ((4, 36, 40, 34), 4, (F(9, 8), F(3, 16), F(8, 7)), F(4, 5), F(7, 10)),
    ((10, 36, 30, 4), 3, (F(10, 13), F(1), F(10, 13)), F(13, 20), F(13, 20)),
    ((4, 8, 8, 4), 5, (None, None, None), F(1, 10), F(0)),
    ((3, 12, 12, 5), 6, (F(1), F(7, 9), F(1)), F(9, 40), F(1, 10)),
    ((0, 12, 8, 0), 6, (F(2, 3), F(2, 3), F(0)), F(3, 10), F(1, 10)),
    ((0, 36, 8, 0), 8, (F(2, 9), F(2, 9), F(0)), F(9, 10), F(7, 10)),
    ((9, 36, 8, 4), 8, (F(-1, 27), F(4, 27), F(-1, 27)), F(27, 40), F(27, 40)),
    ((9, 36, 30, 9), 10, (F(7, 9), F(7, 9), F(7, 9)), F(27, 40), F(27, 40)),
    ((4, 32, 24, 4), 10, (F(5, 7), F(5, 7), F(2, 3)), F(7, 10), F(3, 5)),
]


@pytest.mark.parametrize("counts, order, rho, d, d_name", TABLE)
def test_the_judgement_of_a_table_of_counts(counts, order, rho, d, d_name):
    result = judge(Sheet(counts))
    assert result["order"] == order
    assert result["judgement"] == rules.JUDGEMENTS[order]
    assert rhos(result) == rho
    assert result["estimates"]["rho_judged"] == (None if None in rho else min(rho))
    assert (result["estimates"]["d"], result["estimates"]["d_name"]) == (d, d_name)
    assert result["estimates"]["relation"] == 1
    assert (result["ppl"]["delta"], result["branches"]["diverged"]) == (0, 0)
    assert result["pairs"] == 60


def test_the_nameless_floor_replaces_a_low_base():
    assert judge(Sheet((4, 32, 24, 4)))["estimates"]["floor"] == F(1, 5)
    result = judge(Sheet((9, 36, 30, 9)))
    assert result["estimates"]["floor"] == F(9, 40)
    assert result["estimates"]["rho_name"] == result["estimates"]["rho"]


# --- 순서표의 행마다 --------------------------------------------------------------------


def missing_text(counts=GOOD) -> Sheet:
    """평균에 드는 가지 하나의 일반 글만 재지 않았다."""
    sheet = Sheet(counts)
    sheet.ratios[sheet.planned[5]] = None
    return sheet


def wide() -> Sheet:
    """쌍마다의 `write`가 0과 22로 갈려 ρ_판정의 구간이 두 임계를 모두 걸친다."""
    sheet = Sheet((4, 16, 0, 0))
    for n, pair in enumerate(sheet.pairs):
        sheet.set(pair, "write", 22 * (n % 2))
    return sheet


def few_pairs(counts=GOOD) -> Sheet:
    """세계마다 15쌍으로 모두 45쌍이다."""
    sheet = Sheet(counts)
    for seed, p in itertools.product(SEEDS, range(1, 6)):
        sheet.unwritten.add(sheet.pieces((seed, 0, p))[0])
    return sheet


def invalid() -> Sheet:
    sheet = Sheet(GOOD)
    sheet.problems.append("the settings do not match")
    return sheet


FIRST_ROWS = {
    1: invalid,
    2: few_pairs,
    3: lambda: Sheet((10, 36, 30, 4)),
    4: lambda: Sheet((4, 36, 30, 10)),
    5: lambda: Sheet((4, 8, 8, 4)),
    6: lambda: Sheet((4, 12, 12, 4)),
    7: wide,
    8: lambda: Sheet((4, 32, 10, 4)),
    9: missing_text,
    10: lambda: Sheet(GOOD),
    11: lambda: Sheet((4, 32, 16, 4)),
}


@pytest.mark.parametrize("order", FIRST_ROWS)
def test_each_row_is_reached_by_an_input_that_meets_no_earlier_row(order):
    result = judge(FIRST_ROWS[order]())
    rows = result["orders"]
    assert result["order"] == order
    assert [n for n in range(1, order) if rows[str(n)]] == []
    assert order == 11 or rows[str(order)] is True


BOTH = {
    (2, 3): lambda: few_pairs((10, 36, 30, 4)),
    (4, 8): lambda: Sheet((4, 36, 12, 10)),
    (7, 9): lambda: _without_text(wide()),
    (8, 9): lambda: missing_text((4, 32, 10, 4)),
}


def _without_text(sheet: Sheet) -> Sheet:
    sheet.ratios[sheet.planned[0]] = None
    return sheet


@pytest.mark.parametrize("both", BOTH)
def test_an_input_that_meets_two_rows_gets_the_earlier_one(both):
    result = judge(BOTH[both]())
    assert [result["orders"][str(n)] for n in both] == [True, True]
    assert result["order"] == both[0]


def test_filling_in_the_missing_measurement_turns_row_9_into_row_10():
    sheet = missing_text()
    before = judge(sheet)
    assert (before["order"], before["orders"]["9"], before["orders"]["10"]) == (9, True, False)
    assert before["ppl"]["unmeasured"] == [sheet.branch_of(sheet.planned[5])]
    assert before["ppl"]["mean_ratio"] is None
    sheet.ratios.clear()
    after = judge(sheet)
    assert (after["order"], after["orders"]["9"], after["orders"]["10"]) == (10, False, True)


def test_the_values_of_the_later_rows_are_reported_when_an_earlier_row_hits():
    result = judge(Sheet((10, 36, 30, 4)))
    assert set(result["orders"]) == {str(n) for n in range(1, 11)}
    assert None not in result["orders"].values()
    assert result["estimates"]["rho_judged"] == F(10, 13)
    assert result["ppl"]["mean_ratio"] == 1.0
    assert result["intervals"]["relation"]["lower"] == 1


def test_rows_that_need_rho_are_not_computed_without_a_denominator():
    result = judge(Sheet((4, 8, 8, 4)))
    assert [result["orders"][str(n)] for n in (7, 8, 10)] == [None] * 3
    assert result["intervals"]["rho"]["lower"] is None


# --- 순서표의 경계 ----------------------------------------------------------------------


def evidence(**changes) -> rules.Evidence:
    """성공의 조건을 모두 채운 값에서 몇 개만 바꾼 것."""
    interval = {
        name: stats.Interval(F(lower), F(upper), 10_000, 0)
        for name, lower, upper in (
            ("d", "0.7", "0.7"), ("d_name", "0.6", "0.6"), ("rho", "0.7", "0.7"),
            ("rho_content", "0.7", "0.7"), ("rho_name", "0.7", "0.7"),
            ("rho_judged", "0.7", "0.7"), ("relation", "1", "1"),
        )
    }  # fmt: skip
    interval.update(changes.pop("intervals", {}))
    estimates = {"floor": F(1, 5), "d": F(7, 10), "d_name": F(3, 5), "relation": F(1)}
    estimates |= dict.fromkeys(("rho", "rho_content", "rho_name", "rho_judged"), F(7, 10))
    estimates.update(changes.pop("estimates", {}))
    values = {
        "problems": (),
        "pairs_by_world": {"a": 20, "b": 20, "c": 20},
        "accuracy": {"base": F(1, 10), "ctx": F(4, 5), "write": F(3, 5), "wrong": F(1, 10)},
        "estimates": stats.Estimates(**estimates),
        "intervals": interval,
        "ctx_format_fail": F(0),
        "ppl": stats.ppl_summary({"x": 1.0}),
        "diverged": 0,
        "unseen": 0,
    }
    return rules.Evidence(**{**values, **changes})


def order(e: rules.Evidence) -> int:
    return rules.first_row(rules.order_table(e))


def span(lower, upper) -> stats.Interval:
    return stats.Interval(F(lower), F(upper), 10_000, 0)


TINY = F(1, 10**9)
ACC = {"base": F(1, 10), "ctx": F(4, 5), "write": F(3, 5), "wrong": F(1, 10)}


@pytest.mark.parametrize(
    "changes, expected",
    [
        ({}, 10),
        ({"pairs_by_world": {"a": 14, "b": 14, "c": 20}}, 10),
        ({"pairs_by_world": {"a": 13, "b": 20, "c": 20}}, 2),
        ({"pairs_by_world": {"a": 14, "b": 14, "c": 19}}, 2),
        ({"pairs_by_world": {"a": 24, "b": 24}}, 2),
        ({"accuracy": {**ACC, "base": F(9, 40)}}, 10),
        ({"accuracy": {**ACC, "base": F(9, 40) + TINY}}, 3),
        ({"accuracy": {**ACC, "wrong": F(9, 40)}}, 10),
        ({"accuracy": {**ACC, "wrong": F(9, 40) + TINY}}, 4),
        ({"intervals": {"d": span("0.2", 1)}}, 10),
        ({"intervals": {"d": span(F(1, 5) - TINY, 1)}}, 6),
        ({"intervals": {"d_name": span("0.15", 1)}}, 10),
        ({"intervals": {"d_name": span(F(3, 20) - TINY, 1)}}, 6),
        ({"ctx_format_fail": F(1, 5)}, 10),
        ({"ctx_format_fail": F(1, 5) + TINY}, 6),
        ({"intervals": {"relation": span(F(1, 2) + TINY, 1)}}, 10),
        ({"intervals": {"relation": span("0.5", 1)}}, 11),
        ({"diverged": 6}, 10),
        ({"diverged": 7}, 11),
        ({"diverged": 3, "unseen": 3}, 10),
        ({"diverged": 3, "unseen": 4}, 11),
        # 순서 7은 하한이 0.25보다 작고 상한이 0.5 이상일 때만이다.
        ({"intervals": {"rho_judged": span(F(1, 4) - TINY, "0.5")}}, 7),
        ({"intervals": {"rho_judged": span("0.25", "0.9")}}, 10),
        ({"intervals": {"rho_judged": span("0.1", F(1, 2) - TINY)}}, 10),
        ({"estimates": {"rho_judged": F(1, 4) - TINY}}, 8),
        ({"estimates": {"rho_judged": F(1, 4)}}, 11),
        ({"estimates": {"rho_judged": F(1, 2) - TINY}}, 11),
        ({"estimates": {"rho_judged": F(1, 2)}}, 10),
        ({"ppl": stats.ppl_summary({"x": 1.01})}, 10),
        ({"ppl": stats.ppl_summary({"x": 1.0100000000000002})}, 11),
        ({"ppl": stats.ppl_summary({})}, 11),
        ({"ppl": stats.ppl_summary({"x": 1.0, "y": None})}, 9),
    ],
)
def test_the_boundaries_of_the_rows(changes, expected):
    assert order(evidence(**changes)) == expected


# --- 오답의 종류, 형식 실패, ρ로 낸 판정 -----------------------------------------------------


def test_the_kind_of_a_wrong_answer_does_not_change_any_rho():
    results = {}
    for miss in ("rival", "other", "format_fail"):
        sheet = Sheet(GOOD)
        for condition, count in zip(ids.CONDITIONS, GOOD):
            if condition != "ctx" or miss != "format_fail":
                sheet.set_all(condition, count, miss)
        results[miss] = judge(sheet)
    assert {rhos(result) for result in results.values()} == {(F(5, 7), F(5, 7), F(2, 3))}
    assert {miss: r["estimates"]["relation"] for miss, r in results.items()} == {
        "rival": F(3, 5), "other": 1, "format_fail": 1,
    }  # fmt: skip


def test_row_6_reads_the_format_failures_of_ctx_only():
    sheet = Sheet(GOOD)
    for condition, count in (("base", 4), ("write", 24), ("wrong", 4)):
        sheet.set_all(condition, count, "format_fail")
    result = judge(sheet)
    assert (result["order"], result["orders"]["6"]) == (10, False)
    assert result["format_fail"]["write"]["failed"] == 16 * 60
    sheet.set_all("ctx", 32, "format_fail")  # 정확히 0.20
    assert judge(sheet)["order"] == 10
    sheet.set(sheet.pairs[0], "ctx", 31, "format_fail")
    result = judge(sheet)
    assert (result["order"], result["format_fail"]["ctx"]["failed"]) == (6, 481)


def test_a_judgement_by_rho_that_differs_is_reported_with_the_judgement():
    result = judge(Sheet((4, 16, 11, 4)))  # ρ 7/12, ρ_이름 3/8
    assert (result["order"], result["judgement"]) == (11, "중간")
    assert result["by_rho"] == {"judgement": "성공", "order": 10, "same": False}
    assert judge(Sheet(GOOD))["by_rho"] == {"judgement": "성공", "order": 10, "same": True}


# --- 만들지 못한 가지, 재지 않은 가지 ---------------------------------------------------------


def test_a_planned_branch_that_was_never_made_is_an_unseen_branch_and_not_row_9():
    sheet = Sheet(GOOD)
    lost = sheet.planned[3]
    sheet.unwritten.add(lost)
    result = judge(sheet)
    assert result["order"] == 10
    assert (result["branches"]["diverged"], result["pairs"]) == (0, 59)
    # 만들지 못한 가지와, 그 가지를 `wrong`으로 쓰는 이웃 조각의 가지
    assert result["branches"]["unseen"] == 2
    assert sheet.branch_of(lost) in result["ppl"]["left_out"]["unseen"]
    assert (result["ppl"]["averaged"], result["ppl"]["unmeasured"]) == (23, [])


def test_no_branch_in_the_average_leaves_the_perplexity_undefined():
    sheet = Sheet(GOOD)
    sheet.diverged.update(sheet.planned)
    result = judge(sheet)
    assert result["ppl"]["mean_ratio"] is None and not result["ppl"]["passed"]
    assert (result["order"], result["orders"]["9"]) == (11, False)
    assert "발산" in flags(result)
    sheet = Sheet(GOOD)
    sheet.unwritten.update(sheet.planned)
    result = judge(sheet)
    assert result["ppl"]["mean_ratio"] is None and not result["ppl"]["passed"]
    assert (result["order"], result["orders"]["9"]) == (2, False)


def test_an_unmeasured_empty_branch_leaves_every_ratio_unmeasured():
    sheet = Sheet(GOOD)
    sheet.empty = None
    result = judge(sheet)
    assert result["order"] == 9
    assert len(result["ppl"]["unmeasured"]) == 24


# --- 발산 ---------------------------------------------------------------------------


def spread(sheet: Sheet, count: int) -> list[str]:
    """쌍이 서로 다른 조각 `count`개."""
    return [sheet.pieces(pair)[0] for pair in sheet.pairs[:: 60 // count][:count]]


@pytest.mark.parametrize("by_logits", [False, True])
@pytest.mark.parametrize("count, order", [(6, 10), (7, 11)])
def test_diverged_branches_turn_all_forty_questions_into_format_failures(count, order, by_logits):
    sheet = Sheet(GOOD)
    pieces = spread(sheet, count)
    if by_logits:  # 쓰기는 끝났고 본 판정 질문 하나의 첫 답 자리 logit이 유한하지 않다
        for n, piece in enumerate(pieces):
            other = sheet.pieces(sheet.pairs[:: 60 // count][n])[1]
            asked = (piece, "write") if n % 2 else (other, "wrong")
            sheet.nonfinite.add((sheet.questions(asked[0])[7], "solo", asked[1]))
    else:
        sheet.diverged.update(pieces)
    observed = observe(sheet.build())
    piece = observed.worlds[0].pieces[pieces[0]]
    twin = observed.worlds[0].pieces[sheet.pieces(sheet.pairs[0])[1]]
    assert piece.valid and twin.valid
    assert piece.labels["write"] == twin.labels["wrong"] == ("format_fail",) * 20
    assert piece.labels["wrong"].count("correct") == twin.labels["wrong"].count("correct") + 2 == 2
    assert twin.labels["write"].count("correct") == 12
    result = rules.judge_cell(observed)
    assert result["order"] == order
    assert ("발산" in flags(result)) == (count == 7)
    assert (result["branches"]["diverged"], result["branches"]["unseen"]) == (count, 0)
    assert result["pairs"] == 60
    if count == 6:
        wrong = result["accuracy"]["wrong"]
        assert (wrong["correct"], wrong["questions"], wrong["ratio"]) == (228, 2400, F(228, 2400))
        rest = result["accuracy_wrong_without_diverged"]
        assert (rest["correct"], rest["questions"], rest["ratio"]) == (228, 2280, F(1, 10))
        assert result["estimates"]["rho_content"] == F(24 * 60 - 72 - 228, 28 * 60)


def test_without_a_diverged_branch_the_second_wrong_accuracy_is_empty():
    assert judge(Sheet(GOOD))["accuracy_wrong_without_diverged"] is None


def test_the_judgement_reads_the_first_wrong_accuracy_only():
    """발산한 가지의 `wrong`을 빼면 0.225를 넘고 빼지 않으면 넘지 않는 입력은 순서 4가 아니다."""
    sheet = Sheet((4, 36, 30, 9))
    pieces = spread(sheet, 6)
    sheet.diverged.update(pieces)
    for pair in sheet.pairs[1:6]:
        sheet.set(pair, "wrong", 11)
    result = judge(sheet)
    assert result["accuracy_wrong_without_diverged"]["ratio"] > F(9, 40)
    assert result["accuracy"]["wrong"]["ratio"] <= F(9, 40)
    assert result["order"] == 10


def test_unseen_branches_count_toward_the_limit():
    sheet = Sheet(GOOD)
    for seed, c in itertools.product(SEEDS, range(4)):  # 세계마다 네 쌍
        sheet.unwritten.add(sheet.pieces((seed, c, c + 1))[0])
    result = judge(sheet)
    assert (result["branches"]["diverged"], result["branches"]["unseen"]) == (0, 24)
    assert result["pairs"] == 48 and result["ppl"]["passed"]
    assert (result["order"], flags(result)) == (11, ["발산 미확인"])
    sheet.unwritten = {sheet.pieces((seed, 0, 1))[0] for seed in SEEDS}
    result = judge(sheet)
    assert result["branches"]["unseen"] == 6
    assert (result["order"], flags(result)) == (10, [])


def test_diverged_and_unseen_branches_are_added_for_the_limit():
    """각각은 상한 안이고 더하면 넘는다."""
    sheet = Sheet(GOOD)
    sheet.diverged.update(spread(sheet, 3))
    sheet.unwritten.update(sheet.pieces((seed, 3, 5))[0] for seed in SEEDS)
    result = judge(sheet)
    assert (result["branches"]["diverged"], result["branches"]["unseen"]) == (3, 6)
    assert (result["order"], flags(result)) == (11, ["발산 미확인"])


def test_a_refuted_cell_with_lost_branches_stays_refuted_and_is_marked():
    sheet = Sheet((4, 32, 8, 4))
    sheet.diverged.update(spread(sheet, 7))
    result = judge(sheet)
    assert (result["order"], "발산" in flags(result)) == (8, True)
    sheet = Sheet((4, 32, 8, 4))
    sheet.unwritten.update(sheet.pieces((seed, c, 1))[0] for seed in SEEDS for c in (0, 1))
    result = judge(sheet)
    assert (result["order"], flags(result)) == (8, ["발산 미확인"])


def test_a_diverged_branch_of_an_invalid_piece_is_counted_once():
    sheet = Sheet(GOOD)
    piece = sheet.pieces(sheet.pairs[0])[0]
    sheet.diverged.add(piece)
    sheet.missing.add((sheet.questions(piece)[0], "solo", "ctx"))
    result = judge(sheet)
    assert (result["branches"]["diverged"], result["branches"]["unseen"]) == (1, 0)
    assert result["pairs"] == 59


def test_a_skipped_row_without_a_diverged_branch_is_no_output():
    sheet = Sheet(GOOD)
    piece = sheet.pieces(sheet.pairs[0])[0]
    sheet.diverged.add(piece)
    data = sheet.build()
    data.worlds[0].metas[sheet.branch_of(piece)]["diverged"] = False
    result = rules.judge_cell(observe(data))
    assert (result["branches"]["diverged"], result["branches"]["unseen"]) == (0, 2)


@pytest.mark.parametrize("condition", ["base", "ctx"])
def test_a_control_answer_with_nonfinite_logits_is_invalid(condition):
    sheet = Sheet(GOOD)
    sheet.nonfinite.add((sheet.questions(sheet.pieces(sheet.pairs[33])[1])[3], "solo", condition))
    result = judge(sheet)
    assert (result["order"], result["judgement"]) == (1, "INVALID")
    assert condition in result["problems"][0]


# --- 보조 생성 ------------------------------------------------------------------------


def test_nonfinite_auxiliary_answers_do_not_reach_the_judgement():
    plain, sheet = judge(Sheet(GOOD, aux=True)), Sheet(GOOD, aux=True)
    for pair, side in itertools.product(sheet.pairs, (0, 1)):
        piece = sheet.pieces(pair)[side]
        sheet.nonfinite.add((sheet.questions(piece, "same")[5], "solo", "write"))
    result = judge(sheet)
    asked = (800 * 3 + 200 + 80 * 3 + 800 * 3 + 200 * 3 + 160 * 2) * 3
    assert result.pop("nonfinite_aux") == {
        "asked": asked, "generations": 120, "branches": 120, "from_base_and_ctx": 0,
    }  # fmt: skip
    assert plain.pop("nonfinite_aux")["generations"] == 0
    assert result == plain and result["order"] == 10
    dropped = Sheet(GOOD, aux=True)
    dropped.missing = sheet.nonfinite
    without = judge(dropped)
    without.pop("nonfinite_aux")
    assert without == plain


@pytest.mark.parametrize("condition", ["base", "ctx", "write"])
def test_a_nonfinite_auxiliary_answer_fails_its_own_question_only(condition):
    sheet = Sheet(GOOD, aux=True)
    question = sheet.questions(sheet.pieces(sheet.pairs[9])[0], "same")[2]
    sheet.nonfinite.add((question, "solo", condition))
    observed = observe(sheet.build())
    result = rules.judge_cell(observed)
    assert (result["order"], result["problems"], result["pairs"]) == (10, [], 60)
    assert result["branches"]["diverged"] == 0
    labels = readings.same_surface(observed)["labels"]
    failed = {"correct": 2399, "format_fail": 1}
    for one in ("base", "ctx", "write"):
        assert labels[one] == (failed if one == condition else {"correct": 2400})


def test_auxiliary_generations_and_their_branches_are_counted_separately():
    sheet = Sheet(GOOD, aux=True)
    a, b = sheet.pieces(sheet.pairs[4])
    sheet.nonfinite.update((q, "solo", "write") for q in sheet.questions(a, "same")[:3])
    sheet.nonfinite.add((sheet.questions(b, "same")[0], "solo", "write"))
    found = judge(sheet)["nonfinite_aux"]
    assert (found["generations"], found["branches"]) == (4, 2)
    sheet.nonfinite.add((sheet.questions(b, "same")[1], "solo", "ctx"))
    result = judge(sheet)
    found = result["nonfinite_aux"]
    assert (found["generations"], found["branches"], found["from_base_and_ctx"]) == (5, 2, 1)
    assert result["order"] == 10
    assert judge(Sheet(GOOD))["nonfinite_aux"]["asked"] == 0


def test_rows_of_another_cell_do_not_change_the_diverged_branches_of_this_cell():
    sheet, other = Sheet(GOOD), Sheet(GOOD, k=3)
    for pair in other.pairs:
        other.nonfinite.add((other.questions(other.pieces(pair)[0])[0], "solo", "write"))
    assert judge(other)["branches"]["diverged"] == 60
    data, extra = sheet.build(), other.build()
    for mine, theirs in zip(data.worlds, extra.worlds):
        mine.answers = [*theirs.answers, *mine.answers]
        mine.metas = {**theirs.metas, **mine.metas}
        mine.general_text = [*theirs.general_text, *mine.general_text]
    assert rules.judge_cell(observe(data)) == judge(sheet)


def test_the_distribution_of_hits_in_a_bundle():
    sheet = Sheet((0, 40, 0, 0))
    piece = sheet.pieces(sheet.pairs[0])[0]
    for question in sheet.questions(piece)[:9]:  # 두 사람의 관계 넷과 셋째 사람의 하나
        sheet.labels[question, "write"] = "correct"
    found = judge(sheet)["bundles"]
    assert found["ctx"] == [0, 0, 0, 0, 0, 480]
    assert found["base"] == [480, 0, 0, 0, 0, 0]
    assert found["write"] == [476, 0, 3, 1, 0, 0]


# --- ΔPPL ---------------------------------------------------------------------------


def test_one_large_ratio_fails_the_perplexity_even_when_its_pair_is_not_valid():
    for neighbour_is_lost in (False, True):
        sheet = Sheet(GOOD)
        heavy = sheet.planned[0]
        sheet.ratios[heavy] = 1.48
        if neighbour_is_lost:
            twin = sheet.pieces(sheet.pairs[0])[1]
            assert sheet.pieces(sheet.pairs[0])[0] == heavy
            sheet.missing.add((sheet.questions(twin)[0], "solo", "base"))
        result = judge(sheet)
        assert result["pairs"] == 60 - neighbour_is_lost
        assert (result["order"], flags(result)) == (11, ["원능력 조건 미충족"])
        assert result["ppl"]["delta"] == pytest.approx(0.02, abs=1e-12)
        assert result["ppl"]["max_delta"] == pytest.approx(0.48)


@pytest.mark.parametrize("change", ["a correction more", "a piece less"])
def test_the_branches_of_the_text_are_the_registered_ones_whatever_the_plan_lists(change):
    """정정 조각에는 조각 직후 가지가 없다. 목록이 다른 것은 세계를 읽을 때 문제가 된다."""
    sheet = Sheet(GOOD)
    heavy = sheet.planned[0]
    sheet.ratios[heavy] = 1.48
    data = sheet.build()
    records = make_records(2000)
    listed = records["plan.json"]["general_text_pieces"]
    if change == "a correction more":
        listed.append("toy1-main-2000/c0/r1")
    else:
        listed.remove(heavy)
    data.worlds[0] = dataclasses.replace(data.worlds[0], world=World(records))
    result = rules.judge_cell(observe(data))
    assert result["ppl"]["delta"] == pytest.approx(0.02, abs=1e-12)
    assert (result["ppl"]["planned"], result["ppl"]["averaged"]) == (24, 24)


def test_ratios_of_exactly_one_percent_pass_and_are_marked_as_a_boundary():
    sheet = Sheet(GOOD)
    sheet.ratios = dict.fromkeys(sheet.planned, 1.01)
    result = judge(sheet)
    assert (result["order"], result["ppl"]["mean_ratio"]) == (10, 1.01)
    assert flags(result) == ["경계(ΔPPL +1%)"]


def test_a_nonfinite_text_of_a_written_branch_is_infinite_and_not_a_divergence():
    sheet = Sheet(GOOD)
    sheet.ratios[sheet.planned[7]] = float("inf")
    result = judge(sheet)
    assert (result["order"], flags(result)) == (11, ["원능력 조건 미충족"])
    assert result["ppl"]["mean_ratio"] == float("inf")
    assert (result["branches"]["diverged"], result["ppl"]["nonfinite_branches"]) == (0, 1)


def test_a_nonfinite_text_of_the_empty_branch_is_invalid():
    sheet = Sheet(GOOD)
    sheet.empty = float("inf")
    result = judge(sheet)
    assert result["order"] == 1 and "빈 가지" in result["problems"][0]


# --- 표시 ---------------------------------------------------------------------------


def test_the_name_only_flag():
    sheet = Sheet(GOOD)
    sheet.set_all("write", 24, "rival")
    assert judge(sheet)["order"] == 10  # 24 : 16은 0.5보다 크다
    sheet = Sheet((4, 24, 20, 4))
    sheet.set_all("write", 20, "rival")
    result = judge(sheet)
    assert result["estimates"]["relation"] == F(1, 2)
    assert (result["order"], flags(result)) == (11, ["이름 일치 수준"])


def test_the_boundary_flag_names_the_one_threshold_that_the_interval_spans():
    def result(low, high):
        sheet = Sheet((4, 32, 0, 0))
        for n, pair in enumerate(sheet.pairs):
            sheet.set(pair, "write", low if n % 2 else high)
        return judge(sheet)

    middle = result(6, 26)  # ρ_이름 = 8/24
    assert (middle["order"], flags(middle)) == (11, ["경계(ρ_판정 0.25)"])
    refuted = result(2, 24)  # 5/24
    assert (refuted["order"], flags(refuted)) == (8, ["경계(ρ_판정 0.25)"])
    success = result(10, 32)  # 13/24
    assert (success["order"], flags(success)) == (10, ["경계(ρ_판정 0.5)"])
    assert flags(judge(Sheet((4, 32, 16, 4)))) == []


def test_the_unstable_denominator_flag():
    e = evidence()
    judged = dataclasses.replace(e.intervals["rho_judged"], kept=9900, excluded=100)
    e.intervals["rho_judged"] = judged
    assert rules.flags_of(e, 10) == []
    e.intervals["rho_judged"] = dataclasses.replace(judged, kept=9899, excluded=101)
    assert rules.flags_of(e, 10) == [{"name": "분모 불안정", "of": None}]


# --- 읽기 갈림(5.4절) ------------------------------------------------------------------


def test_a_split_reading_only_overrides_to_inconclusive_and_needs_both_readings():
    result = judge(Sheet(GOOD))
    first = rules.Reading("구간의 상한을 포함해 읽는다", "성공")
    second = rules.Reading("구간의 상한을 빼고 읽는다", "중간")
    found = rules.split_reading(result, first, second)
    assert found["judgement"] == "판정 불가(읽기 갈림)"
    assert found["split_readings"] == [vars(first), vars(second)]
    assert found["order_table_judgement"] == "성공"
    assert found["order"] == 10 and result["judgement"] == "성공"
    for a, b in (
        (first, first),
        (first, rules.Reading("다른 읽기", "성공")),
        (first, rules.Reading(" ", "중간")),
        (first, rules.Reading("다른 읽기", "좋다")),
        (rules.Reading("a", "중간"), rules.Reading("b", "반증")),
    ):
        with pytest.raises(ValueError):
            rules.split_reading(result, a, b)
    with pytest.raises(TypeError):
        rules.split_reading(result, first)


# --- 첫 부분의 묶음(5.1절) ---------------------------------------------------------------

S, R, M = "성공", "반증", "중간"
U, I, N = "판정 불가(정밀도)", "INVALID", "NOT RUN"


@pytest.mark.parametrize(
    "judgements, result, k, not_run",
    [
        ((S, S, S), "예비 성공", 1, []),
        ((R, S, S), "예비 성공", 3, []),
        ((U, I, S), "예비 성공", 10, []),
        ((S, N, R), "예비 성공", 1, [3]),
        ((M, U, R), "판정 불가", None, []),
        ((R, R, I), "판정 불가", None, []),
        ((M, R, R), "예비 중간", None, []),
        ((M, M, M), "예비 중간", None, []),
        ((R, R, R), "예비 반증", None, []),
        ((R, R, N), "NOT RUN", None, [10]),
        ((U, N, R), "NOT RUN", None, [3]),
        ((N, M, S), "예비 성공", 10, [1]),
        ((N, N, N), "NOT RUN", None, [1, 3, 10]),
    ],
)
def test_the_three_steps_of_a_base_are_grouped(judgements, result, k, not_run):
    results = {step: {"judgement": found} for step, found in zip((1, 3, 10), judgements)}
    assert rules.group_base(results) == {"result": result, "k": k, "not_run": not_run}


@pytest.mark.parametrize(
    "judgements, result, k, not_run",
    [
        ({1: R}, "NOT RUN", None, [3, 10]),
        ({1: M}, "NOT RUN", None, [3, 10]),
        ({1: U}, "NOT RUN", None, [3, 10]),
        ({1: S}, "예비 성공", 1, [3, 10]),
        ({3: S, 10: R}, "예비 성공", 3, [1]),
        ({1: R, 3: R}, "NOT RUN", None, [10]),
        ({}, "NOT RUN", None, [1, 3, 10]),
    ],
)
def test_a_registered_step_that_the_settings_left_out_was_not_run(judgements, result, k, not_run):
    """criteria.md 5.1절. 등록한 k는 1, 3, 10이다."""
    results = {step: {"judgement": found} for step, found in judgements.items()}
    assert rules.group_base(results) == {"result": result, "k": k, "not_run": not_run}


def test_only_the_three_verdicts_become_preliminary():
    assert [rules.preliminary(j) for j in (S, R, M)] == ["예비 성공", "예비 반증", "예비 중간"]
    for judgement in (U, I, N, rules.AT_CALIBRATION):
        assert rules.preliminary(judgement) == judgement

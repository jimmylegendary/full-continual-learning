"""기다림, 다시 측정, 모양이 틀린 결과(criteria.md 3·5.2·5.3·5.5·6절)."""

from __future__ import annotations

from fractions import Fraction as F

import pytest

from experiments.p1.spk1.judge import overall, stages, stats
from experiments.p1.spk1.judge.cell import Cell
from experiments.p1.spk1.judge.overall import REQUIRED_CELLS
from tests.p1.test_overall_common import (
    BASES, INVALID, NONE, R, S, every, first_stage, later, ol1, plan_of, rank_site, records,
    result, second_stage, stage,
)  # fmt: skip

ONE, THREE = Cell("s135", 1), Cell("s135", 3)
NINE = "판정 불가(원능력 측정 없음)"
SEVEN = Cell("s135", 1, "all7-r8")
R4, R4_360 = rank_site(1), rank_site(1, "s360")
FIRST_360 = Cell("s360", 1)
STAGES_LEFT, REPEATS_LEFT = "등록한 단계가 끝나지 않음", "되풀이가 끝나기를 기다림"
TRAINED = {c: r for c, r in second_stage().items() if c.write_method != "untrained"}
DOING = {"돈다", "되풀이한다", "다시 측정", "기다림"}


def go(results, repeats=None, *, measured=True) -> stages.Plan:
    found = plan_of(results, repeats, measured=measured)
    assert found.stop is None, found.stop
    doing = {step.action for step in (*found.steps.values(), found.measurement)} & DOING
    assert found.finished == (not doing)
    return found


def hand(found, base="s135", measured=True) -> dict:
    return overall.hand_over(found.records, base, measured=measured)


def confirmed_360() -> tuple[dict, dict]:
    """360M의 단계 1에 확인된 성공이 있고 OL-1의 칸까지 돌았다."""
    return {**first_stage(s360=(10, 8, 8)), **TRAINED}, {FIRST_360: result(10)}


# --- 시작 조건을 기다려야 하는 칸 --------------------------------------------------------------------


def test_a_result_of_a_cell_that_had_to_wait_stops_the_plan():
    """360M의 단계 1의 되풀이가 남았는데 135M의 rank 칸이 이미 확인된 성공이다."""
    results = {**first_stage(s360=(10, 8, 8)), **TRAINED, R4: result(10)}
    for repeats in ({R4: result(10)}, {}, {R4: result(10), FIRST_360: result(1)}):
        found = plan_of(results, repeats, measured=True)
        assert found.action == "멈추고 보고" and "되풀이가 끝나지 않았다" in found.stop
        assert overall.name(R4) in found.stop and not found.finished and not found.records
    # 되풀이가 끝났으면 받는다. 확인된 성공이 있으면 돌리지 않아도 되는 칸이고, 없으면 돌 칸이다.
    go(results, {R4: result(10), FIRST_360: result(10)})
    # 돌 칸이면 그 단계의 나머지 칸의 판정도 나온 뒤에 되풀이한다.
    repeats = {R4: result(10), FIRST_360: result(8)}
    stop = plan_of(results, repeats, measured=True).stop
    assert stop is not None and stop.startswith(
        f"{overall.name(R4)}: 단계 2의 판정이 끝나지 않았는데 되풀이의 판정이 있다: "
    )
    assert named(rank_site(3), NONE) in stop and named(SEVEN, NONE) in stop
    go({**second_stage(), **results}, repeats)


@pytest.mark.parametrize("cell", [ol1(1), R4, SEVEN])
@pytest.mark.parametrize("order", [None, 1, 9])
def test_the_later_cells_wait_for_the_three_judgements_of_their_base(cell, order):
    results = {**first_stage(), cell: result(8, rho=F(0))}
    go(results)
    if order is None:
        del results[ONE]
    else:
        results[ONE] = result(order)
    assert "시작 조건이 차지 않은" in plan_of(results, measured=True).stop


def test_the_result_of_a_cell_that_need_not_run_is_taken():
    results, repeats = confirmed_360()
    found = go({**results, R4: result(8), SEVEN: result(11)}, repeats)
    assert found.steps[R4].action == found.steps[SEVEN].action == "끝남" and found.finished
    assert found.steps[rank_site(3)].action == "돌리지 않아도 됨"


def named(cell: Cell, state: str) -> str:
    return f"{overall.name(cell)} {state}"


def test_a_wait_and_a_stop_name_the_cells_that_they_wait_for():
    """360M의 k = 1은 INVALID, k = 3은 순서 9다. 그 기반의 OL-1 칸에 판정이 있다."""
    invalid, unmeasured = named(FIRST_360, INVALID), named(Cell("s360", 3), NINE)
    results = first_stage(s360=(1, 9, 8))
    steps = go(results, measured=False).steps
    waits = f"그 기반의 단계 1의 판정 세계가 끝나지 않았다: {invalid}, {unmeasured}"
    assert steps[ol1(1)].action == "돈다"
    assert steps[R4] == stages.Step(
        "기다림", f"단계 1의 판정 세계가 끝나지 않았다: {invalid}, {unmeasured}"
    )
    found = plan_of({**results, ol1(1, "s360"): result(8, rho=F(0))}, measured=True)
    assert found.action == "멈추고 보고" and not found.steps
    assert found.stop == (
        f"{overall.name(ol1(1, 's360'))}: 시작 조건이 차지 않은 칸에 판정이 있다({waits})"
    )


def test_the_wait_of_a_base_names_every_kind_and_every_k():
    """135M의 k = 1은 INVALID, k = 3은 순서 9, k = 10은 돌리지 않았다."""
    results = first_stage(s135=(1, 9, 8))
    del results[Cell("s135", 10)]
    found = go(results, measured=False)
    why = (
        "INVALID인 칸을 다시 돈 뒤에 본다(k = 1); 단계 1의 판정 세계를 돈 뒤에 본다(k = 10); "
        "원능력을 다시 측정한 뒤에 본다(k = 3)"
    )
    assert found.base_ctx["s135"] == {"hit": None, "why": why, "conditions": {}}
    mine = [cell for cell in REQUIRED_CELLS if cell.base == "s135" and stage(cell) > 1]
    assert {found.steps[cell].why for cell in mine} == {
        f"base와 ctx로 정해지는 판정 불가: {why}"
    }
    # 한 종류의 칸이 둘이면 한 글에 k를 함께 적는다.
    found = go(first_stage(s135=(1, 9, 1)), measured=False)
    assert found.base_ctx["s135"]["why"] == (
        "INVALID인 칸을 다시 돈 뒤에 본다(k = 1, k = 10); 원능력을 다시 측정한 뒤에 본다(k = 3)"
    )


def test_a_cell_that_did_not_run_is_named_with_its_state():
    results = first_stage()
    del results[ONE]
    steps = go(results, measured=False).steps
    unrun = named(ONE, NONE)
    assert steps[R4_360].why == f"단계 1의 판정 세계가 끝나지 않았다: {unrun}"
    # 같은 기반의 뒤 칸은 base와 ctx의 조건을 먼저 기다린다. 그 까닭에는 k가 적혀 있다.
    for cell in (ol1(1), R4, later(1)):
        assert steps[cell].why.endswith("단계 1의 판정 세계를 돈 뒤에 본다(k = 1)")


def test_the_later_stages_name_the_cells_of_the_stages_before():
    results = {**first_stage(), **second_stage(), SEVEN: result(9), R4: result(1)}
    steps = go(results).steps
    for number in (3, 4):
        cell = later(1, augmentation="b" if number == 3 else "c")
        why = steps[cell].why
        assert why.startswith(f"단계 {number - 1}까지의 판정 세계가 끝나지 않았다: ")
        assert named(R4, INVALID) in why and named(SEVEN, NINE) in why
        assert (named(later(1), NONE) in why) is (number == 4)


def test_the_cells_whose_repeat_is_left_are_named():
    """되풀이를 돌지 않은 칸과, 되풀이의 판정이 순서 9인 칸."""
    results = {**first_stage(s135=(10, 10, 8)), **TRAINED}
    steps = go(results, {ONE: result(9)}).steps
    waiting = named(THREE, "판정 불가(되풀이 대기)")
    again = named(ONE, "판정 불가(되풀이: 원능력 측정 없음)")
    assert steps[R4].why == f"단계 1의 예비 성공의 되풀이가 끝나지 않았다: {again}, {waiting}"
    results = {**first_stage(), **second_stage(), R4: result(10), SEVEN: result(10)}
    steps = go(results).steps
    # 자리 변형 칸의 되풀이는 단계 3이 기다리지 않으므로 적지 않는다.
    waiting = named(R4, "판정 불가(되풀이 대기)")
    assert steps[later(1)].why == f"단계 2까지의 전 층 칸의 되풀이가 끝나지 않았다: {waiting}"


def test_a_success_that_waits_for_its_stage_names_the_cells():
    steps = go(first_stage(s135=(10, 9, 8), s360=(1, 8, 8))).steps
    assert steps[ONE] == stages.Step(
        "기다림",
        "단계 1의 예비 성공을 한 번에 되풀이한다: "
        f"{named(THREE, NINE)}, {named(FIRST_360, INVALID)}",
    )


def test_the_wait_for_the_measurement_names_no_cell():
    steps = go({**first_stage(), **second_stage()}, measured=False).steps
    assert steps[later(1)].why == "OL-1의 메모리·처리량 측정이 끝나지 않았다"


# --- 순서 9: 다시 측정 -------------------------------------------------------------------------------


def test_an_unmeasured_cell_of_stage_1_is_measured_again_and_holds_the_later_cells():
    results = first_stage(s135=(8, 9, 8))
    found = go(results)
    assert found.steps[THREE].action == "다시 측정"
    mine = [c for c in REQUIRED_CELLS if c.base == "s135" and stage(c) > 1]
    assert {found.steps[c].action for c in mine} == {"기다림"}
    assert found.base_ctx["s135"]["hit"] is None and "k = 3" in found.base_ctx["s135"]["why"]
    other = [c for c in REQUIRED_CELLS if c.base == "s360" and stage(c) == 2]
    assert {found.steps[c].action for c in other if c in TRAINED} == {"돈다"}
    assert {found.steps[c].action for c in other if c not in TRAINED} == {"기다림"}
    assert not found.finished


def test_the_repeats_of_a_stage_wait_for_the_measurement():
    found = go(first_stage(s135=(10, 9, 8)))
    assert found.steps[ONE].action == "기다림" and found.steps[THREE].action == "다시 측정"


@pytest.mark.parametrize("cell", [SEVEN, ol1(1), rank_site(3, "s360")])
def test_an_unmeasured_cell_of_stage_2_holds_stage_3_and_the_end(cell):
    results = {**first_stage(), **second_stage(), cell: result(9)}
    found = go(results)
    assert found.steps[cell].action == "다시 측정" and not found.finished
    later_cells = [c for c in REQUIRED_CELLS if stage(c) > 2]
    assert {found.steps[c].action for c in later_cells} == {"기다림"}


def test_the_last_unmeasured_cell_is_not_the_end_and_the_whole_is_in_progress():
    """다른 할 일이 하나도 없어도 끝난 것이 아니다. 행은 최종 상태만 보고 「진행 중」이 붙는다(5.3절)."""
    last = later(10, augmentation="c")
    found = go({**every(), last: result(9)})
    assert not found.finished and found.steps[last].action == "다시 측정"
    whole = overall.whole(found.records, measured=True)
    assert (whole["row"], whole["text"], whole["in_progress"]) == (5, "판정 불가, 진행 중", True)
    assert whole["states"][overall.name(last)] == NINE
    assert whole["left"] == {"cells": [], "ol1_measurement": False}
    for base in BASES:
        assert hand(found, base)["result"] == STAGES_LEFT
    assert go(every()).finished


def test_an_unmeasured_repeat_is_not_the_end_of_the_repeats():
    results = {**first_stage(s135=(10, 8, 8)), **TRAINED}
    found = go(results, {ONE: result(9)})
    assert found.steps[ONE].action == "다시 측정" and "되풀이 세계" in found.steps[ONE].why
    assert {found.steps[c].action for c in (R4, SEVEN, R4_360)} == {"기다림"}
    assert not found.finished and hand(found)["result"] == REPEATS_LEFT
    # 다른 칸이 이미 확인됐어도 그 단계의 되풀이가 끝난 것이 아니다.
    results = {**first_stage(s135=(10, 10, 8)), **TRAINED}
    found = go(results, {ONE: result(9), THREE: result(10)})
    assert found.steps[R4].action == "기다림" and hand(found)["result"] == REPEATS_LEFT
    done = go(results, {ONE: result(8), THREE: result(10)})
    assert done.finished and hand(done)["cell"] == THREE


# --- 돌리지 않아도 되는 칸의 예비 성공 ------------------------------------------------------------------


@pytest.mark.parametrize("cell", [R4, SEVEN])
def test_a_success_of_a_cell_that_need_not_run_is_repeated(cell):
    results, repeats = confirmed_360()
    before = overall.whole(go(results, repeats).records, measured=True)
    results[cell] = result(10)
    found = go(results, repeats)
    assert found.steps[cell] == stages.Step("되풀이한다", "되풀이 세계 2006, 2007, 2008")
    assert not found.finished and hand(found)["result"] == REPEATS_LEFT
    assert hand(found)["path"] is None and hand(found)["cell"] is None
    assert hand(found, "s360")["cell"] == FIRST_360  # 다른 기반은 기다리지 않는다
    whole = overall.whole(found.records, measured=True)
    assert whole["text"] == before["text"] == "성공(장난감 세계, 일차 확인)"
    assert whole["left"] == before["left"] == {"cells": [], "ol1_measurement": False}
    # 되풀이가 끝나면 결과대로다.
    assert hand(go(results, {**repeats, cell: result(8)}))["result"] == "넘길 칸 없음"
    done = go(results, {**repeats, cell: result(10)})
    assert done.finished
    assert hand(done)["cell"] == (R4 if cell == R4 else None)


def test_the_success_of_a_cell_that_need_not_run_waits_while_ol1_is_left():
    results, repeats = confirmed_360()
    results = {c: r for c, r in results.items() if c != ol1(3)}
    found = go({**results, R4: result(10)}, repeats)
    assert found.steps[R4].action == "기다림" and hand(found)["result"] == REPEATS_LEFT


@pytest.mark.parametrize(("order", "action"), [(1, "돈다"), (9, "다시 측정")])
def test_a_cell_that_need_not_run_is_brought_to_its_judgement_once_it_ran(order, action):
    results, repeats = confirmed_360()
    found = go({**results, R4: result(order)}, repeats)
    assert found.steps[R4].action == action and not found.finished
    assert hand(found)["result"] == STAGES_LEFT
    # 한 번에 되풀이하므로 그 단계의 다른 예비 성공은 이 칸의 판정을 기다린다.
    found = go({**results, R4: result(order), SEVEN: result(10)}, repeats)
    assert found.steps[SEVEN].action == "기다림"


# --- 넘기기 전에 앞선 칸이 닫혔는가 ----------------------------------------------------------------------

CHOSEN = ol1(1, "s360")


def closed(value, cell=R4_360, base="s360") -> dict:
    given = {CHOSEN: (S, S), cell: value}
    given |= {c: NONE for c in REQUIRED_CELLS if stage(c) > 2}
    return overall.hand_over(records(given), base, measured=True)


@pytest.mark.parametrize("value", [NONE, INVALID, NINE])
def test_an_earlier_cell_that_is_not_closed_holds_the_hand_over(value):
    assert closed(R)["cell"] == CHOSEN
    found = closed(value)
    assert (found["result"], found["cell"]) == (STAGES_LEFT, None)
    assert closed(value, rank_site(1, "s360", "down-all-r16"))["result"] == STAGES_LEFT
    assert closed(value, Cell("s360", 10))["result"] == STAGES_LEFT
    # 고르는 순서가 뒤이거나, 다른 기반이거나, 자리 변형인 칸은 기다리지 않는다.
    later_cells = rank_site(3, "s360"), ol1(1, "s360", "ol1-second"), R4
    for cell in (*later_cells, Cell("s360", 1, "all7-r8")):
        assert closed(value, cell)["cell"] == CHOSEN


def test_the_same_through_the_plan():
    results = {**first_stage(), **second_stage(), CHOSEN: result(10, rho=F(1))}
    again = {CHOSEN: result(10)}
    assert hand(go(results, again), "s360")["cell"] == CHOSEN
    # 앞선 칸이 닫히지 않았으면 되풀이를 만들 수 없었다. 넘기는 칸을 보기 전에 멈춘다.
    head = f"{overall.name(CHOSEN)}: 단계 2의 판정이 끝나지 않았는데 되풀이의 판정이 있다: "
    for order, state in ((1, INVALID), (9, NINE)):
        found = plan_of({**results, R4_360: result(order)}, again, measured=True)
        assert found.stop == head + named(R4_360, state) and not found.finished
    del results[R4_360]
    assert plan_of(results, again, measured=True).stop == head + named(R4_360, NONE)


def test_an_earlier_cell_that_need_not_run_does_not_hold_the_hand_over():
    """135M의 단계 1에 확인된 성공이 있으면 360M의 rank 칸은 NOT RUN이어도 닫힌 것이다."""
    results = {**first_stage(s135=(10, 8, 8)), **TRAINED, CHOSEN: result(10, rho=F(1))}
    found = go(results, {ONE: result(10), CHOSEN: result(10)})
    assert found.finished and hand(found, "s360")["cell"] == CHOSEN


# --- 되풀이가 있을 수 없는 칸, 순서표의 조건 ---------------------------------------------------------------


@pytest.mark.parametrize("order", [2, 3, 7, 8, 9, 11])
def test_only_a_success_is_repeated(order):
    results = first_stage(s135=(order, 8, 8))
    stop = plan_of(results, {ONE: result(10)}).stop
    assert "되풀이의 판정이 성공이다" in stop
    split = {"judgement": "판정 불가(읽기 갈림)", "order_table_judgement": result(order)["judgement"]}
    results[ONE] = {**results[ONE], **split}
    assert "되풀이의 판정이 성공이다" in plan_of(results, {ONE: result(10)}).stop


@pytest.mark.parametrize("value", [1, 0, "true", "", 1.0, [], float("nan")])
@pytest.mark.parametrize("where", ["단계 1", "단계 2", "단계 3", "되풀이"])
def test_a_condition_is_true_false_or_null(value, where):
    results, repeats = every(), {}
    if where == "되풀이":
        results = {**first_stage(s135=(10, 8, 8)), **TRAINED}
        repeats = {ONE: result(10)}
    given, cell = {
        "단계 1": (results, ONE), "단계 2": (results, R4), "단계 3": (results, later(1)),
        "되풀이": (repeats, ONE),
    }[where]  # fmt: skip
    go(results, repeats)
    given[cell]["orders"]["9"] = value
    assert "참, 거짓, null이 아니다" in plan_of(results, repeats, measured=True).stop
    given[cell]["orders"]["9"] = None
    go(results, repeats)


@pytest.mark.parametrize("cell", [R4, later(1), ol1(1)])
def test_the_judgement_of_every_stage_is_that_of_its_conditions(cell):
    results = every()
    results[cell] = {**results[cell], "judgement": "중간"}
    assert "순서표의 조건과 다르다" in plan_of(results, measured=True).stop


def test_the_judgement_before_the_overwriting_counts_only_for_a_split_reading():
    results = first_stage()
    results[ONE] = {**result(8), "judgement": S, "order_table_judgement": R}
    assert "순서표의 조건과 다르다" in plan_of(results).stop
    results[ONE] = {**result(8), "judgement": "판정 불가(읽기 갈림)"}
    assert "순서표의 조건과 다르다" in plan_of(results).stop


# --- 모양이 틀린 결과 --------------------------------------------------------------------------------


def without(key: str) -> dict:
    return {name: value for name, value in result(8, rho=F(0)).items() if name != key}


def with_flags(flags) -> dict:
    return {**result(8, rho=F(0)), "flags": flags}


def with_rho(rho) -> dict:
    return {**result(8), "estimates": {"rho_judged": rho}}


SHAPES = {
    "판정이 없음": (ONE, without("judgement"), "판정이 없다"),
    "판정이 글자가 아님": (ONE, {**result(8), "judgement": ["반증"]}, "모르는 판정"),
    "빈 결과": (ONE, {}, "판정이 없다"),
    "사전이 아닌 결과": (ONE, "반증", "사전이 아니다"),
    "없는 결과": (ONE, None, "사전이 아니다"),
    "orders가 없음": (R4, without("orders"), "순서 1 ~ 10"),
    "orders가 목록": (R4, {**result(8), "orders": [False] * 10}, "순서 1 ~ 10"),
    "모르는 표시": (ONE, with_flags([{"name": "발산함", "of": None}]), "모르는 표시"),
    "글자 목록인 표시": (ONE, with_flags(["발산"]), "목록이 아니다"),
    "글자 하나인 표시": (ONE, with_flags("발산"), "목록이 아니다"),
    "이름이 없는 표시": (ONE, with_flags([{"of": None}]), "목록이 아니다"),
    "이름이 글자가 아닌 표시": (ONE, with_flags([{"name": ["발산"]}]), "목록이 아니다"),
    "표시가 없음": (ONE, without("flags"), "목록이 아니다"),
    "돌리지 않은 칸의 글자 표시": (ONE, {"judgement": NONE, "flags": ["발산"]}, "목록이 아니다"),
    "OL-1의 추정이 없음": (ol1(1), without("estimates"), "ρ_판정"),
    "OL-1의 추정이 목록": (ol1(1), {**result(8), "estimates": []}, "ρ_판정"),
    "OL-1의 ρ가 없음": (ol1(1), with_rho(None), "ρ_판정"),
    "OL-1의 ρ가 float": (ol1(1), with_rho(0.375), "ρ_판정"),
    "OL-1의 ρ가 정수": (ol1(1), with_rho(1), "ρ_판정"),
}


@pytest.mark.parametrize("case", SHAPES)
def test_a_result_of_a_wrong_shape_stops_with_a_reason(case):
    cell, wrong, why = SHAPES[case]
    results = {**every(), cell: wrong}
    found = plan_of(results, measured=True)
    assert found.action == "멈추고 보고" and why in found.stop
    assert overall.name(cell) in found.stop and not found.steps


def test_all_the_wrong_results_are_reported_at_once():
    results = {**every(), ONE: without("judgement"), R4: without("orders")}
    stop = plan_of(results, measured=True).stop
    assert "판정이 없다" in stop and "순서 1 ~ 10" in stop


def test_a_cell_of_ol1_without_a_point_estimate_is_fine_when_it_is_not_compared():
    """견주는 것은 반증, 성공, 중간인 칸뿐이다(5.2절)."""
    go({**every(), ol1(1): result(6)})


# --- dev 되풀이의 0문항 -------------------------------------------------------------------------------


@pytest.mark.parametrize("questions", [0, -40, None, 40.0, True])
def test_a_dev_repeat_without_questions_stops_with_a_reason(questions):
    counts = {"base": 0, "ctx": 0, "write": 0, "wrong": 0, "rival": 0}
    found = stages.dev_estimate(counts, questions, bundle=5, paired=True)
    assert "문항이" in found.stop and found.estimates == stats.Estimates()
    assert not found.may_succeed
    good = {"base": 4, "ctx": 32, "write": 24, "wrong": 4, "rival": 0}
    assert stages.dev_estimate(good, 40, bundle=5, paired=True).stop is None

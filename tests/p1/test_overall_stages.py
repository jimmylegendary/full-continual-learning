"""단계의 시작 조건과 다음에 돌 것(criteria.md 5.2절), dev 되풀이(5.3절), 명령줄."""

from __future__ import annotations

import ast
import dataclasses
import itertools
import json
import re
from fractions import Fraction as F

import pytest

from experiments.p1.spk1.judge import overall, stages, stats
from experiments.p1.spk1.judge.cell import Cell
from experiments.p1.spk1.judge.overall import REQUIRED_CELLS
from tests.p1.test_overall_common import (
    BASE_CTX, BASES, CALIBRATION, CRITERIA, INVALID, NONE, OTHER, R, S, SPK1, first_stage, later,
    ol1, rank_site, records, result, second_stage, stage,
)  # fmt: skip

PASSED = {"s135": [], "s360": []}
RANK_SITE = [c for c in REQUIRED_CELLS if stage(c) == 2 and c.write_method == "untrained"]
OL1 = [c for c in REQUIRED_CELLS if stage(c) == 2 and c.write_method != "untrained"]
THIRD = [c for c in REQUIRED_CELLS if stage(c) == 3]
FOURTH = [c for c in REQUIRED_CELLS if stage(c) == 4]
FIRST = Cell("s135", 3)


def go(results=None, repeats=None, gates=None, measured=False):
    found = stages.plan(gates or PASSED, results or {}, repeats or {}, measured=measured)
    assert found.stop is None and found.action is None, found.stop
    assert set(found.steps) == set(REQUIRED_CELLS)
    return found


def actions(plan, cells) -> set[str]:
    return {plan.steps[cell].action for cell in cells}


# --- (4) 단계 2의 시작 --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("repeat", "action"),
    [(None, "기다림"), (1, "기다림"), (8, "돈다"), (11, "돈다"), (3, "돈다"), (10, "돌리지 않아도 됨")],
)
def test_the_rank_and_site_cells_look_at_the_end_of_the_repeats(repeat, action):
    results = first_stage(s135=(8, 10, 8))
    plan = go(results, {} if repeat is None else {FIRST: result(repeat)})
    assert len(RANK_SITE) == 24 and actions(plan, RANK_SITE) == {action}
    assert len(OL1) == 8 and actions(plan, OL1) == {"돈다"}
    assert plan.measurement.action == "돈다"
    assert plan.steps[FIRST].action == ("되풀이한다" if repeat in (None, 1) else "끝남")


def test_without_a_preliminary_success_the_rank_and_site_cells_run_at_once():
    plan = go(first_stage())
    assert actions(plan, [*RANK_SITE, *OL1]) == {"돈다"} and plan.measurement.action == "돈다"


def test_one_confirmed_and_one_pending_success_still_wait():
    plan = go(first_stage(s135=(10, 10, 8)), {FIRST: result(10)})
    assert actions(plan, RANK_SITE) == {"기다림"} and actions(plan, OL1) == {"돈다"}


def test_the_first_stage_runs_after_the_gate_and_the_measurement_waits_for_nothing_else():
    plan = go()
    assert plan.cells("돈다") == [c for c in REQUIRED_CELLS if stage(c) == 1]
    assert plan.measurement.action == "돈다" and not plan.finished
    plan = go(gates={"s135": None, "s360": None})
    assert set(plan.cells("기다림")) == set(REQUIRED_CELLS) and plan.measurement.action == "기다림"


def test_the_successes_of_a_stage_are_repeated_together():
    results = first_stage(s135=(8, 10, 8))
    del results[Cell("s360", 10)]
    assert go(results).steps[FIRST].action == "기다림"
    results[Cell("s360", 10)] = result(8)
    assert go(results).steps[FIRST].why == "되풀이 세계 2003, 2004, 2005"


def test_the_repeats_of_stage_2_do_not_wait_for_cells_that_need_not_run():
    results = {**first_stage(s135=(8, 10, 8)), **{c: result(8, rho=F(0)) for c in OL1}}
    results[ol1(1)] = result(10, rho=F(1))
    assert go(results).steps[ol1(1)].action == "기다림"
    plan = go(results, {FIRST: result(10)}, measured=True)
    assert plan.steps[ol1(1)].why == "되풀이 세계 2006, 2007, 2008"
    plan = go(results, {FIRST: result(10), ol1(1): result(8)}, measured=True)
    assert plan.finished and actions(plan, [*THIRD, *FOURTH]) == {"돌리지 않음"}


def test_the_repeat_worlds_are_those_of_the_registered_table():
    for number, seeds in stages.REPEAT_SEEDS.items():
        assert f"| 단계 {number}의 되풀이 | {', '.join(map(str, seeds))} |" in CRITERIA


# --- (5) base와 ctx로 정해지는 판정 불가 -------------------------------------------------------------

HITS = {
    "5·5·5": ((5, 5, 5), {1: [5], 3: [5], 10: [5]}),
    "3·6·5": ((3, 6, 5), {1: [3], 3: [6], 10: [5]}),
    "4·5·6": (((4, (5,)), 5, 6), {1: [5], 3: [5], 10: [6]}),
    "2·5·6": (((2, (3, 6)), 5, 6), {1: [3, 6], 3: [5], 10: [6]}),
}


@pytest.mark.parametrize("base", BASES)
@pytest.mark.parametrize("case", HITS)
def test_a_base_undecided_by_base_and_ctx_does_not_run_its_later_cells(case, base):
    orders, conditions = HITS[case]
    # 다른 기반에는 확인된 성공이 있다. rank와 자리의 칸에서도 이 규칙이 시작 조건보다 먼저다.
    results = first_stage(**{base: orders, OTHER[base]: (8, 10, 8)})
    for repeats in ({}, {Cell(OTHER[base], 3): result(10)}, {Cell(OTHER[base], 3): result(8)}):
        plan = go(results, repeats)
        mine = [c for c in REQUIRED_CELLS if c.base == base and stage(c) > 1]
        assert len(mine) == 26 and actions(plan, mine) == {"돌리지 않음"}
        states = {record.cell: record for record in plan.records}
        assert {states[c].judged for c in mine} == {BASE_CTX}
        assert {states[c].state.kind for c in mine} == {"판정 불가"}
        assert plan.base_ctx[base]["conditions"] == conditions
        for k, hit in conditions.items():
            assert f"k = {k}: 순서 {', '.join(map(str, hit))}" in plan.steps[mine[0]].why
        assert plan.measurement.action == "돈다"
        others = [c for c in OL1 if c.base != base]
        assert actions(plan, others) == {"돈다"}


@pytest.mark.parametrize(
    "orders", [(4, 5, 6), (2, 5, 6), (7, 5, 5), (5, 8, 5), (5, 5, 9), (10, 5, 5), (3, 6, 11)]
)
def test_one_cell_with_no_true_condition_keeps_the_base_running(orders):
    plan = go(first_stage(s135=orders))
    assert plan.base_ctx["s135"]["hit"] is False
    assert actions(plan, OL1) == {"돈다"}


@pytest.mark.parametrize("orders", [(1, 5, 5), ((1, (3, 5, 6)), 5, 5), (1, 8, 8)])
def test_an_invalid_cell_leaves_the_rule_open(orders):
    plan = go(first_stage(s135=orders))
    assert plan.base_ctx["s135"]["hit"] is None
    assert "INVALID인 칸을 다시 돈 뒤에 본다(k = 1)" in plan.steps[ol1(1)].why
    mine = [c for c in REQUIRED_CELLS if c.base == "s135" and stage(c) > 1]
    assert actions(plan, mine) == {"기다림"} and plan.steps[Cell("s135", 1)].action == "돈다"
    assert actions(plan, [c for c in OL1 if c.base == "s360"]) == {"돈다"}
    assert plan.measurement.action == "돈다"


def test_both_bases_undecided_by_base_and_ctx_end_after_the_measurement():
    results = first_stage((5, 5, 5), (6, 6, 6))
    plan = go(results)
    assert plan.measurement.action == "돈다" and not plan.finished
    plan = go(results, measured=True)
    assert plan.finished and not plan.cells("돈다") and not plan.cells("기다림")
    found = overall.whole(plan.records, measured=True)
    assert found["text"] == "판정 불가" and found["states_by_base"]["s135"]["NOT RUN"] == 0


def test_conditions_that_could_not_be_computed_stop_the_plan():
    results = first_stage(s135=(2, 5, 5))
    results[Cell("s135", 1)]["orders"] |= dict.fromkeys(("3", "4", "5", "6"))
    found = stages.plan(PASSED, results, {}, measured=False)
    assert found.action == "멈추고 보고" and "셈할 수 없다" in found.stop
    results[FIRST] = result(8)
    assert go(results).base_ctx["s135"]["hit"] is False


# --- (6) 단계 3과 4 -----------------------------------------------------------------------------


def through_two():
    return {**first_stage(), **second_stage()}


def test_stage_3_starts_after_stage_2_without_a_success_and_stage_4_after_stage_3():
    results = through_two()
    assert actions(go(results), THIRD) == {"기다림"}  # OL-1의 측정이 남았다
    plan = go(results, measured=True)
    assert actions(plan, THIRD) == {"돈다"} and actions(plan, FOURTH) == {"기다림"}
    assert plan.steps[later(1, method="ol1-one")].why.endswith("쓰기 방식은 OL-1 소규모의 1차 근사")
    results |= {c: result(8) for c in THIRD if c.write_method == "untrained"}
    assert actions(go(results, measured=True), FOURTH) == {"기다림"}
    results |= {later(k, b, method="ol1-first"): result(8) for k in (1, 3) for b in BASES}
    plan = go(results, measured=True)
    assert actions(plan, FOURTH) == {"돈다"} and not plan.finished
    results |= {dataclasses.replace(c, augmentation="c"): r for c, r in results.items()
                if c.augmentation == "b"}  # fmt: skip
    plan = go(results, measured=True)
    assert plan.finished and overall.whole(plan.records, measured=True)["row"] == 3


def test_a_cell_of_stage_2_not_yet_judged_or_repeated_holds_stage_3():
    results = through_two()
    del results[Cell("s360", 10, "all7-r8")]
    assert actions(go(results, measured=True), THIRD) == {"기다림"}
    results = {**through_two(), rank_site(1): result(10, rho=F(1))}
    plan = go(results, measured=True)
    assert actions(plan, THIRD) == {"기다림"} and plan.steps[rank_site(1)].action == "되풀이한다"


@pytest.mark.parametrize("cell", [rank_site(1), ol1(3, "s360", "ol1-second")])
def test_a_confirmed_success_of_a_full_site_ends_the_later_stages(cell):
    results = {**through_two(), cell: result(10, rho=F(1))}
    plan = go(results, {cell: result(10)}, measured=True)
    assert actions(plan, [*THIRD, *FOURTH]) == {"돌리지 않음"} and plan.finished
    assert {r.judged for r in plan.records if stage(overall.slot(r.cell)) > 2} == {NONE}


def test_a_success_of_a_variant_site_does_not_hold_stages_3_and_4():
    variant = Cell("s135", 1, "all7-r8")
    results = {**through_two(), variant: result(10, rho=F(1))}
    for repeats in ({}, {variant: result(10)}):
        assert actions(go(results, repeats, measured=True), THIRD) == {"돈다"}


def test_a_success_of_stage_3_ends_stage_4():
    results = {**through_two(), **{c: result(8) for c in THIRD if c.write_method == "untrained"}}
    results |= {later(k, b, method="ol1-first"): result(8) for k in (1, 3) for b in BASES}
    results[later(1)] = result(10)
    assert actions(go(results, measured=True), FOURTH) == {"기다림"}
    plan = go(results, {later(1): result(10)}, measured=True)
    assert actions(plan, FOURTH) == {"돌리지 않음"} and plan.finished


def test_a_base_stopped_at_the_gate_runs_in_no_stage():
    gates = {"s135": ["바닥이 높다"], "s360": []}
    stopped = [c for c in REQUIRED_CELLS if c.base == "s135"]
    first = {c: r for c, r in first_stage().items() if c.base == "s360"}
    every = {**first, **second_stage(skip=("s135",))}
    for results, measured in (({}, False), (first, False), (every, True)):
        plan = go(results, gates=gates, measured=measured)
        assert len(stopped) == 29 and actions(plan, stopped) == {"돌리지 않음"}
        assert {r.judged for r in plan.records if r.cell.base == "s135"} == {CALIBRATION}
        assert "바닥이 높다" in plan.steps[FIRST].why
        assert plan.cells("돈다")
    assert actions(plan, [c for c in THIRD if c.base == "s360"]) == {"돈다"}


def test_without_a_passed_base_nothing_runs():
    plan = go(gates={"s135": ["천장이 낮다"], "s360": ["형식이 맞지 않는다"]})
    assert plan.cells("돌리지 않음") == list(REQUIRED_CELLS)
    assert plan.measurement.action == "돌리지 않음" and plan.finished and plan.ol1 is None


# --- (7) OL-1의 미분 방식 ------------------------------------------------------------------------

HALF = F(1, 2)
SECOND = "ol1-second"


@pytest.mark.parametrize(
    ("given", "method"),
    [
        ({ol1(1): (7, HALF), ol1(3): (8, F(1, 5)), ol1(1, method=SECOND): (11, F(3, 8))}, SECOND),
        ({ol1(1): (8, F(1, 5)), ol1(3, "s360", SECOND): (8, F(1, 5))}, "ol1-first"),
        ({ol1(1): (7, HALF), ol1(1, method=SECOND): (8, F(-3))}, SECOND),
        ({ol1(1): (8, F(-3)), ol1(1, method=SECOND): (1, F(3))}, "ol1-first"),
        ({ol1(1): (7, HALF), ol1(1, method=SECOND): (9, HALF)}, "ol1-first"),
        ({ol1(1, "s360"): (10, F(2, 3)), ol1(1, method=SECOND): (10, F(3, 5))}, "ol1-first"),
        ({ol1(10, method=SECOND): (10, F(9)), ol1(1): (8, F(0))}, "ol1-first"),
        ({later(1, method=SECOND): (10, F(9)), ol1(1): (8, F(0))}, "ol1-first"),
        ({}, "ol1-first"),
    ],
)
def test_the_method_with_the_larger_best_point_is_used(given, method):
    results = {cell: result(order, rho=rho) for cell, (order, rho) in given.items()}
    assert stages.ol1_method(results)["method"] == method


def test_the_points_are_compared_as_fractions():
    names = ("base", "ctx", "write", "wrong")
    two, less = (
        stats.estimate({**dict(zip(names, counts)), "rival": 0}, 40).rho_judged
        for counts in ((9, 19, 29, 4), (8, 20, 31, 4))
    )
    assert (two, less) == (F(2), F(23, 12))
    results = {ol1(1): result(11, rho=less), ol1(1, method=SECOND): result(11, rho=two)}
    assert stages.ol1_method(results) == {
        "method": SECOND, "best": {"ol1-first": less, SECOND: two}
    }  # fmt: skip
    # float64로는 같은 두 값
    near = {ol1(1): F(1, 3), ol1(1, method=SECOND): F(1, 3) + F(1, 10**30)}
    results = {cell: result(11, rho=rho) for cell, rho in near.items()}
    assert stages.ol1_method(results)["method"] == SECOND
    with pytest.raises(TypeError):
        stages.ol1_method({ol1(1): result(11, rho=0.375)})


def test_stage_3_runs_the_chosen_method_only():
    results = {**through_two(), ol1(3, method=SECOND): result(11, rho=F(3, 8))}
    plan = go(results, measured=True)
    assert plan.ol1["method"] == SECOND
    assert plan.steps[later(1, method="ol1-one")].why.endswith("쓰기 방식은 OL-1 소규모의 2차 미분")
    go({**results, later(1, method=SECOND): result(8)}, measured=True)
    wrong = {**results, later(1, method="ol1-first"): result(8)}
    assert "미분 방식이 아니다" in stages.plan(PASSED, wrong, {}, measured=True).stop


# --- 적히지 않은 상태(5.5절) ----------------------------------------------------------------------

GOOD = first_stage()
ONE = Cell("s135", 1)
SPLIT = {**result(10), "judgement": "판정 불가(읽기 갈림)", "order_table_judgement": S}
UNWRITTEN = {
    "모르는 판정": (PASSED, {**GOOD, ONE: {**result(8), "judgement": "예비 반증"}}, {}, False),
    "순서표와 다른 판정": (PASSED, {**GOOD, ONE: {**result(8), "judgement": S}}, {}, False),
    "조건이 없는 결과": (PASSED, {**GOOD, ONE: {"judgement": R}}, {}, False),
    "필수가 아닌 칸": (PASSED, {**GOOD, ol1(10): result(8)}, {}, False),
    "미분 방식이 없는 칸": (PASSED, {**GOOD, later(1, method="ol1-one"): result(8)}, {}, False),
    "한 칸의 결과 둘": (
        PASSED, {later(1, method=m): result(8) for m in ("ol1-first", SECOND)}, {}, False,
    ),
    "기반 하나의 관문": ({"s135": []}, {}, {}, False),
    "모르는 관문의 조건": ({"s135": ["걸림"], "s360": []}, {}, {}, False),
    "글자 하나인 관문": ({"s135": "통과", "s360": []}, {}, {}, False),
    "관문에 걸린 기반의 결과": ({"s135": ["천장이 낮다"], "s360": []}, GOOD, {}, False),
    "관문을 보지 않은 기반의 결과": ({"s135": None, "s360": []}, GOOD, {}, False),
    "걸리지 않은 기반의 보정 단계": (PASSED, {ONE: {"judgement": CALIBRATION}}, {}, False),
    "조건이 아닌 base·ctx": (PASSED, {**GOOD, ol1(1): {"judgement": BASE_CTX}}, {}, False),
    "돌리지 않는 칸의 결과": (
        PASSED, {**first_stage(s135=(5, 5, 5)), ol1(1): result(5)}, {}, False,
    ),
    "판정 없는 되풀이": (PASSED, {}, {ONE: result(10)}, False),
    "INVALID의 되풀이": (PASSED, first_stage(s135=(1, 8, 8)), {ONE: result(10)}, False),
    "되풀이의 보정 단계": (
        PASSED, first_stage(s135=(10, 8, 8)), {ONE: {"judgement": CALIBRATION}}, False,
    ),
    "시작하지 않은 단계 3": (PASSED, {**GOOD, later(1): result(8)}, {}, False),
    "통과한 기반 없는 측정": ({b: ["천장이 낮다"] for b in BASES}, {}, {}, True),
}  # fmt: skip


@pytest.mark.parametrize("case", UNWRITTEN)
def test_a_state_that_is_not_registered_stops_with_a_report(case):
    gates, results, repeats, measured = UNWRITTEN[case]
    found = stages.plan(gates, results, repeats, measured=measured)
    assert found.action == "멈추고 보고" and found.stop
    assert not found.steps and found.measurement is None and not found.finished
    assert found.cells("돈다") == []


def test_a_written_ruling_and_a_split_reading_are_known_states():
    results = first_stage(s135=(5, 5, 5))
    results |= {ol1(1): {"judgement": BASE_CTX}, ol1(3): {"judgement": NONE}}
    assert go(results).steps[ol1(1)].action == "돌리지 않음"
    plan = go({**GOOD, ONE: SPLIT}, {ONE: result(10)})
    assert plan.steps[ONE].action == "끝남" and plan.steps[ONE].why == "판정 불가(읽기 갈림)"


def test_an_invalid_repeat_is_run_again():
    plan = go(first_stage(s135=(8, 10, 8)), {FIRST: result(1)})
    assert plan.steps[FIRST].action == "되풀이한다"


def test_the_flags_of_the_results_reach_the_whole():
    results = first_stage()
    results[ONE]["flags"] = [{"name": "발산", "of": None}, {"name": "경계", "of": "ΔPPL +1%"}]
    assert overall.whole(go(results).records, measured=False)["flagged"]["발산"] == 1


# --- (9) (10) dev 되풀이 --------------------------------------------------------------------------


def dev(given=None, base="s135"):
    return stages.dev_repeats(records(given), base)


def test_only_the_confirmed_cells_of_the_base_are_repeated_in_the_dev_worlds():
    mine, other, failed = Cell("s135", 3), Cell("s360", 1), Cell("s135", 1)
    given = {mine: (S, S), other: (S, S), failed: (S, R)}
    found = dev(given)
    assert (found["result"], found["cells"]) == ("되풀이한다", [mine])
    assert found["others"] == [{"cell": other, "result": "NOT RUN(넘기는 기반이 아님)"}]
    found = dev({other: (S, S)})
    assert (found["result"], found["cells"]) == ("NOT RUN(넘기는 기반이 아님)", [])
    assert dev({failed: (S, R), other: S})["result"] == "NOT RUN(되풀이할 칸 없음)"


@pytest.mark.parametrize("given", [{}, {Cell("s135", 3): (S, S)}])
def test_the_dev_repeat_waits_for_the_base(given):
    assert dev(given, None) == {"result": "기반 확정을 기다림", "cells": [], "others": []}
    with pytest.raises(ValueError):
        dev(given, "s1700")


def test_the_nameless_floor_of_a_dev_bundle():
    assert stages.dev_floor(F(1, 5), 4) == F(1, 4)
    assert stages.dev_floor(F(3, 20), 10) == F(3, 20)
    for wrong in ((0.2, 4), (F(1, 5), 1), (F(1, 5), 0), (F(1, 5), True)):
        with pytest.raises(ValueError):
            stages.dev_floor(*wrong)


def counts(base, ctx, write, wrong, rival=3) -> dict:
    return {"base": base, "ctx": ctx, "write": write, "wrong": wrong, "rival": rival}


def test_a_bundle_of_five_gives_the_estimates_of_the_toy_world():
    for numbers in itertools.product((4, 8, 9), (8, 9, 20, 32), (0, 8, 24), (4, 9), (0, 3)):
        found = stages.dev_estimate(counts(*numbers), 40, bundle=5, paired=True)
        assert found.estimates == stats.estimate(counts(*numbers), 40) and found.may_succeed


def test_the_floor_of_the_bundle_enters_the_estimate():
    found = stages.dev_estimate(counts(8, 32, 24, 4), 40, bundle=4, paired=True).estimates
    assert (found.floor, found.d_name) == (F(1, 4), F(11, 20))
    assert found.rho_name == F(7, 11) == found.rho_judged


def test_a_task_without_pairs_or_bundles_is_not_a_success():
    found = stages.dev_estimate(counts(8, 32, 32, 4, rival=0), 40, bundle=4, paired=False)
    assert found.estimates.relation is None and found.marks == ("관계 구별 미확인",)
    assert found.estimates.rho_judged == 1 and not found.may_succeed
    found = stages.dev_estimate(counts(8, 32, 32, 4), 40, bundle=None, paired=True)
    assert found.marks == ("이름 연결 미확인",) and not found.may_succeed
    values = found.estimates
    assert (values.rho, values.rho_content) == (F(1), F(7, 6)) and values.relation == F(32, 35)
    assert values.floor is values.d_name is values.rho_name is values.rho_judged is None
    both = stages.dev_estimate(counts(8, 8, 8, 4), 40, bundle=None, paired=False)
    assert both.marks == ("관계 구별 미확인", "이름 연결 미확인") and both.estimates.rho is None
    for mark in both.marks:
        assert f"「{mark}」" in CRITERIA


# --- (11) 명령줄 --------------------------------------------------------------------------------


def states(given=None, default=R, **changed) -> dict:
    cells = [
        {"cell": vars(r.cell), "judged": r.judged, "repeated": r.repeated, "flags": list(r.flags)}
        for r in records(given, default)
    ]
    record = {
        "format": "spk1-states-1", "counts_as_evidence": False, "base": "s135",
        "ol1_measured": True, "cells": cells,
    }  # fmt: skip
    return {**record, **changed}


def run(tmp_path, capsys, record) -> tuple[int, str, str]:
    path = tmp_path / "states.json"
    path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    code = stages.main([str(path)])
    assert [p.name for p in tmp_path.iterdir()] == ["states.json"]
    return code, *capsys.readouterr()


def test_the_command_reads_the_58_states(tmp_path, capsys):
    code, out, _ = run(tmp_path, capsys, states({Cell("s360", 3): (S, S)}))
    found = json.loads(out)
    assert code == 0 and found["mark"] == "리허설(근거 아님)"
    assert found["whole"]["row"] == 1 and found["hand_over"]["result"] == "넘길 칸 없음"
    assert found["dev_repeats"]["others"][0]["cell"].startswith("단계 1, 360M")


def broken(key, value) -> dict:
    record = states()
    record["cells"][5][key] = value
    return record


BROKEN = {
    "57칸": states(cells=states()["cells"][:-1]),
    "칸이 없음": states(cells=[]),
    "59칸": states(cells=[*states()["cells"], states()["cells"][0]]),
    "선택 칸": broken("cell", vars(ol1(10))),
    "최종 상태를 적음": broken("state", "확인된 성공"),
    "모르는 판정": broken("judged", "확인된 성공"),
    "빈 판정": broken("judged", None),
    "모르는 표시": broken("flags", ["좋다"]),
    "모르는 key": states(threshold=1),
    "모르는 기반": states(base="s1700"),
    "글자인 측정": states(ol1_measured="yes"),
    "다른 형식": states(format="spk1-result-1"),
    "목록": [],
}


@pytest.mark.parametrize("case", BROKEN)
def test_the_command_does_not_run_without_all_the_states(case, tmp_path, capsys):
    code, out, error = run(tmp_path, capsys, BROKEN[case])
    assert (code, out) == (2, "") and error


def test_a_key_missing_from_a_cell_is_not_filled_in(tmp_path, capsys):
    for key in ("cell", "judged", "repeated", "flags"):
        record = states()
        del record["cells"][5][key]
        assert run(tmp_path, capsys, record)[0] == 2


def test_no_module_writes_a_file_of_states_and_the_first_part_does_not_judge_the_whole():
    for path in sorted((SPK1 / "judge").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        if path.name in ("overall.py", "stages.py"):
            called = {
                node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id
                for node in ast.walk(ast.parse(text))
                if isinstance(node, ast.Call) and isinstance(node.func, (ast.Attribute, ast.Name))
            }
            assert not called & {"open", "write_bytes", "write_text", "create_once", "mkdir"}
        else:
            assert "spk1-states" not in text
            assert not re.search(r"import .*\b(overall|stages)\b", text), path.name

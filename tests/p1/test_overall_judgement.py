"""필수 칸, 최종 상태, 전체 판정, 넘기는 칸(criteria.md 5.2·5.3·6절)."""

from __future__ import annotations

import itertools
import re
from collections import Counter

import pytest

from experiments.p1.spk1.judge import overall, stages
from experiments.p1.spk1.judge.cell import Cell
from experiments.p1.spk1.judge.overall import REQUIRED_CELLS, Found, State, final_state
from tests.p1.test_overall_common import (
    BASE_CTX, BASES, CALIBRATION, CRITERIA, INVALID, M, NONE, R, S, U, later, ol1, rank_site,
    records, stage,
)  # fmt: skip

SEVEN = Cell("s135", 3, "all7-r8")

# --- (1) 필수 칸 --------------------------------------------------------------------------------

SITES = {
    "전 층 r8": ["down-all-r8"], "전 층 r4, 전 층 r16": ["down-all-r4", "down-all-r16"],
    "매 5층 r16, 7행렬 r8": ["down-every5-r16", "all7-r8"],
}  # fmt: skip
METHODS = {
    "학습 없음": ["untrained"], "OL-1 소규모의 1차 근사, 2차 미분": ["ol1-first", "ol1-second"],
    "OL-1 소규모(미분 방식 하나)": ["ol1-one"],
}  # fmt: skip


def registered() -> list[tuple[int, list[Cell], int]]:
    """5.2절의 표의 행마다 (단계, 칸들, 적힌 칸 수)."""
    text = CRITERIA.split("**필수 칸(합 58칸).**")[1].split("**시작하는 조건.**")[0]
    lines = [line for line in text.splitlines() if line.startswith("|")][2:]
    rows = []
    for line in lines:
        number, _, site, method, augmentation, steps, count = (
            c.strip() for c in line.strip("|").split("|")
        )
        kind = "none" if augmentation == "없음" else {"(나)": "b", "(다)": "c"}[augmentation[:3]]
        cells = [
            Cell(base, int(k), one, kind, how)
            for one, how in itertools.product(SITES[site], METHODS[method])
            for base in BASES
            for k in steps.split(", ")
        ]
        rows.append((int(number), cells, int(re.search(r"= (\d+)$", count)[1])))
    return rows


def test_the_required_cells_are_those_of_the_registered_table():
    rows = registered()
    assert [(cell, at) for at, cells, _ in rows for cell in cells] == [
        (cell, place.stage) for cell, place in REQUIRED_CELLS.items()
    ]
    assert all(len(cells) == count for _, cells, count in rows)
    by_stage = Counter()
    for at, _, count in rows:
        by_stage[at] += count
    assert by_stage == {1: 6, 2: 32, 3: 10, 4: 10}
    assert Counter(map(stage, REQUIRED_CELLS)) == by_stage
    assert len(REQUIRED_CELLS) == 58
    assert sum(cell.site.startswith("down-all-") for cell in REQUIRED_CELLS) == 46
    assert sum(cell.site in ("down-every5-r16", "all7-r8") for cell in REQUIRED_CELLS) == 12
    assert Counter(cell.base for cell in REQUIRED_CELLS) == {"s135": 29, "s360": 29}


def test_the_tenth_step_of_ol1_is_optional_and_not_required():
    for cell in (ol1(10), ol1(10, method="ol1-second"), later(10, method="ol1-first")):
        assert overall.is_optional(cell) and overall.slot(cell) is None
    assert not any(map(overall.is_optional, REQUIRED_CELLS))
    assert not overall.is_optional(Cell("s135", 10, "down-all-r4", write_method="ol1-first"))
    with pytest.raises(ValueError, match="not a required cell"):
        overall.whole([*records(), Found(ol1(10), S)], measured=True)


# --- (2) 최종 상태 ------------------------------------------------------------------------------

UD = "판정 불가"
WAITING = "판정 불가(되풀이 대기)"
FAILED = "중간(되풀이에서 성공하지 못함)"
# 판정 세계의 판정 -> 되풀이가 (성공, 반증, 중간, 판정 불가, INVALID, 없음)일 때의 최종 상태
STATES = {
    S: ("확인된 성공", FAILED, FAILED, "판정 불가(되풀이)", WAITING, WAITING),
    R: ("반증", "반증", "반증", "반증", "반증", "반증"),
    M: ("중간", "중간", "중간", "중간", "중간", "중간"),
    UD: ("판정 불가", "판정 불가", "판정 불가", "판정 불가", "판정 불가", "판정 불가"),
    INVALID: (
        "NOT RUN(INVALID)", "NOT RUN(INVALID)", "NOT RUN(INVALID)",
        "NOT RUN(INVALID)", "NOT RUN(INVALID)", "NOT RUN(INVALID)",
    ),
    NONE: ("NOT RUN", "NOT RUN", "NOT RUN", "NOT RUN", "NOT RUN", "NOT RUN"),
}  # fmt: skip
CASES = [
    (judged, repeated, state)
    for judged, row in STATES.items()
    for repeated, state in zip((S, R, M, UD, INVALID, NONE), row, strict=True)
]


@pytest.mark.parametrize(("judged", "repeated", "state"), CASES)
def test_the_final_state_of_every_pair_of_judgements(judged, repeated, state):
    assert len(CASES) == 36
    assert final_state(judged, repeated).text == state
    assert Found(Cell("s135", 1), judged, repeated).confirmed == (judged == repeated == S)


def test_the_reason_of_an_undecided_cell_is_kept():
    assert final_state(CALIBRATION) == State("판정 불가", "보정 단계")
    assert final_state(BASE_CTX) == State("판정 불가", "base·ctx")
    assert final_state("판정 불가(읽기 갈림)", S).text == "판정 불가(읽기 갈림)"
    assert final_state(S, "판정 불가(정밀도)").text == "판정 불가(되풀이: 정밀도)"


@pytest.mark.parametrize(
    "judgements", [("예비 성공",), ("확인된 성공",), ("",), (S, "예비 성공"), (S, CALIBRATION)]
)
def test_an_unknown_judgement_has_no_state(judgements):
    with pytest.raises(ValueError):
        final_state(*judgements)


# --- (3) 전체 판정 ------------------------------------------------------------------------------


def whole(given=None, default=R, measured=True, **more):
    return overall.whole(records(given, default, **more), measured=measured)


def test_every_cell_refuted_is_row_3_whatever_an_optional_cell_says():
    plain = whole()
    assert (plain["row"], plain["text"]) == (3, "반증(장난감 세계)")
    for judged, repeated in ((M, NONE), (S, NONE), (S, S)):
        optional = [Found(ol1(10), judged, repeated)]
        found = overall.whole(records(), measured=True, optional=optional)
        assert found["row"] == 3 and found["optional"][0]["judged"] == judged
        assert {**found, "optional": []} == plain
    with pytest.raises(ValueError, match="not an optional cell"):
        overall.whole(records(), measured=True, optional=[Found(ol1(3), S)])


def test_a_success_of_a_variant_site_alone_is_row_2():
    found = whole({SEVEN: (S, S)})
    assert (found["row"], found["judgement"]) == (2, "자리 변형에서만 성공(장난감 세계, 일차 확인)")
    (success,) = found["successes"]
    assert success["marks"] == ["가지의 자리를 바꾼 변형에서"]
    assert success["cell"] == "단계 2, 135M, 7행렬 r8, 학습 없는 쓰기, 증강 없음, k = 3"
    assert "D-51" in found["notes"][0] and "어느 행렬" in found["notes"][1]
    assert found["states_of_full_sites"]["반증"] == 46 and not found["in_progress"]
    assert len(whole({Cell("s135", 3, "down-every5-r16"): (S, S)})["notes"]) == 1


def test_one_base_stopped_at_calibration_and_the_other_refuted_is_row_5():
    found = whole(default=lambda cell: CALIBRATION if cell.base == "s135" else R)
    assert (found["row"], found["text"]) == (5, "판정 불가")
    assert found["states_by_base"]["s135"]["판정 불가"] == 29
    assert found["states_by_base"]["s360"]["반증"] == 29


def test_one_cell_not_run_is_row_5_and_in_progress():
    for state in (NONE, INVALID):
        found = whole({later(3, augmentation="c"): state})
        assert (found["row"], found["text"]) == (5, "판정 불가, 진행 중")
        assert found["left"]["cells"] == ["단계 4, 135M, 전 층 r8, 학습 없는 쓰기, 증강 (다), k = 3"]


NINE = "판정 불가(원능력 측정 없음)"
LAST = later(10, augmentation="c")


@pytest.mark.parametrize(
    ("given", "row", "text"),
    [
        ({LAST: NINE}, 5, "판정 불가"),  # 57칸은 반증
        ({LAST: NINE, Cell("s360", 3): M}, 4, "중간"),  # 56칸은 반증
        ({LAST: NINE, SEVEN: (S, S)}, 2, "자리 변형에서만 성공(장난감 세계, 일차 확인)"),
        ({LAST: NINE, later(1): (S, S)}, 1, "성공(장난감 세계, 일차 확인)"),
        ({LAST: (S, NINE)}, 5, "판정 불가"),
        ({LAST: (S, NINE), Cell("s360", 3): M}, 4, "중간"),
    ],
)
def test_a_cell_that_must_be_measured_again_keeps_the_whole_in_progress(given, row, text):
    """행은 최종 상태만으로 정하고 「진행 중」만 붙는다(5.3절). 다시 잰 뒤에는 붙지 않는다."""
    found = whole(given)
    assert (found["row"], found["judgement"]) == (row, text)
    assert (found["in_progress"], found["text"]) == (True, f"{text}, 진행 중")
    state = NINE if given[LAST] == NINE else "판정 불가(되풀이: 원능력 측정 없음)"
    assert found["states"][overall.name(LAST)] == state
    assert found["left"] == {"cells": [], "ol1_measurement": False}
    measured = whole({**given, LAST: U})
    assert (measured["row"], measured["text"]) == (row, text) and not measured["in_progress"]


def test_a_repeat_of_a_cell_that_did_not_succeed_is_not_measured_again():
    """판정이 성공이 아닌 칸의 되풀이는 최종 상태에 들지 않는다."""
    assert whole({LAST: (R, NINE)})["text"] == "반증(장난감 세계)"


def test_one_success_of_a_full_site_is_row_1():
    found = whole({Cell("s360", 3): (S, S)})
    assert (found["row"], found["text"]) == (1, "성공(장난감 세계, 일차 확인)")
    assert [one["marks"] for one in found["successes"]] == [[]]


def test_a_middle_cell_is_row_4():
    assert whole({Cell("s360", 3): M})["row"] == 4
    assert whole({Cell("s360", 3): (S, R)})["row"] == 4
    assert whole({Cell("s360", 3): M, SEVEN: (S, S)})["row"] == 2


FINAL = {"확인된 성공": (S, S), "반증": R, "중간": M, "판정 불가": U, "NOT RUN": NONE}


def test_every_mixture_of_states_has_exactly_one_row():
    mixtures = [c for n in range(1, 6) for c in itertools.combinations(FINAL, n)]
    seen = Counter()
    for full, variant in itertools.product(mixtures, mixtures):
        kinds = {True: itertools.cycle(full), False: itertools.cycle(variant)}
        made = records(default=lambda c: FINAL[next(kinds[c.site.startswith("down-all-")])])
        every = {*full, *variant}
        rows = {
            1: "확인된 성공" in full,
            2: "확인된 성공" not in full and "확인된 성공" in variant,
            3: every == {"반증"},
            4: "확인된 성공" not in every and "중간" in every,
            5: not {"확인된 성공", "중간"} & every and every != {"반증"},
        }
        (expected,) = [row for row, hit in rows.items() if hit]
        found = overall.whole(made, measured=True)
        assert found["row"] == expected
        if expected != 1:
            assert found["in_progress"] == ("NOT RUN" in every)
        seen[expected] += 1
    assert set(seen) == {1, 2, 3, 4, 5}


@pytest.mark.parametrize(
    ("changed", "measured", "in_progress"),
    [
        ({}, True, False),  # rank와 자리의 칸, 단계 3과 4는 돌리지 않아도 된다
        ({}, False, True),
        ({ol1(3): NONE}, True, True),
        ({ol1(3): S}, True, True),
        ({Cell("s360", 10): NONE}, True, False),  # 5.3절은 단계 2의 것만 말한다
    ],
)
def test_a_success_is_in_progress_while_stage_2_is_left(changed, measured, in_progress):
    ran = {c: R for c in REQUIRED_CELLS if stage(c) == 1 or c.write_method.startswith("ol1-")}
    given = {c: R for c in ran if stage(c) < 3}
    given |= {Cell("s135", 1): (S, S), **changed}
    found = whole(given, default=NONE, measured=measured)
    assert found["row"] == 1 and found["in_progress"] == in_progress
    if changed == {Cell("s360", 10): NONE}:
        assert len(found["left"]["cells"]) == 1


def test_the_rank_and_site_cells_are_left_when_the_success_is_of_stage_2():
    given = {c: R for c in REQUIRED_CELLS if stage(c) == 1 or c.write_method.startswith("ol1-")}
    given = {c: R for c in given if stage(c) < 3} | {ol1(3): (S, S)}
    found = whole(given, default=NONE)
    assert found["row"] == 1 and found["in_progress"] and len(found["left"]["cells"]) == 24


def test_the_measurement_left_keeps_the_whole_in_progress():
    assert whole(measured=False)["text"] == "반증(장난감 세계), 진행 중"
    stopped = whole(default=CALIBRATION, measured=False)
    assert stopped["text"] == "판정 불가" and not stopped["left"]["ol1_measurement"]


def test_what_is_reported_with_the_whole():
    given = {
        Cell("s135", 1): (S, S), Cell("s135", 3): (S, R), Cell("s360", 1): (S, U),
        Cell("s360", 3): (S, INVALID), ol1(1): (S, S), Cell("s360", 10): M,
    }  # fmt: skip
    flags = {Cell("s135", 10): ["경계", "발산"], ol1(3): ["발산"], SEVEN: ["발산 미확인"]}
    found = overall.whole(records(given, flags=flags), measured=True)
    assert found["states_by_base"] == {
        "s135": {"확인된 성공": 2, "반증": 26, "중간": 1, "판정 불가": 0, "NOT RUN": 0},
        "s360": {"확인된 성공": 0, "반증": 26, "중간": 1, "판정 불가": 2, "NOT RUN": 0},
    }
    assert found["flagged"] == {"발산": 2, "발산 미확인": 1}
    assert found["repeats"] == {
        1: {"repeated": 3, "succeeded": 1}, 2: {"repeated": 1, "succeeded": 1},
        3: {"repeated": 0, "succeeded": 0}, 4: {"repeated": 0, "succeeded": 0},
    }  # fmt: skip
    assert len(found["states"]) == 58


def test_the_marks_of_a_success_are_those_of_the_registered_table():
    ol1_mark = "바깥 loop로 학습한 쓰기에서"
    general, template = "일반 증강 아래에서", "생성기의 템플릿 지식을 쓴 쓰기 증강 아래에서"
    expected = {
        Cell("s135", 1): [], rank_site(1): [], SEVEN: ["가지의 자리를 바꾼 변형에서"],
        ol1(1): [ol1_mark], later(1): [general],
        later(1, method="ol1-second"): [ol1_mark, general],
        later(1, augmentation="c"): [template],
        later(1, augmentation="c", method="ol1-first"): [ol1_mark, template],
    }  # fmt: skip
    for cell, marks in expected.items():
        assert overall.success_marks(cell) == marks
        assert all(f"「{mark}」" in CRITERIA for mark in marks)
    assert overall.name(later(1, method="ol1-second")) == (
        "단계 3, 135M, 전 층 r8, OL-1 소규모의 2차 미분, 증강 (나), k = 1"
    )
    for judgement in overall.WHOLE.values():
        assert f" | {judgement} | " in CRITERIA


# --- (8) 넘기는 칸 ------------------------------------------------------------------------------


def hand(given=None, base="s135", default=R, measured=True):
    return overall.hand_over(records(given, default), base, measured=measured)


ORDERED = [
    Cell("s135", 1), Cell("s135", 3), Cell("s135", 10),
    rank_site(1), rank_site(1, site="down-all-r16"), ol1(1), ol1(1, method="ol1-second"),
    rank_site(3), rank_site(3, site="down-all-r16"), ol1(3), ol1(3, method="ol1-second"),
    rank_site(10), rank_site(10, site="down-all-r16"),
    later(1), later(1, method="ol1-one"), later(3), later(3, method="ol1-one"), later(10),
    later(1, augmentation="c"), later(1, augmentation="c", method="ol1-one"),
    later(3, augmentation="c"), later(3, augmentation="c", method="ol1-one"),
    later(10, augmentation="c"),
]  # fmt: skip


def test_the_first_confirmed_cell_by_stage_k_row_and_value_is_handed_over():
    assert len(ORDERED) == 23  # 한 기반의 전 층 칸
    for at, cell in enumerate(ORDERED):
        found = hand({one: (S, S) for one in ORDERED[at:]})
        assert (found["result"], found["cell"], found["path"]) == ("넘긴다", cell, None)


def test_a_cell_that_failed_its_repeat_is_passed_over():
    assert hand({Cell("s135", 1): (S, R), Cell("s135", 3): (S, S)})["cell"] == Cell("s135", 3)


def test_nothing_is_handed_over_before_the_repeats_end():
    for pending in (Cell("s135", 1), Cell("s135", 10)):
        found = hand({pending: S, Cell("s135", 3): (S, S)})
        assert (found["result"], found["cell"]) == ("되풀이가 끝나기를 기다림", None)
    for other in (Cell("s360", 1), ol1(1), Cell("s135", 1, "all7-r8")):
        assert hand({other: S, Cell("s135", 3): (S, S)})["cell"] == Cell("s135", 3)
    assert hand({SEVEN: S, rank_site(3): (S, S)})["cell"] == rank_site(3)


def test_a_success_of_the_other_base_hands_nothing_over():
    given = {Cell("s360", 3): (S, S)}
    made = records(given)
    assert overall.whole(made, measured=True)["row"] == 1
    found = hand(given)
    assert (found["result"], found["cell"], found["variant"]) == ("넘길 칸 없음", None, None)
    path = found["path"]
    assert path["name"] == "SPK-1이 넘길 칸 없이 끝났을 때의 경로" and path["base"] == "s135"
    assert path["statement"] == "전체 판정은 다른 기반(360M)에서의 성공이다"
    without = "NOT RUN(그 기반에 넘길 가지 없음)"
    assert path["items"]["5"] == {"L1": without, "L2": without}
    assert path["items"]["6"] == {"SPK-1 자신의 dev 세계 되풀이": "NOT RUN(넘기는 기반이 아님)"}
    assert hand(given, base="s360")["cell"] == Cell("s360", 3)


def test_the_path_without_a_branch_after_a_refutation():
    path = hand()["path"]
    assert list(path["items"]) == ["1", "2", "3", "4", "5", "6", "7"]
    assert path["statement"] == "전체 판정은 반증(장난감 세계)이다"
    assert path["items"]["1"]["SPK-3"] == "NOT RUN(SPK-1에 넘길 가지가 없음)"
    assert path["items"]["1"]["SPK-2의 서명 비교, 문자열 라우팅, 추출기의 재현율"] == "돈다"
    assert path["items"]["2"]["D-83의 증강 단계"] == "정해지지 않음"
    assert path["items"]["5"]["L1"].startswith("FAIL이나 NOT RUN")
    assert path["items"]["6"] == {"SPK-1 자신의 dev 세계 되풀이": "NOT RUN(되풀이할 칸 없음)"}
    assert path["items"]["7"] == {"OL-1 본 학습의 방식": "측정 결과로 정한다"}
    stopped = hand(default=CALIBRATION, measured=False)["path"]
    assert stopped["items"]["7"] == {"OL-1 본 학습의 방식": "1차 근사(근거 없는 기본값)"}


def test_a_variant_is_named_but_not_handed_over():
    found = hand({SEVEN: (S, S), Cell("s135", 1, "all7-r8"): (S, S), Cell("s360", 1): R})
    assert found["cell"] is None and found["variant"] == Cell("s135", 1, "all7-r8")
    assert found["path"] is not None


def test_the_path_waits_for_the_end_of_the_stages_and_for_the_base():
    assert hand({later(1): NONE})["result"] == "등록한 단계가 끝나지 않음"
    assert hand(measured=False)["result"] == "등록한 단계가 끝나지 않음"
    waiting = hand({Cell("s360", 3): (S, S)}, base=None)
    assert waiting["result"] == "기반 확정을 기다림" and waiting["path"] is None
    with pytest.raises(ValueError, match="new registration"):
        hand(base="s1700")


def test_every_function_needs_all_58_cells():
    short = records()[:-1]
    for function in (
        lambda: overall.whole(short, measured=True),
        lambda: overall.hand_over(short, "s135", measured=True),
        lambda: stages.dev_repeats(short, "s135"),
    ):
        with pytest.raises(ValueError, match="1 required cells have no record"):
            function()
    twice = [*records(), Found(later(1, method="ol1-first"), R), Found(Cell("s135", 1), R)]
    with pytest.raises(ValueError, match="two records"):
        overall.whole(twice, measured=True)
    with pytest.raises(ValueError, match="not a flag"):
        Found(Cell("s135", 1), R, flags=("발산함",))

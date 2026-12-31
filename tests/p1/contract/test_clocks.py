"""시계 여섯의 타입과 전이. 섞은 입력마다 거부와 오류 코드를 본다(docs/07-state-and-storage.md 1절).

기대값은 모두 손으로 적었다. 원인의 표도 여기 다시 적고 구현의 표를 import하지 않는다.
"""

from __future__ import annotations

import dataclasses
import operator
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

from fcl.contracts.adapter import SourcePiece
from fcl.contracts.clock import Mark
from fcl.contracts.errors import BAD_REQUEST, CLOCK_MISMATCH, ContractError
from fcl.model.contracts.clocks import (
    CAUSES,
    Clocks,
    Experience,
    OptimizerStep,
    RecursionIndex,
    SleepIndex,
    TokenPosition,
    check_transition,
    ticks,
)
from tests.p1.contract.confusion import confusion


@contextmanager
def refused(code, *words):
    """`code`의 ContractError가 나고 오류의 글에 `words`가 모두 있다.

    다른 예외(검사가 빠져 뒤에서 난 AttributeError 같은 것)도 여기서 단언의 실패가 된다.
    """
    with pytest.raises(Exception, match=f"^{code}:") as caught:
        yield caught
    assert isinstance(caught.value, ContractError)
    for word in words:
        assert word in caught.value.message


# --- 값의 타입 -----------------------------------------------------------------------

COUNTERS = {
    "Experience": Experience,
    "TokenPosition": lambda number: TokenPosition("s1", number),
    "RecursionIndex": RecursionIndex,
    "OptimizerStep": OptimizerStep,
    "SleepIndex": SleepIndex,
}
every_counter = pytest.mark.parametrize("name", list(COUNTERS))


@every_counter
def test_a_count_is_a_non_negative_int(name):
    make = COUNTERS[name]
    for number in (True, False, -1, 1.0, "1", None):
        with refused(BAD_REQUEST, name):
            make(number)
    for number in (0, 1, 10**20):
        assert number in dataclasses.asdict(make(number)).values()


def test_a_sequence_id_is_a_whole_item_id():
    for sequence_id in ("", " s1", "s 1", "s1\n", "-s1", "s" * 65, 7, None, b"s1"):
        with refused(BAD_REQUEST, "sequence_id"):
            TokenPosition(sequence_id, 0)
    assert TokenPosition("s" * 64, 0).sequence_id == "s" * 64


@every_counter
def test_a_value_cannot_be_changed(name):
    value = COUNTERS[name](1)
    for field in dataclasses.fields(value):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(value, field.name, 2)


@every_counter
def test_two_clocks_cannot_be_compared_or_added(name):
    value = COUNTERS[name](1)
    for other_name, make in COUNTERS.items():
        for use in (operator.lt, operator.le, operator.gt, operator.ge, operator.add, operator.sub):
            with pytest.raises(TypeError):
                use(value, make(1))
        assert (value == make(1)) is (other_name == name)
    assert value != 1
    assert value != COUNTERS[name](2)
    for convert in (int, operator.index):
        with pytest.raises(TypeError):
            convert(value)


# --- 여섯을 묶은 것 --------------------------------------------------------------------


def clocks(**changes):
    """기준이 되는 시계 여섯. 바꿀 자리만 준다."""
    values = {
        "experience": Experience(3),
        "token": TokenPosition("s1", 40),
        "recursion": RecursionIndex(2),
        "optimizer": OptimizerStep(12),
        "sleep": SleepIndex(1),
        "wall": Mark("clock-a", 5000),
    }
    return Clocks(**{**values, **changes})


@pytest.mark.parametrize(
    "place, value",
    [
        ("experience", OptimizerStep(3)),
        ("experience", 3),
        ("token", Experience(40)),
        ("token", RecursionIndex(40)),
        ("recursion", TokenPosition("s1", 2)),
        ("recursion", SleepIndex(2)),
        ("recursion", 2),
        ("optimizer", SleepIndex(12)),
        ("optimizer", Experience(12)),
        ("optimizer", 12),
        ("sleep", OptimizerStep(1)),
        ("sleep", RecursionIndex(1)),
        ("sleep", 1),
        ("wall", Experience(5000)),
        ("wall", None),
    ],
)
def test_each_place_takes_only_its_own_clock(place, value):
    with refused(CLOCK_MISMATCH, place):
        clocks(**{place: value})


def test_a_subclass_of_a_clock_is_not_that_clock():
    class Loops(Experience):
        pass

    with refused(CLOCK_MISMATCH, "experience"):
        clocks(experience=Loops(3))
    with refused(CLOCK_MISMATCH):
        ticks(Loops(3), Loops(4))


@pytest.mark.parametrize(
    "place, kind, values",
    [
        ("experience", Experience, (3,)),
        ("token", TokenPosition, ("s1", 40)),
        ("recursion", RecursionIndex, (2,)),
        ("optimizer", OptimizerStep, (12,)),
        ("sleep", SleepIndex, (1,)),
        ("wall", Mark, ("clock-a", 5000)),
    ],
)
def test_no_place_takes_a_subclass_of_its_clock(place, kind, values):
    class Other(kind):
        pass

    with refused(CLOCK_MISMATCH, f"{place} takes"):
        clocks(**{place: Other(*values)})


@confusion("recursion-not-observation")
def test_a_recursion_depth_is_not_an_observation_count():
    with refused(CLOCK_MISMATCH, "experience"):
        clocks(experience=RecursionIndex(3))


@confusion("wall-not-count")
@pytest.mark.parametrize("value", [1200, RecursionIndex(3)])
def test_a_number_or_a_loop_count_is_not_a_time(value):
    with refused(CLOCK_MISMATCH, "wall"):
        clocks(wall=value)


@confusion("token-position-not-cost")
def test_a_bare_token_total_is_not_a_token_position():
    with refused(CLOCK_MISMATCH, "token"):
        clocks(token=512)


@pytest.mark.parametrize(
    "mark",
    [Mark("", 5), Mark(None, 5), Mark("c", -1), Mark("c", 1.5), Mark("c", True), Mark("c", "5")],
)
def test_the_values_of_the_wall_mark_are_checked(mark):
    with refused(BAD_REQUEST, "wall"):
        clocks(wall=mark)


@pytest.mark.parametrize("clock_id", [7, ("c",), b"c"])
def test_the_clock_id_of_the_wall_mark_is_a_string(clock_id):
    with refused(BAD_REQUEST, "wall", "clock_id"):
        clocks(wall=Mark(clock_id, 5))


def test_right_clocks_are_accepted_and_frozen():
    now = clocks(wall=Mark("c", 0))
    assert (now.experience, now.wall) == (Experience(3), Mark("c", 0))
    with pytest.raises(dataclasses.FrozenInstanceError):
        now.sleep = SleepIndex(2)


# --- 같은 시계의 두 값의 차 ----------------------------------------------------------------


@pytest.mark.parametrize(
    "start, end, expected",
    [
        (Experience(2), Experience(5), 3),
        (TokenPosition("s1", 40), TokenPosition("s1", 52), 12),
        (RecursionIndex(0), RecursionIndex(4), 4),
        (OptimizerStep(7), OptimizerStep(8), 1),
        (SleepIndex(1), SleepIndex(3), 2),
        (Experience(5), Experience(5), 0),
        (TokenPosition("s1", 40), TokenPosition("s1", 40), 0),
    ],
)
def test_ticks_between_two_values_of_one_clock(start, end, expected):
    assert ticks(start, end) == expected


@pytest.mark.parametrize(
    "start, end",
    [
        (Experience(2), OptimizerStep(5)),
        (RecursionIndex(2), SleepIndex(5)),
        (Experience(2), 5),
        (2, Experience(5)),
        (2, 5),
        (Experience(5), Experience(2)),
        (TokenPosition("s1", 52), TokenPosition("s1", 40)),
    ],
)
def test_ticks_refuses_mixed_or_reversed_values(start, end):
    with refused(CLOCK_MISMATCH):
        ticks(start, end)


@confusion("wall-not-count")
def test_ticks_does_not_count_time():
    with refused(CLOCK_MISMATCH, "Mark"):
        ticks(Mark("clock-a", 5), Mark("clock-a", 9))


@confusion("token-position-not-cost")
def test_positions_of_two_sequences_have_no_distance():
    with refused(CLOCK_MISMATCH, "TokenPosition"):
        ticks(TokenPosition("s1", 40), TokenPosition("s2", 52))


# --- 원인마다의 전이 --------------------------------------------------------------------

NUMBERS = ("experience", "token", "recursion", "optimizer", "sleep")
START = {"experience": 3, "token": 40, "recursion": 2, "optimizer": 12, "sleep": 1}
# "=": 그대로, "+1": 하나 는다, ">": 1 이상 는다, "0": 0이 된다. 열의 차례는 NUMBERS다.
MOVES = {
    "observe": ("+1", "=", "=", "=", "="),
    "resend": ("=", "=", "=", "=", "="),
    "read": ("=", ">", "0", "=", "="),
    "replay": ("=", ">", "0", "=", "="),
    "loop": ("=", "=", "+1", "=", "="),
    "update": ("=", "=", "=", "+1", "="),
    "sleep": ("=", "=", "=", "=", "+1"),
    "resume": ("=", "=", "=", "=", "="),
}
EVERY_CELL = [
    (cause, place, move)
    for cause, moves in MOVES.items()
    for place, move in zip(NUMBERS, moves, strict=True)
]
NOT_RESUME = ("observe", "resend", "read", "replay", "loop", "update", "sleep")
TOKEN_STAYS = ("observe", "resend", "loop", "update", "sleep", "resume")


def numbers(sequence_id="s1", wall=None, **values):
    """수만 준 시계 여섯. 주지 않은 수는 START의 것이다."""
    values = {**START, **values}
    return clocks(
        experience=Experience(values["experience"]),
        token=TokenPosition(sequence_id, values["token"]),
        recursion=RecursionIndex(values["recursion"]),
        optimizer=OptimizerStep(values["optimizer"]),
        sleep=SleepIndex(values["sleep"]),
        wall=wall or Mark("clock-a", 5000),
    )


def after(cause, sequence_id="s1", wall=None, **wrong):
    """START에서 `cause`대로 맞게 움직인 시계. `wrong`의 자리만 그 수로 바꾼다."""
    right = {"=": lambda n: n, "+1": lambda n: n + 1, ">": lambda n: n + 12, "0": lambda n: 0}
    moved = {
        place: right[move](START[place]) for place, move in zip(NUMBERS, MOVES[cause], strict=True)
    }
    if wall is None:
        wall = Mark("clock-b", 70) if cause == "resume" else Mark("clock-a", 6000)
    return numbers(sequence_id, wall, **{**moved, **wrong})


def test_the_names_of_the_causes():
    assert CAUSES == (
        "observe", "resend", "read", "replay", "loop", "update", "sleep", "resume",
    )  # fmt: skip
    assert tuple(MOVES) == CAUSES


@pytest.mark.parametrize("cause", MOVES)
def test_the_right_transition_of_each_cause_passes(cause):
    assert check_transition(numbers(), after(cause), cause) is None


@pytest.mark.parametrize("cause, place, move", EVERY_CELL)
def test_a_wrong_move_in_any_cell_is_refused(cause, place, move):
    n = START[place]
    wrong = {"=": (n + 1, n - 1), "+1": (n, n + 2, n - 1), ">": (n, n - 1), "0": (1, n)}[move]
    for number in wrong:
        with refused(CLOCK_MISMATCH, cause, place):
            check_transition(numbers(), after(cause, **{place: number}), cause)


@confusion("loop-not-experience")
def test_a_loop_is_not_a_new_experience():
    with refused(CLOCK_MISMATCH, "loop", "experience"):
        check_transition(numbers(), after("loop", experience=4), "loop")


@confusion("replay-not-experience")
@pytest.mark.parametrize("cause", ["replay", "sleep"])
def test_a_replay_or_a_sleep_is_not_a_new_experience(cause):
    with refused(CLOCK_MISMATCH, cause, "experience"):
        check_transition(numbers(), after(cause, experience=4), cause)


@confusion("loop-not-token")
@pytest.mark.parametrize("changes", [{"token": 41}, {"token": 80}, {"sequence_id": "s2"}])
def test_a_loop_does_not_move_the_token_position(changes):
    with refused(CLOCK_MISMATCH, "loop", "token"):
        check_transition(numbers(), after("loop", **changes), "loop")


@confusion("recursion-not-observation")
def test_an_observation_does_not_deepen_the_recursion():
    with refused(CLOCK_MISMATCH, "observe", "recursion"):
        check_transition(numbers(), after("observe", recursion=3), "observe")


@confusion("forward-not-optimizer")
@pytest.mark.parametrize("cause", ["read", "replay", "loop"])
def test_computing_without_an_update_is_not_an_optimizer_step(cause):
    with refused(CLOCK_MISMATCH, cause, "optimizer"):
        check_transition(numbers(), after(cause, optimizer=13), cause)


@confusion("optimizer-not-sleep")
@pytest.mark.parametrize("cause, wrong", [("update", {"sleep": 2}), ("sleep", {"optimizer": 13})])
def test_an_update_and_a_finished_sleep_are_two_clocks(cause, wrong):
    with refused(CLOCK_MISMATCH, cause, *wrong):
        check_transition(numbers(), after(cause, **wrong), cause)


@pytest.mark.parametrize("cause", ["read", "replay"])
def test_reading_moves_the_token_and_restarts_the_recursion(cause):
    before = numbers(recursion=3)
    for sequence_id, token in (("s1", 41), ("s2", 1), ("s2", 40), ("s2", 90)):
        check_transition(before, after(cause, sequence_id, token=token), cause)
    for sequence_id, token in (("s1", 40), ("s1", 39), ("s1", 0), ("s2", 0)):
        with refused(CLOCK_MISMATCH, cause, "token"):
            check_transition(before, after(cause, sequence_id, token=token), cause)
    for recursion in (1, 3, 4):
        with refused(CLOCK_MISMATCH, cause, "recursion"):
            check_transition(before, after(cause, recursion=recursion), cause)


@pytest.mark.parametrize("cause", TOKEN_STAYS)
def test_only_reading_changes_the_sequence(cause):
    with refused(CLOCK_MISMATCH, cause, "token"):
        check_transition(numbers(), after(cause, "s2"), cause)


def test_a_loop_with_an_update_is_two_transitions():
    start, both = numbers(), numbers(recursion=3, optimizer=13)
    looped, updated = numbers(recursion=3), numbers(optimizer=13)
    check_transition(start, looped, "loop")
    check_transition(looped, both, "update")
    check_transition(start, updated, "update")
    check_transition(updated, both, "loop")
    for cause in MOVES:
        with refused(CLOCK_MISMATCH, cause):
            check_transition(start, both, cause)


@pytest.mark.parametrize("cause", ["", "forward", "Loop", None, 3, ["loop"]])
def test_an_unknown_cause_is_a_bad_request(cause):
    with refused(BAD_REQUEST, "cause"):
        check_transition(numbers(), numbers(), cause)


# 부르는 쪽이 원인 자리에 잘못 넘긴 조각의 본문. 다른 시험의 글과 겹치지 않는다.
BODY = "Zephyrquartz"
MISPLACED = pytest.mark.parametrize(
    "cause, shown",
    [
        (SourcePiece("0" * 64, "obs", BODY), "not SourcePiece"),
        (BODY, "unknown cause"),
        ([BODY], "not list"),
    ],
    ids=["piece", "text", "list"],
)


@MISPLACED
def test_a_wrong_cause_is_refused_without_showing_it(cause, shown):
    with refused(BAD_REQUEST) as caught:
        check_transition(numbers(), numbers(), cause)
    assert BODY not in str(caught.value)
    assert BODY not in caught.value.message
    assert shown in caught.value.message


def test_an_unknown_cause_is_told_the_eight_names():
    # 다른 인자도 틀렸지만 원인을 먼저 본다.
    with refused(BAD_REQUEST, "unknown cause", *MOVES) as caught:
        check_transition(None, None, "wake")
    assert "wake" not in str(caught.value)


def test_a_transition_is_between_two_sets_of_clocks():
    for before, end in ((Experience(3), numbers()), (numbers(), numbers().to_record())):
        with refused(BAD_REQUEST, "resend"):
            check_transition(before, end, "resend")


# --- wall -----------------------------------------------------------------------------


@confusion("wall-across-processes")
@pytest.mark.parametrize("cause", NOT_RESUME)
def test_time_is_compared_only_inside_one_process(cause):
    for wall in (Mark("clock-b", 6000), Mark("clock-a", 4999)):
        with refused(CLOCK_MISMATCH, cause, "wall"):
            check_transition(numbers(), after(cause, wall=wall), cause)


@confusion("wall-across-processes")
def test_a_resume_in_the_same_process_is_refused():
    for ns in (4999, 5000, 6000):
        with refused(CLOCK_MISMATCH, "resume", "wall"):
            check_transition(numbers(), after("resume", wall=Mark("clock-a", ns)), "resume")


# 실제 단조 시계가 낼 수 없는 크기의 합성 경계값. 차를 ms의 실수로 바꿀 수 없다.
HUGE = 10**400


def accepted(before, end, cause):
    """맞는 전이. 계약 밖의 예외도 여기서 단언의 실패가 된다."""
    try:
        check_transition(before, end, cause)
    except Exception as error:
        raise AssertionError(f"{cause} was refused by {type(error).__name__}") from error


@confusion("wall-across-processes")
@pytest.mark.parametrize("cause", NOT_RESUME)
def test_the_size_of_the_wait_is_not_a_rule(cause):
    accepted(numbers(wall=Mark("c", 0)), after(cause, wall=Mark("c", HUGE)), cause)
    with refused(CLOCK_MISMATCH, cause, "wall"):
        check_transition(numbers(wall=Mark("c", HUGE)), after(cause, wall=Mark("c", 0)), cause)
    with refused(CLOCK_MISMATCH, cause, "wall"):
        check_transition(numbers(wall=Mark("c", 0)), after(cause, wall=Mark("d", HUGE)), cause)


@confusion("wall-across-processes")
def test_a_resume_from_a_huge_value_starts_low():
    before = numbers(wall=Mark("c", HUGE))
    accepted(before, after("resume", wall=Mark("d", 0)), "resume")
    with refused(CLOCK_MISMATCH, "resume", "wall"):
        check_transition(before, after("resume", wall=Mark("c", 0)), "resume")


def test_the_same_instant_passes_and_a_resume_may_start_lower():
    for cause in NOT_RESUME:
        check_transition(numbers(), after(cause, wall=Mark("clock-a", 5000)), cause)
    for ns in (0, 5000, 9000):
        check_transition(numbers(), after("resume", wall=Mark("clock-b", ns)), "resume")


# --- 기록 -----------------------------------------------------------------------------


def record():
    return {
        "experience": 3,
        "token": {"sequence_id": "s1", "index": 40},
        "recursion": 0,
        "optimizer": 12,
        "sleep": 1,
        "wall": {"clock_id": "clock-a", "monotonic_ns": 5000},
    }


def test_a_record_goes_out_and_comes_back():
    now = numbers(recursion=0)
    assert now.to_record() == record()
    assert Clocks.from_record(record()) == now


@pytest.mark.parametrize("inner", [None, "token", "wall"])
def test_a_record_has_exactly_its_keys(inner):
    whole = record()
    for key in whole[inner] if inner else whole:
        broken = record()
        del (broken[inner] if inner else broken)[key]
        with refused(BAD_REQUEST, key):
            Clocks.from_record(broken)
    broken = record()
    (broken[inner] if inner else broken)["level"] = 1
    with refused(BAD_REQUEST, "level"):
        Clocks.from_record(broken)


@pytest.mark.parametrize(
    "path",
    [
        ("experience",), ("token", "index"), ("recursion",), ("optimizer",), ("sleep",),
        ("wall", "monotonic_ns"),
    ],
)  # fmt: skip
def test_a_number_in_a_record_is_a_non_negative_int(path):
    for value in (1.0, True, -1, "1", None):
        broken = record()
        place = broken
        for key in path[:-1]:
            place = place[key]
        place[path[-1]] = value
        with refused(BAD_REQUEST, path[0]):
            Clocks.from_record(broken)


def test_other_bad_records():
    for changes in (
        {"token": 40},
        {"token": {"sequence_id": "", "index": 40}},
        {"token": {"sequence_id": 1, "index": 40}},
        {"wall": 5000},
        {"wall": {"clock_id": "", "monotonic_ns": 5000}},
        {"wall": {"clock_id": 1, "monotonic_ns": 5000}},
    ):
        with refused(BAD_REQUEST):
            Clocks.from_record({**record(), **changes})
    for value in (None, [], "clocks"):
        with refused(BAD_REQUEST):
            Clocks.from_record(value)


# --- 표시와 import -----------------------------------------------------------------------


def test_the_confusion_mark_returns_the_same_function():
    def test():
        pass

    assert confusion("a")(confusion("b")(test)) is test
    assert test.confusions == ("a", "b")
    for name in ("", " ", None):
        with pytest.raises(ValueError):
            confusion(name)


def test_importing_the_contracts_does_not_load_torch():
    program = (
        "import sys, fcl.model.contracts.clocks, fcl.model.contracts.placement; "
        "print(int('torch' in sys.modules))"
    )
    done = subprocess.run(
        [sys.executable, "-c", program],
        cwd=Path(__file__).resolve().parents[3],
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout.strip() == "0"

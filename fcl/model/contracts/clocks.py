"""모델의 시계 여섯과 원인마다의 전이 검사(docs/07-state-and-storage.md 1절).

- 경험(`Experience`): 받은 서로 다른 관측 root의 수.
- token(`TokenPosition`): 한 sequence에서 읽은 token 수. 장부의 token 합은 비용이고 위치가 아니다.
- recursion(`RecursionIndex`): 같은 입력에 대한 내부 계산의 깊이. 0에서 시작한다
  (docs/16-ideal-blueprint.md 5절 FL-3의 ①). core를 적용한 횟수로 적는 r은 이 index + 1이다.
- optimizer(`OptimizerStep`): 실제로 한 update의 수. forward 수가 아니다.
- sleep(`SleepIndex`): 끝난 Sleep의 횟수. 장부의 구간 이름 "sleep"과 다르다.
- wall: 시험대의 단조 시계의 점(`fcl.contracts.clock.Mark`). 새 타입을 만들지 않는다.

이 계약이 정한 것(문서에 없던 것):

- 원인 여덟(`CAUSES`)과 원인마다 움직이는 시계의 표.
- 한 전이의 원인은 하나다. 반복 안에서 fast update가 일어나면 loop와 update의 두 전이로 적고,
  Sleep 안의 replay와 update는 저마다 적은 뒤 끝에 sleep을 한 번 적는다.
- token 위치에 sequence id를 함께 적는다. 요청 도중 갱신한 뒤 최초 입력을 다시 읽는 것은 새
  sequence id로 시작한다. 검사는 직전의 원인을 모르므로 이것을 강제하지 못한다.
- optimizer 시계 하나로 모든 update(조각 쓰기와 Sleep 안의 것)를 센다. 종류는 장부가 나눈다.
- sleep 시계는 그 state의 계보에서 끝난 Sleep을 센다. 복사한 state에서 돈 Sleep은 원본의 시계를
  올리지 않는다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from fcl.contracts.canon import check_record, closed_object, compile_schema, pattern
from fcl.contracts.clock import Mark, elapsed_ms
from fcl.contracts.errors import CLOCK_MISMATCH, ContractError, FormatError
from fcl.contracts.vocab import ITEM_ID_PATTERN

# --- 값의 타입 -----------------------------------------------------------------------


def _check_count(field: str, value: Any) -> None:
    if type(value) is not int or value < 0:
        raise FormatError(f"{field} is not an int of 0 or more")


@dataclass(frozen=True)
class Experience:
    """받은 서로 다른 관측 root의 수."""

    count: int

    def __post_init__(self) -> None:
        _check_count("Experience.count", self.count)


@dataclass(frozen=True)
class TokenPosition:
    """`sequence_id`인 sequence에서 읽은 token 수."""

    sequence_id: str
    index: int

    def __post_init__(self) -> None:
        if not isinstance(self.sequence_id, str) or not re.fullmatch(
            ITEM_ID_PATTERN, self.sequence_id
        ):
            raise FormatError("TokenPosition.sequence_id is not an id")
        _check_count("TokenPosition.index", self.index)


@dataclass(frozen=True)
class RecursionIndex:
    """같은 입력에 대한 내부 계산의 깊이. 첫 계산이 0이다."""

    index: int

    def __post_init__(self) -> None:
        _check_count("RecursionIndex.index", self.index)


@dataclass(frozen=True)
class OptimizerStep:
    """실제로 한 update의 수."""

    count: int

    def __post_init__(self) -> None:
        _check_count("OptimizerStep.count", self.count)


@dataclass(frozen=True)
class SleepIndex:
    """이 state의 계보에서 끝난 Sleep의 횟수."""

    count: int

    def __post_init__(self) -> None:
        _check_count("SleepIndex.count", self.count)


# 수를 세는 시계와 그 수가 든 필드. wall은 수가 아니다.
_NUMBER_FIELD = {
    Experience: "count",
    TokenPosition: "index",
    RecursionIndex: "index",
    OptimizerStep: "count",
    SleepIndex: "count",
}


def _number(value: Any) -> int:
    return getattr(value, _NUMBER_FIELD[type(value)])


def ticks(start: Any, end: Any) -> int:
    """같은 시계의 두 값의 차. 다른 시계, 다른 sequence, 거꾸로 간 값은 CLOCK_MISMATCH.

    시간의 차는 여기서 받지 않는다. 시험대의 `fcl.contracts.clock.elapsed_ms`를 쓴다.
    """
    kind = type(start)
    if kind not in _NUMBER_FIELD or type(end) is not kind:
        raise ContractError(
            CLOCK_MISMATCH, f"no ticks between {kind.__name__} and {type(end).__name__}"
        )
    if kind is TokenPosition and start.sequence_id != end.sequence_id:
        raise ContractError(CLOCK_MISMATCH, "TokenPosition values of two different sequences")
    if _number(end) < _number(start):
        raise ContractError(CLOCK_MISMATCH, f"{kind.__name__} went backwards")
    return _number(end) - _number(start)


# --- 여섯을 묶은 것 --------------------------------------------------------------------

_PLACES = {
    "experience": Experience,
    "token": TokenPosition,
    "recursion": RecursionIndex,
    "optimizer": OptimizerStep,
    "sleep": SleepIndex,
    "wall": Mark,
}
_COUNT = {"type": "integer", "minimum": 0}
_RECORD = compile_schema(
    closed_object(
        {
            "experience": _COUNT,
            "token": closed_object({"sequence_id": pattern(ITEM_ID_PATTERN), "index": _COUNT}),
            "recursion": _COUNT,
            "optimizer": _COUNT,
            "sleep": _COUNT,
            "wall": closed_object(
                {"clock_id": {"type": "string", "minLength": 1}, "monotonic_ns": _COUNT}
            ),
        }
    )
)


@dataclass(frozen=True)
class Clocks:
    """한 시점의 시계 여섯. 자리마다 정확히 그 타입만 받는다."""

    experience: Experience
    token: TokenPosition
    recursion: RecursionIndex
    optimizer: OptimizerStep
    sleep: SleepIndex
    wall: Mark

    def __post_init__(self) -> None:
        for place, kind in _PLACES.items():
            found = type(getattr(self, place))
            if found is not kind:
                raise ContractError(
                    CLOCK_MISMATCH, f"{place} takes {kind.__name__}, not {found.__name__}"
                )
        # `Mark`는 자기 값을 검사하지 않는다.
        if not isinstance(self.wall.clock_id, str) or not self.wall.clock_id:
            raise FormatError("wall: clock_id is not a non-empty string")
        _check_count("wall: monotonic_ns", self.wall.monotonic_ns)

    def to_record(self) -> dict:
        """JSON으로 쓸 수 있는 dict. 파일에 쓰는 일은 하지 않는다."""
        return {
            "experience": self.experience.count,
            "token": {"sequence_id": self.token.sequence_id, "index": self.token.index},
            "recursion": self.recursion.index,
            "optimizer": self.optimizer.count,
            "sleep": self.sleep.count,
            "wall": {"clock_id": self.wall.clock_id, "monotonic_ns": self.wall.monotonic_ns},
        }

    @classmethod
    def from_record(cls, record: Any) -> Clocks:
        """`to_record`의 dict를 되돌린다. key나 값의 꼴이 다르면 BAD_REQUEST."""
        check_record(record, _RECORD, "clocks")
        return cls(
            experience=Experience(record["experience"]),
            token=TokenPosition(**record["token"]),
            recursion=RecursionIndex(record["recursion"]),
            optimizer=OptimizerStep(record["optimizer"]),
            sleep=SleepIndex(record["sleep"]),
            wall=Mark(**record["wall"]),
        )


# --- 원인마다의 전이 --------------------------------------------------------------------
#
# 움직임 하나는 (앞의 값, 뒤의 값)을 받아 맞으면 None, 아니면 까닭을 돌려준다.


def _same(before: Any, after: Any) -> str | None:
    return None if after == before else "must stay the same"


def _plus_one(before: Any, after: Any) -> str | None:
    return None if _number(after) == _number(before) + 1 else "must go up by exactly 1"


def _reads(before: TokenPosition, after: TokenPosition) -> str | None:
    """같은 sequence면 1 이상 늘고, 다른 sequence면 1 이상이다."""
    read_before = before.index if after.sequence_id == before.sequence_id else 0
    return None if after.index > read_before else "must read at least one more token"


def _to_zero(before: RecursionIndex, after: RecursionIndex) -> str | None:
    return None if after.index == 0 else "must be 0"


def _same_process(before: Mark, after: Mark) -> str | None:
    try:
        elapsed_ms(before, after)
    except ContractError as error:
        return error.message
    except OverflowError:
        # `elapsed_ms`는 clock_id와 순서를 견준 뒤에 나눈다. 차가 실수보다 클 뿐 두 규칙에는 맞다.
        return None
    return None


def _new_process(before: Mark, after: Mark) -> str | None:
    return None if after.clock_id != before.clock_id else "must have the clock_id of a new process"


# 원인 → 자리마다의 움직임. 열의 차례는 `_PLACES`와 같다.
# experience, token, recursion, optimizer, sleep, wall
_TRANSITIONS = {
    "observe": (_plus_one, _same, _same, _same, _same, _same_process),  # 처음 보는 관측을 받음
    "resend": (_same, _same, _same, _same, _same, _same_process),  # 이미 받은 것을 다시 받음
    "read": (_same, _reads, _to_zero, _same, _same, _same_process),  # 글을 읽음
    "replay": (_same, _reads, _to_zero, _same, _same, _same_process),  # 받아 둔 조각을 다시 읽음
    "loop": (_same, _same, _plus_one, _same, _same, _same_process),  # 한 번 더 계산
    "update": (_same, _same, _same, _plus_one, _same, _same_process),  # 실제 update 한 번
    "sleep": (_same, _same, _same, _same, _plus_one, _same_process),  # Sleep 한 번이 끝남
    "resume": (_same, _same, _same, _same, _same, _new_process),  # 다른 프로세스에서 이어 감
}
CAUSES = tuple(_TRANSITIONS)


def check_cause(cause: str) -> None:
    """원인의 이름인지 본다. 아니면 BAD_REQUEST. 받은 값은 조각의 본문일 수 있어 싣지 않는다."""
    if not isinstance(cause, str):
        raise FormatError(f"cause takes str, not {type(cause).__name__}")
    if cause not in CAUSES:
        raise FormatError(f"unknown cause: not one of {', '.join(CAUSES)}")


def check_transition(before: Clocks, after: Clocks, cause: str) -> None:
    """`cause` 하나로 `before`에서 `after`가 될 수 있는지 본다. 아니면 CLOCK_MISMATCH."""
    check_cause(cause)
    if type(before) is not Clocks or type(after) is not Clocks:
        raise FormatError(f"cause {cause}: a transition is between two Clocks")
    for place, move in zip(_PLACES, _TRANSITIONS[cause], strict=True):
        problem = move(getattr(before, place), getattr(after, place))
        if problem is not None:
            raise ContractError(CLOCK_MISMATCH, f"cause {cause}: {place}: {problem}")

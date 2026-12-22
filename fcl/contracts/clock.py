"""구간의 시계(docs/18 §5.6, §10.1, V0-20).

구간 하나는 한 프로세스 안에서 열고 닫는다. 시간은 단조 시계로만 잰다. 단조 값은
`clock_id`가 같은 것끼리만 뺀다. `clock_id`는 프로세스가 시작할 때마다 새로 만든다
(host의 부팅 식별자가 아니다). 벽시계 시각은 segment 행에 기록만 한다.

구간은 겹치지 않고 `prep` → `feed`·`sleep` → `task`의 차례를 거스르지 않는다. 철회·교체
뒤에 다시 투입하려면 `reopen_feed()`로 밝힌다. 재시작한 프로세스는 새 시계이므로 투입
없이 과제 구간부터 열 수 있다.
"""

from __future__ import annotations

import os
import re
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from fcl.contracts import vocab
from fcl.contracts.errors import (
    BAD_REQUEST,
    CLOCK_MISMATCH,
    FEED_CLOSED,
    FEED_NOT_CLOSED,
    ContractError,
    FormatError,
)
from fcl.contracts.ledger import RUN_ID_PATTERN, check_row

_RANK = {"prep": 0, "feed": 1, "sleep": 1, "task": 2}
assert set(_RANK) == set(vocab.SEGMENTS)

_process_clock: tuple[int, str] | None = None


def process_clock_id() -> str:
    """이 프로세스의 `clock_id`. fork한 자식은 새 값을 받는다."""
    global _process_clock
    if _process_clock is None or _process_clock[0] != os.getpid():
        _process_clock = (os.getpid(), secrets.token_hex(16))
    return _process_clock[1]


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@dataclass(frozen=True)
class Mark:
    """단조 시계의 한 점."""

    clock_id: str
    monotonic_ns: int


def elapsed_ms(start: Mark, end: Mark) -> float:
    """두 점 사이의 ms(µs까지). 시계가 다르거나 거꾸로면 CLOCK_MISMATCH."""
    if start.clock_id != end.clock_id:
        raise ContractError(CLOCK_MISMATCH, "monotonic values of two different clocks")
    if end.monotonic_ns < start.monotonic_ns:
        raise ContractError(CLOCK_MISMATCH, "the monotonic clock went backwards")
    return (end.monotonic_ns - start.monotonic_ns + 500) // 1000 / 1000


class Segment:
    """열린 구간 하나. `SegmentClock.open`이 만든다."""

    def __init__(self, name: str, seq: int, start: Mark, opened_at: str):
        self.name = name
        self.seq = seq
        self.start = start
        self.opened_at = opened_at
        self.n_inputs = 0
        self.closed = False

    def _check_open(self) -> None:
        if self.closed:
            raise ContractError(BAD_REQUEST, f"segment {self.seq} ({self.name}) is closed")

    def stamp(self) -> dict:
        """이 구간에서 잰 call·state 행에 붙일 값."""
        self._check_open()
        return {"segment": self.name, "segment_seq": self.seq, "clock_id": self.start.clock_id}

    def add_inputs(self, count: int = 1) -> None:
        """넣은 조각 수나 물은 문항 수를 더한다."""
        self._check_open()
        if type(count) is not int or count < 0:
            raise ContractError(BAD_REQUEST, "n_inputs grows by a non-negative integer")
        self.n_inputs += count


class SegmentClock:
    """run 하나의 구간 시계. 단조 시계, `clock_id`, 벽시계는 주입할 수 있다."""

    def __init__(
        self,
        run_id: str,
        *,
        monotonic_ns: Callable[[], int] = time.monotonic_ns,
        clock_id: str | None = None,
        utc_now: Callable[[], str] = _utc_now,
    ):
        if not re.fullmatch(RUN_ID_PATTERN, run_id):
            raise FormatError("segment clock: not a run id")
        self.run_id = run_id
        self.clock_id = process_clock_id() if clock_id is None else clock_id
        self._monotonic_ns = monotonic_ns
        self._utc_now = utc_now
        self._current: Segment | None = None
        self._last_seq = 0
        self._rank = 0

    def mark(self) -> Mark:
        return Mark(self.clock_id, self._monotonic_ns())

    def elapsed_ms(self, start: Mark) -> float:
        """`start`부터 지금까지. 다른 시계의 점이면 CLOCK_MISMATCH."""
        return elapsed_ms(start, self.mark())

    @property
    def current(self) -> Segment:
        if self._current is None:
            raise ContractError(BAD_REQUEST, "no segment is open")
        return self._current

    def stamp(self) -> dict:
        return self.current.stamp()

    def open(self, name: str) -> Segment:
        if name not in vocab.SEGMENTS:
            raise ContractError(BAD_REQUEST, f"unknown segment {name!r}")
        if self._current is not None:
            code = BAD_REQUEST
            if name == "task" and self._current.name == "feed":
                code = FEED_NOT_CLOSED
            raise ContractError(code, f"the {self._current.name} segment is still open")
        if _RANK[name] < self._rank:
            code = FEED_CLOSED if _RANK[name] == _RANK["feed"] else BAD_REQUEST
            raise ContractError(code, f"a {name} segment cannot follow a later one")
        start = self.mark()
        self._last_seq += 1
        self._rank = _RANK[name]
        self._current = Segment(name, self._last_seq, start, self._utc_now())
        return self._current

    def reopen_feed(self) -> None:
        """과제 뒤에 다시 투입한다(source 철회·교체). 열린 구간이 있으면 안 된다."""
        if self._current is not None:
            raise ContractError(BAD_REQUEST, f"the {self._current.name} segment is still open")
        self._rank = min(self._rank, _RANK["feed"])

    def close(self, segment: Segment | None = None) -> dict:
        """열린 구간을 닫고 `metrics.jsonl`의 segment 행을 돌려준다."""
        if segment is not None:
            segment._check_open()
            if segment is not self._current:
                raise ContractError(BAD_REQUEST, "that segment belongs to another clock")
        segment = self.current
        row = {
            "row_type": "segment",
            "run_id": self.run_id,
            **segment.stamp(),
            "wall_ms": self.elapsed_ms(segment.start),
            "n_inputs": segment.n_inputs,
            "opened_at": segment.opened_at,
            "closed_at": self._utc_now(),
        }
        check_row(row)
        segment.closed = True
        self._current = None
        return row

"""구간의 시계(docs/18 §5.6, §10.1, V0-20).

구간 하나는 한 프로세스 안에서 열고 닫는다. 시간은 단조 시계로만 잰다. 단조 값은
`clock_id`가 같은 것끼리만 뺀다. `clock_id`는 프로세스가 시작할 때마다 새로 만든다
(host의 부팅 식별자가 아니다). 벽시계 시각은 segment 행에 기록만 한다.

run 하나가 칸 여럿을 작은 것부터 이어 갈 수 있으므로 구간은 칸을 갖고 열린다(준비에는 칸이
없다). 구간은 겹치지 않고 칸은 작아지지 않는다. 한 칸 안에서는 `feed`·`sleep` → `task`의 차례를
거스르지 않고, 준비는 첫 칸보다 앞이다. 더 큰 칸의 투입은 앞 칸의 과제 바로 뒤에 열 수 있지만,
같은 칸에 다시 투입하려면(철회·교체) `reopen_feed()`로 밝힌다.

`segment_seq`는 시계마다 1부터 구간을 열 때마다 하나씩 는다. 그래서 run의 파일에서 `clock_id`마다
번호가 이어지지 않으면 구간이 빠진 것이다(`ledger.check_metrics`).

시계는 자기가 연 구간만 안다. 재시작한 프로세스는 새 시계이므로 투입 없이 과제 구간부터 열 수
있다(같은 run의 앞 프로세스가 넣은 투입은 앞 시계의 행에 있다). 프로세스 사이의 칸 차례와 투입이
빠졌는지는 run의 파일 전체를 보는 `ledger.check_metrics`가 본다.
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
from fcl.contracts.ledger import RUN_ID_PATTERN, check_row, check_segment_tier

_RANK = {"prep": 0, "feed": 1, "sleep": 1, "task": 2}
assert set(_RANK) == set(vocab.SEGMENTS)
_TIER_PLACE = {None: -1, **{tier: place for place, tier in enumerate(vocab.TIERS)}}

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
    """두 점 사이의 ms(ns까지). 시계가 다르거나 거꾸로면 CLOCK_MISMATCH."""
    if start.clock_id != end.clock_id:
        raise ContractError(CLOCK_MISMATCH, "monotonic values of two different clocks")
    if end.monotonic_ns < start.monotonic_ns:
        raise ContractError(CLOCK_MISMATCH, "the monotonic clock went backwards")
    return (end.monotonic_ns - start.monotonic_ns) / 1_000_000


class Segment:
    """열린 구간 하나. `SegmentClock.open`이 만든다."""

    def __init__(self, name: str, tier: str | None, seq: int, start: Mark, opened_at: str):
        self.name = name
        self.tier = tier
        self.seq = seq
        self.start = start
        self.opened_at = opened_at
        self.n_inputs = 0
        self.closed = False

    def _check_open(self) -> None:
        if self.closed:
            raise ContractError(BAD_REQUEST, f"segment {self.seq} ({self.name}) is closed")

    def stamp(self) -> dict:
        """이 구간에서 잰 행에 붙일 값. 칸은 segment 행에만 있다."""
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
        self._place = (-1, 0)  # 마지막에 연 구간의 (칸, 칸 안의 차례)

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

    def open(self, name: str, tier: str | None = None) -> Segment:
        """구간을 연다. `tier`는 과제면 그 칸, 투입과 Sleep이면 향하는 과제의 칸, 준비면 None."""
        if name not in vocab.SEGMENTS:
            raise ContractError(BAD_REQUEST, f"unknown segment {name!r}")
        check_segment_tier(name, tier)
        if self._current is not None:
            code = BAD_REQUEST
            if name == "task" and self._current.name == "feed":
                code = FEED_NOT_CLOSED
            raise ContractError(code, f"the {self._current.name} segment is still open")
        place = (_TIER_PLACE[tier], _RANK[name])
        if place < self._place:
            # 같은 칸에서 거스를 수 있는 것은 과제 뒤의 투입뿐이다.
            code = FEED_CLOSED if place[0] == self._place[0] else BAD_REQUEST
            raise ContractError(code, f"a {name} segment of {tier} cannot follow a later one")
        start = self.mark()
        self._last_seq += 1
        self._place = place
        self._current = Segment(name, tier, self._last_seq, start, self._utc_now())
        return self._current

    def reopen_feed(self) -> None:
        """과제 뒤에 같은 칸에 다시 투입한다(source 철회·교체). 열린 구간이 있으면 안 된다."""
        if self._current is not None:
            raise ContractError(BAD_REQUEST, f"the {self._current.name} segment is still open")
        self._place = min(self._place, (self._place[0], _RANK["feed"]))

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
            "tier": segment.tier,
            "wall_ms": self.elapsed_ms(segment.start),
            "n_inputs": segment.n_inputs,
            "opened_at": segment.opened_at,
            "closed_at": self._utc_now(),
        }
        check_row(row)
        segment.closed = True
        self._current = None
        return row

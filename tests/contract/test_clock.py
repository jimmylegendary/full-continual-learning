"""구간의 시계. 시계와 `clock_id`를 주입하므로 실제로 기다리지 않는다(V0-20, P0-T22)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from fcl.contracts import clock, ledger
from fcl.contracts.errors import (
    BAD_REQUEST,
    CLOCK_MISMATCH,
    FEED_CLOSED,
    FEED_NOT_CLOSED,
    ContractError,
    FormatError,
)


class Ns:
    """손으로 넘기는 단조 시계."""

    def __init__(self, start=1_000_000_000):
        self.value = start

    def __call__(self):
        return self.value

    def advance(self, ms):
        self.value += int(ms * 1_000_000)


def make(run_id="r1", clock_id="clock-a", ns=None):
    stamps = iter(f"2026-12-23T01:00:{second:02d}.000Z" for second in range(60))
    return clock.SegmentClock(
        run_id, monotonic_ns=ns or Ns(), clock_id=clock_id, utc_now=lambda: next(stamps)
    )


def raises_code(code):
    return pytest.raises(ContractError, match=f"^{code}:")


def test_closing_gives_the_segment_row():
    ns = Ns()
    timer = make(ns=ns)
    feed = timer.open("feed")
    assert timer.stamp() == {"segment": "feed", "segment_seq": 1, "clock_id": "clock-a"}
    ns.advance(1200.5)
    feed.add_inputs()
    feed.add_inputs(2)
    assert timer.elapsed_ms(feed.start) == 1200.5
    row = timer.close(feed)
    assert row == {
        "row_type": "segment",
        "run_id": "r1",
        "segment": "feed",
        "segment_seq": 1,
        "clock_id": "clock-a",
        "wall_ms": 1200.5,
        "n_inputs": 3,
        "opened_at": "2026-12-23T01:00:00.000Z",
        "closed_at": "2026-12-23T01:00:01.000Z",
    }
    ledger.check_row(row)


def test_wall_ms_comes_from_the_monotonic_clock_not_the_wall_clock():
    ns = Ns()
    times = iter(["2026-12-23T23:00:00Z", "2026-12-23T01:00:00Z"])  # 벽시계는 거꾸로 갔다
    timer = clock.SegmentClock("r1", monotonic_ns=ns, utc_now=lambda: next(times))
    timer.open("task")
    ns.advance(7)
    assert timer.close()["wall_ms"] == 7


def test_segment_numbers_count_up_and_segments_do_not_overlap():
    ns = Ns()
    timer = make(ns=ns)
    rows = []
    for name in ("prep", "feed", "sleep", "feed", "task", "task"):
        timer.open(name)
        ns.advance(10)
        rows.append(timer.close())
    assert [row["segment_seq"] for row in rows] == [1, 2, 3, 4, 5, 6]
    assert [row["wall_ms"] for row in rows] == [10] * 6


@pytest.mark.parametrize(
    "first, second, code",
    [
        ("feed", "task", FEED_NOT_CLOSED),
        ("feed", "feed", BAD_REQUEST),
        ("task", "feed", BAD_REQUEST),
        ("feed", "sleep", BAD_REQUEST),
    ],
)
def test_opening_without_closing_is_an_error(first, second, code):
    timer = make()
    timer.open(first)
    with raises_code(code):
        timer.open(second)
    assert timer.current.name == first


def test_writing_into_a_closed_segment_is_an_error():
    timer = make()
    feed = timer.open("feed")
    timer.close()
    for attempt in (feed.stamp, feed.add_inputs, timer.stamp, timer.close, lambda: timer.current):
        with raises_code(BAD_REQUEST):
            attempt()
    timer.open("task")
    with raises_code(BAD_REQUEST):
        timer.close(feed)  # 닫힌 구간을 다시 닫아 뒤 구간이 닫히면 안 된다
    assert timer.current.name == "task"


@pytest.mark.parametrize(
    "first, second, code",
    [
        ("task", "feed", FEED_CLOSED),
        ("task", "sleep", FEED_CLOSED),
        ("task", "prep", BAD_REQUEST),
        ("feed", "prep", BAD_REQUEST),
    ],
)
def test_reversing_the_order_is_an_error(first, second, code):
    timer = make()
    timer.open(first)
    timer.close()
    with raises_code(code):
        timer.open(second)


def test_feeding_again_has_to_be_said_out_loud():
    timer = make()
    timer.open("task")
    with raises_code(BAD_REQUEST):
        timer.reopen_feed()
    timer.close()
    timer.reopen_feed()
    timer.open("feed")
    timer.close()
    timer.open("task")


def test_a_restarted_process_starts_with_the_task_segment():
    timer = make(clock_id="clock-b")
    timer.open("task")
    assert timer.close()["segment_seq"] == 1


def test_bad_names_counts_and_foreign_segments():
    timer = make()
    with raises_code(BAD_REQUEST):
        timer.open("warmup")
    segment = timer.open("feed")
    for count in (-1, 1.5, True):
        with raises_code(BAD_REQUEST):
            segment.add_inputs(count)
    other = make(clock_id="clock-b")
    other.open("feed")
    with raises_code(BAD_REQUEST):
        other.close(segment)
    with pytest.raises(FormatError):
        make(run_id="run.1")


def test_values_of_two_clocks_cannot_be_subtracted():
    ns = Ns()  # 같은 단조 시계라도 프로세스가 다르면 뺄 수 없다
    before, after = make(clock_id="clock-a", ns=ns), make(clock_id="clock-b", ns=ns)
    start = before.mark()
    ns.advance(5)
    assert before.elapsed_ms(start) == 5
    with raises_code(CLOCK_MISMATCH):
        after.elapsed_ms(start)
    with raises_code(CLOCK_MISMATCH):
        clock.elapsed_ms(start, after.mark())


def test_a_clock_that_goes_backwards_is_an_error():
    with raises_code(CLOCK_MISMATCH):
        clock.elapsed_ms(clock.Mark("a", 10), clock.Mark("a", 9))


def test_each_process_has_its_own_clock_id():
    root = Path(__file__).resolve().parents[2]
    code = "from fcl.contracts.clock import SegmentClock; print(SegmentClock('r1').clock_id)"

    def child():
        done = subprocess.run(
            [sys.executable, "-c", code],
            cwd=root,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            capture_output=True,
            text=True,
            check=True,
        )
        return done.stdout.strip()

    here = clock.SegmentClock("r1").clock_id
    assert clock.SegmentClock("r2").clock_id == here
    assert len({here, child(), child()}) == 3  # 같은 부팅 안에서 다시 시작해도 다르다


def test_a_forked_child_gets_a_new_clock_id(monkeypatch):
    here = clock.process_clock_id()
    pid = os.getpid()
    monkeypatch.setattr(clock.os, "getpid", lambda: pid + 1)
    assert clock.process_clock_id() != here


def test_clock_rows_and_stamps_make_a_ledger_with_a_quiet_feed():
    """`base`처럼 투입 때 모델 호출이 없어도 투입 구간의 wall이 장부에 있다."""
    ns = Ns()
    timer = make(ns=ns)
    feed = timer.open("feed")
    ns.advance(3)
    feed.add_inputs(2)
    rows = [timer.close()]
    timer.open("task")
    ns.advance(8)
    rows.append(timer.close())
    values = ledger.five_values(rows)
    assert (values["feed"]["wall_ms"], values["task"]["wall_ms"]) == (3, 8)
    assert values["feed"]["n_inputs"] == 2

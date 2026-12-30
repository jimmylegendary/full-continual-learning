"""세션 병렬의 동등성(docs/22 C2): 같은 일을 하는 세션 둘을 동시에 돌아도 차례로 돈 것과 같다.

세션마다 runtime 프로세스가 하나다. 답, state digest, 장부의 행을 견준다. 문항 배치의 동등성은 여기서 보지
않는다: P0는 문항을 하나씩 묻는다.

모델은 **무작위 초기화 소형 모델**이고 세계는 손으로 만든 ex-f1이다. 보이는 것은 프로세스가 서로의 결과를 바꾸지
않는다는 것뿐이고, 답의 품질과 phase 종료의 근거가 아니다.
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from fcl.cli import commands, parser, transport
from fcl.contracts import ledger
from fcl.contracts.canon import json_bytes
from fcl.runtime import manifest as records
from tests.contract import mini_worlds
from tests.p0 import clean_tree
from tests.p0.test_cli_journey import PLACE, TINY, marked, questions, stream, with_mark

TIME_COLUMNS = ("wall_ms", "opened_at", "closed_at")
NAMES = ("run_id", "clock_id")  # 세션마다 다른 이름
WAIT = 300  # 초. 한쪽이 실패하면 다른 쪽이 여기서 깨어난다


class Session:
    """실제 runtime 프로세스 하나와 그 세션의 명령. runtime은 코드가 깨끗한 사본의 것이다."""

    def __init__(self, place: Path, name: str, world: Path, model: Path, environ: dict):
        self.state, self.run = place / "state" / name, place / "runs" / name
        self.environ, self.link = environ, transport.PipeLink()
        self.busy: tuple[float, float] = (0, 0)  # 과제를 하던 동안
        opening = ("session", "start", "--group", "transformer", "--base", TINY, "--model-dir", model,
                   *PLACE, "--arm", "ctx-full", "--world-dir", world, "--rendering", "doc", "--volume",
                   "in,near", "--runs-dir", self.run.parent, "--run-id", name, "--on-stop", "close")  # fmt: skip
        add = ("experience", "add", "--session-file", stream(world))
        cell = (add, ("experience", "close"), ("task", "--set", questions(world)))
        self.steps = (opening, *cell, *cell, ("session", "stop"))

    def step(self, argv) -> dict:
        given = [*map(str, argv), "--state", str(self.state)]
        options = parser.build({}).parse_args(given)
        started = time.monotonic()
        found = parser.ENTRIES[options.name].run(
            options, commands.Context(self.link, self.environ, given)
        )
        if options.name == "task":
            assert found["answers"]
            self.busy = (started, time.monotonic())
        return found

    def work(self, barrier: threading.Barrier | None = None) -> None:
        """명령을 차례로 돈다. `barrier`를 주면 명령마다 다른 세션과 함께 시작한다."""
        try:
            for argv in self.steps:
                if barrier is not None:
                    barrier.wait(WAIT)
                self.step(argv)
        except BaseException:
            if barrier is not None:
                barrier.abort()
            raise

    def rows(self) -> list[dict]:
        """장부의 행. 세션마다의 이름은 처음 나온 차례의 번호로 바꾸고 시간의 열을 뺀다."""
        rows = ledger.parse_metrics((self.run / "metrics.jsonl").read_bytes())
        ledger.check_metrics(rows, complete=True)
        seen: dict = {name: {} for name in NAMES}
        return [
            {
                name: seen[name].setdefault(value, len(seen[name])) if name in NAMES else value
                for name, value in row.items()
                if name not in TIME_COLUMNS
            }
            for row in rows
        ]

    def outcome(self) -> dict:
        events = [json.loads(line) for line in (self.run / "events.jsonl").read_text().splitlines()]
        return {
            "answers": (self.run / "outputs/predictions.jsonl").read_bytes(),
            "calls": (self.run / "outputs/calls.jsonl").read_bytes(),
            "digests": [(e["event"], e.get("tier"), e["state_digest"]) for e in events
                        if "state_digest" in e],
            "rows": [json_bytes(row) for row in self.rows()],
        }  # fmt: skip


@pytest.fixture(scope="module")
def finished(tmp_path_factory):
    """차례로 돈 세션 둘과 동시에 돈 세션 둘."""
    folder = tmp_path_factory.mktemp("parallel")
    code, model, world = clean_tree.make(folder / "code"), folder / "model", folder / "f1"
    mini_worlds.write_ex_f1(world)
    made = clean_tree.run(code, "python", "-m", "tests.p0.tiny_model", "--out", model, "--seed", 0)
    assert made.returncode == 0, made.stderr
    mark = f"fcl-test-{uuid.uuid4().hex}"
    environ = with_mark(clean_tree.environ(code), mark)
    one, two, left, right = (
        Session(folder, name, world, model, environ) for name in ("one", "two", "left", "right")
    )
    try:
        one.work()
        two.work()
        barrier = threading.Barrier(2)
        with ThreadPoolExecutor(2) as pool:
            for ended in [pool.submit(session.work, barrier) for session in (left, right)]:
                ended.result()
        assert marked(mark) == []
        yield {"in turn": (one, two), "at once": (left, right)}
    finally:
        for pid in marked(mark):
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)


def test_two_sessions_at_once_give_what_they_give_in_turn_with_a_random_init_model(finished):
    """무작위 초기화 소형 모델: 답, 원시 출력, state digest, 장부의 행이 모두 같다."""
    one, two = finished["in turn"]
    left, right = finished["at once"]
    assert left.busy[0] < right.busy[1] and right.busy[0] < left.busy[1]  # 과제가 겹쳤다
    assert not (one.busy[0] < two.busy[1] and two.busy[0] < one.busy[1])
    assert {records.read_done(s.run)["status"] for s in (one, two, left, right)} == {"OK"}

    expected = one.outcome()
    assert expected["answers"].count(b"\n") == 1 + 4  # 문서 렌더링의 in과 near
    for session in (two, left, right):
        found = session.outcome()
        for name, value in expected.items():
            assert found[name] == value, (session.run.name, name)


def test_the_comparison_sees_a_difference_with_a_random_init_model(finished):
    """이름과 시간만 뺀다: 다른 칸의 값이 하나라도 다르면 같은 행이 아니다."""
    session = finished["in turn"][0]
    raw = ledger.parse_metrics((session.run / "metrics.jsonl").read_bytes())
    kept = [set(row) for row in session.rows()]
    assert [set(row) - names for row, names in zip(raw, kept, strict=True)] == [
        set(row) & set(TIME_COLUMNS) for row in raw
    ]
    assert {name for names in kept for name in names} >= {"tokens_out", "state_bytes", "n_inputs"}
    assert {json_bytes(row) for row in session.rows()} != {json_bytes(row) for row in raw}

"""복사본에 묻기(fork_probe)의 시험: 답과 장부, 들어가는 구간, 실패, 이벤트와 보고서, 자기 점검.

군과 backend는 시험의 대역이다(`ProbeAdapterDouble`, `Probing`). 통과는 요청과 기록의 동작만 보이고
어떤 군이 학습 도중에 무엇을 배웠다는 것은 보이지 않는다. 시각은 시계 대역이 정한 값이다.
"""

from __future__ import annotations

import copy
import json
from dataclasses import replace

import pytest

from fcl.bench.arms.adapter import TransformerAdapter
from fcl.bench.eval import main
from fcl.contracts import ledger
from fcl.contracts.adapter import Answer, Capabilities
from fcl.contracts.budget import budget_values
from fcl.contracts.canon import root_id
from fcl.contracts.errors import (
    BAD_REQUEST,
    BUDGET_EXCEEDED,
    GROUP_NOT_AVAILABLE,
    INTERNAL,
    STATE_MUTATED,
    UNSUPPORTED_OP,
    ContractError,
)
from tests.p0 import runtime_doubles as doubles
from tests.p0.runtime_doubles import (
    ClockDouble,
    calls,
    done,
    ended_ok,
    events,
    lines,
    metrics,
    question,
    running,
    start_payload,
    world_config,
)
from tests.p0.test_eval_score import Harness, f1, scored, worlds
from tests.p0.test_runtime_session import segments

__all__ = ["f1", "worlds"]  # 함께 쓰는 fixture

PROBE_MS = 40  # `Probing`이 복사본에 묻는 문항 하나에 쓰는 시간


@pytest.fixture
def group(monkeypatch):
    """복사본에 묻는 대역 군. `called`는 이 시험만의 것이다."""
    doubles.drifting(monkeypatch)
    return doubles.ProbeAdapterDouble


@pytest.fixture
def reach(monkeypatch, group):
    """그 군이 fork_probe에 들어가자마자 할 일을 정한다."""

    def set_to(act):
        monkeypatch.setattr(doubles.ReachingAdapterDouble, "where", act and "fork_probe")
        monkeypatch.setattr(doubles.ReachingAdapterDouble, "reach", act)

    return set_to


def probe(*item_ids, mode="gen", **extra) -> dict:
    return {"questions": [{**question(item), **extra} for item in item_ids], "mode": mode}


def test_a_probe_answers_from_a_copy(tmp_path, group):
    with running(config=world_config(1), adapter=group) as client:
        started = client.ok("session_start", start_payload(tmp_path))
        assert "fork_probe" in started["capabilities"]
        client.feed(1)
        client.ok("end_feed")
        client.ask("q1")
        before = client.digest()
        answers = client.ok("fork_probe", probe("q1", "q2"))["answers"]
        assert [answer["item_id"] for answer in answers] == ["q1", "q2"]
        assert {answer["raw_text"] for answer in answers} == {doubles.REPLY}
        assert client.digest() == before
        client.ok("shutdown")
    outputs = tmp_path / "runs/r1/outputs"
    assert [line["item_id"] for line in lines(outputs / "predictions.jsonl")] == ["q1"]
    assert lines(outputs / "reasks.jsonl") == []
    assert len(lines(outputs / "calls.jsonl")) == 3
    rows = metrics(tmp_path)
    found = calls(rows)
    assert [(r["segment"], r["probe"], r["item_or_piece_id"]) for r in found] == [
        ("task", False, "q1"), ("task", True, "q1"), ("task", True, "q2")
    ]  # fmt: skip
    assert found[0]["ask_index"] == 1
    assert all("ask_index" not in row for row in found[1:])
    assert segments(rows) == [("prep", None, 0), ("feed", "in", 1), ("task", "in", 1)]
    values = ledger.five_values(rows)
    assert (values["answer_requests"], values["model_ops"]) == (1, 3)
    assert budget_values(rows)["calls"] == 3
    assert [event["item_id"] for event in events(tmp_path, "asked")] == ["q1"]
    ended_ok(tmp_path)


def test_a_probed_item_is_asked_for_the_first_time_afterwards(tmp_path, group):
    """복사본에 물은 것은 물은 횟수에 들지 않는다: 뒤의 질문이 그 문항의 첫 답이다."""
    with running(config=world_config(1), adapter=group) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ok("fork_probe", probe("q1"))
        client.ask("q1")
        client.ok("shutdown")
    rows = metrics(tmp_path)
    assert [row.get("ask_index") for row in calls(rows)] == [None, 1]
    assert segments(rows)[-2:] == [("task", "in", 0), ("task", "in", 1)]
    assert len(lines(tmp_path / "runs/r1/outputs/predictions.jsonl")) == 1
    ended_ok(tmp_path)


# --- 들어가는 구간 --------------------------------------------------------------------------


class Probing(TransformerAdapter):
    """transformer 군에 복사본에 묻기와 아무것도 바꾸지 않는 Sleep을 더한 시험의 군."""

    clock: ClockDouble | None = None
    probe_ms = PROBE_MS

    def capabilities(self):
        return Capabilities(fork_probe=True, sleep=True, diff=True, reopen_feed=True)

    def sleep(self):
        return self._change()

    def fork_probe(self, questions, mode):
        copied = copy.copy(self)
        copied._pieces = list(self._pieces)
        answers = [copied.ask(question, mode) for question in questions]
        if self.clock is not None:
            self.clock.advance(self.probe_ms * len(questions))
        return answers


class Steps(Harness):
    """in과 near 두 칸을 걸음마다 도는 harness. 걸음의 이름이 method의 이름이다."""

    def __init__(self, root, world, clock, **changes):
        super().__init__(root, world, tiers=["in", "near"], adapter=Probing, **changes)
        self.clock = clock

    def session(self, on_shutdown):
        config = replace(self.arguments["config"], on_shutdown=on_shutdown)
        return running(**{**self.arguments, "config": config, "monotonic_ns": self.clock})

    def piece(self, client):
        """in의 조각 하나. 투입은 열린 채다."""
        piece = self.stream[0]
        record = {"kind": self.rendering, "text": piece.text, "session": piece.session,
                  "seq": piece.seq, "piece_id": piece.piece_id}  # fmt: skip
        client.ok("experience_add", {"pieces": [record]})

    def sleep(self, client):
        client.ok("sleep")

    def end(self, client):
        client.ok("end_feed")

    def probe(self, client, *items):
        asked = [self.questions[item].to_record() for item in items or self.cuts["in"]["item_ids"]]
        return client.ok("fork_probe", {"questions": asked, "mode": self.mode})

    def question(self, client):
        for item in self.asked_in("in"):
            assert self.ask(client, item).error is None

    def idle(self, client):
        self.clock.advance(100)

    def restore(self, client):
        client.ok("restore")

    def retract(self, client):
        piece = self.stream[0]
        client.ok("source_retract", {"root_id": root_id(piece.piece_id, piece.text)})

    def near(self, client):
        self.feed(client, "near")
        for item in self.asked_in("near"):
            assert self.ask(client, item).error is None

    def go(self, *sessions):
        """세션마다의 걸음들. 마지막만 닫고 앞의 것은 중단한다."""
        for number, steps in enumerate(sessions, start=1):
            with self.session("close" if number == len(sessions) else "suspend") as client:
                client.ok("session_start", self.payload)
                for name in steps:
                    getattr(self, name)(client)
                client.ok("shutdown")
        self.write_carried()
        return self.run


PREP, FED, EMPTY = ("prep", None, 0), ("feed", "in", 1), ("feed", "in", 0)
SLEPT, ASKED, NOT_ASKED = ("sleep", "in", 0), ("task", "in", 1), ("task", "in", 0)
# 때 → (세션마다의 걸음, near 앞까지의 구간, 복사본에 물은 것이 든 구간의 자리)
PLACES = {
    "1 a new session": (
        [("probe", "piece", "end", "question", "near")], [PREP, EMPTY, FED, ASKED], 1,
    ),
    "2 after a piece": (
        [("piece", "probe", "end", "question", "near")], [PREP, FED, ASKED], 1,
    ),
    "3 after a sleep": (
        [("piece", "sleep", "probe", "end", "question", "near")],
        [PREP, FED, SLEPT, EMPTY, EMPTY, ASKED], 3,
    ),
    "4 after the feed": (
        [("piece", "end", "probe", "question", "near")], [PREP, FED, NOT_ASKED, ASKED], 2,
    ),
    "5 after a question": (
        [("piece", "end", "question", "idle", "probe", "idle", "near")], [PREP, FED, ASKED], 2,
    ),
    "6 a restored open feed": (
        [("piece",), ("restore", "probe", "end", "question", "near")],
        [PREP, FED, PREP, EMPTY, EMPTY, ASKED], 3,
    ),
    "7 a restored ended feed, then the next tier": (
        [("piece", "end", "question"), ("restore", "probe", "end", "near")],
        [PREP, FED, ASKED, PREP, NOT_ASKED], 4,
    ),
    "7 a restored ended feed, then a question": (
        [("piece", "end", "question"), ("restore", "probe", "end", "question", "near")],
        [PREP, FED, ASKED, PREP, NOT_ASKED, NOT_ASKED], 4,
    ),
    "7 a restored ended feed, then a retraction": (
        [("piece", "end", "question"),
         ("restore", "probe", "retract", "end", "question", "near")],
        [PREP, FED, ASKED, PREP, NOT_ASKED, EMPTY, NOT_ASKED], 4,
    ),
}  # fmt: skip


@pytest.mark.parametrize("place", PLACES)
def test_a_probe_lands_in_the_segment_that_is_open(tmp_path, f1, monkeypatch, place):
    sessions, expected, at = PLACES[place]
    clock = ClockDouble()
    monkeypatch.setattr(Probing, "clock", clock)
    harness = Steps(tmp_path, f1, clock)
    assert (harness.cuts["in"]["pieces"], len(harness.cuts["in"]["item_ids"])) == (1, 1)
    run = harness.go(*sessions)

    rows = metrics(tmp_path)
    # near의 새 조각은 하나이고 문항은 넷이다
    assert segments(rows) == [*expected, ("feed", "near", 1), ("task", "near", 4)]
    keys = [(r["clock_id"], r["segment_seq"]) for r in rows if r["row_type"] == "segment"]
    probed = [row for row in calls(rows) if row["probe"]]
    assert [(row["clock_id"], row["segment_seq"]) for row in probed] == [keys[at]]
    assert not [row for row in calls(rows) if row["segment"] == "prep"]
    walls = [row["wall_ms"] for row in rows if row["row_type"] == "segment"]
    # 질문 뒤에 쉰 100 ms도 그 구간의 시간이고, 묻기가 끝난 뒤에 쉰 것은 아니다
    assert walls[at] == PROBE_MS + (100 if place.startswith("5") else 0)
    assert sum(walls) == walls[at]
    (event,) = events(tmp_path, "probed")
    assert (event["segment"], event["tier"], event["count"]) == (*expected[at][:2], 1)
    assert event["elapsed_ms"] == PROBE_MS

    assert (done(tmp_path)["status"], done(tmp_path)["reason"]) == ("OK", None)
    result, _ = scored(run, f1)
    assert result["invalid_reasons"] == [] and result["ledger_match"] is True


# --- 어긋난 묻기 ----------------------------------------------------------------------------


def _claim(self):
    raise ContractError(GROUP_NOT_AVAILABLE, "the group says no")


def _crash(self):
    raise RuntimeError("the adapter broke")


def second(act):
    """둘째 문항에서만, 모델을 한 번 부른 뒤에 `act`를 한다."""
    asked = []

    def step(self):
        asked.append(1)
        if len(asked) == 2:
            self.backend.generate("Look back.", max_new_tokens=4)
            act(self)

    return step


def opened(client, root, state, **changes):
    """`feed`면 조각 하나를 넣은 투입 구간이 열려 있고, `task`면 투입을 끝내 열린 구간이 없다."""
    client.ok("session_start", start_payload(root, **changes))
    client.feed(1)
    if state == "task":
        client.ok("end_feed")


def finish(client, state):
    """남은 걸음을 끝까지 간다. 세션이 살아 있어야 한다."""
    if state == "feed":
        client.ok("end_feed")
    client.ask("q1")
    client.ok("shutdown")


def told(root):
    """`probed` 이벤트의 (구간, 칸, 답한 수, digest가 있는가)."""
    return [(e["segment"], e["tier"], e["count"], "state_digest" in e)
            for e in events(root, "probed")]  # fmt: skip


IN_BOTH = pytest.mark.parametrize("state", ["feed", "task"])


# 아래의 시험들은 이름이 `test_a_probe_that_goes_wrong`으로 시작한다. 실패의 갈래마다 하나다


@IN_BOTH
def test_a_probe_that_goes_wrong_by_changing_the_state(tmp_path, group, reach, state):
    reach(doubles.note)
    with running(config=world_config(1), adapter=group) as client:
        opened(client, tmp_path, state)
        before = client.digest()
        assert client.refused("fork_probe", probe("q1")) == STATE_MUTATED
        reach(None)
        after = client.digest()
        assert after != before
        for op in ("save", "end_feed"):
            assert client.refused(op) == STATE_MUTATED
        client.ok("shutdown")
    assert told(tmp_path) == [(state, "in", 1, True)]
    assert events(tmp_path, "probed")[0]["state_digest"] == after
    assert [e["state_digest"] for e in events(tmp_path, "state-mutated")] == [after]
    assert "failed with STATE_MUTATED" in doubles.invalid(tmp_path)[0]


@IN_BOTH
@pytest.mark.parametrize("act, code", [(_claim, GROUP_NOT_AVAILABLE), (_crash, INTERNAL)])
def test_a_probe_that_goes_wrong_in_the_group(tmp_path, group, reach, state, act, code):
    reach(second(act))
    with running(config=world_config(1), adapter=group) as client:
        opened(client, tmp_path, state)
        assert client.refused("fork_probe", probe("q1", "q2", "q3")) == code
        reach(None)
        assert client.ok("status")["state"] == ("feed_open" if state == "feed" else "feed_closed")
        finish(client, state)
    assert group.called.count("fork_probe") == 2
    rows = metrics(tmp_path)
    assert [r["item_or_piece_id"] for r in calls(rows) if r["probe"]] == ["q1", "q2"]
    own = [("task", "in", 0)] if state == "task" else []  # 실패했어도 닫혔다
    assert segments(rows) == [("prep", None, 0), ("feed", "in", 1), *own, ("task", "in", 1)]
    assert told(tmp_path) == [(state, "in", 1, True)]
    ended_ok(tmp_path)


@IN_BOTH
def test_a_probe_that_goes_wrong_by_the_budget(tmp_path, group, state):
    with running(config=world_config(1), adapter=group) as client:
        opened(client, tmp_path, state, budget={"calls": 1})
        assert client.refused("fork_probe", probe("q1", "q2", "q3")) == BUDGET_EXCEEDED
        assert client.refused("fork_probe", probe("q1")) == BUDGET_EXCEEDED
        client.ok("shutdown")
    assert group.called.count("fork_probe") == 2
    assert [r["probe"] for r in calls(metrics(tmp_path))] == [True, True]
    assert told(tmp_path) == [(state, "in", 1, True)]
    assert len(events(tmp_path, "budget-exceeded")) == 1
    assert "was cut by the budget" not in done(tmp_path)["reason"]


def test_a_probe_that_goes_wrong_by_an_overrun_the_group_hides(tmp_path, monkeypatch):
    monkeypatch.setattr(HidingAdapterDouble, "called", [])
    with running(config=world_config(1), adapter=HidingAdapterDouble) as client:
        opened(client, tmp_path, "task", budget={"calls": 0})
        assert client.refused("fork_probe", probe("q1")) == BUDGET_EXCEEDED
        client.ok("shutdown")
    assert told(tmp_path) == [("task", "in", 0, True)]


def test_a_probe_that_goes_wrong_by_the_time(tmp_path, group, monkeypatch):
    """문항 사이마다 상한을 본다: 셋째 문항은 군에 가지 않는다."""
    clock = ClockDouble()
    monkeypatch.setattr(group, "clock", clock)
    monkeypatch.setattr(group, "probe_ms", 40)
    with running(config=world_config(1), adapter=group, monotonic_ns=clock) as client:
        opened(client, tmp_path, "task", budget={"wall_ms": 50})
        assert client.refused("fork_probe", probe("q1", "q2", "q3")) == BUDGET_EXCEEDED
        client.ok("shutdown")
    assert group.called.count("fork_probe") == 2
    assert [(e["count"], e["elapsed_ms"]) for e in events(tmp_path, "probed")] == [(2, 80)]


@IN_BOTH
@pytest.mark.parametrize("shape", [lambda answers: [], lambda answers: answers * 2])
def test_a_probe_that_goes_wrong_by_the_number_of_answers(
    tmp_path, group, monkeypatch, state, shape
):
    monkeypatch.setattr(group, "shape", staticmethod(shape))
    with running(config=world_config(1), adapter=group) as client:
        opened(client, tmp_path, state)
        assert client.refused("fork_probe", probe("q1")) == INTERNAL
        finish(client, state)
    assert told(tmp_path) == [(state, "in", 0, True)]
    ended_ok(tmp_path)


def test_a_probe_that_goes_wrong_by_leaving_a_block_open(tmp_path, group, reach):
    def leave_open(self):
        self.backend.block_open = True

    reach(leave_open)
    with running(config=world_config(1), adapter=group) as client:
        opened(client, tmp_path, "task")
        assert client.refused("fork_probe", probe("q1")) == INTERNAL
        reach(None)
        assert client.refused("save") == INTERNAL
        client.ok("shutdown")
    assert told(tmp_path) == [("task", "in", 0, False)]
    assert "with an autograd block open" in doubles.invalid(tmp_path)[0]


def test_a_probe_that_goes_wrong_by_its_mode(tmp_path, group):
    options = ["glowed", "froze", "sank", "rang", "not stated"]
    with running(config=world_config(1, readout_mode="gen"), adapter=group) as client:
        opened(client, tmp_path, "task")
        payload = probe("q1", mode="choice-pmi", options=options)
        assert client.refused("fork_probe", payload) == BAD_REQUEST
        assert "fork_probe" not in group.called and told(tmp_path) == []
        finish(client, "task")
    assert segments(metrics(tmp_path))[1:] == [("feed", "in", 1), ("task", "in", 1)]
    ended_ok(tmp_path)


def test_a_probe_that_goes_wrong_without_the_ability(tmp_path):
    with running(config=world_config(1)) as client:
        opened(client, tmp_path, "task")
        assert client.refused("fork_probe", probe("q1")) == UNSUPPORTED_OP
        finish(client, "task")
    assert told(tmp_path) == []
    ended_ok(tmp_path)


class HidingAdapterDouble(doubles.ProbeAdapterDouble):
    """복사본에 묻다가 넘긴 예산의 예외를 삼키고 답한다."""

    def fork_probe(self, questions, mode):
        try:
            return super().fork_probe(questions, mode)
        except ContractError:
            return [Answer("", None, "hold") for _ in questions]


# --- 걸린 시간 ------------------------------------------------------------------------------


def report_of(root, run):
    out = root / f"report-{run.parent.parent.name}"
    assert main.main(["report", "--run-dir", str(run), "--out-dir", str(out)]) == 0
    record = json.loads((out / "report.json").read_bytes())
    return record["schema_version"], record["runs"][0], (out / "report.md").read_text()


def test_the_report_tells_the_time_of_the_probes(tmp_path, f1, monkeypatch):
    clock = ClockDouble()
    monkeypatch.setattr(Probing, "clock", clock)
    harness = Steps(tmp_path / "probed", f1, clock)
    with harness.session("close") as client:
        client.ok("session_start", harness.payload)
        for name in ("piece", "end", "question", "idle"):
            getattr(harness, name)(client)
        monkeypatch.setattr(Probing, "probe_ms", 750)
        assert len(harness.probe(client, "F1-q2", "F1-q1")["answers"]) == 2
        harness.near(client)
        client.ok("shutdown")
    scored(harness.run, f1)
    version, shown, text = report_of(tmp_path, harness.run)
    assert version == "fcl.eval-report/v2"
    assert shown["probes"] == [
        {"tier": "in", "segment": "task", "requests": 1, "items": 2, "elapsed_ms": 1500}
    ]
    # 묻기 앞에 쉰 100 ms는 구간의 시간에만 있다
    assert shown["tiers"]["in"]["costs"]["task"]["wall_ms"] == 1600
    told_of = [line for line in text.splitlines() if "복사본" in line]
    assert len(told_of) == 1
    assert told_of[0].startswith("- r1: in 칸") and "1500 ms" in told_of[0]
    assert "in 칸의 과제 시간에 들어 있다" in told_of[0]

    plain = Steps(tmp_path / "plain", f1, clock)
    plain.go(("piece", "end", "question", "near"))
    scored(plain.run, f1)
    version, shown, text = report_of(tmp_path, plain.run)
    assert version == "fcl.eval-report/v2"
    assert shown["probes"] == [] and "복사본" not in text
    # segment 행의 형식은 묻기가 있든 없든 같다
    keys = {
        frozenset(row) for root in ("probed", "plain") for row in metrics(tmp_path / root)
        if row["row_type"] == "segment"
    }  # fmt: skip
    assert keys == {frozenset({
        "row_type", "run_id", "segment", "segment_seq", "clock_id", "tier", "wall_ms", "n_inputs",
        "opened_at", "closed_at",
    })}  # fmt: skip


def test_the_probes_of_each_place_are_added_up(tmp_path, f1, monkeypatch):
    clock = ClockDouble()
    monkeypatch.setattr(Probing, "clock", clock)
    harness = Steps(tmp_path / "many", f1, clock)
    run = harness.go(("piece", "probe", "probe", "end", "question", "probe", "near", "probe"))
    scored(run, f1)
    _, shown, text = report_of(tmp_path, run)
    names = ("tier", "segment", "requests", "items", "elapsed_ms")
    assert [tuple(row[name] for name in names) for row in shown["probes"]] == [
        ("in", "feed", 2, 2, 80), ("in", "task", 1, 1, 40), ("near", "task", 1, 1, 40)
    ]  # fmt: skip
    told_of = [line for line in text.splitlines() if "복사본" in line]
    assert len(told_of) == 3 and "in 칸의 투입 시간에 들어 있다" in told_of[0]


# --- 물은 칸 --------------------------------------------------------------------------------


def two_tiers(root, group, *, ask_first):
    with running(config=world_config(1, 2), adapter=group) as client:
        client.ok("session_start", start_payload(root))
        client.feed(1)
        client.ok("end_feed")
        client.ok("fork_probe", probe("q1"))
        if ask_first:
            client.ask("q1")
        client.feed(2, reopen=True)
        client.ok("end_feed")
        client.ask("q1")
        client.ok("shutdown")


def test_a_tier_that_was_only_probed_is_not_a_finished_one(tmp_path, group):
    two_tiers(tmp_path / "probed", group, ask_first=False)
    (reason,) = doubles.invalid(tmp_path / "probed")
    assert reason.startswith("tiers: ")
    two_tiers(tmp_path / "asked", group, ask_first=True)
    rows = metrics(tmp_path / "asked")
    assert segments(rows)[2:4] == [("task", "in", 0), ("task", "in", 1)]
    ended_ok(tmp_path / "asked")

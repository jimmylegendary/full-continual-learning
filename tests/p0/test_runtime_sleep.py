"""Sleep과 store의 시험: 구간, 다시 여는 투입, 끊긴 때, 조회와 이동, 중단.

모두 시험용 어댑터와 backend(이름에 Double)로 돈다. 모델도 텐서도 없으므로 통과는 「Sleep이나 store가
돈다」는 증거가 아니다. 기대값은 손으로 센 것이다: 조각 하나는 8 bytes, Sleep의 글은 7 bytes, 항목
하나는 float32 16개라 64 bytes다.
"""

from __future__ import annotations

import pytest

from fcl.contracts.canon import root_id
from fcl.contracts.errors import (
    BAD_REQUEST,
    BUDGET_EXCEEDED,
    FEED_CLOSED,
    FEED_NOT_CLOSED,
    INTERNAL,
    STATE_MUTATED,
    ContractError,
)
from fcl.contracts.ledger import check_metrics
from tests.p0 import runtime_doubles as doubles
from tests.p0.runtime_doubles import (
    OpenBackendDouble,
    calls,
    done,
    ended_ok,
    events,
    metrics,
    question,
    running,
    start_payload,
    world_config,
)
from tests.p0.test_runtime_session import USES, segments, traces_of

ASK = {**question("i1"), "mode": "gen"}


@pytest.fixture
def group(monkeypatch):
    """sleep과 store의 능력이 있는 군. `after`와 `called`는 이 시험만의 것이다."""
    doubles.drifting(monkeypatch)
    return doubles.StoreAdapterDouble


@pytest.fixture
def reach(monkeypatch, group):
    """그 군이 어디서 무엇을 부를지 정한다."""

    def set_to(where, use, *, quiet=False):
        for name, value in (("where", where), ("reach", use), ("quiet", quiet)):
            monkeypatch.setattr(doubles.ReachingAdapterDouble, name, value)

    return set_to


def move(action, item_id, **extra):
    return {"action": action, "item_id": item_id, **extra}


def layers(client):
    return {item["item_id"]: item["layer"]
            for item in client.ok("store", {"action": "ls"})["items"]}  # fmt: skip


def sizes(root):
    """state 행의 (구간, 순번, 크기)."""
    return [(r["segment"], r["input_index"], r["state_bytes"])
            for r in metrics(root) if r["row_type"] == "state"]  # fmt: skip


def written(root):
    """장부와 이벤트의 bytes."""
    return [(root / "runs/r1" / name).read_bytes() for name in ("metrics.jsonl", "events.jsonl")]


# --- Sleep의 구간 ---------------------------------------------------------------------------


def test_a_sleep_is_its_own_segment_of_the_same_tier(tmp_path, group):
    with running(config=world_config(2), adapter=group) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        before = client.digest()
        slept = client.ok("sleep")
        assert client.ok("status")["state"] == "feed_open"
        assert slept["state_digest"] == client.digest() != before
        assert (slept["state_size"]["state_bytes"], slept["trace"]) == (23, {"slept": True})
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert segments(metrics(tmp_path)) == [
        ("prep", None, 0), ("feed", "in", 2), ("sleep", "in", 0), ("feed", "in", 0),
        ("task", "in", 1),
    ]  # fmt: skip
    assert sizes(tmp_path) == [
        ("prep", None, 0), ("feed", 1, 8), ("feed", 2, 16), ("sleep", None, 23),
        ("feed", None, 23),
    ]  # fmt: skip
    found = [(e["segment"], e["tier"], e["state_bytes"], e["state_digest"])
             for e in events(tmp_path, "slept")]  # fmt: skip
    assert found == [("sleep", "in", 23, slept["state_digest"])]
    assert events(tmp_path, "rebuild") == []
    around = [(e["event"], e["segment"]) for e in events(tmp_path) if "segment" in e]
    assert around == [
        ("segment-open", "feed"), ("segment-close", "feed"),
        ("segment-open", "sleep"), ("slept", "sleep"), ("segment-close", "sleep"),
        ("segment-open", "feed"), ("segment-close", "feed"),
        ("segment-open", "task"), ("segment-close", "task"),
    ]  # fmt: skip
    ended_ok(tmp_path)


def test_a_state_changed_in_the_open_feed_is_seen_before_a_sleep(tmp_path, group):
    with running(config=world_config(1), adapter=group) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("save")
        doubles.drift(client)
        assert client.refused("sleep") == STATE_MUTATED
        client.ok("shutdown")
    assert "sleep" not in group.called
    assert events(tmp_path, "slept") == []
    assert segments(metrics(tmp_path)) == [("prep", None, 0), ("feed", "in", 1)]
    assert doubles.invalid(tmp_path)[0].endswith("STATE_MUTATED")


@pytest.mark.parametrize("count", [0, 1])
def test_a_run_closed_after_a_sleep_did_not_end_its_feed(tmp_path, group, count):
    """조각이 하나도 없는 칸의 Sleep도 받고, 그 뒤에도 투입을 다시 끝내야 한다."""
    with running(config=world_config(count), adapter=group) as client:
        client.ok("session_start", start_payload(tmp_path))
        if count:
            client.feed(1)
        client.ok("sleep")
        client.ok("end_feed")
        client.ask("i1")
        client.ok("sleep", {"reopen": True})
        client.ok("shutdown")
    check_metrics(metrics(tmp_path), complete=True)  # 장부만 보면 온전하다
    assert doubles.invalid(tmp_path) == ["the feed was not ended"]


@pytest.mark.parametrize("end_feed", [False, True], ids=["sleep-only", "ended-and-asked"])
def test_sleep_in_a_zero_piece_world_needs_end_feed(tmp_path, group, end_feed):
    config = world_config(0, on_shutdown="close")
    with running(config=config, adapter=group) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("sleep")
        if end_feed:
            client.ok("end_feed")
            client.ask("i1")
        client.ok("shutdown")
    rows = metrics(tmp_path)
    assert [row["n_inputs"] for row in rows if row["row_type"] == "segment" and row["segment"] == "sleep"] == [0]
    if end_feed:
        doubles.ended_ok(tmp_path)
    else:
        assert "the feed was not ended" in doubles.invalid(tmp_path)


# --- 과제 뒤의 Sleep ------------------------------------------------------------------------


def test_a_sleep_after_the_task_needs_reopen(tmp_path, group):
    with running(config=world_config(1, 2), adapter=group) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        before = written(tmp_path)
        assert client.refused("sleep") == FEED_CLOSED
        assert written(tmp_path) == before
        client.ok("sleep", {"reopen": True})
        assert client.refused("ask", ASK) == FEED_NOT_CLOSED
        client.ok("end_feed")
        client.ask("i1")
        client.feed(2, reopen=True)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    rows = metrics(tmp_path)
    assert segments(rows) == [
        ("prep", None, 0), ("feed", "in", 1), ("task", "in", 1),
        ("sleep", "in", 0), ("feed", "in", 0), ("task", "in", 0),
        ("feed", "near", 1), ("task", "near", 1),
    ]  # fmt: skip
    assert [r["ask_index"] for r in calls(rows)] == [1, 2, 1]
    ended_ok(tmp_path)


def test_a_group_that_does_not_reopen_does_not_sleep_after_the_task(tmp_path, group):
    with running(config=world_config(1), adapter=doubles.NoReopenStoreAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        before = written(tmp_path)
        for payload in ({}, {"reopen": True}):
            assert client.refused("sleep", payload) == FEED_CLOSED
            assert client.refused("store", move("offload", "p1", **payload)) == FEED_CLOSED
        assert written(tmp_path) == before
        client.ok("shutdown")
    ended_ok(tmp_path)


# --- 끊긴 변경 ------------------------------------------------------------------------------


def _raise(self):
    raise ContractError(BAD_REQUEST, "the group says no")


def _leave_a_block_open(self):
    self.backend.block_open = True


def _grow(self):
    self.extra = 100


# 요청의 이름 → (op, payload, 실패를 넣는 자리, 군의 호출)
CHANGES = {
    "sleep": ("sleep", {}, "sleep", "sleep"),
    "offload": ("store", move("offload", "p1"), "offload", "store"),
    "load": ("store", move("load", "p2"), "load", "store"),
    "retract": (
        "source_retract", {"root_id": root_id("p1", "Piece 1.")}, "retract_source",
        "retract_source",
    ),
}  # fmt: skip
# 끝남 → (군이 그 호출에서 하는 일, 상한, 오류 코드, DONE의 첫 까닭). 까닭이 None이면 중단된다
ENDINGS = {
    "the group raises": (_raise, {}, BAD_REQUEST, "{op} failed with BAD_REQUEST"),
    "over the budget inside": (
        USES["generate"], {"calls": 0}, BUDGET_EXCEEDED,
        "over the budget of calls; the group call {call} in {op} was cut by the budget",
    ),
    "over the budget after it": (_grow, {"state_bytes": 99}, BUDGET_EXCEEDED, None),
    "a block is left open": (
        _leave_a_block_open, {}, INTERNAL,
        "the group call {call} in {op} ended with an autograd block open",
    ),
}  # fmt: skip


@pytest.mark.parametrize("ending", ENDINGS)
@pytest.mark.parametrize("change", CHANGES)
def test_a_cut_change_ends_the_way_a_retraction_does(tmp_path, group, reach, change, ending):
    op, payload, where, call = CHANGES[change]
    act, budget, code, reason = ENDINGS[ending]
    config = world_config(2, on_shutdown="suspend")
    with running(config=config, adapter=group) as client:
        client.ok("session_start", start_payload(tmp_path, budget=budget))
        client.feed(1, 2)
        client.ok("store", move("offload", "p2"))
        reach(where, act)
        assert client.refused(op, payload) == code
        reach(None, None)
        client.ok("status")
        for other in ("save", "diff", "end_feed"):
            assert client.refused(other) == code
        client.ok("shutdown")
    rows = check_metrics(metrics(tmp_path))
    slept = [("sleep", "in", 0)] if change == "sleep" else []
    assert segments(rows) == [("prep", None, 0), ("feed", "in", 2), *slept]
    if reason is None:
        assert events(tmp_path)[-1]["event"] == "suspend"
        assert not (tmp_path / "runs/r1/DONE").exists()
    else:
        found = "; ".join(doubles.invalid(tmp_path))
        assert found.startswith(reason.format(op=op, call=call))


def test_a_sleep_cut_by_the_group_itself_leaves_no_segment_open(tmp_path, group, reach):
    """군이 예산의 코드를 스스로 올렸다. 상한은 넘지 않아 세션이 이어진다."""

    def claim(self):
        raise ContractError(BUDGET_EXCEEDED, "the group says so")

    with running(config=world_config(2), adapter=group) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        reach("sleep", claim)
        assert client.refused("sleep") == client.refused("sleep") == BUDGET_EXCEEDED
        reach(None, None)
        client.feed(2)
        client.ok("sleep")
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert segments(metrics(tmp_path)) == [
        ("prep", None, 0), ("feed", "in", 1), ("sleep", "in", 0), ("sleep", "in", 0),
        ("feed", "in", 1), ("sleep", "in", 0), ("feed", "in", 0), ("task", "in", 1),
    ]  # fmt: skip
    assert doubles.invalid(tmp_path) == ["the group call sleep in sleep was cut by the budget"]


# --- 조회 ----------------------------------------------------------------------------------


READS = {"ls": {"action": "ls"}, "show": move("show", "p1")}


def test_a_store_read_leaves_nothing(tmp_path, group):
    with running(config=world_config(2), adapter=group) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        for state in ("feed_open", "feed_closed"):
            before, status = written(tmp_path), client.ok("status")
            assert status["state"] == state
            for action, payload in READS.items():
                for extra in ({}, {"reopen": True}):
                    read = client.ok("store", {**payload, **extra})
                    names = ["p1", "p2"] if action == "ls" else ["p1"]
                    assert read["items"] == [
                        {"item_id": name, "layer": "resident"} for name in names
                    ]
                    assert (read["state_size"]["state_bytes"], read["trace"]) == (16, None)
                    assert read["state_size"]["store_bytes"]["resident"] == 128
            assert written(tmp_path) == before and client.ok("status") == status
            if state == "feed_open":
                client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert segments(metrics(tmp_path)) == [
        ("prep", None, 0), ("feed", "in", 2), ("task", "in", 1)
    ]  # fmt: skip
    ended_ok(tmp_path)


@pytest.mark.parametrize("use", USES)
@pytest.mark.parametrize("quiet", [False, True])  # 참이면 군이 거부를 삼키고 돌아온다
@pytest.mark.parametrize("action", READS)
def test_a_group_does_not_work_during_a_store_read(tmp_path, group, reach, action, quiet, use):
    opener = OpenBackendDouble()
    reach(action, USES[use], quiet=quiet)
    with running(config=world_config(1), adapter=group, open_backend=opener) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        for state in ("feed_open", "feed_closed"):
            before = traces_of(tmp_path, opener)
            assert client.refused("store", READS[action]) == BAD_REQUEST, state
            assert traces_of(tmp_path, opener) == before
            if state == "feed_open":
                client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    ended_ok(tmp_path)


@pytest.mark.parametrize("action", READS)
def test_a_store_read_that_changes_the_state_ends_the_session(tmp_path, group, reach, action):
    reach(action, doubles.note)
    with running(config=world_config(1), adapter=group) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        assert client.refused("store", READS[action]) == STATE_MUTATED
        assert client.refused("end_feed") == STATE_MUTATED
        client.ok("shutdown")
    assert doubles.invalid(tmp_path)[0] == "store failed with STATE_MUTATED"


# --- 이동 ----------------------------------------------------------------------------------

GROUPS = {
    "outside the digest": doubles.StoreAdapterDouble,
    "in the digest": doubles.LayeredStoreAdapterDouble,
}


@pytest.mark.parametrize("where", GROUPS)
def test_a_store_move_is_a_change_inside_the_feed(tmp_path, reach, where):
    expected = []  # 이동마다 `stored`가 말할 것. 이벤트가 아니라 응답과 장부에서 읽는다

    def moving(action, item_id, *, resident, **extra):
        """이동 하나. `resident`는 그 뒤에 올라와 있는 항목의 수다."""
        answer, size = client.ok("store", move(action, item_id, **extra)), 16 + 100
        held = {"resident": 64 * resident, "lowered": 64 * (2 - resident), "archived": 0}
        row = metrics(tmp_path)[-1]
        assert (row["row_type"], row["segment"]) == ("state", "feed")
        for found in (answer["state_size"], row):
            assert (found["state_bytes"], found["store_bytes"]) == (size, held)
        expected.append({
            "action": action, "item_id": item_id, "segment": "feed", "tier": "in",
            "state_bytes": size, "state_digest": client.digest(),
        })  # fmt: skip
        return answer

    reach("offload", _grow)  # 첫 이동에서 크기가 앞과 달라진다
    with running(config=world_config(2), adapter=GROUPS[where]) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        start = client.digest()
        lowered = moving("offload", "p1", resident=1)
        assert lowered["items"] == [{"item_id": "p1", "layer": "lowered"}]
        assert lowered["trace"] == {"moved": "p1"}
        assert (client.digest() == start) is (where == "outside the digest")
        moving("load", "p1", resident=2)
        assert client.digest() == start
        moving("load", "p1", resident=2)  # 이미 그 층에 있다: 이동 행이 없다
        client.ok("end_feed")
        before = written(tmp_path)
        assert client.refused("store", move("offload", "p2")) == FEED_CLOSED
        assert written(tmp_path) == before
        moving("offload", "p2", resident=1, reopen=True)
        assert client.refused("ask", ASK) == FEED_NOT_CLOSED
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    rows = metrics(tmp_path)
    moved = [(r["segment"], r["source"], r["target"], r["moved_bytes"])
             for r in rows if r["row_type"] == "store"]  # fmt: skip
    assert moved == [
        ("feed", "resident", "lowered", 64), ("feed", "lowered", "resident", 64),
        ("feed", "resident", "lowered", 64),
    ]  # fmt: skip
    places = [(r["segment_seq"], r["input_index"])
              for r in rows if r["row_type"] == "state" and r["segment"] == "feed"]  # fmt: skip
    # 조각 둘, 이동 셋, 투입의 끝. 그 뒤의 이동 하나와 투입의 끝은 새 구간의 것이다
    assert places == [(2, 1), (2, 2), (2, None), (2, None), (2, None), (2, None),
                      (3, None), (3, None)]  # fmt: skip
    assert segments(rows) == [
        ("prep", None, 0), ("feed", "in", 2), ("feed", "in", 0), ("task", "in", 1)
    ]  # fmt: skip
    stored = [{name: event.get(name) for name in expected[0]} for event in events(tmp_path, "stored")]
    assert stored == expected and len(expected) == 4
    if where == "in the digest":  # 이동마다의 digest가 그 앞의 것과 다르다. 셋째는 옮긴 것이 없다
        first, second, third, last = [event["state_digest"] for event in stored]
        assert second == third == start and start not in (first, last) and first != last
    ended_ok(tmp_path)


@pytest.mark.parametrize("where", GROUPS)
def test_a_store_move_outlives_a_suspension(tmp_path, group, where):
    adapter = GROUPS[where]
    with running(config=world_config(2, on_shutdown="suspend"), adapter=adapter) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("save", {"snapshot": "s1"})
        client.ok("store", move("offload", "p1"))
        client.ok("shutdown")
    with running(config=world_config(2), adapter=adapter) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("restore")
        assert layers(client) == {"p1": "lowered"}
        client.feed(2)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    ended_ok(tmp_path)


SAVE, OFFLOAD = ("save", {"snapshot": "s1"}), ("store", move("offload", "p1"))
RESTORE, SLEEP = ("restore", {"snapshot": "s1"}), ("sleep", {})


@pytest.mark.parametrize(
    "steps, saves",
    [
        ([SAVE], 1),
        ([SAVE, OFFLOAD], 2),
        ([SAVE, SLEEP], 2),
        ([SAVE, OFFLOAD, SAVE], 2),
        ([SAVE, SLEEP, RESTORE], 1),
        ([SAVE, ("store", {"action": "ls"})], 1),
    ],
)
def test_a_suspension_saves_again_after_a_sleep_or_a_move(tmp_path, group, steps, saves):
    """Sleep도 이동도 state digest를 바꾸지 않는 군이다."""
    config = world_config(2, on_shutdown="suspend")
    with running(config=config, adapter=doubles.LoweringAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        digest = client.digest()
        for op, payload in steps:
            client.ok(op, payload)
        assert client.digest() == digest
        client.ok("shutdown")
    kept = events(tmp_path, "save")
    assert len(kept) == saves
    assert events(tmp_path)[-1]["bundle_sha256"] == kept[-1]["bundle_sha256"]


def test_an_unknown_item_changes_nothing(tmp_path, group):
    with running(config=world_config(2), adapter=group) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        before = written(tmp_path)
        for action in ("show", "offload", "load"):
            assert client.refused("store", move(action, "nope")) == BAD_REQUEST
        assert written(tmp_path) == before
        client.feed(2)
        client.ok("end_feed")
        for action in ("offload", "load"):
            assert client.refused("store", move(action, "nope", reopen=True)) == BAD_REQUEST
        client.ask("i1")
        client.ok("shutdown")
    assert done(tmp_path)["reason"] is None
    assert events(tmp_path, "stored") == []
    ended_ok(tmp_path)

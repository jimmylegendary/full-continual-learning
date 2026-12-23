"""세션의 시험: 상태 전이, 칸과 경계, 구간, state digest, 문항의 문맥, 예산.

모두 시험용 어댑터와 backend(이름에 Double)로 돈다. 모델이 없으므로 통과는 「arm이 돈다」는
증거가 아니다. 기대값은 손으로 센 것이다.
"""

from __future__ import annotations

import json

import pytest

from fcl.contracts.budget import budget_values
from fcl.contracts.canon import root_id
from fcl.contracts.errors import (
    BAD_REQUEST,
    BUDGET_EXCEEDED,
    FEED_CLOSED,
    INTERNAL,
    REVISION_MISMATCH,
    STATE_MUTATED,
    UNSUPPORTED_OP,
    ContractError,
)
from fcl.contracts.ledger import build_ledger_row, check_metrics
from fcl.runtime.config import RunConfig, Tier, read_config
from tests.p0 import runtime_doubles as doubles
from tests.p0.runtime_doubles import (
    ClockDouble,
    OpenBackendDouble,
    calls,
    done,
    events,
    lines,
    metrics,
    piece,
    question,
    running,
    start_payload,
    world_config,
)


def segments(rows):
    """segment 행의 (구간, 칸, n_inputs)."""
    return [(r["segment"], r["tier"], r["n_inputs"]) for r in rows if r["row_type"] == "segment"]


# --- 칸을 잇는 세션 ------------------------------------------------------------------------


def test_two_tiers_in_one_session(tmp_path):
    with running(config=world_config(2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        added = client.feed(1, 2)
        assert [entry["root_id"] for entry in added["pieces"]] == [
            root_id("p1", "Piece 1."), root_id("p2", "Piece 2.")
        ]  # fmt: skip
        client.ok("end_feed")
        client.ask("i1")
        client.ok("task_batch", {"questions": [question("i2"), question("i3")], "mode": "gen"})
        client.feed(3, reopen=True)
        client.ok("end_feed")
        client.ask("i1")
        assert client.ok("status")["session"]["pieces"] == 3
        client.ok("shutdown")
    assert client.exit_code == 0

    rows = check_metrics(
        metrics(tmp_path), complete=True, required_segments=("prep", "feed", "task")
    )
    assert segments(rows) == [
        ("prep", None, 0), ("feed", "in", 2), ("task", "in", 3), ("feed", "near", 1),
        ("task", "near", 1),
    ]  # fmt: skip
    states = [(r["segment"], r["input_index"], r["piece_id"], r["state_bytes"])
              for r in rows if r["row_type"] == "state"]  # fmt: skip
    # 「Piece 1.」은 8 byte다. 준비 구간의 행은 투입 밖이라 순번이 없다.
    assert states == [("prep", None, None, 0), ("feed", 1, "p1", 8), ("feed", 2, "p2", 16),
                      ("feed", 1, "p3", 24)]  # fmt: skip
    assert [r["call_index"] for r in calls(rows)] == [1, 2, 3, 4]
    assert {r["run_id"] for r in rows} == {"r1"}
    assert [p.name for p in tmp_path.rglob("metrics.jsonl")] == ["metrics.jsonl"]
    assert done(tmp_path)["status"] == "OK"


def test_more_than_one_tier_needs_the_capability_to_reopen(tmp_path):
    with running(config=world_config(1, 2), adapter=doubles.NoReopenAdapterDouble) as client:
        response = client.send("session_start", start_payload(tmp_path))
        assert response.error.code == UNSUPPORTED_OP and "reopen_feed" in response.error.message
        assert client.ok("status")["session"] is None
    assert list(tmp_path.rglob("*")) == [tmp_path / "state"]

    with running(config=world_config(1), adapter=doubles.NoReopenAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        assert client.refused("end_feed", {"reopen": True}) == FEED_CLOSED
        client.ok("shutdown")
    assert done(tmp_path)["status"] == "OK"


@pytest.mark.parametrize(
    "changes, code",
    [
        ({"device": "cuda"}, INTERNAL),
        ({"dtype": "float16"}, INTERNAL),
        ({"served_w": 1024}, INTERNAL),
        ({"model_id": "fcl-tests/other"}, REVISION_MISMATCH),
        ({"revision": "e" * 40}, REVISION_MISMATCH),
        ({"record": {"revision": "e" * 40}}, REVISION_MISMATCH),
    ],
)
def test_a_backend_that_opens_something_else_opens_no_session(tmp_path, changes, code):
    base = f"local:{doubles.MODEL}@{doubles.REVISION}"
    with running(config=world_config(1), open_backend=OpenBackendDouble(**changes)) as client:
        assert client.refused("session_start", start_payload(tmp_path, base=base)) == code
        assert client.ok("status")["state"] == "before_session"
    assert not (tmp_path / "runs").exists()


def test_a_revision_that_was_not_pinned_is_the_one_that_was_opened(tmp_path):
    with running(config=world_config(1)) as client:
        data = client.ok("session_start", start_payload(tmp_path))
    assert data["model"]["revision"] == doubles.REVISION


# --- 칸의 경계 ------------------------------------------------------------------------------


@pytest.fixture
def fed(tmp_path):
    """누적 (2, 3)인 두 칸의 세션에서 조각 하나를 넣은 때."""
    with running(config=world_config(2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        yield client


def test_a_batch_that_goes_over_the_boundary_feeds_nothing(fed, tmp_path):
    before, rows = fed.digest(), metrics(tmp_path)
    assert fed.refused("experience_add", {"pieces": [piece(2), piece(3)]}) == BAD_REQUEST
    assert (fed.digest(), metrics(tmp_path)) == (before, rows)
    fed.feed(2)  # 경계까지는 받는다


def test_the_feed_does_not_end_before_the_boundary(fed, tmp_path):
    before, rows = fed.digest(), metrics(tmp_path)
    assert fed.refused("end_feed") == BAD_REQUEST
    assert (fed.digest(), metrics(tmp_path)) == (before, rows)
    assert fed.ok("status")["state"] == "feed_open"


def test_after_the_last_tier_nothing_is_fed(fed, tmp_path):
    fed.feed(2)
    fed.ok("end_feed")
    fed.ask("i1")
    fed.feed(3, reopen=True)
    fed.ok("end_feed")
    fed.ask("i1")
    before, rows = fed.digest(), metrics(tmp_path)
    more = {"pieces": [piece(4)], "reopen": True}
    assert fed.refused("experience_add", more) == FEED_CLOSED
    assert fed.refused("end_feed", {"reopen": True}) == FEED_CLOSED
    assert (fed.digest(), metrics(tmp_path)) == (before, rows)
    fed.ask("i2")  # 과제는 그대로 이어진다


def test_a_tier_with_new_pieces_is_not_opened_empty(fed, tmp_path):
    fed.feed(2)
    fed.ok("end_feed")
    fed.ask("i1")
    before, rows = fed.digest(), metrics(tmp_path)
    assert fed.refused("end_feed", {"reopen": True}) == BAD_REQUEST
    # 거꾸로, 새 조각이 없는 묶음은 칸을 열지 않는다
    assert fed.refused("experience_add", {"pieces": [piece(1)], "reopen": True}) == BAD_REQUEST
    # 경계를 넘는 묶음은 닫힌 투입도 다시 열지 않는다
    over = {"pieces": [piece(3), piece(4)], "reopen": True}
    assert fed.refused("experience_add", over) == BAD_REQUEST
    assert (fed.digest(), metrics(tmp_path)) == (before, rows)


def test_a_tier_without_new_pieces_is_opened_by_end_feed(tmp_path):
    with running(config=world_config(2, 2)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        client.ok("end_feed")
        client.ask("i1")
        assert client.ok("end_feed", {"reopen": True})["state_size"]["records"] == 2
        client.ask("i1")
        client.ok("shutdown")
    rows = check_metrics(metrics(tmp_path), complete=True)
    assert segments(rows)[1:] == [
        ("feed", "in", 2), ("task", "in", 1), ("feed", "near", 0), ("task", "near", 1)
    ]  # fmt: skip
    assert done(tmp_path)["status"] == "OK"


def test_three_tiers_without_any_piece(tmp_path):
    with running(config=world_config(0, 0, 0)) as client:
        client.ok("session_start", start_payload(tmp_path))
        for number, tier in enumerate(("in", "near", "over2")):
            client.ok("end_feed", {"reopen": True} if number else {})
            client.ask("i1")
        client.ok("shutdown")
    rows = check_metrics(metrics(tmp_path), complete=True)
    assert segments(rows)[1:] == [
        (name, tier, count)
        for tier in ("in", "near", "over2")
        for name, count in (("feed", 0), ("task", 1))
    ]
    assert done(tmp_path)["status"] == "OK"


def test_a_piece_of_the_other_rendering_is_refused(fed):
    assert fed.refused("experience_add", {"pieces": [piece(2, kind="obs")]}) == BAD_REQUEST


# --- 세계 없는 세션 -------------------------------------------------------------------------


def test_a_session_without_a_world_feeds_the_same_tier_again(tmp_path):
    payload = start_payload(tmp_path, seeds={"world_seed": None})
    with running() as client:
        client.ok("session_start", payload)
        client.ok("experience_add", {"pieces": [{"kind": "obs", "text": "A note."}]})
        client.ok("end_feed")
        client.ask("i1")
        assert client.refused("end_feed", {"reopen": True}) == FEED_CLOSED
        client.ok("experience_add", {
            "pieces": [{"kind": "user-answer", "text": "Yes."}, piece(1)], "reopen": True,
        })  # fmt: skip
        client.ok("end_feed")
        client.ask("i2")
        client.ok("shutdown")
    assert segments(metrics(tmp_path)) == [
        ("prep", None, 0), ("feed", "in", 1), ("task", "in", 1), ("feed", "in", 2),
        ("task", "in", 1),
    ]  # fmt: skip
    assert done(tmp_path)["status"] == "OK"
    manifest = json.loads((tmp_path / "runs/r1/manifest.json").read_bytes())
    assert manifest["data"]["no_world"] is True and manifest["data"]["tiers"] == ["in"]


@pytest.mark.parametrize("config, seed", [(None, 1), (world_config(1), None)])
def test_the_world_seed_goes_with_the_world(tmp_path, config, seed):
    with running(config=config) as client:
        payload = start_payload(tmp_path, seeds={"world_seed": seed})
        assert client.refused("session_start", payload) == BAD_REQUEST


# --- 넣은 조각 --------------------------------------------------------------------------------


def test_a_piece_sent_again_adds_nothing(fed, tmp_path):
    source = tmp_path / "state/r1/source_ledger.jsonl"
    before = (source.read_bytes(), metrics(tmp_path), fed.digest())
    answer = fed.feed(1)
    assert answer["pieces"] == [{"root_id": root_id("p1", "Piece 1."), "trace": None}]
    assert (source.read_bytes(), metrics(tmp_path), fed.digest()) == before
    # 한 묶음에 두 번 든 조각도 한 번이다. 앞의 줄은 그대로고 뒤에 붙는다.
    fed.feed(1, 2, 2)
    assert source.read_bytes().startswith(before[0])
    entries = lines(source)
    assert [(e["index"], e["root_id"], e["kind"], e["origin"], e["at"]) for e in entries] == [
        (n, root_id(f"p{n}", f"Piece {n}."), "doc", "observed", doubles.UTC) for n in (1, 2)
    ]
    fed.ok("end_feed")
    assert segments(metrics(tmp_path))[-1] == ("feed", "in", 2)


def test_generated_text_is_not_a_source(tmp_path):
    with running(config=world_config(2), adapter=doubles.SummaryAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        size = client.ok("end_feed")["state_size"]
        assert size["records"] == 3  # 조각 둘과 만든 글 하나
        assert client.ok("status")["session"]["pieces"] == 2
    entries = lines(tmp_path / "state/r1/source_ledger.jsonl")
    assert [entry["origin"] for entry in entries] == ["observed", "observed"]


# --- state digest -----------------------------------------------------------------------------


def test_a_question_that_changes_the_state_ends_the_session(tmp_path):
    with running(config=world_config(1), adapter=doubles.MutatingAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        digest = client.ok("end_feed")["state_digest"]
        client.ask("i1")
        assert client.refused("ask", {**question("i2", "mutate"), "mode": "gen"}) == STATE_MUTATED
        assert client.refused("ask", {**question("i3"), "mode": "gen"}) == STATE_MUTATED
        changed = client.digest()
        client.ok("shutdown")
    assert changed != digest
    asked = [(e["item_id"], e["state_digest"]) for e in events(tmp_path, "asked")]
    assert asked == [("i1", digest), ("i2", changed)]
    (mutated,) = events(tmp_path, "state-mutated")
    assert (mutated["item_id"], mutated["state_digest"]) == ("i2", changed)
    predictions = lines(tmp_path / "runs/r1/outputs/predictions.jsonl")
    assert [line["item_id"] for line in predictions] == ["i1"]
    end = done(tmp_path)
    assert end["status"] == "INVALID" and STATE_MUTATED in end["reason"]


def test_a_state_changed_after_the_last_question_is_seen_at_the_end(tmp_path):
    with running(config=world_config(1), adapter=doubles.LateMutatingAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    task = [e for e in events(tmp_path) if e.get("segment") == "task"]
    assert [e["event"] for e in task] == ["segment-open", "segment-close"]
    assert task[0]["state_digest"] != task[1]["state_digest"]
    assert done(tmp_path)["status"] == "INVALID"


def test_every_digest_of_an_honest_session_is_the_same(tmp_path):
    with running(config=world_config(1)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        digest = client.ok("end_feed")["state_digest"]
        client.ask("i1")
        client.ok("shutdown")
    after = events(tmp_path)[3:-1]
    assert [e["event"] for e in after] == ["segment-open", "asked", "segment-close"]
    assert {e["state_digest"] for e in after} == {digest}


def test_a_broken_feed_ends_the_session_and_a_failed_question_does_not(tmp_path):
    with running(config=world_config(2), adapter=doubles.FailingAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        broken = {"pieces": [piece(2, "break")]}
        assert client.refused("experience_add", broken) == INTERNAL
        assert client.refused("end_feed") == INTERNAL
        assert client.ok("status")["state"] == "feed_open"
        client.ok("shutdown")
    end = done(tmp_path)
    assert end["status"] == "INVALID" and "experience_add failed" in end["reason"]

    with running(config=world_config(0), adapter=doubles.FailingAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path, run_id="r2"))
        client.ok("end_feed")
        assert client.refused("ask", {**question("i1", "break"), "mode": "gen"}) == INTERNAL
        client.ask("i1")
        client.ok("shutdown")
    assert done(tmp_path, "r2")["status"] == "OK"
    # 답을 받은 것은 둘째 요청이지만 물은 문항은 하나다
    assert segments(metrics(tmp_path, "r2"))[-1] == ("task", "in", 1)
    assert len(lines(tmp_path / "runs/r2/outputs/predictions.jsonl")) == 1
    assert lines(tmp_path / "runs/r2/outputs/reasks.jsonl") == []


# --- 문항의 문맥 --------------------------------------------------------------------------------


def test_every_call_of_a_question_carries_its_item(tmp_path):
    with running(config=world_config(1)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.ask("i2", "What happened twice?")
        client.ask("i3")
        client.ok("shutdown")
    rows = metrics(tmp_path)
    assert [(r["item_or_piece_id"], r["retry_index"]) for r in calls(rows)] == [
        ("i1", 0), ("i2", 0), ("i2", 1), ("i3", 0)
    ]  # fmt: skip
    assert segments(rows)[-1] == ("task", "in", 3)
    line = dict(
        run_id="r1", phase="P0", layer="S", group="transformer", base="local:a/b",
        arm="ctx-full", world_hash=doubles.HASH, rendering="doc", status="OK",
        manifest_sha256=doubles.HASH, metrics_sha256=doubles.HASH, result_sha256=None,
    )  # fmt: skip
    assert build_ledger_row(**line, metrics=rows)["task_answer_requests"] == 4


def test_a_question_asked_again_is_not_another_input(tmp_path):
    with running(config=world_config(1)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        for item_id in ("i1", "i1", "i2"):
            client.ask(item_id)
        client.ok("shutdown")
    rows = metrics(tmp_path)
    assert len(calls(rows)) == 3 and segments(rows)[-1] == ("task", "in", 2)


# --- 구간의 시간 ---------------------------------------------------------------------------------


class SlowAdapterDouble(doubles.AdapterDouble):
    """조각마다 10 ms, 투입의 끝에 5 ms, 질문마다 20 ms가 걸린다."""

    clock: ClockDouble

    def feed_piece(self, record):
        self.clock.advance(10)
        return super().feed_piece(record)

    def end_feed(self):
        self.clock.advance(5)
        return super().end_feed()

    def ask(self, asked, mode):
        self.clock.advance(20)
        return super().ask(asked, mode)


def test_the_task_segment_ends_with_the_last_answer(tmp_path):
    clock = SlowAdapterDouble.clock = ClockDouble()
    with running(
        config=world_config(2, 3), adapter=SlowAdapterDouble, monotonic_ns=clock
    ) as client:
        client.ok("session_start", start_payload(tmp_path))
        clock.advance(1000)  # 첫 조각 앞의 기다림은 어느 구간의 것도 아니다
        client.feed(1, 2)
        client.ok("end_feed")
        clock.advance(1000)
        usage = client.send("ask", {**question("i1"), "mode": "gen"}).usage
        clock.advance(7)  # 질문 사이의 기다림은 과제 구간의 것이다
        client.ask("i2")
        clock.advance(1000)  # 마지막 답 뒤의 기다림은 아니다
        client.feed(3, reopen=True)
        client.ok("end_feed")
        client.ask("i1")
        clock.advance(1000)
        client.ok("shutdown")
    assert usage["wall_ms"] == 20 and usage["calls"] == 1 and usage["state_bytes"] == 16
    walls = [r["wall_ms"] for r in metrics(tmp_path) if r["row_type"] == "segment"]
    assert walls == [0, 2 * 10 + 5, 20 + 7 + 20, 10 + 5, 20]


# --- 예산 -----------------------------------------------------------------------------------------


def ready(client, root, budget):
    client.ok("session_start", start_payload(root, budget=budget))
    client.feed(1)
    client.ok("end_feed")


def test_the_budget_stops_the_call_after_the_one_that_went_over(tmp_path):
    opener = OpenBackendDouble()
    with running(config=world_config(1), open_backend=opener) as client:
        ready(client, tmp_path, {"tokens_out": 5})  # 호출 하나가 3 token이다
        client.ask("i1")
        asked = {**question("i2", "twice twice"), "mode": "gen"}
        assert client.refused("ask", asked) == BUDGET_EXCEEDED  # 둘째 호출에서 6이 된다
        assert opener.backends[0].forwards == 2  # 재호출은 forward 앞에서 막혔다
        assert client.refused("ask", {**question("i3"), "mode": "gen"}) == BUDGET_EXCEEDED
        assert client.refused("models_check", {"base": f"local:{doubles.MODEL}"}) == (
            BUDGET_EXCEEDED
        )
        assert client.ok("status")["state"] == "feed_closed"
        client.ok("shutdown")
    assert opener.backends[0].forwards == 2 and len(opener.backends) == 1
    rows = metrics(tmp_path)
    assert [(r["call_index"], r["item_or_piece_id"]) for r in calls(rows)] == [
        (1, "i1"), (2, "i2")
    ]  # fmt: skip
    assert budget_values(rows)["tokens_out"] == 6
    assert [e["reason"] for e in events(tmp_path, "budget-exceeded")] == ["tokens_out"]
    raw = lines(tmp_path / "runs/r1/outputs/calls.jsonl")
    assert [(line["call_index"], line["item_or_piece_id"]) for line in raw] == [
        (1, "i1"), (2, "i2")
    ]  # fmt: skip
    # 장부는 온전하다. 넘긴 run이 INVALID인지는 채점이 장부에서 판정한다.
    assert done(tmp_path)["status"] == "OK"


class FourCandidatesAdapterDouble(doubles.AdapterDouble):
    """질문마다 후보 넷의 log 확률을 한 번에 청한다."""

    def ask(self, asked, mode):
        self.backend.loglik(asked.question, ["glowed", "froze", "sank", "rang"])
        return super().ask(asked, mode)


def test_the_budget_stops_the_candidates_of_one_question(tmp_path):
    opener = OpenBackendDouble()
    with running(
        config=world_config(1), adapter=FourCandidatesAdapterDouble, open_backend=opener
    ) as client:
        ready(client, tmp_path, {"calls": 1})
        assert client.refused("ask", {**question("i1"), "mode": "gen"}) == BUDGET_EXCEEDED
        client.ok("shutdown")
    assert opener.backends[0].forwards == 2
    assert [r["call_kind"] for r in calls(metrics(tmp_path))] == ["loglik", "loglik"]
    assert len(lines(tmp_path / "runs/r1/outputs/calls.jsonl")) == 2


def test_the_wall_limit_itself_is_not_over(tmp_path):
    clock = SlowAdapterDouble.clock = ClockDouble()
    opener = OpenBackendDouble()
    with running(
        config=world_config(1), adapter=SlowAdapterDouble, monotonic_ns=clock, open_backend=opener
    ) as client:
        ready(client, tmp_path, {"wall_ms": 100})  # 투입 15 ms
        client.ask("i1")  # 과제 구간이 열린 지 20 ms
        clock.advance(65)  # 15 + 85 = 100. 상한과 같으므로 요청은 받는다
        # 도는 중에 120이 되어 그 연산의 행에서 넘긴다
        assert client.refused("ask", {**question("i2"), "mode": "gen"}) == BUDGET_EXCEEDED
        client.ok("shutdown")
    assert opener.backends[0].forwards == 2 and len(calls(metrics(tmp_path))) == 2


def test_a_request_that_comes_after_the_wall_limit_is_refused(tmp_path):
    clock = SlowAdapterDouble.clock = ClockDouble()
    opener = OpenBackendDouble()
    with running(
        config=world_config(1), adapter=SlowAdapterDouble, monotonic_ns=clock, open_backend=opener
    ) as client:
        ready(client, tmp_path, {"wall_ms": 100})
        client.ask("i1")
        clock.advance(66)  # 닫힌 구간 15 ms와 열린 구간 86 ms
        assert client.refused("ask", {**question("i2"), "mode": "gen"}) == BUDGET_EXCEEDED
        client.ok("shutdown")
    assert opener.backends[0].forwards == 1
    rows = metrics(tmp_path)
    # 닫힌 구간만 세면 넘지 않는다: 준비 0, 투입 15, 과제는 마지막 답까지 20
    assert budget_values(rows)["wall_ms"] == 35
    assert [e["reason"] for e in events(tmp_path, "budget-exceeded")] == ["wall_ms"]


@pytest.mark.parametrize(
    "budget, adapter, item",
    [
        ({"tokens_in": 1}, doubles.AdapterDouble, "tokens_in"),
        ({"tool_calls": 0}, doubles.ToolAdapterDouble, "tool_calls"),
    ],
)
def test_the_other_items_stop_too(tmp_path, budget, adapter, item):
    with running(config=world_config(1), adapter=adapter) as client:
        ready(client, tmp_path, budget)
        assert client.refused("ask", {**question("i1"), "mode": "gen"}) == BUDGET_EXCEEDED
        client.ok("shutdown")
    assert [e["reason"] for e in events(tmp_path, "budget-exceeded")] == [item]
    assert len(calls(metrics(tmp_path))) == 1


def test_the_state_size_stops_the_next_piece(tmp_path):
    with running(config=world_config(3)) as client:
        client.ok("session_start", start_payload(tmp_path, budget={"state_bytes": 8}))
        pieces = {"pieces": [piece(1), piece(2), piece(3)]}
        assert client.refused("experience_add", pieces) == BUDGET_EXCEEDED
        assert client.ok("status")["session"]["pieces"] == 2
    rows = metrics(tmp_path)
    assert [r["state_bytes"] for r in rows if r["row_type"] == "state"] == [0, 8, 16]


def test_without_limits_nothing_stops(tmp_path):
    with running(config=world_config(1)) as client:
        ready(client, tmp_path, {})
        for number in range(5):
            client.ask(f"i{number}", "twice")
        client.ok("shutdown")
    assert len(calls(metrics(tmp_path))) == 10 and events(tmp_path, "budget-exceeded") == []


def test_an_adapter_that_swallows_the_stop_still_gives_no_answer(tmp_path):
    with running(config=world_config(1), adapter=doubles.StubbornAdapterDouble) as client:
        ready(client, tmp_path, {"calls": 0})
        assert client.refused("ask", {**question("i1"), "mode": "gen"}) == BUDGET_EXCEEDED
        client.ok("shutdown")
    assert lines(tmp_path / "runs/r1/outputs/predictions.jsonl") == []


# --- 실행 설정 --------------------------------------------------------------------------------------

WORLD = {
    "generator_version": "g1", "world_sha256": doubles.HASH, "split_id": "dev",
    "seal_manifest_sha256": None, "reference_tokenizer_sha256": doubles.HASH,
}  # fmt: skip
TWO = [{"tier": "in", "pieces": 2}, {"tier": "near", "pieces": 2}]


def test_the_config_is_read_from_a_file(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"world": WORLD, "rendering": "obs", "tiers": TWO,
                                "model_dir": "somewhere", "on_shutdown": "close"}))  # fmt: skip
    config = read_config(path)
    assert config.tiers == (Tier("in", 2), Tier("near", 2))
    assert (config.rendering, config.model_dir) == ("obs", "somewhere")
    path.write_text("{}")
    assert read_config(path) == RunConfig()
    assert RunConfig().tiers == (Tier("in", None),)


@pytest.mark.parametrize(
    "record",
    [
        {"oracle_dir": "x"},
        {"on_shutdown": "suspend"},
        {"world": WORLD},  # 렌더링과 칸이 없다
        {"rendering": "doc"},
        {"tiers": TWO},
        {"world": {**WORLD, "oracle": "x"}, "rendering": "doc", "tiers": TWO},
        {"world": {**WORLD, "split_id": "sealed"}, "rendering": "doc", "tiers": TWO},
        {"world": WORLD, "rendering": "doc", "tiers": []},
        {"world": WORLD, "rendering": "doc", "tiers": TWO[::-1]},
        {"world": WORLD, "rendering": "doc", "tiers": [TWO[0], TWO[0]]},
        {"world": WORLD, "rendering": "doc", "tiers": [TWO[0], {"tier": "near", "pieces": 1}]},
    ],
)
def test_a_config_outside_the_rules_is_refused(record):
    with pytest.raises(ContractError, match=BAD_REQUEST):
        RunConfig.from_record(record)

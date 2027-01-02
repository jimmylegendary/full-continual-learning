from __future__ import annotations

import hashlib
from collections.abc import Sequence

import pytest

from fcl.bench.arms import np0_records as records
from fcl.bench.arms.np0_lifecycle import (
    ABSTRACTION_MAX_NEW_TOKENS,
    ABSTRACTION_PROMPT_SHA256,
    ABSTRACTION_PROMPT_TEMPLATE,
    apply_lifecycle_step,
    build_feed_decision,
    build_replay_decision,
    render_abstraction_prompt,
    replay_lifecycle,
)
from fcl.bench.arms.np0_recognition import recognize
from fcl.contracts.adapter import BackendSpec, GeneratedText, Generation, Score, SourcePiece, StateChange
from fcl.contracts.canon import hash_obj, json_bytes, parse_json
from fcl.contracts.clock import SegmentClock
from fcl.contracts.errors import BAD_REQUEST, BUDGET_EXCEEDED, ContractError
from fcl.contracts.meter import MeterContext, MeterRecorder


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _piece(text: str) -> SourcePiece:
    return SourcePiece.from_payload({"kind": "doc", "text": text})


def _key(piece: SourcePiece, version: int = 1) -> dict:
    return {"schema_id": records.make_schema_id(piece.root_id), "version": version}


def _seed(state: records.Np0State, piece: SourcePiece) -> records.Np0State:
    return records.apply_create(state, piece, GeneratedText("Original note.", (piece.root_id,)))


def _episode(state: records.Np0State, piece: SourcePiece) -> records.EpisodeRecord:
    return next(record for record in state.episodes if record.root_id == piece.root_id)


class _FixedBackend:
    def __init__(
        self,
        deltas: Sequence[float] = (),
        texts: Sequence[str] = (),
        *,
        served_w: int = 128,
        abstraction_tokens: int | None = None,
        meter: MeterRecorder | None = None,
        fail_after: int | None = None,
        failure: Exception | None = None,
    ) -> None:
        self.spec = BackendSpec("fixture", None, "cpu", "float32", served_w)
        self.abstraction_tokens = abstraction_tokens
        self.meter = meter
        self.fail_after = fail_after
        self.failure = failure
        self.deltas = iter(deltas)
        self.texts = iter(texts)
        self.events: list[tuple[str, str]] = []
        self.raw_calls: list[tuple[str, str, str]] = []
        self.generate_calls: list[tuple[str, int, int, bool]] = []

    def count_tokens(self, prompt: str) -> int:
        self.events.append(("count", prompt))
        if self.abstraction_tokens is not None and prompt.endswith("Summary:"):
            return self.abstraction_tokens
        return len(prompt.split()) + 4

    def encode(self, text: str, *, template: bool) -> tuple[int, ...]:
        assert template is False
        return (1,) * len(text.split())

    def _before_call(self, kind: str, prompt: str) -> None:
        self.events.append((kind, prompt))
        if self.failure is not None and len(self.raw_calls) == self.fail_after:
            raise self.failure

    def _record(self, kind: str, prompt: str, text: str, tokens_in: int, tokens_out: int) -> None:
        if self.meter is not None:
            self.meter.call(kind, tokens_in_logical=tokens_in, tokens_out=tokens_out, wall_ms=1.0)
        self.raw_calls.append((kind, prompt, text))

    def loglik(self, context: str, continuations: Sequence[str]) -> tuple[Score, ...]:
        self._before_call("loglik", context)
        continuation, = continuations
        n_tokens = len(continuation.split())
        self._record("loglik", context, continuation, len(context.split()) + 4, n_tokens)
        return (Score((next(self.deltas, 0.0) - 1.0) * n_tokens, n_tokens),)

    def generate(
        self, prompt: str, *, max_new_tokens: int, retry_index: int = 0,
        token_logprobs: bool = False,
    ) -> Generation:
        self.generate_calls.append((prompt, max_new_tokens, retry_index, token_logprobs))
        self._before_call("generate", prompt)
        text = next(self.texts, "  A new note. \t")
        tokens_in = len(prompt.split()) + 4
        self._record("generate", prompt, text, tokens_in, 1)
        return Generation(text, (1,), tokens_in)


@pytest.mark.parametrize(
    ("score", "action", "controller", "reason"),
    [
        (-0.000001, "create", "learn", "below_low"),
        (0.000000, "update", "learn", "conditions_match"),
        (0.000001, "update", "learn", "conditions_match"),
        (0.249999, "update", "learn", "conditions_match"),
        (0.250000, "read", "fast", "read_fit"),
        (0.250001, "read", "fast", "read_fit"),
        (-0.00000049, "update", "learn", "conditions_match"),
        (0.24999951, "read", "fast", "read_fit"),
    ],
    ids=[
        "below-low", "at-low", "above-low", "below-high", "at-high", "above-high",
        "rounds-to-low", "rounds-to-high",
    ],
)
def test_action_thresholds(score: float, action: str, controller: str, reason: str) -> None:
    first = _piece("amber river")
    incoming = _piece("amber river report")
    state = _seed(records.empty_state(), first)
    backend = _FixedBackend((0.0, score))

    result = apply_lifecycle_step(state, incoming, backend)

    assert (result.step["action"], result.step["controller"], result.step["reason"]) == (
        action, controller, reason,
    )
    assert result.step["selected_head"] == _key(first)
    assert len(backend.generate_calls) == int(action != "read")


@pytest.mark.parametrize(
    ("best", "second", "action"),
    [
        (0.1499996, 0.10000049, "update"),
        (0.099999, 0.05, "hold"),
        (0.100000, 0.05, "update"),
        (0.02, -0.000001, "update"),
        (0.10000051, 0.05000149, "update"),
        (0.10000049, 0.05000051, "hold"),
        (0.30, 0.26, "hold"),
    ],
    ids=[
        "comparison-gap-equal", "gap-below", "gap-equal", "second-below-low",
        "raw-gap-below", "raw-gap-equal", "above-high",
    ],
)
def test_ambiguity_among_existing_heads(best: float, second: float, action: str) -> None:
    first, winner = _piece("amber river"), _piece("amber orchard")
    state = _seed(_seed(records.empty_state(), first), winner)
    piece = _piece("amber river orchard report")
    backend = _FixedBackend((0.0, second, best))

    result = apply_lifecycle_step(state, piece, backend)

    assert result.step["action"] == action
    assert [entry["schema_key"] for entry in result.step["candidates"]] == [_key(first), _key(winner)]
    assert sum(kind == "loglik" for kind, _, _ in backend.raw_calls) == 3
    if action == "hold":
        assert (result.step["controller"], result.step["reason"]) == ("hold", "ambiguous")
        assert result.step["selected_head"] is result.step["result_version"] is None
        assert result.step["source_root_ids"] == []
        assert result.made == () and backend.generate_calls == []
        assert len(backend.raw_calls) == result.call_count == 3
        assert _episode(result.state, piece).schema_key is None
        assert result.state.active_heads == state.active_heads
        assert result.state.memberships == state.memberships
        assert result.state.schemas == state.schemas
    else:
        assert result.step["selected_head"] == _key(winner)
        assert result.step["controller"] == "learn"
        assert result.step["reason"] == "conditions_match"
        assert result.step["result_version"] == _key(winner, 2)
        assert len(backend.generate_calls) == len(result.made) == 1
        assert len(backend.raw_calls) == result.call_count == 4
        assert records.state_digest(result.state) != records.state_digest(state)
        assert _episode(result.state, piece).schema_key == records.SchemaKey(
            records.make_schema_id(winner.root_id), 2,
        )


@pytest.mark.parametrize(
    ("text", "served_w", "reason", "candidate_count"),
    [("!!!", 128, "empty_terms", 0), ("amber river report", 22, "recognition_window", 1)],
    ids=["empty", "recognition-window"],
)
def test_recognition_holds_without_calls(text: str, served_w: int, reason: str, candidate_count: int) -> None:
    state = _seed(records.empty_state(), _piece("amber river"))
    piece = _piece(text)
    backend = _FixedBackend(served_w=served_w)

    result = apply_lifecycle_step(state, piece, backend, start_call_ordinal=4, start_generation_index=7)

    assert (result.step["action"], result.step["controller"], result.step["reason"]) == ("hold", "hold", reason)
    assert result.step["abstraction"] == {"status": "not_needed", "planned_action": None}
    assert len(result.step["candidates"]) == candidate_count
    assert result.step["scores"] == []
    assert result.step["selected_head"] is result.step["result_version"] is None
    assert result.made == () and backend.raw_calls == []
    assert (result.call_count, result.next_call_ordinal, result.next_generation_index) == (0, 4, 7)
    assert _episode(result.state, piece).schema_key is None
    assert result.state.memberships == state.memberships
    assert result.state.active_heads == state.active_heads


def test_create_decision_and_made_bind_to_raw_calls() -> None:
    state = records.empty_state()
    piece = _piece("café amber river valley")
    roots = (piece.root_id,)
    backend = _FixedBackend(texts=("  A café follows the river. \t",))

    result = apply_lifecycle_step(state, piece, backend, start_call_ordinal=7, start_generation_index=3)
    decision = build_feed_decision(state, result)

    assert ABSTRACTION_MAX_NEW_TOKENS == 40
    assert ABSTRACTION_PROMPT_SHA256 == hash_obj(ABSTRACTION_PROMPT_TEMPLATE)
    prompt = (
        "Summarize the common pattern in the observations in one line.\n\n"
        "Observations:\ncafé amber river valley\n\nSummary:"
    )
    assert render_abstraction_prompt((piece,)) == prompt
    assert backend.generate_calls == [(prompt, 40, 0, False)]
    generated, = result.made
    assert generated == GeneratedText("A café follows the river.", roots, generation_index=3, trim="strip")
    assert generated.text == backend.raw_calls[1][2].strip()
    schema, = result.state.schemas
    assert schema.version == 1 and schema.parent is None
    assert schema.conditions == ("amber", "café", "river")
    assert schema.relations == roots and schema.exceptions == ()
    assert schema.lexical_keys == ("amber", "café", "river", "valley")
    assert schema.source_root_ids == roots
    assert schema.abstraction == generated
    assert result.state.memberships[schema.schema_id] == roots
    assert _episode(result.state, piece).schema_key == records.SchemaKey(schema.schema_id, 1)
    assert (result.call_count, result.next_call_ordinal, result.next_generation_index) == (2, 9, 4)
    _, recognition_prompt, continuation = backend.raw_calls[0]
    expected_step = {
        "root_id": piece.root_id, "candidates": [],
        "scores": [{
            "call_ordinal": 7, "prompt_sha256": _hash(recognition_prompt),
            "continuation_sha256": _hash(continuation), "ll_sum": -4.0, "n_tokens": 4,
            "adjusted": 0.0,
        }],
        "selected_head": None, "action": "create", "controller": "learn", "reason": "no_candidate",
        "result_version": _key(piece), "source_root_ids": list(roots),
        "abstraction": {
            "status": "accepted", "planned_action": "create", "call_ordinal": 8,
            "prompt_sha256": _hash(prompt), "trim": "strip", "text_sha256": _hash(generated.text),
        },
    }
    assert result.step == expected_step
    assert parse_json(json_bytes(decision)) == {
        "kind": "np0_decision", "schema_version": "fcl.np0-decision/v1", "op": "feed_piece",
        "state_before": records.state_digest(state), "state_after": records.state_digest(result.state),
        "call_count": 2, "root_id": piece.root_id, "steps": [expected_step],
    }
    change = StateChange(size=records.state_size(result.state), made=result.made, trace=result.trace_summary)
    assert change.trace == {"action": "create", "reason": "no_candidate", "selected_head": None}


def test_read_only_adds_membership_and_never_generates() -> None:
    first, incoming = _piece("amber river"), _piece("amber river report")
    state = _seed(records.empty_state(), first)
    backend = _FixedBackend((0.0, 0.30))

    result = apply_lifecycle_step(state, incoming, backend)

    assert backend.generate_calls == []
    assert result.made == ()
    assert result.call_count == 2 and result.next_generation_index == 1
    assert result.state.schemas == state.schemas
    assert result.state.active_heads == state.active_heads
    assert result.state.memberships == {_key(first)["schema_id"]: (first.root_id, incoming.root_id)}
    assert result.step["selected_head"] == result.step["result_version"] == _key(first)
    assert result.step["source_root_ids"] == []
    assert result.step["abstraction"] == {"status": "not_needed", "planned_action": None}
    assert _episode(result.state, incoming).action == "read"


def _state_with_members() -> tuple[records.Np0State, SourcePiece, SourcePiece, SourcePiece]:
    first = _piece("amber river copper")
    earlier = _piece("amber river north")
    later = _piece("amber river south")
    schema_id = records.make_schema_id(first.root_id)
    state = records.apply_read(_seed(records.empty_state(), first), earlier, schema_id)
    state = records.apply_hold(state, _piece("!!!"))
    return records.apply_read(state, later, schema_id), first, earlier, later


def test_update_preserves_prior_version_and_uses_latest_members() -> None:
    state, first, earlier, later = _state_with_members()
    previous, = state.schemas
    piece = _piece("amber river copper revised")
    roots = (earlier.root_id, later.root_id, piece.root_id)
    backend = _FixedBackend((0.0, 0.08))

    result = apply_lifecycle_step(state, piece, backend)

    assert previous in result.state.schemas
    assert result.step["result_version"] == _key(first, 2)
    assert result.step["selected_head"] == _key(first)
    _, updated = result.state.schemas
    assert updated.parent == records.SchemaKey(previous.schema_id, 1)
    assert updated.conditions == ("amber", "river")
    assert updated.relations == roots and updated.exceptions == (piece.root_id,)
    assert updated.lexical_keys == ("amber", "copper", "north", "revised", "river", "south")
    assert result.state.active_heads == {previous.schema_id: 2}
    assert result.state.memberships[previous.schema_id] == state.memberships[previous.schema_id] + (piece.root_id,)
    assert result.step["source_root_ids"] == list(roots)
    assert updated.abstraction == result.made[0] and updated.abstraction.root_ids == roots
    assert backend.generate_calls == [(render_abstraction_prompt((earlier, later, piece)), 40, 0, False)]


def test_branch_preserves_parent_and_both_heads_remain_searchable() -> None:
    state, first, earlier, later = _state_with_members()
    parent, = state.schemas
    piece = _piece("amber river orchard")
    child_id = records.make_schema_id(piece.root_id)
    roots = (earlier.root_id, later.root_id, piece.root_id)
    backend = _FixedBackend((0.0, 0.08))

    result = apply_lifecycle_step(state, piece, backend)

    assert result.state.active_heads == {parent.schema_id: 1, child_id: 1}
    assert (result.step["action"], result.step["controller"], result.step["reason"]) == (
        "branch", "deep", "conditions_split",
    )
    assert parent in result.state.schemas
    assert result.state.memberships[parent.schema_id] == state.memberships[parent.schema_id]
    assert result.state.memberships[child_id] == (piece.root_id,)
    child = next(schema for schema in result.state.schemas if schema.schema_id == child_id)
    assert child.version == 1 and child.parent == records.SchemaKey(parent.schema_id, 1)
    assert result.step["selected_head"] == _key(first)
    assert result.step["result_version"] == _key(piece)
    assert result.step["source_root_ids"] == list(roots)
    assert child.abstraction == result.made[0] and child.abstraction.root_ids == roots
    assert backend.generate_calls == [(render_abstraction_prompt((earlier, later, piece)), 40, 0, False)]
    for text, schema_id in (("copper report", parent.schema_id), ("orchard report", child_id)):
        search = recognize(result.state, _piece(text), _FixedBackend((0.0, 0.10)))
        assert [candidate.schema.schema_id for candidate in search.candidates] == [schema_id]


def test_empty_conditions_choose_branch_even_when_lexical_keys_match() -> None:
    first, read, child = _piece("amber river"), _piece("maple ridge"), _piece("river orchard")
    parent_id = records.make_schema_id(first.root_id)
    state = records.apply_read(_seed(records.empty_state(), first), read, parent_id)
    roots = (first.root_id, read.root_id, child.root_id)
    state = records.apply_branch(state, child, parent_id, GeneratedText("Child note.", roots))
    child_id = records.make_schema_id(child.root_id)
    assert next(schema for schema in state.schemas if schema.schema_id == child_id).conditions == ()

    result = apply_lifecycle_step(state, _piece("maple ridge report"), _FixedBackend((0.0, 0.10)))

    assert result.step["selected_head"] == _key(child)
    assert (result.step["action"], result.step["reason"]) == ("branch", "conditions_split")


@pytest.mark.parametrize("excess", [0, 1], ids=["exact-window", "over-window"])
def test_abstraction_window_is_checked_before_generate(excess: int) -> None:
    first, piece = _piece("amber river"), _piece("amber river report")
    state = _seed(records.empty_state(), first)
    backend = _FixedBackend((0.0, 0.1), served_w=64, abstraction_tokens=24 + excess)
    prompt = render_abstraction_prompt((first, piece))

    result = apply_lifecycle_step(state, piece, backend)

    assert ("count", prompt) in backend.events
    assert result.step["source_root_ids"] == [first.root_id, piece.root_id]
    if excess:
        assert backend.generate_calls == []
        assert (result.step["action"], result.step["controller"], result.step["reason"]) == (
            "hold", "hold", "abstraction_window",
        )
        assert result.step["abstraction"] == {"status": "window", "planned_action": "update"}
        assert result.step["result_version"] is None
        assert result.made == ()
        assert (result.call_count, result.next_call_ordinal, result.next_generation_index) == (2, 3, 1)
        assert result.state.schemas == state.schemas
        assert result.state.memberships == state.memberships
        assert _episode(result.state, piece).schema_key is None
    else:
        assert backend.events[-2:] == [("count", prompt), ("generate", prompt)]
        assert result.step["abstraction"]["status"] == "accepted"


def test_blank_abstraction_never_publishes_and_advances_both_counters() -> None:
    state = records.empty_state()
    piece = _piece("amber river")
    backend = _FixedBackend(texts=(" \n\t ",))

    result = apply_lifecycle_step(state, piece, backend, start_call_ordinal=5, start_generation_index=9)

    assert len(backend.generate_calls) == 1
    assert result.made == ()
    assert (result.step["action"], result.step["controller"], result.step["reason"]) == (
        "hold", "hold", "abstraction_blank",
    )
    assert result.step["abstraction"] == {
        "status": "blank", "planned_action": "create", "call_ordinal": 6,
        "prompt_sha256": _hash(backend.generate_calls[0][0]),
    }
    assert (result.call_count, result.next_call_ordinal, result.next_generation_index) == (2, 7, 10)
    assert result.step["result_version"] is None
    assert not result.state.schemas and not result.state.active_heads and not result.state.memberships
    assert _episode(result.state, piece).schema_key is None


def test_replay_counts_blank_generations_and_preserves_raw_order() -> None:
    pieces = tuple(map(_piece, ("!!!", "cedar note", "amber river", "amber river report", "pear orchard")))
    backend = _FixedBackend((0.0, 0.0, 0.0, 0.25, 0.0), (" \t\n ", " First note. ", " Second note. "))

    result = replay_lifecycle(pieces, backend, start_call_ordinal=7, start_generation_index=5)

    assert [item.generation_index for item in result.made] == [6, 7]
    assert [item.text for item in result.made] == ["First note.", "Second note."]
    assert [step["action"] for step in result.steps] == ["hold", "hold", "create", "read", "create"]
    assert [step["root_id"] for step in result.steps] == [piece.root_id for piece in pieces]
    calls = []
    for step in result.steps:
        calls.extend((score["call_ordinal"], "loglik", score["prompt_sha256"]) for score in step["scores"])
        abstraction = step["abstraction"]
        if "call_ordinal" in abstraction:
            calls.append((abstraction["call_ordinal"], "generate", abstraction["prompt_sha256"]))
    assert calls == [
        (ordinal, kind, _hash(prompt))
        for ordinal, (kind, prompt, _) in enumerate(backend.raw_calls, start=7)
    ]
    assert (result.call_count, result.next_call_ordinal, result.next_generation_index) == (8, 15, 8)


@pytest.mark.parametrize("op", ["retract_source", "replace_source"])
def test_replay_decision_uses_remaining_order_and_state_digests(op: str) -> None:
    first, old, last = map(_piece, ("ochre hill", "cedar branch", "amber river"))
    replacement = _piece("elm leaf") if op == "replace_source" else None
    state = replay_lifecycle((first, old, last), _FixedBackend()).state
    remaining = (first, last) if replacement is None else (first, replacement, last)
    new_root = None if replacement is None else replacement.root_id
    result = replay_lifecycle(remaining, _FixedBackend())

    decision = build_replay_decision(op, state, result, old_root_id=old.root_id, new_root_id=new_root)

    fresh = records.empty_state()
    for piece in remaining:
        fresh = apply_lifecycle_step(fresh, piece, _FixedBackend()).state
    assert result.state.pieces == remaining and records.state_digest(result.state) == records.state_digest(fresh)
    assert parse_json(json_bytes(decision)) == {
        "kind": "np0_decision", "schema_version": "fcl.np0-decision/v1", "op": op,
        "state_before": records.state_digest(state), "state_after": records.state_digest(fresh),
        "call_count": 2 * len(remaining), "old_root_id": old.root_id, "new_root_id": new_root,
        "remaining_root_ids": [piece.root_id for piece in remaining], "steps": list(result.steps),
        "replay_policy": "same-config-greedy",
    }
    assert result.trace_summary == {
        "replay_policy": "same-config-greedy",
        "steps": [
            {"action": "create", "reason": "no_candidate", "selected_head": None} for _ in remaining
        ],
    }


def test_empty_replay_has_no_calls_or_versions() -> None:
    first = _piece("amber river")
    state = _seed(records.empty_state(), first)
    backend = _FixedBackend()

    result = replay_lifecycle((), backend, start_call_ordinal=4, start_generation_index=7)

    assert result.state == records.empty_state()
    assert result.steps == result.made == () and backend.raw_calls == []
    assert (result.call_count, result.next_call_ordinal, result.next_generation_index) == (0, 4, 7)
    decision = build_replay_decision("retract_source", state, result, old_root_id=first.root_id)
    assert decision["remaining_root_ids"] == decision["steps"] == [] and decision["new_root_id"] is None


@pytest.mark.parametrize("op", ["feed_piece", "retract_source", "replace_source"])
@pytest.mark.parametrize("failure_kind", ["budget", "backend"])
def test_operation_failure_does_not_publish(op: str, failure_kind: str) -> None:
    initial = records.empty_state()
    first = _piece("amber river")
    seed = apply_lifecycle_step(initial, first, _FixedBackend())
    live_state = seed.state
    queue = [build_feed_decision(initial, seed)]
    is_feed = op == "feed_piece"
    retained = (_piece("cedar branch"), _piece("ochre hill"))
    if not is_feed:
        for piece in retained:
            appended = apply_lifecycle_step(live_state, piece, _FixedBackend())
            queue.append(build_feed_decision(live_state, appended))
            live_state = appended.state
    before_state = records.serialize_state_files(live_state)
    before_queue = json_bytes(queue)

    rows: list[dict] = []
    clock = SegmentClock("lifecycle", clock_id="test-clock")
    clock.open("feed", "in")
    meter = MeterRecorder(clock, rows.append, MeterContext(context_limit=128), next_call_index=19)
    failure = (
        ContractError(BUDGET_EXCEEDED, "call limit reached")
        if failure_kind == "budget" else RuntimeError("backend failed")
    )
    call_kinds = ["loglik"] if is_feed else ["loglik", "generate"]
    if failure_kind == "budget":
        call_kinds.append("loglik")
    backend = _FixedBackend(
        meter=meter, fail_after=len(call_kinds), failure=failure,
    )
    incoming = _piece("amber river report")
    replacement = _piece("pine valley")

    caught = None
    try:
        if is_feed:
            result = apply_lifecycle_step(live_state, incoming, backend)
            decision = build_feed_decision(live_state, result)
        else:
            new_root = replacement.root_id if op == "replace_source" else None
            remaining = (replacement, *retained) if new_root is not None else retained
            result = replay_lifecycle(remaining, backend)
            decision = build_replay_decision(op, live_state, result, old_root_id=first.root_id, new_root_id=new_root)
        live_state = result.state
        queue.append(decision)
    except (ContractError, RuntimeError) as error:
        caught = error

    assert records.serialize_state_files(live_state) == before_state, "failed operation published state"
    assert json_bytes(queue) == before_queue, "failed operation published a decision"
    assert caught is failure
    assert [row["call_kind"] for row in rows] == [call[0] for call in backend.raw_calls] == call_kinds
    assert [row["call_index"] for row in rows] == list(range(19, 19 + len(call_kinds)))
    assert meter.next_call_index == 19 + len(call_kinds)


@pytest.mark.parametrize("offsets", [{"start_call_ordinal": True}, {"start_generation_index": 0}])
def test_invalid_offsets_are_rejected_before_calls(offsets: dict) -> None:
    backend = _FixedBackend()
    for run in (
        lambda: apply_lifecycle_step(records.empty_state(), _piece("!!!"), backend, **offsets),
        lambda: replay_lifecycle((), backend, **offsets),
    ):
        with pytest.raises(ContractError) as caught:
            run()
        assert caught.value.code == BAD_REQUEST
    assert backend.events == []

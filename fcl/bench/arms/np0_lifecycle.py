"""Per-piece schema decisions and atomic reconstruction of the np0 state."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass
from typing import Literal

from fcl.bench.arms import np0_records as records
from fcl.bench.arms.np0_recognition import (
    DECISION_SCHEMA_VERSION,
    RECOGNITION_GAP,
    RECOGNITION_HIGH,
    RECOGNITION_LOW,
    RecognitionResult,
    recognize,
)
from fcl.bench.arms.rag import build_context
from fcl.contracts.adapter import Backend, GeneratedText, SourcePiece
from fcl.contracts.canon import hash_obj, sha256_hex
from fcl.contracts.errors import BAD_REQUEST, ContractError

ABSTRACTION_MAX_NEW_TOKENS = 40
ABSTRACTION_PROMPT_TEMPLATE = (
    "Summarize the common pattern in the observations in one line.\n\n"
    "Observations:\n{context}\n\nSummary:"
)
ABSTRACTION_PROMPT_SHA256 = hash_obj(ABSTRACTION_PROMPT_TEMPLATE)
REPLAY_POLICY = "same-config-greedy"

_CONTROLLERS = {
    "create": "learn", "read": "fast", "update": "learn", "branch": "deep", "hold": "hold",
}


def _trace_summary(step: dict) -> dict:
    return {key: step[key] for key in ("action", "reason", "selected_head")}


@dataclass(frozen=True)
class LifecycleStepResult:
    """A single completed transition and the publications it prepares."""

    state: records.Np0State
    made: tuple[GeneratedText, ...]
    step: dict
    call_count: int
    next_call_ordinal: int
    next_generation_index: int

    @property
    def trace_summary(self) -> dict:
        return _trace_summary(self.step)


@dataclass(frozen=True)
class LifecycleReplayResult:
    """The complete reconstruction in source order, ready for the caller to adopt."""

    state: records.Np0State
    made: tuple[GeneratedText, ...]
    steps: tuple[dict, ...]
    call_count: int
    next_call_ordinal: int
    next_generation_index: int

    @property
    def trace_summary(self) -> dict:
        return {"replay_policy": REPLAY_POLICY, "steps": [_trace_summary(step) for step in self.steps]}


def render_abstraction_prompt(pieces: Iterable[SourcePiece]) -> str:
    """Render the fixed instruction with the ordered observations."""
    return ABSTRACTION_PROMPT_TEMPLATE.format(context=build_context(pieces))


def _select_action(recognition: RecognitionResult) -> tuple[str, str, records.SchemaKey | None]:
    if recognition.reason in ("empty_terms", "recognition_window"):
        return "hold", recognition.reason, None
    if recognition.status == "no_candidate":
        return "create", "no_candidate", None

    # Preserve lexical order for rounded ties. The lifecycle gap rounds the raw difference.
    ranked = sorted(
        zip(recognition.candidates, recognition.scores[1:], strict=True),
        key=lambda pair: -pair[1].comparison_score,
    )
    winner, best = ranked[0]
    best_cmp = best.comparison_score
    selected_head = winner.schema_key
    if len(ranked) > 1:
        second = ranked[1][1]
        gap = round(best.adjusted - second.adjusted, 6)
        if second.comparison_score >= RECOGNITION_LOW and gap < RECOGNITION_GAP:
            return "hold", "ambiguous", None
    if best_cmp < RECOGNITION_LOW:
        return "create", "below_low", selected_head
    if best_cmp >= RECOGNITION_HIGH:
        return "read", "read_fit", selected_head
    if winner.schema.conditions and recognition.terms.issuperset(winner.schema.conditions):
        return "update", "conditions_match", selected_head
    return "branch", "conditions_split", selected_head


def _abstraction_sources(
    state: records.Np0State, piece: SourcePiece, head: records.SchemaKey | None,
) -> tuple[SourcePiece, ...]:
    if head is None:
        return (piece,)
    root_ids = records.candidate_evidence_roots(state, head.schema_id, piece)
    by_root = {source.root_id: source for source in state.pieces}
    by_root[piece.root_id] = piece
    return tuple(by_root[root_id] for root_id in root_ids)


def _check_offsets(call_ordinal: int, generation_index: int) -> None:
    if type(call_ordinal) is not int or call_ordinal <= 0:
        raise ContractError(BAD_REQUEST, "lifecycle call ordinal must be a positive integer")
    if type(generation_index) is not int or generation_index <= 0:
        raise ContractError(BAD_REQUEST, "lifecycle generation index must be a positive integer")


def _apply_action(
    state: records.Np0State, piece: SourcePiece, action: str,
    selected_head: records.SchemaKey | None, made: tuple[GeneratedText, ...],
) -> records.Np0State:
    if action == "hold":
        return records.apply_hold(state, piece)
    if action == "create":
        return records.apply_create(state, piece, made[0])
    assert selected_head is not None
    if action == "read":
        return records.apply_read(state, piece, selected_head.schema_id)
    if action == "update":
        return records.apply_update(state, piece, selected_head.schema_id, made[0])
    return records.apply_branch(state, piece, selected_head.schema_id, made[0])


def apply_lifecycle_step(
    state: records.Np0State, piece: SourcePiece, backend: Backend, *,
    start_call_ordinal: int = 1, start_generation_index: int = 1,
) -> LifecycleStepResult:
    """Prepare a transition on immutable state and propagate backend failures."""
    _check_offsets(start_call_ordinal, start_generation_index)
    recognition = recognize(state, piece, backend, start_ordinal=start_call_ordinal)
    action, reason, selected_head = _select_action(recognition)
    next_call_ordinal = start_call_ordinal + len(recognition.scores)
    next_generation_index = start_generation_index
    source_root_ids: tuple[str, ...] = ()
    made: tuple[GeneratedText, ...] = ()
    abstraction: dict = {"status": "not_needed", "planned_action": None}

    if action in ("create", "update", "branch"):
        sources = _abstraction_sources(state, piece, None if action == "create" else selected_head)
        source_root_ids = tuple(source.root_id for source in sources)
        prompt = render_abstraction_prompt(sources)
        if backend.count_tokens(prompt) + ABSTRACTION_MAX_NEW_TOKENS > backend.spec.served_w:
            abstraction = {"status": "window", "planned_action": action}
            action, reason = "hold", "abstraction_window"
        else:
            generated = backend.generate(prompt, max_new_tokens=ABSTRACTION_MAX_NEW_TOKENS)
            call_ordinal = next_call_ordinal
            generation_index = next_generation_index
            next_call_ordinal += 1
            next_generation_index += 1
            text = generated.text.strip()
            abstraction = {
                "status": "blank", "planned_action": action, "call_ordinal": call_ordinal,
                "prompt_sha256": sha256_hex(prompt.encode("utf-8")),
            }
            if text:
                made = (GeneratedText(text, source_root_ids, generation_index=generation_index, trim="strip"),)
                abstraction.update(
                    status="accepted", trim=made[0].trim, text_sha256=sha256_hex(text.encode("utf-8")),
                )
            else:
                action, reason = "hold", "abstraction_blank"

    next_state = _apply_action(state, piece, action, selected_head, made)
    result_version = next(episode.schema_key for episode in next_state.episodes if episode.root_id == piece.root_id)
    step = {
        "root_id": piece.root_id,
        **recognition.to_step_fields(),
        "selected_head": asdict(selected_head) if selected_head is not None else None,
        "action": action,
        "controller": _CONTROLLERS[action],
        "reason": reason,
        "result_version": asdict(result_version) if result_version is not None else None,
        "source_root_ids": list(source_root_ids),
        "abstraction": abstraction,
    }
    return LifecycleStepResult(
        state=next_state,
        made=made,
        step=step,
        call_count=next_call_ordinal - start_call_ordinal,
        next_call_ordinal=next_call_ordinal,
        next_generation_index=next_generation_index,
    )


def replay_lifecycle(
    remaining: Iterable[SourcePiece], backend: Backend, *,
    start_call_ordinal: int = 1, start_generation_index: int = 1,
) -> LifecycleReplayResult:
    """Rebuild in source order from empty state and return only a complete replay."""
    _check_offsets(start_call_ordinal, start_generation_index)
    state = records.empty_state()
    made: list[GeneratedText] = []
    steps: list[dict] = []
    next_call_ordinal = start_call_ordinal
    next_generation_index = start_generation_index
    for piece in remaining:
        result = apply_lifecycle_step(
            state, piece, backend,
            start_call_ordinal=next_call_ordinal, start_generation_index=next_generation_index,
        )
        state = result.state
        made.extend(result.made)
        steps.append(result.step)
        next_call_ordinal = result.next_call_ordinal
        next_generation_index = result.next_generation_index
    return LifecycleReplayResult(
        state=state,
        made=tuple(made),
        steps=tuple(steps),
        call_count=next_call_ordinal - start_call_ordinal,
        next_call_ordinal=next_call_ordinal,
        next_generation_index=next_generation_index,
    )


def _decision_base(
    op: str, before: records.Np0State, result: LifecycleStepResult | LifecycleReplayResult,
) -> dict:
    return {
        "kind": "np0_decision",
        "schema_version": DECISION_SCHEMA_VERSION,
        "op": op,
        "state_before": records.state_digest(before),
        "state_after": records.state_digest(result.state),
        "call_count": result.call_count,
    }


def build_feed_decision(before: records.Np0State, result: LifecycleStepResult) -> dict:
    """Return the closed feed decision from a completed step."""
    return {
        **_decision_base("feed_piece", before, result),
        "root_id": result.step["root_id"],
        "steps": [result.step],
    }


def build_replay_decision(
    op: Literal["retract_source", "replace_source"],
    before: records.Np0State,
    result: LifecycleReplayResult,
    *,
    old_root_id: str,
    new_root_id: str | None = None,
) -> dict:
    """Return the closed source-change decision from a completed replay."""
    if op not in ("retract_source", "replace_source"):
        raise ContractError(BAD_REQUEST, "invalid lifecycle replay operation")
    if (op == "replace_source") != (new_root_id is not None):
        raise ContractError(BAD_REQUEST, "new root is required only for source replacement")
    return {
        **_decision_base(op, before, result),
        "old_root_id": old_root_id,
        "new_root_id": new_root_id,
        "remaining_root_ids": [piece.root_id for piece in result.state.pieces],
        "steps": list(result.steps),
        "replay_policy": REPLAY_POLICY,
    }

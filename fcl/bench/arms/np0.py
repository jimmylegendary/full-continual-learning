"""Read and maintain a lexical schema memory through the Transformer arm contract."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Literal

from fcl.bench.arms import np0_lifecycle as lifecycle
from fcl.bench.arms import np0_recognition as recognition
from fcl.bench.arms import np0_records as records
from fcl.bench.arms.rag import ARM_SETTINGS as RAG_SETTINGS
from fcl.bench.arms.rag import _tokens
from fcl.contracts.adapter import Answer, Backend, Capabilities, GeneratedText, SourcePiece, StateChange
from fcl.contracts.askback import render_askback
from fcl.contracts.canon import sha256_hex
from fcl.contracts.errors import UNSUPPORTED_OP, ContractError
from fcl.contracts.files import Question, question_request_sha256
from fcl.contracts.matching import extract_answer_line, is_hold, needs_retry, normalize
from fcl.contracts.prompt import render_retry

NAME = "np0"
CONTEXT_SCHEME = "lexical-schema-context-v1"
CONTEXT_FROM_RECORDS = True
CAPABILITIES = Capabilities(diff=True, reopen_feed=True)
ANSWER_RESERVE_TOKENS = 40
SUPPORTED_MODES = ("gen", "choice-gen")
ANSWER_HEAD_LIMIT = 2
ANSWER_CASE_LIMIT = 2
PIECES_FILE = "pieces.jsonl"
STATE_FILE = "np0.json"

_HEAD_ORDER = "overlap-desc-creation-position-asc-schema-id-asc"
_NAME_PATTERN = re.compile(r"[A-Z][a-z]{1,31}")
ARM_SETTINGS = {
    "state_schema_version": records.STATE_SCHEMA_VERSION,
    "decision_schema_version": recognition.DECISION_SCHEMA_VERSION,
    "normalizer": RAG_SETTINGS["normalizer"],
    "answer_head_limit": ANSWER_HEAD_LIMIT,
    "answer_case_limit_per_head": ANSWER_CASE_LIMIT,
    "answer_head_order": _HEAD_ORDER,
    "answer_case_order": "overlap-desc-stream-position-desc-root-id-asc",
    "answer_context_order": "observations-in-stream-order-then-abstractions-in-head-order",
    "answer_coverage_threshold": 0.5,
    "askback_name_pattern": _NAME_PATTERN.pattern,
    "recognition_shortlist_limit": recognition.RECOGNITION_SHORTLIST_LIMIT,
    "recognition_order": _HEAD_ORDER,
    "recognition_prompt_sha256": recognition.RECOGNITION_PROMPT_SHA256,
    "recognition_score": "(ll_sum - baseline_ll_sum) / n_tokens + crp_weight * log(member_count)",
    "recognition_crp_weight": recognition.CRP_WEIGHT,
    "recognition_high": recognition.RECOGNITION_HIGH,
    "recognition_low": recognition.RECOGNITION_LOW,
    "recognition_gap": recognition.RECOGNITION_GAP,
    "recognition_round_digits": 6,
    "abstraction_prompt_sha256": lifecycle.ABSTRACTION_PROMPT_SHA256,
    "abstraction_max_new_tokens": lifecycle.ABSTRACTION_MAX_NEW_TOKENS,
    "abstraction_source_limit": 3,
    "readout_modes": SUPPORTED_MODES,
    "replay_policy": lifecycle.REPLAY_POLICY,
}


def arm_settings(chat_template: bool) -> dict:
    """Combine the common Transformer settings with the schema policy."""
    from fcl.bench.arms.manifest import arm_settings as common_arm_settings

    return {**common_arm_settings(NAME, chat_template), **ARM_SETTINGS}


def build_context(parts: Sequence[SourcePiece | GeneratedText]) -> str:
    """Render each part with its provenance in the order supplied."""
    return "\n".join(f"[{part.origin}]\n{part.text}" for part in parts)


def _select_context(
    state: records.Np0State, terms: set[str],
) -> tuple[tuple[records.SchemaRecord, ...], tuple[SourcePiece, ...]]:
    if not terms:
        return (), ()

    positions = {piece.root_id: position for position, piece in enumerate(state.pieces)}
    schemas = records._schemas_by_key(state)
    matches = []
    for schema_id, version in state.active_heads.items():
        schema = schemas[records.SchemaKey(schema_id, version)]
        overlap = len(terms.intersection(schema.lexical_keys))
        if overlap:
            matches.append((overlap, schema))
    matches.sort(key=lambda match: (-match[0], positions[match[1].creation_root_id], match[1].schema_id))
    heads = tuple(schema for _, schema in matches[:ANSWER_HEAD_LIMIT])

    observed_roots = []
    for schema in heads:
        cases = []
        for root_id in state.memberships[schema.schema_id]:
            if root_id in positions:
                position = positions[root_id]
                overlap = len(terms.intersection(_tokens(state.pieces[position].text)))
                if overlap:
                    cases.append((-overlap, -position, root_id))
        observed_roots.extend(root_id for _, _, root_id in sorted(cases)[:ANSWER_CASE_LIMIT])

    observed = tuple(
        state.pieces[positions[root_id]]
        for root_id in sorted(set(observed_roots), key=positions.__getitem__)
    )
    return heads, observed


def _verified_name(raw: str, terms: set[str], observed: Sequence[SourcePiece]) -> str | None:
    candidate = extract_answer_line(raw).strip()
    if _NAME_PATTERN.fullmatch(candidate) is None or candidate.casefold() in terms:
        return None
    word = re.compile(rf"\b{re.escape(candidate)}\b")
    if any(word.search(piece.text) for piece in observed):
        return candidate
    return None


def _amounts(pieces: Sequence[SourcePiece]) -> dict[str, int]:
    return {"pieces": len(pieces), "bytes": sum(len(piece.text.encode("utf-8")) for piece in pieces)}


class Np0:
    """Session-owned arm state and pending decisions."""

    def __init__(self, backend: Backend, *, chat_template: bool):
        self._backend = backend
        self._chat_template = chat_template
        self.state = records.empty_state()
        self._opened: tuple[SourcePiece, ...] = ()
        self._records: list[dict] = []

    def capabilities(self) -> Capabilities:
        return CAPABILITIES

    def drain_records(self) -> list[dict]:
        found, self._records = self._records, []
        return found

    def _adopt(
        self, result: lifecycle.LifecycleStepResult | lifecycle.LifecycleReplayResult, decision: dict,
    ) -> StateChange:
        change = StateChange(records.state_size(result.state), result.trace_summary, made=result.made)
        self._records.append(decision)
        self.state = result.state
        return change

    def feed_piece(self, piece: SourcePiece) -> StateChange:
        before = self.state
        result = lifecycle.apply_lifecycle_step(before, piece, self._backend)
        return self._adopt(result, lifecycle.build_feed_decision(before, result))

    def end_feed(self) -> StateChange:
        return StateChange(records.state_size(self.state))

    def _replay(
        self, op: Literal["retract_source", "replace_source"], root_id: str,
        remaining: Sequence[SourcePiece], *, new_root_id: str | None = None,
    ) -> StateChange:
        before = self.state
        result = lifecycle.replay_lifecycle(remaining, self._backend)
        decision = lifecycle.build_replay_decision(
            op, before, result, old_root_id=root_id, new_root_id=new_root_id,
        )
        return self._adopt(result, decision)

    def retract_source(self, root_id: str, remaining: Sequence[SourcePiece]) -> StateChange:
        return self._replay("retract_source", root_id, remaining)

    def replace_source(
        self, root_id: str, replacement: SourcePiece, remaining: Sequence[SourcePiece],
    ) -> StateChange:
        return self._replay("replace_source", root_id, remaining, new_root_id=replacement.root_id)

    def state_digest(self) -> str:
        return records.state_digest(self.state)

    digest_state = state_digest

    def diff(self) -> dict:
        now = {piece.root_id: piece for piece in self.state.pieces}
        opened = {piece.root_id: piece for piece in self._opened}
        return {
            "added": _amounts([piece for root, piece in now.items() if root not in opened]),
            "removed": _amounts([piece for root, piece in opened.items() if root not in now]),
        }

    def save(self, directory: Path) -> None:
        pieces_bytes, state_bytes = records.serialize_state_files(self.state)
        (directory / PIECES_FILE).write_bytes(pieces_bytes)
        (directory / STATE_FILE).write_bytes(state_bytes)

    def restore(self, directory: Path) -> StateChange:
        state = records.deserialize_state_files(
            (directory / PIECES_FILE).read_bytes(), (directory / STATE_FILE).read_bytes(),
        )
        change = StateChange(records.state_size(state))
        self.state, self._opened = state, state.pieces
        return change

    def _window_overflow(self, prompt: str) -> dict | None:
        tokens_in = self._backend.count_tokens(prompt)
        window = self._backend.spec.served_w
        if tokens_in + ANSWER_RESERVE_TOKENS <= window:
            return None
        return {
            "reason": "context limit",
            "text_sha256": sha256_hex(prompt.encode("utf-8")),
            "tokens_in": tokens_in,
            "reserve_tokens": ANSWER_RESERVE_TOKENS,
            "served_w": window,
        }

    def _answer_with_retry(self, prompt: str, first: str) -> Answer:
        final, retries, trace = first, (), None
        if needs_retry(first):
            again = render_retry(prompt, first)
            if over := self._window_overflow(again):
                trace = {"retry_skipped": over}
            else:
                final = self._backend.generate(
                    again, max_new_tokens=ANSWER_RESERVE_TOKENS, retry_index=1,
                ).text
                retries = (final,)
        line = extract_answer_line(final)
        kind = "hold" if is_hold(line)[1] else "answer"
        return Answer(first, line if normalize(line) else None, kind, retry_texts=retries, trace=trace)

    def ask(self, question: Question, mode: str) -> Answer:
        if mode not in SUPPORTED_MODES:
            raise ContractError(UNSUPPORTED_OP, "np0 supports gen and choice-gen")

        from fcl.bench.arms.carry import request_parts

        before = self.state_digest()
        terms = set(_tokens(question.question))
        heads, observed = _select_context(self.state, terms)
        generated = tuple(head.abstraction for head in heads)
        context = (*observed, *generated)
        observed_terms = {term for piece in observed for term in _tokens(piece.text)}
        overlap = len(terms & observed_terms)
        coverage = overlap / len(terms) if terms else 0.0
        prompt = request_parts(NAME, context, question, mode, chat_template=self._chat_template)["prompt"]

        call_count = 0
        if over := self._window_overflow(prompt):
            route, reason = "unavailable", "answer_window"
            answer = Answer("", None, "unavailable", trace={"unavailable": over})
        else:
            first = self._backend.generate(prompt, max_new_tokens=ANSWER_RESERVE_TOKENS).text
            call_count = 1
            if terms and observed and 2 * overlap >= len(terms):
                route, reason = "answer", "coverage_met"
                answer = self._answer_with_retry(prompt, first)
                call_count += len(answer.retry_texts)
            else:
                name = _verified_name(first, terms, observed)
                if name is None:
                    kind, route, reason = "clean", "hold_clean", "no_verified_name"
                else:
                    kind, route, reason = "askback", "hold_askback", "verified_name"
                fields = {"kind": kind, "nearest_name": name, "value": None}
                rendered = render_askback(**fields)
                answer = Answer(rendered, rendered, "hold", ask_back_struct=fields)

        result = {"route": route, "reason": reason, "coverage": coverage}
        answer = replace(answer, context=context, trace={**(answer.trace or {}), "np0": result})
        self._records.append({
            "kind": "np0_decision",
            "schema_version": recognition.DECISION_SCHEMA_VERSION,
            "op": "ask",
            "state_before": before,
            "state_after": self.state_digest(),
            "call_count": call_count,
            "item_id": question.item_id,
            "mode": mode,
            "question_request_sha256": question_request_sha256(question, mode),
            "selected_versions": [{"schema_id": head.schema_id, "version": head.version} for head in heads],
            "observed_root_ids": [piece.root_id for piece in observed],
            "generated_refs": [
                {"text_sha256": sha256_hex(part.text.encode("utf-8")), "root_ids": list(part.root_ids)}
                for part in generated
            ],
            **result,
        })
        return answer

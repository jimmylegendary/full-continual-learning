"""Route generation questions through the schema store and the temporary fast slot."""

from __future__ import annotations

import math
from contextlib import nullcontext
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from fcl.contracts.adapter import Answer
from fcl.contracts.canon import sha256_hex
from fcl.contracts.errors import BAD_REQUEST, INTERNAL, UNSUPPORTED_OP, ContractError, FormatError
from fcl.contracts.files import Question
from fcl.contracts.matching import extract_answer_line, is_hold, needs_retry
from fcl.contracts.prompt import render_prompt, render_retry
from fcl.model.contracts.ask_reply import AskReply, check_reply
from fcl.model.switch.decision import CallSpan, SwitchBundle, attach_candidate_delta
from fcl.model.switch.experience import SwitchConfig as ExperienceSwitchConfig
from fcl.model.switch.experience import SwitchEngine as ExperienceSwitchEngine
from fcl.model.switch.signals import extract_question_signature, verify_store_binding

if TYPE_CHECKING:
    from fcl.runtime.backend.torch_backend import Generation

__all__ = ("SwitchBundle", "SwitchConfig", "SwitchEngine")

_ANSWER_RESERVE_TOKENS = 16


@dataclass(frozen=True, kw_only=True)
class SwitchConfig(ExperienceSwitchConfig):
    """Experience settings plus the independent question thresholds."""

    tau_f_q: float
    tau_a: float

    def __post_init__(self) -> None:
        super().__post_init__()
        for name in ("tau_f_q", "tau_a"):
            value = getattr(self, name)
            try:
                finite = type(value) in (int, float) and math.isfinite(value)
            except OverflowError:
                finite = False
            if not finite:
                raise FormatError(f"{name} must be finite")


@dataclass(frozen=True)
class _Attempt:
    record: dict
    raw_text: str
    answer_line: str
    confidence: float | None
    slot_id: str
    slot_version: int | None
    label: str | None
    retry_index: int


class SwitchEngine(ExperienceSwitchEngine):
    """Ask with an empty-slot signature and ordered candidate generations."""

    config: SwitchConfig

    def ask(
        self,
        question: Question,
        mode: str = "gen",
        *,
        tier: str | None = None,
        ask_index: int | None = None,
    ) -> Answer:
        """Return a generated answer or one of the checked hold forms."""
        if mode != "gen":
            raise ContractError(UNSUPPORTED_OP, "only generation questions are supported")
        if not isinstance(question, Question):
            raise ContractError(BAD_REQUEST, "question must be a Question")
        if question.options is not None:
            raise ContractError(BAD_REQUEST, "generation questions cannot have options")
        if ask_index is not None and (type(ask_index) is not int or ask_index < 1):
            raise FormatError("ask_index must be a positive integer")
        if tier is not None and (type(tier) is not str or not tier):
            raise FormatError("tier must be a nonempty string")
        question = Question.from_record(question.to_record(), "gen")

        store = self.bundle.store
        with self._lock, store._lock:
            verify_store_binding(store, self.config.signature, self.bundle.binding)
            segment = self.clock.current
            effective_tier = tier if tier is not None else getattr(segment, "tier", None)
            active_ask_index = self.meter.context.ask_index
            if (
                ask_index is not None and active_ask_index is not None
                and ask_index != active_ask_index
            ):
                raise FormatError("ask_index does not match the active meter context")
            effective_ask_index = (
                ask_index if ask_index is not None
                else active_ask_index if active_ask_index is not None
                else 1
            )
            if type(effective_ask_index) is not int or effective_ask_index < 1:
                raise FormatError("meter ask_index must be a positive integer")
            changes = {
                "item_or_piece_id": question.item_id,
                "context_limit": self.backend.spec.served_w,
                "ask_index": (
                    effective_ask_index
                    if getattr(segment, "name", None) == "task" and not self.meter.context.probe
                    else None
                ),
            }
            with self.meter.using(**changes):
                return self._ask(question, effective_tier, effective_ask_index)

    def _ask(self, question: Question, tier: str | None, ask_index: int | None) -> Answer:
        store = self.bundle.store
        prompt = render_prompt("", question.question)
        prompt_sha256 = sha256_hex(prompt.encode())
        stamp = self.clock.stamp()
        call_start = self.meter.next_call_index

        if self.backend.count_tokens(prompt) + _ANSWER_RESERVE_TOKENS > self.backend.spec.served_w:
            return self._finish(
                stamp,
                call_start,
                attempts=(),
                candidates=(),
                loads=(),
                confidence=None,
                reply=None,
                retry_skipped=False,
                unavailable={
                    "text_sha256": prompt_sha256,
                    "reserve_tokens": _ANSWER_RESERVE_TOKENS,
                },
                answer=Answer("", None, "unavailable"),
            )

        with self.meter.tagged(loop_count=0):
            key = extract_question_signature(self.backend, self.config.signature, question.question)
        raw_candidates = store.search_candidates(key, top_k=3)
        candidates = tuple((item_id, fit) for item_id, fit in raw_candidates)
        metas = tuple(store.get_meta(item_id) for item_id, _ in raw_candidates)
        meta_by_id = {meta.item_id: meta for meta in metas}
        rank_one = metas[0] if metas else None
        if not candidates:
            return self._finish_hold(
                stamp, call_start, attempts=(), candidates=(), loads=(), hold_attempt=None,
            )

        fit = candidates[0][1]
        if fit < self.config.tau_f_q:
            return self._finish_hold(
                stamp, call_start, attempts=(), candidates=candidates, loads=(), hold_attempt=None,
                fallback_meta=rank_one,
            )

        attempts: list[_Attempt] = []
        loads = []
        next_attempt_index = 1

        def run_generation(current_prompt: str, *, meta, retry_index: int) -> _Attempt:
            nonlocal next_attempt_index
            slot_id = "" if meta is None else meta.item_id
            slot_version = None if meta is None else meta.version
            attachment = (
                nullcontext(None)
                if meta is None
                else attach_candidate_delta(self.backend, store, slot_id, slot_version)
            )
            with attachment as load:
                if load is not None:
                    loads.append(load)
                start = self.meter.next_call_index
                tag = {"loop_count": 0}
                if load is not None:
                    tag["load_ms"] = load.load_ms
                with self.meter.tagged(**tag):
                    result = self.backend.generate(
                        current_prompt,
                        max_new_tokens=_ANSWER_RESERVE_TOKENS,
                        retry_index=retry_index,
                        token_logprobs=True,
                    )
                stop = self.meter.next_call_index
                confidence, logprobs = self._confidence(result)
                line = extract_answer_line(result.text)
                record = {
                    "tier": tier,
                    "item_id": question.item_id,
                    "ask_index": ask_index,
                    "attempt_index": next_attempt_index,
                    "retry_index": retry_index,
                    "slot_id_or_empty": slot_id,
                    "slot_version": slot_version,
                    "prompt_sha256": sha256_hex(current_prompt.encode()),
                    "raw_text": result.text,
                    "token_ids": tuple(result.token_ids),
                    "valid_logprobs": logprobs,
                    "selected_or_hold_reason": self._first_reason(result.text, confidence),
                    "call_index_start": start,
                    "call_index_stop": stop,
                }
                next_attempt_index += 1
                attempt = _Attempt(
                    record,
                    result.text,
                    line,
                    confidence,
                    slot_id,
                    slot_version,
                    self._valid_label(None if meta is None else meta.label),
                    retry_index,
                )
                attempts.append(attempt)
                return attempt

        top_meta = metas[0]
        if top_meta.lineage.consolidated_at is not None:
            first = run_generation(
                prompt,
                meta=None,
                retry_index=0,
            )
            if self._accepted(first):
                first.record["selected_or_hold_reason"] = "selected"
                return self._finish_answer(
                    stamp, call_start, attempts, candidates, loads, first,
                    first.raw_text, (), first.answer_line,
                )

        mounted_attempts: list[_Attempt] = []
        first_mounted = True
        for meta in metas:
            item_id = meta.item_id
            if (
                meta.lineage.consolidated_at is not None
                or meta.lineage.revoked
                or meta.lineage.replaced_by is not None
            ):
                continue
            current = run_generation(prompt, meta=meta, retry_index=0)
            mounted_attempts.append(current)
            if first_mounted and self._accepted(current):
                current.record["selected_or_hold_reason"] = "selected"
                return self._finish_answer(
                    stamp, call_start, attempts, candidates, loads, current,
                    current.raw_text, (), current.answer_line,
                )
            first_mounted = False

        selected = None
        for attempt in mounted_attempts:
            if self._accepted(attempt) and (
                selected is None
                or (
                    selected.confidence is not None
                    and attempt.confidence is not None
                    and attempt.confidence > selected.confidence
                )
            ):
                selected = attempt
        if selected is not None:
            for attempt in mounted_attempts:
                if self._accepted(attempt) and attempt is not selected:
                    attempt.record["selected_or_hold_reason"] = "eligible_not_selected"
            selected.record["selected_or_hold_reason"] = "selected"
            return self._finish_answer(
                stamp, call_start, attempts, candidates, loads, selected,
                selected.raw_text, (), selected.answer_line,
            )

        first_attempts = tuple(attempts)
        best_first = self._highest_confidence(first_attempts)
        retry_skipped = False
        hold_attempt = best_first

        if best_first is not None and needs_retry(best_first.raw_text):
            retry_prompt = render_retry(prompt, best_first.raw_text)
            if self.backend.count_tokens(retry_prompt) + _ANSWER_RESERVE_TOKENS > self.backend.spec.served_w:
                retry_skipped = True
                best_first.record["selected_or_hold_reason"] = "hold_retry_skipped"
            else:
                if best_first.slot_id:
                    retry_meta = meta_by_id[best_first.slot_id]
                    retried = run_generation(retry_prompt, meta=retry_meta, retry_index=1)
                else:
                    retried = run_generation(retry_prompt, meta=None, retry_index=1)
                if self._accepted(retried):
                    retried.record["selected_or_hold_reason"] = "selected_retry"
                    best_first.record["selected_or_hold_reason"] = "format_retry"
                    return self._finish_answer(
                        stamp, call_start, attempts, candidates, loads, retried,
                        best_first.raw_text, (retried.raw_text,), retried.answer_line,
                    )
                if retried.confidence is not None and not needs_retry(retried.raw_text):
                    hold_attempt = retried
                    retried.record["selected_or_hold_reason"] = "hold_decision"
                else:
                    best_first.record["selected_or_hold_reason"] = "hold_format"

        return self._finish_hold(
            stamp,
            call_start,
            attempts=tuple(attempts),
            candidates=candidates,
            loads=tuple(loads),
            hold_attempt=hold_attempt,
            fallback_meta=rank_one,
            retry_skipped=retry_skipped,
        )

    @staticmethod
    def _confidence(result: Generation) -> tuple[float | None, tuple[float, ...]]:
        values = result.token_logprobs
        if values is None:
            raise ContractError(INTERNAL, "generation did not return token log-probabilities")
        try:
            if any(
                type(value) not in (int, float) or not math.isfinite(value)
                for value in values
            ):
                raise ContractError(INTERNAL, "generation returned invalid token log-probabilities")
        except OverflowError as error:
            raise ContractError(INTERNAL, "generation returned invalid token log-probabilities") from error
        valid = tuple(float(value) for value in values)
        if not isinstance(result.text, str):
            raise ContractError(INTERNAL, "generation returned text that is not a string")
        if not valid or not result.text.strip():
            return None, valid
        try:
            confidence = math.fsum(valid) / len(valid)
        except OverflowError as error:
            raise ContractError(INTERNAL, "generation confidence overflowed") from error
        if not math.isfinite(confidence):
            raise ContractError(INTERNAL, "generation confidence is not finite")
        return confidence, valid

    @staticmethod
    def _first_reason(raw_text: str, confidence: float | None) -> str:
        if confidence is None:
            return "confidence_missing"
        line = extract_answer_line(raw_text)
        if needs_retry(raw_text):
            return "format_retry"
        if is_hold(line)[1]:
            return "model_hold"
        return "confidence_below_threshold"

    def _accepted(self, attempt: _Attempt) -> bool:
        return (
            attempt.confidence is not None
            and attempt.confidence >= self.config.tau_a
            and not needs_retry(attempt.raw_text)
            and not is_hold(attempt.answer_line)[1]
        )

    @staticmethod
    def _highest_confidence(attempts: tuple[_Attempt, ...]) -> _Attempt | None:
        best = None
        for attempt in attempts:
            if attempt.confidence is not None and (
                best is None or attempt.confidence > best.confidence
            ):
                best = attempt
        return best

    @staticmethod
    def _valid_label(label: str | None) -> str | None:
        if label is None:
            return None
        try:
            AskReply(nearest_name=label)
        except FormatError:
            return None
        return label

    @staticmethod
    def _validate_reply(reply: AskReply) -> None:
        fields = reply.answer_fields()
        if check_reply(fields["raw_text"], fields["ask_back_struct"]) != reply:
            raise ContractError(INTERNAL, "the public hold structure did not round-trip")
        if extract_answer_line(fields["raw_text"]) != fields["answer_line"]:
            raise ContractError(INTERNAL, "the public hold answer line did not round-trip")

    def _finish_answer(
        self,
        stamp,
        call_start: int,
        attempts: list[_Attempt],
        candidates: tuple[tuple[str, float], ...],
        loads,
        decision: _Attempt,
        raw_text: str,
        retry_texts: tuple[str, ...],
        answer_line: str,
    ) -> Answer:
        return self._finish(
            stamp,
            call_start,
            attempts=attempts,
            candidates=candidates,
            loads=loads,
            confidence=decision.confidence,
            reply=None,
            retry_skipped=False,
            answer=Answer(
                raw_text,
                answer_line,
                "answer",
                retry_texts=retry_texts,
            ),
        )

    def _finish_hold(
        self,
        stamp,
        call_start: int,
        *,
        attempts: tuple[_Attempt, ...] | list[_Attempt],
        candidates: tuple[tuple[str, float], ...],
        loads,
        hold_attempt: _Attempt | None,
        fallback_meta=None,
        retry_skipped: bool = False,
    ) -> Answer:
        reply = None
        if hold_attempt is not None and hold_attempt.slot_id and self._valid_attempt_value(hold_attempt):
            if hold_attempt.label is not None:
                try:
                    reply = AskReply(
                        nearest_name=hold_attempt.label,
                        value=hold_attempt.answer_line,
                    )
                except FormatError:
                    reply = None
        if reply is None:
            fallback_label = None if fallback_meta is None else self._valid_label(fallback_meta.label)
            reply = AskReply(nearest_name=fallback_label)
        self._validate_reply(reply)
        fields = reply.answer_fields()
        if hold_attempt is not None and hold_attempt.record["selected_or_hold_reason"] in {
            "confidence_missing", "confidence_below_threshold", "model_hold",
        }:
            hold_attempt.record["selected_or_hold_reason"] = "hold_decision"
        return self._finish(
            stamp,
            call_start,
            attempts=attempts,
            candidates=candidates,
            loads=loads,
            confidence=None if hold_attempt is None else hold_attempt.confidence,
            reply=fields["raw_text"],
            retry_skipped=retry_skipped,
            answer=Answer(
                fields["raw_text"],
                fields["answer_line"],
                fields["response_kind"],
                retry_texts=(),
                ask_back_struct=fields["ask_back_struct"],
            ),
        )

    @staticmethod
    def _valid_attempt_value(attempt: _Attempt) -> bool:
        return (
            bool(attempt.raw_text)
            and "\n" not in attempt.raw_text
            and "\r" not in attempt.raw_text
            and attempt.raw_text == attempt.answer_line
            and not needs_retry(attempt.raw_text)
            and not is_hold(attempt.answer_line)[1]
        )

    def _finish(
        self,
        stamp,
        call_start: int,
        *,
        attempts,
        candidates: tuple[tuple[str, float], ...],
        loads,
        confidence: float | None,
        reply: str | None,
        retry_skipped: bool,
        answer: Answer | None = None,
        unavailable: dict | None = None,
    ) -> Answer:
        call_stop = self.meter.next_call_index
        span = {
            "clock_id": stamp["clock_id"],
            "segment_seq": stamp["segment_seq"],
            "start": call_start,
            "stop": call_stop,
        }
        call_span = self._span_tflop(
            self._call_span(stamp, call_start, call_stop)
        )
        trace = {
            "attempts": tuple(attempt.record for attempt in attempts),
            "candidates": candidates,
            "confidence": confidence,
            "loads": tuple(
                {"item_id": load.item_id, "version": load.version, "load_ms": load.load_ms}
                for load in loads
            ),
            "loops": 0,
            "reply": reply,
            "call_span": span,
            "tflop": call_span,
            "retry_skipped": retry_skipped,
        }
        if unavailable is not None:
            trace["unavailable"] = unavailable
        if answer is None:
            raise ContractError(INTERNAL, "an answer result is required")
        return replace(answer, trace=trace)

    @staticmethod
    def _call_span(stamp, start: int, stop: int):
        return CallSpan(
            stamp["clock_id"],
            stamp["segment_seq"],
            "",
            0,
            start,
            stop,
            (),
        )

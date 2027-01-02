"""Apply staged decisions to the schema store and expose the measured transitions."""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Literal

from fcl.contracts import canon
from fcl.contracts.adapter import SourcePiece, StateChange, StateSize
from fcl.contracts.errors import INTERNAL, LEDGER_MISMATCH, ContractError, FormatError
from fcl.contracts.vocab import ITEM_ID_PATTERN
from fcl.model.fast.branch import BranchSpec, State, init_branch
from fcl.model.store import FirstWriteSpec, SchemaItemMeta, SlotLoadRecord, StoreMoveEvent, count_names
from fcl.model.switch import formation
from fcl.model.switch.decision import (
    _DecisionAttempt,
    CallObserver,
    CallSpan,
    CallStage,
    CandidateEvidence,
    DecisionResult,
    SwitchBundle,
    SwitchConfig as DecisionConfig,
    SwitchEngine as DecisionEngine,
    _q90,
    attach_candidate_delta,
)
from fcl.model.switch.reply import MAX_NEW_TOKENS, OpeningReply, checked_logprob_vector, opening_reply
from fcl.model.switch.signals import (
    PiecePart,
    _check_length,
    _model_layout,
    extract_baseline_signals,
    forward_token_losses,
    split_piece_parts,
    verify_store_binding,
)

if TYPE_CHECKING:
    from fcl.contracts.clock import SegmentClock
    from fcl.contracts.meter import MeterRecorder
    from fcl.model.contracts.judging import JudgeTrace
    from fcl.runtime.backend.torch_backend import TorchBackend


@dataclass(frozen=True, kw_only=True)
class SwitchConfig(DecisionConfig):
    probe_pairs: tuple[tuple[str, str], ...]
    probe_sha256: str
    k_w: int
    eta: float
    z_ref: float
    delta: float
    n_f: int = 10
    m: int = 3
    init_seed: int = 0

    def __post_init__(self) -> None:
        super().__post_init__()
        for name in ("k_w", "n_f", "m", "init_seed"):
            minimum = 0 if name == "init_seed" else 1
            value = getattr(self, name)
            if type(value) is not int or value < minimum:
                raise FormatError(f"{name} must be an integer of at least {minimum}")
        for name in ("eta", "z_ref", "delta"):
            value = getattr(self, name)
            try:
                finite = type(value) in (int, float) and math.isfinite(value)
            except OverflowError:
                finite = False
            if not finite or value < 0 or (value == 0 and name != "delta"):
                raise FormatError(f"{name} must be finite and {'nonnegative' if name == 'delta' else 'positive'}")


Disposition = Literal["assimilate", "accommodate", "form_pending", "form_commit"]
AnswerStatus = Literal["matched", "seed", "late", "unattributed"]
RowObserver = Callable[[], Sequence[Mapping]]


@dataclass(frozen=True)
class WriteOutcome:
    item_id: str | None
    version: int | None
    kept: bool
    steps: int
    source_root_ids: tuple[str, ...]


@dataclass(frozen=True)
class ExperienceStage:
    stage: str
    item_id: str | None
    start: int
    stop: int


@dataclass(frozen=True)
class ExperienceSpan:
    clock_id: str
    segment_seq: int
    root_id: str | None
    part: int | None
    start: int
    stop: int
    stages: tuple[CallStage | ExperienceStage, ...]


@dataclass(frozen=True)
class PartExperience:
    judge: JudgeTrace | None
    disposition: Disposition | None
    rolled_back: bool
    route_id: str | None
    store_step: int
    answer_status: AnswerStatus | None
    candidate_evidence: tuple[CandidateEvidence, ...]
    writes: tuple[WriteOutcome, ...]
    loads: tuple[SlotLoadRecord, ...]
    replies: tuple[OpeningReply, ...]
    store_moves: tuple[StoreMoveEvent, ...]
    call_span: ExperienceSpan
    tflop: float | None


@dataclass(frozen=True)
class _PiecePreflight:
    kind: str
    parts: tuple[PiecePart, ...]
    answer_token_ids: tuple[int, ...] | None = None

    @property
    def part_count(self) -> int:
        return 1 if self.kind == "user-answer" else len(self.parts)


@dataclass(frozen=True)
class _Completion:
    store_step: int
    buffer_id: str | None
    item_id: str | None = None
    version: int | None = None


@dataclass
class _Work:
    span: ExperienceSpan
    store_step: int
    decision: DecisionResult | None = None
    decision_attempt: _DecisionAttempt = field(default_factory=_DecisionAttempt)
    disposition: Disposition | None = None
    route_id: str | None = None
    buffer_id: str | None = None
    opened_buffer: bool = False
    rolled_back: bool = False
    answer_status: AnswerStatus | None = None
    stages: list[CallStage | ExperienceStage] = field(default_factory=list)
    writes: list[WriteOutcome] = field(default_factory=list)
    loads: list[SlotLoadRecord] = field(default_factory=list)
    replies: list[OpeningReply] = field(default_factory=list)
    store_moves: list[StoreMoveEvent] = field(default_factory=list)


class SwitchEngine(DecisionEngine):
    """Serialize experience calls and keep their publication and ledger evidence together."""

    config: SwitchConfig

    def __init__(
        self, backend: TorchBackend, config: SwitchConfig, bundle: SwitchBundle, *,
        meter: MeterRecorder, clock: SegmentClock, observe_calls: CallObserver,
        observe_rows: RowObserver,
    ) -> None:
        super().__init__(backend, config, bundle, meter=meter, clock=clock, observe_calls=observe_calls)
        self._probes = formation.prepare_probes(backend, config.probe_pairs, config.probe_sha256)
        self._observe_rows = observe_rows
        self._buffers: dict[str, formation.FormationBuffer] = {}
        self._closed_buffers: dict[str, str] = {}
        self._routes: dict[str, str] = {}
        self._completed: dict[tuple[str, int], _Completion] = {}
        self._pending_form_flush: dict[tuple[str, int], str] = {}
        self._next_buffer = 1
        self._next_item = 1
        self.last_change: StateChange | None = None

    @property
    def pending_buffers(self) -> tuple[formation.FormationBuffer, ...]:
        with self._lock:
            return tuple(self._buffers.values())

    def route_for(self, item_id: str) -> str:
        with self._lock:
            return self._routes.get(item_id, f"item-{item_id}")

    def _preflight_piece(self, piece: SourcePiece, buffer_id: str | None = None) -> _PiecePreflight:
        for value in (piece.piece_id, buffer_id):
            if value is not None and (type(value) is not str or not re.fullmatch(ITEM_ID_PATTERN, value)):
                raise FormatError("invalid piece or buffer ID")
        if piece.root_id in self.bundle.store.revoked_roots:
            raise FormatError("a revoked source cannot be observed")
        if piece.kind == "user-answer":
            if not isinstance(piece.text, str) or not piece.text.strip():
                raise FormatError("a user answer needs text")
            if canon.root_id(piece.piece_id, piece.text) != piece.root_id:
                raise FormatError("root_id must identify the user answer")
            token_ids = tuple(self.backend.encode(piece.text, template=True))
            _check_length(token_ids, self.backend.spec.served_w)
            return _PiecePreflight(piece.kind, (), token_ids)
        if buffer_id is not None:
            raise FormatError("a buffer ID can only accompany a user answer")
        return _PiecePreflight(
            piece.kind,
            tuple(split_piece_parts(piece, self.backend, self.backend.spec.served_w)),
        )

    def feed_piece(self, piece: SourcePiece, *, buffer_id: str | None = None) -> StateChange:
        """Accept an observation, preflight a whole document, or attribute a user answer."""
        with self._lock, self.bundle.store._lock:
            return self._feed_prepared_piece(piece, buffer_id, self._preflight_piece(piece, buffer_id))

    def _feed_prepared_piece(
        self, piece: SourcePiece, buffer_id: str | None, prepared: _PiecePreflight,
    ) -> StateChange:
        self.last_change = None
        with self._request(None if piece.kind == "user-answer" else piece.piece_id, piece.root_id) as works:
            if piece.kind == "user-answer":
                self._feed_answer(piece, buffer_id, works, prepared.answer_token_ids)
            else:
                parts = prepared.parts
                for part in parts:
                    if not self._resume_pending_flush(part, works) and (
                        part.root_id, part.part
                    ) not in self._completed:
                        with self._work(works, part) as work:
                            self._observe(part, work)
        assert self.last_change is not None
        return self.last_change

    def _resume_pending_flush(self, part: PiecePart, works: list[_Work]) -> bool:
        identity = (part.root_id, part.part)
        buffer_id = self._pending_form_flush.get(identity)
        if buffer_id is None:
            return False
        buffer = self._buffers.get(buffer_id)
        if buffer is None or identity not in self._completed:
            raise ContractError(INTERNAL, "an interrupted formation flush lost its pending buffer")
        with self._work(works, part) as work:
            work.buffer_id, work.route_id = buffer.buffer_id, buffer.route_id
            work.disposition = "form_pending"
            with self.meter.tagged(case="form", loop_count=0, depth=0):
                self._flush(buffer, work)
            if work.disposition != "form_commit":
                raise ContractError(INTERNAL, f"formation buffer {buffer.buffer_id} remains pending")
        return True

    def end_feed(self) -> StateChange:
        """Flush in opening order, leaving every unpublished buffer available for retry."""
        with self._lock, self.bundle.store._lock:
            with self._request(None, None) as works:
                for buffer in self.pending_buffers:
                    with self._work(works) as work:
                        with self.meter.tagged(case="form", loop_count=0, depth=0):
                            self._flush(buffer, work)
                        if work.disposition != "form_commit":
                            raise ContractError(INTERNAL, f"formation buffer {buffer.buffer_id} remains pending")
            assert self.last_change is not None
            return self.last_change

    @contextmanager
    def _request(self, piece_id: str | None, root_id: str | None) -> Iterator[list[_Work]]:
        store = self.bundle.store
        verify_store_binding(store, self.config.signature, self.bundle.binding)
        works: list[_Work] = []
        try:
            yield works
        except BaseException as error:
            try:
                self.last_change = self._change(piece_id, root_id, works)
            except Exception as trace_error:
                error.add_note(f"could not assemble experience evidence: {trace_error}")
            raise
        else:
            self.last_change = self._change(piece_id, root_id, works)

    @contextmanager
    def _work(self, works: list[_Work], part: PiecePart | None = None) -> Iterator[_Work]:
        stamp = self.clock.stamp()
        start = self.meter.next_call_index
        span = ExperienceSpan(
            stamp["clock_id"], stamp["segment_seq"], part.root_id if part else None,
            part.part if part else None, start, start, (),
        )
        work = _Work(span, self.bundle.store.current_step)
        works.append(work)
        try:
            yield work
        finally:
            work.span = replace(work.span, stop=self.meter.next_call_index, stages=tuple(work.stages))

    @contextmanager
    def _stage(self, work: _Work, stage: str, item_id: str | None = None) -> Iterator[None]:
        start = self.meter.next_call_index
        try:
            yield
        finally:
            stop = self.meter.next_call_index
            if stop != start:
                work.stages.append(ExperienceStage(stage, item_id, start, stop))

    def _change(self, piece_id: str | None, root_id: str | None, works: Sequence[_Work]) -> StateChange:
        parts = []
        for work in works:
            span = work.span
            tflop = self._span_tflop(CallSpan(
                span.clock_id, span.segment_seq, span.root_id or "", span.part or 0, span.start, span.stop, (),
            ))
            decision = work.decision
            judge = None
            if decision is not None and (decision.case != "form" or work.buffer_id is not None):
                judge = replace(decision, tflop=tflop).to_judge_trace(
                    buffer_id=work.buffer_id, opened_buffer=work.opened_buffer,
                )
            parts.append(PartExperience(
                judge, work.disposition, work.rolled_back, work.route_id, work.store_step,
                work.answer_status, () if decision is None else decision.candidate_evidence,
                tuple(work.writes), tuple(work.loads), tuple(work.replies), tuple(work.store_moves), span, tflop,
            ))
        sizes = self.bundle.store.store_bytes_by_layer()
        last = parts[-1] if parts else None
        trace = {
            "piece_id": piece_id, "root_id": root_id, "parts": tuple(parts),
            "judged": tuple(part.judge for part in parts if part.judge is not None),
            "disposition": None if last is None else last.disposition,
            "route_id": None if last is None else last.route_id,
            "answer_status": None if last is None else last.answer_status,
            "rolled_back": any(part.rolled_back for part in parts),
            "call_span": tuple(part.call_span for part in parts),
            "tflop": None if any(part.tflop is None for part in parts) else math.fsum(part.tflop for part in parts),
        }
        for name in ("writes", "loads", "replies", "store_moves"):
            trace[name] = tuple(row for part in parts for row in getattr(part, name))
        return StateChange(
            StateSize(state_bytes=sum(sizes.values()), index_items=self.bundle.store.item_count, store_bytes=sizes),
            trace,
        )

    def _complete(self, work: _Work, meta: SchemaItemMeta | None = None) -> None:
        if work.span.root_id is not None:
            self._completed[(work.span.root_id, work.span.part)] = _Completion(
                work.store_step, work.buffer_id, None if meta is None else meta.item_id,
                None if meta is None else meta.version,
            )

    def _refresh_store_binding(self) -> None:
        self.bundle = replace(
            self.bundle,
            binding=replace(
                self.bundle.binding,
                store_digest_sha256=canon.hash_obj(self.bundle.store.digest_part()),
            ),
        )

    def _advance_observation_clock(self, step: int) -> None:
        # The request holds the store lock when advancing its observation clock.
        store = self.bundle.store
        store._current_step = store._validated_step(step)

    def _new_buffer(self) -> formation.FormationBuffer:
        number = self._next_buffer
        return formation.FormationBuffer(f"buffer-{number}", f"route-{number}")

    def _new_item_id(self) -> str:
        number = self._next_item
        while True:
            item_id = f"schema-{number}"
            if not self.bundle.store.has_item(item_id):
                return item_id
            number += 1

    def _advance_item_counter(self, item_id: str) -> None:
        match = re.fullmatch(r"schema-([1-9][0-9]*)", item_id)
        if match is not None:
            self._next_item = max(self._next_item, int(match.group(1)) + 1)

    def _observe(self, part: PiecePart, work: _Work) -> None:
        store = self.bundle.store
        try:
            decision = self._decide_with_attempt(part, work.decision_attempt)
        finally:
            work.loads.extend(work.decision_attempt.loads)
            work.stages.extend(work.decision_attempt.stages)
        work.decision = decision
        work.store_step += 1
        selected_id = decision.selected_item_id
        if decision.disposition == "form":
            self._observe_formation(part, decision, selected_id, work)
            return
        assert selected_id is not None
        work.route_id = self.route_for(selected_id)
        if decision.disposition == "assimilate":
            work.disposition = "assimilate"
            used = store.record_assimilation_use(selected_id, step=work.store_step)
            self._complete(work, used)
            return
        work.disposition = "accommodate"
        with self.meter.tagged(case=decision.case, loop_count=0, depth=0):
            self._accommodate(part, decision, selected_id, work)

    def _observe_formation(
        self, part: PiecePart, decision: DecisionResult, selected_id: str | None, work: _Work,
    ) -> None:
        buffer = formation.best_buffer(self.pending_buffers, decision.baseline.key, self.config.tau_f)
        opened = buffer is None
        if opened:
            buffer = self._new_buffer()
        assert buffer is not None
        with self.meter.tagged(case=decision.case, loop_count=0, depth=0):
            if opened:
                work.replies.append(self._opening(part.text, decision, selected_id, work))
            member = formation.FormationMember.from_signals(part, decision.baseline)
            buffer = buffer.append(member)
            self._buffers[buffer.buffer_id] = buffer
            if opened:
                self._next_buffer += 1
            work.opened_buffer = opened
            work.buffer_id, work.route_id = buffer.buffer_id, buffer.route_id
            work.disposition = "form_pending"
            self._advance_observation_clock(work.store_step)
            self._complete(work)
            if buffer.observed_count >= self.config.m:
                identity = (part.root_id, part.part)
                try:
                    self._flush(buffer, work)
                except BaseException:
                    if buffer.buffer_id in self._buffers:
                        self._pending_form_flush[identity] = buffer.buffer_id
                    raise
                else:
                    self._pending_form_flush.pop(identity, None)

    def _opening(
        self, text: str, decision: DecisionResult, selected_id: str | None, work: _Work,
    ) -> OpeningReply:
        label, generate = None, None
        store, backend = self.bundle.store, self.backend
        if selected_id is not None:
            meta = store.get_meta(selected_id)
            label = meta.label
            candidate = next(evidence for evidence in decision.candidate_evidence if evidence.item_id == selected_id)

            def estimate(prompt: str) -> str:
                with attach_candidate_delta(backend, store, selected_id, candidate.version) as load:
                    work.loads.append(load)
                    with self.meter.tagged(load_ms=load.load_ms):
                        result = backend.generate(prompt, max_new_tokens=MAX_NEW_TOKENS, token_logprobs=True)
                logprobs = checked_logprob_vector(result)
                if not logprobs or not 0 < len(result.token_ids) <= MAX_NEW_TOKENS:
                    return ""
                return result.text

            if not candidate.consolidated:
                generate = estimate
        with self._stage(work, "opening", selected_id):
            return opening_reply(
                text, label, count_tokens=backend.count_tokens, served_w=backend.spec.served_w, generate=generate,
            )

    def _feed_answer(
        self, piece: SourcePiece, buffer_id: str | None, works: list[_Work],
        token_ids: tuple[int, ...] | None,
    ) -> None:
        if token_ids is None:
            raise ContractError(INTERNAL, "a user answer is missing its preflight token IDs")
        if (piece.root_id, 1) in self._completed:
            return
        part = PiecePart(None, piece.root_id, 1, piece.text, token_ids)
        with self._work(works, part) as work:
            buffer, late, seeded = self._answer_target(piece.text, buffer_id)
            if late is not None:
                work.answer_status, work.route_id = "late", self.route_for(late)
                self._complete(work, self.bundle.store.get_meta(late))
                return
            if buffer is None and not seeded:
                work.answer_status = "unattributed"
                work.disposition = "form_pending"
                return
            if seeded:
                buffer = self._new_buffer()
            assert buffer is not None
            work.answer_status = "seed" if seeded else "matched"
            with self.meter.tagged(case="form", loop_count=0, depth=0):
                with self._stage(work, "answer"):
                    signals = extract_baseline_signals(self.backend, self.config.signature, token_ids)
                member = formation.FormationMember.from_signals(part, signals, is_answer=True)
                buffer = buffer.append(member)
                self._buffers[buffer.buffer_id] = buffer
                if seeded:
                    self._next_buffer += 1
                work.buffer_id, work.route_id = buffer.buffer_id, buffer.route_id
                self._complete(work)
                self._flush(buffer, work)

    def _answer_target(
        self, text: str, buffer_id: str | None,
    ) -> tuple[formation.FormationBuffer | None, str | None, bool]:
        if buffer_id is not None:
            late = self._closed_buffers.get(buffer_id)
            if late is not None and self.bundle.store.get_meta(late).lineage.revoked:
                late = None
            return self._buffers.get(buffer_id), late, False

        names = formation.normalized_names(count_names(text))
        pending = [
            buffer for buffer in self._buffers.values()
            if names & formation.normalized_names(buffer.name_counts())
        ]
        recent = [
            meta.item_id for meta in self.bundle.store.metas()
            if meta.lineage.origin in ("formation", "script_reply") and not meta.lineage.revoked
            and names & formation.normalized_names(meta.name_counts)
        ]
        matches = len(pending) + len(recent)
        if matches == 1:
            return (pending[0], None, False) if pending else (None, recent[0], False)
        return None, None, matches == 0 and not self._buffers and bool(names)

    def _train_and_check(
        self, state: State, batches: Sequence[tuple[int, ...]], *, steps: int, eta: float,
        work: _Work, target_id: str | None,
    ) -> tuple[formation.TrainingResult, bool]:
        backend = self.backend
        with self._stage(work, "probe_before", target_id), formation.attach_working_branch(backend, state):
            before = formation.probe_nll(backend, self._probes)
        with self._stage(work, "train", target_id):
            trained = formation.train_branch(
                backend, self.meter, state, batches, steps=steps, eta=eta, init_seed=self.config.init_seed,
            )
        if trained.diverged:
            return trained, False
        with self._stage(work, "probe_after", target_id), formation.attach_working_branch(backend, trained.branch):
            after = formation.probe_nll(backend, self._probes)
        increase = after - before
        return trained, math.isfinite(increase) and increase <= self.config.delta

    def _evidence_after(
        self, branch: State, batches: Sequence[tuple[int, ...]], work: _Work, target_id: str | None,
    ) -> tuple[float, ...]:
        with self._stage(work, "measure_after", target_id), formation.attach_working_branch(self.backend, branch):
            return tuple(_q90(forward_token_losses(self.backend, tokens)) for tokens in batches)

    def _accommodate(self, part: PiecePart, decision: DecisionResult, item_id: str, work: _Work) -> None:
        store, config = self.bundle.store, self.config
        old = store.get_meta(item_id)
        child = decision.disposition == "accommodate_child"
        if child:
            _, matrices = _model_layout(self.backend._model)
            state = init_branch(BranchSpec(), matrices, config.init_seed)
        else:
            state = store.load_branch_copy(item_id)
        assert decision.surprise is not None
        scale = min(1.0, max(0.25, decision.surprise / config.z_ref))
        batches = (decision.baseline.token_ids,)
        trained, accepted = self._train_and_check(
            state, batches, steps=config.k_w, eta=config.eta * scale, work=work,
            target_id=None if child else item_id,
        )
        if trained.diverged and trained.steps == 0:
            work.rolled_back = True
            raise ContractError(INTERNAL, "accommodation diverged before an optimizer update")
        if not accepted:
            work.rolled_back = True
            roots = set(old.lineage.source_root_ids)
            if child:
                roots.add(part.root_id)
            if trained.steps:
                work.writes.append(WriteOutcome(
                    None if child else item_id, None if child else old.version, False, trained.steps,
                    tuple(sorted(roots - store.revoked_roots)),
                ))
            self._advance_observation_clock(work.store_step)
            self._complete(work, None if child else old)
            return

        (surprise,) = self._evidence_after(trained.branch, batches, work, None if child else item_id)
        update = FirstWriteSpec(
            new_branch=trained.branch, piece_key=decision.baseline.key, residual_surprise=surprise,
            piece_names=dict(count_names(part.text)), source_root_id=part.root_id,
        )
        if child:
            meta, _ = store.spawn_child(
                item_id, child_id=self._new_item_id(), matrices=matrices, init_seed=config.init_seed,
                step=work.store_step, first_write=update, apply_ld7=False,
            )
            assert work.route_id is not None
            parent = store.get_meta(item_id)
            if parent.version != old.version or parent.content_sha256 != old.content_sha256:
                raise ContractError(LEDGER_MISMATCH, "child publication changed its parent's content")
            if meta != store.get_meta(meta.item_id):
                raise ContractError(LEDGER_MISMATCH, "child publication did not return the stored item")
            self._advance_item_counter(meta.item_id)
            self._refresh_store_binding()
            self._routes[meta.item_id] = work.route_id
            self._complete(work, meta)
        else:
            meta, _ = store.commit_update(
                item_id, new_branch=update.new_branch, piece_key=update.piece_key,
                residual_surprise=update.residual_surprise, piece_names=update.piece_names,
                source_root_id=update.source_root_id, step=work.store_step, apply_ld7=False,
            )
            if meta != store.get_meta(item_id):
                raise ContractError(LEDGER_MISMATCH, "update publication did not return the stored item")
            self._refresh_store_binding()
            self._complete(work, meta)
        self._kept(work, meta, trained.steps)
        self._apply_policy(work)

    def _flush(self, buffer: formation.FormationBuffer, work: _Work) -> None:
        work.buffer_id, work.route_id = buffer.buffer_id, buffer.route_id
        work.disposition = "form_pending"
        key = buffer.mean_direction()
        if key is None:
            work.rolled_back = True
            return
        store, config = self.bundle.store, self.config
        roots = buffer.source_roots(store.revoked_roots)
        if any(member.root_id in store.revoked_roots for member in buffer.members):
            raise FormatError("a formation buffer includes a revoked source")
        _, matrices = _model_layout(self.backend._model)
        state = init_branch(BranchSpec(), matrices, config.init_seed)
        batches = tuple(member.token_ids for member in buffer.members)
        trained, accepted = self._train_and_check(
            state, batches, steps=config.n_f, eta=config.eta, work=work, target_id=None,
        )
        if not accepted:
            work.rolled_back = True
            if trained.steps:
                work.writes.append(WriteOutcome(None, None, False, trained.steps, roots))
            return
        surprises = self._evidence_after(trained.branch, batches, work, None)
        item = buffer.make_item(
            self._new_item_id(), key, trained.branch, surprises,
            step=work.store_step, source_root_ids=roots,
        )
        meta, _ = store.add_item(item, step=work.store_step, apply_ld7=False)
        if meta != store.get_meta(item.item_id):
            raise ContractError(LEDGER_MISMATCH, "formation publication did not return the stored item")
        self._advance_item_counter(meta.item_id)
        self._refresh_store_binding()
        del self._buffers[buffer.buffer_id]
        self._closed_buffers[buffer.buffer_id] = meta.item_id
        self._routes[meta.item_id] = buffer.route_id
        for member in buffer.members:
            identity = (member.root_id, member.part)
            self._completed[identity] = replace(self._completed[identity], item_id=meta.item_id, version=meta.version)
            self._pending_form_flush.pop(identity, None)
        work.disposition = "form_commit"
        self._kept(work, meta, trained.steps)
        self._apply_policy(work)

    def _kept(self, work: _Work, meta: SchemaItemMeta, steps: int) -> None:
        work.writes.append(WriteOutcome(meta.item_id, meta.version, True, steps, meta.lineage.source_root_ids))

    def _apply_policy(self, work: _Work) -> None:
        store = self.bundle.store
        row_start = len(self._observe_rows())
        chain_start = len(store.chain)
        try:
            expected = store.apply_policy(work.store_step, meter=self.meter)
        except BaseException as error:
            try:
                work.store_moves.extend(self._policy_moves(chain_start, row_start, work))
            except Exception as trace_error:
                error.add_note(f"could not reconcile completed store moves: {trace_error}")
            raise
        moves = self._policy_moves(chain_start, row_start, work)
        work.store_moves.extend(moves)
        if tuple(moves) != expected:
            raise ContractError(LEDGER_MISMATCH, "store policy moves differ from the chain and meter")

    def _policy_moves(self, chain_start: int, row_start: int, work: _Work) -> list[StoreMoveEvent]:
        entries = [entry for entry in self.bundle.store.chain[chain_start:] if entry.event == "move"]
        rows = [row for row in self._observe_rows()[row_start:] if row["row_type"] == "store"]
        moves = []
        for entry, row in zip(entries, rows):
            if (entry.before_layer, entry.after_layer, work.span.clock_id, work.span.segment_seq) != (
                row["source"], row["target"], row["clock_id"], row["segment_seq"],
            ):
                break
            assert entry.item_id is not None and entry.after_version is not None and entry.after_content_sha256 is not None
            moves.append(StoreMoveEvent(
                entry.item_id, entry.after_version, entry.after_content_sha256,
                row["source"], row["target"], row["moved_bytes"], row["wall_ms"],
            ))
        return moves

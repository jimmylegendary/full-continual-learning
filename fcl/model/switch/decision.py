"""Read-only, staged schema selection using measured token losses.

The experience API takes a SourcePiece through feed_piece and returns a
StateChange. end_feed returns a StateChange for pending work. Both carry their
actual loads, writes, and store moves in the trace. The experience outcome maps
child selection to accommodate and formation to form_pending or form_commit.
A separate rolled_back flag records a refused write.

The question API takes a Question through ask and returns an Answer with the
ordered generation attempts in its trace. The public trace API publishes bundles
with save_bundle(directory), which returns a Path, and restores them with
load_bundle(...), which returns a verified SwitchEngine. Operation failures use
ContractError.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from threading import RLock
from typing import TYPE_CHECKING, Literal

import torch

from fcl.contracts.adapter import LowRankDelta
from fcl.contracts.errors import LEDGER_MISMATCH, ContractError, FormatError
from fcl.model.contracts.judging import Candidate, JudgeTrace
from fcl.model.fast.branch import RANK
from fcl.model.store import SchemaStore, SlotLoadRecord
from fcl.model.switch.signals import (
    BaselineSignals,
    PiecePart,
    SignatureBinding,
    SignatureConfig,
    _check_empty_fast_slot,
    _model_layout,
    extract_baseline_signals,
    forward_token_losses,
    verify_store_binding,
)

if TYPE_CHECKING:
    from fcl.contracts.clock import SegmentClock
    from fcl.contracts.meter import MeterRecorder
    from fcl.model.store import SchemaStats
    from fcl.runtime.backend.torch_backend import TorchBackend

Disposition = Literal["assimilate", "accommodate", "accommodate_child", "form"]
MeasurementStage = Literal["baseline", "early", "late"]
CallObserver = Callable[[int, int], Sequence[Mapping]]


@dataclass(frozen=True, kw_only=True)
class SwitchConfig:
    signature: SignatureConfig
    tau_f: float
    tau_g: float
    tau_z: float
    default_mean: float
    default_std: float

    def __post_init__(self) -> None:
        for name in ("tau_f", "tau_g", "tau_z", "default_mean", "default_std"):
            value = getattr(self, name)
            try:
                valid = type(value) in (int, float) and math.isfinite(value)
            except OverflowError:
                valid = False
            if not valid:
                raise FormatError(f"{name} must be finite")
        if self.default_std < 0:
            raise FormatError("default_std must be nonnegative")


@dataclass(frozen=True)
class SwitchBundle:
    store: SchemaStore
    binding: SignatureBinding | None = None


@dataclass(frozen=True)
class CandidateEvidence:
    item_id: str
    version: int
    fit: float
    consolidated: bool
    gain: float | None = None
    surprise: float | None = None
    stage: MeasurementStage | Literal["unverified"] = "unverified"


@dataclass(frozen=True)
class CallStage:
    stage: MeasurementStage
    item_id: str | None
    start: int
    stop: int


@dataclass
class _DecisionAttempt:
    stages: list[CallStage] = field(default_factory=list)
    loads: list[SlotLoadRecord] = field(default_factory=list)


@dataclass(frozen=True)
class CallSpan:
    """Half-open call-index ranges on one clock and segment."""

    clock_id: str
    segment_seq: int
    root_id: str
    part: int
    start: int
    stop: int
    stages: tuple[CallStage, ...]


@dataclass(frozen=True)
class DecisionResult:
    """Measured candidate evidence and the final route for one piece part.

    ``loaded_item_id`` names the mounted candidate adopted by an assimilation or
    accommodation decision. ``loads`` records every candidate mount made while
    deciding, including validation mounts that were detached and not selected.
    Formation leaves ``loaded_item_id`` empty, and a consolidated baseline
    shortcut can select a candidate without mounting its branch.
    """

    piece_id: str | None
    root_id: str
    part: int
    case: str
    fit: float | None
    gain: float | None
    surprise: float | None
    candidates: tuple[Candidate, ...]
    margin: float | None
    loaded_item_id: str | None
    thresholds_version: str
    tflop: float | None
    disposition: Disposition
    selected_item_id: str | None
    candidate_evidence: tuple[CandidateEvidence, ...]
    loads: tuple[SlotLoadRecord, ...]
    call_span: CallSpan
    baseline: BaselineSignals

    def to_judge_trace(
        self, *, buffer_id: str | None = None, opened_buffer: bool = False,
    ) -> JudgeTrace:
        """Project the decision with the buffer chosen by the experience handler."""
        return JudgeTrace(
            piece_id=self.piece_id,
            root_id=self.root_id,
            part=self.part,
            case=self.case,
            fit=self.fit,
            gain=self.gain,
            surprise=self.surprise,
            candidates=self.candidates,
            margin=self.margin,
            loaded_item_id=self.loaded_item_id,
            buffer_id=buffer_id,
            opened_buffer=opened_buffer,
            thresholds_version=self.thresholds_version,
            tflop=self.tflop,
        )


@contextmanager
def attach_candidate_delta(
    backend: TorchBackend, store: SchemaStore, item_id: str, version: int,
) -> Iterator[SlotLoadRecord]:
    """Temporarily install an eligible, verified branch through the backend."""
    start = time.perf_counter()
    with store._lock:
        store.verify_chain()
        meta = store.get_meta(item_id)
        if type(version) is not int or meta.version != version:
            raise FormatError("candidate version changed before loading")
        lineage = meta.lineage
        if lineage.consolidated_at is not None or lineage.revoked or lineage.replaced_by is not None:
            raise FormatError("candidate is ineligible for the fast slot")
        state = store.load_branch_copy(item_id)
        _, matrices = _model_layout(backend._model)
        _check_empty_fast_slot(backend, matrices)
        if state.keys() != {matrix.path for matrix in matrices}:
            raise FormatError("candidate factors must cover all model down-projections")
        factors = {}
        for matrix in matrices:
            a, b = state[matrix.path]
            if (
                not isinstance(a, torch.Tensor) or not isinstance(b, torch.Tensor)
                or a.dtype != torch.float32 or b.dtype != torch.float32
                or a.shape != (RANK, matrix.in_dim) or b.shape != (matrix.out_dim, RANK)
                or not torch.isfinite(a).all() or not torch.isfinite(b).all()
            ):
                raise FormatError(f"invalid candidate factors at {matrix.path}")
            device = backend._model.get_submodule(matrix.path).weight.device
            factors[matrix.path] = (
                a.detach().to(device=device, dtype=torch.float32, copy=True),
                b.detach().to(device=device, dtype=torch.float32, copy=True),
            )
        backend.attach_delta("fast", LowRankDelta(factors=factors, scale=1.0))
        try:
            yield SlotLoadRecord(item_id, meta.version, (time.perf_counter() - start) * 1000)
        finally:
            backend.detach_delta("fast")


def _q90(losses: torch.Tensor) -> float:
    return losses.sort().values[math.ceil(0.90 * losses.numel()) - 1].item()


def _surprise(losses: torch.Tensor, stats: SchemaStats, config: SwitchConfig) -> float:
    mean, std = stats.effective_surprise_stats(config.default_mean, config.default_std, n_min=5)
    z = (_q90(losses) - mean) / max(std, 1e-6)
    if not math.isfinite(z):
        raise FormatError("candidate surprise must be finite")
    return z


class SwitchEngine:
    """Select a route for a preflighted part using one backend and store."""

    def __init__(
        self,
        backend: TorchBackend,
        config: SwitchConfig,
        bundle: SwitchBundle,
        *,
        meter: MeterRecorder,
        clock: SegmentClock,
        observe_calls: CallObserver,
    ) -> None:
        if getattr(backend, "_meter", None) is not meter:
            raise FormatError("backend and switch engine must share one meter recorder")
        if getattr(meter, "_clock", None) is not clock:
            raise FormatError("meter recorder and switch engine must share one segment clock")
        self.backend = backend
        self.config = config
        self.bundle = replace(
            bundle, binding=verify_store_binding(bundle.store, config.signature, bundle.binding),
        )
        self.meter = meter
        self.clock = clock
        self.observe_calls = observe_calls
        self._lock = RLock()

    def decide(self, part: PiecePart) -> DecisionResult:
        return self._decide_with_attempt(part, _DecisionAttempt())

    def _decide_with_attempt(self, part: PiecePart, attempt: _DecisionAttempt) -> DecisionResult:
        store = self.bundle.store
        with self._lock, store._lock:
            verify_store_binding(store, self.config.signature, self.bundle.binding)
            return self._decide(part, attempt)

    def _validated_call_rows(
        self,
        start: int,
        stop: int,
        *,
        clock_id: str,
        segment_seq: int,
        expected_calls: int | None = None,
    ) -> tuple[Mapping, ...]:
        if type(start) is not int or type(stop) is not int or start < 1 or stop < start:
            raise ContractError(LEDGER_MISMATCH, "a model call span has invalid bounds")
        width = stop - start
        if expected_calls is not None and width != expected_calls:
            raise ContractError(LEDGER_MISMATCH, "a required model call stage is empty or oversized")
        try:
            rows = tuple(self.observe_calls(start, stop))
        except (TypeError, ValueError) as error:
            raise ContractError(LEDGER_MISMATCH, "a model call span has no readable meter rows") from error
        if len(rows) != width or any(
            not isinstance(row, Mapping)
            or row.get("row_type") != "call"
            or type(row.get("call_index")) is not int
            or row.get("call_index") != index
            or type(row.get("clock_id")) is not str
            or row.get("clock_id") != clock_id
            or type(row.get("segment_seq")) is not int
            or row.get("segment_seq") != segment_seq
            for index, row in enumerate(rows, start)
        ):
            raise ContractError(LEDGER_MISMATCH, "a model call span does not match its meter rows")
        return rows

    def _validated_call_stage(
        self,
        stage: CallStage,
        *,
        clock_id: str,
        segment_seq: int,
        expected_calls: int | None = None,
    ) -> tuple[Mapping, ...]:
        """Return the meter rows for a stage after checking its range and clock identity."""
        if not isinstance(stage, CallStage):
            raise ContractError(LEDGER_MISMATCH, "a model call stage is malformed")
        rows = self._validated_call_rows(
            stage.start,
            stage.stop,
            clock_id=clock_id,
            segment_seq=segment_seq,
            expected_calls=expected_calls,
        )
        if stage.stage == "baseline" and any(
            row.get("call_kind") != "train"
            or type(row.get("n_forward")) is not int
            or row.get("n_forward") != 1
            or type(row.get("n_backward")) is not int
            or row.get("n_backward") != 0
            for row in rows
        ):
            raise ContractError(LEDGER_MISMATCH, "the baseline stage must record one no-grad full forward")
        return rows

    @contextmanager
    def _verification_mount(
        self, attempt: _DecisionAttempt, item_id: str, version: int, stage: Literal["early", "late"],
    ) -> Iterator[SlotLoadRecord]:
        start = self.meter.next_call_index
        with attach_candidate_delta(self.backend, self.bundle.store, item_id, version) as load:
            attempt.loads.append(load)
            index = len(attempt.stages)
            call_stage = CallStage(stage, item_id, start, start)
            attempt.stages.append(call_stage)
            try:
                yield load
            finally:
                attempt.stages[index] = replace(call_stage, stop=self.meter.next_call_index)

    def _decide(self, part: PiecePart, attempt: _DecisionAttempt) -> DecisionResult:
        config, store = self.config, self.bundle.store
        stamp = self.clock.stamp()
        start = self.meter.next_call_index
        baseline = extract_baseline_signals(self.backend, config.signature, part.token_ids)
        baseline_stage = CallStage("baseline", None, start, self.meter.next_call_index)
        self._validated_call_stage(
            baseline_stage,
            clock_id=stamp["clock_id"],
            segment_seq=stamp["segment_seq"],
            expected_calls=1,
        )
        attempt.stages.append(baseline_stage)
        raw = store.search_candidates(baseline.key, top_k=3)
        candidates = tuple(Candidate(item_id, fit) for item_id, fit in raw)
        metas = tuple(store.get_meta(candidate.item_id) for candidate in candidates)
        fit = candidates[0].fit if candidates else None
        margin = candidates[0].fit - candidates[1].fit if len(candidates) > 1 else None
        evidence = [
            CandidateEvidence(
                candidate.item_id, meta.version, candidate.fit, meta.lineage.consolidated_at is not None,
            )
            for candidate, meta in zip(candidates, metas, strict=True)
        ]

        def verify(index: int, stage: Literal["early", "late"]) -> CandidateEvidence:
            candidate = evidence[index]
            with self._verification_mount(attempt, candidate.item_id, candidate.version, stage) as load:
                with self.meter.tagged(load_ms=load.load_ms):
                    losses = forward_token_losses(self.backend, baseline.token_ids)
            gain = (baseline.ell_0 - losses).mean().item()
            if not math.isfinite(gain):
                raise FormatError("candidate gain must be finite")
            evidence[index] = replace(
                candidate, gain=gain, surprise=_surprise(losses, metas[index].stats, config), stage=stage,
            )
            return evidence[index]

        def finish(
            disposition: Disposition, selected: CandidateEvidence | None = None, *, loaded: bool = False,
        ) -> DecisionResult:
            span = CallSpan(
                stamp["clock_id"], stamp["segment_seq"], part.root_id, part.part,
                start, self.meter.next_call_index, tuple(attempt.stages),
            )
            return DecisionResult(
                piece_id=part.piece_id,
                root_id=part.root_id,
                part=part.part,
                case="accommodate" if disposition == "accommodate_child" else disposition,
                fit=fit,
                gain=None if selected is None else selected.gain,
                surprise=None if selected is None else selected.surprise,
                candidates=candidates,
                margin=margin,
                loaded_item_id=selected.item_id if loaded and selected is not None else None,
                thresholds_version=config.signature.thresholds_version,
                tflop=self._span_tflop(span),
                disposition=disposition,
                selected_item_id=None if selected is None else selected.item_id,
                candidate_evidence=tuple(evidence),
                loads=tuple(attempt.loads),
                call_span=span,
                baseline=baseline,
            )

        if not candidates:
            return finish("form")

        passes_fit = fit >= config.tau_f
        if passes_fit:
            if evidence[0].consolidated:
                z0 = _surprise(baseline.ell_0, metas[0].stats, config)
                evidence[0] = replace(evidence[0], surprise=z0, stage="baseline")
                if z0 <= config.tau_z:
                    return finish("assimilate", evidence[0])
            else:
                first = verify(0, "early")
                if first.gain >= config.tau_g and first.surprise <= config.tau_z:
                    return finish("assimilate", first, loaded=True)

        for index, candidate in enumerate(evidence):
            if not candidate.consolidated and candidate.stage == "unverified":
                verify(index, "late")
        best = max(
            (candidate for candidate in evidence if candidate.gain is not None),
            key=lambda candidate: candidate.gain,
            default=None,
        )
        if passes_fit and best is not None and best.gain >= config.tau_g:
            disposition = "assimilate" if best.surprise <= config.tau_z else "accommodate"
            return finish(disposition, best, loaded=True)
        if passes_fit and evidence[0].consolidated:
            return finish("accommodate_child", evidence[0])
        return finish("form", best if best is not None else evidence[0])

    def _span_tflop(self, span: CallSpan) -> float | None:
        rows = self._validated_call_rows(
            span.start,
            span.stop,
            clock_id=span.clock_id,
            segment_seq=span.segment_seq,
        )
        estimates = [row["tflop_est"] for row in rows]
        return None if None in estimates else math.fsum(estimates)

"""Record switch requests and publish verified closed store bundles."""

from __future__ import annotations

import hashlib
import math
import os
import re
import shutil
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, fields, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fcl.contracts import canon
from fcl.contracts.adapter import StateChange
from fcl.contracts.clock import Mark
from fcl.contracts.errors import FormatError
from fcl.contracts.ledger import MODEL_OP_KINDS
from fcl.contracts.prompt import ANSWER_CUE, PROMPT_TEMPLATE_SHA256, RETRY_LIMIT
from fcl.model.contracts.arms import arm_manifest
from fcl.model.contracts.ask_reply import REPLY_SHA256
from fcl.model.contracts.clocks import (
    Clocks,
    Experience,
    OptimizerStep,
    RecursionIndex,
    SleepIndex,
    TokenPosition,
)
from fcl.model.contracts.records import encode_record
from fcl.contracts.vocab import ITEM_ID_PATTERN, SHA256_PATTERN
from fcl.model.store.persist import load_store, save_store
from fcl.model.store.store import GENESIS_SHA256
from fcl.model.switch.decision import SignatureBinding, SwitchBundle
from fcl.model.switch.experience import PartExperience, WriteOutcome, _PiecePreflight
from fcl.model.switch.formation import prepare_probes
from fcl.model.switch.question import SwitchConfig, SwitchEngine as QuestionEngine
from fcl.model.switch.signals import _signature_layout, verify_store_binding

if TYPE_CHECKING:
    from fcl.contracts.adapter import Answer, SourcePiece
    from fcl.contracts.clock import SegmentClock
    from fcl.contracts.files import Question
    from fcl.contracts.meter import MeterRecorder
    from fcl.model.switch.signals import PiecePart
    from fcl.runtime.backend.torch_backend import TorchBackend

__all__ = (
    "SwitchBundle",
    "SwitchConfig",
    "SwitchEngine",
    "canonical_thresholds_version",
    "canonicalize_config",
    "load_bundle",
    "save_bundle",
)

_SWITCH_NAME = "switch.json"
_STORE_NAME = "store"
_TRACE_SEQUENCE = "trace-seq"
_THRESHOLD_CONFIG_FIELDS = (
    "signature_version",
    "num_layers",
    "layer_index",
    "pooling",
    "template",
    "norm_rule",
    "ffn_top_k",
    "ref_mean_length",
    "ref_mean_sha256",
    "allow_zero_ref",
    "model_id",
    "model_revision",
    "model_files_sha256",
    "tokenizer_sha256",
    "chat_template_sha256",
)
_SIGNATURE_FIELDS = (
    "signature_version",
    "layer_index",
    "pooling",
    "template",
    "norm_rule",
    "ffn_top_k",
    "ref_mean_length",
    "ref_mean_sha256",
    "allow_zero_ref",
    "model_id",
    "model_revision",
    "model_files_sha256",
    "tokenizer_sha256",
    "chat_template_sha256",
    "thresholds_version",
)
_BUNDLE_FIELDS = frozenset({
    *_THRESHOLD_CONFIG_FIELDS,
    "thresholds_version",
    "bundle_sha256",
    "store_state_sha256",
    "store_digest_sha256",
    "baseline_chain_length",
    "baseline_chain_head_sha256",
    "baseline_store_step",
    "routes",
    "completed",
    "next_item",
    "next_buffer",
})


def canonical_thresholds_version(config: SwitchConfig) -> str:
    """Hash all behavior settings and signature provenance except the hash itself."""
    if not isinstance(config, SwitchConfig):
        raise FormatError("canonical thresholds require a switch config")
    signature = config.signature
    signature_part = {
        name: getattr(signature, name)
        for name in _THRESHOLD_CONFIG_FIELDS
    }
    behavior_part = {
        entry.name: getattr(config, entry.name)
        for entry in fields(config)
        if entry.name != "signature"
    }
    return canon.hash_obj({"signature": signature_part, "behavior": behavior_part})


def canonicalize_config(config: SwitchConfig) -> SwitchConfig:
    """Return a config carrying its computed threshold and signature version."""
    version = canonical_thresholds_version(config)
    return replace(config, signature=replace(config.signature, thresholds_version=version))


def _require_canonical_config(config: SwitchConfig) -> str:
    version = canonical_thresholds_version(config)
    if type(config.signature.thresholds_version) is not str or config.signature.thresholds_version != version:
        raise FormatError("thresholds_version does not match the canonical switch settings")
    return version


def _sum_tflops(rows: Sequence[Mapping]) -> float | None:
    """Sum known estimates for model operations only; preserve any unknown estimate."""
    amounts: list[float] = []
    for row in rows:
        if row.get("row_type") != "call" or row.get("call_kind") not in MODEL_OP_KINDS:
            continue
        value = row.get("tflop_est")
        if value is None:
            return None
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise FormatError("model call tflop_est must be a finite nonnegative number or null")
        amounts.append(float(value))
    return math.fsum(amounts)


def _sum_tflop_ranges(engine: SwitchEngine, ranges: Sequence[tuple[int, int]]) -> float | None:
    amounts = []
    for start, stop in ranges:
        value = engine._tflop_for(start, stop)
        if value is None:
            return None
        amounts.append(value)
    return math.fsum(amounts)


@dataclass
class _PendingPieceEvidence:
    piece_id: str | None
    buffer_id: str | None
    root_id: str
    kind: str
    part_count: int
    segment_key: tuple[str, int]
    input_index: int | None
    parts: tuple[PiecePart, ...]
    answer_token_ids: tuple[int, ...] | None = None
    completed_parts: dict[int, PartExperience] = field(default_factory=dict)
    call_ranges: dict[int, list[tuple[int, int]]] = field(default_factory=dict)
    loads: dict[int, list[Any]] = field(default_factory=dict)
    writes: dict[int, list[WriteOutcome]] = field(default_factory=dict)
    stages: dict[int, list[Any]] = field(default_factory=dict)
    recordable_parts: dict[int, PartExperience] = field(default_factory=dict)
    latest_change: StateChange | None = None
    piece_recorded: bool = False


def _write_steps(rows: Sequence[Mapping]) -> int:
    return sum(
        row["steps"]
        for row in rows
        if row.get("row_type") == "write" and row.get("call_kind") == "train"
    )


def _move_record(event) -> dict:
    return {
        "record_type": "store",
        "item_id": event.item_id,
        "version": event.version,
        "content_sha256": event.content_sha256,
        "source": event.source,
        "target": event.target,
    }


def _write_record(write: WriteOutcome) -> dict:
    return {
        "item_id": write.item_id,
        "version": write.version,
        "kept": write.kept,
        "steps": write.steps,
        "source_root_ids": list(write.source_root_ids),
    }


def _load_record(load) -> dict:
    return {"item_id": load.item_id, "version": load.version, "load_ms": load.load_ms}


def _signature_payload(signature) -> dict:
    return {name: getattr(signature, name) for name in _SIGNATURE_FIELDS}


def _switch_payload(engine: SwitchEngine, store_state_sha256: str) -> dict:
    signature = engine.config.signature
    routes = [
        {"item_id": item_id, "route_id": route_id}
        for item_id, route_id in sorted(engine._routes.items())
    ]
    completed = [
        {
            "root_id": root_id,
            "part": part,
            "store_step": value.store_step,
            "buffer_id": value.buffer_id,
            "item_id": value.item_id,
            "version": value.version,
        }
        for (root_id, part), value in sorted(engine._completed.items())
    ]
    payload = {
        **_signature_payload(signature),
        "num_layers": signature.num_layers,
        "baseline_chain_length": engine._baseline_chain_length,
        "baseline_chain_head_sha256": engine._baseline_chain_head_sha256,
        "baseline_store_step": engine._baseline_store_step,
        "store_state_sha256": store_state_sha256,
        "store_digest_sha256": canon.hash_obj(engine.bundle.store.digest_part()),
        "routes": routes,
        "completed": completed,
        "next_item": engine._next_item,
        "next_buffer": engine._next_buffer,
    }
    payload["bundle_sha256"] = canon.hash_obj(payload)
    return payload


def _file_bytes(path: Path, name: str) -> bytes:
    try:
        info = path.lstat()
        if not path.is_file() or path.is_symlink() or not info.st_mode & 0o170000 == 0o100000:
            raise FormatError(f"{name} must be a regular file")
        return path.read_bytes()
    except OSError as error:
        raise FormatError(f"{name} is missing or unreadable") from error


def _write_sync(path: Path, data: bytes) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(path, flags, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        try:
            path.unlink()
        except OSError:
            pass
        raise


def _sync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _overlaps(left: Path, right: Path) -> bool:
    left_resolved = left.resolve()
    right_resolved = right.resolve()
    return (
        left_resolved == right_resolved
        or left_resolved in right_resolved.parents
        or right_resolved in left_resolved.parents
    )


class SwitchEngine(QuestionEngine):
    """Add ordered records and a closed-store snapshot to the question engine."""

    def __init__(
        self,
        backend: TorchBackend,
        config: SwitchConfig,
        bundle: SwitchBundle,
        *,
        meter: MeterRecorder,
        clock: SegmentClock,
        observe_calls,
        observe_rows,
    ) -> None:
        _require_canonical_config(config)
        super().__init__(
            backend,
            config,
            bundle,
            meter=meter,
            clock=clock,
            observe_calls=observe_calls,
            observe_rows=observe_rows,
        )
        self._records: list[dict] = []
        self._record_seq = 1
        self._last_feed_end: tuple[str, int] | None = None
        self._pending_end_feed: dict | None = None
        self._pending_piece_evidence: dict[str, _PendingPieceEvidence] = {}
        self._failed_state_claim: tuple[tuple[str, int], int, str, str | None] | None = None
        self._token_sequence_id = _TRACE_SEQUENCE
        self._token_index = 0
        chain = self.bundle.store.chain
        self._baseline_chain_length = len(chain)
        self._baseline_chain_head_sha256 = chain[-1].entry_sha256 if chain else GENESIS_SHA256
        self._baseline_store_step = self.bundle.store.current_step
        self._initial_roots = self._store_roots()
        self._known_roots = set(self._initial_roots)
        self._arm_manifest = self._make_arm_manifest()
        self._append_record({
            "record_type": "arm",
            "manifest": self._arm_manifest,
            "root_ids": list(self._initial_roots),
        })

    def _store_roots(self) -> tuple[str, ...]:
        roots = set(self.bundle.store.revoked_roots)
        for meta in self.bundle.store.metas():
            roots.update(meta.lineage.source_root_ids)
        roots.update(root_id for root_id, _ in self._completed)
        return tuple(sorted(roots))

    def _make_arm_manifest(self) -> dict:
        config = self.config
        policy = self.bundle.store.policy
        return arm_manifest("mel-full", {
            "prompt_template_sha256": PROMPT_TEMPLATE_SHA256,
            "chat_template_applied": config.signature.template,
            "max_new_tokens": 16,
            "stop_rule": "newline-after-text",
            "retry_limit": RETRY_LIMIT,
            "answer_reserve_tokens": 16,
            "pmi_prior_context": ANSWER_CUE,
            "pmi_option_prefix": "",
            "ol1_checkpoint_id": None,
            "ol1_checkpoint_sha256": None,
            "repro_tag": None,
            "a0_rule": "PCG64-normal-A0-zero-B",
            "a0_seed": config.init_seed,
            "eta": config.eta,
            "k_w": config.k_w,
            "write_clip": 1.0,
            "augment_stage": None,
            "sleep_ep": None,
            "distill_ratio": None,
            "r_s": None,
            "sleep_rule": None,
            "n_f": config.n_f,
            "m": config.m,
            "write_scale": "clip(z/z_ref,0.25,1)",
            "rollback_rule": (
                f"4 fixed probes; sha256={config.probe_sha256}; rollback when increase>{config.delta}"
            ),
            "n_min": 5,
            "tau_f": config.tau_f,
            "tau_g": config.tau_g,
            "tau_z": config.tau_z,
            "tau_f_q": config.tau_f_q,
            "tau_a": config.tau_a,
            "tau_cap": None,
            "tau_f2": None,
            "thresholds_version": config.signature.thresholds_version,
            "k_res": policy.k_res,
            "archive_rule": (
                None if policy.archive_after_idle is None
                else f"archive after {policy.archive_after_idle} idle steps"
            ),
            "ask_reply_sha256": REPLY_SHA256,
        })

    def arm_manifest(self) -> Mapping:
        return dict(self._arm_manifest)

    def _clock_record(self) -> dict:
        optimizer = _write_steps(tuple(self._observe_rows()))
        return Clocks(
            experience=Experience(len(self._known_roots)),
            token=TokenPosition(self._token_sequence_id, self._token_index),
            recursion=RecursionIndex(0),
            optimizer=OptimizerStep(optimizer),
            sleep=SleepIndex(self.bundle.store.current_sleep_index.count),
            wall=self.clock.mark(),
        ).to_record()

    def _append_record(self, record: dict) -> None:
        value = {**record, "seq": self._record_seq, "clocks": self._clock_record()}
        encode_record(value)
        self._records.append(value)
        self._record_seq += 1

    def _rows(self, start: int, stop: int) -> tuple[Mapping, ...]:
        return tuple(self.observe_calls(start, stop))

    def _tflop_for(self, start: int, stop: int) -> float | None:
        return _sum_tflops(self._rows(start, stop))

    def _advance_token_clock(self, parts) -> None:
        for part in parts:
            for stage in part.call_span.stages:
                stage_name = getattr(stage, "stage", None)
                if stage_name not in ("baseline", "answer"):
                    continue
                rows = self._rows(stage.start, stage.stop)
                inputs = [
                    row["tokens_in_logical"]
                    for row in rows
                    if row.get("row_type") == "call" and row.get("call_kind") in MODEL_OP_KINDS
                ]
                if inputs:
                    row = next(
                        row for row in rows
                        if row.get("row_type") == "call" and row.get("call_kind") in MODEL_OP_KINDS
                    )
                    self._token_sequence_id = f"sequence-{row['call_index']}"
                    self._token_index = inputs[0]

    def _append_moves(self, moves) -> None:
        for event in moves:
            self._append_record(_move_record(event))

    def _recover_unreported_steps(self, change, start: int, stop: int, rows_before: int):
        rows = tuple(self._observe_rows())[rows_before:]
        actual = _write_steps(rows)
        parts = tuple(change.trace.get("parts", ()))
        reported = sum(write.steps for part in parts for write in part.writes)
        missing = actual - reported
        if missing <= 0:
            return change
        selected_index = next((
            index for index in range(len(parts) - 1, -1, -1)
            if any(getattr(stage, "stage", None) == "train" for stage in parts[index].call_span.stages)
        ), None)
        if selected_index is None:
            raise FormatError("metered training steps have no matching switch stage")
        part = parts[selected_index]
        item_id = None if part.judge is None else part.judge.loaded_item_id
        version = None
        roots: tuple[str, ...] = ()
        if item_id is not None:
            candidate = next((
                evidence for evidence in part.candidate_evidence if evidence.item_id == item_id
            ), None)
            if candidate is None:
                raise FormatError("metered write target is absent from candidate evidence")
            version = candidate.version
            roots = self.bundle.store.get_meta(item_id).lineage.source_root_ids
        elif part.judge is not None and part.judge.buffer_id is not None:
            pending = next((
                buffer for buffer in self.pending_buffers if buffer.buffer_id == part.judge.buffer_id
            ), None)
            if pending is not None:
                roots = pending.source_roots(self.bundle.store.revoked_roots)
        if not roots and part.call_span.root_id:
            roots = (part.call_span.root_id,)
        missing_write = WriteOutcome(item_id, version, False, missing, tuple(sorted(set(roots))))
        updated = list(parts)
        updated[selected_index] = replace(
            part, writes=(*part.writes, missing_write), rolled_back=True,
        )
        trace = dict(change.trace)
        trace["parts"] = tuple(updated)
        trace["writes"] = tuple(write for item in updated for write in item.writes)
        trace["rolled_back"] = True
        revised = replace(change, trace=trace)
        self.last_change = revised
        return revised

    def _train_and_check(self, state, batches, *, steps, eta, work, target_id):
        rows_before = len(self._observe_rows())
        try:
            return super()._train_and_check(
                state, batches, steps=steps, eta=eta, work=work, target_id=target_id,
            )
        except BaseException as error:
            try:
                roots: set[str] = set()
                version = None
                if target_id is not None:
                    meta = self.bundle.store.get_meta(target_id)
                    version = meta.version
                    roots.update(meta.lineage.source_root_ids)
                elif work.buffer_id is not None:
                    pending = self._buffers.get(work.buffer_id)
                    if pending is not None:
                        roots.update(pending.source_roots(self.bundle.store.revoked_roots))
                else:
                    parent_id = None if work.decision is None else work.decision.selected_item_id
                    if parent_id is not None and work.decision.disposition == "accommodate_child":
                        roots.update(self.bundle.store.get_meta(parent_id).lineage.source_root_ids)
                    if work.span.root_id:
                        roots.add(work.span.root_id)
                self._retain_unreported_write(
                    work, rows_before, item_id=target_id, version=version,
                    roots=roots, kept=False,
                )
            except Exception as trace_error:
                error.add_note(f"could not retain completed optimizer steps: {trace_error}")
            raise

    def _retain_unreported_write(
        self, work, rows_before: int, *, item_id, version, roots, kept: bool,
    ) -> None:
        rows = tuple(self._observe_rows())[rows_before:]
        actual = _write_steps(rows)
        reported = sum(write.steps for write in work.writes)
        missing = actual - reported
        if missing < 0:
            raise FormatError("switch write trace exceeds metered optimizer steps")
        if missing:
            work.writes.append(WriteOutcome(
                item_id,
                version,
                kept,
                missing,
                tuple(sorted(set(roots) - set(self.bundle.store.revoked_roots))),
            ))
            work.rolled_back = not kept

    def _accommodate(self, part, decision, item_id, work) -> None:
        rows_before = len(self._observe_rows())
        store = self.bundle.store
        old = store.get_meta(item_id)
        prior_ids = {meta.item_id for meta in store.metas()}
        child = decision.disposition == "accommodate_child"
        try:
            return super()._accommodate(part, decision, item_id, work)
        except BaseException as error:
            try:
                if child:
                    created = [meta for meta in store.metas() if meta.item_id not in prior_ids]
                    published = next((
                        meta for meta in created if meta.lineage.parent_item_id == item_id
                    ), None)
                    if published is None:
                        roots = set(old.lineage.source_root_ids)
                        roots.add(part.root_id)
                        target_id, version, kept = None, None, False
                    else:
                        roots = set(published.lineage.source_root_ids)
                        target_id, version, kept = published.item_id, published.version, True
                else:
                    current = store.get_meta(item_id)
                    kept = current.version != old.version or current.content_sha256 != old.content_sha256
                    target_id = current.item_id if kept else item_id
                    version = current.version if kept else old.version
                    roots = set(current.lineage.source_root_ids if kept else old.lineage.source_root_ids)
                self._retain_unreported_write(
                    work, rows_before, item_id=target_id, version=version,
                    roots=roots, kept=kept,
                )
            except Exception as trace_error:
                error.add_note(f"could not retain accommodation write steps: {trace_error}")
            raise

    def _flush(self, buffer, work) -> None:
        rows_before = len(self._observe_rows())
        store = self.bundle.store
        prior_ids = {meta.item_id for meta in store.metas()}
        try:
            return super()._flush(buffer, work)
        except BaseException as error:
            try:
                published = next((
                    meta for meta in store.metas() if meta.item_id not in prior_ids
                ), None)
                if published is None:
                    item_id, version, roots, kept = (
                        None,
                        None,
                        buffer.source_roots(store.revoked_roots),
                        False,
                    )
                else:
                    item_id, version = published.item_id, published.version
                    roots, kept = published.lineage.source_root_ids, True
                self._retain_unreported_write(
                    work, rows_before, item_id=item_id, version=version,
                    roots=roots, kept=kept,
                )
            except Exception as trace_error:
                error.add_note(f"could not retain formation write steps: {trace_error}")
            raise

    def _capture_failed_end_feed(self, change, start: int, stop: int, segment_key) -> None:
        trace = change.trace
        parts = tuple(trace.get("parts", ()))
        if not parts and not trace.get("writes") and not trace.get("loads") and not trace.get("store_moves") and start == stop:
            return
        self._advance_token_clock(parts)
        self._append_moves(tuple(trace.get("store_moves", ())))
        writes = list(trace.get("writes", ()))
        loads = list(trace.get("loads", ()))
        call_ranges = [(start, stop)] if start < stop else []
        if self._pending_end_feed is None:
            self._pending_end_feed = {
                "segment_key": segment_key,
                "call_ranges": call_ranges,
                "writes": writes,
                "loads": loads,
            }
            return
        pending = self._pending_end_feed
        if pending["segment_key"] != segment_key:
            raise FormatError("a failed feed close cannot move to another segment")
        pending["call_ranges"].extend(call_ranges)
        pending["writes"].extend(writes)
        pending["loads"].extend(loads)

    def _feed_key(self) -> tuple[str, int] | None:
        segment = self.clock.current
        if segment.closed or segment.name != "feed":
            return None
        return segment.start.clock_id, segment.seq

    def _cancel_active_input_reservation(self, root_id: str) -> None:
        context = self.meter.context
        if context.root_id != root_id or context.input_index is None:
            return
        segment = self.clock.current
        pending = self._pending_piece_evidence.get(root_id)
        if (
            segment.name == "feed"
            and pending is not None
            and pending.segment_key == (segment.start.clock_id, segment.seq)
            and pending.input_index == context.input_index
        ):
            return
        if segment.name == "feed" and segment.n_inputs == context.input_index:
            segment.n_inputs -= 1

    def _recorded_state(self, pending: _PendingPieceEvidence) -> bool:
        if pending.input_index is None:
            return False
        clock_id, segment_seq = pending.segment_key
        return any(
            row.get("row_type") == "state"
            and row.get("clock_id") == clock_id
            and row.get("segment_seq") == segment_seq
            and row.get("input_index") == pending.input_index
            and row.get("root_id") == pending.root_id
            and row.get("piece_id") == pending.piece_id
            for row in self._observe_rows()
        )

    def _pending_recordable(self, pending: _PendingPieceEvidence) -> bool:
        if len(pending.completed_parts) == pending.part_count:
            return True
        return pending.part_count == 1 and bool(pending.recordable_parts)

    @property
    def pending_state_recordable(self) -> bool:
        """Whether this failed call has a live numbered-state gate.

        The gate permits a write inside the matching ``meter.feeding`` context.
        ``last_change`` preserves the failed call's snapshot and exposes the
        eligible number as ``last_change.trace["state_input_index"]``. A
        rejected later preflight or retry clears the gate and preserves that
        snapshot.
        """
        return self.can_record_failed_state()

    def can_record_failed_state(self, root_id: str | None = None) -> bool:
        """Check the active failed-call gate for an unrecorded numbered state.

        When supplied, ``root_id`` must match that call exactly. Outside an
        input context the gate can be inspected. Writing requires the matching
        ``meter.feeding`` context. ``last_change`` preserves the failed call's
        snapshot and carries its number in ``state_input_index``. A rejected
        later preflight or retry clears the gate and preserves that snapshot.
        """
        with self._lock:
            if root_id is not None and (type(root_id) is not str or not root_id):
                return False
            claim = self._failed_state_claim
            if claim is None:
                return False
            segment_key, input_index, claim_root, claim_piece = claim
            if root_id is not None and root_id != claim_root:
                return False
            segment = getattr(self.clock, "_current", None)
            if segment is None or segment.closed or segment.name != "feed":
                return False
            if self._feed_key() != segment_key or segment.n_inputs < input_index:
                return False
            pending = self._pending_piece_evidence.get(claim_root)
            if (
                pending is None
                or pending.segment_key != segment_key
                or pending.input_index != input_index
                or pending.root_id != claim_root
                or pending.piece_id != claim_piece
                or not self._pending_recordable(pending)
                or self._recorded_state(pending)
            ):
                return False
            context = self.meter.context
            active_context = (context.root_id, context.piece_id, context.input_index)
            if any(value is not None for value in active_context) and active_context != (
                claim_root, claim_piece, input_index,
            ):
                return False
            return True

    def _publish_pending_state(self, pending: _PendingPieceEvidence) -> None:
        if pending.piece_recorded:
            return
        if not self._pending_recordable(pending):
            raise FormatError("recorded input state requires pending_state_recordable")
        change = pending.latest_change
        if change is None:
            return
        if pending.part_count == 1:
            pending.completed_parts.update(pending.recordable_parts)
        if len(pending.completed_parts) != pending.part_count:
            return
        joined = self._join_pending_piece(change, pending)
        ranges = [
            interval
            for number in range(1, pending.part_count + 1)
            for interval in pending.call_ranges.get(number, ())
        ]
        self._record_change(
            joined,
            piece_id=pending.piece_id,
            root_id=pending.root_id,
            start=min((left for left, _right in ranges), default=0),
            stop=max((right for _left, right in ranges), default=0),
            piece_call_ranges=ranges,
        )
        pending.piece_recorded = True

    def _resume_recorded_formation(self, pending: _PendingPieceEvidence, prepared: _PiecePreflight) -> None:
        followup = self._pending_for_parts(pending.piece_id, pending.buffer_id, pending.root_id, prepared)
        start = self.meter.next_call_index
        # The prior input owns its decisions' cost and opening replies.
        for number, part in pending.completed_parts.items():
            judge = part.judge
            if judge is not None:
                judge = replace(judge, loaded_item_id=None, opened_buffer=False)
            followup.completed_parts[number] = replace(
                part, judge=judge, replies=(), call_span=replace(part.call_span, start=start, stop=start),
            )
        self._pending_piece_evidence[pending.root_id] = followup

    def _prepare_piece_retry(
        self, piece: SourcePiece, prepared: _PiecePreflight, buffer_id: str | None,
    ) -> bool:
        pending = self._pending_piece_evidence.get(piece.root_id)
        if pending is None:
            active = next(iter(self._pending_piece_evidence.values()), None)
            if active is not None:
                self._cancel_active_input_reservation(piece.root_id)
                raise FormatError("retry the unfinished input before feeding another root")
            return False
        if pending.kind == "user-answer" and piece.kind == "user-answer" and pending.buffer_id != buffer_id:
            self._cancel_active_input_reservation(piece.root_id)
            raise FormatError("unfinished answer retry must preserve buffer_id")
        current_key = self._feed_key()
        context = self.meter.context
        if pending.piece_id != piece.piece_id or current_key != pending.segment_key:
            self._cancel_active_input_reservation(piece.root_id)
            raise FormatError("unfinished input must be retried with the same source in its feed segment")
        if (
            pending.kind != piece.kind
            or pending.parts != prepared.parts
            or pending.answer_token_ids != prepared.answer_token_ids
        ):
            self._cancel_active_input_reservation(piece.root_id)
            raise FormatError("unfinished input retry must preserve kind and exact preflight parts")
        if context.root_id is not None and context.root_id != piece.root_id:
            self._cancel_active_input_reservation(context.root_id)
            raise FormatError("metered input root does not match the unfinished source")
        state_recorded = self._recorded_state(pending)
        if state_recorded:
            if not self._pending_recordable(pending):
                raise FormatError("recorded input state requires pending_state_recordable")
            retrying_new_input = context.input_index not in (None, pending.input_index)
            has_pending_flush = any(root == piece.root_id for root, _part in self._pending_form_flush)
            if (
                retrying_new_input
                and not has_pending_flush
                and all(
                    (piece.root_id, part) in self._completed
                    for part in range(1, pending.part_count + 1)
                )
            ):
                self._cancel_active_input_reservation(piece.root_id)
                raise FormatError("this input already has a recorded state and completed parts")
            self._publish_pending_state(pending)
            if not retrying_new_input:
                return True
            if not pending.piece_recorded:
                raise FormatError("an explicitly recorded input has no publishable attempt evidence")
            if has_pending_flush:
                self._resume_recorded_formation(pending, prepared)
            else:
                del self._pending_piece_evidence[piece.root_id]
            return False
        if pending.input_index is None:
            return False
        if context.input_index is None:
            raise FormatError("retry the unfinished input inside its feed reservation")
        if context.input_index == pending.input_index:
            return False
        segment = self.clock.current
        if context.input_index == pending.input_index + 1 and segment.n_inputs == context.input_index:
            segment.n_inputs = pending.input_index
            self.meter.context = replace(context, input_index=pending.input_index)
            return False
        raise FormatError("the unfinished input reservation cannot be reused")

    def _pending_for_parts(
        self,
        piece_id: str | None,
        buffer_id: str | None,
        root_id: str,
        prepared: _PiecePreflight,
    ) -> _PendingPieceEvidence:
        segment_key = self._feed_key()
        if segment_key is None:
            raise FormatError("unfinished input evidence requires an open feed segment")
        context = self.meter.context
        return _PendingPieceEvidence(
            piece_id=piece_id,
            buffer_id=buffer_id,
            root_id=root_id,
            kind=prepared.kind,
            part_count=prepared.part_count,
            segment_key=segment_key,
            input_index=context.input_index if context.root_id == root_id else None,
            parts=prepared.parts,
            answer_token_ids=prepared.answer_token_ids,
        )

    def _accumulate_piece_attempt(self, pending: _PendingPieceEvidence, parts) -> None:
        for part in parts:
            number = part.call_span.part
            if number is None:
                continue
            if part.call_span.stop > part.call_span.start:
                pending.call_ranges.setdefault(number, []).append(
                    (part.call_span.start, part.call_span.stop)
                )
            pending.loads.setdefault(number, []).extend(part.loads)
            pending.writes.setdefault(number, []).extend(part.writes)
            pending.stages.setdefault(number, []).extend(part.call_span.stages)
            if part.rolled_back and any(not write.kept and write.steps > 0 for write in part.writes):
                pending.recordable_parts.setdefault(number, part)
            if (pending.root_id, number) in self._completed:
                previous = pending.completed_parts.get(number)
                if previous is None or part.judge is not None:
                    pending.completed_parts[number] = part

    def _piece_attempt_has_evidence(self, change) -> bool:
        trace = change.trace
        return bool(
            any(part.call_span.stop > part.call_span.start for part in trace.get("parts", ()))
            or trace.get("writes") or trace.get("loads") or trace.get("replies")
            or trace.get("store_moves")
        )

    def _join_pending_piece(self, change, pending: _PendingPieceEvidence):
        parts = []
        for number in range(1, pending.part_count + 1):
            original = pending.completed_parts[number]
            ranges = pending.call_ranges.get(number, [])
            tflop = _sum_tflop_ranges(self, ranges)
            start = min((one[0] for one in ranges), default=original.call_span.start)
            stop = max((one[1] for one in ranges), default=original.call_span.stop)
            span = replace(
                original.call_span,
                start=start,
                stop=stop,
                stages=tuple(pending.stages.get(number, ())),
            )
            judge = original.judge
            if judge is not None:
                judge = replace(judge, tflop=tflop)
            parts.append(replace(
                original,
                judge=judge,
                rolled_back=any(not write.kept for write in pending.writes.get(number, ())),
                call_span=span,
                tflop=tflop,
                writes=tuple(pending.writes.get(number, ())),
                loads=tuple(pending.loads.get(number, ())),
                store_moves=(),
            ))
        trace = dict(change.trace)
        trace["parts"] = tuple(parts)
        trace["judged"] = tuple(part.judge for part in parts if part.judge is not None)
        trace["call_span"] = tuple(part.call_span for part in parts)
        trace["disposition"] = None if not parts else parts[-1].disposition
        trace["route_id"] = None if not parts else parts[-1].route_id
        trace["answer_status"] = None if not parts else parts[-1].answer_status
        trace["rolled_back"] = any(part.rolled_back for part in parts)
        trace["tflop"] = (
            None if any(part.tflop is None for part in parts)
            else math.fsum(part.tflop for part in parts)
        )
        trace["writes"] = tuple(write for part in parts for write in part.writes)
        trace["loads"] = tuple(load for part in parts for load in part.loads)
        trace["replies"] = tuple(reply for part in parts for reply in part.replies)
        trace["store_moves"] = ()
        return replace(change, trace=trace)

    def _record_piece_attempt(
        self,
        change,
        *,
        prepared: _PiecePreflight,
        piece_id: str | None,
        buffer_id: str | None,
        root_id: str,
        start: int,
        stop: int,
        failed: bool,
    ) -> bool:
        part_count = prepared.part_count
        parts = tuple(change.trace.get("parts", ()))
        if type(part_count) is not int or part_count < 1:
            self._record_change(
                change, piece_id=piece_id, root_id=root_id, start=start, stop=stop,
            )
            return any(
                part.judge is not None or part.writes or part.loads or part.replies
                or part.store_moves or part.answer_status is not None
                for part in parts
            )
        if piece_id is None and any(part.answer_status == "unattributed" for part in parts):
            self._record_change(
                change, piece_id=piece_id, root_id=root_id, start=start, stop=stop,
            )
            return True
        complete = all((root_id, number) in self._completed for number in range(1, part_count + 1))
        pending = self._pending_piece_evidence.get(root_id)
        has_pending_flush = any(identity[0] == root_id for identity in self._pending_form_flush)
        if complete and not failed and not has_pending_flush:
            if pending is None:
                self._record_change(
                    change, piece_id=piece_id, root_id=root_id, start=start, stop=stop,
                )
                return bool(parts)
            self._accumulate_piece_attempt(pending, parts)
            pending.latest_change = change
            if len(pending.completed_parts) != pending.part_count:
                self._append_moves(tuple(change.trace.get("store_moves", ())))
                raise FormatError("a completed retry did not cover every part of the unfinished input")
            self._append_moves(tuple(change.trace.get("store_moves", ())))
            joined = self._join_pending_piece(change, pending)
            ranges = [
                interval
                for number in range(1, pending.part_count + 1)
                for interval in pending.call_ranges.get(number, ())
            ]
            self._record_change(
                joined,
                piece_id=piece_id,
                root_id=root_id,
                start=start,
                stop=stop,
                piece_call_ranges=ranges,
            )
            del self._pending_piece_evidence[root_id]
            return True
        if pending is None:
            if not self._piece_attempt_has_evidence(change):
                return False
            pending = self._pending_for_parts(piece_id, buffer_id, root_id, prepared)
            self._pending_piece_evidence[root_id] = pending
        elif (
            pending.piece_id != piece_id
            or pending.kind != prepared.kind
            or pending.buffer_id != buffer_id
            or pending.parts != prepared.parts
            or pending.answer_token_ids != prepared.answer_token_ids
            or pending.part_count != part_count
        ):
            raise FormatError("retry source does not match its unfinished evidence")
        self._accumulate_piece_attempt(pending, parts)
        pending.latest_change = change
        self._append_moves(tuple(change.trace.get("store_moves", ())))
        return True

    def _settle_pending_inputs(self) -> None:
        if not self._pending_piece_evidence:
            return
        current_key = self._feed_key()
        pending_values = tuple(self._pending_piece_evidence.values())
        if current_key is None or any(pending.segment_key != current_key for pending in pending_values):
            raise FormatError("unfinished input evidence is not in the active feed segment")
        if self._pending_end_feed is not None and self._pending_end_feed["segment_key"] != current_key:
            raise FormatError("unfinished input evidence is in a different feed segment")
        for pending in pending_values:
            state_recorded = self._recorded_state(pending)
            if state_recorded or self._pending_recordable(pending):
                if not state_recorded and pending.input_index is not None:
                    if pending.latest_change is None:
                        raise FormatError("an unfinished input has no state snapshot to publish")
                    with self.meter.using(
                        input_index=pending.input_index,
                        root_id=pending.root_id,
                        piece_id=pending.piece_id,
                        item_or_piece_id=pending.piece_id,
                    ):
                        self.meter.state(pending.latest_change.size)
                self._publish_pending_state(pending)
                del self._pending_piece_evidence[pending.root_id]
                continue
            if pending.part_count > 1 and len(pending.completed_parts) < pending.part_count and (
                pending.completed_parts or any(pending.writes.values())
            ):
                raise FormatError("retry the unfinished document before ending its feed")
            ranges = [
                interval for intervals in pending.call_ranges.values() for interval in intervals
            ]
            loads = [load for values in pending.loads.values() for load in values]
            writes = [write for values in pending.writes.values() for write in values]
            if self._pending_end_feed is None:
                self._pending_end_feed = {
                    "segment_key": pending.segment_key,
                    "call_ranges": ranges,
                    "writes": writes,
                    "loads": loads,
                }
            else:
                end_feed = self._pending_end_feed
                end_feed["call_ranges"].extend(ranges)
                end_feed["writes"].extend(writes)
                end_feed["loads"].extend(loads)
            segment = self.clock.current
            if (
                pending.input_index is not None
                and self._feed_key() == pending.segment_key
                and segment.n_inputs == pending.input_index
            ):
                segment.n_inputs -= 1
            del self._pending_piece_evidence[pending.root_id]

    def _record_change(
        self,
        change,
        *,
        piece_id: str | None,
        root_id: str,
        start: int,
        stop: int,
        end_feed: bool = False,
        segment_key: tuple[str, int] | None = None,
        piece_call_ranges: Sequence[tuple[int, int]] | None = None,
    ) -> None:
        trace = change.trace
        parts = tuple(trace.get("parts", ()))
        if not parts and not end_feed:
            return
        has_work = bool(
            parts or trace.get("writes") or trace.get("loads") or trace.get("store_moves") or start != stop
        )
        if end_feed and segment_key is not None and self._last_feed_end == segment_key and not has_work:
            return
        if root_id and not end_feed:
            has_progress = any(
                part.judge is not None or part.writes or part.loads or part.replies or part.store_moves
                or part.answer_status is not None
                for part in parts
            )
            if not has_progress:
                return
            self._known_roots.add(root_id)
        self._advance_token_clock(parts)
        moves = tuple(trace.get("store_moves", ()))
        self._append_moves(moves)
        if end_feed:
            if segment_key is None and self._pending_end_feed is not None:
                segment_key = self._pending_end_feed["segment_key"]
            if segment_key is None:
                return
            if self._pending_end_feed is not None:
                pending = self._pending_end_feed
                if pending["segment_key"] != segment_key:
                    raise FormatError("a failed feed close cannot move to another segment")
                call_ranges = [*pending["call_ranges"]]
                if start < stop:
                    call_ranges.append((start, stop))
                writes = (*pending["writes"], *tuple(trace.get("writes", ())))
                loads = (*pending["loads"], *tuple(trace.get("loads", ())))
            else:
                call_ranges = [(start, stop)] if start < stop else []
                writes = tuple(trace.get("writes", ()))
                loads = tuple(trace.get("loads", ()))
            # Feed-end can charge aborted work. Its provenance names roots received by the record stream.
            # Keep committed store lineage verbatim. Only aborted roots need
            # filtering because the feed-end may not have received their input.
            public_writes = tuple(
                write if write.kept else replace(
                    write,
                    source_root_ids=tuple(root for root in write.source_root_ids if root in self._known_roots),
                )
                for write in writes
            )
            self._append_record({
                "record_type": "feed-end",
                "writes": [_write_record(write) for write in public_writes],
                "loads": [_load_record(load) for load in loads],
                "tflop": _sum_tflop_ranges(self, call_ranges),
            })
            self._last_feed_end = segment_key
            self._pending_end_feed = None
            return
        self._append_record({
            "record_type": "piece",
            "piece_id": piece_id,
            "root_id": root_id,
            "judged": [part.judge.to_record() for part in parts if part.judge is not None],
            "writes": [_write_record(write) for part in parts for write in part.writes],
            "loads": [_load_record(load) for part in parts for load in part.loads],
            "replies": [reply.reply.text for part in parts for reply in part.replies],
            "tflop": (
                self._tflop_for(start, stop)
                if piece_call_ranges is None
                else _sum_tflop_ranges(self, piece_call_ranges)
            ),
        })

    def feed_piece(self, piece: SourcePiece, *, buffer_id: str | None = None):
        """Feed one piece in the normal metered runtime.

        Normal callers write ``meter.state`` only after this call returns. If a
        call raises inside a caller's ``meter.feeding`` context, record a
        numbered failure state there only when the per-call gate exposed by
        ``pending_state_recordable`` and ``can_record_failed_state`` is true.
        ``last_change`` preserves the failed call's snapshot with its eligible
        number in ``last_change.trace["state_input_index"]``. A rejected later
        call clears the gate and preserves that snapshot. ``end_feed`` settles
        recordable failures automatically. An incomplete document with
        accepted work must be retried before closing.
        """
        with self._lock, self.bundle.store._lock:
            self._failed_state_claim = None
            try:
                prepared = self._preflight_piece(piece, buffer_id)
                no_op = self._prepare_piece_retry(piece, prepared, buffer_id)
            except BaseException:
                self._cancel_active_input_reservation(piece.root_id)
                raise
            if no_op:
                self.last_change = self._change(
                    None if piece.kind == "user-answer" else piece.piece_id,
                    piece.root_id,
                    (),
                )
                self._failed_state_claim = None
                return self.last_change
            self.last_change = None
            start = self.meter.next_call_index
            rows_before = len(self._observe_rows())
            pending = None
            try:
                change = super()._feed_prepared_piece(piece, buffer_id, prepared)
            except BaseException as error:
                change = self.last_change
                if change is not None:
                    try:
                        change = self._recover_unreported_steps(
                            change, start, self.meter.next_call_index, rows_before,
                        )
                        retained = self._record_piece_attempt(
                            change,
                            prepared=prepared,
                            piece_id=None if piece.kind == "user-answer" else piece.piece_id,
                            buffer_id=buffer_id,
                            root_id=piece.root_id,
                            start=start,
                            stop=self.meter.next_call_index,
                            failed=True,
                        )
                        if not retained:
                            self._cancel_active_input_reservation(piece.root_id)
                        else:
                            pending = self._pending_piece_evidence.get(piece.root_id)
                            if (
                                pending is not None
                                and pending.input_index is not None
                                and self._pending_recordable(pending)
                                and not self._recorded_state(pending)
                            ):
                                self._failed_state_claim = (
                                    pending.segment_key,
                                    pending.input_index,
                                    pending.root_id,
                                    pending.piece_id,
                                )
                    except Exception as trace_error:
                        error.add_note(f"could not assemble switch records: {trace_error}")
                else:
                    self._cancel_active_input_reservation(piece.root_id)
                if self.last_change is not None:
                    trace = dict(self.last_change.trace)
                    state_recordable = self.can_record_failed_state(piece.root_id)
                    trace["state_recordable"] = state_recordable
                    trace["state_input_index"] = (
                        pending.input_index
                        if state_recordable and pending is not None
                        else None
                    )
                    self.last_change = replace(self.last_change, trace=trace)
                raise
            self._record_piece_attempt(
                change,
                prepared=prepared,
                piece_id=None if piece.kind == "user-answer" else piece.piece_id,
                buffer_id=buffer_id,
                root_id=piece.root_id,
                start=start,
                stop=self.meter.next_call_index,
                failed=False,
            )
            self._failed_state_claim = None
            return change

    def end_feed(self):
        """Close the feed, settling recordable failures and retracting zero-step aborts.

        An interrupted partial document with accepted work remains retryable and
        must be completed before close. Normal runtime writes ``meter.state``
        after ``feed_piece`` returns. Manually recording a state after failure
        is permitted only when the failed call's per-call gate exposed by
        ``pending_state_recordable`` and ``can_record_failed_state`` is true
        inside its matching ``meter.feeding`` context. Outside an input context,
        the gate can be inspected. ``last_change`` preserves the failed call's
        snapshot and carries its eligible number in
        ``last_change.trace["state_input_index"]``. A rejected later preflight
        or retry clears the gate and preserves the snapshot. A successful
        settlement clears the gate.
        """
        with self._lock, self.bundle.store._lock:
            self._settle_pending_inputs()
            self._failed_state_claim = None
            self.last_change = None
            start = self.meter.next_call_index
            rows_before = len(self._observe_rows())
            segment = getattr(self.clock, "_current", None)
            segment_key = None
            if segment is not None and not segment.closed and segment.name == "feed":
                segment_key = (segment.start.clock_id, segment.seq)
            try:
                change = super().end_feed()
            except BaseException as error:
                change = self.last_change
                if change is not None:
                    try:
                        change = self._recover_unreported_steps(
                            change, start, self.meter.next_call_index, rows_before,
                        )
                        self._capture_failed_end_feed(
                            change, start, self.meter.next_call_index, segment_key,
                        )
                    except Exception as trace_error:
                        error.add_note(f"could not assemble switch records: {trace_error}")
                raise
            self._record_change(
                change,
                piece_id=None,
                root_id="",
                start=start,
                stop=self.meter.next_call_index,
                end_feed=True,
                segment_key=segment_key,
            )
            return change

    def ask(
        self,
        question: Question,
        mode: str = "gen",
        *,
        tier: str | None = None,
        ask_index: int | None = None,
    ) -> Answer:
        with self._lock, self.bundle.store._lock:
            if self._pending_piece_evidence:
                segment_key = self._feed_key()
                if any(
                    pending.segment_key == segment_key
                    for pending in self._pending_piece_evidence.values()
                ):
                    raise FormatError("retry the unfinished input before asking during its feed")
            answer = super().ask(question, mode, tier=tier, ask_index=ask_index)
            trace = answer.trace
            candidates = [
                {"item_id": item_id, "fit": fit}
                for item_id, fit in trace["candidates"]
            ]
            loads = [dict(load) for load in trace["loads"]]
            rows = self._rows(trace["call_span"]["start"], trace["call_span"]["stop"])
            hidden = next((
                row for row in rows
                if row.get("row_type") == "call" and row.get("call_kind") == "hidden"
            ), None)
            if hidden is not None:
                self._token_sequence_id = f"sequence-{hidden['call_index']}"
                self._token_index = hidden["tokens_in_logical"]
            self._append_record({
                "record_type": "question",
                "item_id": question.item_id,
                "candidates": candidates,
                "confidence": trace["confidence"],
                "loads": loads,
                "loops": 0,
                "reply": trace["reply"],
            })
            return answer

    def drain_records(self) -> Sequence[Mapping]:
        with self._lock, self.bundle.store._lock:
            for pending in tuple(self._pending_piece_evidence.values()):
                if self._recorded_state(pending):
                    self._publish_pending_state(pending)
            records = tuple(canon.parse_json(canon.json_bytes(record)) for record in self._records)
            self._records.clear()
            return records

    def save_bundle(self, target_dir: str | os.PathLike) -> Path:
        return save_bundle(self, target_dir)

    @classmethod
    def load_bundle(
        cls,
        source_dir: str | os.PathLike,
        backend: TorchBackend,
        config: SwitchConfig,
        *,
        meter: MeterRecorder,
        clock: SegmentClock,
        observe_calls,
        observe_rows,
        archive_dir: str | os.PathLike | None = None,
    ) -> SwitchEngine:
        return load_bundle(
            source_dir,
            backend,
            config,
            meter=meter,
            clock=clock,
            observe_calls=observe_calls,
            observe_rows=observe_rows,
            archive_dir=archive_dir,
            engine_type=cls,
        )


def save_bundle(engine: SwitchEngine, target_dir: str | os.PathLike) -> Path:
    if not isinstance(engine, SwitchEngine):
        raise FormatError("save_bundle requires a trace SwitchEngine")
    target = Path(target_dir)
    if not target.name:
        raise FormatError("bundle target must name a directory")
    if _overlaps(target, Path(engine.bundle.store.archive_dir)):
        raise FormatError("bundle and active archive directories must not overlap")
    target.parent.mkdir(parents=True, exist_ok=True)
    with engine._lock, engine.bundle.store._lock:
        if (
            engine.pending_buffers
            or engine._pending_end_feed is not None
            or engine._pending_piece_evidence
        ):
            raise FormatError("only a closed store can be saved")
        verify_store_binding(engine.bundle.store, engine.config.signature, engine.bundle.binding)
        temporary = Path(tempfile.mkdtemp(prefix=f".{target.name}.", dir=target.parent))
        try:
            store_path = temporary / _STORE_NAME
            save_store(engine.bundle.store, store_path)
            store_state = _file_bytes(store_path / "store_state.json", "store state")
            payload = _switch_payload(engine, hashlib.sha256(store_state).hexdigest())
            _write_sync(temporary / _SWITCH_NAME, canon.json_bytes(payload) + b"\n")
            _sync_directory(store_path)
            _sync_directory(temporary)
            if target.exists():
                if target.is_symlink() or not target.is_dir() or any(target.iterdir()):
                    raise FormatError("bundle target must be absent or an empty directory")
            _sync_directory(target.parent)
            os.replace(temporary, target)
        except BaseException:
            if temporary.exists():
                shutil.rmtree(temporary, ignore_errors=True)
            raise
    return target


def _check_snapshot_record(value: Any, config: SwitchConfig) -> dict:
    if not isinstance(value, dict) or set(value) != _BUNDLE_FIELDS:
        raise FormatError("switch snapshot has missing or extra fields")
    if (
        type(value["bundle_sha256"]) is not str
        or re.fullmatch(SHA256_PATTERN, value["bundle_sha256"]) is None
        or canon.hash_obj({key: item for key, item in value.items() if key != "bundle_sha256"})
        != value["bundle_sha256"]
    ):
        raise FormatError("switch bundle metadata digest mismatch")
    expected = {
        **_signature_payload(config.signature),
        "num_layers": config.signature.num_layers,
    }
    for name, wanted in expected.items():
        actual = value.get(name)
        if type(actual) is not type(wanted) or actual != wanted:
            raise FormatError(f"switch snapshot does not match config field {name}")
    for name in ("store_state_sha256", "store_digest_sha256"):
        if type(value[name]) is not str or re.fullmatch(SHA256_PATTERN, value[name]) is None:
            raise FormatError(f"switch snapshot {name} is invalid")
    if (
        type(value["baseline_chain_length"]) is not int
        or value["baseline_chain_length"] < 0
        or type(value["baseline_chain_head_sha256"]) is not str
        or re.fullmatch(SHA256_PATTERN, value["baseline_chain_head_sha256"]) is None
        or type(value["baseline_store_step"]) is not int
        or value["baseline_store_step"] < 0
    ):
        raise FormatError("switch snapshot baseline state is invalid")
    if type(value["next_item"]) is not int or value["next_item"] < 1:
        raise FormatError("switch snapshot next_item must be positive")
    if type(value["next_buffer"]) is not int or value["next_buffer"] < 1:
        raise FormatError("switch snapshot next_buffer must be positive")
    if not isinstance(value["routes"], list) or not isinstance(value["completed"], list):
        raise FormatError("switch snapshot routes and completed must be lists")
    return value


def _restore_routes(store, values: list) -> dict[str, str]:
    routes = {}
    for value in values:
        if not isinstance(value, dict) or set(value) != {"item_id", "route_id"}:
            raise FormatError("switch snapshot route has missing or extra fields")
        item_id, route_id = value["item_id"], value["route_id"]
        if (
            type(item_id) is not str or re.fullmatch(ITEM_ID_PATTERN, item_id) is None
            or type(route_id) is not str or re.fullmatch(ITEM_ID_PATTERN, route_id) is None
            or item_id in routes or not store.has_item(item_id)
        ):
            raise FormatError("switch snapshot route is invalid")
        routes[item_id] = route_id
    if values != [
        {"item_id": key, "route_id": routes[key]} for key in sorted(routes)
    ]:
        raise FormatError("switch snapshot routes are not ordered")
    return routes


def _restore_completed(store, values: list):
    from fcl.model.switch.experience import _Completion

    completed = {}
    for value in values:
        keys = {"root_id", "part", "store_step", "buffer_id", "item_id", "version"}
        if not isinstance(value, dict) or set(value) != keys:
            raise FormatError("switch snapshot completion has missing or extra fields")
        root_id, part, store_step = value["root_id"], value["part"], value["store_step"]
        buffer_id, item_id, version = value["buffer_id"], value["item_id"], value["version"]
        if (
            type(root_id) is not str or re.fullmatch(SHA256_PATTERN, root_id) is None
            or type(part) is not int or part < 1
            or type(store_step) is not int or store_step < 0 or store_step > store.current_step
            or (buffer_id is not None and (type(buffer_id) is not str or re.fullmatch(ITEM_ID_PATTERN, buffer_id) is None))
            or ((item_id is None) != (version is None))
            or (item_id is not None and (
                type(item_id) is not str or re.fullmatch(ITEM_ID_PATTERN, item_id) is None
                or type(version) is not int or version < 1 or not store.has_item(item_id)
            ))
            or (buffer_id is not None and item_id is None)
        ):
            raise FormatError("switch snapshot completion is invalid")
        identity = (root_id, part)
        if identity in completed:
            raise FormatError("switch snapshot has duplicate completion keys")
        completed[identity] = _Completion(store_step, buffer_id, item_id, version)
    if values != [
        {
            "root_id": root_id,
            "part": part,
            "store_step": completed[(root_id, part)].store_step,
            "buffer_id": completed[(root_id, part)].buffer_id,
            "item_id": completed[(root_id, part)].item_id,
            "version": completed[(root_id, part)].version,
        }
        for root_id, part in sorted(completed)
    ]:
        raise FormatError("switch snapshot completions are not ordered")
    return completed


def _validate_switch_history(store, routes: dict[str, str], completed: dict, value: dict) -> None:
    chain = store.chain
    baseline_length = value["baseline_chain_length"]
    if baseline_length > len(chain):
        raise FormatError("switch snapshot baseline chain length exceeds the store chain")
    baseline_head = chain[baseline_length - 1].entry_sha256 if baseline_length else GENESIS_SHA256
    if baseline_head != value["baseline_chain_head_sha256"]:
        raise FormatError("switch snapshot baseline chain head does not match the store chain")
    baseline_step = value["baseline_store_step"]
    if (
        baseline_step > store.current_step
        or (baseline_length and chain[baseline_length - 1].step > baseline_step)
    ):
        raise FormatError("switch snapshot baseline store step is inconsistent")
    if any(completion.store_step < baseline_step for completion in completed.values()):
        raise FormatError("switch completion predates the baseline store step")

    completion_steps = {completion.store_step for completion in completed.values()}
    expected_step_count = store.current_step - baseline_step
    observed_step_count = sum(
        1 for step in completion_steps if baseline_step < step <= store.current_step
    )
    if observed_step_count != expected_step_count:
        raise FormatError("switch snapshot is missing completed observation steps")

    root_parts: dict[str, list[int]] = {}
    groups: dict[str, list[tuple[str, int, Any]]] = {}
    for (root_id, part), completion in completed.items():
        root_parts.setdefault(root_id, []).append(part)
        if completion.buffer_id is not None:
            groups.setdefault(completion.buffer_id, []).append((root_id, part, completion))
    for parts in root_parts.values():
        if any(actual != expected for expected, actual in enumerate(sorted(parts), 1)):
            raise FormatError("switch completed part numbers are not contiguous")

    suffix = chain[baseline_length:]
    expected_routes: dict[str, str] = {}
    matched_buffers: set[str] = set()
    buffer_item_creation: dict[str, tuple[str, int, int]] = {}
    created_events = []
    for entry in suffix:
        if entry.event in {"add", "spawn_child"}:
            created_events.append(entry)
            if entry.event == "add":
                roots = set(entry.after_source_root_ids or ())
                if not roots:
                    raise FormatError("switch formation add has no source roots")
                candidates = []
                for buffer_id, rows in groups.items():
                    rows_for_item = [
                        (root_id, part, completion)
                        for root_id, part, completion in rows
                        if completion.item_id == entry.item_id
                        and completion.version == entry.after_version
                    ]
                    if (
                        rows_for_item
                        and len(rows_for_item) == len(rows)
                        and {root_id for root_id, _part, _completion in rows_for_item} == roots
                        and all(
                            completion.store_step <= entry.step
                            for _root, _part, completion in rows_for_item
                        )
                    ):
                        candidates.append((buffer_id, rows_for_item))
                if len(candidates) != 1:
                    raise FormatError("switch formation add does not match one completed buffer")
                buffer_id, rows_for_item = candidates[0]
                if buffer_id in matched_buffers:
                    raise FormatError("switch completed buffer matches multiple formation adds")
                match = re.fullmatch(r"buffer-([1-9][0-9]*)", buffer_id)
                if match is None:
                    raise FormatError("switch formation buffer ID is invalid")
                expected_route = f"route-{match.group(1)}"
                if routes.get(entry.item_id) != expected_route:
                    raise FormatError("switch formation route does not match its buffer")
                expected_routes[entry.item_id] = expected_route
                matched_buffers.add(buffer_id)
                buffer_item_creation[buffer_id] = (entry.item_id, entry.after_version, entry.step)
            else:
                meta = store.get_meta(entry.item_id)
                parent_id = meta.lineage.parent_item_id
                if parent_id is None:
                    raise FormatError("switch child item has no parent")
                expected_route = routes.get(parent_id, f"item-{parent_id}")
                if routes.get(entry.item_id) != expected_route:
                    raise FormatError("switch child route does not inherit its parent route")
                expected_routes[entry.item_id] = expected_route

        if entry.event in {"commit", "spawn_child"}:
            matches = [
                completion
                for (root_id, _part), completion in completed.items()
                if root_id == entry.root_id
                and completion.store_step == entry.step
                and completion.item_id == entry.item_id
                and completion.version == entry.after_version
                and completion.buffer_id is None
            ]
            if len(matches) != 1:
                raise FormatError("switch publication does not match one completed root slot")
        elif entry.event == "use":
            matches = [
                completion
                for completion in completed.values()
                if completion.store_step == entry.step
                and completion.item_id == entry.item_id
                and completion.version == entry.after_version
                and completion.buffer_id is None
            ]
            if not matches:
                raise FormatError("switch use does not match a completed item/version/step slot")

    if set(groups) != matched_buffers:
        raise FormatError("switch completed buffers do not match store formation adds")
    if set(routes) != set(expected_routes):
        raise FormatError("switch routes do not match completed formation and child items")

    version_history: dict[str, set[tuple[int, int]]] = {}
    for entry in chain:
        if entry.event in {"add", "spawn_child", "commit"}:
            version_history.setdefault(entry.item_id, set()).add((entry.after_version, entry.step))
    for (_root_id, _part), completion in completed.items():
        if completion.item_id is None:
            continue
        present_by_step = any(
            version == completion.version and step <= completion.store_step
            for version, step in version_history.get(completion.item_id, ())
        )
        if not present_by_step and completion.buffer_id is not None:
            creation = buffer_item_creation.get(completion.buffer_id)
            present_by_step = bool(
                creation is not None
                and creation[0] == completion.item_id
                and creation[1] == completion.version
                and creation[2] >= completion.store_step
            )
        if not present_by_step:
            raise FormatError("switch completion references an item version absent at its store step")

    created_ids = {entry.item_id for entry in created_events}
    baseline_ids = set(store.item_ids()) - created_ids
    item_counter = 1
    for entry in created_events:
        while f"schema-{item_counter}" in baseline_ids:
            item_counter += 1
        if entry.item_id != f"schema-{item_counter}":
            raise FormatError("switch item allocator does not match store publications")
        item_counter += 1
    if value["next_item"] != item_counter:
        raise FormatError("switch next_item does not match store publications")

    buffer_numbers = sorted(
        int(match.group(1))
        for buffer_id in groups
        if (match := re.fullmatch(r"buffer-([1-9][0-9]*)", buffer_id)) is not None
    )
    buffer_counter = 1
    for number in buffer_numbers:
        if number != buffer_counter:
            raise FormatError("switch buffer allocator does not match completed buffers")
        buffer_counter += 1
    if value["next_buffer"] != buffer_counter:
        raise FormatError("switch next_buffer does not match completed buffers")
    # Formation route IDs share the same sequence as buffer IDs.


def load_bundle(
    source_dir: str | os.PathLike,
    backend: TorchBackend,
    config: SwitchConfig,
    *,
    meter: MeterRecorder,
    clock: SegmentClock,
    observe_calls,
    observe_rows,
    archive_dir: str | os.PathLike | None = None,
    engine_type=SwitchEngine,
) -> SwitchEngine:
    _require_canonical_config(config)
    source = Path(source_dir)
    try:
        if source.is_symlink() or not source.is_dir() or set(path.name for path in source.iterdir()) != {
            _SWITCH_NAME, _STORE_NAME,
        }:
            raise FormatError("bundle must contain only switch.json and store")
        switch_path = source / _SWITCH_NAME
        raw = _file_bytes(switch_path, "switch snapshot")
        value = _check_snapshot_record(canon.parse_json(raw), config)
        store_path = source / _STORE_NAME
        if store_path.is_symlink() or not store_path.is_dir():
            raise FormatError("bundle store must be a directory")
        store_state = _file_bytes(store_path / "store_state.json", "store state")
    except OSError as error:
        raise FormatError("bundle is missing or unreadable") from error
    if hashlib.sha256(store_state).hexdigest() != value["store_state_sha256"]:
        raise FormatError("store state bytes do not match the switch snapshot")
    _signature_layout(backend, config.signature)
    prepare_probes(backend, config.probe_pairs, config.probe_sha256)

    requested_archive = None if archive_dir is None else Path(archive_dir)
    if requested_archive is not None:
        if _overlaps(source, requested_archive):
            raise FormatError("bundle and live archive directories must not overlap")
        if requested_archive.exists() and (
            requested_archive.is_symlink() or not requested_archive.is_dir()
            or any(requested_archive.iterdir())
        ):
            raise FormatError("live archive target must be absent or an empty directory")
        requested_archive.parent.mkdir(parents=True, exist_ok=True)
        staging_archive = Path(tempfile.mkdtemp(
            prefix=f".{requested_archive.name}.", dir=requested_archive.parent,
        ))
    else:
        staging_archive = Path(tempfile.mkdtemp(prefix="fcl-switch-archive-"))
    try:
        store = load_store(store_path, archive_dir=staging_archive)
        digest = canon.hash_obj(store.digest_part())
        if digest != value["store_digest_sha256"]:
            raise FormatError("restored store digest does not match the switch snapshot")
        routes = _restore_routes(store, value["routes"])
        completed = _restore_completed(store, value["completed"])
        _validate_switch_history(store, routes, completed, value)
        binding = SignatureBinding(
            **{name: value[name] for name in _SIGNATURE_FIELDS},
            store_digest_sha256=digest,
        )
        engine = engine_type(
            backend,
            config,
            SwitchBundle(store=store, binding=binding),
            meter=meter,
            clock=clock,
            observe_calls=observe_calls,
            observe_rows=observe_rows,
        )
        engine._routes = routes
        engine._completed = completed
        engine._closed_buffers = {
            item.buffer_id: item.item_id
            for item in completed.values()
            if item.buffer_id is not None and item.item_id is not None
        }
        engine._next_buffer = value["next_buffer"]
        engine._next_item = value["next_item"]
        engine._baseline_chain_length = value["baseline_chain_length"]
        engine._baseline_chain_head_sha256 = value["baseline_chain_head_sha256"]
        engine._baseline_store_step = value["baseline_store_step"]
        engine._initial_roots = engine._store_roots()
        engine._known_roots = set(engine._initial_roots)
        engine._records.clear()
        engine._record_seq = 1
        engine._arm_manifest = engine._make_arm_manifest()
        engine._append_record({
            "record_type": "arm",
            "manifest": engine._arm_manifest,
            "root_ids": list(engine._initial_roots),
        })
        if _file_bytes(switch_path, "switch snapshot") != raw:
            raise FormatError("switch snapshot changed during restore")
        if _file_bytes(store_path / "store_state.json", "store state") != store_state:
            raise FormatError("store state changed during restore")
        if requested_archive is not None:
            _sync_directory(requested_archive.parent)
            os.replace(staging_archive, requested_archive)
            store._tiers.archive_dir = requested_archive.absolute()
        return engine
    except BaseException:
        if staging_archive.exists():
            shutil.rmtree(staging_archive, ignore_errors=True)
        raise

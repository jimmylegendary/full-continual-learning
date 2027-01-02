"""Evaluator-side projections and metrics for context-switch diagnostics.

Learner inputs are represented separately from labels and traces.  Replay
callbacks receive only :class:`LearnerObservation`; evaluator labels never
cross that boundary.  This module deliberately consumes already-materialized
rows and does not import data-generation or oracle modules.
"""

from __future__ import annotations

import csv
import bisect
import hashlib
import io
import json
import math
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from itertools import product
from pathlib import Path
from typing import Any, Literal
import weakref

from fcl.contracts.errors import FormatError
from fcl.model.contracts.judging import ContextLabel, Judged, JudgeScore, context_labels, score_judged

SignalName = Literal["f", "G", "z"]
SignalDirection = Literal["higher-positive"]
ContextCaseName = Literal["form", "accommodate", "assimilate", "none"]
_SIGNALS: tuple[SignalName, ...] = ("f", "G", "z")
_STRATA = frozenset({"name-removal", "neighbour", "remaining"})
_BOUNDARY_KINDS = frozenset({"switch", "return"})
_QUANTILES = (0.10, 0.25, 0.50, 0.75, 0.90)
DIAGNOSTICS_RULE_VERSION = "switch-diagnostics/v2"


def _field(value: Any, name: str, default: Any = None) -> Any:
    if isinstance(value, Mapping):
        return value.get(name, default)
    return getattr(value, name, default)


def _finite_optional(name: str, value: Any, *, fit: bool = False) -> float | None:
    if value is None:
        return None
    try:
        valid = type(value) in (int, float) and math.isfinite(value)
    except (TypeError, OverflowError):
        valid = False
    if not valid:
        raise FormatError(f"{name} must be a finite number or null")
    result = float(value)
    if fit and abs(result) > 1.0 + 1e-6:
        raise FormatError(f"{name} has an absolute value greater than 1.0 + 1e-6")
    return result


@dataclass(frozen=True, kw_only=True)
class LearnerObservation:
    """One public input record. It contains no evaluator label or oracle field."""

    piece_id: str
    root_id: str | None
    part: int
    text: str
    rendering: Literal["obs", "doc"] = "obs"
    ordinal: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.piece_id, str) or not self.piece_id:
            raise FormatError("piece_id must be non-empty text")
        if self.root_id is not None and (not isinstance(self.root_id, str) or not self.root_id):
            raise FormatError("root_id must be non-empty text or null")
        if type(self.part) is not int or self.part < 1:
            raise FormatError("part must be a positive integer")
        if not isinstance(self.text, str):
            raise FormatError("text must be a string")
        if self.rendering not in ("obs", "doc"):
            raise FormatError("rendering must be obs or doc")
        if self.ordinal is not None and (type(self.ordinal) is not int or self.ordinal < 1):
            raise FormatError("ordinal must be a positive integer or null")


@dataclass(frozen=True, kw_only=True)
class ObsEvidence:
    """Evaluator-only join of public input, context label, and learner trace."""

    world_hash: str
    variant_hash: str
    observation: LearnerObservation
    label: ContextLabel | None
    trace: Any | None
    stratum: str = "remaining"
    selected_id: str | None = None
    stage: str | None = None
    route_id: str | None = None
    boundary: str | None = None
    excluded_reason: str | None = None


@dataclass(frozen=True, kw_only=True)
class SignalRow:
    """One signal for one eligible observation, or a reasoned missing value."""

    run_id: str
    split: str
    world_hash: str
    variant_hash: str
    rendering: str
    tier: str
    m: int
    stratum: str
    panel: str
    signal: SignalName
    piece_id: str
    part: int
    value: float | None
    direction: SignalDirection = "higher-positive"
    status: str = "OK"
    reason: str | None = None
    stage: str | None = None
    selected_id: str | None = None
    case: str | None = None
    predicted_case: str | None = None
    ordinal: int | None = None
    context_pair: tuple[str, str] | None = None

    def __post_init__(self) -> None:
        if self.signal not in _SIGNALS:
            raise FormatError("signal must be f, G, or z")
        if self.m < 1 or type(self.m) is not int:
            raise FormatError("m must be a positive integer")
        if self.case is not None and self.case not in ("form", "accommodate", "assimilate", "none"):
            raise FormatError("case must be form, accommodate, assimilate, or none")
        if self.context_pair is not None and (
            not isinstance(self.context_pair, tuple)
            or len(self.context_pair) != 2
            or any(type(value) is not str or not value for value in self.context_pair)
        ):
            raise FormatError("context_pair must contain two non-empty context IDs")
        _finite_optional(self.signal, self.value, fit=self.signal == "f")
        if (self.value is None) != (self.status != "OK"):
            raise FormatError("a null value needs a non-OK status and a finite value needs OK")


@dataclass(frozen=True, kw_only=True)
class ProjectionResult:
    evidence: tuple[ObsEvidence, ...]
    signal_rows: tuple[SignalRow, ...]
    judged: tuple[Judged, ...]
    score: JudgeScore | None
    neutral_piece_ids: tuple[str, ...]
    after_form_piece_ids: tuple[str, ...]
    doc_traces: tuple[tuple[str, int, Any], ...]
    label_join_status: str
    label_join_reason: str | None = None
    doc_label_join_status: str = "NOT RUN"
    trace_join_status: str = "NOT RUN"
    trace_join_reason: str | None = None
    missing_trace_piece_ids: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class AucResult:
    signal: SignalName
    stratum: str
    panel: str
    world_hash: str | None
    variant_hash: str | None
    n_positive: int
    n_negative: int
    finite_positive: int
    finite_negative: int
    missing_positive: int
    missing_negative: int
    wins: int
    ties: int
    losses: int
    missing_reasons: tuple[tuple[str, int], ...]
    missing_positive_reasons: tuple[tuple[str, int], ...]
    missing_negative_reasons: tuple[tuple[str, int], ...]
    auc: float | None
    status: str
    reason: str | None = None


def _empty_auc_result(signal: SignalName, *, stratum: str, panel: str, reason: str) -> AucResult:
    return AucResult(
        signal=signal, stratum=stratum, panel=panel, world_hash=None, variant_hash=None,
        n_positive=0, n_negative=0, finite_positive=0, finite_negative=0,
        missing_positive=0, missing_negative=0, wins=0, ties=0, losses=0,
        missing_reasons=(), missing_positive_reasons=(), missing_negative_reasons=(), auc=None,
        status="NOT RUN", reason=reason,
    )


@dataclass(frozen=True, kw_only=True)
class AucAggregate:
    per_world: tuple[AucResult, ...]
    eligible_world_count: int
    mean_world_auc: float | None
    pooled: AucResult
    deduplicated_rows: tuple[SignalRow, ...]
    metrics: tuple[SignalMetricRow, ...] = ()


@dataclass(frozen=True, kw_only=True)
class MarginStats:
    count: int
    missing_count: int
    minimum: float | None
    maximum: float | None
    mean: float | None
    values: tuple[float, ...]


@dataclass(frozen=True, kw_only=True)
class SignalMetricRow:
    """A group-level metric row with its complete diagnostic identity."""

    run_id: str
    split: str
    rendering: str
    tier: str
    m: int
    stratum: str
    panel: str
    signal: SignalName
    world_hash: str | None
    variant_hash: str | None
    n_positive: int
    n_negative: int
    finite_positive: int
    finite_negative: int
    missing_positive: int
    missing_negative: int
    wins: int
    ties: int
    losses: int
    missing_reasons: tuple[tuple[str, int], ...]
    missing_positive_reasons: tuple[tuple[str, int], ...]
    missing_negative_reasons: tuple[tuple[str, int], ...]
    eligible_world_count: int
    mean_world_auc: float | None
    auc: float | None
    status: str
    reason: str | None


@dataclass(frozen=True, kw_only=True)
class BoundaryEvent:
    index: int
    kind: str
    route_id: str | None = None

    def __post_init__(self) -> None:
        if type(self.index) is not int or self.index < 1:
            raise FormatError("boundary index must be a positive integer")
        if self.kind not in ("open", "switch", "return"):
            raise FormatError("boundary kind must be open, switch, or return")


@dataclass(frozen=True, kw_only=True)
class BoundaryCounts:
    kind: str
    gold_count: int
    predicted_count: int
    tp: int
    fp: int
    fn: int
    precision: float | None
    recall: float | None
    pairs: tuple[tuple[int, int, int], ...]  # gold index, predicted index, pred - gold


@dataclass(frozen=True, kw_only=True)
class BoundaryResult:
    by_kind: tuple[BoundaryCounts, ...]
    missing_route_indices: tuple[int, ...] = ()
    open_gold_count: int = 0
    open_predicted_count: int = 0
    events: tuple[BoundaryEvent, ...] = ()

    @property
    def total(self) -> BoundaryCounts:
        switch, returned = self.by_kind
        tp = switch.tp + returned.tp
        fp = switch.fp + returned.fp
        fn = switch.fn + returned.fn
        return BoundaryCounts(
            kind="switch+return", gold_count=switch.gold_count + returned.gold_count,
            predicted_count=switch.predicted_count + returned.predicted_count,
            tp=tp, fp=fp, fn=fn,
            precision=tp / (tp + fp) if tp + fp else None,
            recall=tp / (tp + fn) if tp + fn else None,
            pairs=tuple(sorted(switch.pairs + returned.pairs)),
        )


@dataclass(frozen=True, kw_only=True)
class ThresholdTuple:
    tau_f: float
    tau_g: float
    tau_z: float


@dataclass(frozen=True, kw_only=True)
class CalibrationCandidate:
    thresholds: ThresholdTuple
    macro_f1: float | None
    status: str
    reason: str | None = None


@dataclass(frozen=True, kw_only=True)
class QuestionCalibration:
    tau_f_q: float | None
    tau_a: float | None
    f1: float | None
    balanced_answer_score: float | None
    status: str
    reason: str | None = None


@dataclass(frozen=True, kw_only=True)
class QuestionAnswerOutcome:
    """One actual answer/hold result produced at a fixed tau_f_q/tau_a pair."""

    answerable: bool
    unknown: bool
    answered_correct: bool
    held: bool
    hold_appropriate: bool

    def __post_init__(self) -> None:
        if any(type(value) is not bool for value in (
            self.answerable, self.unknown, self.answered_correct, self.held, self.hold_appropriate,
        )):
            raise FormatError("question outcome fields must be bool")
        if self.answerable and self.unknown:
            raise FormatError("question outcome cannot be both answerable and unknown")


@dataclass(frozen=True, kw_only=True)
class CalibrationArtifact:
    rule_version: str
    split: str
    candidates: tuple[CalibrationCandidate, ...]
    selected: ThresholdTuple | None
    question: QuestionCalibration | None
    status: str
    reason: str | None
    world_hashes: tuple[str, ...] = ()
    tokenizer_hash: str | None = None
    ref_mean_hash: str | None = None
    sample_policy: str = "dev-A-nearest-rank-10-25-50-75-90"
    seed: int | str | None = None
    global_mean: float | None = None
    global_std: float | None = None
    ref_mean_population_hash: str | None = None

    def __post_init__(self) -> None:
        if type(self.sample_policy) is not str or not self.sample_policy:
            raise FormatError("sample_policy must be non-empty text")
        if any(type(value) is not str or not value for value in self.world_hashes):
            raise FormatError("world_hashes must contain nonempty strings")
        if len(set(self.world_hashes)) != len(self.world_hashes):
            raise FormatError("world_hashes must be unique")
        if self.seed is not None and not (
            (type(self.seed) is int and self.seed >= 0)
            or (type(self.seed) is str and bool(self.seed))
        ):
            raise FormatError("seed must be a nonnegative integer, nonempty string, or null")
        for name in ("global_mean", "global_std"):
            value = _finite_optional(name, getattr(self, name))
            if name == "global_std" and value is not None and value < 0:
                raise FormatError("global_std must be nonnegative")
        if self.ref_mean_population_hash is not None:
            value = self.ref_mean_population_hash
            if type(value) is not str or len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
                raise FormatError("ref_mean_population_hash must be a lowercase SHA-256 hash")

    @property
    def sha256(self) -> str:
        data = json.dumps(_artifact_dict(self), allow_nan=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(data.encode("utf-8")).hexdigest()

    @property
    def threshold_sha256(self) -> str:
        data = json.dumps({
            "rule_version": self.rule_version,
            "selected": None if self.selected is None else asdict(self.selected),
            "question": None if self.question is None else asdict(self.question),
        }, allow_nan=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(data.encode("utf-8")).hexdigest()


@dataclass(frozen=True, kw_only=True)
class DevBResult:
    artifact_sha256: str
    threshold_sha256: str
    split: str
    result: Any
    status: str


@dataclass(frozen=True, kw_only=True)
class CalibrationWorld:
    world_hash: str
    observations: tuple[LearnerObservation, ...]
    labels: tuple[ContextLabel, ...]

    def __post_init__(self) -> None:
        obs = tuple(_as_observation(value) for value in self.observations)
        obs_only = tuple(item for item in obs if item.rendering == "obs" and item.part == 1)
        if tuple(label.piece_id for label in self.labels) != tuple(item.piece_id for item in obs_only):
            raise FormatError("calibration world labels must match its full part=1 obs stream")
        _label_tuple(self.labels)


def mutually_exclusive_stratum(*, cue_removed: bool = False, neighbour: bool = False) -> str:
    """Apply the fixed precedence: name removal, other neighbour, remaining."""
    if type(cue_removed) is not bool or type(neighbour) is not bool:
        raise FormatError("stratum flags must be booleans")
    if cue_removed:
        return "name-removal"
    if neighbour:
        return "neighbour"
    return "remaining"


def _as_observation(value: LearnerObservation | Mapping[str, Any]) -> LearnerObservation:
    if isinstance(value, LearnerObservation):
        return value
    if not isinstance(value, Mapping):
        raise FormatError("observations must be LearnerObservation or mappings")
    try:
        return LearnerObservation(
            piece_id=value["piece_id"], root_id=value.get("root_id"), part=value.get("part", 1),
            text=value.get("text", ""), rendering=value.get("rendering", "obs"),
            ordinal=value.get("ordinal"),
        )
    except KeyError as error:
        raise FormatError(f"observation is missing {error.args[0]}") from error


def context_labels_from_records(records: Sequence[Mapping[str, Any]]) -> tuple[ContextLabel, ...]:
    """Project checked raw piece-label records to context-unit labels only."""
    return context_labels(records)


def _has_field(value: Any, name: str) -> bool:
    return name in value if isinstance(value, Mapping) else hasattr(value, name)


def _identity_field(value: Any, name: str) -> tuple[bool, Any]:
    if isinstance(value, Mapping):
        return (name in value, value.get(name))
    return (hasattr(value, name), getattr(value, name, None))


def _trace_values(
    traces: Mapping[Any, Any] | Sequence[Any] | None,
    observations: Sequence[LearnerObservation],
) -> tuple[tuple[Any | None, ...], str, str | None, tuple[str, ...]]:
    """Align a trace row for every input; omitted mapping keys are explicit gaps."""
    if traces is None:
        missing = tuple(row.piece_id for row in observations)
        return (tuple(None for _ in observations), "NOT RUN", "traces were not supplied", missing)
    if isinstance(traces, Mapping):
        aligned: list[Any | None] = [None] * len(observations)
        assigned: set[int] = set()
        by_piece: dict[str, list[int]] = defaultdict(list)
        by_identity: dict[tuple[str, int], list[int]] = defaultdict(list)
        for index, row in enumerate(observations):
            by_piece[row.piece_id].append(index)
            by_identity[(row.piece_id, row.part)].append(index)
        for key, value in traces.items():
            if type(key) is str:
                indexes = by_piece.get(key, [])
            elif (
                isinstance(key, tuple) and len(key) == 2
                and type(key[0]) is str and type(key[1]) is int
            ):
                indexes = by_identity.get(key, [])
            else:
                raise FormatError("trace mapping keys must be piece IDs or (piece ID, part) pairs")
            if len(indexes) != 1:
                raise FormatError("trace mapping key is unknown or ambiguous")
            index = indexes[0]
            if index in assigned:
                raise FormatError("trace mapping assigns more than one row to an observation")
            assigned.add(index)
            aligned[index] = value
        missing = tuple(
            row.piece_id for index, row in enumerate(observations)
            if index not in assigned or aligned[index] is None
        )
        status = "PARTIAL" if missing else "OK"
        reason = "one or more keyed trace rows were omitted" if missing else None
    else:
        if isinstance(traces, (str, bytes, bytearray)) or not isinstance(traces, Sequence):
            raise FormatError("traces must be a sequence, a keyed mapping, or null")
        if len(traces) != len(observations):
            raise FormatError("trace sequence must contain one row per observation")
        aligned = list(traces)
        missing = tuple(
            row.piece_id for row, trace in zip(observations, aligned, strict=True) if trace is None
        )
        status = "PARTIAL" if missing else "OK"
        reason = "one or more trace rows were explicitly omitted" if missing else None

    minimal_seen = False
    for observation, trace in zip(observations, aligned, strict=True):
        if trace is None:
            continue
        minimal_seen |= _validate_trace_identity(trace, observation)
    if not missing and minimal_seen:
        status, reason = "MINIMAL", "identity-free minimal fixture trace rows"
    return tuple(aligned), status, reason, missing


def _validate_trace_identity(trace: Any, observation: LearnerObservation) -> bool:
    """Check every available identity on a trace row, including nested parts."""
    if isinstance(trace, Mapping) and "fixture_kind" in trace:
        if trace.get("fixture_kind") != "minimal":
            raise FormatError("trace fixture_kind is not recognized")
        if any(_has_field(trace, name) for name in ("piece_id", "root_id", "part", "judge", "call_span", "parts")):
            raise FormatError("minimal fixture trace cannot also contain runtime identity fields")
        return True

    def checked_fields(value: Any, *, expected_part: int | None) -> dict[str, Any]:
        checked = {}
        for name in ("piece_id", "root_id", "part"):
            present, item = _identity_field(value, name)
            if not present or item is None:
                continue
            if name == "piece_id":
                if type(item) is not str or item != observation.piece_id:
                    raise FormatError("trace piece_id does not match its observation")
            elif name == "root_id":
                if type(item) is not str or (
                    observation.root_id is not None and item != observation.root_id
                ):
                    raise FormatError("trace root_id does not match its observation")
            elif type(item) is not int or item < 1 or (
                expected_part is not None and item != expected_part
            ):
                raise FormatError("trace part does not match its observation")
            checked[name] = item
        return checked

    def merge_fields(target: dict[str, Any], source: Mapping[str, Any], *, part: bool = True) -> None:
        for name, value in source.items():
            if name == "part" and not part:
                continue
            previous = target.get(name)
            if previous is not None and previous != value:
                raise FormatError(f"trace {name} identities disagree")
            target[name] = value

    parts_present, parts = _identity_field(trace, "parts")
    outer = checked_fields(trace, expected_part=observation.part)
    if not parts_present:
        span_present, span = _identity_field(trace, "call_span")
        if span_present:
            span_fields = checked_fields(span, expected_part=observation.part)
            if "part" not in span_fields:
                raise FormatError("trace call span is missing part identity")
            merge_fields(outer, span_fields)
        judge_present, judge = _identity_field(trace, "judge")
        if judge_present and judge is not None:
            judge_fields = checked_fields(judge, expected_part=observation.part)
            merge_fields(outer, judge_fields)
        if "piece_id" not in outer or "part" not in outer:
            raise FormatError("trace row needs actual piece and part identities")
        return False

    if isinstance(parts, (str, bytes, bytearray)) or not isinstance(parts, Sequence):
        raise FormatError("trace parts must be a sequence")
    nested_numbers: set[int] = set()
    for nested in parts:
        nested_fields = checked_fields(nested, expected_part=None)
        span_present, span = _identity_field(nested, "call_span")
        if span_present:
            span_fields = checked_fields(span, expected_part=None)
            if "part" not in span_fields:
                raise FormatError("trace call span is missing part identity")
            merge_fields(nested_fields, span_fields)
        judge_present, judge = _identity_field(nested, "judge")
        if judge_present and judge is not None:
            merge_fields(nested_fields, checked_fields(judge, expected_part=None))
        if "part" not in nested_fields:
            raise FormatError("nested trace row needs a part identity")
        if nested_fields["part"] in nested_numbers:
            raise FormatError("trace repeats a part identity")
        nested_numbers.add(nested_fields["part"])
        merge_fields(outer, nested_fields, part=False)
    if observation.part not in nested_numbers:
        raise FormatError("trace does not contain the observed part")
    if observation.rendering == "obs" and nested_numbers != {observation.part}:
        raise FormatError("observation trace contains an extra part")
    if "piece_id" not in outer:
        raise FormatError("trace row has no piece identity")
    return False


def _trace_part(trace: Any, observation: LearnerObservation) -> Any:
    if trace is None:
        return None
    parts_present, parts = _identity_field(trace, "parts")
    if not parts_present:
        return trace
    matches = []
    for part in parts:
        span_present, span = _identity_field(part, "call_span")
        part_number = _field(span, "part") if span_present else _field(part, "part")
        if part_number is None:
            judge = _field(part, "judge")
            part_number = _field(judge, "part")
        if part_number == observation.part:
            matches.append(part)
    return matches[0] if len(matches) == 1 else None


def _trace_piece_id(trace: Any) -> str | None:
    present, piece_id = _identity_field(trace, "piece_id")
    if present and type(piece_id) is str:
        return piece_id
    judge = _judge(trace)
    present, piece_id = _identity_field(judge, "piece_id")
    return piece_id if present and type(piece_id) is str else None


def _judge(trace: Any) -> Any | None:
    if trace is None:
        return None
    if isinstance(trace, Mapping):
        if "judge" in trace:
            return trace.get("judge")
        parts = trace.get("parts")
        if isinstance(parts, Sequence) and not isinstance(parts, (str, bytes, bytearray)) and len(parts) == 1:
            return _judge(parts[0])
        return trace
    return getattr(trace, "judge", trace)


def _trace_value(trace: Any, name: str, default: Any = None) -> Any:
    return _field(trace, name, default)


def _candidate_evidence(trace: Any) -> tuple[Any, ...]:
    value = _trace_value(trace, "candidate_evidence", ())
    if value is None:
        return ()
    try:
        return tuple(value)
    except TypeError:
        raise FormatError("candidate_evidence must be a sequence") from None


def _selected_stage(trace: Any, judge: Any, selected_id: str | None) -> tuple[str | None, str | None]:
    evidence = _candidate_evidence(trace)
    if selected_id is None:
        selected_id = _trace_value(trace, "selected_item_id") or _trace_value(judge, "loaded_item_id")
    gain = _trace_value(judge, "gain")
    surprise = _trace_value(judge, "surprise")
    selected = None
    if selected_id is not None:
        selected = next((row for row in evidence if _trace_value(row, "item_id") == selected_id), None)
    if selected is None and evidence:
        if gain is not None:
            selected = next(
                (row for row in evidence if _trace_value(row, "gain") == gain
                 and _trace_value(row, "surprise") == surprise),
                None,
            )
        if selected is None and _trace_value(judge, "case") == "accommodate" and gain is None:
            selected = next((row for row in evidence if _trace_value(row, "stage") == "baseline"), None)
        if selected is None:
            verified = [row for row in evidence if _trace_value(row, "stage", "unverified") != "unverified"]
            selected = max(verified, key=lambda row: _trace_value(row, "gain", float("-inf"))) if verified else evidence[0]
    if selected is not None:
        selected_id = _trace_value(selected, "item_id", selected_id)
        stage = _trace_value(selected, "stage")
        if stage is not None:
            return selected_id, str(stage)
    return selected_id, "baseline" if gain is None and surprise is not None else None


def _value_from_trace(trace: Any, judge: Any, signal: SignalName) -> float | None:
    if signal == "f":
        value = _trace_value(judge, "fit")
        if value is None:
            candidates = _trace_value(judge, "candidates", ())
            if candidates:
                value = _trace_value(candidates[0], "fit")
        return _finite_optional("fit", value, fit=True)
    if signal == "G":
        return _finite_optional("gain", _trace_value(judge, "gain"))
    return _finite_optional("surprise", _trace_value(judge, "surprise"))


def _signal_missing_reason(
    trace: Any, judge: Any, signal: SignalName, stage: str | None, selected_id: str | None,
) -> str:
    if trace is None or judge is None:
        return "missing_trace"
    candidates = _trace_value(judge, "candidates", ()) or ()
    if signal == "f":
        return "empty_candidates" if not candidates else "rank_one_fit_missing"
    if not candidates:
        return "empty_candidates"
    evidence = _candidate_evidence(trace)
    selected = next((row for row in evidence if _trace_value(row, "item_id") == selected_id), None)
    if selected is None:
        return "selected_candidate_unavailable"
    if _trace_value(selected, "stage", "unverified") == "unverified":
        return "unverified_candidate"
    if signal == "G" and stage == "baseline" and bool(_trace_value(selected, "consolidated", False)):
        return "consolidated_baseline_has_no_gain"
    return "selected_signal_missing"


def _label_case(label: ContextLabel) -> str:
    case = label.case.case
    if case not in ("form", "accommodate", "assimilate", "none"):
        raise FormatError("ContextLabel has an unsupported case")
    return case


def _seen_context(labels: Sequence[ContextLabel], m: int) -> tuple[list[int], list[int]]:
    counts: Counter[str] = Counter()
    neutral: list[int] = []
    after_form: list[int] = []
    for index, label in enumerate(labels):
        counts[label.context] += 1
        if _label_case(label) == "none":
            neutral.append(index)
        elif 2 <= counts[label.context] <= m:
            after_form.append(index)
    return neutral, after_form


def project_observations(
    world_hash: str,
    variant_hash: str,
    observations: Sequence[LearnerObservation | Mapping[str, Any]],
    labels: Sequence[ContextLabel | Mapping[str, Any]] | Mapping[str, ContextLabel | Mapping[str, Any]],
    traces: Mapping[str, Any] | Sequence[Any] | None,
    *,
    run_id: str = "run",
    split: str = "dev",
    tier: str = "base",
    m: int = 3,
    strata: Mapping[str, str | Sequence[str]] | None = None,
    selected_ids: Mapping[str, str | None] | None = None,
    stages: Mapping[str, str | None] | None = None,
    route_ids: Mapping[str, str | None] | None = None,
    oracle_boundaries: Mapping[str, str] | None = None,
) -> ProjectionResult:
    """Join full ordered obs labels to traces and export eligible f/G/z rows.

    Observations are passed to replay by a caller before labels are joined. The
    diagnostic output keeps doc traces, but its gold join is explicitly NOT RUN.
    Only part=1 obs rows enter the full-stream score and signal strata.
    """
    if type(m) is not int or m < 1:
        raise FormatError("m must be a positive integer")
    obs_unindexed = tuple(_as_observation(value) for value in observations)
    obs = tuple(
        item if item.ordinal is not None else replace(item, ordinal=index + 1)
        for index, item in enumerate(obs_unindexed)
    )
    trace_rows, trace_join_status, trace_join_reason, missing_trace_piece_ids = _trace_values(traces, obs)
    identities = [(item.rendering, item.piece_id, item.part) for item in obs]
    if len(set(identities)) != len(identities):
        raise FormatError("observations contain a duplicate rendering/piece_id/part")
    if isinstance(labels, Mapping):
        raw_label_values = tuple(labels.values())
    else:
        raw_label_values = tuple(labels)
    if raw_label_values and not all(isinstance(value, ContextLabel) for value in raw_label_values):
        if not all(isinstance(value, Mapping) for value in raw_label_values):
            raise FormatError("labels must be ContextLabel values or checked raw label records")
        raw_label_values = context_labels_from_records(raw_label_values)
    if isinstance(labels, Mapping):
        label_map = {label.piece_id: label for label in raw_label_values}
        ordered_labels = tuple(label_map[item.piece_id] for item in obs if item.rendering == "obs" and item.part == 1
                               if item.piece_id in label_map)
        obs_ids = tuple(item.piece_id for item in obs if item.rendering == "obs" and item.part == 1)
        if tuple(label_map.keys()) != obs_ids or len(ordered_labels) != len(obs_ids):
            raise FormatError("labels must cover all part=1 obs rows in stream order")
    else:
        ordered_labels = tuple(raw_label_values)
        obs_ids = tuple(item.piece_id for item in obs if item.rendering == "obs" and item.part == 1)
    scored_obs = tuple(item for item in obs if item.rendering == "obs" and item.part == 1)
    if len(ordered_labels) != len(scored_obs):
        raise FormatError("ContextLabel count does not match part=1 obs stream")
    for index, (item, label) in enumerate(zip(scored_obs, ordered_labels, strict=True)):
        if not isinstance(label, ContextLabel):
            raise FormatError(f"labels[{index}] must be ContextLabel")
        if label.piece_id != item.piece_id:
            raise FormatError("labels must match the full part=1 obs stream in order")

    judge_values: list[Judged] = []
    missing_judged = False
    evidence_rows: list[ObsEvidence] = []
    output_rows: list[SignalRow] = []
    neutral_idx, after_idx = _seen_context(ordered_labels, m)
    neutral_set, after_set = set(neutral_idx), set(after_idx)
    ordinal_by_id = {item.piece_id: index + 1 for index, item in enumerate(scored_obs)}
    obs_cursor = 0
    doc_traces: list[tuple[str, int, Any]] = []

    for input_index, item in enumerate(obs):
        trace = trace_rows[input_index]
        part_trace = _trace_part(trace, item)
        if item.rendering == "doc":
            doc_traces.append((item.piece_id, item.part, trace))
            continue
        if item.part != 1:
            continue
        label = ordered_labels[obs_cursor]
        local_index = obs_cursor
        obs_cursor += 1
        stratum_value: str | Sequence[str] = "remaining" if strata is None else strata.get(item.piece_id, "remaining")
        if isinstance(stratum_value, str):
            stratum = stratum_value
        else:
            candidates = tuple(stratum_value)
            if len(candidates) != 1:
                raise FormatError("strata must assign exactly one mutually exclusive stratum per piece")
            stratum = candidates[0]
        if stratum not in _STRATA:
            raise FormatError("stratum must be name-removal, neighbour, or remaining")
        judge = _judge(part_trace)
        external_selected = None if selected_ids is None else selected_ids.get(item.piece_id)
        external_stage = None if stages is None else stages.get(item.piece_id)
        selected_id, inferred_stage = _selected_stage(part_trace, judge, external_selected)
        stage = external_stage if external_stage is not None else inferred_stage
        route_id = None if route_ids is None else route_ids.get(item.piece_id)
        if route_id is None:
            route_id = _trace_value(part_trace, "route_id")
        case = None if judge is None else _trace_value(judge, "case")
        reason = None
        if local_index in neutral_set:
            reason = "neutral"
        elif local_index in after_set:
            reason = "after_form"
        row = ObsEvidence(
            world_hash=world_hash, variant_hash=variant_hash, observation=item, label=label, trace=trace,
            stratum=stratum, selected_id=selected_id, stage=stage, route_id=route_id,
            boundary=None if oracle_boundaries is None else oracle_boundaries.get(item.piece_id),
            excluded_reason=reason,
        )
        evidence_rows.append(row)
        if case in ("form", "accommodate", "assimilate"):
            piece_id = _trace_piece_id(part_trace) or _trace_piece_id(trace)
            if piece_id is None and isinstance(trace, Mapping) and trace.get("fixture_kind") == "minimal":
                piece_id = item.piece_id
            if piece_id is None:
                raise FormatError("judged trace is missing its actual piece_id")
            judge_values.append(Judged(piece_id=piece_id, case=case))
        else:
            missing_judged = True
        label_case = _label_case(label)
        if label_case not in ("form", "accommodate", "assimilate"):
            panel = "excluded-neutral"
        elif local_index in after_set:
            panel = "excluded-after-form"
        else:
            panel = "main"
        for signal in _SIGNALS:
            value = _value_from_trace(part_trace, judge, signal) if judge is not None else None
            selected_for_signal = selected_id if signal != "f" else (
                _trace_value(_trace_value(judge, "candidates", ())[0], "item_id")
                if judge is not None and _trace_value(judge, "candidates", ()) else None
            )
            stage_for_signal = stage if signal != "f" else "rank1"
            status, missing_reason = (
                ("OK", None) if value is not None
                else ("MISSING", _signal_missing_reason(part_trace, judge, signal, stage, selected_id))
            )
            output_rows.append(SignalRow(
                run_id=run_id, split=split, world_hash=world_hash, variant_hash=variant_hash,
                rendering=item.rendering, tier=tier, m=m, stratum=stratum, panel=panel,
                signal=signal, piece_id=item.piece_id, part=item.part, value=value, status=status, reason=missing_reason,
                stage=stage_for_signal, selected_id=selected_for_signal, case=label_case,
                predicted_case=case,
                ordinal=ordinal_by_id[item.piece_id],
            ))
    score: JudgeScore | None = None
    if not missing_judged and len(judge_values) == len(ordered_labels):
        score = score_judged(judge_values, ordered_labels, m=m)
        join_status, join_reason = "OK", None
    else:
        join_status, join_reason = "NOT RUN", "one or more obs traces lacks a judged case"
    return ProjectionResult(
        evidence=tuple(evidence_rows), signal_rows=tuple(output_rows), judged=tuple(judge_values), score=score,
        neutral_piece_ids=tuple(scored_obs[index].piece_id for index in neutral_idx),
        after_form_piece_ids=tuple(scored_obs[index].piece_id for index in after_idx),
        doc_traces=tuple(doc_traces), label_join_status=join_status, label_join_reason=join_reason,
        doc_label_join_status="NOT RUN", trace_join_status=trace_join_status,
        trace_join_reason=trace_join_reason, missing_trace_piece_ids=missing_trace_piece_ids,
    )


def margin_stats(evidence: Sequence[ObsEvidence]) -> MarginStats:
    """Summarize all observed first/second-candidate margins and null count."""
    values: list[float] = []
    missing = 0
    for row in evidence:
        judge = _judge(row.trace)
        margin = _finite_optional("margin", _trace_value(judge, "margin"))
        if margin is None:
            missing += 1
        else:
            values.append(margin)
    ordered = tuple(sorted(values))
    return MarginStats(
        count=len(values), missing_count=missing,
        minimum=ordered[0] if ordered else None, maximum=ordered[-1] if ordered else None,
        mean=None if not ordered else math.fsum(ordered) / len(ordered), values=ordered,
    )


def signal_stage_counts(rows: Sequence[SignalRow], signal: SignalName = "z") -> tuple[tuple[str, int, int], ...]:
    """Count finite and missing values by actual measurement stage."""
    counts: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for row in rows:
        if row.signal != signal:
            continue
        stage = row.stage or "unrecorded"
        counts[stage][0 if row.value is not None else 1] += 1
    return tuple((stage, values[0], values[1]) for stage, values in sorted(counts.items()))


def consolidated_empty_slot_z_count(evidence: Sequence[ObsEvidence]) -> int:
    """Count z values selected from consolidated items at baseline stage."""
    count = 0
    for row in evidence:
        judge = _judge(row.trace)
        if judge is None or _trace_value(judge, "surprise") is None:
            continue
        candidates = _candidate_evidence(row.trace)
        selected = next((candidate for candidate in candidates
                         if _trace_value(candidate, "item_id") == row.selected_id), None)
        if (
            selected is not None
            and bool(_trace_value(selected, "consolidated", False))
            and _trace_value(selected, "stage") == "baseline"
            and row.stage == "baseline"
        ):
            count += 1
    return count


def _positive(signal: SignalName, case: str) -> bool:
    if signal in ("f", "G"):
        return case in ("assimilate", "accommodate")
    return case in ("accommodate", "form")


def signal_auc(rows: Sequence[SignalRow], signal: SignalName | None = None) -> AucResult:
    """Compute exact rank AUROC; ties contribute one half and null stays missing."""
    selected = tuple(row for row in rows if signal is None or row.signal == signal)
    if signal is None:
        if len({row.signal for row in selected}) != 1:
            raise FormatError("signal_auc requires rows for exactly one signal")
        signal = selected[0].signal if selected else "f"
    if any(row.signal != signal for row in selected):
        raise FormatError("signal_auc cannot combine signal columns")
    group_fields = (
        "run_id", "split", "rendering", "tier", "m", "stratum", "panel", "world_hash", "variant_hash",
    )
    if len({tuple(getattr(row, name) for name in group_fields) for row in selected}) > 1:
        raise FormatError("signal_auc rows must share one diagnostic group")
    if not selected:
        return AucResult(
            signal=signal, stratum="all", panel="main", world_hash=None, variant_hash=None,
            n_positive=0, n_negative=0, finite_positive=0, finite_negative=0,
            missing_positive=0, missing_negative=0, wins=0, ties=0, losses=0,
            missing_reasons=(), missing_positive_reasons=(), missing_negative_reasons=(), auc=None,
            status="NOT RUN", reason="no rows",
        )
    if any(row.panel.startswith("excluded-") for row in selected):
        first = selected[0]
        return AucResult(
            signal=signal, stratum=first.stratum, panel=first.panel, world_hash=first.world_hash,
            variant_hash=first.variant_hash, n_positive=0, n_negative=0, finite_positive=0,
            finite_negative=0, missing_positive=0, missing_negative=0, wins=0, ties=0, losses=0,
            missing_reasons=(), missing_positive_reasons=(), missing_negative_reasons=(), auc=None,
            status="NOT RUN", reason="excluded diagnostic rows are not an AUC panel",
        )
    stratum, panel, world_hash, variant_hash = (
        selected[0].stratum, selected[0].panel, selected[0].world_hash, selected[0].variant_hash,
    )
    pos_rows = [row for row in selected if row.case is not None and _positive(signal, row.case)]
    neg_rows = [row for row in selected if row.case is not None and row.case != "none" and not _positive(signal, row.case)]
    if len(pos_rows) + len(neg_rows) != len(selected):
        raise FormatError("signal rows need an eligible context case")
    positive = [row.value for row in pos_rows if row.value is not None]
    negative = [row.value for row in neg_rows if row.value is not None]
    for row in selected:
        _finite_optional(signal, row.value, fit=signal == "f")
    missing_positive_reasons = Counter(row.reason or "unspecified" for row in pos_rows if row.value is None)
    missing_negative_reasons = Counter(row.reason or "unspecified" for row in neg_rows if row.value is None)
    missing_reasons = missing_positive_reasons + missing_negative_reasons
    auc = None
    wins = ties = losses = 0
    if positive and negative:
        ordered_negative = sorted(negative)
        for p in positive:
            below = bisect.bisect_left(ordered_negative, p)
            through = bisect.bisect_right(ordered_negative, p)
            wins += below
            ties += through - below
            losses += len(ordered_negative) - through
        auc = (wins + 0.5 * ties) / (len(positive) * len(negative))
    n_pos, n_neg = len(pos_rows), len(neg_rows)
    reason = None if auc is not None else (
        "positive class has no finite signal" if not positive else "negative class has no finite signal"
    )
    return AucResult(
        signal=signal, stratum=stratum, panel=panel, world_hash=world_hash, variant_hash=variant_hash,
        n_positive=n_pos, n_negative=n_neg, finite_positive=len(positive), finite_negative=len(negative),
        missing_positive=n_pos - len(positive), missing_negative=n_neg - len(negative),
        wins=wins, ties=ties, losses=losses, missing_reasons=tuple(sorted(missing_reasons.items())),
        missing_positive_reasons=tuple(sorted(missing_positive_reasons.items())),
        missing_negative_reasons=tuple(sorted(missing_negative_reasons.items())), auc=auc,
        status="OK" if auc is not None else "NOT RUN", reason=reason,
    )


def _row_identity(row: SignalRow) -> tuple[Any, ...]:
    return (
        row.run_id, row.split, row.rendering, row.world_hash, row.variant_hash, row.piece_id,
        row.part, row.signal, row.panel, row.stratum, row.m, row.context_pair,
    )


def _tier_key(tier: str) -> tuple[int, str]:
    try:
        return (0, f"{int(tier):020d}")
    except (TypeError, ValueError):
        return (1, tier)


def aggregate_auc(rows: Sequence[SignalRow], *, tiers: Sequence[str] | None = None) -> AucAggregate:
    """Keep each tier report and add a prefix-deduplicated cumulative report."""
    wanted = None if tiers is None else set(tiers)
    filtered = [row for row in rows if wanted is None or row.tier in wanted]
    filtered.sort(key=lambda row: (_tier_key(row.tier), row.ordinal or 0, row.piece_id, row.signal))
    dedup: dict[tuple[Any, ...], SignalRow] = {}
    per_tier: dict[tuple[str, tuple[Any, ...]], SignalRow] = {}
    for row in filtered:
        key = _row_identity(row)
        previous = dedup.get(key)
        if previous is None:
            dedup[key] = row
        elif (previous.case, previous.value, previous.status, previous.reason) != (
            row.case, row.value, row.status, row.reason
        ):
            raise FormatError("cumulative tier prefix repeats a piece with different evidence")
        tier_key = (row.tier, key)
        same_tier = per_tier.get(tier_key)
        if same_tier is None:
            per_tier[tier_key] = row
        elif (same_tier.case, same_tier.value, same_tier.status, same_tier.reason) != (
            row.case, row.value, row.status, row.reason
        ):
            raise FormatError("one tier repeats a piece with different evidence")
    values = tuple(dedup.values())
    tier_metrics = aggregate_signal_metrics(tuple(per_tier.values()))
    cumulative_rows = tuple(replace(row, tier="cumulative") for row in values)
    cumulative_metrics = aggregate_signal_metrics(cumulative_rows)
    metrics = tier_metrics + cumulative_metrics
    per_world = tuple(_auc_from_metric(row) for row in cumulative_metrics if row.world_hash is not None)
    keys = {(row.run_id, row.split, row.rendering, row.m, row.stratum, row.panel, row.signal) for row in values}
    if len(keys) != 1:
        pooled_result = AucResult(
            signal="f", stratum="all", panel="main", world_hash=None, variant_hash=None,
            n_positive=0, n_negative=0, finite_positive=0, finite_negative=0,
            missing_positive=0, missing_negative=0, wins=0, ties=0, losses=0,
            missing_reasons=(), missing_positive_reasons=(), missing_negative_reasons=(), auc=None,
            status="NOT RUN", reason="aggregate contains multiple diagnostic groups",
        )
    else:
        pooled_rows = tuple(metric for metric in cumulative_metrics if metric.world_hash is None)
        pooled_result = _auc_from_metric(pooled_rows[0]) if pooled_rows else signal_auc(())
    eligible = [result.auc for result in per_world if result.auc is not None]
    eligible_world_count = len({(result.world_hash, result.variant_hash) for result in per_world if result.auc is not None})
    mean_world_auc = math.fsum(eligible) / len(eligible) if eligible and len(keys) == 1 else None
    return AucAggregate(
        per_world=per_world, eligible_world_count=eligible_world_count,
        mean_world_auc=mean_world_auc,
        pooled=pooled_result, deduplicated_rows=values, metrics=metrics,
    )


def _metric_row(rows: Sequence[SignalRow], result: AucResult, *, world_hash: str | None,
                variant_hash: str | None, eligible_world_count: int = 0,
                mean_world_auc: float | None = None) -> SignalMetricRow:
    first = rows[0]
    return SignalMetricRow(
        run_id=first.run_id, split=first.split, rendering=first.rendering, tier=first.tier, m=first.m,
        stratum=first.stratum, panel=first.panel, signal=first.signal,
        world_hash=world_hash, variant_hash=variant_hash,
        n_positive=result.n_positive, n_negative=result.n_negative,
        finite_positive=result.finite_positive, finite_negative=result.finite_negative,
        missing_positive=result.missing_positive, missing_negative=result.missing_negative,
        wins=result.wins, ties=result.ties, losses=result.losses, missing_reasons=result.missing_reasons,
        missing_positive_reasons=result.missing_positive_reasons,
        missing_negative_reasons=result.missing_negative_reasons,
        eligible_world_count=eligible_world_count, mean_world_auc=mean_world_auc,
        auc=result.auc, status=result.status, reason=result.reason,
    )


def _aggregate_proxy(rows: Sequence[SignalRow]) -> tuple[SignalRow, ...]:
    return tuple(replace(row, world_hash="__pooled__", variant_hash="__pooled__") for row in rows)


def aggregate_signal_metrics(rows: Sequence[SignalRow]) -> tuple[SignalMetricRow, ...]:
    """Return per-world and pooled metric rows for each full key group."""
    group_fields = ("run_id", "split", "rendering", "tier", "m", "stratum", "panel", "signal")
    groups: dict[tuple[Any, ...], list[SignalRow]] = defaultdict(list)
    for row in rows:
        groups[tuple(getattr(row, field) for field in group_fields)].append(row)
    output: list[SignalMetricRow] = []
    for group_key, group_rows in sorted(groups.items(), key=lambda item: tuple(map(str, item[0]))):
        world_groups: dict[tuple[str, str], list[SignalRow]] = defaultdict(list)
        for row in group_rows:
            world_groups[(row.world_hash, row.variant_hash)].append(row)
        for (world_hash, variant_hash), world_rows in sorted(world_groups.items()):
            result = signal_auc(world_rows)
            output.append(_metric_row(
                world_rows, result, world_hash=world_hash, variant_hash=variant_hash,
                eligible_world_count=1 if result.auc is not None else 0, mean_world_auc=result.auc,
            ))
        proxy = _aggregate_proxy(group_rows)
        pooled_result = signal_auc(proxy)
        world_results = [signal_auc(world_rows) for world_rows in world_groups.values()]
        eligible = [result.auc for result in world_results if result.auc is not None]
        output.append(_metric_row(
            group_rows, pooled_result, world_hash=None, variant_hash=None,
            eligible_world_count=len(eligible),
            mean_world_auc=None if not eligible else math.fsum(eligible) / len(eligible),
        ))
    return tuple(output)


def _auc_from_metric(row: SignalMetricRow) -> AucResult:
    return AucResult(
        signal=row.signal, stratum=row.stratum, panel=row.panel,
        world_hash=row.world_hash, variant_hash=row.variant_hash,
        n_positive=row.n_positive, n_negative=row.n_negative,
        finite_positive=row.finite_positive, finite_negative=row.finite_negative,
        missing_positive=row.missing_positive, missing_negative=row.missing_negative,
        wins=row.wins, ties=row.ties, losses=row.losses, missing_reasons=row.missing_reasons,
        missing_positive_reasons=row.missing_positive_reasons,
        missing_negative_reasons=row.missing_negative_reasons,
        auc=row.auc, status=row.status, reason=row.reason,
    )


def _boundary_event(value: BoundaryEvent | Mapping[str, Any] | Any) -> BoundaryEvent:
    if isinstance(value, BoundaryEvent):
        return value
    try:
        return BoundaryEvent(
            index=_field(value, "index", _field(value, "ordinal")),
            kind=_field(value, "kind", _field(value, "boundary")),
            route_id=_field(value, "route_id"),
        )
    except (TypeError, ValueError) as error:
        raise FormatError(f"invalid boundary event: {error}") from error


def derive_route_boundaries(evidence: Sequence[ObsEvidence]) -> BoundaryResult:
    """Derive open/switch/return from actual logical route ids, retaining aliases."""
    ordered = sorted(evidence, key=lambda row: row.observation.ordinal or 0)
    if any(row.observation.rendering != "obs" or row.observation.part != 1 for row in ordered):
        raise FormatError("route boundaries use only part=1 obs evidence")
    if len({(row.world_hash, row.variant_hash) for row in ordered}) > 1:
        raise FormatError("route boundaries must use one world/variant stream")
    events: list[BoundaryEvent] = []
    missing: list[int] = []
    seen: set[str] = set()
    previous: str | None = None
    first_valid = True
    for ordinal, row in enumerate(ordered, 1):
        route = row.route_id
        if route is None:
            missing.append(ordinal)
            previous = None
            continue
        if first_valid:
            events.append(BoundaryEvent(index=ordinal, kind="open", route_id=route))
            first_valid = False
        elif previous is not None:
            if route != previous:
                events.append(BoundaryEvent(
                    index=ordinal, kind="return" if route in seen else "switch", route_id=route,
                ))
        # A route immediately after missing evidence starts a new local segment;
        # there is no inferred boundary across the unknown route.
        previous = route
        seen.add(route)
    return BoundaryResult(
        by_kind=tuple(
            _counts_for_kind((), tuple(event for event in events if event.kind == kind), kind, 1)
            for kind in ("switch", "return")
        ),
        missing_route_indices=tuple(missing), open_gold_count=0,
        open_predicted_count=sum(event.kind == "open" for event in events), events=tuple(events),
    )


def compare_route_boundaries(
    evidence: Sequence[ObsEvidence],
    gold: Sequence[BoundaryEvent | Mapping[str, Any] | Any] | None = None,
    *,
    max_distance: int = 1,
) -> BoundaryResult:
    """Compare obs markers to route predictions without bridging missing routes.

    Gold can be explicit event rows, checked obs piece-marker rows (including
    ``boundary='none'``), or omitted when each projected evidence row carries a
    boundary value.
    """
    prediction = derive_route_boundaries(evidence)
    ordered = sorted(evidence, key=lambda row: row.observation.ordinal or 0)
    if gold is None:
        if any(row.boundary is None for row in ordered):
            raise FormatError("gold boundary markers were not supplied")
        gold_rows: Sequence[Any] = tuple({
            "piece_id": row.observation.piece_id, "part": 1, "rendering": "obs",
            "boundary": row.boundary, "ordinal": index + 1,
        } for index, row in enumerate(ordered))
    else:
        gold_rows = gold
    piece_index = {row.observation.piece_id: index + 1 for index, row in enumerate(ordered)}
    gold_events: list[BoundaryEvent] = []
    for row in gold_rows:
        if isinstance(row, BoundaryEvent):
            gold_events.append(row)
            continue
        if not isinstance(row, Mapping):
            gold_events.append(_boundary_event(row))
            continue
        if row.get("rendering", "obs") != "obs" or row.get("part", 1) != 1:
            raise FormatError("gold route boundary markers must be part=1 obs rows")
        kind = row.get("kind", row.get("boundary"))
        if kind == "none":
            continue
        index = row.get("index", row.get("ordinal"))
        if index is None and row.get("piece_id") is not None:
            index = piece_index.get(row["piece_id"])
        gold_events.append(BoundaryEvent(index=index, kind=kind, route_id=row.get("route_id")))
    result = match_boundaries(gold_events, prediction.events, max_distance=max_distance)
    return replace(
        result, missing_route_indices=prediction.missing_route_indices,
        open_predicted_count=prediction.open_predicted_count,
    )


def _matching(gold: Sequence[BoundaryEvent], predicted: Sequence[BoundaryEvent], max_distance: int) -> tuple[tuple[int, int, int], ...]:
    g = tuple(sorted(gold, key=lambda event: event.index))
    p = tuple(sorted(predicted, key=lambda event: event.index))
    n, m = len(g), len(p)
    count = [[0] * (m + 1) for _ in range(n + 1)]
    distance = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            best_count, best_distance = count[i + 1][j], distance[i + 1][j]
            other_count, other_distance = count[i][j + 1], distance[i][j + 1]
            if other_count > best_count or (other_count == best_count and other_distance < best_distance):
                best_count, best_distance = other_count, other_distance
            lag = p[j].index - g[i].index
            if abs(lag) <= max_distance:
                match_count = 1 + count[i + 1][j + 1]
                match_distance = abs(lag) + distance[i + 1][j + 1]
                if match_count > best_count or (match_count == best_count and match_distance < best_distance):
                    best_count, best_distance = match_count, match_distance
            count[i][j], distance[i][j] = best_count, best_distance

    pairs: list[tuple[int, int, int]] = []
    i = j = 0
    remaining_count, remaining_distance = count[0][0], distance[0][0]
    while remaining_count:
        chosen: tuple[int, int, int] | None = None
        chosen_count = chosen_distance = 0
        for gi in range(i, n):
            for pj in range(j, m):
                lag = p[pj].index - g[gi].index
                if abs(lag) > max_distance:
                    continue
                tail_count = count[gi + 1][pj + 1]
                tail_distance = distance[gi + 1][pj + 1]
                if 1 + tail_count == remaining_count and abs(lag) + tail_distance == remaining_distance:
                    chosen = (g[gi].index, p[pj].index, lag)
                    chosen_count, chosen_distance = tail_count, tail_distance
                    i, j = gi + 1, pj + 1
                    break
            if chosen is not None:
                break
        if chosen is None:
            raise FormatError("boundary matcher could not reconstruct its optimal assignment")
        pairs.append(chosen)
        remaining_count, remaining_distance = chosen_count, chosen_distance
    return tuple(pairs)


def _counts_for_kind(
    gold: Sequence[BoundaryEvent], predicted: Sequence[BoundaryEvent], kind: str, max_distance: int,
) -> BoundaryCounts:
    gold_rows = tuple(event for event in gold if event.kind == kind)
    predicted_rows = tuple(event for event in predicted if event.kind == kind)
    pairs = _matching(gold_rows, predicted_rows, max_distance)
    tp = len(pairs)
    fp, fn = len(predicted_rows) - tp, len(gold_rows) - tp
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    return BoundaryCounts(
        kind=kind, gold_count=len(gold_rows), predicted_count=len(predicted_rows), tp=tp, fp=fp, fn=fn,
        precision=precision, recall=recall, pairs=pairs,
    )


def match_boundaries(
    gold: Sequence[BoundaryEvent | Mapping[str, Any] | Any],
    predicted: Sequence[BoundaryEvent | Mapping[str, Any] | Any],
    *,
    max_distance: int = 1,
) -> BoundaryResult:
    """Match same-kind boundaries one-to-one: max pairs, min distance, then lex order."""
    if type(max_distance) is not int or max_distance < 0:
        raise FormatError("max_distance must be a nonnegative integer")
    gold_events = tuple(_boundary_event(row) for row in gold)
    pred_events = tuple(_boundary_event(row) for row in predicted)
    if len({event.index for event in gold_events}) != len(gold_events):
        raise FormatError("gold boundary stream indices must be unique")
    if len({event.index for event in pred_events}) != len(pred_events):
        raise FormatError("predicted boundary stream indices must be unique")
    by_kind = tuple(_counts_for_kind(gold_events, pred_events, kind, max_distance)
                    for kind in ("switch", "return"))
    return BoundaryResult(
        by_kind=by_kind,
        open_gold_count=sum(event.kind == "open" for event in gold_events),
        open_predicted_count=sum(event.kind == "open" for event in pred_events),
    )


def nearest_rank(values: Sequence[float], percentile: float) -> float:
    """Return the fixed nearest-rank value at percentile in [0, 1]."""
    if not values:
        raise FormatError("nearest_rank needs at least one value")
    if type(percentile) not in (int, float) or not math.isfinite(percentile) or not 0 <= percentile <= 1:
        raise FormatError("percentile must be finite and between 0 and 1")
    finite = sorted(_finite_optional("quantile input", value) for value in values)
    rank = max(1, math.ceil(float(percentile) * len(finite)))
    return finite[rank - 1]


def _threshold_grid(signal_values: Mapping[str, Sequence[float]]) -> tuple[ThresholdTuple, ...]:
    axes = []
    for signal in ("f", "G", "z"):
        values = signal_values.get(signal)
        if not values:
            return ()
        finite_values = [_finite_optional(f"{signal} calibration value", value) for value in values if value is not None]
        if not finite_values:
            return ()
        if signal == "f" and any(not -1.0 <= value <= 1.0 for value in finite_values):
            raise FormatError("f calibration values must be within the cosine range [-1, 1]")
        axes.append(tuple(sorted({nearest_rank(finite_values, p) for p in _QUANTILES})))
    return tuple(ThresholdTuple(tau_f=f, tau_g=g, tau_z=z) for f, g, z in product(*axes))


def _label_tuple(labels: Sequence[ContextLabel]) -> None:
    for index, label in enumerate(labels):
        if not isinstance(label, ContextLabel):
            raise FormatError(f"labels[{index}] must be ContextLabel")


class _ReplayIdentityGuard:
    """Detect a factory reusing the same callable without retaining its engine."""

    def __init__(self) -> None:
        self._refs: list[weakref.ReferenceType[Any]] = []
        self._strong: list[Any] = []

    def add(self, runner: Any) -> None:
        identity = getattr(runner, "__self__", None) or runner
        live = [reference for reference in self._refs if reference() is not None]
        self._refs = live
        if any(reference() is identity for reference in live) or any(value is identity for value in self._strong):
            raise FormatError("replay_factory returned a reused session")
        try:
            self._refs.append(weakref.ref(identity))
        except TypeError:
            self._strong.append(identity)


def calibrate_dev_a(
    observations: Sequence[LearnerObservation | Mapping[str, Any]],
    labels: Sequence[ContextLabel],
    signal_values: Mapping[str, Sequence[float]],
    replay_factory: Callable[
        [ThresholdTuple], Callable[[tuple[LearnerObservation, ...]], Sequence[Judged]]
    ],
    *,
    m: int = 3,
    run_id: str = "run",
    world_hashes: Sequence[str] = (),
    tokenizer_hash: str | None = None,
    ref_mean_hash: str | None = None,
    question: QuestionCalibration | None = None,
    split: str = "dev-A",
    sample_policy: str = "dev-A-nearest-rank-10-25-50-75-90",
    seed: int | str | None = None,
    global_mean: float | None = None,
    global_std: float | None = None,
    ref_mean_population_hash: str | None = None,
) -> CalibrationArtifact:
    """Choose fixed dev-A thresholds by independent threshold-specific replay.

    For every threshold tuple, ``replay`` is called with a fresh tuple of
    learner-only observations. Labels remain in this evaluator and are used
    only after the callback returns its full-stream ``Judged`` projection.
    """
    if not callable(replay_factory):
        raise FormatError("replay_factory must create a fresh causal replay for each threshold tuple")
    if split != "dev-A":
        raise FormatError("threshold selection is allowed only on dev-A")
    learner_obs = tuple(_as_observation(value) for value in observations)
    obs_only = tuple(item for item in learner_obs if item.rendering == "obs" and item.part == 1)
    _label_tuple(labels)
    if tuple(label.piece_id for label in labels) != tuple(item.piece_id for item in obs_only):
        raise FormatError("dev-A labels must match all part=1 obs in stream order")
    grid = _threshold_grid(signal_values)
    candidates: list[CalibrationCandidate] = []
    runner_guard = _ReplayIdentityGuard()
    for thresholds in grid:
        runner = replay_factory(thresholds)
        if not callable(runner):
            raise FormatError("replay_factory must return a callable replay session")
        runner_guard.add(runner)
        judged = tuple(runner(obs_only))
        if tuple(_field(row, "piece_id") for row in judged) != tuple(label.piece_id for label in labels):
            raise FormatError("dev-A replay must return one Judged row per full-stream observation")
        result = score_judged(judged, labels, m=m)
        score = None if result.macro_f1 is None else float(result.macro_f1)
        candidates.append(CalibrationCandidate(
            thresholds=thresholds, macro_f1=score,
            status="OK" if score is not None else "NOT RUN",
            reason=None if score is not None else "macro_f1 has a missing class",
        ))
    eligible = [candidate for candidate in candidates if candidate.macro_f1 is not None]
    selected = None if not eligible else min(
        eligible, key=lambda candidate: (-candidate.macro_f1, candidate.thresholds.tau_f,
                                         candidate.thresholds.tau_g, candidate.thresholds.tau_z),
    ).thresholds
    reason = None if selected is not None else "no threshold tuple has a complete context macro_f1"
    return CalibrationArtifact(
        rule_version=DIAGNOSTICS_RULE_VERSION, split="dev-A", candidates=tuple(candidates),
        selected=selected, question=question, status="OK" if selected is not None else "NOT RUN",
        reason=reason, world_hashes=tuple(world_hashes), tokenizer_hash=tokenizer_hash,
        ref_mean_hash=ref_mean_hash, sample_policy=sample_policy, seed=seed,
        global_mean=global_mean, global_std=global_std,
        ref_mean_population_hash=ref_mean_population_hash,
    )


def calibrate_dev_a_from_rows(
    observations: Sequence[LearnerObservation | Mapping[str, Any]],
    labels: Sequence[ContextLabel],
    rows: Sequence[SignalRow],
    replay_factory: Callable[
        [ThresholdTuple], Callable[[tuple[LearnerObservation, ...]], Sequence[Judged]]
    ],
    **kwargs: Any,
) -> CalibrationArtifact:
    """Calibrate from eligible dev-A main-panel signal rows only."""
    if any(row.split != "dev-A" for row in rows):
        raise FormatError("dev-A calibration rows must all have split=dev-A")
    values: dict[str, list[float]] = {signal: [] for signal in _SIGNALS}
    dedup: dict[tuple[str, str, str, str], SignalRow] = {}
    for row in rows:
        if row.panel != "main" or row.rendering != "obs" or row.case == "none":
            continue
        key = (row.world_hash, row.variant_hash, row.piece_id, row.signal)
        previous = dedup.get(key)
        if previous is not None:
            if (previous.case, previous.value, previous.status, previous.reason) != (
                row.case, row.value, row.status, row.reason
            ):
                raise FormatError("cumulative dev-A tier repeats a signal with different evidence")
            continue
        dedup[key] = row
        if row.value is not None:
            values[row.signal].append(row.value)
    requested_split = kwargs.pop("split", "dev-A")
    if requested_split != "dev-A":
        raise FormatError("threshold selection is allowed only on dev-A")
    return calibrate_dev_a(
        observations, labels, values, replay_factory, split="dev-A", **kwargs,
    )


def calibrate_dev_a_worlds(
    worlds: Sequence[CalibrationWorld],
    signal_values: Mapping[str, Sequence[float]],
    replay_factory: Callable[
        [ThresholdTuple, str], Callable[[tuple[LearnerObservation, ...]], Sequence[Judged]]
    ],
    *,
    tokenizer_hash: str | None = None,
    ref_mean_hash: str | None = None,
    question: QuestionCalibration | None = None,
    m: int = 3,
    sample_policy: str = "dev-A-nearest-rank-10-25-50-75-90",
    seed: int | str | None = None,
    global_mean: float | None = None,
    global_std: float | None = None,
    ref_mean_population_hash: str | None = None,
) -> CalibrationArtifact:
    """Calibrate pooled dev-A confusion counts with a fresh replay per world/tuple.

    Worlds are replayed independently so context ordinals and evaluator state
    reset at each world boundary. Threshold ranks come from the de-duplicated
    finite input signals supplied for the entire dev-A split.
    """
    if not worlds or len({world.world_hash for world in worlds}) != len(worlds):
        raise FormatError("calibrate_dev_a_worlds needs unique dev-A worlds")
    grid = _threshold_grid(signal_values)
    candidates: list[CalibrationCandidate] = []
    runner_guard = _ReplayIdentityGuard()
    for thresholds in grid:
        matrices: list[JudgeScore] = []
        for world in worlds:
            runner = replay_factory(thresholds, world.world_hash)
            if not callable(runner):
                raise FormatError("replay_factory must return an independent session for each world/tuple")
            runner_guard.add(runner)
            obs_only = tuple(
                _as_observation(item) for item in world.observations
                if item.rendering == "obs" and item.part == 1
            )
            judged = tuple(runner(obs_only))
            if tuple(_field(row, "piece_id") for row in judged) != tuple(label.piece_id for label in world.labels):
                raise FormatError("world replay must return one Judged row per full-stream observation")
            matrices.append(score_judged(judged, world.labels, m=m))
        matrix = tuple(
            tuple(sum(score.matrix[row][column] for score in matrices) for column in range(3))
            for row in range(3)
        )
        hits = [matrix[index][index] for index in range(3)]
        f1 = [2 * hits[index] / (sum(matrix[index]) + sum(row[index] for row in matrix))
              if sum(matrix[index]) + sum(row[index] for row in matrix) else None for index in range(3)]
        macro = None if any(value is None for value in f1) else math.fsum(f1) / 3
        candidates.append(CalibrationCandidate(
            thresholds=thresholds, macro_f1=macro,
            status="OK" if macro is not None else "NOT RUN",
            reason=None if macro is not None else "pooled dev-A matrix lacks a context class",
        ))
    eligible = [candidate for candidate in candidates if candidate.macro_f1 is not None]
    selected = None if not eligible else min(
        eligible, key=lambda candidate: (-candidate.macro_f1, candidate.thresholds.tau_f,
                                         candidate.thresholds.tau_g, candidate.thresholds.tau_z),
    ).thresholds
    return CalibrationArtifact(
        rule_version=DIAGNOSTICS_RULE_VERSION, split="dev-A", candidates=tuple(candidates), selected=selected,
        question=question, status="OK" if selected is not None else "NOT RUN",
        reason=None if selected is not None else "no tuple has a complete pooled context macro_f1",
        world_hashes=tuple(sorted(world.world_hash for world in worlds)),
        tokenizer_hash=tokenizer_hash, ref_mean_hash=ref_mean_hash,
        sample_policy=sample_policy, seed=seed, global_mean=global_mean, global_std=global_std,
        ref_mean_population_hash=ref_mean_population_hash,
    )


def calibrate_dev_a_worlds_from_rows(
    worlds: Sequence[CalibrationWorld],
    rows: Sequence[SignalRow],
    replay_factory: Callable[
        [ThresholdTuple, str], Callable[[tuple[LearnerObservation, ...]], Sequence[Judged]]
    ],
    **kwargs: Any,
) -> CalibrationArtifact:
    """Calibrate a dev-A world set from cumulative-tier rows without prefix weighting."""
    if any(row.split != "dev-A" for row in rows):
        raise FormatError("dev-A calibration rows must all have split=dev-A")
    world_ids = {world.world_hash for world in worlds}
    dedup: dict[tuple[str, str, str, str], SignalRow] = {}
    for row in rows:
        if row.panel != "main" or row.rendering != "obs" or row.case == "none" or row.world_hash not in world_ids:
            continue
        key = (row.world_hash, row.variant_hash, row.piece_id, row.signal)
        previous = dedup.get(key)
        if previous is not None:
            if (previous.case, previous.value, previous.status, previous.reason) != (
                row.case, row.value, row.status, row.reason
            ):
                raise FormatError("cumulative dev-A tier repeats a signal with different evidence")
            continue
        dedup[key] = row
    values: dict[str, list[float]] = {signal: [] for signal in _SIGNALS}
    for row in dedup.values():
        if row.value is not None:
            values[row.signal].append(row.value)
    return calibrate_dev_a_worlds(worlds, values, replay_factory, **kwargs)


def calibrate_question_dev_a(
    f_q_scores: Sequence[float | None],
    matched_gold: Sequence[bool],
    *,
    answer_confidence_values: Sequence[float | None] | None = None,
    answer_replay: Callable[[float, float], Sequence[QuestionAnswerOutcome]] | None = None,
    answer_confidences: Sequence[float | None] | None = None,
    answerable: Sequence[bool] | None = None,
    answer_correct: Sequence[bool] | None = None,
    unknown: Sequence[bool] | None = None,
    hold_appropriate: Sequence[bool] | None = None,
) -> QuestionCalibration:
    """Select question thresholds on dev-A; null f_q predicts no context match.

    If ``answer_replay`` is supplied, it is called separately for every
    (selected tau_f_q, tau_a) pair and returns actual answer/hold outcomes.
    The array form is a deterministic row-level fallback for already-recorded
    confidence and answer outcomes.
    """
    array_args = (answer_confidences, answerable, answer_correct, unknown, hold_appropriate)
    has_array_inputs = any(value is not None for value in array_args)
    if answer_replay is not None and has_array_inputs:
        raise FormatError("choose answer_replay or recorded answer arrays, not both")
    if answer_replay is not None:
        if not callable(answer_replay):
            raise FormatError("answer_replay must be callable")
        if answer_confidence_values is None:
            raise FormatError("answer_replay needs fixed answer_confidence_values for tau_a ranks")
        replay_confidences = tuple(
            None if value is None else _finite_optional("answer confidence", value)
            for value in answer_confidence_values
        )
    else:
        if answer_confidence_values is not None:
            raise FormatError("answer_confidence_values requires answer_replay")
        replay_confidences = ()
    checked_arrays: tuple[tuple[float | None, ...], tuple[bool, ...], tuple[bool, ...],
                          tuple[bool, ...], tuple[bool, ...]] | None = None
    if has_array_inputs:
        if any(value is None for value in array_args):
            raise FormatError("answer threshold calibration needs all five answer inputs")
        assert answer_confidences is not None and answerable is not None and answer_correct is not None
        assert unknown is not None and hold_appropriate is not None
        arrays = (tuple(answer_confidences), tuple(answerable), tuple(answer_correct),
                  tuple(unknown), tuple(hold_appropriate))
        if len({len(values) for values in arrays}) != 1:
            raise FormatError("answer threshold calibration arrays must have equal length")
        confidence_values, answerable_values, correct_values, unknown_values, hold_values = arrays
        for name, values in (("answerable", answerable_values), ("answer_correct", correct_values),
                             ("unknown", unknown_values), ("hold_appropriate", hold_values)):
            if any(type(value) is not bool for value in values):
                raise FormatError(f"{name} values must be bool")
        if any(answer_is_known and unknown_is_known for answer_is_known, unknown_is_known in
               zip(answerable_values, unknown_values, strict=True)):
            raise FormatError("answer rows cannot be both answerable and unknown")
        checked_arrays = (
            tuple(None if value is None else _finite_optional("answer confidence", value)
                  for value in confidence_values),
            answerable_values, correct_values, unknown_values, hold_values,
        )

    if len(f_q_scores) != len(matched_gold):
        raise FormatError("f_q_scores and matched_gold must have equal length")
    for index, value in enumerate(matched_gold):
        if type(value) is not bool:
            raise FormatError(f"matched_gold[{index}] must be bool")
    normalized = [_finite_optional("f_q", value) for value in f_q_scores]
    if any(value is not None and not -1.0 <= value <= 1.0 for value in normalized):
        raise FormatError("f_q scores must be within the cosine range [-1, 1]")
    finite_scores = [value for value in normalized if value is not None]
    if not finite_scores or len(set(matched_gold)) < 2:
        return QuestionCalibration(
            tau_f_q=None, tau_a=None, f1=None, balanced_answer_score=None,
            status="NOT RUN", reason="question F1 lacks finite scores or both gold classes",
        )
    thresholds = tuple(sorted({nearest_rank(finite_scores, p) for p in _QUANTILES}))
    ranked: list[tuple[float, float]] = []
    for threshold in thresholds:
        predicted = [score is not None and score >= threshold for score in normalized]
        tp = sum(guess and gold for guess, gold in zip(predicted, matched_gold, strict=True))
        fp = sum(guess and not gold for guess, gold in zip(predicted, matched_gold, strict=True))
        fn = sum(not guess and gold for guess, gold in zip(predicted, matched_gold, strict=True))
        f1 = 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0.0
        ranked.append((f1, threshold))
    best_f1 = max(score for score, _ in ranked)
    tau_f_q = max(threshold for score, threshold in ranked if score == best_f1)
    tau_a = None
    balanced = None
    choices: list[tuple[float, float]] = []
    if answer_replay is not None:
        answer_thresholds = tuple(sorted({
            nearest_rank([value for value in replay_confidences if value is not None], p)
            for p in _QUANTILES
        })) if any(value is not None for value in replay_confidences) else ()
        for threshold in answer_thresholds:
            outcomes = tuple(answer_replay(tau_f_q, threshold))
            if any(not isinstance(row, QuestionAnswerOutcome) for row in outcomes):
                raise FormatError("answer_replay must return QuestionAnswerOutcome values")
            if any(row.answerable and row.unknown for row in outcomes):
                raise FormatError("answer rows cannot be both answerable and unknown")
            answer_rows = [row for row in outcomes if row.answerable]
            unknown_rows = [row for row in outcomes if row.unknown]
            if not answer_rows or not unknown_rows:
                continue
            answer_score = sum(row.answered_correct and not row.held for row in answer_rows) / len(answer_rows)
            unknown_score = sum(row.held and row.hold_appropriate for row in unknown_rows) / len(unknown_rows)
            choices.append(((answer_score + unknown_score) / 2, threshold))
    elif checked_arrays is not None:
        confidence_values, answerable_values, correct_values, unknown_values, hold_values = checked_arrays
        valid_scores = [value for value in confidence_values if value is not None]
        answer_thresholds = tuple(sorted({nearest_rank(valid_scores, p) for p in _QUANTILES})) if valid_scores else ()
        for threshold in answer_thresholds:
            held = [confidence is None or confidence < threshold for confidence in confidence_values]
            answer_rows = [index for index, yes in enumerate(answerable_values) if yes]
            unknown_rows = [index for index, yes in enumerate(unknown_values) if yes]
            if not answer_rows or not unknown_rows:
                continue
            answer_score = sum(not held[index] and correct_values[index] for index in answer_rows) / len(answer_rows)
            unknown_score = sum(held[index] and hold_values[index] for index in unknown_rows) / len(unknown_rows)
            choices.append(((answer_score + unknown_score) / 2, threshold))
    if choices:
        balanced = max(score for score, _ in choices)
        tau_a = max(threshold for score, threshold in choices if score == balanced)
    has_answer_calibration = answer_replay is not None or checked_arrays is not None
    status = "OK" if tau_a is not None or not has_answer_calibration else "PARTIAL"
    reason = None if status == "OK" else "answerable or unknown class lacks eligible calibration rows"
    return QuestionCalibration(
        tau_f_q=tau_f_q, tau_a=tau_a, f1=best_f1, balanced_answer_score=balanced,
        status=status, reason=reason,
    )


def evaluate_dev_b(
    artifact: CalibrationArtifact,
    evaluate: Callable[[CalibrationArtifact], Any],
    *,
    split: str = "dev-B",
    world_hashes: Sequence[str] = (),
) -> DevBResult:
    """Evaluate heldout worlds with a frozen dev-A artifact and verify hashes."""
    if split != "dev-B":
        raise FormatError("heldout evaluation must use dev-B")
    if artifact.split != "dev-A" or artifact.selected is None:
        raise FormatError("dev-B evaluation requires a successful dev-A artifact")
    if not artifact.world_hashes or not world_hashes:
        raise FormatError("dev-B verification requires explicit dev-A and dev-B world hashes")
    if any(type(value) is not str or not value for value in world_hashes):
        raise FormatError("dev-B world hashes must be nonempty strings")
    if len(set(world_hashes)) != len(world_hashes):
        raise FormatError("dev-B world hashes must be unique")
    overlap = set(artifact.world_hashes) & set(world_hashes)
    if overlap:
        raise FormatError("dev-A and dev-B world hashes must be disjoint")
    before = artifact.sha256
    threshold_before = artifact.threshold_sha256
    result = evaluate(artifact)
    after = artifact.sha256
    threshold_after = artifact.threshold_sha256
    if before != after or threshold_before != threshold_after:
        raise FormatError("heldout evaluation changed the dev-A calibration artifact")
    return DevBResult(
        artifact_sha256=before, threshold_sha256=threshold_before,
        split=split, result=result, status="OK",
    )


def build_manifest(
    *,
    run_id: str,
    split: str,
    world_hashes: Sequence[str],
    variant_hashes: Sequence[str],
    tokenizer_hash: str,
    ref_mean_hash: str,
    threshold_hash: str,
    rule_version: str = DIAGNOSTICS_RULE_VERSION,
    base_hash: str | None = None,
    sample_policy: str | None = None,
    seed: int | str | None = None,
    global_mean: float | None = None,
    global_std: float | None = None,
    ref_mean_population_hash: str | None = None,
) -> dict[str, Any]:
    """Build the compact reproducibility manifest for exported signal rows."""
    worlds = sorted(set(world_hashes))
    variants = sorted(set(variant_hashes))
    world_list = json.dumps({"world_hashes": worlds, "variant_hashes": variants},
                            allow_nan=False, sort_keys=True, separators=(",", ":"))
    split_metadata = json.dumps({"run_id": run_id, "split": split, "rule_version": rule_version},
                                allow_nan=False, sort_keys=True, separators=(",", ":"))
    return {
        "rule_version": rule_version,
        "run_id": run_id,
        "split": split,
        "world_hashes": worlds,
        "variant_hashes": variants,
        "world_list_sha256": hashlib.sha256(world_list.encode("utf-8")).hexdigest(),
        "split_metadata_sha256": hashlib.sha256(split_metadata.encode("utf-8")).hexdigest(),
        "base_hash": base_hash,
        "tokenizer_hash": tokenizer_hash,
        "ref_mean_hash": ref_mean_hash,
        "sample_policy": sample_policy,
        "seed": seed,
        "global_mean": global_mean,
        "global_std": global_std,
        "ref_mean_population_hash": ref_mean_population_hash,
        "threshold_hash": threshold_hash,
    }


def _signal_dict(row: SignalRow) -> dict[str, Any]:
    return asdict(row)


def render_signal_exports(
    rows: Sequence[SignalRow], manifest: Mapping[str, Any],
) -> tuple[str, str, str]:
    """Render one-signal-per-line JSONL, TSV, and JSON manifest."""
    fields = tuple(SignalRow.__dataclass_fields__.keys())
    jsonl = "".join(json.dumps(_signal_dict(row), allow_nan=False, sort_keys=True) + "\n" for row in rows)
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=fields, delimiter="\t", lineterminator="\n", extrasaction="raise")
    writer.writeheader()
    for row in rows:
        record = _signal_dict(row)
        writer.writerow({key: json.dumps(value, allow_nan=False, sort_keys=True) if isinstance(value, (dict, list, tuple)) else value
                         for key, value in record.items()})
    manifest_json = json.dumps(dict(manifest), allow_nan=False, sort_keys=True, indent=2) + "\n"
    return jsonl, out.getvalue(), manifest_json


def render_metric_exports(rows: Sequence[SignalMetricRow]) -> tuple[str, str]:
    """Render keyed group metrics as one-signal-per-row JSONL and TSV."""
    fields = tuple(SignalMetricRow.__dataclass_fields__.keys())
    jsonl = "".join(json.dumps(asdict(row), allow_nan=False, sort_keys=True) + "\n" for row in rows)
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=fields, delimiter="\t", lineterminator="\n", extrasaction="raise")
    writer.writeheader()
    for row in rows:
        record = asdict(row)
        writer.writerow({key: json.dumps(value, allow_nan=False, sort_keys=True) if isinstance(value, (dict, list, tuple)) else value
                         for key, value in record.items()})
    return jsonl, out.getvalue()


def write_signal_exports(
    directory: str | Path,
    rows: Sequence[SignalRow],
    manifest: Mapping[str, Any],
) -> tuple[Path, Path, Path]:
    """Write ``signals.jsonl``, ``signals.tsv`` and ``diagnostics-manifest.json``."""
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    jsonl, tsv, manifest_json = render_signal_exports(rows, manifest)
    paths = (target / "signals.jsonl", target / "signals.tsv", target / "diagnostics-manifest.json")
    for path, text in zip(paths, (jsonl, tsv, manifest_json), strict=True):
        path.write_text(text, encoding="utf-8")
    return paths


def write_metric_exports(directory: str | Path, rows: Sequence[SignalMetricRow]) -> tuple[Path, Path]:
    """Write keyed group metrics to ``metrics.jsonl`` and ``metrics.tsv``."""
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    jsonl, tsv = render_metric_exports(rows)
    paths = (target / "metrics.jsonl", target / "metrics.tsv")
    for path, text in zip(paths, (jsonl, tsv), strict=True):
        path.write_text(text, encoding="utf-8")
    return paths


def _artifact_dict(artifact: CalibrationArtifact) -> dict[str, Any]:
    return {
        "rule_version": artifact.rule_version,
        "split": artifact.split,
        "candidates": [asdict(row) for row in artifact.candidates],
        "selected": None if artifact.selected is None else asdict(artifact.selected),
        "question": None if artifact.question is None else asdict(artifact.question),
        "status": artifact.status,
        "reason": artifact.reason,
        "world_hashes": list(artifact.world_hashes),
        "tokenizer_hash": artifact.tokenizer_hash,
        "ref_mean_hash": artifact.ref_mean_hash,
        "sample_policy": artifact.sample_policy,
        "seed": artifact.seed,
        "global_mean": artifact.global_mean,
        "global_std": artifact.global_std,
        "ref_mean_population_hash": artifact.ref_mean_population_hash,
    }


# --- Materialized extension panels -------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class CuePair:
    base: ObsEvidence
    variant: ObsEvidence
    boundary: str
    root_alias_equal: bool


@dataclass(frozen=True, kw_only=True)
class CueComparison:
    pair: CuePair
    causal_base: Any
    causal_variant: Any
    equal_prefix_base: Any
    equal_prefix_variant: Any


@dataclass(frozen=True, kw_only=True)
class CuePanelResult:
    comparisons: tuple[CueComparison, ...]
    by_boundary: tuple[tuple[str, int], ...]


def cue_hard_pairs(
    base: Sequence[ObsEvidence],
    variant: Sequence[ObsEvidence],
    selected_piece_ids: Iterable[str],
    *,
    base_world_hash: str,
    base_variant_hash: str,
    cue_world_hash: str,
    cue_variant_hash: str,
    cue_base_world_hash: str,
    boundaries: Mapping[str, str] | None = None,
) -> tuple[CuePair, ...]:
    """Validate cue provenance and join only selected rows by base world and piece ID.

    The two world hashes are the hashes of the materialized source and derived
    streams. The variant hashes identify their renderings. Root IDs are recorded
    for an independent alias diagnostic and never participate in the join.
    """
    for name, value in (
        ("base_world_hash", base_world_hash), ("base_variant_hash", base_variant_hash),
        ("cue_world_hash", cue_world_hash), ("cue_variant_hash", cue_variant_hash),
        ("cue_base_world_hash", cue_base_world_hash),
    ):
        if type(value) is not str or not value:
            raise FormatError(f"{name} must be nonempty text")
    if cue_base_world_hash != base_world_hash:
        raise FormatError("cue variant does not name the expected base world")
    if cue_world_hash == base_world_hash:
        raise FormatError("cue and base world hashes must be distinct")

    def index(rows: Sequence[ObsEvidence], world: str, rendering: str) -> dict[str, ObsEvidence]:
        output: dict[str, ObsEvidence] = {}
        for row in rows:
            if not isinstance(row, ObsEvidence):
                raise FormatError("cue rows must be ObsEvidence")
            if row.world_hash != world or row.variant_hash != rendering:
                raise FormatError("cue rows do not match their expected world and variant hashes")
            observation = row.observation
            if observation.rendering != "obs" or observation.part != 1:
                continue
            if observation.piece_id in output:
                raise FormatError("cue stream repeats a piece ID")
            output[observation.piece_id] = row
        return output

    source = index(base, base_world_hash, base_variant_hash)
    derived = index(variant, cue_world_hash, cue_variant_hash)
    selected = tuple(selected_piece_ids)
    if any(type(piece_id) is not str or not piece_id for piece_id in selected):
        raise FormatError("selected cue piece IDs must be nonempty strings")
    if len(set(selected)) != len(selected):
        raise FormatError("selected cue piece IDs must be unique")
    if not set(selected) <= set(derived):
        raise FormatError("selected cue IDs are absent from the derived stream")
    if not set(selected) <= set(source):
        raise FormatError("selected cue IDs are absent from the base stream")

    result = []
    for piece_id in selected:
        original, erased = source[piece_id], derived[piece_id]
        if original.observation.text == erased.observation.text:
            raise FormatError("a selected cue observation must change its public text")
        if original.label is None or erased.label is None:
            raise FormatError("cue pair needs ContextLabel evidence on both streams")
        if (original.label.context, original.label.case.case) != (
            erased.label.context, erased.label.case.case
        ):
            raise FormatError("cue transformation changed its context label")
        boundary = (
            boundaries.get(piece_id) if boundaries is not None
            else original.boundary or erased.boundary
        )
        if boundary not in ("none", "return"):
            raise FormatError("selected cue rows need a none or return boundary")
        result.append(CuePair(
            base=original, variant=erased, boundary=boundary,
            root_alias_equal=original.observation.root_id == erased.observation.root_id,
        ))
    return tuple(sorted(result, key=lambda pair: (
        pair.base.observation.ordinal or 0, pair.base.observation.piece_id,
    )))


def _public_observations(rows: Sequence[Any]) -> tuple[LearnerObservation, ...]:
    observations = tuple(
        row if isinstance(row, LearnerObservation) else _as_observation(row)
        for row in rows
    )
    if any(row.rendering != "obs" or row.part != 1 for row in observations):
        raise FormatError("panel replay accepts part=1 observation inputs only")
    ids = [row.piece_id for row in observations]
    if len(set(ids)) != len(ids):
        raise FormatError("panel replay repeats an observation piece ID")
    return observations


def _trace_map(result: Any, observations: Sequence[LearnerObservation]) -> dict[str, Any]:
    if isinstance(result, Mapping):
        missing = [row.piece_id for row in observations if row.piece_id not in result]
        if missing:
            raise FormatError("replay output does not cover its learner inputs")
        return {row.piece_id: result[row.piece_id] for row in observations}
    if isinstance(result, (str, bytes)) or not isinstance(result, Sequence):
        raise FormatError("replay callback must return a trace sequence or piece mapping")
    if len(result) != len(observations):
        raise FormatError("replay output length differs from its learner inputs")
    return {row.piece_id: value for row, value in zip(observations, result, strict=True)}


def cue_hard_panel(
    pairs: Sequence[CuePair],
    base_stream: Sequence[LearnerObservation | Mapping[str, Any]],
    cue_stream: Sequence[LearnerObservation | Mapping[str, Any]],
    replay_causal: Callable[[tuple[LearnerObservation, ...]], Any],
    replay_equal_prefix: Callable[[tuple[LearnerObservation, ...], LearnerObservation], Any],
) -> CuePanelResult:
    """Replay cue streams causally and compare each pair on a copied common t−1 prefix.

    Both callbacks receive learner-only inputs. The equal-prefix callback must
    begin from a fresh state for each call; it receives the identical base prefix
    for the original and removed text.
    """
    if not callable(replay_causal) or not callable(replay_equal_prefix):
        raise FormatError("cue replay callbacks must be callable")
    base = _public_observations(base_stream)
    cue = _public_observations(cue_stream)
    base_by_id = {row.piece_id: row for row in base}
    cue_by_id = {row.piece_id: row for row in cue}
    base_causal = _trace_map(replay_causal(base), base)
    cue_causal = _trace_map(replay_causal(cue), cue)
    comparisons = []
    counts: Counter[str] = Counter()
    for pair in pairs:
        piece_id = pair.base.observation.piece_id
        if piece_id not in base_by_id or piece_id not in cue_by_id:
            raise FormatError("cue pair is absent from its learner replay stream")
        if base_by_id[piece_id] != pair.base.observation or cue_by_id[piece_id] != pair.variant.observation:
            raise FormatError("cue replay inputs differ from the joined pair")
        base_ordinal = pair.base.observation.ordinal
        cue_ordinal = pair.variant.observation.ordinal
        if base_ordinal is None or cue_ordinal is None or base_ordinal != cue_ordinal:
            raise FormatError("cue pair needs matching full-stream ordinals")
        if base_ordinal > len(base) or cue_ordinal > len(cue):
            raise FormatError("cue pair ordinal is outside its stream")
        prefix = tuple(base[:base_ordinal - 1])
        if tuple(row.piece_id for row in prefix) != tuple(
            row.piece_id for row in cue[:cue_ordinal - 1]
        ):
            raise FormatError("cue pair does not have an identical t−1 piece-ID prefix")
        equal_base = replay_equal_prefix(tuple(prefix), base_by_id[piece_id])
        equal_cue = replay_equal_prefix(tuple(prefix), cue_by_id[piece_id])
        comparisons.append(CueComparison(
            pair=pair, causal_base=base_causal[piece_id], causal_variant=cue_causal[piece_id],
            equal_prefix_base=equal_base, equal_prefix_variant=equal_cue,
        ))
        counts[pair.boundary] += 1
    return CuePanelResult(
        comparisons=tuple(comparisons),
        by_boundary=tuple((key, counts.get(key, 0)) for key in ("none", "return")),
    )


@dataclass(frozen=True, kw_only=True)
class LiveItemProvenance:
    item_id: str
    created_step: int
    source_root_ids: tuple[str, ...]
    root_commit_steps: tuple[tuple[str, int], ...]
    last_used_step: int | None
    parent_item_id: str | None = None


@dataclass(frozen=True, kw_only=True)
class RankedNeighbourCandidate:
    rank: int
    item_id: str
    committed_step: int | None
    live_roots: tuple[str, ...]
    root_commit_steps: tuple[tuple[str, int], ...]
    fit: float | None
    gain: float | None
    surprise: float | None
    stage: str
    last_used_step: int | None = None


@dataclass(frozen=True, kw_only=True)
class NeighbourSearch:
    world_hash: str
    variant_hash: str
    piece_id: str
    step: int
    live_items: tuple[LiveItemProvenance, ...]
    candidates: tuple[RankedNeighbourCandidate, ...] | None


@dataclass(frozen=True, kw_only=True)
class PairedSignalMetric:
    kind: str
    signal: SignalName
    pairs: int
    wins: int
    ties: int
    losses: int
    rate: float | None
    win_rate: float | None
    tie_rate: float | None


@dataclass(frozen=True, kw_only=True)
class NeighbourPanelResult:
    searches: tuple[NeighbourSearch, ...]
    signal_rows: tuple[SignalRow, ...]
    aucs: tuple[tuple[str, AucResult], ...]
    paired: tuple[PairedSignalMetric, ...]
    exclusions: tuple[tuple[str, int], ...]


def live_provenance_snapshot(
    metas: Sequence[Any],
    chain: Sequence[Any],
    *,
    before_step: int,
    revoked_roots: Iterable[str] = (),
) -> tuple[LiveItemProvenance, ...]:
    """Reconstruct the active store provenance strictly before one observation.

    The chain establishes creation, commits, revocations, and source roots.
    Usage recency is copied separately and never changes attribution or rank.
    """
    if type(before_step) is not int or before_step < 1:
        raise FormatError("before_step must be a positive observation step")
    current_metas = {
        _field(meta, "item_id"): meta
        for meta in metas
        if type(_field(meta, "item_id")) is str
    }
    roots_revoked = set(revoked_roots)
    states: dict[str, dict[str, Any]] = {}
    root_steps: dict[str, int] = {}
    created_steps: dict[str, int] = {}
    entries = sorted(chain, key=lambda entry: _field(entry, "seq", 0))
    for entry in entries:
        step = _field(entry, "step")
        if type(step) is not int or step >= before_step:
            continue
        event = _field(entry, "event")
        item_id = _field(entry, "item_id")
        root_id = _field(entry, "root_id")
        if event == "revoke_root" and type(root_id) is str:
            roots_revoked.add(root_id)
            continue
        if type(item_id) is not str:
            continue
        if event in ("add", "spawn_child"):
            created_steps.setdefault(item_id, step)
            for root in (_field(entry, "after_source_root_ids", ()) or ()):
                root_steps.setdefault(root, step)
        elif event == "commit" and type(root_id) is str:
            root_steps[root_id] = step
        roots = _field(entry, "after_source_root_ids")
        marks = _field(entry, "after_marks")
        usage = _field(entry, "after_usage")
        before = states.get(item_id, {})
        states[item_id] = {
            "step": step,
            "event": event,
            "roots": tuple(before.get("roots", ()) if roots is None else roots),
            "marks": before.get("marks") if marks is None else marks,
            "usage": before.get("usage") if usage is None else usage,
        }
    result = []
    for item_id, state in sorted(states.items()):
        marks = state["marks"]
        replaced_by = None if marks is None else marks[1]
        revoked = False if marks is None else bool(marks[2])
        if revoked or replaced_by is not None:
            continue
        roots = tuple(sorted(set(state["roots"]) - roots_revoked))
        if not roots:
            continue
        steps = tuple(sorted(
            (root, root_steps[root]) for root in roots if root in root_steps and root_steps[root] < before_step
        ))
        roots = tuple(root for root, _ in steps)
        if not roots:
            continue
        usage = state["usage"]
        last_used = usage[1] if isinstance(usage, (tuple, list)) and len(usage) == 2 else None
        meta = current_metas.get(item_id)
        lineage = _field(meta, "lineage")
        parent_id = _field(lineage, "parent_item_id")
        created = created_steps.get(item_id, state["step"])
        result.append(LiveItemProvenance(
            item_id=item_id, created_step=created, source_root_ids=roots,
            root_commit_steps=steps, last_used_step=last_used, parent_item_id=parent_id,
        ))
    return tuple(result)


def neighbour_search_from_part(
    part: Any,
    live_items: Sequence[LiveItemProvenance],
    *,
    world_hash: str,
    variant_hash: str,
    piece_id: str,
    step: int,
) -> NeighbourSearch:
    """Combine real ranked evidence with a separate t−1 live provenance snapshot."""
    if type(step) is not int or step < 1:
        raise FormatError("neighbour step must be a positive integer")
    judge = _field(part, "judge")
    evidence = tuple(_field(part, "candidate_evidence", ()) or ())
    evidence_by_id = {_field(row, "item_id"): row for row in evidence}
    if len(evidence_by_id) != len(evidence):
        raise FormatError("candidate evidence repeats an item ID")
    ranked = tuple(_field(judge, "candidates", ()) or ())
    if not ranked:
        ranked = evidence
    snapshot = {row.item_id: row for row in live_items}
    candidates = []
    for rank, candidate in enumerate(ranked, 1):
        item_id = _field(candidate, "item_id")
        if type(item_id) is not str:
            raise FormatError("ranked candidates need item IDs")
        scored = evidence_by_id.get(item_id)
        live = snapshot.get(item_id)
        if live is not None and live.created_step >= step:
            live = None
        fit = _field(scored, "fit", _field(candidate, "fit"))
        gain = _field(scored, "gain")
        surprise = _field(scored, "surprise")
        stage = _field(scored, "stage", "unverified")
        candidates.append(RankedNeighbourCandidate(
            rank=rank, item_id=item_id,
            committed_step=None if live is None else live.created_step,
            live_roots=() if live is None else live.source_root_ids,
            root_commit_steps=() if live is None else live.root_commit_steps,
            fit=_finite_optional("fit", fit, fit=True),
            gain=_finite_optional("gain", gain),
            surprise=_finite_optional("surprise", surprise),
            stage="unverified" if stage is None else str(stage),
            last_used_step=None if live is None else live.last_used_step,
        ))
    return NeighbourSearch(
        world_hash=world_hash, variant_hash=variant_hash, piece_id=piece_id, step=step,
        live_items=tuple(live_items), candidates=tuple(candidates),
    )


def _neighbour_row(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise FormatError("neighbour pair rows must be mappings")
    kind = value.get("kind")
    contexts = value.get("contexts")
    later_first = value.get("later_first_piece")
    if kind not in ("structure-shared-cell", "structure", "entity"):
        raise FormatError("unknown neighbour pair kind")
    if not isinstance(contexts, (tuple, list)) or len(contexts) != 2 or any(
        type(context) is not str or not context for context in contexts
    ):
        raise FormatError("neighbour pair needs two context IDs")
    if value.get("table_at") != "initial" or type(later_first) is not str:
        raise FormatError("neighbour pair must reference an initial table and later-first piece")
    return {**value, "kind": kind, "contexts": tuple(contexts), "later_first_piece": later_first}


def neighbour_panel(
    pair_rows: Sequence[Mapping[str, Any]],
    evidence: Sequence[ObsEvidence],
    observations: Sequence[LearnerObservation | Mapping[str, Any]],
    run_search: Callable[[LearnerObservation], NeighbourSearch],
    *,
    verify_candidates: Callable[[LearnerObservation, NeighbourSearch], NeighbourSearch] | None = None,
) -> NeighbourPanelResult:
    """Evaluate pair candidates after gold-free searches and t−1 provenance freeze.

    run_search receives learner-only inputs and must snapshot the store before
    handling the current observation. verify_candidates, when supplied, runs
    before labels are joined and must use an independent diagnostic meter scope.
    """
    if not callable(run_search) or (
        verify_candidates is not None and not callable(verify_candidates)
    ):
        raise FormatError("neighbour search callbacks must be callable")
    public = _public_observations(observations)
    searches = []
    for index, observation in enumerate(public, 1):
        search = run_search(observation)
        if not isinstance(search, NeighbourSearch):
            raise FormatError("neighbour search callback must return NeighbourSearch")
        expected_step = observation.ordinal or index
        if search.piece_id != observation.piece_id or search.step != expected_step:
            raise FormatError("neighbour search does not match the current observation")
        if verify_candidates is not None:
            before_verify = search
            search = verify_candidates(observation, before_verify)
            if not isinstance(search, NeighbourSearch):
                raise FormatError("candidate verifier must return NeighbourSearch")
            if (
                (search.world_hash, search.variant_hash, search.piece_id, search.step, search.live_items)
                != (
                    before_verify.world_hash, before_verify.variant_hash, before_verify.piece_id,
                    before_verify.step, before_verify.live_items,
                )
            ):
                raise FormatError("candidate verification changed its t−1 snapshot or stream identity")
            prior_candidates = before_verify.candidates
            verified_candidates = search.candidates
            if (prior_candidates is None) != (verified_candidates is None):
                raise FormatError("candidate verification changed searched status")
            if prior_candidates is not None and verified_candidates is not None:
                prior_identity = tuple(
                    (row.rank, row.item_id, row.committed_step, row.live_roots,
                     row.root_commit_steps, row.last_used_step)
                    for row in prior_candidates
                )
                verified_identity = tuple(
                    (row.rank, row.item_id, row.committed_step, row.live_roots,
                     row.root_commit_steps, row.last_used_step)
                    for row in verified_candidates
                )
                if prior_identity != verified_identity:
                    raise FormatError("candidate verification changed rank or live provenance")
        if any(item.created_step >= search.step for item in search.live_items):
            raise FormatError("neighbour live snapshot contains a current or future commit")
        if any(candidate.committed_step is not None and candidate.committed_step >= search.step
               for candidate in (search.candidates or ())):
            raise FormatError("neighbour candidate contains a current or future commit")
        searches.append(search)

    # The search results are now fixed. Evaluator-only context labels are joined
    # after all learner callbacks and optional extra verification have returned.
    evidence_by_key: dict[tuple[str, str, str], ObsEvidence] = {}
    context_by_root: dict[str, str] = {}
    for row in evidence:
        if row.label is None or row.observation.part != 1 or row.observation.rendering != "obs":
            continue
        key = (row.world_hash, row.variant_hash, row.observation.piece_id)
        if key in evidence_by_key:
            raise FormatError("neighbour evidence repeats a world/variant/piece key")
        evidence_by_key[key] = row
        root = row.observation.root_id
        if root is not None:
            prior = context_by_root.setdefault(root, row.label.context)
            if prior != row.label.context:
                raise FormatError("one source root has conflicting context labels")

    pair_specs = tuple(_neighbour_row(row) for row in pair_rows)
    anchors: dict[tuple[str, str, str, str], int] = {}
    for pair in pair_specs:
        contexts = pair["contexts"]
        anchor_rows = [
            row for row in evidence_by_key.values()
            if row.observation.piece_id == pair["later_first_piece"]
            and (pair.get("world_hash") is None or row.world_hash == pair["world_hash"])
            and (pair.get("variant_hash") is None or row.variant_hash == pair["variant_hash"])
        ]
        if len(anchor_rows) != 1 or anchor_rows[0].label.context != contexts[1]:
            raise FormatError("later_first_piece does not anchor the second initial context")
        anchor = anchor_rows[0].observation.ordinal
        if anchor is None:
            raise FormatError("neighbour evidence needs full-stream ordinals")
        first = min(
            row.observation.ordinal or 0 for row in evidence_by_key.values()
            if row.world_hash == anchor_rows[0].world_hash
            and row.variant_hash == anchor_rows[0].variant_hash
            and row.label is not None and row.label.context == contexts[1]
        )
        if first != anchor:
            raise FormatError("later_first_piece is not the first observation of its context")
        anchors[(
            pair["kind"], pair["later_first_piece"],
            anchor_rows[0].world_hash, anchor_rows[0].variant_hash,
        )] = anchor

    pair_by_kind = {pair["kind"] for pair in pair_specs}
    exclusions: Counter[str] = Counter()
    signal_rows: list[SignalRow] = []
    paired_values: dict[tuple[str, str, str, int, str, tuple[str, str]], dict[str, dict[str, float]]] = {}
    seen_samples: set[tuple[str, str, int, str, tuple[str, str]]] = set()
    for search in searches:
        gold = evidence_by_key.get((search.world_hash, search.variant_hash, search.piece_id))
        if gold is None or gold.label is None:
            exclusions["label_join_missing"] += 1
            continue
        for pair in pair_specs:
            contexts = pair["contexts"]
            if pair.get("world_hash") is not None and pair["world_hash"] != search.world_hash:
                continue
            if pair.get("variant_hash") is not None and pair["variant_hash"] != search.variant_hash:
                continue
            if gold.label.context not in contexts:
                continue
            anchor = anchors[(
                pair["kind"], pair["later_first_piece"], search.world_hash, search.variant_hash,
            )]
            if search.step < anchor:
                continue
            sample_key = (search.world_hash, search.variant_hash, search.step, pair["kind"], contexts)
            if sample_key in seen_samples:
                exclusions["duplicate_pair_sample"] += 1
                continue
            seen_samples.add(sample_key)
            live_roots_by_context: dict[str, set[str]] = {context: set() for context in contexts}
            live_root_set: set[str] = set()
            for item in search.live_items:
                for root in item.source_root_ids:
                    if root in live_root_set:
                        continue
                    live_root_set.add(root)
                    context = context_by_root.get(root)
                    if context in live_roots_by_context:
                        live_roots_by_context[context].add(root)
            formed = {context: bool(roots) for context, roots in live_roots_by_context.items()}
            if not all(formed.values()):
                exclusions["unformed_context"] += 1
                continue
            if search.candidates is None:
                exclusions["unsearched"] += 1
            representatives: dict[str, RankedNeighbourCandidate] = {}
            live_item_map = {item.item_id: item for item in search.live_items}
            for candidate in sorted(search.candidates or (), key=lambda row: row.rank):
                if candidate.committed_step is None:
                    exclusions["candidate_not_live_at_t_minus_1"] += 1
                    continue
                if candidate.committed_step >= search.step:
                    exclusions["candidate_not_live_at_t_minus_1"] += 1
                    continue
                live_item = live_item_map.get(candidate.item_id)
                if live_item is None:
                    exclusions["candidate_missing_live_item"] += 1
                    continue
                roots = set(candidate.live_roots)
                if not roots:
                    exclusions["candidate_missing_provenance"] += 1
                    continue
                if roots != set(live_item.source_root_ids):
                    exclusions["candidate_provenance_mismatch"] += 1
                    continue
                if candidate.committed_step != live_item.created_step:
                    exclusions["candidate_provenance_mismatch"] += 1
                    continue
                if any(
                    step >= search.step
                    for root, step in candidate.root_commit_steps
                    if root in roots
                ) or set(dict(candidate.root_commit_steps)) != roots:
                    exclusions["candidate_not_live_at_t_minus_1"] += 1
                    continue
                if roots - set(context_by_root):
                    exclusions["candidate_unassigned_provenance"] += 1
                    continue
                known_contexts = {context_by_root[root] for root in roots}
                if len(known_contexts) > 1:
                    exclusions["candidate_mixed_provenance"] += 1
                    continue
                if len(known_contexts) != 1 or not roots <= live_root_set:
                    exclusions["candidate_missing_live_provenance"] += 1
                    continue
                context = next(iter(known_contexts))
                if context not in contexts:
                    exclusions["candidate_not_in_pair"] += 1
                    continue
                representatives.setdefault(context, candidate)
            same_context = gold.label.context
            other_context = contexts[1] if same_context == contexts[0] else contexts[0]
            same = representatives.get(same_context)
            other = representatives.get(other_context)
            if same is None:
                exclusions["same_context_not_retrieved"] += 1
            if other is None:
                exclusions["neighbour_not_retrieved"] += 1
            values: dict[str, dict[str, float]] = {}
            for side, candidate in (("same", same), ("neighbour", other)):
                raw = {
                    "f": None if candidate is None else candidate.fit,
                    "G": None if candidate is None else candidate.gain,
                    "z": None if candidate is None or candidate.surprise is None else -candidate.surprise,
                }
                values[side] = {}
                for signal in _SIGNALS:
                    value = _finite_optional(signal, raw[signal], fit=signal == "f")
                    status = "OK" if value is not None else "MISSING"
                    reason = None
                    if value is None:
                        reason = (
                            "not_retrieved" if candidate is None
                            else "unverified" if candidate.stage == "unverified"
                            else "signal_unavailable"
                        )
                    if value is None:
                        exclusions[f"{side}_{reason}"] += 1
                    else:
                        values[side][signal] = value
                    positive_case = "accommodate" if signal in ("f", "G") else "form"
                    negative_case = "form" if signal in ("f", "G") else "assimilate"
                    candidate_id = "missing" if candidate is None else candidate.item_id
                    signal_rows.append(SignalRow(
                        run_id="neighbour", split="dev", world_hash=search.world_hash,
                        variant_hash=search.variant_hash, rendering="obs", tier="base", m=3,
                        stratum=pair["kind"], panel="neighbours", signal=signal,
                        piece_id=f"{search.piece_id}:{pair['kind']}:{side}:{candidate_id}",
                        part=1, value=value, status=status, reason=reason,
                        stage="unretrieved" if candidate is None else candidate.stage,
                        selected_id=None if candidate is None else candidate.item_id,
                        case=positive_case if side == "same" else negative_case,
                        ordinal=search.step,
                        context_pair=contexts,
                    ))
            paired_values[(search.world_hash, search.variant_hash, search.piece_id,
                           search.step, pair["kind"], contexts)] = values

    aucs: list[tuple[str, AucResult]] = []
    for signal in _SIGNALS:
        signal_subset = [row for row in signal_rows if row.signal == signal]
        for kind in sorted(pair_by_kind):
            kind_rows = [row for row in signal_subset if row.stratum == kind]
            if kind_rows:
                result = aggregate_auc([replace(row, stratum="all") for row in kind_rows]).pooled
            else:
                result = _empty_auc_result(
                    signal, stratum=kind, panel="neighbours", reason="no eligible pair samples",
                )
            aucs.append((kind, result))
        pooled_rows = [
            replace(row, stratum="all") for row in signal_subset
            if row.stratum == "structure-shared-cell"
        ]
        pooled_result = aggregate_auc(pooled_rows).pooled if pooled_rows else _empty_auc_result(
            signal, stratum="pooled", panel="neighbours", reason="no eligible pair samples",
        )
        aucs.append(("pooled", pooled_result))

    paired = []
    for kind in sorted(pair_by_kind):
        for signal in _SIGNALS:
            wins = ties = losses = 0
            for sample_key, sides in paired_values.items():
                if sample_key[4] != kind:
                    continue
                same_value = sides.get("same", {}).get(signal)
                other_value = sides.get("neighbour", {}).get(signal)
                if same_value is None or other_value is None:
                    continue
                if same_value > other_value:
                    wins += 1
                elif same_value == other_value:
                    ties += 1
                else:
                    losses += 1
            count = wins + ties + losses
            paired.append(PairedSignalMetric(
                kind=kind, signal=signal, pairs=count, wins=wins, ties=ties, losses=losses,
                rate=None if not count else (wins + 0.5 * ties) / count,
                win_rate=None if not count else wins / count,
                tie_rate=None if not count else ties / count,
            ))
    return NeighbourPanelResult(
        searches=tuple(searches), signal_rows=tuple(signal_rows), aucs=tuple(aucs),
        paired=tuple(paired), exclusions=tuple(sorted(exclusions.items())),
    )


@dataclass(frozen=True, kw_only=True)
class QuestionPanelQuestion:
    pair_id: str
    layer: str
    question: Any


@dataclass(frozen=True, kw_only=True)
class QuestionPanelScore:
    pair_id: str
    layer: str
    state: str
    valid_when: str
    gold: str
    answer: str | None
    correct: bool | None


@dataclass(frozen=True, kw_only=True)
class QuestionPanelResult:
    questions: tuple[QuestionPanelQuestion, ...]
    scores: tuple[QuestionPanelScore, ...]


def question_pair_questions(
    pair_rows: Sequence[Mapping[str, Any]],
    public_texts: Mapping[str, str],
) -> tuple[QuestionPanelQuestion, ...]:
    """Build actual generation Questions from public IDs and text only."""
    from fcl.contracts.files import Question

    hashes = {
        (row.get("world_hash"), row.get("variant_hash"))
        for row in pair_rows if isinstance(row, Mapping)
    }
    if len(hashes) > 1:
        raise FormatError("question-pair helper accepts one world/variant at a time")
    result = []
    for row_index, row in enumerate(pair_rows):
        if not isinstance(row, Mapping):
            raise FormatError("question-pair rows must be mappings")
        pair_id = row.get("pair_id")
        if pair_id is None:
            pair_id = f"{row.get('piece_id', 'pair')}:{row.get('stmt', row_index)}"
        if type(pair_id) is not str:
            raise FormatError("question-pair IDs must be strings")
        layers = row.get("layers")
        entries = []
        if isinstance(layers, Mapping):
            for layer in ("same", "other", "structure"):
                record = layers.get(layer)
                if record is None:
                    continue
                entries.append((layer, _field(record, "question_id"), None))
        else:
            layer = row.get("condition", row.get("layer"))
            if layer not in ("same", "other", "structure"):
                raise FormatError("flat question-pair row has an unknown layer")
            entries.append((layer, row.get("question_id"), row.get("text")))
        for layer, question_id, _inline_text in entries:
            if type(question_id) is not str or not question_id:
                raise FormatError("question-pair layer needs a public question ID")
            text_value = public_texts.get(question_id)
            if type(text_value) is not str or not text_value:
                raise FormatError("question-pair ID has no public question text")
            result.append(QuestionPanelQuestion(
                pair_id=pair_id, layer=layer,
                question=Question(item_id=question_id, question=text_value, options=None),
            ))
    keys = [(row.pair_id, row.layer) for row in result]
    if len(set(keys)) != len(keys):
        raise FormatError("question-pair rows repeat a pair/layer")
    return tuple(result)


def question_pair_panel(
    pair_rows: Sequence[Mapping[str, Any]],
    public_texts: Mapping[str, str],
    piece_observations: Mapping[str, LearnerObservation],
    world_observations: Mapping[Any, Sequence[LearnerObservation]],
    run_question: Callable[[Any, tuple[LearnerObservation, ...]], Any],
) -> QuestionPanelResult:
    """Evaluate each public question from fresh piece-alone and world inputs.

    The callback sees only the actual Question and a tuple of learner-only
    observations. Pair gold and valid_when stay in the evaluator.
    """
    if not callable(run_question):
        raise FormatError("question replay callback must be callable")
    question_rows = question_pair_questions(pair_rows, public_texts)
    pairs_by_id: dict[str, Mapping[str, Any]] = {}
    for index, row in enumerate(pair_rows):
        pair_id = row.get("pair_id")
        if pair_id is None:
            pair_id = f"{row.get('piece_id', 'pair')}:{row.get('stmt', index)}"
        if pair_id in pairs_by_id:
            raise FormatError("question-pair ID is repeated")
        pairs_by_id[pair_id] = row
    scores = []
    from fcl.contracts.matching import find_values

    for item in question_rows:
        pair = pairs_by_id[item.pair_id]
        piece_id = pair.get("piece_id")
        gold = pair.get("gold")
        valid_when = pair.get("valid_when")
        if type(piece_id) is not str or type(gold) is not str or valid_when not in ("world", "piece-alone"):
            raise FormatError("question-pair evaluator row lacks piece, gold, or valid_when")
        if piece_id not in piece_observations:
            raise FormatError("question-pair piece is absent from public observations")
        world_hash, variant_hash = pair.get("world_hash"), pair.get("variant_hash")
        world = world_observations.get((world_hash, variant_hash))
        if world is None:
            world = world_observations.get(world_hash)
        if world is None and len(world_observations) == 1:
            world = next(iter(world_observations.values()))
        if world is None:
            raise FormatError("question-pair world stream is absent")
        world_stream = _public_observations(world)
        piece_stream = (piece_observations[piece_id],)
        world_by_id = {row.piece_id: row for row in world_stream}
        if world_by_id.get(piece_id) != piece_stream[0]:
            raise FormatError("piece-alone row differs from the selected public world row")
        for state, stream in (("piece-alone", piece_stream), ("world", world_stream)):
            answer_result = run_question(item.question, tuple(stream))
            line = _field(answer_result, "answer_line")
            answer = None if line is None else str(line)
            matches = () if answer is None else find_values(answer, "outcome")
            scores.append(QuestionPanelScore(
                pair_id=item.pair_id, layer=item.layer, state=state,
                valid_when=valid_when, gold=gold, answer=answer,
                correct=(matches == (gold,)) if state == valid_when else None,
            ))
    return QuestionPanelResult(questions=question_rows, scores=tuple(scores))


def route_physical_aliases(events: Iterable[Mapping[str, Any] | Any]) -> dict[str, tuple[str, ...]]:
    """Group physical IDs by the logical route that they inherit."""
    aliases: dict[str, list[str]] = {}
    for event in events:
        route_id = _field(event, "route_id")
        physical_id = _field(event, "physical_id")
        relation = _field(event, "relation")
        if type(route_id) is not str or not route_id or type(physical_id) is not str or not physical_id:
            raise FormatError("route alias events need route and physical IDs")
        if relation not in ("initial", "buffer_to_item", "parent_to_child", "return", "same"):
            raise FormatError("route alias event has an unknown relation")
        group = aliases.setdefault(route_id, [])
        if physical_id not in group:
            group.append(physical_id)
    return {route: tuple(physical) for route, physical in sorted(aliases.items())}


@dataclass(frozen=True, kw_only=True)
class ScriptInputEvent:
    kind: str
    piece_id: str | None
    text: str
    question: Any | None = None


@dataclass(frozen=True, kw_only=True)
class ScriptTrace:
    events: tuple[Mapping[str, Any], ...]
    complete: bool = True
    cutoff_w: int | None = None


@dataclass(frozen=True, kw_only=True)
class FormationPanelResult:
    runs: tuple[Mapping[str, Any], ...]
    m_sensitivity: tuple[Mapping[str, Any], ...]
    w_sensitivity: tuple[Mapping[str, Any], ...]


def _script_parts(script: Any) -> tuple[str, str, int, tuple[Mapping[str, Any], ...], tuple[Mapping[str, Any], ...], Mapping[str, str]]:
    learner = tuple(_field(script, "learner", ()) or ())
    oracle = tuple(_field(script, "oracle", ()) or ())
    header = _field(script, "header")
    if header is None:
        header = oracle[0] if oracle else None
    script_id = _field(script, "script_id", _field(header, "script_id"))
    kind = _field(header, "script")
    m = _field(header, "m")
    question_texts = _field(script, "question_texts", {}) or {}
    if (type(script_id) is not str or kind not in ("return", "mixed", "ask")
            or type(m) is not int or m < 1 or not isinstance(question_texts, Mapping)):
        raise FormatError("formation script header is incomplete")
    if not learner or not oracle:
        raise FormatError("formation script needs learner and evaluator rows")
    return script_id, kind, m, learner, oracle, question_texts


def _public_script_events(script: Any) -> tuple[ScriptInputEvent, ...]:
    from fcl.contracts.files import Question

    _, _, _, learner, oracle, question_texts = _script_parts(script)
    schedule: dict[int, list[Mapping[str, Any]]] = defaultdict(list)
    for row in oracle:
        kind = _field(row, "kind")
        if kind in ("header", "step"):
            continue
        after = _field(row, "after")
        if type(after) is not int or after < 0:
            raise FormatError("formation event has an invalid observation index")
        schedule[after].append(row)
    result: list[ScriptInputEvent] = []
    for row in sorted(learner, key=lambda value: _field(value, "seq", 0)):
        seq = _field(row, "seq")
        piece_id = _field(row, "piece_id")
        text_value = _field(row, "text")
        if type(seq) is not int or seq < 1 or type(piece_id) is not str or type(text_value) is not str:
            raise FormatError("formation learner row is malformed")
        if seq == 1:
            result.extend(
                ScriptInputEvent(
                    kind="reply", piece_id=None, text=str(_field(event, "answer", "")),
                )
                for event in schedule.get(0, ()) if _field(event, "kind") == "reply"
            )
        result.append(ScriptInputEvent(kind="obs", piece_id=piece_id, text=text_value))
        for event in schedule.get(seq, ()):
            event_kind = _field(event, "kind")
            if event_kind == "reply":
                result.append(ScriptInputEvent(
                    kind="reply", piece_id=None, text=str(_field(event, "answer", "")),
                ))
            elif event_kind == "question":
                question_id = _field(event, "question_id")
                question_text = question_texts.get(question_id)
                if type(question_id) is not str or type(question_text) is not str:
                    raise FormatError("formation question has no public ID/text")
                result.append(ScriptInputEvent(
                    kind="question", piece_id=question_id, text=question_text,
                    question=Question(item_id=question_id, question=question_text, options=None),
                ))
    if any(after > len(learner) for after in schedule):
        raise FormatError("formation schedule extends past its learner observations")
    return tuple(result)


def _write_rows(event: Any) -> tuple[Any, ...]:
    writes = _field(event, "writes", ()) or ()
    if isinstance(writes, (str, bytes)):
        raise FormatError("formation writes must be a sequence")
    return tuple(writes)


def _script_answer_context_by_root(
    oracle: Sequence[Mapping[str, Any]], events: Sequence[Mapping[str, Any]],
) -> dict[str, str]:
    """Align same-time scripted replies by local occurrence, never by gold text."""
    contexts_by_after: dict[int, list[str]] = defaultdict(list)
    for row in oracle:
        if _field(row, "kind") == "reply":
            after, context = _field(row, "after"), _field(row, "context")
            if type(after) is not int or type(context) is not str:
                raise FormatError("oracle reply needs an observation index and context")
            contexts_by_after[after].append(context)
    seen: Counter[int] = Counter()
    seen_calls: set[tuple[int, str, int]] = set()
    result: dict[str, str] = {}
    for event in events:
        if _field(event, "trigger") != "answer":
            continue
        after, root = _field(event, "after"), _field(event, "root_id")
        if type(after) is not int or type(root) is not str:
            continue
        occurrence = _field(event, "occurrence")
        if type(occurrence) is not int or occurrence < 1:
            occurrence = seen[after] + 1
        identity = (after, root, occurrence)
        if identity in seen_calls:
            continue
        if occurrence != seen[after] + 1:
            raise FormatError("answer trace occurrence does not match local reply order")
        seen[after] = occurrence
        seen_calls.add(identity)
        contexts = contexts_by_after.get(after, ())
        if occurrence <= len(contexts):
            result[root] = contexts[occurrence - 1]
    return result


def _script_question_outcomes(
    oracle: Sequence[Mapping[str, Any]], trace: ScriptTrace,
) -> tuple[Mapping[str, Any], ...]:
    """Join actual question calls to evaluator rows by time, ID, and occurrence."""
    from fcl.contracts import vocab
    from fcl.contracts.matching import find_values, normalize

    expected: dict[tuple[int, str], list[Mapping[str, Any]]] = defaultdict(list)
    for row in oracle:
        if _field(row, "kind") != "question":
            continue
        after, question_id = _field(row, "after"), _field(row, "question_id")
        if type(after) is not int or type(question_id) is not str:
            raise FormatError("oracle question needs an observation index and public question ID")
        expected[(after, question_id)].append(row)

    seen: Counter[tuple[int, str]] = Counter()
    outcomes: list[Mapping[str, Any]] = []
    for event in trace.events:
        if _field(event, "trigger") != "question":
            continue
        after, question_id = _field(event, "after"), _field(event, "question_id")
        if type(after) is not int or type(question_id) is not str:
            raise FormatError("question trace needs a local observation index and public question ID")
        key = (after, question_id)
        seen[key] += 1
        occurrence = seen[key]
        supplied_occurrence = _field(event, "occurrence", occurrence)
        if supplied_occurrence != occurrence:
            raise FormatError("question trace occurrence does not match local call order")
        rows = expected.get(key, ())
        if occurrence > len(rows):
            outcomes.append({
                "after": after, "question_id": question_id, "occurrence": occurrence,
                "stage": None, "response_kind": _field(event, "response_kind"),
                "answer_line": _field(event, "answer_line"), "status": "unmatched_oracle",
                "correct": None,
            })
            continue

        target = rows[occurrence - 1]
        answer_line = _field(event, "answer_line")
        response_kind = _field(event, "response_kind")
        gold = _field(target, "gold")
        domain = _field(target, "value_domain")
        if response_kind == "unavailable":
            status, correct = "unavailable", None
        elif gold == vocab.HOLD_ANSWER:
            status, correct = "scored", response_kind == "hold"
        elif response_kind != "answer" or type(answer_line) is not str or type(domain) is not str:
            status, correct = "scored", False
        elif domain == "person":
            status, correct = "scored", normalize(answer_line) == normalize(gold)
        else:
            status, correct = "scored", find_values(answer_line, domain) == (gold,)
        outcomes.append({
            "after": after, "question_id": question_id, "occurrence": occurrence,
            "stage": _field(target, "stage"), "response_kind": response_kind,
            "answer_line": answer_line, "status": status, "correct": correct,
        })

    for key, rows in expected.items():
        missing_from = seen[key] + 1
        for occurrence in range(missing_from, len(rows) + 1):
            target = rows[occurrence - 1]
            outcomes.append({
                "after": key[0], "question_id": key[1], "occurrence": occurrence,
                "stage": _field(target, "stage"), "response_kind": None,
                "answer_line": None, "status": "not_observed", "correct": None,
            })
    return tuple(sorted(outcomes, key=lambda row: (
        row["after"], row["question_id"], row["occurrence"],
    )))


def _script_metric(
    script_id: str,
    kind: str,
    m: int,
    learner: Sequence[Mapping[str, Any]],
    oracle: Sequence[Mapping[str, Any]],
    trace: ScriptTrace,
) -> dict[str, Any]:
    if not isinstance(trace, ScriptTrace):
        raise FormatError("formation replay must return ScriptTrace")
    steps = {row["piece_id"]: row for row in oracle if _field(row, "kind") == "step"}
    context_by_root: dict[str, str] = {}
    for row in trace.events:
        if _field(row, "trigger") == "obs":
            piece_id, root_id = _field(row, "piece_id"), _field(row, "root_id")
            step = steps.get(piece_id)
            if type(root_id) is str and step is not None:
                context_by_root[root_id] = step["context"]
    context_by_root.update(_script_answer_context_by_root(oracle, trace.events))

    opens = sum(
        bool(_field(row, "opened_buffer", False))
        for row in trace.events if _field(row, "trigger") == "obs"
    )
    opening_events = tuple(
        row for row in trace.events
        if _field(row, "trigger") == "obs" and bool(_field(row, "opened_buffer", False))
    )
    opening_replies = 0
    join_replies = 0
    commits: Counter[str] = Counter()
    commit_lags = []
    late_duplicates = 0
    early_seed = 0
    early_seed_openings = 0
    unknown_routes = 0
    unattributed_commits = 0
    route_events = []
    fresh = tuple(_field(oracle[0], "fresh", ()))
    target_contexts = set(fresh)
    target_first: dict[str, int] = {}
    for row in steps.values():
        if row["context"] in target_contexts:
            target_first[row["context"]] = min(target_first.get(row["context"], row["after"]), row["after"])
    first_target = min(
        target_first.values(), default=None,
    )
    opening_target_positions = tuple(
        (_field(row, "piece_id"), row["after"])
        for row in sorted(steps.values(), key=lambda value: value["after"])
        if row["context"] in target_contexts
        and row["after"] == target_first.get(row["context"])
    )
    opening_targets = tuple(piece_id for piece_id, _after in opening_target_positions)
    opening_marks_present = any(_has_field(row, "opens_buffer") for row in steps.values())
    marked_openings = tuple(
        _field(row, "piece_id") for row in sorted(steps.values(), key=lambda value: value["after"])
        if _field(row, "opens_buffer", False) is True
    )
    if any(
        _has_field(row, "opens_buffer") and type(_field(row, "opens_buffer")) is not bool
        for row in steps.values()
    ):
        raise FormatError("oracle opens_buffer values must be booleans")
    if opening_marks_present and marked_openings != opening_targets:
        raise FormatError("oracle opening steps must match the first observations of fresh contexts")
    opened_positions = tuple(
        (_field(row, "piece_id"), _field(row, "after")) for row in opening_events
    )
    opened_counts = Counter(opened_positions)
    opening_matched_positions = tuple(
        position for position in opening_target_positions if opened_counts[position] > 0
    )
    opening_missing_positions = tuple(
        position for position in opening_target_positions if opened_counts[position] == 0
    )
    seen_opened: Counter[Any] = Counter()
    opening_unexpected_positions = []
    for position in opened_positions:
        if position not in opening_target_positions or seen_opened[position] > 0:
            opening_unexpected_positions.append(position)
        seen_opened[position] += 1
    opening_matched = tuple(piece_id for piece_id, _after in opening_matched_positions)
    opening_missing = tuple(piece_id for piece_id, _after in opening_missing_positions)
    opening_unexpected = tuple(piece_id for piece_id, _after in opening_unexpected_positions)
    step_by_after = {row["after"]: row for row in steps.values()}
    warmup_openings = sum(
        type(_field(event, "after")) is int
        and _field(step_by_after.get(_field(event, "after"), {}), "context") is not None
        and _field(step_by_after.get(_field(event, "after"), {}), "context") not in target_contexts
        for event in opening_events
    )
    per_context_obs: Counter[str] = Counter()
    m_index: dict[str, int] = {}
    for row in sorted(steps.values(), key=lambda value: value["after"]):
        context = row["context"]
        per_context_obs[context] += 1
        if per_context_obs[context] == m:
            m_index[context] = row["after"]

    for event in trace.events:
        trigger = _field(event, "trigger")
        after = _field(event, "after")
        route_id = _field(event, "route_id")
        physical_id = _field(event, "physical_id")
        relation = _field(event, "relation", "same")
        if trigger == "obs" and route_id is None:
            unknown_routes += 1
        aliases = _field(event, "route_aliases", ()) or ()
        if aliases:
            for alias in aliases:
                alias_physical = _field(alias, "physical_id")
                alias_relation = _field(alias, "relation", "same")
                if type(route_id) is str and type(alias_physical) is str:
                    route_events.append({
                        "route_id": route_id,
                        "physical_id": alias_physical,
                        "relation": alias_relation if alias_relation in (
                            "initial", "buffer_to_item", "parent_to_child", "return", "same",
                        ) else "same",
                    })
        elif type(route_id) is str and type(physical_id) is str:
            route_events.append({
                "route_id": route_id, "physical_id": physical_id,
                "relation": relation if relation in ("initial", "buffer_to_item", "parent_to_child", "return", "same") else "same",
            })
        reply_count = _field(event, "reply_count")
        if type(reply_count) is not int:
            reply_count = len(_field(event, "replies", ()) or ())
        if _field(event, "opened_buffer", False):
            opening_replies += reply_count
        else:
            join_replies += reply_count
        writes = _write_rows(event)
        disposition = _field(event, "disposition")
        kept_writes = [
            write for write in writes
            if bool(_field(write, "kept", False))
            and (disposition == "form_commit" or _field(write, "disposition") == "form_commit")
        ]
        if _field(event, "trigger") == "answer" and _field(event, "answer_status") == "late" and kept_writes:
            late_duplicates += len(kept_writes)
        if (
            kind == "ask" and trigger == "answer" and _field(event, "answer_status") == "seed"
            and first_target is not None and type(after) is int and after < first_target
        ):
            early_seed += len(kept_writes)
            early_seed_openings += int(bool(_field(event, "opened_buffer", False)))
        for write in kept_writes:
            sources = tuple(_field(write, "source_root_ids", ()) or ())
            contexts = {context_by_root[root] for root in sources if root in context_by_root}
            if not sources or len(contexts) != 1 or any(root not in context_by_root for root in sources):
                unattributed_commits += 1
            if len(contexts) > 1:
                continue
            if len(contexts) == 1:
                context = next(iter(contexts))
                if trigger == "answer":
                    commit_trigger = "answer"
                    expected = after
                elif trigger == "end_feed":
                    commit_trigger = "end_feed"
                    expected = len(learner)
                elif trigger == "obs" and context in m_index and _field(event, "observed_count", 0) >= m:
                    commit_trigger = "m"
                    expected = m_index[context]
                else:
                    commit_trigger = str(trigger or "unknown")
                    expected = after
                commits[commit_trigger] += 1
                if type(after) is int and type(expected) is int:
                    commit_lags.append((commit_trigger, after - expected))

    isolation_violations = 0
    for event in trace.events:
        for write in _write_rows(event):
            if not bool(_field(write, "kept", False)):
                continue
            if _field(event, "disposition") != "form_commit" and _field(write, "disposition") != "form_commit":
                continue
            sources = tuple(_field(write, "source_root_ids", ()) or ())
            contexts = {context_by_root[root] for root in sources if root in context_by_root}
            if len(contexts) > 1:
                isolation_violations += 1
        if _field(event, "physical_id") is not None or _field(event, "item_id") is not None:
            live_roots = tuple(_field(event, "live_roots", ()) or ())
            live_contexts = {context_by_root[root] for root in live_roots if root in context_by_root}
            if len(live_contexts) > 1:
                isolation_violations += 1

    gold_boundaries = tuple(
        BoundaryEvent(index=row["after"], kind=row["boundary"])
        for row in steps.values() if row.get("boundary") in ("open", "switch", "return")
    )
    predicted_boundaries = []
    previous_route: str | None = None
    first_route = True
    seen_routes: set[str] = set()
    for event in sorted(
        (row for row in trace.events if _field(row, "trigger") == "obs"),
        key=lambda row: _field(row, "after", 0),
    ):
        route_id, index = _field(event, "route_id"), _field(event, "after")
        if route_id is None:
            previous_route = None
            continue
        if type(route_id) is not str or type(index) is not int:
            raise FormatError("formation route trace has invalid route or observation index")
        if first_route:
            predicted_boundaries.append(BoundaryEvent(index=index, kind="open", route_id=route_id))
            first_route = False
        elif previous_route is not None and route_id != previous_route:
            predicted_boundaries.append(BoundaryEvent(
                index=index, kind="return" if route_id in seen_routes else "switch",
                route_id=route_id,
            ))
        previous_route = route_id
        seen_routes.add(route_id)
    boundary_result = match_boundaries(gold_boundaries, predicted_boundaries)
    aliases = route_physical_aliases(route_events)
    return_aliases = sum(event.kind == "return" for event in predicted_boundaries)
    question_outcomes = _script_question_outcomes(oracle, trace)
    scored_questions = tuple(row for row in question_outcomes if row["status"] == "scored")
    return {
        "script_id": script_id, "script": kind, "status": "OK",
        "opening_count": opens, "opening_expected_count": len(fresh),
        "opening_target_piece_ids": opening_targets,
        "opening_target_positions": opening_target_positions,
        "opening_matched_piece_ids": opening_matched,
        "opening_matched_positions": opening_matched_positions,
        "opening_missing_piece_ids": opening_missing,
        "opening_missing_positions": opening_missing_positions,
        "opening_unexpected_piece_ids": opening_unexpected,
        "opening_unexpected_positions": tuple(opening_unexpected_positions),
        "opening_target_count": len(opening_targets),
        "opening_matched_count": len(opening_matched),
        "opening_missing_count": len(opening_missing),
        "opening_unexpected_count": len(opening_unexpected_positions),
        "warmup_opening_count": warmup_openings,
        "opening_reply_count": opening_replies,
        "join_reply_count": join_replies, "root_isolation_violations": isolation_violations,
        "commit_counts_by_trigger": tuple(sorted(commits.items())),
        "commit_lags": tuple(commit_lags), "late_duplicate_commits": late_duplicates,
        "return_route_aliases": return_aliases if kind in ("return", "ask") else 0,
        "route_physical_aliases": tuple(sorted(aliases.items())),
        "boundary_result": boundary_result,
        "question_outcomes": question_outcomes,
        "question_scored_count": len(scored_questions),
        "question_correct_count": sum(row["correct"] is True for row in scored_questions),
        "question_unavailable_count": sum(row["status"] == "unavailable" for row in question_outcomes),
        "question_unmatched_count": sum(
            row["status"] in ("unmatched_oracle", "not_observed") for row in question_outcomes
        ),
        "ask_early_seed_commits": early_seed, "ask_early_seed_openings": early_seed_openings,
        "route_unknown_count": unknown_routes,
        "unattributed_commit_count": unattributed_commits,
        "cutoff_censored_count": (
            max(0, len(learner) - trace.cutoff_w) if trace.cutoff_w is not None else 0
        ),
        "complete": trace.complete,
    }


def _script_windows(
    script_id: str,
    kind: str,
    w: int,
    learner: Sequence[Mapping[str, Any]],
    oracle: Sequence[Mapping[str, Any]],
    trace: ScriptTrace,
) -> tuple[Mapping[str, Any], ...]:
    steps = {row["piece_id"]: row for row in oracle if _field(row, "kind") == "step"}
    piece_context = {piece_id: row["context"] for piece_id, row in steps.items()}
    fresh = tuple(_field(oracle[0], "fresh", ()))
    starts = {
        context: min(row["after"] for row in steps.values() if row["context"] == context)
        for context in fresh if any(row["context"] == context for row in steps.values())
    }
    context_by_root: dict[str, str] = {}
    for event in trace.events:
        if _field(event, "trigger") == "obs":
            root_id = _field(event, "root_id")
            context = piece_context.get(_field(event, "piece_id"))
            if type(root_id) is str and context is not None:
                context_by_root[root_id] = context
    context_by_root.update(_script_answer_context_by_root(oracle, trace.events))

    visible = {
        _field(event, "after") for event in trace.events
        if _field(event, "trigger") == "obs" and type(_field(event, "after")) is int
    }
    total = len(learner)
    result = []
    for context, start in starts.items():
        end = min(total, start + w - 1)
        window = [
            event for event in trace.events
            if type(_field(event, "after")) is int and start <= _field(event, "after") <= end
        ]
        opening_count = sum(
            _field(event, "trigger") == "obs"
            and _field(event, "opened_buffer", False)
            and piece_context.get(_field(event, "piece_id")) == context
            for event in window
        )
        commit_count = 0
        unattributed = 0
        early_seed = 0
        for event in trace.events:
            trigger = _field(event, "trigger")
            after = _field(event, "after")
            in_window = type(after) is int and start <= after <= end
            for write in _write_rows(event):
                is_form_keep = bool(_field(write, "kept", False)) and (
                    _field(event, "disposition") == "form_commit"
                    or _field(write, "disposition") == "form_commit"
                )
                if not is_form_keep:
                    continue
                roots = tuple(_field(write, "source_root_ids", ()) or ())
                contexts = {context_by_root[root] for root in roots if root in context_by_root}
                if not roots or any(root not in context_by_root for root in roots) or len(contexts) != 1:
                    unattributed += int(in_window)
                elif in_window and contexts == {context}:
                    commit_count += 1
                elif (
                    kind == "ask" and trigger == "answer" and _field(event, "answer_status") == "seed"
                    and after < start and contexts == {context}
                ):
                    early_seed += 1
        unknown = sum(
            _field(event, "trigger") == "obs"
            and piece_context.get(_field(event, "piece_id")) == context
            and _field(event, "route_id") is None
            and start <= _field(event, "after", -1) <= end
            for event in window
        )
        expected = w
        observed = sum(start <= index <= end for index in visible)
        censored = max(0, expected - observed)
        if trace.cutoff_w is not None:
            censored = max(censored, max(0, end - max(start - 1, trace.cutoff_w)))
        result.append({
            "script_id": script_id, "script": kind, "w": w, "context": context,
            "start": start, "end": end, "opening_count": opening_count,
            "commit_count": commit_count, "opening_rate": float(bool(opening_count)),
            "commit_rate": float(bool(commit_count)), "early_seed_count": early_seed,
            "route_unknown_count": unknown, "unattributed_commit_count": unattributed,
            "cutoff_censored_count": censored, "complete": trace.complete and censored == 0,
        })
    return tuple(result)


def formation_script_panel(
    scripts: Sequence[Any],
    run_script: Callable[..., ScriptTrace],
    *,
    m_values: Sequence[int] = (2, 3, 4),
    w_values: Sequence[int] = (2, 3, 4),
) -> FormationPanelResult:
    """Replay each materialized script from fresh state and measure m/w slices.

    The callback receives only ordered observation, reply, and Question inputs.
    Baseline and m-sensitivity calls each create a new engine/store state.
    All w windows are projected from the single complete baseline trace.
    """
    if not callable(run_script):
        raise FormatError("formation replay callback must be callable")
    ms, ws = tuple(m_values), tuple(w_values)
    if any(type(value) is not int or value < 1 for value in ms + ws):
        raise FormatError("formation sensitivity values must be positive integers")
    if len(set(ms)) != len(ms) or len(set(ws)) != len(ws):
        raise FormatError("formation sensitivity values must be unique")
    runs, m_rows, w_rows = [], [], []
    for script in scripts:
        script_id, kind, base_m, learner, oracle, _ = _script_parts(script)
        inputs = _public_script_events(script)
        baseline_trace = run_script(inputs, m=base_m, cutoff_w=None)
        runs.append(_script_metric(script_id, kind, base_m, learner, oracle, baseline_trace))
        for value in ms:
            trace = run_script(inputs, m=value, cutoff_w=None)
            metric = _script_metric(script_id, kind, value, learner, oracle, trace)
            m_rows.append({
                "script_id": script_id, "m": value,
                "commit_counts_by_trigger": metric["commit_counts_by_trigger"],
                "opening_count": metric["opening_count"],
                "root_isolation_violations": metric["root_isolation_violations"],
                "late_duplicate_commits": metric["late_duplicate_commits"],
                "route_unknown_count": metric["route_unknown_count"],
                "question_outcomes": metric["question_outcomes"],
            })
        for value in ws:
            w_rows.extend(_script_windows(script_id, kind, value, learner, oracle, baseline_trace))
    return FormationPanelResult(
        runs=tuple(runs), m_sensitivity=tuple(m_rows), w_sensitivity=tuple(w_rows),
    )


def formation_replay(make_engine: Callable[[int], Any]) -> Callable[..., ScriptTrace]:
    """Adapt ordered public script events to fresh, metered engine runs.

    ``make_engine(m)`` must return a new integrated engine for each callback.
    The adapter only calls its public ``feed_piece``, ``ask``, and ``end_feed``
    methods. Evaluator rows, labels, stages, and gold answers never enter here.
    A non-null cutoff is an absolute public-observation count; a truncated run
    stops before the next observation and does not call ``end_feed``.
    """
    if not callable(make_engine):
        raise FormatError("make_engine must be callable")
    import weakref

    from fcl.contracts.adapter import SourcePiece
    from fcl.contracts.canon import root_id

    created_engines: weakref.WeakSet = weakref.WeakSet()

    def run_script(
        events: Sequence[ScriptInputEvent], *, m: int, cutoff_w: int | None,
    ) -> ScriptTrace:
        if type(m) is not int or m < 1:
            raise FormatError("m must be a positive integer")
        if cutoff_w is not None and (type(cutoff_w) is not int or cutoff_w < 0):
            raise FormatError("cutoff_w must be a nonnegative absolute observation count or null")
        if isinstance(events, (str, bytes, bytearray)) or not isinstance(events, Sequence):
            raise FormatError("script events must be a sequence")
        public_events = tuple(events)
        allowed = {"obs", "reply", "question"}
        if any(_field(event, "kind") not in allowed for event in public_events):
            raise FormatError("script input contains an unsupported event kind")
        total_observations = sum(_field(event, "kind") == "obs" for event in public_events)

        engine = make_engine(m)
        if engine is None or engine in created_engines:
            raise FormatError("make_engine must return a fresh engine for each replay")
        try:
            created_engines.add(engine)
        except TypeError as error:
            raise FormatError("formation engines must support weak identity tracking") from error
        if any(not callable(getattr(engine, name, None)) for name in ("feed_piece", "ask", "end_feed")):
            raise FormatError("formation engine must expose feed_piece, ask, and end_feed")

        output: list[Mapping[str, Any]] = []
        observation_index = 0
        question_occurrences: Counter[tuple[int, str]] = Counter()
        buffer_counts: dict[str, int] = {}
        buffer_roots: dict[str, set[str]] = {}
        route_to_buffer: dict[str, str] = {}
        route_to_roots: dict[str, set[str]] = {}
        route_to_physical: dict[str, list[str]] = {}
        seen_routes: set[str] = set()
        previous_route: str | None = None
        answer_occurrences: Counter[int] = Counter()

        def emit_change(
            change: Any, *, trigger: str, after: int, piece_id: str | None,
            source_root: str | None, occurrence: int | None = None,
        ) -> None:
            nonlocal previous_route
            trace = _field(change, "trace")
            if not isinstance(trace, Mapping):
                return
            parts = trace.get("parts", ()) or ()
            if isinstance(parts, (str, bytes, bytearray)) or not isinstance(parts, Sequence):
                raise FormatError("StateChange.trace.parts must be a sequence")
            for part in parts:
                span = _field(part, "call_span")
                root = _field(span, "root_id") or source_root
                part_number = _field(span, "part")
                judge = _field(part, "judge")
                route_id = _field(part, "route_id")
                disposition = _field(part, "disposition")
                buffer_id = _field(judge, "buffer_id")
                if buffer_id is None and type(route_id) is str:
                    buffer_id = route_to_buffer.get(route_id)
                if trigger == "obs" and type(buffer_id) is str:
                    if type(route_id) is str:
                        route_to_buffer[route_id] = buffer_id
                    buffer_counts[buffer_id] = buffer_counts.get(buffer_id, 0) + 1
                    if type(root) is str:
                        buffer_roots.setdefault(buffer_id, set()).add(root)
                elif trigger == "answer" and type(buffer_id) is str and type(root) is str:
                    buffer_roots.setdefault(buffer_id, set()).add(root)
                if type(route_id) is str and type(root) is str:
                    for write in _write_rows(part):
                        if bool(_field(write, "kept", False)):
                            route_to_roots.setdefault(route_id, set()).update(
                                _field(write, "source_root_ids", ()) or ()
                            )

                writes = _write_rows(part)
                selected = None
                if disposition in ("assimilate", "accommodate"):
                    selected, _selected_stage_name = _selected_stage(
                        part, judge, _field(judge, "loaded_item_id"),
                    )
                physical_ids: list[tuple[str, str]] = []

                def add_physical(value: Any, source: str) -> None:
                    if type(value) is str and value and (value, source) not in physical_ids:
                        physical_ids.append((value, source))

                if type(buffer_id) is str:
                    add_physical(buffer_id, "buffer")
                if selected is not None:
                    add_physical(selected, "candidate")
                for write in writes:
                    if bool(_field(write, "kept", False)):
                        item_id = _field(write, "item_id")
                        if type(item_id) is str:
                            add_physical(item_id, "write")
                if not physical_ids and type(route_id) is str:
                    known = route_to_physical.get(route_id, ())
                    if known:
                        add_physical(known[-1], "known")

                aliases = []
                if type(route_id) is str:
                    known = route_to_physical.setdefault(route_id, [])
                    for physical_id, source in physical_ids:
                        if physical_id in known:
                            relation = "return" if route_id in seen_routes and previous_route != route_id else "same"
                        elif not known:
                            relation = "initial"
                        elif source == "write" and disposition == "form_commit" and any(
                            value == buffer_id and origin == "buffer" for value, origin in physical_ids
                        ):
                            relation = "buffer_to_item"
                        elif source == "write" and selected is not None and physical_id != selected:
                            relation = "parent_to_child"
                        elif route_id in seen_routes and previous_route != route_id:
                            relation = "return"
                        else:
                            relation = "same"
                        aliases.append({"physical_id": physical_id, "relation": relation})
                        if physical_id not in known:
                            known.append(physical_id)

                live_roots = set(route_to_roots.get(route_id, ())) if type(route_id) is str else set()
                if type(buffer_id) is str:
                    live_roots.update(buffer_roots.get(buffer_id, ()))
                for write in writes:
                    if bool(_field(write, "kept", False)):
                        live_roots.update(_field(write, "source_root_ids", ()) or ())
                replies = tuple(_field(part, "replies", ()) or ())
                observed_count = buffer_counts.get(buffer_id, 0) if type(buffer_id) is str else 0
                primary = aliases[0] if aliases else None
                output.append({
                    "trigger": trigger,
                    "after": after,
                    "piece_id": piece_id,
                    "part": part_number,
                    "root_id": root,
                    "route_id": route_id,
                    "physical_id": None if primary is None else primary["physical_id"],
                    "relation": "same" if primary is None else primary["relation"],
                    "route_aliases": tuple(aliases),
                    "buffer_id": buffer_id,
                    "disposition": disposition,
                    "opened_buffer": bool(_field(judge, "opened_buffer", False)),
                    "observed_count": observed_count,
                    "answer_status": _field(part, "answer_status"),
                    "occurrence": occurrence,
                    "reply_count": len(replies),
                    "replies": replies,
                    "writes": writes,
                    "live_roots": tuple(sorted(live_roots)),
                })

                if disposition == "form_commit" and type(buffer_id) is str:
                    buffer_counts.pop(buffer_id, None)
                    buffer_roots.pop(buffer_id, None)
                    if type(route_id) is str and route_to_buffer.get(route_id) == buffer_id:
                        route_to_buffer.pop(route_id, None)
                if type(route_id) is str:
                    seen_routes.add(route_id)
                    previous_route = route_id
                elif trigger == "obs":
                    previous_route = None

        truncated = cutoff_w is not None and total_observations > cutoff_w
        for event in public_events:
            kind = _field(event, "kind")
            if cutoff_w == 0 and truncated:
                break
            if kind == "obs":
                if cutoff_w is not None and observation_index >= cutoff_w:
                    break
                piece_id, body = _field(event, "piece_id"), _field(event, "text")
                if type(piece_id) is not str or type(body) is not str:
                    raise FormatError("observation script event needs public piece ID and text")
                observation_index += 1
                piece = SourcePiece(root_id(piece_id, body), "obs", body, piece_id)
                emit_change(
                    engine.feed_piece(piece), trigger="obs", after=observation_index,
                    piece_id=piece_id, source_root=piece.root_id,
                )
            elif kind == "reply":
                body = _field(event, "text")
                if type(body) is not str:
                    raise FormatError("reply script event needs public text")
                answer_occurrences[observation_index] += 1
                piece = SourcePiece(root_id(None, body), "user-answer", body)
                emit_change(
                    engine.feed_piece(piece), trigger="answer", after=observation_index,
                    piece_id=None, source_root=piece.root_id,
                    occurrence=answer_occurrences[observation_index],
                )
            else:
                question = _field(event, "question")
                question_id = _field(question, "item_id")
                if type(question_id) is not str or not question_id:
                    raise FormatError("question script event needs a trusted public Question ID")
                answer = engine.ask(question)
                occurrence_key = (observation_index, question_id)
                question_occurrences[occurrence_key] += 1
                output.append({
                    "trigger": "question",
                    "after": observation_index,
                    "question_id": question_id,
                    "occurrence": question_occurrences[occurrence_key],
                    "answer_line": _field(answer, "answer_line"),
                    "response_kind": _field(answer, "response_kind"),
                })

        if not truncated:
            emit_change(
                engine.end_feed(), trigger="end_feed", after=observation_index,
                piece_id=None, source_root=None,
            )
        return ScriptTrace(
            events=tuple(output), complete=not truncated,
            cutoff_w=cutoff_w if truncated else None,
        )

    return run_script

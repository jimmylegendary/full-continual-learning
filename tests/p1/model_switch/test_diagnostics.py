"""CPU-backed signal exports and evaluator-side diagnostic contracts."""

from __future__ import annotations

import json
import math
from dataclasses import replace

import pytest
import torch

from fcl.contracts.adapter import LowRankDelta, SourcePiece
from fcl.contracts.canon import hash_obj, root_id, sha256_hex
from fcl.contracts.errors import FormatError
from fcl.contracts.files import Question
from fcl.model.contracts.judging import ContextCase, ContextLabel, Judged
from fcl.model.fast.branch import BranchSpec, down_projections, init_branch
from fcl.model.store import SchemaItem, SchemaItemMeta, SchemaLineage, SchemaStats, SchemaStore, StorePolicy
from fcl.model.switch import diagnostics
from fcl.model.switch.decision import SwitchBundle, SwitchConfig, SwitchEngine as DecisionEngine
from fcl.model.switch.diagnostics import (
    BoundaryEvent,
    CalibrationArtifact,
    CalibrationWorld,
    CuePair,
    LearnerObservation,
    LiveItemProvenance,
    NeighbourSearch,
    RankedNeighbourCandidate,
    QuestionAnswerOutcome,
    ScriptInputEvent,
    ScriptTrace,
    SignalRow,
    ThresholdTuple,
    aggregate_auc,
    calibrate_dev_a,
    calibrate_dev_a_from_rows,
    calibrate_dev_a_worlds,
    calibrate_question_dev_a,
    context_labels_from_records,
    cue_hard_pairs,
    cue_hard_panel,
    derive_route_boundaries,
    evaluate_dev_b,
    formation_replay,
    formation_script_panel,
    match_boundaries,
    neighbour_panel,
    project_observations,
    question_pair_panel,
    question_pair_questions,
    render_signal_exports,
    route_physical_aliases,
    signal_auc,
)
from fcl.model.switch.lexroute import (
    LexicalSwitchEngine,
    WordListSnapshot,
    rank_lexical_candidates,
)
from fcl.model.switch.question import SwitchConfig as QuestionSwitchConfig, SwitchEngine as QuestionSwitchEngine
from fcl.model.switch.signals import (
    extract_baseline_signals,
    split_piece_parts,
    verify_store_binding,
)


def _obs(piece_id: str, ordinal: int, text: str | None = None) -> LearnerObservation:
    body = text or f"Observation {piece_id} records a small event."
    return LearnerObservation(
        piece_id=piece_id,
        root_id=sha256_hex(piece_id.encode("utf-8")),
        part=1,
        text=body,
        ordinal=ordinal,
    )


def _label(piece_id: str, context: str, case: str) -> ContextLabel:
    return ContextLabel(piece_id, context, ContextCase(case))


def _trace(case: str, *, fit: float | None = None, gain: float | None = None,
           surprise: float | None = None) -> dict:
    """Build a minimal synthetic trace fixture without measured row identities."""
    return {
        "fixture_kind": "minimal",
        "case": case,
        "fit": fit,
        "gain": gain,
        "surprise": surprise,
    }


def _signal_row(
    *,
    signal: str,
    case: str,
    value: float | None,
    piece_id: str,
    status: str = "OK",
    reason: str | None = None,
    world_hash: str = "world-a",
    variant_hash: str = "variant-a",
    tier: str = "base",
    part: int = 1,
    ordinal: int = 1,
) -> SignalRow:
    return SignalRow(
        run_id="run-a",
        split="dev-A",
        world_hash=world_hash,
        variant_hash=variant_hash,
        rendering="obs",
        tier=tier,
        m=3,
        stratum="remaining",
        panel="main",
        signal=signal,
        piece_id=piece_id,
        part=part,
        value=value,
        status=status,
        reason=reason,
        case=case,
        ordinal=ordinal,
    )


def _independent_losses(logits: torch.Tensor, token_ids: tuple[int, ...]) -> torch.Tensor:
    target = torch.tensor(token_ids[1:], dtype=torch.long)
    log_prob = logits[0, :-1].float().log_softmax(dim=-1)
    return -log_prob.gather(1, target[:, None])[:, 0].detach().cpu()


def _model_logits(runtime, token_ids: tuple[int, ...]) -> torch.Tensor:
    with runtime.backend.autograd("train") as model, torch.no_grad():
        input_ids = torch.tensor([token_ids], dtype=torch.long)
        return model(input_ids=input_ids, use_cache=False).logits.detach().cpu().clone()


def test_context_label_projection_keeps_new_context_as_form():
    records = (
        {
            "piece_id": "piece-one",
            "rendering": "obs",
            "context": "context-one",
            "context_case": "form",
            "schema": "shared-schema",
            "schema_case": "form",
        },
        {
            "piece_id": "piece-two",
            "rendering": "obs",
            "context": "context-two",
            "context_case": "form",
            "schema": "shared-schema",
            "schema_case": "accommodate",
        },
    )
    labels = context_labels_from_records(records)

    # The second observation reuses a schema while opening a distinct context.
    assert labels[1].case.case == "form"

    projected = project_observations(
        "world-a",
        "variant-a",
        (_obs("piece-one", 1), _obs("piece-two", 2)),
        records,
        {"piece-one": _trace("form"), "piece-two": _trace("form")},
        m=3,
    )
    assert projected.evidence[1].label.case.case == "form"
    assert projected.evidence[0].label.context != projected.evidence[1].label.context


def _runtime_projection_fixture(runtime, signature):
    from tests.p1.model_switch.test_cpu_smoke import _config, _engine, _feed

    engine = _engine(
        runtime,
        _config(signature, tau_f=0.95, tau_z=100.0, tau_g=-1.0, delta=10.0, m=3),
    )
    pieces = tuple(
        SourcePiece(root_id(piece_id, text), "obs", text, piece_id)
        for piece_id, text in (
            ("trace-one", "Mina saw a folded note by the gate."),
            ("trace-two", "Ivo carried a small box to the pier."),
        )
    )
    traces = tuple(_feed(engine, runtime, piece).trace for piece in pieces)
    observations = tuple(
        LearnerObservation(
            piece_id=piece.piece_id,
            root_id=piece.root_id,
            part=1,
            text=piece.text,
            ordinal=index,
        )
        for index, piece in enumerate(pieces, 1)
    )
    labels = (
        _label("trace-one", "trace-context", "form"),
        _label("trace-two", "trace-context", "assimilate"),
    )
    return observations, labels, traces


def _project_runtime_fixture(observations, labels, traces):
    return project_observations(
        "world-trace", "variant-trace", observations, labels, traces, m=3,
    )


def test_projection_joins_actual_trace_ids_and_reports_explicit_missing_rows(
    switch_runtime, switch_signature,
):
    observations, labels, traces = _runtime_projection_fixture(switch_runtime, switch_signature)
    complete = _project_runtime_fixture(observations, labels, traces)

    assert complete.trace_join_status == "OK"
    assert complete.missing_trace_piece_ids == ()
    assert tuple(row.trace["piece_id"] for row in complete.evidence) == ("trace-one", "trace-two")
    assert tuple(row.trace["root_id"] for row in complete.evidence) == tuple(
        row.root_id for row in observations
    )

    partial = _project_runtime_fixture(observations, labels, (traces[0], None))
    missing_rows = tuple(row for row in partial.signal_rows if row.piece_id == "trace-two")

    assert (partial.trace_join_status, partial.missing_trace_piece_ids,
            partial.label_join_status, partial.score) == ("PARTIAL", ("trace-two",), "NOT RUN", None)
    assert len(missing_rows) == 3
    assert all((row.value, row.status, row.reason) == (None, "MISSING", "missing_trace")
               for row in missing_rows)


def test_projection_marks_identity_free_trace_data_as_minimal_fixture():
    observations = (_obs("minimal-one", 1), _obs("minimal-two", 2))
    labels = (
        _label("minimal-one", "minimal-context", "form"),
        _label("minimal-two", "minimal-context", "assimilate"),
    )
    traces = {
        "minimal-one": _trace("form", fit=0.9),
        "minimal-two": _trace("assimilate", fit=0.8, gain=0.3, surprise=2.0),
    }
    projected = project_observations(
        "world-minimal", "variant-minimal", observations, labels, traces, m=3,
    )

    assert projected.trace_join_status == "MINIMAL"
    assert projected.missing_trace_piece_ids == ()
    assert projected.label_join_status == "OK"


def test_projection_rejects_partially_identified_minimal_fixture():
    observations = (_obs("partial-one", 1), _obs("partial-two", 2))
    labels = (
        _label("partial-one", "partial-context", "form"),
        _label("partial-two", "partial-context", "assimilate"),
    )
    traces = {
        "partial-one": {**_trace("form", fit=0.9), "piece_id": "partial-one"},
        "partial-two": _trace("assimilate", fit=0.8, gain=0.3, surprise=2.0),
    }

    with pytest.raises(FormatError):
        project_observations(
            "world-partial", "variant-partial", observations, labels, traces, m=3,
        )


@pytest.mark.parametrize(
    "mutation",
    ("reverse", "mapping-key", "root", "extra", "duplicate", "nested-span", "nested-judge"),
)
def test_projection_rejects_trace_identity_mismatches_and_bad_row_sets(
    switch_runtime, switch_signature, mutation,
):
    observations, labels, traces = _runtime_projection_fixture(switch_runtime, switch_signature)
    related = ()
    if mutation == "reverse":
        invalid = tuple(reversed(traces))
    elif mutation == "mapping-key":
        invalid = {"trace-one": traces[1], "trace-two": traces[0]}
    elif mutation == "root":
        invalid = ({**traces[0], "root_id": sha256_hex(b"different-root")}, traces[1])
    elif mutation == "extra":
        invalid = traces + (traces[0],)
    elif mutation == "duplicate":
        invalid = (traces[0], traces[0])
    elif mutation == "nested-span":
        trace = traces[0]
        part = trace["parts"][0]
        bad_span = replace(part.call_span, root_id=sha256_hex(b"different-span-root"))
        bad_part = replace(part, call_span=bad_span)
        invalid = ({**trace, "parts": (bad_part,)}, traces[1])
        extra_span = replace(part.call_span, part=2)
        extra_judge = None if part.judge is None else replace(part.judge, part=2)
        extra_part = replace(part, call_span=extra_span, judge=extra_judge)
        related = (
            ({**trace, "part": 2}, traces[1]),
            ({**trace, "parts": (part, extra_part)}, traces[1]),
        )
    else:
        trace = traces[0]
        part = trace["parts"][0]
        assert part.judge is not None
        bad_judge = replace(part.judge, piece_id="other-piece", root_id=sha256_hex(b"different-judge-root"))
        bad_part = replace(part, judge=bad_judge)
        invalid = ({**trace, "parts": (bad_part,)}, traces[1])

    for row_set in (invalid, *related):
        with pytest.raises(FormatError):
            _project_runtime_fixture(observations, labels, row_set)


def test_projection_rejects_truncated_trace_sequences():
    observations = (_obs("short-one", 1), _obs("short-two", 2))
    labels = (
        _label("short-one", "short-context", "form"),
        _label("short-two", "short-context", "assimilate"),
    )
    with pytest.raises(FormatError):
        project_observations(
            "world-short", "variant-short", observations, labels,
            (_trace("form", fit=0.9),), m=3,
        )


def test_projection_checks_identity_on_unscored_document_trace(switch_runtime, switch_signature):
    from tests.p1.model_switch.test_cpu_smoke import _config, _engine, _feed

    engine = _engine(
        switch_runtime,
        _config(switch_signature, tau_f=0.95, tau_z=100.0, tau_g=-1.0, delta=10.0, m=3),
    )
    observation_piece = SourcePiece(
        root_id("visible-piece", "Mina left a small folded note."),
        "obs", "Mina left a small folded note.", "visible-piece",
    )
    document_text = "Mina found the note.\n\nIvo placed it by the lamp."
    document_piece = SourcePiece(
        root_id("document-piece", document_text), "doc", document_text, "document-piece",
    )
    observation_trace = _feed(engine, switch_runtime, observation_piece).trace
    document_trace = _feed(engine, switch_runtime, document_piece).trace
    observations = (
        LearnerObservation(
            piece_id="visible-piece", root_id=observation_piece.root_id, part=1,
            text=observation_piece.text, rendering="obs", ordinal=1,
        ),
        LearnerObservation(
            piece_id="document-piece", root_id=document_piece.root_id, part=1,
            text=document_piece.text, rendering="doc",
        ),
    )
    valid = project_observations(
        "world-document", "variant-document", observations,
        (_label("visible-piece", "document-context", "form"),),
        (observation_trace, document_trace), m=3,
    )
    bad_document = {**document_trace, "root_id": sha256_hex(b"different-document-root")}

    assert valid.trace_join_status == "OK" and len(valid.doc_traces) == 1
    with pytest.raises(FormatError):
        project_observations(
            "world-document", "variant-document", observations,
            (_label("visible-piece", "document-context", "form"),),
            (observation_trace, bad_document), m=3,
        )
    assert len(document_trace["parts"]) == 2
    second_part = document_trace["parts"][1]
    bad_second_span = replace(second_part.call_span, root_id=sha256_hex(b"different-later-root"))
    bad_second_part = replace(second_part, call_span=bad_second_span)
    bad_later_part = {**document_trace, "parts": (document_trace["parts"][0], bad_second_part)}
    with pytest.raises(FormatError):
        project_observations(
            "world-document", "variant-document", observations,
            (_label("visible-piece", "document-context", "form"),),
            (observation_trace, bad_later_part), m=3,
        )


def test_full_stream_ordinal_excludes_neutral_and_second_through_m():
    observations = tuple(_obs(f"piece-{index}", index) for index in range(1, 8))
    labels = (
        _label("piece-1", "context-a", "form"),
        _label("piece-2", "context-b", "form"),
        _label("piece-3", "context-a", "accommodate"),
        _label("piece-4", "context-b", "none"),
        _label("piece-5", "context-a", "assimilate"),
        _label("piece-6", "context-a", "none"),
        _label("piece-7", "context-a", "accommodate"),
    )
    trace_values = (
        ("form", 0.1, 0.1, 0.1),
        ("form", 0.2, 0.2, 0.2),
        ("accommodate", 0.91, 1001.0, 3001.0),
        ("form", 0.95, 7001.0, 9001.0),
        ("assimilate", 0.93, 2003.0, 4003.0),
        ("form", 0.96, 8001.0, 9002.0),
        ("accommodate", 0.3, 0.3, 0.3),
    )
    traces = {
        label.piece_id: _trace(case, fit=fit, gain=gain, surprise=surprise)
        for label, (case, fit, gain, surprise) in zip(labels, trace_values, strict=True)
    }

    projected = project_observations(
        "world-a", "variant-a", observations, labels, traces, m=3, split="dev-A",
    )

    assert (projected.after_form_piece_ids, projected.neutral_piece_ids,
            tuple(row.piece_id for row in projected.signal_rows
                  if row.signal == "f" and row.panel == "main")) == (
                ("piece-3", "piece-5"), ("piece-4", "piece-6"), ("piece-1", "piece-2", "piece-7"),
            )

    prediction_by_piece = {
        "piece-1": "form",
        "piece-2": "form",
        "piece-3": "accommodate",
        "piece-4": "form",
        "piece-5": "assimilate",
        "piece-6": "form",
        "piece-7": "accommodate",
    }

    def replay_factory(_thresholds):
        return lambda learner_rows: tuple(
            Judged(row.piece_id, prediction_by_piece[row.piece_id]) for row in learner_rows
        )

    calibrated = calibrate_dev_a_from_rows(
        observations, labels, projected.signal_rows, replay_factory, m=3,
    )
    grids = (
        {row.thresholds.tau_f for row in calibrated.candidates},
        {row.thresholds.tau_g for row in calibrated.candidates},
        {row.thresholds.tau_z for row in calibrated.candidates},
    )

    assert grids == ({0.1, 0.2, 0.3}, {0.1, 0.2, 0.3}, {0.1, 0.2, 0.3})


def test_auc_ties_score_half_and_empty_classes_are_not_run():
    low = signal_auc(
        (_signal_row(signal="f", case="assimilate", value=0.8, piece_id="p+"),
         _signal_row(signal="f", case="form", value=0.2, piece_id="p-")),
        "f",
    )
    tied = signal_auc(
        (_signal_row(signal="f", case="accommodate", value=0.4, piece_id="t+"),
         _signal_row(signal="f", case="form", value=0.4, piece_id="t-")),
        "f",
    )
    reversed_order = signal_auc(
        (_signal_row(signal="f", case="assimilate", value=0.2, piece_id="r+"),
         _signal_row(signal="f", case="form", value=0.8, piece_id="r-")),
        "f",
    )
    empty_class = signal_auc(
        (_signal_row(signal="f", case="assimilate", value=0.2, piece_id="only-positive"),),
        "f",
    )

    assert (low.auc, tied.auc, reversed_order.auc) == (1.0, 0.5, 0.0)
    assert (empty_class.auc, empty_class.status, empty_class.n_positive, empty_class.n_negative) == (
        None, "NOT RUN", 1, 0,
    )


def test_auc_aggregate_deduplicates_cumulative_tier_prefix():
    rows = (
        _signal_row(signal="f", case="assimilate", value=0.9, piece_id="prefix-positive",
                    tier="1", ordinal=1),
        _signal_row(signal="f", case="form", value=0.1, piece_id="prefix-negative",
                    tier="1", ordinal=2),
        _signal_row(signal="f", case="assimilate", value=0.9, piece_id="prefix-positive",
                    tier="2", ordinal=1),
        _signal_row(signal="f", case="form", value=0.1, piece_id="prefix-negative",
                    tier="2", ordinal=2),
        _signal_row(signal="f", case="accommodate", value=0.8, piece_id="new-positive",
                    tier="2", ordinal=3),
    )

    aggregate = aggregate_auc(rows, tiers=("1", "2"))
    (world_auc,) = aggregate.per_world

    assert (len(aggregate.deduplicated_rows), world_auc.n_positive, world_auc.n_negative,
            world_auc.wins, world_auc.auc, aggregate.eligible_world_count) == (3, 2, 1, 2, 1.0, 1)


def test_neighbour_panel_keeps_context_pair_identity_in_all_three_auc_columns():
    observations = tuple(
        _obs(f"pair-piece-{index}", index, f"Test {context} observation {index}.")
        for index, context in enumerate("ABCAB", 1)
    )
    labels = tuple(
        _label(row.piece_id, context, "form" if index < 3 else "assimilate")
        for index, (row, context) in enumerate(zip(observations, "ABCAB", strict=True), 1)
    )
    evidence = tuple(
        diagnostics.ObsEvidence(
            world_hash="world-pair", variant_hash="variant-pair",
            observation=row, label=label, trace=None,
        )
        for row, label in zip(observations, labels, strict=True)
    )
    pair_rows = tuple(
        {
            "kind": "structure-shared-cell",
            "contexts": ("A", context),
            "later_first_piece": observations[index - 1].piece_id,
            "table_at": "initial",
        }
        for index, context in ((2, "B"), (3, "C"))
    )

    def run_search(observation: LearnerObservation) -> NeighbourSearch:
        live_items = tuple(
            LiveItemProvenance(
                item_id=context,
                created_step=index,
                source_root_ids=(observations[index - 1].root_id,),
                root_commit_steps=((observations[index - 1].root_id, index),),
                last_used_step=index,
            )
            for index, context in enumerate("ABC", 1)
            if index < observation.ordinal
        )
        candidates = tuple(
            RankedNeighbourCandidate(
                rank=rank,
                item_id=item.item_id,
                committed_step=item.created_step,
                live_roots=item.source_root_ids,
                root_commit_steps=item.root_commit_steps,
                fit=1.0 - 0.2 * rank,
                gain=float(rank),
                surprise=float(rank),
                stage="late",
            )
            for rank, item in enumerate(live_items, 1)
        )
        return NeighbourSearch(
            world_hash="world-pair", variant_hash="variant-pair",
            piece_id=observation.piece_id, step=observation.ordinal,
            live_items=live_items, candidates=candidates,
        )

    panel = neighbour_panel(pair_rows, evidence, observations, run_search)
    pooled = {row.signal: row for kind, row in panel.aucs if kind == "pooled"}
    positive_rows = tuple(
        row for row in panel.signal_rows
        if row.signal == "f" and row.case == "accommodate"
    )

    assert {
        signal: (row.n_positive, row.n_negative, row.wins, row.ties, row.losses, row.status)
        for signal, row in pooled.items()
    } == {
        "f": (3, 3, 5, 3, 1, "OK"),
        "G": (3, 3, 1, 3, 5, "OK"),
        "z": (3, 3, 5, 3, 1, "OK"),
    }
    assert {signal: row.auc for signal, row in pooled.items()} == {
        "f": pytest.approx(13 / 18),
        "G": pytest.approx(5 / 18),
        "z": pytest.approx(13 / 18),
    }
    assert {row.signal: row.pairs for row in panel.paired} == {
        "f": 3, "G": 3, "z": 3,
    }
    assert len({(row.piece_id, row.context_pair) for row in positive_rows}) == 3


def test_neighbour_panel_preserves_signal_and_pair_kind_for_empty_auc_groups():
    observations = tuple(
        _obs(f"empty-piece-{index}", index, f"Test {context} observation {index}.")
        for index, context in enumerate("ABC", 1)
    )
    labels = tuple(
        _label(row.piece_id, context, "form" if index < 3 else "assimilate")
        for index, (row, context) in enumerate(zip(observations, "ABC", strict=True), 1)
    )
    evidence = tuple(
        diagnostics.ObsEvidence(
            world_hash="world-empty", variant_hash="variant-empty",
            observation=row, label=label, trace=None,
        )
        for row, label in zip(observations, labels, strict=True)
    )
    pair_rows = tuple(
        {
            "kind": "structure-shared-cell",
            "contexts": ("A", context),
            "later_first_piece": observations[index - 1].piece_id,
            "table_at": "initial",
        }
        for index, context in ((2, "B"), (3, "C"))
    )

    def run_search(observation: LearnerObservation) -> NeighbourSearch:
        live_items = tuple(
            LiveItemProvenance(
                item_id=context,
                created_step=index,
                source_root_ids=(observations[index - 1].root_id,),
                root_commit_steps=((observations[index - 1].root_id, index),),
                last_used_step=index,
            )
            for index, context in enumerate("ABC", 1)
            if index < observation.ordinal
        )
        candidates = tuple(
            RankedNeighbourCandidate(
                rank=rank,
                item_id=item.item_id,
                committed_step=item.created_step,
                live_roots=item.source_root_ids,
                root_commit_steps=item.root_commit_steps,
                fit=1.0 - 0.2 * rank,
                gain=float(rank),
                surprise=float(rank),
                stage="late",
            )
            for rank, item in enumerate(live_items, 1)
        )
        return NeighbourSearch(
            world_hash="world-empty", variant_hash="variant-empty",
            piece_id=observation.piece_id, step=observation.ordinal,
            live_items=live_items, candidates=candidates,
        )

    panel = neighbour_panel(pair_rows, evidence, observations, run_search)

    per_kind = tuple((kind, row) for kind, row in panel.aucs if kind != "pooled")
    pooled = tuple(row for kind, row in panel.aucs if kind == "pooled")
    assert tuple((kind, row.signal, row.stratum, row.status, row.reason)
                 for kind, row in per_kind) == tuple(
                     ("structure-shared-cell", signal, "structure-shared-cell",
                      "NOT RUN", "no eligible pair samples")
                     for signal in ("f", "G", "z")
                 )
    assert tuple((row.signal, row.stratum, row.status, row.reason) for row in pooled) == tuple(
        (signal, "pooled", "NOT RUN", "no eligible pair samples") for signal in ("f", "G", "z")
    )


def test_signal_null_zero_and_nonfinite_are_distinct():
    rows = (
        _signal_row(signal="G", case="accommodate", value=0.0, piece_id="zero-positive"),
        _signal_row(signal="G", case="accommodate", value=None, piece_id="missing-positive",
                    status="MISSING", reason="not measured"),
        _signal_row(signal="G", case="form", value=0.0, piece_id="zero-negative"),
    )
    result = signal_auc(rows, "G")
    rejected = []
    for signal, value in (("G", math.nan), ("z", math.inf), ("f", 1.01)):
        try:
            _signal_row(signal=signal, case="form", value=value, piece_id=f"invalid-{len(rejected)}")
        except FormatError:
            rejected.append(True)
        else:
            rejected.append(False)

    assert (result.finite_positive, result.missing_positive, result.ties, result.auc) == (1, 1, 1, 0.5)
    assert rejected == [True, True, True]


@pytest.mark.parametrize("field,value", (
    ("run_id", "run-b"),
    ("split", "dev-B"),
    ("rendering", "doc"),
    ("tier", "2"),
    ("m", 4),
))
def test_signal_auc_rejects_rows_from_another_metric_group(field, value):
    first = _signal_row(signal="G", case="assimilate", value=0.0, piece_id="group-a")

    with pytest.raises(FormatError):
        second = replace(first, piece_id="group-b", **{field: value})
        signal_auc((first, second), "G")


def test_signal_auc_rejects_unrecognized_context_case():
    first = _signal_row(signal="G", case="assimilate", value=0.0, piece_id="case-a")

    with pytest.raises(FormatError):
        second = replace(first, piece_id="case-b", case="wrong")
        signal_auc((first, second), "G")


def test_question_calibration_rejects_f_q_scores_outside_cosine_range():
    for value in (-99.0, -1.000001, 1.000001, 99.0):
        with pytest.raises(FormatError):
            calibrate_question_dev_a((value, 0.5), (False, True))
    endpoints = calibrate_question_dev_a((-1.0, 1.0), (False, True))
    assert endpoints.tau_f_q == 1.0


@pytest.mark.parametrize("scope", ("single", "worlds"))
def test_raw_f_calibration_rejects_out_of_range_values_before_replay(scope):
    observations = tuple(_obs(f"raw-f-{index}", index) for index in range(1, 4))
    labels = tuple(
        _label(row.piece_id, "raw-f-context", case)
        for row, case in zip(observations, ("form", "accommodate", "assimilate"), strict=True)
    )
    world = CalibrationWorld(
        world_hash="raw-f-world", observations=observations, labels=labels,
    )
    factory_calls = []
    cases = {label.piece_id: label.case.case for label in labels}

    def replay_factory(*args):
        factory_calls.append(args)
        return lambda rows: tuple(Judged(row.piece_id, cases[row.piece_id]) for row in rows)

    def calibrate(signal_values):
        if scope == "worlds":
            return calibrate_dev_a_worlds((world,), signal_values, replay_factory, m=1)
        return calibrate_dev_a(observations, labels, signal_values, replay_factory, m=1)

    for bad_f in (-99.0, 99.0, -1.000001, 1.000001, math.nan, math.inf, -math.inf, True):
        invalid = {"f": (bad_f,), "G": (0.1,), "z": (0.2,)}
        factory_calls.clear()
        with pytest.raises(FormatError):
            calibrate(invalid)
        assert factory_calls == [], "invalid raw f is rejected before any replay factory call"

    for endpoint in (-1.0, 1.0):
        boundary = {"f": (endpoint,), "G": (0.1,), "z": (0.2,)}
        factory_calls.clear()
        artifact = calibrate(boundary)
        assert artifact.selected is not None, "cosine endpoints remain eligible for calibration"
        assert artifact.selected.tau_f == endpoint, "the selected threshold preserves the endpoint"
        assert factory_calls, "valid boundary values reach replay"


def test_question_calibration_rejects_overlapping_answer_classes():
    common = ((0.1, 0.8), (False, True))
    def replay(_tau_f_q, _tau_a):
        return (
            QuestionAnswerOutcome(
                answerable=True, unknown=True, answered_correct=True,
                held=False, hold_appropriate=True,
            ),
        )

    with pytest.raises(FormatError):
        calibrate_question_dev_a(
            *common, answer_confidence_values=(0.2,), answer_replay=replay,
        )
    with pytest.raises(FormatError):
        calibrate_question_dev_a(
            *common,
            answer_confidences=(0.2,),
            answerable=(True,),
            answer_correct=(True,),
            unknown=(True,),
            hold_appropriate=(True,),
        )
    with pytest.raises(FormatError):
        calibrate_question_dev_a(
            (None,), (False,),
            answer_confidences=(0.2,), answerable=(True,), answer_correct=(True,),
            unknown=(True,), hold_appropriate=(True,),
        )


def test_cue_pairing_uses_base_piece_identity_and_neighbour_t1_provenance():
    cue_base = (_obs("cue-prefix", 1, "Mina saw a folded note."),
                _obs("cue-piece", 2, "Mina mentioned nacre by the gate."))
    cue_variant = (
        cue_base[0],
        replace(
            _obs("cue-piece", 2, "Mina mentioned a sound by the gate."),
            root_id=sha256_hex(b"cue-variant-root"),
        ),
    )
    base_evidence = (
        diagnostics.ObsEvidence(
            world_hash="world-base", variant_hash="source-v1", observation=cue_base[0],
            label=_label("cue-prefix", "cue-context", "form"), trace=None,
        ),
        diagnostics.ObsEvidence(
            world_hash="world-base", variant_hash="source-v1", observation=cue_base[1],
            label=_label("cue-piece", "cue-context", "none"), trace=None, boundary="none",
        ),
    )
    cue_evidence = (
        diagnostics.ObsEvidence(
            world_hash="world-derived", variant_hash="cue-v1", observation=cue_variant[0],
            label=_label("cue-prefix", "cue-context", "form"), trace=None,
        ),
        diagnostics.ObsEvidence(
            world_hash="world-derived", variant_hash="cue-v1", observation=cue_variant[1],
            label=_label("cue-piece", "cue-context", "none"), trace=None, boundary="none",
        ),
    )
    try:
        cue_pairs = cue_hard_pairs(
            base_evidence,
            cue_evidence,
            ("cue-piece",),
            base_world_hash="world-base",
            base_variant_hash="source-v1",
            cue_world_hash="world-derived",
            cue_variant_hash="cue-v1",
            cue_base_world_hash="world-base",
        )
    except FormatError:
        cue_pairs = ()

    assert len(cue_pairs) == 1 and cue_pairs[0].root_alias_equal is False

    causal_inputs = []
    equal_prefix_inputs = []

    def replay_causal(public_rows: tuple[LearnerObservation, ...]):
        causal_inputs.append(tuple(row.piece_id for row in public_rows))
        assert all(not hasattr(row, "label") and not hasattr(row, "context") for row in public_rows)
        return {row.piece_id: row.text for row in public_rows}

    def replay_equal_prefix(prefix: tuple[LearnerObservation, ...], current: LearnerObservation):
        equal_prefix_inputs.append((tuple(row.piece_id for row in prefix), current.piece_id))
        assert all(not hasattr(row, "label") and not hasattr(row, "context") for row in prefix)
        return tuple(row.text for row in prefix), current.text

    cue_panel = cue_hard_panel(cue_pairs, cue_base, cue_variant, replay_causal, replay_equal_prefix)
    cue_comparison = cue_panel.comparisons[0]

    neighbour_rows = (
        _obs("neighbour-a-first", 1, "Mina saw a folded note."),
        _obs("neighbour-b-first", 2, "Ivo carried a small box."),
        _obs("neighbour-b-later", 3, "Ivo placed the box by the gate."),
    )
    root_a, root_b = neighbour_rows[0].root_id, neighbour_rows[1].root_id
    assert root_a is not None and root_b is not None
    evidence = tuple(
        diagnostics.ObsEvidence(
            world_hash="world-neighbour",
            variant_hash="variant-v1",
            observation=row,
            label=_label(
                row.piece_id,
                "context-a" if row.piece_id == "neighbour-a-first" else "context-b",
                "form" if row.ordinal in (1, 2) else "accommodate",
            ),
            trace=None,
        )
        for row in neighbour_rows
    )
    item_a = LiveItemProvenance(
        item_id="item-a",
        created_step=1,
        source_root_ids=(root_a,),
        root_commit_steps=((root_a, 1),),
        last_used_step=1,
    )
    item_b = LiveItemProvenance(
        item_id="item-b",
        created_step=2,
        source_root_ids=(root_b,),
        root_commit_steps=((root_b, 2),),
        last_used_step=2,
    )
    candidate_a = RankedNeighbourCandidate(
        rank=1,
        item_id="item-a",
        committed_step=1,
        live_roots=(root_a,),
        root_commit_steps=((root_a, 1),),
        fit=0.4,
        gain=-0.1,
        surprise=1.2,
        stage="late",
        last_used_step=1,
    )
    candidate_b = RankedNeighbourCandidate(
        rank=1,
        item_id="item-b",
        committed_step=2,
        live_roots=(root_b,),
        root_commit_steps=((root_b, 2),),
        fit=0.8,
        gain=0.2,
        surprise=0.5,
        stage="early",
        last_used_step=2,
    )
    searches_by_piece = {
        "neighbour-a-first": NeighbourSearch(
            world_hash="world-neighbour", variant_hash="variant-v1", piece_id="neighbour-a-first",
            step=1, live_items=(), candidates=(),
        ),
        "neighbour-b-first": NeighbourSearch(
            world_hash="world-neighbour", variant_hash="variant-v1", piece_id="neighbour-b-first",
            step=2, live_items=(item_a,), candidates=(candidate_a,),
        ),
        "neighbour-b-later": NeighbourSearch(
            world_hash="world-neighbour", variant_hash="variant-v1", piece_id="neighbour-b-later",
            step=3, live_items=(item_a, item_b), candidates=(candidate_b, replace(candidate_a, rank=2)),
        ),
    }
    search_inputs = []

    def run_search(public_row: LearnerObservation) -> NeighbourSearch:
        search_inputs.append(public_row.piece_id)
        assert not hasattr(public_row, "label") and not hasattr(public_row, "context")
        return searches_by_piece[public_row.piece_id]

    neighbour_result = neighbour_panel(
        ({
            "kind": "structure-shared-cell",
            "contexts": ("context-a", "context-b"),
            "table_at": "initial",
            "later_first_piece": "neighbour-b-first",
            "world_hash": "world-neighbour",
            "variant_hash": "variant-v1",
        },),
        evidence,
        neighbour_rows,
        run_search,
    )
    last_search = neighbour_result.searches[-1]
    paired = tuple((row.signal, row.pairs, row.wins) for row in neighbour_result.paired)

    assert cue_comparison.causal_base != cue_comparison.causal_variant
    assert cue_comparison.equal_prefix_base != cue_comparison.equal_prefix_variant
    assert (cue_panel.by_boundary, equal_prefix_inputs, causal_inputs) == (
        (("none", 1), ("return", 0)),
        [(("cue-prefix",), "cue-piece"), (("cue-prefix",), "cue-piece")],
        [("cue-prefix", "cue-piece"), ("cue-prefix", "cue-piece")],
    )
    assert all(candidate.committed_step < last_search.step
               and candidate.live_roots
               and all(step < last_search.step for _, step in candidate.root_commit_steps)
               for candidate in last_search.candidates)
    assert (tuple(search_inputs), len(neighbour_result.signal_rows), paired) == (
        ("neighbour-a-first", "neighbour-b-first", "neighbour-b-later"),
        6,
        (("f", 1, 1), ("G", 1, 1), ("z", 1, 1)),
    )


def test_boundary_matching_is_one_to_one_and_distance_bounded():
    gold = (
        BoundaryEvent(index=2, kind="switch"),
        BoundaryEvent(index=4, kind="switch"),
        BoundaryEvent(index=10, kind="return"),
    )
    predicted = (
        BoundaryEvent(index=3, kind="switch"),
        BoundaryEvent(index=7, kind="switch"),
        BoundaryEvent(index=12, kind="return"),
    )

    result = match_boundaries(gold, predicted, max_distance=1)
    switch, returned = result.by_kind

    assert (switch.pairs, switch.tp, switch.fp, switch.fn) == (((2, 3, 1),), 1, 1, 1)
    assert (returned.pairs, returned.tp, returned.fp, returned.fn) == ((), 0, 1, 1)


def test_route_identity_is_inherited_across_buffer_and_lineage():
    events = (
        {"route_id": "route-a", "physical_id": "buffer-a", "relation": "initial"},
        {"route_id": "route-a", "physical_id": "item-a", "relation": "buffer_to_item"},
        {"route_id": "route-b", "physical_id": "item-b", "relation": "initial"},
        {"route_id": "route-a", "physical_id": "child-a", "relation": "parent_to_child"},
        {"route_id": "route-a", "physical_id": "returned-item-a", "relation": "return"},
    )
    aliases = route_physical_aliases(events)
    route_by_physical = {
        physical_id: route_id
        for route_id, physical_ids in aliases.items()
        for physical_id in physical_ids
    }
    evidence = tuple(
        diagnostics.ObsEvidence(
            world_hash="world-a",
            variant_hash="variant-a",
            observation=_obs(f"route-piece-{index}", index),
            label=None,
            trace=None,
            route_id=route_by_physical.get(event["physical_id"], event["physical_id"]),
        )
        for index, event in enumerate(events, 1)
    )
    boundaries = derive_route_boundaries(evidence)
    switch, returned = boundaries.by_kind

    assert (switch.predicted_count, returned.predicted_count) == (1, 1)
    assert aliases["route-a"] == ("buffer-a", "item-a", "child-a", "returned-item-a")


def test_dev_b_is_frozen_and_oracle_fields_stay_evaluator_only(monkeypatch):
    observations = tuple(
        _obs(f"cal-piece-{index}", index, f"A public observation numbered {index}.")
        for index in range(1, 7)
    )
    labels = (
        _label("cal-piece-1", "cal-a", "form"),
        _label("cal-piece-2", "cal-a", "accommodate"),
        _label("cal-piece-3", "cal-b", "form"),
        _label("cal-piece-4", "cal-b", "assimilate"),
        _label("cal-piece-5", "cal-c", "form"),
        _label("cal-piece-6", "cal-c", "accommodate"),
    )
    callback_inputs: list[tuple[ThresholdTuple, tuple[LearnerObservation, ...]]] = []
    runner_instances = []
    public_predictions = {
        "cal-piece-1": "form",
        "cal-piece-2": "accommodate",
        "cal-piece-3": "form",
        "cal-piece-4": "assimilate",
        "cal-piece-5": "form",
        "cal-piece-6": "accommodate",
    }

    def replay_factory(thresholds: ThresholdTuple):
        def replay(learner_rows: tuple[LearnerObservation, ...]):
            assert all(not hasattr(row, "label") and not hasattr(row, "schema") for row in learner_rows)
            assert tuple(row.piece_id for row in learner_rows) == tuple(public_predictions)
            callback_inputs.append((thresholds, learner_rows))
            return tuple(Judged(row.piece_id, public_predictions[row.piece_id]) for row in learner_rows)

        runner_instances.append(replay)
        return replay

    artifact = calibrate_dev_a(
        observations,
        labels,
        {"f": (0.1, 0.2, 0.3), "G": (-1.0, 0.0, 1.0), "z": (0.0, 1.0, 2.0)},
        replay_factory,
        m=1,
        world_hashes=("world-a",),
        tokenizer_hash="tokenizer-a",
        ref_mean_hash="reference-a",
    )
    before = artifact.sha256
    observed: list[tuple[str, ThresholdTuple, str]] = []

    def heldout(frozen: CalibrationArtifact):
        assert frozen.split == "dev-A"
        observed.append((frozen.sha256, frozen.selected, frozen.split))
        return frozen.selected

    def forbid_reselection(*args, **kwargs):
        raise AssertionError("heldout evaluation called dev-A calibration")

    monkeypatch.setattr(diagnostics, "calibrate_dev_a", forbid_reselection)
    monkeypatch.setattr(diagnostics, "calibrate_question_dev_a", forbid_reselection)
    dev_b = evaluate_dev_b(artifact, heldout, world_hashes=("world-b",))
    overlap_rejected = False
    try:
        evaluate_dev_b(artifact, heldout, world_hashes=("world-a",))
    except FormatError:
        overlap_rejected = True

    assert artifact.selected is not None and len(callback_inputs) == 27
    assert len({id(runner) for runner in runner_instances}) == 27
    assert observed == [(before, artifact.selected, "dev-A")]
    assert (dev_b.artifact_sha256, dev_b.threshold_sha256, dev_b.split, dev_b.result,
            dev_b.status, artifact.sha256, overlap_rejected) == (
                before, artifact.threshold_sha256, "dev-B", artifact.selected, "OK", before, True,
    )


def test_question_thresholds_freeze_alignment_before_balanced_answer_replay():
    answer_confidences = (None, 0.8, None, 0.2)
    replay_calls: list[tuple[float, float, tuple[QuestionAnswerOutcome, ...]]] = []
    rows = (
        (True, None, True, False),
        (True, 0.8, True, False),
        (False, None, False, True),
        (False, 0.2, False, False),
    )

    def replay(tau_f_q: float, tau_a: float):
        outcomes = tuple(
            QuestionAnswerOutcome(
                answerable=answerable,
                unknown=not answerable,
                answered_correct=correct,
                held=confidence is None or confidence < tau_a,
                hold_appropriate=hold_appropriate,
            )
            for answerable, confidence, correct, hold_appropriate in rows
        )
        replay_calls.append((tau_f_q, tau_a, outcomes))
        return outcomes

    calibrated = calibrate_question_dev_a(
        (0.1, 0.2, 0.3, 0.4, None),
        (False, True, False, True, True),
        answer_confidence_values=answer_confidences,
        answer_replay=replay,
    )

    assert calibrated.tau_f_q == pytest.approx(0.2) and calibrated.f1 == pytest.approx(2 / 3)
    assert tuple((f_q, tau_a) for f_q, tau_a, _ in replay_calls) == ((0.2, 0.2), (0.2, 0.8))
    assert all(len(outcomes) == 4 and sum(row.answerable for row in outcomes) == 2
               and sum(row.unknown for row in outcomes) == 2 for _, _, outcomes in replay_calls)
    assert (calibrated.tau_a, calibrated.balanced_answer_score, calibrated.status) == (0.8, 0.5, "OK")


def test_cpu_exported_signal_rows_match_independent_forward(switch_runtime, switch_signature):
    runtime = switch_runtime
    text = "Mina left a blue lamp on the shelf."
    piece_id = "cpu-signal-piece"
    source = SourcePiece(root_id(piece_id, text), "obs", text, piece_id)
    (part,) = split_piece_parts(source, runtime.backend, runtime.backend.spec.served_w)
    baseline = extract_baseline_signals(runtime.backend, switch_signature, part.token_ids)
    initial = init_branch(BranchSpec(), down_projections(runtime.backend._model), init_seed=73)
    generator = torch.Generator().manual_seed(901)
    branch = {
        path: (a, torch.randn(b.shape, generator=generator, dtype=torch.float32) * 0.02)
        for path, (a, b) in initial.items()
    }
    binding = verify_store_binding(runtime.store, switch_signature, None)
    runtime.store.add_item(
        SchemaItem(
            item_id="signal-schema",
            version=1,
            layer="resident",
            key=baseline.key,
            active_support=baseline.support,
            name_counts=(("Mina", 1),),
            stats=SchemaStats(),
            lineage=SchemaLineage(source_root_ids=(sha256_hex(b"signal-source"),)),
            branch=branch,
        ),
        step=runtime.store.current_step + 1,
        apply_ld7=False,
    )
    binding = replace(binding, store_digest_sha256=hash_obj(runtime.store.digest_part()))
    config = SwitchConfig(
        signature=switch_signature,
        tau_f=0.0,
        tau_g=-1000.0,
        tau_z=1000.0,
        default_mean=0.0,
        default_std=1.0,
    )
    engine = DecisionEngine(
        runtime.backend,
        config,
        SwitchBundle(runtime.store, binding),
        meter=runtime.meter,
        clock=runtime.clock,
        observe_calls=runtime.observe_calls,
    )
    decision = engine.decide(part)

    base_logits = _model_logits(runtime, part.token_ids)
    base_losses = _independent_losses(base_logits, part.token_ids)
    runtime.backend.attach_delta("reference", LowRankDelta(factors=branch))
    try:
        candidate_logits = _model_logits(runtime, part.token_ids)
    finally:
        runtime.backend.detach_delta("reference")
    candidate_losses = _independent_losses(candidate_logits, part.token_ids)
    expected_gain = float((base_losses - candidate_losses).mean())
    q90_index = math.ceil(0.90 * candidate_losses.numel()) - 1
    expected_z = float(candidate_losses.sort().values[q90_index])
    projection = project_observations(
        "world-a",
        "variant-a",
        (LearnerObservation(piece_id=piece_id, root_id=part.root_id, part=part.part, text=text),),
        (_label(piece_id, "signal-context", "form"),),
        {piece_id: decision},
        m=3,
    )
    values = {row.signal: row.value for row in projection.signal_rows}
    manifest = diagnostics.build_manifest(
        run_id="run-a",
        split="dev-A",
        world_hashes=("world-a",),
        variant_hashes=("variant-a",),
        tokenizer_hash="tokenizer-a",
        ref_mean_hash=switch_signature.ref_mean_sha256,
        threshold_hash="threshold-a",
    )
    jsonl, tsv, manifest_text = render_signal_exports(projection.signal_rows, manifest)

    assert decision.selected_item_id == "signal-schema" and values["f"] == pytest.approx(1.0)
    assert values["G"] == pytest.approx(expected_gain, rel=1e-6, abs=1e-7)
    assert values["z"] == pytest.approx(expected_z, rel=1e-6, abs=1e-7)
    assert (len(jsonl.splitlines()), len(tsv.splitlines()), json.loads(manifest_text)["ref_mean_hash"]) == (
        3, 4, switch_signature.ref_mean_sha256,
    )


def _meta(item_id: str, *, last_used_step: int) -> SchemaItemMeta:
    return SchemaItemMeta(
        item_id=item_id,
        version=1,
        layer="resident",
        key=(1.0, 0.0),
        active_support=(("layer", (0,)),),
        name_counts=(("Mina", 1),),
        stats=SchemaStats(last_used_step=last_used_step),
        lineage=SchemaLineage(),
        payload_bytes=0,
        content_sha256="0" * 64,
    )


def test_lexical_candidates_use_normalized_words_and_manifest_snapshot():
    word_list = WordListSnapshot.from_words(
        "freq-v1", ("and", "the", "mentions", "stays", "outside", "list"),
    )
    same_words = WordListSnapshot.from_words(
        "freq-v1", ("THE", "and", "stays", "mentions", "the", "outside", "list"),
    )
    metas = (_meta("rank-a", last_used_step=8), _meta("rank-b", last_used_step=8),
             _meta("rank-z", last_used_step=3), _meta("rank-late-low", last_used_step=99))
    stored = {
        "rank-a": ("QUARTZ", "NACRE"),
        "rank-b": ("quartz", "zephyr"),
        "rank-z": ("quartz",),
        "rank-late-low": ("nacre",),
    }
    result = rank_lexical_candidates(
        "Mina mentions quartz and nacre; zephyr stays outside the list.",
        metas,
        word_list=word_list,
        stored_name_tokens_by_item=stored,
    )
    capitalized_only = rank_lexical_candidates(
        "Mina mentions quartz and nacre; zephyr stays outside the list.",
        metas,
        stored_name_tokens_by_item=stored,
    )

    assert (same_words.sha256, result.mode, result.full_comparison_status, result.wordlist_sha256) == (
        word_list.sha256, "wordlist", "ready", word_list.sha256,
    )
    assert result.input_names == ("mina", "nacre", "quartz", "zephyr")
    assert tuple(row.item_id for row in result.candidates) == ("rank-a", "rank-b", "rank-late-low", "rank-z")
    assert (capitalized_only.mode, capitalized_only.full_comparison_status,
            capitalized_only.wordlist_version, capitalized_only.wordlist_sha256) == (
                "capitalized_only", "NOT RUN", None, None,
            )


def test_lowercase_term_learned_in_formation_routes_public_question(
    switch_runtime, switch_signature,
):
    runtime = switch_runtime
    probe_pairs = (
        ("The door was open.", "blue"),
        ("The tray was empty.", "A small lamp"),
        ("The boat was waiting.", "the pier"),
        ("The floor was clean.", "four shells by the hall"),
    )
    word_list = WordListSnapshot.from_words(
        "frequency-v1", ("found", "near", "gate", "kept", "in", "room", "where", "was", "the"),
    )
    config = QuestionSwitchConfig(
        signature=switch_signature,
        tau_f=-1.0,
        tau_g=-1.0,
        tau_z=1000.0,
        default_mean=0.0,
        default_std=1.0,
        probe_pairs=probe_pairs,
        probe_sha256=hash_obj([list(pair) for pair in probe_pairs]),
        n_f=2,
        m=2,
        k_w=2,
        eta=0.15,
        z_ref=10.0,
        delta=10.0,
        tau_f_q=0.0,
        tau_a=0.0,
    )
    binding = verify_store_binding(runtime.store, switch_signature, None)
    engine = LexicalSwitchEngine(
        runtime.backend,
        config,
        SwitchBundle(runtime.store, binding),
        meter=runtime.meter,
        clock=runtime.clock,
        observe_calls=runtime.observe_calls,
        observe_rows=lambda: runtime.rows,
        word_list=word_list,
    )
    meter_start, raw_start = len(runtime.rows), len(runtime.raw)
    first_text = "Mina found nacre near gate."
    second_text = "Mina kept nacre in room."
    first = SourcePiece(root_id("nacre-first", first_text), "obs", first_text, "nacre-first")
    second = SourcePiece(root_id("nacre-second", second_text), "obs", second_text, "nacre-second")
    opened = engine.feed_piece(first).trace
    committed = engine.feed_piece(second).trace
    (write,) = committed["writes"]
    answer = engine.ask(Question("nacre-question", "Where was nacre kept?", None))
    route = answer.trace["lexroute"]
    meter_rows = runtime.rows[meter_start:]
    raw_rows = runtime.raw[raw_start:]

    assert opened["disposition"] == "form_pending" and committed["disposition"] == "form_commit"
    assert write.source_root_ids == tuple(sorted((first.root_id, second.root_id)))
    assert route["selected_item_id"] == write.item_id
    assert (route["wordlist_version"], route["wordlist_sha256"],
            route["candidates"][0]["intersection"]) == (
                word_list.version, word_list.sha256, ("nacre",),
            )
    assert (
        sum(row["n_forward"] for row in meter_rows if row["row_type"] == "call") > 0
        and [row["steps"] for row in meter_rows if row["row_type"] == "write"] == [1, 1]
        and any(row["call_kind"] == "generate" for row in raw_rows)
    )


def test_question_pairs_keep_conditions_and_only_emit_public_questions():
    piece = _obs("question-piece", 1, "Mina left a blue lamp on the shelf.")
    other = _obs("question-other", 2, "Ivo carried a small box into the hall.")
    pairs = (
        {"pair_id": "pair-same", "condition": "same", "piece_id": piece.piece_id,
         "question_id": "q-same", "valid_when": "piece-alone", "gold": "blue",
         "world_hash": "question-world", "variant_hash": "question-v1"},
        {"pair_id": "pair-other", "condition": "other", "piece_id": piece.piece_id,
         "question_id": "q-other", "valid_when": "world", "gold": "hall",
         "world_hash": "question-world", "variant_hash": "question-v1"},
        {"pair_id": "pair-structure", "condition": "structure", "piece_id": piece.piece_id,
         "question_id": "q-structure", "valid_when": "piece-alone", "gold": "lamp",
         "world_hash": "question-world", "variant_hash": "question-v1"},
    )
    texts = {
        "q-same": "What color was the lamp?",
        "q-other": "Where was the box carried?",
        "q-structure": "What object was left on the shelf?",
    }
    public_questions = question_pair_questions(pairs, texts)
    callback_seen = []

    def run_question(question, learner_rows):
        callback_seen.append((question, tuple(learner_rows)))
        assert isinstance(question, Question)
        assert all(isinstance(row, LearnerObservation)
                   and not hasattr(row, "gold") and not hasattr(row, "valid_when")
                   for row in learner_rows)
        return {"answer_line": "blue"}

    panel = question_pair_panel(
        pairs,
        texts,
        {piece.piece_id: piece},
        {("question-world", "question-v1"): (piece, other)},
        run_question,
    )
    question_projection = tuple(
        (row.pair_id, row.layer, row.question.item_id, row.question.question, row.question.options)
        for row in public_questions
    )
    state_by_pair = {
        pair_id: {row.state for row in panel.scores if row.pair_id == pair_id}
        for pair_id in ("pair-same", "pair-other", "pair-structure")
    }

    assert question_projection == (
        ("pair-same", "same", "q-same", texts["q-same"], None),
        ("pair-other", "other", "q-other", texts["q-other"], None),
        ("pair-structure", "structure", "q-structure", texts["q-structure"], None),
    )
    assert state_by_pair == {
        "pair-same": {"piece-alone", "world"},
        "pair-other": {"piece-alone", "world"},
        "pair-structure": {"piece-alone", "world"},
    }
    assert all(
        row.correct is None if row.state != row.valid_when else type(row.correct) is bool
        for row in panel.scores
    )
    assert len(callback_seen) == 6 and all(
        not hasattr(question, "condition") and not hasattr(question, "gold")
        for question, _ in callback_seen
    )


def test_formation_scripts_replay_return_mixed_and_ask_with_m_and_w_sensitivity():
    def materialized(script_id: str, script_kind: str, pieces: tuple[tuple[str, str], ...],
                     contexts: tuple[str, ...], fresh: tuple[str, ...] = (), *, ask: bool = False):
        learner = tuple(
            {"seq": index, "piece_id": piece_id, "text": text}
            for index, (piece_id, text) in enumerate(pieces, 1)
        )
        oracle = [{
            "kind": "header", "script_id": script_id, "script": script_kind,
            "m": 2, "fresh": fresh,
        }]
        oracle.extend(
            {"kind": "step", "piece_id": piece_id, "context": contexts[index - 1], "after": index}
            for index, (piece_id, _text) in enumerate(pieces, 1)
        )
        question_texts = {}
        if ask:
            oracle.extend((
                {"kind": "question", "after": 1, "question_id": "ask-question"},
                {"kind": "reply", "after": 1, "answer": "The note was filed.", "context": "ask-target"},
                {"kind": "question", "after": 1, "question_id": "ask-question"},
                {"kind": "question", "after": 2, "question_id": "ask-question"},
            ))
            question_texts = {"ask-question": "Where was the note filed?"}
        return {
            "script_id": script_id,
            "header": {"script_id": script_id, "script": script_kind, "m": 2},
            "learner": learner,
            "oracle": tuple(oracle),
            "question_texts": question_texts,
        }

    scripts = (
        materialized(
            "return-script", "return",
            (("return-1", "Mina saw a folded note."), ("return-2", "Ivo carried a box."),
             ("return-3", "Mina found the note again.")),
            ("return-a", "return-b", "return-a"),
            ("return-a", "return-b"),
        ),
        materialized(
            "mixed-script", "mixed",
            (("mixed-1", "Mina saw a folded note."), ("mixed-2", "Mina found the note."),
             ("mixed-3", "Ivo carried a box."), ("mixed-4", "Ivo put the box down.")),
            ("mixed-a", "mixed-a", "mixed-b", "mixed-b"),
            ("mixed-a", "mixed-b"),
        ),
        materialized(
            "ask-script", "ask",
            (("ask-1", "Mina saw a folded note."), ("ask-2", "Ivo filed the note.")),
            ("ask-base", "ask-target"),
            ("ask-target",),
            ask=True,
        ),
    )
    run_states = []
    callback_inputs = []
    context_by_prefix = {
        "return": ("return-a", "return-b", "return-a"),
        "mixed": ("mixed-a", "mixed-a", "mixed-b", "mixed-b"),
        "ask": ("ask-base", "ask-target"),
    }

    def run_script(public_events: tuple[ScriptInputEvent, ...], *, m: int, cutoff_w: int | None):
        run_state = {"routes": {}, "roots": {}}
        run_states.append(run_state)
        callback_inputs.append((public_events, m, cutoff_w))
        assert all(isinstance(event, ScriptInputEvent)
                   and not hasattr(event, "context") and not hasattr(event, "gold")
                   for event in public_events)
        obs_inputs = tuple(event for event in public_events if event.kind == "obs")
        prefix = obs_inputs[0].piece_id.split("-", 1)[0]
        routes = context_by_prefix[prefix]
        trace_events = []
        seen_routes = set()
        previous_route = None
        route_counts: dict[str, int] = {}
        route_roots: dict[str, list[str]] = {}
        emitted = set()
        used_observations = 0
        for event in public_events:
            if event.kind == "reply" and prefix == "ask":
                reply_root = sha256_hex(b"ask-seed-root")
                trace_events.append({
                    "trigger": "answer", "after": 1, "route_id": "ask-route-target",
                    "physical_id": "ask-answer-buffer", "relation": "initial", "root_id": reply_root,
                    "answer_status": "seed", "opened_buffer": True, "reply_count": 1,
                    "observed_count": 1, "disposition": "form_commit",
                    "writes": ({"item_id": "ask-seed-item", "kept": True,
                                "source_root_ids": (reply_root,)},),
                })
                seen_routes.add("ask-route-target")
                route_roots["ask-route-target"] = [reply_root]
                continue
            if event.kind != "obs":
                continue
            index = used_observations
            used_observations += 1
            route = routes[index]
            root = sha256_hex(event.piece_id.encode("utf-8"))
            opened = route not in seen_routes
            if prefix == "return" and route == "route-a":
                route = "return-route-a"
            elif prefix == "return" and route == "route-b":
                route = "return-route-b"
            elif prefix == "mixed" and route == "mixed-a":
                route = "mixed-route-a"
            elif prefix == "mixed" and route == "mixed-b":
                route = "mixed-route-b"
            elif prefix == "ask" and route == "ask-base":
                route = "ask-route-base"
            elif prefix == "ask" and route == "ask-target":
                route = "ask-route-target"
            opened = route not in seen_routes
            route_counts[route] = route_counts.get(route, 0) + 1
            route_roots.setdefault(route, []).append(root)
            if opened:
                relation = "initial"
            elif prefix == "return" and route == "return-route-a" and previous_route != route:
                relation = "return"
            elif route_counts[route] == m:
                relation = "buffer_to_item"
            else:
                relation = "same"
            writes = ()
            if route_counts[route] == m and route not in emitted:
                writes = ({
                    "item_id": f"item-{route}", "kept": True,
                    "source_root_ids": tuple(route_roots[route]),
                },)
                emitted.add(route)
            physical = f"physical-{event.piece_id}"
            trace_events.append({
                "trigger": "obs", "after": index + 1, "piece_id": event.piece_id,
                "root_id": root, "route_id": route, "physical_id": physical,
                "relation": relation, "opened_buffer": opened,
                "reply_count": int(opened), "observed_count": route_counts[route],
                "disposition": "form_commit" if writes else "form_pending",
                "writes": writes,
            })
            seen_routes.add(route)
            previous_route = route
        trace = ScriptTrace(
            events=tuple(trace_events), complete=True, cutoff_w=None,
        )
        run_state["trace"] = trace
        return trace

    panel = formation_script_panel(scripts, run_script)
    run_by_id = {row["script_id"]: row for row in panel.runs}
    mixed_m = tuple(row for row in panel.m_sensitivity if row["script_id"] == "mixed-script")
    return_w = tuple(row for row in panel.w_sensitivity if row["script_id"] == "return-script")
    return_cutoff = tuple(
        (row["w"], row["context"], row["commit_count"], row["cutoff_censored_count"])
        for row in return_w
    )
    mixed_w = tuple(row for row in panel.w_sensitivity if row["script_id"] == "mixed-script")
    ask_public = tuple(event for events, _, _ in callback_inputs for event in events
                       if event.kind == "question")
    ask_event_sequences = tuple(
        tuple((event.kind, event.piece_id) for event in events)
        for events, _, _ in callback_inputs
        if any(event.piece_id == "ask-1" for event in events)
    )

    assert len(panel.runs) == 3 and len(panel.m_sensitivity) == 9 and len(panel.w_sensitivity) == 15
    assert len({id(state) for state in run_states}) == 12
    assert (run_by_id["return-script"]["script"], run_by_id["return-script"]["return_route_aliases"],
            run_by_id["mixed-script"]["root_isolation_violations"],
            run_by_id["ask-script"]["ask_early_seed_commits"]) == ("return", 1, 0, 1)
    assert tuple((row["m"], dict(row["commit_counts_by_trigger"]).get("m", 0))
                 for row in mixed_m) == ((2, 2), (3, 0), (4, 0))
    assert return_cutoff == (
        (2, "return-a", 0, 0), (2, "return-b", 0, 0),
        (3, "return-a", 1, 0), (3, "return-b", 0, 1),
        (4, "return-a", 1, 1), (4, "return-b", 0, 2),
    )
    assert tuple((row["w"], row["context"], row["commit_count"])
                 for row in mixed_w) == (
                     (2, "mixed-a", 1), (2, "mixed-b", 1),
                     (3, "mixed-a", 1), (3, "mixed-b", 1),
                     (4, "mixed-a", 1), (4, "mixed-b", 1),
                 )
    assert len(ask_public) == 12 and all(
        event.piece_id == "ask-question" and isinstance(event.question, Question)
        for event in ask_public
    )
    assert len(ask_event_sequences) == 4 and all(sequence == (
        ("obs", "ask-1"), ("question", "ask-question"), ("reply", None),
        ("question", "ask-question"), ("obs", "ask-2"), ("question", "ask-question"),
    ) for sequence in ask_event_sequences)


def test_formation_opening_targets_distinguish_warmup_from_fresh_open_and_seed():
    learner = tuple(
        {"seq": index, "piece_id": f"opening-{index}", "text": context}
        for index, context in enumerate("AAABA", 1)
    )
    oracle = (
        {"kind": "header", "script_id": "opening-script", "script": "ask",
         "m": 3, "fresh": ("B",)},
        *tuple(
            {
                "kind": "step", "piece_id": row["piece_id"], "context": row["text"],
                "after": index, "opens_buffer": index == 4,
                "boundary": ("open", "none", "none", "switch", "return")[index - 1],
            }
            for index, row in enumerate(learner, 1)
        ),
    )
    script = {
        "script_id": "opening-script",
        "header": {"script_id": "opening-script", "script": "ask", "m": 3},
        "learner": learner,
        "oracle": oracle,
        "question_texts": {},
    }

    def score(opening_at: int, *, opened_piece_id: str | None = None):
        events = tuple(
            {
                "trigger": "obs", "after": row["seq"],
                "piece_id": opened_piece_id if row["seq"] == opening_at and opened_piece_id is not None
                else row["piece_id"],
                "root_id": f"root-{row['seq']}", "route_id": row["text"],
                "opened_buffer": row["seq"] == opening_at,
                "reply_count": int(row["seq"] == opening_at),
            }
            for row in learner
        ) + ({
            "trigger": "answer", "after": 1, "root_id": "seed-root", "route_id": "seed-route",
            "answer_status": "seed", "opened_buffer": True, "reply_count": 1,
            "disposition": "form_commit",
            "writes": ({"kept": True, "disposition": "form_commit", "source_root_ids": ("root-1",)},),
        },)
        panel = formation_script_panel(
            (script,),
            lambda *_args, **_kwargs: ScriptTrace(events=events, complete=True),
            m_values=(), w_values=(),
        )
        return panel

    warmup_runs = score(1)
    fresh_runs = score(4)
    wrong_position_runs = score(3, opened_piece_id="opening-4")

    assert warmup_runs.runs != fresh_runs.runs
    warmup_open = warmup_runs.runs[0]
    fresh_open = fresh_runs.runs[0]

    assert (warmup_open["opening_count"], warmup_open["opening_expected_count"],
            fresh_open["opening_count"], fresh_open["opening_expected_count"]) == (1, 1, 1, 1)
    assert (warmup_open["opening_target_piece_ids"],
            warmup_open["opening_target_positions"],
            warmup_open["opening_matched_piece_ids"],
            warmup_open["opening_matched_positions"],
            warmup_open["opening_missing_piece_ids"],
            warmup_open["opening_missing_positions"],
            warmup_open["opening_unexpected_piece_ids"],
            warmup_open["warmup_opening_count"]) == (
                ("opening-4",), (("opening-4", 4),), (), (),
                ("opening-4",), (("opening-4", 4),), ("opening-1",), 1,
            )
    assert (fresh_open["opening_target_piece_ids"],
            fresh_open["opening_target_positions"],
            fresh_open["opening_matched_piece_ids"],
            fresh_open["opening_matched_positions"],
            fresh_open["opening_missing_piece_ids"],
            fresh_open["opening_missing_positions"],
            fresh_open["opening_unexpected_piece_ids"],
            fresh_open["warmup_opening_count"]) == (
                ("opening-4",), (("opening-4", 4),),
                ("opening-4",), (("opening-4", 4),), (), (), (), 0,
            )
    wrong_position_open = wrong_position_runs.runs[0]
    assert (wrong_position_open["opening_matched_positions"],
            wrong_position_open["opening_missing_positions"],
            wrong_position_open["opening_unexpected_positions"]) == (
                (), (("opening-4", 4),), (("opening-4", 3),),
            )
    assert (warmup_open["ask_early_seed_commits"], fresh_open["ask_early_seed_commits"],
            warmup_open["ask_early_seed_openings"], fresh_open["ask_early_seed_openings"]) == (1, 1, 1, 1)


def test_tiny_formation_adapter_records_live_write_route_and_question_calls(
    switch_runtime, switch_signature, tmp_path,
):
    runtime = switch_runtime
    probe_pairs = (
        ("The door was open.", "blue"),
        ("The tray was empty.", "A small lamp"),
        ("The boat was waiting.", "the pier"),
        ("The floor was clean.", "four shells by the hall"),
    )
    engines = []

    def make_engine(m: int):
        store = SchemaStore(
            tmp_path / f"adapter-store-{len(engines)}",
            StorePolicy(k_res=10, archive_after_idle=20),
        )
        config = QuestionSwitchConfig(
            signature=switch_signature,
            tau_f=0.95,
            tau_g=0.0,
            tau_z=1000.0,
            default_mean=0.0,
            default_std=1.0,
            probe_pairs=probe_pairs,
            probe_sha256=hash_obj([list(pair) for pair in probe_pairs]),
            k_w=1,
            eta=0.1,
            z_ref=10.0,
            delta=10.0,
            n_f=1,
            m=m,
            tau_f_q=0.0,
            tau_a=0.0,
        )
        binding = verify_store_binding(store, switch_signature, None)
        engine = QuestionSwitchEngine(
            runtime.backend,
            config,
            SwitchBundle(store, binding),
            meter=runtime.meter,
            clock=runtime.clock,
            observe_calls=runtime.observe_calls,
            observe_rows=lambda: runtime.rows,
        )
        engines.append(engine)
        return engine

    question = Question("adapter-question", "What did Mina find?", None)
    events = (
        ScriptInputEvent(kind="obs", piece_id="adapter-piece-one", text="Mina found a blue note."),
        ScriptInputEvent(
            kind="question", piece_id=question.item_id, text=question.question, question=question,
        ),
        ScriptInputEvent(kind="reply", piece_id=None, text="Mina confirmed the blue note."),
        ScriptInputEvent(
            kind="question", piece_id=question.item_id, text=question.question, question=question,
        ),
        ScriptInputEvent(kind="obs", piece_id="adapter-piece-two", text="Mina mentioned the blue note again."),
        ScriptInputEvent(
            kind="question", piece_id=question.item_id, text=question.question, question=question,
        ),
    )
    meter_start = len(runtime.rows)
    trace = formation_replay(make_engine)(events, m=2, cutoff_w=None)
    question_calls = tuple(event for event in trace.events if event["trigger"] == "question")
    committed = tuple(
        event for event in trace.events
        if event["trigger"] == "answer" and event["disposition"] == "form_commit"
    )
    meter_rows = runtime.rows[meter_start:]

    assert tuple((event["after"], event["question_id"], event["occurrence"])
                 for event in question_calls) == (
                     (1, "adapter-question", 1), (1, "adapter-question", 2),
                     (2, "adapter-question", 1),
                 )
    assert all(
        type(event["response_kind"]) is str
        and (event["answer_line"] is None or type(event["answer_line"]) is str)
        and "gold" not in event
        for event in question_calls
    )
    assert len(committed) == 1 and committed[0]["route_id"] is not None
    kept = tuple(write for write in committed[0]["writes"] if write.kept)
    assert len(kept) == 1 and kept[0].item_id is not None
    assert engines[0].route_for(kept[0].item_id) == committed[0]["route_id"]
    assert any(row["row_type"] == "write" for row in meter_rows)
    assert any(row["row_type"] == "call" and row["n_forward"] > 0 for row in meter_rows)

"""CPU and numerical acceptance tests for the observation decision."""

from __future__ import annotations

import hashlib
import math
import struct
from dataclasses import replace
from unittest.mock import Mock

import pytest
import torch

from fcl.contracts.adapter import LowRankDelta, SourcePiece
from fcl.contracts.clock import SegmentClock
from fcl.contracts.canon import hash_obj, root_id, sha256_hex
from fcl.contracts.errors import BAD_REQUEST, BUDGET_EXCEEDED, LEDGER_MISMATCH, ContractError, FormatError
from fcl.contracts.meter import MeterRecorder
from fcl.model.contracts.clocks import SleepIndex
from fcl.model.contracts.judging import JudgeTrace
from fcl.model.fast.attach import attach
from fcl.model.fast.branch import BranchSpec, RANK, down_projections, init_branch
from fcl.model.store import SchemaItem, SchemaLineage, SchemaStats, SchemaStore, extract_signature
from fcl.model.switch import decision
from fcl.model.switch.decision import SwitchBundle, SwitchConfig, SwitchEngine, attach_candidate_delta
from fcl.model.switch.signals import (
    SignatureConfig,
    extract_baseline_signals,
    extract_question_signature,
    split_piece_parts,
    verify_store_binding,
)

TEXT = "Mina left a blue lamp on the shelf."


def source(text=TEXT, kind="obs"):
    return SourcePiece(root_id("observation", text), kind, text, "observation")


def part_for(runtime, text=TEXT):
    (part,) = split_piece_parts(source(text), runtime.backend, runtime.backend.spec.served_w)
    return part


def logits_for(backend, ids):
    with backend.autograd("train") as model, torch.no_grad():
        inputs = torch.tensor([ids], dtype=torch.long)
        return model(input_ids=inputs, use_cache=False).logits.detach().cpu().clone()


def reference_losses(logits, ids):
    shifted = torch.log_softmax(logits[0, :-1].float(), dim=-1)
    return -shifted[torch.arange(len(ids) - 1), torch.tensor(ids[1:])]


def tensor_hash(value):
    return sha256_hex(value.contiguous().numpy().astype("<f4", copy=False).tobytes())


def nearest_rank(losses):
    return sorted(losses.tolist())[math.ceil(len(losses) * 0.9) - 1]


def initial_branch(runtime):
    return init_branch(BranchSpec(), down_projections(runtime.backend._model), init_seed=37)


@pytest.fixture
def observation(switch_runtime, switch_signature):
    part = part_for(switch_runtime)
    signals = extract_baseline_signals(switch_runtime.backend, switch_signature, part.token_ids)
    return part, signals


@pytest.fixture
def measured_branches(switch_runtime, observation):
    """Choose a real improving and a weaker rank-eight branch from fixed seeds."""
    backend = switch_runtime.backend
    part, _ = observation
    empty = logits_for(backend, part.token_ids)
    losses = reference_losses(empty, part.token_ids)
    measured = []
    for seed in (11, 19, 29, 41, 53, 67, 79, 97):
        rng = torch.Generator().manual_seed(seed)
        factors = {
            path: (a, torch.randn(b.shape, generator=rng) * 0.2)
            for path, (a, b) in initial_branch(switch_runtime).items()
        }
        backend.attach_delta("reference", LowRankDelta(factors))
        try:
            logits = logits_for(backend, part.token_ids)
        finally:
            backend.detach_delta("reference")
        gain = (losses - reference_losses(logits, part.token_ids)).mean().item()
        measured.append((gain, factors, logits))
    best, weak = max(measured, key=lambda row: row[0]), min(measured, key=lambda row: row[0])
    assert best[0] > max(0.0, weak[0])
    return empty, best, weak


def add(runtime, signals, item_id, *, branch=None, key=None, stats=None, consolidated=False):
    store = runtime.store
    store.add_item(
        SchemaItem(
            item_id=item_id,
            version=1,
            layer="resident",
            key=signals.key if key is None else key,
            active_support=signals.support,
            name_counts=(),
            stats=SchemaStats() if stats is None else stats,
            lineage=SchemaLineage(source_root_ids=(sha256_hex(item_id.encode()),)),
            branch=initial_branch(runtime) if branch is None else branch,
        ),
        step=store.current_step + 1,
        apply_ld7=False,
    )
    if consolidated:
        store.consolidate(item_id, SleepIndex(1), SleepIndex(1))


def new_binding(runtime, signature):
    return verify_store_binding(runtime.store, signature, None)


def bind_fixture_commits(runtime, binding):
    """Record the digest after the fixture publishes its own items."""
    return replace(binding, store_digest_sha256=hash_obj(runtime.store.digest_part()))


def engine(runtime, signature, binding, **settings):
    config = SwitchConfig(
        signature=signature,
        **({"tau_f": 0.5, "tau_g": 0.0, "tau_z": 20.0, "default_mean": 0.0, "default_std": 1.0}
           | settings),
    )
    return SwitchEngine(
        runtime.backend, config, SwitchBundle(runtime.store, binding),
        meter=runtime.meter, clock=runtime.clock, observe_calls=runtime.observe_calls,
    )


def assert_calls(runtime, start, kinds):
    rows = runtime.rows[start:]
    assert [row["row_type"] for row in rows] == ["call"] * len(kinds)
    assert [row["call_kind"] for row in rows] == kinds
    assert sum(row["n_forward"] for row in rows) == len(kinds), "one forward per call"
    assert [row["n_forward"] for row in rows] == [1] * len(kinds)
    assert [row["n_backward"] for row in rows] == [0] * len(kinds)
    assert [raw["call_kind"] for raw in runtime.raw[start:]] == kinds
    assert all(raw.get("grad_n_forward", 0) == 0 for raw in runtime.raw[start:])
    return rows


def store_state(store):
    return store.digest_part(), store.metas(), store.chain, store.current_step, store.layer_counts()


def offset_key(key, cosine):
    orthogonal = torch.zeros_like(key)
    orthogonal[:2] = torch.stack((-key[1], key[0]))
    orthogonal /= orthogonal.norm()
    return torch.nn.functional.normalize(cosine * key + math.sqrt(1 - cosine**2) * orthogonal, dim=0)


def test_baseline_is_one_metered_no_grad_full_forward(switch_runtime, switch_signature):
    runtime = switch_runtime
    part = part_for(runtime)
    ids = part.token_ids
    expected_logits = logits_for(runtime.backend, ids)
    start = len(runtime.rows)

    observed = extract_baseline_signals(runtime.backend, switch_signature, ids)

    assert_calls(runtime, start, ["train"])
    assert runtime.raw[-1]["n_forward"] == 1
    assert observed.token_ids == ids
    assert observed.ell_0.dtype == observed.key.dtype == torch.float32
    assert observed.ell_0.device.type == observed.key.device.type == "cpu"
    assert observed.ell_0.shape == (len(ids) - 1,)
    independent = torch.logsumexp(expected_logits[0, :-1], dim=1)
    independent -= expected_logits[0, torch.arange(len(ids) - 1), torch.tensor(ids[1:])]
    torch.testing.assert_close(observed.ell_0, independent)
    assert observed.ffn_token_count == len(ids)
    assert observed.key.norm().item() == pytest.approx(1.0)
    for path, support in observed.support:
        means = observed.ffn_abs_sums[path].tolist()
        assert support == tuple(sorted(range(len(means)), key=lambda i: (-means[i], i))[:64])


def test_baseline_repeats_empty_slot_logits_and_signals_after_real_candidate(
    switch_runtime, switch_signature, observation, measured_branches,
):
    runtime = switch_runtime
    part, first = observation
    empty, best, weak = measured_branches
    assert tensor_hash(best[2]) != tensor_hash(weak[2]) != tensor_hash(empty)
    assert all(a.shape[0] == b.shape[1] == RANK for a, b in best[1].values())
    binding = new_binding(runtime, switch_signature)
    add(runtime, first, "schema", branch=best[1])
    judge = engine(runtime, switch_signature, bind_fixture_commits(runtime, binding))
    assert judge.decide(part).loaded_item_id == "schema"
    seen = []
    with runtime.backend._model.register_forward_hook(
        lambda _module, _args, output: seen.append(output.logits.detach().cpu().clone())
    ):
        repeated = extract_baseline_signals(runtime.backend, switch_signature, part.token_ids)
    assert tensor_hash(seen[0]) == tensor_hash(empty), "empty slot baseline logit hash"
    assert torch.equal(seen[0], empty)
    assert tensor_hash(repeated.ell_0) == tensor_hash(first.ell_0)
    assert torch.equal(first.key, repeated.key)
    assert torch.equal(first.ell_0, repeated.ell_0)
    assert repeated.support == first.support
    for path, sums in first.ffn_abs_sums.items():
        assert torch.equal(repeated.ffn_abs_sums[path], sums)


@pytest.mark.parametrize("center", [False, True])
def test_question_and_observation_use_same_pre_norm_key(switch_runtime, switch_signature, center):
    runtime = switch_runtime
    if center:
        ref = torch.linspace(-0.03, 0.05, switch_signature.ref_mean_length, dtype=torch.float32)
        switch_signature = replace(switch_signature, ref_mean=ref, allow_zero_ref=False)
    part = part_for(runtime)
    observed = extract_baseline_signals(runtime.backend, switch_signature, part.token_ids)
    start = len(runtime.rows)
    question = extract_question_signature(runtime.backend, switch_signature, part.text)

    assert_calls(runtime, start, ["hidden"])
    assert runtime.raw[-1]["hidden_layers"] == [switch_signature.layer_index]
    assert torch.equal(question, observed.key)
    layers = tuple(range(switch_signature.num_layers))
    activations = runtime.backend.activations(part.text, hidden=layers[-1:], ffn=layers)
    assert activations.hidden[layers[-1]].shape[0] == len(part.token_ids)
    for matrix, layer in zip(down_projections(runtime.backend._model), layers, strict=True):
        expected = activations.ffn[layer].float().abs().sum(dim=0).cpu()
        assert torch.equal(observed.ffn_abs_sums[matrix.path], expected)


def test_next_token_loss_mean_matches_backend_loglik_at_continuation_positions(
    switch_runtime, switch_signature,
):
    runtime = switch_runtime
    backend = runtime.backend
    continuation = " The shelf was empty."
    prefix_ids = backend.encode(TEXT, template=True)
    suffix_ids = backend.encode(continuation, template=False)
    observed = extract_baseline_signals(backend, switch_signature, prefix_ids + suffix_ids)
    (score,) = backend.loglik(TEXT, (continuation,))
    assert score.n_tokens == len(suffix_ids)
    suffix_losses = observed.ell_0[len(prefix_ids) - 1:]
    assert suffix_losses.mean().item() == pytest.approx(-score.ll_sum / score.n_tokens)
    assert_calls(runtime, 0, ["train", "loglik"])


def test_empty_store_is_one_forward_and_trace_needs_actual_formation_buffer(
    switch_runtime, switch_signature,
):
    runtime = switch_runtime
    part = part_for(runtime)
    before = store_state(runtime.store)
    result = engine(runtime, switch_signature, None).decide(part)

    rows = assert_calls(runtime, 0, ["train"])
    assert (result.disposition, result.case, result.selected_item_id) == ("form", "form", None)
    assert result.candidates == result.candidate_evidence == result.loads == ()
    assert (result.fit, result.margin, result.gain, result.surprise, result.loaded_item_id) == (None,) * 5
    assert result.baseline.token_ids == part.token_ids
    trace = result.to_judge_trace(buffer_id="actual-buffer", opened_buffer=True)
    assert JudgeTrace.from_record(trace.to_record()) == trace
    assert (trace.piece_id, trace.root_id, trace.part) == (part.piece_id, part.root_id, part.part)
    assert trace.tflop == rows[0]["tflop_est"] > 0
    span = result.call_span
    assert (span.clock_id, span.segment_seq, span.start, span.stop) == (
        rows[0]["clock_id"], rows[0]["segment_seq"], 1, 2,
    )
    assert (span.root_id, span.part) == (part.root_id, part.part)
    assert [(call.stage, call.item_id, call.start, call.stop) for call in span.stages] == [
        ("baseline", None, 1, 2),
    ]
    assert store_state(runtime.store) == before


def test_consolidated_top_assimilates_on_equality_without_attempting_mount(
    switch_runtime, switch_signature, observation, monkeypatch,
):
    runtime = switch_runtime
    part, signals = observation
    binding = new_binding(runtime, switch_signature)
    add(runtime, signals, "anchor", consolidated=True)
    add(runtime, signals, "later")
    binding = bind_fixture_commits(runtime, binding)
    fit = runtime.store.search_candidates(signals.key)[0][1]
    surprise = nearest_rank(signals.ell_0)
    judge = engine(runtime, switch_signature, binding, tau_f=fit, tau_z=surprise)
    mount = Mock(wraps=attach_candidate_delta)
    attach_call = Mock(wraps=runtime.backend.attach_delta)
    monkeypatch.setattr(decision, "attach_candidate_delta", mount)
    monkeypatch.setattr(runtime.backend, "attach_delta", attach_call)
    start = len(runtime.rows)
    before = store_state(runtime.store)

    try:
        result = judge.decide(part)
    finally:
        assert mount.call_count == attach_call.call_count == 0, "consolidated shortcut mounted a candidate"
        assert_calls(runtime, start, ["train"])

    assert (result.disposition, result.selected_item_id) == ("assimilate", "anchor")
    assert result.loaded_item_id is result.gain is None
    assert result.surprise == surprise
    assert result.loads == ()
    assert [candidate.stage for candidate in result.candidate_evidence] == ["baseline", "unverified"]
    assert store_state(runtime.store) == before


def test_ordinary_top_assimilates_on_equal_thresholds_and_skips_followers(
    switch_runtime, switch_signature, observation, measured_branches,
):
    runtime = switch_runtime
    part, signals = observation
    _, best, _ = measured_branches
    binding = new_binding(runtime, switch_signature)
    add(runtime, signals, "first", branch=best[1])
    add(runtime, signals, "second", branch=best[1])
    add(runtime, signals, "third", branch=best[1])
    fit = runtime.store.search_candidates(signals.key)[0][1]
    surprise = nearest_rank(reference_losses(best[2], part.token_ids))
    judge = engine(
        runtime, switch_signature, bind_fixture_commits(runtime, binding),
        tau_f=fit, tau_g=best[0], tau_z=surprise,
    )
    start = len(runtime.rows)
    before = store_state(runtime.store)

    result = judge.decide(part)

    forward_count = sum(row["n_forward"] for row in runtime.rows[start:] if row["row_type"] == "call")
    assert forward_count == 2, "ordinary shortcut must stop at two forwards"
    assert_calls(runtime, start, ["train", "train"])
    assert [load.item_id for load in result.loads] == ["first"], "ordinary shortcut loaded followers"
    assert [candidate.stage for candidate in result.candidate_evidence] == [
        "early", "unverified", "unverified",
    ]
    assert [call.stage for call in result.call_span.stages] == ["baseline", "early"]
    assert result.disposition == "assimilate"
    assert (result.selected_item_id, result.loaded_item_id) == ("first", "first")
    assert (result.gain, result.surprise) == (best[0], surprise)
    assert all(load.version == 1 and load.load_ms >= 0 for load in result.loads)
    assert store_state(runtime.store) == before
    assert runtime.backend._deltas.names == ()


def test_candidate_validation_call_records_load_duration(
    switch_runtime, switch_signature, observation, measured_branches,
):
    runtime = switch_runtime
    part, signals = observation
    _, best, _ = measured_branches
    binding = new_binding(runtime, switch_signature)
    add(runtime, signals, "first", branch=best[1])
    fit = runtime.store.search_candidates(signals.key)[0][1]
    judge = engine(
        runtime, switch_signature, bind_fixture_commits(runtime, binding),
        tau_f=fit, tau_g=best[0], tau_z=nearest_rank(reference_losses(best[2], part.token_ids)),
    )
    start = len(runtime.rows)

    result = judge.decide(part)

    (load,) = result.loads
    stage = next(value for value in result.call_span.stages if value.stage == "early")
    (row,) = runtime.observe_calls(stage.start, stage.stop)
    assert row["call_kind"] == "train"
    assert row["ext"]["load_ms"] == pytest.approx(load.load_ms)
    rows = assert_calls(runtime, start, ["train", "train"])
    raw = runtime.raw[-1]
    assert (raw["call_kind"], raw["n_forward"], raw["n_backward"]) == (
        rows[-1]["call_kind"], rows[-1]["n_forward"], rows[-1]["n_backward"],
    )


def test_empty_baseline_stage_is_rejected(switch_runtime, switch_signature, observation, monkeypatch):
    runtime = switch_runtime
    part, signals = observation
    before = len(runtime.rows), len(runtime.raw)
    monkeypatch.setattr(decision, "extract_baseline_signals", lambda *_args: signals)

    with pytest.raises(ContractError) as caught:
        engine(runtime, switch_signature, None).decide(part)

    assert caught.value.code == LEDGER_MISMATCH
    assert (len(runtime.rows), len(runtime.raw)) == before


@pytest.mark.parametrize("mismatch", ["recorder", "clock"])
def test_engine_rejects_meter_clock_mismatch_before_model_calls(
    switch_runtime, switch_signature, mismatch,
):
    runtime = switch_runtime
    valid = engine(runtime, switch_signature, None)
    other_clock = SegmentClock("unrelated")
    if mismatch == "recorder":
        meter, clock = MeterRecorder(runtime.clock, lambda _row: None, runtime.meter.context), runtime.clock
    else:
        meter, clock = runtime.meter, other_clock
    before = len(runtime.rows), len(runtime.raw)

    with pytest.raises(FormatError):
        SwitchEngine(
            runtime.backend, valid.config, valid.bundle,
            meter=meter, clock=clock, observe_calls=runtime.observe_calls,
        )

    assert (len(runtime.rows), len(runtime.raw)) == before


def test_gain_matches_actual_improving_delta(switch_runtime, switch_signature, observation, measured_branches):
    runtime = switch_runtime
    part, signals = observation
    empty, best, _ = measured_branches
    binding = new_binding(runtime, switch_signature)
    add(runtime, signals, "improving", branch=best[1])
    result = engine(runtime, switch_signature, bind_fixture_commits(runtime, binding)).decide(part)

    expected = reference_losses(empty, part.token_ids) - reference_losses(best[2], part.token_ids)
    (candidate,) = result.candidate_evidence
    assert candidate.gain > 0, "an improving rank-eight delta must have positive gain"
    assert candidate.gain == pytest.approx(expected.mean().item())
    assert candidate.surprise == pytest.approx(nearest_rank(reference_losses(best[2], part.token_ids)))
    assert result.gain == candidate.gain and result.surprise == candidate.surprise


@pytest.mark.parametrize(
    ("disposition", "expected_id", "expected_loaded", "limits"),
    [
        ("assimilate", "later", "later", {"tau_z": 0.0}),
        ("accommodate", "later", "later", {"tau_z": -200.0}),
        ("accommodate_child", "anchor", None, {"tau_z": 0.0, "tau_g": 1.0}),
        ("form", "later", None, {"tau_z": 0.0, "tau_f": 1.001}),
    ],
)
def test_consolidated_top_after_failed_shortcut_validates_all_ordinary_candidates(
    switch_runtime, switch_signature, observation, measured_branches,
    disposition, expected_id, expected_loaded, limits,
):
    runtime = switch_runtime
    part, signals = observation
    _, best, weak = measured_branches
    binding = new_binding(runtime, switch_signature)
    add(runtime, signals, "anchor", consolidated=True)
    add(runtime, signals, "earlier", branch=weak[1], key=offset_key(signals.key, 0.9))
    add(runtime, signals, "later", branch=best[1], key=offset_key(signals.key, 0.8),
        stats=SchemaStats(accepted_count=5, surprise_mean=100.0, surprise_m2=4.0))
    raw = runtime.store.search_candidates(signals.key, top_k=3)
    before = store_state(runtime.store)
    start = len(runtime.rows)

    result = engine(runtime, switch_signature, bind_fixture_commits(runtime, binding), **limits).decide(part)

    assert result.disposition == disposition
    assert result.case == ("accommodate" if disposition == "accommodate_child" else disposition)
    assert result.selected_item_id == expected_id
    assert result.loaded_item_id == expected_loaded
    assert [(candidate.item_id, candidate.fit) for candidate in result.candidates] == list(raw)
    assert result.fit == raw[0][1] and result.margin == raw[0][1] - raw[1][1]
    assert [load.item_id for load in result.loads] == ["earlier", "later"]
    assert [row.stage for row in result.candidate_evidence] == [
        "unverified" if "tau_f" in limits else "baseline", "late", "late",
    ]
    assert result.candidate_evidence[2].gain == best[0]
    if disposition == "accommodate_child":
        assert result.gain is None and result.surprise == nearest_rank(signals.ell_0)
    else:
        assert result.gain == best[0]
        assert result.surprise == nearest_rank(reference_losses(best[2], part.token_ids)) - 100.0
    assert store_state(runtime.store) == before
    assert_calls(runtime, start, ["train"] * 3)


def test_ordinary_top_failure_checks_remaining_three_slots_in_rank_order(
    switch_runtime, switch_signature, observation, measured_branches,
):
    runtime = switch_runtime
    part, signals = observation
    _, best, weak = measured_branches
    binding = new_binding(runtime, switch_signature)
    add(runtime, signals, "first", branch=weak[1])
    add(runtime, signals, "second", branch=best[1])
    add(runtime, signals, "third")
    judge = engine(runtime, switch_signature, bind_fixture_commits(runtime, binding), tau_g=best[0])
    start = len(runtime.rows)

    result = judge.decide(part)

    assert_calls(runtime, start, ["train"] * 4)
    assert result.disposition == "assimilate" and result.loaded_item_id == "second"
    assert [load.item_id for load in result.loads] == ["first", "second", "third"]
    assert [row.stage for row in result.candidate_evidence] == ["early", "late", "late"]


def test_search_caps_active_candidates_at_three_and_passes_at_four(
    switch_runtime, switch_signature, observation, monkeypatch,
):
    runtime = switch_runtime
    part, signals = observation
    binding = new_binding(runtime, switch_signature)
    for item_id in ("one", "two", "three", "four", "five"):
        add(runtime, signals, item_id)
    searched = Mock(wraps=runtime.store.search_candidates)
    monkeypatch.setattr(runtime.store, "search_candidates", searched)
    start = len(runtime.rows)
    result = engine(runtime, switch_signature, bind_fixture_commits(runtime, binding), tau_g=1.0).decide(part)

    assert [call.kwargs["top_k"] for call in searched.call_args_list] == [3], "lookup must ask for three candidates"
    assert len(result.candidates) == len(result.loads) == 3
    assert_calls(runtime, start, ["train"] * 4)


def test_equal_fit_and_gain_preserve_id_order_after_reverse_insertion(
    switch_runtime, switch_signature, observation,
):
    runtime = switch_runtime
    part, signals = observation
    binding = new_binding(runtime, switch_signature)
    for item_id in ("zulu", "bravo", "alpha"):
        add(runtime, signals, item_id)
    assert [item_id for item_id, _ in runtime.store.search_candidates(signals.key)] == [
        "alpha", "bravo", "zulu",
    ]
    result = engine(runtime, switch_signature, bind_fixture_commits(runtime, binding), tau_g=1.0).decide(part)

    assert result.candidates[0].item_id == "alpha", "equal fits must retain the first returned id"
    assert [candidate.item_id for candidate in result.candidates] == ["alpha", "bravo", "zulu"]
    assert [candidate.gain for candidate in result.candidate_evidence] == [0.0, 0.0, 0.0]
    assert result.disposition == "form" and result.selected_item_id == "alpha"
    assert result.loaded_item_id is None and result.margin == 0.0


def test_heavy_tail_surprise_uses_ninth_of_ten_and_accommodates_child(
    switch_runtime, switch_signature, observation,
):
    runtime = switch_runtime
    part, signals = observation
    part = replace(part, token_ids=part.token_ids[:11])
    assert len(part.token_ids) == 11
    binding = new_binding(runtime, switch_signature)
    add(runtime, signals, "anchor", consolidated=True)
    judge = engine(runtime, switch_signature, bind_fixture_commits(runtime, binding), tau_f=-1.0, tau_z=5.0)

    def tall_tail(_module, _args, output):
        logits = torch.full_like(output.logits, -90.0)
        for i, target in enumerate(part.token_ids[1:]):
            logits[0, i, target] = 0.0
            logits[0, i, (target + 1) % logits.shape[-1]] = 0.0 if i < 8 else 12.0
        output.logits = logits
        return output

    start = len(runtime.rows)
    with runtime.backend._model.register_forward_hook(tall_tail):
        result = judge.decide(part)

    assert result.baseline.ell_0.mean().item() < 5.0 < nearest_rank(result.baseline.ell_0)
    assert result.surprise == pytest.approx(12.0, abs=1e-5), "surprise must use the ninth ordered loss"
    assert result.case == "accommodate" and result.disposition == "accommodate_child"
    assert result.loaded_item_id is result.gain is None and result.loads == ()
    assert_calls(runtime, start, ["train"])


@pytest.mark.parametrize(("n", "m2", "mean", "std"), [(4, 9.0, 2.0, 3.0), (5, 16.0, 4.0, 2.0), (5, 0.0, 4.0, 1e-6)])
def test_surprise_sample_count_and_std_floor(
    switch_runtime, switch_signature, observation, n, m2, mean, std,
):
    runtime = switch_runtime
    part, signals = observation
    binding = new_binding(runtime, switch_signature)
    add(runtime, signals, "anchor", consolidated=True,
        stats=SchemaStats(accepted_count=n, surprise_mean=4.0, surprise_m2=m2))
    result = engine(
        runtime, switch_signature, bind_fixture_commits(runtime, binding),
        default_mean=2.0, default_std=3.0,
    ).decide(part)
    assert result.surprise == pytest.approx((nearest_rank(signals.ell_0) - mean) / std)


def test_negative_fit_without_ordinary_candidate_forms_without_mount(
    switch_runtime, switch_signature, observation,
):
    runtime = switch_runtime
    part, signals = observation
    binding = new_binding(runtime, switch_signature)
    add(runtime, signals, "opposite", key=-signals.key, consolidated=True)
    ((_, fit),) = runtime.store.search_candidates(signals.key)
    start = len(runtime.rows)
    result = engine(runtime, switch_signature, bind_fixture_commits(runtime, binding)).decide(part)
    assert (result.case, result.selected_item_id, result.fit) == ("form", "opposite", fit)
    assert fit == pytest.approx(-1.0)
    assert result.gain is result.surprise is result.loaded_item_id is None
    assert result.loads == ()
    assert_calls(runtime, start, ["train"])


def test_slot_reads_all_tiers_and_matches_independent_attachment(
    switch_runtime, switch_signature, observation, measured_branches,
):
    runtime = switch_runtime
    backend = runtime.backend
    part, signals = observation
    empty, best, _ = measured_branches
    add(runtime, signals, "schema", branch=best[1])
    for layer in ("resident", "lowered", "archived"):
        runtime.store.move_layer("schema", layer)
        before = store_state(runtime.store)
        with attach_candidate_delta(backend, runtime.store, "schema", 1) as loaded:
            assert (loaded.item_id, loaded.version) == ("schema", 1)
            assert backend._deltas.names == ("fast",)
            assert all(t.device.type == "cpu" and t.dtype == torch.float32
                       for pair in backend._deltas._deltas["fast"][0].values() for t in pair)
            actual = logits_for(backend, part.token_ids)
        assert store_state(runtime.store) == before
        torch.testing.assert_close(actual, best[2])
        with attach(backend._model, init_seed=37) as attachment:
            with runtime.store.mount_to_slot(attachment, "schema"):
                assert backend._deltas.names == ()
                torch.testing.assert_close(logits_for(backend, part.token_ids), actual)
                with pytest.raises(FormatError, match="attachment"):
                    with attach_candidate_delta(backend, runtime.store, "schema", 1):
                        pytest.fail("the model already has a local attachment")
        assert torch.equal(logits_for(backend, part.token_ids), empty)
        assert backend._deltas.names == () and backend.kv_cache_tokens == 0


def test_slot_rechecks_version_and_lineage_and_search_excludes_inactive_items(
    switch_runtime, observation, monkeypatch,
):
    runtime = switch_runtime
    _, signals = observation
    add(runtime, signals, "consolidated", consolidated=True)
    add(runtime, signals, "parent", consolidated=True)
    runtime.store.spawn_child(
        "parent", child_id="child", matrices=down_projections(runtime.backend._model),
        init_seed=37, step=runtime.store.current_step + 1, apply_ld7=False,
    )
    add(runtime, signals, "revoked")
    runtime.store.revoke_source(sha256_hex(b"revoked"), step=runtime.store.current_step + 1)
    assert [item_id for item_id, _ in runtime.store.search_candidates(signals.key)] == [
        "child", "consolidated",
    ]
    attached = Mock(wraps=runtime.backend.attach_delta)
    loaded = Mock(wraps=runtime.store.load_branch_copy)
    monkeypatch.setattr(runtime.backend, "attach_delta", attached)
    monkeypatch.setattr(runtime.store, "load_branch_copy", loaded)
    for item_id, version in (("consolidated", 1), ("parent", 1), ("revoked", 1), ("child", 2)):
        with pytest.raises(FormatError):
            with attach_candidate_delta(runtime.backend, runtime.store, item_id, version):
                pytest.fail("an ineligible item was mounted")
    attached.assert_not_called()
    loaded.assert_not_called()


@pytest.mark.parametrize("defect", ["incomplete-paths", "wrong-shape", "nonfinite"])
def test_slot_validates_every_factor_before_attach(switch_runtime, observation, monkeypatch, defect):
    runtime = switch_runtime
    _, signals = observation
    add(runtime, signals, "schema")
    state = runtime.store.load_branch_copy("schema")
    path = next(reversed(state))
    a, b = state[path]
    if defect == "incomplete-paths":
        del state[path]
    elif defect == "wrong-shape":
        state[path] = (a[:, :-1], b)
    else:
        b[0, 0] = torch.inf
    monkeypatch.setattr(runtime.store, "load_branch_copy", lambda _item_id: state)
    attached = Mock(wraps=runtime.backend.attach_delta)
    monkeypatch.setattr(runtime.backend, "attach_delta", attached)
    with pytest.raises(FormatError):
        with attach_candidate_delta(runtime.backend, runtime.store, "schema", 1):
            pytest.fail("invalid factors were attached")
    attached.assert_not_called()


def test_slot_detaches_on_failure_and_keeps_slow_delta(
    switch_runtime, switch_signature, observation, measured_branches, monkeypatch,
):
    runtime = switch_runtime
    backend = runtime.backend
    part, signals = observation
    _, best, weak = measured_branches
    binding = new_binding(runtime, switch_signature)
    add(runtime, signals, "schema", branch=best[1])
    backend.attach_delta("slow", LowRankDelta(weak[1]))
    slow_logits = logits_for(backend, part.token_ids)
    before = store_state(runtime.store)
    judge = engine(runtime, switch_signature, bind_fixture_commits(runtime, binding))

    def meter_failure(*args, **kwargs):
        original(*args, **kwargs)
        if "fast" in backend._deltas.names:
            raise ContractError(BUDGET_EXCEEDED, "candidate call reached the budget")

    original = runtime.meter.call
    with monkeypatch.context() as patch:
        patch.setattr(runtime.meter, "call", meter_failure)
        with pytest.raises(ContractError) as error:
            judge.decide(part)
        assert error.value.code == BUDGET_EXCEEDED
    assert backend._deltas.names == ("slow",)
    assert torch.equal(logits_for(backend, part.token_ids), slow_logits)
    assert store_state(runtime.store) == before

    detached = Mock(wraps=backend.detach_delta)
    monkeypatch.setattr(backend, "detach_delta", detached)
    with monkeypatch.context() as patch:
        patch.setattr(backend, "attach_delta", Mock(side_effect=FormatError("attach refused")))
        with pytest.raises(FormatError, match="attach refused"):
            with attach_candidate_delta(backend, runtime.store, "schema", 1):
                pytest.fail("failed attachment did not raise")
    detached.assert_not_called()
    assert backend._deltas.names == ("slow",)
    backend.detach_delta("slow")


def test_baseline_hooks_are_removed_after_nonfinite_loss(switch_runtime, switch_signature):
    runtime = switch_runtime
    part = part_for(runtime)

    def corrupt(_module, _args, output):
        output.logits[0, 0] = torch.nan

    model = runtime.backend._model
    with model.register_forward_hook(corrupt):
        before = [(tuple(m._forward_hooks), tuple(m._forward_pre_hooks)) for m in model.modules()]
        with pytest.raises(FormatError, match="finite"):
            extract_baseline_signals(runtime.backend, switch_signature, part.token_ids)
        after = [(tuple(m._forward_hooks), tuple(m._forward_pre_hooks)) for m in model.modules()]
        assert after == before
    assert_calls(runtime, 0, ["train"])


def test_baseline_refuses_an_occupied_fast_slot_before_forward(switch_runtime, switch_signature):
    runtime = switch_runtime
    part = part_for(runtime)
    backend = runtime.backend
    backend.attach_delta("fast", LowRankDelta(initial_branch(runtime)))
    try:
        with pytest.raises(FormatError, match="fast slot"):
            extract_baseline_signals(backend, switch_signature, part.token_ids)
        assert backend._deltas.names == ("fast",)
        assert runtime.rows == ()
    finally:
        backend.detach_delta("fast")


@pytest.mark.parametrize("mismatch", [
    "missing", "signature_version", "layer_index", "pooling", "template", "norm_rule",
    "ffn_top_k", "model_id", "model_revision", "model_files_sha256", "tokenizer_sha256",
    "chat_template_sha256", "ref_mean_length", "ref_mean_sha256", "allow_zero_ref",
    "thresholds_version", "store_digest_sha256", "other_config", "legacy_key", "new_version",
])
def test_bad_binding_is_refused_before_lookup_and_forward(
    switch_runtime, switch_signature, observation, mismatch, monkeypatch,
):
    runtime = switch_runtime
    part, signals = observation
    binding = new_binding(runtime, switch_signature)
    add(runtime, signals, "schema")
    binding = bind_fixture_commits(runtime, binding)
    if mismatch == "missing":
        binding = None
    elif mismatch == "legacy_key":
        with runtime.backend.autograd("train") as model:
            legacy_key, _ = extract_signature(model, part.token_ids, allow_zero_ref=True)
        assert legacy_key.shape == signals.key.shape and not torch.equal(legacy_key, signals.key)
        replaced_store = SchemaStore(runtime.store.archive_dir.with_name("alternate"), runtime.store.policy)
        runtime = replace(runtime, store=replaced_store)
        add(runtime, signals, "schema", key=legacy_key)
        assert runtime.store.item_ids() == ("schema",) and runtime.store.get_meta("schema").version == 1
    elif mismatch == "new_version":
        runtime.store.commit_update(
            "schema", new_branch=initial_branch(runtime), piece_key=signals.key,
            residual_surprise=1.0, piece_names={}, source_root_id=sha256_hex(b"new input"),
            step=runtime.store.current_step + 1, apply_ld7=False,
        )
        assert runtime.store.item_ids() == ("schema",) and runtime.store.get_meta("schema").version == 2
    elif mismatch == "other_config":
        switch_signature = replace(switch_signature, ref_mean=tuple(0.01 for _ in switch_signature.ref_mean))
    else:
        prior = getattr(binding, mismatch)
        different = not prior if type(prior) is bool else prior + 1 if type(prior) is int else "0" * 64
        binding = replace(binding, **{mismatch: different})
    searched = Mock(wraps=runtime.store.search_candidates)
    monkeypatch.setattr(runtime.store, "search_candidates", searched)
    autograd = Mock(wraps=runtime.backend.autograd)
    monkeypatch.setattr(runtime.backend, "autograd", autograd)
    before = len(runtime.rows), len(runtime.raw)
    with pytest.raises(ContractError) as error:
        engine(runtime, switch_signature, binding).decide(part)
    assert error.value.code == BAD_REQUEST
    searched.assert_not_called()
    autograd.assert_not_called()
    assert (len(runtime.rows), len(runtime.raw)) == before


def test_bound_store_round_trip_preserves_signature_selection(
    switch_runtime, switch_signature, observation, tmp_path,
):
    runtime = switch_runtime
    part, signals = observation
    binding = new_binding(runtime, switch_signature)
    add(runtime, signals, "schema")
    binding = bind_fixture_commits(runtime, binding)
    before = engine(runtime, switch_signature, binding).decide(part)
    start = len(runtime.rows)
    runtime.store.save(tmp_path / "snapshot")
    restored = SchemaStore.load(tmp_path / "snapshot", archive_dir=tmp_path / "restored")
    assert verify_store_binding(restored, switch_signature, binding) == binding
    assert store_state(restored) == store_state(runtime.store)
    assert len(runtime.rows) == start
    after = engine(replace(runtime, store=restored), switch_signature, binding).decide(part)
    assert (after.disposition, after.candidates, after.gain, after.surprise) == (
        before.disposition, before.candidates, before.gain, before.surprise,
    )


def test_model_record_and_reference_are_bound_before_any_model_call(switch_runtime, switch_signature):
    runtime = switch_runtime
    backend = runtime.backend
    ref = torch.arange(backend.shape.hidden, dtype=torch.float32) / 100
    config = SignatureConfig.from_backend(backend, ref_mean=ref, allow_zero_ref=False, thresholds_version="test-v1")
    binding = new_binding(runtime, config)
    expected = hashlib.sha256(struct.pack(f"<{ref.numel()}f", *ref.tolist())).hexdigest()
    assert binding.ref_mean_sha256 == expected and binding.ref_mean_length == ref.numel()
    assert config.layer_index == backend._model.config.num_hidden_layers - 1
    ref.fill_(0)
    assert verify_store_binding(runtime.store, config, binding) == binding
    with pytest.raises(FormatError, match="layer"):
        replace(config, layer_index=-1)
    with pytest.raises(FormatError, match="zero"):
        replace(config, ref_mean=ref)
    with pytest.raises(FormatError, match="finite"):
        replace(config, ref_mean=torch.full_like(ref, torch.inf))
    with pytest.raises(FormatError, match="float32"):
        replace(config, ref_mean=ref.double())
    with pytest.raises(FormatError, match="model"):
        bad = replace(switch_signature, model_files_sha256="0" * 64)
        engine(runtime, bad, None).decide(part_for(runtime))
    assert runtime.rows == ()


def test_document_parts_keep_full_root_and_reuse_preflight_token_ids(switch_runtime):
    backend = switch_runtime.backend
    short_a = "A lamp stayed on."
    short_b = "The door was shut."
    long_sentence = "A " + "small bell rang " * 12 + "at noon."
    text = f"{short_a} {short_b}\n \t\n{long_sentence}\n\nThe room was quiet."
    piece = source(text, "doc")
    target = max(len(backend.encode(sentence, template=False)) for sentence in (short_a, short_b))
    served_w = len(backend.encode(long_sentence, template=True))
    pieces = split_piece_parts(piece, backend, served_w, target_tokens=target)
    assert [part.text for part in pieces] == [short_a, short_b, long_sentence, "The room was quiet."]
    assert [part.part for part in pieces] == [1, 2, 3, 4]
    assert all(part.root_id == piece.root_id and part.piece_id == piece.piece_id for part in pieces)
    assert all(part.token_ids == backend.encode(part.text, template=True) for part in pieces)
    assert len(pieces[2].token_ids) == served_w
    (observed,) = split_piece_parts(source(text), backend, backend.spec.served_w, target_tokens=target)
    assert observed.text == text and observed.part == 1
    with pytest.raises(FormatError, match="served"):
        split_piece_parts(piece, backend, served_w - 1, target_tokens=target)
    assert switch_runtime.rows == ()


def test_preflight_rejects_a_part_with_fewer_than_two_template_tokens(switch_runtime, monkeypatch):
    backend = switch_runtime.backend
    encode = Mock(return_value=(3,))
    monkeypatch.setattr(backend, "encode", encode)
    with pytest.raises(FormatError, match="two tokens"):
        split_piece_parts(source(), backend, backend.spec.served_w)
    encode.assert_called_once_with(TEXT, template=True)
    assert switch_runtime.rows == ()

"""Experience and publication gates using the shared CPU model and meter."""

from __future__ import annotations

import math
from contextlib import contextmanager
from dataclasses import replace

import pytest
import torch
from torch.nn import functional

from fcl.contracts import canon
from fcl.contracts.adapter import Score, SourcePiece, StateChange
from fcl.contracts.errors import BUDGET_EXCEEDED, INTERNAL, ContractError, FormatError
from fcl.contracts.files import Question
from fcl.model.contracts.ask_reply import check_reply
from fcl.model.contracts.clocks import SleepIndex
from fcl.model.fast.attach import attach
from fcl.model.fast.branch import BranchSpec, down_projections, init_branch, tensor_sha256
from fcl.model.fast.write import write_steps
from fcl.model.store import SchemaItem, SchemaLineage, SchemaStats, SchemaStore, StorePolicy
from fcl.model.switch import decision, formation
from fcl.model.switch.decision import SwitchBundle, attach_candidate_delta
from fcl.model.switch.experience import SwitchConfig, SwitchEngine
from fcl.model.switch.lexroute import LexicalSwitchEngine, WordListSnapshot
from fcl.model.switch.question import SwitchConfig as QuestionSwitchConfig
from fcl.model.switch.reply import make_reply
from fcl.model.switch.signals import PiecePart, extract_baseline_signals, forward_token_losses, verify_store_binding
from fcl.model.switch.trace import SwitchEngine as TraceSwitchEngine, canonicalize_config

A = "Mina left a blue lamp on the shelf."
B = "Ivo moved the crate into the hall."
C = "Ada counted four white shells by the pier."
PROBES = (
    ("The door was open.", "blue"),
    ("The tray was empty.", "A small lamp"),
    ("The boat was waiting.", "the pier"),
    ("The floor was clean.", "four shells by the hall"),
)


def source(text, piece_id=None, kind="obs"):
    return SourcePiece(canon.root_id(piece_id, text), kind, text, piece_id)


def answer(text):
    return source(text, kind="user-answer")


def signals(runtime, signature, text):
    return extract_baseline_signals(runtime.backend, signature, runtime.backend.encode(text, template=True))


def layers(runtime):
    return down_projections(runtime.backend._model)


def fresh_branch(runtime, seed=37):
    return init_branch(BranchSpec(), layers(runtime), seed)


def put(runtime, signal, item_id, *, key=None, branch=None, names=(), consolidated=False):
    meta, _ = runtime.store.add_item(
        SchemaItem(
            item_id=item_id, version=1, layer="resident",
            key=signal.key if key is None else key, active_support=signal.support,
            name_counts=names, stats=SchemaStats(),
            lineage=SchemaLineage(source_root_ids=(canon.sha256_hex(item_id.encode()),)),
            branch=fresh_branch(runtime) if branch is None else branch,
        ),
        step=runtime.store.current_step + 1, apply_ld7=False,
    )
    if consolidated:
        meta = runtime.store.consolidate(item_id, SleepIndex(1), SleepIndex(1))
    return meta


def engine_for(runtime, signature, *, binding=None, **overrides):
    settings = dict(
        signature=signature, tau_f=0.95, tau_g=-1.0, tau_z=1000.0,
        default_mean=0.0, default_std=1.0, probe_pairs=PROBES,
        probe_sha256=canon.hash_obj([list(pair) for pair in PROBES]),
        n_f=2, k_w=2, eta=0.15, z_ref=10.0, delta=10.0,
    )
    config = SwitchConfig(**(settings | overrides))
    if binding is not None:
        binding = replace(binding, store_digest_sha256=canon.hash_obj(runtime.store.digest_part()))
    return SwitchEngine(
        runtime.backend, config, SwitchBundle(runtime.store, binding),
        meter=runtime.meter, clock=runtime.clock,
        observe_calls=runtime.observe_calls, observe_rows=lambda: runtime.rows,
    )


def separation(runtime, signature):
    keys = [signals(runtime, signature, text).key.double() for text in (A, B, C)]
    biggest = max(float(functional.cosine_similarity(key, other, dim=0))
                  for i, key in enumerate(keys) for other in keys[:i])
    assert biggest < 1.0
    return (1.0 + biggest) / 2.0


def rows(runtime, start, kind):
    return [row for row in runtime.rows[start:] if row["row_type"] == kind]


def assert_writes(runtime, start, *, forwards, steps):
    assert [row["steps"] for row in rows(runtime, start, "write")] == [1] * steps
    trained = [row for row in rows(runtime, start, "call") if row["n_backward"]]
    assert [(row["n_forward"], row["n_backward"]) for row in trained] == [(forwards, steps)]


def assert_binding(engine):
    expected = verify_store_binding(engine.bundle.store, engine.config.signature, engine.bundle.binding)
    assert expected == engine.bundle.binding


def _bundle_config(signature, *, tau_f=0.95, tau_g=-1.0, tau_z=1000.0, m=1):
    return canonicalize_config(QuestionSwitchConfig(
        signature=signature,
        tau_f=tau_f,
        tau_g=tau_g,
        tau_z=tau_z,
        default_mean=0.0,
        default_std=1.0,
        probe_pairs=PROBES,
        probe_sha256=canon.hash_obj([list(pair) for pair in PROBES]),
        k_w=2,
        eta=0.15,
        z_ref=10.0,
        delta=10.0,
        n_f=2,
        m=m,
        tau_f_q=-1.0,
        tau_a=-0.05,
    ))


def _trace_engine(runtime, config, binding):
    return TraceSwitchEngine(
        runtime.backend,
        config,
        SwitchBundle(runtime.store, binding),
        meter=runtime.meter,
        clock=runtime.clock,
        observe_calls=runtime.observe_calls,
        observe_rows=lambda: runtime.rows,
    )


def _closed_bundle(runtime, signature, target):
    config = _bundle_config(signature)
    engine = _trace_engine(
        runtime, config, verify_store_binding(runtime.store, config.signature, None),
    )
    piece = source(A, "bundle-input")
    with runtime.meter.feeding(piece.root_id, piece.piece_id):
        change = engine.feed_piece(piece)
        runtime.meter.state(change.size)
    assert engine.pending_buffers == ()
    engine.save_bundle(target)
    payload = canon.parse_json((target / "switch.json").read_bytes())
    assert payload["completed"] and payload["routes"]
    return config, target


def _write_bundle_snapshot(path, payload, *, rehash=True):
    if rehash and "bundle_sha256" in payload:
        payload["bundle_sha256"] = canon.hash_obj({
            key: value for key, value in payload.items() if key != "bundle_sha256"
        })
    path.write_bytes(canon.json_bytes(payload) + b"\n")


def _assert_bundle_refused_before_use(runtime, config, bundle_dir, tmp_path, monkeypatch):
    lookups, forwards = [], []
    original_search = SchemaStore.search_candidates

    def watch_search(store, *args, **kwargs):
        lookups.append((args, kwargs))
        return original_search(store, *args, **kwargs)

    archive_target = tmp_path / "restored-archive"
    rows_before, raw_before = len(runtime.rows), len(runtime.raw)
    rejected = False
    with monkeypatch.context() as patch:
        patch.setattr(SchemaStore, "search_candidates", watch_search)
        handle = runtime.backend._model.register_forward_hook(
            lambda *_args: forwards.append(True)
        )
        try:
            TraceSwitchEngine.load_bundle(
                bundle_dir,
                runtime.backend,
                config,
                meter=runtime.meter,
                clock=runtime.clock,
                observe_calls=runtime.observe_calls,
                observe_rows=lambda: runtime.rows,
                archive_dir=archive_target,
            )
        except FormatError:
            rejected = True
        finally:
            handle.remove()
    assert (
        rejected,
        tuple(lookups),
        tuple(forwards),
        len(runtime.rows) - rows_before,
        len(runtime.raw) - raw_before,
        archive_target.exists(),
    ) == (True, (), (), 0, 0, False)


def test_bundle_rejects_dropped_completion_before_use(
    switch_runtime, switch_signature, tmp_path, monkeypatch,
):
    runtime = switch_runtime
    config, bundle_dir = _closed_bundle(runtime, switch_signature, tmp_path / "bundle")
    snapshot_path = bundle_dir / "switch.json"
    payload = canon.parse_json(snapshot_path.read_bytes())
    payload["completed"] = []
    _write_bundle_snapshot(snapshot_path, payload)

    _assert_bundle_refused_before_use(runtime, config, bundle_dir, tmp_path, monkeypatch)


def test_bundle_rejects_future_completion_version_before_use(
    switch_runtime, switch_signature, tmp_path, monkeypatch,
):
    runtime = switch_runtime
    config, bundle_dir = _closed_bundle(runtime, switch_signature, tmp_path / "bundle")
    snapshot_path = bundle_dir / "switch.json"
    payload = canon.parse_json(snapshot_path.read_bytes())
    payload["completed"][0]["version"] = 999
    _write_bundle_snapshot(snapshot_path, payload)

    _assert_bundle_refused_before_use(runtime, config, bundle_dir, tmp_path, monkeypatch)


def test_bundle_rejects_changed_route_before_use(
    switch_runtime, switch_signature, tmp_path, monkeypatch,
):
    runtime = switch_runtime
    config, bundle_dir = _closed_bundle(runtime, switch_signature, tmp_path / "bundle")
    snapshot_path = bundle_dir / "switch.json"
    payload = canon.parse_json(snapshot_path.read_bytes())
    payload["routes"][0]["route_id"] = "route-2"
    _write_bundle_snapshot(snapshot_path, payload)

    _assert_bundle_refused_before_use(runtime, config, bundle_dir, tmp_path, monkeypatch)


def test_bundle_rejects_missing_routes_before_use(
    switch_runtime, switch_signature, tmp_path, monkeypatch,
):
    runtime = switch_runtime
    config, bundle_dir = _closed_bundle(runtime, switch_signature, tmp_path / "bundle")
    snapshot_path = bundle_dir / "switch.json"
    payload = canon.parse_json(snapshot_path.read_bytes())
    payload["routes"] = []
    _write_bundle_snapshot(snapshot_path, payload)

    _assert_bundle_refused_before_use(runtime, config, bundle_dir, tmp_path, monkeypatch)


def test_bundle_rejects_stale_metadata_hash_for_assimilated_root(
    switch_runtime, switch_signature, tmp_path, monkeypatch,
):
    runtime = switch_runtime
    config = _bundle_config(switch_signature)
    binding = verify_store_binding(runtime.store, config.signature, None)
    stored = put(runtime, signals(runtime, switch_signature, A), "baseline", names=(("Mina", 1),))
    binding = replace(binding, store_digest_sha256=canon.hash_obj(runtime.store.digest_part()))
    engine = _trace_engine(runtime, config, binding)
    piece = source(A, "assimilated-observation")
    with runtime.meter.feeding(piece.root_id, piece.piece_id):
        change = engine.feed_piece(piece)
        runtime.meter.state(change.size)
    assert change.trace["disposition"] == "assimilate"
    assert piece.root_id not in runtime.store.get_meta(stored.item_id).lineage.source_root_ids

    bundle_dir = tmp_path / "bundle"
    engine.save_bundle(bundle_dir)
    snapshot_path = bundle_dir / "switch.json"
    payload = canon.parse_json(snapshot_path.read_bytes())
    payload["completed"][0]["root_id"] = canon.root_id("different-observation", "Other text.")
    _write_bundle_snapshot(snapshot_path, payload, rehash=False)

    _assert_bundle_refused_before_use(runtime, config, bundle_dir, tmp_path, monkeypatch)


def test_lexical_candidate_verification_meters_its_mount(switch_runtime, switch_signature):
    runtime = switch_runtime
    config = QuestionSwitchConfig(
        signature=switch_signature, tau_f=0.95, tau_g=-1.0, tau_z=100.0,
        default_mean=0.0, default_std=1.0, probe_pairs=PROBES,
        probe_sha256=canon.hash_obj([list(pair) for pair in PROBES]),
        n_f=2, m=1, k_w=2, eta=0.15, z_ref=10.0, delta=10.0, tau_f_q=0.0, tau_a=0.0,
    )
    engine = LexicalSwitchEngine(
        runtime.backend, config, SwitchBundle(runtime.store, None),
        meter=runtime.meter, clock=runtime.clock,
        observe_calls=runtime.observe_calls, observe_rows=lambda: runtime.rows,
        word_list=WordListSnapshot.from_words("frequency-v1", ("the", "and", "a", "lamp")),
    )
    engine.feed_piece(source(A, "mount-first"))
    start = len(runtime.rows)

    change = engine.feed_piece(source(A, "mount-second"))

    assert change.trace["disposition"] == "assimilate"
    (load,) = change.trace["loads"]
    baseline, verification = rows(runtime, start, "call")
    assert load.item_id == "schema-1"
    assert [(row["n_forward"], row["n_backward"]) for row in (baseline, verification)] == [
        (1, 0), (1, 0),
    ]
    assert baseline["ext"] is None
    assert verification["ext"] == {"load_ms": load.load_ms}


def test_existing_root_without_word_list_provenance_is_not_fully_compared(
    switch_runtime, switch_signature,
):
    runtime = switch_runtime
    binding = verify_store_binding(runtime.store, switch_signature, None)
    stored_text = "Nacre rested beside the silver bowl."
    stored = put(
        runtime,
        signals(runtime, switch_signature, stored_text),
        "preexisting",
        names=(("Nacre", 1),),
    )
    binding = replace(binding, store_digest_sha256=canon.hash_obj(runtime.store.digest_part()))
    word_list = WordListSnapshot.from_words(
        "frequency-v1", ("beside", "kept", "the", "was", "where"),
    )
    config = QuestionSwitchConfig(
        signature=switch_signature,
        tau_f=-1.0,
        tau_g=-1.0,
        tau_z=1000.0,
        default_mean=0.0,
        default_std=1.0,
        probe_pairs=PROBES,
        probe_sha256=canon.hash_obj([list(pair) for pair in PROBES]),
        n_f=2,
        m=2,
        k_w=2,
        eta=0.15,
        z_ref=10.0,
        delta=10.0,
        tau_f_q=0.0,
        tau_a=0.0,
    )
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
    assert stored.lineage.source_root_ids
    assert not engine._stored_name_tokens_by_root

    answer_result = engine.ask(Question("lexical-check", "Where was nacre kept?", None))

    route = engine.last_lexical_route
    assert route is not None
    assert route.fallback == "name_intersection"
    assert route.candidates[0].item_id == "preexisting"
    assert route.full_comparison_status == "NOT RUN"
    assert route.full_comparison_reason == "missing_root_provenance"
    assert answer_result.trace["lexroute"]["full_comparison_reason"] == "missing_root_provenance"

    root_id = stored.lineage.source_root_ids[0]
    aggregate_engine = LexicalSwitchEngine(
        runtime.backend,
        config,
        SwitchBundle(runtime.store, binding),
        meter=runtime.meter,
        clock=runtime.clock,
        observe_calls=runtime.observe_calls,
        observe_rows=lambda: runtime.rows,
        word_list=word_list,
        stored_name_tokens_by_item={"preexisting": ("nacre",)},
        stored_name_tokens_by_root={("preexisting", root_id): ("nacre",)},
        stored_name_wordlist_sha256_by_root={("preexisting", root_id): word_list.sha256},
    )
    aggregate_answer = aggregate_engine.ask(Question("aggregate-check", "Where was nacre kept?", None))
    aggregate_route = aggregate_answer.trace["lexroute"]
    assert aggregate_route["full_comparison_status"] == "NOT RUN"
    assert aggregate_route["full_comparison_reason"] == "missing_root_provenance"

    changed_word_list = WordListSnapshot.from_words(
        "frequency-v2", ("beside", "kept", "the", "was", "where"),
    )
    mismatched_engine = LexicalSwitchEngine(
        runtime.backend,
        config,
        SwitchBundle(runtime.store, binding),
        meter=runtime.meter,
        clock=runtime.clock,
        observe_calls=runtime.observe_calls,
        observe_rows=lambda: runtime.rows,
        word_list=changed_word_list,
        stored_name_tokens_by_root={("preexisting", root_id): ("nacre",)},
        stored_name_wordlist_sha256_by_root={("preexisting", root_id): word_list.sha256},
    )
    mismatch_answer = mismatched_engine.ask(Question("version-check", "Where was nacre kept?", None))
    mismatch_route = mismatch_answer.trace["lexroute"]
    assert mismatch_route["full_comparison_status"] == "NOT RUN"
    assert mismatch_route["full_comparison_reason"] == "word_list_mismatch"


def q90(values):
    return sorted(values.tolist())[math.ceil(0.9 * values.numel()) - 1]


def measured_training(runtime, batches, state, *, steps, eta, grad_scale=1.0):
    """Independent objective and clipping reference for the published factors."""
    with runtime.backend.autograd("train") as model, attach(model) as slot:
        for _ in range(steps):
            parameters = {path: tuple(t.detach().requires_grad_() for t in pair)
                          for path, pair in state.items()}
            ids = [torch.tensor(batch)[None] for batch in batches]
            with slot.using(parameters):
                sums = [functional.cross_entropy(
                    model(input_ids=one, use_cache=False).logits[0, :-1].float(),
                    one[0, 1:], reduction="sum",
                ) for one in ids]
            objective = sum(sums) / sum(one.numel() - 1 for one in ids)
            gradients = iter(torch.autograd.grad(objective, [t for pair in parameters.values() for t in pair]))
            ready = {}
            with torch.no_grad():
                for path, pair in parameters.items():
                    updated = []
                    for dim, matrix in zip((1, 0), pair, strict=True):
                        grad = next(gradients) * grad_scale
                        norm = torch.linalg.vector_norm(grad.double(), dim=dim, keepdim=True)
                        updated.append(matrix - eta * (grad * norm.clamp_min(1.0).reciprocal().float()))
                    ready[path] = tuple(updated)
            state = ready
    return state


def assert_branch_equal(actual, expected):
    assert actual.keys() == expected.keys()
    for path in actual:
        for result, reference in zip(actual[path], expected[path], strict=True):
            torch.testing.assert_close(result, reference, rtol=1e-6, atol=1e-8)


def test_assimilation_has_no_optimizer_update(switch_runtime, switch_signature):
    runtime = switch_runtime
    binding = verify_store_binding(runtime.store, switch_signature, None)
    sig = signals(runtime, switch_signature, A)
    old = put(runtime, sig, "first")
    old_branch = tensor_sha256(runtime.store.load_branch_copy("first"))
    engine = engine_for(runtime, switch_signature, binding=binding)
    piece = source(A, "seen")
    start = len(runtime.rows)
    change = engine.feed_piece(piece)
    assert isinstance(change, StateChange)
    assert change.trace["disposition"] == "assimilate"
    assert change.trace["writes"] == ()
    assert rows(runtime, start, "write") == []
    assert [(row["n_forward"], row["n_backward"]) for row in rows(runtime, start, "call")] == [(1, 0), (1, 0)]
    updated = runtime.store.get_meta("first")
    assert (updated.version, updated.content_sha256) == (old.version, old.content_sha256)
    assert updated.lineage == old.lineage and updated.stats.accepted_count == old.stats.accepted_count
    assert updated.stats.use_count == old.stats.use_count + 1
    assert tensor_sha256(runtime.store.load_branch_copy("first")) == old_branch
    assert runtime.store.chain[-1].event == "use"
    clock_step = runtime.store.current_step
    start = len(runtime.rows)
    assert engine.feed_piece(piece).trace["judged"] == ()
    assert runtime.rows[start:] == () and runtime.store.current_step == clock_step
    assert_binding(engine)


@pytest.mark.parametrize("write", [False, True])
def test_late_max_gain_is_executed(switch_runtime, switch_signature, write):
    runtime = switch_runtime
    binding = verify_store_binding(runtime.store, switch_signature, None)
    sig = signals(runtime, switch_signature, A)
    backend = runtime.backend
    with backend.autograd("train") as model, attach(model, init_seed=37) as slot:
        improved, _ = write_steps(model, slot, slot.state, sig.token_ids, 3, 0.3)
        with slot.using(improved):
            logits = model(input_ids=torch.tensor([sig.token_ids]), use_cache=False).logits.detach()
    ids = torch.tensor(sig.token_ids[1:])
    after = -logits[0, :-1].log_softmax(-1).gather(1, ids[:, None])[:, 0]
    gain = float((sig.ell_0 - after).mean())
    assert gain > 0
    orthogonal = sig.key.roll(1) - sig.key.dot(sig.key.roll(1)) * sig.key
    later_key = functional.normalize(sig.key + 0.4 * functional.normalize(orthogonal, dim=0), dim=0)
    first = put(runtime, sig, "nearest")
    later = put(runtime, sig, "improves", key=later_key, branch=improved)
    engine = engine_for(
        runtime, switch_signature, binding=binding, tau_g=gain / 2,
        tau_z=-1.0 if write else 1000.0,
    )
    p = source("Mina left a blue lamp on the shelf.", "late-choice")
    start = len(runtime.rows)
    trace = engine.feed_piece(p).trace
    (part,) = trace["parts"]
    assert tuple(c.item_id for c in part.judge.candidates) == ("nearest", "improves")
    assert [(e.stage, e.item_id) for e in part.candidate_evidence] == [("early", "nearest"), ("late", "improves")]
    assert part.candidate_evidence[0].gain < engine.config.tau_g <= part.candidate_evidence[1].gain
    assert runtime.store.chain[-1].item_id == "improves"
    assert runtime.store.get_meta("nearest") == first
    result = runtime.store.get_meta("improves")
    if write:
        assert trace["disposition"] == "accommodate"
        (published,) = trace["writes"]
        assert (published.item_id, published.version, published.kept) == ("improves", later.version + 1, True)
        assert published.source_root_ids == tuple(sorted((*later.lineage.source_root_ids, p.root_id)))
        assert result.name_counts == (("Mina", 1),)
        assert_writes(runtime, start, forwards=2, steps=2)
        scale = min(1.0, max(0.25, part.judge.surprise / engine.config.z_ref))
        expected = measured_training(runtime, [sig.token_ids], improved, steps=2, eta=engine.config.eta * scale)
        assert_branch_equal(runtime.store.load_branch_copy("improves"), expected)
        with attach_candidate_delta(backend, runtime.store, "improves", result.version):
            loss = forward_token_losses(backend, sig.token_ids)
        assert result.stats.surprise_mean == pytest.approx(q90(loss))
    else:
        assert trace["disposition"] == "assimilate"
        assert result.stats.use_count == later.stats.use_count + 1
        assert result.lineage.source_root_ids == later.lineage.source_root_ids
        assert result.content_sha256 == later.content_sha256
    assert_binding(engine)


def test_child_starts_at_zero_and_inherits_route(switch_runtime, switch_signature, monkeypatch):
    runtime = switch_runtime
    backend = runtime.backend
    binding = verify_store_binding(runtime.store, switch_signature, None)
    piece = source("Mina Mina left a blue lamp on the shelf.", "child-input")
    sig = signals(runtime, switch_signature, piece.text)
    parent_branch = {path: (a, torch.full_like(b, 0.3)) for path, (a, b) in fresh_branch(runtime).items()}
    parent = put(runtime, sig, "parent", branch=parent_branch, names=(("Mina", 2),), consolidated=True)
    engine = engine_for(runtime, switch_signature, binding=binding, tau_z=-1.0)
    ids = torch.tensor([sig.token_ids])
    with backend.autograd("train") as model, torch.no_grad():
        empty = model(input_ids=ids, use_cache=False).logits.detach().clone()
    installs = []
    original = backend.attach_delta
    initial = []
    initial_logits = []
    train = formation.train_branch

    def spy_attach(name, delta):
        installs.append(name)
        return original(name, delta)

    def spy_train(backend, meter, state, batches, **kwargs):
        initial.append(state)
        with backend.autograd("train") as model, attach(model) as slot, slot.using(state):
            with torch.no_grad():
                logits = model(input_ids=ids, use_cache=False).logits
        initial_logits.append(logits)
        return train(backend, meter, state, batches, **kwargs)

    monkeypatch.setattr(backend, "attach_delta", spy_attach)
    monkeypatch.setattr(formation, "train_branch", spy_train)
    monkeypatch.setattr(runtime.store, "load_branch_copy", lambda *_: pytest.fail("loaded parent for training"))
    start = len(runtime.rows)
    trace = engine.feed_piece(piece).trace
    assert len(initial) == 1
    zero_factors = all(torch.count_nonzero(b) == 0 for a, b in initial[0].values())
    assert (zero_factors, torch.equal(initial_logits[0], empty)) == (True, True)
    assert trace["loads"] == () and all(name == "fast" for name in installs)
    assert trace["route_id"] == engine.route_for("parent")
    (write,) = trace["writes"]
    child = runtime.store.get_meta(write.item_id)
    parent_after = runtime.store.get_meta("parent")
    assert parent_after.lineage.replaced_by == child.item_id
    assert parent_after.content_sha256 == parent.content_sha256 and parent_after.version == parent.version
    assert tensor_sha256(runtime.store._tiers.load_branch_copy("parent")) == tensor_sha256(parent_branch)
    assert engine.route_for(child.item_id) == engine.route_for(parent.item_id)
    assert child.lineage.origin == "child" and child.lineage.parent_item_id == "parent"
    assert child.name_counts == (("Mina", 4),)
    assert write.source_root_ids == tuple(sorted((*parent.lineage.source_root_ids, piece.root_id)))
    assert_writes(runtime, start, forwards=2, steps=2)
    assert_binding(engine)


@pytest.mark.parametrize("increase,kept", [(0.5, False), (0.25, True), (math.nan, False)])
def test_four_token_weighted_probes_gate_update(switch_runtime, switch_signature, monkeypatch, increase, kept):
    runtime = switch_runtime
    binding = verify_store_binding(runtime.store, switch_signature, None)
    new = source("Mina Mina left a blue lamp on the shelf.", "probe-gate")
    sig = signals(runtime, switch_signature, new.text)
    old = put(runtime, sig, "existing", names=(("Mina", 1),))
    old_hash = tensor_sha256(runtime.store.load_branch_copy(old.item_id))
    engine = engine_for(runtime, switch_signature, binding=binding, tau_z=-1.0, delta=0.25)
    expected_tokens = sum(len(runtime.backend.encode(text, template=False)) for _, text in PROBES)
    seen = []
    original = runtime.backend.loglik

    def measure(prefix, continuations):
        (score,) = original(prefix, continuations)
        index = len(seen)
        seen.append((prefix, continuations[0], score.n_tokens))
        extra = increase * expected_tokens if index == 4 else 0.0
        return (Score(-8.0 * score.n_tokens - extra, score.n_tokens),)

    monkeypatch.setattr(runtime.backend, "loglik", measure)
    start = len(runtime.rows)
    trace = engine.feed_piece(new).trace
    assert [(prefix, continuation) for prefix, continuation, _ in seen] == list(PROBES) * 2
    assert len(set(tokens for _, _, tokens in seen)) > 1
    assert_writes(runtime, start, forwards=2, steps=2)
    (write,) = trace["writes"]
    meta = runtime.store.get_meta(old.item_id)
    assert (write.item_id, write.version, write.kept) == (old.item_id, old.version + kept, kept)
    assert trace["rolled_back"] is (not kept)
    assert (meta.content_sha256 == old.content_sha256) is (not kept)
    assert (tensor_sha256(runtime.store.load_branch_copy(old.item_id)) == old_hash) is (not kept)
    assert write.source_root_ids == meta.lineage.source_root_ids
    if kept:
        assert meta.name_counts == (("Mina", 3),) and new.root_id in meta.lineage.source_root_ids
    else:
        assert meta.lineage == old.lineage and meta.stats == old.stats
    assert_binding(engine)


def test_formation_batches_steps_and_preserves_ranked_support(switch_runtime, switch_signature, monkeypatch):
    runtime = switch_runtime
    engine = engine_for(runtime, switch_signature, tau_f=-1.0, m=3)
    grad_scale = 512.0
    gradients = formation._gradients
    clip_gradients = formation._clip
    clipped = []

    def amplify(*args):
        return tuple(grad * grad_scale for grad in gradients(*args))

    def measured_clip(grads, limit):
        result, ratio = clip_gradients(grads, limit)
        clipped.append((limit, ratio))
        return result, ratio

    monkeypatch.setattr(formation, "_gradients", amplify)
    monkeypatch.setattr(formation, "_clip", measured_clip)
    pieces = [source(text, f"member-{i}") for i, text in enumerate(
        (B, "Ivo Ivo.", "Ivo brought the crate and set it on the shelf."), 1,
    )]
    for i, piece in enumerate(pieces[:-1]):
        trace = engine.feed_piece(piece).trace
        assert len(trace["replies"]) == (i == 0)
    (pending,) = engine.pending_buffers
    start = len(runtime.rows)
    trace = engine.feed_piece(pieces[-1]).trace
    assert trace["disposition"] == "form_commit" and trace["route_id"] == pending.route_id
    assert not trace["judged"][0].opened_buffer and trace["replies"] == ()
    (write,) = trace["writes"]
    assert write.kept and write.version == 1 and write.steps == engine.config.n_f
    assert_writes(runtime, start, forwards=6, steps=2)
    assert len(clipped) == 2 and all(limit == 1.0 and ratio > 0 for limit, ratio in clipped)
    assert sum(row["call_kind"] == "loglik" for row in rows(runtime, start, "call")) == 8
    meta = runtime.store.get_meta(write.item_id)
    assert meta.layer == "resident" and meta.lineage.origin == "formation"
    assert meta.lineage.source_root_ids == tuple(sorted(piece.root_id for piece in pieces))
    assert meta.name_counts == (("Ivo", 4),)
    assert engine.pending_buffers == ()
    assert engine.route_for(meta.item_id) == pending.route_id
    measured = [signals(runtime, switch_signature, piece.text) for piece in pieces]
    expected_key = functional.normalize(torch.stack([signal.key for signal in measured]).double().mean(dim=0), dim=0)
    torch.testing.assert_close(meta.key_tensor(), expected_key.float())
    support = []
    for path in sorted(measured[0].ffn_abs_sums):
        means = sum(signal.ffn_abs_sums[path].double() for signal in measured) / sum(
            signal.ffn_token_count for signal in measured
        )
        order = tuple(sorted(range(means.numel()), key=lambda i: (-means[i].item(), i))[:64])
        support.append((path, order))
    assert meta.active_support == tuple(support)
    assert any(indices != tuple(sorted(indices)) for _, indices in support)
    expected = measured_training(
        runtime, [signal.token_ids for signal in measured], fresh_branch(runtime, engine.config.init_seed),
        steps=engine.config.n_f, eta=engine.config.eta, grad_scale=grad_scale,
    )
    assert_branch_equal(runtime.store.load_branch_copy(meta.item_id), expected)
    with attach_candidate_delta(runtime.backend, runtime.store, meta.item_id, meta.version):
        tail = [q90(forward_token_losses(runtime.backend, signal.token_ids)) for signal in measured]
    mean = math.fsum(tail) / len(tail)
    assert meta.stats.accepted_count == len(tail)
    assert meta.stats.surprise_mean == pytest.approx(mean)
    assert meta.stats.surprise_m2 == pytest.approx(sum((value - mean)**2 for value in tail))
    assert meta.stats.last_used_step == 3 and runtime.store.current_step == 3
    assert_binding(engine)


def test_mixed_contexts_keep_roots_and_resume_a(switch_runtime, switch_signature):
    runtime = switch_runtime
    engine = engine_for(runtime, switch_signature, tau_f=separation(runtime, switch_signature), m=2)
    a1, a2, a3 = (source(A, f"a-{i}") for i in range(3))
    b1, b2 = (source(B, f"b-{i}") for i in range(2))
    c1 = source(C, "c-1")
    first = engine.feed_piece(a1).trace
    formed_a = engine.feed_piece(a2).trace
    (a_write,) = formed_a["writes"]
    assert first["route_id"] == formed_a["route_id"]
    first_b = engine.feed_piece(b1).trace
    resumed = engine.feed_piece(a3).trace
    assert resumed["disposition"] == "assimilate" and resumed["route_id"] == formed_a["route_id"]
    assert runtime.store.get_meta(a_write.item_id).lineage.source_root_ids == tuple(sorted((a1.root_id, a2.root_id)))
    first_c = engine.feed_piece(c1).trace
    assert [[member.root_id for member in buffer.members] for buffer in engine.pending_buffers] == [
        [b1.root_id], [c1.root_id],
    ]
    assert first_b["route_id"] != first_c["route_id"]
    formed_b = engine.feed_piece(b2).trace
    (b_write,) = formed_b["writes"]
    assert b_write.source_root_ids == tuple(sorted((b1.root_id, b2.root_id)))
    assert formed_b["route_id"] == first_b["route_id"]
    (c_write,) = engine.end_feed().trace["writes"]
    assert c_write.source_root_ids == (c1.root_id,) and engine.route_for(c_write.item_id) == first_c["route_id"]
    start = len(runtime.rows)
    step = runtime.store.current_step
    assert engine.end_feed().trace["writes"] == ()
    assert runtime.rows[start:] == () and runtime.store.current_step == step


def test_doc_parts_are_preflighted_numbered_and_deduplicated(switch_runtime, switch_signature):
    runtime = switch_runtime
    engine = engine_for(runtime, switch_signature, tau_f=separation(runtime, switch_signature))
    invalid = source(f"{B}\n\n{'word ' * (runtime.backend.spec.served_w + 1)}.", "long", "doc")
    start = len(runtime.rows)
    with pytest.raises(FormatError, match="served context"):
        engine.feed_piece(invalid)
    assert runtime.rows[start:] == () and runtime.store.current_step == 0
    doc = source(f"{B}\n\n{C}", "doc", "doc")
    trace = engine.feed_piece(doc).trace
    assert [(j.part, j.root_id) for j in trace["judged"]] == [(1, doc.root_id), (2, doc.root_id)]
    assert [p.store_step for p in trace["parts"]] == [1, 2]
    assert [p.call_span.stop - p.call_span.start for p in trace["parts"]] == [1, 1]
    assert [b.members[0].text for b in engine.pending_buffers] == [B, C]
    assert len({j.buffer_id for j in trace["judged"]}) == len(trace["replies"]) == 2
    calls = rows(runtime, start, "call")
    assert trace["tflop"] == math.fsum(row["tflop_est"] for row in calls)
    before = len(runtime.rows)
    assert engine.feed_piece(doc).trace["judged"] == () and runtime.rows[before:] == ()
    assert runtime.store.current_step == 2
    assert [w.source_root_ids for w in engine.end_feed().trace["writes"]] == [(doc.root_id,), (doc.root_id,)]


def test_answer_attribution_reverse_late_ambiguous_and_duplicate(switch_runtime, switch_signature):
    runtime = switch_runtime
    engine = engine_for(runtime, switch_signature, tau_f=separation(runtime, switch_signature))
    b = source(B, "first")
    c = source(C, "second")
    b_trace = engine.feed_piece(b).trace
    c_trace = engine.feed_piece(c).trace
    reply = answer("IVO moved the crate twice.")
    result = engine.feed_piece(reply).trace
    assert result["piece_id"] is None and result["route_id"] == b_trace["route_id"]
    assert result["answer_status"] == "matched" and result["judged"] == () and result["replies"] == ()
    assert result["disposition"] == "form_commit"
    (write,) = result["writes"]
    assert write.source_root_ids == tuple(sorted((b.root_id, reply.root_id)))
    assert runtime.store.get_meta(write.item_id).lineage.origin == "script_reply"
    assert [b.route_id for b in engine.pending_buffers] == [c_trace["route_id"]]
    start = len(runtime.rows)
    ambiguous = engine.feed_piece(answer("Ivo and Ada both saw it.")).trace
    assert ambiguous["answer_status"] == "unattributed" and ambiguous["writes"] == ()
    assert engine.feed_piece(reply).trace["writes"] == ()
    late = engine.feed_piece(answer("Ivo confirmed the crate.")).trace
    assert late["answer_status"] == "late" and late["route_id"] == b_trace["route_id"]
    assert late["writes"] == () and runtime.rows[start:] == ()
    explicit = answer("Ivo corrected the shelf location.")
    chosen = engine.feed_piece(explicit, buffer_id=c_trace["judged"][0].buffer_id).trace
    assert chosen["route_id"] == c_trace["route_id"]
    assert chosen["writes"][0].source_root_ids == tuple(sorted((c.root_id, explicit.root_id)))
    assert runtime.store.current_step == 2 and engine.pending_buffers == ()


def test_answer_seed_and_late_leave_observation_clock_unchanged(switch_runtime, switch_signature):
    runtime = switch_runtime
    engine = engine_for(runtime, switch_signature)
    seed = answer("Mina left a blue lamp on the shelf.")
    trace = engine.feed_piece(seed).trace
    assert trace["answer_status"] == "seed" and trace["disposition"] == "form_commit"
    assert trace["judged"] == () and trace["replies"] == ()
    assert engine.pending_buffers == () and runtime.store.current_step == 0
    (write,) = trace["writes"]
    assert write.source_root_ids == (seed.root_id,)
    assert runtime.store.get_meta(write.item_id).lineage.origin == "script_reply"
    start = len(runtime.rows)
    assert engine.feed_piece(seed).trace["writes"] == ()
    assert engine.feed_piece(answer("Mina saw a note.")).trace["answer_status"] == "late"
    assert engine.feed_piece(answer("there was a note.")).trace["answer_status"] == "unattributed"
    assert runtime.rows[start:] == () and runtime.store.item_count == 1


def test_ambiguous_recent_items_do_not_seed_a_new_buffer(switch_runtime, switch_signature):
    runtime = switch_runtime
    binding = verify_store_binding(runtime.store, switch_signature, None)
    for index, text in enumerate((B, C)):
        put(runtime, signals(runtime, switch_signature, text), f"historical-{index}", names=(("Ivo", 1),))
    engine = engine_for(runtime, switch_signature, binding=binding)
    start = len(runtime.rows)
    trace = engine.feed_piece(answer("Ivo confirmed it.")).trace
    assert trace["answer_status"] == "unattributed" and trace["writes"] == ()
    assert engine.pending_buffers == () and runtime.store.item_count == 2
    assert runtime.rows[start:] == () and runtime.store.current_step == 2


def test_buffer_fit_ties_keep_opening_order_and_zero_mean_stays_pending(
    switch_runtime, switch_signature, monkeypatch,
):
    runtime = switch_runtime
    engine = engine_for(runtime, switch_signature, tau_f=-1.0, m=2)
    base = signals(runtime, switch_signature, B)
    first, second = torch.eye(base.key.numel())[:2]
    part = PiecePart("key", canon.root_id("key", B), 1, B, base.token_ids)
    member = formation.FormationMember.from_signals(part, replace(base, key=first))
    older = formation.FormationBuffer("older", "route-older").append(member)
    younger = formation.FormationBuffer("younger", "route-younger").append(replace(member, key=second))
    middle = functional.normalize(first + second, dim=0)
    assert formation.best_buffer((older, younger), middle, 0.5).buffer_id == "older"
    assert formation.best_buffer((older.append(replace(member, key=-second)), younger), middle, 0.5) == younger

    actual = decision.extract_baseline_signals
    keys = iter((first, -first))

    def controlled_key(*args):
        return replace(actual(*args), key=next(keys))

    monkeypatch.setattr(decision, "extract_baseline_signals", controlled_key)
    engine.feed_piece(source(B, "positive"))
    start = len(runtime.rows)
    result = engine.feed_piece(source(B, "negative")).trace
    assert result["rolled_back"] and result["writes"] == ()
    assert len(rows(runtime, start, "call")) == 1 and runtime.store.item_count == 0
    assert engine.pending_buffers[0].observed_count == 2


def test_reply_count_matches_buffer_opening(switch_runtime, switch_signature):
    runtime = switch_runtime
    engine = engine_for(runtime, switch_signature)
    opened = engine.feed_piece(source(B, "open")).trace
    joined = engine.feed_piece(source(B, "join")).trace
    assert [len(t["replies"]) for t in (opened, joined)] == [int(t["judged"][0].opened_buffer) for t in (opened, joined)]
    assert opened["judged"][0].buffer_id == joined["judged"][0].buffer_id
    (opening,) = opened["replies"]
    assert check_reply(opening.reply.text, opening.reply.answer_fields()["ask_back_struct"]).kind == "clean"
    assert opening.source_root_ids == ()


@pytest.mark.parametrize(
    "label,consolidated,generated,kind,attempts",
    [
        ("Mina", False, "ochre", "estimate", 1),
        ("Mina", False, "ochre and teal", "askback", 1),
        ("Mina", True, "ochre", "askback", 0),
        ("Mina " * 260 + "Mina", False, "ochre", "askback", 0),
        ("not stated", False, "ochre", "clean", 0),
    ],
)
def test_opening_reply_uses_only_an_eligible_label_and_short_estimate(
    switch_runtime, switch_signature, monkeypatch, label, consolidated, generated, kind, attempts,
):
    runtime = switch_runtime
    binding = verify_store_binding(runtime.store, switch_signature, None)
    sig = signals(runtime, switch_signature, B)
    put(runtime, sig, "neighbor", key=-sig.key, names=((label, 1),), consolidated=consolidated)
    engine = engine_for(runtime, switch_signature, binding=binding)
    original = runtime.backend.generate
    calls = []

    def generate(prompt, **kwargs):
        calls.append(kwargs)
        assert "fast" in runtime.backend._deltas.names
        return replace(original(prompt, **kwargs), text=generated)

    monkeypatch.setattr(runtime.backend, "generate", generate)
    trace = engine.feed_piece(source(B, "uncertain")).trace
    assert len(calls) == attempts
    assert all(call["max_new_tokens"] == 16 for call in calls)
    assert len(trace["loads"]) == (not consolidated) + attempts
    (outcome,) = trace["replies"]
    assert outcome.source_root_ids == () and outcome.reply.kind == kind
    assert check_reply(outcome.reply.text, outcome.reply.answer_fields()["ask_back_struct"]) == outcome.reply
    assert "fast" not in runtime.backend._deltas.names
    assert make_reply("Mina", " Mina. ").kind == "askback"


def test_probes_are_preflighted_without_forward(switch_runtime, switch_signature):
    runtime = switch_runtime
    start = len(runtime.rows)
    with pytest.raises(FormatError, match="hash"):
        engine_for(runtime, switch_signature, probe_sha256="0" * 64)
    with pytest.raises(FormatError, match="four"):
        engine_for(runtime, switch_signature, probe_pairs=PROBES[:3])
    large = PROBES[:3] + (("word " * runtime.backend.spec.served_w, "blue"),)
    with pytest.raises(FormatError, match="served context"):
        engine_for(runtime, switch_signature, probe_pairs=large, probe_sha256=canon.hash_obj([list(p) for p in large]))
    assert runtime.rows[start:] == () and runtime.store.current_step == 0


def test_rejected_buffer_uses_live_roots_and_retries_past_threshold(
    switch_runtime, switch_signature, monkeypatch,
):
    runtime = switch_runtime
    engine = engine_for(runtime, switch_signature, m=2, delta=0.0)
    first, second, third = (source(B, f"retry-{i}") for i in range(3))
    original = runtime.backend.loglik
    calls = 0

    def refuse_after(prefix, continuations):
        nonlocal calls
        (score,) = original(prefix, continuations)
        calls += 1
        return (replace(score, ll_sum=-score.n_tokens * (9.0 if calls > 4 else 8.0)),)

    engine.feed_piece(first)
    monkeypatch.setattr(runtime.backend, "loglik", refuse_after)
    trace = engine.feed_piece(second).trace
    assert calls == 8 and trace["rolled_back"] and trace["disposition"] == "form_pending"
    (write,) = trace["writes"]
    assert (write.item_id, write.version, write.kept, write.steps) == (None, None, False, 2)
    assert write.source_root_ids == tuple(sorted((first.root_id, second.root_id)))
    assert runtime.store.item_count == 0 and engine.pending_buffers[0].observed_count == 2
    monkeypatch.setattr(runtime.backend, "loglik", original)
    engine.config = replace(engine.config, delta=10.0)
    trace = engine.feed_piece(third).trace
    assert trace["disposition"] == "form_commit" and trace["replies"] == ()
    assert trace["writes"][0].source_root_ids == tuple(sorted((first.root_id, second.root_id, third.root_id)))


def test_add_failure_preserves_buffer_until_publication(switch_runtime, switch_signature, monkeypatch):
    runtime = switch_runtime
    engine = engine_for(runtime, switch_signature, m=2)
    first, second = source(B, "one"), source(B, "two")
    opened = engine.feed_piece(first).trace
    add = runtime.store.add_item

    def fail(*args, **kwargs):
        assert kwargs["apply_ld7"] is False
        raise ContractError(INTERNAL, "publication interrupted")

    monkeypatch.setattr(runtime.store, "add_item", fail)
    with pytest.raises(ContractError, match="publication interrupted"):
        engine.feed_piece(second)
    assert runtime.store.item_count == 0
    assert [b.buffer_id for b in engine.pending_buffers] == [opened["judged"][0].buffer_id]
    assert [m.root_id for m in engine.pending_buffers[0].members] == [first.root_id, second.root_id]
    assert_binding(engine)
    monkeypatch.setattr(runtime.store, "add_item", add)
    (write,) = engine.end_feed().trace["writes"]
    assert runtime.store.item_count == 1 and write.kept
    assert write.source_root_ids == tuple(sorted((first.root_id, second.root_id)))
    assert engine.route_for(write.item_id) == opened["route_id"]
    assert engine.pending_buffers == ()
    start = len(runtime.rows)
    assert engine.feed_piece(second).trace["writes"] == ()
    assert engine.end_feed().trace["writes"] == () and runtime.rows[start:] == ()


def test_end_feed_resumes_only_uncommitted_buffers(switch_runtime, switch_signature, monkeypatch):
    runtime = switch_runtime
    engine = engine_for(runtime, switch_signature, tau_f=separation(runtime, switch_signature))
    b, c = source(B, "end-b"), source(C, "end-c")
    bt, ct = (engine.feed_piece(piece).trace for piece in (b, c))
    original = runtime.store.add_item
    tried = []

    def fail_once(item, **kwargs):
        tried.append(item.lineage.source_root_ids)
        if len(tried) == 2:
            raise ContractError(INTERNAL, "second publication interrupted")
        return original(item, **kwargs)

    monkeypatch.setattr(runtime.store, "add_item", fail_once)
    start = len(runtime.rows)
    with pytest.raises(ContractError, match="second publication interrupted"):
        engine.end_feed()
    assert [write.source_root_ids for write in engine.last_change.trace["writes"] if write.kept] == [(b.root_id,)]
    assert len(rows(runtime, start, "write")) == 4
    assert [buffer.route_id for buffer in engine.pending_buffers] == [ct["route_id"]]
    start = len(runtime.rows)
    (write,) = engine.end_feed().trace["writes"]
    assert [row["steps"] for row in rows(runtime, start, "write")] == [1, 1]
    assert write.source_root_ids == (c.root_id,)
    assert tried == [(b.root_id,), (c.root_id,), (c.root_id,)]
    assert runtime.store.item_count == 2 and runtime.store.current_step == 2
    assert {engine.route_for(item_id) for item_id in runtime.store.item_ids()} == {bt["route_id"], ct["route_id"]}


@pytest.mark.parametrize("mode", ["formation", "existing", "child"])
def test_completed_updates_are_metered_before_autograd_exit_budget(
    switch_runtime, switch_signature, monkeypatch, mode,
):
    runtime = switch_runtime
    options = {"m": 1}
    if mode != "formation":
        binding = verify_store_binding(runtime.store, switch_signature, None)
        put(runtime, signals(runtime, switch_signature, B), "parent", consolidated=mode == "child")
        options.update(binding=binding, tau_z=-1.0)
    engine = engine_for(runtime, switch_signature, **options)
    old = runtime.store.digest_part()
    handle = runtime.backend.autograd
    charged = runtime.meter.write_step

    @contextmanager
    def stop_at_exit(call_kind):
        start = len(runtime.rows)
        with handle(call_kind) as model:
            yield model
        if any(row["n_backward"] for row in rows(runtime, start, "call")):
            assert [row["steps"] for row in rows(runtime, start, "write")] == [1, 1]
            raise ContractError(BUDGET_EXCEEDED, "autograd exit")

    def write_step(call_kind, *, steps):
        assert runtime.backend._autograd is not None
        charged(call_kind, steps=steps)

    monkeypatch.setattr(runtime.backend, "autograd", stop_at_exit)
    monkeypatch.setattr(runtime.meter, "write_step", write_step)
    start = len(runtime.rows)
    with pytest.raises(ContractError) as raised:
        engine.feed_piece(source(B, "budget"))
    assert raised.value.code == BUDGET_EXCEEDED
    assert runtime.store.digest_part() == old
    assert_writes(runtime, start, forwards=2, steps=2)
    assert "fast" not in runtime.backend._deltas.names
    if mode == "formation":
        assert len(engine.pending_buffers) == 1
    assert_binding(engine)


def test_loss_and_gradient_aborts_charge_no_unfinished_update(
    switch_runtime, switch_signature, monkeypatch,
):
    runtime = switch_runtime
    engine = engine_for(runtime, switch_signature, m=1)
    cross_entropy = functional.cross_entropy
    grad = torch.autograd.grad
    state = {"failure": "loss"}

    def maybe_bad_loss(*args, **kwargs):
        value = cross_entropy(*args, **kwargs)
        return value * math.nan if state["failure"] == "loss" else value

    def maybe_bad_grad(*args, **kwargs):
        gradients = grad(*args, **kwargs)
        return (gradients[0] * math.nan, *gradients[1:]) if state["failure"] == "gradient" else gradients

    monkeypatch.setattr(functional, "cross_entropy", maybe_bad_loss)
    monkeypatch.setattr(torch.autograd, "grad", maybe_bad_grad)
    for failure in ("loss", "gradient"):
        state["failure"] = failure
        start = len(runtime.rows)
        result = engine.feed_piece(source(B, f"bad-{failure}")).trace
        assert result["rolled_back"] and result["writes"] == ()
        assert rows(runtime, start, "write") == [] and runtime.store.item_count == 0


@pytest.mark.parametrize("emit_second", [False, True])
def test_policy_failure_records_only_metered_moves_and_never_relearns(
    switch_runtime, switch_signature, tmp_path, monkeypatch, emit_second,
):
    runtime = switch_runtime
    runtime.store = SchemaStore(tmp_path / "bounded", StorePolicy(k_res=1, archive_after_idle=20))
    binding = verify_store_binding(runtime.store, switch_signature, None)
    sig = signals(runtime, switch_signature, B)
    put(runtime, sig, "inactive-a", key=-sig.key)
    put(runtime, sig, "inactive-b", key=-sig.key)
    put(runtime, sig, "active")
    engine = engine_for(runtime, switch_signature, binding=binding, tau_z=-1.0)
    original = runtime.meter.store_move
    accepted = []

    def fail_second(**move):
        if accepted:
            if emit_second:
                original(**move)
            raise ContractError(BUDGET_EXCEEDED, "second move")
        original(**move)
        accepted.append(move)

    monkeypatch.setattr(runtime.meter, "store_move", fail_second)
    experience = source(B, "policy-failure")
    start = len(runtime.rows)
    with pytest.raises(ContractError) as raised:
        engine.feed_piece(experience)
    assert raised.value.code == BUDGET_EXCEEDED
    published = runtime.store.get_meta("active")
    assert published.version == 2 and experience.root_id in published.lineage.source_root_ids
    assert [entry.item_id for entry in runtime.store.chain if entry.event == "move"] == ["inactive-a", "inactive-b"]
    moves = engine.last_change.trace["store_moves"]
    assert [move.item_id for move in moves] == (["inactive-a", "inactive-b"] if emit_second else ["inactive-a"])
    for movement, row in zip(moves, rows(runtime, start, "store"), strict=True):
        assert movement.version == 1
        assert (movement.source, movement.target, movement.moved_bytes, movement.wall_ms) == (
            row["source"], row["target"], row["moved_bytes"], row["wall_ms"],
        )
    assert engine.last_change.trace["writes"][0].kept
    assert_writes(runtime, start, forwards=2, steps=2)
    assert_binding(engine)
    start = len(runtime.rows)
    assert engine.feed_piece(experience).trace["writes"] == ()
    assert runtime.rows[start:] == () and runtime.store.get_meta("active") == published
    assert engine.last_change.trace["store_moves"] == ()

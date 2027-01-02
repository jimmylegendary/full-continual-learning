"""Real CPU journey, record projection, reply integrity, and cold-import gates."""

from __future__ import annotations

import math
import os
import ast
import inspect
import shutil
import subprocess
import sys
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

import pytest
import torch

from fcl.contracts import canon
from fcl.contracts.adapter import SourcePiece
from fcl.contracts.clock import SegmentClock
from fcl.contracts.errors import BAD_REQUEST, BUDGET_EXCEEDED, INTERNAL, ContractError, FormatError
from fcl.contracts.files import ItemRecord, Nearest, Question
from fcl.contracts.ledger import parse_metrics
from fcl.contracts.meter import MeterContext, MeterRecorder
from fcl.contracts.matching import classify, extract_answer_line
from fcl.contracts.scoring import Prediction, RunState, match_prediction
from fcl.model.contracts.ask_reply import check_reply, parse_reply
from fcl.model.contracts.arms import DEFINITION_SHA256
from fcl.model.contracts.record_checks import check_against_ledger, check_records
from fcl.model.contracts.records import encode_record, parse_records
from fcl.model.fast.attach import attach
from fcl.model.fast.branch import BranchSpec, down_projections, init_branch
from fcl.model.fast.write import write_steps
from fcl.model.store import SchemaItem, SchemaLineage, SchemaStats, SchemaStore, StorePolicy, count_names
from fcl.model.switch import formation as formation_module
from fcl.model.switch import trace as trace_module
from fcl.model.switch.question import SwitchBundle, SwitchConfig
from fcl.model.switch.signals import extract_baseline_signals, verify_store_binding
from tests.p1.model_switch.conftest import CORPUS, switch_runtime as runtime_fixture


PROBES = (
    ("The door was open.", "blue"),
    ("The tray was empty.", "A small lamp"),
    ("The boat was waiting.", "the pier"),
    ("The floor was clean.", "four shells by the hall"),
)
QUIET_TEXT = "a small stone rests beside the gate."


def _piece(text: str, piece_id: str) -> SourcePiece:
    return SourcePiece(canon.root_id(piece_id, text), "obs", text, piece_id)


def _config(signature, *, tau_f, tau_z, tau_g, delta, m=3):
    config = SwitchConfig(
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
        delta=delta,
        n_f=2,
        m=m,
        tau_f_q=-1.0,
        tau_a=-0.05,
    )
    return trace_module.canonicalize_config(config)


def _open_prep(runtime):
    context = MeterContext(
        origin="observed",
        model_requested=runtime.backend.spec.model_id,
        model_responded=runtime.backend.spec.model_id,
        context_limit=runtime.backend.spec.served_w,
    )
    clock = SegmentClock("switch-test")
    meter = MeterRecorder(clock, runtime._metrics.append, context)
    runtime.clock = clock
    runtime.meter = meter
    runtime.backend._meter = meter
    clock.open("prep")


def _trained_branch(runtime, token_ids, *, steps, eta):
    with runtime.backend.autograd("train") as model, attach(
        model, BranchSpec(), init_seed=37
    ) as slot:
        branch, record = write_steps(
            model, slot, slot.state, token_ids, steps, eta,
        )
    assert len(record.clip_ratios) == steps, "seed branch uses measured training updates"
    return branch


def _seed_item(runtime, item_id, signal, branch, *, names, key=None):
    runtime.store.add_item(
        SchemaItem(
            item_id=item_id,
            version=1,
            layer="resident",
            key=signal.key if key is None else key,
            active_support=signal.support,
            name_counts=names,
            stats=SchemaStats(),
            lineage=SchemaLineage(source_root_ids=(canon.sha256_hex(item_id.encode()),)),
            branch=branch,
        ),
        step=runtime.store.current_step + 1,
        apply_ld7=False,
    )


def _snapshot_engine(runtime, config, archive_path, item_id, policy):
    store = SchemaStore(archive_path, policy)
    binding = verify_store_binding(store, config.signature, None)
    matrices = down_projections(runtime.backend._model)
    key = torch.zeros(runtime.backend.shape.hidden, dtype=torch.float32)
    key[0] = 1.0
    item = SchemaItem(
        item_id=item_id,
        version=1,
        layer="archived",
        key=key,
        active_support=tuple(
            sorted((matrix.path, tuple(range(min(64, matrix.in_dim)))) for matrix in matrices)
        ),
        name_counts=(),
        stats=SchemaStats(),
        lineage=SchemaLineage(source_root_ids=(canon.sha256_hex(item_id.encode()),)),
        branch=init_branch(BranchSpec(), matrices, init_seed=37),
    )
    store.add_item(item, step=1, apply_ld7=False)
    binding = replace(binding, store_digest_sha256=canon.hash_obj(store.digest_part()))
    return trace_module.SwitchEngine(
        runtime.backend,
        config,
        SwitchBundle(store, binding),
        meter=runtime.meter,
        clock=runtime.clock,
        observe_calls=runtime.observe_calls,
        observe_rows=lambda: runtime.rows,
    )


def _engine(runtime, config, binding=None):
    if binding is None:
        binding = verify_store_binding(runtime.store, config.signature, None)
    return trace_module.SwitchEngine(
        runtime.backend,
        config,
        SwitchBundle(runtime.store, binding),
        meter=runtime.meter,
        clock=runtime.clock,
        observe_calls=runtime.observe_calls,
        observe_rows=lambda: runtime.rows,
    )


def _close_segment(runtime):
    runtime._metrics.append(runtime.clock.close())


def _feed(engine, runtime, piece, *, buffer_id=None):
    with runtime.meter.feeding(piece.root_id, piece.piece_id):
        change = engine.feed_piece(piece, buffer_id=buffer_id)
        runtime.meter.state(change.size)
    return change


def _end_feed(engine, runtime, *, state: bool):
    change = engine.end_feed()
    if state:
        runtime.meter.state(change.size)
    return change


def _roundtrip_metrics(rows, path):
    expected = [dict(row) for row in rows]
    path.write_bytes(b"".join(canon.json_bytes(row) + b"\n" for row in expected))
    actual = parse_metrics(path.read_bytes())
    assert actual == expected, "metrics.jsonl bytes round trip"
    return actual


def _force_generations(runtime, plans):
    """Give real greedy decoding fixed token logits while keeping the model forward."""
    backend = runtime.backend
    tokenizer = backend._tokenizer
    eos = tokenizer.eos_token_id
    vocabulary = len(tokenizer)
    prepared = []
    for text, margin in plans:
        ids = (*tokenizer.encode(text, add_special_tokens=False), eos)
        prepared.append((ids, float(margin)))

    generation_index = 0
    step_index = 0

    def force_logits(_module, _args, kwargs, output):
        nonlocal generation_index, step_index
        if kwargs.get("use_cache") is not True:
            return output
        assert generation_index < len(prepared), "unexpected generation call in smoke path"
        ids, margin = prepared[generation_index]
        assert step_index < len(ids), "generation passed its fixed end token"
        token_id = ids[step_index]
        competitor = (token_id + 1) % vocabulary
        with torch.no_grad():
            output.logits.fill_(-60.0)
            output.logits[..., competitor] = 0.0
            output.logits[..., token_id] = margin
        step_index += 1
        if token_id == eos:
            generation_index += 1
            step_index = 0
        return output

    return backend._model.register_forward_hook(force_logits, with_kwargs=True)


def _unknown_item(item_id: str, question: str, name: str | None, value: str | None):
    cell = "obs/near"
    return ItemRecord(
        item_id=item_id,
        world_id="fixture-world",
        type="unknown",
        subtype="near",
        family="F1",
        value_domain="color",
        question=question,
        options=("not stated",),
        gold="not stated",
        option_types=("hold",),
        evidence_stmts=(),
        superseded_stmts=(),
        anti_stmts=(),
        hops=0,
        gap_class=None,
        n_sim=None,
        position_bin=None,
        band=1,
        case_q="direct",
        answerable=False,
        nearest=None if name is None else Nearest("person", name, value),
        valid_cells=(cell,),
        gold_by_cell={cell: "not stated"},
    )


def _assert_c4(answer, question: Question, *, name: str | None, value: str | None, kind: str):
    parsed = parse_reply(answer.raw_text)
    assert check_reply(answer.raw_text, answer.ask_back_struct) == parsed, "reply struct round trip"
    assert answer.answer_line == extract_answer_line(answer.raw_text), "reply answer line"
    if kind == "estimate":
        assert answer.raw_text.count("\n") == 1, "estimate keeps both reply lines"
    item = _unknown_item(question.item_id, question.question, name, value)
    direct = classify(item, answer.raw_text, () if name is None else (name,))
    prediction = Prediction(
        item_id=question.item_id,
        tier="near",
        raw_text=answer.raw_text,
        retry_texts=answer.retry_texts,
        response_kind=answer.response_kind,
        logprobs_by_option=None,
        ask_back_struct=answer.ask_back_struct,
    )
    scored = match_prediction(
        item,
        prediction,
        () if name is None else (name,),
        RunState("run-1", "gen", "obs", "PASS", 0, world_hash=canon.sha256_hex(b"fixture-world")),
    )
    assert (direct.category, direct.subcategory) == ("hold_appropriate", f"hold_{kind}"), "direct C4 class"
    assert scored is not None and (scored.category, scored.subcategory) == (
        "hold_appropriate", f"hold_{kind}"
    ), "scorer C4 class"


def _attempt_confidence(attempt):
    values = attempt["valid_logprobs"]
    return None if not values else math.fsum(values) / len(values)


def _metric_call_by_index(rows):
    return {
        row["call_index"]: row
        for row in rows
        if row["row_type"] == "call" and row["call_kind"] == "generate"
    }


def _check_attempt_joins(runtime, answer, question: Question, ask_index: int):
    attempts = answer.trace["attempts"]
    rows_by_index = _metric_call_by_index(runtime.rows)
    span = answer.trace["call_span"]
    span_rows = runtime.observe_calls(span["start"], span["stop"])
    assert [row["call_index"] for row in span_rows] == list(range(span["start"], span["stop"])), "question call span is complete"
    assert [row["call_kind"] for row in span_rows] == ["hidden"] + ["generate"] * len(attempts), "question span has one signature call plus attempts"
    span_tflop = trace_module._sum_tflops(span_rows)
    assert answer.trace["tflop"] == pytest.approx(span_tflop), "question span tflop matches its call range"
    generate_rows = [row for row in runtime.rows if row["row_type"] == "call" and row["call_kind"] == "generate"]
    raw_rows = [row for row in runtime.raw if row["call_kind"] == "generate"]
    assert len(generate_rows) == len(raw_rows), "raw sink count matches generated call count"
    raw_by_index = {
        call["call_index"]: raw
        for call, raw in zip(generate_rows, raw_rows, strict=True)
    }
    for attempt in attempts:
        start, stop = attempt["call_index_start"], attempt["call_index_stop"]
        assert stop == start + 1 and start in rows_by_index, "attempt has one metered generate call"
        call = rows_by_index[start]
        raw = raw_by_index[start]
        assert attempt["ask_index"] == ask_index and call["ask_index"] == ask_index, "attempt ask_index joins ledger"
        assert call["retry_index"] == attempt["retry_index"], "retry index joins ledger"
        assert tuple(raw["token_ids"]) == tuple(attempt["token_ids"]), "raw token bytes join attempt"
        assert raw["prompt_sha256"] == attempt["prompt_sha256"], "raw prompt hash joins attempt"
        assert raw["text"] == attempt["raw_text"], "raw generated text joins attempt"
        tops = raw["top_logprobs"]
        assert [top[0][0] for top in tops] == list(attempt["token_ids"]), "greedy token ids are top one"
        eos = runtime.backend._tokenizer.eos_token_id
        decoded_ids = list(attempt["token_ids"][:-1] if attempt["token_ids"][-1] == eos else attempt["token_ids"])
        decoded = runtime.backend._tokenizer.decode(
            decoded_ids, skip_special_tokens=True, clean_up_tokenization_spaces=False
        ).lstrip()
        assert decoded == attempt["raw_text"], "independent token decode matches raw text"
        top_values = tuple(top[0][1] for top in tops)
        expected = top_values[:-1] if attempt["token_ids"][-1] == eos else top_values
        assert tuple(attempt["valid_logprobs"]) == pytest.approx(expected), "confidence uses valid token rows"
        assert call["item_or_piece_id"] == question.item_id, "attempt call is scoped to this question"


def test_cpu_trace_records_question_roundtrip_and_bundle_restore(
    switch_runtime, switch_signature, tmp_path,
):
    runtime = switch_runtime
    runtime.store = SchemaStore(tmp_path / "archive", StorePolicy(k_res=1, archive_after_idle=1))
    _open_prep(runtime)
    texts = (CORPUS[0], CORPUS[1], CORPUS[2], QUIET_TEXT)
    signals = {
        text: extract_baseline_signals(
            runtime.backend, switch_signature, runtime.backend.encode(text, template=True)
        )
        for text in texts
    }
    branch_a = _trained_branch(runtime, signals[CORPUS[0]].token_ids, steps=3, eta=0.3)
    branch_b = _trained_branch(runtime, signals[CORPUS[1]].token_ids, steps=1, eta=0.15)
    pairwise = [
        float(torch.nn.functional.cosine_similarity(signals[left].key, signals[right].key, dim=0))
        for index, left in enumerate(texts[:3])
        for right in texts[:index]
    ]
    tau_f = 0.896614
    assert max(
        float(torch.nn.functional.cosine_similarity(signals[QUIET_TEXT].key, signals[text].key, dim=0))
        for text in texts[:3]
    ) < tau_f, "nameless query seed stays outside the feed matching threshold"
    assert max(pairwise) == pytest.approx(0.793228, abs=2e-6), "fixed key separation matches CPU calibration"
    config = _config(
        switch_signature,
        tau_f=tau_f,
        tau_z=6.006744,
        tau_g=-0.01,
        delta=0.0001,
        m=3,
    )
    binding = verify_store_binding(runtime.store, config.signature, None)
    _seed_item(runtime, "seed-a", signals[CORPUS[0]], branch_a, names=count_names(CORPUS[0]))
    _seed_item(runtime, "seed-b", signals[CORPUS[1]], branch_b, names=count_names(CORPUS[1]))
    _seed_item(
        runtime,
        "seed-quiet",
        signals[QUIET_TEXT],
        init_branch(BranchSpec(), down_projections(runtime.backend._model), init_seed=37),
        names=(),
    )
    binding = replace(binding, store_digest_sha256=canon.hash_obj(runtime.store.digest_part()))
    _close_segment(runtime)
    runtime.clock.open("feed", "near")
    engine = _engine(runtime, config, binding)
    records = []

    first = _piece(CORPUS[0], "a-input")
    assimilated = _feed(engine, runtime, first)
    records.extend(engine.drain_records())
    assert assimilated.trace["disposition"] == "assimilate", "seeded A takes actual assimilation path"
    assert assimilated.trace["writes"] == (), "assimilation has no optimizer write"

    rollback_piece = _piece(CORPUS[1], "b-input")
    optimizer_before = records[-1]["clocks"]["optimizer"]
    before_rollback = len(runtime.rows)
    rollback = _feed(engine, runtime, rollback_piece)
    records.extend(engine.drain_records())
    assert rollback.trace["disposition"] == "accommodate", "calibrated B takes actual accommodation path"
    assert rollback.trace["rolled_back"] is True, "real probe increase rolls the trained branch back"
    (rolled_write,) = rollback.trace["writes"]
    assert not rolled_write.kept and rolled_write.item_id == "seed-b", "rollback preserves the selected target"
    assert rolled_write.steps == config.k_w, "rollback records real attempted steps"
    actual_writes = [row for row in runtime.rows[before_rollback:] if row["row_type"] == "write"]
    actual_steps = sum(row["steps"] for row in actual_writes)
    assert actual_steps == rolled_write.steps, "rollback steps match meter writes"
    projected_rollback = records[-1]
    assert all(not write["kept"] for write in projected_rollback["writes"])
    assert (
        sum(write["steps"] for write in projected_rollback["writes"])
        == actual_steps
        == projected_rollback["clocks"]["optimizer"] - optimizer_before
    ), "rollback projection and optimizer clock match metered writes"
    assert runtime.backend._deltas.names == (), "temporary slot is detached after accommodation"

    end_first, end_second = (_piece(CORPUS[2], f"c-{index}") for index in (1, 2))
    waiting = _feed(engine, runtime, end_first)
    records.extend(engine.drain_records())
    assert waiting.trace["disposition"] == "form_pending", "first C member opens a buffer"
    waiting = _feed(engine, runtime, end_second)
    records.extend(engine.drain_records())
    assert waiting.trace["disposition"] == "form_pending", "second C member stays below commit count"
    before_flush = len(runtime.rows)
    flush = _end_feed(engine, runtime, state=True)
    records.extend(engine.drain_records())
    assert flush.trace["writes"] and any(write.kept for write in flush.trace["writes"]), "end-feed flush commits the C buffer"
    end_record = next(record for record in records if record["record_type"] == "feed-end")
    assert end_record["tflop"] is not None and end_record["tflop"] > 0.0, "feed-end has positive measured cost"
    calls_after_flush = sum(row["row_type"] == "call" for row in runtime.rows)
    writes_after_flush = sum(row["row_type"] == "write" for row in runtime.rows)
    steps_after_flush = runtime.store.current_step
    no_op = _end_feed(engine, runtime, state=False)
    no_op_records = engine.drain_records()
    assert not no_op.trace["writes"] and no_op_records == (), "same-segment empty end-feed emits no record"
    assert sum(row["row_type"] == "call" for row in runtime.rows) == calls_after_flush, "no-op end-feed adds zero calls"
    assert sum(row["row_type"] == "write" for row in runtime.rows) == writes_after_flush, "no-op end-feed adds zero writes"
    assert runtime.store.current_step == steps_after_flush, "no-op end-feed keeps store clock"
    assert before_flush < len(runtime.rows), "end-feed used the real learner backend"
    _close_segment(runtime)

    moved = tuple(flush.trace["store_moves"])
    assert moved, "real store policy moved an item after end-feed commit"
    actual_move = moved[0]
    moved_ids = {move.item_id for move in moved}
    stored = runtime.store.get_meta(actual_move.item_id)
    assert stored.layer == actual_move.target, "store move agrees with physical placement"
    assert actual_move.target in {"lowered", "archived"}, "store policy moved the item out of resident tier"
    store_row = next(
        row for row in runtime.rows
        if row["row_type"] == "store"
        and row["source"] == actual_move.source
        and row["target"] == actual_move.target
        and row["moved_bytes"] == actual_move.moved_bytes
        and row["wall_ms"] == actual_move.wall_ms
    )
    assert store_row["target"] == actual_move.target, "store move agrees with metrics row"
    runtime.clock.open("task", "near")

    clean_question = Question("q-clean", QUIET_TEXT, None)
    clean_hook = _force_generations(runtime, [("not stated", 0.4)] * 3)
    try:
        clean = engine.ask(clean_question, tier="near", ask_index=1)
    finally:
        clean_hook.remove()
    records.extend(engine.drain_records())
    assert parse_reply(clean.raw_text).kind == "clean", "nameless selected item produces clean hold"
    _assert_c4(clean, clean_question, name=None, value=None, kind="clean")
    _check_attempt_joins(runtime, clean, clean_question, 1)
    assert runtime.backend._deltas.names == (), "clean question leaves temporary slot empty"

    askback_question = Question("q-askback", CORPUS[2], None)
    askback_hook = _force_generations(runtime, [("not stated", margin) for margin in (0.5, 0.3, 0.2)])
    try:
        askback = engine.ask(askback_question, tier="near", ask_index=2)
    finally:
        askback_hook.remove()
    records.extend(engine.drain_records())
    askback_reply = parse_reply(askback.raw_text)
    assert askback_reply.kind == "askback" and askback_reply.nearest_name is not None, "named item produces askback"
    _assert_c4(askback, askback_question, name=askback_reply.nearest_name, value=None, kind="askback")
    _check_attempt_joins(runtime, askback, askback_question, 2)

    estimate_question = Question("q-estimate", CORPUS[1], None)
    estimate_hook = _force_generations(runtime, [("violet", margin) for margin in (0.1, 0.5, 0.2)])
    try:
        estimate = engine.ask(estimate_question, tier="near", ask_index=3)
    finally:
        estimate_hook.remove()
    records.extend(engine.drain_records())
    estimate_reply = parse_reply(estimate.raw_text)
    assert estimate_reply.kind == "estimate" and estimate_reply.value == "violet", "two-line estimate is returned"
    _assert_c4(
        estimate,
        estimate_question,
        name=estimate_reply.nearest_name,
        value=estimate_reply.value,
        kind="estimate",
    )
    _check_attempt_joins(runtime, estimate, estimate_question, 3)
    attempts = estimate.trace["attempts"]
    assert len(attempts) >= 2 and len({item["slot_id_or_empty"] for item in attempts}) >= 2, "same question checks two slots"
    confidences = tuple(_attempt_confidence(attempt) for attempt in attempts)
    assert len(set(confidences)) > 1, "slot generations have different measured confidence"
    best_attempt = max(attempts, key=_attempt_confidence)
    assert estimate.trace["confidence"] == pytest.approx(_attempt_confidence(best_attempt)), "hold uses winning attempt confidence"
    assert best_attempt["selected_or_hold_reason"] == "hold_decision", "winning held attempt is identified in evidence"
    assert best_attempt["slot_id_or_empty"] in {row["item_id"] for row in estimate.trace["loads"]}, "winning attempt was mounted"
    assert estimate_reply.nearest_name == runtime.store.get_meta(best_attempt["slot_id_or_empty"]).label, "estimate label belongs to winning slot"
    assert moved_ids & {entry["item_id"] for entry in estimate.trace["loads"]}, "moved item is mounted in a temporary slot"
    assert runtime.backend._deltas.names == (), "estimate question detaches every candidate slot"

    accepted_question = Question("q-accepted", CORPUS[1], None)
    accepted_hook = _force_generations(runtime, [("violet", 4.0)])
    try:
        accepted = engine.ask(accepted_question, tier="near", ask_index=4)
    finally:
        accepted_hook.remove()
    records.extend(engine.drain_records())
    assert accepted.response_kind == "answer" and accepted.raw_text == "violet", "high-confidence generation is accepted"
    (accepted_attempt,) = accepted.trace["attempts"]
    assert accepted_attempt["selected_or_hold_reason"] == "selected", "accepted attempt is explicitly selected"
    assert accepted.trace["confidence"] == pytest.approx(_attempt_confidence(accepted_attempt)), "accepted confidence comes from its token vector"
    assert accepted.trace["confidence"] >= config.tau_a, "accepted confidence clears the configured threshold"
    _check_attempt_joins(runtime, accepted, accepted_question, 4)

    class ExtendedQuestion(Question):
        def to_record(self):
            return super().to_record() | {"gold": "hidden target"}

    before_oracle_input = len(runtime.rows), len(runtime.raw), canon.hash_obj(runtime.store.digest_part())
    with pytest.raises(FormatError):
        engine.ask(ExtendedQuestion("q-extra", CORPUS[1], None), tier="near", ask_index=6)
    assert (len(runtime.rows), len(runtime.raw), canon.hash_obj(runtime.store.digest_part())) == before_oracle_input, "closed question input rejects extra fields before model or store access"

    question_records = [record for record in records if record["record_type"] == "question"]
    answers = (clean, askback, estimate, accepted)
    assert len(question_records) == len(answers), "one question record per public ask"
    estimate_record = next(record for record in question_records if record["item_id"] == estimate_question.item_id)
    assert estimate_record["confidence"] == pytest.approx(_attempt_confidence(best_attempt)), "question record confidence joins the selected attempt"
    for answer, record in zip(answers, question_records, strict=True):
        projected = record["reply"]
        raw_matches = (
            isinstance(projected, str) and projected.encode() == answer.raw_text.encode()
            if answer.response_kind == "hold"
            else projected is None
        )
        parsed_ok = checked_ok = True
        if answer.response_kind == "hold":
            expected_reply = parse_reply(answer.raw_text)
            try:
                parsed_ok = parse_reply(projected) == expected_reply
            except ContractError:
                parsed_ok = False
            try:
                checked_ok = check_reply(projected, answer.ask_back_struct) == expected_reply
            except ContractError:
                checked_ok = False
        assert raw_matches and parsed_ok and checked_ok, (
            "projected reply bytes and C4 parse/check agree "
            f"(bytes={raw_matches}, parse={parsed_ok}, check={checked_ok})"
        )

    before_save_rows = len(runtime.rows)
    before_digest = canon.hash_obj(runtime.store.digest_part())
    bundle_dir = tmp_path / "bundle"
    engine.save_bundle(bundle_dir)
    assert len(runtime.rows) == before_save_rows, "bundle save performs zero model calls"
    restored = trace_module.SwitchEngine.load_bundle(
        bundle_dir,
        runtime.backend,
        config,
        meter=runtime.meter,
        clock=runtime.clock,
        observe_calls=runtime.observe_calls,
        observe_rows=lambda: runtime.rows,
        archive_dir=tmp_path / "restored-archive",
    )
    assert len(runtime.rows) == before_save_rows, "bundle restore performs zero model calls"
    assert canon.hash_obj(restored.bundle.store.digest_part()) == before_digest, "bundle restore keeps store hash"
    assert restored.bundle.store.item_ids() == runtime.store.item_ids(), "restore preserves stored item ids"
    assert all(
        restored.route_for(item_id) == engine.route_for(item_id)
        for item_id in runtime.store.item_ids()
    ), "restore preserves route ids"
    assert restored._completed == engine._completed and first.root_id in {
        root for root, _ in restored._completed
    }, "restore preserves completed-piece dedup keys"
    assert runtime.store.archive_dir != restored.bundle.store.archive_dir, "restore uses a distinct archive path"
    switch_payload = canon.parse_json((bundle_dir / "switch.json").read_bytes())
    store_state = (bundle_dir / "store" / "store_state.json").read_bytes()
    assert switch_payload["store_state_sha256"] == canon.sha256_hex(store_state), "saved payload bytes match snapshot hash"
    assert switch_payload["store_digest_sha256"] == before_digest, "saved store digest matches original"
    before_restore_ask = len(runtime.rows)
    restore_hook = _force_generations(runtime, [("violet", margin) for margin in (0.1, 0.5, 0.2)])
    try:
        repeated = restored.ask(estimate_question, tier="near", ask_index=5)
    finally:
        restore_hook.remove()
    assert repeated.raw_text == estimate.raw_text, "restore repeats the same reply"
    assert repeated.trace["candidates"] == estimate.trace["candidates"], "restore repeats candidate rank"
    assert canon.sha256_hex(repeated.raw_text.encode()) == canon.sha256_hex(estimate.raw_text.encode()), "restore repeats reply hash"
    assert len(runtime.rows) > before_restore_ask, "only the repeated ask adds model calls"

    _close_segment(runtime)
    encoded = b"".join(encode_record(record) for record in records)
    parsed_records = parse_records(encoded)
    assert parsed_records == records, "closed record schema round trip"
    assert sum(record["record_type"] == "arm" for record in parsed_records) == 1, "one arm record is projected"
    assert next(record for record in parsed_records if record["record_type"] == "arm")["manifest"]["definition_sha256"] == DEFINITION_SHA256["mel-full"], "arm record is mel-full"
    feed_end = next(record for record in parsed_records if record["record_type"] == "feed-end")
    assert feed_end["tflop"] > 0.0, "ledger mismatch gate receives a positive feed-end sum"
    first_blue_record = next(
        record
        for record in parsed_records
        if record["record_type"] == "piece" and record["root_id"] == first.root_id
    )
    assert first_blue_record["piece_id"] == first.piece_id, "piece projection preserves source piece id"
    assert first_blue_record["root_id"] == first.root_id, "piece projection preserves source root id"
    assert [row["part"] for row in first_blue_record["judged"]] == [1], "piece projection preserves part order"
    store_seq = next(
        record["seq"]
        for record in parsed_records
        if record["record_type"] == "store" and record["item_id"] == actual_move.item_id
    )
    flush_seq = next(record["seq"] for record in parsed_records if record["record_type"] == "feed-end")
    assert store_seq < flush_seq, "store move is recorded before feed-end publication"
    check_records(parsed_records)
    metrics_records = _roundtrip_metrics(runtime.rows, tmp_path / "metrics.jsonl")
    check_against_ledger(parsed_records, metrics_records)
    calls = [row for row in metrics_records if row["row_type"] == "call"]
    writes = [row for row in metrics_records if row["row_type"] == "write"]
    stores = [row for row in metrics_records if row["row_type"] == "store"]
    print(
        "trace-smoke "
        f"records={len(parsed_records)} calls={len(calls)} "
        f"forward={sum(row['n_forward'] for row in calls)} "
        f"backward={sum(row['n_backward'] for row in calls)} "
        f"write_rows={len(writes)} write_steps={sum(row['steps'] for row in writes)} "
        f"store_rows={len(stores)} holds=3 accepted=1"
    )


def test_bad_bundle_is_rejected_before_lookup_or_forward(switch_runtime, switch_signature, tmp_path, monkeypatch):
    runtime = switch_runtime
    config = _config(switch_signature, tau_f=0.95, tau_z=-1.0, tau_g=-1.0, delta=1.0)
    engine = _snapshot_engine(
        runtime,
        config,
        tmp_path / "source-archive-a",
        "persist-a",
        StorePolicy(k_res=1, archive_after_idle=20),
    )
    root = tmp_path / "snapshot"
    engine.save_bundle(root)
    other = _snapshot_engine(
        runtime,
        config,
        tmp_path / "source-archive-b",
        "persist-b",
        StorePolicy(k_res=2, archive_after_idle=7),
    )
    other_root = tmp_path / "other-snapshot"
    other.save_bundle(other_root)
    assert (root / "store" / "store_state.json").read_bytes() != (
        other_root / "store" / "store_state.json"
    ).read_bytes(), "swap fixture contains two valid distinct store states"
    cases = ("missing", "corrupt", "foreign", "thresholds", "mismatch", "swapped")
    for case in cases:
        candidate = tmp_path / f"{case}-snapshot"
        shutil.copytree(root, candidate)
        load_config = config
        if case == "missing":
            (candidate / "switch.json").unlink()
        elif case == "corrupt":
            state = canon.parse_json((candidate / "store" / "store_state.json").read_bytes())
            path = candidate / "store" / state["items"][0]["file_relpath"]
            path.write_bytes(path.read_bytes() + b"broken")
        elif case == "foreign":
            wrong_tokenizer = "0" * 64
            wrong_config = trace_module.canonicalize_config(
                replace(config, signature=replace(config.signature, tokenizer_sha256=wrong_tokenizer))
            )
            load_config = wrong_config
        elif case == "thresholds":
            load_config = trace_module.canonicalize_config(replace(config, tau_a=config.tau_a + 0.01))
        else:
            if case == "mismatch":
                path = candidate / "switch.json"
                payload = canon.parse_json(path.read_bytes())
                payload["store_digest_sha256"] = "0" * 64
                path.write_bytes(canon.json_bytes(payload) + b"\n")
            elif case == "swapped":
                shutil.rmtree(candidate / "store")
                shutil.copytree(other_root / "store", candidate / "store")

        lookup_calls = []
        forward_calls = []
        original_search = SchemaStore.search_candidates

        def watch_search(store, *args, **kwargs):
            lookup_calls.append((args, kwargs))
            return original_search(store, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(SchemaStore, "search_candidates", watch_search)
            handle = runtime.backend._model.register_forward_hook(
                lambda *_args: forward_calls.append(True)
            )
            before = len(runtime.rows), len(runtime.raw)
            archive_target = tmp_path / f"{case}-restored-archive"
            try:
                with pytest.raises(FormatError, match="."):
                    trace_module.SwitchEngine.load_bundle(
                        candidate,
                        runtime.backend,
                        load_config,
                        meter=runtime.meter,
                        clock=runtime.clock,
                        observe_calls=runtime.observe_calls,
                        observe_rows=lambda: runtime.rows,
                        archive_dir=archive_target,
                    )
            finally:
                handle.remove()
            assert lookup_calls == [], "invalid bundle is refused before candidate lookup"
            assert forward_calls == [], "invalid bundle is refused before full model forward"
            assert (len(runtime.rows), len(runtime.raw)) == before, "invalid bundle adds no model rows"
            assert not archive_target.exists(), "invalid bundle leaves no restored archive target"


@pytest.mark.parametrize("emit_second", [False, True])
def test_policy_partial_move_keeps_original_error_and_retry_is_noop(
    switch_runtime, switch_signature, tmp_path, emit_second,
):
    runtime = switch_runtime
    runtime.store = SchemaStore(tmp_path / "bounded-archive", StorePolicy(k_res=1, archive_after_idle=20))
    _open_prep(runtime)
    signal = extract_baseline_signals(
        runtime.backend, switch_signature, runtime.backend.encode(CORPUS[1], template=True)
    )
    config = _config(switch_signature, tau_f=0.95, tau_z=-1.0, tau_g=-1_000_000.0, delta=10.0)
    binding = verify_store_binding(runtime.store, config.signature, None)
    empty_branch = init_branch(BranchSpec(), down_projections(runtime.backend._model), init_seed=37)
    _seed_item(runtime, "inactive-a", signal, empty_branch, names=(), key=-signal.key)
    _seed_item(runtime, "inactive-b", signal, empty_branch, names=(), key=-signal.key)
    _seed_item(runtime, "active", signal, empty_branch, names=count_names(CORPUS[1]))
    binding = replace(binding, store_digest_sha256=canon.hash_obj(runtime.store.digest_part()))
    _close_segment(runtime)
    runtime.clock.open("feed", "near")
    engine = _engine(runtime, config, binding)
    original_move = runtime.meter.store_move
    original_error = ContractError(BUDGET_EXCEEDED, "second store move refused")
    seen = []

    def partial_move(**event):
        seen.append(event)
        if len(seen) == 2:
            if emit_second:
                original_move(**event)
            raise original_error
        original_move(**event)

    runtime.meter.store_move = partial_move
    piece = _piece(CORPUS[1], "policy-retry")
    with pytest.raises(ContractError) as raised:
        with runtime.meter.feeding(piece.root_id, piece.piece_id):
            try:
                engine.feed_piece(piece)
            except ContractError:
                assert engine.last_change is not None, "failed policy request keeps completed content trace"
                runtime.meter.state(engine.last_change.size)
                raise
    assert raised.value is original_error, "policy exception object is preserved"
    published = runtime.store.get_meta("active")
    assert published.version == 2 and piece.root_id in published.lineage.source_root_ids, "content commit survives move error"
    chain_moves = [entry.item_id for entry in runtime.store.chain if entry.event == "move"]
    assert chain_moves == ["inactive-a", "inactive-b"], "partial policy records physical move order"
    recorded_moves = engine.last_change.trace["store_moves"]
    assert [move.item_id for move in recorded_moves] == (
        ["inactive-a", "inactive-b"] if emit_second else ["inactive-a"]
    ), "only metered moves enter the request trace"
    before_retry = tuple(
        (row["row_type"], row.get("call_kind"), row.get("steps"), row.get("source"), row.get("target"))
        for row in runtime.rows
        if row["row_type"] in {"call", "write", "store"}
    )
    first_records = engine.drain_records()
    assert [row["item_id"] for row in first_records if row["record_type"] == "store"] == (
        ["inactive-a", "inactive-b"] if emit_second else ["inactive-a"]
    ), "failed request projects each metered move once"

    retry = engine.feed_piece(piece)
    assert retry.trace["writes"] == (), "retry does not relearn committed content"
    assert engine.drain_records() == (), "retry does not duplicate projected moves or piece"
    after_retry = tuple(
        (row["row_type"], row.get("call_kind"), row.get("steps"), row.get("source"), row.get("target"))
        for row in runtime.rows
        if row["row_type"] in {"call", "write", "store"}
    )
    assert after_retry == before_retry, "retry adds no call, optimizer step, or store move"
    assert runtime.store.get_meta("active") == published, "retry preserves published version"


def test_tflop_sum_preserves_unknown_empty_and_zero_cases():
    total = trace_module._sum_tflops
    assert total([{"row_type": "call", "call_kind": "train", "tflop_est": 1.5}]) == 1.5, "positive call sum"
    assert total([
        {"row_type": "call", "call_kind": "train", "tflop_est": 1.5},
        {"row_type": "call", "call_kind": "hidden", "tflop_est": None},
    ]) is None, "unknown included call remains unknown"
    assert total([]) == 0.0, "empty call list sums to zero"
    assert total([{"row_type": "call", "call_kind": "hidden", "tflop_est": 0.0}]) == 0.0, "measured zero stays zero"
    assert total([{"row_type": "store", "call_kind": "train", "tflop_est": 9.0}]) == 0.0, "non-call rows do not contribute"


def test_unknown_tflop_reaches_sum_from_a_metered_hidden_row(switch_runtime):
    runtime = switch_runtime
    runtime.meter.call(
        "hidden",
        tokens_in_logical=1,
        tokens_out=0,
        wall_ms=0.0,
        n_forward=1,
        n_backward=0,
        tflop_est=None,
    )
    (row,) = runtime.observe_calls(1, 2)
    assert row["call_kind"] == "hidden" and row["tflop_est"] is None, "meter accepts unknown hidden cost"
    assert trace_module._sum_tflops((row,)) is None, "metered unknown propagates to total"


def test_two_part_doc_keeps_same_root_and_part_order(switch_runtime, switch_signature, tmp_path):
    runtime = switch_runtime
    config = _config(switch_signature, tau_f=0.95, tau_z=1000.0, tau_g=-1.0, delta=1.0, m=3)
    engine = _engine(runtime, config)
    text = f"{CORPUS[0]}\n\n{CORPUS[1]}"
    piece = SourcePiece(canon.root_id("doc-piece", text), "doc", text, "doc-piece")
    change = _feed(engine, runtime, piece)
    judged = tuple(change.trace["judged"])
    assert [trace.part for trace in judged] == [1, 2], "document part numbers follow source order"
    assert all(trace.root_id == piece.root_id and trace.piece_id == piece.piece_id for trace in judged), "document parts keep their source identity"
    records = list(engine.drain_records())
    flushed = _end_feed(engine, runtime, state=True)
    assert all(write.kept for write in flushed.trace["writes"]), "end-feed commits both document buffers"
    records.extend(engine.drain_records())
    _close_segment(runtime)
    parsed = parse_records(b"".join(encode_record(record) for record in records))
    record = next(value for value in parsed if value["record_type"] == "piece")
    assert [value["part"] for value in record["judged"]] == [1, 2], "record preserves two-part order"
    check_records(parsed)
    check_against_ledger(parsed, _roundtrip_metrics(runtime.rows, tmp_path / "metrics.jsonl"))


def test_document_commit_does_not_stale_store_binding(switch_runtime, switch_signature, tmp_path):
    runtime = switch_runtime
    config = _config(switch_signature, tau_f=0.95, tau_z=100.0, tau_g=-1.0, delta=10.0, m=3)
    engine = _engine(runtime, config)
    piece = SourcePiece(
        canon.root_id("doc-commit", "\n\n".join([CORPUS[0]] * 3 + [CORPUS[1]])),
        "doc",
        "\n\n".join([CORPUS[0]] * 3 + [CORPUS[1]]),
        "doc-commit",
    )
    records = list(engine.drain_records())

    change = _feed(engine, runtime, piece)

    assert [part.part for part in change.trace["judged"]] == [1, 2, 3, 4], "document judgments stay contiguous across a commit"
    assert all(part.root_id == piece.root_id for part in change.trace["judged"]), "each document judgment keeps the source root"
    assert runtime.store.item_count >= 1, "the third part commits before the fourth part is judged"
    records.extend(engine.drain_records())
    flushed = _end_feed(engine, runtime, state=True)
    assert all(write.kept for write in flushed.trace["writes"]), "the final pending document buffer commits"
    records.extend(engine.drain_records())
    _close_segment(runtime)

    parsed = parse_records(b"".join(encode_record(record) for record in records))
    document_record = next(record for record in parsed if record["record_type"] == "piece")
    assert [trace["part"] for trace in document_record["judged"]] == [1, 2, 3, 4], "the closed record retains every document part"
    check_records(parsed)
    check_against_ledger(parsed, _roundtrip_metrics(runtime.rows, tmp_path / "metrics.jsonl"))


def test_interrupted_document_retries_only_unfinished_parts(switch_runtime, switch_signature, tmp_path, monkeypatch):
    runtime = switch_runtime
    config = _config(switch_signature, tau_f=0.95, tau_z=100.0, tau_g=-1.0, delta=10.0, m=3)
    engine = _engine(runtime, config)
    text = "\n\n".join([CORPUS[0]] * 3 + [CORPUS[1]])
    piece = SourcePiece(canon.root_id("doc-resume", text), "doc", text, "doc-resume")
    records = list(engine.drain_records())
    original_observe = engine._observe
    error = ContractError(BUDGET_EXCEEDED, "document paused")

    def interrupt_final_part(part, work):
        if part.part == 4:
            raise error
        return original_observe(part, work)

    monkeypatch.setattr(engine, "_observe", interrupt_final_part)
    with pytest.raises(ContractError) as raised:
        _feed(engine, runtime, piece)
    assert raised.value is error, "the interrupted request preserves its original error"
    assert [part.judge.part for part in engine.last_change.trace["parts"] if part.judge is not None] == [1, 2, 3], "completed parts remain visible after interruption"
    assert sum(root == piece.root_id for root, _part in engine._completed) == 3, "completed parts are retained for retry"
    failed_records = list(engine.drain_records())
    assert not any(record.get("record_type") == "piece" and record.get("root_id") == piece.root_id for record in failed_records), "an incomplete document is not closed as a piece record"
    records.extend(failed_records)
    reserved_inputs = runtime.clock.current.n_inputs
    prior_calls = sum(row["row_type"] == "call" for row in runtime.rows)
    with pytest.raises(FormatError, match="unfinished input"):
        _feed(engine, runtime, _piece(CORPUS[2], "interleaved-root"))
    assert runtime.clock.current.n_inputs == reserved_inputs, "rejected interleaving recycles its unused input reservation"
    assert sum(row["row_type"] == "call" for row in runtime.rows) == prior_calls, "rejected interleaving performs no model calls"
    with pytest.raises(FormatError, match="unfinished document"):
        engine.end_feed()
    assert runtime.clock.current.n_inputs == reserved_inputs, "blocked feed close preserves the retry reservation"
    prior_step = runtime.store.current_step
    prior_write_rows = sum(row["row_type"] == "write" for row in runtime.rows)

    monkeypatch.setattr(engine, "_observe", original_observe)
    retried = _feed(engine, runtime, piece)

    assert [part.part for part in retried.trace["judged"]] == [4], "retry judges only the unfinished part"
    assert runtime.store.current_step == prior_step + 1, "retry advances the store clock once"
    assert sum(row["row_type"] == "write" for row in runtime.rows) <= prior_write_rows + config.k_w, "retry does not retrain completed parts"
    records.extend(engine.drain_records())
    flushed = _end_feed(engine, runtime, state=True)
    assert all(write.kept for write in flushed.trace["writes"]), "the remaining buffer commits at feed end"
    records.extend(engine.drain_records())
    _close_segment(runtime)

    parsed = parse_records(b"".join(encode_record(record) for record in records))
    document_records = [record for record in parsed if record["record_type"] == "piece" and record["root_id"] == piece.root_id]
    assert len(document_records) == 1, "a resumed document has one closed piece record"
    assert [trace["part"] for trace in document_records[0]["judged"]] == [1, 2, 3, 4], "the closed record joins conserved and retried parts in order"
    check_records(parsed)
    check_against_ledger(parsed, _roundtrip_metrics(runtime.rows, tmp_path / "metrics.jsonl"))


@pytest.mark.parametrize("resolution", ("close", "retry", "explicit_state"))
@pytest.mark.parametrize(
    "failure_point",
    ("formation_probe", "formation_write_step", "accommodation_write_step"),
)
def test_interrupted_terminal_write_preserves_input_and_actual_cost(
    switch_runtime, switch_signature, tmp_path, monkeypatch, failure_point, resolution,
):
    runtime = switch_runtime
    is_accommodation = failure_point == "accommodation_write_step"
    config = _config(
        switch_signature,
        tau_f=0.95,
        tau_z=-1.0 if is_accommodation else 100.0,
        tau_g=-1_000_000.0 if is_accommodation else -1.0,
        delta=10.0,
        m=1 if is_accommodation else 3,
    )
    engine = _engine(runtime, config)
    records = list(engine.drain_records())
    if is_accommodation:
        _feed(engine, runtime, _piece(CORPUS[0], "write-seed"))
        records.extend(engine.drain_records())
        piece = _piece(CORPUS[0], "accommodation-interrupted")
    else:
        text = "\n\n".join((CORPUS[0],) * 3)
        piece = SourcePiece(canon.root_id("formation-interrupted", text), "doc", text, "formation-interrupted")

    added_parts = []
    append_member = formation_module.FormationBuffer.append

    def count_append(buffer, member):
        if member.root_id == piece.root_id:
            added_parts.append(member.part)
        return append_member(buffer, member)

    monkeypatch.setattr(formation_module.FormationBuffer, "append", count_append)
    error = ContractError(BUDGET_EXCEEDED, f"{failure_point} stopped")
    if failure_point == "formation_probe":
        original_loglik = runtime.backend.loglik
        probe_calls = 0

        def stop_first_probe(*args, **kwargs):
            nonlocal probe_calls
            probe_calls += 1
            if probe_calls == 1:
                raise error
            return original_loglik(*args, **kwargs)

        monkeypatch.setattr(runtime.backend, "loglik", stop_first_probe)
    else:
        original_write_step = runtime.meter.write_step
        write_calls = 0

        def stop_after_first_write(call_kind, *, steps=1):
            nonlocal write_calls
            original_write_step(call_kind, steps=steps)
            write_calls += 1
            if write_calls == 1:
                raise error

        monkeypatch.setattr(runtime.meter, "write_step", stop_after_first_write)

    start = len(runtime.rows)
    if resolution == "explicit_state":
        with runtime.meter.feeding(piece.root_id, piece.piece_id):
            try:
                engine.feed_piece(piece)
            except ContractError as caught:
                assert caught is error
                failed = engine.last_change
                assert failed is not None
                assert engine.pending_state_recordable is True
                assert engine.can_record_failed_state(piece.root_id) is True
                assert failed.trace["state_recordable"] is True
                before_state_records = list(engine.drain_records())
                assert not any(
                    row.get("record_type") == "piece" and row.get("root_id") == piece.root_id
                    for row in before_state_records
                ), "the exception does not publish a piece before its caller records state"
                records.extend(before_state_records)
                runtime.meter.state(failed.size)
                if not is_accommodation:
                    calls_before_recheck = runtime.meter.next_call_index
                    engine.feed_piece(piece)
                    assert runtime.meter.next_call_index == calls_before_recheck, (
                        "the explicitly metered document recheck is a no-op"
                    )
                    records.extend(engine.drain_records())
            else:
                pytest.fail("the injected interruption must escape feed_piece")
        failure_change = failed
    else:
        with pytest.raises(ContractError) as raised:
            _feed(engine, runtime, piece)
        assert raised.value is error
        failure_change = engine.last_change
        assert failure_change is not None
        assert engine.pending_state_recordable is True
        assert engine.can_record_failed_state(piece.root_id) is True
        assert failure_change.trace["state_recordable"] is True
        failed_records = list(engine.drain_records())
        assert not any(
            row.get("record_type") == "piece" and row.get("root_id") == piece.root_id
            for row in failed_records
        ), "the exception does not publish a piece before retry or feed close"
        records.extend(failed_records)

    if failure_point == "formation_probe":
        assert failure_change.trace["writes"] == (), "a pre-step probe failure has no invented write"
    else:
        assert any(
            not write.kept and write.steps == 1 for write in failure_change.trace["writes"]
        ), "actual post-step failures retain an honest kept=False write"
    failed_spans = tuple(part.call_span for part in failure_change.trace["parts"])
    failed_calls = [
        row for row in runtime.rows[start:]
        if row["row_type"] == "call"
        and any(span.start <= row["call_index"] < span.stop for span in failed_spans)
    ]
    assert failed_calls and sum(row["n_forward"] for row in failed_calls) > 0
    target_input_index = runtime.clock.current.n_inputs
    assert target_input_index == (2 if is_accommodation else 1)
    assert runtime.store.item_ids() == (("schema-1",) if is_accommodation else ()), (
        "a failed write does not publish or advance a store item"
    )
    if is_accommodation:
        assert runtime.store.get_meta("schema-1").version == 1
        assert piece.root_id not in runtime.store.get_meta("schema-1").lineage.source_root_ids
    else:
        (buffer,) = engine.pending_buffers
        assert tuple(member.part for member in buffer.members) == (1, 2, 3), (
            "the interrupted final flush retains each already-observed member once"
        )

    if resolution == "close":
        _end_feed(engine, runtime, state=True)
        end_records = list(engine.drain_records())
        records.extend(end_records)
        assert any(
            row["row_type"] == "state"
            and row.get("input_index") == target_input_index
            and row.get("root_id") == piece.root_id
            and row.get("piece_id") == piece.piece_id
            for row in runtime.rows
        ), "feed close records the received input state with its original identity"
        feed_end = next(row for row in end_records if row["record_type"] == "feed-end")
        if is_accommodation:
            assert not engine.pending_buffers, "a single-part accommodation has no pending formation buffer"
            assert feed_end["tflop"] == 0.0 and feed_end["writes"] == [], (
                "a single-part rollback has no pending buffer work at feed close"
            )
        else:
            assert feed_end["tflop"] > 0.0, "feed-end charges only the remaining formation flush"
        assert runtime.clock.current.n_inputs == target_input_index, (
            "feed close preserves the received input reservation"
        )
    elif resolution == "retry":
        assert runtime.clock.current.n_inputs == target_input_index
        retried = _feed(engine, runtime, piece)
        assert runtime.clock.current.n_inputs == target_input_index
        assert [row["input_index"] for row in runtime.rows if row["row_type"] == "state"][-1] == target_input_index, (
            "a metered retry reuses the failed input reservation"
        )
        assert retried.trace["writes"]
        if not is_accommodation:
            assert retried.trace["judged"] == (), "retry flushes the existing members without rejudging"
            assert runtime.store.current_step == 3
            assert not engine.pending_buffers
        records.extend(engine.drain_records())
        _end_feed(engine, runtime, state=True)
        records.extend(engine.drain_records())
    else:
        if is_accommodation:
            retried = _feed(engine, runtime, piece)
            assert retried.trace["writes"]
        else:
            assert runtime.clock.current.n_inputs == target_input_index
            assert not engine.last_change.trace["writes"], "same-piece document recheck is a no-op"
        records.extend(engine.drain_records())
        _end_feed(engine, runtime, state=True)
        records.extend(engine.drain_records())
        numbered = [
            row for row in runtime.rows
            if row["row_type"] == "state" and row.get("root_id") == piece.root_id
        ]
        assert len(numbered) == (2 if is_accommodation else 1), (
            "explicit failure state and retry produce one doc state or two accommodation states"
        )

    target_records = [
        row for row in records
        if row.get("record_type") == "piece" and row.get("root_id") == piece.root_id
    ]
    if resolution == "close":
        assert len(target_records) == 1, "a terminal close records the received input once"
        assert target_records[0]["tflop"] > 0.0, "the piece record owns the interrupted input cost"
        expected_parts = (1,) if is_accommodation else (1, 2, 3)
        assert tuple(row["part"] for row in target_records[0]["judged"]) == expected_parts
        if failure_point != "formation_probe":
            assert any(not write["kept"] for write in target_records[0]["writes"]), (
                "the terminal record preserves an actual stepped rollback"
            )
    elif resolution == "explicit_state" and is_accommodation:
        assert len(target_records) == 2, "the metered accommodation retry has failure and success piece records"
        assert any(not write["kept"] for write in target_records[0]["writes"]), (
            "the first accommodation piece keeps its failed update evidence"
        )
    else:
        assert len(target_records) == 1, "a retried input has exactly one final piece record"
        expected_parts = (1,) if is_accommodation else (1, 2, 3)
        assert tuple(row["part"] for row in target_records[0]["judged"]) == expected_parts
        if failure_point != "formation_probe":
            assert any(not write["kept"] for write in target_records[0]["writes"]), (
                "the retry record preserves the actual failed write as kept=False"
            )

    assert added_parts == ([] if is_accommodation else [1, 2, 3])
    _close_segment(runtime)
    parsed = parse_records(b"".join(encode_record(record) for record in records))
    check_records(parsed)
    check_against_ledger(parsed, _roundtrip_metrics(runtime.rows, tmp_path / "metrics.jsonl"))


@pytest.mark.parametrize("resolution", ("close", "retry", "explicit_state"))
def test_two_part_m1_document_keeps_first_formation_once(
    switch_runtime, switch_signature, tmp_path, monkeypatch, resolution,
):
    runtime = switch_runtime
    config = _config(
        switch_signature, tau_f=0.95, tau_z=100.0, tau_g=-1.0, delta=10.0, m=1,
    )
    engine = _engine(runtime, config)
    text = f"{CORPUS[0]}\n\n{CORPUS[1]}"
    piece = SourcePiece(canon.root_id("two-part-formation", text), "doc", text, "two-part-formation")
    error = ContractError(BUDGET_EXCEEDED, "second formation probe stopped")
    original_loglik = runtime.backend.loglik
    loglik_calls = 0

    def stop_ninth_loglik(*args, **kwargs):
        nonlocal loglik_calls
        loglik_calls += 1
        if loglik_calls == 9:
            raise error
        return original_loglik(*args, **kwargs)

    monkeypatch.setattr(runtime.backend, "loglik", stop_ninth_loglik)
    row_start = len(runtime.rows)
    with runtime.meter.feeding(piece.root_id, piece.piece_id):
        try:
            engine.feed_piece(piece)
        except ContractError as caught:
            assert caught is error
            failed = engine.last_change
            assert failed is not None
            assert engine.pending_state_recordable is True
            assert engine.can_record_failed_state(piece.root_id) is True
            assert failed.trace["state_recordable"] is True
            if resolution == "explicit_state":
                before_state_records = list(engine.drain_records())
                assert not any(
                    row.get("record_type") == "piece" and row.get("root_id") == piece.root_id
                    for row in before_state_records
                ), "the interrupted document has no piece before explicit state"
                runtime.meter.state(failed.size)
                calls_before_recheck = runtime.meter.next_call_index
                engine.feed_piece(piece)
                assert runtime.meter.next_call_index == calls_before_recheck, (
                    "same-piece recheck after explicit state adds no model work"
                )
                records = before_state_records + list(engine.drain_records())
            else:
                records = list(engine.drain_records())
                assert not any(
                    row.get("record_type") == "piece" and row.get("root_id") == piece.root_id
                    for row in records
                ), "the interrupted document is not prematurely finalized"
        else:
            pytest.fail("the ninth backend loglik call must interrupt the second formation probe")

    assert loglik_calls == 9, "the failure occurs at the second formation's first real probe"
    first_meta = runtime.store.get_meta("schema-1")
    assert first_meta.version == 1 and first_meta.lineage.source_root_ids == (piece.root_id,)
    first_kept = [
        write for write in failed.trace["writes"]
        if write.item_id == "schema-1" and write.kept
    ]
    assert len(first_kept) == 1 and first_kept[0].steps == config.n_f, (
        "the first formation is already committed once with its real optimizer steps"
    )
    before_retry_write_steps = sum(
        row["steps"] for row in runtime.rows[row_start:] if row["row_type"] == "write"
    )
    assert before_retry_write_steps == config.n_f
    (pending,) = engine.pending_buffers
    assert tuple((member.part, member.root_id) for member in pending.members) == ((2, piece.root_id),), (
        "only the interrupted second formation remains buffered"
    )

    if resolution == "close":
        _end_feed(engine, runtime, state=True)
        records.extend(engine.drain_records())
        assert runtime.clock.current.n_inputs == 1, "terminal close preserves the received document reservation"
        assert any(
            row["row_type"] == "state"
            and row.get("input_index") == 1
            and row.get("root_id") == piece.root_id
            and row.get("piece_id") == piece.piece_id
            for row in runtime.rows
        ), "terminal close records the document state with its original identity"
    elif resolution == "retry":
        retried = _feed(engine, runtime, piece)
        assert runtime.clock.current.n_inputs == 1
        assert retried.trace["writes"], "retry finishes the second formation flush"
        assert retried.trace["judged"] == ()
        assert not engine.pending_buffers
        records.extend(engine.drain_records())
        _end_feed(engine, runtime, state=True)
        records.extend(engine.drain_records())
    else:
        _end_feed(engine, runtime, state=True)
        records.extend(engine.drain_records())

    assert runtime.store.get_meta("schema-1") == first_meta, (
        "the previously kept formation remains unchanged across close or retry"
    )
    first_write_records = [
        write for record in records
        for write in record.get("writes", ())
        if write.get("item_id") == "schema-1" and write.get("kept")
    ]
    assert len(first_write_records) == 1 and first_write_records[0]["steps"] == config.n_f, (
        "record projection keeps the first formation exactly once"
    )
    if resolution != "close":
        document_records = [
            record for record in records
            if record.get("record_type") == "piece" and record.get("root_id") == piece.root_id
        ]
        assert len(document_records) == 1
        assert tuple((row["part"], row["case"]) for row in document_records[0]["judged"]) == (
            (1, "form"), (2, "form"),
        ), "the completed record keeps both formation decisions once and in order"
    else:
        document_records = [
            record for record in records
            if record.get("record_type") == "piece" and record.get("root_id") == piece.root_id
        ]
        assert len(document_records) == 1, "terminal close records the accepted document once"
        assert document_records[0]["tflop"] > 0.0, "the piece record owns the interrupted document cost"
        assert tuple((row["part"], row["case"]) for row in document_records[0]["judged"]) == (
            (1, "form"), (2, "form"),
        ), "terminal close keeps both accepted formation decisions before the interrupted flush"

    _close_segment(runtime)
    parsed = parse_records(b"".join(encode_record(record) for record in records))
    check_records(parsed)
    check_against_ledger(parsed, _roundtrip_metrics(runtime.rows, tmp_path / "metrics.jsonl"))


@contextmanager
def _stop_training_at(runtime, monkeypatch, *, probe=None, write_step=None):
    error = ContractError(BUDGET_EXCEEDED, "training interrupted")
    calls = 0
    with monkeypatch.context() as patch:
        if probe is not None:
            loglik = runtime.backend.loglik

            def stop_probe(*args, **kwargs):
                nonlocal calls
                calls += 1
                if calls == probe:
                    raise error
                return loglik(*args, **kwargs)

            patch.setattr(runtime.backend, "loglik", stop_probe)
        else:
            write = runtime.meter.write_step

            def stop_after_write(call_kind, *, steps=1):
                nonlocal calls
                write(call_kind, steps=steps)
                calls += 1
                if calls == write_step:
                    raise error

            patch.setattr(runtime.meter, "write_step", stop_after_write)
        yield error


@pytest.mark.parametrize(
    ("shape", "probe", "write_step"),
    (
        pytest.param("m3_document", 1, None, id="m3-doc-first-flush-loglik"),
        pytest.param("m3_document", None, 1, id="m3-doc-first-real-write-step"),
        pytest.param("m1_two_part_document", 9, None, id="m1-doc-second-formation-first-probe"),
        pytest.param("m1_two_part_document", None, 3, id="m1-doc-second-formation-first-real-step"),
        pytest.param("m3_separate_ids", 1, None, id="m3-separate-ids-third-first-probe"),
        pytest.param("m3_separate_ids", None, 1, id="m3-separate-ids-third-first-real-step"),
    ),
)
def test_two_feed_close_preserves_kept_write_lineage(
    switch_runtime, switch_signature, tmp_path, monkeypatch, shape, probe, write_step,
):
    runtime = switch_runtime
    is_two_part_document = shape == "m1_two_part_document"
    config = _config(
        switch_signature,
        tau_f=0.95,
        tau_z=-1.0,
        tau_g=-1_000_000.0,
        delta=10.0,
        m=1 if is_two_part_document else 3,
    )
    engine = _engine(runtime, config)
    records = list(engine.drain_records())
    prior_pieces = []
    if shape == "m3_document":
        text = "\n\n".join((CORPUS[0],) * 3)
        prior_pieces.append(
            SourcePiece(canon.root_id("lineage-m3-document", text), "doc", text, "lineage-m3-document")
        )
    elif is_two_part_document:
        text = f"{CORPUS[0]}\n\n{CORPUS[1]}"
        prior_pieces.append(
            SourcePiece(canon.root_id("lineage-m1-document", text), "doc", text, "lineage-m1-document")
        )
    else:
        prior_pieces.extend(_piece(CORPUS[0], f"lineage-separate-{index}") for index in range(1, 4))

    if shape == "m3_separate_ids":
        for piece in prior_pieces[:2]:
            _feed(engine, runtime, piece)
            records.extend(engine.drain_records())

    interrupted_piece = prior_pieces[-1]
    with _stop_training_at(runtime, monkeypatch, probe=probe, write_step=write_step) as error:
        with pytest.raises(ContractError) as raised:
            _feed(engine, runtime, interrupted_piece)
    assert raised.value is error, "the interruption preserves its original budget error"
    assert engine.last_change is not None, "the interrupted input retains its attempt trace"
    if write_step is not None:
        assert any(
            not write.kept and write.steps == 1 for write in engine.last_change.trace["writes"]
        ), "the injected interruption follows one real optimizer step"

    _end_feed(engine, runtime, state=True)
    records.extend(engine.drain_records())
    _close_segment(runtime)
    first_segment_records = list(records)
    first_store_lineage = {
        item_id: tuple(runtime.store.get_meta(item_id).lineage.source_root_ids)
        for item_id in runtime.store.item_ids()
    }
    first_segment_rows = runtime.rows
    first_roots = {piece.root_id for piece in prior_pieces}
    received_roots = {
        record["root_id"] for record in first_segment_records
        if record.get("record_type") == "piece"
    }

    def assert_kept_lineage_matches_snapshot(segment_records, snapshot):
        kept_writes = [
            write for record in segment_records for write in record.get("writes", ())
            if write["kept"]
        ]
        assert kept_writes, "the segment publishes a kept schema write"
        for write in kept_writes:
            assert tuple(write["source_root_ids"]) == snapshot[write["item_id"]], (
                "each kept write preserves the exact store lineage at segment close"
            )

    second_record_start = len(records)
    runtime.clock.open("feed", "in")
    next_piece = _piece(CORPUS[0], "lineage-next-feed")
    accommodated = _feed(engine, runtime, next_piece)
    assert accommodated.trace["judged"] and accommodated.trace["judged"][0].case == "accommodate", (
        "the next feed genuinely accommodates the first segment's schema"
    )
    records.extend(engine.drain_records())
    _end_feed(engine, runtime, state=True)
    records.extend(engine.drain_records())
    _close_segment(runtime)
    second_segment_records = records[second_record_start:]
    second_store_lineage = {
        item_id: tuple(runtime.store.get_meta(item_id).lineage.source_root_ids)
        for item_id in runtime.store.item_ids()
    }
    assert first_roots <= received_roots, "the first segment records each accepted input root"
    assert first_store_lineage["schema-1"] and first_roots <= set(first_store_lineage["schema-1"]), (
        "the first kept schema contains the roots received in its segment"
    )
    first_state_roots = {
        row.get("root_id") for row in first_segment_rows if row["row_type"] == "state"
    }
    assert first_roots <= first_state_roots, "the first segment records a state for each accepted input"
    assert_kept_lineage_matches_snapshot(first_segment_records, first_store_lineage)
    check_records(first_segment_records)
    check_against_ledger(
        first_segment_records,
        _roundtrip_metrics(first_segment_rows, tmp_path / "first-segment-metrics.jsonl"),
    )
    assert set(first_roots) | {next_piece.root_id} <= set(second_store_lineage["schema-1"]), (
        "the accommodated schema retains the prior roots and adds the new input"
    )
    assert_kept_lineage_matches_snapshot(second_segment_records, second_store_lineage)
    check_records(records)
    check_against_ledger(
        records,
        _roundtrip_metrics(runtime.rows, tmp_path / "both-segments-metrics.jsonl"),
    )


def test_unfinished_document_rejects_an_observation_retry_before_work(
    switch_runtime, switch_signature, switch_model_dir, tmp_path, monkeypatch,
):
    runtime = switch_runtime
    config = _config(
        switch_signature, tau_f=0.95, tau_z=-1.0, tau_g=-1_000_000.0, delta=10.0, m=1,
    )
    seed = _piece(CORPUS[0], "shape-seed")
    text = f"{CORPUS[0]}\n\n{CORPUS[1]}"
    document = SourcePiece(canon.root_id("shape-document", text), "doc", text, "shape-document")
    engine = _engine(runtime, config)
    _feed(engine, runtime, seed)
    error = ContractError(BUDGET_EXCEEDED, "first document probe stopped")

    def halt_probe(*_args, **_kwargs):
        raise error

    with monkeypatch.context() as patch:
        patch.setattr(runtime.backend, "loglik", halt_probe)
        with pytest.raises(ContractError) as raised:
            _feed(engine, runtime, document)
    assert raised.value is error

    lookups = []
    forwards = []
    search = runtime.store.search_candidates

    def watch_lookup(*args, **kwargs):
        lookups.append(True)
        return search(*args, **kwargs)

    def reserved_state():
        return (
            runtime.clock.current.n_inputs, runtime.store.current_step,
            canon.hash_obj(runtime.store.digest_part()), tuple(runtime.store.chain),
            dict(engine._completed), tuple(id(buffer) for buffer in engine.pending_buffers),
            deepcopy(engine._pending_piece_evidence),
            runtime.meter.next_call_index, len(runtime.rows), len(runtime.raw),
        )

    before = reserved_state()
    hook = runtime.backend._model.register_forward_pre_hook(lambda *_args: forwards.append(True))
    try:
        with monkeypatch.context() as patch:
            patch.setattr(runtime.store, "search_candidates", watch_lookup)
            with pytest.raises(FormatError) as raised:
                _feed(engine, runtime, replace(document, kind="obs"))
    finally:
        hook.remove()
    assert raised.value.code == BAD_REQUEST
    assert not lookups and not forwards, "mismatched rendering is rejected before lookup or model forward"
    assert reserved_state() == before, "rejection preserves the store, completion, buffer and input reservation"

    def finish_and_restore(run, learner, suffix):
        _end_feed(learner, run, state=True)
        records = learner.drain_records()
        (piece_record,) = [
            row for row in records if row["record_type"] == "piece" and row["root_id"] == document.root_id
        ]
        bundle_path = learner.save_bundle(tmp_path / f"{suffix}-bundle")
        counts = len(run.rows), len(run.raw)
        restored = trace_module.SwitchEngine.load_bundle(
            bundle_path, run.backend, config, meter=run.meter, clock=run.clock,
            observe_calls=run.observe_calls, observe_rows=lambda: run.rows,
            archive_dir=tmp_path / f"{suffix}-restored",
        )
        assert restored.bundle.store.digest_part() == run.store.digest_part()
        assert restored._completed == learner._completed
        assert restored.feed_piece(document).trace["judged"] == ()
        assert (len(run.rows), len(run.raw)) == counts
        _close_segment(run)
        check_records(records)
        check_against_ledger(records, [dict(row) for row in run.rows])
        return (
            [(row["part"], row["case"]) for row in piece_record["judged"]],
            [(meta.item_id, meta.version) for meta in restored.bundle.store.metas()],
        )

    _feed(engine, runtime, document)
    resumed = finish_and_restore(runtime, engine, "resumed")
    with contextmanager(runtime_fixture.__wrapped__)(switch_model_dir, tmp_path / "control") as control:
        control_engine = _engine(control, config)
        _feed(control_engine, control, seed)
        _feed(control_engine, control, document)
        uninterrupted = finish_and_restore(control, control_engine, "uninterrupted")

    assert resumed == uninterrupted == (
        [(1, "accommodate"), (2, "form")], [("schema-1", 2), ("schema-2", 1)],
    )


def test_interrupted_verification_keeps_mount_and_metered_stage_on_retry(
    switch_runtime, switch_signature, monkeypatch,
):
    runtime = switch_runtime
    config = _config(
        switch_signature, tau_f=0.95, tau_z=100.0, tau_g=-1.0, delta=10.0, m=1,
    )
    engine = _engine(runtime, config)
    _feed(engine, runtime, _piece(CORPUS[0], "mount-seed"))
    piece = _piece(CORPUS[0], "mount-retry")
    error = ContractError(BUDGET_EXCEEDED, "verification budget stopped")
    autograd = runtime.backend.autograd
    blocks = 0

    @contextmanager
    def stop_after_verification(call_kind):
        nonlocal blocks
        blocks += 1
        with autograd(call_kind) as model:
            yield model
        if blocks == 2:
            raise error

    start = runtime.meter.next_call_index
    with monkeypatch.context() as patch:
        patch.setattr(runtime.backend, "autograd", stop_after_verification)
        with pytest.raises(ContractError) as raised:
            _feed(engine, runtime, piece)
    assert raised.value is error
    stop = runtime.meter.next_call_index
    baseline, verification = runtime.observe_calls(start, stop)
    assert baseline["ext"] is None and verification["n_forward"] == 1
    failed = engine.last_change.trace
    assert len(failed["loads"]) == 1, "interrupted verification retains the candidate mount"
    first_load = failed["loads"][0]
    assert verification["ext"] == {"load_ms": first_load.load_ms}
    (span,) = failed["call_span"]
    assert [(stage.stage, stage.start, stage.stop) for stage in span.stages] == [
        ("baseline", start, start + 1), ("early", start + 1, stop),
    ]

    retry = _feed(engine, runtime, piece)
    (second_load,) = retry.trace["loads"]
    retry_rows = runtime.observe_calls(stop, runtime.meter.next_call_index)
    assert len(retry_rows) == 2 and retry_rows[1]["ext"] == {"load_ms": second_load.load_ms}
    _end_feed(engine, runtime, state=True)
    records = engine.drain_records()
    (joined,) = [
        record for record in records if record["record_type"] == "piece" and record["root_id"] == piece.root_id
    ]
    assert [(load["item_id"], load["version"], load["load_ms"]) for load in joined["loads"]] == [
        (load.item_id, load.version, load.load_ms) for load in (first_load, second_load)
    ]
    assert joined["tflop"] == pytest.approx(sum(row["tflop_est"] for row in (baseline, verification, *retry_rows)))
    _close_segment(runtime)
    check_records(records)
    check_against_ledger(records, [dict(row) for row in runtime.rows])


@pytest.mark.parametrize("failure_kind", ("nonfinite", "budget"))
def test_zero_step_abort_keeps_root_retryable_and_ledger_exact(
    switch_runtime, switch_signature, tmp_path, monkeypatch, failure_kind,
):
    runtime = switch_runtime
    config = _config(switch_signature, tau_f=0.95, tau_z=-1.0, tau_g=-1_000_000.0, delta=10.0, m=1)
    engine = _engine(runtime, config)
    records = list(engine.drain_records())
    original = _piece(CORPUS[0], "initial-root")
    _feed(engine, runtime, original)
    records.extend(engine.drain_records())
    retry_piece = _piece(CORPUS[0], "retry-root")
    root_key = (retry_piece.root_id, 1)
    error = ContractError(BUDGET_EXCEEDED, "first probe stopped")

    if failure_kind == "nonfinite":
        cross_entropy = torch.nn.functional.cross_entropy
        monkeypatch.setattr(
            torch.nn.functional,
            "cross_entropy",
            lambda *args, **kwargs: cross_entropy(*args, **kwargs) * math.nan,
        )
        with pytest.raises(ContractError):
            _feed(engine, runtime, retry_piece)
        monkeypatch.setattr(torch.nn.functional, "cross_entropy", cross_entropy)
    else:
        loglik = runtime.backend.loglik
        monkeypatch.setattr(runtime.backend, "loglik", lambda *args, **kwargs: (_ for _ in ()).throw(error))
        with pytest.raises(ContractError) as raised:
            _feed(engine, runtime, retry_piece)
        assert raised.value is error, "the early budget error object is preserved"
        monkeypatch.setattr(runtime.backend, "loglik", loglik)

    assert root_key not in engine._completed, "a zero-step abort leaves the root available for retry"
    failed_records = list(engine.drain_records())
    assert not any(record.get("record_type") == "piece" and record.get("root_id") == retry_piece.root_id for record in failed_records), "a zero-step abort is not projected as a closed piece"
    assert not failed_records, "a zero-step abort does not publish partial records"

    retried = _feed(engine, runtime, retry_piece)
    assert retried.trace["writes"], "retry performs the still-needed accommodation write"
    assert root_key in engine._completed, "the successful retry completes the root"
    records.extend(engine.drain_records())
    _end_feed(engine, runtime, state=True)
    records.extend(engine.drain_records())
    _close_segment(runtime)

    parsed = parse_records(b"".join(encode_record(record) for record in records))
    retry_records = [record for record in parsed if record["record_type"] == "piece" and record["root_id"] == retry_piece.root_id]
    assert len(retry_records) == 1 and retry_records[0]["writes"], "the retry has one honest write record"
    check_records(parsed)
    check_against_ledger(parsed, _roundtrip_metrics(runtime.rows, tmp_path / "metrics.jsonl"))


@pytest.mark.parametrize("failure_kind", ("nonfinite", "budget"))
def test_terminal_zero_step_abort_records_only_valid_evidence(
    switch_runtime, switch_signature, tmp_path, monkeypatch, failure_kind,
):
    runtime = switch_runtime
    config = _config(switch_signature, tau_f=0.95, tau_z=-1.0, tau_g=-1_000_000.0, delta=10.0, m=1)
    engine = _engine(runtime, config)
    records = list(engine.drain_records())
    _feed(engine, runtime, _piece(CORPUS[0], "initial-terminal"))
    records.extend(engine.drain_records())
    piece = _piece(CORPUS[0], "terminal-root")
    root_key = (piece.root_id, 1)
    error = ContractError(BUDGET_EXCEEDED, "terminal first probe stopped")

    if failure_kind == "nonfinite":
        cross_entropy = torch.nn.functional.cross_entropy
        monkeypatch.setattr(
            torch.nn.functional,
            "cross_entropy",
            lambda *args, **kwargs: cross_entropy(*args, **kwargs) * math.nan,
        )
    else:
        loglik = runtime.backend.loglik
        monkeypatch.setattr(runtime.backend, "loglik", lambda *args, **kwargs: (_ for _ in ()).throw(error))

    expected_code = INTERNAL if failure_kind == "nonfinite" else BUDGET_EXCEEDED
    with pytest.raises(ContractError) as caught:
        with runtime.meter.feeding(piece.root_id, piece.piece_id):
            engine.feed_piece(piece)
    assert caught.value.code == expected_code, "terminal failure has the expected contract error code"
    if failure_kind == "budget":
        assert caught.value is error, "terminal budget failure preserves its original exception"
    assert engine.last_change is not None, "terminal failure retains attempt evidence"
    assert engine.last_change.trace["writes"] == (), "terminal zero-step evidence has no invented write"
    assert root_key not in engine._completed, "terminal zero-step evidence leaves the root available"
    records.extend(engine.drain_records())

    _end_feed(engine, runtime, state=True)
    records.extend(engine.drain_records())
    _close_segment(runtime)

    parsed = parse_records(b"".join(encode_record(record) for record in records))
    check_records(parsed)
    check_against_ledger(parsed, _roundtrip_metrics(runtime.rows, tmp_path / "metrics.jsonl"))


def test_overlong_ambiguous_answer_is_rejected_before_completion(
    switch_runtime, switch_signature,
):
    runtime = switch_runtime
    config = _config(switch_signature, tau_f=0.95, tau_z=100.0, tau_g=-1.0, delta=10.0, m=3)
    engine = _engine(runtime, config)
    _feed(engine, runtime, _piece(CORPUS[0], "person-a"))
    _feed(engine, runtime, _piece(CORPUS[1], "person-b"))
    assert tuple(buffer.buffer_id for buffer in engine.pending_buffers) == ("buffer-1", "buffer-2"), "two independent openings remain available"
    text = "very " * 1000
    answer = SourcePiece(canon.root_id(None, text), "user-answer", text, None)
    assert len(runtime.backend.encode(text, template=True)) > runtime.backend.spec.served_w, "ambiguous fixture exceeds the served context"

    with pytest.raises(FormatError, match="exceeds the served context"):
        _feed(engine, runtime, answer)
    assert (answer.root_id, 1) not in engine._completed, "an overlong ambiguous answer is not marked complete"


def test_overlong_late_answer_is_rejected_before_completion(
    switch_runtime, switch_signature,
):
    runtime = switch_runtime
    config = _config(switch_signature, tau_f=0.95, tau_z=100.0, tau_g=-1.0, delta=10.0, m=3)
    engine = _engine(runtime, config)
    _feed(engine, runtime, _piece(CORPUS[0], "late-source"))
    _end_feed(engine, runtime, state=True)
    assert engine.route_for("schema-1") == "route-1", "the finished buffer remains attributable by its id"
    text = "very " * 1000 + "perhaps"
    answer = SourcePiece(canon.root_id(None, text), "user-answer", text, None)
    assert len(runtime.backend.encode(text, template=True)) > runtime.backend.spec.served_w, "late fixture exceeds the served context"

    with pytest.raises(FormatError, match="exceeds the served context"):
        with runtime.meter.feeding(answer.root_id, answer.piece_id):
            engine.feed_piece(answer, buffer_id="buffer-1")
    assert (answer.root_id, 1) not in engine._completed, "an overlong late answer is not marked complete"


def test_unattributed_answer_allows_later_explicit_attribution(
    switch_runtime, switch_signature, tmp_path,
):
    runtime = switch_runtime
    config = _config(switch_signature, tau_f=0.95, tau_z=100.0, tau_g=-1.0, delta=10.0, m=3)
    engine = _engine(runtime, config)
    records = list(engine.drain_records())

    _feed(engine, runtime, _piece(CORPUS[0], "person-a"))
    records.extend(engine.drain_records())
    _feed(engine, runtime, _piece(CORPUS[1], "person-b"))
    records.extend(engine.drain_records())
    assert tuple(buffer.buffer_id for buffer in engine.pending_buffers) == ("buffer-1", "buffer-2"), "two independent openings remain available"

    answer_text = "Mina and Ivo were on the pier."
    answer = SourcePiece(canon.root_id(None, answer_text), "user-answer", answer_text, None)
    unmatched = _feed(engine, runtime, answer)
    assert unmatched.trace["answer_status"] == "unattributed", "ambiguous answer remains available for attribution"
    assert (answer.root_id, 1) not in engine._completed, "unattributed answer does not consume its root"
    records.extend(engine.drain_records())

    matched = _feed(engine, runtime, answer, buffer_id="buffer-1")
    assert matched.trace["answer_status"] == "matched", "a later explicit buffer id attributes the same answer"
    assert any(write.kept for write in matched.trace["writes"]), "explicit attribution commits the selected buffer"
    assert (answer.root_id, 1) in engine._completed, "explicit attribution completes the answer root"
    records.extend(engine.drain_records())
    flushed = _end_feed(engine, runtime, state=True)
    assert all(write.kept for write in flushed.trace["writes"]), "the other pending buffer still commits"
    records.extend(engine.drain_records())

    _close_segment(runtime)
    parsed = parse_records(b"".join(encode_record(record) for record in records))
    check_records(parsed)
    check_against_ledger(parsed, _roundtrip_metrics(runtime.rows, tmp_path / "metrics.jsonl"))


def test_trace_cold_import_does_not_load_backend_or_data_extension():
    repo = Path(__file__).resolve().parents[3]
    code = "\n".join(
        (
            "import sys",
            "import fcl.model.switch",
            "assert not any(name == 'torch' or name.startswith(('transformers', 'peft', 'fcl.runtime.backend', 'fcl.model.data_ext', 'fcl.model.store')) for name in sys.modules), 'switch package eager import'",
            "import fcl.model.switch.trace",
            "assert not any(name.startswith(('fcl.runtime.backend', 'fcl.model.data_ext')) for name in sys.modules), 'trace cold import loaded runtime backend or data extension'",
        )
    )
    environment = dict(os.environ)
    environment.update(
        PYTHONDONTWRITEBYTECODE="1",
        OMP_NUM_THREADS="2",
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
    )
    for name in ("HF_HOME", "HUGGINGFACE_HUB_CACHE", "TRANSFORMERS_CACHE"):
        environment.pop(name, None)
    result = subprocess.run(
        [sys.executable, "-B", "-c", code],
        cwd=repo,
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, f"cold import gate failed: {result.stderr}"


def test_runtime_ast_and_public_entry_keep_oracle_fields_out():
    repo = Path(__file__).resolve().parents[3]
    files = (
        "fcl/model/switch/trace.py",
        "fcl/model/switch/question.py",
        "fcl/model/switch/experience.py",
        "fcl/model/switch/decision.py",
    )
    imports = []
    for name in files:
        source = (repo / name).read_text(encoding="utf-8")
        tree = ast.parse(source, filename=name)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imports.append(node.module or "")
    assert not any(name.startswith("fcl.model.data_ext") for name in imports), "learner modules have no data extension import"
    forbidden = {"gold", "oracle", "context_label", "script_id", "world_id", "after"}
    for method in (trace_module.SwitchEngine.feed_piece, trace_module.SwitchEngine.ask):
        assert forbidden.isdisjoint(inspect.signature(method).parameters), "public learner entry has no oracle inputs"


def _start_unrecordable_state_case(
    runtime, signature, monkeypatch, case, failure_at, *, emit_failure_state=False,
):
    config = _config(signature, tau_f=0.95, tau_z=-1.0, tau_g=-1_000_000.0, delta=10.0, m=1)
    engine = _engine(runtime, config)
    records = list(engine.drain_records())

    if case == "accommodation":
        _feed(engine, runtime, _piece(CORPUS[0], "state-seed"))
        records.extend(engine.drain_records())
        piece = _piece(CORPUS[0], "state-accommodation-retry")
    else:
        text = "\n\n".join(CORPUS[:3])
        piece = SourcePiece(
            canon.root_id("state-document-retry", text),
            "doc",
            text,
            "state-document-retry",
        )

    stop_at = {"write_step": 3} if failure_at == "step-3" else {"probe": failure_at}
    with (
        _stop_training_at(runtime, monkeypatch, **stop_at) as error,
        runtime.meter.feeding(piece.root_id, piece.piece_id),
    ):
        with pytest.raises(ContractError) as raised:
            engine.feed_piece(piece)
        assert raised.value is error, "the interruption propagates its original error"
        failed = engine.last_change
        assert failed is not None, "the failed CPU attempt keeps its actual trace"
        if emit_failure_state or engine.pending_state_recordable:
            runtime.meter.state(failed.size)
    if not emit_failure_state:
        records.extend(engine.drain_records())
        assert not any(
            row.get("record_type") == "piece" and row.get("root_id") == piece.root_id
            for row in records
        ), "an unrecordable attempt is not projected as a closed piece"
    return engine, piece, failed, records


@pytest.mark.parametrize(
    "case, failure_at, expected_retry_parts",
    (
        pytest.param("accommodation", 1, (1,), id="accommodation-first-probe"),
        pytest.param("document", 1, (2, 3), id="document-first-formation-probe"),
        pytest.param("document", 9, (3,), id="document-second-formation-probe"),
        pytest.param("document", "step-3", (3,), id="document-after-third-write-step"),
    ),
)
def test_unrecordable_failed_state_retries_with_accurate_parts(
    switch_runtime, switch_signature, tmp_path, monkeypatch,
    case, failure_at, expected_retry_parts,
):
    runtime = switch_runtime
    engine, piece, failed, records = _start_unrecordable_state_case(
        runtime, switch_signature, monkeypatch, case, failure_at,
    )

    assert engine.pending_state_recordable is False
    assert engine.can_record_failed_state(piece.root_id) is False
    other_root = _piece(CORPUS[3], "unrelated-state-root").root_id
    assert engine.can_record_failed_state(other_root) is False
    assert failed.trace["state_recordable"] is False

    # The helper exercised the production caller gate inside the failed feed context.
    assert not any(
        row["row_type"] == "state" and row.get("root_id") == piece.root_id
        for row in runtime.rows
    ), "the caller omits a numbered state for the unrecordable attempt"

    retried = _feed(engine, runtime, piece)
    assert [part.part for part in retried.trace["judged"]] == list(expected_retry_parts), (
        "retry judges only the unfinished parts"
    )
    target_states = [
        row for row in runtime.rows
        if row["row_type"] == "state" and row.get("root_id") == piece.root_id
    ]
    target_input_index = 2 if case == "accommodation" else 1
    assert len(target_states) == 1 and target_states[0]["input_index"] == target_input_index, (
        "the successful retry owns the original input reservation"
    )
    records.extend(engine.drain_records())
    _end_feed(engine, runtime, state=True)
    records.extend(engine.drain_records())
    _close_segment(runtime)

    runtime.clock.open("feed", "in")
    later_piece = _piece(CORPUS[3], "later-segment-input")
    _feed(engine, runtime, later_piece)
    records.extend(engine.drain_records())
    _end_feed(engine, runtime, state=True)
    records.extend(engine.drain_records())
    _close_segment(runtime)

    parsed = parse_records(b"".join(encode_record(record) for record in records))
    assert sum(record["record_type"] == "feed-end" for record in parsed) == 2, (
        "both feed segments are present in the combined record stream"
    )
    piece_records = [
        record for record in parsed
        if record["record_type"] == "piece" and record["root_id"] == piece.root_id
    ]
    assert len(piece_records) == 1, "a successful retry produces one final piece record"
    check_records(parsed)
    check_against_ledger(
        parsed,
        _roundtrip_metrics(runtime.rows, tmp_path / "metrics.jsonl"),
    )


@pytest.mark.parametrize(
    "case, failure_at",
    (
        pytest.param("accommodation", 1, id="accommodation-first-probe"),
        pytest.param("document", 1, id="document-first-formation-probe"),
        pytest.param("document", 9, id="document-second-formation-probe"),
        pytest.param("document", "step-3", id="document-after-third-write-step"),
    ),
)
def test_explicit_unrecordable_state_blocks_retry_and_feed_close(
    switch_runtime, switch_signature, monkeypatch, case, failure_at,
):
    runtime = switch_runtime
    engine, piece, failed, _records = _start_unrecordable_state_case(
        runtime, switch_signature, monkeypatch, case, failure_at,
        emit_failure_state=True,
    )

    (state_row,) = [
        row for row in runtime.rows
        if row["row_type"] == "state" and row.get("root_id") == piece.root_id
    ]
    expected_input_index = 2 if case == "accommodation" else 1
    assert state_row["input_index"] == expected_input_index, "the deliberately emitted state is numbered"

    def state_snapshot():
        return (
            canon.hash_obj(runtime.store.digest_part()),
            runtime.clock.current.n_inputs,
            runtime.meter.context, runtime.meter.next_call_index, runtime.rows,
            tuple(id(buffer) for buffer in engine.pending_buffers),
            deepcopy(engine._pending_piece_evidence), engine.last_change,
        )

    before_retry = state_snapshot()
    with pytest.raises(FormatError, match="pending_state_recordable"):
        engine.feed_piece(piece)
    assert state_snapshot() == before_retry, "an unmetered recheck leaves failed-state evidence unchanged"

    with pytest.raises(FormatError, match="pending_state_recordable"):
        _feed(engine, runtime, piece)
    assert state_snapshot() == before_retry, (
        "rejected retry cancels only its tentative reservation and preserves store and state rows"
    )

    before_close = state_snapshot()
    with pytest.raises(FormatError, match="pending_state_recordable"):
        engine.end_feed()
    assert state_snapshot() == before_close, (
        "rejected feed close preserves the original reservation, store, and emitted rows"
    )
    assert engine.pending_state_recordable is False
    assert engine.can_record_failed_state(piece.root_id) is False
    assert failed.trace["state_recordable"] is False


@pytest.mark.parametrize(
    "retry_selector",
    [
        pytest.param("buffer-2", id="changed-buffer"),
        pytest.param("omitted", id="omitted-buffer"),
        pytest.param("buffer-9", id="inactive-buffer"),
    ],
)
def test_interrupted_user_answer_retry_preserves_buffer_attribution(
    switch_runtime, switch_signature, switch_model_dir, tmp_path, monkeypatch, retry_selector,
):
    runtime = switch_runtime
    config = _config(switch_signature, tau_f=0.95, tau_z=100.0, tau_g=-1.0, delta=10.0, m=3)
    engine = _engine(runtime, config)
    first, second = _piece(CORPUS[0], "answer-buffer-one"), _piece(CORPUS[1], "answer-buffer-two")
    answer_text = "Mina and Ivo were on the pier."
    answer = SourcePiece(canon.root_id(None, answer_text), "user-answer", answer_text, None)
    _feed(engine, runtime, first)
    _feed(engine, runtime, second)
    assert tuple(buffer.buffer_id for buffer in engine.pending_buffers) == ("buffer-1", "buffer-2")

    stop, row_start = ContractError(BUDGET_EXCEEDED, "answer baseline forward completed"), len(runtime.rows)
    original_autograd, forwards = runtime.backend.autograd, []
    hook = runtime.backend._model.register_forward_pre_hook(lambda *_args: forwards.append(True))

    @contextmanager
    def interrupt_after_baseline(*args, **kwargs):
        with original_autograd(*args, **kwargs) as model:
            yield model
        raise stop

    try:
        with monkeypatch.context() as patch:
            patch.setattr(runtime.backend, "autograd", interrupt_after_baseline)
            with pytest.raises(ContractError) as raised:
                _feed(engine, runtime, answer, buffer_id="buffer-1")
    finally:
        hook.remove()
    assert raised.value is stop and len(forwards) == 1
    assert answer.root_id in engine._pending_piece_evidence
    failed_rows = tuple(dict(row) for row in runtime.rows[row_start:])
    assert sum(row["n_forward"] for row in failed_rows if row.get("row_type") == "call") == 1
    assert sum(row["n_backward"] for row in failed_rows if row.get("row_type") == "call") == 0

    def state():
        buffers = tuple((id(b), b.buffer_id, tuple(m.root_id for m in b.members)) for b in engine.pending_buffers)
        return (
            runtime.clock.current.n_inputs, runtime.meter.context, runtime.meter.next_call_index,
            runtime.store.current_step, canon.hash_obj(runtime.store.digest_part()), buffers,
            deepcopy(engine._completed), deepcopy(engine._pending_form_flush),
            deepcopy(engine._pending_piece_evidence), deepcopy(engine._pending_end_feed),
            engine._next_buffer, engine._next_item, deepcopy(engine._records),
            canon.hash_obj([dict(row) for row in runtime.rows]),
            canon.hash_obj([dict(row) for row in runtime.raw]),
        )

    before = state()
    target_calls, searches, rejected_forwards = [], [], []
    target, search = engine._answer_target, runtime.store.search_candidates

    def watch_target(*args, **kwargs):
        target_calls.append(True)
        return target(*args, **kwargs)

    def watch_search(*args, **kwargs):
        searches.append(True)
        return search(*args, **kwargs)

    hook = runtime.backend._model.register_forward_pre_hook(lambda *_args: rejected_forwards.append(True))
    try:
        with monkeypatch.context() as patch:
            patch.setattr(engine, "_answer_target", watch_target)
            patch.setattr(runtime.store, "search_candidates", watch_search)
            with pytest.raises(FormatError) as rejected:
                retry_kwargs = {} if retry_selector == "omitted" else {"buffer_id": retry_selector}
                with runtime.meter.feeding(answer.root_id, answer.piece_id):
                    engine.feed_piece(answer, **retry_kwargs)
    finally:
        hook.remove()
    assert type(rejected.value) is FormatError
    assert rejected.value.message == "unfinished answer retry must preserve buffer_id"
    assert not target_calls and not searches and not rejected_forwards
    assert state() == before, "mismatch rejection preserves store, buffers, pending evidence, counters and reservation"

    retry_start = len(runtime.rows)
    resumed = _feed(engine, runtime, answer, buffer_id="buffer-1")
    retry_rows = tuple(dict(row) for row in runtime.rows[retry_start:])
    assert resumed.trace["answer_status"] == "matched"
    assert (answer.root_id, 1) in engine._completed
    assert answer.root_id not in engine._pending_piece_evidence
    assert tuple(buffer.buffer_id for buffer in engine.pending_buffers) == ("buffer-2",)
    assert set(runtime.store.get_meta("schema-1").lineage.source_root_ids) == {first.root_id, answer.root_id}

    def totals(rows):
        calls = [row for row in rows if row.get("row_type") == "call"]
        writes = [row for row in rows if row.get("row_type") == "write" and row.get("call_kind") == "train"]
        return sum(r["n_forward"] for r in calls), sum(r["n_backward"] for r in calls), sum(r["steps"] for r in writes)

    def tflop(rows):
        calls = [row for row in rows if row.get("row_type") == "call"]
        assert all(row.get("tflop_est") is not None for row in calls)
        return math.fsum(float(row["tflop_est"]) for row in calls)

    def finish(run, learner, bundle_name):
        _end_feed(learner, run, state=True)
        records = list(learner.drain_records())
        learner.save_bundle(tmp_path / bundle_name)
        _close_segment(run)
        check_records(records)
        check_against_ledger(records, [dict(row) for row in run.rows])
        answer_records = [r for r in records if r.get("record_type") == "piece" and r.get("root_id") == answer.root_id]
        assert len(answer_records) == 1, "one answer has one piece record"
        lineage = tuple((m.item_id, m.version, m.lineage) for m in sorted(run.store.metas(), key=lambda x: x.item_id))
        return canon.hash_obj(run.store.digest_part()), lineage, answer_records[0]

    retried = finish(runtime, engine, "retried-answer-bundle")
    assert set(runtime.store.get_meta("schema-2").lineage.source_root_ids) == {second.root_id}
    with contextmanager(runtime_fixture.__wrapped__)(switch_model_dir, tmp_path / "control") as control:
        control_engine = _engine(control, config)
        _feed(control_engine, control, first)
        _feed(control_engine, control, second)
        control_start = len(control.rows)
        _feed(control_engine, control, answer, buffer_id="buffer-1")
        control_rows = tuple(dict(row) for row in control.rows[control_start:])
        uninterrupted = finish(control, control_engine, "uninterrupted-answer-bundle")

    assert retried[:2] == uninterrupted[:2], "retry preserves final store digest and source lineage"
    assert math.isclose(retried[2]["tflop"], tflop(failed_rows) + tflop(retry_rows), rel_tol=1e-12, abs_tol=1e-18)
    assert math.isclose(retried[2]["tflop"], uninterrupted[2]["tflop"] + tflop(failed_rows), rel_tol=1e-12, abs_tol=1e-18)
    failed, retry, control_cost = totals(failed_rows), totals(retry_rows), totals(control_rows)
    assert tuple(a + b for a, b in zip(failed, retry)) == (control_cost[0] + 1, control_cost[1], control_cost[2])


def _failed_state_claim_snapshot(engine, root_id):
    change = engine.last_change
    return (
        engine.pending_state_recordable,
        engine.can_record_failed_state(root_id),
        None if change is None else change.trace.get("state_input_index"),
    )


def _failed_state_claim_send(
    engine, runtime, piece, *, query_root_id=None, buffer_id=None, record_failed_state=True,
):
    if query_root_id is None:
        query_root_id = piece.root_id
    observed = {}
    with runtime.meter.feeding(piece.root_id, piece.piece_id):
        observed["active_input_index"] = runtime.meter.context.input_index
        observed["before_feed"] = _failed_state_claim_snapshot(engine, query_root_id)
        try:
            change = engine.feed_piece(piece, buffer_id=buffer_id)
        except ContractError as error:
            observed["error"] = error
            observed["after_error"] = _failed_state_claim_snapshot(engine, query_root_id)
            if record_failed_state and engine.pending_state_recordable:
                runtime.meter.state(engine.last_change.size)
                observed["state_written"] = True
            else:
                observed["state_written"] = False
            observed["after_handler"] = _failed_state_claim_snapshot(engine, query_root_id)
            return error, observed
        runtime.meter.state(change.size)
        observed["after_handler"] = _failed_state_claim_snapshot(engine, query_root_id)
        return change, observed


def _prepare_failed_state_claim_case(runtime, signature, case):
    if case == "answer-buffer":
        config = _config(
            signature, tau_f=0.95, tau_z=100.0, tau_g=-1.0, delta=10.0, m=3,
        )
    else:
        config = _config(
            signature, tau_f=0.95, tau_z=-1.0, tau_g=-1_000_000.0, delta=10.0, m=3,
        )
    engine = _engine(runtime, config)
    records = list(engine.drain_records())
    if case == "answer-buffer":
        first = _piece(CORPUS[0], "claim-buffer-one")
        second = _piece(CORPUS[1], "claim-buffer-two")
        for seed in (first, second):
            _feed(engine, runtime, seed)
            records.extend(engine.drain_records())
        answer_text = "the ferry is resting beside the pier."
        original = SourcePiece(
            canon.root_id(None, answer_text), "user-answer", answer_text, None,
        )
        return engine, original, "buffer-1", records

    document_text = "\n\n".join((CORPUS[0],) * 3)
    original = SourcePiece(
        canon.root_id("claim-document", document_text),
        "doc",
        document_text,
        "claim-document",
    )
    return engine, original, None, records


def _finish_failed_state_claim_case(engine, runtime, records, tmp_path, stem):
    failures = []
    try:
        _end_feed(engine, runtime, state=True)
    except Exception as error:
        failures.append(f"end_feed: {type(error).__name__}: {error}")
    records.extend(engine.drain_records())
    try:
        _close_segment(runtime)
    except Exception as error:
        failures.append(f"segment close: {type(error).__name__}: {error}")
    parsed = parse_records(b"".join(encode_record(record) for record in records))
    try:
        check_records(parsed)
    except Exception as error:
        failures.append(f"record check: {type(error).__name__}: {error}")
    try:
        metrics = _roundtrip_metrics(runtime.rows, tmp_path / f"{stem}.jsonl")
        check_against_ledger(parsed, metrics)
    except Exception as error:
        failures.append(f"ledger check: {type(error).__name__}: {error}")
    return parsed, failures


def _failed_state_claim_rejected_piece(case, original):
    if case == "different-root-observation":
        return _piece(CORPUS[3], "claim-other-root"), None
    if case == "same-root-observation":
        return replace(original, kind="obs"), None
    return original, "buffer-2"


@pytest.mark.parametrize(
    "boundary",
    (
        pytest.param("first-flush-loglik", id="first-flush-loglik"),
        pytest.param("after-first-real-write-step", id="after-first-real-write-step"),
    ),
)
def test_failed_state_claim_duplicate_answer_retry_is_call_scoped(
    switch_runtime, switch_signature, tmp_path, monkeypatch, boundary,
):
    runtime = switch_runtime
    engine, answer, _buffer_id, records = _prepare_failed_state_claim_case(
        runtime, switch_signature, "answer-buffer",
    )
    stop_kwargs = {"probe": 1} if boundary == "first-flush-loglik" else {"write_step": 1}
    with _stop_training_at(runtime, monkeypatch, **stop_kwargs) as stop:
        first_result, first_observed = _failed_state_claim_send(
            engine, runtime, answer, buffer_id="buffer-1",
        )
    first_change = engine.last_change
    first_input_index = first_observed["active_input_index"]
    before_retry_records = deepcopy(engine._records)
    before_retry_roots = deepcopy(engine._known_roots)
    pending = engine._pending_piece_evidence.get(answer.root_id)
    before_retry_piece_recorded = None if pending is None else pending.piece_recorded

    retry_result, retry_observed = _failed_state_claim_send(
        engine, runtime, answer, query_root_id=answer.root_id, buffer_id="buffer-1",
    )
    after_retry_pending = engine._pending_piece_evidence.get(answer.root_id)
    after_retry_piece_recorded = None if after_retry_pending is None else after_retry_pending.piece_recorded
    published_unchanged = (
        engine._records == before_retry_records
        and engine._known_roots == before_retry_roots
        and after_retry_piece_recorded == before_retry_piece_recorded
    )
    same_last_change = engine.last_change is first_change
    trace_state_index = None if first_change is None else first_change.trace.get("state_input_index")
    final_n_inputs = runtime.clock.current.n_inputs

    parsed, finish_failures = _finish_failed_state_claim_case(
        engine, runtime, records, tmp_path, f"claim-answer-{boundary}",
    )
    state_indices = [row.get("input_index") for row in runtime.rows if row["row_type"] == "state"]
    answer_records = [
        record for record in parsed
        if record.get("record_type") == "piece" and record.get("root_id") == answer.root_id
    ]
    failures = list(finish_failures)
    if first_result is not stop:
        failures.append("initial answer interruption did not preserve the injected error")
    if first_observed.get("after_error", (None,))[0] is not True:
        failures.append("recordable answer failure did not expose its first claim")
    if first_observed.get("after_error", (None, None))[1] is not True:
        failures.append("recordable answer failure did not expose can_record_failed_state")
    if first_observed.get("after_handler", (None,))[0] is not False:
        failures.append("meter.state did not immediately consume pending_state_recordable")
    if first_observed.get("after_handler", (None, None))[1] is not False:
        failures.append("meter.state did not immediately consume can_record_failed_state")
    if trace_state_index != first_input_index:
        failures.append(f"state_input_index snapshot changed from input {first_input_index}: {trace_state_index}")
    if type(retry_result) is not FormatError:
        failures.append("duplicate answer retry was not rejected as FormatError")
    elif retry_result.message != "this input already has a recorded state and completed parts":
        failures.append(f"duplicate answer rejection message changed: {retry_result.message}")
    if retry_observed.get("before_feed", (None,))[0] is not False:
        failures.append("duplicate retry inherited the previous pending_state_recordable claim")
    if retry_observed.get("before_feed", (None, None))[1] is not False:
        failures.append("duplicate retry inherited the previous can_record_failed_state claim")
    if retry_observed.get("state_written") is not False:
        failures.append("duplicate retry wrote a state for its canceled reservation")
    if not same_last_change:
        failures.append("rejected duplicate retry replaced last_change")
    if not published_unchanged or before_retry_piece_recorded is not False:
        failures.append("rejected duplicate retry prematurely published pending piece state")
    if state_indices != [1, 2, 3, None]:
        failures.append(f"state indices were {state_indices}, expected [1, 2, 3, None]")
    if final_n_inputs != 3:
        failures.append(f"n_inputs was {final_n_inputs}, expected 3")
    if len(answer_records) != 1:
        failures.append(f"answer produced {len(answer_records)} piece records, expected one")
    assert not failures, " | ".join(failures)


@pytest.mark.parametrize(
    "case",
    (
        pytest.param("different-root-observation", id="m3-document-different-root-observation"),
        pytest.param("same-root-observation", id="m3-document-same-root-observation"),
        pytest.param("answer-buffer", id="answer-buffer-one-retry-buffer-two"),
    ),
)
@pytest.mark.parametrize(
    "recovery",
    (
        pytest.param("valid-retry", id="valid-retry-then-end-feed"),
        pytest.param("immediate-end-feed", id="immediate-end-feed-settles-original"),
        pytest.param("second-recordable-failure", id="valid-retry-fails-again-recordable"),
    ),
)
def test_failed_state_claim_rejected_call_does_not_inherit_old_write_permission(
    switch_runtime, switch_signature, tmp_path, monkeypatch, case, recovery,
):
    runtime = switch_runtime
    engine, original, original_buffer, records = _prepare_failed_state_claim_case(
        runtime, switch_signature, case,
    )
    with _stop_training_at(runtime, monkeypatch, probe=1) as first_stop:
        first_result, first_observed = _failed_state_claim_send(
            engine, runtime, original, buffer_id=original_buffer, record_failed_state=False,
        )
    first_change = engine.last_change
    first_input_index = first_observed["active_input_index"]
    first_trace_state_index = (
        None if first_change is None else first_change.trace.get("state_input_index")
    )
    outside_claim = _failed_state_claim_snapshot(engine, original.root_id)
    pending = engine._pending_piece_evidence.get(original.root_id)
    before_rejected_records = deepcopy(engine._records)
    before_rejected_roots = deepcopy(engine._known_roots)
    before_rejected_piece_recorded = None if pending is None else pending.piece_recorded

    rejected_piece, rejected_buffer = _failed_state_claim_rejected_piece(case, original)
    rejected_result, rejected_observed = _failed_state_claim_send(
        engine,
        runtime,
        rejected_piece,
        query_root_id=original.root_id,
        buffer_id=rejected_buffer,
    )
    after_rejected_pending = engine._pending_piece_evidence.get(original.root_id)
    after_rejected_piece_recorded = (
        None if after_rejected_pending is None else after_rejected_pending.piece_recorded
    )
    rejected_last_change_unchanged = engine.last_change is first_change
    rejected_trace_state_index = (
        None if first_change is None else first_change.trace.get("state_input_index")
    )
    rejected_outside_claim = _failed_state_claim_snapshot(engine, original.root_id)
    original_pending_still_exists = original.root_id in engine._pending_piece_evidence
    rejected_publication_unchanged = (
        engine._records == before_rejected_records
        and engine._known_roots == before_rejected_roots
        and after_rejected_piece_recorded == before_rejected_piece_recorded
    )

    retry_result = None
    retry_observed = {}
    if recovery == "valid-retry":
        retry_result, retry_observed = _failed_state_claim_send(
            engine, runtime, original, buffer_id=original_buffer,
        )
    elif recovery == "second-recordable-failure" and case == "answer-buffer":
        second_stop = ContractError(BUDGET_EXCEEDED, "completed answer retry interrupted")
        feed_answer = engine._feed_answer

        def interrupt_completed_answer(piece, buffer_id, works, token_ids):
            feed_answer(piece, buffer_id, works, token_ids)
            raise second_stop

        with monkeypatch.context() as patch:
            patch.setattr(engine, "_feed_answer", interrupt_completed_answer)
            retry_result, retry_observed = _failed_state_claim_send(
                engine, runtime, original, buffer_id=original_buffer,
            )
    elif recovery == "second-recordable-failure":
        with _stop_training_at(runtime, monkeypatch, probe=1) as second_stop:
            retry_result, retry_observed = _failed_state_claim_send(
                engine, runtime, original, buffer_id=original_buffer,
            )
    parsed, finish_failures = _finish_failed_state_claim_case(
        engine, runtime, records, tmp_path, f"claim-{case}-{recovery}",
    )
    state_indices = [row.get("input_index") for row in runtime.rows if row["row_type"] == "state"]
    piece_records = [
        record for record in parsed
        if record.get("record_type") == "piece" and record.get("root_id") == original.root_id
    ]
    failures = list(finish_failures)
    if first_result is not first_stop:
        failures.append("initial interruption did not preserve the injected error")
    if outside_claim[0] is not True or outside_claim[1] is not True:
        failures.append("the unrecorded original failure lost its outside-block claim")
    if first_observed.get("after_error", (None, None))[:2] != (True, True):
        failures.append("the unrecorded failure did not expose both public claim APIs")
    if rejected_observed.get("active_input_index") != first_input_index + 1:
        failures.append("fresh rejected call did not reserve the next input index")
    if rejected_observed.get("before_feed", (None,))[0] is not False:
        failures.append("new active context inherited pending_state_recordable before feed_piece")
    if rejected_observed.get("before_feed", (None, None))[1] is not False:
        failures.append("new active context inherited can_record_failed_state before feed_piece")
    if type(rejected_result) is not FormatError:
        failures.append("fresh rejected call was not rejected as FormatError")
    elif case == "answer-buffer" and rejected_result.message != "unfinished answer retry must preserve buffer_id":
        failures.append(f"buffer retry rejection message changed: {rejected_result.message}")
    if rejected_observed.get("state_written") is not False:
        failures.append("fresh rejected call wrote a state for its canceled reservation")
    if rejected_outside_claim[0] is not False or rejected_outside_claim[1] is not False:
        failures.append("the rejected call left a claim outside its meter block")
    if not original_pending_still_exists:
        failures.append("rejected call removed the original pending evidence")
    if not rejected_last_change_unchanged:
        failures.append("fresh rejected call replaced the original last_change object")
    if rejected_trace_state_index != first_trace_state_index:
        failures.append("fresh rejected call changed the original state_input_index snapshot")
    if not rejected_publication_unchanged or before_rejected_piece_recorded is not False:
        failures.append("fresh rejected call prematurely published pending piece state")

    prefix = [1, 2] if case == "answer-buffer" else []
    expected_indices = [*prefix, first_input_index, None]
    if state_indices != expected_indices:
        failures.append(f"state indices were {state_indices}, expected {expected_indices}")
    if len(piece_records) != 1:
        failures.append(f"original input produced {len(piece_records)} piece records, expected one")
    if recovery == "valid-retry" and not hasattr(retry_result, "trace"):
        failures.append("valid original retry did not complete")
    if recovery == "second-recordable-failure":
        if retry_result is not second_stop:
            failures.append("second retry did not preserve its injected failure")
        if retry_observed.get("after_error", (None, None))[:2] != (True, True):
            failures.append("second original retry failure did not expose both state APIs")
        second_state_index = retry_observed.get("after_handler", (None, None, None))[2]
        if second_state_index != first_input_index:
            failures.append(
                f"second failure state_input_index was {second_state_index}, expected {first_input_index}"
            )
    assert not failures, " | ".join(failures)


def test_failed_state_claim_closed_segment_has_no_public_write_claim(
    switch_runtime, switch_signature, monkeypatch,
):
    runtime = switch_runtime
    engine, original, buffer_id, _records = _prepare_failed_state_claim_case(
        runtime, switch_signature, "different-root-observation",
    )
    with _stop_training_at(runtime, monkeypatch, probe=1) as stop:
        first_result, _observed = _failed_state_claim_send(
            engine, runtime, original, buffer_id=buffer_id, record_failed_state=False,
        )
    outside_claim = _failed_state_claim_snapshot(engine, original.root_id)
    pending_before_close = original.root_id in engine._pending_piece_evidence
    _close_segment(runtime)
    closed_claim = _failed_state_claim_snapshot(engine, original.root_id)
    pending_after_close = original.root_id in engine._pending_piece_evidence

    failures = []
    if first_result is not stop:
        failures.append("initial interruption did not preserve the injected error")
    if outside_claim[:2] != (True, True):
        failures.append("open segment lost the original outside-block claim")
    if not pending_before_close or not pending_after_close:
        failures.append("closing the segment settled or removed the pending evidence")
    if closed_claim[:2] != (False, False):
        failures.append("closed segment retained a public state-write claim")
    assert not failures, " | ".join(failures)

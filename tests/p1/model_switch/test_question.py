"""CPU question, confidence, retry, and C4 response checks."""

from __future__ import annotations

import math
from contextlib import contextmanager
from dataclasses import replace

import pytest
import torch

from fcl.contracts import canon, matching
from fcl.contracts.adapter import Generation, Question, SourcePiece
from fcl.contracts.errors import BAD_REQUEST, INTERNAL, UNSUPPORTED_OP, ContractError, FormatError
from fcl.contracts.matching import extract_answer_line
from fcl.contracts.prompt import render_prompt, render_retry
from fcl.contracts.scoring import Prediction, RunState, match_prediction
from fcl.model.contracts.ask_reply import check_reply, parse_reply
from fcl.model.contracts.clocks import SleepIndex
from fcl.model.fast.branch import BranchSpec, down_projections, init_branch
from fcl.model.store import SchemaItem, SchemaLineage, SchemaStats
from fcl.model.switch.decision import SwitchBundle as ExperienceBundle
from fcl.model.switch.experience import SwitchConfig as ExperienceConfig, SwitchEngine as ExperienceEngine
from fcl.model.switch.question import SwitchBundle, SwitchConfig, SwitchEngine
from fcl.model.switch.signals import extract_baseline_signals, extract_question_signature, verify_store_binding

QUESTION_TEXT = "What color was the badge?"
PROBE_PAIRS = (
    ("The door was open.", "blue"),
    ("The tray was empty.", "A small lamp"),
    ("The boat was waiting.", "the pier"),
    ("The floor was clean.", "four shells by the hall"),
)
OPENING_PROBES = (
    ("The door was open.", "blue"),
    ("The tray was empty.", "A small lamp"),
    ("The boat was waiting.", "the pier"),
    ("The floor was clean.", "four shells by the hall"),
)


def _question(item_id: str = "question-1", text: str = QUESTION_TEXT, options=None) -> Question:
    return Question(item_id, text, options)


def _key(runtime, signature, question: Question) -> torch.Tensor:
    return extract_question_signature(runtime.backend, signature, question.question)


def _fresh_branch(runtime, seed: int = 37):
    return init_branch(BranchSpec(), down_projections(runtime.backend._model), init_seed=seed)


def _support(runtime) -> tuple[tuple[str, tuple[int, ...]], ...]:
    return tuple(
        sorted(
            (projection.path, tuple(range(min(64, projection.in_dim))))
            for projection in down_projections(runtime.backend._model)
        )
    )


def _offset_key(key: torch.Tensor, cosine: float) -> torch.Tensor:
    orthogonal = key.roll(1) - key.dot(key.roll(1)) * key
    orthogonal = torch.nn.functional.normalize(orthogonal, dim=0)
    return torch.nn.functional.normalize(
        cosine * key + math.sqrt(1.0 - cosine * cosine) * orthogonal, dim=0,
    )


def _put_candidate(
    runtime, key: torch.Tensor, item_id: str, name: str, *, cosine: float = 1.0,
    consolidated: bool = False,
) -> None:
    item_key = key if cosine == 1.0 else _offset_key(key, cosine)
    runtime.store.add_item(
        SchemaItem(
            item_id=item_id,
            version=1,
            layer="resident",
            key=item_key,
            active_support=_support(runtime),
            name_counts=((name, 1),),
            stats=SchemaStats(),
            lineage=SchemaLineage(source_root_ids=(canon.sha256_hex(item_id.encode()),)),
            branch=_fresh_branch(runtime),
        ),
        step=runtime.store.current_step + 1,
        apply_ld7=False,
    )
    if consolidated:
        runtime.store.consolidate(item_id, SleepIndex(1), SleepIndex(1))


def _initial_binding(runtime, signature):
    return verify_store_binding(runtime.store, signature, None)


def _finish_binding(runtime, binding):
    return replace(binding, store_digest_sha256=canon.hash_obj(runtime.store.digest_part()))


def _engine(
    runtime, signature, binding, *, tau_f: float = 0.95, tau_f_q: float = 0.5,
    tau_a: float = -1.0,
) -> SwitchEngine:
    config = SwitchConfig(
        signature=signature,
        tau_f=tau_f,
        tau_g=0.0,
        tau_z=1000.0,
        default_mean=0.0,
        default_std=1.0,
        probe_pairs=PROBE_PAIRS,
        probe_sha256=canon.hash_obj([list(pair) for pair in PROBE_PAIRS]),
        k_w=1,
        eta=0.1,
        z_ref=10.0,
        delta=1.0,
        n_f=1,
        tau_f_q=tau_f_q,
        tau_a=tau_a,
    )
    return SwitchEngine(
        runtime.backend,
        config,
        SwitchBundle(runtime.store, binding),
        meter=runtime.meter,
        clock=runtime.clock,
        observe_calls=runtime.observe_calls,
        observe_rows=lambda: runtime.rows,
    )


def _experience_engine(runtime, signature, binding):
    config = ExperienceConfig(
        signature=signature,
        tau_f=1.01,
        tau_g=0.0,
        tau_z=1000.0,
        default_mean=0.0,
        default_std=1.0,
        probe_pairs=OPENING_PROBES,
        probe_sha256=canon.hash_obj([list(pair) for pair in OPENING_PROBES]),
        k_w=1,
        eta=0.1,
        z_ref=10.0,
        delta=1.0,
        n_f=1,
        m=2,
    )
    return ExperienceEngine(
        runtime.backend,
        config,
        ExperienceBundle(runtime.store, binding),
        meter=runtime.meter,
        clock=runtime.clock,
        observe_calls=runtime.observe_calls,
        observe_rows=lambda: runtime.rows,
    )


def _known_logprob(margin: float, vocab_size: int) -> float:
    logits = torch.full((vocab_size,), -60.0, dtype=torch.float32)
    logits[0] = 0.0
    logits[1] = margin
    return torch.log_softmax(logits, dim=0)[1].item()


@contextmanager
def _forced_texts(runtime, outputs):
    """Force actual greedy forwards to emit these texts, then EOS, with known logits."""
    backend = runtime.backend
    tokenizer = backend._tokenizer
    eos = tokenizer.eos_token_id
    vocabulary = len(tokenizer)
    plans = []
    for text, margins in outputs:
        answer_ids = tuple(tokenizer.encode(text, add_special_tokens=False))
        token_ids = (*answer_ids, eos)
        if isinstance(margins, (int, float)):
            logit_margins = (float(margins),) * len(token_ids)
        else:
            logit_margins = tuple(float(value) for value in margins)
            assert len(logit_margins) == len(token_ids)
        plans.append((token_ids, logit_margins))

    call_index = 0
    step_index = 0

    def force_logits(_module, _args, kwargs, output):
        nonlocal call_index, step_index
        if kwargs.get("use_cache") is not True:
            return output
        assert call_index < len(plans), "unexpected backend generation call"
        token_ids, margins = plans[call_index]
        assert step_index < len(token_ids), "generation ran past its forced EOS"
        token_id = token_ids[step_index]
        competitor = (token_id + 1) % vocabulary
        with torch.no_grad():
            output.logits.fill_(-60.0)
            output.logits[..., competitor] = 0.0
            output.logits[..., token_id] = margins[step_index]
        step_index += 1
        if token_id == eos:
            call_index += 1
            step_index = 0
        return output

    handle = backend._model.register_forward_hook(force_logits, with_kwargs=True)
    try:
        yield tuple(plans)
    finally:
        handle.remove()


def _span_value(span, name):
    return span[name] if isinstance(span, dict) else getattr(span, name)


def _calls_for(runtime, trace):
    span = trace["call_span"]
    start, stop = _span_value(span, "start"), _span_value(span, "stop")
    rows = runtime.observe_calls(start, stop)
    assert [row["call_index"] for row in rows] == list(range(start, stop))
    assert all(row["clock_id"] == _span_value(span, "clock_id") for row in rows)
    assert all(row["segment_seq"] == _span_value(span, "segment_seq") for row in rows)
    if rows:
        assert trace["tflop"] == pytest.approx(math.fsum(row["tflop_est"] for row in rows))
    return rows


def _assert_attempt_rows(runtime, attempts):
    for attempt in attempts:
        rows = runtime.observe_calls(attempt["call_index_start"], attempt["call_index_stop"])
        assert len(rows) == 1
        assert rows[0]["call_kind"] == "generate"
        assert rows[0]["retry_index"] == attempt["retry_index"]
        assert rows[0]["tokens_out"] == len(attempt["token_ids"])


def _store_snapshot(runtime, engine):
    store = runtime.store
    return (
        canon.hash_obj(store.digest_part()),
        store.metas(),
        store.chain,
        store.current_step,
        tuple(sorted(store.layer_counts().items())),
        tuple((meta.item_id, meta.stats.use_count, meta.stats.last_used_step) for meta in store.metas()),
        tuple((buffer.buffer_id, buffer.route_id) for buffer in engine.pending_buffers),
        tuple(sorted(engine._routes.items())),
        engine.bundle.binding,
    )


def _tensor_snapshot(module):
    return tuple(
        (name, value.detach().cpu().clone())
        for name, value in (*tuple(module.named_parameters()), *tuple(module.named_buffers()))
    )


def _assert_tensors_equal(before, module):
    after = _tensor_snapshot(module)
    assert [name for name, _ in before] == [name for name, _ in after]
    assert all(torch.equal(left, right) for (_, left), (_, right) in zip(before, after, strict=True))


def _baseline_logits(runtime, question: Question) -> torch.Tensor:
    backend = runtime.backend
    ids = backend.encode(render_prompt("", question.question), template=True)
    with backend.autograd("train") as model, torch.no_grad():
        return model(input_ids=torch.tensor([ids], dtype=torch.long), use_cache=False).logits.detach().cpu().clone()


def test_empty_candidates_return_clean_without_generate(switch_runtime, switch_signature):
    runtime = switch_runtime
    binding = _initial_binding(runtime, switch_signature)
    engine = _engine(runtime, switch_signature, binding)
    before = _store_snapshot(runtime, engine)
    start = len(runtime.rows)

    answer = engine.ask(_question(), tier="near", ask_index=1)

    assert answer.response_kind == "hold"
    assert answer.raw_text == "not stated"
    assert answer.answer_line == "not stated"
    assert answer.trace["candidates"] == ()
    assert answer.trace["attempts"] == ()
    assert answer.trace["confidence"] is None
    assert answer.trace["reply"] == "not stated"
    _assert_c4_scored(answer, _question(), None, None, "hold_clean")
    assert [row["call_kind"] for row in _calls_for(runtime, answer.trace)] == ["hidden"]
    assert all(row["row_type"] == "call" for row in runtime.rows[start:])
    assert _store_snapshot(runtime, engine) == before
    assert runtime.backend._deltas.names == ()


def test_below_question_fit_threshold_asks_back_without_generate(switch_runtime, switch_signature):
    runtime = switch_runtime
    question = _question()
    binding = _initial_binding(runtime, switch_signature)
    key = _key(runtime, switch_signature, question)
    _put_candidate(runtime, _offset_key(key, 0.42), "rank-a", "Mina")
    fit = runtime.store.search_candidates(key)[0][1]
    engine = _engine(runtime, switch_signature, _finish_binding(runtime, binding), tau_f_q=fit + 0.02)
    start = len(runtime.rows)

    answer = engine.ask(question, tier="near", ask_index=2)

    assert answer.response_kind == "hold"
    assert parse_reply(answer.raw_text).kind == "askback"
    _assert_c4_scored(answer, question, "Mina", "violet", "hold_askback")
    assert answer.trace["candidates"] == (("rank-a", fit),)
    assert answer.trace["attempts"] == ()
    assert [row["call_kind"] for row in _calls_for(runtime, answer.trace)] == ["hidden"]
    assert all(row["row_type"] == "call" for row in runtime.rows[start:])


def test_question_fit_threshold_is_inclusive(switch_runtime, switch_signature):
    runtime = switch_runtime
    question = _question()
    binding = _initial_binding(runtime, switch_signature)
    key = _key(runtime, switch_signature, question)
    _put_candidate(runtime, key, "rank-a", "Mina", consolidated=True)
    fit = runtime.store.search_candidates(key)[0][1]
    engine = _engine(runtime, switch_signature, _finish_binding(runtime, binding), tau_f_q=fit)

    with _forced_texts(runtime, [("violet", 5.0)]):
        answer = engine.ask(question, tier="near", ask_index=3)

    assert answer.response_kind == "answer"
    assert answer.answer_line == "violet"
    assert len(answer.trace["attempts"]) == 1
    assert [row["call_kind"] for row in _calls_for(runtime, answer.trace)] == ["hidden", "generate"]


def test_question_uses_tau_f_q_not_experience_tau_f(switch_runtime, switch_signature):
    runtime = switch_runtime
    question = _question()
    binding = _initial_binding(runtime, switch_signature)
    key = _key(runtime, switch_signature, question)
    _put_candidate(runtime, _offset_key(key, 0.7), "rank-a", "Mina")
    fit = runtime.store.search_candidates(key)[0][1]
    assert fit < 0.95
    engine = _engine(
        runtime, switch_signature, _finish_binding(runtime, binding), tau_f=fit + 0.1, tau_f_q=fit - 0.1,
    )

    with _forced_texts(runtime, [("violet", 5.0)]):
        answer = engine.ask(question, tier="near", ask_index=4)

    assert answer.response_kind == "answer"
    assert answer.trace["attempts"]
    assert answer.trace["candidates"][0][1] < engine.config.tau_f
    assert answer.trace["candidates"][0][1] >= engine.config.tau_f_q


def test_first_consolidated_candidate_generates_from_empty_slot(switch_runtime, switch_signature):
    runtime = switch_runtime
    question = _question()
    binding = _initial_binding(runtime, switch_signature)
    key = _key(runtime, switch_signature, question)
    _put_candidate(runtime, key, "rank-a", "Mina", consolidated=True)
    engine = _engine(runtime, switch_signature, _finish_binding(runtime, binding), tau_a=-0.2)
    before = _store_snapshot(runtime, engine)
    start = len(runtime.rows)

    with _forced_texts(runtime, [("violet", 5.0)]):
        answer = engine.ask(question, tier="near", ask_index=5)

    (attempt,) = answer.trace["attempts"]
    assert answer.response_kind == "answer"
    assert answer.answer_line == "violet"
    assert (attempt["slot_id_or_empty"], attempt["slot_version"]) == ("", None)
    assert answer.trace["loads"] == ()
    assert answer.trace["confidence"] == pytest.approx(_known_logprob(5.0, len(runtime.backend._tokenizer)))
    assert [row["call_kind"] for row in _calls_for(runtime, answer.trace)] == ["hidden", "generate"]
    assert all(row["row_type"] == "call" for row in runtime.rows[start:])
    assert _store_snapshot(runtime, engine) == before
    assert runtime.backend._deltas.names == ()


def test_model_self_hold_returns_c4_reply_without_retry(switch_runtime, switch_signature):
    runtime = switch_runtime
    question = _question()
    binding = _initial_binding(runtime, switch_signature)
    key = _key(runtime, switch_signature, question)
    _put_candidate(runtime, key, "rank-a", "Mina", consolidated=True)
    engine = _engine(runtime, switch_signature, _finish_binding(runtime, binding), tau_a=-0.2)

    with _forced_texts(runtime, [("not stated", 5.0)]):
        answer = engine.ask(question, tier="near", ask_index=22)

    (attempt,) = answer.trace["attempts"]
    assert attempt["raw_text"] == "not stated"
    assert attempt["selected_or_hold_reason"] == "hold_decision"
    assert answer.response_kind == "hold"
    assert answer.retry_texts == ()
    assert parse_reply(answer.raw_text).kind == "askback"
    assert [entry["retry_index"] for entry in answer.trace["attempts"]] == [0]
    assert [row["call_kind"] for row in _calls_for(runtime, answer.trace)] == ["hidden", "generate"]


@pytest.mark.parametrize(
    ("second_margin", "third_margin", "chosen_id"),
    [(2.0, 4.0, "rank-c"), (2.0, 2.0, "rank-b")],
    ids=("higher-later", "equal-keeps-rank"),
)
def test_fallback_selects_highest_confidence_and_ties_keep_rank_order(
    switch_runtime, switch_signature, second_margin, third_margin, chosen_id,
):
    runtime = switch_runtime
    question = _question()
    binding = _initial_binding(runtime, switch_signature)
    key = _key(runtime, switch_signature, question)
    for item_id, name in (("rank-a", "Mina"), ("rank-b", "Ivo"), ("rank-c", "Ada")):
        _put_candidate(runtime, key, item_id, name)
    engine = _engine(runtime, switch_signature, _finish_binding(runtime, binding), tau_a=-0.2)

    with _forced_texts(runtime, [("violet", 0.1), ("violet", second_margin), ("violet", third_margin)]):
        answer = engine.ask(question, tier="near", ask_index=6)

    attempts = answer.trace["attempts"]
    assert [attempt["slot_id_or_empty"] for attempt in attempts] == ["rank-a", "rank-b", "rank-c"]
    assert answer.response_kind == "answer"
    assert answer.answer_line == "violet"
    assert answer.trace["confidence"] == pytest.approx(
        _known_logprob(third_margin if chosen_id == "rank-c" else second_margin, len(runtime.backend._tokenizer))
    )
    selected = [attempt for attempt in attempts if attempt["selected_or_hold_reason"] == "selected"]
    assert selected and selected[-1]["slot_id_or_empty"] == chosen_id
    assert [row["call_kind"] for row in _calls_for(runtime, answer.trace)] == [
        "hidden", "generate", "generate", "generate",
    ]


def test_confidence_averages_only_valid_logprobs_excluding_eos(switch_runtime, switch_signature):
    runtime = switch_runtime
    question = _question()
    binding = _initial_binding(runtime, switch_signature)
    key = _key(runtime, switch_signature, question)
    _put_candidate(runtime, key, "rank-a", "Mina", consolidated=True)
    answer_ids = tuple(runtime.backend._tokenizer.encode("violet", add_special_tokens=False))
    answer_margins = (0.5,) * len(answer_ids)
    margins = (*answer_margins, 4.0)
    vocab_size = len(runtime.backend._tokenizer)
    token_lp = tuple(_known_logprob(value, vocab_size) for value in margins)
    expected_valid = math.fsum(token_lp[:-1]) / len(token_lp[:-1])
    expected_all = math.fsum(token_lp) / len(token_lp)
    assert expected_valid < expected_all
    tau_a = (expected_valid + expected_all) / 2.0
    engine = _engine(runtime, switch_signature, _finish_binding(runtime, binding), tau_a=tau_a)

    with _forced_texts(runtime, [("violet", margins)]):
        answer = engine.ask(question, tier="near", ask_index=7)

    (attempt,) = answer.trace["attempts"]
    assert attempt["token_ids"][-1] == runtime.backend._tokenizer.eos_token_id
    assert expected_valid < engine.config.tau_a < expected_all
    raw = [row for row in runtime.raw if row["call_kind"] == "generate"][-1]
    raw_logprobs = tuple(top[0][1] for top in raw["top_logprobs"])
    assert tuple(raw["token_ids"]) == attempt["token_ids"]
    assert raw_logprobs == pytest.approx(token_lp)
    assert math.fsum(raw_logprobs) / len(raw_logprobs) == pytest.approx(expected_all)
    assert attempt["valid_logprobs"] == pytest.approx(raw_logprobs[:-1])
    assert (
        answer.trace["confidence"], answer.response_kind
    ) == (pytest.approx(expected_valid), "hold")
    assert [row["call_kind"] for row in _calls_for(runtime, answer.trace)] == ["hidden", "generate"]


def test_answer_confidence_threshold_is_inclusive(switch_runtime, switch_signature):
    runtime = switch_runtime
    question = _question()
    binding = _initial_binding(runtime, switch_signature)
    key = _key(runtime, switch_signature, question)
    _put_candidate(runtime, key, "rank-a", "Mina", consolidated=True)
    confidence = _known_logprob(5.0, len(runtime.backend._tokenizer))
    engine = _engine(runtime, switch_signature, _finish_binding(runtime, binding), tau_a=confidence)

    with _forced_texts(runtime, [("violet", 5.0)]):
        answer = engine.ask(question, tier="near", ask_index=21)

    assert answer.response_kind == "answer"
    assert answer.trace["confidence"] == pytest.approx(engine.config.tau_a)


def test_task_tier_mismatch_is_rejected_while_feed_tier_is_preserved(
    switch_runtime, switch_signature,
):
    runtime = switch_runtime
    question = _question()
    binding = _initial_binding(runtime, switch_signature)
    key = _key(runtime, switch_signature, question)
    _put_candidate(runtime, key, "rank-a", "Mina")
    engine = _engine(runtime, switch_signature, _finish_binding(runtime, binding), tau_a=-1.0)

    with _forced_texts(runtime, [("violet", 5.0)]):
        answer = engine.ask(question, tier="far", ask_index=5)

    (attempt,) = answer.trace["attempts"]
    assert (attempt["tier"], attempt["ask_index"]) == ("far", 5)
    runtime.clock.close()
    runtime.clock.open("task", "near")
    before = len(runtime.rows), len(runtime.raw)
    meter_context = runtime.meter.context

    with pytest.raises(FormatError):
        engine.ask(question, tier="other", ask_index=6)

    assert (len(runtime.rows), len(runtime.raw)) == before
    assert runtime.meter.context == meter_context


def test_empty_logprob_vector_stays_null_and_none_is_internal(switch_runtime, switch_signature, monkeypatch):
    runtime = switch_runtime
    question = _question()
    binding = _initial_binding(runtime, switch_signature)
    key = _key(runtime, switch_signature, question)
    _put_candidate(runtime, key, "rank-a", "Mina", consolidated=True)
    engine = _engine(runtime, switch_signature, _finish_binding(runtime, binding), tau_a=0.0)

    with _forced_texts(runtime, [("", 5.0), ("violet", 5.0)]):
        answer = engine.ask(question, tier="near", ask_index=8)

    assert answer.trace["confidence"] is None
    (attempt,) = answer.trace["attempts"]
    assert attempt["token_ids"] == (runtime.backend._tokenizer.eos_token_id,)
    assert attempt["valid_logprobs"] == ()
    assert answer.retry_texts == ()
    assert answer.response_kind == "hold"

    original_generate = runtime.backend.generate

    def no_vector(*args, **kwargs):
        generated = original_generate(*args, **kwargs)
        return replace(generated, token_logprobs=None)

    monkeypatch.setattr(runtime.backend, "generate", no_vector)
    with _forced_texts(runtime, [("violet", 5.0)]):
        with pytest.raises(ContractError) as caught:
            engine.ask(question, tier="near", ask_index=9)
    assert caught.value.code == INTERNAL


@pytest.mark.parametrize(
    "generated",
    [
        Generation("violet", (1,), 4, (-0.5, -0.3)),
        Generation("violet", (1,), 4, (0.1,)),
    ],
    ids=("extra-values", "positive-value"),
)
def test_confidence_rejects_oversized_or_positive_logprobs(generated):
    with pytest.raises(ContractError) as caught:
        SwitchEngine._confidence(generated)

    assert caught.value.code == INTERNAL


@pytest.mark.parametrize(
    ("raw_text", "missing_vector"),
    [("violet\n", False), ("violet", True)],
    ids=("trailing-newline", "missing-vector"),
)
def test_opening_rejects_noncanonical_text_and_missing_vector(
    switch_runtime, switch_signature, monkeypatch, raw_text, missing_vector,
):
    runtime = switch_runtime
    text = "Ivo moved the crate into the hall."
    piece = SourcePiece(canon.root_id("piece-1", text), "obs", text, "piece-1")
    binding = _initial_binding(runtime, switch_signature)
    token_ids = runtime.backend.encode(text, template=True)
    signals = extract_baseline_signals(runtime.backend, switch_signature, token_ids)
    _put_candidate(runtime, signals.key, "rank-a", "Mina")
    binding = _finish_binding(runtime, binding)
    engine = _experience_engine(runtime, switch_signature, binding)
    original_generate = runtime.backend.generate

    def altered_generate(*args, **kwargs):
        result = original_generate(*args, **kwargs)
        return replace(
            result,
            text=raw_text,
            token_logprobs=None if missing_vector else result.token_logprobs,
        )

    monkeypatch.setattr(runtime.backend, "generate", altered_generate)
    if missing_vector:
        with runtime.meter.feeding(piece.root_id, piece.piece_id):
            with pytest.raises(ContractError) as caught:
                engine.feed_piece(piece)
        assert caught.value.code == INTERNAL
    else:
        with runtime.meter.feeding(piece.root_id, piece.piece_id):
            change = engine.feed_piece(piece)
        (opening,) = change.trace["replies"]
        assert opening.reply.kind == "askback"


@pytest.mark.parametrize("bad", ["none", "nonfinite"], ids=("none", "nonfinite"))
def test_generation_logprob_contract_errors_are_internal(
    switch_runtime, switch_signature, monkeypatch, bad,
):
    runtime = switch_runtime
    question = _question()
    binding = _initial_binding(runtime, switch_signature)
    key = _key(runtime, switch_signature, question)
    _put_candidate(runtime, key, "rank-a", "Mina", consolidated=True)
    engine = _engine(runtime, switch_signature, _finish_binding(runtime, binding))
    original_generate = runtime.backend.generate

    def invalid_result(*args, **kwargs):
        generated = original_generate(*args, **kwargs)
        if bad == "none":
            return replace(generated, token_logprobs=None)
        values = generated.token_logprobs
        assert values
        return replace(generated, token_logprobs=(math.nan, *values[1:]))

    monkeypatch.setattr(runtime.backend, "generate", invalid_result)
    with _forced_texts(runtime, [("violet", 5.0)]):
        with pytest.raises(ContractError) as caught:
            engine.ask(question, tier="near", ask_index=10)
    assert caught.value.code == INTERNAL
    assert runtime.backend._deltas.names == ()


def test_format_retry_occurs_once_across_all_candidates(switch_runtime, switch_signature):
    runtime = switch_runtime
    question = _question()
    binding = _initial_binding(runtime, switch_signature)
    key = _key(runtime, switch_signature, question)
    _put_candidate(runtime, key, "rank-a", "Mina")
    _put_candidate(runtime, key, "rank-b", "Ivo")
    engine = _engine(runtime, switch_signature, _finish_binding(runtime, binding), tau_a=-0.2)

    with _forced_texts(
        runtime,
        [
            ("violet teal", 4.0), ("jade coral", 2.0), ("violet teal", 4.0),
            ("jade coral", 2.0), ("violet teal", 4.0), ("jade coral", 2.0),
            ("violet teal", 4.0), ("jade coral", 2.0),
        ],
    ):
        answer = engine.ask(question, tier="near", ask_index=11)

    attempts = answer.trace["attempts"]
    assert sum(attempt["retry_index"] == 1 for attempt in attempts) == 1
    assert [attempt["attempt_index"] for attempt in attempts] == [1, 2, 3]
    assert [attempt["retry_index"] for attempt in attempts] == [0, 0, 1]
    assert [attempt["slot_id_or_empty"] for attempt in attempts] == ["rank-a", "rank-b", "rank-a"]
    assert [attempt["slot_version"] for attempt in attempts] == [1, 1, 1]
    assert answer.response_kind == "hold"
    assert answer.retry_texts == ()
    assert [row["call_kind"] for row in _calls_for(runtime, answer.trace)] == [
        "hidden", "generate", "generate", "generate",
    ]
    _assert_attempt_rows(runtime, attempts)


def test_late_candidate_retry_preserves_raw_retry_and_final_answer(switch_runtime, switch_signature):
    runtime = switch_runtime
    question = _question()
    binding = _initial_binding(runtime, switch_signature)
    key = _key(runtime, switch_signature, question)
    _put_candidate(runtime, key, "rank-a", "Mina")
    _put_candidate(runtime, key, "rank-b", "Ivo")
    engine = _engine(runtime, switch_signature, _finish_binding(runtime, binding), tau_a=-0.2)

    with _forced_texts(
        runtime,
        [("violet", 0.1), ("violet teal", 4.0), ("violet", 5.0), ("violet", 5.0), ("violet", 5.0)],
    ):
        answer = engine.ask(question, tier="near", ask_index=12)

    attempts = answer.trace["attempts"]
    assert [attempt["slot_id_or_empty"] for attempt in attempts] == ["rank-a", "rank-b", "rank-b"]
    assert [attempt["retry_index"] for attempt in attempts] == [0, 0, 1]
    assert answer.response_kind == "answer"
    assert answer.retry_texts == ("violet",)
    assert answer.raw_text == "violet teal"
    assert answer.answer_line == extract_answer_line(answer.retry_texts[-1]) == "violet"
    assert answer.trace["confidence"] == pytest.approx(
        math.fsum(attempts[-1]["valid_logprobs"]) / len(attempts[-1]["valid_logprobs"])
    )
    assert [row["call_kind"] for row in _calls_for(runtime, answer.trace)] == [
        "hidden", "generate", "generate", "generate",
    ]
    _assert_attempt_rows(runtime, attempts)


def _unknown_item(item_id: str, name: str | None, value: str | None):
    from fcl.contracts.files import ItemRecord, Nearest

    cell = "obs/near"
    return ItemRecord(
        item_id=item_id,
        world_id="fixture-world",
        type="unknown",
        subtype="near",
        family="F1",
        value_domain="color",
        question=QUESTION_TEXT,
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


def _assert_c4_scored(answer, question, name, value, subcategory):
    reply = parse_reply(answer.raw_text)
    assert check_reply(answer.raw_text, answer.ask_back_struct) == reply
    assert answer.answer_line == extract_answer_line(answer.raw_text)
    item = _unknown_item(question.item_id, name, value)
    direct = matching.classify(item, answer.raw_text, () if name is None else (name,))
    prediction = Prediction(
        item_id=question.item_id,
        tier="near",
        raw_text=answer.raw_text,
        retry_texts=answer.retry_texts,
        response_kind=answer.response_kind,
        logprobs_by_option=None,
        ask_back_struct=answer.ask_back_struct,
    )
    run = RunState("run-1", "gen", "obs", "PASS", 0, world_hash=canon.sha256_hex(b"fixture-world"))
    scored = match_prediction(item, prediction, () if name is None else (name,), run)
    assert (direct.category, direct.subcategory) == ("hold_appropriate", subcategory)
    assert scored is not None
    assert (scored.category, scored.subcategory) == ("hold_appropriate", subcategory)


def test_estimate_roundtrips_two_lines_with_selected_candidate_label(switch_runtime, switch_signature):
    runtime = switch_runtime
    question = _question()
    binding = _initial_binding(runtime, switch_signature)
    key = _key(runtime, switch_signature, question)
    _put_candidate(runtime, key, "rank-a", "Mina", consolidated=True)
    _put_candidate(runtime, _offset_key(key, 0.9), "rank-b", "Ivo")
    engine = _engine(runtime, switch_signature, _finish_binding(runtime, binding), tau_a=-0.2)

    with _forced_texts(runtime, [("violet", 0.1), ("violet", 0.5)]):
        answer = engine.ask(question, tier="near", ask_index=13)

    assert answer.response_kind == "hold"
    reply = parse_reply(answer.raw_text)
    assert reply.kind == "estimate"
    assert reply.nearest_name == "Ivo" and reply.value == "violet"
    assert len(answer.raw_text.splitlines()) == 2
    assert answer.answer_line == extract_answer_line(answer.raw_text)
    assert check_reply(answer.raw_text, answer.ask_back_struct) == reply
    _assert_c4_scored(answer, question, "Ivo", "violet", "hold_estimate")
    assert answer.trace["loads"][0]["item_id"] == "rank-b"
    assert answer.trace["attempts"] and len(answer.trace["attempts"]) <= 2


def test_question_success_and_backend_failure_preserve_slot_and_state(
    switch_runtime, switch_signature,
):
    runtime = switch_runtime
    question = _question()
    binding = _initial_binding(runtime, switch_signature)
    key = _key(runtime, switch_signature, question)
    _put_candidate(runtime, key, "rank-a", "Mina")
    engine = _engine(runtime, switch_signature, _finish_binding(runtime, binding), tau_a=-0.2)
    before_store = _store_snapshot(runtime, engine)
    before_tensors = _tensor_snapshot(runtime.backend._model)
    before_logits = _baseline_logits(runtime, question)
    start = len(runtime.rows)

    with _forced_texts(runtime, [("violet", 5.0)]):
        answer = engine.ask(question, tier="near", ask_index=14)
    stop = len(runtime.rows)

    assert answer.response_kind == "answer"
    (load,) = answer.trace["loads"]
    assert (load["item_id"], load["version"]) == ("rank-a", 1)
    assert load["load_ms"] >= 0.0
    assert runtime.backend._deltas.names == ()
    assert _store_snapshot(runtime, engine) == before_store
    _assert_tensors_equal(before_tensors, runtime.backend._model)
    after_logits = _baseline_logits(runtime, question)
    assert torch.equal(before_logits, after_logits)
    assert all(row["row_type"] == "call" for row in runtime.rows[start:stop])

    before_store = _store_snapshot(runtime, engine)
    before_tensors = _tensor_snapshot(runtime.backend._model)
    before_logits = _baseline_logits(runtime, question)
    start = len(runtime.rows)
    failure = RuntimeError("forced backend failure")

    def fail_after_forward(_module, _args, kwargs, _output):
        if kwargs.get("use_cache") is True:
            assert runtime.backend._deltas.names == ("fast",)
            raise failure

    handle = runtime.backend._model.register_forward_hook(fail_after_forward, with_kwargs=True)
    try:
        with pytest.raises(RuntimeError, match="forced backend failure"):
            engine.ask(question, tier="near", ask_index=15)
    finally:
        handle.remove()
    stop = len(runtime.rows)

    assert runtime.backend._deltas.names == ()
    assert _store_snapshot(runtime, engine) == before_store
    _assert_tensors_equal(before_tensors, runtime.backend._model)
    assert torch.equal(before_logits, _baseline_logits(runtime, question))
    assert all(row["row_type"] == "call" for row in runtime.rows[start:stop])
    assert all(row["call_kind"] in ("hidden", "generate") for row in runtime.rows[start:stop])


def test_unavailable_preflight_reserves_sixteen_tokens_and_allows_equality(
    switch_runtime, switch_signature,
):
    runtime = switch_runtime
    question = _question(text="What color was the badge? " * 30)
    binding = _initial_binding(runtime, switch_signature)
    engine = _engine(runtime, switch_signature, binding)
    prompt = render_prompt("", question.question)
    prompt_tokens = runtime.backend.count_tokens(prompt)
    runtime.backend._spec = replace(runtime.backend._spec, served_w=prompt_tokens + 15)
    start = len(runtime.rows)

    unavailable = engine.ask(question, tier="near", ask_index=16)

    assert unavailable.response_kind == "unavailable"
    assert unavailable.trace["unavailable"] == {
        "text_sha256": canon.sha256_hex(prompt.encode()),
        "reserve_tokens": 16,
    }
    assert unavailable.trace["attempts"] == ()
    assert runtime.rows[start:] == ()

    runtime.backend._spec = replace(runtime.backend._spec, served_w=prompt_tokens + 16)
    equality_start = len(runtime.rows)
    equal = engine.ask(question, tier="near", ask_index=17)
    assert equal.response_kind == "hold"
    assert [row["call_kind"] for row in _calls_for(runtime, equal.trace)] == ["hidden"]
    assert all(row["row_type"] == "call" for row in runtime.rows[equality_start:])


def test_retry_length_overflow_is_recorded_without_second_generation(switch_runtime, switch_signature):
    runtime = switch_runtime
    question = _question()
    binding = _initial_binding(runtime, switch_signature)
    key = _key(runtime, switch_signature, question)
    _put_candidate(runtime, key, "rank-a", "Mina", consolidated=True)
    engine = _engine(runtime, switch_signature, _finish_binding(runtime, binding), tau_a=-0.2)
    prompt = render_prompt("", question.question)
    retry_prompt = render_retry(prompt, "violet teal")
    prompt_tokens = runtime.backend.count_tokens(prompt)
    retry_tokens = runtime.backend.count_tokens(retry_prompt)
    assert retry_tokens > prompt_tokens
    runtime.backend._spec = replace(runtime.backend._spec, served_w=prompt_tokens + 16)

    with _forced_texts(runtime, [("violet teal", 4.0)]):
        answer = engine.ask(question, tier="near", ask_index=18)

    assert answer.response_kind == "hold"
    assert len(answer.trace["attempts"]) == 1
    assert answer.trace["attempts"][0]["retry_index"] == 0
    assert answer.trace["retry_skipped"] is True
    assert [row["call_kind"] for row in _calls_for(runtime, answer.trace)] == ["hidden", "generate"]


def test_mode_and_options_are_rejected_before_backend_calls(switch_runtime, switch_signature):
    runtime = switch_runtime
    binding = _initial_binding(runtime, switch_signature)
    engine = _engine(runtime, switch_signature, binding)
    start = len(runtime.rows)

    with pytest.raises(ContractError) as mode_error:
        engine.ask(_question(), mode="choice", tier="near", ask_index=19)
    assert mode_error.value.code == UNSUPPORTED_OP
    with pytest.raises(ContractError) as options_error:
        engine.ask(_question(options=("violet",)), tier="near", ask_index=20)
    assert options_error.value.code == BAD_REQUEST
    assert runtime.rows[start:] == ()


@pytest.mark.parametrize("bad_binding", ["missing", "stale"])
def test_binding_failure_precedes_lookup_and_forward(switch_runtime, switch_signature, monkeypatch, bad_binding):
    runtime = switch_runtime
    question = _question()
    binding = _initial_binding(runtime, switch_signature)
    key = _key(runtime, switch_signature, question)
    _put_candidate(runtime, key, "rank-a", "Mina")
    engine = _engine(runtime, switch_signature, _finish_binding(runtime, binding))
    if bad_binding == "missing":
        engine.bundle = replace(engine.bundle, binding=None)
    else:
        engine.bundle = replace(
            engine.bundle,
            binding=replace(engine.bundle.binding, store_digest_sha256="0" * 64),
        )

    def fail_lookup(*_args, **_kwargs):
        pytest.fail("binding must be checked before candidate lookup")

    monkeypatch.setattr(runtime.store, "search_candidates", fail_lookup)
    start = len(runtime.rows)
    with pytest.raises(ContractError):
        engine.ask(question, tier="near", ask_index=23)
    assert runtime.rows[start:] == ()

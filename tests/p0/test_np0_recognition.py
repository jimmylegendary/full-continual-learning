from __future__ import annotations

import hashlib
import math
from collections.abc import Sequence
from dataclasses import replace
from types import MappingProxyType

import pytest

from fcl.bench.arms.np0_recognition import (
    CRP_WEIGHT,
    DECISION_SCHEMA_VERSION,
    RECOGNITION_GAP,
    RECOGNITION_HIGH,
    RECOGNITION_LOW,
    RECOGNITION_PROMPT_SHA256,
    RECOGNITION_PROMPT_TEMPLATE,
    recognize,
)
from fcl.bench.arms.np0_records import (
    Np0State,
    SchemaKey,
    apply_create,
    apply_hold,
    apply_read,
    apply_update,
    candidate_evidence_roots,
    empty_state,
    make_schema_id,
    state_digest,
)
from fcl.contracts.adapter import BackendSpec, GeneratedText, Generation, Score, SourcePiece
from fcl.contracts.canon import hash_obj, json_bytes, parse_json
from fcl.contracts.clock import SegmentClock
from fcl.contracts.errors import BUDGET_EXCEEDED, INTERNAL, ContractError
from fcl.contracts.meter import MeterContext, MeterRecorder


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _piece(text: str, *, piece_id: str | None = None) -> SourcePiece:
    return SourcePiece.from_payload({"kind": "doc", "text": text, "piece_id": piece_id})


def _create(
    state: Np0State, text: str, note: str = "Pattern summary.",
) -> tuple[Np0State, SourcePiece]:
    piece = _piece(text)
    return apply_create(state, piece, GeneratedText(note, (piece.root_id,))), piece


def _key(piece: SourcePiece, version: int = 1) -> SchemaKey:
    return SchemaKey(make_schema_id(piece.root_id), version)


def _chat_text(prompt: str) -> str:
    return f"<start> <user> {prompt} <end> <assistant>"


def _prompt(evidence: str = "") -> str:
    return f"Assess the fit of the next observation.\n\nSchema:\n{evidence}\n\nNext observation:"


class _FakeBackend:
    def __init__(
        self,
        scores: Sequence[Score | Exception] = (),
        *,
        served_w: int = 512,
        meter: MeterRecorder | None = None,
    ):
        self.spec = BackendSpec("fixture", None, "cpu", "float32", served_w)
        self.meter = meter
        self._scores = iter(scores)
        self.events: list[tuple] = []
        self.requests: list[tuple[str, tuple[str, ...]]] = []
        self.raw_calls: list[dict] = []
        self.generate_calls: list[str] = []

    def count_tokens(self, prompt: str) -> int:
        self.events.append(("count_tokens", prompt))
        return len(_chat_text(prompt).split())

    def encode(self, text: str, *, template: bool) -> tuple[int, ...]:
        self.events.append(("encode", text, template))
        return tuple(len(word) for word in (_chat_text(text) if template else text).split())

    def loglik(self, context: str, continuations: Sequence[str]) -> tuple[Score, ...]:
        self.events.append(("loglik", context))
        self.requests.append((context, tuple(continuations)))
        results = []
        for continuation in continuations:
            chat_text = _chat_text(context)
            tokens_in = len(chat_text.split())
            score = next(self._scores, Score(-8.0, len(continuation.split())))
            if isinstance(score, Exception):
                raise score
            self.raw_calls.append({
                "call_kind": "loglik",
                "prompt_sha256": _digest(context),
                "input_sha256": _digest(chat_text),
                "continuation_sha256": _digest(continuation),
                "tokens_in": tokens_in,
                "ll_sum": score.ll_sum,
                "n_tokens": score.n_tokens,
            })
            if self.meter is not None:
                self.meter.call(
                    "loglik", tokens_in_logical=tokens_in, tokens_out=score.n_tokens, wall_ms=1.0,
                )
            results.append(score)
        return tuple(results)

    def generate(self, prompt: str, **kwargs) -> Generation:
        self.generate_calls.append(prompt)
        return Generation("no structured output", (1,), len(_chat_text(prompt).split()))


def test_recognition_template_and_comparison_constants_are_fixed() -> None:
    assert RECOGNITION_PROMPT_TEMPLATE == {
        "prompt": _prompt("{context}"),
        "part": "[{origin}]\n{text}",
        "separator": "\n",
    }
    assert RECOGNITION_PROMPT_SHA256 == hash_obj(RECOGNITION_PROMPT_TEMPLATE)
    assert (RECOGNITION_LOW, RECOGNITION_HIGH, RECOGNITION_GAP, CRP_WEIGHT) == (0.0, 0.25, 0.05, 0.10)
    assert DECISION_SCHEMA_VERSION == "fcl.np0-decision/v1"


def test_empty_terms_hold_without_tokenizing_or_scoring() -> None:
    state, _ = _create(empty_state(), "amber river")
    backend = _FakeBackend()

    result = recognize(state, _piece("!!!"), backend)

    assert (result.status, result.reason) == ("hold", "empty_terms")
    assert result.terms == frozenset()
    assert result.candidates == result.scores == ()
    assert result.selected_head is None
    assert backend.events == []
    assert backend.generate_calls == []


@pytest.mark.parametrize("has_nonmatching_head", [False, True], ids=["empty-state", "zero-overlap"])
def test_no_candidate_scores_the_new_hypothesis(has_nonmatching_head: bool) -> None:
    state = empty_state()
    if has_nonmatching_head:
        state, _ = _create(state, "quiet hillside", "Amber river.")
        state = apply_hold(state, _piece("Amber river was observed."))
    backend = _FakeBackend([Score(-7.25, 2)])

    result = recognize(state, _piece("Amber river"), backend)

    assert backend.requests == [(_prompt(), ("\nAmber river",))]
    assert backend.generate_calls == []
    assert (result.status, result.reason) == ("no_candidate", "no_candidate")
    assert result.candidates == ()
    assert result.selected_head is None
    assert result.to_step_fields() == {
        "candidates": [],
        "scores": [{
            "call_ordinal": 1,
            "prompt_sha256": _digest(_prompt()),
            "continuation_sha256": _digest("\nAmber river"),
            "ll_sum": -7.25,
            "n_tokens": 2,
            "adjusted": 0.0,
        }],
        "selected_head": None,
    }


def test_shortlist_uses_unique_normalized_terms_and_keeps_only_three_matching_heads() -> None:
    state, earlier = _create(empty_state(), "CAFÉ 한글 anchor")
    state, later = _create(state, "beta 42 older")
    state, largest = _create(state, "CAFE\u0301 BETA ４２ highest")
    state, _ = _create(state, "beta spare")
    state, _ = _create(state, "cedar silent", "Café beta 42 한글.")
    state = apply_hold(state, _piece("Café beta 42 한글 held"))
    incoming = _piece("ＣＡＦÉ! Café BETA ４２ 한글")
    backend = _FakeBackend()
    before = state_digest(state)

    result = recognize(state, incoming, backend)

    assert result.terms == frozenset({"café", "beta", "42", "한글"})
    assert [candidate.schema_key for candidate in result.candidates] == [_key(largest), _key(earlier), _key(later)]
    assert [candidate.overlap for candidate in result.candidates] == [0.75, 0.50, 0.50]
    expected_contexts = [_prompt()] + [
        _prompt(f"[observed]\n{piece.text}\n[generated]\nPattern summary.")
        for piece in (largest, earlier, later)
    ]
    assert backend.requests == [(context, ("\n" + incoming.text,)) for context in expected_contexts]
    assert len(result.scores) == 4
    assert state_digest(state) == before


def test_active_version_renders_its_source_roots_in_order_with_generated_provenance() -> None:
    state, creation = _create(empty_state(), "beta historical", "Old note.")
    schema_id = _key(creation).schema_id
    first = _piece("Café first {note}")
    second = _piece("café second\nline")
    third = _piece("Café third")
    state = apply_read(apply_read(state, first, schema_id), second, schema_id)
    abstraction = GeneratedText("Current pattern.", candidate_evidence_roots(state, schema_id, third))
    state = apply_update(state, third, schema_id, abstraction)
    backend = _FakeBackend()

    result = recognize(state, _piece("beta café"), backend)

    assert result.to_step_fields()["candidates"] == [{
        "schema_key": {"schema_id": schema_id, "version": 2},
        "member_count": 4,
        "overlap": 0.5,
    }]
    evidence = "\n".join(
        [f"[observed]\n{piece.text}" for piece in (first, second, third)]
        + ["[generated]\nCurrent pattern."]
    )
    assert backend.requests == [(_prompt(), ("\nbeta café",)), (_prompt(evidence), ("\nbeta café",))]
    assert result.selected_head == _key(creation, 2)


@pytest.mark.parametrize("excess", [0, 1], ids=["exact-W", "one-over-W"])
def test_preflight_checks_full_chat_window_for_every_prompt_before_scoring(excess: int) -> None:
    state, _ = _create(empty_state(), "amber short")
    state, _ = _create(state, "amber with one much longer source document")
    incoming = _piece("amber report")
    continuation = "\n" + incoming.text
    contexts = (
        _prompt(),
        _prompt("[observed]\namber short\n[generated]\nPattern summary."),
        _prompt("[observed]\namber with one much longer source document\n[generated]\nPattern summary."),
    )
    required_w = len(_chat_text(contexts[-1]).split()) + len(continuation.split())
    backend = _FakeBackend(served_w=required_w - excess)

    result = recognize(state, incoming, backend)

    assert backend.generate_calls == []
    if excess:
        assert backend.requests == []
        assert (result.status, result.reason) == ("hold", "recognition_window")
        assert len(result.candidates) == 2
        assert result.scores == ()
        assert result.selected_head is None
    else:
        assert backend.requests == [(context, (continuation,)) for context in contexts]
        assert len(result.scores) == 3
    assert backend.events[:4] == [
        ("encode", continuation, False),
        *(("count_tokens", context) for context in contexts),
    ]


def test_relative_score_divides_by_tokens_and_adds_live_member_prior() -> None:
    state, creation = _create(empty_state(), "café amber")
    state = apply_read(state, _piece("another member"), _key(creation).schema_id)
    ll_new, ll_candidate, tokens = -12.0, -11.599998, 4
    backend = _FakeBackend([Score(ll_new, tokens), Score(ll_candidate, tokens)])

    result = recognize(state, _piece("café amber cobalt reed"), backend)

    expected = (ll_candidate - ll_new) / tokens + 0.10 * math.log(2)
    assert result.best_score < RECOGNITION_HIGH
    assert result.best_score == round(expected, 6)
    assert result.scores[0].adjusted == 0.0
    assert result.scores[1].adjusted == expected
    assert result.scores[1].adjusted != result.best_score
    assert result.selected_head == _key(creation)


@pytest.mark.parametrize(
    ("best", "second", "status", "reason"),
    [
        (0.1499994, 0.10000049, "hold", "ambiguous"),
        (0.1499996, 0.10000049, "ready", None),
        (0.10000049, 0.05000051, "hold", "ambiguous"),
        (0.02, -0.000001, "ready", None),
    ],
    ids=["gap-049999", "gap-050000", "rounded-gap-049999", "second-below-low"],
)
def test_gap_compares_rounded_existing_scores(
    best: float, second: float, status: str, reason: str | None,
) -> None:
    state, _ = _create(empty_state(), "amber earlier")
    state, winner = _create(state, "amber later")
    baseline = -1.0
    backend = _FakeBackend([
        Score(baseline, 2), Score(baseline + 2 * second, 2), Score(baseline + 2 * best, 2),
    ])
    digest_before = state_digest(state)

    result = recognize(state, _piece("amber report"), backend)

    assert (result.status, result.reason) == (status, reason)
    assert result.selected_head == (_key(winner) if status == "ready" else None)
    assert len(result.scores) == 3
    assert [score.comparison_score for score in result.scores[1:]] == [round(second, 6), round(best, 6)]
    assert len(backend.requests) == len(backend.raw_calls) == 3
    assert backend.generate_calls == []
    assert state_digest(state) == digest_before


@pytest.mark.parametrize("margin", [0.0, 0.01], ids=["tie-with-new", "near-new"])
def test_new_hypothesis_is_only_a_baseline(margin: float) -> None:
    state, candidate = _create(empty_state(), "amber known")
    backend = _FakeBackend([Score(-4.0, 2), Score(-4.0 + 2 * margin, 2)])

    result = recognize(state, _piece("amber report"), backend)

    assert (result.status, result.reason) == ("ready", None)
    assert result.best_score == margin
    assert result.selected_head == _key(candidate)


def test_score_ties_use_shortlist_order_even_if_the_head_map_is_reordered() -> None:
    first, second = sorted(
        (_piece("amber first"), _piece("amber second")),
        key=lambda piece: _key(piece).schema_id,
        reverse=True,
    )
    state, _ = _create(empty_state(), first.text)
    state, _ = _create(state, second.text)
    reordered = replace(state)
    # Preserve the same records and vary only iteration order at the recognition boundary.
    object.__setattr__(
        reordered, "active_heads", MappingProxyType(dict(reversed(tuple(state.active_heads.items())))),
    )
    assert tuple(state.active_heads) != tuple(reordered.active_heads)
    scores = [Score(-4.0, 2), Score(-4.2000002, 2), Score(-4.1999998, 2)]

    baseline_result = recognize(state, _piece("amber report"), _FakeBackend(scores))
    reordered_result = recognize(reordered, _piece("amber report"), _FakeBackend(scores))

    assert baseline_result.selected_head == reordered_result.selected_head == _key(first)
    assert baseline_result.to_step_fields() == reordered_result.to_step_fields()
    assert baseline_result.best_score == -0.1


@pytest.mark.parametrize(
    "invalid",
    [
        Score(math.nan, 2),
        Score(math.inf, 2),
        Score(-math.inf, 2),
        Score(-4.0, 0),
        Score(-4.0, -1),
        Score(-4.0, True),
        Score(-4.0, False),
        Score(-4.0, 2.0),
    ],
    ids=["nan", "positive-inf", "negative-inf", "zero", "negative", "true", "false", "float"],
)
@pytest.mark.parametrize("has_candidate", [False, True], ids=["new", "candidate"])
def test_invalid_scores_raise_internal(has_candidate: bool, invalid: Score) -> None:
    state, _ = _create(empty_state(), "amber known") if has_candidate else (empty_state(), None)
    scores = [Score(-8.0, 2), invalid] if has_candidate else [invalid]
    backend = _FakeBackend(scores)

    with pytest.raises(ContractError) as caught:
        recognize(state, _piece("amber report"), backend)

    assert caught.value.code == INTERNAL
    assert len(backend.requests) == len(scores)


@pytest.mark.parametrize(
    "scores",
    [[Score(-2.0, 2), Score(-1.0, 3)], [Score(-1e308, 2), Score(1e308, 2)]],
    ids=["token-count-mismatch", "nonfinite-adjusted"],
)
def test_incomparable_scores_raise_internal(scores: list[Score]) -> None:
    state, _ = _create(empty_state(), "amber known")
    backend = _FakeBackend(scores)

    with pytest.raises(ContractError) as caught:
        recognize(state, _piece("amber report"), backend)

    assert caught.value.code == INTERNAL
    assert len(backend.requests) == 2


@pytest.mark.parametrize("failure_at", [0, 1], ids=["new", "candidate"])
def test_budget_error_propagates_unchanged(failure_at: int) -> None:
    state, _ = _create(empty_state(), "amber known")
    error = ContractError(BUDGET_EXCEEDED, "fixture budget reached")
    backend = _FakeBackend([Score(-8.0, 2)] * failure_at + [error])

    with pytest.raises(ContractError) as caught:
        recognize(state, _piece("amber report"), backend)

    assert caught.value is error
    assert len(backend.requests) == failure_at + 1


def test_recognition_calls_match_raw_and_meter_rows() -> None:
    state, _ = _create(empty_state(), "café known")
    state, _ = _create(state, "café alternate")
    incoming = _piece("café report", piece_id="report")
    continuation = "\n" + incoming.text
    rows: list[dict] = []
    timer = SegmentClock("recognition", clock_id="test-clock")
    timer.open("feed", "in")
    meter = MeterRecorder(
        timer, rows.append, MeterContext(context_limit=512), next_call_index=19,
    )
    backend = _FakeBackend([Score(-8.0, 2), Score(-7.0, 2), Score(-9.0, 2)], meter=meter)

    with meter.feeding(incoming.root_id, incoming.piece_id):
        result = recognize(state, incoming, backend, start_ordinal=7)

    assert backend.generate_calls == []
    assert len(result.scores) == len(backend.raw_calls) == len(rows) == 3
    assert [row["call_index"] for row in rows] == [19, 20, 21]
    assert [score.call_ordinal for score in result.scores] == [7, 8, 9]
    assert meter.next_call_index == 22
    records = parse_json(json_bytes(result.to_step_fields()))
    assert set(records) == {"candidates", "scores", "selected_head"}
    for request, score, raw, metric, record in zip(
        backend.requests, result.scores, backend.raw_calls, rows, records["scores"], strict=True,
    ):
        context, _ = request
        assert raw["continuation_sha256"] == score.continuation_sha256 == _digest(continuation)
        assert raw["prompt_sha256"] == score.prompt_sha256 == _digest(context)
        assert raw["input_sha256"] == _digest(_chat_text(context))
        assert raw["ll_sum"] == score.ll_sum
        assert raw["n_tokens"] == score.n_tokens == metric["tokens_out"] == len(continuation.split())
        assert raw["tokens_in"] == metric["tokens_in_logical"] == len(_chat_text(context).split())
        assert raw["call_kind"] == metric["call_kind"] == "loglik"
        assert metric["n_forward"] == 1
        assert metric["item_or_piece_id"] == incoming.piece_id
        assert record == {
            "call_ordinal": score.call_ordinal, "prompt_sha256": raw["prompt_sha256"],
            "continuation_sha256": raw["continuation_sha256"], "ll_sum": raw["ll_sum"],
            "n_tokens": raw["n_tokens"], "adjusted": score.adjusted,
        }

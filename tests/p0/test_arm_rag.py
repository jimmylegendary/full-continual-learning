"""BM25 retrieval and transformer adapter contract checks."""

from __future__ import annotations

import hashlib
import math
from types import ModuleType, SimpleNamespace

import pytest

from fcl.bench.arms import manifest, rag
from fcl.bench.arms.adapter import TransformerAdapter
from fcl.contracts import registry
from fcl.contracts.adapter import SourcePiece
from fcl.contracts.files import Question
from tests.contract.conformance import AdapterConformance, Subject
from tests.p0 import tiny_model

TINY = "local:fcl-tests/random-init-tiny"


def _piece(name: str, text: str, *, ledger_index: int | None = None) -> SourcePiece:
    root_id = hashlib.sha256(name.encode("utf-8")).hexdigest()
    return SourcePiece(
        root_id=root_id,
        kind="observation",
        text=text,
        ledger_index=ledger_index,
    )


class _Backend:
    model_record = {"chat_template_sha256": None}
    spec = SimpleNamespace(served_w=2048)

    def count_tokens(self, text: str) -> int:
        return 0

    def generate(self, prompt: str, *, max_new_tokens: int, retry_index: int = 0):
        return SimpleNamespace(text="Answer: alpha")

    def loglik(self, context: str, continuations):
        return tuple(SimpleNamespace(ll_sum=-1.0, n_tokens=1) for _ in continuations)


def _open_adapter(monkeypatch) -> TransformerAdapter:
    monkeypatch.setitem(registry.ARMS["transformer"], rag.NAME, None)
    adapter = TransformerAdapter()
    spec = SimpleNamespace(
        checkpoint=None,
        arm=rag.NAME,
        diagnostic_input=None,
    )
    adapter.open_session(spec, _Backend(), None)
    return adapter


def test_bm25_hand_score_top_k_and_empty_documents():
    assert rag.K == 8
    assert rag.K1 == pytest.approx(1.2)
    assert rag.B == pytest.approx(0.75)
    first = _piece("first", "alpha alpha beta")
    second = _piece("second", "alpha beta")
    third = _piece("third", "beta gamma")
    index = rag.BM25Index((first, second, third))

    inverse_frequency = math.log1p((3 - 2 + 0.5) / (2 + 0.5))
    average_length = 7 / 3
    first_expected = inverse_frequency * (2 * (rag.K1 + 1)) / (
        2 + rag.K1 * (1 - rag.B + rag.B * 3 / average_length)
    )
    second_expected = inverse_frequency * (rag.K1 + 1) / (
        1 + rag.K1 * (1 - rag.B + rag.B * 2 / average_length)
    )
    assert index.scores("alpha alpha") == pytest.approx(
        (first_expected, second_expected, 0.0)
    )
    assert index.select("alpha") == (first, second, third)

    tied = tuple(_piece(f"tie-{number}", "target") for number in range(9))
    assert rag.BM25Index(tied).select("target") == tied[:8]

    with_late_hit = tuple(_piece(f"zero-{number}", "other") for number in range(9)) + (
        _piece("late-hit", "needle"),
    )
    selected = rag.BM25Index(with_late_hit).select("needle")
    assert selected == (*with_late_hit[:7], with_late_hit[-1])
    assert selected[-1] is with_late_hit[-1]
    assert rag.BM25Index().select("target") == ()
    empty = (_piece("empty-1", "!"), _piece("empty-2", "  "))
    empty_index = rag.BM25Index(empty)
    assert empty_index.scores("target") == (0.0, 0.0)
    assert empty_index.select("target") == empty


def test_bm25_normalizes_unicode_letter_and_number_tokens():
    piece = _piece("unicode", "ＦＯＯ café １２")
    index = rag.BM25Index((piece,))

    assert index.scores("foo CAFÉ 12") == pytest.approx((math.log1p(1 / 3) * 3,))
    assert index.select("foo CAFÉ 12") == (piece,)


def test_arm_manifest_seals_bm25_rules_and_preserves_module_override(monkeypatch):
    _open_adapter(monkeypatch)
    settings = manifest.arm_settings(rag.NAME, False)
    assert {key: settings[key] for key in rag.ARM_SETTINGS} == rag.ARM_SETTINGS

    double = ModuleType("rag-test-double")
    double.NAME = rag.NAME
    double.CONTEXT_SCHEME = "test-context"
    double.CONTEXT_FROM_RECORDS = True
    monkeypatch.setitem(manifest.ARM_MODULES, rag.NAME, double)
    test_settings = manifest.arm_settings(rag.NAME, False)
    assert test_settings["context"] == "test-context"
    assert "retriever" not in test_settings


def test_replaced_stream_ties_match_fresh_order_without_ledger_index(monkeypatch):
    adapter = _open_adapter(monkeypatch)
    original = tuple(
        _piece(f"ordered-{number}", "", ledger_index=100 - number)
        for number in range(10)
    )
    live_index = adapter._index
    for count, piece in enumerate(original, start=1):
        change = adapter.feed_piece(piece)
        assert change.size.index_items == count
    assert adapter._index is live_index
    assert adapter._index.index_bytes == 10 * (8 + 64 + 8)

    old = original[3]
    replacement = _piece("replacement", "", ledger_index=-100)
    remaining = (*original[:3], replacement, *original[4:])
    adapter.replace_source(old.root_id, replacement, remaining)

    expected = rag.BM25Index(remaining).select("no matching term")
    assert adapter._index.select("no matching term") == expected
    assert expected == remaining[: rag.K]


def test_adapter_uses_only_question_body_for_retrieval(monkeypatch):
    adapter = _open_adapter(monkeypatch)
    pieces = tuple(_piece(f"keeper-{number}", "keeper") for number in range(8)) + (
        _piece("option-only", "keeper special"),
    )
    for piece in pieces:
        adapter.feed_piece(piece)
    adapter.end_feed()

    first = Question(
        "i1", "Who is the keeper?", ("red", "blue", "green", "yellow", "not stated")
    )
    second = Question(
        "i1", "Who is the keeper?", ("special", "blue", "green", "yellow", "not stated")
    )
    before = adapter.state_digest()
    first_answer = adapter.ask(first, "choice-gen")
    second_answer = adapter.ask(second, "choice-gen")
    pmi_answer = adapter.ask(second, "choice-pmi")

    assert first_answer.context == second_answer.context == pmi_answer.context
    assert first_answer.context == adapter._index.select(first.question)
    assert first_answer.context == pieces[: rag.K]
    assert adapter.state_digest() == before


def test_retract_and_replace_rebuild_current_document_frequencies(monkeypatch):
    adapter = _open_adapter(monkeypatch)
    first = _piece("rare-first", "rare rare")
    second = _piece("rare-second", "rare shared")
    third = _piece("common-third", "shared common")
    for piece in (first, second, third):
        adapter.feed_piece(piece)
    assert adapter._index.document_frequencies["rare"] == 2

    remaining = (second, third)
    before_retract = adapter._index
    adapter.retract_source(first.root_id, remaining)
    assert adapter._index is not before_retract
    assert adapter._index.document_count == 2
    assert adapter._index.document_frequencies["rare"] == 1
    assert first not in adapter._index.pieces

    replacement = _piece("replacement-common", "common only")
    remaining = (replacement, third)
    before_replace = adapter._index
    adapter.replace_source(second.root_id, replacement, remaining)
    assert adapter._index is not before_replace
    fresh = rag.BM25Index(remaining)
    assert adapter._index.document_count == 2
    assert adapter._index.document_frequencies == fresh.document_frequencies
    assert "rare" not in adapter._index.document_frequencies
    assert adapter._index.select("rare") == fresh.select("rare")
    assert second not in adapter._index.pieces


def test_restore_rebuilds_bm25_index_from_saved_live_pieces(monkeypatch, tmp_path):
    adapter = _open_adapter(monkeypatch)
    pieces = (
        _piece("saved-first", "rare rare"),
        _piece("saved-second", "rare shared"),
        _piece("saved-third", "shared common"),
    )
    for piece in pieces:
        adapter.feed_piece(piece)
    adapter.end_feed()
    saved_digest = adapter.state_digest()
    saved_df = adapter._index.document_frequencies
    saved_selection = adapter._index.select("rare")
    adapter.save(tmp_path)

    adapter.feed_piece(_piece("later-piece", "different words"))
    before_restore = adapter._index
    restored = adapter.restore(tmp_path)

    assert adapter._index is not before_restore
    assert adapter.state_digest() == saved_digest
    assert adapter._index.document_count == len(pieces)
    assert adapter._index.document_frequencies == saved_df
    assert adapter._index.select("rare") == saved_selection
    assert restored.size.index_items == len(pieces)
    assert restored.size.state_bytes == (
        sum(len(piece.text.encode()) for piece in pieces) + adapter._index.index_bytes
    )


@pytest.fixture(scope="module")
def tiny_dir(tmp_path_factory):
    root = tmp_path_factory.mktemp("rag-conformance-model")
    tiny_model.build_tiny_tokenizer(tiny_model.default_corpus()[:400], root / "tokenizer", 700)
    return tiny_model.build_tiny_model(root / "tokenizer", root / "model", 0)


class TestRagConformance(AdapterConformance):
    @pytest.fixture
    def subject(self, monkeypatch, tiny_dir):
        monkeypatch.setitem(registry.ARMS["transformer"], rag.NAME, None)
        return Subject(TransformerAdapter, arm=rag.NAME, model_dir=str(tiny_dir), base=TINY)

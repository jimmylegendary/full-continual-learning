"""Deterministic lexical retrieval for the transformer arm."""

from __future__ import annotations

import math
import unicodedata
from collections import Counter
from collections.abc import Iterable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fcl.contracts.adapter import SourcePiece

NAME = "rag"
CONTEXT_SCHEME = "bm25-top-8-newline"
CONTEXT_FROM_RECORDS = True

K = 8
K1 = 1.2
B = 0.75
VERSION = "bm25-v1"

ARM_SETTINGS = {
    "retriever": "bm25",
    "k": K,
    "k1": K1,
    "b": B,
    "normalizer": "nfkc-casefold-unicode-letter-number-v1",
    "tie_break": "score-desc-stream-position-asc-root-id-asc",
    "order": "stream",
    "version": VERSION,
}


def _tokens(text: str) -> tuple[str, ...]:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    tokens: list[str] = []
    current: list[str] = []
    for character in normalized:
        if unicodedata.category(character)[0] in {"L", "N"}:
            current.append(character)
        elif current:
            tokens.append("".join(current))
            current.clear()
    if current:
        tokens.append("".join(current))
    return tuple(tokens)


class BM25Index:
    """An in-memory BM25 index whose document order is the live stream order.

    `index_items` counts one indexed document per live piece, including empty documents.
    `index_bytes` is the additive logical encoding size. Each document accounts for an
    eight-byte position, its UTF-8 root id, and an eight-byte token length. Each unique
    document-term posting accounts for the UTF-8 term and an eight-byte frequency. Each
    distinct term in the document-frequency table accounts for the UTF-8 term and an
    eight-byte document count. Python object overhead is outside this logical size.
    """

    def __init__(self, pieces: Iterable[SourcePiece] = ()) -> None:
        self._pieces: list[SourcePiece] = []
        self._term_counts: list[Counter[str]] = []
        self._lengths: list[int] = []
        self._df: Counter[str] = Counter()
        self._total_length = 0
        self._index_bytes = 0
        for piece in pieces:
            self.add_piece(piece)

    @property
    def pieces(self) -> tuple[SourcePiece, ...]:
        return tuple(self._pieces)

    @property
    def document_count(self) -> int:
        return len(self._pieces)

    @property
    def document_frequencies(self) -> dict[str, int]:
        return dict(self._df)

    @property
    def index_items(self) -> int:
        """Count one live document per item, including documents with no tokens."""
        return len(self._pieces)

    @property
    def index_bytes(self) -> int:
        """Bytes in the additive deterministic logical index representation."""
        return self._index_bytes

    def add_piece(self, piece: SourcePiece) -> None:
        """Append one live document and update length and document frequency incrementally."""
        counts = Counter(_tokens(piece.text))
        self._pieces.append(piece)
        self._term_counts.append(counts)
        self._lengths.append(sum(counts.values()))
        self._total_length += self._lengths[-1]
        self._index_bytes += 8 + len(piece.root_id.encode("utf-8")) + 8
        for term in counts:
            term_bytes = len(term.encode("utf-8"))
            self._index_bytes += term_bytes + 8
            if term not in self._df:
                self._index_bytes += term_bytes + 8
            self._df[term] += 1

    def scores(self, question_text: str) -> tuple[float, ...]:
        """Return one BM25 score per live document in stream order."""
        count = len(self._pieces)
        if count == 0:
            return ()
        query_terms = sorted(set(_tokens(question_text)))
        average_length = self._total_length / count
        if not query_terms or average_length == 0:
            return (0.0,) * count

        scores: list[float] = []
        for terms, length in zip(self._term_counts, self._lengths, strict=True):
            score = 0.0
            for term in query_terms:
                frequency = terms.get(term, 0)
                document_frequency = self._df.get(term, 0)
                if frequency == 0 or document_frequency == 0:
                    continue
                inverse_frequency = math.log1p(
                    (count - document_frequency + 0.5) / (document_frequency + 0.5)
                )
                normalization = K1 * (1 - B + B * length / average_length)
                score += inverse_frequency * (frequency * (K1 + 1)) / (frequency + normalization)
            scores.append(score)
        return tuple(scores)

    def select(self, question_text: str) -> tuple[SourcePiece, ...]:
        """Choose up to K documents, returning the chosen documents in stream order."""
        scores = self.scores(question_text)
        ranked = sorted(
            range(len(self._pieces)),
            key=lambda position: (-scores[position], position, self._pieces[position].root_id),
        )[: min(K, len(self._pieces))]
        selected_positions = sorted(ranked)
        return tuple(self._pieces[position] for position in selected_positions)


def build_context(pieces: Iterable[SourcePiece]) -> str:
    """Join selected source pieces in the order supplied by the index."""
    return "\n".join(piece.text for piece in pieces)

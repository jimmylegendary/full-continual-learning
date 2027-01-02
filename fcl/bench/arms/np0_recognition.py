"""Lexical shortlisting and metered likelihood scoring for the np0 arm."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from types import MappingProxyType
from typing import Literal

from fcl.bench.arms.np0_records import Np0State, SchemaKey, SchemaRecord, _schemas_by_key
from fcl.bench.arms.rag import _tokens
from fcl.contracts.adapter import Backend, GeneratedText, Score, SourcePiece
from fcl.contracts.canon import hash_obj, sha256_hex
from fcl.contracts.errors import BAD_REQUEST, INTERNAL, ContractError

DECISION_SCHEMA_VERSION = "fcl.np0-decision/v1"
RECOGNITION_LOW = 0.00
RECOGNITION_HIGH = 0.25
RECOGNITION_GAP = 0.05
CRP_WEIGHT = 0.10
RECOGNITION_SHORTLIST_LIMIT = 3
RECOGNITION_PROMPT_TEMPLATE = MappingProxyType({
    "prompt": "Assess the fit of the next observation.\n\nSchema:\n{context}\n\nNext observation:",
    "part": "[{origin}]\n{text}",
    "separator": "\n",
})
RECOGNITION_PROMPT_SHA256 = hash_obj(RECOGNITION_PROMPT_TEMPLATE)


@dataclass(frozen=True)
class RecognitionCandidate:
    schema: SchemaRecord
    overlap: float
    member_count: int

    @property
    def schema_key(self) -> SchemaKey:
        return SchemaKey(self.schema.schema_id, self.schema.version)

    def to_record(self) -> dict:
        return {
            "schema_key": asdict(self.schema_key),
            "overlap": self.overlap,
            "member_count": self.member_count,
        }


@dataclass(frozen=True)
class RecognitionScore:
    call_ordinal: int
    prompt_sha256: str
    continuation_sha256: str
    ll_sum: float
    n_tokens: int
    adjusted: float

    @property
    def comparison_score(self) -> float:
        return round(self.adjusted, 6)

    def to_record(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class RecognitionResult:
    """A ranked proposal or a reason to stop scoring the incoming observation."""

    status: Literal["hold", "no_candidate", "ready"]
    terms: frozenset[str]
    candidates: tuple[RecognitionCandidate, ...] = ()
    scores: tuple[RecognitionScore, ...] = ()
    reason: Literal["empty_terms", "recognition_window", "no_candidate", "ambiguous"] | None = None
    winner: RecognitionCandidate | None = None
    best_score: float | None = None

    @property
    def selected_head(self) -> SchemaKey | None:
        return self.winner.schema_key if self.winner is not None else None

    def to_step_fields(self) -> dict:
        """Render the candidate, score and selected-head fields of a decision step."""
        head = self.selected_head
        return {
            "candidates": [candidate.to_record() for candidate in self.candidates],
            "scores": [score.to_record() for score in self.scores],
            "selected_head": asdict(head) if head is not None else None,
        }


def render_recognition_prompt(parts: Iterable[SourcePiece | GeneratedText]) -> str:
    """Render the fixed prompt from evidence in the supplied order."""
    template = RECOGNITION_PROMPT_TEMPLATE
    context = template["separator"].join(
        template["part"].format(origin=part.origin, text=part.text) for part in parts
    )
    return template["prompt"].format(context=context)


def _shortlist(
    state: Np0State, terms: frozenset[str], positions: Mapping[str, int],
) -> tuple[RecognitionCandidate, ...]:
    schemas = _schemas_by_key(state)
    matches: list[tuple[int, SchemaRecord]] = []
    for schema_id, version in state.active_heads.items():
        schema = schemas[SchemaKey(schema_id, version)]
        overlap_count = len(terms.intersection(schema.lexical_keys))
        if overlap_count:
            matches.append((overlap_count, schema))
    matches.sort(key=lambda match: (-match[0], positions[match[1].creation_root_id], match[1].schema_id))

    candidates = []
    for overlap_count, schema in matches[:RECOGNITION_SHORTLIST_LIMIT]:
        member_count = len(state.memberships.get(schema.schema_id, ()))
        if member_count <= 0:
            raise ContractError(INTERNAL, "an active recognition candidate has no members")
        candidates.append(RecognitionCandidate(schema, overlap_count / len(terms), member_count))
    return tuple(candidates)


def _loglik(backend: Backend, context: str, continuation: str) -> Score:
    results = backend.loglik(context, [continuation])
    if not isinstance(results, Sequence) or len(results) != 1 or not isinstance(results[0], Score):
        raise ContractError(INTERNAL, "recognition requires one score per request")
    score = results[0]
    try:
        finite_ll = math.isfinite(score.ll_sum)
    except (TypeError, ValueError, OverflowError) as error:
        raise ContractError(INTERNAL, "recognition log likelihood must be finite") from error
    if not finite_ll or isinstance(score.ll_sum, bool):
        raise ContractError(INTERNAL, "recognition log likelihood must be finite")
    if (
        not isinstance(score.n_tokens, int)
        or isinstance(score.n_tokens, bool)
        or score.n_tokens <= 0
    ):
        raise ContractError(INTERNAL, "recognition score token count must be a positive integer")
    return score


def _adjusted_score(score: Score, baseline: RecognitionScore, member_count: int) -> float:
    if score.n_tokens != baseline.n_tokens:
        raise ContractError(INTERNAL, "recognition score token counts differ")
    adjusted = (score.ll_sum - baseline.ll_sum) / score.n_tokens + CRP_WEIGHT * math.log(member_count / 1.0)
    if not math.isfinite(adjusted):
        raise ContractError(INTERNAL, "adjusted recognition score must be finite")
    return adjusted


def recognize(
    state: Np0State, piece: SourcePiece, backend: Backend, *, start_ordinal: int = 1,
) -> RecognitionResult:
    """Score an incoming observation against a validated state and leave state unchanged."""
    terms = frozenset(_tokens(piece.text))
    if not terms:
        return RecognitionResult("hold", terms, reason="empty_terms")
    if type(start_ordinal) is not int or start_ordinal <= 0:
        raise ContractError(BAD_REQUEST, "recognition call ordinal must be a positive integer")

    positions = {source.root_id: position for position, source in enumerate(state.pieces)}
    candidates = _shortlist(state, terms, positions)
    contexts = [render_recognition_prompt(())]
    for candidate in candidates:
        schema = candidate.schema
        sources = tuple(state.pieces[positions[root_id]] for root_id in schema.source_root_ids)
        contexts.append(render_recognition_prompt((*sources, schema.abstraction)))

    continuation = "\n" + piece.text
    continuation_length = len(backend.encode(continuation, template=False))
    max_context_length = max(backend.count_tokens(context) for context in contexts)
    if max_context_length + continuation_length > backend.spec.served_w:
        return RecognitionResult("hold", terms, candidates, reason="recognition_window")

    continuation_sha256 = sha256_hex(continuation.encode("utf-8"))
    scores: list[RecognitionScore] = []
    for index, context in enumerate(contexts):
        score = _loglik(backend, context, continuation)
        adjusted = 0.0
        if index:
            adjusted = _adjusted_score(score, scores[0], candidates[index - 1].member_count)
        scores.append(RecognitionScore(
            start_ordinal + index,
            sha256_hex(context.encode("utf-8")),
            continuation_sha256,
            score.ll_sum,
            score.n_tokens,
            adjusted,
        ))

    score_records = tuple(scores)
    if not candidates:
        return RecognitionResult("no_candidate", terms, scores=score_records, reason="no_candidate")

    ranked = sorted(
        zip(candidates, score_records[1:], strict=True),
        key=lambda pair: -pair[1].comparison_score,
    )
    winner, best = ranked[0]
    best_score = best.comparison_score
    if len(ranked) > 1:
        second_score = ranked[1][1].comparison_score
        if second_score >= RECOGNITION_LOW and round(best_score - second_score, 6) < RECOGNITION_GAP:
            return RecognitionResult("hold", terms, candidates, score_records, reason="ambiguous")
    return RecognitionResult(
        "ready", terms, candidates, score_records, winner=winner, best_score=best_score,
    )

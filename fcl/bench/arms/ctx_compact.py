"""Cumulative notes over an ordered stream of observations."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from uuid import uuid4

from fcl.contracts.adapter import Backend, GeneratedText, SourcePiece
from fcl.contracts.canon import sha256_hex
from fcl.contracts.errors import BAD_REQUEST, BUDGET_EXCEEDED, INTERNAL, ContractError, FormatError

NAME = "ctx-compact"
CONTEXT_SCHEME = "cumulative-summary"
CONTEXT_FROM_RECORDS = True
CHUNK_TOKENS = 2048
SUMMARY_MAX_TOKENS = 410
SUMMARY_MAX_NEW_TOKENS = 512
PIECE_SEPARATOR = "\n\n"
RECIPE_VERSION = 1
PROMPT_VERSION = 1

_PROMPT_BODY = "\n\nPrevious notes:\n{previous}\n\nNew observations:\n{observations}\n\nNotes:"
SUMMARY_PROMPT = (
    "Write one line of cumulative notes from the previous notes and new observations. "
    "Keep names, rules, replacements and contradictions. Mark uncertainty. Use at most 410 tokens."
    + _PROMPT_BODY
)
RETRY_PROMPT = (
    "Write one shorter line of cumulative notes from the previous notes and new observations. "
    "Keep names, rules, replacements and contradictions. Mark uncertainty. "
    "Use fewer words and at most 410 tokens."
    + _PROMPT_BODY
)
ARM_SETTINGS = {
    "compact_recipe_version": RECIPE_VERSION,
    "summary_prompt_version": PROMPT_VERSION,
    "summary_prompt_sha256": sha256_hex(SUMMARY_PROMPT.encode()),
    "summary_retry_prompt_sha256": sha256_hex(RETRY_PROMPT.encode()),
    "chunk_tokens": CHUNK_TOKENS,
    "chunk_piece_separator": PIECE_SEPARATOR,
    "chunk_offset_unit": "unicode-code-points",
    "summary_max_tokens": SUMMARY_MAX_TOKENS,
    "summary_max_new_tokens": SUMMARY_MAX_NEW_TOKENS,
    "summary_retry_limit": 1,
}


def build_context(parts: Sequence[GeneratedText]) -> str:
    return "\n".join(part.text for part in parts)


def render_summary(previous: str, observations: str, retry_index: int) -> str:
    template = RETRY_PROMPT if retry_index else SUMMARY_PROMPT
    return template.format(previous=previous, observations=observations)


@dataclass(frozen=True)
class Span:
    root_id: str
    start: int
    end: int

    @classmethod
    def whole(cls, piece: SourcePiece) -> Span:
        return cls(piece.root_id, 0, len(piece.text))


def joined(spans: Sequence[Span], texts: Mapping[str, str]) -> str:
    return PIECE_SEPARATOR.join(texts[span.root_id][span.start:span.end] for span in spans)


def _split_at(text: str, start: int, count: Callable[[str], int]) -> int:
    """Bisect character boundaries, retaining only prefixes actually measured to fit.

    Token counts can decrease at a later character boundary. The probe order determines the cut.
    """
    best, low, high = start, start + 1, len(text) - 1
    while low <= high:
        middle = (low + high) // 2
        if count(text[start:middle]) <= CHUNK_TOKENS:
            best, low = middle, middle + 1
        else:
            high = middle - 1
    if best == start:
        raise FormatError("a source character cannot fit in a summary chunk")
    return best


def pack_piece(
    tail: tuple[Span, ...], piece: SourcePiece, texts: Mapping[str, str], count: Callable[[str], int],
) -> tuple[list[tuple[Span, ...]], tuple[Span, ...]]:
    """Retokenize the joined input and flush at the cap or before a piece would cross it.

    Cut an oversized piece on character boundaries so every source character is retained.
    """
    whole = Span.whole(piece)
    candidate = (*tail, whole)
    tokens = count(joined(candidate, texts))
    if tokens <= CHUNK_TOKENS:
        return ([candidate], ()) if tokens == CHUNK_TOKENS else ([], candidate)

    chunks = [tail] if tail else []
    start = 0
    while count(piece.text[start:]) > CHUNK_TOKENS:
        end = _split_at(piece.text, start, count)
        chunks.append((Span(piece.root_id, start, end),))
        start = end
    last = (Span(piece.root_id, start, whole.end),)
    if count(piece.text[start:]) == CHUNK_TOKENS:
        chunks.append(last)
        return chunks, ()
    return chunks, last


@dataclass(frozen=True)
class PublishedSummary(GeneratedText):
    # A saved question can refer to an older publication with the same text and roots.
    publication: str = field(kw_only=True)


@dataclass(frozen=True)
class Summary:
    part: PublishedSummary
    revision: int
    tokens: int

    def record(self, *, publication: bool) -> dict:
        row = {
            "text": self.part.text, "root_ids": list(self.part.root_ids),
            "revision": self.revision, "tokens": self.tokens,
        }
        if publication:
            row["publication"] = self.part.publication
        return row

    @classmethod
    def read(cls, row: Mapping) -> Summary:
        part = PublishedSummary(
            row["text"], tuple(row["root_ids"]), trim="strip", publication=row["publication"],
        )
        return cls(part, row["revision"], row["tokens"])


@dataclass(frozen=True)
class CompactState:
    committed: Summary | None = None
    tail: tuple[Span, ...] = ()
    temporary: Summary | None = None

    @property
    def visible(self) -> Summary | None:
        return self.temporary or self.committed

    def record(self, *, publication: bool) -> dict:
        return {
            "version": RECIPE_VERSION,
            "committed": self.committed and self.committed.record(publication=publication),
            "tail": [asdict(span) for span in self.tail],
            "temporary": self.temporary and self.temporary.record(publication=publication),
        }

    @classmethod
    def read(cls, record: Mapping) -> CompactState:
        if record["version"] != RECIPE_VERSION:
            raise FormatError("unknown compact snapshot version")
        return cls(
            Summary.read(record["committed"]) if record["committed"] else None,
            tuple(Span(**span) for span in record["tail"]),
            Summary.read(record["temporary"]) if record["temporary"] else None,
        )


class Compactor:
    def __init__(self, backend: Backend):
        self.backend = backend
        self.state = CompactState()
        self.attempts: list[dict] = []

    def drain_records(self) -> list[dict]:
        found, self.attempts = self.attempts, []
        return found

    def count(self, text: str) -> int:
        if not text:
            return 0
        try:
            return len(self.backend.encode(text, template=False))
        except ContractError as error:
            if error.code == BAD_REQUEST and error.message == "a continuation has no tokens":
                return 0
            raise

    def feed(self, piece: SourcePiece, pieces: Sequence[SourcePiece]) -> tuple[GeneratedText, ...]:
        texts = {p.root_id: p.text for p in pieces}
        texts[piece.root_id] = piece.text
        self.state, made = self._feed(self.state, piece, texts, len(self.attempts))
        return made

    def _feed(
        self, state: CompactState, piece: SourcePiece, texts: Mapping[str, str], offset: int,
    ) -> tuple[CompactState, tuple[GeneratedText, ...]]:
        chunks, tail = pack_piece(state.tail, piece, texts, self.count)
        committed, made = state.committed, []
        for chunk in chunks:
            committed = self._summarize(committed, chunk, texts, "committed", offset)
            made.append(committed.part)
        return CompactState(committed, tail), tuple(made)

    def end_feed(self, pieces: Sequence[SourcePiece]) -> tuple[GeneratedText, ...]:
        state = self.state
        if not state.tail or state.temporary is not None:
            return ()
        texts = {piece.root_id: piece.text for piece in pieces}
        temporary = self._summarize(
            state.committed, state.tail, texts, "temporary", len(self.attempts),
        )
        self.state = CompactState(state.committed, state.tail, temporary)
        return (temporary.part,)

    def rebuild(self, pieces: Sequence[SourcePiece]) -> tuple[GeneratedText, ...]:
        state, made, offset = CompactState(), [], len(self.attempts)
        texts = {piece.root_id: piece.text for piece in pieces}
        for piece in pieces:
            state, published = self._feed(state, piece, texts, offset)
            made.extend(published)
        self.state = state
        return tuple(made)

    def _summarize(
        self, previous: Summary | None, spans: tuple[Span, ...], texts: Mapping[str, str],
        kind: str, offset: int,
    ) -> Summary:
        observations = joined(spans, texts)
        prior = previous.part if previous else None
        revision = (previous.revision if previous else 0) + 1
        chunk = {
            "kind": kind, "spans": [asdict(span) for span in spans],
            "chunk_tokens": self.count(observations), "revision": revision,
            "previous": prior and prior.publication,
            "previous_revision": previous and previous.revision,
        }
        for retry_index in range(2):
            prompt = render_summary(prior.text if prior else "", observations, retry_index)
            tokens_in = self.backend.count_tokens(prompt)
            attempt = {
                **chunk, "retry_index": retry_index, "prompt_sha256": sha256_hex(prompt.encode()),
                "prompt_tokens": tokens_in,
            }
            self.attempts.append(attempt)
            if tokens_in + SUMMARY_MAX_NEW_TOKENS > self.backend.spec.served_w:
                attempt["outcome"] = "input_limit"
                raise FormatError("compact summary exceeds the served context")
            try:
                result = self.backend.generate(
                    prompt, max_new_tokens=SUMMARY_MAX_NEW_TOKENS, retry_index=retry_index,
                )
            except ContractError as error:
                attempt["outcome"] = "budget" if error.code == BUDGET_EXCEEDED else "interrupted"
                raise
            text = result.text.strip()
            tokens = self.count(text)
            attempt.update(raw_tokens=len(result.token_ids), trimmed_tokens=tokens)
            if not text:
                attempt["outcome"] = "blank"
                raise ContractError(INTERNAL, "compact summary is empty")
            if tokens <= SUMMARY_MAX_TOKENS:
                roots = (*(prior.root_ids if prior else ()), *(span.root_id for span in spans))
                part = PublishedSummary(
                    text, tuple(dict.fromkeys(roots)), generation_index=len(self.attempts) - offset,
                    trim="strip", publication=uuid4().hex,
                )
                attempt.update(outcome="accepted", publication=part.publication)
                return Summary(part, revision, tokens)
            attempt["outcome"] = "over_limit"
        raise ContractError(INTERNAL, "compact summary exceeded the token cap twice")

"""Lexical experience and question routing over the existing schema store.

The word-list snapshot is optional. Without one, routing uses the store's
capitalized-name extractor and marks the full lexical comparison as not run.
The wrapper keeps the existing engine's real loss checks and answer policy;
candidate presence after lexical ranking is the eligibility gate. Cosine fit
remains evidence only, including for questions; it does not gate generation.
Experience still uses the selected item's measured G/z thresholds, while
questions retain the existing confidence, format, retry, and reply policy.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Iterable, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import dataclass, field, replace
from typing import Literal

from fcl.contracts.adapter import Answer
from fcl.contracts.canon import sha256_hex
from fcl.contracts.errors import FormatError
from fcl.contracts.files import Question
from fcl.contracts.matching import extract_answer_line, is_hold, needs_retry
from fcl.contracts.prompt import render_prompt, render_retry
from fcl.model.contracts.ask_reply import AskReply
from fcl.model.contracts.judging import Candidate
from fcl.model.store import SchemaItemMeta, count_names
from fcl.model.switch.decision import (
    CallSpan,
    CallStage,
    CandidateEvidence,
    DecisionResult,
    SwitchBundle,
    _surprise,
    attach_candidate_delta,
    forward_token_losses,
)
from fcl.model.switch.question import SwitchEngine as QuestionSwitchEngine
from fcl.model.switch.signals import (
    extract_baseline_signals,
    extract_question_signature,
)

_WORD = re.compile(r"\b[^\W\d_]+\b", re.UNICODE)
_SHA256 = re.compile(r"[0-9a-f]{64}")
_LEXICAL_ANSWER_RESERVE_TOKENS = 16

NameMode = Literal["wordlist", "capitalized_only"]
NameFallback = Literal["name_intersection", "recency", "no_overlap", "empty_store"]


def _canonical_word_list(version: str, words: tuple[str, ...]) -> tuple[tuple[str, ...], str]:
    if type(version) is not str or not version.strip():
        raise FormatError("word-list version must be a nonempty string")
    if type(words) is not tuple:
        raise FormatError("word-list words must be an immutable tuple")
    canonical: list[str] = []
    for word in words:
        if type(word) is not str:
            raise FormatError("word-list entries must be strings")
        value = word.casefold()
        if not value or _WORD.fullmatch(value) is None:
            raise FormatError("word-list entries must each be one alphabetic token")
        canonical.append(value)
    normalized = tuple(sorted(set(canonical)))
    payload = json.dumps(
        {"version": version, "words": normalized},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    digest = hashlib.sha256(b"fcl.lexroute.word-list/v1\0" + payload).hexdigest()
    return normalized, digest


@dataclass(frozen=True, kw_only=True)
class WordListSnapshot:
    """An immutable, content-addressed word-list snapshot supplied by a caller."""

    version: str
    sha256: str
    words: tuple[str, ...]
    _word_set: frozenset[str] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        normalized, digest = _canonical_word_list(self.version, self.words)
        if self.words != normalized:
            raise FormatError("word-list words must be sorted, unique, and casefolded")
        if type(self.sha256) is not str or _SHA256.fullmatch(self.sha256) is None:
            raise FormatError("word-list sha256 must be lowercase hexadecimal")
        if self.sha256 != digest:
            raise FormatError("word-list sha256 does not match its immutable contents")
        object.__setattr__(self, "_word_set", frozenset(normalized))

    @classmethod
    def from_words(cls, version: str, words: Iterable[str]) -> WordListSnapshot:
        if isinstance(words, (str, bytes, bytearray)):
            raise FormatError("word-list words must be an iterable of individual tokens")
        try:
            values = tuple(words)
        except TypeError as error:
            raise FormatError("word-list words must be iterable") from error
        normalized, digest = _canonical_word_list(version, values)
        return cls(version=version, sha256=digest, words=normalized)


def extract_lexical_names(text: str, *, word_list: WordListSnapshot | None = None) -> tuple[str, ...]:
    """Use capitalized store names plus optional dictionary tokens, all casefolded."""
    if type(text) is not str:
        raise FormatError("lexical name extraction takes text")
    if word_list is not None and not isinstance(word_list, WordListSnapshot):
        raise FormatError("word_list must be a WordListSnapshot or None")
    names = {name.casefold() for name, _count in count_names(text)}
    if word_list is not None:
        names.update(
            token.casefold()
            for token in _WORD.findall(text)
            if token.islower() and token.casefold() not in word_list._word_set
        )
    return tuple(sorted(names))


def _root_wordlist_provenance(
    values: Mapping[tuple[str, str], str] | None,
) -> dict[tuple[str, str], str]:
    if values is None:
        return {}
    if not isinstance(values, Mapping):
        raise FormatError("stored word-list provenance must be a mapping")
    result = {}
    for identity, digest in values.items():
        if (
            not isinstance(identity, tuple) or len(identity) != 2
            or any(type(value) is not str or not value for value in identity)
            or type(digest) is not str or _SHA256.fullmatch(digest) is None
        ):
            raise FormatError("stored word-list provenance has an invalid identity or digest")
        result[identity] = digest
    return result


@dataclass(frozen=True, kw_only=True)
class LexicalRankedCandidate:
    item_id: str
    intersection_count: int
    last_used_step: int
    intersection: tuple[str, ...]
    cosine_fit: float | None = None


@dataclass(frozen=True, kw_only=True)
class LexicalRouting:
    mode: NameMode
    full_comparison_status: Literal["ready", "NOT RUN"]
    full_comparison_reason: Literal[
        "complete", "missing_word_list", "missing_root_provenance", "word_list_mismatch", "no_candidates",
    ]
    wordlist_version: str | None
    wordlist_sha256: str | None
    input_names: tuple[str, ...]
    fallback: NameFallback
    candidates: tuple[LexicalRankedCandidate, ...]

    @property
    def selected_item_id(self) -> str | None:
        return self.candidates[0].item_id if self.candidates else None

    def to_record(self) -> dict:
        return {
            "mode": self.mode,
            "full_comparison_status": self.full_comparison_status,
            "full_comparison_reason": self.full_comparison_reason,
            "wordlist_version": self.wordlist_version,
            "wordlist_sha256": self.wordlist_sha256,
            "input_names": self.input_names,
            "fallback": self.fallback,
            "selected_item_id": self.selected_item_id,
            "candidates": tuple(
                {
                    "item_id": candidate.item_id,
                    "intersection_count": candidate.intersection_count,
                    "last_used_step": candidate.last_used_step,
                    "intersection": candidate.intersection,
                    "cosine_fit": candidate.cosine_fit,
                }
                for candidate in self.candidates
            ),
        }


def rank_lexical_candidates(
    text: str,
    metas: Sequence[SchemaItemMeta],
    *,
    word_list: WordListSnapshot | None = None,
    eligible_ids: Iterable[str] | None = None,
    cosine_fits: Mapping[str, float] | None = None,
    stored_name_tokens_by_item: Mapping[str, Iterable[str]] | None = None,
    stored_name_tokens_by_root: Mapping[tuple[str, str], Iterable[str]] | None = None,
    stored_name_wordlist_sha256_by_root: Mapping[tuple[str, str], str] | None = None,
    revoked_roots: Iterable[str] = (),
) -> LexicalRouting:
    """Rank live item metadata by distinct lexical overlap, recency, then id."""
    if not isinstance(metas, Sequence) or isinstance(metas, (str, bytes, bytearray)):
        raise FormatError("metas must be a sequence of schema item metadata")
    if word_list is not None and not isinstance(word_list, WordListSnapshot):
        raise FormatError("word_list must be a WordListSnapshot or None")
    allowed = None if eligible_ids is None else frozenset(eligible_ids)
    extra: dict[str, frozenset[str]] = {}
    if stored_name_tokens_by_item is not None:
        if not isinstance(stored_name_tokens_by_item, Mapping):
            raise FormatError("stored_name_tokens_by_item must be a mapping")
        for item_id, values in stored_name_tokens_by_item.items():
            if type(item_id) is not str or isinstance(values, (str, bytes, bytearray)):
                raise FormatError("stored lexical data must map item IDs to token sequences")
            try:
                tokens = tuple(values)
            except TypeError as error:
                raise FormatError("stored lexical data must be iterable") from error
            if any(type(value) is not str or _WORD.fullmatch(value.casefold()) is None for value in tokens):
                raise FormatError("stored lexical tokens must be nonempty strings")
            extra[item_id] = frozenset(value.casefold() for value in tokens)
    rooted_extra: dict[tuple[str, str], frozenset[str]] = {}
    if stored_name_tokens_by_root is not None:
        if not isinstance(stored_name_tokens_by_root, Mapping):
            raise FormatError("stored_name_tokens_by_root must be a mapping")
        for identity, values in stored_name_tokens_by_root.items():
            if (
                not isinstance(identity, tuple) or len(identity) != 2
                or any(type(value) is not str or not value for value in identity)
                or isinstance(values, (str, bytes, bytearray))
            ):
                raise FormatError("stored root lexical data must use (item_id, root_id) keys")
            try:
                tokens = tuple(values)
            except TypeError as error:
                raise FormatError("stored root lexical data must be iterable") from error
            if any(type(value) is not str or _WORD.fullmatch(value.casefold()) is None for value in tokens):
                raise FormatError("stored lexical tokens must each be one alphabetic token")
            rooted_extra[identity] = frozenset(value.casefold() for value in tokens)
    rooted_wordlist_sha256 = _root_wordlist_provenance(stored_name_wordlist_sha256_by_root)
    revoked = frozenset(revoked_roots)
    if any(type(root_id) is not str for root_id in revoked):
        raise FormatError("revoked root IDs must be strings")

    input_names = extract_lexical_names(text, word_list=word_list)
    input_set = frozenset(input_names)
    eligible: list[tuple[SchemaItemMeta, float | None]] = []
    seen_ids: set[str] = set()
    for meta in metas:
        if not isinstance(meta, SchemaItemMeta):
            raise FormatError("metas must contain SchemaItemMeta values")
        if meta.item_id in seen_ids:
            raise FormatError("metas must not contain duplicate item IDs")
        seen_ids.add(meta.item_id)
        if allowed is not None and meta.item_id not in allowed:
            continue
        if meta.lineage.revoked or meta.lineage.replaced_by is not None:
            continue
        fit = None if cosine_fits is None else cosine_fits.get(meta.item_id)
        if fit is not None:
            if type(fit) not in (int, float) or not math.isfinite(fit) or abs(fit) > 1.0 + 1e-6:
                raise FormatError("cosine fit must be finite and within the unit range")
            fit = float(fit)
        eligible.append((meta, fit))

    mode: NameMode = "wordlist" if word_list is not None else "capitalized_only"
    status: Literal["ready", "NOT RUN"] = "NOT RUN"
    reason: Literal[
        "complete", "missing_word_list", "missing_root_provenance", "word_list_mismatch", "no_candidates",
    ] = "missing_word_list"
    if word_list is not None:
        if not eligible:
            reason = "no_candidates"
        else:
            status, reason = "ready", "complete"
            for meta, _fit in eligible:
                live_roots = tuple(
                    root_id for root_id in meta.lineage.source_root_ids if root_id not in revoked
                )
                if live_roots:
                    if meta.item_id in extra:
                        status, reason = "NOT RUN", "missing_root_provenance"
                        break
                    for root_id in live_roots:
                        identity = (meta.item_id, root_id)
                        if identity not in rooted_extra or identity not in rooted_wordlist_sha256:
                            status, reason = "NOT RUN", "missing_root_provenance"
                            break
                        if rooted_wordlist_sha256.get(identity) != word_list.sha256:
                            status, reason = "NOT RUN", "word_list_mismatch"
                            break
                    if reason != "complete":
                        break
                elif meta.item_id not in extra:
                    status, reason = "NOT RUN", "missing_root_provenance"
                    break
    if not eligible:
        fallback: NameFallback = "empty_store"
        ranked: list[LexicalRankedCandidate] = []
    elif not input_set:
        fallback = "recency"
        ranked = [
            LexicalRankedCandidate(
                item_id=meta.item_id,
                intersection_count=0,
                last_used_step=meta.stats.last_used_step,
                intersection=(),
                cosine_fit=fit,
            )
            for meta, fit in sorted(
                eligible, key=lambda pair: (-pair[0].stats.last_used_step, pair[0].item_id),
            )
        ]
    else:
        overlap_rows: list[LexicalRankedCandidate] = []
        for meta, fit in eligible:
            has_revoked_source = bool(revoked.intersection(meta.lineage.source_root_ids))
            stored = set() if has_revoked_source else set(
                extract_lexical_names(" ".join(meta.names), word_list=word_list)
            )
            if not has_revoked_source:
                stored.update(extra.get(meta.item_id, ()))
            stored.update(
                token
                for (item_id, root_id), tokens in rooted_extra.items()
                if (
                    item_id == meta.item_id
                    and root_id not in revoked
                    and root_id in meta.lineage.source_root_ids
                )
                for token in tokens
            )
            overlap = tuple(sorted(input_set.intersection(stored)))
            if overlap:
                overlap_rows.append(LexicalRankedCandidate(
                    item_id=meta.item_id,
                    intersection_count=len(overlap),
                    last_used_step=meta.stats.last_used_step,
                    intersection=overlap,
                    cosine_fit=fit,
                ))
        overlap_rows.sort(key=lambda row: (-row.intersection_count, -row.last_used_step, row.item_id))
        ranked = overlap_rows
        fallback = "name_intersection" if ranked else "no_overlap"
    return LexicalRouting(
        mode=mode,
        full_comparison_status=status,
        wordlist_version=None if word_list is None else word_list.version,
        wordlist_sha256=None if word_list is None else word_list.sha256,
        input_names=input_names,
        fallback=fallback,
        candidates=tuple(ranked),
        full_comparison_reason=reason,
    )


@dataclass(frozen=True)
class _LexicalAttempt:
    record: dict
    raw_text: str
    answer_line: str
    confidence: float | None
    slot_id: str
    slot_version: int | None
    label: str | None
    retry_index: int


class LexicalSwitchEngine(QuestionSwitchEngine):
    """Public combined experience/question engine with lexical candidate routing."""

    def __init__(
        self,
        backend,
        config,
        bundle: SwitchBundle,
        *,
        meter,
        clock,
        observe_calls,
        observe_rows,
        word_list: WordListSnapshot | None = None,
        stored_name_tokens_by_item: Mapping[str, Iterable[str]] | None = None,
        stored_name_tokens_by_root: Mapping[tuple[str, str], Iterable[str]] | None = None,
        stored_name_wordlist_sha256_by_root: Mapping[tuple[str, str], str] | None = None,
    ) -> None:
        if word_list is not None and not isinstance(word_list, WordListSnapshot):
            raise FormatError("word_list must be a WordListSnapshot or None")
        self.word_list = word_list
        self._last_lexical_route: LexicalRouting | None = None
        self._stored_name_tokens_by_item: dict[str, set[str]] = {}
        self._stored_name_tokens_by_root: dict[tuple[str, str], set[str]] = {}
        self._stored_name_wordlist_sha256_by_root = _root_wordlist_provenance(
            stored_name_wordlist_sha256_by_root
        )
        self._pending_name_tokens_by_part: dict[tuple[str, int], set[str]] = {}
        if stored_name_tokens_by_item is not None:
            if not isinstance(stored_name_tokens_by_item, Mapping):
                raise FormatError("stored_name_tokens_by_item must be a mapping")
            for item_id, values in stored_name_tokens_by_item.items():
                if type(item_id) is not str or isinstance(values, (str, bytes, bytearray)):
                    raise FormatError("stored lexical data must map item IDs to token sequences")
                tokens = tuple(values)
                if any(type(value) is not str or _WORD.fullmatch(value.casefold()) is None for value in tokens):
                    raise FormatError("stored lexical tokens must be nonempty strings")
                self._stored_name_tokens_by_item[item_id] = {value.casefold() for value in tokens}
        if stored_name_tokens_by_root is not None:
            if not isinstance(stored_name_tokens_by_root, Mapping):
                raise FormatError("stored_name_tokens_by_root must be a mapping")
            for identity, values in stored_name_tokens_by_root.items():
                if (
                    not isinstance(identity, tuple) or len(identity) != 2
                    or any(type(value) is not str or not value for value in identity)
                    or isinstance(values, (str, bytes, bytearray))
                ):
                    raise FormatError("stored root lexical data must use (item_id, root_id) keys")
                tokens = tuple(values)
                if any(type(value) is not str or _WORD.fullmatch(value.casefold()) is None for value in tokens):
                    raise FormatError("stored lexical tokens must be nonempty strings")
                self._stored_name_tokens_by_root[identity] = {value.casefold() for value in tokens}
        super().__init__(
            backend,
            config,
            bundle,
            meter=meter,
            clock=clock,
            observe_calls=observe_calls,
            observe_rows=observe_rows,
        )

    @property
    def last_lexical_route(self) -> LexicalRouting | None:
        return self._last_lexical_route

    def _record_root_names(
        self,
        item_id: str,
        root_id: str,
        names: Iterable[str],
        *,
        covered_parts: frozenset[tuple[str, int]],
    ) -> None:
        identity = (item_id, root_id)
        existed = identity in self._stored_name_tokens_by_root
        previous_sha256 = self._stored_name_wordlist_sha256_by_root.get(identity)
        self._stored_name_tokens_by_root.setdefault(identity, set()).update(names)
        current_sha256 = None if self.word_list is None else self.word_list.sha256
        if not existed:
            prior_part_uncovered = any(
                completion.item_id == item_id
                and (completed_root, completed_part) not in covered_parts
                for (completed_root, completed_part), completion in self._completed.items()
                if completed_root == root_id
            )
            if current_sha256 is not None and not prior_part_uncovered:
                self._stored_name_wordlist_sha256_by_root[identity] = current_sha256
        elif previous_sha256 != current_sha256:
            self._stored_name_wordlist_sha256_by_root.pop(identity, None)

    def _all_lexical_candidates(self, text: str, key) -> tuple[LexicalRouting, dict[str, float]]:
        store = self.bundle.store
        raw = store.search_candidates(key, top_k=max(1, store.item_count))
        fits = {item_id: fit for item_id, fit in raw}
        route = rank_lexical_candidates(
            text,
            store.metas(),
            word_list=self.word_list,
            eligible_ids=fits,
            cosine_fits=fits,
            stored_name_tokens_by_item=self._stored_name_tokens_by_item,
            stored_name_tokens_by_root=self._stored_name_tokens_by_root,
            stored_name_wordlist_sha256_by_root=self._stored_name_wordlist_sha256_by_root,
            revoked_roots=store.revoked_roots,
        )
        return route, fits

    def _decide(self, part) -> DecisionResult:
        """Use one lexical winner and measure its actual gain and surprisal."""
        config, store = self.config, self.bundle.store
        stamp = self.clock.stamp()
        call_start = self.meter.next_call_index
        baseline = extract_baseline_signals(self.backend, config.signature, part.token_ids)
        baseline_stage = CallStage("baseline", None, call_start, self.meter.next_call_index)
        self._validated_call_stage(
            baseline_stage,
            clock_id=stamp["clock_id"],
            segment_seq=stamp["segment_seq"],
            expected_calls=1,
        )
        stages = [baseline_stage]
        route, fits = self._all_lexical_candidates(part.text, baseline.key)
        self._last_lexical_route = route
        selected_id = route.selected_item_id
        if selected_id is None:
            span = CallSpan(
                stamp["clock_id"], stamp["segment_seq"], part.root_id, part.part,
                call_start, self.meter.next_call_index, tuple(stages),
            )
            return DecisionResult(
                piece_id=part.piece_id,
                root_id=part.root_id,
                part=part.part,
                case="form",
                fit=None,
                gain=None,
                surprise=None,
                candidates=(),
                margin=None,
                loaded_item_id=None,
                thresholds_version=config.signature.thresholds_version,
                tflop=self._span_tflop(span),
                disposition="form",
                selected_item_id=None,
                candidate_evidence=(),
                loads=(),
                call_span=span,
                baseline=baseline,
            )

        meta = store.get_meta(selected_id)
        fit = fits[selected_id]
        candidate = Candidate(selected_id, fit)
        evidence = CandidateEvidence(
            selected_id,
            meta.version,
            fit,
            meta.lineage.consolidated_at is not None,
        )
        loads = []
        disposition = "form"
        loaded = False

        if evidence.consolidated:
            z0 = _surprise(baseline.ell_0, meta.stats, config)
            evidence = replace(evidence, surprise=z0, stage="baseline")
            if z0 <= config.tau_z:
                disposition = "assimilate"
            else:
                disposition = "accommodate_child"
        else:
            first_call = self.meter.next_call_index
            with attach_candidate_delta(self.backend, store, selected_id, meta.version) as load:
                loads.append(load)
                losses = forward_token_losses(self.backend, baseline.token_ids)
            stages.append(CallStage("early", selected_id, first_call, self.meter.next_call_index))
            gain = (baseline.ell_0 - losses).mean().item()
            if not math.isfinite(gain):
                raise FormatError("candidate gain must be finite")
            evidence = replace(
                evidence,
                gain=gain,
                surprise=_surprise(losses, meta.stats, config),
                stage="early",
            )
            if gain >= config.tau_g:
                disposition = "assimilate" if evidence.surprise <= config.tau_z else "accommodate"
                loaded = True

        span = CallSpan(
            stamp["clock_id"], stamp["segment_seq"], part.root_id, part.part,
            call_start, self.meter.next_call_index, tuple(stages),
        )
        return DecisionResult(
            piece_id=part.piece_id,
            root_id=part.root_id,
            part=part.part,
            case="accommodate" if disposition == "accommodate_child" else disposition,
            fit=fit,
            gain=evidence.gain,
            surprise=evidence.surprise,
            candidates=(candidate,),
            margin=None,
            loaded_item_id=selected_id if loaded else None,
            thresholds_version=config.signature.thresholds_version,
            tflop=self._span_tflop(span),
            disposition=disposition,
            selected_item_id=selected_id,
            candidate_evidence=(evidence,),
            loads=tuple(loads),
            call_span=span,
            baseline=baseline,
        )

    def _observe(self, part, work) -> None:
        identity = (part.root_id, part.part)
        names = set(extract_lexical_names(part.text, word_list=self.word_list))
        had_pending = identity in self._pending_name_tokens_by_part
        previous = set(self._pending_name_tokens_by_part.get(identity, ()))
        self._pending_name_tokens_by_part.setdefault(identity, set()).update(names)
        try:
            super()._observe(part, work)
        except BaseException:
            if had_pending:
                self._pending_name_tokens_by_part[identity] = previous
            else:
                self._pending_name_tokens_by_part.pop(identity, None)
            raise
        if work.disposition == "form_pending":
            return
        if work.disposition == "accommodate":
            for write in work.writes:
                if write.kept and write.item_id is not None:
                    self._record_root_names(
                        write.item_id, part.root_id, names,
                        covered_parts=frozenset({(part.root_id, part.part)}),
                    )
        if work.disposition != "form_commit":
            self._pending_name_tokens_by_part.pop(identity, None)

    def feed_piece(self, piece, *, buffer_id: str | None = None):
        """Retain lexical text for an attributed user answer until its buffer commits."""
        if piece.kind != "user-answer":
            return super().feed_piece(piece, buffer_id=buffer_id)
        identity = (piece.root_id, 1)
        had_pending = identity in self._pending_name_tokens_by_part
        previous = set(self._pending_name_tokens_by_part.get(identity, ()))
        self._pending_name_tokens_by_part.setdefault(identity, set()).update(
            extract_lexical_names(piece.text, word_list=self.word_list)
        )
        try:
            change = super().feed_piece(piece, buffer_id=buffer_id)
        except BaseException:
            if had_pending:
                self._pending_name_tokens_by_part[identity] = previous
            else:
                self._pending_name_tokens_by_part.pop(identity, None)
            raise
        answer_status = None if change.trace is None else change.trace.get("answer_status")
        if answer_status not in {"matched", "seed"}:
            if had_pending:
                self._pending_name_tokens_by_part[identity] = previous
            else:
                self._pending_name_tokens_by_part.pop(identity, None)
        return change

    def _flush(self, buffer, work) -> None:
        super()._flush(buffer, work)
        if work.disposition != "form_commit":
            return
        for write in work.writes:
            if not write.kept or write.item_id is None:
                continue
            for member in buffer.members:
                names = set(extract_lexical_names(member.text, word_list=self.word_list))
                names.update(self._pending_name_tokens_by_part.get((member.root_id, member.part), ()))
                self._record_root_names(
                    write.item_id,
                    member.root_id,
                    names,
                    covered_parts=frozenset((value.root_id, value.part) for value in buffer.members),
                )
                self._pending_name_tokens_by_part.pop((member.root_id, member.part), None)

    def _ask(self, question: Question, tier: str | None, ask_index: int | None) -> Answer:
        """Keep the question attempt/retry policy while replacing cosine ordering."""
        store = self.bundle.store
        self._last_lexical_route = None
        prompt = render_prompt("", question.question)
        prompt_sha256 = sha256_hex(prompt.encode())
        stamp = self.clock.stamp()
        call_start = self.meter.next_call_index

        def with_route(answer: Answer, route: LexicalRouting | None = None) -> Answer:
            trace = dict(answer.trace or {})
            if route is not None:
                trace["lexroute"] = route.to_record()
            return replace(answer, trace=trace)

        if self.backend.count_tokens(prompt) + _LEXICAL_ANSWER_RESERVE_TOKENS > self.backend.spec.served_w:
            return with_route(self._finish(
                stamp,
                call_start,
                attempts=(),
                candidates=(),
                loads=(),
                confidence=None,
                reply=None,
                retry_skipped=False,
                unavailable={
                    "text_sha256": prompt_sha256,
                    "reserve_tokens": _LEXICAL_ANSWER_RESERVE_TOKENS,
                },
                answer=Answer("", None, "unavailable"),
            ), None)

        with self.meter.tagged(loop_count=0):
            key = extract_question_signature(self.backend, self.config.signature, question.question)
        route, fits = self._all_lexical_candidates(question.question, key)
        self._last_lexical_route = route
        candidates = tuple(
            (candidate.item_id, fits[candidate.item_id])
            for candidate in route.candidates[:3]
        )
        metas = tuple(store.get_meta(item_id) for item_id, _fit in candidates)
        meta_by_id = {meta.item_id: meta for meta in metas}
        rank_one = metas[0] if metas else None
        if not candidates:
            return with_route(self._finish_hold(
                stamp,
                call_start,
                attempts=(),
                candidates=(),
                loads=(),
                hold_attempt=None,
            ), route)

        attempts: list[_LexicalAttempt] = []
        loads = []
        next_attempt_index = 1

        def run_generation(current_prompt: str, *, meta, retry_index: int) -> _LexicalAttempt:
            nonlocal next_attempt_index
            slot_id = "" if meta is None else meta.item_id
            slot_version = None if meta is None else meta.version
            attachment = (
                nullcontext(None)
                if meta is None
                else attach_candidate_delta(self.backend, store, slot_id, slot_version)
            )
            with attachment as load:
                if load is not None:
                    loads.append(load)
                start = self.meter.next_call_index
                tag = {"loop_count": 0}
                if load is not None:
                    tag["load_ms"] = load.load_ms
                with self.meter.tagged(**tag):
                    result = self.backend.generate(
                        current_prompt,
                        max_new_tokens=_LEXICAL_ANSWER_RESERVE_TOKENS,
                        retry_index=retry_index,
                        token_logprobs=True,
                    )
                stop = self.meter.next_call_index
                confidence, logprobs = self._confidence(result)
                line = extract_answer_line(result.text)
                record = {
                    "tier": tier,
                    "item_id": question.item_id,
                    "ask_index": ask_index,
                    "attempt_index": next_attempt_index,
                    "retry_index": retry_index,
                    "slot_id_or_empty": slot_id,
                    "slot_version": slot_version,
                    "prompt_sha256": sha256_hex(current_prompt.encode()),
                    "raw_text": result.text,
                    "token_ids": tuple(result.token_ids),
                    "valid_logprobs": logprobs,
                    "selected_or_hold_reason": self._first_reason(result.text, confidence),
                    "call_index_start": start,
                    "call_index_stop": stop,
                }
                next_attempt_index += 1
                attempt = _LexicalAttempt(
                    record,
                    result.text,
                    line,
                    confidence,
                    slot_id,
                    slot_version,
                    self._valid_label(None if meta is None else meta.label),
                    retry_index,
                )
                attempts.append(attempt)
                return attempt

        top_meta = metas[0]
        if top_meta.lineage.consolidated_at is not None:
            first = run_generation(prompt, meta=None, retry_index=0)
            if self._accepted(first):
                first.record["selected_or_hold_reason"] = "selected"
                return with_route(self._finish_answer(
                    stamp, call_start, attempts, candidates, loads, first,
                    first.raw_text, (), first.answer_line,
                ), route)

        mounted_attempts: list[_LexicalAttempt] = []
        first_mounted = True
        for item_id, _fit in candidates:
            meta = meta_by_id[item_id]
            if (
                meta.lineage.consolidated_at is not None
                or meta.lineage.revoked
                or meta.lineage.replaced_by is not None
            ):
                continue
            current = run_generation(prompt, meta=meta, retry_index=0)
            mounted_attempts.append(current)
            if first_mounted and self._accepted(current):
                current.record["selected_or_hold_reason"] = "selected"
                return with_route(self._finish_answer(
                    stamp, call_start, attempts, candidates, loads, current,
                    current.raw_text, (), current.answer_line,
                ), route)
            first_mounted = False

        selected = None
        for attempt in mounted_attempts:
            if self._accepted(attempt) and (
                selected is None
                or (
                    selected.confidence is not None
                    and attempt.confidence is not None
                    and attempt.confidence > selected.confidence
                )
            ):
                selected = attempt
        if selected is not None:
            for attempt in mounted_attempts:
                if self._accepted(attempt) and attempt is not selected:
                    attempt.record["selected_or_hold_reason"] = "eligible_not_selected"
            selected.record["selected_or_hold_reason"] = "selected"
            return with_route(self._finish_answer(
                stamp, call_start, attempts, candidates, loads, selected,
                selected.raw_text, (), selected.answer_line,
            ), route)

        first_attempts = tuple(attempts)
        best_first = self._highest_confidence(first_attempts)
        retry_skipped = False
        hold_attempt = best_first
        if best_first is not None and needs_retry(best_first.raw_text):
            retry_prompt = render_retry(prompt, best_first.raw_text)
            if self.backend.count_tokens(retry_prompt) + _LEXICAL_ANSWER_RESERVE_TOKENS > self.backend.spec.served_w:
                retry_skipped = True
                best_first.record["selected_or_hold_reason"] = "hold_retry_skipped"
            else:
                if best_first.slot_id:
                    retry_meta = meta_by_id[best_first.slot_id]
                    retried = run_generation(retry_prompt, meta=retry_meta, retry_index=1)
                else:
                    retried = run_generation(retry_prompt, meta=None, retry_index=1)
                if self._accepted(retried):
                    retried.record["selected_or_hold_reason"] = "selected_retry"
                    best_first.record["selected_or_hold_reason"] = "format_retry"
                    return with_route(self._finish_answer(
                        stamp, call_start, attempts, candidates, loads, retried,
                        best_first.raw_text, (retried.raw_text,), retried.answer_line,
                    ), route)
                if retried.confidence is not None and not needs_retry(retried.raw_text):
                    hold_attempt = retried
                    retried.record["selected_or_hold_reason"] = "hold_decision"
                else:
                    best_first.record["selected_or_hold_reason"] = "hold_format"
        return with_route(self._finish_hold(
            stamp,
            call_start,
            attempts=tuple(attempts),
            candidates=candidates,
            loads=tuple(loads),
            hold_attempt=hold_attempt,
            fallback_meta=rank_one,
            retry_skipped=retry_skipped,
        ), route)


LexicalQuestionEngine = LexicalSwitchEngine


__all__ = (
    "LexicalQuestionEngine",
    "LexicalRankedCandidate",
    "LexicalRouting",
    "LexicalSwitchEngine",
    "WordListSnapshot",
    "extract_lexical_names",
    "rank_lexical_candidates",
)

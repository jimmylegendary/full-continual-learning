"""Check the public split boundary of an emitted OL-1 train stream."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from fcl.bench.audit import split_text
from fcl.bench.audit.report import FAIL, NOT_RUN, PASS, REPORT, Check, zero
from fcl.bench.audit.splits import SEALED, audit_splits
from fcl.bench.data import writer
from fcl.bench.data.banks import bank
from fcl.bench.data.basis import read_item_basis
from fcl.bench.data.names import surface_forms
from fcl.bench.data.replay import question_forms
from fcl.bench.data.tokens import TokenCounter
from fcl.contracts import canon, files, vocab
from fcl.contracts.errors import LEDGER_MISMATCH, ContractError, FormatError
from fcl.model.data_ext import worlds
from fcl.model.data_ext.extension import _plain_path
from fcl.model.data_ext.ol1_episodes import (
    EPISODES_FILE, MANIFEST_FILE, QUESTION_LIMIT, QUESTION_ORDER, RULE, SCHEMA_VERSION, SUBTYPES,
)

_TEXT = {"type": "string", "minLength": 1}
_ID = canon.pattern(vocab.ITEM_ID_PATTERN)
_SHA = canon.pattern(vocab.SHA256_PATTERN)
_COUNT = {"type": "integer", "minimum": 0}
_POSITIVE = {"type": "integer", "minimum": 1}
_PIECES = canon.closed_object({"piece_id": _ID, "text": _TEXT})
_PIECE_IDS = {"type": "array", "items": _ID, "uniqueItems": True, "maxItems": 3}
_QUESTION = canon.closed_object({
    "question_id": canon.pattern(r"q-[0-9a-f]{16}"),
    "surface": {"enum": [f"train-Q:{variant}" for variant in range(6)]},
    "type": {"enum": list(QUESTION_ORDER)}, "subtype": {"enum": list(SUBTYPES)},
    "text": _TEXT, "gold": _TEXT,
    "evidence_pieces": {**_PIECE_IDS, "minItems": 1}, "superseded_pieces": _PIECE_IDS,
})
_EPISODE = canon.compile_schema(canon.closed_object({
    "episode_id": canon.pattern(r"[0-9a-f]{16}"),
    "world_id": _ID, "seed": _COUNT, "context": _ID, "k": {"enum": [1, 3], "type": "integer"},
    "window": {"enum": ["run", "revision"]},
    "pieces": {"type": "array", "items": _PIECES, "minItems": 1, "maxItems": 3},
    "augmentation": {"const": "none"}, "unrelated_text_id": {"type": "null"},
    "questions": {"type": "array", "items": _QUESTION, "minItems": 1, "maxItems": QUESTION_LIMIT},
}))
_MANIFEST = canon.compile_schema(canon.closed_object({
    "schema_version": {"const": SCHEMA_VERSION}, "split": {"const": "train"},
    "seed_range": {"const": "train"}, "start": _COUNT, "count": _POSITIVE,
    "generator_version": {"const": writer.GENERATOR_VERSION},
    "tokenizer": canon.closed_object({"id": _TEXT, "sha256": _SHA}),
    "rules": canon.closed_object({"episodes": {"const": RULE}}),
    "files": canon.closed_object({EPISODES_FILE: _SHA}),
    "windows": canon.closed_object(dict.fromkeys(("run_k1", "run_k3", "revision_k3"), _COUNT)),
    "question_types": canon.closed_object(dict.fromkeys(QUESTION_ORDER, _COUNT)),
    "run_only": canon.closed_object(dict.fromkeys(("k1", "k3", "questions", "revise", "replaced"), _COUNT)),
    "discarded": canon.closed_object(dict.fromkeys(("replay_errors", "empty_runs"), _COUNT)),
    "tokens": canon.closed_object(dict.fromkeys(("pieces", "questions", "total"), _COUNT)),
    "estimated_worlds_for_50m": canon.nullable(_POSITIVE),
}))

_WORD = re.compile(r"[a-z]+", re.IGNORECASE | re.ASCII)
_SENTENCE_END = re.compile(r"(?<=[.?!])\s+|\n")
_DATED = re.compile(r"^Day [0-9]+: ")
_EPISODE_HEADER = re.compile(r"^\[Day [0-9]+\] [A-Za-z]+ (?:hall|house)\.")
_VALUE_WORDS = {
    token
    for word in (
        *(word for forms in vocab.VALUE_FORMS.values() for pair in forms.items() for word in pair),
        *vocab.OUTCOMES.keys(), *vocab.OUTCOMES.values(), *vocab.SITES,
    )
    for token in split_text.normalize(word)
}
_BAND_SURFACE_CHECKS = (
    "names", "new-names", "verb-stems", "verb-inflections", "question-hashes",
    "statement-hashes",
)
_BAND_GRAM_CHECKS = (
    "train-Q/train-D", "train-Q/dev-D", "dev-Q/train-D", "dev-Q/dev-D",
)
_REQUIRED_PASS_CHECKS = frozenset({
    "contract", "generator-version", "seeds", "F3-in-train", "L4", "L5", "L10",
    "bank/question-hashes", "bank/statement-hashes", "bank/all-hashes",
    *(f"{band}/{name}" for band in ("dev-A", "dev-B")
      for name in (*_BAND_SURFACE_CHECKS, *_BAND_GRAM_CHECKS)),
})
_REQUIRED_REPORT_CHECKS = frozenset({"L5-first-token", "L10-context-overlap"})
_REQUIRED_CHECKS = _REQUIRED_PASS_CHECKS | _REQUIRED_REPORT_CHECKS | {SEALED}


@dataclass(frozen=True)
class SplitAudit:
    checks: tuple[Check, ...]

    @property
    def passed(self) -> bool:
        """Required checks pass. Reports and the sealed-materials result are accounted for."""
        by_name = {check.name: check for check in self.checks}
        if len(by_name) != len(self.checks) or not _REQUIRED_CHECKS <= by_name.keys():
            return False
        if any(by_name[name].status != PASS for name in _REQUIRED_PASS_CHECKS):
            return False
        if any(by_name[name].status != REPORT for name in _REQUIRED_REPORT_CHECKS):
            return False
        return all(
            check.status != FAIL and (check.status != NOT_RUN or check.name == SEALED)
            for check in self.checks
        )


@dataclass
class _Words:
    names: set[str] = field(default_factory=set)
    verbs: set[str] = field(default_factory=set)

    @property
    def inflections(self) -> set[str]:
        return {form for verb in self.verbs for form in surface_forms("verb", verb)[1:]}


@dataclass
class _Texts:
    questions: set[str] = field(default_factory=set)
    statements: set[str] = field(default_factory=set)
    answers: set[str] = field(default_factory=set)

    def words(self) -> set[str]:
        return {
            word.lower() for group in (self.questions, self.statements, self.answers)
            for text in group for word in _WORD.findall(text)
        }


def _read_episodes(root: Path, counter: TokenCounter) -> tuple[dict, _Texts, dict[int, str]]:
    root = _plain_path(root)
    if not root.is_dir() or {entry.name for entry in root.iterdir()} != {MANIFEST_FILE, EPISODES_FILE}:
        raise FormatError("expected a directory containing only the episode stream and manifest")
    manifest_path, path = (_plain_path(root / name) for name in (MANIFEST_FILE, EPISODES_FILE))
    if not manifest_path.is_file() or not path.is_file():
        raise FormatError("episode stream and manifest must be regular files")
    manifest = canon.parse_json(manifest_path.read_bytes())
    canon.check_record(manifest, _MANIFEST, MANIFEST_FILE)
    if manifest["tokenizer"] != counter.record():
        raise ContractError(LEDGER_MISMATCH, "episode tokenizer differs")
    start, end = manifest["start"], manifest["start"] + manifest["count"]
    worlds._check_pair("train", start)
    worlds._check_pair("train", end - 1)

    found, seeds, ids, content = _Texts(), {}, set(), set()
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for number, raw in enumerate(stream, 1):
            sha.update(raw)
            row = canon.parse_json(raw)
            canon.check_record(row, _EPISODE, f"{EPISODES_FILE} row {number}")
            seed, world_id = row["seed"], row["world_id"]
            if not start <= seed < end or seeds.setdefault(seed, world_id) != world_id:
                raise FormatError(f"episode row {number} has inconsistent train provenance")
            piece_ids = {piece["piece_id"] for piece in row["pieces"]}
            if len(row["pieces"]) != row["k"] or len(piece_ids) != row["k"]:
                raise FormatError(f"episode row {number} has inconsistent piece count")
            if row["window"] == "revision" and (
                row["k"] != 3 or all(q["type"] != "revise" for q in row["questions"])
            ):
                raise FormatError(f"episode row {number} lacks a revision window or question")
            for q in row["questions"]:
                if (not piece_ids.issuperset(q["evidence_pieces"] + q["superseded_pieces"])
                        or q["gold"] == vocab.HOLD_ANSWER
                        or (q["type"] == "revise") != bool(q["superseded_pieces"])):
                    raise FormatError(f"episode row {number} has an invalid answer or support")
            pieces = tuple(piece["text"] for piece in row["pieces"])
            questions = tuple(question["text"] for question in row["questions"])
            if row["episode_id"] in ids or (pieces, questions) in content:
                raise FormatError(f"episode row {number} is a duplicate")
            ids.add(row["episode_id"])
            content.add((pieces, questions))
            found.statements.update(pieces)
            found.questions.update(questions)
            found.answers.update(q["gold"] for q in row["questions"])
    if sha.hexdigest() != manifest["files"][EPISODES_FILE]:
        raise ContractError(LEDGER_MISMATCH, "episode file SHA-256 differs")
    if len(seeds) != manifest["count"]:
        raise FormatError("the episode stream does not cover its declared train range")
    return manifest, found, seeds


def _verify_worlds(roots: Sequence[Path], band: str, counter: TokenCounter) -> dict[int, str]:
    if not roots:
        raise FormatError(f"{band} needs at least one world")
    found = {}
    for path in roots:
        root = _plain_path(path)
        _plain_path(root / files.WORLD_MANIFEST_NAME)
        worlds._refuse_sealed(root)
        seed = files.read_world_manifest(root)["seed"]
        worlds._check_pair(band, seed)
        manifest = worlds.check_world(root, band, seed, counter)
        if seed in found:
            raise FormatError(f"a {band} seed was supplied twice")
        found[seed] = manifest["world_id"]
    return found


def _world_words(roots: Sequence[Path]) -> _Words:
    """Include question-only names and verbs from the verified item's slots."""
    found = _Words()
    for root in roots:
        world = files.read_world(root / files.WORLD_FILE)
        for kind, names in files.world_names(world).items():
            target = found.verbs if kind == "verb" else found.names
            target.update(name.lower() for name in names)
        found.names.update(
            statement["slots"]["alias"].lower() for statement in world["statements"]
            if statement["kind"] == "ALIAS"
        )
        for basis in read_item_basis(root):
            form = question_forms(**basis.query)[0]
            for slot, value in basis.slots.items():
                kind = form.slots[slot]
                if kind == "verb":
                    found.verbs.add(value.lower())
                elif kind in ("person", "thing", "place", "alias"):
                    found.names.add(value.lower())
    return found


def _dev_texts(roots: Sequence[Path]) -> _Texts:
    found = _Texts()
    for root in roots:
        for name in files.STREAM_FILES.values():
            found.statements.update(piece.text for piece in files.read_stream(root / name))
        found.questions.update(item.question for item in files.read_items(root / files.ITEMS_FILE))
    return found


def _matchers(templates: Iterable[str]) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Return normalized public templates whose slots each consume exactly one token."""
    return tuple(
        (template, split_text.normalize(template)) for template in dict.fromkeys(templates)
    )


def _surface_templates(
    texts: Iterable[str], matchers: Sequence[tuple[str, tuple[str, ...]]], known_slots: set[str],
    public_fixed_words: set[str], *, mask_unmatched_unknowns: bool = False,
) -> set[str]:
    shapes = set()
    max_match_tokens = max(1, max((len(expected) for _, expected in matchers), default=1))
    max_span = max(
        2,
        max(
            (sum(bool(sentence.strip()) for sentence in _SENTENCE_END.split(template))
             for template, _ in matchers),
            default=1,
        ),
    )

    def matching_templates(tokens: Sequence[str]) -> set[str]:
        return {
            template
            for template, expected in matchers
            if len(expected) == len(tokens)
            and all(wanted == split_text.SLOT or wanted == actual
                    for wanted, actual in zip(expected, tokens, strict=True))
        }

    def add_unmatched(sentence: str) -> None:
        tokens = split_text.normalize(sentence)
        shapes.add(" ".join(
            "{slot}" if token in known_slots else token for token in tokens
        ))
        if mask_unmatched_unknowns:
            # A known value can also be a literal bank word, so preserve public literals too.
            shapes.add(" ".join(
                "{slot}" if token not in public_fixed_words else token for token in tokens
            ))
            shapes.add(" ".join(
                "{slot}" if token in known_slots or token not in public_fixed_words else token
                for token in tokens
            ))

    def clean_candidate(text: str) -> str:
        normalized = re.sub(r"\s+", " ", text).strip()
        normalized = _DATED.sub("", normalized)
        return _EPISODE_HEADER.sub("", normalized).strip()

    def split_sentences(text: str) -> list[str]:
        segments = []
        for raw_segment in _SENTENCE_END.split(text):
            segment = clean_candidate(raw_segment)
            if segment:
                segments.append(segment)
        return segments

    def add_spans(segments: Sequence[str], max_width: int) -> None:
        candidates = [(segment, split_text.normalize(segment)) for segment in segments]
        for start, (segment, tokens) in enumerate(candidates):
            matched = matching_templates(tokens)
            if matched:
                shapes.update(matched)
            else:
                add_unmatched(segment)
            if not tokens or len(tokens) >= max_match_tokens:
                continue
            candidate_tokens = list(tokens)
            for end in range(start + 1, min(len(candidates), start + max_width)):
                segment_tokens = candidates[end][1]
                if not segment_tokens:
                    continue
                candidate_tokens.extend(segment_tokens)
                if len(candidate_tokens) > max_match_tokens:
                    break
                matched = matching_templates(candidate_tokens)
                if matched:
                    shapes.update(matched)

    for text in texts:
        prepared = clean_candidate(text)
        if not prepared:
            continue
        whole_match = matching_templates(split_text.normalize(prepared))
        if whole_match:
            shapes.update(whole_match)
            continue

        prepared_segments = split_sentences(prepared)
        add_spans(prepared_segments, max_span)
        raw_segments = split_sentences(text)
        if raw_segments != prepared_segments:
            raw_max_span = len(raw_segments) if "\n" in text else max_span
            add_spans(raw_segments, raw_max_span)
    return shapes


def _hashes(templates: Iterable[str]) -> set[str]:
    return {split_text.template_hash(template) for template in templates}


def _grams(templates: Iterable[str]) -> set[tuple[str, ...]]:
    return {gram for template in templates for gram in split_text.ngrams(split_text.normalize(template))}


def _bank_checks(train: _Texts, dev: _Texts) -> list[Check]:
    train_questions, train_statements = _hashes(train.questions), _hashes(train.statements)
    dev_questions, dev_statements = _hashes(dev.questions), _hashes(dev.statements)
    return [
        zero("bank/question-hashes", "0 shared question template hashes", sorted(train_questions & dev_questions)),
        zero("bank/statement-hashes", "0 shared statement template hashes", sorted(train_statements & dev_statements)),
        zero("bank/all-hashes", "0 shared public template hashes",
             sorted((train_questions | train_statements) & (dev_questions | dev_statements))),
    ]


def _compare_band(
    band: str, train: _Texts, dev: _Texts, train_bank: _Texts, dev_bank: _Texts,
    train_words: _Words, dev_words: _Words, matchers: Sequence[tuple[str, tuple[str, ...]]],
    public_fixed_words: set[str],
) -> list[Check]:
    terms = train.words()
    name_leaks = terms & dev_words.names
    names_in_train_worlds = train_words.names
    slots = (
        _VALUE_WORDS | train_words.names | train_words.verbs | train_words.inflections
        | dev_words.names | dev_words.verbs | dev_words.inflections
    )
    tq = _surface_templates(
        train.questions, matchers, slots, public_fixed_words, mask_unmatched_unknowns=True,
    )
    td = _surface_templates(
        train.statements, matchers, slots, public_fixed_words, mask_unmatched_unknowns=True,
    )
    dq = _surface_templates(dev.questions, matchers, slots, public_fixed_words) | dev_bank.questions
    dd = _surface_templates(dev.statements, matchers, slots, public_fixed_words) | dev_bank.statements
    dev_hashes = _hashes(dq | dd)
    overlaps = {
        "names": name_leaks,
        "new-names": name_leaks - names_in_train_worlds,
        "verb-stems": terms & dev_words.verbs,
        "verb-inflections": terms & dev_words.inflections,
        "question-hashes": _hashes(tq) & dev_hashes,
        "statement-hashes": _hashes(td) & dev_hashes,
    }
    checks = [
        zero(f"{band}/{name}", "0 overlaps in the emitted stream", sorted(leaks))
        for name, leaks in overlaps.items()
    ]

    questions = {"train": _grams(tq | train_bank.questions), "dev": _grams(dq)}
    statements = {"train": _grams(td | train_bank.statements), "dev": _grams(dd)}
    checks += [
        zero(f"{band}/{q}-Q/{d}-D", "0 shared question/statement 4-grams",
             (" ".join(gram) for gram in sorted(q_grams & d_grams)))
        for q, q_grams in questions.items() for d, d_grams in statements.items()
    ]
    return checks


def audit_episode_splits(
    train_episodes: Path, train_worlds: Sequence[Path], dev_a: Sequence[Path],
    dev_b: Sequence[Path], counter: TokenCounter,
) -> SplitAudit:
    """Audit the hashed train stream against independently verified public world folders."""
    _, episodes, seeds = _read_episodes(train_episodes, counter)
    if _verify_worlds(train_worlds, "train", counter) != seeds:
        raise ContractError(LEDGER_MISMATCH, "train episode seeds and world IDs differ from the supplied worlds")
    by_band = {"dev-A": dev_a, "dev-B": dev_b}
    for band, roots in by_band.items():
        _verify_worlds(roots, band, counter)

    banks = {"train": bank("train"), "dev": bank("dev")}
    checks = audit_splits([*train_worlds, *dev_a, *dev_b], counter, banks=banks)
    train_bank, dev_bank = (
        _Texts(set(value.question_templates()), set(value.statement_templates()))
        for value in banks.values()
    )
    checks += _bank_checks(train_bank, dev_bank)
    templates = sorted(
        train_bank.questions | train_bank.statements | dev_bank.questions | dev_bank.statements
    )
    matchers = _matchers(templates)
    public_fixed_words = {
        token for template in templates for token in split_text.normalize(template)
        if token != split_text.SLOT
    }
    train_words = _world_words(train_worlds)
    for band, roots in by_band.items():
        checks += _compare_band(
            band, episodes, _dev_texts(roots), train_bank, dev_bank,
            train_words, _world_words(roots), matchers, public_fixed_words,
        )
    return SplitAudit(tuple(checks))

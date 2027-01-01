"""Build observation scripts and evaluator schedules for dev formation scenes."""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

from fcl.bench.audit import split_text
from fcl.bench.data import labels, render, replay, writer
from fcl.bench.data.banks import TemplateBank, bank
from fcl.bench.data.cuts import Query
from fcl.bench.data.tokens import TokenCounter
from fcl.contracts import canon, files, matching, vocab
from fcl.contracts.errors import ContractError, FormatError
from fcl.model.data_ext import worlds
from fcl.model.data_ext.cue_hard import _world_folders, open_cue_world
from fcl.model.data_ext.ext_base import load_verified_base
from fcl.model.data_ext.extension import (
    BASE_FILES,
    CUE_FILES,
    QUESTIONS,
    ExtensionManifest,
    _plain_path,
    _read_rows,
    build_question_registry,
    check_base_world,
    check_cli_paths,
    check_collection,
    make_question_id,
    read_extension,
    write_extension,
)

if TYPE_CHECKING:
    from fcl.bench.data.assemble import BuiltPiece, World

RULE = "formation-script-1"
M = 3
_RETURN_WINDOW = 20
_REPLY_TEMPLATES = (
    "No, none of those. I mean {place} {kind}.",
    "That is not the one. I am speaking of {place} {kind}.",
    "Something else: {place} {kind} is what I have in mind.",
)
_PLACE_KINDS = {"F1": "hall", "F2": "house"}
_FORBIDDEN = frozenset({
    "new", "first", "never", "unknown", "context", "schema", "rule", "same", "like", "again",
    "before", "fresh", "formation", "buffer", "label",
})
_TELLABLE = frozenset({"BIND", "HEAD", "EDGE", "INST", "OWN"})
_WORD = re.compile(r"[A-Za-z]+")
_SCRIPT_ID = re.compile(r"s-[a-f0-9]{16}")

_ID = canon.pattern(vocab.ITEM_ID_PATTERN)
_QID = canon.pattern(r"q-[0-9a-f]{16}")
_TEXT = {"type": "string", "minLength": 1}
_AFTER = {"type": "integer", "minimum": 1}
_COUNT = {"type": "integer", "minimum": 0}
_BOOL = {"type": "boolean"}


def _array(items: dict) -> dict:
    return {"type": "array", "items": items, "uniqueItems": True}


_ORACLE_SCHEMAS = {
    kind: canon.compile_schema(canon.closed_object({"kind": {"const": kind}, **fields}))
    for kind, fields in {
        "header": {
            "script": {"enum": ["return", "mixed", "ask"]}, "script_id": canon.pattern(_SCRIPT_ID.pattern),
            "known": _array(_ID), "fresh": _array(_ID), "m": {"const": M},
            "both_below_m": _BOOL, "followup_candidate_count": _AFTER,
            "excluded_followup_ids": _array(_QID),
        },
        "step": {
            "after": _AFTER, "piece_id": _ID, "context": _ID, "opens_buffer": _BOOL,
            "context_case": {"enum": list(vocab.CASES)}, "schema_case": {"enum": list(vocab.CASES)},
            "boundary": {"enum": list(vocab.BOUNDARIES)},
        },
        "reply": {
            "after": _AFTER, "context": _ID, "answer": _TEXT, "told_stmt": canon.nullable(_ID),
            "observed_count": _COUNT, "reached_m": _BOOL,
        },
        "question": {
            "after": _AFTER, "question_id": _QID, "context": _ID, "gold": _TEXT,
            "subtype": {"enum": ["r-bind", "r-edge", "r-inst", "c-chain"]},
            "value_domain": {"enum": ["role", "person", "outcome", "color"]},
            "slots": canon.closed_object({}, {key: _TEXT for key in ("place", "person", "verb", "thing")}),
            "stage": {"enum": ["before_reply", "after_reply", "followup"]},
        },
    }.items()
}


@dataclass(frozen=True)
class FormationScript:
    """One learner stream, its ordered oracle rows and the texts it references."""

    script_id: str
    learner: tuple[dict, ...]
    oracle: tuple[dict, ...]
    question_texts: Mapping[str, str]

    @property
    def header(self) -> dict:
        return self.oracle[0]


@dataclass(frozen=True)
class _Scene:
    kind: str
    known: tuple[str, ...]
    fresh: tuple[str, ...]
    indices: tuple[int, ...]
    anchor: int  # index in the base stream of B's first observation or mixed return


@dataclass(frozen=True)
class _Question:
    query: Query
    text: str
    gold: str

    def row(self, world_id: str, after: int, stage: str, *, gold: str | None = None) -> dict:
        return {
            "kind": "question", "after": after, "question_id": make_question_id(world_id, self.text),
            "context": self.query.context, "gold": self.gold if gold is None else gold,
            "subtype": self.query.subtype, "value_domain": self.query.value_domain,
            "slots": dict(self.query.slots), "stage": stage,
        }


def _context(piece: BuiltPiece) -> str:
    (context,) = piece.draft.contexts
    return context


def _positions(obs: Sequence[BuiltPiece]) -> dict[str, list[int]]:
    positions: dict[str, list[int]] = {}
    for index, piece in enumerate(obs):
        positions.setdefault(_context(piece), []).append(index)
    return positions


def _scenes(obs: Sequence[BuiltPiece], positions: Mapping[str, list[int]]) -> Iterable[_Scene]:
    def ready(before: int, exclude: set[str], limit: int) -> dict[str, list[int]]:
        formed = [c for c, rows in positions.items()
                  if c not in exclude and len(rows) >= M and rows[M - 1] < before]
        return {c: positions[c][:M] for c in formed[:limit]}

    def end(context: str) -> int:
        rows = positions[context]
        return rows[min(M, len(rows)) - 1]

    for b, rows in positions.items():
        first = rows[0]
        if not first:
            continue
        a = _context(obs[first - 1])
        a_rows = positions[a]
        count = bisect_left(a_rows, first)
        if count < M or count == len(a_rows):
            continue
        back = a_rows[count]
        if back - first > _RETURN_WINDOW:
            continue
        last = max(back, end(b) if end(b) <= first + _RETURN_WINDOW else back)
        known = {a: a_rows[:count + 1], **ready(first, {a, b}, 1)}
        indices = sorted(i for group in (*known.values(), rows) for i in group if i <= last)
        yield _Scene("return", tuple(known), (b,), tuple(indices), first)

    for c, c_rows in positions.items():
        c_first = c_rows[0]
        for b, b_rows in positions.items():
            count = bisect_left(b_rows, c_first)
            if not 0 < count < min(M, len(b_rows)):
                continue
            back = b_rows[count]
            if bisect_left(c_rows, back) >= M:
                continue
            known = ready(b_rows[0], {b, c}, 2)
            if len(known) != 2:
                continue
            last = max(end(b), end(c), back)
            indices = sorted(i for group in (*known.values(), b_rows, c_rows) for i in group if i <= last)
            yield _Scene("mixed", tuple(known), (b, c), tuple(indices), back)


def _statements(pieces: Sequence[BuiltPiece]) -> Iterable[Mapping]:
    return (statement for piece in pieces for statement in piece.draft.statements)


def _answer(query: Query, state: replay.WorldState) -> str:
    return replay.answer(query.subtype, query.slots, state, query.value_domain)


def _recall(state: replay.WorldState, context: str) -> Iterable[tuple[Query, str]]:
    """Keep one question per binding, superior, badge and person/verb event."""
    groups: dict[tuple[str, str], dict[str, tuple[Query, str]]] = {}
    for key, fact in state.facts.items():
        if fact.value is None:
            continue
        match key:
            case ("role", place, person):
                query = Query("r-bind", {"place": place, "person": person}, "role", context)
                groups.setdefault(("role", place), {})[person] = (query, fact.value)
            case ("superior", person):
                query = Query("r-edge", {"person": person}, "person", context)
                groups.setdefault(("superior", ""), {})[person] = (query, fact.value)
            case ("own" | "worn" as relation, person):
                query = Query("c-chain", {"person": person}, "color", context)
                badges = groups.setdefault(("badge", ""), {})
                if relation == "own" or person not in badges:
                    badges[person] = (query, fact.value)

    for (place, person, verb, thing), outcomes in state.events.items():
        if len(outcomes) == 1:
            query = Query("r-inst", {"place": place, "person": person, "verb": verb, "thing": thing},
                          "outcome", context)
            groups.setdefault((place, verb), {}).setdefault(person, (query, next(iter(outcomes))))
    return (entry for group in groups.values() for entry in group.values())


def _followups(base: World, scene: _Scene, pieces: Sequence[BuiltPiece], templates: TemplateBank) -> tuple[_Question, ...]:
    final = replay.WorldState.replay(_statements(pieces), partial=True)
    questions = []
    for context in (*scene.fresh, *scene.known):
        state = replay.WorldState.replay(
            (stmt for stmt in _statements(pieces) if stmt["context"] == context), partial=True,
        )
        for query, gold in _recall(state, context):
            if _answer(query, state) != gold or _answer(query, final) != gold:
                continue
            salt = str((RULE, base.seed, scene.kind, context, query.subtype, tuple(query.slots.items())))
            variant = int(canon.sha256_hex(salt.encode()), 16)
            text = render.render_question(query.subtype, query.value_domain, query.slots, templates, variant).text
            questions.append(_Question(query, text, gold))
    return tuple(questions)


def _steps(base: World, scene: _Scene, pieces: Sequence[BuiltPiece]) -> tuple[dict, ...]:
    parts = [[(_context(piece), [stmt["stmt"] for stmt in piece.draft.statements])] for piece in pieces]
    recomputed = labels.label_pieces(base.record, "obs", [piece.piece for piece in pieces], parts)
    rows = []
    for after, (piece, label) in enumerate(zip(pieces, recomputed, strict=True), 1):
        if label["context_case"] != piece.label["context_case"]:
            raise FormatError("a partial observation changed its base context case")
        rows.append({
            "kind": "step", "after": after, "piece_id": piece.piece.piece_id, "context": label["context"],
            "context_case": label["context_case"], "schema_case": label["schema_case"],
            "boundary": label["boundary"], "opens_buffer": label["context"] in scene.fresh and piece.draft.first,
        })
    return tuple(rows)


def _location(base: World, context: str) -> tuple[str, str]:
    home = next(row for row in base.record["contexts"] if row["context"] == context)
    return home["place"], _PLACE_KINDS[home["family"]]


def _head(base: World, kind: str, context: str) -> tuple[str, str, str]:
    place, place_kind = _location(base, context)
    variant = int(canon.sha256_hex(f"{RULE}:{base.seed}:{kind}:{context}".encode()), 16)
    head = _REPLY_TEMPLATES[variant % len(_REPLY_TEMPLATES)].format(place=place, kind=place_kind)
    if any(matching.find_values(head, domain) for domain in vocab.VALUE_FORMS):
        raise FormatError("a reply template contains a benchmark value")
    return head, place, place_kind


def _reply(context: str, after: int, pieces: Sequence[BuiltPiece], answer: str, told_stmt: str | None = None) -> dict:
    count = sum(_context(piece) == context for piece in pieces[:after])
    return {"kind": "reply", "after": after, "context": context, "answer": answer, "told_stmt": told_stmt,
            "observed_count": count, "reached_m": count >= M}


def _reply_names(text: str, names: set[str]) -> set[str]:
    return {word.casefold() for word in _WORD.findall(text)} & names


def _exposed(text: str, candidates: Sequence[_Question]) -> set[str]:
    people = {q.gold for q in candidates if q.query.value_domain == "person"}
    found = {domain: set(matching.find_values(text, domain)) for domain in vocab.VALUE_FORMS}
    found["person"] = set(matching.find_values(text, people))
    return {q.text for q in candidates if q.gold in found[q.query.value_domain]}


def _forbidden(text: str) -> bool:
    return bool(_FORBIDDEN.intersection(_WORD.findall(text.casefold())))


def _ask_events(
    base: World, scene: _Scene, pieces: Sequence[BuiltPiece], at: int,
    candidates: tuple[_Question, ...], templates: TemplateBank,
) -> tuple[tuple[dict, ...], tuple[_Question, ...], tuple[str, ...]] | None:
    (b,) = scene.fresh
    head, place, place_kind = _head(base, "ask", b)
    prior, first = pieces[:at - 1], pieces[at - 1]
    seen = {name for piece in prior for name in piece.label["proper_nouns"]}
    if place in seen:
        raise FormatError("the ask location is already named in the observation stream")
    names = {name.casefold() for kind, values in files.world_names(base.record).items()
             if kind != "verb" for name in values}
    before = replay.WorldState.replay(_statements(prior), partial=True)
    for statement, variant in zip(first.draft.statements, first.variants, strict=True):
        if statement["kind"] not in _TELLABLE:
            continue
        told = render.render_statement(statement, templates, variant, family=first.draft.family).text
        if not first.text.startswith(f"[Day {first.draft.day}] {place} {place_kind}.") or told not in first.text:
            raise FormatError("the told sentence differs from the first observation")
        answer = f"{head} {told}"
        permitted = {value.casefold() for slot, value in statement["slots"].items()
                     if value is not None and vocab.STATEMENT_KINDS[statement["kind"]].slots[slot].type
                     in ("place", "person", "thing")}
        if _forbidden(answer) or _reply_names(answer, names) - (permitted | {place.casefold()}):
            continue
        exposed = _exposed(answer, candidates)
        after_reply = replay.WorldState.replay(_statements(prior), partial=True)
        after_reply.apply(statement)
        for q in candidates:
            if q.query.context != b or q.text in exposed or seen.intersection(q.query.slots.values()):
                continue
            before_gold, after_gold = _answer(q.query, before), _answer(q.query, after_reply)
            if (before_gold, after_gold) != (vocab.HOLD_ANSWER, vocab.HOLD_ANSWER):
                continue
            # Mention the location even for a question whose usual form only names a person.
            text = q.text if place in labels.proper_nouns(q.text, (place,)) else f"{place} {place_kind}. {q.text}"
            asked = replace(q, text=text)
            kept = tuple(asked if entry is q else entry for entry in candidates if entry.text not in exposed)
            skipped = tuple(sorted(make_question_id(base.world_id, text) for text in exposed))
            with_observations = replay.WorldState.replay(_statements(prior), partial=True)
            with_observations.apply(statement)
            for after, piece in enumerate(pieces[at - 1:], at):
                for observed in piece.draft.statements:
                    with_observations.apply(observed)
                if _context(piece) == b and _answer(q.query, with_observations) == q.gold:
                    return (
                        (asked.row(base.world_id, at - 1, "before_reply", gold=before_gold),
                         _reply(b, at - 1, pieces, answer, statement["stmt"]),
                         asked.row(base.world_id, at - 1, "after_reply", gold=after_gold),
                         asked.row(base.world_id, after, "followup")),
                        kept, skipped,
                    )
    return None


def _regular_replies(
    base: World, scene: _Scene, pieces: Sequence[BuiltPiece], at: int, candidates: tuple[_Question, ...],
) -> tuple[dict, ...]:
    replies = []
    for context in scene.fresh:
        answer, place, _ = _head(base, scene.kind, context)
        if not any(place in labels.proper_nouns(piece.text, (place,)) for piece in pieces[:at]):
            raise FormatError("a reply names a place before its observation")
        if _forbidden(answer) or _exposed(answer, candidates):
            raise FormatError("a reply contains a forbidden word or exposes evaluation gold")
        replies.append(_reply(context, at, pieces, answer))
    return tuple(replies)


def _script_id(base: World, scene: _Scene, kind: str, pieces: Sequence[BuiltPiece]) -> str:
    parts = [RULE, base.world_id, kind, list(scene.fresh), [piece.piece.piece_id for piece in pieces]]
    return "s-" + canon.sha256_hex(canon.json_bytes(parts))[:16]


def _check_oracle(oracle: Sequence[dict]) -> None:
    if not oracle or not isinstance(oracle[0], dict) or oracle[0].get("kind") != "header":
        raise FormatError("a script must begin with an oracle header")
    for index, row in enumerate(oracle):
        if not isinstance(row, dict):
            raise FormatError("an oracle script row must be an object")
        kind = row.get("kind")
        if not isinstance(kind, str) or kind not in _ORACLE_SCHEMAS or (index and kind == "header"):
            raise FormatError("an oracle script row has an invalid kind")
        canon.check_record(row, _ORACLE_SCHEMAS[kind], f"oracle script {kind}")


def _make_script(
    base: World, scene: _Scene, kind: str, pieces: Sequence[BuiltPiece],
    steps: tuple[dict, ...], candidates: tuple[_Question, ...], templates: TemplateBank,
) -> FormationScript | None:
    if not any(q.query.context in scene.fresh for q in candidates):
        return None
    at = scene.indices.index(scene.anchor) + 1
    excluded = ()
    followups = candidates
    if kind == "ask":
        ask = _ask_events(base, scene, pieces, at, candidates, templates)
        if ask is None:
            return None
        events, followups, excluded = ask
    else:
        events = _regular_replies(base, scene, pieces, at, candidates)

    earlier_question_ids = {row["question_id"] for row in events if row["kind"] == "question"}
    events_by_after: dict[int, list[dict]] = {}
    for event in events:
        events_by_after.setdefault(event["after"], []).append(event)
    question_texts = {}
    for q in followups:
        row = q.row(base.world_id, len(pieces), "followup")
        question_id = row["question_id"]
        if question_id in question_texts:
            raise FormatError("a script has duplicate follow-up question IDs")
        question_texts[question_id] = q.text
        if question_id not in earlier_question_ids:
            events_by_after.setdefault(len(pieces), []).append(row)

    script_id = _script_id(base, scene, kind, pieces)
    if _SCRIPT_ID.fullmatch(script_id) is None:
        raise FormatError("a script ID must be an opaque hash")
    header = {
        "kind": "header", "script_id": script_id, "script": kind, "known": list(scene.known),
        "fresh": list(scene.fresh), "m": M, "followup_candidate_count": len(candidates),
        "excluded_followup_ids": list(excluded),
        "both_below_m": kind == "mixed" and all(not row["reached_m"] for row in events),
    }
    learner = tuple(
        {"seq": step["after"], "piece_id": step["piece_id"], "kind": "obs", "text": piece.text}
        for step, piece in zip(steps, pieces, strict=True)
    )
    oracle = [header]
    for step in steps:
        oracle.append(step)
        oracle.extend(events_by_after.get(step["after"], ()))
    _check_oracle(oracle)
    return FormationScript(script_id, learner, tuple(oracle), question_texts)


def _dev_templates(base: World) -> TemplateBank:
    if base.split != "dev":
        raise FormatError("formation scripts require a dev world")
    dev = bank("dev")
    for templates in (bank("train"), dev):
        if split_text.shared_ngrams(templates.question_templates(), _REPLY_TEMPLATES):
            raise FormatError("a reply template shares a 4-gram with a public question template")
    return dev


def formation_scripts(base: World) -> tuple[FormationScript, ...]:
    """Build deterministic return, ask and mixed scripts from complete context prefixes."""
    templates = _dev_templates(base)
    obs = base.pieces["obs"]
    result = []
    for scene in _scenes(obs, _positions(obs)):
        pieces = [obs[i] for i in scene.indices]
        steps = _steps(base, scene, pieces)
        candidates = _followups(base, scene, pieces, templates)
        for kind in ((scene.kind, "ask") if scene.kind == "return" else (scene.kind,)):
            script = _make_script(base, scene, kind, pieces, steps, candidates, templates)
            if script is not None:
                result.append(script)
    return tuple(result)


def validate_script(script: FormationScript, base: World) -> None:
    """Check an evaluator schedule and its learner content against the original world."""
    templates = _dev_templates(base)
    if not isinstance(script.script_id, str) or _SCRIPT_ID.fullmatch(script.script_id) is None:
        raise FormatError("a script ID must be an opaque hash")
    _check_oracle(script.oracle)
    header = script.header
    kind = header["script"]
    obs = base.pieces["obs"]
    positions = _positions(obs)
    by_id = {piece.piece.piece_id: i for i, piece in enumerate(obs)}
    taken = []
    by_context: dict[str, list[int]] = {}
    for seq, row in enumerate(script.learner, 1):
        if (not isinstance(row, dict) or row.keys() != {"seq", "piece_id", "kind", "text"}
                or type(row["seq"]) is not int
                or row["seq"] != seq or row["kind"] != "obs" or not isinstance(row["piece_id"], str)
                or row["piece_id"] not in by_id):
            raise FormatError("a learner script must contain consecutive observation rows")
        index = by_id[row["piece_id"]]
        if row["text"] != obs[index].text:
            raise FormatError("learner observation text differs from the base")
        if taken and index <= taken[-1]:
            raise FormatError("learner observations differ from the base order")
        taken.append(index)
        by_context.setdefault(_context(obs[index]), []).append(index)
    if any(rows != positions[context][:len(rows)] for context, rows in by_context.items()):
        raise FormatError("learner observations omit part of a context prefix")
    scene_kind = "return" if kind == "ask" else kind
    scene = next((entry for entry in _scenes(obs, positions)
                  if entry.kind == scene_kind and list(entry.fresh) == header["fresh"]), None)
    if scene is None or tuple(taken) != scene.indices:
        raise FormatError("learner observations differ from the selected formation scene")

    pieces = [obs[i] for i in taken]
    steps = _steps(base, scene, pieces)
    candidates = _followups(base, scene, pieces, templates)
    expected = _make_script(base, scene, kind, pieces, steps, candidates, templates)
    if expected is None or script.script_id != expected.script_id or header != expected.header:
        raise FormatError("a script header differs from its scene or follow-up population")

    if tuple(row for row in script.oracle if row["kind"] == "step") != steps:
        raise FormatError("oracle step labels differ from the partial observation stream")
    replies = [row for row in script.oracle if row["kind"] == "reply"]
    expected_replies = [row for row in expected.oracle if row["kind"] == "reply"]
    anchors = ("after", "context", "observed_count", "reached_m")
    if [tuple(row[key] for key in anchors) for row in replies] != [
        tuple(row[key] for key in anchors) for row in expected_replies
    ]:
        raise FormatError("reply timing, target or observation count differs from the scene")
    if replies != expected_replies:
        raise FormatError("reply text or told sentence differs from the permitted reply")
    questions = [row for row in script.oracle if row["kind"] == "question"]
    if (questions != [row for row in expected.oracle if row["kind"] == "question"]
            or script.question_texts != expected.question_texts):
        raise FormatError("question references or gold differ from the replayed evaluation schedule")
    if [row["kind"] for row in script.oracle] != [row["kind"] for row in expected.oracle]:
        raise FormatError("oracle events are out of schedule order")


def _verified_inputs(
    base_root: Path, input_root: Path, counter: TokenCounter,
) -> tuple[list[tuple[Path, Path, ExtensionManifest]], dict[str, Path]]:
    bases, exts = _world_folders(base_root / "base"), _world_folders(input_root / "ext")
    if bases.keys() != exts.keys():
        raise FormatError("base and extension world folders must be paired")
    inputs = []
    for world_id, base_dir in bases.items():
        _plain_path(base_dir / files.WORLD_MANIFEST_NAME)
        worlds._refuse_sealed(base_dir)
        record = files.read_world_manifest(base_dir)
        column = record["parameters"].get("seed_range")
        if column not in ("dev-A", "dev-B") or world_id != record["world_id"]:
            raise FormatError("the input world must be in its own dev world folder")
        base = check_base_world(base_dir, column, record["seed"], counter)
        extension = read_extension(exts[world_id], base=base, allowed_files=BASE_FILES | CUE_FILES)
        if extension.part != "dev-repeat":
            raise FormatError("the input extension must be a dev repeat extension")
        inputs.append((base_dir, exts[world_id], extension))
    check_collection(manifest for _, _, manifest in inputs)
    cue_root = _plain_path(input_root / "cue-worlds")
    cues = _world_folders(cue_root) if cue_root.exists() else {}
    if cues.keys() != {manifest.base.world_id for _, _, manifest in inputs if manifest.cue_world is not None}:
        raise FormatError("cue world folders must match the verified references")
    return inputs, cues


def _stage_extension(
    base_dir: Path, ext_dir: Path, manifest: ExtensionManifest, cue_dir: Path | None,
    counter: TokenCounter, stage: Path,
) -> ExtensionManifest:
    world_id = manifest.base.world_id
    base = load_verified_base(base_dir, manifest.base, counter, stage / "base" / world_id)
    publish = stage / "publish"
    if cue_dir is not None:
        open_cue_world(cue_dir, manifest=manifest, counter=counter)
        copied = publish / "cue-worlds" / world_id
        shutil.copytree(cue_dir, copied)
        worlds.check_same(cue_dir, copied)

    contents = {name: (ext_dir / name).read_bytes() for name in BASE_FILES | CUE_FILES}
    texts = [row["text"] for row in _read_rows(QUESTIONS, contents[QUESTIONS])]
    allowed = set(BASE_FILES | CUE_FILES)
    for script in formation_scripts(base):
        learner = f"learner/scripts/{script.script_id}.jsonl"
        oracle = f"oracle/scripts/{script.script_id}.jsonl"
        if learner in allowed:
            raise FormatError("different formation scripts share an ID")
        allowed.update((learner, oracle))
        contents[learner], contents[oracle] = script.learner, script.oracle
        texts.extend(script.question_texts.values())
    contents[QUESTIONS] = build_question_registry(world_id, texts)
    return write_extension(
        publish / "ext" / world_id, part="dev-repeat+thin-path", column=manifest.column,
        base=manifest.base, cue_world=manifest.cue_world, rules={**manifest.rules, "formation_scripts": RULE},
        files_map=contents, allowed_files=allowed,
    )


def build_formation_scripts(
    base_dir, input_dir, counter: TokenCounter, out,
) -> tuple[ExtensionManifest, ...]:
    """Validate a cumulative dev collection and publish its scripts and verified cue copies."""
    sources = (_plain_path(base_dir), _plain_path(input_dir))
    target = check_cli_paths(out=out, inputs=sources)
    inputs, cues = _verified_inputs(*sources, counter)
    with TemporaryDirectory(prefix="formation-") as scratch:
        stage = Path(scratch)
        manifests = tuple(_stage_extension(
            base, ext, manifest, cues.get(manifest.base.world_id), counter, stage,
        ) for base, ext, manifest in inputs)
        check_cli_paths(out=target, inputs=sources)
        target.mkdir(parents=True)
        try:
            shutil.copytree(stage / "publish", target, dirs_exist_ok=True)
        except OSError:
            shutil.rmtree(target)
            raise
    return manifests


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--tokenizer", required=True, help="directory containing tokenizer.json")
    parser.add_argument("--base", required=True, help="directory containing the base world collection")
    parser.add_argument("--input", required=True, help="directory containing the cumulative dev extensions")
    parser.add_argument("--out", required=True, help="new output directory")
    args = parser.parse_args(argv)
    try:
        out = check_cli_paths(out=args.out, inputs=(args.base, args.input), tokenizer=args.tokenizer)
        manifests = build_formation_scripts(args.base, args.input, TokenCounter(args.tokenizer), out)
    except (ContractError, OSError, replay.ReplayError, writer.WorldFolderError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    for manifest in manifests:
        print(f"{manifest.base.world_id} {manifest.base.world_sha256}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

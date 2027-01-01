"""Generate and verify dev worlds with name cues erased from selected observations."""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory

from fcl.bench.audit.load import AuditWorld, load_world
from fcl.bench.data import labels, render, replay, writer
from fcl.bench.data.assemble import BuiltPiece, World
from fcl.bench.data.banks import bank
from fcl.bench.data.basis import read_item_basis
from fcl.bench.data.family_f1 import table_of
from fcl.bench.data.hooks import WorldHook
from fcl.bench.data.identify import evidence_pieces
from fcl.bench.data.tokens import TokenCounter
from fcl.contracts import canon, files, vocab
from fcl.contracts.errors import LEDGER_MISMATCH, ContractError, FormatError
from fcl.model.data_ext import cue_audit, extension, worlds
from fcl.model.data_ext.ext_base import load_verified_base
from fcl.model.data_ext.extension import (
    BASE_FILES,
    CUE_FILES,
    QUESTIONS,
    BaseRef,
    ExtensionManifest,
    _CUE_MARKER,
    _plain_path,
    _read_extension_snapshot,
    _read_rows,
    build_question_registry,
    check_base_world,
    check_cli_paths,
    check_collection,
    read_extension,
    write_extension,
)
from fcl.model.data_ext.question_pairs import _fresh_entities

RULE = "cue-erase-1"
_BOUNDARIES = ("none", "return")
_INST = (
    "The {role} {verb}ed a thing, which then {outcome}.",
    "Someone working as a {role} {verb}ed a thing, whereupon the thing {outcome}.",
    "The {role} {verb}ed a thing and watched until the thing {outcome}.",
    "Once the {role} had {verb}ed something, the thing {outcome}.",
    "The {role} took a thing, {verb}ed the thing, and the thing {outcome}.",
    "That day the {role} {verb}ed a thing; the thing {outcome}.",
)
_PERSON_NEUTRAL = "NEUTRAL:F1:person"
_KEPT = frozenset({"NEUTRAL:F1", "REV-CELL", "ANTI:outcome"})
_ERASABLE = _KEPT | {"INST", _PERSON_NEUTRAL}
_SHA256 = canon.pattern(vocab.SHA256_PATTERN)
_MARKER_SCHEMA = canon.compile_schema(canon.closed_object({
    "rule": {"const": RULE},
    "share": {"type": "number", "minimum": 0, "maximum": 1, "exclusiveMinimum": 0},
    "base_world_sha256": _SHA256,
    "pieces": {
        "type": "array", "items": canon.pattern(vocab.ITEM_ID_PATTERN),
        "minItems": 1, "uniqueItems": True,
    },
}))


@dataclass(frozen=True)
class CuePiece:
    ordinal: int
    piece_id: str


@dataclass(frozen=True)
class CueSelection:
    share: float
    pieces: tuple[CuePiece, ...]
    population: Mapping[str, int]
    known: Mapping[str, int]
    eligible: Mapping[str, int]
    targets: Mapping[str, int]
    replay_rejections: int

    @property
    def piece_ids(self) -> tuple[str, ...]:
        return tuple(piece.piece_id for piece in self.pieces)


def _relation(statement: Mapping) -> tuple[str, str, str, bool] | None:
    kind, slots = statement["kind"], statement["slots"]
    if kind == "INST":
        return slots["role"], slots["verb"], slots["outcome"], False
    if kind == "REV-CELL":
        return slots["role"], slots["verb"], slots["old_outcome"], False
    if kind == "ANTI" and slots["about"] == "outcome":
        return slots["role"], slots["verb"], slots["old_value"], True
    return None


def _known_match(state: replay.WorldState, place: str, relations: Sequence[tuple]) -> bool:
    matched = False
    for role, verb, outcome, former in relations:
        fact = state.fact("cell", place, role, verb)
        if fact is None:
            continue
        values = fact.former_values() if former else (fact.value,)
        if outcome not in values:
            return False
        matched = True
    return matched


def _shapes(piece: BuiltPiece) -> Iterable[str]:
    return (render.statement_shape(stmt, family="F1") for stmt in piece.draft.statements)


def _eligible_pieces(world: World) -> tuple[Counter, Counter, dict[str, list[BuiltPiece]]]:
    latents = {plan.context: plan.latent for plan in world.trace["plans"] if plan.latent.family == "F1"}
    tables = {context: table_of(latent) for context, latent in latents.items()}
    population = Counter(dict.fromkeys(_BOUNDARIES, 0))
    known = population.copy()
    eligible: dict[str, list[BuiltPiece]] = {boundary: [] for boundary in _BOUNDARIES}
    states: dict[str, replay.WorldState] = {}
    for piece in world.pieces["obs"]:
        draft = piece.draft
        if draft.family != "F1":
            continue
        (context,) = draft.contexts
        boundary = piece.label["boundary"]
        if not draft.first and boundary in eligible:
            population[boundary] += 1
            relations = [relation for stmt in draft.statements if (relation := _relation(stmt))]
            matches = [other for other, state in states.items()
                       if _known_match(state, latents[other].place, relations)]
            twin = any(other != context and tables[other] == tables[context] for other in states)
            if matches == [context] and not twin:
                known[boundary] += 1
                if set(_shapes(piece)) <= _ERASABLE:
                    eligible[boundary].append(piece)
        if context not in states:
            states[context] = replay.WorldState()
        for statement in draft.statements:
            states[context].apply(statement)
    return population, known, eligible


def _weaken(statement: Mapping) -> Mapping:
    kind, slots = statement["kind"], statement["slots"]
    if kind == "INST":
        return {**statement, "kind": "CELL", "slots": {
            slot: slots[slot] for slot in ("place", "role", "verb", "outcome")
        }}  # fmt: skip
    if kind == "NEUTRAL":
        return {**statement, "slots": {**slots, "person": None}}
    return statement


def _weak_statements(pieces: Sequence[BuiltPiece], ordinals: Collection[int]) -> Iterable[Mapping]:
    for piece in pieces:
        for statement in piece.draft.statements:
            yield _weaken(statement) if piece.draft.ordinal in ordinals else statement


def _preserves_answers(world: World, ordinals: Collection[int]) -> bool:
    try:
        for tier, cut in world.cuts["obs"].items():
            cell = files.cell_key("obs", tier)
            state = replay.WorldState.replay(_weak_statements(world.pieces["obs"][:cut.pieces], ordinals))
            for item in world.items:
                record = item.record
                if cell not in record.valid_cells:
                    continue
                query = item.basis.query
                gold = replay.answer(state=state, **query)
                nearest = None if record.answerable else replay.nearest(state=state, **query)
                if (gold, nearest) != (record.gold_by_cell[cell], record.nearest):
                    return False
    except (LookupError, replay.ReplayError):
        return False
    return True


def _rank(seed: int, ordinal: int) -> str:
    return hashlib.sha256(f"{RULE}:{seed}:{ordinal}".encode("utf-8")).hexdigest()


def select_cue_hard(world: World, *, share: float = 0.2) -> CueSelection:
    """Select each boundary's quota in a fixed order, testing cumulative erasure."""
    if world.split != "dev":
        raise FormatError("cue erasure requires a dev world")
    if type(share) not in (float, int) or not 0 <= share <= 1:
        raise FormatError("the cue share must be between zero and one")
    population, known, eligible = _eligible_pieces(world)
    targets = {boundary: round(share * population[boundary]) for boundary in _BOUNDARIES}
    chosen: dict[int, CuePiece] = {}
    rejected = 0
    for boundary, pieces in eligible.items():
        remaining = targets[boundary]
        for piece in sorted(pieces, key=lambda piece: _rank(world.seed, piece.draft.ordinal)):
            if not remaining:
                break
            ordinal = piece.draft.ordinal
            if not _preserves_answers(world, chosen.keys() | {ordinal}):
                rejected += 1
                continue
            chosen[ordinal] = CuePiece(ordinal, piece.piece.piece_id)
            remaining -= 1
    return CueSelection(
        share, tuple(chosen[index] for index in sorted(chosen)), dict(population), dict(known),
        {boundary: len(pieces) for boundary, pieces in eligible.items()}, targets, rejected,
    )


def _someone_templates(templates) -> tuple[str, ...]:
    return tuple(text.format(person="Someone") for text in templates.statements[_PERSON_NEUTRAL])


def _erased_text(piece: BuiltPiece, templates) -> str:
    parts = [f"[Day {piece.draft.day}]"]
    for stmt, variant, shape in zip(piece.draft.statements, piece.variants, _shapes(piece), strict=True):
        if shape == "INST":
            parts.append(_INST[variant % len(_INST)].format(**stmt["slots"]))
        elif shape == _PERSON_NEUTRAL:
            group = _someone_templates(templates)
            parts.append(group[variant % len(group)])
        elif shape in _KEPT:
            parts.append(render.render_statement(stmt, templates, variant, family="F1").text)
        else:
            raise FormatError(f"{shape} loses its content without names")
    return " ".join(parts)


def _oracle_excerpt(
    pieces: Sequence[files.Piece], inside: Sequence[tuple[str, Sequence[str]]],
    evidence: Sequence[str], former: Sequence[str],
) -> dict:
    current = set(evidence_pieces(evidence, inside))
    conflict = current | set(evidence_pieces(former, inside))

    def excerpt(homes: set[str]) -> str:
        return "\n".join(piece.text for piece in pieces if piece.piece_id in homes)

    return {"min": excerpt(current), "conflict": excerpt(conflict) if former else None}


@dataclass(frozen=True)
class _CueMarker(WorldHook):
    data: bytes

    def extra_files(self, world: World) -> Mapping[str, bytes]:
        return {_CUE_MARKER: self.data}


def rebuild_cue_world(world: World, selection: CueSelection, counter: TokenCounter, *, base_sha256: str) -> World:
    """Rewrite the selected observation text at the original piece boundaries."""
    if not selection.pieces:
        return world
    templates = bank("dev")
    if len(templates.statements["INST"]) != len(_INST):
        raise FormatError("the cue instances must be paired with the dev templates")
    cue_audit.check_erased_templates(_INST + _someone_templates(templates), templates)
    chosen = {entry.ordinal: entry.piece_id for entry in selection.pieces}
    obs = []
    for piece in world.pieces["obs"]:
        if piece.draft.ordinal in chosen:
            if chosen[piece.draft.ordinal] != piece.piece.piece_id:
                raise FormatError("the cue selection refers to a different piece")
            text = _erased_text(piece, templates)
            piece = replace(piece, text=text, piece=replace(piece.piece, text=text))
        obs.append(piece)
    stream = [piece.piece for piece in obs]
    inside = [(p.piece.piece_id, [s["stmt"] for s in p.draft.statements]) for p in obs]
    parts = [[(piece.draft.contexts[0], stmts)] for piece, (_, stmts) in zip(obs, inside, strict=True)]
    new_labels = labels.label_pieces(world.record, "obs", stream, parts)
    obs = [
        replace(piece, label={**label, "cue_hard": True, "proper_nouns": []})
        if piece.draft.ordinal in chosen else piece
        for piece, label in zip(obs, new_labels, strict=True)
    ]
    items = [replace(item, oracle_ctx={**item.oracle_ctx, "obs": _oracle_excerpt(
        stream, inside, item.checked.evidence["obs"], item.checked.superseded["obs"],
    )}) for item in world.items]

    cuts = {}
    texts = [piece.text for piece in stream]
    for tier, cut in world.cuts["obs"].items():
        tokens = counter.count("\n".join(texts[:cut.pieces]))
        if cut.pieces < len(texts):
            next_tokens = counter.count("\n".join(texts[:cut.pieces + 1]))
        else:
            # The next observation was outside the stored stream. Keep its original increment.
            next_tokens = tokens + cut.next_tokens - cut.tokens
        cuts[tier] = replace(cut, tokens=tokens, next_tokens=next_tokens)

    marker = {"rule": RULE, "share": selection.share, "base_world_sha256": base_sha256,
              "pieces": list(selection.piece_ids)}
    canon.check_record(marker, _MARKER_SCHEMA, "cue marker")
    return replace(
        world, pieces={**world.pieces, "obs": obs}, items=items, cuts={**world.cuts, "obs": cuts},
        hook=_CueMarker(canon.json_bytes(marker) + b"\n"),
    )


def _check_tokens(world: AuditWorld, counter: TokenCounter) -> None:
    counts = files.read_token_counts(world.root / files.token_counts_file(counter.id))
    expected = {piece.piece_id: counter.count(piece.text)
                for stream in world.streams.values() for piece in stream.pieces}
    if counts["tokenizer"] != counter.record() or counts["pieces"] != expected:
        raise ContractError(LEDGER_MISMATCH, "cue world token counts differ from the streams")
    audit = files.read_audit(world.root / files.AUDIT_FILE)
    for rendering, stream in world.streams.items():
        texts = [piece.text for piece in stream.pieces]
        for tier, count in stream.counts.items():
            cut = audit["cuts"][rendering][tier]
            tokens = counter.count("\n".join(texts[:count]))
            target = vocab.TIER_TOKENS[tier]
            if (cut["pieces"], cut["tokens"], cut["target"]) != (count, tokens, target) or tokens > target:
                raise ContractError(LEDGER_MISMATCH, f"cue world cut tokens differ for {rendering}/{tier}")
            if count < len(texts):
                more = counter.count("\n".join(texts[:count + 1]))
                if cut["tokens_with_next_piece"] != more:
                    raise ContractError(LEDGER_MISMATCH, f"cue world next-piece tokens differ for {rendering}/{tier}")


def _check_oracle_contexts(world: AuditWorld) -> None:
    obs = world.streams["obs"]
    rows = read_item_basis(world.root)
    basis = {row.item_id: row for row in rows}
    if len(rows) != len(world.items) or set(basis) != {item.item_id for item in world.items}:
        raise FormatError("the cue world item basis differs from its items")
    inside = [(piece.piece_id, stmts) for piece, stmts in zip(obs.pieces, obs.inside, strict=True)]
    for item in world.items:
        result = replay.Resolution(None)
        if item.answerable:
            result = replay.resolve(state=obs.final, **basis[item.item_id].query)
        expected = _oracle_excerpt(obs.pieces, inside, result.evidence, result.superseded)
        if files.read_oracle_ctx(world.root / files.oracle_ctx_file(item.item_id))["obs"] != expected:
            raise ContractError(LEDGER_MISMATCH, "cue world oracle context differs from the observations")


def _check_base_item_ids(rows, expected_ids, *, source: str) -> None:
    actual = [row["item_id"] for row in rows if row["kind"] == "base"]
    expected = set(expected_ids)
    if not set(actual) <= expected:
        raise FormatError(f"cue base item IDs differ from {source} items")


def open_cue_world(
    folder, *, manifest: ExtensionManifest, counter: TokenCounter, ext_dir=None,
) -> BaseRef:
    """Verify a derived world's provenance and recalculate its text-dependent fields."""
    base, cue = manifest.base, manifest.cue_world
    if cue is None or cue == base or replace(cue, world_sha256=base.world_sha256) != base:
        raise FormatError("the extension must name a distinct cue world with base provenance")
    if manifest.split != "dev" or manifest.column != base.seed_range or base.seed_range not in ("dev-A", "dev-B"):
        raise FormatError("the cue world must belong to the extension's dev column")
    root = _plain_path(folder)
    _plain_path(root / files.WORLD_MANIFEST_NAME)
    worlds._refuse_sealed(root)
    try:
        marker = canon.parse_json(_plain_path(root / _CUE_MARKER).read_bytes())
        canon.check_record(marker, _MARKER_SCHEMA, "cue marker")
        if marker["base_world_sha256"] != base.world_sha256:
            raise ContractError(LEDGER_MISMATCH, "the cue marker base SHA-256 differs")
        worlds._check_pair(base.seed_range, base.seed)
        record = worlds.check_world(root, base.seed_range, base.seed, counter)
        found = BaseRef(
            record["world_id"], record["seed"], record["parameters"]["seed_range"],
            record["world_sha256"], record["generator_version"], record["tokenizer"],
        )
        if found != cue:
            raise ContractError(LEDGER_MISMATCH, "the cue world reference or SHA-256 differs")
        world = load_world(root)
        selected = [label for stream in world.streams.values() for label in stream.labels if label["cue_hard"]]
        if [label["piece_id"] for label in selected] != marker["pieces"] or any(
            label["rendering"] != "obs" or label["family"] != "F1" or label["proper_nouns"]
            or label["boundary"] not in _BOUNDARIES for label in selected
        ):
            raise ContractError(LEDGER_MISMATCH, "cue world labels differ from the marker")
        if ext_dir is not None:
            ext_manifest, contents = _read_extension_snapshot(
                ext_dir, base=manifest.base, allowed_files=manifest.files,
            )
            if ext_manifest != manifest:
                raise ContractError(LEDGER_MISMATCH, "the cue extension differs from its verified manifest")
            routes = list(_read_rows(extension.CUE_ROUTES, contents[extension.CUE_ROUTES]))
            if [row["piece_id"] for row in routes] != marker["pieces"]:
                raise FormatError("cue route piece IDs differ from the cue marker")
            cue_items = list(_read_rows(extension.CUE_ITEMS, contents[extension.CUE_ITEMS]))
            _check_base_item_ids(cue_items, (item.item_id for item in world.items), source="derived")
        names = {name for kind in ("place", "person", "thing") for name in world.names[kind]}
        selected_ids = set(marker["pieces"])
        if any(labels.proper_nouns(piece.text, names) for piece in world.streams["obs"].pieces
               if piece.piece_id in selected_ids):
            raise FormatError("a cue observation still names a world entity")
        _check_tokens(world, counter)
        _check_oracle_contexts(world)
    except OSError as error:
        raise FormatError("the cue world files cannot be read") from error
    except (LookupError, ValueError) as error:
        raise FormatError("the cue world records cannot be replayed") from error
    return found


def _world_folders(folder: Path) -> dict[str, Path]:
    root = _plain_path(folder)
    if not root.is_dir():
        raise FormatError("an input world collection is missing")
    paths = {path.name: _plain_path(path) for path in sorted(root.iterdir())}
    if not paths or any(not path.is_dir() for path in paths.values()):
        raise FormatError("an input world collection must contain world folders")
    return paths


def _verified_inputs(source: Path, counter: TokenCounter) -> list[tuple[Path, Path, ExtensionManifest]]:
    bases, exts = _world_folders(source / "base"), _world_folders(source / "ext")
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
        inputs.append((base_dir, exts[world_id], read_extension(
            exts[world_id], base=base, allowed_files=BASE_FILES,
        )))
    check_collection(manifest for _, _, manifest in inputs)
    return inputs


def _stage_extension(base_dir, ext_dir, manifest, counter, stage, share) -> ExtensionManifest:
    world_id = manifest.base.world_id
    world = load_verified_base(base_dir, manifest.base, counter, stage / "base" / world_id)
    selection = select_cue_hard(world, share=share)
    cue = None
    items, routes, added = [], [], []
    if selection.pieces:
        variant = rebuild_cue_world(world, selection, counter, base_sha256=manifest.base.world_sha256)
        cue_dir = stage / "publish" / "cue-worlds" / world_id
        digest = writer.write_world(variant, counter, cue_dir)
        cue = replace(manifest.base, world_sha256=digest)
        cue_audit.audit_cue_world(manifest.base, cue_dir, selection, counter)
        _, thing = _fresh_entities(world, counter)
        items, added = cue_audit.cue_items(world, selection, thing=thing)
        routes = cue_audit.cue_routes(variant, selection)

    original_manifest, contents = _read_extension_snapshot(
        ext_dir, base=manifest.base, allowed_files=BASE_FILES,
    )
    if original_manifest != manifest:
        raise ContractError(LEDGER_MISMATCH, "the input extension differs from its verified manifest")
    questions = [row["text"] for row in _read_rows(QUESTIONS, contents[QUESTIONS])]
    contents.update({
        QUESTIONS: build_question_registry(world_id, [*questions, *added]),
        cue_audit.ITEMS: items, cue_audit.ROUTES: routes,
    })
    staged_manifest = write_extension(
        stage / "publish" / "ext" / world_id, part=manifest.part, column=manifest.column,
        base=manifest.base, cue_world=cue, rules={**manifest.rules, "cue_hard": RULE},
        files_map=contents, allowed_files=BASE_FILES | CUE_FILES,
    )
    if cue is not None:
        staged_ext_dir = stage / "publish" / "ext" / world_id
        staged_manifest, staged_contents = _read_extension_snapshot(
            staged_ext_dir, base=manifest.base, allowed_files=BASE_FILES | CUE_FILES,
        )
        open_cue_world(cue_dir, manifest=staged_manifest, counter=counter, ext_dir=staged_ext_dir)
        _check_base_item_ids(
            list(_read_rows(extension.CUE_ITEMS, staged_contents[extension.CUE_ITEMS])),
            (item.record.item_id for item in world.items),
            source="base",
        )
    return staged_manifest


def build_cue_hard(input_dir, counter: TokenCounter, out, *, share: float = 0.2) -> tuple[ExtensionManifest, ...]:
    """Verify the input collection and stage all audits before publishing anything."""
    target = check_cli_paths(out=out, inputs=(input_dir,))
    inputs = _verified_inputs(_plain_path(input_dir), counter)
    with TemporaryDirectory(prefix="cue-world-") as scratch:
        stage = Path(scratch)
        manifests = tuple(_stage_extension(*entry, counter, stage, share) for entry in inputs)
        check_cli_paths(out=target, inputs=(input_dir,))
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(stage / "publish", target)
    return manifests


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--tokenizer", required=True, help="directory containing tokenizer.json")
    parser.add_argument("--input", required=True, help="directory containing base and ext")
    parser.add_argument("--out", required=True, help="new output directory")
    args = parser.parse_args(argv)
    try:
        out = check_cli_paths(out=args.out, inputs=(args.input,), tokenizer=args.tokenizer)
        manifests = build_cue_hard(args.input, TokenCounter(args.tokenizer), out)
    except (ContractError, OSError, writer.WorldFolderError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    for manifest in manifests:
        if manifest.cue_world is None:
            print(f"{manifest.base.world_id} {manifest.base.world_sha256}")
        else:
            print(f"{manifest.base.world_id} {manifest.base.world_sha256} {manifest.cue_world.world_sha256}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

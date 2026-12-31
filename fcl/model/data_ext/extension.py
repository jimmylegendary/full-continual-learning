"""Read and write the manifest, provenance and question registry of a dev extension."""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, replace
from pathlib import Path, PurePosixPath

from fcl.bench.data.tokens import TOKENIZER_FILE, TokenCounter
from fcl.contracts import canon, files, vocab
from fcl.contracts.errors import LEDGER_MISMATCH, ContractError, FormatError
from fcl.model.data_ext import worlds
from fcl.model.data_ext.partitions import partition_of

SCHEMA_VERSION = "melete.data-ext/v0"
QUESTIONS = "learner/questions.jsonl"
QUESTION_PAIRS = "oracle/question_pairs.jsonl"
NEIGHBOURS = "oracle/neighbours.jsonl"
NAME_SPANS = "oracle/name_spans.jsonl"
BASE_FILES = frozenset({QUESTIONS, QUESTION_PAIRS, NEIGHBOURS, NAME_SPANS})
CUE_FILES = frozenset({"oracle/cue_hard_items.jsonl", "oracle/cue_hard_routes.jsonl"})
_CUE_MARKER = "oracle/cue_hard.json"
_MANIFEST = "manifest.json"
_DEV = ("dev-A", "dev-B")
_PARTS = ("dev-repeat", "dev-repeat+thin-path")
_SCRIPT_PATH = re.compile(r"(learner|oracle)/scripts/((?:s-|script-)?[0-9a-f]+)\.jsonl")


@dataclass(frozen=True)
class BaseRef:
    world_id: str
    seed: int
    seed_range: str
    world_sha256: str
    generator_version: str
    tokenizer: dict[str, str]


@dataclass(frozen=True)
class ExtensionManifest:
    schema_version: str
    part: str
    split: str
    column: str
    base: BaseRef
    cue_world: BaseRef | None
    rules: dict[str, str]
    files: dict[str, str]


_TEXT = {"type": "string", "minLength": 1}
_COUNT = {"type": "integer", "minimum": 0}
_ID = canon.pattern(vocab.ITEM_ID_PATTERN)
_SHA256 = canon.pattern(vocab.SHA256_PATTERN)
_QUESTION_ID = canon.pattern(r"q-[0-9a-f]{16}")
_BASE_REF = canon.closed_object({
    "world_id": _ID,
    "seed": _COUNT,
    "seed_range": {"enum": list(_DEV)},
    "world_sha256": _SHA256,
    "generator_version": _TEXT,
    "tokenizer": canon.closed_object({"id": _TEXT, "sha256": _SHA256}),
})
_MANIFEST_SCHEMA = canon.compile_schema(canon.closed_object({
    "schema_version": {"const": SCHEMA_VERSION},
    "part": {"enum": list(_PARTS)},
    "split": {"const": "dev"},
    "column": {"enum": list(_DEV)},
    "base": _BASE_REF,
    "cue_world": canon.nullable(_BASE_REF),
    "rules": {"type": "object", "additionalProperties": _TEXT},
    "files": {"type": "object", "additionalProperties": _SHA256},
}))
_ROW_SCHEMAS = {
    QUESTIONS: canon.compile_schema(canon.closed_object({"question_id": _QUESTION_ID, "text": _TEXT})),
    QUESTION_PAIRS: canon.compile_schema(canon.closed_object({
        "piece_id": _ID,
        "stmt": _ID,
        "context": _ID,
        "gold": {"enum": list(vocab.OUTCOMES)},
        "valid_when": {"enum": ["world", "piece-alone"]},
        "layers": canon.closed_object({
            "same": canon.closed_object({"question_id": _QUESTION_ID, "diag_same_surface": {"const": True}}),
            "other": canon.closed_object({"question_id": _QUESTION_ID, "subtype": {"const": "r-inst"}}),
            "structure": canon.closed_object({
                "question_id": _QUESTION_ID, "subtype": {"const": "t-new-entities"},
            }),
        }),
    })),
    NEIGHBOURS: canon.compile_schema(canon.closed_object({
        "kind": {"enum": ["structure", "structure-shared-cell", "entity"]},
        "contexts": {"type": "array", "items": _ID, "minItems": 2, "maxItems": 2, "uniqueItems": True},
        "later_first_piece": _ID,
        "shared_cells": _COUNT,
        "different_cells": _COUNT,
        "table_at": {"const": "initial"},
    })),
    NAME_SPANS: canon.compile_schema(canon.closed_object({
        "piece_id": _ID,
        "spans": {"type": "array", "items": canon.closed_object({
            "kind": {"enum": ["place", "person", "alias"]}, "start": _COUNT, "end": _COUNT,
        })},
    })),
}
_SCRIPT_STEP = canon.compile_schema(canon.closed_object({
    "seq": {"type": "integer", "minimum": 1},
    "piece_id": _ID,
    "kind": {"const": "obs"},
    "text": _TEXT,
}))


def _plain_path(value: str | os.PathLike) -> Path:
    path = Path(value)
    if ".." in path.parts:
        raise FormatError("a path contains a parent traversal")
    path = path.absolute()
    for component in (*reversed(path.parents), path):
        if component.is_symlink():
            raise FormatError("a path contains a symbolic link")
    return path


def check_cli_paths(*, out, inputs=(), tokenizer=None) -> Path:
    """Check the original path components and return the absolute output path."""
    target = _plain_path(out)
    sources = [_plain_path(path) for path in inputs]
    if tokenizer is not None:
        source = _plain_path(tokenizer)
        _plain_path(source / TOKENIZER_FILE)
        sources.append(source)
    for source in sources:
        if target.is_relative_to(source) or source.is_relative_to(target):
            raise FormatError("the output path overlaps an input path")
    for component in target.parents:
        if component.exists() and not component.is_dir():
            raise FormatError("an output parent is not a directory")
    if target.exists():
        raise FormatError("the output path already exists")
    return target


def check_base_world(folder, column: str, seed: int, counter: TokenCounter, *, expected_sha256=None) -> BaseRef:
    """Verify an ordinary world's provenance before using it as a base."""
    root = _plain_path(folder)
    _plain_path(root / files.WORLD_MANIFEST_NAME)
    worlds._refuse_sealed(root)
    if _plain_path(root / _CUE_MARKER).exists():
        raise FormatError("a cue-hard world cannot serve as the base")
    worlds._check_pair(column, seed)
    try:
        labels = files.read_piece_labels(_plain_path(root / files.PIECES_FILE))
    except OSError as error:
        raise FormatError("the base piece labels cannot be read") from error
    if any(label["cue_hard"] for label in labels):
        raise FormatError("a cue-hard piece cannot be in a base world")
    manifest = worlds.check_world(root, column, seed, counter)
    if expected_sha256 is not None and manifest["world_sha256"] != expected_sha256:
        raise ContractError(LEDGER_MISMATCH, "the base world SHA-256 differs")
    return BaseRef(
        world_id=manifest["world_id"], seed=manifest["seed"],
        seed_range=manifest["parameters"]["seed_range"], world_sha256=manifest["world_sha256"],
        generator_version=manifest["generator_version"], tokenizer=manifest["tokenizer"],
    )


def make_question_id(world_id: str, text: str) -> str:
    return "q-" + hashlib.sha256(f"{world_id}:{text}".encode("utf-8")).hexdigest()[:16]


def build_question_registry(world_id: str, texts: Iterable[str]) -> list[dict[str, str]]:
    """Return the unique question texts in question ID order."""
    registry: dict[str, str] = {}
    for text in texts:
        if not isinstance(text, str) or not text:
            raise FormatError("a question needs text")
        question_id = make_question_id(world_id, text)
        if registry.setdefault(question_id, text) != text:
            raise ContractError(LEDGER_MISMATCH, "different questions share an ID")
    return [{"question_id": key, "text": registry[key]} for key in sorted(registry)]


def jsonl_bytes(rows: Iterable[Mapping]) -> bytes:
    return b"".join(canon.json_bytes(dict(row)) + b"\n" for row in rows)


def _manifest_from(record, allowed_files: Iterable[str]) -> ExtensionManifest:
    canon.check_record(record, _MANIFEST_SCHEMA, _MANIFEST)
    base = BaseRef(**record["base"])
    if base.seed_range != record["column"] or partition_of(base.seed) != record["column"]:
        raise ContractError(LEDGER_MISMATCH, "the base seed belongs to another column")
    cue = BaseRef(**record["cue_world"]) if record["cue_world"] is not None else None
    if cue is not None and (cue == base or replace(cue, world_sha256=base.world_sha256) != base):
        raise ContractError(LEDGER_MISMATCH, "the cue world must share base provenance with a different SHA-256")

    names = set(record["files"])
    for name in names:
        path = PurePosixPath(name)
        if not path.parts or path.is_absolute() or ".." in path.parts or path.as_posix() != name:
            raise FormatError("the manifest contains a path that is not relative and normalized")
    if names != set(allowed_files):
        raise FormatError("the manifest files differ from the allowed file list")

    if record["part"] == "dev-repeat":
        if names != BASE_FILES | CUE_FILES and (names != BASE_FILES or cue is not None):
            raise FormatError("the files or cue reference do not match the dev extension part")
    else:
        expected = BASE_FILES | CUE_FILES
        scripts = {"learner": set(), "oracle": set()}
        for name in names - expected:
            match = _SCRIPT_PATH.fullmatch(name)
            if match is None:
                raise FormatError("an extension script has an invalid path")
            side, script_id = match.groups()
            scripts[side].add(script_id)
        if not expected <= names or scripts["learner"] != scripts["oracle"]:
            raise FormatError("the thin-path files must include the dev files and paired scripts")
    return ExtensionManifest(**{**record, "base": base, "cue_world": cue})


def _references(value) -> Iterable[str]:
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "question_id":
                if not isinstance(item, str):
                    raise FormatError("an oracle question reference must be a string")
                yield item
            else:
                yield from _references(item)
    elif isinstance(value, list):
        for item in value:
            yield from _references(item)


def _read_rows(name: str, data: bytes) -> Iterable[dict]:
    if not data:
        return
    if not data.endswith(b"\n"):
        raise FormatError(f"{name} has an unterminated JSON line")
    schema = _ROW_SCHEMAS.get(name)
    if name.startswith("learner/scripts/"):
        schema = _SCRIPT_STEP
    for seq, line in enumerate(data[:-1].split(b"\n"), 1):
        row = canon.parse_json(line)
        if schema is not None:
            canon.check_record(row, schema, name)
        elif not isinstance(row, dict):
            raise FormatError(f"{name} must contain JSON objects")
        if schema is _SCRIPT_STEP and row["seq"] != seq:
            raise FormatError(f"{name} must number its steps consecutively")
        yield row


def _check_rows(world_id: str, contents: Mapping[str, bytes]) -> None:
    questions = {}
    previous = ""
    for row in _read_rows(QUESTIONS, contents[QUESTIONS]):
        question_id, text = row["question_id"], row["text"]
        if question_id != make_question_id(world_id, text):
            raise ContractError(LEDGER_MISMATCH, "a question ID does not match its text")
        if question_id <= previous:
            raise FormatError("learner question IDs must be unique and sorted")
        questions[question_id] = text
        previous = question_id

    referenced = set()
    pair_answers = []
    for name, data in contents.items():
        if name == QUESTIONS:
            continue
        for row in _read_rows(name, data):
            if name.startswith("oracle/"):
                referenced.update(_references(row))
            if name == QUESTION_PAIRS:
                ids = [layer["question_id"] for layer in row["layers"].values()]
                if len(set(ids)) != 3:
                    raise FormatError("a question pair must have three distinct questions")
                pair_answers.append((row["gold"], ids))
            elif name == NAME_SPANS:
                starts = [span["start"] for span in row["spans"]]
                if starts != sorted(starts) or any(span["start"] >= span["end"] for span in row["spans"]):
                    raise FormatError("name spans must be ordered and nonempty")
            elif name == NEIGHBOURS and row["different_cells"] > row["shared_cells"]:
                raise FormatError("different cells cannot outnumber shared cells")
    if set(questions) != referenced:
        raise ContractError(LEDGER_MISMATCH, "learner question IDs and oracle references differ")
    for gold, ids in pair_answers:
        values = "|".join(map(re.escape, (gold, vocab.OUTCOMES[gold])))
        if any(re.search(rf"\b(?:{values})\b", questions[key], re.IGNORECASE) for key in ids):
            raise FormatError("a learner question contains its answer")


def write_extension(
    out_dir, *, part, column, base, cue_world, rules, files_map, allowed_files,
) -> ExtensionManifest:
    """Write a new extension with the manifest last, after all in-memory checks."""
    folder = check_cli_paths(out=out_dir)
    contents = {
        name: jsonl_bytes(_read_rows(name, rows) if isinstance(rows, bytes) else rows)
        for name, rows in files_map.items()
    }
    manifest = ExtensionManifest(
        SCHEMA_VERSION, part, "dev", column, base, cue_world, dict(rules),
        {name: hashlib.sha256(data).hexdigest() for name, data in contents.items()},
    )
    record = asdict(manifest)
    _manifest_from(record, allowed_files)
    _check_rows(base.world_id, contents)
    folder.mkdir(parents=True)
    for name, data in sorted(contents.items()):
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    (folder / _MANIFEST).write_bytes(canon.json_bytes(record) + b"\n")
    return manifest


def read_extension(folder, *, base: BaseRef, allowed_files: Iterable[str]) -> ExtensionManifest:
    """Read the extension with its independently verified base reference."""
    root = _plain_path(folder)
    manifest_path = _plain_path(root / _MANIFEST)
    try:
        paths, irregular = files._list_files(root)
        if irregular:
            raise FormatError("the extension contains links or special files")
        if _MANIFEST not in paths:
            raise FormatError("the extension manifest is missing")
        manifest = _manifest_from(canon.parse_json(manifest_path.read_bytes()), allowed_files)
        if manifest.base != base:
            raise ContractError(LEDGER_MISMATCH, "the extension base reference differs")
        if paths.keys() - {_MANIFEST} != manifest.files.keys():
            raise FormatError("the extension files differ from the manifest")
        contents = {name: paths[name].read_bytes() for name in sorted(manifest.files)}
    except OSError as error:
        raise FormatError("the extension files cannot be read") from error
    for name, data in contents.items():
        if hashlib.sha256(data).hexdigest() != manifest.files[name]:
            raise ContractError(LEDGER_MISMATCH, f"the SHA-256 differs for {name}")
    _check_rows(base.world_id, contents)
    return manifest


def check_collection(manifests: Iterable[ExtensionManifest]) -> None:
    """Require a single band, tokenizer and generator, with one extension per world."""
    common = None
    seen = set()
    for manifest in manifests:
        base = manifest.base
        current = (manifest.column, base.tokenizer, base.generator_version)
        if common is not None and current != common:
            raise ContractError(LEDGER_MISMATCH, "the collection mixes columns, tokenizers or generators")
        if base.world_id in seen:
            raise FormatError("the collection contains a duplicate world ID")
        common = current
        seen.add(base.world_id)

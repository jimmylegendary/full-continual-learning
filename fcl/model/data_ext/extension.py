"""Read and write the manifest, provenance and question registry of a dev extension."""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path, PurePosixPath

from fcl.bench.data import replay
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
CUE_ITEMS = "oracle/cue_hard_items.jsonl"
CUE_ROUTES = "oracle/cue_hard_routes.jsonl"
CUE_FILES = frozenset({CUE_ITEMS, CUE_ROUTES})
_CUE_MARKER = "oracle/cue_hard.json"
_MANIFEST = "manifest.json"
_DEV = ("dev-A", "dev-B")
_PARTS = ("dev-repeat", "dev-repeat+thin-path")
SCRIPT_ID_PATTERN = r"s-[0-9a-f]{16}"
FORMATION_M = 3
_SCRIPT_ID = re.compile(SCRIPT_ID_PATTERN)
_SCRIPT_PATH = re.compile(rf"(learner|oracle)/scripts/({SCRIPT_ID_PATTERN})\.jsonl")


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


def _array(items: dict) -> dict:
    return {"type": "array", "items": items, "uniqueItems": True}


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
    CUE_ROUTES: canon.compile_schema(canon.closed_object({
        "piece_id": _ID,
        "boundary": {"enum": list(vocab.BOUNDARIES)},
        "route_hit": {"type": "boolean"},
        "route_roles_out_hit": {"type": "boolean"},
        "recent_hit": {"type": "boolean"},
        "extracted_count": _COUNT,
    })),
}
_CUE_ITEM_SCHEMAS = {
    "base": canon.compile_schema(canon.closed_object({"kind": {"const": "base"}, "item_id": _ID})),
    "v-rule": canon.compile_schema(canon.closed_object({
        "kind": {"const": "v-rule"}, "question_id": _QUESTION_ID,
        "gold": {"enum": list(vocab.OUTCOMES)}, "subtype": {"const": "v-rule"},
        "revision_stmt": _ID, "piece_id": _ID, "eval_after_piece_id": _ID,
        "final_valid": {"type": "boolean"},
    })),
}
_SCRIPT_AFTER = {"type": "integer", "minimum": 1}
_ORACLE_SCHEMAS = {
    kind: canon.compile_schema(canon.closed_object({"kind": {"const": kind}, **fields}))
    for kind, fields in {
        "header": {
            "script": {"enum": ["return", "mixed", "ask"]}, "script_id": canon.pattern(_SCRIPT_ID.pattern),
            "known": _array(_ID), "fresh": _array(_ID), "m": {"const": FORMATION_M},
            "both_below_m": {"type": "boolean"}, "followup_candidate_count": _SCRIPT_AFTER,
            "excluded_followup_ids": _array(_QUESTION_ID),
        },
        "step": {
            "after": _SCRIPT_AFTER, "piece_id": _ID, "context": _ID, "opens_buffer": {"type": "boolean"},
            "context_case": {"enum": list(vocab.CASES)}, "schema_case": {"enum": list(vocab.CASES)},
            "boundary": {"enum": list(vocab.BOUNDARIES)},
        },
        "reply": {
            "after": _SCRIPT_AFTER, "context": _ID, "answer": _TEXT, "told_stmt": canon.nullable(_ID),
            "observed_count": _COUNT, "reached_m": {"type": "boolean"},
        },
        "question": {
            "after": _SCRIPT_AFTER, "question_id": _QUESTION_ID, "context": _ID, "gold": _TEXT,
            "subtype": {"enum": ["r-bind", "r-edge", "r-inst", "c-chain"]},
            "value_domain": {"enum": ["role", "person", "outcome", "color"]},
            "slots": canon.closed_object({}, {key: _TEXT for key in ("place", "person", "verb", "thing")}),
            "stage": {"enum": ["before_reply", "after_reply", "followup"]},
        },
    }.items()
}
_SCRIPT_STEP = canon.compile_schema(canon.closed_object({
    "seq": {"type": "integer", "minimum": 1},
    "piece_id": _ID,
    "kind": {"const": "obs"},
    "text": _TEXT,
}))


def _check_oracle(oracle: Sequence[dict]) -> None:
    """Validate one closed oracle script, including its header-first ordering."""
    if not oracle or not isinstance(oracle[0], dict) or oracle[0].get("kind") != "header":
        raise FormatError("a script must begin with an oracle header")
    for index, row in enumerate(oracle):
        if not isinstance(row, dict):
            raise FormatError("an oracle script row must be an object")
        kind = row.get("kind")
        if not isinstance(kind, str) or kind not in _ORACLE_SCHEMAS or (index and kind == "header"):
            raise FormatError("an oracle script row has an invalid kind")
        canon.check_record(row, _ORACLE_SCHEMAS[kind], f"oracle script {kind}")


def _plain_path(value: str | os.PathLike) -> Path:
    raw_path = os.fspath(value)
    if isinstance(raw_path, str) and raw_path.startswith("//"):
        raise FormatError("a path has a double-slash root")
    path = Path(raw_path)
    if path.root == "//":
        raise FormatError("a path has a double-slash root")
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
    real_target = Path(os.path.realpath(target))
    sources = [_plain_path(path) for path in inputs]
    if tokenizer is not None:
        source = _plain_path(tokenizer)
        _plain_path(source / TOKENIZER_FILE)
        sources.append(source)
    for source in sources:
        real_source = Path(os.path.realpath(source))
        if (
            target.is_relative_to(source)
            or source.is_relative_to(target)
            or real_target.is_relative_to(real_source)
            or real_source.is_relative_to(real_target)
        ):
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


def _checked_row(name: str, row, seq: int, schema) -> dict:
    if name == CUE_ITEMS:
        if not isinstance(row, dict):
            raise FormatError(f"{name} must contain JSON objects")
        kind = row.get("kind")
        if not isinstance(kind, str):
            raise FormatError("a cue item has an invalid kind")
        item_schema = _CUE_ITEM_SCHEMAS.get(kind)
        if item_schema is None:
            raise FormatError("a cue item has an invalid kind")
        canon.check_record(row, item_schema, name)
    elif schema is not None:
        canon.check_record(row, schema, name)
    elif not isinstance(row, dict):
        raise FormatError(f"{name} must contain JSON objects")
    if schema is _SCRIPT_STEP and row["seq"] != seq:
        raise FormatError(f"{name} must number its steps consecutively")
    return row


def _read_rows(name: str, data: bytes) -> Iterable[dict]:
    oracle_script = name.startswith("oracle/scripts/")
    if not data:
        if oracle_script:
            raise FormatError("an oracle script cannot be empty")
        return
    if not data.endswith(b"\n"):
        raise FormatError(f"{name} has an unterminated JSON line")
    schema = _ROW_SCHEMAS.get(name)
    if name.startswith("learner/scripts/"):
        schema = _SCRIPT_STEP
    lines = data[:-1].split(b"\n")
    if oracle_script:
        rows = [_checked_row(name, canon.parse_json(line), seq, None)
                for seq, line in enumerate(lines, 1)]
        _check_oracle(rows)
        yield from rows
        return
    for seq, line in enumerate(lines, 1):
        yield _checked_row(name, canon.parse_json(line), seq, schema)


def _check_script_rows(rows: Sequence[dict], learner_rows: Sequence[dict]) -> None:
    """Check paired steps and evaluator events in one persisted formation script."""
    header = rows[0]
    step_pairs = [(row["after"], row["piece_id"]) for row in rows if row["kind"] == "step"]
    learner_pairs = [(row["seq"], row["piece_id"]) for row in learner_rows]
    if not step_pairs:
        raise FormatError("an oracle script must contain at least one step")
    if step_pairs != learner_pairs:
        raise FormatError("oracle steps differ from the paired learner stream")

    latest_step = 0
    for row in rows[1:]:
        if row["kind"] == "step":
            latest_step = row["after"]
            continue
        if row["kind"] not in ("question", "reply"):
            continue
        if latest_step == 0 or row["after"] != latest_step:
            raise FormatError("script events must follow the latest observation step")
        if row["kind"] != "question":
            continue
        try:
            replay.question_forms(row["subtype"], row["slots"], row["value_domain"])
        except (KeyError, TypeError, ValueError) as error:
            raise FormatError("a script question has no supported evaluator form") from error
        if row["gold"] == vocab.HOLD_ANSWER and (
            header["script"] != "ask" or row["stage"] == "followup"
        ):
            raise FormatError("a held answer is allowed only before or after an ask reply")


def _check_rows(
    world_id: str, contents: Mapping[str, bytes], *, cue_world: BaseRef | None = None,
) -> None:
    cue_item_data = contents.get(CUE_ITEMS, b"")
    cue_route_data = contents.get(CUE_ROUTES, b"")
    if cue_world is None:
        if cue_item_data or cue_route_data:
            raise FormatError("cue rows require a cue-world reference")
        cue_items, cue_routes = [], []
    else:
        cue_items = list(_read_rows(CUE_ITEMS, cue_item_data))
        cue_routes = list(_read_rows(CUE_ROUTES, cue_route_data))
        if not cue_routes:
            raise FormatError("a cue-world reference requires routes")
        route_ids = [row["piece_id"] for row in cue_routes]
        if len(set(route_ids)) != len(route_ids):
            raise FormatError("cue route piece IDs must be unique")
        route_id_set = set(route_ids)
        for row in cue_items:
            if row["kind"] == "v-rule" and (
                row["piece_id"] != row["eval_after_piece_id"]
                or row["piece_id"] not in route_id_set
            ):
                raise FormatError("v-rule anchors must be the same listed cue route")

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

    answer_checks = []
    learner_scripts = {
        PurePosixPath(name).stem: list(_read_rows(name, data))
        for name, data in contents.items() if name.startswith("learner/scripts/")
    }
    for name, data in contents.items():
        if name == QUESTIONS or name.startswith("learner/scripts/"):
            continue
        if name.startswith("oracle/scripts/"):
            rows = list(_read_rows(name, data))
            script_id = PurePosixPath(name).stem
            if rows[0]["script_id"] != script_id:
                raise FormatError("an oracle script header ID differs from its path stem")
            learner_rows = learner_scripts[script_id]
            _check_script_rows(rows, learner_rows)
            answer_checks.extend(
                (row["gold"], row["question_id"]) for row in rows if row["kind"] == "question"
            )
        elif name == QUESTION_PAIRS:
            for row in _read_rows(name, data):
                layers = row["layers"]
                ids = [layers[key]["question_id"] for key in ("same", "other", "structure")]
                if len(set(ids)) != 3:
                    raise FormatError("a question pair must have three distinct questions")
                answer_checks.extend((row["gold"], question_id) for question_id in ids)
        elif name == CUE_ITEMS:
            for row in cue_items:
                if row["kind"] == "v-rule":
                    answer_checks.append((row["gold"], row["question_id"]))
        elif name == CUE_ROUTES:
            continue
        elif name == NAME_SPANS:
            for row in _read_rows(name, data):
                starts = [span["start"] for span in row["spans"]]
                if starts != sorted(starts) or any(span["start"] >= span["end"] for span in row["spans"]):
                    raise FormatError("name spans must be ordered and nonempty")
        elif name == NEIGHBOURS:
            for row in _read_rows(name, data):
                if row["different_cells"] > row["shared_cells"]:
                    raise FormatError("different cells cannot outnumber shared cells")
        else:
            for _ in _read_rows(name, data):
                pass
    if set(questions) != {question_id for _, question_id in answer_checks}:
        raise ContractError(LEDGER_MISMATCH, "learner question IDs and oracle references differ")
    for gold, question_id in answer_checks:
        if gold == vocab.HOLD_ANSWER:
            continue
        forms = {gold}
        outcome = vocab.OUTCOMES.get(gold)
        if outcome is not None:
            forms.add(outcome)
        values = "|".join(re.escape(value) for value in forms)
        if re.search(rf"\b(?:{values})\b", questions[question_id], re.IGNORECASE):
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
    _check_rows(base.world_id, contents, cue_world=cue_world)
    folder.mkdir(parents=True)
    for name, data in sorted(contents.items()):
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    (folder / _MANIFEST).write_bytes(canon.json_bytes(record) + b"\n")
    return manifest


def _read_extension_snapshot(
    folder, *, base: BaseRef, allowed_files: Iterable[str],
) -> tuple[ExtensionManifest, dict[str, bytes]]:
    """Read a verified extension manifest and the exact bytes it authenticates."""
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
    _check_rows(base.world_id, contents, cue_world=manifest.cue_world)
    return manifest, contents


def read_extension(folder, *, base: BaseRef, allowed_files: Iterable[str]) -> ExtensionManifest:
    """Read the extension with its independently verified base reference."""
    manifest, _ = _read_extension_snapshot(folder, base=base, allowed_files=allowed_files)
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

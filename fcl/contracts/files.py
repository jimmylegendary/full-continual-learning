"""시험 정보와 과제의 파일 형식(docs/22 C1)과 세계 폴더의 검사.

세계 하나가 폴더 하나다. `learner/`는 runtime이 읽고, `oracle/`은 evaluator만 읽는다.

| 경로 | 내용 |
|---|---|
| learner/stream.obs.jsonl, learner/stream.doc.jsonl | 조각 열: session, seq, piece_id, text |
| learner/questions.gen.jsonl | item_id, question |
| learner/questions.choice.jsonl | item_id, question, options(5개, 마지막은 not stated) |
| learner/cuts.json | {렌더링: {칸: {pieces, item_ids}}} |
| oracle/world.json | 잠재 구조, 원자 문장 목록 |
| oracle/pieces.jsonl | 조각마다의 표지 |
| oracle/items.jsonl | 문항 레코드 전체 |
| oracle/oracle_ctx/<item_id>.json | {item_id, 렌더링: {min, conflict}} |
| oracle/audit.json | 감사 결과(안쪽 형식은 생성기가 정한다) |
| world_manifest.json | 생성기 판, seed, 분할, 매개변수, 파일별 sha256, 세계 hash |
| token_counts.<tokenizer id>.json | 기반별 token 수. 없어도 되고 세계 hash에 들지 않는다 |

`split_materials.json`은 세계 폴더가 아니라 분할 하나의 재료를 담는 파일이다.

읽기와 쓰기 함수는 모두 형식을 검사하고 어긋나면 FormatError를 낸다. 같은 내용을 쓰면
bytes가 같다(키 정렬, UTF-8, 줄 끝 `\\n`). 목록의 순서는 쓰는 쪽이 준 그대로다.

파일을 만드는 순서: learner와 oracle의 파일을 모두 쓴 뒤 `write_world_manifest`가 hash를
계산해 적는다. 그 밖의 파일을 더할 수 있고(세계 hash에 든다) `learner/`에는 못 더한다.
runtime이 읽는 폴더에 검사하지 않은 파일이 있으면 정답이 샐 수 있기 때문이다.
"""

from __future__ import annotations

import os
import re
import stat
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from fcl.contracts import vocab
from fcl.contracts.canon import (
    check_record,
    closed_object,
    compile_schema,
    hash_obj,
    json_bytes,
    nullable,
    parse_json,
    pattern,
    sha256_file,
)
from fcl.contracts.errors import ContractError, FormatError
from fcl.contracts.seal import derive_sealed_seed

STREAM_FILES = {name: f"learner/stream.{name}.jsonl" for name in vocab.RENDERINGS}
QUESTION_FILES = {mode: f"learner/questions.{mode}.jsonl" for mode in ("gen", "choice")}
CUTS_FILE = "learner/cuts.json"
WORLD_FILE = "oracle/world.json"
PIECES_FILE = "oracle/pieces.jsonl"
ITEMS_FILE = "oracle/items.jsonl"
ORACLE_CTX_DIR = "oracle/oracle_ctx"
AUDIT_FILE = "oracle/audit.json"
WORLD_MANIFEST_NAME = "world_manifest.json"
SPLIT_MATERIALS_NAME = "split_materials.json"

WORLD_MANIFEST_SCHEMA_VERSION = "fcl.world-manifest/v0"
TOKEN_COUNTS_SCHEMA_VERSION = "fcl.token-counts/v0"
SPLIT_MATERIALS_SCHEMA_VERSION = "fcl.split-materials/v0"

_LEARNER_FILES = (*STREAM_FILES.values(), *QUESTION_FILES.values(), CUTS_FILE)
_REQUIRED_FILES = (
    *_LEARNER_FILES, WORLD_FILE, PIECES_FILE, ITEMS_FILE, AUDIT_FILE, WORLD_MANIFEST_NAME,
)

# --- schema의 부품 --------------------------------------------------------------

# 점과 `/`가 없어 파일 이름으로도 쓸 수 있다.
_ID = pattern(vocab.ITEM_ID_PATTERN)
_SHA256 = pattern(vocab.SHA256_PATTERN)
_NAME = pattern(r"[A-Za-z]{1,64}")
_TEXT = {"type": "string", "minLength": 1}
_BOOL = {"type": "boolean"}
_COUNT = {"type": "integer", "minimum": 0}
_SEED = {"type": "integer", "minimum": 0, "maximum": 2**64 - 1}
# 점은 숫자 사이(버전)에만 온다. run manifest의 generator_version이 받는 꼴과 같다.
_VERSIONED = r"[A-Za-z0-9](?:[A-Za-z0-9_-]|(?<=[0-9])\.(?=[0-9])){0,95}"
_VERSIONED_NAME = pattern(_VERSIONED)


def _enum(values: Iterable[str]) -> dict:
    return {"enum": list(values)}


def _unique(items: dict, **limits: int) -> dict:
    return {"type": "array", "items": items, "uniqueItems": True, **limits}


_IDS = _unique(_ID)

# --- learner --------------------------------------------------------------------

_PIECE = compile_schema(
    closed_object(
        {
            "session": _ID,
            "seq": {"type": "integer", "minimum": 1},
            "piece_id": _ID,
            "text": _TEXT,
        }
    )
)
_OPTIONS = _unique(_TEXT, minItems=vocab.OPTION_COUNT, maxItems=vocab.OPTION_COUNT)
_QUESTION = {
    "gen": compile_schema(closed_object({"item_id": _ID, "question": _TEXT})),
    "choice": compile_schema(
        closed_object({"item_id": _ID, "question": _TEXT, "options": _OPTIONS})
    ),
}
_CUTS = compile_schema(
    closed_object(
        {
            rendering: closed_object(
                {
                    tier: closed_object(
                        {"pieces": {"type": "integer", "minimum": 1}, "item_ids": _IDS}
                    )
                    for tier in vocab.TIERS
                }
            )
            for rendering in vocab.RENDERINGS
        }
    )
)


@dataclass(frozen=True)
class Piece:
    """learner가 보는 조각. `seq`는 세션 안의 순번이고 1부터 하나씩 는다."""

    session: str
    seq: int
    piece_id: str
    text: str

    @classmethod
    def from_record(cls, record: Mapping) -> Piece:
        check_record(record, _PIECE, "piece")
        return cls(**record)

    def to_record(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class Question:
    """learner가 보는 문항. 생성 모드에서는 `options`가 None이다."""

    item_id: str
    question: str
    options: tuple[str, ...] | None = None

    @classmethod
    def from_record(cls, record: Mapping, mode: str) -> Question:
        check_record(record, _QUESTION[mode], f"question ({mode})")
        if mode == "gen":
            return cls(record["item_id"], record["question"])
        if record["options"][-1] != vocab.HOLD_ANSWER:
            raise FormatError(f"question: the last option must be '{vocab.HOLD_ANSWER}'")
        return cls(record["item_id"], record["question"], tuple(record["options"]))

    def to_record(self) -> dict:
        record: dict[str, Any] = {"item_id": self.item_id, "question": self.question}
        if self.options is not None:
            record["options"] = list(self.options)
        return record


def question_request_sha256(question: Question, mode: str) -> str:
    """읽기 방식과 문항의 정규 JSON hash. 선택지가 없으면 null이고, 있으면 받은 순서 그대로다."""
    return hash_obj({
        "item_id": question.item_id,
        "question": question.question,
        "options": question.options,
        "mode": mode,
    })


# --- oracle: 세계의 잠재 구조 -----------------------------------------------------

_SLOT_SCHEMAS = {
    "person": _NAME,
    "place": _NAME,
    "thing": _NAME,
    "verb": _NAME,
    "role": _enum(vocab.ROLES),
    "outcome": _enum(vocab.OUTCOMES),
    "color": _enum(vocab.COLORS),
    "site": _enum(vocab.SITES),
    "flag": _BOOL,
    "revise-mode": _enum(vocab.REVISE_MODES),
    "value-domain": _enum(vocab.VALUE_DOMAINS),
    "value": _TEXT,
    "alias": _TEXT,
}
_STATEMENT = {
    name: compile_schema(
        closed_object(
            {
                "stmt": _ID,
                "kind": {"const": name},
                "context": {"type": "null"} if not kind.slots else _ID,
                "day": nullable(_COUNT),
                "slots": closed_object(
                    {
                        slot: nullable(_SLOT_SCHEMAS[spec.type])
                        if spec.nullable
                        else _SLOT_SCHEMAS[spec.type]
                        for slot, spec in kind.slots.items()
                    }
                ),
            }
        )
    )
    for name, kind in vocab.STATEMENT_KINDS.items()
}
_PERSON_NAME = compile_schema(_NAME)
# ANTI의 about(옛 값의 값 영역) → 채워야 하는 slot. 나머지는 null이다.
_ANTI_SLOTS = {
    "role": {"person"},
    "color": {"person"},
    "person": {"person"},
    "outcome": {"role", "verb"},
}

_CONTEXT = {
    # 처음 상태의 규칙표. 투입에 나오지 않는 구멍 칸은 hidden이고 결과를 모르면 null이다.
    "F1": {
        "table": {
            "type": "array",
            "minItems": 1,
            "items": closed_object(
                {
                    "role": _enum(vocab.ROLES),
                    "verb": _NAME,
                    "outcome": nullable(_enum(vocab.OUTCOMES)),
                    "hidden": _BOOL,
                }
            ),
        }
    },
    # 처음 상태의 보고선. head는 superior가 null이다.
    "F2": {
        "members": {
            "type": "array",
            "minItems": 1,
            "items": closed_object(
                {
                    "person": _NAME,
                    "superior": nullable(_NAME),
                    "own_color": nullable(_enum(vocab.COLORS)),
                }
            ),
        }
    },
}
_NAME_KINDS = ("person", "place", "thing", "verb")
_WORLD = compile_schema(
    closed_object(
        {
            "world_id": _ID,
            "contexts": {
                "type": "array",
                "minItems": 1,
                "items": {
                    "oneOf": [
                        closed_object(
                            {
                                "context": _ID,
                                "family": {"const": family},
                                "place": _NAME,
                                "schema": _ID,
                                **latent,
                            }
                        )
                        for family, latent in _CONTEXT.items()
                    ]
                },
            },
            "statements": {"type": "array", "minItems": 1, "items": {"type": "object"}},
        }
    )
)


def _find_duplicates(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    return sorted({value for value in values if value in seen or seen.add(value)})


def check_statement(record: Mapping) -> None:
    """원자 문장 하나 {stmt, kind, context, day, slots}가 `STATEMENT_KINDS`와 맞는지 본다."""
    kind = record.get("kind") if isinstance(record, Mapping) else None
    if not isinstance(kind, str) or kind not in _STATEMENT:
        raise FormatError("statement: unknown kind")
    check_record(record, _STATEMENT[kind], f"statement {kind}")
    slots = record["slots"]
    if kind == "REV-OWN" and slots["old_color"] is None and slots["new_color"] is None:
        raise FormatError("statement REV-OWN: old_color and new_color are both null")
    if kind == "ANTI":
        filled = {name for name in ("person", "role", "verb") if slots[name] is not None}
        if filled != _ANTI_SLOTS[slots["about"]]:
            raise FormatError("statement ANTI: the filled slots do not match 'about'")
        _check_value(slots["about"], slots["old_value"], "statement ANTI: old_value")
        if slots["about"] == "person":
            check_record(slots["old_value"], _PERSON_NAME, "statement ANTI: old_value")


def check_world(record: Mapping) -> None:
    check_record(record, _WORLD, "world")
    families = {context["context"]: context["family"] for context in record["contexts"]}
    if len(families) != len(record["contexts"]):
        raise FormatError("world: a context id is used twice")
    for statement in record["statements"]:
        check_statement(statement)
        context = statement["context"]
        if context is None:
            continue
        if context not in families:
            raise FormatError(f"world: statement {statement['stmt']} has an unknown context")
        if families[context] not in vocab.STATEMENT_KINDS[statement["kind"]].families:
            raise FormatError(f"world: statement {statement['stmt']} is of another family")
    if duplicates := _find_duplicates(item["stmt"] for item in record["statements"]):
        raise FormatError(f"world: statement ids are used twice: {duplicates}")


def world_names(world: Mapping) -> dict[str, tuple[str, ...]]:
    """투입에 나오는 이름을 종류(person, place, thing, verb)마다 모은다.

    사람 이름 영역의 채점이 쓰는 「그 세계의 사람 이름 전체」(docs/18 §3.5)가 person이다.
    질문에만 나오는 새 개체의 이름은 원자 문장에 없으므로 들지 않는다.
    """
    names: dict[str, set[str]] = {kind: set() for kind in _NAME_KINDS}
    for statement in world["statements"]:
        slots = statement["slots"]
        for slot, spec in vocab.STATEMENT_KINDS[statement["kind"]].slots.items():
            if spec.type in names and slots[slot] is not None:
                names[spec.type].add(slots[slot])
        if slots.get("about") == "person":
            names["person"].add(slots["old_value"])
    return {kind: tuple(sorted(found)) for kind, found in names.items()}


# --- oracle: 조각의 표지 -----------------------------------------------------------

_LABEL_FIELDS = {
    "context": nullable(_ID),
    "schema": nullable(_ID),
    "family": nullable(_enum(vocab.FAMILIES)),
    "stmts": _IDS,
    "schema_case": _enum(vocab.CASES),
    "context_case": _enum(vocab.CASES),
    "delta": _unique(_enum(vocab.DELTAS)),
    "boundary": _enum(vocab.BOUNDARIES),
}
_PIECE_LABEL_FIELDS = {
    "piece_id": _ID,
    **_LABEL_FIELDS,
    "session_aligned": _BOOL,
    "proper_nouns": _unique(_NAME),
    "cue_hard": _BOOL,
}
_PARAGRAPH = closed_object(
    {**_LABEL_FIELDS, "context": _ID, "schema": _ID, "family": _enum(vocab.FAMILIES)}
)
_PIECE_LABEL = {
    "obs": compile_schema(
        closed_object(
            {
                **_PIECE_LABEL_FIELDS,
                "rendering": {"const": "obs"},
                "context": _ID,
                "schema": _ID,
                "family": _enum(vocab.FAMILIES),
            }
        )
    ),
    "doc": compile_schema(
        closed_object(
            {
                **_PIECE_LABEL_FIELDS,
                "rendering": {"const": "doc"},
                "paragraphs": {"type": "array", "minItems": 1, "items": _PARAGRAPH},
            }
        )
    ),
}


def normalize_piece_label(record: Mapping) -> dict:
    """`oracle/pieces.jsonl`의 레코드를 검사하고 `cue_hard`의 기본값 false를 채운다.

    문단(`paragraphs`의 원소)은 한 context에 속한 이어진 문장들이다. 문서 조각의 칸은
    문단에서 나온다:

    - `schema_case`, `context_case`: 문단 가운데 가장 높은 표지
    - `stmts`: 문단들의 문장 id 전부(순서대로)
    - `context`, `schema`, `family`: 모든 문단이 같으면 그 값, 다르면 null
    - `boundary`: none이 아닌 첫 문단의 표지, 없으면 none

    `session_aligned`는 경계가 있고 그 조각이 세션의 첫 조각일 때 참이다. 세션은 stream에
    있으므로 이 값과 open의 자리(세계의 첫 조각에만)는 `validate_world_dir`가 본다.
    """
    record = {"cue_hard": False, **record} if isinstance(record, Mapping) else record
    rendering = record.get("rendering") if isinstance(record, dict) else None
    if not isinstance(rendering, str) or rendering not in _PIECE_LABEL:
        raise FormatError("piece label: unknown rendering")
    check_record(record, _PIECE_LABEL[rendering], f"piece label ({rendering})")
    if rendering == "doc":
        paragraphs = record["paragraphs"]
        expected: dict[str, Any] = {
            case: vocab.highest_case(paragraph[case] for paragraph in paragraphs)
            for case in ("schema_case", "context_case")
        }
        expected["stmts"] = [stmt for paragraph in paragraphs for stmt in paragraph["stmts"]]
        for field in ("context", "schema", "family"):
            values = {paragraph[field] for paragraph in paragraphs}
            expected[field] = values.pop() if len(values) == 1 else None
        expected["boundary"] = next(
            (item["boundary"] for item in paragraphs if item["boundary"] != "none"), "none"
        )
        for field, value in expected.items():
            if record[field] != value:
                raise FormatError(f"piece label (doc): {field} does not follow its paragraphs")
    return record


# --- oracle: 문항 -----------------------------------------------------------------


def cell_key(rendering: str, tier: str) -> str:
    """`valid_cells`의 원소이자 `gold_by_cell`의 키. 예: `obs/near`."""
    return f"{rendering}/{tier}"


CELLS = tuple(
    cell_key(rendering, tier) for rendering in vocab.RENDERINGS for tier in vocab.TIERS
)

_ITEM = compile_schema(
    closed_object(
        {
            "item_id": _ID,
            "world_id": _ID,
            "type": _enum(vocab.TASK_TYPES),
            "subtype": _enum(vocab.SUBTYPES),
            "family": _enum(vocab.FAMILIES),
            "value_domain": _enum(vocab.VALUE_DOMAINS),
            "question": _TEXT,
            "options": _OPTIONS,
            "gold": _TEXT,
            "option_types": {
                "type": "array",
                "items": _enum(vocab.OPTION_TYPES),
                "minItems": vocab.OPTION_COUNT,
                "maxItems": vocab.OPTION_COUNT,
            },
            "evidence_stmts": _IDS,
            "superseded_stmts": _IDS,
            "anti_stmts": _IDS,
            "hops": _COUNT,
            "gap_class": nullable(_enum(vocab.GAP_CLASSES)),
            "n_sim": nullable(_COUNT),
            "position_bin": nullable(_enum(vocab.POSITION_BINS)),
            "band": {"type": "integer", **_enum(vocab.BANDS)},
            "case_q": _enum(vocab.CASES_Q),
            "answerable": _BOOL,
            "nearest": nullable(
                closed_object(
                    {
                        "kind": _enum(vocab.NEAREST_KINDS),
                        "name": _TEXT,
                        "current_value": nullable(_TEXT),
                        "stale_values": _unique(_TEXT),
                    }
                )
            ),
            "valid_cells": _unique(_enum(CELLS), minItems=1),
            "gold_by_cell": closed_object({}, {cell: _TEXT for cell in CELLS}),
        },
        {"neutral_absent": _BOOL},
    )
)


@dataclass(frozen=True)
class Nearest:
    """되묻기 문항에서 투입 안의 가장 가까운 개체.

    `name`은 되묻기에서 이름으로 일치시킬 문자열, `current_value`는 그 개체의 물은 칸의
    지금 값(없으면 None), `stale_values`는 고쳐지기 전의 값이다. `kind`는 vocab을 본다.
    """

    kind: str
    name: str
    current_value: str | None
    stale_values: tuple[str, ...] = ()


@dataclass(frozen=True)
class ItemRecord:
    """evaluator만 읽는 문항 레코드(data-spec §5.1에 family와 value_domain을 더한 것).

    - `option_types`는 `options`와 같은 순서다. 마지막은 늘 hold이고, 답 가능한 문항에는
      gold가 하나, 되묻기 문항에는 gold가 없다(정답이 마지막 선택지다).
    - `gold`와 선택지의 결과 값은 과거형이다.
    - `gap_class`, `n_sim`, `position_bin`은 그 하위유형에 뜻이 없으면 None이다.
    - `valid_cells`에는 칸이 하나 이상 있고 `gold_by_cell`의 키는 그 칸들이다. 답 가능한
      문항에서는 모든 칸의 정답이 선택지에 있고, 되묻기 문항에서는 모두 not stated다.
    - `nearest`는 `vocab.SUBTYPES_WITH_NEAREST`에 꼭 있고 `SUBTYPES_WITHOUT_NEAREST`에 없다.
    - `neutral_absent`는 언급 횟수를 맞춘 neutral 선택지를 찾지 못했다는 표지다.
    """

    item_id: str
    world_id: str
    type: str
    subtype: str
    family: str
    value_domain: str
    question: str
    options: tuple[str, ...]
    gold: str
    option_types: tuple[str, ...]
    evidence_stmts: tuple[str, ...]
    superseded_stmts: tuple[str, ...]
    anti_stmts: tuple[str, ...]
    hops: int
    gap_class: str | None
    n_sim: int | None
    position_bin: str | None
    band: int
    case_q: str
    answerable: bool
    nearest: Nearest | None
    valid_cells: tuple[str, ...]
    gold_by_cell: Mapping[str, str]
    neutral_absent: bool = False

    @classmethod
    def from_record(cls, record: Mapping) -> ItemRecord:
        check_record(record, _ITEM, "item")
        _check_item(record)
        fields = {
            name: tuple(value) if isinstance(value, list) else value
            for name, value in record.items()
        }
        if (nearest := record["nearest"]) is not None:
            fields["nearest"] = Nearest(
                **{**nearest, "stale_values": tuple(nearest["stale_values"])}
            )
        fields["gold_by_cell"] = dict(record["gold_by_cell"])
        return cls(**fields)

    def to_record(self) -> dict:
        record = {
            name: list(value) if isinstance(value, tuple) else value
            for name, value in vars(self).items()
        }
        if self.nearest is not None:
            nearest = asdict(self.nearest)
            record["nearest"] = {**nearest, "stale_values": list(nearest["stale_values"])}
        record["gold_by_cell"] = dict(self.gold_by_cell)
        return record

    def option_types_in(self, cell: str) -> tuple[str, ...]:
        """그 칸(`cell_key`의 꼴)의 정답을 기준으로 읽은 선택지 유형.

        칸의 정답이 `gold`와 다르면(수정 앞의 칸) 그 칸의 정답이 gold다. 문항의 정답은 그
        칸에서 아직 어디에도 나오지 않은 값이므로 neutral이다.

        칸마다 정답이 다른 문항의 오답 유형은 그 칸의 정답만 바꿔 계산한다. 그래서 두 번
        고쳐지는 문항의 앞 칸에서 아직 나오지 않은 값은 가려내지 않는다. 생성 규칙(data-spec
        §5.8)은 모든 수정 문장이 든 칸에서만 문항을 유효로 하므로 그런 칸을 만들지 않는다.
        """
        if cell not in self.gold_by_cell:
            raise FormatError(f"item {self.item_id} is not valid in this cell")
        gold = self.gold_by_cell[cell]
        if gold == self.gold:
            return self.option_types
        changed = {gold: "gold", self.gold: "neutral"}
        return tuple(
            changed.get(option, kind)
            for option, kind in zip(self.options, self.option_types, strict=True)
        )


def cell_item_ids(items: Iterable[ItemRecord], rendering: str, tier: str) -> tuple[str, ...]:
    """한 칸에서 물어야 할 문항의 id 전부. 정렬돼 있고, 물을 문항이 없는 칸이면 비어 있다."""
    cell = cell_key(rendering, tier)
    if cell not in CELLS:
        raise FormatError("unknown rendering or tier")
    return tuple(sorted(item.item_id for item in items if cell in item.valid_cells))


def _check_value(domain: str, value: str, what: str) -> None:
    """닫힌 값 영역(결과, 색, 직책)의 값은 파일에 쓰는 꼴이어야 한다."""
    if domain in vocab.VALUE_FORMS and value not in vocab.VALUE_FORMS[domain].values():
        raise FormatError(f"{what} is not in the value domain '{domain}'")


def _check_item(record: Mapping) -> None:
    subtype = vocab.SUBTYPES[record["subtype"]]
    for field in ("type", "case_q", "answerable", "family", "value_domain"):
        expected = getattr(subtype, field)
        if expected is not None and record[field] != expected:
            raise FormatError(f"item: {field} does not match subtype {record['subtype']}")

    domain, options, types = record["value_domain"], record["options"], record["option_types"]
    if options[-1] != vocab.HOLD_ANSWER or types[-1] != "hold" or "hold" in types[:-1]:
        raise FormatError(f"item: only the last option is '{vocab.HOLD_ANSWER}' (type hold)")
    for option in options[:-1]:
        _check_value(domain, option, "item: an option")
    # 채점은 casefold로 견주므로 대소문자만 다른 두 선택지는 같은 답이다
    if len({option.casefold() for option in options}) != len(options):
        raise FormatError("item: two options are the same answer (letter case only)")
    golds = [option for option, kind in zip(options, types, strict=True) if kind == "gold"]
    if golds != ([record["gold"]] if subtype.answerable else []):
        raise FormatError("item: the option typed gold does not match the gold answer")

    if set(record["gold_by_cell"]) != set(record["valid_cells"]):
        raise FormatError("item: gold_by_cell and valid_cells name different cells")
    for gold in (record["gold"], *record["gold_by_cell"].values()):
        if subtype.answerable:
            _check_value(domain, gold, "item: a gold answer")
        if (gold == vocab.HOLD_ANSWER) == subtype.answerable:
            raise FormatError(f"item: '{vocab.HOLD_ANSWER}' is gold exactly for unknown items")
        if subtype.answerable and gold not in options[:-1]:  # 선택지는 서로 다르다
            raise FormatError("item: the gold answer of a cell is not among the options")
    if subtype.answerable and not record["evidence_stmts"]:
        raise FormatError("item: an answerable item needs evidence statements")

    nearest = record["nearest"]
    if nearest is None and record["subtype"] in vocab.SUBTYPES_WITH_NEAREST:
        raise FormatError(f"item: subtype {record['subtype']} needs its nearest entity")
    if nearest is not None:
        if subtype.answerable or record["subtype"] in vocab.SUBTYPES_WITHOUT_NEAREST:
            raise FormatError(f"item: subtype {record['subtype']} has no nearest entity")
        for value in (nearest["current_value"], *nearest["stale_values"]):
            if value is not None:
                _check_value(domain, value, "item: a value of nearest")


# --- oracle_ctx, audit, manifest, token 수, 분할 재료 ---------------------------------

_ORACLE_CTX = compile_schema(
    closed_object(
        {
            "item_id": _ID,
            # min = 근거만, conflict = 고쳐진 문장도 원래 순서대로. 고쳐진 문장이 없으면
            # conflict가 null이다. 근거가 없는 되묻기 문항의 min은 빈 문자열이다.
            **{
                rendering: closed_object(
                    {"min": {"type": "string"}, "conflict": nullable({"type": "string"})}
                )
                for rendering in vocab.RENDERINGS
            },
        }
    )
)
_AUDIT = compile_schema({"type": "object"})
_TOKENIZER = closed_object({"id": _VERSIONED_NAME, "sha256": _SHA256})
_WORLD_MANIFEST = compile_schema(
    closed_object(
        {
            "schema_version": {"const": WORLD_MANIFEST_SCHEMA_VERSION},
            "world_id": _ID,
            "generator_version": _VERSIONED_NAME,
            "seed": _SEED,
            "split": _enum(vocab.SPLITS),
            # sealed 세계의 seed가 어느 봉인의 몇 번째인가. 다른 분할에서는 null이다.
            "seal": nullable(closed_object({"manifest_sha256": _SHA256, "index": _SEED})),
            "parameters": {"type": "object"},
            # 칸의 경계를 정한 기준 tokenizer. 손으로 만든 세계처럼 없으면 null이다.
            "tokenizer": nullable(_TOKENIZER),
            "files": {"type": "object", "additionalProperties": _SHA256},
            "world_sha256": _SHA256,
        }
    )
)
_TOKEN_COUNTS = compile_schema(
    closed_object(
        {
            "schema_version": {"const": TOKEN_COUNTS_SCHEMA_VERSION},
            "tokenizer": _TOKENIZER,
            "pieces": {"type": "object", "additionalProperties": _COUNT},
        }
    )
)
_SPLIT_MATERIALS = compile_schema(
    closed_object(
        {
            "schema_version": {"const": SPLIT_MATERIALS_SCHEMA_VERSION},
            "split": _enum(vocab.SPLITS),
            "families": _unique(_enum(vocab.FAMILIES), minItems=1),
            "names": closed_object({kind: _unique(_NAME) for kind in _NAME_KINDS}),
            "statement_bank_sha256": _SHA256,
            "question_bank_sha256": _SHA256,
            # 양 끝을 모두 포함한다. sealed는 seed가 봉인에서 나오므로 빈 목록이다.
            "seed_ranges": {
                "type": "array",
                "items": closed_object({"name": _ID, "first": _SEED, "last": _SEED}),
            },
            # 분할 사이의 중복 검사에 쓰는, 이름을 지운 구조의 hash
            "structure_hashes": closed_object(
                {"world": _unique(_SHA256), "context": _unique(_SHA256)}
            ),
        }
    )
)


def _check_world_manifest(record: Mapping) -> None:
    check_record(record, _WORLD_MANIFEST, "world manifest")
    seal = record["seal"]
    if (record["split"] == "sealed") != (seal is not None):
        raise FormatError("world manifest: 'seal' is set exactly for the sealed split")
    if seal and record["seed"] != derive_sealed_seed(seal["manifest_sha256"], seal["index"]):
        raise FormatError("world manifest: the seed is not derived from its seal")


def _check_split_materials(record: Mapping) -> None:
    check_record(record, _SPLIT_MATERIALS, "split materials")
    if record["split"] == "train" and "F3" in record["families"]:
        raise FormatError("split materials: F3 is never in the train split")
    if record["split"] == "sealed" and record["seed_ranges"]:
        raise FormatError("split materials: the sealed split has no seed ranges")
    if any(item["first"] > item["last"] for item in record["seed_ranges"]):
        raise FormatError("split materials: a seed range ends before it starts")


# --- 읽기와 쓰기 -------------------------------------------------------------------


def _load_lines(path: Path) -> list[tuple[int, bytes]]:
    data = path.read_bytes()
    if not data:
        return []
    if not data.endswith(b"\n"):
        raise FormatError(f"{path.name}: the last line has no newline")
    # splitlines()는 글 안의 U+2028 같은 문자에서도 끊는다.
    return list(enumerate(data[:-1].split(b"\n"), start=1))


def _read_jsonl(path: str | os.PathLike, parse: Callable[[Any], Any]) -> list:
    path = Path(path)
    records = []
    for number, line in _load_lines(path):
        try:
            records.append(parse(parse_json(line)))
        except FormatError as error:
            raise FormatError(f"{path.name}:{number}: {error.message}") from None
    return records


def _write(path: str | os.PathLike, data: bytes) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _write_jsonl(path: str | os.PathLike, records: Iterable[Mapping]) -> None:
    _write(path, b"".join(json_bytes(record) + b"\n" for record in records))


def _write_json(path: str | os.PathLike, record: Mapping) -> None:
    _write(path, json_bytes(record) + b"\n")


def _read_json(path: str | os.PathLike, check: Callable[[Any], None]) -> dict:
    record = parse_json(Path(path).read_bytes())
    check(record)
    return record


def _check_unique(ids: Iterable[str], what: str) -> None:
    if duplicates := _find_duplicates(ids):
        raise FormatError(f"{what} is used twice: {duplicates}")


def _check_stream(pieces: Sequence[Piece]) -> None:
    _check_unique((piece.piece_id for piece in pieces), "piece_id")
    closed: set[str] = set()
    session, seq = None, 0
    for piece in pieces:
        if piece.session != session:
            if piece.session in closed:
                raise FormatError(f"session {piece.session} is not contiguous")
            closed.add(piece.session)
            session, seq = piece.session, 0
        seq += 1
        if piece.seq != seq:
            raise FormatError(f"session {session}: seq must count up from 1")


def read_stream(path: str | os.PathLike) -> list[Piece]:
    pieces = _read_jsonl(path, Piece.from_record)
    _check_stream(pieces)
    return pieces


def write_stream(path: str | os.PathLike, pieces: Iterable[Piece]) -> None:
    pieces = [Piece.from_record(piece.to_record()) for piece in pieces]
    _check_stream(pieces)
    _write_jsonl(path, (piece.to_record() for piece in pieces))


def read_questions(path: str | os.PathLike, mode: str) -> list[Question]:
    """`mode`는 gen 또는 choice."""
    questions = _read_jsonl(path, lambda record: Question.from_record(record, mode))
    _check_unique((question.item_id for question in questions), "item_id")
    return questions


def write_questions(path: str | os.PathLike, questions: Iterable[Question], mode: str) -> None:
    """생성 모드의 파일에는 `options`를 뺀다. 같은 목록으로 두 파일을 쓸 수 있다."""
    if mode == "gen":
        questions = [Question(question.item_id, question.question) for question in questions]
    questions = [Question.from_record(question.to_record(), mode) for question in questions]
    _check_unique((question.item_id for question in questions), "item_id")
    _write_jsonl(path, (question.to_record() for question in questions))


def _check_cuts(record: Mapping) -> None:
    check_record(record, _CUTS, "cuts")
    for rendering, tiers in record.items():
        names = list(vocab.TIERS)
        for small, large in zip(names, names[1:], strict=False):
            if tiers[small]["pieces"] > tiers[large]["pieces"] or not set(
                tiers[small]["item_ids"]
            ) <= set(tiers[large]["item_ids"]):
                raise FormatError(f"cuts: {rendering}/{large} does not contain {small}")


def read_cuts(path: str | os.PathLike) -> dict:
    return _read_json(path, _check_cuts)


def write_cuts(path: str | os.PathLike, record: Mapping) -> None:
    _check_cuts(record)
    _write_json(path, record)


def read_world(path: str | os.PathLike) -> dict:
    return _read_json(path, check_world)


def write_world(path: str | os.PathLike, record: Mapping) -> None:
    check_world(record)
    _write_json(path, record)


def read_piece_labels(path: str | os.PathLike) -> list[dict]:
    labels = _read_jsonl(path, normalize_piece_label)
    _check_unique((label["piece_id"] for label in labels), "piece_id")
    return labels


def write_piece_labels(path: str | os.PathLike, labels: Iterable[Mapping]) -> None:
    labels = [normalize_piece_label(label) for label in labels]
    _check_unique((label["piece_id"] for label in labels), "piece_id")
    _write_jsonl(path, labels)


def _check_items(items: Sequence[ItemRecord]) -> None:
    if not items:
        raise FormatError("a world needs at least one item")
    _check_unique((item.item_id for item in items), "item_id")


def read_items(path: str | os.PathLike) -> list[ItemRecord]:
    items = _read_jsonl(path, ItemRecord.from_record)
    _check_items(items)
    return items


def write_items(path: str | os.PathLike, items: Iterable[ItemRecord]) -> None:
    items = [ItemRecord.from_record(item.to_record()) for item in items]
    _check_items(items)
    _write_jsonl(path, (item.to_record() for item in items))


def oracle_ctx_file(item_id: str) -> str:
    return f"{ORACLE_CTX_DIR}/{item_id}.json"


def _check_oracle_ctx(record: Any) -> None:
    check_record(record, _ORACLE_CTX, "oracle context")


def read_oracle_ctx(path: str | os.PathLike) -> dict:
    record = _read_json(path, _check_oracle_ctx)
    if record["item_id"] != Path(path).stem:
        raise FormatError("oracle context: item_id does not match the file name")
    return record


def write_oracle_ctx(world_dir: str | os.PathLike, record: Mapping) -> None:
    """문항 하나의 근거 글을 `oracle/oracle_ctx/<item_id>.json`에 쓴다."""
    _check_oracle_ctx(record)
    _write_json(Path(world_dir) / oracle_ctx_file(record["item_id"]), record)


def _check_audit(record: Any) -> None:
    check_record(record, _AUDIT, "audit")


def read_audit(path: str | os.PathLike) -> dict:
    return _read_json(path, _check_audit)


def write_audit(path: str | os.PathLike, record: Mapping) -> None:
    _check_audit(record)
    _write_json(path, record)


def token_counts_file(tokenizer_id: str) -> str:
    """식별자는 파일 이름에 들어간다. 모델 id의 `/`는 `--`로 바꿔 준다."""
    if re.fullmatch(_VERSIONED, tokenizer_id) is None:
        raise FormatError("the tokenizer id cannot be part of a file name")
    return f"token_counts.{tokenizer_id}.json"


def _check_token_counts(record: Any) -> None:
    check_record(record, _TOKEN_COUNTS, "token counts")


def read_token_counts(path: str | os.PathLike) -> dict:
    record = _read_json(path, _check_token_counts)
    if Path(path).name != token_counts_file(record["tokenizer"]["id"]):
        raise FormatError("token counts: the tokenizer id does not match the file name")
    return record


def write_token_counts(
    world_dir: str | os.PathLike,
    *,
    tokenizer_id: str,
    tokenizer_sha256: str,
    pieces: Mapping[str, int],
) -> None:
    """`pieces`는 두 렌더링의 모든 조각에 대한 {piece_id: token 수}다."""
    record = {
        "schema_version": TOKEN_COUNTS_SCHEMA_VERSION,
        "tokenizer": {"id": tokenizer_id, "sha256": tokenizer_sha256},
        "pieces": dict(pieces),
    }
    _check_token_counts(record)
    _write_json(Path(world_dir) / token_counts_file(tokenizer_id), record)


def read_split_materials(path: str | os.PathLike) -> dict:
    return _read_json(path, _check_split_materials)


def write_split_materials(path: str | os.PathLike, record: Mapping) -> None:
    _check_split_materials(record)
    _write_json(path, record)


# --- 세계 hash와 manifest -------------------------------------------------------------


def _is_token_counts(relative: str) -> bool:
    return "/" not in relative and re.fullmatch(r"token_counts\..*\.json", relative) is not None


def _list_files(root: Path) -> tuple[dict[str, Path], list[str]]:
    """(폴더 기준 상대 경로 → 일반 파일, 링크나 특수 파일의 상대 경로)."""

    def fail(error: OSError) -> None:
        raise error

    files, irregular = {}, []
    for folder, folders, names in os.walk(root, onerror=fail):
        for name in (*folders, *names):
            path = Path(folder, name)
            relative = path.relative_to(root).as_posix()
            mode = path.lstat().st_mode
            if stat.S_ISREG(mode):
                files[relative] = path
            elif not stat.S_ISDIR(mode):
                irregular.append(relative)
    return files, sorted(irregular)


def _hash_files(files: Mapping[str, Path]) -> dict[str, str]:
    return {
        relative: sha256_file(path)
        for relative, path in files.items()
        if relative != WORLD_MANIFEST_NAME and not _is_token_counts(relative)
    }


def _hash_entries(hashes: Mapping[str, str]) -> str:
    return hash_obj([[relative, hashes[relative]] for relative in sorted(hashes)])


def file_hashes(world_dir: str | os.PathLike) -> dict[str, str]:
    """세계 hash에 드는 파일의 {상대 경로: sha256}. 링크나 특수 파일이 있으면 거부한다."""
    files, irregular = _list_files(Path(world_dir))
    if irregular:
        raise FormatError(f"the world folder holds links or special files: {irregular}")
    return _hash_files(files)


def world_hash(path: str | os.PathLike) -> str:
    """세계 폴더의 hash.

    폴더 바로 아래의 `world_manifest.json`과 `token_counts.*.json`을 뺀 모든 파일의
    [상대 경로(`/` 구분), sha256]을 경로 문자열 순으로 늘어놓은 목록의 정규 JSON의 sha256.
    """
    return _hash_entries(file_hashes(path))


def read_world_manifest(world_dir: str | os.PathLike) -> dict:
    return _read_json(Path(world_dir) / WORLD_MANIFEST_NAME, _check_world_manifest)


def write_world_manifest(
    world_dir: str | os.PathLike,
    *,
    world_id: str,
    generator_version: str,
    seed: int,
    split: str,
    parameters: Mapping,
    tokenizer: Mapping | None,
    seal: Mapping | None = None,
) -> str:
    """파일별 sha256과 세계 hash를 계산해 manifest를 쓰고 세계 hash를 돌려준다.

    다른 파일을 모두 쓴 뒤에 부른다. 만든 시각은 어디에도 넣지 않는다: 같은 seed는 같은
    hash여야 한다.
    """
    hashes = file_hashes(world_dir)
    record = {
        "schema_version": WORLD_MANIFEST_SCHEMA_VERSION,
        "world_id": world_id,
        "generator_version": generator_version,
        "seed": seed,
        "split": split,
        "seal": None if seal is None else dict(seal),
        "parameters": dict(parameters),
        "tokenizer": None if tokenizer is None else dict(tokenizer),
        "files": hashes,
        "world_sha256": _hash_entries(hashes),
    }
    _check_world_manifest(record)
    _write_json(Path(world_dir) / WORLD_MANIFEST_NAME, record)
    return record["world_sha256"]


# --- 세계 폴더의 검사 -----------------------------------------------------------------


@dataclass(frozen=True)
class Violation:
    """`code`는 다음 가운데 하나다.

    - missing-file: 있어야 할 파일이 없다
    - unknown-file: 링크·특수 파일이거나, learner 폴더에 정해지지 않은 파일이 있다
    - schema: 파일의 형식이나 한 파일 안의 규칙(겹치는 id, 칸의 포함 관계, 문항이 없음)을
      어겼다
    - id: 파일 사이의 id나 내용의 짝이 맞지 않는다
    - file-hash, world-hash: 적힌 hash와 실제가 다르다
    """

    code: str
    path: str
    detail: str


def _find_label_faults(pieces: Sequence[Piece], labels: Sequence[Mapping]) -> list[str]:
    """한 렌더링의 조각과 그 표지(같은 순서)에서 다시 계산되는 표지가 틀린 곳."""
    faults = []
    for index, (piece, label) in enumerate(zip(pieces, labels, strict=True)):
        # open은 세계의 첫 조각(문서면 그 첫 문단)에만, 그리고 거기에는 꼭 있다
        parts = label.get("paragraphs", [label])
        opens = [part["boundary"] == "open" for part in parts]
        if opens != [index == 0 and number == 0 for number in range(len(parts))]:
            faults.append(f"{piece.piece_id}: 'open' marks exactly the first piece of the world")
        if label["session_aligned"] != (label["boundary"] != "none" and piece.seq == 1):
            faults.append(f"{piece.piece_id}: session_aligned does not follow the sessions")
    return faults


def validate_world_dir(path: str | os.PathLike) -> list[Violation]:
    """세계 폴더를 검사해 위반을 모두 모은다. 위반이 없으면 빈 목록이다.

    정답 폴더도 읽으므로 runtime에서 부르지 않는다. 형식이 깨진 파일은 그 위반만 내고
    짝 맞추기에서 뺀다(고친 뒤 다시 돌린다). 근거가 정답을 정하는지, 칸 안에 근거가 다
    들어 있는지 같은 내용 검사는 생성기의 감사가 한다.

    문항이 쓰는 이름은 세계와 글자 그대로 견준다(id 위반).

    - 값 영역이 person인 문항의 선택지(보류 선택지 제외. 답 가능 문항의 칸별 정답도 그
      안에 있다)는 `world_names(world)["person"]`에 있어야 한다.
    - `nearest.name`은 `vocab.NEAREST_NAME_KINDS`가 그 `kind`에 허용하는 종류의 이름이어야
      한다. 실제로 가장 가까운 후보인지는 생성기의 감사가 본다.
    """
    root = Path(path)
    if not root.is_dir():
        return [Violation("missing-file", ".", "the world folder does not exist")]
    files, irregular = _list_files(root)
    violations = [Violation("unknown-file", name, "not a regular file") for name in irregular]
    violations += [
        Violation("missing-file", name, "required file is missing")
        for name in _REQUIRED_FILES
        if name not in files
    ]
    violations += [
        Violation("unknown-file", name, "the learner folder has a closed file list")
        for name in sorted(files)
        if name.startswith("learner/") and name not in _LEARNER_FILES
    ]

    def load(name: str, read: Callable[[Path], Any]) -> Any:
        """읽은 내용. 파일이 없거나 형식이 깨졌으면 None."""
        if name not in files:
            return None
        try:
            return read(files[name])
        except ContractError as error:
            violations.append(Violation("schema", name, error.message))
            return None

    def mismatch(name: str, detail: str) -> None:
        violations.append(Violation("id", name, detail))

    streams = {key: load(name, read_stream) for key, name in STREAM_FILES.items()}
    questions = {
        mode: load(name, lambda file, mode=mode: read_questions(file, mode))
        for mode, name in QUESTION_FILES.items()
    }
    cuts = load(CUTS_FILE, read_cuts)
    world = load(WORLD_FILE, read_world)
    labels = load(PIECES_FILE, read_piece_labels)
    items = load(ITEMS_FILE, read_items)
    load(AUDIT_FILE, read_audit)
    manifest = load(WORLD_MANIFEST_NAME, lambda _: read_world_manifest(root))
    token_counts = {
        name: load(name, read_token_counts) for name in sorted(files) if _is_token_counts(name)
    }
    oracle_ctx = {name for name in files if name.startswith(f"{ORACLE_CTX_DIR}/")}
    for name in sorted(oracle_ctx):
        load(name, read_oracle_ctx)

    # 조각: 두 렌더링의 id가 겹치지 않고, 표지와 한 줄씩 짝이 맞는다
    stream_ids = {
        key: [piece.piece_id for piece in pieces]
        for key, pieces in streams.items()
        if pieces is not None
    }
    if len(stream_ids) == len(streams):
        for piece_id in _find_duplicates(sum(stream_ids.values(), [])):
            mismatch(STREAM_FILES["doc"], f"piece_id {piece_id} is also in the other stream")
    for key, ids in stream_ids.items():
        if labels is not None:
            own = [label for label in labels if label["rendering"] == key]
            if ids != [label["piece_id"] for label in own]:
                mismatch(PIECES_FILE, f"the {key} labels do not follow the {key} stream")
            else:
                for detail in _find_label_faults(streams[key], own):
                    mismatch(PIECES_FILE, detail)
        if cuts is not None and cuts[key][list(vocab.TIERS)[-1]]["pieces"] > len(ids):
            mismatch(CUTS_FILE, f"{key}: a tier has more pieces than the stream")
    for name, counts in token_counts.items():
        if counts is not None and len(stream_ids) == len(streams):
            if set(counts["pieces"]) != set(sum(stream_ids.values(), [])):
                mismatch(name, "the counted pieces are not the pieces of the streams")

    # 문항: 두 모드의 질문, 칸, 문항 레코드, 근거 글이 같은 문항을 말한다
    gen, choice = questions["gen"], questions["choice"]
    if gen is not None and choice is not None:
        if gen != [Question(question.item_id, question.question) for question in choice]:
            mismatch(QUESTION_FILES["choice"], "the questions differ from the gen file")
    known = next(
        (
            {entry.item_id for entry in source}
            for source in (gen, choice, items)
            if source is not None
        ),
        None,
    )
    if cuts is not None and known is not None:
        for key, tiers in cuts.items():
            for tier, cell in tiers.items():
                for item_id in sorted(set(cell["item_ids"]) - known):
                    mismatch(CUTS_FILE, f"{key}/{tier}: there is no item {item_id}")
    if items is not None:
        asked = [Question(item.item_id, item.question, item.options) for item in items]
        if choice is not None and asked != choice:
            mismatch(ITEMS_FILE, "the items differ from the choice questions")
        if choice is None and gen is not None:
            if gen != [Question(item.item_id, item.question) for item in items]:
                mismatch(ITEMS_FILE, "the items differ from the gen questions")
        if cuts is not None:
            for item in items:
                cells = {
                    cell_key(key, tier)
                    for key, tiers in cuts.items()
                    for tier, cell in tiers.items()
                    if item.item_id in cell["item_ids"]
                }
                if set(item.valid_cells) != cells:
                    mismatch(ITEMS_FILE, f"{item.item_id}: valid_cells differs from the cuts")
        expected_ctx = {oracle_ctx_file(item.item_id) for item in items}
        for name in sorted(expected_ctx - oracle_ctx):
            violations.append(Violation("missing-file", name, "the item has no oracle context"))
        for name in sorted(oracle_ctx - expected_ctx):
            mismatch(name, "there is no such item")

    # 세계: 문장과 context의 id, 세계 id
    if world is not None:
        statements = {statement["stmt"] for statement in world["statements"]}
        contexts = {context["context"]: context for context in world["contexts"]}
        for label in labels or ():
            piece_id = label["piece_id"]
            if unknown := sorted(set(label["stmts"]) - statements):
                mismatch(PIECES_FILE, f"{piece_id}: unknown statements {unknown}")
            for part in label.get("paragraphs", [label]):
                context = contexts.get(part["context"])
                if context is None:
                    mismatch(PIECES_FILE, f"{piece_id}: unknown context {part['context']}")
                elif any(part[field] != context[field] for field in ("schema", "family")):
                    mismatch(PIECES_FILE, f"{piece_id}: schema or family differs from its context")
        names = world_names(world)
        for item in items or ():
            used = {*item.evidence_stmts, *item.superseded_stmts, *item.anti_stmts}
            if unknown := sorted(used - statements):
                mismatch(ITEMS_FILE, f"{item.item_id}: unknown statements {unknown}")
            # 칸별 정답이 선택지 안에 있음은 문항 레코드의 검사가 이미 본다
            if item.value_domain == "person" and set(item.options[:-1]) - set(names["person"]):
                mismatch(ITEMS_FILE, f"{item.item_id}: an option is not a person of the world")
            if nearest := item.nearest:
                kinds = vocab.NEAREST_NAME_KINDS[nearest.kind]
                if not any(nearest.name in names[kind] for kind in kinds):
                    mismatch(
                        ITEMS_FILE,
                        f"{item.item_id}: nearest.name is not a {'/'.join(kinds)} of the world",
                    )
    if manifest is not None:
        world_ids = {item.world_id for item in items or ()}
        if world is not None:
            world_ids.add(world["world_id"])
        if world_ids - {manifest["world_id"]}:
            mismatch(WORLD_MANIFEST_NAME, "world_id differs between the files")

        hashes = _hash_files(files)
        for name in sorted(set(hashes) | set(manifest["files"])):
            if hashes.get(name) != manifest["files"].get(name):
                violations.append(
                    Violation("file-hash", name, "the file and its recorded sha256 differ")
                )
        if _hash_entries(hashes) != manifest["world_sha256"]:
            violations.append(
                Violation("world-hash", WORLD_MANIFEST_NAME, "the world hash differs")
            )
    return violations

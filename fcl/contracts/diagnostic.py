"""The closed input contract shared by the diagnostic exporter and the runtime."""

from __future__ import annotations

import os
import stat
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from fcl.contracts import vocab
from fcl.contracts.canon import (
    check_record,
    closed_object,
    compile_schema,
    json_bytes,
    nullable,
    parse_json,
    pattern,
    sha256_hex,
)
from fcl.contracts.errors import FormatError

DIAGNOSTIC_ARMS = ("oracle-ctx", "oracle-ctx+k", "oracle-ctx-fill")
K_VALUES = (4, 16, 64)
FILL_VALUES = (512, 1024, 2048, 4096, 6144, 8192)
DIAGNOSTIC_NAME = "outputs/diagnostic-input.json"
SCHEME = "oracle-evidence"
SELECTOR_VERSION = "evidence-stream/v1"
MAX_INPUT_BYTES = 64 * 1024 * 1024

_SHA = pattern(vocab.SHA256_PATTERN)
_COUNT = {"type": "integer", "minimum": 0}
_TIER = {"enum": list(vocab.TIERS)}
_K = nullable({"type": "integer", "enum": list(K_VALUES)})
_FILL = nullable({"type": "integer", "enum": list(FILL_VALUES)})
_ITEM = pattern(vocab.ITEM_ID_PATTERN)
_SPAN = closed_object({"start": _COUNT, "end": {"type": "integer", "minimum": 1}})
_SPANS = {"type": "array", "minItems": 1, "items": _SPAN}
_SELECTION = {"k": _K, "fill_tokens": _FILL}
_PART_ID = {"root_id": _SHA, "spans": _SPANS, "text_sha256": _SHA}
DIAGNOSTIC_PART_REF = closed_object({"diagnostic": closed_object(_PART_ID)})
DIAGNOSTIC_SEAL = closed_object({"sha256": _SHA, **_SELECTION})
_ISSUE = {"enum": ["too-few-distractors", "evidence-over-target", "exact-length-unavailable"]}
_INPUT = compile_schema(closed_object({
    "schema_version": {"const": "fcl.diagnostic-input/v1"},
    "selector_version": {"const": SELECTOR_VERSION},
    "world_sha256": _SHA,
    "split_id": {"enum": ["train", "dev", "sealed"]},
    "seal_manifest_sha256": nullable(_SHA),
    "world_seed": _COUNT,
    "rendering": {"enum": list(vocab.RENDERINGS)},
    "arm": {"enum": list(DIAGNOSTIC_ARMS)},
    "harness_seed": {"type": "integer"},
    "tokenizer_sha256": _SHA,
    **_SELECTION,
    "cells": {
        "type": "array", "minItems": 1,
        "items": closed_object({
            "tier": _TIER, "pieces": _COUNT, "status": {"enum": ["ready", "NOT RUN"]},
            "rows": {
                "type": "array", "minItems": 1,
                "items": closed_object({
                    "item_id": _ITEM, "context_tokens": _COUNT,
                    "parts": {"type": "array", "items": closed_object({
                        **_PART_ID, "text": {"type": "string", "minLength": 1},
                    })},
                    "reason": nullable(_ISSUE),
                }),
            },
        }),
    },
}))


def check_selection(arm: str, k: int | None, fill_tokens: int | None) -> None:
    if not (
        (arm == DIAGNOSTIC_ARMS[0] and k is None and fill_tokens is None)
        or (arm == DIAGNOSTIC_ARMS[1] and type(k) is int and k in K_VALUES and fill_tokens is None)
        or (arm == DIAGNOSTIC_ARMS[2] and k is None and type(fill_tokens) is int and fill_tokens in FILL_VALUES)
    ):
        raise FormatError("diagnostic input: the arm and k or fill_tokens do not agree")


@dataclass(frozen=True)
class DiagnosticPart:
    root_id: str
    spans: tuple[tuple[int, int], ...]
    text: str
    text_sha256: str

    @classmethod
    def from_record(cls, record: Mapping) -> DiagnosticPart:
        spans = tuple((span["start"], span["end"]) for span in record["spans"])
        previous = -1
        for start, end in spans:
            if start <= previous or end <= start:
                raise FormatError("diagnostic input: source ranges are not ordered and disjoint")
            previous = end
        text = record["text"]
        if "oracle/" in text.lower() or "oracle\\" in text.lower():
            raise FormatError("diagnostic input: an oracle path appears in the context")
        encoded = text.encode()
        if sum(b - a for a, b in spans) != len(encoded) or sha256_hex(encoded) != record["text_sha256"]:
            raise FormatError("diagnostic input: source ranges or text hash differ")
        return cls(record["root_id"], spans, text, record["text_sha256"])

    @classmethod
    def slice(cls, root_id: str, source: str, spans: tuple[tuple[int, int], ...]) -> DiagnosticPart:
        source_bytes = source.encode()
        selected = b"".join(source_bytes[start:end] for start, end in spans)
        return cls(root_id, spans, selected.decode(), sha256_hex(selected))

    def reference(self) -> dict:
        return {"diagnostic": {
            "root_id": self.root_id,
            "spans": [{"start": start, "end": end} for start, end in self.spans],
            "text_sha256": self.text_sha256,
        }}

    def to_record(self) -> dict:
        return {**self.reference()["diagnostic"], "text": self.text}

    def matches(self, source: str) -> bool:
        data = source.encode()
        if self.spans[-1][1] > len(data):
            return False
        try:
            text = "".join(data[start:end].decode() for start, end in self.spans)
        except UnicodeError:
            return False
        return text == self.text


@dataclass(frozen=True)
class DiagnosticRow:
    item_id: str
    context_tokens: int
    parts: tuple[DiagnosticPart, ...]
    reason: str | None

    def live_parts(self, sources: Mapping[str, str]) -> tuple[DiagnosticPart, ...]:
        if self.reason is not None:
            raise FormatError(f"diagnostic input: NOT RUN ({self.reason})")
        if any(
            part.root_id not in sources or not part.matches(sources[part.root_id])
            for part in self.parts
        ):
            raise FormatError("diagnostic input: a selected source is no longer live or has changed")
        return self.parts


@dataclass(frozen=True)
class DiagnosticCell:
    tier: str
    pieces: int
    status: str
    rows: Mapping[str, DiagnosticRow]


@dataclass(frozen=True)
class DiagnosticInput:
    world_sha256: str
    split_id: str
    seal_manifest_sha256: str | None
    world_seed: int
    rendering: str
    arm: str
    harness_seed: int
    tokenizer_sha256: str
    k: int | None
    fill_tokens: int | None
    cells: Mapping[str, DiagnosticCell]
    data: bytes
    sha256: str

    @property
    def seal(self) -> dict:
        return {"sha256": self.sha256, "k": self.k, "fill_tokens": self.fill_tokens}

    def row(self, tier: str, item_id: str) -> DiagnosticRow:
        if tier not in self.cells or item_id not in self.cells[tier].rows:
            raise FormatError("diagnostic input: no row for this tier and question")
        if self.cells[tier].status != "ready":
            raise FormatError(f"diagnostic input: NOT RUN for tier {tier}")
        return self.cells[tier].rows[item_id]


def diagnostic_bytes(record: Mapping) -> bytes:
    """Serialize without changing integer JSON tokens into strings."""
    return json_bytes(record) + b"\n"


def decode_input(data: bytes, expected_sha256: str) -> DiagnosticInput:
    digest = sha256_hex(data)
    if digest != expected_sha256:
        raise FormatError("diagnostic input: SHA-256 differs")
    record = parse_json(data)
    check_record(record, _INPUT, "diagnostic input")
    if diagnostic_bytes(record) != data:
        raise FormatError("diagnostic input: the JSON bytes are not canonical")
    check_selection(record["arm"], record["k"], record["fill_tokens"])
    if (record["split_id"] == "sealed") != (record["seal_manifest_sha256"] is not None):
        raise FormatError("diagnostic input: the split and seal do not agree")
    cells = {}
    for cell in record.pop("cells"):
        rows = {}
        for row in cell["rows"]:
            parts = tuple(DiagnosticPart.from_record(part) for part in row["parts"])
            if len({part.root_id for part in parts}) != len(parts):
                raise FormatError("diagnostic input: repeated source in a row")
            item = DiagnosticRow(row["item_id"], row["context_tokens"], parts, row["reason"])
            if item.item_id in rows:
                raise FormatError("diagnostic input: repeated item in a tier")
            if item.reason is None and record["fill_tokens"] not in (None, item.context_tokens):
                raise FormatError("diagnostic input: the filled context has another length")
            rows[item.item_id] = item
        status = "NOT RUN" if any(row.reason is not None for row in rows.values()) else "ready"
        if cell["status"] != status or cell["tier"] in cells:
            raise FormatError("diagnostic input: inconsistent tier status or duplicate tier")
        cells[cell["tier"]] = DiagnosticCell(
            cell["tier"], cell["pieces"], status, MappingProxyType(rows)
        )
    if tuple(cells) != tuple(tier for tier in vocab.TIERS if tier in cells):
        raise FormatError("diagnostic input: tiers are out of order")
    counts = [cell.pieces for cell in cells.values()]
    if counts != sorted(counts):
        raise FormatError("diagnostic input: tier sizes must be cumulative")
    del record["schema_version"], record["selector_version"]
    return DiagnosticInput(**record, cells=MappingProxyType(cells), data=data, sha256=digest)


def checked_path(path: str | os.PathLike, *, outside: Sequence[Path] = ()) -> Path:
    """Reject oracle paths, links, and diagnostic transport inside supplied folders."""
    path = Path(path).absolute()
    if "oracle" in path.parts or ".." in path.parts:
        raise FormatError("diagnostic input: an unsafe path")
    if any(path.is_relative_to(folder.absolute()) for folder in outside):
        raise FormatError("diagnostic input: the transport file must be outside session folders")
    for component in (*reversed(path.parents), path):
        try:
            mode = component.lstat().st_mode
        except FileNotFoundError:
            continue
        expected = stat.S_ISREG if component == path else stat.S_ISDIR
        if not expected(mode):
            raise FormatError("diagnostic input: a link or non-regular path component")
    return path


def read_input(path: str | os.PathLike, expected_sha256: str) -> DiagnosticInput:
    path = checked_path(path)
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_INPUT_BYTES:
                raise FormatError("diagnostic input: invalid file type or size")
            data = stream.read(MAX_INPUT_BYTES + 1)
    except OSError as error:
        raise FormatError(f"diagnostic input: file cannot be read ({type(error).__name__})") from None
    if len(data) != info.st_size:
        raise FormatError("diagnostic input: the file size changed")
    return decode_input(data, expected_sha256)

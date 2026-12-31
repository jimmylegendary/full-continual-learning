"""First name mentions in observation text, indexed by Python characters."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from fcl.bench.data.assemble import World
from fcl.contracts import files
from fcl.contracts.errors import FormatError

RULE = "name-span-1"
_NAME = re.compile(r"\b[A-Za-z]+\b")


@dataclass(frozen=True)
class NameSpanRow:
    piece_id: str
    spans: list[dict]
    thing_count: int

    def record(self) -> dict:
        return {"piece_id": self.piece_id, "spans": self.spans}


def name_spans(world: World) -> Iterator[NameSpanRow]:
    world_names = files.world_names(world.record)
    kinds = {
        name: kind for kind in ("place", "person", "thing") for name in world_names[kind]
    }
    aliases = {
        s["slots"]["alias"] for s in world.record["statements"] if s["kind"] == "ALIAS"
    }
    alias_patterns = [re.compile(rf"(?<!\w){re.escape(name)}(?!\w)") for name in sorted(aliases)]
    for piece in world.pieces["obs"]:
        text = piece.text
        first = {}
        for match in _NAME.finditer(text):
            name = match.group()
            if name in kinds:
                first.setdefault(name, match.span())
        piece_id = piece.piece.piece_id
        if list(first) != piece.label["proper_nouns"]:
            raise FormatError(f"{piece_id}: name mentions differ from proper_nouns")
        spans = [
            {"kind": kinds[name], "start": start, "end": end}
            for name, (start, end) in first.items() if kinds[name] != "thing"
        ]
        for pattern in alias_patterns:
            if match := pattern.search(text):
                spans.append({"kind": "alias", "start": match.start(), "end": match.end()})
        spans.sort(key=lambda span: span["start"])
        yield NameSpanRow(piece_id, spans, sum(kinds[name] == "thing" for name in first))

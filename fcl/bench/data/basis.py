"""문항의 바탕(`oracle/item_basis.jsonl`): 문항을 다시 풀 수 있는 질문과, 렌더링마다 필요한 문장.

뒤의 점검이 이 파일만으로 유효한 칸과 정답을 다시 계산한다. 줄 수와 순서가 문항 파일
(`oracle/items.jsonl`)과 같고 줄 하나가 문항 하나다.

    {"item_id": ..., "query": {"subtype": ..., "slots": {...}, "value_domain": ...},
     "needs": {"obs": [문장 id, ...], "doc": [문장 id, ...]}}

- `query`는 `replay.answer`와 `replay.nearest`가 받는 인자다.
- `needs`는 그 문장들이 모두 든 칸에서만 문항이 유효한 문장의 목록이다. 답 가능한 문항은 그
  렌더링의 근거 문장 전부와 revise의 수정 문장 전부다. 되묻기 문항은 기댈 자리다: 질문이 부르는
  아는 개체와 context가 처음 나오는 문장, nearest가 있으면 그 지금 값을 정하는 문장(수정 포함).
  기댈 자리가 없으면 비어 있고 모든 칸에서 유효하다.

정답을 드러내는 파일이라 `oracle/` 아래에만 두고, 계약의 세계 hash에 든다.
"""

from __future__ import annotations

import os
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from fcl.bench.data.replay import question_forms
from fcl.contracts import files, vocab
from fcl.contracts.canon import check_record, closed_object, compile_schema, json_bytes, parse_json
from fcl.contracts.errors import FormatError

ITEM_BASIS_FILE = "oracle/item_basis.jsonl"

_TEXT = {"type": "string", "minLength": 1}
_IDS = {"type": "array", "items": _TEXT, "uniqueItems": True}
_LINE = compile_schema(
    closed_object(
        {
            "item_id": _TEXT,
            "query": closed_object(
                {
                    "subtype": {"enum": list(vocab.SUBTYPES)},
                    "slots": {"type": "object", "additionalProperties": _TEXT},
                    "value_domain": {"enum": list(vocab.VALUE_DOMAINS)},
                }
            ),
            "needs": closed_object({rendering: _IDS for rendering in vocab.RENDERINGS}),
        }
    )
)


@dataclass(frozen=True)
class ItemBasis:
    item_id: str
    subtype: str
    slots: Mapping[str, str]
    value_domain: str
    needs: Mapping[str, tuple[str, ...]]  # 렌더링 → 문장 id들(투입 순서)

    @property
    def query(self) -> dict:
        """`replay.answer(state=..., **query)`에 그대로 넣는 인자."""
        return {
            "subtype": self.subtype, "slots": dict(self.slots), "value_domain": self.value_domain,
        }  # fmt: skip

    def to_record(self) -> dict:
        needs = {rendering: list(stmts) for rendering, stmts in self.needs.items()}
        return {"item_id": self.item_id, "query": self.query, "needs": needs}

    @classmethod
    def from_record(cls, record: Mapping) -> ItemBasis:
        check_record(record, _LINE, "item basis")
        query = record["query"]
        try:
            question_forms(query["subtype"], query["slots"], query["value_domain"])
        except ValueError as error:
            raise FormatError(f"item basis: {error}") from None
        needs = {rendering: tuple(stmts) for rendering, stmts in record["needs"].items()}
        return cls(record["item_id"], **{**query, "slots": dict(query["slots"])}, needs=needs)


def _check_ids(found: Sequence[str], expected: Sequence[str]) -> None:
    if repeated := sorted({item for item in found if found.count(item) > 1}):
        raise FormatError(f"item basis: item_id is used twice: {repeated}")
    if unknown := sorted(set(found) - set(expected)):
        raise FormatError(f"item basis: these items are not in the item file: {unknown}")
    if list(found) != list(expected):
        raise FormatError("item basis: the lines do not follow the item file")


def _item_ids(world_dir: str | os.PathLike) -> list[str]:
    return [item.item_id for item in files.read_items(Path(world_dir) / files.ITEMS_FILE)]


def write_item_basis(world_dir: str | os.PathLike, records: Sequence[ItemBasis]) -> None:
    """문항 파일을 먼저 쓴 세계 폴더에 쓴다."""
    records = [ItemBasis.from_record(record.to_record()) for record in records]
    _check_ids([record.item_id for record in records], _item_ids(world_dir))
    lines = [json_bytes(record.to_record()) + b"\n" for record in records]
    (Path(world_dir) / ITEM_BASIS_FILE).write_bytes(b"".join(lines))


def read_item_basis(world_dir: str | os.PathLike) -> list[ItemBasis]:
    data = (Path(world_dir) / ITEM_BASIS_FILE).read_bytes()
    if not data.endswith(b"\n"):
        raise FormatError("item basis: the last line has no newline")
    records = [ItemBasis.from_record(parse_json(line)) for line in data[:-1].split(b"\n")]
    _check_ids([record.item_id for record in records], _item_ids(world_dir))
    return records


def cells_holding(
    needs: Collection[str], pieces: Sequence[Collection[str]], cuts: Mapping[str, int]
) -> tuple[str, ...]:
    """문장이 모두 든 칸의 이름. `pieces`는 한 렌더링의 조각마다의 문장 id들(투입 순서),
    `cuts`는 {칸: 조각 수}다. 문장이 어느 조각에도 없으면 ValueError다.
    """
    first: dict[str, int] = {}
    for index, inside in enumerate(pieces):
        for stmt in inside:
            first.setdefault(stmt, index)
    if lost := sorted(set(needs) - first.keys()):
        raise ValueError(f"no piece holds the statements {lost}")
    last = max((first[stmt] for stmt in needs), default=-1)
    return tuple(tier for tier, count in cuts.items() if last < count)

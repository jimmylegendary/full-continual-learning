"""세계와 문항: dev의 처음 seed들로 세계를 만들고, 세계마다 정한 규칙으로 문항을 고른다.

관측 렌더링(obs)의 in 칸만 쓴다. 한 벌을 두 모델이 같이 쓴다. 한 종류라도 문항이 모자라면 다른 종류나 다른
칸으로 채우지 않고 멈춘다.
"""

from __future__ import annotations

import shutil
from collections.abc import Mapping, Sequence
from functools import cached_property
from pathlib import Path

from experiments.p0.spike.records import WORLDS_DIR, WORLDS_FILE, read_json, write_json
from fcl.bench.data import replay, writer
from fcl.bench.data.basis import ItemBasis, read_item_basis
from fcl.bench.data.splits import first_seeds, load_split
from fcl.bench.data.tokens import TokenCounter
from fcl.contracts import files, vocab
from fcl.contracts.files import ItemRecord, Piece, Question

SPLIT, RENDERING, TIER = "dev", "obs", "in"
WORLDS_SCHEMA = "fcl.spike-worlds/v0"
TYPES = vocab.ANSWERABLE_TYPES


class MaterialError(Exception):
    """세계나 문항을 마련하지 못했다. 글에 세계와 모자란 것이 있다."""


class DocMismatch(MaterialError):
    """문서 렌더링의 유효 칸이 없거나 그 정답이 관측 in 칸의 정답과 다르다."""


def world_count(small: bool) -> int:
    return 2 if small else 10


def items_per_type(small: bool) -> int:
    return 1 if small else 5


def world_seeds(small: bool) -> tuple[int, ...]:
    return first_seeds(SPLIT, world_count(small))


def choose_items(items: Sequence[ItemRecord], per_type: int, seed: int) -> dict[str, list[str]]:
    """종류 → 그 칸의 차례에서 앞의 `per_type`개."""
    by_id = {item.item_id: item for item in items}
    in_cell = files.cell_item_ids(items, RENDERING, TIER)
    chosen = {
        kind: [item_id for item_id in in_cell if by_id[item_id].type == kind][:per_type]
        for kind in TYPES
    }
    if short := {kind: len(ids) for kind, ids in chosen.items() if len(ids) < per_type}:
        lacks = ", ".join(f"{kind} {count}/{per_type}" for kind, count in short.items())
        raise MaterialError(f"world {seed}: not enough items in {RENDERING}/{TIER}: {lacks}")
    return chosen


def smallest_tier(item: ItemRecord, rendering: str, seed: int) -> str:
    """그 렌더링에서 문항이 유효한 가장 작은 칸. 없으면 DocMismatch다."""
    for tier in vocab.TIERS:
        if files.cell_key(rendering, tier) in item.valid_cells:
            return tier
    raise DocMismatch(f"world {seed}, item {item.item_id}: no valid {rendering} cell")


def check_doc_items(
    items: Sequence[ItemRecord], chosen: Mapping[str, Sequence[str]], seed: int
) -> dict[str, str]:
    """고른 문항마다 유효한 가장 작은 문서 칸을 찾고, 그 정답이 obs/in과 같은지 본다."""
    by_id = {item.item_id: item for item in items}
    obs_cell = files.cell_key(RENDERING, TIER)
    doc_tiers: dict[str, str] = {}
    for kind in TYPES:
        for item_id in chosen[kind]:
            item = by_id[item_id]
            tier = smallest_tier(item, "doc", seed)
            doc_cell = files.cell_key("doc", tier)
            obs_gold = item.gold_by_cell[obs_cell]
            doc_gold = item.gold_by_cell[doc_cell]
            if doc_gold != obs_gold:
                raise DocMismatch(
                    f"world {seed}, item {item_id}: gold in {doc_cell} ({doc_gold}) "
                    f"differs from {obs_cell} ({obs_gold})"
                )
            doc_tiers[item_id] = tier
    return doc_tiers


def prepare(tokenizer_dir: Path, out: Path, small: bool) -> bool:
    """세계를 `worlds/<seed>/`에 만들고 worlds.json을 쓴다. 마련했는가를 돌려준다.

    문서 칸의 대조가 어긋나면 만든 세계를 지우고 DocMismatch를 그대로 올린다. 그 밖의 실패는
    worlds.json에 까닭만 남기고 만든 세계는 지운다(같은 seed로 다시 만들어진다).
    """
    rows, seed = [], None
    try:
        counter, materials = TokenCounter(tokenizer_dir), load_split(SPLIT)
        for seed in world_seeds(small):
            folder = out / WORLDS_DIR / str(seed)
            digest = writer.generate(materials, seed, counter, folder)
            items = files.read_items(folder / files.ITEMS_FILE)
            chosen = choose_items(items, items_per_type(small), seed)
            check_doc_items(items, chosen, seed)
            rows.append({"seed": seed, "world_hash": digest, "item_ids": chosen})
        reason = None
    except DocMismatch:
        shutil.rmtree(out / WORLDS_DIR, ignore_errors=True)
        raise
    except Exception as error:  # 까닭을 결과에 남기고 모델을 올리지 않는다
        text = str(error) if isinstance(error, MaterialError) else f"world {seed}: {error}"
        reason = {"kind": "exception", "name": type(error).__name__, "text": text}
        rows = []
        shutil.rmtree(out / WORLDS_DIR, ignore_errors=True)
    write_json(
        out / WORLDS_FILE,
        {
            "schema_version": WORLDS_SCHEMA,
            "split": SPLIT,
            "rendering": RENDERING,
            "tier": TIER,
            "reason": reason,
            "worlds": rows,
        },
    )
    return reason is None


class World:
    """자식이 읽는 세계 하나. 만들 때의 hash와 다르면 열지 않는다."""

    def __init__(self, folder: Path, row: Mapping):
        self.folder, self.seed, self.world_hash = folder, row["seed"], row["world_hash"]
        self.item_ids: Mapping[str, Sequence[str]] = row["item_ids"]
        if files.world_hash(folder) != self.world_hash:
            raise MaterialError(f"world {self.seed}: the files are not the ones that were made")

    def chosen(self, *, first_only: bool = False) -> list[ItemRecord]:
        """고른 문항. 종류의 차례대로다."""
        return [
            self.items[item_id]
            for kind in TYPES
            for item_id in (self.item_ids[kind][:1] if first_only else self.item_ids[kind])
        ]

    @cached_property
    def items(self) -> dict[str, ItemRecord]:
        """세계의 문항 전부(고르지 않은 것도)."""
        found = files.read_items(self.folder / files.ITEMS_FILE)
        return {item.item_id: item for item in found}

    @cached_property
    def _questions(self) -> dict[str, dict[str, Question]]:
        return {
            kind: {q.item_id: q for q in files.read_questions(self.folder / name, kind)}
            for kind, name in files.QUESTION_FILES.items()
        }

    def question(self, item_id: str, mode: str) -> Question:
        """그 읽기 방식의 문항. gen의 것에는 선택지가 없다."""
        return self._questions["gen" if mode == "gen" else "choice"][item_id]

    @cached_property
    def _record(self) -> dict:
        return files.read_world(self.folder / files.WORLD_FILE)

    @cached_property
    def person_names(self) -> tuple[str, ...]:
        return files.world_names(self._record)["person"]

    @cached_property
    def stream(self) -> list[Piece]:
        """obs 조각 전체(넣는 차례)."""
        return files.read_stream(self.folder / files.STREAM_FILES[RENDERING])

    @cached_property
    def pieces(self) -> list[Piece]:
        """in 칸의 조각."""
        cuts = files.read_cuts(self.folder / files.CUTS_FILE)
        return self.stream[: cuts[RENDERING][TIER]["pieces"]]

    @cached_property
    def stmts(self) -> dict[str, tuple[str, ...]]:
        """obs 조각 id → 그 조각에 든 문장 id."""
        labels = files.read_piece_labels(self.folder / files.PIECES_FILE)
        return {
            label["piece_id"]: tuple(label["stmts"])
            for label in labels
            if label["rendering"] == RENDERING
        }

    @cached_property
    def _basis(self) -> dict[str, ItemBasis]:
        return {basis.item_id: basis for basis in read_item_basis(self.folder)}

    @cached_property
    def _statements(self) -> dict[str, Mapping]:
        return {statement["stmt"]: statement for statement in self._record["statements"]}

    def answer_from(self, item_id: str, stmts: Sequence[str]) -> str | None:
        """그 문장들만 알 때의 답. 정해지지 않으면 None이고, 모순되면 ReplayError다."""
        state = replay.WorldState.replay((self._statements[stmt] for stmt in stmts), partial=True)
        basis = self._basis[item_id]
        return replay.resolve(basis.subtype, basis.slots, state, basis.value_domain).value

    def tier_for(self, item_id: str, rendering: str = RENDERING) -> str:
        """그 렌더링에서 문항을 채점할 칸. obs는 in, doc는 유효한 가장 작은 문서 칸이다."""
        if rendering == RENDERING:
            return TIER
        return smallest_tier(self.items[item_id], rendering, self.seed)

    def evidence(self, item_id: str, rendering: str = RENDERING) -> tuple[str, str | None]:
        """근거 글 둘: (근거만, 고쳐진 옛 문장까지). 뒤의 것은 없으면 None이다."""
        record = files.read_oracle_ctx(self.folder / files.oracle_ctx_file(item_id))[rendering]
        return record["min"], record["conflict"]


def read_worlds(out: Path) -> list[World]:
    rows = read_json(out / WORLDS_FILE)["worlds"]
    return [World(out / WORLDS_DIR / str(row["seed"]), row) for row in rows]

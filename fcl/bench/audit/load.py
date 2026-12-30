"""감사가 읽는 세계: 문장, 조각과 그 표지, 칸, 문항. 상태는 칸마다 다시 재생한다.

생성기가 계산해 적은 값(`needs`, 유효한 칸, 정답, `oracle/audit.json`)은 견줄 값으로만 쓴다. 이
패키지는 생성기의 계획과 배치 모듈(planner, timeline, assemble, cuts)을 부르지 않는다.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from fcl.bench.data.basis import ItemBasis
from fcl.bench.data.replay import WorldState
from fcl.contracts import files, seal, vocab
from fcl.contracts.errors import FormatError, SealError

EXAMPLE_VERSIONS = "hand-"  # 손으로 만든 예시 세계의 생성기 판은 이렇게 시작한다


def is_example(manifest: Mapping) -> bool:
    """손으로 만든 예시 세계인가. 생성기 판만 본다(세계의 이름이나 폴더의 이름은 보지 않는다)."""
    return manifest["generator_version"].startswith(EXAMPLE_VERSIONS)


def check_seal(manifest: Mapping, verified: seal.Seal | None) -> None:
    """sealed 세계는 확인한 봉인의 것일 때만 연다."""
    if manifest["split"] != "sealed":
        return
    if verified is None:
        raise SealError("a sealed world is opened only with a seal file and its expected hash")
    seal.check_world_seal(manifest, verified)


@dataclass(frozen=True)
class Stream:
    """한 렌더링의 투입. `inside[i]`는 조각 i에 실린 문장 id들이다."""

    rendering: str
    pieces: tuple[files.Piece, ...]
    labels: tuple[Mapping, ...]
    counts: Mapping[str, int]  # 칸 → 조각 수(작은 칸부터)
    statements: Mapping[str, Mapping]  # 이 렌더링에 실린 문장(처음 나온 순서)
    states: Mapping[str, WorldState]  # 칸 → 그 칸까지의 상태

    @property
    def inside(self) -> list[tuple[str, ...]]:
        return [tuple(label["stmts"]) for label in self.labels]

    @cached_property
    def first(self) -> dict[str, int]:
        """문장 → 처음 실린 조각의 순번."""
        found: dict[str, int] = {}
        for index, stmts in enumerate(self.inside):
            for stmt in stmts:
                found.setdefault(stmt, index)
        return found

    @property
    def final(self) -> WorldState:
        return list(self.states.values())[-1]

    def ordered(self, stmts) -> tuple[str, ...]:
        """문장 id들을 처음 나온 순서로."""
        order = list(self.statements)
        return tuple(sorted(set(stmts), key=order.index))

    def tiers_holding(self, stmts) -> tuple[str, ...]:
        """문장이 모두 든 칸."""
        last = max((self.first[stmt] for stmt in stmts), default=-1)
        return tuple(tier for tier, count in self.counts.items() if last < count)


def _stream(root: Path, rendering: str, statements, labels, cuts) -> Stream:
    pieces = tuple(files.read_stream(root / files.STREAM_FILES[rendering]))
    mine = tuple(label for label in labels if label["rendering"] == rendering)
    if [piece.piece_id for piece in pieces] != [label["piece_id"] for label in mine]:
        raise FormatError(f"the {rendering} labels do not follow the pieces")
    counts = {
        tier: cuts[rendering][tier]["pieces"] for tier in vocab.TIERS if tier in cuts[rendering]
    }
    last = max(counts.values())
    shown = {stmt: statements[stmt] for label in mine[:last] for stmt in label["stmts"]}
    states = {
        tier: WorldState.replay(
            statements[stmt] for label in mine[:count] for stmt in label["stmts"]
        )
        for tier, count in counts.items()
    }
    return Stream(rendering, pieces, mine, counts, shown, states)


@dataclass(frozen=True)
class AuditWorld:
    """세계 폴더 하나. `basis`는 {문항 id: 바탕}이고 읽지 못했으면 None이다.

    `questions`(선택형)와 `cuts`는 learner의 파일 그대로다.
    """

    root: Path
    manifest: Mapping
    world: Mapping
    items: tuple[files.ItemRecord, ...]
    streams: Mapping[str, Stream]
    questions: tuple[files.Question, ...]
    cuts: Mapping[str, Mapping[str, Mapping]]
    basis: Mapping[str, ItemBasis] | None = None

    @property
    def example(self) -> bool:
        return is_example(self.manifest)

    @cached_property
    def names(self) -> dict[str, tuple[str, ...]]:
        return files.world_names(self.world)

    @cached_property
    def statements(self) -> dict[str, Mapping]:
        return {statement["stmt"]: statement for statement in self.world["statements"]}

    def values(self, domain: str) -> tuple[str, ...]:
        """값 영역의 값 전부."""
        if domain == "person":
            return self.names["person"]
        return tuple(dict.fromkeys(vocab.VALUE_FORMS[domain].values()))


def load_world(root: str | os.PathLike, basis: Mapping[str, ItemBasis] | None = None) -> AuditWorld:
    """계약의 검사를 지난 세계 폴더를 읽는다."""
    root = Path(root)
    world = files.read_world(root / files.WORLD_FILE)
    statements = {statement["stmt"]: statement for statement in world["statements"]}
    labels = files.read_piece_labels(root / files.PIECES_FILE)
    cuts = files.read_cuts(root / files.CUTS_FILE)
    return AuditWorld(
        root=root,
        manifest=files.read_world_manifest(root),
        world=world,
        items=tuple(files.read_items(root / files.ITEMS_FILE)),
        streams={
            rendering: _stream(root, rendering, statements, labels, cuts)
            for rendering in vocab.RENDERINGS
        },
        questions=tuple(files.read_questions(root / files.QUESTION_FILES["choice"], "choice")),
        cuts=cuts,
        basis=basis,
    )

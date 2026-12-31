"""종료 gate의 ⑦에 쓰는 세계의 사본: 철회할 조각을 고르고, 그 조각만 없는 세계 폴더를 만든다.

정답 폴더를 읽으므로 runtime에 넘기는 것은 learner 폴더의 stream 파일과 문항 파일뿐이다. 관측 렌더링의
in 칸만 다룬다.
"""

from __future__ import annotations

import dataclasses
import os
import shutil
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from fcl.contracts import files, vocab
from fcl.contracts.canon import root_id
from fcl.contracts.files import ItemRecord, Piece

RENDERING, TIER = "obs", "in"


@dataclass(frozen=True)
class Chosen:
    """철회할 조각. `grounded`는 그 조각의 문장에 기대는 답 가능한 문항이다."""

    piece_id: str
    root_id: str
    position: int  # 그 칸에서의 순번. 1부터
    first_in_session: bool
    grounded: tuple[str, ...]


class World:
    """gate가 읽는 세계의 관측 렌더링, in 칸."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.stream = files.read_stream(folder / files.STREAM_FILES[RENDERING])
        self.cuts = files.read_cuts(folder / files.CUTS_FILE)
        cell = self.cuts[RENDERING][TIER]
        self.pieces: Sequence[Piece] = self.stream[: cell["pieces"]]
        self.item_ids = frozenset(cell["item_ids"])
        found = files.read_items(folder / files.ITEMS_FILE)
        self.items: Sequence[ItemRecord] = [item for item in found if item.item_id in self.item_ids]
        labels = files.read_piece_labels(folder / files.PIECES_FILE)
        self.stmts: Mapping[str, frozenset] = {
            label["piece_id"]: frozenset(label["stmts"])
            for label in labels
            if label["rendering"] == RENDERING
        }

    def roots(self) -> list[str]:
        return [root_id(piece.piece_id, piece.text) for piece in self.pieces]

    def grounded(self, piece_id: str) -> tuple[str, ...]:
        """그 조각의 문장을 근거나 고쳐지기 전의 사실로 쓰는 답 가능한 문항."""
        own = self.stmts[piece_id]
        return tuple(
            item.item_id for item in self.items
            if item.answerable and own & {*item.evidence_stmts, *item.superseded_stmts}
        )  # fmt: skip

    def choose(self) -> Chosen:
        """철회할 조각을 정한 규칙으로 고른다. 같은 세계면 늘 같은 조각이다.

        1. 답 가능한 core 문항(band 0) 하나 이상의 근거 문장이 그 조각에 있다.
        2. 그 조각의 문장이 다른 조각에 없고, 글이 다른 조각의 글에 들어 있거나 그것을 품지 않는다.
        3. 뒤에 조각이 남는 세션의 첫 조각을 먼저 본다: 빼면 다른 조각이 그 세션의 첫 조각이 된다.
        4. 그 가운데 투입 순서가 가장 앞선 것이다.
        """
        evidence = {
            stmt for item in self.items if item.answerable and item.band == 0
            for stmt in item.evidence_stmts
        }  # fmt: skip
        times = Counter(stmt for piece in self.pieces for stmt in self.stmts[piece.piece_id])
        members = Counter(piece.session for piece in self.pieces)
        found = []
        for position, piece in enumerate(self.pieces, start=1):
            own = self.stmts[piece.piece_id]
            alone = all(times[stmt] == 1 for stmt in own) and not any(
                piece.text in other.text or other.text in piece.text
                for other in self.pieces if other is not piece
            )  # fmt: skip
            if own & evidence and alone:
                first = piece.seq == 1 and members[piece.session] > 1
                found.append((not first, position, piece))
        if not found:
            raise ValueError("no piece of this world can be retracted by the rule")
        later, position, piece = min(found, key=lambda row: row[:2])
        return Chosen(
            piece.piece_id, root_id(piece.piece_id, piece.text), position, not later,
            self.grounded(piece.piece_id),
        )  # fmt: skip


def write_questions(world: World, target: Path) -> int:
    """in 칸의 문항만 든 문항 파일. 세계 없는 세션은 파일의 문항을 모두 묻는다."""
    questions = files.read_questions(world.folder / files.QUESTION_FILES["gen"], "gen")
    chosen = [question for question in questions if question.item_id in world.item_ids]
    files.write_questions(target, chosen, "gen")
    return len(chosen)


def write_without(world: World, piece_id: str, target: Path) -> str:
    """`piece_id`만 없는 세계 폴더를 쓰고 그 hash를 돌려준다.

    `fcl experience add --session-file`은 온전한 세계 폴더의 stream 파일만 받는다. 그래서 stream 하나가
    아니라 폴더를 만든다. 빠진 조각의 세션은 순번을 다시 매기고, 칸의 조각 수와 조각의 표지를 맞춘다.
    문항과 정답은 그대로 두므로 이 세계로는 채점하지 않는다.
    """
    kept = [piece for piece in world.stream if piece.piece_id != piece_id]
    if len(kept) != len(world.stream) - 1:
        raise ValueError("the piece is not in the stream exactly once")
    place = next(i for i, piece in enumerate(world.stream) if piece.piece_id == piece_id)
    shutil.copytree(world.folder, target)
    for name in os.listdir(target):
        if name.startswith("token_counts."):
            os.unlink(target / name)

    numbers: Counter = Counter()
    pieces = []
    for piece in kept:
        numbers[piece.session] += 1
        pieces.append(dataclasses.replace(piece, seq=numbers[piece.session]))
    files.write_stream(target / files.STREAM_FILES[RENDERING], pieces)

    cuts = {rendering: dict(cells) for rendering, cells in world.cuts.items()}
    for tier in vocab.TIERS:
        cell = cuts[RENDERING][tier]
        cuts[RENDERING][tier] = {**cell, "pieces": cell["pieces"] - (place < cell["pieces"])}
    files.write_cuts(target / files.CUTS_FILE, cuts)

    seq = {piece.piece_id: piece.seq for piece in pieces}
    labels = []
    for label in files.read_piece_labels(target / files.PIECES_FILE):
        if label["rendering"] != RENDERING:
            labels.append(label)
        elif label["piece_id"] != piece_id:
            if label["piece_id"] == pieces[0].piece_id:
                label = {**label, "boundary": "open"}
            aligned = label["boundary"] != "none" and seq[label["piece_id"]] == 1
            labels.append({**label, "session_aligned": aligned})
    files.write_piece_labels(target / files.PIECES_FILE, labels)

    about = files.read_world_manifest(world.folder)
    return files.write_world_manifest(
        target,
        **{name: about[name] for name in
           ("world_id", "generator_version", "seed", "split", "parameters", "tokenizer", "seal")},
    )  # fmt: skip

"""최소 근거 글(`oracle/oracle_ctx/<문항>.json`의 min)을 다시 만들어 글자로 견준다.

근거 문장은 감사가 스스로 정한 것(`grounds.Grounds.evidence`)이다. 관측은 근거가 든 조각의 글을 투입
순서로 잇는다. 문서는 그 조각의 제목과 날짜, 근거 문장의 줄, 그 줄이 든 절의 제목만 남긴다. 근거가 없는
문항의 글은 비어 있다.

문서의 줄이 어느 문장의 것인지는 적혀 있지 않다. 그 분할의 틀 모음으로 문장마다 될 수 있는 글을 모두
만들어 정한다. 정하지 못한 줄이 근거일 수 있으면 `NoOwner`이고, 부르는 쪽이 그 문항을 어긋난 것으로 센다.

한계: 고쳐진 문장까지 실은 글(conflict)은 견주지 않는다.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence

from fcl.bench.audit.load import AuditWorld, Stream
from fcl.bench.data.banks import bank
from fcl.bench.data.identify import evidence_pieces
from fcl.bench.data.render import render_statement, statement_shape

_SUBHEADING = re.compile(r"([A-Za-z]+) (?:hall|house)\.")  # 두 장소의 소식을 가르는 줄


class NoOwner(ValueError):
    """문서의 줄이 어느 문장의 것인지 정할 수 없다."""


def _owners(lines: Sequence[str], texts: Mapping[str, Collection[str]]) -> list[set[str]]:
    """줄마다 임자일 수 있는 문장. 임자가 하나로 정해진 줄의 문장은 다른 줄에서 뺀다."""
    owners = [{stmt for stmt, forms in texts.items() if line in forms} for line in lines]
    settled: set[int] = set()
    while alone := [i for i, own in enumerate(owners) if len(own) == 1 and i not in settled]:
        settled.add(alone[0])
        for index, own in enumerate(owners):
            if index != alone[0]:
                own -= owners[alone[0]]
    return owners


class Excerpts:
    """세계 하나의 문항마다 최소 근거 글을 만든다."""

    def __init__(self, world: AuditWorld):
        self.world = world
        self.bank = bank(world.manifest["split"])
        self.families = {c["context"]: c["family"] for c in world.world["contexts"]}
        self._texts: dict[str, frozenset[str]] = {}

    def _forms(self, stmt: str) -> frozenset[str]:
        """문장이 문서의 한 줄로 될 수 있는 글 전부. 날짜가 있는 문장은 날짜를 붙인 꼴도 된다."""
        if stmt not in self._texts:
            statement = self.world.statements[stmt]
            family = self.families.get(statement["context"])
            count = len(self.bank.statements[statement_shape(statement, family)])
            texts = {
                render_statement(statement, self.bank, number, family=family).text
                for number in range(count)
            }
            if statement["day"] is not None:
                texts |= {f"Day {statement['day']}: {text}" for text in texts}
            self._texts[stmt] = frozenset(texts)
        return self._texts[stmt]

    def _cut(self, text: str, inside: Sequence[str], evidence: frozenset[str]) -> str:
        """문서 하나에서 근거 문장의 줄과 그 제목만 남긴 글."""
        head, *sections = text.split("\n\n")
        blocks = [section.split("\n") for section in sections]
        # (절, 절 안의 줄 번호): 절의 제목과 장소의 제목이 아닌 줄
        places = [
            (block, number) for block, lines in enumerate(blocks)
            for number, line in enumerate(lines) if number and not self._is_subheading(line)
        ]  # fmt: skip
        lines = [blocks[block][number] for block, number in places]
        owners = _owners(lines, {stmt: self._forms(stmt) for stmt in inside})
        for line, own in zip(lines, owners, strict=True):
            if not own or (own & evidence and own - evidence):
                raise NoOwner(f"{line!r} may be of {len(own)} statements")
        kept = {place for place, own in zip(places, owners, strict=True) if own & evidence}
        if len(kept) != len(evidence):
            raise NoOwner(f"{len(evidence)} evidence statements have {len(kept)} lines")
        found = [head]
        for block, section in enumerate(blocks):
            told, waiting = [], []
            for number, line in enumerate(section):
                if (block, number) in kept:
                    told += [*waiting, line]
                    waiting = []
                elif number and self._is_subheading(line):
                    waiting = [line]
            if told:
                found.append("\n".join([section[0], *told]))
        return "\n\n".join(found)

    def _is_subheading(self, line: str) -> bool:
        match = _SUBHEADING.fullmatch(line)
        return match is not None and match[1] in self.world.names["place"]

    def minimal(self, stream: Stream, evidence: Sequence[str]) -> str:
        """근거 문장들의 최소 근거 글. 줄의 임자를 정하지 못하면 `NoOwner`다."""
        inside = [
            (label["piece_id"], stmts)
            for label, stmts in zip(stream.labels, stream.inside, strict=True)
        ]
        # 여러 문서에 되풀이되는 문장(상속 규칙)은 근거를 고를 때 정한 문서에서만 남는다
        homes = set(evidence_pieces(evidence, inside)) if evidence else set()
        texts = []
        for piece, (piece_id, stmts) in zip(stream.pieces, inside, strict=True):
            if piece_id not in homes:
                continue
            if stream.rendering == "doc":
                texts.append(self._cut(piece.text, stmts, frozenset(evidence) & set(stmts)))
            else:
                texts.append(piece.text)
        return "\n".join(texts)

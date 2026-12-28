"""글의 표면만 보고 정답을 고를 수 있는 정도(data-spec §7.3 L3)를 문항을 만들 때 미리 잰다.

선택지와 문항을 고를 때 쓴다(`assemble.py`). 두 가지를 본다.

- 함께 나온 값: 질문의 개체와 같은 조각에 나오는 선택지. 정답만 그러면 결합도 갱신도 없이 풀린다
- 가장 자주 나온 값

다 만든 세계를 재는 것은 이 모듈이 아니라 감사(`fcl.bench.audit.heuristics`)다. 감사는 이것을 부르지
않고 규칙을 따로 갖는다.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from fcl.contracts import vocab

CHANCE = 1 / (vocab.OPTION_COUNT - 1)
_FORMS = {form: value for forms in vocab.VALUE_FORMS.values() for form, value in forms.items()}


@dataclass(frozen=True)
class CellSurface:
    """한 칸에서: 질문의 개체와 함께 나온 낱말, 낱말마다 나온 횟수."""

    rendering: str
    tier: str
    beside: frozenset[str]
    counts: Mapping[str, int]

    def beside_score(self, gold: str, options: Collection[str]) -> float:
        """함께 나온 선택지에서 고르게 뽑아 맞을 확률. 그런 선택지가 없으면 우연이다.

        `options`는 정답을 뺀 선택지다. 값 영역 전체를 주면 선택지를 어떻게 골라도 남는 값이다.
        """
        tied = sum(value in self.beside for value in options if value != gold)
        if gold in self.beside:
            return 1 / (1 + tied)
        return 0.0 if tied else CHANCE

    def frequent_score(self, gold: str, options: Collection[str]) -> float:
        """가장 자주 나온 선택지를 골라 맞을 확률. 하나도 나오지 않았으면 우연이다."""
        counts = [self.counts.get(value, 0) for value in options if value != gold]
        mine, top = self.counts.get(gold, 0), max(counts, default=0)
        if mine < top:
            return 0.0
        return 1 / (1 + counts.count(mine)) if mine else CHANCE


class Surface:
    """세계 하나의 조각 글. `cells`는 렌더링 → {칸: 조각 수}다."""

    def __init__(
        self, texts: Mapping[str, Sequence[str]], cells: Mapping[str, Mapping[str, int]]
    ):
        self.words = {
            rendering: [
                [_FORMS.get(word.lower(), word) for word in re.findall(r"[A-Za-z]+", text)]
                for text in stream
            ]
            for rendering, stream in texts.items()
        }
        self.cells = {rendering: dict(tiers) for rendering, tiers in cells.items()}
        self.counts: dict[tuple[str, str], Counter[str]] = {}
        self.homes: dict[str, dict[str, list[int]]] = {}  # 렌더링 → 낱말 → 나온 조각
        for rendering, stream in self.words.items():
            homes = self.homes[rendering] = {}
            for index, piece in enumerate(stream):
                for word in set(piece):
                    homes.setdefault(word, []).append(index)
            for tier, count in self.cells[rendering].items():
                self.counts[rendering, tier] = Counter(
                    word for piece in stream[:count] for word in piece
                )

    def seen_by(
        self, entities: Collection[str], tiers: Mapping[str, Sequence[str]]
    ) -> list[CellSurface]:
        """문항이 유효한 칸(`tiers`: 렌더링 → 칸들)마다의 표면."""
        found = []
        for rendering, names in tiers.items():
            stream, homes = self.words[rendering], self.homes[rendering]
            pieces = sorted({index for name in entities for index in homes.get(name, ())})
            for tier in names:
                count = self.cells[rendering][tier]
                beside = {word for index in pieces if index < count for word in stream[index]}
                found.append(
                    CellSurface(rendering, tier, frozenset(beside), self.counts[rendering, tier])
                )
        return found



class Balance:
    """(표면 규칙, 렌더링, 칸, 과제 종류)마다 지금까지의 문항이 우연보다 더 맞힌 양의 합.

    문항 하나하나를 우연에 맞출 수는 없으므로 모집단의 평균을 우연 가까이에 둔다. 우연보다 높은 쪽을 더
    크게 친다. 낮은 쪽도 정답의 단서이므로 내버려 두지 않는다.
    """

    def __init__(self) -> None:
        self.sums: Counter[tuple[str, str, str, str]] = Counter()

    def _steps(self, task: str, cells: Sequence[CellSurface], gold: str, options):
        for cell in cells:
            where = (cell.rendering, cell.tier, task)
            if task != "recall":  # 회수는 함께 나온 값을 찾는 일이다
                yield ("beside", *where), cell.beside_score(gold, options) - CHANCE
            yield ("frequent", *where), cell.frequent_score(gold, options) - CHANCE

    def cost(self, task: str, cells: Sequence[CellSurface], gold: str, options) -> float:
        """이 선택지를 쓰면 치우침이 느는 양. 줄면 음수다."""
        return sum(
            _tilt(self.sums[key] + step) - _tilt(self.sums[key])
            for key, step in self._steps(task, cells, gold, options)
        )

    def floor(self, task: str, cells: Sequence[CellSurface], gold: str, domain) -> float:
        """값 영역(`domain`)에서 선택지를 어떻게 고르든 느는, 우연보다 높은 쪽의 치우침."""
        return sum(
            _tilt(max(0.0, self.sums[key] + max(0.0, step))) - _tilt(max(0.0, self.sums[key]))
            for key, step in self._steps(task, cells, gold, domain)
        )

    def add(self, task: str, cells: Sequence[CellSurface], gold: str, options) -> None:
        for key, step in self._steps(task, cells, gold, options):
            self.sums[key] += step


def _tilt(total: float) -> float:
    return 2 * total if total > 0 else -total / 2

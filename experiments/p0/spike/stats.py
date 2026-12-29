"""비율의 합과 구간, 표의 글. 항목마다의 표가 함께 쓴다."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from math import sqrt

Z95 = 1.959963984540054
INTERVAL_NOTE = "구간은 문항이 서로 독립이라고 본 값이다. 같은 세계의 문항은 묶여 있다"


def wilson(correct: int, scored: int) -> list[float] | None:
    """Wilson 95% 구간."""
    if not scored:
        return None
    rate, square = correct / scored, Z95 * Z95 / scored
    centre = rate + square / 2
    half = Z95 * sqrt(rate * (1 - rate) / scored + square / (4 * scored))
    return [max(0.0, (centre - half) / (1 + square)), min(1.0, (centre + half) / (1 + square))]


def pool(per_world: Sequence[tuple[int, int]]) -> dict:
    """세계마다의 (맞은 수, 채점된 수)를 두 가지로 합친다.

    합산 비율은 두 수를 세계마다 더한 것의 비율이고, 세계 평균은 세계마다의 비율의 평균이다. 채점된 수가
    0인 세계는 평균에 들지 않고 그 수를 적는다.
    """
    correct = sum(right for right, _ in per_world)
    scored = sum(total for _, total in per_world)
    rates = [right / total for right, total in per_world if total]
    return {
        "correct": correct,
        "scored": scored,
        "rate": correct / scored if scored else None,
        "wilson95": wilson(correct, scored),
        "world_mean": sum(rates) / len(rates) if rates else None,
        "worlds_in_mean": len(rates),
        "worlds_without_score": len(per_world) - len(rates),
    }


def number(value: float | None) -> str:
    return "-" if value is None else f"{value:.3f}"


def interval(value: Sequence[float] | None) -> str:
    return "-" if value is None else f"[{value[0]:.3f}, {value[1]:.3f}]"


def table(head: Sequence[str], rows: Iterable[Sequence[str]]) -> list[str]:
    def line(cells: Sequence[str]) -> str:
        return "| " + " | ".join(cells) + " |"

    return [line(head), "|" + "---|" * len(head), *map(line, rows)]

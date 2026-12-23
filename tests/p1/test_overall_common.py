"""여러 칸의 판정을 시험하는 도우미. 상태는 손으로 적은 사전이고 모델 출력이 아니다."""

from __future__ import annotations

from fractions import Fraction as F

from experiments.p1.spk1.common import codehash
from experiments.p1.spk1.judge import rules
from experiments.p1.spk1.judge.cell import Cell
from experiments.p1.spk1.judge.overall import REQUIRED_CELLS, Found

SPK1 = codehash.REPO_ROOT / "experiments/p1/spk1"
CRITERIA = (SPK1 / "criteria.md").read_text(encoding="utf-8")
README = (SPK1 / "README.md").read_text(encoding="utf-8")
PLAN = (codehash.REPO_ROOT / "docs/21-p1-melete-mvp.md").read_text(encoding="utf-8")

S, R, M, U = "성공", "반증", "중간", "판정 불가(표본)"
INVALID, NONE = "INVALID", "NOT RUN"
CALIBRATION, BASE_CTX = "판정 불가(보정 단계)", "판정 불가(base·ctx)"
BASES = ("s135", "s360")
OTHER = {"s135": "s360", "s360": "s135"}


def stage(cell: Cell) -> int:
    return REQUIRED_CELLS[cell].stage


def rank_site(k: int, base: str = "s135", site: str = "down-all-r4") -> Cell:
    return Cell(base, k, site)


def ol1(k: int, base: str = "s135", method: str = "ol1-first") -> Cell:
    return Cell(base, k, write_method=method)


def later(k: int, base: str = "s135", augmentation: str = "b", method: str = "untrained") -> Cell:
    return Cell(base, k, augmentation=augmentation, write_method=method)


def records(given=None, default=R, flags=None) -> list[Found]:
    """58칸. `given`은 칸 -> 판정이나 (판정, 되풀이의 판정), `default`는 나머지의 판정이거나 함수다."""
    given, flags, made = dict(given or {}), flags or {}, []
    for cell in REQUIRED_CELLS:
        value = given.pop(cell, None)
        if value is None:
            value = default(cell) if callable(default) else default
        judged, repeated = value if isinstance(value, tuple) else (value, NONE)
        made.append(Found(cell, judged, repeated, tuple(flags.get(cell, ()))))
    assert not given, f"not required: {given}"
    return made


def result(order: int, also=(), rho=None) -> dict:
    """`rules.judge_cell`의 결과에서 이 단위가 읽는 것. `also`는 걸린 행 아래에서 참인 순서다."""
    assert all(n > order for n in also)
    return {
        "judgement": rules.JUDGEMENTS[order],
        "order": order,
        "orders": {str(n): n == order or n in also for n in range(1, 11)},
        "flags": [],
        "estimates": {"rho_judged": rho},
    }


def first_stage(s135=(8, 8, 8), s360=(8, 8, 8)) -> dict[Cell, dict]:
    """단계 1의 여섯 칸. 값은 걸린 순서이거나 (걸린 순서, 그 아래에서 참인 순서들)."""
    made = {}
    for base, orders in (("s135", s135), ("s360", s360)):
        for k, order in zip((1, 3, 10), orders, strict=True):
            order, also = order if isinstance(order, tuple) else (order, ())
            made[Cell(base, k)] = result(order, also)
    return made


def second_stage(skip=()) -> dict[Cell, dict]:
    """단계 2의 32칸이 모두 반증인 결과. ρ_판정은 1/10이다."""
    return {
        cell: result(8, rho=F(1, 10))
        for cell in REQUIRED_CELLS
        if stage(cell) == 2 and cell.base not in skip
    }

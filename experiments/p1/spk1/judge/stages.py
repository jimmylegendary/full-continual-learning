"""단계 1 ~ 4의 시작 조건과 다음에 돌 것(criteria.md 5.2절), dev 되풀이의 대상과 바닥(5.3절).

- `plan`: 관문의 결과와 지금까지의 판정을 받아 필수 칸 58개마다 돈다, 되풀이한다, 기다림, 돌리지
  않음, 끝남 가운데 하나와 그 이유를 준다. 등록에 적히지 않은 상태가 들어오면 다음 일을 주지 않고
  「멈추고 보고」를 준다(5.5절)
- `base_ctx`: 단계 1의 칸 셋에서 base와 ctx의 답만으로 뒤 단계의 판정 불가가 정해지는가
- `ol1_method`: 단계 3·4가 쓰는 OL-1의 미분 방식
- `dev_repeats`, `dev_floor`, `dev_estimate`: SPK-1 자신의 dev 되풀이

명령줄은 필수 칸 58개의 판정이 모두 적힌 파일에서 전체 판정, 넘기는 칸, dev 되풀이의 대상을 셈해
표준 출력에 JSON으로 쓴다. 파일을 만들거나 빠진 칸을 채우지 않는다. 돌리지 않은 칸도 NOT RUN이라고
적혀 있어야 한다. 파일의 모양은 `read_records`에 있다. 종료 코드는 0이고, 파일이 틀렸으면 2다.

    python -m experiments.p1.spk1.judge.stages <파일>

문서가 비워 둔 것과 여기서 정한 것:

- base와 ctx로 정해지는 판정 불가는 그 기반의 단계 1 칸 셋을 판정 세계에서 돌아야 볼 수 있다. 그래서
  그 기반의 뒤 단계 칸은 OL-1의 칸까지 그 셋의 판정을 기다린다. 되풀이와 다른 기반은 기다리지 않는다.
  OL-1의 측정은 관문을 통과한 기반이 하나라도 있으면 아무것도 기다리지 않는다.
- 세 칸의 조건을 셈할 수 없는 칸(유효한 쌍이 0)이 있으면, 다른 칸의 조건이 모두 거짓일 때만 걸리지
  않은 것이고 아니면 멈추고 보고한다.
- 단계 3과 4는 앞 단계에서 돌아야 하는 칸의 판정, 전 층 칸의 되풀이, OL-1의 측정이 모두 끝난 뒤에
  시작 조건을 본다. 자리 변형 칸의 되풀이는 기다리지 않는다. 전 층 칸에 확인된 성공이 이미 있으면
  나머지와 상관없이 시작하지 않는다.
- 한 단계의 예비 성공 칸은 그 단계에서 돌아야 하는 칸의 판정이 모두 나온 뒤에 한 번에 되풀이한다.
- dev 되풀이의 대상에는 자리 변형의 확인된 성공 칸도 든다(5.3절은 자리를 가르지 않는다).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

from experiments.p1.spk1.common import ids
from experiments.p1.spk1.judge import eta, overall, rules, settings, stats
from experiments.p1.spk1.judge.cell import Cell
from experiments.p1.spk1.judge.overall import (
    AT_BASE_CTX,
    LAST_STAGE,
    OL1_FIRST,
    OL1_ONE,
    OL1_SECOND,
    PENDING,
    REQUIRED_CELLS,
    STEPS,
    Found,
)
from experiments.p1.spk1.judge.rules import AT_CALIBRATION, INVALID, NOT_RUN, SUCCESS
from experiments.p1.spk1.judge.tables import BASE_NAMES, REHEARSAL

RUN, REPEAT, WAIT, DONE = "돈다", "되풀이한다", "기다림", "끝남"
NEED_NOT, SKIP = "돌리지 않아도 됨", "돌리지 않음"
STOP = "멈추고 보고"

# 단계 -> 되풀이 세계의 world_seed(5.3절)
REPEAT_SEEDS = {
    1: (2003, 2004, 2005),
    2: (2006, 2007, 2008),
    3: (2009, 2010, 2011),
    4: (2012, 2013, 2014),
}
GATE_CONDITIONS = {eta.HIGH_BASE, eta.LOW_CEILING, eta.LOW_NAMED_CEILING, eta.BAD_FORMAT}


class Unwritten(ValueError):
    """등록에 적히지 않은 상태(5.5절)."""


@dataclass(frozen=True)
class Step:
    action: str
    why: str = ""


@dataclass(frozen=True)
class Plan:
    """`stop`이 있으면 나머지는 비어 있다. `steps`의 열쇠는 필수 칸이다."""

    stop: str | None = None
    steps: Mapping[Cell, Step] = field(default_factory=dict)
    measurement: Step | None = None
    records: tuple[Found, ...] = ()
    base_ctx: Mapping[str, Mapping] = field(default_factory=dict)  # 관문을 통과한 기반마다
    ol1: Mapping | None = None  # 단계 3이 시작할 수 있을 때만
    finished: bool = False

    @property
    def action(self) -> str | None:
        return None if self.stop is None else STOP

    def cells(self, action: str) -> list[Cell]:
        return [cell for cell, step in self.steps.items() if step.action == action]


# --- base와 ctx로 정해지는 판정 불가 -------------------------------------------------------------

BASE_CTX_ORDERS = (3, 5, 6)  # 바닥, 분모, 천장


def _judgement(result: Mapping | None) -> str:
    return NOT_RUN if result is None else result["judgement"]


def base_ctx(results: Mapping[int, Mapping | None]) -> dict:
    """한 기반의 단계 1 칸 셋(k -> `judge_cell`의 결과).

    `hit`: 참이면 뒤 단계의 칸을 돌리지 않고 판정 불가로 적는다. None이면 아직 정하지 않는다.
    걸린 행이 아니라 순서 3, 5, 6의 조건의 참·거짓(`orders`)을 본다. `conditions`는 k마다 참인 것이다.
    """
    if set(results) != set(STEPS):
        raise ValueError(f"the three cells of stage 1 are required, not {sorted(results)}")
    kinds = {k: rules.kind_of(_judgement(results[k])) for k in STEPS}
    for kind, why in (
        (INVALID, "INVALID인 칸을 다시 돈 뒤에 본다"),
        (NOT_RUN, "단계 1의 판정 세계를 돈 뒤에 본다"),
    ):
        if found := [f"k = {k}" for k in STEPS if kinds[k] == kind]:
            return {"hit": None, "why": f"{why}({', '.join(found)})", "conditions": {}}
    values = {k: [results[k]["orders"][str(n)] for n in BASE_CTX_ORDERS] for k in STEPS}
    conditions = {k: [n for n, hit in zip(BASE_CTX_ORDERS, values[k]) if hit] for k in STEPS}
    if any(not hit and None not in values[k] for k, hit in conditions.items()):
        return {"hit": False, "why": "세 조건이 모두 거짓인 칸이 있다", "conditions": conditions}
    if not all(conditions.values()):
        raise Unwritten("단계 1의 칸에서 순서 3, 5, 6의 조건을 셈할 수 없다")
    shown = "; ".join(f"k = {k}: 순서 {', '.join(map(str, c))}" for k, c in conditions.items())
    return {"hit": True, "why": shown, "conditions": conditions}


# --- 단계 3·4의 OL-1 미분 방식 -------------------------------------------------------------------


def ol1_method(results: Mapping[Cell, Mapping]) -> dict:
    """단계 2의 OL-1 칸 가운데 판정 세계의 판정이 반증, 성공, 중간인 칸의 ρ_판정의 최댓값을 견준다."""
    best: dict[str, Fraction | None] = {}
    for method in (OL1_FIRST, OL1_SECOND):
        values = []
        for cell, result in results.items():
            # 미분 방식이 적힌 필수 칸은 단계 2에만 있다(단계 3·4는 `OL1_ONE`이고 k = 10은 선택 칸이다).
            if cell not in REQUIRED_CELLS or cell.write_method != method:
                continue
            if rules.kind_of(result["judgement"]) in (SUCCESS, rules.REFUTED, rules.MIDDLE):
                rho = result["estimates"]["rho_judged"]
                if type(rho) is not Fraction:
                    raise TypeError("rho_judged is compared as a Fraction")
                values.append(rho)
        best[method] = max(values, default=None)
    first, second = best[OL1_FIRST], best[OL1_SECOND]
    larger = second is not None and (first is None or second > first)
    return {"method": OL1_SECOND if larger else OL1_FIRST, "best": best}


# --- 다음에 돌 것 --------------------------------------------------------------------------------


def _by_slot(results: Mapping[Cell, Mapping], what: str) -> dict[Cell, tuple[Cell, Mapping]]:
    found = {}
    for cell, result in results.items():
        place = overall.slot(cell)
        if place is None or cell.write_method == OL1_ONE:
            raise Unwritten(f"{what}: 필수 칸이 아니다: {cell}")
        if place in found:
            raise Unwritten(f"{what}: 한 필수 칸에 결과가 둘이다: {overall.name(cell)}")
        if result["judgement"] not in {*overall.FROM_WORLDS, *overall.RULED}:
            raise Unwritten(f"{what}: 모르는 판정이다: {result['judgement']!r}")
        found[place] = (cell, result)
    return found


def _check_orders(cell: Cell, result: Mapping) -> None:
    """단계 1의 결과에는 걸리지 않은 행까지 있고, 처음 걸린 행이 그 판정이어야 한다."""
    orders = result.get("orders")
    if not isinstance(orders, Mapping) or set(orders) != {str(n) for n in range(1, 11)}:
        raise Unwritten(f"{overall.name(cell)}: 순서 1 ~ 10의 조건이 모두 있지 않다")
    order = rules.first_row({int(n): hit for n, hit in orders.items()})
    judgement = result.get("order_table_judgement", result["judgement"])
    if rules.JUDGEMENTS[order] != judgement:
        raise Unwritten(f"{overall.name(cell)}: 판정 {judgement!r}이 순서표의 조건과 다르다")


class _State:
    """`plan`의 셈. 등록에 적히지 않은 상태를 만나면 `Unwritten`이다."""

    def __init__(self, gates, results, repeats, measured):
        if set(gates) != set(ids.BASES):
            raise Unwritten(f"관문의 결과가 두 기반의 것이 아니다: {sorted(gates)}")
        for base, hits in gates.items():
            if hits is not None and (isinstance(hits, str) or set(hits) - GATE_CONDITIONS):
                raise Unwritten(f"{base}: 모르는 관문의 결과다: {hits!r}")
        self.gates, self.measured = gates, measured
        self.passed = [b for b in ids.BASES if gates[b] is not None and not gates[b]]
        if measured and not self.passed:
            raise Unwritten("관문을 통과한 기반이 없는데 OL-1의 측정이 있다")
        self.results = _by_slot(results, "판정 세계")
        self.repeats = _by_slot(repeats, "되풀이")
        for cell, (_, result) in self.results.items():
            judged = rules.kind_of(result["judgement"])
            ran = judged != NOT_RUN and result["judgement"] not in overall.RULED
            if REQUIRED_CELLS[cell].stage == 1 and ran:
                _check_orders(cell, result)
        self.base_ctx = {
            base: base_ctx({k: self._result(Cell(base, k)) for k in STEPS}) for base in self.passed
        }
        self.found = {cell: self._record(cell) for cell in REQUIRED_CELLS}
        self.ol1 = None
        self.starts = {2: self._start_rank_and_site()}
        for stage in range(3, LAST_STAGE + 1):
            self.starts[stage] = self._start(stage)
        self._check_later_stages()

    def _result(self, cell: Cell) -> Mapping | None:
        return self.results.get(cell, (None, None))[1]

    def _ruled(self, cell: Cell) -> str | None:
        """돌리지 않고 적는 판정."""
        if self.gates[cell.base]:
            return AT_CALIBRATION
        later = REQUIRED_CELLS[cell].stage > 1
        return AT_BASE_CTX if later and self.base_ctx.get(cell.base, {}).get("hit") else None

    def _record(self, cell: Cell) -> Found:
        actual, result = self.results.get(cell, (cell, None))
        again = _judgement(self.repeats.get(cell, (None, None))[1])
        judged, ruled = _judgement(result), self._ruled(cell)
        name = overall.name(cell)
        if ruled is not None:
            if judged not in (NOT_RUN, ruled) or again != NOT_RUN:
                raise Unwritten(f"{name}: 돌리지 않는 칸({ruled})에 결과가 있다")
            return Found(actual, ruled)
        if judged in overall.RULED:
            raise Unwritten(f"{name}: {judged}라고 적혀 있지만 그 조건이 아니다")
        if judged != NOT_RUN and self.gates[cell.base] is None:
            raise Unwritten(f"{name}: 관문을 보지 않은 기반에 판정 세계의 결과가 있다")
        if again in overall.RULED or (again != NOT_RUN and judged in (NOT_RUN, INVALID)):
            raise Unwritten(f"{name}: 판정 세계의 판정이 {judged}인데 되풀이의 판정이 {again}이다")
        flags = () if result is None else tuple(flag["name"] for flag in result.get("flags", ()))
        return Found(actual, judged, again, flags)

    # 시작 조건

    def _of(self, *stages: int) -> list[Cell]:
        return [cell for cell, place in REQUIRED_CELLS.items() if place.stage in stages]

    def _unjudged(self, cells: Iterable[Cell]) -> bool:
        return any(self.found[cell].judged in (NOT_RUN, INVALID) for cell in cells)

    def _pending(self, cells: Iterable[Cell]) -> bool:
        return any(self.found[cell].state.note == PENDING for cell in cells)

    def _start_rank_and_site(self) -> Step:
        first = self._of(1)
        if self._unjudged(first):
            return Step(WAIT, "단계 1의 판정 세계가 끝나지 않았다")
        if self._pending(first):
            return Step(WAIT, "단계 1의 예비 성공의 되풀이가 끝나지 않았다")
        if overall.confirmed_through(self.found, 1):
            return Step(NEED_NOT, "단계 1에 확인된 성공이 있다")
        return Step(RUN, "단계 1에 확인된 성공이 없다")

    def _start(self, stage: int) -> Step:
        before = self._of(*range(1, stage))
        until = f"단계 {stage - 1}까지 전 층 자리의 필수 칸에 확인된 성공이"
        if overall.confirmed_through(self.found, stage - 1):
            return Step(SKIP, f"{until} 있다")
        if self._unjudged(before):
            return Step(WAIT, f"단계 {stage - 1}까지의 판정 세계가 끝나지 않았다")
        if self._pending(filter(overall.is_full, before)):
            return Step(WAIT, f"단계 {stage - 1}까지의 전 층 칸의 되풀이가 끝나지 않았다")
        if self.passed and not self.measured:
            return Step(WAIT, "OL-1의 메모리·처리량 측정이 끝나지 않았다")
        if self.passed and self.ol1 is None:
            self.ol1 = ol1_method({cell: result for cell, result in self.results.values()})
        return Step(RUN, f"{until} 없다")

    def _check_later_stages(self) -> None:
        """단계 3·4의 결과는 시작 조건이 찬 단계의 것이고 정해진 미분 방식의 것이어야 한다."""
        for cell in self._of(3, 4):
            record, start = self.found[cell], self.starts[REQUIRED_CELLS[cell].stage]
            if record.judged in (NOT_RUN, *overall.RULED):
                continue
            if start.action != RUN:
                raise Unwritten(f"{overall.name(cell)}: 시작하지 않은 단계의 결과다({start.why})")
            if cell.write_method == OL1_ONE and record.cell.write_method != self.ol1["method"]:
                raise Unwritten(f"{overall.name(record.cell)}: 5.2절이 고른 미분 방식이 아니다")

    # 칸마다의 다음 일

    def step(self, cell: Cell) -> Step:
        record, stage = self.found[cell], REQUIRED_CELLS[cell].stage
        if record.judged in overall.RULED:
            hits = self.gates[cell.base]
            why = ", ".join(hits) if hits else self.base_ctx[cell.base]["why"]
            return Step(SKIP, f"{record.judged}: {why}")
        if self.gates[cell.base] is None:
            return Step(WAIT, "보정 단계의 관문을 보지 않았다")
        if record.judged == INVALID:
            return Step(RUN, "INVALID다. 원인을 고쳐 같은 설정으로 다시 돈다")
        if record.judged != NOT_RUN:
            return self._after_judgement(record, stage)
        if stage == 1:
            return Step(RUN, "보정 단계의 관문을 통과했다")
        if self.base_ctx[cell.base]["hit"] is None:
            return Step(WAIT, f"base와 ctx로 정해지는 판정 불가: {self.base_ctx[cell.base]['why']}")
        if stage == 2 and not overall.is_rank_or_site(cell):
            return Step(RUN, "단계 1의 결과와 상관없이 돈다")
        start = self.starts[stage]
        if start.action == RUN and cell.write_method == OL1_ONE:
            return Step(RUN, f"{start.why}. 쓰기 방식은 {overall.WRITE_NAMES[self.ol1['method']]}")
        return start

    def _after_judgement(self, record: Found, stage: int) -> Step:
        if record.state.note != PENDING:
            return Step(DONE, record.state.text)
        # 확인된 성공이 단계 1에 있으면 rank와 자리의 칸은 돌리지 않아도 되므로 기다리지 않는다.
        due = self._of(stage)
        if stage == 2 and self.starts[2].action == NEED_NOT:
            due = [cell for cell in due if not overall.is_rank_or_site(cell)]
        if self._unjudged(due):
            return Step(WAIT, f"단계 {stage}의 예비 성공을 한 번에 되풀이한다")
        return Step(REPEAT, f"되풀이 세계 {', '.join(map(str, REPEAT_SEEDS[stage]))}")

    def measurement(self) -> Step:
        if self.measured:
            return Step(DONE)
        if self.passed:
            return Step(RUN, "단계 2의 첫 일이다. 단계 1의 결과와 상관없이 돈다")
        if None in self.gates.values():
            return Step(WAIT, "보정 단계의 관문을 보지 않았다")
        return Step(SKIP, "보정 단계의 관문을 통과한 기반이 없다")


def plan(
    gates: Mapping[str, Sequence[str] | None],
    results: Mapping[Cell, Mapping],
    repeats: Mapping[Cell, Mapping],
    *,
    measured: bool,
) -> Plan:
    """다음에 돌 칸, 기다리는 칸, 돌리지 않는 칸과 이유.

    - `gates`: 기반 -> 보정 관문에서 걸린 조건들. 비어 있으면 통과, None이면 아직 보지 않았다
    - `results`, `repeats`: 칸 -> 판정 세계와 되풀이 세계에서 낸 `rules.judge_cell`의 결과. 돌리지 않은
      칸은 없어도 된다. 단계 3·4의 OL-1 칸은 실제로 쓴 미분 방식으로 적는다
    - `measured`: OL-1 소규모의 메모리·처리량 측정이 끝났는가
    """
    try:
        state = _State(gates, results, repeats, measured)
    except Unwritten as error:
        return Plan(stop=str(error))
    return Plan(
        steps={cell: state.step(cell) for cell in REQUIRED_CELLS},
        measurement=state.measurement(),
        records=tuple(state.found.values()),
        base_ctx=state.base_ctx,
        ol1=state.ol1,
        finished=not any(overall.left(state.found, measured=measured)),
    )


# --- SPK-1 자신의 dev 되풀이(5.3절) ---------------------------------------------------------------

NOT_THE_BASE = f"{NOT_RUN}(넘기는 기반이 아님)"
NOTHING_TO_REPEAT = f"{NOT_RUN}(되풀이할 칸 없음)"
RELATION_UNKNOWN = "관계 구별 미확인"
NAME_UNKNOWN = "이름 연결 미확인"


def dev_repeats(records: Iterable[Found], base: str | None) -> dict:
    """`base`(뒤 실험이 쓰는 기반)의 확인된 성공 칸만 되풀이한다."""
    overall.check_base(base)
    confirmed = [record.cell for record in overall.table(records).values() if record.confirmed]
    if base is None:
        return {"result": overall.BASE_UNKNOWN, "cells": [], "others": []}
    cells = [cell for cell in confirmed if cell.base == base]
    others = [cell for cell in confirmed if cell.base != base]
    result = REPEAT if cells else NOT_THE_BASE if others else NOTHING_TO_REPEAT
    return {
        "result": result,
        "cells": cells,
        "others": [{"cell": cell, "result": NOT_THE_BASE} for cell in others],
    }


def dev_floor(acc_base: Fraction, n: int) -> Fraction:
    """이름 없는 바닥 max(acc_base, 1/n). n은 묶음의 크기다."""
    if type(acc_base) is not Fraction or type(n) is not int or n < 2:
        raise ValueError("acc_base is a Fraction and a bundle has two or more questions")
    return max(acc_base, Fraction(1, n))


@dataclass(frozen=True)
class DevEstimate:
    estimates: stats.Estimates
    marks: tuple[str, ...]

    @property
    def may_succeed(self) -> bool:
        """성공으로 셀 수 있고 설계 확정의 근거로 쓸 수 있는 과제인가. 묶음과 짝 관계가 모두 있어야 한다."""
        return not self.marks


def dev_estimate(
    counts: Mapping[str, int], questions: int, *, bundle: int | None, paired: bool
) -> DevEstimate:
    """dev 세계의 점추정. 1절의 식에서 이름 없는 바닥만 `dev_floor`로 바꾼 것이다.

    `bundle`은 묶음의 크기, `paired`는 짝 관계가 있는가다. 묶음을 만들 수 없으면(None) ρ와 ρ_내용만
    낸다. 짝 관계가 없으면 R_관계를 정의하지 않고 `rival`의 수를 읽지 않는다.
    """
    base, ctx, write, wrong = (Fraction(counts[c], questions) for c in stats.COUNTS[:4])
    marks = (*(() if paired else (RELATION_UNKNOWN,)), *(() if bundle else (NAME_UNKNOWN,)))
    named = counts["write"] + counts["rival"] if paired else 0
    relation = Fraction(counts["write"], named) if named else None
    floor = None if bundle is None else dev_floor(base, bundle)
    d, d_name = ctx - base, None if floor is None else ctx - floor
    if d <= 0 or (d_name is not None and d_name <= 0):
        return DevEstimate(stats.Estimates(floor, d, d_name, relation=relation), marks)
    rho, content = (write - base) / d, (write - wrong) / d
    if floor is None:
        found = stats.Estimates(d=d, rho=rho, rho_content=content, relation=relation)
    else:
        by_name = (write - floor) / d_name
        judged = min(rho, content, by_name)
        found = stats.Estimates(floor, d, d_name, rho, content, by_name, judged, relation)
    return DevEstimate(found, marks)


# --- 명령줄 --------------------------------------------------------------------------------------

STATES_FORMAT = "spk1-states-1"
_FILE_KEYS = {"format", "counts_as_evidence", "base", "ol1_measured", "cells"}
_CELL_KEYS = {"cell", "judged", "repeated", "flags"}


def read_records(payload: bytes) -> tuple[dict, list[Found]]:
    """필수 칸 58개의 판정이 적힌 파일.

    {"format": "spk1-states-1", "counts_as_evidence": 참·거짓, "base": 뒤 실험이 쓰는 기반이나 null,
     "ol1_measured": 참·거짓, "cells": [{"cell": {base, k, site, augmentation, write_method},
     "judged": 판정, "repeated": 되풀이의 판정, "flags": [표시의 이름]}, ...]}

    최종 상태를 적는 자리는 없다. key가 빠지거나 더 있으면 ValueError다.
    """
    record = settings.parse(payload)
    if not isinstance(record, dict) or set(record) != _FILE_KEYS:
        raise ValueError(f"the file has the keys {sorted(_FILE_KEYS)}")
    if record["format"] != STATES_FORMAT or not isinstance(record["cells"], list):
        raise ValueError(f"not a file of the format {STATES_FORMAT}")
    if any(type(record[key]) is not bool for key in ("counts_as_evidence", "ol1_measured")):
        raise ValueError("counts_as_evidence and ol1_measured are true or false")
    records = []
    for one in record["cells"]:
        if not isinstance(one, dict) or set(one) != _CELL_KEYS:
            raise ValueError(f"a cell has the keys {sorted(_CELL_KEYS)}")
        if set(one["cell"]) != set(Cell.__dataclass_fields__):
            raise ValueError(f"not a cell: {one['cell']}")
        records.append(
            Found(Cell(**one["cell"]), one["judged"], one["repeated"], tuple(one["flags"]))
        )
    return record, records


def _shown(value):
    if isinstance(value, Cell):
        return overall.name(value)
    raise TypeError(f"not JSON: {type(value).__name__}")


def report(payload: bytes) -> dict:
    record, records = read_records(payload)
    base, measured = record["base"], record["ol1_measured"]
    return {
        "mark": None if record["counts_as_evidence"] else REHEARSAL,
        "whole": overall.whole(records, measured=measured),
        "hand_over": overall.hand_over(records, base, measured=measured),
        "dev_repeats": dev_repeats(records, base),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m experiments.p1.spk1.judge.stages",
        description="필수 칸 58개의 판정이 모두 적힌 파일에서 SPK-1 전체의 판정을 셈한다.",
        allow_abbrev=False,
    )
    parser.add_argument("states", help="필수 칸 58개의 판정이 적힌 JSON 파일")
    options = parser.parse_args(argv)
    try:
        found = report(Path(options.states).read_bytes())
    except (OSError, ValueError, TypeError) as error:
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
        return 2
    print(json.dumps(found, ensure_ascii=False, indent=1, default=_shown))
    return 0


if __name__ == "__main__":
    sys.exit(main())

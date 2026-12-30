"""단계 1 ~ 4의 시작 조건과 다음에 돌 것(criteria.md 5.2절), dev 되풀이의 대상과 바닥(5.3절).

- `plan`: 관문의 결과와 지금까지의 판정을 받아 필수 칸 58개마다 돈다, 되풀이한다, 다시 측정, 기다림,
  돌리지 않음, 끝남 가운데 하나와 그 이유를 준다. 등록에 적히지 않은 상태나 모양이 틀린 결과가
  들어오면 다음 일을 주지 않고 「멈추고 보고」를 준다(5.5절)
- `conflicts`: 필수 칸 58개의 상태가 함께 나올 수 있는가. 전체 판정 전에 언제나 본다. 선택 칸의 판정은
  결과 파일의 길에서 짝인 필수 칸의 시작 조건으로 본다
- `base_ctx`: 단계 1의 칸 셋에서 base와 ctx의 답만으로 뒤 단계의 판정 불가가 정해지는가
- `ol1_method`: 단계 3·4가 쓰는 OL-1의 미분 방식
- `cells_to_repeat`: 판정 결과 파일들에서 낸 한 단계의 되풀이할 칸. 되풀이의 실행 설정이 여기서 나온다
- `dev_repeats`, `dev_floor`, `dev_estimate`: SPK-1 자신의 dev 되풀이

명령줄은 전체 판정, 넘기는 칸, dev 되풀이의 대상을 셈해 표준 출력에 JSON으로 쓴다. 파일을 만들지
않는다. 길은 둘이다.

    python -m experiments.p1.spk1.judge.stages --results <result.json>...
        --base s135|s360|undecided --ol1-measured yes|no [--split-readings <파일>]
    python -m experiments.p1.spk1.judge.stages <상태 파일> [--split-readings <파일>]

- `--results`: `judge` 명령이 쓴 칸마다의 판정 결과 파일들. 파일의 `cells`는 판정 세계의 판정, `repeats`는
  되풀이의 판정으로 읽는다. 관문의 결과와 58칸의 상태를 거기서 셈하고 `plan`을 거친다. 근거로 세는
  전체 판정은 이 길로만 낸다. 파일 하나라도 리허설이면 출력도 리허설이다. 뒤 실험이 쓰는 기반과
  OL-1의 측정이 끝났는가는 결과 파일에 없으므로 인자로 받고 「사람이 준 값」이라고 적는다
- 상태 파일: 필수 칸 58개의 판정을 손으로 적은 것(`read_records`). 출력은 파일의 표시와 상관없이 언제나
  리허설(근거 아님)이다. 돌리지 않은 칸도 NOT RUN이라고 적혀 있어야 한다
- `--split-readings`: 등록의 문장을 두 가지로 읽을 수 있고 두 읽기의 전체 판정이 갈릴 때 두 읽기를 적은
  파일(`read_readings`). 전체 판정을 「판정 불가(읽기 갈림)」으로 덮어쓴다(5.4절)

종료 코드: 전체 판정을 냈으면 0, 모순이나 등록에 적히지 않은 상태라 멈췄으면 1(출력에 전체 판정과
넘기는 칸이 없고 `stop`에 까닭이 있다), 인자나 파일이 틀렸으면 2다.

문서가 비워 둔 것과 여기서 정한 것:

- base와 ctx로 정해지는 판정 불가는 그 기반의 단계 1 칸 셋을 판정 세계에서 돌아야 볼 수 있다. 그래서
  그 기반의 뒤 단계 칸은 OL-1의 칸까지 그 셋의 판정을 기다린다. 되풀이와 다른 기반은 기다리지 않는다.
  OL-1의 측정은 관문을 통과한 기반이 하나라도 있으면 아무것도 기다리지 않는다.
- 세 칸의 조건을 셈할 수 없는 칸(유효한 쌍이 0)이 있으면, 다른 칸의 조건이 모두 거짓일 때만 걸리지
  않은 것이고 아니면 멈추고 보고한다.
- 단계 3과 4는 앞 단계에서 돌아야 하는 칸의 판정, 전 층 칸의 되풀이, OL-1의 측정이 모두 끝난 뒤에
  시작 조건을 본다. 자리 변형 칸의 되풀이는 기다리지 않는다. 전 층 칸에 확인된 성공이 이미 있으면
  나머지와 상관없이 시작하지 않는다.
- 기다려야 하는 칸이나 시작하지 않는 단계의 칸에 결과가 미리 있으면 멈추고 보고한다. 돌리지 않아도
  되는 칸(단계 1에 확인된 성공이 있을 때의 rank와 자리의 칸)의 결과는 받는다.
- 순서 9(원능력 측정 없음)인 칸은 판정이 끝나지 않은 것이다. 다음 일은 「다시 측정」이고 그 칸을
  기다리는 칸은 INVALID일 때와 같이 기다린다.
- 한 단계의 예비 성공 칸은 그 단계에서 돌아야 하는 칸의 판정이 모두 나온 뒤에 한 번에 되풀이한다. 되풀이의
  판정이 있는데 그 칸들 가운데 판정이 끝나지 않은 것이 있으면 멈춘다.
- 손으로 적은 상태에서 단계 3·4의 OL-1 칸은 모두 한 미분 방식으로 적혀 있어야 한다. `OL1_ONE`과 섞인 것도
  멈춘다.
- 되풀이는 판정과 같은 칸, 같은 설정(`runs.IDENTITY`)이고 그 단계의 되풀이 세계 셋으로 돈 것만 판정과
  합친다. 판정의 세계는 판정 세계 셋이다. 견줄 값이 없거나 실행 설정이 받는 꼴이 아니어도 멈춘다. 같음은
  JSON 글자의 같음이다(1과 1.0과 true는 서로 다르다). η가 보정이 고른 값인지는 판정 명령이 본다.
- 되풀이의 결과가 든 파일은 자기를 만든 판정 결과 파일들의 sha256과 판정 설정의 sha256을 `repeat_run`에 적고
  있어야 한다. 그 파일들이 이번에 함께 받은 것이고 그 단계의 필수 칸이 든 판정 결과 파일의 전부여야 한다.
- 결과 파일들의 칸은 선택 칸과 되풀이까지 등록 문서와 일반 글이 모두 같고, 한 기반의 칸은 기반의
  revision과 파일이 같아야 한다. 코드 경로의 내용 hash는 칸마다 달라도 되고 `codes`에 hash마다의 칸을
  적는다(판정은 `judged`, 되풀이는 `repeated`).
- 한 단계의 되풀이는 실행 설정 파일 하나로 돈 것이어야 한다. 되풀이의 칸마다 적힌 설정의 sha256이 그 칸이 든
  결과 파일의 것과 같고, 한 단계의 칸들(선택 칸 포함)에서 모두 같아야 한다. 판정의 칸들 사이에서는 견주지
  않는다.
- 결과 파일의 맨 위의 `problems`와 `unfinished`는 `files`에 그대로 싣고, 그것 때문에 멈추지 않는다.
- `diagnostic_run`에 되풀이의 결과 파일마다 적힌 진단 실행의 글자를 그대로 싣는다. 확인된 성공인 필수 칸이
  있으면 `EASY_UNKNOWN`을 함께 싣는다. 진단 실행이 돌았다는 기록의 형식은 아직 등록되지 않았으므로 어떤
  글자도 그 기록으로 읽지 않는다. 전체 판정에는 닿지 않는다.
- dev 되풀이의 대상에는 자리 변형의 확인된 성공 칸도 든다(5.3절은 자리를 가르지 않는다).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

from experiments.p1.spk1.common import ids
from experiments.p1.spk1.judge import eta, overall, rules, runs, settings, stats, tables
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
    UNMEASURED,
    Found,
)
from experiments.p1.spk1.judge.rules import AT_CALIBRATION, INVALID, NOT_RUN, SUCCESS
from experiments.p1.spk1.judge.runs import evidence_mark

RUN, REPEAT, WAIT, DONE = "돈다", "되풀이한다", "기다림", "끝남"
MEASURE = "다시 측정"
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
    waits = []
    for kind, why in (
        (INVALID, "INVALID인 칸을 다시 돈 뒤에 본다"),
        (NOT_RUN, "단계 1의 판정 세계를 돈 뒤에 본다"),
        (UNMEASURED, "원능력을 다시 측정한 뒤에 본다"),
    ):
        if found := [f"k = {k}" for k in STEPS if kind in (kinds[k], _judgement(results[k]))]:
            waits.append(f"{why}({', '.join(found)})")
    if waits:
        return {"hit": None, "why": "; ".join(waits), "conditions": {}}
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


def _original(result: Mapping) -> str:
    """순서표로 낸 판정. 읽기 갈림으로 덮어쓴 칸이면 덮어쓰기 전의 것이다."""
    judgement = result["judgement"]
    if judgement == rules.SPLIT_READING:
        return result.get("order_table_judgement", judgement)
    return judgement


# 「판정 불가(base·ctx)」는 단계 1의 칸 셋에서 뒤 단계의 칸의 판정을 정하는 것이다(5.2절).
NOT_OF_STAGE_1 = f"{AT_BASE_CTX}: 단계 1의 칸에는 적을 수 없는 판정이다"

# 성공과 함께 나올 수 없는 표시. 순서 10은 ΔPPL의 조건, R_관계의 조건, 잃은 가지의 상한을 모두 채운
# 것이다. 「경계」와 「분모 불안정」은 성공에도 붙는다.
NOT_OF_A_SUCCESS = (rules.PPL_FAILED, rules.NAME_ONLY, rules.MANY_DIVERGED, rules.MANY_UNSEEN)


def _order_problems(result: Mapping) -> Iterator[str]:
    """걸리지 않은 행까지 순서 1 ~ 10의 조건이 있고, 처음 걸린 행이 그 판정이어야 한다."""
    orders = result.get("orders")
    if not isinstance(orders, Mapping) or set(orders) != {str(n) for n in range(1, 11)}:
        yield "순서 1 ~ 10의 조건이 모두 있지 않다"
        return
    if wrong := [n for n, hit in orders.items() if hit is not None and type(hit) is not bool]:
        yield f"순서 {', '.join(wrong)}의 조건이 참, 거짓, null이 아니다"
        return
    order = rules.first_row({int(n): hit for n, hit in orders.items()})
    if rules.JUDGEMENTS[order] != _original(result):
        yield f"판정 {_original(result)!r}이 순서표의 조건과 다르다"
    # 읽기 갈림으로 덮어쓴 칸에도 덮어쓰기 전의 순서가 남아 있다.
    if type(result.get("order")) is not int or result["order"] != order:
        yield f"걸린 순서가 {result.get('order')!r}인데 순서표의 조건에서 처음 걸린 행은 {order}이다"


def _flag_problems(result: Mapping) -> Iterator[str]:
    flags = result.get("flags")
    if not isinstance(flags, (list, tuple)) or any(
        not isinstance(one, Mapping) or not isinstance(one.get("name"), str) for one in flags
    ):
        yield '표시가 {"name": 이름}의 목록이 아니다'
        return
    names = [one["name"] for one in flags]
    if unknown := sorted(set(names) - overall.FLAGS):
        yield f"모르는 표시다: {', '.join(unknown)}"
    if _original(result) == SUCCESS and (wrong := [n for n in names if n in NOT_OF_A_SUCCESS]):
        yield f"판정이 성공인데 「{', '.join(wrong)}」 표시가 있다"


def _shape_problems(identity: Mapping, *, trained: bool) -> Iterator[str]:
    """견줄 값이 실행 설정이 받는 꼴인가. 뒤 단계의 증강과 OL-1의 칸도 받는다."""
    name = runs.IDENTITY
    if not trained and (problem := settings.eta_problem(identity["eta"])):
        yield f"{name['eta']} {identity['eta']!r}({problem})"
    for key in ("code_sha256", "general_text_sha256", "calibration_sha256"):
        if not settings.is_sha256(identity[key]):
            yield f"{name[key]} {identity[key]!r}"
    if not isinstance(identity["base_revision"], str) or not identity["base_revision"].strip():
        yield f"{name['base_revision']} {identity['base_revision']!r}"
    for key, names in (("documents", settings.DOCUMENTS), ("base_files", None)):
        shas = identity[key]
        if not isinstance(shas, Mapping):
            yield f"{name[key]} {shas!r}"
            continue
        wrong = {one for one, sha in shas.items() if not settings.is_sha256(sha)}
        wrong |= set() if names is None else set(names) ^ set(shas)
        yield from (f"{name[key]}({one})" for one in sorted(wrong))
    write = identity["write_settings"]
    try:
        if "eta" in write:
            raise ValueError("write settings: eta is written apart")
        ids.check_write_settings({**write, "eta": None if trained else 1.0})
    except ValueError as error:
        yield f"{name['write_settings']}({error})"


def _identity_problems(cell: Cell, result: Mapping) -> Iterator[str]:
    """되풀이와 견줄 값이 모두 있고 꼴이 맞는가. OL-1의 η는 checkpoint에 있으므로 없다."""
    identity = result.get("identity")
    if not isinstance(identity, Mapping):
        yield "같은 설정인지 견줄 값(identity)이 없다"
        return
    trained = cell.write_method != overall.UNTRAINED
    missing = [n for n in runs.IDENTITY if not identity.get(n) and not (trained and n == "eta")]
    if missing:
        yield f"견줄 값이 없다: {', '.join(runs.IDENTITY[name] for name in missing)}"
        return
    write = identity["write_settings"]
    if not isinstance(write, Mapping) or (cell.write_method, cell.augmentation) != (
        write.get("write_method"), write.get("augmentation"),
    ):  # fmt: skip
        yield "쓰기 설정이 그 칸의 쓰기 방식과 증강이 아니다"
    elif trained and not settings.is_sha256(write.get("ol1_checkpoint_sha256")):
        yield "견줄 값이 없다: OL-1의 checkpoint의 sha256"
    else:
        for problem in _shape_problems(identity, trained=trained):
            yield f"견줄 값의 꼴이 틀리다: {problem}"
    # 메모리의 결과(`rules.judge_cell`)에는 따로 적힌 η가 없다. 파일의 것은 `read_files`가 언제나 채운다.
    if not trained and result.get("eta", identity["eta"]) != identity["eta"]:
        yield f"칸에 적힌 η {result['eta']!r}가 견줄 값의 η {identity['eta']!r}와 다르다"


def _problems(cell: Cell, result, *, repeat: bool) -> Iterator[str]:
    """결과 하나의 모양과 세계. 돌리지 않은 칸에는 판정만 있으면 된다."""
    if not isinstance(result, Mapping):
        yield "결과가 사전이 아니다"
        return
    judgement = result.get("judgement")
    if judgement is None:
        yield "판정이 없다"
        return
    known = {*overall.FROM_WORLDS, *overall.RULED}
    if not isinstance(judgement, str) or judgement not in known:
        yield f"모르는 판정이다: {judgement!r}"
        return
    try:
        json.dumps(result.get("environment"))  # 출력의 `environments`에 그대로 싣는다
    except TypeError:
        yield "실행의 환경(environment)에 JSON으로 옮길 수 없는 값(유리수의 꼴)이 있다"
    if judgement == NOT_RUN or judgement in overall.RULED:
        if judgement == AT_BASE_CTX and cell in _of(1):
            yield NOT_OF_STAGE_1
        if "flags" in result:
            yield from _flag_problems(result)
        return
    if result.get("cell") != vars(cell):
        yield f"결과에 적힌 칸이 그 칸이 아니다: {result.get('cell')}"
    yield from _order_problems(result)
    yield from _flag_problems(result)
    yield from _identity_problems(cell, result)
    stage = overall.stage_of(cell)
    registered = set(settings.JUDGEMENT_WORLDS)
    if repeat:
        registered = {ids.world_id("main", seed) for seed in REPEAT_SEEDS[stage]}
    worlds = result.get("by_world")
    if not isinstance(worlds, Mapping) or set(worlds) != registered:
        used = sorted(worlds) if isinstance(worlds, Mapping) else "없음"
        yield f"결과가 쓴 세계가 {sorted(registered)}이 아니다: {used}"
    compared = (SUCCESS, rules.REFUTED, rules.MIDDLE)  # `ol1_method`가 ρ_판정을 견주는 칸
    if stage == 2 and cell.write_method != overall.UNTRAINED and judgement in compared:
        estimates = result.get("estimates")
        rho = estimates.get("rho_judged") if isinstance(estimates, Mapping) else None
        if not repeat and type(rho) is not Fraction:
            yield "OL-1의 ρ_판정이 없거나 유리수가 아니다"


def _check(results: Mapping[Cell, Mapping], what: str, *, repeat: bool) -> None:
    """틀린 것을 모두 모아 한 번에 멈춘다."""
    if found := [
        f"{what}: {overall.name(cell)}: {problem}"
        for cell, result in results.items()
        for problem in _problems(cell, result, repeat=repeat)
    ]:
        raise Unwritten("; ".join(found))


def _by_slot(
    results: Mapping[Cell, Mapping], what: str, *, repeat: bool
) -> dict[Cell, tuple[Cell, Mapping]]:
    found = {}
    for cell, result in results.items():
        place = overall.slot(cell)
        if place is None or cell.write_method == OL1_ONE:
            raise Unwritten(f"{what}: 필수 칸이 아니다: {cell}")
        if place in found:
            raise Unwritten(f"{what}: 한 필수 칸에 결과가 둘이다: {overall.name(cell)}")
        found[place] = (cell, result)
    _check(results, what, repeat=repeat)
    return found


def _joined(cell: Cell, result: Mapping | None, again_cell: Cell, again: Mapping | None) -> Found:
    """판정과 되풀이를 한 칸으로 합친다. 같은 칸, 같은 설정이어야 한다. 세계는 `_problems`가 본다."""
    name, judged, repeated = overall.name(cell), _judgement(result), _judgement(again)
    if repeated != NOT_RUN:
        original = NOT_RUN if result is None else _original(result)
        if original != SUCCESS or repeated in overall.RULED:
            raise Unwritten(
                f"{name}: 판정 세계의 판정이 {judged}인데 되풀이의 판정이 {repeated}이다"
            )
        if again_cell != cell:
            raise Unwritten(f"{name}: 되풀이가 다른 칸의 것이다: {overall.name(again_cell)}")
        pair = result["identity"], again["identity"]
        # `_differing`처럼 JSON 글자로 견준다. Python의 같음은 1.0과 true를 가르지 못한다.
        first, second = (
            {key: json.dumps(one.get(key), sort_keys=True, default=str) for key in runs.IDENTITY}
            for one in pair
        )
        if wrong := [what for key, what in runs.IDENTITY.items() if first[key] != second[key]]:
            raise Unwritten(f"{name}: 되풀이의 설정이 판정과 다르다: {', '.join(wrong)}")
    flags = () if result is None else tuple(flag["name"] for flag in result.get("flags", ()))
    return Found(cell, judged, repeated, flags)


# 시작 조건(5.2절). 상태만 본다.


def _of(*stages: int) -> list[Cell]:
    return [cell for cell, place in REQUIRED_CELLS.items() if place.stage in stages]


def _unjudged(found: Mapping[Cell, Found], cells: Iterable[Cell]) -> str:
    """판정이 끝나지 않은 칸들의 이름과 판정. 없으면 빈 글이다."""
    waited = [found[cell] for cell in cells]
    return ", ".join(
        f"{overall.name(one.cell)} {one.judged}"
        for one in waited
        if one.judged in (NOT_RUN, INVALID, UNMEASURED)
    )


def _repeating(found: Mapping[Cell, Found], cells: Iterable[Cell]) -> str:
    """되풀이가 끝나지 않은 칸들의 이름과 최종 상태. 없으면 빈 글이다."""
    waited = [found[cell] for cell in cells]
    return ", ".join(
        f"{overall.name(one.cell)} {one.state.text}" for one in waited if one.repeat_left
    )


def _judged_before_repeat(found: Mapping[Cell, Found], stage: int) -> list[Cell]:
    """한 단계를 되풀이하기 전에 판정이 끝나야 하는 칸: 돌아야 하는 칸과, 돌리지 않아도 되지만 돌린 칸.

    확인된 성공이 단계 1에 있으면 rank와 자리의 칸은 돌리지 않아도 되므로, 돌리지 않은 것은 기다리지 않는다.
    """
    return [
        cell
        for cell in _of(stage)
        if overall.is_due(found, cell) or found[cell].judged != NOT_RUN
    ]


def _start_rank_and_site(found: Mapping[Cell, Found]) -> Step:
    first = _of(1)
    if cells := _unjudged(found, first):
        return Step(WAIT, f"단계 1의 판정 세계가 끝나지 않았다: {cells}")
    if cells := _repeating(found, first):
        return Step(WAIT, f"단계 1의 예비 성공의 되풀이가 끝나지 않았다: {cells}")
    if overall.confirmed_through(found, 1):
        return Step(NEED_NOT, "단계 1에 확인된 성공이 있다")
    return Step(RUN, "단계 1에 확인된 성공이 없다")


def _start_later(found: Mapping[Cell, Found], stage: int, *, measured: bool) -> Step:
    before = _of(*range(1, stage))
    until = f"단계 {stage - 1}까지 전 층 자리의 필수 칸에 확인된 성공이"
    if overall.confirmed_through(found, stage - 1):
        return Step(SKIP, f"{until} 있다")
    if cells := _unjudged(found, before):
        return Step(WAIT, f"단계 {stage - 1}까지의 판정 세계가 끝나지 않았다: {cells}")
    if cells := _repeating(found, filter(overall.is_full, before)):
        return Step(WAIT, f"단계 {stage - 1}까지의 전 층 칸의 되풀이가 끝나지 않았다: {cells}")
    if not measured and any(overall.gate_passed(found, base) for base in ids.BASES):
        return Step(WAIT, "OL-1의 메모리·처리량 측정이 끝나지 않았다")
    return Step(RUN, f"{until} 없다")


def _starts(found: Mapping[Cell, Found], *, measured: bool) -> dict[int, Step]:
    """단계 -> 시작 조건. 단계 2는 rank와 자리의 칸의 것이다."""
    later = range(3, LAST_STAGE + 1)
    return {
        2: _start_rank_and_site(found),
        **{stage: _start_later(found, stage, measured=measured) for stage in later},
    }


def _start(found: Mapping[Cell, Found], starts: Mapping[int, Step], cell: Cell) -> Step:
    """관문을 통과한 기반의 칸 하나가, 아직 돌지 않았다면 할 일."""
    stage = REQUIRED_CELLS[cell].stage
    if stage == 1:
        return Step(RUN, "보정 단계의 관문을 통과했다")
    if cells := _unjudged(found, [Cell(cell.base, k) for k in STEPS]):
        return Step(WAIT, f"그 기반의 단계 1의 판정 세계가 끝나지 않았다: {cells}")
    if stage == 2 and not overall.is_rank_or_site(cell):
        return Step(RUN, "단계 1의 결과와 상관없이 돈다")
    return starts[stage]


JUDGED_AFTER_BASE_CTX = "base와 ctx로 정해지는 판정 불가라 돌리지 않는 뒤 단계의 칸에 판정이 있다"


def _ruling_conflicts(found: Mapping[Cell, Found], base: str) -> Iterator[str]:
    """돌리지 않고 적는 판정 둘이 그 기반의 모든 칸에, 그 조건이 찰 때만 있는가."""
    mine = [cell for cell in REQUIRED_CELLS if cell.base == base]
    later = [cell for cell in mine if REQUIRED_CELLS[cell].stage > 1]
    first = [found[Cell(base, k)].judged for k in STEPS]
    shown = tables.BASE_NAMES[base]
    for k, judged in zip(STEPS, first, strict=True):
        if judged == AT_BASE_CTX:
            yield f"{overall.name(Cell(base, k))}: {NOT_OF_STAGE_1}"
    stopped = sum(found[cell].judged == AT_CALIBRATION for cell in mine)
    if stopped not in (0, len(mine)):
        yield f"{shown}: 필수 칸 {len(mine)}개 가운데 {stopped}개만 {AT_CALIBRATION}이다"
    ruled = sum(found[cell].judged == AT_BASE_CTX for cell in later)
    # 순서 7부터의 판정이면 그 칸에서 순서 3, 5, 6의 조건은 모두 거짓이다.
    may = {*(rules.JUDGEMENTS[n] for n in range(2, 7)), rules.SPLIT_READING}
    must = {rules.JUDGEMENTS[n] for n in BASE_CTX_ORDERS}
    if ruled not in (0, len(later)):
        yield f"{shown}: 단계 2 ~ 4의 칸 {len(later)}개 가운데 {ruled}개만 {AT_BASE_CTX}이다"
    elif ruled and not set(first) <= may:
        yield f"{shown}: 단계 1의 판정이 {', '.join(first)}인데 뒤 단계가 {AT_BASE_CTX}이다"
    elif not ruled and set(first) <= must:
        if any(found[cell].judged != NOT_RUN for cell in later):
            yield f"{shown}: {JUDGED_AFTER_BASE_CTX}"
        else:
            yield (
                f"{shown}: 단계 1의 세 칸이 모두 순서 3, 5, 6의 판정인데 뒤 단계의 칸 {len(later)}개가 "
                f"{AT_BASE_CTX}로 적혀 있지 않다"
            )


NOT_STARTED = "시작 조건이 차지 않은 칸에 판정이 있다"


def conflicts(found: Mapping[Cell, Found], *, measured: bool) -> list[str]:
    """함께 나올 수 없는 상태의 까닭. 비어 있어야 전체 판정과 넘기는 칸을 낸다."""
    problems = [text for base in ids.BASES for text in _ruling_conflicts(found, base)]
    if measured and not any(overall.gate_passed(found, base) for base in ids.BASES):
        problems.append("관문을 통과한 기반이 없는데 OL-1의 측정이 있다")
    starts = _starts(found, measured=measured)
    for cell, record in found.items():
        name = overall.name(record.cell)
        if record.judged == SUCCESS and (wrong := set(record.flags) & set(NOT_OF_A_SUCCESS)):
            problems.append(f"{name}: 판정이 성공인데 「{', '.join(sorted(wrong))}」 표시가 있다")
        if record.repeated != NOT_RUN:
            stage = REQUIRED_CELLS[cell].stage
            # 읽기 갈림으로 덮어쓴 칸은 덮어쓰기 전에 성공이었을 수 있다.
            if record.judged not in (SUCCESS, rules.SPLIT_READING):
                problems.append(f"{name}: 판정이 {record.judged}인데 되풀이의 판정이 있다")
            elif cells := _unjudged(found, _judged_before_repeat(found, stage)):
                problems.append(
                    f"{name}: 단계 {stage}의 판정이 끝나지 않았는데 되풀이의 판정이 있다: {cells}"
                )
        if record.judged in (NOT_RUN, *overall.RULED):
            continue
        start = _start(found, starts, cell)
        if start.action not in (RUN, NEED_NOT):
            problems.append(f"{name}: {NOT_STARTED}({start.why})")
    return problems


class _State:
    """`plan`의 셈. 등록에 적히지 않은 상태를 만나면 `Unwritten`이다."""

    def __init__(self, gates, results, repeats, measured):
        if set(gates) != set(ids.BASES):
            raise Unwritten(f"관문의 결과가 두 기반의 것이 아니다: {sorted(gates)}")
        for base, hits in gates.items():
            listed = isinstance(hits, (list, tuple)) and all(isinstance(one, str) for one in hits)
            if hits is not None and not (listed and set(hits) <= GATE_CONDITIONS):
                raise Unwritten(f"{base}: 모르는 관문의 결과다: {hits!r}")
        self.gates, self.measured = gates, measured
        self.passed = [b for b in ids.BASES if gates[b] is not None and not gates[b]]
        if measured and not self.passed:
            raise Unwritten("관문을 통과한 기반이 없는데 OL-1의 측정이 있다")
        self.results = _by_slot(results, "판정 세계", repeat=False)
        self.repeats = _by_slot(repeats, "되풀이", repeat=True)
        self.base_ctx = {
            base: base_ctx({k: self._result(Cell(base, k)) for k in STEPS}) for base in self.passed
        }
        self.found = {cell: self._record(cell) for cell in REQUIRED_CELLS}
        if problems := conflicts(self.found, measured=measured):
            raise Unwritten("; ".join(problems))
        self.starts = _starts(self.found, measured=measured)
        self.ol1 = None
        if self.passed and self.starts[3].action == RUN:
            self.ol1 = ol1_method({cell: result for cell, result in self.results.values()})
            self._check_method()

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
        again_cell, again = self.repeats.get(cell, (actual, None))
        judged, ruled = _judgement(result), self._ruled(cell)
        name = overall.name(cell)
        if ruled is not None:
            if judged not in (NOT_RUN, ruled) or _judgement(again) != NOT_RUN:
                raise Unwritten(f"{name}: 돌리지 않는 칸({ruled})에 결과가 있다")
            return Found(actual, ruled)
        if judged in overall.RULED:
            raise Unwritten(f"{name}: {judged}라고 적혀 있지만 그 조건이 아니다")
        if judged != NOT_RUN and self.gates[cell.base] is None:
            raise Unwritten(f"{name}: 관문을 보지 않은 기반에 판정 세계의 결과가 있다")
        return _joined(actual, result, again_cell, again)

    def _check_method(self) -> None:
        """단계 3·4의 OL-1 칸은 정해진 미분 방식의 것이어야 한다."""
        for cell in _of(3, 4):
            record = self.found[cell]
            if record.judged in (NOT_RUN, *overall.RULED) or cell.write_method != OL1_ONE:
                continue
            if record.cell.write_method != self.ol1["method"]:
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
        if record.unmeasured:
            what = "판정 세계" if record.judged == UNMEASURED else "되풀이 세계"
            return Step(MEASURE, f"{what}의 저장한 가지로 perplexity만 재고 순서표를 다시 적용한다")
        if record.judged != NOT_RUN:
            return self._after_judgement(record, stage)
        if stage > 1 and self.base_ctx[cell.base]["hit"] is None:
            return Step(WAIT, f"base와 ctx로 정해지는 판정 불가: {self.base_ctx[cell.base]['why']}")
        start = _start(self.found, self.starts, cell)
        if start.action == RUN and cell.write_method == OL1_ONE:
            return Step(RUN, f"{start.why}. 쓰기 방식은 {overall.WRITE_NAMES[self.ol1['method']]}")
        return start

    def _after_judgement(self, record: Found, stage: int) -> Step:
        if record.state.note != PENDING:
            return Step(DONE, record.state.text)
        if cells := _unjudged(self.found, _judged_before_repeat(self.found, stage)):
            return Step(WAIT, f"단계 {stage}의 예비 성공을 한 번에 되풀이한다: {cells}")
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
      칸은 없어도 된다. 돌린 칸에는 그 결과의 `cell`, `by_world`와 `runs.origin`의 `identity`가 있어야
      한다. 단계 3·4의 OL-1 칸은 실제로 쓴 미분 방식으로 적는다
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
        finished=not any(overall.remaining(state.found, measured=measured)),
    )


# --- SPK-1 자신의 dev 되풀이(5.3절) ---------------------------------------------------------------

NOT_THE_BASE = f"{NOT_RUN}(넘기는 기반이 아님)"
NOTHING_TO_REPEAT = f"{NOT_RUN}(되풀이할 칸 없음)"
WHOLE_SPLIT = f"{NOT_RUN}(전체 판정이 읽기 갈림)"
RELATION_UNKNOWN = "관계 구별 미확인"
NAME_UNKNOWN = "이름 연결 미확인"


def dev_repeats(records: Iterable[Found], base: str | None, *, split: bool = False) -> dict:
    """`base`(뒤 실험이 쓰는 기반)의 확인된 성공 칸만 되풀이한다.

    `split`은 전체 판정을 읽기 갈림으로 덮어썼는가다. 그러면 되풀이할 대상을 내지 않는다(5.4절).
    """
    overall.check_base(base)
    confirmed = [record.cell for record in overall.table(records).values() if record.confirmed]
    if split:
        return {"result": WHOLE_SPLIT, "cells": [], "others": []}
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
    stop: str | None = None  # 멈추고 보고할 까닭. 있으면 점추정이 모두 비어 있다

    @property
    def may_succeed(self) -> bool:
        """성공으로 셀 수 있고 설계 확정의 근거로 쓸 수 있는 과제인가. 묶음과 짝 관계가 모두 있어야 한다."""
        return not self.marks and self.stop is None


def dev_estimate(
    counts: Mapping[str, int], questions: int, *, bundle: int | None, paired: bool
) -> DevEstimate:
    """dev 세계의 점추정. 1절의 식에서 이름 없는 바닥만 `dev_floor`로 바꾼 것이다.

    `bundle`은 묶음의 크기, `paired`는 짝 관계가 있는가다. 묶음을 만들 수 없으면(None) ρ와 ρ_내용만
    낸다. 짝 관계가 없으면 R_관계를 정의하지 않고 `rival`의 수를 읽지 않는다. 문항이 없으면 셈하지 않고
    `stop`에 까닭을 적는다.
    """
    marks = (*(() if paired else (RELATION_UNKNOWN,)), *(() if bundle else (NAME_UNKNOWN,)))
    if type(questions) is not int or questions < 1:
        why = f"dev 되풀이의 문항이 {questions!r}개라 정답률을 셈할 수 없다"
        return DevEstimate(stats.Estimates(), marks, why)
    base, ctx, write, wrong = (Fraction(counts[c], questions) for c in stats.COUNTS[:4])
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


# --- 판정 결과 파일 --------------------------------------------------------------------------------


def _cell(record) -> Cell:
    """파일에 적힌 칸. 다섯 key와 그 종류를 본다."""
    if not isinstance(record, dict) or set(record) != set(Cell.__dataclass_fields__):
        raise ValueError(f"not a cell: {record}")
    if any(type(value) is not (int if name == "k" else str) for name, value in record.items()):
        raise ValueError(f"not a cell: {record}")
    return Cell(**record)


@dataclass(frozen=True)
class Files:
    """judge 명령의 result.json들에서 읽은 것."""

    results: Mapping[Cell, Mapping]
    repeats: Mapping[Cell, Mapping]
    rehearsal: bool  # 하나라도 근거로 세지 않는 파일이 있는가
    files: tuple[Mapping, ...]  # 파일마다의 sha256, 표시, problems, unfinished
    repeat_settings: Mapping[Cell, object]  # 되풀이의 칸 -> 그 칸이 든 파일의 settings_sha256
    diagnostics: tuple[Mapping, ...]  # 되풀이의 결과 파일마다 적힌 진단 실행의 글자
    unbound: tuple[str, ...]  # 되풀이의 결과 파일이 함께 받은 판정 결과 파일의 것이 아닌 까닭


NO_RECORD = "기록 없음"
EASY_UNKNOWN = "세계가 쉬운지는 보지 않았다"


def _diagnostic(record: Mapping) -> str:
    """되풀이의 결과 파일이 적은 진단 실행의 글자."""
    repeat = record.get("repeat_run")
    text = repeat.get("diagnostic_run") if isinstance(repeat, Mapping) else None
    return text if isinstance(text, str) else NO_RECORD


@dataclass(frozen=True)
class _Source:
    """결과 파일 하나에서, 판정과 되풀이의 파일을 묶는 데 쓰는 것."""

    sha256: str
    settings_sha256: object
    judged: frozenset[int]  # 판정(`cells`)의 필수 칸의 단계
    repeated: frozenset[int]  # 되풀이의 칸의 단계(선택 칸 포함)
    repeats: bool  # 되풀이의 결과가 들었는가
    repeat_run: object


def _source(record: Mapping, digest: str) -> _Source:
    judged, repeats = (
        [_cell(one["cell"]) for one in record[part]] for part in ("cells", "repeats")
    )
    required = {overall.slot(cell) for cell in judged} - {None}
    known = [cell for cell in repeats if overall.slot(cell) or overall.is_optional(cell)]
    return _Source(
        digest, record.get("settings_sha256"),
        frozenset(REQUIRED_CELLS[cell].stage for cell in required),
        frozenset(map(overall.stage_of, known)), bool(repeats), record.get("repeat_run"),
    )  # fmt: skip


def _binding_problems(sources: Sequence[_Source]) -> Iterator[str]:
    """되풀이의 결과 파일이 함께 받은 판정 결과 파일들에서 만들어진 것인가(5.3절 「한 번에」)."""
    given = {one.sha256: one for one in sources}
    for one in sources:
        if not one.repeats:
            continue
        head = f"되풀이의 결과 파일 {one.sha256[:12]}"
        if not isinstance(one.repeat_run, Mapping):
            yield f"{head}: 어느 판정에서 만들었는지의 기록(repeat_run)이 없다"
            continue
        listed = one.repeat_run.get("judgement_results_sha256")
        chosen = one.repeat_run.get("judgement_settings_sha256")
        if not isinstance(listed, list) or not listed or not all(map(settings.is_sha256, listed)):
            yield f"{head}: 판정 결과 파일의 sha256의 목록이 없다: {listed!r}"
            listed = None
        if not settings.is_sha256(chosen):
            yield f"{head}: 판정 설정의 sha256이 없다: {chosen!r}"
            chosen = None
        if listed is None:
            continue
        if absent := [digest[:12] for digest in listed if digest not in given]:
            yield f"{head}: 적힌 판정 결과 파일을 함께 받지 않았다: {', '.join(absent)}"
        if other := [
            file.sha256[:12]
            for file in sources
            if not file.repeats and file.judged & one.repeated and file.sha256 not in listed
        ]:
            yield f"{head}: 함께 받은 판정 결과 파일이 적혀 있지 않다: {', '.join(other)}"
        if chosen is not None and (
            wrong := [d[:12] for d in listed if d in given and given[d].settings_sha256 != chosen]
        ):
            yield (
                f"{head}: 적힌 판정 설정의 sha256 {chosen[:12]}이 판정 결과 파일의 것과 다르다: "
                f"{', '.join(wrong)}"
            )


def read_files(payloads: Iterable[bytes]) -> Files:
    """형식이 틀린 파일은 ValueError, 한 칸의 결과가 둘이면 `Unwritten`이다.

    칸의 결과의 모양은 여기서 보지 않는다(`plan`이 본다). 되풀이의 결과 파일이 함께 받은 판정 결과 파일의
    것이 아니면 까닭을 `unbound`에 적는다(`plan_files`가 멈춘다).
    """
    found: dict[str, dict[Cell, Mapping]] = {"cells": {}, "repeats": {}}
    files, sources, rehearsal, twice = [], [], False, None
    repeat_settings, diagnostics = {}, []
    for payload in payloads:
        record = settings.parse(payload)
        if not isinstance(record, dict) or record.get("format") != tables.RESULT_FORMAT:
            raise ValueError(f"not a file of the format {tables.RESULT_FORMAT}")
        if type(record.get("counts_as_evidence")) is not bool or "mark" not in record:
            raise ValueError("a result has counts_as_evidence and mark")
        rehearsal |= not record["counts_as_evidence"] or record["mark"] is not None
        for part, cells in found.items():
            if not isinstance(record.get(part), list):
                raise ValueError(f"{part}: a list of cells")
            for one in record[part]:
                cell = _cell(one.get("cell") if isinstance(one, dict) else None)
                if cell in cells:
                    twice = twice or f"{part}: 한 칸의 결과가 둘이다: {cell}"
                cells[cell] = {"eta": None, **tables.read_cell(one, first_part=part == "cells")}
                if part == "repeats":
                    repeat_settings[cell] = record.get("settings_sha256")
        names = ("mark", "counts_as_evidence", "settings_sha256")
        digest = hashlib.sha256(payload).hexdigest()
        files.append({
            "sha256": digest, **{name: record.get(name) for name in names},
            **{name: record.get(name) or [] for name in ("problems", "unfinished")},
        })  # fmt: skip
        sources.append(_source(record, digest))
        if record["repeats"] or "repeat_run" in record:
            diagnostics.append({"file_sha256": digest, "text": _diagnostic(record)})
    unbound = tuple(_binding_problems(sources))
    if twice:
        raise Unwritten("; ".join([twice, *unbound]))
    return Files(
        found["cells"], found["repeats"], rehearsal, tuple(files), repeat_settings,
        tuple(diagnostics), unbound,
    )  # fmt: skip


def gates_of(results: Mapping[Cell, Mapping]) -> dict[str, list[str] | None]:
    """판정 결과에서 읽은 관문의 결과. 판정 단계의 설정에 η가 있어 칸이 적힌 기반은 통과한 것이다.

    선택 칸은 보지 않는다. 선택 칸만 적힌 기반은 관문을 보지 않은 것이다.
    """
    gates: dict[str, list[str] | None] = {}
    for base in ids.BASES:
        mine = [
            result
            for cell, result in results.items()
            if cell.base == base and not overall.is_optional(cell)
        ]
        stopped = [one.get("calibration") for one in mine if one["judgement"] == AT_CALIBRATION]
        if stopped and len(stopped) != len(mine):
            raise Unwritten(
                f"{tables.BASE_NAMES[base]}: 결과가 있는 칸 {len(mine)}개 가운데 {len(stopped)}개만 "
                f"{AT_CALIBRATION}이다"
            )
        if stopped and (not stopped[0] or any(one != stopped[0] for one in stopped)):
            raise Unwritten(f"{base}: 관문에서 걸린 조건이 없거나 칸마다 다르다: {stopped}")
        gates[base] = None if not mine else stopped[0] if stopped else []
    return gates


# 칸들 사이에서 견주는 식별 값(5.3절). 앞의 둘은 모든 칸이, 뒤의 둘은 한 기반의 칸들이 같아야 한다.
SHARED_BY_ALL = ("documents", "general_text_sha256")
SHARED_BY_BASE = ("base_revision", "base_files")


def _from_worlds(results: Mapping[Cell, Mapping]) -> dict[Cell, Mapping]:
    """세계를 돌려 낸 판정인 칸만."""
    unrun = (NOT_RUN, *overall.RULED)
    return {cell: one for cell, one in results.items() if one["judgement"] not in unrun}


def _differing(key: str, identities: Sequence[tuple[str, Mapping]]) -> Iterator[str]:
    """(칸의 이름, 식별 값)들에서 `key`의 값이 갈린 것. 사전이면 이름마다 견준다."""
    given = [(name, identity[key]) for name, identity in identities]
    parts = [(name, dict(v) if isinstance(v, Mapping) else {None: v}) for name, v in given]
    for part in dict.fromkeys(part for _, values in parts for part in values):
        cells: dict[str, list[str]] = {}
        for name, values in parts:
            shown = json.dumps(values[part], sort_keys=True) if part in values else "없음"
            cells.setdefault(shown, []).append(name)
        if len(cells) > 1:
            what = runs.IDENTITY[key] + ("" if part is None else f"({part})")
            listed = " / ".join(f"{value}: {', '.join(names)}" for value, names in cells.items())
            yield f"칸들의 {what}이(가) 서로 다르다: {listed}"


def _repeat_settings_problems(found: Files) -> Iterator[str]:
    """한 단계의 되풀이 칸들(선택 칸 포함)이 실행 설정 하나에서 나왔는가(5.3절 「한 번에」)."""
    stages: dict[int, dict[str, list[str]]] = {}
    for cell, one in _from_worlds(found.repeats).items():
        name, environment = overall.name(cell), one.get("environment")
        own = environment.get("settings_sha256") if isinstance(environment, Mapping) else None
        if not settings.is_sha256(own):
            yield f"{name}: 되풀이의 실행 설정의 sha256이 없다: {own!r}"
            continue
        if own != (given := found.repeat_settings[cell]):
            yield f"{name}: 되풀이의 실행 설정의 sha256 {own}이 그 결과 파일의 {given}과 다르다"
        stages.setdefault(overall.stage_of(cell), {}).setdefault(own, []).append(name)
    for stage, cells in sorted(stages.items()):
        if len(cells) > 1:
            listed = " / ".join(f"{digest}: {', '.join(names)}" for digest, names in cells.items())
            yield f"단계 {stage}의 되풀이 칸들이 서로 다른 실행 설정에서 나왔다: {listed}"


def _across_problems(found: Files) -> list[str]:
    """판정에 넣는 칸들(선택 칸과 되풀이 포함)이 같은 등록과 같은 기반으로, 한 단계의 되풀이는 설정 하나로
    돈 것인가.

    `plan`과 `_check`를 지난 결과만 받는다. 그래서 식별 값이 모두 있다.
    """
    cells = [(cell, overall.name(cell), one) for cell, one in _from_worlds(found.results).items()]
    cells += [
        (cell, f"{overall.name(cell)}(되풀이)", one)
        for cell, one in _from_worlds(found.repeats).items()
    ]
    problems = []
    for key in SHARED_BY_ALL:
        problems += _differing(key, [(name, one["identity"]) for _, name, one in cells])
    for base in ids.BASES:
        mine = [(name, one["identity"]) for cell, name, one in cells if cell.base == base]
        for key in SHARED_BY_BASE:
            problems += _differing(key, mine)
    problems += _repeat_settings_problems(found)
    return problems


def _codes(found: Files) -> list[dict]:
    """서로 다른 코드 경로의 내용 hash와 그 코드로 나온 칸들. 칸마다 달라도 된다(5.3절)."""
    codes: dict[str, dict] = {}
    for part, results in (("judged", found.results), ("repeated", found.repeats)):
        for cell, one in _from_worlds(results).items():
            digest = one["identity"]["code_sha256"]
            entry = {"code_sha256": digest, "judged": [], "repeated": []}
            codes.setdefault(json.dumps(digest), entry)[part].append(overall.name(cell))
    return list(codes.values())


def _optional_problems(
    planned: Plan,
    gates: Mapping[str, Sequence[str] | None],
    optional: Iterable[Found],
    *,
    measured: bool,
) -> Iterator[str]:
    """선택 칸의 판정을 짝인 필수 칸(`overall.pair_of`)에 판정이 있을 때처럼 본다. `plan`을 지난 것만 받는다."""
    found = overall.table(planned.records)
    starts = _starts(found, measured=measured)
    for record in optional:
        name, base = overall.name(record.cell), record.cell.base
        pair = overall.pair_of(record.cell)
        ruled = found[pair].judged if found[pair].judged in overall.RULED else None
        if record.judged in (NOT_RUN, ruled):
            continue
        if ruled == AT_BASE_CTX:
            yield f"{name}: {JUDGED_AFTER_BASE_CTX}"
            continue
        if gates[base] is None:
            start = Step(WAIT, "보정 단계의 관문을 보지 않았다")
        elif gates[base]:
            start = Step(SKIP, f"보정 단계의 관문에 걸렸다: {', '.join(gates[base])}")
        elif record.judged in overall.RULED:
            yield f"{name}: {record.judged}라고 적혀 있지만 그 조건이 아니다"
            continue
        else:
            start = _start(found, starts, pair)
        if start.action not in (RUN, NEED_NOT):
            yield f"{name}: {NOT_STARTED}({start.why})"


def plan_files(found: Files, *, measured: bool) -> tuple[Plan, list[Found]]:
    """(결과 파일들에서 낸 `plan`, 선택 칸의 결과). 선택 칸은 전체 판정에 넣지 않고 함께 적기만 한다.

    되풀이의 결과 파일이 함께 받은 판정 결과 파일의 것이 아니면(`Files.unbound`) 그 까닭과 나머지의 까닭을
    함께 적고 멈춘다.
    """
    planned, optional = _plan_cells(found, measured=measured)
    if found.unbound:
        others = [] if planned.stop is None else [planned.stop]
        return Plan(stop="; ".join([*found.unbound, *others])), []
    return planned, optional


def _plan_cells(found: Files, *, measured: bool) -> tuple[Plan, list[Found]]:
    """선택 칸의 시작 조건(`_optional_problems`)과 칸들 사이의 대조(`_across_problems`)는 칸마다의 검사와
    `plan`에서 멈추지 않았을 때 본다."""

    def of(results: Mapping[Cell, Mapping], *, optional: bool) -> dict[Cell, Mapping]:
        return {c: one for c, one in results.items() if overall.is_optional(c) == optional}

    try:
        results, repeats = of(found.results, optional=True), of(found.repeats, optional=True)
        _check(results, "선택 칸", repeat=False)
        _check(repeats, "선택 칸의 되풀이", repeat=True)
        extra = [
            _joined(cell, results.get(cell), cell, repeats.get(cell))
            for cell in {**results, **repeats}
        ]
        gates = gates_of(found.results)
    except Unwritten as error:
        return Plan(stop=str(error)), []
    results, repeats = of(found.results, optional=False), of(found.repeats, optional=False)
    planned = plan(gates, results, repeats, measured=measured)
    if planned.stop is None:
        problems = [*_optional_problems(planned, gates, extra, measured=measured)]
        if problems := problems + _across_problems(found):
            return Plan(stop="; ".join(problems)), []
    return planned, extra


def cells_to_repeat(
    payloads: Iterable[bytes], stage: int, *, measured: bool, without_success: bool = False
) -> list[Cell]:
    """판정 결과 파일들에서 낸 그 단계의 되풀이할 칸. 기반, k의 순서이고 실제로 돈 쓰기 방식의 칸이다.

    `plan_files`에서 「되풀이한다」가 나온 필수 칸 전부다. 계획이 멈춤이거나, 그런 칸이 없거나, 되풀이의
    결과나 `repeat_run`이 이미 든 파일이면 까닭을 적은 `Unwritten`이다. `without_success`(리허설에서만
    쓴다)면 계획을 거치지 않고 세계를 돌려 낸 판정인 칸을 모두 낸다.
    """
    found = read_files(payloads)
    if found.diagnostics:  # repeats나 repeat_run이 든 파일마다 하나다
        listed = ", ".join(map(str, found.repeats)) or ", ".join(
            f"repeat_run만 적힌 결과 파일 {one['file_sha256'][:12]}" for one in found.diagnostics
        )
        raise Unwritten(f"판정 결과 파일에 되풀이의 결과(repeats)가 이미 있다: {listed}")
    if without_success:
        chosen, why = [*_from_worlds(found.results)], "세계를 돌려 낸 판정인 칸이 없다"
    else:
        planned = plan_files(found, measured=measured)[0]
        if planned.stop is not None:
            raise Unwritten(planned.stop)
        places = planned.cells(REPEAT)
        chosen = [one.cell for one in planned.records if overall.slot(one.cell) in places]
        steps = {cell: planned.steps[cell] for cell in _of(stage)}
        listed = [f"{overall.name(c)}: {one.action}({one.why})" for c, one in steps.items()]
        why = f"「{REPEAT}」인 칸이 없다: {'; '.join(listed)}"
    cells = [cell for place in _of(stage) for cell in chosen if overall.slot(cell) == place]
    if not cells:
        raise Unwritten(f"단계 {stage}에 {why}")
    return cells


# --- 명령줄 --------------------------------------------------------------------------------------

STATES_FORMAT = "spk1-states-1"
READINGS_FORMAT = "spk1-split-readings-1"
UNDECIDED_BASE = "undecided"
_FILE_KEYS = {"format", "counts_as_evidence", "base", "ol1_measured", "cells"}
_CELL_KEYS = {"cell", "judged", "repeated", "flags"}


def read_records(payload: bytes) -> tuple[dict, list[Found]]:
    """필수 칸 58개의 판정을 손으로 적은 파일.

    {"format": "spk1-states-1", "counts_as_evidence": 참·거짓, "base": 뒤 실험이 쓰는 기반이나 null,
     "ol1_measured": 참·거짓, "cells": [{"cell": {base, k, site, augmentation, write_method},
     "judged": 판정, "repeated": 되풀이의 판정, "flags": [표시의 이름]}, ...]}

    최종 상태를 적는 자리는 없다. key가 빠지거나 더 있으면 ValueError다. `counts_as_evidence`는 형식에
    남아 있을 뿐이고 출력의 표시를 정하지 않는다.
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
        if not isinstance(one["flags"], list):
            raise ValueError("flags: a list of names")
        records.append(
            Found(_cell(one["cell"]), one["judged"], one["repeated"], tuple(one["flags"]))
        )
    return record, records


def read_readings(payload: bytes) -> tuple[rules.Reading, rules.Reading]:
    """전체 판정의 읽기 둘이 적힌 파일.

    {"format": "spk1-split-readings-1", "readings": [{"text": 읽기의 글, "judgement": 전체 판정}, 하나 더]}
    """
    record = settings.parse(payload)
    if not isinstance(record, dict) or set(record) != {"format", "readings"}:
        raise ValueError("the file has the keys ['format', 'readings']")
    listed = record["readings"]
    if record["format"] != READINGS_FORMAT or not isinstance(listed, list) or len(listed) != 2:
        raise ValueError(f"not two readings in the format {READINGS_FORMAT}")
    if any(not isinstance(one, dict) or set(one) != {"text", "judgement"} for one in listed):
        raise ValueError("a reading has the keys ['judgement', 'text']")
    first, second = (rules.Reading(**one) for one in listed)
    return first, second


def _shown(value):
    if isinstance(value, Cell):
        return overall.name(value)
    raise TypeError(f"not JSON: {type(value).__name__}")


def _judged(records, base, *, measured: bool, readings, optional=()) -> dict:
    """전체 판정, 넘기는 칸, dev 되풀이의 대상. 모순을 본 뒤에만 부른다."""
    whole, split = overall.whole(records, measured=measured, optional=optional), False
    if readings is not None:
        whole, split = overall.split_whole(whole, *readings), True
    return {
        "whole": whole,
        "hand_over": overall.hand_over(records, base, measured=measured, split=split),
        "dev_repeats": dev_repeats(records, base, split=split),
    }


def _mixed_methods(found: Mapping[Cell, Found]) -> Iterator[str]:
    """손으로 적은 단계 3·4의 OL-1 칸들이 한 방식으로 적혀 있는가.

    상태 파일에는 ρ가 없으므로 어느 방식이 맞는지는 보지 않는다. `OL1_ONE`으로 적은 칸도 한 방식으로 센다.
    """
    written = {found[c].cell.write_method for c in _of(3, 4) if c.write_method == OL1_ONE}
    if len(written) > 1:
        yield (
            "단계 3·4의 OL-1 칸들의 미분 방식이 섞여 있다: "
            f"{', '.join(f'{overall.WRITE_NAMES[one]}({one})' for one in sorted(written))}"
        )


def report(payload: bytes, readings: Sequence[rules.Reading] | None = None) -> dict:
    """손으로 적은 상태 파일에서 낸 것. 언제나 근거가 아니다."""
    record, records = read_records(payload)
    base, measured = record["base"], record["ol1_measured"]
    overall.check_base(base)
    head = {**evidence_mark(True), "source": "손으로 적은 상태 파일"}
    found = overall.table(records)
    if problems := [*conflicts(found, measured=measured), *_mixed_methods(found)]:
        return {**head, "stop": "; ".join(problems)}
    judged = _judged(records, base, measured=measured, readings=readings)
    return {**head, "stop": None, **judged}


def report_files(
    payloads: Iterable[bytes],
    base: str | None,
    *,
    measured: bool,
    readings: Sequence[rules.Reading] | None = None,
) -> dict:
    """judge 명령의 결과 파일들에서 낸 것. `base`와 `measured`는 사람이 준 값이다."""
    overall.check_base(base)
    given = {"note": "사람이 준 값", "base": base, "ol1_measured": measured}
    head = {"source": "칸마다의 판정 결과 파일", "given": given}
    try:
        found = read_files(payloads)
    except Unwritten as error:
        return {**evidence_mark(True), **head, "stop": str(error)}
    head |= {**evidence_mark(found.rehearsal), "files": found.files}
    planned, optional = plan_files(found, measured=measured)
    if planned.stop is not None:
        return {**head, "stop": planned.stop}
    judged = _judged(
        planned.records, base, measured=measured, readings=readings, optional=optional
    )
    return {
        **head,
        "stop": None,
        **judged,
        "finished": planned.finished,
        "measurement": vars(planned.measurement),
        "steps": {overall.name(cell): vars(step) for cell, step in planned.steps.items()},
        "codes": _codes(found),
        "diagnostic_run": {
            "records": found.diagnostics,
            "note": EASY_UNKNOWN if any(one.confirmed for one in planned.records) else None,
        },
        # 견주지 않고 함께 적기만 하는 것: 라이브러리 판본, GPU, 보조 생성의 묶음 크기
        "environments": [
            {
                "cell": cell,
                "judged": found.results.get(cell, {}).get("environment"),
                "repeated": again.get("environment"),
            }
            for cell, again in found.repeats.items()
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m experiments.p1.spk1.judge.stages",
        description="필수 칸 58개의 판정에서 SPK-1 전체의 판정을 셈한다.",
        allow_abbrev=False,
    )
    parser.add_argument("states", nargs="?", help="손으로 적은 상태 파일. 출력은 근거가 아니다")
    parser.add_argument("--results", nargs="+", help="judge 명령이 쓴 result.json들")
    parser.add_argument(
        "--base", choices=[*ids.BASES, UNDECIDED_BASE], help="뒤 실험이 쓰는 기반(사람이 준 값)"
    )
    parser.add_argument(
        "--ol1-measured", choices=["yes", "no"], help="OL-1의 측정이 끝났는가(사람이 준 값)"
    )
    parser.add_argument("--split-readings", help="전체 판정의 읽기 둘이 적힌 JSON 파일")
    options = parser.parse_args(argv)
    given = (options.base, options.ol1_measured)
    if (options.states is None) == (options.results is None):
        parser.error("either a file of states or --results")
    if options.results is None and given != (None, None):
        parser.error("--base and --ol1-measured belong to --results")
    if options.results is not None and None in given:
        parser.error("--results needs --base and --ol1-measured")
    try:
        readings = None
        if options.split_readings is not None:
            readings = read_readings(Path(options.split_readings).read_bytes())
        if options.results is None:
            found = report(Path(options.states).read_bytes(), readings)
        else:
            found = report_files(
                [Path(path).read_bytes() for path in options.results],
                None if options.base == UNDECIDED_BASE else options.base,
                measured=options.ol1_measured == "yes",
                readings=readings,
            )
    except (OSError, ValueError, TypeError) as error:
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
        return 2
    print(json.dumps(found, ensure_ascii=False, indent=1, default=_shown))
    return 0 if found["stop"] is None else 1


if __name__ == "__main__":
    sys.exit(main())

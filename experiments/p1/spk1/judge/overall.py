"""칸들의 최종 상태와 SPK-1 전체의 판정(criteria.md 5.2·5.3·6절). 모델도 파일도 부르지 않는다.

- `REQUIRED_CELLS`: 5.2절의 필수 칸 58개와 그 자리(단계, 표의 행, 행 안의 값의 순서)
- `Found`: 칸 하나에서 얻은 것(판정 세계의 판정, 되풀이의 판정, 표시). 최종 상태는 언제나 이 둘에서
  셈하고 바로 적는 자리가 없다
- `whole`: 다섯 행의 전체 판정과 함께 적는 것. `split_whole`은 그것을 「판정 불가(읽기 갈림)」으로
  덮어쓴다(5.4절)
- `hand_over`: 뒤 실험에 넘기는 칸. 없으면 docs/21 §6.2의 「SPK-1이 넘길 칸 없이 끝났을 때의 경로」

함수들은 필수 칸 58개의 `Found`를 모두 받는다. 하나라도 없으면 ValueError다. 돌리지 않은 칸도
NOT RUN으로 적어 넣는다. 상태들이 서로 모순되지 않는지는 여기서 보지 않는다(`stages.conflicts`).

문서가 비워 둔 것과 여기서 정한 것:

- 단계 3·4의 OL-1 칸은 미분 방식 하나로만 돈다. 필수 칸의 이름에는 방식 대신 `OL1_ONE`을 쓰고
  실제로 돈 칸은 `Found.cell`에 남는다.
- 판정 세계의 INVALID는 NOT RUN으로 센다(5.3절의 표). 다시 돌 것인지는 `stages.py`가 본다.
- 「진행 중」: 행 1은 돌아야 하는 단계 2의 칸이나 OL-1 측정이 남았을 때, 다른 행은 NOT RUN이나 되풀이
  대기인 칸이 남았을 때 붙는다(5.3절). OL-1 측정이 남았으면 행 3에도 붙는다(5.2절의 「예산」). 다시 잴
  필수 칸(`Found.unmeasured`)이 있으면 어느 행이든 붙는다.
- 「발산」과 「발산 미확인」은 판정 세계의 판정에 붙은 것만 센다.
- 순서 9(원능력 측정 없음)는 끝난 판정이 아니다. 최종 상태는 5.3절의 표대로 판정 불가이지만, 다시 잴
  때까지 그 칸의 일이 남은 것으로 본다(`Found.unmeasured`, `remaining`). 되풀이의 판정이 순서 9여도
  같고 그동안 되풀이가 끝난 것으로 세지 않는다. `left`에는 넣지 않는다.
- 넘길 칸이 보여도 그 기반의 같은 단계나 앞 단계의 전 층 칸에 되풀이가 남아 있으면 기다린다
  (toy_world_spec.md 9.2절의 「되풀이가 끝나기 전에는 넘기지 않는다」). 고르는 순서가 앞선 전 층 칸이
  닫히지 않았을 때도 넘기지 않는다: 돌아야 하는데 NOT RUN, 고치지 못한 INVALID, 다시 측정.
- 돌리지 않아도 되는 칸을 돌려 예비 성공이 나왔으면 그 되풀이가 끝날 때까지 「넘길 칸 없음」이 아니다.
- 읽기 갈림으로 덮어쓴 전체에는 행이 없다. 순서대로 낸 판정과 성공 문구는 `ordered`에 옮겨 적는다.
"""

from __future__ import annotations

import dataclasses
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from experiments.p1.spk1.common import ids
from experiments.p1.spk1.judge import rules
from experiments.p1.spk1.judge.cell import Cell
from experiments.p1.spk1.judge.rules import INVALID, MIDDLE, NOT_RUN, REFUTED, SUCCESS, UNDECIDED
from experiments.p1.spk1.judge.tables import BASE_NAMES

# --- 필수 칸(5.2절) -------------------------------------------------------------------------

FULL_SITES = {ids.SITE_DOWN_ALL_R8: "전 층 r8", "down-all-r4": "전 층 r4", "down-all-r16": "전 층 r16"}
VARIANT_SITES = {"down-every5-r16": "매 5층 r16", "all7-r8": "7행렬 r8"}
SITE_NAMES = {**FULL_SITES, **VARIANT_SITES}

UNTRAINED, OL1_FIRST, OL1_SECOND = ids.WRITE_METHODS
OL1_ONE = "ol1-one"  # 단계 3·4의 「미분 방식 하나」
WRITE_NAMES = {
    UNTRAINED: "학습 없는 쓰기",
    OL1_FIRST: "OL-1 소규모의 1차 근사",
    OL1_SECOND: "OL-1 소규모의 2차 미분",
    OL1_ONE: "OL-1 소규모(미분 방식 하나)",
}
AUGMENTATION_NAMES = {"none": "없음", "b": "(나)", "c": "(다)"}

LAST_STAGE = 4
STEPS, OL1_STEPS, OPTIONAL_OL1_STEP = (1, 3, 10), (1, 3), 10
_R8 = (ids.SITE_DOWN_ALL_R8,)
# 5.2절의 표의 행: (단계, 자리들, 쓰기 방식들, 증강, k들). 값의 순서도 표의 것이다.
ROWS = (
    (1, _R8, (UNTRAINED,), "none", STEPS),
    (2, ("down-all-r4", "down-all-r16"), (UNTRAINED,), "none", STEPS),
    (2, tuple(VARIANT_SITES), (UNTRAINED,), "none", STEPS),
    (2, _R8, (OL1_FIRST, OL1_SECOND), "none", OL1_STEPS),
    (3, _R8, (UNTRAINED,), "b", STEPS),
    (3, _R8, (OL1_ONE,), "b", OL1_STEPS),
    (4, _R8, (UNTRAINED,), "c", STEPS),
    (4, _R8, (OL1_ONE,), "c", OL1_STEPS),
)


@dataclass(frozen=True)
class Place:
    stage: int
    row: int  # 5.2절 표의 행
    value: int  # 행 안의 값의 순서


def _required() -> dict[Cell, Place]:
    found = {}
    for row, (stage, sites, methods, augmentation, steps) in enumerate(ROWS):
        values = [(site, method) for site in sites for method in methods]
        for value, (site, method) in enumerate(values):
            for base in ids.BASES:
                for k in steps:
                    found[Cell(base, k, site, augmentation, method)] = Place(stage, row, value)
    return found


REQUIRED_CELLS = _required()


def slot(cell: Cell) -> Cell | None:
    """이 칸이 채우는 필수 칸. 필수 칸이 아니면 None이다."""
    if cell.augmentation != "none" and cell.write_method in (OL1_FIRST, OL1_SECOND):
        cell = dataclasses.replace(cell, write_method=OL1_ONE)
    return cell if cell in REQUIRED_CELLS else None


def pair_of(cell: Cell) -> Cell | None:
    """선택 칸의 짝인 필수 칸: 같은 설정의 k = 1."""
    return slot(dataclasses.replace(cell, k=OL1_STEPS[0]))


def is_optional(cell: Cell) -> bool:
    """생략할 수 있는 칸 가운데 OL-1의 k = 10. 전체 판정에 넣지 않는다."""
    return (
        cell.write_method != UNTRAINED
        and cell.k == OPTIONAL_OL1_STEP
        and pair_of(cell) is not None
    )


def stage_of(cell: Cell) -> int:
    """필수 칸이나 선택 칸의 단계."""
    return REQUIRED_CELLS[pair_of(cell) if is_optional(cell) else slot(cell)].stage


def is_full(cell: Cell) -> bool:
    return cell.site in FULL_SITES


def is_rank_or_site(cell: Cell) -> bool:
    """단계 2의 rank의 칸 12개와 자리의 칸 12개."""
    return cell.site != ids.SITE_DOWN_ALL_R8


def order_of(cell: Cell) -> tuple[int, int, int, int]:
    """넘기는 칸을 고르는 순서: 단계, k, 표의 행, 행 안의 값(toy_world_spec.md 9.2절)."""
    place = REQUIRED_CELLS[slot(cell)]
    return place.stage, cell.k, place.row, place.value


def name(cell: Cell) -> str:
    """성공 문구가 적어야 하는 것 전부: 단계, 기반, 자리와 rank, 쓰기 방식, 증강, k."""
    return (
        f"단계 {stage_of(cell)}, {BASE_NAMES[cell.base]}, "
        f"{SITE_NAMES[cell.site]}, {WRITE_NAMES[cell.write_method]}, "
        f"증강 {AUGMENTATION_NAMES[cell.augmentation]}, k = {cell.k}"
    )


# --- 칸의 최종 상태(5.3절) --------------------------------------------------------------------

CONFIRMED = "확인된 성공"
STATE_KINDS = (CONFIRMED, REFUTED, MIDDLE, UNDECIDED, NOT_RUN)
AT_BASE_CTX = "판정 불가(base·ctx)"
UNMEASURED = rules.JUDGEMENTS[9]  # 저장한 가지로 perplexity를 잰 뒤 표를 다시 적용한다
PENDING = "되풀이 대기"
NOT_REPEATED = "되풀이에서 성공하지 못함"

# 판정 세계나 되풀이 세계를 돌려 얻을 수 있는 판정과, 돌리지 않고 적는 판정
FROM_WORLDS = {*rules.JUDGEMENTS.values(), rules.SPLIT_READING, UNDECIDED, NOT_RUN}
RULED = (rules.AT_CALIBRATION, AT_BASE_CTX)
FLAGS = {
    rules.PPL_FAILED, rules.NAME_ONLY, rules.MANY_DIVERGED, rules.MANY_UNSEEN, rules.BOUNDARY,
    rules.UNSTABLE,
}  # fmt: skip


@dataclass(frozen=True)
class State:
    kind: str
    note: str | None = None

    @property
    def text(self) -> str:
        return self.kind if self.note is None else f"{self.kind}({self.note})"

    @property
    def open(self) -> bool:
        """NOT RUN이나 되풀이 대기."""
        return self.kind == NOT_RUN or self.note == PENDING


def _reason(judgement: str) -> str | None:
    """`판정 불가(표본)` → `표본`."""
    return judgement[len(UNDECIDED) + 1 : -1] or None


def final_state(judged: str = NOT_RUN, repeated: str = NOT_RUN) -> State:
    """판정 세계의 판정과 되풀이의 판정에서 최종 상태 하나. NOT RUN은 「없음」이다."""
    if judged not in FROM_WORLDS and judged not in RULED:
        raise ValueError(f"not a judgement of a cell: {judged!r}")
    if repeated not in FROM_WORLDS:
        raise ValueError(f"not a judgement of a repeat: {repeated!r}")
    kind = rules.kind_of(judged)
    if kind == INVALID:
        return State(NOT_RUN, INVALID)
    if kind == UNDECIDED:
        return State(UNDECIDED, _reason(judged))
    if kind != SUCCESS:
        return State(kind)
    again = rules.kind_of(repeated)
    if again == SUCCESS:
        return State(CONFIRMED)
    if again in (REFUTED, MIDDLE):
        return State(MIDDLE, NOT_REPEATED)
    if again == UNDECIDED:
        return State(UNDECIDED, "되풀이" + (f": {why}" if (why := _reason(repeated)) else ""))
    return State(UNDECIDED, PENDING)


@dataclass(frozen=True)
class Found:
    """칸 하나에서 얻은 것. `flags`는 판정 세계의 판정에 붙은 표시의 이름이다."""

    cell: Cell
    judged: str = NOT_RUN
    repeated: str = NOT_RUN
    flags: tuple[str, ...] = ()

    def __post_init__(self):
        final_state(self.judged, self.repeated)
        if unknown := set(self.flags) - FLAGS:
            raise ValueError(f"not a flag of a cell: {sorted(unknown)}")

    @property
    def state(self) -> State:
        return final_state(self.judged, self.repeated)

    @property
    def confirmed(self) -> bool:
        return self.state.kind == CONFIRMED

    @property
    def was_repeated(self) -> bool:
        """되풀이의 판정이 났는가. `tables.repeat_record`의 `repeated_cells`와 같은 뜻이다."""
        return rules.kind_of(self.repeated) not in (INVALID, NOT_RUN)

    @property
    def unmeasured(self) -> bool:
        """판정이나 되풀이의 판정이 순서 9라 다시 재야 하는가."""
        return UNMEASURED in (self.judged, self.repeated if self.judged == SUCCESS else None)

    @property
    def repeat_left(self) -> bool:
        """예비 성공의 되풀이가 끝나지 않았는가."""
        return self.state.note == PENDING or (self.judged == SUCCESS and self.unmeasured)


def table(records: Iterable[Found]) -> dict[Cell, Found]:
    """필수 칸 -> `Found`, 5.2절의 순서. 58개가 꼭 하나씩 있어야 한다."""
    found: dict[Cell, Found] = {}
    for record in records:
        place = slot(record.cell)
        if place is None:
            raise ValueError(f"not a required cell: {record.cell}")
        if place in found:
            raise ValueError(f"two records of one required cell: {name(record.cell)}")
        found[place] = record
    if missing := [name(cell) for cell in REQUIRED_CELLS if cell not in found]:
        raise ValueError(f"{len(missing)} required cells have no record, the first is {missing[0]}")
    return {cell: found[cell] for cell in REQUIRED_CELLS}


# --- 남은 것 ----------------------------------------------------------------------------------


def confirmed_through(found: Mapping[Cell, Found], stage: int) -> bool:
    """그 단계까지 자리가 전 층인 필수 칸에 확인된 성공이 있는가."""
    return any(
        found[cell].confirmed and is_full(cell) and place.stage <= stage
        for cell, place in REQUIRED_CELLS.items()
    )


def gate_passed(found: Mapping[Cell, Found], base: str) -> bool:
    """보정 단계의 관문에 걸린 기반의 칸이 아닌가."""
    return all(
        record.judged != rules.AT_CALIBRATION
        for cell, record in found.items()
        if cell.base == base
    )


def is_due(found: Mapping[Cell, Found], cell: Cell) -> bool:
    """5.2절의 시작 조건으로 보아 돌아야 하는 칸인가.

    단계 2는 언제나 돌고(rank와 자리의 칸은 단계 1에 확인된 성공이 없을 때), 단계 3과 4는 앞 단계의
    전 층 칸에 확인된 성공이 없을 때 돈다.
    """
    stage = REQUIRED_CELLS[cell].stage
    if stage == 2:
        return not (is_rank_or_site(cell) and confirmed_through(found, 1))
    return not confirmed_through(found, stage - 1)


def left(found: Mapping[Cell, Found], *, measured: bool) -> tuple[list[Cell], bool]:
    """5.2절에서 돌아야 하는데 끝나지 않은 (칸들, OL-1의 메모리·처리량 측정).

    「진행 중」이 이것과 다시 잴 칸(`Found.unmeasured`)을 따른다(5.3절). 다시 잴 칸은 여기에 없다.
    돌리지 않고 판정 불가로 적는 칸은 남은 것이 아니다.
    """
    cells = [cell for cell in REQUIRED_CELLS if is_due(found, cell) and found[cell].state.open]
    passed = any(gate_passed(found, base) for base in ids.BASES)
    return cells, passed and not measured


def remaining(found: Mapping[Cell, Found], *, measured: bool) -> tuple[list[Cell], bool]:
    """할 일이 남은 (칸들, OL-1의 메모리·처리량 측정). 모두 비어야 등록한 단계가 끝난 것이다.

    `left`에 더해 다시 측정할 칸과, 돌리지 않아도 되지만 돌려서 되풀이나 다시 돌기가 남은 칸이 든다.
    """
    due, measurement = left(found, measured=measured)
    cells = [
        cell
        for cell, record in found.items()
        if cell in due or record.judged == INVALID or record.unmeasured or record.repeat_left
    ]
    return cells, measurement


# --- 전체 판정(5.3절) -------------------------------------------------------------------------

WHOLE = {
    1: "성공(장난감 세계, 일차 확인)",
    2: "자리 변형에서만 성공(장난감 세계, 일차 확인)",
    3: "반증(장난감 세계)",
    4: "중간",
    5: "판정 불가",
}
IN_PROGRESS = "진행 중"
VARIANT_MARK = "가지의 자리를 바꾼 변형에서"
OL1_MARK = "바깥 loop로 학습한 쓰기에서"
STAGE_MARKS = {
    3: "일반 증강 아래에서",
    4: "생성기의 템플릿 지식을 쓴 쓰기 증강 아래에서",
}
PROPOSE_SITE = "설계 D-51의 (i)을 바꾸자는 제안으로 사용자에게 올린다"
SEVEN_MATRICES = "7행렬의 칸은 어느 행렬의 쓰기가 이득을 냈는지 가르지 못한다"


def success_marks(cell: Cell) -> list[str]:
    """성공 문구에 붙이는 표시. 해당하는 것을 모두 붙인다."""
    marks = [] if is_full(cell) else [VARIANT_MARK]
    if cell.write_method != UNTRAINED:
        marks.append(OL1_MARK)
    stage = REQUIRED_CELLS[slot(cell)].stage
    return [*marks, STAGE_MARKS[stage]] if stage in STAGE_MARKS else marks


def row_of(found: Mapping[Cell, Found]) -> int:
    """위에서부터 처음 맞는 행."""
    confirmed = [cell for cell, record in found.items() if record.confirmed]
    kinds = {record.state.kind for record in found.values()}
    if any(map(is_full, confirmed)):
        return 1
    if confirmed:
        return 2
    if kinds == {REFUTED}:
        return 3
    return 4 if MIDDLE in kinds else 5


def _counts(records: Iterable[Found]) -> dict[str, int]:
    kinds = Counter(record.state.kind for record in records)
    return {kind: kinds[kind] for kind in STATE_KINDS}


def _repeats(found: Mapping[Cell, Found]) -> dict[int, dict[str, int]]:
    """단계마다 되풀이한 칸의 수와 그 가운데 다시 성공한 칸의 수. 되풀이의 결과 파일의 두 수와 같은 뜻이다."""
    again = [cell for cell, record in found.items() if record.was_repeated]
    return {
        stage: {
            "repeated": sum(REQUIRED_CELLS[cell].stage == stage for cell in again),
            "succeeded": sum(
                REQUIRED_CELLS[cell].stage == stage and found[cell].repeated == SUCCESS
                for cell in again
            ),
        }
        for stage in range(1, LAST_STAGE + 1)
    }


def whole(records: Iterable[Found], *, measured: bool, optional: Iterable[Found] = ()) -> dict:
    """SPK-1 전체의 판정과 함께 적는 것.

    `measured`는 OL-1 소규모의 메모리·처리량 측정이 끝났는가다. `optional`(OL-1의 k = 10)은 그대로
    적기만 하고 어느 값에도 넣지 않는다.
    """
    found, optional = table(records), list(optional)
    if wrong := [one.cell for one in optional if not is_optional(one.cell)]:
        raise ValueError(f"not an optional cell: {wrong[0]}")
    row = row_of(found)
    cells, measurement = left(found, measured=measured)
    waiting = [c for c in cells if REQUIRED_CELLS[c].stage == 2] if row == 1 else cells
    unmeasured = any(record.unmeasured for record in found.values())
    in_progress = bool(waiting) or measurement or unmeasured
    successes = [
        record.cell
        for cell, record in found.items()
        if record.confirmed and is_full(cell) == (row == 1)
    ]
    notes = []
    if row == 2:
        notes.append(PROPOSE_SITE)
        if any(cell.site == "all7-r8" for cell in successes):
            notes.append(SEVEN_MATRICES)
    flags = Counter(flag for record in found.values() for flag in set(record.flags))
    return {
        "row": row,
        "judgement": WHOLE[row],
        "in_progress": in_progress,
        "text": f"{WHOLE[row]}, {IN_PROGRESS}" if in_progress else WHOLE[row],
        "successes": [{"cell": name(c), "marks": success_marks(c)} for c in successes],
        "notes": notes,
        "states_by_base": {
            base: _counts(r for cell, r in found.items() if cell.base == base) for base in ids.BASES
        },
        "states_of_full_sites": _counts(r for cell, r in found.items() if is_full(cell)),
        "flagged": {f: flags[f] for f in (rules.MANY_DIVERGED, rules.MANY_UNSEEN)},
        "repeats": _repeats(found),
        "left": {"cells": [name(cell) for cell in cells], "ol1_measurement": measurement},
        "states": {name(record.cell): record.state.text for record in found.values()},
        "optional": [
            {"cell": dataclasses.asdict(one.cell), "judged": one.judged} for one in optional
        ],
    }


# --- 전체 판정의 읽기 갈림(5.4절) ----------------------------------------------------------------


def split_whole(found: Mapping, first: rules.Reading, second: rules.Reading) -> dict:
    """순서대로 낸 전체 판정(`whole`의 결과)을 「판정 불가(읽기 갈림)」으로 덮어쓴다.

    다른 판정으로는 바꾸지 못한다. 표에 행을 더하지 않으므로 `row`는 None이다.
    """
    for reading in (first, second):
        if not isinstance(reading.text, str) or not reading.text.strip():
            raise ValueError("a reading has its text")
        if reading.judgement not in WHOLE.values():
            raise ValueError(f"not a judgement of the whole: {reading.judgement!r}")
    if first.text.strip() == second.text.strip() or first.judgement == second.judgement:
        raise ValueError("two different readings with two different judgements are required")
    if found["judgement"] not in (first.judgement, second.judgement):
        raise ValueError(f"one of the readings gives {found['judgement']!r}, the ordered judgement")
    split = rules.SPLIT_READING
    return {
        **found,
        "row": None,
        "judgement": split,
        "text": f"{split}, {IN_PROGRESS}" if found["in_progress"] else split,
        "successes": [],
        "notes": [],
        "split_readings": [dataclasses.asdict(first), dataclasses.asdict(second)],
        "ordered": {
            name: found[name] for name in ("row", "judgement", "text", "successes", "notes")
        },
    }


# --- 넘기는 칸(6절, toy_world_spec.md 9.2절) ----------------------------------------------------

BASE_UNKNOWN = "기반 확정을 기다림"
STAGES_LEFT = "등록한 단계가 끝나지 않음"
REPEATS_LEFT = "되풀이가 끝나기를 기다림"
WHOLE_SPLIT = "넘기지 않음(전체 판정이 읽기 갈림)"
HANDED = "넘긴다"
NOTHING = "넘길 칸 없음"
PATH = "SPK-1이 넘길 칸 없이 끝났을 때의 경로"
NO_BRANCH = f"{NOT_RUN}(SPK-1에 넘길 가지가 없음)"
NO_BRANCH_IN_BASE = f"{NOT_RUN}(그 기반에 넘길 가지 없음)"


def check_base(base: str | None) -> None:
    """뒤 실험이 쓰는 기반. 정해지지 않았으면 None이다."""
    if base is not None and base not in ids.BASES:
        raise ValueError(f"{base!r} is not one of the two bases: it needs a new registration")


def _first(found: Mapping[Cell, Found], base: str, *, full: bool) -> Cell | None:
    confirmed = [
        record.cell
        for cell, record in found.items()
        if cell.base == base and is_full(cell) == full and record.confirmed
    ]
    return min(confirmed, key=order_of, default=None)


def _unclosed(found: Mapping[Cell, Found], cell: Cell) -> bool:
    """돌아야 하는데 NOT RUN이거나, 고치지 못한 INVALID거나, 다시 측정이 남았다."""
    record = found[cell]
    waiting = record.judged == NOT_RUN and is_due(found, cell)
    return waiting or record.judged in (INVALID, UNMEASURED)


def hand_over(
    records: Iterable[Found], base: str | None, *, measured: bool, split: bool = False
) -> dict:
    """`base`(뒤 실험이 쓰는 기반)에서 넘기는 칸. 다른 기반의 칸이나 자리 변형의 칸은 넘기지 않는다.

    `variant`는 사용자가 설계 D-51의 (i)을 바꾸기로 정하면 넘길 자리 변형의 칸이다. `split`은 전체
    판정을 읽기 갈림으로 덮어썼는가다. 그러면 아무것도 넘기지 않는다(5.4절).
    """
    check_base(base)
    found = table(records)
    result = {"base": base, "result": BASE_UNKNOWN, "cell": None, "variant": None, "path": None}
    if split:
        return {**result, "result": WHOLE_SPLIT}
    if base is None:
        return result
    chosen = _first(found, base, full=True)
    if chosen is not None:
        full, at = [c for c in found if c.base == base and is_full(c)], order_of(chosen)
        if any(_unclosed(found, cell) for cell in full if order_of(cell) < at):
            return {**result, "result": STAGES_LEFT}
        if any(found[cell].repeat_left for cell in full if order_of(cell)[0] <= at[0]):
            return {**result, "result": REPEATS_LEFT}
        return {**result, "result": HANDED, "cell": chosen}
    due, _ = left(found, measured=measured)
    if any(r.repeat_left for cell, r in found.items() if cell.base == base and cell not in due):
        return {**result, "result": REPEATS_LEFT}
    if any(remaining(found, measured=measured)):
        return {**result, "result": STAGES_LEFT}
    return {
        **result,
        "result": NOTHING,
        "variant": _first(found, base, full=False),
        "path": path_without_branch(found, base, measured=measured),
    }


def path_without_branch(found: Mapping[Cell, Found], base: str, *, measured: bool) -> dict:
    """docs/21 §6.2의 「SPK-1이 넘길 칸 없이 끝났을 때의 경로」: 항목 번호 -> 대상마다의 상태."""
    from experiments.p1.spk1.judge import stages  # stages가 이 모듈을 import한다

    row = row_of(found)
    elsewhere = sorted({BASE_NAMES[c.base] for c, r in found.items() if r.confirmed and is_full(c)})
    if elsewhere:
        reading = NO_BRANCH_IN_BASE
        statement = f"전체 판정은 다른 기반({', '.join(elsewhere)})에서의 성공이다"
    else:
        reading = "FAIL이나 NOT RUN(docs/21 §2.5의 「spike 반증」 행)"
        statement = f"전체 판정은 {WHOLE[row]}이다"
    return {
        "name": PATH,
        "base": base,
        "statement": statement,
        "needs": "사용자에게 바로 보고한다. 아래는 사용자가 P1a를 계속하기로 정했을 때의 상태다",
        "items": {
            "1": {
                "SPK-2의 손실 검증과 그것에 기대는 지표": NO_BRANCH,
                "SPK-2의 서명 비교, 문자열 라우팅, 추출기의 재현율": "돈다",
                "SPK-3": NO_BRANCH,
                "SPK-5": NO_BRANCH,
                "SPK-7": NO_BRANCH,
            },
            "2": {
                "P1-T27의 완료 판정": "NOT RUN과 사유의 기록으로 채운다",
                "D-83의 증강 단계": "정해지지 않음",
            },
            "3": {"P1-T18": "Sleep을 기제로만 구현한다. 공고화의 효과를 주장하지 않는다"},
            "4": {
                "UJ1 E2E의 쓰기": "runtime의 공통 쓰기 규칙(LD-6)으로 돈다. 쓰기 능력의 성공을 "
                "주장하지 않고 SPK-1의 전체 판정을 함께 적는다"
            },
            "5": {"L1": reading, "L2": reading},
            "6": {"SPK-1 자신의 dev 세계 되풀이": stages.dev_repeats(found.values(), base)["result"]},
            "7": {
                "OL-1 본 학습의 방식": "측정 결과로 정한다"
                if measured
                else "1차 근사(근거 없는 기본값)"
            },
        },
    }

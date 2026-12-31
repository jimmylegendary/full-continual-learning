"""정보를 읽지 않고 맞히는 알려진 길들을 문턱에 견준다(docs/18 §3.6).

- `question-color`: 정답이 질문에 낱말로 나오는 transfer 문항이 0이다. 세계 하나에서도 판정한다
- `form-hold`: 꼴만 보고 보류하는 규칙 넷과 그 합(`any`)마다, 되묻기 문항을 보류한 몫에서 답할 수 있는
  문항을 보류한 몫을 뺀 차가 `HOLD_MAX` 이하다. 두 쪽을 같은 몫으로 보류하는 규칙은 지름길이 아니다
- `form-share`: over2 칸 둘에서 질문의 꼴의 묶음 여덟마다 되묻기의 몫이 `SHARE_MIN`~`SHARE_MAX`다. 앞의
  칸들은 값만 낸다
- `piece-hold-cues`: 6칸 모두에서 조각 단위 보류 표지 다섯(`twice`, `name_first`, `once`,
  `never_alone`, `any`)의 차가 `PIECE_HOLD_MAX`(0.20) 미만이다(`PIECE_HOLD_WARN`=0.10은 경고)
- `color-option-balance`: 색마다 `offered >= COLOR_MIN_OFFERED`(30)이면 정답 몫이
  `COLOR_SHARE_MIN`~`COLOR_SHARE_MAX`(0.15~0.35) 안이다. 미만이면 미판정(`REPORT`)이다

`question-color` 밖의 넷은 dev 세계 `SHORTCUT_WORLDS`개 이상을 합친 모집단에서만 판정한다. 몇 세계인지는
부르는 쪽이 보고 `judged`로 준다. 받는 것은 세계가 아니라 세계마다의 수(`limits.of_world`)다. 비교는
분수로 한다. 판정하는데 모집단이 비었거나 칸이 빠졌거나 몫을 재지 못했으면 PASS가 아니라 FAIL이고 무엇이
비었는지 적는다.

통과는 이 다섯이 문턱 안이라는 뜻뿐이다. 다른 길이 있는지는 말하지 않는다.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from fractions import Fraction

from fcl.bench.audit.limits import ANY, BUNDLES, HOLD_RULES, PIECE_HOLD_CUES
from fcl.bench.audit.report import FAIL, PASS, REPORT, Check
from fcl.contracts import files, vocab

SHORTCUTS = (
    "question-color", "form-hold", "form-share", "piece-hold-cues", "color-option-balance",
)
SHORTCUT_WORLDS = 20  # form-hold와 form-share 등을 판정하는 데 드는 dev 세계의 수. 몫의 표가 스무 줄이다
# L3의 기준 0.40은 우연 0.25에서 (0.40 - 0.25) / (1 - 0.25) = 0.20만큼 위다. 차는 우연이 0이므로 같은
# 엄하기가 0.20이다
HOLD_MAX = Fraction(20, 100)
# 되묻기가 모든 꼴에 고르면 10/66 = 0.15다
SHARE_MIN, SHARE_MAX = Fraction(8, 100), Fraction(24, 100)
SHARE_CELLS = tuple(cell for cell in files.CELLS if cell.endswith("/over2"))
PIECE_HOLD_MAX = Fraction(20, 100)  # 조각 단위 보류 표지의 차는 0.20 미만
PIECE_HOLD_WARN = Fraction(10, 100)  # 0.10 이상은 경고 표기
COLOR_MIN_OFFERED = 30
COLOR_SHARE_MIN, COLOR_SHARE_MAX = Fraction(15, 100), Fraction(35, 100)


def _add(rows: Sequence):
    """모양이 같은 표들의 합. 하나라도 null이면 재지 못한 것이다."""
    if any(row is None for row in rows):
        return None
    if isinstance(rows[0], Mapping):
        return {name: _add([row[name] for row in rows]) for name in rows[0]}
    return sum(rows)


def _ratio(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def _nonnegative_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _count_row(
    row: object, fields: Sequence[str], path: str, errors: list[str], *, total: str | None = None
) -> dict[str, int] | None:
    if not isinstance(row, Mapping):
        errors.append(f"{path}: is not a mapping")
        return None
    counts = {}
    valid = True
    for field in fields:
        field_path = f"{path}.{field}"
        if field not in row:
            errors.append(f"{field_path}: missing")
            valid = False
        elif not _nonnegative_int(row[field]):
            errors.append(f"{field_path}: expected a non-negative int")
            valid = False
        else:
            counts[field] = row[field]
    if valid and total is not None:
        for field, count in counts.items():
            if count > counts[total]:
                errors.append(f"{path}.{field}: {count} > {total} {counts[total]}")
                valid = False
    return counts if valid else None


def _count_table(row: object, fields: Mapping | tuple[str, ...], path: str, errors: list[str]):
    if not isinstance(fields, Mapping):
        total = "items" if "items" in fields else None
        return _count_row(row, fields, path, errors, total=total)
    if not isinstance(row, Mapping):
        errors.append(f"{path}: is not a mapping")
        return None
    return {
        name: _count_table(row.get(name), shape, f"{path}.{name}", errors)
        for name, shape in fields.items()
    }


def _question_color(cells: Mapping) -> tuple[dict, list[str], list[str]]:
    """(칸마다의 값, 문턱을 넘은 것, 비어 있는 것)."""
    value, over, empty = {}, [], []
    for cell, told in cells.items():
        items, found = told["gold_in_question"]["items"], told["gold_in_question"]["found"]
        value[cell] = {"found": found, "items": items, "share": _ratio(found, items)}
        if not items:
            empty.append(f"{cell}: no transfer items")
        elif found:
            over.append(f"{cell}: {found}/{items} transfer items say their gold, over 0")
    return value, over, empty


def _form_hold(cells: Mapping) -> tuple[dict, list[str], list[str]]:
    value, over, empty = {}, [], []
    for cell, told in cells.items():
        value[cell] = {}
        for rule in (*HOLD_RULES, ANY):
            row = told["form_hold_rules"][rule]
            ask, known = row["ask_back"], row["answerable"]
            lost = [f"{cell}: no {side} items" for side, n in row.items() if not n["items"]]
            gap = None if lost else (
                Fraction(ask["held"], ask["items"]) - Fraction(known["held"], known["items"])
            )  # fmt: skip
            shown = None if gap is None else round(float(gap), 4)
            value[cell][rule] = {**row, "difference": shown}
            empty += [line for line in lost if line not in empty]
            if gap is not None and gap > HOLD_MAX:
                over.append(
                    f"{cell} {rule}: {ask['held']}/{ask['items']} - "
                    f"{known['held']}/{known['items']} = {float(gap):.4f} > {float(HOLD_MAX):.2f}"
                )
    return value, over, empty


def _form_share(cells: Mapping) -> tuple[dict, list[str], list[str]]:
    value, over, empty = {}, [], []
    for cell, told in cells.items():
        shares, judged = told["form_share"], cell in SHARE_CELLS
        if shares is None:
            value[cell] = None
            if judged:
                empty.append(f"{cell}: the forms of the items are not known")
            continue
        value[cell] = {}
        for bundle in BUNDLES:
            items, asks = shares[bundle]["items"], shares[bundle]["ask_back"]
            value[cell][bundle] = {"ask_back": asks, "items": items, "share": _ratio(asks, items)}
            if not judged:
                continue
            if not items:
                empty.append(f"{cell} {bundle}: no items")
            elif not SHARE_MIN <= Fraction(asks, items) <= SHARE_MAX:
                over.append(
                    f"{cell} {bundle}: {asks}/{items} = {asks / items:.4f} is not in "
                    f"{float(SHARE_MIN):.2f}..{float(SHARE_MAX):.2f}"
                )
    return value, over, empty


def _piece_hold_cue_inputs(
    found: Sequence[Mapping],
) -> tuple[list[dict[str, dict | None]], dict[str, list[str]]]:
    """Validate raw per-world cue rows before `_add` can hide or trip on a missing key."""
    normalized, invalid = [], {}
    fields = ("items", *PIECE_HOLD_CUES)
    for world_number, world in enumerate(found, start=1):
        cells = world.get("cells")
        per_world = {}
        if not isinstance(cells, Mapping):
            invalid.setdefault("*", []).append(f"world {world_number}: cells is not a mapping")
            normalized.append(per_world)
            continue
        for cell in files.CELLS:
            if cell not in cells:
                invalid.setdefault(cell, []).append(f"world {world_number} {cell}: cell is missing")
                continue
            told = cells[cell]
            if not isinstance(told, Mapping):
                invalid.setdefault(cell, []).append(
                    f"world {world_number} {cell}: cell is not a mapping"
                )
                continue
            cues = told.get("piece_hold_cues")
            errors = []
            value = {}
            if not isinstance(cues, Mapping):
                errors.append(f"world {world_number} {cell}: piece_hold_cues is not a mapping")
            else:
                for side in ("ask_back", "answerable"):
                    value[side] = _count_row(
                        cues.get(side), fields,
                        f"world {world_number} {cell} piece_hold_cues.{side}", errors, total="items",
                    )
            if errors:
                per_world[cell] = None
                invalid.setdefault(cell, []).extend(errors)
            else:
                # Project only the fields that define the metric. Extra metadata must not
                # make recursive aggregation depend on which world supplied the first row.
                per_world[cell] = value
        normalized.append(per_world)
    return normalized, invalid


def _piece_hold_cues(
    cells: Mapping, input_errors: Mapping[str, Sequence[str]] | None = None
) -> tuple[dict, list[str], list[str], list[str]]:
    value, over, empty, warn = {}, [], [], []
    for cell, told in cells.items():
        if input_errors and cell in input_errors:
            value[cell] = None
            empty.extend(input_errors[cell])
            continue
        cues = told.get("piece_hold_cues")
        if cues is None:
            value[cell] = None
            empty.append(f"{cell}: piece hold cues are not known")
            continue
        ask, known = cues["ask_back"], cues["answerable"]
        lost = [f"{cell}: no {side} items" for side, row in cues.items() if not row["items"]]
        empty += [line for line in lost if line not in empty]
        value[cell] = {}
        for rule in PIECE_HOLD_CUES:
            gap = None if lost else (
                Fraction(ask[rule], ask["items"]) - Fraction(known[rule], known["items"])
            )  # fmt: skip
            shown = None if gap is None else round(float(gap), 4)
            is_warn = gap is not None and gap >= PIECE_HOLD_WARN
            value[cell][rule] = {
                "ask_back": {"items": ask["items"], "held": ask[rule]},
                "answerable": {"items": known["items"], "held": known[rule]},
                "difference": shown,
                "warn": is_warn,
            }
            if is_warn:
                warn.append(f"{cell} {rule}: {float(gap):.4f} >= {float(PIECE_HOLD_WARN):.2f}")
            if gap is not None and gap >= PIECE_HOLD_MAX:
                over.append(
                    f"{cell} {rule}: {ask[rule]}/{ask['items']} - "
                    f"{known[rule]}/{known['items']} = {float(gap):.4f} >= {float(PIECE_HOLD_MAX):.2f}"
                )
    return value, over, empty, warn


def _color_option_balance(
    found: Sequence[Mapping],
) -> tuple[dict, list[str], list[str], list[str]]:
    if not found:
        return {}, [], [], []
    empty = []
    for world_number, world in enumerate(found, start=1):
        rows = world.get("color_option_balance")
        if not isinstance(rows, Mapping):
            empty.append(f"world {world_number}: color_option_balance is not a mapping")
            continue
        for color in sorted(rows.keys() - set(vocab.COLORS), key=repr):
            empty.append(f"world {world_number} {color}: unregistered color")
        for color in vocab.COLORS:
            if color not in rows:
                empty.append(f"world {world_number} {color}: color option row is missing")
                continue
            _count_row(
                rows[color], ("offered", "gold"), f"world {world_number} {color}", empty,
                total="offered",
            )
    if empty:
        return {}, [], empty, []

    colors: dict[str, dict] = {}
    over, empty, under = [], [], []
    for color in vocab.COLORS:
        offered = sum(world["color_option_balance"][color]["offered"] for world in found)
        gold = sum(world["color_option_balance"][color]["gold"] for world in found)
        colors[color] = {"offered": offered, "gold": gold, "share": _ratio(gold, offered)}
        if offered < COLOR_MIN_OFFERED:
            under.append(f"{color}: offered {offered} < {COLOR_MIN_OFFERED}")
        elif not COLOR_SHARE_MIN <= Fraction(gold, offered) <= COLOR_SHARE_MAX:
            over.append(
                f"{color}: {gold}/{offered} = {gold / offered:.4f} is not in "
                f"{float(COLOR_SHARE_MIN):.2f}..{float(COLOR_SHARE_MAX):.2f}"
            )
    return colors, over, empty, under


_RULES = {
    "question-color": (
        "gold_in_question", _question_color, "0 transfer items whose gold is a word of the question",
    ),
    "form-hold": (
        "form_hold_rules", _form_hold,
        "share of held ask-back items minus share of held answerable items <= "
        f"{float(HOLD_MAX):.2f} for each rule and any of them, "
        f"over {SHORTCUT_WORLDS} or more dev worlds",
    ),
    "form-share": (
        "form_share", _form_share,
        f"{float(SHARE_MIN):.2f} <= share of ask-back items <= {float(SHARE_MAX):.2f} for each "
        f"form in {' and '.join(SHARE_CELLS)}, over {SHORTCUT_WORLDS} or more dev worlds",
    ),
}
_CELL_COUNTS = {
    "gold_in_question": ("items", "found"),
    "form_hold_rules": {
        rule: {side: ("items", "held") for side in ("ask_back", "answerable")}
        for rule in (*HOLD_RULES, ANY)
    },
    "form_share": {bundle: ("items", "ask_back") for bundle in BUNDLES},
}


def _sum_cells(
    found: Sequence[Mapping], piece_inputs: Sequence[Mapping],
) -> tuple[dict, dict[str, dict[str, list[str]]]]:
    """세계마다 필수 필드만 검증해 합친다. form_share의 명시적 null은 basis가 없다는 뜻이다."""
    cells = {}
    invalid: dict[str, dict[str, list[str]]] = {field: {} for field in _CELL_COUNTS}
    for cell in files.CELLS:
        rows = []
        for index, world in enumerate(found):
            raw_cells = world.get("cells")
            told = raw_cells.get(cell) if isinstance(raw_cells, Mapping) else None
            if not isinstance(told, Mapping):
                continue
            row = {"piece_hold_cues": piece_inputs[index].get(cell)}
            for field, shape in _CELL_COUNTS.items():
                errors: list[str] = []
                path = f"world {index + 1} {cell} {field}"
                if field not in told:
                    errors.append(f"{path}: missing")
                elif field == "form_share" and told[field] is None:
                    row[field] = None
                else:
                    row[field] = _count_table(told[field], shape, path, errors)
                if errors:
                    row[field] = None
                    invalid[field].setdefault(cell, []).extend(errors)
            rows.append(row)
        if rows and len(rows) == len(found):
            cells[cell] = _add(rows)
    return cells, invalid


def check_shortcuts(
    found: Sequence[Mapping], *, judged: bool, example: bool = False
) -> list[Check]:
    """세계마다의 `limits.of_world`를 합쳐 점검 다섯을 낸다.

    `judged`가 거짓이면 question-color만 판정한다. `example`(손으로 만든 예시 세계)이면 모두 값만 낸다.
    들어온 세계의 필수 입력 구조 오류는 판정 유예보다 먼저 FAIL로 낸다.
    """
    piece_inputs, piece_input_errors = _piece_hold_cue_inputs(found)
    cells, count_errors = _sum_cells(found, piece_inputs)
    lost = [f"{cell}: not measured in every world" for cell in files.CELLS if cell not in cells]
    more = sorted({
        cell for world in found if isinstance(world.get("cells"), Mapping)
        for cell in world["cells"]
    } - set(files.CELLS))
    lost += [f"{cell}: not a cell" for cell in more]
    if not found:
        lost = ["no world was measured"]
    checks = []
    for name, (field, measure, criterion) in _RULES.items():
        invalid = count_errors[field]
        value, over, empty = measure({cell: row for cell, row in cells.items() if cell not in invalid})
        empty = [*lost, *(line for lines in invalid.values() for line in lines), *empty]
        is_judged = not example and (judged or name == "question-color")
        status = FAIL if invalid else REPORT if not is_judged else FAIL if over or empty else PASS
        checks.append(
            Check(
                name,
                {"over": len(over), "empty": len(empty), "worlds": len(found), "cells": value},
                criterion,
                status,
                # 칸과 규칙, 칸과 묶음의 수로 정해지는 만큼이라 모두 적는다
                findings=(*empty, *over) if is_judged or invalid else (),
            )
        )
    piece_value, piece_over, piece_empty, piece_warn = _piece_hold_cues(cells, piece_input_errors)
    piece_empty = [*lost, *piece_empty]
    for cell, lines in piece_input_errors.items():
        if cell not in cells:
            piece_empty.extend(
                line for line in lines
                if (cell == "*" or "piece_hold_cues" in line) and line not in piece_empty
            )
    piece_judged = not example and judged
    piece_status = (
        FAIL if piece_input_errors
        else REPORT if not piece_judged
        else FAIL if piece_over or piece_empty
        else PASS
    )
    checks.append(
        Check(
            "piece-hold-cues",
            {
                "over": len(piece_over), "empty": len(piece_empty), "warn": piece_warn,
                "worlds": len(found), "cells": piece_value,
            },
            "piece-level hold cue gap < "
            f"{float(PIECE_HOLD_MAX):.2f} (warn >= {float(PIECE_HOLD_WARN):.2f}) "
            f"for each cue across all cells, over {SHORTCUT_WORLDS} or more dev worlds",
            piece_status,
            findings=(*piece_empty, *piece_over) if piece_status == FAIL else (),
        )
    )
    color_value, color_over, color_empty, color_under = _color_option_balance(found)
    color_input_invalid = bool(color_empty)
    color_empty = [*lost, *color_empty]
    color_judged = not example and judged
    color_status = (
        FAIL if color_input_invalid
        else REPORT if not color_judged
        else FAIL if color_over or color_empty
        else REPORT if color_under
        else PASS
    )
    checks.append(
        Check(
            "color-option-balance",
            {
                "over": len(color_over), "empty": len(color_empty), "under": len(color_under),
                "worlds": len(found), "colors": color_value,
            },
            f"{float(COLOR_SHARE_MIN):.2f} <= gold/offered <= {float(COLOR_SHARE_MAX):.2f} "
            f"for each color with offered >= {COLOR_MIN_OFFERED}, "
            f"over {SHORTCUT_WORLDS} or more dev worlds",
            color_status,
            findings=(*color_empty, *color_over) if color_status == FAIL else (),
        )
    )
    return checks

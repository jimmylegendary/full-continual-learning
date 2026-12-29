"""결과 레코드의 출력: 사람이 읽는 표가 기본이고 `--json`이면 JSON 한 덩어리다. 종료 코드도 여기서 정한다."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from fcl.contracts import errors
from fcl.contracts.errors import ContractError

EXIT_DONE = 0
EXIT_ERROR = 1  # runtime이나 CLI의 오류, 예산을 넘긴 run
EXIT_REFUSED = 2  # 인자나 요청이 거부됐다. 바뀐 것이 없다
EXIT_INVALID = 3  # INVALID인 run이나 어긋난 기록

_EXIT_CODES = {
    errors.LEDGER_MISMATCH: EXIT_INVALID,
    **dict.fromkeys(
        (
            errors.UNSUPPORTED_OP, errors.GROUP_NOT_AVAILABLE, errors.ARM_NOT_AVAILABLE,
            errors.FEED_NOT_CLOSED, errors.FEED_CLOSED, errors.REVISION_MISMATCH,
            errors.SEAL_INVALID, errors.BAD_REQUEST,
        ),
        EXIT_REFUSED,
    ),
}  # fmt: skip
# 여럿을 하나로 합칠 때 앞의 것이 남는다: 무효인 기록을 오류나 거부가 가리지 않는다
_WORST_FIRST = (EXIT_INVALID, EXIT_ERROR, EXIT_REFUSED, EXIT_DONE)

# 표에 다 싣지 않는 목록과 그 열. 나머지는 --json에 있다
_COLUMNS = {
    "answers": ("item_id", "response_kind", "answer_line"),
    "pieces": ("piece_id", "root_id"),
}


def exit_code(error: ContractError | None) -> int:
    return EXIT_DONE if error is None else _EXIT_CODES.get(error.code, EXIT_ERROR)


def worst_exit_code(codes: Iterable[int]) -> int:
    """한 명령이 한 여러 일의 종료 코드를 합친 것. 한 일이 없으면 0이다."""
    return min(codes, key=_WORST_FIRST.index, default=EXIT_DONE)


def as_json(record: Mapping) -> str:
    return json.dumps(record, ensure_ascii=False, allow_nan=False)


def as_text(record: Mapping, *, trace: bool = False) -> str:
    """값은 `이름  값` 줄로, 레코드의 목록은 표로, `notes`는 끝에."""
    values, blocks = [], []
    for name, value in record.items():
        if name == "notes":
            continue
        if _is_table(value):
            blocks.append(f"{name}:\n" + _table(value, _COLUMNS.get(name)))
            if trace:
                blocks += [f"trace {row.get('item_id') or row.get('piece_id') or ''}: "
                           f"{as_json(row['trace'])}" for row in value if row.get("trace")]  # fmt: skip
        else:
            values += _flat(name, value)
    width = max((len(name) for name, _ in values), default=0)
    lines = [f"{name.ljust(width)}  {value}" for name, value in values]
    notes = [f"- {note}" for note in record.get("notes", ())]
    return "\n".join(lines + blocks + notes)


def _flat(name: str, value: Any) -> list[tuple[str, str]]:
    if isinstance(value, Mapping) and value:
        return [pair for key, inner in value.items() for pair in _flat(f"{name}.{key}", inner)]
    return [(name, _cell(value))]


def _is_table(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(row, dict) for row in value)


def _cell(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:.6g}"
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return ", ".join(value) or "-"
    if isinstance(value, (list, dict)):
        return as_json(value) if value else "-"
    return str(value).replace("\n", "\\n")


def _table(rows: Sequence[Mapping], columns: Sequence[str] | None) -> str:
    names = [name for name in columns or rows[0] if any(name in row for row in rows)]
    lines = [names, *([_cell(row.get(name)) for name in names] for row in rows)]
    widths = [max(map(len, column)) for column in zip(*lines, strict=True)]
    return "\n".join(
        "  " + "  ".join(map(str.ljust, line, widths)).rstrip() for line in lines
    )

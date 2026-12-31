"""판정 표지의 두 단위, 판정의 채점, 조각 하나의 판정 기록(docs/21-p1-melete-mvp.md 3.5절, 5.4절).

정답 표지는 context 단위와 schema 단위의 둘이고 값의 이름이 같다. P1의 채점은 context 단위만
쓴다. 바꿔 넣어도 숫자가 그럴듯하게 나오므로 타입으로 가르고(`ContextLabel`, `SchemaLabel`),
값의 구조로 한 번 더 본다: context마다 첫 조각은 form이고 그 뒤에는 form이 없다.

- 표지는 평가자의 정의다. 학습자의 내부 판정의 정답이라고 말할 수 없다(docs/21 5.4절의 주의).
- 표지는 시험대의 평가자만 갖는다. 표지를 읽는 함수와 `score_world`는 평가자가 부른다.
- 판정 기록(`JudgeTrace`)에는 정답 표지의 칸이 없고 모르는 key를 거부한다. 기록에서 표지로 가는
  길이 없다.
- 문서(doc) 렌더링은 채점하지 않는다. 문서의 표지 줄은 문단마다의 표지를 합친 것이라 context가
  null일 수 있고, learner가 나누는 문단과 표지의 문단이 하나씩 짝지어지지 않는다.

이 계약이 정한 것(문서에 없던 것):

- 형성 뒤의 조각(context의 둘째 ~ m째)의 차례는 무관 조각도 넣어 센다.
- 무관 조각(표지 none)은 행렬에 넣지 않고 판정의 수 셋만 낸다.
- 경우 셋 가운데 하나라도 F1이 없으면(표지에도 판정에도 없음) macro-F1도 없다(None).
- margin은 후보의 첫째 fit에서 둘째 fit을 뺀 실수의 값 그대로다. 후보가 둘보다 적으면 null이다.
- 판정의 수는 정규 JSON에 쓸 수 있는 정수와 실수다. 실수에 들지 않는 큰 정수는 거부한다.

가정: schema의 정의(D-51의 추천안). schema는 context별 low-rank 변화량이고, 그래서 채점도 context
단위 표지만 쓴다. 되묻기(D-57의 추천안 (a)). 조각 몇 개(m)가 모이면 새 schema를 만든다.
"""

from __future__ import annotations

import dataclasses
import math
import re
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from os import PathLike
from typing import Any

from fcl.contracts import files
from fcl.contracts.canon import check_record, closed_object, compile_schema
from fcl.contracts.errors import FormatError
from fcl.contracts.vocab import CASES, ITEM_ID_PATTERN, SHA256_PATTERN
from fcl.model.contracts.arms import _check_json_number

# 판정이 낼 수 있는 경우. 행렬의 행(표지)과 열(판정)의 차례다. none은 표지에만 있다.
JUDGED_CASES = ("form", "accommodate", "assimilate")


def _check_text(where: str, value: Any, pattern: str) -> None:
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise FormatError(f"{where} does not match {pattern}")


def _check_case(where: str, value: Any, cases: Sequence[str]) -> None:
    if not isinstance(value, str) or value not in cases:
        raise FormatError(f"{where} is not one of {', '.join(cases)}")


def _check_type(where: str, value: Any, kind: type) -> None:
    if type(value) is not kind:
        raise FormatError(f"{where} takes {kind.__name__}, not {type(value).__name__}")


def _check_number(where: str, value: Any) -> None:
    try:
        good = not isinstance(value, bool) and math.isfinite(value)
    except (TypeError, OverflowError):  # 수가 아니거나 실수에 들지 않는 정수
        good = False
    if not good or not isinstance(value, (int, float)):
        raise FormatError(f"{where} is not a finite number")
    _check_json_number(where, value)


# --- 표지 ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ContextCase:
    """context 단위 표지의 값."""

    case: str

    def __post_init__(self) -> None:
        _check_case("ContextCase.case", self.case, CASES)


@dataclass(frozen=True)
class SchemaCase:
    """schema 단위 표지의 값. P1의 판정을 이것으로 채점하지 않는다."""

    case: str

    def __post_init__(self) -> None:
        _check_case("SchemaCase.case", self.case, CASES)


@dataclass(frozen=True)
class ContextLabel:
    """관측 조각 하나의 context 단위 표지."""

    piece_id: str
    context: str
    case: ContextCase

    def __post_init__(self) -> None:
        _check_text("ContextLabel.piece_id", self.piece_id, ITEM_ID_PATTERN)
        _check_text("ContextLabel.context", self.context, ITEM_ID_PATTERN)
        _check_type("ContextLabel.case", self.case, ContextCase)


@dataclass(frozen=True)
class SchemaLabel:
    """관측 조각 하나의 schema 단위 표지."""

    piece_id: str
    schema: str
    case: SchemaCase

    def __post_init__(self) -> None:
        _check_text("SchemaLabel.piece_id", self.piece_id, ITEM_ID_PATTERN)
        _check_text("SchemaLabel.schema", self.schema, ITEM_ID_PATTERN)
        _check_type("SchemaLabel.case", self.case, SchemaCase)


def _check_list(where: str, values: Any) -> None:
    if not isinstance(values, (list, tuple)):
        raise FormatError(f"{where} is a list or a tuple, not {type(values).__name__}")


def _observed(records: Any, *names: str) -> Iterator[list]:
    """관측의 줄마다 `names`의 값. 문서의 줄이 있으면 BAD_REQUEST."""
    _check_list("piece labels", records)
    for place, record in enumerate(records):
        where = f"piece labels[{place}]"
        if not isinstance(record, Mapping):
            raise FormatError(f"{where} is not an object")
        if record.get("rendering") != "obs":
            raise FormatError(f"{where}: rendering is not obs, and only observations are scored")
        for name in names:
            if name not in record:
                raise FormatError(f"{where} has no {name}")
        yield [record[name] for name in names]


def context_labels(records: Sequence[Mapping]) -> tuple[ContextLabel, ...]:
    """`files.read_piece_labels`의 줄(관측만)에서 context 단위 표지를 읽는다."""
    return tuple(
        ContextLabel(piece_id, context, ContextCase(case))
        for piece_id, context, case in _observed(records, "piece_id", "context", "context_case")
    )


def schema_labels(records: Sequence[Mapping]) -> tuple[SchemaLabel, ...]:
    """`files.read_piece_labels`의 줄(관측만)에서 schema 단위 표지를 읽는다."""
    return tuple(
        SchemaLabel(piece_id, schema, SchemaCase(case))
        for piece_id, schema, case in _observed(records, "piece_id", "schema", "schema_case")
    )


# --- 채점 ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Judged:
    """조각 하나의 판정."""

    piece_id: str
    case: str

    def __post_init__(self) -> None:
        _check_text("Judged.piece_id", self.piece_id, ITEM_ID_PATTERN)
        _check_case("Judged.case", self.case, JUDGED_CASES)


Matrix = tuple[tuple[int, int, int], ...]  # 행이 표지, 열이 판정. 차례는 JUDGED_CASES


@dataclass(frozen=True)
class JudgeScore:
    """`score_judged`의 결과. F1과 정확도는 본 행렬의 것이고, 낼 수 없으면 None이다."""

    m: int
    matrix: Matrix  # 아래 둘에 들지 않은 조각
    after_form: Matrix  # context의 둘째 ~ m째 조각
    neutral: tuple[int, int, int]  # 표지가 none인 조각의 판정의 수
    f1: tuple[Fraction | None, ...]
    macro_f1: Fraction | None
    accuracy: Fraction | None


def _ratio(part: int, whole: int) -> Fraction | None:
    return Fraction(part, whole) if whole else None


def score_judged(judged: Sequence[Judged], labels: Sequence[ContextLabel], *, m: int) -> JudgeScore:
    """판정을 context 단위 표지로 채점한다. 입력이 규칙에 맞지 않으면 BAD_REQUEST.

    `m`은 새 항목을 만드는 버퍼의 크기다. 두 목록의 조각 id와 차례가 서로 같은지만 보며, 세계의
    관측 전부인지는 보지 않는다. 파일에서 관측을 고르고 대조하는 입구는 `score_world`다.
    표지 타입은 `SchemaLabel`을 가른다. 구조 검사는 context마다 첫 표지만 form인지 본다. 그 구조를
    만족하는 값의 출처나 빠진 관측은 확인할 수 없다.
    """
    if type(m) is not int or m < 1:
        raise FormatError("m is not an int of 1 or more")
    for where, rows, kind in (("judged", judged, Judged), ("labels", labels, ContextLabel)):
        _check_list(where, rows)
        for place, row in enumerate(rows):
            _check_type(f"{where}[{place}]", row, kind)
    piece_ids = [label.piece_id for label in labels]
    if [answer.piece_id for answer in judged] != piece_ids:
        raise FormatError("judged and labels do not have the same piece_id in the same order")
    if len(set(piece_ids)) != len(piece_ids):
        raise FormatError("labels has the same piece_id twice")

    matrix, after_form = ([[0] * 3 for _ in JUDGED_CASES] for _ in range(2))
    neutral = [0] * 3
    seen: Counter[str] = Counter()  # context → 지금까지의 조각 수. 무관 조각도 센다
    for place, (answer, label) in enumerate(zip(judged, labels, strict=True)):
        case = label.case.case
        seen[label.context] += 1
        if (case == "form") != (seen[label.context] == 1):
            raise FormatError(
                f"labels[{place}]: in context labels the first piece of a context is form"
                " and no later one is"
            )
        column = JUDGED_CASES.index(answer.case)
        if case == "none":
            neutral[column] += 1
            continue
        table = after_form if 2 <= seen[label.context] <= m else matrix
        table[JUDGED_CASES.index(case)][column] += 1

    hits = [matrix[i][i] for i in range(3)]
    # 2TP + FP + FN = 행의 합 + 열의 합
    f1 = tuple(
        _ratio(2 * hits[i], sum(matrix[i]) + sum(row[i] for row in matrix)) for i in range(3)
    )
    return JudgeScore(
        m=m,
        matrix=tuple(map(tuple, matrix)),
        after_form=tuple(map(tuple, after_form)),
        neutral=tuple(neutral),
        f1=f1,
        macro_f1=None if None in f1 else sum(f1) / 3,
        accuracy=_ratio(sum(hits), sum(map(sum, matrix))),
    )


def score_world(
    judged: Sequence[Judged],
    pieces_file: str | PathLike,
    *,
    m: int,
    last_piece_id: str | None = None,
) -> JudgeScore:
    """`files.PIECES_FILE`의 관측을 파일 순서대로 context 단위 표지로 채점한다.

    `last_piece_id`가 있으면 그 관측까지 포함한다. 없으면 파일 끝까지의 관측을 사용한다.
    끝 id가 관측에 없거나 판정의 id 목록이 고른 관측과 다르면 BAD_REQUEST다.
    """
    observed = []
    for row in files.read_piece_labels(pieces_file):
        if row["rendering"] != "obs":
            continue
        observed.append(row)
        if row["piece_id"] == last_piece_id:
            break
    else:
        if last_piece_id is not None:
            raise FormatError("last_piece_id is not an observed piece_id in the file")
    return score_judged(judged, context_labels(observed), m=m)


# --- 판정 기록 -------------------------------------------------------------------------


@dataclass(frozen=True)
class Candidate:
    """후보 하나. `fit`은 조각의 서명과 항목의 key의 cosine이다."""

    item_id: str
    fit: float

    def __post_init__(self) -> None:
        _check_text("Candidate.item_id", self.item_id, ITEM_ID_PATTERN)
        _check_number("Candidate.fit", self.fit)
        if abs(self.fit) > 1.0 + 1e-6:
            raise FormatError("Candidate.fit has an absolute value greater than 1.0 + 1e-6")


@dataclass(frozen=True)
class JudgeTrace:
    """조각 하나(문서는 문단 하나)의 판정 기록. 칸은 이 열넷뿐이고 정답 표지의 칸은 없다.

    후보의 fit이 순위대로 작아지는지는 보지 않는다. 부모를 대신한 자식은 부모의 자리에 든다.
    후보 수의 상한은 arm의 설정에 따라 `record_checks`가 강제한다.
    어느 항목을 언제 올리는지와 gain, surprise의 식은 판정 기제가 정하고 여기서 보지 않는다.
    """

    piece_id: str | None  # 세계의 조각이 아니면 None
    root_id: str
    part: int  # 그 조각에서 몇째로 판정한 것인가. 관측은 1, 문서는 문단의 차례
    case: str
    fit: float | None  # f. 1순위 후보의 cosine
    gain: float | None  # G
    surprise: float | None  # z
    candidates: tuple[Candidate, ...]  # 순위대로
    margin: float | None  # 1순위와 2순위 fit의 차
    loaded_item_id: str | None  # 올린 항목
    buffer_id: str | None  # 대기 버퍼
    opened_buffer: bool  # 새 버퍼를 열었는가
    thresholds_version: str
    tflop: float | None  # 그 판정과 쓰기에 쓴 FLOPs 어림(TFLOP)

    def __post_init__(self) -> None:
        for name in ("piece_id", "loaded_item_id", "buffer_id"):
            if getattr(self, name) is not None:
                _check_text(f"judge trace: {name}", getattr(self, name), ITEM_ID_PATTERN)
        _check_text("judge trace: root_id", self.root_id, SHA256_PATTERN)
        if type(self.part) is not int or self.part < 1:
            raise FormatError("judge trace: part is not an int of 1 or more")
        _check_case("judge trace: case", self.case, JUDGED_CASES)
        for name in ("fit", "gain", "surprise", "margin", "tflop"):
            if getattr(self, name) is not None:
                _check_number(f"judge trace: {name}", getattr(self, name))
        if self.tflop is not None and self.tflop < 0:
            raise FormatError("judge trace: tflop is less than 0")
        _check_type("judge trace: opened_buffer", self.opened_buffer, bool)
        if not isinstance(self.thresholds_version, str) or not self.thresholds_version:
            raise FormatError("judge trace: thresholds_version is not a non-empty string")
        _check_type("judge trace: candidates", self.candidates, tuple)
        for place, candidate in enumerate(self.candidates):
            _check_type(f"judge trace: candidates[{place}]", candidate, Candidate)
        self._check_candidates()
        self._check_buffer()

    def _check_candidates(self) -> None:
        fits = [candidate.fit for candidate in self.candidates]
        if len({candidate.item_id for candidate in self.candidates}) != len(fits):
            raise FormatError("judge trace: candidates has the same item_id twice")
        if not fits and self.case != "form":
            raise FormatError("judge trace: case is form when there is no candidate")
        if not fits and self.loaded_item_id is not None:
            raise FormatError("judge trace: loaded_item_id is null when there is no candidate")
        if self.fit != (fits[0] if fits else None):
            raise FormatError("judge trace: fit is the fit of the first candidate, or null")
        margin = float(fits[0]) - float(fits[1]) if len(fits) > 1 else None
        if self.margin != margin:
            raise FormatError(
                "judge trace: margin is the first fit minus the second,"
                " or null with fewer than two candidates"
            )

    def _check_buffer(self) -> None:
        if (self.buffer_id is not None) != (self.case == "form"):
            raise FormatError("judge trace: buffer_id is given when case is form, and only then")
        if self.opened_buffer and self.case != "form":
            raise FormatError("judge trace: opened_buffer is true only when case is form")

    @property
    def judged(self) -> Judged:
        """채점에 넣는 판정. 조각 id가 없거나 part가 1이 아니면 BAD_REQUEST."""
        if self.piece_id is None:
            raise FormatError("judge trace: piece_id is null")
        if self.part != 1:
            raise FormatError("judge trace: part must be 1 for scoring")
        return Judged(self.piece_id, self.case)

    def to_record(self) -> dict:
        """JSON으로 쓸 수 있는 dict. 파일에 쓰는 일은 하지 않는다."""
        record = dataclasses.asdict(self)
        return {**record, "candidates": list(record["candidates"])}

    @classmethod
    def from_record(cls, record: Any) -> JudgeTrace:
        """`to_record`의 dict를 되돌린다. key나 값의 꼴이 다르면 BAD_REQUEST."""
        check_record(record, _TRACE_RECORD, "judge trace")
        values = {name: record[name] for name in _TRACE_FIELDS}
        values["candidates"] = tuple(Candidate(**one) for one in record["candidates"])
        return cls(**values)


# key만 본다. 값의 규칙은 위의 타입에 한 번만 있다.
_TRACE_FIELDS = tuple(field.name for field in dataclasses.fields(JudgeTrace))
_TRACE_RECORD = compile_schema(
    closed_object(
        {
            **{name: {} for name in _TRACE_FIELDS},
            "candidates": {"type": "array", "items": closed_object({"item_id": {}, "fit": {}})},
        }
    )
)

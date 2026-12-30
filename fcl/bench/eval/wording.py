"""등급에 허용되지 않은 문구의 검사(docs/09 §3의 표와 문구 규칙 1).

등급 필드가 없는 결과는 보고하지 않는다. 등급마다의 문구는 그 등급에서 새로 허용되지 않는 것이고,
낮은 등급의 글은 더 높은 등급에서 막는 문구도 쓰지 못한다. 3 이상의 등급은 채점 명령이 내지 않으므로
여기서 다루지 않는다: 거부한다.
"""

from __future__ import annotations

from collections.abc import Mapping

from fcl.contracts import scoring
from fcl.contracts.errors import FormatError

FORBIDDEN: Mapping[int, tuple[str, ...]] = {
    0: ("성능", "효과"),
    1: ("개선", "효과", "schema 형성"),
    2: ("schema 이득", "개선했다", "일반화", "빠른 판단 성립", "계산 절감"),
}

REHEARSAL = "무작위 초기화 모델, 근거 아님"
NOT_JUDGED = "판정 전"

# 두 렌더링의 차이를 말하는 자리의 문장(docs/18 §3.8)
_RENDERINGS_UNEXPLAINED = (
    "두 렌더링은 규칙 진술 여부도 함께 다르므로 차이의 원인을 구분할 수 없다"
)
_RENDERINGS_BUNDLED = "두 렌더링의 차이는 렌더링과 규칙 진술의 묶음 효과"


def check_label(status: object, grade: object) -> None:
    """결과 상태와 등급이 있는가. 없으면 보고서를 내지 않는다."""
    if status not in scoring.RESULT_STATUSES or type(grade) is not int or grade not in FORBIDDEN:
        raise FormatError("report: a result needs its status and a grade from 0 to 2")


def check_text(text: str, grade: int) -> None:
    """그 등급에서 쓰면 안 되는 문구가 있으면 FormatError. 띄어쓰기의 수와 대소문자는 보지 않는다."""
    plain = " ".join(text.split()).casefold()
    found = [
        phrase
        for level, phrases in FORBIDDEN.items()
        if level >= grade
        for phrase in phrases
        if phrase.casefold() in plain
    ]
    if found:
        raise FormatError(f"report: grade {grade} does not allow {sorted(set(found))}")


def rendering_sentence(grade: int) -> str:
    return _RENDERINGS_BUNDLED if grade >= 2 else _RENDERINGS_UNEXPLAINED


def status_text(status: str, grade: int) -> str:
    """결과 상태와 등급을 풀어 적은 글."""
    return f"{status}, 등급 {grade}" + (f" ({NOT_JUDGED})" if status == "NOT RUN" else "")

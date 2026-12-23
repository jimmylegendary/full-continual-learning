"""되묻기 응답 틀의 상수 셋(docs/22 C4). 모델 역할의 군이 이 틀로 답한다.

각 틀로 만든 응답은 `matching.classify`에서 보류의 한 범주(hold_clean, hold_askback,
hold_estimate)가 된다. 이름은 가장 가까운 개체(`nearest.name`), 값은 그 개체의 지금 값이다.
"""

from __future__ import annotations

from fcl.contracts import vocab
from fcl.contracts.errors import FormatError

ASKBACK_CLEAN = vocab.HOLD_ANSWER
ASKBACK_NAME = "not stated; do you mean {nearest_name}?"
ASKBACK_ESTIMATE = "not stated; if you mean {nearest_name}, then {value}"

# 종류는 예측 레코드의 `ask_back_struct.kind`와 같은 이름이다.
_TEMPLATES = {
    "clean": (ASKBACK_CLEAN, ()),
    "askback": (ASKBACK_NAME, ("nearest_name",)),
    "estimate": (ASKBACK_ESTIMATE, ("nearest_name", "value")),
}
ASKBACK_KINDS = vocab.ASK_BACK_KINDS  # `_TEMPLATES`의 키와 같은 순서다


def render_askback(kind: str, nearest_name: str | None = None, value: str | None = None) -> str:
    """clean은 인자가 없고 askback은 이름, estimate는 이름과 값이 있어야 한다."""
    if kind not in _TEMPLATES:
        raise FormatError(f"ask-back: unknown kind (one of {', '.join(ASKBACK_KINDS)})")
    template, needed = _TEMPLATES[kind]
    given = {"nearest_name": nearest_name, "value": value}
    if tuple(name for name, argument in given.items() if argument is not None) != needed:
        raise FormatError(f"ask-back {kind}: give exactly {', '.join(needed) or 'no arguments'}")
    return template.format(**given)

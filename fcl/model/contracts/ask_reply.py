"""되묻기 응답의 틀(docs/21-p1-melete-mvp.md 3.5절의 「되묻기 응답」, docs/09-roadmap.md 5절 P1).

문서가 요구하는 세 요소는 잘 모른다는 표시(unknown), 가장 비슷한 항목에 근거한 추정(estimate),
확인 질문(question)이다. 문장은 시험대의 틀(`fcl.contracts.askback`)만 쓴다. 하나로 셋을 다 담는
틀이 없어 추정의 틀과 되묻기의 틀을 두 줄로 잇는다. 꼴은 셋이고 이름은 시험대의 종류와 같다.

- estimate: 이름과 값이 있다. 첫 줄이 추정, 둘째 줄이 확인 질문이다. 세 요소가 모두 있다.
- askback: 이름만 있다. 확인 질문 한 줄이다. 추정이 없다.
- clean: 가까운 이름이 없다. 모른다는 표시 한 줄이다.

시험대의 채점은 답 줄(여기서는 첫 줄)에서 문항의 값 영역에 드는 말을 찾는다. 사람 이름이 값인
문항에서는 이름 칸의 말도 값으로 잡힐 수 있다. 이 틀의 보류 응답은 잡힌 값의 수로 다음처럼 갈린다.

- 둘 이상이면 format_fail이다.
- 하나면 답이 있는 문항에서는 일치에 따라 correct 또는 wrong이다. 답이 없는 문항에서는 가장 가까운
  개체 이름이 있으면 hold_estimate, 없으면 confab_hedged다.
- 없으면 답이 있는 문항에서는 hold_spurious다. 답이 없는 문항에서는 가장 가까운 개체 이름이
  있으면 hold_askback, 없으면 hold_clean이다.

가까운 이름이 없으면 세 요소를 채울 수 없다. 이름 없이 값만 있는 보류를 시험대가 confab_hedged로
세므로 그런 꼴은 만들지 않는다. docs/21 3.5절 의사코드의 2행은 store가 비었을 때도 추정(slot
비움)을 낸다고 적는다. 여기서는 clean으로 낸다. 이 계약이 정한 것이고 문서와 다른 곳이다.

이름이나 값이 칸의 규칙에 맞지 않으면 거부하고 고쳐 넣지 않는다. 값이 맞지 않으면 부르는 쪽이
값을 빼고 이름만 있는 꼴로 낸다.

가정: 되묻기의 형식(D-57의 추천안 (a)). 찾지 못했을 때 되묻고, 사용자의 답이나 조각 몇 개가
모이면 새 schema를 만든다. 언제 되묻는지는 여기서 정하지 않는다.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from fcl.contracts.askback import ASKBACK_ESTIMATE, ASKBACK_NAME, render_askback
from fcl.contracts.errors import LEDGER_MISMATCH, ContractError, FormatError
from fcl.contracts.matching import extract_answer_line, is_hold, normalize
from fcl.contracts.prompt import ANSWER_CUE

ELEMENTS = ("unknown", "estimate", "question")
_ELEMENTS_BY_KIND = {
    "estimate": ELEMENTS,
    "askback": ("unknown", "question"),
    "clean": ("unknown",),
}

# {종류: 줄마다의 틀}의 `canon.hash_obj`. 시험대의 틀이 바뀌면 시험이 실패한다.
REPLY_SHA256 = "b8f4bc007f9bb2e53e99ddb69d8b234de949e404ece4a068c00368f34fa8c00b"

# 추정의 틀에서 이름과 값 사이의 글. 이름에 있으면 어디까지가 이름인지 알 수 없다.
_BEFORE_VALUE = ASKBACK_ESTIMATE.partition("{nearest_name}")[2].partition("{value}")[0]


def _check_field(name: str, value: Any) -> None:
    if not isinstance(value, str):
        raise FormatError(f"ask reply: {name} is a string, not {type(value).__name__}")
    if not value or value != value.strip():
        raise FormatError(f"ask reply: {name} is empty or has space at an end")
    if value.splitlines() != [value]:
        raise FormatError(f"ask reply: {name} has a line break")
    if ANSWER_CUE in value:
        raise FormatError(f"ask reply: {name} has the answer cue")
    if is_hold(value)[1]:
        raise FormatError(f"ask reply: {name} has a hold phrase")


@dataclass(frozen=True)
class AskReply:
    """되묻기 응답 하나. 이름은 가장 비슷한 항목의 이름, 값은 그 항목에 근거한 추정이다."""

    nearest_name: str | None = None
    value: str | None = None

    def __post_init__(self) -> None:
        if self.nearest_name is not None:
            _check_field("nearest_name", self.nearest_name)
            if _BEFORE_VALUE in self.nearest_name:
                raise FormatError("ask reply: nearest_name has the words that come before a value")
        if self.value is not None:
            _check_field("value", self.value)
            if self.nearest_name is None:
                raise FormatError("ask reply: value is given without nearest_name")
            if normalize(self.value) == normalize(self.nearest_name):
                raise FormatError("ask reply: value is the same as nearest_name")

    @property
    def kind(self) -> str:
        """시험대의 종류(`vocab.ASK_BACK_KINDS`)의 이름."""
        if self.nearest_name is None:
            return "clean"
        return "askback" if self.value is None else "estimate"

    @property
    def elements(self) -> tuple[str, ...]:
        """이 응답에 있는 요소. `ELEMENTS`의 차례다."""
        return _ELEMENTS_BY_KIND[self.kind]

    @property
    def text(self) -> str:
        first = render_askback(self.kind, self.nearest_name, self.value)
        if self.kind != "estimate":
            return first
        return f"{first}\n{render_askback('askback', self.nearest_name)}"

    def answer_fields(self) -> dict:
        """시험대의 `adapter.Answer`가 받는 칸 가운데 이 응답이 정하는 넷."""
        return {
            "raw_text": self.text,
            "answer_line": extract_answer_line(self.text),
            "response_kind": "hold",
            "ask_back_struct": {
                "kind": self.kind,
                "nearest_name": self.nearest_name,
                "value": self.value,
            },
        }


def _read(template: str, line: str) -> dict[str, str] | None:
    """`line`이 `template`의 꼴이면 slot의 값. 이름은 가장 짧게 읽는다."""
    pattern = re.escape(template)
    for slot in ("nearest_name", "value"):
        pattern = pattern.replace(re.escape(f"{{{slot}}}"), f"(?P<{slot}>.+?)")
    found = re.fullmatch(pattern, line)
    return None if found is None else found.groupdict()


def parse_reply(text: str) -> AskReply:
    """세 꼴 가운데 하나를 읽는다. 다시 만든 글이 받은 글과 다르면 BAD_REQUEST."""
    if not isinstance(text, str):
        raise FormatError(f"ask reply: the text is a string, not {type(text).__name__}")
    first = text.split("\n")[0]
    # 어느 틀도 아니면 빈 꼴로 두고 아래의 비교가 가른다.
    reply = AskReply(**(_read(ASKBACK_ESTIMATE, first) or _read(ASKBACK_NAME, first) or {}))
    if reply.text != text:
        raise FormatError("ask reply: the text is not one of the three forms")
    return reply


def check_reply(raw_text: str, ask_back_struct: Mapping) -> AskReply:
    """글과 struct가 같은 응답인지 본다. 다르면 LEDGER_MISMATCH.

    시험대의 채점은 글만 읽고 struct와 견주지 않는다.
    """
    reply = parse_reply(raw_text)
    expected = reply.answer_fields()["ask_back_struct"]
    if not isinstance(ask_back_struct, Mapping) or set(ask_back_struct) != set(expected):
        raise FormatError(f"ask reply: ask_back_struct has exactly {', '.join(expected)}")
    for name, value in expected.items():
        if ask_back_struct[name] != value:
            raise ContractError(
                LEDGER_MISMATCH, f"ask reply: ask_back_struct.{name} is not what the text says"
            )
    return reply


def is_complete(text: str) -> bool:
    """세 요소가 모두 있는 응답인가. 틀린 글은 거짓이다."""
    try:
        return parse_reply(text).elements == ELEMENTS
    except FormatError:
        return False

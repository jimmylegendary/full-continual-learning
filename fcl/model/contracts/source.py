"""받은 근거의 목록과 그 움직임의 검사(docs/07-state-and-storage.md 1절과 2절).

규칙은 셋이다(docs/09-roadmap.md의 「계약: 용어·시계·source 경계」).

- 같은 입력의 재전송은 같은 root다. root는 시험대의 `canon.root_id`(piece_id와 글)로 계산한다.
- 모델이 만든 해석은 관측으로 올리지 않는다. 관측은 시험대의 `SourcePiece`뿐이다.
- 내부 loop, replay, update, Sleep은 새 근거가 아니다.

한계:

- 모델이 만든 글을 부르는 쪽이 `SourcePiece`로 다시 만들어 넣으면 알아내지 못한다.
- 철회와 교체는 여기서 다루지 않는다. 시험대의 source ledger가 맡는다. 그래서 `Evidence`의 수가
  시험대의 `SourceLedger.received`와 같은 것은 처음 받기와 재전송만 있는 이력에서다.

이 계약이 정한 것(문서에 없던 것): 근거의 목록은 받은 차례를 지키고, 원인 observe만 그 끝에 root
하나를 더한다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from fcl.contracts.adapter import SourcePiece
from fcl.contracts.canon import root_id
from fcl.contracts.errors import LEDGER_MISMATCH, ContractError, FormatError
from fcl.contracts.vocab import ITEM_ID_PATTERN, SHA256_PATTERN
from fcl.model.contracts.clocks import Experience, check_cause


def _matches(pattern: str, value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


@dataclass(frozen=True)
class Evidence:
    """받은 서로 다른 관측 root. 받은 차례다."""

    roots: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if type(self.roots) is not tuple:
            raise FormatError("evidence: roots is not a tuple")
        if not all(_matches(SHA256_PATTERN, root) for root in self.roots):
            raise FormatError("evidence: roots has a value that is not a sha256")
        if len(set(self.roots)) != len(self.roots):
            raise FormatError("evidence: roots has the same root twice")

    @property
    def experience(self) -> Experience:
        """이 목록에 맞는 경험 시계의 값."""
        return Experience(len(self.roots))

    def receive(self, piece: SourcePiece) -> Evidence:
        """조각 하나를 받은 뒤의 목록. 이미 받은 root면 자기 자신이다.

        시험대의 `SourceLedger.add`는 이미 유효한 root를 거부하고, 재전송은 그 앞에서 session이
        거른다. 여기서는 그 거른 결과(같은 root, 경험 그대로)를 값으로 돌려준다.

        조각의 꼴은 root를 계산하기 전에 본다. 정규 JSON은 숫자를 십진 문자열로 쓰므로 숫자 1과
        글 "1"의 root가 같다.
        """
        if type(piece) is not SourcePiece:
            raise FormatError(f"evidence: takes SourcePiece, not {type(piece).__name__}")
        if not isinstance(piece.text, str) or not piece.text:
            raise FormatError("evidence: text is not a non-empty string")
        if piece.piece_id is not None and not _matches(ITEM_ID_PATTERN, piece.piece_id):
            raise FormatError("evidence: piece_id is not an id")
        root = root_id(piece.piece_id, piece.text)
        if piece.root_id != root:
            raise ContractError(LEDGER_MISMATCH, "evidence: root_id is not the root of the piece")
        if root in self.roots:
            return self
        return Evidence((*self.roots, root))


def _check_type(where: str, value: Any) -> None:
    if type(value) is not Evidence:
        raise FormatError(f"{where}: takes Evidence, not {type(value).__name__}")


def check_evidence(before: Evidence, after: Evidence, cause: str) -> None:
    """`cause` 하나로 근거가 `before`에서 `after`가 될 수 있는지 본다. 아니면 LEDGER_MISMATCH.

    observe는 끝에 새 root 하나를 더하고, 나머지 원인은 목록을 그대로 둔다.
    """
    check_cause(cause)
    _check_type(f"cause {cause}", before)
    _check_type(f"cause {cause}", after)
    if cause == "observe":
        if not after.roots or after.roots[:-1] != before.roots:
            raise ContractError(LEDGER_MISMATCH, "cause observe: roots must gain one at the end")
    elif after.roots != before.roots:
        raise ContractError(LEDGER_MISMATCH, f"cause {cause}: roots must stay the same")


def check_used_roots(root_ids: tuple[str, ...] | list[str], evidence: Evidence) -> None:
    """쓴 root가 모두 받은 것인지 본다. 아니면 LEDGER_MISMATCH.

    Sleep의 replay 자료와 `GeneratedText.root_ids`에 쓴다. 같은 root를 여러 번 써도 된다.
    tuple이나 list만 받는다. 다른 Sequence는 내용이 맞아도 BAD_REQUEST다.
    """
    _check_type("root_ids", evidence)
    if not isinstance(root_ids, (tuple, list)):
        raise FormatError(f"root_ids is a tuple or a list, not {type(root_ids).__name__}")
    for place, root in enumerate(root_ids):
        if root not in evidence.roots:
            raise ContractError(LEDGER_MISMATCH, f"root_ids[{place}] was never received")

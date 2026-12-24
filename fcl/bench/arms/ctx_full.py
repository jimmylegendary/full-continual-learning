"""`ctx-full`: 정보 전부를 과제와 함께 context에 넣는다(docs/18 §4.1).

context는 유효한 조각의 글을 넣은 순서대로 줄바꿈 하나로 이은 것이다. 잘라서 넣지 않는다: 담지
못하면 어댑터가 부르지 않고 「불가」로 답한다.

**철회와 교체의 한계.** 조각 하나를 빼거나 바꾸면 모든 문항의 prompt가 바뀐다. 그래서 「그 조각과
무관한 문항의 답은 그대로다」는 이 arm의 보장이 아니다. 얼마나 그대로인지는 재서 보고할 값이다.
"""

from __future__ import annotations

from collections.abc import Sequence

NAME = "ctx-full"
CONTEXT_SCHEME = "all-pieces-newline"


def build_context(pieces: Sequence) -> str:
    """context 자리의 글. `pieces`는 `text`를 가진 조각의 열이다."""
    return "\n".join(piece.text for piece in pieces)

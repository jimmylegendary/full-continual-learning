"""`base`(바닥): 정보 없이 과제만 준다(docs/18 §4.1).

조각은 다른 arm과 똑같이 받아 state에 쌓지만 prompt에는 한 줄도 넣지 않는다. 그래서 같은 문항의
요청은 칸이 달라도 같다. 어댑터와의 다른 점은 이 모듈의 함수 하나다.
"""

from __future__ import annotations

from collections.abc import Sequence

NAME = "base"
CONTEXT_SCHEME = "none"


def build_context(pieces: Sequence) -> str:
    """context 자리의 글. `pieces`는 `text`를 가진 조각의 열이다."""
    return ""

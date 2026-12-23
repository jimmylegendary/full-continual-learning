"""가지마다의 상태: 발산, 보지 못함, 유한(criteria.md 3절).

발산은 둘로만 정한다: (a) meta.json의 쓰기 단계 표시, (b) 그 칸의 본 판정 `write`·`wrong` 생성의
「첫 답 자리 logit이 유한한가」 표시. 보조 생성과 일반 글의 값은 보지 않는다.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

DIVERGED, UNSEEN, FINITE = "diverged", "unseen", "finite"


def write_diverged(meta: Mapping | None) -> bool:
    """(a). meta가 없으면 알 수 없으므로 거짓이다.

    참도 거짓도 아닌 값은 shard를 읽을 때 순서 1의 문제가 된다(`runs.py`).
    """
    return meta is not None and meta.get("diverged") is True


def branch_status(
    meta: Mapping | None, main_finite: Iterable[bool | None], piece_valid: bool = True
) -> str:
    """`main_finite`는 이 가지에 걸린 본 판정 생성마다의 표시다(없는 생성은 None).

    판정 세계에서는 그 조각의 `write` 20개와 이웃 조각의 `wrong` 20개, 보정 세계에서는
    `write` 20개다(4절 6번). 유효하지 않은 조각의 가지는 이미 (a)나 (b)에 걸리지 않았으면
    보지 못한 가지다.
    """
    flags = list(main_finite)
    if write_diverged(meta) or False in flags:
        return DIVERGED
    if meta is None or None in flags or not piece_valid:
        return UNSEEN
    return FINITE

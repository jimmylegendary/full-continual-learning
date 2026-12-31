"""schema store의 항목이 어느 층에 있는지의 기록(docs/21-p1-melete-mvp.md 3.4절).

층은 시험대의 `vocab.STORE_LAYERS` 셋이다. 활성 slot에 올라 있는지는 여기 적지 않는다: 올리기는
텐서를 slot에 복사하는 일이고 층이 아니다. 어느 층에서 slot으로 복사할 수 있는지도 정하지 않는다.

이 계약이 정한 것(문서에 없던 것):

- 층을 옮겨도 항목의 version과 내용 hash는 그대로다.
- 공고화 표시(3.7절의 뒤처리)는 그 항목을 공고화한 Sleep의 번호, 곧 그 Sleep이 끝났을 때의
  `SleepIndex`로 적는다. 그래서 1 이상이고 지금의 sleep 시계보다 뒤일 수 없다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from fcl.contracts.errors import CLOCK_MISMATCH, ContractError, FormatError
from fcl.contracts.vocab import ITEM_ID_PATTERN, SHA256_PATTERN, STORE_LAYERS
from fcl.model.contracts.clocks import SleepIndex


def _check_text(field: str, value: Any, pattern: str) -> None:
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise FormatError(f"placement: {field} has the wrong form")


def _check_sleep(field: str, value: Any) -> None:
    if type(value) is not SleepIndex:
        raise ContractError(
            CLOCK_MISMATCH, f"placement: {field} takes SleepIndex, not {type(value).__name__}"
        )


@dataclass(frozen=True)
class Placement:
    """항목의 한 version이 있는 층. `consolidated_at`은 공고화한 Sleep이고 아직이면 None."""

    item_id: str
    version: int
    content_sha256: str
    layer: str
    consolidated_at: SleepIndex | None = None

    def __post_init__(self) -> None:
        _check_text("item_id", self.item_id, ITEM_ID_PATTERN)
        if type(self.version) is not int or self.version < 1:
            raise FormatError("placement: version is not an int of 1 or more")
        _check_text("content_sha256", self.content_sha256, SHA256_PATTERN)
        if self.layer not in STORE_LAYERS:
            raise FormatError(f"placement: layer is not one of {', '.join(STORE_LAYERS)}")
        if self.consolidated_at is not None:
            _check_sleep("consolidated_at", self.consolidated_at)
            if self.consolidated_at.count < 1:
                raise FormatError("placement: consolidated_at is before the first Sleep")


def _check_placement(value: Any) -> None:
    if type(value) is not Placement:
        raise FormatError(f"placement: takes Placement, not {type(value).__name__}")


def check_move(before: Placement, after: Placement) -> None:
    """층만 바뀌었는지 본다. 다른 필드가 바뀌었거나 층이 그대로면 BAD_REQUEST."""
    _check_placement(before)
    _check_placement(after)
    for field in ("item_id", "version", "content_sha256", "consolidated_at"):
        if getattr(after, field) != getattr(before, field):
            raise FormatError(f"placement: a move between layers changed {field}")
    if after.layer == before.layer:
        raise FormatError("placement: a move has to change the layer")


def check_consolidation(placement: Placement, now: SleepIndex) -> None:
    """공고화 표시가 지금의 sleep 시계보다 뒤면 CLOCK_MISMATCH."""
    _check_placement(placement)
    _check_sleep("now", now)
    mark = placement.consolidated_at
    if mark is not None and mark.count > now.count:
        raise ContractError(CLOCK_MISMATCH, "placement: consolidated_at is later than now")

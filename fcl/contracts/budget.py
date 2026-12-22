"""예산 상한 벡터와 판정(docs/18 §4.2, V0-20).

상한 값은 P0-2에서 봉인한다. 여기서는 설정으로 받고, 안 주면 「상한 없음」이다. 판정은
`metrics.jsonl`의 행만 보며 넘은 내역을 돌려준다. INVALID를 기록하는 것은 evaluator다.

| 항목 | 거는 값 |
|---|---|
| calls | 「모델 연산 전체 수」(`ledger.MODEL_OP_KINDS`의 call 행, 모든 구간) |
| tokens_in, tokens_out | 같은 행의 `tokens_in_logical`, `tokens_out`의 합 |
| tool_calls | tool 행의 수 |
| state_bytes | state 행에 적힌 크기의 최댓값(끝값이 아니다) |
| wall_ms | segment 행의 `wall_ms`의 합 |

상한과 같으면 통과다.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, fields

from fcl.contracts import vocab
from fcl.contracts.errors import FormatError
from fcl.contracts.ledger import MODEL_OP_KINDS, check_metrics, sum_ms

NO_LIMIT = "상한 없음"
WITHIN = "통과"
EXCEEDED = "초과"


@dataclass(frozen=True)
class Budget:
    """상한 벡터. None은 그 항목에 상한이 없다는 뜻이다."""

    calls: int | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    state_bytes: int | None = None
    tool_calls: int | None = None
    wall_ms: float | None = None

    def __post_init__(self):
        for name, limit in asdict(self).items():
            kinds = (int, float) if name == "wall_ms" else (int,)
            if limit is None:
                continue
            if type(limit) not in kinds or not math.isfinite(limit) or limit < 0:
                raise FormatError(f"budget: {name} must be a non-negative number")

    @classmethod
    def from_mapping(cls, config: Mapping | None) -> Budget:
        """설정에서 읽는다. 없는 항목은 상한 없음이고 모르는 항목은 거부한다."""
        config = dict(config or {})
        if unknown := sorted(set(config) - set(vocab.BUDGET_KEYS)):
            raise FormatError(f"budget: unknown items {unknown}")
        return cls(**config)


assert tuple(field.name for field in fields(Budget)) == vocab.BUDGET_KEYS


@dataclass(frozen=True)
class Excess:
    item: str
    value: float
    limit: float


@dataclass(frozen=True)
class BudgetVerdict:
    status: str  # NO_LIMIT, WITHIN, EXCEEDED
    limits: Mapping[str, float | None]
    values: Mapping[str, float]
    exceeded: tuple[Excess, ...]

    def to_record(self) -> dict:
        return {
            "status": self.status,
            "limits": dict(self.limits),
            "values": dict(self.values),
            "exceeded": [asdict(excess) for excess in self.exceeded],
        }


def budget_values(rows: Iterable[Mapping]) -> dict:
    """상한 항목마다의 사용량. 장부의 짝이 어긋나면 LEDGER_MISMATCH(모자란 장부로 통과 못 한다)."""
    rows = check_metrics(rows)
    calls = [r for r in rows if r["row_type"] == "call"]
    model = [r for r in calls if r["call_kind"] in MODEL_OP_KINDS]
    return {
        "calls": len(model),
        "tokens_in": sum(r["tokens_in_logical"] for r in model),
        "tokens_out": sum(r["tokens_out"] for r in model),
        "state_bytes": max((r["state_bytes"] for r in rows if r["row_type"] == "state"), default=0),
        "tool_calls": sum(r["call_kind"] == "tool" for r in calls),
        "wall_ms": sum_ms(r["wall_ms"] for r in rows if r["row_type"] == "segment"),
    }


def check_budget(rows: Iterable[Mapping], budget: Budget | Mapping | None = None) -> BudgetVerdict:
    """`rows`(한 run의 `metrics.jsonl`)가 상한 안인가. 하나라도 넘으면 EXCEEDED."""
    if not isinstance(budget, Budget):
        budget = Budget.from_mapping(budget)
    limits = asdict(budget)
    values = budget_values(rows)
    exceeded = tuple(
        Excess(item, values[item], limit)
        for item, limit in limits.items()
        if limit is not None and values[item] > limit
    )
    if all(limit is None for limit in limits.values()):
        status = NO_LIMIT
    else:
        status = EXCEEDED if exceeded else WITHIN
    return BudgetVerdict(status, limits, values, exceeded)

"""예산 상한 벡터와 판정(docs/18 §4.2, V0-20).

**예산은 run 전체에 건다. 칸마다의 상한은 정해지지 않았다.** run은 (세계, arm, 렌더링, 모델)
하나의 실행이고 칸 여럿을 이어 갈 수 있다(`ledger`). 칸이 여럿이어도 상한 벡터는 하나이고, 모든
칸의 모든 구간(준비 포함)을 합한 사용량과 비교한다. 칸별 값은 보고에만 쓴다(`ledger.tier_values`).

상한 값은 P0-2에서 봉인한다. 여기서는 설정으로 받고, 안 주면 「상한 없음」이다. 판정은
`metrics.jsonl`의 행만 보며 넘은 내역을 돌려준다. INVALID를 기록하는 것은 evaluator다.

| 항목 | 거는 값 |
|---|---|
| calls | 「모델 연산 전체 수」(`ledger.MODEL_OP_KINDS`의 call 행, 모든 구간) |
| tokens_in, tokens_out | 같은 행의 `tokens_in_logical`, `tokens_out`의 합 |
| tool_calls | tool 행의 수 |
| state_bytes | state 행에 적힌 크기의 최댓값(끝값이 아니다. 조각의 행, 투입이 끝난 뒤나 다시 만든 뒤의 행, 투입 밖의 행을 모두 센다) |
| wall_ms | segment 행의 `wall_ms`의 합 |

다섯 행 종류 가운데 store 행과 write 행은 예산에 세지 않는다.

상한과 같으면 통과다. 모든 항목에서 정확한 합과 상한의 정확한 값을 견준다. double로 옮기지
않는다: 2^53을 넘는 정수나 소수의 합은 double로 옮기면 상한의 반대쪽으로 갈 수 있다. 실수의 뜻은
가장 짧은 표기의 십진 값이다(`ledger.exact`). 돌려주는 사용량은 표시용이고(`ledger.shown`) 판정을
다시 계산하는 데 쓰지 않는다. 판정은 `status`와 `exceeded`에 있다.

판정은 끝난 run의 장부에만 한다. 행이 빠진 장부는 사용량이 적어 보이므로 상한을 주지 않았을
때에도 LEDGER_MISMATCH로 거부한다(`ledger.check_metrics`의 `complete`). 도는 중인 run은
`complete=False`로 따로 청하고, 그 답은 「초과」나 「판정 전」뿐이다. 지금까지의 행으로 이미 넘은
것은 뒤의 행이 되돌리지 못하지만, 넘지 않았다는 것은 끝나야 안다.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, fields
from fractions import Fraction

from fcl.contracts import vocab
from fcl.contracts.canon import json_bytes
from fcl.contracts.errors import FormatError
from fcl.contracts.ledger import MODEL_OP_KINDS, check_metrics, exact, exact_sum, shown

NO_LIMIT = "상한 없음"
WITHIN = "통과"
EXCEEDED = "초과"
PENDING = "판정 전"


@dataclass(frozen=True)
class Budget:
    """상한 벡터. None은 그 항목에 상한이 없다는 뜻이다. 정수는 크기와 무관하게 받는다."""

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
            unbounded = isinstance(limit, float) and not math.isfinite(limit)
            if type(limit) not in kinds or unbounded or limit < 0:
                raise FormatError(f"budget: {name} must be a non-negative number")
            json_bytes(limit)  # 판정의 기록에 실린다. 파일에 쓸 수 없는 실수는 FormatError다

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
    value: float  # 표시용
    limit: float


@dataclass(frozen=True)
class BudgetVerdict:
    status: str  # NO_LIMIT, WITHIN, EXCEEDED. 끝나지 않은 run이면 EXCEEDED, PENDING
    limits: Mapping[str, float | None]
    values: Mapping[str, float]  # 표시용
    exceeded: tuple[Excess, ...]

    def to_record(self) -> dict:
        return {
            "status": self.status,
            "limits": dict(self.limits),
            "values": dict(self.values),
            "exceeded": [asdict(excess) for excess in self.exceeded],
        }


def _exact_values(rows: Iterable[Mapping], complete: bool) -> dict[str, Fraction]:
    """상한 항목마다의 정확한 사용량."""
    rows = check_metrics(rows, complete=complete, open_segments=not complete)
    calls = [r for r in rows if r["row_type"] == "call"]
    model = [r for r in calls if r["call_kind"] in MODEL_OP_KINDS]
    found = {
        "calls": len(model),
        "tokens_in": sum(r["tokens_in_logical"] for r in model),
        "tokens_out": sum(r["tokens_out"] for r in model),
        "state_bytes": max((r["state_bytes"] for r in rows if r["row_type"] == "state"), default=0),
        "tool_calls": sum(r["call_kind"] == "tool" for r in calls),
        "wall_ms": exact_sum(r["wall_ms"] for r in rows if r["row_type"] == "segment"),
    }
    return {item: exact(value) for item, value in found.items()}


def budget_values(rows: Iterable[Mapping], *, complete: bool = True) -> dict:
    """상한 항목마다의 사용량(표시용. 판정은 `check_budget`). 끝난 run의 장부가 아니면
    LEDGER_MISMATCH.

    `complete=False`이면 지금까지의 행만 센다. 아직 닫히지 않은 구간의 행도 받는다.
    """
    return {item: shown(value) for item, value in _exact_values(rows, complete).items()}


def check_budget(
    rows: Iterable[Mapping], budget: Budget | Mapping | None = None, *, complete: bool = True
) -> BudgetVerdict:
    """`rows`(한 run의 `metrics.jsonl`)가 상한 안인가. 하나라도 넘으면 EXCEEDED.

    끝난 run의 장부가 아니면 상한과 무관하게 LEDGER_MISMATCH다. `complete=False`이면 도는 중인
    run을 보고 EXCEEDED나 PENDING만 돌려준다. 정확한 합과 상한을 견주고, 돌려주는 `values`는
    표시용이다.
    """
    if not isinstance(budget, Budget):
        budget = Budget.from_mapping(budget)
    limits = asdict(budget)
    used = _exact_values(rows, complete)
    values = {item: shown(value) for item, value in used.items()}
    exceeded = tuple(
        Excess(item, values[item], limit)
        for item, limit in limits.items()
        if limit is not None and used[item] > exact(limit)
    )
    if exceeded:
        status = EXCEEDED
    elif not complete:
        status = PENDING
    else:
        status = NO_LIMIT if all(limit is None for limit in limits.values()) else WITHIN
    return BudgetVerdict(status, limits, values, exceeded)

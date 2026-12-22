"""예산 판정(V0-20, docs/18 §4.2). 기대값은 `_run`의 행을 손으로 센 것이다."""

from __future__ import annotations

import pytest

from fcl.contracts import budget, vocab
from fcl.contracts.errors import LEDGER_MISMATCH, ContractError, FormatError
from tests.contract.test_ledger import call, segment, state


def _run():
    """모델 연산 3, 입력 600, 출력 60, 저장 최대 500(끝값 200), 도구 2, wall 30 ms."""
    return [
        segment("feed", 1, wall_ms=10.5),
        segment("task", 2, wall_ms=19.5),
        state("d1", 100, seq=1),
        state("d2", 500, seq=1),
        state("d3", 200, seq=1),
        call(1, segment="feed", seq=1, tokens_in_logical=100, tokens_out=10, wall_ms=1000),
        call(2, seq=2, tokens_in_logical=200, tokens_out=20),
        call(3, seq=2, kind="loglik", item="q1", tokens_in_logical=300, tokens_out=30),
        call(4, seq=2, kind="embed", tokens_in_logical=999, tokens_out=0),
        call(5, seq=2, kind="tool", tokens_in_logical=0, tokens_out=0),
        call(6, seq=2, kind="tool", tokens_in_logical=0, tokens_out=0),
    ]


USED = {
    "calls": 3,
    "tokens_in": 600,
    "tokens_out": 60,
    "state_bytes": 500,
    "tool_calls": 2,
    "wall_ms": 30,
}


def test_the_vector_is_the_six_budget_items():
    assert tuple(vars(budget.Budget())) == vocab.BUDGET_KEYS == tuple(USED)


@pytest.mark.parametrize("item", USED)
def test_each_item_passes_at_the_limit_and_fails_above_it(item):
    at_limit = budget.check_budget(_run(), {item: USED[item]})
    assert (at_limit.status, at_limit.exceeded) == ("통과", ())
    assert at_limit.values == USED
    over = budget.check_budget(_run(), {item: USED[item] - 1})
    assert over.status == "초과"
    assert over.exceeded == (budget.Excess(item, USED[item], USED[item] - 1),)


def test_every_item_over_is_listed():
    verdict = budget.check_budget(_run(), {item: 0 for item in USED})
    assert [(e.item, e.value, e.limit) for e in verdict.exceeded] == [
        (item, value, 0) for item, value in USED.items()
    ]
    record = verdict.to_record()
    assert record["status"] == "초과"
    assert record["exceeded"][0] == {"item": "calls", "value": 3, "limit": 0}


@pytest.mark.parametrize("limits", [None, {}, budget.Budget()])
def test_no_limit_is_recorded_as_such(limits):
    verdict = budget.check_budget(_run(), limits)
    assert verdict.status == "상한 없음"
    assert verdict.exceeded == ()
    assert verdict.to_record()["limits"] == dict.fromkeys(vocab.BUDGET_KEYS)
    assert verdict.values == USED


def test_storage_is_judged_at_its_peak_not_at_the_end():
    verdict = budget.check_budget(_run(), {"state_bytes": 300})
    assert verdict.status == "초과"
    assert verdict.exceeded == (budget.Excess("state_bytes", 500, 300),)


def test_wall_is_the_sum_of_segment_rows_without_float_error():
    rows = [segment("feed", 1, wall_ms=0.1), segment("task", 2, wall_ms=0.2)]
    verdict = budget.check_budget(rows, {"wall_ms": 0.3})
    assert (verdict.status, verdict.values["wall_ms"]) == ("통과", 0.3)


def test_a_ledger_with_missing_rows_cannot_pass():
    rows = [r for r in _run() if not (r["row_type"] == "segment" and r["segment"] == "task")]
    with pytest.raises(ContractError) as error:
        budget.check_budget(rows, {"wall_ms": 1000})
    assert error.value.code == LEDGER_MISMATCH
    with pytest.raises(ContractError):
        budget.check_budget([r for r in _run() if r.get("call_index") != 2], {"calls": 10})


@pytest.mark.parametrize(
    "config",
    [
        {"gpu_hours": 1},
        {"calls": -1},
        {"calls": 1.5},
        {"calls": True},
        {"wall_ms": float("nan")},
        {"wall_ms": float("inf")},
        {"tokens_in": "100"},
    ],
)
def test_bad_limits_are_refused(config):
    with pytest.raises(FormatError):
        budget.check_budget(_run(), config)

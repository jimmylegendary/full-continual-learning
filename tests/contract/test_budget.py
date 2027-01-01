"""예산 판정(V0-20, docs/18 §4.2). 기대값은 `_run`의 행을 손으로 센 것이다."""

from __future__ import annotations

import math
import random
from fractions import Fraction

import pytest

from fcl.contracts import budget, clock, ledger, vocab
from fcl.contracts.canon import json_bytes, parse_json
from fcl.contracts.errors import LEDGER_MISMATCH, ContractError, FormatError
from tests.contract.test_ledger import call, sample_run, segment, state, two_tier_run


def _run():
    """모델 연산 3, 입력 600, 출력 60, 저장 최대 500(끝값 200), 도구 2, wall 30 ms."""
    return [
        state(1, 100, seq=1),
        state(2, 500, seq=1),
        state(3, 200, seq=1),
        call(1, segment="feed", seq=1, tokens_in_logical=100, tokens_out=10, wall_ms=1000),
        segment("feed", 1, wall_ms=10.5, n_inputs=3),
        call(2, seq=2, tokens_in_logical=200, tokens_out=20),
        call(3, seq=2, kind="loglik", item="q1", tokens_in_logical=300, tokens_out=30),
        call(4, seq=2, kind="embed", tokens_in_logical=999, tokens_out=0),
        call(5, seq=2, kind="tool", tokens_in_logical=0, tokens_out=0),
        call(6, seq=2, kind="tool", tokens_in_logical=0, tokens_out=0),
        segment("task", 2, wall_ms=19.5),
    ]


USED = {
    "calls": 3,
    "tokens_in": 600,
    "tokens_out": 60,
    "state_bytes": 500,
    "tool_calls": 2,
    "wall_ms": 30,
}


def refused(rows, limits, **options):
    with pytest.raises(ContractError) as error:
        budget.check_budget(rows, limits, **options)
    assert error.value.code == LEDGER_MISMATCH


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


def test_a_state_that_grows_when_the_feed_ends_is_judged_at_that_size():
    """조각 뒤에는 25 bytes, 투입이 끝난 뒤(요약 등)에는 1,041 bytes다."""

    def fed(*after):
        return [
            state(1, 25, seq=1), *(state(None, size, seq=1) for size in after),
            segment("feed", 1, n_inputs=1), segment("task", 2),
        ]

    limits = {"state_bytes": 35}
    over = budget.check_budget(fed(1041), limits)
    assert (over.status, over.exceeded) == ("초과", (budget.Excess("state_bytes", 1041, 35),))
    assert budget.budget_values(fed(1041))["state_bytes"] == 1041
    within = budget.check_budget(fed(), limits)
    assert (within.status, within.values["state_bytes"]) == ("통과", 25)
    # 같은 투입 구간에 둘이고 앞의 것이 크다
    assert budget.budget_values(fed(1041, 30))["state_bytes"] == 1041
    assert budget.check_budget(fed(1041, 30), limits).status == "초과"


def test_the_limits_are_for_the_whole_run_and_not_for_a_tier():
    """두 칸의 run: 모델 연산은 준비 1, in 3, near 5다. 어느 칸도 혼자서는 5를 넘지 않는다."""
    assert budget.check_budget(two_tier_run(), {"calls": 9}).status == "통과"
    assert budget.check_budget(two_tier_run(), {"calls": 8}).status == "초과"


# --- wall의 비교 ---------------------------------------------------------------------


def _walls(feed, task=0):
    return [segment("feed", 1, wall_ms=feed, n_inputs=0), segment("task", 2, wall_ms=task)]


@pytest.mark.parametrize(
    "walls, limit, status, used",
    [
        ((1.0004,), 1.0, "초과", 1.0004),
        ((1.00051,), 1.0006, "통과", 1.00051),
        # 십진 값의 합이다. double로 더하면 0.30000000000000004다
        ((0.1, 0.2), 0.3, "통과", 0.3),
        ((1.0000004, 1.0000004), 2.0000007, "초과", 2.0000008),
        ((1.0000004, 1.0000004), 2.0000008, "통과", 2.0000008),
        ((10, 20), 30, "통과", 30),
    ],
)
def test_the_wall_is_added_and_compared_without_rounding(walls, limit, status, used):
    verdict = budget.check_budget(_walls(*walls), {"wall_ms": limit})
    assert (verdict.status, verdict.values["wall_ms"]) == (status, used)


def test_an_excess_too_small_for_a_float_still_shows_in_the_value():
    """정확한 합은 0.1보다 크지만 가장 가까운 double은 0.1이다. 값도 상한보다 커야 한다."""
    verdict = budget.check_budget(_walls(0.1, 1e-18), {"wall_ms": 0.1})
    assert verdict.status == "초과"
    assert verdict.exceeded[0].value == math.nextafter(0.1, 1)


def test_the_value_and_the_exact_sum_are_on_the_same_side_of_any_limit():
    random_ = random.Random(20261223)
    seen = set()
    for _ in range(300):
        walls = [random_.uniform(0, 3), random_.choice([0.1, 1e-17, random_.uniform(0, 1e-3)])]
        exact = sum(Fraction(repr(wall)) for wall in walls)
        near = float(exact)
        for limit in (math.nextafter(near, 0), near, math.nextafter(near, 9)):
            over = exact > Fraction(repr(limit))
            verdict = budget.check_budget(_walls(*walls), {"wall_ms": limit})
            assert verdict.status == ("초과" if over else "통과")
            assert (verdict.values["wall_ms"] > limit) is over
            seen.add((limit == near, over))
    assert seen >= {(True, True), (True, False)}  # 경계의 양쪽을 모두 지났다


def _judged_from_files(walls, limits):
    """metrics와 상한을 파일의 글로 쓰고 다시 읽어 판정한다. 판정의 기록도 글을 거친다."""
    rows = ledger.parse_metrics(b"".join(ledger.encode_row(row) for row in _walls(*walls)))
    verdict = budget.check_budget(rows, parse_json(json_bytes(limits)))
    record = verdict.to_record()
    assert parse_json(json_bytes(record)) == record
    return verdict


@pytest.mark.parametrize(
    "walls, limit, status, used",
    [
        # 2^53 + 1은 double로 적히지 않는다
        ((9007199254740993,), 9007199254740993, "통과", 9007199254740993),
        ((9007199254740992, 1), 9007199254740993, "통과", 9007199254740993),
        ((9007199254740993,), 9007199254740992, "초과", 9007199254740993),
        ((10**23,), 10**23 - 1, "초과", 10**23),
        ((10**23,), 10**23, "통과", 10**23),
        ((10**23 - 1, 1), 10**23, "통과", 10**23),
        # 정수가 아닌 합은 정확한 합보다 작지 않은 값으로 보인다
        ((10**23, 0.5), 10**23, "초과", 10**23 + 1),
        ((9007199254740993, 0.5), 9007199254740994, "통과", 9007199254740994),
        ((10**400, 10**400), 2 * 10**400 - 1, "초과", 2 * 10**400),
        ((1.0004,), 1.0, "초과", 1.0004),
        ((1.00051,), 1.0006, "통과", 1.00051),
        ((0.1, 0.2), 0.3, "통과", 0.3),
        ((0.5, 1.5), 2, "통과", 2),
    ],
)
def test_the_exact_sum_is_compared_with_the_exact_limit(walls, limit, status, used):
    verdict = _judged_from_files(walls, {"wall_ms": limit})
    assert (verdict.status, verdict.values["wall_ms"]) == (status, used)


@pytest.mark.parametrize("item", ["calls", "tokens_in", "tokens_out", "state_bytes", "tool_calls"])
def test_a_limit_too_large_for_a_double(item):
    for limit in (10**400, 10**5000):
        assert _judged_from_files((1,), {item: limit}).status == "통과"
        assert budget.Budget.from_mapping({item: limit}) == budget.Budget(**{item: limit})


@pytest.mark.parametrize("item, column", [("tokens_in", "tokens_in_logical"), ("tokens_out",) * 2])
def test_large_token_counts_are_compared_exactly(item, column):
    feed, task = _walls(1)
    rows = [feed, call(1, seq=2, **{column: 10**23}), call(2, seq=2, **{column: 1}), task]
    for limit, status in ((10**23 + 1, "통과"), (10**23, "초과")):
        verdict = budget.check_budget(rows, {item: limit})
        assert (verdict.status, verdict.values[item]) == (status, 10**23 + 1)


def test_autograd_context_samples_do_not_change_the_input_budget():
    train = call(1, "feed", 1, kind="train", n_forward=3, tokens_in_logical=288,
                 forward_context_tokens=[96, 96, 96])  # fmt: skip
    rows = [train, segment("feed", 1, n_inputs=0), segment("task", 2)]
    assert budget.check_budget(rows, {"tokens_in": 288}).status == "통과"
    verdict = budget.check_budget(rows, {"tokens_in": 287})
    assert verdict.exceeded == (budget.Excess("tokens_in", 288, 287),)


def test_the_clock_does_not_round_a_segment_down_to_the_limit():
    now = iter([0, 1_000_400, 1_000_400, 1_000_400])  # ns. 투입 1.0004 ms, 과제 0 ms
    timer = clock.SegmentClock("r1", monotonic_ns=lambda: next(now))
    rows = []
    for name in ("feed", "task"):
        timer.open(name, "in")
        rows.append(timer.close())
    assert budget.check_budget(rows, {"wall_ms": 1.0}).status == "초과"
    assert budget.budget_values(rows)["wall_ms"] == 1.0004


# --- 온전하지 않은 장부 ----------------------------------------------------------------


def test_a_ledger_without_its_largest_state_row_is_refused_before_it_is_judged():
    limits = {"state_bytes": 800}
    assert budget.check_budget(sample_run(), limits).status == "초과"  # 조각 셋, 최대 900
    fewer = [row for row in sample_run() if row.get("state_bytes") != 900]
    assert len(fewer) == len(sample_run()) - 1
    refused(fewer, limits)


BROKEN = {
    "empty": [],
    "only task": [call(1, item="q1"), segment()],
    "only feed": [segment("feed", 1, n_inputs=0)],
    "a tier that was fed but not asked": [row for row in two_tier_run() if row["segment_seq"] <= 4],
    "no segment row": [row for row in _run() if row.get("wall_ms") != 19.5],
    "a gap in the calls": [row for row in _run() if row.get("call_index") != 2],
}  # fmt: skip


@pytest.mark.parametrize("rows", BROKEN.values(), ids=BROKEN)
@pytest.mark.parametrize("limits", [None, {"calls": 10}, {"wall_ms": 10**6}, {"calls": 0}])
def test_an_incomplete_ledger_is_refused_with_and_without_limits(rows, limits):
    refused(rows, limits)
    with pytest.raises(ContractError):
        budget.budget_values(rows)


# --- 덜 끝난 실행 ---------------------------------------------------------------------


@pytest.mark.parametrize("item", USED)
def test_an_unfinished_run_is_over_or_not_judged_but_never_within(item):
    rows = _run()
    assert len(rows) == 11
    for limits, last in (({item: USED[item]}, "판정 전"), ({item: USED[item] - 1}, "초과")):
        statuses = [
            budget.check_budget(rows[:count], limits, complete=False).status
            for count in range(len(rows) + 1)
        ]
        assert set(statuses) <= {"초과", "판정 전"}
        assert statuses[-1] == last  # 다 적힌 장부라도 덜 끝난 것으로 보면 「통과」가 아니다
        # 한 번 넘으면 끝까지 넘는다
        assert statuses == sorted(statuses, key=["판정 전", "초과"].index)


@pytest.mark.parametrize("limits", [None, {}])
def test_an_unfinished_run_without_limits_is_not_judged(limits):
    for rows in ([], _run()[:3], _run()):
        verdict = budget.check_budget(rows, limits, complete=False)
        assert (verdict.status, verdict.exceeded) == ("판정 전", ())
    assert verdict.to_record()["status"] == "판정 전"


def test_the_open_segment_is_accepted_only_for_an_unfinished_run():
    open_feed = _run()[:2]  # 투입 구간이 아직 열려 있어 segment 행이 없다
    assert all(row["row_type"] != "segment" for row in open_feed)
    refused(open_feed, {"calls": 0})
    assert budget.budget_values(open_feed, complete=False)["wall_ms"] == 0
    assert budget.check_budget(_run()[:4], {"calls": 0}, complete=False).status == "초과"


@pytest.mark.parametrize(
    "rows",
    [
        [call(1), {**call(2), "run_id": "r2"}],
        [call(1), call(3)],
        [segment(), call(1, segment="feed")],
        [segment("task", 1, tier="near"), segment("task", 2, tier="in")],
    ],
)
def test_a_contradictory_ledger_is_refused_even_for_an_unfinished_run(rows):
    refused(rows, {"calls": 10}, complete=False)


@pytest.mark.parametrize(
    "config",
    [
        {"gpu_hours": 1},
        {"calls": -1},
        {"calls": 1.5},
        {"calls": True},
        {"wall_ms": float("nan")},
        {"wall_ms": float("inf")},
        {"wall_ms": 1e23},  # 가장 짧은 표기와 실제 값이 달라 파일에 쓸 수 없다
        {"wall_ms": -(10**400)},
        {"tokens_in": "100"},
    ],
)
def test_bad_limits_are_refused(config):
    with pytest.raises(FormatError):
        budget.check_budget(_run(), config)

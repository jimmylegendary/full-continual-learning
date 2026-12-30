"""구간과 ΔPPL의 셈(criteria.md 1절). 견주는 값은 이 파일 안에 따로 짠 계산에서 낸다."""

from __future__ import annotations

import math
from fractions import Fraction as F

import numpy
import pytest

from experiments.p1.spk1.judge import stats
from experiments.p1.spk1.judge.cell import observe
from tests.p1.test_judge_common import SEEDS, Sheet, flags, judge, text_rows, value_or_error

NAMES = ("d", "d_name", "rho", "rho_content", "rho_name", "rho_judged", "relation")


def uneven(ctx=(26, 14), write=(17, 16)) -> tuple[Sheet, dict]:
    """쌍마다 맞힌 수가 다른 입력과, 세계마다의 (쌍의 순서대로 적은) 개수."""
    sheet, counts = Sheet((0, 0, 0, 0)), {seed: [] for seed in SEEDS}
    for n, pair in enumerate(sheet.pairs):
        found = {
            "base": n * 7 % 9,
            "ctx": ctx[0] + n * 11 % ctx[1],
            "write": write[0] - 16 + n * 13 % (write[1] + 16),
            "wrong": n * 5 % 8,
        }
        miss = {"write": "rival" if n % 3 else "other"}
        for condition, count in found.items():
            sheet.set(pair, condition, count, miss.get(condition, "other"))
        found["rival"] = (40 - found["write"]) if n % 3 else 0
        counts[pair[0]].append(found)
    return sheet, counts


def values_of(total: dict, questions: int, fixed_floor: F | None = None) -> dict:
    """한 표본의 일곱 값. 정의되지 않으면 없다. `fixed_floor`는 틀린 셈(바닥을 고정)을 만들 때만 준다."""
    acc = {name: F(count, questions) for name, count in total.items()}
    floor = max(acc["base"], F(20, 100)) if fixed_floor is None else fixed_floor
    d, d_name = acc["ctx"] - acc["base"], acc["ctx"] - floor
    found = {"d": d, "d_name": d_name}
    if d > 0 and d_name > 0:
        found["rho"] = (acc["write"] - acc["base"]) / d
        found["rho_content"] = (acc["write"] - acc["wrong"]) / d
        found["rho_name"] = (acc["write"] - floor) / d_name
        found["rho_judged"] = min(found["rho"], found["rho_content"], found["rho_name"])
    if total["write"] + total["rival"]:
        found["relation"] = F(total["write"], total["write"] + total["rival"])
    return found


def totals_of(counts: dict) -> list[dict]:
    """다시 뽑기 10,000번의 조건별 맞힌 수 합."""
    drawn = {
        seed: numpy.random.Generator(numpy.random.PCG64(seed + 50000)).integers(
            0, len(pairs), size=(10000, len(pairs))
        )
        for seed, pairs in counts.items()
    }
    columns = {
        seed: {name: numpy.array([p[name] for p in pairs]) for name in pairs[0]}
        for seed, pairs in counts.items()
    }
    return [
        {
            name: sum(int(columns[seed][name][drawn[seed][n]].sum()) for seed in counts)
            for name in ("base", "ctx", "write", "wrong", "rival")
        }
        for n in range(10000)
    ]


def by_hand(counts: dict, fixed_floor: F | None = None) -> dict:
    """이름 -> (하한, 상한, 남은 수, 뺀 수). 다시 뽑기마다 유리수로 셈한다."""
    size = 40 * sum(len(pairs) for pairs in counts.values())
    found = {name: [] for name in NAMES}
    for total in totals_of(counts):
        for name, value in values_of(total, size, fixed_floor).items():
            found[name].append(value)
    result = {}
    for name, values in found.items():
        values.sort()
        m = len(values)
        low, high = -(-25 * m // 1000), -(-975 * m // 1000)  # 올림
        ends = (values[low - 1], values[high - 1]) if m else (None, None)
        result[name] = (*ends, m, 10000 - m)
    return result


def compact(result: dict) -> dict:
    keys = ("lower", "upper", "kept", "excluded")
    return {name: tuple(result["intervals"][name][key] for key in keys) for name in NAMES}


def test_the_intervals_equal_a_separate_exact_computation():
    sheet, counts = uneven()
    result = judge(sheet)
    expected = by_hand(counts)
    assert compact(result) == expected
    assert [expected["d"][2], expected["rho"][3]] == [10000, 0]
    total = {name: sum(p[name] for ps in counts.values() for p in ps) for name in counts[2000][0]}
    assert {n: result["estimates"][n] for n in NAMES} == values_of(total, 2400)
    assert len({value for value in expected["rho_judged"][:2]}) == 2


def test_the_intervals_of_worlds_with_different_numbers_of_pairs():
    sheet, counts = uneven()
    for index in (3, 24, 41, 42):
        pair = sheet.pairs[index]
        sheet.missing.add((sheet.questions(sheet.pieces(pair)[1])[0], "solo", "base"))
        counts[pair[0]][index % 20] = None
    counts = {seed: [p for p in pairs if p] for seed, pairs in counts.items()}
    assert [len(pairs) for pairs in counts.values()] == [19, 19, 18]
    assert compact(judge(sheet)) == by_hand(counts)


def test_resamples_without_a_denominator_are_left_out_and_counted():
    sheet, counts = uneven(ctx=(1, 17), write=(16, 8))
    result, expected = judge(sheet), by_hand(counts)
    assert compact(result) == expected
    assert 100 < expected["rho"][3] < 9000 and expected["d"][3] == 0
    assert result["intervals"]["rho"]["reason"] == stats.NO_DENOMINATOR
    assert "분모 불안정" in flags(result)


def test_the_nameless_floor_is_computed_again_in_every_resample():
    """acc_바닥 = max(acc_base, 0.20)은 다시 뽑기마다 다시 낸다(criteria.md 1절).

    쌍마다 base의 맞힌 수가 1과 17로 갈려 전체는 9/40 = 0.225다. 어떤 다시 뽑기는 0.20을 넘고 어떤 것은
    넘지 않는다. 다른 조건의 맞힌 수는 모든 쌍에서 같아서 다시 뽑기의 차이는 바닥에서만 나온다. 전체
    표본의 바닥(0.225)을 고정해 쓰는 셈은 D_이름, ρ_이름, ρ_판정의 구간이 다르다. 바닥을 0.20으로 고정한
    셈은 D_이름과 ρ_이름의 구간이 다르다.
    """
    sheet, counts = Sheet((0, 0, 0, 0)), {seed: [] for seed in SEEDS}
    for n, pair in enumerate(sheet.pairs):
        found = {"base": (1, 17)[n % 2], "ctx": 32, "write": 24, "wrong": 2, "rival": 0}
        for condition in ("base", "ctx", "write", "wrong"):
            sheet.set(pair, condition, found[condition])
        counts[pair[0]].append(found)
    totals = totals_of(counts)
    above = sum(F(one["base"], 2400) > F(20, 100) for one in totals)
    assert 1000 < above < 9000  # 두 갈래의 바닥이 다 나온다
    whole = F(sum(p["base"] for pairs in counts.values() for p in pairs), 2400)
    assert whole == F(9, 40)
    expected = by_hand(counts)
    for floor, names in (
        (whole, ("d_name", "rho_name", "rho_judged")),
        (F(20, 100), ("d_name", "rho_name")),
    ):
        wrong = by_hand(counts, fixed_floor=floor)
        for name in names:
            assert wrong[name] != expected[name], (floor, name)
    assert compact(judge(sheet)) == expected


def test_the_order_of_the_pairs_reaches_the_interval():
    """쌍의 순서가 다르면 값이 달라지는 입력이다. 위의 시험이 순서를 실제로 본다는 뜻이다."""
    _, counts = uneven()
    turned = {seed: pairs[1:] + pairs[:1] for seed, pairs in counts.items()}
    assert by_hand(turned)["d"] != by_hand(counts)["d"]


@pytest.mark.parametrize(
    "m, expected",
    [(10000, (250, 9750)), (9999, (250, 9750)), (9900, (248, 9653)), (41, (2, 40)), (1, (1, 1))],
)
def test_the_ranks_round_up(m, expected):
    assert stats.ranks(m) == expected


def test_a_short_interval_reads_the_ranks_without_interpolation():
    values = [(n * 37) % 101 for n in range(101)]  # 0 ~ 100이 한 번씩
    found = stats.interval(values, 7)
    assert (found.lower, found.upper) == (F(2, 7), F(98, 7))  # 3번째와 99번째
    keep = numpy.array([value != 1 for value in values])
    found = stats.interval(values, 7, keep, "x")
    assert (found.lower, found.upper) == (F(3, 7), F(98, 7))  # ⌈2.5⌉번째와 ⌈97.5⌉번째
    assert (found.kept, found.excluded, found.reason) == (100, 1, "x")


def test_close_ratios_keep_their_exact_order():
    numerators, denominators = [5000, 5001, 4999, 5000], [12000, 12001, 11999, 11999]
    exact = sorted(F(n, d) for n, d in zip(numerators, denominators))
    keys = stats._order_keys(numpy.array(numerators), numpy.array(denominators))
    order = numpy.argsort(keys)
    assert [F(numerators[i], denominators[i]) for i in order] == exact
    with pytest.raises(ValueError):
        stats._order_keys(numpy.array([1]), numpy.array([1 << 21]))


@pytest.mark.parametrize("excluded, unstable", [(100, False), (101, True)])
def test_more_than_one_percent_left_out_is_unstable(excluded, unstable):
    good, bad = (480, 1920, 1440, 480, 0), (480, 480, 480, 480, 0)
    sums = numpy.array([bad] * excluded + [good] * (10000 - excluded))
    found = stats.intervals(sums, 2400)["rho_judged"]
    assert (found.kept, found.excluded, found.unstable) == (10000 - excluded, excluded, unstable)
    assert (found.lower, found.upper) == (F(2, 3), F(2, 3))


def test_every_reported_statistic_is_a_fraction():
    result = judge(uneven()[0])
    for name in NAMES:
        for value in (
            result["estimates"][name],
            result["intervals"][name]["lower"],
            result["intervals"][name]["upper"],
        ):
            assert type(value) is F, name
    assert all(type(found["ratio"]) is F for found in result["accuracy"].values())


# --- 정의되지 않는 값 --------------------------------------------------------------------


def test_no_resample_with_a_denominator_gives_empty_intervals():
    result = judge(Sheet((4, 8, 8, 4)))
    assert result["order"] == 5
    for name in ("rho", "rho_content", "rho_name", "rho_judged"):
        assert result["intervals"][name] == {
            "lower": None, "upper": None, "kept": 0, "excluded": 10000,
            "reason": stats.NO_DENOMINATOR,
        }  # fmt: skip
    assert result["intervals"]["d"]["lower"] == F(1, 10)


def test_a_world_without_a_valid_pair_is_a_sample_problem():
    sheet = Sheet((4, 32, 24, 4))
    for pair in sheet.pairs:
        if pair[0] == 2001:
            sheet.unwritten.add(sheet.pieces(pair)[0])
    result = judge(sheet)
    assert result["order"] == 2
    assert result["by_world"]["toy1-main-2001"]["pairs"] == 0
    assert result["by_world"]["toy1-main-2001"]["estimates"]["rho_judged"] is None
    nothing = Sheet((4, 32, 24, 4))
    nothing.unwritten.update(nothing.pieces(pair)[0] for pair in nothing.pairs)
    result = judge(nothing)
    assert (result["order"], result["pairs"]) == (2, 0)
    assert result["accuracy"]["base"]["ratio"] is None
    assert result["intervals"]["d"]["kept"] == 0 and result["intervals"]["d"]["reason"]


def test_without_a_correct_or_rival_answer_the_relation_is_undefined():
    result = judge(Sheet((4, 32, 0, 4)))
    assert result["estimates"]["relation"] is None
    assert result["intervals"]["relation"] == {
        "lower": None, "upper": None, "kept": 0, "excluded": 10000, "reason": stats.NO_RELATION,
    }  # fmt: skip
    assert result["order"] == 8 and result["orders"]["10"] is False


# --- 일반 글 ---------------------------------------------------------------------------


def test_the_perplexity_divides_by_8160_tokens():
    rows = text_rows("x", 0.0)
    for row in rows:
        row["nll_sum"] = 255 * 2.0
    assert stats.nll_total(rows) == 8160 * 2.0
    assert stats.perplexity(8160 * 2.0) == math.exp(2.0)
    assert stats.ppl_ratio(8160 * 2.5, 8160 * 2.0) == math.exp(2.5) / math.exp(2.0)


def test_an_incomplete_text_is_not_a_measurement():
    rows = text_rows("x", 5.0)
    assert stats.nll_total(rows) == 5.0
    assert stats.nll_total(rows[1:]) is None
    assert stats.nll_total([*rows[:-1], {**rows[-1], "tokens": 254}]) is None
    assert stats.nll_total([]) is None


def test_a_perplexity_beyond_float64_is_infinite():
    assert stats.perplexity(8160 * 1000.0) == math.inf
    assert stats.ppl_ratio(8160 * 1000.0, 0.0) == math.inf
    assert stats.ppl_ratio(math.inf, 0.0) == math.inf


def test_a_sum_of_ratios_beyond_float64_makes_the_mean_infinite():
    summary = value_or_error(stats.ppl_summary, {"a": 1e308, "b": 1e308, "c": 1.0})
    assert summary == stats.PplSummary({"a": 1e308, "b": 1e308, "c": 1.0}, (), math.inf)
    assert summary.passed is False
    assert stats.ppl_summary({"a": 1e308, "b": 1.0}).mean == 5e307


def test_the_mean_of_the_ratios_is_one_exact_sum_and_one_comparison():
    assert stats.ppl_summary({n: 1.01 for n in range(24)}).passed
    ratios = (1.0, 1.001, 1.01, 1.019, 1.02)  # 차례로 더하면 1.01을 넘는 것으로 나온다
    running = 0.0
    for ratio in ratios:
        running += ratio
    exact = math.fsum(ratios) / len(ratios)
    assert (running / len(ratios) <= 1.01) != (exact <= 1.01)
    summary = stats.ppl_summary(dict(enumerate(ratios)))
    assert (summary.mean, summary.passed) == (exact, exact <= 1.01)
    # Python의 sum은 보정한 합이라 위의 수로는 fsum과 갈리지 않는다. 이 셋에서는 갈린다.
    tiny = {"a": 1.0, "b": 2.0**-53, "c": 2.0**-107}
    assert stats.ppl_summary(tiny).mean == (1 + 2.0**-52) / 3


@pytest.mark.parametrize(
    "ratio, boundary",
    [(1.01, True), (1.01 + 9e-10, True), (1.01 - 9e-10, True), (1.01 + 2e-9, False), (1.0, False)],
)
def test_the_perplexity_boundary_is_within_one_billionth(ratio, boundary):
    assert stats.ppl_summary({"x": ratio}).boundary is boundary


def test_the_observed_pairs_follow_the_smaller_context_and_the_piece_number():
    observed = observe(Sheet().build())
    found = [tuple(p.id.split("/", 1)[1] for p in pair) for pair in observed.worlds[0].valid_pairs]
    assert found[:6] == [
        ("c0/p1", "c4/p1"), ("c0/p2", "c4/p2"), ("c0/p3", "c4/p3"),
        ("c0/p4", "c4/p4"), ("c0/p5", "c4/p5"), ("c1/p1", "c5/p1"),
    ]  # fmt: skip
    assert len(found) == 20

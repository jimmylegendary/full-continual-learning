"""통계와 구간(criteria.md 1절). 개수에서 나온 것은 유리수, ΔPPL은 float64다.

**다시 뽑기의 셈.** 다시 뽑기마다 정수 개수의 합만 numpy로 내고, 비율의 순서는 정수 열쇠
`floor(분자 × 2^40 ÷ 분모)`로 정한다. 두 비율 p/q < p'/q'의 차이는 1/(q·q') 이상이라 q·q' ≤
2^40이면 열쇠도 작다(적어도 1). 같은 비율은 열쇠가 같다. 그래서 부동소수로 나누지 않고도 순서가
유리수의 순서와 같다. `_order_keys`가 이 조건을 확인한다. 읽은 순번의 값은 `Fraction`이다.

문서가 비워 둔 것과 여기서 정한 것:

- 유효한 쌍이 하나도 없는 세계는 다시 뽑지 않고 건너뛴다(뽑을 것이 없다). 그런 입력은 순서 2에
  걸리므로 구간은 참고로만 나온다.
- 일반 글의 NLL 합은 저장된 구간별 합을 구간 번호 순으로 float64에 더한다.
- perplexity가 float64를 넘으면 유한하지 않은 것으로 본다. 비율의 합이 넘으면 비율 평균은 +∞다.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction

import numpy

from experiments.p1.spk1.judge import limits

COUNTS = ("base", "ctx", "write", "wrong", "rival")
RHOS = ("rho", "rho_content", "rho_name")
_SHIFT = 40


# --- 점추정 -----------------------------------------------------------------------


@dataclass(frozen=True)
class Estimates:
    """정의되지 않은 값은 None이다."""

    floor: Fraction | None = None  # acc_바닥
    d: Fraction | None = None
    d_name: Fraction | None = None
    rho: Fraction | None = None
    rho_content: Fraction | None = None
    rho_name: Fraction | None = None
    rho_judged: Fraction | None = None  # ρ_판정
    relation: Fraction | None = None  # R_관계


def estimate(counts: Mapping[str, int], questions: int) -> Estimates:
    """`counts`는 `COUNTS`의 수. D나 D_이름이 0 이하면 ρ 계열을 셈하지 않는다(순서 5)."""
    if questions == 0:
        return Estimates()
    base, ctx, write, wrong = (Fraction(counts[name], questions) for name in COUNTS[:4])
    floor = max(base, limits.NAMELESS_FLOOR)
    d, d_name = ctx - base, ctx - floor
    named = counts["write"] + counts["rival"]
    relation = Fraction(counts["write"], named) if named else None
    if d <= 0 or d_name <= 0:
        return Estimates(floor, d, d_name, relation=relation)
    rhos = (write - base) / d, (write - wrong) / d, (write - floor) / d_name
    return Estimates(floor, d, d_name, *rhos, min(rhos), relation)


# --- bootstrap --------------------------------------------------------------------


@dataclass(frozen=True)
class Interval:
    lower: Fraction | None
    upper: Fraction | None
    kept: int  # 남은 다시 뽑기 m
    excluded: int  # 뺀 수
    reason: str | None = None  # 뺀 이유(뺀 것이 있을 때)

    @property
    def unstable(self) -> bool:
        """뺀 비율이 상한을 넘는가."""
        total = self.kept + self.excluded
        return total > 0 and Fraction(self.excluded, total) > limits.MAX_EXCLUDED_SHARE


def ranks(kept: int) -> tuple[int, int]:
    """남은 m개를 오름차순으로 놓았을 때 하한과 상한의 순번(1부터)."""
    return math.ceil(limits.LOWER_SHARE * kept), math.ceil(limits.UPPER_SHARE * kept)


def _order_keys(numerators: numpy.ndarray, denominators: numpy.ndarray) -> numpy.ndarray:
    if denominators.size and (
        denominators.min() <= 0
        or denominators.max() > 1 << (_SHIFT // 2)
        or numpy.abs(numerators).max() > 1 << (62 - _SHIFT)
    ):
        raise ValueError("counts are too large for the exact order keys")
    return (numerators << _SHIFT) // denominators


def interval(numerators, denominators, keep=None, reason: str | None = None) -> Interval:
    """비율들의 순서 통계 구간. `keep`이 거짓인 다시 뽑기는 뺀다."""
    numerators = numpy.asarray(numerators, dtype=numpy.int64)
    denominators = numpy.broadcast_to(
        numpy.asarray(denominators, dtype=numpy.int64), numerators.shape
    )
    total = len(numerators)
    if keep is not None:
        numerators, denominators = numerators[keep], denominators[keep]
    kept = len(numerators)
    excluded = total - kept
    reason = reason if excluded else None
    if kept == 0:
        return Interval(None, None, 0, excluded, reason or "다시 뽑기가 없다")
    order = numpy.argsort(_order_keys(numerators, denominators), kind="stable")
    ends = [
        Fraction(int(numerators[order[rank - 1]]), int(denominators[order[rank - 1]]))
        for rank in ranks(kept)
    ]
    return Interval(*ends, kept, excluded, reason)


def resample(worlds: Iterable[tuple[int, Sequence[Mapping[str, int]]]]) -> numpy.ndarray:
    """(다시 뽑기, `COUNTS`)의 정수 합. `worlds`는 (world_seed, 쌍마다의 개수)이고 쌍은 정한 순서다."""
    sums = numpy.zeros((limits.RESAMPLES, len(COUNTS)), dtype=numpy.int64)
    for seed, pairs in worlds:
        if not pairs:
            continue
        table = numpy.array([[pair[name] for name in COUNTS] for pair in pairs], dtype=numpy.int64)
        generator = numpy.random.Generator(
            numpy.random.PCG64(seed + limits.BOOTSTRAP_SEED_OFFSET)
        )
        chosen = generator.integers(0, len(pairs), size=(limits.RESAMPLES, len(pairs)))
        sums += table[chosen].sum(axis=1)
    return sums


NO_DENOMINATOR = "D나 D_이름이 0 이하인 다시 뽑기"
NO_RELATION = "correct + rival이 0인 다시 뽑기"


def intervals(sums: numpy.ndarray, questions: int) -> dict[str, Interval]:
    """다시 뽑기의 합에서 낸 95% 구간. `questions`는 다시 뽑기 하나의 질문 수(모두 같다)."""
    names = ("d", "d_name", *RHOS, "rho_judged", "relation")
    if questions == 0:
        return dict.fromkeys(names, Interval(None, None, 0, 0, "유효한 쌍이 없다"))
    base, ctx, write, wrong, rival = numpy.asarray(sums, dtype=numpy.int64).T
    # acc_바닥 = floor / (scale × questions). 이름 없는 바닥은 1/5이라 scale은 5다.
    scale = limits.NAMELESS_FLOOR.denominator
    floor = numpy.maximum(scale * base, limits.NAMELESS_FLOOR.numerator * questions)
    d, d_name = ctx - base, scale * ctx - floor
    keep = (d > 0) & (d_name > 0)
    rhos = {
        "rho": (write - base, d),
        "rho_content": (write - wrong, d),
        "rho_name": (scale * write - floor, d_name),
    }
    found = {"d": interval(d, questions), "d_name": interval(d_name, scale * questions)}
    for name, (numerators, denominators) in rhos.items():
        found[name] = interval(numerators, denominators, keep, NO_DENOMINATOR)
    # ρ_판정: 다시 뽑기 안에서 세 값의 최솟값
    tops = numpy.stack([numerators[keep] for numerators, _ in rhos.values()])
    bottoms = numpy.stack([denominators[keep] for _, denominators in rhos.values()])
    smallest = _order_keys(tops, bottoms).argmin(axis=0)[None]
    lowest = [numpy.take_along_axis(a, smallest, axis=0)[0] for a in (tops, bottoms)]
    judged = interval(*lowest)
    excluded = int((~keep).sum())
    found["rho_judged"] = Interval(
        judged.lower, judged.upper, judged.kept, excluded, NO_DENOMINATOR if excluded else None
    )
    named = write + rival
    found["relation"] = interval(write, named, named > 0, NO_RELATION)
    return {name: found[name] for name in names}


# --- 일반 글의 perplexity -----------------------------------------------------------


def nll_total(rows: Iterable[Mapping]) -> float | None:
    """가지 하나의 32구간 NLL 합. 구간이 빠졌거나 token 수가 다르면 None(재지 않았다)."""
    by_window = {row["window"]: row for row in rows}
    if set(by_window) != set(range(limits.WINDOWS)):
        return None
    total = 0.0
    for window in range(limits.WINDOWS):
        row = by_window[window]
        if row["tokens"] != limits.WINDOW_TOKENS - 1:
            return None
        total += math.inf if row["nll_sum_nonfinite"] else row["nll_sum"]
    return total


def perplexity(total: float) -> float:
    try:
        return math.exp(total / limits.COUNTED_TOKENS)
    except OverflowError:
        return math.inf


def ppl_ratio(total: float, empty_total: float) -> float:
    """쓴 가지 ÷ 빈 가지. 쓴 가지가 유한하지 않으면 +∞다. 빈 가지는 유한해야 한다."""
    written = perplexity(total)
    return written / perplexity(empty_total) if math.isfinite(written) else math.inf


def mean_ratio(ratios: Collection[float]) -> float:
    """비율의 평균. 유한한 비율들의 합이 float64의 범위를 넘으면 +∞다."""
    try:
        return math.fsum(ratios) / len(ratios)
    except OverflowError:
        return math.inf


@dataclass(frozen=True)
class PplSummary:
    ratios: dict[str, float]  # 평균에 드는 가지 -> 비율
    unmeasured: tuple[str, ...]  # 평균에 들어야 하는데 재지 않은 가지
    mean: float | None  # 재지 않은 것이 있거나 드는 가지가 없으면 None

    @property
    def passed(self) -> bool:
        """ΔPPL ≤ +1%. float64 비교 한 번이다."""
        return self.mean is not None and self.mean <= limits.MAX_PPL_RATIO

    @property
    def boundary(self) -> bool:
        return (
            self.mean is not None
            and abs(self.mean - limits.MAX_PPL_RATIO) <= limits.PPL_BOUNDARY
        )


def ppl_summary(ratios: Mapping[str, float | None]) -> PplSummary:
    """`ratios`는 평균에 드는 가지마다의 비율이고 재지 않았으면 None이다."""
    unmeasured = tuple(branch for branch, ratio in ratios.items() if ratio is None)
    measured = {branch: ratio for branch, ratio in ratios.items() if ratio is not None}
    mean = None
    if measured and not unmeasured:
        mean = mean_ratio(measured.values())
    return PplSummary(measured, unmeasured, mean)

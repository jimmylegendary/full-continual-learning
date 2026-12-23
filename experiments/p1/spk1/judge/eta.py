"""η를 고르는 규칙과 보정 관문(criteria.md 4절). 모두 순수 함수다.

- `gate(world, control)`: 보정 세계의 `base`와 `ctx`에서 관문의 네 조건을 본다.
- `candidate(...)`: η 하나의 결과(맞힌 수, 평균 log-prob, ΔPPL의 비율 평균)를 만든다.
- `step(results)`: 지금까지의 결과에서 다음에 돌릴 η나, 고른 값을 준다. 규칙을 처음부터 다시
  따라가므로 결과를 넣은 순서와 상관없다.
- `calibration_record`, `chosen_etas`: 보정 결과 파일의 한 기반과, 그 파일에서 η를 다시 셈하기.

η는 `Decimal`로 셈하고 글자는 지수 없는 십진 표기(`decimal_text`)다.

문서가 비워 둔 것과 여기서 정한 것:

- 발산한 보정 가지가 하나라도 있는 η는 평균 log-prob을 −∞로 본다. 쓰기 중의 발산(a)만이 아니라
  첫 답 자리로 발산한 가지(b)도 그렇다.
- log-prob의 두 꼴 가운데 하나라도 유한하지 않으면 그 질문의 값은 유한하지 않은 것이다.
- 규칙이 돌리라고 하지 않은 η의 결과는 고르는 데 쓰지 않고 `unplanned`에 이름만 적는다.
- 보정 결과 파일에서 −∞인 평균 log-prob과 +∞인 비율 평균은 null이다.
- 출력이나 일반 글이 빠진 보정 결과로는 고르지 않는다(`Incomplete`). 다시 돌려 채운다.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from experiments.p1.spk1.common import ids
from experiments.p1.spk1.judge import divergence, limits, score, stats
from experiments.p1.spk1.judge.score import CORRECT, FORMAT_FAIL, MAIN, World

FIRST_GRID = tuple(map(Decimal, ("0.01", "0.1", "1", "10", "100")))
WIDENINGS = 2
NARROW = (Decimal("0.3"), Decimal("3"))
STOPPED_AT_GATE = "보정 단계에서 걸림"

HIGH_BASE = "바닥이 높다"
LOW_CEILING = "천장이 낮다"
LOW_NAMED_CEILING = "이름 없는 바닥 위의 천장이 낮다"
BAD_FORMAT = "형식이 맞지 않는다"


class Incomplete(ValueError):
    """보정 결과에 빠진 것이 있다."""


class MeasurementError(ValueError):
    """재는 쪽의 오류다. 관문도 η 고르기도 여기서 멈춘다(3절의 순서 1과 같다)."""


def decimal_text(eta: Decimal) -> str:
    """지수 없는 십진 표기. `Decimal("1E+1")` → `10`."""
    return format(eta.normalize(), "f")


# --- 관문 ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Gate:
    questions: int
    base: int  # 맞힌 수
    ctx: int
    ctx_format_fail: int

    @property
    def conditions(self) -> list[str]:
        """걸린 조건. 비어 있으면 통과다."""
        base, ctx, failed = (
            Fraction(count, self.questions) for count in (self.base, self.ctx, self.ctx_format_fail)
        )
        found = {
            HIGH_BASE: base > limits.MAX_BASE,
            LOW_CEILING: ctx - base < limits.MIN_D_LOWER,
            LOW_NAMED_CEILING: ctx - max(base, limits.NAMELESS_FLOOR) < limits.MIN_D_NAME_LOWER,
            BAD_FORMAT: failed > limits.MAX_CTX_FORMAT_FAIL,
        }
        return [name for name, hit in found.items() if hit]


def _main_questions(world: World) -> list[str]:
    return [question for questions in world.main.values() for question in questions]


def gate(world: World, control: Iterable[Mapping]) -> Gate:
    """보정 세계의 `base`와 `ctx`의 본 판정 질문으로 본다."""
    grades = score.grade(world, control)
    counts = {"base": [0, 0], "ctx": [0, 0]}
    questions = _main_questions(world)
    for condition, found in counts.items():
        for question in questions:
            grade = grades.get((question, MAIN[0], condition))
            if grade is None:
                raise Incomplete(f"{world.id}: no {condition} answer for {question}")
            if not grade.finite:
                raise MeasurementError(
                    f"{world.id}: {condition}의 본 판정 생성에서 첫 답 자리 logit이 유한하지 않다"
                )
            found[0] += grade.label == CORRECT
            found[1] += grade.label == FORMAT_FAIL
    return Gate(len(questions), counts["base"][0], *counts["ctx"])


# --- η 하나의 결과 ----------------------------------------------------------------------


@dataclass(frozen=True)
class Candidate:
    eta: Decimal
    correct: int
    questions: int
    mean_logprob: float = -math.inf  # 정답 값의 평균 log-prob
    mean_ratio: float = math.inf  # perplexity 비율의 평균
    diverged: tuple[str, ...] = ()  # 발산한 보정 가지

    @property
    def accuracy(self) -> Fraction:
        return Fraction(self.correct, self.questions)

    @property
    def passed(self) -> bool:
        return self.mean_ratio <= limits.MAX_PPL_RATIO


def candidate(
    world: World,
    eta: Decimal,
    branches: Mapping[str, str],
    metas: Mapping[str, Mapping],
    answers: Iterable[Mapping],
    general_text: Iterable[Mapping],
    empty_total: float,
) -> Candidate:
    """`branches`는 조각 id -> 이 η의 가지 id, `empty_total`은 빈 가지의 일반 글 NLL 합이다."""
    mine = set(branches.values())
    grades = score.grade(world, [row for row in answers if row["branch_id"] in mine])
    correct, logprobs, diverged = 0, [], []
    for piece, questions in world.main.items():
        branch = branches[piece]
        found = [grades.get((question, MAIN[0], "write")) for question in questions]
        flags = [None if grade is None else grade.finite for grade in found]
        status = divergence.branch_status(metas.get(branch), flags)
        if status == divergence.UNSEEN:
            raise Incomplete(f"{world.id}, η {decimal_text(eta)}: {branch} has no full output")
        if status == divergence.DIVERGED:
            diverged.append(branch)
            continue
        for question, grade in zip(questions, found):
            correct += grade.label == CORRECT
            logprobs.append(score.answer_logprob(world.oracle[question], grade.row))
    total = len(_main_questions(world))
    mean = -math.inf
    if not diverged and None not in logprobs:
        mean = math.fsum(logprobs) / total
    ratio = _mean_ratio(world, eta, branches, diverged, general_text, empty_total)
    return Candidate(eta, correct, total, mean, ratio, tuple(diverged))


def _mean_ratio(world, eta, branches, diverged, general_text, empty_total: float) -> float:
    """가지 넷(plan의 `general_text_pieces`)의 비율 평균. 하나라도 유한하지 않으면 +∞다."""
    if not math.isfinite(stats.perplexity(empty_total)):
        raise MeasurementError("빈 가지의 일반 글 perplexity가 유한하지 않다")
    rows: dict[str, list] = {branches[p]: [] for p in world.plan["general_text_pieces"]}
    if set(rows) & set(diverged):
        return math.inf
    for row in general_text:
        if row["branch_id"] in rows:
            rows[row["branch_id"]].append(row)
    ratios = []
    for branch, found in rows.items():
        total = stats.nll_total(found)
        if total is None:
            raise Incomplete(f"{world.id}, η {decimal_text(eta)}: {branch} has no general text")
        ratios.append(stats.ppl_ratio(total, empty_total))
    return stats.ppl_summary(dict(enumerate(ratios))).mean


# --- 고르기 ----------------------------------------------------------------------------


def best(candidates: Iterable[Candidate]) -> tuple[Candidate, str]:
    """5번의 규칙 전체. (고른 것, 처음 해당한 갈래)."""
    candidates = list(candidates)
    if passed := [c for c in candidates if c.passed]:
        return max(passed, key=lambda c: (c.accuracy, c.mean_logprob, -c.eta)), "가"
    if finite := [c for c in candidates if math.isfinite(c.mean_ratio)]:
        return min(finite, key=lambda c: (c.mean_ratio, c.eta)), "나"
    return min(candidates, key=lambda c: c.eta), "다"


def best_without_perplexity(candidates: Iterable[Candidate]) -> Candidate:
    """8번: perplexity 조건 없이 고른 것. 읽는 데만 쓴다."""
    return max(candidates, key=lambda c: (c.accuracy, c.mean_logprob, -c.eta))


@dataclass(frozen=True)
class Step:
    planned: tuple[Decimal, ...]  # 지금까지 규칙이 돌리라고 한 η 전부(돌린 순서)
    to_run: tuple[Decimal, ...]  # 그 가운데 결과가 없는 것. 비어 있으면 끝났다
    chosen: Candidate | None = None
    branch: str | None = None  # 고른 갈래: 가, 나, 다
    without_perplexity: Candidate | None = None
    unplanned: tuple[Decimal, ...] = ()


def step(results: Mapping[Decimal, Candidate]) -> Step:
    """2 ~ 5번의 절차. 첫 격자, 많아야 두 번의 넓히기, 한 번의 좁혀 보기."""
    planned = list(FIRST_GRID)

    def missing() -> tuple[Decimal, ...]:
        return tuple(eta for eta in planned if eta not in results)

    def winner() -> Decimal:
        return best(results[eta] for eta in planned)[0].eta

    if missing():
        return Step(tuple(planned), missing())
    for _ in range(WIDENINGS):
        chosen = winner()
        if chosen == min(planned):
            planned.append(chosen / 10)
        elif chosen == max(planned):
            planned.append(chosen * 10)
        else:
            break
        if missing():
            return Step(tuple(planned), missing())
    chosen = winner()
    planned += [chosen * factor for factor in NARROW]
    if missing():
        return Step(tuple(planned), missing())
    ran = [results[eta] for eta in planned]
    return Step(
        tuple(planned),
        (),
        *best(ran),
        best_without_perplexity(ran),
        tuple(sorted(set(results) - set(planned))),
    )


# --- 보정 결과 파일 -----------------------------------------------------------------------


def _candidate_record(found: Candidate) -> dict:
    return {
        "eta": decimal_text(found.eta),
        "correct": found.correct,
        "questions": found.questions,
        "mean_logprob": found.mean_logprob if math.isfinite(found.mean_logprob) else None,
        "mean_ratio": found.mean_ratio if math.isfinite(found.mean_ratio) else None,
        "diverged": list(found.diverged),
    }


def _candidate(record: Mapping) -> Candidate:
    logprob, ratio = record["mean_logprob"], record["mean_ratio"]
    return Candidate(
        Decimal(record["eta"]),
        record["correct"],
        record["questions"],
        -math.inf if logprob is None else logprob,
        math.inf if ratio is None else ratio,
        tuple(record["diverged"]),
    )


def calibration_record(found: Gate, results: Mapping[int, Mapping[Decimal, Candidate]]) -> dict:
    """한 기반의 보정 결과. `results`는 k -> (η -> 결과)다."""
    steps = {}
    for k in sorted(results):
        state = step(results[k])
        ran = [results[k][eta] for eta in state.planned if eta in results[k]]
        steps[str(k)] = {
            "candidates": [_candidate_record(one) for one in ran],
            "to_run": [decimal_text(eta) for eta in state.to_run],
            "unplanned": [decimal_text(eta) for eta in state.unplanned],
            "chosen": state.chosen and decimal_text(state.chosen.eta),
            "rule": state.branch,
            "without_perplexity": state.without_perplexity
            and _candidate_record(state.without_perplexity),
        }
    return {"gate": {**vars(found), "conditions": found.conditions}, "k": steps}


def chosen_etas(record: Mapping, ks: Sequence[int], *, rehearsal: bool = False):
    """보정 결과 파일의 한 기반에서 다시 셈한 것: k -> η의 글자, 또는 `STOPPED_AT_GATE`.

    적힌 `chosen`과 `conditions`는 읽지 않는다. `rehearsal`(소형 모델)에서는 관문에 걸려도 η를
    셈한다. 무작위 초기화 모델은 언제나 관문에 걸려 뒤의 경로를 돌려 볼 수 없기 때문이다.
    """
    counts = record["gate"]
    found = Gate(*(counts[name] for name in ("questions", "base", "ctx", "ctx_format_fail")))
    if found.conditions and not rehearsal:
        return STOPPED_AT_GATE
    etas = {}
    for k in ks:
        results = {
            Decimal(one["eta"]): _candidate(one) for one in record["k"][str(k)]["candidates"]
        }
        state = step(results)
        if state.chosen is None:
            missing = ", ".join(map(decimal_text, state.to_run))
            raise Incomplete(f"k = {k}: the calibration has not run η {missing}")
        etas[k] = decimal_text(state.chosen.eta)
    return etas


def write_hash(settings: Mapping, eta: str) -> str:
    """쓰기 설정의 여덟 키에 η를 넣은 hash."""
    return ids.write_settings_hash({**settings, "eta": float(eta)})

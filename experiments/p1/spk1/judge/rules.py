"""칸 하나의 판정: criteria.md 3절의 순서표와 표시, 5.1절의 묶음, 5.4절의 읽기 갈림.

`judge_cell(Observed)`가 사전 하나를 준다. 위에서부터 처음 걸린 행이 판정이고, 걸리지 않은
행의 조건도 참·거짓으로 모두 있다(셈할 수 없으면 None). 값은 `Fraction`이나 정수 개수이고
JSON으로 옮기는 것은 `tables.py`가 한다.

문서가 비워 둔 것과 여기서 정한 것:

- 「걸친다」: 구간의 하한 < 임계 ≤ 상한. 순서 7의 두 부등호와 같다. 임계 둘(0.25, 0.5) 가운데
  꼭 하나를 걸치고 점추정으로 판정한 칸(순서 8, 10, 11)에 「경계」를 붙인다.
- 빈 가지의 일반 글을 재지 않았으면 비율을 낼 수 없으므로 평균에 드는 가지를 모두 재지 않은
  것으로 본다(순서 9).
- 「분모 불안정」, 발산의 두 표시, ΔPPL의 「경계」는 판정이 무엇이든 붙는다.
- ρ로 낸 판정은 순서 7, 8, 10의 ρ_판정 자리에 ρ와 그 구간을 넣은 것이다. 언제나 함께 적는다.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction

from experiments.p1.spk1.common import ids
from experiments.p1.spk1.judge import eta, limits, stats
from experiments.p1.spk1.judge.cell import (
    CONDITIONS,
    Observed,
    ObservedWorld,
    pair_counts,
)
from experiments.p1.spk1.judge.divergence import DIVERGED, FINITE, UNSEEN
from experiments.p1.spk1.judge.score import CORRECT, FORMAT_FAIL, MAIN
from experiments.p1.spk1.judge.settings import STEPS

SUCCESS, REFUTED, MIDDLE, INVALID = "성공", "반증", "중간", "INVALID"
UNDECIDED, NOT_RUN = "판정 불가", "NOT RUN"
PRELIMINARY = "예비"

JUDGEMENTS = {
    1: INVALID,
    2: "판정 불가(표본)",
    3: "판정 불가(바닥이 높다)",
    4: "판정 불가(틀린 조각 대조가 높다)",
    5: "판정 불가(분모 없음)",
    6: "판정 불가(천장이 낮다)",
    7: "판정 불가(정밀도)",
    8: REFUTED,
    9: "판정 불가(원능력 측정 없음)",
    10: SUCCESS,
    11: MIDDLE,
}
AT_CALIBRATION = "판정 불가(보정 단계)"
SPLIT_READING = "판정 불가(읽기 갈림)"

# 표시
PPL_FAILED = "원능력 조건 미충족"
NAME_ONLY = "이름 일치 수준"
MANY_DIVERGED = "발산"
MANY_UNSEEN = "발산 미확인"
BOUNDARY = "경계"
UNSTABLE = "분모 불안정"


def kind_of(judgement: str) -> str:
    """성공, 반증, 중간, 판정 불가, INVALID, NOT RUN 가운데 하나."""
    return UNDECIDED if judgement.startswith(UNDECIDED) else judgement


def flag(name: str, of: str | None = None) -> dict:
    return {"name": name, "of": of}


def flag_text(found: Mapping) -> str:
    return found["name"] if found["of"] is None else f"{found['name']}({found['of']})"


# --- 순서표 -----------------------------------------------------------------------


@dataclass(frozen=True)
class Evidence:
    """순서표가 읽는 값 전부."""

    problems: tuple[str, ...]
    pairs_by_world: dict[str, int]
    accuracy: dict[str, Fraction | None]  # 조건 -> 정답률
    estimates: stats.Estimates
    intervals: dict[str, stats.Interval]
    ctx_format_fail: Fraction | None
    ppl: stats.PplSummary
    diverged: int
    unseen: int


def _below(value, limit) -> bool:
    return value is not None and value < limit


def _straddles(interval: stats.Interval, limit: Fraction) -> bool:
    return interval.lower is not None and interval.lower < limit <= interval.upper


def _rho_rows(e: Evidence, rho: Fraction | None, interval: stats.Interval) -> dict:
    """ρ_판정(이나 ρ)을 읽는 세 행. ρ가 정의되지 않으면 None이다."""
    if rho is None:
        return {7: None, 8: None, 10: None}
    relation = e.intervals["relation"].lower
    return {
        7: _straddles(interval, limits.REFUTE_RHO) and _straddles(interval, limits.SUCCESS_RHO),
        8: rho < limits.REFUTE_RHO,
        10: rho >= limits.SUCCESS_RHO
        and e.ppl.passed
        and relation is not None
        and relation > limits.RELATION_LOWER
        and e.diverged + e.unseen <= limits.MAX_LOST_BRANCHES,
    }


def order_table(e: Evidence, *, by_rho: bool = False) -> dict[int, bool | None]:
    """순서 1 ~ 10의 조건. 11은 나머지다."""
    known = e.accuracy["base"] is not None
    d, d_name = e.estimates.d, e.estimates.d_name
    counts = e.pairs_by_world.values()
    name = "rho" if by_rho else "rho_judged"
    rows = {
        1: bool(e.problems),
        2: sum(counts) < limits.MIN_PAIRS
        or len(counts) < limits.WORLDS
        or min(counts) < limits.MIN_PAIRS_PER_WORLD,
        3: e.accuracy["base"] > limits.MAX_BASE if known else None,
        4: e.accuracy["wrong"] > limits.MAX_WRONG if known else None,
        5: d <= 0 or d_name <= 0 if known else None,
        6: _below(e.intervals["d"].lower, limits.MIN_D_LOWER)
        or _below(e.intervals["d_name"].lower, limits.MIN_D_NAME_LOWER)
        or e.ctx_format_fail > limits.MAX_CTX_FORMAT_FAIL
        if known
        else None,
        9: bool(e.ppl.unmeasured),
        **_rho_rows(e, getattr(e.estimates, name), e.intervals[name]),
    }
    return {order: rows[order] for order in range(1, 11)}


def first_row(rows: Mapping[int, bool | None]) -> int:
    return next((order for order in sorted(rows) if rows[order]), 11)


def flags_of(e: Evidence, order: int) -> list[dict]:
    found = []
    rho = e.estimates.rho_judged
    if order == 11 and rho is not None and rho >= limits.SUCCESS_RHO:
        if not e.ppl.passed:
            found.append(flag(PPL_FAILED))
        relation = e.intervals["relation"].lower
        if relation is None or relation <= limits.RELATION_LOWER:
            found.append(flag(NAME_ONLY))
    if e.diverged > limits.MAX_LOST_BRANCHES:
        found.append(flag(MANY_DIVERGED))
    elif e.diverged + e.unseen > limits.MAX_LOST_BRANCHES:
        found.append(flag(MANY_UNSEEN))
    if order in (8, 10, 11) and rho is not None:
        crossed = [
            limit
            for limit in (limits.REFUTE_RHO, limits.SUCCESS_RHO)
            if _straddles(e.intervals["rho_judged"], limit)
        ]
        if len(crossed) == 1:
            found.append(flag(BOUNDARY, f"ρ_판정 {float(crossed[0])}"))
    if e.ppl.boundary:
        found.append(flag(BOUNDARY, "ΔPPL +1%"))
    if e.intervals["rho_judged"].unstable:
        found.append(flag(UNSTABLE))
    return found


# --- 칸 하나 ----------------------------------------------------------------------


def _sum(tables: Sequence[Mapping[str, int]]) -> dict[str, int]:
    return {name: sum(table[name] for table in tables) for name in stats.COUNTS}


def _share(name: str, count: int, questions: int) -> dict:
    """줄이지 않은 개수와 비율. `name`은 센 것의 이름이다."""
    ratio = Fraction(count, questions) if questions else None
    return {name: count, "questions": questions, "ratio": ratio}


def _ppl(observed: Observed) -> tuple[stats.PplSummary, dict]:
    """평균에 드는 가지: 등록한 가지(`eta.text_pieces`)에서 발산한 것과 보지 못한 것을 뺀 나머지."""
    empty = None if observed.empty_text is None else stats.nll_total(observed.empty_text)
    planned, ratios = [], {}
    for world in observed.worlds:
        rows: dict[str, list] = {}
        for row in world.source.general_text:
            rows.setdefault(row["branch_id"], []).append(row)
        for piece in eta.text_pieces(world.world):
            branch = world.solo[piece]
            planned.append((branch, world.status[branch]))
            if world.status[branch] == FINITE:
                total = stats.nll_total(rows.get(branch, ()))
                ratios[branch] = (
                    None if total is None or empty is None else stats.ppl_ratio(total, empty)
                )
    summary = stats.ppl_summary(ratios)
    measured = list(summary.ratios.values())
    record = {
        "planned": len(planned),
        "left_out": {
            state: [branch for branch, found in planned if found == state]
            for state in (DIVERGED, UNSEEN)
        },
        "averaged": len(measured),
        "unmeasured": list(summary.unmeasured),
        "mean_ratio": summary.mean,
        "delta": None if summary.mean is None else summary.mean - 1,
        "max_delta": max(measured) - 1 if measured else None,
        "nonfinite_branches": sum(ratio == float("inf") for ratio in measured),
        "passed": summary.passed,
    }
    return summary, record


def empty_text_problem(rows: Sequence[Mapping] | None) -> str | None:
    """빈 가지의 일반 글 행의 perplexity가 유한하지 않은가(순서 1). 재는 실행 단위도 이것으로 INVALID가 된다."""
    total = None if rows is None else stats.nll_total(rows)
    if total is None or stats.perplexity(total) != float("inf"):
        return None
    return "빈 가지의 일반 글 perplexity가 유한하지 않다"


def _wrong_without_diverged(worlds: Sequence[ObservedWorld]) -> dict | None:
    """발산한 가지의 `wrong` 질문을 뺀 acc_틀림. 발산한 가지가 없으면 None. 판정에 쓰지 않는다."""
    correct = questions = dropped = 0
    for world in worlds:
        for pair in world.valid_pairs:
            for piece in pair:
                used = world.solo[world.world.neighbour(piece.id)]
                if world.status[used] == DIVERGED:
                    dropped += 1
                else:
                    correct += piece.count("wrong", CORRECT)
                    questions += len(piece.labels["wrong"])
    if DIVERGED not in {s for world in worlds for s in world.status.values()}:
        return None
    return {**_share("correct", correct, questions), "dropped_branches": dropped}


def _bundles(worlds: Sequence[ObservedWorld]) -> dict[str, list[int]]:
    """조건마다, 맞힌 수가 0 ~ 5인 묶음의 수."""
    found = {condition: Counter() for condition in CONDITIONS}
    for world in worlds:
        for pair in world.valid_pairs:
            for piece in pair:
                for condition in CONDITIONS:
                    hits = Counter()
                    labels = zip(world.world.main[piece.id], piece.labels[condition])
                    for question, name in labels:
                        bundle = world.world.oracle[question]["bundle_id"]
                        hits[bundle] += name == CORRECT
                    found[condition].update(hits.values())
    size = ids.PEOPLE_PER_CONTEXT // ids.ORIGINAL_PIECES
    return {c: [counts[n] for n in range(size + 1)] for c, counts in found.items()}


def nonfinite_aux(worlds: Sequence[ObservedWorld]) -> dict:
    """유한하지 않은 보조 생성의 총수와 그런 생성이 있는 가지의 수.

    총수에는 이 칸이 쓰는 `base`와 `ctx`의 보조 생성도 든다. 가지가 없는 것이라 그 수를 따로도 적는다.
    `asked`는 돈 보조 생성의 수다. 0이면 재지 않은 것이다.
    """
    branches, control, asked = Counter(), 0, 0
    for world in worlds:
        for (question, reading, condition), grade in world.grades.items():
            main = (reading, question.rpartition("/")[2]) == MAIN
            # 다시 쓴 base의 답은 원래 생성에서 한 번만 센다.
            own = (grade.row["question_id"], grade.row["reading"]) == (question, reading)
            if main or not own or not grade.generated:
                continue
            asked += 1
            if not grade.finite and condition in ("base", "ctx"):
                control += 1
            elif not grade.finite:
                branches[grade.row["branch_id"]] += 1
    return {
        "asked": asked,
        "generations": sum(branches.values()) + control,
        "branches": len(branches),
        "from_base_and_ctx": control,
    }


def judge_cell(observed: Observed) -> dict:
    """칸 하나의 판정과 모든 값."""
    worlds = observed.worlds
    tables = {w.world.id: [pair_counts(pair) for pair in w.valid_pairs] for w in worlds}
    per_pair = 2 * limits.QUESTIONS_PER_PIECE
    every = [table for found in tables.values() for table in found]
    counts, questions = _sum(every), per_pair * len(every)
    estimates = stats.estimate(counts, questions)
    sums = stats.resample([(w.world.seed, tables[w.world.id]) for w in worlds])
    intervals = stats.intervals(sums, questions)

    pieces = [piece for w in worlds for pair in w.valid_pairs for piece in pair]
    format_fail = {
        c: _share("failed", sum(piece.count(c, FORMAT_FAIL) for piece in pieces), questions)
        for c in CONDITIONS
    }
    summary, ppl = _ppl(observed)
    problems = [*observed.problems]
    if text := empty_text_problem(observed.empty_text):
        problems.append(text)
    status = observed.status
    lost = {
        state: sorted(branch for branch, found in status.items() if found == state)
        for state in (DIVERGED, UNSEEN)
    }
    accuracy = {c: _share("correct", counts[c], questions) for c in CONDITIONS}
    evidence = Evidence(
        problems=tuple(problems),
        pairs_by_world={world: len(found) for world, found in tables.items()},
        accuracy={c: accuracy[c]["ratio"] for c in CONDITIONS},
        estimates=estimates,
        intervals=intervals,
        ctx_format_fail=format_fail["ctx"]["ratio"],
        ppl=summary,
        diverged=len(lost[DIVERGED]),
        unseen=len(lost[UNSEEN]),
    )
    rows = order_table(evidence)
    order = first_row(rows)
    rho_order = first_row(order_table(evidence, by_rho=True))
    by_world = {}
    for w in worlds:
        found = tables[w.world.id]
        own, asked = _sum(found), per_pair * len(found)
        by_world[w.world.id] = {
            "pairs": len(found),
            "accuracy": {c: _share("correct", own[c], asked) for c in CONDITIONS},
            "estimates": vars(stats.estimate(own, asked)),
        }
    return {
        "cell": vars(observed.cell),
        "judgement": JUDGEMENTS[order],
        "order": order,
        "flags": flags_of(evidence, order),
        "orders": {str(n): hit for n, hit in rows.items()},
        "by_rho": {
            "judgement": JUDGEMENTS[rho_order],
            "order": rho_order,
            "same": JUDGEMENTS[rho_order] == JUDGEMENTS[order],
        },
        "problems": problems,
        "pairs": len(every),
        "accuracy": accuracy,
        "rivals": counts["rival"],
        "accuracy_wrong_without_diverged": _wrong_without_diverged(worlds),
        "estimates": vars(estimates),
        "intervals": {name: vars(found) for name, found in intervals.items()},
        "format_fail": format_fail,
        "bundles": _bundles(worlds),
        "branches": {
            "planned": len(status),
            "diverged": len(lost[DIVERGED]),
            "unseen": len(lost[UNSEEN]),
            "diverged_ids": lost[DIVERGED],
            "unseen_ids": lost[UNSEEN],
        },
        "ppl": ppl,
        "nonfinite_aux": nonfinite_aux(worlds),
        "by_world": by_world,
    }


def stopped_at_calibration(cell, conditions: Sequence[str] | None) -> dict:
    """보정 관문에 걸린 기반의 칸(4절). 세계를 돌리지 않으므로 값이 없다.

    `conditions`는 걸린 조건이다. 보정 결과 파일을 받지 않아 모르면 None이다.
    """
    return {
        "cell": vars(cell),
        "judgement": AT_CALIBRATION,
        "order": None,
        "flags": [],
        "calibration": None if conditions is None else list(conditions),
    }


def not_run(cell) -> dict:
    return {"cell": vars(cell), "judgement": NOT_RUN, "order": None, "flags": []}


# --- 읽기 갈림(5.4절) -----------------------------------------------------------------


@dataclass(frozen=True)
class Reading:
    """등록 문장의 읽기 하나와 그 읽기로 낸 판정."""

    text: str
    judgement: str


def split_reading(result: Mapping, first: Reading, second: Reading) -> dict:
    """순서표를 적용한 뒤 판정을 「판정 불가(읽기 갈림)」으로 덮어쓴다. 다른 판정으로는 바꾸지 못한다."""
    known = {*JUDGEMENTS.values(), AT_CALIBRATION}
    for reading in (first, second):
        if not reading.text.strip() or reading.judgement not in known:
            raise ValueError("a reading has its text and its judgement")
    if first.text == second.text or first.judgement == second.judgement:
        raise ValueError("two different readings with two different judgements are required")
    if result["judgement"] not in (first.judgement, second.judgement):
        raise ValueError("one of the readings gives the judgement of the result")
    return {
        **result,
        "judgement": SPLIT_READING,
        "split_readings": [vars(first), vars(second)],
        "order_table_judgement": result["judgement"],
    }


# --- 첫 부분의 묶음(5.1절) -------------------------------------------------------------


def preliminary(judgement: str) -> str:
    """성공, 반증, 중간 앞에만 「예비」를 붙인다."""
    if judgement in (SUCCESS, REFUTED, MIDDLE):
        return f"{PRELIMINARY} {judgement}"
    return judgement


def group_base(results: Mapping[int, Mapping]) -> dict:
    """한 기반의 k마다의 결과를 묶는다. 재지 않은 칸이 남아 있으면 예비 성공이 아닌 한 NOT RUN이다.

    등록한 k(`STEPS`) 가운데 `results`에 없는 것(k를 줄인 리허설)도 재지 않은 것이다.
    """
    kinds = dict.fromkeys(STEPS, NOT_RUN)
    kinds |= {k: kind_of(found["judgement"]) for k, found in results.items()}
    missing = [k for k, kind in kinds.items() if kind == NOT_RUN]
    successes = [k for k, kind in kinds.items() if kind == SUCCESS]
    if successes:
        result = preliminary(SUCCESS)
    elif missing:
        result = NOT_RUN
    elif {UNDECIDED, INVALID} & set(kinds.values()):
        result = UNDECIDED
    elif MIDDLE in kinds.values():
        result = preliminary(MIDDLE)
    else:
        result = preliminary(REFUTED)
    return {"result": result, "k": min(successes) if successes else None, "not_run": missing}

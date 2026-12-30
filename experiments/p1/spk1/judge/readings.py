"""보고만 하는 판독과 진단(README.md 6.2절의 아래 행들). 판정은 이 값을 보지 않는다.

`readings(Observed)`가 표 C의 값을 준다. 돌지 않은 조건과 재지 않은 값은 None이고 표에서
NOT RUN이 된다. 일부 세계만 잰 조건의 값도 None이고 표에서는 「일부 세계만 잼」이다.

문서가 비워 둔 것과 여기서 정한 것:

- 보조 판독의 모집단은 세계마다의 그 질문 가운데, 이 칸에서 돈 조건 모두에 답이 있는 질문이다.
  조건은 이 칸이 읽는 세계마다 그 조건의 행이 하나라도 있으면 돈 것이다. 발산해 생성하지 않은
  행(형식 실패)만 있어도 그렇다.
- 일부 세계에만 행이 있는 조건은 돈 조건이 아니라서 모집단을 줄이지 않고, 값이 없다. 행이 있는 세계는
  `partial_worlds`(조건 -> 세계 id들)에 적는다. 첫 token 후보 순위도 이 규칙을 따른다.
- 되풀이(`main_only`)는 본 판정 질문만 묻는다. 채점은 `base`의 답을 본문이 같은 보조 질문에도 다시 쓰지만,
  되풀이에서는 보조 판독을 재지 않은 것이라 네 조건이 모두 돌지 않은 조건이다.
- 조건마다의 답 행 수(`answered`)를 함께 싣는다. 생성하지 않은 행과 다시 쓴 `base`의 답도 센다. 답 행이
  있는데 값이 없으면 정의되지 않은 것이고, 없으면 재지 않은 것이다.
- 조각의 재현은 쓰기 전과 후의 행이 둘 다 있고 손실이 둘 다 유한한 조각의 평균이다. 유한하지
  않은 조각의 수를 따로 적는다.
- 첫 token 후보 순위에서 발산한 가지와 유한하지 않은 자리의 질문은 틀린 것으로 센다.
- 「발산한 누적 가지」는 쓰기 중에 발산한 snapshot의 수다(context마다 많아야 하나). 그 뒤의
  snapshot은 만들지 않으므로 세지 않는다.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import replace
from fractions import Fraction

from experiments.p1.spk1.common import ids
from experiments.p1.spk1.judge import score, stats
from experiments.p1.spk1.judge.cell import Observed, ObservedWorld, own_branches
from experiments.p1.spk1.judge.score import ASKED, CORRECT, FORMAT_FAIL, MAIN, PIECE_RULE, RIVAL

Asked = tuple[ObservedWorld, str, dict[str, str]]  # (세계, 질문, 조건 -> 표지)


def worlds_with_rows(observed: Observed, reading: str, kind: str) -> dict[str, list[str]]:
    """조건 -> 그 조건의 행이 하나라도 있는 세계의 id. 발산만 있고 행이 없는 세계는 들지 않는다."""
    return {
        condition: [
            world.world.id
            for world in observed.worlds
            if any(
                (question, reading, condition) in world.grades
                for question in world.world.asked[reading, kind]
            )
        ]
        for condition in ASKED[reading, kind]
    }


def _answer_rows(observed: Observed, reading: str, kind: str) -> dict[str, int]:
    """조건 -> 이 칸이 읽는 세계 모두에서 그 조건의 답 행의 수."""
    return {
        condition: sum(
            (question, reading, condition) in world.grades
            for world in observed.worlds
            for question in world.world.asked[reading, kind]
        )
        for condition in ids.CONDITIONS
    }


def conditions_run(
    observed: Observed, reading: str, kind: str
) -> tuple[tuple[str, ...], dict[str, list[str]]]:
    """(이 칸이 읽는 세계 모두에 행이 있는 조건, 일부 세계에만 행이 있는 조건 -> 그 세계들).

    표의 「NOT RUN」은 행이 하나도 없는 조건이고, 「0/800」은 행은 있는데 모두 형식 실패인 조건이다.
    """
    found = worlds_with_rows(observed, reading, kind)
    partial = {c: names for c, names in found.items() if 0 < len(names) < len(observed.worlds)}
    return tuple(c for c, names in found.items() if names and c not in partial), partial


def _answered(observed: Observed, reading: str, kind: str, run) -> Iterator[Asked]:
    for world in observed.worlds:
        for question in world.world.asked[reading, kind]:
            labels = {c: world.label(question, reading, c) for c in run}
            if None not in labels.values():
                yield world, question, labels


def _oracle(asked: Asked) -> dict:
    return asked[0].world.oracle[asked[1]]


def _tally(asked: list[Asked], run) -> dict:
    """조건마다의 표지별 수. 돌지 않은 조건과 일부 세계만 잰 조건은 None이다."""
    return {
        "questions": len(asked),
        "labels": {
            c: dict(Counter(labels[c] for *_, labels in asked)) if c in run else None
            for c in ids.CONDITIONS
        },
    }


def ratio(tally: dict, condition: str, label: str = CORRECT) -> Fraction | None:
    counts = tally["labels"][condition]
    return None if counts is None else score.share(counts.get(label, 0), tally["questions"])


def tally(observed: Observed, reading: str, kind: str) -> dict:
    """질문 종류 하나의 표지별 수. 값이 겹치는 질문을 뺀 수도 함께 있다(toy_world_spec.md 6.4절)."""
    run, partial = conditions_run(observed, reading, kind)
    asked = list(_answered(observed, reading, kind, run)) if run else []
    found = {
        "planned": sum(len(world.world.asked[reading, kind]) for world in observed.worlds),
        "answered": _answer_rows(observed, reading, kind),
        **_tally(asked, run),
        "accuracy": {},
        "partial_worlds": partial,
    }
    found["accuracy"] = {c: ratio(found, c) for c in ids.CONDITIONS}
    if kind == "hop2":
        apart = [one for one in asked if not score.overlap(_oracle(one), reading)]
        found["without_overlap"] = _tally(apart, run)
        found["without_overlap"]["accuracy"] = {
            c: ratio(found["without_overlap"], c) for c in ids.CONDITIONS
        }
    return found


# --- 판독마다 --------------------------------------------------------------------------


def same_surface(observed: Observed) -> dict:
    found = tally(observed, "solo", "same")
    base, ctx, write = (found["accuracy"][c] for c in ("base", "ctx", "write"))
    known = None not in (base, ctx, write) and ctx > base
    return {**found, "rho": (write - base) / (ctx - base) if known else None}


def _piece_rule_ratio(asked: list[Asked], condition: str) -> dict:
    """correct ÷ (correct + P). P는 배타적 표지가 다른 것이어도 센다."""
    correct = other = 0
    for world, question, labels in asked:
        correct += labels[condition] == CORRECT
        # 형식 실패(발산, 유한하지 않은 생성 포함)에는 답이 없다. grade의 값은 발산을 보기 전의 것이다.
        if labels[condition] != FORMAT_FAIL:
            other += world.grades[question, "solo", condition].hit_piece_rule
    return {"correct": correct, "piece_rule": other, "ratio": score.share(correct, correct + other)}


def hop2_solo(observed: Observed) -> dict:
    """조각 직후 2-hop. 보조 비율과, 조각의 다른 규칙 결과가 다른 표지와 겹친 질문을 뺀 비율."""
    found = tally(observed, "solo", "hop2")
    run = tuple(c for c in ids.CONDITIONS if found["labels"][c] is not None)
    asked = list(_answered(observed, "solo", "hop2", run)) if run else []

    def covered(one: Asked) -> bool:
        oracle = _oracle(one)
        return oracle[PIECE_RULE] in (oracle[RIVAL], oracle["lure-condition"])

    apart = [one for one in asked if not covered(one)]
    return {
        **found,
        "piece_rule_ratio": {c: _piece_rule_ratio(asked, c) for c in run},
        "piece_rule_ratio_without_overlap": {c: _piece_rule_ratio(apart, c) for c in run},
    }


def corrections(observed: Observed) -> dict:
    """정정의 새 값과 옛 값, 짝 관계의 보존."""
    revise, keep = tally(observed, "v6", "revise"), tally(observed, "v6", "keep")
    return {
        "revise": revise,
        "keep": keep,
        "new": revise["accuracy"],
        "old": {c: ratio(revise, c, "stale") for c in ids.CONDITIONS},
        "kept": keep["accuracy"],
    }


def cumulative(observed: Observed) -> dict:
    """누적 `v5`의 다른 표면. ρ는 네 조건이 모두 세계 모두에서 돌았을 때만 낸다."""
    found = tally(observed, "v5", "diff")
    estimates = stats.Estimates()
    if None not in found["labels"].values():
        counts = {c: found["labels"][c].get(CORRECT, 0) for c in ids.CONDITIONS}
        counts[RIVAL] = found["labels"]["write"].get(RIVAL, 0)
        estimates = stats.estimate(counts, found["questions"])
    return {**found, "estimates": vars(estimates)}


def cumulative_text(observed: Observed) -> dict | None:
    """누적 `v5` 가지의 일반 글 perplexity의 비율. 판정에 쓰지 않는다."""
    empty = None if observed.empty_text is None else stats.nll_total(observed.empty_text)
    if empty is None or not math.isfinite(stats.perplexity(empty)):
        return None
    ratios = {}
    for world in observed.worlds:
        own = own_branches(observed.cell, world.source)
        rows: dict[str, list] = {own[c, "v5"]: [] for c in world.world.contexts}
        for row in world.source.general_text:
            if row["branch_id"] in rows:
                rows[row["branch_id"]].append(row)
        for branch, found in rows.items():
            if (total := stats.nll_total(found)) is not None:
                ratios[branch] = stats.ppl_ratio(total, empty)
    if not ratios:
        return None
    return {"branches": len(ratios), "mean_ratio": stats.mean_ratio(ratios.values())}


def first_token(observed: Observed) -> dict | None:
    """첫 token 후보 순위(본 판정 질문). 값의 첫 token id를 모르면 None이다."""
    if observed.value_token_ids is None:
        return None
    vocabs = score.distinct_first_tokens(observed.value_token_ids)
    run, partial = conditions_run(observed, *MAIN)
    counts = {c: [0, 0] for c in run}
    for world, question, _ in _answered(observed, *MAIN, run) if run else ():
        oracle = world.world.oracle[question]
        if oracle["vocab"] not in vocabs:
            continue
        for condition in run:
            hit = False
            if not world.uses_diverged(question, MAIN[0], condition):
                grade = world.grades[question, MAIN[0], condition]
                hit = grade.finite and score.ranked_first(oracle, grade.row)
            counts[condition][0] += hit
            counts[condition][1] += 1
    return {
        "vocabs": sorted(vocabs),
        "accuracy": {c: score.share(*counts[c]) if c in counts else None for c in ids.CONDITIONS},
        "questions": max((total for _, total in counts.values()), default=0),
        "answered": _answer_rows(observed, *MAIN),
        "partial_worlds": partial,
    }


def recall(observed: Observed) -> dict | None:
    """조각의 재현: 손실의 평균과 값 token이 1순위인 비율, 쓰기 전과 후."""
    losses, hits = {"before": [], "after": []}, {"before": [0, 0], "after": [0, 0]}
    nonfinite = 0
    for world in observed.worlds:
        rows = {(row["branch_id"], row["phase"]): row for row in world.source.recall}
        for piece, branch in world.solo.items():
            pair = {phase: rows.get((branch, phase)) for phase in losses}
            if None in pair.values():
                continue
            if any(row["loss_nonfinite"] for row in pair.values()):
                nonfinite += 1
                continue
            for phase, row in pair.items():
                losses[phase].append(row["loss"])
                found = score.recall_top1(world.world.texts[piece], row["tokens"])
                hits[phase] = [a + b for a, b in zip(hits[phase], found)]
    if not losses["after"] and not nonfinite:
        return None

    def mean(values: list[float]) -> float | None:
        return math.fsum(values) / len(values) if values else None

    return {
        "pieces": len(losses["after"]),
        "nonfinite": nonfinite,
        "loss": {phase: mean(values) for phase, values in losses.items()},
        "top1": {phase: score.share(*found) for phase, found in hits.items()},
    }


def diverged_snapshots(observed: Observed) -> dict | None:
    """쓰기 중에 발산한 누적 snapshot. 누적 가지의 meta.json이 하나도 없으면 None이다."""
    made = 0
    for world in observed.worlds:
        own = own_branches(observed.cell, world.source)
        made += sum(own[c, "v1"] in world.source.metas for c in world.world.contexts)
    if not made:
        return None
    found = [
        f"{context}/v{number}"
        for world in observed.worlds
        for context, number in sorted(world.chain_diverged.items())
    ]
    return {"contexts": made, "diverged": len(found), "snapshots": found}


READINGS: dict[str, Callable[[Observed], dict | None]] = {
    "recall": recall,
    "same_surface": same_surface,
    "hop2_cumulative": lambda observed: tally(observed, "v5", "hop2"),
    "hop2_solo": hop2_solo,
    "corrections": corrections,
    "cumulative": cumulative,
    "cumulative_text": cumulative_text,
    "first_token": first_token,
    "diverged_snapshots": diverged_snapshots,
}


def _main_only(world: ObservedWorld) -> ObservedWorld:
    """본 판정 질문의 답만 남긴 것."""
    main = {question for questions in world.world.main.values() for question in questions}
    kept = {key: g for key, g in world.grades.items() if key[1] == MAIN[0] and key[0] in main}
    return replace(world, grades=kept)


def readings(observed: Observed, *, main_only: bool = False) -> dict:
    if main_only:
        observed = replace(observed, worlds=[_main_only(world) for world in observed.worlds])
    return {name: read(observed) for name, read in READINGS.items()}

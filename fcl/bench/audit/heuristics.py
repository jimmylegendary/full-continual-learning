"""표면 휴리스틱 일곱의 점수 L3(docs/18 §3.5의 trivial baseline, §3.6, data-spec §7.3).

모델 없이 글만 보고 값 선택지 넷 가운데 하나를 고르는 규칙이다. 정답 폴더의 근거나 표지는 쓰지 않는다.

- `majority-by-type`: 같은 모집단의 다른 문항에서 정답으로 가장 자주 나온 후보
- `copy-first`: 투입에서 가장 먼저 언급된 후보
- `last-mention`: 질문의 개체가 나오는 조각들에서 가장 마지막에 언급된 후보
- `freq-D`: 투입에서 가장 자주 언급된 후보
- `cue-co-occurrence`: 질문의 개체와 같은 조각에 나오는 후보. 여럿이면 모두 같게 본다
- `random`: 후보 가운데 아무거나
- `always-hold`: 늘 보류

질문의 개체는 질문에 나오는 그 세계의 사람, 장소, 사물 이름이다. 직책과 동사는 여러 장소가 함께
쓰므로 개체가 아니다. 언급은 단어 단위이고 결과 어휘의 두 꼴은 같은 값이다.

여럿을 같게 고르면 그 가운데 고르게 뽑은 기대값이다: 정답이 든 동률 k개면 1/k, 정답이 없으면 0. 하나도
고르지 못하면 후보에서 아무거나 고른 값(넷이면 0.25)이다. 정답이 후보에 없는 문항(되묻기)은 무엇을
골라도 0이고, `always-hold`만 1이다.

모집단은 렌더링마다, 칸마다, 과제 종류마다 그 칸의 유효 문항이다. 판정할 때는 서른(렌더링 둘, 칸 셋,
과제 종류 다섯) 모두에 문항이 있어야 한다: 빈 모집단에서는 아무것도 재지 못했다. 기준은 값 선택지 넷을
후보로 한 점수에만 건다. 값 영역 전체를 후보로 한 점수는 함께 내기만 한다.

기준이 걸린 규칙은 셋이다(`LIMITS`): last-mention, cue-co-occurrence, freq-D. 나머지 넷은 점수만 낸다.
통과는 그 셋이 정해진 과제 종류에서 기준 안이라는 뜻이지, 정보 없이 풀리는 다른 길을 살폈다는 뜻이
아니다. 알려진 다른 길은 `limits`가 세고 `shortcuts`가 그 가운데 셋을 판정한다.

`transfer_cue`는 transfer의 함께 나온 값을 칸마다 {문항 수, 점수의 합}으로 적은 것이다. 합은 반올림하지
않고 기약분수의 글로 적어(예: "37/6") 다른 셈과 글자까지 견줄 수 있게 한다.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction

from fcl.bench.audit.load import AuditWorld
from fcl.bench.audit.report import FAIL, FINDINGS_MAX, PASS, REPORT, Check
from fcl.contracts import files, vocab

HEURISTICS = (
    "majority-by-type", "copy-first", "last-mention", "freq-D", "cue-co-occurrence", "random",
    "always-hold",
)  # fmt: skip
# (휴리스틱, 과제 종류들, 넘으면 안 되는 점수). data-spec §7.3의 제안 값이다
LIMITS = (
    ("last-mention", ("revise",), Fraction(60, 100)),
    ("cue-co-occurrence", ("combine", "transfer", "revise"), Fraction(40, 100)),
    ("freq-D", vocab.ANSWERABLE_TYPES, Fraction(35, 100)),
)
CRITERION = (
    "last-mention <= 0.60 on revise; cue-co-occurrence <= 0.40 on combine, transfer, revise; "
    "freq-D <= 0.35 on every answerable type; in each (rendering, cell, task type), "
    "and none of these is empty. A pass does not mean that nothing is solvable without the "
    "information: read it together with known_limits"
)
_WORD = re.compile(r"[a-z]+")
_FORMS = {
    form: value for forms in vocab.VALUE_FORMS.values() for form, value in forms.items()
}  # 글에 나오는 꼴 → 값


def words(text: str) -> tuple[str, ...]:
    """글의 낱말(소문자). 값 어휘는 파일에 쓰는 꼴로 바꾼다."""
    return tuple(_FORMS.get(word, word) for word in _WORD.findall(text.lower()))


@dataclass(frozen=True)
class Asked:
    """휴리스틱이 보는 문항 하나. `seen`은 그 칸까지의 조각마다의 낱말(`words`)이다."""

    candidates: tuple[str, ...]
    gold: str
    entities: frozenset[str]  # 질문의 개체(소문자)
    seen: Sequence[tuple[str, ...]]


def picks(asked: Asked, others: Mapping[str, int]) -> dict[str, tuple[str, ...]]:
    """휴리스틱마다 같게 고른 후보들. `others`는 {값: 모집단의 다른 문항에서 정답인 횟수}다."""
    values = {candidate.lower(): candidate for candidate in asked.candidates}
    mentioned: Counter[str] = Counter()
    first: str | None = None
    last: str | None = None
    beside: dict[str, None] = {}
    for piece in asked.seen:
        found = [values[word] for word in piece if word in values]
        if not found:
            continue
        first = first or found[0]
        mentioned.update(found)
        if not asked.entities.isdisjoint(piece):
            last = found[-1]
            beside.update(dict.fromkeys(found))
    return {
        "majority-by-type": _top({value: others.get(value, 0) for value in asked.candidates}),
        "copy-first": (first,) if first else (),
        "last-mention": (last,) if last else (),
        "freq-D": _top(mentioned),
        "cue-co-occurrence": tuple(beside),
        "random": asked.candidates,
        "always-hold": (vocab.HOLD_ANSWER,),
    }


def _top(counts: Mapping[str, int]) -> tuple[str, ...]:
    high = max(counts.values(), default=0)
    return tuple(value for value, count in counts.items() if count == high) if high else ()


def expected(chosen: Sequence[str], asked: Asked) -> Fraction:
    """고른 것 가운데 고르게 뽑았을 때 맞을 확률."""
    if vocab.HOLD_ANSWER in chosen:
        return Fraction(asked.gold == vocab.HOLD_ANSWER)
    chosen = chosen or asked.candidates
    return Fraction(int(asked.gold in chosen), len(chosen))


def score(population: Sequence[Asked]) -> dict[str, Fraction]:
    """모집단 하나의 휴리스틱마다의 평균 점수."""
    golds = Counter(asked.gold for asked in population)
    total: dict[str, Fraction] = dict.fromkeys(HEURISTICS, Fraction(0))
    for asked in population:
        others = golds - Counter([asked.gold])  # 자기 정답은 세지 않는다
        for name, chosen in picks(asked, others).items():
            total[name] += expected(chosen, asked)
    return {name: value / len(population) for name, value in total.items()}


Population = tuple[str, str, str]  # (렌더링, 칸, 과제 종류)


def populations(
    worlds: Iterable[AuditWorld], *, whole_domain: bool = False
) -> dict[Population, list[Asked]]:
    """여러 세계의 문항을 모집단마다 합친다. `whole_domain`이면 후보가 값 영역 전체다."""
    found: dict[Population, list[Asked]] = defaultdict(list)
    for world in worlds:
        entities = {
            name.lower() for kind in ("person", "place", "thing") for name in world.names[kind]
        }
        for rendering, stream in world.streams.items():
            seen = [words(piece.text) for piece in stream.pieces]
            for tier, count in stream.counts.items():
                cell = files.cell_key(rendering, tier)
                for item in world.items:
                    if cell not in item.valid_cells:
                        continue
                    found[rendering, tier, item.type].append(
                        Asked(
                            candidates=world.values(item.value_domain) if whole_domain
                            else item.options[:-1],
                            gold=item.gold_by_cell[cell],
                            entities=entities.intersection(words(item.question)),
                            seen=seen[:count],
                        )
                    )  # fmt: skip
    return dict(found)


def over_limits(scores: Mapping[Population, Mapping[str, Fraction]]) -> list[str]:
    """기준을 넘은 모집단."""
    return [
        f"{rendering}/{tier} {task}: {name} {float(found[name]):.4f} > {float(limit):.2f}"
        for (rendering, tier, task), found in scores.items()
        for name, tasks, limit in LIMITS
        if task in tasks and found[name] > limit
    ]


def empty_populations(found: Mapping[Population, Sequence[Asked]]) -> list[str]:
    """문항이 하나도 없는 모집단."""
    return [
        f"{rendering}/{tier} {task}: no items"
        for rendering in vocab.RENDERINGS for tier in vocab.TIERS for task in vocab.TASK_TYPES
        if not found.get((rendering, tier, task))
    ]  # fmt: skip


def _table(scores: Mapping[Population, Mapping[str, Fraction]], sizes=None) -> dict:
    table: dict = {}
    for (rendering, tier, task), found in scores.items():
        row = {name: round(float(value), 4) for name, value in found.items()}
        if sizes is not None:
            row["items"] = sizes[rendering, tier, task]
        table.setdefault(files.cell_key(rendering, tier), {})[task] = row
    return table


def transfer_cue(
    found: Mapping[Population, Sequence[Asked]],
    scores: Mapping[Population, Mapping[str, Fraction]],
) -> dict:
    """칸마다 transfer 문항의 수와 함께 나온 값의 점수의 합(기약분수의 글)."""
    table = {}
    for cell in files.CELLS:
        key = (*cell.split("/"), "transfer")
        count = len(found.get(key, ()))
        points = scores[key]["cue-co-occurrence"] * count if count else Fraction(0)
        table[cell] = {"items": count, "points": str(points)}
    return table


def check_heuristics(worlds: Sequence[AuditWorld], *, judged: bool) -> list[Check]:
    """L3. `judged`가 거짓이면(세계 하나, 예시, train) 점수와 빈 모집단의 수만 낸다."""
    found = populations(worlds)
    scores = {key: score(population) for key, population in found.items()}
    over, empty = over_limits(scores), empty_populations(found)
    status = REPORT if not judged else FAIL if over or empty else PASS
    # 빈 모집단은 많아야 서른이라 모두 이름을 적는다
    findings = (*(empty if judged else ()), *over[:FINDINGS_MAX])
    sizes = {key: len(population) for key, population in found.items()}
    wide = {
        key: score(population)
        for key, population in populations(worlds, whole_domain=True).items()
    }
    return [
        Check(
            "L3",
            {"over": len(over), "empty": len(empty), "worlds": len(worlds),
             "scores": _table(scores, sizes), "transfer_cue": transfer_cue(found, scores)},
            CRITERION, status, findings=findings,
        ),
        Check(
            "L3-whole-domain", {"scores": _table(wide)},
            "reported, not judged: every value of the domain is a candidate", REPORT,
        ),
    ]  # fmt: skip

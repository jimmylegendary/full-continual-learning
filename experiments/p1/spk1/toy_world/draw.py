"""난수를 뽑는 곳. 이름을 뽑는 `draw_names` 말고는 어떤 함수도 이름을 받지 않는다.

난수는 seed마다 numpy의 `Generator(PCG64(seed))` 하나다(8절). 뽑는 순서는 다음으로 고정한다.

**world_seed** (`draw_design`, 이어서 `draw_names`)

0. 규칙표. 표 A = `permutation(8)`(직업 순서대로의 결과 번호). 표 B = 표 A와 같은 자리가 하나도
   없을 때까지 다시 뽑은 `permutation(8)`.
1. 사람 번호와 조각. context마다 `permutation(25)`. 앞의 다섯이 조각 1, 다음 다섯이 조각 2다.
2. 비슷한 이름 쌍의 자리. (c0,c1), (c2,c3), (c4,c5), (c6,c7)의 순서로 두 context에서 사람을
   `permutation(25)`의 앞 n명씩 뽑아 차례대로 짝짓는다. 보정 세계는 건너뛴다.
3. 값. context 번호 순서로, context마다 통과할 때까지 되풀이한다. 한 번은 이렇다: 규칙 문장의
   직업(`permutation(8)`, `permutation(8)`의 앞 둘, 열 자리의 `permutation(10)`), 이어서
   `work`, `house`, `cloak`, `lamp`의 순서로 관계마다의 값(`_draw_relation`). 비슷한 이름의
   짝이 앞 context에 있으면 그 사람의 값을 피한다(그래서 번호가 뒤인 context만 다시 뽑는다).
4. 균등 재배정. 조각 1 ~ 5마다 `permutation(5)` 한 번. 뒤에 3번의 제약을 모두 다시 보고
   하나라도 어긋나면 그 context를 3번의 처음부터 다시 뽑는다.
   - 정정. context 번호 순서로: 관계 열 개(4.2절의 수)의 `permutation(10)`을 조각 1의 첫째,
     둘째, 조각 2의 첫째, …에 차례로 주고, 조각마다 `permutation(5)`의 앞 두 자리가 고칠
     사람이고, 정정마다 `integers(6)`으로 남은 값 여섯 가운데 하나를 고른다. 이름보다 먼저 뽑는다.
5. 이름(`draw_names`). 후보 목록의 `permutation(n)`을 앞에서부터 쓴다. 비슷한 이름의 쌍(2번의
   순서. 짝은 쓸 수 있는 비슷한 이름 가운데 `integers`로 고른다), 장소(context 순서), 나머지
   사람((context, 사람 번호) 순서)이다.

**order_seed** (`draw_order`)

1. 조각 틀의 반반 배정(틀이 둘인 판정 bank만). `work`, `house`, `cloak`, `lamp`마다 세계의 사실
   문장 200개((context, 사람 번호) 순서)의 `permutation(200)`, 규칙 문장 80개((context, 조각,
   자리) 순서)의 `permutation(80)`. 섞은 순서의 앞 절반이 틀 (1)이다.
2. 문장의 순서. context 순서로 조각 1 ~ 5마다 `permutation(22)`, 정정 조각의 `permutation(10)`.

**harness_seed** (`draw_harness`)

1. 판정 bank만: `diff`의 네 관계마다 `permutation(40)`, 2-hop의 `permutation(200)`(5.2절).
2. 질문의 순서. 세계의 질문 전부의 `permutation(n)` 한 번이고 `questions.jsonl`의 줄 순서다.
   섞기 전의 순서는 종류(`diff`, `same`, `hop2`, `revise`, `keep`), context, 사람 번호, 관계다.

이름의 제약 가운데 문서가 말하지 않은 것 하나를 더 둔다: 정한 쌍 말고는 세계의 어느 두 이름(사람과
장소)도 비슷한 이름이 아니다. 두지 않으면 세계마다 몇 쌍이 우연히 생겨 「15쌍」과 「보정 세계에는
없다」가 거짓이 된다.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy

from experiments.p1.spk1.common import ids
from experiments.p1.spk1.common.rows import RELATION_VOCAB, VOCABS
from experiments.p1.spk1.toy_world import bank, names

PEOPLE = ids.PEOPLE_PER_CONTEXT
PIECES = ids.ORIGINAL_PIECES
PER_PIECE = bank.PEOPLE_PER_PIECE
RELATIONS = ids.RELATIONS
WORK = RELATIONS.index("work")
VALUES = 8  # 어휘 하나의 값 수
BATCH = 4096  # 관계 하나의 값을 한 번에 뽑아 보는 배치 수
MAX_ATTEMPTS = 100_000

Seat = tuple[int, int]  # (context, 사람 번호)


def generator(seed: int) -> numpy.random.Generator:
    return numpy.random.Generator(numpy.random.PCG64(seed))


@dataclass(frozen=True)
class Correction:
    piece: int  # 고치는 사실이 있던 원래 조각의 번호
    person: int
    relation: str
    old: str
    new: str


@dataclass(frozen=True)
class Design:
    """이름과 문장의 순서를 뺀 세계."""

    tables: dict[str, dict[str, str]]  # A·B -> 직업 -> 결과
    pieces: list[list[int]]  # context -> 사람 번호 -> 조각 번호
    similar: list[tuple[Seat, Seat]]
    facts: list[list[dict[str, str]]]  # context -> 사람 번호 -> 관계 -> 값
    rules: list[list[tuple[str, str]]]  # context -> 조각 -> 규칙 문장이 다루는 두 직업
    corrections: list[list[Correction]]

    def members(self, context: int, piece: int) -> list[int]:
        """그 조각의 다섯 사람(번호 순)."""
        return [e for e, number in enumerate(self.pieces[context]) if number == piece]


# --- world_seed: 값 -----------------------------------------------------------


def _draw_tables(rng) -> dict[str, dict[str, str]]:
    first = rng.permutation(VALUES)
    second = rng.permutation(VALUES)
    while (first == second).any():
        second = rng.permutation(VALUES)
    jobs, outcomes = VOCABS["JOB"], VOCABS["OUTCOME"]
    return {
        name: {job: outcomes[int(i)] for job, i in zip(jobs, table)}
        for name, table in (("A", first), ("B", second))
    }


def _draw_rule_jobs(rng) -> numpy.ndarray:
    """(조각, 2)의 직업 번호. 같은 조각의 두 직업이 다를 때까지 다시 뽑는다."""
    while True:
        jobs = numpy.concatenate([rng.permutation(VALUES), rng.permutation(VALUES)[:2]])
        slots = jobs[rng.permutation(len(jobs))].reshape(PIECES, bank.RULES_PER_PIECE)
        if (slots[:, 0] != slots[:, 1]).all():
            return slots


def _counts_hold(values: numpy.ndarray) -> numpy.ndarray:
    """(..., 조각, 자리)의 값 번호에서 값 8개가 저마다 3번이나 4번 나오는가."""
    flat = values.reshape(*values.shape[:-2], PIECES * PER_PIECE)
    counts = (flat[..., None] == numpy.arange(VALUES)).sum(axis=-2)
    return ((counts == 3) | (counts == 4)).all(axis=-1)


def _draw_relation(rng, forbidden: numpy.ndarray, required: numpy.ndarray | None = None):
    """관계 하나의 값 번호 (조각, 자리).

    조각마다 서로 다른 값 다섯을 고르고(`required`의 값은 언제나 든다) 자리에 고르게 놓는다.
    값의 수(3번이나 4번)와 `forbidden`(조각, 자리, 값)에 맞는 첫 배치를 쓴다.
    """
    pieces, seats = numpy.arange(PIECES)[:, None], numpy.arange(PER_PIECE)
    while True:
        keys = rng.random((BATCH, PIECES, VALUES))
        if required is not None:
            keys[:, pieces, required] -= 1.0
        chosen = numpy.argsort(keys, axis=-1, kind="stable")[..., :PER_PIECE]
        order = numpy.argsort(rng.random((BATCH, PIECES, PER_PIECE)), axis=-1, kind="stable")
        values = numpy.take_along_axis(chosen, order, axis=-1)
        good = _counts_hold(values) & ~forbidden[pieces, seats, values].any(axis=(-2, -1))
        if good.any():
            return values[int(numpy.argmax(good))]


def _mark(values: numpy.ndarray) -> numpy.ndarray:
    """(조각, 자리)의 값 번호 -> (조각, 자리, 값)의 참·거짓. 음수는 「없음」이다."""
    return values[..., None] == numpy.arange(VALUES)


def _constraints_hold(facts: numpy.ndarray, jobs: numpy.ndarray, partner: numpy.ndarray) -> bool:
    """3번의 제약 전부. `facts`와 `partner`는 (관계, 조각, 자리), `partner`의 음수는 「없음」."""
    ordered = numpy.sort(facts, axis=-1)
    return bool(
        (ordered[..., 1:] != ordered[..., :-1]).all()
        and _counts_hold(facts).all()
        and (facts[0] != facts[1]).all()
        and (facts[2] != facts[3]).all()
        and (facts != partner).all()
        and all(numpy.isin(jobs[p], facts[WORK, p]).all() for p in range(PIECES))
    )


def reassign(facts: numpy.ndarray, perms: Sequence[Sequence[int]]) -> numpy.ndarray:
    """4번: 조각 안의 i번째 사람이 perm[i]번째 사람의 것이던 사실 묶음(네 값)을 받는다."""
    moved = facts.copy()
    for piece, perm in enumerate(perms):
        moved[:, piece, :] = facts[:, piece, numpy.asarray(perm)]
    return moved


def _draw_facts(rng, partner: numpy.ndarray) -> tuple[numpy.ndarray, numpy.ndarray]:
    """context 하나의 3번과 4번. (관계, 조각, 자리)의 값 번호와 (조각, 2)의 규칙 직업."""
    for _ in range(MAX_ATTEMPTS):
        jobs = _draw_rule_jobs(rng)
        drawn: list[numpy.ndarray] = []
        for index in range(len(RELATIONS)):
            forbidden = _mark(partner[index])
            if index % 2:  # `house`는 `work`와, `lamp`는 `cloak`과 다르다
                forbidden = forbidden | _mark(drawn[index - 1])
            drawn.append(_draw_relation(rng, forbidden, jobs if index == WORK else None))
        facts = numpy.stack(drawn)
        if not _constraints_hold(facts, jobs, partner):
            raise AssertionError("the values were drawn against their own constraints")
        facts = reassign(facts, [rng.permutation(PER_PIECE) for _ in range(PIECES)])
        if _constraints_hold(facts, jobs, partner):
            return facts, jobs
    raise RuntimeError("no assignment of values holds the constraints")


def _draw_corrections(rng, context: int, members, facts) -> list[Correction]:
    relations = [r for r, n in bank.correction_counts(context).items() for _ in range(n)]
    relations = [relations[int(i)] for i in rng.permutation(len(relations))]
    corrections = []
    for piece in range(1, PIECES + 1):
        for seat in rng.permutation(PER_PIECE)[: bank.CORRECTIONS_PER_PIECE]:
            relation = relations[len(corrections)]
            person = members[piece - 1][int(seat)]
            old, pair = facts[person][relation], facts[person][bank.PAIRED[relation]]
            free = [v for v in VOCABS[RELATION_VOCAB[relation]] if v not in (old, pair)]
            new = free[int(rng.integers(len(free)))]
            corrections.append(Correction(piece, person, relation, old, new))
    return corrections


def draw_design(rng, shape: bank.Shape) -> Design:
    tables = _draw_tables(rng)

    pieces, members = [], []
    for _ in range(shape.contexts):
        order = rng.permutation(PEOPLE).reshape(PIECES, PER_PIECE)
        members.append([sorted(int(e) for e in row) for row in order])
        number = {e: p + 1 for p, row in enumerate(members[-1]) for e in row}
        pieces.append([number[e] for e in range(PEOPLE)])

    similar = []
    for a, b, count in shape.similar_pairs:
        ones, others = rng.permutation(PEOPLE)[:count], rng.permutation(PEOPLE)[:count]
        similar += [((a, int(x)), (b, int(y))) for x, y in zip(ones, others)]

    drawn = []  # context -> (관계, 조각, 자리)
    rules = []
    seat = [
        {e: (p, i) for p, row in enumerate(members[c]) for i, e in enumerate(row)}
        for c in range(shape.contexts)
    ]
    for context in range(shape.contexts):
        partner = numpy.full((len(RELATIONS), PIECES, PER_PIECE), -1)
        for (a, x), (b, y) in similar:
            if b == context:
                partner[(slice(None), *seat[b][y])] = drawn[a][(slice(None), *seat[a][x])]
        facts, jobs = _draw_facts(rng, partner)
        drawn.append(facts)
        rules.append([tuple(VOCABS["JOB"][int(j)] for j in row) for row in jobs])

    named = [
        [
            {
                relation: VOCABS[RELATION_VOCAB[relation]][int(drawn[c][(r, *seat[c][e])])]
                for r, relation in enumerate(RELATIONS)
            }
            for e in range(PEOPLE)
        ]
        for c in range(shape.contexts)
    ]
    corrections = [
        _draw_corrections(rng, c, members[c], named[c]) for c in range(shape.contexts)
    ]
    return Design(tables, pieces, similar, named, rules, corrections)


# --- world_seed: 이름 ----------------------------------------------------------


@dataclass(frozen=True)
class Names:
    places: list[str]  # context -> 장소
    people: list[list[str]]  # context -> 사람 번호 -> 이름


def draw_names(
    rng, split: str, contexts: int, similar: Sequence[tuple[Seat, Seat]], candidates: list[str]
) -> Names:
    """5번. 값과 문장의 순서를 받지 않는다."""
    allowed = set(candidates)
    taken: list[str] = []
    order = iter([candidates[int(i)] for i in rng.permutation(len(candidates))])

    def fits(name: str, partner: str | None = None) -> bool:
        return all(
            not names.one_starts_the_other(name, other)
            and (other == partner or not names.similar(name, other, split))
            for other in (*taken, *([partner] if partner else []))
        )

    def following() -> str:
        for name in order:
            if fits(name):
                return name
        raise names.NameSupplyError(
            f"not enough names: {len(candidates)} candidates, {len(taken)} used, "
            f"{contexts * (PEOPLE + 1)} needed"
        )

    given: dict[Seat, str] = {}
    for one, other in similar:
        partners: list[str] = []
        while not partners:
            name = following()
            partners = [
                partner
                for partner in names.similar_names(name, split)
                if partner in allowed and fits(partner, name)
            ]
        given[one], given[other] = name, partners[int(rng.integers(len(partners)))]
        taken += [given[one], given[other]]

    def another() -> str:
        taken.append(following())
        return taken[-1]

    places = [another() for _ in range(contexts)]
    people = [
        [given[(c, e)] if (c, e) in given else another() for e in range(PEOPLE)]
        for c in range(contexts)
    ]
    return Names(places, people)


# --- order_seed ----------------------------------------------------------------


@dataclass(frozen=True)
class Order:
    """조각 틀의 번호(1이나 2)와 문장의 순서."""

    fact_templates: dict[str, list[list[int]]]  # 관계 -> context -> 사람 번호
    rule_templates: list[list[list[int]]]  # context -> 조각 -> 자리
    pieces: list[list[list[int]]]  # context -> 조각 -> 문장 22개의 순서
    corrections: list[list[int]]  # context -> 정정 문장 10개의 순서


def _halves(rng, number: int, templates: int) -> list[int]:
    """섞은 순서의 앞 절반에 틀 1, 뒤 절반에 틀 2. 틀이 하나면 뽑지 않고 모두 1이다."""
    chosen = [1] * number
    if templates == 2:
        for index in rng.permutation(number)[number // 2 :]:
            chosen[int(index)] = 2
    return chosen


def _rows(flat: list, width: int) -> list[list]:
    return [flat[i : i + width] for i in range(0, len(flat), width)]


def draw_order(rng, split: str, contexts: int) -> Order:
    piece_bank = bank.PIECE_BANK[split]
    fact_templates = {
        relation: _rows(_halves(rng, contexts * PEOPLE, len(piece_bank[relation])), PEOPLE)
        for relation in RELATIONS
    }
    rules = _halves(
        rng, contexts * PIECES * bank.RULES_PER_PIECE, len(piece_bank[bank.RULE])
    )
    sentences = PER_PIECE * len(RELATIONS) + bank.RULES_PER_PIECE
    pieces, corrections = [], []
    for _ in range(contexts):
        pieces.append([rng.permutation(sentences).tolist() for _ in range(PIECES)])
        corrections.append(rng.permutation(PIECES * bank.CORRECTIONS_PER_PIECE).tolist())
    return Order(
        fact_templates=fact_templates,
        rule_templates=_rows(_rows(rules, bank.RULES_PER_PIECE), PIECES),
        pieces=pieces,
        corrections=corrections,
    )


# --- harness_seed ----------------------------------------------------------------


@dataclass(frozen=True)
class Harness:
    """질문 틀의 번호와 질문의 순서."""

    diff_templates: dict[str, list[list[int]]]  # 관계 -> context -> 조각
    hop2_templates: list[list[int]]  # context -> 사람 번호
    questions: list[int]


def draw_harness(rng, split: str, contexts: int, questions: int) -> Harness:
    question_bank = bank.QUESTION_BANK[split]
    diff = {
        relation: _rows(_halves(rng, contexts * PIECES, len(question_bank[relation])), PIECES)
        for relation in RELATIONS
    }
    hop2 = _rows(_halves(rng, contexts * PEOPLE, len(question_bank[bank.HOP2])), PEOPLE)
    return Harness(diff, hop2, rng.permutation(questions).tolist())

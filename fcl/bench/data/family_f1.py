"""F1: 장소마다의 규칙표 (직책, 동사) → 결과(data-spec §3.2).

`sample_f1`이 context 하나를 표집한다. 구멍 칸(투입에 한 번도 나오지 않는 칸)과 iso context(앞
context의 규칙표를 그대로 베낀 것)는 확률로 정하거나 부르는 쪽이 지정한다. 수정 후보는
`propose_cell_revision`과 `propose_bind_revision`이 만든다. 두 번 고치는 문항은 앞의 수정을
`after`에 넣어 한 번 더 부른다.
"""

from __future__ import annotations

import dataclasses
import random
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import ClassVar

from fcl.bench.data.latent import (
    MAX_ATTEMPTS,
    Count,
    LatentContext,
    LatentError,
    NameSource,
    Revision,
    check_params,
    draw_count,
    draw_persons,
    make_statement,
)
from fcl.contracts import vocab
from fcl.contracts.canon import hash_obj

Cell = tuple[str, str]  # (직책, 동사)

OUTCOMES_MAX = 5  # context가 결과를 뽑는 묶음의 크기는 min(칸 수, 5)
OUTCOME_CELLS_MAX = 2  # 한 결과는 표에서 최대 두 칸
# REV-BIND가 옛 직책을 말하는 비율. data-spec §4.3의 R1 35% 대 R2 25%
P_EXPLICIT = 35 / 60


@dataclass(frozen=True)
class F1Params:
    """data-spec §3.2의 기본값. 개수는 정수 하나나 (최소, 최대)로 준다.

    | 칸 | 범위(양 끝 포함) |
    |---|---|
    | `n_role`, `n_verb` | 2~3 |
    | `n_person` | 4~6 |
    | `n_thing` | 3~5 |
    | `p_hole`, `p_iso`, `p_bindrev` | 0~0.3 |
    | `p_cellrev` | 0~1 |
    | `p_restate`, `p_anti` | 0~0.5 |
    """

    n_role: Count = 2
    n_verb: Count = 2
    n_person: Count = 5
    n_thing: Count = 4
    p_hole: float = 0.15
    p_iso: float = 0.15
    p_cellrev: float = 0.5
    p_bindrev: float = 0.15
    p_restate: float = 0.3
    p_anti: float = 0.3  # 수정마다. §3.2에는 없고 §4.3(R6)이 두 family에 같게 정한다

    RANGES: ClassVar[Mapping[str, tuple[float, float]]] = {
        "n_role": (2, 3), "n_verb": (2, 3), "n_person": (4, 6), "n_thing": (3, 5),
        "p_hole": (0, 0.3), "p_iso": (0, 0.3), "p_cellrev": (0, 1), "p_bindrev": (0, 0.3),
        "p_restate": (0, 0.5), "p_anti": (0, 0.5),
    }  # fmt: skip

    def __post_init__(self):
        check_params(self)


def table_of(context: LatentContext) -> dict[Cell, str]:
    """처음 상태의 규칙표. 구멍 칸의 (투입에 나오지 않는) 결과도 들어 있다."""
    return {(row["role"], row["verb"]): row["outcome"] for row in context.latent}


def hole_of(context: LatentContext) -> Cell | None:
    return next(((row["role"], row["verb"]) for row in context.latent if row["hidden"]), None)


def _schema_id(table: Mapping[Cell, str]) -> str:
    return "f1-" + hash_obj(sorted([*cell, outcome] for cell, outcome in table.items()))[:16]


def clashes_enough(table: Mapping[Cell, str], other: Mapping[Cell, str]) -> bool:
    """겹치는 (직책, 동사) 칸의 절반 이상이 다른 결과를 갖는가(겹치지 않으면 참)."""
    shared = table.keys() & other.keys()
    return 2 * sum(table[cell] != other[cell] for cell in shared) >= len(shared)


def _draw_table(
    rng: random.Random, n_role: int, n_verb: int, verbs: Sequence[str], hole: Cell | None
) -> dict[Cell, str]:
    """직책과 동사의 부분집합과 규칙표. `hole`을 지정했으면 그 칸이 표에 들게 뽑는다."""

    def subset(pool: Sequence[str], size: int, needed: str | None) -> list[str]:
        kept = [] if needed is None else [needed]
        rest = [value for value in pool if value not in kept]
        return kept + rng.sample(rest, size - len(kept))

    role, verb = hole or (None, None)
    roles, chosen = subset(vocab.ROLES, n_role, role), subset(verbs, n_verb, verb)
    cells = [(r, v) for r in roles for v in chosen]
    pool = rng.sample(list(vocab.OUTCOMES), min(len(cells), OUTCOMES_MAX))
    return dict(zip(cells, rng.sample(pool * OUTCOME_CELLS_MAX, len(cells)), strict=True))


def sample_f1(
    rng: random.Random,
    names: NameSource,
    verbs: Sequence[str],
    context: str,
    *,
    others: Sequence[LatentContext] = (),
    params: F1Params | None = None,
    hole: Cell | bool | None = None,
    iso: LatentContext | bool | None = None,
) -> LatentContext:
    """F1 context 하나. `verbs`는 세계의 동사 어휘, `others`는 앞에 만든 F1 context들이다.

    - `hole`: None이면 확률 p_hole, 참거짓이면 구멍을 둘지, (직책, 동사)면 바로 그 칸.
    - `iso`: None이면 확률 p_iso로 `others`에서 하나, False면 안 함, True면 `others`에서 하나,
      context를 주면 그것의 규칙표를 베낀다. 장소, 사람, 사물은 늘 새것이고 구멍은 따로 정한다.

    iso가 아니면 `others`의 어느 context와 견줘도 겹치는 칸의 절반 이상이 다른 결과다.
    """
    params = params or F1Params()
    if any(other.family != "F1" for other in others):
        raise ValueError("others takes F1 contexts")
    if iso is None:
        iso = bool(others) and rng.random() < params.p_iso
    if iso is True:
        if not others:
            raise ValueError("an iso context needs an earlier context")
        iso = rng.choice(others)
    if hole is None:
        hole = rng.random() < params.p_hole
    asked = hole if isinstance(hole, tuple) else None

    if iso:
        table = table_of(iso)
        if asked and asked not in table:
            raise ValueError(f"the copied table has no cell {asked}")
    else:
        n_role, n_verb = draw_count(rng, params.n_role), draw_count(rng, params.n_verb)
        tables = [table_of(other) for other in others]
        for _ in range(MAX_ATTEMPTS):
            table = _draw_table(rng, n_role, n_verb, verbs, asked)
            if all(clashes_enough(table, other) for other in tables):
                break
        else:
            raise LatentError("no rule table differs enough from the earlier contexts")
    hidden = asked or (rng.choice(list(table)) if hole else None)

    place = names.place()
    persons, near = draw_persons(rng, names, draw_count(rng, params.n_person), others)
    things = tuple(names.thing() for _ in range(draw_count(rng, params.n_thing)))
    # 직책마다 한 사람은 있어야 칸을 드러낼 수 있다. 그 사람만 사례에 나온다: 나머지 사람은
    # 동사를 한 적이 없어 combine 문항의 대상이 될 수 있다(no-direct-answer).
    roles = list(dict.fromkeys(role for role, _ in table))
    actors = dict(zip(roles, rng.sample(persons, len(roles)), strict=True))
    role_of = {person: role for role, person in actors.items()}
    facts = tuple(
        make_statement(
            f"{context}-f{number}", "BIND", context,
            place=place, person=person, role=role_of.get(person) or rng.choice(roles),
        )
        for number, person in enumerate(persons, start=1)
    )  # fmt: skip

    rules, events, restates = [], [], []
    for number, ((role, verb), outcome) in enumerate(table.items(), start=1):
        if (role, verb) == hidden:
            continue
        cell = {"role": role, "verb": verb, "outcome": outcome}
        rules.append(make_statement(f"{context}-c{number}", "CELL", context, place=place, **cell))
        case = {
            "place": place, "person": actors[role], **cell, "thing": rng.choice(things),
        }  # fmt: skip
        events.append(
            make_statement(f"{context}-e{number}", "INST", context, **case, restate=False)
        )
        if rng.random() < params.p_restate:
            restates.append(
                make_statement(f"{context}-s{number}", "INST", context, **case, restate=True)
            )

    made = LatentContext(
        context=context,
        family="F1",
        place=place,
        schema=_schema_id(table),
        persons=persons,
        latent=tuple(
            {"role": role, "verb": verb, "outcome": outcome, "hidden": (role, verb) == hidden}
            for (role, verb), outcome in table.items()
        ),
        facts=facts,
        rules=tuple(rules),
        events=tuple(events),
        restates=tuple(restates),
        things=things,
        near=near,
        iso_of=iso.context if iso else None,
    )
    revisions: list[Revision] = []
    if rng.random() < params.p_cellrev:
        revisions.append(propose_cell_revision(rng, made, p_anti=params.p_anti))
    for person in persons:
        if rng.random() < params.p_bindrev:
            revisions.append(
                propose_bind_revision(rng, made, person, after=revisions, p_anti=params.p_anti)
            )
    return dataclasses.replace(made, revisions=tuple(revisions))


# --- 수정 후보 -------------------------------------------------------------------------


def _values_over_time(
    context: LatentContext, after: Sequence[Revision]
) -> tuple[dict[Cell, list[str]], dict[str, list[str]]]:
    """칸과 사람마다 값이 바뀌어 온 열(마지막이 지금 값)."""
    cells = {cell: [outcome] for cell, outcome in table_of(context).items()}
    roles = {fact["slots"]["person"]: [fact["slots"]["role"]] for fact in context.facts}
    for revision in after:
        slots = revision.statement["slots"]
        if revision.statement["kind"] == "REV-CELL":
            cells[slots["role"], slots["verb"]].append(slots["new_outcome"])
        else:
            roles[slots["person"]].append(slots["new_role"])
    return cells, roles


def _revision(
    rng: random.Random,
    context: LatentContext,
    after: Sequence[Revision],
    p_anti: float,
    kind: str,
    slots: Mapping,
    anti: Mapping,
) -> Revision:
    number = len(after) + 1
    place = context.place
    statement = make_statement(
        f"{context.context}-r{number}", kind, context.context, place=place, **slots
    )
    if rng.random() >= p_anti:
        return Revision(statement)
    empty = {"person": None, "role": None, "verb": None}
    again = make_statement(
        f"{context.context}-a{number}", "ANTI", context.context, place=place, **{**empty, **anti}
    )
    return Revision(statement, again)


def propose_cell_revision(
    rng: random.Random,
    context: LatentContext,
    cell: Cell | None = None,
    *,
    after: Sequence[Revision] = (),
    p_anti: float = F1Params.p_anti,
) -> Revision:
    """규칙표 칸 하나의 수정(REV-CELL). `after`는 이 context에 이미 정한 수정 전부다.

    새 결과는 그 칸이 가졌던 어떤 값과도 다르고, 고친 표에서도 한 결과가 두 칸을 넘지 않는다.
    """
    cells, _ = _values_over_time(context, after)
    open_cells = [candidate for candidate in cells if candidate != hole_of(context)]
    cell = cell or rng.choice(open_cells)
    if cell not in open_cells:
        raise ValueError(f"{cell} is not a revealed cell of {context.context}")
    used = Counter(values[-1] for other, values in cells.items() if other != cell)
    role, verb = cell
    old = cells[cell][-1]
    new = rng.choice(
        [
            outcome
            for outcome in vocab.OUTCOMES
            if outcome not in cells[cell] and used[outcome] < OUTCOME_CELLS_MAX
        ]
    )
    return _revision(
        rng, context, after, p_anti, "REV-CELL",
        {"role": role, "verb": verb, "old_outcome": old, "new_outcome": new},
        {"about": "outcome", "old_value": old, "role": role, "verb": verb},
    )  # fmt: skip


def propose_bind_revision(
    rng: random.Random,
    context: LatentContext,
    person: str | None = None,
    *,
    after: Sequence[Revision] = (),
    p_anti: float = F1Params.p_anti,
) -> Revision:
    """한 사람의 직책 수정(REV-BIND). 새 직책은 이 context가 쓰는 다른 직책이다.

    사례(INST)에 나오는 사람이면 그 사례는 이 수정보다 앞에 놓여야 한다. 직책이 둘뿐인 context의
    둘째 수정은 처음 직책으로 돌아간다.
    """
    cells, roles = _values_over_time(context, after)
    person = person or rng.choice(context.persons)
    values = roles[person]
    others = [role for role in dict.fromkeys(role for role, _ in cells) if role != values[-1]]
    unused = [role for role in others if role not in values]
    mode = "explicit" if rng.random() < P_EXPLICIT else "implicit"
    return _revision(
        rng, context, after, p_anti, "REV-BIND",
        {
            "person": person, "old_role": values[-1], "new_role": rng.choice(unused or others),
            "mode": mode,
        },
        {"about": "role", "old_value": values[-1], "person": person},
    )  # fmt: skip

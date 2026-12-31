"""F2: 집마다의 보고선과, family 전체에서 하나인 badge 상속 규칙(data-spec §3.3).

규칙: 자기 badge(own)가 있으면 그것을, 없으면 보고하는 사람의 badge를 단다. context마다 다른
것은 보고선과 자기 badge뿐이라 모든 F2 context의 schema는 `SCHEMA` 하나다. 규칙을 진술하는
문장(`RULE_STATEMENT`)도 세계에 하나다.

수정 후보는 `propose_rewire`(재배선)와 `propose_own_revision`(자기 badge 교체·반납)이 만든다.
"""

from __future__ import annotations

import dataclasses
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import ClassVar

from fcl.bench.data.latent import (
    Count,
    LatentContext,
    NameSource,
    Revision,
    check_params,
    draw_count,
    draw_persons,
    make_statement,
)
from fcl.contracts import vocab

SCHEMA = "F2-inherit"
RULE_STATEMENT = make_statement("rule-inherit", "RULE-INHERIT", None)
# 자기 badge를 보고선과 한 문장으로 말하는 비율. 나머지는 따로 말한다(OWN). 명세에 없는 값이다.
P_OWN_WITH_EDGE = 0.5


@dataclass(frozen=True)
class F2Params:
    """data-spec §3.3의 기본값. `n_member`는 정수 하나나 (최소, 최대)로 준다.

    | 칸 | 범위(양 끝 포함) |
    |---|---|
    | `n_member` | 5~8 |
    | `depth_max` | 정수 2~3 |
    | `p_own` | 0~0.4 |
    | `p_rewire` | 0~1 |
    | `p_ownrev` | 0~0.3 |
    | `p_derived` | 0~0.6 |
    | `p_anti` | 0~0.5 |
    """

    n_member: Count = 6
    depth_max: int = 3
    p_own: float = 0.35  # 한 집에 색이 셋쯤 있어야 함께 나온 색만으로 정답이 정해지지 않는다
    p_rewire: float = 0.5
    p_ownrev: float = 0.2  # 자기 badge 하나마다
    p_derived: float = 0.4
    p_anti: float = 0.3

    RANGES: ClassVar[Mapping[str, tuple[float, float]]] = {
        "n_member": (5, 8), "depth_max": (2, 3), "p_own": (0, 0.4), "p_rewire": (0, 1),
        "p_ownrev": (0, 0.3), "p_derived": (0, 0.6), "p_anti": (0, 0.5),
    }  # fmt: skip

    def __post_init__(self):
        check_params(self)


@dataclass
class Lines:
    """어느 때의 보고선과 자기 badge. head는 `superior`가 None이다."""

    superior: dict[str, str | None]
    own: dict[str, str | None]

    def badge(self, person: str) -> str:
        """재귀 정의 그대로: own이 있으면 own, 없으면 보고하는 사람의 badge."""
        return self.own[person] or self.badge(self.superior[person])

    def badges(self) -> dict[str, str]:
        return {person: self.badge(person) for person in self.superior}

    def depth(self, person: str) -> int:
        above = self.superior[person]
        return 0 if above is None else 1 + self.depth(above)

    def below(self, person: str) -> set[str]:
        """직접이든 건너서든 `person`에게 보고하는 사람들."""
        direct = {other for other, above in self.superior.items() if above == person}
        return direct.union(*(self.below(other) for other in direct))

    def rewired(self, person: str, superior: str) -> Lines:
        return Lines({**self.superior, person: superior}, self.own)


def lines_of(context: LatentContext, after: Sequence[Revision] = ()) -> Lines:
    """`after`의 수정이 모두 일어난 뒤의 상태."""
    lines = Lines(
        {row["person"]: row["superior"] for row in context.latent},
        {row["person"]: row["own_color"] for row in context.latent},
    )
    for revision in after:
        slots = revision.statement["slots"]
        if revision.statement["kind"] == "REV-EDGE":
            lines.superior[slots["person"]] = slots["new_superior"]
        else:
            lines.own[slots["person"]] = slots["new_color"]
    return lines


def derived_statement(
    context: LatentContext, stmt: str, person: str, site: str, *, after: Sequence[Revision] = ()
) -> dict:
    """`after`의 수정 뒤에 `person`이 단 badge를 보이는 파생 값(DERIVED)."""
    return make_statement(
        stmt, "DERIVED", context.context,
        place=context.place, person=person, color=lines_of(context, after).badge(person),
        site=site,
    )  # fmt: skip


def sample_f2(
    rng: random.Random,
    names: NameSource,
    context: str,
    *,
    others: Sequence[LatentContext] = (),
    params: F2Params | None = None,
) -> LatentContext:
    """F2 context 하나. `others`는 앞에 만든 F2 context들이다(근접 이름의 짝)."""
    params = params or F2Params()
    place = names.place()
    persons, near = draw_persons(rng, names, draw_count(rng, params.n_member), others)
    head, *members = persons
    lines = Lines({head: None}, {head: rng.choice(vocab.COLORS)})
    for person in members:
        above = [other for other in lines.superior if lines.depth(other) < params.depth_max]
        lines.superior[person] = rng.choice(above)
        lines.own[person] = None
        if rng.random() < params.p_own:
            # 한 집의 자기 badge는 서로 다르다. 그래야 상속받을 값과도 다르다
            lines.own[person] = rng.choice(_unused_colors(lines))

    facts = [
        make_statement(
            f"{context}-f1", "HEAD", context, place=place, person=head, color=lines.own[head]
        )
    ]
    for person in members:
        own = lines.own[person]
        together = own is not None and rng.random() < P_OWN_WITH_EDGE
        facts.append(
            make_statement(
                f"{context}-f{len(facts) + 1}", "EDGE", context,
                place=place, person=person, superior=lines.superior[person],
                own_color=own if together else None,
            )
        )  # fmt: skip
        if own is not None and not together:
            facts.append(
                make_statement(
                    f"{context}-f{len(facts) + 1}", "OWN", context,
                    place=place, person=person, color=own,
                )
            )  # fmt: skip

    made = LatentContext(
        context=context,
        family="F2",
        place=place,
        schema=SCHEMA,
        persons=persons,
        latent=tuple(
            {"person": person, "superior": lines.superior[person], "own_color": lines.own[person]}
            for person in persons
        ),
        facts=tuple(facts),
        near=near,
    )
    events = tuple(
        derived_statement(made, f"{context}-e{number}", person, rng.choice(vocab.SITES))
        for number, person in enumerate(members, start=1)
        if rng.random() < params.p_derived
    )
    revisions: list[Revision] = []
    if rng.random() < params.p_rewire:
        rewire = propose_rewire(rng, made, depth_max=params.depth_max, p_anti=params.p_anti)
        revisions += [rewire] if rewire else []
    for person in persons:
        if lines.own[person] is not None and rng.random() < params.p_ownrev:
            revisions.append(
                propose_own_revision(rng, made, person, after=revisions, p_anti=params.p_anti)
            )
    return dataclasses.replace(made, events=events, revisions=tuple(revisions))


# --- 수정 후보 -------------------------------------------------------------------------


def _unused_colors(lines: Lines, *more: str | None) -> list[str]:
    used = {*lines.own.values(), *more}
    return [color for color in vocab.COLORS if color not in used]


def _revision(
    rng: random.Random,
    context: LatentContext,
    after: Sequence[Revision],
    p_anti: float,
    kind: str,
    slots: Mapping,
    changed: Mapping[str, str],
) -> Revision:
    """`changed`는 이 수정으로 badge가 바뀐 사람과 옛 badge다. 재언급은 그 가운데 하나를 말하고,
    아무도 바뀌지 않은 재배선이면 옛 보고 대상을 말한다.
    """
    number = len(after) + 1
    place = context.place
    statement = make_statement(
        f"{context.context}-r{number}", kind, context.context, place=place, **slots
    )
    if rng.random() >= p_anti:
        return Revision(statement)
    if changed:
        person = rng.choice(list(changed))
        about, old_value = "color", changed[person]
    else:
        about, person, old_value = "person", slots["person"], slots["old_superior"]
    return Revision(
        statement,
        make_statement(
            f"{context.context}-a{number}", "ANTI", context.context,
            place=place, about=about, old_value=old_value, person=person, role=None, verb=None,
        ),
    )  # fmt: skip


def _changed(before: Lines, after: Lines) -> dict[str, str]:
    now = after.badges()
    return {person: old for person, old in before.badges().items() if now[person] != old}


def propose_rewire(
    rng: random.Random,
    context: LatentContext,
    person: str | None = None,
    *,
    after: Sequence[Revision] = (),
    depth_max: int = F2Params.depth_max,
    p_anti: float = F2Params.p_anti,
) -> Revision | None:
    """한 사람의 보고 대상 수정(REV-EDGE). 가능한 재배선이 없으면 None.

    하위 구성원의 badge까지 바뀌는 것(전파), 하위 구성원이 있는 사람, 나머지의 순서로 고른다.
    고친 뒤에도 순환이 없고 깊이가 `depth_max`를 넘지 않는다.
    """
    lines = lines_of(context, after)
    ranked: dict[int, list[tuple[str, str]]] = {}
    for mover, above in lines.superior.items():
        if above is None or (person is not None and mover != person):
            continue
        below = lines.below(mover)
        for target in lines.superior:
            if target in (mover, above) or target in below:
                continue
            new = lines.rewired(mover, target)
            if max(new.depth(other) for other in new.superior) > depth_max:
                continue
            spreads = bool(below & _changed(lines, new).keys())
            ranked.setdefault(0 if spreads else 1 if below else 2, []).append((mover, target))
    if not ranked:
        return None
    mover, target = rng.choice(ranked[min(ranked)])
    return _revision(
        rng, context, after, p_anti, "REV-EDGE",
        {"person": mover, "old_superior": lines.superior[mover], "new_superior": target},
        _changed(lines, lines.rewired(mover, target)),
    )  # fmt: skip


def propose_own_revision(
    rng: random.Random,
    context: LatentContext,
    person: str,
    *,
    after: Sequence[Revision] = (),
    p_anti: float = F2Params.p_anti,
) -> Revision:
    """자기 badge의 수정(REV-OWN): 다른 색으로 바꾸거나 반납한다(반반). head는 바꾸기만 한다.

    그 집에서 쓰지 않은 색이 없으면 반납이고, 반납할 수 없는 head면 ValueError다.
    """
    lines = lines_of(context, after)
    old = lines.own[person]
    if old is None:
        raise ValueError("own badge revisions start from a person with an own badge")
    returned = lines.superior[person] is not None and rng.random() < 0.5
    # 앞의 수정에서 지나간 색도 피한다
    past = [
        revision.statement["slots"]["old_color"]
        for revision in after
        if revision.statement["kind"] == "REV-OWN"
    ]
    unused = _unused_colors(lines, *past)
    if not unused and lines.superior[person] is None:
        raise ValueError(f"{context.context} has no unused color left for its head {person}")
    new = None if returned or not unused else rng.choice(unused)
    now = Lines(lines.superior, {**lines.own, person: new})
    return _revision(
        rng, context, after, p_anti, "REV-OWN",
        {"person": person, "old_color": old, "new_color": new},
        _changed(lines, now),
    )  # fmt: skip

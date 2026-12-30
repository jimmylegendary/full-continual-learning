"""세계 하나의 계획: band마다 물을 문항과, 그 문항이 서려면 투입에 있어야 할 것.

역설계다(data-spec §4.4). 문항의 할당에서 거꾸로 어느 band에 어떤 context와 수정을 둘지 정하고
(`plan_items`, `recipes`), 시간선(`timeline.py`)이 그것을 늘어놓으며, 다시 재생해 확인한 문항만
쓴다(`cuts.py`, `assemble.py`).

**정해 둔 것 넷**

- core의 transfer 여섯은 t-new-entities 3, t-premise 2, t-override 1이다. 뒤 band의 넷은
  t-new-entities 2, t-premise 1, t-override 1이다(F1과 F2가 둘씩).
- u3에 필요한 구멍 칸을 먼저 배정하고, 남는 장소에만 구멍 확률(p_hole)을 적용한다.
- 문항 할당과 수정의 확률 매개변수가 data-spec §4.3의 R1~R5 비율보다 앞선다. explicit과
  implicit의 35:25는 소속 수정(REV-BIND) 안에서만 쓴다.
- train의 되묻기에는 u4가 없다.

**상속 규칙의 증거.** 세계의 첫 context는 집이고, 상속받는 두 사람의 파생 값(DERIVED)과 그 풀이로
시작한다. 그 문장들은 고치지 않는다. 그래서 상속 규칙이 필요한 문항의 다른 근거는 모두 규칙이
드러난 뒤에 온다. 확률(p_derived)로 뽑은 파생 값이 둘에 못 미치면 채우고 그 수를 남긴다.

band 1 이후의 t-premise와 t-override는 그 band에 있는 집 하나의 파생 값 두 건을 근거로 갖는다.
규칙은 첫 집에서 이미 드러났으므로 이 두 유형의 band는 「규칙을 처음 알 수 있는 때」가 아니라
「그 근거를 그 band에서 다시 볼 수 있는 때」다. 근거가 든 구간이 band라는 정의와, 뒤 band의
transfer도 F1과 F2가 반반이라는 할당을 함께 지키는 길이 이것뿐이다.

**대상을 비켜 놓기.** `refusal`은 정답 함수가 스스로 막지 않는 셋을 거른다. 계획은 그런 문항만
남지 않도록, core의 집마다 고쳐지지 않고 파생 값도 없는 상속받는 사람을 하나 이상 남긴다.
"""

from __future__ import annotations

import dataclasses
import random
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from fcl.bench.data import family_f1, family_f2
from fcl.bench.data.family_f1 import F1Params
from fcl.bench.data.family_f2 import F2Params
from fcl.bench.data.latent import (
    LatentContext,
    LatentError,
    Revision,
    draw_verbs,
    make_statement,
)
from fcl.bench.data.replay import RULE_EXAMPLES, WorldState
from fcl.contracts import vocab

LAYOUTS = ("block", "interleaved")
_ROLES_TO_REVISE = 3  # 직책의 수정을 묻기로 한 장소의 직책 수
_COLORS_TO_REVISE = 3  # 수정을 묻기로 한 집에 있는 badge 색의 수의 하한
_TRIES = 500  # 계획에 맞는 집이 나올 때까지 다시 뽑는 횟수


class PlanError(RuntimeError):
    """계획을 채울 수 없다. 무엇이 모자란지 말한다."""


@dataclass(frozen=True)
class WorldParams:
    """세계의 매개변수. 기본값은 docs/18 §3.8과 data-spec §3~§6의 값이다.

    명세에 없는 값은 다음과 같다.

    - `piece_sizes`: 새 사실을 담은 조각의 문장 수 1~4의 비중
    - `p_neutral`, `p_attach`: context에 중립 문장만의 조각을 하나 더할 확률, 조각에 중립 문장을
      붙일 확률
    - `p_late`: 돌아오는 context가 소속이나 보고 하나를 그때서야 말할 확률
    - `anti_items`: revise 문항 가운데 비권위 재언급이 있는 것을 고르려는 몫(하한은 0.25다)
    """

    f1: F1Params = F1Params()
    f2: F2Params = F2Params()
    layout: str | None = None  # None이면 seed의 홀짝으로 반반
    p_return: float = 0.4
    return_gap: int = 8  # 돌아온 context의 앞에 끼는 다른 조각의 최소 수
    piece_sizes: tuple[float, float, float, float] = (0.2, 0.45, 0.25, 0.1)
    p_neutral: float = 0.5
    p_attach: float = 0.05
    p_late: float = 0.5
    anti_items: float = 0.35
    obs_session: tuple[int, int] = (6, 14)
    doc_session: tuple[int, int] = (1, 3)
    aligned_max: float = 0.25
    day_step: float = 1.5  # 조각 사이 날짜 간격의 평균
    doc_events: int = 8  # 문서 한 건이 담는 사건 문장의 상한
    doc_mixed_max: float = 0.3

    def __post_init__(self):
        if self.layout not in (None, *LAYOUTS):
            raise ValueError(f"layout is one of {LAYOUTS}")
        if self.return_gap < 1 or not 0 <= self.p_return <= 1:
            raise ValueError("p_return is a probability and return_gap is at least 1")

    def layout_of(self, seed: int) -> str:
        return self.layout or LAYOUTS[seed % 2]


# --- 문항 계획 ------------------------------------------------------------------------


@dataclass(frozen=True)
class ItemSlot:
    """물을 문항 하나의 자리.

    `gap`, `hops`, `anti`, `twice`는 바라는 난이도다. 맞는 후보가 없으면 같은 유형과 family의
    다른 후보를 쓰고, 실제 분포를 감사 기록에 적는다. `subtype`은 transfer와 unknown에서는
    그대로 지킨다.
    """

    band: int
    type: str
    family: str
    subtype: str
    gap: str | None = None
    hops: int | None = None
    anti: bool = False
    twice: bool = False  # 두 번 고쳐진 값을 묻는다


_PAIRS = {
    ("recall", "F1"): ("r-inst", "r-bind"),
    ("recall", "F2"): ("r-edge", "r-own"),
    ("combine", "F1"): ("c-bridge-role", "c-bridge-place"),
    ("combine", "F2"): ("c-chain", "c-chain"),
    ("revise", "F1"): ("v-rule", "v-bind"),
    ("revise", "F2"): ("v-rewire", "v-own"),
}
_TRANSFER = {
    0: (("F1", "t-new-entities"),) * 3 + (("F2", "t-premise"),) * 2 + (("F2", "t-override"),),
    1: (("F1", "t-new-entities"),) * 2 + (("F2", "t-premise"), ("F2", "t-override")),
}


def _unknowns(split: str, rng: random.Random) -> dict[int, list[tuple[str, str]]]:
    """band마다의 되묻기. F2는 band마다 u1-near 하나라서 F1은 둘을 넘지 않는다."""
    train = split == "train"
    cells = rng.sample(("u2", "u3"), 2)
    first, second = rng.sample((1, 2), 2)
    return {
        0: [
            ("F2", "u1-near"), ("F1", "u2"), ("F1", "u3"),
            ("F2", "u1-far") if train else ("F3", "u4"),
        ],
        first: [("F2", "u1-near"), ("F1", "u1-far"), ("F1", cells[0])],
        second: [("F2", "u1-near"), ("F1", "u1-far") if train else ("F3", "u4"), ("F1", cells[1])],
    }  # fmt: skip


def plan_items(split: str, rng: random.Random, anti_items: float = 0.35) -> tuple[ItemSlot, ...]:
    """band마다의 문항 자리. 수는 계약의 `QUOTA`이고 유형마다 F1과 F2의 차가 1 이하다."""
    unknowns = _unknowns(split, rng)
    slots: list[ItemSlot] = []
    for band, quota in vocab.QUOTA.items():
        for (kind, family), pair in _PAIRS.items():
            count = quota[kind] // 2
            subtypes = [*pair, *rng.choices(pair, k=count - 2)]
            gaps = rng.sample(("near" if kind == "revise" else "adjacent", "mid", "far"), 3)
            depths = rng.sample((1, 2, 3), 3)  # c-chain의 깊이. 근거는 규칙을 빼고 하나 더 많다
            for number, subtype in enumerate(subtypes):
                slots.append(
                    ItemSlot(
                        band, kind, family, subtype,
                        gap=None if kind == "recall" else gaps[number],
                        hops=1 + depths[number] if subtype == "c-chain" else None,
                    )
                )  # fmt: skip
        for family, subtype in _TRANSFER[min(band, 1)]:
            slots.append(ItemSlot(band, "transfer", family, subtype))
        for family, subtype in unknowns[band]:
            slots.append(ItemSlot(band, "unknown", family, subtype))

    revise = [index for index, slot in enumerate(slots) if slot.type == "revise"]
    for index in rng.sample(revise, round(anti_items * len(revise))):
        slots[index] = dataclasses.replace(slots[index], anti=True)
    twice = [
        index
        for index in revise
        if slots[index].band == max(vocab.QUOTA) and slots[index].subtype in ("v-rule", "v-own")
    ]
    index = rng.choice(twice)
    slots[index] = dataclasses.replace(slots[index], gap="far", twice=True)
    check_plan(split, slots)
    return tuple(slots)


def check_plan(split: str, slots: Sequence) -> None:
    """할당(계약의 `QUOTA`), F1과 F2의 차, core transfer의 나눔, train의 되묻기를 확인한다.

    계획(`ItemSlot`)과 다 만든 문항(`ItemRecord`)에 함께 쓴다.
    """
    for band, quota in vocab.QUOTA.items():
        mine = [slot for slot in slots if slot.band == band]
        if (found := Counter(slot.type for slot in mine)) != Counter(quota):
            raise PlanError(f"band {band} asks {dict(found)}, the quota is {dict(quota)}")
        for kind in quota:
            families = Counter(slot.family for slot in mine if slot.type == kind)
            if abs(families["F1"] - families["F2"]) > 1:
                raise PlanError(f"band {band} {kind}: F1 {families['F1']}, F2 {families['F2']}")
    core = Counter(slot.subtype for slot in slots if slot.band == 0 and slot.type == "transfer")
    if core != Counter({"t-new-entities": 3, "t-premise": 2, "t-override": 1}):
        raise PlanError(f"the core transfer items are {dict(core)}")
    if split == "train" and any(slot.family == "F3" for slot in slots):
        raise PlanError("the train split asks no F3 question")


# --- 정답 함수가 막지 않는 것 -----------------------------------------------------------


def refusal(subtype: str, slots: Mapping[str, str], state: WorldState) -> str | None:
    """이 상태에서 물으면 안 되는 문항의 이유. 괜찮으면 None.

    - event-revised: 사건(r-inst)이 말하는 칸이나 그 사람의 직책이 그 뒤에 고쳐졌다. 정답은 사건
      때의 결과라 칸 사이에서 같지만, 지금의 규칙으로 답한 것과 갈린다.
    - badge-shown: badge를 묻는 결합·수정 문항의 대상에게 지금 badge를 직접 말하는 파생 값이 있다
    - verb-shown: 결합 문항(c-bridge)의 대상이 그 동사를 한 사례가 있다
    """
    person = slots.get("person")
    if subtype == "r-inst":
        role = state.fact("role", slots["place"], person)
        # 직책이 고쳐졌으면 사건 때의 칸을 지금 직책으로는 찾을 수 없다. 그래서 직책부터 본다
        cell = role and state.fact("cell", slots["place"], role.value, slots["verb"])
        if cell is None or role.former or cell.former:
            return "event-revised"
    elif subtype in ("c-chain", "v-rewire", "v-own"):
        if state.value("worn", person) is not None:
            return "badge-shown"
    elif subtype in ("c-bridge-role", "c-bridge-place"):
        if any(who == person and verb == slots["verb"] for _, who, verb, _ in state.events):
            return "verb-shown"
    return None


# --- 이름 ----------------------------------------------------------------------------


class NamePool:
    """이름 공급자(`names.NameProvider`)를 감싸, 버린 context의 이름을 다음에 다시 준다.

    계획에 맞지 않는 context를 버릴 때마다 이름을 새로 쓰면 한 분할의 이름이 모자란다.
    """

    def __init__(self, provider):
        self.provider = provider
        self._free: dict[tuple[str, str | None], list[str]] = {}
        self._given: list[tuple[tuple[str, str | None], str]] = []

    def _take(self, kind: str, base: str | None = None) -> str:
        free = self._free.get((kind, base))
        if free:
            name = free.pop(0)
        elif base is None:
            name = getattr(self.provider, kind)()
        else:
            name = self.provider.near_person(base)
        self._given.append(((kind, base), name))
        return name

    def person(self) -> str:
        return self._take("person")

    def place(self) -> str:
        return self._take("place")

    def thing(self) -> str:
        return self._take("thing")

    def verb(self) -> str:
        return self._take("verb")

    def near_person(self, name: str) -> str:
        return self._take("person", name)

    def commit(self) -> None:
        """지금까지 준 이름을 쓴 것으로 굳힌다."""
        self._given.clear()

    def rollback(self) -> None:
        for key, name in reversed(self._given):
            self._free.setdefault(key, []).insert(0, name)
        self._given.clear()


# --- context에 넣을 것 -------------------------------------------------------------------


@dataclass(frozen=True)
class Ask:
    """수정 하나. `gap`은 고쳐질 값을 말한 문장과의 간격이다. far는 context가 돌아올 때 말한다."""

    subtype: str
    gap: str
    p_anti: float


@dataclass(frozen=True)
class Recipe:
    """context 하나에 꼭 있어야 할 것."""

    family: str
    asks: tuple[Ask, ...] = ()
    hole: tuple[str, str] | bool | None = None  # F1. `family_f1.sample_f1`의 hole
    pair: bool = False  # F2. 상속받는 두 사람의 파생 값이 있다
    opening: bool = False  # F2. 파생 값 두 건과 그 풀이로 시작한다(세계의 첫 context)
    chain: bool = False  # F2. c-chain을 물을 사람이 남는다
    late: bool | None = None  # 소속이나 보고 하나를 돌아와서 말한다. None이면 확률로
    again: bool = False  # 첫 방문에서 고친 값을 돌아와서 한 번 더 고친다
    chance: bool = True  # 수정, 재진술, 중립 문장의 확률 매개변수를 적용한다(core는 하지 않는다)


@dataclass
class ContextPlan:
    """context 하나의 문장들을 두 방문의 조각으로 나눈 것."""

    recipe: Recipe
    latent: LatentContext
    first: list[list[dict]]
    later: list[list[dict]] | None  # 돌아오지 않으면 None
    far: bool  # 돌아오는 방문에 간격이 먼 수정이나 늦은 사실이 있다
    revisions: tuple[Revision, ...]
    filled: int = 0  # 확률로 뽑은 파생 값이 모자라 채운 수

    @property
    def context(self) -> str:
        return self.latent.context


class Planner:
    """context를 하나씩 만들어 준다. 앞의 context를 기억해 서로 다르게 뽑는다."""

    def __init__(self, params: WorldParams, slots: Sequence[ItemSlot], names, rng: random.Random):
        self.params = params
        self.rng = rng
        self.names = NamePool(names)
        self.verbs = draw_verbs(self.names)
        self.names.commit()
        self.plans: list[ContextPlan] = []
        self.redrawn: Counter[str] = Counter()  # 계획에 맞지 않아 다시 뽑은 집의 이유
        self._waiting = {band: self._recipes(band, slots) for band in vocab.QUOTA}

    # --- band마다 꼭 필요한 context ----------------------------------------------------

    def _recipes(self, band: int, slots: Sequence[ItemSlot]) -> list[Recipe]:
        rng = self.rng
        holes = sum(slot.band == band and slot.subtype == "u3" for slot in slots)
        if band:
            twice = next((s for s in slots if s.twice and s.band == band + 1), None)
            needed = [
                Recipe("F2", (Ask(subtype, gap, self.params.f2.p_anti),), pair=True)
                for subtype, gap in zip(
                    _PAIRS["revise", "F2"], rng.sample(("near", "mid"), 2), strict=True
                )
            ]
            needed += [Recipe("F1", hole=True)] * holes
            if twice:
                ask = Ask(twice.subtype, "mid", 0.0)
                needed.append(Recipe(twice.family, (ask,), again=True, late=False))
            rng.shuffle(needed)
            return needed

        def asks(family: str, params) -> list[tuple[Ask, ...]]:
            """far, mid, near의 순서로 하나씩. 하나에는 재언급이 꼭 따른다."""
            mine = [s.subtype for s in slots if s.band == 0 and s.family == family]
            subtypes = [s for s in mine if s in _PAIRS["revise", family]]
            sure = rng.randrange(3)
            return [
                (Ask(subtype, gap, 1.0 if number == sure else params.p_anti),)
                for number, (subtype, gap) in enumerate(
                    zip(rng.sample(subtypes, 3), ("far", "mid", "near"), strict=True)
                )
            ]

        halls, houses = asks("F1", self.params.f1), asks("F2", self.params.f2)
        second, third = rng.sample((1, 2), 2)
        fixed = {"chance": False}
        return [
            Recipe("F2", houses[0], pair=True, opening=True, chain=True, late=True, **fixed),
            Recipe("F1", halls[0], hole=False, late=True, **fixed),
            Recipe("F2", houses[second], chain=True, late=False, **fixed),
            Recipe("F1", halls[second], hole=False, late=False, **fixed),
            Recipe("F2", houses[third], chain=True, late=False, **fixed),
            Recipe("F1", halls[third], hole=bool(holes), late=False, **fixed),
        ]

    def left(self, band: int) -> int:
        """그 band에 꼭 필요한 context 가운데 아직 만들지 않은 수."""
        return len(self._waiting[band])

    def next(self, band: int | None = None) -> ContextPlan:
        """다음 context. 그 band에 꼭 필요한 것부터이고, 없거나 band를 주지 않으면 수가 적은
        family로 확률대로 만든다.
        """
        waiting = self._waiting.get(band)
        if waiting:
            recipe = waiting.pop(0)
        else:
            count = Counter(plan.latent.family for plan in self.plans)
            families = sorted(("F1", "F2"), key=lambda family: count[family])
            even = count["F1"] == count["F2"]
            recipe = Recipe(self.rng.choice(families) if even else families[0])
        plan = self._hall(recipe) if recipe.family == "F1" else self._house(recipe)
        self.names.commit()
        self.plans.append(plan)
        return plan

    def _others(self, family: str) -> list[LatentContext]:
        return [plan.latent for plan in self.plans if plan.latent.family == family]

    def _asks(self, recipe: Recipe, returns: bool, chances: Sequence[tuple[str, float, float]]):
        """꼭 필요한 수정에, (하위유형, 확률, 재언급의 확률)마다 뽑은 것을 더한다."""
        asks = list(recipe.asks)
        if recipe.chance:
            gaps = ("near", "mid", "far") if returns else ("near", "mid")
            asks += [
                Ask(subtype, self.rng.choice(gaps), p_anti)
                for subtype, chance, p_anti in chances
                if self.rng.random() < chance
            ]
        return sorted(asks, key=lambda ask: ("near", "mid", "far").index(ask.gap))

    def _returns(self, recipe: Recipe) -> tuple[bool, bool]:
        """(돌아오는가, 돌아와서 늦은 사실을 말하는가)."""
        must = recipe.again or recipe.late or any(ask.gap == "far" for ask in recipe.asks)
        returns = must or (recipe.chance and self.rng.random() < self.params.p_return)
        late = recipe.late if recipe.late is not None else self.rng.random() < self.params.p_late
        return bool(returns), bool(returns and late)

    # --- F1 -----------------------------------------------------------------------

    def _hall(self, recipe: Recipe) -> ContextPlan:
        rng, f1 = self.rng, self.params.f1
        others = self._others("F1")
        hole = recipe.hole
        if hole is True:  # 다른 장소에서 드러난 칸이어야 가장 가까운 것이 있다
            hole = rng.choice(
                [(e["slots"]["role"], e["slots"]["verb"]) for o in others for e in o.events]
            )
        # 직책이 둘뿐인 장소에서는 지금 직책과 옛 직책만 나와, 함께 나온 값만 보아도 반은 맞는다
        roles = any(ask.subtype == "v-bind" for ask in recipe.asks)
        latent = family_f1.sample_f1(
            rng, self.names, self.verbs, f"c{len(self.plans) + 1:02d}", others=others, hole=hole,
            iso=False if roles or isinstance(hole, tuple) else None,
            params=dataclasses.replace(
                f1, p_cellrev=0, p_bindrev=0, n_role=_ROLES_TO_REVISE if roles else f1.n_role
            ),
        )  # fmt: skip
        returns, has_late = self._returns(recipe)
        actors = [event["slots"]["person"] for event in latent.events]
        targets = [person for person in latent.persons if person not in actors]
        rng.shuffle(targets)
        late = targets.pop() if has_late else None
        cells = [(e["slots"]["role"], e["slots"]["verb"]) for e in latent.events]
        rng.shuffle(cells)
        chances = [("v-rule", f1.p_cellrev, f1.p_anti)]
        chances += [("v-bind", f1.p_bindrev, f1.p_anti)] * len(latent.persons)
        if any(ask.subtype == "v-rule" for ask in recipe.asks):
            chances = chances[1:]
        # 사례를 보이는 사람의 직책이 고쳐지면 그 사례를 물을 수 없으므로 맨 나중에 고른다
        people = [*dict.fromkeys(actors), *targets]

        revisions: list[Revision] = []
        told: list[tuple[Ask, Revision]] = []
        for ask in self._asks(recipe, returns, chances):
            if ask.subtype == "v-rule":
                revision = family_f1.propose_cell_revision(
                    rng, latent, cells.pop(), after=revisions, p_anti=ask.p_anti
                )
            elif len(people) > 1:
                revision = family_f1.propose_bind_revision(
                    rng, latent, people.pop(), after=revisions, p_anti=ask.p_anti
                )
            else:
                continue
            revisions.append(revision)
            told.append((ask, revision))
        if recipe.again:
            slots = _planned(recipe, told).statement["slots"]
            again = family_f1.propose_cell_revision(
                rng, latent, (slots["role"], slots["verb"]), after=revisions, p_anti=f1.p_anti
            )
            revisions.append(again)
            told.append((Ask("v-rule", "far", 0), again))

        revised = [revision.statement["slots"] for revision in revisions]
        moved = {s.get("person") for s in revised}
        touched = {(s.get("role"), s.get("verb")) for s in revised}

        def steady(event: Mapping) -> bool:
            s = event["slots"]
            return s["person"] not in moved and (s["role"], s["verb"]) not in touched

        keys = self._keys(latent.facts, latent.events, told)
        early = {e["slots"]["person"] for e in latent.events if keys[e["stmt"]] <= _EARLY}
        bound = {}
        for fact in latent.facts:  # 앞에 둘 사례가 있는 사람은 소속도 앞에 둔다
            person, key = fact["slots"]["person"], keys[fact["stmt"]]
            bound[person] = min(key, _EARLY - 0.02) if person in early and key < _LATE else key
        flow = [
            (bound[f["slots"]["person"]], f, "news")
            for f in latent.facts
            if f["slots"]["person"] != late
        ]
        for event in latent.events:
            key = max(keys[event["stmt"]], bound[event["slots"]["person"]] + 0.001)
            flow.append((key, event, "news"))
            keys[event["stmt"]] = key
        shown = {_cell(event): keys[event["stmt"]] for event in latent.events}
        flow += [
            (shown[_cell(event)] + 0.1 + rng.random() / 2, event, "echo")
            for event in latent.restates
            if recipe.chance and steady(event)
        ]
        late_facts = [f for f in latent.facts if f["slots"]["person"] == late]
        echoes = [event for event in latent.events if steady(event)]
        echo = None
        if returns and echoes:
            slots = {**rng.choice(echoes)["slots"], "restate": True}
            echo = make_statement(f"{latent.context}-s0", "INST", latent.context, **slots)
        return self._visits(recipe, latent, flow, told, late_facts, echo, returns)

    # --- F2 -----------------------------------------------------------------------

    def _house(self, recipe: Recipe) -> ContextPlan:
        for _ in range(_TRIES):
            try:
                return self._try_house(recipe)
            except _Redraw as redraw:
                self.redrawn[str(redraw)] += 1
                self.names.rollback()
        raise PlanError(f"no house fits {recipe} in {_TRIES} draws: {dict(self.redrawn)}")

    def _try_house(self, recipe: Recipe) -> ContextPlan:
        rng, f2 = self.rng, self.params.f2
        latent = family_f2.sample_f2(
            rng, self.names, f"c{len(self.plans) + 1:02d}", others=self._others("F2"),
            params=dataclasses.replace(f2, p_rewire=0, p_ownrev=0, p_derived=0),
        )  # fmt: skip
        lines = family_f2.lines_of(latent)
        if recipe.asks and len(set(lines.badges().values())) < _COLORS_TO_REVISE:
            raise _Redraw("too few badges to choose among")
        head, *members = latent.persons
        heirs = [person for person in members if lines.own[person] is None]
        returns, has_late = self._returns(recipe)
        leaves = [person for person in heirs if not lines.below(person)]
        if has_late and not leaves:
            if recipe.late:
                raise _Redraw("no leaf to tell late")
            has_late = False
        late = rng.choice(leaves) if has_late else None

        # 파생 값을 보일 사람. 규칙의 증거가 꼭 있어야 하는 집에서는 모자라면 채운다
        shown = [p for p in members if p != late and rng.random() < f2.p_derived]
        pair, filled = [], 0
        if recipe.pair:
            pair = [person for person in shown if person in heirs][:RULE_EXAMPLES]
            spare = [person for person in heirs if person not in shown and person != late]
            filled = RULE_EXAMPLES - len(pair)
            if len(spare) < filled:
                raise _Redraw("too few members inherit a badge")
            chosen = rng.sample(spare, filled)
            pair, shown = pair + chosen, shown + chosen
        fixed = {link for person in pair for link in _chain(lines, person)}

        revisions: list[Revision] = []
        told: list[tuple[Ask, Revision]] = []
        owners = sum(color is not None for color in lines.own.values())
        chances = [("v-rewire", f2.p_rewire, f2.p_anti)]
        chances += [("v-own", f2.p_ownrev, f2.p_anti)] * owners
        planned = {ask.subtype for ask in recipe.asks}
        chances = [chance for chance in chances if chance[0] not in planned]
        for ask in self._asks(recipe, returns, chances):
            revision = self._revise_house(latent, revisions, ask, fixed, late, ask in recipe.asks)
            if revision is None:
                if ask in recipe.asks:
                    raise _Redraw(f"no {ask.subtype} changes a badge")
                self.redrawn[f"skipped {ask.subtype}"] += 1
                continue
            revisions.append(revision)
            told.append((ask, revision))
        if recipe.again:
            slots = _planned(recipe, told).statement["slots"]
            if slots["new_color"] is None:
                raise _Redraw("the first revision leaves nothing to revise again")
            again = family_f2.propose_own_revision(
                rng, latent, slots["person"], after=revisions, p_anti=f2.p_anti
            )
            revisions.append(again)
            told.append((Ask("v-own", "far", 0), again))

        now = family_f2.lines_of(latent, revisions)
        touched = {revision.statement["slots"]["person"] for revision in revisions}
        steady = [
            person
            for person in members
            if not touched.intersection(_chain(lines, person))
            and not touched.intersection(_chain(now, person))
        ]
        if recipe.chain and not [p for p in steady if p in heirs and p not in shown]:
            raise _Redraw("no member is left for a c-chain question")

        flow = self._house_flow(recipe, latent, lines, told, shown, pair, late)
        late_facts = [f for f in latent.facts if f["slots"]["person"] == late]
        echo = None
        echoes = [person for person in steady if person in shown]
        if returns and echoes:
            echo = family_f2.derived_statement(
                latent, f"{latent.context}-e0", rng.choice(echoes), rng.choice(vocab.SITES)
            )
        plan = self._visits(recipe, latent, flow, told, late_facts, echo, returns)
        plan.filled = filled
        return plan

    def _house_flow(self, recipe, latent, lines, told, shown, pair, late):
        """머리, 보고선, 자기 badge, 파생 값. 파생 값은 그것을 정하는 문장들 뒤에 온다.

        첫 집은 파생 값 두 건의 풀이, 그 두 건, 나머지의 순서다(열쇠가 음수인 것이 앞부분이다).
        """
        rng = self.rng
        keys = self._keys(latent.facts, (), told)
        opening = {link for person in pair for link in _chain(lines, person)}
        if recipe.opening:
            opening.add(latent.persons[0])
        flow, known = [], {}
        for number, fact in enumerate(latent.facts):
            person = fact["slots"]["person"]
            if person == late:
                continue
            key = keys[fact["stmt"]]
            if recipe.opening and person in opening:
                key = number / 100 - 3
            elif fact["kind"] == "HEAD":
                key = -1.0
            known[person] = max(known.get(person, key), key)
            flow.append((key, fact, "news"))
        for number, person in enumerate(shown, start=1):
            statement = family_f2.derived_statement(
                latent, f"{latent.context}-e{number}", person, rng.choice(vocab.SITES)
            )
            if recipe.opening and person in pair:
                key = -2 + pair.index(person) / 10
            else:
                key = max(known[link] for link in _chain(lines, person)) + 0.001
                key = max(key + rng.random() / 2, 0)
            flow.append((key, statement, "echo"))
        return flow

    def _revise_house(
        self, latent, after: Sequence[Revision], ask: Ask, fixed: Collection[str],
        late: str | None, planned: bool,
    ) -> Revision | None:  # fmt: skip
        """badge를 바꾸는 수정 하나. 없으면 None.

        규칙의 증거를 풀이하는 사람들(`fixed`)과 아직 나오지 않은 사람(`late`)의 자리는 고치지
        않고, 이미 바뀐 badge를 다시 바꾸지 않는다(두 번 고치는 것은 따로 계획한다).
        """
        rng = self.rng
        now = family_f2.lines_of(latent, after)
        first = family_f2.lines_of(latent).badges()
        changed = {person for person, badge in now.badges().items() if badge != first[person]}
        for person in rng.sample(latent.persons, len(latent.persons)):
            if person in fixed or person == late:
                continue
            if ask.subtype == "v-rewire":
                revision = family_f2.propose_rewire(
                    rng, latent, person, after=after, p_anti=ask.p_anti,
                    depth_max=self.params.f2.depth_max,
                )  # fmt: skip
            elif now.own[person] is None:
                continue
            else:
                revision = family_f2.propose_own_revision(
                    rng, latent, person, after=after, p_anti=ask.p_anti
                )
            if revision is None:
                continue
            new = family_f2.lines_of(latent, [*after, revision])
            moved = {p for p, badge in new.badges().items() if badge != now.badge(p)}
            if late is not None:
                if late in moved or revision.statement["slots"].get("new_superior") == late:
                    continue
            if not moved & changed and (moved or not planned):
                return revision
        return None

    # --- 두 family가 함께 쓰는 것 --------------------------------------------------------

    def _keys(self, facts, events, told) -> dict[str, float]:
        """첫 방문에서 문장의 자리를 정하는 0~1의 열쇠.

        수정은 첫 방문의 끝에서 말하므로, 고쳐질 값을 말한 문장의 자리가 수정 간격을 정한다:
        near로 고칠 값은 맨 뒤에, mid와 far로 고칠 값은 앞쪽에 둔다.
        """
        gaps = {}
        for ask, revision in told:
            s = revision.statement["slots"]
            gaps.setdefault((s.get("person"), s.get("role"), s.get("verb")), ask.gap)
        keys = {}
        for statement in (*facts, *events):
            s = statement["slots"]
            where = (None, s["role"], s["verb"]) if statement["kind"] == "INST" else None
            gap = gaps.get(where or (s["person"], None, None))
            if gap is None:
                keys[statement["stmt"]] = _EARLY + 0.8 * self.rng.random()
            else:
                edge = _LATE + 0.01 if gap == "near" else _EARLY
                keys[statement["stmt"]] = edge - self.rng.random() / 100
        return keys

    def _visits(self, recipe, latent, flow, told, late_facts, echo, returns) -> ContextPlan:
        """문장들을 첫 방문과 돌아오는 방문의 조각으로 나눈다."""
        first = self._chunk([(s, kind) for _, s, kind in sorted(flow, key=lambda row: row[0])])
        if recipe.chance:
            first = self._add_neutral(latent, first)
        near = [revision for ask, revision in told if ask.gap != "far"]
        first += _news(near)
        later = None
        far = [revision for ask, revision in told if ask.gap == "far"]
        if returns:
            later = [[fact] for fact in late_facts] + _news(far)
            if echo is not None and (not later or (recipe.chance and self.rng.random() < 0.5)):
                later.append([echo])
            if not later or (recipe.chance and self.rng.random() < self.params.p_neutral / 2):
                later.append([self._neutral(latent, 0, latent.persons)])
        return ContextPlan(
            recipe, latent, first, later, bool(far or late_facts),
            tuple(revision for _, revision in told),
        )  # fmt: skip

    def _chunk(self, flow: Sequence[tuple[dict, str]]) -> list[list[dict]]:
        """(문장, 갈래)의 열을 조각으로 나눈다. 갈래가 다른 문장은 한 조각에 담지 않는다."""
        pieces: list[list[dict]] = []
        size, last = 0, None
        for statement, kind in flow:
            if not pieces or kind != last or len(pieces[-1]) >= size:
                pieces.append([])
                size, last = self.rng.choices((1, 2, 3, 4), self.params.piece_sizes)[0], kind
            pieces[-1].append(statement)
        return pieces

    def _add_neutral(self, latent, pieces: list[list[dict]]) -> list[list[dict]]:
        """중립 문장을 조각에 붙이거나 따로 끼운다. 첫 조각 앞에는 두지 않는다."""
        rng, found, seen = self.rng, [], []
        alone = rng.randint(1, len(pieces)) if rng.random() < self.params.p_neutral else None
        for number, piece in enumerate(pieces, start=1):
            seen += [s["slots"]["person"] for s in piece]
            if len(piece) < 4 and rng.random() < self.params.p_attach:
                piece = [*piece, self._neutral(latent, 2 * number, seen)]
            found.append(piece)
            if number == alone:
                found.append([self._neutral(latent, 2 * number + 1, seen)])
        return found

    def _neutral(self, latent, number: int, known: Sequence[str]) -> dict:
        """중립 문장. 셋에 하나는 이미 나온 사람의 이름을 부른다."""
        person = self.rng.choice(known) if self.rng.random() < 1 / 3 else None
        return make_statement(
            f"{latent.context}-n{number}", "NEUTRAL", latent.context,
            place=latent.place, person=person,
        )  # fmt: skip


_EARLY, _LATE = 0.1, 2.0  # 첫 방문의 앞에 둘 문장과 맨 뒤에 둘 문장의 열쇠


class _Redraw(LatentError):
    """이 집은 계획에 맞지 않는다. 다시 뽑는다."""


def _planned(recipe: Recipe, told: Sequence[tuple[Ask, Revision]]) -> Revision:
    return next(revision for ask, revision in told if ask in recipe.asks)


def _cell(event: Mapping) -> tuple[str, str]:
    return event["slots"]["role"], event["slots"]["verb"]


def _chain(lines: family_f2.Lines, person: str) -> list[str]:
    """badge를 정하는 사람들: 그 사람부터 자기 badge가 있는 사람까지."""
    chain = [person]
    while lines.own[chain[-1]] is None:
        chain.append(lines.superior[chain[-1]])
    return chain


def _news(revisions: Sequence[Revision]) -> list[list[dict]]:
    """수정마다 한 조각, 그 뒤에 재언급마다 한 조각."""
    return [[revision.statement] for revision in revisions] + [
        [revision.anti] for revision in revisions if revision.anti is not None
    ]

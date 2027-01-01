"""답을 말하지 않는 전제와, 꼴로는 드러나지 않는 되묻기: 손 재료와 세계의 문장으로 확인한다.

손 재료 둘(Sarn 집, Vell과 Ormic 두 장소)의 정답과 근거는 문장을 읽고 손으로 셌다. 같은 재료를
생성기의 `Reader`와 감사의 `Finder`에 따로 준다.

세계는 시험용 tokenizer로 만든 dev 둘, train 하나, sealed 하나(시험용 봉인)다. 세계의 점검은 적힌
문장과 문항, 문항의 바탕만 읽는다. 생성기가 만든 상태(`WorldState`)와 기록(`trace`)은 쓰지 않고 여기의
작은 셈(`Lines`)으로 센다. `READINGS`는 폴더 하나를 받아 어긋난 것의 목록을 돌려주는 함수들이다.
"""

from __future__ import annotations

import random
from collections import Counter
from collections.abc import Iterable, Mapping
from types import SimpleNamespace

import pytest

from fcl.bench.audit import report
from fcl.bench.audit.__main__ import audit_world
from fcl.bench.audit.grounds import Finder, NoGround
from fcl.bench.audit.load import Stream
from fcl.bench.data import writer
from fcl.bench.data.assemble import Candidates, _Builder, build_world
from fcl.bench.data.banks import form_key
from fcl.bench.data.basis import ItemBasis
from fcl.bench.data.cuts import Axis, Cut, Query, Reader, Refused
from fcl.bench.data.family_f1 import F1Params
from fcl.bench.data.latent import make_statement
from fcl.bench.data.names import edit_distance
from fcl.bench.data.planner import (
    UNKNOWN_SHARES,
    ItemSlot,
    PlanError,
    Planner,
    Recipe,
    WorldParams,
    check_plan,
    plan_items,
    share_row,
)
from fcl.bench.data.replay import lures, question_forms
from fcl.bench.data.splits import first_seeds, load_split, sealed_seed
from fcl.contracts import files, vocab
from fcl.contracts.seal import verify_seal
from tests.p0.test_world_generate import (  # noqa: F401  (fixture를 함께 쓴다)
    _SHARED,
    Folder,
    _write_seal,
    counter,
    write_folder,
    worlds,
)

NOT_STATED = vocab.HOLD_ANSWER
TIERS = ("in", "near", "over2")


# --- 손 재료 ----------------------------------------------------------------------------


def edge(person: str, superior: str, own_color: str | None = None, place: str = "Sarn"):
    slots = {"place": place, "person": person, "superior": superior, "own_color": own_color}
    return "EDGE", slots


def worn(person: str, color: str):
    return "DERIVED", {"place": "Sarn", "person": person, "color": color, "site": "gate"}


def named(place: str, person: str):
    return "NEUTRAL", {"place": place, "person": person}


def bound(place: str, person: str, role: str):
    return "BIND", {"place": place, "person": person, "role": role}


def case(place: str, person: str, role: str, verb: str, thing: str, outcome: str):
    slots = {"place": place, "person": person, "role": role, "verb": verb, "thing": thing}
    return "INST", slots | {"outcome": outcome, "restate": False}


# S1~S5가 상속 규칙을 드러낸다: Sunel과 Pelun은 자기 badge가 없는데 Dexil의 ochre를 단다.
SARN = (
    ("HEAD", {"place": "Sarn", "person": "Dexil", "color": "ochre"}),  # S1
    edge("Sunel", "Dexil"),  # S2
    edge("Pelun", "Sunel"),  # S3
    worn("Sunel", "ochre"),  # S4
    worn("Pelun", "ochre"),  # S5
    edge("Mirru", "Dexil"),  # S6
    ("OWN", {"place": "Sarn", "person": "Mirru", "color": "violet"}),  # S7
    edge("Torvi", "Mirru"),  # S8
    edge("Kesan", "Vorrel"),  # S9: Vorrel의 윗사람과 badge는 아무도 말하지 않는다
    named("Sarn", "Vorrel"),  # S10
)
RULE = ("S1", "S2", "S3", "S4", "S5")
# Vell의 keeper가 blenk하면 glowed다. Ormic에서는 keeper의 blenk와 courier의 tarn이 드러나지 않았다.
VISIT = named("Ormic", "Torvane")
HALLS = (
    bound("Vell", "Torvane", "keeper"),  # S1
    bound("Vell", "Quillon", "keeper"),  # S2
    case("Vell", "Quillon", "keeper", "blenk", "drell", "glowed"),  # S3
    bound("Ormic", "Wenlo", "courier"),  # S4
    case("Ormic", "Wenlo", "courier", "blenk", "sorrit", "froze"),  # S5
    case("Ormic", "Haldo", "keeper", "tarn", "sorrit", "rang"),  # S6
    VISIT,  # S7
)


def written(statements) -> dict[str, dict]:
    """{문장 id: 레코드}. id는 순서대로 S1, S2…이고 장소마다 context가 하나다."""
    contexts: dict[str, str] = {}
    told = {}
    for number, (kind, slots) in enumerate(statements, start=1):
        context = contexts.setdefault(slots["place"], f"c{len(contexts) + 1}")
        told[f"S{number}"] = make_statement(f"S{number}", kind, context, **slots) | {"day": number}
    return told


def reader(*statements) -> Reader:
    """문장마다 한 조각인 작은 세계. 칸 셋이 모두 끝까지다."""
    told = written(statements)
    cuts = dict.fromkeys(vocab.TIERS, Cut(len(told), 10, 20))
    pieces = [[stmt] for stmt in told]
    return Reader(
        {key: Axis(key, pieces, told, cuts, [1] * len(told)) for key in vocab.RENDERINGS}
    )


def asked(subtype: str, domain: str, **slots: str) -> Query:
    new = tuple(slot for slot in ("person", "thing") if slots.get(slot) in ("Jaxen", "Mirra"))
    return Query(subtype, slots, domain, new=new)


def under(superior: str, subtype: str, person: str = "Jaxen") -> Query:
    return asked(subtype, "color", person=person, superior=superior)


def solved(statements, query: Query):
    """생성기가 푼 것. 물을 수 없으면 그 이유의 글이다."""
    try:
        return reader(*statements).check(query)
    except Refused as refused:
        return str(refused)


def refound(statements, query: Query):
    """감사가 같은 재료에서 따로 찾은 바탕. 바탕이 없으면 그 이유의 글이다."""
    told = written(statements)
    stream = Stream("obs", (), (), {}, told, {})
    basis = ItemBasis("0" * 12, query.subtype, query.slots, query.value_domain, {})
    try:
        return Finder(SimpleNamespace(streams={"obs": stream})).find("obs", None, basis)
    except NoGround as lost:
        return f"no ground: {lost}"


@pytest.mark.parametrize(
    ("superior", "subtype", "gold", "own"),
    [
        # Torvi에게 자기 badge가 없으므로 Mirru의 violet(S7)을 S8로 물려받는다
        ("Torvi", "t-premise", "violet", ("S7", "S8")),
        # Mirru는 Dexil 아래에 있지만 자기 badge가 violet이다
        ("Mirru", "t-override", "violet", ("S7",)),
    ],
)
def test_a_premise_is_answered_by_the_badge_of_its_superior(superior, subtype, gold, own):
    query = under(superior, subtype)
    found = solved(SARN, query)
    assert not isinstance(found, str), found
    assert (found.gold, found.own, found.hops) == (gold, own, len(own))
    assert set(found.evidence["obs"]) == {*RULE, *own}
    again = refound(SARN, query)
    assert (again.value, set(again.evidence)) == (gold, {*RULE, *own})
    assert set(again.needs) == set(found.needs["obs"])


def test_the_first_wrong_answer_is_the_badge_above_the_superior():
    """Mirru 아래: Mirru의 윗사람 Dexil의 ochre가 맨 앞의 오답이다."""
    wrong = under("Mirru", "t-override").on(lures, reader(*SARN).obs.final)
    assert next(iter(wrong)) == "ochre"
    assert "violet" not in wrong


def test_a_premise_under_a_person_whose_badge_is_shown_is_not_asked():
    """Sunel의 badge는 S4가 바로 말한다. 보고선을 따라가지 않아도 답이 보인다."""
    assert solved(SARN, under("Sunel", "t-premise")) == "badge-shown"
    assert solved(SARN, under("Pelun", "t-premise")) == "badge-shown"


@pytest.mark.parametrize("superior", ["Vorrel", "Kesan"])
def test_a_premise_under_a_broken_line_is_not_stated(superior):
    """Vorrel의 윗사람도 badge도 말한 문장이 없다. Kesan은 Vorrel 아래라 마찬가지다."""
    first = {"Vorrel": ("S9",), "Kesan": ("S9",)}[superior]
    for subtype, person, near, needs in (
        ("u1-far", "Jaxen", None, first),
        # Mirra는 Mirru와 한 글자 다르다. Mirru의 badge는 S7이 말한다
        ("u1-near", "Mirra", ("entity", "Mirru", "violet"), (*first, "S7")),
    ):
        query = under(superior, subtype, person)
        found = solved(SARN, query)
        assert not isinstance(found, str), found
        assert (found.gold, found.evidence["obs"], found.hops) == (NOT_STATED, (), 0)
        nearest = found.nearest and (
            found.nearest.kind, found.nearest.name, found.nearest.current_value
        )
        assert nearest == near
        # 가까운 사람 Mirru의 이름은 S6에 처음 나온다. 질문이 부르는 이름은 아니라 needs에 없다
        assert set(found.needs["obs"]) == set(needs)
        again = refound(SARN, query)
        assert (again.value, again.evidence) == (NOT_STATED, ())
        assert (again.near and (again.near.kind, again.near.name, again.near.ground.value)) == near
        assert set(again.needs) == set(needs)
    # 답할 수 있는 전제로는 물을 수 없다
    assert solved(SARN, under(superior, "t-premise")) == "not-stated"
    assert "nothing says the badge" in refound(SARN, under(superior, "t-premise"))


def test_the_audit_refuses_an_ask_back_whose_answer_is_told():
    """Torvi, Mirru, Sunel의 badge는 문장들이 정한다. 그 아래의 새 사람은 되묻기가 아니다."""
    for superior in ("Torvi", "Mirru", "Sunel"):
        told = f"no ground: the badge of {superior} is told"
        assert refound(SARN, under(superior, "u1-far")) == told
        assert refound(SARN, under(superior, "u1-near", "Mirra")) == told
        assert solved(SARN, under(superior, "u1-far")) == "stated"


@pytest.mark.parametrize("person", ["Vorrel", "Kesan"])
def test_the_badge_of_a_broken_line_is_not_stated(person):
    query = asked("u3", "color", person=person)
    found, again = solved(SARN, query), refound(SARN, query)
    assert not isinstance(found, str), found
    assert (found.gold, found.nearest, found.evidence["obs"]) == (NOT_STATED, None, ())
    assert (again.value, again.near, again.evidence) == (NOT_STATED, None, ())
    assert found.needs["obs"] == again.needs == ("S9",)


def test_the_superior_above_a_broken_line_is_not_stated():
    """Kesan의 윗사람은 S9가 말한다. Vorrel의 윗사람은 아무도 말하지 않는다."""
    query = asked("u3", "person", person="Vorrel")
    found, again = solved(SARN, query), refound(SARN, query)
    assert not isinstance(found, str), found
    assert (found.gold, found.nearest) == (NOT_STATED, None)
    assert (again.value, again.near) == (NOT_STATED, None)
    stated = asked("u3", "person", person="Kesan")
    assert solved(SARN, stated) == "stated"
    assert refound(SARN, stated) == "no ground: the superior of Kesan is told"


U2_ROLE = asked("u2", "role", place="Ormic", person="Torvane")
U2_CASE = asked("u2", "outcome", place="Ormic", person="Torvane", verb="blenk", thing="sorrit")


@pytest.mark.parametrize(
    ("query", "value", "needs"),
    [
        # 이름이 처음 나온 S1과 S4, 들른 S7. 직책은 S1이 말한다
        (U2_ROLE, "keeper", {"S1", "S4", "S7"}),
        # 사물 sorrit은 S5에 처음 나온다. Vell의 keeper가 blenk한 결과는 S3이 말한다
        (U2_CASE, "glowed", {"S1", "S3", "S4", "S5", "S7"}),
    ],
)
def test_a_visitor_has_no_role_at_the_place(query, value, needs):
    found, again = solved(HALLS, query), refound(HALLS, query)
    assert not isinstance(found, str), found
    near = found.nearest
    assert (found.gold, near.kind, near.name, near.current_value) == (
        NOT_STATED, "context", "Vell", value,
    )  # fmt: skip
    assert (again.value, again.near.kind, again.near.name) == (NOT_STATED, "context", "Vell")
    assert again.near.ground.value == value
    assert set(found.needs["obs"]) == set(again.needs) == needs


@pytest.mark.parametrize("query", [U2_ROLE, U2_CASE])
def test_a_person_who_never_came_is_not_asked_there(query):
    without = HALLS[:-1]
    assert solved(without, query) == "never-together"
    assert refound(without, query) == "no ground: Ormic never names Torvane"


def test_a_hole_is_asked_when_another_place_tells_the_same_cell():
    """keeper의 blenk는 Vell이 말한다. courier의 tarn은 어느 장소도 말하지 않는다."""
    hole = asked("u3", "outcome", place="Ormic", person="Haldo", verb="blenk", thing="sorrit")
    found, again = solved(HALLS, hole), refound(HALLS, hole)
    assert not isinstance(found, str), found
    near = found.nearest
    assert (found.gold, near.kind, near.name, near.current_value) == (
        NOT_STATED, "cell", "Vell", "glowed",
    )  # fmt: skip
    assert (again.value, again.near.kind, again.near.name) == (NOT_STATED, "cell", "Vell")
    assert again.near.ground.value == "glowed"
    nowhere = asked("u3", "outcome", place="Ormic", person="Wenlo", verb="tarn", thing="sorrit")
    assert solved(HALLS, nowhere) == "no-nearest"
    assert "no other place tells" in refound(HALLS, nowhere)
    told = asked("u3", "outcome", place="Ormic", person="Haldo", verb="tarn", thing="sorrit")
    assert "is told" in refound(HALLS, told)


# --- 질문 고르기의 손 재료 ----------------------------------------------------------------


def _rewire(person: str, old: str, new: str):
    slots = {"place": "Sarn", "person": person, "old_superior": old, "new_superior": new}
    return "REV-EDGE", slots


def _rewire_candidates(*statements) -> list[str]:
    found = Candidates(reader(*statements), "dev", random.Random(0)).of("v-rewire")
    return [query.slots["person"] for query in found]


def test_a_rewired_line_is_asked_of_the_people_below_it():
    """Sunel이 Dexil(ochre)에게서 Mirru(violet)에게로 옮겼다. Pelun의 보고선은 그대로인데 badge가 따라
    바뀌었다. 옮긴 Sunel의 답은 옮긴 문장이 바로 말하는 윗사람의 색이다.
    """
    assert _rewire_candidates(*SARN, _rewire("Sunel", "Dexil", "Mirru")) == ["Pelun"]


def test_a_rewiring_that_changes_no_badge_is_not_asked():
    """Dexil의 색이 먼저 violet으로 고쳐져 Pelun은 이미 violet이다. 그 뒤 Sunel이 violet인 Mirru에게
    옮겨도 Pelun의 badge는 그대로다: 바꾼 것은 색의 수정이지 재배선이 아니다.
    """
    slots = {"place": "Sarn", "person": "Dexil", "old_color": "ochre", "new_color": "violet"}
    recolored = (*SARN, ("REV-OWN", slots))
    assert _rewire_candidates(*recolored, _rewire("Sunel", "Dexil", "Mirru")) == []


def test_a_badge_is_not_asked_of_a_person_whose_line_was_revised_too():
    """Noma는 Dexil 아래이면서 자기 badge가 있다. 색만 고쳐지면 묻고, 보고선까지 고쳐지면 묻지 않는다:
    보고선을 고친 문장이 답의 근거에 들지 않는다."""
    slots = {"place": "Sarn", "person": "Noma", "old_color": "teal", "new_color": "amber"}
    recolored = (*SARN, edge("Noma", "Dexil", "teal"), ("REV-OWN", slots))

    def asked_of(*statements) -> list[str]:
        found = Candidates(reader(*statements), "dev", random.Random(0)).of("v-own")
        return [query.slots["person"] for query in found]

    assert asked_of(*recolored) == ["Noma"]
    assert asked_of(*recolored, _rewire("Noma", "Dexil", "Mirru")) == []


def test_the_first_house_is_never_planned_for_a_rewiring(counter):  # noqa: F811
    seeds = first_seeds("dev", 20)
    for seed in seeds:
        rng = random.Random(seed)
        provider = load_split("dev").name_provider(seed, counter)
        planner = Planner(WorldParams(), plan_items("dev", rng), provider, rng)
        first = planner.next(0)
        assert first.recipe.opening
        assert not [r for r in first.revisions if r.statement["kind"] == "REV-EDGE"]


def test_the_same_question_is_not_asked_twice(monkeypatch):
    """한 자리를 거듭 고르면 앞에서 쓴 질의(꼴과 slot)는 다시 나오지 않고, 다 쓰면 끝난다."""
    builder = object.__new__(_Builder)
    builder.reader = reader(*SARN)
    builder.candidates = Candidates(builder.reader, "dev", random.Random(0))
    builder._asked, builder._checked = set(), {}
    for name in ("_used", "_contexts", "_bins", "_golds", "obs_words", "dropped"):
        setattr(builder, name, Counter())
    monkeypatch.setattr(builder, "_options", lambda checked, rng: ((), False), raising=False)
    monkeypatch.setattr(builder, "_tilt", lambda checked: 0.0, raising=False)
    slot, asked_, rng = ItemSlot(0, "recall", "F2", "r-edge"), [], random.Random(0)
    # 보고선을 말한 여섯과 자기 badge가 있는 둘(Dexil, Mirru)
    people = {("person", name) for name in ("Sunel", "Pelun", "Mirru", "Torvi", "Kesan")}
    people |= {("color", name) for name in ("Dexil", "Mirru")}
    for _ in range(len(people) + 1):
        try:
            checked, _ = builder._choose(slot, rng)
        except PlanError:
            break
        asked_.append((checked.query.value_domain, checked.query.slots["person"]))
    assert len(asked_) == len(set(asked_))
    assert set(asked_) == people


@pytest.mark.parametrize(("draw", "near"), [(0.25, True), (0.75, False)], ids=["near", "far"])
def test_answerable_premises_offer_the_drawn_name_kind(draw, near, monkeypatch):
    builder = object.__new__(_Builder)
    candidate = reader(*SARN).check(under("Torvi", "t-premise"))
    offered = []

    def named(slot, query, rng, want_near):
        offered.append(want_near)
        return candidate

    builder._asked = set()
    builder.dropped = Counter()
    monkeypatch.setattr(builder, "_pool", lambda subtype, band: [candidate])
    monkeypatch.setattr(builder, "_cost", lambda slot, checked: 0)
    monkeypatch.setattr(builder, "_named", named)
    monkeypatch.setattr(builder, "_options", lambda checked, rng: ((), False))
    monkeypatch.setattr(builder, "_remember", lambda checked: None)
    slot = ItemSlot(0, "transfer", "F2", "t-premise")
    builder._choose(slot, SimpleNamespace(random=lambda: draw))

    assert offered == [near]


def test_premise_near_bases_exclude_the_superior():
    builder = object.__new__(_Builder)
    builder.reader = reader(*SARN)
    assert "Sunel" in builder._near_bases(0, "Dexil", random.Random(0))

    bases = builder._near_bases(0, "Sunel", random.Random(0))
    assert "Dexil" in bases
    assert "Sunel" not in bases


# --- 문장을 옮기는 규칙 --------------------------------------------------------------------


def _planner() -> Planner:
    """옮길 수 있으면 꼭 옮기는 계획기(`_beside_*`만 쓴다)."""
    planner = object.__new__(Planner)
    planner.rng = SimpleNamespace(
        random=lambda: 0.0,
        choices=lambda seq, weights: [seq[0]],
        sample=lambda seq, k: list(seq)[:k],
    )
    return planner


def _pieces(*pieces) -> list[list[dict]]:
    """조각마다의 (종류, slot)에 순서대로 id를 붙인다."""
    told = iter(written([statement for piece in pieces for statement in piece]).values())
    return [[next(told) for _ in piece] for piece in pieces]


def _order(pieces) -> list[list[str]]:
    return [[statement["stmt"] for statement in piece] for piece in pieces]


def test_a_line_does_not_move_past_a_badge_that_rests_on_it():
    """Mirru의 보고선(S1)은 Mirru의 자기 색도 말한다. 그 색에 기댄 파생 값(S2)이 사이에 있으면 윗사람
    Torvi의 색을 말하는 조각(S3)으로 옮기지 않는다. 파생 값이 없으면 옮긴다.
    """
    line, above = edge("Mirru", "Torvi", "violet"), edge("Torvi", "Dexil", "teal")
    rests = _planner()._beside_above(_pieces([line], [worn("Mirru", "violet")], [above]))
    assert early_badges(statement for piece in rests for statement in piece) == []
    assert _order(rests) == [["S1"], ["S2"], ["S3"]]
    free = _planner()._beside_above(_pieces([line], [above]))
    assert _order(free) == [["S2", "S1"]]


def test_a_case_does_not_move_past_its_own_restatement():
    """구멍 칸(keeper, tarn)의 직책과 동사를 말하는 두 사례를 한 조각에 둔다. 앞의 사례를 다시 말하는
    문장이 사이에 있으면 그대로 둔다.
    """
    first = case("Ormic", "Haldo", "keeper", "blenk", "drell", "glowed")
    again = "INST", first[1] | {"restate": True}
    other = case("Ormic", "Wenlo", "courier", "tarn", "sorrit", "rang")
    hole = ("keeper", "tarn")
    kept = _planner()._beside_hole(_pieces([first], [again], [other]), hole)
    # 다시 말한 문장도 그 직책을 말하므로, 앞의 사례는 두고 그 문장을 옮긴다
    assert _order(kept) == [["S1"], ["S3", "S2"]]
    moved = _planner()._beside_hole(_pieces([first], [other]), hole)
    assert _order(moved) == [["S2", "S1"]]


def test_a_broken_line_is_told_by_two_statements(counter):  # noqa: F811
    """끊긴 보고선의 두 사람을 부르는 문장은 보고선 하나와 중립 문장(0개 이상)뿐이다."""
    neutral_counts = []
    for seed in first_seeds("dev", 10):
        rng = random.Random(seed)
        provider = load_split("dev").name_provider(seed, counter)
        planner = Planner(WorldParams(), plan_items("dev", rng), provider, rng)
        plan = planner._house(Recipe("F2", gap=True))
        told = [s for piece in (*plan.first, *(plan.later or ())) for s in piece]
        ((person, above),) = broken_lines(told)
        assert about(told, person, above) == []
        counts = Counter(s["kind"] for s in told if {person, above} & _named(s))
        assert counts["EDGE"] == 1
        assert set(counts) <= {"EDGE", "NEUTRAL"}
        neutral_counts.append(counts["NEUTRAL"])
    assert len(set(neutral_counts)) > 1


def test_broken_line_draws_neutral_mentions_per_person(counter):  # noqa: F811
    """끊긴 보고선의 두 사람마다 별도의 중립 문장 횟수를 뽑는다(0회와 2회 대조)."""
    seed = first_seeds("dev", 1)[0]
    rng = random.Random(seed)
    provider = load_split("dev").name_provider(seed, counter)
    planner = Planner(WorldParams(), plan_items("dev", rng), provider, rng)
    plan = planner._house(Recipe("F2", gap=False))
    from fcl.bench.data import family_f2

    lines = family_f2.lines_of(plan.latent)
    draws = iter(([0], [2]))
    real_choices = planner.rng.choices

    def fixed_choices(population, weights=None, *, cum_weights=None, k=1):
        return next(draws)

    planner.rng = SimpleNamespace(
        choice=planner.rng.choice, choices=fixed_choices, random=planner.rng.random
    )
    updated, broken = planner._broken_line(plan.latent, lines, None)
    above, person = updated.persons[-2:]
    edges = [s for s in broken if s["kind"] == "EDGE"]
    neutrals = [s for s in broken if s["kind"] == "NEUTRAL"]
    assert len(edges) == 1
    assert Counter(s["slots"]["person"] for s in neutrals) == {person: 2}
    assert above not in {s["slots"]["person"] for s in neutrals}
    assert real_choices is not None


def test_settle_places_waiting_guest_and_returns_replaced_name(counter):  # noqa: F811
    """먼저 들른 대기자 이름을 뒤 F1 장소의 비-행위자 자리에 정착시키고 원래 이름은 반환한다."""
    seed = first_seeds("dev", 1)[0]
    rng = random.Random(seed)
    provider = load_split("dev").name_provider(seed, counter)
    planner = Planner(WorldParams(), plan_items("dev", rng), provider, rng)
    from fcl.bench.data import family_f1

    waiting = planner.names.person()
    planner._coming.append(waiting)
    latent = family_f1.sample_f1(rng, planner.names, planner.verbs, "c01", others=(), hole=False)
    before = set(latent.persons)
    updated, settled = planner._settle(latent)
    assert settled == waiting
    assert waiting in updated.persons
    assert waiting not in planner._coming
    (replaced,) = before - set(updated.persons)
    assert planner.names.person() == replaced


def test_u3_skips_person_whose_role_was_revised():
    """직책이 수정되어 해당 직책이 된 사람은 구멍 칸의 u3 결과 문항 후보에서 뺀다."""
    from fcl.bench.data import assemble, replay

    state = replay.WorldState()
    statements = written([
        ("BIND", {"place": "Vell", "person": "Haldo", "role": "keeper"}),
        ("BIND", {"place": "Vell", "person": "Wenlo", "role": "courier"}),
        ("BIND", {"place": "Vell", "person": "Torvi", "role": "courier"}),
        ("INST", {"place": "Vell", "person": "Haldo", "role": "keeper", "verb": "blenk",
                  "thing": "drell", "outcome": "glowed", "restate": False}),
        ("INST", {"place": "Vell", "person": "Wenlo", "role": "courier", "verb": "tarn",
                  "thing": "sorrit", "outcome": "rang", "restate": False}),
        ("REV-BIND", {"place": "Vell", "person": "Torvi", "old_role": "courier",
                      "new_role": "keeper", "mode": "explicit"}),
    ])
    for statement in statements.values():
        state.apply(statement)
    axis = SimpleNamespace(final=state, statements=statements)
    candidates = assemble.Candidates(SimpleNamespace(obs=axis), "dev", random.Random(0))
    asked = [
        q.slots["person"]
        for q in candidates._u3()
        if q.value_domain == "outcome" and q.slots.get("verb") == "tarn" and q.slots.get("person")
    ]
    assert "Haldo" in asked
    assert "Torvi" not in asked


# --- 문장에서 세는 것 --------------------------------------------------------------------


class Lines:
    """문장을 차례로 읽으며 적는 보고선과 자기 badge. 자리마다 (값, 그 값을 말한 문장)이다."""

    def __init__(self):
        self.above: dict[str, tuple[str | None, str]] = {}
        self.own: dict[str, tuple[str | None, str]] = {}

    def read(self, statement: Mapping) -> None:
        kind, s, stmt = statement["kind"], statement["slots"], statement["stmt"]
        if kind == "HEAD":
            self.above.setdefault(s["person"], (None, stmt))
            self.own.setdefault(s["person"], (s["color"], stmt))
        elif kind == "OWN":
            self.own.setdefault(s["person"], (s["color"], stmt))
        elif kind == "EDGE":
            self.above.setdefault(s["person"], (s["superior"], stmt))
            if s["own_color"] is not None:
                self.own.setdefault(s["person"], (s["own_color"], stmt))
        elif kind == "REV-EDGE":
            self.above[s["person"]] = s["new_superior"], stmt
        elif kind == "REV-OWN":
            self.own[s["person"]] = s["new_color"], stmt

    def badge(self, person: str) -> tuple[str | None, set[str]]:
        """(지금 badge, 그것을 정하는 문장들). 정해지지 않으면 (None, 빈 집합)."""
        used: set[str] = set()
        for _ in range(100):
            color, stmt = self.own.get(person, (None, None))
            used |= {stmt} - {None}
            if color is not None:
                return color, used
            above, stmt = self.above.get(person, (None, None))
            if above is None:
                return None, set()
            used.add(stmt)
            person = above
        raise AssertionError(f"a loop at {person}")


def _named(statement: Mapping) -> set[str]:
    return {value for value in statement["slots"].values() if isinstance(value, str)}


def broken_lines(told: Iterable[Mapping]) -> list[tuple[str, str]]:
    """일부러 끊은 보고선 (사람, 윗사람)의 열. 문장 id의 꼴(`…-g1`)로 찾는다."""
    return [
        (s["slots"]["person"], s["slots"]["superior"])
        for s in told
        if s["kind"] == "EDGE" and s["stmt"].endswith("-g1")
    ]


def about(told: Iterable[Mapping], person: str, above: str) -> list[str]:
    """두 사람의 badge나 above의 윗사람을 말하는 문장. 끊긴 보고선에는 하나도 없어야 한다.

    두 사람 가운데 하나가 주어인 문장 가운데, 둘 사이의 보고선만 말하는 것과 중립 문장이 아닌 것이다.
    수정과 파생 값, 옛 값을 다시 말하는 문장도 든다. 새 윗사람이나 다른 사람의 윗사람으로 부르는 것도 센다.
    """
    found = []
    for s in told:
        slots = s["slots"]
        if s["kind"] == "NEUTRAL" or not {person, above} & _named(s):
            continue
        line = s["kind"] == "EDGE" and (slots["person"], slots["superior"]) == (person, above)
        if not line or slots["own_color"] is not None:
            found.append(s["stmt"])
    return found


def early_badges(told: Iterable[Mapping]) -> list[str]:
    """그 자리까지의 문장으로는 정해지지 않거나 다른 색을 말하는 파생 값."""
    lines, found = Lines(), []
    for statement in told:
        if statement["kind"] == "DERIVED":
            slots = statement["slots"]
            if lines.badge(slots["person"])[0] != slots["color"]:
                found.append(statement["stmt"])
        lines.read(statement)
    return found


def told_in(folder: Folder, rendering: str = "obs", tier: str = "over2") -> list[dict]:
    """칸까지의 문장(처음 나온 순서)."""
    count = folder.cuts[rendering][tier]["pieces"]
    stmts = (stmt for label in folder.labels[rendering][:count] for stmt in label["stmts"])
    return [folder.statements[stmt] for stmt in dict.fromkeys(stmts)]


def _slots(folder: Folder, item) -> dict:
    return dict(folder.basis[item.item_id].slots)


def read_broken_lines(folder: Folder) -> list[str]:
    """band마다 하나 이상이고, 두 사람은 답할 수 있는 문항에 그 보고선을 묻는 r-edge로만 나온다."""
    found, bands = [], set()
    for rendering in vocab.RENDERINGS:
        told = told_in(folder, rendering)
        for person, above in broken_lines(told):
            found += [f"{rendering} {stmt} tells {person} or {above}"
                      for stmt in about(told, person, above)]  # fmt: skip
    seen: set[str] = set()
    for band, tier in enumerate(TIERS):
        now = {person for person, _ in broken_lines(told_in(folder, "obs", tier))}
        if now - seen:
            bands.add(band)
        seen |= now
    if bands != {0, 1, 2}:
        found.append(f"broken lines only in bands {sorted(bands)}")
    for person, above in broken_lines(told_in(folder)):
        lines = {
            stmt for stmt, s in folder.statements.items()
            if s["kind"] in ("EDGE", "NEUTRAL") and {person, above} & _named(s)
        }  # fmt: skip
        for item in folder.items:
            slots = _slots(folder, item)
            used = {person, above} & {*slots.values(), item.gold} or lines & {*item.evidence_stmts}
            if not item.answerable or not used:
                continue
            if (item.subtype, slots, item.gold) != ("r-edge", {"person": person}, above):
                found.append(f"{item.item_id} {item.subtype} uses {person} or {above}")
    return found


def read_order(folder: Folder) -> list[str]:
    """관측에서, 파생 값은 그것을 정하는 보고선과 색, 수정의 뒤에 있다."""
    return early_badges(told_in(folder))


def guests(told: Iterable[Mapping]) -> dict[str, list[str]]:
    """장소마다 들르기만 한 사람: 그 장소의 중립 문장이 부르는데 그 장소에는 직책이 없는 사람.

    제 장소의 소속을 돌아오는 방문에서야 말하는 사람도 들를 수 있다. 투입이 그 앞에서 잘리면 어느
    장소의 사람인지 끝까지 나오지 않는다.
    """
    told = list(told)
    here = {(s["slots"]["place"], s["slots"]["person"]) for s in told if s["kind"] in _ROLES}
    found: dict[str, list[str]] = {place: [] for place, _ in here}
    for s in told:
        person, place = s["slots"].get("person"), s["slots"].get("place")
        if s["kind"] == "NEUTRAL" and place in found and person and (place, person) not in here:
            found[place].append(person)
    return found


_ROLES = ("BIND", "INST")


def read_guests(folder: Folder) -> list[str]:
    """장소마다 손님은 많아야 하나다. 손님이 없는 장소는 고를 사람이 없었거나 끝에서 잘린 것뿐이다."""
    told, found = told_in(folder), []
    people: dict[str, set[str]] = {}
    first: dict[str, int] = {}  # 장소 → 처음 나온 자리
    for number, s in enumerate(told):
        if s["kind"] in _ROLES:
            people.setdefault(s["slots"]["place"], set()).add(s["slots"]["person"])
        if s["slots"].get("place"):
            first.setdefault(s["slots"]["place"], number)
    busy = {s["slots"]["person"] for s in told if s["kind"] in ("INST", "REV-BIND")}
    order = sorted(people, key=first.__getitem__)

    def far(person: str, place: str) -> bool:
        return all(edit_distance(person, other) > 2 for other in people[place])

    for place, visitors in guests(told).items():
        if len(visitors) > 1:
            found.append(f"{place} has {len(visitors)} guests")
        for person in visitors:
            if person in busy:
                found.append(f"{person} at {place} has a case or a revision at home")
            if not far(person, place):
                found.append(f"{person} is near a person of {place}")
        if visitors or place == order[-1]:
            continue
        free = {
            s["slots"]["person"] for s in told[: first[place]]
            if s["kind"] == "BIND" and s["slots"]["person"] not in busy
        }  # fmt: skip
        if left := sorted(person for person in free if far(person, place)):
            found.append(f"{place} has no guest, though {left} could come")
    return found


def read_visits(folder: Folder) -> list[str]:
    """u2가 부르는 사람마다 그 장소에 들렀다는 문장이 문항의 가장 작은 칸 안에 있다."""
    found = []
    for item in folder.items:
        if item.subtype != "u2":
            continue
        slots = _slots(folder, item)
        for rendering in vocab.RENDERINGS:
            tier = next(t for t in TIERS if f"{rendering}/{t}" in item.valid_cells)
            visits = [
                s for s in told_in(folder, rendering, tier)
                if s["kind"] == "NEUTRAL"
                and (s["slots"]["place"], s["slots"]["person"]) == (slots["place"], slots["person"])
            ]  # fmt: skip
            if not visits:
                found.append(f"{item.item_id} {rendering}: {slots['person']} never came")
    return found


def read_rewirings(folder: Folder) -> list[str]:
    """v-rewire가 묻는 사람의 보고선은 그대로이고, 재배선 하나의 바로 앞뒤로 badge가 다르다."""
    found, told = [], told_in(folder)
    houses = [s["context"] for s in told if s["kind"] in ("HEAD", "EDGE")]
    for item in folder.items:
        if item.subtype != "v-rewire":
            continue
        person = _slots(folder, item)["person"]
        lines, changed = Lines(), False
        for s in told_in(folder, "obs", TIERS[item.band]):
            before = lines.badge(person)[0]
            lines.read(s)
            if s["kind"] == "REV-EDGE":
                changed |= before is not None and before != lines.badge(person)[0]
                if s["slots"]["person"] == person:
                    found.append(f"{item.item_id}: {person} was rewired")
        if not changed:
            found.append(f"{item.item_id}: no rewiring changed the badge of {person}")
        if folder.statements[item.evidence_stmts[-1]]["context"] == houses[0]:
            found.append(f"{item.item_id}: v-rewire in the first house")
    first = [s["stmt"] for s in told if s["kind"] == "REV-EDGE" and s["context"] == houses[0]]
    return found + [f"{stmt} rewires the first house" for stmt in first]


def read_repeats(folder: Folder) -> list[str]:
    """꼴과 slot이 같은 두 문항."""
    count = Counter()
    for item in folder.items:
        basis = folder.basis[item.item_id]
        count[form_key(question_forms(**basis.query)[0]), frozenset(basis.slots.items())] += 1
    return [f"{key} asked {n} times" for key, n in count.items() if n > 1]


def read_premises(folder: Folder) -> list[str]:
    """전제 문항의 뜻, 정답, 깊이. 깊이는 윗사람의 지금 badge를 정하는 문장의 수다.

    정답과 깊이는 문항의 가장 작은 칸에서, t-override가 위에서 내려오는 색과 다른지는 마지막 칸에서 본다.
    """
    found = []
    for item in folder.items:
        if item.subtype not in ("t-premise", "t-override"):
            continue
        above, lines, whole = _slots(folder, item)["superior"], Lines(), Lines()
        told = told_in(folder, "obs", TIERS[item.band])
        for s in told:
            lines.read(s)
        for s in told_in(folder):
            whole.read(s)
        own = [
            s["stmt"] for s in told
            if s["slots"].get("person") == above
            and (s["kind"] in ("HEAD", "OWN", "REV-OWN")
                 or s["kind"] == "EDGE" and s["slots"]["own_color"] is not None)
        ]  # fmt: skip
        color, used = lines.badge(above)
        if item.gold != color or item.hops != len(used):
            found.append(f"{item.item_id}: {item.gold} by {item.hops}, counted {color} by {used}")
        if item.subtype == "t-premise" and own:
            found.append(f"{item.item_id}: {above} has an own badge in {own}")
        if item.subtype == "t-override":
            over = whole.above.get(above, (None, None))[0]
            if not own or over is None or whole.badge(over)[0] in (None, color):
                found.append(f"{item.item_id}: {above} does not override {over}")
    return found


READINGS = {
    "broken lines": read_broken_lines, "badge order": read_order, "guests": read_guests,
    "visits": read_visits, "rewirings": read_rewirings, "repeats": read_repeats,
    "premises": read_premises,
}  # fmt: skip


# --- 세계 -------------------------------------------------------------------------------


def health(folder: Folder, counter, seal=None) -> dict:  # noqa: F811
    """계약과 감사의 결과, 문항 수, 칸의 token 수. `seal`은 sealed 세계의 확인한 봉인이다."""
    audit = audit_world(folder.path, counter, seal=seal)
    required = [check for check in audit.checks if check.required]
    return {
        "contract": files.validate_world_dir(folder.path),
        "failed": [check.name for check in audit.checks if check.status == report.FAIL],
        "not_run": [check.name for check in required if check.status == report.NOT_RUN],
        "exit_code": report.exit_code(audit.checks),
        "items": len(folder.items),
        "ask_back": sum(not item.answerable for item in folder.items),
        "over_budget": [
            f"{rendering}/{tier}"
            for rendering, cuts in folder.audit["cuts"].items()
            for tier, cut in cuts.items()
            if cut["tokens"] > vocab.TIER_TOKENS[tier]
        ],
    }


HEALTHY = {
    "contract": [], "failed": [], "not_run": [], "exit_code": report.EXIT_OK, "items": 66,
    "ask_back": 10, "over_budget": [],
}  # fmt: skip


@pytest.fixture(scope="module")
def edition(counter, worlds, tmp_path_factory) -> dict[str, Folder]:  # noqa: F811
    """dev 둘(다른 시험 파일과 함께 쓰는 것), train 하나, 시험용 봉인의 sealed 하나."""
    if "edition" not in _SHARED:
        root = tmp_path_factory.mktemp("edition")
        found = {f"dev-{seed}": folder for seed, folder in list(worlds.items())[:2]}
        (seed,) = first_seeds("train", 1)
        found[f"train-{seed}"] = write_folder(root, "train", seed, counter)
        path, digest = _write_seal(root, "edition")
        materials = load_split("sealed", seal_path=path, expected_hash=digest)
        built = build_world(materials, sealed_seed(path, digest, 0), counter)
        writer.write_world(built, counter, root / "sealed-0", seal_index=0)
        found["sealed-0"] = Folder(root / "sealed-0", built)
        _SHARED.update(edition=found, edition_seal=verify_seal(path, digest))
    return _SHARED["edition"]


def test_worlds_of_every_split_are_healthy(edition, counter):  # noqa: F811
    assert [name.split("-")[0] for name in edition] == ["dev", "dev", "train", "sealed"]
    for name, folder in edition.items():
        seal = _SHARED["edition_seal"] if name.startswith("sealed") else None
        assert health(folder, counter, seal) == HEALTHY, name
        assert files.read_world_manifest(folder.path)["generator_version"] == "fcl-world-1.2"
        assert folder.audit["generator_version"] == "fcl-world-1.2"
        assert ("F3" in {item.family for item in folder.items}) == (name[:5] != "train")


def test_the_same_seed_makes_the_same_world(edition, counter, tmp_path):  # noqa: F811
    (name,) = [name for name in edition if name.startswith("train")]
    again = write_folder(tmp_path, "train", int(name.split("-")[1]), counter)
    assert files.world_hash(again.path) == files.world_hash(edition[name].path)


@pytest.mark.parametrize(
    ("split", "seed", "expected_hash"),
    [
        ("dev", 1000000, "cfedb8b324b5ad35236d7df4c1fa6d7ca5ab022e96356dc20a53d007e9741917"),
        ("dev", 1000001, "3830217c4134921c42aa3a533574baaf2422abdd0b9dbe01bfb9ad2b3cc7d44e"),
        ("train", 0, "c6ead28a992b4a9df44afcf4f199b8095c5125783d47b272ac59d30a29ba60e1"),
    ],
    ids=["dev-1000000", "dev-1000001", "train-0"],
)
def test_world_1_2_keeps_its_published_bytes(split, seed, expected_hash, counter, tmp_path):  # noqa: F811
    out = tmp_path / "world"
    writer.generate(load_split(split), seed, counter, out)
    manifest = files.read_world_manifest(out)
    assert manifest["generator_version"] == "fcl-world-1.2"
    assert manifest["world_sha256"] == expected_hash
    assert files.world_hash(out) == expected_hash


def test_answerable_and_unknown_premises_both_use_near_names(worlds, counter, tmp_path):  # noqa: F811
    samples = {
        "dev": [worlds[seed] for seed in range(1000000, 1000005)],
        "train": [write_folder(tmp_path, "train", seed, counter) for seed in range(4)],
    }
    for split, folders in samples.items():
        total, near = Counter(), Counter()
        for folder in folders:
            known = {
                stmt["slots"][slot]
                for stmt in told_in(folder)
                for slot, spec in vocab.STATEMENT_KINDS[stmt["kind"]].slots.items()
                if spec.type == "person" and stmt["slots"][slot] is not None
            }
            for item in folder.items:
                if item.subtype not in ("t-premise", "t-override", "u1-near", "u1-far"):
                    continue
                slots = _slots(folder, item)
                person, superior = slots["person"], slots["superior"]
                assert edit_distance(person, superior) > 2, (split, item.item_id, person, superior)
                near[item.answerable] += any(1 <= edit_distance(person, name) <= 2 for name in known)
                total[item.answerable] += 1

        for answerable in (True, False):
            assert total[answerable] > 0
            assert 0.25 <= near[answerable] / total[answerable] <= 0.75, (
                split, answerable, near[answerable], total[answerable],
            )


@pytest.mark.parametrize(("split", "seed"), [("train", 0), ("dev", 1000000)])
def test_small_f1_worlds_replay_audit_and_hash_identically(split, seed, counter, tmp_path):  # noqa: F811
    params = WorldParams(f1=F1Params(n_person=4, n_role=3))
    first = write_folder(tmp_path / "first", split, seed, counter, params=params)
    second = write_folder(tmp_path / "second", split, seed, counter, params=params)

    for folder in (first, second):
        assert len(folder.items) == 66
        check_plan(split, folder.built.trace["slots"])
        check_plan(split, folder.items)
        for rendering in vocab.RENDERINGS:
            assert folder.state(rendering).order

        for item in folder.items:
            if item.type != "unknown" or item.subtype != "u2":
                continue
            slots = folder.basis[item.item_id].slots
            homes = {
                statement["slots"]["place"]
                for statement in folder.statements.values()
                if statement["kind"] == "BIND" and statement["slots"]["person"] == slots["person"]
            }
            assert item.nearest is not None
            assert item.nearest.kind == "context"
            assert homes == {item.nearest.name} != {slots["place"]}
        assert any(item.type == "unknown" and item.subtype == "u2" for item in folder.items)

        audited = audit_world(folder.path, counter)
        assert report.exit_code(audited.checks) == report.EXIT_OK, [
            (check.name, check.status, check.value)
            for check in audited.checks
            if check.status == report.FAIL or (check.status == report.NOT_RUN and check.required)
        ]

    assert files.world_hash(first.path) == files.world_hash(second.path)


@pytest.mark.parametrize("reading", READINGS)
def test_the_statements_of_the_worlds_keep_the_rules(edition, reading):
    for name, folder in edition.items():
        assert READINGS[reading](folder) == [], name


def test_the_wrong_options_are_of_the_types_in_the_table(edition):
    """오답 유형과 과제 종류의 짝이 모두 계약의 표에 있다. 되묻기에도 다른 장소와 다른 칸의 값이 있다."""
    pairs = {
        (kind, item.type)
        for folder in edition.values() for item in folder.items for kind in item.option_types
        if kind not in ("gold", "hold")
    }  # fmt: skip
    assert {(kind, task) for kind, tasks in vocab.WRONG_TYPES.items() for task in tasks} >= pairs
    assert {(f"lure-{what}", "unknown") for what in ("context", "role", "cell", "nearest")} <= pairs


def test_the_readings_have_something_to_read(edition):
    """0건이 빈 셈이 아니다: 세계마다 끊긴 보고선, 손님, 전제, u2, 파생 값이 있다."""
    for folder in edition.values():
        told, asked_ = told_in(folder), Counter(item.subtype for item in folder.items)
        assert len(broken_lines(told)) >= 3
        assert sum(map(len, guests(told).values())) >= 3
        assert sum(s["kind"] == "DERIVED" for s in told) >= 5
        assert asked_["t-premise"] + asked_["t-override"] == 7
        row = UNKNOWN_SHARES[share_row(folder.built.seed)]
        assert asked_["u2"] == sum(kind == "u2" for band in row for kind, _ in band) >= 1
        assert asked_["v-rewire"] >= 1


def test_a_forbidden_statement_is_found(edition):
    """윗사람의 보고선, 두 사람의 badge를 말하는 문장을 하나씩 넣으면 셈이 그 문장을 찾는다."""
    folder = next(iter(edition.values()))
    told = told_in(folder)
    person, above = broken_lines(told)[0]
    assert about(told, person, above) == []
    head = next(s for s in told if s["kind"] == "HEAD")
    planted = {
        "x1": edge(above, head["slots"]["person"]), "x2": worn(person, "teal"),
        "x3": ("OWN", {"place": "Sarn", "person": above, "color": "teal"}),
        "x4": _rewire(above, person, head["slots"]["person"]),
    }  # fmt: skip
    for stmt, (kind, slots) in planted.items():
        more = make_statement(stmt, kind, head["context"], **slots)
        assert about([*told, more], person, above) == [stmt]


def test_a_badge_told_too_early_is_found():
    """Pelun의 badge를 정하는 것은 S1, S2, S3이다. S3보다 앞에 두면 셈이 찾는다."""
    told = list(written(SARN).values())
    assert early_badges(told) == []
    assert early_badges([*told[:2], told[4], *told[2:4], *told[5:]]) == ["S5"]

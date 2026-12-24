"""F1·F2의 context 표집, 수정 후보, F3의 최소 정의, 구조 hash.

이름의 품질이 상관없는 시험은 번호를 글자로 바꾼 이름(`PlainNames`)을 쓴다. 실제 공급자
(`names.NameProvider`)는 시험용 소형 tokenizer로 한 번 돈다: 실제 tokenizer에서의 통과가 아니다.
"""

from __future__ import annotations

import random
from collections import Counter
from itertools import combinations, pairwise, permutations, product

import pytest

from fcl.bench.data import banks, canonical, family_f1, family_f2, family_f3, latent, render, replay
from fcl.bench.data.family_f1 import F1Params
from fcl.bench.data.family_f2 import F2Params
from fcl.bench.data.names import NameProvider, NameSupplyError, edit_distance
from fcl.contracts import files, vocab
from fcl.contracts.errors import FormatError
from tests.p0.test_data_names import build_test_counter

SEEDS = range(100)
WIDE_F1 = F1Params(n_role=(2, 3), n_verb=(2, 3), n_person=(4, 6), n_thing=(3, 5))
WIDE_F2 = F2Params(n_member=(5, 8), depth_max=3, p_own=0.4)


class PlainNames:
    """겹치지 않는 글자 이름. 근접 이름은 끝에 한 글자를 붙인다."""

    def __init__(self, no_near: bool = False):
        self.count = 0
        self.no_near = no_near

    def _next(self, head: str) -> str:
        self.count += 1
        return head + "".join(chr(ord("a") + int(digit)) for digit in f"{self.count:05d}")

    def person(self):
        return self._next("P")

    def place(self):
        return self._next("L")

    def thing(self):
        return self._next("t")

    def verb(self):
        return self._next("v")

    def near_person(self, name):
        if self.no_near:
            raise NameSupplyError("none left")
        return f"{name}x"


def _f1_world(seed, count=8, params=None, **options):
    names, rng = PlainNames(), latent.seeded_random(seed, "f1")
    verbs = latent.draw_verbs(names)
    contexts = []
    for number in range(count):
        contexts.append(
            family_f1.sample_f1(
                rng, names, verbs, f"c{number}", others=contexts, params=params, **options
            )
        )
    return contexts


def _f2_world(seed, count=4, params=None):
    names, rng = PlainNames(), latent.seeded_random(seed, "f2")
    contexts = []
    for number in range(count):
        contexts.append(
            family_f2.sample_f2(rng, names, f"h{number}", others=contexts, params=params)
        )
    return contexts


# --- F1 ----------------------------------------------------------------------------


@pytest.mark.parametrize("params", [None, WIDE_F1], ids=["default", "wide"])
def test_f1_contexts_are_in_range_and_disagree(params):
    sizes, copies, holes, total = set(), 0, 0, 0
    for seed in SEEDS:
        contexts = _f1_world(seed, params=params)
        tables = {}
        for context in contexts:
            rows = context.latent
            roles, verbs = {row["role"] for row in rows}, {row["verb"] for row in rows}
            assert 2 <= len(roles) <= 3 and 2 <= len(verbs) <= 3
            assert {(row["role"], row["verb"]) for row in rows} == set(product(roles, verbs))
            assert max(Counter(row["outcome"] for row in rows).values()) <= 2
            assert len({row["outcome"] for row in rows}) <= min(len(rows), 5)
            assert 4 <= len(context.persons) <= 6 and 3 <= len(context.things) <= 5
            assert sum(row["hidden"] for row in rows) <= 1
            sizes.add((len(roles), len(verbs)))
            holes += any(row["hidden"] for row in rows)
            copies += context.iso_of is not None
            total += 1
            tables[context.context] = {(row["role"], row["verb"]): row["outcome"] for row in rows}
        for first, second in combinations(contexts, 2):
            left, right = tables[first.context], tables[second.context]
            if second.iso_of == first.context:
                assert left == right and first.schema == second.schema
            if first.schema == second.schema:
                assert left == right
                continue
            shared = left.keys() & right.keys()
            differ = sum(left[cell] != right[cell] for cell in shared)
            assert differ >= len(shared) / 2
    assert sizes == ({(2, 2)} if params is None else set(product((2, 3), (2, 3))))
    # p_hole 0.15, p_iso 0.15(첫 context에는 베낄 것이 없다)
    assert 0.10 < holes / total < 0.20
    assert 0.09 < copies / total < 0.18


def test_only_copies_share_a_table():
    for seed in SEEDS:
        contexts = _f1_world(seed, iso=False)
        assert len({context.schema for context in contexts}) == len(contexts)
        assert all(context.iso_of is None for context in contexts)


def test_f1_statements_reveal_every_cell_but_the_hole():
    for seed in SEEDS:
        for context in _f1_world(seed, params=WIDE_F1):
            table = {(row["role"], row["verb"]): row for row in context.latent}
            open_cells = {cell for cell, row in table.items() if not row["hidden"]}
            for group in (context.rules, context.events):
                said = [(s["slots"]["role"], s["slots"]["verb"]) for s in group]
                assert set(said) == open_cells and len(said) == len(open_cells)
            role_of = {s["slots"]["person"]: s["slots"]["role"] for s in context.facts}
            assert tuple(role_of) == context.persons
            assert set(role_of.values()) == {role for role, _ in table}
            events = {}
            for s in context.events:
                slots = s["slots"]
                assert role_of[slots["person"]] == slots["role"]
                assert slots["outcome"] == table[slots["role"], slots["verb"]]["outcome"]
                events[slots["role"], slots["verb"]] = slots
            for s in context.restates:
                slots = s["slots"]
                same = events[slots["role"], slots["verb"]]
                assert slots["restate"] is True and slots == {**same, "restate": True}


def test_the_caller_can_place_the_hole_and_the_copy():
    names, rng = PlainNames(), random.Random(0)
    verbs = latent.draw_verbs(names)
    cell = ("ferrier", verbs[7])

    def sample(name, **options):
        return family_f1.sample_f1(rng, names, verbs, name, **options)

    first = sample("c1", hole=cell)
    assert family_f1.hole_of(first) == cell
    assert cell in family_f1.table_of(first)
    assert all((s["slots"]["role"], s["slots"]["verb"]) != cell for s in first.events)
    assert family_f1.hole_of(sample("c2", hole=False)) is None
    assert family_f1.hole_of(sample("c3", hole=True)) is not None
    copy = sample("c4", others=[first], iso=first, hole=False)
    assert family_f1.table_of(copy) == family_f1.table_of(first)
    assert (copy.schema, copy.iso_of) == (first.schema, "c1")
    assert copy.place != first.place
    assert not set(copy.persons) & set(first.persons) and not set(copy.things) & set(first.things)
    with pytest.raises(ValueError, match="no cell"):
        sample("c5", iso=first, hole=("scribe", "nothing"))
    with pytest.raises(ValueError, match="earlier context"):
        sample("c6", iso=True)


# --- F2 ----------------------------------------------------------------------------


def _depth(superior, person):
    steps = 0
    while superior[person] is not None:
        person, steps = superior[person], steps + 1
        assert steps <= len(superior), "loop"
    return steps


def _badge(superior, own, person):
    while own[person] is None:
        person = superior[person]
    return own[person]


@pytest.mark.parametrize("params", [None, WIDE_F2], ids=["default", "wide"])
def test_f2_contexts_are_in_range(params):
    sizes, depths = set(), Counter()
    for seed in SEEDS:
        for context in _f2_world(seed, params=params):
            superior = {row["person"]: row["superior"] for row in context.latent}
            own = {row["person"]: row["own_color"] for row in context.latent}
            assert 5 <= len(superior) <= 8
            heads = [person for person, above in superior.items() if above is None]
            assert len(heads) == 1 and own[heads[0]] is not None
            deepest = max(_depth(superior, person) for person in superior)
            assert deepest <= 3
            depths[deepest] += 1
            sizes.add(len(superior))
            colors = [color for color in own.values() if color is not None]
            assert len(set(colors)) == len(colors)
            for s in context.events:
                assert s["slots"]["person"] != heads[0]
                assert s["slots"]["color"] == _badge(superior, own, s["slots"]["person"])
    assert sizes == ({6} if params is None else {5, 6, 7, 8})
    assert set(depths) >= {2, 3}


def test_f2_depth_limit():
    for seed in SEEDS:
        for context in _f2_world(seed, params=F2Params(depth_max=2, p_rewire=1)):
            superior = {row["person"]: row["superior"] for row in context.latent}
            assert max(_depth(superior, person) for person in superior) <= 2
            for revision in context.revisions:
                slots = revision.statement["slots"]
                if revision.statement["kind"] == "REV-EDGE":
                    superior[slots["person"]] = slots["new_superior"]
            assert max(_depth(superior, person) for person in superior) <= 2


def test_rewiring_prefers_a_change_that_spreads():
    """Aldren(ochre) ← Boskin ← Cyrrel, Aldren ← Dimora(violet), Aldren ← Edwint.

    하위 구성원까지 색이 바뀌는 재배선은 Boskin을 Dimora 아래로 옮기는 것 하나뿐이다. Edwint
    아래로 옮기면 아무 색도 바뀌지 않는다.
    """
    context = latent.LatentContext(
        context="h1", family="F2", place="Sarn", schema=family_f2.SCHEMA,
        persons=("Aldren", "Boskin", "Cyrrel", "Dimora", "Edwint"),
        latent=(
            {"person": "Aldren", "superior": None, "own_color": "ochre"},
            {"person": "Boskin", "superior": "Aldren", "own_color": None},
            {"person": "Cyrrel", "superior": "Boskin", "own_color": None},
            {"person": "Dimora", "superior": "Aldren", "own_color": "violet"},
            {"person": "Edwint", "superior": "Aldren", "own_color": None},
        ),
        facts=(),
    )  # fmt: skip
    told = set()
    for seed in range(20):
        found = family_f2.propose_rewire(random.Random(seed), context, p_anti=1)
        assert found.statement["slots"] == {
            "place": "Sarn", "person": "Boskin", "old_superior": "Aldren",
            "new_superior": "Dimora",
        }  # fmt: skip
        slots = found.anti["slots"]
        assert (slots["about"], slots["old_value"]) == ("color", "ochre")
        told.add(slots["person"])
    assert told == {"Boskin", "Cyrrel"}
    # Aldren은 head라 옮길 수 없다
    assert family_f2.propose_rewire(random.Random(0), context, "Aldren") is None
    # 재배선 뒤의 파생 값은 바뀐 badge다
    after = [family_f2.propose_rewire(random.Random(0), context)]
    now = family_f2.derived_statement(context, "h1-x1", "Cyrrel", "gate", after=after)
    assert now["slots"]["color"] == "violet"


# --- 두 family 공통 ------------------------------------------------------------------


def _world_record(contexts):
    statements = [s for context in contexts for s in context.statements()]
    if any(context.family == "F2" for context in contexts):
        statements.append(family_f2.RULE_STATEMENT)
    return {
        "world_id": "w1",
        "contexts": [context.record() for context in contexts],
        "statements": statements,
    }


def test_sampled_worlds_replay_without_a_contradiction():
    """후보 전부를 적힌 순서로 재생해도 모순이 없고, 끝 상태가 독립으로 센 값과 같다."""
    kinds = Counter()
    for seed in SEEDS:
        contexts = [*_f1_world(seed), *_f2_world(seed, params=WIDE_F2)]
        record = _world_record(contexts)
        files.check_world(record)  # 문장 id가 겹치지 않고 형식이 맞다
        state = replay.WorldState.replay([family_f2.RULE_STATEMENT, *record["statements"]])
        for context in contexts:
            superior = {row.get("person"): row.get("superior") for row in context.latent}
            own = {row.get("person"): row.get("own_color") for row in context.latent}
            for revision in context.revisions:
                kinds[revision.statement["kind"]] += 1
                kinds["ANTI"] += revision.anti is not None
                slots = revision.statement["slots"]
                if revision.statement["kind"] == "REV-EDGE":
                    superior[slots["person"]] = slots["new_superior"]
                elif revision.statement["kind"] == "REV-OWN":
                    own[slots["person"]] = slots["new_color"]
            if context.family == "F2":
                for person in context.persons:
                    slots = {"person": person}
                    expected = _badge(superior, own, person)
                    assert replay.answer("c-chain", slots, state) == expected
    assert set(kinds) == {"REV-CELL", "REV-BIND", "REV-EDGE", "REV-OWN", "ANTI"}
    revisions = sum(count for kind, count in kinds.items() if kind != "ANTI")
    assert 0.25 < kinds["ANTI"] / revisions < 0.35  # p_anti 0.3
    assert 0.45 < kinds["REV-CELL"] / 800 < 0.55  # p_cellrev 0.5, F1 context 800개
    assert 0.12 < kinds["REV-BIND"] / 4000 < 0.18  # p_bindrev 0.15, 사람 4000명


def test_a_value_can_be_revised_twice():
    """앞의 수정을 `after`로 주면 이어서 고친다. 옛 값 둘이 모두 stale이 된다."""
    for seed in range(20):
        rng = random.Random(seed)
        (hall,) = _f1_world(seed, count=1, params=F1Params(p_cellrev=0, p_bindrev=0))
        role, verb = next(
            cell for cell in family_f1.table_of(hall) if cell != family_f1.hole_of(hall)
        )
        chain = []
        for _ in range(2):
            chain.append(
                family_f1.propose_cell_revision(rng, hall, (role, verb), after=chain, p_anti=1)
            )
        first, second = (revision.statement["slots"] for revision in chain)
        values = [first["old_outcome"], first["new_outcome"], second["new_outcome"]]
        assert second["old_outcome"] == first["new_outcome"] and len(set(values)) == 3
        said = [s for revision in chain for s in (revision.statement, revision.anti)]
        assert len({s["stmt"] for s in said}) == 4
        state = replay.WorldState.replay([*hall.facts, *hall.events, *said])
        slots = {"place": hall.place, "role": role, "verb": verb, "thing": hall.things[0]}
        assert replay.answer("v-rule", slots, state) == values[2]
        found = replay.lures("v-rule", slots, state)
        assert [value for value, kind in found.items() if kind == "stale"] == values[:2]


def _house_with_every_color_used():
    """head Aldren은 ochre다. Boskin의 자기 badge가 나머지 아홉 색을 모두 지나왔다."""
    context = latent.LatentContext(
        context="h1", family="F2", place="Sarn", schema=family_f2.SCHEMA,
        persons=("Aldren", "Boskin", "Cyrrel"),
        latent=(
            {"person": "Aldren", "superior": None, "own_color": "ochre"},
            {"person": "Boskin", "superior": "Aldren", "own_color": "violet"},
            {"person": "Cyrrel", "superior": "Boskin", "own_color": None},
        ),
        facts=(),
    )  # fmt: skip
    colors = ["violet", *(color for color in vocab.COLORS if color not in ("ochre", "violet"))]
    after = [
        latent.Revision(
            latent.make_statement(f"h1-r{number}", "REV-OWN", "h1", place="Sarn",
                                  person="Boskin", old_color=old, new_color=new)
        )
        for number, (old, new) in enumerate(pairwise(colors), start=1)
    ]  # fmt: skip
    return context, after


def test_an_own_badge_can_only_be_returned_when_no_color_is_left():
    context, after = _house_with_every_color_used()
    assert len(after) == 8  # 색 10개 가운데 head의 것과 Boskin이 처음 단 것을 뺀 수
    for seed in range(20):
        found = family_f2.propose_own_revision(random.Random(seed), context, "Boskin", after=after)
        assert found.statement["slots"]["new_color"] is None
    # head는 반납할 수 없으므로 바꿀 색이 없다고 거부한다
    with pytest.raises(ValueError, match="no unused color"):
        family_f2.propose_own_revision(random.Random(0), context, "Aldren", after=after)


def test_the_hole_is_never_revised():
    for seed in SEEDS:
        (hall,) = _f1_world(seed, count=1, params=F1Params(p_cellrev=1), hole=True)
        slots = hall.revisions[0].statement["slots"]
        assert (slots["role"], slots["verb"]) != family_f1.hole_of(hall)
        with pytest.raises(ValueError, match="not a revealed cell"):
            family_f1.propose_cell_revision(random.Random(0), hall, family_f1.hole_of(hall))


def test_the_same_seed_gives_the_same_contexts():
    for sample in (_f1_world, _f2_world):
        assert sample(7) == sample(7)
        assert sample(7) != sample(8)


def test_near_names_pair_persons_of_different_contexts():
    paired = total = 0
    for seed in SEEDS:
        contexts = _f1_world(seed, count=30)
        home = {person: c.context for c in contexts for person in c.persons}
        pairs = [pair for context in contexts for pair in context.near]
        assert all(home[new] != home[base] for new, base in pairs)
        names = [name for pair in pairs for name in pair]
        assert len(set(names)) == len(names)  # 한 사람은 쌍 하나에만 든다
        paired += len(names)
        total += len(home)
    assert 0.13 < paired / total < 0.17  # 사람의 15%


def test_a_person_without_a_near_name_is_replaced_by_a_new_person():
    names, rng = PlainNames(no_near=True), random.Random(0)
    contexts = []
    for number in range(30):
        contexts.append(family_f2.sample_f2(rng, names, f"h{number}", others=contexts))
    assert all(context.near == () and len(context.persons) == 6 for context in contexts)


def test_parameters_outside_the_specified_range_are_rejected():
    for wrong in ({"n_role": 4}, {"n_verb": (1, 3)}, {"n_person": (6, 4)}, {"p_hole": 0.5}):
        with pytest.raises(ValueError, match="outside"):
            F1Params(**wrong)
    for wrong in ({"n_member": 9}, {"depth_max": 4}, {"p_own": 0.5}):
        with pytest.raises(ValueError, match="outside"):
            F2Params(**wrong)


def test_contexts_from_the_real_name_provider_become_text(tmp_path):
    """실제 공급자(시험용 소형 tokenizer)로 만든 문장이 계약을 지키고 세 분할의 글이 된다."""
    counter = build_test_counter(tmp_path / "tokenizer")
    for split in vocab.SPLITS:
        names, rng = NameProvider(split, 3, counter), latent.seeded_random(3, split)
        verbs = latent.draw_verbs(names)
        assert len(set(verbs)) == 12
        hall = family_f1.sample_f1(
            rng, names, verbs, "c1", params=F1Params(p_cellrev=1, p_bindrev=0.3)
        )
        house = family_f2.sample_f2(rng, names, "c2", params=F2Params(p_rewire=1, p_derived=0.6))
        files.check_world(_world_record([hall, house]))
        for context in (hall, house):
            statements = [*context.statements()]
            if context.family == "F2":
                statements.append(family_f2.RULE_STATEMENT)
            assert len(statements) > 6
            for statement in statements:
                files.check_statement(statement)
                shown = render.render_statement(
                    statement, banks.bank(split), 1, family=context.family
                )
                person = statement["slots"].get("person")
                assert shown.text and (person is None or person in shown.text)


def test_the_real_provider_gives_near_names(tmp_path):
    counter = build_test_counter(tmp_path / "tokenizer")
    names, rng = NameProvider("dev", 5, counter), latent.seeded_random(5, "near")
    houses = []
    for number in range(20):
        houses.append(family_f2.sample_f2(rng, names, f"h{number}", others=houses))
    pairs = [pair for house in houses for pair in house.near]
    assert pairs and all(1 <= edit_distance(*pair) <= 2 for pair in pairs)


# --- F3 ----------------------------------------------------------------------------


def test_order_is_transitive():
    line = [("Torvane", "Kelmira"), ("Kelmira", "Wenlo"), ("Perrik", "Wenlo")]
    assert family_f3.stands_before(line, "Torvane", "Wenlo")
    assert not family_f3.stands_before(line, "Wenlo", "Torvane")
    assert not family_f3.stands_before(line, "Torvane", "Perrik")
    assert not family_f3.stands_before(line, "Torvane", "Torvane")


def test_f3_only_makes_the_u4_question_and_never_for_train():
    persons = ["Torvane", "Kelmira"]
    for split in ("dev", "sealed"):
        slots = family_f3.queue_slots(split, persons, random.Random(1))
        assert slots["person"] in persons
        assert render.render_question("u4", "person", slots, banks.bank(split), 0).text
        state = replay.WorldState.replay([])
        assert replay.answer("u4", slots, state) == vocab.HOLD_ANSWER
    with pytest.raises(FormatError, match="F3"):
        family_f3.queue_slots("train", persons, random.Random(1))
    with pytest.raises(ValueError, match="names"):
        family_f3.queue_slots("dev", [], random.Random(1))


# --- 구조 hash ------------------------------------------------------------------------


def _table(rows, roles=("keeper", "courier", "warden"), verbs=("blenk", "zorp", "plim")):
    """행 = 직책, 열 = 동사."""
    return {
        "family": "F1",
        "table": [
            {"role": role, "verb": verb, "outcome": outcome, "hidden": False}
            for role, row in zip(roles, rows, strict=False)
            for verb, outcome in zip(verbs, row, strict=False)
        ],
    }


def _forest(*members):
    return {
        "family": "F2",
        "members": [
            {"person": person, "superior": superior, "own_color": own}
            for person, superior, own in members
        ],
    }


def test_a_two_by_two_table_has_seven_shapes():
    """결과 하나가 최대 두 칸이면 칸 넷을 나누는 방법은 1 + 6 + 3 = 10가지다: 모두 다름 1,
    한 쌍만 같음 6, 두 쌍 3. 행과 열의 자리를 지우면 한 쌍은 같은 행·같은 열·대각선의 셋,
    두 쌍도 행끼리·열끼리·대각선끼리의 셋이라 1 + 3 + 3 = 7가지다."""
    placed, shapes = set(), set()
    for cells in product(("glowed", "shrank", "split", "rang"), repeat=4):
        if max(Counter(cells).values()) > 2:
            continue
        placed.add(tuple(cells.index(outcome) for outcome in cells))
        shapes.add(canonical.context_structure_hash(_table([cells[:2], cells[2:]])))
    assert len(placed) == 10
    assert len(shapes) == 7


def test_table_hash_forgets_names_and_order_only():
    rows = [("glowed", "shrank", "glowed"), ("split", "rang", "sank")]
    base = canonical.context_structure_hash(_table(rows))
    renamed = [("dimmed", "hummed", "dimmed"), ("froze", "rusted", "cracked")]
    other_names = {"roles": ("scribe", "miller"), "verbs": ("grast", "flim", "drosk")}
    assert canonical.context_structure_hash(_table(renamed, **other_names)) == base
    for columns in permutations(range(3)):
        moved = [tuple(row[column] for column in columns) for row in reversed(rows)]
        assert canonical.context_structure_hash(_table(moved)) == base
    # 같은 결과의 자리가 다르다 / 행과 열을 맞바꾼다 / 칸이 하나 더 같다
    for changed in (
        [("glowed", "shrank", "split"), ("glowed", "rang", "sank")],
        list(zip(*rows, strict=True)),
        [("glowed", "shrank", "glowed"), ("split", "rang", "split")],
    ):
        assert canonical.context_structure_hash(_table(changed)) != base


def test_forest_hash_forgets_names_and_order_only():
    base = canonical.context_structure_hash(
        _forest(("A", None, "ochre"), ("B", "A", None), ("C", "B", None), ("D", "A", "violet"))
    )
    same = _forest(("Z", "Y", "teal"), ("W", "X", None), ("X", "Y", None), ("Y", None, "jade"))
    assert canonical.context_structure_hash(same) == base
    for changed in (
        # 보고선, 자기 badge의 자리, 자기 badge의 수, 같은 색
        _forest(("A", None, "ochre"), ("B", "A", None), ("C", "A", None), ("D", "A", "violet")),
        _forest(("A", None, "ochre"), ("B", "A", "violet"), ("C", "B", None), ("D", "A", None)),
        _forest(("A", None, "ochre"), ("B", "A", None), ("C", "B", None), ("D", "A", None)),
        _forest(("A", None, "ochre"), ("B", "A", None), ("C", "B", None), ("D", "A", "ochre")),
    ):
        assert canonical.context_structure_hash(changed) != base


def test_shared_colors_are_numbered_the_same_way_in_any_order():
    """색 둘이 두 사람씩 함께 가진 숲. 색의 이름과 사람의 순서를 바꿔도 같다."""
    first = [("A", None, "ochre"), ("B", "A", "violet"), ("C", "A", "violet"), ("D", "B", "ochre")]
    hashes = {
        canonical.context_structure_hash(
            _forest(*((person, above, {"ochre": one, "violet": two}[own])
                      for person, above, own in order))
        )
        for order in permutations(first)
        for one, two in (("ochre", "violet"), ("violet", "ochre"), ("teal", "jade"))
    }  # fmt: skip
    assert len(hashes) == 1


def test_the_world_hash_is_the_unordered_list_of_context_shapes():
    contexts = [context.record() for context in (*_f1_world(1), *_f2_world(1))]
    base = canonical.world_structure_hash(contexts)
    assert canonical.world_structure_hash(contexts[::-1]) == base
    assert canonical.world_structure_hash(contexts[1:]) != base
    assert canonical.world_structure_hash([*contexts, contexts[0]]) != base


def test_duplicates_are_checked_on_worlds_and_only_reported_on_contexts():
    assert canonical.duplicate_worlds({"train": ["a", "b", "a"], "dev": ["c"]}) == {}
    assert canonical.duplicate_worlds({"train": ["a", "b"], "dev": ["b"], "sealed": ["b"]}) == {
        "b": ("train", "dev", "sealed")
    }
    assert canonical.context_overlap({"train": ["x", "y", "x", "z"], "dev": ["x", "w"]}) == {
        ("train", "dev"): 0.5,
        ("dev", "train"): 0.5,
    }
    assert canonical.context_overlap({"train": ["x", "y", "z", "z"], "dev": ["x"]}) == {
        ("train", "dev"): 0.25,
        ("dev", "train"): 1.0,
    }

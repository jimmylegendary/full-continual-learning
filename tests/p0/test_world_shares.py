"""되묻기의 몫: 손으로 적은 스무 줄의 표와, 계획과 만든 세계가 그 줄을 그대로 지키는지.

사람 없이 직책만 부르는 되묻기 꼴과, 질문 틀이 되묻기나 정답의 자리를 알려주지 않는지도 본다. 표의
합은 여기서 다시 세고, 기대하는 수는 손으로 적었다. dev 다섯 세계는 test_world_generate.py의 것이다.
"""

from __future__ import annotations

import random
from collections import Counter, defaultdict
from types import SimpleNamespace

import pytest

from fcl.bench.audit.grounds import History, NoGround, check_unsaid, nearest_ground
from fcl.bench.data import assemble, banks, planner
from fcl.bench.data.assemble import Candidates, _Builder, build_world
from fcl.bench.data.basis import ItemBasis
from fcl.bench.data.cuts import Query, Refused
from fcl.bench.data.planner import (
    UNKNOWN_SHARES, PlanError, Planner, WorldParams, check_plan, plan_items,
)
from fcl.bench.data.render import render_question
from fcl.bench.data.replay import question_forms
from fcl.bench.data.splits import first_seeds, load_split
from fcl.contracts import vocab
from tests.p0.test_world_generate import (  # noqa: F401  (fixture를 함께 쓴다)
    Folder,
    counter,
    reader_of,
    train,
    worlds,
)

SPLITS = ("train", "dev", "sealed")
FORMS = ("badge", "role", "happened", "happened-role", "happened-no-place", "rule", "queue")
FORMS += ("premise",)
TEMPLATES = 6  # 꼴마다의 질문 틀 수


# --- 표 -------------------------------------------------------------------------------


def _cells(rows=UNKNOWN_SHARES, bands=(0, 1, 2)):
    return [cell for row in rows for band in bands for cell in row[band]]


def _forms(rows=UNKNOWN_SHARES, bands=(0, 1, 2)) -> dict[str, int]:
    return dict(Counter(form for _, form in _cells(rows, bands)))


def test_the_table_has_twenty_rows_of_four_three_and_three():
    assert len(UNKNOWN_SHARES) == 20
    assert {tuple(map(len, row)) for row in UNKNOWN_SHARES} == {(4, 3, 3)}


def test_the_whole_table_adds_up():
    assert _forms() == {
        "queue": 20, "premise": 30, "badge": 50, "role": 30, "happened": 20,
        "happened-role": 24, "happened-no-place": 12, "rule": 14,
    }  # fmt: skip
    subtypes = Counter(_cells())
    assert (subtypes["u1-far", "premise"], subtypes["u1-near", "premise"]) == (15, 15)
    assert (subtypes["u2", "happened"], subtypes["u3", "happened"]) == (10, 10)
    assert set(subtypes) == {
        ("u1-far", "premise"), ("u1-near", "premise"), ("u2", "role"), ("u2", "happened"),
        ("u3", "happened"), ("u3", "happened-role"), ("u3", "happened-no-place"), ("u3", "rule"),
        ("u3", "badge"), ("u4", "queue"),
    }  # fmt: skip


def test_the_core_and_the_later_bands_add_up():
    assert _forms(bands=(0,)) == {
        "badge": 20, "role": 12, "happened": 8, "happened-role": 10, "happened-no-place": 5,
        "rule": 5, "queue": 8, "premise": 12,
    }  # fmt: skip
    assert _forms(bands=(1, 2)) == {
        "queue": 12, "premise": 18, "badge": 30, "role": 18, "happened": 12,
        "happened-role": 14, "happened-no-place": 7, "rule": 9,
    }  # fmt: skip


@pytest.mark.parametrize("row", range(20))
def test_each_row_keeps_the_shares_of_one_world(row):
    forms = Counter(_forms([UNKNOWN_SHARES[row]]))
    assert (forms["queue"], forms["happened"]) == (1, 1)
    assert forms["premise"] in (1, 2)
    assert forms["role"] in (1, 2)
    assert forms["badge"] in (2, 3)
    core = Counter(_forms([UNKNOWN_SHARES[row]], (0,)))
    assert core["queue"] + core["premise"] == 1


def test_the_first_ten_rows_hold_half_of_every_form():
    first, whole = Counter(_forms(UNKNOWN_SHARES[:10])), _forms()
    assert set(whole) == set(FORMS)
    for form, count in whole.items():
        assert abs(first[form] - count / 2) <= 2, form


# --- 계획 ------------------------------------------------------------------------------


def _ask_backs(slots) -> list[list[tuple[str, str]]]:
    """band마다 되묻기 자리의 (하위유형, 꼴)."""
    return [
        [(s.subtype, s.form) for s in slots if s.type == "unknown" and s.band == band]
        for band in (0, 1, 2)
    ]


def _wanted(split: str, row: int) -> list[list[tuple[str, str]]]:
    """표의 한 줄. train에서 줄 서기의 자리는 보고선의 빈칸을 묻는 u3이다."""
    wanted = [list(band) for band in UNKNOWN_SHARES[row]]
    if split == "train":
        swap = {("u4", "queue"): ("u3", "superior")}
        wanted = [[swap.get(cell, cell) for cell in band] for band in wanted]
    return wanted


@pytest.mark.parametrize("split", SPLITS)
@pytest.mark.parametrize("row", range(20))
def test_every_row_passes_the_quota_in_every_split(split, row):
    slots = plan_items(split, random.Random(row), seed=row)
    check_plan(split, slots)
    found = _ask_backs(slots)
    assert found == _wanted(split, row)
    queue = [cell for band in found for cell in band if cell[1] in ("queue", "superior")]
    if split == "train":
        assert queue == [("u3", "superior")]
        assert not any(slot.family == "F3" for slot in slots)
    else:
        assert queue == [("u4", "queue")]


def test_the_row_is_the_seed_modulo_twenty_and_nothing_is_drawn():
    assert [planner.share_row(seed) for seed in (0, 7, 19, 20, 47)] == [0, 7, 19, 0, 7]
    for split in SPLITS:
        drawn = [plan_items(split, random.Random(draw), seed=27) for draw in range(5)]
        assert len(set(drawn)) == 5  # 다른 자리는 뽑는다
        assert all(_ask_backs(slots) == _wanted(split, 7) for slots in drawn)
        other = plan_items(split, random.Random(0), seed=8)
        assert _ask_backs(other) == _wanted(split, 8) != _wanted(split, 7)


def test_the_core_refuses_three_holes():
    slots = plan_items("dev", random.Random(1), seed=1)
    holes = [s for s in slots if (s.band, s.subtype, s.family) == (0, "u3", "F1")]
    assert len(holes) == 2
    core = object.__new__(Planner)
    core.params = WorldParams()
    core.rng = random.Random(0)
    assert sum(recipe.hole is True for recipe in core._recipes(0, slots)) == 2
    with pytest.raises(PlanError, match="the core has room for two holes, not 3"):
        core._recipes(0, (*slots, holes[0]))


@pytest.mark.parametrize(
    ("split", "seed", "queue_slot"),
    [("dev", 1000001, "u4:queue"), ("train", 1, "u3:superior")],
    ids=["dev", "train"],
)
def test_remainder_one_has_fixed_ask_back_forms_by_band(split, seed, queue_slot):
    slots = plan_items(split, random.Random(0), seed=seed)
    assert tuple(sum(s.band == band for s in slots) for band in (0, 1, 2)) == (28, 19, 19)
    groups = _ask_backs(slots)
    assert tuple(map(len, groups)) == (4, 3, 3)
    assert tuple(" ".join(f"{subtype}:{form}" for subtype, form in group) for group in groups) == (
        f"u3:badge {queue_slot} u3:happened-role u3:rule",
        "u3:badge u3:badge u2:role",
        "u1-far:premise u3:happened u3:happened-no-place",
    )


@pytest.mark.parametrize("split", ["train", "dev"])
def test_a_world_that_is_drawn_again_keeps_its_row(monkeypatch, counter, split):  # noqa: F811
    """시도마다 계획까지만 만들고 버린다. 시도의 번호가 바뀌어도 되묻기의 자리는 같은 줄이다."""
    seen = []

    def stop(params, slots, names, rng):
        seen.append(slots)
        raise PlanError("stopped by the test")

    monkeypatch.setattr(assemble, "Planner", stop)
    seed = first_seeds(split, 8)[7]
    with pytest.raises(PlanError, match="stopped by the test"):
        build_world(load_split(split), seed, counter)
    assert len(seen) == assemble.ATTEMPTS
    assert len(set(seen)) > 1
    assert all(_ask_backs(slots) == _wanted(split, 7) for slots in seen)


# --- 만든 세계 ---------------------------------------------------------------------------


def _alias(query) -> str:
    key = banks.form_key(question_forms(**query)[0])
    return next(name for name, held in banks.FORMS.items() if held == key)


def test_the_worlds_ask_the_cells_of_their_rows(worlds):  # noqa: F811
    """문항 파일의 되묻기 하나하나가 그 seed의 줄에 있는 (band, 하위유형, 꼴)이다."""
    for number, (seed, folder) in enumerate(worlds.items()):
        assert seed % 20 == number
        found = [[], [], []]
        for item in folder.items:
            if item.type == "unknown":
                found[item.band].append((item.subtype, _alias(folder.basis[item.item_id].query)))
        assert [sorted(band) for band in found] == [
            sorted(band) for band in _wanted("dev", number)
        ]


def test_the_train_world_asks_a_gap_where_dev_asks_the_queue(train):  # noqa: F811
    found = [[], [], []]
    for item in train.items:
        if item.record.type == "unknown":
            found[item.record.band].append((item.record.subtype, _alias(item.basis.query)))
    assert [sorted(band) for band in found] == [sorted(band) for band in _wanted("train", 0)]


# --- 사람 없이 직책만 부르는 되묻기 ----------------------------------------------------------


def _bind(place: str, person: str, role: str):
    return "BIND", {"place": place, "person": person, "role": role}


def _inst(place: str, person: str, role: str, verb: str, thing: str, outcome: str):
    return "INST", {
        "place": place, "person": person, "role": role, "verb": verb, "thing": thing,
        "outcome": outcome, "restate": False,
    }  # fmt: skip


# Ormic에서는 keeper의 blenk와 courier의 tarn이 나오지 않는다. 앞의 것은 Vell에 나오고, 뒤의 것은
# 어디에도 나오지 않는다
TWO_HALLS = (
    _bind("Vell", "Tamlin", "keeper"),
    _bind("Vell", "Orrick", "courier"),
    _inst("Vell", "Tamlin", "keeper", "blenk", "drell", "glowed"),
    _inst("Vell", "Orrick", "courier", "blenk", "vosk", "split"),
    _bind("Ormic", "Dravik", "keeper"),
    _bind("Ormic", "Ilvena", "courier"),
    _inst("Ormic", "Ilvena", "courier", "blenk", "sorrit", "sank"),
    _inst("Ormic", "Dravik", "keeper", "tarn", "quaf", "dimmed"),
)


def _rule_query(role: str, verb: str) -> Query:
    slots = {"place": "Ormic", "role": role, "verb": verb, "thing": "sorrit"}
    return Query("u3", slots, "outcome")


def _audited(query: Query):
    """감사가 문장에서 따로 정한 가장 가까운 것."""
    history = History(reader_of(*TWO_HALLS).obs.statements.values())
    basis = ItemBasis("0" * 12, query.subtype, query.slots, query.value_domain, {})
    check_unsaid(basis, history)
    return nearest_ground(basis, history)


def test_a_role_and_a_verb_that_never_met_in_the_hall_are_not_stated():
    query = _rule_query("keeper", "blenk")
    found = reader_of(*TWO_HALLS).check(query)
    assert found.gold == "not stated"
    near = found.nearest
    assert (near.kind, near.name, near.current_value) == ("cell", "Vell", "glowed")
    # Vell의 그 칸(S3), Ormic을 처음 부른 문장(S5), sorrit을 처음 부른 문장(S7)
    assert found.needs == {"obs": ("S3", "S5", "S7"), "doc": ("S3", "S5", "S7")}
    audited = _audited(query)
    assert (audited.kind, audited.name, audited.ground.value) == ("cell", "Vell", "glowed")
    assert audited.ground.needs == {"S3"}


def test_a_cell_that_the_hall_shows_is_not_an_ask_back():
    query = _rule_query("courier", "blenk")
    with pytest.raises(Refused, match="^stated$"):
        reader_of(*TWO_HALLS).check(query)
    with pytest.raises(NoGround, match="is told"):
        _audited(query)
    asked = Candidates(reader_of(*TWO_HALLS), "dev", random.Random(0)).of("u3")
    rule = [q.slots for q in asked if set(q.slots) == {"place", "role", "verb", "thing"}]
    assert sorted((s["place"], s["role"], s["verb"]) for s in rule) == [
        ("Ormic", "courier", "tarn"), ("Ormic", "keeper", "blenk"),
    ]  # fmt: skip


def test_a_role_only_named_in_the_rule_table_can_supply_a_hole():
    table = (
        ("CELL", {"place": "Ormic", "role": "warden", "verb": "tarn", "outcome": "rang"}),
        ("CELL", {"place": "Vell", "role": "warden", "verb": "blenk", "outcome": "glowed"}),
    )
    candidates = Candidates(reader_of(*TWO_HALLS, *table), "dev", random.Random(0))
    rules = {
        (s["place"], s["role"], s["verb"])
        for query in candidates.of("u3")
        if (s := query.slots).keys() == {"place", "role", "verb", "thing"}
    }
    assert ("Ormic", "warden", "blenk") in rules
    assert ("Ormic", "warden", "tarn") not in rules


@pytest.mark.parametrize(
    ("domain", "values", "expected"),
    [
        ("outcome", ("glowed", "froze", "split", "sank", "rang"), 3),
        ("color", ("ochre", "jade", "teal", "coral", "slate"), 4),
    ],
    ids=["outcome", "color"],
)
def test_ask_back_options_use_the_target_cooccurrence_count(domain, values, expected, monkeypatch):
    query = (
        _rule_query("keeper", "blenk") if domain == "outcome"
        else Query("u3", {"person": "Vorrel"}, "color")
    )
    checked = SimpleNamespace(
        query=query, gold=vocab.HOLD_ANSWER, tiers={"obs": ("in",)},
        nearest=SimpleNamespace(current_value=values[0]),
    )
    beside = frozenset(values[:4])
    state = SimpleNamespace(house_colors=lambda person: values[:2])
    builder = object.__new__(_Builder)
    builder.reader = SimpleNamespace(obs=SimpleNamespace(final=state, states={"in": state}))
    builder.short = SimpleNamespace(count=lambda text: 1)
    builder.obs_words = Counter({values[-1]: 4})
    builder.balance = assemble.Balance()
    monkeypatch.setattr(assemble, "lures", lambda *args: {})
    monkeypatch.setattr(builder, "_values", lambda domain: values)
    monkeypatch.setattr(builder, "_seen_by", lambda checked: [SimpleNamespace(beside=beside)])
    rng = SimpleNamespace(shuffle=lambda seq: None, choices=lambda seq, weights: [seq[3]])

    # 마지막 값은 지문에 나오는 횟수가 달라, 함께 나온 개수를 맞추는 벌점이 있을 때만 고른다.
    options, _ = builder._options(checked, rng)
    selected = {value for value, _ in options}
    assert set(values[:3]) <= selected
    assert len(selected & beside) == expected


@pytest.mark.parametrize(
    ("slots", "new"),
    [
        ({"place": "Ormic", "role": "courier", "thing": "sorrit"}, ()),
        ({"place": "Ormic", "person": "Ilvena", "thing": "sorrit"}, ()),
        ({"person": "Ilvena", "thing": "sorrit"}, ()),
        ({"place": "Ormic", "person": "Braddock", "role": "courier", "thing": "fennimar"},
         ("person", "thing")),
    ],
    ids=["rule", "happened", "happened-no-place", "happened-role"],
)  # fmt: skip
def test_a_cell_that_no_hall_shows_has_no_nearest(slots, new):
    query = Query("u3", {**slots, "verb": "tarn"}, "outcome", new=new)
    with pytest.raises(Refused, match="^no-nearest$"):
        reader_of(*TWO_HALLS).check(query)
    with pytest.raises(NoGround, match="no other place"):
        _audited(query)


def test_the_two_kinds_share_the_templates_of_the_rule_question():
    (known,) = vocab.SUBTYPES["v-rule"].forms
    assert [form for form in vocab.SUBTYPES["u3"].forms if set(form.slots) == set(known.slots)] == [
        known
    ]
    slots = _rule_query("keeper", "blenk").slots
    for split in SPLITS:
        bank = banks.bank(split)
        told = [
            [render_question(name, "outcome", slots, bank, n).text for n in range(TEMPLATES)]
            for name in ("v-rule", "u3")
        ]
        assert told[0] == told[1] and len(set(told[0])) == TEMPLATES


def test_nothing_tells_the_cell_that_a_rule_question_leaves_open(worlds):  # noqa: F811
    """처음 다섯 줄에 이 꼴의 되묻기는 셋이다(둘째, 셋째, 다섯째 줄에 하나씩)."""
    asked = 0
    for folder in worlds.values():
        for item in folder.items:
            slots = folder.basis[item.item_id].slots
            if item.subtype != "u3" or set(slots) != {"place", "role", "verb", "thing"}:
                continue
            asked += 1
            for rendering, order in folder.order.items():
                told = [folder.statements[stmt]["slots"] for stmt in order]
                assert not [
                    s for s in told if all(s.get(k) == slots[k] for k in ("place", "role", "verb"))
                ], rendering
    assert asked == 3


# --- 질문 틀 ----------------------------------------------------------------------------


def _template_number(folder: Folder, item) -> int:
    """문항의 글이 그 꼴의 질문 틀 여섯 가운데 몇째로 쓴 것인가."""
    query, bank = folder.basis[item.item_id].query, banks.bank("dev")
    texts = [render_question(**query, bank=bank, variant=n).text for n in range(TEMPLATES)]
    return texts.index(item.question)


def test_templates_do_not_tell_the_ask_backs_or_the_place_of_the_answer(worlds):  # noqa: F811
    asked, places = set(), defaultdict(set)
    for folder in worlds.values():
        for item in folder.items:
            number = _template_number(folder, item)
            if item.answerable:
                places[number].add(item.options.index(item.gold))
            else:
                asked.add(number)
    assert asked == set(range(TEMPLATES))
    assert places == {number: {0, 1, 2, 3} for number in range(TEMPLATES)}

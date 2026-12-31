"""재생, 정답, 근거, 오답 유형, 식별 가능성(L12).

예시 세계의 기대값은 data-examples §1.2와 §2.2에서 손으로 옮겼다. 새로 쓴 문항 넷(F1-q6, F2-q4,
F2-q5, F2-q6)의 셈은 tests/contract/test_mini_worlds.py에 있다. 그 밖의 기대값은 작은 문장 열을 손으로
풀어 적은 것이다.
"""

from __future__ import annotations

import pytest

from fcl.bench.data import identify, replay
from fcl.bench.data.replay import AmbiguousAnswer, ReplayError, WorldState
from fcl.contracts import files, vocab
from fcl.contracts.files import Nearest
from tests.contract import mini_worlds

HOLD = "not stated"

# 문항 → (세계, 하위유형, slot). 질문 글에서 옮겼다.
QUESTIONS = {
    "F1-q1": ("ex-f1", "r-inst",
              {"place": "Ormic", "person": "Dravik", "verb": "blenk", "thing": "drell"}),
    "F1-q2": ("ex-f1", "c-bridge-role",
              {"place": "Vell", "person": "Perrik", "verb": "zorp", "thing": "vosk"}),
    "F1-q3": ("ex-f1", "v-rule",
              {"place": "Vell", "role": "keeper", "verb": "blenk", "thing": "drell"}),
    "F1-q3b": ("ex-f1", "v-bind", {"place": "Vell", "person": "Wenlo"}),
    "F1-q4": ("ex-f1", "t-new-entities",
              {"place": "Ormic", "person": "Mirando", "role": "keeper", "verb": "zorp",
               "thing": "quaf"}),
    "F1-q5": ("ex-f1", "u3",
              {"place": "Ormic", "person": "Ilvena", "role": "courier", "verb": "zorp",
               "thing": "plink"}),
    "F1-q6": ("ex-f1", "u2",
              {"place": "Ormic", "person": "Perrik", "verb": "blenk", "thing": "vosk"}),
    "F2-q1": ("ex-f2", "r-edge", {"person": "Quenli"}),
    "F2-q2": ("ex-f2", "c-chain", {"person": "Raskel"}),
    "F2-q3": ("ex-f2", "v-rewire", {"person": "Pelun"}),
    "F2-q4": ("ex-f2", "t-premise", {"person": "Wibu", "superior": "Raskel"}),
    "F2-q5": ("ex-f2", "u1-far", {"person": "Fenn", "superior": "Vorrel"}),
    "F2-q6": ("ex-f2", "u1-near", {"person": "Pelon", "superior": "Kesan"}),
}  # fmt: skip
GOLD = {
    "F1-q1": "sank", "F1-q2": "shrank", "F1-q3": "froze", "F1-q3b": "courier",
    "F1-q4": "glowed", "F1-q5": HOLD, "F1-q6": HOLD,
    "F2-q1": "Hobrek", "F2-q2": "teal", "F2-q3": "violet", "F2-q4": "teal",
    "F2-q5": HOLD, "F2-q6": HOLD,
}  # fmt: skip
ANSWERABLE = [name for name, gold in GOLD.items() if gold != HOLD]
# 선택지 유형(정답과 not stated 제외). lure-head는 lure-context다. neutral은 지도에 없어야 한다.
OPTIONS = {
    "F1-q1": {"glowed": "lure-context", "bloomed": None, "drifted": None},
    "F1-q2": {"glowed": "lure-context", "rang": "lure-role", "bloomed": None},
    "F1-q3": {"glowed": "stale", "sank": "lure-context", "split": "lure-role"},
    "F1-q3b": {"keeper": "stale", "warden": None, "miller": None},
    "F1-q4": {"shrank": "lure-context", "sank": "lure-cell", "bloomed": None},
    # glowed는 Ormic의 (keeper, zorp)다. 문서는 neutral로 적었지만 같은 장소, 같은 동사의 다른 직책이다
    "F1-q5": {"rang": "lure-nearest", "split": "lure-nearest", "glowed": "lure-role",
              "bloomed": None},
    "F1-q6": {"froze": "lure-nearest", "glowed": "lure-nearest", "rang": "lure-role",
              "bloomed": None},
    "F2-q1": {"Dexil": "lure-context", "Raskel": "lure-inverse", "Sunel": None},
    "F2-q2": {"ochre": "lure-context", "violet": "lure-value", "umber": None},
    "F2-q3": {"ochre": "stale", "teal": "lure-context", "umber": None},
    "F2-q4": {"ochre": "lure-memory", "violet": "lure-memory", "umber": None},
    "F2-q5": {"ochre": "lure-context", "violet": "lure-context", "teal": None, "umber": None},
    "F2-q6": {"violet": "lure-nearest", "ochre": "lure-nearest", "teal": None, "umber": None},
}  # fmt: skip
NEAREST = {
    "F1-q5": Nearest("cell", "Vell", "rang"),
    "F1-q6": Nearest("context", "Vell", "froze", ("glowed",)),
    "F2-q5": None,
    "F2-q6": Nearest("entity", "Pelun", "violet", ("ochre",)),
}
# 근거 조각. 손으로 유도했다. F2의 관측에서 규칙은 p03(T05)과 p04(T06)이고, 그 풀이는 T05에
# T02(p01)와 T01(p01), T06에 T03(p02), T02, T01이 든다.
PIECES = {
    "F1-q1": (["o09"], ["d2"]),
    "F1-q2": (["o05", "o07"], ["d1"]),
    "F1-q3": (["o14"], ["d3"]),
    "F1-q3b": (["o13"], ["d3"]),
    "F1-q4": (["o10"], ["d2"]),
    "F2-q1": (["p06"], ["e2"]),
    "F2-q2": (["p01", "p02", "p03", "p04", "p05", "p06"], ["e2"]),
    # 답: T03(p02) T11(p08) T04(p02)
    "F2-q3": (["p01", "p02", "p03", "p04", "p08"], ["e1", "e3"]),
    # 답은 F2-q2와 같은 보고선이다: Raskel(T09) → Quenli(T08) → Hobrek teal(T07)
    "F2-q4": (["p01", "p02", "p03", "p04", "p05", "p06"], ["e2"]),
}
# 문장 단위의 근거: (관측, 문서). 문서에서는 규칙표 칸을 진술한 문장이 사례보다 먼저다.
STATEMENTS = {
    "F1-q1": ({"S10"}, {"S10"}),
    "F1-q2": ({"S08", "S06"}, {"S08", "C02"}),
    "F1-q3": ({"S16"}, {"S16"}),
    "F1-q3b": ({"S15"}, {"S15"}),
    "F1-q4": ({"S11"}, {"C06"}),
    "F2-q1": ({"T08"}, {"T08"}),
    "F2-q2": ({"T07", "T08", "T09", "T05", "T06", "T01", "T02", "T03"},
              {"T07", "T08", "T09", "T-rule"}),
    "F2-q3": ({"T03", "T11", "T04", "T05", "T06", "T01", "T02"}, {"T03", "T11", "T04", "T-rule"}),
    "F2-q4": ({"T07", "T08", "T09", "T05", "T06", "T01", "T02", "T03"},
              {"T07", "T08", "T09", "T-rule"}),
}  # fmt: skip


@pytest.fixture(scope="module")
def worlds(tmp_path_factory):
    """세계 → (문장 {id: 문장}, 렌더링 → [(조각 id, 문장 id들)])."""
    found = {}
    writers = {"ex-f1": mini_worlds.write_ex_f1, "ex-f2": mini_worlds.write_ex_f2}
    for name, write in writers.items():
        root = tmp_path_factory.mktemp(name)
        write(root)
        world = files.read_world(root / files.WORLD_FILE)
        labels = files.read_piece_labels(root / files.PIECES_FILE)
        found[name] = (
            {statement["stmt"]: statement for statement in world["statements"]},
            {
                rendering: [
                    (label["piece_id"], label["stmts"])
                    for label in labels
                    if label["rendering"] == rendering
                ]
                for rendering in vocab.RENDERINGS
            },
        )
    return found


def _stream(worlds, world, rendering):
    statements, pieces = worlds[world]
    return [statements[stmt] for _, inside in pieces[rendering] for stmt in inside]


# --- 예시 13문항 --------------------------------------------------------------------


@pytest.mark.parametrize("rendering", vocab.RENDERINGS)
@pytest.mark.parametrize("item", QUESTIONS)
def test_answers_are_the_documents(worlds, item, rendering):
    world, subtype, slots = QUESTIONS[item]
    state = WorldState.replay(_stream(worlds, world, rendering))
    assert replay.answer(subtype, slots, state) == GOLD[item]


@pytest.mark.parametrize("item", QUESTIONS)
def test_lures_are_the_documents_option_types(worlds, item):
    world, subtype, slots = QUESTIONS[item]
    state = WorldState.replay(_stream(worlds, world, "obs"))
    found = replay.lures(subtype, slots, state)
    assert {value: found.get(value) for value in OPTIONS[item]} == OPTIONS[item]
    assert GOLD[item] not in found
    assert set(found.values()) <= set(vocab.WRONG_TYPES)


@pytest.mark.parametrize("item", NEAREST)
def test_nearest_of_unknown_items(worlds, item):
    world, subtype, slots = QUESTIONS[item]
    state = WorldState.replay(_stream(worlds, world, "obs"))
    assert replay.nearest(subtype, slots, state) == NEAREST[item]


@pytest.mark.parametrize("item", ANSWERABLE)
def test_evidence_of_the_examples(worlds, item):
    world, subtype, slots = QUESTIONS[item]
    statements, pieces = worlds[world]
    for index, rendering in enumerate(("obs", "doc")):
        state = WorldState.replay(_stream(worlds, world, rendering))
        assert set(replay.resolve(subtype, slots, state).evidence) == STATEMENTS[item][index]
        found = identify.item_pieces(subtype, slots, statements, pieces[rendering])
        assert list(found) == PIECES[item][index], rendering


def test_superseded_statements_of_the_examples(worlds):
    """F1-q3은 옛 규칙을 보인 문장 전부, F1-q3b는 S03, F2-q3은 고쳐진 보고선 T02다."""
    expected = {
        ("F1-q3", "obs"): ("S04", "S14"), ("F1-q3", "doc"): ("C01", "S04", "S14"),
        ("F1-q3b", "obs"): ("S03",), ("F2-q3", "obs"): ("T02",), ("F1-q1", "obs"): (),
    }  # fmt: skip
    for (item, rendering), stmts in expected.items():
        world, subtype, slots = QUESTIONS[item]
        state = WorldState.replay(_stream(worlds, world, rendering))
        assert replay.resolve(subtype, slots, state).superseded == stmts


def test_unknown_items_have_no_evidence(worlds):
    for item in GOLD.keys() - set(ANSWERABLE):
        world, subtype, slots = QUESTIONS[item]
        statements, pieces = worlds[world]
        assert identify.item_pieces(subtype, slots, statements, pieces["obs"]) == ()


# --- 식별 가능성 (L12) ---------------------------------------------------------------


@pytest.mark.parametrize("rendering", vocab.RENDERINGS)
@pytest.mark.parametrize("item", ANSWERABLE)
def test_evidence_decides_the_answer_and_nothing_can_be_left_out(worlds, item, rendering):
    world, subtype, slots = QUESTIONS[item]
    stream = _stream(worlds, world, rendering)
    evidence = STATEMENTS[item][vocab.RENDERINGS.index(rendering)]
    whole = identify.identify(subtype, slots, stream, evidence, gold=GOLD[item])
    assert whole == identify.Identified(None, GOLD[item], GOLD[item])
    for left_out in evidence:
        less = identify.identify(subtype, slots, stream, evidence - {left_out}, gold=GOLD[item])
        assert not less.ok, left_out


def test_items_with_two_answers_are_ambiguous(worlds):
    stream = _stream(worlds, "ex-f1", "obs")
    _, subtype, slots = QUESTIONS["F1-q2"]
    # 같은 칸을 보이는 다른 결과: 모순이다
    other = _s("X1", "CELL", place="Vell", role="keeper", verb="zorp", outcome="rang")
    found = identify.identify(subtype, slots, [*stream, other], {"S08", "S06", "X1"})
    assert found.reason == "conflict"
    # 근거끼리는 맞지만 전체에서는 Perrik이 두 장소에 있어 장소 없는 질문의 답이 둘이다
    twice = _s("X2", "BIND", place="Ormic", person="Perrik", role="keeper")
    asked = {"person": "Perrik", "verb": "zorp", "thing": "vosk"}
    assert identify.identify("c-bridge-place", asked, stream, {"S08", "S06"}).ok
    found = identify.identify("c-bridge-place", asked, [*stream, twice], {"S08", "S06"})
    assert found.reason == "conflict"
    # 문항에 적힌 정답이 다르다
    found = identify.identify(subtype, slots, stream, {"S08", "S06"}, gold="rang")
    assert found.reason == "mismatch"


def test_evidence_that_does_not_settle_the_answer_is_undetermined(worlds):
    """근거가 모자란 것(모순도, 다른 답도 아니다)."""
    stream = _stream(worlds, "ex-f1", "obs")
    _, subtype, slots = QUESTIONS["F1-q2"]
    assert identify.identify(subtype, slots, stream, {"S08", "S06"}).ok
    # 직책(S08)만으로는 그 직책의 칸을 모른다. 전체로는 shrank다
    found = identify.identify(subtype, slots, stream, {"S08"}, gold="shrank")
    assert found == identify.Identified("undetermined", None, "shrank")


def test_identify_takes_answerable_items_and_known_statements(worlds):
    stream = _stream(worlds, "ex-f1", "obs")
    with pytest.raises(ValueError, match="answerable"):
        identify.identify("u3", QUESTIONS["F1-q5"][2], stream, set())
    with pytest.raises(ValueError, match="S99"):
        identify.identify("r-inst", QUESTIONS["F1-q1"][2], stream, {"S99"})


def test_evidence_survives_a_revision_that_it_does_not_name():
    """처음 보고선은 규칙의 풀이에, 마지막 수정은 답에 쓰인다. 사이의 수정은 근거가 아니다."""
    stream = [
        *_HOUSE,
        _s("D1", "DERIVED", place="Sarn", person="Boskin", color="ochre", site="gate"),
        _s("D2", "DERIVED", place="Sarn", person="Cyrrel", color="ochre", site="gate"),
        _rewire("R1", "Aldren", "Dimora"),
        _rewire("R2", "Dimora", "Edwint"),
    ]
    found = replay.resolve("v-rewire", {"person": "Boskin"}, WorldState.replay(stream))
    assert found.value == "jade"
    assert set(found.evidence) == {"H1", "E1", "E2", "D1", "D2", "E4", "R2"}
    assert identify.identify("v-rewire", {"person": "Boskin"}, stream, found.evidence).ok


# --- 재생 규칙 ------------------------------------------------------------------------


def _s(stmt, kind, **slots):
    return {"stmt": stmt, "kind": kind, "context": "c1", "day": None, "slots": slots}


def _edge(stmt, person, superior, own=None):
    return _s(stmt, "EDGE", place="Sarn", person=person, superior=superior, own_color=own)


# Aldren(ochre) ← Boskin ← Cyrrel, Aldren ← Dimora(violet), Aldren ← Edwint(jade)
_HOUSE = [
    _s("H1", "HEAD", place="Sarn", person="Aldren", color="ochre"),
    _edge("E1", "Boskin", "Aldren"),
    _edge("E2", "Cyrrel", "Boskin"),
    _edge("E3", "Dimora", "Aldren", "violet"),
    _edge("E4", "Edwint", "Aldren", "jade"),
]


def _rewire(stmt, old, new):
    """Boskin의 재배선."""
    return _s(
        stmt, "REV-EDGE", place="Sarn", person="Boskin", old_superior=old, new_superior=new
    )  # fmt: skip


_RULE = {"stmt": "R", "kind": "RULE-INHERIT", "context": None, "day": None, "slots": {}}


def _worn(stmt, person, color):
    return _s(stmt, "DERIVED", place="Sarn", person=person, color=color, site="gate")


def _color(state, person):
    return replay.answer("c-chain", {"person": person}, state)


def test_the_rule_is_revealed_by_two_different_members():
    state = WorldState.replay(_HOUSE)
    assert _color(state, "Cyrrel") == HOLD
    assert _color(state, "Dimora") == "violet"  # 자기 badge는 문장이 직접 말한다
    for statement, revealed in (
        (_worn("D0", "Aldren", "ochre"), False),  # head는 세지 않는다
        (_worn("D1", "Boskin", "ochre"), False),
        (_worn("D2", "Boskin", "ochre"), False),  # 같은 사람은 한 번이다
        (_worn("D3", "Cyrrel", "ochre"), True),
    ):
        state.apply(statement)
        assert state.rule_revealed is revealed, statement["stmt"]
    assert set(state.rule_source()) == {"D1", "E1", "H1", "D3", "E2"}
    state.apply(_RULE)  # 진술되면 규칙 문장이 파생 값 두 건을 대신한다
    assert state.rule_source() == ("R",)


def test_members_with_their_own_badge_do_not_show_the_rule():
    """자기 badge를 가진 사람의 파생 값은 그 badge를 되풀이할 뿐이라 규칙의 증거가 아니다."""
    state = WorldState.replay(_HOUSE)
    for statement in (_worn("D1", "Dimora", "violet"), _worn("D2", "Edwint", "jade")):
        assert state.entails(statement)  # 규칙이 드러나기 전에도 이미 정해진 값이다
        state.apply(statement)
    assert not state.rule_revealed
    assert state.rule_source() == ()
    assert _color(state, "Cyrrel") == HOLD
    # 상속받는 두 사람의 파생 값은 규칙을 드러낸다
    for statement in (_worn("D3", "Boskin", "ochre"), _worn("D4", "Cyrrel", "ochre")):
        assert not state.entails(statement)
        state.apply(statement)
    assert state.rule_revealed
    assert set(state.rule_source()) == {"D3", "E1", "H1", "D4", "E2"}


def test_one_inheriting_member_and_one_own_badge_are_not_two_examples():
    state = WorldState.replay(
        [*_HOUSE, _worn("D1", "Boskin", "ochre"), _worn("D2", "Dimora", "violet")]
    )
    assert not state.rule_revealed
    # Dimora가 badge를 반납하면 그때부터는 상속받는 구성원이다
    state.apply(_s("R1", "REV-OWN", place="Sarn", person="Dimora", old_color="violet",
                   new_color=None))  # fmt: skip
    assert not state.entails(_worn("D3", "Dimora", "ochre"))
    state.apply(_worn("D3", "Dimora", "ochre"))
    assert state.rule_revealed


def test_a_stated_rule_needs_no_examples():
    state = WorldState.replay([_RULE, *_HOUSE])
    assert _color(state, "Cyrrel") == "ochre"
    assert set(replay.resolve("c-chain", {"person": "Cyrrel"}, state).evidence) == {
        "R", "E2", "E1", "H1",
    }  # fmt: skip


def test_an_unexplained_badge_does_not_reveal_the_rule():
    state = WorldState.replay([_HOUSE[0], _HOUSE[2], _worn("D1", "Cyrrel", "ochre")])
    state.apply(_worn("D2", "Boskin", "ochre"))
    assert not state.rule_revealed
    assert replay.answer("c-chain", {"person": "Cyrrel"}, state) == "ochre"  # 직접 보인 값
    assert replay.resolve("c-chain", {"person": "Cyrrel"}, state).evidence == ("D1",)


@pytest.mark.parametrize(
    "bad",
    [
        _edge("X", "Boskin", "Dimora"),
        _s("X", "OWN", place="Sarn", person="Dimora", color="teal"),
        _worn("X", "Cyrrel", "violet"),
        _rewire("X", "Dimora", "Edwint"),
        _rewire("X", "Aldren", "Cyrrel"),
        _s("X", "REV-OWN", place="Sarn", person="Dimora", old_color="teal", new_color="coral"),
        _s("X", "ANTI", place="Sarn", about="color", old_value="ochre", person="Boskin", role=None,
           verb=None),
    ],
    ids=["edge", "own", "derived", "old-superior", "loop", "old-color", "anti-too-early"],
)  # fmt: skip
def test_contradictions_are_rejected(bad):
    state = WorldState.replay([_RULE, *_HOUSE])
    assert not state.entails(bad)
    with pytest.raises(ReplayError):
        state.apply(bad)


def test_an_old_inherited_badge_is_known_only_with_the_rule():
    """옛 값의 재언급은 그 값을 알 수 있었을 때만 이미 정해진 것이다."""

    def recalled(stmt, person, color):
        return _s(stmt, "ANTI", place="Sarn", about="color", old_value=color, person=person,
                  role=None, verb=None)  # fmt: skip

    state = WorldState.replay([*_HOUSE, _rewire("R1", "Aldren", "Dimora")])
    assert not state.entails(recalled("A1", "Cyrrel", "ochre"))
    state.apply(_RULE)
    assert state.entails(recalled("A1", "Cyrrel", "ochre"))
    assert not state.entails(recalled("A2", "Cyrrel", "teal"))
    # 문장이 직접 보인 옛 값은 규칙이 없어도 안다
    shown = [*_HOUSE, _worn("D1", "Cyrrel", "ochre"), _rewire("R1", "Aldren", "Dimora")]
    assert WorldState.replay(shown).entails(recalled("A1", "Cyrrel", "ochre"))


def test_an_instance_must_fit_the_binding_and_the_table():
    base = [_s("B", "BIND", place="Vell", person="Aldren", role="keeper"),
            _s("I", "INST", place="Vell", person="Aldren", role="keeper", verb="blenk",
               thing="drell", outcome="glowed", restate=False)]  # fmt: skip
    state = WorldState.replay(base)
    good = {**base[1]["slots"], "thing": "vosk"}
    assert state.entails(_s("J", "INST", **good))
    for change in ({"role": "courier"}, {"outcome": "sank"}):
        with pytest.raises(ReplayError):
            WorldState.replay([*base, _s("J", "INST", **{**good, **change})])


# --- 하위유형 19개 --------------------------------------------------------------------

# Vell(keeper·courier)과 Ormic(keeper·courier). Ormic의 (courier, zorp)는 나오지 않는다.
# Torvane(Vell)과 Torvone(Ormic)은 근접 이름이다.
_HALLS = [
    ("Vell", (("Torvane", "keeper"), ("Kelmira", "courier"), ("Perrik", "keeper")),
     {("keeper", "blenk"): "glowed", ("keeper", "zorp"): "shrank",
      ("courier", "blenk"): "split", ("courier", "zorp"): "rang"}),
    ("Ormic", (("Dravik", "keeper"), ("Ilvena", "courier"), ("Torvone", "courier")),
     {("keeper", "blenk"): "sank", ("keeper", "zorp"): "glowed",
      ("courier", "blenk"): "dimmed"}),
]  # fmt: skip


def _hall_statements():
    found = []
    for place, people, table in _HALLS:
        for person, role in people:
            found.append(_s(f"b-{person}", "BIND", place=place, person=person, role=role))
        actors = {role: person for person, role in reversed(people)}
        for (role, verb), outcome in table.items():
            found.append(
                _s(f"i-{place}-{role}-{verb}", "INST", place=place, person=actors[role],
                   role=role, verb=verb, thing="drell", outcome=outcome, restate=False)
            )  # fmt: skip
    return found


# 두 집. Jonbar의 집은 teal이고, Cyrrel과 가까운 이름 Cyrrol은 자기 coral을 가진다.
_HOUSES = [
    _RULE,
    *_HOUSE,
    _s("J1", "HEAD", place="Jule", person="Jonbar", color="teal"),
    _s("J2", "EDGE", place="Jule", person="Cyrrol", superior="Jonbar", own_color="coral"),
]
_EVENT = {"verb": "blenk", "thing": "drell"}

# 하위유형 → (문장, slot, 값 영역, 정답, 오답 유형 지도 전부). 손으로 풀었다.
CASES = {
    "r-inst": (
        [], {"place": "Vell", "person": "Torvane", **_EVENT}, None, "glowed",
        # Ormic의 (keeper, blenk), Vell의 (courier, blenk), Vell의 zorp 둘
        {"sank": "lure-context", "split": "lure-role", "shrank": "lure-cell",
         "rang": "lure-cell"},
    ),
    "r-bind": ([], {"place": "Vell", "person": "Perrik"}, None, "keeper",
               {"courier": "lure-role"}),
    "r-edge": ([], {"person": "Boskin"}, None, "Aldren",
               {"Cyrrel": "lure-inverse", "Jonbar": "lure-context"}),
    "r-own": ([], {"person": "Dimora"}, None, "violet", {"teal": "lure-context"}),
    "c-bridge-role": (
        [], {"place": "Vell", "person": "Perrik", **_EVENT}, None, "glowed",
        {"sank": "lure-context", "split": "lure-role", "shrank": "lure-cell",
         "rang": "lure-cell", "dimmed": "lure-value"},
    ),
    "c-bridge-place": (
        # 근접 이름 Torvone은 Ormic의 courier라 dimmed다
        [], {"person": "Torvane", **_EVENT}, None, "glowed",
        {"dimmed": "lure-surface", "sank": "lure-context", "split": "lure-role",
         "shrank": "lure-cell", "rang": "lure-cell"},
    ),
    "c-chain": (
        [], {"person": "Cyrrel"}, None, "ochre",
        {"coral": "lure-surface", "teal": "lure-context", "violet": "lure-value",
         "jade": "lure-value"},
    ),
    "v-bind": (
        [_s("R1", "REV-BIND", place="Vell", person="Perrik", old_role="keeper",
            new_role="courier", mode="explicit"),
         _s("R2", "REV-BIND", place="Vell", person="Perrik", old_role="courier",
            new_role="warden", mode="implicit")],
        {"place": "Vell", "person": "Perrik"}, None, "warden",
        {"keeper": "stale", "courier": "stale"},
    ),
    "v-rule": (
        [_s("R1", "REV-CELL", place="Vell", role="keeper", verb="blenk", old_outcome="glowed",
            new_outcome="froze"),
         _s("R2", "REV-CELL", place="Vell", role="keeper", verb="blenk", old_outcome="froze",
            new_outcome="hummed")],
        {"place": "Vell", "role": "keeper", **_EVENT}, None, "hummed",
        {"glowed": "stale", "froze": "stale", "sank": "lure-context", "split": "lure-role",
         "shrank": "lure-cell", "rang": "lure-cell"},
    ),
    "v-rewire": (
        # Boskin이 Dimora로, 다시 Edwint로 옮긴다. 하위 구성원 Cyrrel의 값은 ochre → violet → jade
        [_rewire("R1", "Aldren", "Dimora"),
         _rewire("R2", "Dimora", "Edwint")],
        {"person": "Cyrrel"}, None, "jade",
        {"ochre": "stale", "violet": "stale", "teal": "lure-context"},
    ),
    "v-own": (
        # Dimora가 violet을 slate로 바꿨다가 반납한다. 상속으로 돌아가 Aldren의 ochre다
        [_s("R1", "REV-OWN", place="Sarn", person="Dimora", old_color="violet", new_color="slate"),
         _s("R2", "REV-OWN", place="Sarn", person="Dimora", old_color="slate", new_color=None)],
        {"person": "Dimora"}, None, "ochre",
        {"violet": "stale", "slate": "stale", "teal": "lure-context"},
    ),
    "t-new-entities": (
        [], {"place": "Vell", "person": "Mirando", "role": "courier", "verb": "zorp",
             "thing": "quaf"}, None, "rang",
        {"shrank": "lure-role", "glowed": "lure-cell", "split": "lure-cell"},
    ),
    "t-premise": (
        # Cyrrel → Boskin → Aldren(ochre). 그 집의 다른 색은 violet, jade이고 나머지는 Jule의 색이다
        [], {"person": "Wibu", "superior": "Cyrrel"}, None, "ochre",
        {"violet": "lure-context", "jade": "lure-context", "teal": "lure-memory",
         "coral": "lure-memory"},
    ),
    "t-override": (
        # Dimora는 제 violet이 있다. 보고선만 따라가면 Aldren의 ochre다
        [], {"person": "Wibu", "superior": "Dimora"}, None, "violet",
        {"ochre": "lure-context", "jade": "lure-context", "teal": "lure-memory",
         "coral": "lure-memory"},
    ),
    "u1-far": (
        # Vorrel이 누구에게 보고하는지 나오지 않는다. 아랫사람 Kesan의 집이 Vorrel의 집이다
        [_edge("G1", "Kesan", "Vorrel")], {"person": "Quorrin", "superior": "Vorrel"}, None, HOLD,
        {"ochre": "lure-context", "violet": "lure-context", "jade": "lure-context"},
    ),
    "u1-near": (
        # Boskan에 가까운 이름은 Boskin(ochre)이다. 전제의 윗사람은 새 사람의 것이다
        [_edge("G1", "Kesan", "Vorrel")], {"person": "Boskan", "superior": "Kesan"}, None, HOLD,
        {"ochre": "lure-nearest", "violet": "lure-context", "jade": "lure-context"},
    ),
    "u2": ([], {"place": "Ormic", "person": "Perrik"}, None, HOLD,
           {"keeper": "lure-nearest", "courier": "lure-role"}),
    "u3": (
        # 같은 칸의 Vell 값 rang, 같은 직책의 다른 칸 split(Vell)과 dimmed(Ormic). Ormic의 나머지 칸은
        # 같은 동사의 (keeper, zorp) glowed와 다른 동사의 (keeper, blenk) sank다
        [], {"place": "Ormic", "person": "Ilvena", "verb": "zorp", "thing": "drell"}, None, HOLD,
        {"rang": "lure-nearest", "split": "lure-nearest", "dimmed": "lure-nearest",
         "glowed": "lure-role", "sank": "lure-cell"},
    ),
    # Boskin의 윗사람 Aldren과 아랫사람 Cyrrel, 다른 집의 head Jonbar
    "u4": ([], {"person": "Boskin"}, None, HOLD,
           {"Aldren": "lure-context", "Cyrrel": "lure-context", "Jonbar": "lure-context"}),
}  # fmt: skip


def test_every_subtype_has_a_case():
    assert set(CASES) == set(vocab.SUBTYPES) and len(CASES) == 19


@pytest.mark.parametrize("subtype", CASES)
def test_answer_and_lures_of_each_subtype(subtype):
    revisions, slots, domain, gold, types = CASES[subtype]
    state = WorldState.replay([*_hall_statements(), *_HOUSES, *revisions])
    assert replay.answer(subtype, slots, state, domain) == gold
    assert replay.lures(subtype, slots, state, domain) == types


def test_a_broken_line_asked_directly_has_no_nearest():
    """F2의 u3: 아는 사람의 badge(둘 다)와 윗사람(위의 사람만). 오답은 그 집의 색이 먼저다."""
    state = WorldState.replay([*_HOUSES, _edge("G1", "Kesan", "Vorrel")])
    house = {"ochre": "lure-context", "violet": "lure-context", "jade": "lure-context"}
    for person in ("Vorrel", "Kesan"):
        asked = {"person": person}
        assert replay.answer("u3", asked, state, "color") == HOLD
        assert replay.nearest("u3", asked, state, "color") is None
        found = replay.lures("u3", asked, state, "color")
        assert list(found.items())[:3] == list(house.items()) and found["teal"] == "lure-context"
    assert replay.answer("u3", {"person": "Vorrel"}, state, "person") == HOLD
    assert replay.answer("u3", {"person": "Kesan"}, state, "person") == "Vorrel"


def test_badge_changes_name_the_sentence_that_changed_each_badge():
    """ochre인 head가 violet이 된 뒤 Boskin이 violet인 Dimora에게 옮긴다: 두 번째는 바꾼 것이 없다."""
    own = _s("R1", "REV-OWN", place="Sarn", person="Aldren", old_color="ochre", new_color="violet")
    state = WorldState.replay([_RULE, *_HOUSE, own, _rewire("R2", "Aldren", "Dimora")])
    assert state.badge_changes == {"Aldren": ["R1"], "Boskin": ["R1"], "Cyrrel": ["R1"]}
    other = WorldState.replay([_RULE, *_HOUSE, own, _rewire("R2", "Aldren", "Edwint")])
    assert other.badge_changes == {
        "Aldren": ["R1"], "Boskin": ["R1", "R2"], "Cyrrel": ["R1", "R2"],
    }  # fmt: skip


def test_nearest_of_an_asked_context():
    state = WorldState.replay(_hall_statements())
    slots = {"place": "Ormic", "person": "Perrik"}
    assert replay.nearest("u2", slots, state) == Nearest("context", "Vell", "keeper")
    event = {**slots, "verb": "blenk", "thing": "drell"}
    assert replay.nearest("u2", event, state) == Nearest("context", "Vell", "glowed")


def test_the_source_of_the_nearest_value(worlds):
    """nearest의 지금 값을 정한 문장(고친 문장이면 그것). 값은 문서의 nearest를 따른다."""
    expected = {
        "F1-q5": ("rang", {"S05"}),  # Vell의 (courier, zorp)를 보인 사례
        # Perrik의 Vell에서의 직책과, 그 직책의 blenk 칸을 고친 문장
        "F1-q6": ("froze", {"S08", "S16"}),
        "F2-q6": ("violet", STATEMENTS["F2-q3"][0]),  # Pelun의 badge의 근거와 같다
        "F2-q5": (None, set()),  # 가장 가까운 것이 없다
    }
    for item, (value, stmts) in expected.items():
        world, subtype, slots = QUESTIONS[item]
        state = WorldState.replay(_stream(worlds, world, "obs"))
        found = replay.nearest_source(subtype, slots, state)
        assert (found.value, set(found.evidence)) == (value, stmts), item


def test_an_event_with_two_outcomes_is_ambiguous():
    revised = [
        *_hall_statements(),
        _s("R1", "REV-CELL", place="Vell", role="keeper", verb="blenk", old_outcome="glowed",
           new_outcome="froze"),
    ]  # fmt: skip
    slots = {"place": "Vell", "person": "Torvane", **_EVENT}
    # 일어난 일은 규칙이 바뀌어도 그대로다
    assert replay.answer("r-inst", slots, WorldState.replay(revised)) == "glowed"
    again = _s("I2", "INST", **slots, role="keeper", outcome="froze", restate=False)
    with pytest.raises(AmbiguousAnswer):
        replay.answer("r-inst", slots, WorldState.replay([*revised, again]))


def test_a_question_needs_the_slots_of_its_subtype():
    with pytest.raises(ValueError, match="slots"):
        replay.answer("r-edge", {"place": "Vell"}, WorldState())

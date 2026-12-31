"""조각의 정답 표지(schema 단위, context 단위)와 보조 표지.

관측 조각의 schema 단위 표지와 delta는 data-examples §1.1과 §2.1의 표를 손으로 옮긴 것이다. 경계
표지는 vocab의 정의를 따른다: 문서의 표가 switch로 적은 o15와 p11은 앞에 나온 context로 돌아가므로
return이다. context 단위 표지는 docs/18 §3.9의 규칙으로 손으로 유도했다(유도는
`tests/contract/mini_worlds.py`의 머리에 있다).
"""

from __future__ import annotations

import pytest

from fcl.bench.data import labels
from fcl.contracts import files, vocab
from tests.contract import mini_worlds

_CASE = {"F": "form", "A": "accommodate", "S": "assimilate", "N": "none"}
_BOUNDARY = {"o": "open", "s": "switch", "r": "return", "-": "none"}
# 조각 순서대로: schema 단위, context 단위, 경계, delta
OBS = {
    "ex-f1": (
        "FFFAAAAFFFASAAN",
        "FAAAAAAFAAASAAN",
        "o------s---r--r",
        "new_fact new_fact new_cell new_cell new_cell new_cell new_fact new_fact new_cell "
        "new_cell new_fact+new_cell restate revise(bind) revise(cell) neutral",
    ),
    "ex-f2": (
        "FFFAAASASSN",
        "FAAAFAAASSN",
        "o---s--r--r",
        # p02에는 끊긴 보고선(EDGE)과 그 윗사람을 부르는 중립 문장이 함께 있다
        "new_fact new_fact+neutral derived derived new_fact new_fact derived revise(edge) derived "
        "anti neutral",
    ),
}
# 조각 표의 수(data-examples의 요약): form, accommodate, assimilate, none
COUNTS = {"ex-f1": (6, 7, 1, 1), "ex-f2": (3, 4, 3, 1)}


@pytest.fixture(scope="module")
def worlds(tmp_path_factory):
    """세계 → (world 레코드, 렌더링 → (조각, 손으로 만든 표지))."""
    found = {}
    writers = {"ex-f1": mini_worlds.write_ex_f1, "ex-f2": mini_worlds.write_ex_f2}
    for name, write in writers.items():
        root = tmp_path_factory.mktemp(name)
        write(root)
        given = files.read_piece_labels(root / files.PIECES_FILE)
        found[name] = (
            files.read_world(root / files.WORLD_FILE),
            {
                rendering: (
                    files.read_stream(root / files.STREAM_FILES[rendering]),
                    [label for label in given if label["rendering"] == rendering],
                )
                for rendering in vocab.RENDERINGS
            },
        )
    return found


def _label(worlds, name, rendering, **options):
    world, streams = worlds[name]
    pieces, given = streams[rendering]
    parts = [
        [(part["context"], part["stmts"]) for part in label.get("paragraphs", [label])]
        for label in given
    ]
    return labels.label_pieces(world, rendering, pieces, parts, **options)


@pytest.mark.parametrize("name", OBS)
def test_observation_labels_are_the_tables(worlds, name):
    schema, context, boundary, delta = OBS[name]
    found = _label(worlds, name, "obs")
    assert [label["schema_case"] for label in found] == [_CASE[letter] for letter in schema]
    assert [label["context_case"] for label in found] == [_CASE[letter] for letter in context]
    assert [label["boundary"] for label in found] == [_BOUNDARY[letter] for letter in boundary]
    assert ["+".join(label["delta"]) for label in found] == delta.split()
    counts = tuple(sum(label["schema_case"] == case for label in found) for case in vocab.CASES)
    assert counts == COUNTS[name]


@pytest.mark.parametrize("rendering", vocab.RENDERINGS)
@pytest.mark.parametrize("name", OBS)
def test_labels_equal_the_hand_made_world(worlds, name, rendering):
    """문단, 고유명, session_aligned, cue_hard까지 레코드 전체가 같다."""
    assert _label(worlds, name, rendering) == worlds[name][1][rendering][1]


def test_the_form_window_is_a_parameter(worlds):
    """창을 2와 4로 바꾸면 새 규칙표의 셋째, 넷째 조각이 바뀐다."""
    expected = {2: "FFAAAAAFFAASAAN", 4: "FFFFAAAFFFFSAAN"}
    for window, cases in expected.items():
        found = _label(worlds, "ex-f1", "obs", form_window=window)
        assert [label["schema_case"] for label in found] == [_CASE[letter] for letter in cases]


# --- 작은 세계 -----------------------------------------------------------------------


def _s(stmt, kind, context, **slots):
    return {"stmt": stmt, "kind": kind, "context": context, "day": 1, "slots": slots}


def _hall(context, place, schema):
    row = {"role": "keeper", "verb": "blenk", "outcome": "glowed", "hidden": False}
    return {"context": context, "family": "F1", "place": place, "schema": schema, "table": [row]}


def _house(context, place, head):
    member = {"person": head, "superior": None, "own_color": "ochre"}
    return {"context": context, "family": "F2", "place": place, "schema": "F2-inherit",
            "members": [member]}  # fmt: skip


def _run(contexts, stream, rendering="obs"):
    """`stream`은 조각마다의 (context, 문장들)이다. 조각 넷이 한 세션이다."""
    world = {
        "world_id": "w",
        "contexts": contexts,
        "statements": [statement for _, group in stream for statement in group],
    }
    files.check_world(world)
    pieces = [
        files.Piece(f"s{index // 4}", index % 4 + 1, f"p{index}", "text")
        for index in range(len(stream))
    ]
    parts = [[(context, [s["stmt"] for s in group])] for context, group in stream]
    return labels.label_pieces(world, rendering, pieces, parts)


def _bind(stmt, context, place, person):
    return _s(stmt, "BIND", context, place=place, person=person, role="keeper")


def _inst(stmt, context, place, person):
    return _s(stmt, "INST", context, place=place, person=person, role="keeper", verb="blenk",
              thing="drell", outcome="glowed", restate=False)  # fmt: skip


def test_a_copied_table_is_accommodated_and_still_forms_a_context():
    """iso context: 규칙표가 앞 context와 같으면 schema 단위로는 새로 만들 것이 없다."""
    contexts = [_hall("c1", "Vell", "same"), _hall("c2", "Ormic", "same"),
                _hall("c3", "Sarn", "other")]  # fmt: skip
    stream = [
        ("c1", [_bind("a", "c1", "Vell", "Torvane")]),
        ("c2", [_bind("b", "c2", "Ormic", "Dravik")]),
        ("c2", [_inst("c", "c2", "Ormic", "Dravik")]),
        ("c3", [_bind("d", "c3", "Sarn", "Ilvena")]),
    ]
    found = _run(contexts, stream)
    assert [label["schema_case"] for label in found] == ["form", "accommodate", "accommodate",
                                                         "form"]  # fmt: skip
    assert [label["context_case"] for label in found] == ["form", "form", "accommodate", "form"]


def test_the_table_of_a_later_context_does_not_count():
    """먼저 나온 쪽은 form이다. 베낀 쪽이 먼저 나오면 그쪽이 form이다."""
    contexts = [_hall("c1", "Vell", "same"), _hall("c2", "Ormic", "same")]
    stream = [("c2", [_bind("b", "c2", "Ormic", "Dravik")]),
              ("c1", [_bind("a", "c1", "Vell", "Torvane")])]  # fmt: skip
    assert [label["schema_case"] for label in _run(contexts, stream)] == ["form", "accommodate"]


def test_the_highest_case_of_a_piece_and_known_statements():
    contexts = [_hall("c1", "Vell", "x")]
    neutral = _s("n", "NEUTRAL", "c1", place="Vell", person=None)
    stream = [
        ("c1", [_bind("a", "c1", "Vell", "Torvane"), _inst("b", "c1", "Vell", "Torvane")]),
        ("c1", [_bind("c", "c1", "Vell", "Wenlo")]),
        ("c1", [neutral]),
        ("c1", [{**neutral, "stmt": "n2"}, _inst("d", "c1", "Vell", "Torvane")]),
        # 칸은 알지만 Perrik의 직책은 처음 나온다
        ("c1", [_inst("e", "c1", "Vell", "Torvane"), _inst("f", "c1", "Vell", "Perrik")]),
    ]
    found = _run(contexts, stream)
    assert [label["schema_case"] for label in found] == [
        "form", "form", "none", "assimilate", "accommodate",
    ]  # fmt: skip
    assert [label["delta"] for label in found] == [
        ["new_fact", "new_cell"], ["new_fact"], ["neutral"], ["neutral", "restate"],
        ["restate", "new_fact"],
    ]  # fmt: skip


def test_the_inheritance_rule_ends_forming_everywhere_but_counts_per_context():
    """규칙이 드러난 뒤의 새 집은 schema 단위로 조절이다. context 단위에서는 그 집 안에서 드러난
    규칙만 센다: c1에서 규칙이 드러났어도 c2의 첫 파생 값은 조절이다."""

    def edge(stmt, context, place, person, superior):
        return _s(stmt, "EDGE", context, place=place, person=person, superior=superior,
                  own_color=None)  # fmt: skip

    def head(stmt, context, place, person):
        return _s(stmt, "HEAD", context, place=place, person=person, color="ochre")

    def worn(stmt, context, place, person):
        return _s(stmt, "DERIVED", context, place=place, person=person, color="ochre", site="gate")

    stream = [
        ("c1", [head("a", "c1", "Sarn", "Dexil"), edge("b", "c1", "Sarn", "Sunel", "Dexil")]),
        ("c1", [edge("c", "c1", "Sarn", "Pelun", "Sunel"), worn("d", "c1", "Sarn", "Sunel")]),
        ("c1", [worn("e", "c1", "Sarn", "Pelun")]),  # 둘째 증거. 이것까지 form이다
        ("c2", [head("f", "c2", "Jule", "Hobrek")]),
        ("c2", [edge("g", "c2", "Jule", "Quenli", "Hobrek")]),
        ("c2", [worn("h", "c2", "Jule", "Quenli")]),
        ("c1", [worn("i", "c1", "Sarn", "Pelun")]),
    ]
    found = _run([_house("c1", "Sarn", "Dexil"), _house("c2", "Jule", "Hobrek")], stream)
    assert [label["schema_case"] for label in found] == [
        "form", "form", "form", "accommodate", "accommodate", "assimilate", "assimilate",
    ]  # fmt: skip
    assert [label["context_case"] for label in found] == [
        "form", "accommodate", "accommodate", "form", "accommodate", "accommodate", "assimilate",
    ]  # fmt: skip


def test_a_boundary_at_a_session_start_is_aligned():
    contexts = [_hall("c1", "Vell", "x"), _hall("c2", "Ormic", "y")]
    order = ["c1", "c2", "c1", "c1", "c2", "c2"]  # 다섯째 조각이 둘째 세션의 첫 조각이다
    place = {"c1": "Vell", "c2": "Ormic"}
    stream = [
        (context, [_s(f"n{index}", "NEUTRAL", context, place=place[context], person=None)])
        for index, context in enumerate(order)
    ]
    found = _run(contexts, stream)
    assert [label["boundary"] for label in found] == [
        "open", "switch", "return", "none", "return", "none",
    ]  # fmt: skip
    assert [label["session_aligned"] for label in found] == [True, False, False, False, True, False]
    assert not any(label["cue_hard"] for label in found)


def test_proper_nouns_come_in_the_order_of_the_text():
    text = "[Day 3] Sarn house. Mirru answers to Dexil and holds it in Mirru's own right."
    names = ["Dexil", "Mirru", "Sarn", "Mirr", "Pelun"]
    assert labels.proper_nouns(text, names) == ["Sarn", "Mirru", "Dexil"]

"""원자 문장, 관측 조각, 문서, 질문의 렌더링(data-spec §4·§5).

세계는 data-examples의 ex-f1, ex-f2를 손으로 옮긴 `tests/contract/mini_worlds.py`를 쓴다.
"""

from __future__ import annotations

import re

import pytest

from fcl.bench.data import banks, render
from fcl.contracts import files, vocab
from tests.contract import mini_worlds

SPLITS = ("train", "dev", "sealed")
# 글에 그대로 나와야 하는 slot(data-spec §4.1). place는 조각의 머리말과 HEAD 문장에 나온다.
_SURFACE = {
    "BIND": ("person", "role"),
    "CELL": ("role", "verb", "outcome"),
    "INST": ("person", "role", "verb", "thing", "outcome"),
    "REV-BIND": ("person", "old_role", "new_role"),
    "REV-CELL": ("role", "verb", "old_outcome", "new_outcome"),
    "HEAD": ("person", "place", "color"),
    "EDGE": ("person", "superior", "own_color"),
    "OWN": ("person", "color"),
    "DERIVED": ("person", "color", "site"),
    "RULE-INHERIT": (),
    "REV-EDGE": ("person", "old_superior", "new_superior"),
    "REV-OWN": ("person", "old_color", "new_color"),
    "ANTI": ("person", "role", "verb", "old_value"),
    "NEUTRAL": ("person",),
}


def _worlds(tmp_path_factory) -> list[tuple[str, dict]]:
    found = []
    for name, write in (("F1", mini_worlds.write_ex_f1), ("F2", mini_worlds.write_ex_f2)):
        folder = tmp_path_factory.mktemp(name)
        write(folder)
        found.append((name, files.read_world(folder / files.WORLD_FILE)))
    return found


@pytest.fixture(scope="module")
def worlds(tmp_path_factory):
    return dict(_worlds(tmp_path_factory))


def _shows(text: str, name: str, value: str) -> bool:
    """값이 글자 그대로 나오는지. 동사는 -ed, -s, 결과는 과거형이나 원형이 같은 것으로 센다."""
    if name == "verb":
        forms = [value, f"{value}ed", f"{value}s"]
    elif name.endswith("outcome") or (name == "old_value" and value in vocab.OUTCOMES):
        forms = [value, vocab.OUTCOMES[value]]
    else:
        forms = [value, f"{value}'s", f"{value}s"]
    return any(re.search(rf"\b{re.escape(form)}(?![a-z])", text) for form in forms)


def _variants(statement, split, family) -> list[str]:
    bank = banks.bank(split)
    shape = render.statement_shape(statement, family)
    return [
        render.render_statement(statement, bank, i, family=family).text
        for i in range(len(bank.statements[shape]))
    ]


@pytest.mark.parametrize("split", SPLITS)
def test_every_statement_shows_its_surface_values(worlds, split):
    seen = set()
    # ex-f2에는 OWN과 REV-OWN이 없어 더한다
    extra = {
        "F1": [],
        "F2": [
            _statement("OWN", place="Sarn", person="Mirru", color="violet"),
            _statement(
                "REV-OWN", place="Sarn", person="Mirru", old_color="violet", new_color="teal"
            ),
        ],
    }
    for family, world in worlds.items():
        for statement in [*world["statements"], *extra[family]]:
            slots = dict(statement["slots"])
            kind = statement["kind"]
            implicit = kind == "REV-BIND" and slots["mode"] == "implicit"
            seen.add(kind)
            for text in _variants(statement, split, family):
                assert "{" not in text and "}" not in text
                for name in _SURFACE[kind]:
                    value = slots.get(name)
                    if value is None or (implicit and name == "old_role"):
                        continue
                    assert _shows(text, name, value), (statement["stmt"], name, value, text)
    assert seen == set(vocab.STATEMENT_KINDS) - {"ALIAS"}


def _statement(kind, stmt="S90", context="c1", day=4, **slots):
    return {"stmt": stmt, "kind": kind, "context": context, "day": day, "slots": slots}


def _inst(restate=False, stmt="S90", context="c1", day=4, place="Vell"):
    return _statement(
        "INST", stmt, context, day, place=place, person="Torvane", role="keeper", verb="blenk",
        thing="drell", outcome="glowed", restate=restate,
    )  # fmt: skip


@pytest.mark.parametrize("split", SPLITS)
def test_restatement_is_not_written(split):
    for i in range(12):
        first = render.render_statement(_inst(False), banks.bank(split), i).text
        second = render.render_statement(_inst(True), banks.bank(split), i).text
        assert first == second
        assert not re.search(r"\b(again|once more|restate)", second, re.IGNORECASE)


@pytest.mark.parametrize("split", SPLITS)
def test_implicit_revision_hides_the_old_value(split):
    implicit = _statement(
        "REV-BIND", place="Vell", person="Wenlo", old_role="keeper", new_role="courier",
        mode="implicit",
    )  # fmt: skip
    explicit = _statement(
        "REV-BIND", place="Vell", person="Wenlo", old_role="keeper", new_role="courier",
        mode="explicit",
    )  # fmt: skip
    for text in _variants(implicit, split, "F1"):
        assert "courier" in text and "keeper" not in text
        assert "implicit" not in text
    assert all("keeper" in text and "courier" in text for text in _variants(explicit, split, "F1"))


@pytest.mark.parametrize("split", SPLITS)
def test_a_returned_badge_does_not_name_the_old_colour(split):
    returned = _statement(
        "REV-OWN", place="Sarn", person="Mirru", old_color="violet", new_color=None
    )
    assert all("violet" not in text for text in _variants(returned, split, "F2"))
    gained = _statement("REV-OWN", place="Sarn", person="Mirru", old_color=None, new_color="teal")
    assert all("teal" in text for text in _variants(gained, split, "F2"))


def test_variant_number_is_returned_and_wraps():
    bank = banks.bank("train")
    count = len(bank.statements["INST"])
    low = render.render_statement(_inst(), bank, 1)
    high = render.render_statement(_inst(), bank, 1 + count)
    assert low == high and low.variants == (1,)
    assert render.render_statement(_inst(), bank, 0).text != low.text
    assert render.render_statement(_inst(), bank, 1) == low  # 같은 입력, 같은 글


def test_missing_template_and_bad_family_are_refused():
    bank = banks.bank("train")
    alias = _statement("ALIAS", place="Vell", alias="cedar hall", day=None)
    with pytest.raises(ValueError):
        render.render_statement(alias, bank, 0, family="F1")
    with pytest.raises(ValueError):
        render.render_statement(_inst(), bank, 0, family="F2")
    neutral = _statement("NEUTRAL", place="Vell", person=None)
    with pytest.raises(ValueError):
        render.render_statement(neutral, bank, 0)
    with pytest.raises(files.FormatError):
        render.render_statement(_statement("BIND", place="Vell"), bank, 0)


# --- 관측 조각 ---------------------------------------------------------------------


def _by_id(world, *ids):
    index = {statement["stmt"]: statement for statement in world["statements"]}
    return [index[i] for i in ids]


def _sentence_count(text: str) -> int:
    body = text.split("] ", 1)[1].split(". ", 1)[1]
    return len(re.findall(r"[.!?](?=\s|$)", body))


@pytest.mark.parametrize("split", SPLITS)
def test_piece_has_a_header_and_no_rules(worlds, split):
    statements = [s for s in worlds["F1"]["statements"] if s["kind"] == "INST"][:2]
    day = max(s["day"] for s in statements)
    same_day = [{**s, "day": day} for s in statements]
    place = same_day[0]["slots"]["place"]
    made = render.render_piece(
        same_day, family="F1", day=day, bank=banks.bank(split), variants=[0, 1]
    )
    assert made.text.startswith(f"[Day {day}] {place} hall. ")
    assert made.variants == (0, 1)
    assert _sentence_count(made.text) == 2


def test_f2_piece_uses_the_house_header(worlds):
    edge = [s for s in worlds["F2"]["statements"] if s["kind"] == "EDGE"][0]
    made = render.render_piece(
        [edge], family="F2", day=edge["day"], bank=banks.bank("dev"), variants=[3]
    )
    assert made.text.startswith(f"[Day {edge['day']}] {edge['slots']['place']} house. ")


def test_piece_limits(worlds):
    bank = banks.bank("train")
    base = _inst(day=4)

    def piece(statements, day=4, family="F1"):
        return render.render_piece(
            statements, family=family, day=day, bank=bank, variants=[0] * len(statements)
        )

    four = [_inst(stmt=f"S{i}") for i in range(4)]
    assert _sentence_count(piece(four).text) == 4
    with pytest.raises(ValueError):
        piece([])
    with pytest.raises(ValueError):
        piece([*four, _inst(stmt="S9")])
    cell = _statement(
        "CELL", day=None, place="Vell", role="keeper", verb="blenk", outcome="glowed"
    )
    with pytest.raises(ValueError):
        piece([cell])
    with pytest.raises(ValueError):
        piece([base, _inst(stmt="S91", context="c2", place="Ormic")])
    with pytest.raises(ValueError):
        piece([base, _inst(stmt="S91", day=5)])
    with pytest.raises(ValueError):
        render.render_piece([base], family="F1", day=4, bank=bank, variants=[0, 1])
    with pytest.raises(ValueError):
        piece([base], family="F3")


def test_a_piece_with_an_earlier_event_is_refused():
    """조각의 날짜보다 앞선 날의 문장. 뒤의 날짜만 막아서는 잡히지 않는다."""
    bank = banks.bank("train")
    today, yesterday = _inst(day=4), _inst(stmt="S91", day=3)
    render.render_piece([today], family="F1", day=4, bank=bank, variants=[0])
    with pytest.raises(ValueError, match="on the piece's day"):
        render.render_piece([today, yesterday], family="F1", day=4, bank=bank, variants=[0, 0])


@pytest.mark.parametrize(
    "change", [{"place": "Ormic"}, {"context": "c2"}], ids=["place", "context"]
)
def test_a_piece_with_two_places_or_contexts_is_refused(change):
    """장소만 다른 것과 context만 다른 것."""
    bank = banks.bank("train")
    with pytest.raises(ValueError, match="one context"):
        render.render_piece(
            [_inst(), _inst(stmt="S91", **change)], family="F1", day=4, bank=bank, variants=[0, 0]
        )


# --- 문서 -------------------------------------------------------------------------


def _document(statements, family, split="dev", day=None, **kwargs):
    day = day or max(s["day"] for s in statements if s["day"] is not None)
    return render.render_document(
        statements,
        family=family,
        day=day,
        bank=banks.bank(split),
        variants=list(range(len(statements))),
        **kwargs,
    )


def _headings(text: str) -> list[str]:
    return [line for line in text.split("\n") if line.startswith(("Roster", "Customs", "Chron",
            "Notices", "House rule", "Roll.", "Gazette.", "Notice board"))]  # fmt: skip


@pytest.mark.parametrize("split", SPLITS)
def test_f1_document_states_rules_in_order(worlds, split):
    context = [s for s in worlds["F1"]["statements"] if s["context"] == "c1"]
    made = _document(context, "F1", split)
    lines = made.text.split("\n")
    place = context[0]["slots"]["place"]
    assert lines[0] == f"Ledger of {place} hall"
    assert lines[1] == f"Entered on Day {max(s['day'] for s in context if s['day'])}."
    assert _headings(made.text) == [
        "Roster.", f"Customs of {place} hall.", "Chronicle.", "Notices."
    ]
    rules = [s for s in context if s["kind"] == "CELL"]
    assert rules  # 문서는 규칙을 진술한다
    for rule in rules:
        assert _shows(made.text, "outcome", rule["slots"]["outcome"])
    assert len(made.variants) == len(context)


def test_f2_document_sections(worlds):
    context = [s for s in worlds["F2"]["statements"] if s["context"] in ("c1", None)]
    made = _document(context, "F2")
    heads = _headings(made.text)
    order = ["House rule.", "Roll.", "Chronicle.", "Gazette."]
    assert heads == [h for h in order if h in heads]
    assert "House rule." in heads and "Roll." in heads
    place = [s for s in context if "place" in s["slots"]][0]["slots"]["place"]
    assert made.text.startswith(f"Roll of {place} house\nEntered on Day ")


def test_an_event_line_carries_the_day_of_its_statement():
    """문서의 날짜(9)가 아니라 사건마다의 날짜(4와 7)가 줄 앞에 온다."""
    first, second = _inst(stmt="S1", day=4), _inst(stmt="S2", day=7)
    revision = _statement(
        "REV-CELL", "S3", "c1", 8, place="Vell", role="keeper", verb="blenk",
        old_outcome="glowed", new_outcome="froze",
    )  # fmt: skip
    made = _document([first, second, revision], "F1", day=9)
    dated = [line.split(": ", 1)[0] for line in made.text.split("\n") if ": " in line]
    assert dated == ["Day 4", "Day 7", "Day 8"]
    assert "Entered on Day 9." in made.text


def test_document_date_is_not_before_its_events(worlds):
    context = [s for s in worlds["F1"]["statements"] if s["context"] == "c1"]
    last = max(s["day"] for s in context if s["day"])
    with pytest.raises(ValueError):
        _document(context, "F1", day=last - 1)


def test_only_news_mixes_two_contexts():
    bank = banks.bank("train")
    first = _statement(
        "REV-BIND", "S1", "c1", 9, place="Vell", person="Wenlo", old_role="keeper",
        new_role="courier", mode="explicit",
    )  # fmt: skip
    second = _inst(stmt="S2", context="c2", day=9, place="Ormic")
    made = _document([first, second], "F1", notices={"S2"}, day=9)
    assert made.text.split("\n")[0] == "Notice board"
    assert "Vell hall." in made.text and "Ormic hall." in made.text
    with pytest.raises(ValueError):
        _document([first, second], "F1", day=9)  # Chronicle에 둘째 context
    third = _statement(
        "REV-BIND", "S3", "c3", 9, place="Sarn", person="Dexil", old_role="scribe",
        new_role="warden", mode="explicit",
    )  # fmt: skip
    with pytest.raises(ValueError):
        render.render_document(
            [first, {**first, "stmt": "S4", "context": "c2",
             "slots": {**first["slots"], "place": "Ormic"}}, third],
            family="F1", day=9, bank=bank, variants=[0, 0, 0],
        )  # fmt: skip
    with pytest.raises(ValueError):
        _document([first], "F1", notices={"S404"}, day=9)


def test_a_rule_cannot_be_news_of_two_houses():
    """규칙 문장에는 장소가 없어 두 집의 소식 가운데 어느 쪽에도 넣을 수 없다."""
    rule = _statement("RULE-INHERIT", "R", None, None)
    first = _statement("REV-EDGE", "S1", "c1", 9, place="Sarn", person="Mirru",
                       old_superior="Dexil", new_superior="Sunel")  # fmt: skip
    second = {**first, "stmt": "S2", "context": "c2", "slots": {**first["slots"], "place": "Jule"}}
    assert _document([first, second], "F2", day=9).text.startswith("Gazette\n")
    with pytest.raises(ValueError, match="names no place"):
        _document([rule, first, second], "F2", notices={"R"}, day=9)
    # 한 집의 문서에서는 소식에 실을 수 있다
    assert _document([rule, first], "F2", notices={"R"}, day=9).text.startswith("Roll of Sarn")


def test_document_needs_a_place():
    rule = _statement("RULE-INHERIT", "S1", None, None)
    with pytest.raises(ValueError):
        _document([rule], "F2", day=3)


# --- 질문 -------------------------------------------------------------------------

_VALUES = {
    "place": "Vell",
    "person": "Torvane",
    "verb": "blenk",
    "thing": "drell",
    "role": "keeper",
    "superior": "Dexil",
    "superior_color": "ochre",
    "own_color": "teal",
}


@pytest.mark.parametrize("split", SPLITS)
def test_every_subtype_has_a_question(split):
    bank = banks.bank(split)
    for name, subtype in vocab.SUBTYPES.items():
        if split == "train" and name == "u4":
            continue
        for form in subtype.forms:
            slots = {key: _VALUES[key] for key in form.slots}
            for i in range(8):
                made = render.render_question(name, form.value_domain, slots, bank, i)
                for key, value in slots.items():
                    assert _shows(made.text, "verb" if key == "verb" else key, value), made.text
                assert "{" not in made.text


def test_question_refuses_a_wrong_form_or_split():
    bank = banks.bank("train")
    with pytest.raises(ValueError):
        render.render_question("u4", "person", {"person": "Torvane"}, bank, 0)
    with pytest.raises(ValueError):
        render.render_question("r-bind", "color", {"place": "Vell", "person": "Torvane"}, bank, 0)
    with pytest.raises(ValueError):
        render.render_question("r-bind", "role", {"person": "Torvane"}, bank, 0)
    with pytest.raises(ValueError):
        render.render_question("r-nothing", "role", {}, bank, 0)


# --- 렌더러 표 ---------------------------------------------------------------------


def test_renderers_are_registered_by_name(monkeypatch):
    monkeypatch.setattr(render, "_RENDERERS", dict(render._RENDERERS))
    assert render.get_renderer("obs") is render.render_piece
    assert render.get_renderer("doc") is render.render_document

    def without_names(statements, *, family, day, bank, variants):
        return render.Rendered(f"{family} day {day}: {len(statements)}", tuple(variants))

    render.register_renderer("obs-nameless", without_names)
    made = render.get_renderer("obs-nameless")(
        [_inst()], family="F1", day=4, bank=banks.bank("dev"), variants=[0]
    )
    assert made == render.Rendered("F1 day 4: 1", (0,))
    with pytest.raises(ValueError):
        render.register_renderer("obs-nameless", without_names)
    with pytest.raises(ValueError):
        render.get_renderer("missing")

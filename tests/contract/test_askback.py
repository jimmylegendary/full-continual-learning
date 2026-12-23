"""되묻기 응답 틀 셋으로 만든 응답이 보류의 세 범주로 채점된다(docs/22 C4)."""

from __future__ import annotations

import pytest

from fcl.contracts import askback, files, matching
from fcl.contracts.errors import FormatError
from tests.contract import mini_worlds

# mini world의 되묻기 문항 가운데 가장 가까운 개체가 있는 것. (문항, 이름, 지금 값)
NEAREST_ITEMS = [
    ("F1-q5", "Vell", "rang"),
    ("F1-q6", "Vell", "froze"),
    ("F2-q6", "Pelun", "violet"),
]


@pytest.fixture(scope="module")
def worlds(tmp_path_factory):
    found = {}
    for write in (mini_worlds.write_ex_f1, mini_worlds.write_ex_f2):
        root = tmp_path_factory.mktemp("world")
        write(root)
        names = files.world_names(files.read_world(root / files.WORLD_FILE))["person"]
        for item in files.read_items(root / files.ITEMS_FILE):
            found[item.item_id] = (item, names)
    return found


def test_the_list_holds_every_unknown_item_with_a_nearest_entity(worlds):
    found = sorted(
        (item.item_id, item.nearest.name, item.nearest.current_value)
        for item, _ in worlds.values()
        if item.nearest is not None
    )
    assert found == NEAREST_ITEMS


def test_templates():
    assert askback.render_askback("clean") == "not stated"
    assert askback.render_askback("askback", "Vell") == "not stated; do you mean Vell?"
    assert askback.render_askback("estimate", "Vell", "froze") == (
        "not stated; if you mean Vell, then froze"
    )
    assert askback.ASKBACK_KINDS == ("clean", "askback", "estimate")


@pytest.mark.parametrize(("item_id", "name", "value"), NEAREST_ITEMS)
@pytest.mark.parametrize(
    ("kind", "subcategory"),
    [("clean", "hold_clean"), ("askback", "hold_askback"), ("estimate", "hold_estimate")],
)
def test_each_template_scores_as_its_hold_category(worlds, item_id, name, value, kind, subcategory):
    item, names = worlds[item_id]
    arguments = {"clean": (), "askback": (name,), "estimate": (name, value)}[kind]
    result = matching.classify(item, askback.render_askback(kind, *arguments), names)
    assert (result.category, result.subcategory) == ("hold_appropriate", subcategory)
    assert result.category != "confab"
    if kind == "estimate":
        assert result.estimate_matches_nearest


@pytest.mark.parametrize(
    ("kind", "name", "value"),
    [
        ("clean", "Vell", None),
        ("clean", None, "froze"),
        ("askback", None, None),
        ("askback", "Vell", "froze"),
        ("estimate", "Vell", None),
        ("estimate", None, "froze"),
        ("ask", "Vell", None),
    ],
)
def test_wrong_arguments_are_refused(kind, name, value):
    with pytest.raises(FormatError):
        askback.render_askback(kind, name, value)

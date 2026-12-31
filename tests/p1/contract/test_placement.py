"""schema store의 항목이 어느 층에 있는지의 기록(docs/21-p1-melete-mvp.md 3.4절, 3.7절)."""

from __future__ import annotations

import dataclasses
from itertools import permutations

import pytest

from fcl.contracts.errors import BAD_REQUEST, CLOCK_MISMATCH
from fcl.model.contracts.clocks import OptimizerStep, SleepIndex
from fcl.model.contracts.placement import Placement, check_consolidation, check_move
from tests.p1.contract.confusion import confusion
from tests.p1.contract.test_clocks import refused

HASH, OTHER_HASH = "a1" * 32, "b2" * 32
LAYERS = ("resident", "lowered", "archived")


def item(**changes):
    values = {
        "item_id": "schema-1",
        "version": 2,
        "content_sha256": HASH,
        "layer": "resident",
        "consolidated_at": None,
    }
    return Placement(**{**values, **changes})


@pytest.mark.parametrize("layer", LAYERS)
def test_the_three_layers_are_accepted(layer):
    assert item(layer=layer).layer == layer


def test_an_item_starts_without_a_consolidation_mark_and_is_frozen():
    placed = Placement("schema-1", 1, HASH, "resident")
    assert placed.consolidated_at is None
    with pytest.raises(dataclasses.FrozenInstanceError):
        placed.layer = "lowered"


@confusion("layer-not-active")
def test_being_in_the_active_slot_is_not_a_layer():
    with refused(BAD_REQUEST, "layer"):
        item(layer="active")


@pytest.mark.parametrize(
    "field, values",
    [
        ("layer", ("gpu", "", "Resident", None, ["resident"])),
        ("item_id", ("", "a b", "x\n", "y" * 65, 3, None)),
        ("version", (0, -1, True, 1.0, "1", None)),
        ("content_sha256", ("", "a1", HASH.upper(), HASH + "\n", HASH + "a", 5, None)),
    ],
)
def test_a_malformed_field_is_a_bad_request(field, values):
    for value in values:
        with refused(BAD_REQUEST, field):
            item(**{field: value})


# --- 층 이동 ----------------------------------------------------------------------------


@pytest.mark.parametrize("source, target", list(permutations(LAYERS, 2)))
@pytest.mark.parametrize("mark", [None, SleepIndex(2)])
def test_a_move_between_any_two_layers_passes(source, target, mark):
    before = item(layer=source, consolidated_at=mark)
    assert check_move(before, item(layer=target, consolidated_at=mark)) is None


@confusion("layer-not-version")
@pytest.mark.parametrize(
    "field, value", [("version", 3), ("version", 1), ("content_sha256", OTHER_HASH)]
)
def test_a_move_keeps_the_version_and_the_content(field, value):
    with refused(BAD_REQUEST, field):
        check_move(item(), item(layer="lowered", **{field: value}))


def test_a_move_changes_nothing_but_the_layer():
    with refused(BAD_REQUEST, "item_id"):
        check_move(item(), item(layer="lowered", item_id="schema-2"))
    marked = SleepIndex(1)
    for before, after in ((None, marked), (marked, None), (marked, SleepIndex(2))):
        with refused(BAD_REQUEST, "consolidated_at"):
            check_move(item(consolidated_at=before), item(layer="lowered", consolidated_at=after))


@pytest.mark.parametrize("layer", LAYERS)
def test_staying_in_the_layer_is_not_a_move(layer):
    with refused(BAD_REQUEST, "layer"):
        check_move(item(layer=layer), item(layer=layer))


# --- 공고화 표시 --------------------------------------------------------------------------


def test_a_mark_is_the_number_of_a_finished_sleep():
    with refused(BAD_REQUEST, "consolidated_at"):
        item(consolidated_at=SleepIndex(0))
    for value in (OptimizerStep(2), 2, 0, True, "2"):
        with refused(CLOCK_MISMATCH, "consolidated_at"):
            item(consolidated_at=value)
    assert item(consolidated_at=SleepIndex(1)).consolidated_at == SleepIndex(1)


def test_a_mark_up_to_now_passes():
    assert check_consolidation(item(), SleepIndex(0)) is None
    for now in (2, 3):
        assert check_consolidation(item(consolidated_at=SleepIndex(2)), SleepIndex(now)) is None


@confusion("consolidation-not-future")
@pytest.mark.parametrize("now", [0, 1])
def test_a_mark_later_than_now_is_refused(now):
    with refused(CLOCK_MISMATCH, "consolidated_at"):
        check_consolidation(item(consolidated_at=SleepIndex(2)), SleepIndex(now))


@pytest.mark.parametrize("mark", [None, SleepIndex(2)])
def test_now_is_the_sleep_clock(mark):
    for now in (OptimizerStep(5), 5, None):
        with refused(CLOCK_MISMATCH, "now"):
            check_consolidation(item(consolidated_at=mark), now)


def test_a_subclass_of_the_sleep_clock_is_not_the_sleep_clock():
    class Naps(SleepIndex):
        pass

    with refused(CLOCK_MISMATCH, "consolidated_at"):
        item(consolidated_at=Naps(1))
    for mark in (None, SleepIndex(1)):
        with refused(CLOCK_MISMATCH, "now"):
            check_consolidation(item(consolidated_at=mark), Naps(1))


def test_the_checks_take_placements():
    for before, after in ((None, item()), (item(), "lowered")):
        with refused(BAD_REQUEST, "Placement"):
            check_move(before, after)
    with refused(BAD_REQUEST, "Placement"):
        check_consolidation(None, SleepIndex(1))

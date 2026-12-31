"""Parameter boundaries from the world settings and the two family specifications."""

from dataclasses import fields

import pytest

from fcl.bench.data.family_f1 import F1Params
from fcl.bench.data.family_f2 import F2Params
from fcl.bench.data.planner import WorldParams


# Each row gives accepted boundaries and rejected values, including both ends
# where the field has a lower and an upper bound.
WORLD_VALUES = {
    "f1": ((F1Params(),), (None, F2Params())),
    "f2": ((F2Params(),), (None, F1Params())),
    "layout": ((None, "block", "interleaved"), ("random", False)),
    "p_return": ((0, 1), (-0.01, 1.01)),
    "return_gap": ((1, 8), (0, 1.5)),
    "piece_sizes": (
        ((1, 0, 0, 0), (0, 0.25, 0.25, 0.5), (2, 0, 0, 0)),
        ((0, 0, 0, 0), (-0.1, 1, 0, 0), (1, 0, 0), (1, 0, 0, 0, 0)),
    ),
    "p_neutral": ((0, 1), (-0.01, 1.01)),
    "p_attach": ((0, 1), (-0.01, 1.01)),
    "p_late": ((0, 1), (-0.01, 1.01)),
    "anti_items": ((0, 1), (-0.01, 1.01)),
    "obs_session": (((1, 1), (1, 2)), ((0, 1), (2, 1), (1,), (1, 2, 3), (1, 2.5))),
    "doc_session": (((1, 1), (1, 2)), ((0, 1), (2, 1), (1,), (1, 2, 3), (1.5, 2))),
    "aligned_max": ((0, 1), (-0.01, 1.01)),
    "day_step": ((0.01, 1.5), (-1, 0)),
    "doc_events": ((1, 8), (0, 1.5)),
    "doc_mixed_max": ((0, 1), (-0.01, 1.01)),
}

# The last column distinguishes integer fields from probabilities. Bounds are
# the inclusive ranges in the family specifications.
F1_BOUNDS = {
    "n_role": (2, 3, True),
    "n_verb": (2, 3, True),
    "n_person": (4, 6, True),
    "n_thing": (3, 5, True),
    "p_hole": (0, 0.3, False),
    "p_iso": (0, 0.3, False),
    "p_cellrev": (0, 1, False),
    "p_bindrev": (0, 0.3, False),
    "p_restate": (0, 0.5, False),
    "p_anti": (0, 0.5, False),
}
F2_BOUNDS = {
    "n_member": (5, 8, True),
    "depth_max": (2, 3, True),
    "p_own": (0, 0.4, False),
    "p_rewire": (0, 1, False),
    "p_ownrev": (0, 0.3, False),
    "p_derived": (0, 0.6, False),
    "p_anti": (0, 0.5, False),
}
BAD_NUMBERS = (float("nan"), float("inf"), float("-inf"), True, False, "1")


@pytest.mark.parametrize(
    ("params", "table"), [(WorldParams, WORLD_VALUES), (F1Params, F1_BOUNDS), (F2Params, F2_BOUNDS)]
)
def test_the_boundary_table_covers_every_field(params, table):
    assert {field.name for field in fields(params)} == set(table)
    params()
    if params is not WorldParams:
        assert params.RANGES == {name: (low, high) for name, (low, high, _) in table.items()}


def _assert_refused(params, name, value, *, match=None):
    with pytest.raises(ValueError, match=match) as caught:
        params(**{name: value})
    assert name in str(caught.value)
    assert repr(value) in str(caught.value)


@pytest.mark.parametrize("name", WORLD_VALUES)
def test_world_parameter_boundaries(name):
    inside, outside = WORLD_VALUES[name]
    for value in inside:
        assert getattr(WorldParams(**{name: value}), name) == value
    for value in outside:
        _assert_refused(WorldParams, name, value)


@pytest.mark.parametrize("name", [name for name in WORLD_VALUES if name not in {"f1", "f2", "layout"}])
def test_world_parameters_refuse_non_numeric_or_non_finite_values(name):
    for value in BAD_NUMBERS:
        if name == "piece_sizes":
            value = (value, 1, 0, 0)
        elif name in {"obs_session", "doc_session"}:
            value = (1, value)
        _assert_refused(WorldParams, name, value)


@pytest.mark.parametrize(
    ("params", "name", "bounds"),
    [
        pytest.param(params, name, bounds, id=f"{params.__name__}-{name}")
        for params, table in ((F1Params, F1_BOUNDS), (F2Params, F2_BOUNDS))
        for name, bounds in table.items()
    ],
)
def test_family_parameter_boundaries(params, name, bounds):
    low, high, integer = bounds
    for value in (low, high):
        assert getattr(params(**{name: value}), name) == value
    invalid = (low - 1, high + 1, *BAD_NUMBERS)
    if integer:
        invalid += (low + 0.5,)
    if name.startswith("n_"):
        assert getattr(params(**{name: (low, high)}), name) == (low, high)
        invalid += ((high, low), (low,), (low, True), (low, high - 0.5))
    for value in invalid:
        _assert_refused(params, name, value, match="outside")

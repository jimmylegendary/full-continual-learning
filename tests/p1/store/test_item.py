"""Schema item contracts and slot-independent extraction on a small CPU model."""

from __future__ import annotations

import ast
import math
import os
import struct
import subprocess
import sys
from collections import Counter
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import FrozenInstanceError, asdict, replace
from enum import Enum
from pathlib import Path
from types import SimpleNamespace

import pytest
import torch
from torch import nn

from fcl.contracts import canon
from fcl.contracts.errors import BAD_REQUEST, CLOCK_MISMATCH, ContractError, FormatError
from fcl.model.contracts.clocks import OptimizerStep, SleepIndex
from fcl.model.contracts.placement import Placement, check_consolidation, check_move
from fcl.model.fast.attach import attach
from fcl.model.fast.branch import RANK, down_projections
from fcl.model.store import (
    SchemaItem,
    SchemaItemMeta,
    SchemaLineage,
    SchemaStats,
    clone_state,
    compute_content_sha256,
    count_names,
    dominant_label,
    extract_name_tokens,
    extract_signature,
    item_payload_bytes,
)

PATH = "layers.2.mlp.down_proj"
OTHER_PATH = "layers.10.mlp.down_proj"
ROOT = "a1" * 32
OTHER_ROOT = "b2" * 32
REPO = Path(__file__).resolve().parents[3]


class _StringSubclass(str, Enum):
    ITEM_ID = "ridge-1"
    LAYER = "resident"
    NAME = "Cedar"
    ORIGIN = "formation"
    ROOT_ID = ROOT
    PATH = PATH


@contextmanager
def bad_request(match=None):
    with pytest.raises(FormatError, match=match) as caught:
        yield
    assert caught.value.code == BAD_REQUEST


def branch_state():
    return {PATH: (torch.arange(32, dtype=torch.float32).reshape(RANK, 4), torch.ones(4, RANK))}


def item_fields(**changes):
    return {
        "item_id": "ridge-1",
        "version": 3,
        "layer": "resident",
        "key": torch.tensor([1.0, 0.0]),
        "active_support": ((PATH, (0, 1, 2, 3)),),
        "name_counts": (("Arden", 2), ("Beren", 1)),
        "stats": SchemaStats(3, 1.5, 0.125, 2, 1),
        "lineage": SchemaLineage(prior_versions=(1, 2), source_root_ids=(ROOT,)),
        "branch": branch_state(),
        **changes,
    }


@pytest.mark.parametrize("fields", [
    {"accepted_count": True}, {"accepted_count": 1.0}, {"accepted_count": -1},
    {"surprise_mean": 0.0}, {"surprise_m2": 0.2}, {"surprise_m2": True},
    {"surprise_m2": float("nan")}, {"surprise_m2": -1.0},
    {"last_used_step": -1}, {"last_used_step": True}, {"use_count": -1}, {"use_count": 2.0},
    {"accepted_count": 1}, {"accepted_count": 1, "surprise_mean": True},
    {"accepted_count": 1, "surprise_mean": float("inf")},
    {"accepted_count": 1, "surprise_mean": 0.0, "surprise_m2": 1.0},
    {"accepted_count": 2}, {"accepted_count": 2, "surprise_mean": 0.0, "surprise_m2": float("inf")},
])
def test_stats_reject_invalid_counts_and_moments(fields):
    with bad_request():
        SchemaStats(**fields)


def test_welford_moments_and_default_threshold():
    stats = SchemaStats(use_count=2)
    history = [stats]
    for step, surprise in enumerate((1, 2, 3, 4, 5, 6), start=3):
        stats = stats.welford_update(surprise, step=step)
        assert (stats.last_used_step, stats.use_count) == (step, 2)
        history.append(stats)

    for n, mean, m2 in ((0, None, 0), (1, 1.0, 0), (4, 2.5, 5.0), (5, 3.0, 10.0), (6, 3.5, 17.5)):
        observed = history[n]
        std = math.sqrt(m2 / (n - 1)) if n >= 2 else None
        assert (observed.accepted_count, observed.surprise_mean, observed.surprise_m2) == (n, mean, m2)
        assert observed.surprise_std == std
        assert observed.effective_surprise_stats(20.0, 2.0, n_min=5) == ((mean, std) if n >= 5 else (20.0, 2.0))
    assert history[5].effective_surprise_stats(20.0, 2.0) == (3.0, math.sqrt(2.5))
    assert history[4].effective_surprise_stats(20.0, 2.0, n_min=4) == (2.5, math.sqrt(5.0 / 3))
    assert stats.welford_update(7.0, step=stats.last_used_step).accepted_count == 7


def test_constant_surprise_has_exact_zero_sample_deviation():
    stats = SchemaStats()
    for step in range(8):
        stats = stats.welford_update(0.1, step=step)
    assert stats.surprise_m2 == 0.0
    assert struct.pack("<d", stats.surprise_std) == struct.pack("<d", 0.0)
    assert stats.effective_surprise_stats(7.0, 3.0) == (0.1, 0.0)


@pytest.mark.parametrize("sample, step", [
    (True, 3), (float("nan"), 3), (float("inf"), 3), ("2", 3),
    (1.0, 2), (1.0, True), (1.0, 3.0),
])
def test_welford_rejects_bad_sample_or_step(sample, step):
    stats = SchemaStats(last_used_step=3)
    with bad_request():
        stats.welford_update(sample, step=step)
    assert stats == SchemaStats(last_used_step=3)


def test_welford_rejects_overflow_and_validates_effective_defaults():
    with bad_request():
        SchemaStats(1, 1e308).welford_update(-1e308, step=1)
    for mean, std, n_min in ((0, 0, 1), (0, 0, True), (0, -1, 5), (float("nan"), 0, 5)):
        with bad_request():
            SchemaStats().effective_surprise_stats(mean, std, n_min=n_min)


def test_exact_m2_survives_json_and_content_reconstruction():
    stats = SchemaStats().welford_update(0.0, step=1).welford_update(2.0, step=2)
    assert stats.surprise_std**2 * (stats.accepted_count - 1) != stats.surprise_m2
    restored = SchemaStats(**canon.parse_json(canon.json_bytes(asdict(stats))))
    assert struct.pack("<d", restored.surprise_m2) == struct.pack("<d", stats.surprise_m2)
    original = SchemaItem(**item_fields(stats=stats))
    same_item = SchemaItem(**item_fields(stats=restored), content_sha256=original.content_sha256)
    assert same_item.content_sha256 == original.content_sha256
    rounded = replace(stats, surprise_m2=stats.surprise_std**2 * (stats.accepted_count - 1))
    assert SchemaItem(**item_fields(stats=rounded)).content_sha256 != original.content_sha256


@pytest.mark.parametrize("fields", [
    {"origin": "other"}, {"origin": "child"}, {"origin": "child", "parent_version": 1},
    {"origin": "child", "parent_item_id": "parent"},
    {"origin": "child", "parent_item_id": "parent", "parent_version": True},
    {"origin": "child", "parent_item_id": "../parent", "parent_version": 1},
    {"origin": "child", "parent_item_id": "parent", "parent_version": 0},
    {"origin": "script_reply", "parent_item_id": "parent"}, {"parent_version": 1},
    {"prior_versions": (0,)}, {"prior_versions": (True,)}, {"prior_versions": (1, 1)},
    {"prior_versions": (2, 1)}, {"prior_versions": [1]},
    {"source_root_ids": (OTHER_ROOT, ROOT)}, {"source_root_ids": (ROOT, ROOT)},
    {"source_root_ids": (ROOT.upper(),)}, {"source_root_ids": ("1",)}, {"source_root_ids": [ROOT]},
    {"consolidated_at": SleepIndex(0)}, {"consolidated_at": OptimizerStep(2)},
    {"consolidated_at": 1}, {"revoked": 0}, {"replaced_by": "bad id"},
])
def test_lineage_rejects_wrong_origin_parent_versions_sources_and_marks(fields):
    with bad_request():
        SchemaLineage(**fields)


def test_child_lineage_distinguishes_parent_version_from_prior_item_versions():
    lineage = SchemaLineage(origin="child", parent_item_id="parent", parent_version=7, source_root_ids=(ROOT,))
    schema = SchemaItem(**item_fields(version=1, lineage=lineage))
    assert schema.lineage.parent_version == 7
    assert schema.lineage.prior_versions == ()
    with bad_request("own parent"):
        SchemaItem(**item_fields(lineage=replace(lineage, parent_item_id="ridge-1")))
    with bad_request("prior_versions"):
        SchemaItem(**item_fields(lineage=replace(lineage, prior_versions=(1, 3))))
    with bad_request("own parent or replacement"):
        schema.with_marks(replaced_by=schema.item_id)


@pytest.mark.parametrize("updates", [
    {"item_id": ""}, {"item_id": "item/1"}, {"item_id": "a" * 65}, {"version": True},
    {"version": 0}, {"version": 3.0}, {"layer": "active"}, {"stats": {}}, {"lineage": {}},
    {"key": torch.zeros(2)}, {"key": torch.tensor([1.00011, 0.0])},
    {"key": torch.tensor([[1.0, 0.0]])}, {"key": torch.tensor([float("nan"), 0.0])},
    {"key": torch.tensor([1.0, 0.0], dtype=torch.float64)}, {"key": (1.0, 0.0)},
    {"active_support": ()}, {"active_support": ((PATH, ()),)},
    {"active_support": ((PATH, (1, True)),)}, {"active_support": ((PATH, (-1,)),)},
    {"active_support": ((PATH, (1, 1)),)}, {"active_support": ((PATH, (4,)),)},
    {"active_support": ((PATH, [1]),)}, {"active_support": ((PATH, (1,)), (PATH, (2,)))},
    {"active_support": ((PATH, (1,)), (OTHER_PATH, (1,)))}, {"active_support": ((OTHER_PATH, (1,)),)},
    {"name_counts": (("", 1),)}, {"name_counts": (("Arden", False),)}, {"name_counts": (("Arden", 0),)},
    {"name_counts": (("Arden", 1), ("Arden", 2))}, {"name_counts": (("Beren", 1), ("Arden", 1))},
    {"name_counts": [["Arden", 1]]}, {"name_counts": (("Arden",),)},
    {"payload_bytes": -1}, {"payload_bytes": 0}, {"payload_bytes": False},
    {"content_sha256": ROOT}, {"content_sha256": ROOT.upper()},
])
def test_item_rejects_noncanonical_or_inconsistent_fields(updates):
    with bad_request():
        SchemaItem(**item_fields(**updates))


@pytest.mark.parametrize(
    "case", ["item_id", "layer", "name_count", "origin", "root_id", "branch", "support"]
)
def test_item_rejects_string_subclasses_in_text_fields(case):
    with bad_request():
        changes = {}
        if case == "item_id":
            changes["item_id"] = _StringSubclass.ITEM_ID
        elif case == "layer":
            changes["layer"] = _StringSubclass.LAYER
        elif case == "name_count":
            changes["name_counts"] = ((_StringSubclass.NAME, 1),)
        elif case == "origin":
            changes["lineage"] = SchemaLineage(origin=_StringSubclass.ORIGIN)
        elif case == "root_id":
            changes["lineage"] = SchemaLineage(source_root_ids=(_StringSubclass.ROOT_ID,))
        elif case == "branch":
            changes["branch"] = {_StringSubclass.PATH: branch_state()[PATH]}
        else:
            changes["active_support"] = ((_StringSubclass.PATH, (0, 1, 2, 3)),)
        SchemaItem(**item_fields(**changes))


def test_key_tolerance_and_frozen_tensor_free_metadata():
    key = torch.tensor([1.00009, 5.0, 0.0, 5.0], requires_grad=True)[::2]
    item = SchemaItem(**item_fields(key=key))
    assert isinstance(item.meta, SchemaItemMeta)
    assert item.meta.key == tuple(key.tolist())
    assert item.meta.names == ("Arden", "Beren")
    for field in asdict(item.meta).values():
        assert not isinstance(field, torch.Tensor)
    assert item.key.is_contiguous() and not item.key.requires_grad
    assert item.key.dtype == torch.float32 and item.key.device.type == "cpu"
    for obj, attr, value in (
        (item, "meta", None), (item.meta, "layer", "lowered"),
        (item.stats, "use_count", 2), (item.lineage, "revoked", True),
    ):
        with pytest.raises(FrozenInstanceError):
            setattr(obj, attr, value)
    with bad_request("metadata key"):
        replace(item.meta, key=key)
    with bad_request("content_sha256"):
        SchemaItem.from_meta(replace(item.meta, content_sha256=OTHER_ROOT), item.branch())
    with bad_request("payload_bytes"):
        SchemaItem.from_meta(replace(item.meta, payload_bytes=0), item.branch())
    assert SchemaItem.from_meta(item.meta, item.branch()).meta == item.meta


@pytest.mark.parametrize("state", [
    {}, {"": (torch.zeros(RANK, 4), torch.zeros(4, RANK))},
    {None: (torch.zeros(RANK, 4), torch.zeros(4, RANK))}, {PATH: (torch.zeros(RANK, 4),)},
    {PATH: (None, torch.zeros(4, RANK))}, {PATH: (torch.zeros(RANK, 4, 1), torch.zeros(4, RANK))},
    {PATH: (torch.zeros(4, RANK), torch.zeros(4, RANK))},
    {PATH: (torch.zeros(RANK, 4), torch.zeros(RANK, 4))},
    {PATH: (torch.zeros(RANK, 4, dtype=torch.float64), torch.zeros(4, RANK))},
    {PATH: (torch.zeros(RANK, 4), torch.zeros(4, RANK, dtype=torch.bfloat16))},
    {PATH: (torch.full((RANK, 4), float("inf")), torch.zeros(4, RANK))},
    {PATH: (torch.zeros(RANK, 4), torch.full((4, RANK), float("nan")))},
])
def test_branch_helpers_reject_invalid_paths_tensors_shapes_and_values(state):
    for operation in (clone_state, item_payload_bytes):
        with bad_request():
            operation(state)
    with bad_request():
        SchemaItem(**item_fields(branch=state))


def test_clone_state_copies_detached_contiguous_tensors_and_orders_paths():
    a = torch.arange(32, dtype=torch.float32).reshape(4, RANK).T.requires_grad_()
    b = torch.ones(4, RANK, requires_grad=True)
    branch = {PATH: (a, b), OTHER_PATH: (a, b)}
    cloned = clone_state(branch)
    assert tuple(cloned) == (OTHER_PATH, PATH)
    assert item_payload_bytes(branch) == 2 * (32 + 32) * 4
    assert all(t.device.type == "cpu" and t.is_contiguous() and not t.requires_grad for pair in cloned.values() for t in pair)
    cloned[PATH][0].add_(10.0)
    cloned[PATH][1].zero_()
    assert torch.equal(a, cloned[OTHER_PATH][0]) and torch.equal(b, cloned[OTHER_PATH][1])


def test_item_tensor_ownership_on_input_and_every_output():
    branch = branch_state()
    key = torch.tensor([1.0, 0.0])
    expected = tuple(tensor.clone() for tensor in branch[PATH])
    item = SchemaItem(**item_fields(key=key, branch=branch))
    branch[PATH][0].add_(7.0)
    branch[PATH][1].zero_()
    branch.clear()
    key.zero_()
    for retained, before in zip(item.branch()[PATH], expected):
        torch.testing.assert_close(retained, before, rtol=0.0, atol=0.0)
    exposed = item.branch()
    exposed[PATH][0].fill_(-1.0)
    exposed[PATH][1].zero_()
    exposed.clear()
    item.key.zero_()
    item.meta.key_tensor().zero_()
    for retained, before in zip(item.branch()[PATH], expected):
        torch.testing.assert_close(retained, before, rtol=0.0, atol=0.0)
    assert item.key.tolist() == [1.0, 0.0]
    assert item.payload_bytes == 256


def test_content_hash_has_canonical_schema_and_float32_le_matrix_fields():
    item = SchemaItem(**item_fields())
    expected = canon.hash_obj({
        "schema": "fcl.model.store-item-content/v0",
        "item_id": "ridge-1",
        "version": 3,
        "key": {"sha256": canon.sha256_hex(struct.pack("<2f", 1.0, 0.0)), "length": 2},
        "active_support": {PATH: [0, 1, 2, 3]},
        "name_counts": [["Arden", 2], ["Beren", 1]],
        "branch": [{
            "path": PATH,
            "a_shape": [8, 4],
            "b_shape": [4, 8],
            "dtype": "float32",
            "sha256": canon.sha256_hex(struct.pack("<64f", *range(32), *([1.0] * 32))),
        }],
        "accepted_count": 3,
        "surprise_mean": 1.5,
        "surprise_m2": 0.125,
        "origin": "formation",
        "parent_item_id": None,
        "parent_version": None,
        "prior_versions": [1, 2],
        "source_root_ids": [ROOT],
    })
    fields = item_fields()
    del fields["layer"]
    assert compute_content_sha256(**fields) == expected == item.content_sha256


def test_content_hash_binds_shapes_even_when_combined_payload_bytes_match():
    original = SchemaItem(**item_fields())
    a, b = original.branch()[PATH]
    raw = torch.cat((a.flatten(), b.flatten()))
    reshaped = {PATH: (raw[:40].reshape(RANK, 5), raw[40:].reshape(3, RANK))}
    reshaped_item = SchemaItem(
        **item_fields(branch=reshaped, active_support=((PATH, (0, 1, 2, 3, 4)),))
    )
    assert reshaped_item.payload_bytes == original.payload_bytes
    assert reshaped_item.content_sha256 != original.content_sha256


def test_content_hash_binds_each_value_path_rank_order_and_parent_field():
    original = SchemaItem(**item_fields())
    renamed = {OTHER_PATH: original.branch()[PATH]}
    changed_tensor = original.branch()
    changed_tensor[PATH][1][0, 0] = 2.0
    for changes in (
        {"item_id": "ridge-2"}, {"version": 4}, {"key": torch.tensor([0.0, 1.0])},
        {"key": torch.tensor([1.0, -0.0])}, {"key": torch.tensor([1.0, 0.0, 0.0])},
        {"branch": changed_tensor},
        {"branch": renamed, "active_support": ((OTHER_PATH, (2, 1, 0, 3)),)},
        {"active_support": ((PATH, (1, 2, 3, 0)),)},
        {"name_counts": (("Arden", 3), ("Beren", 1))},
        {"stats": replace(original.stats, accepted_count=4)},
        {"stats": replace(original.stats, surprise_mean=1.75)},
        {"stats": replace(original.stats, surprise_m2=0.25)},
        {"lineage": replace(original.lineage, origin="script_reply")},
        {"lineage": replace(original.lineage, prior_versions=(2,))},
        {"lineage": replace(original.lineage, source_root_ids=(OTHER_ROOT,))},
    ):
        assert SchemaItem(**item_fields(**changes)).content_sha256 != original.content_sha256
    child = replace(original.lineage, origin="child", parent_item_id="parent-1", parent_version=2)
    digest = SchemaItem(**item_fields(lineage=child)).content_sha256
    for lineage in (replace(child, parent_item_id="parent-2"), replace(child, parent_version=3)):
        assert SchemaItem(**item_fields(lineage=lineage)).content_sha256 != digest


def test_content_hash_preserves_float_values_that_need_an_integer_encoding():
    stats = SchemaStats(2, 1e23, 1e23)
    before = SchemaItem(**item_fields(stats=stats))
    after = SchemaItem(**item_fields(stats=replace(stats, surprise_mean=math.nextafter(1e23, math.inf))))
    assert before.content_sha256 != after.content_sha256


def test_content_hash_independent_of_input_mapping_insertion_order():
    branch = {OTHER_PATH: branch_state()[PATH], **branch_state()}
    support = {PATH: (2, 1, 0, 3), OTHER_PATH: (0, 1, 2, 3)}
    item = SchemaItem(**item_fields(branch=branch, active_support=support))
    reversed_branch = dict(reversed(tuple(branch.items())))
    other = SchemaItem(**item_fields(branch=reversed_branch, active_support=tuple(sorted(support.items()))))
    assert (item.active_support, tuple(item.branch())) == (
        ((OTHER_PATH, (0, 1, 2, 3)), (PATH, (2, 1, 0, 3))), (OTHER_PATH, PATH)
    )
    assert item.content_sha256 == other.content_sha256


@pytest.mark.parametrize("width", [32, 96])
def test_schema_item_requires_full_support_but_extractor_keeps_variable_top_k(tiny_model, width):
    model = tiny_model(width)
    reference = torch.linspace(0.1, 0.8, steps=8)
    _, short_support = extract_signature(
        model, (1, 2), ref_mean=reference, top_k=1
    )
    assert len(short_support) == 2
    assert all(len(indices) == 1 for _, indices in short_support)

    short_branch = {
        path: (
            torch.arange(RANK * width, dtype=torch.float32).reshape(RANK, width),
            torch.ones(width, RANK),
        )
        for path, _ in short_support
    }
    with bad_request("support"):
        SchemaItem(**item_fields(branch=short_branch, active_support=short_support))

    branch = {
        path: (
            torch.arange(RANK * width, dtype=torch.float32).reshape(RANK, width),
            torch.ones(width, RANK),
        )
        for path, _ in short_support
    }
    required = tuple(range(min(64, width)))
    full_support = tuple((path, required) for path, _ in short_support)
    item = SchemaItem(**item_fields(branch=branch, active_support=full_support))
    assert item.active_support == full_support

    shorter_support = tuple((path, required[:-1]) for path, _ in short_support)
    with bad_request("support"):
        SchemaItem(**item_fields(branch=branch, active_support=shorter_support))


def test_operational_updates_preserve_content_and_match_placement_contract():
    item = SchemaItem(**item_fields())
    assert item.to_placement() == Placement(item.item_id, item.version, item.content_sha256, "resident")
    consolidated = item.with_marks(consolidated_at=SleepIndex(3))
    for changed in (
        item.with_layer("lowered"), consolidated, item.with_marks(replaced_by="ridge-2"),
        item.with_marks(revoked=True), item.with_stats_usage(7, 1), item.with_stats_usage(2, 9),
    ):
        assert changed.meta != item.meta
        assert changed.content_sha256 == item.content_sha256
        assert changed.version == item.version and changed.payload_bytes == item.payload_bytes
        recomputed = SchemaItem(**item_fields(layer=changed.layer, stats=changed.stats, lineage=changed.lineage))
        assert recomputed.content_sha256 == item.content_sha256
        assert SchemaItem.from_meta(changed.meta, changed.branch()).content_sha256 == item.content_sha256
    assert consolidated.lineage.consolidated_at == SleepIndex(3)
    assert consolidated.with_marks(consolidated_at=None).meta == item.meta
    assert consolidated.with_layer("archived").lineage == consolidated.lineage
    assert check_move(consolidated.to_placement(), consolidated.with_layer("archived").to_placement()) is None
    assert check_consolidation(consolidated.to_placement(), SleepIndex(3)) is None
    with pytest.raises(ContractError) as caught:
        check_consolidation(consolidated.to_placement(), SleepIndex(2))
    assert caught.value.code == CLOCK_MISMATCH
    with bad_request():
        check_move(item.to_placement(), consolidated.with_layer("archived").to_placement())
    with bad_request():
        item.with_marks(origin="script_reply")
    with bad_request():
        item.with_stats_usage(3, True)


def test_name_tokens_are_text_only_with_multiplicity_and_closed_exclusions():
    text = "[Day 4] The Arden met Élan on Monday in March. Arden and Beren met Élan. Ordinary."
    assert extract_name_tokens(text, extra_common={"ordinary"}) == ("Arden", "Élan", "Arden", "Beren", "Élan")
    assert count_names(text, extra_common={"ORDINARY"}) == (("Arden", 2), ("Beren", 1), ("Élan", 2))
    assert dominant_label(count_names("Élan Arden")) == "Arden"
    assert dominant_label(count_names("Élan Élan Arden")) == "Élan"
    empty = SchemaItem(**item_fields(name_counts=count_names("The Day is Monday in May.")))
    assert empty.names == () and empty.label is None
    for text_arg, common in ((None, None), ("Arden", "Arden"), ("Arden", [2])):
        with bad_request():
            extract_name_tokens(text_arg, extra_common=common)


def test_piece_name_counts_keep_the_correct_later_label():
    combined = []
    for early_piece in ("Arden Arden Beren", "Arden Arden Arden Arden Beren"):
        total = Counter(dict(count_names(early_piece)))
        assert dominant_label(tuple(sorted(total.items()))) == "Arden"
        total.update(dict(count_names("Beren Beren")))
        combined.append(SchemaItem(**item_fields(name_counts=tuple(sorted(total.items())))))
    weak, strong = combined
    assert weak.name_counts == (("Arden", 2), ("Beren", 3)) and weak.label == "Beren"
    assert strong.name_counts == (("Arden", 4), ("Beren", 3)) and strong.label == "Arden"
    assert weak.content_sha256 != strong.content_sha256


class TinyMLP(nn.Module):
    def __init__(self, width):
        super().__init__()
        self.up_proj = nn.Linear(8, width, bias=False)
        self.down_proj = nn.Linear(width, 8, bias=False)

    def forward(self, hidden):
        return self.down_proj(self.up_proj(hidden).tanh())


class TinyLayer(nn.Module):
    def __init__(self, width):
        super().__init__()
        self.mlp = TinyMLP(width)

    def forward(self, hidden):
        return hidden + self.mlp(hidden)


class TinyModel(nn.Module):
    def __init__(self, width):
        super().__init__()
        self.config = SimpleNamespace(num_hidden_layers=2)
        self.embedding = nn.Embedding(12, 8)
        self.layers = nn.ModuleDict({"2": TinyLayer(width), "10": TinyLayer(width)})
        self.fail_after_first = False
        self.forward_modes = []

    def forward(self, *, input_ids, output_hidden_states=True, use_cache=False):
        self.forward_modes.append((self.training, torch.is_grad_enabled(), output_hidden_states, use_cache))
        hidden = self.embedding(input_ids)
        states = [hidden]
        for layer in self.layers.values():
            hidden = layer(hidden)
            states.append(hidden)
            if self.fail_after_first:
                raise RuntimeError("controlled forward failure")
        return SimpleNamespace(hidden_states=tuple(states))


@pytest.fixture
def tiny_model():
    def make(width):
        with torch.random.fork_rng(devices=[]):
            torch.manual_seed(27)
            return TinyModel(width)

    return make


def direct_signature(model, tokens, reference, top_k):
    """Compute the reference from plain layers without the attachment or extraction hooks."""
    hidden = model.embedding(torch.tensor(tokens))[None, ...]
    support = {}
    for index, layer in model.layers.items():
        activation = layer.mlp.up_proj(hidden).tanh()
        averages = activation.abs()[0].mean(dim=0)
        ranked = torch.argsort(averages, descending=True, stable=True).tolist()[:top_k]
        support[f"layers.{index}.mlp.down_proj"] = tuple(ranked)
        hidden = hidden + layer.mlp.down_proj(activation)
    key = torch.nn.functional.normalize(hidden.mean(dim=1)[0] - reference, dim=0)
    return key, support


@pytest.mark.parametrize("width", [96, 32])
def test_signature_matches_clean_model_with_nonzero_reference_and_attachment(tiny_model, width):
    clean = tiny_model(width)
    model = deepcopy(clean).train()
    tokens = (1, 3, 1, 4)
    reference = torch.linspace(0.2, 0.9, steps=8)
    with torch.no_grad():
        expected_key, expected_support = direct_signature(clean, tokens, reference, 64)
        plain_hidden = clean(input_ids=torch.tensor([tokens])).hidden_states[-1]
    assert [matrix.path for matrix in down_projections(model)] == [PATH, OTHER_PATH]
    with attach(model, init_seed=11) as attachment:
        rng = torch.Generator().manual_seed(31)
        branch = {path: (a, torch.randn(b.shape, generator=rng)) for path, (a, b) in attachment.state.items()}
        attachment.use(branch)
        with torch.no_grad():
            attached_hidden = model(input_ids=torch.tensor([tokens])).hidden_states[-1]
        assert not torch.allclose(attached_hidden, plain_hidden)
        with bad_request("bypass"):
            extract_signature(model, tokens, ref_mean=reference)
        key, support = extract_signature(model, tokens, ref_mean=reference, attachment=attachment)
        torch.testing.assert_close(key, expected_key, rtol=0.0, atol=1e-7)
        assert support == tuple(sorted(expected_support.items()))
        assert tuple(path for path, _ in support) == (OTHER_PATH, PATH)
        assert all(len(indices) == min(width, 64) for _, indices in support)
        assert model.training and model.forward_modes[-1] == (False, False, True, False)
        assert key.device.type == "cpu" and key.dtype == torch.float32
        assert key.is_contiguous() and not key.requires_grad
        assert attachment.attached
        with torch.no_grad():
            after = model(input_ids=torch.tensor([tokens])).hidden_states[-1]
        torch.testing.assert_close(after, attached_hidden, rtol=0.0, atol=0.0)


def test_support_uses_mean_absolute_activations_and_keeps_lower_index_at_cutoff(tiny_model):
    model = tiny_model(96)
    with torch.no_grad():
        model.embedding.weight.zero_()
        model.embedding.weight[1, 0] = model.embedding.weight[2, 1] = 1.0
        for layer in model.layers.values():
            layer.mlp.down_proj.weight.zero_()
            up = layer.mlp.up_proj.weight
            up.zero_()
            up[:, :2] = 1.0
            up[0, :2] = torch.tensor([-3.0, 3.0])
            up[1, :2] = -2.0
    reference = (0.1,) * 8
    key, support = extract_signature(model, (1, 2), ref_mean=reference)
    assert support == ((OTHER_PATH, tuple(range(64))), (PATH, tuple(range(64))))
    with torch.no_grad():
        for layer in model.layers.values():
            layer.mlp.up_proj.weight.neg_()
    flipped, flipped_support = extract_signature(model, (1, 2), ref_mean=reference)
    assert flipped_support == support
    assert torch.equal(flipped, key)
    assert extract_signature(model, (1, 2), ref_mean=reference, top_k=2)[1] == ((OTHER_PATH, (0, 1)), (PATH, (0, 1)))


def test_reference_is_required_by_default(tiny_model):
    model = tiny_model(32)
    try:
        extract_signature(model, (1, 2))
    except FormatError as error:
        assert error.code == BAD_REQUEST and "ref_mean" in error.message
    else:
        raise AssertionError("extraction accepted a missing reference")
    assert not model.forward_modes
    key, support = extract_signature(model, (1, 2), allow_zero_ref=True)
    with bad_request("ref_mean"):
        extract_signature(model, (1, 2), ref_mean=[0.0] * 8)
    explicit, explicit_support = extract_signature(
        model, (1, 2), ref_mean=[0.0] * 8, allow_zero_ref=True
    )
    assert torch.equal(key, explicit) and support == explicit_support


@pytest.mark.parametrize("reference", [torch.zeros(8), (0.0,) * 8])
def test_explicit_zero_reference_is_opt_in_for_tensor_and_sequence(tiny_model, reference):
    model = tiny_model(32)
    with bad_request("ref_mean"):
        extract_signature(model, (1, 2), ref_mean=reference)

    nonzero = torch.linspace(0.1, 0.8, steps=8)
    default_nonzero, default_support = extract_signature(
        model, (1, 2), ref_mean=nonzero
    )
    flagged_nonzero, flagged_support = extract_signature(
        model, (1, 2), ref_mean=nonzero, allow_zero_ref=True
    )
    assert torch.equal(default_nonzero, flagged_nonzero)
    assert default_support == flagged_support

    key, support = extract_signature(model, (1, 2), allow_zero_ref=True)
    explicit, explicit_support = extract_signature(
        model, (1, 2), ref_mean=reference, allow_zero_ref=True
    )
    assert torch.equal(key, explicit) and support == explicit_support


@pytest.mark.parametrize("token_ids, options", [
    ((), {}), ([True], {}), ([1.0], {}), ("12", {}), (b"12", {}), ([2**64], {}),
    ([1], {"top_k": False}), ([1], {"top_k": 0}), ([1], {"top_k": 2.0}),
    ([1], {"ref_mean": torch.ones(1, 8)}), ([1], {"ref_mean": torch.ones(7)}),
    ([1], {"ref_mean": (float("nan"),) * 8}), ([1], {"ref_mean": torch.full((8,), float("inf"))}),
    ([1], {"ref_mean": (True,) * 8}), ([1], {"ref_mean": "12345678"}),
    ([1], {"allow_zero_ref": 1}),
])
def test_signature_rejects_invalid_tokens_top_k_and_references(tiny_model, token_ids, options):
    model = tiny_model(32)
    with bad_request():
        extract_signature(model, token_ids, **{"ref_mean": (0.0,) * 8, **options})
    assert model.training and all(not layer.mlp.down_proj._forward_pre_hooks for layer in model.layers.values())


def test_signature_rejects_zero_center_and_nonfinite_norm(tiny_model):
    model = tiny_model(32)
    with torch.no_grad():
        for parameter in model.parameters():
            parameter.zero_()
    for reference in (torch.zeros(8), torch.full((8,), 1e-13), torch.full((8,), 1e30)):
        with bad_request("norm"):
            extract_signature(model, [1], ref_mean=reference, allow_zero_ref=True)


def test_signature_rejects_wrong_detached_and_unrecognized_attachments(tiny_model):
    model, other = tiny_model(32), tiny_model(32)
    reference = torch.ones(8)
    with attach(other) as attachment:
        with bad_request("attachment"):
            extract_signature(model, (1,), ref_mean=reference, attachment=attachment)
    with bad_request("attachment"):
        extract_signature(other, (1,), ref_mean=reference, attachment=attachment)
    with bad_request("attachment"):
        extract_signature(model, (1,), ref_mean=reference, attachment=object())


@pytest.mark.parametrize("training", [True, False])
def test_failed_forward_restores_mode_existing_hooks_and_bypass(tiny_model, training):
    model = tiny_model(32).train(training)
    first = model.layers["2"].mlp.down_proj
    calls = []
    with first.register_forward_pre_hook(lambda *_: calls.append(True)), attach(model) as attachment:
        before = dict(first._forward_pre_hooks)
        model.fail_after_first = True
        with pytest.raises(RuntimeError, match="controlled forward failure"):
            extract_signature(model, (1, 2), ref_mean=torch.ones(8), attachment=attachment)
        assert calls == [True]
        assert model.training is training
        assert model.forward_modes == [(False, False, True, False)]
        assert dict(first._forward_pre_hooks) == before
        assert not model.layers["10"].mlp.down_proj._forward_pre_hooks
        assert attachment.attached and not attachment._bypass


@pytest.mark.parametrize("width", [32, 96])
@pytest.mark.parametrize("fail_forward", [False, True])
def test_signature_restores_each_named_module_training_flag(tiny_model, width, fail_forward):
    model = tiny_model(width).train()
    model.layers["2"].eval()
    model.layers["2"].mlp.up_proj.train()
    before = {name: module.training for name, module in model.named_modules()}
    assert len(set(before.values())) == 2

    with attach(model) as attachment:
        model.fail_after_first = fail_forward
        if fail_forward:
            with pytest.raises(RuntimeError, match="controlled forward failure"):
                extract_signature(
                    model, (1, 2), ref_mean=torch.ones(8), attachment=attachment
                )
        else:
            key, support = extract_signature(
                model, (1, 2), ref_mean=torch.ones(8), attachment=attachment
            )
            assert key.numel() == 8 and len(support) == 2

        assert {name: module.training for name, module in model.named_modules()} == before


def test_store_imports_stay_inside_the_learner_boundary():
    paths = sorted((REPO / "fcl/model/store").rglob("*.py"))
    assert {"__init__.py", "item.py", "extract.py"} <= {path.name for path in paths}
    forbidden = {"data_ext", "oracle", "oracles", "banks", "evaluator", "eval"}
    for path in paths:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                imports = [alias.name for alias in node.names]
                if isinstance(node, ast.ImportFrom) and node.module:
                    imports.append(node.module)
                for module in imports:
                    assert not forbidden.intersection(module.split(".")), (path, node.lineno, module)


@pytest.mark.parametrize("module", ["fcl.model.contracts", "fcl.model.groups.binding"])
def test_lightweight_model_entry_points_keep_heavy_modules_out_of_cold_import(module):
    command = """
from importlib import import_module
import sys

heavy = {'torch', 'transformers'}
assert not heavy.intersection(sys.modules)
import_module(sys.argv[1])
assert not heavy.intersection(name.split('.')[0] for name in sys.modules)
assert 'fcl.model.store' not in sys.modules
"""
    result = subprocess.run(
        ["nice", "-n", "10", sys.executable, "-B", "-c", command, module],
        cwd=REPO, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "OMP_NUM_THREADS": "2"},
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr

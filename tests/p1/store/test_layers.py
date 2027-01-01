"""Physical tier placement, policy moves, and branch preservation at the slot."""

from __future__ import annotations

import ast
import copy
import math
import os
import stat
import subprocess
import sys
import weakref
from dataclasses import asdict, replace
from enum import StrEnum
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import torch
from safetensors.torch import save
from torch import nn

import fcl.model.store as store_api
import fcl.model.store.tiers as tiers_module
from fcl.contracts.adapter import StateSize
from fcl.contracts.clock import SegmentClock
from fcl.contracts.errors import BAD_REQUEST, BUDGET_EXCEEDED, ContractError, FormatError
from fcl.contracts.meter import MeterRecorder
from fcl.contracts.prompt import PROMPT_TEMPLATE_SHA256, RETRY_LIMIT
from fcl.contracts.vocab import STORE_LAYERS
from fcl.model.contracts import placement
from fcl.model.contracts.arms import arm_manifest, definition
from fcl.model.contracts.clocks import (
    Clocks,
    Experience,
    OptimizerStep,
    RecursionIndex,
    SleepIndex,
    TokenPosition,
)
from fcl.model.contracts.judging import Candidate, JudgeTrace
from fcl.model.contracts.record_checks import check_against_ledger, check_records
from fcl.model.contracts.records import RECORD_FIELDS, encode_record, parse_records
from fcl.model.fast.attach import attach, bit_differences, full_logits
from fcl.model.fast.branch import RANK, State, tensor_sha256
from fcl.model.fast.write import write_steps
from fcl.model.store import (
    SchemaItem,
    SchemaLineage,
    SchemaStats,
    SlotLoadRecord,
    StoreMoveEvent,
    StorePolicy,
    deserialize_branch_bytes,
    serialize_branch_bytes,
    to_model_store_record,
)
from fcl.model.store.tiers import TieredStore


def _item(
    item_id="item", *, layer="resident", version=1, step=0, value=1.0,
    branch: State | None = None,
) -> SchemaItem:
    if branch is None:
        branch = {
            "layers.2.mlp.down_proj": (torch.full((RANK, 4), value), torch.zeros(3, RANK)),
            "layers.10.mlp.down_proj": (torch.ones(RANK, 5), torch.full((2, RANK), -value)),
        }
    return SchemaItem(
        item_id=item_id, version=version, layer=layer, key=torch.tensor([1.0, 0.0]),
        name_counts=(("Cedar", 2),),
        active_support={
            path: tuple(range(min(64, pair[0].shape[1]))) for path, pair in branch.items()
        },
        branch=branch, stats=SchemaStats(last_used_step=step), lineage=SchemaLineage(),
    )


@pytest.fixture
def store(tmp_path):
    return TieredStore(tmp_path / "archive", StorePolicy(k_res=1, archive_after_idle=5))


@pytest.mark.parametrize("copier", (copy.copy, copy.deepcopy), ids=("copy", "deepcopy"))
def test_tiered_store_cannot_be_copied(store, copier):
    with pytest.raises(FormatError) as raised:
        copier(store)

    assert raised.value.code == BAD_REQUEST
    assert raised.value.message == "TieredStore cannot be copied"


def _bad_request(match=""):
    return pytest.raises(FormatError, match=f"^{BAD_REQUEST}:.*{match}")


def _tensor_refs(state):
    return tuple(weakref.ref(tensor) for pair in state.values() for tensor in pair)


def _assert_branch_bits(actual, expected):
    assert actual.keys() == expected.keys()
    assert tensor_sha256(actual) == tensor_sha256(expected)
    for path in expected:
        for left, right in zip(actual[path], expected[path], strict=True):
            assert bit_differences(left, right) == 0


def _assert_placement(store, *, resident=(), lowered=(), archived=()):
    assert set(store._resident) == set(resident)
    assert set(store._lowered) == set(lowered)
    assert set(store._archived) == set(archived)
    assert all(isinstance(branch, dict) for branch in store._resident.values())
    assert all(type(data) is bytes for data in store._lowered.values())
    assert all(type(path) is str for path in store._archived.values())
    expected_ids = tuple(sorted((*resident, *lowered, *archived)))
    assert store.item_ids() == expected_ids
    assert store.item_count == len(expected_ids)
    assert tuple(meta.item_id for meta in store.metas()) == expected_ids
    for layer, ids in zip(STORE_LAYERS, (resident, lowered, archived), strict=True):
        assert store.layer_counts()[layer] == len(ids)
        assert all(store.get_meta(item_id).layer == layer for item_id in ids)


@pytest.mark.parametrize("bad", [0, -1, True, 1.0, None])
def test_policy_requires_positive_exact_integers(bad):
    with _bad_request("k_res"):
        StorePolicy(k_res=bad, archive_after_idle=1)
    with _bad_request("archive_after_idle"):
        StorePolicy(k_res=1, archive_after_idle=bad)


@pytest.mark.parametrize("bad", [-1.0, float("inf"), float("nan"), True])
def test_timings_require_nonnegative_finite_values(bad):
    with _bad_request("wall_ms"):
        StoreMoveEvent("item", 1, "0" * 64, "resident", "lowered", 16, bad)
    with _bad_request("load_ms"):
        SlotLoadRecord("item", 1, bad)


def test_serialization_is_deterministic_and_bit_exact():
    a = torch.arange(32, dtype=torch.float32).reshape(4, RANK).T
    b = torch.zeros(3, RANK)
    b[0, 0] = -0.0
    branch = {"a.b": (a, b), "a": (b.T, a.T)}
    item = _item(branch=branch)
    data = serialize_branch_bytes(branch)
    assert data == serialize_branch_bytes(dict(reversed(tuple(branch.items()))))
    restored = deserialize_branch_bytes(data, expected_meta=item.meta)
    _assert_branch_bits(restored, branch)
    restored["a.b"][0].zero_()
    _assert_branch_bits(deserialize_branch_bytes(data), branch)
    with _bad_request("payload_bytes"):
        deserialize_branch_bytes(data, expected_meta=replace(item.meta, payload_bytes=0))
    with _bad_request("content_sha256"):
        deserialize_branch_bytes(data, expected_meta=replace(item.meta, version=2))
    shaped = _item(branch={"projection": (torch.ones(RANK, 96), torch.ones(3, RANK))})
    same_size = {"projection": (torch.ones(RANK, 95), torch.ones(4, RANK))}
    with _bad_request("content_sha256"):
        deserialize_branch_bytes(serialize_branch_bytes(same_size), expected_meta=shaped.meta)
    with _bad_request():
        serialize_branch_bytes({})


@pytest.mark.parametrize(
    "defect", ["empty", "missing-pair", "extra-key", "empty-path", "dtype", "rank", "shape",
               "empty-tensor", "nonfinite", "truncated"],
)
def test_invalid_serialized_branch_is_rejected(defect):
    a, b = torch.ones(RANK, 4), torch.ones(3, RANK)
    tensors = {"p.a": a, "p.b": b}
    if defect == "empty":
        tensors.clear()
    elif defect == "missing-pair":
        del tensors["p.b"]
    elif defect == "extra-key":
        tensors["p.bias"] = torch.ones(3)
    elif defect == "empty-path":
        tensors = {".a": a, ".b": b}
    elif defect == "dtype":
        tensors["p.a"] = a.double()
    elif defect == "rank":
        tensors["p.a"] = a[1:].contiguous()
    elif defect == "shape":
        tensors["p.a"] = a.flatten()
    elif defect == "empty-tensor":
        tensors["p.b"] = b[:0]
    elif defect == "nonfinite":
        b[0, 0] = float("nan")
    data = save(tensors)
    if defect == "truncated":
        data = data[:-1]
    with _bad_request():
        deserialize_branch_bytes(data)


def test_physical_placement_and_logical_vs_transferred_bytes(store):
    item = _item()
    store.register_item(item)
    _assert_placement(store, resident=("item",))
    initial_refs = _tensor_refs(store._resident["item"])
    expected = item.branch()
    copy = store.load_branch_copy("item")
    next(iter(copy.values()))[0].fill_(91.0)
    _assert_branch_bits(store.load_branch_copy("item"), expected)
    payload_size = item.payload_bytes
    serialized_size = len(serialize_branch_bytes(expected))
    assert serialized_size > payload_size

    source = "resident"
    for target in ("lowered", "archived", "resident", "archived", "resident"):
        event = store.move_layer("item", target)
        assert (event.source, event.target, event.version) == (source, target, item.version)
        assert event.content_sha256 == item.content_sha256
        assert type(event.moved_bytes) is int
        physical_size = payload_size if target == "resident" else serialized_size
        assert event.moved_bytes == physical_size
        assert math.isfinite(event.wall_ms) and event.wall_ms >= 0.0
        _assert_placement(store, **{target: ("item",)})
        _assert_branch_bits(store.load_branch_copy("item"), expected)
        assert all(ref() is None for ref in initial_refs)
        assert store.store_bytes_by_layer() == dict.fromkeys(STORE_LAYERS, 0) | {
            target: payload_size,
        }
        assert store.total_payload_bytes == payload_size
        assert store.serialized_bytes_by_layer() == dict.fromkeys(STORE_LAYERS, 0) | {
            target: physical_size,
        }
        if target == "archived":
            name = store.archived_relpath("item")
            assert name == "item.v1.safetensors"
            assert (store.archive_dir / name).stat().st_size == physical_size
        else:
            assert list(store.archive_dir.iterdir()) == []
            with _bad_request("not archived"):
                store.archived_relpath("item")
        source = target


@pytest.mark.parametrize("initial", STORE_LAYERS)
@pytest.mark.parametrize("destination", STORE_LAYERS)
def test_register_and_replace_own_one_current_payload(store, initial, destination):
    old = _item(layer=initial)
    store.register_item(old)
    _assert_placement(store, **{initial: ("item",)})
    _assert_branch_bits(store.load_branch_copy(old.item_id), old.branch())
    with _bad_request("already registered"):
        store.register_item(_item(layer=destination))
    new = _item(layer=destination, version=2, value=2.0)
    store.replace_item(new)
    _assert_placement(store, **{destination: ("item",)})
    assert store.get_meta("item") == new.meta
    _assert_branch_bits(store.load_branch_copy("item"), new.branch())
    if initial == "archived":
        previous = store.archive_dir / "item.v1.safetensors"
        history = deserialize_branch_bytes(previous.read_bytes(), expected_meta=old.meta)
        _assert_branch_bits(history, old.branch())
        live_archived_bytes = (
            (store.archive_dir / store.archived_relpath("item")).stat().st_size
            if destination == "archived" else 0
        )
        assert store.serialized_bytes_by_layer()["archived"] == live_archived_bytes
        assert previous.exists()
    with _bad_request("not registered"):
        store.replace_item(_item("absent"))


def test_update_meta_allows_operational_changes_only(store):
    item = _item(layer="archived")
    store.register_item(item)
    original = store.get_meta("item")
    updated = original.with_marks(consolidated_at=SleepIndex(2), replaced_by="next")
    updated = updated.with_stats_usage(8, 2)
    store.update_meta("item", updated)
    assert store.get_meta("item") == updated
    filename = store.archive_dir / store.archived_relpath("item")
    disk_bytes = filename.read_bytes()
    for change in (
        {"item_id": "different"}, {"version": 2}, {"layer": "lowered"},
        {"content_sha256": "1" * 64}, {"payload_bytes": 0}, {"key": (0.0, 1.0)},
        {"key": (1.0, -0.0)},
        {"stats": updated.stats.welford_update(1.5, step=8)},
    ):
        with _bad_request("preserve"):
            store.update_meta("item", replace(updated, **change))
    assert store.get_meta("item") == updated
    assert filename.read_bytes() == disk_bytes
    _assert_branch_bits(store.load_branch_copy("item"), item.branch())


def test_update_meta_rejects_reversing_lifecycle_marks(store):
    store.register_item(_item())
    original = store.get_meta("item")
    marked = original.with_marks(
        consolidated_at=SleepIndex(2), revoked=True, replaced_by="next",
    )
    store.update_meta("item", marked)

    for reverted in (
        marked.with_marks(revoked=False),
        marked.with_marks(consolidated_at=None),
        marked.with_marks(replaced_by=None),
        marked.with_marks(replaced_by="other"),
    ):
        with _bad_request():
            store.update_meta("item", reverted)
        assert store.get_meta("item") == marked


def test_replace_item_rejects_reversing_lifecycle_marks(store):
    item = _item()
    store.register_item(item)
    marked = item.with_marks(
        consolidated_at=SleepIndex(2), revoked=True, replaced_by="next",
    )
    store.update_meta(item.item_id, marked.meta)
    expected_meta = store.get_meta(item.item_id)
    expected_branch = store.load_branch_copy(item.item_id)

    for reverted in (
        marked.with_marks(revoked=False),
        marked.with_marks(consolidated_at=None),
        marked.with_marks(replaced_by=None),
        marked.with_marks(replaced_by="other"),
    ):
        with _bad_request():
            store.replace_item(reverted)
        assert store.get_meta(item.item_id) == expected_meta
        _assert_placement(store, resident=(item.item_id,))
        _assert_branch_bits(store.load_branch_copy(item.item_id), expected_branch)


def test_tiered_store_is_not_part_of_public_store_api():
    assert "TieredStore" not in store_api.__all__
    assert not hasattr(store_api, "TieredStore")


def test_tiered_store_rejects_string_subclasses(store):
    class Text(StrEnum):
        ITEM = "item"
        ARCHIVED = "archived"

    with _bad_request("archive directory"):
        TieredStore(Text.ITEM, store.policy)
    store.register_item(_item())
    assert not store.has_item(Text.ITEM)
    with _bad_request("not registered"):
        store.get_meta(Text.ITEM)
    with _bad_request("target store layer"):
        store.move_layer("item", Text.ARCHIVED)
    with _bad_request("protect_ids"):
        store.apply_policy(0, protect_ids=(Text.ITEM,))
    with _bad_request("protect_ids"):
        store.apply_policy(0, protect_ids=("item", Text.ITEM))
    with _bad_request("branch paths"):
        serialize_branch_bytes({Text.ITEM: (torch.ones(RANK, 4), torch.ones(3, RANK))})


def test_tiered_store_reinitialization_preserves_existing_state(tmp_path):
    archive_dir = tmp_path / "archive"
    policy = StorePolicy(k_res=2, archive_after_idle=8)
    store = TieredStore(archive_dir, policy)
    resident = _item("resident", step=3)
    lowered = _item("lowered", layer="lowered", step=2, value=2.0)
    store.register_item(resident)
    store.register_item(lowered)

    with pytest.raises(FormatError) as raised:
        TieredStore.__init__(store, tmp_path / "replacement", StorePolicy(1, 9))

    assert raised.value.code == BAD_REQUEST
    assert store.archive_dir == archive_dir
    assert store.policy == policy
    assert not (tmp_path / "replacement").exists()
    _assert_placement(store, resident=("resident",), lowered=("lowered",))
    assert store.get_meta("resident") == resident.meta
    assert store.get_meta("lowered") == lowered.meta
    _assert_branch_bits(store.load_branch_copy("resident"), resident.branch())
    _assert_branch_bits(store.load_branch_copy("lowered"), lowered.branch())


@pytest.mark.parametrize(
    "store_type", (TieredStore, store_api.SchemaStore), ids=("tiered", "schema"),
)
def test_invalid_archive_path_does_not_create_missing_parent(tmp_path, store_type):
    missing_parent = tmp_path / "missing_parent"
    archive_dir = missing_parent / "bad\x00dir"

    with pytest.raises(FormatError) as raised:
        store_type(archive_dir, StorePolicy(1, 5))

    assert raised.value.code == BAD_REQUEST
    assert not missing_parent.exists()


def test_archive_directory_rejects_links_traversal_and_non_directories(tmp_path):
    policy = StorePolicy(1, 5)
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    missing_link = tmp_path / "missing-link"
    missing_link.symlink_to(tmp_path / "missing", target_is_directory=True)
    plain = tmp_path / "plain"
    plain.touch()
    fifo = tmp_path / "pipe"
    os.mkfifo(fifo)
    for unsafe in (link, link / "nested", missing_link, real / ".." / "escape", plain, fifo):
        with _bad_request("archive"):
            TieredStore(unsafe, policy)
    assert list(real.iterdir()) == []
    assert not (tmp_path / "escape").exists()


@pytest.mark.parametrize("path_kind", ["file", "link", "dangling-link", "directory", "fifo"])
def test_archive_collision_keeps_the_source_and_the_existing_path(store, path_kind):
    item = _item()
    store.register_item(item)
    destination = store.archive_dir / "item.v1.safetensors"
    outside = store.archive_dir.parent / "outside"
    if path_kind == "file":
        destination.write_bytes(serialize_branch_bytes(item.branch()))
    elif path_kind == "link":
        outside.write_bytes(b"other file")
        destination.symlink_to(outside)
    elif path_kind == "dangling-link":
        destination.symlink_to(outside)
    elif path_kind == "directory":
        destination.mkdir()
    else:
        os.mkfifo(destination)
    prior = destination.lstat()
    meter = Mock(spec=["store_move"])
    with _bad_request("archive"):
        store.move_layer("item", "archived", meter=meter)
    with _bad_request("archive"):
        with store._transaction():
            store.move_layer("item", "archived", meter=meter)
    with _bad_request("archive"):
        store.replace_item(item.with_layer("archived"))
    empty_store = TieredStore(store.archive_dir, store.policy)
    with _bad_request("archive"):
        empty_store.register_item(item.with_layer("archived"))
    _assert_placement(empty_store)
    meter.store_move.assert_not_called()
    _assert_placement(store, resident=("item",))
    _assert_branch_bits(store.load_branch_copy("item"), item.branch())
    after = destination.lstat()
    assert (after.st_ino, after.st_mode, after.st_size) == (
        prior.st_ino, prior.st_mode, prior.st_size,
    )
    assert sorted(store.archive_dir.iterdir()) == [destination]
    if path_kind == "link":
        assert outside.read_bytes() == b"other file"
    if path_kind == "dangling-link":
        assert not outside.exists()


def test_archive_destination_preflight_leaves_existing_path_and_item_untouched(store):
    item = _item()
    store.register_item(item)
    destination = store.archive_dir / "item.v1.safetensors"
    destination.write_bytes(b"existing")
    before = destination.lstat()

    with _bad_request("archive"):
        store._check_archive_destination(item.meta)

    assert store.get_meta("item") == item.meta
    assert store._resident["item"] is not None
    after = destination.lstat()
    assert (after.st_dev, after.st_ino, after.st_mode, after.st_size) == (
        before.st_dev, before.st_ino, before.st_mode, before.st_size,
    )
    assert destination.read_bytes() == b"existing"


def test_transaction_rolls_back_created_archives_and_policy_state(store):
    items = (_item("a"), _item("b"))
    for item in items:
        store.register_item(item)
    resident_refs = {item.item_id: store._resident[item.item_id] for item in items}
    original_error = ContractError(BUDGET_EXCEEDED, "store move limit")
    calls = 0
    meter = Mock(spec=["store_move"])

    def fail_second_move(**kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise original_error

    meter.store_move.side_effect = fail_second_move

    with pytest.raises(ContractError) as caught:
        with store._transaction():
            store._apply_policy(5, meter=meter, protect_ids=(), move=store.move_layer)

    assert caught.value is original_error
    assert all(store.get_meta(item.item_id) is item.meta for item in items)
    assert all(store._resident[item.item_id] is resident_refs[item.item_id] for item in items)
    assert store.layer_counts() == {"resident": 2, "lowered": 0, "archived": 0}
    assert store._last_policy_step == 0
    assert list(store.archive_dir.iterdir()) == []


def test_transaction_defers_archived_source_removal_until_commit(store):
    store.register_item(_item(layer="archived"))
    filename = store.archive_dir / store.archived_relpath("item")
    previous_bytes = filename.read_bytes()
    previous_stat = filename.stat()
    original_error = RuntimeError("transaction aborted")

    with pytest.raises(RuntimeError) as caught:
        with store._transaction():
            store.move_layer("item", "resident")
            assert filename.exists()
            raise original_error

    assert caught.value is original_error
    assert store.get_meta("item").layer == "archived"
    assert store.archive_dir / store.archived_relpath("item") == filename
    restored_stat = filename.stat()
    assert (restored_stat.st_dev, restored_stat.st_ino) == (
        previous_stat.st_dev, previous_stat.st_ino,
    )
    assert filename.read_bytes() == previous_bytes

    with store._transaction():
        store.move_layer("item", "resident")
    assert store.get_meta("item").layer == "resident"
    assert list(store.archive_dir.iterdir()) == []


def test_transaction_preserves_generic_io_error_while_standalone_wraps_it(store, monkeypatch):
    item = _item()
    store.register_item(item)
    original_error = OSError("injected archive I/O error")

    def fail_archive(*args, **kwargs):
        raise original_error

    monkeypatch.setattr(tiers_module, "_write_archive", fail_archive)
    with _bad_request("archive"):
        store.move_layer("item", "archived")
    with pytest.raises(OSError) as caught:
        with store._transaction():
            store.move_layer("item", "archived")

    assert caught.value is original_error
    assert store.get_meta("item") == item.meta
    assert store.layer_counts() == {"resident": 1, "lowered": 0, "archived": 0}
    assert list(store.archive_dir.iterdir()) == []


@pytest.mark.parametrize(
    "defect", ["symlink", "directory", "fifo", "missing", "bad-bytes", "other-branch"],
)
def test_archived_load_checks_file_kind_and_content(store, defect):
    store.register_item(_item(layer="archived"))
    filename = store.archive_dir / store.archived_relpath("item")
    original = filename.read_bytes()
    filename.unlink()
    if defect == "symlink":
        plain = store.archive_dir.parent / "plain"
        plain.write_bytes(original)
        filename.symlink_to(plain)
    elif defect == "directory":
        filename.mkdir()
    elif defect == "fifo":
        os.mkfifo(filename)
    elif defect == "bad-bytes":
        filename.write_bytes(original[:10])
    elif defect == "other-branch":
        filename.write_bytes(serialize_branch_bytes(_item(value=9.0).branch()))
    with _bad_request():
        store.load_branch_copy("item")
    _assert_placement(store, archived=("item",))


@pytest.mark.parametrize("escape", ["absolute", "parent", "nested"])
def test_archived_relative_filename_cannot_escape_the_archive(store, escape):
    store.register_item(_item(layer="archived"))
    name = store.archived_relpath("item")
    unsafe = {"absolute": str(store.archive_dir / name), "parent": f"../{name}",
              "nested": f"internal/{name}"}
    store._archived["item"] = unsafe[escape]
    with _bad_request("filename"):
        store.load_branch_copy("item")


def test_archive_parent_is_rechecked_at_each_access(tmp_path):
    parent = tmp_path / "parent"
    store = TieredStore(parent / "archive", StorePolicy(1, 5))
    store.register_item(_item(layer="archived"))
    hidden = tmp_path / "hidden"
    parent.rename(hidden)
    parent.symlink_to(hidden, target_is_directory=True)
    with _bad_request("archive"):
        store.load_branch_copy("item")
    with _bad_request("archive"):
        store.serialized_bytes_by_layer()
    with _bad_request("archive"):
        store.register_item(_item("other", layer="archived"))
    assert store.item_ids() == ("item",)
    assert sorted(path.name for path in (hidden / "archive").iterdir()) == ["item.v1.safetensors"]


@pytest.mark.parametrize("failure", ["rename", "readback", "durability"])
def test_failed_archive_write_is_retryable_without_a_partial_move(store, monkeypatch, failure):
    item = _item()
    store.register_item(item)
    meter = Mock(spec=["store_move"])
    fsync = os.fsync
    rename = os.replace

    def reject_rename(*args, **kwargs):
        raise OSError("rename failed")

    def corrupt_staged_file(source, target, **kwargs):
        rename(source, target, **kwargs)
        fd = os.open(target, os.O_WRONLY | os.O_NOFOLLOW, dir_fd=kwargs["dst_dir_fd"])
        with os.fdopen(fd, "wb") as handle:
            handle.truncate(2)

    def reject_directory_sync(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            raise OSError("directory sync failed")
        fsync(fd)

    with monkeypatch.context() as changes:
        if failure == "rename":
            changes.setattr(os, "replace", reject_rename)
        elif failure == "readback":
            changes.setattr(os, "replace", corrupt_staged_file)
        else:
            changes.setattr(os, "fsync", reject_directory_sync)
        with _bad_request("serialized branch" if failure == "readback" else "archive"):
            store.move_layer("item", "archived", meter=meter)
    assert list(store.archive_dir.iterdir()) == []
    assert store.get_meta("item") == item.meta
    _assert_branch_bits(store.load_branch_copy("item"), item.branch())
    meter.store_move.assert_not_called()
    assert store.move_layer("item", "archived", meter=meter).target == "archived"
    meter.store_move.assert_called_once()


def test_move_checks_placement_and_same_layer_is_an_immediate_noop(store, monkeypatch):
    item = _item()
    store.register_item(item)
    checked = Mock(wraps=placement.check_move)
    monkeypatch.setattr(placement, "check_move", checked)
    meter = Mock(spec=["store_move"])
    assert store.move_layer("item", "resident", meter=meter) is None
    checked.assert_not_called()
    meter.store_move.assert_not_called()
    with _bad_request("target"):
        store.move_layer("item", "unknown", meter=meter)
    with _bad_request("registered"):
        store.move_layer("missing", "resident", meter=meter)
    event = store.move_layer("item", "lowered", meter=meter)
    checked.assert_called_once_with(item.to_placement(), item.with_layer("lowered").to_placement())
    meter.store_move.assert_called_once_with(
        source="resident", target="lowered", moved_bytes=event.moved_bytes, wall_ms=event.wall_ms,
    )


def test_revoked_item_can_archive_and_cannot_move_back(store):
    store.register_item(_item().with_marks(revoked=True))
    meter = Mock(spec=["store_move"])
    assert store.move_layer("item", "resident", meter=meter) is None
    with _bad_request("revoked"):
        store.move_layer("item", "lowered", meter=meter)
    meter.store_move.assert_not_called()
    assert store.move_layer("item", "archived", meter=meter).source == "resident"
    with _bad_request("revoked"):
        store.move_layer("item", "resident", meter=meter)
    assert store.get_meta("item").lineage.revoked
    assert meter.store_move.call_count == 1


def test_budget_error_propagates_after_the_move_and_retry_is_noop(store):
    item = _item(layer="lowered")
    store.register_item(item)
    error = ContractError(BUDGET_EXCEEDED, "store move limit")
    meter = Mock(spec=["store_move"])
    meter.store_move.side_effect = error
    with pytest.raises(ContractError) as raised:
        store.move_layer("item", "archived", meter=meter)
    assert raised.value is error and raised.value.code == BUDGET_EXCEEDED
    _assert_placement(store, archived=("item",))
    _assert_branch_bits(store.load_branch_copy("item"), item.branch())
    assert store.move_layer("item", "archived", meter=meter) is None
    meter.store_move.assert_called_once()


def test_policy_demotes_all_overflow_in_lru_and_id_order(store):
    for item_id, step in (("z", 2), ("b", 2), ("a", 2), ("older", 1)):
        store.register_item(_item(item_id, step=step))
    meter = Mock(spec=["store_move"])
    moves = store.apply_policy(2, meter=meter)
    assert [(move.item_id, move.source, move.target) for move in moves] == [
        ("older", "resident", "lowered"), ("a", "resident", "lowered"),
        ("b", "resident", "lowered"),
    ]
    _assert_placement(store, resident=("z",), lowered=("a", "b", "older"))
    assert meter.store_move.call_count == 3


def test_policy_reselects_live_lru_after_move_callback_touches_next_item(tmp_path):
    store = TieredStore(tmp_path / "archive", StorePolicy(k_res=1, archive_after_idle=20))
    for item_id in ("a", "b", "c"):
        store.register_item(_item(item_id))
    meter = Mock(spec=["store_move"])

    def touch_next(**_event):
        if meter.store_move.call_count == 1:
            meta = store.get_meta("b")
            store.update_meta("b", meta.with_stats_usage(5, meta.stats.use_count + 1))

    meter.store_move.side_effect = touch_next
    moves = store.apply_policy(5, meter=meter)

    assert [(move.item_id, move.source, move.target) for move in moves] == [
        ("a", "resident", "lowered"), ("c", "resident", "lowered"),
    ]
    assert store.get_meta("b").stats.last_used_step == 5
    _assert_placement(store, resident=("b",), lowered=("a", "c"))
    assert meter.store_move.call_count == 2


def test_policy_archives_both_source_layers_at_idle_boundaries(store):
    for item in (_item("z", step=2), _item("a", layer="lowered", step=2),
                 _item("next", layer="lowered", step=3)):
        store.register_item(item)
    assert store.apply_policy(6) == ()
    moves = store.apply_policy(7)
    assert [(move.item_id, move.source, move.target) for move in moves] == [
        ("a", "lowered", "archived"), ("z", "resident", "archived"),
    ]
    assert [(move.item_id, move.target) for move in store.apply_policy(8)] == [("next", "archived")]
    assert store.apply_policy(8) == ()


def test_policy_archives_idle_resident_directly_before_demoting(store):
    store.register_item(_item("idle"))
    store.register_item(_item("fresh", step=2))
    meter = Mock(spec=["store_move"])
    moves = store.apply_policy(6, meter=meter)
    assert [(move.item_id, move.source, move.target) for move in moves] == [
        ("idle", "resident", "archived"),
    ]
    assert meter.store_move.call_count == 1
    _assert_placement(store, resident=("fresh",), archived=("idle",))


def test_policy_protects_resident_and_lowered_items(store):
    for item in (
        _item("a"), _item("b", step=5), _item("c", layer="lowered"), _item("later", step=5),
    ):
        store.register_item(item)
    moves = store.apply_policy(5, protect_ids=["a", "b", "c"])
    assert [(move.item_id, move.target) for move in moves] == [("later", "lowered")]
    assert store.apply_policy(6, protect_ids={"a", "b", "c"}) == ()
    _assert_placement(store, resident=("a", "b"), lowered=("c", "later"))


def test_policy_rejects_backward_steps_including_after_noop(store):
    store.register_item(_item(step=4))
    for step in (3, -1, True, 4.0, "4"):
        with _bad_request("step"):
            store.apply_policy(step)
    assert store.apply_policy(6) == ()
    with _bad_request("step"):
        store.apply_policy(5)
    _assert_placement(store, resident=("item",))


class _TinyBlock(nn.Module):
    def __init__(self, hidden_size, intermediate_size):
        super().__init__()
        self.mlp = nn.Sequential()
        self.mlp.add_module("up_proj", nn.Linear(hidden_size, intermediate_size))
        self.mlp.add_module("activation", nn.GELU())
        self.mlp.add_module("down_proj", nn.Linear(intermediate_size, hidden_size))

    def forward(self, hidden):
        return hidden + self.mlp(hidden)


class _TinyModel(nn.Module):
    def __init__(self, *, intermediate_size, hidden_size=32, num_hidden_layers=2):
        super().__init__()
        self.config = SimpleNamespace(
            intermediate_size=intermediate_size, hidden_size=hidden_size,
            num_hidden_layers=num_hidden_layers,
        )
        self.embedding = nn.Embedding(19, hidden_size)
        self.layers = nn.ModuleList(
            _TinyBlock(hidden_size, intermediate_size) for _ in range(num_hidden_layers)
        )
        self.readout = nn.Linear(hidden_size, 19, bias=False)
        self.register_buffer("prefix_lengths", torch.arange(1.0, 33.0), persistent=False)

    def forward(self, *, input_ids, use_cache):
        hidden = self.embedding(input_ids)
        hidden = hidden + hidden.cumsum(dim=1) / self.prefix_lengths[:hidden.shape[1], None]
        for layer in self.layers:
            hidden = layer(hidden)
        return SimpleNamespace(logits=self.readout(hidden))


def _tiny_model(intermediate_size):
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(43)
        return _TinyModel(intermediate_size=intermediate_size).cpu().eval()


@pytest.mark.parametrize("mark", ["consolidated_at", "revoked", "replaced_by", "missing"])
def test_slot_rejects_ineligible_items_before_loading(store, monkeypatch, mark):
    with attach(_tiny_model(32)) as attachment:
        if mark != "missing":
            values = {"consolidated_at": SleepIndex(1), "revoked": True, "replaced_by": "other"}
            store.register_item(_item(branch=attachment.state).with_marks(**{mark: values[mark]}))
        checked = Mock(wraps=store.load_branch_copy)
        monkeypatch.setattr(store, "load_branch_copy", checked)
        with _bad_request():
            with store.mount_to_slot(attachment, "item"):
                assert False, "ineligible item reached the slot"
        checked.assert_not_called()


@pytest.mark.parametrize("layer", STORE_LAYERS)
def test_slot_load_clones_and_releases_on_nested_and_exception_exit(store, monkeypatch, layer):
    metered = Mock()
    monkeypatch.setattr(MeterRecorder, "store_move", metered)
    with attach(_tiny_model(32)) as attachment:
        original_slot = attachment.state
        path = attachment.paths[0]
        item = _item(branch=original_slot, layer=layer)
        store.register_item(item)
        store.register_item(_item("nested", branch=original_slot, layer="lowered"))
        snapshot = store.store_bytes_by_layer()
        original_base = _base_snapshot(attachment.model)
        with store.mount_to_slot(attachment, "item") as record:
            assert isinstance(record, SlotLoadRecord)
            assert (record.item_id, record.version) == ("item", 1)
            assert math.isfinite(record.load_ms) and record.load_ms >= 0.0
            if layer == "resident":
                assert attachment.state[path][0] is not store._resident["item"][path][0]
            outer_refs = _tensor_refs(attachment.state)
            attachment.state[path][0].add_(1.0)
            _assert_branch_bits(store.load_branch_copy("item"), item.branch())
            with pytest.raises(RuntimeError, match="slot failure"):
                with store.mount_to_slot(attachment, "nested"):
                    inner_refs = _tensor_refs(attachment.state)
                    attachment.state[path][1].fill_(2.0)
                    raise RuntimeError("slot failure")
            assert all(ref() is None for ref in inner_refs)
            outer_tensors = (tensor for pair in attachment.state.values() for tensor in pair)
            assert all(ref() is tensor for ref, tensor in zip(outer_refs, outer_tensors, strict=True))
        assert all(ref() is None for ref in outer_refs)
        for module_path, pair in attachment.state.items():
            original_pair = original_slot[module_path]
            assert all(tensor is before for tensor, before in zip(pair, original_pair, strict=True))
        _assert_branch_bits(store.load_branch_copy("nested"), original_slot)
        assert store.store_bytes_by_layer() == snapshot
        assert store.get_meta("item") == item.meta
        _assert_base_bits(attachment.model, original_base)
    metered.assert_not_called()


def _base_snapshot(model):
    return {name: tensor.detach().clone() for name, tensor in _base_tensors(model).items()}


def _base_tensors(model):
    return dict(model.named_parameters()) | dict(model.named_buffers())


def _assert_base_bits(model, expected):
    actual = _base_tensors(model)
    assert actual.keys() == expected.keys()
    for name, before in expected.items():
        assert bit_differences(actual[name], before) == 0


def test_written_cpu_branch_round_trips_without_bit_changes(store):
    model = _tiny_model(96)
    base = _base_snapshot(model)
    assert "prefix_lengths" in base
    question = [2, 8, 13, 4]
    with attach(model, init_seed=19) as attachment:
        assert model.config.hidden_size == 32 and len(attachment.matrices) == 2
        assert all(matrix.in_dim == 96 for matrix in attachment.matrices)
        with attachment.bypassed():
            base_logits = full_logits(model, question)
        written, record = write_steps(
            model, attachment, attachment.state, [1, 2, 3, 5, 8], k=2, eta=0.2,
        )
        assert not record.diverged
        # Clip ratios are appended for each completed update.
        assert len(record.clip_ratios) >= 1
        with attachment.using(written):
            expected_logits = full_logits(model, question)
        assert bit_differences(expected_logits, base_logits) > 0
        _assert_base_bits(model, base)
        item = _item(branch=written)
        store.register_item(item)

        for target in ("resident", "lowered", "archived", "resident"):
            event = store.move_layer("item", target)
            if event is not None:
                assert math.isfinite(event.wall_ms) and event.wall_ms >= 0.0
                assert event.content_sha256 == item.content_sha256
            _assert_placement(store, **{target: ("item",)})
            _assert_branch_bits(store.load_branch_copy("item"), written)
            with store.mount_to_slot(attachment, "item") as load_record:
                assert math.isfinite(load_record.load_ms) and load_record.load_ms >= 0.0
                _assert_branch_bits(attachment.state, written)
                actual_logits = full_logits(model, question)
                assert bit_differences(actual_logits, expected_logits) == 0
                assert bit_differences(actual_logits, base_logits) > 0
                _assert_base_bits(model, base)
            assert bit_differences(full_logits(model, question), base_logits) == 0
    _assert_base_bits(model, base)


def test_feed_policy_moves_have_matching_model_and_meter_records(tmp_path):
    store = TieredStore(tmp_path / "archive", StorePolicy(1, 3))
    for item in (_item("idle"), _item("warm", step=2), _item("hot", step=3)):
        store.register_item(item)
    rows = []
    timer = SegmentClock("feed-example")
    meter = MeterRecorder(timer, rows.append)
    settings = dict.fromkeys(definition("mel-full").settings) | {
        "prompt_template_sha256": PROMPT_TEMPLATE_SHA256, "retry_limit": RETRY_LIMIT,
        "chat_template_applied": True, "max_new_tokens": 12, "stop_rule": "newline-after-text",
        "answer_reserve_tokens": 12, "pmi_prior_context": "Answer:", "pmi_option_prefix": " ",
        "k_res": store.policy.k_res, "archive_rule": "idle-after-three", "thresholds_version": "v1",
    }

    def clocks(experience, token_index):
        return Clocks(
            Experience(experience), TokenPosition("s1", token_index), RecursionIndex(0),
            OptimizerStep(0), SleepIndex(0), timer.mark(),
        )

    def size():
        return StateSize(
            state_bytes=store.total_payload_bytes, index_items=store.item_count,
            store_bytes=store.store_bytes_by_layer(),
        )

    records = [{
        "record_type": "arm", "seq": 1, "manifest": arm_manifest("mel-full", settings),
        "root_ids": ["0" * 64], "clocks": clocks(1, 0).to_record(),
    }]
    timer.open("feed", "in")
    all_moves = []
    for index, step in enumerate((3, 5), 1):
        piece_id, root_id = f"piece-{index}", str(index) * 64
        with meter.feeding(root_id, piece_id):
            meter.call("loglik", tokens_in_logical=6, tokens_out=0, wall_ms=0.5, tflop_est=0.25)
            for event in store.apply_policy(step, meter=meter, protect_ids=("hot",)):
                all_moves.append(event)
                stamped = clocks(index + 1, index * 6)
                record = to_model_store_record(event, seq=len(records) + 1, clocks=stamped)
                assert set(record) == set(RECORD_FIELDS["store"])
                assert record["clocks"] == stamped.to_record()
                assert (record["item_id"], record["version"], record["content_sha256"]) == (
                    event.item_id, event.version, event.content_sha256,
                )
                records.append(record)
            meter.state(size())
        judged = JudgeTrace(
            piece_id=piece_id, root_id=root_id, part=1, case="assimilate", fit=0.75,
            gain=None, surprise=1.0, candidates=(Candidate("hot", 0.75),), margin=None,
            loaded_item_id=None, buffer_id=None, opened_buffer=False, thresholds_version="v1",
            tflop=0.25,
        )
        records.append({
            "record_type": "piece", "seq": len(records) + 1,
            "clocks": clocks(index + 1, index * 6).to_record(),
            "piece_id": piece_id, "root_id": root_id, "judged": [judged.to_record()],
            "writes": [], "loads": [], "replies": [], "tflop": 0.25,
        })
    meter.state(size())
    records.append({
        "record_type": "feed-end", "seq": len(records) + 1, "clocks": clocks(3, 12).to_record(),
        "writes": [], "loads": [], "tflop": 0.0,
    })
    rows.append(timer.close())
    parsed = parse_records(b"".join(encode_record(row) for row in records))
    check_records(parsed)
    check_against_ledger(parsed, rows)
    assert [(event.item_id, event.source, event.target) for event in all_moves] == [
        ("idle", "resident", "archived"),
        ("warm", "resident", "lowered"),
        ("warm", "lowered", "archived"),
    ]
    fields = ("source", "target", "moved_bytes", "wall_ms")
    assert [{key: row[key] for key in fields} for row in rows if row["row_type"] == "store"] == [
        {key: event[key] for key in fields} for event in map(asdict, all_moves)
    ]


def test_store_import_boundary():
    package = Path(__file__).resolve().parents[3] / "fcl" / "model" / "store"
    paths = sorted(package.rglob("*.py"))
    assert paths
    forbidden = {"data_ext", "banks", "oracle"}
    for path in paths:
        for node in ast.walk(ast.parse(path.read_bytes(), filename=str(path))):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [alias.name for alias in node.names]
                if isinstance(node, ast.ImportFrom):
                    names.append(node.module or "")
                assert not any(set(name.split(".")) & forbidden for name in names), path.name


@pytest.mark.parametrize("module", ["fcl.model.contracts", "fcl.model.groups.binding"])
def test_lightweight_contract_imports_remain_cold(module):
    script = (
        "import importlib, sys\n"
        "importlib.import_module(sys.argv[1])\n"
        "loaded = {name.split('.')[0] for name in sys.modules}\n"
        "assert not loaded.intersection({'torch', 'transformers'}), loaded\n"
    )
    result = subprocess.run(
        [sys.executable, "-B", "-c", script, module],
        cwd=Path(__file__).resolve().parents[3], capture_output=True, text=True, timeout=20,
    )
    assert result.returncode == 0, result.stderr

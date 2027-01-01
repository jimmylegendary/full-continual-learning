"""Canonical schema-store snapshots, protocol actions, and cold restoration."""

from __future__ import annotations

import ast
import shutil
import subprocess
import sys
import textwrap
from copy import deepcopy
from dataclasses import asdict, replace
from enum import StrEnum
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import torch
from safetensors.torch import load as load_tensors, save as save_tensors
from torch import nn

from fcl.contracts import canon, protocol
from fcl.contracts.adapter import StateChange, StateSize, digest_state
from fcl.contracts.errors import BAD_REQUEST, BUDGET_EXCEEDED, ContractError, FormatError
from fcl.contracts.vocab import STORE_LAYERS
from fcl.model.contracts.clocks import SleepIndex
from fcl.model.fast.attach import attach, bit_differences, full_logits
from fcl.model.fast.branch import BranchSpec, Matrix, RANK, State, init_branch, tensor_sha256
from fcl.model.fast.write import write_steps
from fcl.model.store import (
    FirstWriteSpec,
    SchemaItem,
    SchemaLineage,
    SchemaStats,
    SchemaStore,
    StorePolicy,
    extract_signature,
    handle_store_action,
    load_store,
    save_store,
)
from fcl.model.store.item import compute_content_sha256
from fcl.model.store.tiers import TieredStore, deserialize_branch_bytes
import fcl.model.store.item as item_module
from fcl.model.store.store import GENESIS_SHA256
import fcl.model.store.persist as persist


REPO = Path(__file__).resolve().parents[3]
ROOT_A = "a" * 64
ROOT_B = "b" * 64
ROOT_C = "c" * 64
ROOT_D = "d" * 64
ROOT_E = "e" * 64
ROOT_F = "f" * 64
PATH_A = "layers.2.mlp.down_proj"
PATH_B = "layers.10.mlp.down_proj"
BRANCH_MATRICES = (Matrix(PATH_A, 4, 3), Matrix(PATH_B, 5, 2))


def _branch(value: float = 1.0) -> State:
    return {
        PATH_A: (
            torch.full((RANK, 4), value, dtype=torch.float32),
            torch.full((3, RANK), value * 0.25, dtype=torch.float32),
        ),
        PATH_B: (
            torch.full((RANK, 5), value * 0.5, dtype=torch.float32),
            torch.full((2, RANK), -value, dtype=torch.float32),
        ),
    }


def _item(
    item_id: str,
    *,
    root: str,
    layer: str = "resident",
    value: float = 1.0,
    key: tuple[float, float] = (1.0, 0.0),
    stats: SchemaStats | None = None,
    names: tuple[tuple[str, int], ...] = (("Place", 1), ("Topic", 2)),
    lineage: SchemaLineage | None = None,
) -> SchemaItem:
    branch = _branch(value)
    return SchemaItem(
        item_id=item_id,
        version=1,
        layer=layer,
        key=torch.tensor(key, dtype=torch.float32),
        active_support={
            path: tuple(range(min(64, pair[0].shape[1]))) for path, pair in branch.items()
        },
        name_counts=names,
        stats=stats or SchemaStats(),
        lineage=lineage or SchemaLineage(source_root_ids=(root,)),
        branch=branch,
    )


def _simple_store(tmp_path: Path) -> SchemaStore:
    stats = SchemaStats().welford_update(1.25, step=0).welford_update(2.75, step=0)
    store = SchemaStore(tmp_path / "source-archive", StorePolicy(k_res=4, archive_after_idle=8))
    items = (
        _item("alpha", root=ROOT_A, layer="resident", value=1.0, stats=stats),
        _item("beta", root=ROOT_B, layer="lowered", value=2.0, key=(0.0, 1.0)),
        _item("gamma", root=ROOT_C, layer="archived", value=3.0, key=(0.6, 0.8)),
    )
    for item in items:
        store.add_item(item, step=4, apply_ld7=False)
    return store


def _lifecycle_store(tmp_path: Path) -> SchemaStore:
    """Build one replayable history with every layer and answer-relevant mark."""
    store = SchemaStore(tmp_path / "lifecycle-archive", StorePolicy(k_res=2, archive_after_idle=2))
    parent = _item("parent", root=ROOT_A, value=1.0)
    store.add_item(parent, step=0, apply_ld7=False)
    store.commit_update(
        "parent", new_branch=_branch(1.5), piece_key=(1.0, 0.0), residual_surprise=1.0,
        piece_names=("Topic", "Topic"), source_root_id=ROOT_B, step=1, apply_ld7=False,
    )
    updated, _moves = store.commit_update(
        "parent", new_branch=_branch(2.0), piece_key=(0.0, 1.0), residual_surprise=4.0,
        piece_names=("Place",), source_root_id=ROOT_C, step=2, apply_ld7=False,
    )
    assert updated.stats.accepted_count == 2 and updated.stats.surprise_m2 > 0.0
    store.consolidate("parent", SleepIndex(1), SleepIndex(1), step=2)
    child, _moves = store.spawn_child(
        "parent", child_id="child", matrices=BRANCH_MATRICES, init_seed=71,
        step=3, first_write=FirstWriteSpec(
            new_branch=_branch(3.0), piece_key=(0.6, 0.8), residual_surprise=2.0,
            piece_names=("Topic",), source_root_id=ROOT_D,
        ), apply_ld7=False,
    )
    assert child.stats.surprise_m2 > 0.0
    store.add_item(
        _item("anchor", root=ROOT_E, value=4.0, key=(0.0, 1.0), stats=SchemaStats(last_used_step=3)),
        step=3, apply_ld7=False,
    )
    store.add_item(
        _item("spare", root=ROOT_F, value=5.0, key=(0.6, 0.8), stats=SchemaStats(last_used_step=2)),
        step=3, apply_ld7=False,
    )
    store.add_item(
        _item("old", root="9" * 64, layer="resident", value=6.0, stats=SchemaStats(last_used_step=0)),
        step=3, apply_ld7=False,
    )
    store.apply_policy(3)
    assert {meta.layer for meta in store.metas()} == {"resident", "lowered", "archived"}
    assert store.get_meta("anchor").layer == "resident"
    assert store.get_meta("spare").layer == "lowered"
    assert store.get_meta("old").layer == "archived"
    revoked, _moves = store.revoke_source(ROOT_A, step=4)
    assert revoked == ("child", "parent")
    store.verify_chain()
    return store


def _manifest(folder: Path) -> dict:
    return canon.parse_json((folder / persist.STORE_MANIFEST_NAME).read_bytes())


def _write_manifest(folder: Path, record: dict) -> None:
    (folder / persist.STORE_MANIFEST_NAME).write_bytes(canon.json_bytes(record) + b"\n")


def _first_item(record: dict, item_id: str | None = None) -> dict:
    if item_id is None:
        return record["items"][0]
    return next(item for item in record["items"] if item["item_id"] == item_id)


def _payload_path(folder: Path, item: dict) -> Path:
    return folder / item["file_relpath"]


def _expect_bad_request(operation) -> FormatError:
    caught = None
    try:
        operation()
    except FormatError as error:
        caught = error
    assert caught is not None, "expected a FormatError"
    assert caught.code == BAD_REQUEST
    return caught


def _reject_unrestored_snapshot(
    folder: Path,
    archive: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unexpected_restore(cls, *args, **kwargs):
        raise AssertionError("invalid snapshot reached store construction")

    monkeypatch.setattr(SchemaStore, "_from_validated", classmethod(unexpected_restore))
    _expect_bad_request(lambda: load_store(folder, archive_dir=archive))
    assert not archive.exists()
    assert not archive.parent.exists()


def _same_tensor_bits(left: torch.Tensor, right: torch.Tensor) -> bool:
    return left.shape == right.shape and left.dtype == right.dtype and torch.equal(
        left.detach().cpu().contiguous().view(torch.int32),
        right.detach().cpu().contiguous().view(torch.int32),
    )


def _same_state_bits(left: State, right: State) -> None:
    assert tuple(left) == tuple(right)
    for path in left:
        for first, second in zip(left[path], right[path], strict=True):
            assert _same_tensor_bits(first, second), path


def _chain_record(entry) -> dict:
    return {**entry.hash_payload(), "entry_sha256": entry.entry_sha256}


def _rechain_manifest(manifest: dict) -> None:
    previous = GENESIS_SHA256
    for index, entry in enumerate(manifest["chain"], start=1):
        entry["seq"] = index
        entry["prev_sha256"] = previous
        entry.pop("entry_sha256", None)
        entry["entry_sha256"] = canon.hash_obj(entry)
        previous = entry["entry_sha256"]
    manifest["chain_length"] = len(manifest["chain"])
    manifest["chain_head_sha256"] = previous


def _reorder_use_after_revoke_root(manifest: dict) -> None:
    chain = manifest["chain"]
    use_index = next(index for index, entry in enumerate(chain) if entry["event"] == "use")
    root_index = next(index for index, entry in enumerate(chain) if entry["event"] == "revoke_root")
    revoke_index = next(index for index, entry in enumerate(chain) if entry["event"] == "revoke")
    use, revoke_root, revoke = chain[use_index], chain[root_index], chain[revoke_index]
    assert use["item_id"] == revoke["item_id"] == "alpha"
    assert use["step"] == revoke_root["step"] == revoke["step"]
    assert use_index + 1 == root_index and root_index + 1 == revoke_index
    chain[use_index], chain[root_index] = chain[root_index], chain[use_index]
    _rechain_manifest(manifest)
    assert [entry["event"] for entry in chain] == ["add", "revoke_root", "use", "revoke"]


def _archive_files(store: SchemaStore) -> dict[str, bytes]:
    return {
        path.relative_to(store.archive_dir).as_posix(): path.read_bytes()
        for path in store.archive_dir.rglob("*")
        if path.is_file()
    }


def _snapshot_state_copy(store: SchemaStore, item_id: str) -> State:
    meta = store.get_meta(item_id)
    if not meta.lineage.revoked:
        return store.load_branch_copy(item_id)
    path = store.archive_dir / store.archived_relpath(item_id)
    return deserialize_branch_bytes(path.read_bytes(), expected_meta=meta)


def _content_hash_for(meta, branch: State, *, key=None, support=None) -> str:
    return compute_content_sha256(
        item_id=meta.item_id,
        version=meta.version,
        key=meta.key_tensor() if key is None else key,
        active_support=meta.active_support if support is None else support,
        name_counts=meta.name_counts,
        branch=branch,
        stats=meta.stats,
        lineage=meta.lineage,
    )


def _store_fingerprint(store: SchemaStore) -> dict:
    return {
        "items": [_meta_record(meta) for meta in store.metas()],
        "states": {
            item_id: _state_bits(store.load_branch_copy(item_id)) for item_id in store.item_ids()
        },
        "layers": store.layer_counts(),
        "step": store.current_step,
        "chain": [_chain_record(entry) for entry in store.chain],
        "archive": _archive_files(store),
    }


def _meta_record(meta) -> dict:
    lineage = meta.lineage
    return {
        "item_id": meta.item_id,
        "version": meta.version,
        "layer": meta.layer,
        "key": list(meta.key),
        "active_support": [[path, list(indices)] for path, indices in meta.active_support],
        "name_counts": [[name, count] for name, count in meta.name_counts],
        "stats": [
            meta.stats.accepted_count,
            meta.stats.surprise_mean,
            meta.stats.surprise_m2,
            meta.stats.last_used_step,
            meta.stats.use_count,
        ],
        "lineage": [
            lineage.origin,
            lineage.parent_item_id,
            lineage.parent_version,
            list(lineage.prior_versions),
            list(lineage.source_root_ids),
            None if lineage.consolidated_at is None else lineage.consolidated_at.count,
            lineage.revoked,
            lineage.replaced_by,
        ],
        "payload_bytes": meta.payload_bytes,
        "content_sha256": meta.content_sha256,
    }


def _state_bits(state: State) -> dict:
    return {
        path: [
            {"shape": list(tensor.shape), "bits": tensor.detach().cpu().contiguous().view(torch.int32).flatten().tolist()}
            for tensor in pair
        ]
        for path, pair in state.items()
    }


def _snapshot_fingerprint(store: SchemaStore) -> dict:
    store.verify_chain()
    return {
        "items": [_meta_record(meta) for meta in store.metas()],
        "states": {
            meta.item_id: _state_bits(_snapshot_state_copy(store, meta.item_id))
            for meta in store.metas()
        },
        "layers": store.layer_counts(),
        "policy": asdict(store.policy),
        "candidates": list(store.search_candidates(store.get_meta("anchor").key, top_k=8)),
        "digest": store.digest_part(),
        "chain": [_chain_record(entry) for entry in store.chain],
        "current_step": store.current_step,
        "current_sleep": store.current_sleep_index.count,
        "revoked_roots": sorted(store.revoked_roots),
    }


def test_manifest_preserves_welford_m2(tmp_path):
    store = _simple_store(tmp_path)
    before = store.get_meta("alpha").stats
    assert before.accepted_count == 2 and before.surprise_m2 > 0.0
    folder = tmp_path / "snapshot"
    manifest_path = save_store(store, folder)
    assert isinstance(manifest_path, Path) and manifest_path == folder / persist.STORE_MANIFEST_NAME
    manifest = _manifest(folder)
    written = _first_item(manifest, "alpha")
    assert written["stats"]["surprise_m2"] == before.surprise_m2
    assert written["stats"]["surprise_m2"] > 0.0
    restored = load_store(folder, archive_dir=tmp_path / "runtime-archive")
    actual = restored.get_meta("alpha").stats
    assert actual == before
    assert actual.surprise_m2 == written["stats"]["surprise_m2"]


def test_save_rejects_path_str_subclass(tmp_path):
    class Text(StrEnum):
        PATH = str(tmp_path / "enum-snapshot")

    store = _simple_store(tmp_path)
    with pytest.raises(FormatError):
        save_store(store, Text.PATH)
    assert not (tmp_path / "enum-snapshot").exists()


def test_load_rejects_device_str_subclass(tmp_path):
    class DeviceName(StrEnum):
        CPU = "cpu"

    store = _simple_store(tmp_path)
    folder = tmp_path / "snapshot"
    save_store(store, folder)
    archive = tmp_path / "unused" / "enum-runtime"
    with pytest.raises(FormatError):
        load_store(folder, device=DeviceName.CPU, archive_dir=archive)
    assert not archive.exists() and not archive.parent.exists()


def test_save_rejects_embedded_nul_path_as_bad_request(tmp_path):
    store = _simple_store(tmp_path)
    before = _archive_files(store)
    target = tmp_path / "snapshot\x00invalid"

    with pytest.raises((FormatError, ValueError)) as caught:
        save_store(store, target)

    assert type(caught.value) is FormatError
    assert caught.value.code == BAD_REQUEST
    assert _archive_files(store) == before


@pytest.mark.parametrize("bad_path", ["snapshot", "archive"])
def test_load_rejects_embedded_nul_path_as_bad_request(tmp_path, bad_path):
    store = _simple_store(tmp_path)
    folder = tmp_path / "snapshot"
    save_store(store, folder)
    archive_parent = tmp_path / "unused"
    archive = archive_parent / "runtime"
    if bad_path == "snapshot":
        source = Path(f"{folder}\x00invalid")
    else:
        source = folder
        archive = Path(f"{archive}\x00invalid")

    with pytest.raises((FormatError, ValueError)) as caught:
        load_store(source, archive_dir=archive)

    assert type(caught.value) is FormatError
    assert caught.value.code == BAD_REQUEST
    assert not archive_parent.exists()


def test_load_parses_replayable_usage_and_source_root_fields(tmp_path):
    store = SchemaStore(tmp_path / "source", StorePolicy(4, 20))
    store.add_item(_item("alpha", root=ROOT_A), step=0, apply_ld7=False)
    store.record_assimilation_use("alpha", step=1)
    store.record_assimilation_use("alpha", step=1)
    store.commit_update(
        "alpha", new_branch=_branch(2.0), piece_key=(0.0, 1.0), residual_surprise=1.0,
        piece_names=("Topic",), source_root_id=ROOT_B, step=2, apply_ld7=False,
    )
    folder = tmp_path / "snapshot"
    save_store(store, folder)

    manifest = _manifest(folder)
    use_entries = [entry for entry in manifest["chain"] if entry["event"] == "use"]
    assert use_entries[0]["before_usage"] == [0, 0]
    assert use_entries[0]["after_usage"] == [1, 1]
    assert use_entries[1]["before_usage"] == [1, 1]
    assert use_entries[1]["after_usage"] == [2, 1]
    commit = next(entry for entry in manifest["chain"] if entry["event"] == "commit")
    assert commit["before_source_root_ids"] == [ROOT_A]
    assert commit["after_source_root_ids"] == [ROOT_A, ROOT_B]

    restored = load_store(folder, archive_dir=tmp_path / "runtime")
    restored_uses = [entry for entry in restored.chain if entry.event == "use"]
    assert restored_uses[0].before_usage == (0, 0)
    assert restored_uses[0].after_usage == (1, 1)
    assert type(restored_uses[0].before_usage) is tuple
    restored_commit = next(entry for entry in restored.chain if entry.event == "commit")
    assert restored_commit.before_source_root_ids == (ROOT_A,)
    assert restored_commit.after_source_root_ids == (ROOT_A, ROOT_B)
    restored.verify_chain()


@pytest.mark.parametrize(("field", "invalid"), [("use_count", 0), ("last_used_step", 0)])
def test_load_rejects_usage_stats_that_disagree_with_add_event(tmp_path, monkeypatch, field, invalid):
    store = SchemaStore(tmp_path / "source", StorePolicy(4, 20))
    store.add_item(
        _item("alpha", root=ROOT_A, stats=SchemaStats(last_used_step=2, use_count=3)),
        step=2,
        apply_ld7=False,
    )
    folder = tmp_path / "snapshot"
    save_store(store, folder)
    manifest = _manifest(folder)
    _first_item(manifest, "alpha")["stats"][field] = invalid
    _write_manifest(folder, manifest)
    _reject_unrestored_snapshot(folder, tmp_path / "unused" / "runtime", monkeypatch)


def test_load_rejects_truncated_same_step_usage_tail_after_rehash(tmp_path, monkeypatch):
    store = SchemaStore(tmp_path / "source", StorePolicy(4, 20))
    store.add_item(_item("alpha", root=ROOT_A), step=1, apply_ld7=False)
    store.record_assimilation_use("alpha", step=1)
    folder = tmp_path / "snapshot"
    save_store(store, folder)
    manifest = _manifest(folder)
    assert manifest["chain"][-1]["event"] == "use"
    assert _first_item(manifest, "alpha")["stats"]["use_count"] == 1
    manifest["chain"].pop()
    _rechain_manifest(manifest)
    _write_manifest(folder, manifest)
    _reject_unrestored_snapshot(folder, tmp_path / "unused" / "runtime", monkeypatch)


def test_load_rejects_rehashed_commit_with_forged_source_root(tmp_path, monkeypatch):
    store = SchemaStore(tmp_path / "source", StorePolicy(4, 20))
    store.add_item(_item("alpha", root=ROOT_A), step=0, apply_ld7=False)
    store.commit_update(
        "alpha", new_branch=_branch(2.0), piece_key=(0.0, 1.0), residual_surprise=1.0,
        piece_names=("Topic",), source_root_id=ROOT_B, step=1, apply_ld7=False,
    )
    folder = tmp_path / "snapshot"
    save_store(store, folder)
    manifest = _manifest(folder)
    commit = next(entry for entry in manifest["chain"] if entry["event"] == "commit")
    commit["root_id"] = ROOT_C
    _rechain_manifest(manifest)
    _write_manifest(folder, manifest)
    _reject_unrestored_snapshot(folder, tmp_path / "unused" / "runtime", monkeypatch)


def _store_with_use_then_revoke(tmp_path: Path) -> SchemaStore:
    store = SchemaStore(tmp_path / "source", StorePolicy(2, 10))
    store.add_item(_item("alpha", root=ROOT_A, layer="archived"), step=0, apply_ld7=False)
    store.record_assimilation_use("alpha", step=1)
    revoked, _moves = store.revoke_source(ROOT_A, step=1)
    assert revoked == ("alpha",)
    store.verify_chain()
    assert [entry.event for entry in store.chain] == ["add", "use", "revoke_root", "revoke"]
    return store


def test_verify_chain_rejects_use_after_revoke_root_before_item_revoke(tmp_path):
    store = _store_with_use_then_revoke(tmp_path)
    mutated = canon.parse_json(
        canon.json_bytes({"chain": [_chain_record(entry) for entry in store.chain]})
    )
    _reorder_use_after_revoke_root(mutated)
    store._chain = tuple(
        persist._chain_entry(entry, index)
        for index, entry in enumerate(mutated["chain"], start=1)
    )

    with pytest.raises(FormatError, match="invalid transition chain"):
        store.verify_chain()


def test_load_rejects_use_after_revoke_root_before_item_revoke(tmp_path, monkeypatch):
    store = _store_with_use_then_revoke(tmp_path)
    folder = tmp_path / "snapshot"
    save_store(store, folder)
    manifest = _manifest(folder)
    _reorder_use_after_revoke_root(manifest)
    _write_manifest(folder, manifest)

    _reject_unrestored_snapshot(folder, tmp_path / "unused" / "runtime", monkeypatch)


@pytest.mark.parametrize("direction", ["equal", "inside", "contains", "alias"])
def test_save_rejects_snapshot_archive_overlap_before_writing(tmp_path, direction):
    archive = tmp_path / "archive"
    store = SchemaStore(archive, StorePolicy(4, 20))
    store.add_item(_item("alpha", root=ROOT_A), step=0, apply_ld7=False)
    assert _archive_files(store) == {}
    alias = tmp_path / "archive-alias"
    if direction == "alias":
        alias.symlink_to(archive, target_is_directory=True)
    target = {
        "equal": archive,
        "inside": archive / "nested-snapshot",
        "contains": archive.parent,
        "alias": alias,
    }[direction]
    with pytest.raises(FormatError, match="overlap"):
        save_store(store, target)
    assert _archive_files(store) == {}
    assert not (target / persist.STORE_MANIFEST_NAME).exists()


def test_snapshot_survives_later_archive_move(tmp_path):
    store = _simple_store(tmp_path)
    folder = tmp_path / "snapshot"
    save_store(store, folder)
    before_archive = _archive_files(store)
    before_files = {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file()
    }
    store.move_layer("alpha", "archived", step=5)
    assert _archive_files(store) != before_archive
    after_files = {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file()
    }
    assert after_files == before_files
    restored = load_store(folder, archive_dir=tmp_path / "runtime")
    assert restored.item_ids() == store.item_ids()


@pytest.mark.parametrize(
    ("samples", "expected_mean", "expected_m2", "expected_mean_int", "expected_m2_int"),
    [
        ((0.0, 1e12), 5e11, 5e23, 500_000_000_000, int(5e23)),
        ((1e23,), 1e23, 0.0, int(1e23), 0),
    ],
)
def test_large_welford_stats_round_trip_and_next_sample_match(
    tmp_path, samples, expected_mean, expected_m2, expected_mean_int, expected_m2_int
):
    store = SchemaStore(tmp_path / "source", StorePolicy(4, 20))
    store.add_item(_item("alpha", root=ROOT_A), step=0, apply_ld7=False)
    for step, surprise in enumerate(samples, start=1):
        expected, _moves = store.commit_update(
            "alpha",
            new_branch=_branch(1.0 + step * 0.5),
            piece_key=(1.0, 0.0) if step == 1 else (0.0, 1.0),
            residual_surprise=surprise,
            piece_names=("Topic",) if step == 1 else ("Place",),
            source_root_id=ROOT_B if step == 1 else ROOT_C,
            step=step,
            apply_ld7=False,
        )
    assert expected.stats.surprise_mean == expected_mean
    assert expected.stats.surprise_m2 == expected_m2

    folder = tmp_path / "snapshot"
    save_store(store, folder)
    written = _first_item(_manifest(folder), "alpha")["stats"]
    assert type(written["surprise_mean"]) is int
    assert written["surprise_mean"] == int(expected.stats.surprise_mean)
    assert written["surprise_mean"] == expected_mean_int
    assert type(written["surprise_m2"]) is int
    assert written["surprise_m2"] == int(expected.stats.surprise_m2)
    assert written["surprise_m2"] == expected_m2_int
    restored = load_store(folder, archive_dir=tmp_path / "runtime")
    actual = restored.get_meta("alpha")
    assert actual.stats == expected.stats
    assert actual.content_sha256 == expected.content_sha256
    assert actual.stats.surprise_mean == expected_mean and actual.stats.surprise_m2 == expected_m2

    next_kwargs = {
        "new_branch": _branch(3.0),
        "piece_key": (0.6, 0.8),
        "residual_surprise": 3e12,
        "piece_names": ("Topic", "Place"),
        "source_root_id": ROOT_D,
        "step": len(samples) + 1,
        "apply_ld7": False,
    }
    original_after, _ = store.commit_update("alpha", **next_kwargs)
    restored_after, _ = restored.commit_update("alpha", **next_kwargs)
    assert restored_after.stats == original_after.stats
    assert restored_after.content_sha256 == original_after.content_sha256
    assert restored.chain == store.chain


@pytest.mark.parametrize(
    ("samples", "field", "valid", "invalid"),
    [
        ((1e23,), "surprise_mean", int(1e23), 99999999999999991611393),
        ((0.0, 1e12), "surprise_m2", int(5e23), 499999999999999991611393),
        ((2**53,), "surprise_mean", 9007199254740992, 9007199254740993),
    ],
)
def test_load_rejects_inexact_large_welford_integer_before_archive_creation(
    tmp_path, monkeypatch, samples, field, valid, invalid
):
    store = SchemaStore(tmp_path / "source", StorePolicy(4, 20))
    store.add_item(_item("alpha", root=ROOT_A), step=0, apply_ld7=False)
    for step, surprise in enumerate(samples, start=1):
        store.commit_update(
            "alpha",
            new_branch=_branch(1.0 + step * 0.5),
            piece_key=(1.0, 0.0) if step == 1 else (0.0, 1.0),
            residual_surprise=surprise,
            piece_names=("Topic",),
            source_root_id=ROOT_B,
            step=step,
            apply_ld7=False,
        )
    folder = tmp_path / "snapshot"
    save_store(store, folder)
    manifest = _manifest(folder)
    stats = _first_item(manifest, "alpha")["stats"]
    assert type(stats[field]) is int and stats[field] == valid
    assert invalid == valid + 1
    stats[field] = invalid
    _write_manifest(folder, manifest)

    _reject_unrestored_snapshot(folder, tmp_path / "unused" / "runtime", monkeypatch)


def test_store_rejects_short_support_at_item_boundary():
    branch = _branch()
    with pytest.raises(FormatError, match="support"):
        SchemaItem(
            item_id="short",
            version=1,
            layer="resident",
            key=torch.tensor((1.0, 0.0), dtype=torch.float32),
            active_support={path: (0,) for path in branch},
            name_counts=(("Topic", 1),),
            stats=SchemaStats(),
            lineage=SchemaLineage(source_root_ids=(ROOT_A,)),
            branch=branch,
        )


def test_load_rejects_short_support_with_recomputed_content_and_chain(tmp_path, monkeypatch):
    store = _simple_store(tmp_path)
    folder = tmp_path / "snapshot"
    save_store(store, folder)
    manifest = _manifest(folder)
    item = _first_item(manifest, "alpha")
    meta = store.get_meta("alpha")
    branch = store.load_branch_copy("alpha")
    support = tuple((path, (indices[0],)) for path, indices in meta.active_support)
    item["active_support"] = [[path, list(indices)] for path, indices in support]
    with monkeypatch.context() as old_support_policy:
        old_support_policy.setattr(item_module, "_SUPPORT_LIMIT", 1)
        content_hash = _content_hash_for(meta, branch, support=support)
    item["content_sha256"] = content_hash
    add = next(
        entry for entry in manifest["chain"]
        if entry["event"] == "add" and entry["item_id"] == "alpha"
    )
    add["after_content_sha256"] = content_hash
    _rechain_manifest(manifest)
    _write_manifest(folder, manifest)
    _reject_unrestored_snapshot(folder, tmp_path / "unused" / "runtime", monkeypatch)


def test_save_uses_private_copy_for_revoked_snapshot_payload(tmp_path, monkeypatch):
    store = _revoked_store(tmp_path)
    source_payload = next(iter(_archive_files(store).values()))

    def public_copy_forbidden(_item_id):
        raise AssertionError("save_store called the public revoked-item copy API")

    monkeypatch.setattr(store, "load_branch_copy", public_copy_forbidden)
    folder = tmp_path / "snapshot"
    save_store(store, folder)
    item = _first_item(_manifest(folder), "revoked")
    assert _payload_path(folder, item).read_bytes() == source_payload

    restored = load_store(folder, archive_dir=tmp_path / "runtime")
    with pytest.raises(FormatError):
        restored.load_branch_copy("revoked")
    internal = restored._load_branch_for_persistence("revoked")
    assert tensor_sha256(internal) == item["tensor_sha256"]


@pytest.mark.parametrize("fail_on_call", [1, 2])
def test_load_budget_failure_restores_target_policy_and_archived_payload(tmp_path, fail_on_call):
    store = SchemaStore(tmp_path / "archive", StorePolicy(k_res=1, archive_after_idle=20))
    store.add_item(_item("target", root=ROOT_A, layer="archived"), step=0, apply_ld7=False)
    store.add_item(
        _item("keeper", root=ROOT_B, layer="resident", key=(0.0, 1.0)),
        step=0,
        apply_ld7=False,
    )
    before = _store_fingerprint(store)
    budget_error = ContractError(BUDGET_EXCEEDED, "store movement budget reached")

    class Meter:
        calls = 0

        def store_move(self, **_kwargs):
            self.calls += 1
            if self.calls == fail_on_call:
                raise budget_error

    meter = Meter()
    with pytest.raises(ContractError) as caught:
        handle_store_action(store, "load", "target", meter=meter, step=1)
    assert caught.value is budget_error
    assert _store_fingerprint(store) == before
    store.verify_chain()


@pytest.mark.parametrize(
    ("action", "item_id"),
    [("ls", None), ("show", "alpha"), ("offload", "beta"), ("offload", "gamma"), ("load", "alpha")],
)
@pytest.mark.parametrize("invalid_step", [-1, True, 1.5, 3])
def test_noop_store_actions_reject_invalid_explicit_step(tmp_path, action, item_id, invalid_step):
    store = _simple_store(tmp_path)
    before = _store_fingerprint(store)
    with pytest.raises(FormatError):
        handle_store_action(store, action, item_id, step=invalid_step)
    assert _store_fingerprint(store) == before


def test_load_rejects_mixed_key_dimensions_before_archive_creation(tmp_path, monkeypatch):
    store = _simple_store(tmp_path)
    folder = tmp_path / "snapshot"
    save_store(store, folder)
    manifest = _manifest(folder)
    item = _first_item(manifest, "beta")
    meta = store.get_meta("beta")
    branch = store.load_branch_copy("beta")
    key = torch.tensor((1.0, 0.0, 0.0), dtype=torch.float32)
    content_hash = _content_hash_for(meta, branch, key=key)
    item["key"] = key.tolist()
    item["content_sha256"] = content_hash
    add = next(
        entry for entry in manifest["chain"]
        if entry["event"] == "add" and entry["item_id"] == "beta"
    )
    add["after_content_sha256"] = content_hash
    _rechain_manifest(manifest)
    _write_manifest(folder, manifest)
    _reject_unrestored_snapshot(folder, tmp_path / "unused" / "runtime", monkeypatch)


def test_round_trip_preserves_layers_marks_roots_clocks_policy_chain_digest_and_tensors(tmp_path):
    store = _lifecycle_store(tmp_path)
    folder = tmp_path / "snapshot"
    returned = store.save(folder)
    assert isinstance(returned, Path) and returned == folder / persist.STORE_MANIFEST_NAME
    before = _snapshot_fingerprint(store)
    manifest = _manifest(folder)
    assert manifest["schema_version"] == persist.STORE_STATE_VERSION
    assert manifest["policy"] == {"k_res": 2, "archive_after_idle": 2}
    assert manifest["current_step"] == store.current_step
    assert manifest["current_sleep_count"] == store.current_sleep_index.count
    assert {item["layer"] for item in manifest["items"]} == {"resident", "lowered", "archived"}
    assert _first_item(manifest, "parent")["lineage"]["consolidated_at_count"] == 1
    assert _first_item(manifest, "parent")["lineage"]["replaced_by"] == "child"
    assert _first_item(manifest, "parent")["lineage"]["revoked"] is True
    assert _first_item(manifest, "child")["lineage"]["parent_item_id"] == "parent"
    assert manifest["revoked_roots"] == sorted(store.revoked_roots)
    assert manifest["chain_length"] == len(store.chain)
    assert manifest["chain_head_sha256"] == store.chain[-1].entry_sha256

    runtime = tmp_path / "runtime-archive"
    restored = load_store(folder, archive_dir=runtime)
    assert type(restored) is SchemaStore
    assert restored.policy == store.policy
    assert restored.current_step == store.current_step
    assert restored.current_sleep_index == store.current_sleep_index
    assert restored.revoked_roots == store.revoked_roots
    assert restored.digest_part() == store.digest_part()
    assert digest_state({"schema_store": restored.digest_part()}) == digest_state({"schema_store": store.digest_part()})
    assert _snapshot_fingerprint(restored) == before
    assert restored.archive_dir == runtime
    for item_id in store.item_ids():
        _same_state_bits(
            _snapshot_state_copy(restored, item_id),
            _snapshot_state_copy(store, item_id),
        )
    assert set(restored.store_bytes_by_layer()) == set(STORE_LAYERS)


def test_load_accepts_later_effective_sleep_and_rejects_rollback(tmp_path):
    store = SchemaStore(tmp_path / "source", StorePolicy(2, 10))
    store.add_item(_item("clocked", root=ROOT_A), step=0, apply_ld7=False)
    store.consolidate("clocked", SleepIndex(1), SleepIndex(1), step=1)
    folder = tmp_path / "snapshot"
    save_store(store, folder)
    restored = load_store(folder, archive_dir=tmp_path / "valid-runtime", now_sleep=SleepIndex(2))
    assert restored.current_sleep_index == SleepIndex(2)
    _expect_bad_request(lambda: load_store(folder, archive_dir=tmp_path / "rollback-runtime", now_sleep=SleepIndex(0)))
    assert not (tmp_path / "rollback-runtime").exists()


def test_save_refuses_nonempty_directory_without_changing_existing_bytes(tmp_path):
    store = _simple_store(tmp_path)
    folder = tmp_path / "occupied"
    folder.mkdir()
    sentinel = folder / "sentinel.bin"
    sentinel.write_bytes(b"preserve these bytes")
    before = sentinel.read_bytes()
    _expect_bad_request(lambda: save_store(store, folder))
    assert sentinel.read_bytes() == before
    assert tuple(path.name for path in folder.iterdir()) == ("sentinel.bin",)
    _expect_bad_request(lambda: save_store(store, sentinel))
    assert sentinel.read_bytes() == before

    snapshot = tmp_path / "completed"
    save_store(store, snapshot)
    files = {path.relative_to(snapshot): path.read_bytes() for path in snapshot.glob("**/*") if path.is_file()}
    _expect_bad_request(lambda: save_store(store, snapshot))
    assert {path.relative_to(snapshot): path.read_bytes() for path in snapshot.glob("**/*") if path.is_file()} == files


def test_injected_second_payload_failure_leaves_no_manifest_and_retry_succeeds(tmp_path, monkeypatch):
    store = _simple_store(tmp_path)
    folder = tmp_path / "retryable"
    original = persist._atomic_write
    calls = 0

    def fail_on_second(directory, filename, data):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("injected write interruption")
        return original(directory, filename, data)

    monkeypatch.setattr(persist, "_atomic_write", fail_on_second)
    with pytest.raises(RuntimeError, match="injected write interruption"):
        save_store(store, folder)
    assert not (folder / persist.STORE_MANIFEST_NAME).exists()
    assert tuple(folder.iterdir()) == ()
    monkeypatch.setattr(persist, "_atomic_write", original)
    returned = save_store(store, folder)
    assert returned.is_file()
    assert load_store(folder, archive_dir=tmp_path / "retry-runtime").item_ids() == store.item_ids()


def test_archive_install_failure_rolls_back_and_can_retry(tmp_path, monkeypatch):
    store = _lifecycle_store(tmp_path)
    folder = tmp_path / "snapshot"
    archive = tmp_path / "runtime"
    save_store(store, folder)
    register = TieredStore.register_item

    def fail_after_an_archive(tiered, item, *, _authority=None):
        if item.item_id == "parent":
            assert list(archive.iterdir())
            raise OSError("injected installation failure")
        register(tiered, item, _authority=_authority)

    with monkeypatch.context() as attempt:
        attempt.setattr(TieredStore, "register_item", fail_after_an_archive)
        _expect_bad_request(lambda: load_store(folder, archive_dir=archive))
    assert list(archive.iterdir()) == []
    assert load_store(folder, archive_dir=archive).metas() == store.metas()


def test_save_checks_chain_before_creating_snapshot_paths(tmp_path):
    store = _simple_store(tmp_path)
    store._chain = ()
    folder = tmp_path / "never-created"
    _expect_bad_request(lambda: save_store(store, folder))
    assert not folder.exists()


@pytest.mark.parametrize("defect", ["missing", "truncated"])
def test_load_rejects_missing_or_truncated_payload_without_building_store(tmp_path, monkeypatch, defect):
    store = _simple_store(tmp_path)
    folder = tmp_path / "snapshot"
    save_store(store, folder)
    payload = _payload_path(folder, _first_item(_manifest(folder)))
    if defect == "missing":
        payload.unlink()
    else:
        payload.write_bytes(payload.read_bytes()[:-1])
    _reject_unrestored_snapshot(folder, tmp_path / "unused" / "runtime", monkeypatch)


def test_load_rejects_swapped_equal_length_valid_payload_files(tmp_path, monkeypatch):
    store = _simple_store(tmp_path)
    folder = tmp_path / "snapshot"
    save_store(store, folder)
    items = _manifest(folder)["items"][:2]
    first, second = (_payload_path(folder, item) for item in items)
    first_data, second_data = first.read_bytes(), second.read_bytes()
    assert len(first_data) == len(second_data)
    first.write_bytes(second_data)
    second.write_bytes(first_data)
    _reject_unrestored_snapshot(folder, tmp_path / "unused" / "runtime", monkeypatch)


@pytest.mark.parametrize("kind", ["traversal", "absolute", "wrong-layer", "wrong-id", "wrong-version", "backslash"])
def test_load_rejects_noncanonical_payload_paths(tmp_path, monkeypatch, kind):
    store = _simple_store(tmp_path)
    folder = tmp_path / "snapshot"
    save_store(store, folder)
    manifest = _manifest(folder)
    item = _first_item(manifest)
    valid = item["file_relpath"]
    layer, filename = valid.split("/", 1)
    if kind == "traversal":
        item["file_relpath"] = "../" + valid
    elif kind == "absolute":
        item["file_relpath"] = str((folder / valid).resolve())
    elif kind == "wrong-layer":
        item["file_relpath"] = f"archived/{filename}" if layer != "archived" else f"resident/{filename}"
    elif kind == "wrong-id":
        item["file_relpath"] = f"{layer}/other.v{item['version']}.safetensors"
    elif kind == "wrong-version":
        item["file_relpath"] = f"{layer}/{item['item_id']}.v99.safetensors"
    else:
        item["file_relpath"] = valid.replace("/", "\\")
    _write_manifest(folder, manifest)
    _reject_unrestored_snapshot(folder, tmp_path / "unused" / "runtime", monkeypatch)


@pytest.mark.parametrize("kind", ["root", "ancestor", "layer", "leaf", "manifest"])
def test_load_rejects_symlinked_snapshot_components(tmp_path, monkeypatch, kind):
    store = _simple_store(tmp_path)
    real_folder = tmp_path / "real" / "snapshot"
    real_folder.parent.mkdir()
    save_store(store, real_folder)
    if kind == "root":
        source = tmp_path / "snapshot-link"
        source.symlink_to(real_folder, target_is_directory=True)
    elif kind == "ancestor":
        alias = tmp_path / "parent-link"
        alias.symlink_to(real_folder.parent, target_is_directory=True)
        source = alias / real_folder.name
    elif kind == "layer":
        layer = real_folder / "resident"
        destination = tmp_path / "resident-data"
        layer.rename(destination)
        layer.symlink_to(destination, target_is_directory=True)
        source = real_folder
    else:
        leaf = real_folder / persist.STORE_MANIFEST_NAME
        if kind == "leaf":
            leaf = _payload_path(real_folder, _first_item(_manifest(real_folder)))
        external = tmp_path / "payload-target"
        external.write_bytes(leaf.read_bytes())
        leaf.unlink()
        leaf.symlink_to(external)
        source = real_folder
    _reject_unrestored_snapshot(source, tmp_path / "unused" / "runtime", monkeypatch)


@pytest.mark.parametrize("kind", ["duplicate-id", "unexpected-path"])
def test_load_rejects_duplicate_ids_and_unexpected_paths(tmp_path, monkeypatch, kind):
    store = _simple_store(tmp_path)
    folder = tmp_path / "snapshot"
    save_store(store, folder)
    if kind == "duplicate-id":
        manifest = _manifest(folder)
        manifest["items"].append(deepcopy(manifest["items"][0]))
        _write_manifest(folder, manifest)
    else:
        (folder / "lowered" / "unexpected.safetensors").write_bytes(b"extra")
    _reject_unrestored_snapshot(folder, tmp_path / "unused" / "runtime", monkeypatch)


@pytest.mark.parametrize("kind", ["layer", "version-bool", "root", "number-bool", "closed-field", "float-number"])
def test_load_rejects_wrong_layer_version_root_types_and_open_fields(tmp_path, monkeypatch, kind):
    store = _simple_store(tmp_path)
    folder = tmp_path / "snapshot"
    save_store(store, folder)
    manifest = _manifest(folder)
    item = _first_item(manifest)
    if kind == "layer":
        item["layer"] = "unknown"
    elif kind == "version-bool":
        item["version"] = True
    elif kind == "root":
        item["lineage"]["source_root_ids"] = ["not-a-root"]
    elif kind == "number-bool":
        manifest["current_step"] = True
    elif kind == "closed-field":
        item["unexpected"] = 1
    else:
        manifest["current_step"] = float(manifest["current_step"])
    _write_manifest(folder, manifest)
    _reject_unrestored_snapshot(folder, tmp_path / "unused" / "runtime", monkeypatch)


@pytest.mark.parametrize("kind", ["pair", "path", "rank", "shape", "dtype", "nan", "inf"])
def test_load_rejects_invalid_tensor_payloads_after_updated_raw_metadata(tmp_path, monkeypatch, kind):
    store = _simple_store(tmp_path)
    folder = tmp_path / "snapshot"
    save_store(store, folder)
    manifest = _manifest(folder)
    item = _first_item(manifest)
    original = store.load_branch_copy(item["item_id"])
    tensors = {
        f"{path}.{side}": tensor.detach().cpu().clone()
        for path, pair in original.items()
        for side, tensor in zip(("a", "b"), pair, strict=True)
    }
    first_key = f"{PATH_A}.a"
    if kind == "pair":
        del tensors[f"{PATH_A}.b"]
    elif kind == "path":
        tensor = tensors.pop(first_key)
        other = tensors.pop(f"{PATH_A}.b")
        tensors[".a"] = tensor
        tensors[".b"] = other
    elif kind == "rank":
        tensors[first_key] = tensors[first_key].flatten()
    elif kind == "shape":
        tensors[first_key] = tensors[first_key][:-1].contiguous()
    elif kind == "dtype":
        tensors[first_key] = tensors[first_key].double()
    else:
        tensors[first_key][0, 0] = float(kind)
    raw = save_tensors(tensors)
    payload = _payload_path(folder, item)
    payload.write_bytes(raw)
    item["file_size_bytes"] = len(raw)
    item["file_sha256"] = canon.sha256_hex(raw)
    _write_manifest(folder, manifest)
    _reject_unrestored_snapshot(folder, tmp_path / "unused" / "runtime", monkeypatch)


@pytest.mark.parametrize("kind", ["future-consolidation", "lineage-cycle", "lineage-backlink"])
def test_load_rejects_future_consolidation_and_bad_lineage(tmp_path, monkeypatch, kind):
    store = _lifecycle_store(tmp_path)
    folder = tmp_path / "snapshot"
    save_store(store, folder)
    manifest = _manifest(folder)
    if kind == "future-consolidation":
        _first_item(manifest, "anchor")["lineage"]["consolidated_at_count"] = 2
    elif kind == "lineage-cycle":
        parent = _first_item(manifest, "parent")
        child = _first_item(manifest, "child")
        parent["lineage"].update(origin="child", parent_item_id="child", parent_version=child["version"])
        child["lineage"].update(replaced_by="parent", consolidated_at_count=1)
    else:
        _first_item(manifest, "parent")["lineage"]["replaced_by"] = "spare"
    _write_manifest(folder, manifest)
    _reject_unrestored_snapshot(folder, tmp_path / "unused" / "runtime", monkeypatch)


def test_rejects_mark_only_revoked_flag(tmp_path, monkeypatch):
    store = _simple_store(tmp_path)
    folder = tmp_path / "snapshot"
    save_store(store, folder)
    manifest = _manifest(folder)
    _first_item(manifest, "gamma")["lineage"]["revoked"] = True
    _write_manifest(folder, manifest)
    _reject_unrestored_snapshot(folder, tmp_path / "unused" / "runtime", monkeypatch)


def test_rejects_mark_only_replaced_by(tmp_path, monkeypatch):
    store = _simple_store(tmp_path)
    folder = tmp_path / "snapshot"
    save_store(store, folder)
    manifest = _manifest(folder)
    _first_item(manifest, "alpha")["lineage"]["replaced_by"] = "beta"
    _write_manifest(folder, manifest)
    _reject_unrestored_snapshot(folder, tmp_path / "unused" / "runtime", monkeypatch)


def test_rejects_truncated_chain_without_building_store(tmp_path, monkeypatch):
    store = _simple_store(tmp_path)
    folder = tmp_path / "snapshot"
    save_store(store, folder)
    manifest = _manifest(folder)
    manifest["chain"].pop()
    _write_manifest(folder, manifest)
    _reject_unrestored_snapshot(folder, tmp_path / "unused" / "runtime", monkeypatch)


def test_rejects_wrong_raw_sha256(tmp_path, monkeypatch):
    store = _simple_store(tmp_path)
    folder = tmp_path / "snapshot"
    save_store(store, folder)
    manifest = _manifest(folder)
    item = _first_item(manifest)
    actual = item["file_sha256"]
    item["file_sha256"] = ("0" if actual[0] != "0" else "1") + actual[1:]
    _write_manifest(folder, manifest)
    archive = tmp_path / "unused" / "runtime"

    def unexpected_restore(cls, *args, **kwargs):
        raise AssertionError("corrupt payload reached store construction")

    monkeypatch.setattr(SchemaStore, "_from_validated", classmethod(unexpected_restore))
    caught = None
    try:
        load_store(folder, archive_dir=archive)
    except FormatError as error:
        caught = error
    assert caught is not None, "expected a FormatError for a wrong raw SHA-256"
    assert caught.code == BAD_REQUEST
    assert not archive.exists() and not archive.parent.exists()


def test_rejects_chain_head_mismatch(tmp_path, monkeypatch):
    store = _simple_store(tmp_path)
    folder = tmp_path / "snapshot"
    save_store(store, folder)
    manifest = _manifest(folder)
    head = manifest["chain_head_sha256"]
    manifest["chain_head_sha256"] = ("0" if head[0] != "0" else "1") + head[1:]
    _write_manifest(folder, manifest)
    archive = tmp_path / "unused" / "runtime"

    def unexpected_restore(cls, *args, **kwargs):
        raise AssertionError("bad chain head reached store construction")

    monkeypatch.setattr(SchemaStore, "_from_validated", classmethod(unexpected_restore))
    caught = None
    try:
        load_store(folder, archive_dir=archive)
    except FormatError as error:
        caught = error
    assert caught is not None, "expected a FormatError for a chain head mismatch"
    assert caught.code == BAD_REQUEST
    assert not archive.exists() and not archive.parent.exists()


def test_manifest_parser_rejects_duplicate_json_keys(tmp_path, monkeypatch):
    store = _simple_store(tmp_path)
    folder = tmp_path / "snapshot"
    save_store(store, folder)
    manifest_path = folder / persist.STORE_MANIFEST_NAME
    raw = manifest_path.read_bytes()
    start = raw.index(b'"chain_length":')
    end = raw.index(b",", start)
    fragment = raw[start:end]
    manifest_path.write_bytes(raw[:end] + b"," + fragment + raw[end:])
    _reject_unrestored_snapshot(folder, tmp_path / "unused" / "runtime", monkeypatch)


def test_manifest_parser_rejects_rounded_json_numbers(tmp_path, monkeypatch):
    store = _simple_store(tmp_path)
    folder = tmp_path / "snapshot"
    manifest_path = save_store(store, folder)
    raw = manifest_path.read_bytes()
    assert raw.count(b'"surprise_mean":2') == 1
    manifest_path.write_bytes(raw.replace(b'"surprise_mean":2', b'"surprise_mean":2.0000000000000001'))
    _reject_unrestored_snapshot(folder, tmp_path / "unused" / "runtime", monkeypatch)


@pytest.mark.parametrize("kind", ["same", "inside-source", "source-inside-archive", "parent-traversal", "archive-symlink", "nonempty"])
def test_load_rejects_unsafe_overlapping_or_nonempty_runtime_archive(tmp_path, kind):
    store = _simple_store(tmp_path)
    folder = tmp_path / "snapshot"
    save_store(store, folder)
    archive = tmp_path / "runtime"
    if kind == "same":
        archive = folder
    elif kind == "inside-source":
        archive = folder / "runtime"
    elif kind == "source-inside-archive":
        archive = folder.parent
    elif kind == "parent-traversal":
        archive = tmp_path / "safe" / ".." / "outside"
    elif kind == "archive-symlink":
        destination = tmp_path / "archive-target"
        destination.mkdir()
        archive.symlink_to(destination, target_is_directory=True)
    else:
        archive.mkdir()
        sentinel = archive / "keep.bin"
        sentinel.write_bytes(b"keep")
    before = None if kind != "nonempty" else sentinel.read_bytes()
    _expect_bad_request(lambda: load_store(folder, archive_dir=archive))
    if kind == "nonempty":
        assert sentinel.read_bytes() == before
        assert tuple(path.name for path in archive.iterdir()) == ("keep.bin",)
    if kind == "archive-symlink":
        assert tuple((tmp_path / "archive-target").iterdir()) == ()


def _request(action: str, item_id: str | None = None) -> protocol.Request:
    payload = {"action": action}
    if item_id is not None:
        payload["item_id"] = item_id
    return protocol.Request.from_record({"req_id": "request-1", "op": "store", "payload": payload})


def _assert_action_size(change: StateChange, store: SchemaStore, extra: int) -> None:
    assert type(change) is StateChange and type(change.size) is StateSize
    assert change.size.state_bytes == store.total_payload_bytes + extra
    assert change.size.index_items == store.item_count
    assert set(change.size.store_bytes) == set(STORE_LAYERS)
    assert change.size.store_bytes == store.store_bytes_by_layer()
    encoded = canon.parse_json(canon.json_bytes(asdict(change)))
    assert encoded["size"]["state_bytes"] == store.total_payload_bytes + extra


def test_store_actions_match_protocol_requests_and_state_change_contract(tmp_path):
    store = _simple_store(tmp_path)
    meter = Mock()
    initial_chain = store.chain
    initial_step = store.current_step
    initial_meta = store.metas()
    for action, item_id in (("ls", None), ("show", "alpha")):
        request = _request(action, item_id)
        assert request.op == "store" and request.payload["action"] == action
        items, change = handle_store_action(store, **request.payload, meter=meter, extra_state_bytes=19)
        item_ids = ["alpha", "beta", "gamma"] if action == "ls" else ["alpha"]
        assert [item["item_id"] for item in items] == item_ids
        assert canon.parse_json(canon.json_bytes(items)) == list(items)
        if action == "show":
            assert items[0]["names"] == ["Place", "Topic"]
            assert items[0]["source_root_ids"] == [ROOT_A]
            assert items[0]["prior_versions"] == []
            assert items[0]["parent_item_id"] is items[0]["parent_version"] is None
        for item in items:
            meta = store.get_meta(item["item_id"])
            assert item["version"] == meta.version and item["layer"] == meta.layer
            assert item["label"] == meta.label and item["content_sha256"] == meta.content_sha256
            assert item["payload_bytes"] == meta.payload_bytes
            assert item["last_used_step"] == meta.stats.last_used_step and item["use_count"] == meta.stats.use_count
            assert item["consolidated_at"] is None and item["revoked"] is False and item["replaced_by"] is None
        _assert_action_size(change, store, 19)
    assert store.chain == initial_chain and store.current_step == initial_step and store.metas() == initial_meta
    meter.store_move.assert_not_called()

    request = _request("offload", "alpha")
    assert request.payload == {"action": "offload", "item_id": "alpha"}
    items, change = handle_store_action(store, "offload", "alpha", meter=meter, step=5, extra_state_bytes=19)
    assert items[0]["layer"] == "lowered"
    _assert_action_size(change, store, 19)
    assert store.chain[-1].event == "move"

    request = _request("load", "alpha")
    assert request.payload == {"action": "load", "item_id": "alpha"}
    items, change = handle_store_action(store, "load", "alpha", meter=meter, step=6, extra_state_bytes=19)
    assert items[0]["layer"] == "resident"
    _assert_action_size(change, store, 19)
    assert meter.store_move.call_count == 2


@pytest.mark.parametrize("action", ["show", "offload", "load"])
def test_store_actions_reject_absent_or_unknown_ids(tmp_path, action):
    store = _simple_store(tmp_path)
    with pytest.raises(FormatError) as missing:
        handle_store_action(store, action)
    assert missing.value.code == BAD_REQUEST
    with pytest.raises(FormatError) as unknown:
        handle_store_action(store, action, "missing")
    assert unknown.value.code == BAD_REQUEST


def test_store_actions_reject_bad_action_id_and_extra_size(tmp_path):
    store = _simple_store(tmp_path)
    with pytest.raises(FormatError) as invalid_action:
        handle_store_action(store, "erase")
    assert invalid_action.value.code == BAD_REQUEST
    with pytest.raises(FormatError) as invalid_id:
        handle_store_action(store, "show", "bad/id")
    assert invalid_id.value.code == BAD_REQUEST
    for invalid in (-1, True, 1.5):
        with pytest.raises(FormatError) as invalid_extra:
            handle_store_action(store, "ls", extra_state_bytes=invalid)
        assert invalid_extra.value.code == BAD_REQUEST
    with pytest.raises(FormatError) as request_error:
        _request("ls", "alpha")
    assert request_error.value.code == BAD_REQUEST
    _expect_bad_request(lambda: handle_store_action(store, "ls", "alpha"))
    with pytest.raises(FormatError) as request_error:
        _request("show")
    assert request_error.value.code == BAD_REQUEST


def test_noop_moves_leave_step_chain_and_meter_unchanged(tmp_path):
    store = _simple_store(tmp_path)
    meter = Mock()
    initial_chain, initial_step = store.chain, store.current_step
    handle_store_action(store, "offload", "beta", meter=meter, step=20)
    assert store.chain == initial_chain and store.current_step == initial_step
    handle_store_action(store, "offload", "gamma", meter=meter, step=20)
    assert store.chain == initial_chain and store.current_step == initial_step
    handle_store_action(store, "load", "alpha", meter=meter, step=20)
    assert store.chain == initial_chain and store.current_step == initial_step
    meter.store_move.assert_not_called()


def test_load_protects_the_requested_item(tmp_path):
    store = SchemaStore(tmp_path / "archive", StorePolicy(k_res=1, archive_after_idle=10))
    store.add_item(_item("target", root=ROOT_B, layer="lowered", value=2.0, key=(0.0, 1.0)), step=0, apply_ld7=False)
    store.add_item(_item("keeper", root=ROOT_A, stats=SchemaStats(last_used_step=1)), step=1, apply_ld7=False)
    items, _change = handle_store_action(store, "load", "target", step=2)
    assert items[0]["layer"] == "resident"
    assert store.get_meta("target").layer == "resident"
    assert store.get_meta("keeper").layer == "lowered"


def _revoked_store(tmp_path: Path) -> SchemaStore:
    store = SchemaStore(tmp_path / "archive", StorePolicy(2, 10))
    store.add_item(_item("revoked", root=ROOT_A), step=0, apply_ld7=False)
    store.revoke_source(ROOT_A, step=1)
    return store


def test_revoked_load_is_rejected_before_any_move(tmp_path):
    store = _revoked_store(tmp_path)
    meter = Mock()
    chain, step, layer = store.chain, store.current_step, store.get_meta("revoked").layer
    with pytest.raises(FormatError) as caught:
        handle_store_action(store, "load", "revoked", meter=meter, step=step + 1)
    assert caught.value.code == BAD_REQUEST
    assert store.chain == chain and store.current_step == step and store.get_meta("revoked").layer == layer
    meter.store_move.assert_not_called()


def test_revoked_load_never_moves(tmp_path, monkeypatch):
    store = _revoked_store(tmp_path)
    move = Mock(side_effect=AssertionError("revoked item reached the move path"))
    monkeypatch.setattr(store, "move_layer", move)
    _expect_bad_request(lambda: handle_store_action(store, "load", "revoked", step=store.current_step + 1))
    move.assert_not_called()


def test_store_move_budget_error_identity_propagates(tmp_path):
    store = _simple_store(tmp_path)
    budget_error = ContractError(BUDGET_EXCEEDED, "store movement budget reached")

    class Meter:
        def store_move(self, **kwargs):
            raise budget_error

    caught = None
    try:
        handle_store_action(store, "offload", "alpha", meter=Meter(), step=5)
    except ContractError as error:
        caught = error
    assert caught is budget_error


def test_answer_digest_ignores_operational_changes(tmp_path):
    store = SchemaStore(tmp_path / "archive", StorePolicy(4, 20))
    store.add_item(_item("digest", root=ROOT_A), step=0, apply_ld7=False)
    initial_part = {
        "schema_version": "fcl.model.schema-store-digest/v0",
        "items": [{
            "item_id": "digest", "version": 1, "content_sha256": store.get_meta("digest").content_sha256,
            "consolidated_at_count": None, "replaced_by": None, "revoked": False,
        }],
        "revoked_roots": [],
    }
    assert store.digest_part() == initial_part
    before = digest_state({"schema_store": initial_part})
    store.move_layer("digest", "lowered", step=1)
    assert digest_state({"schema_store": store.digest_part()}) == before
    store.record_assimilation_use("digest", step=2)
    assert digest_state({"schema_store": store.digest_part()}) == before
    for step, layer in enumerate(("archived", "lowered", "resident"), start=3):
        store.move_layer("digest", layer, step=step)
        assert digest_state({"schema_store": store.digest_part()}) == before


def test_answer_digest_changes_for_content_and_lifecycle_marks(tmp_path):
    content = SchemaStore(tmp_path / "content", StorePolicy(4, 20))
    content.add_item(_item("content", root=ROOT_A), step=0, apply_ld7=False)
    before = digest_state({"schema_store": content.digest_part()})
    content.commit_update(
        "content", new_branch=_branch(2.0), piece_key=(0.0, 1.0), residual_surprise=1.5,
        piece_names=("Place",), source_root_id=ROOT_B, step=1, apply_ld7=False,
    )
    assert digest_state({"schema_store": content.digest_part()}) != before

    consolidated = SchemaStore(tmp_path / "consolidated", StorePolicy(4, 20))
    consolidated.add_item(_item("consolidated", root=ROOT_A), step=0, apply_ld7=False)
    before = digest_state({"schema_store": consolidated.digest_part()})
    consolidated.consolidate("consolidated", SleepIndex(1), SleepIndex(1), step=1)
    assert digest_state({"schema_store": consolidated.digest_part()}) != before

    replaced = SchemaStore(tmp_path / "replaced", StorePolicy(4, 20))
    replaced.add_item(_item("parent", root=ROOT_A), step=0, apply_ld7=False)
    replaced.consolidate("parent", SleepIndex(1), SleepIndex(1), step=1)
    before = digest_state({"schema_store": replaced.digest_part()})
    replaced.spawn_child(
        "parent", child_id="child", matrices=BRANCH_MATRICES, init_seed=11,
        step=2, apply_ld7=False,
    )
    assert digest_state({"schema_store": replaced.digest_part()}) != before

    revoked = SchemaStore(tmp_path / "revoked", StorePolicy(4, 20))
    revoked.add_item(_item("revoked", root=ROOT_A), step=0, apply_ld7=False)
    before = digest_state({"schema_store": revoked.digest_part()})
    revoked.revoke_source(ROOT_A, step=1)
    assert digest_state({"schema_store": revoked.digest_part()}) != before


class _TinyMlp(nn.Module):
    def __init__(self, hidden_size: int, intermediate_size: int):
        super().__init__()
        self.up_proj = nn.Linear(hidden_size, intermediate_size)
        self.down_proj = nn.Linear(intermediate_size, hidden_size)

    def forward(self, hidden):
        return self.down_proj(self.up_proj(hidden).tanh())


class _TinyBlock(nn.Module):
    def __init__(self, hidden_size: int, intermediate_size: int):
        super().__init__()
        self.mlp = _TinyMlp(hidden_size, intermediate_size)

    def forward(self, hidden):
        return hidden + self.mlp(hidden)


class _TinyModel(nn.Module):
    def __init__(self):
        super().__init__()
        self.config = SimpleNamespace(hidden_size=32, intermediate_size=96, num_hidden_layers=2)
        self.embedding = nn.Embedding(19, 32)
        self.layers = nn.ModuleList(_TinyBlock(32, 96) for _ in range(2))
        self.readout = nn.Linear(32, 19, bias=False)

    def forward(self, *, input_ids, use_cache=False, output_hidden_states=False):
        hidden = self.embedding(input_ids)
        hidden = hidden + hidden.cumsum(dim=1) / torch.arange(
            1, hidden.shape[1] + 1, dtype=hidden.dtype, device=hidden.device
        )[None, :, None]
        states = [hidden]
        for layer in self.layers:
            hidden = layer(hidden)
            states.append(hidden)
        return SimpleNamespace(
            logits=self.readout(hidden),
            hidden_states=tuple(states) if output_hidden_states else None,
        )


def _tiny_model() -> _TinyModel:
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(43)
        return _TinyModel().cpu().eval()


_QUESTION = (1, 4, 7, 10)
_NEXT_PIECE = (2, 5, 8, 11)


def _cold_write(model, attachment, base: State, piece: tuple[int, ...]):
    branch, record = write_steps(model, attachment, base, piece, k=2, eta=0.2)
    steps = len(record.clip_ratios)
    assert not record.diverged and steps >= 1
    with attachment.bypassed():
        base_logits = full_logits(model, piece)
    with attachment.using(branch):
        written_logits = full_logits(model, piece)
    shift = bit_differences(written_logits, base_logits)
    assert shift > 0
    return branch, (steps, shift)


def _signature(model, attachment, piece):
    return extract_signature(model, piece, ref_mean=(0.1,) * model.config.hidden_size, attachment=attachment)


def _cold_initial_store(tmp_path: Path):
    model = _tiny_model()
    parent_piece = (1, 2, 3, 5, 8)
    store = SchemaStore(tmp_path / "cold-source", StorePolicy(k_res=1, archive_after_idle=3))
    writes = {}
    with attach(model, init_seed=19) as attachment:
        assert model.config.hidden_size == 32 and model.config.num_hidden_layers == 2
        assert model.config.intermediate_size == 96
        assert len(attachment.matrices) == 2 and all(matrix.in_dim == 96 for matrix in attachment.matrices)
        key, support = _signature(model, attachment, parent_piece)
        branch, writes["parent"] = _cold_write(model, attachment, attachment.state, parent_piece)
        store.add_item(
            SchemaItem(
                item_id="parent", version=1, layer="resident", key=key,
                active_support=support, name_counts=(("Topic", 1),), stats=SchemaStats(),
                lineage=SchemaLineage(source_root_ids=(ROOT_A,)), branch=branch,
            ), step=0, apply_ld7=False,
        )
        for step, (piece, surprise, root) in enumerate(
            (((2, 4, 6, 8), 1.0, ROOT_B), ((1, 3, 5, 7), 4.0, ROOT_C)), start=1
        ):
            branch, writes[f"commit-{step}"] = _cold_write(model, attachment, branch, piece)
            parent, _ = store.commit_update(
                "parent", new_branch=branch, piece_key=key, residual_surprise=surprise,
                piece_names=("Topic",), source_root_id=root, step=step, apply_ld7=False,
            )
        assert parent.stats.surprise_m2 == 4.5

        for seed, (item_id, root, last_used, piece) in enumerate(
            (
                ("anchor", ROOT_E, 3, _QUESTION),
                ("spare", ROOT_F, 2, (2, 3, 9, 12)),
                ("old", "9" * 64, 0, (4, 6, 10, 15)),
            ),
            start=21,
        ):
            initial = init_branch(BranchSpec(), attachment.matrices, init_seed=seed)
            trained, writes[item_id] = _cold_write(model, attachment, initial, piece)
            key, support = _signature(model, attachment, piece)
            store.add_item(
                SchemaItem(
                    item_id=item_id, version=1, layer="resident", key=key,
                    active_support=support, name_counts=(("Place", 1),),
                    stats=SchemaStats().welford_update(0.75, step=last_used),
                    lineage=SchemaLineage(source_root_ids=(root,)), branch=trained,
                ),
                step=3, apply_ld7=False,
            )

        moves = store.apply_policy(3)
        assert {(move.item_id, move.source, move.target) for move in moves} == {
            ("old", "resident", "archived"),
            ("spare", "resident", "lowered"),
            ("parent", "resident", "lowered"),
        }
        store.consolidate("parent", SleepIndex(1), SleepIndex(1), step=3)
        child_key, child_support = _signature(model, attachment, _QUESTION)
        blank = init_branch(BranchSpec(), attachment.matrices, init_seed=71)
        child_branch, writes["child"] = _cold_write(model, attachment, blank, _QUESTION)
        child, _ = store.spawn_child(
            "parent", child_id="child", matrices=attachment.matrices, init_seed=71,
            step=4, first_write=FirstWriteSpec(
                new_branch=child_branch, piece_key=child_key, residual_surprise=2.0,
                piece_names=("Place",), source_root_id=ROOT_D, active_support=child_support,
            ),
            apply_ld7=False,
        )
        assert child.stats.surprise_m2 > 0.0 and child.lineage.parent_version == parent.version
        assert store.get_meta("parent").lineage.replaced_by == "child"
        revoked, _ = store.revoke_source(ROOT_A, step=4)
        assert revoked == ("child", "parent")
        assert {meta.item_id: meta.layer for meta in store.metas()} == {
            "parent": "archived", "child": "archived", "old": "archived",
            "spare": "lowered", "anchor": "resident",
        }
        assert all(store.get_meta(item_id).lineage.revoked for item_id in revoked)
        assert not store.get_meta("anchor").lineage.revoked
        store.verify_chain()
    return store, model, writes


def _mounted_logits(store: SchemaStore, model: _TinyModel):
    logits = {}
    with attach(model, init_seed=19) as attachment:
        for item_id in ("anchor", "spare", "old"):
            with store.mount_to_slot(attachment, item_id):
                logits[item_id] = full_logits(model, _QUESTION).contiguous()
    return logits


def _write_next_and_commit(store: SchemaStore, model: _TinyModel):
    with attach(model, init_seed=19) as attachment:
        key, support = _signature(model, attachment, _NEXT_PIECE)
        current = store.load_branch_copy("anchor")
        branch, metrics = _cold_write(model, attachment, current, _NEXT_PIECE)
        meta, moves = store.commit_update(
            "anchor", new_branch=branch, piece_key=key, residual_surprise=1.75,
            piece_names=("Topic", "Place"), source_root_id="8" * 64,
            step=store.current_step + 1, active_support=support, apply_ld7=False,
        )
        assert meta.version == 2 and meta.stats.surprise_m2 == 0.5 and moves == ()
        with store.mount_to_slot(attachment, "anchor"):
            logits = full_logits(model, _NEXT_PIECE).contiguous()
    return _snapshot_fingerprint(store), logits, metrics


def test_cold_process_restore_preserves_next_real_commit(tmp_path):
    store, model, writes = _cold_initial_store(tmp_path)
    snapshot = tmp_path / "snapshot"
    save_store(store, snapshot)
    before = _snapshot_fingerprint(store)
    mounted = _mounted_logits(store, model)
    after, next_logits, next_metrics = _write_next_and_commit(store, model)
    expected_path = tmp_path / "expected.json"
    expected_path.write_bytes(canon.json_bytes({"before": before, "after": after, "next": next_metrics}))
    logits_path = tmp_path / "logits.safetensors"
    logits_path.write_bytes(save_tensors({**mounted, "next": next_logits}))

    original_archive = store.archive_dir
    shutil.rmtree(original_archive)
    runtime = tmp_path / "fresh-runtime"
    assert not original_archive.exists() and not runtime.exists()
    command = textwrap.dedent("""
        import runpy
        import sys
        from pathlib import Path

        assert "torch" not in sys.modules and "fcl.model.store" not in sys.modules
        ns = runpy.run_path("tests/p1/store/test_persist.py")
        expected = ns["canon"].parse_json(Path(sys.argv[3]).read_bytes())
        logits = ns["load_tensors"](Path(sys.argv[4]).read_bytes())
        store = ns["load_store"](sys.argv[1], archive_dir=sys.argv[2])
        store.verify_chain()
        model = ns["_tiny_model"]()
        actual = ns["_snapshot_fingerprint"](store)
        assert ns["canon"].json_bytes(actual) == ns["canon"].json_bytes(expected["before"])
        mounted = ns["_mounted_logits"](store, model)
        diffs = sum(ns["bit_differences"](tensor, logits[key]) for key, tensor in mounted.items())
        assert diffs == 0
        after, next_logits, metrics = ns["_write_next_and_commit"](store, model)
        assert ns["canon"].json_bytes(after) == ns["canon"].json_bytes(expected["after"])
        assert list(metrics) == expected["next"]
        next_diffs = ns["bit_differences"](next_logits, logits["next"])
        assert next_diffs == 0
        print(f"cold mounted full_logits bit_differences={diffs}; next commit bit_differences={next_diffs}")
    """)
    result = subprocess.run(
        [sys.executable, "-B", "-c", command, str(snapshot), str(runtime), str(expected_path), str(logits_path)],
        cwd=REPO, capture_output=True, text=True, timeout=60, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    print(f"CPU tiny model 96/32/2: write (steps, base logit bit differences) {writes}, next={next_metrics}")
    print(result.stdout.strip())


def test_store_source_import_boundary():
    forbidden = {"data_ext", "oracle", "banks"}
    paths = tuple((REPO / "fcl" / "model" / "store").glob("*.py"))
    assert paths
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                modules = [alias.name for alias in node.names]
                if isinstance(node, ast.ImportFrom):
                    modules.append(node.module or "")
                assert all(not (forbidden & set(module.split("."))) for module in modules), path.name


@pytest.mark.parametrize("module", ["fcl.model.store", "fcl.model.contracts", "fcl.model.groups.binding"])
def test_standalone_cold_package_imports(module):
    command = textwrap.dedent("""
        import importlib
        import sys
        module = sys.argv[1]
        package = importlib.import_module(module)
        if module == "fcl.model.store":
            assert package.STORE_MANIFEST_NAME == "store_state.json"
            assert callable(package.save_store) and callable(package.load_store)
        else:
            assert all(not name.startswith(("torch", "transformers", "fcl.model.store"))
                       for name in sys.modules)
    """)
    result = subprocess.run(
        [sys.executable, "-B", "-c", command, module],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr

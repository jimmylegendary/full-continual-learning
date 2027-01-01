"""Lifecycle, atomic child publication, and replayable chain checks."""

from __future__ import annotations

import copy
from dataclasses import replace
from enum import StrEnum
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
import torch
from torch import nn

import fcl.model.store as store_api
from fcl.contracts import canon
from fcl.contracts.clock import SegmentClock
from fcl.contracts.errors import BAD_REQUEST, BUDGET_EXCEEDED, CLOCK_MISMATCH, ContractError, FormatError
from fcl.contracts.meter import MeterRecorder
from fcl.model.contracts import placement
from fcl.model.contracts.clocks import SleepIndex
from fcl.model.fast.attach import Attachment, attach, bit_differences, full_logits
from fcl.model.fast.branch import RANK, BranchSpec, Matrix, State, init_branch
from fcl.model.fast.write import write_steps
from fcl.model.store import (
    ChainEntry,
    FirstWriteSpec,
    GENESIS_SHA256,
    SchemaItem,
    SchemaLineage,
    SchemaStats,
    SchemaStore,
    StoreMoveEvent,
    StorePolicy,
    extract_signature,
    handle_store_action,
    load_store,
    save_store,
    verify_chain,
)
from fcl.model.store.tiers import TieredStore, deserialize_branch_bytes

ROOT_A = "a" * 64
ROOT_B = "b" * 64
ROOT_C = "c" * 64
ROOT_CONTROL = "d" * 64


def _branch(value: float = 1.0, *, path: str = "projection") -> State:
    return {
        path: (
            torch.full((RANK, 4), value, dtype=torch.float32),
            torch.full((3, RANK), value, dtype=torch.float32),
        )
    }


def _item(
    item_id: str,
    *,
    root: str | None = None,
    layer: str = "resident",
    value: float = 1.0,
    key: tuple[float, ...] = (1.0, 0.0),
    last_used_step: int = 0,
    branch: State | None = None,
    lineage: SchemaLineage | None = None,
) -> SchemaItem:
    state = _branch(value) if branch is None else branch
    history = lineage or SchemaLineage(source_root_ids=() if root is None else (root,))
    return SchemaItem(
        item_id=item_id,
        version=1,
        layer=layer,
        key=torch.tensor(key, dtype=torch.float32),
        active_support={path: tuple(range(min(64, a.shape[1]))) for path, (a, _b) in state.items()},
        name_counts=(("Cedar", 2),),
        stats=SchemaStats(last_used_step=last_used_step),
        lineage=history,
        branch=state,
    )


def _width_branch(width: int, *, path: str = "projection") -> State:
    return {
        path: (
            torch.ones(RANK, width, dtype=torch.float32),
            torch.zeros(3, RANK, dtype=torch.float32),
        )
    }


def _lifecycle_snapshot(store: SchemaStore) -> dict[str, object]:
    metas = store.metas()
    branches = {
        meta.item_id: (
            store._load_branch_for_persistence(meta.item_id)
            if meta.lineage.revoked
            else store.load_branch_copy(meta.item_id)
        )
        for meta in metas
    }
    candidates = () if not metas else store.search_candidates(metas[0].key, top_k=max(1, len(metas)))
    files = ()
    if store.archive_dir.exists():
        files = tuple(
            (path.name, path.read_bytes())
            for path in sorted(store.archive_dir.iterdir())
            if path.is_file()
        )
    return {
        "metas": metas,
        "branches": branches,
        "chain": store.chain,
        "step": store.current_step,
        "sleep": store.current_sleep_index,
        "roots": store.revoked_roots,
        "layers": store.layer_counts(),
        "candidates": candidates,
        "files": files,
    }


def _assert_lifecycle_snapshot(store: SchemaStore, expected: dict[str, object]) -> None:
    assert store.metas() == expected["metas"]
    assert store.chain == expected["chain"]
    assert store.current_step == expected["step"]
    assert store.current_sleep_index == expected["sleep"]
    assert store.revoked_roots == expected["roots"]
    assert store.layer_counts() == expected["layers"]
    files = ()
    if store.archive_dir.exists():
        files = tuple(
            (path.name, path.read_bytes())
            for path in sorted(store.archive_dir.iterdir())
            if path.is_file()
        )
    assert files == expected["files"]
    metas = store.metas()
    candidates = () if not metas else store.search_candidates(metas[0].key, top_k=max(1, len(metas)))
    assert candidates == expected["candidates"]
    expected_branches = expected["branches"]
    assert set(expected_branches) == {meta.item_id for meta in metas}
    metas_by_id = {meta.item_id: meta for meta in metas}
    for item_id, branch in expected_branches.items():
        actual = (
            store._load_branch_for_persistence(item_id)
            if metas_by_id[item_id].lineage.revoked
            else store.load_branch_copy(item_id)
        )
        _assert_state_bits(actual, branch)


def _support_for(branch: State) -> dict[str, tuple[int, ...]]:
    return {
        path: tuple(range(min(64, a.shape[1])))
        for path, (a, _b) in branch.items()
    }


def _attachment_item(item_id: str, root: str, attachment: Attachment, *, branch: State | None = None) -> SchemaItem:
    state = init_branch(BranchSpec(), attachment.matrices, 19) if branch is None else branch
    return SchemaItem(
        item_id=item_id,
        version=1,
        layer="resident",
        key=torch.tensor((1.0, 0.0), dtype=torch.float32),
        active_support=_support_for(state),
        name_counts=(("Cedar", 1),),
        stats=SchemaStats(),
        lineage=SchemaLineage(source_root_ids=(root,)),
        branch=state,
    )


def _changed_branch(branch: State) -> State:
    changed = {path: (a.clone(), b.clone()) for path, (a, b) in branch.items()}
    first = next(iter(changed))
    changed[first][1][0, 0] = 0.25
    return changed


def _revoke_fixture(tmp_path: Path, attachment: Attachment) -> SchemaStore:
    store = _store(tmp_path, k_res=10, archive_after_idle=100)
    store.add_item(_attachment_item("a-direct", ROOT_A, attachment), step=0, apply_ld7=False)
    store.add_item(_attachment_item("z-direct", ROOT_A, attachment), step=0, apply_ld7=False)
    store.add_item(_attachment_item("control", ROOT_CONTROL, attachment), step=0, apply_ld7=False)
    store.consolidate("a-direct", SleepIndex(1), SleepIndex(1), step=1)
    store.spawn_child(
        "a-direct", child_id="b-descendant", matrices=attachment.matrices,
        init_seed=31, step=2, apply_ld7=False,
    )
    return store


@pytest.mark.parametrize(
    "input_kind",
    ("item_id", "commit_root", "child_id", "first_write_root", "revoke_root"),
)
def test_string_subclass_inputs_fail_before_lifecycle_changes(tmp_path, input_kind):
    class ItemName(StrEnum):
        CHILD = "enum-child"
        NEW = "enum-new"

    class RootName(StrEnum):
        SOURCE_A = "a" * 64
        SOURCE_B = "b" * 64

    store = _store(tmp_path, k_res=10)
    if input_kind == "item_id":
        before = _lifecycle_snapshot(store)
        with pytest.raises(FormatError):
            item = _item(ItemName.NEW, root=ROOT_A)
            store.add_item(item, step=0, apply_ld7=False)
    elif input_kind == "commit_root":
        store.add_item(_item("item", root=ROOT_A), step=0, apply_ld7=False)
        before = _lifecycle_snapshot(store)
        with pytest.raises(FormatError):
            store.commit_update(
                "item", new_branch=_changed_branch(store.load_branch_copy("item")),
                piece_key=(0.0, 1.0), residual_surprise=1.0,
                piece_names=("Birch",), source_root_id=RootName.SOURCE_B,
                step=1, apply_ld7=False,
            )
    elif input_kind in {"child_id", "first_write_root"}:
        store.add_item(_item("parent", root=ROOT_A), step=0, apply_ld7=False)
        store.consolidate("parent", SleepIndex(1), SleepIndex(1), step=1)
        before = _lifecycle_snapshot(store)
        matrices = (Matrix("projection", 4, 3),)
        if input_kind == "child_id":
            with pytest.raises(FormatError):
                store.spawn_child(
                    "parent", child_id=ItemName.CHILD, matrices=matrices,
                    init_seed=5, step=2, apply_ld7=False,
                )
        else:
            with pytest.raises(FormatError):
                store.spawn_child(
                    "parent", child_id="child", matrices=matrices,
                    init_seed=5, step=2, apply_ld7=False,
                    first_write=FirstWriteSpec(
                        _branch(2.0), (0.0, 1.0), 1.0, ("Birch",), RootName.SOURCE_B
                    ),
                )
    else:
        store.add_item(_item("item", root=ROOT_A), step=0, apply_ld7=False)
        before = _lifecycle_snapshot(store)
        with pytest.raises(FormatError):
            store.revoke_source(RootName.SOURCE_A, step=1)
    _assert_lifecycle_snapshot(store, before)
    store.verify_chain()


def test_chain_replay_binds_initial_usage_and_source_roots_to_live_metadata(tmp_path):
    store = _store(tmp_path, k_res=10)
    seeded = _item(
        "seeded", root=ROOT_A,
        last_used_step=2,
    )
    store.add_item(seeded, step=2, apply_ld7=False)
    initial = store.get_meta("seeded")
    bad_initial_count = replace(initial, stats=replace(initial.stats, use_count=1))
    bad_initial_step = replace(initial, stats=replace(initial.stats, last_used_step=1))
    for bad_meta in (bad_initial_count, bad_initial_step):
        with pytest.raises(FormatError):
            verify_chain(store.chain, {"seeded": bad_meta}, store.revoked_roots)

    store.record_assimilation_use("seeded", step=3)
    used = store.get_meta("seeded")
    with pytest.raises(FormatError):
        verify_chain(
            store.chain,
            {"seeded": replace(used, stats=replace(used.stats, use_count=0))},
            store.revoked_roots,
        )
    with pytest.raises(FormatError):
        verify_chain(
            store.chain,
            {"seeded": _rebuild_item(used, store.load_branch_copy("seeded"), (ROOT_B,))},
            store.revoked_roots,
        )


def test_add_rejects_future_consolidation_marks_without_publication(tmp_path):
    store = _store(tmp_path)
    future = _item(
        "future", root=ROOT_A,
        lineage=SchemaLineage(consolidated_at=SleepIndex(2), source_root_ids=(ROOT_A,)),
    )
    before = _lifecycle_snapshot(store)

    with pytest.raises(ContractError):
        store.add_item(future, step=0, apply_ld7=False)

    _assert_lifecycle_snapshot(store, before)
    assert store.current_sleep_index == SleepIndex(0)
    store.verify_chain()


@pytest.mark.parametrize("width", (32, 96))
def test_commit_and_first_write_reject_short_support_without_lifecycle_changes(tmp_path, width):
    store = _store(tmp_path, k_res=10)
    branch = _width_branch(width)
    store.add_item(_item("item", root=ROOT_A, branch=branch), step=0, apply_ld7=False)
    short_support = {"projection": (0,)}
    before_commit = _lifecycle_snapshot(store)

    with pytest.raises(FormatError):
        store.commit_update(
            "item", new_branch=_width_branch(width), piece_key=(1.0, 0.0),
            residual_surprise=1.0, piece_names=("Birch",), source_root_id=ROOT_B,
            step=1, active_support=short_support, apply_ld7=False,
        )

    _assert_lifecycle_snapshot(store, before_commit)
    store.consolidate("item", SleepIndex(1), SleepIndex(1), step=1)
    before_spawn = _lifecycle_snapshot(store)
    first_write = FirstWriteSpec(
        new_branch=_width_branch(width, path="projection"),
        piece_key=(1.0, 0.0), residual_surprise=1.0, piece_names=("Birch",),
        source_root_id=ROOT_B, active_support=short_support,
    )
    with pytest.raises(FormatError):
        store.spawn_child(
            "item", child_id="child", matrices=(Matrix("projection", width, 3),),
            init_seed=7, step=2, first_write=first_write, apply_ld7=False,
        )

    _assert_lifecycle_snapshot(store, before_spawn)
    store.verify_chain()


def test_noop_layer_move_still_validates_step_without_changing_state(tmp_path):
    store = _store(tmp_path)
    store.add_item(_item("item", root=ROOT_A, last_used_step=2), step=2, apply_ld7=False)
    before = _lifecycle_snapshot(store)

    for step in (-1, False, 1):
        with pytest.raises(FormatError):
            store.move_layer("item", "resident", step=step)

    _assert_lifecycle_snapshot(store, before)
    store.verify_chain()


def _store(tmp_path: Path, *, k_res: int = 10, archive_after_idle: int = 100) -> SchemaStore:
    return SchemaStore(tmp_path / "archive", StorePolicy(k_res, archive_after_idle))


def _assert_bits(left: torch.Tensor, right: torch.Tensor) -> None:
    assert left.shape == right.shape and left.dtype == right.dtype
    assert torch.equal(left.detach().cpu().contiguous().view(torch.int32), right.detach().cpu().contiguous().view(torch.int32))


def _assert_state_bits(left: State, right: State) -> None:
    assert left.keys() == right.keys()
    for path in left:
        for a, b in zip(left[path], right[path], strict=True):
            _assert_bits(a, b)


def _rebuild_item(meta, branch: State, roots: tuple[str, ...]) -> SchemaItem:
    lineage = replace(meta.lineage, source_root_ids=roots)
    return SchemaItem(
        item_id=meta.item_id,
        version=meta.version,
        layer=meta.layer,
        key=meta.key_tensor(),
        active_support=meta.active_support,
        name_counts=meta.name_counts,
        stats=meta.stats,
        lineage=lineage,
        branch=branch,
    )


def _rehash_chain(entries: tuple[ChainEntry, ...], replacements: dict[str, tuple[str, str]]) -> tuple[ChainEntry, ...]:
    rebuilt = []
    previous = GENESIS_SHA256
    for entry in entries:
        changes = {"prev_sha256": previous, "entry_sha256": GENESIS_SHA256}
        if entry.item_id in replacements:
            old_hash, new_hash = replacements[entry.item_id]
            for field in ("before_content_sha256", "after_content_sha256"):
                if getattr(entry, field) == old_hash:
                    changes[field] = new_hash
            if hasattr(entry, "before_source_root_ids"):
                if entry.event == "spawn_child":
                    changes["after_source_root_ids"] = ()
                else:
                    changes["before_source_root_ids"] = ()
                    changes["after_source_root_ids"] = ()
        candidate = replace(entry, **changes)
        digest = canon.hash_obj(candidate.hash_payload())
        candidate = replace(candidate, entry_sha256=digest)
        rebuilt.append(candidate)
        previous = digest
    return tuple(rebuilt)


def _rootless_child_store(tmp_path: Path) -> SchemaStore:
    original = _store(tmp_path / "source", k_res=10)
    original.add_item(_item("parent", root=ROOT_A), step=0, apply_ld7=False)
    original.consolidate("parent", SleepIndex(1), SleepIndex(1), step=1)
    original.spawn_child(
        "parent", child_id="child", matrices=(Matrix("projection", 4, 3),), init_seed=23,
        step=2, first_write=None, apply_ld7=False,
    )

    child_meta = original.get_meta("child")
    child = _rebuild_item(child_meta, original.load_branch_copy("child"), ())
    chain = _rehash_chain(
        original.chain,
        {"child": (child_meta.content_sha256, child.content_sha256)},
    )
    rootless = SchemaStore._from_validated(
        tmp_path / "rootless-archive",
        original.policy,
        items=(
            SchemaItem.from_meta(original.get_meta("parent"), original.load_branch_copy("parent")),
            child,
        ),
        current_step=original.current_step,
        current_sleep_index=original.current_sleep_index,
        revoked_roots=original.revoked_roots,
        chain=chain,
    )
    assert rootless.get_meta("child").lineage.source_root_ids == ()
    rootless.record_assimilation_use("child", step=3)
    revoked, _moves = rootless.revoke_source(ROOT_A, step=3)
    assert revoked == ("child", "parent")
    rootless.verify_chain()
    return rootless


def _move_root_revocation_before_use(chain: tuple[ChainEntry, ...]) -> tuple[ChainEntry, ...]:
    reordered = list(chain)
    use_index = next(index for index, entry in enumerate(reordered) if entry.event == "use")
    root_index = next(index for index, entry in enumerate(reordered) if entry.event == "revoke_root")
    use, root = reordered[use_index], reordered[root_index]
    assert use.item_id == "child"
    assert use.step == root.step == 3
    assert use_index + 1 == root_index
    reordered[use_index] = replace(root, seq=use.seq)
    reordered[root_index] = replace(use, seq=root.seq)
    return _rehash_chain(tuple(reordered), {})


@pytest.mark.parametrize(
    ("target", "message"),
    (("store", "SchemaStore cannot be copied"), ("tiers", "TieredStore cannot be copied")),
)
@pytest.mark.parametrize("copier", (copy.copy, copy.deepcopy), ids=("copy", "deepcopy"))
def test_store_handles_reject_shallow_and_deep_copy(tmp_path, target, message, copier):
    store = _store(tmp_path)
    value = store if target == "store" else store._tiers

    with pytest.raises(FormatError) as caught:
        copier(value)

    assert caught.value.code == BAD_REQUEST
    assert caught.value.message == message


def test_unregistered_backing_tier_requires_managing_store(tmp_path):
    store = _store(tmp_path)
    unregistered = type(store._tiers)(tmp_path / "unregistered", store.policy)
    operations = (
        lambda: unregistered.apply_policy(0),
        lambda: TieredStore.apply_policy(unregistered, 0),
    )

    for operation in operations:
        with pytest.raises(FormatError) as caught:
            operation()
        assert caught.value.code == BAD_REQUEST
        assert caught.value.message == "tier operation requires a managing SchemaStore"


@pytest.mark.parametrize("entrypoint", ("verify_chain", "load_store"))
def test_use_after_root_revocation_rejects_rootless_child(tmp_path, entrypoint):
    store = _rootless_child_store(tmp_path)
    invalid_chain = _move_root_revocation_before_use(store.chain)

    if entrypoint == "verify_chain":
        store._chain = invalid_chain
        with pytest.raises(FormatError) as caught:
            store.verify_chain()
    else:
        manifest_path = save_store(store, tmp_path / "snapshot")
        manifest = canon.parse_json(manifest_path.read_bytes())
        manifest["chain"] = [
            {**entry.hash_payload(), "entry_sha256": entry.entry_sha256}
            for entry in invalid_chain
        ]
        manifest["chain_length"] = len(invalid_chain)
        manifest["chain_head_sha256"] = invalid_chain[-1].entry_sha256
        manifest_path.write_bytes(canon.json_bytes(manifest))
        with pytest.raises(FormatError) as caught:
            load_store(tmp_path / "snapshot", archive_dir=tmp_path / "loaded-archive")

    assert caught.value.code == BAD_REQUEST
    assert caught.value.message == "invalid transition chain: use references a revoked source root"


def test_commit_isolates_other_layers_and_near_opposite_ema_rolls_back(tmp_path):
    store = _store(tmp_path, k_res=10, archive_after_idle=1)
    items = (
        _item("target", root=ROOT_A, value=1.0),
        _item("lower", root=ROOT_B, layer="lowered", value=2.0),
        _item("archive", root=ROOT_C, layer="archived", value=3.0),
    )
    for item in items:
        store.add_item(item, step=0, apply_ld7=False)
    untouched_meta = {item_id: store.get_meta(item_id) for item_id in ("lower", "archive")}
    untouched_state = {item_id: store.load_branch_copy(item_id) for item_id in ("lower", "archive")}
    before_chain = store.chain
    before_target = store.get_meta("target")
    before_files = {path.name: path.read_bytes() for path in store.archive_dir.iterdir()}
    meter = Mock()
    for bad_key in ((-1.0, 0.0), (-1.0, 1e-13)):
        with pytest.raises(FormatError):
            store.commit_update(
                "target", new_branch=_branch(4.0), piece_key=bad_key, residual_surprise=2.5,
                piece_names=("Cedar",), source_root_id="e" * 64, step=1,
                    active_support={"projection": (1, 0, 2, 3)}, apply_ld7=True, meter=meter,
            )
        assert store.get_meta("target") == before_target
        assert store.chain == before_chain
        assert store.current_step == 0
        _assert_state_bits(store.load_branch_copy("target"), items[0].branch())
        assert {path.name: path.read_bytes() for path in store.archive_dir.iterdir()} == before_files
        meter.store_move.assert_not_called()

    updated, moves = store.commit_update(
        "target", new_branch=_branch(4.0), piece_key=(0.0, 1.0), residual_surprise=2.5,
        piece_names=("Cedar", "Cedar", "Birch"), source_root_id="e" * 64, step=1,
        active_support={"projection": (1, 0, 2, 3)}, apply_ld7=False,
    )
    assert moves == ()
    assert (updated.version, updated.lineage.prior_versions, updated.name_counts) == (2, (1,), (("Birch", 1), ("Cedar", 4)))
    assert updated.active_support == (("projection", (1, 0, 2, 3)),)
    assert updated.key == pytest.approx((2**-0.5, 2**-0.5))
    assert updated.content_sha256 != before_target.content_sha256
    assert updated.stats.accepted_count == 1 and updated.stats.surprise_mean == 2.5
    assert updated.stats.use_count == 1 and updated.stats.last_used_step == 1
    assert updated.lineage.source_root_ids == (ROOT_A, "e" * 64)
    for item_id in untouched_meta:
        assert store.get_meta(item_id) == untouched_meta[item_id]
        _assert_bits(store.get_meta(item_id).key_tensor(), untouched_meta[item_id].key_tensor())
        _assert_state_bits(store.load_branch_copy(item_id), untouched_state[item_id])
    store.verify_chain()


def test_use_updates_only_usage_and_commit_policy_runs_as_a_separate_transition(tmp_path):
    store = _store(tmp_path / "usage", k_res=10)
    store.add_item(_item("usage", root=ROOT_A), step=0, apply_ld7=False)
    initial = store.get_meta("usage")
    initial_branch = store.load_branch_copy("usage")
    used = store.record_assimilation_use("usage", step=1)
    assert (used.version, used.content_sha256, used.key, used.active_support, used.name_counts, used.lineage) == (
        initial.version, initial.content_sha256, initial.key, initial.active_support, initial.name_counts, initial.lineage
    )
    assert used.stats == replace(initial.stats, use_count=1, last_used_step=1)
    consolidated = store.consolidate("usage", SleepIndex(1), SleepIndex(1), step=2)
    used_again = store.record_assimilation_use("usage", step=3)
    assert used_again.lineage.consolidated_at == SleepIndex(1)
    assert used_again.content_sha256 == consolidated.content_sha256
    assert used_again.stats == replace(consolidated.stats, use_count=2, last_used_step=3)
    _assert_state_bits(store.load_branch_copy("usage"), initial_branch)
    store.verify_chain()

    policy_store = _store(tmp_path / "policy", k_res=1, archive_after_idle=100)
    for item_id, root in (("a", ROOT_A), ("b", ROOT_B), ("target", ROOT_C)):
        policy_store.add_item(_item(item_id, root=root), step=0, apply_ld7=False)
    target, no_moves = policy_store.commit_update(
        "target", new_branch=_branch(2.0), piece_key=(0.0, 1.0), residual_surprise=1.5,
        piece_names=("Birch",), source_root_id="e" * 64, step=1, apply_ld7=False,
    )
    assert no_moves == () and target.version == 2
    events = policy_store.apply_policy(1)
    assert tuple(event.item_id for event in events) == ("a", "b")
    assert policy_store.get_meta("target").layer == "resident"
    assert tuple(entry.event for entry in policy_store.chain[-2:]) == ("move", "move")
    policy_store.verify_chain()


@pytest.mark.parametrize("entrypoint", ("offload", "direct_move"))
@pytest.mark.parametrize("meter_result", ("return", "budget_error"))
def test_reentrant_meter_move_keeps_chain_replayable(tmp_path, entrypoint, meter_result):
    store = _store(tmp_path, k_res=10, archive_after_idle=100)
    store.add_item(_item("one", root=ROOT_A), step=0, apply_ld7=False)
    store.add_item(_item("two", root=ROOT_B, key=(0.0, 1.0)), step=0, apply_ld7=False)
    rows = []
    observed_chains = []
    use_results = []
    injected_error = ContractError(BUDGET_EXCEEDED, "meter budget reached")
    clock = SegmentClock("reentrant-store")
    clock.open("feed", "in")

    def emit(row):
        rows.append(row)
        observed_chains.append(tuple(entry.event for entry in store.chain))
        use_results.append(store.record_assimilation_use("two", step=1))
        if meter_result == "budget_error":
            raise injected_error

    meter = MeterRecorder(clock, emit)

    def move_one():
        if entrypoint == "offload":
            return handle_store_action(store, "offload", "one", meter=meter, step=1)
        return store.move_layer("one", "lowered", step=1, meter=meter)

    caught = None
    result = None
    try:
        result = move_one()
    except Exception as error:
        caught = error

    assert len(rows) == 1
    assert len(use_results) == 1
    if meter_result == "budget_error":
        assert caught is injected_error
    else:
        assert caught is None
    assert observed_chains == [("add", "add", "move")]
    if entrypoint == "offload" and meter_result == "return":
        assert result[0][0]["layer"] == "lowered"
    assert store.get_meta("one").layer == "lowered"
    used_stats = store.get_meta("two").stats
    assert used_stats.use_count == 1
    assert used_stats.last_used_step == 1
    assert tuple(entry.event for entry in store.chain) == ("add", "add", "move", "use")
    store.verify_chain()
    store.save(tmp_path / "snapshot")


def test_consolidation_checks_clock_and_rank_one_search_mount_write_gates(tmp_path):
    store = _store(tmp_path)
    store.add_item(_item("rank-one", root=ROOT_A), step=0, apply_ld7=False)
    store.add_item(_item("other", root=ROOT_B, key=(0.0, 1.0)), step=0, apply_ld7=False)
    with patch.object(placement, "check_consolidation", wraps=placement.check_consolidation) as check:
        consolidated = store.consolidate("rank-one", SleepIndex(1), SleepIndex(1), step=1)
        assert consolidated.lineage.consolidated_at == SleepIndex(1)
        check.assert_called_once_with(consolidated.to_placement(), SleepIndex(1))
        with pytest.raises(ContractError) as future:
            store.consolidate("other", SleepIndex(2), SleepIndex(1))
        assert future.value.code == CLOCK_MISMATCH
    with pytest.raises(ContractError) as wrong_type:
        store.consolidate("other", SleepIndex(1), "1")
    assert wrong_type.value.code == CLOCK_MISMATCH
    with pytest.raises(ContractError) as backward:
        store.consolidate("other", SleepIndex(1), SleepIndex(0))
    assert backward.value.code == CLOCK_MISMATCH
    assert store.current_sleep_index == SleepIndex(1)
    assert store.search_candidates((1.0, 0.0), top_k=1) == (("rank-one", 1.0),)

    model = _tiny_model()
    with attach(model, init_seed=13) as attachment:
        replacement = patch.object(TieredStore, "replace_item", autospec=True)
        with replacement as replace_item:
            with pytest.raises(FormatError):
                store.commit_update(
                    "rank-one", new_branch=_branch(2.0), piece_key=(1.0, 0.0),
                    residual_surprise=1.0, piece_names=("Cedar",), source_root_id=ROOT_B,
                    step=2, apply_ld7=False,
                )
            replace_item.assert_not_called()
        with patch.object(Attachment, "using", autospec=True) as using:
            with pytest.raises(FormatError):
                with store.mount_to_slot(attachment, "rank-one"):
                    pytest.fail("consolidated item mounted")
            using.assert_not_called()


def test_child_is_fresh_single_successor_and_first_write_is_atomic(tmp_path):
    store = _store(tmp_path)
    parent = _item("parent", root=ROOT_A, value=2.0)
    assert torch.count_nonzero(parent.branch()["projection"][1]) > 0
    store.add_item(parent, step=0, apply_ld7=False)
    store.consolidate("parent", SleepIndex(1), SleepIndex(1), step=1)
    matrices = (Matrix("projection", 4, 3),)
    blank = init_branch(BranchSpec(), matrices, 73)
    before_parent = store.get_meta("parent")
    before_chain = store.chain
    before_ids = store.item_ids()
    before_candidates = store.search_candidates((1.0, 0.0))
    before_files = tuple(store.archive_dir.iterdir())
    meter = Mock()
    invalid = FirstWriteSpec(
        new_branch={"projection": (torch.zeros(RANK, 5), torch.zeros(3, RANK))},
        piece_key=(1.0, 0.0), residual_surprise=1.0, piece_names=("Cedar",), source_root_id=ROOT_B,
    )
    with pytest.raises(FormatError):
        store.spawn_child(
            "parent", child_id="other", matrices=matrices, init_seed=74, step=3,
            first_write=invalid, meter=meter,
        )
    with pytest.raises(FormatError):
        store.spawn_child(
            "parent", child_id="other", matrices=matrices, init_seed=74, step=3,
            first_write=False, meter=meter,
        )
    assert store.get_meta("parent") == before_parent
    assert store.search_candidates((1.0, 0.0)) == before_candidates
    assert store.item_count == len(before_ids)
    assert store.chain == before_chain and store.item_ids() == before_ids
    assert tuple(store.archive_dir.iterdir()) == before_files
    meter.store_move.assert_not_called()

    meta, moves = store.spawn_child("parent", child_id="child", matrices=matrices, init_seed=73, step=2, apply_ld7=False)
    assert moves == () and meta.version == 1 and meta.lineage.parent_item_id == "parent"
    _assert_state_bits(store.load_branch_copy("child"), blank)
    assert all(torch.count_nonzero(pair[1]) == 0 for pair in store.load_branch_copy("child").values())
    assert meta.key == before_parent.key and meta.active_support == before_parent.active_support
    assert meta.name_counts == before_parent.name_counts
    assert meta.stats == replace(before_parent.stats, last_used_step=2, use_count=0)
    assert meta.lineage.source_root_ids == before_parent.lineage.source_root_ids
    assert store.search_candidates((1.0, 0.0)) == (("child", 1.0),)
    assert store.get_meta("parent").lineage.replaced_by == "child"
    after_child = store.chain
    with patch.object(TieredStore, "register_item", autospec=True) as register:
        with pytest.raises(FormatError):
            store.spawn_child("parent", child_id="second", matrices=matrices, init_seed=74, step=3)
        register.assert_not_called()
    assert store.chain == after_child and store.item_ids() == ("child", "parent")
    store.verify_chain()


def test_child_ld7_failure_rolls_back_prior_archive_and_allows_same_id_retry(tmp_path):
    store = _store(tmp_path, k_res=1, archive_after_idle=1)
    store.add_item(_item("a-stale", root=ROOT_A), step=0, apply_ld7=False)
    store.add_item(_item("parent", root=ROOT_B), step=0, apply_ld7=False)
    store.consolidate("parent", SleepIndex(1), SleepIndex(1), step=1)
    collision = store.archive_dir / "parent.v1.safetensors"
    collision.write_bytes(b"occupied")
    before = _lifecycle_snapshot(store)
    import fcl.model.store.tiers as tiers_module

    original_write = tiers_module._write_archive
    published: list[str] = []

    def record_write(directory, filename, data, meta):
        result = original_write(directory, filename, data, meta)
        published.append(filename)
        return result

    with patch("fcl.model.store.tiers._write_archive", side_effect=record_write):
        with pytest.raises(FormatError):
            store.spawn_child(
                "parent", child_id="retry-child", matrices=(Matrix("projection", 4, 3),),
                init_seed=17, step=2, apply_ld7=True,
            )
    assert published == ["a-stale.v1.safetensors"]
    _assert_lifecycle_snapshot(store, before)
    assert not store.has_item("retry-child")
    store.verify_chain()

    collision.unlink()
    child, moves = store.spawn_child(
        "parent", child_id="retry-child", matrices=(Matrix("projection", 4, 3),),
        init_seed=17, step=2, apply_ld7=True,
    )
    assert child.item_id == "retry-child"
    assert tuple(event.item_id for event in moves) == ("a-stale", "parent")
    assert store.get_meta("a-stale").layer == "archived"
    assert store.get_meta("parent").lineage.replaced_by == "retry-child"
    assert store.get_meta("parent").layer == "archived"
    store.verify_chain()


def test_child_meter_failure_rolls_back_and_preserves_error_identity(tmp_path):
    store = _store(tmp_path, k_res=1, archive_after_idle=1)
    store.add_item(_item("a-stale", root=ROOT_A), step=0, apply_ld7=False)
    store.add_item(_item("parent", root=ROOT_B), step=0, apply_ld7=False)
    store.consolidate("parent", SleepIndex(1), SleepIndex(1), step=1)
    injected_error = ContractError(BUDGET_EXCEEDED, "child move budget reached")
    meter_calls = []

    class _FailingMeter:
        def store_move(self, **fields):
            meter_calls.append(fields)
            raise injected_error

    before = _lifecycle_snapshot(store)
    with pytest.raises(ContractError) as failure:
        store.spawn_child(
            "parent", child_id="retry-child", matrices=(Matrix("projection", 4, 3),),
            init_seed=17, step=2, apply_ld7=True, meter=_FailingMeter(),
        )
    assert failure.value is injected_error
    assert len(meter_calls) == 1
    _assert_lifecycle_snapshot(store, before)
    assert not store.has_item("retry-child")
    store.verify_chain()
    store.save(tmp_path / "snapshot")

    child, moves = store.spawn_child(
        "parent", child_id="retry-child", matrices=(Matrix("projection", 4, 3),),
        init_seed=17, step=2, apply_ld7=True,
    )
    assert child.item_id == "retry-child"
    assert tuple(event.item_id for event in moves) == ("a-stale", "parent")
    store.verify_chain()


def test_transitive_revoke_reaches_descendants_without_direct_roots_and_stays_monotone(tmp_path):
    original = _store(tmp_path, k_res=10)
    original.add_item(_item("parent", root=ROOT_A), step=0, apply_ld7=False)
    original.consolidate("parent", SleepIndex(1), SleepIndex(1), step=1)
    original.spawn_child(
        "parent", child_id="child", matrices=(Matrix("projection", 4, 3),), init_seed=4,
        step=2, apply_ld7=False,
    )
    original.consolidate("child", SleepIndex(2), SleepIndex(2), step=2)
    original.spawn_child(
        "child", child_id="grandchild", matrices=(Matrix("projection", 4, 3),), init_seed=5,
        step=3, apply_ld7=False,
    )

    metas = {meta.item_id: meta for meta in original.metas()}
    child = _rebuild_item(metas["child"], original.load_branch_copy("child"), ())
    grandchild = _rebuild_item(metas["grandchild"], original.load_branch_copy("grandchild"), ())
    replacements = {
        "child": (metas["child"].content_sha256, child.content_sha256),
        "grandchild": (metas["grandchild"].content_sha256, grandchild.content_sha256),
    }
    chain = _rehash_chain(original.chain, replacements)
    items = (SchemaItem.from_meta(metas["parent"], original.load_branch_copy("parent")), child, grandchild)
    loaded = SchemaStore._from_validated(
        tmp_path / "validated-archive",
        original.policy,
        items=items,
        current_step=original.current_step,
        current_sleep_index=original.current_sleep_index,
        revoked_roots=original.revoked_roots,
        chain=chain,
    )
    verify_chain(chain, {item.item_id: item.meta for item in items}, frozenset())
    assert child.lineage.source_root_ids == grandchild.lineage.source_root_ids == ()

    before_bytes = loaded.total_payload_bytes
    revoked, moves = loaded.revoke_source(ROOT_A, step=4)
    assert revoked == ("child", "grandchild", "parent")
    assert tuple(event.item_id for event in moves) == revoked
    assert loaded.total_payload_bytes == before_bytes
    assert loaded.item_count == 3
    assert loaded.layer_counts() == {"resident": 0, "lowered": 0, "archived": 3}
    assert loaded.store_bytes_by_layer() == {"resident": 0, "lowered": 0, "archived": before_bytes}
    assert loaded.get_meta("parent").lineage.replaced_by == "child"
    assert loaded.get_meta("child").lineage.replaced_by == "grandchild"
    assert all(loaded.get_meta(item_id).lineage.revoked for item_id in revoked)
    loaded.verify_chain()
    chain = loaded.chain
    with pytest.raises(FormatError):
        loaded.revoke_source(ROOT_A, step=3)
    assert loaded.chain == chain
    assert loaded.revoke_source(ROOT_A, step=5) == ((), ())
    assert loaded.current_step == 4
    assert loaded.get_meta("parent").lineage.replaced_by == "child"


def test_child_only_root_revocation_does_not_revive_its_replaced_parent(tmp_path):
    store = _store(tmp_path, k_res=10)
    store.add_item(_item("parent", root=ROOT_A), step=0, apply_ld7=False)
    store.consolidate("parent", SleepIndex(1), SleepIndex(1), step=1)
    blank = init_branch(BranchSpec(), (Matrix("projection", 4, 3),), 90)
    first = FirstWriteSpec(
        new_branch=blank, piece_key=(1.0, 0.0), residual_surprise=0.5,
        piece_names=("Cedar",), source_root_id=ROOT_C,
    )
    store.spawn_child(
        "parent", child_id="child", matrices=(Matrix("projection", 4, 3),), init_seed=90,
        step=2, first_write=first, apply_ld7=False,
    )
    parent_before = store.get_meta("parent")
    child_before = store.get_meta("child")
    assert parent_before.lineage.replaced_by == "child"
    revoked, _moves = store.revoke_source(ROOT_C, step=3)
    assert revoked == ("child",)
    assert store.get_meta("parent").lineage == parent_before.lineage
    assert not store.get_meta("parent").lineage.revoked
    assert store.get_meta("child").lineage.revoked
    assert store.get_meta("child").content_sha256 == child_before.content_sha256
    assert store.search_candidates((1.0, 0.0)) == ()
    store.verify_chain()


def test_direct_revoke_moves_all_layers_and_unknown_roots_are_recorded_once(tmp_path):
    store = _store(tmp_path, k_res=10)
    items = (
        _item("a-resident", root=ROOT_A, layer="resident"),
        _item("b-lowered", root=ROOT_A, layer="lowered", value=2.0),
        _item("c-archived", root=ROOT_A, layer="archived", value=3.0),
    )
    for item in items:
        store.add_item(item, step=0, apply_ld7=False)
    bytes_before = store.total_payload_bytes
    revoked, moves = store.revoke_source(ROOT_A, step=1)
    assert revoked == ("a-resident", "b-lowered", "c-archived")
    assert tuple((event.item_id, event.source, event.target) for event in moves) == (
        ("a-resident", "resident", "archived"), ("b-lowered", "lowered", "archived")
    )
    assert store.layer_counts() == {"resident": 0, "lowered": 0, "archived": 3}
    assert store.total_payload_bytes == bytes_before
    assert store.revoke_source(ROOT_A, step=2) == ((), ())
    before = store.chain
    assert store.revoke_source(ROOT_B, step=2) == ((), ())
    unknown_revoked = store.chain
    assert len(unknown_revoked) == len(before) + 1
    assert store.revoke_source(ROOT_B, step=3) == ((), ())
    assert store.chain[-1].event == "revoke_root" and store.chain == unknown_revoked
    assert store.revoke_source(ROOT_B, step=4) == ((), ())
    assert store.chain == unknown_revoked
    with pytest.raises(FormatError):
        store.add_item(_item("reuse", root=ROOT_A), step=5, apply_ld7=False)
    store.add_item(_item("control", root=ROOT_CONTROL), step=5, apply_ld7=False)
    before_control = store.get_meta("control")
    with pytest.raises(FormatError):
        store.commit_update(
            "control", new_branch=_branch(2.0), piece_key=(0.0, 1.0), residual_surprise=1.0,
            piece_names=("Cedar",), source_root_id=ROOT_B, step=6, apply_ld7=False,
        )
    assert store.get_meta("control") == before_control
    store.consolidate("control", SleepIndex(1), SleepIndex(1), step=5)
    chain = store.chain
    with pytest.raises(FormatError):
        store.spawn_child(
            "control", child_id="blocked-child", matrices=(Matrix("projection", 4, 3),),
            init_seed=1, step=6,
            first_write=FirstWriteSpec(_branch(), (1.0, 0.0), 1.0, ("Birch",), ROOT_B),
        )
    assert not store.has_item("blocked-child")
    assert store.get_meta("control").lineage.replaced_by is None and store.chain == chain
    store.verify_chain()
    mapping = {meta.item_id: meta for meta in store.metas()}
    with pytest.raises(FormatError):
        verify_chain(store.chain, mapping, frozenset())
    with pytest.raises(FormatError):
        verify_chain(store.chain, mapping, frozenset((ROOT_A, ROOT_B, "f" * 64)))


def test_revoke_preflight_and_meter_failures_restore_every_store_surface(tmp_path):
    store = _store(tmp_path / "pre", k_res=10)
    store.add_item(_item("retry", root=ROOT_A), step=0, apply_ld7=False)
    collision = store.archive_dir / "retry.v1.safetensors"
    collision.write_bytes(b"occupied")
    before_collision = _lifecycle_snapshot(store)
    with pytest.raises(FormatError):
        store.revoke_source(ROOT_A, step=1)
    _assert_lifecycle_snapshot(store, before_collision)
    store.verify_chain()
    collision.unlink()
    revoked, moves = store.revoke_source(ROOT_A, step=2)
    assert revoked == ("retry",) and len(moves) == 1
    assert store.revoke_source(ROOT_A, step=3) == ((), ())
    store.verify_chain()

    charged = _store(tmp_path / "meter", k_res=10)
    charged.add_item(_item("charged", root=ROOT_B), step=0, apply_ld7=False)
    injected_error = ContractError(BUDGET_EXCEEDED, "limit")

    class _FailingMeter:
        def store_move(self, **_fields):
            raise injected_error

    before_meter = _lifecycle_snapshot(charged)
    with pytest.raises(ContractError) as budget:
        charged.revoke_source(ROOT_B, step=1, meter=_FailingMeter())
    assert budget.value is injected_error
    _assert_lifecycle_snapshot(charged, before_meter)
    charged.verify_chain()
    revoked, moves = charged.revoke_source(ROOT_B, step=2)
    assert revoked == ("charged",) and len(moves) == 1
    assert charged.revoke_source(ROOT_B, step=3) == ((), ())
    charged.verify_chain()


@pytest.mark.parametrize("failure_kind", ("collision", "meter"))
def test_revoke_failure_preserves_direct_descendant_and_control_items(tmp_path, failure_kind):
    model = _tiny_model()
    with attach(model, init_seed=21) as attachment:
        store = _revoke_fixture(tmp_path, attachment)
        collision = None
        meter_calls: list[object] = []
        injected_error = ContractError(BUDGET_EXCEEDED, "limit")

        class _CountingMeter:
            def store_move(self, **fields):
                meter_calls.append(fields)
                if failure_kind == "meter":
                    raise injected_error

        meter = _CountingMeter()
        if failure_kind == "collision":
            collision = store.archive_dir / "b-descendant.v1.safetensors"
            collision.write_bytes(b"occupied")
        before = _lifecycle_snapshot(store)
        expected_error = FormatError if failure_kind == "collision" else ContractError
        with pytest.raises(expected_error) as failure:
            store.revoke_source(ROOT_A, step=3, meter=meter)
        if failure_kind == "collision":
            assert meter_calls == []
        else:
            assert failure.value is injected_error
            assert len(meter_calls) == 1
        _assert_lifecycle_snapshot(store, before)
        store.verify_chain()

        store.save(tmp_path / "snapshot")
        restored = SchemaStore.load(
            tmp_path / "snapshot", archive_dir=tmp_path / "restored-archive"
        )
        restored.verify_chain()
        assert restored.metas() == store.metas()

        if collision is not None:
            collision.unlink()
        state = store.load_branch_copy("z-direct")
        committed, _moves = store.commit_update(
            "z-direct", new_branch=_changed_branch(state), piece_key=(0.0, 1.0),
            residual_surprise=1.0, piece_names=("Cedar",),
            source_root_id=ROOT_B, step=4, apply_ld7=False,
        )
        assert committed.version == 2
        with store.mount_to_slot(attachment, "z-direct"):
            assert full_logits(model, (2, 8, 13, 4)).shape[-1] == 19
        store.verify_chain()


def test_revoke_rolls_back_prior_archives_after_a_later_move_fails(tmp_path):
    model = _tiny_model()
    with attach(model, init_seed=23) as attachment:
        store = _revoke_fixture(tmp_path, attachment)
        before = _lifecycle_snapshot(store)
        import fcl.model.store.tiers as tiers_module

        original_replace = tiers_module.os.replace
        injected_error = OSError("injected archive write failure")
        calls = 0

        def _fail_second_publish(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise injected_error
            return original_replace(*args, **kwargs)

        with patch("fcl.model.store.tiers.os.replace", side_effect=_fail_second_publish):
            with pytest.raises(OSError) as failure:
                store.revoke_source(ROOT_A, step=3)
        assert calls == 2
        assert failure.value is injected_error
        _assert_lifecycle_snapshot(store, before)
        store.verify_chain()
        state = store.load_branch_copy("z-direct")
        committed, _moves = store.commit_update(
            "z-direct", new_branch=_changed_branch(state), piece_key=(0.0, 1.0),
            residual_surprise=1.0, piece_names=("Cedar",),
            source_root_id=ROOT_B, step=4, apply_ld7=False,
        )
        assert committed.version == 2
        with store.mount_to_slot(attachment, "z-direct"):
            assert full_logits(model, (2, 8, 13, 4)).shape[-1] == 19


def test_chain_detects_middle_swap_tail_and_unlogged_mark_changes(tmp_path):
    store = _store(tmp_path, k_res=10)
    store.add_item(_item("first", root=ROOT_A), step=0, apply_ld7=False)
    store.add_item(_item("second", root=ROOT_B, value=2.0), step=0, apply_ld7=False)
    store.record_assimilation_use("first", step=1)
    original = store.chain
    with pytest.raises(FormatError):
        verify_chain(original[:1] + original[2:], {meta.item_id: meta for meta in store.metas()}, frozenset())
    with pytest.raises(FormatError):
        verify_chain((original[1], original[0], original[2]), {meta.item_id: meta for meta in store.metas()}, frozenset())
    with pytest.raises(FormatError):
        verify_chain(original[:-1], {meta.item_id: meta for meta in store.metas()}, frozenset())

    live = {meta.item_id: meta for meta in store.metas()}
    before = live["first"]
    edits = (
        before.with_marks(consolidated_at=SleepIndex(1)),
        before.with_marks(replaced_by="successor"),
        before.with_marks(revoked=True),
    )
    for edited in edits:
        copied = dict(live)
        copied["first"] = edited
        with pytest.raises(FormatError):
            verify_chain(original, copied, frozenset())

    store.consolidate("second", SleepIndex(1), SleepIndex(1), step=2)
    with pytest.raises(FormatError):
        verify_chain(
            original, {meta.item_id: meta for meta in store.metas()}, store.revoked_roots,
        )

    store.revoke_source(ROOT_A, step=3)
    live = {meta.item_id: meta for meta in store.metas()}
    live["first"] = live["first"].with_layer("resident")
    with pytest.raises(FormatError):
        verify_chain(store.chain[:-1], live, store.revoked_roots)


def test_live_chain_rejects_trimmed_use_and_rehashed_commit_root(tmp_path):
    used = _store(tmp_path / "used", k_res=10)
    used.add_item(_item("item", root=ROOT_A), step=0, apply_ld7=False)
    used.record_assimilation_use("item", step=0)
    used._chain = used.chain[:-1]
    with pytest.raises(FormatError):
        used.verify_chain()

    committed = _store(tmp_path / "committed", k_res=10)
    committed.add_item(_item("item", root=ROOT_A), step=0, apply_ld7=False)
    committed.commit_update(
        "item", new_branch=_changed_branch(committed.load_branch_copy("item")),
        piece_key=(0.0, 1.0), residual_surprise=1.0, piece_names=("Birch",),
        source_root_id=ROOT_B, step=1, apply_ld7=False,
    )
    entry = replace(committed.chain[-1], root_id=ROOT_C, entry_sha256=GENESIS_SHA256)
    forged = replace(entry, entry_sha256=canon.hash_obj(entry.hash_payload()))
    committed._chain = committed.chain[:-1] + (forged,)
    with pytest.raises(FormatError):
        committed.verify_chain()


def test_matching_is_stable_across_physical_archive_directories_and_checks_all_dimensions(tmp_path):
    first = _store(tmp_path / "first", k_res=10)
    second = _store(tmp_path / "second", k_res=10)
    entries = (
        _item("resident", key=(1.0, 0.0), layer="resident"),
        _item("lowered", key=(0.8, 0.6), layer="lowered"),
        _item("archived", key=(-1.0, 0.0), layer="archived"),
    )
    for item in entries:
        first.add_item(item, step=0, apply_ld7=False)
        second.add_item(item, step=0, apply_ld7=False)
    assert first.chain == second.chain
    expected = first.search_candidates((1.00005, 0.0), top_k=3)
    assert second.search_candidates((1.00005, 0.0), top_k=3) == expected
    assert expected[0][0] == "resident"
    assert tuple(item_id for item_id, _fit in expected) == ("resident", "lowered", "archived")
    for store in (first, second):
        store.move_layer("resident", "archived", step=1)
    assert first.chain == second.chain

    mixed = _store(tmp_path / "mixed", k_res=10)
    mixed.add_item(_item("small-dim"), step=0, apply_ld7=False)
    before_mixed_add = _lifecycle_snapshot(mixed)
    with pytest.raises(FormatError):
        mixed.add_item(
            _item("large-dim", root=ROOT_A, key=(1.0, 0.0, 0.0), value=2.0),
            step=0, apply_ld7=False,
        )
    _assert_lifecycle_snapshot(mixed, before_mixed_add)
    mixed.add_item(_item("revoked", root=ROOT_A, key=(0.0, 1.0)), step=0, apply_ld7=False)
    mixed.revoke_source(ROOT_A, step=1)
    assert mixed.search_candidates((1.0, 0.0), top_k=1) == (("small-dim", 1.0),)
    with pytest.raises(FormatError):
        mixed.search_candidates((1.0, 0.0, 0.0), top_k=1)
    with pytest.raises(FormatError):
        first.search_candidates((1.0, 0.0), top_k=True)
    assert not hasattr(first, "tiers")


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
    def __init__(self, *, hidden_size=32, intermediate_size=96, num_layers=2):
        super().__init__()
        self.config = SimpleNamespace(
            hidden_size=hidden_size, intermediate_size=intermediate_size,
            num_hidden_layers=num_layers,
        )
        self.embedding = nn.Embedding(19, hidden_size)
        self.layers = nn.ModuleList(
            _TinyBlock(hidden_size, intermediate_size) for _ in range(num_layers)
        )
        self.readout = nn.Linear(hidden_size, 19, bias=False)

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


def _tiny_model(*, hidden_size=32, intermediate_size=96, num_layers=2) -> _TinyModel:
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(43)
        return _TinyModel(
            hidden_size=hidden_size, intermediate_size=intermediate_size, num_layers=num_layers
        ).cpu().eval()


@pytest.mark.parametrize("num_layers", (1, 2))
@pytest.mark.parametrize("operation", ("commit", "spawn"))
@pytest.mark.parametrize(
    "layout_change", ("shrunk_b", "same_bytes_different_shape", "renamed_path")
)
def test_update_paths_preserve_actual_cpu_projection_layouts(
    tmp_path, num_layers, operation, layout_change
):
    model = _tiny_model(num_layers=num_layers)
    with attach(model, init_seed=37) as attachment:
        store = _store(tmp_path, k_res=10)
        item_id = "parent" if operation == "spawn" else "item"
        store.add_item(_attachment_item(item_id, ROOT_A, attachment), step=0, apply_ld7=False)
        if operation == "spawn":
            store.consolidate(item_id, SleepIndex(1), SleepIndex(1), step=1)
        original = store.load_branch_copy(item_id)
        path = next(iter(original))
        a, b = original[path]
        if layout_change == "shrunk_b":
            candidate = dict(original)
            candidate[path] = (a.clone(), b[:-1].contiguous())
        elif layout_change == "same_bytes_different_shape":
            candidate = dict(original)
            candidate[path] = (
                torch.cat((a.clone(), torch.zeros(RANK, 1)), dim=1).contiguous(),
                b[:-1].contiguous(),
            )
        else:
            candidate = dict(original)
            pair = candidate.pop(path)
            candidate["layers.9.mlp.down_proj"] = pair

        before = _lifecycle_snapshot(store)
        support = _support_for(candidate)
        with pytest.raises(FormatError):
            if operation == "commit":
                store.commit_update(
                    item_id, new_branch=candidate, piece_key=(0.0, 1.0),
                    residual_surprise=1.0, piece_names=("Birch",),
                    source_root_id=ROOT_B, step=2, active_support=support,
                    apply_ld7=False,
                )
            else:
                first_write = FirstWriteSpec(
                    new_branch=candidate, piece_key=(0.0, 1.0),
                    residual_surprise=1.0, piece_names=("Birch",),
                    source_root_id=ROOT_B, active_support=support,
                )
                candidate_matrices = tuple(
                    Matrix(name, a.shape[1], b.shape[0])
                    for name, (a, b) in candidate.items()
                )
                store.spawn_child(
                    item_id, child_id="child", matrices=candidate_matrices,
                    init_seed=37, step=2, first_write=first_write, apply_ld7=False,
                )
        _assert_lifecycle_snapshot(store, before)
        store.verify_chain()

        if operation == "commit":
            mount_id = item_id
        else:
            valid_first_write = FirstWriteSpec(
                new_branch=original, piece_key=(0.0, 1.0), residual_surprise=1.0,
                piece_names=("Birch",), source_root_id=ROOT_B,
                active_support=_support_for(original),
            )
            retried, _moves = store.spawn_child(
                item_id, child_id="child", matrices=attachment.matrices,
                init_seed=37, step=2, first_write=valid_first_write, apply_ld7=False,
            )
            assert retried.item_id == "child"
            mount_id = "child"
        with store.mount_to_slot(attachment, mount_id):
            assert full_logits(model, (2, 8, 13, 4)).shape[-1] == 19
        store.verify_chain()


def _base_snapshot(model: nn.Module):
    return {name: tensor.detach().clone() for name, tensor in (dict(model.named_parameters()) | dict(model.named_buffers())).items()}


def _assert_base_unchanged(model: nn.Module, before) -> None:
    now = dict(model.named_parameters()) | dict(model.named_buffers())
    assert now.keys() == before.keys()
    for name, tensor in now.items():
        assert bit_differences(tensor, before[name]) == 0


def test_cpu_write_commit_child_mount_question_probe_and_control_revocation(tmp_path):
    model = _tiny_model()
    base = _base_snapshot(model)
    question, probe, piece = (2, 8, 13, 4), (1, 3, 5, 8), (1, 2, 3, 5, 8)
    store = _store(tmp_path, k_res=8, archive_after_idle=100)
    with attach(model, init_seed=19) as attachment:
        assert all(matrix.in_dim == 96 for matrix in attachment.matrices)
        key, support = extract_signature(model, piece, ref_mean=(0.1,) * 32, attachment=attachment)
        with attachment.bypassed():
            base_question = full_logits(model, question)
            base_probe = full_logits(model, probe)
        add_branch, add_record = write_steps(model, attachment, attachment.state, piece, k=2, eta=0.2)
        assert not add_record.diverged and len(add_record.clip_ratios) >= 1
        with attachment.using(add_branch):
            add_question = full_logits(model, question)
        assert bit_differences(add_question, base_question) > 0
        parent, moves = store.add_item(
            SchemaItem(
                item_id="parent", version=1, layer="resident", key=key,
                active_support=support, name_counts=(("Cedar", 1),), stats=SchemaStats(),
                lineage=SchemaLineage(source_root_ids=(ROOT_A,)), branch=add_branch,
            ),
            step=0,
            apply_ld7=False,
        )
        assert moves == () and parent.version == 1
        control = SchemaItem(
            item_id="control", version=1, layer="resident", key=-key,
            active_support=support, name_counts=(("Cedar", 1),), stats=SchemaStats(),
            lineage=SchemaLineage(source_root_ids=(ROOT_CONTROL,)), branch=add_branch,
        )
        store.add_item(control, step=0, apply_ld7=False)
        control_meta = store.get_meta("control")
        control_bits = store.load_branch_copy("control")
        with store.mount_to_slot(attachment, "control"):
            control_question_before = full_logits(model, question)
        assert bit_differences(control_question_before, add_question) == 0

        committed_branch, commit_record = write_steps(model, attachment, add_branch, piece, k=2, eta=0.2)
        assert not commit_record.diverged and len(commit_record.clip_ratios) >= 1
        committed, moves = store.commit_update(
            "parent", new_branch=committed_branch, piece_key=key, residual_surprise=1.25,
            piece_names=("Cedar", "Cedar"), source_root_id=ROOT_B, step=1, apply_ld7=False,
        )
        assert moves == () and committed.version == 2 and committed.stats.use_count == 1
        committed_parent_bits = store.load_branch_copy("parent")
        _assert_state_bits(committed_parent_bits, committed_branch)
        with attachment.using(committed_branch):
            parent_preconsolidation_question = full_logits(model, question)
        query_before = (store.get_meta("parent").stats, store.chain)
        assert store.search_candidates(key, top_k=1)[0][0] == "parent"
        with store.mount_to_slot(attachment, "parent") as load:
            assert load.item_id == "parent"
            assert bit_differences(full_logits(model, question), base_question) > 0
            assert bit_differences(full_logits(model, probe), base_probe) > 0
            extract_signature(model, probe, ref_mean=(0.1,) * 32, attachment=attachment)
            assert (store.get_meta("parent").stats, store.chain) == query_before
        assert (store.get_meta("parent").stats, store.chain) == query_before

        store.consolidate("parent", SleepIndex(1), SleepIndex(1), step=2)
        seed = 71
        blank = init_branch(BranchSpec(), attachment.matrices, seed)
        child_branch, child_record = write_steps(model, attachment, blank, piece, k=2, eta=0.2)
        assert not child_record.diverged and len(child_record.clip_ratios) >= 1
        with attachment.using(child_branch):
            child_question = full_logits(model, question)
        assert bit_differences(child_question, base_question) > 0
        assert bit_differences(child_question, parent_preconsolidation_question) > 0
        first = FirstWriteSpec(
            new_branch=child_branch, piece_key=key, residual_surprise=0.75,
            piece_names=("Birch", "Birch"), source_root_id=ROOT_C, active_support=support,
        )
        child, moves = store.spawn_child(
            "parent", child_id="child", matrices=attachment.matrices, init_seed=seed,
            step=3, first_write=first, apply_ld7=False,
        )
        assert moves == () and child.version == 1 and child.lineage.parent_item_id == "parent"
        assert child.stats.use_count == 1 and child.name_counts == (("Birch", 2), ("Cedar", 3))
        assert (child.stats.accepted_count, child.stats.surprise_mean, child.stats.surprise_m2) == (2, 1.0, 0.125)
        with store.mount_to_slot(attachment, "child"):
            assert bit_differences(full_logits(model, question), child_question) == 0
        assert store.get_meta("parent").lineage.replaced_by == "child"
        _assert_state_bits(store.load_branch_copy("child"), child_branch)
        _assert_state_bits(store.load_branch_copy("parent"), committed_parent_bits)
        _assert_base_unchanged(model, base)

        revoked, events = store.revoke_source(ROOT_A, step=4)
        assert revoked == ("child", "parent")
        assert tuple(event.item_id for event in events) == revoked
        assert store.get_meta("parent").lineage.replaced_by == "child"
        assert store.get_meta("control") == control_meta
        _assert_state_bits(store.load_branch_copy("control"), control_bits)
        assert store.get_meta("control").lineage.revoked is False
        with store.mount_to_slot(attachment, "control"):
            control_question_after = full_logits(model, question)
        archived_parent_path = store.archive_dir / store.archived_relpath("parent")
        archived_parent_bits = deserialize_branch_bytes(
            archived_parent_path.read_bytes(), expected_meta=store.get_meta("parent")
        )
        parent_zero_bit_diffs = sum(
            bit_differences(a, b)
            for path in committed_parent_bits
            for a, b in zip(committed_parent_bits[path], archived_parent_bits[path], strict=True)
        )
        control_zero_bit_diffs = sum(
            bit_differences(a, b)
            for path in control_bits
            for a, b in zip(control_bits[path], store.load_branch_copy("control")[path], strict=True)
        )
        control_logit_diffs = bit_differences(control_question_before, control_question_after)
        assert parent_zero_bit_diffs == control_zero_bit_diffs == control_logit_diffs == 0
        _assert_base_unchanged(model, base)
        print(
            "write metrics: "
            f"add_steps={len(add_record.clip_ratios)} commit_steps={len(commit_record.clip_ratios)} "
            f"child_steps={len(child_record.clip_ratios)} "
            f"logit_diffs=(add:{bit_differences(add_question, base_question)}, "
            f"parent:{bit_differences(parent_preconsolidation_question, base_question)}, "
            f"child:{bit_differences(child_question, base_question)}, "
            f"child_parent:{bit_differences(child_question, parent_preconsolidation_question)}) "
            f"parent_zero_bit_diffs={parent_zero_bit_diffs} control_zero_bit_diffs={control_zero_bit_diffs} "
            f"control_logit_zero_bit_diffs={control_logit_diffs}"
        )
        store.verify_chain()


def test_validated_snapshot_has_no_public_tier_handle_and_replays_live_mapping(tmp_path):
    store = _store(tmp_path)
    store.add_item(_item("snapshot", root=ROOT_A), step=0, apply_ld7=False)
    restored = SchemaStore._from_validated(
        tmp_path / "restored", store.policy,
        items=(SchemaItem.from_meta(store.get_meta("snapshot"), store.load_branch_copy("snapshot")),),
        current_step=store.current_step,
        current_sleep_index=store.current_sleep_index,
        revoked_roots=store.revoked_roots,
        chain=store.chain,
    )
    assert restored.item_ids() == ("snapshot",)
    assert not hasattr(restored, "tiers")
    assert verify_chain(restored.chain, {meta.item_id: meta for meta in restored.metas()}, restored.revoked_roots) is None
    assert restored.verify_chain() is None


def test_unbound_base_replace_rejects_live_owned_tier_without_state_change(tmp_path):
    model = _tiny_model()
    with attach(model, init_seed=37) as attachment:
        store = _store(tmp_path / "live")
        store.add_item(_attachment_item("item", ROOT_A, attachment), step=0, apply_ld7=False)
        before = _lifecycle_snapshot(store)
        replacement = SchemaItem.from_meta(
            store.get_meta("item").with_layer("lowered"), store.load_branch_copy("item")
        )

        with pytest.raises(FormatError):
            TieredStore.replace_item(store._tiers, replacement)

        _assert_lifecycle_snapshot(store, before)
        store.verify_chain()


def test_unbound_base_replace_rejects_revoked_original_without_state_change(tmp_path):
    model = _tiny_model()
    with attach(model, init_seed=41) as attachment:
        store = _store(tmp_path / "revoked")
        original = _attachment_item("item", ROOT_A, attachment)
        store.add_item(original, step=0, apply_ld7=False)
        store.revoke_source(ROOT_A, step=1)
        before = _lifecycle_snapshot(store)

        with pytest.raises(FormatError):
            TieredStore.replace_item(store._tiers, original.with_layer("archived"))

        _assert_lifecycle_snapshot(store, before)
        store.verify_chain()


def test_unbound_base_mount_rejects_live_eligible_tier_without_logit_changes(tmp_path):
    model = _tiny_model()
    with attach(model, init_seed=43) as attachment:
        store = _store(tmp_path / "live")
        store.add_item(
            _attachment_item("item", ROOT_A, attachment, branch=_changed_branch(attachment.state)),
            step=0, apply_ld7=False,
        )
        question = (2, 8, 13, 4)
        baseline_logits = full_logits(model, question).detach().clone()
        before = _lifecycle_snapshot(store)
        with store.mount_to_slot(attachment, "item"):
            assert bit_differences(full_logits(model, question), baseline_logits) > 0
        assert bit_differences(full_logits(model, question), baseline_logits) == 0

        with pytest.raises(FormatError):
            with TieredStore.mount_to_slot(store._tiers, attachment, "item"):
                assert bit_differences(full_logits(model, question), baseline_logits) == 0
                pytest.fail("unbound base mount entered the live item's attachment")

        assert bit_differences(full_logits(model, question), baseline_logits) == 0
        _assert_lifecycle_snapshot(store, before)


def test_unbound_base_mount_rejects_revoked_tier_without_logit_changes(tmp_path):
    model = _tiny_model()
    with attach(model, init_seed=47) as attachment:
        store = _store(tmp_path / "revoked")
        store.add_item(
            _attachment_item("item", ROOT_A, attachment, branch=_changed_branch(attachment.state)),
            step=0, apply_ld7=False,
        )
        question = (2, 8, 13, 4)
        baseline_logits = full_logits(model, question).detach().clone()
        with store.mount_to_slot(attachment, "item"):
            assert bit_differences(full_logits(model, question), baseline_logits) > 0
        assert bit_differences(full_logits(model, question), baseline_logits) == 0

        store.revoke_source(ROOT_A, step=1)
        before = _lifecycle_snapshot(store)

        with pytest.raises(FormatError):
            with TieredStore.mount_to_slot(store._tiers, attachment, "item"):
                pytest.fail("unbound base mount entered the revoked item's attachment")

        assert bit_differences(full_logits(model, question), baseline_logits) == 0
        _assert_lifecycle_snapshot(store, before)


@pytest.mark.parametrize("base_method", ("register_item", "update_meta", "move_layer", "apply_policy"))
def test_unbound_base_mutators_reject_owned_tier_without_state_change(tmp_path, base_method):
    model = _tiny_model()
    with attach(model, init_seed=53) as attachment:
        store = _store(tmp_path, k_res=10, archive_after_idle=1)
        store.add_item(_attachment_item("item", ROOT_A, attachment), step=0, apply_ld7=False)
        backing = store._tiers
        before = _lifecycle_snapshot(store)

        with pytest.raises(FormatError):
            if base_method == "register_item":
                TieredStore.register_item(
                    backing, _attachment_item("rogue", ROOT_B, attachment)
                )
            elif base_method == "update_meta":
                current = store.get_meta("item")
                TieredStore.update_meta(backing, "item", current.with_stats_usage(1, 1))
            elif base_method == "move_layer":
                TieredStore.move_layer(backing, "item", "lowered")
            else:
                TieredStore.apply_policy(backing, 1)

        _assert_lifecycle_snapshot(store, before)
        store.verify_chain()


def test_backing_tier_mutators_need_authority_and_revoked_copy_stays_private(tmp_path):
    model = _tiny_model()
    with attach(model, init_seed=29) as attachment:
        store = _store(tmp_path / "primary")
        item = _attachment_item("item", ROOT_A, attachment)
        backing = store._tiers
        captured_authorities = []
        original_register = backing.register_item

        def capture_authority(*args, **kwargs):
            captured_authorities.append(kwargs.get("_authority"))
            return original_register(*args, **kwargs)

        with patch.object(backing, "register_item", side_effect=capture_authority):
            store.add_item(item, step=0, apply_ld7=False)
        assert len(captured_authorities) == 1
        first_authority = captured_authorities[0]
        original = store.get_meta("item")
        replacement = SchemaItem.from_meta(original, store.load_branch_copy("item"))
        before = _lifecycle_snapshot(store)

        with pytest.raises(FormatError):
            backing.register_item(_attachment_item("rogue", ROOT_B, attachment))
        with pytest.raises(FormatError):
            backing.replace_item(replacement)
        with pytest.raises(FormatError):
            backing.update_meta("item", original.with_marks(consolidated_at=SleepIndex(1)))
        with pytest.raises(FormatError):
            backing.move_layer("item", "lowered")
        with pytest.raises(FormatError):
            backing.apply_policy(0)
        with pytest.raises(FormatError):
            with backing.mount_to_slot(attachment, "item"):
                pytest.fail("direct backing mount bypassed store authority")
        _assert_lifecycle_snapshot(store, before)

        for exposed_value in (*vars(store).values(), *vars(backing).values()):
            with pytest.raises(FormatError):
                backing.register_item(
                    _attachment_item("attribute-probe", ROOT_B, attachment),
                    _authority=exposed_value,
                )
        _assert_lifecycle_snapshot(store, before)

        other = _store(tmp_path / "other")
        with pytest.raises(FormatError):
            other._tiers.register_item(item, _authority=first_authority)
        assert other.item_ids() == ()

        store.revoke_source(ROOT_A, step=1)
        with pytest.raises(FormatError):
            store.load_branch_copy("item")
        _assert_state_bits(store._load_branch_for_persistence("item"), item.branch())
        with patch.object(Attachment, "using", autospec=True) as using:
            with pytest.raises(FormatError):
                with store.mount_to_slot(attachment, "item"):
                    pytest.fail("revoked item mounted")
            using.assert_not_called()

        revoked = store.get_meta("item")
        store._tiers._metas["item"] = revoked.with_marks(revoked=False)
        with patch.object(Attachment, "using", autospec=True) as using:
            with pytest.raises(FormatError):
                with store.mount_to_slot(attachment, "item"):
                    pytest.fail("forged lifecycle marks mounted")
            using.assert_not_called()


def test_policy_meter_reentrant_move_does_not_revisit_archived_candidate(tmp_path):
    store = _store(tmp_path, k_res=10, archive_after_idle=1)
    for item_id, root in (("a", ROOT_A), ("b", ROOT_B), ("c", ROOT_C)):
        store.add_item(_item(item_id, root=root), step=0, apply_ld7=False)

    callback_count = 0

    class _MovingMeter:
        def store_move(self, **_fields):
            nonlocal callback_count
            callback_count += 1
            if callback_count == 1:
                store.move_layer("b", "archived", step=1)

    moved = store.apply_policy(1, meter=_MovingMeter())

    assert callback_count == 2
    assert tuple(event.item_id for event in moved) == ("a", "c")
    assert {meta.item_id: meta.layer for meta in store.metas()} == {
        "a": "archived", "b": "archived", "c": "archived",
    }
    store.verify_chain()
    save_store(store, tmp_path / "snapshot")
    restored = load_store(
        tmp_path / "snapshot", archive_dir=tmp_path / "restored-archive"
    )
    assert {meta.item_id: meta.layer for meta in restored.metas()} == {
        "a": "archived", "b": "archived", "c": "archived",
    }
    restored.verify_chain()
    assert restored.apply_policy(1) == ()
    restored.verify_chain()
    assert store.apply_policy(1) == ()
    store.verify_chain()


def test_policy_meter_reentrant_use_keeps_used_candidate_resident(tmp_path):
    store = _store(tmp_path, k_res=10, archive_after_idle=1)
    store.add_item(_item("a", root=ROOT_A), step=0, apply_ld7=False)
    store.add_item(_item("b", root=ROOT_B), step=0, apply_ld7=False)
    store.add_item(_item("c", root=ROOT_C), step=0, apply_ld7=False)

    callback_count = 0

    class _UsingMeter:
        def store_move(self, **_fields):
            nonlocal callback_count
            callback_count += 1
            if callback_count == 1:
                store.record_assimilation_use("b", step=1)

    moved = store.apply_policy(1, meter=_UsingMeter())

    assert callback_count == 2
    assert tuple(event.item_id for event in moved) == ("a", "c")
    assert store.get_meta("a").layer == "archived"
    assert store.get_meta("b").layer == "resident"
    assert store.get_meta("c").layer == "archived"
    assert store.get_meta("b").stats.use_count == 1
    assert store.get_meta("b").stats.last_used_step == 1
    store.verify_chain()


def test_policy_meter_reentrant_later_step_is_preserved(tmp_path):
    store = _store(tmp_path, k_res=10, archive_after_idle=1)
    store.add_item(_item("a", root=ROOT_A), step=0, apply_ld7=False)
    store.add_item(_item("b", root=ROOT_B), step=0, apply_ld7=False)
    store.add_item(_item("c", root=ROOT_C), step=0, apply_ld7=False)

    callback_count = 0

    class _AdvancingMeter:
        def store_move(self, **_fields):
            nonlocal callback_count
            callback_count += 1
            if callback_count == 1:
                store.record_assimilation_use("b", step=2)

    moved = store.apply_policy(1, meter=_AdvancingMeter())

    assert callback_count == 2
    assert tuple(event.item_id for event in moved) == ("a", "c")
    assert store.current_step == 2
    assert store.get_meta("a").layer == "archived"
    assert store.get_meta("b").layer == "resident"
    assert store.get_meta("c").layer == "archived"
    assert store.get_meta("b").stats.last_used_step == 2
    move_entries = tuple(entry for entry in store.chain if entry.event == "move")
    assert tuple((entry.item_id, entry.step) for entry in move_entries) == (("a", 1), ("c", 2))
    assert store.chain[-1].event == "move" and store.chain[-1].step == 2
    store.verify_chain()


def _reentrant_revoke_store(tmp_path: Path) -> SchemaStore:
    store = _store(tmp_path, k_res=10, archive_after_idle=100)
    store.add_item(_item("a", root=ROOT_A), step=0, apply_ld7=False)
    store.add_item(_item("b", root=ROOT_A, value=2.0), step=0, apply_ld7=False)
    store.add_item(_item("z", root=ROOT_CONTROL, key=(0.0, 1.0)), step=0, apply_ld7=False)
    return store


def _assert_revoke_callback_state(store: SchemaStore) -> None:
    assert store.revoked_roots == frozenset((ROOT_A,))
    assert store.current_step == 1
    assert all(
        store.get_meta(item_id).lineage.revoked
        and store.get_meta(item_id).layer == "archived"
        for item_id in ("a", "b")
    )
    candidate_ids = {item_id for item_id, _fit in store.search_candidates((1.0, 0.0), top_k=3)}
    assert candidate_ids == {"z"}
    store.verify_chain()


def test_revoke_meter_sees_published_revocation_and_allows_reentrant_use(tmp_path):
    store = _reentrant_revoke_store(tmp_path)
    callback_count = 0

    class _UsingMeter:
        def store_move(self, **_fields):
            nonlocal callback_count
            callback_count += 1
            _assert_revoke_callback_state(store)
            if callback_count == 1:
                used = store.record_assimilation_use("z", step=1)
                assert used.stats.use_count == 1
                store.verify_chain()

    revoked, moves = store.revoke_source(ROOT_A, step=1, meter=_UsingMeter())

    assert revoked == ("a", "b")
    assert tuple(event.item_id for event in moves) == ("a", "b")
    assert callback_count == 2
    assert store.get_meta("z").stats.use_count == 1
    assert store.get_meta("z").stats.last_used_step == 1
    store.verify_chain()


@pytest.mark.parametrize("failure_at", (1, 2), ids=("first_move", "second_move"))
def test_revoke_meter_reentrant_use_is_rolled_back_on_budget_failure(tmp_path, failure_at):
    store = _reentrant_revoke_store(tmp_path)
    before = _lifecycle_snapshot(store)
    injected_error = ContractError(BUDGET_EXCEEDED, "revoke budget reached")
    callback_count = 0

    class _FailingMeter:
        def store_move(self, **_fields):
            nonlocal callback_count
            callback_count += 1
            _assert_revoke_callback_state(store)
            if callback_count == 1:
                used = store.record_assimilation_use("z", step=1)
                assert used.stats.use_count == 1
            store.verify_chain()
            if callback_count == failure_at:
                raise injected_error

    with pytest.raises(ContractError) as failure:
        store.revoke_source(ROOT_A, step=1, meter=_FailingMeter())

    assert failure.value is injected_error
    assert callback_count == failure_at
    _assert_lifecycle_snapshot(store, before)
    store.verify_chain()
    assert store.current_step == 0
    assert store.revoked_roots == frozenset()
    assert store.get_meta("z").stats.use_count == 0

    revoked, moves = store.revoke_source(ROOT_A, step=1)
    assert revoked == ("a", "b")
    assert tuple(event.item_id for event in moves) == ("a", "b")
    assert store.get_meta("z").stats.use_count == 0
    store.verify_chain()


@pytest.mark.parametrize(
    ("store_kind", "entrypoint"),
    (
        ("regular", "install_bound"),
        ("loaded", "install_bound"),
        ("regular", "install_unbound"),
        ("loaded", "install_unbound"),
        ("regular", "tier_init_bound"),
        ("loaded", "tier_init_bound"),
        ("regular", "tier_init_unbound"),
        ("loaded", "tier_init_unbound"),
        ("regular", "store_init"),
        ("loaded", "store_init"),
    ),
    ids=(
        "regular-install_bound",
        "loaded-install_bound",
        "regular-install_unbound",
        "loaded-install_unbound",
        "regular-tier_init_bound",
        "loaded-tier_init_bound",
        "regular-tier_init_unbound",
        "loaded-tier_init_unbound",
        "regular-store_init",
        "loaded-store_init",
    ),
)
def test_owned_store_initializers_and_install_reject_direct_calls(
    tmp_path, store_kind, entrypoint
):
    original = _store(tmp_path / "original", k_res=10)
    original.add_item(_item("item", root=ROOT_A), step=0, apply_ld7=False)
    if store_kind == "loaded":
        save_store(original, tmp_path / "snapshot")
        store = load_store(
            tmp_path / "snapshot", archive_dir=tmp_path / "loaded-archive"
        )
    else:
        store = original

    before = _lifecycle_snapshot(store)
    meta = store.get_meta("item")
    altered = replace(meta, stats=replace(meta.stats, use_count=1, last_used_step=0))
    branch = store.load_branch_copy("item")
    replacement_dir = tmp_path / f"replacement-{store_kind}-{entrypoint}"

    if entrypoint == "install_bound":
        operation = lambda: store._tiers._install(altered, branch, meta)
    elif entrypoint == "install_unbound":
        operation = lambda: TieredStore._install(store._tiers, altered, branch, meta)
    elif entrypoint == "tier_init_bound":
        operation = lambda: store._tiers.__init__(replacement_dir, store.policy)
    elif entrypoint == "tier_init_unbound":
        operation = lambda: TieredStore.__init__(store._tiers, replacement_dir, store.policy)
    else:
        operation = lambda: store.__init__(replacement_dir, store.policy)

    with pytest.raises(FormatError) as failure:
        operation()

    assert failure.value.code == BAD_REQUEST
    assert not replacement_dir.exists()
    _assert_lifecycle_snapshot(store, before)
    store.verify_chain()

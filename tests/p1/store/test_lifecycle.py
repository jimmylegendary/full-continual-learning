"""Lifecycle, atomic child publication, and replayable chain checks."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
import torch
from torch import nn

from fcl.contracts import canon
from fcl.contracts.errors import BUDGET_EXCEEDED, CLOCK_MISMATCH, ContractError, FormatError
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
    TieredStore,
    extract_signature,
    verify_chain,
)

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
        active_support={path: (0,) for path in state},
        name_counts=(("Cedar", 2),),
        stats=SchemaStats(last_used_step=last_used_step),
        lineage=history,
        branch=state,
    )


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
        candidate = replace(entry, **changes)
        digest = canon.hash_obj(candidate.hash_payload())
        candidate = replace(candidate, entry_sha256=digest)
        rebuilt.append(candidate)
        previous = digest
    return tuple(rebuilt)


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
                active_support={"projection": (1,)}, apply_ld7=True, meter=meter,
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
        active_support={"projection": (1,)}, apply_ld7=False,
    )
    assert moves == ()
    assert (updated.version, updated.lineage.prior_versions, updated.name_counts) == (2, (1,), (("Birch", 1), ("Cedar", 4)))
    assert updated.active_support == (("projection", (1,)),)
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


def test_revoke_rolls_back_pre_move_failures_and_keeps_committed_meter_failures(tmp_path):
    store = _store(tmp_path / "pre", k_res=10)
    store.add_item(_item("retry", root=ROOT_A), step=0, apply_ld7=False)
    collision = store.archive_dir / "retry.v1.safetensors"
    collision.write_bytes(b"occupied")
    with pytest.raises(FormatError):
        store.revoke_source(ROOT_A, step=1)
    assert store.get_meta("retry").layer == "resident"
    assert not store.get_meta("retry").lineage.revoked
    assert tuple(entry.event for entry in store.chain) == ("add", "revoke_root")
    store.verify_chain()
    collision.unlink()
    revoked, moves = store.revoke_source(ROOT_A, step=2)
    assert revoked == ("retry",) and len(moves) == 1
    store.verify_chain()

    charged = _store(tmp_path / "meter", k_res=10)
    charged.add_item(_item("charged", root=ROOT_B), step=0, apply_ld7=False)

    class _FailingMeter:
        def store_move(self, **_fields):
            raise ContractError(BUDGET_EXCEEDED, "limit")

    with pytest.raises(ContractError) as budget:
        charged.revoke_source(ROOT_B, step=1, meter=_FailingMeter())
    assert budget.value.code == BUDGET_EXCEEDED
    assert charged.get_meta("charged").layer == "archived"
    assert charged.get_meta("charged").lineage.revoked
    assert tuple(entry.event for entry in charged.chain[-2:]) == ("revoke", "move")
    charged.verify_chain()
    assert charged.revoke_source(ROOT_B, step=2) == ((), ())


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
    mixed.add_item(
        _item("large-dim", root=ROOT_A, key=(1.0, 0.0, 0.0), value=2.0),
        step=0, apply_ld7=False,
    )
    mixed.revoke_source(ROOT_A, step=1)
    with pytest.raises(FormatError):
        mixed.search_candidates((1.0, 0.0), top_k=1)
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
        parent_zero_bit_diffs = sum(
            bit_differences(a, b)
            for path in committed_parent_bits
            for a, b in zip(committed_parent_bits[path], store.load_branch_copy("parent")[path], strict=True)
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

"""Lifecycle operations and a replayable schema-store transition chain."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence, Set
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, replace
from numbers import Real
from os import PathLike
from pathlib import Path
from threading import RLock
from typing import Any

import torch

from fcl.contracts import canon
from fcl.contracts.adapter import Meter
from fcl.contracts.errors import CLOCK_MISMATCH, ContractError, FormatError
from fcl.contracts.vocab import ITEM_ID_PATTERN, SHA256_PATTERN, STORE_LAYERS
from fcl.model.contracts import placement
from fcl.model.contracts.clocks import SleepIndex
from fcl.model.fast.attach import Attachment
from fcl.model.fast.branch import BranchSpec, Matrix, State, init_branch
from fcl.model.store.item import (
    SchemaItem,
    SchemaItemMeta,
    SchemaLineage,
    _check_name_counts,
    _check_text,
    _count,
    _finite_float,
    _key_tensor,
    _support,
)
from fcl.model.store.tiers import SlotLoadRecord, StoreMoveEvent, StorePolicy, TieredStore

GENESIS_SHA256 = "0" * 64
_EVENTS = frozenset(
    {"add", "commit", "move", "consolidate", "replace", "spawn_child", "revoke", "revoke_root", "use"}
)


def _marks(meta: SchemaItemMeta | None) -> tuple[int | None, str | None, bool] | None:
    if meta is None:
        return None
    consolidated = meta.lineage.consolidated_at
    return (
        None if consolidated is None else consolidated.count,
        meta.lineage.replaced_by,
        meta.lineage.revoked,
    )


def _snapshot(meta: SchemaItemMeta | None) -> tuple[int | None, str | None, str | None, tuple[int | None, str | None, bool] | None]:
    if meta is None:
        return None, None, None, None
    return meta.version, meta.content_sha256, meta.layer, _marks(meta)


@dataclass(frozen=True)
class ChainEntry:
    seq: int
    prev_sha256: str
    event: str
    item_id: str | None
    before_version: int | None
    after_version: int | None
    before_content_sha256: str | None
    after_content_sha256: str | None
    before_layer: str | None
    after_layer: str | None
    before_marks: tuple[int | None, str | None, bool] | None
    after_marks: tuple[int | None, str | None, bool] | None
    root_id: str | None
    step: int
    entry_sha256: str
    before_usage: tuple[int, int] | None = None
    after_usage: tuple[int, int] | None = None
    before_source_root_ids: tuple[str, ...] | None = None
    after_source_root_ids: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        _count("seq", self.seq, 1)
        if type(self.prev_sha256) is not str or type(self.entry_sha256) is not str:
            raise FormatError("chain hashes must be strings")
        _check_text("prev_sha256", self.prev_sha256, SHA256_PATTERN)
        _check_text("entry_sha256", self.entry_sha256, SHA256_PATTERN)
        if type(self.event) is not str or self.event not in _EVENTS:
            raise FormatError("invalid chain event")
        if self.event == "revoke_root":
            if self.item_id is not None:
                raise FormatError("revoke_root entries do not name an item")
        else:
            if type(self.item_id) is not str:
                raise FormatError("item_id must be a string")
            _check_text("item_id", self.item_id, ITEM_ID_PATTERN)
        for name, version in (("before_version", self.before_version), ("after_version", self.after_version)):
            if version is not None:
                _count(name, version, 1)
        for name, digest in (
            ("before_content_sha256", self.before_content_sha256),
            ("after_content_sha256", self.after_content_sha256),
        ):
            if digest is not None:
                if type(digest) is not str:
                    raise FormatError(f"{name} must be a string")
                _check_text(name, digest, SHA256_PATTERN)
        for name, layer in (("before_layer", self.before_layer), ("after_layer", self.after_layer)):
            if layer is not None and (type(layer) is not str or layer not in STORE_LAYERS):
                raise FormatError(f"invalid {name}")
        for name, value in (("before_marks", self.before_marks), ("after_marks", self.after_marks)):
            if value is None:
                continue
            if type(value) is not tuple or len(value) != 3:
                raise FormatError(f"invalid {name}")
            sleep_count, replaced_by, revoked = value
            if sleep_count is not None:
                _count(f"{name} consolidated count", sleep_count, 1)
            if replaced_by is not None:
                if type(replaced_by) is not str:
                    raise FormatError(f"invalid {name} replaced_by")
                _check_text(f"{name} replaced_by", replaced_by, ITEM_ID_PATTERN)
            if type(revoked) is not bool:
                raise FormatError(f"invalid {name} revoked flag")
        if self.event in {"commit", "revoke", "revoke_root"}:
            if type(self.root_id) is not str:
                raise FormatError("root_id must be a string")
            _check_text("root_id", self.root_id, SHA256_PATTERN)
        elif self.event == "spawn_child":
            if self.root_id is not None:
                if type(self.root_id) is not str:
                    raise FormatError("spawn source root_id must be a string")
                _check_text("spawn source root_id", self.root_id, SHA256_PATTERN)
        elif self.event == "add":
            if self.root_id is not None:
                raise FormatError("add entries do not carry a root_id")
        elif self.root_id is not None:
            raise FormatError("this chain event does not carry a root_id")
        _count("step", self.step)
        for name, value in (("before_usage", self.before_usage), ("after_usage", self.after_usage)):
            if value is not None:
                if type(value) is not tuple or len(value) != 2:
                    raise FormatError(f"invalid {name}")
                _count(f"{name} use_count", value[0])
                _count(f"{name} last_used_step", value[1])
        for name, roots in (
            ("before_source_root_ids", self.before_source_root_ids),
            ("after_source_root_ids", self.after_source_root_ids),
        ):
            if roots is None:
                continue
            if type(roots) is not tuple:
                raise FormatError(f"invalid {name}")
            previous_root = ""
            for root in roots:
                if type(root) is not str:
                    raise FormatError(f"invalid {name} root")
                _check_text(f"{name} root", root, SHA256_PATTERN)
                if root <= previous_root:
                    raise FormatError(f"{name} must be sorted and unique")
                previous_root = root

    def hash_payload(self) -> dict[str, Any]:
        payload = {
            "seq": self.seq,
            "prev_sha256": self.prev_sha256,
            "event": self.event,
            "item_id": self.item_id,
            "before_version": self.before_version,
            "after_version": self.after_version,
            "before_content_sha256": self.before_content_sha256,
            "after_content_sha256": self.after_content_sha256,
            "before_layer": self.before_layer,
            "after_layer": self.after_layer,
            "before_marks": self.before_marks,
            "after_marks": self.after_marks,
            "root_id": self.root_id,
            "step": self.step,
        }
        payload.update({
            "before_usage": self.before_usage,
            "after_usage": self.after_usage,
            "before_source_root_ids": self.before_source_root_ids,
            "after_source_root_ids": self.after_source_root_ids,
        })
        return payload


@dataclass(frozen=True)
class FirstWriteSpec:
    new_branch: State
    piece_key: torch.Tensor | Sequence[float]
    residual_surprise: float
    piece_names: Sequence[str] | Mapping[str, int]
    source_root_id: str
    active_support: Mapping[str, Sequence[int]] | Sequence[tuple[str, Sequence[int]]] | None = None


@dataclass
class _ReplayItem:
    version: int
    content_sha256: str
    layer: str
    marks: tuple[int | None, str | None, bool]
    use_count: int
    last_used_step: int
    source_root_ids: tuple[str, ...]
    parent_item_id: str | None = None
    parent_version: int | None = None


class _ObservedTieredStore(TieredStore):
    """TieredStore whose state-changing entry points require the store authority."""

    def __init__(
        self,
        archive_dir: str | Path,
        policy: StorePolicy,
        authorize: Callable[[object | None], bool],
    ) -> None:
        self._authorize = authorize
        super().__init__(archive_dir, policy)

    def _require_authority(self, authority: object | None) -> None:
        if not self._authorize(authority):
            raise FormatError("the schema store owns tier mutations")

    @contextmanager
    def _transaction(self, *, _authority: object | None = None) -> Iterator[None]:
        self._require_authority(_authority)
        with super()._transaction():
            yield

    def register_item(self, item: SchemaItem, *, _authority: object | None = None) -> None:
        self._require_authority(_authority)
        super().register_item(item)

    def replace_item(self, item: SchemaItem, *, _authority: object | None = None) -> None:
        self._require_authority(_authority)
        super().replace_item(item)

    def update_meta(
        self, item_id: str, new_meta: SchemaItemMeta, *, _authority: object | None = None
    ) -> None:
        self._require_authority(_authority)
        super().update_meta(item_id, new_meta)

    def move_layer(
        self,
        item_id: str,
        target_layer: str,
        *,
        meter: Meter | None = None,
        _authority: object | None = None,
    ) -> StoreMoveEvent | None:
        self._require_authority(_authority)
        return super().move_layer(item_id, target_layer, meter=meter)

    def _apply_policy(
        self,
        current_step: int,
        *,
        meter: Meter | None,
        protect_ids: Collection[str],
        move: Callable[..., StoreMoveEvent | None],
        _authority: object | None = None,
    ) -> tuple[StoreMoveEvent, ...]:
        self._require_authority(_authority)
        return super()._apply_policy(
            current_step, meter=meter, protect_ids=protect_ids, move=move
        )

    @contextmanager
    def mount_to_slot(
        self, attachment: Attachment, item_id: str, *, _authority: object | None = None
    ) -> Iterator[SlotLoadRecord]:
        self._require_authority(_authority)
        with super().mount_to_slot(attachment, item_id) as record:
            yield record


class SchemaStore:
    """Serialized lifecycle entry point over a private tiered payload store."""

    def __init__(self, archive_dir: str | Path, policy: StorePolicy) -> None:
        self._lock = RLock()
        self._current_step = 0
        self._current_sleep_index = SleepIndex(0)
        self._revoked_roots: frozenset[str] = frozenset()
        self._chain: tuple[ChainEntry, ...] = ()
        self.__tier_authority = object()
        authority = self.__tier_authority
        self._tiers = _ObservedTieredStore(
            archive_dir, policy, lambda candidate: candidate is authority
        )

    @classmethod
    def _from_validated(
        cls,
        archive_dir: str | Path,
        policy: StorePolicy,
        *,
        items: Sequence[SchemaItem],
        current_step: int,
        current_sleep_index: SleepIndex,
        revoked_roots: frozenset[str],
        chain: tuple[ChainEntry, ...],
    ) -> SchemaStore:
        """Restore checked metadata and history with independent tier payloads."""
        _count("current_step", current_step)
        if type(current_sleep_index) is not SleepIndex:
            raise FormatError("current_sleep_index must be SleepIndex")
        if type(revoked_roots) is not frozenset:
            raise FormatError("revoked_roots must be a frozenset")
        if type(chain) is not tuple or any(type(entry) is not ChainEntry for entry in chain):
            raise FormatError("chain must be a tuple of ChainEntry values")
        if not isinstance(items, Sequence) or isinstance(items, (str, bytes, bytearray)):
            raise FormatError("items must be a sequence of SchemaItem values")
        snapshot_items = tuple(items)
        metas: dict[str, SchemaItemMeta] = {}
        for item in snapshot_items:
            if type(item) is not SchemaItem or type(item.item_id) is not str or item.item_id in metas:
                raise FormatError("items must contain distinct SchemaItem values")
            if item.stats.last_used_step > current_step:
                raise FormatError("current_step precedes a recorded use")
            if item.lineage.consolidated_at is not None and item.lineage.consolidated_at.count > current_sleep_index.count:
                raise ContractError(CLOCK_MISMATCH, "consolidation mark is later than the restored sleep clock")
            metas[item.item_id] = item.meta
        verify_chain(chain, metas, revoked_roots)
        if chain and current_step < chain[-1].step:
            raise FormatError("current_step precedes the chain head")
        store = cls(archive_dir, policy)
        with store._transaction():
            for item in snapshot_items:
                store._tiers.register_item(item, _authority=store.__tier_authority)
            store._current_step = current_step
            store._current_sleep_index = current_sleep_index
            store._revoked_roots = revoked_roots
            store._chain = chain
        return store

    @property
    def policy(self) -> StorePolicy:
        return self._tiers.policy

    @property
    def archive_dir(self) -> Path:
        return self._tiers.archive_dir

    @property
    def current_step(self) -> int:
        with self._lock:
            return self._current_step

    @property
    def current_sleep_index(self) -> SleepIndex:
        with self._lock:
            return self._current_sleep_index

    @property
    def revoked_roots(self) -> frozenset[str]:
        with self._lock:
            return self._revoked_roots

    @property
    def chain(self) -> tuple[ChainEntry, ...]:
        with self._lock:
            return self._chain

    @property
    def item_count(self) -> int:
        with self._lock:
            return self._tiers.item_count

    @property
    def total_payload_bytes(self) -> int:
        with self._lock:
            return self._tiers.total_payload_bytes

    def item_ids(self) -> tuple[str, ...]:
        with self._lock:
            return self._tiers.item_ids()

    def has_item(self, item_id: str) -> bool:
        with self._lock:
            return self._tiers.has_item(item_id)

    def get_meta(self, item_id: str) -> SchemaItemMeta:
        with self._lock:
            return self._tiers.get_meta(item_id)

    def metas(self) -> tuple[SchemaItemMeta, ...]:
        with self._lock:
            return self._tiers.metas()

    def load_branch_copy(self, item_id: str) -> State:
        with self._lock:
            if type(item_id) is not str:
                raise FormatError("item_id must be an exact string")
            if self._tiers.get_meta(item_id).lineage.revoked:
                raise FormatError("revoked schema items cannot be copied through the public store API")
            return self._tiers.load_branch_copy(item_id)

    def _load_branch_for_persistence(self, item_id: str) -> State:
        """Persistence-only access to a payload, including revoked history."""
        with self._lock:
            if type(item_id) is not str:
                raise FormatError("item_id must be an exact string")
            return self._tiers.load_branch_copy(item_id)

    def store_bytes_by_layer(self) -> dict[str, int]:
        with self._lock:
            return self._tiers.store_bytes_by_layer()

    def serialized_bytes_by_layer(self) -> dict[str, int]:
        """Return live current-version payload bytes, excluding retained archived history."""
        with self._lock:
            return self._tiers.serialized_bytes_by_layer()

    def layer_counts(self) -> dict[str, int]:
        with self._lock:
            return self._tiers.layer_counts()

    def archived_relpath(self, item_id: str) -> str:
        with self._lock:
            return self._tiers.archived_relpath(item_id)

    def _validated_step(self, step: object) -> int:
        _count("step", step, self._current_step)
        return step

    def _prepare_entry(
        self,
        event: str,
        item_id: str | None,
        before: SchemaItemMeta | None,
        after: SchemaItemMeta | None,
        *,
        root_id: str | None,
        step: int,
        seq: int | None = None,
        prev_sha256: str | None = None,
    ) -> ChainEntry:
        before_version, before_hash, before_layer, before_marks = _snapshot(before)
        after_version, after_hash, after_layer, after_marks = _snapshot(after)
        previous = (
            self._chain[-1].entry_sha256 if self._chain else GENESIS_SHA256
        ) if prev_sha256 is None else prev_sha256
        fields = {
            "seq": len(self._chain) + 1 if seq is None else seq,
            "prev_sha256": previous,
            "event": event,
            "item_id": item_id,
            "before_version": before_version,
            "after_version": after_version,
            "before_content_sha256": before_hash,
            "after_content_sha256": after_hash,
            "before_layer": before_layer,
            "after_layer": after_layer,
            "before_marks": before_marks,
            "after_marks": after_marks,
            "root_id": root_id,
            "step": step,
            "before_usage": None if before is None else (before.stats.use_count, before.stats.last_used_step),
            "after_usage": None if after is None else (after.stats.use_count, after.stats.last_used_step),
            "before_source_root_ids": None if before is None else before.lineage.source_root_ids,
            "after_source_root_ids": None if after is None else after.lineage.source_root_ids,
        }
        entry = ChainEntry(**fields, entry_sha256=GENESIS_SHA256)
        return replace(entry, entry_sha256=canon.hash_obj(entry.hash_payload()))

    def _publish_entry(self, entry: ChainEntry) -> None:
        expected_prev = self._chain[-1].entry_sha256 if self._chain else GENESIS_SHA256
        if entry.seq != len(self._chain) + 1 or entry.prev_sha256 != expected_prev:
            raise FormatError("prepared chain entry no longer follows the current head")
        self._chain = self._chain + (entry,)

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        with self._lock:
            previous = (
                self._chain, self._current_step, self._current_sleep_index, self._revoked_roots
            )
            try:
                with self._tiers._transaction(_authority=self.__tier_authority):
                    yield
            except BaseException:
                self._chain, self._current_step, self._current_sleep_index, self._revoked_roots = previous
                raise

    def add_item(
        self,
        item: SchemaItem,
        *,
        step: int,
        apply_ld7: bool = True,
        meter: Meter | None = None,
    ) -> tuple[SchemaItemMeta, tuple[StoreMoveEvent, ...]]:
        with self._lock:
            if type(item) is not SchemaItem:
                raise FormatError("add_item requires a SchemaItem")
            if type(item.item_id) is not str:
                raise FormatError("item_id must be an exact string")
            if self._tiers.has_item(item.item_id):
                raise FormatError("schema item IDs are globally unique")
            if item.version != 1:
                raise FormatError("a newly added schema item must have version 1")
            if item.lineage.revoked or item.lineage.replaced_by is not None or item.lineage.origin == "child":
                raise FormatError("a newly added schema item cannot be revoked, replaced, or a child")
            if set(item.lineage.source_root_ids) & self._revoked_roots:
                raise FormatError("a schema item cannot reuse a revoked root")
            accepted_step = self._validated_step(step)
            if item.stats.last_used_step > accepted_step:
                raise FormatError("step precedes the item's recorded use")
            if any(len(meta.key) != len(item.key) for meta in self._tiers.metas()):
                raise FormatError("schema-store key dimensions must be uniform")
            mark = item.lineage.consolidated_at
            if mark is not None and mark.count > self._current_sleep_index.count:
                raise ContractError(CLOCK_MISMATCH, "consolidation mark is later than the store sleep clock")
            entry = self._prepare_entry("add", item.item_id, None, item.meta, root_id=None, step=accepted_step)
            moves: tuple[StoreMoveEvent, ...] = ()
            self._tiers.register_item(item, _authority=self.__tier_authority)
            self._current_step = accepted_step
            self._publish_entry(entry)
            if apply_ld7:
                moves = self._apply_policy_locked(accepted_step, meter=meter)
            return self._tiers.get_meta(item.item_id), moves

    def _validated_piece_key(self, value: torch.Tensor | Sequence[float]) -> torch.Tensor:
        if isinstance(value, torch.Tensor):
            return _key_tensor(value)
        if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)):
            raise FormatError("key must be a float32 vector or numeric sequence")
        values = tuple(value)
        if any(not isinstance(component, Real) or isinstance(component, bool) for component in values):
            raise FormatError("key sequence must contain real numbers")
        try:
            candidate = torch.tensor(values, dtype=torch.float32, device="cpu")
        except (TypeError, ValueError, RuntimeError, OverflowError) as error:
            raise FormatError("key sequence cannot be converted to float32") from error
        return _key_tensor(candidate)

    def _merged_names(self, prior, piece_names: Sequence[str] | Mapping[str, int]):
        counts = Counter(dict(prior))
        if isinstance(piece_names, Mapping):
            additions = []
            for name, count in piece_names.items():
                if type(name) is not str or type(count) is not int or count < 1:
                    raise FormatError("piece_names mappings require names and positive integer counts")
                additions.append((name, count))
        else:
            if not isinstance(piece_names, Sequence) or isinstance(piece_names, (str, bytes, bytearray)):
                raise FormatError("piece_names must be a name sequence or count mapping")
            if any(type(name) is not str for name in piece_names):
                raise FormatError("piece_names must contain strings")
            additions = Counter(piece_names).items()
        for name, count in additions:
            counts[name] += count
        merged = tuple(sorted(counts.items()))
        _check_name_counts(merged)
        return merged

    def _normalized_support(
        self,
        active_support: Mapping[str, Sequence[int]] | Sequence[tuple[str, Sequence[int]]],
    ) -> tuple[tuple[str, tuple[int, ...]], ...]:
        if isinstance(active_support, Mapping):
            raw = tuple(active_support.items())
        elif isinstance(active_support, Sequence) and not isinstance(active_support, (str, bytes, bytearray)):
            raw = tuple(active_support)
        else:
            raise FormatError("active_support must be a mapping or sequence of pairs")
        entries = []
        for pair in raw:
            if not isinstance(pair, (tuple, list)) or len(pair) != 2:
                raise FormatError("active_support must contain path and index pairs")
            path, indices = pair
            if not isinstance(indices, Sequence) or isinstance(indices, (str, bytes, bytearray)):
                raise FormatError("active_support indices must be a sequence")
            entries.append((path, tuple(indices)))
        canonical = tuple(sorted(entries, key=lambda entry: entry[0] if isinstance(entry[0], str) else ""))
        return _support(canonical)

    def _updated_item(
        self,
        old: SchemaItemMeta,
        *,
        new_branch: State,
        piece_key: torch.Tensor | Sequence[float],
        residual_surprise: float,
        piece_names: Sequence[str] | Mapping[str, int],
        source_root_id: str,
        step: int,
        active_support: Mapping[str, Sequence[int]] | Sequence[tuple[str, Sequence[int]]] | None,
        version: int,
        prior_versions: tuple[int, ...],
    ) -> SchemaItem:
        _check_text("source_root_id", source_root_id, SHA256_PATTERN)
        if source_root_id in self._revoked_roots:
            raise FormatError("source root has been revoked")
        surprise = _finite_float("residual_surprise", residual_surprise)
        incoming_key = self._validated_piece_key(piece_key)
        if incoming_key.shape != (len(old.key),):
            raise FormatError("piece_key dimension must match the stored key")
        old_key = old.key_tensor()
        average = (old_key + incoming_key) * 0.5
        norm = torch.linalg.vector_norm(average).item()
        if not math.isfinite(norm) or norm <= 1e-12:
            raise FormatError("EMA key is not a finite non-zero vector")
        ema_key = average / norm
        support = old.active_support if active_support is None else self._normalized_support(active_support)
        names = self._merged_names(old.name_counts, piece_names)
        stats = old.stats.welford_update(surprise, step=step)
        stats = replace(stats, use_count=old.stats.use_count + 1)
        roots = tuple(sorted(set(old.lineage.source_root_ids) | {source_root_id}))
        updated_lineage = replace(old.lineage, prior_versions=prior_versions, source_root_ids=roots)
        return SchemaItem(
            item_id=old.item_id,
            version=version,
            layer=old.layer,
            key=ema_key,
            active_support=support,
            name_counts=names,
            stats=stats,
            lineage=updated_lineage,
            branch=new_branch,
        )

    @staticmethod
    def _check_same_layout(reference: State, candidate: State) -> None:
        if not isinstance(candidate, Mapping) or candidate.keys() != reference.keys():
            raise FormatError("branch projection paths do not match")
        for path, (ref_a, ref_b) in reference.items():
            pair = candidate[path]
            if not isinstance(pair, tuple) or len(pair) != 2:
                raise FormatError("branch entries must be tensor pairs")
            a, b = pair
            if not isinstance(a, torch.Tensor) or not isinstance(b, torch.Tensor):
                raise FormatError("branch entries must be tensors")
            if a.shape != ref_a.shape or b.shape != ref_b.shape:
                raise FormatError(f"branch matrix shapes differ at {path}")

    def commit_update(
        self,
        item_id: str,
        *,
        new_branch: State,
        piece_key: torch.Tensor | Sequence[float],
        residual_surprise: float,
        piece_names: Sequence[str] | Mapping[str, int],
        source_root_id: str,
        step: int,
        active_support: Mapping[str, Sequence[int]] | Sequence[tuple[str, Sequence[int]]] | None = None,
        apply_ld7: bool = True,
        meter: Meter | None = None,
    ) -> tuple[SchemaItemMeta, tuple[StoreMoveEvent, ...]]:
        with self._lock:
            if type(item_id) is not str:
                raise FormatError("item_id must be an exact string")
            _check_text("source_root_id", source_root_id, SHA256_PATTERN)
            old = self._tiers.get_meta(item_id)
            if old.lineage.consolidated_at is not None or old.lineage.revoked or old.lineage.replaced_by is not None:
                raise FormatError("schema item is ineligible for a content update")
            accepted_step = self._validated_step(step)
            self._check_same_layout(self._tiers.load_branch_copy(item_id), new_branch)
            updated = self._updated_item(
                old,
                new_branch=new_branch,
                piece_key=piece_key,
                residual_surprise=residual_surprise,
                piece_names=piece_names,
                source_root_id=source_root_id,
                step=accepted_step,
                active_support=active_support,
                version=old.version + 1,
                prior_versions=old.lineage.prior_versions + (old.version,),
            )
            entry = self._prepare_entry(
                "commit", item_id, old, updated.meta, root_id=source_root_id, step=accepted_step
            )
            moves: tuple[StoreMoveEvent, ...] = ()
            self._tiers.replace_item(updated, _authority=self.__tier_authority)
            self._current_step = accepted_step
            self._publish_entry(entry)
            if apply_ld7:
                moves = self._apply_policy_locked(accepted_step, meter=meter)
            return self._tiers.get_meta(item_id), moves

    def record_assimilation_use(self, item_id: str, *, step: int) -> SchemaItemMeta:
        with self._lock:
            if type(item_id) is not str:
                raise FormatError("item_id must be an exact string")
            old = self._tiers.get_meta(item_id)
            if old.lineage.revoked or old.lineage.replaced_by is not None:
                raise FormatError("a revoked or replaced schema item cannot be used")
            accepted_step = self._validated_step(step)
            updated = old.with_stats_usage(accepted_step, old.stats.use_count + 1)
            entry = self._prepare_entry("use", item_id, old, updated, root_id=None, step=accepted_step)
            self._tiers.update_meta(item_id, updated, _authority=self.__tier_authority)
            self._current_step = accepted_step
            self._publish_entry(entry)
            return self._tiers.get_meta(item_id)

    def consolidate(
        self,
        item_id: str,
        sleep_index: SleepIndex,
        now: SleepIndex,
        *,
        step: int | None = None,
    ) -> SchemaItemMeta:
        with self._lock:
            if type(item_id) is not str:
                raise FormatError("item_id must be an exact string")
            old = self._tiers.get_meta(item_id)
            if old.lineage.revoked or old.lineage.replaced_by is not None:
                raise FormatError("a revoked or replaced item cannot be consolidated")
            if old.lineage.consolidated_at is not None:
                raise FormatError("schema item is already consolidated")
            if type(sleep_index) is not SleepIndex or sleep_index.count < 1:
                raise FormatError("sleep_index must be a SleepIndex of at least 1")
            if type(now) is not SleepIndex:
                raise ContractError(CLOCK_MISMATCH, "consolidation now must be a SleepIndex")
            if now.count < self._current_sleep_index.count:
                raise ContractError(CLOCK_MISMATCH, "sleep clock went backwards")
            accepted_step = self._current_step if step is None else self._validated_step(step)
            updated = old.with_marks(consolidated_at=sleep_index)
            placement.check_consolidation(updated.to_placement(), now)
            entry = self._prepare_entry(
                "consolidate", item_id, old, updated, root_id=None, step=accepted_step
            )
            self._tiers.update_meta(item_id, updated, _authority=self.__tier_authority)
            self._current_sleep_index = now
            self._current_step = accepted_step
            self._publish_entry(entry)
            return self._tiers.get_meta(item_id)

    def spawn_child(
        self,
        parent_id: str,
        *,
        child_id: str,
        matrices: Sequence[Matrix],
        init_seed: int,
        step: int,
        spec: BranchSpec = BranchSpec(),
        first_write: FirstWriteSpec | None = None,
        apply_ld7: bool = True,
        meter: Meter | None = None,
    ) -> tuple[SchemaItemMeta, tuple[StoreMoveEvent, ...]]:
        with self._lock:
            if type(parent_id) is not str or type(child_id) is not str:
                raise FormatError("parent_id and child_id must be exact strings")
            if first_write is not None:
                if type(first_write) is not FirstWriteSpec:
                    raise FormatError("first_write must be FirstWriteSpec")
                _check_text("first_write source_root_id", first_write.source_root_id, SHA256_PATTERN)
            parent = self._tiers.get_meta(parent_id)
            _check_text("child_id", child_id, ITEM_ID_PATTERN)
            if child_id == parent_id or self._tiers.has_item(child_id):
                raise FormatError("child_id must be globally unused and distinct from its parent")
            if parent.lineage.revoked or parent.lineage.consolidated_at is None or parent.lineage.replaced_by is not None:
                raise FormatError("a child requires an active consolidated parent")
            if set(parent.lineage.source_root_ids) & self._revoked_roots:
                raise FormatError("a child cannot inherit a revoked source root")
            accepted_step = self._validated_step(step)
            _count("init_seed", init_seed)
            try:
                branch = init_branch(spec, matrices, init_seed)
            except (AttributeError, TypeError, ValueError, ArithmeticError, RuntimeError) as error:
                raise FormatError("could not initialize child branch") from error
            if not branch:
                raise FormatError("child branch must contain projection matrices")
            self._check_same_layout(self._tiers.load_branch_copy(parent_id), branch)
            child_stats = replace(parent.stats, last_used_step=accepted_step, use_count=0)
            child_lineage = SchemaLineage(
                origin="child",
                parent_item_id=parent_id,
                parent_version=parent.version,
                prior_versions=(),
                source_root_ids=parent.lineage.source_root_ids,
            )
            child = SchemaItem(
                item_id=child_id,
                version=1,
                layer="resident",
                key=parent.key_tensor(),
                active_support=parent.active_support,
                name_counts=parent.name_counts,
                stats=child_stats,
                lineage=child_lineage,
                branch=branch,
            )
            if first_write is not None:
                self._check_same_layout(branch, first_write.new_branch)
                old_child = child.meta
                child = self._updated_item(
                    old_child,
                    new_branch=first_write.new_branch,
                    piece_key=first_write.piece_key,
                    residual_surprise=first_write.residual_surprise,
                    piece_names=first_write.piece_names,
                    source_root_id=first_write.source_root_id,
                    step=accepted_step,
                    active_support=first_write.active_support,
                    version=1,
                    prior_versions=(),
                )
            parent_after = parent.with_marks(replaced_by=child_id)
            spawn_root = None if first_write is None else first_write.source_root_id
            spawn_entry = self._prepare_entry(
                "spawn_child", child_id, None, child.meta, root_id=spawn_root, step=accepted_step
            )
            replace_entry = self._prepare_entry(
                "replace", parent_id, parent, parent_after, root_id=None, step=accepted_step,
                seq=spawn_entry.seq + 1, prev_sha256=spawn_entry.entry_sha256,
            )
            moves: tuple[StoreMoveEvent, ...] = ()
            with self._transaction():
                self._tiers.register_item(child, _authority=self.__tier_authority)
                self._tiers.update_meta(parent_id, parent_after, _authority=self.__tier_authority)
                self._current_step = accepted_step
                self._publish_entry(spawn_entry)
                self._publish_entry(replace_entry)
                if apply_ld7:
                    moves = self._apply_policy_locked(accepted_step, meter=meter)
            return self._tiers.get_meta(child_id), moves

    def revoke_source(
        self, root_id: str, *, step: int, meter: Meter | None = None
    ) -> tuple[tuple[str, ...], tuple[StoreMoveEvent, ...]]:
        """Atomically revoke a source and return `(revoked_ids, move_events)`.

        An idempotent repeat uniformly returns `((), ())`.
        """
        with self._lock:
            if type(root_id) is not str:
                raise FormatError("root_id must be an exact string")
            _check_text("root_id", root_id, SHA256_PATTERN)
            accepted_step = self._validated_step(step)
            self.verify_chain()
            metas = {meta.item_id: meta for meta in self._tiers.metas()}
            children: dict[str, list[str]] = {}
            direct = sorted(meta.item_id for meta in metas.values() if root_id in meta.lineage.source_root_ids)
            for meta in metas.values():
                if meta.lineage.parent_item_id is not None:
                    children.setdefault(meta.lineage.parent_item_id, []).append(meta.item_id)
            affected = set(direct)
            frontier = list(direct)
            while frontier:
                parent_id = frontier.pop()
                for child_id in children.get(parent_id, ()):
                    if child_id not in affected:
                        affected.add(child_id)
                        frontier.append(child_id)
            pending = sorted(item_id for item_id in affected if not metas[item_id].lineage.revoked)
            if root_id in self._revoked_roots:
                return (), ()

            planned: list[tuple[str, str | None, SchemaItemMeta | None, SchemaItemMeta | None, ChainEntry]] = []
            next_seq = len(self._chain) + 1
            previous = self._chain[-1].entry_sha256 if self._chain else GENESIS_SHA256

            def plan(
                event: str,
                item_id: str | None,
                before: SchemaItemMeta | None,
                after: SchemaItemMeta | None,
                *,
                entry_root: str | None,
            ) -> ChainEntry:
                nonlocal next_seq, previous
                entry = self._prepare_entry(
                    event, item_id, before, after, root_id=entry_root, step=accepted_step,
                    seq=next_seq, prev_sha256=previous,
                )
                next_seq += 1
                previous = entry.entry_sha256
                planned.append((event, item_id, before, after, entry))
                return entry

            plan("revoke_root", None, None, None, entry_root=root_id)
            for item_id in pending:
                before = metas[item_id]
                after = before.with_marks(revoked=True)
                plan("revoke", item_id, before, after, entry_root=root_id)
                if before.layer != "archived":
                    moved = after.with_layer("archived")
                    placement.check_move(after.to_placement(), moved.to_placement())
                    plan("move", item_id, after, moved, entry_root=None)

            moves: list[StoreMoveEvent] = []
            with self._transaction():
                for event, _item_id, _before, after, _entry in planned:
                    if event == "move":
                        assert after is not None
                        self._tiers._check_archive_destination(after)
                self._revoked_roots = self._revoked_roots | {root_id}
                for event, item_id, before, after, entry in planned:
                    if event == "revoke_root":
                        continue
                    assert item_id is not None and before is not None and after is not None
                    if event == "revoke":
                        self._tiers.update_meta(
                            item_id, after, _authority=self.__tier_authority
                        )
                    else:
                        moved = self._tiers.move_layer(
                            item_id, "archived", meter=meter,
                            _authority=self.__tier_authority,
                        )
                        assert moved is not None
                        moves.append(moved)
                for _event, _item_id, _before, _after, entry in planned:
                    self._publish_entry(entry)
                self._current_step = accepted_step
            return tuple(pending), tuple(moves)

    def search_candidates(
        self, query_key: torch.Tensor | Sequence[float], *, top_k: int = 3
    ) -> tuple[tuple[str, float], ...]:
        with self._lock:
            _count("top_k", top_k, 1)
            query = self._validated_piece_key(query_key)
            metas = self._tiers.metas()
            if metas and query.numel() != len(metas[0].key):
                raise FormatError("query_key dimension must match the store")
            q = query.to(torch.float64)
            q_norm = torch.linalg.vector_norm(q).item()
            matches: list[tuple[str, float]] = []
            for meta in metas:
                if meta.lineage.revoked or meta.lineage.replaced_by is not None:
                    continue
                key = meta.key_tensor().to(torch.float64)
                fit = float(torch.dot(q, key).item() / (q_norm * torch.linalg.vector_norm(key).item()))
                if not math.isfinite(fit) or abs(fit) > 1.0 + 1e-6:
                    raise FormatError("cosine fit is outside its finite unit range")
                matches.append((meta.item_id, fit))
            matches.sort(key=lambda pair: (-pair[1], pair[0]))
            return tuple(matches[:top_k])

    @contextmanager
    def mount_to_slot(self, attachment: Attachment, item_id: str) -> Iterator[SlotLoadRecord]:
        if type(item_id) is not str:
            raise FormatError("item_id must be an exact string")
        with ExitStack() as stack:
            with self._lock:
                self.verify_chain()
                record = stack.enter_context(self._tiers.mount_to_slot(
                    attachment, item_id, _authority=self.__tier_authority
                ))
            yield record

    def move_layer(
        self, item_id: str, target_layer: str, *, step: int | None = None, meter: Meter | None = None
    ) -> StoreMoveEvent | None:
        with self._lock:
            if type(item_id) is not str or type(target_layer) is not str:
                raise FormatError("item_id and target_layer must be exact strings")
            accepted_step = self._current_step if step is None else self._validated_step(step)
            before = self._tiers.get_meta(item_id)
            if before.layer == target_layer:
                return None
            after = before.with_layer(target_layer)
            placement.check_move(before.to_placement(), after.to_placement())
            entry = self._prepare_entry(
                "move", item_id, before, after, root_id=None, step=accepted_step
            )
            try:
                return self._tiers.move_layer(
                    item_id, target_layer, meter=meter, _authority=self.__tier_authority
                )
            finally:
                after_move = self._tiers.get_meta(item_id)
                if before.layer != after_move.layer:
                    self._current_step = accepted_step
                    self._publish_entry(entry)

    def _apply_policy_locked(
        self, current_step: int, *, meter: Meter | None = None, protect_ids: Collection[str] = ()
    ) -> tuple[StoreMoveEvent, ...]:
        accepted_step = self._validated_step(current_step)
        if any(meta.stats.last_used_step > accepted_step for meta in self._tiers.metas()):
            raise FormatError("current_step precedes a recorded use")
        if isinstance(protect_ids, (str, bytes, bytearray)):
            raise FormatError("protect_ids must be a collection of item IDs")
        try:
            raw_protected = tuple(protect_ids)
        except TypeError as error:
            raise FormatError("protect_ids must be a collection of item IDs") from error
        if any(type(item_id) is not str for item_id in raw_protected):
            raise FormatError("protect_ids must contain exact strings")
        protected = frozenset(raw_protected)
        self._current_step = accepted_step
        return self._tiers._apply_policy(
            accepted_step,
            meter=meter,
            protect_ids=protected,
            move=lambda item_id, target_layer, *, meter=None: self.move_layer(
                item_id, target_layer, step=accepted_step, meter=meter
            ),
            _authority=self.__tier_authority,
        )

    def apply_policy(
        self, current_step: int, *, meter: Meter | None = None, protect_ids: Collection[str] = ()
    ) -> tuple[StoreMoveEvent, ...]:
        with self._lock:
            return self._apply_policy_locked(current_step, meter=meter, protect_ids=protect_ids)

    def verify_chain(self) -> None:
        with self._lock:
            if type(self._chain) is not tuple or type(self._revoked_roots) is not frozenset:
                raise FormatError("invalid chain or revoked-root container")
            if type(self._current_step) is not int or self._current_step < 0:
                raise FormatError("current_step is invalid")
            if type(self._current_sleep_index) is not SleepIndex:
                raise FormatError("current_sleep_index is invalid")
            if any(
                meta.lineage.consolidated_at is not None
                and meta.lineage.consolidated_at.count > self._current_sleep_index.count
                for meta in self._tiers.metas()
            ):
                raise FormatError("a consolidation mark is later than the store sleep clock")
            verify_chain(
                self._chain,
                {meta.item_id: meta for meta in self._tiers.metas()},
                self._revoked_roots,
            )
            if self._chain and self._current_step < self._chain[-1].step:
                raise FormatError("current_step precedes the chain head")

    def digest_part(self) -> dict[str, Any]:
        """Return the answer-relevant, JSON-compatible part of this store."""
        with self._lock:
            return {
                "schema_version": "fcl.model.schema-store-digest/v0",
                "items": [
                    {
                        "item_id": meta.item_id,
                        "version": meta.version,
                        "content_sha256": meta.content_sha256,
                        "consolidated_at_count": (
                            None if meta.lineage.consolidated_at is None
                            else meta.lineage.consolidated_at.count
                        ),
                        "replaced_by": meta.lineage.replaced_by,
                        "revoked": meta.lineage.revoked,
                    }
                    for meta in self._tiers.metas()
                ],
                "revoked_roots": sorted(self._revoked_roots),
            }

    def save(self, folder: str | PathLike[str]) -> Path:
        """Publish a snapshot and return the manifest path."""
        from fcl.model.store.persist import save_store

        return save_store(self, folder)

    @classmethod
    def load(
        cls,
        folder: str | PathLike[str],
        device: str | torch.device = "cpu",
        *,
        archive_dir: str | PathLike[str],
        now_sleep: SleepIndex | None = None,
    ) -> SchemaStore:
        """Restore a snapshot with an independent runtime archive."""
        from fcl.model.store.persist import load_store

        return load_store(folder, device, archive_dir=archive_dir, now_sleep=now_sleep)


def verify_chain(
    entries: Sequence[ChainEntry],
    items_by_id: Mapping[str, SchemaItemMeta | SchemaItem],
    revoked_roots: Set[str],
) -> None:
    """Replay a chain and compare its item snapshots and revoked roots with a live index."""
    if not isinstance(entries, Sequence) or isinstance(entries, (str, bytes, bytearray)):
        raise FormatError("entries must be a sequence of ChainEntry values")
    if not isinstance(items_by_id, Mapping):
        raise FormatError("items_by_id must be a mapping")
    if not isinstance(revoked_roots, Set):
        raise FormatError("revoked_roots must be a set of root IDs")
    for root in revoked_roots:
        _check_text("revoked root ID", root, SHA256_PATTERN)

    replay: dict[str, _ReplayItem] = {}
    replayed_roots: set[str] = set()
    expected_prev = GENESIS_SHA256
    previous_step = 0
    pending_child: tuple[str, tuple[str, ...], str | None] | None = None

    def fail(message: str) -> None:
        raise FormatError(f"invalid transition chain: {message}")

    def current_matches(entry: ChainEntry, state: _ReplayItem) -> bool:
        return (
            entry.before_version == state.version
            and entry.before_content_sha256 == state.content_sha256
            and entry.before_layer == state.layer
            and entry.before_marks == state.marks
            and entry.before_usage == (state.use_count, state.last_used_step)
            and entry.before_source_root_ids == state.source_root_ids
        )

    def descends_from_root(item_id: str, root_id: str) -> bool:
        cursor: str | None = item_id
        while cursor is not None:
            state = replay.get(cursor)
            if state is None:
                return False
            if root_id in state.source_root_ids:
                return True
            cursor = state.parent_item_id
        return False

    for index, entry in enumerate(entries, start=1):
        if type(entry) is not ChainEntry:
            fail("entry has the wrong type")
        entry.__post_init__()
        if entry.seq != index:
            fail("sequence is not contiguous")
        if entry.prev_sha256 != expected_prev:
            fail("hash link does not match")
        if canon.hash_obj(entry.hash_payload()) != entry.entry_sha256:
            fail("entry hash does not match")
        if entry.step < previous_step:
            fail("step moved backwards")
        if pending_child is not None and (entry.event != "replace" or entry.step != previous_step):
            fail("spawn_child and replace entries are not adjacent")
        previous_step = entry.step
        expected_prev = entry.entry_sha256

        if entry.event == "revoke_root":
            if any(value is not None for value in (
                entry.before_version, entry.after_version,
                entry.before_content_sha256, entry.after_content_sha256,
                entry.before_layer, entry.after_layer,
                entry.before_marks, entry.after_marks,
                entry.before_usage, entry.after_usage,
                entry.before_source_root_ids, entry.after_source_root_ids,
            )):
                fail("revoke_root has item snapshots")
            if entry.root_id in replayed_roots:
                fail("a revoked root was added twice")
            replayed_roots.add(entry.root_id)
            continue

        item_id = entry.item_id
        if item_id is None:
            fail("item event has no item ID")
        state = replay.get(item_id)
        if entry.event in {"add", "spawn_child"}:
            if (
                state is not None
                or entry.before_version is not None
                or entry.before_content_sha256 is not None
                or entry.before_layer is not None
                or entry.before_marks is not None
                or entry.before_usage is not None
                or entry.before_source_root_ids is not None
                or entry.after_usage is None
                or entry.after_source_root_ids is None
            ):
                fail(f"{entry.event} does not start from an absent item")
        elif (
            state is None
            or entry.before_usage is None
            or entry.after_usage is None
            or entry.before_source_root_ids is None
            or entry.after_source_root_ids is None
            or not current_matches(entry, state)
        ):
            fail("before state does not match replay")

        if entry.event == "add":
            if (
                entry.after_version != 1
                or entry.after_content_sha256 is None
                or entry.after_layer not in STORE_LAYERS
                or entry.after_marks is None
                or entry.after_marks[1:] != (None, False)
            ):
                fail("add has an invalid after state")
            use_count, last_used_step = entry.after_usage
            if last_used_step > entry.step:
                fail("add records use beyond its step")
            if set(entry.after_source_root_ids) & replayed_roots:
                fail("add reuses a revoked source root")
            replay[item_id] = _ReplayItem(
                entry.after_version, entry.after_content_sha256, entry.after_layer,
                entry.after_marks, use_count, last_used_step, entry.after_source_root_ids,
            )
        elif entry.event == "spawn_child":
            if (
                entry.after_version != 1
                or entry.after_content_sha256 is None
                or entry.after_layer != "resident"
                or entry.after_marks != (None, None, False)
            ):
                fail("spawn_child does not start a fresh resident child")
            if entry.root_id in replayed_roots:
                fail("spawn_child reuses a revoked root")
            use_count, last_used_step = entry.after_usage
            expected_uses = 0 if entry.root_id is None else 1
            if use_count != expected_uses or last_used_step != entry.step:
                fail("spawn_child has inconsistent first-write usage")
            if entry.root_id is not None and entry.root_id not in entry.after_source_root_ids:
                fail("first-write root is absent from the child lineage")
            replay[item_id] = _ReplayItem(
                entry.after_version, entry.after_content_sha256, entry.after_layer,
                entry.after_marks, use_count, last_used_step, entry.after_source_root_ids,
            )
            pending_child = (item_id, entry.after_source_root_ids, entry.root_id)
        else:
            after = (entry.after_version, entry.after_content_sha256, entry.after_layer, entry.after_marks)
            if any(value is None for value in after):
                fail("item transition has an incomplete after state")
            if entry.event == "commit":
                if (
                    state.marks != (None, None, False)
                    or entry.after_version != state.version + 1
                    or entry.after_layer != state.layer
                    or entry.after_marks != state.marks
                    or entry.after_content_sha256 == state.content_sha256
                ):
                    fail("commit is not a legal content update")
                if entry.root_id in replayed_roots:
                    fail("commit reuses a revoked root")
                expected_roots = tuple(sorted(set(state.source_root_ids) | {entry.root_id}))
                if entry.after_source_root_ids != expected_roots:
                    fail("commit has inconsistent source roots")
                if entry.after_usage != (state.use_count + 1, entry.step):
                    fail("commit has inconsistent usage")
                state.version = entry.after_version
                state.content_sha256 = entry.after_content_sha256
                state.use_count, state.last_used_step = entry.after_usage
                state.source_root_ids = entry.after_source_root_ids
            elif entry.event == "move":
                if (
                    entry.after_version != state.version
                    or entry.after_content_sha256 != state.content_sha256
                    or entry.after_marks != state.marks
                    or entry.after_layer == state.layer
                    or entry.after_usage != entry.before_usage
                    or entry.after_source_root_ids != entry.before_source_root_ids
                ):
                    fail("move changes content, usage, roots, or has no layer change")
                if state.marks[2] and entry.after_layer != "archived":
                    fail("revoked item moved outside archived")
                state.layer = entry.after_layer
            elif entry.event == "consolidate":
                marks = entry.after_marks
                if state.marks != (None, None, False) or marks[0] is None or marks[1:] != state.marks[1:]:
                    fail("consolidate does not add exactly one consolidation mark")
                if (
                    entry.after_version != state.version
                    or entry.after_content_sha256 != state.content_sha256
                    or entry.after_layer != state.layer
                    or entry.after_usage != entry.before_usage
                    or entry.after_source_root_ids != entry.before_source_root_ids
                ):
                    fail("consolidate changes content, usage, roots, or layer")
                state.marks = marks
            elif entry.event == "replace":
                if pending_child is None:
                    fail("replace has no preceding child")
                child_id, child_roots, first_write_root = pending_child
                if entry.after_marks != (state.marks[0], child_id, state.marks[2]):
                    fail("replace does not close the preceding child transition")
                if (
                    entry.item_id == child_id
                    or state.marks[1] is not None
                    or state.marks[2]
                    or state.marks[0] is None
                    or entry.after_version != state.version
                    or entry.after_content_sha256 != state.content_sha256
                    or entry.after_layer != state.layer
                    or entry.after_usage != entry.before_usage
                    or entry.after_source_root_ids != entry.before_source_root_ids
                ):
                    fail("replace changes content or replaces an ineligible parent")
                allowed_roots = set(state.source_root_ids)
                if first_write_root is not None:
                    allowed_roots.add(first_write_root)
                if not set(child_roots).issubset(allowed_roots):
                    fail("child source roots are not inherited or first-written")
                child = replay.get(child_id)
                if child is None or child.parent_item_id is not None:
                    fail("replacement does not match an unparented spawned child")
                child.parent_item_id = item_id
                child.parent_version = entry.before_version
                state.marks = entry.after_marks
                pending_child = None
            elif entry.event == "revoke":
                if (
                    entry.root_id not in replayed_roots
                    or state.marks[2]
                    or entry.after_marks != (state.marks[0], state.marks[1], True)
                ):
                    fail("revoke does not mark an eligible item")
                if not descends_from_root(item_id, entry.root_id):
                    fail("revoke target does not descend from its claimed source root")
                if (
                    entry.after_version != state.version
                    or entry.after_content_sha256 != state.content_sha256
                    or entry.after_layer != state.layer
                    or entry.after_usage != entry.before_usage
                    or entry.after_source_root_ids != entry.before_source_root_ids
                ):
                    fail("revoke changes content, usage, roots, or layer")
                state.marks = entry.after_marks
            elif entry.event == "use":
                if (
                    state.marks[2]
                    or state.marks[1] is not None
                    or after != (state.version, state.content_sha256, state.layer, state.marks)
                    or entry.after_source_root_ids != entry.before_source_root_ids
                    or entry.after_usage != (state.use_count + 1, entry.step)
                ):
                    fail("use changes item state or has inconsistent usage")
                state.use_count, state.last_used_step = entry.after_usage
            else:
                fail("unknown item transition")

    if pending_child is not None:
        fail("chain ends before a child replacement")
    if frozenset(replayed_roots) != revoked_roots:
        fail("revoked root set does not match")
    live: dict[str, SchemaItemMeta] = {}
    for item_id, item in items_by_id.items():
        meta = item.meta if isinstance(item, SchemaItem) else item
        if type(item_id) is not str or type(meta) is not SchemaItemMeta or meta.item_id != item_id:
            fail("items_by_id has an invalid key or value")
        live[item_id] = meta
    if set(live) != set(replay):
        fail("item IDs do not match the live index")
    if len({len(meta.key) for meta in live.values()}) > 1:
        fail("live key dimensions do not match")
    parents = {item_id: state.parent_item_id for item_id, state in replay.items()}
    expected_revoked: set[str] = {
        item_id for item_id, state in replay.items()
        if set(state.source_root_ids) & replayed_roots
    }
    frontier = list(expected_revoked)
    while frontier:
        parent_id = frontier.pop()
        for child_id, child_parent in parents.items():
            if child_parent == parent_id and child_id not in expected_revoked:
                expected_revoked.add(child_id)
                frontier.append(child_id)
    for item_id, state in replay.items():
        meta = live[item_id]
        if state.marks[2] and state.layer != "archived":
            fail("revoked item has not moved to the archive")
        if (
            meta.version != state.version
            or meta.content_sha256 != state.content_sha256
            or meta.layer != state.layer
            or _marks(meta) != state.marks
        ):
            fail("replayed item state does not match the live index")
        if meta.stats.use_count != state.use_count or meta.stats.last_used_step != state.last_used_step:
            fail("replayed usage does not match the live index")
        if meta.lineage.source_root_ids != state.source_root_ids:
            fail("replayed source roots do not match the live index")
        if (
            meta.lineage.parent_item_id != state.parent_item_id
            or meta.lineage.parent_version != state.parent_version
            or (meta.lineage.origin == "child") != (state.parent_item_id is not None)
        ):
            fail("replayed parent lineage does not match the live index")
        if meta.lineage.revoked != (item_id in expected_revoked):
            fail("lineage revoked marks do not match source-root closure")


__all__ = (
    "ChainEntry",
    "FirstWriteSpec",
    "GENESIS_SHA256",
    "SchemaStore",
    "verify_chain",
)

"""Physical placement, migration, and temporary slot loading for schema items."""

from __future__ import annotations

import os
import stat
import time
from collections.abc import Collection, Iterator
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import dataclass, replace
from pathlib import Path
from threading import RLock
from typing import Any
from uuid import uuid4

from safetensors import SafetensorError
from safetensors.torch import load, save

from fcl.contracts.adapter import Meter
from fcl.contracts.errors import FormatError
from fcl.contracts.vocab import STORE_LAYERS
from fcl.model.contracts import placement
from fcl.model.contracts.clocks import Clocks
from fcl.model.fast.attach import Attachment
from fcl.model.fast.branch import State
from fcl.model.store.item import (
    SchemaItem,
    SchemaItemMeta,
    _count,
    _finite_float,
    clone_state,
    compute_content_sha256,
)

__all__ = (
    "SlotLoadRecord",
    "StoreMoveEvent",
    "StorePolicy",
    "TieredStore",
    "deserialize_branch_bytes",
    "serialize_branch_bytes",
    "to_model_store_record",
)


@dataclass(frozen=True)
class StorePolicy:
    k_res: int
    archive_after_idle: int

    def __post_init__(self) -> None:
        _count("k_res", self.k_res, 1)
        _count("archive_after_idle", self.archive_after_idle, 1)


def _duration(name: str, value: float) -> float:
    value = _finite_float(name, value)
    if value < 0.0:
        raise FormatError(f"{name} must be non-negative")
    return value


@dataclass(frozen=True)
class StoreMoveEvent:
    item_id: str
    version: int
    content_sha256: str
    source: str
    target: str
    moved_bytes: int
    wall_ms: float

    def __post_init__(self) -> None:
        _count("moved_bytes", self.moved_bytes, 1)
        object.__setattr__(self, "wall_ms", _duration("wall_ms", self.wall_ms))


@dataclass(frozen=True)
class SlotLoadRecord:
    item_id: str
    version: int
    load_ms: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "load_ms", _duration("load_ms", self.load_ms))


def to_model_store_record(
    event: StoreMoveEvent, *, seq: int, clocks: Clocks
) -> dict[str, Any]:
    return {
        "record_type": "store",
        "seq": seq,
        "clocks": clocks.to_record(),
        "item_id": event.item_id,
        "version": event.version,
        "content_sha256": event.content_sha256,
        "source": event.source,
        "target": event.target,
    }


def _check_nonempty_matrices(state: State) -> None:
    if any(tensor.numel() == 0 for pair in state.values() for tensor in pair):
        raise FormatError("branch matrices must be non-empty")


def _verify_content(state: State, meta: SchemaItemMeta) -> None:
    digest = compute_content_sha256(
        item_id=meta.item_id,
        version=meta.version,
        key=meta.key_tensor(),
        active_support=meta.active_support,
        name_counts=meta.name_counts,
        branch=state,
        stats=meta.stats,
        lineage=meta.lineage,
    )
    _check_nonempty_matrices(state)
    if digest != meta.content_sha256:
        raise FormatError("branch content does not match content_sha256")
    size = sum(tensor.nbytes for pair in state.values() for tensor in pair)
    if size != meta.payload_bytes:
        raise FormatError("branch size does not match payload_bytes")


def serialize_branch_bytes(state: State) -> bytes:
    """Encode independent CPU float32 tensors with a fixed pair of keys per projection."""
    owned = clone_state(state)
    _check_nonempty_matrices(owned)
    tensors = {
        f"{path}.{side}": tensor
        for path, pair in owned.items()
        for side, tensor in zip(("a", "b"), pair, strict=True)
    }
    try:
        return save(tensors)
    except (SafetensorError, ValueError, RuntimeError) as error:
        raise FormatError("could not serialize branch tensors") from error


def deserialize_branch_bytes(data: bytes, *, expected_meta: SchemaItemMeta | None = None) -> State:
    """Decode isolated tensors and, when supplied, verify the metadata's content hash."""
    if not isinstance(data, bytes):
        raise FormatError("serialized branch must be bytes")
    if expected_meta is not None and type(expected_meta) is not SchemaItemMeta:
        raise FormatError("expected_meta must be SchemaItemMeta")
    try:
        tensors = load(data)
    except (SafetensorError, ValueError, RuntimeError, OverflowError) as error:
        raise FormatError("invalid serialized branch") from error
    paths = {name[:-2] for name in tensors}
    if tensors.keys() != {f"{path}.{side}" for path in paths for side in ("a", "b")}:
        raise FormatError("serialized branch must contain exact A and B pairs")
    state = clone_state({path: (tensors[f"{path}.a"], tensors[f"{path}.b"]) for path in paths})
    if expected_meta is None:
        _check_nonempty_matrices(state)
    else:
        _verify_content(state, expected_meta)
    return state


_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_READ_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
_CREATE_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW


@contextmanager
def _archive_directory(path: Path, *, create: bool = False) -> Iterator[int]:
    """Walk each component with directory descriptors and refuse symbolic links."""
    try:
        directory = os.open(path.anchor, _DIR_FLAGS)
        try:
            for component in path.parts[1:]:
                try:
                    child = os.open(component, _DIR_FLAGS, dir_fd=directory)
                except FileNotFoundError:
                    if not create:
                        raise
                    try:
                        os.mkdir(component, mode=0o700, dir_fd=directory)
                    except FileExistsError:
                        pass
                    child = os.open(component, _DIR_FLAGS, dir_fd=directory)
                os.close(directory)
                directory = child
            yield directory
        finally:
            os.close(directory)
    except (OSError, ValueError) as error:
        raise FormatError("archive path is inaccessible, unsafe, or already in use") from error


def _regular_file(directory: int, filename: str) -> os.stat_result:
    entry = os.stat(filename, dir_fd=directory, follow_symlinks=False)
    if not stat.S_ISREG(entry.st_mode):
        raise FormatError("an archived payload must be a regular file")
    return entry


def _read_file(directory: int, filename: str) -> bytes:
    _regular_file(directory, filename)
    with os.fdopen(os.open(filename, _READ_FLAGS, dir_fd=directory), "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise FormatError("an archived payload must be a regular file")
        return handle.read()


def _unlink_if_present(directory: int, filename: str) -> None:
    with suppress(FileNotFoundError):
        os.unlink(filename, dir_fd=directory)


def _write_archive(directory: int, filename: str, data: bytes, meta: SchemaItemMeta) -> int:
    # Finish the rename and verify its bytes in a private staging directory.
    # A hard link publishes that inode atomically and fails on any name collision.
    staging_name = f".archive-{uuid4().hex}"
    published = False
    try:
        with ExitStack() as cleanup:
            os.mkdir(staging_name, mode=0o700, dir_fd=directory)
            cleanup.callback(os.rmdir, staging_name, dir_fd=directory)
            staging = os.open(staging_name, _DIR_FLAGS, dir_fd=directory)
            cleanup.callback(os.close, staging)
            cleanup.callback(_unlink_if_present, staging, filename)
            fd = os.open("payload.tmp", _CREATE_FLAGS, 0o600, dir_fd=staging)
            cleanup.callback(_unlink_if_present, staging, "payload.tmp")
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace("payload.tmp", filename, src_dir_fd=staging, dst_dir_fd=staging)
            written = _read_file(staging, filename)
            deserialize_branch_bytes(written, expected_meta=meta)
            os.link(
                filename, filename, src_dir_fd=staging, dst_dir_fd=directory, follow_symlinks=False,
            )
            published = True
        os.fsync(directory)
    except OSError:
        if published:
            os.unlink(filename, dir_fd=directory)
        raise
    return len(written)


def _archive_filename(meta: SchemaItemMeta) -> str:
    return f"{meta.item_id}.v{meta.version}.safetensors"


class TieredStore:
    """Own schema metadata and one live payload per item."""

    def __init__(self, archive_dir: str | Path, policy: StorePolicy) -> None:
        if type(policy) is not StorePolicy:
            raise FormatError("policy must be StorePolicy")
        try:
            path = Path(archive_dir)
        except (TypeError, ValueError) as error:
            raise FormatError("invalid archive directory") from error
        if ".." in path.parts:
            raise FormatError("archive directory cannot contain parent traversal")
        self.archive_dir = path.absolute()
        self.policy = policy
        self._lock = RLock()
        self._last_policy_step = 0
        self._metas: dict[str, SchemaItemMeta] = {}
        self._resident: dict[str, State] = {}
        self._lowered: dict[str, bytes] = {}
        self._archived: dict[str, str] = {}
        with _archive_directory(self.archive_dir, create=True):
            pass

    def has_item(self, item_id: str) -> bool:
        with self._lock:
            return isinstance(item_id, str) and item_id in self._metas

    def get_meta(self, item_id: str) -> SchemaItemMeta:
        with self._lock:
            if not self.has_item(item_id):
                raise FormatError("schema item is not registered")
            return self._metas[item_id]

    def item_ids(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._metas))

    def metas(self) -> tuple[SchemaItemMeta, ...]:
        with self._lock:
            return tuple(self._metas[item_id] for item_id in self.item_ids())

    @property
    def item_count(self) -> int:
        with self._lock:
            return len(self._metas)

    def archived_relpath(self, item_id: str) -> str:
        with self._lock:
            meta = self.get_meta(item_id)
            if meta.layer != "archived":
                raise FormatError("schema item is not archived")
            relpath = self._archived[item_id]
            if relpath != _archive_filename(meta):
                raise FormatError("invalid archive filename for the schema item")
            return relpath

    def _prepare_payload(
        self, meta: SchemaItemMeta, state: State
    ) -> tuple[State | bytes | str, int]:
        """Validate an owned branch and finish any destination write."""
        _verify_content(state, meta)
        if meta.layer == "resident":
            return state, meta.payload_bytes
        data = serialize_branch_bytes(state)
        if meta.layer == "lowered":
            deserialize_branch_bytes(data, expected_meta=meta)
            return data, len(data)
        filename = _archive_filename(meta)
        with _archive_directory(self.archive_dir) as directory:
            size = _write_archive(directory, filename, data, meta)
        return filename, size

    def _install(
        self, meta: SchemaItemMeta, payload: State | bytes | str, previous: SchemaItemMeta | None
    ) -> None:
        item_id = meta.item_id
        if previous is not None and previous.layer != meta.layer:
            tiers = {
                "resident": self._resident, "lowered": self._lowered, "archived": self._archived,
            }
            del tiers[previous.layer][item_id]
        if isinstance(payload, dict):
            self._resident[item_id] = payload
        elif isinstance(payload, bytes):
            self._lowered[item_id] = payload
        else:
            self._archived[item_id] = payload
        self._metas[item_id] = meta

    def _remove_archive(self, item_id: str) -> None:
        filename = self.archived_relpath(item_id)
        with _archive_directory(self.archive_dir) as directory:
            _regular_file(directory, filename)
            os.unlink(filename, dir_fd=directory)

    def register_item(self, item: SchemaItem) -> None:
        if not isinstance(item, SchemaItem):
            raise FormatError("registration requires a SchemaItem")
        with self._lock:
            if self.has_item(item.item_id):
                raise FormatError("schema item is already registered")
            payload, _ = self._prepare_payload(item.meta, item.branch())
            self._install(item.meta, payload, None)

    def replace_item(self, item: SchemaItem) -> None:
        if not isinstance(item, SchemaItem):
            raise FormatError("replacement requires a SchemaItem")
        with self._lock:
            previous = self.get_meta(item.item_id)
            meta = item.meta
            if previous.layer == meta.layer == "archived" and previous.version == meta.version:
                filename = self.archived_relpath(item.item_id)
                with _archive_directory(self.archive_dir) as directory:
                    deserialize_branch_bytes(_read_file(directory, filename), expected_meta=meta)
                payload = filename
            else:
                payload, _ = self._prepare_payload(meta, item.branch())
                # A superseded archived version is kept on disk for its history.
                if previous.layer == "archived" and previous.version == meta.version:
                    self._remove_archive(item.item_id)
            self._install(meta, payload, previous)

    def update_meta(self, item_id: str, new_meta: SchemaItemMeta) -> None:
        if type(new_meta) is not SchemaItemMeta:
            raise FormatError("metadata update requires SchemaItemMeta")
        with self._lock:
            meta = self.get_meta(item_id)
            updated = replace(
                meta,
                stats=replace(
                    meta.stats, last_used_step=new_meta.stats.last_used_step,
                    use_count=new_meta.stats.use_count,
                ),
                lineage=replace(
                    meta.lineage, consolidated_at=new_meta.lineage.consolidated_at,
                    revoked=new_meta.lineage.revoked, replaced_by=new_meta.lineage.replaced_by,
                ),
            )
            same_key = tuple(map(float.hex, updated.key)) == tuple(map(float.hex, new_meta.key))
            if updated != new_meta or not same_key:
                raise FormatError("metadata update must preserve the item's content and layer")
            self._metas[item_id] = updated

    def load_branch_copy(self, item_id: str) -> State:
        with self._lock:
            meta = self.get_meta(item_id)
            if meta.layer == "resident":
                state = clone_state(self._resident[item_id])
                _verify_content(state, meta)
                return state
            if meta.layer == "lowered":
                return deserialize_branch_bytes(self._lowered[item_id], expected_meta=meta)
            filename = self.archived_relpath(item_id)
            with _archive_directory(self.archive_dir) as directory:
                data = _read_file(directory, filename)
            return deserialize_branch_bytes(data, expected_meta=meta)

    def move_layer(
        self, item_id: str, target_layer: str, *, meter: Meter | None = None
    ) -> StoreMoveEvent | None:
        """Move a payload and charge its destination size. A meter failure leaves it committed."""
        with self._lock:
            meta = self.get_meta(item_id)
            if not isinstance(target_layer, str) or target_layer not in STORE_LAYERS:
                raise FormatError("invalid target store layer")
            if meta.layer == target_layer:
                return None
            if meta.lineage.revoked and target_layer != "archived":
                raise FormatError("a revoked schema item can only move to the archive")
            after = meta.with_layer(target_layer)
            placement.check_move(meta.to_placement(), after.to_placement())

            start = time.perf_counter()
            payload, moved_bytes = self._prepare_payload(after, self.load_branch_copy(item_id))
            if meta.layer == "archived":
                self._remove_archive(item_id)
            self._install(after, payload, meta)
            event = StoreMoveEvent(
                item_id, meta.version, meta.content_sha256, meta.layer, target_layer,
                moved_bytes, (time.perf_counter() - start) * 1000.0,
            )
            if meter is not None:
                meter.store_move(
                    source=event.source, target=event.target,
                    moved_bytes=event.moved_bytes, wall_ms=event.wall_ms,
                )
            return event

    @contextmanager
    def mount_to_slot(self, attachment: Attachment, item_id: str) -> Iterator[SlotLoadRecord]:
        start = time.perf_counter()
        with self._lock:
            meta = self.get_meta(item_id)
            lineage = meta.lineage
            if (
                lineage.consolidated_at is not None or lineage.revoked
                or lineage.replaced_by is not None
            ):
                raise FormatError("schema item is ineligible for slot mounting")
            state = self.load_branch_copy(item_id)
        try:
            with attachment.using(state):
                yield SlotLoadRecord(item_id, meta.version, (time.perf_counter() - start) * 1000.0)
        finally:
            del state

    def apply_policy(
        self, current_step: int, *, meter: Meter | None = None, protect_ids: Collection[str] = ()
    ) -> tuple[StoreMoveEvent, ...]:
        """Archive idle items before applying the capacity limit at a nondecreasing step."""
        with self._lock:
            _count("current_step", current_step, self._last_policy_step)
            if any(meta.stats.last_used_step > current_step for meta in self._metas.values()):
                raise FormatError("current_step precedes a recorded use")
            protected = frozenset(protect_ids)
            self._last_policy_step = current_step
            candidates = sorted(
                (meta for meta in self._metas.values() if meta.item_id not in protected),
                key=lambda meta: (meta.stats.last_used_step, meta.item_id),
            )
            events = []
            for meta in candidates:
                idle_steps = current_step - meta.stats.last_used_step
                if meta.layer != "archived" and idle_steps >= self.policy.archive_after_idle:
                    event = self.move_layer(meta.item_id, "archived", meter=meter)
                    assert event is not None
                    events.append(event)
            for meta in candidates:
                if len(self._resident) <= self.policy.k_res:
                    break
                if meta.item_id in self._resident:
                    event = self.move_layer(meta.item_id, "lowered", meter=meter)
                    assert event is not None
                    events.append(event)
            return tuple(events)

    def store_bytes_by_layer(self) -> dict[str, int]:
        with self._lock:
            counts = dict.fromkeys(STORE_LAYERS, 0)
            for meta in self._metas.values():
                counts[meta.layer] += meta.payload_bytes
            return counts

    @property
    def total_payload_bytes(self) -> int:
        with self._lock:
            return sum(meta.payload_bytes for meta in self._metas.values())

    def _archived_size(self, item_id: str) -> int:
        filename = self.archived_relpath(item_id)
        with _archive_directory(self.archive_dir) as directory:
            return _regular_file(directory, filename).st_size

    def serialized_bytes_by_layer(self) -> dict[str, int]:
        """Report the physical sizes of live payloads, including raw resident tensors."""
        with self._lock:
            return {
                "resident": sum(self._metas[item_id].payload_bytes for item_id in self._resident),
                "lowered": sum(map(len, self._lowered.values())),
                "archived": sum(self._archived_size(item_id) for item_id in self._archived),
            }

    def layer_counts(self) -> dict[str, int]:
        with self._lock:
            return {
                "resident": len(self._resident),
                "lowered": len(self._lowered),
                "archived": len(self._archived),
            }

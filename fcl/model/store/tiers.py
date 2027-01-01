"""Physical placement, migration, and temporary slot loading for schema items."""

from __future__ import annotations

import os
import stat
import time
from collections.abc import Callable, Collection, Iterator
from contextlib import AbstractContextManager, ExitStack, contextmanager, suppress
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from threading import RLock
from weakref import WeakKeyDictionary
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
        if type(self.item_id) is not str or type(self.content_sha256) is not str:
            raise FormatError("store move identity fields must be exact strings")
        if type(self.source) is not str or type(self.target) is not str:
            raise FormatError("store move layers must be exact strings")
        _count("moved_bytes", self.moved_bytes, 1)
        object.__setattr__(self, "wall_ms", _duration("wall_ms", self.wall_ms))


@dataclass(frozen=True)
class SlotLoadRecord:
    item_id: str
    version: int
    load_ms: float

    def __post_init__(self) -> None:
        if type(self.item_id) is not str:
            raise FormatError("slot load item_id must be an exact string")
        object.__setattr__(self, "load_ms", _duration("load_ms", self.load_ms))


@dataclass
class _TierTransaction:
    resident: dict[str, State]
    lowered: dict[str, bytes]
    archived: dict[str, str]
    metas: dict[str, SchemaItemMeta]
    last_policy_step: int
    archive_creations: list[tuple[str, int, int]]
    archive_removal: tuple[str, int, int] | None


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
    if any(type(path) is not str for path in state):
        raise FormatError("branch paths must be exact strings")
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
def _archive_directory(
    path: Path, *, create: bool = False, preserve_io: bool = False
) -> Iterator[int]:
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
    except FileExistsError as error:
        raise FormatError("archive path is inaccessible, unsafe, or already in use") from error
    except OSError as error:
        if preserve_io:
            raise
        raise FormatError("archive path is inaccessible, unsafe, or already in use") from error
    except ValueError as error:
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


def _write_archive(
    directory: int, filename: str, data: bytes, meta: SchemaItemMeta
) -> tuple[int, int, int]:
    # Finish the rename and verify its bytes in a private staging directory.
    # A hard link publishes that inode atomically and fails on any name collision.
    staging_name = f".archive-{uuid4().hex}"
    published = False
    ownership: tuple[int, int] | None = None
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
            entry = _regular_file(staging, filename)
            ownership = (entry.st_dev, entry.st_ino)
            os.link(
                filename, filename, src_dir_fd=staging, dst_dir_fd=directory, follow_symlinks=False,
            )
            published = True
        os.fsync(directory)
    except OSError as error:
        if published and ownership is not None:
            try:
                _unlink_if_owned(directory, filename, *ownership)
            except OSError as cleanup_error:
                error.add_note(f"archive cleanup also failed: {cleanup_error!r}")
        raise
    if ownership is None:
        raise FormatError("archive file was not published")
    return len(written), *ownership


def _unlink_if_owned(directory: int, filename: str, device: int, inode: int) -> None:
    try:
        entry = os.stat(filename, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return
    if entry.st_dev == device and entry.st_ino == inode:
        os.unlink(filename, dir_fd=directory)


def _archive_filename(meta: SchemaItemMeta) -> str:
    if type(meta.item_id) is not str:
        raise FormatError("archive item_id must be an exact string")
    return f"{meta.item_id}.v{meta.version}.safetensors"


_TIER_AUTHORITIES: WeakKeyDictionary[TieredStore, object] = WeakKeyDictionary()


def _check_tier_authority(tier: TieredStore, authority: object | None) -> None:
    required = _TIER_AUTHORITIES.get(tier)
    if required is None:
        if type(tier)._requires_store_authority:
            raise FormatError("tier operation requires a managing SchemaStore")
    elif authority is not required:
        raise FormatError("tier operation requires store authority")


def _check_lifecycle_transition(
    previous: SchemaItemMeta, following: SchemaItemMeta
) -> None:
    old = previous.lineage
    new = following.lineage
    if (
        (old.revoked and not new.revoked)
        or (old.consolidated_at is not None and new.consolidated_at is None)
        or (old.replaced_by is not None and new.replaced_by != old.replaced_by)
    ):
        raise FormatError("lifecycle marks cannot be reversed")


class TieredStore:
    """Own schema metadata and one live payload per item."""

    _requires_store_authority = False

    def __init__(self, archive_dir: str | Path, policy: StorePolicy) -> None:
        if getattr(self, "_initialized", False):
            raise FormatError("TieredStore cannot be reinitialized")
        if type(policy) is not StorePolicy:
            raise FormatError("policy must be StorePolicy")
        try:
            raw_path = os.fspath(archive_dir)
            if type(raw_path) is not str:
                raise TypeError("archive directory must resolve to an exact string")
            if "\x00" in raw_path:
                raise FormatError("invalid archive directory")
            path = Path(raw_path)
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
        self._transaction_frame: _TierTransaction | None = None
        with _archive_directory(self.archive_dir, create=True):
            pass
        self._initialized = True

    def __copy__(self) -> TieredStore:
        raise FormatError("TieredStore cannot be copied")

    def __deepcopy__(self, memo: dict[int, object]) -> TieredStore:
        raise FormatError("TieredStore cannot be copied")

    @contextmanager
    def _transaction(self, *, _authority: object | None = None) -> Iterator[None]:
        """Restore exact tier state and remove only archive files created here on failure."""
        _check_tier_authority(self, _authority)
        with self._lock:
            if self._transaction_frame is not None:
                raise RuntimeError("nested tier transactions are not supported")
            frame = _TierTransaction(
                resident=dict(self._resident), lowered=dict(self._lowered),
                archived=dict(self._archived), metas=dict(self._metas),
                last_policy_step=self._last_policy_step,
                archive_creations=[], archive_removal=None,
            )
            self._transaction_frame = frame
            try:
                yield
                self._commit_archive_removals(frame)
            except BaseException as error:
                self._resident.clear()
                self._resident.update(frame.resident)
                self._lowered.clear()
                self._lowered.update(frame.lowered)
                self._archived.clear()
                self._archived.update(frame.archived)
                self._metas.clear()
                self._metas.update(frame.metas)
                self._last_policy_step = frame.last_policy_step
                for cleanup_error in self._rollback_archive_creations(frame.archive_creations):
                    error.add_note(f"archive rollback also failed: {cleanup_error!r}")
                raise
            finally:
                self._transaction_frame = None

    def _rollback_archive_creations(
        self, created: list[tuple[str, int, int]]
    ) -> tuple[OSError | FormatError, ...]:
        failures: list[OSError | FormatError] = []
        for filename, device, inode in reversed(created):
            try:
                with _archive_directory(self.archive_dir, preserve_io=True) as directory:
                    _unlink_if_owned(directory, filename, device, inode)
            except (OSError, FormatError) as error:
                failures.append(error)
        return tuple(failures)

    def _commit_archive_removals(self, frame: _TierTransaction) -> None:
        if frame.archive_removal is None:
            return
        filename, device, inode = frame.archive_removal
        removed = False
        try:
            with _archive_directory(self.archive_dir, preserve_io=True) as directory:
                entry = _regular_file(directory, filename)
                if (entry.st_dev, entry.st_ino) != (device, inode):
                    raise FormatError("archived source changed during a transaction")
                os.unlink(filename, dir_fd=directory)
                removed = True
        except OSError:
            if not removed:
                raise

    def _record_archive_creation(self, filename: str, device: int, inode: int) -> None:
        if self._transaction_frame is not None:
            self._transaction_frame.archive_creations.append((filename, device, inode))

    def _defer_archive_removal(self, filename: str) -> None:
        frame = self._transaction_frame
        if frame is None:
            raise RuntimeError("archive removal can only be deferred in a transaction")
        if frame.archive_removal is not None:
            raise FormatError("a transaction may promote only one archived item")
        with _archive_directory(self.archive_dir, preserve_io=True) as directory:
            entry = _regular_file(directory, filename)
        frame.archive_removal = (filename, entry.st_dev, entry.st_ino)

    def has_item(self, item_id: str) -> bool:
        with self._lock:
            return type(item_id) is str and item_id in self._metas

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
        self._check_archive_destination(meta)
        with _archive_directory(
            self.archive_dir, preserve_io=self._transaction_frame is not None
        ) as directory:
            size, device, inode = _write_archive(directory, filename, data, meta)
            self._record_archive_creation(filename, device, inode)
        return filename, size

    def _check_archive_destination(self, meta: SchemaItemMeta) -> None:
        if type(meta) is not SchemaItemMeta:
            raise FormatError("archive destination requires SchemaItemMeta")
        filename = _archive_filename(meta)
        with _archive_directory(
            self.archive_dir, preserve_io=self._transaction_frame is not None
        ) as directory:
            try:
                os.stat(filename, dir_fd=directory, follow_symlinks=False)
            except FileNotFoundError:
                return
        raise FormatError("archive destination already exists")

    def _install(
        self, meta: SchemaItemMeta, payload: State | bytes | str, previous: SchemaItemMeta | None,
        *, _authority: object | None = None,
    ) -> None:
        _check_tier_authority(self, _authority)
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

    def register_item(self, item: SchemaItem, *, _authority: object | None = None) -> None:
        _check_tier_authority(self, _authority)
        if not isinstance(item, SchemaItem):
            raise FormatError("registration requires a SchemaItem")
        if type(item.item_id) is not str:
            raise FormatError("schema item item_id must be an exact string")
        with self._lock:
            if self.has_item(item.item_id):
                raise FormatError("schema item is already registered")
            payload, _ = self._prepare_payload(item.meta, item.branch())
            self._install(item.meta, payload, None, _authority=_authority)

    def replace_item(self, item: SchemaItem, *, _authority: object | None = None) -> None:
        _check_tier_authority(self, _authority)
        if not isinstance(item, SchemaItem):
            raise FormatError("replacement requires a SchemaItem")
        if type(item.item_id) is not str:
            raise FormatError("schema item item_id must be an exact string")
        with self._lock:
            previous = self.get_meta(item.item_id)
            meta = item.meta
            _check_lifecycle_transition(previous, meta)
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
            self._install(meta, payload, previous, _authority=_authority)

    def update_meta(
        self, item_id: str, new_meta: SchemaItemMeta, *, _authority: object | None = None
    ) -> None:
        _check_tier_authority(self, _authority)
        if type(new_meta) is not SchemaItemMeta:
            raise FormatError("metadata update requires SchemaItemMeta")
        with self._lock:
            meta = self.get_meta(item_id)
            _check_lifecycle_transition(meta, new_meta)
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
        self, item_id: str, target_layer: str, *, meter: Meter | None = None,
        _authority: object | None = None, _on_move: Callable[[], None] | None = None,
    ) -> StoreMoveEvent | None:
        """Move a payload and charge its destination size. A meter failure leaves it committed."""
        _check_tier_authority(self, _authority)
        if _on_move is not None and not callable(_on_move):
            raise FormatError("_on_move must be callable")
        with self._lock:
            meta = self.get_meta(item_id)
            if type(target_layer) is not str or target_layer not in STORE_LAYERS:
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
                if self._transaction_frame is None:
                    self._remove_archive(item_id)
                else:
                    self._defer_archive_removal(self.archived_relpath(item_id))
            self._install(after, payload, meta, _authority=_authority)
            event = StoreMoveEvent(
                item_id, meta.version, meta.content_sha256, meta.layer, target_layer,
                moved_bytes, (time.perf_counter() - start) * 1000.0,
            )
            if _on_move is not None:
                _on_move()
            if meter is not None:
                meter.store_move(
                    source=event.source, target=event.target,
                    moved_bytes=event.moved_bytes, wall_ms=event.wall_ms,
                )
            return event

    def mount_to_slot(
        self, attachment: Attachment, item_id: str, *, _authority: object | None = None
    ) -> AbstractContextManager[SlotLoadRecord]:
        _check_tier_authority(self, _authority)

        @contextmanager
        def mounted() -> Iterator[SlotLoadRecord]:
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
                    yield SlotLoadRecord(
                        item_id, meta.version, (time.perf_counter() - start) * 1000.0
                    )
            finally:
                del state

        return mounted()

    def _apply_policy(
        self,
        current_step: int,
        *,
        meter: Meter | None,
        protect_ids: Collection[str],
        move: Callable[..., StoreMoveEvent | None],
        _authority: object | None = None,
    ) -> tuple[StoreMoveEvent, ...]:
        """Archive idle items before applying the capacity limit at a nondecreasing step."""
        _check_tier_authority(self, _authority)
        with self._lock:
            _count("current_step", current_step, self._last_policy_step)
            if any(meta.stats.last_used_step > current_step for meta in self._metas.values()):
                raise FormatError("current_step precedes a recorded use")
            try:
                requested_protect_ids = tuple(protect_ids)
            except TypeError as error:
                raise FormatError("protect_ids must be a collection of exact strings") from error
            if any(type(item_id) is not str for item_id in requested_protect_ids):
                raise FormatError("protect_ids must be a collection of exact strings")
            protected = frozenset(requested_protect_ids)
            self._last_policy_step = current_step
            events = []
            # Track moves per phase so callbacks cannot return an item for another move.
            processed_idle: set[str] = set()
            while True:
                candidates = (
                    meta for meta in self._metas.values()
                    if (
                        meta.item_id not in protected
                        and meta.item_id not in processed_idle
                        and meta.layer != "archived"
                        and current_step - meta.stats.last_used_step >= self.policy.archive_after_idle
                    )
                )
                meta = min(
                    candidates,
                    key=lambda candidate: (candidate.stats.last_used_step, candidate.item_id),
                    default=None,
                )
                if meta is None:
                    break
                event = move(meta.item_id, "archived", meter=meter)
                assert event is not None
                events.append(event)
                processed_idle.add(meta.item_id)

            processed_resident: set[str] = set()
            while len(self._resident) > self.policy.k_res:
                candidates = (
                    self._metas[item_id] for item_id in self._resident
                    if (
                        item_id not in protected
                        and item_id not in processed_resident
                    )
                )
                meta = min(
                    candidates,
                    key=lambda candidate: (candidate.stats.last_used_step, candidate.item_id),
                    default=None,
                )
                if meta is None:
                    break
                event = move(meta.item_id, "lowered", meter=meter)
                assert event is not None
                events.append(event)
                processed_resident.add(meta.item_id)
            return tuple(events)

    def apply_policy(
        self, current_step: int, *, meter: Meter | None = None,
        protect_ids: Collection[str] = (), _authority: object | None = None,
    ) -> tuple[StoreMoveEvent, ...]:
        _check_tier_authority(self, _authority)
        if _authority is None:
            return self._apply_policy(
                current_step, meter=meter, protect_ids=protect_ids, move=self.move_layer,
            )

        return self._apply_policy(
            current_step, meter=meter, protect_ids=protect_ids,
            move=partial(self.move_layer, _authority=_authority),
            _authority=_authority,
        )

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
        """Report live current-version bytes, excluding retained archived version history."""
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

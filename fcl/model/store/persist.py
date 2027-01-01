"""Canonical snapshot persistence and store actions."""

from __future__ import annotations

import fcntl
import math
import os
import re
import struct
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import fields
from pathlib import Path
from typing import Any, Iterator
from uuid import uuid4

import torch

from fcl.contracts import canon, protocol
from fcl.contracts.adapter import Meter, StateChange, StateSize
from fcl.contracts.errors import ContractError, FormatError
from fcl.contracts.vocab import ITEM_ID_PATTERN, SHA256_PATTERN, STORE_LAYERS
from fcl.model.contracts.clocks import SleepIndex
from fcl.model.contracts.placement import check_consolidation
from fcl.model.fast.branch import State, tensor_sha256
from fcl.model.store.item import (
    SchemaItem,
    SchemaItemMeta,
    SchemaLineage,
    SchemaStats,
    _canonical_number,
)
from fcl.model.store.store import GENESIS_SHA256, ChainEntry, SchemaStore, verify_chain
from fcl.model.store.tiers import (
    _CREATE_FLAGS,
    _DIR_FLAGS,
    StorePolicy,
    _archive_directory,
    _read_file,
    _regular_file,
    deserialize_branch_bytes,
    serialize_branch_bytes,
)

STORE_STATE_VERSION = "fcl.model.schema-store/v0"
STORE_MANIFEST_NAME = "store_state.json"
_TOP_FIELDS = frozenset({
    "schema_version", "policy", "current_step", "current_sleep_count", "revoked_roots",
    "chain_length", "chain_head_sha256", "chain", "items",
})
_POLICY_FIELDS = frozenset({"k_res", "archive_after_idle"})
_ITEM_FIELDS = frozenset({
    "item_id", "version", "layer", "key", "active_support", "name_counts", "stats",
    "lineage", "payload_bytes", "content_sha256", "tensor_sha256", "file_relpath",
    "file_size_bytes", "file_sha256",
})
_STATS_FIELDS = frozenset({
    "accepted_count", "surprise_mean", "surprise_m2", "last_used_step", "use_count",
})
_LINEAGE_FIELDS = frozenset({
    "origin", "parent_item_id", "parent_version", "prior_versions", "source_root_ids",
    "consolidated_at_count", "revoked", "replaced_by",
})
_CHAIN_FIELDS = frozenset(field.name for field in fields(ChainEntry))


def _path(value: str | os.PathLike, name: str) -> Path:
    try:
        raw = os.fspath(value)
    except (TypeError, ValueError) as error:
        raise FormatError(f"invalid {name}") from error
    if type(raw) is not str:
        raise FormatError(f"{name} must resolve to a plain string path")
    if "\x00" in raw:
        raise FormatError(f"{name} cannot contain an embedded null character")
    try:
        result = Path(raw)
    except (TypeError, ValueError) as error:
        raise FormatError(f"invalid {name}") from error
    if ".." in result.parts:
        raise FormatError(f"{name} cannot contain parent traversal")
    if not result.is_absolute():
        result = Path.cwd() / result
    elif os.name == "posix":
        result = Path("/" + str(result).lstrip("/"))
    return result


def _check_fields(value: Any, fields: frozenset[str], what: str) -> dict[str, Any]:
    if type(value) is not dict or frozenset(value) != fields:
        raise FormatError(f"{what} has an invalid closed field set")
    return value


def _integer(value: Any, what: str, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum:
        raise FormatError(f"{what} must be an integer of at least {minimum}")
    return value


def _finite_number(value: Any, what: str, *, allow_none: bool = False) -> int | float | None:
    if value is None and allow_none:
        return None
    if type(value) not in (int, float):
        suffix = " or null" if allow_none else ""
        raise FormatError(f"{what} must be a finite number{suffix}")
    try:
        converted = float(value)
    except OverflowError as error:
        raise FormatError(f"{what} must be finite") from error
    if not math.isfinite(converted):
        raise FormatError(f"{what} must be finite")
    if type(value) is int and int(converted) != value:
        raise FormatError(f"{what} cannot be represented exactly as a finite float")
    return value


def _string(value: Any, what: str) -> str:
    if type(value) is not str:
        raise FormatError(f"{what} must be a string")
    return value


def _hash(value: Any, what: str) -> str:
    result = _string(value, what)
    if re.fullmatch(SHA256_PATTERN, result) is None:
        raise FormatError(f"{what} must be a lowercase SHA-256 value")
    return result


def _paths_overlap(left: Path, right: Path) -> bool:
    left_real = Path(os.path.realpath(left))
    right_real = Path(os.path.realpath(right))
    return (
        left_real == right_real
        or left_real in right_real.parents
        or right_real in left_real.parents
    )


def _optional_int(value: Any, what: str, minimum: int = 1) -> int | None:
    return None if value is None else _integer(value, what, minimum)


def _optional_string(value: Any, what: str, pattern: str | None = None) -> str | None:
    if value is None:
        return None
    result = _string(value, what)
    if pattern is not None and re.fullmatch(pattern, result) is None:
        raise FormatError(f"invalid {what}")
    return result


def _json_list(value: Any, what: str) -> list[Any]:
    if type(value) is not list:
        raise FormatError(f"{what} must be a JSON array")
    return value


def _item_record(meta: SchemaItemMeta, state: State, data: bytes) -> dict[str, Any]:
    lineage = meta.lineage
    return {
        "item_id": meta.item_id,
        "version": meta.version,
        "layer": meta.layer,
        "key": list(meta.key),
        "active_support": [[path, list(indices)] for path, indices in meta.active_support],
        "name_counts": [[name, count] for name, count in meta.name_counts],
        "stats": {
            "accepted_count": meta.stats.accepted_count,
            "surprise_mean": _canonical_number(meta.stats.surprise_mean),
            "surprise_m2": _canonical_number(meta.stats.surprise_m2),
            "last_used_step": meta.stats.last_used_step,
            "use_count": meta.stats.use_count,
        },
        "lineage": {
            "origin": lineage.origin,
            "parent_item_id": lineage.parent_item_id,
            "parent_version": lineage.parent_version,
            "prior_versions": list(lineage.prior_versions),
            "source_root_ids": list(lineage.source_root_ids),
            "consolidated_at_count": (
                None if lineage.consolidated_at is None else lineage.consolidated_at.count
            ),
            "revoked": lineage.revoked,
            "replaced_by": lineage.replaced_by,
        },
        "payload_bytes": meta.payload_bytes,
        "content_sha256": meta.content_sha256,
        "tensor_sha256": tensor_sha256(state),
        "file_relpath": f"{meta.layer}/{meta.item_id}.v{meta.version}.safetensors",
        "file_size_bytes": len(data),
        "file_sha256": canon.sha256_hex(data),
    }


def _check_sleep_marks(metas: tuple[SchemaItemMeta, ...], now: SleepIndex) -> None:
    for meta in metas:
        if meta.lineage.consolidated_at is None:
            continue
        try:
            check_consolidation(meta.to_placement(), now)
        except ContractError as error:
            raise FormatError("a consolidation mark is later than the effective sleep clock") from error


def save_store(store: SchemaStore, folder: str | os.PathLike) -> Path:
    """Publish a complete snapshot into an absent or empty directory."""
    if not isinstance(store, SchemaStore):
        raise FormatError("save_store requires a SchemaStore")
    target = _path(folder, "snapshot directory")
    with store._lock:
        try:
            overlaps_archive = _paths_overlap(target, Path(store.archive_dir))
        except (OSError, RuntimeError) as error:
            raise FormatError("snapshot and archive directories cannot be resolved") from error
        if overlaps_archive:
            raise FormatError("snapshot and archive directories must not overlap")
        store.verify_chain()
        current_step = store.current_step
        current_sleep = store.current_sleep_index
        if type(current_sleep) is not SleepIndex:
            raise FormatError("current_sleep_index must be SleepIndex")
        metas = store.metas()
        _check_sleep_marks(metas, current_sleep)
        revoked_roots = store.revoked_roots
        _validate_lineage(metas, revoked_roots)
        _publish_snapshot(
            target,
            store,
            metas,
            policy=store.policy,
            current_step=current_step,
            current_sleep=current_sleep,
            revoked_roots=revoked_roots,
            chain=store.chain,
        )
    return target / STORE_MANIFEST_NAME


def _same_inode(directory: int, name: str, identity: tuple[int, int]) -> bool:
    try:
        current = os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return False
    return (current.st_dev, current.st_ino) == identity


def _atomic_write(directory: int, filename: str, data: bytes) -> os.stat_result:
    """Write, fsync, and atomically rename one file in an already-open directory."""
    if type(data) is not bytes:
        raise FormatError("atomic file content must be bytes")
    temporary = f".{filename}.{uuid4().hex}.tmp"
    fd = os.open(temporary, _CREATE_FLAGS, 0o600, dir_fd=directory)
    file_stat = os.fstat(fd)
    identity = (file_stat.st_dev, file_stat.st_ino)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if _exists(directory, filename):
            raise FormatError("snapshot destination already contains a file")
        os.replace(temporary, filename, src_dir_fd=directory, dst_dir_fd=directory)
        return file_stat
    except BaseException:
        for candidate in (temporary, filename):
            with suppress(OSError):
                if _same_inode(directory, candidate, identity):
                    os.unlink(candidate, dir_fd=directory)
        raise


def _exists(directory: int, filename: str) -> bool:
    try:
        os.stat(filename, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return False
    return True


def _publish_snapshot(
    target: Path,
    store: SchemaStore,
    metas: tuple[SchemaItemMeta, ...],
    *,
    policy: StorePolicy,
    current_step: int,
    current_sleep: SleepIndex,
    revoked_roots: frozenset[str],
    chain: tuple[ChainEntry, ...],
) -> None:
    owned_files: list[tuple[int, str, tuple[int, int]]] = []
    owned_dirs: list[tuple[int, str, tuple[int, int]]] = []
    layer_fds: dict[str, int] = {}
    with ExitStack() as stack:
        root = stack.enter_context(_archive_directory(target, create=True))
        fcntl.flock(root, fcntl.LOCK_EX)
        names = set(os.listdir(root))
        if names:
            raise FormatError("snapshot directory must be empty")
        try:
            for layer in STORE_LAYERS:
                os.mkdir(layer, mode=0o700, dir_fd=root)
                directory = os.stat(layer, dir_fd=root, follow_symlinks=False)
                owned_dirs.append((root, layer, (directory.st_dev, directory.st_ino)))
                layer_fd = os.open(layer, _DIR_FLAGS, dir_fd=root)
                layer_fds[layer] = layer_fd
                stack.callback(os.close, layer_fd)
            item_records = []
            for meta in metas:
                state = store._load_branch_for_persistence(meta.item_id)
                data = serialize_branch_bytes(state)
                layer_fd = layer_fds[meta.layer]
                filename = f"{meta.item_id}.v{meta.version}.safetensors"
                result = _atomic_write(layer_fd, filename, data)
                owned_files.append((layer_fd, filename, (result.st_dev, result.st_ino)))
                item_records.append(_item_record(meta, state, data))
                del state, data
            for layer_fd in layer_fds.values():
                os.fsync(layer_fd)
            manifest = {
                "schema_version": STORE_STATE_VERSION,
                "policy": {
                    "k_res": policy.k_res,
                    "archive_after_idle": policy.archive_after_idle,
                },
                "current_step": current_step,
                "current_sleep_count": current_sleep.count,
                "revoked_roots": sorted(revoked_roots),
                "chain_length": len(chain),
                "chain_head_sha256": chain[-1].entry_sha256 if chain else GENESIS_SHA256,
                "chain": [
                    {**entry.hash_payload(), "entry_sha256": entry.entry_sha256}
                    for entry in chain
                ],
                "items": item_records,
            }
            manifest_bytes = canon.json_bytes(manifest) + b"\n"
            result = _atomic_write(root, STORE_MANIFEST_NAME, manifest_bytes)
            owned_files.append((root, STORE_MANIFEST_NAME, (result.st_dev, result.st_ino)))
            os.fsync(root)
        except BaseException:
            for directory, filename, identity in reversed(owned_files):
                with suppress(OSError):
                    if _same_inode(directory, filename, identity):
                        os.unlink(filename, dir_fd=directory)
            for directory, name, identity in reversed(owned_dirs):
                with suppress(OSError):
                    if _same_inode(directory, name, identity):
                        os.rmdir(name, dir_fd=directory)
            with suppress(OSError):
                os.fsync(root)
            raise


def _chain_entry(value: Any, index: int) -> ChainEntry:
    record = _check_fields(value, _CHAIN_FIELDS, f"chain entry {index}")
    converted = dict(record)
    for name in ("before_marks", "after_marks"):
        marks = record[name]
        if marks is None:
            continue
        marks = _json_list(marks, f"chain {name}")
        if len(marks) != 3:
            raise FormatError(f"chain {name} must have three fields")
        converted[name] = tuple(marks)
    for name in ("before_usage", "after_usage"):
        usage = record[name]
        if usage is None:
            continue
        usage = _json_list(usage, f"chain {name}")
        if len(usage) != 2:
            raise FormatError(f"chain {name} must have two fields")
        converted[name] = (
            _integer(usage[0], f"chain {name} use_count"),
            _integer(usage[1], f"chain {name} last_used_step"),
        )
    for name in ("before_source_root_ids", "after_source_root_ids"):
        roots = record[name]
        if roots is None:
            continue
        roots = _json_list(roots, f"chain {name}")
        checked_roots = tuple(_hash(root, f"chain {name} root") for root in roots)
        if checked_roots != tuple(sorted(set(checked_roots))):
            raise FormatError(f"chain {name} must be sorted and unique")
        converted[name] = checked_roots
    return ChainEntry(**converted)


def _key_values(value: Any, item_id: str) -> tuple[float, ...]:
    values = _json_list(value, f"item {item_id} key")
    if not values or any(type(component) is not float for component in values):
        raise FormatError(f"item {item_id} key must contain float32 values")
    checked = []
    try:
        for component in values:
            if not math.isfinite(component):
                raise FormatError(f"item {item_id} key must be finite")
            packed = struct.pack("<f", component)
            roundtrip = struct.unpack("<f", packed)[0]
            if not math.isfinite(roundtrip) or roundtrip != component:
                raise FormatError(f"item {item_id} key does not roundtrip through float32")
            checked.append(component)
    except (OverflowError, struct.error) as error:
        raise FormatError(f"item {item_id} key does not roundtrip through float32") from error
    return tuple(checked)


def _item_record_shape(value: Any, index: int) -> dict[str, Any]:
    record = _check_fields(value, _ITEM_FIELDS, f"item {index}")
    item_id = _string(record["item_id"], "item_id")
    if re.fullmatch(ITEM_ID_PATTERN, item_id) is None:
        raise FormatError("invalid item_id")
    _integer(record["version"], f"item {item_id} version", 1)
    layer = record["layer"]
    if type(layer) is not str or layer not in STORE_LAYERS:
        raise FormatError(f"item {item_id} has an invalid layer")
    key = _key_values(record["key"], item_id)

    support = _json_list(record["active_support"], f"item {item_id} active_support")
    checked_support = []
    for pair in support:
        pair = _json_list(pair, f"item {item_id} support pair")
        if len(pair) != 2 or type(pair[0]) is not str:
            raise FormatError(f"item {item_id} has an invalid active_support pair")
        indices = _json_list(pair[1], f"item {item_id} support indices")
        checked_support.append((pair[0], tuple(_integer(value, "support index") for value in indices)))

    counts = _json_list(record["name_counts"], f"item {item_id} name_counts")
    checked_counts = []
    for pair in counts:
        pair = _json_list(pair, f"item {item_id} name count")
        if len(pair) != 2 or type(pair[0]) is not str:
            raise FormatError(f"item {item_id} has an invalid name count")
        checked_counts.append((pair[0], _integer(pair[1], "name count", 1)))

    stats = _check_fields(record["stats"], _STATS_FIELDS, f"item {item_id} stats")
    _integer(stats["accepted_count"], "accepted_count")
    _finite_number(stats["surprise_mean"], "surprise_mean", allow_none=True)
    surprise_m2 = _finite_number(stats["surprise_m2"], "surprise_m2")
    if surprise_m2 < 0.0:
        raise FormatError("surprise_m2 must be finite and non-negative")
    _integer(stats["last_used_step"], "last_used_step")
    _integer(stats["use_count"], "use_count")

    lineage = _check_fields(record["lineage"], _LINEAGE_FIELDS, f"item {item_id} lineage")
    _string(lineage["origin"], "lineage origin")
    _optional_string(lineage["parent_item_id"], "parent_item_id", ITEM_ID_PATTERN)
    _optional_int(lineage["parent_version"], "parent_version")
    prior = _json_list(lineage["prior_versions"], "prior_versions")
    _integer_values = tuple(_integer(value, "prior_version", 1) for value in prior)
    roots = _json_list(lineage["source_root_ids"], "source_root_ids")
    for root in roots:
        _hash(root, "source_root_id")
    _optional_int(lineage["consolidated_at_count"], "consolidated_at_count")
    if type(lineage["revoked"]) is not bool:
        raise FormatError("revoked must be a boolean")
    _optional_string(lineage["replaced_by"], "replaced_by", ITEM_ID_PATTERN)

    _integer(record["payload_bytes"], "payload_bytes")
    _hash(record["content_sha256"], "content_sha256")
    _hash(record["tensor_sha256"], "tensor_sha256")
    expected_relpath = f"{layer}/{item_id}.v{record['version']}.safetensors"
    relpath = _string(record["file_relpath"], "file_relpath")
    if relpath != expected_relpath:
        raise FormatError(f"item {item_id} has a non-canonical file_relpath")
    _integer(record["file_size_bytes"], "file_size_bytes", 1)
    _hash(record["file_sha256"], "file_sha256")
    return {
        **record,
        "key": key,
        "active_support": tuple(checked_support),
        "name_counts": tuple(checked_counts),
        "stats": dict(stats),
        "lineage": dict(lineage),
        "prior_versions_checked": _integer_values,
    }


def _meta(record: dict[str, Any]) -> SchemaItemMeta:
    stats = SchemaStats(**record["stats"])
    lineage_record = dict(record["lineage"])
    consolidated_at_count = lineage_record.pop("consolidated_at_count")
    lineage_record["prior_versions"] = record["prior_versions_checked"]
    lineage_record["source_root_ids"] = tuple(lineage_record["source_root_ids"])
    lineage = SchemaLineage(
        consolidated_at=(
            None if consolidated_at_count is None else SleepIndex(consolidated_at_count)
        ),
        **lineage_record,
    )
    return SchemaItemMeta(
        item_id=record["item_id"],
        version=record["version"],
        layer=record["layer"],
        key=record["key"],
        active_support=record["active_support"],
        name_counts=record["name_counts"],
        stats=stats,
        lineage=lineage,
        payload_bytes=record["payload_bytes"],
        content_sha256=record["content_sha256"],
    )


def _validate_lineage(metas: tuple[SchemaItemMeta, ...], revoked_roots: frozenset[str]) -> None:
    by_id = {meta.item_id: meta for meta in metas}
    children: dict[str, list[str]] = {}
    for meta in metas:
        lineage = meta.lineage
        parent_id = lineage.parent_item_id
        if lineage.origin == "child":
            if parent_id not in by_id:
                raise FormatError("lineage references a missing parent")
            parent = by_id[parent_id]
            if parent.version != lineage.parent_version:
                raise FormatError("lineage parent_version does not match the parent's current version")
            if parent.lineage.consolidated_at is None:
                raise FormatError("lineage child references an unconsolidated parent")
            if parent.lineage.replaced_by != meta.item_id:
                raise FormatError("lineage parent replacement is not reciprocal")
            children.setdefault(parent_id, []).append(meta.item_id)
        elif parent_id is not None or lineage.parent_version is not None:
            raise FormatError("lineage has parent fields outside a child item")
        if lineage.replaced_by is not None:
            child = by_id.get(lineage.replaced_by)
            if (
                child is None or child.lineage.origin != "child"
                or child.lineage.parent_item_id != meta.item_id
                or child.lineage.parent_version != meta.version
            ):
                raise FormatError("lineage replacement does not point back to its child")
    if any(len(values) != 1 for values in children.values()):
        raise FormatError("lineage parent has more than one child")

    visited: set[str] = set()
    for item_id in by_id:
        path: set[str] = set()
        current: str | None = item_id
        while current is not None and current not in visited:
            if current in path:
                raise FormatError("lineage contains a cycle")
            path.add(current)
            current = by_id[current].lineage.parent_item_id
        visited.update(path)

    frontier = [
        meta.item_id
        for meta in metas
        if meta.lineage.revoked or set(meta.lineage.source_root_ids).intersection(revoked_roots)
    ]
    revoked_closure = set(frontier)
    while frontier:
        parent_id = frontier.pop()
        for child_id in children.get(parent_id, ()):
            if child_id not in revoked_closure:
                revoked_closure.add(child_id)
                frontier.append(child_id)
    for meta in metas:
        if meta.lineage.revoked != (meta.item_id in revoked_closure):
            raise FormatError("lineage revoked flags do not match revoked-root closure")
        if meta.lineage.revoked and meta.layer != "archived":
            raise FormatError("lineage revoked entries must be archived")


def _check_uniform_key_dimension(metas: tuple[SchemaItemMeta, ...]) -> None:
    if len({len(meta.key) for meta in metas}) > 1:
        raise FormatError("schema-store key dimensions must be uniform")


def _root_entries(root: int) -> tuple[str, ...]:
    try:
        return tuple(os.listdir(root))
    except OSError as error:
        raise FormatError("snapshot directory cannot be listed") from error


@contextmanager
def _open_layer(root: int, layer: str) -> Iterator[int]:
    try:
        directory = os.open(layer, _DIR_FLAGS, dir_fd=root)
    except OSError as error:
        raise FormatError(f"{layer} is not a safe layer directory") from error
    try:
        yield directory
    finally:
        os.close(directory)


def _read_manifest(root: int) -> dict[str, Any]:
    try:
        raw = _read_file(root, STORE_MANIFEST_NAME)
    except (OSError, FormatError) as error:
        raise FormatError("snapshot manifest is missing or is not a regular file") from error
    return _check_fields(canon.parse_json(raw), _TOP_FIELDS, "snapshot manifest")


def _archive_target(source: Path, value: str | os.PathLike) -> Path:
    target = _path(value, "archive directory")
    if _paths_overlap(source, target):
        raise FormatError("snapshot and archive directories must not overlap")
    return target


def load_store(
    folder: str | os.PathLike,
    device: str | torch.device = "cpu",
    *,
    archive_dir: str | os.PathLike,
    now_sleep: SleepIndex | None = None,
) -> SchemaStore:
    """Validate a snapshot fully before installing archived payloads into a fresh store."""
    source = _path(folder, "snapshot directory")
    archive = _archive_target(source, archive_dir)
    if type(device) not in (str, torch.device):
        raise FormatError("device must be a valid torch device")
    try:
        # TieredStore owns CPU-canonical payloads. Attachment places mounted copies.
        torch.device(device)
    except (TypeError, ValueError, RuntimeError) as error:
        raise FormatError("device must be a valid torch device") from error
    if type(now_sleep) not in (SleepIndex, type(None)):
        raise FormatError("now_sleep must be SleepIndex or None")

    with _archive_directory(source) as root:
        manifest = _read_manifest(root)
        if type(manifest["schema_version"]) is not str or manifest["schema_version"] != STORE_STATE_VERSION:
            raise FormatError("snapshot schema_version is not supported")
        policy_record = _check_fields(manifest["policy"], _POLICY_FIELDS, "store policy")
        policy = StorePolicy(**policy_record)
        current_step = _integer(manifest["current_step"], "current_step")
        current_sleep_count = _integer(manifest["current_sleep_count"], "current_sleep_count")
        saved_sleep = SleepIndex(current_sleep_count)

        revoked_values = _json_list(manifest["revoked_roots"], "revoked_roots")
        revoked_roots_list = tuple(_hash(value, "revoked root") for value in revoked_values)
        if tuple(sorted(set(revoked_roots_list))) != revoked_roots_list:
            raise FormatError("revoked_roots must be sorted and unique")
        revoked_roots = frozenset(revoked_roots_list)

        chain_values = _json_list(manifest["chain"], "chain")
        chain_length = _integer(manifest["chain_length"], "chain_length")
        if chain_length != len(chain_values):
            raise FormatError("chain_length does not match the chain")
        chain = tuple(_chain_entry(value, index) for index, value in enumerate(chain_values, 1))
        chain_head = _hash(manifest["chain_head_sha256"], "chain_head_sha256")
        expected_head = chain[-1].entry_sha256 if chain else GENESIS_SHA256
        if chain_head != expected_head:
            raise FormatError("chain head hash does not match the final entry")

        item_values = _json_list(manifest["items"], "items")
        checked_items = tuple(_item_record_shape(value, index) for index, value in enumerate(item_values, 1))
        ids = tuple(item["item_id"] for item in checked_items)
        if len(set(ids)) != len(ids):
            raise FormatError("snapshot contains duplicate item IDs")
        if ids != tuple(sorted(ids)):
            raise FormatError("snapshot items must be sorted by item_id")
        relpaths = tuple(item["file_relpath"] for item in checked_items)
        if len(set(relpaths)) != len(relpaths):
            raise FormatError("snapshot contains duplicate file paths")
        expected_root = {STORE_MANIFEST_NAME, *STORE_LAYERS}
        if set(_root_entries(root)) != expected_root:
            raise FormatError("snapshot has missing or extra root paths")

        metas = tuple(_meta(item) for item in checked_items)
        _check_uniform_key_dimension(metas)
        _validate_lineage(metas, revoked_roots)
        effective_sleep = saved_sleep if now_sleep is None else now_sleep
        if effective_sleep.count < saved_sleep.count:
            raise FormatError("now_sleep precedes the saved sleep clock")
        _check_sleep_marks(metas, saved_sleep)
        _check_sleep_marks(metas, effective_sleep)
        if any(meta.stats.last_used_step > current_step for meta in metas):
            raise FormatError("current_step precedes a recorded use")
        verify_chain(chain, {meta.item_id: meta for meta in metas}, revoked_roots)
        if chain and current_step < chain[-1].step:
            raise FormatError("current_step precedes the chain head")

        expected_by_layer: dict[str, set[str]] = {layer: set() for layer in STORE_LAYERS}
        for item in checked_items:
            expected_by_layer[item["layer"]].add(item["file_relpath"].split("/", 1)[1])
        for layer in STORE_LAYERS:
            with _open_layer(root, layer) as layer_dir:
                if set(_root_entries(layer_dir)) != expected_by_layer[layer]:
                    raise FormatError(f"{layer} contains missing or extra payload files")

        items: list[SchemaItem] = []
        for meta, item in zip(metas, checked_items, strict=True):
            layer, filename = item["file_relpath"].split("/", 1)
            with _open_layer(root, layer) as layer_dir:
                try:
                    file_stat = _regular_file(layer_dir, filename)
                    raw = _read_file(layer_dir, filename)
                except (OSError, FormatError) as error:
                    raise FormatError(f"item {meta.item_id} payload is not a regular file") from error
            if file_stat.st_size != item["file_size_bytes"] or len(raw) != item["file_size_bytes"]:
                raise FormatError(f"item {meta.item_id} raw file length does not match")
            if canon.sha256_hex(raw) != item["file_sha256"]:
                raise FormatError(f"item {meta.item_id} raw file SHA-256 does not match")
            branch = deserialize_branch_bytes(raw)
            if tensor_sha256(branch) != item["tensor_sha256"]:
                raise FormatError(f"item {meta.item_id} tensor SHA-256 does not match")
            items.append(SchemaItem.from_meta(meta, branch))

        with _archive_directory(archive, create=True) as destination:
            fcntl.flock(destination, fcntl.LOCK_EX)
            if _root_entries(destination):
                raise FormatError("archive directory must be empty")
            return SchemaStore._from_validated(
                archive,
                policy,
                items=tuple(items),
                current_step=current_step,
                current_sleep_index=effective_sleep,
                revoked_roots=revoked_roots,
                chain=chain,
            )


def _summary(meta: SchemaItemMeta, *, extended: bool = False) -> dict[str, Any]:
    lineage = meta.lineage
    summary = {
        "item_id": meta.item_id,
        "version": meta.version,
        "layer": meta.layer,
        "content_sha256": meta.content_sha256,
        "payload_bytes": meta.payload_bytes,
        "label": meta.label,
        "consolidated_at": None if lineage.consolidated_at is None else lineage.consolidated_at.count,
        "revoked": lineage.revoked,
        "replaced_by": lineage.replaced_by,
        "use_count": meta.stats.use_count,
        "last_used_step": meta.stats.last_used_step,
    }
    if extended:
        summary.update({
            "names": list(meta.names),
            "source_root_ids": list(lineage.source_root_ids),
            "parent_item_id": lineage.parent_item_id,
            "parent_version": lineage.parent_version,
            "prior_versions": list(lineage.prior_versions),
        })
    return summary


def handle_store_action(
    store: SchemaStore,
    action: str,
    item_id: str | None = None,
    *,
    meter: Meter | None = None,
    step: int | None = None,
    extra_state_bytes: int = 0,
) -> tuple[tuple[dict[str, Any], ...], StateChange]:
    """Run one protocol store action and return summaries with the resulting size."""
    if not isinstance(store, SchemaStore):
        raise FormatError("handle_store_action requires a SchemaStore")
    if type(action) is not str or action not in protocol.STORE_ACTIONS:
        raise FormatError("unknown store action")
    _integer(extra_state_bytes, "extra_state_bytes")
    with store._lock:
        if step is not None:
            store._validated_step(step)
        if action == "ls":
            if item_id is not None:
                raise FormatError("ls does not take an item_id")
            items = tuple(_summary(meta) for meta in store.metas())
        else:
            if type(item_id) is not str or re.fullmatch(ITEM_ID_PATTERN, item_id) is None:
                raise FormatError(f"{action} requires a valid item_id")
            meta = store.get_meta(item_id)
            if action == "show":
                items = (_summary(meta, extended=True),)
            else:
                if action == "offload":
                    if meta.layer == "resident":
                        store.move_layer(item_id, "lowered", step=step, meter=meter)
                else:
                    if meta.lineage.revoked:
                        raise FormatError("a revoked schema item cannot be loaded")
                    if meta.layer != "resident":
                        with store._transaction():
                            store.move_layer(item_id, "resident", step=step, meter=meter)
                            if store.layer_counts()["resident"] > store.policy.k_res:
                                store.apply_policy(store.current_step, meter=meter, protect_ids=(item_id,))
                items = (_summary(store.get_meta(item_id)),)

        size = StateSize(
            state_bytes=store.total_payload_bytes + extra_state_bytes,
            index_items=store.item_count,
            store_bytes=store.store_bytes_by_layer(),
        )
        return items, StateChange(size=size)


__all__ = (
    "STORE_MANIFEST_NAME",
    "STORE_STATE_VERSION",
    "handle_store_action",
    "load_store",
    "save_store",
)

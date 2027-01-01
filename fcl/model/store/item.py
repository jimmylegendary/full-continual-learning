"""Schema item content, operational marks, and isolated branch tensors."""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from typing import TypedDict, Unpack

import torch

from fcl.contracts import canon
from fcl.contracts.errors import FormatError
from fcl.contracts.vocab import ITEM_ID_PATTERN, SHA256_PATTERN, STORE_LAYERS
from fcl.model.contracts.clocks import SleepIndex
from fcl.model.contracts.placement import Placement
from fcl.model.fast.branch import RANK, State
from fcl.model.store.extract import ActiveSupport, NameCounts, _check_name_counts, dominant_label

_CONTENT_SCHEMA = "fcl.model.store-item-content/v0"
_SUPPORT_LIMIT = 64


def _count(name: str, value: object, minimum: int = 0) -> None:
    if type(value) is not int or value < minimum:
        raise FormatError(f"{name} must be an integer of at least {minimum}")


def _finite_float(name: str, value: object) -> float:
    if type(value) not in (float, int):
        raise FormatError(f"{name} must be a finite real number")
    try:
        number = float(value)
    except OverflowError as error:
        raise FormatError(f"{name} must be a finite real number") from error
    if not math.isfinite(number):
        raise FormatError(f"{name} must be a finite real number")
    return number


def _quotient(value: float, count: int) -> float:
    try:
        return value / count
    except OverflowError:
        # Counts can be larger than the largest finite float.
        numerator, denominator = value.as_integer_ratio()
        return numerator / (denominator * count)


@dataclass(frozen=True)
class SchemaStats:
    accepted_count: int = 0
    surprise_mean: float | None = None
    surprise_m2: float = 0.0
    last_used_step: int = 0
    use_count: int = 0

    def __post_init__(self) -> None:
        _count("accepted_count", self.accepted_count)
        _count("last_used_step", self.last_used_step)
        _count("use_count", self.use_count)
        m2 = _finite_float("surprise_m2", self.surprise_m2)
        if m2 < 0 or (self.accepted_count < 2 and m2 != 0):
            raise FormatError("surprise_m2 is inconsistent with accepted_count")
        object.__setattr__(self, "surprise_m2", m2)
        if self.accepted_count == 0:
            if self.surprise_mean is not None:
                raise FormatError("surprise_mean must be absent before the first sample")
        else:
            mean = _finite_float("surprise_mean", self.surprise_mean)
            object.__setattr__(self, "surprise_mean", mean)

    @property
    def surprise_std(self) -> float | None:
        if self.accepted_count < 2:
            return None
        return math.sqrt(_quotient(self.surprise_m2, self.accepted_count - 1))

    def welford_update(self, value: float, *, step: int) -> SchemaStats:
        """Accept one sample and advance the last-used step."""
        value = _finite_float("surprise", value)
        _count("step", step, self.last_used_step)
        count = self.accepted_count + 1
        if self.surprise_mean is None:
            return replace(self, accepted_count=count, surprise_mean=value, last_used_step=step)
        delta = _finite_float("surprise difference", value - self.surprise_mean)
        mean = self.surprise_mean + _quotient(delta, count)
        m2 = self.surprise_m2 + delta * (value - mean)
        return replace(self, accepted_count=count, surprise_mean=mean, surprise_m2=m2, last_used_step=step)

    def effective_surprise_stats(
        self, default_mean: float, default_std: float, *, n_min: int = 5
    ) -> tuple[float, float]:
        """Use the defaults until the requested number of samples is available."""
        _count("n_min", n_min, 2)
        default_mean = _finite_float("default_mean", default_mean)
        default_std = _finite_float("default_std", default_std)
        if default_std < 0:
            raise FormatError("default_std must be non-negative")
        if self.accepted_count < n_min:
            return default_mean, default_std
        mean, std = self.surprise_mean, self.surprise_std
        assert mean is not None and std is not None
        return mean, std


def _check_text(name: str, value: object, pattern: str) -> None:
    if type(value) is not str or not re.fullmatch(pattern, value):
        raise FormatError(f"invalid {name}")


@dataclass(frozen=True)
class SchemaLineage:
    origin: str = "formation"
    parent_item_id: str | None = None
    parent_version: int | None = None
    prior_versions: tuple[int, ...] = ()
    source_root_ids: tuple[str, ...] = ()
    consolidated_at: SleepIndex | None = None
    revoked: bool = False
    replaced_by: str | None = None

    def __post_init__(self) -> None:
        if type(self.origin) is not str or self.origin not in ("formation", "script_reply", "child"):
            raise FormatError("invalid lineage origin")
        if self.origin == "child":
            _check_text("parent_item_id", self.parent_item_id, ITEM_ID_PATTERN)
            _count("parent_version", self.parent_version, 1)
        elif self.parent_item_id is not None or self.parent_version is not None:
            raise FormatError("only child items have a parent")

        if not isinstance(self.prior_versions, tuple):
            raise FormatError("prior_versions must be a tuple")
        previous_version = 0
        for version in self.prior_versions:
            _count("prior version", version, previous_version + 1)
            previous_version = version

        if not isinstance(self.source_root_ids, tuple):
            raise FormatError("source_root_ids must be a tuple")
        previous_root = ""
        for root in self.source_root_ids:
            _check_text("source root ID", root, SHA256_PATTERN)
            if root <= previous_root:
                raise FormatError("source_root_ids must be sorted and unique")
            previous_root = root

        if self.consolidated_at is not None and (
            type(self.consolidated_at) is not SleepIndex or self.consolidated_at.count < 1
        ):
            raise FormatError("consolidated_at must be a SleepIndex of at least 1")
        if type(self.revoked) is not bool:
            raise FormatError("revoked must be a boolean")
        if self.replaced_by is not None:
            _check_text("replaced_by", self.replaced_by, ITEM_ID_PATTERN)


def _check_item_fields(item_id: str, version: int, stats: SchemaStats, lineage: SchemaLineage) -> None:
    _check_text("item_id", item_id, ITEM_ID_PATTERN)
    _count("version", version, 1)
    if type(stats) is not SchemaStats or type(lineage) is not SchemaLineage:
        raise FormatError("item requires SchemaStats and SchemaLineage")
    if item_id in (lineage.parent_item_id, lineage.replaced_by):
        raise FormatError("an item cannot be its own parent or replacement")
    if lineage.prior_versions and lineage.prior_versions[-1] >= version:
        raise FormatError("prior_versions must precede the item's version")


def _check_path(path: str) -> None:
    if type(path) is not str or not path.strip():
        raise FormatError("module paths must be non-empty strings")
    try:
        path.encode("utf-8")
    except UnicodeEncodeError as error:
        raise FormatError("module paths must be valid Unicode text") from error


def _support(entries: ActiveSupport | Mapping[str, tuple[int, ...]]) -> ActiveSupport:
    if isinstance(entries, Mapping):
        for path in entries:
            _check_path(path)
        entries = tuple(sorted(entries.items()))
    if not isinstance(entries, tuple) or not entries:
        raise FormatError("active_support must contain projection paths and indices")
    previous = ""
    for pair in entries:
        if not isinstance(pair, tuple) or len(pair) != 2:
            raise FormatError("active_support must contain (path, indices) pairs")
        path, indices = pair
        _check_path(path)
        if path <= previous:
            raise FormatError("active_support paths must be sorted and unique")
        if not isinstance(indices, tuple) or not 1 <= len(indices) <= _SUPPORT_LIMIT:
            raise FormatError("active_support must contain 1 to 64 indices per path")
        for index in indices:
            _count("support index", index)
        if len(set(indices)) != len(indices):
            raise FormatError("active_support indices must be unique within each path")
        previous = path
    return entries


def _float32_tensor(tensor: torch.Tensor) -> bool:
    return (
        isinstance(tensor, torch.Tensor)
        and tensor.dtype == torch.float32
        and tensor.layout == torch.strided
        and tensor.device.type != "meta"
        and not tensor.is_nested
        and not torch.nn.parameter.is_lazy(tensor)
    )


def _key_tensor(key: torch.Tensor) -> torch.Tensor:
    if not _float32_tensor(key) or key.ndim != 1 or not key.numel():
        raise FormatError("key must be a one-dimensional float32 unit vector")
    key = _copy_tensor(key)
    norm = torch.linalg.vector_norm(key).item()
    if not math.isfinite(norm) or norm <= 1e-12 or abs(norm - 1.0) > 1e-4:
        raise FormatError("key must be a finite unit vector")
    return key


def _matrices(state: State, *, copy: bool = False) -> Iterator[tuple[str, tuple[torch.Tensor, torch.Tensor]]]:
    if not isinstance(state, Mapping) or not state:
        raise FormatError("branch must be a non-empty mapping of projection paths")
    for path in state:
        _check_path(path)
    for path in sorted(state):
        pair = state[path]
        if not isinstance(pair, tuple) or len(pair) != 2:
            raise FormatError(f"branch at {path} must contain an (A, B) tensor pair")
        a, b = pair
        if (
            not _float32_tensor(a) or not _float32_tensor(b)
            or a.ndim != 2 or b.ndim != 2
            or a.shape[0] != RANK or b.shape[1] != RANK
        ):
            raise FormatError(f"branch at {path} must contain float32 rank-{RANK} matrices")
        if copy:
            a, b = _copy_tensor(a), _copy_tensor(b)
        if not bool(torch.isfinite(a).all()) or not bool(torch.isfinite(b).all()):
            raise FormatError(f"branch at {path} must be finite")
        yield path, (a, b)


def _copy_tensor(tensor: torch.Tensor) -> torch.Tensor:
    return tensor.detach().cpu().contiguous().clone()


def clone_state(state: State) -> State:
    """Validate and copy each branch tensor into independent contiguous CPU storage."""
    return dict(_matrices(state, copy=True))


def _payload_bytes(branch: State) -> int:
    return sum(tensor.numel() * tensor.element_size() for pair in branch.values() for tensor in pair)


def item_payload_bytes(branch: State) -> int:
    """Return the branch's logical tensor bytes."""
    return _payload_bytes(dict(_matrices(branch)))


def _float32_le(tensor: torch.Tensor) -> bytes:
    array = tensor.detach().cpu().contiguous().resolve_neg().numpy()
    return array.astype("<f4", copy=False).tobytes()


def _canonical_number(value: float | None) -> int | float | None:
    # An integral float can have a short decimal spelling that differs from its exact integer.
    return int(value) if value is not None and value.is_integer() else value


def _content_hash(
    item_id: str,
    version: int,
    key: torch.Tensor,
    support: ActiveSupport,
    name_counts: NameCounts,
    branch: State,
    stats: SchemaStats,
    lineage: SchemaLineage,
) -> str:
    _check_item_fields(item_id, version, stats, lineage)
    _check_name_counts(name_counts)
    if branch.keys() != {path for path, _ in support}:
        raise FormatError("active_support must cover the branch's projection paths")
    for path, indices in support:
        expected = min(_SUPPORT_LIMIT, branch[path][0].shape[1])
        if len(indices) != expected:
            raise FormatError(f"active_support must contain {expected} indices at {path}")
        if max(indices) >= branch[path][0].shape[1]:
            raise FormatError(f"support index is out of range at {path}")

    matrices = []
    for path, (a, b) in sorted(branch.items()):
        digest = hashlib.sha256(_float32_le(a))
        digest.update(_float32_le(b))
        matrices.append({
            "path": path,
            "a_shape": list(a.shape),
            "b_shape": list(b.shape),
            "dtype": str(a.dtype).removeprefix("torch."),
            "sha256": digest.hexdigest(),
        })
    return canon.hash_obj({
        "schema": _CONTENT_SCHEMA,
        "item_id": item_id,
        "version": version,
        "key": {"sha256": canon.sha256_hex(_float32_le(key)), "length": key.numel()},
        "active_support": {path: list(indices) for path, indices in support},
        "name_counts": [list(pair) for pair in name_counts],
        "branch": matrices,
        "accepted_count": stats.accepted_count,
        "surprise_mean": _canonical_number(stats.surprise_mean),
        "surprise_m2": _canonical_number(stats.surprise_m2),
        "origin": lineage.origin,
        "parent_item_id": lineage.parent_item_id,
        "parent_version": lineage.parent_version,
        "prior_versions": list(lineage.prior_versions),
        "source_root_ids": list(lineage.source_root_ids),
    })


def compute_content_sha256(
    *,
    item_id: str,
    version: int,
    key: torch.Tensor,
    active_support: ActiveSupport | Mapping[str, tuple[int, ...]],
    name_counts: NameCounts,
    branch: State,
    stats: SchemaStats,
    lineage: SchemaLineage,
) -> str:
    """Hash the versioned item content using canonical values and float32 bytes."""
    return _content_hash(
        item_id, version, _key_tensor(key), _support(active_support),
        name_counts, dict(_matrices(branch)), stats, lineage,
    )


class _Marks(TypedDict, total=False):
    consolidated_at: SleepIndex | None
    revoked: bool
    replaced_by: str | None


@dataclass(frozen=True, kw_only=True)
class SchemaItemMeta:
    """Tensor-free index entry. The key is stored as an immutable tuple of float32 values."""

    item_id: str
    version: int
    layer: str
    key: tuple[float, ...]
    active_support: ActiveSupport
    name_counts: NameCounts
    stats: SchemaStats
    lineage: SchemaLineage
    payload_bytes: int
    content_sha256: str

    def __post_init__(self) -> None:
        _check_item_fields(self.item_id, self.version, self.stats, self.lineage)
        if type(self.layer) is not str or self.layer not in STORE_LAYERS:
            raise FormatError("invalid store layer")
        _count("payload_bytes", self.payload_bytes)
        _check_text("content_sha256", self.content_sha256, SHA256_PATTERN)
        _check_name_counts(self.name_counts)
        object.__setattr__(self, "active_support", _support(self.active_support))
        if not isinstance(self.key, tuple):
            raise FormatError("metadata key must be a tuple of float32 values")
        components = tuple(_finite_float("key component", value) for value in self.key)
        key = _key_tensor(torch.tensor(components, dtype=torch.float32, device="cpu"))
        object.__setattr__(self, "key", tuple(key.tolist()))

    def key_tensor(self) -> torch.Tensor:
        """Return a fresh float32 tensor for the key."""
        return torch.tensor(self.key, dtype=torch.float32, device="cpu")

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(name for name, _ in self.name_counts)

    @property
    def label(self) -> str | None:
        return dominant_label(self.name_counts)

    def to_placement(self) -> Placement:
        return Placement(
            item_id=self.item_id,
            version=self.version,
            content_sha256=self.content_sha256,
            layer=self.layer,
            consolidated_at=self.lineage.consolidated_at,
        )

    def with_layer(self, layer: str) -> SchemaItemMeta:
        return replace(self, layer=layer)

    def with_marks(self, **marks: Unpack[_Marks]) -> SchemaItemMeta:
        if marks.keys() - {"consolidated_at", "revoked", "replaced_by"}:
            raise FormatError("unknown operational mark")
        return replace(self, lineage=replace(self.lineage, **marks))

    def with_stats_usage(self, last_used_step: int, use_count: int) -> SchemaItemMeta:
        return replace(self, stats=replace(self.stats, last_used_step=last_used_step, use_count=use_count))


@dataclass(frozen=True, init=False)
class SchemaItem:
    """A verified metadata entry with a privately owned branch."""

    meta: SchemaItemMeta
    __branch: State = field(repr=False, compare=False)

    def __init__(
        self,
        *,
        item_id: str,
        version: int,
        layer: str,
        key: torch.Tensor,
        active_support: ActiveSupport | Mapping[str, tuple[int, ...]],
        name_counts: NameCounts,
        stats: SchemaStats,
        lineage: SchemaLineage,
        branch: State,
        payload_bytes: int | None = None,
        content_sha256: str | None = None,
    ) -> None:
        owned = clone_state(branch)
        checked_key = _key_tensor(key)
        support = _support(active_support)
        size = _payload_bytes(owned)
        digest = _content_hash(item_id, version, checked_key, support, name_counts, owned, stats, lineage)
        if payload_bytes is not None:
            _count("payload_bytes", payload_bytes)
            if payload_bytes != size:
                raise FormatError("payload_bytes disagrees with the branch")
        if content_sha256 is not None:
            _check_text("content_sha256", content_sha256, SHA256_PATTERN)
            if content_sha256 != digest:
                raise FormatError("content_sha256 disagrees with the item content")
        meta = SchemaItemMeta(
            item_id=item_id, version=version, layer=layer, key=tuple(checked_key.tolist()),
            active_support=support, name_counts=name_counts, stats=stats, lineage=lineage,
            payload_bytes=size, content_sha256=digest,
        )
        object.__setattr__(self, "meta", meta)
        object.__setattr__(self, "_SchemaItem__branch", owned)

    @classmethod
    def from_meta(cls, meta: SchemaItemMeta, branch: State) -> SchemaItem:
        """Reconstitute an item and verify the supplied payload size and content hash."""
        if type(meta) is not SchemaItemMeta:
            raise FormatError("item requires SchemaItemMeta")
        return cls(
            item_id=meta.item_id, version=meta.version, layer=meta.layer, key=meta.key_tensor(),
            active_support=meta.active_support, name_counts=meta.name_counts, stats=meta.stats,
            lineage=meta.lineage, branch=branch, payload_bytes=meta.payload_bytes,
            content_sha256=meta.content_sha256,
        )

    @property
    def key(self) -> torch.Tensor:
        return self.meta.key_tensor()

    @property
    def item_id(self) -> str:
        return self.meta.item_id

    @property
    def version(self) -> int:
        return self.meta.version

    @property
    def layer(self) -> str:
        return self.meta.layer

    @property
    def active_support(self) -> ActiveSupport:
        return self.meta.active_support

    @property
    def name_counts(self) -> NameCounts:
        return self.meta.name_counts

    @property
    def names(self) -> tuple[str, ...]:
        return self.meta.names

    @property
    def label(self) -> str | None:
        return self.meta.label

    @property
    def stats(self) -> SchemaStats:
        return self.meta.stats

    @property
    def lineage(self) -> SchemaLineage:
        return self.meta.lineage

    @property
    def payload_bytes(self) -> int:
        return self.meta.payload_bytes

    @property
    def content_sha256(self) -> str:
        return self.meta.content_sha256

    def branch(self) -> State:
        """Return a fresh tensor copy of the branch."""
        return {path: (_copy_tensor(a), _copy_tensor(b)) for path, (a, b) in self.__branch.items()}

    def to_placement(self) -> Placement:
        return self.meta.to_placement()

    def _with_meta(self, meta: SchemaItemMeta) -> SchemaItem:
        item = object.__new__(type(self))
        object.__setattr__(item, "meta", meta)
        object.__setattr__(item, "_SchemaItem__branch", self.__branch)
        return item

    def with_layer(self, layer: str) -> SchemaItem:
        return self._with_meta(self.meta.with_layer(layer))

    def with_marks(self, **marks: Unpack[_Marks]) -> SchemaItem:
        return self._with_meta(self.meta.with_marks(**marks))

    def with_stats_usage(self, last_used_step: int, use_count: int) -> SchemaItem:
        return self._with_meta(self.meta.with_stats_usage(last_used_step, use_count))

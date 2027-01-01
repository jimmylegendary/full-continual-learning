"""Immutable records and deterministic persistence for the np0 arm."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from fcl.bench.arms.rag import _tokens
from fcl.contracts.adapter import GENERATED_TEXT_TRIMS, GeneratedText, SourcePiece, StateSize, digest_state
from fcl.contracts.canon import hash_obj, json_bytes, parse_json
from fcl.contracts.errors import FormatError

STATE_SCHEMA_VERSION = "fcl.np0-state/v1"
_SCHEMA_ID_TYPE = "fcl.np0-schema-id/v1"
_ACTIONS = frozenset({"hold", "create", "read", "update", "branch"})
_PIECE_FIELDS = frozenset({"root_id", "kind", "text", "piece_id", "session", "seq"})
_STATE_FIELDS = frozenset({"schema_version", "episodes", "schemas", "active_heads", "memberships"})
_EPISODE_FIELDS = frozenset({"root_id", "source_root_ids", "action", "schema_key"})
_SCHEMA_FIELDS = frozenset(
    {
        "schema_id", "version", "creation_root_id", "parent", "conditions", "relations",
        "exceptions", "lexical_keys", "source_root_ids", "abstraction",
    }
)
_KEY_FIELDS = frozenset({"schema_id", "version"})
_ABSTRACTION_FIELDS = frozenset({"text", "root_ids", "generation_index", "trim"})
_HEAD_FIELDS = frozenset({"schema_id", "version"})
_MEMBERSHIP_FIELDS = frozenset({"schema_id", "root_ids"})


def _bad(message: str) -> None:
    raise FormatError(message)


def _is_sha256(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def _strings(value: Any, what: str) -> tuple[str, ...]:
    if isinstance(value, (str, bytes, bytearray)) or not isinstance(value, Sequence):
        _bad(f"{what} must be a string sequence")
    result = tuple(value)
    if not all(isinstance(item, str) for item in result):
        _bad(f"{what} must contain only strings")
    return result


def _positive_int(value: Any, what: str) -> int:
    if type(value) is not int or value <= 0:
        _bad(f"{what} must be a positive integer")
    return value


def _closed(value: Any, fields: frozenset[str], what: str) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != fields:
        _bad(f"{what} must have exactly its defined fields")
    return value


@dataclass(frozen=True, order=True)
class SchemaKey:
    """The immutable key of one schema version."""

    schema_id: str
    version: int

    def __post_init__(self) -> None:
        if not _is_sha256(self.schema_id):
            _bad("schema_id must be a lowercase SHA-256 digest")
        _positive_int(self.version, "schema version")


@dataclass(frozen=True)
class EpisodeRecord:
    """The single processing result attached to one source piece."""

    root_id: str
    source_root_ids: tuple[str, ...]
    action: str
    schema_key: SchemaKey | None

    def __post_init__(self) -> None:
        object.__setattr__(self, "source_root_ids", _strings(self.source_root_ids, "episode roots"))


def _copy_generated(value: Any) -> GeneratedText:
    if not isinstance(value, GeneratedText) or not isinstance(value.text, str):
        _bad("schema abstraction must be GeneratedText with string text")
    roots = _strings(value.root_ids, "abstraction roots")
    if value.generation_index is not None:
        _positive_int(value.generation_index, "generation_index")
    if value.trim not in GENERATED_TEXT_TRIMS:
        _bad("abstraction trim is invalid")
    return GeneratedText(value.text, roots, generation_index=value.generation_index, trim=value.trim)


@dataclass(frozen=True)
class SchemaRecord:
    """One immutable schema version and its evidence provenance."""

    schema_id: str
    version: int
    creation_root_id: str
    parent: SchemaKey | None
    conditions: tuple[str, ...]
    relations: tuple[str, ...]
    exceptions: tuple[str, ...]
    lexical_keys: tuple[str, ...]
    source_root_ids: tuple[str, ...]
    abstraction: GeneratedText

    def __post_init__(self) -> None:
        for name in ("conditions", "relations", "exceptions", "lexical_keys", "source_root_ids"):
            object.__setattr__(self, name, _strings(getattr(self, name), name))
        object.__setattr__(self, "abstraction", _copy_generated(self.abstraction))


@dataclass(frozen=True)
class Np0State:
    """Frozen state with immutable maps and canonical record tuple order."""

    pieces: tuple[SourcePiece, ...] = ()
    episodes: tuple[EpisodeRecord, ...] = ()
    schemas: tuple[SchemaRecord, ...] = ()
    active_heads: Mapping[str, int] = field(default_factory=dict)
    memberships: Mapping[str, tuple[str, ...]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        try:
            pieces = tuple(self.pieces)
            episodes = tuple(self.episodes)
            schemas = tuple(self.schemas)
            heads = dict(self.active_heads)
            memberships = {key: tuple(value) for key, value in self.memberships.items()}
        except (AttributeError, TypeError, ValueError):
            _bad("state fields must be record collections")
        if not all(isinstance(piece, SourcePiece) for piece in pieces):
            _bad("state pieces must be SourcePiece values")
        if not all(isinstance(record, EpisodeRecord) for record in episodes):
            _bad("state episodes must be EpisodeRecord values")
        if not all(isinstance(record, SchemaRecord) for record in schemas):
            _bad("state schemas must be SchemaRecord values")
        if any(not isinstance(record.root_id, str) for record in episodes):
            _bad("episode root IDs must be strings")
        if any(not isinstance(record.schema_id, str) or type(record.version) is not int for record in schemas):
            _bad("schema IDs and versions have invalid types")
        if any(not isinstance(key, str) for key in (*heads, *memberships)):
            _bad("head and membership keys must be strings")
        object.__setattr__(self, "pieces", pieces)
        object.__setattr__(self, "episodes", tuple(sorted(episodes, key=lambda item: item.root_id)))
        object.__setattr__(self, "schemas", tuple(sorted(schemas, key=lambda item: (item.schema_id, item.version))))
        object.__setattr__(self, "active_heads", MappingProxyType(dict(sorted(heads.items()))))
        object.__setattr__(self, "memberships", MappingProxyType({key: memberships[key] for key in sorted(memberships)}))


def make_schema_id(creation_root_id: str) -> str:
    """Return the stable schema ID derived from its creation source root."""
    if not isinstance(creation_root_id, str):
        _bad("creation_root_id must be a string")
    return hash_obj({"type": _SCHEMA_ID_TYPE, "root_id": creation_root_id})


def empty_state() -> Np0State:
    return Np0State()


def _check_piece(piece: Any) -> None:
    if not isinstance(piece, SourcePiece):
        _bad("piece must be a SourcePiece")
    if not _is_sha256(piece.root_id):
        _bad("piece root_id must be a lowercase SHA-256 digest")
    if not isinstance(piece.kind, str) or not piece.kind or not isinstance(piece.text, str):
        _bad("piece kind and text must be non-empty kind and string text")
    if piece.piece_id is not None and not isinstance(piece.piece_id, str):
        _bad("piece_id must be a string or null")
    if piece.session is not None and not isinstance(piece.session, str):
        _bad("session must be a string or null")
    if piece.seq is not None and type(piece.seq) is not int:
        _bad("seq must be an exact integer or null")
    try:
        rebuilt = SourcePiece.from_payload(
            {"kind": piece.kind, "text": piece.text, "piece_id": piece.piece_id, "session": piece.session, "seq": piece.seq}
        )
    except (KeyError, TypeError, ValueError):
        _bad("piece cannot be reconstructed from its payload")
    if rebuilt.root_id != piece.root_id:
        _bad("piece root_id does not match its payload")


def _episodes_by_root(state: Np0State) -> dict[str, EpisodeRecord]:
    return {record.root_id: record for record in state.episodes}


def _schemas_by_key(state: Np0State) -> dict[SchemaKey, SchemaRecord]:
    return {SchemaKey(record.schema_id, record.version): record for record in state.schemas}


def _prepare_transition(state: Np0State, piece: SourcePiece) -> Np0State:
    validate_state(state)
    _check_piece(piece)
    if piece.root_id in _episodes_by_root(state):
        _bad("piece root already has an episode")
    return Np0State(state.pieces + (piece,), state.episodes, state.schemas, state.active_heads, state.memberships)


def _active_key(state: Np0State, schema_id: str) -> SchemaKey:
    if not isinstance(schema_id, str) or schema_id not in state.active_heads:
        _bad("schema_id has no active head")
    return SchemaKey(schema_id, state.active_heads[schema_id])


def candidate_evidence_roots(state: Np0State, schema_id: str, new_piece: SourcePiece) -> tuple[str, ...]:
    """Take the latest two live members, add the incoming root, and restore stream order."""
    validate_state(state)
    _check_piece(new_piece)
    if not isinstance(schema_id, str) or schema_id not in state.memberships:
        _bad("schema_id has no membership list")
    positions = {piece.root_id: position for position, piece in enumerate(state.pieces)}
    live_members = [root_id for root_id in state.memberships[schema_id] if root_id in positions]
    selected = sorted(live_members, key=positions.__getitem__)[-2:] + [new_piece.root_id]
    unique: list[str] = []
    seen: set[str] = set()
    for root_id in selected:
        if root_id not in seen:
            unique.append(root_id)
            seen.add(root_id)
    incoming_position = positions.get(new_piece.root_id, len(state.pieces))
    return tuple(sorted(unique, key=lambda root_id: positions.get(root_id, incoming_position)))


def _derive_fields(pieces: Sequence[SourcePiece], source_root_ids: tuple[str, ...]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    by_root = {piece.root_id: piece for piece in pieces}
    token_sets = [set(_tokens(by_root[root_id].text)) for root_id in source_root_ids]
    union: set[str] = set()
    common = set(token_sets[0])
    for terms in token_sets:
        union.update(terms)
        common.intersection_update(terms)
    return tuple(sorted(common)[:3]), tuple(sorted(union))


def _build_schema(
    *, schema_id: str, version: int, creation_root_id: str, parent: SchemaKey | None,
    sources: tuple[str, ...], exceptions: tuple[str, ...], pieces: Sequence[SourcePiece],
    abstraction: GeneratedText,
) -> SchemaRecord:
    if not sources or len(set(sources)) != len(sources) or len(sources) > 3:
        _bad("schema evidence must have one to three unique roots")
    value = _copy_generated(abstraction)
    if not value.text.strip() or value.root_ids != sources:
        _bad("abstraction text and roots do not match schema evidence")
    conditions, lexical_keys = _derive_fields(pieces, sources)
    return SchemaRecord(
        schema_id, version, creation_root_id, parent, conditions, sources, exceptions,
        lexical_keys, sources, value,
    )


def _commit(
    state: Np0State, piece: SourcePiece, action: str, schema_key: SchemaKey | None = None,
    *, schema: SchemaRecord | None = None, new_head: tuple[str, int] | None = None,
    member_schema_id: str | None = None, new_membership: bool = False,
) -> Np0State:
    episodes = state.episodes + (EpisodeRecord(piece.root_id, (piece.root_id,), action, schema_key),)
    schemas = state.schemas + ((schema,) if schema is not None else ())
    heads = dict(state.active_heads)
    memberships = dict(state.memberships)
    if new_head is not None:
        heads[new_head[0]] = new_head[1]
    if member_schema_id is not None:
        memberships[member_schema_id] = (
            (piece.root_id,) if new_membership else memberships[member_schema_id] + (piece.root_id,)
        )
    return Np0State(state.pieces, episodes, schemas, heads, memberships)


def _finish(state: Np0State) -> Np0State:
    validate_state(state)
    return state


def apply_hold(state: Np0State, piece: SourcePiece) -> Np0State:
    """Append an unresolved episode without changing schema membership."""
    return _finish(_commit(_prepare_transition(state, piece), piece, "hold"))


def apply_create(state: Np0State, piece: SourcePiece, abstraction: GeneratedText) -> Np0State:
    """Create a root schema version and make the incoming piece its first member."""
    current = _prepare_transition(state, piece)
    schema_id = make_schema_id(piece.root_id)
    if schema_id in current.active_heads:
        _bad("creation root already identifies an existing schema")
    key = SchemaKey(schema_id, 1)
    schema = _build_schema(
        schema_id=schema_id, version=1, creation_root_id=piece.root_id, parent=None,
        sources=(piece.root_id,), exceptions=(), pieces=current.pieces, abstraction=abstraction,
    )
    return _finish(_commit(
        current, piece, "create", key, schema=schema, new_head=(schema_id, 1),
        member_schema_id=schema_id, new_membership=True,
    ))


def apply_read(state: Np0State, piece: SourcePiece, schema_id: str) -> Np0State:
    """Attach one piece to the current head without creating a schema version."""
    current = _prepare_transition(state, piece)
    key = _active_key(current, schema_id)
    return _finish(_commit(current, piece, "read", key, member_schema_id=schema_id))


def apply_update(state: Np0State, piece: SourcePiece, schema_id: str, abstraction: GeneratedText) -> Np0State:
    """Append a version and advance the selected schema's active head."""
    current = _prepare_transition(state, piece)
    parent = _active_key(current, schema_id)
    previous = _schemas_by_key(current)[parent]
    key = SchemaKey(schema_id, parent.version + 1)
    sources = candidate_evidence_roots(state, schema_id, piece)
    schema = _build_schema(
        schema_id=schema_id, version=key.version, creation_root_id=previous.creation_root_id,
        parent=parent, sources=sources, exceptions=previous.exceptions + (piece.root_id,),
        pieces=current.pieces, abstraction=abstraction,
    )
    return _finish(_commit(
        current, piece, "update", key, schema=schema, new_head=(schema_id, key.version),
        member_schema_id=schema_id,
    ))


def apply_branch(state: Np0State, piece: SourcePiece, parent_schema_id: str, abstraction: GeneratedText) -> Np0State:
    """Create a child schema while preserving its parent's head and members."""
    current = _prepare_transition(state, piece)
    parent = _active_key(current, parent_schema_id)
    schema_id = make_schema_id(piece.root_id)
    if schema_id in current.active_heads:
        _bad("creation root already identifies an existing schema")
    key = SchemaKey(schema_id, 1)
    sources = candidate_evidence_roots(state, parent_schema_id, piece)
    schema = _build_schema(
        schema_id=schema_id, version=1, creation_root_id=piece.root_id, parent=parent,
        sources=sources, exceptions=(), pieces=current.pieces, abstraction=abstraction,
    )
    return _finish(_commit(
        current, piece, "branch", key, schema=schema, new_head=(schema_id, 1),
        member_schema_id=schema_id, new_membership=True,
    ))


def _key_record(key: SchemaKey | None) -> dict[str, Any] | None:
    return None if key is None else {"schema_id": key.schema_id, "version": key.version}


def _piece_record(piece: SourcePiece) -> dict[str, Any]:
    return {
        "root_id": piece.root_id, "kind": piece.kind, "text": piece.text,
        "piece_id": piece.piece_id, "session": piece.session, "seq": piece.seq,
    }


def _episode_record(record: EpisodeRecord) -> dict[str, Any]:
    return {
        "root_id": record.root_id, "source_root_ids": list(record.source_root_ids),
        "action": record.action, "schema_key": _key_record(record.schema_key),
    }


def _schema_record(record: SchemaRecord) -> dict[str, Any]:
    return {
        "schema_id": record.schema_id, "version": record.version,
        "creation_root_id": record.creation_root_id, "parent": _key_record(record.parent),
        "conditions": list(record.conditions), "relations": list(record.relations),
        "exceptions": list(record.exceptions), "lexical_keys": list(record.lexical_keys),
        "source_root_ids": list(record.source_root_ids),
        "abstraction": {
            "text": record.abstraction.text, "root_ids": list(record.abstraction.root_ids),
            "generation_index": record.abstraction.generation_index, "trim": record.abstraction.trim,
        },
    }


def serialize_state_files(state: Np0State) -> tuple[bytes, bytes]:
    """Return canonical pieces.jsonl and np0.json bytes, in that order."""
    validate_state(state)
    pieces_bytes = b"".join(json_bytes(_piece_record(piece)) + b"\n" for piece in state.pieces)
    data = {
        "schema_version": STATE_SCHEMA_VERSION,
        "episodes": [_episode_record(record) for record in state.episodes],
        "schemas": [_schema_record(record) for record in state.schemas],
        "active_heads": [
            {"schema_id": schema_id, "version": version}
            for schema_id, version in state.active_heads.items()
        ],
        "memberships": [
            {"schema_id": schema_id, "root_ids": list(roots)}
            for schema_id, roots in state.memberships.items()
        ],
    }
    return pieces_bytes, json_bytes(data) + b"\n"


def _read_piece_line(line: bytes) -> SourcePiece:
    record = _closed(parse_json(line), _PIECE_FIELDS, "piece record")
    root_id, kind, text = record["root_id"], record["kind"], record["text"]
    piece_id, session, seq = record["piece_id"], record["session"], record["seq"]
    if not _is_sha256(root_id) or not isinstance(kind, str) or not kind or not isinstance(text, str):
        _bad("piece root, kind, or text is invalid")
    if piece_id is not None and not isinstance(piece_id, str):
        _bad("piece_id must be a string or null")
    if session is not None and not isinstance(session, str):
        _bad("session must be a string or null")
    if seq is not None and type(seq) is not int:
        _bad("seq must be an exact integer or null")
    try:
        piece = SourcePiece.from_payload(
            {"kind": kind, "text": text, "piece_id": piece_id, "session": session, "seq": seq}
        )
    except (KeyError, TypeError, ValueError):
        _bad("piece record cannot be restored")
    if piece.root_id != root_id:
        _bad("piece root_id does not match its payload")
    return piece


def _read_key(value: Any, what: str) -> SchemaKey:
    record = _closed(value, _KEY_FIELDS, what)
    return SchemaKey(record["schema_id"], record["version"])


def _read_key_or_null(value: Any, what: str) -> SchemaKey | None:
    return None if value is None else _read_key(value, what)


def _read_episode(value: Any) -> EpisodeRecord:
    record = _closed(value, _EPISODE_FIELDS, "episode record")
    if not isinstance(record["root_id"], str) or not isinstance(record["action"], str):
        _bad("episode root_id and action must be strings")
    return EpisodeRecord(
        record["root_id"], _strings(record["source_root_ids"], "episode roots"),
        record["action"], _read_key_or_null(record["schema_key"], "episode schema_key"),
    )


def _read_schema(value: Any) -> SchemaRecord:
    record = _closed(value, _SCHEMA_FIELDS, "schema record")
    if not isinstance(record["schema_id"], str) or not isinstance(record["creation_root_id"], str):
        _bad("schema IDs must be strings")
    version = _positive_int(record["version"], "schema version")
    abstraction = _closed(record["abstraction"], _ABSTRACTION_FIELDS, "abstraction")
    generation_index = abstraction["generation_index"]
    if generation_index is not None:
        _positive_int(generation_index, "generation_index")
    if not isinstance(abstraction["text"], str) or not isinstance(abstraction["trim"], str):
        _bad("abstraction text and trim must be strings")
    generated = GeneratedText(
        abstraction["text"], _strings(abstraction["root_ids"], "abstraction roots"),
        generation_index=generation_index, trim=abstraction["trim"],
    )
    return SchemaRecord(
        record["schema_id"], version, record["creation_root_id"],
        _read_key_or_null(record["parent"], "schema parent"),
        _strings(record["conditions"], "conditions"), _strings(record["relations"], "relations"),
        _strings(record["exceptions"], "exceptions"), _strings(record["lexical_keys"], "lexical_keys"),
        _strings(record["source_root_ids"], "schema roots"), generated,
    )


def deserialize_state_files(pieces_bytes: bytes, state_bytes: bytes) -> Np0State:
    """Restore the closed state files after validating their records and references."""
    if not isinstance(pieces_bytes, bytes) or not isinstance(state_bytes, bytes):
        _bad("state file contents must be bytes")
    if pieces_bytes:
        if not pieces_bytes.endswith(b"\n"):
            _bad("pieces.jsonl must end with LF")
        lines = pieces_bytes[:-1].split(b"\n")
        if any(not line for line in lines):
            _bad("pieces.jsonl contains an empty record")
    else:
        lines = []
    pieces = tuple(_read_piece_line(line) for line in lines)
    if not state_bytes.endswith(b"\n"):
        _bad("np0.json must end with LF")
    data = _closed(parse_json(state_bytes[:-1]), _STATE_FIELDS, "np0 state")
    if data["schema_version"] != STATE_SCHEMA_VERSION:
        _bad("unsupported np0 state version")
    arrays = (data["episodes"], data["schemas"], data["active_heads"], data["memberships"])
    if not all(isinstance(value, list) for value in arrays):
        _bad("np0 state collections must be arrays")
    episodes = tuple(_read_episode(value) for value in data["episodes"])
    schemas = tuple(_read_schema(value) for value in data["schemas"])
    heads: dict[str, int] = {}
    for value in data["active_heads"]:
        item = _closed(value, _HEAD_FIELDS, "active head")
        schema_id = item["schema_id"]
        if not isinstance(schema_id, str) or schema_id in heads:
            _bad("active head schema IDs must be unique strings")
        heads[schema_id] = _positive_int(item["version"], "active head version")
    memberships: dict[str, tuple[str, ...]] = {}
    for value in data["memberships"]:
        item = _closed(value, _MEMBERSHIP_FIELDS, "membership")
        schema_id = item["schema_id"]
        if not isinstance(schema_id, str) or schema_id in memberships:
            _bad("membership schema IDs must be unique strings")
        memberships[schema_id] = _strings(item["root_ids"], "membership roots")
    return _finish(Np0State(pieces, episodes, schemas, heads, memberships))


def _validate_parent_graph(schemas: Mapping[SchemaKey, SchemaRecord]) -> None:
    marks: dict[SchemaKey, int] = {}
    for start in schemas:
        cursor: SchemaKey | None = start
        trail: list[SchemaKey] = []
        while cursor is not None and marks.get(cursor, 0) == 0:
            marks[cursor] = 1
            trail.append(cursor)
            cursor = schemas[cursor].parent
        if cursor is not None and marks.get(cursor) == 1:
            _bad("schema parent graph contains a cycle")
        for key in trail:
            marks[key] = 2


def _validate_episode_history(
    roots_in_order: Iterable[str],
    episodes: Mapping[str, EpisodeRecord],
    schemas: Mapping[SchemaKey, SchemaRecord],
) -> None:
    heads: dict[str, SchemaKey] = {}
    for root_id in roots_in_order:
        episode = episodes[root_id]
        key = episode.schema_key
        if key is None:
            continue
        if episode.action == "read":
            if heads.get(key.schema_id) != key:
                _bad("read episode must reference the head active at its stream position")
            continue
        parent = schemas[key].parent
        if parent is not None and heads.get(parent.schema_id) != parent:
            _bad("schema parent must be active at its episode's stream position")
        heads[key.schema_id] = key


def validate_state(state: Np0State) -> None:
    """Validate local fields and cross references without replaying transitions."""
    if not isinstance(state, Np0State):
        _bad("state must be an Np0State")
    positions: dict[str, int] = {}
    pieces: dict[str, SourcePiece] = {}
    for index, piece in enumerate(state.pieces):
        _check_piece(piece)
        if piece.root_id in pieces:
            _bad("duplicate source piece root")
        positions[piece.root_id] = index
        pieces[piece.root_id] = piece
    episodes = _episodes_by_root(state)
    if len(episodes) != len(state.episodes):
        _bad("duplicate episode root")
    if set(episodes) != set(pieces):
        _bad("each piece must have exactly one episode")
    if tuple(record.root_id for record in state.episodes) != tuple(sorted(episodes)):
        _bad("episodes must be sorted by root_id")
    schemas = _schemas_by_key(state)
    if len(schemas) != len(state.schemas):
        _bad("duplicate schema version")
    schema_order = tuple((record.schema_id, record.version) for record in state.schemas)
    if schema_order != tuple(sorted(schema_order)):
        _bad("schemas must be sorted by schema key")

    for root_id, episode in episodes.items():
        if not _is_sha256(root_id) or episode.source_root_ids != (root_id,):
            _bad("episode must refer to exactly its own source piece")
        if not isinstance(episode.action, str) or episode.action not in _ACTIONS:
            _bad("episode action is not supported")
        if episode.action == "hold":
            if episode.schema_key is not None:
                _bad("hold episode cannot reference a schema")
        elif not isinstance(episode.schema_key, SchemaKey) or episode.schema_key not in schemas:
            _bad("non-hold episode must reference an existing schema version")

    if not schemas:
        if state.active_heads or state.memberships or any(e.action != "hold" for e in episodes.values()):
            _bad("empty schema history cannot have non-hold records")
        return

    versions: dict[str, list[int]] = {}
    for key, record in schemas.items():
        if not _is_sha256(key.schema_id) or record.schema_id != key.schema_id or record.version != key.version:
            _bad("schema key does not match its record")
        if not _is_sha256(record.creation_root_id) or make_schema_id(record.creation_root_id) != record.schema_id:
            _bad("schema ID does not match its creation root")
        if record.creation_root_id not in pieces:
            _bad("schema creation root is not live")
        if record.parent is not None and not isinstance(record.parent, SchemaKey):
            _bad("schema parent must be a SchemaKey or null")
        if record.parent is not None and record.parent not in schemas:
            _bad("schema parent references a missing version")
        if record.parent == key:
            _bad("schema cannot parent itself")
        if type(record.version) is not int or record.version <= 0:
            _bad("schema version must be an exact positive integer")
        versions.setdefault(key.schema_id, []).append(key.version)
    _validate_parent_graph(schemas)

    heads: dict[str, int] = {}
    for schema_id, values in versions.items():
        ordered = sorted(values)
        if any(version != number for number, version in enumerate(ordered, 1)):
            _bad("schema versions must be contiguous from one")
        heads[schema_id] = ordered[-1]
        first = schemas[SchemaKey(schema_id, 1)]
        for version in ordered:
            record = schemas[SchemaKey(schema_id, version)]
            if record.creation_root_id != first.creation_root_id:
                _bad("schema versions must retain their creation root")
            if version == 1:
                if record.parent is not None and record.parent.schema_id == schema_id:
                    _bad("first schema version cannot parent itself")
            elif record.parent != SchemaKey(schema_id, version - 1):
                _bad("updated schema version must parent the previous version")
    if any(type(version) is not int or version <= 0 for version in state.active_heads.values()):
        _bad("active heads must use exact positive integers")
    if dict(state.active_heads) != heads:
        _bad("active heads must point to latest schema versions")
    if set(state.memberships) != set(heads):
        _bad("every schema ID must have one membership list")

    owners: dict[str, str] = {}
    for schema_id, value in state.memberships.items():
        members = _strings(value, "membership roots")
        if not members or len(set(members)) != len(members):
            _bad("membership roots must be non-empty and unique")
        if any(root_id not in pieces for root_id in members):
            _bad("membership references a missing piece")
        if tuple(sorted(members, key=positions.__getitem__)) != members:
            _bad("membership roots must follow piece stream order")
        for root_id in members:
            if root_id in owners:
                _bad("a piece cannot belong to multiple schemas")
            owners[root_id] = schema_id
            episode = episodes[root_id]
            if episode.action == "hold" or episode.schema_key is None or episode.schema_key.schema_id != schema_id:
                _bad("membership does not match its episode")

    for root_id, episode in episodes.items():
        owner = owners.get(root_id)
        if episode.action == "hold":
            if owner is not None:
                _bad("hold episode cannot be a member")
            continue
        if owner != episode.schema_key.schema_id:
            _bad("non-hold episode must have one matching membership")
        if episode.action in {"create", "branch"}:
            record = schemas[episode.schema_key]
            if episode.schema_key.version != 1 or record.creation_root_id != root_id:
                _bad("creation episode does not match version one")
            if (episode.action == "create") != (record.parent is None):
                _bad("create and branch parent relationships are inconsistent")
            if episode.schema_key.schema_id != make_schema_id(root_id):
                _bad("creation episode schema ID does not match its root")
        elif episode.action == "update":
            record = schemas[episode.schema_key]
            if episode.schema_key.version == 1 or not record.exceptions or record.exceptions[-1] != root_id:
                _bad("update episode does not match its schema exception")

    for key, record in schemas.items():
        sources = record.source_root_ids
        if not sources or len(sources) > 3 or len(set(sources)) != len(sources):
            _bad("schema source roots must be unique and contain one to three roots")
        if any(root_id not in pieces for root_id in sources):
            _bad("schema source roots must reference live pieces")
        if tuple(sorted(sources, key=positions.__getitem__)) != sources:
            _bad("schema source roots must follow piece stream order")
        if record.relations != sources:
            _bad("schema relations must match source roots")
        if record.abstraction.root_ids != sources:
            _bad("abstraction roots must exactly match schema source roots")
        if not record.abstraction.text.strip() or record.abstraction.trim not in GENERATED_TEXT_TRIMS:
            _bad("schema abstraction is invalid")
        if record.abstraction.generation_index is not None and (
            type(record.abstraction.generation_index) is not int or record.abstraction.generation_index <= 0
        ):
            _bad("generation_index must be a positive integer or null")
        conditions, lexical_keys = _derive_fields(state.pieces, sources)
        if record.conditions != conditions or record.lexical_keys != lexical_keys:
            _bad("schema lexical fields do not match source evidence")
        if any(root_id not in episodes for root_id in record.exceptions):
            _bad("schema exception references a missing episode")
        if record.exceptions != tuple(sorted(set(record.exceptions), key=positions.__getitem__)):
            _bad("schema exceptions must be unique and follow source order")
        if key.version == 1:
            if record.exceptions:
                _bad("first schema version cannot contain exceptions")
            creation = episodes.get(record.creation_root_id)
            expected_action = "create" if record.parent is None else "branch"
            if creation is None or creation.action != expected_action or creation.schema_key != key:
                _bad("version one creation episode is missing or inconsistent")
            if record.parent is None:
                expected_sources = (record.creation_root_id,)
            else:
                if record.parent.schema_id == key.schema_id:
                    _bad("branch parent must be another schema ID")
                parent_members = state.memberships[record.parent.schema_id]
                prior = tuple(root for root in parent_members if positions[root] < positions[record.creation_root_id])
                expected_sources = prior[-2:] + (record.creation_root_id,)
            if sources != expected_sources:
                _bad("schema creation provenance is inconsistent")
        else:
            previous = schemas[SchemaKey(key.schema_id, key.version - 1)]
            if len(record.exceptions) != key.version - 1 or record.exceptions[:-1] != previous.exceptions:
                _bad("schema exceptions must extend the previous version")
            event_root = record.exceptions[-1]
            event = episodes[event_root]
            if event.action != "update" or event.schema_key != key:
                _bad("schema exception does not match its update episode")
            prior = tuple(root for root in state.memberships[key.schema_id] if positions[root] < positions[event_root])
            if sources != prior[-2:] + (event_root,):
                _bad("schema update provenance is inconsistent")
    _validate_episode_history(pieces, episodes, schemas)


def state_size(state: Np0State) -> StateSize:
    """Return exact file bytes and logical record/index counts."""
    if not state.pieces and not state.episodes and not state.schemas:
        validate_state(state)
        return StateSize()
    pieces_bytes, state_bytes = serialize_state_files(state)
    return StateSize(
        state_bytes=len(pieces_bytes) + len(state_bytes),
        index_items=len(state.active_heads),
        records=len(state.episodes) + len(state.schemas),
    )


def state_digest(state: Np0State) -> str:
    """Hash ordered source records and answer-relevant state, excluding generated metadata."""
    validate_state(state)
    return digest_state(
        {
            "pieces": state.pieces,
            "episodes": tuple(_episode_record(record) for record in state.episodes),
            "schemas": tuple(
                {
                    **_schema_record(record),
                    "abstraction": record.abstraction,
                }
                for record in state.schemas
            ),
            "active_heads": dict(state.active_heads),
            "memberships": dict(state.memberships),
        }
    )

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import fields, is_dataclass, replace

import pytest

from fcl.bench.arms.np0_records import (
    EpisodeRecord,
    Np0State,
    SchemaKey,
    SchemaRecord,
    apply_branch,
    apply_create,
    apply_hold,
    apply_read,
    apply_update,
    candidate_evidence_roots,
    deserialize_state_files,
    empty_state,
    make_schema_id,
    serialize_state_files,
    state_digest,
    state_size,
)
from fcl.contracts.adapter import GeneratedText, SourcePiece, StateSize
from fcl.contracts.canon import hash_obj, json_bytes, parse_json
from fcl.contracts.errors import FormatError


def _piece(
    text: str,
    *,
    piece_id: str | None = None,
    session: str | None = None,
    seq: int | None = None,
    received_at: str | None = None,
    ledger_index: int | None = None,
) -> SourcePiece:
    record = {"kind": "doc", "text": text}
    if piece_id is not None:
        record["piece_id"] = piece_id
    if session is not None:
        record["session"] = session
    if seq is not None:
        record["seq"] = seq
    return SourcePiece.from_payload(
        record, received_at=received_at, ledger_index=ledger_index
    )


def _abstraction(text: str, *roots: str) -> GeneratedText:
    return GeneratedText(text=text, root_ids=tuple(roots), generation_index=1, trim="strip")


def _one_schema(state: Np0State) -> SchemaRecord:
    assert len(state.schemas) == 1
    return state.schemas[0]


def _schema_payload(state_bytes: bytes) -> dict:
    return parse_json(state_bytes.rstrip(b"\n"))


def _encode_state(record: dict) -> bytes:
    return json_bytes(record) + b"\n"


def _change_schema(state: Np0State, schema: SchemaRecord) -> Np0State:
    schemas = tuple(
        schema
        if item.schema_id == schema.schema_id and item.version == schema.version
        else item
        for item in state.schemas
    )
    return replace(state, schemas=schemas)


def _generated_values(value):
    if isinstance(value, GeneratedText):
        yield value
    elif isinstance(value, Mapping):
        for item in value.values():
            yield from _generated_values(item)
    elif isinstance(value, (tuple, list)):
        for item in value:
            yield from _generated_values(item)
    elif is_dataclass(value):
        for field in fields(value):
            yield from _generated_values(getattr(value, field.name))


def test_np0_records_roundtrip_is_closed_and_preserves_typed_values() -> None:
    piece = _piece('Café\n嵐 says "hello".', piece_id="piece-a", session="s1", seq=1)
    state = apply_create(empty_state(), piece, _abstraction("A compact note.", piece.root_id))

    pieces_bytes, state_bytes = serialize_state_files(state)
    pieces_rows = [parse_json(line) for line in pieces_bytes.splitlines()]
    payload = _schema_payload(state_bytes)

    assert pieces_bytes.endswith(b"\n")
    assert state_bytes.endswith(b"\n")
    assert set(pieces_rows[0]) == {"root_id", "kind", "text", "piece_id", "session", "seq"}
    assert set(payload) == {"schema_version", "episodes", "schemas", "active_heads", "memberships"}
    assert payload["schema_version"] == "fcl.np0-state/v1"
    assert set(payload["episodes"][0]) == {"root_id", "source_root_ids", "action", "schema_key"}
    assert set(payload["schemas"][0]) == {
        "schema_id",
        "version",
        "creation_root_id",
        "parent",
        "conditions",
        "relations",
        "exceptions",
        "lexical_keys",
        "source_root_ids",
        "abstraction",
    }
    assert set(payload["schemas"][0]["abstraction"]) == {
        "text", "root_ids", "generation_index", "trim"
    }

    restored = deserialize_state_files(pieces_bytes, state_bytes)
    assert state_digest(restored) == state_digest(state)
    assert restored.pieces[0].root_id == piece.root_id
    restored_schema = restored.schemas[0]
    state_schema = state.schemas[0]
    assert restored_schema.version == 1
    assert restored_schema.abstraction == state_schema.abstraction


@pytest.mark.parametrize(
    "mutate",
    [
        lambda payload: payload.update(extra="closed objects reject this"),
        lambda payload: payload["active_heads"][0].update(version=True),
        lambda payload: payload["episodes"][0].update(source_root_ids=[payload["episodes"][0]["root_id"]] * 2),
    ],
    ids=["additional-key", "bool-is-not-an-int", "duplicate-array-root"],
)
def test_np0_records_rejects_nonclosed_or_wrongly_typed_state_json(mutate) -> None:
    piece = _piece("amber river common", piece_id="closed-fixture")
    state = apply_create(empty_state(), piece, _abstraction("An abstraction.", piece.root_id))
    pieces_bytes, state_bytes = serialize_state_files(state)
    payload = _schema_payload(state_bytes)
    mutate(payload)

    with pytest.raises(FormatError):
        deserialize_state_files(pieces_bytes, _encode_state(payload))


def test_np0_records_rejects_duplicate_json_keys() -> None:
    pieces_bytes, _ = serialize_state_files(empty_state())
    duplicated_key_json = (
        b'{"schema_version":"fcl.np0-state/v1","schema_version":"fcl.np0-state/v1",'
        b'"episodes":[],"schemas":[],"active_heads":[],"memberships":[]}\n'
    )

    with pytest.raises(FormatError):
        deserialize_state_files(pieces_bytes, duplicated_key_json)


def test_np0_records_rejects_duplicate_piece_roots_and_root_body_mismatch() -> None:
    piece = _piece("Original body.", piece_id="root-check")
    state = apply_hold(empty_state(), piece)
    pieces_bytes, state_bytes = serialize_state_files(state)
    row = parse_json(pieces_bytes.rstrip(b"\n"))

    with pytest.raises(FormatError):
        deserialize_state_files(pieces_bytes + pieces_bytes, state_bytes)

    payload = _schema_payload(state_bytes)
    payload["episodes"].append(dict(payload["episodes"][0]))
    with pytest.raises(FormatError):
        deserialize_state_files(pieces_bytes, _encode_state(payload))

    row["text"] = "Changed body."
    mismatched_pieces = json_bytes(row) + b"\n"
    with pytest.raises(FormatError):
        deserialize_state_files(mismatched_pieces, state_bytes)


def test_np0_records_rejects_missing_self_and_mutual_parent_links() -> None:
    first = _piece("amber river common alpha", piece_id="parent-a")
    second = _piece("amber river common beta", piece_id="parent-b")
    base = apply_create(empty_state(), first, _abstraction("First.", first.root_id))
    parent = _one_schema(base)
    child_piece = _piece("amber river common gamma", piece_id="branch-child")
    branch = apply_branch(
        apply_read(base, second, parent.schema_id),
        child_piece,
        parent.schema_id,
        _abstraction("Child.", first.root_id, second.root_id, child_piece.root_id),
    )
    child = next(item for item in branch.schemas if item.schema_id != parent.schema_id)
    pieces_bytes, state_bytes = serialize_state_files(branch)
    payload = _schema_payload(state_bytes)
    schemas_by_id = {item["schema_id"]: item for item in payload["schemas"]}

    schemas_by_id[child.schema_id]["parent"] = {"schema_id": "0" * 64, "version": 1}
    with pytest.raises(FormatError):
        deserialize_state_files(pieces_bytes, _encode_state(payload))

    payload = _schema_payload(state_bytes)
    schemas_by_id = {item["schema_id"]: item for item in payload["schemas"]}
    schemas_by_id[parent.schema_id]["parent"] = {"schema_id": parent.schema_id, "version": 1}
    with pytest.raises(FormatError):
        deserialize_state_files(pieces_bytes, _encode_state(payload))

    payload = _schema_payload(state_bytes)
    schemas_by_id = {item["schema_id"]: item for item in payload["schemas"]}
    schemas_by_id[parent.schema_id]["parent"] = {"schema_id": child.schema_id, "version": 1}
    with pytest.raises(FormatError):
        deserialize_state_files(pieces_bytes, _encode_state(payload))


def test_np0_records_rejects_generated_root_mismatch_and_dangling_state_reference() -> None:
    first = _piece("amber river common alpha", piece_id="provenance-source-a")
    second = _piece("amber river common beta", piece_id="provenance-source-b")
    third = _piece("amber river common gamma", piece_id="provenance-source-c")
    held = _piece("held root remains live", piece_id="provenance-held")
    state = apply_create(empty_state(), first, _abstraction("Grounded.", first.root_id))
    state = apply_read(state, second, _one_schema(state).schema_id)
    state = apply_read(state, third, _one_schema(state).schema_id)
    state = apply_hold(state, held)
    fourth = _piece("amber river common delta", piece_id="provenance-source-d")
    state = apply_update(
        state,
        fourth,
        _one_schema(state).schema_id,
        _abstraction("Grounded again.", second.root_id, third.root_id, fourth.root_id),
    )
    pieces_bytes, state_bytes = serialize_state_files(state)
    payload = _schema_payload(state_bytes)
    current_schema = max(payload["schemas"], key=lambda item: item["version"])
    current_schema["abstraction"]["root_ids"] = current_schema["abstraction"]["root_ids"][1:]
    with pytest.raises(FormatError):
        deserialize_state_files(pieces_bytes, _encode_state(payload))

    payload = _schema_payload(state_bytes)
    payload["memberships"][0]["root_ids"] = [held.root_id]
    with pytest.raises(FormatError):
        deserialize_state_files(pieces_bytes, _encode_state(payload))

    payload = _schema_payload(state_bytes)
    assert len(payload["schemas"]) == 2
    payload["active_heads"][0]["version"] = 1
    with pytest.raises(FormatError):
        deserialize_state_files(pieces_bytes, _encode_state(payload))


def test_np0_records_digest_tracks_stream_order_and_session_boundaries() -> None:
    first = _piece("amber river", piece_id="stream-a", session="one", seq=1)
    second = _piece("common stone", piece_id="stream-b", session="two", seq=1)
    state = apply_hold(apply_hold(empty_state(), first), second)

    reversed_stream = replace(state, pieces=tuple(reversed(state.pieces)))
    same_session = replace(
        state,
        pieces=(state.pieces[0], replace(state.pieces[1], session="one", seq=2)),
    )
    different_session_labels = replace(
        state,
        pieces=(
            replace(state.pieces[0], session="renamed-a"),
            replace(state.pieces[1], session="renamed-b"),
        ),
    )

    assert state_digest(state) != state_digest(reversed_stream)
    assert state_digest(state) != state_digest(same_session)
    assert state_digest(state) == state_digest(different_session_labels)


def test_state_digest_changes_when_generated_text_changes(monkeypatch) -> None:
    piece = _piece("amber river common", piece_id="digest-generated")
    state = apply_create(empty_state(), piece, _abstraction("Original abstraction.", piece.root_id))
    schema = _one_schema(state)
    changed = _change_schema(
        state,
        replace(schema, abstraction=_abstraction("Revised abstraction.", piece.root_id)),
    )

    assert state_digest(state) != state_digest(changed)
    admin_changed = _change_schema(
        state,
        replace(
            schema,
            abstraction=GeneratedText(
                text=schema.abstraction.text,
                root_ids=schema.abstraction.root_ids,
                generation_index=27,
                trim="identity",
            ),
        ),
    )
    assert state_digest(state) == state_digest(admin_changed)

    captured = {}

    def capture_digest(parts):
        captured.update(parts)
        return "0" * 64

    import fcl.bench.arms.np0_records as records_module

    monkeypatch.setattr(records_module, "digest_state", capture_digest)
    assert state_digest(state) == "0" * 64
    passed_abstractions = tuple(_generated_values(captured))
    assert schema.abstraction in passed_abstractions
    assert schema.abstraction.root_ids == (piece.root_id,)


def test_np0_records_digest_excludes_management_metadata_and_mapping_order() -> None:
    first = _piece("amber river common", piece_id="metadata-a", ledger_index=3, received_at="t1")
    state = apply_create(empty_state(), first, _abstraction("Stable note.", first.root_id))
    metadata_changed = replace(
        state,
        pieces=(replace(first, ledger_index=300, received_at="later"),),
    )
    assert state_digest(state) == state_digest(metadata_changed)

    parent = _one_schema(state)
    child_piece = _piece("amber river common branch", piece_id="metadata-branch")
    branched = apply_branch(
        state,
        child_piece,
        parent.schema_id,
        _abstraction("Branch note.", first.root_id, child_piece.root_id),
    )
    mapping_b = dict(reversed(tuple(branched.memberships.items())))
    assert state_digest(branched) == state_digest(
        replace(branched, memberships=mapping_b)
    )


def test_np0_records_digest_tracks_logical_records_even_with_same_piece() -> None:
    piece = _piece("amber river common", piece_id="digest-records")
    held = apply_hold(empty_state(), piece)
    created = apply_create(empty_state(), piece, _abstraction("A note.", piece.root_id))

    assert state_digest(held) != state_digest(created)


def test_np0_records_size_uses_utf8_json_bytes_and_counts_records_and_heads() -> None:
    first = _piece('éclair\n嵐 said "river"', piece_id="bytes-a")
    second = _piece('βeta river common\n"quote"', piece_id="bytes-b")
    third = _piece("amber river common", piece_id="bytes-c")
    initial = apply_create(empty_state(), first, _abstraction("First note.", first.root_id))
    updated = apply_update(
        apply_read(initial, second, _one_schema(initial).schema_id),
        third,
        _one_schema(initial).schema_id,
        _abstraction("Updated note.", first.root_id, second.root_id, third.root_id),
    )
    pieces_bytes, state_bytes = serialize_state_files(updated)
    size = state_size(updated)

    assert size.state_bytes == len(pieces_bytes) + len(state_bytes)
    assert size.records == len(updated.episodes) + len(updated.schemas)
    assert size.records == 5
    assert size.index_items == len(updated.active_heads) == 1
    assert size.files == size.summary_tokens == 0
    assert size.store_bytes is None
    assert size.state_bytes > len("éclair\n嵐 said \"river\"" + "βeta river common\n\"quote\"")


def test_np0_records_multischema_roundtrip_preserves_all_records_exactly() -> None:
    first = _piece("amber river common alpha", piece_id="roundtrip-parent")
    second = _piece("amber river common beta", piece_id="roundtrip-child")
    parent = apply_create(empty_state(), first, _abstraction("Parent note.", first.root_id))
    parent_schema = _one_schema(parent)
    state = apply_branch(
        parent,
        second,
        parent_schema.schema_id,
        _abstraction("Child note.", first.root_id, second.root_id),
    )

    pieces_bytes, state_bytes = serialize_state_files(state)
    restored = deserialize_state_files(pieces_bytes, state_bytes)

    assert restored == state
    assert serialize_state_files(restored) == (pieces_bytes, state_bytes)
    assert state_digest(restored) == state_digest(state)
    assert state_size(restored).state_bytes == len(pieces_bytes) + len(state_bytes)


def test_np0_records_hold_create_read_update_and_branch_transitions() -> None:
    state = empty_state()
    p1 = _piece("ＡMBER river COMMON alpha", piece_id="transition-1")
    p2 = _piece("amber river common beta", piece_id="transition-2")
    p3 = _piece("amber river common delta", piece_id="transition-3")
    p4 = _piece("amber river common gamma", piece_id="transition-4")

    held = apply_hold(state, _piece("!!!", piece_id="hold-case"))
    held_episode = held.episodes[0]
    assert held_episode == EpisodeRecord(
        root_id=held.pieces[-1].root_id,
        source_root_ids=(held.pieces[-1].root_id,),
        action="hold",
        schema_key=None,
    )
    assert not held.active_heads
    assert not held.memberships

    created = apply_create(state, p1, _abstraction("Created.", p1.root_id))
    schema1 = _one_schema(created)
    expected_id = hash_obj({"type": "fcl.np0-schema-id/v1", "root_id": p1.root_id})
    assert make_schema_id(p1.root_id) == expected_id == schema1.schema_id
    assert schema1.version == 1
    assert schema1.parent is None
    assert schema1.source_root_ids == (p1.root_id,)
    assert schema1.relations == (p1.root_id,)
    assert schema1.exceptions == ()
    assert schema1.conditions == ("alpha", "amber", "common")
    assert schema1.lexical_keys == ("alpha", "amber", "common", "river")
    assert created.active_heads == {schema1.schema_id: 1}
    assert created.memberships[schema1.schema_id] == (p1.root_id,)

    held_with_schema = apply_hold(created, _piece("!!!", piece_id="hold-with-schema"))
    assert held_with_schema.active_heads == created.active_heads
    assert held_with_schema.memberships == created.memberships

    read = apply_read(created, p2, schema1.schema_id)
    schema_after_read = _one_schema(read)
    assert schema_after_read == schema1
    assert read.active_heads == created.active_heads
    assert read.memberships[schema1.schema_id] == (p1.root_id, p2.root_id)

    read_twice = apply_read(read, p3, schema1.schema_id)
    assert candidate_evidence_roots(read_twice, schema1.schema_id, p4) == (
        p2.root_id,
        p3.root_id,
        p4.root_id,
    )
    assert candidate_evidence_roots(read_twice, schema1.schema_id, p3) == (
        p2.root_id,
        p3.root_id,
    )
    updated = apply_update(
        read_twice,
        p4,
        schema1.schema_id,
        _abstraction("Updated.", p2.root_id, p3.root_id, p4.root_id),
    )
    old = next(item for item in updated.schemas if item.version == 1)
    new = next(item for item in updated.schemas if item.version == 2)
    assert old == schema1
    assert new.parent == SchemaKey(schema_id=schema1.schema_id, version=1)
    assert new.source_root_ids == (p2.root_id, p3.root_id, p4.root_id)
    assert new.relations == new.source_root_ids
    assert new.exceptions == (p4.root_id,)
    assert new.conditions == ("amber", "common", "river")
    assert new.lexical_keys == ("amber", "beta", "common", "delta", "gamma", "river")
    assert updated.active_heads == {schema1.schema_id: 2}
    assert updated.memberships[schema1.schema_id] == (p1.root_id, p2.root_id, p3.root_id, p4.root_id)

    child_piece = _piece("amber river common child", piece_id="branch-input")
    branched = apply_branch(
        read_twice,
        child_piece,
        schema1.schema_id,
        _abstraction("Branched.", p2.root_id, p3.root_id, child_piece.root_id),
    )
    parent_after_branch = next(
        item for item in branched.schemas if item.schema_id == schema1.schema_id
    )
    child = next(
        item for item in branched.schemas if item.schema_id != schema1.schema_id
    )
    assert parent_after_branch == schema1
    assert child.schema_id == make_schema_id(child_piece.root_id)
    assert child.version == 1
    assert child.parent == SchemaKey(schema_id=schema1.schema_id, version=1)
    assert child.source_root_ids == (p2.root_id, p3.root_id, child_piece.root_id)
    assert child.conditions == ("amber", "common", "river")
    assert child.lexical_keys == ("amber", "beta", "child", "common", "delta", "river")
    assert branched.active_heads == {schema1.schema_id: 1, child.schema_id: 1}
    assert branched.memberships[schema1.schema_id] == (p1.root_id, p2.root_id, p3.root_id)
    assert branched.memberships[child.schema_id] == (child_piece.root_id,)


def test_np0_records_rejects_valid_versions_that_were_inactive_at_the_event() -> None:
    first = _piece("Amber river", piece_id="history-create")
    second = _piece("Amber stone", piece_id="history-update")
    third = _piece("Amber hill", piece_id="history-read")
    fourth = _piece("Amber cloud", piece_id="history-branch")
    state = apply_create(empty_state(), first, _abstraction("First note.", first.root_id))
    schema_id = _one_schema(state).schema_id
    state = apply_update(
        state, second, schema_id, _abstraction("New note.", first.root_id, second.root_id)
    )
    state = apply_read(state, third, schema_id)
    state = apply_branch(
        state,
        fourth,
        schema_id,
        _abstraction("Child note.", second.root_id, third.root_id, fourth.root_id),
    )
    pieces_bytes, state_bytes = serialize_state_files(state)

    wrong_read = _schema_payload(state_bytes)
    read = next(episode for episode in wrong_read["episodes"] if episode["action"] == "read")
    read["schema_key"]["version"] = 1
    with pytest.raises(FormatError, match="read episode must reference the head active"):
        deserialize_state_files(pieces_bytes, _encode_state(wrong_read))

    wrong_branch = _schema_payload(state_bytes)
    child = next(schema for schema in wrong_branch["schemas"] if schema["schema_id"] != schema_id)
    child["parent"]["version"] = 1
    with pytest.raises(FormatError, match="schema parent must be active"):
        deserialize_state_files(pieces_bytes, _encode_state(wrong_branch))


def test_empty_np0_state_has_zero_size_and_minimal_closed_json_restores() -> None:
    state = empty_state()
    assert state_size(state) == StateSize()

    minimal_pieces, minimal_state = serialize_state_files(state)
    assert minimal_pieces == b""
    assert minimal_state == (
        b'{"active_heads":[],"episodes":[],"memberships":[],"schema_version":"fcl.np0-state/v1",'
        b'"schemas":[]}\n'
    )
    restored = deserialize_state_files(minimal_pieces, minimal_state)
    assert restored == state
    assert state_size(restored) == StateSize()

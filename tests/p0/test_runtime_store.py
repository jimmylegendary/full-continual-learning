"""상태 폴더의 시험: 잠금, 원자적 저장, bundle manifest, 같은 세션의 복원, 철회와 교체.

모두 시험용 어댑터와 backend(이름에 Double)로 돈다. 모델이 없으므로 통과는 「arm이 돈다」는
증거가 아니다. 신호는 이 시험이 띄운 자식의 PID에만 간다.
"""

from __future__ import annotations

import contextlib
import errno
import fcntl
import hashlib
import json
import os
import shutil
import signal
from pathlib import Path

import pytest

from fcl.contracts.adapter import StateChange, StateSize
from fcl.contracts.budget import Budget, budget_values, check_budget
from fcl.contracts.canon import json_bytes, root_id
from fcl.contracts.errors import (
    BAD_REQUEST,
    BUDGET_EXCEEDED,
    FEED_CLOSED,
    INTERNAL,
    LEDGER_MISMATCH,
    REVISION_MISMATCH,
    STATE_LOCKED,
    STATE_MUTATED,
    ContractError,
)
from fcl.contracts.ledger import check_metrics
from fcl.runtime import manifest as records
from fcl.runtime import recorder
from fcl.runtime.session import Session
from fcl.runtime.source_ledger import SourceLedger
from fcl.runtime.state_store import StateStore
from tests.p0 import runtime_doubles as doubles
from tests.p0.runtime_doubles import (
    DOUBLE_RUNTIME,
    HASH,
    REVISION,
    UTC,
    AdapterDouble,
    DyingAdapterDouble,
    OpenBackendDouble,
    child,
    done,
    events,
    lines,
    metrics,
    piece,
    question,
    running,
    start_payload,
    world_config,
    write_config,
)

ROOTS = {n: root_id(f"p{n}", f"Piece {n}.") for n in range(1, 6)}
CHANGED_LEDGER = "the source ledger in the state folder is not the one this session wrote"


@pytest.fixture
def session(tmp_path):
    """칸이 2, 3개인 세션. 첫 칸의 조각 둘을 넣었다."""
    with running(config=world_config(2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        yield client


def fresh_digest(root, *pieces, counts=(9,)):
    """그 조각들만 처음부터 넣은 다른 세션의 state digest."""
    with running(config=world_config(*counts)) as client:
        client.ok("session_start", start_payload(root / "scratch", run_id="scratch"))
        client.ok("experience_add", {"pieces": list(pieces)})
        return client.digest()


def ledger_lines(root):
    return lines(root / "state/r1/source_ledger.jsonl")


def segments(rows):
    """segment 행의 (구간, 칸, n_inputs)."""
    return [(r["segment"], r["tier"], r["n_inputs"]) for r in rows if r["row_type"] == "segment"]


# --- 저장하다 죽은 프로세스 (V0-21) ----------------------------------------------------


@pytest.mark.parametrize(
    "step, name", [*((step, "s1") for step in DyingAdapterDouble.STEPS), ("replace", "s2")]
)
def test_a_process_killed_while_saving_leaves_the_earlier_snapshot(tmp_path, step, name):
    argv = [
        *DOUBLE_RUNTIME, "--config", write_config(tmp_path, 3),
        "--adapter", "DyingAdapterDouble", "--die", step,
    ]  # fmt: skip
    with child(argv, tmp_path) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        first = client.ok("save", {"snapshot": "s1"})
        client.feed(3)
        second_digest = client.digest()
        with pytest.raises(ContractError):  # 응답 없이 표준 출력이 끝난다
            client.send("save", {"snapshot": name})
    assert client.exit_code == -signal.SIGKILL

    store = StateStore(tmp_path / "state/r1")  # 죽은 프로세스의 잠금은 남지 않는다
    try:
        bundle = store.read("s1")
        adapter = AdapterDouble()
        adapter.restore(bundle.folder)
        if step == "replaced":  # 바꾼 순간부터는 새 저장본이다
            assert bundle.record["state_digest"] == adapter.state_digest() == second_digest
            assert bundle.record["source_root_ids"] == [ROOTS[1], ROOTS[2], ROOTS[3]]
        else:
            assert bundle.sha256 == first["bundle_sha256"] == store.read().sha256
            assert bundle.record["state_digest"] == adapter.state_digest() == first["state_digest"]
            assert [p.text for p in adapter.pieces] == ["Piece 1.", "Piece 2."]
        # 남은 것이 다음 저장을 막지 않는다
        again = store.commit("s3", adapter.save, {
            name: value for name, value in bundle.record.items()
            if name not in ("schema_version", "artifact_id", "snapshot", "version",
                            "serialization_format", "content_hashes")
        })  # fmt: skip
        assert store.read("s3") == again
        assert again.record["version"] > bundle.record["version"]
    finally:
        store.release()


def test_everything_is_on_the_disk_before_the_manifest_points_to_it(
    session, tmp_path, monkeypatch
):
    folder = tmp_path / "state/r1"
    steps = []

    def record(name, paths_of):
        original = getattr(os, name)

        def call(*args):
            steps.append((name, *(str(Path(p).relative_to(folder)) for p in paths_of(*args))))
            return original(*args)

        monkeypatch.setattr(os, name, call)

    record("fsync", lambda descriptor: [os.readlink(f"/proc/self/fd/{descriptor}")])
    record("rename", lambda source, target: [source, target])
    record("replace", lambda source, target: [source, target])
    session.ok("save", {"snapshot": "s1"})
    assert steps == [
        ("fsync", "source_ledger.jsonl"),
        ("fsync", "versions/v000001.partial/parts.jsonl"),
        ("fsync", "versions/v000001.partial"),
        ("rename", "versions/v000001.partial", "versions/v000001"),
        ("fsync", "versions"),
        ("fsync", "snapshots/.s1.json.partial"),
        ("replace", "snapshots/.s1.json.partial", "snapshots/s1.json"),
        ("fsync", "snapshots"),
        ("fsync", "."),
    ]


def test_a_save_that_fails_leaves_the_earlier_snapshot_and_the_session(tmp_path):
    with running(config=world_config(3), adapter=doubles.FailingSaveAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        first = client.ok("save", {"snapshot": "s1"})
        client.feed(3)
        versions = sorted(path.name for path in (tmp_path / "state/r1/versions").iterdir())
        assert client.refused("save", {"snapshot": "s1"}) == INTERNAL
        assert sorted(path.name for path in (tmp_path / "state/r1/versions").iterdir()) == versions
        # state를 바꾸는 일이 아니므로 세션은 이어진다
        restored = client.ok("restore")
        assert restored["snapshot"] == "s1" and restored["state_digest"] == first["state_digest"]


# --- 잠금 ------------------------------------------------------------------------------


def test_a_state_folder_has_one_runtime_and_the_lock_dies_with_it(tmp_path):
    argv = [*DOUBLE_RUNTIME, "--config", write_config(tmp_path, 2)]
    payload = start_payload(tmp_path)
    other_run = {**payload, "run_dir": str(tmp_path / "runs/r2")}
    with child(argv, tmp_path) as holder, child(argv, tmp_path) as second:
        holder.ok("session_start", payload)
        before = sorted(tmp_path.rglob("*"))
        assert second.refused("session_start", payload) == STATE_LOCKED
        assert second.refused("session_start", other_run) == STATE_LOCKED
        assert sorted(tmp_path.rglob("*")) == before  # 거부된 쪽은 아무것도 남기지 않는다
        holder.feed(1)
        doubles.kill(holder)
        store = StateStore(tmp_path / "state/r1")
        assert not store.fresh  # 조각이 있다: 새 run이 쓸 폴더가 아니다
        store.release()
        assert second.refused("session_start", other_run) == BAD_REQUEST
    assert (holder.exit_code, second.exit_code) == (-signal.SIGKILL, 0)


def test_a_folder_left_by_a_session_without_pieces_can_be_used(tmp_path):
    argv = [*DOUBLE_RUNTIME, "--config", write_config(tmp_path, 2)]
    payload = start_payload(tmp_path)
    with child(argv, tmp_path) as holder, child(argv, tmp_path) as second:
        holder.ok("session_start", payload)
        other_run = {**payload, "run_dir": str(tmp_path / "runs/r2")}
        assert second.refused("session_start", other_run) == STATE_LOCKED
        doubles.kill(holder)
        assert second.ok("session_start", other_run)["pid"] == second.pid
        second.feed(1)


def test_a_lock_on_a_file_that_is_gone_is_not_a_lock(tmp_path, monkeypatch):
    """여는 사이에 앞 세션이 폴더를 지웠다."""
    taken = fcntl.flock

    def flock(descriptor, how):
        taken(descriptor, how)
        (tmp_path / "state/lock").unlink()

    monkeypatch.setattr(fcntl, "flock", flock)
    with pytest.raises(ContractError, match=STATE_LOCKED):
        StateStore(tmp_path / "state")


def test_a_new_save_never_takes_the_number_of_one_that_is_there(session, tmp_path):
    """같은 이름의 새 판이 옛 판의 폴더를 지운 뒤에는 폴더의 수가 가장 큰 번호보다 작다."""
    folder = tmp_path / "state/r1"
    session.ok("save", {"snapshot": "s1"})
    session.ok("save", {"snapshot": "s1"})  # 판 2. 판 1의 폴더는 지워진다
    kept = session.ok("save", {"snapshot": "s2"})  # 판 3
    assert sorted(p.name for p in (folder / "versions").iterdir()) == ["v000002", "v000003"]
    session.ok("save", {"snapshot": "s3"})
    assert sorted(p.name for p in (folder / "versions").iterdir()) == [
        "v000002", "v000003", "v000004"
    ]  # fmt: skip
    numbers = {
        name: json.loads((folder / f"snapshots/{name}.json").read_bytes())["version"]
        for name in ("s1", "s2", "s3")
    }
    assert numbers == {"s1": 2, "s2": 3, "s3": 4}
    session.ok("shutdown")
    store = StateStore(folder)
    try:
        assert store.read("s2").sha256 == kept["bundle_sha256"]
    finally:
        store.release()


def versions(folder):
    return sorted(path.name for path in (folder / "versions").iterdir())


def version_of(folder, name):
    return json.loads((folder / f"snapshots/{name}.json").read_bytes())["version"]


def test_a_version_whose_folder_is_gone_is_not_written_again(tmp_path):
    """같은 이름의 새 판이 1로 쓰이면 「옛 판」을 지우면서 자신을 지운다."""
    folder = tmp_path / "state/r1"
    with running(config=world_config(2, on_shutdown="suspend")) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("save", {"snapshot": "s1"})
        shutil.rmtree(folder / "versions/v000001")
        client.feed(2)
        client.ok("save", {"snapshot": "s1"})
        assert version_of(folder, "s1") == 2 and versions(folder) == ["v000002"]
        assert client.ok("restore", {"snapshot": "s1"})["pieces"] == 2
        client.ok("shutdown")
    assert events(tmp_path)[-1]["snapshot"] == "s1"
    with running(config=world_config(2)) as client:
        client.ok("session_start", start_payload(tmp_path))
        assert client.ok("restore", {"snapshot": "s1"})["pieces"] == 2
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert done(tmp_path)["status"] == "OK"


def test_the_number_of_another_snapshot_without_its_folder_is_not_taken(session, tmp_path):
    """그 번호를 다시 쓰면 s2의 manifest가 s1의 파일을 가리킨다."""
    folder = tmp_path / "state/r1"
    session.ok("save", {"snapshot": "s1"})
    session.ok("save", {"snapshot": "s2"})
    shutil.rmtree(folder / "versions/v000002")
    session.ok("save", {"snapshot": "s1"})
    assert version_of(folder, "s1") == 3 and versions(folder) == ["v000003"]
    assert session.ok("restore", {"snapshot": "s1"})["pieces"] == 2
    assert session.refused("restore", {"snapshot": "s2"}) == LEDGER_MISMATCH


def test_a_partial_folder_and_an_unreadable_manifest_are_no_obstacle(session, tmp_path):
    """저장하다 죽은 임시 폴더의 번호는 센다. 읽을 수 없는 manifest는 센 것이 없다."""
    folder = tmp_path / "state/r1"
    session.ok("save", {"snapshot": "s1"})
    (folder / "versions/v000006.partial").mkdir()
    (folder / "snapshots/broken.json").write_text("{")
    (folder / "snapshots/other.json").write_text('{"version": "9"}')
    session.ok("save", {"snapshot": "s2"})
    assert version_of(folder, "s2") == 7


def test_a_snapshot_manifest_under_another_name_is_not_read(session, tmp_path):
    folder = tmp_path / "state/r1/snapshots"
    session.ok("save", {"snapshot": "s1"})
    (folder / "s2.json").write_bytes((folder / "s1.json").read_bytes())
    assert session.refused("restore", {"snapshot": "s2"}) == LEDGER_MISMATCH
    assert session.ok("restore", {"snapshot": "s1"})["snapshot"] == "s1"


def test_a_folder_of_someone_else_is_left_alone(tmp_path):
    folder = tmp_path / "state/r1"
    folder.mkdir(parents=True)
    (folder / "notes.txt").write_text("mine")
    with running(config=world_config(2)) as client:
        assert client.refused("session_start", start_payload(tmp_path)) == BAD_REQUEST
    assert [path.name for path in folder.iterdir()] == ["notes.txt"]


# --- 열지 못한 세션의 상태 폴더 -----------------------------------------------------------


@pytest.mark.parametrize(
    "found",
    [
        {"lock": b"1234\n"},
        {},
        None,  # 폴더가 없다
        {"lock": b"", "source_ledger.jsonl": b""},  # 조각을 받지 못하고 끝난 세션의 것
    ],
)
def test_a_start_that_fails_leaves_the_state_folder_as_it_was(tmp_path, found):
    folder = tmp_path / "state/r1"
    if found is not None:
        folder.mkdir(parents=True)
        for name, data in found.items():
            (folder / name).write_bytes(data)
    opener = OpenBackendDouble(record={"revision": "e" * 40})  # 상태 폴더를 연 뒤에 실패한다
    with running(config=world_config(1), open_backend=opener) as client:
        assert client.refused("session_start", start_payload(tmp_path)) == REVISION_MISMATCH
        assert len(opener.backends) == 1
        assert folder.exists() == (found is not None)
        assert found is None or contents(folder) == found
    with running(config=world_config(1)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("save", {"snapshot": "s1"})
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert done(tmp_path)["status"] == "OK"


def test_an_abandoned_folder_keeps_what_was_there_and_is_free_again(tmp_path):
    """연 뒤에 생긴 것은 파일이든 폴더든 지운다."""
    folder = tmp_path / "state"
    folder.mkdir()
    (folder / "lock").write_bytes(b"kept")
    store = StateStore(folder)
    (folder / "source_ledger.jsonl").write_bytes(b"")
    (folder / "versions/v000001").mkdir(parents=True)
    (folder / "versions/v000001/parts.jsonl").write_bytes(b"new")
    (folder / "elsewhere").symlink_to(tmp_path)
    store.abandon()
    assert contents(folder) == {"lock": b"kept"} and len(list(folder.iterdir())) == 1
    StateStore(folder).release()  # 잠금은 풀렸다


# --- 저장과 복원 앞에 다시 읽는 source ledger ---------------------------------------------


def _without_its_last_line(path):
    path.write_bytes(b"".join(path.read_bytes().splitlines(keepends=True)[:-1]))


def _with_another_text(path):
    data = path.read_bytes()
    assert data.count(b"Piece 1.") == 1
    path.write_bytes(data.replace(b"Piece 1.", b"Piece 9."))


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
@pytest.mark.parametrize("damage", [_without_its_last_line, _with_another_text])
def test_nothing_is_saved_from_a_ledger_that_was_changed(tmp_path, damage, on_shutdown):
    folder = tmp_path / "state/r1"
    with running(config=world_config(2, on_shutdown=on_shutdown)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        client.ok("save", {"snapshot": "s1"})
        client.ok("end_feed")
        client.ask("i1")
        damage(folder / "source_ledger.jsonl")
        before = contents(tmp_path)
        assert client.refused("save", {"snapshot": "s1"}) == LEDGER_MISMATCH
        assert client.refused("save") == LEDGER_MISMATCH
        assert contents(tmp_path) == before
        assert versions(folder) == ["v000001"]
        client.ask("i2")  # 세션은 이어진다. 그 run은 이을 수 없다
        client.ok("shutdown")
    assert len(events(tmp_path, "save")) == 1 and events(tmp_path, "suspend") == []
    end = done(tmp_path)
    assert end["status"] == "INVALID"
    assert end["reason"] == CHANGED_LEDGER  # 거부가 둘이고 닫을 때 또 봐도 까닭은 하나다


# --- 저장본과 bundle manifest ----------------------------------------------------------


def test_the_bundle_manifest_says_where_the_state_came_from(session, tmp_path):
    first = session.ok("save", {"snapshot": "s1"})
    session.ok("end_feed")
    second = session.ok("save", {"snapshot": "s-2"})
    assert (first["snapshot"], second["snapshot"]) == ("s1", "s-2")
    assert first["state_digest"] == second["state_digest"] == session.digest()

    folder = tmp_path / "state/r1"
    raw = (folder / "snapshots/s-2.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == second["bundle_sha256"]
    record = json.loads(raw)
    (stored,) = (folder / "versions/v000002").iterdir()
    assert record == {
        "schema_version": "fcl.state-bundle/v0",
        "artifact_id": "r1/v2",
        "run_id": "r1",
        "snapshot": "s-2",
        "version": 2,
        "created_at": UTC,
        "parent_versions": ["r1/v1"],
        "source_root_ids": [ROOTS[1], ROOTS[2]],
        "base_model_revision": REVISION,
        "base_model_files": {"model.safetensors": HASH},
        "tokenizer_revision": HASH,
        "serialization_format": "fcl.adapter-files/v0",
        "content_hashes": {stored.name: hashlib.sha256(stored.read_bytes()).hexdigest()},
        "state_digest": session.digest(),
        "state_size": {
            "state_bytes": 16, "files": 0, "index_items": 0, "records": 2, "summary_tokens": 0,
            "store_bytes": None,
        },
        "tier": "in",
        "received_pieces": 2,
        "feed_ended": True,
        "source_ledger_lines": 2,
        "replay_recipe": {
            "group": "transformer", "arm": "ctx-full", "device": "cpu", "rendering": "doc",
            "arm_manifest_sha256": record["replay_recipe"]["arm_manifest_sha256"],
            "tiers": [{"tier": "in", "pieces": 2}, {"tier": "near", "pieces": 3}],
        },
    }  # fmt: skip
    start = json.loads((folder / "snapshots/s1.json").read_bytes())
    assert start["parent_versions"] == [] and start["feed_ended"] is False
    saved = [(e["snapshot"], e["bundle_sha256"]) for e in events(tmp_path, "save")]
    assert saved == [(s["snapshot"], s["bundle_sha256"]) for s in (first, second)]


def test_a_random_model_has_no_revision_in_the_bundle(tmp_path):
    opened = OpenBackendDouble(weights_origin="random-init", record={"revision": "0" * 40})
    opened._changes["revision"] = "0" * 40
    with running(config=world_config(1), open_backend=opened) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("save", {"snapshot": "s1"})
    record = json.loads((tmp_path / "state/r1/snapshots/s1.json").read_bytes())
    assert record["base_model_revision"] is None


def test_the_runtime_names_a_snapshot_without_a_name(session, tmp_path):
    assert session.refused("restore") == BAD_REQUEST  # 아직 저장한 것이 없다
    session.ok("save", {"snapshot": "auto-2"})
    named = session.ok("save")["snapshot"]
    assert named != "auto-2" and named.startswith("auto-")
    assert session.ok("restore")["snapshot"] == named  # 가장 나중에 저장한 것
    session.ok("save", {"snapshot": "auto-2"})  # 새 판이다
    assert session.ok("restore")["snapshot"] == "auto-2"
    assert session.refused("restore", {"snapshot": "s9"}) == BAD_REQUEST


def test_saving_a_name_again_replaces_only_that_snapshot(session, tmp_path):
    kept = session.ok("save", {"snapshot": "kept"})
    session.ok("save", {"snapshot": "s1"})
    session.ok("end_feed")
    session.feed(3, reopen=True)
    session.ok("save", {"snapshot": "s1"})
    names = sorted(path.name for path in (tmp_path / "state/r1/versions").iterdir())
    assert names == ["v000001", "v000003"]
    session.ok("shutdown")
    store = StateStore(tmp_path / "state/r1")
    try:
        assert store.read("kept").sha256 == kept["bundle_sha256"]
        assert store.read("s1").record["received_pieces"] == 3
    finally:
        store.release()


def _change_a_file(folder):
    path = next(folder.glob("versions/v000001/*"))
    path.write_bytes(path.read_bytes().replace(b"Piece 1.", b"Piece 9."))


def _add_a_file(folder):
    (folder / "versions/v000001/extra").write_text("x")


def _remove_the_files(folder):
    next(folder.glob("versions/v000001/*")).unlink()


def _change_the_manifest(folder):
    path = folder / "snapshots/s1.json"
    path.write_bytes(path.read_bytes().replace(b'"version":1', b'"version":"1"'))


def _add_a_link(folder):
    (folder / "versions/v000001/link").symlink_to(folder / "lock")


@pytest.mark.parametrize(
    "damage, code",
    [
        (_change_a_file, LEDGER_MISMATCH),
        (_add_a_file, LEDGER_MISMATCH),
        (_remove_the_files, LEDGER_MISMATCH),
        (_change_the_manifest, LEDGER_MISMATCH),
        (_add_a_link, INTERNAL),
    ],
)
def test_a_damaged_snapshot_is_not_restored(session, tmp_path, damage, code):
    session.ok("save", {"snapshot": "s1"})
    digest = session.digest()
    damage(tmp_path / "state/r1")
    assert session.refused("restore", {"snapshot": "s1"}) == code
    assert session.digest() == digest
    session.ok("end_feed")  # 세션은 그대로 이어진다


@pytest.mark.parametrize(
    "old, new, code",
    [
        (REVISION, "e" * 40, REVISION_MISMATCH),
        (f'"model.safetensors":"{HASH}"', f'"model.safetensors":"{"b" * 64}"', REVISION_MISMATCH),
        ('"arm":"ctx-full"', '"arm":"base"', BAD_REQUEST),
    ],
)
def test_a_snapshot_of_another_base_or_arm_is_not_restored(session, tmp_path, old, new, code):
    session.ok("save", {"snapshot": "s1"})
    path = tmp_path / "state/r1/snapshots/s1.json"
    data = path.read_text()
    assert data.count(old) == 1
    path.write_text(data.replace(old, new))
    digest = session.digest()
    assert session.refused("restore", {"snapshot": "s1"}) == code
    assert session.digest() == digest
    session.ok("end_feed")


# --- 복원할 저장본의 출처 ---------------------------------------------------------------


def contents(folder):
    """폴더의 모든 파일의 내용."""
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def _of_another_run(record):
    record["run_id"] = "r2"


def _of_a_later_line(record):
    assert record["source_ledger_lines"] == 2
    record["source_ledger_lines"] = 3


def _in_another_order(record):
    assert record["source_root_ids"] == [ROOTS[1], ROOTS[2]]
    record["source_root_ids"].reverse()


def _of_another_count(record):
    record["received_pieces"] = 1


def edit(path, change):
    """manifest의 값 하나만 고친다. 꼴은 그대로다."""
    record = json.loads(path.read_bytes())
    change(record)
    path.write_bytes(json_bytes(record) + b"\n")


class CountingRestoreAdapterDouble(AdapterDouble):
    restored: list

    def restore(self, directory):
        self.restored.append(directory.name)
        return super().restore(directory)


@pytest.mark.parametrize("after_task", [False, True])
@pytest.mark.parametrize(
    "change", [_of_another_run, _of_a_later_line, _in_another_order, _of_another_count]
)
def test_a_snapshot_that_does_not_fit_the_source_ledger_is_not_restored(
    tmp_path, monkeypatch, change, after_task
):
    """저장본은 source ledger의 끝 줄에서 만든 것이고, 고친 값 하나만 다르다."""
    restored = []
    monkeypatch.setattr(CountingRestoreAdapterDouble, "restored", restored, raising=False)
    with running(config=world_config(2), adapter=CountingRestoreAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        client.ok("save", {"snapshot": "s1"})
        path = tmp_path / "state/r1/snapshots/s1.json"
        kept = path.read_bytes()
        if after_task:
            client.ok("end_feed")
            client.ask("i1")
        edit(path, change)
        before = client.ok("status"), contents(tmp_path)
        back = {"snapshot": "s1", "reopen": True}
        assert client.refused("restore", back) == LEDGER_MISMATCH
        assert (client.ok("status"), contents(tmp_path)) == before and restored == []
        # 세션은 그 요청이 없었던 것처럼 이어진다. 맞는 저장본은 복원된다
        if after_task:
            client.ask("i2")
        path.write_bytes(kept)
        assert client.ok("restore", back)["pieces"] == 2 and restored == ["v000001"]
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    rows = check_metrics(metrics(tmp_path), complete=True)
    # 끝의 과제 구간은 i1만 묻는다. 그 칸에서 이미 물었으면 새 문항이 아니다
    tasks = [("task", "in", 2), ("feed", "in", 0)] if after_task else []
    last = ("task", "in", 0 if after_task else 1)
    assert segments(rows) == [("prep", None, 0), ("feed", "in", 2), *tasks, last]
    assert done(tmp_path)["status"] == "OK"


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
@pytest.mark.parametrize("after_task", [False, True])
@pytest.mark.parametrize("damage", [_without_its_last_line, _with_another_text])
def test_nothing_is_restored_over_a_ledger_that_was_changed(
    tmp_path, monkeypatch, damage, after_task, on_shutdown
):
    """저장본은 온전하고 source ledger의 파일만 다르다."""
    restored = []
    monkeypatch.setattr(CountingRestoreAdapterDouble, "restored", restored, raising=False)
    config = world_config(2, on_shutdown=on_shutdown)
    with running(config=config, adapter=CountingRestoreAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("save", {"snapshot": "s1"})
        client.feed(2)
        if after_task:
            client.ok("end_feed")
            client.ask("i1")
        damage(tmp_path / "state/r1/source_ledger.jsonl")
        before = client.ok("status"), contents(tmp_path)
        back = {"snapshot": "s1", "reopen": True}
        assert client.refused("restore", back) == LEDGER_MISMATCH
        assert client.refused("restore", back) == LEDGER_MISMATCH
        assert (client.ok("status"), contents(tmp_path)) == before and restored == []
        if not after_task:
            client.ok("end_feed")
        client.ask("i2")  # 세션은 이어지고 열린 구간도 그대로다
        client.ok("shutdown")
    assert segments(metrics(tmp_path)) == [
        ("prep", None, 0), ("feed", "in", 2), ("task", "in", 1 + after_task)
    ]  # fmt: skip
    assert events(tmp_path, "restore") == events(tmp_path, "suspend") == []
    end = done(tmp_path)
    assert (end["status"], end["reason"]) == ("INVALID", CHANGED_LEDGER)


def test_a_snapshot_is_compared_with_the_ledger_after_the_older_checks(session, tmp_path):
    """기반이나 arm이 다른 저장본은 전과 같은 코드로 거부한다. source ledger의 파일이 달라졌어도 같다."""
    session.ok("save", {"snapshot": "s1"})
    _without_its_last_line(tmp_path / "state/r1/source_ledger.jsonl")
    assert session.refused("restore", {"snapshot": "s9"}) == BAD_REQUEST  # 없는 저장본
    path = tmp_path / "state/r1/snapshots/s1.json"
    edit(path, _of_another_run)
    edit(path, lambda record: record.update(base_model_revision="e" * 40))
    assert session.refused("restore", {"snapshot": "s1"}) == REVISION_MISMATCH


def ledger_of(folder, *numbers):
    folder.mkdir()
    ledger = SourceLedger(folder, utc_now=lambda: UTC)
    for number in numbers:
        ledger.add(piece(number))
    return ledger


def test_a_ledger_is_replayed_to_a_line_without_writing(tmp_path):
    """줄마다의 유효한 root와 받은 수. 앞의 줄로 되돌린 줄이 든 기록이다."""
    ledger = ledger_of(tmp_path / "state", 1, 2)
    ledger.retract(ROOTS[1])
    ledger.replace(ROOTS[2], "Another.")
    other = root_id("p2", "Another.")
    ledger.rewind(2)
    ledger.add(piece(3))
    ledger.retract(ROOTS[2])
    ledger.add(piece(2))
    data = ledger.path.read_bytes()
    one, two, three = ROOTS[1], ROOTS[2], ROOTS[3]
    assert [ledger.replay(lines) for lines in range(9)] == [
        ([], 0), ([one], 1), ([one, two], 2), ([two], 2), ([other], 2), ([one, two], 2),
        ([one, two, three], 3), ([one, three], 3), ([one, three, two], 3),
    ]  # fmt: skip
    # 파일에서 다시 읽은 기록도 같은 답을 준다
    again = SourceLedger(tmp_path / "state", utc_now=lambda: UTC)
    assert again.replay(6) == ([one, two, three], 3) and again.received == 3
    assert [held.root_id for held in ledger.pieces] == [one, three, two]
    assert ledger.path.read_bytes() == data


@pytest.mark.parametrize("step", ["rewind", "replay"])
def test_a_ledger_has_no_line_after_its_last_one(tmp_path, step):
    ledger = ledger_of(tmp_path / "state", 1, 2)
    data = ledger.path.read_bytes()
    with pytest.raises(ContractError) as refused:
        getattr(ledger, step)(3)
    assert refused.value.code == LEDGER_MISMATCH
    assert ledger.path.read_bytes() == data
    assert (ledger.lines, len(ledger), ledger.received) == (2, 2, 2)


# --- 같은 세션의 복원 ------------------------------------------------------------------


def test_a_restore_after_a_task_opens_the_feed_of_that_tier_again(session, tmp_path):
    session.ok("end_feed")
    saved = session.ok("save", {"snapshot": "s1"})
    session.ask("i1")
    assert session.refused("restore", {"snapshot": "s1"}) == FEED_CLOSED
    restored = session.ok("restore", {"snapshot": "s1", "reopen": True})
    assert restored["state_digest"] == saved["state_digest"] and restored["pieces"] == 2
    assert session.ok("status")["state"] == "feed_open"
    session.ok("end_feed")
    session.ask("i1")
    session.feed(3, reopen=True)
    session.ok("end_feed")
    # 지난 칸의 저장본으로는 돌아가지 않는다. 거부한 요청은 아무것도 바꾸지 않는다
    before = session.digest()
    assert session.refused("restore", {"snapshot": "s1", "reopen": True}) == BAD_REQUEST
    assert session.digest() == before
    session.ask("i1")
    session.ok("shutdown")
    rows = check_metrics(metrics(tmp_path), complete=True)
    assert segments(rows) == [
        ("prep", None, 0), ("feed", "in", 2), ("task", "in", 1), ("feed", "in", 0),
        ("task", "in", 0), ("feed", "near", 1), ("task", "near", 1),
    ]  # fmt: skip
    (event,) = events(tmp_path, "restore")
    assert (event["snapshot"], event["count"], event["state_bytes"]) == ("s1", 2, 16)
    assert done(tmp_path)["status"] == "OK"


def test_a_restore_goes_back_to_the_pieces_of_the_snapshot(tmp_path):
    with running(config=world_config(3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("save", {"snapshot": "s1"})
        first_line = (tmp_path / "state/r1/source_ledger.jsonl").read_bytes()
        client.feed(2, 3)
        assert client.ok("restore", {"snapshot": "s1"})["pieces"] == 1
        assert client.ok("status")["session"]["pieces"] == 1
        # 되돌린 조각은 받지 않은 것이다: 칸을 채우려면 다시 넣는다
        assert client.refused("end_feed") == BAD_REQUEST
        client.feed(2, 3)
        client.ok("end_feed")
        digest = client.digest()
        client.ask("i1")
        client.ok("shutdown")
    assert digest == fresh_digest(tmp_path, piece(1), piece(2), piece(3))
    source = tmp_path / "state/r1/source_ledger.jsonl"
    assert source.read_bytes().startswith(first_line)
    actions = [(e["index"], e["action"], e.get("lines")) for e in lines(source)]
    assert actions == [
        (1, "add", None), (2, "add", None), (3, "add", None), (4, "restore", 1),
        (5, "add", None), (6, "add", None),
    ]  # fmt: skip
    # 복원은 입력이 아니다: 투입 구간의 입력은 넣은 조각 다섯이다
    rows = check_metrics(metrics(tmp_path), complete=True)
    assert segments(rows) == [("prep", None, 0), ("feed", "in", 5), ("task", "in", 1)]
    assert done(tmp_path)["status"] == "OK"


def test_a_restore_before_any_feed_is_in_a_prep_segment(tmp_path):
    with running(config=world_config(1)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("save", {"snapshot": "empty"})
        client.ok("restore")
        assert segments(metrics(tmp_path)) == [("prep", None, 0), ("prep", None, 0)]
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert done(tmp_path)["status"] == "OK"


def test_an_adapter_that_restores_another_state_ends_the_session(tmp_path):
    with running(config=world_config(2), adapter=doubles.ForgetfulAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        client.ok("save", {"snapshot": "s1"})
        assert client.refused("restore", {"snapshot": "s1"}) == INTERNAL
        assert client.refused("end_feed") == INTERNAL
        client.ok("shutdown")
    assert done(tmp_path)["status"] == "INVALID"


# --- 예외로 끝난 복원 --------------------------------------------------------------------


GAVE_UP = "the group gave up"


@pytest.mark.parametrize("code", [BUDGET_EXCEEDED, INTERNAL])
@pytest.mark.parametrize("applied", [True, False])  # 거짓이면 군의 state는 복원 앞의 것이다
@pytest.mark.parametrize(
    "earlier, goes_on, on_shutdown",
    [(True, True, "close"), (True, True, "suspend"), (True, False, "suspend"),
     (False, False, "suspend")],
    ids=["to the end", "to the end, suspend", "shutdown next", "first restore, shutdown next"],
)  # fmt: skip
def test_a_restore_that_the_group_fails_ends_the_session(
    tmp_path, monkeypatch, earlier, goes_on, on_shutdown, applied, code
):
    """조각 하나를 받은 run에서 빈 state의 저장본을 복원하다가 군이 예외를 올린다.

    예산의 코드여도 다른 코드와 같다. `earlier`는 과제 뒤에 되는 복원이 먼저 있는가, `goes_on`은 실패한 뒤에
    요청을 더 보내는가다.
    """
    adapter = doubles.failing_restore(
        monkeypatch, 1 + earlier, ContractError(code, GAVE_UP), applied=applied
    )
    folder = tmp_path / "state/r1"
    with running(config=world_config(1, on_shutdown=on_shutdown), adapter=adapter) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("save", {"snapshot": "empty"})
        client.feed(1)
        client.ok("end_feed")
        client.ok("save", {"snapshot": "full"})
        client.ask("i1")
        if earlier:
            client.ok("restore", {"snapshot": "full", "reopen": True})
        before = doubles.tree(folder)
        error = client.send("restore", {"snapshot": "empty", "reopen": True}).error
        assert (error.code, error.message) == (code, GAVE_UP)
        if goes_on:
            called = list(adapter.called)
            for op, payload in [
                ("end_feed", {}), ("ask", {**question("i1"), "mode": "gen"}),
                ("restore", {"snapshot": "full", "reopen": True}), ("save", {}),
            ]:  # fmt: skip
                assert client.refused(op, payload) == code, op
            assert adapter.called == called  # 군에 가지 않았다
            client.ok("status")
        client.ok("shutdown")
    # 원천 장부의 줄도 저장본도 그 복원의 앞과 같다
    assert doubles.tree(folder) == before and len(ledger_lines(tmp_path)) == 1
    assert len(events(tmp_path, "restore")) == earlier
    assert doubles.invalid(tmp_path)[:2] == [
        f"restore failed with {code}", "the feed was not ended"
    ]  # fmt: skip
    line = recorder.append_run_line(tmp_path / "ledger.tsv", tmp_path / "runs/r1", phase="P0-1")
    assert line["status"] == "INVALID"


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
@pytest.mark.parametrize("applied", [True, False])  # 거짓이면 군의 state는 복원 앞의 것이다
@pytest.mark.parametrize(
    "earlier", [True, False], ids=["after a restore to an ended feed", "first restore"]
)
def test_a_restore_that_ends_outside_the_contract_ends_the_session(
    tmp_path, monkeypatch, earlier, applied, on_shutdown
):
    """군의 restore가 계약의 오류가 아닌 예외를 올린다. 둘 다 과제 뒤의 복원이다."""
    adapter = doubles.failing_restore(
        monkeypatch, 1 + earlier, RuntimeError(GAVE_UP), applied=applied
    )
    with running(config=world_config(1, on_shutdown=on_shutdown), adapter=adapter) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("save", {"snapshot": "empty"})
        client.feed(1)
        client.ok("end_feed")
        client.ok("save", {"snapshot": "full"})
        client.ask("i1")
        if earlier:
            client.ok("restore", {"snapshot": "full", "reopen": True})
        error = client.send("restore", {"snapshot": "empty", "reopen": True}).error
        assert (error.code, error.message) == (INTERNAL, "RuntimeError")
        called = list(adapter.called)
        assert client.refused("end_feed") == INTERNAL
        assert client.refused("ask", {**question("i2"), "mode": "gen"}) == INTERNAL
        assert adapter.called == called  # 군에 가지 않았다
        client.ok("shutdown")
    assert len(events(tmp_path, "restore")) == earlier
    assert "restore failed with RuntimeError" in doubles.invalid(tmp_path)
    line = recorder.append_run_line(tmp_path / "ledger.tsv", tmp_path / "runs/r1", phase="P0-1")
    assert line["status"] == "INVALID"


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
@pytest.mark.parametrize("goes_on", [True, False])
@pytest.mark.parametrize("applied", [True, False])
def test_a_restore_that_the_group_fails_before_any_feed_ends_the_session(
    tmp_path, monkeypatch, applied, goes_on, on_shutdown
):
    adapter = doubles.failing_restore(
        monkeypatch, 1, ContractError(BUDGET_EXCEEDED, GAVE_UP), applied=applied
    )
    with running(config=world_config(1, on_shutdown=on_shutdown), adapter=adapter) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("save", {"snapshot": "empty"})
        assert client.refused("restore") == BUDGET_EXCEEDED
        if goes_on:
            called = list(adapter.called)
            pieces = {"pieces": [piece(1)]}
            assert client.refused("experience_add", pieces) == BUDGET_EXCEEDED
            assert adapter.called == called
        client.ok("shutdown")
    assert ledger_lines(tmp_path) == events(tmp_path, "restore") == []
    assert segments(metrics(tmp_path)) == [("prep", None, 0), ("prep", None, 0)]
    assert doubles.invalid(tmp_path)[0] == "restore failed with BUDGET_EXCEEDED"
    line = recorder.append_run_line(tmp_path / "ledger.tsv", tmp_path / "runs/r1", phase="P0-1")
    assert line["status"] == "INVALID"


# --- 철회와 교체 (V0-22) ---------------------------------------------------------------


def test_a_retracted_piece_leaves_the_state_it_was_never_in(tmp_path):
    with running(config=world_config(3, 4)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2, 3)
        client.ok("end_feed")
        client.ask("i1")
        source = tmp_path / "state/r1/source_ledger.jsonl"
        before = source.read_bytes()
        assert client.refused("source_retract", {"root_id": ROOTS[2]}) == FEED_CLOSED
        answer = client.ok("source_retract", {"root_id": ROOTS[2], "reopen": True})
        assert (answer["retracted_root_id"], answer["pieces"]) == (ROOTS[2], 2)
        assert answer["state_size"]["state_bytes"] == 16 and client.digest() == (
            answer["state_digest"]
        )
        retracted = answer["state_digest"]
        # 받은 서로 다른 조각은 여전히 셋이다: 칸이 찼고 다음 칸은 조각 하나다
        client.ok("end_feed")
        client.ask("i1")
        client.feed(4, reopen=True)
        client.ok("end_feed")
        after = client.digest()
        client.ask("i1")
        client.ok("shutdown")
    assert retracted == fresh_digest(tmp_path, piece(1), piece(3))
    assert after == fresh_digest(tmp_path / "two", piece(1), piece(3), piece(4))

    assert source.read_bytes().startswith(before)
    assert ledger_lines(tmp_path)[3] == {
        "index": 4, "at": UTC, "action": "retract", "root_id": ROOTS[2]
    }  # fmt: skip
    live = SourceLedger(tmp_path / "state/r1", utc_now=lambda: UTC)
    assert [p.root_id for p in live.pieces] == [ROOTS[1], ROOTS[3], ROOTS[4]]
    assert live.received == 4

    rows = check_metrics(metrics(tmp_path), complete=True)
    assert segments(rows) == [
        ("prep", None, 0), ("feed", "in", 3), ("task", "in", 1), ("feed", "in", 0),
        ("task", "in", 0), ("feed", "near", 1), ("task", "near", 1),
    ]  # fmt: skip
    (event,) = events(tmp_path, "rebuild")
    seen = {name: event[name] for name in (
        "rebuild", "reason", "root_id", "count", "state_bytes", "state_digest", "segment", "tier")}
    assert seen == {
        "rebuild": True, "reason": "source_retract", "root_id": ROOTS[2], "count": 2,
        "state_bytes": 16, "state_digest": retracted, "segment": "feed", "tier": "in",
    }  # fmt: skip
    assert done(tmp_path)["status"] == "OK"


def test_a_replaced_piece_keeps_its_place(tmp_path):
    changed = {**piece(1), "text": "Piece 1, corrected."}
    new_root = root_id("p1", "Piece 1, corrected.")
    with running(config=world_config(3, 4)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        before = ledger_lines(tmp_path)
        answer = client.ok("source_replace", {"root_id": ROOTS[1], "text": changed["text"]})
        assert (answer["retracted_root_id"], answer["root_id"]) == (ROOTS[1], new_root)
        assert answer["pieces"] == 2
        client.feed(3)  # 도중의 교체 뒤에도 같은 투입이 이어진다
        client.ok("end_feed")
        digest = client.digest()
        client.ask("i1")
        client.feed(4, reopen=True)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert digest == fresh_digest(tmp_path, changed, piece(2), piece(3))
    entries = ledger_lines(tmp_path)
    assert entries[:2] == before
    assert entries[2] == {
        "index": 3, "at": UTC, "action": "replace", "replaces": ROOTS[1], "root_id": new_root,
        "origin": "observed", **changed,
    }  # fmt: skip
    live = SourceLedger(tmp_path / "state/r1", utc_now=lambda: UTC)
    assert [p.root_id for p in live.pieces] == [new_root, ROOTS[2], ROOTS[3], ROOTS[4]]
    rows = check_metrics(metrics(tmp_path), complete=True)
    assert segments(rows)[1] == ("feed", "in", 3)
    inputs = [r["input_index"] for r in rows if r["row_type"] == "state" and r["segment"] == "feed"]
    assert inputs == [1, 2, None, 3, None, 1, None]  # 교체와 두 투입의 끝에는 순번이 없다
    (event,) = events(tmp_path, "rebuild")
    assert (event["reason"], event["count"], event["state_bytes"]) == ("source_replace", 2, 27)
    assert done(tmp_path)["status"] == "OK"


def test_a_retracted_piece_can_be_given_again(tmp_path):
    with running(config=world_config(2)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        client.ok("source_retract", {"root_id": ROOTS[1]})
        # 철회했어도 둘을 받은 것이다. 받은 적이 있는 조각만 다시 들어간다
        assert client.refused("experience_add", {"pieces": [piece(3)]}) == BAD_REQUEST
        client.feed(1)
        client.ok("end_feed")
        digest = client.digest()
    assert digest == fresh_digest(tmp_path, piece(2), piece(1))


def test_a_piece_given_again_never_makes_more_than_the_tier(session, tmp_path):
    """교체로 빠진 옛 조각은 이미 받은 것이지만, 다시 넣으면 유효한 조각이 칸의 수를 넘는다."""
    source = tmp_path / "state/r1/source_ledger.jsonl"
    session.ok("source_replace", {"root_id": ROOTS[1], "text": "Other."})
    before = (source.read_bytes(), session.digest(), metrics(tmp_path))
    assert session.refused("experience_add", {"pieces": [piece(1)]}) == BAD_REQUEST
    assert (source.read_bytes(), session.digest(), metrics(tmp_path)) == before
    assert session.ok("status")["session"]["pieces"] == 2
    # 철회한 조각은 다시 들어가고, 유효한 수가 칸의 수로 돌아온다
    session.ok("source_retract", {"root_id": ROOTS[2]})
    assert session.ok("status")["session"]["pieces"] == 1
    session.feed(2)
    assert session.ok("status")["session"]["pieces"] == 2
    session.ok("end_feed")


def test_a_source_that_cannot_be_changed_is_refused(session, tmp_path):
    before = ((tmp_path / "state/r1/source_ledger.jsonl").read_bytes(), session.digest())
    assert session.refused("source_retract", {"root_id": ROOTS[5]}) == BAD_REQUEST
    replace = {"root_id": ROOTS[1], "text": "Piece 1."}  # 같은 글
    assert session.refused("source_replace", replace) == BAD_REQUEST
    replace = {"root_id": ROOTS[5], "text": "Something."}
    assert session.refused("source_replace", replace) == BAD_REQUEST
    after = ((tmp_path / "state/r1/source_ledger.jsonl").read_bytes(), session.digest())
    assert after == before
    session.ok("source_retract", {"root_id": ROOTS[1]})
    assert session.refused("source_retract", {"root_id": ROOTS[1]}) == BAD_REQUEST


def test_a_replacement_equal_to_another_piece_is_refused(tmp_path):
    notes = [{"kind": "user-answer", "text": text} for text in ("One.", "Two.")]
    payload = start_payload(tmp_path, seeds={"world_seed": None})
    with running() as client:
        client.ok("session_start", payload)
        client.ok("experience_add", {"pieces": notes})
        replace = {"root_id": root_id(None, "One."), "text": "Two."}
        assert client.refused("source_replace", replace) == BAD_REQUEST
        assert client.ok("status")["session"]["pieces"] == 2


class FailingRebuildAdapterDouble(AdapterDouble):
    """철회한 state를 만들다가 예외를 낸다."""

    def retract_source(self, root_id, remaining):
        raise RuntimeError("the adapter broke")


def test_a_rebuild_that_fails_ends_the_session(tmp_path):
    with running(config=world_config(2), adapter=FailingRebuildAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        assert client.refused("source_retract", {"root_id": ROOTS[1]}) == INTERNAL
        assert client.refused("end_feed") == INTERNAL
        client.ok("shutdown")
    assert done(tmp_path)["status"] == "INVALID"


# --- 재구성과 예산 ---------------------------------------------------------------------


@pytest.mark.parametrize("after_task", [False, True])
def test_a_rebuild_over_the_state_limit_stops_the_run(tmp_path, after_task):
    limit = {"state_bytes": 20}  # 조각 하나가 8 bytes다
    with running(config=world_config(2)) as client:
        client.ok("session_start", start_payload(tmp_path, budget=limit))
        client.feed(1, 2)
        if after_task:
            client.ok("end_feed")
            client.ask("i1")
        replace = {"root_id": ROOTS[1], "text": "A longer piece."}  # 15 + 8 = 23
        assert client.refused("source_replace", {**replace, "reopen": True}) == BUDGET_EXCEEDED
        assert client.refused("end_feed") == BUDGET_EXCEEDED
        assert client.ok("status")["session"]["pieces"] == 2
        client.ok("shutdown")
    names = [event["event"] for event in events(tmp_path)]
    assert names.index("budget-exceeded") == names.index("rebuild") + 1
    (rebuilt,), (exceeded,) = events(tmp_path, "rebuild"), events(tmp_path, "budget-exceeded")
    assert rebuilt["state_bytes"] == 23 and exceeded["reason"] == "state_bytes"
    # 그 크기의 행이 장부에 있어 장부만 보는 판정도 초과다. 과제 뒤의 교체는 장부만 보면 온전하다
    rows = check_metrics(metrics(tmp_path), complete=after_task)
    assert max(r["state_bytes"] for r in rows if r["row_type"] == "state") == 23
    judged = check_budget(rows, Budget.from_mapping(limit), complete=after_task)
    assert [(over.item, over.value) for over in judged.exceeded] == [("state_bytes", 23)]
    # 투입이 열린 채 끝난 run이다. 까닭은 예산이 먼저다
    end = done(tmp_path)
    assert end["status"] == "INVALID"
    first = "over the budget of state_bytes; the feed was not ended"
    assert end["reason"] == first if after_task else end["reason"].startswith(f"{first}; ")


def test_a_rebuild_within_the_limit_goes_on(tmp_path):
    with running(config=world_config(2)) as client:
        client.ok("session_start", start_payload(tmp_path, budget={"state_bytes": 23}))
        client.feed(1, 2)
        client.ok("source_replace", {"root_id": ROOTS[1], "text": "A longer piece."})
        client.ok("end_feed")
        client.ok("ask", {**question("i1"), "mode": "gen"})
        client.ok("shutdown")
    assert events(tmp_path, "budget-exceeded") == []
    assert done(tmp_path)["status"] == "OK"


def state_sizes(root):
    """투입 구간의 state 행의 (순번, 크기)."""
    return [(r["input_index"], r["state_bytes"]) for r in metrics(root)
            if r["row_type"] == "state" and r["segment"] == "feed"]  # fmt: skip


def totals(root):
    found = json.loads((root / "runs/r1/totals.json").read_bytes())
    return found["state_bytes_end"], found["state_bytes_max"]


def test_the_largest_size_stays_when_the_state_becomes_smaller(tmp_path):
    with running(config=world_config(2)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        replace = {"root_id": ROOTS[1], "text": "A longer piece."}
        new = client.ok("source_replace", replace)["root_id"]  # 23
        client.ok("source_retract", {"root_id": new})  # 8
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    rows = check_metrics(metrics(tmp_path), complete=True)
    assert state_sizes(tmp_path) == [(1, 8), (2, 16), (None, 23), (None, 8), (None, 8)]
    assert budget_values(rows)["state_bytes"] == 23
    assert totals(tmp_path) == (8, 23) and done(tmp_path)["status"] == "OK"


def test_a_restore_inside_a_feed_has_its_size(tmp_path):
    """철회해 작아진 뒤 앞의 저장본으로 돌아간다. 마지막 크기는 저장본의 것이다."""
    with running(config=world_config(2)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        client.ok("save", {"snapshot": "s1"})
        client.ok("source_retract", {"root_id": ROOTS[1]})
        client.ok("restore", {"snapshot": "s1"})
        assert state_sizes(tmp_path) == [(1, 8), (2, 16), (None, 8), (None, 16)]
        client.ok("shutdown")
    assert totals(tmp_path) == (16, 16)


class HeavyRestoreAdapterDouble(AdapterDouble):
    """복원한 state의 크기가 저장할 때보다 크다(색인을 다시 만드는 군 등)."""

    def restore(self, directory):
        super().restore(directory)
        return StateChange(StateSize(state_bytes=99))


def test_a_restore_over_the_limit_stops_the_run(tmp_path):
    limit = {"state_bytes": 20}
    with running(config=world_config(2), adapter=HeavyRestoreAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path, budget=limit))
        client.feed(1, 2)
        client.ok("save", {"snapshot": "s1"})
        assert client.refused("restore", {"snapshot": "s1"}) == BUDGET_EXCEEDED
        assert client.refused("end_feed") == BUDGET_EXCEEDED
        client.ok("shutdown")
    assert state_sizes(tmp_path) == [(1, 8), (2, 16), (None, 99)]
    rows = check_metrics(metrics(tmp_path))
    assert check_budget(rows, Budget.from_mapping(limit), complete=False).exceeded
    assert done(tmp_path)["reason"].startswith("over the budget of state_bytes; ")


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
def test_a_restore_over_the_limit_is_not_a_failed_one(tmp_path, on_shutdown):
    """군은 돌아왔고 state는 저장본의 것이다. 크기를 적다가 넘긴 것은 세션을 끝낼 까닭이 아니다."""
    config = world_config(2, on_shutdown=on_shutdown)
    with running(config=config, adapter=HeavyRestoreAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path, budget={"state_bytes": 20}))
        client.feed(1, 2)
        client.ok("save", {"snapshot": "s1"})
        assert client.refused("restore", {"snapshot": "s1"}) == BUDGET_EXCEEDED
        client.ok("shutdown")
    assert len(events(tmp_path, "restore")) == 1
    if on_shutdown == "suspend":
        assert events(tmp_path)[-1]["event"] == "suspend"
    else:
        assert doubles.invalid(tmp_path)[:2] == [
            "over the budget of state_bytes", "the feed was not ended"
        ]  # fmt: skip


def test_an_end_of_a_feed_after_a_restore_has_its_size(tmp_path, monkeypatch):
    """끝난 투입의 저장본으로 돌아가 다시 부른 end_feed가 state를 키운다."""
    monkeypatch.setattr(doubles.SummingAdapterDouble, "sizes", [47, 5])
    with running(config=world_config(1), adapter=doubles.SummingAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")  # 8 + 47
        client.ok("save", {"snapshot": "s1"})
        client.ask("i1")
        client.ok("restore", {"snapshot": "s1", "reopen": True})
        assert client.refused("end_feed") == INTERNAL  # + 5
        assert client.refused("ask", {**question("i1"), "mode": "gen"}) == INTERNAL
        client.ok("shutdown")
    assert state_sizes(tmp_path) == [(1, 8), (None, 55), (None, 55), (None, 60)]
    assert totals(tmp_path) == (60, 60)
    end = done(tmp_path)
    assert end["status"] == "INVALID"
    assert end["reason"] == "end_feed changed a state that was fed to the end"


def test_every_snapshot_says_whether_the_feed_was_ended(tmp_path):
    """요청마다 바로 뒤에 저장한다. 과제 뒤의 것들은 세션의 상태만으로는 알 수 없다."""
    with running(config=world_config(2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))

        def after(op, payload=None):
            client.ok(op, payload)
            client.ok("save", {"snapshot": "now"})
            return json.loads((tmp_path / "state/r1/snapshots/now.json").read_bytes())["feed_ended"]

        assert after("experience_add", {"pieces": [piece(1), piece(2)]}) is False
        assert after("end_feed") is True
        assert after("ask", {**question("i1"), "mode": "gen"}) is True
        back = {"root_id": ROOTS[1], "text": "Another.", "reopen": True}
        assert after("source_replace", back) is False
        assert after("end_feed") is True
        assert after("ask", {**question("i1"), "mode": "gen"}) is True
        assert after("source_retract", {"root_id": ROOTS[2], "reopen": True}) is False
        assert after("end_feed") is True
        assert after("ask", {**question("i1"), "mode": "gen"}) is True
        client.ok("save", {"snapshot": "ended"})
        assert after("restore", {"snapshot": "ended", "reopen": True}) is True
        # 이미 있는 조각만 보낸 요청은 넣은 것이 없다
        given = {**piece(1), "text": "Another."}
        assert after("experience_add", {"pieces": [given]}) is True
        assert after("end_feed") is True
        assert after("ask", {**question("i1"), "mode": "gen"}) is True
        assert after("experience_add", {"pieces": [piece(3)], "reopen": True}) is False
        assert after("end_feed") is True
        client.ask("i1")
        client.ok("shutdown")
    assert (done(tmp_path)["status"], done(tmp_path)["reason"]) == ("OK", None)


def test_a_run_closed_right_after_going_back_to_an_ended_feed_is_invalid(tmp_path):
    """저장본의 투입은 끝났지만, 복원이 연 투입 구간을 끝내지 않았다."""
    with running(config=world_config(1)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ok("save", {"snapshot": "s1"})
        client.ask("i1")
        client.ok("restore", {"snapshot": "s1", "reopen": True})
        client.ok("shutdown")
    assert (done(tmp_path)["status"], done(tmp_path)["reason"]) == (
        "INVALID", "the feed was not ended"
    )  # fmt: skip


def test_a_snapshot_of_an_ended_feed_stays_ended_until_something_is_fed(tmp_path):
    """복원한 뒤에 만든 저장본도 투입을 끝낸 state의 것이다."""
    def ended(name):
        path = tmp_path / f"state/r1/snapshots/{name}.json"
        return json.loads(path.read_bytes())["feed_ended"]

    with running(config=world_config(2)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        client.ok("save", {"snapshot": "open"})
        client.ok("end_feed")
        client.ok("save", {"snapshot": "ended"})
        client.ok("restore", {"snapshot": "ended", "reopen": True})
        client.ok("save", {"snapshot": "again"})
        client.ok("restore", {"snapshot": "again"})
        client.ok("end_feed")
        client.ask("i1")
        client.ok("restore", {"snapshot": "again", "reopen": True})
        client.ok("source_retract", {"root_id": ROOTS[1]})
        client.ok("save", {"snapshot": "changed"})
        client.ok("restore", {"snapshot": "open"})
        client.ok("save", {"snapshot": "open-again"})
        client.ok("end_feed")
        client.ok("shutdown")
    found = {name: ended(name) for name in ("open", "ended", "again", "changed", "open-again")}
    assert found == {
        "open": False, "ended": True, "again": True, "changed": False, "open-again": False
    }  # fmt: skip
    assert done(tmp_path)["status"] == "OK"


@pytest.mark.parametrize("change", ["experience_add", "source_retract", "source_replace"])
def test_an_ended_feed_that_was_changed_after_its_restore_may_grow_at_its_end(
    tmp_path, monkeypatch, change
):
    payload = {
        "experience_add": {"pieces": [piece(2)]},
        "source_retract": {"root_id": ROOTS[1]},
        "source_replace": {"root_id": ROOTS[1], "text": "Another."},
    }[change]
    monkeypatch.setattr(doubles.SummingAdapterDouble, "sizes", [4, 5])
    with running(adapter=doubles.SummingAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path, seeds={"world_seed": None}))
        client.feed(1)
        client.ok("end_feed")
        client.ok("save", {"snapshot": "s1"})
        client.ask("i1")
        client.ok("restore", {"snapshot": "s1", "reopen": True})
        client.ok(change, payload)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    # 철회와 교체의 재구성은 만든 글을 버리고 조각만 남긴다
    last = {"experience_add": 8 + 4 + 8, "source_retract": 0, "source_replace": 8}[change]
    assert state_sizes(tmp_path)[-1] == (None, last + 5)
    assert done(tmp_path)["status"] == "OK"


def test_a_feed_restored_in_its_middle_may_grow_at_its_end(tmp_path, monkeypatch):
    """조각은 다 넣었지만 투입을 끝내기 앞의 저장본이다."""
    monkeypatch.setattr(doubles.SummingAdapterDouble, "sizes", [4, 5])
    with running(config=world_config(1), adapter=doubles.SummingAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("save", {"snapshot": "s1"})
        client.ok("end_feed")
        client.ask("i1")
        client.ok("restore", {"snapshot": "s1", "reopen": True})
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert state_sizes(tmp_path) == [(1, 8), (None, 12), (None, 8), (None, 13)]
    assert done(tmp_path)["status"] == "OK"


# --- state를 바꾸는 save ------------------------------------------------------------------


@pytest.fixture
def group(monkeypatch):
    return doubles.drifting(monkeypatch)


def break_the_call(monkeypatch, name):
    """군의 그 method가 들어가자마자 예외로 끝난다."""

    def fail(self):
        raise RuntimeError("the adapter broke")

    monkeypatch.setattr(doubles.ReachingAdapterDouble, "where", name)
    monkeypatch.setattr(doubles.ReachingAdapterDouble, "reach", fail)


def manifest_of(folder, name):
    return json.loads((folder / f"snapshots/{name}.json").read_bytes())


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
@pytest.mark.parametrize("fails", [False, True])  # 참이면 state를 바꾸고 예외로 끝난다
@pytest.mark.parametrize("earlier", [False, True])  # 참이면 같은 이름의 저장본이 이미 있다
@pytest.mark.parametrize("when", ["feed open", "feed closed", "asked"])
def test_a_save_that_changes_the_state_is_not_published(
    tmp_path, monkeypatch, group, when, earlier, fails, on_shutdown
):
    folder = tmp_path / "state/r1"
    with running(config=world_config(2, on_shutdown=on_shutdown), adapter=group) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        if earlier:
            client.ok("save", {"snapshot": "s1"})
        if when != "feed open":
            client.ok("end_feed")
        if when == "asked":
            client.ask("i1")
        digest, before = client.digest(), doubles.tree(folder)
        assert ("snapshots" in before) == ("versions" in before) == earlier
        if fails:
            break_the_call(monkeypatch, "save")
        group.after.append(("save", doubles.note))
        assert client.refused("save", {"snapshot": "s1"}) == STATE_MUTATED
        assert group.after == [] and doubles.tree(folder) == before
        for op, payload in [
            ("save", {"snapshot": "s1"}), ("ask", {**question("i1"), "mode": "gen"}),
            ("restore", {"snapshot": "s1", "reopen": True}),
        ]:  # fmt: skip
            assert client.refused(op, payload) == STATE_MUTATED, op
        changed = client.digest()
        client.ok("shutdown")
    assert doubles.tree(folder) == before
    (mutated,) = events(tmp_path, "state-mutated")
    assert mutated["state_digest"] == changed != digest
    assert len(events(tmp_path, "save")) == earlier
    assert doubles.invalid(tmp_path)[0] == "save failed with STATE_MUTATED"


@pytest.mark.parametrize("ended", [False, True])
def test_a_suspension_whose_own_save_changes_the_state_ends_the_run(tmp_path, group, ended):
    with running(config=world_config(2, on_shutdown="suspend"), adapter=group) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        if ended:
            client.ok("end_feed")
            client.ask("i1")
        before = doubles.tree(tmp_path / "state")
        group.after.append(("save", doubles.note))
        client.ok("shutdown")  # 응답은 전과 같다. 까닭은 이벤트와 DONE에 있다
        assert group.after == []
    assert doubles.tree(tmp_path / "state") == before
    assert len(events(tmp_path, "state-mutated")) == 1 and events(tmp_path, "save") == []
    assert doubles.invalid(tmp_path)[0] == "save failed with STATE_MUTATED"


def test_a_state_changed_before_a_save_is_not_saved(tmp_path, group):
    """앞의 저장과 이 저장 사이에 바뀌었다. 군의 save는 불리지 않는다."""
    folder = tmp_path / "state/r1"
    with running(config=world_config(2), adapter=group) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        client.ok("save", {"snapshot": "s1"})
        doubles.drift(client)
        before = doubles.tree(folder)
        assert client.refused("save", {"snapshot": "s2"}) == STATE_MUTATED
        assert group.called.count("save") == 1 and doubles.tree(folder) == before
        client.ok("shutdown")
    assert len(events(tmp_path, "state-mutated")) == len(events(tmp_path, "save")) == 1
    assert doubles.invalid(tmp_path)[0] == "the check before save failed with STATE_MUTATED"


# --- 제자리에 놓은 뒤와 앞의 실패 ------------------------------------------------------------------


def fail_one_sync(monkeypatch, path):
    """그 경로의 fsync 한 번만 실패한다. 실패한 다음에는 돌려준 목록이 빈다."""
    fsync, left = os.fsync, [os.path.realpath(path)]

    def call(descriptor):
        if left and os.readlink(f"/proc/self/fd/{descriptor}") == left[0]:
            left.clear()
            raise OSError(errno.EIO, "the disk broke")
        fsync(descriptor)

    monkeypatch.setattr(os, "fsync", call)
    return left


UNFINISHED = "a save was not finished after its snapshot was in place (OSError)"


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
@pytest.mark.parametrize("unsynced", ["snapshots", "."])
def test_a_save_that_fails_after_its_manifest_is_in_place_is_not_a_save(
    tmp_path, monkeypatch, unsynced, on_shutdown
):
    folder = tmp_path / "state/r1"
    with running(config=world_config(3, on_shutdown=on_shutdown)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        first = client.ok("save", {"snapshot": "s1"})
        client.feed(3)
        left = fail_one_sync(monkeypatch, folder / unsynced)
        assert client.refused("save", {"snapshot": "s1"}) == INTERNAL and left == []
        # 그 이름은 이미 새 판을 가리킨다. 새 판이 디스크에 남을지 모르므로 앞 판의 폴더도 남긴다
        assert version_of(folder, "s1") == 2 and versions(folder) == ["v000001", "v000002"]
        before = contents(tmp_path)
        assert client.refused("restore", {"snapshot": "s1"}) == LEDGER_MISMATCH
        assert client.refused("restore") == LEDGER_MISMATCH  # 번호가 가장 큰 것도 그것이다
        assert contents(tmp_path) == before
        client.ok("end_feed")  # 세션은 이어진다
        client.ask("i1")
        second = client.ok("save", {"snapshot": "s2"})
        assert manifest_of(folder, "s2")["parent_versions"] == ["r1/v1"]
        assert client.ok("restore", {"snapshot": "s2", "reopen": True})["pieces"] == 3
        client.ok("end_feed")
        client.ask("i2")
        client.ok("shutdown")
    saved = [(e["snapshot"], e["bundle_sha256"]) for e in events(tmp_path, "save")]
    assert saved == [("s1", first["bundle_sha256"]), ("s2", second["bundle_sha256"])]
    assert doubles.invalid(tmp_path) == [UNFINISHED]


@pytest.mark.parametrize("unsynced", ["snapshots", "."])
def test_a_suspension_whose_own_save_is_not_finished_ends_the_run(
    tmp_path, monkeypatch, unsynced
):
    with running(config=world_config(1, on_shutdown="suspend")) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        left = fail_one_sync(monkeypatch, tmp_path / "state/r1" / unsynced)
        client.ok("shutdown")
        assert left == []
    assert events(tmp_path, "save") == []
    assert doubles.invalid(tmp_path)[0] == UNFINISHED


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
@pytest.mark.parametrize(
    "step",
    [
        "versions/v000002.partial/parts.jsonl",
        "versions/v000002.partial",
        "versions",
        "snapshots/.s1.json.partial",
        "replace",
    ],
)
def test_a_save_that_fails_before_its_manifest_is_in_place_changes_nothing(
    tmp_path, monkeypatch, step, on_shutdown
):
    folder = tmp_path / "state/r1"
    with running(config=world_config(3, on_shutdown=on_shutdown)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        client.ok("save", {"snapshot": "s1"})
        client.feed(3)
        before = doubles.tree(folder)
        with monkeypatch.context() as patch:
            if step == "replace":
                patch.setattr(os, "replace", lambda *args: os.stat(tmp_path / "nowhere"))
            else:
                fail_one_sync(patch, folder / step)
            assert client.refused("save", {"snapshot": "s1"}) == INTERNAL
        assert doubles.tree(folder) == before
        assert client.ok("restore", {"snapshot": "s1"})["pieces"] == 2
        client.feed(3)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("save", {"snapshot": "s2"})
        assert version_of(folder, "s2") == 3  # 실패한 저장의 번호도 다시 쓰지 않는다
        client.ok("shutdown")
    if on_shutdown == "suspend":
        assert events(tmp_path)[-1]["event"] == "suspend"
    else:
        assert (done(tmp_path)["status"], done(tmp_path)["reason"]) == ("OK", None)


# --- 옛 판의 폴더와 판의 번호 -----------------------------------------------------------------------


def test_a_copied_manifest_does_not_take_the_files_of_its_snapshot(tmp_path):
    """s1의 manifest를 s2의 이름으로 복사해 둔 폴더에서 s2로 저장한다."""
    folder = tmp_path / "state/r1"
    with running(config=world_config(3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        first = client.ok("save", {"snapshot": "s1"})
        shutil.copyfile(folder / "snapshots/s1.json", folder / "snapshots/s2.json")
        client.feed(3)
        client.ok("save", {"snapshot": "s2"})
        assert versions(folder) == ["v000001", "v000002"]
        client.ok("save", {"snapshot": "s2"})  # 이제는 제 이름의 것이다. 옛 판은 지워진다
        assert versions(folder) == ["v000001", "v000003"]
        restored = client.ok("restore", {"snapshot": "s1"})
        assert (restored["pieces"], restored["state_digest"]) == (2, first["state_digest"])
        client.feed(3)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert (done(tmp_path)["status"], done(tmp_path)["reason"]) == ("OK", None)


def _under_another_name(folder):
    """s2의 자리에 s1의 manifest가 있고 s1의 자리는 비었다."""
    (folder / "snapshots/s1.json").replace(folder / "snapshots/s2.json")
    return "v000001"


def _by_another_run(folder):
    edit(folder / "snapshots/s2.json", _of_another_run)
    return "v000002"


def _pointed_to_twice(folder):
    shutil.copyfile(folder / "snapshots/s2.json", folder / "snapshots/s3.json")
    return "v000002"


def _beside_an_unreadable_one(folder):
    (folder / "snapshots/s3.json").write_text("{")
    return "v000002"


@pytest.mark.parametrize(
    "prepare",
    [_under_another_name, _by_another_run, _pointed_to_twice, _beside_an_unreadable_one],
)
def test_a_version_that_may_be_of_another_snapshot_is_kept(session, tmp_path, prepare):
    folder = tmp_path / "state/r1"
    session.ok("save", {"snapshot": "s1"})
    session.ok("save", {"snapshot": "s2"})
    kept = prepare(folder)
    files = contents(folder / "versions" / kept)
    session.ok("save", {"snapshot": "s2"})  # 저장은 된다
    assert version_of(folder, "s2") == 3
    assert files and contents(folder / "versions" / kept) == files
    assert session.ok("restore", {"snapshot": "s2"})["pieces"] == 2


def fail_reads(monkeypatch, path, times):
    """그 파일을 읽는 일이 `times`번 실패한다. 다 실패한 다음에는 돌려준 목록이 빈다."""
    read, left = Path.read_bytes, [path] * times

    def call(self):
        if self in left:
            left.pop()
            raise OSError(errno.EIO, "the disk broke")
        return read(self)

    monkeypatch.setattr(Path, "read_bytes", call)
    return left


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
@pytest.mark.parametrize("failures, version", [(0, 3), (1, 2), (2, 2)])
def test_a_save_never_deletes_the_version_it_just_wrote(
    tmp_path, monkeypatch, failures, version, on_shutdown
):
    """run 이름이 같은 다른 실행의 s2(판 2)가 manifest만 옮겨져 있고, s2로 저장한다.

    번호를 셀 때 그 manifest를 읽지 못하면 새 판도 2다. 옛 판을 고를 때는 읽혀, 옛 판의 폴더가 새 판의
    것이다(실패가 한 번일 때다. 두 번이면 옛 판을 고르지 못한다).
    """
    twin, folder = tmp_path / "twin", tmp_path / "state/r1"
    with running(config=world_config(2)) as client:
        client.ok("session_start", start_payload(twin))
        client.feed(1)
        client.ok("save", {"snapshot": "s1"})
        client.ok("save", {"snapshot": "s2"})
    config = world_config(2, on_shutdown=on_shutdown)
    with running(config=config) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        client.ok("save", {"snapshot": "s1"})
        client.ok("end_feed")
        shutil.copyfile(twin / "state/r1/snapshots/s2.json", folder / "snapshots/s2.json")
        assert version_of(folder, "s2") == 2 and versions(folder) == ["v000001"]
        with monkeypatch.context() as patch:
            left = fail_reads(patch, folder / "snapshots/s2.json", failures)
            saved = client.ok("save", {"snapshot": "s2"})
            assert left == []
        written = f"v{version:06d}"
        assert version_of(folder, "s2") == version and versions(folder) == ["v000001", written]
        hashes = {
            name: hashlib.sha256(data).hexdigest()
            for name, data in contents(folder / "versions" / written).items()
        }
        assert hashes == manifest_of(folder, "s2")["content_hashes"] != {}
        client.ask("i1")
        if on_shutdown == "close":
            restored = client.ok("restore", {"snapshot": "s2", "reopen": True})
            assert (restored["pieces"], restored["state_digest"]) == (2, saved["state_digest"])
            client.ok("end_feed")
            client.ask("i2")
        client.ok("shutdown")
    if on_shutdown == "suspend":
        last = events(tmp_path)[-1]  # 스스로 저장하지 않았다: s2가 지금 state의 것이다
        assert (last["event"], last["snapshot"]) == ("suspend", "s2")
        assert last["bundle_sha256"] == saved["bundle_sha256"]
        with running(config=world_config(2)) as client:
            client.ok("session_start", start_payload(tmp_path))
            assert client.ok("restore")["state_digest"] == saved["state_digest"]
            client.ok("end_feed")
            client.ask("i2")
            client.ok("shutdown")
    assert (done(tmp_path)["status"], done(tmp_path)["reason"]) == ("OK", None)
    line = recorder.append_run_line(tmp_path / "ledger.tsv", tmp_path / "runs/r1", phase="P0-1")
    assert line["status"] == "OK"


def lose_the_snapshot(folder, name):
    """그 저장본의 판 폴더와 manifest를 함께 지운다. 상태 폴더에 그 번호가 남지 않는다."""
    shutil.rmtree(folder / f"versions/v{version_of(folder, name):06d}")
    (folder / f"snapshots/{name}.json").unlink()


@pytest.mark.parametrize("earlier", [0, 1])
def test_the_number_of_a_lost_snapshot_is_not_issued_again(session, tmp_path, earlier):
    folder = tmp_path / "state/r1"
    for _ in range(earlier):
        session.ok("save", {"snapshot": "s0"})
    session.ok("save", {"snapshot": "s1"})
    lose_the_snapshot(folder, "s1")
    session.ok("save", {"snapshot": "s2"})
    record = manifest_of(folder, "s2")
    assert (record["version"], record["artifact_id"]) == (earlier + 2, f"r1/v{earlier + 2}")
    assert record["parent_versions"] == [f"r1/v{earlier + 1}"]


def test_the_number_of_a_snapshot_that_was_only_read_is_not_issued_again(session, tmp_path):
    """세션이 도는 동안 놓였다가 사라진 남의 저장본이다. 복원은 거부했지만 번호는 보았다."""
    folder = tmp_path / "state/r1"
    session.ok("save", {"snapshot": "s1"})
    shutil.copytree(folder / "versions/v000001", folder / "versions/v000009")
    shutil.copyfile(folder / "snapshots/s1.json", folder / "snapshots/theirs.json")
    edit(folder / "snapshots/theirs.json", lambda record: record.update(
        run_id="r2", artifact_id="r2/v9", snapshot="theirs", version=9
    ))  # fmt: skip
    assert session.refused("restore", {"snapshot": "theirs"}) == LEDGER_MISMATCH
    lose_the_snapshot(folder, "theirs")
    session.ok("save", {"snapshot": "s2"})
    assert version_of(folder, "s2") == 10


# --- 여는 중의 실패 ------------------------------------------------------------------------------


def locks_open(folder):
    """이 프로세스가 연 채로 있는 그 폴더의 잠금 파일의 수."""
    path, found = os.path.realpath(folder / "lock"), 0
    for entry in os.scandir("/proc/self/fd"):
        with contextlib.suppress(OSError):
            found += os.readlink(entry.path).removesuffix(" (deleted)") == path
    return found


def play_to_the_end(client, root):
    client.ok("session_start", start_payload(root))
    client.feed(1)
    client.ok("end_feed")
    client.ask("i1")
    client.ok("shutdown")
    assert (done(root)["status"], done(root)["reason"]) == ("OK", None)


@pytest.mark.parametrize("found", [None, {}, {"lock": b"1234\n"}])
@pytest.mark.parametrize("broken", ["the look at the lock", "a read of the folder"])
def test_a_start_that_fails_after_the_lock_lets_it_go(tmp_path, monkeypatch, broken, found):
    """잠금을 얻은 뒤의 확인 하나만 한 번 실패한다. 같은 프로세스가 같은 폴더로 다시 시작한다."""
    folder = tmp_path / "state/r1"
    if found is not None:
        folder.mkdir(parents=True)
        for name, data in found.items():
            (folder / name).write_bytes(data)
    waiting, armed = [1], []
    flock, stat, iterdir = fcntl.flock, os.stat, Path.iterdir

    def lock(descriptor, how):
        flock(descriptor, how)
        if waiting:
            armed.append(waiting.pop())

    def stat_once(path, *args, **kwargs):
        if armed and str(path) == str(folder / "lock"):
            armed.clear()
            raise PermissionError(errno.EACCES, "not now")
        return stat(path, *args, **kwargs)

    def iterdir_once(path):
        if armed and path == folder:
            armed.clear()
            raise OSError(errno.EIO, "the disk broke")
        return iterdir(path)

    monkeypatch.setattr(fcntl, "flock", lock)
    if broken == "the look at the lock":
        monkeypatch.setattr(os, "stat", stat_once)
    else:
        monkeypatch.setattr(Path, "iterdir", iterdir_once)
    with running(config=world_config(1)) as client:
        assert client.refused("session_start", start_payload(tmp_path)) == INTERNAL
        assert waiting == armed == [] and locks_open(folder) == 0
        # 이 시작이 만든 것만 치웠다
        assert folder.exists() == (found is not None)
        assert found is None or doubles.tree(folder) == found
        play_to_the_end(client, tmp_path)


@pytest.mark.parametrize("fails", ["the next look at the folder", "the backend"])
@pytest.mark.parametrize("found", [{"lock": b"1234\n"}, None])
def test_a_lock_that_may_have_been_there_is_not_deleted(tmp_path, monkeypatch, found, fails):
    """`lock`이 있었는지 묻는 일이 실패한 시작이 다른 까닭으로 실패한다.

    `found`는 상태 폴더에 있던 것이다: 조각을 받기 앞에 죽은 세션의 것이거나, 폴더가 없었다. 없던
    `lock`은 그 시작이 만든 것이지만 그것을 알 수 없으므로 폴더와 함께 남는다. 다음 시작이 그대로 쓴다.
    """
    folder = tmp_path / "state/r1"
    if found is not None:
        folder.mkdir(parents=True)
        for name, data in found.items():
            (folder / name).write_bytes(data)
    opener = OpenBackendDouble()
    if fails == "the backend":
        opener = OpenBackendDouble(record={"revision": "e" * 40})
    with running(config=world_config(1), open_backend=opener) as client:
        with monkeypatch.context() as patch:
            asked = doubles.fault_on_lstat(patch, folder / "lock", 1)
            if fails != "the backend":  # 잠근 뒤에 폴더를 여는 일이다. 있던 폴더는 그 앞에 한 번 연다
                opened = doubles.fault_on_open(patch, folder, 1 + (found is not None))
            code = client.refused("session_start", start_payload(tmp_path))
        assert asked.failed == 1
        if fails == "the backend":
            assert code == REVISION_MISMATCH and len(opener.backends) == 1
        else:
            assert (code, opened.failed) == (INTERNAL, 1)
        assert doubles.tree(folder) == (found or {"lock": b""}) and locks_open(folder) == 0
        assert not (tmp_path / "runs/r1").exists()
    with running(config=world_config(1)) as client:
        play_to_the_end(client, tmp_path)


@pytest.mark.parametrize("found", [{"lock": b"1234\n"}, None])
def test_a_start_goes_on_when_only_the_question_about_the_lock_fails(
    tmp_path, monkeypatch, found
):
    folder = tmp_path / "state/r1"
    if found is not None:
        folder.mkdir(parents=True)
        (folder / "lock").write_bytes(found["lock"])
    asked = doubles.fault_on_lstat(monkeypatch, folder / "lock", 1)
    with running(config=world_config(1)) as client:
        play_to_the_end(client, tmp_path)
    assert asked.failed == 1


def test_a_dangling_source_ledger_does_not_keep_the_folder_locked(tmp_path):
    folder = tmp_path / "state/r1"
    folder.mkdir(parents=True)
    (folder / "lock").write_bytes(b"")
    (folder / "source_ledger.jsonl").symlink_to(tmp_path / "nowhere")
    with running(config=world_config(1)) as client:
        assert client.refused("session_start", start_payload(tmp_path)) == INTERNAL
        assert locks_open(folder) == 0
        assert sorted(path.name for path in folder.iterdir()) == ["lock", "source_ledger.jsonl"]
        (folder / "source_ledger.jsonl").unlink()
        play_to_the_end(client, tmp_path)


def test_a_lock_that_cannot_be_taken_leaves_no_descriptor(tmp_path, monkeypatch):
    """다른 세션이 쥔 것이 아니라 잠그는 일 자체가 실패했다."""
    flock, waiting = fcntl.flock, [1]

    def lock(descriptor, how):
        if waiting:
            waiting.clear()
            raise OSError(errno.ENOLCK, "no locks")
        flock(descriptor, how)

    monkeypatch.setattr(fcntl, "flock", lock)
    with running(config=world_config(1)) as client:
        assert client.refused("session_start", start_payload(tmp_path)) == INTERNAL
        assert waiting == [] and locks_open(tmp_path / "state/r1") == 0
        play_to_the_end(client, tmp_path)


# --- 봉인한 뒤에 실패한 시작 ----------------------------------------------------------------------------


def _no_space(hits):
    hits.append(1)
    raise OSError(errno.ENOSPC, "no space left")


def the_first_event(patch, run, hits):
    append = records.append_event

    def append_event(folder, event, at, **fields):
        if event == "start":
            _no_space(hits)
        append(folder, event, at, **fields)

    patch.setattr(records, "append_event", append_event)


def the_outputs_folder(patch, run, hits):
    mkdir = Path.mkdir

    def make(path, *args, **kwargs):
        if path == run / "outputs":
            _no_space(hits)
        mkdir(path, *args, **kwargs)

    patch.setattr(Path, "mkdir", make)


def an_empty_file(name):
    def broken(patch, run, hits):
        touch = Path.touch

        def make(path, *args, **kwargs):
            if path == run / name:
                _no_space(hits)
            touch(path, *args, **kwargs)

        patch.setattr(Path, "touch", make)

    return broken


def a_row_of_the_prep(number):
    """준비 구간의 행은 둘이다: 빈 state의 크기와 구간의 합."""

    def broken(patch, run, hits):
        written = []

        def open_file(path, *args):
            if path == run / "metrics.jsonl":
                written.append(path)
                if len(written) == number:
                    _no_space(hits)
            return open(path, *args)

        patch.setattr(recorder, "open", open_file, raising=False)

    return broken


def the_response(patch, run, hits):
    patch.setattr(Session, "start_data", lambda session: _no_space(hits))


AFTER_THE_SEAL = [
    the_first_event, the_outputs_folder, an_empty_file("metrics.jsonl"),
    an_empty_file("outputs/calls.jsonl"), an_empty_file("outputs/predictions.jsonl"),
    an_empty_file("outputs/reasks.jsonl"), a_row_of_the_prep(1), a_row_of_the_prep(2),
    the_response,
]  # fmt: skip
SEALED_IDS = [
    "first event", "outputs folder", "metrics", "calls", "predictions", "reasks", "state row",
    "segment row", "response",
]  # fmt: skip


@pytest.mark.parametrize("found", [None, {}, {"lock": b"1234\n"}])
@pytest.mark.parametrize("broken", AFTER_THE_SEAL, ids=SEALED_IDS)
def test_a_start_that_fails_after_the_seal_leaves_nothing(tmp_path, monkeypatch, broken, found):
    """manifest.json을 쓴 다음의 한 번만 실패한다. 같은 프로세스가 같은 두 폴더로 다시 시작한다.

    `found`는 상태 폴더에 미리 있던 것이고, None이면 두 폴더가 다 없었다.
    """
    run, state = tmp_path / "runs/r1", tmp_path / "state/r1"
    if found is not None:
        run.mkdir(parents=True)
        state.mkdir(parents=True)
        for name, data in found.items():
            (state / name).write_bytes(data)
    before, hits, sealed = doubles.tree(tmp_path), [], []
    write_manifest = records.write_manifest

    def seal(folder, manifest):
        sealed.append(write_manifest(folder, manifest))
        return sealed[-1]

    with running(config=world_config(1)) as client:
        with monkeypatch.context() as patch:
            patch.setattr(records, "write_manifest", seal)
            broken(patch, run, hits)
            assert client.refused("session_start", start_payload(tmp_path)) == INTERNAL
        assert len(sealed) == len(hits) == 1  # 봉인한 다음에 실패했다
        assert client.ok("status")["state"] == "before_session"
        # run 폴더와 상태 폴더의 부모는 남는다
        assert doubles.tree(tmp_path) == {**before, "runs": None, "state": None}
        assert locks_open(state) == 0
        play_to_the_end(client, tmp_path)


def leave_while_opening(monkeypatch, run, mine):
    """군이 여는 중에 run 폴더를 만들고 `mine`을 둔다(값이 None이면 폴더다). 그런 군이다.

    파일은 다른 이름으로 쓰고 옮긴다: 묻지 못하는 이름은 정답 폴더의 장치가 열어 주지 않는다.
    """

    def leave(adapter):
        run.mkdir(parents=True)
        for name, data in mine.items():
            if data is None:
                (run / name).mkdir()
            else:
                (run / "written").write_bytes(data)
                (run / "written").rename(run / name)

    monkeypatch.setattr(doubles.ReachingAdapterDouble, "where", "open_session")
    monkeypatch.setattr(doubles.ReachingAdapterDouble, "reach", leave)
    return doubles.ReachingAdapterDouble


@pytest.mark.parametrize(
    "mine",
    [
        {"note.txt": b"mine"},
        {"outputs": None, "outputs/note.txt": b"mine"},  # 그래서 outputs 폴더를 만들지 못한다
        {"metrics.jsonl": b"mine"},
        {"manifest.json": b"mine"},  # 봉인하지 못한다
        {"events.jsonl": b"mine\n"},  # 봉인하지 않는다
        {"events.jsonl": b""},
    ],
    ids=["note.txt", "outputs/note.txt", "metrics.jsonl", "manifest.json", "events.jsonl",
         "an empty events.jsonl"],
)  # fmt: skip
def test_a_start_that_fails_deletes_only_what_it_made(tmp_path, monkeypatch, mine):
    """군이 여는 중에 run 폴더에 둔 것은 봉인하기 앞부터 있던 것이다."""
    run = tmp_path / "runs/r1"
    adapter = leave_while_opening(monkeypatch, run, mine)
    # 다른 까닭으로 실패하지 않는 자리에서는 마지막 빈 파일이 실패한다
    an_empty_file("outputs/reasks.jsonl")(monkeypatch, run, [])
    with running(config=world_config(1), adapter=adapter) as client:
        code = client.refused("session_start", start_payload(tmp_path))
        unsealed = {"manifest.json", "events.jsonl"} & set(mine)
        assert code == (BAD_REQUEST if unsealed else INTERNAL)
    assert doubles.tree(run) == mine
    assert not (tmp_path / "state/r1").exists()


@pytest.mark.parametrize("data", [b"mine\n", b""])
@pytest.mark.parametrize("name", ["manifest.json", "events.jsonl"])
def test_a_record_that_is_there_before_the_seal_stops_the_start(
    tmp_path, monkeypatch, name, data
):
    """다른 실패가 없다. 군이 그 파일을 두지 않으면 같은 프로세스가 같은 두 폴더로 시작한다."""
    run, state = tmp_path / "runs/r1", tmp_path / "state/r1"
    adapter = leave_while_opening(monkeypatch, run, {name: data})
    with running(config=world_config(1), adapter=adapter) as client:
        error = client.send("session_start", start_payload(tmp_path)).error
        assert error.code == BAD_REQUEST and name.split(".")[0] in error.message
        assert client.ok("status")["state"] == "before_session"
        assert doubles.tree(run) == {name: data}
        assert not state.exists() and locks_open(state) == 0
        (run / name).unlink()
        monkeypatch.setattr(adapter, "where", None)
        play_to_the_end(client, tmp_path)


@pytest.mark.parametrize(
    "there, seen", [(True, True), (True, False), (False, False)],
    ids=["there", "there, not seen", "not there, not seen"],
)  # fmt: skip
def test_a_start_does_not_seal_a_folder_that_may_have_a_done(tmp_path, monkeypatch, there, seen):
    """군이 여는 중에 `DONE`을 둔다. `seen`이 거짓이면 그 시작 동안 그 이름을 묻는 일이 늘 실패한다."""
    run, state = tmp_path / "runs/r1", tmp_path / "state/r1"
    mine = {"DONE": b"theirs\n"} if there else {}
    adapter = doubles.ReachingAdapterDouble
    if there:
        leave_while_opening(monkeypatch, run, mine)
    with running(config=world_config(1), adapter=adapter) as client:
        with monkeypatch.context() as patch:
            asked = doubles.fault_on_lstat(patch, run / "DONE", 0 if seen else None)
            error = client.send("session_start", start_payload(tmp_path)).error
        assert (error and error.code, error and error.message) == (INTERNAL, "ManifestError")
        assert asked.met > 0 and asked.failed == (0 if seen else asked.met)
        assert client.ok("status")["state"] == "before_session"
        assert run.exists() == there and doubles.tree(run) == mine
        assert not state.exists() and locks_open(state) == 0
        if there:
            (run / "DONE").unlink()
            monkeypatch.setattr(adapter, "where", None)
        play_to_the_end(client, tmp_path)


def test_another_file_that_is_there_before_the_seal_stays(tmp_path, monkeypatch):
    """기록 파일의 이름이 아닌 것은 시작을 막지 않는다."""
    adapter = leave_while_opening(monkeypatch, tmp_path / "runs/r1", {"note.txt": b"mine"})
    with running(config=world_config(1), adapter=adapter) as client:
        play_to_the_end(client, tmp_path)
    assert (tmp_path / "runs/r1/note.txt").read_bytes() == b"mine"
    assert "note.txt" in done(tmp_path)["outputs"]


def test_what_cannot_be_deleted_after_a_failed_start_stays(tmp_path, monkeypatch):
    """빈 파일 하나를 만들지 못했고 events.jsonl은 지우지 못한다. 나머지는 지우고 잠금을 푼다."""
    run, unlink = tmp_path / "runs/r1", Path.unlink

    def remove(path, *args, **kwargs):
        if path == run / "events.jsonl":
            raise PermissionError(errno.EPERM, "not this one")
        unlink(path, *args, **kwargs)

    with running(config=world_config(1)) as client:
        with monkeypatch.context() as patch:
            an_empty_file("outputs/reasks.jsonl")(patch, run, [])
            patch.setattr(Path, "unlink", remove)
            error = client.send("session_start", start_payload(tmp_path)).error
        assert (error.code, error.message) == (INTERNAL, "OSError")  # 처음의 실패다
        assert list(doubles.tree(run)) == ["events.jsonl"]
        assert locks_open(tmp_path / "state/r1") == 0 and not (tmp_path / "state/r1").exists()
        (run / "events.jsonl").unlink()
        play_to_the_end(client, tmp_path)


# --- 이 run이 마지막에 저장한 저장본 ------------------------------------------------------------------


def _at_another_time(record):
    record["created_at"] = "2026-12-23T01:00:01Z"


@pytest.mark.parametrize(
    "change, message",
    [
        (_of_another_run, "the snapshot is of another run"),
        (_of_a_later_line, "the source ledger does not have that many lines"),
        (_in_another_order, "the source ledger gives other pieces there"),
        (_of_another_count, "the source ledger gives other pieces there"),
        (_at_another_time, "the snapshot is not the one this run saved last under that name"),
    ],
)
def test_the_last_save_is_compared_after_the_older_checks(session, tmp_path, change, message):
    """앞의 대조들은 제 말로 먼저 답한다. 그것들이 보지 않는 값만 다르면 마지막 대조가 거부한다."""
    session.ok("save", {"snapshot": "s1"})
    path = tmp_path / "state/r1/snapshots/s1.json"
    kept = path.read_bytes()
    edit(path, change)
    error = session.send("restore", {"snapshot": "s1"}).error
    assert (error.code, error.message) == (LEDGER_MISMATCH, message)
    path.write_bytes(kept)
    assert session.ok("restore", {"snapshot": "s1"})["pieces"] == 2


# --- 저장할 때의 읽기와 훑기의 실패 ---------------------------------------------------------------------

ON_SHUTDOWN = pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
Nested = doubles.NestedAdapterDouble


@ON_SHUTDOWN
@pytest.mark.parametrize("leftover", [False, True])
def test_a_save_that_cannot_list_its_own_files_is_not_a_save(
    tmp_path, monkeypatch, leftover, on_shutdown
):
    """새 판의 임시 폴더를 여는 첫 번이 실패한다. 파일이 빠진 저장본이 게시되면 안 된다.

    `leftover`는 앞의 저장이 죽으며 남긴 manifest의 임시 파일이다. 저장본이 아니라서 실패한 저장이 함께
    치운다.
    """
    folder, config = tmp_path / "state/r1", world_config(1, on_shutdown=on_shutdown)
    with running(config=config) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        if leftover:
            (folder / "snapshots").mkdir()
            (folder / "snapshots/.s1.json.partial").write_bytes(b"half")
        before = doubles.tree(folder)
        with monkeypatch.context() as patch:
            fault = doubles.fault_on_open(patch, folder / "versions/v000001.partial", 1)
            assert client.refused("save", {"snapshot": "s1"}) == INTERNAL
        assert fault.failed == 1
        before.pop("snapshots/.s1.json.partial", None)
        assert doubles.tree(folder) == before and events(tmp_path, "save") == []
        saved = client.ok("save", {"snapshot": "s1"})
        assert list(manifest_of(folder, "s1")["content_hashes"]) == ["parts.jsonl"]
        assert version_of(folder, "s1") == 2  # 실패한 저장이 낸 번호는 다시 쓰지 않는다
        restored = client.ok("restore", {"snapshot": "s1"})
        assert restored["state_digest"] == saved["state_digest"]
        doubles.end_well(client, tmp_path, config)


@ON_SHUTDOWN
def test_a_save_that_cannot_list_the_manifests_deletes_no_version(
    tmp_path, monkeypatch, on_shutdown
):
    """run 이름이 같은 다른 실행의 s1이 manifest만 옮겨져 있고, 이 run의 s0과 같은 판을 가리킨다.

    옛 판을 고르면서 `snapshots`를 여는 두 번째가 실패한다. s0을 못 보면 그 판 폴더를 지운다.
    """
    twin, folder = tmp_path / "twin", tmp_path / "state/r1"
    with running(config=world_config(1)) as client:
        client.ok("session_start", start_payload(twin))
        client.feed(1)
        client.ok("save", {"snapshot": "s1"})
    config = world_config(1, on_shutdown=on_shutdown)
    with running(config=config) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        first = client.ok("save", {"snapshot": "s0"})
        shutil.copyfile(twin / "state/r1/snapshots/s1.json", folder / "snapshots/s1.json")
        assert version_of(folder, "s0") == version_of(folder, "s1") == 1
        before = doubles.tree(folder)
        with monkeypatch.context() as patch:
            fault = doubles.fault_on_open(patch, folder / "snapshots", 2)
            assert client.refused("save", {"snapshot": "s1"}) == INTERNAL
        assert fault.failed == 1
        assert doubles.tree(folder) == before and versions(folder) == ["v000001"]
        assert len(events(tmp_path, "save")) == 1
        restored = client.ok("restore", {"snapshot": "s0"})
        assert restored["state_digest"] == first["state_digest"]
        client.ok("save", {"snapshot": "s1"})
        assert versions(folder) == ["v000001", "v000003"]  # 실패한 저장의 번호는 쓰지 않는다
        client.ok("restore", {"snapshot": "s1"})
        client.ok("restore", {"snapshot": "s0"})
        doubles.end_well(client, tmp_path, config)


@ON_SHUTDOWN
@pytest.mark.parametrize(
    "place", ["versions", "snapshots", "versions/v000003.partial", "versions/v000003.partial/deep"]
)
def test_a_save_that_cannot_open_a_folder_changes_nothing(
    tmp_path, monkeypatch, place, on_shutdown
):
    """같은 이름을 다시 저장하면서 그 폴더를 여는 k번째만 실패한다. 몇 번째든 같다."""
    config, group = world_config(2, on_shutdown=on_shutdown), {"adapter": Nested}
    doubles.drifting(monkeypatch)

    def story(number):
        root = tmp_path / str(number)
        folder = root / "state/r1"
        with running(config=config, **group) as client:
            client.ok("session_start", start_payload(root))
            client.feed(1)
            client.ok("save", {"snapshot": "s0"})
            client.ok("save", {"snapshot": "s1"})
            client.feed(2)
            before = doubles.tree(folder)
            with monkeypatch.context() as patch:
                fault = doubles.fault_on_open(patch, folder / place, number)
                error = client.send("save", {"snapshot": "s1"}).error
            if number == 0:
                assert error is None and versions(folder) == ["v000001", "v000003"]
                return fault.met
            assert (error and error.code, fault.failed) == (INTERNAL, 1), number
            assert doubles.tree(folder) == before and len(events(root, "save")) == 2
            assert client.ok("restore", {"snapshot": "s1"})["pieces"] == 1
            client.feed(2)
            client.ok("save", {"snapshot": "s1"})
            assert version_of(folder, "s1") > 2  # 번호를 세다가 실패했으면 낸 번호가 없다
            assert client.ok("restore", {"snapshot": "s1"})["pieces"] == 2
            doubles.end_well(client, root, config, **group)

    doubles.every_time(story)


@pytest.mark.parametrize(
    "place", ["versions", "snapshots", "versions/v000002.partial", "versions/v000002.partial/deep"]
)
def test_a_suspension_whose_own_save_cannot_open_a_folder_ends_the_run(
    tmp_path, monkeypatch, place
):
    """마지막 저장본이 지금 state의 것이 아니라 shutdown이 스스로 저장한다."""
    doubles.drifting(monkeypatch)

    def story(number):
        root = tmp_path / str(number)
        folder = root / "state/r1"
        with running(config=world_config(1, on_shutdown="suspend"), adapter=Nested) as client:
            client.ok("session_start", start_payload(root))
            client.ok("save", {"snapshot": "s0"})
            client.feed(1)
            client.ok("end_feed")
            client.ask("i1")
            before = doubles.tree(folder)
            with monkeypatch.context() as patch:
                fault = doubles.fault_on_open(patch, folder / place, number)
                client.ok("shutdown")
        if number == 0:
            assert events(root)[-1]["event"] == "suspend"
            return fault.met
        assert fault.failed == 1
        assert doubles.invalid(root)[0] == "shutdown failed with OSError", number
        assert doubles.tree(folder) == before and len(events(root, "save")) == 1

    doubles.every_time(story)


# --- 복원할 때의 읽기와 훑기의 실패 ---------------------------------------------------------------------


def check_a_broken_restore(client, root, monkeypatch, fault, payload=None):
    """`fault`가 거는 실패가 그 복원 하나를 INTERNAL로 끝낸다. 군도 세션도 두 폴더도 그 앞과 같다."""
    called = doubles.DriftingAdapterDouble.called
    before, status, restored = doubles.tree(root), client.ok("status"), called.count("restore")
    with monkeypatch.context() as patch:
        broken = fault(patch)
        code = client.send("restore", payload).error
    assert (code and code.code, broken.failed) == (INTERNAL, 1)
    assert called.count("restore") == restored
    assert doubles.tree(root) == before and client.ok("status") == status


@pytest.mark.parametrize("change", ["a replaced piece", "another piece"])
def test_a_restore_without_a_name_never_takes_an_older_snapshot(
    tmp_path, monkeypatch, group, change
):
    """가장 나중 저장본의 manifest를 읽는 첫 번이 실패한다. 앞의 저장본으로 돌아가면 안 된다."""
    newest = tmp_path / "state/r1/snapshots/s2.json"
    replaced = change == "a replaced piece"
    with running(config=world_config(1 if replaced else 2), adapter=group) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("save", {"snapshot": "s1"})
        if replaced:
            client.ok("source_replace", {"root_id": ROOTS[1], "text": "Another."})
        else:
            client.feed(2)
        saved = client.ok("save", {"snapshot": "s2"})
        check_a_broken_restore(
            client, tmp_path, monkeypatch, lambda patch: doubles.fault_on_read(patch, newest, 1)
        )
        restored = client.ok("restore")
        assert (restored["snapshot"], restored["state_digest"]) == ("s2", saved["state_digest"])
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    doubles.ended_ok(tmp_path)


@pytest.mark.parametrize(
    "place", ["snapshots", "snapshots/s1.json", "snapshots/s2.json", "snapshots/s3.json"]
)
def test_a_restore_without_a_name_needs_every_manifest(tmp_path, monkeypatch, group, place):
    """manifest 셋 가운데 하나를 읽는 k번째, 또는 폴더를 여는 k번째만 실패한다. 나중 것은 s1이다."""
    path = tmp_path / "state/r1" / place
    broken = doubles.fault_on_read if path.suffix else doubles.fault_on_open
    with running(config=world_config(3), adapter=group) as client:
        client.ok("session_start", start_payload(tmp_path))
        for number, name in enumerate(["s2", "s3", "s1"], 1):
            client.feed(number)
            client.ok("save", {"snapshot": name})

        def story(number):
            if number:
                check_a_broken_restore(
                    client, tmp_path, monkeypatch, lambda patch: broken(patch, path, number)
                )
            with monkeypatch.context() as patch:
                fault = broken(patch, path, 0)
                assert client.ok("restore")["snapshot"] == "s1"
            return fault.met

        doubles.every_time(story)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    doubles.ended_ok(tmp_path)


@pytest.mark.parametrize("place", ["versions/v000001", "versions/v000001/deep"])
def test_a_restore_that_cannot_open_a_folder_does_not_say_it_differs(
    tmp_path, monkeypatch, place
):
    """이름을 준 복원이 판 폴더나 그 아래 폴더를 여는 k번째만 실패한다."""
    path, named = tmp_path / "state/r1" / place, {"snapshot": "s1"}
    doubles.drifting(monkeypatch)
    with running(config=world_config(2), adapter=Nested) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("save", named)
        client.feed(2)
        client.ok("save", {"snapshot": "s2"})

        def story(number):
            if number:
                check_a_broken_restore(
                    client, tmp_path, monkeypatch,
                    lambda patch: doubles.fault_on_open(patch, path, number), named,
                )  # fmt: skip
            with monkeypatch.context() as patch:
                fault = doubles.fault_on_open(patch, path, 0)
                assert client.ok("restore", named)["pieces"] == 1
            return fault.met

        doubles.every_time(story)
        client.feed(2)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    doubles.ended_ok(tmp_path)


@pytest.mark.parametrize("place", ["versions/v000001", "versions/v000001/deep"])
def test_a_suspension_that_cannot_read_its_snapshot_again_ends_the_run(
    tmp_path, monkeypatch, place
):
    """마지막 저장본이 지금 state의 것이라 저장하지 않고 다시 읽어 견준다."""
    doubles.drifting(monkeypatch)

    def story(number):
        root = tmp_path / str(number)
        with running(config=world_config(1, on_shutdown="suspend"), adapter=Nested) as client:
            client.ok("session_start", start_payload(root))
            client.feed(1)
            client.ok("end_feed")
            client.ok("save", {"snapshot": "s1"})
            client.ask("i1")
            with monkeypatch.context() as patch:
                fault = doubles.fault_on_open(patch, root / "state/r1" / place, number)
                client.ok("shutdown")
        if number == 0:
            assert events(root)[-1]["snapshot"] == "s1"
            return fault.met
        assert fault.failed == 1
        reason = "the snapshot in the state folder is not the one that was saved"
        assert doubles.invalid(root) == [reason], number

    doubles.every_time(story)


# 저장본이 될 수 없는 `*.json`. 읽을 수 없는 것이 아니라, 읽었거나 읽을 파일이 아니다
NO_SNAPSHOTS = {
    "bytes": lambda path: path.write_bytes(b"\xff{"),
    "a version in text": lambda path: path.write_text('{"version": "9"}'),
    "no object": lambda path: path.write_text("[9]"),
    "a folder": lambda path: path.mkdir(),
    "a dangling link": lambda path: path.symlink_to(path.with_name("nowhere")),
}


def test_what_is_no_snapshot_does_not_hide_the_last_one(session, tmp_path):
    folder = tmp_path / "state/r1/snapshots"
    for name in ("s2", "s1"):
        session.ok("save", {"snapshot": name})
    for number, make in enumerate(NO_SNAPSHOTS.values()):
        make(folder / f"other-{number}.json")
        assert session.ok("restore")["snapshot"] == "s1"


@pytest.mark.parametrize("make", NO_SNAPSHOTS.values(), ids=NO_SNAPSHOTS)
def test_what_is_no_snapshot_is_never_the_last_one(tmp_path, group, make):
    folder = tmp_path / "state/r1/snapshots"
    with running(config=world_config(1), adapter=group) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        folder.mkdir()
        nothing = client.send("restore").error  # `*.json`이 없을 때의 답이다
        make(folder / "other.json")
        before, status = doubles.tree(tmp_path), client.ok("status")
        error = client.send("restore").error
        assert (error.code, error.message) == (nothing.code, nothing.message)
        assert error.code == BAD_REQUEST and "restore" not in group.called
        assert doubles.tree(tmp_path) == before and client.ok("status") == status
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    doubles.ended_ok(tmp_path)

"""상태 폴더의 시험: 잠금, 원자적 저장, bundle manifest, 같은 세션의 복원, 철회와 교체.

모두 시험용 어댑터와 backend(이름에 Double)로 돈다. 모델이 없으므로 통과는 「arm이 돈다」는
증거가 아니다. 신호는 이 시험이 띄운 자식의 PID에만 간다.
"""

from __future__ import annotations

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
    ContractError,
)
from fcl.contracts.ledger import check_metrics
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
    tasks = [("task", "in", 2), ("feed", "in", 0)] if after_task else []
    assert segments(rows) == [("prep", None, 0), ("feed", "in", 2), *tasks, ("task", "in", 1)]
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
        ("task", "in", 1), ("feed", "near", 1), ("task", "near", 1),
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
        ("task", "in", 1), ("feed", "near", 1), ("task", "near", 1),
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

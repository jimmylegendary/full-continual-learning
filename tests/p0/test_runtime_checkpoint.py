"""checkpoint의 시험: 받는 파일, 기록에 남는 것, 이어받기와 복원의 대조, 쓰지 않는 군의 거부.

군과 backend는 대역이라 파일의 내용은 읽히지 않는다. 내용을 읽는 군은 `test_path_group`에 있다. 여기의
파일은 시험이 적은 bytes이고 학습된 것이 아니다.
"""

from __future__ import annotations

import hashlib
import json

import pytest

from fcl.bench.arms.adapter import TransformerAdapter
from fcl.contracts.errors import (
    BAD_REQUEST,
    INTERNAL,
    REVISION_MISMATCH,
    ContractError,
)
from fcl.runtime.recorder import check_same_run
from fcl.runtime.session import Session
from fcl.runtime.state_store import Bundle
from tests.p0.runtime_doubles import (
    CheckpointAdapterDouble,
    done,
    ended_ok,
    running,
    start_payload,
    tree,
    world_config,
)

LEARNED = b"learned bytes 1\n"
OTHER = b"learned bytes 2\n"
NAME = "outer-weights-of-the-test.bin"
# 시작 commit의 저장본의 manifest에 있던 key. 손으로 적었다
BUNDLE_KEYS = {
    "schema_version", "artifact_id", "run_id", "snapshot", "version", "created_at",
    "parent_versions", "source_root_ids", "base_model_revision", "base_model_files",
    "tokenizer_revision", "serialization_format", "content_hashes", "state_digest", "state_size",
    "tier", "received_pieces", "feed_ended", "source_ledger_lines", "replay_recipe",
}  # fmt: skip


@pytest.fixture
def group(monkeypatch):
    """`specs`는 이 시험만의 것이다."""
    monkeypatch.setattr(CheckpointAdapterDouble, "specs", [])
    return CheckpointAdapterDouble


def write(root, data=LEARNED, name=NAME):
    folder = root / "a-place-of-the-test"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(data)
    return folder / name


def payload_of(root, checkpoint=None, **changes):
    given = {} if checkpoint is None else {"checkpoint": str(checkpoint)}
    return start_payload(root, **given, **changes)


def _folder(root):
    return write(root).parent


def _link(root):
    (root / "link").symlink_to(write(root))
    return root / "link"


def _link_to_nothing(root):
    (root / "link").symlink_to(root / "nothing")
    return root / "link"


def _nothing(root):
    return root / "nothing"


def _answers(root):
    (root / "world/oracle").mkdir(parents=True)
    (root / "world/oracle" / NAME).write_bytes(LEARNED)
    return root / "world/oracle" / NAME


def _answers_behind_a_link(root):
    (root / "plain").symlink_to(_answers(root).parent)
    return root / "plain" / NAME


def _unread(root):
    """일반 파일이지만 첫 bytes를 읽는 것이 EIO다."""
    return "/proc/self/mem"


REFUSED = {
    "a folder": (_folder, BAD_REQUEST),
    "a link to a file": (_link, BAD_REQUEST),
    "a link to nothing": (_link_to_nothing, BAD_REQUEST),
    "nothing": (_nothing, BAD_REQUEST),
    "under oracle": (_answers, BAD_REQUEST),
    "under oracle behind a link": (_answers_behind_a_link, BAD_REQUEST),
    "a file that cannot be read": (_unread, INTERNAL),
}


@pytest.mark.parametrize("which", REFUSED)
def test_only_a_regular_file_is_a_checkpoint(tmp_path, group, which):
    make, code = REFUSED[which]
    payload = payload_of(tmp_path, make(tmp_path))
    with running(config=world_config(1), adapter=group) as client:
        response = client.send("session_start", payload)
        assert (response.error and response.error.code) == code
        assert payload["checkpoint"] not in response.error.message
        assert client.ok("status")["state"] == "before_session"
    assert group.specs == []
    assert not (tmp_path / "runs").exists() and not (tmp_path / "state").exists()


@pytest.mark.parametrize("through", ["the file", "a folder behind a link"])
def test_a_regular_file_is_recorded_by_its_hash_only(tmp_path, group, through):
    """`test_only_a_regular_file_is_a_checkpoint`의 되는 쪽."""
    path = given = write(tmp_path)
    if through != "the file":
        (tmp_path / "way").symlink_to(path.parent)
        given = tmp_path / "way" / NAME
    digest = hashlib.sha256(LEARNED).hexdigest()
    with running(config=world_config(1), adapter=group) as client:
        started = client.ok("session_start", payload_of(tmp_path, given))
        assert started["checkpoint_sha256"] == digest
        client.feed(1)
        client.ok("save")
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    ended_ok(tmp_path)
    assert [spec.checkpoint for spec in group.specs] == [str(path)]
    manifest = json.loads((tmp_path / "runs/r1/manifest.json").read_bytes())
    assert manifest["execution"]["checkpoint"] == {"id": f"sha256-{digest[:16]}", "sha256": digest}
    written = [data for folder in ("runs", "state") for data in tree(tmp_path / folder).values()
               if data is not None]  # fmt: skip
    assert len(written) > 8
    for text in (NAME, path.parent.name, str(tmp_path)):
        assert not [data for data in written if text.encode() in data], text


def bundles(root):
    return [json.loads(path.read_bytes()) for path in (root / "state/r1/snapshots").iterdir()]


def suspend(root, group, checkpoint=None):
    config = world_config(1, on_shutdown="suspend")
    with running(config=config, adapter=group) as client:
        client.ok("session_start", payload_of(root, checkpoint))
        client.feed(1)
        client.ok("shutdown")


def go_on(root, group, checkpoint=None):
    with running(config=world_config(1), adapter=group) as client:
        client.ok("session_start", payload_of(root, checkpoint))
        client.ok("restore")
        client.ok("save", {"snapshot": "again"})
        client.ok("restore", {"snapshot": "again"})
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    ended_ok(root)


OTHERS = {
    "one byte differs": (True, OTHER),
    "one is given": (False, LEARNED),
    "it is left out": (True, None),
}


@pytest.mark.parametrize("how", OTHERS)
def test_another_checkpoint_does_not_go_on(tmp_path, group, how):
    had, now = OTHERS[how]
    first = write(tmp_path) if had else None
    suspend(tmp_path, group, first)
    before = tree(tmp_path / "runs"), tree(tmp_path / "state")
    other = None if now is None else write(tmp_path, now, "other.bin")
    with running(config=world_config(1), adapter=group) as client:
        assert client.refused("session_start", payload_of(tmp_path, other)) == REVISION_MISMATCH
    assert (tree(tmp_path / "runs"), tree(tmp_path / "state")) == before
    go_on(tmp_path, group, first)


def test_the_same_bytes_under_another_name_go_on(tmp_path, group):
    suspend(tmp_path, group, write(tmp_path))
    (bundle,) = bundles(tmp_path)
    assert bundle["checkpoint_sha256"] == hashlib.sha256(LEARNED).hexdigest()
    assert bundle["schema_version"] == "fcl.state-bundle/v0"
    assert set(bundle) == {*BUNDLE_KEYS, "checkpoint_sha256"}
    go_on(tmp_path, group, write(tmp_path, name="renamed.bin"))


def test_a_snapshot_without_a_checkpoint_has_no_new_key(tmp_path, group):
    """앞의 형식의 저장본과 key가 같고, checkpoint가 없는 세션에서 그대로 복원된다."""
    suspend(tmp_path, group)
    (bundle,) = bundles(tmp_path)
    assert set(bundle) == BUNDLE_KEYS and bundle["schema_version"] == "fcl.state-bundle/v0"
    go_on(tmp_path, group)


A, B = (hashlib.sha256(data).hexdigest() for data in (LEARNED, OTHER))


@pytest.mark.parametrize("saved, now", [(None, A), (A, None), (A, B), (None, None), (A, A)])
def test_the_snapshot_is_compared_by_itself(tmp_path, group, saved, now):
    """`_check_origin`만 부른다. 이어받기의 앞선 대조(`check_same_run`)를 지나지 않는다."""
    suspend(tmp_path, group)
    (record,) = bundles(tmp_path)

    def origin(digest):
        return {} if digest is None else {"checkpoint_sha256": digest}

    session = Session.__new__(Session)
    names = ("base_model_revision", "base_model_files", "tokenizer_revision", "replay_recipe")
    session._origin = {**{name: record[name] for name in names}, **origin(now)}
    bundle = Bundle({**record, **origin(saved)}, "0" * 64, tmp_path)
    if saved == now:
        return session._check_origin(bundle)
    with pytest.raises(ContractError) as caught:
        session._check_origin(bundle)
    assert caught.value.code == REVISION_MISMATCH


@pytest.mark.parametrize("sealed, now", [(None, A), (A, None), (A, B)])
def test_the_run_is_compared_by_itself(sealed, now):
    """`check_same_run`만 부른다. 저장본의 대조를 지나지 않는다."""

    def manifest(digest, arm="ctx-full"):
        found = digest and {"id": f"sha256-{digest[:16]}", "sha256": digest}
        return {"run_id": "r1", "execution": {"arm": arm, "checkpoint": found}}

    check_same_run(manifest(sealed), manifest(sealed))
    with pytest.raises(ContractError) as caught:
        check_same_run(manifest(sealed), manifest(now))
    assert caught.value.code == REVISION_MISMATCH
    with pytest.raises(ContractError) as caught:  # 대조군: arm만 다른 것은 요청의 잘못이다
        check_same_run(manifest(sealed), manifest(sealed, "base"))
    assert caught.value.code == BAD_REQUEST


@pytest.mark.parametrize("arm", ["base", "ctx-full"])
def test_an_arm_that_reads_no_checkpoint_refuses_one(tmp_path, arm):
    with running(config=world_config(1), adapter=TransformerAdapter) as client:
        given = payload_of(tmp_path, write(tmp_path), arm=arm)
        assert client.refused("session_start", given) == BAD_REQUEST
        assert not (tmp_path / "runs").exists() and not (tmp_path / "state/r1").exists()
        assert client.ok("session_start", payload_of(tmp_path, arm=arm))["checkpoint_sha256"] is None
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert done(tmp_path)["status"] == "OK"

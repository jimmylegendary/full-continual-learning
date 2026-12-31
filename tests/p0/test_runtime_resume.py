"""중단과 이어하기의 시험: 새 프로세스의 복원, 중단의 자기 점검, 잇기 전의 대조, 이어지는 장부.

모두 시험용 어댑터(이름에 Double)로 돌고, 무작위 초기화 소형 모델을 여는 시험 하나 말고는 backend도
시험용이다. 통과는 「arm이 돈다」는 증거가 아니다. 프로세스가 갈리는 것 자체를 보는 시험은 자식
프로세스를 띄우고, 나머지는 `serve`를 두 번 부른다(이은 세션의 clock_id는 그때도 새것이다).
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import shutil
from contextlib import contextmanager

import pytest

from fcl.contracts.canon import json_bytes, root_id
from fcl.contracts.errors import (
    BAD_REQUEST,
    BUDGET_EXCEEDED,
    INTERNAL,
    LEDGER_MISMATCH,
    REVISION_MISMATCH,
    STATE_LOCKED,
    STATE_MUTATED,
    ContractError,
)
from fcl.contracts.ledger import asked_items, check_metrics, tier_values
from fcl.contracts.vocab import HOLD_ANSWER
from fcl.runtime import manifest as records
from fcl.runtime import session as sessions
from fcl.runtime.recorder import append_run_line
from fcl.runtime.session import Session
from tests.p0 import runtime_doubles as doubles
from tests.p0 import tiny_model
from tests.p0.runtime_doubles import (
    CODE,
    DOUBLE_RUNTIME,
    HASH,
    ClockDouble,
    OpenBackendDouble,
    calls,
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
from tests.p0.test_runtime_records import GOING_ON, holding, is_locked, not_failed

OTHER_HASH = "b" * 64
OTHER_REVISION = "e" * 40


def suspending(*counts, **changes):
    return world_config(*counts, on_shutdown="suspend", **changes)


def contents(folder):
    """폴더의 모든 파일의 내용."""
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def segments(rows):
    """segment 행의 (구간, 칸, n_inputs)."""
    return [(r["segment"], r["tier"], r["n_inputs"]) for r in rows if r["row_type"] == "segment"]


def clock_ids(rows):
    """나온 차례의 clock_id."""
    return list(dict.fromkeys(row["clock_id"] for row in rows))


def suspend_before_feed(root):
    """아무것도 넣지 않고 중단한다."""
    with running(config=suspending(2, 3)) as client:
        client.ok("session_start", start_payload(root))
        client.ok("shutdown")


def suspend_mid_feed(root, *, budget=None, **arguments):
    """첫 칸의 조각 둘 가운데 하나만 넣고 중단한다."""
    with running(config=suspending(2, 3), **arguments) as client:
        client.ok("session_start", start_payload(root, budget=budget))
        client.feed(1)
        client.ok("shutdown")
    assert client.exit_code == 0


def suspend_after_task(root, *, budget=None, **arguments):
    """첫 칸의 과제 바로 뒤에 중단한다. 선택지의 점수가 든 답도 하나 있다."""
    choice = {**question("c1"), "options": ["a", "b", "c", "d", HOLD_ANSWER], "mode": "choice-pmi"}
    with running(config=suspending(2, 3), **arguments) as client:
        client.ok("session_start", start_payload(root, budget=budget))
        client.feed(1, 2)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("ask", choice)
        client.ok("shutdown")
    assert client.exit_code == 0


# --- 새 프로세스의 복원 ----------------------------------------------------------------


def test_a_new_process_goes_on_from_the_saved_state(tmp_path):
    argv = [*DOUBLE_RUNTIME, "--config", write_config(tmp_path, 2, 3, on_shutdown="suspend")]
    payload = start_payload(tmp_path)
    with child(argv, tmp_path) as first:
        opened = first.ok("session_start", payload)
        first.feed(1, 2)
        first.ok("end_feed")
        saved = first.ok("save", {"snapshot": "s1"})
        answer = first.ask("i1")
        first.ok("shutdown")
    assert first.exit_code == 0
    predictions = (tmp_path / "runs/r1/outputs/predictions.jsonl").read_bytes()
    (suspended,) = events(tmp_path, "suspend")
    assert suspended["snapshot"] == "s1"  # 과제는 state를 바꾸지 않았다

    write_config(tmp_path, 2, 3)
    with child(argv, tmp_path) as second:
        again = second.ok("session_start", payload)
        assert again["pid"] == second.pid != first.pid == opened["pid"]
        assert again["run_id"] == opened["run_id"] == "r1"
        restored = second.ok("restore", {"snapshot": "s1"})
        assert (restored["snapshot"], restored["pieces"]) == ("s1", 2)
        assert restored["state_digest"] == saved["state_digest"] == second.digest()
        assert restored["state_size"]["state_bytes"] == 16
        # 앞 프로세스가 넣은 칸이다: end_feed 뒤에 투입 구간 없이 과제를 연다
        assert second.ok("end_feed")["state_digest"] == saved["state_digest"]
        assert second.ask("i1") == answer
        second.ask("i2")
        second.feed(3, reopen=True)
        second.ok("end_feed")
        second.ask("i1")
        second.ok("shutdown")
    assert second.exit_code == 0

    rows = check_metrics(metrics(tmp_path), complete=True)
    assert {row["run_id"] for row in rows} == {"r1"}
    old, new = clock_ids(rows)
    assert segments([r for r in rows if r["clock_id"] == old]) == [
        ("prep", None, 0), ("feed", "in", 2), ("task", "in", 1)
    ]  # fmt: skip
    # i1은 앞 프로세스가 이 칸에서 이미 물었다. 이 구간에서 처음 물은 것은 i2뿐이다
    assert segments([r for r in rows if r["clock_id"] == new]) == [
        ("prep", None, 0), ("task", "in", 1), ("feed", "near", 1), ("task", "near", 1)
    ]  # fmt: skip
    prep = [r["state_bytes"] for r in rows if r["row_type"] == "state" and r["segment"] == "prep"]
    assert prep == [0, 16]
    # 다시 물은 답은 예측을 바꾸지 않는다
    assert (tmp_path / "runs/r1/outputs/predictions.jsonl").read_bytes().startswith(predictions)
    (line,) = lines(tmp_path / "runs/r1/outputs/reasks.jsonl")
    assert (line["item_id"], line["tier"], line["ask_index"]) == ("i1", "in", 2)
    answered = lines(tmp_path / "runs/r1/outputs/predictions.jsonl")
    assert [(p["item_id"], p["tier"]) for p in answered] == [
        ("i1", "in"), ("i2", "in"), ("i1", "near")
    ]  # fmt: skip
    assert [e["pid"] for e in events(tmp_path) if "pid" in e] == [first.pid, second.pid]
    assert done(tmp_path)["status"] == "OK"


@pytest.mark.parametrize(
    "opened",
    [
        {"record": {"revision": OTHER_REVISION}, "revision": OTHER_REVISION},
        {"record": {"files": {"model.safetensors": OTHER_HASH}}},
        {"record": {"tokenizer_sha256": OTHER_HASH}},
        {"weights_origin": "random-init"},
        {"base": "local:fcl-tests/other"},
        {"base": f"local:{doubles.MODEL}@{OTHER_REVISION}"},
    ],
)
def test_another_base_model_does_not_take_the_state(tmp_path, opened):
    suspend_after_task(tmp_path)
    before = contents(tmp_path)
    payload = start_payload(tmp_path)
    payload["base"] = opened.get("base", payload["base"])
    changes = {name: value for name, value in opened.items() if name != "base"}
    with running(config=suspending(2, 3), open_backend=OpenBackendDouble(**changes)) as client:
        assert client.refused("session_start", payload) == REVISION_MISMATCH
    assert contents(tmp_path) == before


def test_the_real_backend_goes_on_only_with_the_same_random_weights(tmp_path):
    """실제 loader가 준 파일 hash로 같은 모델인지 본다. 답에는 뜻이 없다."""
    tokenizer = tiny_model.build_tiny_tokenizer(
        tiny_model.default_corpus()[:400], tmp_path / "tokenizer", 700
    )
    for seed in (0, 1):
        tiny_model.build_tiny_model(tokenizer, tmp_path / f"model-{seed}", seed)
    base = f"local:fcl-tests/tiny@{'0' * 40}"
    payload = start_payload(tmp_path, base=base, seeds={"world_seed": None})

    def opened(seed, on_shutdown):
        config = doubles.RunConfig(str(tmp_path / f"model-{seed}"), on_shutdown)
        return running(config=config, open_backend=None)

    with opened(0, "suspend") as client:
        client.ok("session_start", payload)
        client.feed(1)
        client.ok("end_feed")
        answer = client.ask("i1")
        client.ok("shutdown")
    before = contents(tmp_path)
    with opened(1, "close") as client:
        assert client.refused("session_start", payload) == REVISION_MISMATCH
    assert contents(tmp_path) == before
    with opened(0, "close") as client:
        client.ok("session_start", payload)
        client.ok("restore")
        client.ok("end_feed")
        assert client.ask("i1") == answer
        client.ok("shutdown")
    assert done(tmp_path)["status"] == "OK"


# --- 중단 ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "suspend, seen, state_bytes",
    [
        (suspend_before_feed, [("prep", None, 0)], 0),
        (suspend_mid_feed, [("prep", None, 0), ("feed", "in", 1)], 8),
        (suspend_after_task, [("prep", None, 0), ("feed", "in", 2), ("task", "in", 2)], 16),
    ],
)
def test_a_suspended_run_has_no_done_and_ends_with_its_event(
    tmp_path, suspend, seen, state_bytes
):
    suspend(tmp_path)
    run_dir, state_dir = tmp_path / "runs/r1", tmp_path / "state/r1"
    assert not (run_dir / "DONE").exists() and not (run_dir / "totals.json").exists()
    rows = check_metrics(metrics(tmp_path))
    assert segments(rows) == seen  # 열린 구간은 이 프로세스가 닫았다
    found = events(tmp_path)
    assert [e["event"] for e in found].count("suspend") == 1
    last = found[-1]
    before_last = (run_dir / "events.jsonl").read_bytes().splitlines(keepends=True)[:-1]
    snapshot = state_dir / f"snapshots/{last['snapshot']}.json"
    bundle = json.loads(snapshot.read_bytes())
    assert {name: last[name] for name in last if name.endswith(("sha256", "digest", "event"))} == {
        "event": "suspend",
        "manifest_sha256": found[0]["manifest_sha256"],
        "bundle_sha256": sha256(snapshot),
        "state_digest": bundle["state_digest"],
        "metrics_sha256": sha256(run_dir / "metrics.jsonl"),
        "source_ledger_sha256": sha256(state_dir / "source_ledger.jsonl"),
        "predictions_sha256": sha256(run_dir / "outputs/predictions.jsonl"),
        "calls_sha256": sha256(run_dir / "outputs/calls.jsonl"),
        "reasks_sha256": sha256(run_dir / "outputs/reasks.jsonl"),
        "events_sha256": hashlib.sha256(b"".join(before_last)).hexdigest(),
        "weights_sha256": HASH,
    }
    assert sha256(run_dir / "manifest.json") == last["manifest_sha256"]
    assert bundle["state_size"]["state_bytes"] == state_bytes


def test_a_suspension_saves_only_a_state_that_is_not_saved(tmp_path):
    with running(config=suspending(2)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("save", {"snapshot": "s1"})
        client.feed(2)
        client.ok("shutdown")
    (last,) = events(tmp_path, "suspend")
    assert last["snapshot"] != "s1"
    with running(config=suspending(2)) as client:
        client.ok("session_start", start_payload(tmp_path))
        assert client.ok("restore")["pieces"] == 2
        client.ok("shutdown")  # 복원한 그대로다
    assert events(tmp_path, "suspend")[-1]["snapshot"] == last["snapshot"]
    assert len(list((tmp_path / "state/r1/snapshots").glob("*.json"))) == 2


def test_an_arm_whose_state_never_changes_is_saved_with_its_place(tmp_path):
    """state digest가 그대로여도 받은 조각이 늘었으면 앞의 저장본으로는 이을 수 없다."""
    with running(config=suspending(2), adapter=EmptyAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        first = client.ok("save", {"snapshot": "s1"})
        client.feed(1, 2)
        client.ok("shutdown")
    (last,) = events(tmp_path, "suspend")
    assert last["state_digest"] == first["state_digest"] and last["snapshot"] != "s1"
    with running(config=world_config(2), adapter=EmptyAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        assert client.ok("restore")["pieces"] == 2
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert done(tmp_path)["status"] == "OK"


class EmptyAdapterDouble(doubles.AdapterDouble):
    """조각을 갖지 않는 arm."""

    def feed_piece(self, piece):
        return self._change()


def _drop_the_last_line(path):
    path.write_bytes(b"".join(path.read_bytes().splitlines(keepends=True)[:-1]))


def _change_a_number(path):
    data = path.read_bytes()
    assert data.count(b'"tokens_out":3,') == 1
    path.write_bytes(data.replace(b'"tokens_out":3,', b'"tokens_out":4,'))


@pytest.mark.parametrize("damage", [_drop_the_last_line, _change_a_number])
def test_a_ledger_that_does_not_match_ends_the_run_instead(tmp_path, damage):
    with running(config=suspending(2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        client.ok("end_feed")
        client.ask("i1")
        damage(tmp_path / "runs/r1/metrics.jsonl")
        client.ok("shutdown")
    assert events(tmp_path, "suspend") == []
    assert events(tmp_path)[-1]["event"] == "end"
    assert done(tmp_path)["status"] == "INVALID"


def test_a_reask_that_could_not_be_written_ends_the_run_instead(tmp_path):
    """장부와 예측은 온전하고 재질문의 줄 하나만 없다. 다시 읽는 점검은 그것을 모른다."""
    path = tmp_path / "runs/r1/outputs/reasks.jsonl"
    with running(config=suspending(1)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        path.chmod(0o444)
        assert client.refused("ask", {**question("i1"), "mode": "gen"}) == INTERNAL
        path.chmod(0o644)
        client.ask("i2")  # 그 질문만 실패했다
        client.ok("shutdown")
    assert path.read_bytes() == b"" and events(tmp_path, "suspend") == []
    end = done(tmp_path)
    assert end["status"] == "INVALID"
    assert end["reason"] == "a line of outputs/reasks.jsonl could not be written"


def test_a_link_in_the_run_folder_ends_the_run_instead(tmp_path):
    with running(config=suspending(1)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        (tmp_path / "runs/r1/shortcut").symlink_to(tmp_path / "elsewhere")
        client.ok("shutdown")
    assert events(tmp_path, "suspend") == []
    end = done(tmp_path)
    assert end["status"] == "INVALID"
    assert end["reason"] == "the run folder has entries that are not plain files"


def test_a_skipped_task_ends_the_run_instead(tmp_path):
    with running(config=suspending(1, 2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.feed(2, reopen=True)  # 앞 칸에서 묻지 않았다
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert events(tmp_path, "suspend") == []
    end = done(tmp_path)
    assert end["status"] == "INVALID" and "tiers" in end["reason"]


def test_a_broken_session_is_not_suspended(tmp_path):
    with running(config=suspending(1), adapter=doubles.MutatingAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        assert client.refused("ask", {**question("i1", "mutate"), "mode": "gen"}) == STATE_MUTATED
        client.ok("shutdown")
    assert events(tmp_path, "suspend") == [] and done(tmp_path)["status"] == "INVALID"


def test_a_rebuild_over_the_limit_is_suspended_with_its_size(tmp_path):
    """넘긴 크기의 행이 장부에 있으므로 이은 프로세스도 넘긴 것을 안다."""
    limit = {"state_bytes": 10}
    with running(config=suspending(1)) as client:
        client.ok("session_start", start_payload(tmp_path, budget=limit))
        root = client.feed(1)["pieces"][0]["root_id"]
        replace = {"root_id": root, "text": "A longer piece."}
        assert client.refused("source_replace", replace) == BUDGET_EXCEEDED
        client.ok("shutdown")
    assert events(tmp_path)[-1]["event"] == "suspend"
    sizes = [r["state_bytes"] for r in metrics(tmp_path) if r["row_type"] == "state"]
    assert sizes == [0, 8, 15]
    with running(config=world_config(1)) as client:
        client.ok("session_start", start_payload(tmp_path, budget=limit))
        assert client.refused("restore") == BUDGET_EXCEEDED
        assert client.refused("end_feed") == BUDGET_EXCEEDED
        client.ok("shutdown")
    end = done(tmp_path)  # 과제가 없는 칸의 run이다
    assert end["status"] == "INVALID" and end["reason"].startswith("over the budget of state_bytes")


# --- 중단하기 앞의 다시 읽기 --------------------------------------------------------------


def _change_a_text(path):
    _change_bytes(path, b"Piece 1.", b"Piece 9.")


def not_suspended(root):
    """중단하지 않고 INVALID로 끝난 run의 까닭."""
    assert events(root, "suspend") == [] and events(root)[-1]["event"] == "end"
    end = done(root)
    assert end["status"] == "INVALID"
    return end["reason"]


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
@pytest.mark.parametrize("saved", [False, True])
@pytest.mark.parametrize("damage", [_drop_the_last_line, _change_a_text])
def test_a_run_whose_source_ledger_was_changed_is_invalid(tmp_path, damage, saved, on_shutdown):
    """다음 프로세스가 이을 수 없는 run이다. 저장본이 이미 있어도 그렇고, 없으면 만들지도 않는다.
    끝내는 설정에서도, 한 번도 저장하지 않았어도 닫을 때 본다."""
    folder = tmp_path / "state/r1"
    with running(config=world_config(2, on_shutdown=on_shutdown)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        client.ok("end_feed")
        if saved:
            client.ok("save", {"snapshot": "s1"})
        client.ask("i1")
        damage(folder / "source_ledger.jsonl")
        client.ok("shutdown")
    assert not_suspended(tmp_path) == (
        "the source ledger in the state folder is not the one this session wrote"
    )
    assert len(events(tmp_path, "save")) == len(list(folder.glob("snapshots/*"))) == saved


def _cut_a_file(folder):
    (path,) = (folder / "versions/v000001").iterdir()
    path.write_bytes(path.read_bytes()[:-1])


def _change_the_time_of_the_save(folder):
    _change_bytes(folder / "snapshots/s1.json", b"T01:00:00Z", b"T02:00:00Z")


@pytest.mark.parametrize("damage", [_cut_a_file, _change_the_time_of_the_save])
def test_a_run_whose_snapshot_was_changed_is_not_suspended(tmp_path, damage):
    """state는 저장본 그대로라 중단할 때 새로 저장하지 않는다."""
    with running(config=suspending(1)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ok("save", {"snapshot": "s1"})
        client.ask("i1")
        damage(tmp_path / "state/r1")
        client.ok("shutdown")
    assert not_suspended(tmp_path) == (
        "the snapshot in the state folder is not the one that was saved"
    )
    assert len(events(tmp_path, "save")) == 1


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
@pytest.mark.parametrize(
    "name",
    [
        "manifest.json", "events.jsonl", "metrics.jsonl", "outputs/calls.jsonl",
        "outputs/predictions.jsonl", "outputs/reasks.jsonl",
    ],
)  # fmt: skip
def test_a_file_that_is_gone_is_seen_without_an_open_segment(tmp_path, name, on_shutdown):
    """모든 칸을 마친 run을 복원만 하고 끝낸다. 닫으면서 장부에 쓸 것이 없다."""
    with running(config=suspending(1)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    path = tmp_path / "runs/r1" / name
    with running(config=world_config(1, on_shutdown=on_shutdown)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("restore")
        path.unlink()
        client.ok("shutdown")
    assert events(tmp_path)[-1]["event"] == "end"
    assert [e["event"] for e in events(tmp_path)].count("suspend") == (name != "events.jsonl")
    end = done(tmp_path)
    assert end["status"] == "INVALID" and end["reason"].startswith(f"{name} is ")


# --- 열린 투입의 중단 --------------------------------------------------------------------


def test_a_run_suspended_with_its_feed_open_is_ended_later(tmp_path):
    """질문 뒤에 철회해 다시 연 투입이다. 중단한 run을 이은 세션이 그 투입을 끝낸다."""
    with running(config=suspending(2)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("source_retract", {"root_id": root_id("p2", "Piece 2."), "reopen": True})
        client.ok("shutdown")
    assert events(tmp_path)[-1]["event"] == "suspend"
    with running(config=world_config(2)) as client:
        client.ok("session_start", start_payload(tmp_path))
        assert client.ok("restore")["pieces"] == 1
        client.ok("end_feed")
        client.ok("shutdown")
    assert (done(tmp_path)["status"], done(tmp_path)["reason"]) == ("OK", None)


def test_a_run_suspended_after_its_task_may_be_closed_after_the_restore(tmp_path):
    """상태는 투입 열림이지만 이 프로세스가 연 투입 구간은 없다."""
    with running(config=suspending(1)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    with running(config=world_config(1)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("restore")
        assert client.ok("status")["state"] == "feed_open"
        client.ok("shutdown")
    assert (done(tmp_path)["status"], done(tmp_path)["reason"]) == ("OK", None)


def feed_ended(root):
    """마지막 중단 이벤트가 가리키는 저장본의 값."""
    name = events(root, "suspend")[-1]["snapshot"]
    return json.loads((root / f"state/r1/snapshots/{name}.json").read_bytes())["feed_ended"]


def test_a_feed_that_was_never_ended_is_seen_after_a_resumption(tmp_path):
    """질문 뒤의 철회가 다시 연 투입이다. 이은 세션은 복원만 하고 닫아 투입 구간이 없다."""
    with running(config=suspending(2)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("source_retract", {"root_id": root_id("p2", "Piece 2."), "reopen": True})
        client.ok("shutdown")
    assert events(tmp_path)[-1]["event"] == "suspend" and feed_ended(tmp_path) is False
    with running(config=world_config(2)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("restore")
        client.ok("shutdown")
    check_metrics(metrics(tmp_path), complete=True)  # 장부만 보면 온전하다
    assert (done(tmp_path)["status"], done(tmp_path)["reason"]) == (
        "INVALID", "the feed was not ended"
    )  # fmt: skip


@pytest.mark.parametrize("op", ["source_replace", "source_retract", "experience_add"])
def test_a_change_over_the_limit_leaves_the_feed_not_ended(tmp_path, monkeypatch, op):
    """과제 뒤의 요청이 군의 일을 마친 다음 크기 상한에 걸린다. 세션의 상태는 투입 닫힘에 머문다."""
    limit = {"state_bytes": 20}
    longer = {"root_id": root_id("p2", "Piece 2."), "text": "A longer piece."}  # 8 + 15
    payload = {
        "source_replace": longer,
        "source_retract": {"root_id": longer["root_id"]},
        "experience_add": {"pieces": [{**piece(3), "text": "Another"}]},  # 16 + 7
    }[op]
    # 철회는 state를 줄이므로 줄지 않는 군으로 본다: 남은 것 옆에 만든 글을 둔다
    if op == "source_retract":
        adapter = HoardingAdapterDouble
    else:
        adapter = doubles.AdapterDouble
    config = suspending(2, 3)
    with running(config=config, adapter=adapter) as client:
        client.ok("session_start", start_payload(tmp_path, budget=limit))
        client.feed(1, 2)
        client.ok("end_feed")
        client.ask("i1")
        assert client.refused(op, {**payload, "reopen": True}) == BUDGET_EXCEEDED
        assert client.ok("status")["state"] == "feed_closed"
        client.ok("shutdown")
    assert events(tmp_path)[-1]["event"] == "suspend" and feed_ended(tmp_path) is False
    with running(config=world_config(2, 3), adapter=adapter) as client:
        client.ok("session_start", start_payload(tmp_path, budget=limit))
        assert client.refused("restore") == BUDGET_EXCEEDED
        client.ok("shutdown")
    end = done(tmp_path)
    assert end["status"] == "INVALID"
    assert end["reason"].startswith("over the budget of state_bytes; the feed was not ended")


class HoardingAdapterDouble(doubles.AdapterDouble):
    """철회할 때 15 bytes의 만든 글을 남긴다."""

    def retract_source(self, root_id, remaining):
        super().retract_source(root_id, remaining)
        self.pieces.append(doubles.GeneratedText("s" * 15))
        return self._change()


def test_a_run_that_was_never_fed_has_no_feed_to_end(tmp_path):
    """조각을 하나도 받지 않은 run의 까닭은 과제가 없는 칸뿐이다."""
    suspend_before_feed(tmp_path)
    assert feed_ended(tmp_path) is False
    with running(config=world_config(2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("restore")
        client.ok("shutdown")
    end = done(tmp_path)
    assert end["status"] == "INVALID" and "the feed was not ended" not in end["reason"]


def test_a_session_without_a_world_may_be_closed_after_an_open_feed(tmp_path):
    payload = start_payload(tmp_path, seeds={"world_seed": None})
    with running(config=doubles.RunConfig(on_shutdown="suspend")) as client:
        client.ok("session_start", payload)
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.feed(2, reopen=True)
        client.ok("shutdown")
    assert feed_ended(tmp_path) is False
    with running(config=doubles.RunConfig()) as client:
        client.ok("session_start", payload)
        client.ok("restore")
        client.ok("shutdown")
    assert (done(tmp_path)["status"], done(tmp_path)["reason"]) == ("OK", None)


def test_the_end_of_a_feed_that_keeps_the_state_is_saved_anew(tmp_path):
    """이 군의 end_feed는 state를 바꾸지 않는다. 열린 투입의 저장본과 다른 것은 투입이 끝난 것뿐이다."""
    with running(config=suspending(2)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        saved = client.ok("save", {"snapshot": "open"})
        client.ok("end_feed")
        client.ok("shutdown")
    (last,) = events(tmp_path, "suspend")
    assert last["state_digest"] == saved["state_digest"] and last["snapshot"] != "open"
    assert feed_ended(tmp_path) is True
    with running(config=world_config(2)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("restore")
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    rows = check_metrics(metrics(tmp_path), complete=True)
    assert segments(rows) == [
        ("prep", None, 0), ("feed", "in", 2), ("prep", None, 0), ("task", "in", 1)
    ]  # fmt: skip
    assert done(tmp_path)["status"] == "OK"


# --- 잇기 전의 대조 --------------------------------------------------------------------


def _change_the_manifest(root):
    path = root / "runs/r1/manifest.json"
    path.chmod(0o644)
    data = path.read_bytes()
    assert data.count(b'"harness_seed":5') == 1
    path.write_bytes(data.replace(b'"harness_seed":5', b'"harness_seed":6'))


def _drop_a_metric(root):
    _drop_the_last_line(root / "runs/r1/metrics.jsonl")


def _drop_a_source(root):
    _drop_the_last_line(root / "state/r1/source_ledger.jsonl")


def _change_the_bundle(root):
    (path,) = (root / "state/r1/versions").glob("*/*")
    path.write_bytes(path.read_bytes().replace(b"Piece 1.", b"Piece 9."))


def _change_the_bundle_manifest(root):
    (path,) = (root / "state/r1/snapshots").iterdir()
    path.write_bytes(path.read_bytes().replace(b'"feed_ended":true', b'"feed_ended":false'))


def _remove_the_snapshot(root):
    (path,) = (root / "state/r1/snapshots").iterdir()
    path.unlink()


def _change_bytes(path, old, new):
    data = path.read_bytes()
    assert data.count(old) >= 1
    path.write_bytes(data.replace(old, new, 1))


def _drop_a_prediction(root):
    _drop_the_last_line(root / "runs/r1/outputs/predictions.jsonl")


def _change_a_raw_output(root):
    _change_bytes(root / "runs/r1/outputs/calls.jsonl", b'"text":"glowed"', b'"text":"froze"')


def _make_up_a_reask(root):
    line = {"item_id": "i1", "tier": "in", "ask_index": 2, "state_digest": HASH, "answer": {}}
    (root / "runs/r1/outputs/reasks.jsonl").write_text(json.dumps(line) + "\n")


def _change_the_first_event(root):
    path = root / "runs/r1/events.jsonl"
    pid = json.loads(path.read_bytes().splitlines()[0])["pid"]
    _change_bytes(path, b'"pid":%d' % pid, b'"pid":%d' % (pid + 1))


def _remove_the_reasks(root):
    (root / "runs/r1/outputs/reasks.jsonl").unlink()


def _add_an_event(root):
    with open(root / "runs/r1/events.jsonl", "ab") as stream:
        stream.write(b'{"at":"2026-12-23T01:00:00Z","event":"resume"}\n')


@pytest.mark.parametrize(
    "damage, code",
    [
        (_change_the_manifest, LEDGER_MISMATCH),
        (_drop_a_metric, LEDGER_MISMATCH),
        (_drop_a_prediction, LEDGER_MISMATCH),
        (_change_a_raw_output, LEDGER_MISMATCH),
        (_make_up_a_reask, LEDGER_MISMATCH),
        (_remove_the_reasks, LEDGER_MISMATCH),
        (_change_the_first_event, LEDGER_MISMATCH),
        (_drop_a_source, LEDGER_MISMATCH),
        (_change_the_bundle, LEDGER_MISMATCH),
        (_change_the_bundle_manifest, LEDGER_MISMATCH),
        (_remove_the_snapshot, BAD_REQUEST),
        (_add_an_event, BAD_REQUEST),
    ],
)
def test_a_changed_record_is_not_continued(tmp_path, damage, code):
    suspend_after_task(tmp_path)
    damage(tmp_path)
    before = contents(tmp_path)
    with running(config=suspending(2, 3)) as client:
        assert client.refused("session_start", start_payload(tmp_path)) == code
        assert client.ok("status")["state"] == "before_session"
    assert contents(tmp_path) == before


# 이은 쪽이 중단 이벤트에서 읽는 값: 저장본과 그 state, 다시 견줄 파일들, 가중치, 이어갈 칸
SUSPENDED = [
    "snapshot", "bundle_sha256", "state_digest", "source_ledger_sha256", "manifest_sha256",
    "events_sha256", "metrics_sha256", "predictions_sha256", "calls_sha256", "reasks_sha256",
    "weights_sha256", "tier",
]  # fmt: skip


@pytest.mark.parametrize("how", ["absent", "null"])
@pytest.mark.parametrize("name", SUSPENDED)
def test_a_suspension_without_one_of_its_values_is_not_continued(tmp_path, name, how):
    """마지막 줄에서 그 값 하나만 뺀다. 나머지는 중단할 때의 것 그대로다."""
    suspend_after_task(tmp_path)
    path = tmp_path / "runs/r1/events.jsonl"
    data = path.read_bytes()
    *earlier, last = data.splitlines(keepends=True)
    event = json.loads(last)
    assert event["event"] == "suspend" and json_bytes(event) + b"\n" == last
    assert event[name] is not None
    if how == "absent":
        del event[name]
    else:
        event[name] = None
    path.write_bytes(b"".join(earlier) + json_bytes(event) + b"\n")
    before = doubles.tree(tmp_path)
    with running(config=suspending(2, 3)) as client:
        error = client.send("session_start", start_payload(tmp_path)).error
        assert client.ok("status")["state"] == "before_session"
    assert (error.code, error.message) == (LEDGER_MISMATCH, f"the suspend event has no {name}")
    assert doubles.tree(tmp_path) == before
    path.write_bytes(data)  # 값이 다 있으면 이어진다
    with running(config=suspending(2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("restore")


def split_the_suspension(root):
    """`events.jsonl`의 내용을 마지막 줄 앞까지와 중단 이벤트로 가른다."""
    *earlier, last = (root / "runs/r1/events.jsonl").read_bytes().splitlines(keepends=True)
    event = json.loads(last)
    assert event["event"] == "suspend" and json_bytes(event) + b"\n" == last
    return b"".join(earlier), event


def refused_start(root):
    """잇는 시작이 거부된다. run은 중단된 그대로다. 오류의 코드와 글을 돌려준다."""
    before = doubles.tree(root)
    with running(config=world_config(2, 3)) as client:
        error = client.send("session_start", start_payload(root)).error
        assert client.ok("status")["state"] == "before_session"
    assert doubles.tree(root) == before and "runs/r1/DONE" not in before
    return error.code, error.message


def go_on_to_the_end(root):
    """`suspend_after_task`의 run을 이어 다음 칸까지 돌리고 OK로 닫는다. 잠금이 풀려 있어야 열린다."""
    with running(config=world_config(2, 3)) as client:
        client.ok("session_start", start_payload(root))
        client.ok("restore")
        client.ok("end_feed")
        client.feed(3, reopen=True)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert (done(root)["status"], done(root)["reason"]) == ("OK", None)


# 값마다 바꿔 넣을 것과 잇는 시작의 오류. 파일의 hash는 그 파일과, 저장본의 값은 저장본과 다르다
CHANGED = {
    **dict.fromkeys(SUSPENDED, (OTHER_HASH, LEDGER_MISMATCH)),
    "snapshot": ("s9", BAD_REQUEST),  # 없는 저장본이다
    "weights_sha256": (OTHER_HASH, REVISION_MISMATCH),
    "tier": ("near", LEDGER_MISMATCH),
}


@pytest.mark.parametrize("name", SUSPENDED)
def test_a_suspension_with_one_of_its_values_changed_is_not_continued(tmp_path, name):
    """이을 때 쓰는 값은 모두 파일, 저장본, 가중치와 견주어진다. 줄의 나머지와 줄바꿈은 그대로다."""
    suspend_after_task(tmp_path)
    earlier, event = split_the_suspension(tmp_path)
    path = tmp_path / "runs/r1/events.jsonl"
    value, code = CHANGED[name]
    assert event[name] != value
    path.write_bytes(earlier + json_bytes({**event, name: value}) + b"\n")
    assert refused_start(tmp_path)[0] == code
    path.write_bytes(earlier + json_bytes(event) + b"\n")
    go_on_to_the_end(tmp_path)


@pytest.mark.parametrize(
    "changes, names",
    [
        ({"tier": "near"}, "tier"),
        ({"tier": "over2"}, "tier"),  # 설정에 없는 칸이다
        ({"state_digest": OTHER_HASH}, "state_digest"),
        ({"tier": "near", "state_digest": OTHER_HASH}, "tier, state_digest"),
    ],
)
def test_the_suspension_says_the_same_as_its_snapshot(tmp_path, changes, names):
    suspend_after_task(tmp_path)
    earlier, event = split_the_suspension(tmp_path)
    saved = json.loads((tmp_path / f"state/r1/snapshots/{event['snapshot']}.json").read_bytes())
    assert {name: saved[name] for name in changes} == {name: event[name] for name in changes}
    path = tmp_path / "runs/r1/events.jsonl"
    path.write_bytes(earlier + json_bytes({**event, **changes}) + b"\n")
    message = f"the suspend event and its snapshot differ in {names}"
    assert refused_start(tmp_path) == (LEDGER_MISMATCH, message)


# --- 중단 줄의 끝 ----------------------------------------------------------------------


def test_a_suspend_line_without_its_newline_is_not_continued(tmp_path):
    suspend_after_task(tmp_path)
    path = tmp_path / "runs/r1/events.jsonl"
    data = path.read_bytes()
    assert data[-1:] == b"\n" and data[-2:-1] == b"}"
    path.write_bytes(data[:-1])
    message = "events.jsonl is not the one that was suspended"
    assert refused_start(tmp_path) == (LEDGER_MISMATCH, message)
    path.write_bytes(data)
    go_on_to_the_end(tmp_path)
    after = path.read_bytes()
    assert after.startswith(data) and after.endswith(b"\n")
    names = [event["event"] for event in events(tmp_path)]  # 줄마다 JSON 하나로 읽힌다
    assert names[names.index("suspend") :] == [
        "suspend", "resume", "restore", "segment-open", "segment-close", "segment-open", "asked",
        "segment-close", "end",
    ]  # fmt: skip


@pytest.mark.parametrize("more", [b"\n", b" ", b"\r", b"{", b"null\n", b'{"event":"resume"'])
def test_more_bytes_after_the_suspend_line_are_no_suspended_run(tmp_path, more):
    suspend_after_task(tmp_path)
    with open(tmp_path / "runs/r1/events.jsonl", "ab") as stream:
        stream.write(more)
    assert refused_start(tmp_path)[0] == BAD_REQUEST


def _with_a_done(root, earlier, event):
    (root / "runs/r1/DONE").write_text("{}\n")
    return earlier + json_bytes(event)


def _with_another_last_event(root, earlier, event):
    return earlier + json_bytes({**event, "event": "resume"})


def _without_its_tier(root, earlier, event):
    return earlier + json_bytes({name: event[name] for name in event if name != "tier"})


def _with_another_manifest(root, earlier, event):
    _change_the_manifest(root)
    return earlier + json_bytes(event)


USED = "the run folder is already used, and not by a run suspended last"


@pytest.mark.parametrize(
    "damage, code, message",
    [
        (_with_a_done, BAD_REQUEST, USED),
        (_with_another_last_event, BAD_REQUEST, USED),
        (_without_its_tier, LEDGER_MISMATCH, "the suspend event has no tier"),
        (_with_another_manifest, LEDGER_MISMATCH,
         "manifest.json is not the one that was suspended"),
    ],
)  # fmt: skip
def test_the_end_of_the_suspend_line_is_looked_at_after_the_older_checks(
    tmp_path, damage, code, message
):
    """줄바꿈도 없는 폴더다. 먼저 있던 대조가 먼저 말한다."""
    suspend_after_task(tmp_path)
    path = tmp_path / "runs/r1/events.jsonl"
    path.write_bytes(damage(tmp_path, *split_the_suspension(tmp_path)))
    before = doubles.tree(tmp_path)
    with running(config=world_config(2, 3)) as client:
        error = client.send("session_start", start_payload(tmp_path)).error
    assert (error.code, error.message) == (code, message)
    assert doubles.tree(tmp_path) == before


@pytest.mark.parametrize(
    "suspend", [suspend_before_feed, suspend_mid_feed, suspend_after_task]
)
def test_a_resumed_start_that_fails_at_its_end_deletes_nothing(tmp_path, monkeypatch, suspend):
    """대조를 모두 지나 `resume`까지 모아 둔 다음, 응답을 만들다가 실패한다."""
    suspend(tmp_path)
    before, reached = doubles.tree(tmp_path), []

    def fail(session):
        reached.append(session.recorder.manifest_sha256)
        raise RuntimeError("the runtime broke")

    with running(config=suspending(2, 3)) as client:
        with monkeypatch.context() as patch:
            patch.setattr(Session, "start_data", fail)
            assert client.refused("session_start", start_payload(tmp_path)) == INTERNAL
        assert reached == [sha256(tmp_path / "runs/r1/manifest.json")]
        assert client.ok("status")["state"] == "before_session"
        assert doubles.tree(tmp_path) == before
        client.ok("session_start", start_payload(tmp_path))  # 잠금은 풀렸고 다시 이을 수 있다
        client.ok("restore")
        client.ok("shutdown")
    assert events(tmp_path)[-1]["event"] == "suspend"


# --- 이을 때의 읽기와 훑기의 실패 -------------------------------------------------------------------


def suspend_with_a_folder(root):
    """칸이 하나인 run을 과제 뒤에 중단한다. 중단 저장본은 판 2이고 파일이 아래 폴더에도 있다."""
    with running(config=suspending(2), adapter=doubles.NestedAdapterDouble) as client:
        client.ok("session_start", start_payload(root))
        client.feed(1, 2)
        client.ok("save", {"snapshot": "s1"})
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    name = events(root)[-1]["snapshot"]
    record = json.loads((root / f"state/r1/snapshots/{name}.json").read_bytes())
    assert name != "s1" and record["version"] == 2


@pytest.mark.parametrize(
    "place", ["versions", "snapshots", "versions/v000002", "versions/v000002/deep"]
)
def test_a_resumed_start_that_cannot_open_a_folder_leaves_the_run_suspended(
    tmp_path, monkeypatch, place
):
    """그 폴더를 여는 k번째만 실패한다. 판의 번호를 셀 때든 중단 저장본을 읽을 때든 같다."""
    doubles.drifting(monkeypatch)

    def story(number):
        root = tmp_path / str(number)
        suspend_with_a_folder(root)
        before = doubles.tree(root)
        with running(config=world_config(2), adapter=doubles.NestedAdapterDouble) as client:
            with monkeypatch.context() as patch:
                fault = doubles.fault_on_open(patch, root / "state/r1" / place, number)
                error = client.send("session_start", start_payload(root)).error
            if number == 0:
                assert error is None
                return fault.met
            assert (error and error.code, fault.failed) == (INTERNAL, 1), number
            assert client.ok("status")["state"] == "before_session"
            assert doubles.tree(root) == before
            doubles.go_on_and_close(client, root)

    doubles.every_time(story)


def test_a_resumed_start_that_does_not_know_of_the_lock_leaves_it(tmp_path, monkeypatch):
    """`lock`을 묻는 일과, 잠근 뒤에 상태 폴더를 여는 일(두 번째다)이 함께 실패한다."""
    suspend_with_a_folder(tmp_path)
    state = tmp_path / "state/r1"
    before = doubles.tree(tmp_path)
    assert before["state/r1/lock"] is not None
    with running(config=world_config(2), adapter=doubles.NestedAdapterDouble) as client:
        with monkeypatch.context() as patch:
            asked = doubles.fault_on_lstat(patch, state / "lock", 1)
            opened = doubles.fault_on_open(patch, state, 2)
            assert client.refused("session_start", start_payload(tmp_path)) == INTERNAL
        assert asked.failed == opened.failed == 1
        assert doubles.tree(tmp_path) == before
        doubles.go_on_and_close(client, tmp_path)


@pytest.mark.parametrize("there", [True, False])
def test_a_run_that_may_have_a_done_is_not_continued(tmp_path, monkeypatch, there):
    """`DONE`이 있는지 묻는 일이 한 번 실패한다. `there`면 다른 실행의 것이 정말로 있다."""
    suspend_with_a_folder(tmp_path)
    path = tmp_path / "runs/r1/DONE"
    if there:
        path.write_bytes(b"theirs\n")
    before = doubles.tree(tmp_path)
    with running(config=world_config(2), adapter=doubles.NestedAdapterDouble) as client:
        with monkeypatch.context() as patch:
            asked = doubles.fault_on_lstat(patch, path, 1)
            error = client.send("session_start", start_payload(tmp_path)).error
        assert asked.failed == 1
        assert error is not None and (error.code, error.message) == (BAD_REQUEST, USED)
        assert client.ok("status")["state"] == "before_session"
        assert doubles.tree(tmp_path) == before
        if there:
            path.unlink()
        doubles.go_on_and_close(client, tmp_path)


def test_the_first_restore_goes_by_the_name_of_the_suspension(tmp_path, monkeypatch):
    """중단 저장본 s1보다 나중에 저장한 s2가 있다. 이름을 주지 않아도 s1이고 s2는 읽지 않는다."""
    with running(config=suspending(1)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("save", {"snapshot": "s1"})
        client.ok("save", {"snapshot": "s2"})
        client.ok("restore", {"snapshot": "s1"})
        client.ok("shutdown")
    assert events(tmp_path)[-1]["snapshot"] == "s1"
    other = tmp_path / "state/r1/snapshots/s2.json"
    with running(config=world_config(1)) as client:
        client.ok("session_start", start_payload(tmp_path))
        with monkeypatch.context() as patch:
            fault = doubles.fault_on_read(patch, other, None)
            assert client.ok("restore")["snapshot"] == "s1"
            assert fault.met == 0
            with pytest.raises(OSError):  # 읽었으면 실패했다
                other.read_bytes()
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    doubles.ended_ok(tmp_path)


WORLD = dict(world_config(2, 3).world)


@pytest.mark.parametrize(
    "config, changes",
    [
        (suspending(2), {}),  # 칸 하나
        (suspending(2, 3, 4), {}),
        (suspending(2, 4), {}),  # 이름은 같고 누적 조각 수가 다르다
        (suspending(2, 3, rendering="obs"), {}),
        (suspending(2, 3, world={**WORLD, "world_sha256": OTHER_HASH}), {}),
        (suspending(2, 3), {"arm": "base"}),
        (suspending(2, 3), {"seeds": {"harness_seed": 6}}),
        (suspending(2, 3), {"budget": {"calls": 100}}),
        (suspending(2, 3), {"served_w": 1024}),
        (suspending(2, 3), {"dtype": "bfloat16"}),
        (suspending(2, 3), {"device": "cuda:0"}),
    ],
)
def test_another_run_is_not_continued(tmp_path, config, changes):
    suspend_after_task(tmp_path)
    before = contents(tmp_path)
    with running(config=config) as client:
        payload = start_payload(tmp_path, **changes)
        assert client.refused("session_start", payload) == BAD_REQUEST
    assert contents(tmp_path) == before
    with running(config=suspending(2, 3)) as client:  # 맞는 청은 여전히 잇는다
        client.ok("session_start", start_payload(tmp_path))


def test_the_device_is_compared_with_the_sealed_manifest(tmp_path):
    """저장본의 대조까지 가기 전에 manifest의 장치가 다르다고 말한다."""
    suspend_after_task(tmp_path)
    before = contents(tmp_path)
    with running(config=suspending(2, 3)) as client:
        payload = start_payload(tmp_path, device="cuda:0")
        error = client.send("session_start", payload).error
    assert error.code == BAD_REQUEST and "execution.device" in error.message
    assert contents(tmp_path) == before


def test_other_weights_do_not_continue_the_run(tmp_path):
    """파일의 hash가 같아도 메모리에 올라온 가중치가 중단할 때의 것이 아니다."""
    suspend_after_task(tmp_path)
    before = contents(tmp_path)
    opener = OpenBackendDouble(weights=OTHER_HASH)
    with running(config=suspending(2, 3), open_backend=opener) as client:
        error = client.send("session_start", start_payload(tmp_path)).error
        assert client.ok("status")["state"] == "before_session"
    assert error.code == REVISION_MISMATCH and "weights" in error.message
    assert contents(tmp_path) == before
    with running(config=suspending(2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("restore")
        client.ok("shutdown")
    assert [e["weights_sha256"] for e in events(tmp_path) if "weights_sha256" in e] == [HASH] * 4


def test_other_code_does_not_continue_the_run(tmp_path):
    suspend_after_task(tmp_path)
    before = contents(tmp_path)
    with running(config=suspending(2, 3), code_state={**CODE, "commit": "f" * 40}) as client:
        assert client.refused("session_start", start_payload(tmp_path)) == BAD_REQUEST
    assert contents(tmp_path) == before


def test_a_run_that_ended_is_not_continued(tmp_path):
    suspend_after_task(tmp_path)
    with running(config=world_config(2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("restore")
        client.ok("shutdown")
    assert done(tmp_path)["status"] == "INVALID"  # 다음 칸을 돌지 않았다
    before = contents(tmp_path)
    with running(config=suspending(2, 3)) as client:
        assert client.refused("session_start", start_payload(tmp_path)) == BAD_REQUEST
    assert contents(tmp_path) == before
    # DONE만 보태도 끝난 run이다
    suspend_after_task(tmp_path / "two")
    (tmp_path / "two/runs/r1/DONE").write_bytes((tmp_path / "runs/r1/DONE").read_bytes())
    before = contents(tmp_path / "two")
    with running(config=suspending(2, 3)) as client:
        assert client.refused("session_start", start_payload(tmp_path / "two")) == BAD_REQUEST
    assert contents(tmp_path / "two") == before


def test_a_run_whose_process_died_is_not_continued(tmp_path):
    with running(config=suspending(2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("save", {"snapshot": "s1"})
    assert client.exit_code == 1  # shutdown 없이 입력이 끝났다
    before = contents(tmp_path)
    with running(config=suspending(2, 3)) as client:
        assert client.refused("session_start", start_payload(tmp_path)) == BAD_REQUEST
    assert contents(tmp_path) == before


# --- 복원하기 전의 이은 세션 -----------------------------------------------------------


def test_a_resumed_session_first_restores_the_suspended_snapshot(tmp_path):
    with running(config=suspending(2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("save", {"snapshot": "earlier"})
        root = client.feed(2)["pieces"][0]["root_id"]
        client.ok("save", {"snapshot": "s1"})
        digest = client.digest()
        client.ok("shutdown")
    before = contents(tmp_path)
    with running(config=suspending(2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        for op, payload in [
            ("experience_add", {"pieces": [piece(2)]}),
            ("end_feed", {}),
            ("ask", {**question("i1"), "mode": "gen"}),
            ("task_batch", {"questions": [question("i1")], "mode": "gen"}),
            ("source_retract", {"root_id": root}),
            ("source_replace", {"root_id": root, "text": "Another."}),
            ("save", {"snapshot": "s1"}),
            ("restore", {"snapshot": "earlier"}),
            ("restore", {"snapshot": "unknown"}),
        ]:
            assert client.refused(op, payload) == BAD_REQUEST, op
        status = client.ok("status")
        assert (status["state"], status["session"]["pieces"]) == ("feed_open", 0)
        assert contents(tmp_path) == before  # 아직 아무것도 쓰지 않았다
        assert client.ok("restore", {"snapshot": "s1"})["state_digest"] == digest
        assert client.ok("status")["session"]["pieces"] == 2
        client.ok("end_feed")
        client.ask("i1")
        # 복원한 뒤에는 그 칸의 다른 저장본도 된다
        assert client.ok("restore", {"snapshot": "earlier", "reopen": True})["pieces"] == 1
        client.ok("shutdown")
    names = [event["event"] for event in events(tmp_path)]
    assert names.count("resume") == 1 and names.index("resume") == names.index("suspend") + 1


@pytest.mark.parametrize("ending", ["shutdown", "end of input", "failed restore"])
def test_a_process_that_ends_before_the_restore_leaves_the_run_suspended(tmp_path, ending):
    suspend_mid_feed(tmp_path)
    before = contents(tmp_path)
    adapter = doubles.ForgetfulAdapterDouble if ending == "failed restore" else (
        doubles.AdapterDouble
    )  # fmt: skip
    # 닫으라는 설정이어도 복원하지 않은 run은 끝내지 않는다
    with running(config=world_config(2, 3), adapter=adapter) as client:
        client.ok("session_start", start_payload(tmp_path))
        if ending == "failed restore":
            assert client.refused("restore") == INTERNAL
            assert client.refused("restore") == INTERNAL
        if ending != "end of input":
            client.ok("shutdown")
    assert contents(tmp_path) == before
    with running(config=world_config(2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        assert client.ok("restore")["pieces"] == 1


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
@pytest.mark.parametrize("applied", [True, False])  # 거짓이면 군의 state는 빈 것 그대로다
@pytest.mark.parametrize("suspend", [suspend_mid_feed, suspend_after_task])
def test_a_first_restore_that_the_group_fails_leaves_the_run_suspended(
    tmp_path, monkeypatch, suspend, applied, on_shutdown
):
    """군이 예산의 코드를 올려도 세션은 끝나고 run은 중단된 그대로다. 다음 프로세스가 잇는다."""
    suspend(tmp_path)
    before = doubles.tree(tmp_path)
    error = ContractError(BUDGET_EXCEEDED, "the group gave up")
    adapter = doubles.failing_restore(monkeypatch, 1, error, applied=applied)
    config = world_config(2, 3, on_shutdown=on_shutdown)
    with running(config=config, adapter=adapter) as client:
        client.ok("session_start", start_payload(tmp_path))
        assert client.refused("restore") == BUDGET_EXCEEDED
        called = list(adapter.called)
        assert client.refused("restore") == BUDGET_EXCEEDED
        assert adapter.called == called and called.count("restore") == 1
        client.ok("status")
        client.ok("shutdown")
    assert client.exit_code == 0 and doubles.tree(tmp_path) == before
    with running(config=world_config(2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        if client.ok("restore")["pieces"] == 1:
            client.feed(2)
        client.ok("end_feed")
        client.ask("i1")
        client.feed(3, reopen=True)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert (done(tmp_path)["status"], done(tmp_path)["reason"]) == ("OK", None)
    line = append_run_line(tmp_path / "ledger.tsv", tmp_path / "runs/r1", phase="P0-1")
    assert line["status"] == "OK"


def _received_one_piece_less(root):
    """중단한 저장본과 그것을 가리키는 끝 줄을 함께 고친다. 여는 때의 대조는 모두 지난다."""
    (snapshot,) = (root / "state/r1/snapshots").iterdir()
    path = root / "runs/r1/events.jsonl"
    *earlier, last = path.read_bytes().splitlines(keepends=True)
    old = sha256(snapshot).encode()
    assert last.count(old) == 1
    _change_bytes(snapshot, b'"received_pieces":2', b'"received_pieces":1')
    path.write_bytes(b"".join(earlier) + last.replace(old, sha256(snapshot).encode()))


def test_a_first_restore_that_is_refused_leaves_the_run_suspended(tmp_path, monkeypatch):
    suspend_after_task(tmp_path)
    honest = contents(tmp_path)
    _received_one_piece_less(tmp_path)
    before = contents(tmp_path)
    reached = []
    monkeypatch.setattr(doubles.ReachingAdapterDouble, "where", "restore")
    monkeypatch.setattr(doubles.ReachingAdapterDouble, "reach", lambda self: reached.append(1))
    with running(config=world_config(2, 3), adapter=doubles.ReachingAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        status = client.ok("status")
        assert client.refused("restore") == LEDGER_MISMATCH
        assert client.refused("restore") == LEDGER_MISMATCH  # 세션은 이어지고 답도 같다
        assert client.ok("status") == status and reached == []
        client.ok("shutdown")
    assert contents(tmp_path) == before and events(tmp_path, "resume") == []
    for name, data in honest.items():
        (tmp_path / name).chmod(0o644)
        (tmp_path / name).write_bytes(data)
    with running(config=world_config(2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        assert client.ok("restore")["pieces"] == 2
        client.ok("end_feed")
        client.feed(3, reopen=True)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert done(tmp_path)["status"] == "OK"


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
@pytest.mark.parametrize("damage", [_drop_the_last_line, _change_a_text])
def test_a_source_ledger_changed_before_the_first_restore_leaves_the_run_suspended(
    tmp_path, monkeypatch, damage, on_shutdown
):
    """이은 세션이 여는 때의 대조를 지난 다음에 바뀐다. 다음에 잇는 시작도 그것을 거부한다."""
    suspend_after_task(tmp_path)
    reached = []
    monkeypatch.setattr(doubles.ReachingAdapterDouble, "where", "restore")
    monkeypatch.setattr(doubles.ReachingAdapterDouble, "reach", lambda self: reached.append(1))
    config = world_config(2, 3, on_shutdown=on_shutdown)
    with running(config=config, adapter=doubles.ReachingAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        damage(tmp_path / "state/r1/source_ledger.jsonl")
        before, status = contents(tmp_path), client.ok("status")
        assert client.refused("restore") == LEDGER_MISMATCH
        assert client.refused("restore") == LEDGER_MISMATCH
        assert client.ok("status") == status and reached == []
        client.ok("shutdown")
    assert contents(tmp_path) == before and "runs/r1/DONE" not in before
    with running(config=config) as client:
        assert client.refused("session_start", start_payload(tmp_path)) == LEDGER_MISMATCH
    assert contents(tmp_path) == before


def test_a_source_ledger_put_back_before_the_first_restore_is_continued(tmp_path):
    """복원을 기다리는 동안의 거부는 run에 아무것도 남기지 않는다."""
    suspend_after_task(tmp_path)
    source = tmp_path / "state/r1/source_ledger.jsonl"
    honest = source.read_bytes()
    with running(config=world_config(2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        _drop_the_last_line(source)
        assert client.refused("restore") == LEDGER_MISMATCH
        source.write_bytes(honest)
        assert client.ok("restore")["pieces"] == 2
        client.ok("end_feed")
        client.feed(3, reopen=True)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert (done(tmp_path)["status"], done(tmp_path)["reason"]) == ("OK", None)


def test_a_snapshot_of_another_run_is_not_restored_after_the_first_restore(tmp_path):
    """모델, arm, 칸이 같은 다른 run의 저장본을 폴더와 manifest째 가져다 둔다."""
    other = [("w1", "Another first."), ("w2", "Another second.")]
    with running(config=suspending(2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path, run_id="r2"))
        client.ok("experience_add", {"pieces": [
            {**piece(n), "piece_id": name, "text": text}
            for n, (name, text) in enumerate(other, 1)
        ]})  # fmt: skip
        client.ok("save", {"snapshot": "theirs"})
        client.ok("shutdown")
    suspend_after_task(tmp_path)
    mine, theirs = tmp_path / "state/r1", tmp_path / "state/r2"
    record = json.loads((theirs / "snapshots/theirs.json").read_bytes())
    version = f"v{record['version']:06d}"
    with running(config=world_config(2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("restore")
        client.ok("end_feed")
        answer = client.ask("i1")
        # 이 run의 저장본과 겹치지 않는 번호로 둔다. 다른 값은 그대로다
        record = {**record, "version": 9, "artifact_id": "r2/v9"}
        (mine / "versions/v000009").mkdir()
        for path in (theirs / "versions" / version).iterdir():
            (mine / "versions/v000009" / path.name).write_bytes(path.read_bytes())
        (mine / "snapshots/theirs.json").write_bytes(json_bytes(record) + b"\n")
        before, status = contents(tmp_path), client.ok("status")
        payload = {"snapshot": "theirs", "reopen": True}
        assert client.refused("restore", payload) == LEDGER_MISMATCH
        assert contents(tmp_path) == before and client.ok("status") == status
        assert client.ask("i1") == answer  # 과제 구간도 그대로다
        client.feed(3, reopen=True)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert len(events(tmp_path, "resume")) == len(events(tmp_path, "restore")) == 1
    rows = check_metrics(metrics(tmp_path), complete=True)
    assert segments([r for r in rows if r["clock_id"] == clock_ids(rows)[1]]) == [
        ("prep", None, 0), ("task", "in", 0), ("feed", "near", 1), ("task", "near", 1)
    ]  # fmt: skip
    assert done(tmp_path)["status"] == "OK"


def test_an_event_held_until_the_restore_is_missed_too(tmp_path, monkeypatch):
    """이은 세션이 모아 둔 `resume`의 줄 하나만 쓰지 못한다."""
    append = records.append_event

    def append_event(run_dir, event, at, **fields):
        if event == "resume":
            raise OSError("no space left")
        append(run_dir, event, at, **fields)

    suspend_after_task(tmp_path)
    monkeypatch.setattr(records, "append_event", append_event)
    with running(config=suspending(2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        assert client.refused("restore") == INTERNAL
        client.ok("shutdown")
    assert len(events(tmp_path, "suspend")) == 1 and events(tmp_path)[-1]["event"] == "end"
    end = done(tmp_path)
    assert end["status"] == "INVALID"
    assert "a line of events.jsonl could not be written" in end["reason"]


USES = {
    "generate": lambda self: self.backend.generate("Look back.", max_new_tokens=4),
    "tool_call": lambda self: self.meter.tool_call(
        "search", argument_bytes=1, result_bytes=1, wall_ms=1.0
    ),
}


@pytest.mark.parametrize("quiet", [False, True])  # 참이면 군이 거부를 삼키고 돌아온다
@pytest.mark.parametrize("use", USES)
def test_a_group_that_computes_while_it_restores_leaves_the_run_suspended(
    tmp_path, monkeypatch, use, quiet
):
    """준비 구간의 복원에서 모델이나 계량기를 부른다. 부르지 않는 군으로는 다시 이을 수 있다."""
    monkeypatch.setattr(doubles.ReachingAdapterDouble, "where", "restore")
    monkeypatch.setattr(doubles.ReachingAdapterDouble, "reach", USES[use])
    monkeypatch.setattr(doubles.ReachingAdapterDouble, "quiet", quiet)
    suspend_after_task(tmp_path)
    before = contents(tmp_path)
    opener = OpenBackendDouble()
    arguments = {"adapter": doubles.ReachingAdapterDouble, "open_backend": opener}
    with running(config=world_config(2, 3), **arguments) as client:
        digest = client.ok("session_start", start_payload(tmp_path))["state_digest"]
        assert client.refused("restore") == BAD_REQUEST
        # 빈 state 그대로다. 삼킨 군은 제 state를 이미 되돌렸다
        assert (client.digest() == digest) is not quiet
        client.ok("shutdown")
    assert client.exit_code == 0 and opener.backends[0].forwards == 0
    assert contents(tmp_path) == before
    with running(config=world_config(2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("restore")
        client.ok("end_feed")
        client.feed(3, reopen=True)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert done(tmp_path)["status"] == "OK"


@pytest.mark.parametrize("quiet", [False, True])
def test_the_end_of_a_feed_that_was_ended_before_uses_no_model(tmp_path, monkeypatch, quiet):
    """앞 프로세스가 끝낸 투입의 end_feed에는 열린 구간이 없다."""
    monkeypatch.setattr(doubles.ReachingAdapterDouble, "where", "end_feed")
    monkeypatch.setattr(doubles.ReachingAdapterDouble, "quiet", quiet)
    monkeypatch.setattr(
        doubles.ReachingAdapterDouble, "reach",
        lambda self: self.backend.generate("Look back.", max_new_tokens=4),
    )  # fmt: skip
    suspend_after_task(tmp_path)
    opener = OpenBackendDouble()
    with running(
        config=world_config(2, 3), adapter=doubles.ReachingAdapterDouble, open_backend=opener
    ) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("restore")
        rows = metrics(tmp_path)
        raw = (tmp_path / "runs/r1/outputs/calls.jsonl").read_bytes()
        assert client.refused("end_feed") == BAD_REQUEST
        assert opener.backends[0].forwards == 0
        assert metrics(tmp_path) == rows
        assert (tmp_path / "runs/r1/outputs/calls.jsonl").read_bytes() == raw
        client.ok("shutdown")
    assert done(tmp_path)["status"] == "INVALID"


PLACES = {
    # 군이 모델이나 계량기를 부르는 method, 그것을 부르게 하는 요청, 그 뒤에 세션이 끝나 있는가
    "save": ("save", ("save", {"snapshot": "s2"}), False),
    "diff": ("diff", ("diff", {}), False),
    "restore": ("restore", ("restore", {"snapshot": "s1", "reopen": True}), True),
    "first restore of a resumed run": ("restore", ("restore", {}), True),
    "end_feed of a resumed run": ("end_feed", ("end_feed", {}), True),
}


def refused_story(root, monkeypatch, place, use, quiet):
    """군이 `place`에서 거부되는 세션. 응답들과, 상태 폴더와 run에 남은 것을 준다."""
    where, (op, payload), _ = PLACES[place]
    resumed = place.endswith("resumed run")
    monkeypatch.setattr(doubles.ReachingAdapterDouble, "where", None)
    if resumed:
        suspend_after_task(root)
    answers = []
    config = world_config(2, 3) if resumed else world_config(2)
    with running(config=config, adapter=doubles.ReachingAdapterDouble) as client:
        client.ok("session_start", start_payload(root))
        if not resumed:
            client.feed(1, 2)
            client.ok("end_feed")
            client.ok("save", {"snapshot": "s1"})
        elif op != "restore":
            client.ok("restore")
        for name, value in {"where": where, "reach": USES[use], "quiet": quiet}.items():
            monkeypatch.setattr(doubles.ReachingAdapterDouble, name, value)
        asked = ("ask", {**question("i2"), "mode": "gen"})
        for request in [(op, payload), asked, (op, payload), ("shutdown", {})]:
            response = client.send(*request)
            error = response.error
            answers.append(response.data if error is None else (error.code, error.message))
    ended = root / "runs/r1/DONE"
    return {
        "answers": answers,
        "state": contents(root / "state"),
        "events": [(e["event"], e.get("error_code"), e.get("snapshot")) for e in events(root)],
        "calls": len(calls(metrics(root))),
        "done": ended.exists() and (done(root)["status"], done(root)["reason"]),
    }


@pytest.mark.parametrize("use", USES)
@pytest.mark.parametrize("place", PLACES)
def test_a_group_that_swallows_a_refusal_ends_as_one_that_does_not(
    tmp_path, monkeypatch, place, use
):
    loud, quiet = [
        refused_story(tmp_path / name, monkeypatch, place, use, quiet)
        for name, quiet in (("loud", False), ("quiet", True))
    ]
    assert quiet == loud
    first, asked, again, _ = quiet["answers"]
    assert first[:2] == (
        BAD_REQUEST,
        "the model and the meter are used only during feed_piece, end_feed, retract_source, "
        "replace_source, sleep, store moves, ask or fork_probe in an open segment",
    )
    if not PLACES[place][2]:  # 그 요청만 실패했다
        assert asked["raw_text"] == doubles.REPLY and again == first
        assert quiet["done"] == ("OK", None)
    else:
        assert asked[0] == again[0] == BAD_REQUEST and "status and shutdown" in asked[1]
        if place.startswith("first restore"):  # 이은 run은 중단된 그대로다
            assert quiet["done"] is False
        else:
            assert quiet["done"][0] == "INVALID"
    assert not any("s2" in name for name in quiet["state"])  # 게시한 것이 없다


@pytest.mark.parametrize("quiet", [False, True])
def test_a_suspension_whose_save_meets_a_refusal_makes_the_run_invalid(
    tmp_path, monkeypatch, quiet
):
    """`shutdown`이 스스로 하는 save다. 응답에는 오류가 없고 까닭은 DONE에 있다."""
    for name, value in {"where": "save", "reach": USES["generate"], "quiet": quiet}.items():
        monkeypatch.setattr(doubles.ReachingAdapterDouble, name, value)
    with running(config=suspending(2), adapter=doubles.ReachingAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        client.ok("end_feed")
        before = doubles.tree(tmp_path / "state/r1")
        client.ok("shutdown")
    assert doubles.tree(tmp_path / "state/r1") == before
    assert events(tmp_path, "save") == []
    assert doubles.invalid(tmp_path)[0] == "shutdown failed with BAD_REQUEST"


def test_a_process_that_ends_before_the_end_of_an_ended_feed_keeps_the_snapshot(tmp_path):
    """투입이 끝난 저장본을 복원하고 end_feed 전에 끝난다. 이 칸의 투입이 끝난 것은 그대로다."""
    config = suspending(2)
    with running(config=config) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        client.ok("end_feed")
        client.ok("save", {"snapshot": "s1"})
        client.ok("shutdown")
    with running(config=config) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("restore")
        client.ok("shutdown")
    (first, second) = events(tmp_path, "suspend")
    assert first["snapshot"] == second["snapshot"] == "s1"
    assert first["bundle_sha256"] == second["bundle_sha256"]
    snapshots = tmp_path / "state/r1/snapshots"
    assert [path.name for path in snapshots.iterdir()] == ["s1.json"]
    with running(config=config) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("restore")
        client.ok("save", {"snapshot": "s2"})  # end_feed 앞에 만든 저장본도 투입이 끝난 것이다
        client.ok("shutdown")
    assert json.loads((snapshots / "s2.json").read_bytes())["feed_ended"] is True
    with running(config=world_config(2)) as client:
        client.ok("session_start", start_payload(tmp_path))
        assert client.ok("restore")["snapshot"] == "s2"
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    rows = check_metrics(metrics(tmp_path), complete=True)
    assert [s for s in segments(rows) if s[0] == "feed"] == [("feed", "in", 2)]
    assert done(tmp_path)["status"] == "OK"


def test_only_one_process_continues_a_run(tmp_path):
    suspend_mid_feed(tmp_path)
    argv = [*DOUBLE_RUNTIME, "--config", write_config(tmp_path, 2, 3)]
    payload = start_payload(tmp_path)
    payload["base"] += "@" + doubles.REVISION
    before = contents(tmp_path)
    with child(argv, tmp_path) as holder, child(argv, tmp_path) as second:
        holder.ok("session_start", payload)
        assert second.refused("session_start", payload) == STATE_LOCKED
        doubles.kill(holder)
        assert contents(tmp_path) == before  # 복원하기 전에 죽은 프로세스는 흔적이 없다
        second.ok("session_start", payload)
        assert second.ok("restore")["pieces"] == 1


def test_a_suspended_run_is_free_until_it_goes_on(tmp_path):
    """중단하면 run 폴더의 잠금이 풀리고, 다른 프로세스가 이으면 그 프로세스가 끝날 때까지 쥔다."""
    suspend_mid_feed(tmp_path)
    run, ledger = tmp_path / "runs/r1", tmp_path / "ledger.tsv"
    assert not is_locked(run)
    payload = start_payload(tmp_path)
    payload["base"] += "@" + doubles.REVISION
    argv = [*DOUBLE_RUNTIME, "--config", write_config(tmp_path, 2, 3)]
    with child(argv, tmp_path) as client:
        client.ok("session_start", payload)
        not_failed(ledger, run, BAD_REQUEST, GOING_ON)  # 마지막 이벤트는 아직 `suspend`다
        client.ok("restore")
        not_failed(ledger, run, BAD_REQUEST, GOING_ON)
        doubles.kill(client)
        assert not is_locked(run)
        row = append_run_line(ledger, run, phase="P0-1", failed=True)
        assert (row["run_id"], row["status"]) == ("r1", "FAILED")


def test_a_run_folder_that_is_held_is_not_continued(tmp_path):
    """상태 폴더는 비어 있는데 run 폴더의 잠금만 다른 쪽이 쥐고 있다."""
    suspend_mid_feed(tmp_path)
    run, before = tmp_path / "runs/r1", contents(tmp_path)
    with running(config=world_config(2, 3)) as client:
        with holding(run):
            assert client.refused("session_start", start_payload(tmp_path)) == STATE_LOCKED
            assert contents(tmp_path) == before
        client.ok("session_start", start_payload(tmp_path))
        assert client.ok("restore")["pieces"] == 1


def test_the_lock_is_held_before_the_suspension_is_read(tmp_path, monkeypatch):
    suspend_mid_feed(tmp_path)
    run, seen = tmp_path / "runs/r1", []
    read_suspension = sessions.read_suspension

    def read(folder):
        seen.append(is_locked(run))
        return read_suspension(folder)

    monkeypatch.setattr(sessions, "read_suspension", read)
    with running(config=world_config(2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        assert seen == [True]
        client.ok("shutdown")  # 이어받지 않고 끝난다. run은 중단된 그대로다
        assert not is_locked(run)


def test_a_run_folder_that_is_not_one_is_refused_before_it_is_read(tmp_path, monkeypatch):
    suspend_mid_feed(tmp_path)
    run, seen = tmp_path / "runs/r1", []
    opened, read_suspension = os.open, sessions.read_suspension
    failed = []

    def opening(path, flags, *args, **kwargs):
        if path == run and flags & os.O_DIRECTORY and not failed:
            failed.append(path)
            raise NotADirectoryError(errno.ENOTDIR, "the run is not a folder")
        return opened(path, flags, *args, **kwargs)

    def read(folder):
        seen.append(is_locked(folder))
        return read_suspension(folder)

    monkeypatch.setattr(os, "open", opening)
    monkeypatch.setattr(sessions, "read_suspension", read)
    payload = start_payload(tmp_path)
    with running(config=world_config(2, 3)) as client:
        response = client.send("session_start", payload)
        assert failed == [run] and run.is_dir()
        assert seen == []
        assert response.error.code == BAD_REQUEST
        assert response.error.message == "the run folder is already used, and not by a run suspended last"
        client.ok("session_start", payload)
        assert seen == [True]
        client.ok("shutdown")


def test_a_refused_start_on_a_used_run_folder_lets_it_go(tmp_path):
    """읽어 보고 거부한 폴더(끝난 run)와, 폴더가 아닌 것. 거부의 코드는 잠금이 없을 때와 같다."""
    suspend_mid_feed(tmp_path)
    run = tmp_path / "runs/r1"
    (run / "DONE").write_bytes(b"{}")
    (tmp_path / "runs/r2").write_bytes(b"")
    with running(config=world_config(2, 3)) as client:
        assert client.refused("session_start", start_payload(tmp_path)) == BAD_REQUEST
        assert not is_locked(run)
        assert client.refused("session_start", start_payload(tmp_path, run_id="r2")) == BAD_REQUEST


# --- 이은 프로세스의 장부 --------------------------------------------------------------


def test_a_tier_suspended_mid_feed_is_fed_to_the_end(tmp_path):
    suspend_mid_feed(tmp_path)
    before = metrics(tmp_path)
    with running(config=world_config(2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("restore")
        assert client.refused("end_feed") == BAD_REQUEST  # 칸의 조각이 아직 남았다
        client.feed(2)
        client.ok("end_feed")
        client.ask("i1")
        client.feed(3, reopen=True)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    rows = check_metrics(metrics(tmp_path), complete=True)
    assert rows[: len(before)] == before
    old, new = clock_ids(rows)
    mine = [row for row in rows if row["clock_id"] == new]
    assert segments(mine) == [
        ("prep", None, 0), ("feed", "in", 1), ("task", "in", 1), ("feed", "near", 1),
        ("task", "near", 1),
    ]  # fmt: skip
    fed = [(r["input_index"], r["piece_id"], r["state_bytes"]) for r in mine
           if r["row_type"] == "state" and r["segment"] == "feed"]  # fmt: skip
    # 순번 없는 것은 투입의 끝이다
    assert fed == [(1, "p2", 16), (None, None, 16), (1, "p3", 24), (None, None, 24)]
    assert done(tmp_path)["status"] == "OK"
    # 이어 넣은 state는 한 번에 넣은 state와 같다
    with running(config=world_config(3)) as client:
        client.ok("session_start", start_payload(tmp_path / "scratch"))
        client.feed(1, 2, 3)
        assert client.digest() == events(tmp_path, "segment-close")[-1]["state_digest"]


def test_a_run_suspended_after_a_task_goes_on_to_the_next_tier(tmp_path):
    suspend_after_task(tmp_path)
    before = metrics(tmp_path)
    predictions = (tmp_path / "runs/r1/outputs/predictions.jsonl").read_bytes()
    assert predictions.count(b"\n") == 2
    with running(config=world_config(2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("restore")
        client.ok("end_feed")
        client.feed(3, reopen=True)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    rows = check_metrics(metrics(tmp_path), complete=True)
    assert rows[: len(before)] == before
    last = calls(before)[-1]["call_index"]
    assert last == 6  # 생성 하나와 선택지 다섯
    assert [row["call_index"] for row in calls(rows)] == [1, 2, 3, 4, 5, 6, 7]
    old, new = clock_ids(rows)
    assert segments([row for row in rows if row["clock_id"] == new]) == [
        ("prep", None, 0), ("feed", "near", 1), ("task", "near", 1)
    ]  # fmt: skip
    after = (tmp_path / "runs/r1/outputs/predictions.jsonl").read_bytes()
    assert after.startswith(predictions) and after.count(b"\n") == 3
    raw = lines(tmp_path / "runs/r1/outputs/calls.jsonl")
    assert [line["call_index"] for line in raw] == [1, 2, 3, 4, 5, 6, 7]
    assert done(tmp_path)["status"] == "OK"
    # 두 프로세스의 run도 원장에서는 한 줄이다
    line = append_run_line(tmp_path / "ledger.tsv", tmp_path / "runs/r1", phase="P0-1")
    assert (line["status"], line["tiers"], line["task_calls"]) == ("OK", "in,near", 7)


def test_a_run_suspended_in_the_second_tier_goes_on_there(tmp_path):
    with running(config=suspending(1, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.feed(2, reopen=True)
        client.ok("shutdown")
    with running(config=suspending(1, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("restore")
        client.feed(3)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    # 모든 칸을 마친 run은 복원만 하고 닫는다
    with running(config=world_config(1, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("restore")
        client.ok("shutdown")
    rows = check_metrics(metrics(tmp_path), complete=True)
    assert segments(rows) == [
        ("prep", None, 0), ("feed", "in", 1), ("task", "in", 1), ("feed", "near", 1),
        ("prep", None, 0), ("feed", "near", 1), ("task", "near", 1), ("prep", None, 0),
    ]  # fmt: skip
    assert done(tmp_path)["status"] == "OK"


def test_the_budget_counts_the_earlier_process(tmp_path):
    suspend_after_task(tmp_path, budget={"calls": 6})  # 여섯을 모두 썼다
    with running(config=world_config(2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path, budget={"calls": 6}))
        client.ok("restore")
        client.ok("end_feed")
        assert client.refused("ask", {**question("i2"), "mode": "gen"}) == BUDGET_EXCEEDED
        client.ok("shutdown")
    assert calls(metrics(tmp_path))[-1]["call_index"] == 7  # 넘긴 연산은 장부에 남는다
    (exceeded,) = events(tmp_path, "budget-exceeded")
    assert exceeded["reason"] == "calls"


def test_a_run_suspended_over_its_budget_can_still_be_closed(tmp_path):
    limit = {"calls": 1}
    with running(config=suspending(1)) as client:
        client.ok("session_start", start_payload(tmp_path, budget=limit))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        assert client.refused("ask", {**question("i2"), "mode": "gen"}) == BUDGET_EXCEEDED
        client.ok("shutdown")
    assert events(tmp_path)[-1]["event"] == "suspend"
    with running(config=world_config(1)) as client:
        client.ok("session_start", start_payload(tmp_path, budget=limit))
        assert client.refused("restore") == BUDGET_EXCEEDED
        assert client.refused("end_feed") == BUDGET_EXCEEDED
        client.ok("shutdown")
    assert events(tmp_path)[-1]["event"] == "end"
    assert done(tmp_path)["status"] == "OK"  # 넘긴 것은 채점이 장부에서 본다


def test_the_time_of_the_earlier_process_counts(tmp_path):
    clock = ClockDouble()
    limit = {"wall_ms": 100}
    with running(config=suspending(2, 3), monotonic_ns=clock) as client:
        client.ok("session_start", start_payload(tmp_path, budget=limit))
        client.feed(1)
        clock.advance(90)
        client.ok("shutdown")
    later = ClockDouble()  # 다른 프로세스의 단조 시계는 다른 값에서 시작한다
    with running(config=suspending(2, 3), monotonic_ns=later) as client:
        client.ok("session_start", start_payload(tmp_path, budget=limit))
        client.ok("restore")
        later.advance(5)  # 구간 밖의 시간이다
        client.feed(2)
        later.advance(11)
        assert client.refused("end_feed") == BUDGET_EXCEEDED
        client.ok("shutdown")
    walls = [r["wall_ms"] for r in metrics(tmp_path) if r["row_type"] == "segment"]
    assert walls == [0, 90, 0, 11]


def test_a_run_goes_through_three_processes(tmp_path):
    with running(config=suspending(3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("shutdown")
    with running(config=suspending(3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("restore")
        root = client.feed(2)["pieces"][0]["root_id"]
        client.ok("source_retract", {"root_id": root})
        client.ok("shutdown")
    with running(config=world_config(3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        assert client.ok("restore")["pieces"] == 1
        client.feed(3)  # 철회한 것까지 셋을 받았다
        client.ok("end_feed")
        client.ask("i1")
        digest = client.digest()
        client.ok("shutdown")
    rows = check_metrics(metrics(tmp_path), complete=True)
    assert len(clock_ids(rows)) == 3
    assert [s for s in segments(rows) if s[0] == "feed"] == [("feed", "in", 1)] * 3
    assert done(tmp_path)["status"] == "OK"
    with running(config=world_config(3)) as client:
        client.ok("session_start", start_payload(tmp_path / "scratch"))
        client.feed(1, 3)
        assert client.digest() == digest


def test_a_source_is_retracted_after_a_resumption(tmp_path):
    suspend_after_task(tmp_path)
    with running(config=world_config(2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("restore")
        root = root_id("p1", "Piece 1.")
        assert client.ok("source_retract", {"root_id": root})["pieces"] == 1
        client.ok("end_feed")
        client.ask("i1")
        client.feed(3, reopen=True)
        client.ok("end_feed")
        client.ask("i1")
        digest = client.digest()
        client.ok("shutdown")
    rows = check_metrics(metrics(tmp_path), complete=True)
    assert segments([row for row in rows if row["clock_id"] == clock_ids(rows)[1]]) == [
        ("prep", None, 0), ("feed", "in", 0), ("task", "in", 0), ("feed", "near", 1),
        ("task", "near", 1),
    ]  # fmt: skip
    assert done(tmp_path)["status"] == "OK"
    with running(config=world_config(3)) as client:
        client.ok("session_start", start_payload(tmp_path / "scratch"))
        client.feed(2, 3)
        assert client.digest() == digest


def test_a_session_without_a_world_is_continued(tmp_path):
    payload = start_payload(tmp_path, seeds={"world_seed": None})
    config = doubles.RunConfig(on_shutdown="suspend")
    with running(config=config) as client:
        client.ok("session_start", payload)
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    with running(config=doubles.RunConfig()) as client:
        client.ok("session_start", payload)
        client.ok("restore")
        client.feed(2)
        client.ok("end_feed")
        client.ask("i2")
        client.ok("shutdown")
    check_metrics(metrics(tmp_path), complete=True)
    assert done(tmp_path)["status"] == "OK"


def test_a_run_of_changed_code_can_be_suspended_but_not_become_ok(tmp_path):
    dirty = {**CODE, "dirty": True, "diff_sha256": HASH}
    suspend_after_task(tmp_path, code_state=dirty)
    assert events(tmp_path)[-1]["event"] == "suspend"
    with running(config=world_config(2, 3), code_state=dirty) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("restore")
        client.ok("end_feed")
        client.feed(3, reopen=True)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    end = done(tmp_path)
    assert end["status"] == "INVALID" and "dirty" in end["reason"]


def test_an_end_feed_that_changes_a_finished_feed_ends_the_session(tmp_path):
    with running(config=suspending(2), adapter=GrowingAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        client.ok("end_feed")
        client.ok("shutdown")
    with running(config=world_config(2), adapter=GrowingAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("restore")
        assert client.refused("end_feed") == INTERNAL
        client.ok("shutdown")
    assert done(tmp_path)["status"] == "INVALID"


class GrowingAdapterDouble(doubles.AdapterDouble):
    """end_feed를 부를 때마다 만든 글이 하나 는다. 계약을 어긴 것이다."""

    def end_feed(self):
        self.pieces.append(doubles.GeneratedText("a note"))
        return self._change()


# --- 이 run이 그 이름으로 마지막에 저장한 저장본 ----------------------------------------------------------

P2 = root_id("p2", "Piece 2.")
Summing = doubles.SummingAdapterDouble


@pytest.fixture
def growth(monkeypatch):
    """`SummingAdapterDouble`이 다음 end_feed에서 더할 글의 bytes. 비면 더하지 않는다."""
    sizes: list[int] = []
    monkeypatch.setattr(Summing, "sizes", sizes)
    return sizes


@pytest.fixture
def restored(monkeypatch):
    """군의 restore가 받은 판 폴더의 이름."""
    names, restore = [], doubles.AdapterDouble.restore

    def record(self, folder):
        names.append(folder.name)
        return restore(self, folder)

    monkeypatch.setattr(Summing, "restore", record)
    return names


def put(source, target, name):
    """저장본 하나를 판 폴더와 manifest째 다른 상태 폴더의 같은 자리에 둔다."""
    manifest = source / f"snapshots/{name}.json"
    version = f"versions/v{json.loads(manifest.read_bytes())['version']:06d}"
    shutil.rmtree(target / version, ignore_errors=True)
    shutil.copytree(source / version, target / version)
    shutil.copyfile(manifest, target / f"snapshots/{name}.json")


def lose_the_snapshot(folder, name):
    """그 저장본의 판 폴더와 manifest를 함께 지운다. 잃은 번호를 돌려준다."""
    path = folder / f"snapshots/{name}.json"
    version = json.loads(path.read_bytes())["version"]
    shutil.rmtree(folder / f"versions/v{version:06d}")
    path.unlink()
    return version


def check_it_is_not_restored(client, root, restored, name, code):
    """두 번 거부하고, 군도 세션도 두 폴더의 bytes도 그대로다."""
    before = contents(root), client.ok("status"), list(restored)
    for _ in range(2):
        assert client.refused("restore", {"snapshot": name}) == code
    assert (contents(root), client.ok("status"), restored) == before


ONE_OR_TWO = pytest.mark.parametrize("resumed", [False, True], ids=["one process", "resumed"])


@contextmanager
def going_on(root, resumed, first, **arguments):
    """`first`가 요청을 보낸 세션. `resumed`면 중단했다가 이어 중단 저장본을 복원한 것이다."""
    on_shutdown = "suspend" if resumed else "close"
    with running(config=world_config(2, on_shutdown=on_shutdown), **arguments) as client:
        client.ok("session_start", start_payload(root))
        first(client)
        if resumed:
            client.ok("shutdown")
        else:
            yield client
    if resumed:
        with running(config=world_config(2), **arguments) as client:
            client.ok("session_start", start_payload(root))
            client.ok("restore")
            yield client


def save_two(client, growth, size):
    """만든 글이 `size` bytes인 state를 s1로, 조각 하나를 철회한 state를 s2로 저장한다."""
    client.feed(1, 2)
    growth.append(size)
    client.ok("end_feed")
    client.ok("save", {"snapshot": "s1"})
    client.ok("source_retract", {"root_id": P2, "reopen": True})
    client.ok("save", {"snapshot": "s2"})


@ONE_OR_TWO
@pytest.mark.parametrize("name", ["s1", "s3"])  # s3는 다른 실행만 저장한 이름이다
def test_a_snapshot_of_another_execution_of_the_run_is_not_restored(
    tmp_path, growth, restored, name, resumed
):
    """run 이름, 조각, 요청이 같은 다른 실행이다. 만든 글의 길이만 달라 앞의 대조는 모두 지난다."""
    twin = tmp_path / "twin"
    with running(config=world_config(2), adapter=Summing) as client:
        client.ok("session_start", start_payload(twin))
        save_two(client, growth, 5)
        client.ok("save", {"snapshot": "s3"})
        client.ok("shutdown")
    mine, theirs, kept = tmp_path / "state/r1", twin / "state/r1", tmp_path / "kept"
    with going_on(
        tmp_path, resumed, lambda client: save_two(client, growth, 9), adapter=Summing
    ) as client:
        shutil.copytree(mine, kept)
        old, new = (
            json.loads((folder / "snapshots/s1.json").read_bytes()) for folder in (mine, theirs)
        )
        assert {field for field in old if old[field] != new[field]} == {
            "content_hashes", "state_digest", "state_size"
        }  # fmt: skip
        put(theirs, mine, name)
        check_it_is_not_restored(client, tmp_path, restored, name, LEDGER_MISMATCH)
        if name == "s1":
            put(kept, mine, name)
        assert client.ok("restore", {"snapshot": "s1"})["pieces"] == 2  # 철회 앞으로 돌아간다
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert (done(tmp_path)["status"], done(tmp_path)["reason"]) == ("OK", None)


@ONE_OR_TWO
def test_an_earlier_save_under_the_same_name_is_not_restored(
    tmp_path, growth, restored, resumed
):
    """이 run의 것이어도 그 이름으로 다시 저장하기 앞의 것이면 아니다."""
    mine, earlier, kept = (tmp_path / name for name in ("state/r1", "earlier", "kept"))

    def save_again(client):
        client.feed(1)
        client.ok("save", {"snapshot": "s1"})
        shutil.copytree(mine, earlier)
        client.feed(2)
        client.ok("save", {"snapshot": "s1"})

    with going_on(tmp_path, resumed, save_again, adapter=Summing) as client:
        shutil.copytree(mine, kept)
        put(earlier, mine, "s1")
        check_it_is_not_restored(client, tmp_path, restored, "s1", LEDGER_MISMATCH)
        put(kept, mine, "s1")
        assert client.ok("restore", {"snapshot": "s1"})["pieces"] == 2
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert (done(tmp_path)["status"], done(tmp_path)["reason"]) == ("OK", None)


def test_a_suspended_snapshot_swapped_after_the_start_is_not_restored(
    tmp_path, growth, restored
):
    """session_start의 대조를 지난 다음에 같은 이름의 다른 저장본이 그 자리에 놓인다."""
    twin, mine, kept = tmp_path / "twin", tmp_path / "state/r1", tmp_path / "kept"
    for root, size in ((twin, 5), (tmp_path, 9)):
        with running(config=suspending(2), adapter=Summing) as client:
            client.ok("session_start", start_payload(root))
            client.feed(1, 2)
            growth.append(size)
            client.ok("end_feed")
            client.ok("shutdown")
    suspended, other = (events(root, "suspend")[0] for root in (tmp_path, twin))
    name = suspended["snapshot"]
    assert other["snapshot"] == name and other["bundle_sha256"] != suspended["bundle_sha256"]
    with running(config=world_config(2), adapter=Summing) as client:
        client.ok("session_start", start_payload(tmp_path))
        shutil.copytree(mine, kept)
        put(twin / "state/r1", mine, name)
        check_it_is_not_restored(client, tmp_path, restored, name, BAD_REQUEST)
        assert client.refused("restore") == BAD_REQUEST and restored == []
        put(kept, mine, name)
        assert client.ok("restore")["state_digest"] == suspended["state_digest"]
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert (done(tmp_path)["status"], done(tmp_path)["reason"]) == ("OK", None)


def test_the_suspension_alone_names_its_snapshot(tmp_path):
    """`save`의 줄이 없는 기록이다. 중단 이벤트가 가리키는 저장본도 이 run이 저장한 것이다."""
    suspend_mid_feed(tmp_path)
    path = tmp_path / "runs/r1/events.jsonl"
    *earlier, last = path.read_bytes().splitlines(keepends=True)
    kept = b"".join(line for line in earlier if json.loads(line)["event"] != "save")
    old, new = (hashlib.sha256(data).hexdigest() for data in (b"".join(earlier), kept))
    assert old != new and last.count(old.encode()) == 1
    path.write_bytes(kept + last.replace(old.encode(), new.encode()))
    with running(config=world_config(2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        assert client.ok("restore")["pieces"] == 1


# --- 이은 세션이 견주는 state ---------------------------------------------------------------------------


class UndoingAdapterDouble(doubles.DriftingAdapterDouble):
    """end_feed가 만든 글을 모두 지운다. 몰래 든 글도 지워져 저장할 때의 state로 돌아간다."""

    def end_feed(self):
        self.pieces = [part for part in self.pieces if part.origin == "observed"]
        return super().end_feed()


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
@pytest.mark.parametrize("adapter", [doubles.DriftingAdapterDouble, UndoingAdapterDouble])
def test_a_state_changed_after_the_restore_of_an_ended_feed_is_not_ended(
    tmp_path, monkeypatch, adapter, on_shutdown
):
    """이은 세션은 구간 없이 end_feed를 받는다. 군의 end_feed는 불리지 않는다."""
    suspend_after_task(tmp_path)
    group = doubles.drifting(monkeypatch)
    config = world_config(2, 3, on_shutdown=on_shutdown)
    with running(config=config, adapter=adapter) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("restore")
        doubles.drift(client)
        assert client.refused("end_feed") == STATE_MUTATED
        assert "end_feed" not in group.called
        assert client.refused("ask", {**question("i2"), "mode": "gen"}) == STATE_MUTATED
        client.ok("shutdown")
    assert len(events(tmp_path, "state-mutated")) == len(events(tmp_path, "suspend")) == 1
    end = done(tmp_path)
    reason = "the check before end_feed failed with STATE_MUTATED"
    assert end["status"] == "INVALID" and end["reason"].startswith(reason)


@pytest.mark.parametrize("place, before", [("before end_feed", 0), ("after end_feed", 1)])
def test_a_state_that_cannot_be_read_around_an_end_feed_ends_the_session(
    tmp_path, monkeypatch, place, before
):
    suspend_after_task(tmp_path)
    group = doubles.drifting(monkeypatch)
    with running(config=world_config(2, 3), adapter=group) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("restore")
        if before:  # end_feed 앞의 값은 재고 그 뒤에 잃는다
            group.after.append(("state_digest", doubles.lose))
        else:
            doubles.drift(client, doubles.lose)
        assert client.refused("end_feed") == INTERNAL
        assert group.called.count("end_feed") == before
        assert client.refused("save") == INTERNAL
        client.ok("shutdown")
    assert events(tmp_path, "state-mutated") == []
    end = done(tmp_path)
    reason = f"the state could not be checked {place} (RuntimeError)"
    assert end["status"] == "INVALID" and end["reason"].startswith(reason)


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
def test_a_save_of_a_resumed_session_that_changes_the_state_is_not_published(
    tmp_path, monkeypatch, on_shutdown
):
    suspend_after_task(tmp_path)
    group = doubles.drifting(monkeypatch)
    config = world_config(2, 3, on_shutdown=on_shutdown)
    with running(config=config, adapter=group) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("restore")
        client.ok("end_feed")
        before = doubles.tree(tmp_path / "state")
        group.after.append(("save", doubles.note))
        assert client.refused("save", {"snapshot": "s2"}) == STATE_MUTATED
        assert client.refused("ask", {**question("i2"), "mode": "gen"}) == STATE_MUTATED
        client.ok("shutdown")
    assert doubles.tree(tmp_path / "state") == before
    # 저장과 중단은 앞 프로세스의 것 하나씩이다
    for name in ("save", "suspend", "state-mutated"):
        assert len(events(tmp_path, name)) == 1, name
    end = done(tmp_path)
    assert end["status"] == "INVALID"
    assert end["reason"].startswith("save failed with STATE_MUTATED")


def test_a_resumed_session_does_not_issue_the_number_of_its_lost_snapshot(tmp_path):
    """복원한 바로 뒤에 그 저장본이 판 폴더와 manifest째 없어졌다. 새 저장본의 부모는 자신이 아니다."""
    suspend_after_task(tmp_path)
    folder = tmp_path / "state/r1"
    with running(config=world_config(2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        name = client.ok("restore")["snapshot"]
        assert lose_the_snapshot(folder, name) == 1
        client.ok("save", {"snapshot": "s2"})
        client.ok("end_feed")
        client.feed(3, reopen=True)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    record = json.loads((folder / "snapshots/s2.json").read_bytes())
    assert (record["artifact_id"], record["parent_versions"]) == ("r1/v2", ["r1/v1"])
    assert (done(tmp_path)["status"], done(tmp_path)["reason"]) == ("OK", None)


def test_a_number_seen_only_at_the_opening_is_not_issued_again(tmp_path):
    """중단 저장본(판 1)보다 큰 판 2를 여는 때에만 보았다."""
    folder = tmp_path / "state/r1"
    with running(config=suspending(2)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("save", {"snapshot": "s1"})
        client.ok("save", {"snapshot": "s2"})
        client.ok("restore", {"snapshot": "s1"})
        client.ok("shutdown")
    assert events(tmp_path)[-1]["snapshot"] == "s1"
    with running(config=world_config(2)) as client:
        client.ok("session_start", start_payload(tmp_path))
        assert lose_the_snapshot(folder, "s2") == 2
        client.ok("restore")
        client.ok("save", {"snapshot": "s3"})
    assert json.loads((folder / "snapshots/s3.json").read_bytes())["version"] == 3


# --- 손대지 않은 run --------------------------------------------------------------------------------


def _asks(*item_ids):
    return {"questions": [question(item_id) for item_id in item_ids], "mode": "gen"}


def _pieces(*numbers):
    return {"pieces": [piece(number) for number in numbers]}


# 칸의 누적 조각 수가 3, 3, 5인 run의 요청 열. 투입을 다시 여는 요청에는 `reopen`이 있다
AGAIN = {"reopen": True}
HONEST = [
    ("experience_add", _pieces(1, 2)),
    ("save", {"snapshot": "a"}),
    ("status", {}),
    ("experience_add", _pieces(3)),
    ("diff", {}),
    ("restore", {"snapshot": "a"}),  # 열린 투입에서 조각 둘로 돌아간다
    ("experience_add", _pieces(3)),
    ("end_feed", {}),
    ("diff", {}),
    ("save", {"snapshot": "b"}),
    ("ask", {**question("i1"), "mode": "gen"}),
    ("status", {}),
    ("save", {}),
    ("task_batch", _asks("i2", "i3")),
    ("save", {"snapshot": "b"}),  # 같은 이름으로 다시 저장한다
    ("ask", {**question("i1"), "mode": "gen"}),
    ("source_retract", {"root_id": P2, **AGAIN}),
    ("save", {"snapshot": "c"}),
    ("end_feed", {}),  # 새 조각 없이 끝낸다
    ("ask", {**question("i4"), "mode": "gen"}),
    ("source_replace", {"root_id": root_id("p3", "Piece 3."), "text": "Another.", **AGAIN}),
    ("diff", {}),
    ("end_feed", {}),
    ("task_batch", _asks("i4", "i5")),
    ("restore", {"snapshot": "b", **AGAIN}),  # 과제 뒤에 철회와 교체 앞으로 돌아간다
    ("status", {}),
    ("end_feed", {}),  # 투입을 끝낸 저장본이다
    ("ask", {**question("i5"), "mode": "gen"}),
    ("end_feed", AGAIN),  # 빈 다음 칸
    ("save", {"snapshot": "d"}),
    ("ask", {**question("i1"), "mode": "gen"}),
    ("experience_add", {**_pieces(4, 5), **AGAIN}),
    ("save", {"snapshot": "d"}),
    ("restore", {"snapshot": "d"}),
    ("end_feed", {}),
    ("task_batch", _asks("i1", "i2")),
    ("diff", {}),
    ("save", {"snapshot": "e"}),
    ("ask", {**question("i3"), "mode": "gen"}),
]
ANSWERED = [
    ("i1", "in"), ("i2", "in"), ("i3", "in"), ("i4", "in"), ("i5", "in"), ("i1", "near"),
    ("i1", "over2"), ("i2", "over2"), ("i3", "over2"),
]  # fmt: skip
DISTINCT = {"in": 5, "near": 1, "over2": 3}  # 칸마다 물은 서로 다른 문항의 수(ANSWERED를 센 것)


def test_the_honest_run_has_every_kind_of_request():
    """아래의 시험이 섞는 요청 열을 센다."""
    ops = [op for op, _ in HONEST]
    assert {op: ops.count(op) for op in ops} == {
        "experience_add": 4, "end_feed": 6, "save": 8, "restore": 3, "source_retract": 1,
        "source_replace": 1, "diff": 4, "status": 3, "ask": 6, "task_batch": 3,
    }  # fmt: skip
    empty_tier = HONEST.index(("end_feed", AGAIN))
    assert ops[empty_tier - 1] == "ask"  # 과제 바로 뒤의 end_feed다
    first, second = (HONEST.index((op, {**payload})) for op, payload in [
        ("save", {"snapshot": "b"}), ("restore", {"snapshot": "b", **AGAIN})
    ])  # fmt: skip
    assert {"source_retract", "source_replace"} <= set(ops[first:second])


@pytest.mark.parametrize(
    "cuts",
    [(), *((place,) for place in range(1, len(HONEST))), tuple(range(1, len(HONEST)))],
    ids=lambda cuts: "at every step" if len(cuts) > 1 else f"at {cuts[0]}" if cuts else "never",
)
def test_a_group_that_keeps_the_rules_is_never_accused(tmp_path, cuts):
    """state를 몰래 바꾸지 않는 군의 run을 한 번에 돌리거나 `cuts`의 자리마다 중단했다가 잇는다."""
    parts = [HONEST[start:end] for start, end in zip((0, *cuts), (*cuts, None), strict=True)]
    ended = False  # 마지막 요청까지 투입이 닫혀 있다
    for number, part in enumerate(parts):
        last = number == len(parts) - 1
        config = world_config(3, 3, 5, on_shutdown="close" if last else "suspend")
        with running(config=config, adapter=doubles.DiffAdapterDouble) as client:
            client.ok("session_start", start_payload(tmp_path))
            if number:
                client.ok("restore")
                if ended:
                    client.ok("end_feed")
            for op, payload in part:
                client.ok(op, payload)  # 거부가 하나라도 있으면 여기서 실패한다
                if op == "end_feed":
                    ended = True
                elif op in ("experience_add", "restore", "source_retract", "source_replace"):
                    ended = False
            client.ok("shutdown")
    assert events(tmp_path, "state-mutated") == events(tmp_path, "ask-failed") == []
    assert len(events(tmp_path, "suspend")) == len(cuts)
    assert (done(tmp_path)["status"], done(tmp_path)["reason"]) == ("OK", None)
    answered = lines(tmp_path / "runs/r1/outputs/predictions.jsonl")
    assert [(line["item_id"], line["tier"]) for line in answered] == ANSWERED
    # 다시 물은 문항이 어느 구간에 들어도 칸의 `n_inputs`는 물은 서로 다른 문항의 수다
    rows = check_metrics(metrics(tmp_path), complete=True)
    counted = {
        tier: values["increment"]["task"]["n_inputs"] for tier, values in tier_values(rows).items()
    }
    assert counted == DISTINCT
    asked = {(event["item_id"], event["tier"]) for event in events(tmp_path, "asked")}
    assert asked == set(ANSWERED)
    # 이 군은 질문마다 모델을 부른다. 장부에서 세어도 같다
    assert {tier: len(items) for tier, items in asked_items(rows).items()} == DISTINCT
    closed = dict.fromkeys(DISTINCT, 0)
    for event in events(tmp_path, "segment-close"):
        if event["segment"] == "task":
            closed[event["tier"]] += event["count"]
    assert closed == DISTINCT

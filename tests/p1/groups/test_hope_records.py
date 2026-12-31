"""무작위 초기화 소형 CPU 모델을 쓴 기록을 runtime의 장부와 대조한다."""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import pytest
import torch

from fcl.contracts import registry
from fcl.contracts.canon import hash_obj, parse_json, root_id
from fcl.contracts.errors import BAD_REQUEST, INTERNAL
from fcl.contracts.files import Question
from fcl.model.contracts.record_checks import check_against_ledger, check_records
from fcl.model.contracts.records import RECORDS_FILE, encode_record, parse_records
from fcl.model.groups.fast import STATE_FILE
from fcl.model.groups.hope import HopeAdapter
from fcl.runtime.manifest import read_manifest
from fcl.runtime.source_ledger import SourceLedger
from tests.contract.conformance import Harness, Subject
from tests.contract.test_adapter_conformance import TINY, tiny_dir  # noqa: F401
from tests.p0.runtime_doubles import done, events, metrics, world_config
from tests.p1.contract.test_clocks import refused
from tests.p1.groups.test_hope import PIECES, RULE, opened_hope  # noqa: F401

FIRST, SECOND, THIRD = PIECES[:3]
R1, R2, R3 = (root_id(piece["piece_id"], piece["text"]) for piece in (FIRST, SECOND, THIRD))
NEW_TEXT = "Mina left a green bowl under the table."
QUESTION = "Where did Mina leave the object?"

ADD_FIRST = ("experience_add", {"pieces": [FIRST]})
ADD_SECOND = ("experience_add", {"pieces": [SECOND]})
ADD_LAST_TWO = ("experience_add", {"pieces": [SECOND, THIRD]})
ADD_THREE = ("experience_add", {"pieces": [FIRST, SECOND, THIRD]})
NEXT_SECOND = ("experience_add", {"pieces": [SECOND], "reopen": True})
RETRACT_FIRST = ("source_retract", {"root_id": R1})
RETRACT_SECOND = ("source_retract", {"root_id": R2})
REOPEN_FIRST = ("source_retract", {"root_id": R1, "reopen": True})
REOPEN_SECOND = ("source_retract", {"root_id": R2, "reopen": True})
REPLACE_FIRST = ("source_replace", {"root_id": R1, "text": NEW_TEXT})
END = ("end_feed", {})
EMPTY = ("end_feed", {"reopen": True})
ASK = ("ask", {"item_id": "q1", "question": QUESTION, "mode": "gen"})
ASK_AGAIN = ("ask", {"item_id": "q2", "question": QUESTION, "mode": "gen"})
SAVE = ("save", {})
STOP = ("shutdown", {})
RESTORE = ("restore", {})


def _harness(model_dir, root, counts, *, suspend=False, rule=RULE):
    subject = Subject(lambda: HopeAdapter(rule), "hope-nosleep", str(model_dir), TINY, group="hope")
    config = world_config(
        *counts, model_dir=str(model_dir), on_shutdown="suspend" if suspend else "close"
    )
    return Harness(subject, root, config)


def _record_file(root):
    return root / "runs/r1" / RECORDS_FILE


def _record_bytes(path):
    return path.read_bytes() if path.exists() else b""


def _sealed_record_bytes(root, *, status="OK"):
    data = _record_file(root).read_bytes()
    end = done(root)
    assert end["status"] == status, end
    assert end["outputs"][RECORDS_FILE] == sha256(data).hexdigest()
    return data


def run_requests(model_dir, root, counts, requests, *, suspend=False):
    run = _harness(model_dir, root, counts, suspend=suspend)
    path = _record_file(root)
    previous = _record_bytes(path)
    records, replacement_roots, drain_sizes = [], [], []
    with run.session() as client:
        adapter = run.adapters[0]
        assert adapter.drain_records() == []
        assert _record_bytes(path) == previous
        for op, payload in requests:
            response = client.ok(op, payload)
            data = _record_bytes(path)
            assert data.startswith(previous), op
            appended = parse_records(data[len(previous):])
            records.extend(appended)
            drain_sizes.append(len(appended))
            assert adapter.drain_records() == [], op
            previous = data
            if op == "source_replace":
                replacement_roots.append(response["root_id"])
    if suspend:
        assert path.read_bytes() == previous
        assert not (path.parent / "DONE").exists()
        event = events(root)[-1]
        assert event["event"] == "suspend"
        assert event["model_records_sha256"] == sha256(previous).hexdigest()
    else:
        assert _sealed_record_bytes(root) == previous
    return {
        "pid": os.getpid(), "records": records, "replacement_roots": replacement_roots,
        "drain_sizes": drain_sizes,
    }


def resume_requests(model_dir, root, counts, requests):
    command = [
        sys.executable, "-m", "tests.p1.groups.test_hope_records", str(model_dir), str(root),
        json.dumps(counts), json.dumps(requests), str(torch.get_num_threads()),
    ]  # fmt: skip
    child = subprocess.run(command, capture_output=True, text=True, timeout=120)
    assert child.returncode == 0, child.stderr
    return json.loads(child.stdout)


def _check_rebuild_events(root, records, replacement_roots):
    rebuilds = [row for row in records if row["record_type"] == "rebuild"]
    assert [
        ("source_retract" if row["replacement_root_id"] is None else "source_replace", row["root_id"])
        for row in rebuilds
    ] == [(event["reason"], event["root_id"]) for event in events(root, "rebuild")]
    assert [
        row["replacement_root_id"] for row in rebuilds if row["replacement_root_id"] is not None
    ] == replacement_roots


def _record_clocks(records):
    return [(row["clocks"]["experience"], row["clocks"]["optimizer"]) for row in records]


def _without_wall(records):
    return [
        row | {"clocks": {k: v for k, v in row["clocks"].items() if k != "wall"}}
        for row in records
    ]


def _received_count(root):
    return SourceLedger(root / "state/r1", utc_now=lambda: datetime.now(UTC).isoformat()).received


SCENARIOS = [
    pytest.param((3,), (ADD_THREE, END, ASK, STOP), (),
                 "arm piece piece piece feed-end question", id="three-pieces"),
    pytest.param((3,), (ADD_THREE, RETRACT_SECOND, END, ASK, STOP), (),
                 "arm piece piece piece rebuild feed-end question", id="retract"),
    pytest.param((3,), (ADD_THREE, REPLACE_FIRST, END, ASK, STOP), (),
                 "arm piece piece piece rebuild feed-end question", id="replace"),
    pytest.param((1,), (ADD_FIRST, RETRACT_FIRST, END, ASK, STOP), (),
                 "arm piece rebuild feed-end question", id="last-root-retracted"),
    pytest.param((3,), (ADD_THREE, END, ASK, REOPEN_SECOND, END, ASK_AGAIN, STOP), (),
                 "arm piece piece piece feed-end question rebuild feed-end question",
                 id="retract-after-task"),
    pytest.param((3,), (ADD_THREE, END, SAVE, STOP), (RESTORE, END, ASK, STOP),
                 "arm piece piece piece feed-end question", id="resume-ended"),
    pytest.param((3,), (ADD_FIRST, STOP), (RESTORE, ADD_LAST_TWO, END, ASK, STOP),
                 "arm piece piece piece feed-end question", id="resume-mid-feed"),
    pytest.param((3,), (ADD_THREE, RETRACT_SECOND, STOP), (RESTORE, END, ASK, STOP),
                 "arm piece piece piece rebuild feed-end question", id="resume-after-retract"),
    pytest.param((1, 1), (ADD_FIRST, END, ASK, EMPTY, ASK_AGAIN, STOP), (),
                 "arm piece feed-end question feed-end question", id="empty-tier"),
    pytest.param((1, 2), (ADD_FIRST, END, ASK, STOP),
                 (RESTORE, END, NEXT_SECOND, END, ASK_AGAIN, STOP),
                 "arm piece feed-end question piece feed-end question", id="resume-next-tier"),
    pytest.param((1, 1), (ADD_FIRST, END, ASK, STOP), (RESTORE, END, EMPTY, ASK_AGAIN, STOP),
                 "arm piece feed-end question feed-end question", id="resume-empty-tier"),
    pytest.param((3,), (ADD_THREE, END, STOP), (RESTORE, RETRACT_SECOND, END, ASK, STOP),
                 "arm piece piece piece feed-end rebuild feed-end question", id="resume-then-retract"),
    pytest.param((1,), (ADD_FIRST, END, REOPEN_FIRST, STOP), (RESTORE, END, ASK, STOP),
                 "arm piece feed-end rebuild feed-end question", id="resume-after-empty-rebuild"),
]  # fmt: skip


@pytest.mark.parametrize(("counts", "before", "after", "kinds"), SCENARIOS)
def test_runtime_records_follow_metrics_and_events(
    tiny_dir, tmp_path, opened_hope, counts, before, after, kinds  # noqa: F811
):
    first = run_requests(tiny_dir, tmp_path, counts, before, suspend=bool(after))
    records, replacement_roots = first["records"], first["replacement_roots"]
    run_dir = tmp_path / "runs/r1"
    if after:
        assert events(tmp_path)[-1]["event"] == "suspend"
        assert not (run_dir / "DONE").exists()
        second = resume_requests(tiny_dir, tmp_path, counts, after)
        assert events(tmp_path, "start")[0]["pid"] == first["pid"]
        assert events(tmp_path, "resume")[0]["pid"] == second["pid"] != first["pid"]
        old_clocks = {row["clocks"]["wall"]["clock_id"] for row in records}
        new_clocks = {row["clocks"]["wall"]["clock_id"] for row in second["records"]}
        assert len(old_clocks) == len(new_clocks) == 1 and old_clocks.isdisjoint(new_clocks)
        records += second["records"]
        replacement_roots += second["replacement_roots"]
    assert done(tmp_path)["status"] == "OK"
    assert [row["seq"] for row in records] == list(range(1, len(records) + 1))
    assert [row["record_type"] for row in records] == kinds.split()
    assert hash_obj(records[0]["manifest"]) == read_manifest(run_dir)["execution"]["arm_manifest_sha256"]
    data = (run_dir / RECORDS_FILE).read_bytes()
    assert data == b"".join(map(encode_record, records))
    parsed = parse_records(data)
    assert parsed == records
    check_records(parsed)
    check_against_ledger(parsed, metrics(tmp_path))
    _check_rebuild_events(tmp_path, parsed, replacement_roots)
    assert list(tmp_path.rglob(RECORDS_FILE)) == [run_dir / RECORDS_FILE]
    for text in (FIRST["text"], SECOND["text"], THIRD["text"], NEW_TEXT, QUESTION):
        assert text.encode() not in data


def test_resuming_a_feed_preserves_all_record_fields_except_wall(tiny_dir, tmp_path, opened_hope):
    split, continuous = tmp_path / "split", tmp_path / "continuous"
    first = run_requests(tiny_dir, split, (3,), (ADD_FIRST, STOP), suspend=True)
    second = resume_requests(tiny_dir, split, (3,), (RESTORE, ADD_LAST_TWO, END, ASK, STOP))
    whole = run_requests(tiny_dir, continuous, (3,), (ADD_THREE, END, ASK, STOP))
    assert _without_wall(first["records"] + second["records"]) == _without_wall(whole["records"])


def test_only_the_events_distinguish_an_empty_final_rebuild(tiny_dir, tmp_path, opened_hope):
    records = run_requests(tiny_dir, tmp_path, (1,), (ADD_FIRST, END, ASK, STOP))["records"]
    original = records[2]
    assert original["record_type"] == "feed-end"
    records[2] = {
        "record_type": "rebuild", "seq": original["seq"], "clocks": original["clocks"],
        "root_id": R1, "replacement_root_id": None, "writes": [], "tflop": 0,
    }  # fmt: skip
    check_records(records)
    check_against_ledger(records, metrics(tmp_path))
    with pytest.raises(AssertionError):
        _check_rebuild_events(tmp_path, records, [])


def test_write_steps_costs_and_clocks_are_independently_counted(tiny_dir, tmp_path, opened_hope):
    requests = (ADD_THREE, RETRACT_SECOND, REPLACE_FIRST, END, ASK, STOP)
    result = run_requests(tiny_dir, tmp_path, (3,), requests)
    records = result["records"]
    assert result["drain_sizes"] == [4, 1, 1, 1, 1, 0]
    assert _record_clocks(records) == [(0, 0), (1, 3), (2, 6), (3, 9),
                                      (3, 15), (4, 21), (4, 21), (4, 21)]  # fmt: skip
    replacement = root_id(FIRST["piece_id"], NEW_TEXT)
    assert result["replacement_roots"] == [replacement]
    assert [row["writes"][0]["source_root_ids"] for row in records[1:6]] == [
        [R1], [R1, R2], [R1, R2, R3], [R1, R3], [replacement, R3],
    ]
    assert _received_count(tmp_path) == 3
    _check_rebuild_events(tmp_path, records, [replacement])

    inside, shares = [], []
    for row in metrics(tmp_path):
        if row["segment"] != "feed":
            continue
        if row["row_type"] == "state":
            shares.append(inside)
            inside = []
        else:
            inside.append(row)
    assert len(shares) == 6
    for record, share in zip(records[1:6], shares[:5], strict=True):
        calls = [row for row in share if row["row_type"] == "call"]
        writes = [row for row in share if row["row_type"] == "write"]
        [written] = record["writes"]
        assert written["steps"] == sum(row["steps"] for row in writes)
        assert written["steps"] == sum(row["n_backward"] for row in calls)
        assert written["item_id"] is written["version"] is None and written["kept"] is True
        if record["record_type"] == "piece":
            [call] = calls
            assert record["tflop"] == call["tflop_est"]
            recorded_token_count = record["clocks"]["token"]["index"]
            assert call["tokens_in_logical"] == call["n_forward"] * recorded_token_count
            assert recorded_token_count >= 2
        else:
            assert math.isclose(record["tflop"], sum(row["tflop_est"] for row in calls), rel_tol=1e-9)
    for record, (_, updates) in zip(records, _record_clocks(records), strict=True):
        clocks = record["clocks"]
        assert clocks["token"]["sequence_id"] == f"write-{updates}"
        assert clocks["recursion"] == clocks["sleep"] == 0
    assert records[-3]["clocks"]["token"] == records[-2]["clocks"]["token"]
    assert records[-2]["clocks"]["token"] == records[-1]["clocks"]["token"]


def test_reappearing_roots_change_live_order_but_not_experience(tiny_dir, tmp_path, opened_hope):
    replacement = root_id(FIRST["piece_id"], NEW_TEXT)
    restore_text = ("source_replace", {"root_id": replacement, "text": FIRST["text"]})
    requests = (ADD_FIRST, ADD_SECOND, RETRACT_FIRST, ADD_FIRST, REPLACE_FIRST, restore_text,
                END, ASK, STOP)  # fmt: skip
    result = run_requests(tiny_dir, tmp_path, (2,), requests)
    records = result["records"]
    assert _record_clocks(records)[1:7] == [(1, 3), (2, 6), (2, 9), (2, 12), (3, 18), (3, 24)]
    assert [row["writes"][0]["source_root_ids"] for row in records[3:7]] == [
        [R2], [R2, R1], [R2, replacement], [R2, R1],
    ]
    assert _received_count(tmp_path) == 2
    assert result["replacement_roots"] == [replacement, R1]
    _check_rebuild_events(tmp_path, records, result["replacement_roots"])
    check_against_ledger(records, metrics(tmp_path))
    assert done(tmp_path)["status"] == "OK"


def test_saving_as_first_work_persists_the_arm_seq(tiny_dir, tmp_path, opened_hope):
    run = _harness(tiny_dir, tmp_path, (1,))
    path = _record_file(tmp_path)
    with run.session() as client:
        adapter = run.adapters[0]
        assert adapter.drain_records() == []
        assert not path.exists()
        client.ok(*SAVE)
        saved = path.read_bytes()
        [arm] = parse_records(saved)
        assert arm["record_type"] == "arm" and arm["root_ids"] == [] and arm["seq"] == 1
        assert arm["manifest"] == adapter.arm_manifest()
        [snapshot] = (tmp_path / "state").rglob(STATE_FILE)
        assert parse_json(snapshot.read_bytes())["seq"] == 1
        assert adapter.drain_records() == []
        for op, payload in (ADD_FIRST, END, ASK, STOP):
            client.ok(op, payload)
            assert adapter.drain_records() == [], op
    data = _sealed_record_bytes(tmp_path)
    assert data.startswith(saved)
    assert [(row["seq"], row["record_type"]) for row in parse_records(data[len(saved):])] == [
        (2, "piece"), (3, "feed-end"), (4, "question"),
    ]


def test_divergence_does_not_record_a_piece(tiny_dir, tmp_path, opened_hope):
    run = _harness(tiny_dir, tmp_path, (1,), rule=replace(RULE, eta=10**39))
    path = _record_file(tmp_path)
    with run.session() as client:
        adapter = run.adapters[0]
        assert not path.exists()
        assert client.refused(*ADD_FIRST) == INTERNAL
        data = path.read_bytes()
        [arm] = parse_records(data)
        assert arm["record_type"] == "arm" and arm["seq"] == 1
        assert adapter.drain_records() == []
        client.ok(*STOP)
    assert _sealed_record_bytes(tmp_path, status="INVALID") == data
    assert any(row["row_type"] == "write" for row in metrics(tmp_path))


def test_failed_rebuild_does_not_record_partial_work(tiny_dir, tmp_path, opened_hope):
    run = _harness(tiny_dir, tmp_path, (3,))
    path = _record_file(tmp_path)
    with run.session() as client:
        client.ok(*ADD_THREE)
        adapter = run.adapters[0]
        original = adapter._state
        data = path.read_bytes()
        assert [row["record_type"] for row in parse_records(data)] == [
            "arm", "piece", "piece", "piece",
        ]
        assert adapter.drain_records() == []
        assert len(adapter._backend.encode("x", template=False)) == 1
        assert client.refused("source_replace", {"root_id": R2, "text": "x"}) == BAD_REQUEST
        assert adapter._state is original
        assert path.read_bytes() == data
        assert adapter.drain_records() == []
        client.ok(*STOP)
    assert _sealed_record_bytes(tmp_path, status="INVALID") == data
    rows = [row for row in metrics(tmp_path) if row["segment"] == "feed"]
    assert [row["row_type"] for row in rows[-4:]] == ["state", "call", "write", "segment"]
    assert rows[-3]["n_backward"] == rows[-2]["steps"] == 3
    assert events(tmp_path, "rebuild") == []


def test_an_empty_rebuild_preserves_the_read_clock_and_advances_seq(tiny_dir, tmp_path, opened_hope):
    run = _harness(tiny_dir, tmp_path, (1,))
    path = _record_file(tmp_path)
    with run.session() as client:
        adapter = run.adapters[0]
        client.ok(*ADD_FIRST)
        client.ok(*END)
        before = adapter._state
        previous = path.read_bytes()
        assert [row["record_type"] for row in parse_records(previous)] == ["arm", "piece", "feed-end"]
        assert adapter.drain_records() == []
        client.ok(*REOPEN_FIRST)
        rebuilt = path.read_bytes()
        assert rebuilt.startswith(previous)
        [rebuild] = parse_records(rebuilt[len(previous):])
        assert adapter.drain_records() == []
        assert rebuild["record_type"] == "rebuild"
        assert rebuild["tflop"] == 0 and rebuild["writes"] == []
        after = adapter._state
        assert after.branch is None and after.live == () and after.fed is False
        assert after.read == before.read and after.updates == before.updates
        assert after.seq == before.seq + 1 == rebuild["seq"]
        for op, payload in (END, ASK, STOP):
            client.ok(op, payload)
            assert adapter.drain_records() == [], op
    data = _sealed_record_bytes(tmp_path)
    assert data.startswith(rebuilt)
    assert [row["record_type"] for row in parse_records(data[len(rebuilt):])] == ["feed-end", "question"]


def test_a_failed_question_does_not_leave_a_record_gap(tiny_dir, tmp_path, opened_hope):
    run = _harness(tiny_dir, tmp_path, (1,))
    path = _record_file(tmp_path)
    with run.session() as client:
        adapter = run.adapters[0]
        client.ok(*ADD_FIRST)
        client.ok(*END)
        data = path.read_bytes()
        previous = parse_records(data)
        assert [row["record_type"] for row in previous] == ["arm", "piece", "feed-end"]
        assert adapter.drain_records() == []
        question = Question.from_record({"item_id": "unused", "question": QUESTION}, "gen")
        with refused(BAD_REQUEST, "readout mode"):
            adapter.ask(question, "unknown")
        assert adapter.drain_records() == []
        assert path.read_bytes() == data
        client.ok(*ASK)
        answered = path.read_bytes()
        assert answered.startswith(data)
        [success] = parse_records(answered[len(data):])
        assert adapter.drain_records() == []
        assert success["record_type"] == "question" and success["item_id"] == "q1"
        assert success["seq"] == previous[-1]["seq"] + 1
        assert success["candidates"] == success["loads"] == []
        assert success["reply"] is success["confidence"] is None and success["loops"] == 0
        client.ok(*STOP)
    assert _sealed_record_bytes(tmp_path) == answered


def _assert_recovered_records(root, records, expected_types):
    assert done(root)["status"] == "OK"
    assert [row["seq"] for row in records] == list(range(1, len(records) + 1))
    assert [row["record_type"] for row in records] == expected_types.split()
    run_dir = root / "runs/r1"
    assert hash_obj(records[0]["manifest"]) == read_manifest(run_dir)["execution"][
        "arm_manifest_sha256"
    ]
    data = (run_dir / RECORDS_FILE).read_bytes()
    assert data == b"".join(map(encode_record, records))
    parsed = parse_records(data)
    assert parsed == records
    check_records(parsed)
    check_against_ledger(parsed, metrics(root))
    _check_rebuild_events(root, parsed, [])


def _assert_resumed_in_another_process(root, first, second):
    assert first["pid"] != second["pid"]
    assert events(root, "start")[0]["pid"] == first["pid"]
    assert events(root, "resume")[0]["pid"] == second["pid"]


def test_repeated_restore_of_ended_snapshot_reannounces_no_feed_end(
    tiny_dir, tmp_path, opened_hope
):
    first = run_requests(
        tiny_dir, tmp_path, (1,), (ADD_FIRST, END, SAVE, STOP), suspend=True
    )
    second = resume_requests(
        tiny_dir, tmp_path, (1,), (RESTORE, RESTORE, END, ASK, STOP)
    )

    assert first["drain_sizes"] == [2, 1, 0, 0]
    assert second["drain_sizes"] == [0, 0, 0, 1, 0]
    _assert_resumed_in_another_process(tmp_path, first, second)
    restores = events(tmp_path, "restore")
    assert len(restores) == 2
    for field in ("snapshot", "bundle_sha256", "state_digest"):
        assert restores[0][field] == restores[1][field]

    _assert_recovered_records(
        tmp_path, first["records"] + second["records"], "arm piece feed-end question"
    )


def test_repeated_restore_then_actual_empty_tier_end_records_once(
    tiny_dir, tmp_path, opened_hope
):
    first = run_requests(
        tiny_dir, tmp_path, (1, 1), (ADD_FIRST, END, ASK, SAVE, STOP), suspend=True
    )
    second = resume_requests(
        tiny_dir, tmp_path, (1, 1), (RESTORE, RESTORE, END, EMPTY, ASK_AGAIN, STOP)
    )

    assert first["drain_sizes"] == [2, 1, 1, 0, 0]
    assert second["drain_sizes"] == [0, 0, 0, 1, 1, 0]
    _assert_resumed_in_another_process(tmp_path, first, second)
    restores = events(tmp_path, "restore")
    assert len(restores) == 2
    for field in ("snapshot", "bundle_sha256", "state_digest"):
        assert restores[0][field] == restores[1][field]

    _assert_recovered_records(
        tmp_path,
        first["records"] + second["records"],
        "arm piece feed-end question feed-end question",
    )


def test_restoring_an_unfinished_snapshot_rearms_the_next_feed_end(
    tiny_dir, tmp_path, opened_hope
):
    save_unfinished = ("save", {"snapshot": "unfinished"})
    save_ended = ("save", {"snapshot": "ended"})
    restore_unfinished = ("restore", {"snapshot": "unfinished"})
    first = run_requests(
        tiny_dir, tmp_path, (1,),
        (ADD_FIRST, save_unfinished, END, save_ended, STOP), suspend=True,
    )
    second = resume_requests(
        tiny_dir, tmp_path, (1,), (RESTORE, restore_unfinished, END, ASK, STOP)
    )

    assert first["drain_sizes"] == [2, 0, 1, 0, 0]
    assert second["drain_sizes"] == [0, 0, 1, 1, 0]
    _assert_resumed_in_another_process(tmp_path, first, second)
    restores = events(tmp_path, "restore")
    assert [row["snapshot"] for row in restores] == ["ended", "unfinished"]
    assert restores[0]["bundle_sha256"] != restores[1]["bundle_sha256"]

    _assert_recovered_records(
        tmp_path,
        first["records"] + second["records"],
        "arm piece feed-end feed-end question",
    )


if __name__ == "__main__":
    model_dir, root, counts, requests, threads = sys.argv[1:]
    torch.set_num_threads(int(threads))
    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(registry.ARMS["hope"], "hope-nosleep", None)
        report = run_requests(Path(model_dir), Path(root), json.loads(counts), json.loads(requests))
    print(json.dumps(report))

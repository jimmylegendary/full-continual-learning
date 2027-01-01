"""군이 내는 줄과 그 줄을 적는 세션의 보호 규칙."""

from __future__ import annotations

import json
from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from types import MappingProxyType

import pytest

from fcl.contracts.canon import json_bytes
from fcl.contracts.errors import BAD_REQUEST, INTERNAL, LEDGER_MISMATCH, STATE_MUTATED, ContractError
from tests.p0 import runtime_doubles as doubles
from tests.p0.test_runtime_resume import contents

RECORDS = "model_records.jsonl"
OPEN = {"kind": "arm", "name": "기록"}
QUESTION = {**doubles.question("i1"), "mode": "gen"}


class RecordingGroup(doubles.ProbeAdapterDouble):
    fail_ask = False
    fail_restore = False
    fail_drain = False
    bad_row = None
    bad_row_kind = "question"
    mutate_on = None
    metering_in_drain = None

    def _record(self, kind, **fields):
        self.pending.append({"kind": kind, **fields})
        if kind == self.bad_row_kind and self.bad_row is not None:
            self.pending.extend([self.bad_row, {"kind": "after the bad row"}])

    def open_session(self, spec, backend, meter):
        super().open_session(spec, backend, meter)
        self.pending = [MappingProxyType(OPEN)]

    def drain_records(self):
        assert (Path(self.spec.run_dir) / "manifest.json").is_file()
        ready, self.pending = self.pending, []
        if self.fail_drain and any(row["kind"] == "question" for row in ready):
            raise RuntimeError("the group could not drain")
        if self.mutate_on and any(row["kind"] == self.mutate_on for row in ready):
            doubles.note(self)
        if self.metering_in_drain and any(row["kind"] == "question" for row in ready):
            try:
                with self.meter.tagged(depth=3):
                    self.backend.generate("inside the drain", max_new_tokens=1)
            except ContractError as error:
                self.metering_in_drain.append(error.code)
        return ready

    def feed_piece(self, piece):
        self._record("piece", id=piece.piece_id)
        return super().feed_piece(piece)

    def sleep(self):
        self._record("sleep")
        return super().sleep()

    def end_feed(self):
        self._record("feed-end")
        return super().end_feed()

    def ask(self, question, mode):
        self._record("question", id=question.item_id)
        if self.fail_ask:
            raise ContractError(BAD_REQUEST, "the question failed first")
        return super().ask(question, mode)

    def fork_probe(self, questions, mode):
        self._record("probe")
        return super().fork_probe(questions, mode)

    def diff(self):
        self._record("diff")
        return super().diff()

    def store(self, action, item_id=None):
        self._record("store", action=action)
        return super().store(action, item_id)

    def save(self, directory):
        self._record("save")
        super().save(directory)

    def restore(self, directory):
        self._record("restore")
        if self.fail_restore:
            raise ContractError(BAD_REQUEST, "the group did not restore")
        return super().restore(directory)

    def retract_source(self, root_id, remaining):
        self._record("retract")
        return super().retract_source(root_id, remaining)

    def replace_source(self, root_id, replacement, remaining):
        self._record("replace")
        return super().replace_source(root_id, replacement, remaining)


class NumberedGroup(doubles.AdapterDouble):
    record_asks = True

    def open_session(self, spec, backend, meter):
        super().open_session(spec, backend, meter)
        self.number = 0
        self.pending = []

    def _note(self, kind):
        self.number += 1
        self.pending.append({"kind": kind, "seq": self.number})

    def ask(self, question, mode):
        if self.record_asks:
            self._note("ask")
        return super().ask(question, mode)

    def save(self, directory):
        super().save(directory)
        self._note("save")
        (directory / "record-position").write_text(str(self.number), encoding="utf-8")

    def restore(self, directory):
        self.number = int((directory / "record-position").read_text(encoding="utf-8"))
        return super().restore(directory)

    def drain_records(self):
        rows, self.pending = self.pending, []
        return rows


def record_bytes(*rows):
    return b"".join(json_bytes(row) + b"\n" for row in rows)


def records_path(root):
    return root / "runs/r1" / RECORDS


class TagsAtOpen(doubles.AdapterDouble):
    refused_codes = None

    def open_session(self, spec, backend, meter):
        super().open_session(spec, backend, meter)
        for action in (meter.check_op, self._tag):
            try:
                action()
            except ContractError as error:
                self.refused_codes.append(error.code)
            else:
                pytest.fail("accepted metering while opening")

    def _tag(self):
        with self.meter.tagged(depth=3):
            pytest.fail("accepted a tag while opening")


class LeakingGroup(doubles.AdapterDouble):
    def ask(self, question, mode):
        self.tag = self.meter.tagged(case="accommodate")
        self.tag.__enter__()
        return super().ask(question, mode)


class InvalidTag(doubles.AdapterDouble):
    tags = None
    seen = None

    def ask(self, question, mode):
        writer = self.meter._recorder
        try:
            with self.meter.tagged(case="accommodate"):
                before = writer.context
                try:
                    with self.meter.tagged(**self.tags):
                        return super().ask(question, mode)
                finally:
                    self.seen.append((writer.context is before, self.meter.open_tags))
        finally:
            self.seen.append((writer.context.ext, self.meter.open_tags))


@pytest.mark.parametrize("tags", [
    {"self": 1}, {"load_ms": 1j}, {"load_ms": Decimal("NaN")},
    {"load_ms": float("nan")}, {"depth": -1},
])
def test_an_invalid_tag_in_an_ask_writes_no_call(tmp_path, monkeypatch, tags):
    seen = []
    monkeypatch.setattr(InvalidTag, "tags", tags)
    monkeypatch.setattr(InvalidTag, "seen", seen)
    with doubles.running(adapter=InvalidTag) as client:
        client.ok("session_start", doubles.start_payload(tmp_path, seeds={"world_seed": None}))
        client.ok("end_feed")
        assert client.refused("ask", QUESTION) == BAD_REQUEST
        client.ok("shutdown")

    assert seen == [(True, 1), (None, 0)]
    assert not any(row["row_type"] == "call" for row in doubles.metrics(tmp_path))
    assert (tmp_path / "runs/r1/outputs/calls.jsonl").read_bytes() == b""


def test_a_tag_left_open_ends_the_session(tmp_path, monkeypatch):
    refused = []
    monkeypatch.setattr(TagsAtOpen, "refused_codes", refused)
    seeds = {"world_seed": None}
    with doubles.running(adapter=TagsAtOpen) as client:
        start = doubles.start_payload(tmp_path / "open", seeds=seeds)
        assert client.refused("session_start", start) == INTERNAL
        assert refused == [BAD_REQUEST, BAD_REQUEST]

    with doubles.running(adapter=LeakingGroup) as client:
        client.ok("session_start", doubles.start_payload(tmp_path, seeds=seeds))
        client.ok("end_feed")
        response = client.send("ask", QUESTION)
        assert response.error and response.error.code == INTERNAL
        assert "ask" in response.error.message and "tag" in response.error.message
        assert client.refused("ask", {**QUESTION, "item_id": "i2"}) == INTERNAL
        client.ok("status")
        client.ok("shutdown")
    assert any("ask" in reason and "tag" in reason for reason in doubles.invalid(tmp_path))


@pytest.mark.parametrize("fail_ask", [False, True])
def test_the_records_of_the_group_are_written_in_order(tmp_path, monkeypatch, fail_ask):
    monkeypatch.setattr(RecordingGroup, "fail_ask", fail_ask)
    path = records_path(tmp_path)
    initial = record_bytes(OPEN)
    fed = initial + record_bytes({"kind": "piece", "id": "p1"}, {"kind": "piece", "id": "p2"})
    slept = fed + record_bytes({"kind": "sleep"})
    ended = slept + record_bytes({"kind": "feed-end"})
    asked = ended + record_bytes({"kind": "question", "id": "i1"})
    with doubles.running(config=doubles.world_config(2), adapter=RecordingGroup) as client:
        client.ok("session_start", doubles.start_payload(tmp_path))
        assert path.is_file() and path.read_bytes() == initial
        client.feed(1, 2)
        assert path.read_bytes() == fed
        client.ok("sleep")
        assert path.read_bytes() == slept
        client.ok("end_feed")
        assert path.read_bytes() == ended
        if fail_ask:
            assert client.refused("ask", QUESTION) == BAD_REQUEST
        else:
            client.ok("ask", QUESTION)
        assert path.read_bytes() == asked
        client.ok("shutdown")
    assert path.read_bytes() == asked
    assert doubles.done(tmp_path)["outputs"][RECORDS] == sha256(asked).hexdigest()
    if not fail_ask:
        doubles.ended_ok(tmp_path)


@pytest.mark.parametrize("bad_row", [[], "text", {"x": float("nan")}, {"x": b"bytes"}, None])
@pytest.mark.parametrize("fail_ask", [False, True])
def test_a_record_that_is_not_an_object_ends_the_run(tmp_path, monkeypatch, bad_row, fail_ask):
    monkeypatch.setattr(RecordingGroup, "bad_row", bad_row)
    monkeypatch.setattr(RecordingGroup, "fail_drain", bad_row is None)
    monkeypatch.setattr(RecordingGroup, "fail_ask", fail_ask)
    with doubles.running(config=doubles.world_config(1), adapter=RecordingGroup) as client:
        client.ok("session_start", doubles.start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        response = client.send("ask", QUESTION)
        assert response.error and response.error.code == (BAD_REQUEST if fail_ask else INTERNAL)
        if fail_ask:
            assert response.error.message == "the question failed first"
        assert client.refused("ask", {**QUESTION, "item_id": "i2"}) == INTERNAL
        client.ok("shutdown")
    prefix = record_bytes(OPEN, {"kind": "piece", "id": "p1"}, {"kind": "feed-end"})
    if bad_row is not None:
        prefix += record_bytes({"kind": "question", "id": "i1"})
    assert records_path(tmp_path).read_bytes() == prefix
    assert any("drain_records" in reason for reason in doubles.invalid(tmp_path))


@pytest.mark.parametrize("method", ["feed_piece", "ask"])
@pytest.mark.parametrize(
    "bad_row",
    [
        pytest.param({1: 2}, id="top-level-key"),
        pytest.param({"nested": {1: 2}}, id="nested-key"),
        pytest.param({"nested": [({1: 2},)]}, id="key-in-list-and-tuple"),
        pytest.param(None, id="cycle"),
    ],
)
def test_a_malformed_mapping_keeps_the_records_already_written(
    tmp_path, monkeypatch, method, bad_row
):
    if bad_row is None:
        bad_row = {}
        bad_row["nested"] = [bad_row]
    expected = record_bytes(OPEN, {"kind": "piece", "id": "p1"}, {"kind": "piece", "id": "p2"})
    with doubles.running(config=doubles.world_config(2), adapter=RecordingGroup) as client:
        client.ok("session_start", doubles.start_payload(tmp_path))
        client.feed(1)
        if method == "feed_piece":
            kind, op, payload = "piece", "experience_add", {"pieces": [doubles.piece(2)]}
        else:
            client.feed(2)
            client.ok("end_feed")
            kind, op, payload = "question", "ask", QUESTION
            expected += record_bytes({"kind": "feed-end"}, {"kind": "question", "id": "i1"})
        monkeypatch.setattr(RecordingGroup, "bad_row_kind", kind)
        monkeypatch.setattr(RecordingGroup, "bad_row", bad_row)
        response = client.send(op, payload)
        client.ok("shutdown")

    assert response.error and response.error.code == INTERNAL
    assert records_path(tmp_path).read_bytes() == expected
    assert any(f"drain_records after {method}" in reason for reason in doubles.invalid(tmp_path))


@pytest.mark.parametrize(("kind", "op", "payload"), [
    ("question", "ask", QUESTION),
    ("probe", "fork_probe", {"questions": [doubles.question("i1")], "mode": "gen"}),
    ("store", "store", {"action": "ls"}),
    ("diff", "diff", {}),
    ("save", "save", {}),
])  # fmt: skip
def test_the_drained_records_precede_the_read_only_digest_check(
    tmp_path, monkeypatch, kind, op, payload
):
    monkeypatch.setattr(RecordingGroup, "mutate_on", kind)
    with doubles.running(config=doubles.world_config(1), adapter=RecordingGroup) as client:
        client.ok("session_start", doubles.start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        assert client.refused(op, payload) == STATE_MUTATED
        assert doubles.lines(records_path(tmp_path))[-1]["kind"] == kind
        client.ok("shutdown")
    assert any("STATE_MUTATED" in reason for reason in doubles.invalid(tmp_path))


def test_drain_records_cannot_meter_even_when_a_task_is_open(tmp_path, monkeypatch):
    metering = [None]
    monkeypatch.setattr(RecordingGroup, "metering_in_drain", metering)
    with doubles.running(config=doubles.world_config(1), adapter=RecordingGroup) as client:
        client.ok("session_start", doubles.start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        assert client.refused("ask", QUESTION) == INTERNAL
        assert metering == [None, BAD_REQUEST]
        assert len(doubles.calls(doubles.metrics(tmp_path))) == 1
        client.ok("shutdown")
    assert doubles.done(tmp_path)["status"] == "INVALID"


class OpeningWithAFile(doubles.AdapterDouble):
    def open_session(self, spec, backend, meter):
        super().open_session(spec, backend, meter)
        folder = Path(spec.run_dir)
        folder.mkdir(parents=True)
        (folder / RECORDS).write_bytes(b"already here")


class OpeningWithABadRecord(RecordingGroup):
    def open_session(self, spec, backend, meter):
        super().open_session(spec, backend, meter)
        self.pending.append("not an object")


@pytest.mark.parametrize("case", [
    "changed-at-close", "added-at-close", "resume", "changed-at-resume",
    "removed-at-resume", "added-at-resume", "no-records", "already-there", "failed-start",
])  # fmt: skip
def test_the_records_are_protected_like_the_other_files(tmp_path, case):
    path = records_path(tmp_path)
    close = doubles.world_config(1)
    suspend = replace(close, on_shutdown="suspend")
    empty = case in {"added-at-close", "added-at-resume", "no-records"}
    adapter = doubles.AdapterDouble if empty else RecordingGroup
    if case in {"already-there", "failed-start"}:
        adapter, code = (
            (OpeningWithAFile, BAD_REQUEST) if case == "already-there"
            else (OpeningWithABadRecord, INTERNAL)
        )
        with doubles.running(config=close, adapter=adapter) as client:
            assert client.refused("session_start", doubles.start_payload(tmp_path)) == code
        found = contents(path.parent)
        assert found == ({RECORDS: b"already here"} if case == "already-there" else {})
        return

    config = close if case.endswith("-at-close") else suspend
    with doubles.running(config=config, adapter=adapter) as client:
        client.ok("session_start", doubles.start_payload(tmp_path))
        client.feed(1)
        if case == "no-records":
            doubles.end_well(client, tmp_path, config, adapter=adapter)
            assert not path.exists() and RECORDS not in doubles.done(tmp_path)["outputs"]
            assert all("model_records_sha256" not in e for e in doubles.events(tmp_path, "suspend"))
            return
        if case == "changed-at-close":
            path.write_bytes(path.read_bytes().replace(b'"p1"', b'"x1"'))
        if case == "added-at-close":
            path.write_bytes(record_bytes(OPEN))
        client.ok("end_feed")
        client.ok("ask", QUESTION)
        client.ok("shutdown")
    if config is close:
        assert f"{RECORDS} is not the one this run wrote" in doubles.invalid(tmp_path)
        return

    last = doubles.events(tmp_path)[-1]
    assert last["event"] == "suspend"
    if empty:
        assert "model_records_sha256" not in last
        assert not path.exists()
    else:
        original = record_bytes(
            OPEN, {"kind": "piece", "id": "p1"}, {"kind": "feed-end"},
            {"kind": "question", "id": "i1"}, {"kind": "save"},
        )
        assert path.read_bytes() == original
        assert last["model_records_sha256"] == sha256(original).hexdigest()
    if case == "resume":
        with doubles.running(config=close, adapter=adapter) as client:
            doubles.go_on_and_close(client, tmp_path)
        assert path.read_bytes() == original + record_bytes(
            OPEN, {"kind": "restore"}, {"kind": "feed-end"}, {"kind": "question", "id": "i2"},
        )
        return

    if case == "changed-at-resume":
        path.write_bytes(original.replace(b'"p1"', b'"x1"'))
    elif case == "removed-at-resume":
        path.unlink()
    else:
        path.write_bytes(record_bytes(OPEN))
    before = contents(path.parent)
    with doubles.running(config=close, adapter=adapter) as client:
        assert client.refused("session_start", doubles.start_payload(tmp_path)) == LEDGER_MISMATCH
    assert contents(path.parent) == before and "DONE" not in before


def test_records_of_an_unsuccessful_restore_are_not_released(tmp_path, monkeypatch):
    suspended = doubles.world_config(1, on_shutdown="suspend")
    with doubles.running(config=suspended, adapter=RecordingGroup) as client:
        client.ok("session_start", doubles.start_payload(tmp_path))
        client.feed(1)
        client.ok("shutdown")
    before = contents(records_path(tmp_path).parent)
    close = replace(suspended, on_shutdown="close")
    monkeypatch.setattr(RecordingGroup, "fail_restore", True)
    with doubles.running(config=close, adapter=RecordingGroup) as client:
        client.ok("session_start", doubles.start_payload(tmp_path))
        assert contents(records_path(tmp_path).parent) == before
        assert client.refused("restore") == BAD_REQUEST
        client.ok("shutdown")
    assert contents(records_path(tmp_path).parent) == before


def test_suspend_saves_again_after_an_ask_appends_group_records(tmp_path):
    config = doubles.world_config(1, on_shutdown="suspend")
    snapshot = tmp_path / "state/r1/snapshots/named.json"
    with doubles.running(config=config, adapter=NumberedGroup) as client:
        client.ok("session_start", doubles.start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        saved = client.ok("save", {"snapshot": "named"})
        old_bundle = snapshot.read_bytes()
        client.ask("i1")
        previous = records_path(tmp_path).read_bytes()
        client.ok("shutdown")
    original = [{"kind": "save", "seq": 1}, {"kind": "ask", "seq": 2}]
    assert previous == record_bytes(*original)
    last = doubles.events(tmp_path)[-1]
    assert last["event"] == "suspend" and last["snapshot"].startswith("auto-")
    assert [event["snapshot"] for event in doubles.events(tmp_path, "save")] == ["named", last["snapshot"]]
    assert snapshot.read_bytes() == old_bundle and sha256(old_bundle).hexdigest() == saved["bundle_sha256"]
    latest = snapshot.with_name(last["snapshot"] + ".json").read_bytes()
    assert json.loads(latest).keys() == json.loads(old_bundle).keys()
    assert last["state_digest"] == saved["state_digest"]
    assert sha256(latest).hexdigest() == last["bundle_sha256"]
    original.append({"kind": "save", "seq": 3})
    assert records_path(tmp_path).read_bytes() == record_bytes(*original)
    assert last["model_records_sha256"] == sha256(record_bytes(*original)).hexdigest()

    close = replace(config, on_shutdown="close")
    with doubles.running(config=close, adapter=NumberedGroup) as client:
        doubles.go_on_and_close(client, tmp_path)
    assert doubles.lines(records_path(tmp_path)) == [*original, {"kind": "ask", "seq": 4}]


def test_records_drained_by_save_are_covered_and_resume_keeps_the_position(tmp_path, monkeypatch):
    monkeypatch.setattr(NumberedGroup, "record_asks", False)
    config = doubles.world_config(1, on_shutdown="suspend")
    with doubles.running(config=config, adapter=NumberedGroup) as client:
        client.ok("session_start", doubles.start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ok("save", {"snapshot": "named"})
        client.ask("i1")
        client.ok("shutdown")
    with doubles.running(config=config, adapter=NumberedGroup) as client:
        client.ok("session_start", doubles.start_payload(tmp_path))
        client.ok("restore")
        client.ok("shutdown")
    assert doubles.lines(records_path(tmp_path)) == [{"kind": "save", "seq": 1}]
    assert [event["snapshot"] for event in doubles.events(tmp_path, "save")] == ["named"]
    assert [event["snapshot"] for event in doubles.events(tmp_path, "suspend")] == ["named", "named"]


@pytest.mark.parametrize("arm", ["base", "ctx-full"])
def test_an_arm_without_model_records_reuses_its_legacy_bundle(tmp_path, arm):
    config = doubles.world_config(1, on_shutdown="suspend")
    payload = doubles.start_payload(tmp_path, arm=arm)
    with doubles.running(config=config) as client:
        client.ok("session_start", payload)
        client.feed(1)
        client.ok("end_feed")
        client.ok("save", {"snapshot": "named"})
        client.ask("i1")
        client.ok("shutdown")
    assert doubles.events(tmp_path, "suspend")[-1]["snapshot"] == "named"
    assert not records_path(tmp_path).exists()
    with doubles.running(config=replace(config, on_shutdown="close")) as client:
        client.ok("session_start", payload)
        client.ok("restore")
        client.ok("end_feed")
        client.ask("i2")
        client.ok("shutdown")
    doubles.ended_ok(tmp_path)

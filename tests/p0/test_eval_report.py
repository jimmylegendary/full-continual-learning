"""`fcl-eval report`와 문구 검사(docs/18 §5.1·§5.2, docs/09 §3).

등급 1과 2의 결과 레코드는 시험이 계약의 함수로 손수 쓴다. 채점 명령은 NOT RUN과 0만 낸다.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from fcl.bench.eval import integrity, main, report, score, wording
from fcl.cli.commands import _open_costs
from fcl.contracts import canon, files, ledger, scoring
from fcl.contracts.errors import BUDGET_EXCEEDED, LEDGER_MISMATCH, ContractError, FormatError
from fcl.runtime.recorder import COMPACT_RECORD
from tests.contract import test_ledger as rows_by_hand
from tests.p0 import runtime_doubles as doubles
from tests.p0.test_cli_journey import places_in, watch_opens
from tests.p0.test_eval_carried import CARRIED, write_lines
from tests.p0.test_eval_score import (
    END_MARKS,
    GIT,
    GOLD,
    append,
    at_each_failure,
    copy_run,
    edit_json,
    edit_lines,
    f1,
    good,
    good_base,
    made,
    nothing_made,
    play,
    promoted_comparison_run,
    relist,
    rows_of,
    save,
    scored,
    to_report,
    worlds,
)

__all__ = ["f1", "good", "good_base", "worlds"]  # 함께 쓰는 fixture

REHEARSAL = "무작위 초기화 모델, 근거 아님"
UNEXPLAINED = "두 렌더링은 규칙 진술 여부도 함께 다르므로 차이의 원인을 구분할 수 없다"
BUNDLED = "렌더링과 규칙 진술의 묶음 효과"


def reported(tmp_path, *runs, code=0):
    out = tmp_path / "report"
    argv = [word for run in runs for word in ("--run-dir", str(run))]
    assert main.main(["report", *argv, "--out-dir", str(out)]) == code
    if code:
        assert not out.exists()
        return None
    record = json.loads((out / "report.json").read_bytes())
    return {run["run_id"]: run for run in record["runs"]}, (out / "report.md").read_text()


@pytest.mark.parametrize("restored", [False, True], ids=["direct", "after-restore"])
def test_compact_report_independently_retokenizes_a_sealed_summary(tmp_path, f1, monkeypatch, restored):
    from dataclasses import replace

    from fcl.contracts import registry
    from tests.p0.test_arm_ctx_compact import compact_opener, write_compact_tokenizer
    from tests.p0.test_eval_score import Harness

    monkeypatch.setitem(registry.ARMS["transformer"], "ctx-compact", None)
    tokenizer = write_compact_tokenizer(tmp_path)
    harness = Harness(tmp_path, f1, arm="ctx-compact", tiers=["in"], origin="random-init")
    harness.arguments["config"] = replace(harness.arguments["config"], model_dir=str(tmp_path))
    harness.arguments["open_backend"] = compact_opener("mixed")

    def feed_and_restore(client, tier):
        harness.feed(client, tier)
        client.ok("save", {"snapshot": "fed"})
        client.ok("restore", {"snapshot": "fed", "reopen": True})
        client.ok("end_feed")

    run = harness.play(feed=feed_and_restore if restored else None)
    _, meta = scored(run, f1)
    assert meta["ledger_checks"]["made_texts"] is True
    options = {"oracle_dir": f1 / "oracle", "tokenizer": tokenizer}
    record = report.describe_run(run, **options)
    assert record["compact_activity"]["after_retry_compliance"] == {"numerator": 1, "denominator": 1}
    assert record["compact_activity"]["raw_calls"] == 2

    path = run / "outputs/derived.jsonl"
    journal = doubles.lines(path)
    entry = next(
        entry for entry in journal if entry["kind"] == COMPACT_RECORD
        and any(attempt["outcome"] == "accepted" for attempt in entry["attempts"])
    )
    original_digest = canon.sha256_hex(canon.json_bytes(entry))
    accepted, = [attempt for entry in journal if entry["kind"] == "compact"
                 for attempt in entry["attempts"] if attempt["outcome"] == "accepted"]
    accepted["trimmed_tokens"] += 1
    path.write_bytes(b"".join(canon.json_bytes(entry) + b"\n" for entry in journal))
    events_path = run / "events.jsonl"
    events = doubles.lines(events_path)
    marker = next(
        event for event in events
        if event["event"] == "compact-end-feed" and event["derived_sha256"] == original_digest
    )
    marker["derived_sha256"] = canon.sha256_hex(canon.json_bytes(entry))
    events_path.write_bytes(b"".join(canon.json_bytes(event) + b"\n" for event in events))
    relist(run)
    scored(run, f1)
    with pytest.raises(FormatError, match="output tokens differ after trimming and retokenization"):
        report.describe_run(run, **options)


def _compact_failure_run(root, f1, *, scenario, served_w, budget=None, fail_at="end_feed"):
    from dataclasses import replace

    from tests.p0.test_arm_ctx_compact import compact_opener, write_compact_tokenizer
    from tests.p0.test_eval_score import Harness

    model_dir = root / "model"
    model_dir.mkdir(parents=True)
    tokenizer = write_compact_tokenizer(model_dir)
    harness = Harness(
        root / "run", f1, arm="ctx-compact", tiers=["in"], served_w=served_w,
        origin="random-init", budget=budget,
    )
    harness.arguments["config"] = replace(harness.arguments["config"], model_dir=str(model_dir))
    harness.arguments["open_backend"] = compact_opener(scenario)
    with doubles.running(**harness.arguments) as client:
        client.ok("session_start", harness.payload)
        tier = "in"
        pieces = harness.stream[: harness.cuts[tier]["pieces"]]
        records = [{
            "kind": harness.rendering,
            "text": piece.text,
            "session": piece.session,
            "seq": piece.seq,
            "piece_id": piece.piece_id,
        } for piece in pieces]
        if records:
            fed = client.send("experience_add", {"pieces": records})
            if fail_at == "feed_piece":
                failed = fed
            else:
                assert fed.error is None
                failed = client.send("end_feed")
        else:
            failed = client.send("end_feed")
        assert failed.error is not None
        client.ok("shutdown")
    harness.write_carried()
    return harness.run, tokenizer


def _rebind_compact_operation_marker(run, original_digest, entry):
    events_path = run / "events.jsonl"
    events = doubles.lines(events_path)
    event_name = "compact-end-feed" if entry["method"] == "end_feed" else "compact-operation"
    index = next(
        index for index, event in enumerate(events)
        if event["event"] == event_name and event["derived_sha256"] == original_digest
    )
    marker = {**events[index], "derived_sha256": canon.sha256_hex(canon.json_bytes(entry))}
    events[index] = marker
    events_path.write_bytes(b"".join(canon.json_bytes(event) + b"\n" for event in events))


def _as_legacy_v1_compact_operation(run, original_entry, *, failure_detail=None):
    path = run / "outputs/derived.jsonl"
    journal = doubles.lines(path)
    entry = next(row for row in journal if row == original_entry)
    old_digest = canon.sha256_hex(canon.json_bytes(entry))
    entry["version"] = 1
    new_digest = canon.sha256_hex(canon.json_bytes(entry))
    path.write_bytes(b"".join(canon.json_bytes(row) + b"\n" for row in journal))

    events_path = run / "events.jsonl"
    events = doubles.lines(events_path)
    if entry["method"] == "end_feed":
        index = next(
            index for index, event in enumerate(events)
            if event["event"] == "compact-end-feed" and event["derived_sha256"] == old_digest
        )
        marker = events[index]
        events[index] = {
            "at": marker["at"], "event": marker["event"], "tier": marker["tier"],
            "derived_sha256": new_digest, "count": marker["count"],
        }
    else:
        events = [
            event for event in events
            if not (
                event["event"] == "compact-operation"
                and event.get("derived_sha256") == old_digest
            )
        ]
    if failure_detail is not None:
        index = next(
            index for index, event in enumerate(events)
            if event.get("event") == "group-failed"
            and event.get("tier") == entry["tier"]
            and event.get("error_code") == entry["error"]
            and integrity._compact_failure_reason(event) is not None
            and integrity._compact_failure_reason(event)[0] == entry["method"]
        )
        prefix, separator, _ = events[index]["reason"].partition(": ")
        assert separator
        events[index]["reason"] = f"{prefix}: {failure_detail}"
    if entry["error"] == BUDGET_EXCEEDED:
        for event in events:
            if event["event"] == "budget-exceeded":
                event.pop("tier", None)
                event.pop("segment", None)
                event.pop("count", None)
    events_path.write_bytes(b"".join(canon.json_bytes(event) + b"\n" for event in events))


@pytest.mark.parametrize(("scenario", "served_w", "budget", "field"), [
    ("mixed", 512, None, "input_limit"),
    ("twice", 8192, None, "failed_twice"),
    ("blank", 8192, None, "blank_outputs"),
    ("normal", 8192, {"tokens_out": 0}, "budget_interrupted"),
], ids=["input-limit", "failed-twice", "blank-output", "budget-cut"])
def test_compact_report_retains_independently_recorded_failure_counts(
    tmp_path, f1, monkeypatch, scenario, served_w, budget, field,
):
    from fcl.contracts import registry

    monkeypatch.setitem(registry.ARMS["transformer"], "ctx-compact", None)
    run, tokenizer = _compact_failure_run(
        tmp_path / field, f1, scenario=scenario, served_w=served_w, budget=budget,
    )
    scored(run, f1, code=3)
    record = report.describe_run(run, oracle_dir=f1 / "oracle", tokenizer=tokenizer)
    assert record["compact_activity"][field] == 1
    if field == "budget_interrupted":
        assert record["compact_activity"]["raw_calls"] == 1
        assert doubles.lines(run / "outputs/calls.jsonl")[0].get("text")


def test_compact_report_rejects_a_deleted_input_limit_operation(tmp_path, f1, monkeypatch):
    from fcl.contracts import registry

    monkeypatch.setitem(registry.ARMS["transformer"], "ctx-compact", None)
    run, tokenizer = _compact_failure_run(
        tmp_path / "missing", f1, scenario="normal", served_w=512,
    )
    scored(run, f1, code=3)
    before = report.describe_run(run, oracle_dir=f1 / "oracle", tokenizer=tokenizer)
    assert before["compact_activity"]["input_limit"] == 1

    path = run / "outputs/derived.jsonl"
    journal = doubles.lines(path)
    missing = next(
        index for index, entry in enumerate(journal)
        if entry["kind"] == COMPACT_RECORD
        and any(attempt["outcome"] == "input_limit" for attempt in entry["attempts"])
    )
    del journal[missing]
    path.write_bytes(b"".join(canon.json_bytes(entry) + b"\n" for entry in journal))
    relist(run)
    _, meta = scored(run, f1, code=3)
    assert meta["ledger_checks"]["made_texts"] is False

    with pytest.raises(FormatError, match="compact"):
        report.describe_run(run, oracle_dir=f1 / "oracle", tokenizer=tokenizer)


def test_compact_report_rejects_completed_raw_output_relabelled_interrupted(
    tmp_path, f1, monkeypatch,
):
    from fcl.contracts import registry

    monkeypatch.setitem(registry.ARMS["transformer"], "ctx-compact", None)
    run, tokenizer = _compact_failure_run(
        tmp_path / "interrupted", f1, scenario="twice", served_w=8192,
    )
    scored(run, f1, code=3)
    before = report.describe_run(run, oracle_dir=f1 / "oracle", tokenizer=tokenizer)
    assert before["compact_activity"]["failed_twice"] == 1
    assert before["compact_activity"]["raw_calls"] == 2
    raw = doubles.lines(run / "outputs/calls.jsonl")
    assert len(raw) == 2 and all(isinstance(row.get("text"), str) for row in raw)

    path = run / "outputs/derived.jsonl"
    journal = doubles.lines(path)
    entry = next(
        entry for entry in journal if entry["kind"] == COMPACT_RECORD
        and any(
            attempt["retry_index"] == 1 and attempt["outcome"] == "over_limit"
            for attempt in entry["attempts"]
        )
    )
    original_digest = canon.sha256_hex(canon.json_bytes(entry))
    attempt = next(
        attempt for attempt in entry["attempts"]
        if attempt["retry_index"] == 1 and attempt["outcome"] == "over_limit"
    )
    attempt["outcome"] = "interrupted"
    del attempt["raw_tokens"]
    del attempt["trimmed_tokens"]
    path.write_bytes(b"".join(canon.json_bytes(entry) + b"\n" for entry in journal))
    events_path = run / "events.jsonl"
    events = doubles.lines(events_path)
    marker = next(
        event for event in events
        if event["event"] == "compact-end-feed" and event["derived_sha256"] == original_digest
    )
    marker["derived_sha256"] = canon.sha256_hex(canon.json_bytes(entry))
    events_path.write_bytes(b"".join(canon.json_bytes(event) + b"\n" for event in events))
    relist(run)
    _, meta = scored(run, f1, code=3)
    assert meta["ledger_checks"]["made_texts"] is False

    with pytest.raises(FormatError, match="compact"):
        report.describe_run(run, oracle_dir=f1 / "oracle", tokenizer=tokenizer)


def test_compact_report_rejects_feed_piece_overflow_relabelled_interrupted(
    tmp_path, f1, monkeypatch,
):
    from fcl.bench.arms import ctx_compact
    from fcl.contracts import registry

    monkeypatch.setitem(registry.ARMS["transformer"], "ctx-compact", None)
    monkeypatch.setattr(ctx_compact, "CHUNK_TOKENS", 16)
    run, tokenizer = _compact_failure_run(
        tmp_path / "feed-piece", f1, scenario="twice", served_w=8192, fail_at="feed_piece",
    )
    scored(run, f1, code=3)
    before = report.describe_run(run, oracle_dir=f1 / "oracle", tokenizer=tokenizer)
    assert before["compact_activity"]["failed_twice"] == 1
    assert before["compact_activity"]["raw_calls"] == 2

    path = run / "outputs/derived.jsonl"
    journal = doubles.lines(path)
    entry = next(
        entry for entry in journal
        if entry["kind"] == COMPACT_RECORD and entry["method"] == "feed_piece"
        and any(
            attempt["retry_index"] == 1 and attempt["outcome"] == "over_limit"
            for attempt in entry["attempts"]
        )
    )
    original_digest = canon.sha256_hex(canon.json_bytes(entry))
    attempt = next(
        attempt for attempt in entry["attempts"]
        if attempt["retry_index"] == 1 and attempt["outcome"] == "over_limit"
    )
    attempt["outcome"] = "interrupted"
    del attempt["raw_tokens"]
    del attempt["trimmed_tokens"]
    path.write_bytes(b"".join(canon.json_bytes(entry) + b"\n" for entry in journal))
    _rebind_compact_operation_marker(run, original_digest, entry)
    relist(run)
    _, meta = scored(run, f1, code=3)
    assert meta["ledger_checks"]["made_texts"] is False

    with pytest.raises(FormatError, match="compact"):
        report.describe_run(run, oracle_dir=f1 / "oracle", tokenizer=tokenizer)


def _assert_compact_made_texts_rejected(run, f1, tokenizer):
    _, meta = scored(run, f1, code=3)
    assert meta["ledger_checks"]["made_texts"] is False
    options = {"oracle_dir": f1 / "oracle", "tokenizer": tokenizer}
    with pytest.raises(FormatError, match="compact"):
        report.describe_run(run, **options)
    with pytest.raises(FormatError, match="compact"):
        report.build([run], **options)


def _append_zero_raw_end_feed_after_budget(run, budget_entry):
    from fcl.contracts.errors import INTERNAL

    derived_path = run / "outputs/derived.jsonl"
    journal = doubles.lines(derived_path)
    budget_entry = next(row for row in journal if row == budget_entry)
    old_digest = canon.sha256_hex(canon.json_bytes(budget_entry))
    interrupted = dict(budget_entry)
    interrupted["error"] = INTERNAL
    interrupted["row_start"] = budget_entry["row_stop"]
    interrupted["row_stop"] = budget_entry["row_stop"]
    attempt = dict(budget_entry["attempts"][0])
    attempt["retry_index"] = 0
    attempt["outcome"] = "interrupted"
    for field in ("raw_tokens", "trimmed_tokens", "publication"):
        attempt.pop(field, None)
        interrupted.pop(field, None)
    interrupted["attempts"] = [attempt]
    journal.append(interrupted)
    derived_path.write_bytes(b"".join(canon.json_bytes(row) + b"\n" for row in journal))

    events_path = run / "events.jsonl"
    events = doubles.lines(events_path)
    original_marker_index = next(
        index for index, event in enumerate(events)
        if event.get("event") == "compact-end-feed"
        and event.get("derived_sha256") == old_digest
    )
    original_marker = events[original_marker_index]
    failure = {
        "at": original_marker["at"],
        "event": "group-failed",
        "tier": budget_entry["tier"],
        "error_code": INTERNAL,
        "reason": (
            "end_feed: interruption before raw recording"
            if interrupted["version"] == 1
            else "end_feed: compact generation was interrupted"
        ),
    }
    marker = dict(original_marker)
    marker["derived_sha256"] = canon.sha256_hex(canon.json_bytes(interrupted))
    marker["count"] = 0
    if interrupted["version"] == 2:
        marker["error_code"] = INTERNAL
    events[original_marker_index + 1:original_marker_index + 1] = [failure, marker]
    events_path.write_bytes(b"".join(canon.json_bytes(event) + b"\n" for event in events))


@pytest.mark.parametrize("version", [1, 2], ids=["v1", "v2"])
def test_compact_report_rejects_zero_raw_end_feed_after_budget_end_feed(
    tmp_path, f1, monkeypatch, version,
):
    from fcl.contracts import registry

    monkeypatch.setitem(registry.ARMS["transformer"], "ctx-compact", None)
    run, tokenizer = _compact_failure_run(
        tmp_path / f"budget-end-feed-v{version}", f1,
        scenario="mixed", served_w=8192, budget={"calls": 1}, fail_at="end_feed",
    )
    journal = doubles.lines(run / "outputs/derived.jsonl")
    budget_entry = next(
        row for row in journal
        if row.get("kind") == COMPACT_RECORD and row.get("method") == "end_feed"
        and row.get("error") == BUDGET_EXCEEDED
    )
    assert [attempt["outcome"] for attempt in budget_entry["attempts"]] == ["over_limit", "budget"]
    if version == 1:
        budget_entry = _legacy_prefix_through(run, budget_entry)

    tampered = copy_run(run, tmp_path / f"tampered-v{version}")
    tampered_entry = next(
        row for row in doubles.lines(tampered / "outputs/derived.jsonl")
        if row.get("kind") == COMPACT_RECORD and row.get("method") == "end_feed"
        and row.get("error") == BUDGET_EXCEEDED
    )

    options = {"oracle_dir": f1 / "oracle", "tokenizer": tokenizer}
    _, original_meta = scored(run, f1, code=3)
    assert original_meta["ledger_checks"]["made_texts"] is True
    expected_counts = (1, 1, 0, 2)
    described = report.describe_run(run, **options)
    activity = described["compact_activity"]
    assert (
        activity["bundles_attempted"], activity["budget_interrupted"],
        activity["other_interruptions"], activity["raw_calls"],
    ) == expected_counts
    built = report.build([run], **options)
    built_record = json.loads(built["report.json"])
    activity = built_record["compact_activity"]
    assert (
        activity["bundles_attempted"], activity["budget_interrupted"],
        activity["other_interruptions"], activity["raw_calls"],
    ) == expected_counts

    _append_zero_raw_end_feed_after_budget(tampered, tampered_entry)
    relist(tampered)
    _assert_compact_made_texts_rejected(tampered, f1, tokenizer)


@pytest.mark.parametrize(
    "reason",
    [
        "end_feed:     ",
        "ask (end_feed): interruption before raw recording",
    ],
    ids=["blank-detail", "wrong-method-prefix"],
)
def test_compact_report_rejects_unproducible_v1_end_feed_failure_reason(
    tmp_path, f1, monkeypatch, reason,
):
    run, tokenizer, entry = _legacy_pre_raw_failure_run(
        tmp_path, f1, monkeypatch, "end_feed", after_over_limit=True,
    )
    assert entry["version"] == 1 and entry["method"] == "end_feed"
    events_path = run / "events.jsonl"
    events = doubles.lines(events_path)
    failure = next(
        event for event in events
        if event.get("event") == "group-failed"
        and event.get("tier") == entry["tier"]
        and event.get("error_code") == entry["error"]
        and event.get("reason") == "end_feed: interruption before raw recording"
    )
    failure["reason"] = reason
    events_path.write_bytes(b"".join(canon.json_bytes(event) + b"\n" for event in events))
    relist(run)
    _assert_compact_made_texts_rejected(run, f1, tokenizer)


def test_compact_report_rejects_duplicate_feed_reopen_before_v1_end_feed_failure(
    tmp_path, f1, monkeypatch,
):
    run, tokenizer, entry = _legacy_pre_raw_failure_run(
        tmp_path, f1, monkeypatch, "end_feed", after_over_limit=True,
    )
    assert entry["version"] == 1 and entry["method"] == "end_feed"
    events_path = run / "events.jsonl"
    events = doubles.lines(events_path)
    failure_index = next(
        index for index, event in enumerate(events)
        if event.get("event") == "group-failed"
        and event.get("tier") == entry["tier"]
        and event.get("error_code") == entry["error"]
        and event.get("reason") == "end_feed: interruption before raw recording"
    )
    feed_open = next(
        event for event in events[:failure_index]
        if event.get("event") == "segment-open" and event.get("segment") == "feed"
        and event.get("tier") == entry["tier"]
    )
    feed_close = next(
        event for event in events[failure_index + 1:]
        if event.get("event") == "segment-close" and event.get("segment") == "feed"
        and event.get("tier") == entry["tier"]
    )
    events[failure_index:failure_index] = [dict(feed_close), dict(feed_open)]
    events_path.write_bytes(b"".join(canon.json_bytes(event) + b"\n" for event in events))
    relist(run)
    _assert_compact_made_texts_rejected(run, f1, tokenizer)


def _budget_compact_failure(tmp_path, f1, monkeypatch, method):
    from fcl.bench.arms import ctx_compact
    from fcl.contracts import registry

    monkeypatch.setitem(registry.ARMS["transformer"], "ctx-compact", None)
    if method == "feed_piece":
        monkeypatch.setattr(ctx_compact, "CHUNK_TOKENS", 16)
    return _compact_failure_run(
        tmp_path / method, f1, scenario="normal", served_w=8192,
        budget={"tokens_out": 0}, fail_at=method,
    )


def test_compact_report_accepts_an_interruption_before_raw_recording(tmp_path, f1, monkeypatch):
    from fcl.contracts import registry
    from fcl.contracts.errors import INTERNAL
    from tests.p0.test_arm_ctx_compact import RetriedCompactBackend

    generate = RetriedCompactBackend.generate

    def interrupted(self, prompt, *, max_new_tokens, retry_index=0):
        if prompt.startswith("Write one"):
            raise ContractError(INTERNAL, "interruption before raw recording")
        return generate(self, prompt, max_new_tokens=max_new_tokens, retry_index=retry_index)

    monkeypatch.setitem(registry.ARMS["transformer"], "ctx-compact", None)
    monkeypatch.setattr(RetriedCompactBackend, "generate", interrupted)
    run, tokenizer = _compact_failure_run(
        tmp_path / "interrupted-before-raw", f1, scenario="normal", served_w=8192,
    )
    _, meta = scored(run, f1, code=3)
    assert meta["ledger_checks"]["made_texts"] is True
    record = report.describe_run(run, oracle_dir=f1 / "oracle", tokenizer=tokenizer)
    assert record["compact_activity"]["other_interruptions"] == 1
    assert record["compact_activity"]["raw_calls"] == 0


def test_compact_report_accepts_v1_markerless_feed_piece_budget_with_step_event(
    tmp_path, f1, monkeypatch,
):
    from fcl.bench.arms import ctx_compact
    from fcl.contracts import registry

    monkeypatch.setitem(registry.ARMS["transformer"], "ctx-compact", None)
    monkeypatch.setattr(ctx_compact, "CHUNK_TOKENS", 16)
    run, tokenizer = _compact_failure_run(
        tmp_path / "legacy-feed-piece-budget", f1, scenario="normal", served_w=8192,
        budget={"tokens_out": 0}, fail_at="feed_piece",
    )
    journal = doubles.lines(run / "outputs/derived.jsonl")
    entry = next(
        row for row in journal if row["kind"] == COMPACT_RECORD
        and row["method"] == "feed_piece" and row["error"] == BUDGET_EXCEEDED
    )
    assert len(entry["attempts"]) == 1 and entry["attempts"][0]["outcome"] == "budget"
    _as_legacy_v1_compact_operation(run, entry)
    budget_events = [
        event for event in doubles.lines(run / "events.jsonl")
        if event["event"] == "budget-exceeded"
    ]
    assert len(budget_events) == 1 and set(budget_events[0]) == {"at", "event", "reason"}
    relist(run)
    _, meta = scored(run, f1, code=3)
    assert meta["ledger_checks"]["made_texts"] is True

    record = report.describe_run(run, oracle_dir=f1 / "oracle", tokenizer=tokenizer)
    assert record["compact_activity"]["bundles_attempted"] == 1
    assert record["compact_activity"]["budget_interrupted"] == 1
    assert record["compact_activity"]["raw_calls"] == 1
    raw = doubles.lines(run / "outputs/calls.jsonl")
    assert len(raw) == 1 and isinstance(raw[0].get("text"), str)


def test_compact_report_rejects_v1_markerless_feed_piece_budget_before_feed_open(
    tmp_path, f1, monkeypatch,
):
    from fcl.bench.arms import ctx_compact
    from fcl.contracts import registry

    monkeypatch.setitem(registry.ARMS["transformer"], "ctx-compact", None)
    monkeypatch.setattr(ctx_compact, "CHUNK_TOKENS", 16)
    run, tokenizer = _compact_failure_run(
        tmp_path / "legacy-feed-piece-budget-no-event", f1, scenario="normal", served_w=8192,
        budget={"tokens_out": 0}, fail_at="feed_piece",
    )
    entry = next(
        row for row in doubles.lines(run / "outputs/derived.jsonl")
        if row["kind"] == COMPACT_RECORD and row["method"] == "feed_piece"
        and row["error"] == BUDGET_EXCEEDED
    )
    _as_legacy_v1_compact_operation(run, entry)
    events_path = run / "events.jsonl"
    events = doubles.lines(events_path)
    budget_event = next(event for event in events if event["event"] == "budget-exceeded")
    feed_open = next(
        event for event in events
        if event.get("event") == "segment-open" and event.get("segment") == "feed"
        and event.get("tier") == entry["tier"]
    )
    assert set(budget_event) == {"at", "event", "reason"}
    budget_position, open_position = events.index(budget_event), events.index(feed_open)
    assert open_position < budget_position
    events.pop(budget_position)
    events.insert(open_position, budget_event)
    events_path.write_bytes(b"".join(canon.json_bytes(event) + b"\n" for event in events))
    relist(run)
    _, meta = scored(run, f1, code=3)
    assert meta["ledger_checks"]["made_texts"] is False
    with pytest.raises(FormatError, match="legacy compact budget stop has no distinct step budget event"):
        report.describe_run(run, oracle_dir=f1 / "oracle", tokenizer=tokenizer)


def test_compact_report_rejects_v1_feed_piece_budget_event_before_prior_end_feed(
    tmp_path, f1, monkeypatch,
):
    from dataclasses import replace

    from fcl.bench.arms import ctx_compact
    from fcl.contracts import registry
    from tests.p0.test_arm_ctx_compact import compact_opener, write_compact_tokenizer
    from tests.p0.test_eval_score import Harness

    monkeypatch.setitem(registry.ARMS["transformer"], "ctx-compact", None)
    monkeypatch.setattr(ctx_compact, "CHUNK_TOKENS", 16)
    cuts = files.read_cuts(f1 / files.CUTS_FILE)["doc"]
    tiers = [tier for tier, cell in cuts.items() if cell["item_ids"]][:2]
    assert len(tiers) == 2
    model_dir = tmp_path / "model"
    model_dir.mkdir()
    tokenizer = write_compact_tokenizer(model_dir)

    def make_harness(root, budget=None):
        harness = Harness(
            root, f1, arm="ctx-compact", tiers=tiers, origin="random-init", budget=budget,
        )
        harness.arguments["config"] = replace(
            harness.arguments["config"], model_dir=str(model_dir),
        )
        harness.arguments["open_backend"] = compact_opener("normal")
        return harness

    baseline = make_harness(tmp_path / "baseline")
    with doubles.running(**baseline.arguments) as client:
        client.ok("session_start", baseline.payload)
        baseline.feed(client, tiers[0])
        baseline.feed(client, tiers[1])
        client.ok("shutdown")
    baseline.write_carried()
    baseline_run = baseline.run
    rows = doubles.lines(baseline_run / "metrics.jsonl")
    row_tiers = {
        (row["clock_id"], row["segment_seq"]): row["tier"]
        for row in rows if row["row_type"] == "segment"
    }
    first_tier_calls = sum(
        1 for row in rows
        if row["row_type"] == "call"
        and row_tiers[row["clock_id"], row["segment_seq"]] == tiers[0]
    )
    later_feed_calls = [
        row for row in rows if row["row_type"] == "call" and row["segment"] == "feed"
        and row_tiers[row["clock_id"], row["segment_seq"]] == tiers[1]
    ]
    assert later_feed_calls

    harness = make_harness(tmp_path / "budget", {"calls": first_tier_calls})
    with doubles.running(**harness.arguments) as client:
        client.ok("session_start", harness.payload)
        harness.feed(client, tiers[0])
        start = harness.cuts[tiers[0]]["pieces"]
        pieces = harness.stream[start : harness.cuts[tiers[1]]["pieces"]]
        records = [{
            "kind": harness.rendering, "text": piece.text, "session": piece.session,
            "seq": piece.seq, "piece_id": piece.piece_id,
        } for piece in pieces]
        failed = client.send("experience_add", {"pieces": records, "reopen": True})
        assert failed.error is not None and failed.error.code == BUDGET_EXCEEDED
        client.ok("shutdown")
    harness.write_carried()

    run = harness.run
    journal = doubles.lines(run / "outputs/derived.jsonl")
    operations = [row for row in journal if row["kind"] == COMPACT_RECORD]
    entry = next(
        row for row in operations
        if row["method"] == "feed_piece" and row["tier"] == tiers[1]
        and row["error"] == BUDGET_EXCEEDED
    )
    for previous in operations[: operations.index(entry) + 1]:
        _as_legacy_v1_compact_operation(run, previous)
    events_path = run / "events.jsonl"
    events = doubles.lines(events_path)
    budget_event = next(event for event in events if event["event"] == "budget-exceeded")
    assert set(budget_event) == {"at", "event", "reason"}
    previous_end_feed = next(
        event for event in events
        if event["event"] == "compact-end-feed" and event["tier"] == tiers[0]
    )
    budget_position, end_feed_position = events.index(budget_event), events.index(previous_end_feed)
    assert end_feed_position < budget_position
    events.pop(budget_position)
    events.insert(end_feed_position, budget_event)
    events_path.write_bytes(b"".join(canon.json_bytes(event) + b"\n" for event in events))
    relist(run)
    _, meta = scored(run, f1, code=3)
    assert meta["ledger_checks"]["made_texts"] is False
    with pytest.raises(FormatError, match="legacy compact budget stop has no distinct step budget event"):
        report.describe_run(run, oracle_dir=f1 / "oracle", tokenizer=tokenizer)


@pytest.mark.parametrize("method", ["end_feed", "feed_piece"], ids=["end-feed", "feed-piece"])
def test_compact_report_accepts_v1_pre_raw_interruption(tmp_path, f1, monkeypatch, method):
    from fcl.bench.arms import ctx_compact
    from fcl.contracts import registry
    from fcl.contracts.errors import INTERNAL
    from tests.p0.test_arm_ctx_compact import RetriedCompactBackend

    if method == "feed_piece":
        monkeypatch.setattr(ctx_compact, "CHUNK_TOKENS", 16)
    generate = RetriedCompactBackend.generate

    def interrupted(self, prompt, *, max_new_tokens, retry_index=0):
        if prompt.startswith("Write one"):
            raise ContractError(INTERNAL, "interruption before raw recording")
        return generate(self, prompt, max_new_tokens=max_new_tokens, retry_index=retry_index)

    monkeypatch.setitem(registry.ARMS["transformer"], "ctx-compact", None)
    monkeypatch.setattr(RetriedCompactBackend, "generate", interrupted)
    run, tokenizer = _compact_failure_run(
        tmp_path / f"legacy-{method}-pre-raw", f1, scenario="normal", served_w=8192,
        fail_at=method,
    )
    journal = doubles.lines(run / "outputs/derived.jsonl")
    entry = next(
        row for row in journal if row["kind"] == COMPACT_RECORD
        and row["method"] == method and row["error"] is not None
    )
    assert len(entry["attempts"]) == 1 and entry["attempts"][0]["outcome"] == "interrupted"
    operations = [row for row in journal if row["kind"] == COMPACT_RECORD]
    for previous in operations[: operations.index(entry) + 1]:
        _as_legacy_v1_compact_operation(
            run, previous,
            failure_detail="interruption before raw recording" if previous == entry else None,
        )
    failure = next(
        event for event in doubles.lines(run / "events.jsonl")
        if event.get("event") == "group-failed"
        and integrity._compact_failure_reason(event) is not None
        and integrity._compact_failure_reason(event)[0] == method
    )
    assert failure["reason"].partition(": ")[2] == "interruption before raw recording"
    relist(run)
    _, meta = scored(run, f1, code=3)
    assert meta["ledger_checks"]["made_texts"] is True

    record = report.describe_run(run, oracle_dir=f1 / "oracle", tokenizer=tokenizer)
    assert record["compact_activity"]["bundles_attempted"] == 1
    assert record["compact_activity"]["other_interruptions"] == 1
    assert record["compact_activity"]["raw_calls"] == 0
    assert doubles.lines(run / "outputs/calls.jsonl") == []


def _legacy_prefix_through(run, target, *, failure_detail=None, relist_after=True):
    journal = doubles.lines(run / "outputs/derived.jsonl")
    operations = [row for row in journal if row.get("kind") == COMPACT_RECORD]
    stop = operations.index(target)
    for entry in operations[: stop + 1]:
        detail = failure_detail if entry == target else None
        _as_legacy_v1_compact_operation(run, entry, failure_detail=detail)
    if relist_after:
        relist(run)
    return next(
        row for row in doubles.lines(run / "outputs/derived.jsonl")
        if row.get("kind") == COMPACT_RECORD and row.get("version") == 1
        and row.get("method") == target["method"] and row.get("error") == target["error"]
        and row.get("row_start") == target["row_start"] and row.get("row_stop") == target["row_stop"]
    )


def _rebind_suspended_legacy_prefix(run):
    events_path = run / "events.jsonl"
    lines = events_path.read_bytes().splitlines(keepends=True)
    assert lines
    suspended = json.loads(lines[-1])
    assert suspended["event"] == "suspend"
    suspended["events_sha256"] = canon.sha256_hex(b"".join(lines[:-1]))
    suspended["derived_sha256"] = canon.sha256_file(run / "outputs/derived.jsonl")
    lines[-1] = canon.json_bytes(suspended) + b"\n"
    events_path.write_bytes(b"".join(lines))


def _legacy_pre_raw_failure_run(
    tmp_path, f1, monkeypatch, method, *, after_over_limit=False, relist_after=True,
):
    from fcl.bench.arms import ctx_compact
    from fcl.contracts import registry
    from fcl.contracts.errors import INTERNAL
    from tests.p0.test_arm_ctx_compact import RetriedCompactBackend

    if method == "feed_piece":
        monkeypatch.setattr(ctx_compact, "CHUNK_TOKENS", 16)
    generate = RetriedCompactBackend.generate
    interrupted_retry = 1 if after_over_limit else 0

    def interrupted(self, prompt, *, max_new_tokens, retry_index=0):
        if prompt.startswith("Write one") and retry_index == interrupted_retry:
            raise ContractError(INTERNAL, "interruption before raw recording")
        return generate(self, prompt, max_new_tokens=max_new_tokens, retry_index=retry_index)

    monkeypatch.setitem(registry.ARMS["transformer"], "ctx-compact", None)
    monkeypatch.setattr(RetriedCompactBackend, "generate", interrupted)
    run, tokenizer = _compact_failure_run(
        tmp_path / f"{method}-{interrupted_retry}", f1,
        scenario="mixed" if after_over_limit else "normal", served_w=8192, fail_at=method,
    )
    journal = doubles.lines(run / "outputs/derived.jsonl")
    entry = next(
        row for row in journal if row["kind"] == COMPACT_RECORD
        and row["method"] == method and row["error"] == INTERNAL
    )
    outcomes = [attempt["outcome"] for attempt in entry["attempts"]]
    assert outcomes == (["over_limit", "interrupted"] if after_over_limit else ["interrupted"])
    entry = _legacy_prefix_through(
        run, entry,
        failure_detail="interruption before raw recording",
        relist_after=relist_after,
    )
    return run, tokenizer, entry


@pytest.mark.parametrize(
    ("chunk_tokens", "budget", "expected_range", "expected_outcomes", "expected_counts"),
    [
        (16, {"calls": 1}, (2, 4), ["over_limit", "budget"], (1, 1, 0, 2)),
        (1, {"calls": 2}, (2, 5), ["over_limit", "accepted", "budget"], (2, 1, 0, 3)),
    ],
    ids=["one-bundle", "two-bundles"],
)
def test_compact_report_accepts_v1_feed_piece_budget_after_over_limit(
    tmp_path, f1, monkeypatch, chunk_tokens, budget, expected_range, expected_outcomes, expected_counts,
):
    from fcl.bench.arms import ctx_compact
    from fcl.contracts import registry

    monkeypatch.setitem(registry.ARMS["transformer"], "ctx-compact", None)
    monkeypatch.setattr(ctx_compact, "CHUNK_TOKENS", chunk_tokens)
    run, tokenizer = _compact_failure_run(
        tmp_path / f"budget-{chunk_tokens}", f1, scenario="mixed", served_w=8192,
        budget=budget, fail_at="feed_piece",
    )
    journal = doubles.lines(run / "outputs/derived.jsonl")
    entry = next(
        row for row in journal if row["kind"] == COMPACT_RECORD
        and row["method"] == "feed_piece" and row["error"] == BUDGET_EXCEEDED
    )
    assert (entry["row_start"], entry["row_stop"]) == expected_range
    assert [attempt["outcome"] for attempt in entry["attempts"]] == expected_outcomes
    _legacy_prefix_through(run, entry)
    _, meta = scored(run, f1, code=3)
    assert meta["ledger_checks"]["made_texts"] is True

    record = report.describe_run(run, oracle_dir=f1 / "oracle", tokenizer=tokenizer)
    activity = record["compact_activity"]
    assert (
        activity["bundles_attempted"],
        activity["budget_interrupted"],
        activity["other_interruptions"],
        activity["raw_calls"],
    ) == expected_counts


@pytest.mark.parametrize(
    ("method", "expected_range"),
    [("feed_piece", (2, 3)), ("end_feed", (3, 4))],
    ids=["feed-piece", "end-feed"],
)
def test_compact_report_accepts_v1_pre_raw_interruption_after_over_limit(
    tmp_path, f1, monkeypatch, method, expected_range,
):
    run, tokenizer, entry = _legacy_pre_raw_failure_run(
        tmp_path, f1, monkeypatch, method, after_over_limit=True,
    )
    assert (entry["row_start"], entry["row_stop"]) == expected_range
    _, meta = scored(run, f1, code=3)
    assert meta["ledger_checks"]["made_texts"] is True

    record = report.describe_run(run, oracle_dir=f1 / "oracle", tokenizer=tokenizer)
    activity = record["compact_activity"]
    assert (
        activity["bundles_attempted"],
        activity["budget_interrupted"],
        activity["other_interruptions"],
        activity["raw_calls"],
    ) == (1, 0, 1, 1)


@pytest.mark.parametrize(
    ("method", "expected_range"),
    [("feed_piece", (2, 2)), ("end_feed", (3, 3))],
    ids=["feed-piece", "end-feed"],
)
def test_compact_report_rejects_duplicate_v1_zero_raw_interruption(
    tmp_path, f1, monkeypatch, method, expected_range,
):
    run, tokenizer, entry = _legacy_pre_raw_failure_run(
        tmp_path, f1, monkeypatch, method, relist_after=False,
    )
    assert (entry["row_start"], entry["row_stop"]) == expected_range
    path = run / "outputs/derived.jsonl"
    journal = doubles.lines(path)
    index = next(index for index, row in enumerate(journal) if row == entry)
    journal.insert(index + 1, dict(journal[index]))
    path.write_bytes(b"".join(canon.json_bytes(row) + b"\n" for row in journal))
    events_path = run / "events.jsonl"
    events = doubles.lines(events_path)
    failure_index = next(
        index for index, event in enumerate(events)
        if integrity._compact_failure_reason(event) is not None
        and integrity._compact_failure_reason(event)[0] == method
    )
    events.insert(failure_index + 1, dict(events[failure_index]))
    events_path.write_bytes(b"".join(canon.json_bytes(event) + b"\n" for event in events))
    relist(run)
    _assert_compact_made_texts_rejected(run, f1, tokenizer)


@pytest.mark.parametrize(
    ("method", "expected_range"),
    [("feed_piece", (2, 2)), ("end_feed", (3, 3))],
    ids=["feed-piece", "end-feed"],
)
def test_compact_report_rejects_v1_failure_before_feed_open(
    tmp_path, f1, monkeypatch, method, expected_range,
):
    run, tokenizer, entry = _legacy_pre_raw_failure_run(
        tmp_path, f1, monkeypatch, method, relist_after=False,
    )
    assert (entry["row_start"], entry["row_stop"]) == expected_range
    events_path = run / "events.jsonl"
    events = doubles.lines(events_path)
    failure_index = next(
        index for index, event in enumerate(events)
        if integrity._compact_failure_reason(event) is not None
        and integrity._compact_failure_reason(event)[0] == method
    )
    failure = events.pop(failure_index)
    feed_open_index = next(
        index for index, event in enumerate(events)
        if event.get("event") == "segment-open" and event.get("segment") == "feed"
    )
    assert feed_open_index < failure_index
    events.insert(feed_open_index, failure)
    events_path.write_bytes(b"".join(canon.json_bytes(event) + b"\n" for event in events))
    relist(run)
    _assert_compact_made_texts_rejected(run, f1, tokenizer)


def test_compact_report_accepts_a_v1_prefix_followed_by_v2_operations(tmp_path, f1, monkeypatch):
    from dataclasses import replace

    from fcl.bench.arms import ctx_compact
    from fcl.contracts import registry
    from tests.p0.test_arm_ctx_compact import compact_opener, write_compact_tokenizer
    from tests.p0.test_eval_score import Harness

    monkeypatch.setitem(registry.ARMS["transformer"], "ctx-compact", None)
    monkeypatch.setattr(ctx_compact, "CHUNK_TOKENS", 16)
    tokenizer = write_compact_tokenizer(tmp_path)
    cuts = files.read_cuts(f1 / files.CUTS_FILE)["doc"]
    tiers = [tier for tier, cell in cuts.items() if cell["item_ids"]][:2]
    assert len(tiers) == 2
    harness = Harness(
        tmp_path, f1, arm="ctx-compact", tiers=tiers, origin="random-init",
    )
    harness.arguments["config"] = replace(harness.arguments["config"], model_dir=str(tmp_path))
    harness.arguments["open_backend"] = compact_opener("mixed")
    paused = {
        **harness.arguments,
        "config": replace(harness.arguments["config"], on_shutdown="suspend"),
    }
    with doubles.running(**paused) as client:
        client.ok("session_start", harness.payload)
        harness.feed(client, tiers[0])
        for item_id in harness.asked_in(tiers[0]):
            harness.ask(client, item_id)
        client.ok("shutdown")
    run = harness.run
    assert not (run / "DONE").exists()

    suspended_operations = [
        row for row in doubles.lines(run / "outputs/derived.jsonl")
        if row.get("kind") == COMPACT_RECORD
    ]
    prefix_count = len(suspended_operations)
    assert prefix_count > 0
    for entry in suspended_operations:
        _as_legacy_v1_compact_operation(run, entry)
    _rebind_suspended_legacy_prefix(run)

    with doubles.running(**harness.arguments) as client:
        client.ok("session_start", harness.payload)
        client.ok("restore")
        client.ok("end_feed")
        harness.feed(client, tiers[1])
        for item_id in harness.asked_in(tiers[1]):
            harness.ask(client, item_id)
        client.ok("shutdown")
    harness.write_carried()
    relist(run)

    versions = [
        row["version"] for row in doubles.lines(run / "outputs/derived.jsonl")
        if row["kind"] == COMPACT_RECORD
    ]
    assert versions[:prefix_count] == [1] * prefix_count
    assert len(versions) > prefix_count and all(version == 2 for version in versions[prefix_count:])
    events = doubles.lines(run / "events.jsonl")
    restore_position = next(i for i, event in enumerate(events) if event.get("event") == "restore")
    resumed_feed_open = next(
        i for i, event in enumerate(events)
        if i > restore_position and event.get("event") == "segment-open"
        and event.get("segment") == "feed" and event.get("tier") == tiers[1]
    )
    resumed_restore_close = next(
        i for i, event in enumerate(events)
        if i > restore_position and event.get("event") == "compact-end-feed"
        and event.get("tier") == tiers[0] and event.get("count") == 0
    )
    resumed_end_feed = next(
        i for i, event in enumerate(events)
        if i > resumed_feed_open and event.get("event") == "compact-end-feed"
        and event.get("tier") == tiers[1]
    )
    assert restore_position < resumed_restore_close < resumed_feed_open < resumed_end_feed
    _, meta = scored(run, f1)
    assert meta["ledger_checks"]["made_texts"] is True
    record = report.describe_run(run, oracle_dir=f1 / "oracle", tokenizer=tokenizer)
    assert record["compact_activity"]["bundles_attempted"] == 15
    assert record["compact_activity"]["budget_interrupted"] == 0
    assert record["compact_activity"]["other_interruptions"] == 0
    assert record["compact_activity"]["raw_calls"] == 30


@pytest.mark.parametrize("method", ["end_feed", "feed_piece"], ids=["end-feed", "feed-piece"])
@pytest.mark.parametrize("version", [1, 2], ids=["v1", "v2"])
def test_compact_report_rejects_an_empty_range_duplicate_before_budget_failure(
    tmp_path, f1, monkeypatch, version, method,
):
    run, tokenizer = _budget_compact_failure(tmp_path, f1, monkeypatch, method)
    if version == 1:
        target = next(
            row for row in doubles.lines(run / "outputs/derived.jsonl")
            if row["kind"] == COMPACT_RECORD and row["method"] == method
            and row["error"] == BUDGET_EXCEEDED
        )
        _legacy_prefix_through(run, target)
    path = run / "outputs/derived.jsonl"
    journal = doubles.lines(path)
    index = next(
        index for index, entry in enumerate(journal)
        if entry["kind"] == COMPACT_RECORD and entry["method"] == method
        and entry["error"] == BUDGET_EXCEEDED
    )
    duplicate = dict(journal[index])
    duplicate["row_stop"] = duplicate["row_start"]
    journal.insert(index, duplicate)
    path.write_bytes(b"".join(canon.json_bytes(entry) + b"\n" for entry in journal))
    relist(run)
    _assert_compact_made_texts_rejected(run, f1, tokenizer)


@pytest.mark.parametrize("method", ["end_feed", "feed_piece"], ids=["end-feed", "feed-piece"])
@pytest.mark.parametrize("version", [1, 2], ids=["v1", "v2"])
def test_compact_report_rejects_budget_outcome_reclassified_as_interrupted(
    tmp_path, f1, monkeypatch, version, method,
):
    run, tokenizer = _budget_compact_failure(tmp_path, f1, monkeypatch, method)
    if version == 1:
        target = next(
            row for row in doubles.lines(run / "outputs/derived.jsonl")
            if row["kind"] == COMPACT_RECORD and row["method"] == method
            and row["error"] == BUDGET_EXCEEDED
        )
        _legacy_prefix_through(run, target)
    path = run / "outputs/derived.jsonl"
    journal = doubles.lines(path)
    entry = next(
        entry for entry in journal
        if entry["kind"] == COMPACT_RECORD and entry["method"] == method
        and entry["error"] == BUDGET_EXCEEDED
    )
    original_digest = canon.sha256_hex(canon.json_bytes(entry))
    attempt = next(attempt for attempt in entry["attempts"] if attempt["outcome"] == "budget")
    attempt["outcome"] = "interrupted"
    path.write_bytes(b"".join(canon.json_bytes(row) + b"\n" for row in journal))
    if version == 2 or method == "end_feed":
        _rebind_compact_operation_marker(run, original_digest, entry)
    relist(run)
    _assert_compact_made_texts_rejected(run, f1, tokenizer)


@pytest.mark.parametrize("method", ["end_feed", "feed_piece"], ids=["end-feed", "feed-piece"])
@pytest.mark.parametrize("version", [1, 2], ids=["v1", "v2"])
def test_compact_report_rejects_changed_group_failure_detail_after_two_over_limit_attempts(
    tmp_path, f1, monkeypatch, version, method,
):
    from fcl.bench.arms import ctx_compact
    from fcl.contracts import registry

    monkeypatch.setitem(registry.ARMS["transformer"], "ctx-compact", None)
    if method == "feed_piece":
        monkeypatch.setattr(ctx_compact, "CHUNK_TOKENS", 16)
    run, tokenizer = _compact_failure_run(
        tmp_path / method, f1, scenario="twice", served_w=8192, fail_at=method,
    )
    if version == 1:
        target = next(
            row for row in doubles.lines(run / "outputs/derived.jsonl")
            if row["kind"] == COMPACT_RECORD and row["method"] == method and row["error"] is not None
        )
        _legacy_prefix_through(run, target)
    events_path = run / "events.jsonl"
    events = doubles.lines(events_path)
    failure = next(
        event for event in events
        if event["event"] == "group-failed"
        and event.get("reason", "").partition(": ")[1]
        and (
            event["reason"].partition(": ")[0] == method
            or event["reason"].partition(": ")[0].endswith(f" ({method})")
        )
    )
    prefix, separator, detail = failure["reason"].partition(": ")
    assert separator and detail == "compact summary exceeded the token cap twice"
    failure["reason"] = f"{prefix}: generation interrupted"
    events_path.write_bytes(b"".join(canon.json_bytes(event) + b"\n" for event in events))
    relist(run)
    _assert_compact_made_texts_rejected(run, f1, tokenizer)


@pytest.mark.parametrize("comparison", ("question_text", "stream_order"))
def test_report_build_rejects_a_promoted_comparison_mismatch(tmp_path, f1, comparison):
    run = promoted_comparison_run(tmp_path, f1, comparison)
    with pytest.raises(ContractError) as rejected:
        report.build([run], oracle_dir=f1 / "oracle")
    assert rejected.value.code == LEDGER_MISMATCH


def table(text, title):
    """제목 아래 표의 행들. 칸의 글의 목록이다."""
    lines = text.split(f"## {title}\n\n")[1].split("\n\n")[0].splitlines()
    return [line.strip("| ").split(" | ") for line in (lines[0], *lines[2:])]


def judged(run, grade, status="PASS"):
    """시험이 손수 준 판정. `score_meta.json`의 hash도 맞춘다."""
    record = {**scoring.read_result(run / "result.json"), "status": status, "grade": grade}
    scoring.write_result(run / "result.json", record)
    edit_json(run / "score_meta.json", result_sha256=canon.sha256_file(run / "result.json"))


# --- (9) 값 ----------------------------------------------------------------------------------------


def test_the_costs_come_from_the_ledger_and_the_scores_from_the_result(tmp_path, f1):
    answers = {"F1-q1": "not stated", "F1-q2": "not stated; shrank", "F1-q3b": ("", "courier")}
    first = play(tmp_path, f1, answers=answers)
    second = play(tmp_path, f1, run_id="r2", arm="base", origin="random-init")
    for run in (first, second):
        scored(run, f1)
    runs, text = reported(tmp_path, first, second)

    # 손으로 센 것: ctx-full은 1 + 4 + 7문항에 재질문 하나, base는 1 + 3 + 3문항이다
    assert (runs["r1"]["costs"]["answer_requests"], runs["r1"]["costs"]["model_ops"]) == (13, 13)
    assert (runs["r2"]["costs"]["answer_requests"], runs["r2"]["costs"]["model_ops"]) == (7, 7)
    assert (runs["r1"]["costs"]["retries"], runs["r2"]["costs"]["retries"]) == (1, 0)
    assert runs["r1"]["costs"]["tflop_total"] == 6.5  # 대역의 호출 하나가 0.5다
    calls = [row for row in doubles.lines(first / "metrics.jsonl") if row["row_type"] == "call"]
    lengths = sorted(row["tokens_in_logical"] for row in calls)
    task = runs["r1"]["costs"]["segments"]["task"]
    assert (task["context_max"], task["context_p50"], task["context_p95"]) == (
        lengths[12], lengths[6], lengths[12])  # fmt: skip
    assert task["context_limit_ratio_max"] == lengths[12] / 2048
    assert (task["tokens_in"], task["tokens_out"]) == (sum(lengths), 39)
    assert task["tokens_total"] == sum(lengths) + 39
    sizes = [len(json.loads(line)["text"].encode())
             for line in (f1 / "learner/stream.doc.jsonl").read_text().splitlines()]  # fmt: skip
    tiers = runs["r1"]["tiers"]
    assert [tiers[tier]["costs"]["state_growth"] for tier in ("in", "near", "over2")] == sizes
    assert runs["r1"]["costs"]["state_bytes_end"] == sum(sizes)

    # 답 가능 문항은 over2에 다섯이다: q1은 보류, q2는 보류 문구를 붙인 정답이다
    askback = tiers["over2"]["scores"]["askback"]
    assert (askback["hold_spurious"], askback["hedged_answer_rate"]) == (1, 0.2)
    assert askback["askback_accuracy"] == 1.0
    assert tiers["over2"]["scores"]["by_type"]["combine"]["accuracy"] == 1.0

    assert table(text, "run 전체의 장부")[1][:5] == ["r1", "근거 자격 있음", "13", "13", "1"]
    assert table(text, "run 전체의 장부")[2][:5] == ["r2", REHEARSAL, "7", "7", "0"]
    held = [row for row in table(text, "되묻기와 보류") if row[:3] == ["r1", "근거 자격 있음", "over2"]]
    assert held == [["r1", "근거 자격 있음", "over2", "1", "1", "0.2", "0.2"]]
    moved = [row[-1] for row in table(text, "칸마다의 호출, 저장, 문항") if row[0] == "r2"]
    assert moved == ["0", "1", "4"]
    assert table(text, "run")[1][2] == "NOT RUN, 등급 0 (판정 전)"


def test_the_p95_is_not_the_largest(tmp_path, f1):
    """문항 열둘을 모두 다시 물어 호출이 24개다. 길이는 손으로 준 10, 20, …, 240이고 차례는 섞는다."""
    run = play(tmp_path, f1, answers={item: ("", gold) for item, gold in GOLD.items()})
    rows = doubles.lines(run / "metrics.jsonl")
    calls = [row for row in rows if row["row_type"] == "call"]
    assert len(calls) == 24
    for number, row in enumerate(calls, start=1):
        row["tokens_in_logical"] = 10 * (number * 7 % 25)
    edit_lines(run / "metrics.jsonl", lambda _: rows)
    save(run / "totals.json", canon.json_bytes(ledger.report_totals(rows)))
    relist(run)
    scored(run, f1)
    runs, text = reported(tmp_path, run)
    task = runs["r1"]["costs"]["segments"]["task"]
    # 24의 95%는 22.8이라 작은 것부터 23번째, 50%는 12번째다
    assert (task["context_p50"], task["context_p95"], task["context_max"]) == (120, 230, 240)
    shown = next(row for row in table(text, "구간별 비용(run 전체)") if row[2] == "과제")
    assert shown[6:9] == ["240", "120", "230"]


@pytest.mark.parametrize("legacy", [False, True], ids=["per-forward", "legacy"])
def test_report_context_uses_autograd_forward_lengths(tmp_path, f1, legacy):
    run = play(tmp_path, f1, tiers=["in"])
    path = run / "metrics.jsonl"
    rows = doubles.lines(path)
    feed_end = next(
        i for i, row in enumerate(rows) if row["row_type"] == "segment" and row["segment"] == "feed"
    )
    closing = rows[feed_end]
    train = rows_by_hand.call(
        1, "feed", closing["segment_seq"], closing["clock_id"], kind="train",
        tokens_in_logical=288, tokens_in_uncached=288, tokens_out=0, context_limit=192,
        n_forward=3, n_backward=0,
    )  # fmt: skip
    if not legacy:
        train["forward_context_tokens"] = [96, 96, 96]
    for row in rows:
        if row["row_type"] == "call":
            row["call_index"] += 1
    rows.insert(feed_end, train)
    edit_lines(path, lambda _: rows)
    edit_lines(run / "outputs/calls.jsonl", lambda lines: [
        {"call_kind": "train", "call_index": 1, "item_or_piece_id": None, "tokens_in": 288},
        *({**line, "call_index": line["call_index"] + 1} for line in lines),
    ])  # fmt: skip
    save(run / "totals.json", canon.json_bytes(ledger.report_totals(rows)))
    relist(run)
    scored(run, f1)
    runs, text = reported(tmp_path, run)
    costs = runs["r1"]["costs"]
    feed = costs["segments"]["feed"]
    expected = 288 if legacy else 96
    assert [feed[name] for name in ("context_max", "context_p50", "context_p95")] == [expected] * 3
    assert (feed["context_limit_ratio_max"], feed["tokens_in"]) == (expected / 192, 288)
    shown = next(row for row in table(text, "구간별 비용(run 전체)") if row[2] == "투입")
    assert shown[6:10] == [str(expected)] * 3 + [str(expected / 192)]
    assert shown[11:14] == ["288", "0", "288"]
    assert costs.get("legacy_autograd_context", False) is legacy
    assert ("블록의 입력 token 합계를 썼다" in text) is legacy
    opened = _open_costs([train], "feed")
    assert (opened["context_max"], opened["tokens_in"]) == (expected, 288)


def hand_made(*sleep):
    """in과 near 두 칸의 장부. `sleep`은 in의 투입 뒤 Sleep 구간이 끝났을 때의 state 크기다."""
    given = [
        *[(name, "in", size) for name, size in [("feed", 100), *(("sleep", s) for s in sleep)]],
        ("task", "in", None), ("feed", "near", 200), ("task", "near", None),
    ]  # fmt: skip
    rows, asked = [], 0
    for seq, (name, tier, size) in enumerate(given, start=1):
        if name == "feed":
            rows.append(rows_by_hand.state(1, size - 10, seq=seq))
        if size is not None:  # 조각의 것이 아닌, 구간이 끝난 뒤의 크기다
            rows.append(rows_by_hand.state(None, size, seq=seq, segment_name=name))
        if name == "task":
            asked += 1
            rows.append(rows_by_hand.call(asked, seq=seq, item="i1"))
        rows.append(rows_by_hand.segment(name, seq, n_inputs=int(name == "feed"), tier=tier))
    return ledger.check_metrics(rows, complete=True)


@pytest.mark.parametrize(("sleep", "size", "growth"), [((160,), 160, 40), ((), 100, 100)],
                         ids=["sleep", "no sleep"])  # fmt: skip
def test_the_storage_of_a_tier_counts_the_sleep_after_its_feed(sleep, size, growth):
    _, tiers = report._costs(hand_made(*sleep), ("in", "near"))
    assert (tiers["in"]["state_bytes"], tiers["in"]["state_growth"]) == (size, size)
    assert (tiers["near"]["state_bytes"], tiers["near"]["state_growth"]) == (200, growth)


BY_TIER = ("칸마다의 구간별 비용", "칸마다의 호출, 저장, 문항", "과제별 정답률", "되묻기와 보류",
           "보조: 과제 종류를 합친 값")  # fmt: skip


def shown_tiers(text, title):
    """표에 나온 칸. 이어지는 같은 칸은 하나로 센다."""
    return list(dict.fromkeys(row[2] for row in table(text, title)[1:]))


def test_the_tiers_that_were_not_run_are_told(tmp_path, f1):
    part = play(tmp_path / "part", f1, tiers=["in", "over2"])
    _, meta = scored(part, f1)
    assert meta["evidence_eligible"] is True and meta["tiers_not_run"] == ["near"]
    runs, text = reported(tmp_path / "part", part)
    assert runs["r1"]["tiers_not_run"] == ["near"]
    assert list(runs["r1"]["tiers"]) == ["in", "over2"]
    named = {"칸마다의 구간별 비용": 4, "과제별 정답률": 4}  # 칸 뒤에 구간이나 과제의 이름이 있다
    for title in BY_TIER:
        assert shown_tiers(text, title) == ["in", "near", "over2"]
        rows = [row for row in table(text, title) if row[2] == "near"]
        assert len(rows) == {"칸마다의 구간별 비용": 3, "과제별 정답률": 5}.get(title, 1)
        assert {cell for row in rows for cell in row[named.get(title, 3) :]} == {"NOT RUN"}

    whole = play(tmp_path / "whole", f1)
    # 관측 렌더링의 in에는 물을 문항이 없다: 돌지 않은 칸이 아니다
    seen = play(tmp_path / "whole", f1, run_id="r2", rendering="obs")
    for run, tiers in ((whole, ["in", "near", "over2"]), (seen, ["near", "over2"])):
        assert scored(run, f1)[1]["tiers_not_run"] == []
        runs, text = reported(tmp_path / run.name, run)
        assert runs[run.name]["tiers_not_run"] == []
        assert all(shown_tiers(text, title) == tiers for title in BY_TIER)


def test_a_different_world_is_rejected_before_scoring(tmp_path, worlds, good):
    run = copy_run(good, tmp_path)
    other = worlds / "ex_f2"
    before = doubles.tree(run), doubles.tree(other)
    assert main.main([
        "score", "--run-dir", str(run), "--oracle-dir", str(other / "oracle"), "--mode", "gen"
    ]) == 2
    assert (doubles.tree(run), doubles.tree(other)) == before
    assert not (run / "result.json").exists() and not (run / "score_meta.json").exists()


def test_rag_activity_is_reported_by_run_and_tier(tmp_path, f1, monkeypatch):
    run = play(tmp_path, f1)
    scored(run, f1)
    described = report.describe_run(run)
    described["arm"] = "rag"
    activity = {
        "in": {"asked": 1, "searched": 1, "answer_calls": 0, "unavailable": 1},
        "near": {"asked": 2, "searched": 2, "answer_calls": 2, "unavailable": 0},
        "over2": {"asked": 1, "searched": 1, "answer_calls": 1, "unavailable": 0},
    }
    described["question_activity"] = {
        name: sum(tier[name] for tier in activity.values())
        for name in ("asked", "searched", "answer_calls", "unavailable")
    }
    for tier, cell in described["tiers"].items():
        cell["question_activity"] = activity[tier]
    monkeypatch.setattr(report, "describe_run", lambda *_args, **_kwargs: described)

    written = report.build([run])
    record = json.loads(written["report.json"])
    shown = written["report.md"].decode()
    assert record["runs"][0]["question_activity"] == {
        "asked": 4, "searched": 4, "answer_calls": 3, "unavailable": 1,
    }
    assert record["runs"][0]["tiers"]["in"]["question_activity"] == activity["in"]
    assert "## RAG 검색 활동" in shown
    assert "| r1 | 근거 자격 있음 | 전체 | asked | 4 |" in shown
    assert "| r1 | 근거 자격 있음 | in | answer_calls | 0 |" in shown
    assert "| r1 | 근거 자격 있음 | in | unavailable | 1 |" in shown
    assert "PMI 원시 행은 합친다" in shown


def test_score_only_saves_activity_after_all_comparisons_pass(tmp_path, f1, monkeypatch):
    activity_calls = []
    activity_results = []
    monkeypatch.setattr(score.integrity, "is_bm25_arm", lambda arm: arm == "ctx-full")
    monkeypatch.setattr(score.integrity, "compare_questions", lambda *_args, **_kwargs: None)

    def question_activity(_run, found, tiers):
        activity_calls.append(tuple(tiers))
        rows = {
            tier: sum(
                event.get("event") == "asked" and event.get("tier") == tier
                for event in found.events
            )
            for tier in tiers
        }
        activity = {
            tier: {
                "asked": count,
                "searched": count,
                "answer_calls": count,
                "unavailable": 0,
            }
            for tier, count in rows.items()
        }
        activity_results.append(activity)
        return activity

    monkeypatch.setattr(score.integrity, "question_activity", question_activity)
    run = play(tmp_path / "matched", f1)
    _, meta = scored(run, f1)
    activity = activity_results[0]
    assert meta["question_match"] is True and meta["question_activity"] == activity
    assert activity_calls == [("in", "near", "over2")]

    saved_meta = (run / "score_meta.json").read_bytes()
    forged = json.loads(saved_meta)
    forged["question_activity"]["in"].update(answer_calls=0, unavailable=1)
    save(run / "score_meta.json", canon.json_bytes(forged) + b"\n")
    with pytest.raises(ContractError) as caught:
        score.check_scored_with_done(integrity.open_run(run))
    assert caught.value.code == LEDGER_MISMATCH
    save(run / "score_meta.json", saved_meta)

    monkeypatch.setattr(
        score.integrity, "compare_questions",
        lambda *_args, **_kwargs: {"kind": "answer", "item_id": "F1-q1", "tier": "in"},
    )
    failed = play(tmp_path / "failed", f1, run_id="r2")
    _, refused_meta = scored(failed, f1)
    assert refused_meta["question_match"] is False and refused_meta["question_activity"] is None
    assert activity_calls == [("in", "near", "over2")]


def test_a_historical_v3_rag_score_without_activity_is_read_as_not_run(tmp_path, f1, monkeypatch):
    run = play(tmp_path, f1)
    scored(run, f1)
    old_meta = json.loads((run / "score_meta.json").read_bytes())
    old_meta.pop("question_activity", None)
    save(run / "score_meta.json", canon.json_bytes(old_meta) + b"\n")
    opened = integrity.open_run(run)
    manifest = {
        **opened.manifest,
        "execution": {**opened.execution, "arm": "rag"},
    }
    historical = integrity.Run(opened.path, manifest, opened.manifest_sha256)
    monkeypatch.setattr(report.integrity, "open_run", lambda *_args, **_kwargs: historical)
    monkeypatch.setattr(report.integrity, "is_bm25_arm", lambda arm: arm == "rag")

    described = report.describe_run(run)
    assert described["question_activity"] is None
    assert all(cell["question_activity"] is None for cell in described["tiers"].values())
    rendered = report.render_markdown([described])
    activity = table(rendered, "RAG 검색 활동")
    assert [row for row in activity[1:] if row[2] == "전체"] == [
        ["r1", "근거 자격 있음", "전체", name, "NOT RUN"]
        for name in ("asked", "searched", "answer_calls", "unavailable")
    ]


def test_runtime_prompt_tokenizer_matches_plain_runtime_special_tokens(tmp_path):
    from tokenizers import Tokenizer, models, pre_tokenizers, processors

    raw = Tokenizer(models.WordLevel(
        {"[UNK]": 0, "<s>": 1, "</s>": 2, "hello": 3}, unk_token="[UNK]"
    ))
    raw.pre_tokenizer = pre_tokenizers.Whitespace()
    raw.post_processor = processors.BertProcessing(("</s>", 2), ("<s>", 1))
    path = tmp_path / "tokenizer.json"
    raw.save(str(path))
    digest = canon.sha256_file(path)
    runtime = score._RuntimePromptTokenizer(
        path,
        {"files": {"tokenizer.json": digest}, "tokenizer_sha256": digest,
         "chat_template_sha256": None},
    )
    assert runtime.sha256 == digest
    assert runtime.chat_template_sha256 is None
    assert runtime.count_prompt("hello", chat_template=False) == 3


def test_runtime_prompt_tokenizer_matches_bound_chat_template(tmp_path):
    from tokenizers import Tokenizer, models, pre_tokenizers
    from transformers import PreTrainedTokenizerFast

    raw = Tokenizer(models.WordLevel(
        {"[UNK]": 0, "<s>": 1, "user": 2, "assistant": 3, ":": 4, "hello": 5},
        unk_token="[UNK]",
    ))
    raw.pre_tokenizer = pre_tokenizers.Whitespace()
    template = (
        "{{ bos_token }}{% for message in messages %}{{ message['role'] }}: "
        "{{ message['content'] }}{% endfor %}{% if add_generation_prompt %}assistant:{% endif %}"
    )
    saved = PreTrainedTokenizerFast(
        tokenizer_object=raw, unk_token="[UNK]", bos_token="<s>", chat_template=template,
    )
    folder = tmp_path / "assets"
    saved.save_pretrained(folder)
    names = [name for name in score._RuntimePromptTokenizer._FILES if (folder / name).is_file()]
    hashes = {name: canon.sha256_file(folder / name) for name in names}
    model = {
        "files": hashes,
        "tokenizer_sha256": hashes["tokenizer.json"],
        "chat_template_sha256": canon.sha256_hex(template.encode()),
    }

    runtime = score._RuntimePromptTokenizer(folder, model)
    rendered = saved.apply_chat_template(
        [{"role": "user", "content": "hello"}], tokenize=False, add_generation_prompt=True
    )
    expected = len(saved(rendered, add_special_tokens=False)["input_ids"])
    assert runtime.chat_template_sha256 == model["chat_template_sha256"]
    assert runtime.count_prompt("hello", chat_template=True) == expected

    config = folder / "tokenizer_config.json"
    config.write_bytes(config.read_bytes() + b" ")
    with pytest.raises(FormatError):
        score._RuntimePromptTokenizer(folder, model)


def test_runtime_prompt_tokenizer_refuses_unbound_or_missing_template_assets(tmp_path):
    from tokenizers import Tokenizer, models

    raw = Tokenizer(models.WordLevel({"[UNK]": 0, "hello": 1}, unk_token="[UNK]"))
    path = tmp_path / "tokenizer.json"
    raw.save(str(path))
    digest = canon.sha256_file(path)
    wrong = {
        "files": {"tokenizer.json": "0" * 64},
        "tokenizer_sha256": "0" * 64,
        "chat_template_sha256": None,
    }
    with pytest.raises(FormatError):
        score._RuntimePromptTokenizer(path, wrong)
    missing = {
        "files": {"tokenizer.json": digest, "tokenizer_config.json": "1" * 64},
        "tokenizer_sha256": digest,
        "chat_template_sha256": "2" * 64,
    }
    with pytest.raises(FormatError):
        score._RuntimePromptTokenizer(path, missing)


def test_the_report_names_the_world_of_each_run(tmp_path, worlds):
    made = []
    for run_id, world in (("r1", worlds / "ex_f1"), ("r2", worlds / "ex_f2")):
        made.append(play(tmp_path, world, run_id=run_id, rendering="obs"))
        scored(made[-1], world)
    runs, text = reported(tmp_path, *made)
    head, *rows = table(text, "run")
    assert head == ["run_id", "표시", "결과 상태", "근거 자격", "막은 조건", "군", "arm", "렌더링",
                    "읽기 방식", "모델", "가중치의 출처", "세계 hash"]  # fmt: skip
    hashes = [json.loads((worlds / name / "world_manifest.json").read_bytes())["world_sha256"]
              for name in ("ex_f1", "ex_f2")]  # fmt: skip
    assert hashes[0] != hashes[1]
    assert [row[-1] for row in rows] == hashes
    assert [runs[run_id]["world_sha256"] for run_id in ("r1", "r2")] == hashes


def test_every_row_names_its_run_and_its_mark(tmp_path, f1):
    run = play(tmp_path, f1, origin="random-init")
    scored(run, f1)
    _, text = reported(tmp_path, run)
    rows = [line for line in text.splitlines() if line.startswith("| ")]
    body = [row for row in rows if not row.startswith("| run_id ")]
    assert len(body) > 30 and len(rows) - len(body) == 8  # 표 여덟
    assert all(row.startswith(f"| r1 | {REHEARSAL} |") for row in body)


def test_an_absent_value_is_not_a_zero(tmp_path, f1, good):
    run = copy_run(good, tmp_path)
    scored(run, f1)
    runs, text = reported(tmp_path, run)
    # in에는 combine 문항 하나뿐이다. Sleep과 준비 구간은 없다
    nothing = dict.fromkeys(("n", "scored", "correct", "accuracy", "unavailable"), "NOT RUN")
    types = runs["r1"]["tiers"]["in"]["scores"]["by_type"]
    assert [name for name in types if types[name] == nothing] == [
        "recall", "revise", "transfer", "unknown"]  # fmt: skip
    assert runs["r1"]["tiers"]["in"]["scores"]["askback"]["askback_accuracy"] == "NOT RUN"
    assert runs["r1"]["costs"]["segments"]["sleep"] == "NOT RUN"
    sleep = next(row for row in table(text, "구간별 비용(run 전체)") if row[2] == "투입 가운데 Sleep")
    assert set(sleep[3:]) == {"NOT RUN"}
    assert runs["r1"]["tiers"]["in"]["scores"]["secondary"] == {"macro_accuracy": "NOT RUN"}


UNREAD_CARRIED = {
    "torn": b"{",
    "empty": b"",
    # 다섯 줄 가운데 하나만 어긋났다: 가져온 칸이 그 칸이다
    "one bad line": b"".join(
        canon.json_bytes(dict(zip(("item_id", "tier", "source_tier"), line))) + b"\n"
        for line in [("F1-q2", "near", "near"), *CARRIED[1:]]
    ),
    "link to nothing": None,
}


@pytest.mark.parametrize("data", UNREAD_CARRIED.values(), ids=UNREAD_CARRIED)
def test_the_carried_items_of_an_unread_record_are_not_counted(tmp_path, f1, good_base, data):
    run = copy_run(good_base, tmp_path)
    if data is None:
        (run / "carried.jsonl").unlink()
        (run / "carried.jsonl").symlink_to(tmp_path / "nothing")
    else:
        (run / "carried.jsonl").write_bytes(data)
    _, meta = scored(run, f1, code=3)
    assert meta["carried_items"] is None
    runs, text = reported(tmp_path, run)
    assert [tier["carried_items"] for tier in runs["r1"]["tiers"].values()] == ["NOT RUN"] * 3
    shown = [row[-1] for row in table(text, "칸마다의 호출, 저장, 문항")[1:]]
    assert shown == ["NOT RUN"] * 3


def test_an_invalid_run_shows_its_costs_and_reasons_but_no_score(tmp_path, f1):
    run = play(tmp_path, f1, code={**GIT, "dirty": True, "diff_sha256": "e" * 64})
    scored(run, f1, code=3)
    runs, text = reported(tmp_path, run)
    assert runs["r1"]["costs"]["model_ops"] == 12
    assert all(tier["scores"] == "NOT RUN" for tier in runs["r1"]["tiers"].values())
    for title in ("과제별 정답률", "되묻기와 보류"):
        for row in table(text, title)[1:]:
            assert set(row[4 if title == "과제별 정답률" else 3 :]) == {"NOT RUN"}
    assert "- r1: INVALID. 커밋하지 않은 코드로 돈 run (KS-02)" in text


def test_the_costs_of_a_broken_ledger_are_not_shown(tmp_path, f1, good):
    run = copy_run(good, tmp_path)
    edit_lines(run / "metrics.jsonl", lambda rows: rows[:-1])
    relist(run)
    scored(run, f1, code=3)
    runs, _ = reported(tmp_path, run)
    assert runs["r1"]["costs"] == "NOT RUN"
    assert runs["r1"]["tiers"]["in"]["costs"] == "NOT RUN"


def test_the_costs_of_the_ledger_of_another_run_are_not_shown(tmp_path, f1, good):
    run = copy_run(good, tmp_path)
    edit_lines(run / "metrics.jsonl", lambda rows: [{**row, "run_id": "r9"} for row in rows])
    relist(run)
    _, meta = scored(run, f1, code=3)
    assert meta["ledger_checks"]["run_names"] is False and meta["ledger_checks"]["metrics"] is True
    runs, text = reported(tmp_path, run)
    assert runs["r1"]["costs"] == "NOT RUN"
    assert [tier["costs"] for tier in runs["r1"]["tiers"].values()] == ["NOT RUN"] * 3
    (row,) = table(text, "run 전체의 장부")[1:]
    assert row[2:-1] == ["NOT RUN"] * 6 and row[-1] in ("예", "아니오")  # 끝 열은 host가 붐볐는가다


def test_a_tier_that_was_asked_again_is_explained(tmp_path, worlds):
    run = play(tmp_path, worlds / "ex_f2", arm="base", rendering="obs")
    scored(run, worlds / "ex_f2")
    runs, text = reported(tmp_path, run)
    assert runs["r1"]["reasked_tiers"] == [{"tier": "over2", "extra_calls": 6}]
    assert "- r1: over2 칸은" in text and "호출이 6건 늘었다" in text


def test_the_files_belong_to_one_scored_run(tmp_path, f1, good):
    run = copy_run(good, tmp_path)
    reported(tmp_path, run, code=2)  # 채점하지 않았다
    scored(run, f1)
    reported(tmp_path, run, run, code=2)  # 같은 run_id
    assert main.main(["report", "--run-dir", str(run), "--out-dir", str(run / "report")]) == 2
    edit_json(run / "score_meta.json", result_sha256="0" * 64)
    reported(tmp_path, run, code=3)
    scored(run, f1)
    edit_lines(run / "metrics.jsonl", lambda rows: rows[:-1])  # 채점한 뒤에 바뀌었다
    reported(tmp_path, run, code=3)


def refused(tmp_path, run, capsys):
    """보고서가 LEDGER_MISMATCH로 거부되고 쓴 것이 없다. run 폴더도 그대로다."""
    before = doubles.tree(run)
    capsys.readouterr()
    reported(tmp_path / "refused", run, code=3)
    shown, err = capsys.readouterr()
    assert shown == "" and err.startswith("fcl-eval: LEDGER_MISMATCH: ") and err.count("\n") == 1
    assert str(tmp_path) not in err and not (tmp_path / "refused").exists()
    assert doubles.tree(run) == before


def test_the_meta_of_another_run_of_the_same_name_is_refused(tmp_path, f1, capsys):
    """세계, 답, 이름이 같으면 두 run의 `result.json`은 bytes까지 같다. 다른 것은 사실 기록에만 있다."""
    pinned = play(tmp_path / "pinned", f1)
    drawn = play(tmp_path / "drawn", f1, origin="random-init")
    for run in (pinned, drawn):
        scored(run, f1)
    assert (pinned / "result.json").read_bytes() == (drawn / "result.json").read_bytes()
    _, text = reported(tmp_path, drawn)
    assert table(text, "run")[1][1] == REHEARSAL
    save(drawn / "score_meta.json", (pinned / "score_meta.json").read_bytes())
    refused(tmp_path, drawn, capsys)


CARRIED_CHANGES = {
    "gone": ("base", lambda run: (run / "carried.jsonl").unlink()),
    "a line less": ("base", lambda run: write_lines(run, CARRIED[:-1])),
    "new": ("ctx-full", lambda run: write_lines(run, [("F1-q2", "near", "in")])),
}


@pytest.mark.parametrize(("arm", "change"), CARRIED_CHANGES.values(), ids=CARRIED_CHANGES)
def test_a_carried_record_changed_after_the_scoring_has_no_report(
    tmp_path, f1, good, good_base, arm, change, capsys
):
    run = copy_run(good_base if arm == "base" else good, tmp_path)
    scored(run, f1)
    reported(tmp_path, run)
    change(run)
    refused(tmp_path, run, capsys)


READ_AFTER_ALL = {
    "gone": lambda path: path.unlink(),
    "read": lambda path: save(path, b"{"),
}


@pytest.mark.parametrize("change", READ_AFTER_ALL.values(), ids=READ_AFTER_ALL)
def test_a_carried_record_that_was_not_read_stays_unread(tmp_path, f1, good_base, change, capsys):
    """채점할 때 읽지 못한 기록은 지금도 있고 읽히지 않아야 한다."""
    run = copy_run(good_base, tmp_path)
    (run / "carried.jsonl").unlink()
    (run / "carried.jsonl").symlink_to(tmp_path / "nothing")
    result, meta = scored(run, f1, code=3)
    assert "carried_sha256" not in result and meta["carried_items"] is None
    reported(tmp_path, run)
    change(run / "carried.jsonl")
    refused(tmp_path, run, capsys)


@pytest.mark.parametrize("dirty", [False, True], ids=["valid", "invalid"])
def test_an_end_mark_changed_after_the_scoring_has_no_report(tmp_path, f1, dirty, capsys):
    code = {**GIT, "dirty": True, "diff_sha256": "e" * 64} if dirty else GIT
    run = play(tmp_path, f1, code=code)
    _, meta = scored(run, f1, code=3 if dirty else 0)
    reported(tmp_path, run)
    digest = canon.sha256_file(run / "DONE")
    edit_json(run / "DONE", status="INVALID", reason="the budget was exceeded")
    refused(tmp_path, run, capsys)
    assert meta["done_sha256"] == digest


@pytest.mark.parametrize("data", [b"{", None], ids=["torn", "folder"])
def test_an_end_mark_that_was_not_read_and_changed_has_no_report(
    tmp_path, f1, good, data, capsys
):
    """읽지 못한 `DONE`의 자리에 읽히는 것이 들어왔다. 그 bytes의 hash도, null도 지금의 것이 아니다."""
    run = copy_run(good, tmp_path)
    kept = (run / "DONE").read_bytes()
    (run / "DONE").unlink()
    if data is None:
        (run / "DONE").mkdir()
    else:
        (run / "DONE").write_bytes(data)
    _, meta = scored(run, f1, code=3)
    runs, _ = reported(tmp_path, run)
    assert runs["r1"]["costs"] == "NOT RUN"
    if data is None:
        (run / "DONE").rmdir()
    save(run / "DONE", kept)
    refused(tmp_path, run, capsys)
    assert meta["done_sha256"] == (None if data is None else canon.sha256_hex(data))


@pytest.mark.parametrize("valid", [True, False], ids=["valid", "invalid"])
def test_the_report_uses_the_end_mark_it_checked(tmp_path, f1, good, monkeypatch, valid):
    run = copy_run(good, tmp_path)
    mark = run / "DONE"
    if not valid:
        save(mark, b"{")
    scored(run, f1, code=0 if valid else 3)
    with monkeypatch.context() as patch:
        opened = watch_opens(patch)
        binding = doubles.fault_on_read(patch, mark, 0)
        shown, _ = reported(tmp_path, run)
    listed = opened.count(str(mark)) - binding.met
    assert (shown[run.name]["costs"] != "NOT RUN") is valid
    assert (binding.met, listed) == (1, int(valid))


def _link_of(run, name):
    """`name`의 자리에 같은 bytes를 가리키는 link를 둔다."""
    kept = run.parent / "kept"
    kept.write_bytes((run / name).read_bytes())
    (run / name).unlink()
    (run / name).symlink_to(kept)


UNLISTED = {
    "more": lambda run: (run / "notes.txt").write_text("x"),
    "more below": lambda run: (run / "outputs/notes.txt").write_text("x"),
    "link in a listed place": lambda run: _link_of(run, "outputs/reasks.jsonl"),
    "one more link": lambda run: (run / "notes.txt").symlink_to(run / "totals.json"),
}


@pytest.mark.parametrize("plant", UNLISTED.values(), ids=UNLISTED)
def test_a_valid_run_with_an_unlisted_file_has_no_report(tmp_path, f1, good, plant, capsys):
    run = copy_run(good, tmp_path)
    scored(run, f1)
    reported(tmp_path, run)
    plant(run)
    refused(tmp_path, run, capsys)


# --- 채점 파일의 묶음을 보는 함수 -----------------------------------------------------------------------


def _meta_of_another(run):
    edit_json(run / "score_meta.json", manifest_sha256="0" * 64)


def _other_name(run):
    edit_json(run / "score_meta.json", run_id="r9")


def _other_result(run):
    record = scoring.read_result(run / "result.json")
    (run / "result.json").write_text(json.dumps(record, indent=1))


CHANGED = {
    "meta of another run": _meta_of_another,
    "another name": _other_name,
    "another result": _other_result,
    "carried gone": lambda run: (run / "carried.jsonl").unlink(),
    "DONE changed": lambda run: edit_json(run / "DONE", status="INVALID", reason="x"),
    "DONE gone": lambda run: (run / "DONE").unlink(),
    "more": UNLISTED["more"],
}


def test_the_scored_files_are_checked_in_one_place(tmp_path, f1, good_base):
    with pytest.raises(FormatError):  # 채점하지 않았다
        score.check_scored(integrity.open_run(good_base))
    for name, change in CHANGED.items():
        run = copy_run(good_base, tmp_path / name)
        given = scored(run, f1)
        before = doubles.tree(run)
        assert score.check_scored(integrity.open_run(run)) == given
        assert doubles.tree(run) == before
        change(run)
        before = doubles.tree(run)
        with pytest.raises(ContractError) as caught:
            score.check_scored(integrity.open_run(run))
        assert caught.value.code == LEDGER_MISMATCH, name
        assert str(tmp_path) not in caught.value.message
        assert doubles.tree(run) == before
    run = copy_run(good_base, tmp_path / "half")
    scored(run, f1)
    (run / "score_meta.json").write_text("{}")
    with pytest.raises(FormatError):
        score.check_scored(integrity.open_run(run))


def test_an_invalid_run_is_bound_to_its_scoring_files(tmp_path, f1):
    """INVALID라고 채점된 run도 정상으로 돌아온다. 유효한지는 부른 쪽이 결과에서 본다."""
    run = play(tmp_path, f1, code={**GIT, "dirty": True, "diff_sha256": "e" * 64})
    given = scored(run, f1, code=3)
    assert score.check_scored(integrity.open_run(run)) == given


def test_a_ledger_line_is_of_these_files(tmp_path, f1, good):
    run, book = copy_run(good, tmp_path), tmp_path / "ledger.tsv"
    scored(run, f1)
    append(run, f1, book)
    (line,) = rows_of(book)
    before = doubles.tree(tmp_path)
    opened = integrity.open_run(run)
    assert score.check_ledger_line(opened, line) is None
    assert score.check_ledger_line(opened, {**line, "phase": "P1"}, phase="P1") is None
    with pytest.raises(ContractError, match="another phase") as wrong_phase:
        score.check_ledger_line(opened, line, phase="P1")
    assert wrong_phase.value.code == LEDGER_MISMATCH
    files = {"manifest_sha256": "manifest.json", "metrics_sha256": "metrics.jsonl",
             "result_sha256": "result.json"}  # fmt: skip
    for name, file in files.items():
        assert line[name] == canon.sha256_file(run / file)
        for other in ("0" * 64, None):
            with pytest.raises(ContractError) as caught:
                score.check_ledger_line(opened, {**line, name: other})
            assert caught.value.code == LEDGER_MISMATCH and file in caught.value.message
    assert doubles.tree(tmp_path) == before
    for file in files.values():  # 줄은 그대로이고 파일이 바뀌거나 없어졌다
        kept = (run / file).read_bytes()
        for data in (kept + b"\n", None):
            save(run / file, data) if data else (run / file).unlink()
            with pytest.raises(ContractError) as caught:
                score.check_ledger_line(opened, line)
            assert caught.value.code == LEDGER_MISMATCH and file in caught.value.message
        save(run / file, kept)
    assert score.check_ledger_line(opened, line) is None


@pytest.mark.parametrize("omit", [False, True], ids=["null", "absent"])
@pytest.mark.parametrize(("column", "filename"), [
    ("manifest_sha256", "manifest.json"),
    ("metrics_sha256", "metrics.jsonl"),
    ("result_sha256", "result.json"),
])  # fmt: skip
def test_a_line_without_its_hashes_does_not_fit(tmp_path, f1, good, column, filename, omit):
    run, book = copy_run(good, tmp_path), tmp_path / "ledger.tsv"
    scored(run, f1)
    append(run, f1, book)
    (line,) = rows_of(book)
    opened = integrity.open_run(run)
    assert line["status"] == "OK"
    assert score.check_ledger_line(opened, line) is None
    incomplete = {**line, column: None}
    if omit:
        del incomplete[column]
    for missing in (False, True):
        if missing:
            (run / filename).unlink()
        with pytest.raises(ContractError) as caught:
            score.check_ledger_line(opened, incomplete)
        assert caught.value.code == LEDGER_MISMATCH and filename in caught.value.message


def test_a_meta_record_of_the_earlier_version_is_scored_again(tmp_path, f1, good):
    run = copy_run(good, tmp_path)
    scored(run, f1)
    edit_json(run / "score_meta.json", schema_version="fcl.score-meta/v2")
    reported(tmp_path, run, code=2)
    _, meta = scored(run, f1)
    assert meta["schema_version"] == "fcl.score-meta/v3"
    reported(tmp_path, run)
    record = json.loads((tmp_path / "report/report.json").read_bytes())
    assert record["schema_version"] == "fcl.eval-report/v2"


def test_an_unreadable_score_still_checks_the_end_mark_once(tmp_path, f1, good, monkeypatch):
    run = copy_run(good, tmp_path)
    scored(run, f1)
    cut, mark = run / "result.json", run / "DONE"
    cut.write_bytes(b"{")
    mark.write_bytes(mark.read_bytes() + b"\n")
    opened = integrity.open_run(run)
    binding = doubles.fault_on_read(monkeypatch, mark, 0)
    with pytest.raises(ContractError) as caught:
        score.check_scored_with_done(opened)
    assert binding.met == 1
    assert caught.value.code == LEDGER_MISMATCH and "DONE" in caught.value.message


def test_a_report_stays_out_of_a_run_folder_behind_a_link(tmp_path, f1, good, monkeypatch, capsys):
    run, link = copy_run(good, tmp_path), tmp_path / "lk"
    scored(run, f1)
    link.symlink_to(run)
    capsys.readouterr()
    for given, out in ((run, link / "sub"), (link, run / "sub")):
        argv = ("report", "--run-dir", given, "--out-dir", out)
        at_each_failure(tmp_path, monkeypatch, capsys, link, argv)


def test_a_report_stays_out_of_every_world(tmp_path, worlds, good, capsys):
    """보고서가 세계 폴더에 생기면 그 세계는 계약을 깬다. 보고는 어느 세계로 채점했는지 받지 않는다."""
    run = copy_run(good, tmp_path)
    own, other = (Path(shutil.copytree(worlds / name, tmp_path / name)) for name in ("ex_f1", "ex_f2"))
    scored(run, own)
    for world in (own, other):
        for place in places_in(world, tmp_path / f"lk-{world.name}"):
            nothing_made(tmp_path, capsys, to_report(run, place), "outside the world folder")
        assert files.validate_world_dir(world) == []
    out = tmp_path / "new/folder"
    made(to_report(run, out), out / "report.json", out / "report.md")


UNREAD = {
    **END_MARKS,
    "link": "link",
    "missing": "missing",
}


def unread_report(run, others, out, capsys):
    """유효하다고 채점한 뒤 `DONE`을 읽지 못하게 된 run이 든 보고서: 종료 코드 3이고 쓴 것이 없다."""
    argv = [word for path in (*others, run) for word in ("--run-dir", str(path))]
    capsys.readouterr()
    assert main.main(["report", *argv, "--out-dir", str(out)]) == 3
    shown, err = capsys.readouterr()
    assert shown == "" and "Traceback" not in err and err.count("\n") == 1
    assert err.startswith("fcl-eval: LEDGER_MISMATCH: DONE cannot be read (")
    assert str(run) not in err


@pytest.mark.parametrize("data", UNREAD.values(), ids=UNREAD)
def test_a_valid_run_whose_end_mark_is_not_read_has_no_report(tmp_path, f1, good, data, capsys):
    run = copy_run(good, tmp_path)
    scored(run, f1)
    end = run / "DONE"
    kept = end.read_bytes()
    end.unlink()
    if data is None:
        end.mkdir()
    elif data == "link":
        (tmp_path / "kept").write_bytes(kept)
        end.symlink_to(tmp_path / "kept")
    elif data != "missing":
        end.write_bytes(data)
    unread_report(run, (), tmp_path / "new", capsys)
    assert not (tmp_path / "new").exists()
    # 여러 run 가운데 하나만 그래도 같고, 있던 보고서는 그대로다
    other = play(tmp_path / "second", f1, run_id="r2")
    scored(other, f1)
    reported(tmp_path, other)
    before = doubles.tree(tmp_path / "report")
    assert set(before) == {"report.json", "report.md"}
    unread_report(run, (other,), tmp_path / "report", capsys)
    assert doubles.tree(tmp_path / "report") == before


def test_an_end_mark_that_fails_to_be_read_has_no_report(tmp_path, f1, good, monkeypatch, capsys):
    """몇 번째로 읽을 때 실패하든 비용을 NOT RUN으로 적은 보고서를 내지 않는다."""
    run = copy_run(good, tmp_path)
    scored(run, f1)

    def story(number):
        out = tmp_path / f"report-{number}"
        with monkeypatch.context() as patch:
            fault = doubles.fault_on_read(patch, run / "DONE", number)
            if number == 0:
                assert main.main(["report", "--run-dir", str(run), "--out-dir", str(out)]) == 0
                (shown,) = json.loads((out / "report.json").read_bytes())["runs"]
                assert shown["costs"]["model_ops"] == 12
            else:
                unread_report(run, (), out, capsys)
                assert not out.exists() and fault.failed > 0
        return fault.met

    doubles.every_time(story)
    story(None)
    with monkeypatch.context() as patch:  # 무엇인지 묻지도 못한다
        doubles.fault_on_lstat(patch, run / "DONE", None)
        unread_report(run, (), tmp_path / "unasked", capsys)
    assert not (tmp_path / "unasked").exists()


# --- (10) 문구 ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["status", "grade"])
def test_a_result_without_its_label_is_not_reported(tmp_path, f1, good, name):
    run = copy_run(good, tmp_path)
    scored(run, f1)
    edit_json(run / "result.json", **{name: ...})
    edit_json(run / "score_meta.json", result_sha256=canon.sha256_file(run / "result.json"))
    reported(tmp_path, run, code=2)
    for status, grade in ((None, 0), ("NOT RUN", None), ("NOT RUN", True), ("PASS", 3)):
        with pytest.raises(FormatError):
            wording.check_label(status, grade)


# docs/09 §3의 표에서 손으로 옮겼다
PHRASES = {
    0: ["성능", "효과"],
    1: ["개선", "효과", "schema 형성"],
    2: ["schema 이득", "개선했다", "일반화", "빠른 판단 성립", "계산 절감"],
}


@pytest.mark.parametrize(
    ("grade", "phrase"), [(grade, phrase) for grade in PHRASES for phrase in PHRASES[grade]]
)
def test_the_phrases_of_each_grade_are_refused(grade, phrase):
    wording.check_text("이 pilot 범위에서 관측했다", grade)
    for text in (f"이 방식은 {phrase} 쪽이다", f"앞\n{phrase.replace(' ', chr(10))}", phrase.upper()):
        with pytest.raises(FormatError):
            wording.check_text(text, grade)
    for lower in range(grade):  # 낮은 등급은 높은 등급에서 막는 것도 쓰지 못한다
        with pytest.raises(FormatError):
            wording.check_text(phrase, lower)


def test_a_grade_allows_what_only_lower_grades_refuse():
    wording.check_text("성능", 1)
    wording.check_text(BUNDLED, 2)
    for grade in (0, 1):
        with pytest.raises(FormatError):
            wording.check_text(BUNDLED, grade)


@pytest.mark.parametrize("grade", [0, 1, 2])
def test_the_sentence_on_the_renderings_follows_the_grade(tmp_path, f1, grade):
    doc = play(tmp_path, f1)
    obs = play(tmp_path, f1, run_id="r2", rendering="obs")
    for run in (doc, obs):
        scored(run, f1)
        if grade:
            judged(run, grade)
    _, text = reported(tmp_path, doc, obs)  # 보고서 전체가 문구 검사를 지났다
    wording.check_text(text, grade)
    assert (UNEXPLAINED in text, BUNDLED in text) == (grade < 2, grade == 2)
    assert f"등급 {grade}" in text and ("판정 전" in text) == (grade == 0)
    if grade == 2:  # 등급이 섞이면 가장 낮은 것을 따른다
        judged(obs, 1)
        _, text = reported(tmp_path, doc, obs)
        assert UNEXPLAINED in text and BUNDLED not in text


def test_a_report_with_a_refused_phrase_is_not_written(tmp_path, f1, good, monkeypatch):
    run = copy_run(good, tmp_path)
    scored(run, f1)
    render = report.render_markdown
    monkeypatch.setattr(report, "render_markdown", lambda runs: render(runs) + "성능이 올랐다\n")
    reported(tmp_path, run, code=2)

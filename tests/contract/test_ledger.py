"""장부. 기대값은 docs/18 §5와 docs/22 C3에서 옮겼거나 아래 작은 run을 손으로 센 것이다."""

from __future__ import annotations

import copy
import hashlib
import json

import pytest

from fcl.contracts import ledger, vocab
from fcl.contracts.errors import BAD_REQUEST, LEDGER_MISMATCH, ContractError, FormatError
from fcl.runtime import manifest

MODEL = "HuggingFaceTB/SmolLM2-135M-Instruct"
HASH = "a" * 64


def _stamp(segment, seq, clock):
    return {"run_id": "r1", "segment": segment, "segment_seq": seq, "clock_id": clock}


def call(index, segment="task", seq=4, clock="clock-a", kind="generate", item=None, **over):
    backward = kind in ("train", "sleep")
    return {
        "row_type": "call",
        **_stamp(segment, seq, clock),
        "call_index": index,
        "item_or_piece_id": item,
        "call_kind": kind,
        "tokens_in_logical": 100,
        "tokens_in_uncached": 100,
        "tokens_cache_read": 0,
        "tokens_cache_write": 0,
        "tokens_out": 10,
        "context_limit": 8192,
        "wall_ms": 5,
        "tflop_est": 0.5,
        "n_forward": 1 if backward else None,
        "n_backward": 1 if backward else None,
        "retry_index": 0,
        "probe": False,
        "origin": None,
        "model_requested": MODEL,
        "model_responded": MODEL,
        "ext": None,
        **over,
    }


def segment(name="task", seq=4, clock="clock-a", wall_ms=100, n_inputs=1):
    return {
        "row_type": "segment",
        **_stamp(name, seq, clock),
        "wall_ms": wall_ms,
        "n_inputs": n_inputs,
        "opened_at": "2026-12-23T01:00:00.000Z",
        "closed_at": "2026-12-23T01:00:01.000Z",
    }


def state(piece, state_bytes, seq=2, clock="clock-a", segment_name="feed"):
    return {
        "row_type": "state",
        **_stamp(segment_name, seq, clock),
        "piece_id": piece,
        "state_bytes": state_bytes,
        "files": 1,
        "index_items": 2,
        "records": 3,
    }


def sample_run():
    """prep(1) → feed(2) → sleep(3) → task(4). 칸마다의 값은 test_fixed_table에 있다."""
    rows = [
        segment("prep", 1, wall_ms=1000, n_inputs=0),
        segment("feed", 2, wall_ms=200.25, n_inputs=3),
        segment("sleep", 3, wall_ms=300.5, n_inputs=0),
        segment("task", 4, wall_ms=4000, n_inputs=4),
        state("d1", 100),
        state("d2", 900),
        state("d3", 700),
    ]
    calls = []

    def add(**kwargs):
        calls.append(call(len(calls) + 1, **kwargs))

    add(segment="prep", seq=1, kind="train")
    add(segment="feed", seq=2, kind="embed", item="d1", tokens_in_logical=30, tokens_out=0)
    add(segment="feed", seq=2, kind="generate", item="d2", ext={"write_steps": 3, "load_ms": 1.5})
    add(segment="feed", seq=2, kind="tool", tokens_in_logical=0, tokens_out=0)
    add(segment="sleep", seq=3, kind="sleep", ext={"store_resident_bytes": 64})
    add(segment="sleep", seq=3, kind="train")
    add(kind="generate", item="q1")
    add(kind="generate", item="q1", retry_index=1)
    for item, retry in (("q2", 0), ("q2", 1), ("q3", 0)):
        for _ in range(5):
            add(kind="loglik", item=item, retry_index=retry)
    add(kind="generate", item="q4", probe=True)
    add(kind="loglik", item="q4", probe=True)
    add(kind="loglik", item="q4", probe=True)
    add(kind="hidden", item="q4")
    add(kind="embed", item="q4", tokens_in_logical=7, tokens_out=0)
    add(kind="tool", tokens_in_logical=0, tokens_out=0)
    add(kind="tool", tokens_in_logical=0, tokens_out=0)
    return rows + calls


def ledger_row(run_id="r1", status="OK", metrics=None, **over):
    fields = {
        "run_id": run_id,
        "phase": "P0-1",
        "layer": "S",
        "group": "transformer",
        "base": f"local:{MODEL}",
        "arm": "ctx-full",
        "world_hash": HASH,
        "tier": "near",
        "rendering": "obs",
        "status": status,
        "manifest_sha256": HASH,
        "result_sha256": None,
        "metrics": sample_run() if metrics is None else metrics,
        **over,
    }
    if fields["metrics"]:
        fields["metrics"] = [{**row, "run_id": run_id} for row in fields["metrics"]]
    return ledger.build_ledger_row(**fields)


def raises_code(code):
    return pytest.raises(ContractError, match=f"^{code}:")


# --- (1) 행의 schema --------------------------------------------------------------


def test_row_columns_are_the_contract_columns():
    stamp = {"row_type", "run_id", "segment", "segment_seq", "clock_id"}
    assert set(ledger.ROW_COLUMNS) == set(vocab.ROW_KINDS) == {"call", "segment", "state"}
    assert set(ledger.ROW_COLUMNS["call"]) == stamp | {
        "call_index", "item_or_piece_id", "call_kind", "tokens_in_logical", "tokens_in_uncached",
        "tokens_cache_read", "tokens_cache_write", "tokens_out", "context_limit", "wall_ms",
        "tflop_est", "n_forward", "n_backward", "retry_index", "probe", "origin",
        "model_requested", "model_responded", "ext",
    }  # fmt: skip
    assert set(ledger.ROW_COLUMNS["segment"]) == stamp | {
        "wall_ms", "n_inputs", "opened_at", "closed_at",
    }  # fmt: skip
    assert set(ledger.ROW_COLUMNS["state"]) == stamp | {
        "piece_id", "state_bytes", "files", "index_items", "records",
    }  # fmt: skip


def test_ledger_tsv_columns():
    per_segment = ("calls", "context_max", "tokens_in", "tokens_out", "wall_ms")
    expected = {
        "prev_row_sha256", "run_id", "phase", "layer", "group", "base", "arm", "world_hash",
        "tier", "rendering", "status", "state_bytes_end", "state_bytes_max", "tflop_total",
        "manifest_sha256", "result_sha256", "task_score", "task_answer_requests",
        *(f"{s}_{c}" for s in ("feed", "task", "sleep", "prep") for c in per_segment),
    }  # fmt: skip
    assert expected <= set(ledger.LEDGER_COLUMNS)


def test_statuses_and_run_id_match_the_run_manifest():
    assert ledger.RUN_STATUSES == manifest.STATUSES
    assert ledger.RUN_ID_PATTERN == manifest.RUN_ID_PATTERN


def test_the_sample_rows_are_valid_and_survive_a_round_trip():
    rows = sample_run()
    data = b"".join(ledger.encode_row(row) for row in rows)
    assert ledger.parse_metrics(data) == rows
    with pytest.raises(FormatError):
        ledger.parse_metrics(data[:-1])  # 쓰다 만 마지막 줄


@pytest.mark.parametrize(
    "row",
    [
        call(1, kind="chat"),
        call(1, tokens_out=-1),
        call(1, tokens_out=True),
        call(1, tokens_in_logical=1.0),
        call(1, wall_ms=float("nan")),
        call(1, tflop_est=float("inf")),
        call(0),
        call(1, segment="warmup"),
        call(1, model_requested="/abs/models/weights"),
        {**call(1), "note": "x"},
        {key: value for key, value in call(1).items() if key != "clock_id"},
        {key: value for key, value in segment().items() if key != "segment_seq"},
        {**state("d1", 1), "row_type": "other"},
        {**state("d1", 1), "piece_id": None},
    ],
)
def test_bad_rows_are_refused(row):
    with pytest.raises(FormatError):
        ledger.check_row(row)


@pytest.mark.parametrize("kind", ["train", "sleep", "generate"])
@pytest.mark.parametrize("column", ["n_forward", "n_backward", "tflop_est"])
def test_a_row_with_backward_needs_forward_backward_and_flops(kind, column):
    row = call(1, kind=kind, n_forward=2, n_backward=1, tflop_est=0.1)
    ledger.check_row(row)
    row[column] = None
    if kind == "generate" and column == "n_backward":
        ledger.check_row(row)  # backward 수가 없으면 backward가 섞였다고 할 근거가 없다
        return
    with pytest.raises(FormatError, match="backward"):
        ledger.check_row(row)


def test_a_call_without_backward_needs_none_of_them():
    ledger.check_row(call(1, n_forward=None, n_backward=None, tflop_est=None))
    ledger.check_row(call(1, n_forward=None, n_backward=0, tflop_est=None))


def test_learning_values_go_only_into_ext():
    extra = {
        "write_steps": 3, "optimizer_steps": 3, "loop_count": 2, "depth": 1, "case": "form",
        "store_resident_bytes": 10, "store_lowered_bytes": 0, "store_archived_bytes": 0,
        "store_moves_down": 1, "store_moves_up": 0, "load_ms": 2.5, "device_ms": 9,
    }  # fmt: skip
    ledger.check_row(call(1, ext=extra))
    ledger.check_row(call(1, ext=None))
    for bad in ({"learning_rate": 1}, {"case": "easy"}, {"write_steps": -1}):
        with pytest.raises(FormatError):
            ledger.check_row(call(1, ext=bad))
    with pytest.raises(FormatError):
        ledger.check_row({**call(1), "write_steps": 3})


ACCOUNT_NAMES = (
    "balance", "quota", "credit", "limit_pct", "quota_used", "weekly_limit_pct",
    "account_balance_usd", "credits_left", "usage_pct", "rate_limit_remaining", "plan",
    "plan_tier", "subscription_type",
)  # fmt: skip


@pytest.mark.parametrize("name", ACCOUNT_NAMES)
def test_account_derived_column_names_are_refused(name):
    for row in (call(1), segment(), state("d1", 1)):
        with pytest.raises(FormatError, match="account-derived"):
            ledger.check_row({**row, name: 1})
    with pytest.raises(FormatError, match="account-derived"):
        ledger.check_row(call(1, ext={name: 1}))
    with pytest.raises(FormatError, match="account-derived"):
        ledger.check_ledger_row({"prev_row_sha256": HASH, **ledger_row(), name: 1})


def test_no_declared_column_reads_as_an_account_value():
    names = [*ledger.LEDGER_COLUMNS, *ledger.EXT_FIELDS]
    names += [name for columns in ledger.ROW_COLUMNS.values() for name in columns]
    assert [name for name in names if ledger.account_like(name)] == []


# --- (3) 다섯 값 ------------------------------------------------------------------


def test_a_feed_segment_without_calls_still_has_its_wall():
    """`base`, `ctx-full`은 투입 때 모델을 부르지 않는다."""
    rows = [
        segment("feed", 1, wall_ms=12.5, n_inputs=3),
        segment("task", 2, wall_ms=40),
        call(1, seq=2, item="q1"),
    ]
    values = ledger.five_values(rows)
    assert values["feed"]["wall_ms"] == 12.5
    assert values["feed"]["model_ops"] == 0
    assert values["feed"]["tokens_total"] == 0
    assert values["feed"]["context_max"] is None
    assert values["task"]["wall_ms"] == 40  # call의 wall(5)이 아니라 segment 행의 값
    assert values["sleep"] is None and values["prep"] is None


@pytest.mark.parametrize("missing", ["feed", "task"])
def test_a_segment_without_its_segment_row_is_a_mismatch(missing):
    rows = [segment("feed", 1), segment("task", 2), call(1, seq=2, item="q1")]
    rows = [r for r in rows if not (r["row_type"] == "segment" and r["segment"] == missing)]
    with raises_code(LEDGER_MISMATCH):
        ledger.five_values(rows)


def test_calls_that_point_at_no_segment_row_are_a_mismatch():
    for row in (call(1, seq=9), state("d1", 1, seq=9), call(1, clock="clock-z")):
        with raises_code(LEDGER_MISMATCH):
            ledger.check_metrics([segment(), row])
    with raises_code(LEDGER_MISMATCH):  # 같은 번호의 구간인데 이름이 다르다
        ledger.check_metrics([segment(), call(1, segment="feed")])
    with raises_code(LEDGER_MISMATCH):
        ledger.check_metrics([segment(), segment()])
    with raises_code(LEDGER_MISMATCH):
        ledger.check_metrics([segment(), {**call(1), "run_id": "r2"}])


def test_achievement_comes_only_from_the_result_record():
    assert ledger.five_values(sample_run())["achievement"] == "채점 전"
    record = {
        "by_task_type": {
            "combine": {"correct": 1, "total": 4},
            "recall": {"correct": 3, "total": 4},
        },
        "other": "ignored",
    }
    scores = ledger.five_values(sample_run(), result=record)["achievement"]
    assert scores == {
        "recall": {"correct": 3, "total": 4, "rate": 0.75},
        "combine": {"correct": 1, "total": 4, "rate": 0.25},
    }
    for bad in ({}, {"by_task_type": {"guess": {"correct": 1, "total": 1}}},
                {"by_task_type": {"recall": {"correct": 2, "total": 1}}},
                {"by_task_type": {"recall": 1}}):  # fmt: skip
        with pytest.raises(FormatError):
            ledger.achievement(bad)


def test_a_huge_call_index_is_only_a_mismatch():
    with raises_code(LEDGER_MISMATCH):
        ledger.check_metrics([segment(), call(1), call(10**15)])


def test_context_length_statistics():
    rows = [segment("feed", 1), segment("task", 2)]
    rows += [call(n, seq=2, item=f"q{n}", tokens_in_logical=n * 100) for n in range(1, 21)]
    task = ledger.five_values(rows)["task"]
    assert task["context_max"] == 2000
    assert task["context_p50"] == 1000  # 20개 가운데 10번째
    assert task["context_p95"] == 1900  # 19번째
    assert task["context_limit_ratio_max"] == 2000 / 8192
    assert task["tokens_in"] == 21000
    assert task["tokens_total"] == 21200
    assert ledger.percentile([], 50) is None
    assert ledger.percentile([7], 95) == 7


# --- (4) 집계표 --------------------------------------------------------------------


def test_fixed_table():
    values = ledger.five_values(sample_run())
    columns = (
        "model_ops", "embed_calls", "tool_calls", "tokens_in", "tokens_out", "embed_tokens_in",
        "wall_ms", "n_inputs",
    )  # fmt: skip
    table = {name: tuple(values[name][column] for column in columns) for name in
             ("feed", "task", "sleep", "prep")}  # fmt: skip
    assert table == {
        # feed는 Sleep(2건, 300.5 ms)을 포함한다
        "feed": (3, 1, 1, 300, 30, 30, 500.75, 3),
        # generate 2 + loglik 15 + probe 3 + hidden 1
        "task": (21, 1, 2, 2100, 210, 7, 4000, 4),
        "sleep": (2, 0, 0, 200, 20, 0, 300.5, 0),
        "prep": (1, 0, 0, 100, 10, 0, 1000, 0),
    }
    assert values["model_ops"] == 25  # prep 1 + feed 3 + task 21 (sleep은 feed에 이미 있다)
    # q1 생성 2건(재질문 포함) + (q2, 0), (q2, 1), (q3, 0)의 후보 묶음 3건. probe는 뺀다
    assert values["answer_requests"] == 5
    assert values["task"]["answer_requests"] == 5
    assert values["feed"]["answer_requests"] is None


def test_the_same_item_asked_after_a_restart_is_another_request():
    rows = [segment("task", 1, "clock-a"), segment("task", 1, "clock-b")]
    rows += [
        call(n + 1, seq=1, clock=clock, kind="loglik", item="q1")
        for n, clock in enumerate(("clock-a", "clock-a", "clock-b", "clock-b"))
    ]
    values = ledger.five_values(rows, required_segments=("task",))
    assert (values["model_ops"], values["answer_requests"]) == (4, 2)


def test_a_task_loglik_row_needs_its_item():
    with raises_code(LEDGER_MISMATCH):
        ledger.five_values([segment(), call(1, kind="loglik")], required_segments=())


def test_report_carries_both_numbers_side_by_side():
    report = ledger.report_totals(sample_run())
    assert (report["model_ops"], report["answer_requests"]) == (25, 5)
    assert report["rows"] == {"call": 30, "segment": 4, "state": 3}
    assert (report["state_bytes_end"], report["state_bytes_max"]) == (700, 900)
    assert report["tflop_total"] == 12.5  # 모델 연산 25건 × 0.5
    ledger.check_report(sample_run(), json.loads(json.dumps(report)))


def test_deleting_any_row_is_caught():
    rows = sample_run()
    report = ledger.report_totals(rows)
    for index in range(len(rows)):
        with raises_code(LEDGER_MISMATCH):
            ledger.check_report(rows[:index] + rows[index + 1 :], report)


def test_adding_a_copy_of_a_row_is_caught():
    rows = sample_run()
    report = ledger.report_totals(rows)
    for row in rows:
        with raises_code(LEDGER_MISMATCH):
            ledger.check_report([*rows, row], report)


def test_changing_any_number_is_caught():
    rows = sample_run()
    report = ledger.report_totals(rows)
    changed = 0
    for index, row in enumerate(rows):
        spots = [(None, name) for name in row] + [("ext", key) for key in row.get("ext") or {}]
        for outer, name in spots:
            value = row[outer][name] if outer else row[name]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            copied = copy.deepcopy(rows)
            (copied[index][outer] if outer else copied[index])[name] = value + 1
            with raises_code(LEDGER_MISMATCH):
                ledger.check_report(copied, report)
            changed += 1
    assert changed > 200


def test_changing_a_number_in_the_file_or_in_the_report_is_caught():
    rows = sample_run()
    report = ledger.report_totals(rows)
    data = b"".join(ledger.encode_row(row) for row in rows)
    tampered = data.replace(b'"tokens_out":10', b'"tokens_out":11', 1)
    assert tampered != data
    with raises_code(LEDGER_MISMATCH):
        ledger.check_report(ledger.parse_metrics(tampered), report)
    for path in (("model_ops",), ("task", "wall_ms"), ("feed", "model_ops")):
        wrong = copy.deepcopy(report)
        target = wrong
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] += 1
        with raises_code(LEDGER_MISMATCH):
            ledger.check_report(rows, wrong)
    with raises_code(LEDGER_MISMATCH):
        ledger.check_report(rows, {k: v for k, v in report.items() if k != "answer_requests"})


def test_a_gap_in_call_index_is_caught_without_a_report():
    rows = sample_run()
    del rows[[r.get("call_index") for r in rows].index(9)]
    with pytest.raises(ContractError, match=r"LEDGER_MISMATCH: .*\[9\]"):
        ledger.five_values(rows)


# --- (2) ledger.tsv ----------------------------------------------------------------


def three_runs():
    data = b""
    for run_id, status in (("r1", "OK"), ("r2", "INVALID"), ("r3", "FAILED")):
        data = ledger.append_ledger(data, ledger_row(run_id, status))
    return data


def test_the_ledger_row_is_computed_from_the_metrics():
    row = ledger_row(result={"by_task_type": {"recall": {"correct": 2, "total": 3}}})
    assert row["feed_calls"] == 3 and row["task_calls"] == 21
    assert row["sleep_calls"] == 2 and row["prep_calls"] == 1
    assert row["task_answer_requests"] == 5
    assert row["feed_wall_ms"] == 500.75 and row["task_wall_ms"] == 4000
    assert row["task_tokens_in"] == 2100 and row["task_context_max"] == 100
    assert (row["state_bytes_end"], row["state_bytes_max"], row["tflop_total"]) == (700, 900, 12.5)
    assert row["task_score"] == "recall=2/3"
    assert ledger_row()["task_score"] == "채점 전"
    assert "prev_row_sha256" not in row


def test_invalid_and_failed_rows_stay():
    rows = ledger.verify_ledger(three_runs())
    assert [(r["run_id"], r["status"]) for r in rows] == [
        ("r1", "OK"), ("r2", "INVALID"), ("r3", "FAILED"),
    ]  # fmt: skip
    assert rows[1]["task_score"] is None  # INVALID에는 점수가 없다
    assert rows[1]["task_calls"] == 21


@pytest.mark.parametrize("status", ["INVALID", "FAILED"])
def test_a_run_with_a_broken_ledger_still_gets_a_row(status):
    broken = [r for r in sample_run() if r["row_type"] != "segment"]
    for metrics in (broken, []):
        row = ledger_row(status=status, metrics=metrics)
        assert row["status"] == status
        assert row["task_wall_ms"] is None and row["task_score"] is None
        ledger.verify_ledger(ledger.append_ledger(b"", row))
    for metrics in (broken, []):
        with raises_code(LEDGER_MISMATCH):
            ledger_row(status="OK", metrics=metrics)


def test_chain_and_round_trip():
    data = three_runs()
    header, first, second, third = data[:-1].split(b"\n")
    assert header.split(b"\t") == [name.encode() for name in ledger.LEDGER_COLUMNS]
    rows = ledger.verify_ledger(data)
    assert rows[0]["prev_row_sha256"] == hashlib.sha256(header).hexdigest()
    assert rows[1]["prev_row_sha256"] == hashlib.sha256(first).hexdigest()
    assert rows[2]["prev_row_sha256"] == hashlib.sha256(second).hexdigest()
    assert ledger.ledger_head(data) == hashlib.sha256(third).hexdigest()
    assert {k: v for k, v in rows[0].items() if k != "prev_row_sha256"} == ledger_row()


def test_appending_keeps_every_earlier_byte():
    data = b""
    for run_id in ("r1", "r2", "r3"):
        longer = ledger.append_ledger(data, ledger_row(run_id))
        assert longer.startswith(data) and len(longer) > len(data)
        data = longer


def _lines(data):
    return data[:-1].split(b"\n")


def _join(lines):
    return b"".join(line + b"\n" for line in lines)


def test_editing_or_removing_a_middle_line_is_caught():
    header, first, second, third = _lines(three_runs())
    edited = second.replace(b"INVALID", b"OK")
    assert edited != second
    for lines in (
        [header, first, edited, third],
        [header, first, third],
        [header, second, third],
        [header, second, first, third],
        [header, first, second, second, third],
        [header.replace(b"run_id", b"run"), first, second, third],
    ):
        with raises_code(LEDGER_MISMATCH):
            ledger.verify_ledger(_join(lines))
        with raises_code(LEDGER_MISMATCH):
            ledger.append_ledger(_join(lines), ledger_row("r9"))
    with raises_code(LEDGER_MISMATCH):
        ledger.verify_ledger(three_runs()[:-1])


def test_a_cut_tail_is_caught_with_the_recorded_head():
    data = three_runs()
    head = ledger.ledger_head(data)
    ledger.verify_ledger(data, expected_head=head)
    with raises_code(LEDGER_MISMATCH):
        ledger.verify_ledger(_join(_lines(data)[:-1]), expected_head=head)


def test_a_run_appears_once_and_prev_is_set_by_the_ledger():
    data = three_runs()
    with raises_code(LEDGER_MISMATCH):
        ledger.append_ledger(data, ledger_row("r2"))
    with raises_code(BAD_REQUEST):
        ledger.append_ledger(data, {"prev_row_sha256": HASH, **ledger_row("r4")})
    with raises_code(BAD_REQUEST):
        ledger.append_ledger(data, {**ledger_row("r4"), "status": "DONE"})
    with raises_code(BAD_REQUEST):
        ledger.append_ledger(data, {**ledger_row("r4"), "base": "local:/abs/weights"})


def test_appending_to_a_file(tmp_path):
    path = tmp_path / "ledger.tsv"
    ledger.append_ledger_file(path, ledger_row("r1"))
    before = path.read_bytes()
    ledger.append_ledger_file(path, ledger_row("r2", "FAILED"))
    assert path.read_bytes().startswith(before)
    assert [row["run_id"] for row in ledger.verify_ledger(path.read_bytes())] == ["r1", "r2"]
    after = path.read_bytes()
    with raises_code(LEDGER_MISMATCH):
        ledger.append_ledger_file(path, ledger_row("r1"))
    assert path.read_bytes() == after


# --- (5) FLOPs ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "name, constants, tflop",
    [
        ("135M", (30, 576, 106.2e6, 28.3e6), 3.3),
        ("360M", (32, 960, 314.6e6, 47.2e6), 7.7),
    ],
)
def test_flops_match_the_table_of_section_5_9(name, constants, tflop):
    shape = ledger.ModelShape(*constants)
    assert ledger.MODEL_SHAPES[f"HuggingFaceTB/SmolLM2-{name}-Instruct"] == shape
    assert round(ledger.estimate_tflop(shape, 7163, 40), 1) == tflop


def test_flops_refuse_impossible_counts():
    shape = ledger.MODEL_SHAPES[MODEL]
    for args in ((1, 1, 0), (-1, 1, 1), (1, -1, 1)):
        with pytest.raises(ValueError):
            ledger.estimate_tflop(shape, *args)

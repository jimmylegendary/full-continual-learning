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


TOOL = {"tool": "read_file", "argument_bytes": 3, "result_bytes": 0, "denied": False}


def call(index, segment="task", seq=4, clock="clock-a", kind="generate", item=None, **over):
    backward = kind in ("train", "sleep")
    if kind == "tool":  # 도구 호출의 token 칸은 0이고 내역은 ext에 있다
        over = {"tokens_in_logical": 0, "tokens_in_uncached": 0, "tokens_out": 0, "ext": TOOL,
                **over}  # fmt: skip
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


def segment(name="task", seq=4, clock="clock-a", wall_ms=100, n_inputs=1, tier="near"):
    return {
        "row_type": "segment",
        **_stamp(name, seq, clock),
        "tier": None if name == "prep" else tier,
        "wall_ms": wall_ms,
        "n_inputs": n_inputs,
        "opened_at": "2026-12-23T01:00:00.000Z",
        "closed_at": "2026-12-23T01:00:01.000Z",
    }


def state(index, state_bytes, seq=2, clock="clock-a", segment_name="feed"):
    """`index`번째 입력(조각 d<index>)을 넣은 뒤의 크기. None이면 입력이 아닌 것의 뒤다."""
    return {
        "row_type": "state",
        **_stamp(segment_name, seq, clock),
        "input_index": index,
        "root_id": None if index is None else "b" * 64,
        "piece_id": None if index is None else f"d{index}",
        "state_bytes": state_bytes,
        "files": 1,
        "index_items": 2,
        "records": 3,
        "summary_tokens": 4,
        "store_bytes": {"resident": 5, "lowered": 6, "archived": 7},
    }


def store(seq=2, clock="clock-a", segment_name="feed", moved_bytes=64):
    return {
        "row_type": "store",
        **_stamp(segment_name, seq, clock),
        "source": "resident",
        "target": "lowered",
        "moved_bytes": moved_bytes,
        "wall_ms": 1.5,
    }


def write(seq=2, clock="clock-a", segment_name="feed", call_kind="train", steps=3):
    return {
        "row_type": "write",
        **_stamp(segment_name, seq, clock),
        "call_kind": call_kind,
        "steps": steps,
    }


def sample_run():
    """prep(1) → feed(2) → sleep(3) → task(4), 칸은 near. 구간의 값은 test_fixed_table에 있다."""
    rows = [
        segment("prep", 1, wall_ms=1000, n_inputs=0),
        segment("feed", 2, wall_ms=200.25, n_inputs=3),
        segment("sleep", 3, wall_ms=300.5, n_inputs=0),
        segment("task", 4, wall_ms=4000, n_inputs=4),
        state(1, 100),
        state(2, 900),
        state(3, 700),
        write(steps=3),
        write(3, segment_name="sleep", call_kind="sleep", steps=2),
        store(moved_bytes=64),
        store(moved_bytes=32),
        store(3, segment_name="sleep", moved_bytes=16),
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
    return sorted(rows + calls, key=lambda row: (row["segment_seq"], row["row_type"] == "segment"))


def two_tier_run():
    """in과 near를 이은 run. 손으로 센 값은 IN, NEAR, NEAR_CUMULATIVE, BOTH에 있다."""
    rows = [
        segment("prep", 1, wall_ms=1000, n_inputs=0),
        segment("feed", 2, wall_ms=10.5, n_inputs=2, tier="in"),
        segment("task", 3, wall_ms=40, n_inputs=2, tier="in"),
        segment("feed", 4, wall_ms=20.25, n_inputs=1, tier="near"),
        segment("sleep", 5, wall_ms=5.5, n_inputs=0, tier="near"),
        segment("task", 6, wall_ms=60, n_inputs=2, tier="near"),
        state(1, 100, seq=2),
        state(2, 150, seq=2),
        state(1, 400, seq=4),
        state(None, 350, seq=5, segment_name="sleep"),
    ]

    def add(name, seq, kind, tokens_in, tokens_out, item=None):
        index = sum(row["row_type"] == "call" for row in rows) + 1
        rows.append(
            call(index, name, seq, kind=kind, item=item, tokens_in_logical=tokens_in,
                 tokens_in_uncached=tokens_in, tokens_out=tokens_out)
        )  # fmt: skip

    add("prep", 1, "train", 100, 10)
    add("feed", 2, "generate", 50, 5, "d1")
    add("feed", 2, "embed", 30, 0, "d2")
    add("task", 3, "generate", 200, 10, "q1")
    add("task", 3, "generate", 300, 10, "q2")
    add("feed", 4, "generate", 70, 7, "d1")
    add("feed", 4, "tool", 0, 0)
    add("sleep", 5, "sleep", 500, 0)
    add("task", 6, "loglik", 900, 1, "q1")
    add("task", 6, "loglik", 900, 1, "q1")
    add("task", 6, "generate", 1000, 10, "q3")
    add("task", 6, "tool", 0, 0)
    return sorted(rows, key=lambda row: (row["segment_seq"], row["row_type"] == "segment"))


def ledger_row(run_id="r1", status="OK", metrics=None, **over):
    fields = {
        "run_id": run_id,
        "phase": "P0-1",
        "layer": "S",
        "group": "transformer",
        "base": f"local:{MODEL}",
        "arm": "ctx-full",
        "world_hash": HASH,
        "rendering": "obs",
        "status": status,
        "manifest_sha256": HASH,
        "metrics_sha256": HASH,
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
    assert tuple(ledger.ROW_COLUMNS) == vocab.ROW_KINDS
    assert set(vocab.ROW_KINDS) == {"call", "segment", "state", "store", "write"}
    assert set(ledger.ROW_COLUMNS["call"]) == stamp | {
        "call_index", "item_or_piece_id", "call_kind", "tokens_in_logical", "tokens_in_uncached",
        "tokens_cache_read", "tokens_cache_write", "tokens_out", "context_limit", "wall_ms",
        "tflop_est", "n_forward", "n_backward", "retry_index", "probe", "origin",
        "model_requested", "model_responded", "ext",
    }  # fmt: skip
    assert set(ledger.ROW_COLUMNS["segment"]) == stamp | {
        "tier", "wall_ms", "n_inputs", "opened_at", "closed_at",
    }  # fmt: skip
    assert set(ledger.ROW_COLUMNS["state"]) == stamp | {
        "input_index", "root_id", "piece_id", "state_bytes", "files", "index_items", "records",
        "summary_tokens", "store_bytes",
    }  # fmt: skip
    assert set(ledger.ROW_COLUMNS["store"]) == stamp | {
        "source", "target", "moved_bytes", "wall_ms",
    }  # fmt: skip
    assert set(ledger.ROW_COLUMNS["write"]) == stamp | {"call_kind", "steps"}


def test_ledger_tsv_columns():
    per_segment = ("calls", "context_max", "tokens_in", "tokens_out", "wall_ms")
    expected = {
        "prev_row_sha256", "run_id", "phase", "layer", "group", "base", "arm", "world_hash",
        "tiers", "rendering", "status", "state_bytes_end", "state_bytes_max", "tflop_total",
        "manifest_sha256", "metrics_sha256", "result_sha256", "task_score",
        "task_answer_requests",
        *(f"{s}_{c}" for s in ("feed", "task", "sleep", "prep") for c in per_segment),
    }  # fmt: skip
    assert expected <= set(ledger.LEDGER_COLUMNS)
    assert "tier" not in ledger.LEDGER_COLUMNS


def test_statuses_and_run_id_match_the_run_manifest():
    assert ledger.RUN_STATUSES == manifest.STATUSES
    assert ledger.RUN_ID_PATTERN == manifest.RUN_ID_PATTERN == vocab.RUN_ID_PATTERN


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
        {**state(1, 1), "row_type": "other"},
        # 준비 구간에는 칸이 없고 나머지 구간에는 꼭 있다
        *({**segment(name), "tier": None} for name in ("feed", "sleep", "task")),
        {**segment("prep"), "tier": "in"},
        {**segment(), "tier": "over4"},
        {key: value for key, value in segment().items() if key != "tier"},
        # 투입 구간의 state 행은 어느 입력인지 적고, 그 밖의 구간에서는 순번이 없다
        {**state(1, 1), "input_index": None},
        {**state(1, 1), "input_index": 0},
        {**state(1, 1), "root_id": None},
        {**state(1, 1), "root_id": "d1"},
        {**state(1, 1), "input_index": None, "root_id": None},  # piece_id만 있다
        {**state(1, 1), "input_index": None, "piece_id": None},  # root_id만 있다
        state(1, 1, segment_name="sleep"),
        {**state(1, 1), "store_bytes": {"resident": 1}},
        {**state(1, 1), "summary_tokens": -1},
        {**store(), "source": "disk"},
        {**store(), "moved_bytes": 1.5},
        {**write(), "call_kind": "generate"},
        {**write(), "steps": -1},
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


def test_good_rows_of_every_kind():
    for row in (
        *(segment(name) for name in vocab.SEGMENTS),
        *(segment(tier=tier) for tier in vocab.TIERS),
        {**state(1, 1), "piece_id": None, "store_bytes": None},  # 세계의 조각이 아닌 입력
        *(state(None, 1, segment_name=name) for name in ("sleep", "task", "prep")),
        state(None, 1),  # 투입 구간에서 입력 하나의 것이 아닌 크기: 셋 다 null이다
        *({**store(), "source": "archived", "target": layer} for layer in vocab.STORE_LAYERS),
        *(write(call_kind=kind) for kind in ("train", "sleep")),
        call(1, kind="tool", ext={**TOOL, "denied": True}),
    ):
        ledger.check_row(row)


TOKEN_COLUMNS = (
    "tokens_in_logical", "tokens_in_uncached", "tokens_cache_read", "tokens_cache_write",
    "tokens_out",
)  # fmt: skip


@pytest.mark.parametrize(
    "change",
    [
        *({name: value} for name in TOKEN_COLUMNS for value in (1, 22)),
        *({name: None} for name in TOKEN_COLUMNS[1:4]),  # 모름이 아니라 0이다
        {"ext": None},
        *({"ext": {k: v for k, v in TOOL.items() if k != name}} for name in TOOL),
    ],
)
def test_a_tool_row_has_no_tokens_and_says_what_was_called(change):
    ledger.check_row(call(1, kind="tool"))
    with raises_code(BAD_REQUEST):
        ledger.check_row(call(1, kind="tool", **change))


def test_a_call_without_backward_needs_none_of_them():
    ledger.check_row(call(1, n_forward=None, n_backward=None, tflop_est=None))
    ledger.check_row(call(1, n_forward=None, n_backward=0, tflop_est=None))


# `encode_row(call(1, item="q1"))`를 손으로 쓴 것: key는 정렬하고 빈칸이 없다
ENCODED_CALL = (
    '{"call_index":1,"call_kind":"generate","clock_id":"clock-a","context_limit":8192,'
    '"ext":null,"item_or_piece_id":"q1",'
    '"model_requested":"HuggingFaceTB/SmolLM2-135M-Instruct",'
    '"model_responded":"HuggingFaceTB/SmolLM2-135M-Instruct",'
    '"n_backward":null,"n_forward":null,"origin":null,"probe":false,"retry_index":0,'
    '"row_type":"call","run_id":"r1","segment":"task","segment_seq":4,"tflop_est":0.5,'
    '"tokens_cache_read":0,"tokens_cache_write":0,"tokens_in_logical":100,'
    '"tokens_in_uncached":100,"tokens_out":10,"wall_ms":5}\n'
).encode()


def test_the_ask_index_is_an_optional_place_of_a_task_call():
    assert ledger.encode_row(call(1, item="q1")) == ENCODED_CALL
    # 두 형식을 모두 읽는다
    named = ENCODED_CALL.replace(b'{"call_index"', b'{"ask_index":2,"call_index"')
    assert ledger.parse_metrics(ENCODED_CALL) == [call(1, item="q1")]
    assert ledger.parse_metrics(named) == [call(1, item="q1", ask_index=2)]
    assert ledger.encode_row(call(1, item="q1", ask_index=2)) == named
    for kind in vocab.CALL_KINDS:
        ledger.check_row(call(1, kind=kind, item="q1", ask_index=1))
    assert "ask_index" not in ledger.ROW_COLUMNS["call"]


@pytest.mark.parametrize("value", [0, -1, "1", True, None, 1.0])
def test_a_bad_ask_index_is_refused(value):
    ledger.check_row(call(1, item="q1", ask_index=1))
    with raises_code(BAD_REQUEST):
        ledger.check_row(call(1, item="q1", ask_index=value))


@pytest.mark.parametrize("name", ["feed", "sleep", "prep"])
def test_only_a_task_call_has_an_ask_index(name):
    ledger.check_row(call(1, segment=name, seq=2, item="q1"))
    with raises_code(BAD_REQUEST):
        ledger.check_row(call(1, segment=name, seq=2, item="q1", ask_index=1))


def test_forward_context_lengths_are_optional_and_only_for_autograd():
    for kind in ("train", "sleep"):
        legacy = call(1, kind=kind, n_forward=3)
        ledger.check_row(legacy)
        ledger.check_row({**legacy, "forward_context_tokens": [2, 1, 3]})
    assert "forward_context_tokens" not in ledger.ROW_COLUMNS["call"]
    ledger.check_row(call(1, kind="train", n_forward=0, forward_context_tokens=[]))
    malformed = [None, 96, [96, 96], [96, 96, 96, 96], [0, 1, 2], [-1, 1, 2],
                 [True, 1, 2], [1.0, 1, 2], ["1", 1, 2]]  # fmt: skip
    for lengths in malformed:
        with raises_code(BAD_REQUEST):
            ledger.check_row({**legacy, "forward_context_tokens": lengths})
    for kind in set(vocab.CALL_KINDS) - {"train", "sleep"}:
        with raises_code(BAD_REQUEST):
            ledger.check_row(call(1, kind=kind, item="q1", n_forward=1, forward_context_tokens=[96]))
    with raises_code(BAD_REQUEST):
        ledger.check_row({**segment(), "forward_context_tokens": [96]})


@pytest.mark.parametrize("row", [segment(), state(None, 1, segment_name="task"),
                                 store(4, segment_name="task"), write(4, segment_name="task")])
def test_the_other_rows_have_no_ask_index(row):
    ledger.check_row(row)
    with raises_code(BAD_REQUEST):
        ledger.check_row({**row, "ask_index": 1})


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
    for row in (call(1), segment(), state(1, 1), store(), write()):
        with pytest.raises(FormatError, match="account-derived"):
            ledger.check_row({**row, name: 1})
    with pytest.raises(FormatError, match="account-derived"):
        ledger.check_row(call(1, ext={name: 1}))
    with pytest.raises(FormatError, match="account-derived"):
        ledger.check_ledger_row({"prev_row_sha256": HASH, **ledger_row(), name: 1})


def test_no_declared_column_reads_as_an_account_value():
    names = [*ledger.LEDGER_COLUMNS, *ledger.EXT_FIELDS]
    names += [name for columns in ledger.ROW_COLUMNS.values() for name in columns]
    names += vocab.STORE_LAYERS
    assert [name for name in names if ledger.account_like(name)] == []


# --- (3) 다섯 값 ------------------------------------------------------------------


def test_a_feed_segment_without_calls_still_has_its_wall():
    """`base`, `ctx-full`은 투입 때 모델을 부르지 않는다."""
    rows = [
        *(state(index, 0, seq=1) for index in (1, 2, 3)),
        segment("feed", 1, wall_ms=12.5, n_inputs=3),
        call(1, seq=2, item="q1"),
        segment("task", 2, wall_ms=40),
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
    rows = [segment("feed", 1, n_inputs=0), call(1, seq=2, item="q1"), segment("task", 2)]
    ledger.five_values(rows)
    rows = [r for r in rows if not (r["row_type"] == "segment" and r["segment"] == missing)]
    with raises_code(LEDGER_MISMATCH):
        ledger.five_values(rows)


def test_calls_that_point_at_no_segment_row_are_a_mismatch():
    strays = (call(1, seq=9), state(1, 1, seq=9), store(9), write(9), call(1, clock="clock-z"))
    for row in strays:
        with raises_code(LEDGER_MISMATCH):
            ledger.check_metrics([segment(), row])
    with raises_code(LEDGER_MISMATCH):  # 같은 번호의 구간인데 이름이 다르다
        ledger.check_metrics([segment(), call(1, segment="feed")])
    with raises_code(LEDGER_MISMATCH):
        ledger.check_metrics([segment(), segment()])
    with raises_code(LEDGER_MISMATCH):
        ledger.check_metrics([segment(), {**call(1), "run_id": "r2"}])


def test_achievement_is_empty_until_a_result_record_is_given():
    """채점 결과를 읽는 시험은 실제 채점기를 쓰는 test_run_ledger.py에 있다."""
    assert ledger.five_values(sample_run())["achievement"] == "채점 전"
    for bad in ({}, {"by_task_type": {"recall": {"correct": 1, "total": 1}}}):
        with pytest.raises(FormatError):
            ledger.achievement(bad)


def test_a_huge_count_is_only_a_mismatch():
    with raises_code(LEDGER_MISMATCH):
        ledger.check_metrics([segment(), call(1), call(10**15)])
    with raises_code(LEDGER_MISMATCH):
        ledger.five_values([state(1, 1, seq=1), segment("feed", 1, n_inputs=10**15), segment("task", 2)])


def test_context_length_statistics():
    rows = [
        segment("feed", 1, n_inputs=0),
        *(call(n, seq=2, item=f"q{n}", tokens_in_logical=n * 100) for n in range(1, 21)),
        segment("task", 2),
    ]
    task = ledger.five_values(rows)["task"]
    assert task["context_max"] == 2000
    assert task["context_p50"] == 1000  # 20개 가운데 10번째
    assert task["context_p95"] == 1900  # 19번째
    assert task["context_limit_ratio_max"] == 2000 / 8192
    assert task["tokens_in"] == 21000
    assert task["tokens_total"] == 21200
    assert ledger.percentile([], 50) is None
    assert ledger.percentile([7], 95) == 7


@pytest.mark.parametrize(("lengths", "batches", "expected"), [
    pytest.param([96, 96, 96], 1, (96, 96, 96, 288), id="three-forwards"),
    pytest.param(list(range(5, 101, 5)), 2, (100, 50, 95, 2100), id="twenty-mixed-forwards"),
])  # fmt: skip
def test_autograd_context_uses_each_forward(lengths, batches, expected):
    max_length, _, _, tokens = expected
    trained = call(
        1, "feed", 1, kind="train", n_forward=len(lengths), context_limit=200,
        tokens_in_logical=batches * sum(lengths), tokens_out=0, forward_context_tokens=lengths,
    )  # fmt: skip
    tail = [segment("feed", 1, n_inputs=0), segment("task", 2)]
    rows = [trained, *tail]
    feed = ledger.five_values(rows)["feed"]
    assert (feed["context_max"], feed["context_p50"], feed["context_p95"], feed["tokens_in"]) == expected
    assert feed["context_limit_ratio_max"] == max_length / 200
    assert feed["tokens_total"] == tokens
    ledger_line = ledger_row(metrics=rows)
    assert (ledger_line["feed_context_max"], ledger_line["feed_tokens_in"]) == (max_length, tokens)
    # Legacy blocks carry only the aggregate input.
    legacy = {name: value for name, value in trained.items() if name != "forward_context_tokens"}
    old = ledger.five_values([legacy, *tail])["feed"]
    assert (old["context_max"], old["context_p50"], old["context_p95"], old["tokens_in"]) == (tokens,) * 4


# --- 칸의 순서와 완전성 ----------------------------------------------------------------


def test_tiers_never_get_smaller_in_the_file():
    bigger = [segment("feed", 1, tier="near", n_inputs=0), segment("task", 2, tier="near")]
    for later in (
        segment("feed", 3, tier="in", n_inputs=0),
        segment("task", 3, tier="in"),
        segment("task", 1, "clock-b", tier="in"),  # 다시 시작한 프로세스의 구간
    ):
        with raises_code(LEDGER_MISMATCH):
            ledger.check_metrics([*bigger, later])
    # 준비 구간에는 칸이 없으므로 순서를 끊지 않는다
    ledger.check_metrics([*bigger, segment("prep", 1, "clock-b"), segment("task", 2, "clock-b")])


def _in_tier():
    return [segment("feed", 1, n_inputs=0, tier="in"), segment("task", 2, tier="in")]


def _fed(n_inputs, *indexes):
    """입력 `n_inputs`개를 센 투입 구간과, 순번이 `indexes`인 state 행. None은 끝의 크기다."""
    return [
        *(state(index, 1, seq=1) for index in indexes),
        segment("feed", 1, n_inputs=n_inputs), segment("task", 2),
    ]


INCOMPLETE = {
    "empty": [],
    "only prep": [segment("prep", 1)],
    "only task": [segment()],
    "only feed": [segment("feed", 1, n_inputs=0)],
    "a tier asked without its own feed": [*_in_tier(), segment("task", 3)],
    "a sleep is not a feed": [*_in_tier(), segment("sleep", 3), segment("task", 4)],
    "fed only after the task": [segment("task", 1), segment("feed", 2, n_inputs=0)],
    "a tier fed but not asked": [*_in_tier(), segment("feed", 3, n_inputs=0)],
    "a tier with only a sleep": [*_in_tier(), segment("sleep", 3)],
    "no state row": _fed(1),
    "a state row too few": _fed(3, 1, 2),
    "a state row too many": _fed(1, 1, 2),
    "a gap in the index": _fed(2, 1, 3),
    "an index that starts at 2": _fed(1, 2),
    "an index twice": _fed(2, 1, 1),
    "indexes out of order": _fed(2, 2, 1),
    # 입력 하나의 것이 아닌 크기는 빠지거나 뒤섞인 입력의 행을 메우지 않는다
    "only the size after the feed": _fed(1, None),
    "a state row too few and the size after": _fed(3, 1, 2, None),
    "a state row too many and the size after": _fed(1, 1, 2, None),
    "a gap in the index and the size after": _fed(2, 1, 3, None),
    "indexes out of order and the size after": _fed(2, 2, 1, None),
    "no first segment": [segment("feed", 2, n_inputs=0), segment("task", 3)],
    "no segment in the middle": [segment("feed", 1, n_inputs=0), segment("task", 3)],
    "no first segment of the second clock": [
        segment("feed", 1, n_inputs=0), segment("task", 2), segment("task", 2, "clock-b"),
    ],
}  # fmt: skip


@pytest.mark.parametrize("rows", INCOMPLETE.values(), ids=INCOMPLETE)
def test_an_incomplete_ledger_is_refused_when_completeness_is_asked_for(rows):
    ledger.check_metrics(rows)  # 짝은 맞는다
    ledger.five_values(rows, complete=False)
    with raises_code(LEDGER_MISMATCH):
        ledger.check_metrics(rows, complete=True)
    for values in (ledger.five_values, ledger.tier_values, ledger.write_and_store_totals):
        with raises_code(LEDGER_MISMATCH):  # 완전성을 보는 것이 기본값이다
            values(rows)


def test_complete_ledgers():
    reopened = [
        state(1, 5, seq=1),
        state(2, 5, seq=1),
        segment("feed", 1, n_inputs=2),
        segment("task", 2),
        state(1, 6, seq=3),
        segment("feed", 3, n_inputs=1),  # 같은 칸을 다시 열었다. 순번은 구간마다 1부터다
        segment("task", 1, "clock-b"),
    ]
    for rows in (sample_run(), two_tier_run(), _fed(2, 1, 2), _fed(0), reopened):
        assert ledger.check_metrics(rows, complete=True) == rows


@pytest.mark.parametrize("order", [
    pytest.param([0, 1, 2, 4, 3, 5, 6], id="call-index-swap"),
    pytest.param([0, 3, 1, 2, 4, 5, 6], id="interleaved-segments"),
    pytest.param([0, 1, 2, 3, 5, 4, 6], id="call-after-segment-end"),
])  # fmt: skip
def test_complete_metrics_require_chronological_rows(order):
    rows = [
        state(1, 10, seq=1), state(2, 20, seq=1), segment("feed", 1, n_inputs=2),
        call(1, seq=2, item="q1"), call(2, seq=2, item="q2"), segment("task", 2, n_inputs=2),
        segment("prep", 1, "clock-b", n_inputs=0),
    ]
    assert ledger.check_metrics(rows, complete=True) == rows
    scrambled = [rows[index] for index in order]
    assert ledger.check_metrics(scrambled, complete=False) == scrambled
    with raises_code(LEDGER_MISMATCH):
        ledger.check_metrics(scrambled, complete=True)


def test_the_size_after_the_feed_may_be_there_or_not():
    """투입이 끝난 뒤의 크기. 조각이 없는 투입 구간에도, 둘이 있어도, 조각의 행 사이에도 된다."""
    for indexes in ((1, 2), (1, 2, None), (1, 2, None, None), (None, 1, 2), (1, None, 2)):
        rows = _fed(2, *indexes)
        assert ledger.check_metrics(rows, complete=True) == rows
        assert ledger.five_values(rows)["feed"]["n_inputs"] == 2
    ledger.check_metrics(_fed(0, None), complete=True)


def test_the_last_size_is_the_end_value_whoever_it_belongs_to():
    feed, task = segment("feed", 1, n_inputs=2), segment("task", 2)
    pieces = [state(1, 25, seq=1), state(2, 30, seq=1)]
    for after, end, most in (((), 30, 30), ((1041,), 1041, 1041), ((1041, 40), 40, 1041)):
        rows = [*pieces, *(state(None, size, seq=1) for size in after), feed, task]
        found = ledger.state_and_flops(rows)
        assert (found["state_bytes_end"], found["state_bytes_max"]) == (end, most)


def test_a_ledger_is_not_both_finished_and_open():
    for rows in ([], [call(1)], sample_run()):
        with raises_code(BAD_REQUEST):
            ledger.check_metrics(rows, complete=True, open_segments=True)


def test_a_run_that_only_feeds_is_complete_when_only_the_feed_is_required():
    rows = [state(1, 5, seq=1), segment("feed", 1, n_inputs=1)]
    assert ledger.five_values(rows, required_segments=("feed",))["task"] is None
    with raises_code(LEDGER_MISMATCH):
        ledger.check_metrics([], complete=True, required_segments=())


# --- 칸별 값 ------------------------------------------------------------------------

VALUE_COLUMNS = (
    "model_ops", "answer_requests", "embed_calls", "tool_calls", "context_max", "context_p50",
    "context_p95", "tokens_in", "tokens_out", "tokens_total", "embed_tokens_in", "wall_ms",
    "n_inputs", "n_segments",
)  # fmt: skip
# two_tier_run을 손으로 센 값. feed는 그 칸의 증분이고 Sleep을 포함한다
IN = {
    "feed": (1, None, 1, 0, 50, 50, 50, 50, 5, 55, 30, 10.5, 2, 1),
    "task": (2, 2, 0, 0, 300, 200, 300, 500, 20, 520, 0, 40, 2, 1),
}
NEAR = {
    "feed": (2, None, 0, 1, 500, 70, 500, 570, 7, 577, 0, 25.75, 1, 2),
    "task": (3, 2, 0, 1, 1000, 900, 1000, 2800, 12, 2812, 0, 60, 2, 1),
    "sleep": (1, None, 0, 0, 500, 500, 500, 500, 0, 500, 0, 5.5, 0, 1),
}
NEAR_CUMULATIVE = {
    "feed": (3, None, 1, 1, 500, 70, 500, 620, 12, 632, 30, 36.25, 3, 3),
    "sleep": NEAR["sleep"],
}
BOTH = {
    "feed": NEAR_CUMULATIVE["feed"],
    "task": (5, 4, 0, 1, 1000, 900, 1000, 3300, 32, 3332, 0, 100, 4, 2),
    "sleep": NEAR["sleep"],
    "prep": (1, None, 0, 0, 100, 100, 100, 100, 10, 110, 0, 1000, 0, 1),
}
SUMS = (
    "model_ops", "embed_calls", "tool_calls", "tokens_in", "tokens_out", "tokens_total",
    "embed_tokens_in", "wall_ms", "n_inputs", "n_segments",
)  # fmt: skip


def _table(values):
    """구간 → VALUE_COLUMNS의 값. 구간이 없으면 뺀다."""
    return {
        name: tuple(values[name][column] for column in VALUE_COLUMNS)
        for name in vocab.SEGMENTS
        if values.get(name) is not None
    }


def test_the_values_of_one_tier_are_its_own_increment():
    rows = two_tier_run()
    small, large = (ledger.five_values(rows, tier=tier) for tier in ("in", "near"))
    assert _table(small) == IN
    assert _table(large) == NEAR
    assert (small["model_ops"], small["answer_requests"]) == (3, 2)
    assert (large["model_ops"], large["answer_requests"]) == (5, 2)
    assert _table(ledger.five_values(rows)) == BOTH
    assert ledger.five_values(rows)["model_ops"] == 9  # 준비 1 + in 3 + near 5


def test_increments_and_cumulative_values_of_every_tier():
    found = ledger.tier_values(two_tier_run())
    assert list(found) == ["in", "near"]
    assert _table(found["in"]["increment"]) == IN
    assert _table(found["in"]["cumulative"]) == {"feed": IN["feed"]}
    assert _table(found["near"]["increment"]) == NEAR
    # 누적은 그 칸의 state를 만드는 데 든 투입이다. 과제는 state를 만들지 않는다
    assert _table(found["near"]["cumulative"]) == NEAR_CUMULATIVE
    assert set(found["near"]["cumulative"]) == {"feed", "sleep"}


def test_sums_add_up_over_the_tiers_and_the_longest_context_is_the_longest_of_them():
    rows = two_tier_run()
    whole = ledger.five_values(rows)
    parts = [ledger.five_values(rows, tier=tier) for tier in ("in", "near")]
    for name in ("feed", "task"):
        for column in SUMS:
            assert sum(part[name][column] for part in parts) == whole[name][column], column
        for column in ("context_max", "context_limit_ratio_max"):
            assert max(part[name][column] for part in parts) == whole[name][column]
    assert sum(part["answer_requests"] for part in parts) == whole["answer_requests"]
    # 준비 구간은 어느 칸에도 들지 않는다
    assert [part["prep"] for part in parts] == [None, None]
    assert sum(part["model_ops"] for part in parts) + 1 == whole["model_ops"]


@pytest.mark.parametrize("tier", ["over2", "over4", "prep", ""])
def test_a_tier_the_run_does_not_have_is_a_bad_request(tier):
    with raises_code(BAD_REQUEST):
        ledger.five_values(two_tier_run(), tier=tier)


def test_write_steps_and_store_moves_per_segment():
    assert ledger.write_and_store_totals(sample_run()) == {
        # feed는 Sleep의 것을 포함한다
        "feed": {"write_steps": 5, "store_moves": 3, "store_moved_bytes": 112},
        "task": {"write_steps": 0, "store_moves": 0, "store_moved_bytes": 0},
        "sleep": {"write_steps": 2, "store_moves": 1, "store_moved_bytes": 16},
        "prep": {"write_steps": 0, "store_moves": 0, "store_moved_bytes": 0},
    }


def test_store_and_write_rows_change_none_of_the_five_values():
    rows = sample_run()
    fewer = [r for r in rows if r["row_type"] not in ("store", "write")]
    assert len(rows) - len(fewer) == 5
    assert ledger.five_values(rows) == ledger.five_values(fewer)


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
    rows = [
        segment("feed", 1, "clock-a", n_inputs=0),
        call(1, seq=2, clock="clock-a", kind="loglik", item="q1"),
        call(2, seq=2, clock="clock-a", kind="loglik", item="q1"),
        segment("task", 2, "clock-a"),
        segment("feed", 1, "clock-b", n_inputs=0),
        call(3, seq=2, clock="clock-b", kind="loglik", item="q1"),
        call(4, seq=2, clock="clock-b", kind="loglik", item="q1"),
        segment("task", 2, "clock-b"),
    ]
    values = ledger.five_values(rows)
    assert (values["model_ops"], values["answer_requests"]) == (4, 2)


# (문항, 그 문항을 물은 차례)의 묶음 셋: [하나, 둘] 다음에 하나를 다시, 그 다음에 [둘, 셋]
BATCHES = ([("one", 1), ("two", 1)], [("one", 2)], [("two", 2), ("three", 1)])


def _asked_in_batches(clocks, numbered=True):
    """choice-pmi로 물은 run. 묶음마다 자기 시계의 과제 구간(시계마다 하나)에 적힌다."""
    calls = []
    for clock, batch in zip(clocks, BATCHES, strict=True):
        for item, number in batch:
            place = {"ask_index": number} if numbered else {}
            for _ in range(5):  # 후보마다 한 행
                calls.append(call(len(calls) + 1, seq=2, clock=clock, kind="loglik", item=item,
                                  **place))  # fmt: skip
    return [
        row
        for clock in dict.fromkeys(clocks)
        for row in (
            segment("feed", 1, clock, n_inputs=0),
            *(call for call in calls if call["clock_id"] == clock),
            segment("task", 2, clock),
        )
    ]


ONE_PROCESS = ("clock-a", "clock-a", "clock-a")
RESUMED = ("clock-a", "clock-b", "clock-b")  # 첫 묶음 뒤에 프로세스를 다시 띄웠다


def requests(rows):
    """요청 수를 내는 자리마다의 값. 모두 같아야 한다."""
    values = ledger.five_values(rows)
    (tier,) = ledger.tier_values(rows).values()
    return {
        values["answer_requests"],
        values["task"]["answer_requests"],
        tier["increment"]["answer_requests"],
        ledger.report_totals(rows)["answer_requests"],
        ledger_row(metrics=rows)["task_answer_requests"],
        ledger.answer_requests(rows),
    }


@pytest.mark.parametrize("clocks", [ONE_PROCESS, RESUMED])
def test_asking_again_is_another_request_wherever_the_run_was_cut(clocks):
    assert requests(_asked_in_batches(clocks)) == {5}


@pytest.mark.parametrize(("clocks", "count"), [(ONE_PROCESS, 3), (RESUMED, 5)])
def test_rows_without_an_ask_index_are_counted_as_before(clocks, count):
    rows = _asked_in_batches(clocks, numbered=False)
    assert requests(rows) == {count}
    # 옛 장부는 call 행만 주어도 세어진다
    assert ledger.answer_requests([r for r in rows if r["row_type"] == "call"]) == count


def test_one_request_whose_rows_are_in_two_segments_is_one_request():
    rows = [
        segment("feed", 1, n_inputs=0),
        call(1, seq=2, kind="loglik", item="q1", ask_index=1),
        segment("task", 2), segment("feed", 1, "clock-b", n_inputs=0),
        call(2, seq=2, clock="clock-b", kind="loglik", item="q1", ask_index=1),
        segment("task", 2, "clock-b"),
    ]  # fmt: skip
    assert requests(rows) == {1}


def test_an_item_asked_once_in_each_of_two_tiers_is_two_requests():
    rows = [
        segment("feed", 1, n_inputs=0, tier="in"),
        call(1, seq=2, kind="loglik", item="q1", ask_index=1),
        call(2, seq=2, kind="loglik", item="q1", ask_index=1),
        segment("task", 2, tier="in"), segment("feed", 3, n_inputs=0),
        call(3, seq=4, kind="loglik", item="q1", ask_index=1),
        segment("task", 4),
    ]  # fmt: skip
    values = ledger.five_values(rows)
    assert (values["answer_requests"], values["task"]["answer_requests"]) == (2, 2)
    assert ledger_row(metrics=rows)["task_answer_requests"] == 2
    found = ledger.tier_values(rows)
    assert [found[tier]["increment"]["answer_requests"] for tier in found] == [1, 1]


def test_retries_generations_and_unnumbered_rows_beside_an_ask_index():
    numbered = {"kind": "loglik", "item": "q1", "ask_index": 1}
    rows = [
        segment("feed", 1, n_inputs=0),
        call(1, seq=2, **numbered), call(2, seq=2, **numbered),
        call(3, seq=2, **numbered, retry_index=1),  # 재질문은 다른 건이다
        call(4, seq=2, kind="loglik", item="q1"),  # 차례를 적지 않은 행은 그 행끼리 묶인다
        call(5, seq=2, **{**numbered, "kind": "generate"}),  # 생성은 행마다 한 건이다
        call(6, seq=2, **{**numbered, "kind": "generate"}),
        call(7, seq=2, **{**numbered, "ask_index": 9}, probe=True),
        call(8, seq=2, item="q1", kind="tool", ask_index=8),
        segment("task", 2),
    ]  # fmt: skip
    assert requests(rows) == {5}


def test_a_numbered_call_whose_tier_is_unknown_is_not_grouped():
    rows = _asked_in_batches(ONE_PROCESS)
    with raises_code(LEDGER_MISMATCH):
        ledger.answer_requests([row for row in rows if row["row_type"] == "call"])


def test_a_task_loglik_row_needs_its_item():
    """적을 때, 파일을 읽을 때, 장부를 볼 때가 같은 규칙이다."""
    unnamed = call(1, kind="loglik")
    for attempt in (
        lambda: ledger.encode_row(unnamed),
        lambda: ledger.check_metrics([segment(), unnamed]),
        lambda: ledger.five_values([segment(), unnamed], complete=False),
    ):
        with raises_code(BAD_REQUEST):
            attempt()
    with raises_code(LEDGER_MISMATCH):  # 검사하지 않은 행을 바로 세어도 조용히 묶지 않는다
        ledger.answer_requests([unnamed])
    # 답 생성 요청으로 세지 않는 행에는 문항이 없어도 된다
    ledger.check_row(call(1, kind="loglik", probe=True))
    ledger.check_row(call(1, kind="loglik", segment="feed", seq=2))


def test_report_carries_both_numbers_side_by_side():
    report = ledger.report_totals(sample_run())
    assert (report["model_ops"], report["answer_requests"]) == (25, 5)
    assert report["rows"] == {"call": 30, "segment": 4, "state": 3, "store": 3, "write": 2}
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
        spots = [(None, name) for name in row]
        for name, value in row.items():
            spots += [(name, key) for key in value] if isinstance(value, dict) else []
        for outer, name in spots:
            value = row[outer][name] if outer else row[name]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            copied = copy.deepcopy(rows)
            (copied[index][outer] if outer else copied[index])[name] = value + 1
            # 도구 행의 token은 0뿐이라 합을 견주기 전에 행의 검사가 거부한다
            of_tool = row.get("call_kind") == "tool" and name in TOKEN_COLUMNS
            with raises_code(BAD_REQUEST if of_tool else LEDGER_MISMATCH):
                ledger.check_report(copied, report)
            changed += 1
    assert changed > 200


def test_moving_a_segment_to_another_tier_is_caught():
    rows = two_tier_run()
    report = ledger.report_totals(rows)
    moved = [{**r, "tier": "over2"} if r.get("tier") == "near" else r for r in rows]
    with raises_code(LEDGER_MISMATCH):
        ledger.check_report(moved, report)


def test_a_report_of_an_unfinished_ledger_has_to_be_asked_for():
    for unfinished in ([], [segment("feed", 1, n_inputs=0)]):
        with raises_code(LEDGER_MISMATCH):
            ledger.report_totals(unfinished)
        report = ledger.report_totals(unfinished, complete=False)
        ledger.check_report(unfinished, report, complete=False)
        with raises_code(LEDGER_MISMATCH):
            ledger.check_report(unfinished, report)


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
    row = ledger_row()
    assert row["feed_calls"] == 3 and row["task_calls"] == 21
    assert row["sleep_calls"] == 2 and row["prep_calls"] == 1
    assert row["task_answer_requests"] == 5
    assert row["feed_wall_ms"] == 500.75 and row["task_wall_ms"] == 4000
    assert row["task_tokens_in"] == 2100 and row["task_context_max"] == 100
    assert (row["state_bytes_end"], row["state_bytes_max"], row["tflop_total"]) == (700, 900, 12.5)
    assert (row["tiers"], row["task_score"]) == ("near", "채점 전")
    assert (row["manifest_sha256"], row["metrics_sha256"]) == (HASH, HASH)
    assert "prev_row_sha256" not in row


def test_a_run_over_two_tiers_is_one_line_with_the_totals_of_the_run():
    row = ledger_row(metrics=two_tier_run())
    assert row["tiers"] == "in,near"
    totals = {name: row[name] for name in row if name.startswith(("feed_", "task_"))}
    assert totals == {
        "feed_calls": 3, "feed_embed_calls": 1, "feed_tool_calls": 1, "feed_context_max": 500,
        "feed_tokens_in": 620, "feed_tokens_out": 12, "feed_embed_tokens_in": 30,
        "feed_wall_ms": 36.25,
        "task_calls": 5, "task_embed_calls": 0, "task_tool_calls": 1, "task_context_max": 1000,
        "task_tokens_in": 3300, "task_tokens_out": 32, "task_embed_tokens_in": 0,
        "task_wall_ms": 100, "task_answer_requests": 4, "task_score": "채점 전",
    }  # fmt: skip
    assert (row["state_bytes_end"], row["state_bytes_max"]) == (350, 400)
    data = ledger.append_ledger(b"", row)
    assert ledger.verify_ledger(data)[0]["tiers"] == "in,near"
    with raises_code(LEDGER_MISMATCH):  # 같은 run의 줄은 하나다
        ledger.append_ledger(data, ledger_row())


@pytest.mark.parametrize(
    "tiers", ["in", "near", "over2", "in,near", "in,over2", "near,over2", "in,near,over2"]
)
def test_the_tiers_column_lists_the_tiers_from_the_smallest(tiers):
    metrics = []
    for number, tier in enumerate(tiers.split(",")):
        metrics += [
            segment("feed", 2 * number + 1, n_inputs=0, tier=tier),
            segment("task", 2 * number + 2, tier=tier),
        ]
    assert ledger_row(metrics=metrics)["tiers"] == tiers


@pytest.mark.parametrize(
    "change",
    [
        {"tiers": "near,in"},
        {"tiers": "in,in"},
        {"tiers": "in, near"},
        {"tiers": "in,near\n"},
        {"tiers": ""},
        {"tiers": "over4"},
        {"task_score": "recall=2/3"},
        {"task_score": "recall=1/2/3"},
        {"task_score": "near:recall=2/3"},
        {"task_score": "near:guess=1/2/3"},
        {"task_score": "near:recall=1/2/3;"},
        {"metrics_sha256": "0" * 63},
    ],
)
def test_bad_tiers_and_scores_are_refused_in_a_ledger_line(change):
    row = {"prev_row_sha256": HASH, **ledger_row()}
    score = "in:recall=0/0/3;near:recall=1/2/3,combine=0/0/0"
    row["result_sha256"] = HASH  # 점수가 거부될 때 결과 hash가 없어서인 것이 아니게 한다
    ledger.check_ledger_row({**row, "tiers": "in,near", "task_score": score})
    with pytest.raises(FormatError):
        ledger.check_ledger_row({**row, **change})


def _line_with(row, **cells):
    """`row` 한 줄의 장부에서 칸의 글만 바꾼 bytes. 한 줄뿐이라 hash 사슬은 그대로 맞다."""
    header, line = ledger.append_ledger(b"", row)[:-1].split(b"\n")
    values = line.decode().split("\t")
    for name, text in cells.items():
        values[ledger.LEDGER_COLUMNS.index(name)] = text
    return header + b"\n" + "\t".join(values).encode() + b"\n"


def refused_in_both_ways(row, **cells):
    """읽은 값으로는 `append_ledger`가, 파일의 글로는 `verify_ledger`가 거부한다."""
    with raises_code(BAD_REQUEST):
        ledger.append_ledger(b"", {**row, **{k: v or None for k, v in cells.items()}})
    with raises_code(LEDGER_MISMATCH):
        ledger.verify_ledger(_line_with(row, **cells))


@pytest.mark.parametrize(
    "tiers, score",
    [
        ("near", "near:recall=999/1/1"),
        ("near", f"near:recall={'9' * 5000}/1/1"),
        ("over2", "over2:combine=1/2/0"),
        ("near", "near:recall=0/2/1"),
        ("near", "near:recall=1/1/1,combine=2/1/1"),  # 뒤의 종류도 본다
        ("in,near", "in:recall=1/1/1;near:recall=2/1/1"),  # 뒤의 칸도 본다
        ("near", "in:recall=1/1/1"),
        ("near", "in:recall=1/1/1;near:recall=1/1/1"),
        ("in,near", "near:recall=1/1/1"),
        ("in,near", "near:recall=1/1/1;in:recall=1/1/1"),
        ("near", "near:recall=1/1/1;near:combine=1/1/1"),
        ("near", "near:recall=1/1/1,recall=1/1/1"),
        ("", "near:recall=1/1/1"),
    ],
)
def test_a_score_that_contradicts_its_line_is_refused(tiers, score):
    for status in ("OK", "FAILED"):
        row = ledger_row(status=status, result_sha256=HASH)
        refused_in_both_ways(row, tiers=tiers, task_score=score)


def test_scores_that_fit_their_line():
    for tiers, score in (
        ("near", "near:recall=0/0/0"),
        ("near", "near:recall=1/1/2,combine=10/10/10"),
        ("in,over2", "in:recall=1/2/3;over2:recall=0/9/10"),
    ):
        data = _line_with(ledger_row(result_sha256=HASH), tiers=tiers, task_score=score)
        (row,) = ledger.verify_ledger(data)
        assert (row["tiers"], row["task_score"]) == (tiers, score)


# 끝난 run에는 투입과 과제가 있으므로 두 구간의 합과 점수의 칸이 비지 않는다. context_max는
# 모델 연산이 없으면 비고, 저장과 FLOPs도 없을 수 있다
NEEDED_WHEN_OK = (
    "tiers", "metrics_sha256", "task_score", "task_answer_requests",
    "feed_calls", "feed_embed_calls", "feed_tool_calls", "feed_tokens_in", "feed_tokens_out",
    "feed_embed_tokens_in", "feed_wall_ms",
    "task_calls", "task_embed_calls", "task_tool_calls", "task_tokens_in", "task_tokens_out",
    "task_embed_tokens_in", "task_wall_ms",
)  # fmt: skip


@pytest.mark.parametrize("name", NEEDED_WHEN_OK)
def test_an_ok_line_without_what_every_finished_run_has_is_refused(name):
    refused_in_both_ways(ledger_row(), **{name: ""})


def test_a_line_that_is_not_ok_may_have_empty_columns():
    empty = {name: None for name in NEEDED_WHEN_OK}
    for status in ("FAILED", "INVALID"):
        ledger.verify_ledger(ledger.append_ledger(b"", {**ledger_row(status=status), **empty}))


def test_an_ok_line_of_a_run_without_model_operations_or_states():
    row = ledger_row(metrics=[segment("feed", 1, n_inputs=0), segment("task", 2, n_inputs=0)])
    absent = {name for name, value in row.items() if value is None}
    assert absent & {"feed_context_max", "task_context_max", "state_bytes_max", "tflop_total"}
    assert not absent & set(NEEDED_WHEN_OK)
    ledger.verify_ledger(ledger.append_ledger(b"", row))


def test_an_invalid_line_has_no_score():
    for score in ("near:recall=1/1/1", "채점 전"):
        row = ledger_row(status="INVALID", result_sha256=HASH)
        refused_in_both_ways(row, task_score=score)
    refused_in_both_ways(ledger_row(status="FAILED"), tiers="", task_score="채점 전")


def test_a_line_without_a_score_needs_no_result_hash():
    lines = [
        (ledger_row(), "채점 전"),
        (ledger_row(status="FAILED"), "채점 전"),
        (ledger_row(status="INVALID"), None),
        ({**ledger_row(status="FAILED"), "task_score": None}, None),
    ]
    for row, score in lines:
        assert row["result_sha256"] is None
        (read,) = ledger.verify_ledger(ledger.append_ledger(b"", row))
        assert (read["task_score"], read["result_sha256"]) == (score, None)


@pytest.mark.parametrize("wall", [2**53 + 1, 10**23])
def test_a_large_wall_survives_the_ledger_line(wall):
    rows = [segment("feed", 1, wall_ms=wall, n_inputs=0), segment("task", 2, wall_ms=0.25)]
    row = ledger_row(metrics=rows)
    (read,) = ledger.verify_ledger(ledger.append_ledger(b"", row))
    assert (row["feed_wall_ms"], read["feed_wall_ms"], read["task_wall_ms"]) == (wall, wall, 0.25)


def test_the_metrics_hash_can_be_missing_only_when_there_are_no_rows():
    assert ledger_row(status="FAILED", metrics=[], metrics_sha256=None)["metrics_sha256"] is None
    for status in ("OK", "FAILED", "INVALID"):
        with raises_code(BAD_REQUEST):
            ledger_row(status=status, metrics_sha256=None)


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
        assert row["tiers"] is None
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


# 층 1, 폭 2, 본체 4, 임베딩 3. forward 한 번에 token 4이면 c_attn = 1 + 1 × 2 × 4 ÷ 4 = 3이고
# F = 2 × 4 × 4 × 3 + 2 × 3 × 1 = 102다. 두 번(token 8)이면 204다
SMALL = ledger.ModelShape(layers=1, hidden=2, n_body=4, n_emb=3)


@pytest.mark.parametrize(
    ("counts", "flops"),
    [
        # (token, forward, gradient를 켠 token, 켠 forward, backward)
        ((8, 2, 8, 2, 1), 612),  # 204 + 2 × 204
        ((8, 2, 4, 1, 1), 408),  # 204 + 2 × 102: 하나는 teacher라 backward의 몫이 없다
        ((4, 1, 4, 1, 3), 714),  # 102 + 2 × 102 × 3
        ((8, 2, 8, 2, 3), 816),  # 204 + 2 × 204 × 3/2
        ((8, 2, 8, 2, 0), 204),
        ((8, 2, 4, 1, 0), 204),
        ((8, 2, 0, 0, 0), 204),
        ((0, 0, 0, 0, 0), 0),
    ],
)
def test_the_flops_of_a_row_with_backward(counts, flops):
    names = ("tokens_in", "n_forward", "grad_tokens_in", "grad_n_forward", "n_backward")
    found = ledger.estimate_autograd_tflop(SMALL, **dict(zip(names, counts, strict=True)))
    assert found == pytest.approx(flops * 1e-12, rel=1e-12, abs=0)


def test_without_a_backward_the_flops_are_those_of_the_forwards():
    shape = ledger.MODEL_SHAPES[MODEL]
    for tokens, forwards in ((7163, 1), (900, 3)):
        found = ledger.estimate_autograd_tflop(
            shape, tokens_in=tokens, n_forward=forwards, grad_tokens_in=tokens,
            grad_n_forward=forwards, n_backward=0,
        )  # fmt: skip
        assert found == ledger.estimate_tflop(shape, tokens, 0, forwards)


@pytest.mark.parametrize(
    "counts",
    [
        (8, 2, 0, 0, 1),  # backward가 있는데 gradient를 켠 forward가 없다
        (0, 0, 0, 0, 1),
        (8, 2, 8, 3, 1),  # 켠 forward가 전부보다 많다
        (8, 2, 9, 2, 1),  # 켠 token이 전부보다 많다
        (8, 2, 9, 2, 0),
        (8, 0, 0, 0, 0),  # forward가 없는데 token이 있다
        (8, 2, 4, 0, 0),
        (-1, 2, -1, 1, 1),
        (8, 2, 8, 2, -1),
    ],
)
def test_the_flops_of_a_row_with_backward_refuse_impossible_counts(counts):
    names = ("tokens_in", "n_forward", "grad_tokens_in", "grad_n_forward", "n_backward")
    with pytest.raises(ValueError):
        ledger.estimate_autograd_tflop(SMALL, **dict(zip(names, counts, strict=True)))


def test_the_two_of_the_backward_is_said_to_be_a_convention():
    assert "관례(어림)" in ledger.estimate_autograd_tflop.__doc__


def test_flops_refuse_impossible_counts():
    shape = ledger.MODEL_SHAPES[MODEL]
    for args in ((1, 1, 0), (-1, 1, 1), (1, -1, 1)):
        with pytest.raises(ValueError):
            ledger.estimate_tflop(shape, *args)

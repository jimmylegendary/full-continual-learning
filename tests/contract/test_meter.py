"""계량기와 장부의 대응: `adapter.Meter`의 메서드 한 번이 `metrics.jsonl`의 행 하나가 된다."""

from __future__ import annotations

import inspect
from decimal import Decimal

import pytest

from fcl.contracts import budget, clock, ledger, meter, vocab
from fcl.contracts.adapter import Meter, StateSize
from fcl.contracts.errors import BAD_REQUEST, LEDGER_MISMATCH, ContractError
from fcl.contracts.meter import MeterContext, MeterRecorder

MODEL = "HuggingFaceTB/SmolLM2-135M-Instruct"
ROOT = "c" * 64
CONTEXT = MeterContext(
    item_or_piece_id="q1",
    probe=True,
    origin="generated",
    model_requested=MODEL,
    model_responded=f"{MODEL}@{'d' * 40}",
    context_limit=8192,
)


def raises_code(code):
    return pytest.raises(ContractError, match=f"^{code}:")


def recorder(context=CONTEXT, segment="feed", **options):
    """(기록기, 내준 행, 시계). `segment`가 있으면 그 구간을 연다."""
    now = iter(range(0, 10**12, 1_000_000))  # 부를 때마다 1 ms
    timer = clock.SegmentClock(
        "r1",
        monotonic_ns=lambda: next(now),
        clock_id="clock-a",
        utc_now=lambda: "2026-12-23T01:00:00Z",
    )
    rows = []
    if segment:
        timer.open(segment, None if segment == "prep" else "in")
    return MeterRecorder(timer, rows.append, context, **options), rows, timer


def public_methods(protocol):
    return {name for name, value in vars(protocol).items()
            if inspect.isfunction(value) and not name.startswith("_")}  # fmt: skip


def not_implemented(protocol, implementation):
    """`implementation`이 직접 정의하지 않았거나 인자가 다른 메서드."""

    def arguments(function):
        return [(item.name, item.kind, item.default)
                for item in inspect.signature(function).parameters.values()]  # fmt: skip

    own = vars(implementation)
    return {
        name
        for name in public_methods(protocol)
        if name not in own or arguments(own[name]) != arguments(vars(protocol)[name])
    }


# 메서드 → (인자, 행의 종류, 행에서 읽혀야 하는 값)
METHODS = {
    "call": (
        ("train",),
        {
            "tokens_in_logical": 700, "tokens_out": 30, "wall_ms": 12.5, "tokens_cache_read": 200,
            "n_forward": 3, "n_backward": 2, "tflop_est": 0.75, "retry_index": 1,
        },
        "call",
        {
            "call_kind": "train", "tokens_in_logical": 700, "tokens_out": 30, "wall_ms": 12.5,
            "tokens_cache_read": 200, "n_forward": 3, "n_backward": 2, "tflop_est": 0.75,
            "retry_index": 1, "tokens_in_uncached": 500, "tokens_cache_write": None, "ext": None,
        },
    ),
    "tool_call": (
        ("read_file",),
        {"argument_bytes": 17, "result_bytes": 4096, "wall_ms": 2.25, "denied": True},
        "call",
        {
            "call_kind": "tool", "wall_ms": 2.25, "tokens_in_logical": 0, "tokens_in_uncached": 0,
            "tokens_cache_read": 0, "tokens_cache_write": 0, "tokens_out": 0, "retry_index": 0,
            "ext": {
                "tool": "read_file", "argument_bytes": 17, "result_bytes": 4096, "denied": True,
            },
        },
    ),
    "write_step": (
        ("sleep",),
        {"steps": 4},
        "write",
        {"call_kind": "sleep", "steps": 4},
    ),
    "store_move": (
        (),
        {"source": "resident", "target": "archived", "moved_bytes": 1_048_576, "wall_ms": 3.5},
        "store",
        {"source": "resident", "target": "archived", "moved_bytes": 1_048_576, "wall_ms": 3.5},
    ),
    "state": (
        (
            StateSize(
                state_bytes=10,
                files=2,
                index_items=3,
                records=4,
                summary_tokens=5,
                store_bytes={"resident": 6, "lowered": 7, "archived": 8},
            ),
        ),
        {},
        "state",
        {
            "state_bytes": 10, "files": 2, "index_items": 3, "records": 4, "summary_tokens": 5,
            "store_bytes": {"resident": 6, "lowered": 7, "archived": 8},
            "input_index": 1, "root_id": ROOT, "piece_id": "d1",
        },
    ),
}  # fmt: skip


# --- 모든 메서드 -------------------------------------------------------------------


def test_the_recorder_implements_every_method_of_the_meter():
    assert public_methods(Meter) == {*METHODS, "tagged"}
    assert not_implemented(Meter, MeterRecorder) == set()


def test_a_new_meter_method_would_be_noticed():
    class Longer(Meter):
        def embed_index(self, *, entries: int) -> None: ...

        call = Meter.call

    class Inherited(Meter):
        """Protocol의 빈 메서드를 물려받기만 하면 구현이 아니다."""

    assert not_implemented(Longer, MeterRecorder) == {"embed_index"}
    assert not_implemented(Meter, Inherited) == {*METHODS, "tagged"}


@pytest.mark.parametrize("method", METHODS)
def test_one_call_of_a_method_is_one_row_with_every_value_given(method):
    arguments, options, kind, expected = METHODS[method]
    writer, rows, timer = recorder()
    with writer.feeding(ROOT, "d1"):
        assert getattr(writer, method)(*arguments, **options) is None
    (row,) = rows
    assert row["row_type"] == kind
    assert {name: row[name] for name in expected} == expected
    assert {name: row[name] for name in timer.stamp()} == timer.stamp()
    assert row["run_id"] == "r1"
    ledger.check_row(row)
    assert ledger.parse_metrics(ledger.encode_row(row)) == [row]  # 파일을 거쳐도 그대로다


def test_the_methods_together_make_every_kind_of_row_but_the_segment():
    kinds = {kind for _, _, kind, _ in METHODS.values()}
    assert kinds | {"segment"} == set(vocab.ROW_KINDS)


# --- call 행 ----------------------------------------------------------------------


def test_the_context_fills_what_the_meter_is_not_told():
    writer, rows, _ = recorder()
    writer.call("generate", tokens_in_logical=100, tokens_out=5, wall_ms=1)
    (row,) = rows
    assert row["item_or_piece_id"] == "q1"
    assert (row["probe"], row["origin"], row["context_limit"]) == (True, "generated", 8192)
    assert (row["model_requested"], row["model_responded"]) == (MODEL, f"{MODEL}@{'d' * 40}")
    # 기본값은 계량기의 것이다
    assert (row["tokens_cache_read"], row["tokens_in_uncached"]) == (0, 100)
    assert (row["n_forward"], row["n_backward"], row["tflop_est"]) == (1, 0, None)


def test_a_tool_call_names_no_model():
    writer, rows, _ = recorder()
    writer.tool_call("ls", argument_bytes=0, result_bytes=9, wall_ms=0.5)
    (row,) = rows
    assert row["ext"]["denied"] is False
    assert (row["item_or_piece_id"], row["probe"]) == ("q1", True)
    for name in ("model_requested", "model_responded", "context_limit", "origin", "n_forward",
                 "n_backward", "tflop_est"):  # fmt: skip
        assert row[name] is None


def test_a_tag_goes_into_the_rows_made_inside_it():
    writer, rows, _ = recorder()

    def call():
        writer.call("generate", tokens_in_logical=1, tokens_out=1, wall_ms=1)

    call()
    with writer.tagged(case="accommodate", depth=3):
        call()
        for bad in (
            {"depth": 3}, {"write_steps": 1}, {"case": "other"}, {"depth": -1},
            {"loop_count": True}, {"load_ms": float("nan")}, {"load_ms": None},
        ):
            before = len(rows)
            with raises_code(BAD_REQUEST), writer.tagged(**bad):
                pytest.fail("the tag was accepted")
            assert len(rows) == before
        with pytest.raises(RuntimeError, match="leave the inner tag"):
            with writer.tagged(loop_count=2):
                call()
                raise RuntimeError("leave the inner tag")
        call()
        writer.tool_call("ls", argument_bytes=0, result_bytes=9, wall_ms=1)
        writer.write_step("train")
        writer.store_move(source="lowered", target="resident", moved_bytes=1, wall_ms=1)
        writer.state(StateSize())
    call()

    outer = {"case": "accommodate", "depth": 3}
    first, tagged, nested, restored, tool, write, store, state, last = rows
    assert [row["ext"] for row in (first, tagged, nested, restored, last)] == [
        None, outer, {**outer, "loop_count": 2}, outer, None,
    ]
    assert tool["ext"] == {"tool": "ls", "argument_bytes": 0, "result_bytes": 9, "denied": False}
    assert [row["row_type"] for row in (write, store, state)] == ["write", "store", "state"]
    assert all("ext" not in row for row in (write, store, state))


@pytest.mark.parametrize("tags", [
    {"self": 1}, {"load_ms": 1j}, {"load_ms": Decimal("NaN")},
    {"load_ms": float("nan")}, {"depth": -1},
])
def test_bad_tag_values_leave_the_outer_tag_intact(tags):
    writer, rows, _ = recorder()
    with writer.tagged(case="accommodate"):
        outer = writer.context
        with raises_code(BAD_REQUEST), writer.tagged(**tags):
            pytest.fail("the tag was accepted")
        assert rows == [] and writer.next_call_index == 1
        assert writer.context is outer
        writer.call("generate", tokens_in_logical=1, tokens_out=1, wall_ms=1)
    (row,) = rows
    assert row["ext"] == {"case": "accommodate"}
    assert writer.context.ext is None


def test_a_tag_does_not_change_the_five_values():
    writer, rows, timer = recorder(segment="task")
    with writer.tagged(depth=3, load_ms=0.25):
        for _ in range(2):
            writer.call("generate", tokens_in_logical=7, tokens_out=2, wall_ms=1)
    rows.append(timer.close())
    untagged = [{**row, "ext": None} if row["row_type"] == "call" else row for row in rows]
    assert ledger.five_values(rows, complete=False) == ledger.five_values(untagged, complete=False)
    assert ledger.tier_values(rows, complete=False) == ledger.tier_values(untagged, complete=False)
    sums = ledger.report_totals(rows, complete=False)["column_sums"]
    assert sums["call.ext.depth"] == 6 and sums["call.ext.load_ms"] == 0.5


def test_a_denied_tool_call_is_counted():
    writer, rows, timer = recorder(segment="task")
    writer.tool_call("rm", argument_bytes=4, result_bytes=0, wall_ms=0, denied=True)
    writer.tool_call("ls", argument_bytes=4, result_bytes=8, wall_ms=1)
    values = ledger.five_values([*rows, timer.close()], complete=False)
    assert values["task"]["tool_calls"] == 2
    assert (values["model_ops"], values["answer_requests"]) == (0, 0)


def test_call_and_tool_rows_share_one_count_and_the_other_rows_have_none():
    writer, rows, _ = recorder(segment="sleep", next_call_index=7)
    writer.call("generate", tokens_in_logical=1, tokens_out=1, wall_ms=1)
    writer.write_step("sleep")
    writer.tool_call("ls", argument_bytes=0, result_bytes=0, wall_ms=1)
    writer.state(StateSize())
    writer.store_move(source="lowered", target="resident", moved_bytes=1, wall_ms=1)
    writer.call("hidden", tokens_in_logical=1, tokens_out=0, wall_ms=1)
    assert [row.get("call_index") for row in rows] == [7, None, 8, None, None, 9]
    assert writer.next_call_index == 10  # 이어 쓰는 프로세스에 넘기는 값


@pytest.mark.parametrize(
    "attempt",
    [
        lambda w: w.call("train", tokens_in_logical=1, tokens_out=0, wall_ms=1),  # FLOPs가 없다
        lambda w: w.call("chat", tokens_in_logical=1, tokens_out=0, wall_ms=1),
        lambda w: w.call(
            "generate", tokens_in_logical=5, tokens_cache_read=6, tokens_out=0, wall_ms=1
        ),
        lambda w: w.write_step("generate"),
        lambda w: w.store_move(source="disk", target="resident", moved_bytes=1, wall_ms=1),
        lambda w: w.state(StateSize(state_bytes=-1)),
        lambda w: w.tool_call("", argument_bytes=0, result_bytes=0, wall_ms=0),
        lambda w: w.call("tool", tokens_in_logical=100, tokens_out=22, wall_ms=1),
        lambda w: w.call("tool", tokens_in_logical=0, tokens_out=0, wall_ms=1, n_forward=0),
    ],
)
def test_a_refused_row_is_not_written_and_uses_no_number(attempt):
    writer, rows, _ = recorder()
    with raises_code(BAD_REQUEST):
        attempt(writer)
    assert rows == []
    writer.call("generate", tokens_in_logical=1, tokens_out=1, wall_ms=1)
    assert rows[0]["call_index"] == 1


def test_a_size_outside_an_input_belongs_to_none_of_them():
    """투입 구간이지만 `feeding` 밖이다: 투입이 끝난 뒤의 크기처럼 어느 입력의 것도 아니다."""
    writer, rows, timer = recorder()
    with writer.feeding(ROOT, "d1"):
        writer.state(StateSize(state_bytes=25))
    writer.state(StateSize(state_bytes=1041))
    found = [(row["input_index"], row["root_id"], row["piece_id"]) for row in rows]
    assert found == [(1, ROOT, "d1"), (None, None, None)]
    assert [row["state_bytes"] for row in rows] == [25, 1041]
    closed = timer.close()
    assert closed["n_inputs"] == 1
    data = b"".join(ledger.encode_row(row) for row in [*rows, closed])
    ledger.check_metrics(
        ledger.parse_metrics(data), complete=True, required_segments=("feed",)
    )


def test_a_tool_call_has_its_own_method():
    writer, rows, _ = recorder()
    with pytest.raises(ContractError, match="tool_call"):
        writer.call("tool", tokens_in_logical=0, tokens_out=0, wall_ms=1)
    writer.call("embed", tokens_in_logical=7, tokens_out=0, wall_ms=1)  # 임베딩은 call로 적는다
    assert [row["call_kind"] for row in rows] == ["embed"]


def test_a_task_loglik_call_needs_its_item():
    writer, rows, _ = recorder(MeterContext(), segment="task")

    def ask():
        writer.call("loglik", tokens_in_logical=9, tokens_out=1, wall_ms=1)

    with raises_code(BAD_REQUEST):
        ask()
    assert (rows, writer.next_call_index) == ([], 1)
    with writer.using(probe=True):
        ask()
    with writer.using(item_or_piece_id="q1"):
        ask()
    found = [(row["item_or_piece_id"], row["probe"]) for row in rows]
    assert found == [(None, True), ("q1", False)]
    writer, rows, _ = recorder(MeterContext())  # 투입 구간
    ask()
    assert len(rows) == 1


def test_no_call_escapes_every_limit():
    """모델 연산은 calls에, 도구 호출은 tool_calls에 걸린다. 꾸민 도구 행은 장부가 거부한다."""
    writer, rows, timer = recorder(MeterContext())
    rows.append(timer.close())
    timer.open("task", "in")
    writer.tool_call("ls", argument_bytes=1, result_bytes=2, wall_ms=1)
    rows.append(timer.close())
    none = {"calls": 0, "tokens_in": 0, "tokens_out": 0}
    assert budget.check_budget(rows, none).status == "통과"
    assert budget.check_budget(rows, {**none, "tool_calls": 0}).status == "초과"
    forged = [
        {**row, "tokens_in_logical": 100, "tokens_out": 22} if row["row_type"] == "call" else row
        for row in rows
    ]
    with raises_code(BAD_REQUEST):
        budget.check_budget(forged, none)


def test_a_row_that_could_not_be_written_uses_no_number():
    writer, rows, timer = recorder()

    def fail(row):
        raise OSError("disk full")

    broken = MeterRecorder(timer, fail)
    with pytest.raises(OSError, match="disk full"):
        broken.call("generate", tokens_in_logical=1, tokens_out=1, wall_ms=1)
    assert broken.next_call_index == 1


def test_nothing_is_recorded_outside_a_segment():
    writer, rows, _ = recorder(segment=None)
    for arguments, options, method in (
        (args, opts, name) for name, (args, opts, _, _) in METHODS.items()
    ):
        with raises_code(BAD_REQUEST):
            getattr(writer, method)(*arguments, **options)
    with raises_code(BAD_REQUEST):
        with writer.feeding(ROOT):
            pass
    assert rows == []


# --- 문맥 -------------------------------------------------------------------------


def test_the_context_changes_only_inside_the_block():
    writer, rows, _ = recorder()
    with pytest.raises(RuntimeError):
        with writer.using(item_or_piece_id="q2", probe=False):
            writer.call("generate", tokens_in_logical=1, tokens_out=1, wall_ms=1)
            raise RuntimeError
    writer.call("generate", tokens_in_logical=1, tokens_out=1, wall_ms=1)
    found = [(row["item_or_piece_id"], row["probe"]) for row in rows]
    assert found == [("q2", False), ("q1", True)]
    assert writer.context == CONTEXT
    with pytest.raises(TypeError):
        with writer.using(gold="x"):
            pass


# 물은 차례가 없는 call 행의 bytes를 손으로 쓴 것(key는 정렬하고 빈칸이 없다)
WITHOUT_ASK_INDEX = (
    b'{"call_index":1,"call_kind":"loglik","clock_id":"clock-a","context_limit":null,"ext":null,'
    b'"item_or_piece_id":"q1","model_requested":null,"model_responded":null,"n_backward":0,'
    b'"n_forward":1,"origin":null,"probe":false,"retry_index":0,"row_type":"call",'
    b'"run_id":"r1","segment":"task","segment_seq":1,"tflop_est":null,"tokens_cache_read":0,'
    b'"tokens_cache_write":null,"tokens_in_logical":100,"tokens_in_uncached":100,'
    b'"tokens_out":5,"wall_ms":1}\n'
)


def test_the_ask_index_is_on_the_rows_of_its_block_only():
    writer, rows, _ = recorder(MeterContext(item_or_piece_id="q1"), segment="task")
    assert MeterContext().ask_index is None

    def both():
        writer.call("loglik", tokens_in_logical=100, tokens_out=5, wall_ms=1)
        writer.tool_call("ls", argument_bytes=0, result_bytes=9, wall_ms=1)

    both()
    with writer.using(item_or_piece_id="q2", ask_index=2):
        both()
        writer.write_step("train")  # call 행이 아닌 행에는 없다
        writer.state(StateSize())
        writer.store_move(source="lowered", target="resident", moved_bytes=1, wall_ms=1)
        with writer.using(ask_index=3):
            both()
        both()
    both()
    found = [(r["item_or_piece_id"], r.get("ask_index", "none")) for r in rows if "ext" in r]
    assert found == [
        *[("q1", "none")] * 2, *[("q2", 2)] * 2, *[("q2", 3)] * 2, *[("q2", 2)] * 2,
        *[("q1", "none")] * 2,
    ]  # fmt: skip
    assert ["ask_index" in r for r in rows if "ext" not in r] == [False] * 3
    # 값이 없으면 그 자리가 없던 때와 같은 bytes다
    assert ledger.encode_row(rows[0]) == WITHOUT_ASK_INDEX


@pytest.mark.parametrize("segment, value", [("task", 0), ("task", "1"), ("task", True),
                                            ("feed", 1), ("sleep", 1)])  # fmt: skip
def test_a_bad_ask_index_is_not_written(segment, value):
    writer, rows, _ = recorder(MeterContext(item_or_piece_id="q1"), segment=segment)
    for attempt in (
        lambda: writer.call("generate", tokens_in_logical=1, tokens_out=1, wall_ms=1),
        lambda: writer.tool_call("ls", argument_bytes=0, result_bytes=0, wall_ms=1),
    ):
        with writer.using(ask_index=value), raises_code(BAD_REQUEST):
            attempt()
    assert (rows, writer.next_call_index) == ([], 1)


def test_a_call_can_only_confirm_the_active_ask_index():
    writer, rows, _ = recorder(MeterContext(item_or_piece_id="q1", ask_index=2), segment="task")
    writer.call("generate", tokens_in_logical=1, tokens_out=1, wall_ms=1, ask_index=2)
    assert rows[0]["ask_index"] == 2

    for value in (1, True, "2"):
        with raises_code(BAD_REQUEST):
            writer.call("generate", tokens_in_logical=1, tokens_out=1, wall_ms=1, ask_index=value)
    assert len(rows) == writer.next_call_index - 1 == 1


def test_each_input_is_counted_and_named():
    """사용자의 답에는 조각의 id가 없다. 순번은 구간마다 1부터다."""
    writer, rows, timer = recorder(MeterContext())
    inputs = [(ROOT, "p1"), ("e" * 64, None), ("f" * 64, "p2")]
    for root_id, piece_id in inputs[:2]:
        with writer.feeding(root_id, piece_id):
            writer.call("embed", tokens_in_logical=1, tokens_out=0, wall_ms=1)
            writer.state(StateSize(state_bytes=1))
    rows.append(timer.close())
    timer.open("feed", "in")
    with writer.feeding(*inputs[2]):
        writer.state(StateSize(state_bytes=2))
    rows.append(timer.close())
    states = [row for row in rows if row["row_type"] == "state"]
    assert [(r["input_index"], r["root_id"], r["piece_id"]) for r in states] == [
        (1, ROOT, "p1"), (2, "e" * 64, None), (1, "f" * 64, "p2"),
    ]  # fmt: skip
    calls = [row["item_or_piece_id"] for row in rows if row["row_type"] == "call"]
    assert calls == ["p1", None]
    assert [row["n_inputs"] for row in rows if row["row_type"] == "segment"] == [2, 1]
    ledger.check_metrics(rows, complete=True, required_segments=("feed",))


def test_an_input_without_its_state_row_leaves_an_incomplete_ledger():
    for states in (0, 2):
        writer, rows, timer = recorder()
        with writer.feeding(ROOT):
            for _ in range(states):
                writer.state(StateSize())
        with raises_code(LEDGER_MISMATCH):
            ledger.check_metrics(
                [*rows, timer.close()], complete=True, required_segments=("feed",)
            )


@pytest.mark.parametrize("segment", ["prep", "sleep", "task"])
def test_inputs_are_fed_only_in_a_feed_segment(segment):
    writer, rows, timer = recorder(segment=segment)
    with raises_code(BAD_REQUEST):
        with writer.feeding(ROOT, "p1"):
            pass
    assert timer.current.n_inputs == 0
    writer.state(StateSize(state_bytes=9))  # 입력이 아닌 것의 뒤(Sleep 뒤 등)
    assert [rows[0][name] for name in ("input_index", "root_id", "piece_id")] == [None] * 3


def test_a_state_after_the_sleep_counts_for_the_peak():
    writer, rows, timer = recorder()
    with writer.feeding(ROOT):
        writer.state(StateSize(state_bytes=100))
    rows.append(timer.close())
    timer.open("sleep", "in")
    writer.state(StateSize(state_bytes=300))
    rows.append(timer.close())
    timer.open("task", "in")
    rows.append(timer.close())
    assert budget.budget_values(rows)["state_bytes"] == 300
    assert ledger.state_and_flops(rows)["state_bytes_end"] == 300


# --- 순수 함수 ----------------------------------------------------------------------


def test_the_row_functions_do_not_need_a_clock_or_a_recorder():
    stamp = {"run_id": "r1", "segment": "feed", "segment_seq": 2, "clock_id": "clock-a"}
    context = MeterContext(input_index=3, root_id=ROOT)
    rows = [
        meter.call_row(
            stamp, context, 1, "generate", tokens_in_logical=9, tokens_out=1, wall_ms=1,
            tokens_cache_read=4, n_forward=1, n_backward=0, tflop_est=None, retry_index=0,
        ),
        meter.tool_row(
            stamp, context, 2, "ls", argument_bytes=1, result_bytes=2, wall_ms=1, denied=False
        ),
        meter.state_row(stamp, context, StateSize()),
        meter.store_row(stamp, source="lowered", target="resident", moved_bytes=1, wall_ms=1),
        meter.write_row(stamp, "train", steps=1),
    ]  # fmt: skip
    for row in rows:
        ledger.check_row(row)
    assert [row["row_type"] for row in rows] == ["call", "call", "state", "store", "write"]


def test_the_size_of_a_state_is_recorded_without_loss():
    """`StateSize`에 값이 늘면 state 행에도 늘어야 한다."""
    size = StateSize(1, 2, 3, 4, 5, {"resident": 6, "lowered": 7, "archived": 8})
    row = meter.state_row({}, MeterContext(), size)
    assert {name: row[name] for name in size.to_record()} == size.to_record()
    stamp = {"row_type", "run_id", "segment", "segment_seq", "clock_id"}
    identity = {"input_index", "root_id", "piece_id"}
    assert set(ledger.ROW_COLUMNS["state"]) == stamp | identity | set(size.to_record())

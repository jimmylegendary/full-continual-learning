"""세션의 계량기: 계약의 기록기를 감싸 행을 바로 파일에 쓰고 여섯 상한의 누적을 본다.

행을 만드는 것은 계약의 `MeterRecorder`와 `SegmentClock`이다. 여기서는 그 행을 받아 셋을 한다.

1. `metrics.jsonl`에 바로 쓴다(`write_row`).
2. 메모리의 목록 `rows`에도 둔다. run을 닫을 때 파일과 견주는 쪽이 이것이다. 파일을 다시 읽어
   채우지 않는다.
3. 여섯 항목(calls, tokens_in, tokens_out, state_bytes, tool_calls, wall_ms)의 정확한 누적을
   계약의 `budget`과 같은 뜻으로 쌓아 상한과 견준다.

**예산은 넘기기 전에 막지 못한다. 넘긴 뒤의 다음을 막는다.** 연산의 양은 연산이 끝나야 알므로,
상한을 넘긴 연산은 이미 돌았고 그 행은 장부에 남는다. 그 기록에서 BUDGET_EXCEEDED를 올려 같은
요청의 다음 연산을 forward 앞에서 막고, 뒤의 요청은 `check_request`가 받은 자리에서 막는다. 예외를
기록기의 메서드가 돌아온 뒤에 올리는 것은 넘긴 행의 `call_index`가 쓰인 번호로 남아야 하기
때문이다. 군이 예외를 삼키고 모델을 또 부르면 그 연산은 돌고 행으로 남는다: forward 앞의 물음
(`check_op`)은 부를 수 있는 때인지만 보고 예산은 보지 않는다. 세션이 그 요청도 오류로 끝낸다.
상한을 넘긴 run이 INVALID인지는 채점이 장부에서 판정한다.

원시 출력의 줄은 예산만 넘긴 연산의 것도 남는다. 행을 낸 뒤의 실패(예산)와 원시 줄을 쓰지 못한 실패가
겹치면 앞의 것이 올라간다: 예산을 넘긴 것이 기록의 실패에 가리면 안 된다. 모델 연산은 backend가 그
차례를 지키고 도구 호출은 여기의 `tool_call`이 지킨다.

견주는 때는 행을 낸 직후와 요청을 받은 직후다. 묶음(`task_batch`)은 둘째 문항부터 군에 묻기 앞마다
요청을 받은 직후와 같은 대조를 한다. wall은 닫힌 구간의 합에 지금 열린 구간의 지난
시간을 더한 값이다. 요청을 받은 직후에 열려 있는 과제 구간은 세션이 마지막 답의 때까지만 세게
한다: 장부의 segment 행이 거기서 끝나므로, 그 뒤에 쉰 시간으로 막으면 장부만으로 하는 판정과
달라진다.

**state의 크기.** state가 커지는 자리마다 state 행이 있다: 넣은 입력마다, 투입의 끝, 철회·교체의
재구성, 복원. 뒤의 셋은 입력의 순번이 없는 행이다. 그래서 state_bytes도 장부만으로 판정된다.

**모델 연산을 받는 때.** 세션이 `window`를 연 동안이면서 구간이 열려 있을 때뿐이다(계약의
`GroupAdapter`). backend는 forward 앞에서 `check_op`를 부르고, 군이 직접 적는 셋(`tool_call`,
`write_step`, `store_move`)과 `tagged`도 같은 것을 본다. 거부한 것은 BAD_REQUEST이고 행도 원시 줄도
없으며 수만 센다(`refused`): 군이 창 밖에서 모델을 부르고 예외를 삼켜도 세션이 그것을 안다. 여는 중의
것은 세션이 직접 보고, 그 뒤의 것은 `check_refused`가 삼킨 거부를 다시 올린다.
`state`와 `call`은 보지 않는다. 앞의 것은 runtime이 적고, 뒤의 것은 이미 한 연산의 기록이다.
manifest를 봉인하기 전(`allow_rows` 전)에 온 행도 거부하고 센다(INTERNAL).

**이어하기.** 중단한 run을 잇는 프로세스는 앞 프로세스의 행(`rows`)에서 시작한다. 여섯 누적에 그
행이 모두 들고 `call_index`는 마지막 번호의 다음부터다.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager, suppress
from fractions import Fraction

from fcl.contracts import vocab
from fcl.contracts.adapter import StateSize
from fcl.contracts.budget import Budget
from fcl.contracts.clock import Segment, SegmentClock
from fcl.contracts.errors import BAD_REQUEST, BUDGET_EXCEEDED, INTERNAL, ContractError
from fcl.contracts.ledger import MODEL_OP_KINDS, exact, shown
from fcl.contracts.meter import MeterContext, MeterRecorder


def _outside_the_window() -> ContractError:
    return ContractError(
        BAD_REQUEST,
        "the model and the meter are used only during feed_piece, end_feed, retract_source, "
        "replace_source, sleep, store moves, ask or fork_probe in an open segment",
    )


class BudgetMeter:
    """`adapter.Meter`의 구현. 세션 하나에 하나다.

    `on_exceeded(항목들)`은 처음 넘겼을 때 한 번 불린다. `write_raw`는 원시 출력 한 줄을 받는다.
    `rows`는 앞 프로세스가 같은 run에 남긴 행이다. 다시 쓰지 않는다.
    """

    def __init__(
        self,
        clock: SegmentClock,
        budget: Budget,
        context: MeterContext,
        *,
        write_row: Callable[[Mapping], object],
        write_raw: Callable[[Mapping], object],
        on_exceeded: Callable[[tuple[str, ...]], object],
        rows: Iterable[Mapping] = (),
    ):
        self.clock = clock
        self.rows: list[dict] = []
        self.exceeded: tuple[str, ...] = ()  # 넘긴 항목. 한 번 넘기면 그대로다
        self.refused = 0  # 거부한 모델 연산과 행. 여는 중의 것이 있으면 세션을 열지 않는다
        self.open_tags = 0
        self._allowed = False
        self._window = False
        self._limits = {
            name: exact(limit) for name, limit in vars(budget).items() if limit is not None
        }
        self._used = dict.fromkeys(vocab.BUDGET_KEYS, Fraction())
        self._write_row = write_row
        self._write_raw = write_raw
        self._on_exceeded = on_exceeded
        for row in rows:
            self._keep(dict(row))
        self._last_call: dict | None = None
        last = max((row["call_index"] for row in self.rows if row["row_type"] == "call"), default=0)
        self._recorder = MeterRecorder(clock, self._emit, context, next_call_index=last + 1)
        self.using = self._recorder.using
        self.feeding = self._recorder.feeding

    def allow_rows(self) -> None:
        self._allowed = True

    # --- 모델 연산을 받는 때 -------------------------------------------------------------

    @contextmanager
    def window(self) -> Iterator[None]:
        """열린 구간에서 모델 연산과 군의 계량을 받는다.

        대상은 feed_piece, end_feed, retract_source, replace_source, sleep, store의 이동, ask,
        fork_probe다.
        """
        self._window = True
        try:
            yield
        finally:
            self._window = False

    def check_op(self) -> None:
        """모델 연산 하나의 forward 앞. 받을 때가 아니면 세고 BAD_REQUEST다."""
        if not (self._window and self._segment()):
            self.refused += 1
            raise _outside_the_window()

    def check_refused(self, before: int) -> None:
        """`refused`가 `before`이던 때 뒤로 `check_op`가 거부한 것이 있으면 그것과 같은 예외를 낸다."""
        if self.refused > before:
            raise _outside_the_window()

    def _segment(self) -> Segment | None:
        try:
            return self.clock.current
        except ContractError:  # 열린 구간이 없다
            return None

    # --- adapter.Meter --------------------------------------------------------------

    @contextmanager
    def tagged(self, /, **values) -> Iterator[None]:
        self.check_op()
        with self._recorder.tagged(**values):
            self.open_tags += 1
            try:
                yield
            finally:
                self.open_tags -= 1

    def call(self, call_kind: str, **amounts) -> None:
        self._last_call = None
        self._recorder.call(call_kind, **amounts)
        self._judge()

    def tool_call(self, tool: str, **amounts) -> None:
        """모델 연산이 아니라 raw_sink가 불리지 않는다. 원시 기록의 줄을 여기서 쓴다.

        행이나 예산의 예외가 있으면 원시 줄까지 쓴 뒤에 그것을 올린다. 둘 다 실패하면 원시 줄의
        실패가 아니라 그것이다(backend의 `_report`와 같은 차례다).
        """
        self.check_op()
        self._last_call = None
        raw = {"call_kind": "tool", "tool": tool}
        try:
            self._recorder.tool_call(tool, **amounts)
            self._judge()
        except BaseException:
            with suppress(Exception):
                self.raw_sink(raw)
            raise
        self.raw_sink(raw)

    def state(self, size: StateSize) -> None:
        self._recorder.state(size)
        self._judge()

    def store_move(self, **amounts) -> None:
        self.check_op()
        self._recorder.store_move(**amounts)
        self._judge()

    def write_step(self, call_kind: str, *, steps: int = 1) -> None:
        self.check_op()
        self._recorder.write_step(call_kind, steps=steps)
        self._judge()

    # --- 원시 출력 -------------------------------------------------------------------

    def raw_sink(self, raw: Mapping) -> None:
        """방금 낸 call 행의 번호와 문맥의 id를 붙여 넘긴다. 행이 없는 연산의 것은 버린다."""
        row, self._last_call = self._last_call, None
        if row is not None:
            own = {name: row[name] for name in ("call_index", "item_or_piece_id")}
            self._write_raw({**raw, **own})

    # --- 구간과 예산 ------------------------------------------------------------------

    def close_segment(self) -> dict:
        """열린 구간을 닫고 segment 행을 낸다. 상한은 견주기만 한다: `raise_if_exceeded`를 뒤에
        부른다. 구간의 끝은 연산이 아니고, 닫은 뒤에 할 일이 남은 요청이 있다."""
        row = self.clock.close()
        self._emit(row)
        self._compare()
        return row

    def check_request(self) -> None:
        """요청을 받은 직후. 넘겼으면 BUDGET_EXCEEDED. 열린 구간의 끝은 시계의 지금이다."""
        self._judge()

    def raise_if_exceeded(self) -> None:
        if self.exceeded:
            raise ContractError(
                BUDGET_EXCEEDED, f"over the limit of {', '.join(self.exceeded)}"
            )

    def used(self) -> dict:
        """닫힌 구간까지의 사용량. 계약의 `budget_values`와 같은 꼴이다."""
        return {name: shown(value) for name, value in self._used.items()}

    # ------------------------------------------------------------------------------

    def _emit(self, row: dict) -> None:
        if not self._allowed:
            self.refused += 1
            raise ContractError(INTERNAL, "nothing is metered before the manifest is sealed")
        self._write_row(row)
        self._keep(row)

    def _keep(self, row: dict) -> None:
        self.rows.append(row)
        self._count(row)

    def _count(self, row: Mapping) -> None:
        """`budget._exact_values`와 같은 뜻으로 한 행을 더한다."""
        used, kind = self._used, row["row_type"]
        if kind == "call":
            self._last_call = dict(row)
            if row["call_kind"] in MODEL_OP_KINDS:
                used["calls"] += 1
                used["tokens_in"] += row["tokens_in_logical"]
                used["tokens_out"] += row["tokens_out"]
            elif row["call_kind"] == "tool":
                used["tool_calls"] += 1
        elif kind == "state":
            used["state_bytes"] = max(used["state_bytes"], Fraction(row["state_bytes"]))
        elif kind == "segment":
            used["wall_ms"] += exact(row["wall_ms"])

    def _compare(self) -> None:
        if self.exceeded:
            return
        used = dict(self._used)
        if segment := self._segment():
            used["wall_ms"] += exact(self.clock.elapsed_ms(segment.start))
        self.exceeded = tuple(name for name, limit in self._limits.items() if used[name] > limit)
        if self.exceeded:
            self._on_exceeded(self.exceeded)

    def _judge(self) -> None:
        self._compare()
        self.raise_if_exceeded()

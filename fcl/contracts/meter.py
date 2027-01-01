"""계량기(`adapter.Meter`)와 장부(`ledger`)의 대응.

기록 메서드 한 번이 `metrics.jsonl`의 행 하나다. 행 함수들은 순수 함수이고, `MeterRecorder`는 시계와
문맥으로 나머지 칸을 채워 받은 함수(`emit`)에 행을 넘긴다. 여기서는 파일에 쓰지 않고 예산에서
멈추지도 않는다. 둘 다 runtime의 일이다: `emit`이 파일에 쓰고, 상한에서는 `emit`이나 `Meter`를
감싼 쪽이 BUDGET_EXCEEDED를 낸다.

| `Meter`의 메서드 | 행 |
|---|---|
| call | call. `tokens_in_uncached`는 `tokens_in_logical − tokens_cache_read`. tool은 거부한다 |
| tool_call | call. `call_kind`는 tool, token 칸은 0, 내역은 `ext`에 |
| state | state. `StateSize`의 여섯 값과, 입력 하나를 넣은 뒤이면 어느 입력인지 |
| store_move | store |
| write_step | write |

segment 행은 `clock.SegmentClock.close`가 만든다. 시험용과 실제의 계량기가 같은 행을 만들도록
행의 모양은 여기에만 적는다.

**문맥.** 군과 backend는 문항이나 조각의 id, 그 문항을 묻는 차례, probe 여부, origin, 모델 이름,
context 한도, 몇 번째 입력인지를 계량기에 알리지 않는다. runtime이 `MeterContext`로 정해 두고,
문항 하나나 조각 하나 동안만 `using`이나 `feeding`으로 바꾼다.

**투입.** 입력 하나를 `feeding` 안에서 넣고 그 안에서 `state`를 꼭 한 번 부른다. 빠뜨리거나 두 번
부르면 `ledger.check_metrics`가 완전하지 않은 장부로 거부한다. 투입 구간이지만 `feeding` 밖에서
부른 `state`는 입력 하나의 것이 아닌 크기다(투입이 끝난 뒤, 철회·교체·복원으로 다시 만든 뒤).
`input_index`, `root_id`, `piece_id`가 모두 null이고 몇 번이든 된다. 투입 구간 밖(Sleep 뒤 등)의
`state`도 입력이 아닌 state의 크기이고 `input_index`가 null이다.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace

from fcl.contracts.adapter import StateSize
from fcl.contracts.canon import check_record, closed_object, compile_schema, json_bytes
from fcl.contracts.clock import SegmentClock
from fcl.contracts.errors import BAD_REQUEST, ContractError
from fcl.contracts.ledger import EXT_FIELDS, check_row

_TAG_FIELDS = ("loop_count", "depth", "case", "load_ms")
_TAG_VALUES = compile_schema(closed_object({}, {name: EXT_FIELDS[name] for name in _TAG_FIELDS}))


@dataclass(frozen=True)
class MeterContext:
    """call과 state 행을 채우는 문맥. `ext`는 `tagged` 안의 모델 call 행에만 적는다.

    `ask_index`는 그 (문항, 칸)을 물은 차례이고 1부터다. 과제 구간에서만 준다. None이면 행에 그
    key가 없다(`ledger.answer_requests`가 이 값으로 후보 묶음을 센다).
    """

    item_or_piece_id: str | None = None
    probe: bool = False
    origin: str | None = None
    model_requested: str | None = None
    model_responded: str | None = None
    context_limit: int | None = None
    ask_index: int | None = None
    input_index: int | None = None
    root_id: str | None = None
    piece_id: str | None = None
    ext: Mapping[str, str | int | float] | None = None


# --- 행 함수. `stamp`는 run_id와 구간(`SegmentClock.stamp`)이다 ---------------------------


def _ask_index(context: MeterContext) -> dict:
    """call 행의 선택 자리. 값이 없으면 key도 없다."""
    return {} if context.ask_index is None else {"ask_index": context.ask_index}


def call_row(
    stamp: Mapping,
    context: MeterContext,
    call_index: int,
    call_kind: str,
    *,
    tokens_in_logical: int,
    tokens_out: int,
    wall_ms: float,
    tokens_cache_read: int,
    n_forward: int,
    n_backward: int,
    tflop_est: float | None,
    retry_index: int,
    forward_context_tokens: Sequence[int] | None = None,
) -> dict:
    """모델 연산 한 건. cache에 쓴 token 수는 계량기가 받지 않으므로 모름(null)이다."""
    return {
        "row_type": "call",
        **stamp,
        "call_index": call_index,
        "item_or_piece_id": context.item_or_piece_id,
        "call_kind": call_kind,
        "tokens_in_logical": tokens_in_logical,
        "tokens_in_uncached": tokens_in_logical - tokens_cache_read,
        "tokens_cache_read": tokens_cache_read,
        "tokens_cache_write": None,
        "tokens_out": tokens_out,
        "context_limit": context.context_limit,
        "wall_ms": wall_ms,
        "tflop_est": tflop_est,
        "n_forward": n_forward,
        "n_backward": n_backward,
        "retry_index": retry_index,
        "probe": context.probe,
        "origin": context.origin,
        "model_requested": context.model_requested,
        "model_responded": context.model_responded,
        "ext": dict(context.ext) if context.ext else None,
        **_ask_index(context),
        **({} if forward_context_tokens is None else {
            "forward_context_tokens": list(forward_context_tokens),
        }),
    }


def tool_row(
    stamp: Mapping,
    context: MeterContext,
    call_index: int,
    tool: str,
    *,
    argument_bytes: int,
    result_bytes: int,
    wall_ms: float,
    denied: bool,
) -> dict:
    """도구 호출 한 건. 모델이 한 일이 아니므로 모델과 연산량의 칸은 비운다."""
    return {
        "row_type": "call",
        **stamp,
        "call_index": call_index,
        "item_or_piece_id": context.item_or_piece_id,
        "call_kind": "tool",
        "tokens_in_logical": 0,
        "tokens_in_uncached": 0,
        "tokens_cache_read": 0,
        "tokens_cache_write": 0,
        "tokens_out": 0,
        "context_limit": None,
        "wall_ms": wall_ms,
        "tflop_est": None,
        "n_forward": None,
        "n_backward": None,
        "retry_index": 0,
        "probe": context.probe,
        "origin": None,
        "model_requested": None,
        "model_responded": None,
        "ext": {
            "tool": tool,
            "argument_bytes": argument_bytes,
            "result_bytes": result_bytes,
            "denied": denied,
        },
        **_ask_index(context),
    }


def state_row(stamp: Mapping, context: MeterContext, size: StateSize) -> dict:
    return {
        "row_type": "state",
        **stamp,
        "input_index": context.input_index,
        "root_id": context.root_id,
        "piece_id": context.piece_id,
        **size.to_record(),
    }


def store_row(
    stamp: Mapping, *, source: str, target: str, moved_bytes: int, wall_ms: float
) -> dict:
    return {
        "row_type": "store",
        **stamp,
        "source": source,
        "target": target,
        "moved_bytes": moved_bytes,
        "wall_ms": wall_ms,
    }


def write_row(stamp: Mapping, call_kind: str, *, steps: int) -> dict:
    return {"row_type": "write", **stamp, "call_kind": call_kind, "steps": steps}


# --- 기록기 -------------------------------------------------------------------------


class MeterRecorder:
    """`adapter.Meter`의 구현. 검사한 행을 `emit`에 넘긴다.

    행이 틀리거나 `emit`이 실패하면 `call_index`를 쓰지 않으므로 번호에 빈자리가 생기지 않는다.
    run을 이어서 도는 프로세스는 앞 프로세스가 쓴 다음 번호를 `next_call_index`로 준다.
    """

    def __init__(
        self,
        clock: SegmentClock,
        emit: Callable[[dict], object],
        context: MeterContext = MeterContext(),
        *,
        next_call_index: int = 1,
    ):
        self.context = context
        self.next_call_index = next_call_index
        self._clock = clock
        self._emit = emit

    def _stamp(self) -> dict:
        return {"run_id": self._clock.run_id, **self._clock.stamp()}

    def _write(self, row: dict) -> None:
        check_row(row)
        self._emit(row)
        if row["row_type"] == "call":
            self.next_call_index += 1

    @contextmanager
    def using(self, **changes) -> Iterator[None]:
        """블록 안에서만 문맥을 바꾼다."""
        before = self.context
        self.context = replace(before, **changes)
        try:
            yield
        finally:
            self.context = before

    @contextmanager
    def tagged(self, /, **values) -> Iterator[None]:
        """모델 call 행의 확장 칸을 블록 동안만 채운다."""
        json_bytes(values)  # JSON으로 쓸 수 없는 값은 스키마의 수 비교 앞에서 거부한다.
        check_record(values, _TAG_VALUES, "meter tag")
        outer = self.context.ext or {}
        if repeated := outer.keys() & values.keys():
            raise ContractError(BAD_REQUEST, f"meter tags already set: {', '.join(sorted(repeated))}")
        with self.using(ext={**outer, **values}):
            yield

    @contextmanager
    def feeding(self, root_id: str, piece_id: str | None = None) -> Iterator[None]:
        """입력 하나를 넣는 동안. 투입 구간의 입력 수를 하나 늘리고 순번을 정한다.

        세계의 조각이 아닌 입력(사용자의 답)은 `piece_id`가 없다.
        """
        segment = self._clock.current
        if segment.name != "feed":
            raise ContractError(BAD_REQUEST, f"an input is not fed in a {segment.name} segment")
        segment.add_inputs()
        with self.using(
            input_index=segment.n_inputs,
            root_id=root_id,
            piece_id=piece_id,
            item_or_piece_id=piece_id,
        ):
            yield

    def call(
        self,
        call_kind: str,
        *,
        tokens_in_logical: int,
        tokens_out: int,
        wall_ms: float,
        tokens_cache_read: int = 0,
        n_forward: int = 1,
        n_backward: int = 0,
        tflop_est: float | None = None,
        retry_index: int = 0,
        ask_index: int | None = None,
        forward_context_tokens: Sequence[int] | None = None,
    ) -> None:
        """모델 연산이나 임베딩 한 건. 도구 호출은 `tool_call`로만 적는다(아니면 BAD_REQUEST).

        과제 구간에서 probe가 아닌 loglik은 문맥에 문항 id가 있어야 한다(`ledger.check_row`).
        `ask_index`를 주면 계량기 문맥의 순번과 맞아야 한다. 행에는 문맥의 순번을 적는다.
        """
        if call_kind == "tool":
            raise ContractError(BAD_REQUEST, "a tool call is recorded with tool_call")
        if ask_index is not None and (
            type(ask_index) is not int or self.context.ask_index != ask_index
        ):
            raise ContractError(BAD_REQUEST, "ask_index does not match the active meter context")
        self._write(
            call_row(
                self._stamp(),
                self.context,
                self.next_call_index,
                call_kind,
                tokens_in_logical=tokens_in_logical,
                tokens_out=tokens_out,
                wall_ms=wall_ms,
                tokens_cache_read=tokens_cache_read,
                n_forward=n_forward,
                n_backward=n_backward,
                tflop_est=tflop_est,
                retry_index=retry_index,
                forward_context_tokens=forward_context_tokens,
            )
        )

    def tool_call(
        self,
        tool: str,
        *,
        argument_bytes: int,
        result_bytes: int,
        wall_ms: float,
        denied: bool = False,
    ) -> None:
        self._write(
            tool_row(
                self._stamp(),
                self.context,
                self.next_call_index,
                tool,
                argument_bytes=argument_bytes,
                result_bytes=result_bytes,
                wall_ms=wall_ms,
                denied=denied,
            )
        )

    def state(self, size: StateSize) -> None:
        self._write(state_row(self._stamp(), self.context, size))

    def store_move(self, *, source: str, target: str, moved_bytes: int, wall_ms: float) -> None:
        self._write(
            store_row(
                self._stamp(),
                source=source,
                target=target,
                moved_bytes=moved_bytes,
                wall_ms=wall_ms,
            )
        )

    def write_step(self, call_kind: str, *, steps: int = 1) -> None:
        self._write(write_row(self._stamp(), call_kind, steps=steps))

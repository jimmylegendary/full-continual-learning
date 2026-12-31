"""runtime 프로세스의 통신: 표준 입력에서 한 줄 읽고 표준 출력에 한 줄 답한다(docs/22 C2).

요청은 받은 차례로 하나씩 처리한다. 표준 출력에는 응답의 JSON 줄만 나가고 기록은 표준 오류로
간다. 군은 등록표(`registry.GROUP_ADAPTERS`)에서, backend는 `fcl.runtime.backend.loader`에서 찾는다.
다른 것을 쓰는 길은 `serve`의 인자뿐이고 시험이 대역을 넘길 때만 쓴다. 환경 변수나 명령 옵션으로는
바꿀 수 없다.

세션 전의 models_check와 status는 run을 만들지 않고 파일을 쓰지 않는다. 세션 전의 models_check는
backend를 열어 값을 읽고 놓는다. 세션이 쓸 backend는 session_start가 따로 연다. 세션이 열려 있는
동안의 models_check는 모델을 하나 더 올리지 않고 그 세션의 backend로 답한다: 요청이 생략한 것은
세션의 것으로 보고, 적은 것이 세션의 것과 다르면 BAD_REQUEST다.

shutdown에 답하면 끝난다. run을 닫을지 중단할지는 설정의 `on_shutdown`이 정한다(`session`).
shutdown 없이 입력이 끝나면, 열린 세션의 run은 `DONE`도 중단 이벤트도 없이 남고 종료 코드는 1이다:
끝까지 돈 run이나 이을 수 있는 run으로 보이면 안 된다.
"""

from __future__ import annotations

import gc
import os
import sys
import time
import traceback
from collections.abc import Callable, Mapping
from typing import BinaryIO

from fcl.contracts.adapter import Backend
from fcl.contracts.errors import INTERNAL, ContractError, FormatError
from fcl.contracts.protocol import (
    Request,
    Response,
    State,
    decode_line,
    encode_line,
    next_state,
    req_id_of,
)
from fcl.contracts.registry import GROUP_ADAPTERS
from fcl.runtime import guard
from fcl.runtime.config import RunConfig
from fcl.runtime.facts import utc_now as _utc_now
from fcl.runtime.session import Session, check_opened, reply


def claim_stdout() -> BinaryIO:
    """응답만 나가는 표준 출력. 이 뒤로 이 프로세스가 표준 출력에 쓰는 글은 표준 오류로 간다."""
    sys.stdout.flush()
    stream = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    return stream


class _NoMeter:
    """models_check의 계량기. 값만 읽고 모델을 부르지 않으므로 어떤 행도 받지 않는다."""

    def _refuse(self, *args, **kwargs):
        raise ContractError(INTERNAL, "models_check does not use the model")

    call = tool_call = state = store_move = write_step = tagged = _refuse


def _model_data(backend: Backend) -> dict:
    """models_check의 응답."""
    return {
        "model": dict(backend.model_record),
        "device": backend.spec.device,
        "dtype": backend.spec.dtype,
        "served_w": backend.spec.served_w,
        "model_max_context": backend.model_max_context,
        "abilities": list(backend.abilities),
    }


class _Runtime:
    def __init__(
        self,
        *,
        config: RunConfig,
        groups: Mapping[str, str],
        open_backend: Callable[..., Backend] | None,
        code_state: Mapping | None,
        monotonic_ns: Callable[[], int],
        utc_now: Callable[[], str],
    ):
        self.session: Session | None = None
        self.ended = False
        self._config = config
        self._open = open_backend
        self._given = {
            "config": config,
            "groups": groups,
            "code_state": code_state,
            "monotonic_ns": monotonic_ns,
            "utc_now": utc_now,
        }
        self._blocked_early = 0  # 세션을 여는 동안 막은 정답 폴더의 열기

    @property
    def state(self) -> State:
        return State.BEFORE_SESSION if self.session is None else self.session.state

    def oracle_blocked(self) -> None:
        print("fcl-runtime: refused to open a file under a folder named oracle", file=sys.stderr)
        if self.session is None:
            self._blocked_early += 1
        else:
            self.session.oracle_blocked()

    def answer(self, line: bytes) -> Response:
        """한 줄에 답한다. 어떤 예외도 밖으로 내지 않는다."""
        record, req_id = None, None
        try:
            record = decode_line(line)
            req_id = req_id_of(record)
            request = Request.from_record(record)
            return self._run(request)
        except ContractError as error:
            return Response(req_id, None, error=ContractError(error.code, error.message or "?"))
        except Exception as error:
            traceback.print_exc()  # 표준 오류
            return Response(
                req_id, None, error=ContractError(INTERNAL, type(error).__name__)
            )

    def _run(self, request: Request) -> Response:
        op, payload, session = request.op, request.payload, self.session
        if op == "shutdown":
            self.ended = True
            if session is not None:
                session.close()
                self.session = None
            return reply(request, {})
        if op == "status":
            data = None if session is None else session.status_data()
            return reply(request, {"pid": os.getpid(), "state": self.state, "session": data})
        if session is not None:
            session.check_running()
        if op == "models_check":
            return reply(request, self._models_check(payload))
        if session is None or op == "session_start":
            next_state(self.state, op, (), payload)  # 세션 전에는 session_start만 지나간다
            self._blocked_early = 0
            session = Session(payload, open_backend=self._backend_opener(), **self._given)
            try:
                started = reply(request, session.start_data())
                for _ in range(self._blocked_early):
                    session.oracle_blocked()
            except BaseException:  # 열린 세션으로 답하지 못했다. 시작한 것이 남지 않게 한다
                session.abandon()
                raise
            self.session = session
            return started
        return session.handle(request)

    def _backend_opener(self) -> Callable[..., Backend]:
        if self._open is None:
            from fcl.runtime.backend.loader import open_backend  # torch를 올린다

            self._open = open_backend
        return self._open

    def _models_check(self, payload: Mapping) -> dict:
        placement = {name: payload.get(name) for name in ("device", "dtype", "served_w")}
        if self.session is not None:
            backend = self.session.backend
            model_id, _, revision = payload["base"].removeprefix("local:").partition("@")
            asked = {"model_id": model_id, "revision": revision or None, **placement}
            other = [
                name
                for name, value in asked.items()
                if value is not None and value != getattr(backend.spec, name)
            ]
            if other:
                raise FormatError(f"the open session has another {', '.join(other)}")
            return _model_data(backend)
        from fcl.runtime.backend.loader import spec_from_base

        asked = spec_from_base(payload["base"], model_dir=self._config.model_dir, **placement)
        backend = self._backend_opener()(asked, _NoMeter(), model_dir=self._config.model_dir)
        try:
            check_opened(asked, backend)
            return _model_data(backend)
        finally:
            del backend  # 계약의 backend에는 닫는 메서드가 없다
            gc.collect()


def serve(
    stdin: BinaryIO,
    stdout: BinaryIO,
    *,
    config: RunConfig | None = None,
    groups: Mapping[str, str] | None = None,
    open_backend: Callable[..., Backend] | None = None,
    code_state: Mapping | None = None,
    monotonic_ns: Callable[[], int] | None = None,
    utc_now: Callable[[], str] | None = None,
) -> int:
    """shutdown이나 입력의 끝까지 처리하고 종료 코드를 돌려준다. 두 스트림은 binary다.

    `config`가 없으면 세계 없는 세션이다. 나머지 인자는 시험이 대역을 넘기는 자리다: 군의 등록표,
    backend를 여는 함수(`loader.open_backend`와 같은 signature), manifest의 `code`, 구간 시계가
    받는 단조 시계(ns)와 벽시계(UTC 글).
    """
    runtime = _Runtime(
        config=config or RunConfig(),
        groups=GROUP_ADAPTERS if groups is None else groups,
        open_backend=open_backend,
        code_state=code_state,
        monotonic_ns=monotonic_ns or time.monotonic_ns,
        utc_now=utc_now or _utc_now,
    )
    try:
        with guard.watching(runtime.oracle_blocked):
            while line := stdin.readline():
                response = runtime.answer(line)
                stdout.write(encode_line(response))
                stdout.flush()
                if runtime.ended:
                    return 0 if response.ok else 1
        if runtime.session is not None:
            print("fcl-runtime: the input ended with a session open; no DONE", file=sys.stderr)
            return 1
        return 0
    finally:
        if runtime.session is not None:
            runtime.session.release()

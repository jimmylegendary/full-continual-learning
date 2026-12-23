"""세션 하나: 상태 전이, 칸, 구간 시계, state digest(docs/18 §2.1·§5.1·§10.1).

runtime은 군이 무엇인지 모른다. 군의 어댑터에는 조각과 질문을 하나씩 넘기고, 어느 칸의 어느
조각·문항인지는 여기서 정한다.

**여는 차례.** 요청과 설정의 검사 → backend 열기 → 어댑터 열기 → manifest 봉인 → 준비 구간의
행 → 응답. 봉인 앞에는 run 폴더에 아무것도 쓰지 않고, 그 사이에 군이 모델을 부르면 세션을 열지
않는다. 모델 적재는 준비 구간의 시간이다. 봉인한 뒤에는 준비 구간이 wall 상한을 이미 넘겼어도
세션을 열고 다음 요청에서 막는다: 그래야 그 run도 닫혀서 `DONE`이 남는다.

**칸.** 차례는 설정의 칸 목록이다. 지금까지 받은 서로 다른 조각의 수를 칸의 누적 조각 수와 견주어
경계를 지킨다. 다음 칸은 과제 뒤의 `reopen: true`인 요청이 연다: 새 조각이 있으면
experience_add, 없으면 end_feed 하나다. 앞 칸에서 과제를 받았는지는 여기서 보지 않는다(닫을 때의
자기 점검이 잡는다). 세계 없는 세션은 칸이 `in` 하나이고 경계가 없으며, 다시 연 투입도 같은 칸이다.

**구간.** 투입은 첫 조각을 받은 때부터 end_feed의 처리가 끝난 때까지, 과제는 첫 질문을 받은 때부터
마지막 답까지다. 과제 구간은 다음 투입이나 shutdown이 와야 끝난 줄 알므로 마지막 답의 때를 적어
두었다가 그때로 닫는다.

**state digest.** 과제 구간을 열 때 한 번 재고, 질문마다 답한 뒤와 구간을 닫을 때 다시 재어 같은지
본다. 질문의 앞 값은 구간을 열 때나 앞 질문 뒤에 잰 값이다. 다르면 STATE_MUTATED이고 그 뒤로
status와 shutdown만 받으며 `DONE`은 INVALID다. state를 바꾸는 요청이 도중에 예외로 끝나도 state를
믿을 수 없으므로 같다. 예산에 걸린 것은 여기에 들지 않는다.

save, restore, source_retract, source_replace와 능력이 있어야 하는 op(fork_probe, diff, sleep, store)는
아직 구현이 없어 UNSUPPORTED_OP로 답한다. checkpoint도 아직 받지 않는다.
"""

from __future__ import annotations

import os
import shutil
from collections import Counter
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

from fcl.contracts import registry
from fcl.contracts.adapter import (
    Answer,
    Backend,
    BackendSpec,
    GroupAdapter,
    SessionSpec,
    StateSize,
)
from fcl.contracts.budget import Budget
from fcl.contracts.canon import hash_obj, json_bytes, parse_json, root_id
from fcl.contracts.clock import SegmentClock
from fcl.contracts.errors import (
    BUDGET_EXCEEDED,
    FEED_CLOSED,
    INTERNAL,
    REVISION_MISMATCH,
    STATE_MUTATED,
    UNSUPPORTED_OP,
    ContractError,
    FormatError,
)
from fcl.contracts.files import Question
from fcl.contracts.meter import MeterContext
from fcl.contracts.protocol import Request, Response, State, next_state
from fcl.contracts.vocab import RENDERINGS
from fcl.runtime.code_state import lock_sha256, read_code_state
from fcl.runtime.config import RunConfig
from fcl.runtime.facts import host_state
from fcl.runtime.manifest import is_run_id
from fcl.runtime.meter import BudgetMeter
from fcl.runtime.paths import check_under_results, runs_dir
from fcl.runtime.recorder import RunRecorder, build_run_manifest
from fcl.runtime.source_ledger import SourceLedger


def reply(request: Request, data: Mapping, usage: Mapping | None = None) -> Response:
    """그 요청에 맞는 성공 응답. 맞지 않으면 요청이 아니라 답을 만든 쪽의 잘못이다(INTERNAL)."""
    record = {"req_id": request.req_id, "ok": True, "data": data, "usage": usage, "error": None}
    try:
        return Response.from_record(parse_json(json_bytes(record)), request)
    except FormatError as error:
        raise ContractError(INTERNAL, f"{request.op}: {error.message}") from None


def check_opened(asked: BackendSpec, backend: Backend) -> None:
    """backend가 연 것이 청한 것인가. 다른 자리에 올린 모델의 수는 다른 조건의 것이다."""
    opened, record = backend.spec, backend.model_record
    if not asked.model_id == opened.model_id == record["id"]:
        raise ContractError(REVISION_MISMATCH, "the backend opened another model")
    if opened.revision != record["revision"] or asked.revision not in (None, opened.revision):
        raise ContractError(REVISION_MISMATCH, "the backend opened another revision")
    for name in ("device", "dtype", "served_w"):
        if getattr(opened, name) != getattr(asked, name):
            raise ContractError(INTERNAL, f"the backend opened another {name}")


def arm_settings(adapter: GroupAdapter) -> tuple[Mapping, str]:
    """arm의 설정과 그 hash. runtime이 arm 설정을 얻는 유일한 자리다.

    계약에 아직 자리가 없어 어댑터의 `arm_manifest()`를 이름으로 찾는다. JSON으로 쓸 수 있는
    mapping이고 run manifest의 decode에 적을 `max_new_tokens`가 꼭 있어야 한다. `stop_rule`은
    없으면 backend의 기본값이다.
    """
    settings = getattr(adapter, "arm_manifest", dict)()
    if not isinstance(settings, Mapping) or "max_new_tokens" not in settings:
        raise ContractError(INTERNAL, "the group gives no arm manifest with max_new_tokens")
    return settings, hash_obj(settings)


class _WorkTime:
    """구간 시계가 읽는 두 시계. `at` 안에서는 적어 둔 때를 돌려준다."""

    def __init__(self, monotonic_ns: Callable[[], int], utc_now: Callable[[], str]):
        self._sources = (monotonic_ns, utc_now)
        self._held: tuple[int, str] | None = None

    def now(self) -> tuple[int, str]:
        return self.monotonic_ns(), self.utc_now()

    def monotonic_ns(self) -> int:
        return self._sources[0]() if self._held is None else self._held[0]

    def utc_now(self) -> str:
        return self._sources[1]() if self._held is None else self._held[1]

    @contextmanager
    def at(self, moment: tuple[int, str]) -> Iterator[None]:
        self._held = moment
        try:
            yield
        finally:
            self._held = None


def _is_free(path: Path) -> bool:
    return not path.exists() or (path.is_dir() and not any(path.iterdir()))


def _checked_spec(payload: Mapping, config: RunConfig) -> SessionSpec:
    """요청과 설정의 검사 가운데 파일과 모델을 열지 않고 할 수 있는 것. 경로는 푼 것으로 바꾼다."""
    spec = SessionSpec(**payload)
    registry.check_arm(spec.group, spec.arm)
    if spec.checkpoint is not None:
        raise FormatError("checkpoint: this runtime does not read one yet")
    if (spec.seeds["world_seed"] is None) != (config.world is None):
        raise FormatError("world_seed goes with the world of the config, and only with it")
    run_dir = check_under_results(spec.run_dir, os.environ)
    runs_dir(run_dir.parent, os.environ)  # 결과 폴더 자체는 run 폴더가 될 수 없다
    state_dir = check_under_results(spec.state_dir, os.environ)
    if not is_run_id(run_dir.name):
        raise FormatError("the name of the run folder is the run id and has another form")
    if run_dir.is_relative_to(state_dir) or state_dir.is_relative_to(run_dir):
        raise FormatError("the run folder and the state folder are apart")
    if not _is_free(run_dir):
        raise FormatError("the run folder is already used")
    if not _is_free(state_dir):
        raise FormatError("the state folder is not empty")
    return replace(spec, run_dir=str(run_dir), state_dir=str(state_dir))


class Session:
    """만들면 열린 세션이다. 어디서 실패하든 run 폴더는 만들어지지 않는다."""

    def __init__(
        self,
        payload: Mapping,
        *,
        config: RunConfig,
        groups: Mapping[str, str],
        open_backend: Callable[..., Backend],
        code_state: Mapping | None,
        monotonic_ns: Callable[[], int],
        utc_now: Callable[[], str],
    ):
        adapter_class = registry.load_group_adapter(payload["group"], groups)
        self.spec = spec = _checked_spec(payload, config)
        self.config = config
        self.state = State.FEED_OPEN
        code = dict(code_state) if code_state is not None else read_code_state()
        lock, host = lock_sha256(), host_state()
        # DONE을 INVALID로 만들 까닭. 자기 점검의 것은 닫을 때 더해진다.
        self._reasons = ["the code is not the one of its commit (dirty)"] if code["dirty"] else []
        self._broken: ContractError | None = None
        self._changing = False  # state를 바꾸는 요청이 일을 시작했다
        self._place = 0  # 설정의 칸 목록에서 지금 칸의 자리
        self._segment: str | None = None  # 열린 구간
        self._size = StateSize()  # 계약의 open_session은 빈 state로 시작한다
        self._asks: Counter = Counter()  # (문항, 칸)마다 물은 횟수
        self._asked_here: set[str] = set()  # 열린 과제 구간에서 물은 문항

        run_dir, state_dir = Path(spec.run_dir), Path(spec.state_dir)
        self._time = _WorkTime(monotonic_ns, utc_now)
        self.clock = SegmentClock(
            run_dir.name, monotonic_ns=self._time.monotonic_ns, utc_now=self._time.utc_now
        )
        self.recorder = RunRecorder(run_dir, utc_now=utc_now)
        self.meter = BudgetMeter(
            self.clock,
            Budget.from_mapping(spec.budget),
            MeterContext(
                model_requested=spec.backend.model_id,
                model_responded=spec.backend.model_id,
                context_limit=spec.served_w,
            ),
            write_row=self.recorder.row,
            write_raw=self.recorder.raw,
            on_exceeded=lambda items: self.recorder.event(
                "budget-exceeded", reason=", ".join(items)
            ),
        )
        self.clock.open("prep")
        existed = state_dir.exists()
        state_dir.mkdir(parents=True, exist_ok=True)
        # 기록 파일은 하나만 만들 수 있다. 실패하면 다른 세션의 폴더이므로 아무것도 지우지 않는다.
        self.ledger = SourceLedger(state_dir, utc_now=utc_now)
        try:
            self.backend = open_backend(
                spec.backend, self.meter, model_dir=config.model_dir, raw_sink=self.meter.raw_sink
            )
            check_opened(spec.backend, self.backend)
            self.adapter = adapter_class()
            self.adapter.open_session(spec, self.backend, self.meter)
            self.capabilities = self.adapter.capabilities().names
            if len(config.tiers) > 1 and "reopen_feed" not in self.capabilities:
                raise ContractError(
                    UNSUPPORTED_OP, "more than one tier needs the capability reopen_feed"
                )
            settings, self.arm_manifest_sha256 = arm_settings(self.adapter)
            self._digest = self.adapter.state_digest()
            if self.meter.refused_rows:
                raise ContractError(INTERNAL, "the group used the model while it was opening")
            manifest = build_run_manifest(
                run_id=run_dir.name,
                created_at=utc_now(),
                spec=spec,
                config=config,
                backend=self.backend,
                code=code,
                lock_sha256=lock,
                arm_manifest=settings,
                arm_manifest_sha256=self.arm_manifest_sha256,
            )
            self.recorder.seal(
                manifest, host=host, pid=os.getpid(), state_digest=self._digest
            )
        except BaseException:
            shutil.rmtree(state_dir, ignore_errors=True)
            if existed:  # 비어 있던 폴더다
                state_dir.mkdir(exist_ok=True)
            raise
        self.meter.allow_rows()
        try:
            self.meter.state(self._size)
        except ContractError as error:
            if error.code != BUDGET_EXCEEDED:
                raise
        self.meter.close_segment()

    # --- 관리 -------------------------------------------------------------------------

    @property
    def tier(self) -> str:
        return self.config.tiers[self._place].name

    def start_data(self) -> dict:
        opened = self.backend.spec
        return {
            "pid": os.getpid(),
            "run_id": self.clock.run_id,
            "group": self.spec.group,
            "arm": self.spec.arm,
            "model": dict(self.backend.model_record),
            "checkpoint_sha256": None,
            "device": opened.device,
            "dtype": opened.dtype,
            "served_w": opened.served_w,
            "capabilities": list(self.capabilities),
            "arm_manifest_sha256": self.arm_manifest_sha256,
            "state_digest": self._digest,
        }

    def status_data(self) -> dict:
        return {
            "run_id": self.clock.run_id,
            "group": self.spec.group,
            "arm": self.spec.arm,
            "capabilities": list(self.capabilities),
            "pieces": len(self.ledger),
            "state_digest": self.adapter.state_digest(),
        }

    def oracle_blocked(self) -> None:
        self.recorder.event("oracle-blocked", reason="an open of a file under oracle was refused")

    def close(self) -> str:
        """열린 구간을 닫고 run을 끝낸다. `DONE`의 상태를 돌려준다."""
        try:
            if self._segment == "task":
                self._close_task()
            elif self._segment == "feed":
                self._close_feed()
        except Exception as error:
            self._break(error, "shutdown")
        return self.recorder.finish(
            rows=self.meter.rows,
            used=self.meter.used(),
            tiers=[tier.name for tier in self.config.tiers],
            reasons=self._reasons,
        )

    # --- 요청 -------------------------------------------------------------------------

    def check_running(self) -> None:
        """군과 모델을 부를 수 있는 세션인가. status와 shutdown은 묻지 않는다."""
        if self._broken is not None:
            raise ContractError(self._broken.code, self._broken.message)
        self.meter.check_request()

    def handle(self, request: Request) -> Response:
        """조각, 투입의 끝, 질문. 실패한 요청은 상태를 바꾸지 않는다."""
        after = next_state(self.state, request.op, self.capabilities, request.payload)
        steps = {
            "experience_add": self._experience_add,
            "end_feed": self._end_feed,
            "ask": self._ask,
            "task_batch": self._task_batch,
        }
        if request.op not in steps:
            raise ContractError(UNSUPPORTED_OP, f"{request.op}: not implemented yet")
        used, start = self.meter.used(), self.clock.mark()
        self._changing = False
        try:
            data = steps[request.op](request.payload)
            response = reply(request, data, self._usage(used, start))
        except Exception as error:
            if self._changing and getattr(error, "code", None) != BUDGET_EXCEEDED:
                self._break(error, request.op)
            raise
        self.state = after
        return response

    def _usage(self, before: Mapping, start) -> dict:
        after = self.meter.used()
        counted = ("calls", "tokens_in", "tokens_out", "tool_calls")
        return {
            **{name: after[name] - before[name] for name in counted},
            "state_bytes": self._size.state_bytes,
            "wall_ms": self.clock.elapsed_ms(start),
        }

    def _break(self, error: Exception, op: str) -> None:
        if self._broken is None:
            code = getattr(error, "code", INTERNAL)
            name = code if isinstance(error, ContractError) else type(error).__name__
            self._broken = ContractError(
                code, f"{op} failed; only status and shutdown are accepted now"
            )
            self._reasons.append(f"{op} failed with {name}")

    # --- 투입 -------------------------------------------------------------------------

    def _next_place(self) -> int:
        """닫힌 투입을 다시 여는 요청이 향하는 칸."""
        if self.config.world is None:
            return self._place
        if self._place + 1 == len(self.config.tiers):
            raise ContractError(FEED_CLOSED, "the last tier has been fed")
        return self._place + 1

    def _open_feed(self, place: int) -> None:
        """그 칸의 투입 구간이 없으면 연다. 열린 과제 구간은 닫는다."""
        if self._segment == "feed":
            return
        if self._segment == "task":
            self._close_task()
            self.meter.raise_if_exceeded()
        if self.state is State.FEED_CLOSED and place == self._place:
            self.clock.reopen_feed()  # 세계 없는 세션이 같은 칸에 더 넣는다
        self._place = place
        self.clock.open("feed", self.tier)
        self._segment = "feed"
        self._event("segment-open", segment="feed", state_digest=self.adapter.state_digest())

    def _close_feed(self) -> None:
        row = self.meter.close_segment()
        self._segment = None
        self._digest = self.adapter.state_digest()
        self._event(
            "segment-close", segment="feed", count=row["n_inputs"],
            state_bytes=self._size.state_bytes, state_digest=self._digest,
        )  # fmt: skip

    def _experience_add(self, payload: Mapping) -> dict:
        roots, new = [], {}
        for record in payload["pieces"]:
            other = record["kind"] in RENDERINGS and record["kind"] != self.config.rendering
            if self.config.world is not None and other:
                raise FormatError(f"this run is fed with {self.config.rendering} pieces")
            roots.append(root_id(record.get("piece_id"), record["text"]))
            if roots[-1] not in self.ledger:
                new.setdefault(roots[-1], record)
        place = self._place
        if self.state is State.FEED_CLOSED:
            place = self._next_place()
            if not new:
                raise FormatError("no new piece: a tier without one is opened with end_feed")
        tier, count = self.config.tiers[place], len(self.ledger) + len(new)
        if tier.pieces is not None and count > tier.pieces:
            raise FormatError(f"{count} pieces go over the {tier.pieces} of the tier {tier.name}")
        traces: dict[str, Mapping | None] = {}
        if new:
            self._changing = True
            self._open_feed(place)
        for root, record in new.items():
            piece = self.ledger.add(record)
            with self.meter.feeding(piece.root_id, piece.piece_id):
                change = self.adapter.feed_piece(piece)
                self._size, traces[root] = change.size, change.trace
                self.meter.state(change.size)
        return {
            "pieces": [{"root_id": root, "trace": traces.pop(root, None)} for root in roots],
            "state_size": self._size.to_record(),
        }

    def _end_feed(self, payload: Mapping) -> dict:
        place = self._place
        if self.state is State.FEED_CLOSED:
            place = self._next_place()
            if place == self._place:
                raise ContractError(FEED_CLOSED, "a session without a world has no next tier")
        tier = self.config.tiers[place]
        if tier.pieces is not None and len(self.ledger) != tier.pieces:
            raise FormatError(
                f"the tier {tier.name} is fed with {tier.pieces} pieces, not {len(self.ledger)}"
            )
        self._changing = True
        self._open_feed(place)
        change = self.adapter.end_feed()
        self._size = change.size
        self._close_feed()
        self.meter.raise_if_exceeded()
        return {
            "state_digest": self._digest,
            "state_size": self._size.to_record(),
            "trace": change.trace,
        }

    # --- 과제 -------------------------------------------------------------------------

    def _open_task(self) -> None:
        if self._segment == "task":
            return
        self._changing = True  # 여기서 실패하면 열린 구간과 digest가 맞지 않는다
        self.clock.open("task", self.tier)
        self._segment = "task"
        self._asked_here.clear()
        self._last_work = self._time.now()
        self._digest = self.adapter.state_digest()
        self._event("segment-open", segment="task", state_digest=self._digest)
        self._changing = False

    def _close_task(self) -> None:
        """마지막 답의 때로 닫는다. 구간을 연 뒤로 state가 바뀌었으면 STATE_MUTATED."""
        with self._time.at(self._last_work):
            row = self.meter.close_segment()
        self._segment = None
        digest = self.adapter.state_digest()
        self._event(
            "segment-close", segment="task", count=row["n_inputs"], state_digest=digest
        )
        self.recorder.write_predictions()
        if digest != self._digest:
            raise self._mutated(digest)

    def _ask(self, payload: Mapping) -> dict:
        question = {name: value for name, value in payload.items() if name != "mode"}
        return self._answer_all([question], payload["mode"])[0]

    def _task_batch(self, payload: Mapping) -> dict:
        questions = payload["questions"]
        answers = self._answer_all(questions, payload["mode"])
        return {
            "answers": [
                {"item_id": question["item_id"], **answer}
                for question, answer in zip(questions, answers, strict=True)
            ]
        }

    def _answer_all(self, records: list[Mapping], mode: str) -> list[dict]:
        form = "gen" if mode == "gen" else "choice"
        questions = [Question.from_record(record, form) for record in records]
        self._open_task()
        return [self._answer(question, mode) for question in questions]

    def _answer(self, question: Question, mode: str) -> dict:
        """질문 하나. 군이 하는 모든 호출은 문맥에 문항 id가 있는 동안이다."""
        item_id = question.item_id
        self._asks[item_id, self.tier] += 1
        if item_id not in self._asked_here:
            self._asked_here.add(item_id)
            self.clock.current.add_inputs()
        answer: Answer | None = None
        failure: Exception | None = None
        with self.meter.using(item_or_piece_id=item_id):
            try:
                answer = self.adapter.ask(question, mode)
            except Exception as error:  # 실패한 질문도 state를 바꾸지 않았는지 본다
                failure = error
            digest = self.adapter.state_digest()
        self._last_work = self._time.now()
        self._event("asked", item_id=item_id, state_digest=digest)
        if digest != self._digest:
            raise self._mutated(digest, item_id=item_id) from failure
        if failure is not None:
            raise failure
        self.meter.raise_if_exceeded()  # 군이 예산의 예외를 삼켰을 때
        asked = Request("answer", "ask", {**question.to_record(), "mode": mode})
        record = dict(reply(asked, answer.to_record()).data)
        self.recorder.answer(
            item_id, self.tier, record,
            ask_index=self._asks[item_id, self.tier], state_digest=digest,
        )  # fmt: skip
        return record

    # ------------------------------------------------------------------------------

    def _event(self, name: str, **fields) -> None:
        self.recorder.event(name, tier=self.tier, **fields)

    def _mutated(self, digest: str, **fields) -> ContractError:
        self._event("state-mutated", state_digest=digest, **fields)
        self._digest = digest  # 같은 변화를 구간을 닫을 때 다시 알리지 않는다
        error = ContractError(STATE_MUTATED, "a question changed the state")
        self._break(error, "a question")
        return error

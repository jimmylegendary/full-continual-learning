"""군 어댑터가 runtime과 만나는 자리(docs/22 C5, docs/18 §10.1).

runtime은 등록표(`registry`)로 군의 `GroupAdapter`를 찾고, 계량기를 넣어 `Backend`를 연 뒤
둘을 `open_session`에 준다. 군은 정답 폴더를 모르고 어떤 경로로도 받지 않는다.

계량의 책임은 셋으로 나뉜다.

- 모델 호출, forward와 backward: backend가 스스로 기록한다. backend는 계량기를 받아야만
  만들어지므로(`OpenBackend`) arm이 빠뜨릴 수 없다.
- state의 크기: state를 바꾸는 메서드가 `StateChange`로 돌려주고 runtime이 기록한다.
- 쓰기 step, store 이동, 도구 호출: 군이 `Meter`에 직접 알린다. 어느 구간의 어느 조각이나
  문항인지는 runtime이 계량기에 정해 두므로 군이 적지 않는다.

모델 연산과 군이 직접 하는 계량이 허용되는 때는 `GroupAdapter`의 설명에 있다.

torch의 자료형은 import하지 않고 글로만 적는다(`Tensor`, `Module`).
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from collections.abc import Collection, Iterable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Protocol

from fcl.contracts import errors
from fcl.contracts.canon import hash_obj, root_id, sha256_hex
from fcl.contracts.diagnostic import DiagnosticInput, DiagnosticPart
from fcl.contracts.errors import ContractError, FormatError
from fcl.contracts.files import Question

type Tensor = Any  # torch.Tensor
type Module = Any  # torch.nn.Module

# --- 군이 받고 돌려주는 것 ----------------------------------------------------------


@dataclass(frozen=True)
class Capabilities:
    """능력 표시. 이름은 `vocab.CAPABILITIES`와 같다."""

    fork_probe: bool = False
    sleep: bool = False
    store: bool = False
    diff: bool = False
    reopen_feed: bool = False  # 투입이 끝난 뒤 다시 열 수 있다

    @property
    def names(self) -> tuple[str, ...]:
        """켜진 능력의 이름. `protocol.next_state`와 응답이 받는 꼴이다."""
        return tuple(item.name for item in fields(self) if getattr(self, item.name))


@dataclass(frozen=True)
class SourcePiece:
    """source ledger에서 읽은 조각 하나.

    `root_id`가 같은 조각은 같은 source다. `session`, `seq`, `piece_id`는 사용자가 바로 넣은
    글에서는 None이다. `received_at`과 `ledger_index`는 관리용이라 state에 넣지 않는다.
    """

    root_id: str
    kind: str  # protocol.PIECE_KINDS
    text: str
    piece_id: str | None = None
    session: str | None = None
    seq: int | None = None
    received_at: str | None = None
    ledger_index: int | None = None
    origin: str = field(default="observed", init=False)

    @classmethod
    def from_payload(
        cls, record: Mapping, *, received_at: str | None = None, ledger_index: int | None = None
    ) -> SourcePiece:
        """experience_add의 조각 레코드에서 만든다. root_id는 여기서 계산한다."""
        return cls(
            root_id=root_id(record.get("piece_id"), record["text"]),
            received_at=received_at,
            ledger_index=ledger_index,
            **record,
        )


@dataclass(frozen=True)
class GeneratedText:
    """모델이 만든 글(요약, 노트, 추상화 문장).

    군이 만든 글을 저장할 때는 이것으로 감싼다. 관측으로 올리지 않고 근거로 세지 않는다
    (docs/18 V0-24). `root_ids`는 만드는 데 쓴 조각들이다. 기록할 때는 이번 군 호출의
    생성 순번(1부터)과 원시 출력을 다듬은 방법을 함께 준다.
    """

    text: str
    root_ids: tuple[str, ...] = ()
    origin: str = field(default="generated", init=False)
    generation_index: int | None = field(default=None, kw_only=True)
    trim: str = field(default="identity", kw_only=True)


GENERATED_TEXT_TRIMS = ("identity", "strip")


def trim_generated_text(text: str, trim: str) -> str:
    """원시 생성 출력으로부터 기록할 글을 만든다."""
    if trim not in GENERATED_TEXT_TRIMS:
        raise FormatError("unknown generated text trim")
    return text.strip() if trim == "strip" else text


@dataclass(frozen=True)
class StateSize:
    """state의 지금 크기(docs/18 §5.2). `store_bytes`는 schema store가 있는 군만 채운다:
    {protocol.STORE_LAYERS의 층: bytes}."""

    state_bytes: int = 0
    files: int = 0
    index_items: int = 0
    records: int = 0
    summary_tokens: int = 0
    store_bytes: Mapping[str, int] | None = None

    def to_record(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class StateChange:
    """state를 바꾼 뒤의 크기와, 있으면 그 과정의 기록(판정, 올린 항목 등)."""

    size: StateSize
    trace: Mapping | None = None
    made: tuple[GeneratedText, ...] = field(default=(), kw_only=True)


@dataclass(frozen=True)
class Answer:
    """질문 하나의 답. 뜻과 꼴은 `protocol`의 ask 응답과 같다."""

    raw_text: str
    answer_line: str | None
    response_kind: str  # vocab.RESPONSE_KINDS
    retry_texts: tuple[str, ...] = ()
    trace: Mapping | None = None
    logprobs_by_option: Sequence[Mapping] | None = None
    ask_back_struct: Mapping | None = None
    # None은 목록을 내지 않는 답이고, 빈 tuple은 context가 비어 있는 답이다.
    context: tuple[SourcePiece | GeneratedText | DiagnosticPart, ...] | None = field(
        default=None, kw_only=True
    )

    def to_record(self) -> dict:
        record = dict(vars(self))
        del record["context"]
        record["retry_texts"] = list(self.retry_texts)
        if self.logprobs_by_option is not None:
            record["logprobs_by_option"] = list(self.logprobs_by_option)
        return record


# --- 세션의 설정 -------------------------------------------------------------------


@dataclass(frozen=True)
class BackendSpec:
    """backend를 여는 데 필요한 것. 장치와 dtype은 세션이 고른다(docs/22 C5).

    `revision`이 None이면 고정해 둔 값을 쓰고, 연 뒤의 `Backend.spec`에는 실제 값이 있다.
    """

    model_id: str
    revision: str | None
    device: str
    dtype: str
    served_w: int


@dataclass(frozen=True)
class SessionSpec:
    """session_start의 payload. 검사는 `protocol.Request`가 이미 했다.

    `budget`의 값은 `budget.Budget`이 받는 것과 같다: `wall_ms`만 소수일 수 있고 None은 상한
    없음이다.
    """

    group: str
    base: str
    arm: str
    state_dir: str
    run_dir: str
    device: str
    dtype: str
    served_w: int
    seeds: Mapping[str, int | None]
    budget: Mapping[str, int | float | None]
    checkpoint: str | None = None
    diagnostic_input: DiagnosticInput | None = field(default=None, kw_only=True)

    @property
    def backend(self) -> BackendSpec:
        model_id, _, revision = self.base.removeprefix("local:").partition("@")
        return BackendSpec(model_id, revision or None, self.device, self.dtype, self.served_w)


# --- 계량기 -----------------------------------------------------------------------


class Meter(Protocol):
    """장부에 적는 유일한 길. 기록 메서드 한 번이 `metrics.jsonl`의 행 하나가 된다. 행의 종류는
    call, segment, state, store, write의 다섯이고 segment 행은 이 메서드들이 만들지 않는다.
    인자의 이름은 그 행의 열(도구 호출은 `ext`의 key)과 같고, `call_kind`는 `vocab.CALL_KINDS`의
    이름이다.

    예산 상한에서 멈추게 한 실행에서는 어느 메서드든 ContractError(BUDGET_EXCEEDED)를 낼 수
    있다. 군은 이것을 잡지 않는다.
    """

    def tagged(self, /, **values) -> AbstractContextManager[None]:
        """블록 안의 모델 call 행에 `loop_count`, `depth`, `case`, `load_ms`를 붙인다.

        블록을 겹칠 때 이미 붙어 있는 이름을 다시 주면 BAD_REQUEST다. 값은 장부의 `ext` 형식을
        따른다. 쓰기와 이동, 크기의 정본은 각각 write, store, state 행이다.
        """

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
        """모델 연산 한 건 → call 행 하나. backend만 부른다.

        `tokens_in_logical`은 모델이 받은 길이 전부이고, KV cache가 재사용한 수는 빼지 않고
        `tokens_cache_read`에 따로 적는다(docs/18 §5.1). 행의 `tokens_in_uncached`는
        `tokens_in_logical − tokens_cache_read`다. 문항이나 조각의 id, probe 여부, origin,
        요청한 모델과 응답한 모델, context 한도는 인자가 아니고 기록하는 쪽의 문맥에서 채운다.
        `ask_index`를 주면 계량기 문맥의 순번과 대조하고 문맥의 값을 행에 적는다.
        backward가 있으면 `tflop_est`가 꼭 있어야 한다(docs/22 C3).
        `forward_context_tokens`는 autograd 블록에서만 주며, 각 forward의 cache를 포함한 길이다.
        """

    def write_step(self, call_kind: str, *, steps: int = 1) -> None:
        """파라미터나 변화량을 실제로 고친 횟수 → write 행 하나.

        `call_kind`는 train 또는 sleep이고 `steps`는 고친 횟수다. write 행은
        「모델 연산 전체 수」와 「답 생성 요청 수」의 어느 쪽에도 세지 않는다.
        """

    def store_move(self, *, source: str, target: str, moved_bytes: int, wall_ms: float) -> None:
        """store 항목이 층(protocol.STORE_LAYERS) 사이를 옮긴 것 → store 행 하나.

        행의 열은 `source`, `target`, `moved_bytes`, `wall_ms`다. store 행은
        「모델 연산 전체 수」와 「답 생성 요청 수」의 어느 쪽에도 세지 않는다.
        """

    def tool_call(
        self,
        tool: str,
        *,
        argument_bytes: int,
        result_bytes: int,
        wall_ms: float,
        denied: bool = False,
    ) -> None:
        """도구 호출 한 건 → call 행 하나. call_kind는 tool이고 token 칸은 0이다.

        도구 이름, 인자 bytes, 결과 bytes, 거부 여부는 확장 칸 `ext`의 `tool`, `argument_bytes`,
        `result_bytes`, `denied`에 적는다. 거부된 호출도 시도 한 건이므로 도구 호출 수에 센다.
        LLM 호출로 세지 않는다.
        """

    def state(self, size: StateSize) -> None:
        """지금 state의 크기 → state 행 하나. runtime이 부른다.

        `StateSize`의 여섯 값 `state_bytes`, `files`, `index_items`, `records`, `summary_tokens`,
        `store_bytes`를 모두 적는다. 어느 때의 크기인지는 runtime이 정해 둔 문맥에서 채운다.

        - 투입 구간에서 입력 하나를 넣은 뒤(입력마다 꼭 한 번): `input_index`(그 feed 구간에서
          몇 번째로 넣은 입력인지, 1부터), `root_id`(입력의 내용 hash), `piece_id`(없으면 null.
          사용자의 답처럼 세계의 조각이 아닌 입력).
        - 투입 구간에서 입력 하나의 것이 아닌 크기(투입이 끝난 뒤, 철회·교체·복원으로 다시 만든
          뒤. 몇 번이든 된다): 세 값이 모두 null이다.
        - 다른 구간(Sleep 뒤 등): `input_index`가 null이다.
        """


# --- backend ----------------------------------------------------------------------


@dataclass(frozen=True)
class Generation:
    text: str
    token_ids: tuple[int, ...]
    tokens_in: int
    token_logprobs: tuple[float, ...] | None = None


@dataclass(frozen=True)
class Score:
    """이어지는 글 하나의 log 확률의 합과 token 수."""

    ll_sum: float
    n_tokens: int


@dataclass(frozen=True)
class Activations:
    """층 번호 → 값. 모양은 [token, 차원]이다. `ffn`은 FFN down-projection의 입력이다."""

    hidden: Mapping[int, Tensor]
    ffn: Mapping[int, Tensor]


@dataclass(frozen=True)
class LowRankDelta:
    """이름 붙은 변화량 하나. 모듈 W의 출력에 `scale * B(A x)`를 더한다.

    `factors`는 {모듈의 경로: (A, B)}이고 A는 [rank, 입력], B는 [출력, rank]다. 기반
    가중치에 합치지 않는다.
    """

    factors: Mapping[str, tuple[Tensor, Tensor]]
    scale: float = 1.0


class Backend(Protocol):
    """고정 기반 하나를 든 PyTorch backend. 기반 가중치는 바뀌지 않는다.

    **계량.** 만들 때 받은 `Meter`에 모든 호출을 스스로 기록한다. `loglik`은 후보마다 한
    건이다. 기록 없이 모델을 부르는 길을 두지 않는다.

    **KV cache를 무효로 할 의무.** `attach_delta`, `replace_delta`, `detach_delta`는 돌아오기
    전에 갖고 있던 KV cache를 모두 버린다. 변화량이 바뀌면 앞에서 계산한 key와 value는 다른
    모델의 것이기 때문이다. `autograd`를 나갈 때도 같다: 그 안의 쓰기 step이 변화량을
    제자리에서 고친다. `check_delta_drops_kv_cache`가 이 의무를 점검한다.
    """

    @property
    def spec(self) -> BackendSpec:
        """장치, dtype, served W, 실제로 불러온 revision."""

    @property
    def abilities(self) -> Collection[str]:
        """할 수 있는 일(protocol.ABILITIES의 이름)."""

    @property
    def model_record(self) -> Mapping:
        """session manifest에 적는 id, revision, 파일 hash(프로토콜의 `model`과 같은 꼴)."""

    @property
    def model_max_context(self) -> int:
        """모델이 받는 가장 긴 입력의 token 수. 양의 정수다.

        served W는 model_max_context보다 크지 않다.
        """

    @property
    def weights_origin(self) -> str:
        """가중치의 출처(vocab.WEIGHTS_ORIGINS의 이름). run manifest에 적는다."""

    @property
    def stop_token_ids(self) -> tuple[int, ...]:
        """`generate`가 만나면 실제로 멈추는 종료 token의 id. 겹침 없이 오름차순이다.

        run manifest의 `decode.stop_token_ids`에 적는다. 줄바꿈에서 멈추는 것은 글의 규칙이라
        여기에 없다.
        """

    def weights_sha256(self) -> str:
        """지금 메모리에 있는 기반 가중치의 hash(hex 64자). 얹은 변화량은 들지 않는다.

        세션의 앞뒤에 재어 기반이 바뀌지 않았는지 본다(docs/18 KS-04). 받은 파일의 hash(`model_record`)
        와는 다른 값이다. 모델을 부르지 않지만 모델 크기만큼 시간이 걸린다.
        """

    def encode(self, text: str, *, template: bool) -> tuple[int, ...]:
        """이 글이 모델에 들어갈 때의 token id. 모델을 부르지 않고 장부에 행을 남기지 않는다.

        `template`이 참이면 `generate`의 prompt, `loglik`의 문맥과 같은 틀(chat template)을 씌운
        것이고 길이는 `count_tokens(text)`와 같다. 거짓이면 `loglik`의 후보와 같은 맨 token이고
        길이는 그 후보의 `Score.n_tokens`와 같다. token이 하나도 없는 글은 그 자리들에서처럼
        BAD_REQUEST다.
        """

    def count_tokens(self, prompt: str) -> int:
        """`generate`가 이 prompt를 받을 때의 입력 token 수(chat template 포함)."""

    def generate(
        self, prompt: str, *, max_new_tokens: int, retry_index: int = 0,
        token_logprobs: bool = False,
    ) -> Generation:
        """greedy 생성. 형식 실패 뒤의 재질문이면 `retry_index`가 1이다.

        `token_logprobs`를 요청하면 답 token마다 log 확률을 돌려준다. 멈춤 규칙에 잘린 종료
        token과 답의 글이 없는 끝 줄바꿈 token은 제외하고, 앞의 공백을 낸 token은 포함한다.
        """

    def loglik(self, context: str, continuations: Sequence[str]) -> tuple[Score, ...]:
        """`context` 뒤에 각 글이 이어질 log 확률."""

    def activations(
        self, text: str, *, hidden: Iterable[int] = (), ffn: Iterable[int] = ()
    ) -> Activations:
        """forward 한 번에서 고른 층의 은닉 상태와 FFN 활성을 읽는다."""

    def autograd(self, call_kind: str = "train") -> AbstractContextManager[Module]:
        """gradient가 흐르는 모델을 내준다. 모듈을 직접 쓰는 유일한 자리다.

        안에서 일어난 forward와 backward의 수, token, 시간, FLOPs 어림을 나갈 때 한 행으로 적는다.
        FLOPs 어림의 식은 `ledger.estimate_autograd_tflop`이다.
        기반 가중치에는 gradient가 없고, 얹은 변화량의 A와 B는 그대로 그래프에 든다.
        """

    def attach_delta(self, name: str, delta: LowRankDelta) -> None:
        """새 이름으로 얹는다. 이미 있는 이름은 거부한다. KV cache를 버린다."""

    def replace_delta(self, name: str, delta: LowRankDelta) -> None:
        """얹혀 있는 것을 바꾼다. 없는 이름은 거부한다. KV cache를 버린다."""

    def detach_delta(self, name: str) -> None:
        """뗀다. 없는 이름은 거부한다. KV cache를 버린다."""

    @property
    def kv_cache_tokens(self) -> int:
        """다음 호출에 다시 쓰려고 갖고 있는 KV cache의 token 수. 없으면 0."""

    def drop_kv_cache(self) -> None: ...


class OpenBackend(Protocol):
    """backend를 여는 함수의 signature. 계량기 없이는 열 수 없다."""

    def __call__(self, spec: BackendSpec, meter: Meter) -> Backend: ...


def check_delta_drops_kv_cache(
    backend: Backend,
    context: str,
    continuation: str,
    delta: LowRankDelta,
    replacement: LowRankDelta,
    *,
    tolerance: float = 0.0,
) -> None:
    """시험용. 변화량을 얹고, 바꾸고, 떼면서 앞의 KV cache가 남는지 본다.

    어긋나면 AssertionError다. 두 변화량은 점수를 서로 다르게 바꾸는 것이어야 한다.
    점수가 그대로면 남은 cache를 가려낼 수 없으므로 통과가 아니라 ValueError다.

    NaN과 무한대는 어떤 비교도 걸리지 않게 하므로 통과가 될 수 없다. `tolerance`,
    두 변화량의 `scale`, 점수 가운데 유한하지 않은 것이 있으면 AssertionError다. 음수
    `tolerance`는 ValueError다.
    """
    name = "kv-cache-check"
    if not math.isfinite(tolerance):
        raise AssertionError("the tolerance is not finite")
    if tolerance < 0:
        raise ValueError("the tolerance must not be negative")
    if not (math.isfinite(delta.scale) and math.isfinite(replacement.scale)):
        raise AssertionError("a delta's scale is not finite")

    def score() -> float:
        value = backend.loglik(context, [continuation])[0].ll_sum
        if not math.isfinite(value):
            raise AssertionError("the score is not finite")
        return value

    changes = {
        "attach_delta": lambda: backend.attach_delta(name, delta),
        "replace_delta": lambda: backend.replace_delta(name, replacement),
        "detach_delta": lambda: backend.detach_delta(name),
    }
    before = score()  # cache를 채운다
    for change, apply in changes.items():
        apply()
        if backend.kv_cache_tokens:
            raise AssertionError(f"{change} kept the KV cache")
        after = score()
        backend.drop_kv_cache()
        fresh = score()
        if abs(after - fresh) > tolerance:
            raise AssertionError(f"{change} left a stale KV cache in use")
        if abs(fresh - before) <= tolerance:
            raise ValueError(f"{change} did not change the score; use other deltas")
        before = fresh


# --- state digest -----------------------------------------------------------------

STATE_DIGEST_VERSION = "fcl.state-digest/v0"


def _digest_part(value: Any, previous: list[str | None] | None = None) -> Any:
    """hash_obj에 넣을 JSON 값. 조각, 생성한 글, bytes는 표지(`piece`, `generated`, `bytes`)를
    가진 객체가 되고 일반 mapping은 모두 `map` 안에 들어간다. 그래서 어떤 mapping도 특수
    자료형을 흉내 낼 수 없다.

    `previous`는 지금 읽는 가장 바깥 목록에서 마지막으로 나온 세션을 담는다(조각이 아직
    없으면 빈 목록). 목록 밖이면 None이다.
    """
    if isinstance(value, SourcePiece):
        # 세션 없이 직접 넣은 글은 세션을 시작하지 않고, 앞뒤의 경계를 가리지도 않는다.
        new_session = not previous or value.session not in (None, previous[0])
        if previous is not None and (not previous or value.session is not None):
            previous[:] = [value.session]
        return {
            "piece": {
                "root_id": value.root_id,
                "kind": value.kind,
                "text": value.text,
                "new_session": new_session,
            }
        }
    if isinstance(value, GeneratedText):
        return {"generated": {"text": value.text, "root_ids": list(value.root_ids)}}
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {"bytes": sha256_hex(bytes(value))}
    if isinstance(value, Mapping):
        # key 순으로 읽어야 조각의 경계가 mapping의 순서에 달리지 않는다
        items = sorted(value.items(), key=lambda item: str(item[0]))
        return {"map": {key: _digest_part(item, previous) for key, item in items}}
    if isinstance(value, (list, tuple)):
        previous = [] if previous is None else previous
        return [_digest_part(item, previous) for item in value]
    return value  # 다른 자료형은 hash_obj가 거부한다


def digest_state(parts: Mapping[str, Any]) -> str:
    """이름 붙은 부분들로 이루어진 state의 digest. `GroupAdapter.state_digest`가 쓴다.

    넣는 것은 답에 영향을 주는 것 전부다: 버퍼의 본문, 조각의 논리적 순서(`ctx-full`은
    순서대로 prompt를 만든다)와 세션의 경계(Sleep과 묶음 처리에 쓴다), 요약, 색인, 파일의
    내용, 변화량. 순서가 뜻을 갖는 것은 목록으로, 이름으로 찾는 것은 mapping으로 준다.
    목록의 순서는 digest를 바꾸고 mapping의 순서는 바꾸지 않는다.

    넣지 않는 것은 시각과 관리용 순번, 세션의 이름이다. `SourcePiece`는 그대로 넣으면 된다:
    root_id, kind, 본문, 그리고 새 세션의 첫 조각인지만 읽고 `received_at`, `ledger_index`,
    세션의 이름, `seq`는 읽지 않는다. 새 세션인지는 `session`이 앞에서 마지막으로 나온
    세션과 다른가로 정한다. 세션이 없는 조각(사용자가 바로 넣은 글)은 새 세션을 시작하지
    않고 앞뒤 세션의 견줌을 끊지도 않는다. 목록의 첫 조각은 늘 새 세션이다. 견줌은 가장
    바깥 목록 하나 안에서만 이어진다(그 안의 목록과 mapping을 따라가고, `parts`의 값마다
    새로 시작한다). 그러므로 논리적 순서의 조각은 목록 하나에 담는다. 다른 값에 든 시각,
    순번, 경로, 사용 횟수의 기록은 넣는 쪽이 뺀다.

    값은 JSON 값, bytes(텐서와 파일), `SourcePiece`, `GeneratedText`와 이것들의 목록이나
    mapping이다. 텐서는 모양과 dtype도 함께 준다.
    """
    return hash_obj({"version": STATE_DIGEST_VERSION, "parts": _digest_part(parts)})


# --- arm의 설정 --------------------------------------------------------------------


def arm_manifest_sha256(manifest: Mapping) -> str:
    """`GroupAdapter.arm_manifest`가 준 설정의 hash(hex 64자).

    runtime, 채점기, 시험이 모두 이 함수로 낸다. hash용 정규 JSON(`canon.hash_obj`)의 sha256이고
    파일용 `json_bytes`의 것이 아니다: key의 순서는 상관없고, 수는 십진 문자열로 바뀌므로 40과
    "40"의 hash가 같다. mapping이 아니거나, 비었거나, 정규 JSON에 담을 수 없는 값(NaN, bytes,
    어느 깊이에서든 문자열이 아닌 key)이 있으면 FormatError다.
    """
    if not isinstance(manifest, Mapping) or not manifest:
        raise FormatError("arm manifest: a mapping with at least one setting")
    return hash_obj(manifest)


# --- 군 어댑터 ---------------------------------------------------------------------


def _unsupported(what: str) -> ContractError:
    return ContractError(errors.UNSUPPORTED_OP, f"{what}: this group does not support it")


class GroupAdapter(ABC):
    """군 하나(transformer, hope, melete). 세션 하나에 객체 하나이고 인자 없이 만든다.

    op의 순서와 능력 표시는 runtime이 `protocol.next_state`로 먼저 확인하므로 여기서 다시
    보지 않는다. 능력이 없는 군도 `fork_probe`, `diff`, `sleep`을 정의하고, 그 안에서
    `super()`의 것을 부르면 UNSUPPORTED_OP가 난다.

    - 답을 내는 메서드(`ask`, `fork_probe`, `diff`)와 `store`의 조회는 state를 바꾸지 않는다. runtime이
      앞뒤의 `state_digest`를 비교하고 다르면 STATE_MUTATED로 세션을 버린다.
    - 만든 글은 `GeneratedText`로 저장한다.
    - 읽고 쓰는 폴더는 받은 것뿐이다.

    **모델을 부를 수 있는 때.** 계량되는 모델 연산(backend의 `generate`, `loglik`, `activations`,
    `autograd` 블록의 forward)과 군이 계량기에 직접 적는 호출(`tool_call`, `write_step`,
    `store_move`), `tagged`는 같은 규칙을 따른다: runtime이 `feed_piece`, `end_feed`, `retract_source`,
    `replace_source`, `sleep`, `store`의 이동, `ask`, `fork_probe`를 부르는 동안이면서 구간이 열려 있는
    동안에만 된다. 그 밖(`open_session`, `save`, `restore`, `state_digest`, `capabilities`, `arm_manifest`,
    `diff`, `store`의 조회 안과 구간이 없는 때)에는 BAD_REQUEST다. 거부는 forward를 하거나 행을 적기 전이라, 거부된 것은 돌지
    않고 장부에도 남지 않는다. 그래서 복원하면서 모델로 다시 계산하는 군은 만들 수 없다: 계산한
    것을 `save`가 저장본에 넣거나, 복원 뒤의 첫 투입이나 첫 질문에서 계산한다(그때는 그 구간에
    계량된다).
    """

    @abstractmethod
    def capabilities(self) -> Capabilities:
        """능력 표시. arm에 따라 다를 수 있어 `open_session` 뒤에만 부른다."""

    @abstractmethod
    def open_session(self, spec: SessionSpec, backend: Backend, meter: Meter) -> None:
        """빈 state로 시작한다. `spec.checkpoint`가 있으면 학습된 것을 읽는다.

        `spec.checkpoint`는 runtime이 link를 풀고 hash를 잰 파일의 경로다. 이것을 읽지 않는 군은
        BAD_REQUEST(ContractError)로 거부한다: 받고 쓰지 않으면 기록이 쓴 것으로 남는다.
        """

    @abstractmethod
    def arm_manifest(self) -> Mapping:
        """이 세션의 arm의 설정. `open_session` 뒤에만 부른다.

        arm의 답에 영향을 주는 설정 전부를 담고(검색의 k, 요약의 길이, `max_new_tokens` 등), 세션
        동안 바뀌지 않는다. 시각, 경로, 순번은 넣지 않는다: 같은 설정의 두 run은 hash가 같아야 한다.
        비지 않은 mapping이고 값은 `canon.hash_obj`가 받는 것(JSON 값)이다. hash는
        `arm_manifest_sha256`으로 내며 수는 십진 문자열로 hash된다. run manifest와 `session_start`
        응답의 `arm_manifest_sha256`이 이것이다.
        """

    def drain_records(self) -> Sequence[Mapping]:
        """지금까지 모은 JSON 객체를 적을 차례로 건네고 군의 대기 목록을 비운다.

        runtime은 시작을 봉인한 뒤 또는 이은 세션을 연 뒤에 부르고, 이후 투입, 질문, 변경, 조회,
        저장과 복원의 군 호출 뒤에도 부른다. 모델 연산 창 밖에서 실행한다. 기록을 내면서 state를
        바꾸면 안 된다. 조회의 앞뒤 digest 대조는 그 변경을 잡지만, 투입과 변경은 뒤의 digest를
        받아들이므로 기록 중에 일어난 변경을 가려내지 못한다.
        """
        return ()

    @abstractmethod
    def feed_piece(self, piece: SourcePiece) -> StateChange:
        """조각 하나를 넣는다. runtime이 순서대로 하나씩 부른다."""

    @abstractmethod
    def end_feed(self) -> StateChange:
        """투입의 끝. 앞선 end_feed 뒤에 넣은 것이 없으면 state를 바꾸지 않는다.

        복원한 뒤에도 과제 전에 다시 불리고, 새 조각이 없는 다음 칸의 빈 투입(프로토콜의
        `reopen: true`인 end_feed)에서도 불리므로 필요한 성질이다.

        새 조각 없이 칸을 넘기는 end_feed(누적 조각 수가 같은 다음 칸의 빈 투입)와, 투입을 끝낸
        저장본을 복원한 뒤 넣거나 철회·교체한 것 없이 받는 end_feed는 state를 바꾸지 않는다.
        runtime이 앞뒤의 digest를 견준다.

        이미 끝낸 투입을 이은 프로세스에서 다시 불릴 때는 구간 밖이라 모델도 계량기도 쓰지 못한다
        (`GroupAdapter`의 설명).
        """

    def set_question_tier(self, tier: str) -> None:
        """Receive the current tier for an adapter that uses a tier-specific context."""

    @abstractmethod
    def ask(self, question: Question, mode: str) -> Answer:
        """질문 하나에 답한다. `mode`는 protocol.READOUT_MODES의 이름이다.

        prompt는 모든 군이 `prompt` 모듈로 만든다. 형식 실패 뒤의 재질문도 이 안에서 한다:
        같은 state에서 한 번, `retry_index=1`로. 성립하지 않는 질문(context 초과)은 예외가
        아니라 response_kind unavailable이다.
        """

    @abstractmethod
    def fork_probe(self, questions: Sequence[Question], mode: str) -> Sequence[Answer]:
        """state의 복사본에 묻고 복사본을 버린다. 투입 중에도 불린다.

        답은 질문마다 하나씩, 같은 차례다. runtime은 질문을 하나씩 넘긴다: 호출 행에 그 문항의 id를
        적으려는 것이고, 그래서 문항마다 복사본을 만드는 비용이 든다. 채점하지 않는 진단이다.
        """
        raise _unsupported("fork_probe")

    @abstractmethod
    def diff(self) -> Mapping:
        """세션을 열거나 복원한 뒤로 state가 달라진 것."""
        raise _unsupported("diff")

    @abstractmethod
    def save(self, directory: Path) -> None:
        """state를 빈 폴더에 쓴다. 원자적 commit과 bundle manifest는 runtime이 맡는다."""

    @abstractmethod
    def restore(self, directory: Path) -> StateChange:
        """`save`가 쓴 것으로 지금 state를 통째로 바꾼다. digest가 저장할 때와 같아야 한다.

        기반 revision과 arm이 맞는지는 runtime이 먼저 본다.
        """

    @abstractmethod
    def retract_source(self, root_id: str, remaining: Sequence[SourcePiece]) -> StateChange:
        """그 root의 조각을 모두 뺀 state로 재구성한다.

        `remaining`은 runtime이 source ledger에서 읽은 남은 조각 전부이고 순서가 있다.
        결과의 digest는 빈 state에 `remaining`을 차례로 넣은 것과 같아야 한다(생성물이 있는
        arm의 비결정성은 따로 표시한다. docs/18 V0-22).
        """

    @abstractmethod
    def replace_source(
        self, root_id: str, replacement: SourcePiece, remaining: Sequence[SourcePiece]
    ) -> StateChange:
        """`remaining`에는 `replacement`가 옛 조각의 자리에 들어 있다. 나머지는 철회와 같다."""

    @abstractmethod
    def sleep(self) -> StateChange:
        """Sleep 한 번. runtime이 투입과 따로 연 `sleep` 구간에서 부른다.

        무엇을 하는지는 군이 정한다: state가 그대로여도 되고, 조각이 하나도 없는 때에도 불린다. 모델
        연산과 쓰기는 `call_kind`를 sleep으로 적는다. 세션의 state를 바꾸므로, 칸의 경계마다 복사본에서
        재우려면 군이 Sleep 앞의 state를 함께 들고 다음 조각에서 그것으로 이어 가거나 칸마다 run을 나눈다.
        """
        raise _unsupported("sleep")

    @abstractmethod
    def state_digest(self) -> str:
        """지금 state의 digest. `digest_state`로 만들고 규칙도 그것을 따른다.

        질문이 state를 바꾸지 않았는지, 철회 뒤의 재구성이 처음부터 넣은 것과 같은지,
        복원한 state가 저장한 것과 같은지를 모두 이것으로 본다.
        """

    def store(
        self, action: str, item_id: str | None = None
    ) -> tuple[Sequence[Mapping], StateChange]:
        """schema store의 op(protocol.STORE_ACTIONS). store가 있는 군만 정의한다.

        돌려주는 것은 항목들과 그 뒤의 크기다. 항목의 안쪽은 군이 정한다. 모르는 id는
        BAD_REQUEST(ContractError)다.

        조회(`ls`, `show`)는 state를 바꾸지 않고 모델과 계량기를 쓰지 않는다. runtime은 조회가 준
        StateChange를 쓰지 않는다.

        이동(`offload`, `load`)은 투입 구간 안의 state 변경이다. runtime은 그 앞에 같은 id의 `show`를
        먼저 불러 없는 항목을 거른다. 옮긴 군이 `Meter.store_move`로 행을 적는다. 이미 그 층에 있는
        항목의 이동은 예외가 아니다: 이동 행 없이 같은 state를 돌려준다. 층의 자리가 state digest에
        드는지는 군이 정한다(digest는 답에 영향을 주는 것만 덮는다). 들지 않아도 저장본에는 넣는다.
        """
        raise _unsupported("store")

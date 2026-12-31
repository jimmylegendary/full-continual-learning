"""계약의 `adapter.Backend`를 PyTorch Llama 계열 모델로 구현한다.

**모델을 부르는 길.** `generate`, `loglik`, `activations`와 `autograd` 블록뿐이다. 그 밖의 길로
모델을 부르면 BAD_REQUEST다. 블록 안에서도 부를 수 있는 것은 모델 통째다: 부분 모듈(층, mlp,
lm_head, embedding, 몸통)을 통째 forward 밖에서 직접 부르면 거부한다. 그 연산은 세어지지 않기
때문이다. gradient checkpointing도 같은 까닭으로 되지 않는다(backward가 층을 다시 부른다). 모든
연산은 만들 때 받은 계량기에 그 직후 기록한다(`loglik`은 후보마다). 기록이 예외를 내도 그 연산의
원시 출력은 `raw_sink`에 주고 계량기의 예외를 올린다. 문항을 묶어 돌리지 않는다.

**연산 안에서 다시 부른 모델.** `generate`, `loglik`, `activations`가 도는 동안 시작되는 모델 통째의
forward는 backend 자신이 부른 것만 돈다. 군의 hook이 부른 것은 어느 자리에서든(층의 hook, 통째의 hook과
pre-hook, `activations`가 몸통만 돌리는 동안의 hook) 돌기 앞에 BAD_REQUEST다: 그 연산의 행에 들지 않고
served W의 검사도 지나지 않는 forward이기 때문이다. hook이 그 예외를 잡으면 바깥 연산은 그대로 끝난다.
블록 안에서 군이 부른 forward 안에서 다시 부른 것은 그 블록의 forward 하나로 센다. hook 안에서 부른
backend의 연산은 제 행을 갖는다.

**예외로 끝난 연산.** 모델을 한 번이라도 부른 연산은 예외로 끝나도 행과 원시 줄을 남기고 그 예외를
그대로 올린다(기록이 예외를 내면 그것이 앞선다). `generate`의 `tokens_out`과 원시 줄은 그때까지 나온
token의 것이고 `n_forward`는 모델을 부른 횟수다. 도중에 끊긴 마지막 forward도 하나로 센다: 얼마나 돌았는지
모르는 위쪽 어림이다. `loglik`은 예외가 난 후보의 행까지 남고 그 원시 줄의 `ll_sum`이 null이다.
`activations`의 행은 정상 때와 같다. 모델을 부르기 전의 거부(길이, `before_op`)에는 행이 없다.

**받는 때.** `before_op`를 주면 forward 앞에서 부르고 그 예외를 그대로 올린다(`autograd`는 블록에
들어갈 때와 블록 안의 forward마다). 세션은 여기에 「지금 모델 연산을 받는가」를 묻는 함수를 준다
(`runtime/meter.py`). 주지 않으면 묻지 않는다.

**닫지 않은 블록.** `autograd`의 행과 원시 줄은 블록을 닫을 때 적는다. 군이 블록에 손으로 들어가 닫지
않고 돌아가면 그 안의 forward가 장부에 없고 hook과 gradient 설정이 남는다. 그래서 세션은 군의 호출마다
앞에서 `watch_blocks`를 부르고, 호출이 끝나면 받은 함수로 열린 블록을 닫는다. 이것은 runtime 안의
약속이고 계약의 `Backend`에는 없다. 닫는 일은 한 번뿐이다: 뒤에 군이 스스로 닫아도 아무 일도 없다.

**KV cache.** 호출 사이에 cache를 남기지 않는다(`generate` 안에서만 쓰고 버린다). 그래서
`kv_cache_tokens`는 늘 0이고, 변화량을 얹고 바꾸고 떼는 것과 `autograd`를 나가기의 「cache를
버린다」는 저절로 성립한다. 상한: 계약의 `check_delta_drops_kv_cache`를 통과하지만, 그 통과는
cache를 남기는 backend가 cache를 버린다는 증거가 아니다. cache를 남기게 고치면 그 점검을 다시
해야 한다(docs/22 C5).

**prompt.** tokenizer에 chat template이 있으면 사용자 turn 하나로 적용한다. `loglik`과
`activations`도 같은 template을 적용한다. `loglik`은 문맥(template 적용)과 후보를 따로 token으로
바꿔 잇는다(후보에는 template도 special token도 더하지 않는다).

**token 수.** 생성의 입력은 template을 적용한 prompt이고 `count_tokens`와 같다. 후보 채점의
입력(`tokens_in_logical`)은 template을 적용한 문맥의 token 수이고 `count_tokens(context)`와
같으며, 출력(`tokens_out`)은 후보의 token 수다. 둘을 더하면 모델이 지나간 길이가 된다(모델에
넣는 것은 후보의 마지막 token을 뺀 것이다). `autograd` 행의 입력은 블록 안 forward의 논리 입력의
합이고 출력은 0이다. 군이 앞 forward의 KV cache(`past_key_values`)를 준 forward의 논리 입력은 cache의
길이와 새 입력을 더한 것이다(줄의 수를 곱한다). cache가 덮은 몫은 빼지 않고 행의 `tokens_cache_read`에
따로 실리고, 새로 계산한 것은 `tokens_in_uncached`다. 원시 줄의 `tokens_in`과 `grad_tokens_in`도 논리
입력이다. 블록 안의 forward도 한 줄의 길이(cache까지)가 served W를 넘지 못한다. `generate`가 스스로 쓰는
cache는 다르다: 연산 하나의 입력은 prompt이고, 앞서 낸 token을 다시 입력으로 세지 않는다.

**FLOPs.** 계약의 `estimate_tflop`을, `autograd` 행은 `estimate_autograd_tflop`을 그대로 쓴다. 생성은
cache로 한 번만 계산한 token을 한 번만 센다. 예외로 끝난 생성의 값은 끊긴 forward까지 모두 돌았다고 본
것이다. 블록에는 논리 입력을 준다: cache가 덮은 token은 다시 계산하지 않았는데 계산한 것으로 세므로
위쪽 어림이다. 계약의 식에는 그 둘을 나눌 자리가 없다.

블록의 식에 줄 수로 gradient를 켠 forward의 횟수와 token을 따로 센다(원시 줄의 `grad_n_forward`,
`grad_tokens_in`). 그 뜻은 「forward에 들어갈 때 `torch.is_grad_enabled()`가 참이던 것」이다. backward가
있었는데 그런 것이 0이면 블록 안의 forward 전부로 잡는다: 군의 hook이 forward 안에서 gradient를 다시 켠
것인데, 어느 forward인지 모르는 위쪽 어림이다. 그래서 섞인 블록의 값은 둘로 갈린다.

- gradient를 끈 forward와 hook 안에서만 켠 forward만 있으면, 끈 것까지 든다.
- 켠 채 들어간 forward가 하나라도 있으면, hook 안에서만 켠 forward는 들지 않는다. 그 forward의 backward
  몫은 어림에서 빠진다: 이때는 위쪽 어림이 아니다.

**원시 기록의 글.** 생성과 채점의 줄에는 받은 글(template을 적용하기 전)의 hash `prompt_sha256`과
모델에 넣은 글(적용한 뒤)의 hash `input_sha256`이 함께 있다.

**결정성(KS-06).** `enable_determinism`이 켜고 무엇을 켰는지 돌려준다. 스레드 수와 고정 코어는
runtime의 일이다. 확인한 장치는 CPU뿐이다.

**한계.** 통째 forward나 backend의 연산 안에서 hook이 모델의 부분(몸통, 층)을 다시 부르면 모델 자신의
호출과 구별하지 못한다: 거부하지도 세지도 않는다. `activations`가 도는 동안 군의 hook이 backend의
연산(`generate` 등)을 부르면 그 연산은 제 행을 갖지만, 바깥 `activations`가 돌려주는 값에 안쪽 연산의
forward에서 잡힌 값이 섞인다. 임베딩과 도구 호출 형식은 없다. 은닉 상태의 층 번호
i는 i번째(0부터) decoder 층의 출력이다(마지막 층도 끝의 norm 앞).
"""

from __future__ import annotations

import functools
import hashlib
import inspect
import json
import math
import os
import sys
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager, suppress
from dataclasses import dataclass

import torch
from torch.nn.modules import module as torch_module

from fcl.contracts.adapter import (
    Activations,
    BackendSpec,
    Generation,
    LowRankDelta,
    Meter,
    Module,
    Score,
)
from fcl.contracts.canon import sha256_hex
from fcl.contracts.errors import BAD_REQUEST, INTERNAL, ContractError
from fcl.contracts.ledger import (
    BACKWARD_KINDS,
    ModelShape,
    estimate_autograd_tflop,
    estimate_tflop,
)
from fcl.contracts.protocol import ABILITIES as PROTOCOL_ABILITIES
from fcl.runtime.backend.lowrank import DeltaStack
from fcl.runtime.manifest import STOP_RULES

TOP_LOGPROBS = 5
# 임베딩과 도구 호출 형식은 「없음」이다.
ABILITIES = tuple(kind for kind in PROTOCOL_ABILITIES if kind not in ("embed", "tool"))
CUBLAS_WORKSPACE_CONFIG = ":4096:8"


@dataclass(frozen=True)
class GenerationWithLogprobs(Generation):
    """`Generation`에 token마다의 상위 log-prob를 더한 것.

    `top_logprobs[i]`는 i번째 출력 token을 고를 때의 상위 `TOP_LOGPROBS`개
    (token id, log-prob)이고 큰 것이 앞이다. 첫 것이 고른 token이다.
    """

    top_logprobs: tuple[tuple[tuple[int, float], ...], ...] = ()


def enable_determinism(device: str) -> dict:
    """KS-06의 설정을 켜고 켠 것을 돌려준다. 프로세스 전체에 걸린다.

    결정적 알고리즘이 없는 연산은 torch가 예외를 낸다. CUDA에서는 `CUBLAS_WORKSPACE_CONFIG`도
    CUDA를 처음 쓰기 전에 정해야 해서 여기서 정한다.
    """
    applied = {}
    if device.startswith("cuda"):
        applied["cublas_workspace_config"] = os.environ.setdefault(
            "CUBLAS_WORKSPACE_CONFIG", CUBLAS_WORKSPACE_CONFIG
        )
    torch.manual_seed(0)
    torch.use_deterministic_algorithms(True)
    torch.backends.cudnn.benchmark = False
    torch.backends.cudnn.deterministic = True
    applied.update(
        manual_seed=0,
        use_deterministic_algorithms=True,
        cudnn_benchmark=False,
        cudnn_deterministic=True,
        torch_num_threads=torch.get_num_threads(),
    )
    return applied


def _refuse(message: str) -> ContractError:
    return ContractError(BAD_REQUEST, message)


def _finite_or_none(value: float) -> float | None:
    return value if math.isfinite(value) else None


def _count(value: object, what: str, *, least: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < least:
        raise _refuse(f"{what} is an integer of at least {least}")
    return value


def _run(module: Module, inputs: Mapping):
    """backend가 모델을 부르는 유일한 자리. `_is_own_forward`가 호출 stack에서 이것을 찾는다."""
    return module(**inputs)


def _is_own_forward() -> bool:
    """감싼 통째 forward(이 함수를 부른 쪽)를 `_run`이 불렀는가.

    둘 사이에는 `nn.Module`의 호출 코드만 있어야 한다. 부르기 앞에 표시를 세우고 forward가 들어서며 내리는
    것으로는 가르지 못한다: 통째에 건 pre-hook은 그 사이에 불리므로, 거기서 다시 부른 forward가 표시를
    가져간다.
    """
    frame = sys._getframe(2)
    while frame is not None and frame.f_globals is vars(torch_module):
        frame = frame.f_back
    return frame is not None and frame.f_code is _run.__code__


class _Autograd(AbstractContextManager):
    """`autograd` 블록 하나와 거기서 센 것. 한 번 들어가고 한 번 닫힌다.

    군이 이 객체를 놓아도 열린 블록은 backend가 들고 있어 저절로 닫히지 않는다.
    """

    def __init__(self, backend: TorchBackend, call_kind: str):
        self._backend = backend
        self.call_kind = call_kind
        self.start = 0
        self.grad_before = False  # 들어갈 때의 gradient 설정
        self.handles: list = []
        self.forward_context_tokens: list[int] = []
        self.tokens = 0  # 논리 입력: KV cache가 덮은 몫까지
        self.cached_tokens = 0  # 그 가운데 cache가 덮은 몫
        self.grad_n_forward = 0  # 켠 채 들어간 것
        self.grad_tokens = 0
        self.backward_tasks: set[int] = set()
        self.entered = False
        self.closed = False

    def __enter__(self) -> Module:
        return self._backend._open_block(self)

    def __exit__(self, *failure) -> None:
        self._backend._close_block(self)


class TorchBackend:
    """고정 기반 하나를 든 backend. `loader.open_backend`가 만든다.

    `model`의 파라미터는 gradient를 받지 않는 상태로 받고 바뀌지 않는다. 계량기 없이는 만들 수
    없다.
    """

    def __init__(
        self,
        model: Module,
        tokenizer,
        *,
        spec: BackendSpec,
        meter: Meter,
        model_record: Mapping,
        model_max_context: int,
        weights_origin: str,
        shape: ModelShape,
        eos_token_ids: Iterable[int] = (),
        determinism: Mapping | None = None,
        raw_sink: Callable[[dict], object] | None = None,
        before_op: Callable[[], object] | None = None,
    ):
        self._model = model
        self._tokenizer = tokenizer
        self._spec = spec
        self._meter = meter
        self._record_of_model = dict(model_record)
        self._model_max_context = model_max_context
        self._weights_origin = weights_origin
        self._shape = shape
        self._eos = frozenset(eos_token_ids)
        self._determinism = dict(determinism or {})
        self._raw_sink = raw_sink
        self._before_op = before_op
        self._device = torch.device(spec.device)
        self._deltas = DeltaStack(model)
        self._internal_depth = 0
        self._whole_depth = 0  # 모델 통째의 forward 안인가
        self._autograd: _Autograd | None = None
        self._token_counts: dict[str, int] | None = None
        if isinstance(model, torch.nn.Module):
            for module in model.modules():
                self._guard(module, whole=module is model)

    # --- 속성 -------------------------------------------------------------------

    @property
    def spec(self) -> BackendSpec:
        return self._spec

    @property
    def abilities(self) -> tuple[str, ...]:
        return ABILITIES

    @property
    def model_record(self) -> Mapping:
        record = dict(self._record_of_model)
        if "files" in record:
            record["files"] = dict(record["files"])
        return record

    @property
    def model_max_context(self) -> int:
        return self._model_max_context

    @property
    def weights_origin(self) -> str:
        return self._weights_origin

    @property
    def determinism(self) -> dict:
        """`enable_determinism`이 켠 것."""
        return dict(self._determinism)

    @property
    def shape(self) -> ModelShape:
        return self._shape

    @property
    def stop_token_ids(self) -> tuple[int, ...]:
        """생성을 멈추는 종료 token(`eos_token_ids`로 받은 것). 오름차순이다."""
        return tuple(sorted(self._eos))

    def weights_sha256(self) -> str:
        """메모리에 있는 기반 파라미터의 hash(KS-04, V0-18). 얹은 변화량은 들지 않는다.

        장치에서 가져와 세므로 모델 크기만큼 걸린다.
        """
        digest = hashlib.sha256()
        for name, parameter in self._model.named_parameters():
            value = parameter.detach().cpu().contiguous()
            digest.update(json.dumps([name, str(value.dtype), list(value.shape)]).encode())
            digest.update(value.view(torch.uint8).numpy().tobytes())
        return digest.hexdigest()

    # --- prompt -----------------------------------------------------------------

    def _encode(self, prompt: str) -> tuple[str, list[int]]:
        """모델에 넣을 글(template 적용)과 그 token."""
        if not isinstance(prompt, str):
            raise _refuse("a prompt is a string")
        if self._tokenizer.chat_template:
            text = self._tokenizer.apply_chat_template(
                [{"role": "user", "content": prompt}],
                tokenize=False,
                add_generation_prompt=True,
            )
            ids = self._tokenizer(text, add_special_tokens=False)["input_ids"]
        else:
            text = prompt
            ids = self._tokenizer(text, add_special_tokens=True)["input_ids"]
        if not ids:
            raise _refuse("the prompt has no tokens")
        return text, list(ids)

    def _encode_continuation(self, continuation: str) -> list[int]:
        """문맥 뒤에 이을 글의 token. template도 special token도 더하지 않는다."""
        if not isinstance(continuation, str):
            raise _refuse("a continuation is a string")
        ids = list(self._tokenizer(continuation, add_special_tokens=False)["input_ids"])
        if not ids:
            raise _refuse("a continuation has no tokens")
        return ids

    def encode(self, text: str, *, template: bool) -> tuple[int, ...]:
        """모델에 넣을 token. 참이면 prompt와 문맥의 것, 거짓이면 `loglik`의 후보의 것이다."""
        return tuple(self._encode(text)[1] if template else self._encode_continuation(text))

    def _check_length(self, tokens_in: int, extra: int) -> None:
        if tokens_in + extra > self._spec.served_w:
            raise _refuse(
                f"the input of {tokens_in} tokens plus {extra} exceeds the served context of "
                f"{self._spec.served_w} tokens; the input is never cut"
            )

    def count_tokens(self, prompt: str) -> int:
        count = len(self._encode(prompt)[1])
        if self._token_counts is not None:
            self._token_counts[sha256_hex(prompt.encode())] = count
        return count

    @contextmanager
    def counted_tokens(self) -> Iterator[Callable[[str], int | None]]:
        """질문 하나에서 count_tokens로 센 길이만 실행기에 돌려준다. key는 틀 적용 전 글의 hash다."""
        counts: dict[str, int] = {}
        self._token_counts = counts
        try:
            yield counts.get
        finally:
            self._token_counts = None

    # --- 호출 -------------------------------------------------------------------

    @contextmanager
    def _operation(self, record: Callable[[int, float], object]) -> Iterator[Callable]:
        """모델 연산 하나. 안에서는 받은 함수로만 모델을 부른다(gradient가 없고 `autograd`의 셈에 들지
        않는다).

        나갈 때 `record(부른 횟수, ms)`를 부른다. 예외로 나가도 부르고 그 예외를 그대로 올린다.
        `record`가 낸 예외는 그것보다 앞선다. 모델을 한 번도 부르지 않았으면 적을 것이 없다.
        """
        n_forward = 0

        def run(module: Module, **inputs):
            nonlocal n_forward
            n_forward += 1  # 도중에 끊겨도 부른 것이다
            return _run(module, inputs)

        start = time.perf_counter_ns()
        self._internal_depth += 1
        try:
            with torch.no_grad():
                yield run
        finally:
            self._internal_depth -= 1
            wall_ms = (time.perf_counter_ns() - start) / 1_000_000
            if n_forward:
                record(n_forward, wall_ms)

    def _tensor(self, ids: Sequence[int]):
        return torch.tensor([list(ids)], dtype=torch.long, device=self._device)

    def _ask(self) -> None:
        """forward 앞. 지금 모델 연산을 받지 않으면 `before_op`가 예외를 낸다."""
        if self._before_op is not None:
            self._before_op()

    def _report(
        self,
        call_kind: str,
        raw: dict,
        *,
        tokens_in: int,
        tokens_out: int,
        wall_ms: float,
        n_forward: int,
        n_backward: int = 0,
        tokens_cache_read: int = 0,
        tflop_est: float | None = None,
        retry_index: int = 0,
        forward_context_tokens: Sequence[int] | None = None,
    ) -> None:
        """계량기에 행 하나를 적고, `raw_sink`에 원시 출력을 준다(적기가 실패해도 준다).

        둘 다 실패하면 계량기의 예외가 올라간다. 예산을 넘긴 것이 원시 기록의 실패에 가리면 안 된다.
        """
        if tflop_est is None:
            tflop_est = estimate_tflop(self._shape, tokens_in, tokens_out)
        record = {"call_kind": call_kind, **raw}
        context = (
            {"forward_context_tokens": forward_context_tokens}
            if forward_context_tokens is not None else {}
        )
        try:
            self._meter.call(
                call_kind,
                tokens_in_logical=tokens_in,
                tokens_out=tokens_out,
                wall_ms=wall_ms,
                tokens_cache_read=tokens_cache_read,
                n_forward=n_forward,
                n_backward=n_backward,
                tflop_est=tflop_est,
                retry_index=retry_index,
                **context,
            )
        except BaseException:
            if self._raw_sink is not None:
                with suppress(Exception):
                    self._raw_sink(record)
            raise
        if self._raw_sink is not None:
            self._raw_sink(record)

    def generate(
        self,
        prompt: str,
        *,
        max_new_tokens: int,
        retry_index: int = 0,
        stop_rule: str = STOP_RULES[0],
        token_logprobs: bool = False,
    ) -> GenerationWithLogprobs:
        """greedy 생성. `stop_rule`은 manifest의 `decode.stop_rule`과 같은 이름이다.

        `newline-after-text`는 글자가 나온 뒤의 첫 줄바꿈이나 종료 token에서 멈춘다. `eos-only`는
        종료 token에서만 멈춘다. 둘 다 `max_new_tokens`에서 멈춘다. 돌려주는 `text`는 앞의 공백과
        줄바꿈을 뗀 글이고, `newline-after-text`는 멈춘 줄바꿈 앞까지다. `token_ids`는 멈출 때까지
        나온 것 전부(멈추게 한 token 포함)다.
        """
        _count(max_new_tokens, "max_new_tokens", least=1)
        _count(retry_index, "retry_index", least=0)
        if stop_rule not in STOP_RULES:
            raise _refuse(f"stop_rule is one of {list(STOP_RULES)}")
        text_in, ids = self._encode(prompt)
        self._check_length(len(ids), max_new_tokens)
        until_newline = stop_rule == STOP_RULES[0]
        hashes = {
            "prompt_sha256": sha256_hex(prompt.encode()),
            "input_sha256": sha256_hex(text_in.encode()),
        }
        self._ask()

        token_ids: list[int] = []
        tops: list[tuple[tuple[int, float], ...]] = []
        text = ""
        discard_last = False

        def record(n_forward: int, wall_ms: float) -> None:
            raw = {
                **hashes,
                "tokens_in": len(ids),
                "token_ids": token_ids,
                "text": text,
                "top_logprobs": [[[i, _finite_or_none(v)] for i, v in top] for top in tops],
                "retry_index": retry_index,
            }
            self._report(
                "generate",
                raw,
                tokens_in=len(ids),
                tokens_out=len(token_ids),
                wall_ms=wall_ms,
                n_forward=n_forward,
                retry_index=retry_index,
            )

        with self._operation(record) as run:
            next_ids, past, ended = self._tensor(ids), None, False
            while not ended and len(token_ids) < max_new_tokens:
                output = run(
                    self._model,
                    input_ids=next_ids,
                    past_key_values=past,
                    use_cache=True,
                    logits_to_keep=1,
                )
                past = output.past_key_values
                logprobs = torch.log_softmax(output.logits[0, -1].float(), dim=-1)
                # 동률이면 번호가 작은 token. 첫 것이 greedy의 답이다.
                values, indices = torch.sort(logprobs, descending=True, stable=True)
                top = tuple(zip(indices[:TOP_LOGPROBS].tolist(), values[:TOP_LOGPROBS].tolist()))
                token = top[0][0]
                token_ids.append(token)
                tops.append(top)
                # 다음 forward가 예외로 끊겨도 행에 남도록 token마다 그때까지의 글을 만든다
                before = text
                discard_last = ended = token in self._eos
                text = self._decode(token_ids[:-1] if ended else token_ids)
                if until_newline:
                    text, newline, _ = text.partition("\n")
                    ended = ended or bool(newline)
                    discard_last = discard_last or (bool(newline) and text == before)
                next_ids = self._tensor([token])
        if not all(math.isfinite(value) for top in tops for _, value in top):
            raise ContractError(INTERNAL, "the model produced a log-probability that is not finite")
        chosen = None
        if token_logprobs:
            answer_tops = tops[:-1] if discard_last else tops
            chosen = tuple(top[0][1] for top in answer_tops)
        return GenerationWithLogprobs(
            text=text,
            token_ids=tuple(token_ids),
            tokens_in=len(ids),
            token_logprobs=chosen,
            top_logprobs=tuple(tops),
        )

    def _decode(self, token_ids: Sequence[int]) -> str:
        """special token을 뺀 글에서 앞의 공백과 줄바꿈을 뗀 것."""
        return self._tokenizer.decode(
            list(token_ids), skip_special_tokens=True, clean_up_tokenization_spaces=False
        ).lstrip()

    def loglik(self, context: str, continuations: Sequence[str]) -> tuple[Score, ...]:
        """`context` 뒤에 각 글이 이어질 log 확률의 합. 후보마다 forward 하나와 call 행 하나다.

        문맥에 chat template을 적용한 뒤 후보의 token을 잇는다. 모든 후보의 길이를 먼저 보고, 하나라도
        한도를 넘으면 모델을 부르지 않는다.
        """
        if isinstance(continuations, str):
            raise _refuse("continuations is a sequence of strings")
        text_in, context_ids = self._encode(context)
        encoded = []
        for continuation in continuations:
            ids = self._encode_continuation(continuation)
            self._check_length(len(context_ids), len(ids))
            encoded.append((continuation, ids))

        hashes = {
            "prompt_sha256": sha256_hex(context.encode()),
            "input_sha256": sha256_hex(text_in.encode()),
        }
        scores = []
        for continuation, ids in encoded:
            self._ask()
            named = {**hashes, "continuation_sha256": sha256_hex(continuation.encode())}
            scores.append(self._score(context_ids, ids, named))
        return tuple(scores)

    def _score(self, context_ids: list[int], ids: list[int], hashes: Mapping) -> Score:
        """후보 하나의 forward와 그 행."""
        ll_sum = math.nan  # 예외로 끊기면 이대로라 원시 줄의 값이 null이다

        def record(n_forward: int, wall_ms: float) -> None:
            raw = {
                **hashes,
                "tokens_in": len(context_ids),
                "ll_sum": _finite_or_none(ll_sum),
                "n_tokens": len(ids),
            }
            self._report(
                "loglik",
                raw,
                tokens_in=len(context_ids),
                tokens_out=len(ids),
                wall_ms=wall_ms,
                n_forward=n_forward,
            )

        with self._operation(record) as run:
            output = run(
                self._model,
                input_ids=self._tensor(context_ids + ids[:-1]),
                use_cache=False,
                logits_to_keep=len(ids),
            )
            logprobs = torch.log_softmax(output.logits[0].float(), dim=-1)
            targets = self._tensor(ids)[0]
            chosen = logprobs.gather(1, targets[:, None])[:, 0]
            ll_sum = float(chosen.double().sum())
        if not math.isfinite(ll_sum):
            raise ContractError(INTERNAL, "the model produced a score that is not finite")
        return Score(ll_sum, len(ids))

    def activations(
        self, text: str, *, hidden: Iterable[int] = (), ffn: Iterable[int] = ()
    ) -> Activations:
        """forward 한 번에서 고른 층의 은닉 상태와 FFN down-projection의 입력을 읽는다.

        `text`에 chat template을 적용한 것을 넣고 값의 모양은 [token, 차원]이다(token 수는
        `count_tokens(text)`).
        """
        layers = self._model.model.layers
        hidden, ffn = tuple(sorted(set(hidden))), tuple(sorted(set(ffn)))
        for index in (*hidden, *ffn):
            if not isinstance(index, int) or not 0 <= index < len(layers):
                raise _refuse(f"a layer is a number from 0 to {len(layers) - 1}")
        text_in, ids = self._encode(text)
        self._check_length(len(ids), 0)
        self._ask()

        states, inputs, handles = {}, {}, []

        def keep_output(index):
            def hook(module, args, output):
                value = output[0] if isinstance(output, tuple) else output
                states[index] = value[0].detach().clone()

            return hook

        def keep_input(index):
            def hook(module, args):
                inputs[index] = args[0][0].detach().clone()

            return hook

        raw = {
            "input_sha256": sha256_hex(text_in.encode()),
            "tokens_in": len(ids),
            "hidden_layers": list(hidden),
            "ffn_layers": list(ffn),
        }

        def record(n_forward: int, wall_ms: float) -> None:
            self._report(
                "hidden",
                raw,
                tokens_in=len(ids),
                tokens_out=0,
                wall_ms=wall_ms,
                n_forward=n_forward,
            )

        with self._operation(record) as run:
            try:
                for index in hidden:
                    handles.append(layers[index].register_forward_hook(keep_output(index)))
                for index in ffn:
                    down = layers[index].mlp.down_proj
                    handles.append(down.register_forward_pre_hook(keep_input(index)))
                run(self._model.model, input_ids=self._tensor(ids), use_cache=False)
            finally:
                for handle in handles:
                    handle.remove()
        return Activations(states, inputs)

    # --- autograd ---------------------------------------------------------------

    def _guard(self, module: Module, *, whole: bool) -> None:
        """`module.forward`를 감싸 backend를 거치지 않는 호출을 막고 블록 안의 forward를 센다.

        hook이 아니라 `forward`를 감싸므로 `module(x)`와 `module.forward(x)`가 같다.
        """
        forward = module.forward
        parameters = inspect.signature(forward)

        @functools.wraps(forward)
        def part(*args, **kwargs):
            if not (self._whole_depth or self._internal_depth):
                raise _refuse(
                    "a part of the model runs only through the backend or inside a forward of "
                    "the whole model"
                )
            return forward(*args, **kwargs)

        @functools.wraps(forward)
        def whole_model(*args, **kwargs):
            if not self._internal_depth:
                self._enter_block_forward(parameters.bind(*args, **kwargs).arguments)
            elif not _is_own_forward():
                raise _refuse(
                    "the whole model is not called again while an operation of the backend runs"
                )
            self._whole_depth += 1
            try:
                return forward(*args, **kwargs)
            finally:
                self._whole_depth -= 1

        module.forward = whole_model if whole else part

    def _enter_block_forward(self, arguments: Mapping) -> None:
        """블록 안의 forward 하나를 모델에 넣기 앞에서 거르고 센다."""
        block = self._autograd
        if block is None:
            raise _refuse("the model is called only through the backend or inside autograd")
        given = arguments.get("input_ids")
        if given is None:
            given = arguments.get("inputs_embeds")
        if given is None or given.ndim < 2:
            raise _refuse("a forward takes input_ids or inputs_embeds with a batch dimension")
        batch, length = given.shape[:2]
        past = arguments.get("past_key_values")
        cached = 0 if past is None else int(past.get_seq_length())  # tensor로 주는 cache가 있다
        context = cached + length
        if context <= 0:
            raise _refuse("a forward needs a positive context length")
        self._check_length(context, 0)
        self._ask()
        tokens = batch * context
        block.forward_context_tokens.append(context)
        block.tokens += tokens
        block.cached_tokens += batch * cached
        if torch.is_grad_enabled():
            block.grad_n_forward += 1
            block.grad_tokens += tokens

    def _watch_backward(self, block: _Autograd) -> list:
        """gradient가 지나는 출력마다 hook을 걸어 backward를 센다."""

        def record_task(gradient):
            if block.closed:
                raise _refuse("backward ran outside the autograd block that ran the forward")
            block.backward_tasks.add(torch._C._current_graph_task_id())

        def watch(module, args, output):
            if self._internal_depth:
                return
            value = output
            if not isinstance(value, torch.Tensor):
                value = getattr(output, "logits", None)
                if value is None:
                    value = getattr(output, "last_hidden_state", None)
            if value is not None and value.requires_grad:
                value.register_hook(record_task)

        watched = [self._model, self._model.model]
        watched += [m for m in self._model.modules() if isinstance(m, torch.nn.Linear)]
        return [module.register_forward_hook(watch) for module in watched]

    def autograd(self, call_kind: str = "train") -> AbstractContextManager[Module]:
        """gradient가 흐르는 모델을 내준다. 나갈 때 call 행 하나를 적는다(예외로 나가도 적는다).

        기반 파라미터에는 gradient가 없다. 블록 밖에서 forward를 부르거나 블록 안의 forward를
        블록 밖에서 backward하면 BAD_REQUEST다. 블록은 겹치지 않는다. `call_kind`는 train 또는
        sleep이다. 블록 안에서 부른 `generate`, `loglik`, `activations`는 자기 행을 따로 갖고 이
        블록의 셈에 들지 않는다.

        블록은 그것을 연 호출(군의 method) 안에서 닫는다. 연 채 끝난 호출의 블록은 세션이 닫고
        (`watch_blocks`) 그 요청은 INTERNAL이다.
        """
        return _Autograd(self, call_kind)

    def _open_block(self, block: _Autograd) -> Module:
        if block.call_kind not in BACKWARD_KINDS:
            raise _refuse(f"call_kind of autograd is one of {list(BACKWARD_KINDS)}")
        if self._autograd is not None:
            raise _refuse("autograd blocks do not nest")
        if block.entered:
            raise _refuse("an autograd block is entered once")
        self._ask()
        block.entered = True
        block.handles = self._watch_backward(block)
        block.grad_before = torch.is_grad_enabled()
        self._autograd = block
        block.start = time.perf_counter_ns()
        torch.set_grad_enabled(True)
        return self._model

    def _close_block(self, block: _Autograd) -> None:
        """블록을 닫고 행과 원시 줄을 적는다. 이미 닫힌 블록이면 아무것도 바꾸지 않는다."""
        if self._autograd is not block:
            return
        self._autograd = None
        block.closed = True
        torch.set_grad_enabled(block.grad_before)
        for handle in block.handles:
            handle.remove()
        self._model.requires_grad_(False)
        self._model.zero_grad(set_to_none=True)
        wall_ms = (time.perf_counter_ns() - block.start) / 1_000_000
        backward = len(block.backward_tasks)
        n_forward = len(block.forward_context_tokens)
        if backward and not block.grad_n_forward:
            # 군의 hook이 gradient를 끈 forward 안에서 다시 켰다. 어느 것인지 몰라 전부로 본다.
            block.grad_n_forward, block.grad_tokens = n_forward, block.tokens
        flops = estimate_autograd_tflop(
            self._shape,
            tokens_in=block.tokens,
            n_forward=n_forward,
            grad_tokens_in=block.grad_tokens,
            grad_n_forward=block.grad_n_forward,
            n_backward=backward,
        )
        raw = {
            "input_sha256": None,  # 넣은 것은 블록 안의 일이라 글이 없다
            "tokens_in": block.tokens,
            "n_forward": n_forward,
            "n_backward": backward,
            "grad_tokens_in": block.grad_tokens,
            "grad_n_forward": block.grad_n_forward,
        }
        self._report(
            block.call_kind,
            raw,
            tokens_in=block.tokens,
            tokens_out=0,
            wall_ms=wall_ms,
            n_forward=n_forward,
            n_backward=backward,
            tokens_cache_read=block.cached_tokens,
            tflop_est=flops,
            forward_context_tokens=block.forward_context_tokens,
        )

    def watch_blocks(self) -> Callable[[], bool]:
        """군의 호출 하나 앞에서 부른다. 돌려주는 함수는 그 호출이 끝난 뒤, 구간을 닫기 앞에 부른다.

        그 함수는 열려 있는 블록이 있으면 닫고 참을 준다. gradient 설정은 블록에 들어갈 때가 아니라
        호출 앞의 것으로 되돌린다: 군이 설정을 바꾼 안쪽에서 블록에 들어갔을 수 있다. 닫으면서 적다가
        난 예외(예산, 쓰기의 실패)는 올리지 않는다: 계량기와 기록기에 이미 남고, 세션은 어차피 그
        요청을 오류로 끝낸다.
        """
        grad_before = torch.is_grad_enabled()

        def close_open_block() -> bool:
            block = self._autograd
            if block is None:
                return False
            with suppress(Exception):
                self._close_block(block)
            torch.set_grad_enabled(grad_before)
            return True

        return close_open_block

    # --- 변화량과 KV cache ------------------------------------------------------

    def attach_delta(self, name: str, delta: LowRankDelta) -> None:
        self._deltas.attach(name, delta)

    def replace_delta(self, name: str, delta: LowRankDelta) -> None:
        self._deltas.replace(name, delta)

    def detach_delta(self, name: str) -> None:
        self._deltas.detach(name)

    @property
    def kv_cache_tokens(self) -> int:
        return 0

    def drop_kv_cache(self) -> None:
        """남기는 cache가 없다."""

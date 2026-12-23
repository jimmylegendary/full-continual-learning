"""계약의 `adapter.Backend`를 PyTorch Llama 계열 모델로 구현한다.

**모델을 부르는 길.** `generate`, `loglik`, `activations`와 `autograd` 블록뿐이다. 그 밖의 길로
모델을 부르면 BAD_REQUEST다. 모든 연산은 만들 때 받은 계량기에 그 직후 기록한다(`loglik`은
후보마다). 계량기가 낸 예외는 잡지 않는다. 기록이 예외를 내도 그 연산의 원시 출력은
`raw_sink`에 준 뒤에 예외를 올린다. 문항을 묶어 돌리지 않는다.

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
넣는 것은 후보의 마지막 token을 뺀 것이다). `autograd` 행의 입력은 블록 안 forward가 받은 token의
합이고 출력은 0이다.

**FLOPs.** 계약의 `estimate_tflop`을 그대로 쓴다. 그 식은 forward의 것이라 `autograd` 행의
어림에는 backward의 연산량이 들어 있지 않다(계약에 backward의 식이 없다).

**결정성(KS-06).** `enable_determinism`이 켜고 무엇을 켰는지 돌려준다. 스레드 수와 고정 코어는
runtime의 일이다. 확인한 장치는 CPU뿐이다.

**한계.** forward가 예외로 끊긴 연산(메모리 부족 등)은 행이 없다. 임베딩과 도구 호출 형식은
없다. 은닉 상태의 층 번호 i는 i번째(0부터) decoder 층의 출력이다(마지막 층도 끝의 norm 앞).
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass

import torch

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
from fcl.contracts.ledger import BACKWARD_KINDS, ModelShape, estimate_tflop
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


class _Autograd:
    """`autograd` 블록 하나에서 센 것."""

    def __init__(self):
        self.n_forward = 0
        self.tokens = 0
        self.backward_tasks: set[int] = set()
        self.closed = False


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
        self._device = torch.device(spec.device)
        self._deltas = DeltaStack(model)
        self._internal_depth = 0
        self._autograd: _Autograd | None = None
        inner = getattr(model, "model", None)
        if isinstance(inner, torch.nn.Module):
            inner.register_forward_pre_hook(self._guard_forward, with_kwargs=True)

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
        return len(self._encode(prompt)[1])

    # --- 호출 -------------------------------------------------------------------

    @contextmanager
    def _internal(self) -> Iterator[None]:
        """backend 자신의 forward. `autograd`의 셈에 들지 않고 gradient가 없다."""
        self._internal_depth += 1
        try:
            with torch.no_grad():
                yield
        finally:
            self._internal_depth -= 1

    def _tensor(self, ids: Sequence[int]):
        return torch.tensor([list(ids)], dtype=torch.long, device=self._device)

    def _report(
        self,
        call_kind: str,
        raw: dict,
        *,
        tokens_in: int,
        tokens_out: int,
        wall_ms: float,
        n_forward: int = 1,
        n_backward: int = 0,
        tflop_est: float | None = None,
        retry_index: int = 0,
    ) -> None:
        """계량기에 행 하나를 적고, `raw_sink`에 원시 출력을 준다(적기가 실패해도 준다)."""
        if tflop_est is None:
            tflop_est = estimate_tflop(self._shape, tokens_in, tokens_out)
        try:
            self._meter.call(
                call_kind,
                tokens_in_logical=tokens_in,
                tokens_out=tokens_out,
                wall_ms=wall_ms,
                n_forward=n_forward,
                n_backward=n_backward,
                tflop_est=tflop_est,
                retry_index=retry_index,
            )
        finally:
            if self._raw_sink is not None:
                self._raw_sink({"call_kind": call_kind, **raw})

    def generate(
        self,
        prompt: str,
        *,
        max_new_tokens: int,
        retry_index: int = 0,
        stop_rule: str = STOP_RULES[0],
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

        token_ids: list[int] = []
        tops: list[tuple[tuple[int, float], ...]] = []
        start = time.perf_counter_ns()
        with self._internal():
            next_ids, past = self._tensor(ids), None
            while len(token_ids) < max_new_tokens:
                output = self._model(
                    input_ids=next_ids, past_key_values=past, use_cache=True, logits_to_keep=1
                )
                past = output.past_key_values
                logprobs = torch.log_softmax(output.logits[0, -1].float(), dim=-1)
                # 동률이면 번호가 작은 token. 첫 것이 greedy의 답이다.
                values, indices = torch.sort(logprobs, descending=True, stable=True)
                top = tuple(
                    zip(indices[:TOP_LOGPROBS].tolist(), values[:TOP_LOGPROBS].tolist())
                )
                token = top[0][0]
                token_ids.append(token)
                tops.append(top)
                if token in self._eos:
                    break
                if until_newline and "\n" in self._decode(token_ids):
                    break
                next_ids = self._tensor([token])
        wall_ms = (time.perf_counter_ns() - start) / 1_000_000

        said = token_ids[:-1] if token_ids[-1] in self._eos else token_ids
        text = self._decode(said)
        if until_newline:
            text = text.split("\n", 1)[0]
        raw = {
            "input_sha256": sha256_hex(text_in.encode()),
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
            n_forward=len(token_ids),
            retry_index=retry_index,
        )
        if not all(math.isfinite(value) for top in tops for _, value in top):
            raise ContractError(INTERNAL, "the model produced a log-probability that is not finite")
        return GenerationWithLogprobs(text, tuple(token_ids), len(ids), tuple(tops))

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

        input_sha256 = sha256_hex(text_in.encode())
        scores = []
        for continuation, ids in encoded:
            start = time.perf_counter_ns()
            with self._internal():
                output = self._model(
                    input_ids=self._tensor(context_ids + ids[:-1]),
                    use_cache=False,
                    logits_to_keep=len(ids),
                )
                logprobs = torch.log_softmax(output.logits[0].float(), dim=-1)
                targets = self._tensor(ids)[0]
                chosen = logprobs.gather(1, targets[:, None])[:, 0]
                ll_sum = float(chosen.double().sum())
            wall_ms = (time.perf_counter_ns() - start) / 1_000_000
            raw = {
                "input_sha256": input_sha256,
                "tokens_in": len(context_ids),
                "continuation_sha256": sha256_hex(continuation.encode()),
                "ll_sum": _finite_or_none(ll_sum),
                "n_tokens": len(ids),
            }
            self._report(
                "loglik",
                raw,
                tokens_in=len(context_ids),
                tokens_out=len(ids),
                wall_ms=wall_ms,
            )
            if not math.isfinite(ll_sum):
                raise ContractError(INTERNAL, "the model produced a score that is not finite")
            scores.append(Score(ll_sum, len(ids)))
        return tuple(scores)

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

        start = time.perf_counter_ns()
        try:
            for index in hidden:
                handles.append(layers[index].register_forward_hook(keep_output(index)))
            for index in ffn:
                down = layers[index].mlp.down_proj
                handles.append(down.register_forward_pre_hook(keep_input(index)))
            with self._internal():
                self._model.model(input_ids=self._tensor(ids), use_cache=False)
        finally:
            for handle in handles:
                handle.remove()
        wall_ms = (time.perf_counter_ns() - start) / 1_000_000
        raw = {
            "input_sha256": sha256_hex(text_in.encode()),
            "tokens_in": len(ids),
            "hidden_layers": list(hidden),
            "ffn_layers": list(ffn),
        }
        self._report("hidden", raw, tokens_in=len(ids), tokens_out=0, wall_ms=wall_ms)
        return Activations(states, inputs)

    # --- autograd ---------------------------------------------------------------

    def _guard_forward(self, module, args, kwargs) -> None:
        """backend를 거치지 않는 forward를 막고, `autograd` 안의 forward를 센다."""
        if self._internal_depth:
            return
        block = self._autograd
        if block is None:
            raise _refuse("the model is called only through the backend or inside autograd")
        ids = kwargs.get("input_ids", args[0] if args else None)
        if ids is None:
            embeds = kwargs["inputs_embeds"]
            tokens = embeds.shape[0] * embeds.shape[1]
        else:
            tokens = ids.numel()
        block.n_forward += 1
        block.tokens += tokens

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

    @contextmanager
    def autograd(self, call_kind: str = "train") -> Iterator[Module]:
        """gradient가 흐르는 모델을 내준다. 나갈 때 call 행 하나를 적는다(예외로 나가도 적는다).

        기반 파라미터에는 gradient가 없다. 블록 밖에서 forward를 부르거나 블록 안의 forward를
        블록 밖에서 backward하면 BAD_REQUEST다. 블록은 겹치지 않는다. `call_kind`는 train 또는
        sleep이다. 블록 안에서 부른 `generate`, `loglik`, `activations`는 자기 행을 따로 갖고 이
        블록의 셈에 들지 않는다.
        """
        if call_kind not in BACKWARD_KINDS:
            raise _refuse(f"call_kind of autograd is one of {list(BACKWARD_KINDS)}")
        if self._autograd is not None:
            raise _refuse("autograd blocks do not nest")
        block = _Autograd()
        handles = self._watch_backward(block)
        self._autograd = block
        start = time.perf_counter_ns()
        try:
            with torch.enable_grad():
                yield self._model
        finally:
            self._autograd = None
            block.closed = True
            for handle in handles:
                handle.remove()
            self._model.requires_grad_(False)
            self._model.zero_grad(set_to_none=True)
            wall_ms = (time.perf_counter_ns() - start) / 1_000_000
            backward = len(block.backward_tasks)
            flops = 0.0
            if block.n_forward:
                flops = estimate_tflop(self._shape, block.tokens, 0, block.n_forward)
            raw = {
                "input_sha256": None,  # 넣은 것은 블록 안의 일이라 글이 없다
                "tokens_in": block.tokens,
                "n_forward": block.n_forward,
                "n_backward": backward,
            }
            self._report(
                call_kind,
                raw,
                tokens_in=block.tokens,
                tokens_out=0,
                wall_ms=wall_ms,
                n_forward=block.n_forward,
                n_backward=backward,
                tflop_est=flops,
            )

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

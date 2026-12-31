"""BS-3(학습 메모리): 학습 step 하나(forward + backward)의 메모리 최댓값과 시간.

설정은 방법 둘(LoRA, 모듈 stub) × 길이 × dtype이고 설정마다 자식 프로세스 하나가 step을 한 번 돌린다.
optimizer step은 하지 않는다. stub은 자리를 채우는 것이고 실제 기제의 크기가 아니다. 메모리 값은 모두
byte이고 cuda가 아니면 null이다.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass

from experiments.p0.spike.records import reason_text
from experiments.p0.spike.stats import table
from fcl.contracts.adapter import LowRankDelta
from fcl.contracts.canon import hash_obj

INPUT_SEED, VALUE_SEED = "bs3-input-0", 0
LENGTHS = (1024, 2048, 4096, 8192)
DTYPES = ("float32", "bfloat16")
RANK = 16
INITIAL_SCALE = 0.01  # 학습되는 값의 처음 값(정규 난수)에 곱하는 수
LORA_MODULES = (
    "self_attn.q_proj", "self_attn.k_proj", "self_attn.v_proj", "self_attn.o_proj",
    "mlp.gate_proj", "mlp.up_proj", "mlp.down_proj",
)  # fmt: skip
REFERENCE_12GIB = 12 * 1024**3 * 9 // 10  # 0.9 × 12GiB, 소수점 아래 버림

READINGS = ("allocated_before", "max_allocated", "max_reserved", "total_vram")


class BadStep(Exception):
    """step이 돌았지만 재려던 학습이 아니다."""


# --- 입력 ---------------------------------------------------------------------------


def make_input(length: int, n_vocab: int, special: Collection[int]):
    """special token이 아닌 token id를 정확히 `length`개, 모양 [1, `length`]로. 같은 인자면 늘 같다."""
    import torch

    ordinary = [token for token in range(n_vocab) if token not in special]
    return torch.tensor([random.Random(INPUT_SEED).choices(ordinary, k=length)])


def _input_for(backend, length: int):
    # 공개된 길은 종료 token만 알려 준다. special token 전부는 tokenizer의 표에만 있다
    tokenizer = backend._tokenizer
    added = tokenizer.added_tokens_decoder.items()
    return make_input(length, len(tokenizer), {i for i, token in added if token.special})


# --- 방법: 걸기, 떼기, 학습되는 값 ---------------------------------------------------------


@dataclass(frozen=True)
class Trained:
    """모델에 건 값. `moving`은 첫 backward에서 gradient가 0일 까닭이 없는 것이다."""

    values: Sequence
    moving: Sequence


# (backend, 블록이 내준 모델)을 받아 걸고, 나갈 때 뗀다
Method = Callable[..., AbstractContextManager[Trained]]


def _draw(model) -> Callable:
    """고정 seed의 작은 난수로 학습되는 float32 행렬을 차례로 만든다. CPU에서 뽑아 장치로 옮긴다."""
    import torch

    generator, device = torch.Generator().manual_seed(VALUE_SEED), next(model.parameters()).device

    def draw(rows: int, columns: int):
        value = torch.randn(rows, columns, generator=generator, dtype=torch.float32)
        return (value * INITIAL_SCALE).to(device).requires_grad_(True)

    return draw


@contextmanager
def lora(backend, model) -> Iterator[Trained]:
    """층마다의 선형 일곱에 r = 16의 저랭크 변화량을 건다. B가 0이라 A의 첫 gradient는 0이다."""
    import torch

    draw, factors = _draw(model), {}
    for index, layer in enumerate(model.model.layers):
        for name in LORA_MODULES:
            linear = layer.get_submodule(name)
            down = draw(RANK, linear.in_features)
            up = torch.zeros(linear.out_features, RANK, device=down.device, requires_grad=True)
            factors[f"model.layers.{index}.{name}"] = down, up
    backend.attach_delta("lora", LowRankDelta(factors))
    try:
        yield Trained(
            [value for pair in factors.values() for value in pair],
            [up for _, up in factors.values()],
        )
    finally:
        backend.detach_delta("lora")


@contextmanager
def stub(backend, model) -> Iterator[Trained]:
    """층마다 mlp의 출력에 두 층 망(d → d → d, 사이에 SiLU, bias 없음)의 출력을 더한다.

    망의 입력은 mlp의 입력이다. 모델의 submodule로 두지 않는다: backend가 블록을 닫을 때 모델의
    파라미터에서 gradient를 끈다.
    """
    import torch

    draw, width = _draw(model), model.config.hidden_size
    values, handles = [], []

    def add(first, second):
        def hook(module, inputs, output):
            hidden = torch.nn.functional.silu(inputs[0].to(torch.float32) @ first.T)
            return output + (hidden @ second.T).to(output.dtype)

        return hook

    try:
        for layer in model.model.layers:
            pair = draw(width, width), draw(width, width)
            values += pair
            handles.append(layer.mlp.register_forward_hook(add(*pair)))
        yield Trained(values, values)
    finally:
        for handle in handles:
            handle.remove()


METHODS: dict[str, Method] = {"lora": lora, "stub": stub}
METHOD_NAMES = {"lora": f"LoRA(r = {RANK})", "stub": "모듈 stub"}


# --- 재기 ---------------------------------------------------------------------------


def instruments(device: str) -> tuple[object | None, Callable[[], float]]:
    """(torch.cuda, 시계). cuda가 아니면 앞이 None이다. 시험이 대역을 넣는 자리다."""
    import torch

    return (torch.cuda if device.startswith("cuda") else None), time.perf_counter


def read_peak(found: dict, cuda) -> None:
    found["max_allocated"] = cuda.max_memory_allocated()
    found["max_reserved"] = cuda.max_memory_reserved()
    found["total_vram"] = cuda.get_device_properties().total_memory


def timed_step(model, ids, found: dict, cuda, clock: Callable[[], float]) -> None:
    """forward와 backward를 한 번 돌리고 잰 것을 `found`에 적는다. 재는 차례는 여기에만 있다."""
    if cuda is not None:
        found["allocated_before"] = cuda.memory_allocated()
        cuda.reset_peak_memory_stats()
        cuda.synchronize()
    started = clock()
    model(input_ids=ids, labels=ids, use_cache=False).loss.backward()
    if cuda is not None:
        cuda.synchronize()
    found["step_s"] = clock() - started
    if cuda is not None:
        read_peak(found, cuda)


def check_gradients(model, trained: Trained) -> None:
    """backward 바로 뒤, 블록 안에서 본다. 블록을 닫으면 backend가 기반의 gradient를 지운다."""
    if touched := [name for name, value in model.named_parameters() if value.grad is not None]:
        raise BadStep(f"{len(touched)} base parameters got a gradient: {touched[0]}")
    gradients = [value.grad for value in trained.values]
    if missing := sum(gradient is None for gradient in gradients):
        raise BadStep(f"{missing} of {len(gradients)} trained values have no gradient")
    if not all(gradient.isfinite().all() for gradient in gradients):
        raise BadStep("a gradient is not finite")
    if still := sum(not value.grad.any() for value in trained.moving):
        raise BadStep(f"the gradient of {still} trained values is zero")


def measure_step(
    backend, method: Method, ids, found: dict, cuda, clock: Callable[[], float]
) -> None:
    """한 방법을 걸고 step 하나를 재고 뗀다. 잰 것은 `found`에 있다."""
    before = backend.weights_sha256()
    with backend.autograd("train") as model, method(backend, model) as trained:
        found["trained_parameters"] = sum(value.numel() for value in trained.values)
        given = ids.to(next(model.parameters()).device)
        timed_step(model, given, found, cuda, clock)
        check_gradients(model, trained)
    if backend.weights_sha256() != before:
        raise BadStep("the base weights changed")


def measure(context) -> dict:
    import torch

    method, length, dtype = split_config(context.child.config)
    cuda, clock = instruments(context.device)
    found: dict = dict.fromkeys((*READINGS, "step_s", "trained_parameters", "input_sha256"))
    context.so_far = found
    try:
        context.open(dtype)
        ids = _input_for(context.backend, length)
        found["input_sha256"] = hash_obj(ids[0].tolist())
        measure_step(context.backend, METHODS[method], ids, found, cuda, clock)
    except torch.cuda.OutOfMemoryError:
        if cuda is not None:
            read_peak(found, cuda)
        raise
    return found


# --- 계획과 합 -------------------------------------------------------------------------


def split_config(config: str) -> tuple[str, int, str]:
    method, length, dtype = config.split(".")
    return method, int(length), dtype


def configs(stage: str, small: bool) -> tuple[str, ...]:
    lengths = LENGTHS[:1] if small or stage == "quick" else LENGTHS
    dtypes = DTYPES[:1] if stage == "quick" else DTYPES
    return tuple(
        f"{method}.{length}.{dtype}" for method in METHODS for length in lengths for dtype in dtypes
    )


def counts(stage: str, config: str, small: bool) -> dict:
    return {"steps": 1}


def _row(config: str, part: Mapping | None) -> dict:
    method, length, dtype = split_config(config)
    value = part and part["value"]
    total = value and value["total_vram"]
    return {
        "method": method, "length": length, "dtype": dtype,
        "outcome": part and part["outcome"],
        "reason": "돌지 않음" if part is None else reason_text(part["reason"]) or None,
        "value": value,
        "reference_gpu": total and total * 9 // 10,
    }  # fmt: skip


def summarize(results, stage: str) -> dict:
    """메모리의 이름은 모두 byte다."""
    small = results.run["arguments"]["small"]
    return {
        "unit": "byte",
        "reference_12gib": REFERENCE_12GIB,
        "models": {
            label: {
                "rows": [
                    _row(config, results.part(label, f"{stage}.BS-3.{config}"))
                    for config in configs(stage, small)
                ]
            }
            for label in results.labels
        },
    }


NOT_MEASURED = "재지 않음(cuda 아님)"
NOTES = (
    "- 메모리와 기준은 모두 byte다. 12GiB는 12 × 1024 × 1024 × 1024 byte다",
    "- step 하나는 forward + backward 한 번이다. optimizer step은 하지 않는다",
    "- stub은 자리를 채우는 것이다. 실제 기제의 크기가 아니다",
    "- step 시간은 결정성 설정을 켠 채 프로세스의 첫 step을 한 번 잰 값이다",
)


def _memory(row: Mapping, name: str) -> str:
    """메모리 칸 하나."""
    if row["value"] is None:
        return "OOM" if row["outcome"] == "oom" else "값 없음"
    if row["value"]["total_vram"] is None:
        return NOT_MEASURED
    value = row["value"][name]
    return "-" if value is None else f"{value:,}"


def _cells(label: str, row: Mapping, reference: int) -> tuple[str, ...]:
    full = row["outcome"] == "oom"
    value = row["value"] or {}
    seconds, trained = value.get("step_s"), value.get("trained_parameters")
    gpu = row["reference_gpu"]
    return (
        label, METHOD_NAMES[row["method"]], f"{row['length']:,}", row["dtype"],
        "OOM" if full else _memory(row, "max_allocated"),
        f"{reference:,}", _memory(row, "total_vram") if gpu is None else f"{gpu:,}",
        "OOM" if full else _memory(row, "max_reserved"),
        _memory(row, "allocated_before"),
        "OOM" if full else "값 없음" if seconds is None else f"{seconds:.3f}",
        "-" if trained is None else f"{trained:,}",
    )  # fmt: skip


def _note(label: str, row: Mapping) -> str:
    told = f"- {label} {METHOD_NAMES[row['method']]} {row['length']:,} {row['dtype']}: "
    told += f"{row['outcome'] or 'NOT RUN'}, {row['reason']}"
    if row["outcome"] == "oom" and row["value"] is not None:
        told += (
            f". 그때까지의 max_memory_allocated {_memory(row, 'max_allocated')}, "
            f"max_memory_reserved {_memory(row, 'max_reserved')}"
        )
    return told


def render(body: Mapping) -> list[str]:
    rows = [(label, row) for label, found in body["models"].items() for row in found["rows"]]
    lines = table(
        ("모델", "방법", "길이(token)", "dtype", "max_memory_allocated", "0.9 × 12GiB",
         "0.9 × 이 GPU의 VRAM", "max_memory_reserved", "step 앞 memory_allocated",
         "step 시간(초)", "학습 파라미터"),
        (_cells(label, row, body["reference_12gib"]) for label, row in rows),
    )  # fmt: skip
    return [
        *lines, "", *NOTES, *(_note(label, row) for label, row in rows if row["outcome"] != "ok"),
    ]  # fmt: skip

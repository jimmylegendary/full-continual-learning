"""`fcl.model.fast` 시험이 함께 쓰는 것. 모델은 무작위 초기화 소형 모델이다(증거가 아니다)."""

from __future__ import annotations

import functools
import hashlib

import torch

from tests.p1 import tiny_model

PIECE = "[Day 1] Pana hall. Tavo earns a living as a baker. By trade, Kiso is a barber."
OTHER_PIECE = (
    "[Day 2] Pana hall. The cloak that Tavo wears is red. Kiso goes about in a cloak of blue."
)


@functools.lru_cache(maxsize=1)
def tokenizer():
    return tiny_model.build_tokenizer()


def tokens(text: str = PIECE) -> list[int]:
    return tokenizer()(text, add_special_tokens=False).input_ids


def _norm64(norm):
    def forward(hidden):
        variance = hidden.pow(2).mean(-1, keepdim=True)
        return norm.weight * (hidden * torch.rsqrt(variance + norm.variance_epsilon))

    return forward


def model(dtype: torch.dtype = torch.float32, scale: float = 1.0, seed: int = 0):
    """소형 모델. `scale`은 2차원 가중치에 곱한다(쓰기가 손실을 눈에 띄게 움직이게 한다).

    fp64면 RMSNorm도 fp64로 계산하게 바꾼다. transformers의 LlamaRMSNorm은 fp64 모델에서도
    fp32로 계산해, 중앙 차분이 그 반올림에 묻힌다.
    """
    built = tiny_model.build_model(len(tokenizer()), seed).to(dtype)
    with torch.no_grad():
        for parameter in built.parameters():
            if parameter.ndim == 2:
                parameter.mul_(scale)
    if dtype == torch.float64:
        for module in built.modules():
            if type(module).__name__ == "LlamaRMSNorm":
                module.forward = _norm64(module)
    return built


def weights_sha256(built) -> str:
    digest = hashlib.sha256()
    for name, tensor in sorted(built.state_dict().items()):
        digest.update(name.encode())
        digest.update(tensor.contiguous().view(torch.uint8).numpy().tobytes())
    return digest.hexdigest()


def random_b(state, scale: float, a_scale: float = 1.0, seed: int = 0):
    """B가 0이 아닌 상태. A의 gradient가 0이 아니게 된다."""
    generator = torch.Generator().manual_seed(seed)
    return {
        path: (a * a_scale, torch.randn(b.shape, generator=generator, dtype=b.dtype) * scale)
        for path, (a, b) in sorted(state.items())
    }


def clone(state):
    return {path: (a.clone(), b.clone()) for path, (a, b) in state.items()}


def same(left, right) -> bool:
    return set(left) == set(right) and all(
        torch.equal(x, y) for path in left for x, y in zip(left[path], right[path])
    )


def test_the_helper_model_is_the_random_tiny_model():
    built = model()
    assert built.config.hidden_size == 48 and built.config.num_hidden_layers == 2
    assert weights_sha256(built) == weights_sha256(model()) != weights_sha256(model(seed=1))

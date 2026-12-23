"""조각 하나를 가지에 k step 쓴다(README.md 5절 3·4번, criteria.md 3절의 「발산의 정의」).

- 손실: 조각 token의 next-token CE를 모든 위치에 고르게 평균한다.
- step: `(A, B) ← (A, B) − η × clip(g)`. clip은 A의 행마다, B의 열마다 gradient의 norm을
  `clip_norm` 이하로 줄인다. momentum, 검사와 되돌림, 쓰기 배수의 조절은 없다.
- `eta`: 실수 하나, 또는 `attachment.paths`(층 순서) 길이의 1차원 tensor(0차원 tensor는
  모든 층에 같은 값이다).
- 발산: step마다 loss, 기울기, 갱신 뒤의 A·B가 유한한지 보고, 걸리면 거기서 멈춘다.
  예외를 내지 않는다. 마지막 step 뒤의 필수 검사는 step k의 「갱신 뒤」 검사다.

등록 문서가 정하지 않아 여기서 정한 것:

- 발산했을 때 돌려주는 상태. loss나 기울기에서 걸리면 그 갱신 **전의** A·B, 갱신 뒤의
  A·B에서 걸리면 **갱신된** A·B다.
- 마지막 step 뒤의 검사에서 걸리면 발산한 step은 k다.

gradient:

- 기본은 끊긴 새 상태를 준다. 쓰기 안의 gradient는 A·B에만 내고(`torch.autograd.grad`)
  모델의 parameter에는 남기지 않는다.
- `create_graph=True`: 새 상태가 입력 상태(A0)와 `eta`로 미분된다(2차 미분).
- `first_order=True`: 같되 쓰기의 gradient를 상수로 둔다(1차 근사). `create_graph`와 함께
  줘도 1차 근사다.
- 2차 미분은 두 번 미분할 수 있는 attention 구현이 있어야 한다(eager, 또는 SDPA의 math
  backend). eager의 softmax는 fp32다.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field

import torch

from fcl.model.fast.attach import Attachment
from fcl.model.fast.branch import State


@dataclass
class WriteRecord:
    losses: list[float] = field(default_factory=list)  # step마다(갱신 전의 손실)
    # 첫 forward(쓰기 전)에서 token 1 … T−1의 log-prob과 1순위 여부
    token_logprobs: list[float] = field(default_factory=list)
    token_top1: list[bool] = field(default_factory=list)
    clip_ratios: list[float] = field(default_factory=list)  # 갱신마다, 걸린 행·열의 비율
    diverged: bool = False
    diverged_step: int | None = None  # 1부터


def _pack(paths: Sequence[str], flat: Sequence[torch.Tensor]) -> State:
    """[A, B, A, B, …] -> 상태."""
    return {path: (flat[2 * i], flat[2 * i + 1]) for i, path in enumerate(paths)}


def _step_sizes(eta, count: int, device: torch.device) -> list:
    if isinstance(eta, torch.Tensor):
        if eta.ndim == 0:
            return [eta.to(device)] * count
        if eta.shape != (count,):
            raise ValueError(f"eta has one value per layer: {count}")
        return list(eta.to(device).unbind())
    if not (math.isfinite(eta) and eta > 0):
        raise ValueError("eta must be a finite positive number")
    return [float(eta)] * count


def _piece_loss(model: torch.nn.Module, ids: torch.Tensor, dtype: torch.dtype):
    """(손실, token별 log-prob, 1순위 여부)."""
    logits = model(input_ids=ids[None], use_cache=False).logits[0, :-1].to(dtype)
    logprobs = torch.log_softmax(logits, dim=-1)
    picked = logprobs.gather(1, ids[1:, None])[:, 0]
    return -picked.mean(), picked.detach(), logprobs.argmax(dim=-1) == ids[1:]


def _gradients(loss: torch.Tensor, params: list[torch.Tensor], create_graph: bool):
    return torch.autograd.grad(loss, params, create_graph=create_graph)


def _clip(grads: Sequence[torch.Tensor], limit: float) -> tuple[list[torch.Tensor], float]:
    """(clip한 gradient, 걸린 행·열의 비율). norm은 fp64로 낸다(큰 값의 overflow를 막는다)."""
    clipped, hits, total = [], [], 0
    for index, grad in enumerate(grads):
        dim = 1 if index % 2 == 0 else 0  # A는 행마다, B는 열마다
        norm = torch.linalg.vector_norm(grad, dim=dim, keepdim=True, dtype=torch.float64)
        # clamp(min): norm이 0이어도 나눗셈과 그 미분이 NaN이 되지 않는다.
        clipped.append(grad * (limit / norm.clamp(min=limit)).to(grad.dtype))
        hits.append((norm > limit).sum())
        total += norm.numel()
    return clipped, int(torch.stack(hits).sum()) / total


def _update(flat: Sequence[torch.Tensor], grads: Sequence[torch.Tensor], etas: list):
    return [tensor - etas[i // 2] * grad for i, (tensor, grad) in enumerate(zip(flat, grads))]


def _all_finite(tensors: Sequence[torch.Tensor]) -> bool:
    return bool(torch.stack([torch.isfinite(tensor).all() for tensor in tensors]).all())


def write_steps(
    model: torch.nn.Module,
    attachment: Attachment,
    state: State,
    token_ids: Sequence[int],
    k: int,
    eta,
    clip_norm: float = 1.0,
    create_graph: bool = False,
    first_order: bool = False,
) -> tuple[State, WriteRecord]:
    """(새 상태, 기록). `state`와 `attachment`에 끼운 가지는 바꾸지 않는다.

    새 상태는 `attachment`의 장치와 계산 dtype이다. `token_ids`는 조각 본문이다.
    """
    if attachment.model is not model:
        raise ValueError("the branch is attached to another model")
    if type(k) is not int or k < 1:
        raise ValueError("k is 1 or more")
    if not (math.isfinite(clip_norm) and clip_norm > 0):
        raise ValueError("clip_norm must be a finite positive number")
    ids = torch.as_tensor(token_ids, dtype=torch.long, device=attachment.device)
    if ids.ndim != 1 or len(ids) < 2:
        raise ValueError("a piece is a sequence of at least two tokens")
    paths = attachment.paths
    etas = _step_sizes(eta, len(paths), attachment.device)
    keep_graph = create_graph or first_order
    second_order = create_graph and not first_order

    with attachment.using(state):
        start = attachment.state
    flat = [tensor for path in paths for tensor in start[path]]
    if not keep_graph:
        flat = [tensor.detach() for tensor in flat]
    record = WriteRecord()

    with torch.enable_grad():
        for step in range(1, k + 1):
            params = [
                tensor
                if second_order and tensor.requires_grad
                else tensor.detach().requires_grad_(True)
                for tensor in flat
            ]
            with attachment.using(_pack(paths, params)):
                loss, picked, top1 = _piece_loss(model, ids, attachment.dtype)
            if step == 1:
                record.token_logprobs = picked.tolist()
                record.token_top1 = top1.tolist()
            record.losses.append(float(loss.detach()))
            if not math.isfinite(record.losses[-1]):
                break
            grads = _gradients(loss, params, second_order)
            if not _all_finite(grads):
                break
            clipped, ratio = _clip(grads, clip_norm)
            with torch.set_grad_enabled(keep_graph):
                flat = _update(flat, clipped, etas)
            record.clip_ratios.append(ratio)
            if not _all_finite(flat):
                break
        else:
            return _pack(paths, flat), record
    record.diverged, record.diverged_step = True, step
    return _pack(paths, flat), record

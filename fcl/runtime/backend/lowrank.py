"""이름 붙은 low-rank 변화량(`adapter.LowRankDelta`)을 모델에 얹고 바꾸고 떼는 구현.

학습 규칙은 여기에 없다. 모듈(nn.Linear)의 출력에 `scale * B(A x)`를 더하고 기반 가중치에는
합치지 않는다. 같은 모듈에 여러 이름이 얹히면 먼저 얹은 순서로 더한다(`replace`는 자리를
지킨다). 그래서 같은 순서로 얹으면 같은 수가 나온다. `A`와 `B`는 받은 tensor 그대로 쓰므로
`autograd` 블록 안의 쓰기 step이 제자리에서 고치면 다음 호출부터 반영된다.

KV cache는 다루지 않는다. 이 backend는 호출 사이에 cache를 남기지 않는다
(`torch_backend`의 모듈 문서).
"""

from __future__ import annotations

import math

import torch

from fcl.contracts.adapter import LowRankDelta, Module
from fcl.contracts.errors import BAD_REQUEST, ContractError


def _refuse(message: str) -> ContractError:
    return ContractError(BAD_REQUEST, message)


class DeltaStack:
    """모델 하나에 얹힌 변화량 전부. 모듈마다 forward hook 하나가 얹힌 이름을 차례로 더한다."""

    def __init__(self, model: Module):
        self._model = model
        self._deltas: dict[str, tuple[dict, float]] = {}  # 이름 → ({모듈 경로: (A, B)}, scale)
        self._handles: dict[str, torch.utils.hooks.RemovableHandle] = {}

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(self._deltas)

    def attach(self, name: str, delta: LowRankDelta) -> None:
        if not isinstance(name, str) or not name:
            raise _refuse("a delta name is a non-empty string")
        if name in self._deltas:
            raise _refuse(f"delta {name!a} is already attached")
        self._deltas[name] = self._checked(delta)
        self._sync()

    def replace(self, name: str, delta: LowRankDelta) -> None:
        if name not in self._deltas:
            raise _refuse(f"no delta {name!a} is attached")
        self._deltas[name] = self._checked(delta)  # 거부하면 앞의 것이 남는다
        self._sync()

    def detach(self, name: str) -> None:
        if name not in self._deltas:
            raise _refuse(f"no delta {name!a} is attached")
        del self._deltas[name]
        self._sync()

    def _checked(self, delta: LowRankDelta) -> tuple[dict, float]:
        scale = delta.scale
        if not isinstance(scale, (int, float)) or not math.isfinite(scale):
            raise _refuse("the scale of a delta is a finite number")
        modules = dict(self._model.named_modules())
        factors = {}
        for path, (a, b) in delta.factors.items():
            module = modules.get(path)
            if not isinstance(module, torch.nn.Linear):
                raise _refuse(f"{path!a} is not a linear module of the model")
            if not (a.ndim == 2 and b.ndim == 2):
                raise _refuse(f"{path!a}: A is [rank, in] and B is [out, rank]")
            rank = a.shape[0]
            if rank < 1 or (a.shape[1], b.shape[0], b.shape[1]) != (
                module.in_features,
                module.out_features,
                rank,
            ):
                raise _refuse(
                    f"{path!a}: the module maps {module.in_features} to {module.out_features}; "
                    "A is [rank, in] and B is [out, rank]"
                )
            if not (a.is_floating_point() and a.dtype == b.dtype):
                raise _refuse(f"{path!a}: A and B have one floating point dtype")
            if a.device != module.weight.device or b.device != module.weight.device:
                raise _refuse(f"{path!a}: A and B are on the device of the model")
            factors[path] = (a, b)
        return factors, float(scale)

    def _sync(self) -> None:
        """hook이 있는 모듈을 변화량이 있는 모듈과 맞춘다."""
        wanted = {path for factors, _ in self._deltas.values() for path in factors}
        for path in [path for path in self._handles if path not in wanted]:
            self._handles.pop(path).remove()
        for path in wanted - self._handles.keys():
            module = self._model.get_submodule(path)
            self._handles[path] = module.register_forward_hook(self._hook(path))

    def _hook(self, path: str):
        def add_deltas(module, inputs, output):
            x = inputs[0]
            for factors, scale in self._deltas.values():
                if path in factors:
                    a, b = factors[path]
                    term = (x.to(a.dtype) @ a.T) @ b.T
                    output = output + (scale * term).to(output.dtype)
            return output

        return add_deltas

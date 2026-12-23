"""가지를 모델에 붙인다. 붙인 자리의 출력은 `W z + B A z`다(README.md 5절 1·2번).

- 기반의 모듈과 가중치를 바꾸지 않고 forward hook으로 `B A z`를 더한다. 그래서
  `named_modules()`의 이름과 `state_dict`는 그대로이고, 떼면 원래 모델이다.
- 계산 dtype(`Attachment.dtype`): 기반이 fp64면 fp64, 그 밖(fp32, bf16, fp16)은 fp32.
  `B A z`는 기반 출력의 dtype으로 바꿔 더한다.
- 「빈 가지」는 A = A0(붙일 때의 `init_seed`), B = 0이다. 계산을 건너뛰지 않는다.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator, Sequence

import torch
from torch.nn import functional

from fcl.model.fast.branch import BranchSpec, State, down_projections, init_branch

_MARK = "_fcl_fast_attached"


class Attachment:
    """붙인 가지를 다루는 객체. `attach`로 만든다."""

    def __init__(self, model: torch.nn.Module, spec: BranchSpec, init_seed: int) -> None:
        self.model = model
        self.spec = spec
        self.init_seed = init_seed
        self.matrices = down_projections(model)
        modules = dict(model.named_modules())
        targets = [modules[matrix.path] for matrix in self.matrices]
        if any(getattr(module, _MARK, False) for module in targets):
            raise ValueError("a branch is already attached to this model")
        weight = targets[0].weight
        self.device = weight.device
        self.dtype = torch.float64 if weight.dtype == torch.float64 else torch.float32
        self._bypass = False
        self.reset()
        self._targets = targets
        self._handles = []
        for matrix, module in zip(self.matrices, targets):
            setattr(module, _MARK, True)
            self._handles.append(module.register_forward_hook(self._hook(matrix.path)))

    def _hook(self, path: str):
        def add_branch(module, args, output):
            if self._bypass:
                return None
            a, b = self._state[path]
            delta = functional.linear(functional.linear(args[0].to(a.dtype), a), b)
            return output + delta.to(output.dtype)

        return add_branch

    @property
    def paths(self) -> tuple[str, ...]:
        """모듈 경로, 층 순서. 층별 step 크기의 tensor가 이 순서다."""
        return tuple(matrix.path for matrix in self.matrices)

    @property
    def attached(self) -> bool:
        return bool(self._handles)

    @property
    def state(self) -> State:
        return dict(self._state)

    def use(self, state: State) -> None:
        """가지를 바꿔 끼운다. 장치와 계산 dtype으로 옮긴다(gradient의 연결은 남는다)."""
        if set(state) != set(self.paths):
            raise ValueError("the state does not name the matrices of this model")
        rank = self.spec.rank
        for matrix in self.matrices:
            a, b = state[matrix.path]
            if a.shape != (rank, matrix.in_dim) or b.shape != (matrix.out_dim, rank):
                raise ValueError(f"wrong A or B shape for {matrix.path}")
        self._state = {
            path: (a.to(self.device, self.dtype), b.to(self.device, self.dtype))
            for path, (a, b) in state.items()
        }

    def reset(self) -> None:
        """빈 가지로 둔다."""
        self.use(init_branch(self.spec, self.matrices, self.init_seed))

    @contextlib.contextmanager
    def using(self, state: State) -> Iterator[Attachment]:
        """블록 안에서만 `state`를 끼운다."""
        previous = self._state
        self.use(state)
        try:
            yield self
        finally:
            self._state = previous

    @contextlib.contextmanager
    def bypassed(self) -> Iterator[None]:
        """블록 안에서는 붙이지 않은 모델처럼 돈다."""
        previous, self._bypass = self._bypass, True
        try:
            yield
        finally:
            self._bypass = previous

    def detach(self) -> None:
        """원래 모듈로 되돌린다. 두 번 불러도 된다."""
        if not self._handles:
            return
        for handle in self._handles:
            handle.remove()
        for module in self._targets:
            delattr(module, _MARK)
        self._handles = []

    def __enter__(self) -> Attachment:
        return self

    def __exit__(self, *exc) -> None:
        self.detach()


def attach(
    model: torch.nn.Module, spec: BranchSpec = BranchSpec(), *, init_seed: int = 0
) -> Attachment:
    """`model`에 빈 가지를 붙인다."""
    return Attachment(model, spec, init_seed)


@torch.no_grad()
def full_logits(model: torch.nn.Module, token_ids: Sequence[int]) -> torch.Tensor:
    """token 전부의 logit."""
    device = next(model.parameters()).device
    ids = torch.as_tensor(token_ids, dtype=torch.long, device=device)[None]
    return model(input_ids=ids, use_cache=False).logits


def bit_differences(left: torch.Tensor, right: torch.Tensor) -> int:
    """bit가 다른 원소의 수. 값이 아니라 bytes로 견준다(NaN, ±0)."""
    if left.shape != right.shape or left.dtype != right.dtype:
        raise ValueError("the two tensors differ in shape or dtype")
    integer = {2: torch.int16, 4: torch.int32, 8: torch.int64}[left.element_size()]
    return int((left.contiguous().view(integer) != right.contiguous().view(integer)).sum())


def function_preservation(
    model: torch.nn.Module, attachment: Attachment, token_ids: Sequence[int]
) -> tuple[bool, int]:
    """지금 끼운 가지를 붙인 logit과 붙이지 않은 logit을 견준다. (같은가, 다른 원소의 수).

    함수 보존 점검은 빈 가지(`attachment.reset()`)에서 부른다.
    """
    if attachment.model is not model or not attachment.attached:
        raise ValueError("the branch is not attached to this model")
    attached = full_logits(model, token_ids)
    with attachment.bypassed():
        plain = full_logits(model, token_ids)
    different = bit_differences(attached, plain)
    return different == 0, different

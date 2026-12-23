"""가지의 명세와 상태(README.md 4.2·5절, toy_world_spec.md 8·9.4절).

- 상태(`State`)는 `{모듈 경로: (A, B)}` 사전이다. A는 rank × 입력 차원, B는 출력 차원 ×
  rank이고 더하는 가중치는 `B @ A`다. 모듈 경로는 `model.named_modules()`의 이름이다.
- A0: numpy `Generator(PCG64(init_seed))` 하나에서 모듈 경로의 code point 순으로 행렬마다
  `normal(0, 1/√입력차원, size=(rank, 입력차원))`을 float64로 뽑아 fp32로 바꾼다. B는 0이다.
- 내용 hash: 모듈 경로의 code point 순으로, 행렬마다 A 다음 B를 fp32 little-endian 행 우선
  bytes로 이어 붙인 것의 sha256. A0의 sha256은 같은 방법으로 A만 붙인다.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import NamedTuple

import numpy
import torch

State = dict[str, tuple[torch.Tensor, torch.Tensor]]

SITE_DOWN_ALL = "down-all"
RANK = 8
UNTRAINED = "untrained"


@dataclass(frozen=True)
class BranchSpec:
    """자리, rank, 쓰기 방식. 지금 도는 것은 전 층 down-projection, rank 8, 학습 없는 쓰기뿐이다."""

    site: str = SITE_DOWN_ALL
    rank: int = RANK
    write_method: str = UNTRAINED

    def __post_init__(self) -> None:
        if (self.site, self.rank) != (SITE_DOWN_ALL, RANK):
            raise NotImplementedError(
                f"뒤 라운드: 자리 {self.site!r}, rank {self.rank!r} "
                f"(지금은 {SITE_DOWN_ALL!r}, rank {RANK}뿐이다)"
            )
        if self.write_method != UNTRAINED:
            raise NotImplementedError(f"뒤 라운드: {self.write_method!r}(OL-1의 학습)")

    @property
    def label(self) -> str:
        return f"{self.site}-r{self.rank}"


class Matrix(NamedTuple):
    """쓰는 행렬 하나."""

    path: str
    in_dim: int
    out_dim: int


def down_projections(model: torch.nn.Module) -> tuple[Matrix, ...]:
    """전 층의 FFN down-projection을 층 순서(`named_modules()`의 순서)로 낸다."""
    found = tuple(
        Matrix(name, module.in_features, module.out_features)
        for name, module in model.named_modules()
        if name.endswith(".mlp.down_proj") and isinstance(module, torch.nn.Linear)
    )
    layers = model.config.num_hidden_layers
    if len(found) != layers:
        raise ValueError(f"found {len(found)} down-projections for {layers} layers")
    return found


def parameter_count(matrices: Sequence[Matrix], rank: int) -> int:
    return sum(rank * (matrix.in_dim + matrix.out_dim) for matrix in matrices)


def init_branch(
    spec: BranchSpec,
    matrices: Sequence[Matrix],
    init_seed: int,
    *,
    device: torch.device | str | None = None,
    dtype: torch.dtype = torch.float32,
) -> State:
    """빈 가지(A = A0, B = 0)."""
    rng = numpy.random.Generator(numpy.random.PCG64(init_seed))
    state: State = {}
    for matrix in sorted(matrices, key=lambda matrix: matrix.path):
        a0 = rng.normal(0.0, matrix.in_dim**-0.5, size=(spec.rank, matrix.in_dim))
        state[matrix.path] = (
            torch.from_numpy(a0.astype(numpy.float32)).to(device=device, dtype=dtype),
            torch.zeros((matrix.out_dim, spec.rank), device=device, dtype=dtype),
        )
    return state


def _sha256(tensors: Iterable[torch.Tensor]) -> str:
    digest = hashlib.sha256()
    for tensor in tensors:
        array = tensor.detach().to("cpu", torch.float32).contiguous().numpy()
        digest.update(array.astype("<f4", copy=False).tobytes())
    return digest.hexdigest()


def tensor_sha256(state: State) -> str:
    """텐서 내용의 sha256."""
    return _sha256(tensor for path in sorted(state) for tensor in state[path])


def a0_sha256(state: State) -> str:
    """A0의 sha256. `state`는 쓰기 전의 상태다(A만 읽는다)."""
    return _sha256(state[path][0] for path in sorted(state))

"""HOPE 재구성의 빠른 가지 하나에 쓴다. 증강 없이 쓰는 가정은 docs/21-p1-melete-mvp.md 4.8절을 따른다."""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

import torch
from safetensors import SafetensorError
from safetensors.torch import save_file

from fcl.contracts.adapter import Backend, Meter, SourcePiece
from fcl.contracts.canon import json_bytes, parse_json
from fcl.contracts.errors import INTERNAL, ContractError, FormatError
from fcl.contracts.ledger import estimate_autograd_tflop
from fcl.contracts.vocab import SHA256_PATTERN
from fcl.model.fast.attach import attach
from fcl.model.fast.branch import RANK, State
from fcl.model.fast.store import TENSOR_NAME, load_tensors
from fcl.model.fast.write import write_steps
from fcl.runtime.backend.arch import model_shape

A0_RULE = "normal-std-inv-sqrt-in"
NO_AUGMENT = "none"
STATE_FILE = "fast_state.json"
STATE_VERSION = "fcl.model.fast-state/v0"


@dataclass(frozen=True)
class WriteRule:
    """빠른 가지의 초기화와 조각마다 쓰는 설정."""

    a0_seed: int
    eta: float
    k_w: int
    write_clip: float
    a0_rule: str
    augment_stage: str

    def __post_init__(self) -> None:
        if self.a0_rule != A0_RULE:
            raise FormatError(f"a0_rule must be {A0_RULE}")
        if self.augment_stage != NO_AUGMENT:
            raise FormatError(f"augment_stage must be {NO_AUGMENT}")
        if type(self.a0_seed) is not int or self.a0_seed < 0:
            raise FormatError("a0_seed must be a non-negative integer")
        if type(self.k_w) is not int or not 1 <= self.k_w <= 5:
            raise FormatError("k_w must be an integer from 1 to 5")
        for name in ("eta", "write_clip"):
            value = getattr(self, name)
            try:
                valid = type(value) in (int, float) and value > 0 and math.isfinite(value)
            except OverflowError:
                valid = False
            if not valid:
                raise FormatError(f"{name} must be a finite positive number")


# 임시 값이다. 확인 실험이 정하기 앞의 것이고 근거가 아니다.
PROVISIONAL = WriteRule(
    a0_seed=0,        # experiments/p1/spk1/README.md의 첫 판정 세계
    eta=1.0,         # experiments/p1/spk1/criteria.md 4절의 첫 격자 가운데
    k_w=3,           # docs/21-p1-melete-mvp.md 4.2절의 출발값
    write_clip=1.0,  # experiments/p1/spk1/README.md 5절의 norm clip 출발값
    a0_rule=A0_RULE,  # experiments/p1/spk1/README.md 5절의 A0 초기화
    augment_stage=NO_AUGMENT,  # docs/21-p1-melete-mvp.md 4.8절의 증강 없는 시작
)


@dataclass(frozen=True)
class FastState:
    """빠른 가지의 텐서, root 순서와 누적 셈."""

    branch: State | None = None
    live: tuple[str, ...] = ()
    received: tuple[str, ...] = ()
    updates: int = 0
    read: int = 0
    fed: bool = False
    seq: int = 0

    @property
    def bytes(self) -> int:
        if self.branch is None:
            return 0
        return sum(
            tensor.numel() * tensor.element_size()
            for pair in self.branch.values()
            for tensor in pair
        )

    def digest_part(self) -> dict:
        """상태 digest에 넣는 모듈 이름과 A·B의 모양, dtype, bytes."""
        if self.branch is None:
            return {}
        return {
            name: [
                {
                    "shape": tuple(tensor.shape),
                    "dtype": str(tensor.dtype),
                    "bytes": tensor.detach().cpu().contiguous().reshape(-1).view(torch.uint8)
                    .numpy().tobytes(),
                }
                for tensor in pair
            ]
            for name, pair in self.branch.items()
        }

    def save(self, folder: str | Path) -> None:
        """텐서와 셈을 분리해 일정한 파일 형식으로 쓴다."""
        folder = Path(folder)
        metadata = json_bytes({
            "version": STATE_VERSION,
            "live": self.live,
            "received": self.received,
            "updates": self.updates,
            "read": self.read,
            "fed": self.fed,
            "seq": self.seq,
        })
        folder.mkdir(parents=True, exist_ok=True)
        tensor_file = folder / TENSOR_NAME
        if self.branch is None:
            tensor_file.unlink(missing_ok=True)
        else:
            tensors = {
                f"{name}.{side}": tensor.detach().cpu().contiguous()
                for name, pair in self.branch.items()
                for side, tensor in zip("AB", pair, strict=True)
            }
            try:
                save_file(tensors, tensor_file)
            except (SafetensorError, ValueError) as error:
                raise FormatError(f"{TENSOR_NAME}: {type(error).__name__}") from None
        (folder / STATE_FILE).write_bytes(metadata + b"\n")

    @classmethod
    def load(cls, folder: str | Path, device: str | torch.device) -> FastState:
        """모델 없이 파일의 꼴을 검사한다.

        모델과 층 이름·수가 맞는지는 여기서 볼 수 없다. runtime이 파일 bytes와 복원한 digest를 대조한다.
        """
        folder = Path(folder)
        try:
            record = parse_json((folder / STATE_FILE).read_bytes())
        except FormatError as error:
            raise FormatError(f"{STATE_FILE}: {error.message}") from None
        except OSError as error:
            raise FormatError(f"{STATE_FILE}: {type(error).__name__}") from None
        fields = {"version", "live", "received", "updates", "read", "fed", "seq"}
        if not isinstance(record, dict) or record.keys() != fields:
            raise FormatError(f"{STATE_FILE}: missing or unexpected fields")
        if record.pop("version") != STATE_VERSION:
            raise FormatError(f"{STATE_FILE}: unknown version")
        for name in ("live", "received"):
            roots = record[name]
            if not isinstance(roots, list) or not all(
                isinstance(root, str) and re.fullmatch(SHA256_PATTERN, root) for root in roots
            ):
                raise FormatError(f"{STATE_FILE}: {name} must be an array of lowercase SHA-256 root IDs")
            if len(set(roots)) != len(roots):
                raise FormatError(f"{STATE_FILE}: {name} has duplicate root IDs")
            record[name] = tuple(roots)
        if not set(record["live"]).issubset(record["received"]):
            raise FormatError(f"{STATE_FILE}: live root IDs must be present in received")
        for name in ("updates", "read", "seq"):
            if type(record[name]) is not int or record[name] < 0:
                raise FormatError(f"{STATE_FILE}: {name} must be a non-negative integer")
        if type(record["fed"]) is not bool:
            raise FormatError(f"{STATE_FILE}: fed must be a boolean")

        has_tensors = (folder / TENSOR_NAME).exists()
        if has_tensors != bool(record["live"]):
            raise FormatError(f"{TENSOR_NAME}: required exactly when live is nonempty")
        branch = _load_branch(folder, device) if has_tensors else None
        return cls(branch=branch, **record)


def _load_branch(folder: Path, device: str | torch.device) -> State:
    try:
        branch = load_tensors(folder)
    except (OSError, SafetensorError, ValueError) as error:
        raise FormatError(f"{TENSOR_NAME}: {type(error).__name__}") from None
    if not branch:
        raise FormatError(f"{TENSOR_NAME}: expected at least one tensor pair")
    for name, (a, b) in branch.items():
        if not name or a.ndim != 2 or b.ndim != 2 or not a.shape[1] or not b.shape[0]:
            raise FormatError(f"{TENSOR_NAME}: expected named, nonempty A and B matrices")
        if a.shape[0] != RANK or b.shape[1] != RANK:
            raise FormatError(f"{TENSOR_NAME}: A and B must have rank {RANK}")
        if a.dtype != torch.float32 or b.dtype != torch.float32:
            raise FormatError(f"{TENSOR_NAME}: A and B must be float32")
        if not (torch.isfinite(a).all() and torch.isfinite(b).all()):
            raise FormatError(f"{TENSOR_NAME}: A and B must be finite")
    return {name: (a.to(device), b.to(device)) for name, (a, b) in branch.items()}


def write_piece(
    backend: Backend, meter: Meter, rule: WriteRule, state: FastState, piece: SourcePiece
) -> tuple[FastState, float]:
    """한 조각을 계량되는 쓰기 블록에서 갱신한다."""
    ids = backend.encode(piece.text, template=False)
    count = len(ids)
    served_w = backend.spec.served_w
    if not 2 <= count <= served_w:
        raise FormatError(f"a piece must have between 2 and {served_w} tokens")
    with backend.autograd("train") as model:
        with attach(model, init_seed=rule.a0_seed) as attachment:
            start = attachment.state if state.branch is None else state.branch
            branch, record = write_steps(
                model, attachment, start, ids, rule.k_w, rule.eta, clip_norm=float(rule.write_clip)
            )
        shape = model_shape(model)

    updates = len(record.clip_ratios)
    if updates:
        meter.write_step("train", steps=updates)
    if record.diverged:
        raise ContractError(INTERNAL, f"the write of a piece diverged at step {record.diverged_step}")

    tokens = updates * count
    tflop = estimate_autograd_tflop(
        shape, tokens_in=tokens, n_forward=updates, grad_tokens_in=tokens,
        grad_n_forward=updates, n_backward=updates,
    )
    root = piece.root_id
    received = state.received if root in state.received else (*state.received, root)
    return replace(
        state, branch=branch, live=(*state.live, root), received=received,
        updates=state.updates + updates, read=count, fed=False,
    ), tflop


def rebuild(
    backend: Backend, meter: Meter, rule: WriteRule, state: FastState,
    pieces: Sequence[SourcePiece],
) -> tuple[FastState, float]:
    """빈 가지에서 남은 조각을 순서대로 쓴다. 조각마다 k_w step이 든다."""
    state = replace(state, branch=None, live=(), fed=False)
    costs = []
    for piece in pieces:
        state, cost = write_piece(backend, meter, rule, state, piece)
        costs.append(cost)
    return state, math.fsum(costs)

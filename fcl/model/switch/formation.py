"""Collect related observations and train isolated branches for publication."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import torch
from torch.nn import functional

from fcl.contracts import canon
from fcl.contracts.adapter import LowRankDelta
from fcl.contracts.errors import INTERNAL, ContractError, FormatError
from fcl.contracts.matching import normalize
from fcl.model.fast.attach import attach
from fcl.model.fast.branch import State
from fcl.model.fast.write import _all_finite, _clip, _gradients, _pack, _update
from fcl.model.store import SchemaItem, SchemaLineage, SchemaStats, count_names
from fcl.model.switch.signals import _check_empty_fast_slot, _input_ids, _model_layout, support_from_sums

if TYPE_CHECKING:
    from fcl.contracts.adapter import Meter
    from fcl.model.switch.signals import BaselineSignals, PiecePart
    from fcl.runtime.backend.torch_backend import TorchBackend


@dataclass(frozen=True, eq=False)
class FormationMember:
    key: torch.Tensor
    text: str
    root_id: str
    part: int
    token_ids: tuple[int, ...]
    ffn_abs_sums: Mapping[str, torch.Tensor]
    ffn_token_count: int
    is_answer: bool

    @classmethod
    def from_signals(
        cls, part: PiecePart, signals: BaselineSignals, *, is_answer: bool = False,
    ) -> FormationMember:
        return cls(
            signals.key, part.text, part.root_id, part.part, signals.token_ids,
            signals.ffn_abs_sums, signals.ffn_token_count, is_answer,
        )


@dataclass(frozen=True)
class FormationBuffer:
    buffer_id: str
    route_id: str
    members: tuple[FormationMember, ...] = ()
    observed_count: int = 0

    def append(self, member: FormationMember) -> FormationBuffer:
        return replace(
            self, members=(*self.members, member),
            observed_count=self.observed_count + (not member.is_answer),
        )

    def mean_direction(self) -> torch.Tensor | None:
        mean = torch.stack([member.key.double() for member in self.members]).mean(dim=0)
        norm = torch.linalg.vector_norm(mean).item()
        return mean / norm if math.isfinite(norm) and norm > 1e-12 else None

    def name_counts(self) -> tuple[tuple[str, int], ...]:
        counts: Counter[str] = Counter()
        for member in self.members:
            counts.update(dict(count_names(member.text)))
        return tuple(sorted(counts.items()))

    def source_roots(self, revoked: frozenset[str]) -> tuple[str, ...]:
        return tuple(sorted({member.root_id for member in self.members} - revoked))

    def make_item(
        self, item_id: str, key: torch.Tensor, branch: State, surprises: Sequence[float], *, step: int,
        source_root_ids: tuple[str, ...],
    ) -> SchemaItem:
        sums = {
            path: sum(member.ffn_abs_sums[path].double() for member in self.members)
            for path in self.members[0].ffn_abs_sums
        }
        count = sum(member.ffn_token_count for member in self.members)
        stats = SchemaStats()
        for value in surprises:
            stats = stats.welford_update(value, step=step)
        return SchemaItem(
            item_id=item_id, version=1, layer="resident", key=key.float(),
            active_support=support_from_sums(sums, count), name_counts=self.name_counts(),
            lineage=SchemaLineage(
                origin="script_reply" if any(member.is_answer for member in self.members) else "formation",
                source_root_ids=source_root_ids,
            ),
            stats=stats, branch=branch,
        )


def best_buffer(
    buffers: Sequence[FormationBuffer], key: torch.Tensor, tau_f: float,
) -> FormationBuffer | None:
    key = functional.normalize(key.double(), dim=0)
    best, best_fit = None, -math.inf
    for buffer in buffers:
        direction = buffer.mean_direction()
        if direction is not None:
            fit = max(-1.0, min(1.0, torch.dot(key, direction).item()))
            if fit >= tau_f and fit > best_fit:
                best, best_fit = buffer, fit
    return best


def normalized_names(names: Sequence[tuple[str, int]]) -> frozenset[str]:
    return frozenset(value for name, _ in names if (value := normalize(name)))


@dataclass(frozen=True)
class AcceptanceProbe:
    prefix: str
    continuation: str
    n_tokens: int


def prepare_probes(
    backend: TorchBackend, pairs: tuple[tuple[str, str], ...], digest: str,
) -> tuple[AcceptanceProbe, ...]:
    if type(pairs) is not tuple or len(pairs) != 4 or any(
        type(pair) is not tuple or len(pair) != 2
        or any(type(text) is not str or not text.strip() for text in pair)
        for pair in pairs
    ):
        raise FormatError("acceptance requires four fixed prefix and continuation pairs")
    if canon.hash_obj([list(pair) for pair in pairs]) != digest:
        raise FormatError("acceptance probe hash does not match the configured pairs")
    probes = []
    for prefix, continuation in pairs:
        prefix_ids = backend.encode(prefix, template=True)
        continuation_ids = backend.encode(continuation, template=False)
        if not prefix_ids or not continuation_ids:
            raise FormatError("acceptance probe prefix and continuation need tokens")
        if len(prefix_ids) + len(continuation_ids) > backend.spec.served_w:
            raise FormatError("an acceptance probe exceeds the served context")
        probes.append(AcceptanceProbe(prefix, continuation, len(continuation_ids)))
    return tuple(probes)


def probe_nll(backend: TorchBackend, probes: Sequence[AcceptanceProbe]) -> float:
    sums = []
    for probe in probes:
        try:
            (score,) = backend.loglik(probe.prefix, (probe.continuation,))
        except ContractError as error:
            if error.code != INTERNAL or error.message != "the model produced a score that is not finite":
                raise
            sums.append(math.nan)
        else:
            if score.n_tokens != probe.n_tokens:
                raise FormatError("acceptance score token count differs from preflight")
            sums.append(score.ll_sum)
    if not all(math.isfinite(value) for value in sums):
        return math.nan
    try:
        return -math.fsum(sums) / sum(probe.n_tokens for probe in probes)
    except OverflowError:
        return math.nan


@contextmanager
def attach_working_branch(backend: TorchBackend, state: State):
    """Install the isolated work copy for evaluation and always release its slot."""
    _, matrices = _model_layout(backend._model)
    _check_empty_fast_slot(backend, matrices)
    if state.keys() != {matrix.path for matrix in matrices}:
        raise FormatError("a working branch must cover all down-projections")
    factors = {
        path: tuple(t.detach().to(device=backend.spec.device, copy=True) for t in pair)
        for path, pair in state.items()
    }
    backend.attach_delta("fast", LowRankDelta(factors=factors))
    try:
        yield
    finally:
        backend.detach_delta("fast")


@dataclass(frozen=True)
class TrainingResult:
    branch: State
    steps: int
    diverged: bool


def train_branch(
    backend: TorchBackend, meter: Meter, state: State, batches: Sequence[tuple[int, ...]], *,
    steps: int, eta: float, init_seed: int,
) -> TrainingResult:
    """Apply one clipped update per joint next-token objective and meter it in place."""
    _, matrices = _model_layout(backend._model)
    _check_empty_fast_slot(backend, matrices)
    inputs = tuple(_input_ids(backend, ids) for ids in batches)
    token_count = sum(ids.shape[1] - 1 for ids in inputs)
    completed = 0
    with backend.autograd("train") as model, attach(model, init_seed=init_seed) as slot:
        slot.use(state)
        installed = slot.state
        flat = [tensor.detach() for path in slot.paths for tensor in installed[path]]
        rates = [eta] * len(slot.paths)
        for _ in range(steps):
            params = [tensor.detach().requires_grad_(True) for tensor in flat]
            with slot.using(_pack(slot.paths, params)):
                losses = []
                for ids in inputs:
                    logits = model(input_ids=ids, use_cache=False).logits[0, :-1].float()
                    losses.append(functional.cross_entropy(logits, ids[0, 1:], reduction="sum"))
                loss = torch.stack(losses).sum() / token_count
            if not torch.isfinite(loss):
                break
            gradients = _gradients(loss, params, False)
            if not _all_finite(gradients):
                break
            clipped, _ = _clip(gradients, 1.0)
            with torch.no_grad():
                flat = _update(flat, clipped, rates)
            completed += 1
            meter.write_step("train", steps=1)
            if not _all_finite(flat):
                break
        else:
            return TrainingResult(_pack(slot.paths, flat), completed, False)
    return TrainingResult(_pack(slot.paths, flat), completed, True)

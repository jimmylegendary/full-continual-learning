"""Shared deterministic CPU backend and read-only access to its ledgers."""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from types import MappingProxyType

import pytest
import torch

from fcl.contracts.adapter import BackendSpec
from fcl.contracts.clock import SegmentClock
from fcl.contracts.meter import MeterContext, MeterRecorder
from fcl.model.store import SchemaStore, StorePolicy
from fcl.model.switch.signals import SignatureConfig
from fcl.runtime.backend.loader import open_backend
from fcl.runtime.backend.torch_backend import TorchBackend
from tests.p0.tiny_model import build_tiny_model, build_tiny_tokenizer

MODEL_ID = "switch-tiny"
MODEL_SEED = 17
SERVED_W = 256
CORPUS = (
    "Mina left a blue lamp on the shelf.",
    "Ivo moved the crate into the hall.",
    "Ada counted four white shells by the pier.",
    "Oren placed a note under the gate.",
    "The keeper found a small bell by the door.",
    "Who moved the crate into the hall?",
)


def _snapshot(rows) -> tuple[Mapping, ...]:
    return tuple(MappingProxyType(deepcopy(row)) for row in rows)


@dataclass
class SwitchRuntime:
    backend: TorchBackend
    store: SchemaStore
    meter: MeterRecorder
    clock: SegmentClock
    _metrics: list[dict]
    _raw: list[dict]

    @property
    def rows(self) -> tuple[Mapping, ...]:
        return _snapshot(self._metrics)

    @property
    def raw(self) -> tuple[Mapping, ...]:
        return _snapshot(self._raw)

    def observe_calls(self, start: int, stop: int) -> tuple[Mapping, ...]:
        return _snapshot(
            row for row in self._metrics
            if row["row_type"] == "call" and start <= row["call_index"] < stop
        )


@pytest.fixture(scope="session")
def switch_model_dir(tmp_path_factory):
    root = tmp_path_factory.mktemp("switch-model")
    prior_threads = torch.get_num_threads()
    torch.set_num_threads(1)
    try:
        tokenizer = build_tiny_tokenizer(CORPUS, root / "tokenizer", vocab_size=512)
        model_dir = build_tiny_model(tokenizer, root / "model", seed=MODEL_SEED)
    finally:
        torch.set_num_threads(prior_threads)
    return model_dir


@pytest.fixture
def switch_runtime(switch_model_dir, tmp_path):
    prior_threads = torch.get_num_threads()
    torch.set_num_threads(1)
    try:
        metrics, raw = [], []
        clock = SegmentClock("switch-test")
        clock.open("feed", "in")
        context = MeterContext(
            origin="observed", model_requested=MODEL_ID, model_responded=MODEL_ID, context_limit=SERVED_W,
        )
        meter = MeterRecorder(clock, metrics.append, context)
        backend = open_backend(
            BackendSpec(MODEL_ID, None, "cpu", "float32", SERVED_W),
            meter, model_dir=switch_model_dir, raw_sink=raw.append,
        )
        store = SchemaStore(tmp_path / "archive", StorePolicy(k_res=10, archive_after_idle=20))
        yield SwitchRuntime(backend, store, meter, clock, metrics, raw)
    finally:
        torch.set_num_threads(prior_threads)


@pytest.fixture
def switch_signature(switch_runtime):
    backend = switch_runtime.backend
    return SignatureConfig.from_backend(
        backend,
        ref_mean=torch.zeros(backend.shape.hidden, dtype=torch.float32),
        allow_zero_ref=True,
        thresholds_version="fixture-v1",
    )

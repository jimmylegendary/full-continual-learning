"""Bind schema keys to their extraction settings and collect input signals."""

from __future__ import annotations

import math
import re
import struct
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field, fields
from itertools import chain
from numbers import Real
from typing import TYPE_CHECKING

import torch

from fcl.contracts import canon
from fcl.contracts.adapter import Backend, SourcePiece
from fcl.contracts.errors import FormatError
from fcl.contracts.vocab import SHA256_PATTERN
from fcl.model.fast.attach import _MARK
from fcl.model.fast.branch import Matrix, down_projections
from fcl.model.store.extract import ActiveSupport

if TYPE_CHECKING:
    from fcl.model.store import SchemaStore
    from fcl.runtime.backend.torch_backend import TorchBackend

SIGNATURE_VERSION = "fcl.switch-sig/v1"
_PARAGRAPH_BREAK = re.compile(r"\r?\n(?:[^\S\r\n]*\r?\n)+")
_SENTENCE_BREAK = re.compile(r"""[.!?。！？]["”’')\]]*(\s+)""")


def _reference_values(value: torch.Tensor | Sequence[float]) -> tuple[float, ...]:
    if isinstance(value, torch.Tensor):
        if (
            value.dtype != torch.float32 or value.layout != torch.strided
            or value.device.type == "meta" or value.is_nested
            or torch.nn.parameter.is_lazy(value) or value.ndim != 1
        ):
            raise FormatError("ref_mean must be a one-dimensional float32 vector")
        reference = value.detach().cpu()
    else:
        if (
            not isinstance(value, Sequence) or not value
            or any(not isinstance(component, Real) or isinstance(component, bool) for component in value)
        ):
            raise FormatError("ref_mean must be a one-dimensional float32 vector")
        try:
            reference = torch.tensor(value, dtype=torch.float32, device="cpu")
        except (TypeError, ValueError, RuntimeError, OverflowError) as error:
            raise FormatError("ref_mean must be representable in float32") from error
    if not reference.numel() or not torch.isfinite(reference).all():
        raise FormatError("ref_mean must be a nonempty finite float32 vector")
    return tuple(reference.tolist())


def _model_identity(backend: TorchBackend) -> dict[str, str]:
    record = backend.model_record
    try:
        return {
            "model_id": record["id"],
            "model_revision": record["revision"],
            "model_files_sha256": canon.hash_obj(record["files"]),
            "tokenizer_sha256": record["tokenizer_sha256"],
            "chat_template_sha256": record["chat_template_sha256"],
        }
    except KeyError as error:
        raise FormatError("the backend model record is missing signature provenance") from error


@dataclass(frozen=True, kw_only=True)
class SignatureConfig:
    num_layers: int
    layer_index: int
    ref_mean: torch.Tensor | Sequence[float]
    allow_zero_ref: bool
    model_id: str
    model_revision: str
    model_files_sha256: str
    tokenizer_sha256: str
    chat_template_sha256: str
    thresholds_version: str
    signature_version: str = SIGNATURE_VERSION
    pooling: str = "mean_pre_norm"
    template: bool = True
    norm_rule: str = "center_l2"
    ffn_top_k: int = 64
    ref_mean_length: int = field(init=False)
    ref_mean_sha256: str = field(init=False)

    def __post_init__(self) -> None:
        if (
            type(self.num_layers) is not int or self.num_layers < 1
            or type(self.layer_index) is not int or self.layer_index != self.num_layers - 1
        ):
            raise FormatError("the signature layer must be the last nonnegative model layer")
        if (
            self.signature_version != SIGNATURE_VERSION or self.pooling != "mean_pre_norm"
            or self.template is not True or self.norm_rule != "center_l2"
            or type(self.ffn_top_k) is not int or self.ffn_top_k != 64
        ):
            raise FormatError("unsupported signature settings")
        for name in ("model_id", "model_revision", "thresholds_version"):
            if type(value := getattr(self, name)) is not str or not value.strip():
                raise FormatError(f"{name} must be a nonempty string")
        for name in ("model_files_sha256", "tokenizer_sha256", "chat_template_sha256"):
            if type(value := getattr(self, name)) is not str or not re.fullmatch(SHA256_PATTERN, value):
                raise FormatError(f"{name} must be a SHA-256 hash")
        if type(self.allow_zero_ref) is not bool:
            raise FormatError("allow_zero_ref must be a boolean")
        reference = _reference_values(self.ref_mean)
        if not self.allow_zero_ref and not any(reference):
            raise FormatError("a zero ref_mean requires allow_zero_ref")
        raw = struct.pack(f"<{len(reference)}f", *reference)
        object.__setattr__(self, "ref_mean", reference)
        object.__setattr__(self, "ref_mean_length", len(reference))
        object.__setattr__(self, "ref_mean_sha256", canon.sha256_hex(raw))

    @classmethod
    def from_backend(
        cls,
        backend: TorchBackend,
        *,
        ref_mean: torch.Tensor | Sequence[float],
        allow_zero_ref: bool,
        thresholds_version: str,
    ) -> SignatureConfig:
        layers, _ = _model_layout(backend._model)
        config = cls(
            num_layers=len(layers),
            layer_index=len(layers) - 1,
            ref_mean=ref_mean,
            allow_zero_ref=allow_zero_ref,
            thresholds_version=thresholds_version,
            **_model_identity(backend),
        )
        if config.ref_mean_length != backend._model.config.hidden_size:
            raise FormatError("ref_mean must match the model's hidden size")
        return config


@dataclass(frozen=True, kw_only=True)
class SignatureBinding:
    """Signature provenance and the digest published by the owner of the store."""

    signature_version: str
    layer_index: int
    pooling: str
    template: bool
    norm_rule: str
    ffn_top_k: int
    ref_mean_length: int
    ref_mean_sha256: str
    allow_zero_ref: bool
    model_id: str
    model_revision: str
    model_files_sha256: str
    tokenizer_sha256: str
    chat_template_sha256: str
    thresholds_version: str
    store_digest_sha256: str


def verify_store_binding(
    store: SchemaStore, config: SignatureConfig, binding: SignatureBinding | None,
) -> SignatureBinding:
    """Establish provenance for a fresh store or verify previously published evidence."""
    with store._lock:
        if binding is None and (
            store.item_count or store.chain or store.current_step or store.current_sleep_index.count
            or store.revoked_roots
        ):
            raise FormatError("an existing store requires signature evidence")
        if binding is not None and not isinstance(binding, SignatureBinding):
            raise FormatError("invalid store signature evidence")
        store.verify_chain()
        expected = SignatureBinding(
            **{
                entry.name: getattr(config, entry.name)
                for entry in fields(SignatureBinding) if entry.name != "store_digest_sha256"
            },
            store_digest_sha256=canon.hash_obj(store.digest_part()),
        )
        if binding is None:
            return expected
        for entry in fields(SignatureBinding):
            actual = getattr(binding, entry.name)
            value = getattr(expected, entry.name)
            if type(actual) is not type(value) or actual != value:
                raise FormatError(f"store signature binding mismatch for {entry.name}")
        if any(len(meta.key) != config.ref_mean_length for meta in store.metas()):
            raise FormatError("store key dimensions do not match ref_mean")
        return binding


@dataclass(frozen=True)
class PiecePart:
    piece_id: str | None
    root_id: str
    part: int
    text: str
    token_ids: tuple[int, ...]


def _check_length(token_ids: Sequence[int], served_w: int) -> None:
    if len(token_ids) < 2:
        raise FormatError("a part needs at least two tokens with the chat template")
    if len(token_ids) > served_w:
        raise FormatError("a part exceeds the served context with the chat template")


def _document_parts(
    text: str, backend: Backend, served_w: int, target_tokens: int,
) -> Iterator[tuple[str, tuple[int, ...]]]:
    for paragraph in _PARAGRAPH_BREAK.split(text.strip()):
        paragraph_ids = backend.encode(paragraph, template=True)
        if len(paragraph_ids) <= served_w and len(backend.encode(paragraph, template=False)) <= target_tokens:
            yield paragraph, paragraph_ids
            continue

        ends = (match.start(1) for match in _SENTENCE_BREAK.finditer(paragraph))
        start = stop = 0
        pending = None
        for end in chain(ends, (len(paragraph),)):
            chunk = paragraph[start:end].lstrip()
            ids = backend.encode(chunk, template=True)
            if pending is not None and (
                len(ids) > served_w or len(backend.encode(chunk, template=False)) > target_tokens
            ):
                yield pending
                start = stop
                chunk = paragraph[start:end].lstrip()
                ids = backend.encode(chunk, template=True)
            _check_length(ids, served_w)
            pending = chunk, ids
            stop = end
        if pending is not None:
            yield pending


def split_piece_parts(
    piece: SourcePiece, backend: Backend, served_w: int, target_tokens: int = 256,
) -> tuple[PiecePart, ...]:
    """Preflight every part before exposing the complete sequence."""
    if type(served_w) is not int or served_w < 2 or type(target_tokens) is not int or target_tokens < 1:
        raise FormatError("served context and target token counts are invalid")
    if not isinstance(piece.text, str) or not piece.text.strip():
        raise FormatError("a source piece needs text")
    if piece.root_id != canon.root_id(piece.piece_id, piece.text):
        raise FormatError("root_id must identify the complete source text")
    if piece.kind == "obs":
        chunks = ((piece.text, backend.encode(piece.text, template=True)),)
    elif piece.kind == "doc":
        chunks = _document_parts(piece.text, backend, served_w, target_tokens)
    else:
        raise FormatError("an observation decision takes an obs or doc piece")
    parts = []
    for part, (text, token_ids) in enumerate(chunks, 1):
        _check_length(token_ids, served_w)
        parts.append(PiecePart(piece.piece_id, piece.root_id, part, text, token_ids))
    return tuple(parts)


def _model_layout(model: torch.nn.Module) -> tuple[torch.nn.ModuleList, tuple[Matrix, ...]]:
    try:
        layers = model.model.layers
        count = model.config.num_hidden_layers
        hidden_size = model.config.hidden_size
        matrices = down_projections(model)
        modules = dict(model.named_modules())
        valid = (
            type(count) is int and count > 0 and len(layers) == count
            and all(
                modules[matrix.path] is layer.mlp.down_proj
                and matrix.in_dim > 0 and matrix.out_dim == hidden_size
                for layer, matrix in zip(layers, matrices, strict=True)
            )
        )
    except (AttributeError, TypeError, ValueError) as error:
        raise FormatError("invalid model layer or down-projection layout") from error
    if not valid:
        raise FormatError("invalid model layer or down-projection layout")
    return layers, matrices


def _check_empty_fast_slot(backend: TorchBackend, matrices: Sequence[Matrix]) -> None:
    if "fast" in backend._deltas.names:
        raise FormatError("the fast slot must be empty")
    if any(getattr(backend._model.get_submodule(matrix.path), _MARK, False) for matrix in matrices):
        raise FormatError("the model has a local attachment on a fast projection")


def _signature_layout(
    backend: TorchBackend, config: SignatureConfig,
) -> tuple[torch.nn.ModuleList, tuple[Matrix, ...]]:
    layers, matrices = _model_layout(backend._model)
    if len(layers) != config.num_layers:
        raise FormatError("the signature layer count does not match the model")
    if config.ref_mean_length != backend._model.config.hidden_size:
        raise FormatError("ref_mean must match the model's hidden size")
    for name, value in _model_identity(backend).items():
        if getattr(config, name) != value:
            raise FormatError(f"signature settings do not match the backend {name}")
    _check_empty_fast_slot(backend, matrices)
    return layers, matrices


def _centered_key(hidden: torch.Tensor, config: SignatureConfig) -> torch.Tensor:
    if hidden.ndim != 2 or hidden.shape[0] < 1 or hidden.shape[1] != config.ref_mean_length:
        raise FormatError("invalid hidden states for the signature")
    mean = hidden.detach().float().mean(dim=0)
    reference = torch.tensor(config.ref_mean, dtype=torch.float32, device=mean.device)
    centered = mean - reference
    norm = torch.linalg.vector_norm(centered)
    magnitude = norm.item()
    if not math.isfinite(magnitude) or magnitude <= 1e-12:
        raise FormatError("the centered signature must have a finite nonzero norm")
    return (centered / norm).cpu().contiguous()


def support_from_sums(
    ffn_abs_sums: Mapping[str, torch.Tensor], ffn_token_count: int, top_k: int = 64,
) -> ActiveSupport:
    """Rank directions by mean absolute activation with index order for ties."""
    support = []
    for path, sums in sorted(ffn_abs_sums.items()):
        means = (sums.double() / ffn_token_count).tolist()
        indices = sorted(range(len(means)), key=lambda index: (-means[index], index))[:top_k]
        support.append((path, tuple(indices)))
    return tuple(support)


@dataclass(frozen=True, eq=False)
class BaselineSignals:
    key: torch.Tensor
    support: ActiveSupport
    ffn_abs_sums: Mapping[str, torch.Tensor]
    ffn_token_count: int
    ell_0: torch.Tensor
    token_ids: tuple[int, ...]


def _input_ids(backend: TorchBackend, token_ids: Sequence[int]) -> torch.Tensor:
    _check_length(token_ids, backend.spec.served_w)
    if any(type(token) is not int or not 0 <= token < backend._model.config.vocab_size for token in token_ids):
        raise FormatError("a part contains an invalid token ID")
    return torch.tensor([token_ids], dtype=torch.long, device=backend.spec.device)


def _token_losses(logits: torch.Tensor, input_ids: torch.Tensor) -> torch.Tensor:
    if logits.ndim != 3 or logits.shape[:2] != input_ids.shape:
        raise FormatError("the model must return one logit vector per input token")
    logprobs = logits[0, :-1].float().log_softmax(dim=-1)
    losses = -logprobs.gather(1, input_ids[0, 1:, None]).squeeze(1)
    if not torch.isfinite(losses).all():
        raise FormatError("the model returned non-finite token losses")
    return losses.cpu().contiguous()


def forward_token_losses(backend: TorchBackend, token_ids: Sequence[int]) -> torch.Tensor:
    """Evaluate the supplied IDs in the currently installed candidate slot."""
    input_ids = _input_ids(backend, token_ids)
    with backend.autograd("train") as model, torch.no_grad():
        output = model(input_ids=input_ids, use_cache=False)
        return _token_losses(output.logits, input_ids)


def extract_baseline_signals(
    backend: TorchBackend, config: SignatureConfig, token_ids: Sequence[int],
) -> BaselineSignals:
    """Collect the pre-norm key, projection signals, and losses in one empty-slot pass."""
    layers, matrices = _signature_layout(backend, config)
    token_ids = tuple(token_ids)
    input_ids = _input_ids(backend, token_ids)
    hidden = None
    sums = {}
    handles = []

    def capture_hidden(_module, _args, output):
        nonlocal hidden
        hidden = output[0] if isinstance(output, tuple) else output

    def capture_input(matrix: Matrix):
        def hook(_module, args, kwargs):
            value = args[0] if args else kwargs.get("input")
            if not isinstance(value, torch.Tensor) or value.shape != (1, len(token_ids), matrix.in_dim):
                raise FormatError(f"invalid projection activation at {matrix.path}")
            total = value.detach().float().abs().sum(dim=(0, 1))
            if not torch.isfinite(total).all():
                raise FormatError(f"non-finite projection activation at {matrix.path}")
            sums[matrix.path] = total.cpu()

        return hook

    with backend.autograd("train") as model, torch.no_grad():
        try:
            handles.append(layers[config.layer_index].register_forward_hook(capture_hidden))
            for matrix in matrices:
                down = model.get_submodule(matrix.path)
                handles.append(down.register_forward_pre_hook(capture_input(matrix), with_kwargs=True))
            output = model(input_ids=input_ids, use_cache=False)
            losses = _token_losses(output.logits, input_ids)
        finally:
            for handle in handles:
                handle.remove()
    if not isinstance(hidden, torch.Tensor) or hidden.shape != (1, len(token_ids), config.ref_mean_length):
        raise FormatError("the model did not return the configured pre-norm states")
    if sums.keys() != {matrix.path for matrix in matrices}:
        raise FormatError("the model did not call every configured down-projection")
    return BaselineSignals(
        key=_centered_key(hidden[0], config),
        support=support_from_sums(sums, len(token_ids), config.ffn_top_k),
        ffn_abs_sums=sums,
        ffn_token_count=len(token_ids),
        ell_0=losses,
        token_ids=token_ids,
    )


def extract_question_signature(backend: TorchBackend, config: SignatureConfig, text: str) -> torch.Tensor:
    """Read the same pre-norm representation using the metered activation API."""
    _signature_layout(backend, config)
    activation = backend.activations(text, hidden=(config.layer_index,), ffn=())
    hidden = activation.hidden.get(config.layer_index)
    if not isinstance(hidden, torch.Tensor):
        raise FormatError("the backend did not return the configured pre-norm states")
    return _centered_key(hidden, config)

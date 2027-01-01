"""Signatures from a bypassed model and names from learner-visible text."""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Collection, Sequence
from contextlib import nullcontext
from numbers import Real

import torch

from fcl.contracts.errors import FormatError
from fcl.model.fast.attach import Attachment, _MARK
from fcl.model.fast.branch import down_projections

ActiveSupport = tuple[tuple[str, tuple[int, ...]], ...]
NameCounts = tuple[tuple[str, int], ...]

_WORD = re.compile(r"\b[^\W\d_]+\b")
_COMMON = frozenset(
    """
    a about above across after again against all am an and any are as at be because been before
    being below between both but by can could did do does doing down during each either else
    even ever every few for from further had has have having he her here hers herself him himself
    his how i if in into is it its itself just may me might more most much must my myself neither
    no nor not now of off on once only or other ought our ours ourselves out over own same she
    should so some such than that the their theirs them themselves then there these they this
    those through to too under until up us very was we were what when where whether which while
    who whom whose why will with within would you your yours yourself yourselves
    day today tomorrow yesterday monday tuesday wednesday thursday friday saturday sunday
    january february march april june july august september october november december
    """.split()
)


def _reference(ref_mean: torch.Tensor | Sequence[float] | None) -> torch.Tensor | None:
    if ref_mean is None:
        return None
    if isinstance(ref_mean, torch.Tensor):
        if (
            ref_mean.layout != torch.strided
            or ref_mean.device.type == "meta"
            or ref_mean.is_nested
            or torch.nn.parameter.is_lazy(ref_mean)
            or ref_mean.ndim != 1
            or ref_mean.is_complex()
            or ref_mean.dtype == torch.bool
            or ref_mean.is_quantized
        ):
            raise FormatError("ref_mean must be a finite real vector")
        reference = ref_mean.detach().to(torch.float32)
    else:
        if not isinstance(ref_mean, Sequence) or isinstance(ref_mean, (str, bytes, bytearray)):
            raise FormatError("ref_mean must be a finite real vector")
        if any(not isinstance(value, Real) or isinstance(value, bool) for value in ref_mean):
            raise FormatError("ref_mean must be a finite real vector")
        try:
            reference = torch.tensor(tuple(ref_mean), dtype=torch.float32, device="cpu")
        except (TypeError, ValueError, RuntimeError, OverflowError) as error:
            raise FormatError("ref_mean must be a finite real vector") from error
    if not bool(torch.isfinite(reference).all()):
        raise FormatError("ref_mean must be a finite real vector")
    return reference


def extract_signature(
    model: torch.nn.Module,
    token_ids: Sequence[int],
    *,
    ref_mean: torch.Tensor | Sequence[float] | None = None,
    top_k: int = 64,
    attachment: Attachment | None = None,
    allow_zero_ref: bool = False,
) -> tuple[torch.Tensor, ActiveSupport]:
    """Extract a centered unit key and each projection's ranked activation indices."""
    if (
        not isinstance(token_ids, Sequence)
        or isinstance(token_ids, (str, bytes, bytearray))
        or not token_ids
        or any(type(token) is not int or not 0 <= token < 2**63 for token in token_ids)
    ):
        raise FormatError("token_ids must be a non-empty sequence of integer token IDs")
    if type(top_k) is not int or top_k < 1:
        raise FormatError("top_k must be a positive integer")
    if type(allow_zero_ref) is not bool:
        raise FormatError("allow_zero_ref must be a boolean")
    if ref_mean is None and not allow_zero_ref:
        raise FormatError("ref_mean is required")
    reference = _reference(ref_mean)
    if reference is not None and not allow_zero_ref and torch.count_nonzero(reference).item() == 0:
        raise FormatError("ref_mean must be non-zero unless allow_zero_ref is true")

    if attachment is not None and (
        not isinstance(attachment, Attachment)
        or attachment.model is not model
        or not attachment.attached
    ):
        raise FormatError("attachment must be attached to the supplied model")
    try:
        matrices = down_projections(model)
    except (AttributeError, ValueError) as error:
        raise FormatError("model has no valid down-projection layout") from error
    if not matrices:
        raise FormatError("model has no down-projections")
    modules = dict(model.named_modules())
    if attachment is None and any(hasattr(modules[matrix.path], _MARK) for matrix in matrices):
        raise FormatError("supply the model's attachment to bypass the fast branch")

    scores: dict[str, list[float]] = {}

    def capture(path: str, in_dim: int):
        def pre_hook(_module, args, kwargs):
            value = args[0] if args else kwargs.get("input")
            if (
                not isinstance(value, torch.Tensor)
                or value.ndim < 2
                or value.shape[-1] != in_dim
                or not value.numel()
            ):
                raise FormatError(f"invalid activation at {path}")
            score = value.detach().to(torch.float32).abs().reshape(-1, in_dim).mean(dim=0)
            if not bool(torch.isfinite(score).all()):
                raise FormatError(f"non-finite activation at {path}")
            scores[path] = score.tolist()

        return pre_hook

    ids = torch.tensor(tuple(token_ids), dtype=torch.long, device=next(model.parameters()).device)
    bypass = attachment.bypassed() if attachment is not None else nullcontext()
    training_flags = [(module, module.training) for module in modules.values()]
    handles = []
    try:
        model.eval()
        for matrix in matrices:
            module = modules[matrix.path]
            handles.append(module.register_forward_pre_hook(capture(matrix.path, matrix.in_dim), with_kwargs=True))
        with torch.no_grad(), bypass:
            output = model(input_ids=ids.unsqueeze(0), output_hidden_states=True, use_cache=False)
    finally:
        for handle in handles:
            handle.remove()
        for module, training in training_flags:
            module.train(training)
        for module, training in training_flags:
            module.training = training

    hidden_states = getattr(output, "hidden_states", None)
    last = hidden_states[-1] if isinstance(hidden_states, (list, tuple)) and hidden_states else None
    if not isinstance(last, torch.Tensor) or last.ndim != 3 or last.shape[:2] != (1, ids.numel()):
        raise FormatError("model must return the last hidden state for each input token")
    key = last.detach().to(torch.float32).mean(dim=1)[0]
    if reference is not None:
        if reference.shape != key.shape:
            raise FormatError("ref_mean must match the model's hidden size")
        key = key - reference.to(key.device)
    norm = torch.linalg.vector_norm(key)
    magnitude = norm.item()
    if not math.isfinite(magnitude) or magnitude <= 1e-12:
        raise FormatError("centered hidden state must have a finite non-zero norm")

    if scores.keys() != {matrix.path for matrix in matrices}:
        raise FormatError("model did not call every down-projection")
    support = tuple(
        (path, tuple(sorted(range(len(score)), key=lambda index: (-score[index], index))[:top_k]))
        for path, score in sorted(scores.items())
    )
    return (key / norm).detach().cpu().contiguous().clone(), support


def extract_name_tokens(text: str, *, extra_common: Collection[str] | None = None) -> tuple[str, ...]:
    """Return capitalized learner-text words in occurrence order, including repetitions."""
    if not isinstance(text, str):
        raise FormatError("name extraction takes text")
    common = _COMMON
    if extra_common is not None:
        if (
            not isinstance(extra_common, Collection)
            or isinstance(extra_common, (str, bytes, bytearray))
            or any(not isinstance(word, str) for word in extra_common)
        ):
            raise FormatError("extra_common must be a collection of words")
        common = common.union(word.casefold() for word in extra_common)
    return tuple(word for word in _WORD.findall(text) if word[0].isupper() and word.casefold() not in common)


def count_names(text: str, *, extra_common: Collection[str] | None = None) -> NameCounts:
    """Count every occurrence and return the pairs in name order."""
    return tuple(sorted(Counter(extract_name_tokens(text, extra_common=extra_common)).items()))


def _check_name_counts(name_counts: NameCounts) -> None:
    if not isinstance(name_counts, tuple):
        raise FormatError("name_counts must be a sorted tuple of pairs")
    previous = ""
    for pair in name_counts:
        if not isinstance(pair, tuple) or len(pair) != 2:
            raise FormatError("name_counts must contain (name, count) pairs")
        name, count = pair
        if type(name) is not str or not name.strip() or name <= previous:
            raise FormatError("name_counts must have non-empty, unique names in sorted order")
        try:
            name.encode("utf-8")
        except UnicodeEncodeError as error:
            raise FormatError("name must be valid Unicode text") from error
        if type(count) is not int or count < 1:
            raise FormatError("name counts must be positive integers")
        previous = name


def dominant_label(name_counts: NameCounts) -> str | None:
    """Return the most frequent name, breaking ties by name order."""
    _check_name_counts(name_counts)
    return min(name_counts, key=lambda pair: (-pair[1], pair[0]))[0] if name_counts else None

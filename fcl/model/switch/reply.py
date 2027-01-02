"""Validate and render an opening reply using the public hold formats."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field

from fcl.contracts.adapter import Generation
from fcl.contracts.errors import INTERNAL, ContractError, FormatError
from fcl.contracts.matching import needs_retry
from fcl.contracts.prompt import render_prompt
from fcl.model.contracts.ask_reply import AskReply, check_reply

MAX_NEW_TOKENS = 16


@dataclass(frozen=True)
class OpeningReply:
    reply: AskReply
    source_root_ids: tuple[str, ...] = field(default=(), init=False)


def checked_logprob_vector(result: Generation) -> tuple[float, ...]:
    """Validate generation confidence evidence while preserving a valid empty vector."""
    try:
        values = result.token_logprobs
        token_ids = result.token_ids
    except AttributeError as error:
        raise ContractError(INTERNAL, "generation omitted its token evidence") from error
    if values is None:
        raise ContractError(INTERNAL, "generation did not return token log-probabilities")
    if type(values) is not tuple or type(token_ids) is not tuple or len(values) > len(token_ids):
        raise ContractError(INTERNAL, "generation returned an invalid token log-probability vector")
    checked = []
    try:
        for value in values:
            if type(value) not in (int, float) or not math.isfinite(value) or value > 0:
                raise ContractError(INTERNAL, "generation returned invalid token log-probabilities")
            checked.append(float(value))
    except OverflowError as error:
        raise ContractError(INTERNAL, "generation returned invalid token log-probabilities") from error
    return tuple(checked)


def make_reply(name: str | None = None, value: str | None = None) -> AskReply:
    """Use the most specific valid public form supported by the supplied fields."""
    try:
        named = AskReply(name)
    except FormatError:
        named = AskReply()
    if named.nearest_name is not None and value is not None:
        try:
            estimate = AskReply(named.nearest_name, value)
            return check_reply(estimate.text, estimate.answer_fields()["ask_back_struct"])
        except FormatError:
            pass
    return check_reply(named.text, named.answer_fields()["ask_back_struct"])


def opening_reply(
    text: str,
    name: str | None,
    *,
    count_tokens: Callable[[str], int],
    served_w: int,
    generate: Callable[[str], str] | None = None,
) -> OpeningReply:
    """Ask for confirmation, optionally using a short estimate from an eligible slot."""
    fallback = make_reply(name)
    if fallback.nearest_name is None or generate is None:
        return OpeningReply(fallback)
    question = (
        f"Using what you know about {fallback.nearest_name}, give one short value "
        f"that would help explain this observation.\n{text}"
    )
    prompt = render_prompt("", question)
    if count_tokens(prompt) + MAX_NEW_TOKENS > served_w:
        return OpeningReply(fallback)
    value = generate(prompt)
    if not isinstance(value, str) or value != value.strip() or needs_retry(value):
        return OpeningReply(fallback)
    return OpeningReply(make_reply(fallback.nearest_name, value))

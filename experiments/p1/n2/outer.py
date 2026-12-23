"""M6: 바깥 loop의 2차 미분과 1차 근사(n2_first_measurement.md 8절, docs/21 §4.2).

바깥 step 하나: 조각을 차례로 k step씩 한 가지에 쓰고(`write_steps`), 질문의 답 token CE와
일반 글의 KL(기반 ‖ 쓴 뒤의 모델)을 더해, A0와 층별 log step 크기를 SGD로 한 번 고친다.
2차 미분은 쓰기 step을 통과해 미분하고, 1차 근사는 쓰기의 gradient를 상수로 둔다.
gradient checkpointing은 쓰지 않는다. B0은 0으로 고정한다. 이 측정은 SPK-1 단계 2의 OL-1
측정을 대신하지 않는다.

문서가 비워 둔 것과 여기서 정한 것:

- 답 token은 질문의 마지막 8개 위치다. 위치 i의 답은 위치 i − 1의 logit으로 맞힌다.
- KL은 일반 글 256 token의 모든 위치의 다음 token 분포에서 내어 위치에 고르게 평균한다.
  기반의 분포는 가지를 떼고 gradient 없이 바깥 step마다 새로 낸다.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Sequence
from dataclasses import dataclass

import torch
from torch.nn import functional

from experiments.p1.n2.common import (
    CLIP_NORM,
    M6_ANSWER_TOKENS,
    M6_INNER_STEP,
    M6_KL_WEIGHT,
    M6_OUTER_LR,
    M6_WRITE_STEPS,
    judge_gradients,
    pieces_of,
)
from fcl.model.fast.attach import Attachment
from fcl.model.fast.branch import State
from fcl.model.fast.write import write_steps


class Diverged(RuntimeError):
    """안쪽 쓰기가 발산했다."""


@dataclass(frozen=True)
class Episode:
    pieces: list[list[int]]
    question: list[int]
    general: list[int]

    @property
    def tokens(self) -> int:
        """처리량에 세는 조각과 질문의 token. KL의 일반 글은 세지 않는다."""
        return sum(map(len, self.pieces)) + len(self.question)


def episode(inputs, pieces: int) -> Episode:
    return Episode(
        pieces_of(inputs, pieces), list(inputs["episode_question"]), list(inputs["general"])
    )


def start_values(attachment: Attachment) -> tuple[list[torch.Tensor], torch.Tensor]:
    """(층별 A0, 층별 log step 크기). A0는 빈 가지의 A다."""
    attachment.reset()
    state = attachment.state
    a0 = [state[path][0].detach().clone() for path in attachment.paths]
    log_eta = torch.full(
        (len(a0),), math.log(M6_INNER_STEP), dtype=attachment.dtype, device=attachment.device
    )
    return a0, log_eta


def initial_state(attachment: Attachment, a0: Sequence[torch.Tensor]) -> State:
    """(A0, B = 0)."""
    empty = attachment.state
    return {path: (a, torch.zeros_like(empty[path][1])) for path, a in zip(attachment.paths, a0)}


def written_state(
    model, attachment: Attachment, state: State, log_eta, one: Episode, **mode
) -> State:
    """에피소드의 조각을 차례로 k step씩 `state`에 쓴다."""
    for piece in one.pieces:
        state, record = write_steps(
            model,
            attachment,
            state,
            piece,
            M6_WRITE_STEPS,
            log_eta.exp(),
            clip_norm=CLIP_NORM,
            **mode,
        )
        if record.diverged:
            raise Diverged(f"쓰기가 step {record.diverged_step}에서 발산했다")
    return state


def objective(model, attachment: Attachment, state: State, one: Episode) -> torch.Tensor:
    """쓴 상태에서의 바깥 손실: 답 token의 CE + β × KL(기반 ‖ 쓴 뒤)."""
    device = attachment.device
    question = torch.tensor(one.question, device=device)
    general = torch.tensor(one.general, device=device)
    with torch.no_grad(), attachment.bypassed():
        base = model(input_ids=general[None], use_cache=False).logits[0]
        base_logprobs = torch.log_softmax(base.to(attachment.dtype), dim=-1)
    with attachment.using(state):
        answers = model(input_ids=question[None], use_cache=False).logits[0]
        written = model(input_ids=general[None], use_cache=False).logits[0]
    first = len(question) - M6_ANSWER_TOKENS
    loss = functional.cross_entropy(
        answers[first - 1 : -1].to(attachment.dtype), question[first:]
    )
    logprobs = torch.log_softmax(written.to(attachment.dtype), dim=-1)
    divergence = (base_logprobs.exp() * (base_logprobs - logprobs)).sum(-1).mean()
    return loss + M6_KL_WEIGHT * divergence


def outer_loss(model, attachment, a0, log_eta, one: Episode, *, first_order: bool) -> torch.Tensor:
    state = written_state(
        model,
        attachment,
        initial_state(attachment, a0),
        log_eta,
        one,
        create_graph=True,
        first_order=first_order,
    )
    return objective(model, attachment, state, one)


def outer_gradients(model, attachment, a0, log_eta, one: Episode, *, first_order: bool):
    """(손실, 층별 A0 gradient, log step 크기의 gradient). 모델의 parameter에는 남기지 않는다."""
    a0 = [a.detach().requires_grad_(True) for a in a0]
    log_eta = log_eta.detach().requires_grad_(True)
    loss = outer_loss(model, attachment, a0, log_eta, one, first_order=first_order)
    gradients = torch.autograd.grad(loss, [*a0, log_eta])
    return float(loss.detach()), list(gradients[:-1]), gradients[-1]


def outer_step(model, attachment, a0, log_eta, one: Episode, *, first_order: bool):
    """(새 A0, 새 log step 크기, 손실). SGD 한 번."""
    loss, grad_a0, grad_eta = outer_gradients(
        model, attachment, a0, log_eta, one, first_order=first_order
    )
    with torch.no_grad():
        a0 = [a - M6_OUTER_LR * g for a, g in zip(a0, grad_a0)]
        log_eta = log_eta - M6_OUTER_LR * grad_eta
    return a0, log_eta, loss


def _flat(tensors: Sequence[torch.Tensor]):
    return torch.cat([t.detach().flatten().to("cpu", torch.float64) for t in tensors]).numpy()


def values_sha256(tensors: Sequence[torch.Tensor]) -> str:
    """이어 붙인 값(little-endian float64 bytes)의 sha256."""
    return hashlib.sha256(_flat(tensors).astype("<f8").tobytes()).hexdigest()


def compare(model, attachment: Attachment, one: Episode) -> dict:
    """첫 바깥 갱신 직전, 같은 A0·에피소드·step 크기·attention에서 두 방식의 A0 gradient."""
    a0, log_eta = start_values(attachment)
    calls, found = [], {}
    for method, first_order in (("first", True), ("second", False)):
        given_a0, given_eta = a0, log_eta
        calls.append(
            {
                "method": method,
                "attention": model.config._attn_implementation,
                # 이 호출에 넘긴 A0와 log step 크기의 값
                "a0_sha256": values_sha256(given_a0),
                "log_eta_sha256": values_sha256([given_eta]),
            }
        )
        _, grad_a0, grad_eta = outer_gradients(
            model, attachment, given_a0, given_eta, one, first_order=first_order
        )
        found[method] = (_flat(grad_a0), float(torch.linalg.vector_norm(grad_eta.double())))
    result = judge_gradients(found["first"][0], found["second"][0])
    eta_norms = {f"eta_{method}_norm": norm for method, (_, norm) in found.items()}
    finite = {key: value if math.isfinite(value) else None for key, value in eta_norms.items()}
    return {**result, **finite, "calls": calls}

"""쓰기 step, 발산, 2차 미분."""

from __future__ import annotations

import math

import pytest
import torch
from torch.nn import functional
from torch.nn.attention import SDPBackend, sdpa_kernel

from fcl.model.fast import write
from fcl.model.fast.attach import attach, full_logits
from fcl.model.fast.write import write_steps
from tests.p1.test_fast_common import (
    OTHER_PIECE,
    clone,
    model,
    random_b,
    same,
    tokens,
)


@pytest.fixture
def math_attention():
    """fp64 비교는 SDPA의 math backend로 한다. eager는 softmax를 fp32로 하고, 빠른 backend는
    두 번 미분하지 못한다."""
    with sdpa_kernel(SDPBackend.MATH):
        yield


# --- 1 step against a dense reference ------------------------------------------------


def reference_step(built, state, ids, eta, limit):
    """가지를 밀집 행렬 `W + B A`로 더한 모델의 autograd와, 행·열을 하나씩 도는 clip."""
    weights = dict(built.named_parameters())
    leaves = {p: tuple(t.detach().clone().requires_grad_() for t in state[p]) for p in state}
    dense = {f"{p}.weight": weights[f"{p}.weight"].detach() + b @ a for p, (a, b) in leaves.items()}
    piece = torch.tensor(ids)
    logits = torch.func.functional_call(
        built, dense, args=(), kwargs={"input_ids": piece[None], "use_cache": False}
    ).logits
    loss = functional.cross_entropy(logits[0, :-1], piece[1:])
    flat = [t for p in leaves for t in leaves[p]]
    grads = iter(torch.autograd.grad(loss, flat))
    after, hits, total = {}, 0, 0
    for path, (a, b) in leaves.items():
        grad_a, grad_b = next(grads).clone(), next(grads).clone()
        for row in range(grad_a.shape[0]):
            norm = math.sqrt(float((grad_a[row] ** 2).sum()))
            total += 1
            if norm > limit:
                grad_a[row] *= limit / norm
                hits += 1
        for column in range(grad_b.shape[1]):
            norm = math.sqrt(float((grad_b[:, column] ** 2).sum()))
            total += 1
            if norm > limit:
                grad_b[:, column] *= limit / norm
                hits += 1
        after[path] = (a.detach() - eta * grad_a, b.detach() - eta * grad_b)
    return after, loss.item(), hits / total


def relative(left, right):
    return float(torch.linalg.vector_norm(left - right) / torch.linalg.vector_norm(right))


@pytest.mark.parametrize(
    "length, a_scale, b_scale, clips",
    [
        (2, 10.0, 0.2, True),  # 짧은 조각: 몇 행·열의 norm이 1.0을 넘는다
        (None, 1.0, 0.05, False),
    ],
)
def test_one_step_equals_the_dense_reference(math_attention, length, a_scale, b_scale, clips):
    ids = tokens()[:length]
    built = model(torch.float64, scale=12)
    attachment = attach(built)
    start = random_b(attachment.state, b_scale, a_scale)
    attachment.detach()
    expected, loss, ratio = reference_step(built, start, ids, 0.7, 1.0)
    assert (0 < ratio < 1) if clips else ratio == 0

    attachment = attach(built)
    written, record = write_steps(built, attachment, start, ids, 1, 0.7)
    assert record.losses == pytest.approx([loss], rel=1e-9)
    assert record.clip_ratios == [ratio]
    for path in attachment.paths:
        for new, old, want in zip(written[path], start[path], expected[path]):
            assert relative(new, want) < 1e-9
            assert relative(new - old, want - old) < 1e-9  # 갱신량도 같다


@pytest.mark.parametrize("limit", [1e-4, 0.02])
def test_other_clip_limits_equal_the_dense_reference(math_attention, limit):
    built = model(torch.float64, scale=12)
    with attach(built) as attachment:
        start = random_b(attachment.state, 0.05)
    expected, _, ratio = reference_step(built, start, tokens(), 1.0, limit)
    attachment = attach(built)
    written, record = write_steps(built, attachment, start, tokens(), 1, 1.0, clip_norm=limit)
    assert ratio > 0 and record.clip_ratios == [ratio]
    for path in attachment.paths:
        for new, want in zip(written[path], expected[path]):
            assert relative(new, want) < 1e-9


def test_the_first_forward_is_recorded_per_token():
    built = model(scale=12).requires_grad_(False)
    logits = full_logits(built, tokens())[0, :-1]
    target = torch.tensor(tokens()[1:])
    attachment = attach(built)
    _, record = write_steps(built, attachment, attachment.state, tokens(), 3, 1.0)
    logprobs = torch.log_softmax(logits, dim=-1).gather(1, target[:, None])[:, 0]
    assert record.token_logprobs == pytest.approx(logprobs.tolist(), abs=1e-5)
    assert record.token_top1 == (logits.argmax(-1) == target).tolist()
    assert record.losses[0] == pytest.approx(-logprobs.mean().item(), rel=1e-6)
    assert record.losses[-1] < record.losses[0]
    assert len(record.losses) == len(record.clip_ratios) == 3


# --- steps, states ------------------------------------------------------------------


@pytest.mark.parametrize("dtype", [torch.float32, torch.bfloat16])
def test_one_step_from_the_empty_branch_moves_b_only_and_three_steps_chain(dtype):
    built = model(dtype, scale=12).requires_grad_(False)
    attachment = attach(built)
    empty = attachment.state
    kept = clone(empty)

    once, _ = write_steps(built, attachment, empty, tokens(), 1, 1.0)
    for path in attachment.paths:
        assert torch.equal(once[path][0], empty[path][0])
        assert not torch.equal(once[path][1], empty[path][1])
        assert once[path][0].dtype == torch.float32 and not once[path][1].requires_grad

    three, record = write_steps(built, attachment, empty, tokens(), 3, 1.0)
    step, losses = empty, []
    for _ in range(3):
        step, one = write_steps(built, attachment, step, tokens(), 1, 1.0)
        losses += one.losses
    assert same(three, step) and record.losses == losses
    assert any(not torch.equal(three[p][0], empty[p][0]) for p in attachment.paths)

    assert same(empty, kept) and same(attachment.state, kept)  # 입력도 끼운 가지도 그대로다


def test_a_per_layer_step_size_follows_the_layer_order():
    built = model(scale=12).requires_grad_(False)
    attachment = attach(built)
    empty = attachment.state
    written, _ = write_steps(built, attachment, empty, tokens(), 1, torch.tensor([1.0, 0.0]))
    shared, _ = write_steps(built, attachment, empty, tokens(), 1, torch.tensor(1.0))
    scalar, _ = write_steps(built, attachment, empty, tokens(), 1, 1.0)
    first, second = attachment.paths
    assert same({first: written[first]}, {first: scalar[first]})
    assert same({second: written[second]}, {second: empty[second]})
    assert same(shared, scalar)
    with pytest.raises(ValueError, match="one value per layer"):
        write_steps(built, attachment, empty, tokens(), 1, torch.ones(3))


@pytest.mark.parametrize(
    "arguments", [{"k": 0}, {"eta": 0.0}, {"eta": float("nan")}, {"clip_norm": 0.0}, {"ids": [1]}]
)
def test_bad_arguments_are_refused(arguments):
    built = model()
    attachment = attach(built)
    call = {"k": 1, "eta": 1.0, "clip_norm": 1.0, "ids": tokens(), **arguments}
    with pytest.raises(ValueError):
        write_steps(
            built,
            attachment,
            attachment.state,
            call["ids"],
            call["k"],
            call["eta"],
            call["clip_norm"],
        )


# --- divergence ---------------------------------------------------------------------


def lively():
    built = model(scale=12).requires_grad_(False)
    return built, attach(built)


def test_a_huge_step_size_is_a_divergence_and_not_an_error():
    built, attachment = lively()
    written, record = write_steps(built, attachment, attachment.state, tokens(), 5, 1e300)
    assert record.diverged and record.diverged_step == 1
    assert len(record.losses) == 1  # 남은 step을 하지 않는다
    assert not all(torch.isfinite(t).all() for pair in written.values() for t in pair)


def test_an_infinite_last_update_is_caught_after_the_step():
    built, attachment = lively()
    written, record = write_steps(built, attachment, attachment.state, tokens(), 1, 1e300)
    assert math.isfinite(record.losses[0])  # 손실과 기울기는 유한했다
    assert record.diverged and record.diverged_step == 1  # k = 1
    assert any(torch.isinf(b).any() for _, b in written.values())


def two_steps(built, attachment):
    state, record = write_steps(built, attachment, attachment.state, tokens(), 1, 1.0)
    return state, write_steps(built, attachment, state, tokens(), 1, 1.0)[0], record


def poison(monkeypatch, name, at_call, spoil):
    original, calls = getattr(write, name), []

    def patched(*args):
        calls.append(None)
        result = original(*args)
        return spoil(result) if len(calls) == at_call else result

    monkeypatch.setattr(write, name, patched)


def nan_first(tensors):
    first = tensors[0].clone()
    first.view(-1)[0] = float("nan")
    return [first, *tensors[1:]]


def test_a_nan_loss_keeps_the_state_before_the_update(monkeypatch):
    built, attachment = lively()
    after_one, _, _ = two_steps(built, attachment)
    poison(monkeypatch, "_piece_loss", 2, lambda r: (r[0] * float("nan"), *r[1:]))
    written, record = write_steps(built, attachment, attachment.state, tokens(), 3, 1.0)
    assert record.diverged and record.diverged_step == 2
    assert len(record.losses) == 2 and math.isnan(record.losses[1])
    assert len(record.clip_ratios) == 1
    assert same(written, after_one)


def test_a_nan_gradient_keeps_the_state_before_the_update(monkeypatch):
    built, attachment = lively()
    after_one, _, _ = two_steps(built, attachment)
    poison(monkeypatch, "_gradients", 2, nan_first)
    written, record = write_steps(built, attachment, attachment.state, tokens(), 3, 1.0)
    assert record.diverged and record.diverged_step == 2
    assert len(record.losses) == 2 and math.isfinite(record.losses[1])
    assert len(record.clip_ratios) == 1
    assert same(written, after_one)


@pytest.mark.parametrize("step, k", [(2, 3), (3, 3)])
def test_a_nan_in_the_updated_tensors_returns_the_updated_state(monkeypatch, step, k):
    built, attachment = lively()
    poison(monkeypatch, "_update", step, nan_first)
    written, record = write_steps(built, attachment, attachment.state, tokens(), k, 1.0)
    assert record.diverged and record.diverged_step == step
    assert len(record.losses) == len(record.clip_ratios) == step
    assert torch.isnan(written[attachment.paths[0]][0]).any()


def test_a_rising_but_finite_loss_is_not_a_divergence():
    built, attachment = lively()
    _, record = write_steps(built, attachment, attachment.state, tokens(), 5, 1000.0)
    assert any(later > earlier for earlier, later in zip(record.losses, record.losses[1:]))
    assert not record.diverged and record.diverged_step is None
    assert len(record.losses) == 5


# --- second order -------------------------------------------------------------------


class Outer:
    """조각 두 개를 2 step씩 이어 쓴 뒤, 질문 글의 CE. A0와 층별 log step 크기의 함수다."""

    def __init__(self, limit):
        self.built = model(torch.float64, scale=4).requires_grad_(False)
        self.attachment = attach(self.built)
        self.limit = limit
        self.a0 = [self.attachment.state[p][0].clone() for p in self.attachment.paths]
        self.log_eta = torch.full((len(self.a0),), math.log(2.0), dtype=torch.float64)
        self.question = torch.tensor(tokens("What is Tavo's job? Kiso, baker or barber?"))
        self.ratios = []

    def __call__(self, a0, log_eta, **mode):
        state = {
            path: (a, torch.zeros_like(self.attachment.state[path][1]))
            for path, a in zip(self.attachment.paths, a0)
        }
        self.ratios = []
        for piece in (tokens(), tokens(OTHER_PIECE)):
            state, record = write_steps(
                self.built,
                self.attachment,
                state,
                piece,
                2,
                log_eta.exp(),
                clip_norm=self.limit,
                **mode,
            )
            assert not record.diverged
            self.ratios += record.clip_ratios
        with self.attachment.using(state):
            logits = self.built(input_ids=self.question[None], use_cache=False).logits[0, :-1]
        return functional.cross_entropy(logits, self.question[1:])

    def gradients(self, **mode):
        a0 = [a.clone().requires_grad_() for a in self.a0]
        log_eta = self.log_eta.clone().requires_grad_()
        loss = self(a0, log_eta, **mode)
        grads = torch.autograd.grad(loss, [*a0, log_eta])
        return loss.item(), grads[:-1], grads[-1]


@pytest.mark.parametrize("limit", [1.0, 0.02])
def test_second_order_directional_derivatives_match_central_differences(math_attention, limit):
    outer = Outer(limit)
    loss, grad_a0, grad_log_eta = outer.gradients(create_graph=True)
    clipped = any(ratio > 0 for ratio in outer.ratios)
    assert clipped == (limit < 1.0)
    assert outer(outer.a0, outer.log_eta).item() == pytest.approx(loss, rel=1e-12)

    generator = torch.Generator().manual_seed(1)
    step = 1e-6

    def numeric(direction_a0, direction_eta):
        values = [
            outer(
                [a + sign * step * d for a, d in zip(outer.a0, direction_a0)],
                outer.log_eta + sign * step * direction_eta,
            ).item()
            for sign in (1, -1)
        ]
        return (values[0] - values[1]) / (2 * step)

    zeros = [torch.zeros_like(a) for a in outer.a0]
    random_a0 = [torch.randn(a.shape, generator=generator, dtype=a.dtype) for a in outer.a0]
    random_eta = torch.randn(outer.log_eta.shape, generator=generator, dtype=torch.float64)
    for direction_a0, direction_eta in (
        (random_a0, torch.zeros_like(outer.log_eta)),
        (zeros, random_eta),
    ):
        analytic = sum((g * d).sum() for g, d in zip(grad_a0, direction_a0))
        analytic += (grad_log_eta * direction_eta).sum()
        assert abs(analytic.item()) > 1e-6
        assert numeric(direction_a0, direction_eta) == pytest.approx(analytic.item(), rel=1e-4)


def test_first_order_gradients_are_nonzero_and_differ_from_second_order(math_attention):
    outer = Outer(1.0)
    _, second_a0, second_eta = outer.gradients(create_graph=True)
    loss, first_a0, first_eta = outer.gradients(first_order=True)
    _, both_a0, _ = outer.gradients(create_graph=True, first_order=True)
    first, second = torch.cat(first_a0).flatten(), torch.cat(second_a0).flatten()
    assert torch.linalg.vector_norm(first) > 0 and torch.linalg.vector_norm(first_eta) > 0
    assert relative(first, second) > 1e-3
    assert relative(first_eta, second_eta) > 1e-3
    assert all(torch.equal(x, y) for x, y in zip(first_a0, both_a0))
    assert loss == pytest.approx(outer(outer.a0, outer.log_eta).item(), rel=1e-12)


def test_a_plain_write_keeps_no_graph():
    built, attachment = lively()
    a0 = {p: (a.clone().requires_grad_(), b) for p, (a, b) in attachment.state.items()}
    written, _ = write_steps(built, attachment, a0, tokens(), 2, torch.tensor(1.0))
    assert all(t.grad_fn is None and not t.requires_grad for p in written.values() for t in p)
    assert all(a.grad is None for a, _ in a0.values())
    with torch.no_grad():
        again, record = write_steps(built, attachment, a0, tokens(), 2, 1.0)
    assert same(again, written) and len(record.losses) == 2

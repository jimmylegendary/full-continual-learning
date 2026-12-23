"""붙이기, 빈 가지, 함수 보존, 떼기."""

from __future__ import annotations

import pytest
import torch

from fcl.model.fast.attach import attach, full_logits, function_preservation
from fcl.model.fast.write import write_steps
from tests.p1.test_fast_common import model, random_b, tokens, weights_sha256


@pytest.mark.parametrize("dtype", [torch.float32, torch.bfloat16])
def test_the_empty_branch_keeps_the_function_and_a_nonzero_b_does_not(dtype):
    built = model(dtype)
    plain = full_logits(built, tokens())
    attachment = attach(built)
    assert attachment.dtype == torch.float32
    assert {t.dtype for pair in attachment.state.values() for t in pair} == {torch.float32}
    assert all(a.any() and not b.any() for a, b in attachment.state.values())

    assert torch.equal(full_logits(built, tokens()), plain)
    assert function_preservation(built, attachment, tokens()) == (True, 0)

    state = attachment.state
    a, b = state[attachment.paths[0]]
    b = b.clone()
    b[0, 0] = 0.5
    attachment.use({**state, attachment.paths[0]: (a, b)})
    equal, different = function_preservation(built, attachment, tokens())
    assert not equal and different > 0
    assert not torch.equal(full_logits(built, tokens()), plain)

    attachment.reset()
    assert torch.equal(full_logits(built, tokens()), plain)


def test_a_bf16_base_adds_the_fp32_branch_in_bf16():
    built = model(torch.bfloat16)
    attachment = attach(built)
    attachment.use(random_b(attachment.state, 0.3))
    path = attachment.paths[1]
    a, b = attachment.state[path]
    module = built.get_submodule(path)
    z = torch.randn(1, 3, module.in_features, dtype=torch.bfloat16)
    expected = torch.nn.functional.linear(z, module.weight) + (z.float() @ a.T @ b.T).bfloat16()
    with torch.no_grad():
        output = module(z)
    assert output.dtype == torch.bfloat16
    assert torch.equal(output, expected)


def test_detaching_gives_back_the_original_model_and_leaves_no_gradient():
    built = model()  # parameter는 requires_grad인 채다
    assert all(parameter.requires_grad for parameter in built.parameters())
    before_weights = weights_sha256(built)
    before_logits = full_logits(built, tokens())
    names = [name for name, _ in built.named_modules()]

    attachment = attach(built)
    written, record = write_steps(built, attachment, attachment.state, tokens(), 3, 10.0)
    assert not record.diverged
    attachment.use(written)
    assert not torch.equal(full_logits(built, tokens()), before_logits)
    assert weights_sha256(built) == before_weights
    assert [name for name, _ in built.named_modules()] == names

    attachment.detach()
    attachment.detach()  # 두 번 불러도 된다
    assert weights_sha256(built) == before_weights
    assert torch.equal(full_logits(built, tokens()), before_logits)
    assert all(parameter.grad is None for parameter in built.parameters())
    with pytest.raises(ValueError, match="not attached"):
        function_preservation(built, attachment, tokens())


def test_a_model_takes_one_attachment_at_a_time():
    built = model()
    with attach(built):
        with pytest.raises(ValueError, match="already attached"):
            attach(built)
    with attach(built) as again:
        assert again.attached


def test_a_state_of_the_wrong_shape_is_refused():
    attachment = attach(model())
    state = attachment.state
    a, b = state[attachment.paths[0]]
    with pytest.raises(ValueError, match="shape"):
        attachment.use({**state, attachment.paths[0]: (a[:4], b)})
    with pytest.raises(ValueError, match="matrices"):
        attachment.use({attachment.paths[0]: (a, b)})

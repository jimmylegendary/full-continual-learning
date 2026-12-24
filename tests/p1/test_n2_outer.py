"""M6의 gradient와 목적 함수, M5의 일의 단위, 올리는 dtype. 무작위 초기화 소형 모델(M6은 fp64)로
한다(증거가 아니다).

2차 미분은 원래 목적함수의 중앙 차분과, 1차 근사는 안쪽 갱신량을 기준점의 값으로 고정한
함수의 중앙 차분과 견준다. 차분의 방향은 seed 0의 정규 난수를 단위 길이로 만든 것이고
간격은 1e-4다.
"""

from __future__ import annotations

import pytest
import torch
from torch.nn.attention import SDPBackend, sdpa_kernel

from experiments.p1.n2 import child, common, outer, parent
from experiments.p1.spk1.common import lm
from fcl.model.fast.attach import attach
from fcl.model.fast.write import write_steps
from tests.p1 import tiny_model
from tests.p1.test_fast_common import model, tokenizer

STEP = 1e-4


@pytest.fixture
def math_attention():
    """fp64 비교는 SDPA의 math backend로 한다(eager의 softmax는 fp32다)."""
    with sdpa_kernel(SDPBackend.MATH):
        yield


@pytest.fixture(scope="module")
def inputs():
    return common.fixed_inputs(common.allowed_ids(tokenizer()))


@pytest.fixture
def built(inputs):
    """(모델, 가지, A0, log step 크기, 에피소드)."""
    built_model = model(torch.float64, scale=4).requires_grad_(False)
    attachment = attach(built_model)
    a0, log_eta = outer.start_values(attachment)
    return built_model, attachment, a0, log_eta, outer.episode(inputs, 3)


def direction(a0) -> list[torch.Tensor]:
    generator = torch.Generator().manual_seed(0)
    found = [torch.randn(a.shape, generator=generator, dtype=a.dtype) for a in a0]
    length = torch.sqrt(sum((v**2).sum() for v in found))
    return [v / length for v in found]


def central(function, a0, towards) -> float:
    def at(sign):
        return float(function([a + sign * STEP * v for a, v in zip(a0, towards)]))

    return (at(1) - at(-1)) / (2 * STEP)


def along(gradients, towards) -> float:
    return float(sum((g * v).sum() for g, v in zip(gradients, towards)))


def test_the_episodes_are_896_and_384_tokens(inputs):
    big, small = outer.episode(inputs, 3), outer.episode(inputs, 1)
    assert (big.tokens, small.tokens) == (896, 384)
    assert [len(p) for p in big.pieces] == [256] * 3 and len(big.question) == 128
    assert len(big.general) == len(small.general) == 256


def test_second_order_matches_the_central_difference_of_the_objective(math_attention, built):
    net, attachment, a0, log_eta, one = built
    loss, grad_a0, grad_eta = outer.outer_gradients(
        net, attachment, a0, log_eta, one, first_order=False
    )

    def objective(changed):
        state = outer.written_state(
            net, attachment, outer.initial_state(attachment, changed), log_eta, one
        )
        return outer.objective(net, attachment, state, one)

    assert float(objective(a0)) == pytest.approx(loss, rel=1e-12)
    towards = direction(a0)
    analytic = along(grad_a0, towards)
    assert abs(analytic) > 1e-7
    assert central(objective, a0, towards) == pytest.approx(analytic, rel=1e-3)
    assert grad_eta.shape == log_eta.shape and grad_eta.abs().sum() > 0


def test_first_order_matches_the_central_difference_with_frozen_inner_updates(
    math_attention, built
):
    net, attachment, a0, log_eta, one = built
    loss, grad_a0, _ = outer.outer_gradients(net, attachment, a0, log_eta, one, first_order=True)
    start = outer.initial_state(attachment, a0)
    written = outer.written_state(net, attachment, start, log_eta, one)
    change = {path: (a - start[path][0], b - start[path][1]) for path, (a, b) in written.items()}

    def frozen(changed):
        state = {
            path: (a + change[path][0], start[path][1] + change[path][1])
            for path, a in zip(attachment.paths, changed)
        }
        return outer.objective(net, attachment, state, one)

    assert float(frozen(a0)) == pytest.approx(loss, rel=1e-12)
    towards = direction(a0)
    analytic = along(grad_a0, towards)
    assert abs(analytic) > 1e-7
    assert central(frozen, a0, towards) == pytest.approx(analytic, rel=1e-3)


def test_the_outer_objective_is_the_answer_ce_plus_the_kl_of_the_general_text(
    math_attention, built
):
    """8절: 질문 128 token의 마지막 8개 답 token의 CE에 일반 글 256 token의 KL(기반 ‖ 쓴 뒤)을
    무게 1로 더한다. 기대값은 여기서 logits로 따로 셈한다."""
    net, attachment, a0, log_eta, one = built
    assert (len(one.pieces), len(one.question), len(one.general)) == (3, 128, 256)
    attachment.reset()
    empty = attachment.state
    question, general = torch.tensor(one.question), torch.tensor(one.general)

    def logprobs(tokens):
        found = net(input_ids=tokens[None], use_cache=False).logits[0]
        return torch.log_softmax(found.double(), dim=-1)

    def by_hand(state) -> tuple[float, float]:
        """(답 CE, KL)."""
        with torch.no_grad():
            with attachment.bypassed():
                base = logprobs(general)
            with attachment.using(state):
                answers, written = logprobs(question), logprobs(general)
        # 위치 i의 답 token은 위치 i − 1의 분포로 맞힌다. 답은 위치 120 ~ 127(0부터)
        cross_entropy = -sum(float(answers[i - 1, question[i]]) for i in range(120, 128)) / 8
        kl = sum(float((base[i].exp() * (base[i] - written[i])).sum()) for i in range(256)) / 256
        return cross_entropy, kl

    # 크게 쓴 상태(B를 seed 0의 정규 난수로): KL 항이 답 CE의 1% 남짓이라 빼면 드러난다
    generator = torch.Generator().manual_seed(0)
    large = {
        path: (a, torch.randn(empty[path][1].shape, generator=generator, dtype=a.dtype))
        for path, a in zip(attachment.paths, a0)
    }
    cross_entropy, kl = by_hand(large)
    assert kl > 1e-2
    found = outer.objective(net, attachment, large, one)
    assert float(found) == pytest.approx(cross_entropy + 1.0 * kl, rel=1e-5)

    # 에피소드 그대로: 조각 3개를 3 step씩(step 크기 0.1) 한 가지에 쓴 뒤의 값
    state = {path: (a, torch.zeros_like(empty[path][1])) for path, a in zip(attachment.paths, a0)}
    for piece in one.pieces:
        state, record = write_steps(net, attachment, state, piece, 3, 0.1, clip_norm=1.0)
        assert not record.diverged and len(record.losses) == 3
    cross_entropy, kl = by_hand(state)
    loss, _, _ = outer.outer_gradients(net, attachment, a0, log_eta, one, first_order=True)
    assert loss == pytest.approx(cross_entropy + 1.0 * kl, rel=1e-5)


def test_one_outer_step_moves_only_a0_and_the_log_step_size(math_attention, built):
    net, attachment, a0, log_eta, one = built
    assert common.M6_INNER_STEP == 0.1 and common.M6_OUTER_LR == 0.001
    assert common.M6_KL_WEIGHT == 1.0
    assert torch.allclose(log_eta.exp(), torch.full_like(log_eta, 0.1))
    weights = [p.clone() for p in net.parameters()]
    _, grad_a0, grad_eta = outer.outer_gradients(
        net, attachment, a0, log_eta, one, first_order=False
    )
    new_a0, new_eta, _ = outer.outer_step(net, attachment, a0, log_eta, one, first_order=False)
    for old, new, grad in zip(a0, new_a0, grad_a0):
        assert torch.equal(new, old - 0.001 * grad)
    assert torch.equal(new_eta, log_eta - 0.001 * grad_eta)
    assert all(p.grad is None for p in net.parameters())
    assert all(torch.equal(p, q) for p, q in zip(net.parameters(), weights))
    assert all(torch.equal(outer.initial_state(attachment, a0)[path][1], torch.zeros_like(b))
               for path, (_, b) in attachment.state.items())  # fmt: skip


def test_the_two_methods_are_compared_with_one_attention_before_any_update(built, monkeypatch):
    net, attachment, _, _, one = built
    a0, log_eta = outer.start_values(attachment)
    real, given = outer.outer_gradients, []

    def spy(model_, attachment_, passed_a0, passed_eta, one_, *, first_order):
        given.append(([a.clone() for a in passed_a0], passed_eta.clone()))
        return real(model_, attachment_, passed_a0, passed_eta, one_, first_order=first_order)

    monkeypatch.setattr(outer, "outer_gradients", spy)
    with sdpa_kernel(SDPBackend.MATH):
        found = outer.compare(net, attachment, one)
    # gradient 호출은 둘뿐이고 둘 다 첫 바깥 갱신 전의 값을 받는다
    assert len(given) == 2
    for passed_a0, passed_eta in given:
        assert all(torch.equal(x, y) for x, y in zip(passed_a0, a0, strict=True))
        assert torch.equal(passed_eta, log_eta)
    start = {
        "a0_sha256": outer.values_sha256(a0),
        "log_eta_sha256": outer.values_sha256([log_eta]),
    }
    assert found["calls"] == [
        {"method": "first", "attention": "sdpa", **start},
        {"method": "second", "attention": "sdpa", **start},
    ]
    # hash는 값을 따른다
    assert outer.values_sha256([a0[0] + 1, *a0[1:]]) != start["a0_sha256"]
    assert outer.values_sha256([log_eta + 1]) != start["log_eta_sha256"]
    assert found["valid"] and found["relative_difference"] > 1e-3
    assert found["g1_norm"] > 0 and found["g2_norm"] > 0
    assert found["eta_first_norm"] > 0 and found["eta_second_norm"] > 0


def test_a_unit_of_the_parallel_item_is_twenty_single_generations(inputs, tmp_path):
    tiny_model.build(tmp_path / "tiny", 0)
    loaded = lm.load_base(tmp_path / "tiny")
    attachment = attach(loaded.model)
    counters = lm.Counters()
    child.unit(
        loaded,
        attachment,
        inputs["pieces"][:256],
        common.questions_of(inputs, 20),
        child._write_question_ids(20),
        counters,
    )
    found = counters.record()["judgement"]
    assert list(found) == ["main"]
    assert found["main"]["generate_calls"] == found["main"]["questions"] == 20  # 모두 batch 1
    assert found["main"]["new_tokens"] == 20 * 16
    # 단위가 끝나면 빈 가지다
    assert all(torch.equal(b, torch.zeros_like(b)) for _, b in attachment.state.values())


def test_a_unit_writes_the_piece_in_three_steps_before_it_reads(inputs, tmp_path):
    """7절: 256 token 조각을 3 step 쓰고 120 token 질문 20개를 읽는다. 쓰기 step마다 조각
    전체의 forward가 한 번이다."""
    tiny_model.build(tmp_path / "tiny", 0)
    loaded = lm.load_base(tmp_path / "tiny")
    attachment = attach(loaded.model)
    lengths = []
    loaded.model.register_forward_pre_hook(
        lambda module, args, kwargs: lengths.append(kwargs["input_ids"].shape[1]),
        with_kwargs=True,
    )
    child.unit(
        loaded,
        attachment,
        inputs["pieces"][:256],
        common.questions_of(inputs, 20),
        child._write_question_ids(20),
        lm.Counters(),
    )
    assert lengths[:3] == [256] * 3 and lengths.count(256) == 3
    assert lengths.count(120) == 20


@pytest.mark.parametrize(
    ("dtype", "expected"), [("fp32", torch.float32), ("bf16", torch.bfloat16)]
)
def test_the_base_is_loaded_in_the_dtype_of_the_item(dtype, expected, tmp_path):
    """5·6절: fp32와 bf16을 모두 잰다. bf16 행은 기반만 bf16이고 가지는 fp32다."""
    tiny_model.build(tmp_path / "tiny", 0)
    job = {
        **parent.item("m4", "tiny", dtype=dtype),
        "base_dir": str(tmp_path / "tiny"),
        "device": "cpu",
        "threads": torch.get_num_threads(),
    }
    loaded, _ = child.load(job, child.Report())
    assert {p.dtype for p in loaded.model.parameters()} == {expected}
    state = attach(loaded.model).state
    assert {tensor.dtype for pair in state.values() for tensor in pair} == {torch.float32}

"""low-rank 변화량의 시험. 모델은 **무작위 초기화 소형 모델**이다.

KV cache의 상한: 이 backend는 호출 사이에 cache를 남기지 않아 `kv_cache_tokens`가 늘 0이다.
`check_delta_drops_kv_cache`의 통과는 cache를 남기는 backend가 버린다는 증거가 아니다
(docs/22 C5의 「generate로 채워 0보다 큰지 먼저 확인」은 cache를 남기는 backend의 것이다).
"""

from __future__ import annotations

import pytest
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

from fcl.contracts.adapter import BackendSpec, LowRankDelta, check_delta_drops_kv_cache
from fcl.contracts.clock import SegmentClock
from fcl.contracts.errors import ContractError
from fcl.contracts.meter import MeterContext, MeterRecorder
from fcl.runtime.backend.loader import open_backend
from tests.p0 import tiny_model

TINY = "fcl-tests/random-init-tiny"
DOWN = "model.layers.0.mlp.down_proj"  # 64 → 32
QUERY = "model.layers.1.self_attn.q_proj"  # 32 → 32
CONTEXT, CANDIDATE = "Kade reports to", " Bo"


@pytest.fixture(scope="module")
def tiny_dir(tmp_path_factory):
    """무작위 초기화 소형 모델 폴더."""
    root = tmp_path_factory.mktemp("tiny-delta")
    tiny_model.build_tiny_tokenizer(tiny_model.default_corpus()[:400], root / "tokenizer", 700)
    return tiny_model.build_tiny_model(root / "tokenizer", root / "model", 5)


def open_tiny(tiny_dir, dtype="float32"):
    clock = SegmentClock("r1")
    clock.open("task", "in")
    rows: list[dict] = []
    meter = MeterRecorder(clock, rows.append, MeterContext(item_or_piece_id="q1"))
    backend = open_backend(BackendSpec(TINY, None, "cpu", dtype, 8192), meter, model_dir=tiny_dir)
    return backend, rows


@pytest.fixture
def backend(tiny_dir):
    return open_tiny(tiny_dir)[0]


def delta(path=DOWN, *, inputs=64, seed=0, rank=2, scale=1.0, dtype=torch.float32):
    generator = torch.Generator().manual_seed(seed)
    a = torch.randn(rank, inputs, generator=generator).mul(0.3).to(dtype).requires_grad_(True)
    b = torch.randn(32, rank, generator=generator).mul(0.3).to(dtype).requires_grad_(True)
    return LowRankDelta({path: (a, b)}, scale)


def score(backend) -> float:
    return backend.loglik(CONTEXT, [CANDIDATE])[0].ll_sum


def test_attaching_changes_the_output_and_detaching_restores_it_exactly(backend):
    before, generated_before = score(backend), backend.generate(CONTEXT, max_new_tokens=3)
    backend.attach_delta("d", delta())
    assert score(backend) != before
    changed = backend.generate(CONTEXT, max_new_tokens=3)
    assert changed.top_logprobs != generated_before.top_logprobs
    backend.detach_delta("d")
    assert score(backend) == before
    assert backend.generate(CONTEXT, max_new_tokens=3) == generated_before


def test_replacing_changes_the_output(backend):
    backend.attach_delta("d", delta(seed=0))
    first = score(backend)
    backend.replace_delta("d", delta(seed=1))
    second = score(backend)
    assert first != second
    backend.replace_delta("d", delta(seed=0))
    assert score(backend) == first


@pytest.mark.parametrize("scale", [1.0, -0.5])
def test_a_delta_is_the_low_rank_sum_added_to_the_weight(tiny_dir, scale):
    """따로 연 모델의 가중치에 scale·B·A를 더한 것과 점수가 같다(float32, 1e-5)."""
    backend, _ = open_tiny(tiny_dir)
    change = delta(scale=scale)
    a, b = change.factors[DOWN]
    backend.attach_delta("d", change)

    model = AutoModelForCausalLM.from_pretrained(tiny_dir, local_files_only=True).eval()
    tokenizer = AutoTokenizer.from_pretrained(tiny_dir, local_files_only=True)
    with torch.no_grad():
        model.get_submodule(DOWN).weight += scale * (b @ a)
    text = tokenizer.apply_chat_template(
        [{"role": "user", "content": CONTEXT}], tokenize=False, add_generation_prompt=True
    )
    context = tokenizer(text, add_special_tokens=False)["input_ids"]
    ids = tokenizer(CANDIDATE, add_special_tokens=False)["input_ids"]
    with torch.no_grad():
        logits = model(input_ids=torch.tensor([context + ids])).logits[0]
    logprobs = torch.log_softmax(logits, dim=-1)
    expected = sum(logprobs[len(context) - 1 + i, t].item() for i, t in enumerate(ids))
    assert score(backend) == pytest.approx(expected, abs=1e-5)


def test_the_cache_rule_of_the_contract_holds_and_no_cache_is_kept(backend):
    """상한은 모듈 문서에 있다: cache를 남기지 않는 backend라 저절로 성립하는 통과다."""
    check_delta_drops_kv_cache(backend, CONTEXT, CANDIDATE, delta(seed=0), delta(seed=1))
    assert backend.kv_cache_tokens == 0
    backend.generate(CONTEXT, max_new_tokens=4)
    assert backend.kv_cache_tokens == 0
    backend.drop_kv_cache()


def test_gradients_reach_the_factors_and_not_the_base(backend):
    change = delta()
    a, b = change.factors[DOWN]
    backend.attach_delta("d", change)
    with backend.autograd() as model:
        logits = model(input_ids=torch.tensor([[3, 4, 5]])).logits[0, -1]
        (-torch.log_softmax(logits, dim=-1)[0]).backward()
    assert a.grad.abs().sum() > 0 and b.grad.abs().sum() > 0
    assert [p.grad for p in model.parameters()] == [None] * len(list(model.parameters()))


def test_an_update_in_place_is_seen_by_the_next_call(backend):
    change = delta()
    a, _ = change.factors[DOWN]
    backend.attach_delta("d", change)
    first = score(backend)
    with torch.no_grad():
        a *= 2.0
    assert score(backend) != first


def test_two_names_add_up_and_detach_alone(backend):
    one, two = delta(seed=0), delta(QUERY, inputs=32, seed=1)
    plain = score(backend)
    backend.attach_delta("two", two)
    only_two = score(backend)
    backend.detach_delta("two")
    backend.attach_delta("one", one)
    only_one = score(backend)
    backend.attach_delta("two", two)
    both = score(backend)
    assert len({plain, only_one, only_two, both}) == 4
    backend.detach_delta("one")
    assert score(backend) == only_two
    backend.detach_delta("two")
    assert score(backend) == plain


def test_two_names_on_one_module_add_both_terms(backend):
    """같은 모듈에 같은 변화량 둘은 scale 2인 하나와 같다."""
    backend.attach_delta("one", delta(seed=0))
    backend.attach_delta("two", delta(seed=0))
    doubled = score(backend)
    backend.detach_delta("one")
    backend.detach_delta("two")
    backend.attach_delta("one", delta(seed=0, scale=2.0))
    assert score(backend) == pytest.approx(doubled, abs=1e-5)


def test_float32_factors_run_on_a_bfloat16_model(tiny_dir):
    backend, _ = open_tiny(tiny_dir, "bfloat16")
    before = score(backend)
    backend.attach_delta("d", delta())
    assert score(backend) != before
    backend.detach_delta("d")
    assert score(backend) == before


def bad(path, a_shape, b_shape, *, scale=1.0, a_dtype=torch.float32, device="cpu"):
    a = torch.zeros(a_shape, dtype=a_dtype, device=device)
    b = torch.zeros(b_shape, device=device)
    return LowRankDelta({path: (a, b)}, scale)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (bad("model.layers.9.mlp.down_proj", (2, 64), (32, 2)), "linear module"),
        (bad("model.embed_tokens", (2, 32), (32, 2)), "linear module"),
        (bad("model.layers.0.mlp", (2, 32), (32, 2)), "linear module"),
        (bad(DOWN, (2, 63), (32, 2)), "maps 64 to 32"),
        (bad(DOWN, (2, 64), (31, 2)), "maps 64 to 32"),
        (bad(DOWN, (2, 64), (32, 3)), "maps 64 to 32"),
        (bad(DOWN, (0, 64), (32, 0)), "maps 64 to 32"),
        (bad(DOWN, (64,), (32, 2)), "A is"),
        (bad(DOWN, (2, 64), (32, 2), a_dtype=torch.int64), "floating point"),
        (bad(DOWN, (2, 64), (32, 2), a_dtype=torch.float64), "floating point"),
        (bad(DOWN, (2, 64), (32, 2), device="meta"), "device"),
        (bad(DOWN, (2, 64), (32, 2), scale=float("nan")), "finite"),
        (bad(DOWN, (2, 64), (32, 2), scale=float("inf")), "finite"),
    ],
)
def test_a_delta_that_does_not_fit_is_refused_and_changes_nothing(backend, change, message):
    plain = score(backend)
    with pytest.raises(ContractError, match=message):
        backend.attach_delta("d", change)
    assert score(backend) == plain
    backend.attach_delta("d", delta())
    attached = score(backend)
    with pytest.raises(ContractError, match=message):
        backend.replace_delta("d", change)  # 거부하면 앞의 것이 남는다
    assert score(backend) == attached


def test_names_are_checked(backend):
    backend.attach_delta("d", delta())
    with pytest.raises(ContractError, match="already attached"):
        backend.attach_delta("d", delta(seed=1))
    for name in ("", None):
        with pytest.raises(ContractError, match="non-empty"):
            backend.attach_delta(name, delta())
    with pytest.raises(ContractError, match="no delta"):
        backend.replace_delta("other", delta())
    with pytest.raises(ContractError, match="no delta"):
        backend.detach_delta("other")
    backend.detach_delta("d")
    with pytest.raises(ContractError, match="no delta"):
        backend.detach_delta("d")


def test_no_delta_is_left_on_the_model_after_all_are_detached(backend):
    modules = dict(backend._model.named_modules())
    hooks = {name: len(m._forward_hooks) for name, m in modules.items()}
    backend.attach_delta("one", delta())
    backend.attach_delta("two", delta(QUERY, inputs=32))
    backend.detach_delta("one")
    backend.detach_delta("two")
    assert {name: len(m._forward_hooks) for name, m in modules.items()} == hooks

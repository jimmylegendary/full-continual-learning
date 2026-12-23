"""가지의 명세, 파라미터 수, A0, 내용 hash."""

from __future__ import annotations

import hashlib

import numpy
import pytest
import torch
from transformers import LlamaConfig, LlamaForCausalLM

from experiments.p1.spk1.common import ids
from fcl.model.fast.branch import (
    BranchSpec,
    a0_sha256,
    down_projections,
    init_branch,
    parameter_count,
    tensor_sha256,
)


@pytest.mark.parametrize(
    "key, heads, key_value_heads, expected", [("s135", 9, 3, 506_880), ("s360", 15, 5, 901_120)]
)
def test_parameter_count_from_the_shapes_alone(key, heads, key_value_heads, expected):
    base = ids.BASES[key]
    config = LlamaConfig(
        vocab_size=49152,
        hidden_size=base.hidden,
        intermediate_size=base.ffn,
        num_hidden_layers=base.layers,
        num_attention_heads=heads,
        num_key_value_heads=key_value_heads,
        tie_word_embeddings=True,
    )
    with torch.device("meta"):
        structure = LlamaForCausalLM(config)
    assert all(parameter.is_meta for parameter in structure.parameters())
    matrices = down_projections(structure)
    assert len(matrices) == base.layers
    assert {(m.in_dim, m.out_dim) for m in matrices} == {(base.ffn, base.hidden)}
    assert parameter_count(matrices, BranchSpec().rank) == expected


def twelve_layers():
    config = LlamaConfig(
        vocab_size=64,
        hidden_size=16,
        intermediate_size=24,
        num_hidden_layers=12,
        num_attention_heads=2,
        num_key_value_heads=1,
    )
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(0)
        return LlamaForCausalLM(config)


def test_a0_is_drawn_in_the_code_point_order_of_the_module_paths():
    matrices = down_projections(twelve_layers())
    assert [m.path for m in matrices] == [f"model.layers.{i}.mlp.down_proj" for i in range(12)]
    order = sorted(m.path for m in matrices)
    assert order.index("model.layers.10.mlp.down_proj") < order.index(
        "model.layers.2.mlp.down_proj"
    )
    state = init_branch(BranchSpec(), matrices, 7)

    rng = numpy.random.Generator(numpy.random.PCG64(7))
    for path in order:
        expected = rng.normal(0.0, 1.0 / numpy.sqrt(24), size=(8, 24)).astype(numpy.float32)
        assert torch.equal(state[path][0], torch.from_numpy(expected)), path
        assert state[path][1].shape == (16, 8) and not state[path][1].any()

    # 층 번호 순으로 뽑으면 다른 값이다.
    rng = numpy.random.Generator(numpy.random.PCG64(7))
    by_layer = {m.path: rng.normal(0.0, 1.0 / numpy.sqrt(24), size=(8, 24)) for m in matrices}
    second = "model.layers.2.mlp.down_proj"
    assert not numpy.array_equal(by_layer[second].astype(numpy.float32), state[second][0].numpy())


def test_a0_has_the_spread_of_one_over_sqrt_of_the_input_dimension():
    matrices = down_projections(twelve_layers())
    values = torch.cat([a.flatten() for a, _ in init_branch(BranchSpec(), matrices, 0).values()])
    assert abs(values.mean().item()) < 0.02
    assert values.std().item() == pytest.approx(24**-0.5, rel=0.1)


def test_the_a0_and_content_hashes_follow_the_seed_and_the_byte_order():
    matrices = down_projections(twelve_layers())
    state = init_branch(BranchSpec(), matrices, 3)
    assert a0_sha256(state) == a0_sha256(init_branch(BranchSpec(), matrices, 3))
    assert a0_sha256(state) != a0_sha256(init_branch(BranchSpec(), matrices, 4))

    a_bytes, both = hashlib.sha256(), hashlib.sha256()
    for path in sorted(state):
        a, b = (t.numpy().astype("<f4").tobytes() for t in state[path])
        a_bytes.update(a)
        both.update(a + b)
    assert a0_sha256(state) == a_bytes.hexdigest()
    assert tensor_sha256(state) == both.hexdigest()

    # A0의 sha256은 A만 본다. 내용 hash는 B도 본다.
    written = {path: (a, b + 1) for path, (a, b) in state.items()}
    assert a0_sha256(written) == a0_sha256(state)
    assert tensor_sha256(written) != tensor_sha256(state)


@pytest.mark.parametrize(
    "choice",
    [
        {"site": "every-5"},
        {"site": "seven-matrices"},
        {"rank": 4},
        {"rank": 16},
        {"write_method": "ol1-first"},
        {"write_method": "ol1-second"},
    ],
)
def test_other_sites_ranks_and_ol1_learning_belong_to_a_later_round(choice):
    with pytest.raises(NotImplementedError, match="뒤 라운드"):
        BranchSpec(**choice)


def test_the_spec_of_this_round():
    assert BranchSpec().label == ids.SITE_DOWN_ALL_R8

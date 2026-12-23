"""식별자, 쓰기 설정 hash, shard id. 기대값은 toy_world_spec.md 9.3절과 README.md 4.2절."""

from __future__ import annotations

import hashlib

import pytest

from experiments.p1.spk1.common import ids
from fcl.runtime.manifest import is_run_id

SPEC_WORLD = "toy1-main-2000"
SPEC_CONTEXT = "toy1-main-2000/c3"
SPEC_PIECE = "toy1-main-2000/c3/p2"
SPEC_FACT = "toy1-main-2000/c3/e07/cloak"
SPEC_QUESTION = "toy1-main-2000/c3/e07/cloak/diff"
SPEC_BRANCH = "toy1-main-2000/c3/s135/down-all-r8/w0123456789ab/k3/i0/v5"


def test_the_six_examples_of_the_identifier_table_are_built_and_read_back():
    assert ids.world_id("main", 2000) == SPEC_WORLD
    assert ids.parse_world_id(SPEC_WORLD) == ids.World("main", 2000)
    assert ids.context_id(SPEC_WORLD, 3) == SPEC_CONTEXT
    assert ids.parse_context_id(SPEC_CONTEXT) == (SPEC_WORLD, 3)
    assert ids.piece_id(SPEC_CONTEXT, 2) == SPEC_PIECE
    assert ids.parse_piece_id(SPEC_PIECE) == (SPEC_CONTEXT, 2)
    assert ids.fact_id(SPEC_CONTEXT, 7, "cloak") == SPEC_FACT
    assert ids.parse_fact_id(SPEC_FACT) == (SPEC_CONTEXT, 7, "cloak")
    assert ids.question_id(SPEC_FACT, "diff") == SPEC_QUESTION
    assert ids.parse_question_id(SPEC_QUESTION) == ids.Question(SPEC_CONTEXT, 7, "cloak", "diff")
    assert (
        ids.branch_id(SPEC_CONTEXT, "s135", "down-all-r8", "0123456789ab", 3, 0, "v5")
        == SPEC_BRANCH
    )
    assert ids.parse_branch_id(SPEC_BRANCH) == ids.Branch(
        SPEC_CONTEXT, "s135", "down-all-r8", "0123456789ab", 3, 0, "v5"
    )


def test_correction_piece_is_r1_and_two_hop_asks_a_person():
    assert ids.piece_id(SPEC_CONTEXT, 6) == "toy1-main-2000/c3/r1"
    assert ids.parse_piece_id("toy1-main-2000/c3/r1") == (SPEC_CONTEXT, 6)
    person = ids.person_id(SPEC_CONTEXT, 7)
    assert ids.question_id(person, "hop2") == "toy1-main-2000/c3/e07/hop2"
    assert ids.parse_question_id(f"{person}/hop2") == ids.Question(SPEC_CONTEXT, 7, None, "hop2")
    with pytest.raises(ValueError):
        ids.question_id(person, "diff")
    with pytest.raises(ValueError):
        ids.question_id(SPEC_FACT, "hop2")


def test_branch_reading_after_one_piece_and_the_hash_prefix():
    full = "0123456789ab" + "c" * 52
    built = ids.branch_id(SPEC_CONTEXT, "s360", "down-all-r8", full, 10, 2, "solo-p4")
    assert built == "toy1-main-2000/c3/s360/down-all-r8/w0123456789ab/k10/i2/solo-p4"
    assert ids.parse_branch_id(built).reading == "solo-p4"
    assert ids.bundle_id(SPEC_PIECE, "lamp") == "toy1-main-2000/c3/p2/lamp"


@pytest.mark.parametrize(
    "parser, text",
    [
        (ids.parse_world_id, "toy1-main-02000"),
        (ids.parse_world_id, "toy1-test-2000"),
        (ids.parse_context_id, "toy1-main-2000/c8"),
        (ids.parse_piece_id, "toy1-main-2000/c3/p6"),
        (ids.parse_fact_id, "toy1-main-2000/c3/e25/cloak"),
        (ids.parse_fact_id, "toy1-main-2000/c3/e7/cloak"),
        (ids.parse_question_id, "toy1-main-2000/c3/e07/cloak/hop2"),
        (ids.parse_question_id, SPEC_QUESTION + "\n"),
        (ids.parse_branch_id, SPEC_BRANCH.replace("/k3/", "/k0/")),
        (ids.parse_branch_id, SPEC_BRANCH.replace("/v5", "/v7")),
        (ids.parse_branch_id, SPEC_BRANCH.replace("0123456789ab", "0123456789AB")),
    ],
)
def test_text_that_no_builder_makes_is_not_read(parser, text):
    with pytest.raises(ValueError):
        parser(text)


def test_bases_are_the_registered_ones():
    small, large = ids.BASES["s135"], ids.BASES["s360"]
    assert (small.model_id, small.revision) == (
        "HuggingFaceTB/SmolLM2-135M-Instruct",
        "12fd25f77366fa6b3b4b768ec3050bf629380bac",
    )
    assert (large.model_id, large.revision) == (
        "HuggingFaceTB/SmolLM2-360M-Instruct",
        "a10cc1512eabd3dde888204e902eca88bddb4951",
    )
    assert (small.layers, small.hidden, small.ffn) == (30, 576, 1536)
    assert (large.layers, large.hidden, large.ffn) == (32, 960, 2560)
    # README.md 4.2절의 가지 파라미터 수(전 층 rank 8: 층마다 8 × (FFN 폭 + hidden)).
    assert small.layers * 8 * (small.ffn + small.hidden) == 506_880
    assert large.layers * 8 * (large.ffn + large.hidden) == 901_120
    with pytest.raises(ValueError):
        ids.base_for("s1700")


# --- 쓰기 설정 hash ------------------------------------------------------------

EXPECTED_SETTINGS = (
    '{"a0_rule":"x","augmentation":"none","dtype":"fp32","eta":0.1,"loss":"y",'
    '"norm_clip":1.0,"ol1_checkpoint_sha256":null,"write_method":"untrained"}'
)


def _settings(**overrides):
    settings = {
        "a0_rule": "x",
        "augmentation": "none",
        "dtype": "fp32",
        "eta": 0.1,
        "loss": "y",
        "norm_clip": 1.0,
        "ol1_checkpoint_sha256": None,
        "write_method": "untrained",
    }
    settings.update(overrides)
    return settings


def test_the_write_settings_hash_follows_the_eight_keys_and_the_serialization_rule():
    assert ids.write_settings_bytes(_settings()) == EXPECTED_SETTINGS.encode("utf-8")
    expected = hashlib.sha256(EXPECTED_SETTINGS.encode("utf-8")).hexdigest()
    assert ids.write_settings_hash(_settings()) == expected
    # 키의 순서는 hash를 바꾸지 않는다.
    assert ids.write_settings_hash(dict(reversed(list(_settings().items())))) == expected


def test_integers_for_eta_and_norm_clip_are_written_as_floats():
    text = ids.write_settings_bytes(_settings(eta=10, norm_clip=1)).decode()
    assert '"eta":10.0,' in text and '"norm_clip":1.0,' in text
    assert ids.write_settings_hash(_settings(eta=10)) == ids.write_settings_hash(
        _settings(eta=10.0)
    )


def test_the_two_fixed_strings_are_used_by_default():
    built = ids.write_settings(eta=0.3)
    assert built["a0_rule"] == "normal-std-inv-sqrt-in"
    assert built["loss"] == "next-token-ce-mean"
    assert set(built) == set(_settings())


@pytest.mark.parametrize("key", list(_settings()))
def test_a_missing_key_is_an_error(key):
    settings = _settings()
    del settings[key]
    with pytest.raises(ValueError, match=key):
        ids.write_settings_hash(settings)


def test_an_extra_key_is_an_error():
    with pytest.raises(ValueError, match="rank"):
        ids.write_settings_hash(_settings(rank=8))


@pytest.mark.parametrize(
    "overrides",
    [
        {"eta": 0},
        {"eta": -1.0},
        {"eta": float("nan")},
        {"eta": True},
        {"eta": "0.1"},
        {"eta": None},
        {"norm_clip": float("inf")},
        {"augmentation": "a"},
        {"write_method": "sgd"},
        {"ol1_checkpoint_sha256": "a" * 64},
        {"write_method": "ol1-first"},
        {"loss": ""},
    ],
)
def test_bad_write_settings_are_errors(overrides):
    with pytest.raises(ValueError):
        ids.write_settings_hash(_settings(**overrides))


def test_ol1_settings_have_no_eta_and_name_the_checkpoint():
    settings = _settings(write_method="ol1-second", eta=None, ol1_checkpoint_sha256="a" * 64)
    text = ids.write_settings_bytes(settings).decode()
    assert '"eta":null' in text and '"ol1_checkpoint_sha256":"' + "a" * 64 in text


# --- shard id ------------------------------------------------------------------


def _shards():
    main, cal = ids.world_id("main", 2000), ids.world_id("cal", 1000)
    return [
        ids.shard_id("s135", main, kind="write", k=3),
        ids.shard_id("s360", main, kind="write", k=3),
        ids.shard_id("s135", main, kind="write", k=10),
        ids.shard_id("s135", ids.world_id("main", 2001), kind="write", k=3),
        ids.shard_id("s135", main, kind="control"),
        ids.shard_id("s135", cal, kind="control"),
        ids.shard_id("s135", kind="general-text"),
        ids.shard_id("s360", kind="general-text"),
        *(
            ids.shard_id("s135", cal, kind="write", k=3, eta=eta)
            for eta in (0.1, 1, 0.00003, 10, 100, 0.3)
        ),
    ]


def test_shard_ids_are_distinct_run_ids_without_dots_or_slashes():
    shards = _shards()
    assert len(set(shards)) == len(shards)
    for shard in shards:
        assert is_run_id(shard), shard
        assert "." not in shard and "/" not in shard


def test_shard_ids_are_read_back():
    main, cal = "toy1-main-2000", "toy1-cal-1000"
    assert ids.parse_shard_id(ids.shard_id("s135", main, kind="write", k=3)) == ids.Shard(
        "s135", main, "write", 3, None
    )
    assert ids.parse_shard_id(ids.shard_id("s135", main, kind="control")) == ids.Shard(
        "s135", main, "control"
    )
    assert ids.parse_shard_id(ids.shard_id("s360", kind="general-text")) == ids.Shard(
        "s360", None, "general-text"
    )
    for eta in (0.1, 1.0, 0.00003, 10.0, 1000.0):
        shard = ids.parse_shard_id(ids.shard_id("s135", cal, kind="write", k=1, eta=eta))
        assert shard == ids.Shard("s135", cal, "write", 1, eta)


def test_eta_values_make_different_ids():
    cal = "toy1-cal-1000"
    texts = [ids.shard_id("s135", cal, kind="write", k=3, eta=eta) for eta in (0.1, 1, 0.00003)]
    assert texts == [
        "spk1_s135_toy1-cal-1000_write_k3_eta0p1",
        "spk1_s135_toy1-cal-1000_write_k3_eta1",
        "spk1_s135_toy1-cal-1000_write_k3_eta0p00003",
    ]


@pytest.mark.parametrize(
    "arguments",
    [
        {"world": "toy1-cal-1000", "kind": "write", "k": 3},
        {"world": "toy1-main-2000", "kind": "write", "k": 3, "eta": 0.1},
        {"world": "toy1-main-2000", "kind": "write"},
        {"world": "toy1-main-2000", "kind": "control", "k": 3},
        {"world": "toy1-train-3000", "kind": "control"},
        {"world": "toy1-main-2000", "kind": "general-text"},
        {"world": "toy1-main-2000", "kind": "other"},
    ],
)
def test_a_shard_that_no_run_has_is_an_error(arguments):
    world = arguments.pop("world")
    with pytest.raises(ValueError):
        ids.shard_id("s135", world, **arguments)


@pytest.mark.parametrize(
    "text",
    [
        "spk1_s135_toy1-cal-1000_write_k3_eta0p10",
        "spk1_s135_toy1-cal-1000_write_k3_eta1p0",
        "spk1_s135_toy1-main-2000_control.aborted-1",
        "spk1_s135_toy1-main-2000_write_k03",
        ".copy-abc",
    ],
)
def test_other_spellings_are_not_shard_ids(text):
    with pytest.raises(ValueError):
        ids.parse_shard_id(text)

"""P1의 분할 셋의 seed(docs/21-p1-melete-mvp.md 5.2절과 5.9절).

기대값의 seed와 쓰임은 손으로 적었다. 세계는 만들지 않으므로 이름, 문장 틀, 구조가 겹치는지는
여기서 보지 않는다.
"""

from __future__ import annotations

import dataclasses
import subprocess
import sys
from pathlib import Path

import pytest

from fcl.bench.data import splits
from fcl.bench.data.splits import SEED_RANGES, SeedRange, first_seeds
from fcl.contracts.errors import BAD_REQUEST, LEDGER_MISMATCH, SEAL_INVALID
from fcl.model.data_ext.partitions import (
    PARTITIONS,
    Partition,
    check_disjoint,
    partition,
    partition_of,
    render,
    seeds,
)
from fcl.model.data_ext.worlds import make_world
from tests.p1.contract.test_clocks import refused

ROOT = Path(__file__).resolve().parents[3]

DEV_A = (1000000, 1000001, 1000002, 1000003, 1000004, 1000005, 1000006, 1000007, 1000008, 1000009)
DEV_B = (2000000, 2000001, 2000002, 2000003, 2000004, 2000005, 2000006, 2000007, 2000008, 2000009)
USES = {
    "train": "OL-1과 적응 arm의 에피소드, 일반 증강의 학습",
    "dev-A": "임계 보정, lr·checkpoint 선택, 천장 gate, 바닥 점검",
    "dev-B": (
        "최종 후보 비교, 세계 수와 seed 수를 정하는 분산, "
        "「같은 노출을 받은 가장 강한 Transformer arm」의 고정"
    ),
}

# --- 값 -----------------------------------------------------------------------------


def test_the_seeds_of_each_partition():
    assert seeds("dev-A") == DEV_A
    assert seeds("dev-B") == DEV_B
    assert seeds("dev-A", 1) == (1000000,)
    assert seeds("dev-B", 10) == DEV_B
    assert seeds("train", 3) == (0, 1, 2)


def test_train_may_take_its_whole_band():
    whole = seeds("train", 1000000)
    assert (len(whole), whole[0], whole[-1]) == (1000000, 0, 999999)


def test_the_table_has_three_partitions():
    assert dict(PARTITIONS) == {
        "train": Partition("train", "train", "train", 0, None, USES["train"]),
        "dev-A": Partition("dev-A", "dev", "dev-A", 1000000, 10, USES["dev-A"]),
        "dev-B": Partition("dev-B", "dev", "dev-B", 2000000, 10, USES["dev-B"]),
    }
    assert [partition(name).name for name in USES] == ["train", "dev-A", "dev-B"]


def test_the_table_cannot_be_changed():
    with pytest.raises(TypeError):
        PARTITIONS["dev-C"] = PARTITIONS["dev-B"]
    with pytest.raises(dataclasses.FrozenInstanceError):
        PARTITIONS["dev-A"].count = 11


# --- 거부 ---------------------------------------------------------------------------


def test_sealed_is_refused():
    with refused(SEAL_INVALID, "sealed"):
        partition("sealed")
    with refused(SEAL_INVALID, "sealed"):
        seeds("sealed", 1)


@pytest.mark.parametrize("name", ["dev", "dev-C", "Dev-A", "", None, 1, ["dev-A"]])
def test_an_unknown_name_is_refused(name):
    with refused(BAD_REQUEST, "partition"):
        partition(name)
    with refused(BAD_REQUEST, "partition"):
        seeds(name, 1)


def test_train_needs_a_count():
    with refused(BAD_REQUEST, "train", "count"):
        seeds("train")


@pytest.mark.parametrize("count", [0, -1, 1000001, True, 1.0, "3"])
def test_a_wrong_train_count_is_refused(count):
    with refused(BAD_REQUEST, "train", "count"):
        seeds("train", count)


@pytest.mark.parametrize("name", ["dev-A", "dev-B"])
@pytest.mark.parametrize("count", [0, 11, -1, True, 1.0, "3"])
def test_a_wrong_dev_count_is_refused(name, count):
    with refused(BAD_REQUEST, name, "count"):
        seeds(name, count)


# --- seed에서 분할로 ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("seed", "name"),
    [
        (0, "train"),
        (999999, "train"),
        (1000000, "dev-A"),
        (1000009, "dev-A"),
        (2000000, "dev-B"),
        (2000009, "dev-B"),
    ],
)
def test_the_partition_of_a_seed(seed, name):
    assert partition_of(seed) == name


@pytest.mark.parametrize(
    ("seed", "band"),
    [(1000010, "dev-A"), (1999999, "dev-A"), (2000010, "dev-B"), (2999999, "dev-B")],
)
def test_a_dev_seed_outside_the_ten_is_refused(seed, band):
    with refused(BAD_REQUEST, str(seed), f"in the {band} band", "not in a P1 partition"):
        partition_of(seed)


@pytest.mark.parametrize("seed", [3000000, -1, True, 1000000.0, "1000000", None])
def test_a_seed_of_no_band_is_refused(seed):
    with refused(BAD_REQUEST, "seed"):
        partition_of(seed)


# --- 시험대와의 이음 --------------------------------------------------------------------


def test_the_dev_partitions_are_the_first_ten_of_each_band():
    assert first_seeds("dev", 10) == seeds("dev-A")
    assert first_seeds("dev", 10, "dev-B") == seeds("dev-B")


def test_the_dev_seeds_the_test_bed_already_uses_are_all_dev_a():
    """사전 점검의 다섯과 기반 실측의 열. 두 스크립트에서 손으로 읽은 값이다."""
    preflight = (1000000, 1000001, 1000002, 1000003, 1000004)
    base_spike = (
        1000000, 1000001, 1000002, 1000003, 1000004,
        1000005, 1000006, 1000007, 1000008, 1000009,
    )  # fmt: skip
    for seed in preflight + base_spike:
        assert partition_of(seed) == "dev-A"
        assert seed in seeds("dev-A")
        assert seed not in seeds("dev-B")


# --- 겹침 ---------------------------------------------------------------------------


def _table(name, **changes):
    return {**PARTITIONS, name: dataclasses.replace(PARTITIONS[name], **changes)}


def _ranges(dev_a=(1000000, 1999999), dev_b=(2000000, 2999999), sealed=()):
    return {
        "train": (SeedRange("train", 0, 999999),),
        "dev": (SeedRange("dev-A", *dev_a), SeedRange("dev-B", *dev_b)),
        "sealed": tuple(SeedRange("sealed", *span) for span in sealed),
    }


def test_the_partitions_fit_the_test_bed():
    assert check_disjoint() is None
    assert _ranges() == dict(SEED_RANGES)
    assert check_disjoint(PARTITIONS, _ranges()) is None


def test_a_sealed_band_away_from_the_partitions_is_accepted():
    assert check_disjoint(PARTITIONS, _ranges(sealed=[(3000000, 3000100)])) is None


@pytest.mark.parametrize(
    ("partitions", "ranges", "words"),
    [
        pytest.param(
            _table("dev-B", first=1000005),
            _ranges(dev_b=(1000005, 2999999)),
            ("dev-A", "dev-B", "overlap"),
            id="both-tables-move-dev-b-into-dev-a",
        ),
        pytest.param(_table("dev-A", split="train"), _ranges(), ("dev-A",), id="split"),
        pytest.param(_table("dev-B", band="dev-C"), _ranges(), ("dev-B",), id="band"),
        pytest.param(
            _table("dev-A", first=1000001), _ranges(), ("dev-A", "starts at 1000000"),
            id="first-after-band-start",
        ),
        pytest.param(PARTITIONS, _ranges(dev_a=(1000001, 1999999)), ("dev-A",), id="band-start"),
        pytest.param(PARTITIONS, _ranges(dev_b=(2000000, 2000005)), ("dev-B",), id="band-end"),
        pytest.param(
            PARTITIONS,
            _ranges(sealed=[(2000005, 2000020)]),
            ("dev-B", "sealed", "overlap"),
            id="sealed",
        ),
        pytest.param(_table("dev-A", count=0), _ranges(), ("dev-A",), id="empty"),
    ],
)
def test_a_table_that_does_not_fit_is_refused(partitions, ranges, words):
    with refused(LEDGER_MISMATCH, *words):
        check_disjoint(partitions, ranges)


def test_a_band_extended_past_the_test_bed_is_refused():
    with refused(LEDGER_MISMATCH, "train", "1000000"):
        check_disjoint({"train": PARTITIONS["train"]}, {
            **_ranges(), "train": (SeedRange("train", 0, 1000000),),
        })


def test_a_band_shadowed_inside_its_range_is_refused(monkeypatch):
    names = {"dev-A": PARTITIONS["dev-A"]}
    shadowed = {**_ranges(), "dev": (SeedRange("other", 1000004, 1000004), *SEED_RANGES["dev"])}
    with refused(LEDGER_MISMATCH, "dev-A", "1000004", "other"):
        check_disjoint(names, shadowed)

    monkeypatch.setattr(splits, "SEED_RANGES", shadowed)
    with refused(LEDGER_MISMATCH, "dev-A", "1000004", "other"):
        check_disjoint(names, _ranges())


@pytest.mark.parametrize(
    ("partitions", "ranges", "reason"),
    [
        pytest.param(None, _ranges(), "partitions", id="not-a-partition-mapping"),
        pytest.param({}, None, "ranges", id="not-a-range-mapping"),
        pytest.param({"other": PARTITIONS["dev-A"]}, _ranges(), "name", id="key-does-not-name-partition"),
        pytest.param(
            {"dev-A": dataclasses.replace(PARTITIONS["dev-A"], name="dev-B")},
            _ranges(), "name", id="partition-name-does-not-match-key",
        ),
        pytest.param(
            {"dev-A": dataclasses.replace(PARTITIONS["dev-A"], first=1000000.0)},
            _ranges(), "first", id="float-first",
        ),
        pytest.param(
            {"dev-A": dataclasses.replace(PARTITIONS["dev-A"], count=True)},
            _ranges(), "count", id="bool-count",
        ),
        pytest.param({"dev-A": None}, _ranges(), "partition", id="not-a-partition-value"),
    ],
)
def test_check_disjoint_refuses_malformed_mappings(partitions, ranges, reason):
    with refused(BAD_REQUEST, reason):
        check_disjoint(partitions, ranges)


@pytest.mark.parametrize(
    "part",
    [
        Partition("dev-A", "dev", "dev-A", 10 ** 5000, 10, USES["dev-A"]),
        Partition("dev-A", "dev", "dev-A", 1000000, 10 ** 5000, USES["dev-A"]),
    ],
    ids=["huge-first", "huge-count"],
)
def test_check_disjoint_refuses_oversized_integers_safely(part):
    with refused(LEDGER_MISMATCH):
        check_disjoint({"dev-A": part}, _ranges())


def test_partition_seed_and_count_errors_are_safe_for_oversized_integers():
    huge = 10 ** 5000
    with refused(BAD_REQUEST, "seed"):
        partition_of(huge)
    with refused(BAD_REQUEST, "count"):
        seeds("train", huge)


def test_make_world_refuses_an_oversized_seed_without_creating_a_folder(counter, tmp_path):
    with refused(BAD_REQUEST, "seed"):
        make_world("dev-A", 10 ** 5000, counter, tmp_path / "world")
    assert not (tmp_path / "world").exists()


# --- 평문 ---------------------------------------------------------------------------


def test_the_text_has_the_values_and_the_rules():
    text = render()
    for first, last in ((0, 999999), (1000000, 1000009), (2000000, 2000009)):
        assert f"첫 seed {first}, 끝 seed {last}" in text
    for use in USES.values():
        assert f"쓰임: {use}\n" in text
    assert "시험대가 이미 쓰는 dev seed는 모두 dev-A 쪽이다" in text
    assert "이름 어휘와 문장 틀은 dev-A와 dev-B가 같은 묶음을 쓴다" in text
    assert text.endswith("\n") and not text.endswith("\n\n")
    assert "|" not in text and "<" not in text


def test_the_command_prints_the_same_text_without_heavy_modules():
    module = "fcl.model.data_ext.partitions"
    program = (
        "import runpy, sys; "
        f"runpy.run_module('{module}', run_name='__main__'); "
        "print([n for n in ('torch', 'transformers', 'numpy') if n in sys.modules])"
    )
    done = [
        subprocess.run([sys.executable, *args], cwd=ROOT, capture_output=True, check=True).stdout
        for args in (["-m", module], ["-c", program])
    ]
    assert done[0].decode("utf-8") == render()
    assert done[1].decode("utf-8") == render() + "[]\n"


def test_the_package_does_not_import_its_modules():
    program = (
        "import sys, fcl.model.data_ext; print('fcl.model.data_ext.partitions' in sys.modules)"
    )
    done = subprocess.run(
        [sys.executable, "-c", program], cwd=ROOT, capture_output=True, text=True, check=True
    )
    assert done.stdout == "False\n"

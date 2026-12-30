"""분할의 seed 범위, 봉인, 분할 재료(docs/18 §3.6, data-spec §7.1).

sealed 세계는 만들지 않는다. 봉인 파일은 시험용 가짜이며 임시 폴더에 쓴다. tokenizer가 필요한
곳은 시험용 소형 tokenizer를 쓰고, 그 통과는 실제 tokenizer에서의 통과를 말하지 않는다.
"""

from __future__ import annotations

import hashlib
import json
from itertools import combinations

import pytest

from fcl.bench.data import names, splits
from fcl.contracts import files, seal
from fcl.contracts.canon import hash_obj
from fcl.contracts.errors import FormatError, SealError
from tests.p0.test_data_names import build_test_counter

_HASH_ZERO = "0" * 64


@pytest.fixture(scope="module")
def counter(tmp_path_factory):
    return build_test_counter(tmp_path_factory.mktemp("tokenizer"))


def _seal(folder, manifest=None):
    """시험용 봉인 파일과 그 manifest hash."""
    manifest = manifest or {"purpose": "test seal, not a real cohort"}
    digest = hash_obj(manifest)
    path = folder / "seal_manifest.json"
    record = {
        "schema_version": seal.SEAL_SCHEMA_VERSION,
        "manifest": manifest,
        "manifest_sha256": digest,
        "tag": "test/seal",
    }
    path.write_text(json.dumps(record), encoding="utf-8")
    return path, digest


def _derived(digest: str, index: int) -> int:
    """docs/18 §3.6의 식: SHA-256(manifest hash의 바이트 + 「sealed」 + i)의 앞 8바이트."""
    data = bytes.fromhex(digest) + b"sealed" + index.to_bytes(8, "big")
    return int.from_bytes(hashlib.sha256(data).digest()[:8], "big")


# --- seed 범위 ----------------------------------------------------------------------


def test_train_and_dev_ranges_are_disjoint():
    spans = [span for split in ("train", "dev") for span in splits.SEED_RANGES[split]]
    assert [span.name for span in spans] == ["train", "dev-A", "dev-B"]
    for first, second in combinations(spans, 2):
        assert first.last < second.first or second.last < first.first
    assert all(span.first <= span.last for span in spans)
    assert splits.SEED_RANGES["sealed"] == ()


def test_split_of_seed_and_check_seed():
    train, dev_a, dev_b = (
        splits.SEED_RANGES["train"][0],
        splits.SEED_RANGES["dev"][0],
        splits.SEED_RANGES["dev"][1],
    )
    assert splits.split_of_seed(train.first) == "train"
    assert splits.split_of_seed(train.last) == "train"
    assert splits.split_of_seed(dev_b.last) == "dev"
    assert splits.split_of_seed(dev_b.last + 1) is None
    assert splits.check_seed("dev", dev_a.first) == "dev-A"
    assert splits.check_seed("dev", dev_b.first) == "dev-B"
    with pytest.raises(ValueError):
        splits.check_seed("train", dev_a.first)
    with pytest.raises(ValueError):
        splits.check_seed("sealed", 0)


@pytest.mark.parametrize("seed", [True, False])
def test_check_seed_refuses_a_boolean(seed):
    """bool은 int라서 그냥 두면 True와 False가 train의 seed 1과 0으로 통과한다."""
    assert splits.check_seed("train", int(seed)) == "train"
    with pytest.raises(ValueError, match="integer"):
        splits.check_seed("train", seed)


def test_first_seeds_of_a_band():
    """값은 docs/18 §3.6의 범위에서 손으로 읽었다."""
    assert splits.first_seeds("dev", 5) == (1_000_000, 1_000_001, 1_000_002, 1_000_003, 1_000_004)
    assert splits.first_seeds("dev", 2, "dev-B") == (2_000_000, 2_000_001)
    assert splits.first_seeds("train", 3) == (0, 1, 2)
    for split, count, band in (
        ("sealed", 1, None), ("train", 1, "dev-A"), ("dev", 1, "train"), ("dev", 0, None),
        ("train", 1_000_001, None),
    ):  # fmt: skip
        with pytest.raises(ValueError):
            splits.first_seeds(split, count, band)


# --- 봉인 ---------------------------------------------------------------------------


def test_sealed_seed_comes_from_the_seal(tmp_path):
    path, digest = _seal(tmp_path)
    for index in (0, 1, 39):
        assert splits.sealed_seed(path, digest, index) == _derived(digest, index)


def test_sealed_seed_in_a_development_range_is_refused(tmp_path):
    path, digest = _seal(tmp_path)
    value = _derived(digest, 2)
    ranges = {"train": (), "dev": (splits.SeedRange("dev-A", value, value),), "sealed": ()}
    with pytest.raises(FormatError, match="dev"):
        splits.sealed_seed(path, digest, 2, ranges=ranges)
    assert splits.sealed_seed(path, digest, 3, ranges=ranges) == _derived(digest, 3)


def test_sealed_needs_the_expected_seal(tmp_path):
    path, digest = _seal(tmp_path)
    with pytest.raises(SealError):
        splits.sealed_seed(tmp_path / "missing.json", digest, 0)
    with pytest.raises(SealError):
        splits.sealed_seed(path, _HASH_ZERO, 0)
    with pytest.raises(SealError):
        splits.load_split("sealed")
    with pytest.raises(SealError):
        splits.load_split("sealed", seal_path=tmp_path / "missing.json", expected_hash=digest)
    with pytest.raises(SealError):
        splits.load_split("sealed", seal_path=path, expected_hash=_HASH_ZERO)
    materials = splits.load_split("sealed", seal_path=path, expected_hash=digest)
    assert materials.seal_sha256 == digest
    assert materials.seed_ranges == ()
    assert materials.families == ("F1", "F2", "F3")


def test_only_sealed_takes_a_seal(tmp_path):
    path, digest = _seal(tmp_path)
    with pytest.raises(ValueError):
        splits.load_split("dev", seal_path=path, expected_hash=digest)


# --- 분할 재료 ----------------------------------------------------------------------


def test_f3_is_never_train():
    with pytest.raises(FormatError):
        splits.load_split("train", families=("F1", "F3"))
    assert splits.load_split("train").families == ("F1", "F2")
    assert splits.load_split("dev").families == ("F1", "F2", "F3")
    with pytest.raises(ValueError):
        splits.load_split("dev", families=("F4",))
    with pytest.raises(ValueError):
        splits.load_split("dev", families=())
    with pytest.raises(ValueError):
        splits.load_split("test")


def test_both_dev_bands_share_names_and_templates(counter):
    materials = splits.load_split("dev")
    dev_a, dev_b = splits.SEED_RANGES["dev"]
    first = materials.name_provider(dev_a.first, counter)
    second = materials.name_provider(dev_b.first, counter)
    assert first.inventory == second.inventory == names.INVENTORY["dev"] == materials.syllables
    assert [first.person() for _ in range(5)] != [second.person() for _ in range(5)]
    assert materials.bank is splits.load_split("dev").bank


def test_name_provider_refuses_another_splits_seed(tmp_path, counter):
    with pytest.raises(ValueError):
        splits.load_split("train").name_provider(splits.SEED_RANGES["dev"][0].first, counter)
    path, digest = _seal(tmp_path)
    sealed = splits.load_split("sealed", seal_path=path, expected_hash=digest)
    with pytest.raises(ValueError):
        sealed.name_provider(0, counter)
    assert sealed.name_provider(_derived(digest, 0), counter).split == "sealed"


@pytest.mark.parametrize("split", ["train", "dev", "sealed"])
def test_split_materials_record_passes_the_contract(split, tmp_path, counter):
    if split == "sealed":
        path, digest = _seal(tmp_path)
        materials = splits.load_split(split, seal_path=path, expected_hash=digest)
        seed = _derived(digest, 0)
    else:
        materials = splits.load_split(split)
        seed = materials.seed_ranges[0].first
    provider = materials.name_provider(seed, counter)
    provider.person(), provider.place(), provider.thing(), provider.verb()
    record = materials.record(provider.names, {"world": [_HASH_ZERO], "context": []})
    target = tmp_path / "split_materials.json"
    files.write_split_materials(target, record)
    assert files.read_split_materials(target) == record
    ranges = [item["name"] for item in record["seed_ranges"]]
    assert ranges == {"train": ["train"], "dev": ["dev-A", "dev-B"], "sealed": []}[split]
    assert record["statement_bank_sha256"] == materials.bank.statement_bank_sha256()
    assert record["families"] == (["F1", "F2"] if split == "train" else ["F1", "F2", "F3"])


def test_the_contract_refuses_a_sealed_range(tmp_path):
    path, digest = _seal(tmp_path)
    materials = splits.load_split("sealed", seal_path=path, expected_hash=digest)
    empty = {kind: [] for kind in names.KINDS}
    record = materials.record(empty, {"world": [], "context": []})
    record["seed_ranges"] = [{"name": "sealed", "first": 0, "last": 1}]
    with pytest.raises(FormatError):
        files.write_split_materials(tmp_path / "x.json", record)

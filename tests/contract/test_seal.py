"""봉인 파일의 확인과 sealed seed."""

from __future__ import annotations

import json

import pytest

from fcl.contracts import seal
from fcl.contracts.canon import hash_obj
from fcl.contracts.errors import SEAL_INVALID, SealError

BODY = {"gate_id": "gate-S", "worlds": 16, "alpha": 0.05}
BODY_SHA256 = hash_obj({"gate_id": "gate-S", "worlds": "16", "alpha": "0.05"})


def _write(tmp_path, **changes):
    record = {
        "schema_version": "fcl.seal-manifest/v0",
        "manifest": BODY,
        "manifest_sha256": BODY_SHA256,
        "tag": "p0-seal-1",
        **changes,
    }
    record = {key: value for key, value in record.items() if value is not ...}
    path = tmp_path / seal.SEAL_NAME
    path.write_text(json.dumps(record), encoding="utf-8")
    return path


def _refused(path, expected=BODY_SHA256):
    with pytest.raises(SealError) as caught:
        seal.verify_seal(path, expected)
    assert caught.value.code == SEAL_INVALID


def test_a_complete_seal_is_accepted(tmp_path):
    path = _write(tmp_path)
    expected = seal.Seal(BODY, BODY_SHA256, "p0-seal-1")
    assert seal.load_seal(path) == expected
    assert seal.verify_seal(path, BODY_SHA256) == expected


def test_a_missing_file_is_refused(tmp_path):
    _refused(tmp_path / seal.SEAL_NAME)


@pytest.mark.parametrize("field", ["manifest_sha256", "tag"])
@pytest.mark.parametrize("value", [..., "", None], ids=["missing", "empty", "null"])
def test_a_seal_without_hash_or_tag_is_refused(tmp_path, field, value):
    _refused(_write(tmp_path, **{field: value}))


def test_a_changed_body_is_refused(tmp_path):
    _refused(_write(tmp_path, manifest={**BODY, "worlds": 17}))


def test_another_seal_than_the_expected_one_is_refused(tmp_path):
    body = {**BODY, "worlds": 17}
    path = _write(tmp_path, manifest=body, manifest_sha256=hash_obj(body))
    seal.load_seal(path)  # 그 자체로는 온전한 봉인이다
    _refused(path)


@pytest.mark.parametrize("expected", ["", None, "0" * 64])
def test_an_expected_hash_that_does_not_match_is_refused(tmp_path, expected):
    _refused(_write(tmp_path), expected)


def test_a_broken_file_is_refused(tmp_path):
    path = _write(tmp_path)
    path.write_text("{", encoding="utf-8")
    _refused(path)
    _refused(_write(tmp_path, extra=1))


def test_a_number_that_would_be_rounded_into_the_sealed_one_is_refused(tmp_path):
    # {"seed":"9007199254740992"}의 sha256을 따로 계산한 값
    digest = "fdd106011db4e56c151475830ec0e12ac237ad617c4720212e270cd1ca7e089c"
    body = {"seed": 9007199254740992}
    path = _write(tmp_path, manifest=body, manifest_sha256=digest)
    assert seal.verify_seal(path, digest).manifest == body
    text = path.read_text(encoding="utf-8")
    assert text.count("9007199254740992") == 1
    for number in ("9007199254740993.0", "9007199254740993"):
        path.write_text(text.replace("9007199254740992", number), encoding="utf-8")
        _refused(path, digest)


SEAL_HASH = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


@pytest.mark.parametrize(
    ("index", "seed"),
    [
        (0, 4519801891410857235),
        (1, 1420179400446679990),
        (4294967296, 14022794631693449305),
    ],
)
def test_sealed_seed(index, seed):
    assert seal.derive_sealed_seed(SEAL_HASH, index) == seed


@pytest.mark.parametrize(
    ("seal_hash", "index"),
    [("", 0), (None, 0), (SEAL_HASH[:-1], 0), (SEAL_HASH.upper(), 0), (SEAL_HASH + "\n", 0),
     (SEAL_HASH, -1), (SEAL_HASH, 2**64), (SEAL_HASH, True), (SEAL_HASH, 1.0)],
)  # fmt: skip
def test_sealed_seed_refuses_other_inputs(seal_hash, index):
    with pytest.raises(SealError):
        seal.derive_sealed_seed(seal_hash, index)

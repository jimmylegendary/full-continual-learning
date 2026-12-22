"""정규 JSON, hash, root ID, 오류 코드."""

from __future__ import annotations

import hashlib

import pytest

from fcl.contracts import canon, errors
from fcl.contracts.errors import ContractError, FormatError, SealError

FIXED = {"é": 1e-7, "b": '가 "x"', "a": [1, 0.25, -3, None, True]}
FIXED_BYTES = '{"a":["1","0.25","-3",null,true],"b":"가 \\"x\\"","é":"0.0000001"}'.encode()
# 셸의 sha256sum으로 따로 계산한 값
FIXED_SHA256 = "0bffc519a4108138a731adc3c56e95bb0e918137c954e07a92a62090a1f54ba1"


def test_canonical_json_of_a_fixed_input():
    assert canon.canonical_json(FIXED) == FIXED_BYTES
    assert canon.hash_obj(FIXED) == FIXED_SHA256
    assert canon.sha256_hex(FIXED_BYTES) == FIXED_SHA256


def test_key_order_does_not_change_the_hash():
    reordered = {"a": FIXED["a"], "b": FIXED["b"], "é": FIXED["é"]}
    assert list(reordered) != list(FIXED)
    assert canon.hash_obj(reordered) == FIXED_SHA256
    assert canon.canonical_json({"b": {"d": "x", "c": "y"}, "a": []}) == (
        b'{"a":[],"b":{"c":"y","d":"x"}}'
    )


@pytest.mark.parametrize(
    ("number", "text"),
    [
        (0, "0"),
        (-0.0, "0"),
        (2, "2"),
        (2.0, "2"),
        (0.85, "0.85"),
        (100, "100"),
        (100.0, "100"),
        (1e21, "1000000000000000000000"),
        (1.5e-9, "0.0000000015"),
        (2**64 - 1, "18446744073709551615"),
    ],
)
def test_numbers_are_decimal_strings(number, text):
    assert canon.canonical_json(number) == f'"{text}"'.encode()


def test_booleans_are_not_numbers():
    assert canon.canonical_json([True, False, 1, 0]) == b'[true,false,"1","0"]'


@pytest.mark.parametrize(
    "value", [float("nan"), float("inf"), {1: "x"}, {"x": b"bytes"}, {"x"}, "\ud800"]
)
def test_values_without_a_canonical_form_are_refused(value):
    with pytest.raises(FormatError):
        canon.canonical_json(value)


def test_sha256_file(tmp_path):
    path = tmp_path / "data"
    path.write_bytes(b"abc" * 1000)
    assert canon.sha256_file(path) == hashlib.sha256(b"abc" * 1000).hexdigest()


def test_root_id():
    text = "[Day 2] Vell hall."
    # sha256sum으로 {"piece_id":...,"text":...}를 따로 계산한 값
    expected = "747eeb5909ade31a7d5c963cb6c37be0243dd550a53cb0b5644da37e93382289"
    assert canon.root_id("p_4be1c0", text) == expected
    assert canon.root_id("p_4be1c0", text) == expected
    without_id = "1856708e1690ed72d3bfc27f3dfbd4c68f2a684d310b7cfe806da23cbc7d3c2d"
    assert canon.root_id(None, text) == without_id
    assert canon.root_id("p_000000", text) not in (expected, without_id)
    assert canon.root_id("p_4be1c0", text + " ") != expected


def test_file_json_keeps_numbers_and_is_deterministic():
    data = canon.json_bytes({"b": 1, "a": 0.25, "c": "가"})
    assert data == '{"a":0.25,"b":1,"c":"가"}'.encode()
    assert canon.parse_json(data) == {"a": 0.25, "b": 1, "c": "가"}


@pytest.mark.parametrize("data", [b'{"a":1,"a":2}', b"NaN", b"[Infinity]", b"{", b"\xff", b""])
def test_file_json_refuses_ambiguous_input(data):
    with pytest.raises(FormatError):
        canon.parse_json(data)


def test_schema_errors_do_not_carry_the_refused_value():
    validator = canon.compile_schema(canon.closed_object({"n": {"type": "integer"}}))
    canon.check_record({"n": 1}, validator, "record")
    for record in ({"n": "froze"}, {"n": 1, "gold": "froze"}, {"n": 1.0}, {"n": True}, {}, []):
        with pytest.raises(FormatError) as caught:
            canon.check_record(record, validator, "record")
        assert "froze" not in str(caught.value)


def test_patterns_match_the_whole_string():
    validator = canon.compile_schema(canon.pattern("[a-z]+"))
    canon.check_record("abc", validator, "word")
    for text in ("abc\n", "abc1", ""):
        with pytest.raises(FormatError):
            canon.check_record(text, validator, "word")


def test_error_codes():
    assert set(errors.ERROR_CODES) == {
        "UNSUPPORTED_OP", "GROUP_NOT_AVAILABLE", "ARM_NOT_AVAILABLE", "FEED_NOT_CLOSED",
        "FEED_CLOSED", "REVISION_MISMATCH", "STATE_MUTATED", "STATE_LOCKED", "BUDGET_EXCEEDED",
        "LEDGER_MISMATCH", "CLOCK_MISMATCH", "SEAL_INVALID", "BAD_REQUEST", "INTERNAL",
    }  # fmt: skip
    assert all(getattr(errors, code) == code for code in errors.ERROR_CODES)
    assert ContractError(errors.FEED_CLOSED, "why").code == "FEED_CLOSED"
    assert FormatError("why").code == "BAD_REQUEST"
    assert SealError("why").code == "SEAL_INVALID"
    with pytest.raises(ValueError):
        ContractError("NO_SUCH_CODE", "why")

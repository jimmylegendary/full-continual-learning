"""정규 JSON, hash, root ID, 오류 코드."""

from __future__ import annotations

import hashlib
import json
import math
import random
import struct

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
        (1.0, "1"),
        (1e21, "1000000000000000000000"),
        (1e22, "10000000000000000000000"),
        (10**30, "1" + "0" * 30),
        (1.5e-9, "0.0000000015"),
        (2**64 - 1, "18446744073709551615"),
    ],
)
def test_numbers_are_decimal_strings(number, text):
    assert canon.canonical_json(number) == f'"{text}"'.encode()


@pytest.mark.parametrize("value", [float(1000000000000000128), float(2**60), 1e23, 1e30, -1e30])
def test_integral_floats_that_their_shortest_form_misstates_are_refused(value):
    """가장 짧은 표기의 십진 값이 실제 값과 다르다. 큰 정수는 정수로 넘긴다."""
    for obj in (value, {"seeds": [value]}):
        with pytest.raises(FormatError):
            canon.canonical_json(obj)
    canon.canonical_json(int(value))


def test_booleans_are_not_numbers():
    assert canon.canonical_json([True, False, 1, 0]) == b'[true,false,"1","0"]'
    assert canon.canonical_json(True) != canon.canonical_json(1)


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


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("0", 0),
        ("-7", -7),
        ("9007199254740993", 2**53 + 1),
        ("18446744073709551615", 2**64 - 1),
        ("1" + "0" * 30, 10**30),
        ("0.1", 0.1),
        ("0.10", 0.1),
        ("1e-1", 0.1),
        ("2.0", 2.0),
        ("0e5", 0.0),
        ("1e22", 1e22),
        ("9007199254740992.0", 9007199254740992.0),
    ],
)
def test_numbers_are_read_without_loss(text, value):
    found = canon.parse_json(text.encode())
    assert type(found) is type(value) and found == value


def test_integers_beyond_the_digit_limit_of_python_are_read_exactly():
    text = "1" + "0" * 5000  # int(글)과 str(정수)의 기본 한도는 4300자리다
    value = canon.parse_json(text.encode())
    assert type(value) is int and (value == 10**5000) is True
    assert (canon.canonical_json(value) == f'"{text}"'.encode()) is True


@pytest.mark.parametrize(
    "text",
    [
        # 유한하지 않게 읽힌다
        "1e400", "-1e400", "1e1000000000",
        # 읽은 double의 가장 짧은 표기와 십진 값이 다르다
        "9007199254740993.0", "1e-400", "0.1000000000000000055511151231257827",
        "1e-99999999999999999999",
        # 가장 짧은 표기지만 double의 실제 값이 그 정수가 아니다
        "1e23", "1e30",
    ],
)  # fmt: skip
def test_numbers_that_would_lose_their_value_are_refused(text):
    for data in (text, f'{{"a":[{text}]}}'):
        with pytest.raises(FormatError):
            canon.parse_json(data.encode())


@pytest.mark.parametrize(
    "value",
    [
        0, -5, 2**53 + 1, 2**64 - 1, 10**30, 1.0, -0.0, 2.0**53, 1e22, 0.1, -2.5e-9, 5e-324,
        1 / 3,
        {"b": [1, 1.0, {"c": 0.85, "seed": 2**64 - 1}], "a": {"n": 10**30, "x": [True, None, "1"]}},
    ],
)  # fmt: skip
def test_writing_and_reading_keeps_the_canonical_bytes(value):
    expected = canon.canonical_json(value)
    for text in (canon.json_bytes(value), json.dumps(value).encode()):
        assert canon.canonical_json(canon.parse_json(text)) == expected


@pytest.mark.parametrize(
    ("first", "second", "same"),
    [
        ("2", "2.0", True),
        ("1000", "1e3", True),
        ("0.1", "1e-1", True),
        ("0", "-0.0", True),
        ("10000000000000000000000", "1e22", True),
        ("9007199254740992", "9007199254740992.0", True),
        ("9007199254740992", "9007199254740993", False),
        ("18446744073709551615", "18446744073709551616", False),
        ("0.1", "0.10000000000000002", False),
    ],
)
def test_two_spellings_share_bytes_only_for_one_decimal_value(first, second, same):
    found = [canon.canonical_json(canon.parse_json(text.encode())) for text in (first, second)]
    assert (found[0] == found[1]) == same


def test_equal_integers_and_floats_have_the_same_bytes():
    for integer, real in ((1, 1.0), (0, -0.0), (2**53, float(2**53)), (10**22, 1e22)):
        assert integer == real
        assert canon.canonical_json(integer) == canon.canonical_json(real)
    # 2의 거듭제곱과 10의 거듭제곱 둘레: 받아 준 실수는 언제나 같은 정수와 bytes가 같다
    accepted = refused = 0
    for base in (*(2**k for k in range(1, 200)), *(10**k for k in range(60))):
        for integer in (base - 1, base, base + 1):
            real = float(integer)
            if real != integer:
                continue
            try:
                data = canon.canonical_json(real)
            except FormatError:
                refused += 1
                continue
            accepted += 1
            assert data == canon.canonical_json(integer) == f'"{integer}"'.encode()
    assert accepted > 100 and refused > 100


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


# --- 파일에 쓰는 JSON은 읽을 수 있는 수만 쓴다 ----------------------------------------

# 정수 값인데 가장 짧은 표기(1e+23 따위)의 십진 값이 실제 값과 다른 실수
MISSTATED = [1e23, 1e30, -1e23, float(2**60)]


@pytest.mark.parametrize("value", MISSTATED)
def test_file_json_refuses_the_floats_that_the_reader_refuses(value):
    with pytest.raises(FormatError):
        canon.parse_json(json.dumps(value).encode())
    nested = ([value], (value,), {"a": value}, {"a": [1, {"b": ("x", [value])}]}, [10**5000, value])
    for obj in (value, *nested):
        with pytest.raises(FormatError):
            canon.json_bytes(obj)


@pytest.mark.parametrize(
    ("number", "text"),
    [
        (0.1, b"0.1"),
        (1e22, b"1e+22"),
        (9007199254740992.0, b"9007199254740992.0"),
        (10**23, b"100000000000000000000000"),
        (-(10**23), b"-100000000000000000000000"),
        # str(int)의 자릿수 한도(4300)보다 길다
        ((10**5000 - 1) // 9 * 7, b"7" * 5000),
        (-((10**5000 - 1) // 9 * 7), b"-" + b"7" * 5000),
    ],
    ids=["0.1", "1e22", "2**53", "10**23", "-10**23", "5000-digits", "-5000-digits"],
)
def test_file_json_writes_the_numbers_that_the_reader_takes(number, text):
    assert canon.json_bytes(number) == text
    read = canon.parse_json(text)
    assert read == number and type(read) is type(number)


def test_a_long_integer_does_not_change_the_rest_of_the_bytes():
    long = 10**5000
    record = {"é": [long, True, None, 0.5, -0.0, '"\n'], "b": {"d": (), "c": {}}, "a": False}
    expected = (
        '{"a":false,"b":{"c":{},"d":[]},"é":[1' + "0" * 5000 + ',true,null,0.5,-0.0,"\\"\\n"]}'
    )
    assert canon.json_bytes(record) == expected.encode()


def _sample_numbers():
    """씨를 고정한 수 수백 개: 크기가 다른 정수, 임의의 bit를 가진 유한한 실수, 경계값."""
    draw = random.Random(20261223)
    numbers = [0, -1, 2**53 + 1, 2**64, 0.0, -0.0, 0.1, 0.25, 1e-300, 5e-324, 1e15, 1e16, 1e22]
    numbers += [float(2**power) for power in range(40, 90)]
    numbers += [float(10**power) for power in range(15, 40)]
    numbers += [draw.randrange(-(10 ** draw.randrange(1, 60)), 10**40) for _ in range(150)]
    while len(numbers) < 600:
        (value,) = struct.unpack("<d", draw.randbytes(8))
        if math.isfinite(value):
            numbers.append(value)
    return numbers


def test_what_file_json_takes_is_what_the_reader_gives_back():
    """쓰기가 받는 것은 읽기가 같은 값과 자료형으로 돌려주고, 거부하는 것은 읽기도 거부한다."""
    taken, refused = [], 0
    for number in _sample_numbers():
        try:
            canon.parse_json(json.dumps(number).encode())
        except FormatError:
            refused += 1
            with pytest.raises(FormatError):
                canon.json_bytes(number)
            continue
        read = canon.parse_json(canon.json_bytes(number))
        assert read == number and type(read) is type(number), repr(number)
        taken.append(number)
    assert refused >= 20 and len(taken) >= 300
    nested = {"rows": [{"n": number, "pair": [number, [number]]} for number in taken], "none": None}
    assert canon.parse_json(canon.json_bytes(nested)) == nested

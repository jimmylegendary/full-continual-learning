"""정규 JSON과 hash, 그리고 계약 모듈이 함께 쓰는 JSON·schema 도우미.

JSON을 쓰는 방법이 둘이다. 섞어 쓰지 않는다.

- `canonical_json`: hash를 내는 데에만 쓴다(data-spec §9.6). 숫자가 십진 문자열이 되므로
  다시 읽어도 원래 자료형이 나오지 않는다. 숫자 5와 문자열 "5"의 hash는 같다.
- `json_bytes`: 파일에 쓰는 JSON이다. 숫자는 숫자로 남고, 같은 값이면 bytes가 같다.

읽는 방법은 `parse_json` 하나이고 값을 잃는 수를 받지 않는다. 실수의 뜻은 가장 짧은 표기의
십진 값이다. 그래서 실수는 가장 짧은 표기로 써야 읽힌다(Python의 json.dumps가 그렇게
쓴다). 큰 정수는 정수로 쓴다: 2^53을 넘으면 정수 값인 실수의 실제 값이 가장 짧은 표기와
다를 수 있고, 그런 실수(예: `1e23`)는 읽기와 정규화가 모두 거부한다. 뒤의 0과 지수
(`0.10`, `1e-1`)는 십진 값이 같으므로 받는다.

쓰기와 읽기가 같은 수를 받는다: `json_bytes`는 `parse_json`이 거부할 실수를 쓰지 않는다.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any

import jsonschema

from fcl.contracts.errors import FormatError

# --- canonical JSON and hashes ----------------------------------------------


def _shortest_decimal(value: float) -> Decimal | None:
    """유한한 실수의 뜻인 가장 짧은 표기의 십진 값. 정수 값인데 실제 값과 다르면 None."""
    shortest = Decimal(repr(value))
    return None if value.is_integer() and shortest != Decimal(value) else shortest


def _decimal(value: int | float) -> str:
    """지수 표기와 뒤의 0이 없는 십진 문자열. 2와 2.0은 같다."""
    if isinstance(value, int):
        return str(Decimal(value))  # str(int)와 달리 자릿수 한도가 없다
    if not math.isfinite(value):
        raise FormatError("canonical JSON has no NaN or infinity")
    if value == 0:
        return "0"  # -0.0
    shortest = _shortest_decimal(value)
    if shortest is None:
        raise FormatError("canonical JSON: pass a large integer as an integer, not as a float")
    text = format(shortest, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _canonical_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, (int, float)):
        return _decimal(value)
    if isinstance(value, Mapping):
        if not all(isinstance(key, str) for key in value):
            raise FormatError("canonical JSON keys must be strings")
        return {key: _canonical_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_canonical_value(item) for item in value]
    raise FormatError(f"canonical JSON cannot hold {type(value).__name__}")


def canonical_json(obj: Any) -> bytes:
    """UTF-8, 키 정렬(code point 순), 공백 없음, 숫자는 십진 문자열(data-spec §9.6)."""
    return json_bytes(_canonical_value(obj))


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | os.PathLike) -> str:
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def hash_obj(obj: Any) -> str:
    return sha256_hex(canonical_json(obj))


def root_id(piece_id: str | None, text: str) -> str:
    """조각의 root ID(docs/18 §2.1): 정규 JSON {piece_id, text}의 sha256.

    `piece_id`가 없는 조각(사용자가 바로 넣은 글)은 null로 계산한다.
    """
    return hash_obj({"piece_id": piece_id, "text": text})


# --- JSON for files ----------------------------------------------------------


# 이보다 긴 정수는 json.dumps가 자릿수 한도(가장 낮게 잡아 640자리)에 걸릴 수 있다.
_LONG_INT_BITS = 2000


def _dumps(obj: Any) -> str:
    return json.dumps(
        obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )


def _scan_numbers(obj: Any) -> bool:
    """읽기가 거부할 실수가 있으면 FormatError. 돌려주는 값은 긴 정수가 있는지다."""
    stack, seen, long_int = [obj], set(), False
    while stack:
        value = stack.pop()
        if isinstance(value, float):
            # NaN과 무한대는 json.dumps가 거부한다
            if math.isfinite(value) and _shortest_decimal(float(value)) is None:
                raise FormatError("JSON: pass a large integer as an integer, not as a float")
        elif isinstance(value, int):
            long_int = long_int or value.bit_length() > _LONG_INT_BITS
        elif isinstance(value, (dict, list, tuple)) and id(value) not in seen:
            seen.add(id(value))  # 자기를 담는 객체에서 끝나지 않는 일이 없게
            stack.extend(value.values() if isinstance(value, dict) else value)
    return long_int


def _long_dumps(value: Any) -> str:
    """`_dumps`와 같은 글을 내되 정수의 자릿수에 한도가 없다."""
    if isinstance(value, int) and not isinstance(value, bool):
        return str(Decimal(value))
    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise TypeError("keys must be strings")
        pairs = (f"{_dumps(key)}:{_long_dumps(item)}" for key, item in sorted(value.items()))
        return "{" + ",".join(pairs) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(map(_long_dumps, value)) + "]"
    return _dumps(value)


def json_bytes(obj: Any) -> bytes:
    """파일에 쓰는 결정적 JSON. 줄 끝은 붙이지 않는다.

    쓰기와 읽기가 같은 수를 받는다. 값 전체의 어느 자리에든 `parse_json`이 거부할 실수
    (NaN, 무한대, 가장 짧은 표기가 실제 값과 다른 정수 값의 실수. 예: `1e23`)가 있으면
    bytes를 내지 않고 FormatError다. 정수는 크기와 무관하게 쓴다.
    """
    try:
        text = _long_dumps(obj) if _scan_numbers(obj) else _dumps(obj)
        return text.encode("utf-8")
    # UnicodeEncodeError는 ValueError다
    except (TypeError, ValueError, RecursionError) as error:
        raise FormatError(f"not serializable as JSON ({type(error).__name__})") from None


def _unique_pairs(pairs: Sequence[tuple[str, Any]]) -> dict:
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError("duplicate key")
    return record


def _no_constant(name: str) -> None:
    raise ValueError(f"{name} is not JSON")


def _exact_int(text: str) -> int:
    return int(Decimal(text))  # int(글)과 달리 자릿수 한도가 없다


def _exact_float(text: str) -> float:
    """소수점이나 지수가 있는 표기. 표기의 십진 값과 읽은 값이 다르면 ValueError."""
    value = float(text)
    if not math.isfinite(value) or _shortest_decimal(value) != Decimal(text):
        raise ValueError("the number does not fit a float")
    return value


def parse_json(data: bytes) -> Any:
    """UTF-8 JSON 하나를 읽는다. 겹치는 키, NaN·Infinity, 값을 잃는 실수 표기를 거부한다.

    정수 표기는 크기와 무관하게 정확한 정수이고, 실수 표기는 정수 값이어도 실수다.
    """
    try:
        return json.loads(
            data.decode("utf-8"),
            object_pairs_hook=_unique_pairs,
            parse_constant=_no_constant,
            parse_int=_exact_int,
            parse_float=_exact_float,
        )
    # Decimal은 지수가 너무 큰 글을 InvalidOperation(ArithmeticError)으로 거부한다
    except (ValueError, ArithmeticError, RecursionError) as error:
        # 원문을 싣지 않는다. 정답 파일의 내용이 로그에 남으면 안 된다.
        raise FormatError(f"not valid JSON ({type(error).__name__})") from None


# --- JSON Schema -------------------------------------------------------------

# JSON Schema의 integer는 1.0도 받는다. 1과 1.0은 파일의 bytes가 다르므로 int만 받는다.
_Validator = jsonschema.validators.extend(
    jsonschema.Draft202012Validator,
    type_checker=jsonschema.Draft202012Validator.TYPE_CHECKER.redefine(
        "integer", lambda _, value: isinstance(value, int) and not isinstance(value, bool)
    ),
)


def pattern(body: str) -> dict:
    """문자열 전체가 `body`와 맞아야 하는 schema."""
    # `$`는 끝의 개행 앞에서도 맞으므로 쓰지 않는다.
    return {"type": "string", "pattern": rf"^(?:{body})(?![\s\S])"}


def nullable(schema: Mapping) -> dict:
    return {"anyOf": [dict(schema), {"type": "null"}]}


def closed_object(required: Mapping[str, dict], optional: Mapping[str, dict] | None = None) -> dict:
    """정해진 키 말고는 거부하는 객체."""
    return {
        "type": "object",
        "additionalProperties": False,
        "required": list(required),
        "properties": {**required, **(optional or {})},
    }


def compile_schema(schema: Mapping) -> jsonschema.protocols.Validator:
    _Validator.check_schema(schema)
    return _Validator(schema)


def check_record(record: Any, validator: jsonschema.protocols.Validator, what: str) -> None:
    """어긋나면 FormatError. 오류 글에는 자리와 규칙, 키 이름만 있고 거부한 값은 없다."""
    error = jsonschema.exceptions.best_match(validator.iter_errors(record))
    if error is None:
        return
    where = "/".join(str(part) for part in error.absolute_path) or "<root>"
    if error.validator in ("additionalProperties", "required"):
        raise FormatError(f"{what}: {where}: {error.message}")  # 키 이름만 실린다
    raise FormatError(f"{what}: {where} violates '{error.validator}'")

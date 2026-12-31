"""장부(docs/22 C3): `metrics.jsonl`의 행, `ledger.tsv`의 행, 집계, FLOPs 어림.

모두 순수 함수다(파일에 쓰는 `append_ledger_file` 하나만 예외). 계량기와 장부를 실제로
쓰는 runtime은 이 모듈을 가져다 쓴다. 보고서의 값은 여기서 `metrics.jsonl`만 읽어 낸다.

**run과 칸.** run은 (세계, arm, 렌더링, 모델) 하나의 실행이다. 칸(`vocab.TIERS`) 여럿을 작은
것부터 이어 갈 수 있다: 시간선을 한 번 읽으며 칸의 경계마다 그때의 state로 그 칸의 문항을
묻고 다음 칸의 경계까지 더 넣는다(docs/18 §8.1). 한 칸만 도는 run도 같은 모양이다. run 하나의
기록은 `metrics.jsonl` 하나와 `ledger.tsv`의 한 줄이다. 예산도 run 전체에 건다(`budget`).

`metrics.jsonl`의 행은 `row_type`으로 다섯을 나눈다. segment 행은 시계(`clock`)가, 나머지는
계량기(`meter`)가 만든다.

- call: 모델 연산이나 도구·임베딩 한 건
- segment: 닫힌 구간 하나의 칸과 wall. 벽시계(`opened_at`, `closed_at`)는 기록만 하고 빼지
  않는다
- state: state의 크기. 투입 구간에서는 입력 하나를 넣을 때마다 한 행이고 `input_index`가 그
  구간의 몇 번째 입력인지 말한다. 투입 구간에는 입력 하나의 것이 아닌 크기(투입이 끝난 뒤,
  철회·교체·복원으로 다시 만든 뒤)의 행도 실을 수 있다: `input_index`, `root_id`, `piece_id`가 모두
  null이고 수에 제한이 없다. 다른 구간(Sleep 뒤 등)에서는 `input_index`가 null이다
- store: store 항목이 층 사이를 옮긴 것
- write: 파라미터나 변화량을 고친 횟수(쓰기 step)

다섯 행 모두 구간을 `(clock_id, segment_seq)`로 가리킨다. `call_index`는 run 안에서 1부터
빠짐없이 센다. 구간은 `SEGMENTS`의 넷이고 Sleep은 투입(`feed`)의 값에 든다. `sleep`은 그
가운데 Sleep만 따로 보인 하위 항목이라 `feed`와 더하지 않는다.

**칸별 값.** 칸은 segment 행의 `tier`에만 있고 다른 행은 자기 구간을 따라간다. 투입과 Sleep의
칸은 그 투입이 향하는 다음 과제의 칸이고, 준비(`prep`)에는 칸이 없다. 칸은 파일 순서로
작아지지 않는다. 한 칸의 투입 값은 그 칸의 증분(앞 칸까지의 투입은 앞 칸의 값이다), 과제 값은
그 칸의 과제 구간이다. 누적(그 칸의 state를 만드는 데 든 투입 전부)은 작은 칸부터 그 칸까지의
증분을 더한 값이다. 합이 아닌 값(최댓값, 분위수)은 그 범위의 행에서 다시 센다.

「모델 연산 전체 수」(`model_ops`)는 `MODEL_OP_KINDS`의 call 행 수이고, 「답 생성 요청
수」(`answer_requests`)는 과제 구간에서 `probe`가 아닌 generate 행(재질문마다 한 건)과
loglik 후보 묶음의 수다. 임베딩과 도구는 따로 센다. store 행과 write 행은 어느 쪽에도 세지 않는다.

후보 묶음 한 건은 같은 (칸, 문항, `ask_index`, 재질문 번호)의 행이다. `ask_index`는 그 (문항, 칸)을
몇 번째로 물은 것인지이고 과제 구간의 call 행에만 있는 선택 자리다. 그래서 같은 문항을 다시 물은 것은
구간이 같아도 다른 건이고, 중단을 사이에 두어 구간이 나뉘어도 같은 요청은 같은 수로 세어진다. 이
자리가 없는 행은 같은 (구간, 문항, 재질문 번호)가 한 건이다.

**완전성.** 값을 내는 함수는 끝난 run의 장부만 받는 것이 기본값이다(`check_metrics`의
`complete`). 행이 빠진 장부의 합은 실제보다 작기 때문이다. 끝나지 않은 run의 값은
`complete=False`로 따로 청한다. 입력 하나의 것이 아닌 state 행은 수가 정해져 있지 않으므로 그 행이
빠진 것은 완전성으로 알 수 없다.

**물은 문항과 채점한 문항.** 채점기는 장부를 보지 않으므로 예측과 필수 문항에서 함께 빠진 문항을
모른다. 그래서 OK인 줄을 만들 때 과제 구간에서 물은 문항(`asked_items`)과 채점 결과의 문항을
칸마다 대조한다(`build_ledger_row`).

- 옮긴 예측(`carried`)은 뺀다. context가 칸에 따라 달라지지 않는 방식은 앞 칸에서 물은 문항을 뒤
  칸에서 다시 묻지 않고 앞 칸의 예측을 뒤 칸의 예측으로 옮길 수 있다. 그런 문항은 뒤 칸의 결과에는
  있고 뒤 칸의 과제 구간에는 호출이 없다. 대신 같은 run의 더 작은 칸(`vocab.TIERS`의 순서)에서
  물은 문항이어야 한다: 한 번도 묻지 않은 문항에는 옮길 예측이 없다. 여러 칸을 거쳐 옮긴 문항도 처음
  물은 칸이 더 작은 칸이다. 예측의 글이 앞 칸의 것과 같은지는 여기서 보지 못한다(채점 명령이 본다).
- unavailable인 문항도 뺀다. 방식이 그 분량에서 성립하지 않아 답하지 못한 문항이라 모델을 부르지
  않았을 수 있다. 옮겼다고 적은 문항이 그럴 때도 앞 칸의 호출을 요구하지 않는다.
- probe 행은 세지 않는다. state의 복사본에 묻는 진단이고 그 답은 채점하지 않으므로, probe로만 물은
  문항은 묻지 않은 것이다.
- 재질문은 같은 문항 id의 행이 하나 더 있는 것이라 물은 문항의 집합을 바꾸지 않는다.
- 과제 구간에서 probe가 아닌 호출이 문항 id를 적지 않았으면(문항 여럿을 묶은 생성 등) 그 칸에서
  물은 문항을 다 알 수 없으므로 OK인 줄을 만들지 않는다. 그런 방식을 들일 때는 계약을 먼저 고친다.
- 옮긴 문항이 있으면 결과에 옮긴 기록 파일의 hash(`carried_sha256`)가 있고, 없으면 그 key도 없다.
  장부의 줄 → 결과 → 옮긴 기록이 hash로 이어진다.

`ledger.tsv`는 첫 줄이 열 이름이고 run마다 한 줄이다. 합계 열은 run 전체의 값이고 `tiers`는
과제 구간이 있는 칸, `task_score`는 칸마다의 점수다. 칸별 비용은 줄에 없고 `metrics.jsonl`에서
다시 계산하므로 그 파일의 hash(`metrics_sha256`)를 줄에 적는다. 점수가 적힌 줄에는 점수가 온 채점
결과 파일의 hash(`result_sha256`)가 꼭 있다.

FAILED와 INVALID인 run의 줄은 장부가 깨져 있어도 남긴다. 실패한 run이 사라지면 성공한 run만
보이기 때문이다. 장부가 깨져 있으면 계산 열과 점수를 비우고, 결과의 칸이 장부와 어긋나면 점수를
비운다. 그래서 그 줄에서는 칸의 대조 오류가 밖으로 나오지 않는다. 물은 문항의 대조는 OK인 줄에서만
한다(끊긴 run은 다 묻지 못한 것이 보통이다).

각 줄의 `prev_row_sha256`은 앞 줄(첫 행은 열 이름 줄)의 sha256이다. 가운데 줄을 고치거나 지우면
다음 줄에서 어긋난다. 마지막 줄을 지운 사본은 이 사슬만으로는 알 수 없으므로 끝 줄의
hash(`ledger_head`)를 밖에 적어 두고 `verify_ledger`에 준다.

계정에서 나온 값(한도 사용률, 잔액 등)의 열은 어디에도 없고, 그런 이름은 거부한다.
"""

from __future__ import annotations

import fcntl
import itertools
import math
import os
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from fcl.contracts import scoring, vocab
from fcl.contracts.canon import (
    check_record,
    closed_object,
    compile_schema,
    json_bytes,
    nullable,
    parse_json,
    pattern,
    sha256_hex,
)
from fcl.contracts.errors import BAD_REQUEST, LEDGER_MISMATCH, ContractError, FormatError

RUN_ID_PATTERN = vocab.RUN_ID_PATTERN
# fcl.runtime.manifest와 같은 값이다(계약이 runtime을 import하지 않으려고 따로 적는다).
RUN_STATUSES = ("OK", "FAILED", "INVALID")
DEFAULT_PHASE = "P0"
LAYERS = ("S", "R")
ORIGINS = ("observed", "derived", "generated")

MODEL_OP_KINDS = ("generate", "loglik", "hidden", "train", "sleep")
# backward가 반드시 있는 종류. 다른 종류라도 n_backward > 0이면 backward가 섞인 행이다.
BACKWARD_KINDS = ("train", "sleep")
REPORT_SEGMENTS = {"feed": ("feed", "sleep"), "task": ("task",), "sleep": ("sleep",),
                   "prep": ("prep",)}  # fmt: skip
UNSCORED = "채점 전"
_TIER_ORDER = tuple(vocab.TIERS)  # 작은 것부터

_ACCOUNT_WORDS = (
    "balance", "quota", "credit", "billing", "subscription", "rate_limit", "limit_pct",
    "used_pct", "usage_pct", "utilization", "remaining", "weekly",
)  # fmt: skip


def account_like(name: str) -> bool:
    """계정에서 나온 값으로 읽힐 이름인가."""
    lowered = name.lower()
    return any(word in lowered for word in _ACCOUNT_WORDS) or "plan" in lowered.split("_")


def _reject_account_names(record: Mapping, what: str) -> None:
    for name, value in record.items():
        if isinstance(name, str) and account_like(name):
            raise FormatError(f"{what}: account-derived column {name!r} is not allowed")
        if isinstance(value, Mapping):
            _reject_account_names(value, what)


# --- metrics.jsonl의 행 -------------------------------------------------------------

_RUN_ID = pattern(RUN_ID_PATTERN)
_CLOCK_ID = pattern(r"[A-Za-z0-9_-]{1,64}")
_ID = pattern(vocab.ITEM_ID_PATTERN)
_SHA256 = pattern(vocab.SHA256_PATTERN)
# host의 절대 경로는 모델 이름의 꼴이 아니다.
_NAME_PART = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}"
_MODEL_NAME = pattern(
    rf"(?:(?:local|product):)?{_NAME_PART}(?:/{_NAME_PART}){{0,2}}(?:@[0-9a-f]{{40}})?"
)
_UTC = pattern(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?Z")
_COUNT = {"type": "integer", "minimum": 0}
_POSITIVE = {"type": "integer", "minimum": 1}
_AMOUNT = {"type": "number", "minimum": 0}
_BOOL = {"type": "boolean"}

# 학습 군의 추가 값과 도구 호출의 내역은 여기에만 넣는다(docs/22 C3, docs/18 §5.2·§10.1).
EXT_FIELDS = {
    "tool": {"type": "string", "minLength": 1},  # 모델이 부른 이름 그대로다. 없는 도구일 수 있다
    "argument_bytes": _COUNT,
    "result_bytes": _COUNT,
    "denied": _BOOL,
    "write_steps": _COUNT,
    "optimizer_steps": _COUNT,
    "loop_count": _COUNT,
    "depth": _COUNT,
    "case": {"enum": list(vocab.CASES)},
    "store_resident_bytes": _COUNT,
    "store_lowered_bytes": _COUNT,
    "store_archived_bytes": _COUNT,
    "store_moves_down": _COUNT,
    "store_moves_up": _COUNT,
    "load_ms": _AMOUNT,
    "device_ms": _AMOUNT,
}

_STAMP = {
    "run_id": _RUN_ID,
    "segment": {"enum": list(vocab.SEGMENTS)},
    "segment_seq": _POSITIVE,
    "clock_id": _CLOCK_ID,
}

_ROW_SCHEMAS = {
    "call": closed_object(
        {
            "row_type": {"const": "call"},
            **_STAMP,
            "call_index": _POSITIVE,
            "item_or_piece_id": nullable(_ID),
            "call_kind": {"enum": list(vocab.CALL_KINDS)},
            "tokens_in_logical": _COUNT,
            "tokens_in_uncached": nullable(_COUNT),
            "tokens_cache_read": nullable(_COUNT),
            "tokens_cache_write": nullable(_COUNT),
            "tokens_out": _COUNT,
            "context_limit": nullable(_POSITIVE),
            "wall_ms": _AMOUNT,
            "tflop_est": nullable(_AMOUNT),
            "n_forward": nullable(_COUNT),
            "n_backward": nullable(_COUNT),
            "retry_index": _COUNT,
            "probe": _BOOL,
            "origin": nullable({"enum": list(ORIGINS)}),
            "model_requested": nullable(_MODEL_NAME),
            "model_responded": nullable(_MODEL_NAME),
            "ext": nullable(closed_object({}, EXT_FIELDS)),
        },
        {
            "ask_index": _POSITIVE,  # 그 (문항, 칸)을 물은 차례. 과제 구간의 행에만 있다
            "forward_context_tokens": {"type": "array", "items": _POSITIVE},
        },
    ),
    "segment": closed_object(
        {
            "row_type": {"const": "segment"},
            **_STAMP,
            "tier": nullable({"enum": list(vocab.TIERS)}),
            "wall_ms": _AMOUNT,
            "n_inputs": _COUNT,
            "opened_at": _UTC,
            "closed_at": _UTC,
        }
    ),
    "state": closed_object(
        {
            "row_type": {"const": "state"},
            **_STAMP,
            "input_index": nullable(_POSITIVE),  # 입력 하나를 넣은 뒤의 행이 아니면 null
            "root_id": nullable(_SHA256),
            "piece_id": nullable(_ID),  # 사용자의 답처럼 세계의 조각이 아닌 입력은 null
            "state_bytes": _COUNT,
            "files": _COUNT,
            "index_items": _COUNT,
            "records": _COUNT,
            "summary_tokens": _COUNT,
            "store_bytes": nullable(closed_object(dict.fromkeys(vocab.STORE_LAYERS, _COUNT))),
        }
    ),
    "store": closed_object(
        {
            "row_type": {"const": "store"},
            **_STAMP,
            "source": {"enum": list(vocab.STORE_LAYERS)},
            "target": {"enum": list(vocab.STORE_LAYERS)},
            "moved_bytes": _COUNT,
            "wall_ms": _AMOUNT,
        }
    ),
    "write": closed_object(
        {
            "row_type": {"const": "write"},
            **_STAMP,
            "call_kind": {"enum": list(BACKWARD_KINDS)},
            "steps": _COUNT,
        }
    ),
}
assert tuple(_ROW_SCHEMAS) == vocab.ROW_KINDS
ROW_COLUMNS = {kind: tuple(schema["required"]) for kind, schema in _ROW_SCHEMAS.items()}
_ROW_VALIDATORS = {kind: compile_schema(schema) for kind, schema in _ROW_SCHEMAS.items()}


def _check_finite(record: Mapping, what: str) -> None:
    for name, value in record.items():
        if isinstance(value, float) and not math.isfinite(value):
            raise FormatError(f"{what}: {name} is not a finite number")
        if isinstance(value, Mapping):
            _check_finite(value, what)


def check_segment_tier(segment: str, tier: str | None) -> None:
    """준비 구간에는 칸이 없고 나머지 구간에는 꼭 있다. 어긋나면 FormatError."""
    allowed = (None,) if segment == "prep" else tuple(vocab.TIERS)
    if tier not in allowed:
        raise FormatError(f"the tier of a {segment} segment must be one of {list(allowed)}")


_TOKEN_COLUMNS = (
    "tokens_in_logical", "tokens_in_uncached", "tokens_cache_read", "tokens_cache_write",
    "tokens_out",
)  # fmt: skip
_TOOL_FIELDS = ("tool", "argument_bytes", "result_bytes", "denied")


def _is_unnamed_bundle(row: Mapping) -> bool:
    """「답 생성 요청 수」에 세야 하는데 문항 id가 없어 어느 묶음인지 모르는 loglik 행인가."""
    return (
        row["call_kind"] == "loglik"
        and row["segment"] == "task"
        and not row["probe"]
        and row["item_or_piece_id"] is None
    )


def _check_call(record: Mapping) -> None:
    """호출 종류마다의 규칙. 종류를 잘못 적은 행이 호출 수와 token의 상한을 피하지 못하게 한다."""
    if record["call_kind"] == "tool":
        if any(record[name] != 0 for name in _TOKEN_COLUMNS):
            raise FormatError("call row: the token columns of a tool call are 0")
        if missing := [name for name in _TOOL_FIELDS if name not in (record["ext"] or {})]:
            raise FormatError(f"call row: the ext of a tool call needs {missing}")
    if _is_unnamed_bundle(record):
        raise FormatError("call row: a task loglik call needs the item id")
    if "ask_index" in record and record["segment"] != "task":
        raise FormatError("call row: only a call in a task segment has an ask_index")
    if "forward_context_tokens" in record:
        if record["call_kind"] not in BACKWARD_KINDS:
            raise FormatError("call row: only an autograd row has forward_context_tokens")
        if len(record["forward_context_tokens"]) != record["n_forward"]:
            raise FormatError("call row: forward_context_tokens must have n_forward entries")
    if record["call_kind"] in BACKWARD_KINDS or (record["n_backward"] or 0) > 0:
        missing = [k for k in ("n_forward", "n_backward", "tflop_est") if record[k] is None]
        if missing:
            raise FormatError(f"call row: a row with backward needs {missing}")


def _check_state(record: Mapping) -> None:
    """투입 구간의 state 행은 입력 하나의 것이거나(순번과 root_id), 어느 입력의 것도 아니다(셋 다 null)."""
    numbered = record["input_index"] is not None
    if record["segment"] != "feed":
        if numbered:
            raise FormatError("state row: input_index is null outside a feed segment")
    elif numbered and record["root_id"] is None:
        raise FormatError("state row: the size after an input needs its root_id")
    elif not numbered and (record["root_id"], record["piece_id"]) != (None, None):
        raise FormatError("state row: a size that names an input needs its input_index")


def check_row(record: Mapping) -> None:
    """`metrics.jsonl` 한 행. 어긋나면 FormatError.

    도구 호출의 행은 token 칸이 모두 0이고 `ext`에 도구 이름, 인자와 결과의 bytes, 거부 여부가 있다.
    과제 구간에서 probe가 아닌 loglik 행에는 문항 id가 있다(`answer_requests`가 묶음을 센다).
    `ask_index`는 과제 구간의 call 행에만 있을 수 있다. 투입 구간의 state 행은 `input_index`와
    `root_id`가 함께 있거나, `input_index`, `root_id`, `piece_id`가 모두 null이다.
    """
    if not isinstance(record, Mapping) or record.get("row_type") not in vocab.ROW_KINDS:
        raise FormatError(f"metrics row: row_type must be one of {list(vocab.ROW_KINDS)}")
    kind = record["row_type"]
    what = f"{kind} row"
    _reject_account_names(record, what)
    _check_finite(record, what)
    check_record(record, _ROW_VALIDATORS[kind], what)
    if kind == "call":
        _check_call(record)
    if kind == "segment":
        check_segment_tier(record["segment"], record["tier"])
    if kind == "state":
        _check_state(record)


def encode_row(record: Mapping) -> bytes:
    """검사한 `metrics.jsonl` 한 줄(개행 포함)."""
    check_row(record)
    return json_bytes(record) + b"\n"


def parse_metrics(data: bytes) -> list[dict]:
    """`metrics.jsonl` 전체. 마지막 줄에 개행이 없으면(쓰다 만 줄) 거부한다."""
    if not data:
        return []
    if not data.endswith(b"\n"):
        raise FormatError("metrics: the last line has no newline")
    rows = []
    for number, line in enumerate(data[:-1].split(b"\n"), start=1):
        try:
            row = parse_json(line)
            check_row(row)
        except FormatError as error:
            raise FormatError(f"metrics line {number}: {error.message}") from None
        rows.append(row)
    return rows


def _mismatch(message: str) -> ContractError:
    return ContractError(LEDGER_MISMATCH, message)


def _segment_key(row: Mapping) -> tuple[str, int]:
    return row["clock_id"], row["segment_seq"]


def _check_complete(
    rows: Sequence[Mapping], segments: Mapping[tuple, Mapping], required: Sequence[str]
) -> None:
    """`check_metrics`의 완전성. `segments`는 구간 → segment 행이고 파일 순서다."""
    if not rows:
        raise _mismatch("the ledger is empty")
    numbers: dict[str, list[int]] = {}
    for clock_id, number in segments:
        numbers.setdefault(clock_id, []).append(number)
    if any(found != list(range(1, len(found) + 1)) for found in numbers.values()):
        raise _mismatch("segment_seq must count from 1 without gaps in each clock")
    names: dict[str, list[str]] = {}
    for row in segments.values():
        if row["tier"] is not None:
            names.setdefault(row["tier"], []).append(row["segment"])
    for tier, found in names.items():
        if "task" in found and "feed" not in found[: found.index("task")]:
            raise _mismatch(f"tier {tier} was asked without a feed segment before it")
        if "task" in required and "task" not in found:
            raise _mismatch(f"tier {tier} has no task segment")
    inputs = {key: [] for key, row in segments.items() if row["segment"] == "feed"}
    closed = set()
    previous = None
    for row in rows:
        key = _segment_key(row)
        if key in closed or (previous is not None and key != previous and previous not in closed):
            raise _mismatch("each segment must be a contiguous block ending with its segment row")
        if row["row_type"] == "segment":
            closed.add(key)
        previous = key
        # 입력 하나의 것이 아닌 크기(투입이 끝난 뒤, 다시 만든 뒤)는 입력의 수에 들지 않는다
        if row["row_type"] == "state" and row["input_index"] is not None:
            inputs[key].append(row["input_index"])
    for key, found in inputs.items():
        if len(found) != segments[key]["n_inputs"] or found != list(range(1, len(found) + 1)):
            raise _mismatch(f"feed segment {key[1]} needs one state row for each input, in order")


def check_metrics(
    rows: Iterable[Mapping],
    *,
    complete: bool = False,
    required_segments: Sequence[str] | None = None,
    open_segments: bool = False,
) -> list:
    """행의 형식과 행 사이의 짝을 검사하고 목록으로 돌려준다.

    run이 둘이거나, `call_index`가 1부터 빠짐없지 않거나, 같은 구간의 segment 행이 둘이거나,
    다른 행이 가리키는 구간의 segment 행이 없거나, 칸이 파일 순서로 작아지거나,
    `required_segments`의 구간에 segment 행이 없으면 LEDGER_MISMATCH다.

    `complete`이면 끝난 run의 장부인지도 본다. 다음도 LEDGER_MISMATCH다.

    - 빈 장부. `required_segments`의 기본값이 투입과 과제가 된다
    - 과제 구간이 있는 칸에 그 칸의 투입 구간이 앞에 없다
    - 과제가 필수인데 투입이나 Sleep만 있고 과제 구간이 없는 칸이 있다
    - 투입 구간에서 `input_index`가 있는 state 행이 `n_inputs`개가 아니거나 `input_index`가 1부터
      차례로 이어지지 않는다(`input_index`가 null인 행은 있어도 없어도 된다)
    - 한 구간의 행이 연속하지 않거나 그 끝에 segment 행이 없다
    - call 행의 `call_index`가 파일에 적힌 순서대로 1부터 증가하지 않는다
    - segment 행의 `segment_seq`가 `clock_id`마다 1부터 차례로 이어지지 않는다(시계는 프로세스마다
      새로 만들고 1부터 센다). 호출이 없는 구간은 segment 행 말고 흔적이 없어 번호로만 안다. 어느
      시계의 마지막 구간이 빠진 것은 번호로도 알 수 없다: 실행기가 닫을 때 따로 대조한다

    `open_segments`이면 아직 닫히지 않은 구간의 행(segment 행이 없는 행)을 받는다. 도는 중인 run을
    볼 때만 쓰므로 `complete`와 함께 주면 BAD_REQUEST다.
    """
    if complete and open_segments:
        raise ContractError(BAD_REQUEST, "a complete ledger has no open segments")
    rows = list(rows)
    for row in rows:
        check_row(row)
    if len({row["run_id"] for row in rows}) > 1:
        raise _mismatch("rows of more than one run")
    indexes = [row["call_index"] for row in rows if row["row_type"] == "call"]
    expected = list(range(1, len(indexes) + 1))
    if sorted(indexes) != expected:
        gaps = sorted(set(expected) - set(indexes))
        raise _mismatch(f"call_index must count from 1 without gaps or repeats (missing {gaps})")
    if complete and indexes != expected:
        raise _mismatch("call_index must increase in file order")

    segments: dict[tuple, Mapping] = {}
    largest = 0
    for row in rows:
        if row["row_type"] != "segment":
            continue
        if _segment_key(row) in segments:
            raise _mismatch(f"segment {row['segment_seq']} has two segment rows")
        segments[_segment_key(row)] = row
        if row["tier"] is not None:
            place = _TIER_ORDER.index(row["tier"])
            if place < largest:
                raise _mismatch(f"segment {row['segment_seq']} goes back to tier {row['tier']}")
            largest = place
    names = {key: row["segment"] for key, row in segments.items()}
    for row in rows:
        if open_segments:
            names.setdefault(_segment_key(row), row["segment"])
        if names.get(_segment_key(row)) != row["segment"]:
            raise _mismatch(
                f"no segment row for the {row['segment']} segment {row['segment_seq']}"
            )

    if required_segments is None:
        required_segments = ("feed", "task") if complete else ()
    if complete:
        _check_complete(rows, segments, required_segments)
    present = {row["segment"] for row in segments.values()}
    if absent := [name for name in required_segments if name not in present]:
        raise _mismatch(f"no segment row for {absent}")
    return rows


# --- 집계 ---------------------------------------------------------------------------


def exact(value: int | float | Fraction) -> Fraction:
    """수의 정확한 값. 실수의 뜻은 가장 짧은 표기의 십진 값이다(`canon`과 같다)."""
    return Fraction(float.__repr__(value) if isinstance(value, float) else value)


def exact_sum(values: Iterable[int | float]) -> Fraction:
    return sum(map(exact, values), Fraction())


def shown(total: Fraction) -> int | float:
    """정확한 합을 파일에 쓸 수 있는 수로 옮긴 표시용 값. 판정은 정확한 합으로 한다.

    정수이면 그 정수다. 아니면 합보다 작지 않은 가장 작은 double이고, 2^53부터는 double의 정수
    값이 표기와 다를 수 있으므로(`canon`) 올린 정수다.
    """
    if total.denominator == 1 or total >= 2**53:
        return math.ceil(total)
    nearest = float(total)
    return nearest if exact(nearest) >= total else math.nextafter(nearest, math.inf)


def sum_ms(values: Iterable[int | float]) -> int | float:
    """ms의 합의 표시용 값(`shown`). 상한과 견줄 때는 `exact_sum`을 쓴다."""
    return shown(exact_sum(values))


def percentile(values: Sequence[float], percent: int) -> float | None:
    """nearest-rank: 작은 것부터 ceil(percent% × n)번째 값. 값이 없으면 None."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(1, -(-percent * len(ordered) // 100)) - 1]


def answer_requests(rows: Sequence[Mapping]) -> int:
    """과제 구간의 「답 생성 요청 수」. 묶는 법은 모듈 설명에 있다.

    `ask_index`가 있는 loglik 행이 있으면 그 행의 구간의 segment 행도 `rows`에 있어야 한다: 칸은
    segment 행에만 있다. 없으면 LEDGER_MISMATCH다. 그 자리가 없는 행은 call 행만 주어도 세어진다.
    """
    tier_of = {_segment_key(r): r["tier"] for r in rows if r["row_type"] == "segment"}
    generate = 0
    bundles = set()
    for row in rows:
        if row["row_type"] != "call" or row["segment"] != "task" or row["probe"]:
            continue
        if row["call_kind"] == "generate":
            generate += 1
        elif row["call_kind"] == "loglik":
            if _is_unnamed_bundle(row):
                raise _mismatch("a task loglik row needs the item id to be counted")
            place: tuple = _segment_key(row)
            if "ask_index" in row:
                if place not in tier_of:
                    raise _mismatch("no segment row tells the tier of a call with an ask_index")
                place = ("asked", tier_of[place], row["ask_index"])
            bundles.add((*place, row["item_or_piece_id"], row["retry_index"]))
    return generate + len(bundles)


def call_context_lengths(row: Mapping) -> Sequence[int]:
    """Context samples for a model call. Legacy rows only carry the logical input total."""
    if "forward_context_tokens" in row:
        return row["forward_context_tokens"]
    return (row["tokens_in_logical"],)


def _segment_values(rows: Sequence[Mapping], name: str) -> dict | None:
    names = REPORT_SEGMENTS[name]
    closed = [r for r in rows if r["row_type"] == "segment" and r["segment"] in names]
    if not closed:
        return None
    calls = [r for r in rows if r["row_type"] == "call" and r["segment"] in names]
    model = [r for r in calls if r["call_kind"] in MODEL_OP_KINDS]
    embed = [r for r in calls if r["call_kind"] == "embed"]
    lengths = [length for r in model for length in call_context_lengths(r)]
    ratios = [
        length / r["context_limit"]
        for r in model if r["context_limit"]
        for length in call_context_lengths(r)
    ]
    tokens_in = sum(r["tokens_in_logical"] for r in model)
    tokens_out = sum(r["tokens_out"] for r in model)
    return {
        "model_ops": len(model),
        "answer_requests": answer_requests(rows) if name == "task" else None,
        "embed_calls": len(embed),
        "tool_calls": sum(r["call_kind"] == "tool" for r in calls),
        "context_max": max(lengths, default=None),
        "context_p50": percentile(lengths, 50),
        "context_p95": percentile(lengths, 95),
        "context_limit_ratio_max": max(ratios, default=None),
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "tokens_total": tokens_in + tokens_out,
        "embed_tokens_in": sum(r["tokens_in_logical"] for r in embed),
        "wall_ms": sum_ms(r["wall_ms"] for r in closed),
        "n_inputs": sum(r["n_inputs"] for r in closed),
        "n_segments": len(closed),
    }


def _costs(rows: Sequence[Mapping]) -> dict:
    """검사한 행의 구간별 값과 두 호출 수(과제 달성 정도를 뺀 다섯 값)."""
    calls = [r for r in rows if r["row_type"] == "call"]
    return {
        **{name: _segment_values(rows, name) for name in REPORT_SEGMENTS},
        "model_ops": sum(r["call_kind"] in MODEL_OP_KINDS for r in calls),
        "answer_requests": answer_requests(rows),
    }


def _tiers(rows: Sequence[Mapping], segments: Sequence[str] = vocab.SEGMENTS) -> tuple[str, ...]:
    """`segments`의 구간이 있는 칸. 작은 것부터다."""
    found = {r["tier"] for r in rows if r["row_type"] == "segment" and r["segment"] in segments}
    return tuple(tier for tier in _TIER_ORDER if tier in found)


def _in_tiers(rows: Sequence[Mapping], tiers: Sequence[str]) -> list:
    """`tiers`의 칸에 있는 구간의 행. 준비 구간은 어느 칸에도 없다."""
    keys = {_segment_key(r) for r in rows if r["row_type"] == "segment" and r["tier"] in tiers}
    return [r for r in rows if _segment_key(r) in keys]


def _asked_items(rows: Sequence[Mapping]) -> dict[str, frozenset[str]]:
    """검사한 행의 `asked_items`."""
    tier_of = {_segment_key(r): r["tier"] for r in rows if r["row_type"] == "segment"}
    asked: dict[str, set[str]] = {tier: set() for tier in _tiers(rows, ("task",))}
    for row in rows:
        if row["row_type"] != "call" or row["segment"] != "task" or row["probe"]:
            continue
        tier = tier_of[_segment_key(row)]
        if row["item_or_piece_id"] is None:
            raise _mismatch(f"a task call in tier {tier} names no item: what was asked is unknown")
        asked[tier].add(row["item_or_piece_id"])
    return {tier: frozenset(items) for tier, items in asked.items()}


def asked_items(rows: Iterable[Mapping], *, complete: bool = True) -> dict[str, frozenset[str]]:
    """과제 구간이 있는 칸 → 그 칸에서 물은 문항 id(probe가 아닌 call 행의 `item_or_piece_id`).

    문항 id를 적지 않은 호출이 있으면 물은 문항을 다 알 수 없으므로 LEDGER_MISMATCH다. 끝난 run의
    장부가 아닐 때도 그렇다(`complete=False`이면 짝만 본다).
    """
    return _asked_items(check_metrics(rows, complete=complete))


def _costs_by_tier(rows: Sequence[Mapping]) -> dict:
    tiers = _tiers(rows)
    found = {}
    for count, tier in enumerate(tiers, start=1):
        so_far = _in_tiers(rows, tiers[:count])
        found[tier] = {
            "increment": _costs(_in_tiers(rows, [tier])),
            "cumulative": {name: _segment_values(so_far, name) for name in ("feed", "sleep")},
        }
    return found


def achievement(result: Mapping | None) -> dict | str:
    """채점 결과 레코드(`scoring.aggregate`)에서 과제 달성 정도. 레코드가 없으면 「채점 전」.

    {칸: {과제 종류: {"correct", "scored", "n", "rate"}}}이다. n은 받은 예측 수, scored는
    정답률의 분모이고 레코드의 수를 그대로 옮긴다. rate는 correct / scored이고 scored가 0이면
    None이다. 종류나 칸을 합친 한 점수는 내지 않는다(docs/18 §5.1).
    """
    if result is None:
        return UNSCORED
    scoring.check_result(result)
    scores: dict[str, dict] = {}
    for tier in _TIER_ORDER:
        if tier not in result["tiers"]:
            continue
        scores[tier] = {}
        for name in vocab.TASK_TYPES:
            counts = result["tiers"][tier]["by_type"][name]
            correct, scored = counts["correct"], counts["scored"]
            scores[tier][name] = {
                "correct": correct,
                "scored": scored,
                "n": counts["n"],
                "rate": correct / scored if scored else None,
            }
    return scores


def _achievement_of(rows: Sequence[Mapping], result: Mapping | None) -> dict | str:
    """이 장부의 run을 채점한 결과인지 보고 읽는다. 아니면 LEDGER_MISMATCH."""
    scores = achievement(result)
    if result is not None:
        if any(row["run_id"] != result["run_id"] for row in rows):
            raise _mismatch("the result is of another run")
        _check_result_tiers(result, _tiers(rows, ("task",)))
    return scores


def _check_result_tiers(result: Mapping, asked: Sequence[str]) -> None:
    if set(result["tiers"]) != set(asked):
        raise _mismatch(
            f"the result has the tiers {sorted(result['tiers'])}, the ledger asked {sorted(asked)}"
        )


def _carried_items(carried: Mapping[str, Collection[str]] | None) -> dict[str, frozenset[str]]:
    """옮긴 예측의 꼴을 보고 칸 → 문항 id의 집합으로. 어긋나면 FormatError."""
    carried = {} if carried is None else carried
    if not isinstance(carried, Mapping) or not all(
        tier in _TIER_ORDER
        and isinstance(items, Collection)
        and not isinstance(items, (str, bytes))
        and all(isinstance(item, str) for item in items)
        for tier, items in carried.items()
    ):
        raise FormatError("ledger row: carried maps a tier to a collection of item ids")
    return {tier: frozenset(items) for tier, items in carried.items()}


def _check_asked_items(
    rows: Sequence[Mapping], result: Mapping, carried: Mapping[str, frozenset[str]]
) -> None:
    """장부가 물었다고 적은 문항과 결과의 문항이 칸마다 같은가(모듈 설명). 아니면 LEDGER_MISMATCH."""
    asked = _asked_items(rows)
    earlier: frozenset[str] = frozenset()  # 더 작은 칸들에서 물은 문항
    for tier in _TIER_ORDER:
        summary = result["tiers"].get(tier, {"missing": ()})
        entries = [item for item in result["items"] if item["tier"] == tier]
        listed = {item["item_id"] for item in entries} | set(summary["missing"])
        unavailable = {item["item_id"] for item in entries if item["category"] == "unavailable"}
        found, moved = asked.get(tier, frozenset()), carried.get(tier, frozenset())
        for wrong, what in (
            (found - listed, "were asked but are not in the result"),
            (listed - moved - unavailable - found, "are in the result but were not asked"),
            (moved & found, "are said to be carried but were asked"),
            (moved - listed, "are said to be carried but are not in the result"),
            (moved - unavailable - earlier, "are said to be carried but no smaller tier asked"),
        ):
            if wrong:
                raise _mismatch(f"tier {tier}: the items {sorted(wrong)} {what}")
        earlier |= found


def _check_carried_hash(result: Mapping, carried: Mapping[str, Collection[str]]) -> None:
    """옮긴 문항이 있는 것과 결과에 옮긴 기록의 hash가 있는 것이 같은가. 아니면 LEDGER_MISMATCH."""
    moved, named = any(carried.values()), "carried_sha256" in result
    if moved and not named:
        raise _mismatch("items are said to be carried but the result has no carried_sha256")
    if named and not moved:
        raise _mismatch("the result has a carried_sha256 but no item is said to be carried")


def five_values(
    rows: Iterable[Mapping],
    *,
    result: Mapping | None = None,
    tier: str | None = None,
    complete: bool = True,
    required_segments: Sequence[str] | None = None,
) -> dict:
    """구간별 다섯 값(docs/18 §5.1). `tier`를 주면 그 칸의 값, 안 주면 run 전체의 값이다.

    호출 수, context 길이, token은 call 행에서, e2e 시간은 segment 행에서, 과제 달성 정도는
    `result`(채점 결과 레코드)에서만 온다. segment 행이 없는 구간의 값은 None이다. 한 칸의 투입
    값은 그 칸의 증분이고, 준비 구간은 어느 칸에도 들지 않는다(누적은 `tier_values`).

    끝난 run의 장부가 아니면 LEDGER_MISMATCH다. `complete=False`이면 짝만 본다(`check_metrics`).
    `result`의 run_id가 장부와 다르거나 칸이 과제 구간이 있는 칸과 다를 때도 LEDGER_MISMATCH이고,
    run에 없는 칸을 주면 BAD_REQUEST다.
    """
    rows = check_metrics(rows, complete=complete, required_segments=required_segments)
    scores = _achievement_of(rows, result)
    if tier is not None:
        if tier not in _tiers(rows):
            raise FormatError(f"the run has no tier {tier!r}")
        rows = _in_tiers(rows, [tier])
        if result is not None:
            scores = {name: score for name, score in scores.items() if name == tier}
    return {**_costs(rows), "achievement": scores}


def tier_values(
    rows: Iterable[Mapping], *, result: Mapping | None = None, complete: bool = True
) -> dict:
    """칸마다의 증분과 누적을 함께 낸다: {칸: {"increment": …, "cumulative": …}}, 작은 칸부터.

    `increment`는 그 칸의 `five_values`다. `cumulative`는 그 칸의 state를 만드는 데 든 투입 전부,
    곧 작은 칸부터 그 칸까지의 `feed`와 그 하위 항목 `sleep`이다. 과제는 state를 만들지 않으므로
    누적이 없고, 준비 구간은 어느 쪽에도 없다. 거부하는 경우는 `five_values`와 같다.
    """
    rows = check_metrics(rows, complete=complete)
    scores = _achievement_of(rows, result)
    found = _costs_by_tier(rows)
    for tier, values in found.items():
        own = scores if result is None else {k: v for k, v in scores.items() if k == tier}
        values["increment"]["achievement"] = own
    return found


def write_and_store_totals(rows: Iterable[Mapping], *, complete: bool = True) -> dict:
    """구간별 쓰기 step의 합과 store 이동의 수·bytes(docs/18 §10.1). feed는 Sleep의 것을 포함한다.

    write 행과 store 행에서만 센다. call 행의 `ext`에 적힌 같은 뜻의 값은 더하지 않는다.
    """
    rows = check_metrics(rows, complete=complete)
    totals = {}
    for name, names in REPORT_SEGMENTS.items():
        inside = [r for r in rows if r["segment"] in names]
        moved = [r["moved_bytes"] for r in inside if r["row_type"] == "store"]
        totals[name] = {
            "write_steps": sum(r["steps"] for r in inside if r["row_type"] == "write"),
            "store_moves": len(moved),
            "store_moved_bytes": sum(moved),
        }
    return totals


def state_and_flops(rows: Sequence[Mapping]) -> dict:
    """저장의 끝값과 최댓값, FLOPs 합. FLOPs가 빠진 모델 연산이 하나라도 있으면 모름(None).

    끝값은 파일에서 가장 나중인 state 행의 크기이고, 끝값도 최댓값도 어느 구간의 어느 state
    행(조각의 것, 투입이 끝난 뒤나 다시 만든 뒤의 것)이든 센다.
    행의 짝과 완전성은 보지 않는다. `check_metrics`를 지난 행을 준다.
    """
    sizes = [r["state_bytes"] for r in rows if r["row_type"] == "state"]
    flops = [
        r["tflop_est"]
        for r in rows
        if r["row_type"] == "call" and r["call_kind"] in MODEL_OP_KINDS
    ]
    return {
        "state_bytes_end": sizes[-1] if sizes else None,
        "state_bytes_max": max(sizes, default=None),
        "tflop_total": math.fsum(flops) if flops and None not in flops else None,
    }


def _column_sums(rows: Sequence[Mapping]) -> dict:
    """행의 모든 숫자 열의 합. 숫자 하나가 바뀌면 적어도 한 합이 달라진다."""
    found: dict[str, list] = {}
    for row in rows:
        kind = row["row_type"]
        for name, value in row.items():
            if isinstance(value, Mapping):  # ext, store_bytes
                items = [(f"{name}.{key}", item) for key, item in value.items()]
            else:
                items = [(name, value)]
            for key, item in items:
                if isinstance(item, (int, float)) and not isinstance(item, bool):
                    found.setdefault(f"{kind}.{key}", []).append(item)
    return {key: math.fsum(values) for key, values in sorted(found.items())}


def report_totals(rows: Iterable[Mapping], *, complete: bool = True) -> dict:
    """보고서에 싣는 합계. 보고서는 이 값을 싣고 `check_report`로 장부와 대조한다."""
    rows = check_metrics(rows, complete=complete)
    return {
        **_costs(rows),
        "tiers": _costs_by_tier(rows),
        **state_and_flops(rows),
        "rows": {kind: sum(r["row_type"] == kind for r in rows) for kind in vocab.ROW_KINDS},
        "column_sums": _column_sums(rows),
    }


def _differences(left: object, right: object, where: str = "") -> list[str]:
    if isinstance(left, Mapping) and isinstance(right, Mapping):
        found = []
        for key in sorted({*left, *right}, key=str):
            path = f"{where}.{key}" if where else str(key)
            if key not in left or key not in right:
                found.append(path)
            else:
                found.extend(_differences(left[key], right[key], path))
        return found
    return [] if left == right else [where]


def check_report(rows: Iterable[Mapping], report: Mapping, *, complete: bool = True) -> None:
    """장부의 합계와 보고서의 합계의 차가 0이 아니면 LEDGER_MISMATCH(V0-20)."""
    if different := _differences(report_totals(rows, complete=complete), report):
        raise _mismatch(f"the report differs from the metrics in {different}")


# --- ledger.tsv ----------------------------------------------------------------------

_SEGMENT_COLUMNS = (
    ("calls", "model_ops", int),
    ("embed_calls", "embed_calls", int),
    ("tool_calls", "tool_calls", int),
    ("context_max", "context_max", int),
    ("tokens_in", "tokens_in", int),
    ("tokens_out", "tokens_out", int),
    ("embed_tokens_in", "embed_tokens_in", int),
    ("wall_ms", "wall_ms", float),
)
# 열 이름 → 읽을 때의 자료형
_LEDGER_TYPES: dict[str, type] = {
    name: str
    for name in (
        "prev_row_sha256", "run_id", "phase", "layer", "group", "base", "arm", "world_hash",
        "tiers", "rendering", "status",
    )  # fmt: skip
}
for _segment in REPORT_SEGMENTS:
    _LEDGER_TYPES.update({f"{_segment}_{column}": kind for column, _, kind in _SEGMENT_COLUMNS})
    if _segment == "task":
        _LEDGER_TYPES.update({"task_answer_requests": int, "task_score": str})
_LEDGER_TYPES.update(
    {
        "state_bytes_end": int,
        "state_bytes_max": int,
        "tflop_total": float,
        "manifest_sha256": str,
        "metrics_sha256": str,
        "result_sha256": str,
    }
)
LEDGER_COLUMNS = tuple(_LEDGER_TYPES)
LEDGER_HEADER = ("\t".join(LEDGER_COLUMNS) + "\n").encode("utf-8")

_PHASE = pattern(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}")
_PHASE_VALIDATOR = compile_schema(_PHASE)
_FIXED_COLUMNS = {
    "prev_row_sha256": _SHA256,
    "run_id": _RUN_ID,
    "phase": _PHASE,
    "layer": {"enum": list(LAYERS)},
    "group": {"enum": list(vocab.GROUPS)},
    "base": _MODEL_NAME,
    "arm": pattern(r"[a-z0-9][a-z0-9+-]{0,63}"),
    "world_hash": _SHA256,
    "rendering": {"enum": list(vocab.RENDERINGS)},
    "status": {"enum": list(RUN_STATUSES)},
    "manifest_sha256": _SHA256,
}
_TIER_LISTS = [
    ",".join(tiers)
    for count in range(1, len(_TIER_ORDER) + 1)
    for tiers in itertools.combinations(_TIER_ORDER, count)
]
_TYPE_SCORE = rf"(?:{'|'.join(vocab.TASK_TYPES)})=[0-9]+/[0-9]+/[0-9]+"
_TIER_SCORE = rf"(?:{'|'.join(_TIER_ORDER)}):{_TYPE_SCORE}(?:,{_TYPE_SCORE})*"
_OPTIONAL_COLUMNS = {
    "tiers": nullable({"enum": _TIER_LISTS}),
    "task_score": nullable(pattern(rf"{UNSCORED}|{_TIER_SCORE}(?:;{_TIER_SCORE})*")),
    "metrics_sha256": nullable(_SHA256),
    "result_sha256": nullable(_SHA256),
    "tflop_total": nullable(_AMOUNT),
}
_LEDGER_ROW = compile_schema(
    closed_object(
        {
            name: _FIXED_COLUMNS.get(name)
            or _OPTIONAL_COLUMNS.get(name)
            or nullable(_AMOUNT if kind is float else _COUNT)
            for name, kind in _LEDGER_TYPES.items()
        }
    )
)


# 끝난 run에는 투입과 과제 구간이 있으므로 OK인 줄에서 비지 않는 열. context_max는 모델 연산이
# 없는 구간에서 비고, 저장과 FLOPs의 열도 빌 수 있다.
_OK_COLUMNS = (
    "tiers",
    "metrics_sha256",
    "task_score",
    "task_answer_requests",
    *(
        f"{segment}_{column}"
        for segment in ("feed", "task")
        for column, _, _ in _SEGMENT_COLUMNS
        if column != "context_max"
    ),
)


def _check_score(score: str, tiers: str) -> None:
    """점수의 칸이 `tiers`와 같고, 칸 안의 종류가 겹치지 않고, correct <= scored <= n인가."""
    parts = [part.split(":") for part in score.split(";")]
    if [tier for tier, _ in parts] != tiers.split(","):
        raise FormatError("ledger row: task_score has other tiers than the tiers column")
    for _, types in parts:
        counts = [entry.split("=") for entry in types.split(",")]
        if len({name for name, _ in counts}) != len(counts):
            raise FormatError("ledger row: task_score has a task type twice in a tier")
        for _, numbers in counts:
            correct, scored, n = map(Decimal, numbers.split("/"))  # int(글)의 자릿수 한도가 없다
            if not correct <= scored <= n:
                raise FormatError("ledger row: task_score needs correct <= scored <= n")


def check_ledger_row(row: Mapping) -> None:
    """`ledger.tsv` 한 행의 꼴과, 한 줄 안의 값이 서로 맞는지. 어긋나면 FormatError.

    붙이기와 읽기가 함께 쓴다. `build_ledger_row`가 만들 수 없는 줄을 받지 않으려는 것이다: OK인
    줄에서 비지 않는 열(`_OK_COLUMNS`)이 비었거나, 점수가 줄의 칸이나 자기 수와 어긋나거나, INVALID인
    줄이나 과제 칸이 없는 줄에 점수가 적혔거나, 점수가 적힌 줄에 채점 결과 파일의
    hash(`result_sha256`)가 없는 것이다. 「채점 전」은 점수가 아니라서 hash가 없어도 된다.
    """
    _reject_account_names(row, "ledger row")
    _check_finite(row, "ledger row")
    check_record(row, _LEDGER_ROW, "ledger row")
    if row["status"] == "OK" and (empty := [name for name in _OK_COLUMNS if row[name] is None]):
        raise FormatError(f"ledger row: an OK row needs {empty}")
    if row["task_score"] is not None:
        if row["status"] == "INVALID" or row["tiers"] is None:
            raise FormatError("ledger row: a row that is INVALID or has no tiers has no score")
        if row["task_score"] != UNSCORED:
            _check_score(row["task_score"], row["tiers"])
            if row["result_sha256"] is None:
                raise FormatError("ledger row: a score needs the sha256 of its result file")


def check_phase(phase: str) -> None:
    check_record(phase, _PHASE_VALIDATOR, "ledger phase")


def check_ledger_phase(row: Mapping, phase: str) -> None:
    if row.get("phase") != phase:
        raise _mismatch("the ledger line has another phase than requested")


def _score_text(scores: Mapping) -> str:
    """`<칸>:<종류>=correct/scored/n,…`을 `;`로 이은 것."""
    texts = []
    for tier, types in scores.items():
        counts = (f"{k}={s['correct']}/{s['scored']}/{s['n']}" for k, s in types.items())
        texts.append(f"{tier}:{','.join(counts)}")
    return ";".join(texts)


def build_ledger_row(
    *,
    run_id: str,
    phase: str,
    layer: str,
    group: str,
    base: str,
    arm: str,
    world_hash: str,
    rendering: str,
    status: str,
    manifest_sha256: str,
    metrics_sha256: str | None,
    result_sha256: str | None,
    metrics: Iterable[Mapping],
    result: Mapping | None = None,
    carried: Mapping[str, Collection[str]] | None = None,
) -> dict:
    """`prev_row_sha256`을 뺀 `ledger.tsv` 한 행. 비용은 `metrics`에서만 계산한 run 전체의 값이다.

    `metrics_sha256`은 `metrics.jsonl` 파일 bytes의 sha256이고 부르는 쪽이 준다(행이 하나도 없을
    때만 None일 수 있다). `result`는 채점 결과 레코드이고 없으면 점수는 「채점 전」이다. `result`를
    주면 그 파일 bytes의 sha256(`result_sha256`)도 준다. None이면 `status`와 무관하게 FormatError다.
    `carried`는 칸 → 앞 칸의 예측을 옮겨 그 칸에서 묻지 않은 문항 id의 모음이고, 없으면 모두 물었다는
    뜻이다.

    `status`가 OK면 끝난 run의 장부여야 하고 결과의 칸이 과제 구간이 있는 칸과 같아야 한다(아니면
    LEDGER_MISMATCH). 결과가 있으면 칸마다 다음도 본다(어긋나면 LEDGER_MISMATCH. 이유는 모듈 설명).

    - 물은 문항(`asked_items`)은 모두 그 칸의 결과에 있다
    - 결과의 문항은 옮긴 것과 unavailable을 빼고 모두 물은 문항이다
    - 옮긴 문항은 그 칸에서 묻지 않았고 그 칸의 결과에 있다. 그 결과에서 unavailable인 것을 빼고
      모두 더 작은 칸에서 물은 문항이다
    - 옮긴 문항이 하나라도 있으면 결과에 `carried_sha256`이 있고, 없으면 그 key도 없다

    FAILED와 INVALID는 장부가 어긋나 있어도 행이 남아야 하므로 그때는 계산 열을 비운다. 결과의
    run_id, 세계 hash, 렌더링이 인자와 다르면 상태와 무관하게 LEDGER_MISMATCH다.
    INVALID인 run, 사유(`invalid_reasons`)가 있는 결과, 칸이 어긋난 결과에는 점수를 적지 않는다
    (docs/18 §3.5). 사유가 있는 결과로 OK인 행을 만들 수는 없다.
    """
    metrics = list(metrics)
    if metrics and metrics_sha256 is None:
        raise FormatError("ledger row: metrics rows need the sha256 of their file")
    if result is not None and result_sha256 is None:
        raise FormatError("ledger row: a result needs the sha256 of its file")
    # 잘못된 결과 레코드와 잘못된 인자는 status와 무관하게 오류다
    scores, moved = achievement(result), _carried_items(carried)
    if result is not None:
        given = {"run_id": run_id, "world_hash": world_hash, "rendering": rendering}
        if different := [name for name, value in given.items() if result[name] != value]:
            raise _mismatch(f"the result has another {', '.join(different)}")
        if result["invalid_reasons"] and status == "OK":
            raise FormatError("ledger row: an INVALID result cannot make an OK row")
    costs, extra, tiers = {}, {}, ()
    try:
        rows = check_metrics(metrics, complete=status == "OK")
        if any(row["run_id"] != run_id for row in rows):
            raise _mismatch("the metrics belong to another run")
        costs, extra, tiers = _costs(rows), state_and_flops(rows), _tiers(rows, ("task",))
        if result is not None:
            _check_result_tiers(result, tiers)
            if status == "OK":
                _check_asked_items(rows, result, moved)
                _check_carried_hash(result, moved)
    except ContractError:
        if status == "OK":
            raise
        scores = None
    if not tiers or status == "INVALID" or (result is not None and result["invalid_reasons"]):
        scores = None
    row = {
        "run_id": run_id,
        "phase": phase,
        "layer": layer,
        "group": group,
        "base": base,
        "arm": arm,
        "world_hash": world_hash,
        "tiers": ",".join(tiers) or None,
        "rendering": rendering,
        "status": status,
        "manifest_sha256": manifest_sha256,
        "metrics_sha256": metrics_sha256,
        "result_sha256": result_sha256,
        "task_score": _score_text(scores) if isinstance(scores, dict) else scores,
    }
    for segment in REPORT_SEGMENTS:
        found = costs.get(segment) or {}
        row.update({f"{segment}_{column}": found.get(key) for column, key, _ in _SEGMENT_COLUMNS})
    row["task_answer_requests"] = (costs.get("task") or {}).get("answer_requests")
    row.update({name: extra.get(name) for name in ("state_bytes_end", "state_bytes_max",
                                                   "tflop_total")})  # fmt: skip
    return {name: row[name] for name in LEDGER_COLUMNS if name != "prev_row_sha256"}


def _cell(value: object) -> str:
    if value is None:
        return ""
    return json_bytes(value).decode("utf-8") if isinstance(value, float) else str(value)


def _read_cell(kind: type, cell: str) -> str | int | float | None:
    if cell == "":
        return None
    # 실수 열에도 정수를 쓴다(`shown`). 실수로 읽으면 2^53을 넘는 정수의 값이 달라진다.
    return int(cell) if kind is float and cell.isdecimal() else kind(cell)


def _parse_line(line: bytes, number: int) -> dict:
    try:
        cells = line.decode("utf-8").split("\t")
        if len(cells) != len(LEDGER_COLUMNS):
            raise ValueError
        row = {
            name: _read_cell(kind, cell)
            for (name, kind), cell in zip(_LEDGER_TYPES.items(), cells, strict=True)
        }
        check_ledger_row(row)
    except (ValueError, FormatError):
        raise _mismatch(f"ledger line {number} is not a ledger row") from None
    return row


def _scan_ledger(data: bytes) -> tuple[list[dict], str]:
    """사슬을 검사하고 (행 목록, 끝 줄의 sha256)을 돌려준다."""
    if not data.endswith(b"\n"):
        raise _mismatch("the ledger does not end with a newline")
    header, *lines = data[:-1].split(b"\n")
    if header + b"\n" != LEDGER_HEADER:
        raise _mismatch("the ledger header differs")
    head = sha256_hex(header)
    rows, seen = [], set()
    for number, line in enumerate(lines, start=2):
        row = _parse_line(line, number)
        if row["prev_row_sha256"] != head:
            raise _mismatch(f"ledger line {number} does not follow the line before it")
        if row["run_id"] in seen:
            raise _mismatch(f"ledger line {number}: run_id {row['run_id']} is already there")
        seen.add(row["run_id"])
        rows.append(row)
        head = sha256_hex(line)
    return rows, head


def verify_ledger(data: bytes, *, expected_head: str | None = None) -> list[dict]:
    """`ledger.tsv` 전체의 사슬을 검사하고 행을 돌려준다. 어긋나면 LEDGER_MISMATCH.

    `expected_head`(밖에 적어 둔 끝 줄의 hash)를 주면 뒤에서 잘라낸 사본도 잡는다.
    """
    rows, head = _scan_ledger(data)
    if expected_head is not None and head != expected_head:
        raise _mismatch("the last line is not the expected one")
    return rows


def ledger_head(data: bytes) -> str:
    """끝 줄의 sha256. 행이 없으면 열 이름 줄의 것이다."""
    return _scan_ledger(data)[1]


def append_ledger(data: bytes, row: Mapping) -> bytes:
    """`data`(없으면 b"")에 `row`를 덧붙인 새 내용. 앞부분은 `data` 그대로다.

    `row`는 `build_ledger_row`의 결과다. 앞 내용의 사슬이 깨졌거나 같은 run_id가 있으면
    LEDGER_MISMATCH다.
    """
    data = data or LEDGER_HEADER
    rows, head = _scan_ledger(data)
    if "prev_row_sha256" in row:
        raise FormatError("ledger row: prev_row_sha256 is set by the ledger")
    row = {"prev_row_sha256": head, **row}
    check_ledger_row(row)
    for old in rows:
        if old["run_id"] == row["run_id"]:
            check_ledger_phase(old, row["phase"])
            raise _mismatch(f"run_id {row['run_id']} is already in the ledger")
    line = "\t".join(_cell(row[name]) for name in LEDGER_COLUMNS)
    return data + line.encode("utf-8") + b"\n"


def append_ledger_file(path: str | os.PathLike, row: Mapping) -> None:
    """파일에 한 행을 덧붙인다. 있던 bytes는 다시 쓰지 않는다. 거부할 행은 파일에 손대기 전에 거부한다."""
    append_ledger(b"", row)  # 행만의 검사. 연 뒤에 거부하면 새 경로에 빈 장부가 남는다.
    with open(path, "a+b") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        stream.seek(0)
        data = stream.read()
        stream.write(append_ledger(data, row)[len(data) :])


# --- FLOPs 어림 (docs/18 §5.9) --------------------------------------------------------


@dataclass(frozen=True)
class ModelShape:
    layers: int
    hidden: int
    n_body: float  # 임베딩을 뺀 파라미터 수
    n_emb: float  # 어휘 × hidden


MODEL_SHAPES = {
    "HuggingFaceTB/SmolLM2-135M-Instruct": ModelShape(30, 576, 106.2e6, 28.3e6),
    "HuggingFaceTB/SmolLM2-360M-Instruct": ModelShape(32, 960, 314.6e6, 47.2e6),
    "HuggingFaceTB/SmolLM2-1.7B-Instruct": ModelShape(24, 2048, 1610.7e6, 100.7e6),
}


def estimate_tflop(shape: ModelShape, tokens_in: int, tokens_out: int, calls: int = 1) -> float:
    """F = 2·N_body·(T_in+T_out)·c_attn + 2·N_emb·(T_out+호출 수)를 TFLOP으로.

    c_attn = 1 + L·d·n/N_body이고 n은 호출의 평균 입력 길이다.
    """
    if calls < 1 or tokens_in < 0 or tokens_out < 0:
        raise ValueError("need calls >= 1 and token counts >= 0")
    c_attn = 1 + shape.layers * shape.hidden * (tokens_in / calls) / shape.n_body
    body = 2 * shape.n_body * (tokens_in + tokens_out) * c_attn
    return (body + 2 * shape.n_emb * (tokens_out + calls)) / 1e12


def estimate_autograd_tflop(
    shape: ModelShape,
    *,
    tokens_in: int,
    n_forward: int,
    grad_tokens_in: int,
    grad_n_forward: int,
    n_backward: int,
) -> float:
    """backward가 섞인 행(`Backend.autograd` 블록 하나)의 FLOPs 어림을 TFLOP으로.

    F(모든 forward) + 2 × F(gradient를 켠 forward) × max(1, n_backward ÷ grad_n_forward)이고 F는
    `estimate_tflop`(출력 token 0)이다. backward 한 번을 forward의 2배로 보는 것은 관례(어림)이고
    잰 값이 아니다. gradient를 끈 forward(teacher 등)에는 backward의 몫이 없다. backward가 없으면
    forward만의 값이다.

    `tokens_in`과 `n_forward`는 블록 안 forward 전부의 것이고 `grad_`가 붙은 것은 그 가운데 gradient를
    켠 것이다. 켠 것이 전부보다 많거나, 켠 forward가 없는데 backward가 있거나, forward가 없는데 token이
    있으면 ValueError다.
    """
    if min(tokens_in, n_forward, grad_tokens_in, grad_n_forward, n_backward) < 0:
        raise ValueError("the counts are not negative")
    if grad_n_forward > n_forward or grad_tokens_in > tokens_in:
        raise ValueError("the forwards with gradient are some of all the forwards")
    if n_backward and not grad_n_forward:
        raise ValueError("a backward needs a forward with gradient")

    def forward(tokens: int, calls: int) -> float:
        if not calls and tokens:
            raise ValueError("tokens without a forward")
        return estimate_tflop(shape, tokens, 0, calls) if calls else 0.0

    total, grad = forward(tokens_in, n_forward), forward(grad_tokens_in, grad_n_forward)
    if not n_backward:
        return total
    return total + 2 * grad * max(1, n_backward / grad_n_forward)

"""장부(docs/22 C3): `metrics.jsonl`의 행, `ledger.tsv`의 행, 집계, FLOPs 어림.

모두 순수 함수다(파일에 쓰는 `append_ledger_file` 하나만 예외). 계량기와 장부를 실제로
쓰는 runtime은 이 모듈을 가져다 쓴다. 보고서의 값은 여기서 `metrics.jsonl`만 읽어 낸다.

`metrics.jsonl`의 행은 `row_type`으로 셋을 나눈다.

- call: 모델 연산이나 도구·임베딩 한 건
- segment: 닫힌 구간 하나의 wall. 벽시계(`opened_at`, `closed_at`)는 기록만 하고 빼지 않는다
- state: 조각 하나를 넣은 뒤의 state 크기

세 행 모두 구간을 `(clock_id, segment_seq)`로 가리킨다. `call_index`는 run 안에서 1부터
빠짐없이 센다. 구간은 `SEGMENTS`의 넷이고 Sleep은 투입(`feed`)의 값에 든다. `sleep`은 그
가운데 Sleep만 따로 보인 하위 항목이라 `feed`와 더하지 않는다.

「모델 연산 전체 수」(`model_ops`)는 `MODEL_OP_KINDS`의 call 행 수이고, 「답 생성 요청
수」(`answer_requests`)는 과제 구간에서 `probe`가 아닌 generate 행(재질문마다 한 건)과
loglik 후보 묶음(같은 구간·문항·재질문 번호가 한 건)의 수다. 임베딩과 도구는 따로 센다.

`ledger.tsv`는 첫 줄이 열 이름이고, 각 줄의 `prev_row_sha256`은 앞 줄(첫 행은 열 이름
줄)의 sha256이다. 가운데 줄을 고치거나 지우면 다음 줄에서 어긋난다. 마지막 줄을 지운
사본은 이 사슬만으로는 알 수 없으므로 끝 줄의 hash(`ledger_head`)를 밖에 적어 두고
`verify_ledger`에 준다.

계정에서 나온 값(한도 사용률, 잔액 등)의 열은 어디에도 없고, 그런 이름은 거부한다.
"""

from __future__ import annotations

import fcntl
import math
import os
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from fcl.contracts import vocab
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
from fcl.contracts.errors import LEDGER_MISMATCH, ContractError, FormatError

# fcl.runtime.manifest와 같은 규칙과 값이다(계약이 runtime을 import하지 않으려고 따로 적는다).
RUN_ID_PATTERN = r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}"
RUN_STATUSES = ("OK", "FAILED", "INVALID")
LAYERS = ("S", "R")
ORIGINS = ("observed", "derived", "generated")

MODEL_OP_KINDS = ("generate", "loglik", "hidden", "train", "sleep")
# backward가 반드시 있는 종류. 다른 종류라도 n_backward > 0이면 backward가 섞인 행이다.
BACKWARD_KINDS = ("train", "sleep")
REPORT_SEGMENTS = {"feed": ("feed", "sleep"), "task": ("task",), "sleep": ("sleep",),
                   "prep": ("prep",)}  # fmt: skip
UNSCORED = "채점 전"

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
_ID = pattern(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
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

# 학습 군의 추가 값은 여기에만 넣는다(docs/22 C3, docs/18 §10.1).
EXT_FIELDS = {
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
        }
    ),
    "segment": closed_object(
        {
            "row_type": {"const": "segment"},
            **_STAMP,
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
            "piece_id": _ID,
            "state_bytes": _COUNT,
            "files": _COUNT,
            "index_items": _COUNT,
            "records": _COUNT,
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


def check_row(record: Mapping) -> None:
    """`metrics.jsonl` 한 행. 어긋나면 FormatError."""
    if not isinstance(record, Mapping) or record.get("row_type") not in vocab.ROW_KINDS:
        raise FormatError(f"metrics row: row_type must be one of {list(vocab.ROW_KINDS)}")
    kind = record["row_type"]
    what = f"{kind} row"
    _reject_account_names(record, what)
    _check_finite(record, what)
    check_record(record, _ROW_VALIDATORS[kind], what)
    if kind == "call" and (
        record["call_kind"] in BACKWARD_KINDS or (record["n_backward"] or 0) > 0
    ):
        missing = [k for k in ("n_forward", "n_backward", "tflop_est") if record[k] is None]
        if missing:
            raise FormatError(f"call row: a row with backward needs {missing}")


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


def check_metrics(rows: Iterable[Mapping], *, required_segments: Sequence[str] = ()) -> list:
    """행의 형식과 행 사이의 짝을 검사하고 목록으로 돌려준다.

    run이 둘이거나, `call_index`가 1부터 빠짐없지 않거나, 같은 구간의 segment 행이 둘이거나,
    call·state 행이 가리키는 구간의 segment 행이 없거나, `required_segments`의 구간에
    segment 행이 없으면 LEDGER_MISMATCH다.
    """
    rows = list(rows)
    for row in rows:
        check_row(row)
    if len({row["run_id"] for row in rows}) > 1:
        raise _mismatch("rows of more than one run")
    indexes = sorted(row["call_index"] for row in rows if row["row_type"] == "call")
    if indexes != list(range(1, len(indexes) + 1)):
        gaps = sorted(set(range(1, len(indexes) + 1)) - set(indexes))
        raise _mismatch(f"call_index must count from 1 without gaps or repeats (missing {gaps})")
    segments = {}
    for row in rows:
        if row["row_type"] == "segment":
            key = (row["clock_id"], row["segment_seq"])
            if key in segments:
                raise _mismatch(f"segment {row['segment_seq']} has two segment rows")
            segments[key] = row["segment"]
    for row in rows:
        if segments.get((row["clock_id"], row["segment_seq"])) != row["segment"]:
            raise _mismatch(
                f"no segment row for the {row['segment']} segment {row['segment_seq']}"
            )
    if absent := [name for name in required_segments if name not in segments.values()]:
        raise _mismatch(f"no segment row for {absent}")
    return rows


# --- 집계 ---------------------------------------------------------------------------


def sum_ms(values: Iterable[float]) -> float:
    """ms의 합. µs 정수로 더해 0.1 + 0.2 같은 값이 상한과 어긋나지 않게 한다."""
    return sum(round(value * 1000) for value in values) / 1000


def percentile(values: Sequence[float], percent: int) -> float | None:
    """nearest-rank: 작은 것부터 ceil(percent% × n)번째 값. 값이 없으면 None."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(1, -(-percent * len(ordered) // 100)) - 1]


def answer_requests(rows: Sequence[Mapping]) -> int:
    """과제 구간의 「답 생성 요청 수」."""
    generate = 0
    bundles = set()
    for row in rows:
        if row["row_type"] != "call" or row["segment"] != "task" or row["probe"]:
            continue
        if row["call_kind"] == "generate":
            generate += 1
        elif row["call_kind"] == "loglik":
            if row["item_or_piece_id"] is None:
                raise _mismatch("a task loglik row needs the item id to be counted")
            bundles.add(
                (row["clock_id"], row["segment_seq"], row["item_or_piece_id"], row["retry_index"])
            )
    return generate + len(bundles)


def _segment_values(rows: Sequence[Mapping], name: str) -> dict | None:
    names = REPORT_SEGMENTS[name]
    closed = [r for r in rows if r["row_type"] == "segment" and r["segment"] in names]
    if not closed:
        return None
    calls = [r for r in rows if r["row_type"] == "call" and r["segment"] in names]
    model = [r for r in calls if r["call_kind"] in MODEL_OP_KINDS]
    embed = [r for r in calls if r["call_kind"] == "embed"]
    lengths = [r["tokens_in_logical"] for r in model]
    ratios = [r["tokens_in_logical"] / r["context_limit"] for r in model if r["context_limit"]]
    tokens_in = sum(lengths)
    tokens_out = sum(r["tokens_out"] for r in model)
    return {
        "model_ops": len(model),
        "answer_requests": answer_requests(calls) if name == "task" else None,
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


def achievement(result: Mapping | None) -> dict | str:
    """evaluator의 결과 레코드에서 과제 종류별 정답률. 레코드가 없으면 「채점 전」.

    레코드의 `by_task_type`은 {과제 종류: {"correct": 정수, "total": 정수}}이고 다른 key는
    보지 않는다. 종류를 합친 한 점수는 내지 않는다(docs/18 §5.1).
    """
    if result is None:
        return UNSCORED
    by_type = result.get("by_task_type")
    if not isinstance(by_type, Mapping) or not by_type:
        raise FormatError("result record: by_task_type is missing")
    scores = {}
    for name, counts in by_type.items():
        if name not in vocab.TASK_TYPES:
            raise FormatError(f"result record: unknown task type {name!r}")
        counts = counts if isinstance(counts, Mapping) else {}
        correct, total = counts.get("correct"), counts.get("total")
        if not (type(correct) is int and type(total) is int and 0 <= correct <= total and total):
            raise FormatError(f"result record: {name}: needs 0 <= correct <= total, total > 0")
        scores[name] = {"correct": correct, "total": total, "rate": correct / total}
    return {name: scores[name] for name in vocab.TASK_TYPES if name in scores}


def five_values(
    rows: Iterable[Mapping],
    *,
    result: Mapping | None = None,
    required_segments: Sequence[str] = ("feed", "task"),
) -> dict:
    """구간별 다섯 값(docs/18 §5.1).

    호출 수, context 길이, token은 call 행에서, e2e 시간은 segment 행에서, 과제 달성 정도는
    `result`(evaluator의 결과 레코드)에서만 온다. segment 행이 없는 구간의 값은 None이고,
    `required_segments`의 구간이거나 call·state 행이 있는 구간이면 LEDGER_MISMATCH다.
    """
    rows = check_metrics(rows, required_segments=required_segments)
    calls = [r for r in rows if r["row_type"] == "call"]
    return {
        **{name: _segment_values(rows, name) for name in REPORT_SEGMENTS},
        "model_ops": sum(r["call_kind"] in MODEL_OP_KINDS for r in calls),
        "answer_requests": answer_requests(calls),
        "achievement": achievement(result),
    }


def state_and_flops(rows: Sequence[Mapping]) -> dict:
    """저장의 끝값과 최댓값, FLOPs 합. FLOPs가 빠진 모델 연산이 하나라도 있으면 모름(None)."""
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
            if name == "ext" and value:
                items = [(f"ext.{key}", item) for key, item in value.items()]
            else:
                items = [(name, value)]
            for key, item in items:
                if isinstance(item, (int, float)) and not isinstance(item, bool):
                    found.setdefault(f"{kind}.{key}", []).append(item)
    return {key: math.fsum(values) for key, values in sorted(found.items())}


def report_totals(rows: Iterable[Mapping]) -> dict:
    """보고서에 싣는 합계. 보고서는 이 값을 싣고 `check_report`로 장부와 대조한다."""
    rows = check_metrics(rows)
    values = five_values(rows, required_segments=())
    values.pop("achievement")
    return {
        **values,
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


def check_report(rows: Iterable[Mapping], report: Mapping) -> None:
    """장부의 합계와 보고서의 합계의 차가 0이 아니면 LEDGER_MISMATCH(V0-20)."""
    if different := _differences(report_totals(rows), report):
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
        "tier", "rendering", "status",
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
        "result_sha256": str,
    }
)
LEDGER_COLUMNS = tuple(_LEDGER_TYPES)
LEDGER_HEADER = ("\t".join(LEDGER_COLUMNS) + "\n").encode("utf-8")

_SHA256 = pattern(r"[0-9a-f]{64}")
_FIXED_COLUMNS = {
    "prev_row_sha256": _SHA256,
    "run_id": _RUN_ID,
    "phase": pattern(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}"),
    "layer": {"enum": list(LAYERS)},
    "group": {"enum": list(vocab.GROUPS)},
    "base": _MODEL_NAME,
    "arm": pattern(r"[a-z0-9][a-z0-9+-]{0,63}"),
    "world_hash": _SHA256,
    "tier": {"enum": list(vocab.TIERS)},
    "rendering": {"enum": list(vocab.RENDERINGS)},
    "status": {"enum": list(RUN_STATUSES)},
    "manifest_sha256": _SHA256,
}
_TASK_SCORE = rf"(?:{'|'.join(vocab.TASK_TYPES)})=[0-9]+/[0-9]+"
_OPTIONAL_COLUMNS = {
    "task_score": nullable(pattern(rf"{UNSCORED}|{_TASK_SCORE}(?:,{_TASK_SCORE})*")),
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


def check_ledger_row(row: Mapping) -> None:
    _reject_account_names(row, "ledger row")
    _check_finite(row, "ledger row")
    check_record(row, _LEDGER_ROW, "ledger row")


def build_ledger_row(
    *,
    run_id: str,
    phase: str,
    layer: str,
    group: str,
    base: str,
    arm: str,
    world_hash: str,
    tier: str,
    rendering: str,
    status: str,
    manifest_sha256: str,
    result_sha256: str | None,
    metrics: Iterable[Mapping],
    result: Mapping | None = None,
) -> dict:
    """`prev_row_sha256`을 뺀 `ledger.tsv` 한 행. 값은 `metrics`에서만 계산한다.

    `status`가 OK면 투입·과제 구간이 다 있고 장부가 맞아야 한다(아니면 LEDGER_MISMATCH).
    FAILED와 INVALID는 장부가 어긋나 있어도 행이 남아야 하므로 그때는 계산 열을 비운다.
    INVALID에는 점수를 적지 않는다(docs/18 §3.5).
    """
    metrics = list(metrics)
    score = achievement(result)  # 잘못된 결과 레코드는 status와 무관하게 오류다
    values, extra = None, {}
    try:
        if any(row.get("run_id") != run_id for row in metrics):
            raise _mismatch("the metrics belong to another run")
        values = five_values(metrics, required_segments=("feed", "task") if status == "OK" else ())
        extra = state_and_flops(metrics)
    except ContractError:
        if status == "OK":
            raise
    row = {
        "run_id": run_id,
        "phase": phase,
        "layer": layer,
        "group": group,
        "base": base,
        "arm": arm,
        "world_hash": world_hash,
        "tier": tier,
        "rendering": rendering,
        "status": status,
        "manifest_sha256": manifest_sha256,
        "result_sha256": result_sha256,
    }
    for segment in REPORT_SEGMENTS:
        found = (values or {}).get(segment) or {}
        row.update({f"{segment}_{column}": found.get(key) for column, key, _ in _SEGMENT_COLUMNS})
    task = (values or {}).get("task") or {}
    row["task_answer_requests"] = task.get("answer_requests")
    if isinstance(score, dict):
        score = ",".join(f"{name}={s['correct']}/{s['total']}" for name, s in score.items())
    row["task_score"] = None if not task or status == "INVALID" else score  # 과제 구간이 없으면 빈 칸
    row.update({name: extra.get(name) for name in ("state_bytes_end", "state_bytes_max",
                                                   "tflop_total")})  # fmt: skip
    return {name: row[name] for name in LEDGER_COLUMNS if name != "prev_row_sha256"}


def _cell(value: object) -> str:
    if value is None:
        return ""
    return json_bytes(value).decode("utf-8") if isinstance(value, float) else str(value)


def _parse_line(line: bytes, number: int) -> dict:
    try:
        cells = line.decode("utf-8").split("\t")
        if len(cells) != len(LEDGER_COLUMNS):
            raise ValueError
        row = {
            name: None if cell == "" else kind(cell)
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
    if any(old["run_id"] == row["run_id"] for old in rows):
        raise _mismatch(f"run_id {row['run_id']} is already in the ledger")
    line = "\t".join(_cell(row[name]) for name in LEDGER_COLUMNS)
    return data + line.encode("utf-8") + b"\n"


def append_ledger_file(path: str | os.PathLike, row: Mapping) -> None:
    """파일에 한 행을 덧붙인다. 있던 bytes는 다시 쓰지 않는다."""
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

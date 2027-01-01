"""학습 군이 남길 값과 시험대의 장부의 대응표, 모델 쪽 기록 파일의 한 줄의 꼴.

시험대의 장부(metrics.jsonl)는 비용을 센다. 학습 군이 남겨야 하는 것 가운데 거기에 자리가 없는
것이 있다: 어느 항목에 썼는가, 되돌렸는가, 어떤 경우로 판정했는가, 시계의 값, 항목의 근거. 시험대의
형식은 바꾸지 않고(docs/22-p0-p1-contract.md 3절 C3) 모델 쪽 기록 파일(`RECORDS_FILE`)에 둔다.

- `LEDGER_MAP`: 무엇이 어디에 있고 무엇이 없는가.
- `encode_record`, `parse_records`: 기록 한 줄의 꼴의 검사와 읽기. bytes와 dict만 다루고 파일을
  열지 않는다.
- 두 곳에 다 있는 것(쓰기 step, tflop, 층의 이름)은 잇고 견주려고 적는다. 장부의 값을 옮겨 적는
  것이 아니고, 합계는 언제나 시험대의 장부에서 낸다.
- 여기서는 칸과 값의 꼴만 본다(어긋나면 BAD_REQUEST). 줄끼리 맞는가(번호의 이어짐, 시계의 셈, arm
  줄의 자리), 한 줄의 칸끼리 맞는가(판정의 root와 줄의 root), 장부와 맞는가는 보지 않는다.
- arm 줄의 manifest는 설정의 칸이 있는 arm(hope, hope-nosleep, mel-full)의 것만 받는다.
  아직 정의하지 않은 arm의 이름이면 ARM_NOT_AVAILABLE이다.

    python -m fcl.model.contracts.records

은 같은 자료를 평문으로 낸다. 문서에 없어 이 계약이 정한 것, 문서의 차이, 한계가 거기 있다
(`_DECIDED`, `_DIFFERENCES`, `_LIMITS`).

가정: schema는 context별 low-rank 변화량이다(D-51의 추천안). 정보 투입 구간과 과제 구간을 나눠
잰다(D-53의 추천안 (a)). 찾지 못했을 때 되묻고, 답이나 조각 몇 개가 모이면 새 schema를
만든다(D-57의 추천안 (a)).
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from numbers import Number
from typing import Any

from fcl.contracts.canon import (
    check_record,
    closed_object,
    compile_schema,
    json_bytes,
    nullable,
    parse_json,
    pattern,
)
from fcl.contracts.errors import FormatError
from fcl.contracts.vocab import ITEM_ID_PATTERN, SHA256_PATTERN, STORE_LAYERS
from fcl.model.contracts.arms import _check_json_number, check_manifest
from fcl.model.contracts.ask_reply import parse_reply
from fcl.model.contracts.clocks import Clocks
from fcl.model.contracts.judging import Candidate, JudgeTrace

RECORDS_FILE = "model_records.jsonl"

_D21 = "docs/21-p1-melete-mvp.md"
_D22 = "docs/22-p0-p1-contract.md"

# --- 장부의 대응표 --------------------------------------------------------------------

STATES = ("있음", "없음", "뜻이 다름")


@dataclass(frozen=True)
class LedgerField:
    """학습 군이 남길 것 하나의 자리. `state`는 시험대의 장부에 그 뜻의 칸이 있는가다."""

    number: int
    what: str
    state: str  # `STATES`의 하나
    bench: tuple[str, ...]  # metrics.jsonl의 행.칸
    model: tuple[str, ...]  # 모델 쪽 기록의 종류.칸
    note: str = ""


LEDGER_MAP = (
    LedgerField(1, "쓰기 step의 수", "있음", ("write.steps",), ("piece.writes", "rebuild.writes")),
    LedgerField(2, "쓰기가 간 항목과 되돌림", "없음", (), ("piece.writes", "rebuild.writes")),
    LedgerField(3, "store의 층 이동", "있음",
                ("store.source", "store.target", "store.moved_bytes"),
                ("store.source", "store.target")),
    LedgerField(4, "옮긴 항목의 id, version, 내용 hash", "없음", (),
                ("store.item_id", "store.version", "store.content_sha256")),
    LedgerField(5, "활성 slot에 올리기와 적재 지연", "뜻이 다름",
                ("store.wall_ms",), ("piece.loads",),
                "store.wall_ms는 층 이동의 시간이다. call.ext의 load_ms는 자리만 있고 적는 길이 없다"),
    LedgerField(6, "store 층별 bytes", "있음", ("state.store_bytes",), ()),
    LedgerField(7, "조각마다의 계산", "있음", ("call.tflop_est",), ("piece.tflop", "rebuild.tflop")),
    LedgerField(8, "판정의 경우", "없음", (), ("piece.judged",),
                "call.ext의 case는 자리만 있고 적는 길이 없다. 어댑터가 준 trace는 응답에만 실리고 "
                "파일에 남지 않는다"),
    LedgerField(9, "판정과 질문의 신호값과 후보", "없음", (),
                ("piece.judged", "question.candidates", "question.confidence")),
    LedgerField(10, "loop 수", "없음", (), ("question.loops",),
                "call.ext의 loop_count는 자리만 있고 적는 길이 없다"),
    LedgerField(11, "Sleep의 계산과 쓰기", "있음",
                ("segment.segment", "call.call_kind", "call.tflop_est", "write.call_kind",
                 "write.steps"), ("sleep.steps", "sleep.tflop"),
                "같은 Sleep 구간(clock_id, segment_seq)의 모델 연산 tflop_est와 Sleep 쓰기의 steps를 "
                "각각 합한다"),
    LedgerField(12, "Sleep의 번호, replay한 root, 공고화한 항목", "없음", (),
                ("sleep.sleep_index", "sleep.replay_root_ids", "sleep.items")),
    LedgerField(13, "조각에 대한 되묻기의 글", "없음", (), ("piece.replies",),
                "질문에 대한 것은 시험대의 예측 파일에 있다"),
    LedgerField(14, "arm의 설정 값", "없음", (), ("arm.manifest",),
                "run manifest에는 hash(arm_manifest_sha256)만 있다"),
    LedgerField(15, "경험 시계", "뜻이 다름", ("state.input_index",), ("piece.clocks",),
                "state.input_index는 구간마다 1부터 다시 세는 입력의 번호다. 경험은 실행 전체의 서로 "
                "다른 root의 수다"),
    LedgerField(16, "token 위치", "뜻이 다름", ("call.tokens_in_logical",), ("piece.clocks",),
                "token 수의 합은 비용이고 위치가 아니다"),
    LedgerField(17, "recursion 단계", "없음", (), ("piece.clocks",)),
    LedgerField(18, "optimizer step의 누계", "있음", ("write.steps",), ("arm.clocks", "piece.clocks"),
                "arm 줄의 optimizer 시작값에 장부의 쓰기 step의 합을 더한다"),
    LedgerField(19, "sleep 시계", "뜻이 다름", ("segment.segment",), ("sleep.clocks",),
                "구간의 이름 sleep은 지금 무엇을 하는가이고, 시계는 끝난 Sleep의 수다"),
    LedgerField(20, "벽시계", "뜻이 다름", ("segment.wall_ms", "segment.clock_id"), ("piece.clocks",),
                "segment.wall_ms는 그 clock_id에서 구간의 경과 시간이다. clocks.wall은 기록 시점의 "
                "단조 시각이다"),
    LedgerField(21, "받은 근거의 root", "있음", ("state.root_id", "state.piece_id"),
                ("piece.root_id", "piece.piece_id"),
                "철회와 교체의 root는 metrics.jsonl에 없고 events.jsonl과 그 요청의 응답에 있다"),
    LedgerField(22, "store 항목의 근거 root", "없음", (), ("piece.writes", "rebuild.writes")),
)  # fmt: skip


# --- 한 줄의 꼴 -----------------------------------------------------------------------

_ID = pattern(ITEM_ID_PATTERN)
_SHA256 = pattern(SHA256_PATTERN)
_COUNT = {"type": "integer", "minimum": 0}
_POSITIVE = {"type": "integer", "minimum": 1}
# 정규 JSON의 수인지 먼저 `_check_numbers`가 본다.
_REAL = {"type": "number", "minimum": -sys.float_info.max, "maximum": sys.float_info.max}
_AMOUNT = {**_REAL, "minimum": 0}
_LAYER = {"enum": list(STORE_LAYERS)}


def _list(item: Mapping) -> dict:
    return {"type": "array", "items": dict(item)}


_WRITES = _list(
    closed_object(
        {
            "item_id": nullable(_ID),
            "version": nullable(_POSITIVE),
            "steps": _POSITIVE,
            "kept": {"type": "boolean"},
            "source_root_ids": _list(_SHA256),
        }
    )
)
_LOADS = _list(closed_object({"item_id": _ID, "version": _POSITIVE, "load_ms": _AMOUNT}))
_CANDIDATES = _list(closed_object({"item_id": _ID, "fit": _REAL}))
_ITEMS = _list(closed_object({"item_id": _ID, "version": _POSITIVE}))
_ANY: dict = {}  # 값은 그 꼴을 정한 모듈이 본다(`_check_line`)

_WRITES_MEANING = (
    "쓰기 {item_id, version, steps, kept, source_root_ids}의 목록. kept가 false면 되돌린 것이다. "
    "source_root_ids는 그 쓰기 뒤 그 항목의 근거 전체다. store가 없는 arm은 item_id와 version이 null이다"
)
_LOADS_MEANING = "활성 slot에 올린 것 {item_id, version, load_ms}의 목록"

_COMMON = {
    "record_type": "기록의 종류",
    "seq": "줄의 번호. 1부터다",
    "clocks": "그 일을 마친 때의 시계 여섯",
}
# 종류 → (언제 적는가, {칸: (schema, 뜻)})
_KINDS: Mapping[str, tuple[str, Mapping[str, tuple[dict, str]]]] = {
    "arm": (
        "맨 앞에 하나. clocks는 시작할 때의 시계다",
        {
            "manifest": (_ANY, "arm의 설정 전체. arm의 이름과 정의의 hash는 이 안에만 있다"),
            "root_ids": (_list(_SHA256), "시작 전에 받은 root의 목록"),
        },
    ),
    "piece": (
        "조각 하나를 넣은 뒤",
        {
            "piece_id": (nullable(_ID), "조각의 id. 세계의 조각이 아니면 null"),
            "root_id": (_SHA256, "조각의 root"),
            "judged": (_list(_ANY), "판정 기록(judging.py의 JudgeTrace)의 목록. 없으면 빈 목록"),
            "writes": (_WRITES, _WRITES_MEANING),
            "loads": (_LOADS, _LOADS_MEANING),
            "replies": (_list(_ANY), "되묻기의 글의 목록"),
            "tflop": (nullable(_AMOUNT), "그 입력의 계산의 합(TFLOP). 모르는 것이 있으면 null"),
        },
    ),
    "feed-end": (
        "투입 구간 하나를 마친 뒤",
        {
            "writes": (_WRITES, "piece의 writes와 같은 꼴"),
            "loads": (_LOADS, "piece의 loads와 같은 꼴"),
            "tflop": (nullable(_AMOUNT), "투입을 끝내는 일의 계산의 합(TFLOP) 또는 null"),
        },
    ),
    "rebuild": (
        "source 하나를 철회하거나 교체해 state를 다시 만든 뒤",
        {
            "root_id": (_SHA256, "빠진 source의 root"),
            "replacement_root_id": (nullable(_SHA256), "그 자리에 든 새 글의 root. 철회면 null"),
            "writes": (_WRITES, "piece의 writes와 같은 꼴. 빠른 가지의 다시 쓴 몫은 한 항목에 합친다"),
            "tflop": (nullable(_AMOUNT), "다시 만드는 계산의 합(TFLOP) 또는 null"),
        },
    ),
    "store": (
        "항목이 층을 옮길 때마다",
        {
            "item_id": (_ID, "옮긴 항목"),
            "version": (_POSITIVE, "그 항목의 version"),
            "content_sha256": (_SHA256, "그 항목의 내용의 hash"),
            "source": (_LAYER, f"떠난 층. {', '.join(STORE_LAYERS)}의 하나"),
            "target": (_LAYER, "간 층. source와 다르다"),
        },
    ),
    "question": (
        "질문 하나에 답한 뒤",
        {
            "item_id": (_ID, "문항의 id. store의 항목이 아니다"),
            "candidates": (_CANDIDATES, "순위대로 {item_id, fit}의 목록. 없으면 빈 목록"),
            "confidence": (nullable(_REAL), "답 신뢰 = 답 token의 평균 log-prob 또는 null"),
            "loads": (_LOADS, "piece의 loads와 같은 꼴"),
            "loops": (_COUNT, "loop 수"),
            "reply": (_ANY, "되묻기의 글 또는 null"),
        },
    ),
    "sleep": (
        "Sleep 한 번이 끝난 뒤",
        {
            "sleep_index": (_POSITIVE, "몇째 Sleep인가"),
            "steps": (_COUNT, "그 Sleep의 쓰기 step"),
            "replay_root_ids": (_list(_SHA256), "replay한 root의 목록"),
            "items": (_ITEMS, "공고화한 항목 {item_id, version}의 목록"),
            "tflop": (nullable(_AMOUNT), "그 Sleep의 계산의 합(TFLOP) 또는 null"),
        },
    ),
}
RECORD_TYPES = tuple(_KINDS)
RECORD_FIELDS = {kind: (*_COMMON, *fields) for kind, (_, fields) in _KINDS.items()}
_VALIDATORS = {
    kind: compile_schema(
        closed_object(
            {
                "record_type": {"const": kind},
                "seq": _POSITIVE,
                "clocks": _ANY,
                **{name: schema for name, (schema, _) in fields.items()},
            }
        )
    )
    for kind, (_, fields) in _KINDS.items()
}


def _delegate(where: str, read: Callable[[Any], Any], value: Any) -> None:
    """값의 꼴을 정한 모듈의 검사를 부르고, 거부의 글 앞에 자리를 붙인다."""
    try:
        read(value)
    except FormatError as error:
        raise FormatError(f"{where}: {error.message}") from None


def _check_numbers(where: str, value: Any) -> None:
    if isinstance(value, Number) and not isinstance(value, int):
        _check_json_number(where, value)
    elif isinstance(value, dict):
        for name, one in value.items():
            _check_numbers(f"{where}/{name}", one)
    elif isinstance(value, list):
        for place, one in enumerate(value):
            _check_numbers(f"{where}[{place}]", one)


def _check_line(record: Any) -> None:
    kind = record.get("record_type") if isinstance(record, dict) else None
    if kind not in RECORD_TYPES:
        raise FormatError(f"model record: record_type is not one of {', '.join(RECORD_TYPES)}")
    what = f"{kind} record"
    try:
        _check_numbers(what, record)
    except RecursionError:
        raise FormatError(f"{what}: fields are too deeply nested") from None
    check_record(record, _VALIDATORS[kind], what)
    _delegate(what, Clocks.from_record, record["clocks"])
    if kind == "arm":
        _delegate(what, check_manifest, record["manifest"])
    for place, trace in enumerate(record.get("judged", ())):
        _delegate(f"{what}: judged[{place}]", JudgeTrace.from_record, trace)
    for place, text in enumerate(record.get("replies", ())):
        _delegate(f"{what}: replies[{place}]", parse_reply, text)
    if record.get("reply") is not None:
        _delegate(f"{what}: reply", parse_reply, record["reply"])
    for place, candidate in enumerate(record.get("candidates", ())):
        _delegate(
            f"{what}: candidates[{place}]",
            lambda value: Candidate(**value),
            candidate,
        )
    for place, write in enumerate(record.get("writes", ())):
        if (write["item_id"] is None) != (write["version"] is None):
            raise FormatError(f"{what}: writes[{place}]: item_id and version are null together")
    if kind == "store" and record["source"] == record["target"]:
        raise FormatError(f"{what}: source and target are the same layer")
    names = [candidate["item_id"] for candidate in record.get("candidates", ())]
    if len(set(names)) != len(names):
        raise FormatError(f"{what}: candidates has the same item_id twice")


def encode_record(record: dict) -> bytes:
    """검사한 기록 한 줄(개행 포함). 칸이나 값의 꼴이 틀리면 BAD_REQUEST."""
    _check_line(record)
    return json_bytes(record) + b"\n"


def parse_records(data: bytes) -> list[dict]:
    """기록 파일 전체. 끝 줄에 개행이 없으면(쓰다 만 줄) BAD_REQUEST. 빈 bytes는 빈 목록이다."""
    if not isinstance(data, bytes):
        raise FormatError(f"{RECORDS_FILE}: takes bytes, not {type(data).__name__}")
    *lines, rest = data.split(b"\n")
    if rest:
        raise FormatError(f"{RECORDS_FILE}: the last line has no newline")
    records = []
    for number, line in enumerate(lines, 1):
        try:
            record = parse_json(line)
            _check_line(record)
        except FormatError as error:
            raise FormatError(f"{RECORDS_FILE} line {number}: {error.message}") from None
        records.append(record)
    return records


# --- 평문 ---------------------------------------------------------------------------

_ASSUMPTIONS = (
    "schema는 context별 low-rank 변화량이다(D-51의 추천안). 항목의 id와 version을 적는 것이 여기에 "
    "기댄다.",
    "정보 투입 구간과 과제 구간을 나눠 잰다(D-53의 추천안 (a)). feed-end와 question을 따로 두는 것이 "
    "여기에 기댄다.",
    "찾지 못했을 때 되묻고, 사용자의 답이나 조각 몇 개가 모이면 새 schema를 만든다(D-57의 추천안 "
    "(a)). replies와 reply가 여기에 기댄다.",
)
_DECIDED = (
    f"파일의 이름 {RECORDS_FILE}과 자리: run 폴더의 바로 아래다. outputs/는 시험대의 runtime이 봉인할 "
    "때 만들므로 그 안에 두지 않는다",
    "줄의 차례는 일이 끝난 차례다. 조각을 처리하며 옮긴 항목의 store 줄은 그 조각의 piece 줄보다 "
    "앞이다",
    "기록의 종류 일곱과 종류마다의 칸. 빠진 칸과 모르는 칸을 거부한다",
    "writes의 item_id와 version은 함께 null이거나 함께 값이다. loads와 items와 store 줄에서는 null을 "
    "받지 않는다",
    "writes의 steps는 1 이상이다. sleep의 steps는 0을 받는다(공고화할 것이 없던 Sleep)",
    "질문의 후보에 같은 항목이 두 번 있으면 거부한다. 판정 기록의 후보와 같은 규칙이다",
    "수는 정규 JSON에 쓸 수 있어야 한다. 실수 칸의 수는 유한하고 실수에 드는 크기다. 참거짓은 수가 아니다",
    "합계는 언제나 시험대의 장부에서 낸다. 두 곳에 있는 값은 잇고 견주려고 적는다",
)
_DIFFERENCES = (
    f"{_D21} 7.9절의 run 폴더 그림에 model_records.jsonl이 있다. 같은 그림에서 "
    "metrics.jsonl에 「학습 곡선, 호출별 시간과 token 수, 경우별 계산」을 적는다고 한다. "
    "지금 시험대의 metrics.jsonl에는 학습 곡선과 경우를 적는 길이 없다.",
)
_LIMITS = (
    "이 파일은 시험대의 실행기가 아직 쓰지도 읽지도 않는다. 여기에는 한 줄의 꼴과 검사만 있다.",
    "실행이 멈췄다 이어질 때 시험대의 대조는 이 파일을 보지 않는다.",
    "시험대의 runtime은 지금 sleep과 store의 요청을 받지 않는다(fcl/runtime/session.py의 _NOT_HERE_YET).",
    "앞의 저장본으로 되돌아감을 적는 종류는 아직 없다.",
    "줄끼리의 규칙(번호의 이어짐, 시계의 셈, arm 줄의 자리), 한 줄의 칸끼리의 규칙(판정의 root와 줄의 "
    "root 같은 것), 장부와의 대조는 여기서 보지 않는다.",
    "root의 목록에 같은 root가 두 번 있는지는 보지 않는다.",
    "base와 ctx-full은 이 파일을 쓰지 않는다. 그 설정을 시험대의 어댑터가 정하기 때문이다.",
)


def render() -> str:
    """대응표와 기록의 종류의 평문. 같은 자료면 늘 같은 글이다."""
    lines = [
        "학습 군이 남길 값과 시험대의 장부의 대응, 모델 쪽 기록 파일",
        "",
        "사용자의 확정 전인 가정에 기댄다.",
        *(f"- {item}" for item in _ASSUMPTIONS),
        "",
        "이 계약이 정한 것(문서에 없다).",
        *(f"- {item}" for item in _DECIDED),
        "",
        "문서의 차이",
        *(f"- {item}" for item in _DIFFERENCES),
        "",
        "한계",
        *(f"- {item}" for item in _LIMITS),
        "",
        f"대응표 {len(LEDGER_MAP)}줄(근거: {_D22} 3절 C3, {_D21} 7.9절). "
        + ", ".join(f"{s} {sum(row.state == s for row in LEDGER_MAP)}" for s in STATES),
        "시험대의 자리는 metrics.jsonl의 행.칸, 모델 쪽의 자리는 "
        f"{RECORDS_FILE}의 종류.칸이다. 상태는 시험대의 장부에 그 뜻의 칸이 있는가다.",
    ]
    for row in LEDGER_MAP:
        lines += [
            "",
            f"{row.number}. {row.what}",
            f"   상태: {row.state}",
            f"   시험대의 자리: {', '.join(row.bench) or '-'}",
            f"   모델 쪽의 자리: {', '.join(row.model) or '-'}",
            *([f"   까닭: {row.note}"] if row.note else []),
        ]
    lines += [
        "",
        f"기록의 종류 {len(RECORD_TYPES)}개",
        "모든 줄에 있는 칸",
        *(f"- {name}: {meaning}" for name, meaning in _COMMON.items()),
    ]
    for number, (kind, (when, fields)) in enumerate(_KINDS.items(), 1):
        lines += [
            "",
            f"{number}. {kind}: {when}",
            *(f"   {name}: {meaning}" for name, (_, meaning) in fields.items()),
        ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    print(render(), end="")

"""사용자 여정 UJ1 가운데 ①·②·④·⑪을 실제 명령으로 처음부터 끝까지 돈다(docs/21-p1-melete-mvp.md 8.1절).

    python -m experiments.p1.uj1.run_uj1 --model-dir <폴더> --base local:<모델 id>[@<revision>] \\
        --out <새 폴더> [--tokenizer <폴더>] [--arms base,ctx-full,hope,hope-nosleep,mel-full] [--device cpu]

arm마다 `fcl script`의 process 둘이다. 첫 process가 세션을 열고(①), 조각을 넣고(②), 질문 하나를 묻고(④),
저장하고 중단한다(⑪). 새 process가 이어받아 복원하고, 같은 질문을 다시 묻고, 그 칸의 과제를 모두 묻고
닫는다(⑪). hope-nosleep은 이어받은 뒤 한 조각을 철회·교체하고 feed를 닫아 과제를 묻는다. 모든 arm의
세션이 끝난 뒤에 arm마다 채점하고 원장에 줄을 붙인다. 시험대의 명령은 자식 process로만 부른다.

세계는 dev-A의 첫 seed 하나이고 렌더링은 obs, 칸은 in이다. ④에서 묻는 것은 그 칸의 첫 문항이다. 그것이 새
개체의 질문인지는 정답 쪽 파일에만 있어, 모든 실행이 끝난 뒤에 읽어 결과에 적는다.

`--out`에 쓰는 것: `uj1_result.json`(결과), `world/`, `scripts/`, `state/`, `runs/`, `ledger.tsv`(이번 실행의
원장. 저장소의 원장에는 쓰지 않는다).

arm의 상태

- PASS: 항목이 모두 맞다. 배선이 맞다는 뜻이고 답이 맞다는 뜻이 아니다.
- PLACEHOLDER: 항목이 모두 맞지만 그 군은 빈 자리다. 쓰지도 배우지도 답하지도 않았다. 군의 결과가 아니다.
- NOT RUN: `session start`가 GROUP_NOT_AVAILABLE 또는 ARM_NOT_AVAILABLE로 거부됐다.
- FAIL: 어긋난 항목이 있다. 앞 단계가 실패해 볼 것이 없는 항목도 FAIL이다.

종료 코드: 0 = 모두 PASS나 PLACEHOLDER, 1 = FAIL이 있다, 2 = 인자나 폴더가 틀렸다(아무것도 만들지 않는다),
4 = FAIL은 없고 NOT RUN이 있다.

무작위 초기화 소형 모델로 돈 결과는 배선의 확인이고 근거가 아니다.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True  # 코드 폴더에 파일이 생기면 그 run은 INVALID다

import argparse  # noqa: E402
import contextlib  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import signal  # noqa: E402
import subprocess  # noqa: E402
import time  # noqa: E402
from collections.abc import Callable, Mapping, Sequence  # noqa: E402
from dataclasses import dataclass  # noqa: E402
from pathlib import Path  # noqa: E402

import fcl  # noqa: E402
from fcl.bench.data.tokens import TokenCounter  # noqa: E402
from fcl.contracts import files, ledger, scoring, vocab  # noqa: E402
from fcl.contracts.errors import (  # noqa: E402
    ARM_NOT_AVAILABLE,
    GROUP_NOT_AVAILABLE,
    ContractError,
    FormatError,
)
from fcl.contracts.canon import json_bytes, parse_json, root_id  # noqa: E402
from fcl.model.data_ext.worlds import MadeWorld, make_world  # noqa: E402
from fcl.model.contracts.record_checks import check_against_ledger  # noqa: E402
from fcl.model.contracts.records import RECORDS_FILE, parse_records  # noqa: E402
from fcl.model.groups.binding import identify_run, registry_state  # noqa: E402
from fcl.model.groups.placeholder import MARKER_FILE  # noqa: E402

SCHEMA_VERSION = "fcl.model.uj1/v0"
RESULT_FILE = "uj1_result.json"
ROOT = Path(__file__).resolve().parents[3]  # 이 스크립트가 든 저장소(사본이면 사본)

PARTITION, SEED = "dev-A", 1_000_000
RENDERING, TIER = "obs", "in"
SNAPSHOT = "kept"
REPLACEMENT_TEXT = "A red cube rests on the wooden table."
GROUP_OF_ARM: Mapping[str, str] = {
    "base": "transformer", "ctx-full": "transformer",
    "hope": "hope", "hope-nosleep": "hope", "mel-full": "melete",
}  # fmt: skip

PASS, FAIL, NOT_RUN, PLACEHOLDER = "PASS", "FAIL", "NOT RUN", "PLACEHOLDER"
CHECKS = (
    "pid-changed", "state-restored", "answer-kept", "run-ok", "scored", "ledger-verified",
)  # fmt: skip
HOPE_CHECKS = (*CHECKS, "source-rebuilt", "model-records-matched")
PLACEHOLDER_CHECK = "placeholder-seen"
# 다시 물은 뒤의 답이 달라도 raw_text는 같다(처음 생성한 글이다). 그래서 다섯을 모두 견준다
ANSWER_FIELDS = ("item_id", "raw_text", "retry_texts", "answer_line", "response_kind")
ANSWER_KINDS = tuple(kind for kind in vocab.RESPONSE_KINDS if kind != "unavailable")

EXIT_DONE, EXIT_FAILED, EXIT_REFUSED, EXIT_NOT_RUN = 0, 1, 2, 4
LIMIT_S = 3600.0  # 자식 process 하나의 시간 한도
_STDERR_KEPT = 4000  # 글자. 뒤에서부터

NOTE_RANDOM = "근거 아님(무작위 초기화)"
NOTE_UNKNOWN_WEIGHTS = "채점한 run이 없어 가중치의 출처를 적지 못했다"
NOTE_NOT_TRANSFER = "④는 질문 하나의 배선만 보았다. 새 개체의 질문이 아니다"
NOTE_PLACEHOLDER = (
    "PLACEHOLDER는 빈 자리가 세션, 저장과 복원, 채점, 원장을 지났다는 뜻이다. 그 군의 결과가 아니다"
)
NOTE_NOT_RUN = "NOT RUN인 arm은 session start가 거부됐다. 각 항목에 거부 코드를 적었다"

_LOOK = (
    "import json, fcl; print(fcl.__file__, flush=True); "
    "from fcl.runtime.code_state import read_code_state; print(json.dumps(read_code_state()))"
)
_HEAD = re.compile(r"끝 hash: ([0-9a-f]{64})")
_BASE = re.compile(r"local:([^/@\s]+/[^/@\s]+)(?:@[0-9a-f]{40})?")


# --- 판정: 입력을 받아 상태를 준다. 파일을 읽지 않고 명령을 부르지 않는다 ---------------------------


@dataclass(frozen=True)
class Check:
    status: str
    why: str


def _judged(holds: bool, why: str) -> Check:
    return Check(PASS if holds else FAIL, why)


def pid_changed(script: int, start: int | None, resume: int | None) -> Check:
    """세션을 연 process와 이어받은 process가 다르고, 둘 다 이 스크립트가 아닌가."""
    holds = None not in (start, resume) and len({script, start, resume}) == 3
    return _judged(holds, f"start {start}, resume {resume}, script {script}")


def state_restored(
    saved: str | None,
    restored: str | None,
    *,
    saved_snapshot: str | None = None,
    saved_bundle: str | None = None,
    suspended: Mapping | None = None,
    resumed: Mapping | None = None,
    explicit: Mapping | None = None,
    suspend_event: Mapping | None = None,
    resume_event: Mapping | None = None,
    restore_events: Sequence[Mapping] | None = None,
    done_after_suspend: bool | None = None,
) -> Check:
    """저장·중단·자동 복원·명시적 복원이 같은 저장본을 가리키는가."""
    basic = saved is not None and saved == restored
    details_given = any(
        value is not None
        for value in (
            saved_snapshot, saved_bundle, suspended, resumed, explicit, suspend_event,
            resume_event, restore_events, done_after_suspend,
        )
    )
    if not details_given:
        return _judged(basic, f"save {saved}, restore {restored}")
    same = basic and saved_snapshot == SNAPSHOT and isinstance(saved_bundle, str)
    same = same and isinstance(suspended, Mapping) and suspended.get("run_state") == "SUSPENDED"
    same = same and isinstance(resumed, Mapping) and isinstance(explicit, Mapping)
    if same:
        same = same and isinstance(suspend_event, Mapping) and (
            suspend_event.get("snapshot") == saved_snapshot
            and suspend_event.get("bundle_sha256") == saved_bundle
            and suspend_event.get("state_digest") == saved
        )
        same = same and resumed.get("snapshot") == saved_snapshot and resumed.get("state_digest") == saved
        same = same and explicit.get("snapshot") == saved_snapshot and explicit.get("state_digest") == saved
        same = same and isinstance(resume_event, Mapping) and (
            resume_event.get("snapshot") == saved_snapshot
            and resume_event.get("bundle_sha256") == saved_bundle
        )
        same = same and isinstance(restore_events, Sequence) and len(restore_events) == 2
        if same:
            same = all(
                isinstance(found, Mapping)
                and found.get("snapshot") == saved_snapshot
                and found.get("bundle_sha256") == saved_bundle
                and found.get("state_digest") == saved
                for found in restore_events
            )
    same = same and done_after_suspend is False
    return _judged(
        same,
        f"save {saved}, restored {restored}; snapshot/bundle and suspend/resume/restore "
        f"{'match' if same else 'differ'}",
    )


def _result(record: Mapping | None) -> Mapping | None:
    """`fcl script` 줄의 결과. 없거나 객체가 아니면 None이다."""
    found = (record or {}).get("result") if isinstance(record, Mapping) else None
    return found if isinstance(found, Mapping) else None


def _line_codes(records: Sequence[Mapping | None]) -> list[int | None]:
    return [record.get("exit_code") if isinstance(record, Mapping) else None for record in records]


def _lines_succeeded(records: Sequence[Mapping | None], commands: Sequence[str]) -> bool:
    return len(records) == len(commands) and all(
        isinstance(record, Mapping)
        and type(record.get("line")) is int
        and record["line"] == number
        and record.get("command") == command
        and record.get("ok") is True
        and type(record.get("exit_code")) is int
        and record["exit_code"] == 0
        and record.get("error") is None
        and isinstance(record.get("result"), dict)
        for number, (record, command) in enumerate(zip(records, commands, strict=True), 1)
    )


def _is_sha256(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(vocab.SHA256_PATTERN, value) is not None


def _tasks_succeeded(result: Mapping | None, item_ids: Sequence[str]) -> bool:
    if not isinstance(result, Mapping) or (result.get("cell"), result.get("readout_mode")) != (TIER, "gen"):
        return False
    answers = result.get("answers")
    return (
        isinstance(answers, list)
        and len(answers) == len(item_ids)
        and [answer.get("item_id") for answer in answers if isinstance(answer, Mapping)] == list(item_ids)
        and all(
            isinstance(answer, Mapping)
            and answer.get("response_kind") in ANSWER_KINDS
            and all(name in answer for name in ANSWER_FIELDS)
            and (answer["answer_line"] is None or isinstance(answer["answer_line"], str))
            for answer in answers
        )
    )


def _one_event(events: Sequence[Mapping], name: str) -> Mapping | None:
    found = [row for row in events if row.get("event") == name]
    return found[0] if len(found) == 1 else None


def _feed_closes(events: Sequence[Mapping]) -> list[int]:
    return [
        index for index, row in enumerate(events)
        if (row.get("event"), row.get("segment")) == ("segment-close", "feed")
    ]


def _final_feed_state_matches(events: Sequence[Mapping], digest: str | None) -> bool:
    closes = _feed_closes(events)
    if len(closes) != 2 or digest is None:
        return False
    last_close = closes[-1]
    next_open = next(
        (row for row in events[last_close + 1:] if row.get("event") == "segment-open"), {}
    )
    return (
        next_open.get("segment") == "task"
        and events[last_close].get("state_digest") == digest == next_open.get("state_digest")
    )


def _jsonl(path: Path) -> list[dict]:
    """개행으로 끝나는 JSONL 파일을 읽는다."""
    data = path.read_bytes()
    if data and not data.endswith(b"\n"):
        raise ValueError("incomplete JSONL")
    rows = [json.loads(line) for line in data.splitlines()]
    if not all(isinstance(row, dict) for row in rows):
        raise ValueError("JSONL rows are objects")
    return rows


def answer_kept(first: Mapping | None, again: Mapping | None) -> Check:
    """앞 process의 답과 복원한 뒤의 답이 다섯 칸에서 같은가. 답의 글은 까닭에 싣지 않는다."""
    if first is None or again is None:
        return Check(FAIL, "답이 없다")
    different = [
        name for name in ANSWER_FIELDS
        if name not in first or name not in again or first[name] != again[name]
    ]  # fmt: skip
    return _judged(not different, f"다른 칸: {', '.join(different) or '없음'}")


def run_ok(
    codes: Sequence[int | None],
    done: Mapping | None,
    *,
    line_codes: Sequence[int | None] | None = None,
    expected_run_id: str | None = None,
    expected_world_hash: str | None = None,
    manifest: Mapping | None = None,
    flow_ok: bool | None = None,
) -> Check:
    """세션의 process 둘이 0으로 끝났고(한도를 넘겨 끝낸 것은 null이다) DONE이 OK인가."""
    if done is None:
        return Check(FAIL, f"DONE이 없다(종료 코드 {list(codes)})")
    good = list(codes) == [0, 0] and done.get("status") == "OK"
    if line_codes is not None:
        good = good and bool(line_codes) and all(code == 0 for code in line_codes)
    if expected_run_id is not None:
        good = good and done.get("run_id") == expected_run_id
        good = good and isinstance(manifest, Mapping) and manifest.get("run_id") == expected_run_id
    if expected_world_hash is not None:
        good = good and isinstance(manifest, Mapping) and (
            manifest.get("data", {}).get("world_sha256") == expected_world_hash
        )
    if flow_ok is not None:
        good = good and flow_ok
    return _judged(
        good,
        f"종료 코드 {list(codes)}, DONE {done.get('status')}: {done.get('reason')}"
        + (", script/result sequence matches" if good and line_codes is not None else ""),
    )


def scored(
    code: int | None,
    result: Mapping | None,
    *,
    meta: Mapping | None = None,
    item_ids: Sequence[str] | None = None,
) -> Check:
    """채점의 종료 코드가 0이고 INVALID의 사유가 없고 장부가 맞는가."""
    if not isinstance(result, Mapping):
        return Check(FAIL, f"채점 결과가 없거나 형식이 잘못됨(종료 코드 {code})")
    reasons, matched = result.get("invalid_reasons"), result.get("ledger_match")
    if not isinstance(reasons, list) or type(matched) is not bool:
        return Check(FAIL, f"채점 결과의 invalid_reasons 또는 ledger_match 형식이 잘못됨(종료 코드 {code})")
    good = code == 0 and reasons == [] and matched is True
    why = f"종료 코드 {code}, invalid_reasons {reasons}, ledger_match {matched}"
    if meta is not None or item_ids is not None:
        if not isinstance(meta, Mapping):
            return Check(FAIL, f"score_meta 형식이 잘못됨(종료 코드 {code})")
        expected = {
            "code_dirty": False,
            "weights_origin": "random-init",
            "rehearsal": True,
            "interim": False,
            "question_match": True,
            "stream_match": False,
            "evidence_eligible": False,
        }
        differences = [name for name, value in expected.items() if meta.get(name) != value]
        difference = meta.get("stream_difference")
        if (
            not isinstance(difference, Mapping)
            or difference.get("kind") != "rebuild"
            or difference.get("tier") != TIER
        ):
            differences.append("stream_difference")
        blockers = meta.get("evidence_blockers")
        if not isinstance(blockers, list) or not {"weights_origin", "stream_match"}.issubset(blockers):
            differences.append("evidence_blockers")
        if item_ids is not None:
            tiers = result.get("tiers")
            in_tier = tiers.get(TIER) if isinstance(tiers, Mapping) else None
            by_type = in_tier.get("by_type") if isinstance(in_tier, Mapping) else None
            if not isinstance(by_type, Mapping):
                differences.append("in tier")
            else:
                counts = [row.get("n") for row in by_type.values() if isinstance(row, Mapping)]
                if len(counts) != len(by_type) or any(type(count) is not int or count < 0 for count in counts):
                    differences.append("in question count format")
                elif sum(counts) != len(item_ids):
                    differences.append("in question count")
            items = result.get("items")
            if (
                not isinstance(items, list)
                or len(items) != len(item_ids)
                or any(not isinstance(row, Mapping) for row in items)
                or {row.get("item_id") for row in items if isinstance(row, Mapping)} != set(item_ids)
            ):
                differences.append("in question rows")
            if result.get("status") != "NOT RUN" or result.get("grade") != 0:
                differences.append("result grade/status")
        good = good and not differences
        why += f", score_meta differences {differences or 'none'}"
    return _judged(good, why)


def ledger_verified(
    appended: int | None,
    verified: int | None,
    run_ids: Sequence[str],
    run_id: str,
    *,
    require_head: bool = False,
    head: str | None = None,
    row: Mapping | None = None,
    expected_row: Mapping | None = None,
) -> Check:
    """줄을 붙인 것과 사슬의 확인이 0으로 끝났고 이 run의 줄이 하나 있는가."""
    rows = run_ids.count(run_id)
    good = appended == 0 and verified == 0 and rows == 1
    if require_head:
        good = good and isinstance(head, str) and bool(_HEAD.fullmatch(f"끝 hash: {head}"))
    if expected_row is not None:
        good = good and isinstance(row, Mapping) and all(row.get(name) == value for name, value in expected_row.items())
    return _judged(
        good,
        f"종료 코드 append {appended}, verify {verified}, 이 run의 줄 {rows}개"
        + (f", row fields {'match' if row is not None and expected_row is not None and all(row.get(k) == v for k, v in expected_row.items()) else 'differ'}" if expected_row is not None else ""),
    )


def placeholder_seen(
    kind: str | None, result: Mapping | None, done: Mapping | None, asked: int
) -> Check:
    """빈 자리의 run인가: 종류, 채점한 문항 0(물은 것은 `asked`개), 봉인된 표지."""
    valid_score = scored(0, result)
    if valid_score.status != PASS:
        return Check(FAIL, f"채점 결과가 유효하지 않다: {valid_score.why}")
    tiers = result.get("tiers")
    if not isinstance(tiers, Mapping):
        return Check(FAIL, "채점 결과의 tiers 형식이 잘못됨")
    n = given = 0
    for tier in tiers.values():
        if not isinstance(tier, Mapping) or not isinstance(tier.get("by_type"), Mapping):
            return Check(FAIL, "채점 결과의 by_type 형식이 잘못됨")
        for row in tier["by_type"].values():
            if not isinstance(row, Mapping) or "n" not in row or "scored" not in row:
                return Check(FAIL, "채점 결과의 문항 수가 빠짐")
            row_n, row_given = row["n"], row["scored"]
            if type(row_n) is not int or type(row_given) is not int:
                return Check(FAIL, "채점 결과의 문항 수 형식이 잘못됨")
            if not 0 <= row_given <= row_n:
                return Check(FAIL, "채점 결과의 문항 수 범위가 잘못됨")
            n += row_n
            given += row_given
    if not isinstance(done, Mapping) or not isinstance(done.get("outputs"), Mapping):
        return Check(FAIL, "DONE 또는 outputs 형식이 잘못됨")
    marked = MARKER_FILE in done["outputs"]
    return _judged(
        kind == "placeholder" and given == 0 and n == asked > 0 and marked,
        f"kind {kind}, scored {given}, n {n}(물은 문항 {asked}), DONE의 {MARKER_FILE} "
        f"{'있음' if marked else '없음'}",
    )


def refused_start(
    record: Mapping | None,
    expected: str,
    *,
    script_exit: int | None = None,
) -> Check:
    """`session start`가 예상한 코드로 거부됐으면 NOT RUN이다."""
    if not isinstance(record, Mapping):
        return Check(FAIL, f"session start의 {expected} 거부 응답이 없다")
    error = record.get("error")
    if not isinstance(error, Mapping):
        return Check(FAIL, f"session start의 {expected} 거부 응답이 없다")
    code, message = error.get("code"), error.get("message")
    matches = code == expected
    if script_exit is not None:
        matches = (
            matches
            and type(record.get("line")) is int and record["line"] == 1
            and record.get("command") == "session start"
            and record.get("ok") is False
            and type(record.get("exit_code")) is int and record["exit_code"] == 2
            and record.get("expected") is True
            and isinstance(message, str) and bool(message.strip())
            and type(script_exit) is int and script_exit == 0
        )
    elif "expected" in record:
        matches = matches and record.get("expected") is True
    status = NOT_RUN if matches else FAIL
    return Check(status, f"session start: {code if isinstance(code, str) else None}: "
                         f"{message if isinstance(message, str) else None}")


def _source_rebuilt(
    state_dir: Path,
    run_dir: Path,
    *,
    piece_ids: Sequence[str],
    root_a: str,
    root_b: str,
    root_c: str,
    k_w: int,
) -> Check:
    """SourceLedger·events·model records의 두 rebuild가 같은 live root를 썼는가."""
    try:
        source = _jsonl(state_dir / "source_ledger.jsonl")
        events = _jsonl(run_dir / "events.jsonl")
        records = parse_records((run_dir / RECORDS_FILE).read_bytes())
        count = len(piece_ids)
        if count < 2 or type(k_w) is not int or k_w < 1:
            return Check(FAIL, "source/rebuild 입력 개수 또는 k_w가 올바르지 않음")
        initial = source[:count]
        if len(initial) != count or any(row.get("action") != "add" for row in initial):
            return Check(FAIL, f"source ledger: 처음 {count}개 행이 add가 아님")
        roots = []
        for place, row in enumerate(initial):
            if row.get("origin") != "observed" or row.get("piece_id") != piece_ids[place]:
                return Check(FAIL, f"source ledger: add 행 {place + 1}의 ID가 다름")
            if root_id(row.get("piece_id"), row.get("text")) != row.get("root_id"):
                return Check(FAIL, f"source ledger: add 행 {place + 1}의 root가 다름")
            roots.append(row["root_id"])
        if len(set(roots)) != count or roots[:2] != [root_a, root_b]:
            return Check(FAIL, "source ledger: A/B root 순서 또는 고유성이 다름")
        if root_c in roots or root_a == root_b or root_b == root_c:
            return Check(FAIL, "source ledger: 교체 root가 기존 root와 겹침")
        operations = source[count:]
        if len(operations) != 2:
            return Check(FAIL, f"source ledger: 예상한 2개 변경 대신 {len(operations)}개")
        retract, replace = operations
        if (retract.get("action"), retract.get("root_id")) != ("retract", root_a):
            return Check(FAIL, f"source ledger: 철회 행 {count + 1}이 다름")
        if (
            replace.get("action"), replace.get("replaces"), replace.get("root_id")
        ) != ("replace", root_b, root_c):
            return Check(FAIL, f"source ledger: 교체 행 {count + 2}가 다름")
        replacement_piece_id = initial[1].get("piece_id")
        if (
            replace.get("origin") != "observed"
            or replace.get("piece_id") != replacement_piece_id
            or replace.get("text") != REPLACEMENT_TEXT
            or root_id(replace.get("piece_id"), replace.get("text")) != root_c
        ):
            return Check(FAIL, f"source ledger: 교체 행 {count + 2}의 origin/piece/text/root가 다름")

        rebuild_events = [row for row in events if row.get("event") == "rebuild"]
        expected_a = [root for root in roots if root != root_a]
        expected_c = [root_c if root == root_b else root for root in expected_a]
        event_shape = [
            (row.get("reason"), row.get("root_id"), row.get("count"))
            for row in rebuild_events
        ]
        if event_shape != [
            ("source_retract", root_a, count - 1),
            ("source_replace", root_b, count - 1),
        ]:
            return Check(FAIL, "events: rebuild order, root, or live count differs")

        pieces = [row for row in records if row["record_type"] == "piece"]
        rebuilds = [row for row in records if row["record_type"] == "rebuild"]
        feed_ends = [row for row in records if row["record_type"] == "feed-end"]
        if len(pieces) != count or len(rebuilds) != 2 or len(feed_ends) != 2:
            return Check(FAIL, "model records: piece, rebuild, or feed-end count differs")
        if [row["piece_id"] for row in pieces] != list(piece_ids):
            return Check(FAIL, "model records: piece order differs")
        if [row["root_id"] for row in pieces] != roots:
            return Check(FAIL, "model records: piece roots differ")
        for place, (record, root_set, removed, added) in enumerate(
            zip(rebuilds, (expected_a, expected_c), (root_a, root_b), (None, root_c), strict=True),
            start=1,
        ):
            writes = record.get("writes")
            if (
                record.get("root_id") != removed
                or record.get("replacement_root_id") != added
                or not isinstance(writes, list)
                or len(writes) != 1
                or writes[0].get("source_root_ids") != root_set
                or writes[0].get("steps") != k_w * (count - 1)
            ):
                return Check(FAIL, f"model records: rebuild {place} root set or step count differs")
            expected_experience = count if place == 1 else count + 1
            if record["clocks"].get("experience") != expected_experience:
                return Check(FAIL, f"model records: rebuild {place} experience clock differs")
            if record["clocks"].get("sleep") != 0:
                return Check(FAIL, f"model records: rebuild {place} Sleep clock is not zero")
        if feed_ends[0]["clocks"].get("experience") != count:
            return Check(FAIL, "model records: first feed-end experience clock differs")
        if feed_ends[1]["clocks"].get("experience") != count + 1:
            return Check(FAIL, "model records: reopened feed-end experience clock differs")
        if any(row["clocks"].get("sleep") != 0 for row in records):
            return Check(FAIL, "model records: Sleep clock is not zero")
        if [row["seq"] for row in records] != list(range(1, len(records) + 1)):
            return Check(FAIL, "model records: seq is not continuous")
        return Check(
            PASS,
            f"source add {count}, retract/replace 2; rebuild events/records 2; feed-end 2; "
            f"live after each rebuild {count - 1}; k_w {k_w}",
        )
    except Exception as error:
        code = error.code if isinstance(error, ContractError) else type(error).__name__
        return Check(FAIL, f"source/model records check failed ({code})")


def _model_records_matched(
    run_dir: Path,
    item_ids: Sequence[str] | None = None,
    first_answer: Mapping | None = None,
    *,
    again: Mapping | None = None,
    piece_count: int = 0,
    final_task_ids: Sequence[str] = (),
    before_answers: Sequence[Mapping] = (),
    after_answers: Sequence[Mapping] = (),
) -> Check:
    """DONE seal, defined run identity, event/questions and recorded metrics agree."""
    try:
        done = _json_file(run_dir / "DONE")
        if not isinstance(done, Mapping) or not isinstance(done.get("outputs"), Mapping):
            return Check(FAIL, "DONE outputs are absent or malformed")
        data = (run_dir / RECORDS_FILE).read_bytes()
        if done["outputs"].get(RECORDS_FILE) != hashlib.sha256(data).hexdigest():
            return Check(FAIL, "DONE model-record hash differs")
        rows = parse_records(data)
        metrics = ledger.parse_metrics((run_dir / "metrics.jsonl").read_bytes())
        check_against_ledger(rows, metrics)
        identity = identify_run(run_dir)
        if (identity.group, identity.arm, identity.kind) != ("hope", "hope-nosleep", "defined"):
            return Check(FAIL, "run identity is not the defined hope-nosleep arm")
        if (run_dir / "placeholder.json").exists():
            return Check(FAIL, "defined run has a placeholder marker")
        if not rows or rows[0]["record_type"] != "arm":
            return Check(FAIL, "model records have no leading arm row")
        if rows[0]["manifest"].get("name") != "hope-nosleep":
            return Check(FAIL, "model arm record names another arm")

        events = _jsonl(run_dir / "events.jsonl")
        asked = [row for row in events if row.get("event") == "asked"]
        event_ids = [row.get("item_id") for row in asked]
        question_ids = [row["item_id"] for row in rows if row["record_type"] == "question"]
        if event_ids != question_ids:
            return Check(FAIL, "asked events and model question order differ")
        if item_ids is not None:
            expected_ids = list(item_ids)
            if not expected_ids:
                return Check(FAIL, "there are no expected question IDs")
            first_item = expected_ids[0]
            before_rebuild = [first_item, first_item, *expected_ids]
            if event_ids != [*before_rebuild, *expected_ids]:
                return Check(FAIL, "asked event sequence does not cover both tasks and repeated item")

            feed_closes = _feed_closes(events)
            if len(feed_closes) != 2:
                return Check(FAIL, "expected two feed close events")
            final_asked = [
                row.get("item_id") for row in events[feed_closes[-1] + 1:]
                if row.get("event") == "asked"
            ]
            if final_asked != expected_ids or final_asked != list(final_task_ids):
                return Check(FAIL, "asked events after the final feed close differ from the last task")

            record_order = []
            for row in rows:
                kind = row["record_type"]
                if kind == "rebuild":
                    kind = "source_retract" if row["replacement_root_id"] is None else "source_replace"
                record_order.append((kind, row.get("item_id")))
            expected_order = [
                ("arm", None), *([("piece", None)] * piece_count), ("feed-end", None),
                *(("question", item_id) for item_id in before_rebuild),
                ("source_retract", None), ("source_replace", None), ("feed-end", None),
                *(("question", item_id) for item_id in final_asked),
            ]
            if record_order != expected_order:
                return Check(FAIL, "model feed, rebuild, and question order differs from the journey")
            generated = {
                (row.get("item_or_piece_id"), row.get("ask_index"))
                for row in metrics
                if row.get("row_type") == "call"
                and row.get("segment") == "task"
                and not row.get("probe")
                and row.get("call_kind") == "generate"
            }
            indices: dict[str, int] = {}
            required = set()
            for item_id in event_ids:
                indices[item_id] = indices.get(item_id, 0) + 1
                required.add((item_id, indices[item_id]))
            if not required.issubset(generated):
                return Check(FAIL, "a question request has no generate call")
            predictions = _jsonl(run_dir / scoring.PREDICTIONS_FILE)
            reasks = _jsonl(run_dir / "outputs" / "reasks.jsonl")
            prediction_ids = [row.get("item_id") for row in predictions]
            reask_order = [(row.get("item_id"), row.get("ask_index")) for row in reasks]
            expected_reask_order = [
                (first_item, 2),
                (first_item, 3),
                *((item_id, 4 if item_id == first_item else 2) for item_id in expected_ids),
            ]
            if (
                prediction_ids != expected_ids
                or any(row.get("tier") != TIER or row.get("response_kind") not in ANSWER_KINDS for row in predictions)
                or any(type(row.get("ask_index")) is not int for row in reasks)
                or reask_order != expected_reask_order
                or any(
                    row.get("tier") != TIER
                    or not isinstance(row.get("answer"), dict)
                    or row["answer"].get("response_kind") not in ANSWER_KINDS
                    for row in reasks
                )
            ):
                return Check(FAIL, "predictions/reasks order, counts or response kinds differ")
            if len(before_answers) != len(expected_ids) or len(after_answers) != len(expected_ids):
                return Check(FAIL, "CLI task answers do not cover the recorded reasks")
            replies = [again, before_answers[0], *after_answers]
            reask_events = [asked[1], asked[2], *asked[len(before_rebuild):]]
            for index, (row, reply, event) in enumerate(zip(reasks, replies, reask_events, strict=True)):
                recorded = row["answer"]
                # The CLI adds item_id to the runtime answer. The recorder puts it on the outer row.
                if (
                    not isinstance(reply, Mapping)
                    or reply.get("item_id") != row["item_id"]
                    or not _is_sha256(row.get("state_digest"))
                    or row["state_digest"] != event.get("state_digest")
                    or "answer_line" not in recorded
                    or (recorded["answer_line"] is not None and not isinstance(recorded["answer_line"], str))
                    or "answer_line" not in reply
                    or (reply["answer_line"] is not None and not isinstance(reply["answer_line"], str))
                    or json_bytes(recorded) != json_bytes({
                        name: value for name, value in reply.items() if name != "item_id"
                    })
                ):
                    return Check(FAIL, f"reask row {index} differs from its CLI answer or asked event")
            prediction = predictions[0]
            prediction_fields = ("raw_text", "retry_texts", "response_kind")
            if not isinstance(first_answer, Mapping) or first_answer.get("item_id") != first_item or any(
                name not in prediction or name not in first_answer or prediction[name] != first_answer[name]
                for name in prediction_fields
            ):
                return Check(FAIL, "first script answer and prediction differ")
            repeated_answer = reasks[0]["answer"]
            if any(prediction[name] != repeated_answer[name] for name in prediction_fields):
                return Check(FAIL, "first prediction and ask_index 2 answer differ")
            feed_rows = [
                index for index, row in enumerate(metrics)
                if row.get("row_type") == "segment" and row.get("segment") == "feed"
            ]
            task_rows = [
                index for index, row in enumerate(metrics)
                if row.get("row_type") == "segment" and row.get("segment") == "task"
            ]
            if len(feed_rows) != 2 or not task_rows or max(feed_rows) >= max(task_rows):
                return Check(FAIL, "task segment does not follow the final feed segment")
        return Check(PASS, f"DONE hash and model/metrics/question records match ({len(rows)} rows)")
    except Exception as error:
        code = error.code if isinstance(error, ContractError) else type(error).__name__
        return Check(FAIL, f"model-record check failed ({code})")


def names_of(arm: str) -> tuple[str, ...]:
    """그 arm의 항목."""
    if arm == "mel-full":
        return (*CHECKS, PLACEHOLDER_CHECK)
    if arm == "hope-nosleep":
        return HOPE_CHECKS
    return CHECKS


def status_of(arm: str, checks: Mapping[str, Check]) -> str:
    """항목들에서 arm의 상태. 빈 자리의 arm은 모두 맞아도 PASS가 아니다."""
    if set(checks) != set(names_of(arm)):
        return FAIL
    if all(check.status == NOT_RUN for check in checks.values()):
        return NOT_RUN
    if arm == "hope" or not all(check.status == PASS for check in checks.values()):
        return FAIL
    return PLACEHOLDER if arm == "mel-full" else PASS


def exit_code(statuses: Sequence[str]) -> int:
    if FAIL in statuses:
        return EXIT_FAILED
    return EXIT_NOT_RUN if NOT_RUN in statuses else EXIT_DONE


# --- 자식 process -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Ended:
    """끝난 명령. 시간 한도를 넘겨 끝낸 것은 `code`가 None이다."""

    code: int | None
    stdout: str
    stderr: str

    def records(self, *, strict: bool = False) -> list[dict]:
        """`fcl script`가 낸 줄들. 기본은 끊긴 줄을 버리고, strict는 형식 오류를 올린다."""
        if self.stdout == "":
            return []
        lines = self.stdout.split("\n")  # splitlines()는 답 안의 U+2028 같은 문자에서도 끊는다
        if self.stdout.endswith("\n"):
            lines.pop()
        found = []
        for line in lines:
            try:
                record = parse_json(line.encode("utf-8")) if strict else json.loads(line)
            except (FormatError, ValueError, RecursionError) as error:
                if strict:
                    raise ValueError("malformed fcl script output") from error
                continue
            if not isinstance(record, dict):
                if strict:
                    raise ValueError("fcl script output row is not an object")
                continue
            found.append(record)
        return found


def spawn(argv: Sequence[str], environ: Mapping[str, str], limit: float = LIMIT_S) -> Ended:
    """명령 하나를 자기 process group으로 돈다. 한도를 넘기면 그 group만 끝낸다."""
    child = subprocess.Popen(
        argv, cwd=ROOT, env=environ, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, start_new_session=True,
    )  # fmt: skip
    code: int | None = None
    try:
        out, err = child.communicate(timeout=limit)
        code = child.returncode
    except BaseException as error:  # 사람이 끊은 때에도 자식을 남기지 않는다
        with contextlib.suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGKILL)
        out, err = child.communicate()
        if not isinstance(error, subprocess.TimeoutExpired):
            raise
    return Ended(code, out.decode(errors="replace"), err.decode(errors="replace"))


def child_environ(out: Path) -> dict[str, str]:
    return {
        **os.environ, "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1",
        "FCL_RESULTS_DIR": str(out),
    }  # fmt: skip


def masker(out: Path, marks: Mapping[str, Path]) -> Callable[[str], str]:
    """글의 절대 경로를 바꾸는 함수: `out` 아래는 그 기준의 상대 경로로, `marks`의 폴더는 표지로.

    그 밖의 절대 경로는 마지막 이름만 남긴다.
    """
    named = [(path, mark) for mark, path in marks.items()] + [(out, "")]
    named.sort(key=lambda pair: len(str(pair[0])), reverse=True)
    rules = [(re.compile(re.escape(str(path)) + r"(?![\w-]|\.\w)"), mark) for path, mark in named]

    def mask(text: str) -> str:
        for path, mark in rules:
            if mark:
                text = path.sub(mark, text)
            else:
                text = re.sub(path.pattern + "/", "", text)
                text = path.sub(".", text)
        return re.sub(r"""(?<![\w.<>/-])/(?:[^\s"'`:,;()\[\]]*/)?([^\s"'`:,;()\[\]/]+)""",
                      r"<outside>/\1", text)  # fmt: skip

    return mask


# --- 실행 ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Plan:
    """검사를 지난 인자. 아직 아무것도 만들지 않았다."""

    arms: tuple[str, ...]
    out: Path
    model: Path
    tokenizer: Path
    base: str
    device: str
    counter: TokenCounter
    code: Mapping
    look: Ended


def _json_file(path: Path) -> dict | None:
    """파일의 JSON 객체. 없거나 읽히지 않으면 None이고, 그것을 보는 항목이 FAIL이 된다."""
    try:
        found = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) else None


def _sha256(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _safe_records(run_dir: Path) -> list[dict]:
    try:
        return parse_records((run_dir / RECORDS_FILE).read_bytes())
    except (ContractError, OSError, ValueError):
        return []


class Journey:
    def __init__(self, plan: Plan):
        self.plan, self.out = plan, plan.out
        self.mask = masker(
            plan.out, {"<model>": plan.model, "<tokenizer>": plan.tokenizer, "<code>": ROOT}
        )
        self.commands: list[dict] = []
        self.seen: dict[str, dict] = {arm: {} for arm in plan.arms}  # arm마다 모은 사실
        self.head: str | None = None  # 원장의 끝 hash
        self.append_heads: dict[str, str | None] = {}
        self.ledger_rows: list[dict] = []

    # 자리

    def run_id(self, arm: str) -> str:
        return f"uj1-{arm}"

    def run_dir(self, arm: str) -> Path:
        return self.out / "runs" / self.run_id(arm)

    # 명령

    def note(self, arm: str | None, argv: Sequence, ended: Ended, seconds: float, **more) -> None:
        record = {
            "arm": arm, "argv": [self.mask(str(word)) for word in argv], "exit_code": ended.code,
            "timed_out": ended.code is None, "seconds": round(seconds, 1), **more,
        }  # fmt: skip
        if ended.code != 0:
            record["stderr"] = self.mask(ended.stderr)[-_STDERR_KEPT:]
        self.commands.append(record)

    def command(self, arm: str | None, program: str, *words: object) -> Ended:
        """`program`은 이 Python과 같은 환경의 명령이다."""
        given, started = [str(word) for word in words], time.monotonic()
        path = Path(sys.executable).with_name(program)
        ended = spawn([str(path), *given], child_environ(self.out))
        self.note(arm, [program, *given], ended, time.monotonic() - started)
        return ended

    def script(self, arm: str, name: str, lines: Sequence[Sequence], refused: str | None = None):
        """줄들을 파일로 써 `fcl script`로 돈다. (끝, 줄마다의 레코드나 None)을 준다."""
        path = self.out / "scripts" / f"{arm}-{name}.jsonl"
        path.parent.mkdir(exist_ok=True)
        argvs = [[str(word) for word in line] for line in lines]
        given = [{"argv": a, "expect_error": refused} if refused else a for a in argvs]
        path.write_text(
            "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in given), encoding="utf-8"
        )
        ended = self.command(arm, "fcl", "script", "--file", path)
        try:
            strict_records = ended.records(strict=True)
        except ValueError:
            strict_records = []
            framed = False
        else:
            framed = len(strict_records) == len(argvs) and all(
                type(record.get("line")) is int and record["line"] == number
                for number, record in enumerate(strict_records, 1)
            )
        if framed:
            found = summary_records = strict_records
        else:
            by_line = {}
            for record in ended.records():
                number = record.get("line")
                if type(number) is int:
                    by_line[number] = None if number in by_line else record
            summary_records = [by_line.get(number) for number in range(1, len(argvs) + 1)]
            found = [None] * len(argvs)
        summaries = []
        for argv, record in zip(argvs, summary_records, strict=True):
            record = record or {}
            code, expected, error = record.get("exit_code"), record.get("expected"), record.get("error")
            if isinstance(error, Mapping):
                error = {name: self.mask(value) for name, value in error.items() if isinstance(value, str)}
            elif error is not None:
                error = {"message": "malformed error response"}
            summaries.append({
                "argv": [self.mask(word) for word in argv],
                "exit_code": code if type(code) is int and code.bit_length() <= 32 else None,
                "expected": expected if type(expected) is bool else None,
                "error": error,
            })
        self.commands[-1]["lines"] = summaries
        return ended, found

    # 세션

    def opening(self, arm: str, world: MadeWorld) -> tuple:
        plan = self.plan
        return (
            "session", "start", "--group", GROUP_OF_ARM[arm], "--arm", arm, "--base", plan.base,
            "--model-dir", plan.model, "--device", plan.device, "--state", self.out / "state" / arm,
            "--runs-dir", self.out / "runs", "--run-id", self.run_id(arm), "--world-dir", world.folder,
            "--rendering", RENDERING, "--volume", TIER, "--on-stop", "suspend",
        )  # fmt: skip

    def sessions(self, arm: str, world: MadeWorld, item: str) -> None:
        """①②④⑪을 process 둘로 돈다. 첫 process가 실패하면 둘째는 돌지 않는다."""
        seen = self.seen[arm]
        seen["flow_ok"] = False
        seen["world_hash"] = world.world_sha256
        if arm == "hope-nosleep":
            self.hope_sessions(world, item)
            return
        transformer = GROUP_OF_ARM[arm] == "transformer"
        on = ("--state", self.out / "state" / arm)
        questions = world.folder / files.QUESTION_FILES["gen"]
        ask = ("ask", *on, "--set", questions, "--item", item, "--trace")
        close = ("experience", "close", *on)
        first, rows = self.script(arm, "first", [
            self.opening(arm, world),
            ("experience", "add", *on, "--session-file", world.folder / files.STREAM_FILES[RENDERING]),
            close, ask,
            ("save", *on, "--snapshot", SNAPSHOT),
            ("session", "stop", *on),
        ])  # fmt: skip
        seen["answer"], seen["saved"] = _answer(rows[3]), _digest(rows[4])
        seen["codes"] = [first.code]
        seen["line_codes"] = _line_codes(rows)
        first_commands = (
            "session start", "experience add", "experience close", "ask", "save", "session stop",
        )
        if first.code != 0 or not _lines_succeeded(rows, first_commands):
            return
        if transformer:
            cut = files.read_cuts(world.folder / files.CUTS_FILE)[RENDERING][TIER]
            item_ids, piece_count = cut["item_ids"], cut["pieces"]
            run_id = self.run_id(arm)
            start, added, saved, stop = (rows[index]["result"] for index in (0, 1, 4, 5))
            pieces = added.get("pieces")
            if not (
                (start.get("run_id"), start.get("group"), start.get("arm")) == (run_id, "transformer", arm)
                and _is_sha256(start.get("state_digest"))
                and added.get("cell") == TIER
                and type(added.get("added")) is int and added["added"] == piece_count
                and isinstance(pieces, list) and len(pieces) == piece_count
                and all(
                    isinstance(piece, Mapping)
                    and isinstance(piece.get("piece_id"), str) and bool(piece["piece_id"])
                    and _is_sha256(piece.get("root_id"))
                    for piece in pieces
                )
                and _is_sha256(seen["saved"])
                and _digest(rows[2]) == seen["saved"]
                and _tasks_succeeded(rows[3]["result"], (item,))
                and saved.get("snapshot") == SNAPSHOT
                and _is_sha256(saved.get("bundle_sha256"))
                and stop.get("run_id") == run_id
                and stop.get("run_state") == "SUSPENDED"
                and "done" not in stop
            ):
                return
        second, rows = self.script(arm, "second", [
            ("session", "resume", *on, "--run", self.run_dir(arm), "--model-dir", self.plan.model,
             "--on-stop", "close"),
            ("restore", *on, "--snapshot", SNAPSHOT),
            close, ask,
            ("task", *on, "--set", questions),
            ("session", "stop", *on),
        ])  # fmt: skip
        seen["codes"].append(second.code)
        seen["line_codes"].extend(_line_codes(rows))
        seen["restored"], seen["again"] = _digest(rows[1]), _answer(rows[3])
        second_commands = (
            "session resume", "restore", "experience close", "ask", "task", "session stop",
        )
        if second.code != 0 or not _lines_succeeded(rows, second_commands):
            return
        if transformer:
            resume, restored, stop = (rows[index]["result"] for index in (0, 1, 5))
            resumed = resume.get("restored")
            done = stop.get("done")
            if not (
                (resume.get("run_id"), resume.get("group"), resume.get("arm")) == (run_id, "transformer", arm)
                and _is_sha256(resume.get("state_digest"))
                and resume.get("cell") == restored.get("cell") == TIER
                and isinstance(resumed, Mapping)
                and resumed.get("snapshot") == restored.get("snapshot") == SNAPSHOT
                and resumed.get("state_digest") == seen["restored"] == seen["saved"]
                and type(resumed.get("pieces")) is int and resumed["pieces"] == piece_count
                and type(restored.get("pieces")) is int and restored["pieces"] == piece_count
                and _digest(rows[2]) == seen["restored"]
                and _tasks_succeeded(rows[3]["result"], (item,))
                and _tasks_succeeded(rows[4]["result"], item_ids)
                and stop.get("run_id") == run_id
                and stop.get("run_state") == "OK"
                and isinstance(done, Mapping) and done.get("status") == "OK"
            ):
                return
        seen["flow_ok"] = True

    def hope_sessions(self, world: MadeWorld, item: str) -> None:
        """HOPE의 ①②④⑪ 및 철회·교체 경로를 두 개의 fcl script로 실행한다."""
        plan = self.plan
        arm = "hope-nosleep"
        seen = self.seen[arm]
        on = ("--state", self.out / "state" / arm)
        questions = world.folder / files.QUESTION_FILES["gen"]
        ask = ("ask", *on, "--set", questions, "--item", item, "--trace")
        close = ("experience", "close", *on)
        cut = files.read_cuts(world.folder / files.CUTS_FILE)[RENDERING][TIER]
        item_ids = tuple(cut["item_ids"])
        piece_count = cut["pieces"]
        seen.update(item_ids=item_ids, piece_count=piece_count)

        first, rows = self.script(arm, "first", [
            (*self.opening(arm, world), "--mode", "gen"),
            ("experience", "add", *on, "--session-file", world.folder / files.STREAM_FILES[RENDERING]),
            close, ask,
            ("save", *on, "--snapshot", SNAPSHOT),
            ("session", "stop", *on),
        ])  # fmt: skip
        seen["answer"] = _answer(rows[3])
        save_result = _result(rows[4])
        seen["saved"] = _digest(rows[4])
        seen["saved_snapshot"] = save_result.get("snapshot") if save_result else None
        seen["saved_bundle"] = save_result.get("bundle_sha256") if save_result else None
        seen["codes"] = [first.code]
        seen["line_codes"] = _line_codes(rows)
        seen["done_after_suspend"] = (self.run_dir(arm) / "DONE").exists()
        start_result = _result(rows[0])
        add_result = _result(rows[1])
        stop_result = _result(rows[5])
        seen["first_stop"] = stop_result
        pieces = add_result.get("pieces") if add_result else None
        served_w = start_result.get("served_w") if start_result else None
        seen["served_w"] = served_w
        first_commands = ("session start", "experience add", "experience close", "ask", "save", "session stop")
        if first.code != 0 or not _lines_succeeded(rows, first_commands):
            seen["first_flow_ok"] = False
            return
        if (
            not isinstance(start_result, Mapping)
            or not isinstance(add_result, Mapping)
            or add_result.get("added") != piece_count
            or not isinstance(pieces, list)
            or len(pieces) != piece_count
            or type(served_w) is not int
            or not 2 <= served_w
            or not isinstance(save_result, Mapping)
            or seen["saved_snapshot"] != SNAPSHOT
            or not isinstance(seen["saved_bundle"], str)
            or not seen["saved_bundle"]
            or seen["saved"] is None
            or _digest(rows[2]) != seen["saved"]
            or not _tasks_succeeded(_result(rows[3]), (item,))
            or not isinstance(stop_result, Mapping)
            or stop_result.get("run_state") != "SUSPENDED"
            or start_result.get("run_id") != self.run_id(arm)
            or (start_result.get("group"), start_result.get("arm")) != ("hope", arm)
            or _digest(rows[0]) is None
            or stop_result.get("run_id") != self.run_id(arm)
            or "done" in stop_result
            or (self.run_dir(arm) / "DONE").exists()
        ):
            seen["first_flow_ok"] = False
            return
        roots = [piece.get("root_id") for piece in pieces if isinstance(piece, Mapping)]
        piece_ids = [piece.get("piece_id") for piece in pieces if isinstance(piece, Mapping)]
        if (
            len(roots) != piece_count
            or len(piece_ids) != piece_count
            or not all(isinstance(value, str) and value for value in roots + piece_ids)
            or len(set(roots)) != piece_count
            or len(set(piece_ids)) != piece_count
        ):
            seen["first_flow_ok"] = False
            return
        stream = files.read_stream(world.folder / files.STREAM_FILES[RENDERING])
        by_piece = {piece.piece_id: piece for piece in stream[:piece_count]}
        if any(piece_id not in by_piece for piece_id in piece_ids):
            seen["first_flow_ok"] = False
            return
        expected_roots = [root_id(piece_id, by_piece[piece_id].text) for piece_id in piece_ids]
        if roots != expected_roots:
            seen["first_flow_ok"] = False
            return
        root_a, root_b = roots[:2]
        replacement_root = root_id(piece_ids[1], REPLACEMENT_TEXT)
        if replacement_root in roots or by_piece[piece_ids[1]].text == REPLACEMENT_TEXT:
            seen["first_flow_ok"] = False
            return
        token_count = TokenCounter(plan.model).count(REPLACEMENT_TEXT)
        if not 2 <= token_count <= served_w:
            seen["first_flow_ok"] = False
            return
        seen.update(
            roots=roots, piece_ids=piece_ids, root_a=root_a, root_b=root_b,
            root_c=replacement_root, first_flow_ok=True,
        )
        suspend_event = self._events(arm)
        suspends = [row for row in suspend_event if row.get("event") == "suspend"]
        if len(suspends) != 1:
            seen["first_flow_ok"] = False
            return
        seen["suspend_event"] = suspends[0]
        if (
            suspends[0].get("snapshot") != seen["saved_snapshot"]
            or suspends[0].get("bundle_sha256") != seen["saved_bundle"]
            or suspends[0].get("state_digest") != seen["saved"]
        ):
            seen["first_flow_ok"] = False
            return
        replacement = self.out / "scripts" / "hope-nosleep-replacement.txt"
        replacement.write_bytes(REPLACEMENT_TEXT.encode("utf-8"))
        if replacement.read_bytes() != REPLACEMENT_TEXT.encode("utf-8"):
            seen["first_flow_ok"] = False
            return

        second, rows = self.script(arm, "second", [
            ("session", "resume", *on, "--run", self.run_dir(arm), "--model-dir", plan.model,
             "--on-stop", "close"),
            ("restore", *on, "--snapshot", SNAPSHOT),
            close, ask,
            ("task", *on, "--set", questions),
            ("source", "retract", *on, "--root", root_a),
            ("source", "replace", *on, "--root", root_b, "--file", replacement),
            close,
            ("task", *on, "--set", questions),
            ("session", "stop", *on),
        ])  # fmt: skip
        seen["codes"].append(second.code)
        seen["line_codes"] = [*seen["line_codes"], *_line_codes(rows)]
        resume_result = _result(rows[0])
        seen["resume_run_id"] = resume_result.get("run_id") if resume_result else None
        seen["resume_restored"] = resume_result.get("restored") if resume_result else None
        explicit_result = _result(rows[1])
        seen["explicit_restored"] = explicit_result
        seen["restored"] = _digest(rows[1])
        seen["closed_after_restore"] = _digest(rows[2])
        again_result = _result(rows[3])
        again_ok = _tasks_succeeded(again_result, (item,))
        seen["again"] = again_result["answers"][0] if again_ok else _answer(rows[3])
        seen["second_stop"] = _result(rows[9])
        retract_result = _result(rows[5])
        replace_result = _result(rows[6])
        seen["rebuild_cli_ok"] = (
            isinstance(retract_result, Mapping)
            and retract_result.get("retracted_root_id") == root_a
            and retract_result.get("pieces") == piece_count - 1
            and _digest(rows[5]) is not None
            and isinstance(replace_result, Mapping)
            and replace_result.get("retracted_root_id") == root_b
            and replace_result.get("root_id") == replacement_root
            and replace_result.get("pieces") == piece_count - 1
            and _digest(rows[6]) is not None
        )
        before_task, after_task = _result(rows[4]), _result(rows[8])
        before_answers = before_task["answers"] if _tasks_succeeded(before_task, item_ids) else []
        after_answers = after_task["answers"] if _tasks_succeeded(after_task, item_ids) else []
        seen.update(before_answers=before_answers, after_answers=after_answers)
        seen["final_task_ids"] = [answer["item_id"] for answer in after_answers]
        seen["tasks_ok"] = bool(before_answers and after_answers)
        events = self._events(arm)
        seen["resume_event"] = _one_event(events, "resume")
        seen["restore_events"] = [row for row in events if row.get("event") == "restore"]
        final_stop = seen["second_stop"]
        resumed = seen["resume_restored"]
        second_commands = (
            "session resume", "restore", "experience close", "ask", "task", "source retract",
            "source replace", "experience close", "task", "session stop",
        )
        seen["flow_ok"] = (
            second.code == 0
            and _lines_succeeded(rows, second_commands)
            and seen.get("first_flow_ok") is True
            and seen.get("rebuild_cli_ok") is True
            and seen["closed_after_restore"] == seen["saved"]
            and again_ok
            and seen["tasks_ok"]
            and seen["resume_run_id"] == self.run_id(arm)
            and isinstance(resumed, Mapping)
            and resumed.get("snapshot") == SNAPSHOT
            and resumed.get("state_digest") == seen["saved"]
            and resumed.get("pieces") == piece_count
            and isinstance(explicit_result, Mapping)
            and explicit_result.get("snapshot") == SNAPSHOT
            and seen["restored"] == seen["saved"]
            and explicit_result.get("pieces") == piece_count
            and _final_feed_state_matches(events, _digest(rows[7]))
            and isinstance(final_stop, Mapping)
            and final_stop.get("run_id") == self.run_id(arm)
            and final_stop.get("run_state") == "OK"
            and isinstance(final_stop.get("done"), Mapping)
            and final_stop["done"].get("status") == "OK"
        )

    def _events(self, arm: str) -> list[dict]:
        try:
            return _jsonl(self.run_dir(arm) / "events.jsonl")
        except Exception:
            return []

    def unavailable(self, arm: str, world: MadeWorld, expected: str) -> Check:
        """실제 명령이 예상한 코드로 거부하는지 본다."""
        ended, (record,) = self.script(
            arm, "start", [self.opening(arm, world)], refused=expected
        )
        found = refused_start(record, expected, script_exit=ended.code)
        if ended.code is None:
            found = Check(FAIL, f"session start script timed out; expected {expected}")
        if self.run_dir(arm).exists() or (self.out / "state" / arm).exists():
            found = Check(FAIL, f"session start refusal {expected} left run/state output")
        return Check(found.status, self.mask(found.why))

    # 채점과 원장

    def score(self, arm: str, world: MadeWorld) -> None:
        run, seen = self.run_dir(arm), self.seen[arm]
        oracle = ("--oracle-dir", world.folder / "oracle")
        if arm == "hope-nosleep":
            scored_command = self.command(
                arm, "fcl-eval", "score", "--run-dir", run, *oracle, "--mode", "gen",
            )
        else:
            scored_command = self.command(arm, "fcl", "report", "--run", run, *oracle, "--json")
        seen["scored_with"] = scored_command.code
        try:
            seen["result"] = scoring.read_result(run / scoring.RESULT_FILE)
        except (ContractError, OSError):
            return
        if arm == "hope-nosleep":
            seen["score_meta"] = _json_file(run / "score_meta.json")
            should_append = scored(
                scored_command.code, seen["result"],
                meta=seen["score_meta"], item_ids=seen.get("item_ids"),
            ).status == PASS
        else:
            should_append = (
                scored_command.code == 0
                and isinstance(seen["result"], Mapping)
                and seen["result"].get("invalid_reasons") == []
                and seen["result"].get("ledger_match") is True
            )
        if not should_append:
            return
        added = self.command(
            arm, "fcl-eval", "ledger", "append", "--run-dir", run, *oracle,
            "--ledger", self.ledger, "--phase", "P0",
        )  # fmt: skip
        seen["appended"] = added.code
        told = _HEAD.search(added.stdout)
        self.append_heads[self.run_id(arm)] = told[1] if told else None
        if told:
            self.head = told[1]

    @property
    def ledger(self) -> Path:
        return self.out / "ledger.tsv"

    def verify(self) -> tuple[int | None, list[str]]:
        """(사슬의 확인의 종료 코드, 원장의 줄마다의 run id). 끝 줄은 밖에 적어 둔 끝 hash로 본다."""
        self.ledger_rows = []
        if not self.ledger.exists():
            return None, []
        head = () if self.head is None else ("--expected-head", self.head)
        argv = ("fcl-eval", "ledger", "verify", "--ledger", self.ledger, *head)
        record_index = len(self.commands)
        ended = self.command(None, *argv)
        if ended.code != 0:
            return ended.code if ended.code is not None else EXIT_FAILED, []
        if (
            len(self.commands) != record_index + 1
            or self.commands[record_index]["argv"] != [self.mask(str(word)) for word in argv]
            or self.commands[record_index]["exit_code"] != 0
        ):
            return EXIT_FAILED, []
        try:
            self.ledger_rows = ledger.verify_ledger(self.ledger.read_bytes(), expected_head=self.head)
        except (ContractError, OSError):
            return EXIT_FAILED, []
        return ended.code, [row["run_id"] for row in self.ledger_rows]

    # 판정

    def pids(self, arm: str) -> dict[str, int | None]:
        """run의 이벤트에서 세션을 연 process와 이어받은 process. 하나가 아니면 null이다."""
        found: dict[str, list] = {"start": [], "resume": []}
        with contextlib.suppress(OSError, ValueError):
            for line in (self.run_dir(arm) / "events.jsonl").read_bytes().splitlines():
                event = json.loads(line)
                if event["event"] in found:
                    found[event["event"]].append(event.get("pid"))
        return {name: pids[0] if len(pids) == 1 else None for name, pids in found.items()}

    def judge(self, arm: str, verified: tuple[int | None, list[str]], asked: int) -> dict[str, Check]:
        seen, pids = self.seen[arm], self.pids(arm)
        run = self.run_dir(arm)
        done, result = _json_file(run / "DONE"), seen.get("result")
        manifest = _json_file(run / "manifest.json")
        restore_facts = {}
        if arm == "hope-nosleep":
            restore_facts = {
                "saved_snapshot": seen.get("saved_snapshot"),
                "saved_bundle": seen.get("saved_bundle"),
                "suspended": seen.get("first_stop"),
                "resumed": seen.get("resume_restored"),
                "explicit": seen.get("explicit_restored"),
                "suspend_event": seen.get("suspend_event"),
                "resume_event": seen.get("resume_event"),
                "restore_events": seen.get("restore_events"),
                "done_after_suspend": seen.get("done_after_suspend"),
            }
        found = {
            "pid-changed": pid_changed(os.getpid(), pids["start"], pids["resume"]),
            "state-restored": state_restored(seen.get("saved"), seen.get("restored"), **restore_facts),
            "answer-kept": answer_kept(seen.get("answer"), seen.get("again")),
            "run-ok": run_ok(
                seen.get("codes", []), done,
                line_codes=seen.get("line_codes", []),
                expected_run_id=self.run_id(arm),
                expected_world_hash=seen.get("world_hash"),
                manifest=manifest,
                flow_ok=seen.get("flow_ok", False),
            ),
            "scored": scored(
                seen.get("scored_with"), result,
                meta=seen.get("score_meta") if arm == "hope-nosleep" else None,
                item_ids=seen.get("item_ids") if arm == "hope-nosleep" else None,
            ),
            "ledger-verified": self._ledger_check(arm, verified),
        }
        if arm == "hope-nosleep":
            records = _safe_records(run)
            arm_manifest = records[0].get("manifest", {}) if records else {}
            found["source-rebuilt"] = _source_rebuilt(
                self.out / "state" / arm, run,
                piece_ids=seen.get("piece_ids", ()),
                root_a=seen.get("root_a", ""),
                root_b=seen.get("root_b", ""),
                root_c=seen.get("root_c", ""),
                k_w=arm_manifest.get("k_w") if isinstance(arm_manifest, Mapping) else 0,
            )
            found["model-records-matched"] = _model_records_matched(
                run, seen.get("item_ids"), seen.get("answer"), again=seen.get("again"),
                piece_count=seen.get("piece_count", 0), final_task_ids=seen.get("final_task_ids", ()),
                before_answers=seen.get("before_answers", ()), after_answers=seen.get("after_answers", ()),
            )
        if PLACEHOLDER_CHECK in names_of(arm):
            try:
                kind = identify_run(run).kind
            except (ContractError, OSError, ValueError):
                kind = None
            found[PLACEHOLDER_CHECK] = placeholder_seen(kind, result, done, asked)
        return {name: Check(check.status, self.mask(check.why)) for name, check in found.items()}

    def _ledger_check(self, arm: str, verified: tuple[int | None, list[str]]) -> Check:
        run_id = self.run_id(arm)
        row = next((entry for entry in self.ledger_rows if entry.get("run_id") == run_id), None)
        expected = None
        if arm == "hope-nosleep":
            run = self.run_dir(arm)
            expected = {
                "phase": "P0",
                "status": "OK",
                "group": "hope",
                "arm": "hope-nosleep",
                "tiers": TIER,
                "manifest_sha256": _sha256(run / "manifest.json"),
                "metrics_sha256": _sha256(run / "metrics.jsonl"),
                "result_sha256": _sha256(run / scoring.RESULT_FILE),
            }
        return ledger_verified(
            self.seen[arm].get("appended"), *verified, run_id,
            require_head=True, head=self.append_heads.get(run_id), row=row, expected_row=expected,
        )

    # 전체

    def run(self) -> dict:
        plan = self.plan
        self.out.mkdir(parents=True)
        self.note(None, ["python", "-c", _LOOK], plan.look, 0.0)
        world = make_world(PARTITION, SEED, plan.counter, self.out / "world")
        cell = files.read_cuts(world.folder / files.CUTS_FILE)[RENDERING][TIER]
        item_ids = tuple(cell["item_ids"])
        piece_count = cell["pieces"]

        fixed: dict[str, Check] = {}  # 돌지 않은 arm의 모든 항목
        if piece_count < 2 or not item_ids:
            fixed.update({arm: Check(FAIL, "obs/in에는 조각 2개와 문항 1개 이상이 필요함") for arm in plan.arms})
        for arm in plan.arms:
            if arm in fixed:
                continue
            if GROUP_OF_ARM[arm] != "transformer":
                try:
                    state = registry_state()
                except ContractError as error:  # 반만 열린 등록표
                    fixed[arm] = Check(FAIL, str(error))
                    continue
                if state == "closed":
                    fixed[arm] = self.unavailable(arm, world, GROUP_NOT_AVAILABLE)
                    continue
                if arm == "hope":
                    fixed[arm] = self.unavailable(arm, world, ARM_NOT_AVAILABLE)
                    continue
                if arm == "mel-full" and state == "hope-only":
                    fixed[arm] = self.unavailable(arm, world, GROUP_NOT_AVAILABLE)
                    continue
            self.sessions(arm, world, item_ids[0])
        ran = [arm for arm in plan.arms if arm not in fixed]
        for arm in ran:
            self.score(arm, world)
        verified = self.verify()
        expected_rows = [(self.run_id(arm), arm) for arm in ran]
        ledger_rows = [(row["run_id"], row["arm"]) for row in self.ledger_rows]
        if ran:
            ledger_order_ok = (
                self.head is not None
                and type(verified[0]) is int and verified[0] == 0
                and ledger_rows == expected_rows
            )
        else:
            ledger_order_ok = not self.ledger.exists() and verified[0] is None and ledger_rows == []

        arms = {}
        for arm in plan.arms:
            if arm in fixed:
                checks, pids = dict.fromkeys(names_of(arm), fixed[arm]), None
            else:
                checks = self.judge(arm, verified, len(item_ids))
                pids = {"script": os.getpid(), **self.pids(arm)}
            if not ledger_order_ok:
                checks["ledger-verified"] = Check(
                    FAIL,
                    f"verify exit {verified[0]}, ledger exists {self.ledger.exists()}, "
                    f"final head present {self.head is not None}, ledger rows {ledger_rows}, "
                    f"expected {expected_rows}",
                )
            arms[arm] = {
                "group": GROUP_OF_ARM[arm],
                "status": status_of(arm, checks),
                "checks": {name: vars(check) for name, check in checks.items()},
                "pids": pids,
                "run_id": None if arm in fixed else self.run_id(arm),
            }
        asked_type, asked_subtype = _kind_of(world, item_ids[0]) if item_ids else (None, None)
        rehearsal, model = self.facts(ran)
        record = {
            "schema_version": SCHEMA_VERSION,
            "exit_code": exit_code([found["status"] for found in arms.values()]),
            "rehearsal": rehearsal,
            "code": {name: plan.code.get(name) for name in ("commit", "dirty", "source")},
            "model": model,
            "world": {
                "partition": world.partition, "seed": world.seed, "world_id": world.world_id,
                "world_sha256": world.world_sha256, "rendering": RENDERING, "tier": TIER,
                "questions": len(item_ids), "asked_item": item_ids[0] if item_ids else None, "asked_type": asked_type,
                "asked_subtype": asked_subtype,
            },
            "arms": arms,
            "notes": _notes(rehearsal, model, asked_type, [a["status"] for a in arms.values()]),
            "commands": self.commands,
        }  # fmt: skip
        text = json.dumps(record, ensure_ascii=False, indent=1, allow_nan=False)
        (self.out / RESULT_FILE).write_text(text + "\n", encoding="utf-8")
        return record

    def facts(self, ran: Sequence[str]) -> tuple[bool | None, dict]:
        """(채점이 적은 rehearsal, 봉인된 모델의 이름과 가중치의 출처). 채점한 run이 없으면 null이다."""
        metas = [_json_file(self.run_dir(arm) / "score_meta.json") for arm in ran]
        told = [meta["rehearsal"] for meta in metas if meta is not None]
        model = {"id": _BASE.fullmatch(self.plan.base)[1], "revision": None, "weights_origin": None}
        for manifest in (_json_file(self.run_dir(arm) / "manifest.json") for arm in ran):
            if manifest is not None:
                model = {name: manifest["model"].get(name) for name in model}
                break
        return (any(told) if told else None), model


def _answer(record: Mapping | None) -> dict | None:
    """`ask` 한 줄의 답에서 견줄 칸 가운데 있는 것만 옮긴다."""
    if not isinstance(record, Mapping):
        return None
    result = record.get("result")
    if not isinstance(result, Mapping):
        return None
    answers = result.get("answers")
    if not isinstance(answers, list) or len(answers) != 1:
        return None
    answer = answers[0]
    if not isinstance(answer, Mapping):
        return None
    return {name: answer[name] for name in ANSWER_FIELDS if name in answer}


def _digest(record: Mapping | None) -> str | None:
    result = _result(record)
    digest = result.get("state_digest") if result is not None else None
    return digest if isinstance(digest, str) and digest.strip() else None


def _kind_of(world: MadeWorld, item_id: str) -> tuple[str, str]:
    """물은 문항의 과제와 하위유형. 정답 쪽 파일을 읽는 곳은 여기뿐이고 모든 실행이 끝난 뒤다."""
    items = files.read_items(world.folder / files.ITEMS_FILE)
    [found] = [item for item in items if item.item_id == item_id]
    return found.type, found.subtype


def _notes(rehearsal: bool | None, model: Mapping, asked: str, statuses: Sequence[str]) -> list[str]:
    notes = []
    if rehearsal or model["weights_origin"] == "random-init":
        notes.append(NOTE_RANDOM)
    elif rehearsal is None:
        notes.append(NOTE_UNKNOWN_WEIGHTS)
    if asked != "transfer":
        notes.append(NOTE_NOT_TRANSFER)
    if PLACEHOLDER in statuses:
        notes.append(NOTE_PLACEHOLDER)
    if NOT_RUN in statuses:
        notes.append(NOTE_NOT_RUN)
    return notes


# --- 명령 ---------------------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m experiments.p1.uj1.run_uj1", allow_abbrev=False,
        description="UJ1의 ①·②·④·⑪을 실제 명령으로 돈다",
    )  # fmt: skip
    parser.add_argument("--model-dir", required=True, type=Path, help="모델 파일이 있는 폴더")
    parser.add_argument("--base", required=True, help="local:<모델 id>[@<revision>]")
    parser.add_argument("--out", required=True, type=Path, help="아직 없는 폴더")
    parser.add_argument("--tokenizer", type=Path, help="tokenizer.json의 폴더. 기본값은 모델 폴더")
    parser.add_argument(
        "--arms", default=",".join(GROUP_OF_ARM),
        help="쉼표로 이은 arm. 기본값은 base,ctx-full,hope,hope-nosleep,mel-full",
    )
    parser.add_argument("--device", default="cpu", help="기본값 cpu")
    return parser


def _arms(text: str) -> tuple[str, ...]:
    arms = tuple(text.split(","))
    if unknown := [arm for arm in arms if arm not in GROUP_OF_ARM]:
        raise FormatError(f"--arms: unknown arm {unknown[0]!r}")
    if len(set(arms)) != len(arms):
        raise FormatError("--arms: an arm is given twice")
    return arms


def _folder(name: str, path: Path) -> Path:
    if not path.is_dir():
        raise FormatError(f"{name} is not a folder")
    return path.resolve()


def _look_at_code(out: Path) -> tuple[dict, Ended]:
    """맨 처음의 자식 process: 명령이 쓰는 코드가 이 저장소의 것인가, 그 commit은 무엇인가."""
    ended = spawn([sys.executable, "-c", _LOOK], child_environ(out))
    place, _, state = ended.stdout.partition("\n")
    for used in (place, fcl.__file__):
        if not used or not Path(used).resolve().is_relative_to(ROOT):
            raise FormatError("the commands do not use the fcl package of this repository")
    if ended.code != 0:
        raise FormatError("the state of the code cannot be read")
    return json.loads(state), ended


def _plan(options: argparse.Namespace) -> Plan:
    arms = _arms(options.arms)
    if not _BASE.fullmatch(options.base):
        raise FormatError("--base is local:<model id>[@<revision>]")
    if os.path.lexists(options.out):
        raise FormatError("--out is already there")
    out = options.out.resolve()
    model = _folder("--model-dir", options.model_dir)
    tokenizer = model if options.tokenizer is None else _folder("--tokenizer", options.tokenizer)
    if any(out.is_relative_to(folder) for folder in (ROOT, model, tokenizer)):
        raise FormatError("--out is outside the code, model and tokenizer folders")
    counter = TokenCounter(tokenizer)
    code, look = _look_at_code(out)
    return Plan(arms, out, model, tokenizer, options.base, options.device, counter, code, look)


def main(argv: Sequence[str] | None = None) -> int:
    options = _parser().parse_args(argv)
    try:
        plan = _plan(options)
    except (ContractError, OSError, ValueError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return EXIT_REFUSED
    record = Journey(plan).run()
    for note in record["notes"]:
        print(note)
    for arm, found in record["arms"].items():
        print(f"{arm}: {found['status']}")
        for name, check in found["checks"].items():
            if check["status"] != PASS:
                print(f"  {name}: {check['status']}: {check['why']}")
    print(f"exit {record['exit_code']}")
    return record["exit_code"]


if __name__ == "__main__":
    sys.exit(main())

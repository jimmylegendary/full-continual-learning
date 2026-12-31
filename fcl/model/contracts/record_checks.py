"""모델 쪽 기록(`records.RECORDS_FILE`)의 줄끼리의 규칙과, 시험대의 장부(metrics.jsonl)와의 대조.

- `check_records`: 기록만 보고 안다. 줄의 번호, 시계의 셈, 쓴 근거, 판정과 줄, arm의 정의.
- `check_against_ledger`: 같은 일을 적은 두 파일이 맞는가. 전체의 합이 아니라 입력마다 견주고, 장부의
  쓰기 행은 하나도 남김없이 어느 줄의 것이어야 한다.

줄 하나의 꼴은 records.py가 본다(어긋나면 BAD_REQUEST). 여기의 규칙에 어긋나면 LEDGER_MISMATCH다.
둘 다 받은 목록만 보고 파일을 열지 않는다.

장부의 시계별 구간 번호 연속성은 `ledger.check_metrics`가 검사한다. 호출 번호의 역전은 검출하지
않는다. 판정이 거르는 군의 step 수와 공고화의 부모-자식 관계는 이 대조의 범위 밖이다. 쓰기 근거는
살아 있는 root인지와 이 계약이 정한 포함 조건을 검사한다.

    python -m fcl.model.contracts.record_checks

은 규칙을 평문으로 낸다. 문서에 없어 이 계약이 정한 것과 한계가 거기 있다(`_DECIDED`, `_LIMITS`).

가정: schema는 context별 low-rank 변화량이다(D-51의 추천안). 정보 투입 구간과 과제 구간을 나눠
잰다(D-53의 추천안 (a)). 찾지 못했을 때 되묻고, 답이나 조각 몇 개가 모이면 새 schema를
만든다(D-57의 추천안 (a)).
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Iterable, Mapping, Sequence

from fcl.contracts import ledger
from fcl.contracts.errors import LEDGER_MISMATCH, ContractError, FormatError
from fcl.model.contracts.arms import ArmDefinition, definition
from fcl.model.contracts.records import RECORDS_FILE, encode_record
from fcl.model.contracts.source import Evidence

_D21 = "docs/21-p1-melete-mvp.md"
_D22 = "docs/22-p0-p1-contract.md"


def _mismatch(where: str, problem: str) -> ContractError:
    return ContractError(LEDGER_MISMATCH, f"{where}: {problem}")


def _where(record: Mapping) -> str:
    return f"record {record['seq']} ({record['record_type']})"


def _total(amounts: Iterable[float | None]) -> float | None:
    """TFLOP의 합. 모르는 것이 하나라도 있으면 None, 없으면(빈 목록) 0이다."""
    amounts = list(amounts)
    if None in amounts:
        return None
    try:
        return math.fsum(amounts)
    except OverflowError:
        raise FormatError("tflop total overflows a finite value") from None


def _same_tflop(left: float | None, right: float | None) -> bool:
    if left is None or right is None:
        return left is right
    return math.isclose(left, right, rel_tol=1e-9)


# --- 기록 안의 규칙 --------------------------------------------------------------------


def _check_judged(record: Mapping, thresholds_version: str | None) -> None:
    """판정과 그 줄(piece)의 조각, 차례, 계산, 되묻기의 수와 설정의 임계 버전을 견준다."""
    where, judged = _where(record), record["judged"]
    for place, trace in enumerate(judged):
        for name in ("piece_id", "root_id"):
            if trace[name] != record[name]:
                raise _mismatch(where, f"judged[{place}]: {name} is not the one of the record")
        if trace["part"] != place + 1:
            raise _mismatch(where, f"judged[{place}]: part is not {place + 1}")
        if thresholds_version is not None and trace["thresholds_version"] != thresholds_version:
            raise _mismatch(
                where, f"judged[{place}]: thresholds_version does not match the manifest"
            )
    if judged and not _same_tflop(_total(trace["tflop"] for trace in judged), record["tflop"]):
        raise _mismatch(where, "the tflop of judged does not add up to the tflop of the record")
    opened = sum(trace["opened_buffer"] for trace in judged)
    if len(record["replies"]) != opened:
        raise _mismatch(
            where, f"{len(record['replies'])} replies for {opened} judged with opened_buffer"
        )


def _check_arm(record: Mapping, arm: ArmDefinition, manifest: Mapping) -> None:
    """arm에 없는 기제의 기록이 없고, 있어야 할 판정과 쓰기가 있는가."""
    where, kind = _where(record), record["record_type"]
    judged, writes = record.get("judged", []), record.get("writes", [])
    used = {
        "judge": judged or record.get("candidates"),
        "ask_back": record.get("replies") or record.get("reply") is not None,
        "store": kind == "store",
        "rollback": any(not write["kept"] for write in writes),
    }
    for part, found in used.items():
        if found and not getattr(arm, part):
            raise _mismatch(where, f"the arm '{arm.name}' has no {part}")
    if kind == "sleep" and arm.sleep == "none":
        raise _mismatch(where, f"the arm '{arm.name}' has no sleep")
    if not arm.store and any(write["item_id"] is not None for write in writes):
        raise _mismatch(where, f"item_id and version must be null for the arm '{arm.name}'")
    if arm.writes == "every-piece" and len(writes) > 1:
        raise _mismatch(where, f"more than one write for the arm '{arm.name}'")
    most = arm.verify_candidates
    if most is not None and any(len(trace["candidates"]) > most for trace in judged):
        raise _mismatch(where, f"judged has more than {most} candidates")
    if kind == "question":
        if most is not None and len(record["candidates"]) > most:
            raise _mismatch(where, f"question has more than {most} candidates")
        if not arm.judge and record["confidence"] is not None:
            raise _mismatch(where, f"confidence must be null for the arm '{arm.name}'")
    if kind != "piece":
        return
    if arm.judge and record["piece_id"] is not None and not judged:
        raise _mismatch(where, f"judged is empty but the arm '{arm.name}' judges every piece")
    if arm.writes == "every-piece":
        if not writes:
            raise _mismatch(where, f"writes is empty but the arm '{arm.name}' writes every piece")
        k_w = manifest["k_w"]
        if k_w is not None and writes[0]["steps"] != k_w:
            raise _mismatch(where, "writes[0]: steps must equal k_w from the manifest")
    cases = {trace["case"] for trace in judged}
    if arm.writes == "judged":
        if "accommodate" in cases and not writes:
            raise _mismatch(where, "judged has accommodate but writes is empty")
        if cases == {"assimilate"} and writes:
            raise _mismatch(where, "judged has only assimilate but writes is not empty")
    if cases == {"accommodate"}:
        for place, write in enumerate(writes):
            if write["kept"] and record["root_id"] not in write["source_root_ids"]:
                raise _mismatch(
                    where, f"writes[{place}]: source_root_ids must include the piece root_id"
                )


def _check_roots(where: str, roots: Sequence[str], received: set[str], live: set[str]) -> None:
    for place, root in enumerate(roots):
        if root not in received:
            raise _mismatch(where, f"root_ids[{place}] was never received")
        if root not in live:
            raise _mismatch(where, f"root_ids[{place}] was retracted")


def check_records(records: Sequence[Mapping]) -> None:
    """기록 파일 하나의 줄들이 서로 맞는지 본다. `records.parse_records`가 준 목록을 받는다."""
    if not isinstance(records, (list, tuple)):
        raise FormatError(f"{RECORDS_FILE}: a list of records, not {type(records).__name__}")
    for number, record in enumerate(records, 1):
        try:
            encode_record(record)
        except ContractError as error:
            raise ContractError(error.code, f"record {number}: {error.message}") from None
    kinds = [record["record_type"] for record in records]
    if kinds[:1] != ["arm"] or "arm" in kinds[1:]:
        raise _mismatch(RECORDS_FILE, "the arm record comes first and only once")
    for number, record in enumerate(records, 1):
        if record["seq"] != number:
            raise _mismatch(f"record {number}", "seq does not count from 1 without gaps")

    start = records[0]
    manifest = start["manifest"]
    arm = definition(manifest["name"])
    received = set(Evidence(tuple(start["root_ids"])).roots)
    live = received.copy()
    steps, sleeps = start["clocks"]["optimizer"], start["clocks"]["sleep"]
    for record in records:
        where, kind = _where(record), record["record_type"]
        _check_arm(record, arm, manifest)
        if kind == "piece":
            _check_judged(record, manifest.get("thresholds_version"))
            received.add(record["root_id"])
            live.add(record["root_id"])
        elif kind == "rebuild":
            root, replacement = record["root_id"], record["replacement_root_id"]
            if root not in live:
                raise _mismatch(where, "root_id is not live")
            if replacement in live:
                raise _mismatch(where, "replacement_root_id is already live")
            live.remove(root)
            if replacement is not None:
                received.add(replacement)
                live.add(replacement)

        writes = record.get("writes", ())
        if kind == "rebuild" and arm.writes == "every-piece" and bool(writes) != bool(live):
            if live:
                raise _mismatch(where, "writes is empty but there are live roots")
            raise _mismatch(where, "writes is not empty but there are no live roots")
        for place, write in enumerate(writes):
            roots = write["source_root_ids"]
            _check_roots(
                f"{where}: writes[{place}]: source_root_ids", roots, received, live
            )
            if arm.writes == "every-piece" and set(roots) != live:
                raise _mismatch(where, f"writes[{place}]: source_root_ids must cover all live roots")
            steps += write["steps"]
        if kind == "sleep":
            _check_roots(f"{where}: replay_root_ids", record["replay_root_ids"], received, live)
            steps += record["steps"]
            sleeps += 1
        if kind == "store":
            continue  # 조각을 처리하는 도중의 시계일 수 있다
        counted = {
            "experience": len(received), "optimizer": steps, "sleep": sleeps,
        }  # fmt: skip
        for name, count in counted.items():
            if record["clocks"][name] != count:
                raise _mismatch(where, f"clocks: {name} is not {count}, the count so far")
        if kind == "sleep" and record["sleep_index"] != sleeps:
            raise _mismatch(where, f"sleep_index is not {sleeps}, the sleep clock")


# --- 장부와의 대조 ---------------------------------------------------------------------

# 기록의 종류 → 짝인 행과 같아야 하는 칸
_SAME = {"piece": ("root_id", "piece_id"), "store": ("source", "target")}


def _record_types(rows: Sequence[Mapping]) -> dict[int, tuple[str, ...]]:
    """기록과 짝인 장부 행의 자리와 그 자리에 가능한 종류."""
    pairs: dict[int, tuple[str, ...]] = {}
    last_state: dict[tuple[str, int], int] = {}
    closed_feeds: set[tuple[str, int]] = set()
    for place, row in enumerate(rows):
        kind, segment = row["row_type"], row["segment"]
        key = row["clock_id"], row["segment_seq"]
        if kind == "state":
            if key in closed_feeds:
                raise _mismatch(f"metrics row {place + 1}", "state row is after the closed feed segment")
            if row["input_index"] is not None:
                pairs[place] = ("piece",)
            if segment == "feed":
                last_state[key] = place
                if row["input_index"] is None:
                    pairs[place] = ("rebuild",)
        elif kind == "store":
            pairs[place] = ("store",)
        elif kind == "segment":
            if segment == "feed":
                closed_feeds.add(key)
                last = last_state.pop(key, None)
                if last is not None and rows[last]["input_index"] is None:
                    pairs[last] = ("feed-end", "rebuild")
            elif segment == "sleep":
                pairs[place] = ("sleep",)
    return pairs


def _shares(rows: Sequence[Mapping]) -> dict[int, list[int]]:
    """state는 같은 구간의 앞 state 뒤부터, Sleep은 구간을 닫을 때까지의 call과 write."""
    shares: dict[int, list[int]] = {}
    whole: dict[tuple, list[int]] = {}  # 구간 → 지금까지의 call과 write 행
    since: dict[tuple, list[int]] = {}  # 그 가운데 마지막 state 행 뒤의 것
    closed_feeds: set[tuple[str, int]] = set()
    for place, row in enumerate(rows):
        key = row["clock_id"], row["segment_seq"]
        if row["row_type"] == "state":
            shares[place] = since.pop(key, [])
        elif row["row_type"] in ("call", "write"):
            if key not in closed_feeds:
                whole.setdefault(key, []).append(place)
                since.setdefault(key, []).append(place)
        elif row["row_type"] == "segment":
            if row["segment"] == "feed":
                closed_feeds.add(key)
                since.pop(key, None)
            elif row["segment"] == "sleep":
                shares[place] = list(whole.get(key, []))  # 닫은 뒤에 더해지는 것은 넣지 않는다
    return shares


def check_against_ledger(records: Sequence[Mapping], rows: Iterable[Mapping]) -> None:
    """기록과 끝난 run의 장부가 같은 일을 적었는지 본다. `rows`는 metrics.jsonl의 행이다."""
    check_records(records)
    rows = ledger.check_metrics(rows, complete=True, required_segments=("feed",))
    work = [record for record in records if record["record_type"] not in ("arm", "question")]
    pairs = _record_types(rows)
    for record, place in itertools.zip_longest(work, pairs):
        kind = record and record["record_type"]
        expected = () if place is None else pairs[place]
        if kind not in expected:
            raise _mismatch(
                _where(record) if record else "the end of the records",
                f"the order is not that of the ledger, which has {' or '.join(expected) or 'no more'} here",
            )

    shares = _shares(rows)
    claimed = set()
    for record, place in zip(work, pairs, strict=True):
        where, kind = _where(record), record["record_type"]
        for name in _SAME.get(kind, ()):
            if record[name] != rows[place][name]:
                raise _mismatch(where, f"{name} is not the one in the ledger")
        if kind == "store":
            continue
        share = shares[place]
        if kind == "piece":
            for i in share:
                row = rows[i]
                if (
                    row["row_type"] == "call"
                    and not row["probe"]
                    and row["item_or_piece_id"] != record["piece_id"]
                ):
                    raise _mismatch(
                        where, f"metrics row {i + 1}: call item_or_piece_id is not the piece_id"
                    )
        call_kind = "sleep" if kind == "sleep" else "train"
        written = [
            i for i in share
            if rows[i]["row_type"] == "write" and rows[i]["call_kind"] == call_kind
        ]  # fmt: skip
        claimed.update(written)
        given = record["steps"] if kind == "sleep" else sum(w["steps"] for w in record["writes"])
        steps = sum(rows[i]["steps"] for i in written)
        if given != steps:
            raise _mismatch(where, f"steps add up to {given}, but to {steps} in the ledger")
        tflop = _total(
            rows[i]["tflop_est"] for i in share
            if rows[i]["row_type"] == "call" and rows[i]["call_kind"] in ledger.MODEL_OP_KINDS
        )  # fmt: skip
        if not _same_tflop(record["tflop"], tflop):
            raise _mismatch(where, f"tflop is {record['tflop']}, but {tflop} in the ledger")
    for place, row in enumerate(rows):
        if row["row_type"] == "write" and place not in claimed:
            raise _mismatch(
                f"metrics row {place + 1}",
                f"no record has this write row of the {row['segment']} segment",
            )


# --- 평문 ---------------------------------------------------------------------------

_ASSUMPTIONS = (
    "schema는 context별 low-rank 변화량이다(D-51의 추천안). 항목마다의 쓰기와 근거를 보는 것이 여기에 "
    "기댄다.",
    "정보 투입 구간과 과제 구간을 나눠 잰다(D-53의 추천안 (a)). 과제 구간의 쓰기를 거부하는 것이 여기에 "
    "기댄다.",
    "찾지 못했을 때 되묻고, 사용자의 답이나 조각 몇 개가 모이면 새 schema를 만든다(D-57의 추천안 "
    "(a)). 새 버퍼와 되묻기의 수를 견주는 것이 여기에 기댄다.",
)
_INSIDE = (
    "첫 줄이 arm이고 arm 줄은 하나뿐이다.",
    "seq는 1부터 빈 번호 없이 이어진다.",
    "시계: experience는 arm의 root_ids, piece의 root_id, rebuild의 replacement_root_id에 나온 서로 "
    "다른 root의 수다. arm 줄의 값에서 optimizer는 그때까지의 쓰기 step(되돌린 것도 센다)과 "
    "sleep의 steps만큼, sleep은 "
    "그때까지의 sleep 줄의 수만큼 늘어 있다. sleep_index는 그 줄의 sleep 시계와 같다.",
    "piece는 받은 root를 살린다. rebuild는 살아 있는 root 하나를 빼고 교체면 아직 살아 있지 않은 "
    "root를 더한다.",
    "source_root_ids와 replay_root_ids에는 그때까지 받은 root 중 살아 있는 것만 있다.",
    "writes가 every-piece면 쓰기의 source_root_ids는 살아 있는 root 전부다. rebuild의 writes는 "
    "살아 있는 root가 없을 때만 빈다.",
    "판정의 piece_id와 root_id는 그 줄의 것이고 part는 1부터 이어진다. 판정이 있으면 그 tflop의 합이 "
    "줄의 tflop과 같다. 하나라도 null이면 줄도 null이다. 설정의 thresholds_version에 값이 있으면 각 "
    "판정의 버전은 그 값과 같다.",
    "replies의 수는 opened_buffer가 참인 판정의 수와 같다.",
    "arm의 정의와 맞는다. judge가 없으면 판정과 질문의 후보가, ask_back이 없으면 되묻기의 글이, store가 "
    "없으면 store 줄이, rollback이 없으면 되돌린 쓰기가 없다. store가 없으면 쓰기의 item_id와 version이 "
    "null이다. sleep이 none이면 sleep 줄이 없다. 판정과 질문의 후보는 verify_candidates보다 많지 "
    "않다. judge가 없으면 질문의 confidence는 null이다. "
    "judge가 있으면 세계의 조각마다 판정이 있다. writes가 every-piece면 piece 줄마다 쓰기가 있고 "
    "한 줄에 쓰기 항목이 둘 이상 있을 수 없다. 설정의 k_w에 값이 있으면 piece의 쓰기 step은 그 값과 "
    "같다. judged면 accommodate가 있는 줄에는 쓰기가 있고 모두 assimilate인 줄에는 없다. 판정이 "
    "모두 accommodate인 줄에서 유지한 쓰기의 source_root_ids에는 조각의 root_id가 있다.",
)
_JOIN = (
    "차례: piece, feed-end, rebuild, store, sleep 줄은 장부에서 짝인 행과 차례와 종류가 맞는다.",
    "piece: 입력 번호가 있는 state 행과 짝이다. root_id와 piece_id가 그 행의 것과 같다. 쓰기 step의 합과 "
    "tflop이 그 state 행의 몫(같은 구간에서 앞의 state 행 뒤부터 그 행까지)의 train 쓰기 step의 합, "
    "모델 연산의 tflop_est의 합과 같다. 그 몫에서 probe가 아닌 호출의 item_or_piece_id는 조각의 "
    "piece_id와 같다.",
    "feed-end: 투입 구간의 마지막 state 행이 번호가 없으면 짝이 될 수 있다. 쓰기 step의 합과 tflop이 "
    "그 state 행의 몫과 같다.",
    "rebuild: 투입 구간의 번호 없는 state 행과 짝이다. 마지막 state 행은 feed-end와도 짝이 된다. "
    "쓰기 step의 합과 tflop이 그 state 행의 몫과 같다. 투입 도중에 중단한 구간에는 feed-end가 없다.",
    "store: source와 target이 그 행의 것과 같다.",
    "sleep: Sleep 구간의 segment 행과 짝이다. steps와 tflop이 그 구간 전부의 sleep 쓰기 step의 합, "
    "모델 연산의 tflop_est의 합과 같다.",
    "장부의 write 행은 모두 위의 어느 줄의 것이다. 남는 행이 있으면 거부한다.",
)
_DECIDED = (
    "위의 규칙 열여섯. 두 파일을 견주는 법은 이 계약에서 정한다",
    "tflop은 math.isclose의 상대 차 1e-9로 견준다. 장부의 합은 행의 하나라도 null이면 null, 행이 없으면 "
    "0이다. 임베딩과 도구의 행은 넣지 않는다",
    "question 줄과 feed-end 줄의 시계도 센 값과 같아야 한다",
    "arm 줄의 root_ids에 같은 root가 두 번 있으면 거부한다(BAD_REQUEST). 받은 근거의 목록의 규칙이다",
    "장부는 끝난 run의 것만 받는다. 투입 구간은 있어야 하고 과제 구간은 없어도 된다",
    "행의 몫은 clock_id와 segment_seq가 같은 행에서만 센다. 닫힌 구간의 뒤에 놓인 쓰기는 어느 줄의 것도 "
    "아니다",
    "steps가 0인 write 행도 어느 줄의 것이어야 한다",
)
_LIMITS = (
    "파일을 읽지 않는 검사라 그 파일이 빠진 것을 알지 못한다. 시험대의 실행기는 아직 이 검사를 부르지 "
    "않는다.",
    "시계별 구간 번호의 연속성은 ledger.check_metrics가 본다. 마지막 구간이 통째로 빠진 것과 "
    "파일 순서에서 호출 번호의 역전은 검출하지 않는다.",
    "question 줄은 장부와 견주지 않는다.",
    "과제 구간과 준비 구간의 call 행은 모델 쪽 기록과 견주지 않는다.",
    "쓰기가 없는 마지막 rebuild와 feed-end는 장부만으로 가를 수 없다. 철회·교체의 차례와 빠진 root는 "
    "events.jsonl, 교체의 새 root는 요청의 응답과 별도로 견준다.",
    "투입 끝의 번호 없는 state 행 뒤에 쓰기 없이 call 행만 있는 장부는 받는다. 그 계산은 어느 줄의 것도 "
    "아니다.",
    "앞의 저장본으로 되돌아간 실행은 시계가 뒤로 가므로 이 대조의 대상이 아니다. 되돌림을 적는 종류가 "
    "생길 때까지 그런 실행의 대조는 NOT RUN으로 적는다.",
    "저장 뒤에 묻고 중단한 실행을 이으면 seq가 겹친다. 시험대가 질문 전의 저장본을 다시 쓰기 때문이다.",
    "교체로 처음 보는 root가 생기면 experience는 늘지만 시험대의 SourceLedger.received는 그대로다.",
    "모든 조각에 쓰는 arm은 source_root_ids에 살아 있는 root 전부를 매번 싣는다. 철회·교체 없이 "
    "투입할 때 source_root_ids의 크기를 합하면 조각 수의 제곱에 비례한다.",
    "store 줄의 시계와 모든 줄의 token, recursion, 벽시계는 꼴만 본다.",
    "Sleep이나 store의 이동이 한 번도 없는 실행, 문서의 문단의 수만큼 판정이 있는지는 기록만으로 알 수 "
    "없어 보지 않는다.",
    "store가 있는 arm에서 item_id와 version이 null이어도 받는다. loads와 공고화한 항목이 그 arm에 "
    "있을 것인지는 보지 않는다.",
    "판정이 거르는 군의 step 수를 설정의 k_w나 n_f와 견주지 않는다.",
    "Sleep의 items에는 id와 version이 있고 공고화의 부모-자식 관계를 대조할 칸이 없다.",
    "쓰기 근거는 살아 있는지와 정해진 포함 조건을 본다. 그 밖의 쓰기에 근거가 빠짐없는지나 항목의 "
    "실제 내용이 근거와 맞는지는 기록으로 확인할 수 없다.",
    "형성의 쓰기는 버퍼가 차거나 답이 오거나 투입이 끝날 때라, form인 줄에 쓰기가 있는지는 보지 않는다.",
)


def _numbered(items: Iterable[str]) -> list[str]:
    return [f"{number}. {item}" for number, item in enumerate(items, 1)]


def render() -> str:
    """규칙의 평문. 같은 자료면 늘 같은 글이다."""
    lines = [
        "모델 쪽 기록 파일의 규칙과 시험대의 장부와의 대조",
        "",
        f"{RECORDS_FILE}의 줄끼리, 그리고 metrics.jsonl의 행과 맞는지 본다. 어긋나면 "
        f"{LEDGER_MISMATCH}다.",
        f"근거: {_D22} 3절 C3, {_D21} 3.5절, 7.9절.",
        "",
        "사용자의 확정 전인 가정에 기댄다.",
        *(f"- {item}" for item in _ASSUMPTIONS),
        "",
        f"기록 안의 규칙 {len(_INSIDE)}개",
        *_numbered(_INSIDE),
        "",
        f"장부와 잇는 규칙 {len(_JOIN)}개",
        *_numbered(_JOIN),
        "",
        "이 계약이 정한 것(문서에 없다).",
        *(f"- {item}" for item in _DECIDED),
        "",
        "한계",
        *(f"- {item}" for item in _LIMITS),
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    print(render(), end="")

"""`fcl-eval score`: 닫힌 run 하나를 채점해 `result.json`과 `score_meta.json`을 쓴다(docs/22 C4).

차례는 인자와 봉인의 확인(읽기 방식, sealed의 봉인) → 세계 폴더의 계약 검사 → 세계 대조 → 무결 검사 →
세계 내용의 대조 → 옮긴 예측 합치기 → 계약의 `score_run`이다. 앞의 둘에서 걸리거나 옮길 수 있는 문항을
다시 계산하다가 저장 장치의 읽기가 실패하면 아무 파일도 쓰지 않고 종료 코드 2다.

**판정하지 않는다.** 결과 상태는 늘 NOT RUN, 등급은 0이다. run을 근거로 쓸 수 있는지는
`score_meta.json`의 `evidence_eligible`과 그것을 막은 조건의 이름(`evidence_blockers`)에 있다.

`score_meta.json`은 `result.json`에 자리가 없는 사실이다. 비교값은 별도 proof 파일에서 run manifest와
`DONE`에 묶는다. 시각을 넣지 않으므로 다시 채점하면 result와 metadata의 bytes가 재현된다.

**묶음.** 두 파일은 `DONE` 뒤에 생겨 그 목록에 없다. 그래서 채점한 때의 run manifest와 `DONE`의 sha256을
`score_meta.json`에 적고, 두 파일을 읽어 값을 싣는 쪽은 `check_scored`로 지금의 것과 견준다. 장부의 줄은
`check_ledger_line`이 견준다.

**중간 채점**(`--interim --out <파일>`)은 `DONE`이 없는 run에서 문항을 모두 물은 칸만 본다. 답을 기다리는
질문이 없는 때에 부른다. 결과를 그 파일에, 사실을 같은 폴더의 `<이름>.score_meta.json`에 쓴다. 어느 run
폴더나 세계 폴더에도 쓰지 않고(`places`), 없는 상위 폴더는 채점이 끝난 뒤에 만든다.
"""

from __future__ import annotations

import argparse
import os
import re
import stat
import sys
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from fcl.bench.arms.carry import (
    CARRIED_FILE,
    CARRY_ARMS,
    CarryPlan,
    Carried,
    Cell,
    parse_carried,
    plan_carry,
    request_bytes,
)
from fcl.bench.eval import integrity, places
from fcl.bench.eval.integrity import SCORE_META_FILE, Records, Run, World, told
from fcl.contracts import files, ledger, matching, scoring, vocab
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
from fcl.contracts.diagnostic import DIAGNOSTIC_NAME, DiagnosticInput, checked_path, read_input
from fcl.contracts.errors import LEDGER_MISMATCH, ContractError, FormatError, SealError
from fcl.contracts.seal import check_world_seal, verify_seal
from fcl.contracts.scoring import Prediction, RunState
from fcl.runtime import manifest as records
from fcl.runtime.paths import check_under_results
from fcl.runtime.recorder import METRICS_NAME

SCORE_META_SCHEMA_VERSION = "fcl.score-meta/v3"
CODE_SOURCES = ("git", "bootstrap")  # 근거로 쓸 수 있는 코드의 출처. `test`는 시험이 준 값이다
_CARRIED_LINE = re.compile(r"^옮긴 기록의 ([1-9][0-9]*)번째 줄\(")

_SHA256 = pattern(vocab.SHA256_PATTERN)
_BOOL = {"type": "boolean"}
_COUNT = {"type": "integer", "minimum": 0}
_TIER = {"enum": list(vocab.TIERS)}
_CHECKED = nullable(_BOOL)  # null은 보지 못했다는 뜻이다
_ACTIVITY = closed_object(
    {name: _COUNT for name in ("asked", "searched", "answer_calls", "unavailable")}
)
_ACTIVITY_BY_TIER = closed_object({}, {tier: _ACTIVITY for tier in vocab.TIERS})

BLOCKERS = (
    "invalid_reasons", "ledger_match", "weights_origin", "code_dirty", "code_source",
    "done_status", "interim", "stream_match", "question_match", "diagnostic_arm",
)  # fmt: skip
_COMPARISON_FIELDS = (
    "stream_match", "stream_difference", "question_match", "question_difference",
)
_PROOF_METADATA_FIELDS = (*_COMPARISON_FIELDS, "reasked_tiers", "tiers_not_run")


def _add_tokenizer_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--tokenizer", type=Path, help="tokenizer.json or its directory")

_SCORE_META = compile_schema(
    closed_object(
        {
            "schema_version": {"const": SCORE_META_SCHEMA_VERSION},
            "run_id": pattern(vocab.RUN_ID_PATTERN),
            "result_sha256": nullable(_SHA256),
            "manifest_sha256": _SHA256,  # 채점한 때의 run manifest
            "done_sha256": nullable(_SHA256),  # 그때의 `DONE`. null은 없거나 읽지 못했다는 뜻이다
            # 세계에 이 렌더링의 문항이 있는데 run manifest에 없는 칸. null은 다른 세계로 채점했다는 뜻이다
            "tiers_not_run": nullable({"type": "array", "items": _TIER}),
            "sealed_readout_mode": nullable({"enum": list(vocab.READOUT_MODES)}),
            "interim": _BOOL,
            "weights_origin": nullable({"enum": list(vocab.WEIGHTS_ORIGINS)}),
            "rehearsal": _BOOL,  # 무작위 초기화 모델의 run
            "evidence_eligible": _BOOL,
            "evidence_blockers": {"type": "array", "items": {"enum": list(BLOCKERS)}},
            "arm_manifest_compared": _BOOL,
            "code_dirty": _BOOL,
            "code_source": nullable({"enum": list(records.CODE_SOURCES)}),
            "contaminated": _CHECKED,
            "ledger_checks": closed_object({name: _CHECKED for name in integrity.CHECKS}),
            "stream_match": _CHECKED,
            "stream_difference": nullable(
                closed_object(
                    {
                        "kind": {"enum": ["rebuild", "piece", "tier"]},
                        "tier": nullable(_TIER),
                        # 조각의 순번(1부터). kind가 tier이면 그 칸 안의 순번이다
                        "position": nullable({"type": "integer", "minimum": 1}),
                    }
                )
            ),
            "question_match": _CHECKED,
            "question_difference": nullable(
                closed_object(
                    {
                        "kind": {
                            "enum": ["ask-failed", "request", "asked", "answer", "unavailable", "context"]
                        },
                        "item_id": pattern(vocab.ITEM_ID_PATTERN),
                        "tier": _TIER,
                    }
                )
            ),
            "invalid_reasons": {"type": "array", "items": {"type": "string", "minLength": 1}},
            # null은 옮긴 기록을 읽지 못해 수를 모른다는 뜻이다
            "carried_items": nullable(closed_object({}, {tier: _COUNT for tier in vocab.TIERS})),
            "reasked_tiers": {"type": "array", "items": _TIER},  # 모두 옮길 수 있어 다시 물은 칸
            "retried_items": _COUNT,
            # 다시 물은 문항 가운데 첫 답이 정식 판정으로는 형식 실패가 아닌 것
            "retry_judgement_differs": _COUNT,
        },
        # Optional so existing v3 scoring files remain readable.
        {"question_activity": nullable(_ACTIVITY_BY_TIER)},
    )
)


def write_meta(path: str | os.PathLike, record: Mapping) -> None:
    check_record(record, _SCORE_META, "score meta")
    Path(path).write_bytes(json_bytes(record) + b"\n")


def read_meta(path: str | os.PathLike) -> dict:
    record = parse_json(Path(path).read_bytes())
    check_record(record, _SCORE_META, "score meta")
    return record


def _is_carried_of(run: Run, result: Mapping, *, was_read: bool) -> bool:
    """지금의 옮긴 기록이 채점한 때의 것인가. 그때 없던 것은 지금도 없고, 읽지 못한 것은 지금도 그렇다."""
    path = run.path / CARRIED_FILE
    there, listed = records.may_exist(path), result.get("carried_sha256")
    if listed is None and was_read:
        return not there
    try:
        return records.sha256_file(path) == listed
    except OSError:
        return there and listed is None


def _carried_counts(lines: Sequence[Carried]) -> dict[str, int]:
    return dict(Counter(line.tier for line in lines))


def _verified_carried_counts(run: Run, result: Mapping) -> dict[str, int] | None:
    """Rebuild the accepted carry counts from the sealed result and current carry rows."""
    path = run.path / CARRIED_FILE
    try:
        if not records.may_exist(path):
            return {}
        moved = parse_carried(path.read_bytes())
    except (ContractError, OSError):
        return None
    if not moved:
        return None

    rejected = {
        int(match.group(1))
        for reason in result["invalid_reasons"]
        if (match := _CARRIED_LINE.match(reason)) is not None
    }
    scored = {(item["item_id"], item["tier"]) for item in result["items"]}
    tiers = set(result["tiers"])
    approved = [
        line
        for number, line in enumerate(moved, start=1)
        if number not in rejected
        and line.tier in tiers
        and (line.item_id, line.source_tier) in scored
        and (line.item_id, line.tier) in scored
    ]
    return _carried_counts(approved)


def _verified_evidence_blockers(
    run: Run, result: Mapping, meta: Mapping, done: Mapping | None,
) -> list[str]:
    """Derive evidence blockers from result, run, DONE, and the recorded comparisons."""
    code = run.manifest["code"]
    origin = run.weights_origin
    holds = {
        "invalid_reasons": not result["invalid_reasons"],
        "ledger_match": integrity.ledger_match(meta["ledger_checks"]) is True,
        "weights_origin": origin == "pinned-revision",
        "code_dirty": not code["dirty"],
        "code_source": code.get("source") in CODE_SOURCES,
        "done_status": done is not None and done["status"] == "OK",
        "interim": not meta["interim"],
        "stream_match": meta["stream_match"] is True,
        "question_match": meta["question_match"] is True,
        "diagnostic_arm": not run.is_diagnostic,
    }
    return [name for name in BLOCKERS if not holds[name]]


def _comparison_sha256(
    run: Run, done_sha256: str | None, meta: Mapping, *, fields: Sequence[str] = _PROOF_METADATA_FIELDS,
) -> str:
    """Bind selected score metadata to this run manifest and its checked end mark."""
    return sha256_hex(json_bytes({
        "manifest_sha256": run.manifest_sha256,
        "done_sha256": done_sha256,
        **{name: meta[name] for name in fields},
    }))


def _comparison_sha256_bytes(
    run: Run, done_sha256: str | None, meta: Mapping, *, fields: Sequence[str] = _PROOF_METADATA_FIELDS,
) -> bytes:
    return f"{_comparison_sha256(run, done_sha256, meta, fields=fields)}\n".encode("ascii")


def _legacy_comparison_sha256_bytes(run: Run, done_sha256: str | None, meta: Mapping) -> bytes:
    """Digest used by score files written before report-facing tier metadata was bound."""
    return _comparison_sha256_bytes(run, done_sha256, meta, fields=_COMPARISON_FIELDS)


def _read_comparison_proof(run: Run) -> bytes | None:
    path = run.path / integrity.SCORE_COMPARISONS_FILE
    try:
        places.check_regular(path)
        return path.read_bytes()
    except FileNotFoundError:
        return None
    except (FormatError, OSError):
        raise ContractError(
            LEDGER_MISMATCH,
            f"report: the run changed after it was scored ({integrity.SCORE_COMPARISONS_FILE})",
        ) from None


def write_comparison_proof(path: Path, run: Run, meta: Mapping) -> None:
    """Bind comparisons and report-facing tier metadata to the manifest and score-time DONE."""
    path.write_bytes(_comparison_sha256_bytes(run, meta["done_sha256"], meta))


def _legacy_comparisons_need_world(meta: Mapping) -> bool:
    """An unanchored legacy result cannot retain evidence eligibility without a world."""
    return meta["evidence_eligible"] is True


def _hide_unverified_legacy_comparisons(
    run: Run, result: Mapping, meta: Mapping, done: Mapping | None,
) -> dict:
    """Keep a legacy ineligible score readable while removing its unverified claims."""
    found = {**meta, **dict.fromkeys(_COMPARISON_FIELDS)}
    if "question_activity" in found:
        found["question_activity"] = None
    found["evidence_blockers"] = _verified_evidence_blockers(run, result, found, done)
    found["evidence_eligible"] = not found["evidence_blockers"]
    return found


def _check_comparisons_against_world(
    run: Run, result: Mapping, meta: Mapping, *, oracle_dir: str | os.PathLike,
    tokenizer: str | os.PathLike | None, seal_file: str | os.PathLike | None,
    expected_seal: str | None,
) -> None:
    """Recompute the comparison evidence with the supplied world and run records."""
    verified = evaluate(
        run.path, oracle_dir, result["mode"], interim=meta["interim"],
        seal_file=seal_file, expected_seal=expected_seal, tokenizer=tokenizer,
    )
    compared = (
        *_COMPARISON_FIELDS, "evidence_blockers", "evidence_eligible", "reasked_tiers", "tiers_not_run",
    )
    np0_mismatch = run.arm == "np0" and (
        result != verified.result or meta["ledger_checks"] != verified.meta["ledger_checks"]
    )
    if np0_mismatch or any(meta[name] != verified.meta[name] for name in compared):
        raise ContractError(
            LEDGER_MISMATCH, "report: score metadata does not match the verified world",
        )


def _scoring_metadata_matches(
    run: Run, result: Mapping, meta: Mapping, done: Mapping | None,
) -> bool:
    code = run.manifest["code"]
    origin = run.weights_origin
    blockers = _verified_evidence_blockers(run, result, meta, done)
    return (
        result["ledger_match"] == integrity.ledger_match(meta["ledger_checks"])
        and meta["invalid_reasons"] == result["invalid_reasons"]
        and meta["weights_origin"] == origin
        and meta["rehearsal"] == (origin == "random-init")
        and meta["code_dirty"] == code["dirty"]
        and meta["code_source"] == code.get("source")
        and meta["arm_manifest_compared"] == run.in_arm_group
        and meta["sealed_readout_mode"] == run.sealed_mode
        and meta["interim"] == (not records.may_exist(run.path / records.DONE_NAME))
        and (meta["stream_match"] is False) == (meta["stream_difference"] is not None)
        and (meta["question_match"] is False) == (meta["question_difference"] is not None)
        and meta["evidence_blockers"] == blockers
        and meta["evidence_eligible"] == (not blockers)
        and meta["carried_items"] == _verified_carried_counts(run, result)
        and meta["contaminated"] == _verified_contaminated(run)
    )


def _verified_contaminated(run: Run) -> bool | None:
    """Read only runtime events to verify the host-contamination display value."""
    try:
        events, _ = integrity.read_objects(run.path / records.EVENTS_NAME)
    except OSError:
        return None
    return None if not events else any(event.get("contaminated") is True for event in events)


class ScoringFilesFormatError(FormatError):
    """읽은 채점 파일의 형식이나 판이 맞지 않는다."""


class MissingDoneHash(ContractError):
    """채점 파일에 읽을 수 있는 DONE의 hash가 빠져 있다."""


def check_scored(run: Run) -> tuple[dict, dict]:
    """(`result.json`, `score_meta.json`). 서로의 것이고 지금의 run 폴더를 채점한 것일 때만 돌려준다.

    채점하지 않았거나 형식이 틀리면 FormatError, 어긋나면 LEDGER_MISMATCH다. INVALID라고 채점된 run도
    돌려준다: 유효한지는 부른 쪽이 `invalid_reasons`에서 본다. 유효한 run이면 `DONE`이 읽히고 그 목록과
    파일이 맞는지도 본다(`integrity.check_done_files`). 쓰지 않고 세계를 읽지 않는다.
    """
    result, meta, _ = check_scored_with_done(run)
    return result, meta


def check_scored_with_done(
    run: Run, *, oracle_dir: str | os.PathLike | None = None,
    tokenizer: str | os.PathLike | None = None,
    seal_file: str | os.PathLike | None = None, expected_seal: str | None = None,
) -> tuple[dict, dict, dict | None]:
    """채점 파일과 함께 그 hash가 맞은 DONE의 레코드를 돌려준다.

    world를 주지 않으면 sidecar proof를 현재 manifest·DONE·비교 및 보고 metadata에 대조한다. 과거 proof는
    읽되, 세계가 없으면 proof에 묶이지 않은 되묻기·미실행 칸 표시는 unknown으로 낮춘다. world를 주면 sealed
    접근을 검증하고 stream·question 비교, 되묻기와 미실행 칸을 run 기록에서 다시 계산한다.
    """
    try:
        data = (run.path / scoring.RESULT_FILE).read_bytes()
        meta_data = (run.path / SCORE_META_FILE).read_bytes()
    except OSError as error:
        raise FormatError(f"report: the run is not scored ({told(error)})") from None
    mark = integrity.read_end_mark(run.path)
    changed = "report: the run changed after it was scored"
    done_changed = f"{changed} ({records.DONE_NAME})"
    carried_changed = f"{changed} ({CARRIED_FILE})"

    meta, format_error = None, None
    try:
        meta = parse_json(meta_data)
        check_record(meta, _SCORE_META, "score meta")
    except FormatError as error:
        format_error = error
    try:
        result = parse_json(data)
        scoring.check_result(result)
    except FormatError as error:
        result = None
        format_error = format_error or error

    if format_error is not None:
        raw_done = meta.get("done_sha256") if isinstance(meta, Mapping) else None
        if (
            isinstance(raw_done, str) and re.fullmatch(vocab.SHA256_PATTERN, raw_done)
            and raw_done != mark.sha256
        ):
            raise ContractError(LEDGER_MISMATCH, done_changed)
        # 유효한 결과는 hash로 옮긴 기록을 가리키거나, 사유가 없으면 기록의 부재를 확인했다.
        if result is not None and ("carried_sha256" in result or not result["invalid_reasons"]):
            if not _is_carried_of(run, result, was_read=True):
                raise ContractError(LEDGER_MISMATCH, carried_changed)
        raise ScoringFilesFormatError(format_error.message) from None

    valid = not result["invalid_reasons"]
    done = mark.require_record() if valid else mark.record
    names = {run.run_id, result["run_id"], meta["run_id"]}
    hashes = (meta["result_sha256"], meta["manifest_sha256"]) == (sha256_hex(data), run.manifest_sha256)
    if len(names) > 1 or not hashes:
        raise ContractError(LEDGER_MISMATCH, "report: the scoring files are of another run")
    mismatched_done = meta["done_sha256"] != mark.sha256
    if mismatched_done and meta["done_sha256"] is not None:
        raise ContractError(LEDGER_MISMATCH, done_changed)
    if not _is_carried_of(run, result, was_read=meta["carried_items"] is not None):
        raise ContractError(LEDGER_MISMATCH, carried_changed)
    if not _scoring_metadata_matches(run, result, meta, done):
        raise ContractError(LEDGER_MISMATCH, "report: score metadata does not match the verified score")
    proof = _read_comparison_proof(run)
    proof_matches_current = proof is not None and proof == _comparison_sha256_bytes(run, mark.sha256, meta)
    proof_matches_legacy = (
        proof is not None and not proof_matches_current
        and proof == _legacy_comparison_sha256_bytes(run, mark.sha256, meta)
    )
    if proof is not None and not proof_matches_current and not proof_matches_legacy:
        raise ContractError(LEDGER_MISMATCH, f"{changed} ({integrity.SCORE_COMPARISONS_FILE})")
    if proof is None and oracle_dir is None and (
        run.arm == "np0" or _legacy_comparisons_need_world(meta)
    ):
        raise ContractError(LEDGER_MISMATCH, "report: score comparisons are not bound to the verified score")
    if proof is None and oracle_dir is None:
        meta = _hide_unverified_legacy_comparisons(run, result, meta, done)
    if oracle_dir is None and not proof_matches_current:
        # Older and proof-less scores remain readable, but their report-facing tier display is unknown.
        meta = {**meta, "reasked_tiers": [], "tiers_not_run": None}
    _check_question_activity(run, result, meta)
    if valid:
        try:
            integrity.check_done_files(run, done)
        except FormatError:
            raise ContractError(LEDGER_MISMATCH, changed) from None
    if mismatched_done:
        raise MissingDoneHash(LEDGER_MISMATCH, done_changed)
    if oracle_dir is not None:
        _check_comparisons_against_world(
            run, result, meta, oracle_dir=oracle_dir, tokenizer=tokenizer,
            seal_file=seal_file, expected_seal=expected_seal,
        )
    return result, meta, done


def _check_question_activity(run: Run, result: Mapping, meta: Mapping) -> None:
    """Activity exists only for a fully checked run whose arm is the registered BM25 arm."""
    activity = meta.get("question_activity")
    if activity is None:
        return
    if (
        not integrity.is_bm25_arm(run.arm)
        or meta["question_match"] is not True
        or meta["stream_match"] is not True
        or integrity.ledger_match(meta["ledger_checks"]) is not True
        or result["invalid_reasons"]
        or set(activity) != set(result["tiers"])
    ):
        raise ContractError(LEDGER_MISMATCH, "report: search activity does not match the scored run")
    if any(
        counts["asked"] != counts["searched"]
        or counts["asked"] != counts["answer_calls"] + counts["unavailable"]
        for counts in activity.values()
    ):
        raise ContractError(LEDGER_MISMATCH, "report: search activity counts do not balance")
    for tier, counts in activity.items():
        by_type = result["tiers"][tier]["by_type"].values()
        scored_asked = sum(summary["n"] for summary in by_type)
        scored_unavailable = sum(
            summary["categories"]["unavailable"]
            for summary in result["tiers"][tier]["by_type"].values()
        )
        if counts["asked"] != scored_asked or counts["unavailable"] != scored_unavailable:
            raise ContractError(LEDGER_MISMATCH, "report: search activity differs from scored items")


def _check_ledger_hash(run: Run, expected: str | None, name: str) -> None:
    path = run.path / name
    try:
        same = (
            expected is not None
            and records.may_exist(path)
            and records.sha256_file(path) == expected
        )
    except OSError:
        same = False
    if not same:
        raise ContractError(LEDGER_MISMATCH, f"the ledger line is of another {name}")


def check_ledger_inputs(run: Run, line: Mapping) -> None:
    """다시 채점하기 전에 장부가 그 run의 두 원천 파일을 가리키는지 본다."""
    _check_ledger_hash(run, line.get("manifest_sha256"), records.MANIFEST_NAME)
    _check_ledger_hash(run, line.get("metrics_sha256"), METRICS_NAME)


def check_ledger_line(run: Run, line: Mapping, *, phase: str = ledger.DEFAULT_PHASE) -> None:
    """The ledger row must have the requested phase and match the three file hashes."""
    ledger.check_ledger_phase(line, phase)
    check_ledger_inputs(run, line)
    _check_ledger_hash(run, line.get("result_sha256"), scoring.RESULT_FILE)


@dataclass(frozen=True)
class Outcome:
    """채점 하나의 결과. 파일은 아직 쓰지 않았다."""

    run: Run
    result: Mapping
    meta: Mapping
    carried: Mapping[str, list[str]]  # 칸 → 옮긴 문항

    @property
    def files(self) -> dict[str, bytes]:
        """run 폴더의 파일 이름 → 쓸 bytes."""
        return {
            scoring.RESULT_FILE: json_bytes(self.result) + b"\n",
            SCORE_META_FILE: json_bytes(self.meta) + b"\n",
        }


# --- 인자와 봉인, 세계 ----------------------------------------------------------------------


def _open_world(
    run: Run,
    oracle_dir: str | os.PathLike,
    seal_file: str | os.PathLike | None,
    expected_seal: str | None,
) -> World:
    """`--oracle-dir`의 상위 폴더. sealed 세계는 봉인을 확인한 뒤에만 연다. 계약을 어긴 폴더는 거부한다."""
    oracle = Path(oracle_dir).absolute()
    if oracle.name != "oracle":
        raise FormatError("--oracle-dir is a folder named oracle in a world folder")
    root = oracle.parent
    try:
        manifest_path = root / files.WORLD_MANIFEST_NAME
        if not stat.S_ISREG(manifest_path.lstat().st_mode):
            raise FormatError("the top-level world manifest is not a regular file")
        manifest = files.read_world_manifest(root)
    except OSError as error:
        raise FormatError(f"the world manifest cannot be read ({type(error).__name__})") from None
    if manifest["split"] != run.data["split_id"]:
        raise FormatError("the world manifest has another split than requested")
    if manifest["world_sha256"] != run.data["world_sha256"]:
        raise FormatError("the world manifest has another world hash than requested")
    if (seal_file is None) != (expected_seal is None):
        raise SealError("the seal file and its expected hash come together")
    if seal_file is not None:
        verified_seal = verify_seal(checked_path(seal_file), expected_seal)
        check_world_seal(manifest, verified_seal)
        if (
            run.data["seal_manifest_sha256"] is not None
            and run.data["seal_manifest_sha256"] != verified_seal.manifest_sha256
        ):
            raise SealError("the run names another seal manifest hash")
    elif "sealed" in (manifest["split"], run.data["split_id"]):
        raise SealError("a sealed world is opened with its seal file and the expected hash")
    try:
        if not stat.S_ISDIR(oracle.lstat().st_mode):
            raise FormatError("--oracle-dir is not a plain directory")
        os.listdir(oracle)
        if found := files.validate_world_dir(root):
            first = f"{found[0].code} {found[0].path}"
            raise FormatError(f"the world folder breaks the contract: {first}")
    except OSError as error:
        raise FormatError(f"the world folder cannot be read ({type(error).__name__})") from None
    try:
        world = World(root, run.rendering)
        if world.manifest != manifest or world.sha256 != run.data["world_sha256"]:
            raise FormatError("the world changed after the manifest was verified")
        return world
    except OSError as error:
        raise FormatError(f"the world folder cannot be read ({told(error)})") from None


def _load_tokenizer(path: str | os.PathLike | None, expected: str | None):
    """Load and verify a tokenizer without importing diagnostic projection code."""
    if path is None or expected is None:
        raise FormatError("diagnostic input: the tokenizer and its expected SHA-256 are required")
    from fcl.bench.data.tokens import TOKENIZER_FILE, TokenCounter

    path = Path(path)
    if path.name == TOKENIZER_FILE:
        checked_path(path)
        path = path.parent
    else:
        checked_path(path / TOKENIZER_FILE)
    tokenizer = TokenCounter(path)
    if tokenizer.sha256 != expected:
        raise FormatError("diagnostic input: tokenizer SHA-256 differs")
    return tokenizer


def verify_diagnostic(
    run: Run, world: World, tokenizer_path: str | os.PathLike | None,
) -> DiagnosticInput:
    """Read the submission once and compare it with an independently generated projection."""
    seal = run.execution.get("diagnostic_input")
    if seal is None:
        raise FormatError("diagnostic input: the run did not seal a projection")
    from fcl.bench.eval import oracle_input

    tokenizer = _load_tokenizer(tokenizer_path, run.manifest["model"]["tokenizer_sha256"])
    given = read_input(run.path / DIAGNOSTIC_NAME, seal["sha256"])
    canonical = oracle_input.build_input(
        world.root, world.manifest, rendering=run.rendering, tiers=run.tiers, arm=run.arm,
        harness_seed=run.execution["seeds"]["harness_seed"], tokenizer=tokenizer,
        k=seal["k"], fill_tokens=seal["fill_tokens"],
    )
    if given.data != canonical.data:
        raise FormatError("diagnostic input: the submission differs from independently reconstructed bytes")
    if any(cell.status != "ready" for cell in canonical.cells.values()):
        raise FormatError("diagnostic input: the run contains a NOT RUN tier")
    return canonical


class _RuntimePromptTokenizer:
    """Local tokenizer-only view that mirrors the runtime prompt token count."""

    _FILES = (
        "tokenizer.json", "tokenizer_config.json", "special_tokens_map.json", "added_tokens.json",
        "chat_template.jinja", "config.json",
    )

    def __init__(
        self, path: str | os.PathLike, model: Mapping
    ):
        from fcl.contracts.diagnostic import checked_path
        from tokenizers import Tokenizer

        given = Path(path)
        source = given.parent if given.name == "tokenizer.json" else given
        file_hashes = model["files"]
        names = [name for name in self._FILES if name in file_hashes]
        if "tokenizer.json" not in names:
            raise FormatError("score: the tokenizer file is not in the model manifest")
        if file_hashes["tokenizer.json"] != model["tokenizer_sha256"]:
            raise FormatError("score: model tokenizer hash does not match its file list")
        if model["chat_template_sha256"] is not None and not any(
            name != "tokenizer.json" for name in names
        ):
            raise FormatError("score: chat template assets are not in the model manifest")
        folder = None
        verified = {}
        for name in names:
            path = checked_path(source / name)
            try:
                data = path.read_bytes()
            except OSError as error:
                raise FormatError(
                    f"score: model tokenizer file cannot be read ({type(error).__name__})"
                ) from None
            if sha256_hex(data) != file_hashes[name]:
                raise FormatError("score: model tokenizer file SHA-256 differs")
            verified[name] = data
            folder = path.parent
        if folder is None:
            raise FormatError("score: model tokenizer files are missing")
        token_data = verified["tokenizer.json"]
        self._model_config = verified.get("config.json")
        self.sha256 = sha256_hex(token_data)
        self.chat_template_sha256 = None
        self._plain = None
        self._templated = None
        if len(verified) == 1:
            try:
                self._plain = Tokenizer.from_str(token_data.decode("utf-8"))
                self._plain.no_truncation()
                self._plain.no_padding()
            except Exception as error:
                raise FormatError(f"score: tokenizer cannot be read ({type(error).__name__})") from None
            return

        import tempfile

        try:
            with tempfile.TemporaryDirectory(prefix="fcl-score-tokenizer-") as temporary:
                for name, data in verified.items():
                    Path(temporary, name).write_bytes(data)
                from transformers import AutoTokenizer

                self._templated = AutoTokenizer.from_pretrained(
                    temporary, local_files_only=True, trust_remote_code=False, use_fast=True
                )
                template = getattr(self._templated, "chat_template", None)
                if template is not None and not isinstance(template, str):
                    raise FormatError("score: runtime tokenizer has no single chat template")
                self.chat_template_sha256 = None if template is None else sha256_hex(template.encode())
        except FormatError:
            raise
        except Exception as error:
            raise FormatError(f"score: runtime tokenizer cannot be read ({type(error).__name__})") from None
        if self.chat_template_sha256 != model["chat_template_sha256"]:
            raise FormatError("score: chat template SHA-256 differs")

    def count_prompt(self, prompt: str, *, chat_template: bool) -> int:
        if not isinstance(prompt, str) or type(chat_template) is not bool:
            raise FormatError("score: runtime prompt and template flag are malformed")
        if chat_template:
            rendered = self.render_prompt(prompt, chat_template=True)
            return len(self._templated(rendered, add_special_tokens=False)["input_ids"])
        if self._templated is not None:
            return len(self._templated(prompt, add_special_tokens=True)["input_ids"])
        return len(self._plain.encode(prompt, add_special_tokens=True).ids)

    def render_prompt(self, prompt: str, *, chat_template: bool | None = None) -> str:
        """Return the exact string the runtime hashes before tokenizing a prompt."""
        if not isinstance(prompt, str):
            raise FormatError("score: runtime prompt is malformed")
        if chat_template is None:
            chat_template = self.chat_template_sha256 is not None
        if type(chat_template) is not bool:
            raise FormatError("score: runtime template flag is malformed")
        if not chat_template:
            return prompt
        if self._templated is None or self.chat_template_sha256 is None:
            raise FormatError("score: chat template assets are required")
        return self._templated.apply_chat_template(
            [{"role": "user", "content": prompt}],
            tokenize=False,
            add_generation_prompt=True,
        )

    def encode(self, text: str, *, template: bool) -> list[int]:
        """Return verified input IDs; continuations can omit all special tokens."""
        if not isinstance(text, str) or type(template) is not bool:
            raise FormatError("score: runtime text and template flag are malformed")
        if template and self._templated is not None and self.chat_template_sha256 is not None:
            rendered = self._templated.apply_chat_template(
                [{"role": "user", "content": text}],
                tokenize=False,
                add_generation_prompt=True,
            )
            return list(self._templated(rendered, add_special_tokens=False)["input_ids"])
        if template:
            if self._templated is not None:
                return list(self._templated(text, add_special_tokens=True)["input_ids"])
            return list(self._plain.encode(text, add_special_tokens=True).ids)
        if self._templated is not None:
            return list(self._templated(text, add_special_tokens=False)["input_ids"])
        return list(self._plain.encode(text, add_special_tokens=False).ids)

    @property
    def vocab_size(self) -> int:
        """Count the verified tokenizer's vocabulary, including added tokens."""
        if self._templated is not None:
            return len(self._templated)
        return self._plain.get_vocab_size(with_added_tokens=True)

    @property
    def model_vocab_size(self) -> int | None:
        """Read the output vocabulary from the verified model configuration."""
        if self._model_config is None:
            return None
        config = parse_json(self._model_config)
        size = config.get("vocab_size") if isinstance(config, Mapping) else None
        return size if type(size) is int and size > 0 else None

    def decode(self, token_ids: Sequence[int]) -> str:
        """Decode continuation IDs with the runtime's skip-specials, no-cleanup settings."""
        if isinstance(token_ids, (str, bytes, bytearray)) or not isinstance(token_ids, Sequence):
            raise FormatError("score: continuation token ids are malformed")
        if self._templated is not None:
            return self._templated.decode(
                list(token_ids), skip_special_tokens=True, clean_up_tokenization_spaces=False,
            )
        return self._plain.decode(list(token_ids), skip_special_tokens=True)


# --- 옮긴 예측 --------------------------------------------------------------------------------


def merge_carried(
    run: Run,
    world: World,
    moved: Sequence[Carried],
    predictions: Sequence[Prediction],
    *,
    chat_template: bool | None,
    request: Callable[..., bytes] = request_bytes,
    diagnostic: DiagnosticInput | None = None,
    plan: CarryPlan | None = None,
) -> tuple[list[Prediction], list[str]]:
    """옮긴 줄마다 확인하고 뒤 칸의 예측을 만든다: (만든 예측, 어긋난 줄의 사유).

    두 칸의 요청이 byte로 같고, 가져온 칸의 예측이 runtime의 것(`predictions`)이고, 뒤 칸에는 runtime의
    예측이 없어야 한다. 예측은 칸만 바꾸고 나머지는 그대로다. `request`는 요청의 bytes를 만드는 함수다.
    """
    own = {(prediction.item_id, prediction.tier): prediction for prediction in predictions}
    made, reasons = [], []
    if not moved:
        return made, reasons
    if plan is None and run.in_arm_group and run.arm in CARRY_ARMS and chat_template is not None:
        plan = carry_plan(run, world, chat_template, diagnostic=diagnostic, request=request)
    admissible = set(plan.carried) if plan is not None else set()
    for number, line in enumerate(moved, start=1):
        try:
            if not run.in_arm_group or run.arm not in CARRY_ARMS:
                raise FormatError("예측을 옮기지 않는 arm임")
            if chat_template is None:
                raise FormatError("arm 설정을 몰라 요청을 다시 만들 수 없음")
            requests = []
            for tier in (line.source_tier, line.tier):
                if tier not in run.tiers or line.item_id not in world.item_ids(tier):
                    raise FormatError(f"{tier} 칸에서 묻는 문항이 아님")
                mode = run.sealed_mode or "gen"
                parts = (
                    world.pieces(tier) if diagnostic is None
                    else diagnostic.row(tier, line.item_id).parts
                )
                requests.append(
                    request(
                        run.arm, parts, world.question(line.item_id, mode), mode,
                        chat_template=chat_template,
                    )
                )  # fmt: skip
            if requests[0] != requests[1]:
                raise FormatError("두 칸의 요청이 byte로 같지 않음")
            if (line.item_id, line.tier) in own:
                raise FormatError(f"{line.tier} 칸에 runtime의 예측이 따로 있음")
            if (source := own.get((line.item_id, line.source_tier))) is None:
                raise FormatError(f"가져온 {line.source_tier} 칸에 runtime의 예측이 없음")
            if line not in admissible:
                raise FormatError("독립적으로 계산한 옮김 계획에 없는 줄임")
        except (ContractError, OSError) as error:
            reasons.append(f"옮긴 기록의 {number}번째 줄({line.item_id}): {told(error)}")
            continue
        made.append(replace(source, tier=line.tier))
    return made, reasons


def carry_plan(
    run: Run, world: World, chat_template: bool, *, diagnostic: DiagnosticInput | None = None,
    request: Callable[..., bytes] = request_bytes,
) -> CarryPlan:
    """Plan from learner cuts and independently selected diagnostic context."""
    if run.arm not in CARRY_ARMS:
        return CarryPlan()
    mode = run.sealed_mode or "gen"
    cells = [
        Cell(
            tier,
            world.pieces(tier),
            [world.question(item_id, mode) for item_id in world.item_ids(tier)],
            None if diagnostic is None else {
                item_id: diagnostic.row(tier, item_id).parts for item_id in world.item_ids(tier)
            },
        )
        for tier in run.tiers
    ]
    return plan_carry(run.arm, cells, mode, chat_template=chat_template, request=request)


# --- 채점 --------------------------------------------------------------------------------------


def _asked_tiers(world: World, tiers: Sequence[str], found: Records, moved: Sequence[Carried]):
    """문항을 모두 물은 칸. 과제 구간은 열려 있어도 된다: 예측은 답마다 응답하기 전에 쓰인다.

    복사본에만 물은 칸은 들지 않는다. 그런 칸에도 과제 구간은 있다.
    """
    asked = Counter()
    worked: set[str] = set()
    for event in found.events:
        tier, item_id = event.get("tier"), event.get("item_id")
        if not isinstance(tier, str):  # 손으로 고친 줄의 값은 key가 되지 못할 수 있다
            continue
        if event.get("event") == "asked":
            worked.add(tier)
            if isinstance(item_id, str):
                asked[item_id, tier] += 1
    taken = {(line.item_id, line.tier) for line in moved}
    return [
        tier for tier in tiers
        if tier in worked
        and all(asked[item, tier] or (item, tier) in taken for item in world.item_ids(tier))
    ]  # fmt: skip


def evaluate(
    run_dir: str | os.PathLike,
    oracle_dir: str | os.PathLike,
    mode: str,
    *,
    interim: bool = False,
    seal_file: str | os.PathLike | None = None,
    expected_seal: str | None = None,
    tokenizer: str | os.PathLike | None = None,
    request: Callable[..., bytes] = request_bytes,
) -> Outcome:
    """run 하나를 채점한다. 파일을 쓰지 않는다. 결과 레코드를 만들 수 없는 입력은 ContractError다."""
    run = integrity.open_run(run_dir)
    np0_prompt_tokenizer = None
    if run.arm == "np0":
        if mode not in ("gen", "choice-gen"):
            raise FormatError("np0 supports only gen and choice-gen readout modes")
        if tokenizer is None:
            raise FormatError("score: an np0 run requires --tokenizer")
        np0_prompt_tokenizer = _RuntimePromptTokenizer(tokenizer, run.manifest["model"])
    if run.sealed_mode not in (None, mode):
        raise FormatError(f"the run was sealed with the readout mode {run.sealed_mode}")
    if records.may_exist(run.path / records.DONE_NAME) == interim:
        raise FormatError(
            "--interim is for a run without DONE" if interim else "the run has no DONE yet"
        )
    world = _open_world(run, oracle_dir, seal_file, expected_seal)

    reasons = integrity.world_reasons(run, world)
    is_world = world.sha256 == run.data["world_sha256"]
    found = integrity.read_records(run, ended=not interim)
    reasons += integrity.find_reasons(run, found)
    diagnostic = verify_diagnostic(run, world, tokenizer) if run.is_diagnostic else None

    moved, carried_sha256, carried_read = [], None, True
    try:
        if records.may_exist(run.path / CARRIED_FILE):  # 대상이 없는 link도 있는 기록이다
            raw_carried = (run.path / CARRIED_FILE).read_bytes()
            carried_sha256 = sha256_hex(raw_carried)
            moved = parse_carried(raw_carried)
            if not moved:
                raise FormatError("옮긴 문항이 없음")
    except (ContractError, OSError) as error:
        carried_read = False
        reasons.append(f"{CARRIED_FILE}을 쓸 수 없음: {told(error)}")

    tiers = [tier for tier in run.tiers if world.item_ids(tier)]

    # 판정하는 조건을 갖고 있지 않으므로 상태와 등급은 늘 이 둘이다
    state = RunState(
        run_id=run.run_id, mode=mode, rendering=run.rendering, status="NOT RUN", grade=0,
        world_hash=world.sha256, carried_sha256=carried_sha256,
    )  # fmt: skip
    lines, unread = integrity.read_predictions(run.path / scoring.PREDICTIONS_FILE)
    reasons += unread
    items = {item.item_id: item for item in world.items}

    def refusal(prediction: Prediction) -> str | None:
        """계약의 채점이 받지 않을 예측의 까닭."""
        if prediction.tier not in tiers or prediction.item_id not in world.item_ids(
            prediction.tier
        ):
            return "그 칸에서 묻는 문항이 아님"
        try:
            scoring.match_prediction(
                items[prediction.item_id], prediction, world.person_names, state
            )
        except FormatError as error:
            return error.message
        return None

    own: list[Prediction] = []
    for number, prediction in lines:
        if (why := refusal(prediction)) is None:
            own.append(prediction)
        elif not interim or prediction.tier in tiers:
            reasons.append(f"예측 파일의 {number}번째 줄을 채점할 수 없음: {why}")

    if diagnostic is not None:
        integrity.verify_diagnostic_uses(run, found, world, diagnostic, mode, own)
    chat_template = None
    if run.in_arm_group:
        try:
            chat_template = integrity.arm_template(run)
        except ContractError:  # 사유는 `find_reasons`가 적었다
            pass
    plan = CarryPlan()
    if chat_template is not None and (moved or (not interim and run.sealed_mode is not None)):
        try:
            plan = carry_plan(run, world, chat_template, diagnostic=diagnostic, request=request)
        except OSError:
            raise
        except Exception as error:
            reasons.append(f"옮길 수 있는 문항을 다시 계산하지 못함: {told(error)}")
    made, wrong = merge_carried(
        run, world, moved, own, chat_template=chat_template, request=request,
        diagnostic=diagnostic, plan=plan,
    )
    reasons += wrong
    accepted_keys = {(prediction.item_id, prediction.tier) for prediction in made}
    accepted = [line for line in moved if (line.item_id, line.tier) in accepted_keys]
    if interim:
        tiers = _asked_tiers(world, tiers, found, accepted)
        own = [prediction for prediction in own if prediction.tier in tiers]
        made = [prediction for prediction in made if prediction.tier in tiers]
        accepted = [line for line in accepted if line.tier in tiers]
    if not tiers:
        raise FormatError("there is no tier to score in this run and world")
    carried = _by_tier(accepted)
    checks: dict[str, bool | None] = dict.fromkeys(integrity.CHECKS)
    matched = None
    if not interim:
        carried_items = carried if carried_read else None
        ledger_options = {} if np0_prompt_tokenizer is None else {"tokenizer": np0_prompt_tokenizer}
        checks, wrong = integrity.check_ledger(
            run, found, world, own, tiers, carried_items, **ledger_options,
        )
        reasons += wrong
        matched = integrity.ledger_match(checks)

    # 세계의 내용은 세계가 run의 것이고 장부가 온전해야 견줄 수 있다
    look = not interim and is_world and checks["metrics"] is True
    stream = question = (None, None)
    question_activity = None
    reasked: list[str] = []
    if look:
        stream = _compared("stream_match", lambda: integrity.compare_stream(run, found, world))
        if run.sealed_mode is not None and (not run.in_arm_group or chat_template is not None):
            compare_options = {} if diagnostic is None else {"diagnostic": diagnostic}
            if np0_prompt_tokenizer is not None:
                compare_options["tokenizer"] = np0_prompt_tokenizer
            elif integrity.is_bm25_arm(run.arm) or run.is_diagnostic:
                needs_unavailable_tokenizer = any(
                    event.get("event") == "unavailable" and event.get("tier") in tiers
                    for event in found.events
                )
                prompt_tokenizer = (
                    _RuntimePromptTokenizer(
                        tokenizer,
                        run.manifest["model"],
                    )
                    if tokenizer is not None and needs_unavailable_tokenizer else None
                )
                compare_options["tokenizer"] = prompt_tokenizer
            question = _compared(
                "question_match",
                lambda: integrity.compare_questions(
                    run, found, world, own, chat_template, **compare_options,
                ),
            )
        reasked = [tier for tier in plan.reasked if tier not in carried]
    result = scoring.score_run(
        replace(state, invalid_reasons=tuple(reasons), ledger_match=matched),
        world.items, [*own, *made], world.person_names, tiers=tiers,
    )  # fmt: skip

    if (
        integrity.is_bm25_arm(run.arm) and question[0] is True and stream[0] is True and matched is True
        and not interim and not result["invalid_reasons"]
    ):
        question_activity = integrity.question_activity(run, found, tiers)
        if not question_activity:
            question_activity = None

    retried = [prediction for prediction in own if prediction.retry_texts]
    differs = 0
    for prediction in retried:
        first = scoring.match_prediction(
            items[prediction.item_id], replace(prediction, retry_texts=()),
            world.person_names, state,
        )  # fmt: skip
        fails = first is not None and first.category == "format_fail"
        differs += matching.needs_retry(prediction.raw_text) != fails

    not_run = [t for t in vocab.TIERS if t not in run.tiers and world.item_ids(t)]
    code, origin = run.manifest["code"], run.weights_origin
    holds = {
        "invalid_reasons": not result["invalid_reasons"],
        "ledger_match": matched is True,
        "weights_origin": origin == "pinned-revision",
        "code_dirty": not code["dirty"],
        "code_source": code.get("source") in CODE_SOURCES,
        "done_status": found.done is not None and found.done["status"] == "OK",
        "interim": not interim,
        "stream_match": stream[0] is True,
        "question_match": question[0] is True,
        "diagnostic_arm": not run.is_diagnostic,
    }
    blockers = [name for name in BLOCKERS if not holds[name]]
    meta = {
        "schema_version": SCORE_META_SCHEMA_VERSION,
        "run_id": run.run_id,
        "result_sha256": None,
        "manifest_sha256": run.manifest_sha256,
        "done_sha256": found.done_sha256,
        "tiers_not_run": not_run if is_world else None,
        "sealed_readout_mode": run.sealed_mode,
        "interim": interim,
        "weights_origin": origin,
        "rehearsal": origin == "random-init",
        "evidence_eligible": not blockers,
        "evidence_blockers": blockers,
        "arm_manifest_compared": run.in_arm_group,
        "code_dirty": code["dirty"],
        "code_source": code.get("source"),
        "contaminated": found.contaminated,
        "ledger_checks": checks,
        "stream_match": stream[0],
        "stream_difference": stream[1],
        "question_match": question[0],
        "question_difference": question[1],
        "invalid_reasons": result["invalid_reasons"],
        "carried_items": _carried_counts(accepted) if carried_read else None,
        "reasked_tiers": reasked,
        "retried_items": len(retried),
        "retry_judgement_differs": differs,
    }
    if integrity.is_bm25_arm(run.arm):
        meta["question_activity"] = question_activity
    meta["result_sha256"] = sha256_hex(json_bytes(result) + b"\n")
    check_record(meta, _SCORE_META, "score meta")
    return Outcome(run, result, meta, carried)


def _by_tier(moved: Sequence[Carried]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for line in moved:
        found.setdefault(line.tier, []).append(line.item_id)
    return found


def _compared(name: str, look: Callable[[], dict | None]) -> tuple[bool | None, dict | None]:
    """(같은가, 처음 다른 자리). 견줄 파일이 읽히지 않거나 견주다가 끊기면 보지 못한 것이다.

    끊긴 까닭은 결과 파일에 자리가 없어 stderr에만 쓴다. 예외의 글에는 경로가 들 수 있어 이름만이다.
    """
    try:
        difference = look()
    except integrity.QuestionComparisonUnavailable:
        return None, None
    except Exception as error:  # 읽은 값의 모양은 확인하지 않았다. 어떤 예외를 내도 채점은 끝낸다
        print(f"fcl-eval: {name} was not compared ({type(error).__name__})", file=sys.stderr)
        return None, None
    return difference is None, difference


# --- 명령 ---------------------------------------------------------------------------------------


def add_seal_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--seal-file", type=Path, help="sealed 세계의 봉인 파일")
    parser.add_argument("--expected-seal", metavar="SHA256", help="봉인 파일의 기대 hash")


def add_arguments(parser: argparse.ArgumentParser) -> None:
    scoring.add_score_arguments(parser)
    add_seal_arguments(parser)
    _add_tokenizer_argument(parser)
    parser.add_argument("--interim", action="store_true", help="DONE이 없는 run의 중간 채점")
    parser.add_argument("--out", type=Path, help="중간 채점의 결과 파일(run 폴더와 세계 폴더 밖)")


def _interim_paths(options: argparse.Namespace, environ: Mapping[str, str]) -> tuple[Path, Path]:
    world = Path(os.path.abspath(options.oracle_dir)).parent
    out = places.output_file(
        options.out, "--out", environ, runs=[options.run_dir], worlds=[world]
    )
    return out, out.with_name(f"{out.stem}.{SCORE_META_FILE}")


def command(options: argparse.Namespace, environ: Mapping[str, str]) -> int:
    if options.interim != (options.out is not None):
        raise FormatError("--interim and --out come together")
    comparison_path = None
    if options.interim:
        paths = _interim_paths(options, environ)
    else:
        run_dir = check_under_results(options.run_dir, environ)
        paths = run_dir / scoring.RESULT_FILE, run_dir / SCORE_META_FILE
        comparison_path = run_dir / integrity.SCORE_COMPARISONS_FILE
    for path in paths:
        places.check_regular(path)
    if comparison_path is not None:
        places.check_regular(comparison_path)
    outcome = evaluate(
        options.run_dir, options.oracle_dir, options.mode, interim=options.interim,
        seal_file=options.seal_file, expected_seal=options.expected_seal,
        tokenizer=options.tokenizer,
    )  # fmt: skip
    if options.interim:
        paths[0].parent.mkdir(parents=True, exist_ok=True)
    scoring.write_result(paths[0], outcome.result)
    write_meta(paths[1], outcome.meta)
    if comparison_path is not None:
        write_comparison_proof(comparison_path, outcome.run, outcome.meta)
    print(f"{outcome.run.run_id}: {paths[0].name}과 {paths[1].name}을 썼다 (판정 전)")
    for reason in outcome.result["invalid_reasons"]:
        print(f"  INVALID: {reason}")
    return scoring.exit_code(outcome.result)

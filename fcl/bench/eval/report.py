"""`fcl-eval report`: 채점한 run 여럿의 보고서(JSON과 markdown). docs/18 §5.1·§5.2, docs/22 C3·C4.

값의 출처는 셋이다. 비용은 그 run의 장부(`metrics.jsonl`)에서만 계산하고, 점수는 `result.json`에서,
근거 자격과 옮긴 문항은 `score_meta.json`에서 온다. 셋이 서로의 것이 아니면 보고서를 내지 않는다.

**없는 값**은 `NOT RUN`이고 0으로 쓰지 않는다. 문항이 없는 과제 종류의 정답률, 닫히지 않은 구간, 믿을 수
없는 장부의 비용, INVALID인 run의 점수가 그렇다.

모든 행은 run_id와 그 run의 표시(무작위 초기화 모델인가, 근거 자격이 있는가)로 시작한다. 과제 종류를 합친
값은 「보조」의 자리에만 있다. 글 전체가 가장 낮은 등급의 문구 검사(`wording`)를 지나야 파일을 쓴다.
"""

from __future__ import annotations

import argparse
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

from fcl.bench.eval import integrity, wording
from fcl.bench.eval.score import SCORE_META_FILE, read_meta, resolved
from fcl.contracts import ledger, scoring, vocab
from fcl.contracts.canon import json_bytes, sha256_file
from fcl.contracts.errors import LEDGER_MISMATCH, ContractError, FormatError
from fcl.runtime import manifest as records
from fcl.runtime.paths import check_under_results
from fcl.runtime.recorder import METRICS_NAME

REPORT_SCHEMA_VERSION = "fcl.eval-report/v0"
REPORT_JSON, REPORT_MARKDOWN = "report.json", "report.md"
MISSING = "NOT RUN"

SEGMENT_NAMES = {"feed": "투입", "task": "과제", "sleep": "투입 가운데 Sleep", "prep": "준비"}
_SEGMENT_FIELDS = (
    ("호출", "model_ops"), ("임베딩 호출", "embed_calls"), ("도구 호출", "tool_calls"),
    ("context 최대", "context_max"), ("P50", "context_p50"), ("P95", "context_p95"),
    ("최대 / served W", "context_limit_ratio_max"), ("시간(ms)", "wall_ms"),
    ("입력 token", "tokens_in"), ("출력 token", "tokens_out"), ("총 token", "tokens_total"),
)  # fmt: skip


# --- run 하나의 값 ---------------------------------------------------------------------------


def _end_mark(run: integrity.Run, *, valid: bool) -> dict | None:
    """`DONE`. 읽지 못하면 채점할 때 이미 무효인 run만 None이고, 유효하던 run은 LEDGER_MISMATCH다."""
    try:
        return records.read_done(run.path)
    except (OSError, ValueError, RecursionError) as error:
        if not valid:
            return None
        why = integrity.told(error)
        raise ContractError(LEDGER_MISMATCH, f"DONE cannot be read ({why})") from None


def _rows(run: integrity.Run, done: Mapping | None) -> list | None:
    """비용을 계산할 장부. `DONE`이 적은 그 파일이 아니거나 끝난 run의 것이 아니면 None이다."""
    if done is None:
        return None
    try:
        listed = done["outputs"].get(METRICS_NAME)
        data = (run.path / METRICS_NAME).read_bytes()
        if sha256_file(run.path / METRICS_NAME) != listed:
            return None
        return ledger.check_metrics(ledger.parse_metrics(data), complete=True)
    except (ContractError, OSError, ValueError, RecursionError):
        return None


def _storage(rows: Sequence[Mapping]) -> dict[str, dict]:
    """칸 → 그 칸의 투입이 끝났을 때의 state 크기와 앞 칸보다 는 양."""
    tier_of = {(r["clock_id"], r["segment_seq"]): r["tier"]
               for r in rows if r["row_type"] == "segment"}  # fmt: skip
    ends = {tier_of[r["clock_id"], r["segment_seq"]]: r["state_bytes"]
            for r in rows if (r["row_type"], r["segment"]) == ("state", "feed")}  # fmt: skip
    found, before = {}, 0
    for tier in vocab.TIERS:
        if tier in ends:
            found[tier] = {"state_bytes": ends[tier], "state_growth": ends[tier] - before}
            before = ends[tier]
    return found


def _scores(summary: Mapping) -> dict:
    """한 칸의 점수. 문항이 없거나 채점한 답이 없는 자리는 None이다."""
    types = {}
    for name, counts in summary["by_type"].items():
        there, scored = counts["n"] > 0, counts["scored"] > 0
        types[name] = {
            "n": counts["n"] if there else None,
            "scored": counts["scored"] if there else None,
            "correct": counts["correct"] if scored else None,
            "accuracy": counts["accuracy"],
            "unavailable": counts["categories"]["unavailable"] if there else None,
        }
    askback = summary["askback"]
    answered = askback["answerable_scored"] > 0
    return {
        "by_type": types,
        "askback": {
            "askback_accuracy": askback["askback_accuracy"],
            "hold_spurious": askback["hold_spurious"] if answered else None,
            "hold_spurious_rate": askback["hold_spurious_rate"],
            "hedged_answers": askback["hedged_answers"] if answered else None,
            "hedged_answer_rate": askback["hedged_answer_rate"],
        },
        "unavailable": sum(c["categories"]["unavailable"] for c in summary["by_type"].values()),
        "secondary": dict(summary["secondary"]),
    }


def _costs(rows: Sequence[Mapping], tiers: Iterable[str]) -> tuple[dict, dict]:
    """(run 전체의 비용, 칸마다의 비용). 모두 장부에서만 센다."""
    whole, cells = ledger.five_values(rows), ledger.tier_values(rows)
    storage = _storage(rows)
    total = {
        "segments": {name: whole[name] for name in SEGMENT_NAMES},
        "answer_requests": whole["answer_requests"],
        "model_ops": whole["model_ops"],
        "retries": sum(r["row_type"] == "call" and r["retry_index"] > 0 for r in rows),
        **ledger.state_and_flops(rows),
    }
    by_tier = {
        tier: {
            "feed": cells[tier]["increment"]["feed"],
            "feed_cumulative": cells[tier]["cumulative"]["feed"],
            "task": cells[tier]["increment"]["task"],
            "answer_requests": cells[tier]["increment"]["answer_requests"],
            "model_ops": cells[tier]["increment"]["model_ops"],
            **storage.get(tier, {"state_bytes": None, "state_growth": None}),
        }
        for tier in tiers
        if tier in cells
    }
    return total, by_tier


def _read_scored(run: integrity.Run) -> tuple[dict, dict]:
    """서로의 것인 `result.json`과 `score_meta.json`."""
    try:
        result = scoring.read_result(run.path / scoring.RESULT_FILE)
        meta = read_meta(run.path / SCORE_META_FILE)
        digest = sha256_file(run.path / scoring.RESULT_FILE)
    except OSError as error:
        raise FormatError(f"report: the run is not scored ({integrity.told(error)})") from None
    wording.check_label(result["status"], result["grade"])
    if not run.run_id == result["run_id"] == meta["run_id"] or meta["result_sha256"] != digest:
        raise ContractError(LEDGER_MISMATCH, "report: the scoring files are of another run")
    return result, meta


def describe_run(run_dir: Path) -> dict:
    """run 폴더 하나의 보고. 없는 값은 None이다."""
    run = integrity.open_run(run_dir)
    result, meta = _read_scored(run)
    valid = not result["invalid_reasons"]
    done = _end_mark(run, valid=valid)
    if valid:  # 채점한 뒤에 바뀐 파일의 값을 싣지 않는다
        compared = records.verify_outputs(run.path, done)
        if compared["missing"] or compared["mismatched"]:
            raise ContractError(LEDGER_MISMATCH, "report: the run changed after it was scored")
    rows = _rows(run, done)
    costs, by_tier = (None, {}) if rows is None else _costs(rows, result["tiers"])
    model, execution = run.manifest["model"], run.execution
    moved = meta["carried_items"]  # None이면 옮긴 기록을 읽지 못해 수를 모른다
    return {
        "run_id": run.run_id,
        "world_sha256": result["world_hash"],
        "group": execution["group"],
        "arm": run.arm,
        "rendering": result["rendering"],
        "readout_mode": result["mode"],
        "model": model["id"],
        "weights_origin": meta["weights_origin"],
        "status": result["status"],
        "grade": result["grade"],
        "status_text": wording.status_text(result["status"], result["grade"]),
        "evidence_eligible": meta["evidence_eligible"],
        "evidence_blockers": meta["evidence_blockers"],
        "rehearsal": meta["rehearsal"],
        "contaminated": meta["contaminated"],
        "invalid_reasons": result["invalid_reasons"],
        "costs": costs,
        "tiers": {
            tier: {
                "costs": by_tier.get(tier),
                "scores": _scores(summary) if valid else None,
                "carried_items": None if moved is None else moved.get(tier, 0),
            }
            for tier, summary in result["tiers"].items()
        },
        "reasked_tiers": [
            {
                "tier": tier,
                "extra_calls": by_tier[tier]["task"]["model_ops"] if tier in by_tier else None,
            }
            for tier in meta["reasked_tiers"]
        ],
    }


# --- 글 ---------------------------------------------------------------------------------------


def _filled(value: object) -> object:
    """None을 `NOT RUN`으로 바꾼 것."""
    if isinstance(value, Mapping):
        return {name: _filled(item) for name, item in value.items()}
    if isinstance(value, list):
        return [_filled(item) for item in value]
    return MISSING if value is None else value


def _shown(value: object) -> str:
    if value is None:
        return MISSING
    if isinstance(value, bool):
        return "예" if value else "아니오"
    return f"{value:.4f}".rstrip("0").rstrip(".") if isinstance(value, float) else str(value)


def _mark(run: Mapping) -> str:
    """행마다 붙는 표시."""
    if run["rehearsal"]:
        mark = wording.REHEARSAL
    else:
        mark = "근거 자격 있음" if run["evidence_eligible"] else "근거 아님"
    return f"INVALID, {mark}" if run["invalid_reasons"] else mark


def _table(title: str, columns: Sequence[str], rows: Iterable[Sequence[object]]) -> list[str]:
    head = ["run_id", "표시", *columns]
    lines = [f"## {title}", "", f"| {' | '.join(head)} |", f"|{'---|' * len(head)}"]
    lines += [f"| {' | '.join(map(_shown, row))} |" for row in rows]
    return [*lines, ""]


def _segment_cells(values: Mapping | None) -> list[object]:
    return [None if values is None else values[field] for _, field in _SEGMENT_FIELDS]


def render_markdown(runs: Sequence[Mapping]) -> str:
    grade = min(run["grade"] for run in runs)
    segment_columns = [name for name, _ in _SEGMENT_FIELDS]
    cells = [(run, tier, cell) for run in runs for tier, cell in run["tiers"].items()]

    def own(run: Mapping, *values: object) -> list[object]:
        return [run["run_id"], _mark(run), *values]

    def cost(run: Mapping, name: str) -> object:
        return None if run["costs"] is None else run["costs"][name]

    def tier_cost(cell: Mapping, name: str) -> object:
        return None if cell["costs"] is None else cell["costs"][name]

    lines = ["# 채점 보고서", ""]
    lines += [f"없는 값은 {MISSING}이다. 비용은 그 run의 장부에서 계산했다.", ""]
    lines += _table(
        "run",
        ["결과 상태", "근거 자격", "막은 조건", "군", "arm", "렌더링", "읽기 방식", "모델",
         "가중치의 출처"],
        [own(run, run["status_text"], run["evidence_eligible"],
             ", ".join(run["evidence_blockers"]) or "없음", run["group"], run["arm"],
             run["rendering"], run["readout_mode"], run["model"], run["weights_origin"])
         for run in runs],
    )  # fmt: skip
    lines += _table(
        "run 전체의 장부",
        ["답 생성 요청 수", "모델 연산 전체 수", "재시도", "저장 끝(bytes)", "저장 최대(bytes)",
         "TFLOP 어림", "붐빈 host"],
        [own(run, *(cost(run, name) for name in (
            "answer_requests", "model_ops", "retries", "state_bytes_end", "state_bytes_max",
            "tflop_total")), run["contaminated"]) for run in runs],
    )  # fmt: skip
    lines += _table(
        "구간별 비용(run 전체)",
        ["구간", *segment_columns],
        [own(run, text, *_segment_cells((cost(run, "segments") or {}).get(name)))
         for run in runs for name, text in SEGMENT_NAMES.items()],
    )  # fmt: skip
    parts = {"feed": "투입(이 칸의 증분)", "feed_cumulative": "투입(이 칸까지)", "task": "과제"}
    lines += _table(
        "칸마다의 구간별 비용",
        ["칸", "구간", *segment_columns],
        [own(run, tier, text, *_segment_cells(tier_cost(cell, name)))
         for run, tier, cell in cells for name, text in parts.items()],
    )  # fmt: skip
    lines += _table(
        "칸마다의 호출, 저장, 문항",
        ["칸", "답 생성 요청 수", "모델 연산 전체 수", "저장(bytes)", "저장 증가(bytes)", "불가",
         "옮긴 문항"],
        [own(run, tier, *(tier_cost(cell, name) for name in (
            "answer_requests", "model_ops", "state_bytes", "state_growth")),
             cell["scores"] and cell["scores"]["unavailable"], cell["carried_items"])
         for run, tier, cell in cells],
    )  # fmt: skip
    fields = ("n", "scored", "correct", "accuracy", "unavailable")
    lines += _table(
        "과제별 정답률",
        ["칸", "과제", "문항", "채점", "정답", "정답률", "불가"],
        [own(run, tier, name, *(
            cell["scores"] and cell["scores"]["by_type"][name][field] for field in fields))
         for run, tier, cell in cells for name in vocab.TASK_TYPES],
    )  # fmt: skip
    fields = ("askback_accuracy", "hold_spurious", "hold_spurious_rate", "hedged_answer_rate")
    lines += _table(
        "되묻기와 보류",
        ["칸", "되묻기 정확도", "hold_spurious", "hold_spurious 비율",
         "보류 문구와 값이 함께 나온 답의 비율"],
        [own(run, tier, *(cell["scores"] and cell["scores"]["askback"][name] for name in fields))
         for run, tier, cell in cells],
    )  # fmt: skip
    lines += _table(
        "보조: 과제 종류를 합친 값",
        ["칸", "종류별 정답률의 평균"],
        [own(run, tier, cell["scores"] and cell["scores"]["secondary"]["macro_accuracy"])
         for run, tier, cell in cells],
    )  # fmt: skip

    notes = [
        f"- {run['run_id']}: {again['tier']} 칸은 모든 문항을 앞 칸에서 옮길 수 있어, 과제 구간이 비지 "
        f"않게 모두 다시 물었다. 그래서 호출이 {_shown(again['extra_calls'])}건 늘었다"
        for run in runs for again in run["reasked_tiers"]
    ]  # fmt: skip
    notes += [f"- {run['run_id']}: INVALID. {reason}"
              for run in runs for reason in run["invalid_reasons"]]  # fmt: skip
    if notes:
        lines += ["## 덧붙임", "", *notes, ""]
    if len({run["rendering"] for run in runs}) > 1:
        lines += ["## 렌더링", "", f"{wording.rendering_sentence(grade)}.", ""]
    return "\n".join(lines)


def build(run_dirs: Sequence[Path]) -> dict[str, bytes]:
    """파일 이름 → bytes. 문구 검사를 지난 것만 돌려준다."""
    runs = [describe_run(run_dir) for run_dir in run_dirs]
    if len({run["run_id"] for run in runs}) != len(runs):
        raise FormatError("report: two run folders have the same run_id")
    text = render_markdown(runs)
    data = json_bytes({"schema_version": REPORT_SCHEMA_VERSION, "runs": _filled(runs)})
    for written in (text, data.decode()):
        wording.check_text(written, min(run["grade"] for run in runs))
    return {REPORT_JSON: data + b"\n", REPORT_MARKDOWN: text.encode()}


# --- 명령 ---------------------------------------------------------------------------------------


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--run-dir", required=True, type=Path, action="append",
                        help="채점한 run 폴더. 여러 번 준다")  # fmt: skip
    parser.add_argument("--out-dir", required=True, type=Path,
                        help=f"{REPORT_JSON}과 {REPORT_MARKDOWN}을 쓸 폴더(run 폴더 밖)")  # fmt: skip


def command(options: argparse.Namespace, environ: Mapping[str, str]) -> int:
    out = check_under_results(options.out_dir, environ)
    if any(out.is_relative_to(resolved(run_dir)) for run_dir in options.run_dir):
        raise FormatError("--out-dir is outside the run folders")
    written = build(options.run_dir)
    out.mkdir(parents=True, exist_ok=True)
    for name, data in written.items():
        (out / name).write_bytes(data)
    print(f"run {len(options.run_dir)}개의 {REPORT_JSON}과 {REPORT_MARKDOWN}을 썼다")
    return scoring.EXIT_SCORED

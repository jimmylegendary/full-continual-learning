"""`fcl-eval report`: 채점한 run 여럿의 보고서(JSON과 markdown). docs/18 §5.1·§5.2, docs/22 C3·C4.

값의 출처는 셋이다. 비용은 그 run의 장부(`metrics.jsonl`)에서만 계산하고, 점수는 `result.json`에서,
근거 자격과 옮긴 문항은 `score_meta.json`에서 온다. 두 파일이 서로의 것이 아니거나 채점한 뒤에 run이 바뀌었으면
(`score.check_scored`) 보고서를 내지 않는다.

**없는 값**은 `NOT RUN`이고 0으로 쓰지 않는다. 문항이 없는 과제 종류의 정답률, 닫히지 않은 구간, 믿을 수
없거나 다른 run의 이름이 적힌 장부의 비용, INVALID인 run의 점수가 그렇다. 세계에 문항이 있는데 run이 돌지 않은
칸은 `tiers_not_run`에 있고, 칸마다의 표에 값이 모두 `NOT RUN`인 행으로 나온다.

**복사본에 묻기.** `probes`는 run이 state의 복사본에 물은 것을 칸과 구간마다 더한 것이다(요청 수, 문항 수, 걸린
시간의 합). `events.jsonl`에서 온다. 이 시간은 그 구간의 시간에 이미 들어 있고 빼지 않는다. 과제 구간의 시간에는
질문과 복사본에 묻기 사이에 쉰 시간도 드는데, `elapsed_ms`는 복사본에 묻는 데 든 시간만이고 그 쉰 시간은 드러내지 않는다.

모든 행은 run_id와 그 run의 표시(무작위 초기화 모델인가, 근거 자격이 있는가)로 시작한다. 과제 종류를 합친
값은 「보조」의 자리에만 있다. 글 전체가 가장 낮은 등급의 문구 검사(`wording`)를 지나야 파일을 쓴다.
"""

from __future__ import annotations

import argparse
from collections.abc import Iterable, Mapping, Sequence
from functools import partial
from pathlib import Path

from fcl.bench.eval import integrity, oracle_input, places, score, wording
from fcl.contracts import ledger, scoring, vocab
from fcl.contracts.canon import json_bytes, parse_json, sha256_hex
from fcl.contracts.errors import ContractError, FormatError
from fcl.runtime.manifest import EVENTS_NAME
from fcl.runtime.recorder import METRICS_NAME

REPORT_SCHEMA_VERSION = "fcl.eval-report/v2"
REPORT_JSON, REPORT_MARKDOWN = places.REPORT_FILES
MISSING = "NOT RUN"

SEGMENT_NAMES = {"feed": "투입", "task": "과제", "sleep": "투입 가운데 Sleep", "prep": "준비"}
_SEGMENT_FIELDS = (
    ("호출", "model_ops"), ("임베딩 호출", "embed_calls"), ("도구 호출", "tool_calls"),
    ("context 최대", "context_max"), ("P50", "context_p50"), ("P95", "context_p95"),
    ("최대 / served W", "context_limit_ratio_max"), ("시간(ms)", "wall_ms"),
    ("입력 token", "tokens_in"), ("출력 token", "tokens_out"), ("총 token", "tokens_total"),
)  # fmt: skip


# --- run 하나의 값 ---------------------------------------------------------------------------


def _listed(run: integrity.Run, done: Mapping | None, name: str) -> bytes | None:
    """`DONE`이 적은 그 파일의 내용. 아니면 None이다."""
    if done is None:
        return None
    try:
        data = (run.path / name).read_bytes()
    except OSError:
        return None
    return data if sha256_hex(data) == done["outputs"].get(name) else None


def _rows(run: integrity.Run, done: Mapping | None) -> list | None:
    """비용을 계산할 장부. `DONE`이 적은 그 파일이 아니거나, 끝난 이 run의 것이 아니면 None이다."""
    data = _listed(run, done, METRICS_NAME)
    if data is None:
        return None
    try:
        rows = ledger.check_metrics(ledger.parse_metrics(data), complete=True)
    except (ContractError, ValueError, RecursionError):
        return None
    return None if integrity.other_names(run, rows) else rows


def _probes(run: integrity.Run, done: Mapping | None) -> list[dict] | None:
    """칸과 구간마다 복사본에 물은 것의 합. 이벤트가 `DONE`이 적은 그 파일이 아니거나 꼴이 다르면 None이다."""
    data = _listed(run, done, EVENTS_NAME)
    if data is None:
        return None
    found: dict[tuple[int, int], list[Mapping]] = {}
    tiers, segments = tuple(vocab.TIERS), tuple(SEGMENT_NAMES)
    try:
        for event in map(parse_json, data.splitlines()):
            if event["event"] == "probed":
                place = tiers.index(event["tier"]), segments.index(event["segment"])
                found.setdefault(place, []).append(event)
        return [
            {
                "tier": tiers[tier],
                "segment": segments[segment],
                "requests": len(events),
                "items": sum(event["count"] for event in events),
                "elapsed_ms": ledger.sum_ms(event["elapsed_ms"] for event in events),
            }
            for (tier, segment), events in sorted(found.items(), key=lambda pair: pair[0])
        ]
    except (ContractError, KeyError, TypeError, ValueError, RecursionError):
        return None


def _storage(rows: Sequence[Mapping]) -> dict[str, dict]:
    """칸 → 그 칸의 투입(뒤따른 Sleep까지)이 끝났을 때의 state 크기와 앞 칸보다 는 양."""
    tier_of = {(r["clock_id"], r["segment_seq"]): r["tier"]
               for r in rows if r["row_type"] == "segment"}  # fmt: skip
    ends = {tier_of[r["clock_id"], r["segment_seq"]]: r["state_bytes"]
            for r in rows
            if r["row_type"] == "state" and r["segment"] in ledger.REPORT_SEGMENTS["feed"]}  # fmt: skip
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


def _activity_total(activity: Mapping | None) -> dict | None:
    """합계는 검증되어 저장된 칸 값으로만 계산한다."""
    if activity is None:
        return None
    return {
        name: sum(cell[name] for cell in activity.values())
        for name in ("asked", "searched", "answer_calls", "unavailable")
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
    if any(
        row["row_type"] == "call" and row["call_kind"] in ledger.BACKWARD_KINDS
        and "forward_context_tokens" not in row
        for row in rows
    ):
        total["legacy_autograd_context"] = True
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


def describe_run(
    run_dir: Path, *, oracle_dir: Path | None = None, tokenizer: Path | None = None,
    seal_file: Path | None = None, expected_seal: str | None = None,
) -> dict:
    """검증한 점수 메타와 run 비용을 보고한다. 없는 값은 None이다."""
    run = integrity.open_run(run_dir)
    if run.is_diagnostic and (oracle_dir is None or tokenizer is None):
        raise FormatError("report: a diagnostic run requires --oracle-dir and --tokenizer")
    if integrity.is_compact_arm(run.arm) and (oracle_dir is None or tokenizer is None):
        raise FormatError("report: a compact run requires --oracle-dir and --tokenizer")
    if run.arm == "np0" and (oracle_dir is None or tokenizer is None):
        raise FormatError("report: an np0 run requires --oracle-dir and --tokenizer")
    result, meta, done = score.check_scored_with_done(
        run, oracle_dir=oracle_dir, tokenizer=tokenizer, seal_file=seal_file,
        expected_seal=expected_seal,
    )
    np0 = {}
    if run.arm == "np0":
        fully_checked = (
            not result["invalid_reasons"]
            and integrity.ledger_match(meta["ledger_checks"]) is True
            and meta["stream_match"] is True
            and meta["question_match"] is True
        )
        if fully_checked:
            found = integrity.read_records(run, ended=True)
            tiers = [tier for tier in run.tiers if tier in result["tiers"]]
            np0["np0_activity"] = integrity.np0_activity(run, found, tiers)
    diagnostic = {}
    if run.is_diagnostic:
        world = score._open_world(run, oracle_dir, seal_file, expected_seal)
        verified = score.verify_diagnostic(run, world, tokenizer)
        diagnostic["diagnostic"] = {
            **verified.seal,
            "context_tokens": {
                tier: {item_id: row.context_tokens for item_id, row in cell.rows.items()}
                for tier, cell in verified.cells.items()
            },
            "served_w": run.execution["harness"]["served_context_w"],
        }
    compact = {}
    if integrity.is_compact_arm(run.arm):
        integrity.check_done_files(run, done)
        world = score._open_world(run, oracle_dir, seal_file, expected_seal)
        model = run.manifest["model"]
        plain = oracle_input.load_tokenizer(tokenizer, model["tokenizer_sha256"])
        prompt = score._RuntimePromptTokenizer(tokenizer, model)
        template = integrity.arm_template(run)
        if template is None or template != (model["chat_template_sha256"] is not None):
            raise FormatError("report: compact prompt settings differ from the sealed model")
        found = integrity.read_records(run, ended=True)
        compact["compact_activity"] = _compact_rates(integrity.compact_activity(
            run, found, world, count_plain=plain.count,
            count_prompt=partial(prompt.count_prompt, chat_template=template),
        ))
    wording.check_label(result["status"], result["grade"])
    valid = not result["invalid_reasons"]
    rows = _rows(run, done)
    costs, by_tier = (None, {}) if rows is None else _costs(rows, result["tiers"])
    model, execution = run.manifest["model"], run.execution
    moved = meta["carried_items"]  # None이면 옮긴 기록을 읽지 못해 수를 모른다
    is_bm25 = integrity.is_bm25_arm(run.arm)
    activity = meta.get("question_activity") if is_bm25 else None
    return {
        **diagnostic,
        **compact,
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
        "probes": _probes(run, done),
        **({"question_activity": _activity_total(activity)} if is_bm25 else {}),
        **np0,
        "tiers": {
            tier: {
                "costs": by_tier.get(tier),
                "scores": _scores(summary) if valid else None,
                "carried_items": None if moved is None else moved.get(tier, 0),
                **({"question_activity": None if activity is None else activity.get(tier)}
                   if is_bm25 else {}),
            }
            for tier, summary in result["tiers"].items()
        },
        "tiers_not_run": meta["tiers_not_run"],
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


def _cells(run: Mapping) -> list[tuple[Mapping, str, Mapping]]:
    """칸마다의 표에 나올 (run, 칸, 값). 돌지 않은 칸은 값이 모두 None이다. 작은 칸부터다."""
    empty = dict.fromkeys(("costs", "scores", "carried_items"))
    found = {**run["tiers"], **dict.fromkeys(run["tiers_not_run"] or (), empty)}
    return [(run, tier, found[tier]) for tier in vocab.TIERS if tier in found]


def _compact_rates(counts: dict) -> dict:
    return {
        **counts,
        "first_compliance": {
            "numerator": counts["first_accepted"], "denominator": counts["first_attempts"],
        },
        "after_retry_compliance": {
            "numerator": counts["accepted_after_retry_policy"], "denominator": counts["bundles_attempted"],
        },
    }


def _compact_total(runs: Sequence[Mapping]) -> dict:
    return _compact_rates({
        name: sum(run["compact_activity"][name] for run in runs)
        for name in integrity.COMPACT_COUNTS
    })


def _compact_table(runs: Sequence[Mapping]) -> list[str]:
    compact = [run for run in runs if "compact_activity" in run]
    if not compact:
        return []
    fields = (
        ("1회차 410 token 이하 / 1회차 raw 호출", "first_compliance"),
        ("재요약 포함 410 token 이하 / 시도 묶음", "after_retry_compliance"),
        ("1회차 길이 측정", "first_measured"),
        ("재요약 호출", "retry_attempts"),
        ("재요약 상한 준수", "retry_accepted"),
        ("게시한 요약", "published"),
        ("두 번 초과", "failed_twice"),
        ("빈 출력", "blank_outputs"),
        ("입력 한도 초과", "input_limit"),
        ("예산 중단", "budget_interrupted"),
        ("기타 중단", "other_interruptions"),
        ("요약 raw 호출", "raw_calls"),
    )
    activity = [(run["run_id"], _mark(run), run["compact_activity"]) for run in compact]
    activity.append(("전체", "", _compact_total(compact)))
    rows = []
    for name, mark, values in activity:
        for label, key in fields:
            value = values[key]
            displayed = f"{value['numerator']} / {value['denominator']}" if isinstance(value, Mapping) else value
            rows.append((name, mark, label, displayed))
    return _table("누적 요약 상한 준수", ["항목", "측정"], rows)


def render_markdown(runs: Sequence[Mapping]) -> str:
    grade = min(run["grade"] for run in runs)
    segment_columns = [name for name, _ in _SEGMENT_FIELDS]
    cells = [cell for run in runs for cell in _cells(run)]

    def own(run: Mapping, *values: object) -> list[object]:
        return [run["run_id"], _mark(run), *values]

    def cost(run: Mapping, name: str) -> object:
        return None if run["costs"] is None else run["costs"][name]

    def tier_cost(cell: Mapping, name: str) -> object:
        return None if cell["costs"] is None else cell["costs"][name]

    lines = ["# 채점 보고서", ""]
    lines += [f"없는 값은 {MISSING}이다. 비용은 그 run의 장부에서 계산했다.", ""]
    lines += [
        "`question_match`는 첫 질문의 요청, 원시 출력이나 되묻기 틀에 따른 답, 불가의 입력 길이 근거를 "
        "확인한다. null은 이 대조를 수행할 수 없었다는 뜻이다.",
        "",
    ]
    lines += _table(
        "run",
        ["결과 상태", "근거 자격", "막은 조건", "군", "arm", "렌더링", "읽기 방식", "모델",
         "가중치의 출처", "세계 hash"],
        [own(run, run["status_text"], run["evidence_eligible"],
             ", ".join(run["evidence_blockers"]) or "없음", run["group"], run["arm"],
             run["rendering"], run["readout_mode"], run["model"], run["weights_origin"],
             run["world_sha256"])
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
    np0_rows = []
    for run in runs:
        activity = run.get("np0_activity")
        if activity is None:
            continue
        for tier, counts in activity["by_tier"].items():
            np0_rows += [
                own(run, tier, f"처리 {name}", count)
                for name, count in counts["actions"].items()
            ]
            np0_rows += [
                own(run, tier, f"첫 경로 {name}", count)
                for name, count in counts["routes"].items()
            ]
            np0_rows.append(own(run, tier, "반복 질문", counts["reasks"]))
        np0_rows.append(own(run, "전체", "재생 정책", activity["replay_policy"]))
    if np0_rows:
        lines += _table("np0 활동", ["칸", "항목", "count"], np0_rows)
    rag_runs = [run for run in runs if "question_activity" in run]
    if rag_runs:
        activity_names = ("asked", "searched", "answer_calls", "unavailable")
        activity_rows = [
            own(run, "전체", name, (run["question_activity"] or {}).get(name))
            for run in rag_runs for name in activity_names
        ]
        activity_rows += [
            own(run, tier, name, (cell.get("question_activity") or {}).get(name))
            for run, tier, cell in cells if "question_activity" in run for name in activity_names
        ]
        lines += _table(
            "RAG 검색 활동",
            ["칸", "항목", "count"],
            activity_rows,
        )
        lines += [
            "`asked`는 고유한 첫 사용자 문항과 칸의 수이고, `searched`는 검색 완료 증거가 확인된 수다. "
            "`answer_calls`는 논리상 첫 답 요청만 세며 PMI 원시 행은 합친다. retry와 재질문은 이 값에서 빼고 "
            "기존 비용에 남긴다. `unavailable`은 첫 요청에서 길이 근거가 확인된 불가 수다.",
            "",
        ]
    lines += _compact_table(runs)
    for diagnostic, prefix in ((False, ""), (True, "진단 ")):
        group = [cell for cell in cells if ("diagnostic" in cell[0]) == diagnostic]
        if not group:
            continue
        fields = ("n", "scored", "correct", "accuracy", "unavailable")
        lines += _table(
            f"{prefix}과제별 정답률",
            ["칸", "과제", "문항", "채점", "정답", "정답률", "불가"],
            [own(run, tier, name, *(
                cell["scores"] and cell["scores"]["by_type"][name][field] for field in fields))
             for run, tier, cell in group for name in vocab.TASK_TYPES],
        )  # fmt: skip
        fields = ("askback_accuracy", "hold_spurious", "hold_spurious_rate", "hedged_answer_rate")
        lines += _table(
            f"{prefix}되묻기와 보류",
            ["칸", "되묻기 정확도", "hold_spurious", "hold_spurious 비율",
             "보류 문구와 값이 함께 나온 답의 비율"],
            [own(run, tier, *(cell["scores"] and cell["scores"]["askback"][name] for name in fields))
             for run, tier, cell in group],
        )  # fmt: skip
        lines += _table(
            "진단 보조 지표" if diagnostic else "보조: 과제 종류를 합친 값",
            ["칸", "종류별 정답률의 평균"],
            [own(run, tier, cell["scores"] and cell["scores"]["secondary"]["macro_accuracy"])
             for run, tier, cell in group],
        )  # fmt: skip

    notes = [
        f"- {run['run_id']}: {again['tier']} 칸은 모든 문항을 앞 칸에서 옮길 수 있어, 과제 구간이 비지 "
        f"않게 모두 다시 물었다. 그래서 호출이 {_shown(again['extra_calls'])}건 늘었다"
        for run in runs for again in run["reasked_tiers"]
    ]  # fmt: skip
    idle = {"task": ". 그 앞에 쉰 시간도 과제 시간에 들지만 이 값에는 없다"}
    notes += [
        f"- {run['run_id']}: {probe['tier']} 칸의 {SEGMENT_NAMES[probe['segment']]} 구간에서 state의 복사본에 "
        f"문항 {probe['items']}개를 물었다(요청 {probe['requests']}건). 걸린 {_shown(probe['elapsed_ms'])} ms는 "
        f"{probe['tier']} 칸의 {SEGMENT_NAMES[probe['segment']]} 시간에 들어 있다{idle.get(probe['segment'], '')}"
        for run in runs for probe in run["probes"] or ()
    ]  # fmt: skip
    notes += [f"- {run['run_id']}: INVALID. {reason}"
              for run in runs for reason in run["invalid_reasons"]]  # fmt: skip
    notes += [
        f"- {run['run_id']}: forward별 길이가 없는 autograd 행의 context에는 블록의 입력 token 합계를 썼다."
        for run in runs if (run["costs"] or {}).get("legacy_autograd_context")
    ]
    if notes:
        lines += ["## 덧붙임", "", *notes, ""]
    if len({run["rendering"] for run in runs}) > 1:
        lines += ["## 렌더링", "", f"{wording.rendering_sentence(grade)}.", ""]
    return "\n".join(lines)


def build(
    run_dirs: Sequence[Path], *, oracle_dir: Path | None = None, tokenizer: Path | None = None,
    seal_file: Path | None = None, expected_seal: str | None = None,
) -> dict[str, bytes]:
    """파일 이름 → bytes. 문구 검사를 지난 것만 돌려준다."""
    runs = [
        describe_run(run_dir, oracle_dir=oracle_dir, tokenizer=tokenizer,
                     seal_file=seal_file, expected_seal=expected_seal)
        for run_dir in run_dirs
    ]  # fmt: skip
    if len({run["run_id"] for run in runs}) != len(runs):
        raise FormatError("report: two run folders have the same run_id")
    text = render_markdown(runs)
    record = {"schema_version": REPORT_SCHEMA_VERSION, "runs": _filled(runs)}
    compact = [run for run in runs if "compact_activity" in run]
    if compact:
        record["compact_activity"] = _compact_total(compact)
    data = json_bytes(record)
    for written in (text, data.decode()):
        wording.check_text(written, min(run["grade"] for run in runs))
    return {REPORT_JSON: data + b"\n", REPORT_MARKDOWN: text.encode()}


# --- 명령 ---------------------------------------------------------------------------------------


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--run-dir", required=True, type=Path, action="append",
                        help="채점한 run 폴더. 여러 번 준다")  # fmt: skip
    parser.add_argument("--out-dir", required=True, type=Path,
                        help=f"{REPORT_JSON}과 {REPORT_MARKDOWN}을 쓸 폴더(run 폴더와 세계 폴더 밖)")  # fmt: skip
    parser.add_argument("--oracle-dir", type=Path, help="진단 및 누적 요약 run의 세계를 재검증할 때 쓴다")
    score.add_seal_arguments(parser)
    oracle_input.add_tokenizer_argument(parser)


def command(options: argparse.Namespace, environ: Mapping[str, str]) -> int:
    out = places.report_dir(options.out_dir, environ, runs=options.run_dir)
    written = build(
        options.run_dir, oracle_dir=options.oracle_dir, tokenizer=options.tokenizer,
        seal_file=options.seal_file, expected_seal=options.expected_seal,
    )
    out.mkdir(parents=True, exist_ok=True)
    for name, data in written.items():
        (out / name).write_bytes(data)
    print(f"run {len(options.run_dir)}개의 {REPORT_JSON}과 {REPORT_MARKDOWN}을 썼다")
    return scoring.EXIT_SCORED

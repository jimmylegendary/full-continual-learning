"""run 폴더 하나의 기록(docs/18 §13.4). run_id는 run 폴더의 이름이다.

| 파일 | 언제 |
|---|---|
| `manifest.json` | 가장 먼저, 한 번. 세션의 state를 바꾸는 첫 호출과 첫 모델 연산의 앞이다 |
| `events.jsonl` | 덧붙인다. 첫 줄 `start`가 manifest의 sha256을 싣고 끝 줄은 `end`다 |
| `metrics.jsonl` | 장부의 행을 낼 때마다 덧붙인다 |
| `outputs/calls.jsonl` | 모델 연산과 도구 호출마다 원시 출력 한 줄. call 행과 `call_index`로 짝이 맞는다 |
| `outputs/predictions.jsonl` | (문항, 칸)마다 처음 받은 답. 과제 구간을 닫을 때와 run을 닫을 때 통째로 쓴다 |
| `outputs/reasks.jsonl` | 다시 물은 요청의 답. 채점에 쓰지 않는다 |
| `totals.json` | 닫을 때. 메모리에 쌓은 행의 합계(`ledger.report_totals`) |
| `DONE` | 맨 끝. 위 파일의 sha256 목록과 끝 상태 |

`events.jsonl`에 남기는 이벤트: `start`와 `end`(host 상태와 오염 표시), `segment-open`과
`segment-close`(state digest), `asked`(질문 하나를 마친 뒤의 state digest), `state-mutated`,
`budget-exceeded`, `oracle-blocked`.

**자기 점검.** 계약의 완전성 검사는 투입 밖의 state 행, 마지막 call 행, 마지막 구간의 행이
빠진 것을 보지 못한다. 그래서 `DONE`을 쓰기 전에 `metrics.jsonl`을 다시 읽어, 파일을 거치지 않은
메모리의 행과 견준다(`self_check`). 어긋난 것이 하나라도 있으면 `DONE`은 INVALID다.

`ledger.tsv`의 줄은 runtime이 붙이지 않는다. 채점한 쪽이 `append_run_line`을 부른다.
"""

from __future__ import annotations

import contextlib
import os
import sys
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from pathlib import Path

from fcl.contracts import CONTRACT_VERSION, ledger, scoring
from fcl.contracts.adapter import SessionSpec
from fcl.contracts.budget import budget_values
from fcl.contracts.canon import json_bytes, parse_json, sha256_hex
from fcl.contracts.errors import LEDGER_MISMATCH, ContractError, FormatError
from fcl.runtime import manifest as records
from fcl.runtime.config import RunConfig
from fcl.runtime.facts import collect_facts, host_state

METRICS_NAME = "metrics.jsonl"
TOTALS_NAME = "totals.json"
CALLS_NAME = "outputs/calls.jsonl"
REASKS_NAME = "outputs/reasks.jsonl"
# 오염의 기준(KS-10의 제안값): 10초 평균 CPU·메모리 압박 0.1, 가용 메모리 8GB. 압박은 기계가
# 보고한 `some avg10`의 수(백분율) 그대로 견준다. 잰 값이 이벤트에 남으므로 기준이 바뀌면 다시
# 판정할 수 있다.
PRESSURE_LIMIT = 0.1
MEMORY_FLOOR_BYTES = 8 * 10**9
_REASON_LIMIT = 512  # DONE.reason의 길이


def contaminated(host: Mapping) -> bool:
    """시간 값을 믿기 어려운 host 상태인가. 읽지 못한 값(null)은 기준을 넘지 않은 것으로 둔다."""
    pressure, available = host["psi_some_avg10"], host["mem_available_bytes"]
    return any((pressure[name] or 0) > PRESSURE_LIMIT for name in ("cpu", "memory")) or (
        available is not None and available < MEMORY_FLOOR_BYTES
    )


# --- manifest ----------------------------------------------------------------------


def _threads() -> int:
    """연산에 쓰는 스레드 수. torch가 올라와 있으면 torch의 값이다(여기서 import하지 않는다)."""
    torch = sys.modules.get("torch")
    return torch.get_num_threads() if torch else len(os.sched_getaffinity(0))


def _pinned_cores() -> list[int]:
    """코어를 고정했으면 그 번호. 모든 코어를 쓸 수 있으면 비어 있다."""
    allowed = sorted(os.sched_getaffinity(0))
    return [] if len(allowed) == os.cpu_count() else allowed


def build_run_manifest(
    *,
    run_id: str,
    created_at: str,
    spec: SessionSpec,
    config: RunConfig,
    backend,
    code: Mapping,
    lock_sha256: str,
    arm_manifest: Mapping,
    arm_manifest_sha256: str,
) -> dict:
    """session_start의 요청, 실행 설정, 연 backend에서 run manifest를 만든다.

    - 생성은 계약의 backend가 하는 greedy이고 최대 출력 길이와 멈춤 규칙은 arm 설정에서 온다.
    - 종료 token은 모델의 파일(`model.files`)이 정한다. runtime이 더한 것이 없어 목록은 비어 있다.
    - 조각과 질문은 하나씩 넘긴다. 세계의 파일은 runtime이 읽지 않으므로 `inputs`는 비어 있다.
    """
    model, world, seeds = dict(backend.model_record), config.world, spec.seeds
    random_init = backend.weights_origin == "random-init"
    data = {
        "generator_version": None,
        "world_sha256": None,
        "split_id": None,
        "seal_manifest_sha256": None,
        **(world or {"no_world": True}),
        "question_subset_id": None,
        "tiers": [tier.name for tier in config.tiers],
    }
    if config.rendering is not None:
        data["rendering"] = config.rendering
    try:
        return records.build_manifest(
            run_id=run_id,
            created_at=created_at,
            code=code,
            environment=records.environment_record(
                facts=collect_facts(),
                lock_sha256=lock_sha256,
                environ=os.environ,
                argv=(),
                threads=_threads(),
                pinned_cores=_pinned_cores(),
            ),
            model={
                **model,
                # 무작위 초기화의 0 40개는 프로토콜의 표지이고 revision이 아니다
                "revision": None if random_init else model["revision"],
                "dtype": backend.spec.dtype,
                "quantization": None,
                "weights_origin": backend.weights_origin,
            },
            data=data,
            **seeds,
            decode={
                "strategy": "greedy",
                "temperature": 0,
                "top_k": 1,
                "max_new_tokens": arm_manifest["max_new_tokens"],
                "stop_token_ids": [],
                "stop_rule": arm_manifest.get("stop_rule", records.STOP_RULES[0]),
            },
            harness={
                "served_context_w": backend.spec.served_w,
                "batch_composition": None,
                "question_batch": 1,
                "piece_group_size": 1,
            },
            group=spec.group,
            arm=spec.arm,
            budget=dict.fromkeys(("tokens", "steps", "wall_seconds", "flops")),
            inputs={},
            session_budget=spec.budget,
            arm_manifest_sha256=arm_manifest_sha256,
            contract_version=CONTRACT_VERSION,
        )
    except records.ManifestError as error:
        raise FormatError(str(error)) from None


# --- 기록 ----------------------------------------------------------------------------


class RunRecorder:
    """run 폴더 하나에 쓰는 유일한 쪽. `seal` 앞에는 아무것도 쓰지 않는다."""

    def __init__(self, run_dir: Path, *, utc_now: Callable[[], str]):
        self.run_dir = run_dir
        self.faults: list[str] = []  # 쓰지 못한 기록. 있으면 DONE이 INVALID다
        self._utc_now = utc_now
        self._predictions: dict[tuple[str, str], scoring.Prediction] = {}

    def seal(self, manifest: Mapping, *, host: Mapping, **fields) -> None:
        """`manifest.json`을 쓰고 봉인한 다음 첫 이벤트와 빈 파일들을 만든다.

        `host`는 모델을 올리기 전에 잰 상태이고 `fields`는 첫 이벤트에 더 적을 것이다.
        """
        existed = self.run_dir.exists()
        self.run_dir.mkdir(parents=True, exist_ok=True)
        try:
            sha256 = records.write_manifest(self.run_dir, manifest)
        except Exception as error:
            if not existed:
                with contextlib.suppress(OSError):
                    self.run_dir.rmdir()
            if isinstance(error, FileExistsError):
                raise FormatError("the run folder already has a manifest") from None
            raise
        self.event("start", manifest_sha256=sha256, host=host, contaminated=contaminated(host),
                   **fields)  # fmt: skip
        (self.run_dir / CALLS_NAME).parent.mkdir()
        for name in (METRICS_NAME, CALLS_NAME, scoring.PREDICTIONS_FILE, REASKS_NAME):
            (self.run_dir / name).touch(exist_ok=False)

    def event(self, name: str, **fields) -> None:
        records.append_event(self.run_dir, name, self._utc_now(), **fields)

    def _append(self, name: str, record: Mapping) -> None:
        try:
            line = json_bytes(record) + b"\n"
            with open(self.run_dir / name, "ab") as stream:
                stream.write(line)
        except (FormatError, OSError):
            self.faults.append(f"a line of {name} could not be written")
            raise

    def row(self, row: Mapping) -> None:
        """기록기가 검사한 장부의 행 하나."""
        self._append(METRICS_NAME, row)

    def raw(self, record: Mapping) -> None:
        self._append(CALLS_NAME, record)

    def answer(
        self, item_id: str, tier: str, answer: Mapping, *, ask_index: int, state_digest: str
    ) -> None:
        """받은 답 하나. 그 (문항, 칸)의 첫 답이면 예측, 아니면 `reasks.jsonl`의 한 줄이다."""
        if (item_id, tier) in self._predictions:
            line = {
                "item_id": item_id,
                "tier": tier,
                "ask_index": ask_index,
                "state_digest": state_digest,
                "answer": answer,
            }
            self._append(REASKS_NAME, line)
            return
        self._predictions[item_id, tier] = scoring.Prediction.from_record(
            {
                "item_id": item_id,
                "tier": tier,
                "raw_text": answer["raw_text"],
                "retry_texts": answer["retry_texts"],
                "response_kind": answer["response_kind"],
                "logprobs_by_option": answer.get("logprobs_by_option"),
                "ask_back_struct": answer.get("ask_back_struct"),
            }
        )

    def write_predictions(self) -> None:
        path = self.run_dir / scoring.PREDICTIONS_FILE
        try:
            scoring.write_predictions(path, self._predictions.values())
        except OSError:
            self.faults.append(f"{scoring.PREDICTIONS_FILE} could not be written")
            raise

    def finish(
        self, *, rows: Sequence[Mapping], used: Mapping, tiers: Sequence[str],
        reasons: Iterable[str],
    ) -> str:  # fmt: skip
        """자기 점검을 하고, 끝 이벤트를 적고, 목록을 세어 `DONE`을 쓴다. 끝 상태를 돌려준다."""
        with contextlib.suppress(OSError):  # faults에 남는다
            self.write_predictions()
        found = [*reasons, *self.faults]
        found += self_check(self.run_dir, rows=rows, used=used, tiers=tiers)
        if records.hash_outputs(self.run_dir)[1]:
            found.append("the run folder has entries that are not plain files")
        status = "INVALID" if found else "OK"
        reason = "; ".join(found)[:_REASON_LIMIT] or None
        host = host_state()
        self.event(
            "end", status=status, host=host, contaminated=contaminated(host),
            metrics_sha256=records.sha256_file(self.run_dir / METRICS_NAME),
            **({"reason": reason} if reason else {}),
        )  # fmt: skip
        outputs, irregular = records.hash_outputs(self.run_dir)
        records.write_done(
            self.run_dir, run_id=self.run_dir.name, exit_code=0, status=status, reason=reason,
            finished_at=self._utc_now(), outputs=outputs, irregular=irregular,
        )  # fmt: skip
        return status


def self_check(
    run_dir: Path, *, rows: Sequence[Mapping], used: Mapping, tiers: Sequence[str]
) -> list[str]:
    """`metrics.jsonl`을 다시 읽어 넷을 보고 어긋난 까닭의 목록을 돌려준다. `totals.json`을 쓴다.

    `rows`와 `used`는 계량기가 메모리에 쌓은 것이다. (1) 끝난 run의 장부인가 (2) 과제 구간이 있는
    칸이 설정의 칸과 같은가 (3) 파일에서 센 예산 항목이 `used`와 같은가 (4) `rows`의 합계가 파일의
    행과 맞는가. (3)과 (4)는 완전성을 따지지 않고 센다: 그것은 (1)의 일이고, 넷의 까닭이 따로
    남는다.
    """
    found: list[str] = []

    def check(name: str, step: Callable[[], object]) -> None:
        try:
            step()
        except (ContractError, OSError) as error:
            detail = error.message if isinstance(error, ContractError) else type(error).__name__
            found.append(f"{name}: {detail}")

    def compare_tiers() -> None:
        asked = [r["tier"] for r in rows_of_file
                 if r["row_type"] == "segment" and r["segment"] == "task"]  # fmt: skip
        if list(dict.fromkeys(asked)) != list(tiers):
            raise FormatError(f"asked in {asked}, configured {list(tiers)}")

    def compare_budget() -> None:
        counted = budget_values(rows_of_file, complete=False)
        if different := [name for name in counted if counted[name] != used[name]]:
            raise FormatError(f"the file and the meter differ in {different}")

    def write_totals() -> None:
        totals = ledger.report_totals(rows, complete=False)
        (run_dir / TOTALS_NAME).write_bytes(json_bytes(totals) + b"\n")
        ledger.check_report(rows_of_file, totals, complete=False)

    try:
        rows_of_file = ledger.parse_metrics((run_dir / METRICS_NAME).read_bytes())
    except (ContractError, OSError):
        rows_of_file = []
        found.append("metrics.jsonl cannot be read")
    check("metrics", lambda: ledger.check_metrics(rows_of_file, complete=True))
    check("tiers", compare_tiers)
    check("budget", compare_budget)
    check("totals", write_totals)
    return found


# --- ledger.tsv ------------------------------------------------------------------------


def append_run_line(
    ledger_path: str | os.PathLike,
    run_dir: str | os.PathLike,
    *,
    phase: str,
    layer: str = "S",
    result_file: str | os.PathLike | None = None,
    carried: Mapping[str, Collection[str]] | None = None,
) -> dict:
    """닫힌 run 하나의 줄을 만들어 `ledger.tsv`에 붙이고 그 줄(사슬의 hash 제외)을 돌려준다.

    `result_file`은 채점 결과이고 없으면 점수는 「채점 전」이다. `carried`는 계약의
    `build_ledger_row`와 같다. 상태는 `DONE`의 것이고, 결과에 INVALID 사유가 있으면 INVALID다.
    `DONE`의 목록과 파일이 다르거나 세계 없는 세션이면 붙이지 않는다.
    """
    run_dir = Path(run_dir)
    done, manifest = records.read_done(run_dir), records.read_manifest(run_dir)
    compared = records.verify_outputs(run_dir, done)
    if compared["missing"] or compared["mismatched"]:
        raise ContractError(LEDGER_MISMATCH, "the run folder differs from the list of its DONE")
    data, model, execution = manifest["data"], manifest["model"], manifest["execution"]
    if data["world_sha256"] is None:
        raise FormatError("a session without a world has no line in the ledger")
    result, result_sha256 = None, None
    if result_file is not None:
        body = Path(result_file).read_bytes()
        result, result_sha256 = parse_json(body), sha256_hex(body)
        scoring.check_result(result)
    metrics = (run_dir / METRICS_NAME).read_bytes()
    try:
        rows = ledger.parse_metrics(metrics)
    except FormatError:  # 장부가 깨진 run도 줄은 남긴다. OK인 run이면 아래에서 거부된다
        rows = []
    revision = model["revision"]
    row = ledger.build_ledger_row(
        run_id=manifest["run_id"],
        phase=phase,
        layer=layer,
        group=execution["group"],
        base=f"local:{model['id']}" + (f"@{revision}" if revision else ""),
        arm=execution["arm"],
        world_hash=data["world_sha256"],
        rendering=data["rendering"],
        status="INVALID" if result and result["invalid_reasons"] else done["status"],
        manifest_sha256=records.sha256_file(run_dir / records.MANIFEST_NAME),
        metrics_sha256=sha256_hex(metrics),
        result_sha256=result_sha256,
        metrics=rows,
        result=result,
        carried=carried,
    )
    ledger.append_ledger_file(ledger_path, row)
    return row

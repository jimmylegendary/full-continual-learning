"""run 폴더 하나의 기록(docs/18 §13.4). run_id는 run 폴더의 이름이다.

| 파일 | 언제 |
|---|---|
| `manifest.json` | 가장 먼저, 한 번. 세션의 state를 바꾸는 첫 호출과 첫 모델 연산의 앞이다 |
| `events.jsonl` | 덧붙인다. 첫 줄 `start`가 manifest의 sha256을 싣고 끝 줄은 `end`(중단이면 `suspend`)다 |
| `metrics.jsonl` | 장부의 행을 낼 때마다 덧붙인다 |
| `outputs/calls.jsonl` | 모델 연산과 도구 호출마다 원시 출력 한 줄. call 행과 `call_index`로 짝이 맞는다 |
| `outputs/predictions.jsonl` | (문항, 칸)마다 처음 받은 답. 과제 요청에 응답하기 전에 답마다 한 줄을 덧붙이고, 과제 구간을 닫을 때와 run을 닫을 때 통째로 다시 쓴다 |
| `outputs/reasks.jsonl` | 다시 물은 요청의 답. 채점에 쓰지 않는다 |
| `model_records.jsonl` | 군이 준 객체를 차례로 덧붙인다. 첫 줄을 받으면 만든다 |
| `totals.json` | 닫을 때. 메모리에 쌓은 행의 합계(`ledger.report_totals`) |
| `DONE` | 맨 끝. 위 파일의 sha256 목록과 끝 상태 |

`events.jsonl`에 남기는 이벤트: `start`, `end`, `resume`, `suspend`(host 상태와 오염 표시,
그때 잰 기반 가중치의 sha256), `segment-open`과 `segment-close`(state digest),
`asked`(군에 물은 질문 하나. 그 뒤의 state digest를 싣고, 재지 못했으면 싣지 않는다),
`ask-failed`(답이 예측이 되지 못한 질문과 오류 코드. `asked` 바로 뒤다. 상한을 넘긴 질문, runtime이 잰
digest로 세션이 끝난 질문(STATE_MUTATED), state를 확인하지 못한 질문에는 없다. 군의 `ask`가 스스로 올린
STATE_MUTATED는 세션을 끝내지 않으므로 다른 실패처럼 실린다), `probed`(state의 복사본에 묻기 하나: 구간, 답한 문항의
수, 걸린 시간, 그 뒤의 state digest. 실패한 것도 남는다), `slept`(Sleep 뒤의 state),
`stored`(이동과 그 뒤의 state), `state-mutated`,
`budget-exceeded`, `oracle-blocked`, `save`와 `restore`(저장본의 이름과 bundle의 sha256),
`rebuild`(철회와 교체 뒤의 재구성: 다시 넣은 조각 수와 state 크기).

**자기 점검.** 계약의 완전성 검사는 투입 밖의 state 행, 마지막 call 행, 마지막 구간의 행이
빠진 것을 보지 못하고, 합계는 행 둘의 자리나 문항이 바뀐 것을 보지 못한다. 그래서 `DONE`을 쓰기
전에 `metrics.jsonl`을 다시 읽어, 파일을 거치지 않은 메모리의 행과 하나씩 견주고
`outputs/calls.jsonl`의 줄이 call 행과 짝이 맞는지 본다(`self_check`). 어긋난 것이 하나라도 있으면
`DONE`은 INVALID다. 예산을 넘긴 것만으로는 INVALID가 아니다: 그 판정은 채점이 장부에서 한다.
실패한 질문(`ask-failed`)도 그렇다: 빠진 답은 채점이 문항과 견주어 본다.

**닫을 때 다시 보는 파일.** 세션이 닫는 일을 시작하기 앞에 `manifest.json`이 봉인한 것과 같은지,
이벤트와 장부와 `outputs/`의 세 파일이 일반 파일로 있는지 본다(`changed_files`). 닫으면서 이벤트를
덧붙이고 예측을 통째로 다시 쓰므로 뒤에 보면 없어진 파일이 새로 생겨 있다. link와 폴더는 없는 것과
같다. 어긋난 run은 중단하지 않고 `DONE`이 INVALID다.

덧붙이는 파일(`events.jsonl`, `metrics.jsonl`, `outputs/calls.jsonl`, `outputs/reasks.jsonl`,
그리고 줄을 받은 `model_records.jsonl`)은
내용까지 본다. 줄을 쓸 때마다 파일별 sha256을 이어 두고, 그때 파일을 한 번 읽어 견준다. 자기 점검이
보지 않는 것(값이 같고 글이 다른 줄, 번호와 종류와 id만 같은 남의 줄, 빠진 줄바꿈)과, 도중에 없어졌다가
다음 쓰기가 다시 만든 파일이 여기서 드러난다. 쓰지 못한 줄은 들지 않는다. 이은 run은 이을 때 읽은
내용(`events.jsonl`은 중단 줄까지)에서 이어 간다. `outputs/predictions.jsonl`은 닫을 때 통째로 다시
쓰므로 내용을 보지 않는다. 답을 덧붙일 때 이 파일이 없으면 새로 만들지 않고 쓰지 못한 줄로 친다: 없어진
것이 닫을 때까지 남는다. 군의 줄을 받은 적이 없으면 `model_records.jsonl`이 없어야 한다.

**쓰지 못한 줄.** 이벤트, 장부, `outputs/`의 줄을 쓰지 못하면 `faults`에 남고 예외가 올라간다. 그런
run은 중단하지 않고 `DONE`이 INVALID다. 끝 이벤트나 중단 이벤트 자체를 쓰지 못하면 `DONE`도 없다.

**`DONE`의 이유.** 찾은 것을 `; `로 이은 글이고, 어긋난 것의 전부가 아닐 수 있다: 까닭이 이미 있는 run은
중단할 때의 source ledger와 저장본을 다시 읽지 않고(`session`), 글은 `_REASON_LIMIT`에서 잘린다.

**봉인하지 못하는 폴더.** 봉인할 때 run 폴더에 `manifest.json`, `events.jsonl`이나 선택 기록 파일이 이미 있으면(군이
여는 중에 만들었다. 비어 있어도 같다) 봉인하지 않는다: BAD_REQUEST이고 run 폴더에 아무것도 남기지 않는다.
이벤트는 덧붙이는 것이라, 그대로 가면 남의 파일에 줄이 붙고 그 시작이 실패해도 되돌리지 못한다.
`metrics.jsonl`이나 `outputs`가 이미 있으면 봉인한 뒤에 만들지 못해 실패하고, 있던 것은 그대로다. 기록
파일의 이름이 아닌 것은 시작을 막지 않는다.

**봉인한 뒤에 실패한 시작.** session_start가 응답을 돌려주기 전에 실패하면 `seal`이 만든 것을 지운다
(`withdraw`): 봉인한 manifest, 이벤트, 장부, `outputs/`, 그리고 없던 run 폴더. 봉인하기 앞부터 있던 항목은
그대로 두고, 지우지 못한 것은 남는다. 이은 run은 이 프로세스가 봉인하지 않았으므로 지울 것이 없다.

**중단과 이어하기.** 중단은 `DONE`을 쓰지 않는다. 끝나지 않은 장부에 맞춘 자기 점검을 지나면
`suspend` 이벤트가 마지막 줄이 되고, 거기에 봉인한 manifest, `metrics.jsonl`, `outputs/`의 세 파일,
그 줄 앞까지의 `events.jsonl`, source ledger, 이어받을 저장본의 sha256이 실린다. 선택 기록 파일은
있을 때에만 hash가 실리고, hash가 없으면 파일도 없어야 한다. 그 점검이 어긋난 것을
찾으면 중단하지 않고, 닫는 쪽의 점검이 그것을 다시 찾지 못해도 `DONE`의 이유에 남는다. `read_suspension`이
그 값과 지금의 파일을 견준 run만 잇는다. 이을 때 쓰는 값이 하나라도 없는 이벤트로는 잇지 않는다. 중단 줄이
줄바꿈으로 끝나지 않는 파일로도 잇지 않는다: 이으면 다음 이벤트가 그 줄에 붙는다. 이은 프로세스의 기록은
`release`까지 메모리에 머문다: 저장본을 복원하지 못하고 끝난 프로세스는 run 폴더에 아무것도 남기지 않고, 그
run은 다시 이을 수 있다. 군이 세션을 열 때마다 첫 줄을 내면 이은 파일에는 여는 줄이 두 번 있을 수 있다.

**한계:** `events_sha256`은 중단 줄 앞까지의 것이라 그 줄 자신은 덮지 못한다. 이을 때 쓰는 값 하나를 고친 줄은
그 값이 말하는 것(파일, 저장본, 가중치)과 달라 거부되지만, 여러 값을 서로 맞춰 고친 줄(다른 저장본의 이름과 그
hash), 이을 때 쓰지 않는 값(시각, host 상태)을 고친 줄, 값이 같고 글이 다른 줄(빈칸)은 견줄 것이 없어 잡지
못한다.

**run 폴더의 잠금.** 세션은 run 폴더 자체에 연 descriptor의 flock을 쥔다(`RunLock`). 새 run은 `seal`이
폴더를 만든 바로 뒤, 있는 항목을 보고 manifest를 쓰기 앞에 쥐고, 이은 run은 세션이 중단 이벤트를 읽기 앞에
쥔다. 세션이 끝날 때 상태 폴더의 잠금보다 먼저 놓고, 프로세스가 죽으면 커널이 푼다. 파일을 만들지 않고
기다리지 않는다. 상태 폴더의 잠금은 그 폴더를 아는 쪽만 볼 수 있지만 이것은 run 폴더만 알면 볼 수 있다: 쥘 수
없으면 그 run은 돌고 있다. 끝난 run의 줄을 붙이는 쪽은 `DONE`을 보므로 이 잠금을 보지 않는다.
**한계:** 같은 host의 프로세스 사이에서만 뜻이 있다. 여러 host가 함께 쓰는 폴더에서는 다른 host의 세션이
보이지 않을 수 있다. 그 폴더에 flock을 할 수 없는 파일 체계에서는 세션을 열지 못한다.

**`ledger.tsv`의 줄.** runtime이 붙이지 않는다. 채점한 쪽이 `append_run_line`을 부른다. 줄은 그 run 자신의
것이어야 하므로 폴더의 이름, `DONE`, manifest의 run_id가 같은지와, manifest가 첫 이벤트 `start`에 적힌 봉인한
것인지를 먼저 본다. run 폴더 자체가 link이거나 폴더가 아니면 어느 줄도 붙이지 않고, 그 뒤로는 푼 자리만
연다. FAILED 줄은 도는 run에 붙이지 않는다: 그 run의 잠금을 쥐고 나서 살펴보고, 붙일 때까지 쥔다. INVALID인
run도 줄을 남기지만, 봉인한 manifest를 잃은 run(다른 run의 것으로 바뀌었거나 없어졌다)과 봉인을 확인할 수
없는 run은 줄을 만들 수 없다. 그 실패를 말하는 것은 부른 쪽이 받는 오류와 그 run의 `DONE`이다.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import operator
import os
import re
import stat
import sys
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from fcl.contracts import CONTRACT_VERSION, ledger, scoring
from fcl.contracts.adapter import SessionSpec
from fcl.contracts.budget import budget_values
from fcl.contracts.canon import json_bytes, parse_json, sha256_file, sha256_hex
from fcl.contracts.diagnostic import DIAGNOSTIC_NAME, DiagnosticInput
from fcl.contracts.errors import (
    LEDGER_MISMATCH,
    REVISION_MISMATCH,
    STATE_LOCKED,
    ContractError,
    FormatError,
)
from fcl.runtime import manifest as records
from fcl.runtime.config import RunConfig, flag_arguments
from fcl.runtime.facts import collect_facts, host_state
from fcl.runtime.paths import real_path

METRICS_NAME = "metrics.jsonl"
TOTALS_NAME = "totals.json"
CALLS_NAME = "outputs/calls.jsonl"
REASKS_NAME = "outputs/reasks.jsonl"
MODEL_RECORDS_NAME = "model_records.jsonl"
DERIVED_NAME = "outputs/derived.jsonl"
COMPACT_RECORD = "compact"
COMPACT_CHECKPOINT = "compact-checkpoint"
PUBLICATION_PATTERN = r"[0-9a-f]{32}"
_TRACEBACK = re.compile(r"""(?im)\btraceback\b|^[ \t]*File\s+["']""")
_PATH_TEXT = re.compile(
    r"""(?P<quote>["'])(?:/|~/|[A-Za-z]:[\\/]|\\\\)[^\r\n]*?(?P=quote)"""
    r"""|(?<!\w)(?:/|~/|[A-Za-z]:[\\/]|\\\\)[^\s"'<>|,;\])}]*"""
)
# 중단 이벤트의 field → 그것이 hash인 파일
_SUSPENDED_FILES = {
    "metrics_sha256": METRICS_NAME,
    "predictions_sha256": scoring.PREDICTIONS_FILE,
    "calls_sha256": CALLS_NAME,
    "reasks_sha256": REASKS_NAME,
}
# 줄을 받은 때에만 만드는 덧붙임 파일. 중단 이벤트에도 선택 field다.
_OPTIONAL_APPENDED_FILES = {
    "model_records_sha256": MODEL_RECORDS_NAME,
    "derived_sha256": DERIVED_NAME,
}
_OPTIONAL_FILES = {**_OPTIONAL_APPENDED_FILES, "diagnostic_input_sha256": DIAGNOSTIC_NAME}
# 이은 쪽이 중단 이벤트에서 읽는 값. 하나라도 없으면 무엇을 이을지 모른다
_SUSPENDED_VALUES = (
    "tier", "snapshot", "bundle_sha256", "state_digest", "source_ledger_sha256", "manifest_sha256",
    "weights_sha256", "events_sha256", *_SUSPENDED_FILES,
)  # fmt: skip
# 줄을 덧붙이기만 하는 파일
_APPENDED_FILES = (records.EVENTS_NAME, METRICS_NAME, CALLS_NAME, REASKS_NAME)
# 봉인하면서 만드는 빈 파일과, 시작이 run 폴더에 만드는 것 전부(지우는 차례다)
_EMPTY_FILES = (METRICS_NAME, CALLS_NAME, scoring.PREDICTIONS_FILE, REASKS_NAME)
_OUTPUTS_DIR = "outputs"
_STARTED_ENTRIES = (*_EMPTY_FILES, _OUTPUTS_DIR, records.EVENTS_NAME, records.MANIFEST_NAME)
# 오염의 기준(KS-10의 제안값): 10초 평균 CPU·메모리 압박 0.1, 가용 메모리 8GB. 압박은 기계가
# 보고한 `some avg10`의 수(백분율) 그대로 견준다. 잰 값이 이벤트에 남으므로 기준이 바뀌면 다시
# 판정할 수 있다.
PRESSURE_LIMIT = 0.1
MEMORY_FLOOR_BYTES = 8 * 10**9
_REASON_LIMIT = 512  # DONE.reason의 길이
_IRREGULAR = "the run folder has entries that are not plain files"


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
    checkpoint_sha256: str | None = None,
) -> dict:
    """session_start의 요청, 실행 설정, 연 backend에서 run manifest를 만든다.

    - 생성은 계약의 backend가 하는 greedy이고 최대 출력 길이와 멈춤 규칙은 arm 설정에서 온다.
    - 종료 token은 backend가 생성을 멈추는 것 그대로다(모델의 파일이 정한다).
    - 장치는 session_start 요청의 것이고, 읽기 방식은 실행 설정에 있을 때만 적는다.
    - 조각과 질문은 하나씩 넘긴다. 세계의 파일은 runtime이 읽지 않으므로 `inputs`는 비어 있다.
    - checkpoint는 그 bytes의 hash와 거기서 만든 id로만 적는다. 경로와 파일 이름은 적지 않는다.
    - `environment.flags`는 실행 설정이 받은 것이고, 허용 목록의 검사를 여기서 한 번 더 거친다.
    """
    model, world, seeds = dict(backend.model_record), config.world, spec.seeds
    checkpoint = checkpoint_sha256 and {
        "id": f"sha256-{checkpoint_sha256[:16]}", "sha256": checkpoint_sha256,
    }  # fmt: skip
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
                argv=flag_arguments(config.flags),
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
                "stop_token_ids": list(backend.stop_token_ids),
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
            readout_mode=config.readout_mode,
            device=spec.device,
            checkpoint=checkpoint,
            diagnostic_input=None if spec.diagnostic_input is None else spec.diagnostic_input.seal,
        )
    except records.ManifestError as error:
        raise FormatError(str(error)) from None


def check_same_run(sealed: Mapping, now: Mapping) -> None:
    """이을 run의 봉인한 manifest와, 지금의 요청·설정·모델·코드로 만든 것이 같은가.

    `environment`(기계, 스레드 수, 환경 변수)는 견주지 않는다: 다른 기계에서 이을 수 있고 시간
    값은 구간마다 `clock_id`로 갈린다. 모델이나 checkpoint가 다르면 REVISION_MISMATCH, 나머지는
    BAD_REQUEST다.
    """

    def flat(manifest: Mapping) -> dict:
        found = {}
        for section, body in manifest.items():
            inside = body.items() if isinstance(body, Mapping) else [("", body)]
            found |= {f"{section}.{name}".rstrip("."): value for name, value in inside}
        return found

    old, new = flat(sealed), flat(now)
    different = sorted(
        name
        for name in {*old, *new}
        if old.get(name) != new.get(name) and not name.startswith("environment.")
    )
    if not different:
        return
    message = f"the suspended run has another {', '.join(different)}"
    learned = {name for name in different if name.startswith("model.")} - {"model.dtype"}
    if learned or "execution.checkpoint" in different:
        raise ContractError(REVISION_MISMATCH, message)
    raise FormatError(message)


# --- 이어하기 -------------------------------------------------------------------------


@dataclass(frozen=True)
class Suspension:
    """중단된 run 폴더에서 읽은 것."""

    event: Mapping  # 마지막 이벤트
    manifest: Mapping
    rows: list[dict]  # `metrics.jsonl`의 행
    asks: Counter  # (문항, 칸)마다 물은 횟수
    predictions: list[scoring.Prediction]
    written: Mapping[str, hashlib._Hash]  # 파일마다 읽은 내용 전부의 sha256. 이은 쪽이 이어 간다
    saved: Mapping[str, str]  # 저장본의 이름마다 이 run이 마지막에 저장한 것의 bundle sha256
    made: tuple[Mapping, ...] = ()


def read_suspension(run_dir: Path) -> Suspension:
    """중단된 run을 읽는다. 아무것도 쓰지 않는다.

    `DONE`이 있거나 마지막 이벤트가 `suspend`가 아니면 이미 쓴 폴더다(BAD_REQUEST). `DONE`이 있는지 알 수
    없어도 있는 것으로 보고 거부한다: 끝난 run에 이어 쓰면 되돌리지 못한다. 그 이벤트에 이을 때
    쓰는 값(`_SUSPENDED_VALUES`)이 하나라도 없거나 null이면 LEDGER_MISMATCH다. 부른 쪽은 돌려준 이벤트의 그
    값이 있는 것으로 본다. 이벤트가 hash를 실은 파일이 중단할 때의 것과 다르거나 없어도 LEDGER_MISMATCH다.
    `events.jsonl`은 그 이벤트 앞까지의 bytes와, 그 이벤트의 줄이 줄바꿈으로 끝나는지를 본다: 끝의 줄바꿈이
    없는 것은 잡고, 그 줄의 값이 바뀐 것은 여기에 견줄 값이 없다. 저장본, 원천 장부, 가중치의 값은 부른 쪽이
    견준다.
    """
    used = FormatError("the run folder is already used, and not by a run suspended last")
    if records.may_exist(run_dir / records.DONE_NAME):
        raise used
    try:
        lines = (run_dir / records.EVENTS_NAME).read_bytes().splitlines(keepends=True)
    except OSError:
        raise used from None
    last = parse_json(lines[-1]) if lines else None
    if not isinstance(last, Mapping) or last.get("event") != "suspend":
        raise used
    if absent := [name for name in _SUSPENDED_VALUES if last.get(name) is None]:
        raise ContractError(LEDGER_MISMATCH, f"the suspend event has no {', '.join(absent)}")

    def changed(name: str) -> ContractError:
        return ContractError(LEDGER_MISMATCH, f"{name} is not the one that was suspended")

    try:
        manifest = records.read_manifest(run_dir, last["manifest_sha256"])
    except (OSError, records.ManifestError):
        raise changed(records.MANIFEST_NAME) from None
    read = hashlib.sha256(b"".join(lines[:-1]))
    if read.hexdigest() != last["events_sha256"] or not lines[-1].endswith(b"\n"):
        raise changed(records.EVENTS_NAME)
    read.update(lines[-1])
    bodies, written = {}, {records.EVENTS_NAME: read}
    sealed_input = manifest["execution"].get("diagnostic_input")
    if last.get("diagnostic_input_sha256") != (sealed_input or {}).get("sha256"):
        raise changed(DIAGNOSTIC_NAME)
    for field, name in (_SUSPENDED_FILES | _OPTIONAL_FILES).items():
        path = run_dir / name
        try:
            if field in _OPTIONAL_FILES:
                if field not in last:
                    if records.may_exist(path):
                        raise changed(name)
                    continue
                if not stat.S_ISREG(path.lstat().st_mode):
                    raise changed(name)
            bodies[name] = path.read_bytes()
        except OSError:
            raise changed(name) from None
        written[name] = hashlib.sha256(bodies[name])
        if written[name].hexdigest() != last[field]:
            raise changed(name)
    events = [parse_json(line) for line in lines]
    try:
        derived = [parse_json(line) for line in bodies.get(DERIVED_NAME, b"").splitlines()]
        if any(not isinstance(row, Mapping) for row in derived):
            raise FormatError("a derived record must be an object")
        made = tuple(row for row in derived if row.get("kind") == "made")
        publications = set()
        for index, row in enumerate(made, 1):
            roots = row.get("root_ids")
            if (
                type(row.get("index")) is not int or row["index"] != index
                or not isinstance(row.get("text_sha256"), str) or not isinstance(roots, list)
                or any(not isinstance(root, str) for root in roots)
            ):
                raise FormatError("invalid made text reference in the suspended run")
            if "publication" in row:
                publication = row["publication"]
                if (
                    not isinstance(publication, str) or not re.fullmatch(PUBLICATION_PATTERN, publication)
                    or publication in publications
                ):
                    raise FormatError("invalid summary publication in the suspended run")
                publications.add(publication)
    except FormatError:
        raise changed(DERIVED_NAME) from None
    return Suspension(
        event=last,
        manifest=manifest,
        rows=ledger.parse_metrics(bodies[METRICS_NAME]),
        asks=Counter((e["item_id"], e["tier"]) for e in events if e["event"] == "asked"),
        predictions=scoring.read_predictions(run_dir / scoring.PREDICTIONS_FILE),
        written=written,
        saved={
            e["snapshot"]: e["bundle_sha256"] for e in events if e["event"] in ("save", "suspend")
        },
        made=made,
    )


# --- 잠금 ----------------------------------------------------------------------------


class RunLock:
    """run 폴더의 잠금. 폴더 자체에 읽기로만 연 descriptor의 flock이고 자식 프로세스에 넘어가지 않는다."""

    def __init__(self, run_dir: str | os.PathLike):
        self._run_dir = run_dir
        self._fd: int | None = None

    def take(self) -> bool:
        """쥐었는가. 다른 쪽이 쥐고 있으면 기다리지 않고 거짓이다. 폴더를 열지 못하면 OSError다."""
        fd = os.open(self._run_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            # 여는 사이에 놓은 쪽이 폴더를 지웠으면 쥔 것은 그 이름의 폴더가 아니다
            if os.path.samestat(os.fstat(fd), os.stat(self._run_dir)):
                self._fd, fd = fd, None
        except (BlockingIOError, FileNotFoundError):
            pass
        finally:
            if fd is not None:
                os.close(fd)
        return self._fd is not None

    def release(self) -> None:
        """쥐지 않았으면 아무것도 하지 않는다."""
        if self._fd is not None:
            fd, self._fd = self._fd, None
            os.close(fd)


def is_running(run_dir: str | os.PathLike) -> bool:
    """그 run 폴더의 잠금을 다른 쪽이 쥐고 있는가. 폴더가 없으면 아니다."""
    lock = RunLock(run_dir)
    try:
        return not lock.take()
    except (FileNotFoundError, NotADirectoryError):
        return False
    finally:
        lock.release()


# --- 기록 ----------------------------------------------------------------------------


def _check_record_keys(record: Mapping) -> None:
    """공유되거나 순환하는 컨테이너는 한 번만 방문해 JSON 객체의 키를 검사한다."""
    pending: list[object] = [record]
    seen: dict[int, object] = {}
    while pending:
        value = pending.pop()
        if not isinstance(value, (Mapping, list, tuple)) or id(value) in seen:
            continue
        seen[id(value)] = value  # 방문한 객체를 보관해 id가 재사용되지 않게 한다.
        if isinstance(value, Mapping):
            if any(not isinstance(key, str) for key in value):
                raise FormatError("record keys must be strings")
            pending.extend(value.values())
        else:
            pending.extend(value)


def public_error_reason(message: str) -> str:
    """Keep one short diagnostic line that the event log can publish."""
    fallback = "the group reported a failure"
    if not isinstance(message, str):
        return fallback
    text = _TRACEBACK.split(message, maxsplit=1)[0]
    text = _PATH_TEXT.sub("[path]", text)
    reason = " ".join(text.split())[:240]
    try:
        reason.encode("utf-8")
        records._check_values({"reason": reason})
    except (UnicodeError, records.ManifestError):
        return fallback
    return reason or fallback


class RunRecorder:
    """run 폴더 하나에 쓰는 유일한 쪽. `seal` 앞에는 아무것도 쓰지 않는다.

    `resumed`를 주면 그 run을 잇는다. 그때는 `release`를 부를 때까지 쓸 것을 모아만 둔다. `lock`은 이 run
    폴더의 잠금이다. 새 run이면 `seal`이 쥐고, 놓는 것은 준 쪽이다. 이은 run이면 이미 쥔 것이다.
    """

    def __init__(
        self,
        run_dir: Path,
        *,
        lock: RunLock,
        utc_now: Callable[[], str],
        resumed: Suspension | None = None,
    ):
        self.run_dir = run_dir
        self._lock = lock
        self.faults: list[str] = []  # 쓰지 못한 기록. 있으면 DONE이 INVALID다
        self._unsuspended: list[str] = []  # 중단 앞의 점검이 찾은 까닭. `finish`가 이유에 더한다
        self._started: list[str] = []  # 이 시작이 run 폴더에 만드는 것. 봉인한 다음에만 있다
        self._new_folder = False  # run 폴더 자체도 이 시작이 만들었다
        self.manifest_sha256 = resumed and resumed.event["manifest_sha256"]
        self._utc_now = utc_now
        self._predictions: dict[tuple[str, str], scoring.Prediction] = {
            (item.item_id, item.tier): item for item in (resumed.predictions if resumed else ())
        }
        self._held: list[Callable[[], object]] | None = [] if resumed else None
        self._generations: dict[int, Mapping] | None = None
        # 덧붙이는 파일마다 이 run이 쓴 줄 전부의 sha256
        self._written = {
            name: resumed.written[name].copy() if resumed else hashlib.sha256()
            for name in _APPENDED_FILES
        }
        if resumed:
            self._written.update(
                (name, resumed.written[name].copy())
                for name in _OPTIONAL_FILES.values() if name in resumed.written
            )

    def seal(self, manifest: Mapping, *, host: Mapping, **fields) -> None:
        """폴더를 잠그고, `manifest.json`을 쓰고 봉인한 다음 첫 이벤트와 빈 파일들을 만든다.

        `host`는 모델을 올리기 전에 잰 상태이고 `fields`는 첫 이벤트에 더 적을 것이다. 이미
        `manifest.json`이나 `events.jsonl`이 있는 폴더면 BAD_REQUEST이고 아무것도 남기지 않는다. 다른 쪽이
        잠근 폴더면 STATE_LOCKED다. 봉인하지 못했으면 잠금도 놓는다.
        """
        try:
            self.run_dir.mkdir(parents=True)
        except FileExistsError:
            if not self.run_dir.is_dir():
                raise
            created = False
        else:
            created = True
        locked = False
        try:
            locked = self._lock.take()
            if not locked:
                raise ContractError(STATE_LOCKED, "another session has this run folder open")
            there = set(os.listdir(self.run_dir))  # 봉인하기 앞부터 있던 항목
            if records.EVENTS_NAME in there:  # 덧붙이면 남의 파일이 바뀐다
                raise FormatError("the run folder already has an events file")
            for name in _OPTIONAL_FILES.values():
                if records.may_exist(self.run_dir / name):
                    raise FormatError(f"the run folder already has {name}")
            self.manifest_sha256 = records.write_manifest(self.run_dir, manifest)
        except Exception as error:
            if locked and created:
                with contextlib.suppress(OSError):
                    self.run_dir.rmdir()
            if locked:
                with contextlib.suppress(OSError):
                    self._lock.release()
            if isinstance(error, FileExistsError):
                raise FormatError("the run folder already has a manifest") from None
            raise
        self._new_folder = created
        self._started = [n for n in _STARTED_ENTRIES if Path(n).parts[0] not in there]
        self.event("start", manifest_sha256=self.manifest_sha256, host=host,
                   contaminated=contaminated(host), **fields)  # fmt: skip
        (self.run_dir / _OUTPUTS_DIR).mkdir()
        for name in _EMPTY_FILES:
            (self.run_dir / name).touch(exist_ok=False)

    def seal_diagnostic(self, diagnostic: DiagnosticInput) -> None:
        path = self.run_dir / DIAGNOSTIC_NAME
        with path.open("xb") as stream:
            self._started.insert(0, DIAGNOSTIC_NAME)
            stream.write(diagnostic.data)
        self._written[DIAGNOSTIC_NAME] = hashlib.sha256(diagnostic.data)

    def withdraw(self) -> None:
        """시작이 실패했다. `seal`부터 run 폴더에 만든 것을 지우고, 없던 폴더였으면 폴더도 지운다.

        봉인하지 않았으면(그 앞에서 실패했거나 이은 run이다) 아무것도 하지 않는다. 지우지 못한 것은 남는다.
        """
        for name in self._started:
            path = self.run_dir / name
            with contextlib.suppress(OSError):
                if name == _OUTPUTS_DIR:
                    path.rmdir()
                else:
                    path.unlink()
        if self._new_folder:
            with contextlib.suppress(OSError):
                self.run_dir.rmdir()

    def release(self) -> None:
        """이은 run에 모아 둔 것을 차례로 쓴다. 이 뒤로는 바로 쓴다."""
        held, self._held = self._held or [], None
        for step in held:
            step()

    def _do(self, step: Callable[[], object]) -> None:
        if self._held is None:
            step()
        else:
            self._held.append(step)

    def event(self, name: str, **fields) -> None:
        at = self._utc_now()

        def write() -> None:
            try:
                line = json_bytes({"event": name, "at": at, **fields}) + b"\n"
                records.append_event(self.run_dir, name, at, **fields)
            except Exception:
                self.faults.append(f"a line of {records.EVENTS_NAME} could not be written")
                raise
            self._written[records.EVENTS_NAME].update(line)

        self._do(write)

    def _line(self, name: str, record: Mapping) -> bytes:
        try:
            return json_bytes(record) + b"\n"
        except FormatError:
            self.faults.append(f"a line of {name} could not be written")
            raise

    def _write_line(self, name: str, line: bytes) -> None:
        new_file = name not in self._written
        try:
            with open(self.run_dir / name, "xb" if new_file else "ab") as stream:
                if new_file and self._started:
                    self._started.insert(0, name)
                stream.write(line)
        except OSError:
            self.faults.append(f"a line of {name} could not be written")
            raise
        if new_file:
            self._written[name] = hashlib.sha256()
        self._written[name].update(line)

    def _append(self, name: str, record: Mapping) -> None:
        def write() -> None:
            self._write_line(name, self._line(name, record))

        self._do(write)

    def append_optional(self, name: str, record: Mapping) -> None:
        """선택 파일에 붙일 객체. 이어받기에서도 먼저 검사하고 쓸 bytes를 쥐고 있는다."""
        if name not in _OPTIONAL_APPENDED_FILES.values():
            raise ValueError("not an optional append-only file")
        if not isinstance(record, Mapping):
            raise FormatError("a record must be an object")
        obj = dict(record)
        _check_record_keys(obj)
        line = self._line(name, obj)
        self._do(lambda: self._write_line(name, line))

    def model_records_pos(self) -> int:
        try:
            info = (self.run_dir / MODEL_RECORDS_NAME).lstat()
        except FileNotFoundError:
            return 0
        if not stat.S_ISREG(info.st_mode):
            raise ContractError(LEDGER_MISMATCH, "model records are not a regular file")
        return info.st_size

    def row(self, row: Mapping) -> None:
        """기록기가 검사한 장부의 행 하나."""
        self._append(METRICS_NAME, row)

    def raw(self, record: Mapping) -> None:
        self._append(CALLS_NAME, record)
        if self._generations is not None and record.get("call_kind") == "generate":
            self._generations[record["call_index"]] = record

    @contextlib.contextmanager
    def capture_generations(self) -> Iterator[Mapping[int, Mapping]]:
        """이번 군 호출이 남긴 생성의 원시 줄만 함께 본다."""
        captured: dict[int, Mapping] = {}
        self._generations = captured
        try:
            yield captured
        finally:
            self._generations = None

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
        prediction = scoring.Prediction.from_record(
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
        self._predictions[item_id, tier] = prediction
        with self._writing_predictions() as path, open(path, "r+b") as stream:
            stream.seek(0, os.SEEK_END)
            stream.write(json_bytes(prediction.to_record()) + b"\n")

    def write_predictions(self) -> None:
        with self._writing_predictions() as path:
            scoring.write_predictions(path, self._predictions.values())

    @contextlib.contextmanager
    def _writing_predictions(self) -> Iterator[Path]:
        try:
            yield self.run_dir / scoring.PREDICTIONS_FILE
        except OSError:
            self.faults.append(f"{scoring.PREDICTIONS_FILE} could not be written")
            raise

    def changed_files(self) -> list[str]:
        """봉인한 manifest가 그대로이고 기록 파일이 모두 있으며, 덧붙이는 파일의 내용이 이 run이
        쓴 줄 그대로인가. 어긋난 파일마다의 까닭을 준다.

        닫는 쪽이 run 폴더에 무엇을 쓰기 앞에 부른다. link는 따라가지 않는다.
        """

        def is_sealed() -> bool:
            try:
                records.read_manifest(self.run_dir, self.manifest_sha256)
            except (OSError, records.ManifestError):
                return False
            return True

        found = []
        if not (self._is_file(records.MANIFEST_NAME) and is_sealed()):
            found.append(f"{records.MANIFEST_NAME} is not the one that was sealed")
        for name in (records.EVENTS_NAME, *_SUSPENDED_FILES.values()):
            if not self._is_file(name):
                found.append(f"{name} is missing or not a plain file")
            elif name in self._written and not self._is_written(name):
                found.append(f"{name} is not the one this run wrote")
        return found + self._changed_optional_files()

    def _is_file(self, name: str) -> bool:
        try:
            return stat.S_ISREG((self.run_dir / name).lstat().st_mode)
        except OSError:
            return False

    def _is_written(self, name: str) -> bool:
        try:
            return sha256_file(self.run_dir / name) == self._written[name].hexdigest()
        except OSError:
            return False

    def _changed_optional_files(self) -> list[str]:
        found = []
        for name in _OPTIONAL_FILES.values():
            if name in self._written:
                matches = self._is_file(name) and self._is_written(name)
            else:
                matches = not records.may_exist(self.run_dir / name)
            if not matches:
                found.append(f"{name} is not the one this run wrote")
        return found

    def finish(
        self, *, rows: Sequence[Mapping], used: Mapping, tiers: Sequence[str],
        reasons: Iterable[str], exceeded: Sequence[str] = (), **fields,
    ) -> str:  # fmt: skip
        """자기 점검을 하고, 끝 이벤트를 적고, 목록을 세어 `DONE`을 쓴다. 끝 상태를 돌려준다.

        `exceeded`는 넘긴 예산의 항목이다. 그것만으로는 INVALID가 아니지만, 다른 까닭이 있으면
        맨 앞에 적는다: 예산에 끊긴 run의 장부가 어긋난 것은 대개 그 결과다. 중단하려다 찾은 까닭은
        여기서 다시 찾지 못한 것만 맨 뒤에 더한다. `fields`는 끝 이벤트에 더 적을 것이다.
        """
        # 예측은 과제 구간을 닫을 때마다 이미 썼다. 닫는 일이 도중에 실패한 run에서도 받은 답이
        # 남도록 여기서 다시 쓴다.
        with contextlib.suppress(OSError):  # faults에 남는다
            self.write_predictions()
        found = [*reasons, *self.faults]
        found += self_check(self.run_dir, rows=rows, used=used, tiers=tiers)
        found += [reason for reason in self._changed_optional_files() if reason not in found]
        if records.hash_outputs(self.run_dir)[1]:
            found.append(_IRREGULAR)
        found += [reason for reason in self._unsuspended if reason not in found]
        if found and exceeded:
            found.insert(0, f"over the budget of {', '.join(exceeded)}")
        status = "INVALID" if found else "OK"
        reason = "; ".join(found)[:_REASON_LIMIT] or None
        host = host_state()
        if reason:
            fields["reason"] = reason
        with contextlib.suppress(OSError):  # 장부 파일이 없으면 까닭에 이미 있다
            fields["metrics_sha256"] = records.sha256_file(self.run_dir / METRICS_NAME)
        self.event(
            "end", status=status, host=host, contaminated=contaminated(host), **fields
        )
        outputs, irregular = records.hash_outputs(self.run_dir)
        records.write_done(
            self.run_dir, run_id=self.run_dir.name, exit_code=0, status=status, reason=reason,
            finished_at=self._utc_now(), outputs=outputs, irregular=irregular,
        )  # fmt: skip
        return status

    def suspend(
        self, *, rows: Sequence[Mapping], used: Mapping, tiers: Sequence[str], **taken
    ) -> bool:
        """끝나지 않은 장부의 자기 점검을 지나면 마지막 이벤트로 `suspend`를 적는다.

        `taken`은 이어받을 저장본, source ledger, 가중치의 값이다. 어긋난 것이 있으면 아무것도 적지
        않고 False다. 그때는 `finish`를 부른다: 여기서 찾은 까닭은 `finish`의 점검이 다시 찾지 못해도(한때의
        읽기 실패) 이유에 들어가 `DONE`이 INVALID다.
        """
        with contextlib.suppress(OSError):  # faults에 남는다
            self.write_predictions()
        found = self_check(self.run_dir, rows=rows, used=used, tiers=tiers, complete=False)
        found += self._changed_optional_files()  # 중단용 save도 군의 줄을 낼 수 있다.
        if records.hash_outputs(self.run_dir)[1]:
            found.append(_IRREGULAR)
        if found or self.faults:
            self._unsuspended = found
            return False
        host = host_state()
        hashes = {
            field: records.sha256_file(self.run_dir / name)
            for field, name in {**_SUSPENDED_FILES, "events_sha256": records.EVENTS_NAME}.items()
        }
        hashes.update(
            (field, self._written[name].hexdigest())
            for field, name in _OPTIONAL_FILES.items() if name in self._written
        )
        self.event(
            "suspend", host=host, contaminated=contaminated(host),
            manifest_sha256=self.manifest_sha256, **hashes, **taken,
        )  # fmt: skip
        return True


def self_check(
    run_dir: Path, *, rows: Sequence[Mapping], used: Mapping, tiers: Sequence[str],
    complete: bool = True,
) -> list[str]:  # fmt: skip
    """기록을 다시 읽어 여섯을 보고 어긋난 까닭의 목록을 돌려준다. `totals.json`을 쓴다.

    `rows`와 `used`는 계량기가 메모리에 쌓은 것이다. (1) 끝난 run의 장부인가 (2) 과제 구간이 있는
    칸이 설정의 칸과 같은가 (3) 파일에서 센 예산 항목이 `used`와 같은가 (4) `rows`의 합계가 파일의
    행과 맞는가 (5) `metrics.jsonl`의 행이 `rows`와 차례까지 같은가 (6) `outputs/calls.jsonl`의
    줄이 `rows`의 call 행과 하나씩 차례대로 짝이 맞는가. (3)과 (4)는 완전성을 따지지 않고 센다:
    그것은 (1)의 일이고, 까닭이 따로 남는다.

    `complete=False`는 중단할 때다. (1)은 끝난 run인지를 보지 않고, (2)는 과제 구간이 있는 칸이
    설정의 칸 목록의 앞부분인지를 본다. 나머지는 그대로이고 `totals.json`은 쓰지 않는다.
    """
    found: list[str] = []

    def check(name: str, step: Callable[[], object]) -> None:
        try:
            step()
        except (ContractError, OSError, KeyError, TypeError) as error:  # 뒤의 둘은 줄의 꼴이 다르다
            detail = error.message if isinstance(error, ContractError) else type(error).__name__
            found.append(f"{name}: {detail}")

    def compare_tiers() -> None:
        inputs: Counter = Counter()  # 차례는 칸의 첫 과제 구간의 것이다
        for row in rows_of_file:
            if row["row_type"] == "segment" and row["segment"] == "task":
                inputs[row["tier"]] += row["n_inputs"]
        # 복사본에만 물은 칸의 과제 구간에는 물은 문항이 없다
        asked = [tier for tier, count in inputs.items() if count]
        if asked != list(tiers if complete else tiers[: len(asked)]):
            raise FormatError(f"asked in {asked}, configured {list(tiers)}")

    def compare_budget() -> None:
        counted = budget_values(rows_of_file, complete=False)
        if different := [name for name in counted if counted[name] != used[name]]:
            raise FormatError(f"the file and the meter differ in {different}")

    def compare_totals() -> None:
        totals = ledger.report_totals(rows, complete=False)
        if complete:
            (run_dir / TOTALS_NAME).write_bytes(json_bytes(totals) + b"\n")
        ledger.check_report(rows_of_file, totals, complete=False)

    def compare_rows() -> None:
        if rows_of_file != list(rows):
            raise FormatError("the rows are not those of the meter")

    def pair_calls() -> None:
        lines = map(parse_json, (run_dir / CALLS_NAME).read_bytes().splitlines())
        pair = operator.itemgetter("call_index", "call_kind", "item_or_piece_id")
        if list(map(pair, lines)) != [pair(row) for row in rows if row["row_type"] == "call"]:
            raise FormatError("the lines do not pair with the call rows")

    try:
        rows_of_file = ledger.parse_metrics((run_dir / METRICS_NAME).read_bytes())
    except (ContractError, OSError):
        rows_of_file = []
        found.append(f"{METRICS_NAME}: cannot be read")
    check(METRICS_NAME, compare_rows)
    check(CALLS_NAME, pair_calls)
    check("metrics", lambda: ledger.check_metrics(rows_of_file, complete=complete))
    check("tiers", compare_tiers)
    check("budget", compare_budget)
    check("totals", compare_totals)
    return found


# --- ledger.tsv ------------------------------------------------------------------------


def _sealed_manifest(run_dir: Path) -> str | None:
    """봉인할 때의 manifest의 sha256. `events.jsonl`의 첫 줄 `start`에 있고, 읽을 수 없으면 None이다.

    이은 run도 첫 줄은 처음의 `start`다.
    """
    try:
        with open(run_dir / records.EVENTS_NAME, "rb") as stream:
            first = parse_json(stream.readline())
    except (OSError, FormatError):
        return None
    is_start = isinstance(first, Mapping) and first.get("event") == "start"
    return first.get("manifest_sha256") if is_start else None


def _without_end_mark(run_dir: Path, *scored: object) -> dict:
    """`DONE` 없이 죽은 run인가를 보고, `DONE` 대신 쓸 것을 준다. 아니면 FormatError.

    죽으면서 쓰다 만 마지막 줄은 `suspend`로 읽히지 않는다. 이벤트를 읽지 못하면 OSError다.
    """
    if any(given is not None for given in scored):
        raise FormatError("a run without DONE has no result")
    if records.may_exist(run_dir / records.DONE_NAME):
        raise FormatError("a run with DONE is not appended as a failed one")
    try:
        last = parse_json((run_dir / records.EVENTS_NAME).read_bytes().splitlines()[-1])
    except (FileNotFoundError, IndexError, FormatError):  # 봉인한 값도 없으면 신원의 대조가 거부한다
        last = None
    if isinstance(last, Mapping) and last.get("event") == "suspend":
        raise FormatError("the run is suspended, not ended")
    return {"status": "FAILED"}


def _run_folder(run_dir: str | os.PathLike) -> Path:
    """줄을 붙일 run 폴더의 푼 자리. 폴더가 없으면 FileNotFoundError다.

    폴더 자체를 link를 따라가지 않고 묻는다: 다른 이름의 link로 부른 줄은 그 이름의 run의 것이 아니다.
    """
    unknown = "the run folder cannot be resolved"
    try:
        mode = os.lstat(run_dir).st_mode
    except FileNotFoundError:
        raise
    except (OSError, ValueError):  # 오류의 글에 경로가 있다
        raise ContractError(LEDGER_MISMATCH, unknown) from None
    if not stat.S_ISDIR(mode):
        raise ContractError(LEDGER_MISMATCH, "the run folder is a link or not a folder")
    try:
        return real_path(run_dir)
    except (OSError, ValueError):
        raise ContractError(LEDGER_MISMATCH, unknown) from None


def append_run_line(
    ledger_path: str | os.PathLike,
    run_dir: str | os.PathLike,
    *,
    phase: str,
    layer: str = "S",
    result_file: str | os.PathLike | None = None,
    carried: Mapping[str, Collection[str]] | None = None,
    failed: bool = False,
) -> dict:
    """닫힌 run 하나의 줄을 만들어 `ledger.tsv`에 붙이고 그 줄(사슬의 hash 제외)을 돌려준다.

    `result_file`은 채점 결과이고 없으면 점수는 「채점 전」이다. `carried`는 계약의
    `build_ledger_row`와 같다. 상태는 `DONE`의 것이고, 결과에 INVALID 사유가 있으면 INVALID다.
    `DONE`의 목록과 파일이 다르거나 세계 없는 세션이면 붙이지 않는다.

    다른 run의 신원으로 줄을 만들지 않는다. manifest가 봉인할 때의 것이 아니거나, 봉인한 값을 읽을 수
    없거나, 폴더의 이름과 `DONE`과 manifest의 run_id가 다르면 LEDGER_MISMATCH이고 `ledger.tsv`는 그대로다.
    run 폴더 자체가 link이거나 폴더가 아니거나 풀 수 없을 때도 그렇다.

    `failed`는 `DONE`을 남기지 못한 run의 FAILED 줄이다. 아직 돌고 있거나(잠금을 쥘 수 없다), `DONE`이
    있거나, 중단된(마지막 이벤트가 `suspend`인) run이면 BAD_REQUEST다. 살펴보는 때부터 붙일 때까지 그 run의
    잠금을 쥔다. 채점하지 않으므로 점수 칸은 비고, 장부가 없거나 깨졌으면 계산 열도 빈다. 신원의 대조는
    `DONE`의 것만 빼고 같다.
    """
    ledger.check_phase(phase)
    given = {"phase": phase, "layer": layer, "result_file": result_file, "carried": carried}
    place = _run_folder(run_dir)
    if not failed:
        return _append_line(ledger_path, place, failed=False, **given)
    lock = RunLock(place)
    try:
        taken = lock.take()
    except OSError as error:
        message = f"the run folder cannot be locked ({type(error).__name__})"
        raise ContractError(LEDGER_MISMATCH, message) from None
    if not taken:
        raise FormatError("the run is still running, not ended")
    try:
        return _append_line(ledger_path, place, failed=True, **given)
    finally:
        lock.release()


def _append_line(
    ledger_path: str | os.PathLike,
    run_dir: Path,
    *,
    phase: str,
    layer: str,
    result_file: str | os.PathLike | None,
    carried: Mapping[str, Collection[str]] | None,
    failed: bool,
) -> dict:
    """`run_dir`은 푼 자리다."""
    if failed:
        done = _without_end_mark(run_dir, result_file, carried)
    else:
        done = records.read_done(run_dir)
    manifest_sha256 = records.sha256_file(run_dir / records.MANIFEST_NAME)  # 없으면 여기서 멈춘다
    if not failed:
        compared = records.verify_outputs(run_dir, done)
        if compared["missing"] or compared["mismatched"]:
            raise ContractError(
                LEDGER_MISMATCH, "the run folder differs from the list of its DONE"
            )
    if manifest_sha256 != _sealed_manifest(run_dir):
        raise ContractError(LEDGER_MISMATCH, "manifest.json is not known to be the sealed one")
    manifest = records.read_manifest(run_dir, manifest_sha256)
    if not run_dir.name == done.get("run_id", manifest["run_id"]) == manifest["run_id"]:
        raise ContractError(LEDGER_MISMATCH, "the folder, DONE and manifest.json name other runs")
    data, model, execution = manifest["data"], manifest["model"], manifest["execution"]
    if data["world_sha256"] is None:
        raise FormatError("a session without a world has no line in the ledger")
    result, result_sha256 = None, None
    if result_file is not None:
        body = Path(result_file).read_bytes()
        result, result_sha256 = parse_json(body), sha256_hex(body)
        scoring.check_result(result)
    try:
        metrics = (run_dir / METRICS_NAME).read_bytes()
    except FileNotFoundError:
        if not failed:
            raise
        metrics = None  # 장부를 만들기 전에 죽었다
    try:
        rows = ledger.parse_metrics(metrics or b"")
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
        manifest_sha256=manifest_sha256,
        metrics_sha256=None if metrics is None else sha256_hex(metrics),
        result_sha256=result_sha256,
        metrics=rows,
        result=result,
        carried=carried,
    )
    if failed:
        row["task_score"] = None  # 「채점 전」이 아니다: 채점하지 않는다
    ledger.append_ledger_file(ledger_path, row)
    return row

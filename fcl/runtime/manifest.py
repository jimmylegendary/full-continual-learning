"""run manifest v1, 끝 표지 `DONE`, `events.jsonl`.

`manifest.json`은 실행 전에 한 번 쓰고 봉인한다(sha256을 돌려준다). 봉인 뒤에는 고치지
않는다. 실행 뒤에야 정해지는 종료 시각·종료 상태·출력 hash 목록은 `events.jsonl`과
`DONE`에 둔다(docs/18 §13.4). 만든 시각은 호출하는 쪽이 인자로 준다.

판은 `fcl.run-manifest/v1`이다. 새 기록은 v1으로만 쓴다. v0 기록은 v0의 schema
(`MANIFEST_SCHEMA_V0`)로 읽고 v1의 field가 든 v0 기록은 거부한다. v1은 v0에 선택 field를
더한 것이다. 필수 key는 그대로이고, null이 된 key는 다음 둘뿐이며 아래 규칙이 함께 묶는다.

- `data.no_world`가 true일 때, 그리고 그때만 `data.generator_version`, `data.world_sha256`,
  `data.split_id`, `execution.seeds.world_seed`가 모두 null이다(세계 없는 세션).
- `model.weights_origin`이 `random-init`일 때, 그리고 그때만 `model.revision`이 null이다.

세션 예산(`execution.session_budget`)은 계약의 `protocol.BUDGET_SCHEMA`와 `Budget`이 정하고,
있으면 `execution.budget`의 네 칸은 모두 null이다. v1 기록의 정수 자리는 1.0을 받지 않고, 파일에
그대로 쓸 수 없는 실수(NaN, 무한대, 1e23 꼴)를 거부한다. arm 이름은 `registry.ARMS`에서 온다.

직렬화는 허용 목록 방식이다. JSON Schema가 정한 key만 받고(`additionalProperties: false`),
환경 변수와 명령 인자는 `ENV_ALLOWLIST`, `VALUE_FLAG_ALLOWLIST`,
`BOOL_FLAG_ALLOWLIST`에 있는 것만 고른다. 목록에 있는 인자를 두 번 주거나 줄여 쓴 명령줄은
거부한다. 하나만 남기거나 조용히 빼면 기록이 실제 실행과 달라진다.

값도 좁힌다. 호출하는 쪽이 주는 문자열은 필드마다 정한 형식만 받는다
(`ENV_VALUE_FORMATS`, `FLAG_VALUE_FORMATS`, `PRODUCT_VALUE_FORMATS`와 schema의 pattern).
환경 사실(`fcl.runtime.facts`)에서 오는 CPU·GPU 이름, OS 이름, library 버전은 기계가
보고한 문자열이라 형식을 정하지 않는다. 그 위에 모든 문자열 값을 한 번 더 검사해 절대
경로, IPv4 주소, 키 모양의 문자열을 거부한다.

형식만으로 막지 못하는 것(한계):

- 모델 id 모양의 값(`--base local:`, `model.id`)은 `host/경로` 모양과 구별되지 않는다.
  그 자리는 모델 id 전용이라는 것이 방어다. `_`를 받으므로 `org/id_rsa`도 통과한다.
- 점과 `_`가 없는 한 낱말(host 별칭, `identity` 같은 파일 이름)은 `--kind`, effort, 도구
  이름과 구별되지 않는다. 도구 이름과 양자화 자리는 `_`가 든 이름도 받는다.
- id 필드(split_id, canary_id, execution.group 등. run id는 점을 받지 않는다)는 점을
  받아 도메인 모양이 통과한다. map의 key(파일 이름, special token 이름)는 상대 경로·값 검사만 받는다.
- 모델 id, 생성기 판, 제품 모델 이름의 규칙은 숫자 사이의 점을 받으므로 `a1.2b` 같은 값이
  통과한다. 그대로 둔다: 최상위 도메인은 숫자로 시작할 수 없어 점 뒤가 숫자인 값은 실제
  host 이름이 되지 못한다.

대응 표: docs/18 §13.3의 필드와 docs/21 §7.5의 필드. 구분은 그 key가 든 객체 안에서의
것이다. 객체를 통째로 빼거나 null로 둘 수 있으면 그 객체의 행이 따로 있다.

- 「필수」: key가 있어야 하고 null이 아니다.
- 「필수(null 허용)」: key가 있어야 하고 null일 수 있다.
- 「선택(key를 뺄 수 있음)」: key가 없어도 된다.
- 「뒤 단위」: 뒤 단위가 채우거나 schema에 더한다.
- 「다른 산출물」: DONE, events, 저장 상태 manifest, 비공개 장부에 둔다.

| 필드 | 구분 | 저장 위치 |
|---|---|---|
| schema 판 | 필수 | manifest.schema_version |
| run ID | 필수 | manifest.run_id |
| 상위 run ID(재개·재실행) | 선택(key를 뺄 수 있음) | manifest.parent_run_id |
| 만든 시각(UTC) | 필수 | manifest.created_at |
| 시작 시각(UTC) | 다른 산출물 | events.jsonl start.at |
| 종료 시각(UTC) | 다른 산출물 | DONE.finished_at, events.jsonl end.at |
| 의도 | 선택(key를 뺄 수 있음) | manifest.intent |
| 의도: 가설 id | 필수(null 허용) | manifest.intent.hypothesis_id |
| 의도: 판정 기준 봉인 id | 필수(null 허용) | manifest.intent.seal_id |
| 코드 commit | 필수 | manifest.code.commit |
| 코드 상태를 읽은 곳 | 선택(key를 뺄 수 있음) | manifest.code.source |
| dirty 여부 | 필수 | manifest.code.dirty |
| dirty diff hash(dirty면 값이 있어야 한다) | 필수(null 허용) | manifest.code.diff_sha256 |
| 동기화한 코드의 내용 hash | 선택(key를 뺄 수 있음) | manifest.code.content_sha256 |
| lock 파일 hash | 필수 | manifest.environment.lock_sha256 |
| OS | 선택(key를 뺄 수 있음) | manifest.environment.os |
| CPU 모델 | 필수 | manifest.environment.cpu_model |
| 논리 CPU 수 | 필수 | manifest.environment.cpu_count |
| 스레드 수 | 필수 | manifest.environment.threads |
| 고정 코어 | 필수 | manifest.environment.pinned_cores |
| GPU 모델 | 필수(null 허용) | manifest.environment.gpu_model |
| GPU 수 | 필수 | manifest.environment.gpu_count |
| GPU 메모리 | 필수(null 허용) | manifest.environment.gpu_memory_bytes |
| GPU driver | 필수(null 허용) | manifest.environment.gpu_driver |
| CUDA | 필수(null 허용) | manifest.environment.cuda |
| compute capability | 필수(null 허용) | manifest.environment.compute_capability |
| Python 버전 | 필수 | manifest.environment.libraries.python |
| PyTorch 버전 | 필수 | manifest.environment.libraries.torch |
| transformers 버전 | 필수 | manifest.environment.libraries.transformers |
| safetensors 버전 | 필수 | manifest.environment.libraries.safetensors |
| tokenizers 버전 | 선택(key를 뺄 수 있음) | manifest.environment.libraries.tokenizers |
| flag(허용 목록) | 필수 | manifest.environment.flags |
| 환경 변수(허용 목록) | 필수 | manifest.environment.env |
| 모델 id | 필수 | manifest.model.id |
| 모델 revision(무작위 초기화 가중치만 null) | 필수(null 허용) | manifest.model.revision |
| 가중치의 출처 | 선택(key를 뺄 수 있음) | manifest.model.weights_origin |
| 모델 파일 hash | 필수 | manifest.model.files |
| dtype | 필수 | manifest.model.dtype |
| 양자화 | 필수(null 허용) | manifest.model.quantization |
| tokenizer hash | 필수 | manifest.model.tokenizer_sha256 |
| chat template hash | 필수(null 허용) | manifest.model.chat_template_sha256 |
| special token 표(KS-03) | 선택(key를 뺄 수 있음) | manifest.model.special_tokens |
| 제품 묶음(층 R) | 선택(key를 뺄 수 있음) | manifest.product |
| 제품 | 선택(key를 뺄 수 있음) | manifest.product.name |
| 제품 버전 | 선택(key를 뺄 수 있음) | manifest.product.version |
| 요청한 모델 | 선택(key를 뺄 수 있음) | manifest.product.requested_model |
| 요청한 effort | 선택(key를 뺄 수 있음) | manifest.product.effort |
| 응답한 모델(층 R, 실행 뒤에 안다) | 뒤 단위 | metrics.jsonl, events.jsonl |
| 인증 방식 | 선택(key를 뺄 수 있음) | manifest.product.auth_method |
| 시작 이벤트의 도구 목록 | 선택(key를 뺄 수 있음) | manifest.product.tools |
| 옵션 목록(옵션 이름만) | 선택(key를 뺄 수 있음) | manifest.product.options |
| 설정 폴더 hash | 선택(key를 뺄 수 있음) | manifest.product.settings_sha256 |
| 작업 디렉터리의 파일 목록 hash | 선택(key를 뺄 수 있음) | manifest.product.workdir_files_sha256 |
| 지시문 hash | 선택(key를 뺄 수 있음) | manifest.product.instructions_sha256 |
| 제품에 준 출력 schema hash | 선택(key를 뺄 수 있음) | manifest.product.output_schema_sha256 |
| 빈 호출 기준 o | 선택(key를 뺄 수 있음) | manifest.product.empty_call_input_tokens |
| canary id | 선택(key를 뺄 수 있음) | manifest.product.canary_id |
| 구독 한도 사용률의 전후(층 R) | 다른 산출물 | 저장소 밖의 비공개 장부(manifest에 넣지 않는다) |
| 생성기 판(세계 없는 세션만 null) | 필수(null 허용) | manifest.data.generator_version |
| 세계 hash(세계 없는 세션만 null) | 필수(null 허용) | manifest.data.world_sha256 |
| 분할 id(세계 없는 세션만 null) | 필수(null 허용) | manifest.data.split_id |
| 세계 없는 세션의 표지 | 선택(key를 뺄 수 있음) | manifest.data.no_world |
| 칸 목록(작은 것부터) | 선택(key를 뺄 수 있음) | manifest.data.tiers |
| 렌더링 | 선택(key를 뺄 수 있음) | manifest.data.rendering |
| 기준 tokenizer hash | 선택(key를 뺄 수 있음) | manifest.data.reference_tokenizer_sha256 |
| 문항 부분집합 id | 필수(null 허용) | manifest.data.question_subset_id |
| 봉인 manifest hash(split이 sealed면 값이 있어야 한다) | 필수(null 허용) | manifest.data.seal_manifest_sha256 |
| world seed(세계 없는 세션만 null) | 필수(null 허용) | manifest.execution.seeds.world_seed |
| init seed | 필수(null 허용) | manifest.execution.seeds.init_seed |
| order seed | 필수(null 허용) | manifest.execution.seeds.order_seed |
| sample seed | 필수(null 허용) | manifest.execution.seeds.sample_seed |
| harness seed | 필수 | manifest.execution.seeds.harness_seed |
| decode 설정(stop_rule은 뺄 수 있음) | 필수 | manifest.execution.decode |
| harness: batch 구성 | 필수(null 허용) | manifest.execution.harness.batch_composition |
| harness: 질문 batch | 필수(null 허용) | manifest.execution.harness.question_batch |
| harness: 조각 묶음 크기 | 필수(null 허용) | manifest.execution.harness.piece_group_size |
| harness: 최대 context W(served W) | 필수 | manifest.execution.harness.served_context_w |
| 군 id | 필수 | manifest.execution.group |
| arm id | 필수 | manifest.execution.arm |
| checkpoint | 필수(null 허용) | manifest.execution.checkpoint |
| checkpoint id | 필수 | manifest.execution.checkpoint.id |
| checkpoint hash | 필수 | manifest.execution.checkpoint.sha256 |
| 예산: token | 필수(null 허용) | manifest.execution.budget.tokens |
| 예산: step | 필수(null 허용) | manifest.execution.budget.steps |
| 예산: wall | 필수(null 허용) | manifest.execution.budget.wall_seconds |
| 예산: FLOPs | 필수(null 허용) | manifest.execution.budget.flops |
| 입력 파일 hash 목록 | 필수 | manifest.execution.inputs |
| 순서 파일 hash | 필수(null 허용) | manifest.execution.order_file_sha256 |
| 세션 예산(계약의 여섯 항목) | 선택(key를 뺄 수 있음) | manifest.execution.session_budget |
| arm manifest hash | 선택(key를 뺄 수 있음) | manifest.execution.arm_manifest_sha256 |
| 진단 입력 봉인과 선택값 | 선택(key를 뺄 수 있음) | manifest.execution.diagnostic_input |
| 계약의 판 | 선택(key를 뺄 수 있음) | manifest.execution.contract_version |
| run의 읽기 방식 | 선택(key를 뺄 수 있음) | manifest.execution.readout_mode |
| 장치 | 선택(key를 뺄 수 있음) | manifest.execution.device |
| 출력 파일 hash 목록 | 다른 산출물 | DONE.outputs |
| 종료 상태(OK, INVALID, FAILED) | 다른 산출물 | DONE.status |
| 종료 이유 | 다른 산출물 | DONE.reason |
| host 상태: load average | 다른 산출물 | events.jsonl host.load_average |
| host 상태: PSI(압박 값) | 다른 산출물 | events.jsonl host.psi_some_avg10 |
| host 상태: 가용 메모리(MemAvailable) | 다른 산출물 | events.jsonl host.mem_available_bytes |
| host 상태: GPU 클럭 요약 | 뒤 단위 | events.jsonl host |
| host 상태: GPU 온도 요약 | 뒤 단위 | events.jsonl host |
| OL-1 checkpoint id(P1) | 뒤 단위 | 값은 execution.checkpoint.id 자리에 넣는다 |
| OL-1 checkpoint hash(P1) | 뒤 단위 | 값은 execution.checkpoint.sha256 자리에 넣는다 |
| 재현 수준 태그(P1) | 선택(key를 뺄 수 있음) | manifest.reproduction |
| 판정 임계의 버전(P1) | 선택(key를 뺄 수 있음) | manifest.thresholds_version |
| 빠른 가지의 설정(자리, rank, k, eta) | 선택(key를 뺄 수 있음) | manifest.branch |
| store 설정: K_res(P1) | 뒤 단위 | schema 판을 올려 더한다 |
| store 설정: 보관 이동 규칙(P1) | 뒤 단위 | schema 판을 올려 더한다 |
| Sleep 설정: sleep_ep(P1) | 뒤 단위 | schema 판을 올려 더한다 |
| Sleep 설정: 증류 자료 비율(P1) | 뒤 단위 | schema 판을 올려 더한다 |
| Sleep 설정: r_s(P1) | 뒤 단위 | schema 판을 올려 더한다 |
| 쓰기 증강의 단계(P1, D-83) | 뒤 단위 | schema 판을 올려 더한다 |
| 예산 축 1의 값: 전방 등가 FLOPs(P1) | 뒤 단위 | execution.budget을 넓힌다 |
| 예산 축 2의 값: 학습되는 파라미터 수(P1) | 뒤 단위 | execution.budget을 넓힌다 |
| bundle: artifact_id | 다른 산출물 | 저장 상태 manifest |
| bundle: parent_versions | 다른 산출물 | 저장 상태 manifest |
| bundle: source_root_ids | 다른 산출물 | 저장 상태 manifest |
| bundle: base_model_revision | 다른 산출물 | 저장 상태 manifest |
| bundle: tokenizer_revision | 다른 산출물 | 저장 상태 manifest |
| bundle: layer_bindings | 다른 산출물 | 저장 상태 manifest |
| bundle: parameter_shapes | 다른 산출물 | 저장 상태 manifest |
| bundle: norm/adapter_contract | 다른 산출물 | 저장 상태 manifest |
| bundle: fast_weights | 다른 산출물 | 저장 상태 manifest |
| bundle: slow_weights_or_deltas | 다른 산출물 | 저장 상태 manifest |
| bundle: optimizer_moments | 다른 산출물 | 저장 상태 manifest |
| bundle: update_counters | 다른 산출물 | 저장 상태 manifest |
| bundle: consolidation_state | 다른 산출물 | 저장 상태 manifest |
| bundle: applicability | 다른 산출물 | 저장 상태 manifest |
| bundle: confidence_calibration | 다른 산출물 | 저장 상태 manifest |
| bundle: validation_scope | 다른 산출물 | 저장 상태 manifest |
| bundle: serialization_format | 다른 산출물 | 저장 상태 manifest |
| bundle: content_hashes | 다른 산출물 | 저장 상태 manifest |
| bundle: replay_recipe | 다른 산출물 | 저장 상태 manifest |
| bundle: retention_policy | 다른 산출물 | 저장 상태 manifest |
| bundle: deletion_dependencies | 다른 산출물 | 저장 상태 manifest |
| bundle: migration_status | 다른 산출물 | 저장 상태 manifest |

`events.jsonl`의 field는 manifest가 아니라 `EVENT_FIELD_ALLOWLIST`에 있는 것만 받는다. v1이 더한
field는 `EVENT_VALUE_FORMATS`의 형식을 지켜야 하고(hash 자리는 sha256 꼴만), 해당하지 않는
field는 key를 뺀다. `tier`, `input_index`, `piece_id`만 장부의 행처럼 null을 받는다.

필수 필드는 층 S 공통이다. 층 R의 `product`는 선택이고, 층 R만의 run(로컬 모델
필드가 없는 run)은 뒤 단위가 schema에 더한다.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import stat
import tempfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import Any

import jsonschema

from fcl.contracts import CONTRACT_VERSION, canon, registry, vocab
from fcl.contracts.budget import Budget
from fcl.contracts.diagnostic import (
    DIAGNOSTIC_ARMS,
    DIAGNOSTIC_SEAL,
    FILL_VALUES,
    K_VALUES,
    check_selection,
)
from fcl.contracts.errors import ERROR_CODES, INTERNAL, ContractError, FormatError
from fcl.contracts.protocol import BUDGET_SCHEMA, OPS, STORE_MOVES
from fcl.runtime.guard import ORACLE_DIR
from fcl.runtime.paths import real_path

MANIFEST_SCHEMA_VERSION = "fcl.run-manifest/v1"
MANIFEST_V0_SCHEMA_VERSION = "fcl.run-manifest/v0"
DONE_SCHEMA_VERSION = "fcl.done/v0"
MANIFEST_NAME = "manifest.json"
DONE_NAME = "DONE"
EVENTS_NAME = "events.jsonl"
STATUSES = ("OK", "FAILED", "INVALID")
# run id의 규칙은 여기 한곳에 둔다. 점을 쓰지 않는다: 점 넷의 id는 값 검사가 IP 주소로
# 보아 DONE을 쓰지 못하고, `<run>.partial`은 회수 중인 폴더 이름과 겹친다.
RUN_ID_PATTERN = r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}"
# DONE의 `irregular`에 남기는 항목의 종류와 개수 상한.
IRREGULAR_KINDS = ("link", "special", "bad-name", "unreadable")
IRREGULAR_LIMIT = 100


# --- value formats ---------------------------------------------------------


def _pattern(body: str) -> dict:
    # `$`는 끝의 개행 앞에서도 맞으므로 쓰지 않는다.
    return {"type": "string", "pattern": rf"^(?:{body})(?![\s\S])"}


def _comma_list(body: str) -> dict:
    # 같은 항목의 중복은 schema가 보지 못해 `_check_list_flags`가 본다.
    return {**_pattern(rf"(?:{body})(?:,(?:{body}))*"), "maxLength": 256}


# 이름의 점은 숫자 사이(버전)에만 온다. 도메인 이름과 파일 확장자 모양이 들어오지 못한다.
_VERSION_DOT = r"(?<=[0-9])\.(?=[0-9])"
_REPO_PART = rf"[A-Za-z0-9](?:[A-Za-z0-9_-]|{_VERSION_DOT}){{0,95}}"
_PRODUCT_MODEL = rf"[A-Za-z](?:[A-Za-z0-9-]|{_VERSION_DOT}){{0,127}}"
_EFFORT = r"[a-z]{1,16}"
_PRODUCTS = ("claude", "codex", "agy")  # docs/18 §2
_SHORT_NAME = _pattern(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")

# KS-05: 결정성에 닿는 환경 변수만 이름과 값을 남긴다. 빈 값은 그대로 남긴다.
_SWITCH = _pattern(r"|0|1|[Tt]rue|TRUE|[Ff]alse|FALSE|[Yy]es|YES|[Nn]o|NO|[Oo]n|ON|[Oo]ff|OFF")
_THREADS = _pattern(r"(?:[0-9]{1,5}(?:,[0-9]{1,5}){0,7})?")
ENV_VALUE_FORMATS = {
    "PYTHONHASHSEED": _pattern(r"random|[0-9]{0,10}"),
    "CUBLAS_WORKSPACE_CONFIG": _pattern(r"(?::[0-9]{1,6}:[0-9]{1,3})?"),
    "OMP_NUM_THREADS": _THREADS,
    "MKL_NUM_THREADS": _THREADS,
    "OPENBLAS_NUM_THREADS": _THREADS,
    "NUMEXPR_NUM_THREADS": _THREADS,
    "TOKENIZERS_PARALLELISM": _SWITCH,
    "HF_HUB_OFFLINE": _SWITCH,
    "TRANSFORMERS_OFFLINE": _SWITCH,
    "PYTHONDONTWRITEBYTECODE": _SWITCH,
}
ENV_ALLOWLIST = tuple(ENV_VALUE_FORMATS)

# arm 이름의 원본은 계약의 등록표다. 인자 `--arm`과 `execution.arm`이 같은 목록을 쓴다.
_ARMS = tuple(arm for arms in registry.ARMS.values() for arm in arms)
# 실험 설정을 정하는 flag만 남긴다. 접속 정보·state·키를 받는 flag는 표에 없다.
_FLAG_VALUE_FORMATS_V0 = {
    "--group": {"enum": ["transformer", "hope", "melete"]},
    "--base": _pattern(
        rf"local:{_REPO_PART}/{_REPO_PART}(?:@[0-9a-f]{{40}})?"
        rf"|product:(?:{'|'.join(_PRODUCTS)})(?:/{_PRODUCT_MODEL}(?:/{_EFFORT})?)?"
    ),
    "--arm": {"enum": list(_ARMS)},
    "--suite": {"enum": ["tr1a", "tr1b"]},
    "--layer": {"enum": ["S", "R"]},
    "--worlds": {"enum": ["dev", "sealed"]},
    "--volume": _comma_list("in|near|over2|over4|over8|L085|L200"),
    "--task-types": _comma_list("recall|combine|revise|transfer|unknown"),
    "--session-mode": {"enum": ["seq", "single"]},
    # 문서에 값 목록이 없다(docs/21의 `user-answer`가 유일한 예). 소문자 낱말만 받는다.
    "--kind": {**_pattern(r"[a-z]+(?:-[a-z0-9]+)*"), "maxLength": 64},
}
# 장치와 dtype의 값은 계약이 요청에서 받는 것과 같은 객체를 쓴다.
_PLACEMENT = OPS["models_check"].payload["properties"]
FLAG_VALUE_FORMATS = {
    **_FLAG_VALUE_FORMATS_V0,
    "--arms": _comma_list("|".join(map(re.escape, _ARMS))),  # `fcl eval`의 arm 목록(docs/18 §2.4)
    "--cell": {"enum": list(vocab.TIERS)},
    "--served-w": _pattern(r"[1-9][0-9]{0,8}"),
    "--device": _PLACEMENT["device"],
    "--dtype": _PLACEMENT["dtype"],
    "--oracle-k": {"enum": [str(value) for value in K_VALUES]},
    "--oracle-fill-tokens": {"enum": [str(value) for value in FILL_VALUES]},
}
VALUE_FLAG_ALLOWLIST = tuple(FLAG_VALUE_FORMATS)
BOOL_FLAG_ALLOWLIST = ("--trace",)
_LIST_FLAGS = ("--arms", "--volume", "--task-types")
# 봉인 seed를 쓰는 분할의 id. 다른 분할 id와 달리 봉인 manifest hash가 있어야 한다.
_SEALED_SPLIT = "sealed"

PRODUCT_VALUE_FORMATS = {
    "version": _pattern(
        r"[0-9]{1,6}(?:\.[0-9]{1,6}){1,2}"
        r"(?:-(?:alpha|beta|rc|preview|nightly|dev)(?:\.[0-9]{1,6})?)?(?:\+[0-9a-f]{7,40})?"
    ),
    "requested_model": _pattern(_PRODUCT_MODEL),
    "effort": _pattern(_EFFORT),
    # `Read`, `WebFetch` 꼴과 `apply_patch` 꼴.
    "tools": {
        "type": "array",
        "items": _pattern(r"[A-Z][A-Za-z]{0,63}|(?!id_)[a-z]{1,32}(?:_[a-z]{1,32}){0,7}"),
    },
    # 옵션 이름만. 값(`=…`)은 받지 않는다.
    "options": {
        "type": "array",
        "items": _pattern(r"--[A-Za-z][A-Za-z0-9]{0,31}(?:-[A-Za-z0-9]{1,31}){0,7}"),
    },
}
LIBRARY_ALLOWLIST = ("python", "torch", "transformers", "safetensors")
# v1에서만 적는 선택 library. 환경 사실에 있을 때만 남긴다.
OPTIONAL_LIBRARY_ALLOWLIST = ("tokenizers",)
CODE_SOURCES = ("git", "bootstrap", "test")  # 코드 상태를 어디서 읽었나
# 앞의 것은 글자가 나온 뒤의 첫 줄바꿈 또는 종료 token에서 멈춘다.
STOP_RULES = ("newline-after-text", "eos-only")
_HEX_SHA256 = _pattern(vocab.SHA256_PATTERN)
_ITEM_ID = _pattern(vocab.ITEM_ID_PATTERN)
_NON_NEGATIVE = {"type": "integer", "minimum": 0}
# events의 field 가운데 v1이 더한 것의 형식. null은 장부의 행에서 null일 수 있는 것만 받는다.
EVENT_VALUE_FORMATS = {
    # 기계의 boot id(UUID) 또는 32자리 16진 id
    "boot_id": _pattern(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|[0-9a-f]{32}"),
    "segment": {"enum": list(vocab.SEGMENTS)},
    "tier": {"enum": [*vocab.TIERS, None]},
    "input_index": {"anyOf": [{"type": "integer", "minimum": 1}, {"type": "null"}]},
    "piece_id": {"anyOf": [_ITEM_ID, {"type": "null"}]},
    "root_id": _HEX_SHA256,
    "item_id": _ITEM_ID,
    "state_bytes": _NON_NEGATIVE,
    "state_digest": _HEX_SHA256,
    "rebuild": {"type": "boolean"},
    "contaminated": {"type": "boolean"},
    "count": _NON_NEGATIVE,
    "snapshot": _ITEM_ID,
    "metrics_sha256": _HEX_SHA256,
    "source_ledger_sha256": _HEX_SHA256,
    "manifest_sha256": _HEX_SHA256,
    "bundle_sha256": _HEX_SHA256,
    "weights_sha256": _HEX_SHA256,
    "predictions_sha256": _HEX_SHA256,
    "calls_sha256": _HEX_SHA256,
    "reasks_sha256": _HEX_SHA256,
    "model_records_sha256": _HEX_SHA256,
    "derived_sha256": _HEX_SHA256,
    "diagnostic_input_sha256": _HEX_SHA256,
    "events_sha256": _HEX_SHA256,
    "error_code": {"enum": list(ERROR_CODES)},
    "action": {"enum": list(STORE_MOVES)},  # 조회는 이벤트를 남기지 않는다
    "elapsed_ms": {"type": "number", "minimum": 0},  # 복사본에 묻는 데 든 시간
    "request_sha256": _HEX_SHA256,
    "text_sha256": _HEX_SHA256,
    "ask_index": {"type": "integer", "minimum": 1},
    "tokens_in": _NON_NEGATIVE,
    "reserve_tokens": _NON_NEGATIVE,
    "served_w": {"type": "integer", "minimum": 1},
}
EVENT_FIELD_ALLOWLIST = (
    "pid",
    "exit_code",
    "status",
    "reason",
    "code_commit",
    "code_content_sha256",
    "host",
    "waited_seconds",
    "terminated_processes",
    *EVENT_VALUE_FORMATS,
)
_EVENT_CHECKS = {
    name: canon.compile_schema(schema) for name, schema in EVENT_VALUE_FORMATS.items()
}


class ManifestError(ValueError):
    """허용 목록이나 형식을 어긴 기록."""


# --- schema ----------------------------------------------------------------

_SHA256 = {"type": "string", "pattern": "^[0-9a-f]{64}$"}
_COMMIT = {"type": "string", "pattern": "^[0-9a-f]{40}$"}
_ID = {"type": "string", "pattern": "^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$"}
_UTC = {
    "type": "string",
    "pattern": r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$",
}
_TEXT = {"type": "string", "maxLength": 512}
_NAME = {"type": "string", "minLength": 1, "maxLength": 200}
_INT = {"type": "integer"}
_COUNT = {"type": "integer", "minimum": 0}
_POSITIVE = {"type": "integer", "minimum": 1}


def _nullable(schema: dict) -> dict:
    return {"anyOf": [schema, {"type": "null"}]}


def _object(required: Mapping[str, dict], optional: Mapping[str, dict] | None = None) -> dict:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": list(required),
        "properties": {**required, **(optional or {})},
    }


_HASH_MAP = {"type": "object", "additionalProperties": _SHA256}
_RUN_ID = _pattern(RUN_ID_PATTERN)

_PRODUCT = _object(
    {},
    {
        "name": {"enum": list(_PRODUCTS)},
        **PRODUCT_VALUE_FORMATS,
        "auth_method": {"enum": ["subscription", "api_key"]},
        "settings_sha256": _SHA256,
        "workdir_files_sha256": _SHA256,
        "instructions_sha256": _SHA256,
        "output_schema_sha256": _SHA256,
        "empty_call_input_tokens": _COUNT,
        "canary_id": _ID,
    },
)

MANIFEST_SCHEMA_V0 = _object(
    {
        "schema_version": {"const": MANIFEST_V0_SCHEMA_VERSION},
        "run_id": _RUN_ID,
        "created_at": _UTC,
        "code": _object(
            {
                "commit": _COMMIT,
                "dirty": {"type": "boolean"},
                "diff_sha256": _nullable(_SHA256),
            },
            {"content_sha256": _nullable(_SHA256)},
        ),
        "environment": _object(
            {
                "lock_sha256": _SHA256,
                "cpu_model": _NAME,
                "cpu_count": _POSITIVE,
                "threads": _POSITIVE,
                "pinned_cores": {"type": "array", "items": _COUNT},
                "gpu_model": _nullable(_NAME),
                "gpu_count": _COUNT,
                "gpu_memory_bytes": _nullable(_COUNT),
                "gpu_driver": _nullable(_NAME),
                "cuda": _nullable(_NAME),
                "compute_capability": _nullable(_NAME),
                "libraries": _object({name: _NAME for name in LIBRARY_ALLOWLIST}),
                "env": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": ENV_VALUE_FORMATS,
                },
                "flags": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        **_FLAG_VALUE_FORMATS_V0,
                        **{name: {"type": "boolean"} for name in BOOL_FLAG_ALLOWLIST},
                    },
                },
            },
            {"os": _nullable(_NAME)},
        ),
        "model": _object(
            {
                "id": _pattern(rf"(?:{_REPO_PART}/)?{_REPO_PART}"),
                "revision": _COMMIT,
                "files": {**_HASH_MAP, "minProperties": 1},
                "tokenizer_sha256": _SHA256,
                "chat_template_sha256": _nullable(_SHA256),
                "dtype": _pattern(r"b?float(?:16|32|64)|u?int(?:4|8|16|32|64)"),
                "quantization": _nullable(_SHORT_NAME),
            },
            {"special_tokens": {"type": "object", "additionalProperties": _COUNT}},
        ),
        "data": _object(
            {
                "generator_version": _pattern(_REPO_PART),
                "world_sha256": _SHA256,
                "split_id": _ID,
                "question_subset_id": _nullable(_ID),
                "seal_manifest_sha256": _nullable(_SHA256),
            }
        ),
        "execution": _object(
            {
                "seeds": _object(
                    {
                        "world_seed": _INT,
                        "init_seed": _nullable(_INT),
                        "order_seed": _nullable(_INT),
                        "sample_seed": _nullable(_INT),
                        "harness_seed": _INT,
                    }
                ),
                "decode": _object(
                    {
                        "strategy": {**_pattern(r"[a-z]+(?:-[a-z0-9]+)*"), "maxLength": 32},
                        "temperature": {"type": "number", "minimum": 0},
                        "top_k": _nullable(_POSITIVE),
                        "max_new_tokens": _POSITIVE,
                        "stop_token_ids": {"type": "array", "items": _COUNT},
                    },
                    {
                        "repetition_penalty": _nullable({"type": "number"}),
                        "thinking": _nullable({"type": "boolean"}),
                    },
                ),
                "harness": _object(
                    {
                        "served_context_w": _POSITIVE,
                        "batch_composition": _nullable(_SHORT_NAME),
                        "question_batch": _nullable(_POSITIVE),
                        "piece_group_size": _nullable(_POSITIVE),
                    }
                ),
                "group": _ID,
                "arm": {"enum": list(_ARMS)},  # 인자 `--arm`과 같은 목록
                "checkpoint": _nullable(_object({"id": _ID, "sha256": _SHA256})),
                "budget": _object(
                    {
                        "tokens": _nullable(_COUNT),
                        "steps": _nullable(_COUNT),
                        "wall_seconds": _nullable({"type": "number", "minimum": 0}),
                        "flops": _nullable({"type": "number", "minimum": 0}),
                    }
                ),
                "inputs": _HASH_MAP,
                "order_file_sha256": _nullable(_SHA256),
            }
        ),
    },
    {
        "parent_run_id": _nullable(_RUN_ID),
        "intent": _nullable(
            _object({"hypothesis_id": _nullable(_ID), "seal_id": _nullable(_ID)})
        ),
        "product": _nullable(_PRODUCT),
    },
)

def _more(
    schema: dict, optional: Mapping[str, dict] | None = None,
    replace: Mapping[str, dict] | None = None,
) -> dict:
    """object schema에 선택 key를 더하고 있던 key의 schema를 바꾼 사본. 필수 key는 그대로다."""
    properties = {**schema["properties"], **(replace or {}), **(optional or {})}
    return {**schema, "properties": properties}


# 구성요소 이름 → 재현 수준 0~3(docs/21 §3.3의 척도)
_LEVELS = {
    "type": "object",
    "minProperties": 1,
    "propertyNames": _pattern(r"[A-Za-z][A-Za-z0-9_-]{0,31}"),
    "additionalProperties": {"type": "integer", "minimum": 0, "maximum": 3},
}
# 빈칸과 `_`가 없는 짧은 낱말. 점은 숫자 사이에만 온다(`1/1000`, `0.001`, `first-order`).
_TAG = _pattern(rf"[A-Za-z0-9](?:[A-Za-z0-9+/=-]|{_VERSION_DOT}){{0,63}}")
_REPRODUCTION = _object(
    {
        "levels": _LEVELS,
        "base": _pattern(rf"(?:{_REPO_PART}/)?{_REPO_PART}(?:@[0-9a-f]{{40}})?"),
        "fn": _TAG,
        "grad": _TAG,
        "code": _TAG,
        "scale": _TAG,
    }
)
_BRANCH = _object(
    {
        "site": {**_pattern(r"[a-z]+(?:-[a-z0-9]+)*"), "maxLength": 32},
        "rank": _POSITIVE,
        "k": {"type": "array", "items": _POSITIVE, "minItems": 1, "uniqueItems": True},
        "eta": {
            "type": "array",
            "items": {"type": "number", "exclusiveMinimum": 0},
            "minItems": 1,
            "uniqueItems": True,
        },
    }
)


def _v1_schema() -> dict:
    v0 = MANIFEST_SCHEMA_V0["properties"]
    environment = v0["environment"]["properties"]
    execution = v0["execution"]["properties"]
    data = v0["data"]["properties"]
    return _more(
        MANIFEST_SCHEMA_V0,
        replace={
            "schema_version": {"const": MANIFEST_SCHEMA_VERSION},
            "code": _more(v0["code"], {"source": {"enum": list(CODE_SOURCES)}}),
            "environment": _more(
                v0["environment"],
                replace={
                    "libraries": _more(
                        environment["libraries"],
                        {name: _NAME for name in OPTIONAL_LIBRARY_ALLOWLIST},
                    ),
                    "flags": _more(
                        environment["flags"],
                        {name: FLAG_VALUE_FORMATS[name]
                         for name in FLAG_VALUE_FORMATS if name not in _FLAG_VALUE_FORMATS_V0},
                    ),
                },
            ),
            "model": _more(
                v0["model"],
                {"weights_origin": {"enum": list(vocab.WEIGHTS_ORIGINS)}},
                {"revision": _nullable(_COMMIT)},
            ),
            "data": _more(
                v0["data"],
                {
                    "no_world": {"type": "boolean"},
                    "tiers": {
                        "type": "array",
                        "items": {"enum": list(vocab.TIERS)},
                        "minItems": 1,
                        "uniqueItems": True,
                    },
                    "rendering": {"enum": list(vocab.RENDERINGS)},
                    "reference_tokenizer_sha256": _HEX_SHA256,
                },
                {
                    name: _nullable(data[name])
                    for name in ("generator_version", "world_sha256", "split_id")
                },
            ),
            "execution": _more(
                v0["execution"],
                {
                    "session_budget": BUDGET_SCHEMA,
                    "arm_manifest_sha256": _HEX_SHA256,
                    "diagnostic_input": DIAGNOSTIC_SEAL,
                    # 판을 올리면 앞 판을 이 목록에 남겨 옛 기록을 계속 읽는다.
                    "contract_version": {"enum": [CONTRACT_VERSION]},
                    "readout_mode": {"enum": list(vocab.READOUT_MODES)},
                    # `model`이 아니라 여기에 둔다: 장치가 다른 것은 다른 모델이 아니다
                    "device": _PLACEMENT["device"],
                },
                {
                    "seeds": _more(
                        execution["seeds"], replace={"world_seed": _nullable(_INT)}
                    ),
                    "decode": _more(
                        execution["decode"], {"stop_rule": {"enum": list(STOP_RULES)}}
                    ),
                },
            ),
        },
        optional={
            "reproduction": _REPRODUCTION,
            "thresholds_version": _pattern(
                rf"[A-Za-z0-9](?:[A-Za-z0-9_-]|{_VERSION_DOT}){{0,63}}"
            ),
            "branch": _BRANCH,
        },
    )


MANIFEST_SCHEMA = _v1_schema()
# v0 기록은 앞과 같은 검사기로 읽는다. v1은 계약의 검사기라 정수 자리에 1.0을 받지 않는다.
_V0_CHECK = jsonschema.Draft202012Validator(MANIFEST_SCHEMA_V0)
_V1_CHECK = canon.compile_schema(MANIFEST_SCHEMA)

DONE_SCHEMA = _object(
    {
        "schema_version": {"const": DONE_SCHEMA_VERSION},
        "run_id": _RUN_ID,
        "exit_code": _INT,
        "status": {"enum": list(STATUSES)},
        "reason": _nullable(_TEXT),
        "finished_at": _UTC,
        "outputs": _HASH_MAP,
        # 목록에 셀 수 없는 결과 항목. 나쁜 이름과 결과 폴더 자체는 path가 null이다.
        "irregular": {
            "type": "array",
            "maxItems": IRREGULAR_LIMIT,
            "items": _object(
                {"path": _nullable({"type": "string"}), "kind": {"enum": list(IRREGULAR_KINDS)}}
            ),
        },
        "irregular_omitted": _COUNT,
    }
)


# --- value checks ----------------------------------------------------------

_ABSOLUTE_PATH = re.compile(r"""(?:^|[\s="'(\[{,;:])(?:/(?=\S)|~/|~$|[A-Za-z]:\\)""")
_IPV4 = re.compile(
    r"(?<![\d.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\d.])"
)
_SECRET = re.compile(
    r"(?<![A-Za-z0-9_-])(?:hf_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9_-]{16,}"
    r"|gh[pousr]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})|PRIVATE KEY"
)
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def is_run_id(value: str) -> bool:
    """보내는 쪽, 감싸개, manifest·DONE이 함께 받아들이는 run id인가.

    키 모양의 id는 manifest와 DONE의 값 검사가 거부하므로 여기서도 거부한다. 실행이 끝난
    뒤에 DONE을 쓰지 못할 id로는 시작하지 않는다.
    """
    return re.fullmatch(RUN_ID_PATTERN, value) is not None and not _SECRET.search(value)


def _strings(value: Any, where: str = "$"):
    if isinstance(value, str):
        yield where, value
    elif isinstance(value, Mapping):
        for key, item in value.items():
            yield f"{where}.<key>", str(key)
            yield from _strings(item, f"{where}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            yield from _strings(item, f"{where}[{index}]")


def _check_values(record: Mapping) -> None:
    for where, text in _strings(record):
        for label, pattern in (
            ("control character", _CONTROL),
            ("absolute path", _ABSOLUTE_PATH),
            ("IP address", _IPV4),
            ("secret-like value", _SECRET),
        ):
            if pattern.search(text):
                # 값은 싣지 않는다. 거부한 값이 로그에 남으면 안 된다.
                raise ManifestError(f"{where}: {label} is not allowed")
        if ".ssh" in text:
            raise ManifestError(f"{where}: key location is not allowed")


def check_relpath(path: str) -> str:
    """run 폴더 안의 상대 경로인지 확인한다. UTF-8로 쓸 수 없는 이름도 거부한다."""
    parts = path.split("/")
    if (
        not path
        or "\\" in path
        or _CONTROL.search(path)
        or PurePosixPath(path).is_absolute()
        or any(part in ("", ".", "..") for part in parts)
        or any("\ud800" <= character <= "\udfff" for character in path)
    ):
        raise ManifestError("file list keys must be plain relative paths")
    return path


def _validate(record: Mapping, validator: jsonschema.protocols.Validator, what: str) -> None:
    error = jsonschema.exceptions.best_match(validator.iter_errors(record))
    if error is not None:
        where = "/".join(str(part) for part in error.absolute_path) or "<root>"
        # error.message는 거부한 값을 그대로 실을 수 있어 규칙 이름만 남긴다.
        raise ManifestError(f"{what}: {where} violates '{error.validator}'")


def _check_list_flags(flags: Mapping) -> None:
    for name in _LIST_FLAGS:
        if name in flags:
            items = flags[name].split(",")
            if len(set(items)) != len(items):
                raise ManifestError(f"flags: {name} repeats an item")


def _check_split(split: str | None, worlds: str | None, seal_sha256: str | None) -> None:
    """분할 id, `--worlds`, 봉인 hash가 서로 맞는지 본다."""
    if split is not None and split != _SEALED_SPLIT and split.lower() == _SEALED_SPLIT:
        # 대소문자만 다른 id는 아래의 봉인 hash 검사를 비켜 간다.
        raise ManifestError("manifest: the sealed split id is written in lower case only")
    if worlds == "sealed" and split != _SEALED_SPLIT:
        raise ManifestError("manifest: --worlds sealed needs the sealed split")
    if worlds == "dev" and split == _SEALED_SPLIT:
        raise ManifestError("manifest: --worlds dev cannot use the sealed split")
    if split == _SEALED_SPLIT and seal_sha256 is None:
        raise ManifestError("manifest: a sealed split needs the seal manifest hash")


def _check_v1(manifest: Mapping) -> None:
    """schema가 보지 못하는 v1의 규칙."""
    try:
        canon.json_bytes(manifest)  # 파일에 그대로 쓸 수 없는 실수를 거부한다
    except FormatError:
        raise ManifestError("manifest: a number cannot be written as it is") from None
    data, model, execution = manifest["data"], manifest["model"], manifest["execution"]
    world = (
        data["generator_version"],
        data["world_sha256"],
        data["split_id"],
        execution["seeds"]["world_seed"],
    )
    if data.get("no_world", False):
        if any(value is not None for value in world):
            raise ManifestError("manifest: a session without a world has no world fields")
    elif any(value is None for value in world):
        raise ManifestError("manifest: world fields are null only with data.no_world")
    diagnostic = execution.get("diagnostic_input")
    if (diagnostic is not None) != (execution["arm"] in DIAGNOSTIC_ARMS):
        raise ManifestError("manifest: diagnostic arms require a diagnostic input seal")
    if diagnostic is not None:
        if data.get("no_world", False) or execution["group"] != "transformer":
            raise ManifestError("manifest: a diagnostic input needs a transformer run with a world")
        try:
            check_selection(execution["arm"], diagnostic["k"], diagnostic["fill_tokens"])
        except FormatError as error:
            raise ManifestError(error.message) from None
    if (model["revision"] is None) != (model.get("weights_origin") == "random-init"):
        raise ManifestError("manifest: revision is null exactly for random-init weights")
    order = list(vocab.TIERS)
    positions = [order.index(tier) for tier in data.get("tiers", ())]
    if positions != sorted(positions):
        raise ManifestError("manifest: data.tiers goes from the smallest up")
    if "session_budget" in execution:
        try:
            Budget.from_mapping(execution["session_budget"])
        except ContractError:
            raise ManifestError("manifest: session_budget is not a budget") from None
        if any(value is not None for value in execution["budget"].values()):
            raise ManifestError("manifest: budget is all null next to session_budget")


def validate_manifest(manifest: Mapping) -> None:
    """v1 기록, 또는 읽는 v0 기록을 검사한다."""
    version = manifest.get("schema_version") if isinstance(manifest, Mapping) else None
    old = version == MANIFEST_V0_SCHEMA_VERSION
    _validate(manifest, _V0_CHECK if old else _V1_CHECK, "manifest")
    seeds = manifest["execution"]["seeds"]
    for name, value in seeds.items():
        if value is not None and type(value) is not int:
            raise ManifestError(f"manifest: seed {name} must be an int")
    code = manifest["code"]
    if code["dirty"] != (code["diff_sha256"] is not None):
        raise ManifestError("manifest: diff_sha256 is set exactly when the tree is dirty")
    data = manifest["data"]
    flags = manifest["environment"]["flags"]
    _check_list_flags(flags)
    _check_split(data["split_id"], flags.get("--worlds"), data["seal_manifest_sha256"])
    if not old:
        _check_v1(manifest)
    for name in manifest["model"]["files"]:
        check_relpath(name)
    for name in manifest["execution"]["inputs"]:
        check_relpath(name)
    _check_values(manifest)


# --- builders --------------------------------------------------------------


def select_env(environ: Mapping[str, str]) -> dict[str, str]:
    return {name: environ[name] for name in ENV_ALLOWLIST if name in environ}


def _check_flag(name: str, value: str | None) -> None:
    if not jsonschema.Draft202012Validator(FLAG_VALUE_FORMATS[name]).is_valid(value):
        # 값은 싣지 않는다.
        raise ManifestError(f"flags: {name} has no value or one outside its format")
    _check_list_flags({name: value})
    _check_values({name: value})


def select_flags(argv: Sequence[str]) -> dict[str, str | bool]:
    """명령 인자에서 허용 목록의 flag만 고른다. 위치 인자와 다른 flag는 버린다.

    허용 flag의 값이 없거나 형식에 맞지 않거나, 값을 받지 않는 flag에 값이 붙거나, 허용 flag를
    두 번 주거나 줄여 쓰면(`--vol`) ManifestError다. 기록할 수 없는 설정으로 실행이 시작되면 안
    된다. `--` 뒤는 읽지 않는다.
    """
    selected: dict[str, str | bool] = {}
    for index, token in enumerate(argv):
        if token == "--":
            break
        name, equals, value = token.partition("=")
        if name in selected:
            raise ManifestError(f"flags: {name} is given more than once")
        if name in BOOL_FLAG_ALLOWLIST:
            if equals:
                raise ManifestError(f"flags: {name} takes no value")
            selected[name] = True
        elif name in VALUE_FLAG_ALLOWLIST:
            if not equals:
                following = argv[index + 1] if index + 1 < len(argv) else None
                value = None if following is None or following.startswith("--") else following
            _check_flag(name, value)
            selected[name] = value
        elif len(name) > 2 and name.startswith("--") and any(
            flag.startswith(name) for flag in (*VALUE_FLAG_ALLOWLIST, *BOOL_FLAG_ALLOWLIST)
        ):
            raise ManifestError(f"flags: {name} is a shortened name; write the flag in full")
    return selected


def environment_record(
    *,
    facts: Mapping,
    lock_sha256: str,
    environ: Mapping[str, str],
    argv: Sequence[str],
    threads: int,
    pinned_cores: Sequence[int] = (),
) -> dict:
    """환경 사실(`fcl.runtime.facts`)에서 manifest의 environment 묶음만 뽑는다."""
    versions = facts["libraries"]
    libraries = {name: versions.get(name) for name in LIBRARY_ALLOWLIST}
    libraries.update(
        {name: versions[name] for name in OPTIONAL_LIBRARY_ALLOWLIST if versions.get(name)}
    )
    gpus = facts.get("gpus") or []
    gpu = gpus[0] if gpus else {}
    os_facts = facts.get("os") or {}
    return {
        "lock_sha256": lock_sha256,
        "os": os_facts.get("pretty_name"),
        "cpu_model": facts.get("cpu_model"),
        "cpu_count": facts.get("cpu_count"),
        "threads": threads,
        "pinned_cores": list(pinned_cores),
        "gpu_model": gpu.get("name"),
        "gpu_count": len(gpus),
        "gpu_memory_bytes": gpu.get("memory_bytes"),
        "gpu_driver": facts.get("gpu_driver"),
        "cuda": (facts.get("torch") or {}).get("cuda_build"),
        "compute_capability": gpu.get("compute_capability"),
        "libraries": libraries,
        "env": select_env(environ),
        "flags": select_flags(argv),
    }


def build_manifest(
    *,
    run_id: str,
    created_at: str,
    code: Mapping,
    environment: Mapping,
    model: Mapping,
    data: Mapping,
    world_seed: int | None,
    init_seed: int | None,
    order_seed: int | None,
    sample_seed: int | None,
    harness_seed: int,
    decode: Mapping,
    harness: Mapping,
    group: str,
    arm: str,
    budget: Mapping,
    inputs: Mapping[str, str],
    checkpoint: Mapping | None = None,
    order_file_sha256: str | None = None,
    parent_run_id: str | None = None,
    intent: Mapping | None = None,
    product: Mapping | None = None,
    session_budget: Mapping | None = None,
    arm_manifest_sha256: str | None = None,
    diagnostic_input: Mapping | None = None,
    contract_version: str | None = None,
    readout_mode: str | None = None,
    device: str | None = None,
    reproduction: Mapping | None = None,
    thresholds_version: str | None = None,
    branch: Mapping | None = None,
) -> dict:
    """v1 기록을 만들고 검사한다. v1이 더한 선택 인자는 주지 않으면 key를 두지 않는다.

    `code`, `model`, `data`, `decode`의 선택 key는 그 mapping에 넣어 준다.
    """
    manifest = {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "run_id": run_id,
        "parent_run_id": parent_run_id,
        "created_at": created_at,
        "intent": None if intent is None else dict(intent),
        "code": dict(code),
        "environment": dict(environment),
        "model": dict(model),
        "data": dict(data),
        "execution": {
            "seeds": {
                "world_seed": world_seed,
                "init_seed": init_seed,
                "order_seed": order_seed,
                "sample_seed": sample_seed,
                "harness_seed": harness_seed,
            },
            "decode": dict(decode),
            "harness": dict(harness),
            "group": group,
            "arm": arm,
            "checkpoint": None if checkpoint is None else dict(checkpoint),
            "budget": dict(budget),
            "inputs": dict(inputs),
            "order_file_sha256": order_file_sha256,
        },
        "product": None if product is None else dict(product),
    }
    execution = manifest["execution"]
    if session_budget is not None:
        execution["session_budget"] = dict(session_budget)
    if arm_manifest_sha256 is not None:
        execution["arm_manifest_sha256"] = arm_manifest_sha256
    if diagnostic_input is not None:
        execution["diagnostic_input"] = dict(diagnostic_input)
    if contract_version is not None:
        execution["contract_version"] = contract_version
    if readout_mode is not None:
        execution["readout_mode"] = readout_mode
    if device is not None:
        execution["device"] = device
    if reproduction is not None:
        manifest["reproduction"] = dict(reproduction)
    if thresholds_version is not None:
        manifest["thresholds_version"] = thresholds_version
    if branch is not None:
        manifest["branch"] = dict(branch)
    validate_manifest(manifest)
    return manifest


# --- files -----------------------------------------------------------------


def _canonical(record: Mapping) -> bytes:
    text = json.dumps(
        record, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )
    return (text + "\n").encode("utf-8")


def _create_once(path: Path, payload: bytes, mode: int) -> None:
    """내용이 다 쓰인 파일을 한 번에 만든다. 이미 있으면 FileExistsError.

    게시(link)한 뒤의 임시 파일 정리 실패는 삼킨다. 파일은 이미 있으므로 「쓰기 실패」가
    아니다. 게시 전의 오류는 예외다.
    """
    handle, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, mode)
        os.link(temporary, path)
    finally:
        # 정리의 오류가 앞의 오류를 가리거나, 게시한 뒤에 예외를 만들지 않는다.
        with contextlib.suppress(OSError):
            os.unlink(temporary)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def checkpoint_file(path: str | os.PathLike) -> tuple[Path, str]:
    """checkpoint로 받은 파일의 푼 경로와 bytes의 sha256.

    준 자리와 푼 자리가 모두 일반 파일이어야 한다(link와 폴더와 없는 것은 거부한다). 어느 쪽도 정답 폴더의 이름을
    가진 폴더 아래가 아니어야 한다. 자리를 알 수 없어도 거부하고 BAD_REQUEST다. 읽지 못하면 INTERNAL이다. 오류의
    글에는 경로를 싣지 않는다. 파일의 내용이 무엇인지는 보지 않는다.
    """
    try:
        place = real_path(path)
        regular = all(stat.S_ISREG(os.lstat(one).st_mode) for one in (path, place))
    except (OSError, ValueError) as error:
        raise FormatError(f"checkpoint: not a file here ({type(error).__name__})") from None
    if not regular:
        raise FormatError("checkpoint: a regular file, not a link or a folder")
    if ORACLE_DIR in (*Path(path).parts, *place.parts):
        raise FormatError(f"checkpoint: not under a folder named {ORACLE_DIR}")
    try:
        return place, sha256_file(place)
    except OSError as error:
        message = f"checkpoint: the file cannot be read ({type(error).__name__})"
        raise ContractError(INTERNAL, message) from None


def may_exist(path: str | os.PathLike) -> bool:
    """그 이름이 있는가. link를 따라가지 않으므로 대상이 없는 link도 있는 것이다.

    거짓은 없다는 답(FileNotFoundError)을 받은 때뿐이다. 다른 오류면 있는지 알 수 없고, 있는 것으로 본다.
    """
    try:
        os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def write_manifest(run_dir: str | os.PathLike, manifest: Mapping) -> str:
    """실행 전에 `manifest.json`을 쓰고 봉인한다. 파일의 sha256을 돌려준다. v1만 쓴다.

    `DONE`이 있으면 끝난 run이라 쓰지 않는다. 있는지 알 수 없어도 같다.
    """
    validate_manifest(manifest)
    if manifest["schema_version"] != MANIFEST_SCHEMA_VERSION:
        raise ManifestError("manifest: a new record is written as v1")
    run_dir = Path(run_dir)
    if may_exist(run_dir / DONE_NAME):
        raise ManifestError("the run already ended; its manifest cannot be written")
    # 계약의 직렬화는 `_canonical`과 같은 bytes를 내고 긴 정수에도 한도가 없다.
    payload = canon.json_bytes(dict(manifest)) + b"\n"
    _create_once(run_dir / MANIFEST_NAME, payload, 0o444)
    return hashlib.sha256(payload).hexdigest()


def read_manifest(run_dir: str | os.PathLike, expected_sha256: str | None = None) -> dict:
    payload = (Path(run_dir) / MANIFEST_NAME).read_bytes()
    if expected_sha256 is not None and hashlib.sha256(payload).hexdigest() != expected_sha256:
        raise ManifestError("manifest.json does not match its sealed sha256")
    try:
        manifest = canon.parse_json(payload)  # 겹치는 key, NaN을 거부하고 긴 정수를 읽는다
    except FormatError:
        raise ManifestError("manifest.json is not valid JSON") from None
    validate_manifest(manifest)
    return manifest


def validate_done(done: Mapping) -> None:
    _validate(done, jsonschema.Draft202012Validator(DONE_SCHEMA), "DONE")
    if done["status"] != "OK" and not done["reason"]:
        raise ManifestError("DONE: a status other than OK needs a reason")
    if done["status"] == "OK" and done["reason"] is not None:
        raise ManifestError("DONE: OK has no reason")
    # FAILED는 0일 수 있다(신호로 멈춘 명령이 0으로 끝난 경우).
    if done["status"] != "FAILED" and done["exit_code"] != 0:
        raise ManifestError("DONE: OK and INVALID need exit code 0")
    if done["status"] == "OK" and (done["irregular"] or done["irregular_omitted"]):
        raise ManifestError("DONE: OK cannot list entries that were not counted")
    for name in done["outputs"]:
        check_relpath(name)
    for entry in done["irregular"]:
        if entry["path"] is not None:
            check_relpath(entry["path"])
    # 파일 이름은 값 검사를 하지 않는다. 상대 경로 검사를 통과한 것만 들어 있다.
    _check_values(
        {key: value for key, value in done.items() if key not in ("outputs", "irregular")}
    )


def write_done(
    run_dir: str | os.PathLike,
    *,
    run_id: str,
    exit_code: int,
    status: str,
    finished_at: str,
    outputs: Mapping[str, str],
    reason: str | None = None,
    irregular: Sequence[Mapping] = (),
) -> str:
    """끝 표지 `DONE`을 한 번만 쓴다. 파일의 sha256을 돌려준다.

    `irregular`는 `hash_outputs`가 준 전체 목록이다. 앞의 `IRREGULAR_LIMIT`개만 남기고
    나머지는 개수로 적는다.
    """
    done = {
        "schema_version": DONE_SCHEMA_VERSION,
        "run_id": run_id,
        "exit_code": exit_code,
        "status": status,
        "reason": reason,
        "finished_at": finished_at,
        "outputs": dict(outputs),
        "irregular": [dict(entry) for entry in irregular[:IRREGULAR_LIMIT]],
        "irregular_omitted": max(0, len(irregular) - IRREGULAR_LIMIT),
    }
    validate_done(done)
    payload = _canonical(done)
    _create_once(Path(run_dir) / DONE_NAME, payload, 0o644)
    return hashlib.sha256(payload).hexdigest()


def read_done(run_dir: str | os.PathLike) -> dict:
    """`DONE`을 읽는다. 없으면 FileNotFoundError.

    link를 따라가지 않고 일반 파일만 읽는다. 받는 사본의 link는 전송이 지우지 않을 수 있고,
    그 대상은 이 run의 기록이 아니다. 판별과 읽기 사이에 누가 파일을 바꾸는 것은 막지
    않는다(한계).
    """
    path = Path(run_dir) / DONE_NAME
    if not stat.S_ISREG(os.lstat(path).st_mode):
        raise ManifestError("DONE: not a regular file")
    done = json.loads(path.read_bytes())
    validate_done(done)
    return done


def append_event(run_dir: str | os.PathLike, event: str, at: str, **fields: Any) -> None:
    """`events.jsonl`에 한 줄을 덧붙인다."""
    unknown = sorted(set(fields) - set(EVENT_FIELD_ALLOWLIST))
    if unknown:
        raise ManifestError(f"events: fields not in the allow list: {', '.join(unknown)}")
    for name, value in fields.items():
        check = _EVENT_CHECKS.get(name)
        if check is not None and not check.is_valid(value):
            # 값은 싣지 않는다.
            raise ManifestError(f"events: {name} is outside its format")
    record = {"event": event, "at": at, **fields}
    _check_values(record)
    with open(Path(run_dir) / EVENTS_NAME, "ab") as stream:
        stream.write(_canonical(record))


# --- outputs ---------------------------------------------------------------


def hash_outputs(
    results_dir: str | os.PathLike,
    on_error: Callable[[str | None, OSError], None] | None = None,
) -> tuple[dict[str, str], list[dict]]:
    """결과 폴더의 파일별 sha256과, 셀 수 없는 항목의 목록.

    셀 수 없는 항목은 `{"path": 상대 경로, "kind": IRREGULAR_KINDS}`다. symlink(link), 특수
    파일(special), 이름을 그대로 적을 수 없는 것(bad-name, path는 null), 훑거나 읽지 못한
    것(unreadable)이다. 읽지 못한 것은 `on_error(상대 경로, 오류)`로도 알린다. 어느
    것도 조용히 빼지 않는다.
    """
    root = Path(results_dir)
    outputs: dict[str, str] = {}
    irregular: list[dict] = []

    def relative(path: Path) -> str | None:
        try:
            return check_relpath(path.relative_to(root).as_posix())
        except ManifestError:  # 결과 폴더 자체, 나쁜 이름
            return None

    def note(path: str | None, kind: str, error: OSError | None = None) -> None:
        irregular.append({"path": path, "kind": kind})
        if error is not None and on_error is not None:
            on_error(path, error)

    def walk() -> None:
        # 종류는 아래의 lstat에만 묻는다: `os.walk`는 묻지 못한 폴더를 폴더가 아닌 것으로 읽고 지나간다
        folders = [root]
        for folder in folders:
            try:
                with os.scandir(folder) as entries:
                    names = sorted(entry.name for entry in entries)
            except OSError as error:
                note(relative(folder), "unreadable", error)
                continue
            for name in names:
                path = folder / name
                shown = relative(path)
                try:
                    mode = os.lstat(path).st_mode
                    if stat.S_ISDIR(mode):
                        folders.append(path)
                    elif shown is None:
                        note(None, "bad-name")
                    elif stat.S_ISLNK(mode):
                        note(shown, "link")
                    elif not stat.S_ISREG(mode):
                        note(shown, "special")
                    else:
                        outputs[shown] = sha256_file(path)
                except OSError as error:
                    note(shown, "unreadable", error)

    try:
        mode = os.lstat(root).st_mode
    except OSError as error:
        note(None, "unreadable", error)
    else:
        if stat.S_ISDIR(mode):
            walk()
        else:  # 결과 폴더가 link나 파일로 바뀌었다.
            note(None, "link" if stat.S_ISLNK(mode) else "special")
    irregular.sort(key=lambda e: (e["path"] is None, e["path"] or "", e["kind"]))
    return dict(sorted(outputs.items())), irregular


def verify_outputs(results_dir: str | os.PathLike, done: Mapping) -> dict[str, list]:
    """`DONE`의 목록과 실제 파일을 대조한다.

    `DONE`은 자기 목록에 없으므로 닫힌 폴더에서는 `DONE` 자신이 늘 `unexpected`에 나온다. 그것
    하나를 뺀 나머지가 비고 다른 세 목록이 비어야 같다. `irregular`는 지금 결과 폴더에 있는 셀 수
    없는 항목이다(`hash_outputs`의 형식).
    """
    present, irregular = hash_outputs(results_dir)
    listed = done["outputs"]
    return {
        "missing": sorted(set(listed) - set(present)),
        "mismatched": sorted(n for n in set(listed) & set(present) if listed[n] != present[n]),
        "unexpected": sorted(set(present) - set(listed)),
        "irregular": irregular,
    }

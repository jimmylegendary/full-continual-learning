"""run manifest v0, 끝 표지 `DONE`, `events.jsonl`.

`manifest.json`은 실행 전에 한 번 쓰고 봉인한다(sha256을 돌려준다). 봉인 뒤에는 고치지
않는다. 실행 뒤에야 정해지는 종료 시각·종료 상태·출력 hash 목록은 `events.jsonl`과
`DONE`에 둔다(docs/18 §13.4). 만든 시각은 호출하는 쪽이 인자로 준다.

직렬화는 허용 목록 방식이다. JSON Schema가 정한 key만 받고(`additionalProperties: false`),
환경 변수와 명령 인자는 `ENV_ALLOWLIST`, `FLAG_ALLOWLIST`에 있는 것만 고른다. 그 위에
문자열 값을 한 번 더 검사해 절대 경로, IP 주소, 키 모양의 문자열을 거부한다.

대응 표: docs/18 §13.3의 묶음과 docs/21 §7.5의 필드.
구분은 「필수」(v0 필수, 층 S 공통), 「선택」, 「뒤 단위」(뒤 단위가 채움),
「다른 산출물」(DONE, events, 저장 상태 manifest, 비공개 장부)이다.

| 필드 | 구분 | 저장 위치 |
|---|---|---|
| run ID | 필수 | manifest.run_id |
| 상위 run ID(재개·재실행) | 선택 | manifest.parent_run_id |
| 만든 시각(UTC) | 필수 | manifest.created_at |
| 시작 시각(UTC) | 다른 산출물 | events.jsonl start.at |
| 종료 시각(UTC) | 다른 산출물 | DONE.finished_at, events.jsonl end.at |
| 의도: 가설 id, 판정 기준 봉인 id | 선택 | manifest.intent |
| 코드 commit | 필수 | manifest.code.commit |
| dirty 여부와 diff hash | 필수 | manifest.code.dirty, code.diff_sha256 |
| 동기화한 코드의 내용 hash | 선택 | manifest.code.content_sha256 |
| lock 파일 hash | 필수 | manifest.environment.lock_sha256 |
| CPU 모델, 논리 CPU 수, OS | 필수(OS는 선택) | manifest.environment.cpu_model, cpu_count, os |
| 스레드 수와 고정 코어 | 필수 | manifest.environment.threads, pinned_cores |
| GPU 모델·메모리·driver·CUDA·compute capability | 필수(CPU는 null) | manifest.environment.gpu_* , cuda |
| PyTorch·transformers 등 라이브러리 버전 | 필수 | manifest.environment.libraries |
| flag와 환경 변수 | 필수(허용 목록만) | manifest.environment.flags, env |
| 모델 id, revision, 파일 hash, dtype, 양자화 | 필수 | manifest.model |
| tokenizer hash, chat template hash | 필수 | manifest.model |
| special token 표(KS-03) | 선택 | manifest.model.special_tokens |
| 제품과 버전, 요청 모델·effort, 인증 방식(층 R) | 선택 | manifest.product |
| 도구 목록, 옵션 목록, 설정 폴더 hash(층 R) | 선택 | manifest.product |
| 작업 디렉터리 파일 목록 hash, 지시문·schema hash(층 R) | 선택 | manifest.product |
| 빈 호출 기준 o, canary id(층 R) | 선택 | manifest.product |
| 응답한 모델(층 R, 실행 뒤에 안다) | 뒤 단위 | metrics.jsonl, events.jsonl |
| 구독 한도 사용률의 전후(층 R) | 다른 산출물 | 저장소 밖의 비공개 장부(manifest에 넣지 않는다) |
| 생성기 판, 세계 hash, 분할 id | 필수 | manifest.data |
| 문항 부분집합 id | 선택 | manifest.data.question_subset_id |
| 봉인 manifest hash | 선택(split이 sealed면 필수) | manifest.data.seal_manifest_sha256 |
| seed 다섯(world, init, order, sample, harness) | 필수 | manifest.execution.seeds |
| decode 설정 | 필수 | manifest.execution.decode |
| harness 설정: batch 구성, 질문 batch, 조각 묶음, served W | 필수 | manifest.execution.harness |
| 군 id, arm id | 필수 | manifest.execution.group, arm |
| checkpoint id와 hash | 선택 | manifest.execution.checkpoint |
| 예산(token, step, wall, FLOPs) | 필수(값은 null 가능) | manifest.execution.budget |
| 입력 파일 hash 목록 | 필수 | manifest.execution.inputs |
| 순서 파일 hash | 선택 | manifest.execution.order_file_sha256 |
| 출력 파일 hash 목록 | 다른 산출물 | DONE.outputs |
| 종료 상태(OK, INVALID, FAILED)와 이유 | 다른 산출물 | DONE.status, DONE.reason |
| host 상태: load average, PSI, MemAvailable | 다른 산출물 | events.jsonl host |
| host 상태: GPU clock과 온도 요약 | 뒤 단위 | events.jsonl host |
| OL-1 checkpoint id·hash(P1) | 뒤 단위 | manifest.execution.checkpoint에 들어갈 자리 |
| 재현 수준 태그, 판정 임계의 버전(P1) | 뒤 단위 | manifest(schema 판을 올린다) |
| store 설정, Sleep 설정, 쓰기 증강 단계(P1) | 뒤 단위 | manifest(schema 판을 올린다) |
| 예산 두 축의 값(P1) | 뒤 단위 | manifest.execution.budget 확장 |
| bundle: artifact_id, parent_versions, weights, key 등(§7.5) | 다른 산출물 | 저장 상태 manifest |

v0의 필수 필드는 층 S 공통이다. 층 R의 `product`는 선택이고, 층 R만의 run(로컬 모델
필드가 없는 run)은 뒤 단위가 schema에 더한다.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import Any

import jsonschema

MANIFEST_SCHEMA_VERSION = "fcl.run-manifest/v0"
DONE_SCHEMA_VERSION = "fcl.done/v0"
MANIFEST_NAME = "manifest.json"
DONE_NAME = "DONE"
EVENTS_NAME = "events.jsonl"
STATUSES = ("OK", "FAILED", "INVALID")

# KS-05: 결정성에 닿는 환경 변수만 이름과 값을 남긴다.
ENV_ALLOWLIST = (
    "PYTHONHASHSEED",
    "CUBLAS_WORKSPACE_CONFIG",
    "OMP_NUM_THREADS",
    "MKL_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
    "TOKENIZERS_PARALLELISM",
    "HF_HUB_OFFLINE",
    "TRANSFORMERS_OFFLINE",
    "PYTHONDONTWRITEBYTECODE",
)
# 실험 설정을 정하는 flag만 남긴다. 접속 정보·state·키를 받는 flag는 목록에 없다.
VALUE_FLAG_ALLOWLIST = (
    "--group",
    "--base",
    "--arm",
    "--suite",
    "--layer",
    "--worlds",
    "--volume",
    "--task-types",
    "--session-mode",
    "--kind",
)
BOOL_FLAG_ALLOWLIST = ("--trace",)
LIBRARY_ALLOWLIST = ("python", "torch", "transformers", "safetensors")
EVENT_FIELD_ALLOWLIST = (
    "pid",
    "exit_code",
    "status",
    "reason",
    "code_commit",
    "code_content_sha256",
    "host",
)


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

_PRODUCT = _object(
    {},
    {
        "name": {"enum": ["claude", "codex", "agy"]},
        "version": _NAME,
        "requested_model": _NAME,
        "effort": _NAME,
        "auth_method": {"enum": ["subscription", "api_key"]},
        "tools": {"type": "array", "items": _NAME},
        "options": {"type": "array", "items": _NAME},
        "settings_sha256": _SHA256,
        "workdir_files_sha256": _SHA256,
        "instructions_sha256": _SHA256,
        "output_schema_sha256": _SHA256,
        "empty_call_input_tokens": _COUNT,
        "canary_id": _ID,
    },
)

MANIFEST_SCHEMA = _object(
    {
        "schema_version": {"const": MANIFEST_SCHEMA_VERSION},
        "run_id": _ID,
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
                    "properties": {name: _TEXT for name in ENV_ALLOWLIST},
                },
                "flags": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        **{name: _TEXT for name in VALUE_FLAG_ALLOWLIST},
                        **{name: {"type": "boolean"} for name in BOOL_FLAG_ALLOWLIST},
                    },
                },
            },
            {"os": _nullable(_NAME)},
        ),
        "model": _object(
            {
                "id": _NAME,
                "revision": _COMMIT,
                "files": {**_HASH_MAP, "minProperties": 1},
                "tokenizer_sha256": _SHA256,
                "chat_template_sha256": _nullable(_SHA256),
                "dtype": _NAME,
                "quantization": _nullable(_NAME),
            },
            {"special_tokens": {"type": "object", "additionalProperties": _COUNT}},
        ),
        "data": _object(
            {
                "generator_version": _NAME,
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
                        "strategy": _NAME,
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
                        "batch_composition": _nullable(_TEXT),
                        "question_batch": _nullable(_POSITIVE),
                        "piece_group_size": _nullable(_POSITIVE),
                    }
                ),
                "group": _ID,
                "arm": _ID,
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
        "parent_run_id": _nullable(_ID),
        "intent": _nullable(
            _object({"hypothesis_id": _nullable(_ID), "seal_id": _nullable(_ID)})
        ),
        "product": _nullable(_PRODUCT),
    },
)

DONE_SCHEMA = _object(
    {
        "schema_version": {"const": DONE_SCHEMA_VERSION},
        "run_id": _ID,
        "exit_code": _INT,
        "status": {"enum": list(STATUSES)},
        "reason": _nullable(_TEXT),
        "finished_at": _UTC,
        "outputs": _HASH_MAP,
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
    """run 폴더 안의 상대 경로인지 확인한다."""
    parts = path.split("/")
    if (
        not path
        or "\\" in path
        or _CONTROL.search(path)
        or PurePosixPath(path).is_absolute()
        or any(part in ("", ".", "..") for part in parts)
    ):
        raise ManifestError("file list keys must be plain relative paths")
    return path


def _validate(record: Mapping, schema: dict, what: str) -> None:
    validator = jsonschema.Draft202012Validator(schema)
    error = jsonschema.exceptions.best_match(validator.iter_errors(record))
    if error is not None:
        where = "/".join(str(part) for part in error.absolute_path) or "<root>"
        # error.message는 거부한 값을 그대로 실을 수 있어 규칙 이름만 남긴다.
        raise ManifestError(f"{what}: {where} violates '{error.validator}'")


def validate_manifest(manifest: Mapping) -> None:
    _validate(manifest, MANIFEST_SCHEMA, "manifest")
    seeds = manifest["execution"]["seeds"]
    for name, value in seeds.items():
        if value is not None and type(value) is not int:
            raise ManifestError(f"manifest: seed {name} must be an int")
    code = manifest["code"]
    if code["dirty"] != (code["diff_sha256"] is not None):
        raise ManifestError("manifest: diff_sha256 is set exactly when the tree is dirty")
    data = manifest["data"]
    if data["split_id"] == "sealed" and data["seal_manifest_sha256"] is None:
        raise ManifestError("manifest: a sealed split needs the seal manifest hash")
    for name in manifest["model"]["files"]:
        check_relpath(name)
    for name in manifest["execution"]["inputs"]:
        check_relpath(name)
    _check_values(manifest)


# --- builders --------------------------------------------------------------


def select_env(environ: Mapping[str, str]) -> dict[str, str]:
    return {name: environ[name] for name in ENV_ALLOWLIST if name in environ}


def select_flags(argv: Sequence[str]) -> dict[str, str | bool]:
    """명령 인자에서 허용 목록의 flag만 고른다. 위치 인자와 다른 flag는 버린다."""
    selected: dict[str, str | bool] = {}
    for index, token in enumerate(argv):
        if token == "--":
            break
        name, equals, value = token.partition("=")
        if name in BOOL_FLAG_ALLOWLIST and not equals:
            selected[name] = True
        elif name in VALUE_FLAG_ALLOWLIST:
            if equals:
                selected[name] = value
            elif index + 1 < len(argv) and not argv[index + 1].startswith("--"):
                selected[name] = argv[index + 1]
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
        "libraries": {name: facts["libraries"].get(name) for name in LIBRARY_ALLOWLIST},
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
    world_seed: int,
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
) -> dict:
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
    validate_manifest(manifest)
    return manifest


# --- files -----------------------------------------------------------------


def _canonical(record: Mapping) -> bytes:
    text = json.dumps(
        record, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )
    return (text + "\n").encode("utf-8")


def _create_once(path: Path, payload: bytes, mode: int) -> None:
    """내용이 다 쓰인 파일을 한 번에 만든다. 이미 있으면 FileExistsError."""
    handle, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, mode)
        os.link(temporary, path)
    finally:
        os.unlink(temporary)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def write_manifest(run_dir: str | os.PathLike, manifest: Mapping) -> str:
    """실행 전에 `manifest.json`을 쓰고 봉인한다. 파일의 sha256을 돌려준다."""
    validate_manifest(manifest)
    run_dir = Path(run_dir)
    if (run_dir / DONE_NAME).exists():
        raise ManifestError("the run already ended; its manifest cannot be written")
    payload = _canonical(manifest)
    _create_once(run_dir / MANIFEST_NAME, payload, 0o444)
    return hashlib.sha256(payload).hexdigest()


def read_manifest(run_dir: str | os.PathLike, expected_sha256: str | None = None) -> dict:
    payload = (Path(run_dir) / MANIFEST_NAME).read_bytes()
    if expected_sha256 is not None and hashlib.sha256(payload).hexdigest() != expected_sha256:
        raise ManifestError("manifest.json does not match its sealed sha256")
    manifest = json.loads(payload)
    validate_manifest(manifest)
    return manifest


def validate_done(done: Mapping) -> None:
    _validate(done, DONE_SCHEMA, "DONE")
    if done["status"] != "OK" and not done["reason"]:
        raise ManifestError("DONE: a status other than OK needs a reason")
    for name in done["outputs"]:
        check_relpath(name)
    _check_values({key: value for key, value in done.items() if key != "outputs"})


def write_done(
    run_dir: str | os.PathLike,
    *,
    run_id: str,
    exit_code: int,
    status: str,
    finished_at: str,
    outputs: Mapping[str, str],
    reason: str | None = None,
) -> str:
    """끝 표지 `DONE`을 한 번만 쓴다. 파일의 sha256을 돌려준다."""
    done = {
        "schema_version": DONE_SCHEMA_VERSION,
        "run_id": run_id,
        "exit_code": exit_code,
        "status": status,
        "reason": reason,
        "finished_at": finished_at,
        "outputs": dict(outputs),
    }
    validate_done(done)
    payload = _canonical(done)
    _create_once(Path(run_dir) / DONE_NAME, payload, 0o644)
    return hashlib.sha256(payload).hexdigest()


def read_done(run_dir: str | os.PathLike) -> dict:
    done = json.loads((Path(run_dir) / DONE_NAME).read_bytes())
    validate_done(done)
    return done


def append_event(run_dir: str | os.PathLike, event: str, at: str, **fields: Any) -> None:
    """`events.jsonl`에 한 줄을 덧붙인다."""
    unknown = sorted(set(fields) - set(EVENT_FIELD_ALLOWLIST))
    if unknown:
        raise ManifestError(f"events: fields not in the allow list: {', '.join(unknown)}")
    record = {"event": event, "at": at, **fields}
    _check_values(record)
    with open(Path(run_dir) / EVENTS_NAME, "ab") as stream:
        stream.write(_canonical(record))


# --- outputs ---------------------------------------------------------------


def hash_outputs(results_dir: str | os.PathLike) -> tuple[dict[str, str], list[str]]:
    """결과 폴더의 파일별 sha256과, 셀 수 없는 항목(symlink, 특수 파일, 나쁜 이름)."""
    root = Path(results_dir)
    outputs: dict[str, str] = {}
    irregular: list[str] = []
    for directory, subdirectories, files in os.walk(root):
        for name in sorted(subdirectories + files):
            path = Path(directory) / name
            if path.is_dir() and not path.is_symlink():
                continue
            relative = path.relative_to(root).as_posix()
            try:
                check_relpath(relative)
            except ManifestError:
                irregular.append(relative)
                continue
            if path.is_symlink() or not path.is_file():
                irregular.append(relative)
                continue
            outputs[relative] = sha256_file(path)
    return dict(sorted(outputs.items())), sorted(irregular)


def verify_outputs(results_dir: str | os.PathLike, done: Mapping) -> dict[str, list[str]]:
    """`DONE`의 목록과 실제 파일을 대조한다. 네 목록이 모두 비어야 같다."""
    present, irregular = hash_outputs(results_dir)
    listed = done["outputs"]
    return {
        "missing": sorted(set(listed) - set(present)),
        "mismatched": sorted(n for n in set(listed) & set(present) if listed[n] != present[n]),
        "unexpected": sorted(set(present) - set(listed)),
        "irregular": irregular,
    }

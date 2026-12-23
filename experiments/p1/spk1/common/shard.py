"""shard: 재개와 채점의 단위. 폴더의 모양은 runtime의 run 폴더와 같다.

    <run 폴더>/<shard id>/
      manifest.json      실행 전에 쓰고 봉인한다(fcl.runtime.manifest)
      events.jsonl       시작과 끝
      DONE               끝 표지. outputs는 results/ 아래 파일의 sha256이다
      results/
        config.json      shard의 설정(설정 hash는 이 파일의 sha256)
        manifest.sha256  write_manifest가 돌려준 값. DONE의 목록에 들게 한다
        ...              body가 쓰는 출력

「끝난 shard」는 DONE의 status가 OK이고, verify_outputs의 네 목록이 모두 비어 있고,
manifest.json이 봉인한 sha256과 runtime의 검사에 맞고, config.json의 sha256이 manifest의
`execution.inputs`에 적힌 값과 같은 것이다. 하나라도 어긋나면 끝난 것으로 세지 않는다.

재개의 규칙: 끝난 shard의 복사(`copy_finished`)는 같은 인스턴스 안에서만 한다.
인스턴스가 바뀌면 다시 계산하지 않고 host의 채점이 여러 run 폴더의 shard를 모아
읽는다(`collect`). 복사하는 함수는 같은 인스턴스인지 볼 수 없으므로 run 폴더를 경로가
아니라 한 결과 폴더 안의 이름으로만 받는다.

설정(`config`)은 호출하는 쪽이 준다. 시각처럼 실행마다 달라지는 값을 넣으면 끝난 shard를
다시 쓸 수 없다. 반드시 있는 key:

- `settings_sha256`: 실행 설정 파일의 sha256. `collect`는 이 값이 다른 run을 섞지 않는다.
- `model`: manifest의 model 묶음에서 `quantization`을 뺀 것.
- `world_sha256`(일반 글 shard에서는 일반 글 파일의 sha256), `generator_version`
- `served_context_w`, `stop_token_ids`

고를 수 있는 key: `question_batch`(보조 생성의 묶음 크기, 기본 1), `criteria_sha256`
(criteria.md의 sha256. manifest의 `seal_id`가 된다), `inputs`(상대 경로와 sha256).
그 밖의 key(쓰기 설정, 가지 설정, 재현 수준, 무작위 초기화 여부 등)는 그대로 적는다.
`shard_id`, `code_sha256`(코드 경로의 내용 hash), `world_seed`, `note`는 이 모듈이 넣는다.

문서가 비워 둔 것과 여기서 정한 것: 다시 도는 shard의 옛 폴더는 `<shard id>.aborted-<n>`
으로 남긴다. 작업 트리가 깨끗하지 않은 것은 manifest의 `code.dirty`에 적기만 한다(거부할지는
실행기가 정한다). 한 run 폴더를 두 프로세스가 함께 돌리는 것은 막지 않는다.
"""

from __future__ import annotations

import functools
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

from experiments.p1.spk1.common import codehash, ids
from experiments.p1.spk1.common.rows import MAX_NEW_TOKENS, create_once
from fcl.runtime import manifest as runtime
from fcl.runtime.facts import collect_facts, host_state, utc_now
from fcl.runtime.remote.codecheck import read_record

REPO_ROOT = codehash.REPO_ROOT
RESULTS_NAME = "results"
CONFIG_NAME = "config.json"
SEAL_NAME = "manifest.sha256"
HYPOTHESIS_ID = "SPK-1"
GENERAL_TEXT_SPLIT = "general-text"

ARM_BY_KIND = {
    "write": ("hope", "hope-nosleep"),
    "control": ("transformer", "base"),
    "general-text": ("transformer", "base"),
}
"""shard 종류 -> manifest의 (execution.group, execution.arm). 대응은 이 표 한 곳에만 있다.

SPK-1의 가지는 학습된 checkpoint를 쓰는 docs/21의 그 arm이 아니다. 결과 표와 보고에서
SPK-1의 값을 그 arm의 값이라고 부르지 않는다.

등록된 arm 목록에서 가장 가까운 이름을 빌린 것이다. 쓰기 shard의 `hope`·`hope-nosleep`은
HOPE의 빠른 수준의 재구성(Sleep 0, README.md 6.4절)이고, 대조 shard(base와 ctx)와 빈 가지의
일반 글 shard는 `transformer`·`base`다(ctx의 답이 들어 있다는 것은 config.json에 적는다).
"""
_NOTES = {
    "write": "쓴 가지의 결과. manifest의 arm 이름은 빌린 것이고 docs/21의 그 arm이 아니다",
    "control": "빈 가지의 base와 ctx의 답",
    "general-text": (
        "빈 가지의 일반 글. 세계가 없어 data.world_sha256은 일반 글 파일의 sha256이고 "
        "world_seed는 0이다"
    ),
}
_RESERVED = ("shard_id", "code_sha256", "world_seed", "note")
_REQUIRED = (
    "settings_sha256",
    "model",
    "world_sha256",
    "generator_version",
    "served_context_w",
    "stop_token_ids",
)
_MODEL_KEYS = ("id", "revision", "files", "tokenizer_sha256", "chat_template_sha256", "dtype")
_SHA256 = re.compile(r"[0-9a-f]{64}")


class ShardError(Exception):
    """shard를 돌리거나 모을 수 없다."""


class ShardInvalid(Exception):
    """body가 낸다. DONE의 status는 INVALID이고 글은 이유가 된다."""


@dataclass(frozen=True)
class Outcome:
    shard_id: str
    path: Path
    status: str
    reason: str | None
    skipped: bool  # 앞에 끝난 것이 있어 body를 돌리지 않았다


# --- folders -------------------------------------------------------------------


def check_output_root(root: str | os.PathLike, code_root: str | os.PathLike = REPO_ROOT) -> Path:
    """결과를 쓸 폴더의 실제 경로. git 작업 트리나 코드 폴더 안이면 거부한다."""
    resolved = Path(root).resolve()
    code = Path(code_root).resolve()
    if resolved == code or code in resolved.parents:
        raise ShardError("results are not written inside the code folder")
    if any(os.path.lexists(folder / ".git") for folder in (resolved, *resolved.parents)):
        raise ShardError("results are not written inside a git work tree")
    return resolved


def _is_shard_name(name: str) -> bool:
    try:
        ids.parse_shard_id(name)
    except ValueError:
        return False
    return True


def _set_aside(folder: Path) -> Path:
    """지우지 않고 이름을 바꿔 남긴다."""
    number = 1
    while os.path.lexists(target := folder.with_name(f"{folder.name}.aborted-{number}")):
        number += 1
    os.rename(folder, target)
    return target


# --- configuration and manifest ------------------------------------------------


def _canonical(record: Mapping) -> bytes:
    text = json.dumps(
        record, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )
    return (text + "\n").encode("utf-8")


def _hex(value, what: str) -> str:
    if not isinstance(value, str) or not _SHA256.fullmatch(value):
        raise ShardError(f"config: {what} must be a sha256")
    return value


def full_config(shard_id: str, config: Mapping, code_sha256: str) -> bytes:
    """config.json의 bytes. 같은 설정이면 같은 bytes다."""
    shard = ids.parse_shard_id(shard_id)
    reserved = sorted(set(config) & set(_RESERVED))
    missing = sorted(set(_REQUIRED) - set(config))
    if reserved or missing:
        raise ShardError(f"config: missing {missing}, set by the shard itself {reserved}")
    for name in ("settings_sha256", "world_sha256"):
        _hex(config[name], name)
    if config.get("criteria_sha256") is not None:
        _hex(config["criteria_sha256"], "criteria_sha256")
    model = config["model"]
    if not isinstance(model, Mapping) or set(model) != set(_MODEL_KEYS):
        raise ShardError(f"config: model has exactly {_MODEL_KEYS}")
    if CONFIG_NAME in config.get("inputs", {}):
        raise ShardError("config: inputs cannot name config.json")
    record = {
        **config,
        "shard_id": shard_id,
        "code_sha256": code_sha256,
        "world_seed": 0 if shard.world is None else ids.parse_world_id(shard.world).seed,
        "note": _NOTES[shard.kind],
    }
    try:
        return _canonical(record)
    except (TypeError, ValueError) as error:
        raise ShardError(f"config is not plain finite JSON: {error}") from None


def _code_identity(code_root: Path) -> tuple[dict, str]:
    """(manifest의 code 묶음, 코드 경로의 내용 hash)."""
    content = codehash.code_sha256(code_root)
    if os.path.lexists(code_root / ".git"):
        commit = codehash.git(code_root, "rev-parse", "HEAD").decode("ascii").strip()
        status = codehash.git(code_root, "status", "--porcelain", "-z", "--untracked-files=all")
        diff = None
        if status:
            patch = codehash.git(code_root, "diff", "HEAD", "--binary", "--no-ext-diff")
            diff = hashlib.sha256(status + patch).hexdigest()
        return {"commit": commit, "dirty": bool(status), "diff_sha256": diff}, content
    record = read_record(code_root)
    code = {
        "commit": record["commit"],
        "dirty": False,
        "diff_sha256": None,
        "content_sha256": record["content_sha256"],
    }
    return code, content


@functools.lru_cache(maxsize=1)
def _facts() -> dict:
    return collect_facts()


def _environment(code_root: Path, group: str, arm: str) -> dict:
    facts = _facts()
    import torch  # collect_facts가 이미 올렸다

    affinity = sorted(os.sched_getaffinity(0))
    return runtime.environment_record(
        facts=facts,
        lock_sha256=runtime.sha256_file(code_root / "uv.lock"),
        environ=os.environ,
        # 실행기의 argv를 그대로 넘기지 않는다. runtime이 아는 flag만 새로 만든다.
        argv=["--group", group, "--arm", arm],
        threads=torch.get_num_threads(),
        pinned_cores=affinity if len(affinity) < (os.cpu_count() or 0) else (),
    )


def _manifest(shard_id: str, config: bytes, code: dict, code_root: Path) -> dict:
    shard = ids.parse_shard_id(shard_id)
    record = json.loads(config)
    group, arm = ARM_BY_KIND[shard.kind]
    if shard.world is None:
        split, seed, init_seed, order_seed, harness_seed = GENERAL_TEXT_SPLIT, 0, None, None, 0
    else:
        world = ids.parse_world_id(shard.world)
        split, seed = world.split, world.seed
        # toy_world_spec.md 8절의 seed 표.
        init_seed = 100 if split == "cal" else seed - 2000
        order_seed, harness_seed = seed + 10000, seed + 20000
    criteria = record.get("criteria_sha256")
    return runtime.build_manifest(
        run_id=shard_id,
        created_at=utc_now(),
        code=code,
        environment=_environment(code_root, group, arm),
        model={**record["model"], "quantization": None},
        data={
            "generator_version": record["generator_version"],
            "world_sha256": record["world_sha256"],
            "split_id": split,
            "question_subset_id": None,
            "seal_manifest_sha256": None,
        },
        world_seed=seed,
        init_seed=init_seed,
        order_seed=order_seed,
        sample_seed=None,
        harness_seed=harness_seed,
        decode={
            "strategy": "greedy",
            "temperature": 0,
            "top_k": None,
            "max_new_tokens": MAX_NEW_TOKENS,
            "stop_token_ids": record["stop_token_ids"],
        },
        harness={
            "served_context_w": record["served_context_w"],
            "batch_composition": "question-id-order",
            "question_batch": record.get("question_batch", 1),
            "piece_group_size": None,
        },
        group=group,
        arm=arm,
        budget={"tokens": None, "steps": None, "wall_seconds": None, "flops": None},
        inputs={CONFIG_NAME: hashlib.sha256(config).hexdigest(), **record.get("inputs", {})},
        intent={
            "hypothesis_id": HYPOTHESIS_ID,
            "seal_id": None if criteria is None else f"criteria-{criteria[:16]}",
        },
    )


# --- finished ------------------------------------------------------------------


def shard_problems(folder: str | os.PathLike, shard_id: str | None = None) -> list[str]:
    """끝난 shard면 빈 목록, 아니면 까닭. `shard_id`의 기본은 폴더 이름이다."""
    folder = Path(folder)
    shard_id = folder.name if shard_id is None else shard_id
    if not _is_shard_name(shard_id):
        return ["not a shard id"]
    if folder.is_symlink() or not folder.is_dir():
        return ["not a shard folder"]
    try:
        done = runtime.read_done(folder)
    except FileNotFoundError:
        return ["no DONE"]
    except (runtime.ManifestError, ValueError, OSError):
        return ["DONE is unreadable"]
    if done["run_id"] != shard_id:
        return ["DONE belongs to another shard"]
    if done["status"] != "OK":
        return [f"DONE status is {done['status']}: {done['reason']}"]
    results = folder / RESULTS_NAME
    if results.is_symlink() or not results.is_dir():
        return ["no results folder"]
    differences = runtime.verify_outputs(results, done)
    problems = [f"results {name}: {found[:5]}" for name, found in differences.items() if found]
    problems += [
        f"DONE does not list {name}"
        for name in (CONFIG_NAME, SEAL_NAME)
        if name not in done["outputs"]
    ]
    if problems:
        return problems
    path = folder / runtime.MANIFEST_NAME
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return ["manifest.json is not a regular file"]
        sealed = (results / SEAL_NAME).read_text(encoding="utf-8").strip()
        record = runtime.read_manifest(folder, sealed)
    except (runtime.ManifestError, ValueError, OSError):
        return ["manifest.json is missing, not the sealed one, or fails the runtime checks"]
    if record["run_id"] != shard_id:
        return ["manifest.json belongs to another shard"]
    if record["execution"]["inputs"].get(CONFIG_NAME) != done["outputs"][CONFIG_NAME]:
        return ["config.json is not the configuration the manifest names"]
    return []


def finished(
    root: str | os.PathLike,
    shard_id: str,
    config: Mapping | None = None,
    *,
    code_root: str | os.PathLike = REPO_ROOT,
) -> bool:
    """끝난 shard인가. `config`를 주면 그 설정(과 지금 코드)으로 끝난 것인가."""
    folder = Path(root) / shard_id
    if shard_problems(folder):
        return False
    if config is None:
        return True
    expected = full_config(shard_id, config, codehash.code_sha256(code_root))
    return (folder / RESULTS_NAME / CONFIG_NAME).read_bytes() == expected


# --- run -----------------------------------------------------------------------


def _close(folder: Path, status: str, reason: str | None, recorded: Mapping[str, str]):
    """end 사건과 DONE을 쓴다. 쓴 (status, reason)을 돌려준다."""
    outputs, irregular = runtime.hash_outputs(folder / RESULTS_NAME)
    if status == "OK":
        if irregular:
            status, reason = "INVALID", "results contain entries that cannot be counted"
        elif any(outputs.get(name) != digest for name, digest in recorded.items()):
            status, reason = "INVALID", "config.json or manifest.sha256 changed while running"
    exit_code = 1 if status == "FAILED" else 0
    reason = None if reason is None else reason[:500]
    fields = {"exit_code": exit_code, "status": status}
    try:
        runtime.append_event(
            folder, "end", utc_now(), reason=reason, host=host_state(), **fields
        )
    except runtime.ManifestError:  # 이유에 경로 같은 것이 섞였다. 까닭 없이 죽지 않는다.
        reason = "the reason was withheld by the value check"
        runtime.append_event(
            folder, "end", utc_now(), reason=reason, host=host_state(), **fields
        )
    runtime.write_done(
        folder,
        run_id=folder.name,
        finished_at=utc_now(),
        outputs=outputs,
        irregular=irregular,
        reason=reason,
        **fields,
    )
    return status, reason


def run_shard(
    root: str | os.PathLike,
    shard_id: str,
    config: Mapping,
    body: Callable[[Path], None],
    *,
    code_root: str | os.PathLike = REPO_ROOT,
) -> Outcome:
    """`body(results 폴더)`를 shard 하나로 돌린다.

    같은 설정으로 끝난 shard가 있으면 건너뛰고, 다른 설정으로 끝난 것이 있으면 ShardError다.
    끝나지 않은 폴더는 이름을 바꿔 남기고 다시 돈다. body가 `ShardInvalid`를 내면 INVALID로
    닫고 돌려준다. 그 밖의 예외는 FAILED로 닫은 뒤 그대로 낸다.
    """
    ids.parse_shard_id(shard_id)
    code_root = Path(code_root)
    root = check_output_root(root, code_root)
    code, content = _code_identity(code_root)
    payload = full_config(shard_id, config, content)
    folder = root / shard_id
    if os.path.lexists(folder):
        if not shard_problems(folder):
            if (folder / RESULTS_NAME / CONFIG_NAME).read_bytes() != payload:
                raise ShardError(
                    f"{folder} finished with another configuration or code; not overwriting"
                )
            return Outcome(shard_id, folder, "OK", None, skipped=True)
        _set_aside(folder)
    # 폴더를 만들기 전에 manifest를 만든다. 형식에 맞지 않는 설정은 흔적을 남기지 않는다.
    record = _manifest(shard_id, payload, code, code_root)
    root.mkdir(parents=True, exist_ok=True)
    folder.mkdir()
    results = folder / RESULTS_NAME
    results.mkdir()
    create_once(results / CONFIG_NAME, payload)
    sealed = runtime.write_manifest(folder, record)
    create_once(results / SEAL_NAME, f"{sealed}\n".encode("ascii"))
    runtime.append_event(
        folder, "start", utc_now(), pid=os.getpid(), code_commit=code["commit"],
        host=host_state(),
    )
    recorded = {name: runtime.sha256_file(results / name) for name in (CONFIG_NAME, SEAL_NAME)}
    try:
        body(results)
    except ShardInvalid as error:
        status, reason = _close(folder, "INVALID", str(error) or "invalid", recorded)
    except BaseException as error:
        _close(folder, "FAILED", f"the body raised {type(error).__name__}", recorded)
        raise
    else:
        status, reason = _close(folder, "OK", None, recorded)
    return Outcome(shard_id, folder, status, reason, skipped=False)


# --- copy ----------------------------------------------------------------------


def _files(folder: Path) -> dict[str, str]:
    """폴더 아래 모든 일반 파일의 sha256. link나 특수 파일이 있으면 OSError."""

    def fail(error: OSError) -> None:
        raise error

    hashes = {}
    for directory, subdirectories, files in os.walk(folder, onerror=fail):
        for name in subdirectories + files:
            path = Path(directory) / name
            mode = os.lstat(path).st_mode
            if stat.S_ISDIR(mode):
                continue
            if not stat.S_ISREG(mode):
                raise OSError(f"not a regular file: {name}")
            hashes[path.relative_to(folder).as_posix()] = runtime.sha256_file(path)
    return hashes


def _copy_tree(source: Path, target: Path) -> None:
    """link 없이 내용을 복사한다."""
    for name in os.listdir(source):
        path = source / name
        mode = os.lstat(path).st_mode
        if stat.S_ISDIR(mode):
            (target / name).mkdir()
            _copy_tree(path, target / name)
        elif stat.S_ISREG(mode):
            shutil.copyfile(path, target / name)
            os.chmod(target / name, stat.S_IMODE(mode))
        else:
            raise OSError(f"not a regular file: {name}")


@dataclass
class CopyReport:
    copied: list[str] = field(default_factory=list)
    present: list[str] = field(default_factory=list)  # 이미 끝난 것이 있었다
    refused: dict[str, list[str]] = field(default_factory=dict)


def copy_finished(
    results_dir: str | os.PathLike,
    previous: str,
    run: str,
    *,
    subdir: str = "",
    shard_ids: Iterable[str] | None = None,
    code_root: str | os.PathLike = REPO_ROOT,
) -> CopyReport:
    """앞 run에서 끝난 shard를 지금 run으로 복사한다.

    두 run 폴더는 `results_dir/<run 이름>/<subdir>`이다. 이름에는 `/`를 쓸 수 없으므로
    같은 결과 폴더 밖은 가리킬 수 없다. 끝난 shard만 복사하고, 복사본의 파일 hash가 하나라도
    다르거나 끝난 shard가 아니면 두지 않는다.
    """
    for name in (previous, run):
        if not runtime.is_run_id(name):
            raise ShardError(f"not a run name: {name!r}")
    if previous == run:
        raise ShardError("the previous run is the current run")
    if subdir:
        try:
            runtime.check_relpath(subdir)
        except runtime.ManifestError as error:
            raise ShardError(f"not a folder inside a run: {subdir!r}") from error
    base = Path(results_dir).resolve()
    source, destination = base / previous / subdir, base / run / subdir
    for path in (source, destination):
        if path.resolve() != path:
            raise ShardError("a run folder is not reached through a link")
    if not source.is_dir():
        raise ShardError("there is no previous run folder")
    destination = check_output_root(destination, code_root)
    destination.mkdir(parents=True, exist_ok=True)

    report = CopyReport()
    wanted = None if shard_ids is None else set(shard_ids)
    names = sorted(name for name in os.listdir(source) if _is_shard_name(name))
    for name in sorted((wanted or set()) - set(names)):
        report.refused[name] = ["not in the previous run"]
    for name in names:
        if wanted is not None and name not in wanted:
            continue
        problems = shard_problems(source / name)
        if problems:
            report.refused[name] = problems
            continue
        target = destination / name
        if os.path.lexists(target):
            if not shard_problems(target):
                report.present.append(name)
                continue
            _set_aside(target)
        staging = Path(tempfile.mkdtemp(prefix=".copy-", dir=destination))
        try:
            staging.chmod(stat.S_IMODE((source / name).stat().st_mode))
            _copy_tree(source / name, staging)
            if _files(source / name) != _files(staging):
                report.refused[name] = ["the copy differs from the source"]
            elif problems := shard_problems(staging, name):
                report.refused[name] = problems
            else:
                os.rename(staging, target)
                report.copied.append(name)
        except OSError as error:
            report.refused[name] = [f"cannot copy: {error.strerror or error}"]
        finally:
            if os.path.lexists(staging):
                shutil.rmtree(staging)
    return report


# --- collect -------------------------------------------------------------------


class Key(NamedTuple):
    """(기반, 세계, 설정). 설정은 shard의 종류, k, η다."""

    base: str
    world: str | None
    kind: str
    k: int | None
    eta: float | None


@dataclass(frozen=True)
class Record:
    shard_id: str
    path: Path
    config: dict
    manifest: dict


@dataclass(frozen=True)
class Unfinished:
    shard_id: str
    path: Path
    problems: list[str]


@dataclass
class Collection:
    finished: dict[Key, Record] = field(default_factory=dict)
    unfinished: list[Unfinished] = field(default_factory=list)


def collect(run_folders: Iterable[str | os.PathLike]) -> Collection:
    """여러 run 폴더의 shard를 모은다.

    shard마다 자기 DONE과 manifest를 대조한다. 같은 shard id가 둘 다 끝났으면 고르지 않고,
    코드 경로의 내용 hash나 설정 hash가 서로 다른 shard가 섞이면 ShardError다. 끝나지 않은
    것은 까닭과 함께 `unfinished`에 둔다. 이름을 바꿔 남긴 옛 폴더는 읽지 않는다.
    """
    collection = Collection()
    for folder in dict.fromkeys(Path(item).resolve() for item in run_folders):
        if not folder.is_dir():
            raise ShardError(f"not a run folder: {folder}")
        for name in sorted(os.listdir(folder)):
            if not _is_shard_name(name):
                continue
            path = folder / name
            problems = shard_problems(path)
            if problems:
                collection.unfinished.append(Unfinished(name, path, problems))
                continue
            shard = ids.parse_shard_id(name)
            key = Key(shard.base, shard.world, shard.kind, shard.k, shard.eta)
            if key in collection.finished:
                raise ShardError(
                    f"{name} is finished twice, not choosing: "
                    f"{collection.finished[key].path} and {path}"
                )
            results = path / RESULTS_NAME
            collection.finished[key] = Record(
                shard_id=name,
                path=path,
                config=json.loads((results / CONFIG_NAME).read_bytes()),
                manifest=runtime.read_manifest(path),
            )
    for field_name, label in (("code_sha256", "code"), ("settings_sha256", "settings")):
        found = {}
        for record in collection.finished.values():
            found.setdefault(record.config.get(field_name), record.path)
        if len(found) > 1:
            folders = " and ".join(str(path) for path in list(found.values())[:2])
            raise ShardError(f"shards of different {label} hashes are mixed: {folders}")
    return collection

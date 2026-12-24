"""bootstrap: 코드 동기화, uv와 의존 설치, 환경 사실, 모델 받기."""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from fcl.runtime.manifest import ManifestError, check_relpath, sha256_file
from fcl.runtime.remote.codecheck import (
    SYNC_JSON,
    SYNC_SCHEMA_VERSION,
    SYNC_SUMS,
    VARIANTS,
    content_sha256,
)
from fcl.runtime.remote.connection import (
    Connection,
    RemoteError,
    Runner,
    UsageError,
    enter_root,
    run_step,
)
from fcl.runtime.remote.models import parse_model_spec

FILE_LIST = "files.from0"
# 마지막으로 끝까지 성공한 bootstrap의 표지. run은 이것이 없으면 시작하지 않는다.
READY_MARKER = "ready.json"
DEFAULT_UV_VERSION = "0.10.2"
_UV_VERSION = re.compile(r"\d+\.\d+\.\d+")


@dataclass(frozen=True)
class Source:
    """보내는 쪽의 깨끗한 HEAD."""

    root: Path
    commit: str
    files: dict[str, str]
    links: dict[str, str]

    @property
    def content_sha256(self) -> str:
        return content_sha256(self.files, self.links)


def _git(repo: Path, *arguments: str) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(repo), *arguments],
            capture_output=True, text=True, check=False,
        )
    except OSError as error:
        raise RemoteError(f"git could not run: {error.strerror}") from None
    if result.returncode != 0:
        raise RemoteError("git failed: " + result.stderr.strip())
    return result.stdout


def read_source(repo: str | os.PathLike) -> Source:
    """HEAD commit과 추적 파일의 hash. 작업 트리가 깨끗하지 않으면 거부한다(KS-02)."""
    root = Path(_git(Path(repo), "rev-parse", "--show-toplevel").rstrip("\n"))
    commit = _git(root, "rev-parse", "HEAD").strip()
    dirty = _git(root, "status", "--porcelain", "--untracked-files=all")
    if dirty:
        count = len(dirty.splitlines())
        raise RemoteError(f"working tree is not clean ({count} entries); commit first")
    files: dict[str, str] = {}
    links: dict[str, str] = {}
    for entry in _git(root, "ls-files", "-s", "-z").split("\0"):
        if not entry:
            continue
        meta, path = entry.split("\t", 1)
        mode = meta.split()[0]
        try:
            check_relpath(path)
        except ManifestError:
            raise RemoteError(f"unsupported tracked file name: {path!r}") from None
        if mode == "160000":
            raise RemoteError(f"submodules are not supported: {path}")
        if mode == "120000":
            links[path] = os.readlink(root / path)
        else:
            files[path] = sha256_file(root / path)
    return Source(root=root, commit=commit, files=files, links=links)


def write_stage(source: Source, stage: Path) -> None:
    """동기화에 쓰는 파일(파일 목록, SYNC.json, SYNC.sha256)을 임시 폴더에 쓴다."""
    record = {
        "schema_version": SYNC_SCHEMA_VERSION,
        "commit": source.commit,
        "content_sha256": source.content_sha256,
        "files": source.files,
        "links": source.links,
    }
    (stage / SYNC_JSON).write_text(
        json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    sums = "".join(f"{source.files[p]}  {p}\n" for p in sorted(source.files))
    (stage / SYNC_SUMS).write_text(sums, encoding="utf-8")
    names = sorted([*source.files, *source.links])
    (stage / FILE_LIST).write_bytes(b"".join(n.encode("utf-8") + b"\0" for n in names))


def _script_prepare(connection: Connection, commit: str) -> str:
    base = shlex.quote(connection.remote_dir)
    code = f"{base}/code/{commit}"
    return (
        "set -eu\n"
        # 여기부터 끝까지 성공하기 전에는 run이 시작되면 안 된다.
        f"rm -f {base}/{READY_MARKER}\n"
        'for tool in rsync curl; do\n'
        '  if ! command -v "$tool" >/dev/null 2>&1; then\n'
        '    if [ "$(id -u)" = 0 ]; then as_root=""; else as_root="sudo -n"; fi\n'
        "    $as_root apt-get update -qq && $as_root apt-get install -y -qq \"$tool\"\n"
        "  fi\n"
        "done\n"
        f"mkdir -p {base}/code {base}/code-old {base}/runs {base}/models\n"
        # rsync는 남는 파일을 지우지 않는다. 같은 commit의 옛 폴더는 옮겨 두고 새로 받는다.
        f"if [ -e {code} ] || [ -L {code} ]; then\n"
        f"  old=$(mktemp -d {base}/code-old/{commit}.XXXXXX)\n"
        f'  mv {code} "$old/"\n'
        "fi\n"
        f"mkdir {code}\n"
    )


def _script_verify(connection: Connection, commit: str) -> str:
    return enter_root(connection) + (
        f'cd "$root/code/{commit}"\n'
        f"sha256sum --quiet -c {SYNC_SUMS}\n"
    )


def _script_install_uv(connection: Connection, version: str) -> str:
    pattern = shlex.quote("^uv " + version.replace(".", "\\.") + "( |$)")
    return enter_root(connection) + (
        f'if ! "$root/uv/uv" --version 2>/dev/null | grep -Eq {pattern}; then\n'
        f'  curl -LsSf https://astral.sh/uv/{version}/install.sh -o "$root/uv-install.sh"\n'
        '  env UV_UNMANAGED_INSTALL="$root/uv" sh "$root/uv-install.sh"\n'
        "fi\n"
        '"$root/uv/uv" --version\n'
    )


def _script_sync(connection: Connection, commit: str, variant: str) -> str:
    return enter_root(connection) + (
        'export UV_CACHE_DIR="$root/cache/uv" UV_PYTHON_INSTALL_DIR="$root/python"\n'
        'export UV_PROJECT_ENVIRONMENT="$root/venv" PYTHONDONTWRITEBYTECODE=1\n'
        f'cd "$root/code/{commit}"\n'
        f'"$root/uv/uv" sync --locked --extra {variant}\n'
    )


def _in_code(commit: str, command: str, extra_env: str = "") -> str:
    return (
        f'cd "$root/code/{commit}"\n'
        f'{extra_env}PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$root/code/{commit}" '
        f'"$root/venv/bin/python" -m {command}\n'
    )


def _script_facts(connection: Connection, commit: str, variant: str) -> str:
    require = " --require-cuda" if variant == "cu128" else ""
    command = f'fcl.runtime.facts --out "$root/env.json"{require}'
    return enter_root(connection) + _in_code(commit, command)


def _script_models(
    connection: Connection, commit: str, models: list[str], patterns: list[str]
) -> str:
    arguments = [item for spec in models for item in ("--model", spec)]
    arguments += [item for pattern in patterns for item in ("--pattern", pattern)]
    command = f'fcl.runtime.remote.models --out-dir "$root/models" {shlex.join(arguments)}'
    return enter_root(connection) + _in_code(commit, command, 'HF_HOME="$root/hf" ')


def _script_activate(connection: Connection, commit: str, variant: str) -> str:
    """코드 폴더를 대조한 뒤에 `current`와 성공 표지를 남긴다."""
    check = f'fcl.runtime.remote.codecheck --code-dir "$root/code/{commit}"'
    marker = f'"$root/{READY_MARKER}'
    return enter_root(connection) + _in_code(commit, check) + (
        f'ln -sfn "$root/code/{commit}" "$root/current"\n'
        'finished=$(date -u +%Y-%m-%dT%H:%M:%SZ)\n'
        'printf \'{"commit": "%s", "variant": "%s", "finished_at": "%s"}\\n\' \\\n'
        f'  {commit} {variant} "$finished" > {marker}.tmp"\n'
        f'mv {marker}.tmp" {marker}"\n'
    )


def plan_bootstrap(
    connection: Connection,
    source: Source,
    stage: Path,
    *,
    variant: str,
    models: list[str],
    patterns: list[str],
    uv_version: str,
    results_dir: Path | None,
) -> list[tuple[str, list[str]]]:
    """이름 붙은 ssh·rsync 인자 목록. 앞 단계가 실패하면 뒤 단계를 돌리지 않는다."""
    if variant not in VARIANTS:
        raise UsageError("variant: choose cpu or cu128")
    if not _UV_VERSION.fullmatch(uv_version):
        raise UsageError("uv version: use MAJOR.MINOR.PATCH")
    for spec in models:
        parse_model_spec(spec)

    commit = source.commit
    code = f"code/{commit}/"
    steps = [
        ("prepare", connection.ssh(_script_prepare(connection, commit))),
        (
            "sync tracked files",
            connection.rsync(
                "-lptz", "--from0", f"--files-from={stage / FILE_LIST}",
                f"{source.root}/", connection.remote_path(code),
            ),
        ),
        (
            "sync record",
            connection.rsync(
                "-tz", str(stage / SYNC_JSON), str(stage / SYNC_SUMS),
                connection.remote_path(code),
            ),
        ),
        ("verify synced files", connection.ssh(_script_verify(connection, commit))),
        ("install uv", connection.ssh(_script_install_uv(connection, uv_version))),
        ("uv sync", connection.ssh(_script_sync(connection, commit, variant))),
        ("environment facts", connection.ssh(_script_facts(connection, commit, variant))),
    ]
    if models:
        script = _script_models(connection, commit, models, patterns)
        steps.append(("download models", connection.ssh(script)))
    if results_dir is not None:
        local = f"{results_dir / 'bootstrap' / commit}/"
        steps.append(
            (
                "copy facts back",
                connection.rsync(
                    "-rtz",
                    connection.remote_path("env.json"),
                    connection.remote_path(code + SYNC_JSON),
                    connection.remote_path("models"),
                    local,
                ),
            )
        )
    activate = _script_activate(connection, commit, variant)
    steps.append(("activate", connection.ssh(activate)))  # 늘 마지막 단계다.
    return steps


def bootstrap(
    connection: Connection,
    runner: Runner,
    *,
    repo: str | os.PathLike,
    variant: str,
    models: list[str],
    patterns: list[str],
    uv_version: str = DEFAULT_UV_VERSION,
    results_dir: Path | None = None,
) -> tuple[Source, list[dict]]:
    """보낸 코드와, 단계마다 걸린 초(`{"name", "seconds"}`)를 돌려준다.

    시간은 보내는 쪽의 단조 시계로 잰다. 단계가 끝나는 대로 그 단계의 줄에 적으므로 도중에
    실패해도 그때까지의 시간과 실패한 단계의 시간이 출력에 남는다.
    """
    source = read_source(repo)  # 깨끗하지 않으면 원격에 닿기 전에 끝난다.
    timings = []
    with tempfile.TemporaryDirectory(prefix="fcl-sync-") as temporary:
        stage = Path(temporary)
        write_stage(source, stage)
        steps = plan_bootstrap(
            connection, source, stage, variant=variant, models=models,
            patterns=patterns, uv_version=uv_version, results_dir=results_dir,
        )
        if results_dir is not None:
            (results_dir / "bootstrap" / source.commit).mkdir(parents=True, exist_ok=True)
        for name, argv in steps:
            print(f"[bootstrap] {name}", flush=True)
            began = time.monotonic()
            outcome = "failed after"
            try:
                run_step(runner, argv, name)
                outcome = "done in"
            finally:
                seconds = round(time.monotonic() - began, 3)
                print(f"[bootstrap] {name}: {outcome} {seconds:.3f} s", flush=True)
            timings.append({"name": name, "seconds": seconds})
    return source, timings

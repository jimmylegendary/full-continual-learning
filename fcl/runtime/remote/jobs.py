"""보내는 쪽의 run, status, fetch."""

from __future__ import annotations

import os
import shlex
import sys
from collections.abc import Sequence
from pathlib import Path

from fcl.runtime.manifest import (
    ManifestError,
    check_relpath,
    read_done,
    verify_outputs,
)
from fcl.runtime.remote.bootstrap import READY_MARKER
from fcl.runtime.remote.connection import (
    Connection,
    RemoteError,
    Runner,
    UsageError,
    check_run_id,
    enter_root,
    run_step,
)

# 받는 중인 사본을 두는 폴더. 점으로 시작하므로 어떤 run id와도 겹치지 않는다.
PARTIAL_DIR = ".partial"


def launch_script(
    connection: Connection, run_id: str, command: list[str], expect: Sequence[str] = ()
) -> str:
    """run 폴더를 만들고 명령을 분리 프로세스로 띄운 뒤 pid 파일을 출력하는 원격 script.

    bootstrap이 끝까지 성공한 코드가 기록 그대로일 때만 띄운다.
    """
    check_run_id(run_id)
    if not command:
        raise UsageError("run needs a command after --")
    for path in expect:
        try:
            check_relpath(path)
        except ManifestError:
            raise UsageError(
                "--expect: use a plain relative path inside the results folder"
            ) from None
    # `=` 꼴이라 `-`로 시작하는 이름도 옵션으로 읽히지 않는다.
    expected = "".join(f" {shlex.quote('--expect=' + path)}" for path in expect)
    return enter_root(connection) + (
        f'marker="$root/{READY_MARKER}"\n'
        'if [ ! -f "$marker" ]; then\n'
        '  echo "no finished bootstrap on this instance: run bootstrap first" >&2\n'
        "  exit 1\n"
        "fi\n"
        'code=$(cd "$root/current" && pwd -P)\n'
        f'run="$root/runs/{run_id}"\n'
        'cd "$code"\n'
        'PYTHONPATH="$code" PYTHONDONTWRITEBYTECODE=1 \\\n'
        '  "$root/venv/bin/python" -m fcl.runtime.remote.codecheck \\\n'
        '  --code-dir "$code" --marker "$marker"\n'
        'mkdir "$run"\n'
        'mkdir "$run/results"\n'
        'env PYTHONPATH="$code" PYTHONDONTWRITEBYTECODE=1 HF_HOME="$root/hf" \\\n'
        "  HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \\\n"
        '  VIRTUAL_ENV="$root/venv" PATH="$root/venv/bin:$PATH" \\\n'
        '  setsid nohup "$root/venv/bin/python" -m fcl.runtime.remote.job run \\\n'
        f'  --run-dir "$run" --run-id {run_id}{expected} -- {shlex.join(command)} \\\n'
        '  < /dev/null > "$run/log.txt" 2>&1 &\n'
        "tries=0\n"
        'while [ ! -s "$run/pid" ] && [ "$tries" -lt 300 ]; do\n'
        "  sleep 0.1\n"
        "  tries=$((tries + 1))\n"
        "done\n"
        'cat "$run/pid"\n'
    )


def status_script(connection: Connection, run_id: str, tail: int) -> str:
    check_run_id(run_id)
    return enter_root(connection) + (
        'PYTHONPATH="$root/current" PYTHONDONTWRITEBYTECODE=1 \\\n'
        '  "$root/venv/bin/python" -m fcl.runtime.remote.job status \\\n'
        f'  --run-dir "$root/runs/{run_id}" --tail {int(tail)}\n'
    )


def launch(
    connection: Connection,
    runner: Runner,
    run_id: str,
    command: list[str],
    expect: Sequence[str] = (),
) -> int:
    argv = connection.ssh(launch_script(connection, run_id, command, expect))
    result = run_step(runner, argv, "run", capture=True)
    lines = result.stdout.strip().splitlines()
    fields = lines[-1].split() if lines else []
    # pid 파일의 한 줄: PID와 그 프로세스의 시작 시각.
    if len(fields) != 2 or not all(field.isdigit() for field in fields):
        raise RemoteError("run: the remote job did not report its PID")
    return int(fields[0])


def status(connection: Connection, runner: Runner, run_id: str, tail: int) -> str:
    argv = connection.ssh(status_script(connection, run_id, tail))
    return run_step(runner, argv, "status", capture=True).stdout


def check_fetched(run_dir: Path, run_id: str) -> dict:
    """받은 run 폴더를 `DONE`과 대조한다.

    `copy_ok`는 사본이 `DONE`의 목록과 같다는 뜻뿐이다. 실행의 종료 상태는 `run_status`다.
    `irregular`는 실행 때 목록에 넣지 못해 `DONE`에 적힌 항목(받아 오지 못했을 수 있다),
    `copy_irregular`는 받은 사본에 있는 셀 수 없는 항목이다.
    """
    report: dict = {"run_id": run_id, "copy_ok": False, "run_status": None}
    try:
        done = read_done(run_dir)  # link는 따라가지 않고 일반 파일만 읽는다.
    except FileNotFoundError:
        return {**report, "problem": "no DONE marker (the run has not finished)"}
    except (ManifestError, ValueError, OSError):
        return {**report, "problem": "DONE is unreadable, malformed or not a regular file"}
    if done["run_id"] != run_id:
        return {**report, "problem": "DONE belongs to another run"}
    report["run_status"] = done["status"]
    for key in ("exit_code", "reason", "irregular", "irregular_omitted"):
        report[key] = done[key]
    report["files"] = len(done["outputs"])
    results = run_dir / "results"
    if results.is_symlink() or not results.is_dir():
        return {**report, "problem": "results folder is missing"}
    differences = verify_outputs(results, done)
    differences["copy_irregular"] = differences.pop("irregular")
    report.update(differences)
    report["copy_ok"] = not any(differences.values())
    return report


def fetch_argv(connection: Connection, run_id: str, partial: Path) -> list[str]:
    return connection.rsync(
        # -l을 주지 않아 원격의 link는 내려오지 않는다. --delete는 `partial` 안에서만 지운다.
        # --checksum: 크기와 수정 시각이 같아도 내용이 다르면 받는다. 인스턴스를 다시 만들고
        # 같은 run id를 쓰면 `partial`에 남은 옛 파일이 새 파일과 크기·시각까지 같을 수 있다.
        # 내용이 같은 파일은 다시 보내지 않으므로 이어받기는 그대로다.
        "-rtz", "--checksum", "--delete",
        connection.remote_path(f"runs/{check_run_id(run_id)}/"),
        f"{partial}/",
    )


def _not_a_folder(path: Path) -> bool:
    """무언가 있는데 폴더가 아니다(link는 가리키는 곳을 따라가지 않는다)."""
    return os.path.lexists(path) and (path.is_symlink() or not path.is_dir())


def fetch(connection: Connection, runner: Runner, run_id: str, results_dir: Path) -> dict:
    """`<results_dir>/.partial/<run_id>`로 받아 대조가 끝난 것만 `<run_id>`로 옮긴다."""
    final = results_dir / check_run_id(run_id)
    staging = results_dir / PARTIAL_DIR
    partial = staging / run_id
    for path in (staging, partial, final):
        if _not_a_folder(path):
            raise RemoteError(f"fetch: {path} exists and is not a folder; not following it")
    if final.exists():
        raise RemoteError("fetch: this run is already in the results folder; not overwriting")
    try:
        partial.mkdir(parents=True, exist_ok=True)  # 앞서 받다 만 것은 이어 받는다.
    except OSError as error:
        raise RemoteError(f"fetch: cannot make the receiving folder: {error.strerror}") from None
    # rsync의 출력은 stderr로 돌린다. stdout에는 JSON 보고만 나간다.
    result = run_step(runner, fetch_argv(connection, run_id, partial), "fetch", capture=True)
    print(f"{result.stdout or ''}{result.stderr or ''}", end="", file=sys.stderr)
    report = check_fetched(partial, run_id)
    if report["copy_ok"]:
        partial.rename(final)
    report["path"] = str(final if report["copy_ok"] else partial)
    return report

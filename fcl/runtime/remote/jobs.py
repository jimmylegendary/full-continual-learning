"""보내는 쪽의 run, status, fetch."""

from __future__ import annotations

import shlex
from pathlib import Path

from fcl.runtime.manifest import DONE_NAME, ManifestError, read_done, verify_outputs
from fcl.runtime.remote.connection import (
    Connection,
    RemoteError,
    Runner,
    UsageError,
    check_run_id,
    enter_root,
    run_step,
)

PARTIAL_SUFFIX = ".partial"


def launch_script(connection: Connection, run_id: str, command: list[str]) -> str:
    """run 폴더를 만들고 명령을 분리 프로세스로 띄운 뒤 pid 파일을 출력하는 원격 script."""
    check_run_id(run_id)
    if not command:
        raise UsageError("run needs a command after --")
    return enter_root(connection) + (
        'code=$(cd "$root/current" && pwd -P)\n'
        f'run="$root/runs/{run_id}"\n'
        'cd "$code"\n'
        "sha256sum --quiet -c SYNC.sha256\n"
        'mkdir "$run"\n'
        'mkdir "$run/results"\n'
        'env PYTHONPATH="$code" PYTHONDONTWRITEBYTECODE=1 HF_HOME="$root/hf" \\\n'
        "  HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \\\n"
        '  VIRTUAL_ENV="$root/venv" PATH="$root/venv/bin:$PATH" \\\n'
        '  setsid nohup "$root/venv/bin/python" -m fcl.runtime.remote.job run \\\n'
        f'  --run-dir "$run" --run-id {run_id} -- {shlex.join(command)} \\\n'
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


def launch(connection: Connection, runner: Runner, run_id: str, command: list[str]) -> int:
    argv = connection.ssh(launch_script(connection, run_id, command))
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
    """받은 run 폴더를 `DONE`과 대조한다. `ok`가 아니면 회수 실패다."""
    report: dict = {"run_id": run_id, "ok": False}
    if not (run_dir / DONE_NAME).is_file():
        return {**report, "problem": "no DONE marker (the run has not finished)"}
    try:
        done = read_done(run_dir)
    except (ManifestError, ValueError):
        return {**report, "problem": "DONE is unreadable or malformed"}
    if done["run_id"] != run_id:
        return {**report, "problem": "DONE belongs to another run"}
    results = run_dir / "results"
    if results.is_symlink() or not results.is_dir():
        return {**report, "problem": "results folder is missing"}
    differences = verify_outputs(results, done)
    report.update(differences)
    for key in ("exit_code", "status", "reason"):
        report[key] = done[key]
    report["files"] = len(done["outputs"])
    report["ok"] = not any(differences.values())
    return report


def fetch_argv(connection: Connection, run_id: str, partial: Path) -> list[str]:
    return connection.rsync(
        # -l을 주지 않아 원격의 link는 내려오지 않는다. --delete는 `.partial` 안에서만 지운다.
        "-rtz", "--delete",
        connection.remote_path(f"runs/{check_run_id(run_id)}/"),
        f"{partial}/",
    )


def fetch(connection: Connection, runner: Runner, run_id: str, results_dir: Path) -> dict:
    """`<results_dir>/<run_id>.partial`로 받아 대조가 끝난 것만 `<run_id>`로 옮긴다."""
    final = results_dir / check_run_id(run_id)
    partial = results_dir / (run_id + PARTIAL_SUFFIX)
    if final.exists():
        raise RemoteError("fetch: this run is already in the results folder; not overwriting")
    partial.mkdir(parents=True, exist_ok=True)
    run_step(runner, fetch_argv(connection, run_id, partial), "fetch")
    report = check_fetched(partial, run_id)
    if report["ok"]:
        partial.rename(final)
    report["path"] = str(final if report["ok"] else partial)
    return report

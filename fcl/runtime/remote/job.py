"""인스턴스에서 도는 부분: 명령을 감싸 돌려 PID, 기록, `DONE`을 남기고 상태를 조회한다.

`run`은 `setsid nohup`으로 띄운 분리 프로세스다. 명령의 출력은 이 프로세스의 stdout을
이어받아 `log.txt`에 쌓인다. 명령은 결과를 `$FCL_RESULTS_DIR`에 쓴다.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

from fcl.runtime.facts import host_state, utc_now
from fcl.runtime.manifest import (
    DONE_NAME,
    append_event,
    hash_outputs,
    read_done,
    write_done,
)

PID_NAME = "pid"
LOG_NAME = "log.txt"
RESULTS_NAME = "results"
_MODULE = "fcl.runtime.remote.job"


def _code_facts(code_dir: Path) -> dict[str, str]:
    """bootstrap이 남긴 SYNC.json에서 이 run의 코드 commit과 내용 hash를 읽는다."""
    try:
        record = json.loads((code_dir / "SYNC.json").read_text(encoding="utf-8"))
        return {
            "code_commit": record["commit"],
            "code_content_sha256": record["content_sha256"],
        }
    except (OSError, ValueError, KeyError):
        return {}


def run_job(run_dir: Path, run_id: str, command: list[str]) -> int:
    run_dir = run_dir.resolve()
    results = run_dir / RESULTS_NAME
    results.mkdir(exist_ok=True)

    received: list[int] = []
    child: subprocess.Popen | None = None

    def forward(signum, frame) -> None:
        received.append(signum)
        if child is not None:
            child.send_signal(signum)

    signal.signal(signal.SIGTERM, forward)
    signal.signal(signal.SIGINT, forward)

    temporary = run_dir / (PID_NAME + ".tmp")
    temporary.write_text(f"{os.getpid()}\n")
    os.replace(temporary, run_dir / PID_NAME)
    append_event(
        run_dir, "start", utc_now(), pid=os.getpid(), host=host_state(),
        **_code_facts(Path.cwd()),
    )

    environment = {**os.environ, "FCL_RUN_DIR": str(run_dir), "FCL_RESULTS_DIR": str(results)}
    try:
        child = subprocess.Popen(command, env=environment, stdin=subprocess.DEVNULL)
    except OSError as error:
        print(f"command could not be started: {error.strerror}", file=sys.stderr)
        exit_code = 127
    else:
        if received:  # 시작하는 사이에 온 중지 신호를 놓치지 않는다.
            child.send_signal(received[0])
        exit_code = child.wait()

    outputs, irregular = hash_outputs(results)
    if received:
        status, reason = "FAILED", f"terminated by signal {received[0]}"
    elif child is None:
        status, reason = "FAILED", "command could not be started"
    elif exit_code != 0:
        status, reason = "FAILED", f"exit code {exit_code}"
    elif irregular:
        status, reason = "INVALID", "results contain links, special files or bad names"
    else:
        status, reason = "OK", None

    finished_at = utc_now()
    append_event(
        run_dir, "end", finished_at, exit_code=exit_code, status=status, reason=reason,
        host=host_state(),
    )
    write_done(
        run_dir, run_id=run_id, exit_code=exit_code, status=status, reason=reason,
        finished_at=finished_at, outputs=outputs,
    )
    return 0 if status == "OK" else 1


def _is_running(pid: int) -> bool:
    try:
        command_line = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return False
    return _MODULE.encode() in command_line


def _tail(path: Path, lines: int) -> list[str]:
    if lines <= 0 or not path.is_file():
        return []
    with open(path, "rb") as stream:
        stream.seek(max(0, path.stat().st_size - 65536))
        return stream.read().decode("utf-8", errors="replace").splitlines()[-lines:]


def job_status(run_dir: Path, tail: int) -> dict:
    """state: missing, running, done, lost(프로세스는 없고 DONE도 없다)."""
    status: dict = {"run_id": run_dir.name}
    if not run_dir.is_dir():
        return {**status, "state": "missing"}
    try:
        status["pid"] = int((run_dir / PID_NAME).read_text())
    except (OSError, ValueError):
        status["pid"] = None
    running = status["pid"] is not None and _is_running(status["pid"])
    if (run_dir / DONE_NAME).exists():
        done = read_done(run_dir)
        status["state"] = "done"
        for key in ("exit_code", "status", "reason", "finished_at"):
            status[key] = done[key]
        status["outputs"] = len(done["outputs"])
    else:
        status["state"] = "running" if running else "lost"
    status["log_tail"] = _tail(run_dir / LOG_NAME, tail)
    return status


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=f"python -m {_MODULE}")
    commands = parser.add_subparsers(dest="action", required=True)
    run = commands.add_parser("run")
    run.add_argument("--run-dir", required=True, type=Path)
    run.add_argument("--run-id", required=True)
    run.add_argument("command", nargs=argparse.REMAINDER)
    status = commands.add_parser("status")
    status.add_argument("--run-dir", required=True, type=Path)
    status.add_argument("--tail", type=int, default=20)
    options = parser.parse_args(argv)
    if options.action == "status":
        print(json.dumps(job_status(options.run_dir, options.tail), indent=2))
        return 0
    command = options.command[1:] if options.command[:1] == ["--"] else options.command
    if not command:
        parser.error("run needs a command after --")
    return run_job(options.run_dir, options.run_id, command)


if __name__ == "__main__":
    sys.exit(main())

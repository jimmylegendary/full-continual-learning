"""인스턴스에서 도는 부분: 명령을 감싸 돌려 PID, 기록, `DONE`을 남기고 상태를 조회한다.

`run`은 `setsid nohup`으로 띄운 분리 프로세스다. 명령의 출력은 이 프로세스의 stdout을
이어받아 `log.txt`에 쌓인다. 명령은 결과를 `$FCL_RESULTS_DIR`에 쓴다. 인스턴스를 지우면
디스크가 사라지므로 `DONE`은 거짓이어도, 없어도 안 된다.

수명의 단위: 명령은 새 세션과 그 첫 프로세스 그룹에서 띄운다. 세션에 남은 프로세스가
없어야 끝난 것이다. 자손이 `timeout`이나 job control처럼 새 그룹을 만들어도 세션에
남으므로 함께 세고, 신호는 세션의 모든 그룹에 보낸다.

- 감싸개가 SIGTERM이나 SIGINT를 받으면 전달하고, `--grace-seconds`(기본 10초) 뒤에도
  남아 있으면 SIGKILL을 보낸다. 상태는 FAILED다.
- 주 명령이 끝났는데 남은 프로세스가 있으면 `--linger-seconds`(기본 30초)까지 스스로
  끝나기를 기다린다. 그 뒤에는 SIGTERM, 유예 뒤 SIGKILL로 끝내고 OK로 닫지 않는다.
- 결과의 hash와 `DONE`은 남은 프로세스가 없어진 뒤에 만든다.
- 시작 이벤트 뒤에는 어떤 예외가 나도 명령을 끝내고 FAILED인 `DONE`을 남긴다.

한계:

- 스스로 새 세션(`setsid`)을 만든 자손은 잡지 못한다. 신호가 가지 않고 기다리지도
  않으며, `DONE`이 쓰인 뒤에도 결과를 바꿀 수 있다. 명령을 `setsid`로 시작해도 그렇다.
- SIGKILL로도 끝나지 않는 프로세스(커널에서 멈춘 것)는 `KILL_WAIT_SECONDS`만 기다리고
  OK가 아닌 `DONE`을 남긴다.
- 감싸개가 SIGKILL로 죽거나 디스크에 쓸 수 없으면 `DONE`이 없다(상태 `lost`).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import signal
import subprocess
import sys
import time
import traceback
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

from fcl.runtime.facts import host_state, utc_now
from fcl.runtime.manifest import (
    DONE_NAME,
    IRREGULAR_KINDS,
    ManifestError,
    append_event,
    check_relpath,
    hash_outputs,
    is_run_id,
    read_done,
    write_done,
)

PID_NAME = "pid"
LOG_NAME = "log.txt"
RESULTS_NAME = "results"
DEFAULT_GRACE_SECONDS = 10.0
DEFAULT_LINGER_SECONDS = 30.0
KILL_WAIT_SECONDS = 30.0  # SIGKILL 뒤에 이 시간이 지나도 남아 있으면 더 기다리지 않는다.
_POLL_SECONDS = 0.05
_MODULE = "fcl.runtime.remote.job"
_STOP_SIGNALS = (signal.SIGTERM, signal.SIGINT)
_LEFTOVER_REASON = "processes were still running after the command ended and were terminated"
_SURVIVOR_REASON = "processes did not end after SIGKILL"


# --- processes -------------------------------------------------------------


class _Process(NamedTuple):
    pid: int
    state: str
    pgrp: int
    session: int
    threads: int
    starttime: int

    @property
    def alive(self) -> bool:
        # zombie는 일을 하지 않는다. 다만 주 thread만 끝난 프로세스는 thread가 더 있다.
        return self.state not in ("Z", "X") or self.threads > 1


def _read_process(pid: int) -> _Process | None:
    try:
        data = Path(f"/proc/{pid}/stat").read_bytes()
        fields = data.rpartition(b")")[2].split()  # 이름에 빈칸·괄호가 있을 수 있다.
        return _Process(
            pid, fields[0].decode("ascii"), int(fields[2]), int(fields[3]),
            int(fields[17]), int(fields[19]),
        )
    except (OSError, IndexError, ValueError):
        return None


def _session_members(session: int) -> list[_Process]:
    """세션에 살아 있는 프로세스."""
    members = []
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:  # 모든 stat을 읽지 않게 system call 하나로 먼저 거른다.
            if os.getsid(int(name)) != session:
                continue
        except ProcessLookupError:
            continue
        except OSError:
            pass  # 알 수 없으면 stat을 읽어 본다.
        process = _read_process(int(name))
        if process is not None and process.session == session and process.alive:
            members.append(process)
    return members


def _signal_session(session: int, members: Sequence[_Process], signum: int) -> None:
    """세션의 모든 프로세스 그룹에 신호를 보낸다. 첫 그룹의 번호는 세션 번호다."""
    for group in {session, *(member.pgrp for member in members)}:
        try:
            os.killpg(group, signum)
        except ProcessLookupError:
            pass
        except OSError as error:
            print(f"cannot signal a process group: {error.strerror}", file=sys.stderr)


class _Ending(NamedTuple):
    exit_code: int
    waited_seconds: float  # 명령이 끝난 뒤 남은 프로세스를 기다린 시간
    terminated: int  # 감싸개가 스스로 끝낸 프로세스 수
    leftovers: bool  # 명령이 끝나고 기다린 뒤에도 남아서 끝냈다
    survivors: bool  # SIGKILL 뒤에도 남았다


def _supervise(
    child: subprocess.Popen, received: list[int], grace: float, linger: float
) -> _Ending:
    """명령과 그 세션의 프로세스가 모두 없어질 때까지 지킨다. `received`는 받은 신호다."""
    session = child.pid
    forwarded = 0
    ended_at = kill_at = give_up_at = None
    terminated: set[int] = set()
    leftovers = survivors = False
    while True:
        now = time.monotonic()
        exit_code = child.poll()
        members: list[_Process] | None = None  # 필요할 때만 /proc을 훑는다.
        if exit_code is not None:
            ended_at = now if ended_at is None else ended_at
            members = _session_members(session)
            if not members:
                break
        if len(received) > forwarded:
            members = _session_members(session) if members is None else members
            for signum in received[forwarded:]:
                _signal_session(session, members, signum)
            forwarded = len(received)
            kill_at = now + grace if kill_at is None else kill_at
        elif kill_at is None and ended_at is not None and now >= ended_at + linger:
            leftovers = True
            terminated.update(member.pid for member in members)
            _signal_session(session, members, signal.SIGTERM)
            kill_at = now + grace
        if kill_at is not None and now >= kill_at:
            members = _session_members(session) if members is None else members
            if give_up_at is None:
                give_up_at = now + KILL_WAIT_SECONDS
            elif now >= give_up_at:
                survivors = True
                break
            terminated.update(member.pid for member in members)
            _signal_session(session, members, signal.SIGKILL)
        time.sleep(_POLL_SECONDS)
    waited = 0.0 if ended_at is None else time.monotonic() - ended_at
    code = child.poll()
    return _Ending(
        -signal.SIGKILL if code is None else code,
        round(waited, 3), len(terminated), leftovers, survivors,
    )


def _session_is_gone(child: subprocess.Popen) -> bool:
    if child.poll() is None:
        return False
    try:
        return not _session_members(child.pid)
    except Exception:  # 목록을 못 읽으면 첫 그룹만 본다.
        try:
            os.killpg(child.pid, 0)
        except ProcessLookupError:
            return True
        return False


def _terminate_session(child: subprocess.Popen, grace: float) -> None:
    """감싸개가 오류로 끝나기 전에 명령을 끝낸다. 프로세스 목록을 못 읽어도 신호는 간다."""
    for signum, wait in ((signal.SIGTERM, grace), (signal.SIGKILL, KILL_WAIT_SECONDS)):
        if _session_is_gone(child):
            return
        try:
            members = _session_members(child.pid)
        except Exception:
            members = []
        _signal_session(child.pid, members, signum)
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline and not _session_is_gone(child):
            time.sleep(_POLL_SECONDS)


# --- run --------------------------------------------------------------------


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


def _report_unreadable(path: str | None, error: OSError) -> None:
    print(f"results: cannot read {path or '.'!r}: {error.strerror}", file=sys.stderr, flush=True)


def _verdict(
    ending: _Ending,
    started: bool,
    stopped_by: int | None,
    irregular: Sequence[dict],
    missing: Sequence[str],
    expected: int,
) -> tuple[str, str | None]:
    """종료 상태와 이유. FAILED가 INVALID보다 앞선다."""
    problems = []
    if ending.leftovers:
        problems.append(_LEFTOVER_REASON)
    if ending.survivors:
        problems.append(_SURVIVOR_REASON)
    if irregular:
        counts = {kind: sum(e["kind"] == kind for e in irregular) for kind in IRREGULAR_KINDS}
        listed = ", ".join(f"{kind}={count}" for kind, count in counts.items() if count)
        problems.append(f"results contain entries that cannot be counted ({listed})")
    failure = None
    if stopped_by is not None:
        failure = f"terminated by signal {stopped_by}"
    elif not started:
        failure = "command could not be started"
    elif ending.exit_code != 0:
        failure = f"exit code {ending.exit_code}"
    if failure is not None:
        return "FAILED", "; ".join([failure, *problems])
    if missing:
        problems.append(f"expected output is missing ({len(missing)} of {expected})")
    if problems:
        return "INVALID", "; ".join(problems)
    return "OK", None


def _write_fallback_done(
    run_dir: Path, run_id: str, child: subprocess.Popen | None, error: BaseException
) -> None:
    """정상 경로가 실패했을 때의 최소한의 `DONE`. 결과 목록은 만들지 않는다."""
    code = None if child is None else child.poll()
    try:
        write_done(
            run_dir, run_id=run_id, exit_code=1 if code is None else code, status="FAILED",
            reason=f"wrapper error: {type(error).__name__}", finished_at=utc_now(), outputs={},
        )
    except FileExistsError:
        pass  # 정상 DONE이 이미 쓰였다.
    except Exception:
        traceback.print_exc()


def _run(
    run_dir: Path,
    run_id: str,
    command: list[str],
    received: list[int],
    grace: float,
    linger: float,
    expect: Sequence[str],
) -> int:
    results = run_dir / RESULTS_NAME
    child: subprocess.Popen | None = None
    try:
        append_event(
            run_dir, "start", utc_now(), pid=os.getpid(), host=host_state(),
            **_code_facts(Path.cwd()),
        )
        environment = {
            **os.environ, "FCL_RUN_DIR": str(run_dir), "FCL_RESULTS_DIR": str(results)
        }
        try:
            child = subprocess.Popen(
                command, env=environment, stdin=subprocess.DEVNULL, start_new_session=True
            )
        except OSError as error:
            print(f"command could not be started: {error.strerror}", file=sys.stderr)
            ending = _Ending(127, 0.0, 0, False, False)
        else:
            ending = _supervise(child, received, grace, linger)
        outputs, irregular = hash_outputs(results, _report_unreadable)
        missing = [path for path in expect if path not in outputs]
        if missing:
            print(f"expected output is missing: {missing}", file=sys.stderr, flush=True)
        status, reason = _verdict(
            ending, child is not None, received[0] if received else None,
            irregular, missing, len(expect),
        )
        finished_at = utc_now()
        append_event(
            run_dir, "end", finished_at, exit_code=ending.exit_code, status=status,
            reason=reason, host=host_state(), waited_seconds=ending.waited_seconds,
            terminated_processes=ending.terminated,
        )
        write_done(
            run_dir, run_id=run_id, exit_code=ending.exit_code, status=status,
            reason=reason, finished_at=finished_at, outputs=outputs, irregular=irregular,
        )
        return 0 if status == "OK" else 1
    except BaseException as error:  # 끝 표지 없이 죽지 않는다.
        try:
            if child is not None:
                _terminate_session(child, grace)
        finally:
            _write_fallback_done(run_dir, run_id, child, error)
            traceback.print_exception(error)
        return 1


def run_job(
    run_dir: Path,
    run_id: str,
    command: list[str],
    *,
    grace_seconds: float = DEFAULT_GRACE_SECONDS,
    linger_seconds: float = DEFAULT_LINGER_SECONDS,
    expect: Sequence[str] = (),
) -> int:
    """`run_dir`에서 `command`를 돌린다. OK면 0, 아니면 1.

    `expect`는 결과 폴더 안의 상대 경로다. 명령이 0으로 끝났는데 없으면 INVALID다.
    """
    run_dir = run_dir.resolve()
    (run_dir / RESULTS_NAME).mkdir(exist_ok=True)

    received: list[int] = []

    def remember(signum, frame) -> None:
        received.append(signum)

    previous = {signum: signal.signal(signum, remember) for signum in _STOP_SIGNALS}
    try:
        own = _read_process(os.getpid())
        temporary = run_dir / (PID_NAME + ".tmp")
        temporary.write_text(f"{own.pid} {own.starttime}\n")
        os.replace(temporary, run_dir / PID_NAME)
        return _run(
            run_dir, run_id, command, received, grace_seconds, linger_seconds,
            list(dict.fromkeys(expect)),
        )
    finally:
        for signum, handler in previous.items():
            if handler is not None:
                signal.signal(signum, handler)


# --- status ----------------------------------------------------------------


def _read_pid_file(run_dir: Path) -> tuple[int, int] | None:
    """pid 파일의 PID와 그 프로세스의 시작 시각."""
    try:
        pid, starttime = (run_dir / PID_NAME).read_text().split()
        return int(pid), int(starttime)
    except (OSError, ValueError):
        return None


def _is_this_job(pid: int, starttime: int, run_id: str) -> bool:
    """PID, 시작 시각, 명령줄의 run id가 모두 맞는 살아 있는 감싸개인가(PID 재사용 거름)."""
    process = _read_process(pid)
    if process is None or not process.alive or process.starttime != starttime:
        return False
    try:
        arguments = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    except OSError:
        return False
    if b"--" in arguments:  # 뒤의 것은 감싸는 명령의 인자다.
        arguments = arguments[: arguments.index(b"--")]
    wanted = os.fsencode(run_id)
    named = any(
        arguments[i : i + 2] == [b"--run-id", wanted] or arguments[i] == b"--run-id=" + wanted
        for i in range(len(arguments))
    )
    return _MODULE.encode() in arguments and named


def _tail(path: Path, lines: int) -> list[str]:
    if lines <= 0 or not path.is_file():
        return []
    with open(path, "rb") as stream:
        stream.seek(max(0, path.stat().st_size - 65536))
        return stream.read().decode("utf-8", errors="replace").splitlines()[-lines:]


def job_status(run_dir: Path, tail: int) -> dict:
    """state: missing, running, done, lost(프로세스도 DONE도 없다), invalid(DONE이 틀렸다)."""
    status: dict = {"run_id": run_dir.name}
    if not run_dir.is_dir():
        return {**status, "state": "missing"}
    recorded = _read_pid_file(run_dir)
    status["pid"] = None if recorded is None else recorded[0]
    # DONE보다 먼저 본다. 감싸개는 DONE을 쓴 뒤에 끝난다.
    running = recorded is not None and _is_this_job(*recorded, run_dir.name)
    if (run_dir / DONE_NAME).exists():
        try:
            done = read_done(run_dir)
        except (ManifestError, ValueError, OSError):
            status.update(state="invalid", reason="DONE is unreadable or malformed")
        else:
            if done["run_id"] != run_dir.name:
                status.update(state="invalid", reason="DONE belongs to another run")
            else:
                status["state"] = "done"
                for key in ("exit_code", "status", "reason", "finished_at"):
                    status[key] = done[key]
                status["outputs"] = len(done["outputs"])
    else:
        status["state"] = "running" if running else "lost"
    status["log_tail"] = _tail(run_dir / LOG_NAME, tail)
    return status


# --- command line ----------------------------------------------------------


def _seconds(text: str) -> float:
    value = float(text)
    if not (math.isfinite(value) and value >= 0):
        raise argparse.ArgumentTypeError("use a number of seconds, 0 or more")
    return value


def _result_path(text: str) -> str:
    try:
        return check_relpath(text)
    except ManifestError:
        raise argparse.ArgumentTypeError(
            "use a plain relative path inside the results folder"
        ) from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=f"python -m {_MODULE}")
    commands = parser.add_subparsers(dest="action", required=True)
    run = commands.add_parser("run")
    run.add_argument("--run-dir", required=True, type=Path)
    run.add_argument("--run-id", required=True)
    run.add_argument("--grace-seconds", type=_seconds, default=DEFAULT_GRACE_SECONDS)
    run.add_argument("--linger-seconds", type=_seconds, default=DEFAULT_LINGER_SECONDS)
    run.add_argument(
        "--expect", action="append", default=[], type=_result_path,
        help="file that must be in the results folder; repeatable",
    )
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
    if not is_run_id(options.run_id):
        parser.error("run id: letters, digits, '_' and '-' only, at most 128, not a key")
    if options.run_dir.resolve().name != options.run_id:
        parser.error("--run-dir must be named after --run-id")
    return run_job(
        options.run_dir, options.run_id, command, grace_seconds=options.grace_seconds,
        linger_seconds=options.linger_seconds, expect=options.expect,
    )


if __name__ == "__main__":
    sys.exit(main())

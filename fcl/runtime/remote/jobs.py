"""보내는 쪽의 run, status, fetch."""

from __future__ import annotations

import contextlib
import os
import shlex
import stat
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path

from fcl.runtime.manifest import (
    DONE_NAME,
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
PID_WAIT_SECONDS = 30  # 감싸개가 pid 파일을 낼 때까지 기다리는 시간
# 전송 전에 받는 자리의 옛 항목에 거는 수정 시각(1973년). `_mark_old`를 본다.
_OLD_TIME_NS = 123_456_788 * 10**9


def launch_script(
    connection: Connection, run_id: str, command: list[str], expect: Sequence[str] = ()
) -> str:
    """run 폴더를 만들고 명령을 분리 프로세스로 띄운 뒤 pid 파일을 출력하는 원격 script.

    bootstrap이 끝까지 성공한 코드가 기록 그대로일 때만 띄운다. 감싸개를 띄우기 전에 거부하면
    0이 아닌 코드로 끝난다. 띄웠는데 pid 파일이 생기지 않으면 아무것도 출력하지 않고 0으로 끝난다.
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
        f'while [ ! -s "$run/pid" ] && [ "$tries" -lt {PID_WAIT_SECONDS * 10} ]; do\n'
        "  sleep 0.1\n"
        "  tries=$((tries + 1))\n"
        "done\n"
        'if [ -s "$run/pid" ]; then cat "$run/pid"; fi\n'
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
        # 이유는 원격의 log.txt에만 있다. 원격의 글을 옮기지 않으므로 경로와 주소가 실리지 않는다.
        raise RemoteError(
            "run: the wrapper did not start (it reported no PID); the reason is in "
            f"runs/{run_id}/log.txt under the remote work folder"
        )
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


# --- 받는 자리의 옛 항목 ------------------------------------------------------------
# rsync는 원본에서 link나 특수 파일이 된 이름을 건너뛰고, 그 이름이 원본에 있으므로 `--delete`로도
# 지우지 않는다. 그래서 앞서 받은 같은 이름의 파일이 남아 이번에 받은 것처럼 보인다. 남은 것을
# 가려내려고 전송 전에 옛 항목의 수정 시각을 `_OLD_TIME_NS`로 바꾼다. rsync(`-t`)는 보낸 것의 시각을
# 모두 원본에 맞추므로(내용이 같아 다시 보내지 않은 파일도), 전송 뒤에도 이 시각이면 이번에 오지
# 않은 것이다. 대조는 내용으로 하므로(`--checksum`) 시각을 바꿔도 다시 보내지 않는다.
# 원본의 시각이 우연히 이 값이면 받은 파일을 지우고, 그러면 회수가 실패한다(성공으로 틀리지 않는다).


def _received(folder: Path) -> Iterator[tuple[str, os.stat_result]]:
    """폴더 아래의 일반 파일과 폴더(위의 것부터). link는 세지도 따라가지도 않는다."""

    def fail(error: OSError) -> None:
        raise error

    for directory, subdirectories, files in os.walk(folder, onerror=fail):
        for name in subdirectories + files:
            path = os.path.join(directory, name)
            status = os.lstat(path)
            if stat.S_ISREG(status.st_mode) or stat.S_ISDIR(status.st_mode):
                yield path, status


def _mark_old(partial: Path) -> None:
    """전송 전: 옛 일반 파일 `DONE`을 지우고 나머지 옛 항목에 표시한다.

    원본의 `DONE`이 일반 파일이 아니면 오지 않는데, 옛 것이 남으면 그 run의 기록으로 읽힌다.
    `DONE`이라는 이름의 link나 특수 파일은 지우지 않는다. 읽는 쪽이 거부한다.
    """
    done = partial / DONE_NAME
    if os.path.lexists(done) and stat.S_ISREG(os.lstat(done).st_mode):
        os.unlink(done)
    for path, _ in list(_received(partial)):
        os.utime(path, ns=(_OLD_TIME_NS, _OLD_TIME_NS), follow_symlinks=False)


def _remove_old(partial: Path) -> None:
    """전송 뒤: 이번에 오지 않은 옛 파일과, 그래서 빈 옛 폴더를 지운다."""
    old = [(path, status.st_mode) for path, status in _received(partial)
           if status.st_mtime_ns == _OLD_TIME_NS]
    for path, mode in reversed(old):  # 안의 것부터
        if stat.S_ISREG(mode):
            os.unlink(path)
            continue
        with contextlib.suppress(OSError):  # 셀 수 없는 것이 남은 폴더는 대조가 알린다
            os.rmdir(path)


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
        _mark_old(partial)
    except OSError as error:
        raise RemoteError(f"fetch: cannot use the receiving folder: {error.strerror}") from None
    # rsync의 출력은 stderr로 돌린다. stdout에는 JSON 보고만 나간다.
    result = run_step(runner, fetch_argv(connection, run_id, partial), "fetch", capture=True)
    print(f"{result.stdout or ''}{result.stderr or ''}", end="", file=sys.stderr)
    try:
        _remove_old(partial)
    except OSError as error:
        raise RemoteError(f"fetch: cannot remove an old file: {error.strerror}") from None
    report = check_fetched(partial, run_id)
    if report["copy_ok"]:
        partial.rename(final)
    report["path"] = str(final if report["copy_ok"] else partial)
    return report

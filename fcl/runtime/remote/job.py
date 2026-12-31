"""인스턴스에서 도는 부분: 명령을 감싸 돌려 PID, 기록, `DONE`을 남기고 상태를 조회한다.

`run`은 `setsid nohup`으로 띄운 분리 프로세스다. 작업 폴더의 `SYNC.json`에서 코드
commit과 내용 hash를 읽지 못하면 명령을 띄우지 않고 FAILED로 끝낸다. 명령의 출력은 이
프로세스의 stdout을 이어받아 `log.txt`에 쌓인다. 명령은 결과를 `$FCL_RESULTS_DIR`에
쓴다. 인스턴스를 지우면 디스크가 사라지므로 `DONE`은 거짓이어도, 없어도 안 된다.
기준 기록은 `DONE`이고 이벤트 기록(`events.jsonl`)은 경과다. 둘이 다르면 `DONE`을 따른다.

입구의 거부는 종료 코드 2다. run id, 기대 경로, 기다리는 시간이 규칙에 맞지 않거나, run
폴더가 없거나 이름이 run id와 다르거나, 결과 폴더가 폴더가 아니거나(link 포함), 이미 쓴
run 폴더(`pid`, `DONE`, 이벤트 기록 가운데 하나라도 있다)면 명령을 띄우지 않는다. 폴더에
아무것도 쓰지 않으므로 `DONE`도 남기지 않는다.

수명의 단위: 명령은 새 세션과 그 첫 프로세스 그룹에서 띄운다. 세션에 남은 프로세스가
없어야 끝난 것이다. 자손이 `timeout`이나 job control처럼 새 그룹을 만들어도 세션에
남으므로 함께 세고, 신호는 세션의 모든 그룹에 보낸다.

`/proc` 훑기는 한순간의 목록이 아니어서, 훑는 사이에 fork하고 끝난 프로세스는 빠진다.
그래서 훑기가 비었다는 것만으로 끝났다고 하지 않는다. 감싸개는 child subreaper가 되어
고아를 넘겨받고, 자식이 하나도 없다는 kernel의 답이나 `killpg`로 확인한 그룹의 상태를
함께 본다. 끝난 고아는 감싸개가 거둔다. 그룹에 zombie만 남은 것은 빈 것으로 친다.

- 감싸개가 SIGTERM이나 SIGINT를 받으면 전달하고, `--grace-seconds`(기본 10초) 뒤에도
  남아 있으면 SIGKILL을 보낸다. 상태는 FAILED다.
- 주 명령이 끝났는데 남은 프로세스가 있으면 `--linger-seconds`(기본 30초)까지 스스로
  끝나기를 기다린다. 그 뒤에는 SIGTERM, 유예 뒤 SIGKILL로 끝내고 OK로 닫지 않는다.
- 명령을 띄우기 전에 이미 신호를 받았으면 띄우지 않고 FAILED로 닫는다.
- 결과 목록은 세션에 프로세스가 남지 않은 것을 확인한 뒤에만 만든다. SIGKILL 뒤에도
  남으면 목록을 비우고 그 사실을 이유에 적는다. 그 `DONE`은 회수의 대조를 통과하지 못한다
  (결과 폴더가 빈 때는 견줄 것이 없지만 상태가 OK가 아니다).
- 세션이 빈 뒤 작업 폴더(코드 폴더)를 `SYNC.json`과 한 번 더 대조한다. 명령이 상대 경로로
  파일을 써서 코드가 바뀌었거나 대조하지 못하면 OK로 닫지 않는다.
- 시작 이벤트 뒤에는 어떤 예외가 나도 명령을 끝내고 FAILED인 `DONE`과 끝 이벤트를 남긴다.
  정리의 결과는 셋이다. 끝난 것을 확인했으면 이유에 오류만 적고, 남아 있거나 확인하지
  못했으면 그 말을 더한다. 결과 목록은 어느 때든 비어 있다.

한계:

- 스스로 새 세션(`setsid`)을 만든 자손은 잡지 못한다. 신호가 가지 않고 기다리지도
  않으며, `DONE`이 쓰인 뒤에도 결과를 바꿀 수 있다. 명령을 `setsid`로 시작해도 그렇다.
  그런 자손이 살아 있거나 subreaper가 되지 못하면(`prctl` 실패) kernel의 답을 쓸 수 없어
  훑기와 `killpg`로만 가린다. 그러면 fork하고 끝나기를 되풀이하는 프로세스를 놓칠 수 있다.
- 감싸개가 오류로 끝날 때 `/proc` 전체와 직접 자식 목록을 둘 다 읽지 못하면 다른 그룹으로
  옮겨 간 자손에게는 신호가 가지 않는다. 자식이 없다는 kernel의 답이 없으면 이유에
  「확인하지 못했다」고 적을 뿐이다.
- 감싸개가 오류로 끝날 때 `/proc`도 못 훑고 subreaper도 아니면 첫 그룹의 유무만 본다. 다른
  그룹에 남은 자손은 놓치므로, 첫 그룹이 비어도 「확인하지 못했다」고 적는다.
- 감싸개가 오류로 끝날 때 subreaper인데 프로세스 목록을 계속 읽지 못하고 `setsid`로 빠져나간
  자손이 살아 있으면, 정리는 유예 시간(`--grace-seconds`)에 더해 `KILL_WAIT_SECONDS`(30초)까지
  기다린다.
- SIGKILL로도 끝나지 않는 프로세스(커널에서 멈춘 것)는 `KILL_WAIT_SECONDS`만 기다리고
  OK가 아닌 `DONE`을 남긴다.
- 감싸개가 SIGKILL로 죽거나 디스크에 쓸 수 없으면 `DONE`이 없다(상태 `lost`). `lost`는
  감싸개가 없다는 뜻이지 명령이 멈췄다는 뜻이 아니다. 명령은 아직 돌고 있을 수 있다.
- `pid`와 `DONE`은 hard link로 게시한다. run 폴더의 파일 시스템이 hard link를 지원해야 한다.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import math
import os
import signal
import subprocess
import sys
import time
import traceback
from collections.abc import Sequence, Set
from pathlib import Path
from typing import NamedTuple

from fcl.runtime.args import StrictParser, command_words
from fcl.runtime.facts import host_state, utc_now
from fcl.runtime.manifest import (
    DONE_NAME,
    EVENTS_NAME,
    IRREGULAR_KINDS,
    ManifestError,
    _create_once,
    append_event,
    check_relpath,
    hash_outputs,
    is_run_id,
    read_done,
    write_done,
)
from fcl.runtime.remote.codecheck import CodeCheckError, differences, read_record

PID_NAME = "pid"
LOG_NAME = "log.txt"
RESULTS_NAME = "results"
DEFAULT_GRACE_SECONDS = 10.0
DEFAULT_LINGER_SECONDS = 30.0
KILL_WAIT_SECONDS = 30.0  # SIGKILL 뒤에 이 시간이 지나도 남아 있으면 더 기다리지 않는다.
_POLL_SECONDS = 0.05
_PR_SET_CHILD_SUBREAPER = 36
_PR_GET_CHILD_SUBREAPER = 37
_MODULE = "fcl.runtime.remote.job"
_STOP_SIGNALS = (signal.SIGTERM, signal.SIGINT)
_LEFTOVER_REASON = "processes were still running after the command ended and were terminated"
_SURVIVOR_REASON = (
    "processes did not end after SIGKILL and remain in the session, "
    "so the list of results was not made"
)
_UNCONFIRMED_REASON = (
    "could not confirm whether processes of the command remain, "
    "so the list of results was not made"
)
_NO_CODE_REASON = "command not started: SYNC.json gives no code commit and content hash"
# 감싸개가 오류로 끝날 때 한 정리의 결과
_ENDED, _LEFT, _UNCONFIRMED = "ended", "left", "unconfirmed"
_CLEANUP_REASONS = {_ENDED: None, _LEFT: _SURVIVOR_REASON, _UNCONFIRMED: _UNCONFIRMED_REASON}


# --- processes -------------------------------------------------------------


class _Process(NamedTuple):
    pid: int
    state: str
    pgrp: int
    session: int
    threads: int
    starttime: int
    ppid: int = 0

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
            int(fields[17]), int(fields[19]), int(fields[1]),
        )
    except (OSError, IndexError, ValueError):
        return None


def _session_members(session: int) -> list[_Process]:
    """훑기에서 보인 세션의 프로세스(zombie 포함). 빠진 것이 있을 수 있다."""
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
        if process is not None and process.session == session:
            members.append(process)
    return members


def _live_members(session: int) -> list[_Process]:
    return [process for process in _session_members(session) if process.alive]


def _group_exists(group: int) -> bool:
    """그룹에 프로세스(zombie 포함)가 있는가. system call 하나라 fork에 속지 않는다."""
    try:
        os.killpg(group, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def _is_subreaper() -> bool:
    flag = ctypes.c_int()
    failed = ctypes.CDLL(None).prctl(_PR_GET_CHILD_SUBREAPER, ctypes.byref(flag), 0, 0, 0)
    return not failed and bool(flag.value)


def _set_subreaper(on: bool) -> bool:
    """고아가 된 자손을 init 대신 이 프로세스가 넘겨받게 한다. 되었으면 True."""
    value = ctypes.c_ulong(on)
    return ctypes.CDLL(None).prctl(_PR_SET_CHILD_SUBREAPER, value, 0, 0, 0) == 0


def _reap_orphans(main_pid: int | None) -> bool:
    """끝난 자손을 거둔다. 자식이 남아 있으면 True. `main_pid`의 종료 상태는 Popen이 거둔다."""
    try:
        while True:
            ended = os.waitid(os.P_ALL, 0, os.WEXITED | os.WNOHANG | os.WNOWAIT)
            if ended is None or ended.si_pid == main_pid:
                return True
            os.waitpid(ended.si_pid, 0)
    except ChildProcessError:
        return False


def _own_children(session: int) -> list[_Process]:
    """`/proc` 전체를 훑지 못할 때의 목록: `session`에 있는 이 프로세스의 직접 자식.

    subreaper면 부모가 끝난 자손도 여기에 온다. 읽지 못하면 빈 목록이다.
    """
    own = os.getpid()
    try:
        pids = Path(f"/proc/{own}/task/{own}/children").read_text().split()
    except OSError:
        return []
    found = (_read_process(int(pid)) for pid in pids)
    return [process for process in found if process is not None and process.session == session]


def _has_live_child_outside(session: int) -> bool:
    """이 프로세스의 살아 있는 자식 중 `session`을 떠난 것이 있는가."""
    own = os.getpid()
    for name in os.listdir("/proc"):
        if name.isdigit():
            process = _read_process(int(name))
            if process is None or process.ppid != own:
                continue
            if process.session != session and process.alive:
                return True
    return False


def _left_in_session(session: int, subreaper: bool) -> list[_Process] | None:
    """주 명령을 거둔 뒤에 부른다. 세션이 비었으면 None.

    아니면 훑기에서 보인 살아 있는 프로세스다. 있는 것은 아는데 못 봤으면 빈 목록이다.
    """
    found = _session_members(session)
    alive = [process for process in found if process.alive]
    if alive:
        return alive
    if subreaper and not _reap_orphans(None):
        return None  # 자손이 하나도 없다. kernel의 답이라 훑기와 달리 빠뜨리지 않는다.
    if _group_exists(session):
        # 그룹에 zombie만 남았으면 빈 것이다. 거두지 않은 zombie는 다시 훑어도 그대로지만,
        # 방금 끝난 프로세스라면 그사이에 없어지거나 빠졌던 자손이 나타난다.
        zombie_seen = any(process.pgrp == session for process in found)
        if not zombie_seen or _session_members(session) != found:
            return []
    if subreaper and not _has_live_child_outside(session):
        return []  # 남은 자손이 `setsid`로 빠져나간 것도 아닌데 훑기에 안 보였다.
    return None


def _signal_session(
    session: int, members: Sequence[_Process], signum: int, skip: Set[int] = frozenset()
) -> set[int]:
    """세션의 모든 프로세스 그룹에 신호를 보낸다. 첫 그룹의 번호는 세션 번호다.

    `skip`의 그룹에는 보내지 않는다. 보낸 그룹을 돌려준다.
    """
    groups = {session, *(member.pgrp for member in members)} - skip
    for group in groups:
        try:
            os.killpg(group, signum)
        except ProcessLookupError:
            pass
        except OSError as error:
            print(f"cannot signal a process group: {error.strerror}", file=sys.stderr)
    return groups


class _Ending(NamedTuple):
    exit_code: int
    waited_seconds: float  # 명령이 끝난 뒤 남은 프로세스를 기다린 시간
    terminated: int  # 감싸개가 스스로 끝낸 프로세스 수
    leftovers: bool  # 명령이 끝나고 기다린 뒤에도 남아서 끝냈다
    survivors: bool  # SIGKILL 뒤에도 남았다


def _supervise(
    child: subprocess.Popen, received: list[int], grace: float, linger: float, subreaper: bool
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
        if exit_code is None:
            if subreaper:
                _reap_orphans(session)  # 명령이 도는 동안 끝난 고아
        else:
            ended_at = now if ended_at is None else ended_at
            members = _left_in_session(session, subreaper)
            if members is None:
                break
        if len(received) > forwarded:
            members = _live_members(session) if members is None else members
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
            members = _live_members(session) if members is None else members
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


def _cleanup_state(child: subprocess.Popen, subreaper: bool) -> str:
    """정리의 결과. 남았다는 것도 끝났다는 것도 알 수 없으면 `_UNCONFIRMED`다."""
    if child.poll() is None:
        return _LEFT
    try:
        return _ENDED if _left_in_session(child.pid, subreaper) is None else _LEFT
    except Exception:  # `/proc` 전체를 훑지 못한다. 아래의 둘로 가린다.
        pass
    if subreaper and not _reap_orphans(None):
        return _ENDED  # 자식이 하나도 없다는 kernel의 답
    # 직접 자식이 보이지 않아도 끝난 것은 아니다. 목록을 못 읽었거나, 세션을 떠난 자식 밑에
    # 세션의 자손이 있거나, subreaper가 아니라 고아가 넘어오지 않았을 수 있다.
    if any(process.alive for process in _own_children(child.pid)):
        return _LEFT
    return _UNCONFIRMED


def _terminate_session(child: subprocess.Popen, grace: float, subreaper: bool) -> str:
    """감싸개가 오류로 끝나기 전에 명령을 끝내고 그 결과를 돌려준다(`_CLEANUP_REASONS`의 key).

    프로세스 목록을 못 읽어도 신호는 간다. 목록을 못 읽으면 자기 자식만 보인다. 부모가 끝나야
    넘어오는 자손이 있으므로, 기다리는 동안 새로 보이는 그룹에도 신호를 보낸다.
    """
    for signum, wait in ((signal.SIGTERM, grace), (signal.SIGKILL, KILL_WAIT_SECONDS)):
        deadline = time.monotonic() + wait
        signalled: set[int] = set()
        while True:
            state = _cleanup_state(child, subreaper)
            if state == _ENDED:
                return state
            if state == _UNCONFIRMED and not subreaper and not _group_exists(child.pid):
                return state  # 아는 그룹은 비었다. 더 기다려도 알게 되는 것이 없다.
            try:
                members = _live_members(child.pid)
            except Exception:
                members = _own_children(child.pid)
            signalled |= _signal_session(child.pid, members, signum, signalled)
            if time.monotonic() >= deadline:
                break
            time.sleep(_POLL_SECONDS)
    return _cleanup_state(child, subreaper)


# --- run --------------------------------------------------------------------


def _code_record() -> dict | None:
    """작업 폴더의 SYNC.json. 이 run의 코드 commit과 내용 hash를 읽지 못하면 None이다."""
    try:
        return read_record(Path.cwd())
    except CodeCheckError as error:
        print(error, file=sys.stderr, flush=True)
        return None


def _code_problem(record: dict) -> str | None:
    """명령이 끝난 뒤의 작업 폴더가 시작 때의 기록과 다르면 그 이유.

    폴더를 다시 묻는다. 도는 동안 폴더가 옮겨졌어도 명령이 쓰던 폴더를 본다.
    """
    try:
        code_dir = Path.cwd()
        found = differences(code_dir, record)
        if read_record(code_dir) != record:
            found.append("the code record itself")
    except Exception as error:  # 대조하지 못한 코드도 그대로라고 할 수 없다.
        print(f"code folder: {type(error).__name__}: {error}", file=sys.stderr, flush=True)
        return "code folder could not be compared with its record after the command"
    if not found:
        return None
    print("\n".join(["code folder changed:", *found[:20]]), file=sys.stderr, flush=True)
    return f"code folder changed while the command ran ({len(found)} entries differ)"


def _report_unreadable(path: str | None, error: OSError) -> None:
    print(f"results: cannot read {path or '.'!r}: {error.strerror}", file=sys.stderr, flush=True)


def _verdict(
    ending: _Ending,
    started: bool,
    stopped_by: int | None,
    irregular: Sequence[dict],
    missing: Sequence[str],
    expected: int,
    refusal: str | None = None,
    code_problem: str | None = None,
) -> tuple[str, str | None]:
    """종료 상태와 이유. FAILED가 INVALID보다 앞선다."""
    problems = []
    if ending.leftovers:
        problems.append(_LEFTOVER_REASON)
    if ending.survivors:
        problems.append(_SURVIVOR_REASON)
    if code_problem is not None:
        problems.append(code_problem)
    if irregular:
        counts = {kind: sum(e["kind"] == kind for e in irregular) for kind in IRREGULAR_KINDS}
        listed = ", ".join(f"{kind}={count}" for kind, count in counts.items() if count)
        problems.append(f"results contain entries that cannot be counted ({listed})")
    failure = None
    if stopped_by is not None:
        failure = f"terminated by signal {stopped_by}"
    elif not started:
        failure = refusal or "command could not be started"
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
    run_dir: Path, run_id: str, child: subprocess.Popen | None, error: BaseException, cleanup: str
) -> None:
    """정상 경로가 실패했을 때의 최소한의 `DONE`과 같은 내용의 끝 이벤트.

    결과 목록은 만들지 않는다. `DONE`이 이미 있으면 그것이 기준이므로 더하지 않는다. `cleanup`은
    정리의 결과이고, 끝난 것을 확인하지 못했으면 이유에 적는다.
    """
    if os.path.lexists(run_dir / DONE_NAME):
        return
    code = None if child is None else child.poll()
    reasons = (f"wrapper error: {type(error).__name__}", _CLEANUP_REASONS[cleanup])
    ending = {
        "exit_code": 1 if code is None else code,
        "status": "FAILED",
        "reason": "; ".join(reason for reason in reasons if reason is not None),
    }
    finished_at = utc_now()
    try:
        append_event(run_dir, "end", finished_at, **ending)
    except Exception:  # 경과를 못 써도 `DONE`은 남긴다.
        traceback.print_exc()
    try:
        write_done(run_dir, run_id=run_id, finished_at=finished_at, outputs={}, **ending)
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
    subreaper: bool,
) -> int:
    results = run_dir / RESULTS_NAME
    child: subprocess.Popen | None = None
    try:
        record = _code_record()
        code = {} if record is None else {
            "code_commit": record["commit"], "code_content_sha256": record["content_sha256"]
        }
        append_event(run_dir, "start", utc_now(), pid=os.getpid(), host=host_state(), **code)
        environment = {
            **os.environ, "FCL_RUN_DIR": str(run_dir), "FCL_RESULTS_DIR": str(results)
        }
        refusal = None if record else _NO_CODE_REASON
        code_problem = None
        ending = _Ending(127, 0.0, 0, False, False)  # 명령을 띄우지 못한 때의 값
        if refusal:  # 어떤 코드였는지 남길 수 없는 결과는 만들지 않는다.
            print(refusal, file=sys.stderr, flush=True)
        elif received:
            print("command not started: a stop signal came first", file=sys.stderr, flush=True)
        else:
            try:
                child = subprocess.Popen(
                    command, env=environment, stdin=subprocess.DEVNULL, start_new_session=True
                )
            except OSError as error:
                print(f"command could not be started: {error.strerror}", file=sys.stderr)
            else:
                ending = _supervise(child, received, grace, linger, subreaper)
        outputs, irregular, missing = {}, [], []
        if not ending.survivors:  # 남은 프로세스가 계속 쓸 수 있는 폴더는 세지 않는다.
            if child is not None:
                code_problem = _code_problem(record)
            outputs, irregular = hash_outputs(results, _report_unreadable)
            missing = [path for path in expect if path not in outputs]
        if missing:
            print(f"expected output is missing: {missing}", file=sys.stderr, flush=True)
        status, reason = _verdict(
            ending, child is not None, received[0] if received else None,
            irregular, missing, len(expect), refusal, code_problem,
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
        cleanup = _ENDED if child is None else _UNCONFIRMED  # 정리까지 실패하면 이대로 남는다.
        try:
            if child is not None:
                cleanup = _terminate_session(child, grace, subreaper)
        finally:
            _write_fallback_done(run_dir, run_id, child, error, cleanup)
            traceback.print_exception(error)
        return 1


def _name_problem(run_dir: Path, run_id: str) -> str | None:
    if not is_run_id(run_id):
        return "run id: letters, digits, '_' and '-' only, at most 128, not a key"
    if run_dir.resolve().name != run_id:
        return "the run folder must be named after the run id"
    return None


def _check_seconds(value: float) -> float:
    if not (math.isfinite(value) and value >= 0):
        raise ValueError("use a number of seconds, 0 or more")
    return value


def _entry_problem(
    run_dir: Path, run_id: str, seconds: Sequence[float], expect: Sequence[str]
) -> str | None:
    """명령을 띄우지 않고 거부할 이유. 폴더를 바꾸지 않는다."""
    problem = _name_problem(run_dir, run_id)
    if problem is not None:
        return problem
    try:
        for value in seconds:
            _check_seconds(value)
        for path in expect:
            check_relpath(path)
    except ValueError as error:  # ManifestError도 ValueError다.
        return str(error)
    if not run_dir.is_dir():
        return "the run folder does not exist"
    for name in (PID_NAME, DONE_NAME, EVENTS_NAME):
        if os.path.lexists(run_dir / name):
            return f"the run folder was already used ({name} exists)"
    results = run_dir / RESULTS_NAME
    if os.path.lexists(results) and (results.is_symlink() or not results.is_dir()):
        return "the results folder is a link or not a folder"
    return None


def _refuse(problem: str) -> int:
    print(f"run refused, the command was not started: {problem}", file=sys.stderr, flush=True)
    return 2


def run_job(
    run_dir: Path,
    run_id: str,
    command: list[str],
    *,
    grace_seconds: float = DEFAULT_GRACE_SECONDS,
    linger_seconds: float = DEFAULT_LINGER_SECONDS,
    expect: Sequence[str] = (),
) -> int:
    """`run_dir`에서 `command`를 돌린다. OK면 0, 아니면 1. 입구에서 거부하면 2다.

    `expect`는 결과 폴더 안의 상대 경로다. 명령이 0으로 끝났는데 없으면 INVALID다.
    거부는 `DONE`을 남기지 않고 run 폴더의 기존 파일도 바꾸지 않는다.
    """
    run_dir = run_dir.resolve()
    problem = _entry_problem(run_dir, run_id, (grace_seconds, linger_seconds), expect)
    if problem is not None:
        return _refuse(problem)
    (run_dir / RESULTS_NAME).mkdir(exist_ok=True)

    received: list[int] = []

    def remember(signum, frame) -> None:
        received.append(signum)

    previous = {signum: signal.signal(signum, remember) for signum in _STOP_SIGNALS}
    was_subreaper = _is_subreaper()
    subreaper = _set_subreaper(True)  # 명령을 띄우기 전이어야 한다.
    try:
        own = _read_process(os.getpid())
        try:  # 보내는 쪽은 이 파일이 생기는 순간 읽는다. 다 쓴 것을 한 번만 게시한다.
            _create_once(run_dir / PID_NAME, f"{own.pid} {own.starttime}\n".encode(), 0o644)
        except FileExistsError:
            return _refuse(f"the run folder was already used ({PID_NAME} exists)")
        return _run(
            run_dir, run_id, command, received, grace_seconds, linger_seconds,
            list(dict.fromkeys(expect)), subreaper,
        )
    finally:
        if subreaper and not was_subreaper:
            _set_subreaper(False)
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
    """state: missing, running, done, lost(감싸개도 DONE도 없다), invalid(DONE이 틀렸다).

    `lost`는 명령이 멈췄다는 뜻이 아니다. 감싸개만 죽고 명령은 돌고 있을 수 있다.
    """
    status: dict = {"run_id": run_dir.name}
    if not run_dir.is_dir():
        return {**status, "state": "missing"}
    recorded = _read_pid_file(run_dir)
    status["pid"] = None if recorded is None else recorded[0]
    # DONE보다 먼저 본다. 감싸개는 DONE을 쓴 뒤에 끝난다.
    running = recorded is not None and _is_this_job(*recorded, run_dir.name)
    try:
        done = read_done(run_dir)  # link는 따라가지 않고 일반 파일만 읽는다.
    except FileNotFoundError:
        status["state"] = "running" if running else "lost"
    except (ManifestError, ValueError, OSError):
        status.update(state="invalid", reason="DONE is unreadable, malformed or not a regular file")
    else:
        if done["run_id"] != run_dir.name:
            status.update(state="invalid", reason="DONE belongs to another run")
        else:
            status["state"] = "done"
            for key in ("exit_code", "status", "reason", "finished_at"):
                status[key] = done[key]
            status["outputs"] = len(done["outputs"])
    status["log_tail"] = _tail(run_dir / LOG_NAME, tail)
    return status


# --- command line ----------------------------------------------------------


def _seconds(text: str) -> float:
    try:
        return _check_seconds(float(text))
    except ValueError:
        raise argparse.ArgumentTypeError("use a number of seconds, 0 or more") from None


def _result_path(text: str) -> str:
    try:
        return check_relpath(text)
    except ManifestError:
        raise argparse.ArgumentTypeError(
            "use a plain relative path inside the results folder"
        ) from None


def main(argv: list[str] | None = None) -> int:
    parser = StrictParser(prog=f"python -m {_MODULE}")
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
    command = command_words(parser, options.command)
    if not command:
        parser.error("run needs a command after --")
    problem = _name_problem(options.run_dir, options.run_id)
    if problem is not None:
        parser.error(problem)
    return run_job(
        options.run_dir, options.run_id, command, grace_seconds=options.grace_seconds,
        linger_seconds=options.linger_seconds, expect=options.expect,
    )


if __name__ == "__main__":
    sys.exit(main())

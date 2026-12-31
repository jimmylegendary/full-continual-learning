"""CLI와 runtime을 잇는 두 길. 봉투를 주고받는 코드(`Channel`)는 하나다.

- **FIFO의 길**(`FifoLink`): 낱 명령. `fcl session start`가 지킴이(`fcl.cli.keeper`)를 분리 프로세스로
  띄우고, 지킴이가 runtime을 자식으로 띄워 FIFO 둘과 runtime의 표준 입출력 사이에서 줄을 옮긴다. 명령이
  끝나도 지킴이가 FIFO를 쥐고 있어 runtime의 입력이 닫히지 않는다.
- **pipe의 길**(`PipeLink`): `fcl script`. runtime은 그 프로세스의 자식이고 명령 여럿이 같은 pipe를 쓴다.

**통신 폴더.** 상태 폴더 경로 끝에 `.cli`를 붙인, 상태 폴더 밖 곁의 폴더다(0700). 상태 폴더 안에는
아무것도 만들지 않는다. 두 길 모두 `lock`과 `session.json`을 두고, FIFO의 길은 나머지도 둔다.

| 이름 | 뜻 |
|---|---|
| `lock` | 명령 하나가 요청을 쓰고 응답을 읽는 동안 쥐는 잠금(flock). 쥔 프로세스가 죽으면 풀린다 |
| `session.json` | 세션을 연 설정의 사본. `session resume`이 읽는다. 모델 폴더의 경로는 없다 |
| `requests`, `replies` | FIFO 둘(0600). 세션이 끝나면 없다 |
| `pids.json` | 지킴이와 runtime의 PID와 시작 시각. 세션이 끝나면 없다 |
| `runtime.log` | 지킴이와 runtime의 표준 오류. 다음 시작이 새로 쓴다 |

**섞이지 않는 응답.** 요청마다 새 `req_id`를 짓고, 다른 `req_id`의 응답은 버린다: 응답을 받기 전에 죽은
명령의 것이다. 쓰다 만 줄은 다음 명령이 앞에 붙이는 줄바꿈에서 끝나고 지킴이가 버린다.

**PID.** 번호는 다시 쓰이므로 시작 시각까지 같아야 같은 프로세스다. CLI는 자기가 띄운 자식 말고는 어떤
프로세스에도 신호를 보내지 않는다.

**실행 설정**은 이름 없는 메모리 파일(memfd)로 runtime에 넘긴다. 모델 폴더의 경로가 디스크에 남지 않는다.
"""

from __future__ import annotations

import contextlib
import errno
import fcntl
import json
import os
import re
import secrets
import select
import stat
import subprocess
import sys
import time
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from fcl.contracts.canon import json_bytes, parse_json
from fcl.contracts.errors import BAD_REQUEST, INTERNAL, ContractError, FormatError
from fcl.contracts.protocol import Request, Response, decode_line, encode_line
from fcl.runtime.manifest import ENV_ALLOWLIST
from fcl.runtime.paths import RESULTS_DIR_ENV

COMM_SUFFIX = ".cli"
LOCK = "lock"
SETTINGS = "session.json"
REQUESTS = "requests"
REPLIES = "replies"
PIDS = "pids.json"
LOG = "runtime.log"

RUNTIME = (sys.executable, "-P", "-m", "fcl.runtime.main")
KEEPER = (sys.executable, "-P", "-m", "fcl.cli.keeper")

READY = b"ready\n"
LAUNCH_LIMIT = 5.0  # 새 세션이 잠금을 기다리는 시간(초)
READY_LIMIT = 60.0  # 지킴이가 준비를 알릴 때까지(초)
GONE_LIMIT = 60.0  # shutdown에 답한 runtime이 없어질 때까지
CLOSING_LIMIT = 300.0  # 유휴 상한에서 보낸 shutdown의 답을 기다리는 시간. 저장이 든다
KILL_LIMIT = 10.0

# runtime(과 지킴이)이 받는 환경 변수의 이름. 이 밖의 것은 넘기지 않는다: shell이 둔 아무 변수에나 세계·정답
# 폴더의 경로가 들 수 있고, `session resume`은 세계 폴더를 몰라 값으로 가릴 수 없다
PASSED_ENV = frozenset((
    *ENV_ALLOWLIST,  # 결정성에 닿는 것. run manifest에 남는다(KS-05)
    RESULTS_DIR_ENV,
    "PATH", "HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "HF_HOME", "TMPDIR", "USER", "LOGNAME",
    "LANG", "LC_ALL", "LC_CTYPE", "TZ",
    "PYTHONPATH", "PYTHONPYCACHEPREFIX", "PYTHONNOUSERSITE", "PYTHONUTF8",
    "LD_LIBRARY_PATH", "CUDA_VISIBLE_DEVICES", "CUDA_DEVICE_ORDER", "PYTORCH_CUDA_ALLOC_CONF",
    "NVIDIA_VISIBLE_DEVICES", "NVIDIA_DRIVER_CAPABILITIES",
))  # fmt: skip


class NoSession(ContractError):
    """이 상태 폴더에 살아 있는 세션이 없다."""

    def __init__(self, message: str):
        super().__init__(BAD_REQUEST, message)


class RuntimeGone(ContractError):
    """응답하기 전에 runtime이 없어졌다."""

    def __init__(self, message: str = "the runtime ended before it answered"):
        super().__init__(INTERNAL, message)


class NoAnswerYet(ContractError):
    """정한 시간 안에 응답이 없다. runtime은 살아 있다."""

    def __init__(self):
        super().__init__(INTERNAL, "the runtime is busy; no answer yet")


# --- 봉투 ----------------------------------------------------------------------------------------


class Channel:
    """요청 한 줄을 쓰고 같은 `req_id`의 응답 한 줄을 읽는다."""

    def __init__(self, requests: int, replies: int, *, before: bytes = b""):
        """`before`는 요청 앞에 쓰는 bytes다: 앞 사람이 쓰다 만 줄을 끝낸다."""
        self._requests, self._replies, self._before = requests, replies, before
        self._read = bytearray()
        os.set_blocking(requests, False)
        os.set_blocking(replies, False)

    def ask(self, op: str, payload: Mapping | None = None, *, limit: float | None = None) -> Response:
        """`limit`(초) 안에 응답이 없으면 NoAnswerYet. 늦게 온 응답은 다음 요청이 버린다."""
        until = None if limit is None else time.monotonic() + limit
        request = Request(f"c{secrets.token_hex(12)}", op, payload or {})
        self._write(self._before + encode_line(request), until)
        while True:
            line = self._line(until)
            try:
                record = decode_line(line)
            except FormatError:
                continue
            # null은 상대가 요청을 읽지 못했다는 오류다
            if isinstance(record, dict) and record.get("req_id") in (request.req_id, None):
                break
        try:
            return Response.from_record(record, request)
        except ContractError as error:
            raise ContractError(INTERNAL, f"a reply outside the contract: {error.message}") from None

    def call(self, op: str, payload: Mapping | None = None, *, limit: float | None = None) -> Any:
        """성공한 응답의 `data`. 실패한 응답은 그 ContractError로 올라간다."""
        response = self.ask(op, payload, limit=limit)
        if response.error is not None:
            raise response.error
        return response.data

    def _wait(self, fd: int, event: int, until: float | None) -> None:
        poller = select.poll()
        poller.register(fd, event)
        left = None if until is None else max(0.0, until - time.monotonic()) * 1000
        if not poller.poll(left):
            raise NoAnswerYet

    def _write(self, data: bytes, until: float | None) -> None:
        view = memoryview(data)
        while view:
            try:
                view = view[os.write(self._requests, view) :]
            except BlockingIOError:
                self._wait(self._requests, select.POLLOUT, until)
            except BrokenPipeError:
                raise RuntimeGone from None

    def _line(self, until: float | None) -> bytes:
        looked = 0
        while (end := self._read.find(b"\n", looked)) < 0:
            looked = len(self._read)
            self._wait(self._replies, select.POLLIN, until)
            try:
                data = os.read(self._replies, 1 << 16)
            except BlockingIOError:
                continue
            if not data:
                raise RuntimeGone
            self._read += data
        line = bytes(self._read[: end + 1])
        del self._read[: end + 1]
        return line


# --- 프로세스 -------------------------------------------------------------------------------------


def started_at(pid: int) -> str | None:
    """그 PID의 시작 시각. 프로세스가 없거나 끝나 거두기만 남았으면 None.

    kernel의 부팅 id와, 부팅 뒤의 시각(`/proc/<pid>/stat`의 22번째 값)을 이은 글이다.
    """
    try:
        found = Path(f"/proc/{pid}/stat").read_bytes()
    except (FileNotFoundError, ProcessLookupError):
        return None
    fields = found[found.rindex(b")") + 1 :].split()  # 이름에는 빈칸과 괄호가 들 수 있다
    if fields[0] in (b"Z", b"X"):
        return None
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    return f"{boot}:{int(fields[19])}"


def is_alive(process: Mapping | None) -> bool:
    """pid 파일에 적힌 프로세스가 아직 있는가. 번호가 다시 쓰였으면 시작 시각이 다르다."""
    return process is not None and started_at(process["pid"]) == process["start"]


def runtime_environ(environ: Mapping[str, str], hidden: Sequence[Path] = ()) -> dict[str, str]:
    """runtime에 넘길 환경: `PASSED_ENV`의 이름 가운데 값에 `hidden`(세계 폴더)의 경로가 없는 것.

    목록의 이름에 사람이 세계 폴더의 경로를 넣은 것은 `hidden`이 없는 `session resume`에서 거르지 못한다(한계).
    """
    inside = [re.compile(re.escape(os.fspath(path)) + r"(?![A-Za-z0-9._-])") for path in hidden]
    return {
        name: value
        for name, value in environ.items()
        if name in PASSED_ENV and not any(path.search(value) for path in inside)
    }


def spawn_runtime(
    config: Mapping,
    environ: Mapping[str, str],
    *,
    command: Sequence[str] = RUNTIME,
    stderr: int | None = None,
) -> subprocess.Popen:
    """실행 설정을 메모리 파일로 넘겨 runtime을 자식으로 띄운다."""
    fd = os.memfd_create("fcl-run-config", os.MFD_CLOEXEC)
    try:
        with open(fd, "wb", closefd=False) as stream:
            stream.write(json_bytes(config))
        return subprocess.Popen(
            [*command, "--config", f"/proc/self/fd/{fd}"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr, bufsize=0,
            env=dict(environ), cwd="/", pass_fds=(fd,),
        )  # fmt: skip
    finally:
        os.close(fd)


def end_child(child: subprocess.Popen, limit: float = KILL_LIMIT) -> int:
    """자기 자식의 입력을 닫고 끝나기를 기다린다. 끝나지 않으면 그 PID에만 신호를 보낸다."""
    with contextlib.suppress(OSError):
        child.stdin.close()
    for act in (None, child.terminate, child.kill):
        if act is not None:
            act()
        try:
            code = child.wait(limit)
            break
        except subprocess.TimeoutExpired:
            continue
    else:
        code = child.wait()
    child.stdout.close()
    return code


# --- 통신 폴더 -------------------------------------------------------------------------------------


def comm_dir(state: Path) -> Path:
    if not state.name:
        raise FormatError("the state folder cannot be the root folder")
    return state.with_name(state.name + COMM_SUFFIX)


def _lstat(path: Path) -> os.stat_result | None:
    try:
        return os.lstat(path)
    except FileNotFoundError:
        return None


def make_comm_dir(state: Path) -> Path:
    comm = comm_dir(state)
    try:
        comm.parent.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(FileExistsError):
            comm.mkdir(mode=0o700)
        found = os.lstat(comm)
        if not stat.S_ISDIR(found.st_mode) or found.st_uid != os.geteuid():
            raise ContractError(INTERNAL, f"the {COMM_SUFFIX} folder is not a folder of this user")
        if stat.S_IMODE(found.st_mode) != 0o700:
            os.chmod(comm, 0o700)
    except OSError as error:
        raise ContractError(
            INTERNAL, f"the {COMM_SUFFIX} folder cannot be made ({_errno_name(error)})"
        ) from None
    return comm


def _errno_name(error: OSError) -> str:
    return errno.errorcode.get(error.errno, type(error).__name__)


@contextlib.contextmanager
def locked(comm: Path, *, limit: float | None = None) -> Iterator[None]:
    """명령 하나의 잠금. `limit`(초)이 있으면 그 안에 얻지 못할 때 NoAnswerYet."""
    try:
        fd = os.open(comm / LOCK, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
    except (FileNotFoundError, NotADirectoryError):
        raise NoSession("no session was started on this state folder") from None
    try:
        until = None if limit is None else time.monotonic() + limit
        while not take(fd, wait=until is None):
            if time.monotonic() >= until:
                raise NoAnswerYet
            time.sleep(0.05)
        yield
    finally:
        os.close(fd)


def is_held(comm: Path) -> bool:
    """다른 쪽이 잠금을 쥐고 있는가: 도는 명령이거나, 세션을 쥔 `fcl script`다."""
    try:
        fd = os.open(comm / LOCK, os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW)
    except (FileNotFoundError, NotADirectoryError):
        return False
    try:
        return not take(fd, wait=False)
    finally:
        os.close(fd)


def take(fd: int, *, wait: bool) -> bool:
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
    except BlockingIOError:
        return False
    return True


def read_pids(comm: Path) -> dict | None:
    """pid 파일. 없으면 None이고, 읽을 수 없는 것은 없는 것으로 치지 않는다."""
    try:
        record = parse_json((comm / PIDS).read_bytes())
        for name in ("keeper", "runtime"):
            if type(record[name]["pid"]) is not int or not isinstance(record[name]["start"], str):
                raise TypeError
    except FileNotFoundError:
        return None
    except (FormatError, KeyError, TypeError):
        raise ContractError(INTERNAL, f"{PIDS} cannot be read") from None
    return record


def write_atomically(path: Path, record: Mapping) -> None:
    made = path.with_name(f"{path.name}.{os.getpid()}.new")
    fd = os.open(made, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600)
    try:
        with open(fd, "wb") as stream:
            stream.write(json_bytes(record) + b"\n")
        os.replace(made, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(made)
        raise


def clear(comm: Path) -> None:
    """세션이 끝난 뒤의 FIFO와 pid 파일을 지운다. pid 파일이 마지막이다: 그 앞까지는 산 세션이다."""
    for name in (REQUESTS, REPLIES, PIDS):
        with contextlib.suppress(FileNotFoundError):
            os.unlink(comm / name)


@contextlib.contextmanager
def _free(comm: Path) -> Iterator[None]:
    """새 세션이 쓸 통신 폴더의 잠금. 산 세션이 있으면 거부하고, 죽은 세션이 남긴 것은 치운다."""
    with contextlib.ExitStack() as held:
        try:
            held.enter_context(locked(comm, limit=LAUNCH_LIMIT))
        except NoAnswerYet:
            raise FormatError("another command is using this state folder") from None
        if any(is_alive(process) for process in (read_pids(comm) or {}).values()):
            raise FormatError("a live session is on this state folder; stop it first")
        clear(comm)
        yield


# --- 두 길 ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Launch:
    """runtime 하나를 띄우는 데 드는 것."""

    config: Mapping  # 실행 설정(`fcl.runtime.config`)
    environ: Mapping[str, str]
    idle_timeout: int | None = None  # 초. FIFO의 길에서만 쓴다


class Link(Protocol):
    """명령이 두 길을 가리지 않고 쓰는 것. 상태 폴더 하나에 세션은 하나다."""

    def check(self, environ: Mapping[str, str]) -> None:
        """이 환경에서 세션을 띄워도 되는가."""

    def launch(self, state: Path, launch: Launch) -> contextlib.AbstractContextManager[Channel]:
        """새 runtime을 띄우고 잠금을 쥔 채 `Channel`을 준다."""

    def attach(
        self, state: Path, *, limit: float | None = None
    ) -> contextlib.AbstractContextManager[Channel]:
        """떠 있는 runtime에 잠금을 쥐고 붙는다. 없으면 NoSession, 죽어 있으면 RuntimeGone."""

    def end(self, state: Path) -> None:
        """shutdown에 답한 runtime이 없어질 때까지 기다리고 치운다. `with` 안에서 부른다."""


class FifoLink:
    """통신 폴더의 FIFO로 분리된 지킴이에게 말한다."""

    def __init__(
        self,
        *,
        command: Sequence[str] = RUNTIME,
        closing_limit: float = CLOSING_LIMIT,
        gone_limit: float = GONE_LIMIT,
    ):
        self._command, self._closing_limit = tuple(command), closing_limit
        self._gone_limit = gone_limit
        self._known: dict[Path, tuple[Mapping, ...]] = {}  # 통신 폴더마다 채널을 열며 읽은 프로세스

    def check(self, environ: Mapping[str, str]) -> None:
        if RESULTS_DIR_ENV in environ:
            raise FormatError(
                f"{RESULTS_DIR_ENV} is set (a remote job): a FIFO and a process that stays would make "
                "the job INVALID; use fcl script"
            )

    @contextlib.contextmanager
    def launch(self, state: Path, launch: Launch) -> Iterator[Channel]:
        comm = make_comm_dir(state)
        with _free(comm):
            keeper = self._start_keeper(comm, launch)
            with contextlib.ExitStack() as opened:
                try:
                    channel = opened.enter_context(self._open(comm))
                except NoSession:  # 지킴이가 벌써 치웠고 끝나는 중이다
                    end_child(keeper)
                    raise RuntimeGone(f"the runtime ended while it was starting; see {LOG}") from None
                finally:
                    keeper.returncode = 0  # 이 명령보다 오래 산다. 끝을 기다리지 않는다
                yield channel

    def _start_keeper(self, comm: Path, launch: Launch) -> subprocess.Popen:
        """준비를 알린 지킴이. 끝을 기다릴지는 부른 쪽이 정한다."""
        settings = {
            "comm": os.fspath(comm),
            "command": list(self._command),
            "config": launch.config,
            "idle_timeout": launch.idle_timeout,
            "closing_limit": self._closing_limit,
        }
        log = os.open(
            comm / LOG,
            os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_APPEND | os.O_NOFOLLOW | os.O_CLOEXEC,
            0o600,
        )
        try:
            keeper = subprocess.Popen(
                KEEPER, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, bufsize=0,
                env=dict(launch.environ), cwd="/", start_new_session=True,
            )  # fmt: skip
        finally:
            os.close(log)
        with contextlib.suppress(BrokenPipeError):
            keeper.stdin.write(json.dumps(settings).encode())
        with contextlib.suppress(BrokenPipeError):
            keeper.stdin.close()
        ready = select.select([keeper.stdout], [], [], READY_LIMIT)[0]
        if ready and keeper.stdout.readline() == READY:
            keeper.stdout.close()
            return keeper
        end_child(keeper)
        clear(comm)
        raise ContractError(INTERNAL, f"the session keeper did not start; see {LOG}")

    @contextlib.contextmanager
    def attach(self, state: Path, *, limit: float | None = None) -> Iterator[Channel]:
        comm = comm_dir(state)
        if _lstat(comm / REQUESTS) is None:  # 잠금은 script나 막 여는 명령이 쥐고 있을 수 있다
            raise NoSession("no live session is on this state folder")
        with locked(comm, limit=limit), self._open(comm) as channel:
            yield channel

    @contextlib.contextmanager
    def _open(self, comm: Path) -> Iterator[Channel]:
        # FIFO를 열기 앞에 읽는다: 지킴이는 pid 파일을 마지막에 지우므로, 채널이 열렸다면 그 앞의 pid 파일은
        # 그 세션의 것이다. 읽지 못해도 붙는 데는 상관이 없다
        with contextlib.suppress(ContractError, OSError):
            if found := read_pids(comm):
                self._known[comm] = tuple(found.values())
        with contextlib.ExitStack() as opened:
            fds = []
            for name, way in ((REQUESTS, os.O_WRONLY), (REPLIES, os.O_RDONLY)):
                fds.append(_open_fifo(comm / name, way))
                opened.callback(os.close, fds[-1])
            yield Channel(*fds, before=b"\n")

    def end(self, state: Path) -> None:
        """지킴이는 pid 파일을 지운 뒤에 끝난다. 그 파일이 벌써 없어도 채널을 열 때 읽은 프로세스를 기다린다."""
        comm, until = comm_dir(state), time.monotonic() + self._gone_limit
        processes = (*self._known.get(comm, ()), *(read_pids(comm) or {}).values())
        while (
            any(is_alive(process) for process in processes)
            or any(_lstat(comm / name) for name in (REQUESTS, REPLIES, PIDS))
        ):  # fmt: skip
            if time.monotonic() >= until:
                raise ContractError(INTERNAL, "the runtime answered shutdown but does not end")
            time.sleep(0.02)
        self._known.pop(comm, None)


def _open_fifo(path: Path, way: int) -> int:
    """읽는 쪽이 없는 FIFO를 쓰려고 열어도 기다리지 않는다: ENXIO이고, 지킴이가 없다는 뜻이다."""
    try:
        fd = os.open(path, way | os.O_NONBLOCK | os.O_CLOEXEC | os.O_NOFOLLOW)
    except FileNotFoundError:
        raise NoSession("no live session is on this state folder") from None
    except OSError as error:
        if error.errno != errno.ENXIO:
            raise
        raise RuntimeGone("the session keeper is gone without closing the session") from None
    if not stat.S_ISFIFO(os.fstat(fd).st_mode):
        os.close(fd)
        raise ContractError(INTERNAL, f"{path.name} is not a FIFO")
    return fd


class PipeLink:
    """이 프로세스가 runtime의 표준 입출력을 pipe로 쥔다. 상태 폴더마다 자식 하나다.

    같은 상태 폴더를 낱 명령이 쓰지 못하게 `lock`을 세션이 끝날 때까지 쥔다.
    """

    def __init__(self, *, command: Sequence[str] = RUNTIME):
        self._command = tuple(command)
        self._live: dict[Path, tuple[subprocess.Popen, Channel, contextlib.ExitStack]] = {}

    def check(self, environ: Mapping[str, str]) -> None:
        pass  # 원격에서도 된다: 끝나면 프로세스도 FIFO도 남지 않는다

    @property
    def states(self) -> tuple[Path, ...]:
        """runtime이 떠 있는 상태 폴더."""
        return tuple(self._live)

    def pid(self, state: Path) -> int:
        return self._live[state][0].pid

    @contextlib.contextmanager
    def launch(self, state: Path, launch: Launch) -> Iterator[Channel]:
        if state in self._live:
            raise FormatError("a live session is on this state folder; stop it first")
        comm = make_comm_dir(state)
        with contextlib.ExitStack() as held:
            held.enter_context(_free(comm))
            child = spawn_runtime(launch.config, launch.environ, command=self._command)
            channel = Channel(child.stdin.fileno(), child.stdout.fileno())
            self._live[state] = (child, channel, held.pop_all())
        yield channel

    @contextlib.contextmanager
    def attach(self, state: Path, *, limit: float | None = None) -> Iterator[Channel]:
        if state not in self._live:
            raise NoSession("no live session of this script is on this state folder")
        yield self._live[state][1]

    def end(self, state: Path) -> None:
        child, _, held = self._live.pop(state)
        with held:
            end_child(child, GONE_LIMIT)


@contextlib.contextmanager
def one_shot(launch: Launch, *, command: Sequence[str] = RUNTIME) -> Iterator[Channel]:
    """세션을 열지 않는 요청을 위한 runtime. 나갈 때 끝낸다. 파일을 만들지 않는다."""
    child = spawn_runtime(launch.config, launch.environ, command=command)
    try:
        channel = Channel(child.stdin.fileno(), child.stdout.fileno())
        yield channel
        channel.call("shutdown")
    finally:
        end_child(child)


def is_message(line: bytes) -> bool:
    """지킴이가 runtime에 넘길 줄인가. 쓰다 만 줄은 완결된 JSON 객체가 아니다."""
    try:
        return isinstance(decode_line(line), dict)
    except FormatError:
        return False

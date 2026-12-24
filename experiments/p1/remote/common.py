"""가림, 원격 도구 부르기, `session.json`.

접속값(host, 사용자, 키 파일, known_hosts, 원격 폴더)은 읽어 적거나 출력하지 않는다. 원격
도구와 원격 기계가 낸 글, 우리가 적는 값은 모두 `Redactor`를 거친다. 표준 출력과 표준
오류도 같다. 원격 도구가 화면에 바로 내보내던 ssh·rsync의 출력도 붙잡아 가린 뒤 표준
오류로 내보낸다(그래서 긴 단계에서는 그 단계가 끝난 뒤에 보인다).

`session.json`은 결과 폴더에 하나이고 인스턴스 하나의 기록이다. M07의 `tables --session`이
읽는 key는 `timings_s`, `probe`, `timings_method`다. 앞 기록은 지우지 않는다. 잰 것은
모두 `steps`와 `runs`에 덧붙인다. 맨 위의 `timings_s`는 처음 잰 값이 남고(같은 인스턴스를
다시 준비하면 이미 있는 것을 다시 받지 않아 시간이 뜻을 잃는다), `probe`는 새로 읽은
값이 있으면 그것을 보인다.
"""

from __future__ import annotations

import fcntl
import io
import json
import os
import re
import subprocess
import tempfile
import traceback
from collections.abc import Callable, Mapping, Sequence
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from dataclasses import dataclass
from pathlib import Path

from fcl.runtime.remote import cli as remote_cli
from fcl.runtime.remote.connection import ENV_PREFIX, Connection

# 종료 코드
OK = 0
FAILED = 1
USAGE = 2
RUN_NOT_OK = 3  # 사본은 DONE과 같은데 run이 OK가 아니다
TIMED_OUT = 4  # watch의 최대 시간. 원격 작업은 끊지 않는다
UNSETTLED = 5  # run이 lost, invalid, missing이다. 명령이 멈췄다는 뜻이 아니다

SCHEMA_VERSION = "fcl.p1a.session/v0"
SESSION_NAME = "session.json"
TIMING_KEYS = ("request_to_reachable", "environment", "download_s135", "download_s360")
PROBE_KEYS = ("os_release", "uname", "nvidia_smi", "python3", "nproc", "free", "df")
HIDDEN = "[가림]"

_OCTET = r"(?:25[0-5]|2[0-4]\d|1?\d?\d)"
_IPV4 = re.compile(rf"(?<![\d])(?<!\d\.){_OCTET}(?:\.{_OCTET}){{3}}(?!\.?\d)")
_GPU_UUID = re.compile(r"GPU-[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")


class Redactor:
    """접속값과 IPv4 주소, GPU UUID를 `[가림]`으로 바꾼다. 두 번 거쳐도 같다."""

    def __init__(self, connection: Connection, environ: Mapping[str, str]) -> None:
        paths = [connection.key_file, connection.known_hosts]
        paths += [environ.get(ENV_PREFIX + name) for name in ("KEY_FILE", "KNOWN_HOSTS")]
        rules = [(re.escape(p), HIDDEN) for p in sorted(set(filter(None, paths)), key=len,
                                                        reverse=True)]  # fmt: skip
        # 원격 폴더는 정해 준 때만 가린다(기본 이름은 누구나 안다).
        if environ.get(ENV_PREFIX + "DIR"):
            folder = re.escape(connection.remote_dir)
            rules.append((rf"(?<![A-Za-z0-9_.-]){folder}(?![A-Za-z0-9_-])", HIDDEN))
        rules.append((re.escape(connection.host), HIDDEN))
        user = re.escape(connection.user)
        rules.append((rf"(?<![A-Za-z0-9_]){user}(?![A-Za-z0-9_])", HIDDEN))
        self._rules = [(re.compile(pattern), new) for pattern, new in rules]
        self._rules += [(_IPV4, HIDDEN), (_GPU_UUID, HIDDEN)]

    def __call__(self, text: str) -> str:
        for pattern, new in self._rules:
            text = pattern.sub(new, text)
        return text

    def deep(self, value):
        """사전과 목록 안의 글자를 모두 거친 사본. key는 그대로 둔다."""
        if isinstance(value, str):
            return self(value)
        if isinstance(value, Mapping):
            return {key: self.deep(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.deep(item) for item in value]
        return value


def write_atomic(path: Path, text: str) -> None:
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        stream.write(text)
    os.replace(name, path)


class SessionError(Exception):
    """`session.json`을 읽을 수 없다. 덮어쓰면 앞 기록을 잃으므로 멈춘다."""


def _blank() -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "run_id": None,
        "code_commit": None,
        "timings_s": dict.fromkeys(TIMING_KEYS),
        "timings_method": None,
        "probe": dict.fromkeys(PROBE_KEYS),
        "probe_errors": {},
        "steps": [],
        "runs": {},
    }


class Session:
    """`<결과 폴더>/session.json`. 쓰기마다 잠그고 다시 읽은 뒤 원자적으로 바꾼다.

    받은 값은 `clean`(가림)을 거쳐 적는다. 이미 있던 글자는 손대지 않는다.
    """

    def __init__(self, folder: Path, clean: Callable) -> None:
        self.path = folder / SESSION_NAME
        self._lock = folder / f".{SESSION_NAME}.lock"
        self._clean = clean

    def read(self) -> dict:
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return _blank()
        except (OSError, UnicodeDecodeError) as error:
            raise SessionError(f"{SESSION_NAME}을 읽을 수 없다: {type(error).__name__}") from None
        try:
            found = json.loads(text)
        except ValueError:
            found = None
        if not isinstance(found, dict):
            raise SessionError(f"{SESSION_NAME}이 JSON 객체가 아니다")
        blank = _blank()
        for key, value in blank.items():
            found.setdefault(key, value)
            if type(found[key]) is not type(value) and isinstance(value, (dict, list)):
                raise SessionError(f"{SESSION_NAME}의 {key}의 모양이 다르다")
        return found

    @contextmanager
    def _changing(self):
        with open(self._lock, "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            record = self.read()
            yield record
            write_atomic(self.path, json.dumps(record, ensure_ascii=False, indent=2) + "\n")

    def add_step(self, entry: Mapping) -> None:
        with self._changing() as record:
            record["run_id"] = entry["run_id"]
            record["steps"].append(self._clean(dict(entry)))

    def set_probe(self, values: Mapping, errors: Mapping) -> None:
        with self._changing() as record:
            for key, value in self._clean(dict(values)).items():
                if value is not None:
                    record["probe"][key] = value
                    record["probe_errors"].pop(key, None)
                else:
                    record["probe"].setdefault(key, None)
                if key in errors and (value is not None or record["probe"][key] is None):
                    record["probe_errors"][key] = self._clean(errors[key])

    def set_timing(self, key: str, seconds: float) -> None:
        with self._changing() as record:
            if record["timings_s"].get(key) is None:
                record["timings_s"][key] = seconds

    def set_timings_method(self, text: str) -> None:
        with self._changing() as record:
            record["timings_method"] = self._clean(text)

    def set_code_commit(self, commit: str) -> None:
        with self._changing() as record:
            record["code_commit"] = self._clean(commit)

    def record_run(self, run_id: str, **fields) -> None:
        with self._changing() as record:
            record["runs"].setdefault(run_id, {}).update(self._clean(fields))

    def append_fetch(self, run_id: str, entry: Mapping) -> None:
        with self._changing() as record:
            run = record["runs"].setdefault(run_id, {})
            run.setdefault("fetches", []).append(self._clean(dict(entry)))


@dataclass
class Context:
    """한 번의 명령이 쓰는 것. 시계와 runner는 시험이 바꿔 넣는다."""

    environ: Mapping[str, str]
    runner: Callable
    clock: Callable[[], float]
    sleep: Callable[[float], None]
    now: Callable[[], str]
    stdout: io.TextIOBase
    stderr: io.TextIOBase
    connection: Connection
    redact: Redactor
    results: Path
    run_id: str
    session: Session
    accept_new_host_key: bool = False

    def say(self, text: str) -> None:
        print(self.redact(text), file=self.stdout, flush=True)

    def warn(self, text: str) -> None:
        print(self.redact(text), file=self.stderr, flush=True)

    @contextmanager
    def step(self, name: str):
        """단계의 시작·끝 시각을 `steps`에 남긴다. 예외로 끝나면 exit_code는 null이다."""
        entry = {"step": name, "run_id": self.run_id, "started_at": self.now(),
                 "finished_at": None, "elapsed_s": None, "exit_code": None}  # fmt: skip
        started = self.clock()
        try:
            yield entry
        finally:
            entry["finished_at"] = self.now()
            entry["elapsed_s"] = round(self.clock() - started, 3)
            self.session.add_step(entry)

    def remote(self, script: str) -> subprocess.CompletedProcess:
        """원격 shell에서 script를 돌린다. 출력은 붙잡아 돌려준다(가리지 않은 글)."""
        return self.runner(self.connection.ssh(script), True)

    def _tool_runner(self, argv: Sequence[str], capture: bool) -> subprocess.CompletedProcess:
        result = self.runner(argv, True)
        if not capture:  # 원격 도구가 화면에 바로 내보내려던 출력
            text = (result.stdout or "") + (result.stderr or "")
            if text:
                print(self.redact(text.rstrip("\n")), file=self.stderr, flush=True)
        return result


class _LineRelay(io.TextIOBase):
    """원격 도구의 표준 출력·오류를 줄마다 받아 시각을 적고 가려서 내보낸다."""

    def __init__(self, sink, redact: Callable[[str], str], clock: Callable[[], float]) -> None:
        self._sink, self._redact, self._clock = sink, redact, clock
        self._buffer = ""
        self.lines: list[tuple[float, str]] = []  # (시각, 가리지 않은 줄)

    def writable(self) -> bool:
        return True

    def write(self, text: str) -> int:
        self._buffer += text
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            self._emit(line)
        return len(text)

    def finish(self) -> None:
        if self._buffer:
            self._emit(self._buffer)
            self._buffer = ""

    def _emit(self, line: str) -> None:
        self.lines.append((self._clock(), line))
        if self._sink is not None:
            print(self._redact(line), file=self._sink, flush=True)


@dataclass(frozen=True)
class ToolResult:
    code: int
    lines: list[tuple[float, str]]  # 표준 출력
    errors: list[str]  # 표준 오류(가린 글)

    @property
    def text(self) -> str:
        return "\n".join(line for _, line in self.lines)


def call_tool(
    context: Context, command: list[str], *, echo: bool = False, hold_errors: bool = False
) -> ToolResult:
    """`fcl.runtime.remote`의 명령 하나. `echo`면 표준 출력의 줄도 가려서 내보낸다.

    `hold_errors`면 표준 오류의 줄을 바로 내보내지 않는다. 부른 쪽이 `errors`에서 골라
    내보낸다. 호출이 SIGTERM으로 끝나면 붙잡은 줄을 여기서 모두 내보낸다.
    """
    if context.accept_new_host_key:
        command = [command[0], "--accept-new-host-key", *command[1:]]
    # 결과 폴더는 이 러너가 인자로 정한다. 환경 변수의 값이 끼어들지 않게 뺀다.
    environ = {k: v for k, v in context.environ.items() if k != ENV_PREFIX + "RESULTS_DIR"}
    out = _LineRelay(context.stdout if echo else None, context.redact, context.clock)
    err = _LineRelay(None if hold_errors else context.stderr, context.redact, context.clock)
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = remote_cli.main(command, environ=environ, runner=context._tool_runner)
        except SystemExit as stop:
            if stop.code == 143:  # SIGTERM. 삼키지 않는다.
                if hold_errors:  # 붙잡은 줄을 잃지 않는다.
                    err.finish()
                    for _, line in err.lines:
                        context.warn(line)
                raise
            code = stop.code if isinstance(stop.code, int) else FAILED
        except Exception:
            traceback.print_exc()
            code = FAILED
    out.finish()
    err.finish()
    return ToolResult(code, out.lines, [context.redact(line) for _, line in err.lines])


def last_json(result: ToolResult) -> dict | None:
    """표준 출력의 전체, 아니면 마지막 줄의 JSON 객체."""
    candidates = [result.text, result.lines[-1][1] if result.lines else ""]
    for text in candidates:
        try:
            found = json.loads(text)
        except ValueError:
            continue
        if isinstance(found, dict):
            return found
    return None

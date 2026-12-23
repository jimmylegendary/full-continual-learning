"""접속 정보와 ssh·rsync 인자 목록."""

from __future__ import annotations

import os
import re
import shlex
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from fcl.runtime.manifest import is_run_id

ENV_PREFIX = "FCL_REMOTE_"
DEFAULT_REMOTE_DIR = "fcl-remote"

_HOST = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]*")
_USER = re.compile(r"[A-Za-z_][A-Za-z0-9._-]*")
_REMOTE_DIR = re.compile(r"/?[A-Za-z0-9._][A-Za-z0-9._-]*(/[A-Za-z0-9._-]+)*")
# ssh가 값 안에서 따로 해석하는 문자. 키와 known_hosts 경로에 있으면 거부한다.
_UNSAFE_LOCAL_PATH = re.compile(r"[\s\"'%$]")

Runner = Callable[[Sequence[str], bool], subprocess.CompletedProcess]


class RemoteError(Exception):
    """원격 작업을 할 수 없거나 실패했다."""


class UsageError(RemoteError):
    """인자나 환경 변수가 모자라거나 잘못됐다."""


def subprocess_runner(argv: Sequence[str], capture: bool) -> subprocess.CompletedProcess:
    return subprocess.run(list(argv), check=False, text=True, capture_output=capture)


def check_run_id(run_id: str) -> str:
    """원격 명령을 만들기 전에 run id를 거른다. 규칙은 `fcl.runtime.manifest`에 있다."""
    if not is_run_id(run_id):
        raise UsageError(
            "run id: letters, digits, '_' and '-' only, starting with a letter or digit, "
            "at most 128, not shaped like a key"
        )
    return run_id


@dataclass(frozen=True)
class Connection:
    host: str
    port: int
    user: str
    key_file: str
    known_hosts: str
    remote_dir: str
    accept_new_host_key: bool = False

    @property
    def destination(self) -> str:
        return f"{self.user}@{self.host}"

    def ssh_base(self) -> list[str]:
        policy = "accept-new" if self.accept_new_host_key else "yes"
        options = [
            "IdentitiesOnly=yes",
            f"UserKnownHostsFile={self.known_hosts}",
            "GlobalKnownHostsFile=/dev/null",
            f"StrictHostKeyChecking={policy}",
            "BatchMode=yes",
            "ConnectTimeout=20",
            "ServerAliveInterval=15",
            "ServerAliveCountMax=8",
        ]
        argv = ["ssh", "-F", "/dev/null", "-i", self.key_file, "-p", str(self.port)]
        for option in options:
            argv += ["-o", option]
        return argv

    def ssh(self, script: str) -> list[str]:
        """원격 shell에서 `script`를 돌리는 ssh 인자 목록."""
        return [*self.ssh_base(), self.destination, script]

    def rsync(self, *arguments: str) -> list[str]:
        return ["rsync", "-e", shlex.join(self.ssh_base()), *arguments]

    def remote_path(self, relative: str) -> str:
        """rsync의 원격 인자. `relative`는 원격 폴더 아래의 경로다."""
        return f"{self.destination}:{self.remote_dir}/{relative}"


def resolve_connection(options: object, environ: Mapping[str, str]) -> Connection:
    """인자(`options`)를 먼저, 없으면 `FCL_REMOTE_*` 환경 변수를 읽는다. 기본 접속값은 없다."""

    def pick(name: str) -> str | None:
        value = getattr(options, name, None)
        if value is None:
            value = environ.get(ENV_PREFIX + name.upper())
        return None if value in (None, "") else str(value)

    names = ("host", "port", "user", "key_file", "known_hosts")
    values = {name: pick(name) for name in names}
    missing = [
        f"--{name.replace('_', '-')} ({ENV_PREFIX}{name.upper()})"
        for name, value in values.items()
        if value is None
    ]
    if missing:
        raise UsageError("missing connection information: " + ", ".join(missing))

    if not _HOST.fullmatch(values["host"]):
        raise UsageError("host: not a host name or IPv4 address")
    if not _USER.fullmatch(values["user"]):
        raise UsageError("user: not a user name")
    port_text = values["port"]
    if not (port_text.isdigit() and 0 < int(port_text) < 65536):
        raise UsageError("port: not a TCP port number")
    for name in ("key_file", "known_hosts"):
        values[name] = os.path.abspath(os.path.expanduser(values[name]))
        if _UNSAFE_LOCAL_PATH.search(values[name]):
            raise UsageError(f"{name}: whitespace, quotes, '%' and '$' are not supported")

    accept_new = bool(getattr(options, "accept_new_host_key", False))
    if not Path(values["key_file"]).is_file():
        raise UsageError("key file: no such file")
    if not accept_new and not Path(values["known_hosts"]).is_file():
        raise UsageError("known_hosts: no such file (see --accept-new-host-key)")

    remote_dir = (pick("dir") or DEFAULT_REMOTE_DIR).rstrip("/")
    if not _REMOTE_DIR.fullmatch(remote_dir) or ".." in remote_dir.split("/"):
        raise UsageError("remote dir: use a plain path without spaces or '..'")

    return Connection(
        host=values["host"],
        port=int(port_text),
        user=values["user"],
        key_file=values["key_file"],
        known_hosts=values["known_hosts"],
        remote_dir=remote_dir,
        accept_new_host_key=accept_new,
    )


def enter_root(connection: Connection) -> str:
    """원격 script의 앞머리: 원격 폴더의 절대 경로를 `$root`에 둔다."""
    return f'set -eu\nroot=$(cd {shlex.quote(connection.remote_dir)} && pwd)\n'


def run_step(runner: Runner, argv: Sequence[str], name: str, capture: bool = False):
    try:
        result = runner(argv, capture)
    except OSError as error:
        raise RemoteError(f"{name}: {argv[0]} could not run: {error.strerror}") from None
    if result.returncode != 0:
        detail = (result.stderr or "").strip() if capture else ""
        message = f"{name} failed with exit code {result.returncode}"
        raise RemoteError(f"{message}\n{detail}" if detail else message)
    return result

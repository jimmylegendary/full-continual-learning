"""지킴이: 낱 명령들이 돌아가며 쓰는 runtime 하나를 살려 두는 분리 프로세스(`fcl.cli.transport`).

`fcl session start`가 띄우고 표준 입력으로 설정을 준다. 사람이 부르는 명령이 아니다. runtime을 자식으로
띄우고, 통신 폴더의 FIFO 둘과 runtime의 표준 입출력 사이에서 줄을 옮긴다. FIFO 둘을 읽기와 쓰기로 함께
열어 두므로 명령이 끝나도 어느 쪽도 닫히지 않는다.

- 요청은 완결된 JSON 객체인 줄만 넘긴다. 죽은 명령이 쓰다 만 줄은 여기서 사라진다.
- runtime이 끝나면(shutdown, 오류, 강제 종료) 남은 응답을 넘기고 FIFO와 pid 파일을 지우고 끝난다.
- 지킴이가 강제로 끝나면 runtime은 표준 입력의 끝을 보고 스스로 끝난다. FIFO와 pid 파일은 남고, 다음
  시작이 pid 파일의 시작 시각으로 죽은 것을 알아보고 치운다.
- 마지막 명령 뒤 유휴 상한이 지나면 잠금을 쥐고 shutdown을 보낸다. 요청을 처리하는 중이거나 잠금을 쥔
  명령이 있으면 유휴가 아니다. 정한 시간 안에 끝나지 않으면 자기 자식의 PID에만 신호를 보낸다.
"""

from __future__ import annotations

import contextlib
import json
import os
import select
import subprocess
import sys
import time
from pathlib import Path

from fcl.cli import transport
from fcl.contracts.protocol import Request, encode_line

_BUSY_LOOK = 1.0  # 잠금을 쥔 명령이 끝났는지 다시 보는 간격(초)
_LONGEST_SLEEP = 3600.0  # poll이 받는 시간에는 끝이 있다. 그보다 긴 유휴 상한은 나누어 기다린다
_FLUSH_LIMIT = 5.0  # runtime이 끝난 뒤 남은 응답을 넘기는 시간


def _note(text: str) -> None:
    print(f"keeper: {text}", file=sys.stderr, flush=True)


class Relay:
    def __init__(
        self,
        requests: int,
        replies: int,
        child: subprocess.Popen,
        *,
        lock: Path,
        idle_timeout: float,
        closing_limit: float,
    ):
        self._requests, self._replies, self._child = requests, replies, child
        self._child_in, self._child_out = child.stdin.fileno(), child.stdout.fileno()
        os.set_blocking(self._child_in, False)
        os.set_blocking(self._child_out, False)
        self._lock_path, self._lock = lock, None
        self._idle_timeout, self._closing_limit = idle_timeout, closing_limit
        self._partial = bytearray()  # 아직 끝나지 않은 요청 줄
        self._to_child, self._to_client = bytearray(), bytearray()
        self._waiting = 0  # 넘긴 요청 가운데 응답이 없는 것
        self._busy = False  # 유휴 상한이 지났지만 명령 하나가 잠금을 쥐고 있었다
        self._last = time.monotonic()
        self._until: float | None = None  # shutdown을 보냈으면 자식을 기다리는 끝

    def run(self) -> None:
        """runtime이 끝날 때까지 돈다."""
        while self._turn():
            pass
        self._flush()

    def _turn(self) -> bool:
        poller = select.poll()
        poller.register(self._child_out, select.POLLIN)
        if self._until is None:
            poller.register(self._requests, select.POLLIN)
        if self._to_child:
            poller.register(self._child_in, select.POLLOUT)
        if self._to_client:
            poller.register(self._replies, select.POLLOUT)
        ready = dict(poller.poll(self._sleep()))
        if self._requests in ready:
            self._take_requests()
        if self._child_in in ready:
            try:
                _write(self._child_in, self._to_child)
            except BrokenPipeError:
                self._to_child.clear()  # runtime이 끝나는 중이다. 출력의 끝이 곧 온다
        if self._child_out in ready and not self._take_replies():
            return False
        if self._replies in ready:
            _write(self._replies, self._to_client)
        return self._look_at_the_clock()

    def _sleep(self) -> float | None:
        """다음 일까지의 시간(ms). None이면 줄이 올 때까지."""
        now = time.monotonic()
        if self._until is not None:
            left = self._until - now
        elif self._waiting:
            return None
        else:
            left = _BUSY_LOOK if self._busy else self._last + self._idle_timeout - now
        return min(max(0.0, left), _LONGEST_SLEEP) * 1000 + 1

    def _take_requests(self) -> None:
        self._partial += os.read(self._requests, 1 << 16)
        *whole, rest = bytes(self._partial).split(b"\n")
        self._partial = bytearray(rest)
        for line in whole:
            if transport.is_message(line):
                self._send(line + b"\n")
            elif line.strip():
                _note("a broken request line was dropped")

    def _send(self, line: bytes) -> None:
        self._to_child += line
        self._waiting += 1
        self._last = time.monotonic()

    def _take_replies(self) -> bool:
        """runtime의 출력이 끝났으면 거짓."""
        data = os.read(self._child_out, 1 << 16)
        self._to_client += data
        self._waiting = max(0, self._waiting - data.count(b"\n"))
        self._last = time.monotonic()
        return bool(data)

    def _look_at_the_clock(self) -> bool:
        now = time.monotonic()
        if self._until is not None:
            if now < self._until:
                return True
            _note("the runtime did not answer the shutdown in time")
            return False
        if self._waiting or not (self._busy or now - self._last >= self._idle_timeout):
            return True
        lock = os.open(self._lock_path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
        if not transport.take(lock, wait=False):
            os.close(lock)
            self._busy = True
        elif self._busy or select.select([self._requests], [], [], 0)[0]:
            os.close(lock)  # 명령이 막 끝났거나 요청을 남겼다. 여기서부터 다시 센다
            self._busy, self._last = False, now
        else:
            self._lock = lock  # 끝날 때까지 쥔다
            _note(f"idle for {self._idle_timeout} s; closing the session")
            self._until = now + self._closing_limit
            self._send(encode_line(Request("keeper-idle", "shutdown", {})))
        return True

    def _flush(self) -> None:
        """기다리는 명령이 있으면 남은 응답을 받아 간다. 없으면 FIFO가 차는 데서 멈춘다."""
        until = time.monotonic() + _FLUSH_LIMIT
        while self._to_client and (left := until - time.monotonic()) > 0:
            if select.select([], [self._replies], [], left)[1]:
                _write(self._replies, self._to_client)


def _write(fd: int, data: bytearray) -> None:
    with contextlib.suppress(BlockingIOError):
        del data[: os.write(fd, data)]


def main() -> int:
    settings = json.load(sys.stdin)
    comm = Path(settings["comm"])
    fds = []
    for name in (transport.REQUESTS, transport.REPLIES):
        os.mkfifo(comm / name, 0o600)
        fds.append(os.open(comm / name, os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC))
    child = transport.spawn_runtime(settings["config"], os.environ, command=settings["command"])
    try:
        record = {
            name: {"pid": pid, "start": transport.started_at(pid) or ""}
            for name, pid in (("keeper", os.getpid()), ("runtime", child.pid))
        }
        transport.write_atomically(comm / transport.PIDS, record)
        os.write(1, transport.READY)
        null = os.open(os.devnull, os.O_RDWR)
        os.dup2(null, 1)  # `session start`가 기다리는 pipe를 놓는다
        Relay(
            *fds, child, lock=comm / transport.LOCK, idle_timeout=settings["idle_timeout"],
            closing_limit=settings["closing_limit"],
        ).run()  # fmt: skip
    finally:
        code = transport.end_child(child)
        _note(f"the runtime ended with the exit code {code}")
        transport.clear(comm)
    return 0


if __name__ == "__main__":
    sys.exit(main())

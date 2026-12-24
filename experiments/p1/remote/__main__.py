"""원격 러너의 명령줄.

    python -m experiments.p1.remote probe|prepare|launch|watch|collect|all \\
        --run-id <id> --results-dir <폴더> [-- <인스턴스에서 돌 명령>]

종료 코드와 결과 폴더의 파일은 `--help`에 있다.
"""

from __future__ import annotations

import argparse
import math
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from experiments.p1.remote import steps
from experiments.p1.remote.common import (
    FAILED,
    OK,
    USAGE,
    Context,
    Redactor,
    Session,
    SessionError,
)
from experiments.p1.spk1.common.shard import ShardError, check_output_root
from fcl.runtime.facts import utc_now
from fcl.runtime.manifest import ManifestError, check_relpath
from fcl.runtime.remote.connection import (
    RemoteError,
    UsageError,
    check_run_id,
    resolve_connection,
)

PROG = "python -m experiments.p1.remote"
DEFAULT_INTERVAL_S = 30 * 60.0
DEFAULT_MAX_WAIT_S = 24 * 60 * 60.0

# launch가 0이 아닌 코드로 끝났을 때의 순서. 줄마다 문장 하나라 문장 안에서 줄이 나뉘지 않는다.
_LAUNCH_NOTE = """\
launch(또는 all의 launch 단계)가 0이 아닌 코드로 끝났으면 원격 작업이 이미 떴을 수 있다.
다른 run id로 다시 띄우지 말고 같은 run id로 watch를 부른다.
watch가 5로 끝나고 상태가 missing이면 그 run은 뜨지 않은 것이다.
"""

_HELP = """\
이미 있는 인스턴스에서 준비, 실행, 회수를 한다. 인스턴스를 만들거나 없애는 명령은 없다.
결과를 다 받았다는 표지를 본 사람이 인스턴스를 끝낸다.

접속 정보는 원격 도구와 같은 환경 변수로만 받는다: FCL_REMOTE_HOST, FCL_REMOTE_PORT,
FCL_REMOTE_USER, FCL_REMOTE_KEY_FILE, FCL_REMOTE_KNOWN_HOSTS, FCL_REMOTE_DIR(선택).

결과 폴더는 저장소 밖의 폴더이고 인스턴스 하나에 하나를 쓴다. 안의 파일:
  session.json               단계의 시각, probe, 준비 시간, 회수와 대조의 기록
  <run id>/                  대조가 끝난 run의 사본
  <run id>.collected         표지 「회수 완료」. 파일 대조 뒤에만 생긴다
  <run id>.collected-not-ok  표지 「회수 완료, run은 OK 아님」
  .partial/<run id>/         받는 중이거나 끝나지 않은 run의 사본
  prepare.lock               prepare 둘이 함께 돌지 않게 하는 잠금 파일. 프로세스가 죽어
                             남았으면, 파일에 적힌 PID의 프로세스가 없는 것을 확인하고 지운다

종료 코드:
  0  성공
  1  단계 실패(뒤 단계는 부르지 않는다)
  2  인자나 환경 변수의 오류(원격에 닿기 전)
  3  사본은 대조됐지만 run이 OK가 아니다
  4  watch의 최대 시간이 지났다. 원격 작업은 끊지 않는다
  5  run이 lost, invalid, missing이다. 명령이 멈췄다는 뜻이 아니다
""" + "\n" + _LAUNCH_NOTE


def _seconds(value: str, *, positive: bool) -> float:
    try:
        number = float(value)
    except ValueError:
        number = math.nan
    if not math.isfinite(number) or number < 0 or (positive and number == 0):
        raise argparse.ArgumentTypeError("초 단위의 수를 쓴다")
    return number


def _instant(value: str) -> datetime:
    try:
        found = datetime.fromisoformat(value)
    except ValueError:
        found = None
    if found is None or found.tzinfo is None:
        raise argparse.ArgumentTypeError("시간대가 있는 ISO 8601 시각을 쓴다(끝의 Z 포함)")
    return found


def _relative(value: str) -> str:
    try:
        return check_relpath(value)
    except ManifestError:
        raise argparse.ArgumentTypeError("결과 폴더 안의 상대 경로를 쓴다") from None


def parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    common.add_argument("--run-id", required=True, help="원격 run id(영문, 숫자, _, -)")
    common.add_argument("--results-dir", required=True, help="저장소 밖의 결과 폴더")
    common.add_argument(
        "--accept-new-host-key", action="store_true",
        help="처음 보는 host의 key를 known_hosts에 적는다(원격 도구와 같다)",
    )  # fmt: skip

    preparing = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    preparing.add_argument("--repo", default=".", help="보낼 저장소(기본: .). 커밋된 깨끗한 트리")
    preparing.add_argument("--requested-at", type=_instant, help="만들기 요청 시각(ISO 8601)")
    preparing.add_argument("--reachable-at", type=_instant, help="접속 가능 시각(ISO 8601)")

    launching = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    launching.add_argument(
        "--expect", action="append", default=[], type=_relative, metavar="PATH",
        help="run이 끝날 때 결과 폴더에 있어야 하는 파일. 여러 번 쓸 수 있다",
    )  # fmt: skip

    watching = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    watching.add_argument(
        "--interval-s", type=lambda v: _seconds(v, positive=True), default=DEFAULT_INTERVAL_S,
        help="상태를 묻는 간격, 초(기본: 1800)",
    )  # fmt: skip
    watching.add_argument(
        "--max-wait-s", type=lambda v: _seconds(v, positive=False), default=DEFAULT_MAX_WAIT_S,
        help="최대 시간, 초(기본: 86400)",
    )  # fmt: skip

    found = argparse.ArgumentParser(
        prog=PROG, description=_HELP, allow_abbrev=False,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )  # fmt: skip
    commands = found.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def command(name: str, text: str, parents: list, tail: str = "") -> None:
        commands.add_parser(
            name, help=text, description=text, parents=[common, *parents], allow_abbrev=False,
            epilog=tail, formatter_class=argparse.RawDescriptionHelpFormatter,
        )  # fmt: skip

    after = "인스턴스에서 돌 명령은 `--` 뒤에 쓴다."
    ended = "표지를 본 사람이 인스턴스를 끝낸다. 이 명령은 끝내지 않는다."
    command("probe", "설치 전에 환경을 읽는다", [])
    command("prepare", "bootstrap을 모델 없이, 135M, 360M으로 나눠 부른다", [preparing])
    command("launch", "run을 띄운다. " + after, [launching], _LAUNCH_NOTE)
    command("watch", "끝날 때까지 상태를 묻고 중간 사본을 받는다", [watching])
    command("collect", "회수를 마치고 대조한 사본에 표지를 남긴다", [], ended)
    command("all", "probe, prepare, launch, watch, collect. " + after,
            [preparing, launching, watching], ended + "\n\n" + _LAUNCH_NOTE)  # fmt: skip
    return found


def default_runner(argv: Sequence[str], capture: bool) -> subprocess.CompletedProcess:
    return subprocess.run(
        list(argv), check=False, text=True, errors="replace", capture_output=capture
    )


def _terminated(signum, frame) -> None:
    raise SystemExit(128 + signum)


def _run(context: Context, options, command: list[str]) -> int:
    def probe() -> int:
        return steps.probe(context)

    def prepare() -> int:
        return steps.prepare(
            context, repo=options.repo, requested_at=options.requested_at,
            reachable_at=options.reachable_at,
        )  # fmt: skip

    def launch() -> int:
        return steps.launch(context, command, options.expect)

    def watch() -> int:
        return steps.watch(context, interval=options.interval_s, max_wait=options.max_wait_s)

    def collect() -> int:
        return steps.collect(context)

    single = {"probe": probe, "prepare": prepare, "launch": launch, "watch": watch,
              "collect": collect}  # fmt: skip
    if options.command != "all":
        return single[options.command]()
    for one in single.values():
        if code := one():
            return code
    return OK


def main(
    argv: list[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    runner: Callable = default_runner,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], str] = utc_now,
) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    command: list[str] = []
    if "--" in argv:
        at = argv.index("--")
        argv, command = argv[:at], argv[at + 1 :]
    options = parser().parse_args(argv)
    environ = os.environ if environ is None else environ
    try:
        if options.command in ("launch", "all") and not command:
            raise UsageError("`--` 뒤에 인스턴스에서 돌 명령을 쓴다")
        if options.command not in ("launch", "all") and command:
            raise UsageError("`--` 뒤의 명령은 launch와 all만 받는다")
        check_run_id(options.run_id)
        requested, reachable = (getattr(options, name, None)
                                for name in ("requested_at", "reachable_at"))  # fmt: skip
        if requested and reachable and reachable < requested:
            raise UsageError("--reachable-at이 --requested-at보다 앞선다")
        results = check_output_root(Path(options.results_dir).expanduser())
        connection = resolve_connection(
            SimpleNamespace(accept_new_host_key=options.accept_new_host_key), environ
        )
        if options.command in ("launch", "all"):
            if traces := steps.local_traces(results, options.run_id):
                raise UsageError(
                    f"결과 폴더에 이 run id의 흔적이 있다({', '.join(traces)}). run id를 새로 정한다"
                )
        results.mkdir(parents=True, exist_ok=True)
    except (UsageError, ShardError) as error:
        print(f"error: {error}", file=sys.stderr)
        return USAGE
    except OSError as error:
        print(f"error: 결과 폴더를 만들지 못했다: {error.strerror}", file=sys.stderr)
        return USAGE

    redact = Redactor(connection, environ)
    context = Context(
        environ=environ, runner=runner, clock=clock, sleep=sleep, now=now,
        stdout=sys.stdout, stderr=sys.stderr, connection=connection, redact=redact,
        results=results, run_id=options.run_id, session=Session(results, redact.deep),
        accept_new_host_key=options.accept_new_host_key,
    )  # fmt: skip
    handler = None
    if threading.current_thread() is threading.main_thread():
        handler = signal.signal(signal.SIGTERM, _terminated)
    try:
        context.session.read()  # 읽을 수 없는 기록이면 원격에 닿기 전에 멈춘다.
        return _run(context, options, command)
    except (SessionError, RemoteError, OSError) as error:
        context.warn(f"error: {type(error).__name__}: {error}")
        return FAILED
    finally:
        if handler is not None:
            signal.signal(signal.SIGTERM, handler)


if __name__ == "__main__":
    sys.exit(main())

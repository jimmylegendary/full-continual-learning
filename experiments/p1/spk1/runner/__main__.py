"""SPK-1의 첫 부분을 돈다. 계획을 세고, η를 고르고, 실행 설정을 만들고, 판정 세계와 되풀이 세계를 돈다.

    python -m experiments.p1.spk1.runner plan [--bases ...] [--world-seeds ...] [--k ...]
        [--settings <파일>] [--measurement <첫 실측의 JSON>] [--remaining-from <run 폴더>...]
    python -m experiments.p1.spk1.runner settings --phase calibration
        --base-dir s135=<폴더> --base-dir s360=<폴더> --worlds-dir <폴더> --general-text <파일>
    python -m experiments.p1.spk1.runner calibrate --settings <파일> --base-dir ... (위와 같다)
    python -m experiments.p1.spk1.runner settings --phase judgement --settings <보정의 설정>
        --calibration <보정 결과> --worlds-dir <폴더> --general-text <파일>
    python -m experiments.p1.spk1.runner judge --settings <커밋한 설정> --base-dir ... (위와 같다)
    python -m experiments.p1.spk1.runner settings --phase repeat --settings <커밋한 판정 설정>
        --calibration <보정 결과> --results <판정의 result.json>... --stage 1 --ol1-measured yes|no
        --base-dir ... --worlds-dir <되풀이 세계의 폴더> --general-text <파일>
    python -m experiments.p1.spk1.runner repeat --settings <커밋한 되풀이 설정> --base-dir ... (위와 같다)

`--out`이 없으면 `FCL_RESULTS_DIR`에 쓴다. 실행 설정은 `experiments/p1/spk1/settings/`에 보정 결과와
함께 커밋한다(커밋은 사람이 한다). `--rehearsal --base-dir tiny=<폴더>`는 무작위 초기화 소형 모델로 같은
길을 돈다. 그 산출물은 근거가 아니다.

되풀이의 설정은 판정 설정의 값을 옮기고, 되풀이할 칸은 판정 결과의 계획에서 낸다. 칸이나 값을 고르는
인자(`--bases`, `--k`, `--aux-batch`)는 받지 않는다. `--repeat-without-success`(리허설이라 성공이 아닌 칸도
되풀이한다)는 `--rehearsal`과 함께만 받는다. `plan --settings <되풀이 설정>`은 되풀이의 shard와 수를 낸다.

`repeat`는 `judge`와 같은 길로 설정의 칸과 세계를 모두 돈다. 대조, `--calibration`의 기본값, 재개, 종료 코드가
같다. 일부만 도는 인자는 `--shards`와 `--bases`뿐이고 `--k`와 `--world-seeds`는 거부한다. 본 판정 질문만
묻는다. `--base-dir`은 칸이 없는 기반의 것도 준다. 없으면 돌기만 하고 채점하지 않는다.

종료 코드: 0은 할 일을 마쳤다. 1은 돌다가 멈췄거나 INVALID인 shard가 있다. 2는 모델에 묻기 전에
거부했다(인자, 설정, hash, 작업 트리). SIGTERM을 받으면 자식을 끝내고 143이다.

되풀이는 단계 1의 것(세계 2003 ~ 2005)만 돈다. 단계 2 ~ 4의 되풀이는 뒤 라운드다. 인스턴스를 만들거나
종료하지 않는다.
"""

from __future__ import annotations

import argparse
import json
import signal
import sys

from experiments.p1.spk1.common import ids
from experiments.p1.spk1.common.codehash import CodeHashError
from experiments.p1.spk1.common.shard import ShardError
from experiments.p1.spk1.judge import settings as formats
from experiments.p1.spk1.runner import plan, stages
from fcl.runtime.manifest import ManifestError
from fcl.runtime.remote.codecheck import CodeCheckError

# NotImplementedError(뒤 라운드)와 ChildDied는 RuntimeError다
ERRORS = (
    OSError, ValueError, KeyError, RuntimeError, ShardError, CodeHashError, CodeCheckError,
    ManifestError,
)  # fmt: skip
PHASES = (formats.CALIBRATION, formats.JUDGEMENT, formats.REPEAT)


def show_plan(options) -> int:
    """shard와 호출의 수. 보정 단계와 판정 단계를 따로 낸다. 되풀이 설정을 주면 되풀이만 낸다."""
    given = None if options.settings is None else formats.load(options.settings)
    settings = given and given.record
    phase = settings and settings["phase"]
    repeating = phase == formats.REPEAT
    bases = options.bases or list(ids.BASES)
    steps = options.k or formats.STEPS
    skip = options.skip_optional
    worlds = stages.worlds_of(
        formats.REPEAT if repeating else formats.JUDGEMENT, options.world_seeds
    )
    if repeating:
        if skip:
            raise stages.Refused("--skip-optional: the repeat asks only the main questions")
        cells = [c for c in settings["repeat"]["cells"] if c["base"] in bases and c["k"] in steps]
        bases = list(dict.fromkeys(cell["base"] for cell in cells))
    elif phase == formats.JUDGEMENT:
        bases = [b for b in formats.runnable_bases(settings) if b in bases]
        steps = [k for k in settings["k"] if k in steps]
    if phase in (formats.JUDGEMENT, formats.REPEAT):
        worlds = [world for world in worlds if world in settings["worlds"]]

    def planned(chosen) -> dict:
        if repeating:
            return plan.repeat_plan([cell for cell in cells if cell["base"] in chosen], worlds)
        return plan.judgement_plan(chosen, worlds, steps, skip)

    found = planned(bases)
    if options.remaining_from:
        digest = given.sha256 if phase in (formats.JUDGEMENT, formats.REPEAT) else None
        print("\n".join(plan.remaining(found["shards"], options.remaining_from, digest)))
        return 0
    if options.measurement is not None:
        counts = {base: planned([base])["counts"] for base in bases}
        found["time"] = plan.estimate(plan.read_measurement(options.measurement), counts)
    if repeating:
        shown = {"repeat": found}
    else:
        (world,) = formats.CAL_WORLDS
        # 첫 격자 다섯과 좁혀 본 둘, 넓히기를 두 번 다 했을 때
        etas = [plan.calibration_plan(bases, world, steps, number) for number in (7, 9)]
        shown = {"judgement": found, "calibration": etas}
    print(json.dumps(shown, ensure_ascii=False, indent=1))
    return 0


# --- 인자 ----------------------------------------------------------------------------


def _pair(text: str) -> tuple[str, str]:
    key, separator, folder = text.partition("=")
    if not separator or not folder:
        raise argparse.ArgumentTypeError("write it as <name>=<folder>")
    return key, folder


def _positive(text: str) -> int:
    number = int(text)
    if number < 1:
        raise argparse.ArgumentTypeError("1 or more")
    return number


def parser() -> argparse.ArgumentParser:
    part = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    part.add_argument("--settings", help="실행 설정 파일")
    part.add_argument("--bases", nargs="+", choices=[*ids.BASES, stages.TINY])
    part.add_argument("--world-seeds", nargs="+", type=int, help="세계 번호")
    part.add_argument("--k", nargs="+", type=int, choices=formats.STEPS)

    source = argparse.ArgumentParser(add_help=False, allow_abbrev=False, parents=[part])
    source.add_argument("--worlds-dir", required=True, help="세계 폴더들이 있는 폴더")
    source.add_argument("--general-text", required=True, help="일반 글 파일")
    source.add_argument("--base-dir", action="append", type=_pair, default=[], metavar="기반=폴더")
    source.add_argument("--aux-batch", type=_positive, help="보조 생성의 묶음 크기(기본 1)")
    source.add_argument("--rehearsal", action="store_true", help="무작위 초기화 소형 모델")
    source.add_argument("--out", help="출력 폴더. 없으면 FCL_RESULTS_DIR")

    run = argparse.ArgumentParser(add_help=False, allow_abbrev=False, parents=[source])
    run.add_argument("--procs", type=_positive, default=1, help="동시에 도는 프로세스의 수")
    run.add_argument("--threads", type=_positive, default=1, help="프로세스마다의 CPU 스레드 수")
    run.add_argument("--resume-run", help="같은 결과 폴더 안의 앞 run id")
    run.add_argument("--shards", nargs="+", help="이 shard만 돈다. 설정은 그대로다")

    skip = {"type": int, "choices": range(len(plan.SKIP_ORDER) + 1), "default": 0}
    skip["help"] = "예산 때문에 뺄 생성: 이 순서에서 앞의 몇 개. " + ", ".join(plan.SKIP_ORDER)

    whole = argparse.ArgumentParser(
        prog="python -m experiments.p1.spk1.runner",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    commands = whole.add_subparsers(dest="command", required=True)
    one = commands.add_parser("plan", parents=[part], allow_abbrev=False)
    one.set_defaults(run_command=show_plan)
    one.add_argument("--measurement", help="첫 실측의 결과 JSON(형식은 plan.py)")
    one.add_argument("--remaining-from", nargs="+", metavar="RUN", help="끝나지 않은 shard id만 낸다")
    one.add_argument("--skip-optional", **skip)
    one = commands.add_parser("calibrate", parents=[run], allow_abbrev=False)
    one.set_defaults(run_command=stages.calibrate)
    one = commands.add_parser("settings", parents=[source], allow_abbrev=False)
    one.set_defaults(run_command=stages.build_settings)
    one.add_argument("--phase", choices=PHASES, required=True)
    one.add_argument("--calibration", help="보정 결과 파일")
    more = one.add_argument_group("되풀이의 설정(--phase repeat)에서만 받는 인자")
    more.add_argument("--results", nargs="+", help="판정 명령이 쓴 result.json들")
    more.add_argument("--stage", type=int, choices=range(1, 5), help="되풀이할 단계. 지금은 1만 돈다")
    more.add_argument(
        "--ol1-measured", choices=["yes", "no"], help="OL-1의 측정이 끝났는가(사람이 준 값)"
    )
    without = f"{formats.WITHOUT_SUCCESS}(--rehearsal과 함께)"
    more.add_argument("--repeat-without-success", action="store_true", help=without)
    for name, run_command in (("judge", stages.judge), ("repeat", stages.repeat)):
        one = commands.add_parser(name, parents=[run], allow_abbrev=False)
        one.set_defaults(run_command=run_command)
        one.add_argument("--calibration", help="보정 결과 파일. 기본은 설정 파일 옆의 calibration.json")
        if name == "judge":
            one.add_argument("--skip-optional", **skip)
    return whole


def _terminated(signum, frame) -> None:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    raise SystemExit(128 + signum)


def main(argv: list[str] | None = None) -> int:
    whole = parser()
    options = whole.parse_args(argv)
    if options.command in ("calibrate", "judge", "repeat") and options.settings is None:
        whole.error("--settings is required")
    if hasattr(options, "base_dir"):
        if len(dict(options.base_dir)) != len(options.base_dir):
            whole.error("--base-dir is given once for each base")
        options.base_dir = dict(options.base_dir)
    previous = signal.signal(signal.SIGTERM, _terminated)
    try:
        return options.run_command(options)
    except ERRORS as error:
        print(f"error: {type(error).__name__}: {error}", file=sys.stderr)
        return 1 if getattr(options, "started", False) else 2
    finally:
        signal.signal(signal.SIGTERM, previous)


if __name__ == "__main__":
    sys.exit(main())

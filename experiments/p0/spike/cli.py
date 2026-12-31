"""명령 셋: `run`, `measure`(부모만 부른다), `report`.

종료 코드: 0 고른 항목의 자식이 모두 ok나 oom으로 끝났다. 1 error나 timeout으로 끝난 자식이 있거나, 세계를
마련하지 못했거나, 결과 폴더가 계획과 어긋난다. 2 인자가 틀렸거나 시작 전의 확인에 걸렸다(아무것도 만들지
않는다).
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from experiments.p0.spike import child, parent, plan
from fcl.bench.audit.report import new_output
from fcl.contracts.errors import ContractError
from fcl.runtime.args import StrictParser


def _seconds(text: str) -> int:
    value = int(text)
    if value < 1:
        raise ValueError
    return value


def _names(text: str) -> tuple[str, ...]:
    names = tuple(text.split(","))
    if len(set(names)) != len(names) or not set(names) <= set(plan.selectable()):
        raise ValueError
    return names


_seconds.__name__, _names.__name__ = "seconds", "list of items"  # argparse의 오류 글에 나온다


def _parser() -> StrictParser:
    parser = StrictParser(prog="python -m experiments.p0.spike")
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="실측표를 잰다")
    run.add_argument("--device", required=True, choices=("cpu", "cuda"))
    run.add_argument("--out", help="없거나 빈 폴더. 기본값은 환경 변수 FCL_RESULTS_DIR")
    run.add_argument("--rehearsal", action="store_true", help="무작위 초기화 소형 모델로 길만 본다")
    run.add_argument("--model-dir", action="extend", nargs="+", type=Path, default=None,
                     help="리허설의 모델 폴더(여럿)")  # fmt: skip
    run.add_argument("--small", action="store_true", help="건수를 줄인다. 근거가 아니다")
    run.add_argument("--only", type=_names, help=f"쉼표로 이은 이름: {', '.join(plan.selectable())}")
    run.add_argument("--plan", action="store_true", help="띄울 자식을 JSON으로 내고 끝낸다")
    run.add_argument("--child-timeout", type=_seconds, default=1800, help="긴 단계의 자식마다(초)")
    run.add_argument("--quick-timeout", type=_seconds, default=600, help="빠른 단계의 자식마다(초)")

    measure = commands.add_parser("measure", help="자식 하나(부모가 부른다)")
    measure.add_argument("--results", required=True, type=Path)
    measure.add_argument("--model", required=True)
    measure.add_argument("--child", required=True)
    measure.add_argument("--model-dir", type=Path)

    report = commands.add_parser("report", help="끝난 결과 폴더에서 표를 다시 만든다")
    report.add_argument("--from", dest="source", required=True)
    report.add_argument("--out", required=True, help="아직 없는 폴더")
    return parser


def _run(parser: StrictParser, args) -> int:
    folders = tuple(args.model_dir or ())
    if args.rehearsal != bool(folders):
        parser.error("--rehearsal and --model-dir go together")
    if args.plan:
        record = plan.plan_record(
            parent.list_models(len(folders)), args.small, args.only, args.rehearsal, args.device
        )
        print(json.dumps(record, ensure_ascii=False, indent=2))
        return parent.EXIT_OK
    return parent.run_spike(
        parent.Options(
            device=args.device, out=args.out, model_dirs=tuple(map(Path.absolute, folders)),
            small=args.small, only=args.only, child_timeout_s=args.child_timeout,
            quick_timeout_s=args.quick_timeout,
        )  # fmt: skip
    )


def _report(args) -> int:
    try:
        out = parent.outside_code(new_output(args.out, [args.source], os.environ))
        os.listdir(args.source)
    except ContractError as error:
        raise parent.Refused(error.message) from None
    except OSError as error:
        raise parent.Refused(f"--from cannot be read ({type(error).__name__})") from None
    return parent.finish(Path(args.source), out)


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            return _run(parser, args)
        if args.command == "measure":
            return child.measure_child(args.results, args.model, args.child, args.model_dir)
        return _report(args)
    except parent.Refused as error:
        print(f"refused: {error}", file=sys.stderr)
        return parent.EXIT_REFUSED

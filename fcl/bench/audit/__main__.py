"""세계와 분할의 감사 명령.

    python -m fcl.bench.audit world --world <폴더> --tokenizer <폴더> --out <새 파일>
    python -m fcl.bench.audit splits --worlds <폴더> [<폴더> ...] --tokenizer <폴더> --out <새 파일>

결과의 모양과 종료 코드는 `report`에 있다. 결과 파일은 읽는 폴더들의 밖에만 새로 만든다. sealed
세계는 `--seal-file`과 `--expected-seal`로 봉인을 확인한 뒤에만 연다. `splits`에서 그 인자가 없으면
sealed의 재료를 견주지 못하므로 종료 코드가 4다. `world`에 세계를 만든 것이 아닌 tokenizer를 주면 칸을
재지 못하므로 역시 4다.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path

from fcl.bench.audit import limits, report
from fcl.bench.audit.splits import audit_splits, load_banks
from fcl.bench.audit.worlds import audit_world
from fcl.bench.data.tokens import TokenCounter
from fcl.contracts.errors import ContractError
from fcl.contracts.seal import verify_seal
from fcl.runtime.args import StrictParser


def _parser() -> StrictParser:
    parser = StrictParser(prog="python -m fcl.bench.audit", description="audit synthetic worlds")
    commands = parser.add_subparsers(dest="command", required=True)
    world = commands.add_parser("world", help="audit one world folder")
    world.add_argument("--world", required=True, help="world folder")
    splits = commands.add_parser("splits", help="check that the splits share nothing")
    splits.add_argument("--worlds", required=True, nargs="+", help="world folders of the splits")
    for command in (world, splits):
        command.add_argument("--tokenizer", required=True, help="folder with tokenizer.json")
        command.add_argument("--out", required=True, help="a file that does not exist yet")
        command.add_argument("--seal-file", help="the seal file")
        command.add_argument("--expected-seal", metavar="SHA256", help="its expected hash")
    return parser


def _run(parser: StrictParser, args) -> int:
    if (args.seal_file is None) != (args.expected_seal is None):
        parser.error("--seal-file and --expected-seal go together")
    given = [args.world] if args.command == "world" else args.worlds
    worlds = [report.resolved(folder) for folder in given]
    if len(set(worlds)) != len(worlds):
        parser.error("a world is given twice")
    tokenizer = report.resolved(args.tokenizer)
    out = report.new_output(args.out, [*worlds, tokenizer])
    seal = seal_file = None
    if args.seal_file is not None:
        seal_file = report.resolved(args.seal_file)
        seal = verify_seal(seal_file, args.expected_seal)
    counter = TokenCounter(tokenizer)
    about: dict = {"tokenizer": counter.record()}
    if args.command == "world":
        audit = audit_world(worlds[0], counter, seal=seal)
        checks, about = audit.checks, {**about, **audit.about()}
    else:
        banks = load_banks(seal, seal_file)
        checks = audit_splits(worlds, counter, seal=seal, seal_file=seal_file, banks=banks)
        about["worlds"] = [Path(world).name for world in worlds]
        about["known_limits"] = limits.between_splits(banks)
    record = report.document(args.command, checks, **about)
    report.write(out, record)
    for check in checks:
        if check.status == report.FAIL:
            print(f"FAIL {check.name}: {check.value}", file=sys.stderr)
        elif check.status == report.NOT_RUN and check.required:
            print(f"NOT RUN {check.name}: {check.reason}", file=sys.stderr)
    print(f"{args.command}: exit {record['exit_code']}")
    return record["exit_code"]


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        return _run(parser, args)
    except ContractError as error:
        print(f"refused: {error}", file=sys.stderr)
        return report.EXIT_REFUSED
    except OSError as error:
        print(f"cannot read or write ({type(error).__name__})", file=sys.stderr)
        return report.EXIT_FAIL


if __name__ == "__main__":
    sys.exit(main())

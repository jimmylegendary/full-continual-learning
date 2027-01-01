"""`fcl-eval` console script의 진입점(evaluator). 정답 폴더를 읽는 쪽이고 runtime과 다른 프로세스다.

하위 명령은 score, report, ledger, oracle-export, rag-recall, 등록표
(`registry.COMMANDS["fcl-eval"]`)의 명령과 `EXTENSIONS`에 붙인
모델 역할의 채점 확장이다.
등록표 명령과 확장은 이름 뒤 인자를 받아 종료 코드를 돌려주는 함수다.
도움말을 낼 때는 그 구현을 import하지 않는다.

종료 코드: 0 끝남, 1 채점기 오류, 2 인자나 입력 형식, 3 INVALID인 run이나 장부의 어긋남.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping, Sequence

from fcl.bench.eval import ledger_line, oracle_input, rag_recall, report, score
from fcl.contracts import registry, scoring
from fcl.contracts.errors import INTERNAL, LEDGER_MISMATCH, ContractError
from fcl.contracts.scoring import ScoringExtensions
from fcl.runtime.args import StrictParser
from fcl.runtime.manifest import ManifestError

PROGRAM = "fcl-eval"
EXTENSIONS = ScoringExtensions()

_COMMANDS = {
    scoring.SCORE_COMMAND: (score, "run 하나를 채점한다"),
    "report": (report, "채점한 run 여럿의 보고서를 만든다"),
    "ledger": (ledger_line, "장부에 줄을 붙이고, 사슬을 확인하고, 줄을 보인다"),
    "oracle-export": (oracle_input, "진단 문맥을 내보낸다"),
    "rag-recall": (rag_recall, "어휘 검색의 근거 회수율을 계산한다"),
}


def _parser(outside: Mapping[str, str]) -> StrictParser:
    parser = StrictParser(prog=PROGRAM, description="정답을 읽는 채점 명령. runtime과 다른 프로세스다")
    commands = parser.add_subparsers(dest="command", required=True, metavar="<명령>")
    for name, (module, text) in _COMMANDS.items():
        own = commands.add_parser(name, help=text, description=text)
        module.add_arguments(own)
        own.set_defaults(run=module.command)
    for name, text in outside.items():
        commands.add_parser(name, help=text, add_help=False)
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    commands: Mapping[str, Mapping[str, registry.Command]] = registry.COMMANDS,
    extensions: ScoringExtensions = EXTENSIONS,
) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    registered = commands.get(PROGRAM, {})
    outside = {name: command.help for name, command in registered.items()}
    outside |= {name: "모델 역할의 채점 확장" for name in extensions.paths}
    parser = _parser({name: text for name, text in outside.items() if name not in _COMMANDS})
    try:
        if len(outside) != len(registered) + len(extensions.paths) or set(outside) & set(_COMMANDS):
            raise ContractError(INTERNAL, "two commands have the same name")
        if argv and argv[0] in registered:
            return registry.load_command(PROGRAM, argv[0], commands)(argv[1:])
        if argv and argv[0] in extensions.paths:
            return extensions.load(argv[0])(argv[1:])
        options = parser.parse_args(argv)
        return options.run(options, os.environ)
    except ContractError as error:
        print(f"{PROGRAM}: {error}", file=sys.stderr)
        if error.code == INTERNAL:
            return scoring.EXIT_ERROR
        mismatch = error.code == LEDGER_MISMATCH
        return scoring.EXIT_INVALID_RUN if mismatch else scoring.EXIT_USAGE
    except (ManifestError, OSError) as error:
        text = str(error) if isinstance(error, ManifestError) else type(error).__name__
        print(f"{PROGRAM}: a file cannot be read or written: {text}", file=sys.stderr)
        return scoring.EXIT_USAGE


if __name__ == "__main__":
    sys.exit(main())

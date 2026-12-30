"""`fcl` console script의 진입점(CLI).

하위 명령은 `parser.ENTRIES`의 것, `script`, `eval`, 그리고 등록표(`registry.COMMANDS["fcl"]`)의 것이다. 등록표의
명령은 이름 뒤의 인자를 그대로 받고 종료 코드를 돌려주는 함수이고, 도움말을 낼 때는 import하지 않는다.

runtime은 다른 프로세스다. 낱 명령은 통신 폴더의 FIFO로, `fcl script`와 `fcl eval`은 자식의 pipe로 말한다
(`fcl.cli.transport`). 결과는 stdout, 오류는 stderr이고 종료 코드는 `fcl.cli.output`에 있다.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping, Sequence

from fcl.cli import eval_cmd, output, parser, script
from fcl.cli.commands import CommandError, Context
from fcl.cli.transport import FifoLink, Link
from fcl.contracts import registry
from fcl.contracts.errors import INTERNAL, UNSUPPORTED_OP, ContractError

PROGRAM = parser.PROGRAM
_LATER = {"limit": "구독 한도의 보호. P0-3부터"}


def outside(table: Mapping[str, Mapping[str, registry.Command]]) -> dict[str, str]:
    """`parser.ENTRIES` 밖의 명령과 도움말."""
    registered = {name: command.help for name, command in table.get(PROGRAM, {}).items()}
    own = {script.NAME: script.HELP, eval_cmd.NAME: eval_cmd.HELP, **_LATER}
    taken = {name.partition(" ")[0] for name in parser.ENTRIES} | set(own)
    if both := sorted(taken & set(registered)):
        raise ContractError(INTERNAL, f"two commands have the same name: {both[0]}")
    return {**own, **registered}


def run_later(name: str) -> int:
    raise ContractError(UNSUPPORTED_OP, f"{PROGRAM} {name}: P0-3부터")


def main(
    argv: Sequence[str] | None = None,
    *,
    commands: Mapping[str, Mapping[str, registry.Command]] = registry.COMMANDS,
    environ: Mapping[str, str] | None = None,
    link: Link | None = None,
) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    environ = os.environ if environ is None else environ
    try:
        names = outside(commands)
        word = argv[0] if argv else None
        if word == script.NAME:
            return script.main(argv[1:], environ=environ, commands=commands)
        if word == eval_cmd.NAME:
            return eval_cmd.main(argv[1:], environ=environ, link=link)
        if word in _LATER:
            return run_later(word)
        if word in names:
            return registry.load_command(PROGRAM, word, commands)(argv[1:])
        options = parser.build(names).parse_args(argv)
        context = Context(FifoLink() if link is None else link, environ, argv)
        failure = None
        try:
            data = parser.ENTRIES[options.name].run(options, context)
        except CommandError as error:
            data, failure = error.data, error
        shown = (
            output.as_json(data)
            if options.json
            else output.as_text(data, trace=getattr(options, "trace", False))
        )
        print(shown, flush=True)
        if failure is not None:
            raise failure
        return output.EXIT_DONE
    except ContractError as error:
        print(f"{PROGRAM}: {error}", file=sys.stderr)
        return output.exit_code(error)
    except OSError as error:
        print(f"{PROGRAM}: a file cannot be read or written: {error}", file=sys.stderr)
        return output.EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())

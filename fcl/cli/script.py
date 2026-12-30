"""`fcl script --file <파일>`: 명령을 한 프로세스에서 차례로 돈다. 원격 실행의 길이다.

파일의 줄마다 JSON 하나다. 빈 줄은 건너뛴다.

- `["session", "start", "--group", …]`: 명령의 인자 목록. shell을 거치지 않는다.
- `{"argv": […], "expect_error": "<오류 코드>"}`: 그 코드로 실패해야 하는 명령. 다른 결과면 실패다.

낱 명령과 같은 parser와 같은 함수를 쓴다. 다른 것은 runtime이 이 프로세스의 자식이고 pipe로만 말한다는
것이다: FIFO도 지킴이도 없고, 끝난 뒤에 프로세스가 남지 않는다.

줄마다 결과 JSON 한 줄을 stdout에 낸다: `line`(파일의 줄 번호), `command`, `ok`(명령이 끝났는가),
`exit_code`, 그리고 `result`나 `error`. 실패를 기대한 줄에는 `expected`(기대대로인가)가 있다. 한 줄이
실패하면 거기서 멈추고 0이 아닌 코드로 끝난다. 어느 때든 끝에 떠 있는 세션을 닫고, 그 결과를 `line`이
null인 줄로 낸다.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from fcl.cli import eval_cmd, output, parser
from fcl.cli.commands import CommandError, Context, session_stop
from fcl.cli.transport import PipeLink
from fcl.cli.world import refuse_sealed
from fcl.contracts import registry
from fcl.contracts.canon import check_record, closed_object, compile_schema, parse_json
from fcl.contracts.errors import (
    BAD_REQUEST,
    ERROR_CODES,
    INTERNAL,
    LEDGER_MISMATCH,
    ContractError,
    FormatError,
)
from fcl.runtime.args import StrictParser

NAME = "script"
HELP = "명령을 적은 파일을 한 프로세스에서 차례로 돈다. 원격 실행은 이 길로만 한다"

_ARGV = {"type": "array", "minItems": 1, "items": {"type": "string"}}
_LINE = compile_schema(
    {
        "oneOf": [
            _ARGV,
            closed_object({"argv": _ARGV, "expect_error": {"enum": list(ERROR_CODES)}}),
        ]
    }
)


@dataclass(frozen=True)
class Line:
    number: int
    argv: tuple[str, ...]
    expect_error: str | None


def read_lines(path: Path) -> list[Line]:
    """파일을 모두 읽어 검사한다. 한 줄이라도 틀리면 아무 명령도 돌지 않는다."""
    try:
        data = refuse_sealed(path).read_bytes()
    except OSError as error:
        raise FormatError(f"--file cannot be read ({type(error).__name__})") from None
    found = []
    for number, body in enumerate(data.split(b"\n"), start=1):
        if not body.strip():
            continue
        try:
            record = parse_json(body)
            check_record(record, _LINE, "command")
        except FormatError as error:
            raise FormatError(f"line {number}: {error.message}") from None
        given = record if isinstance(record, dict) else {"argv": record}
        found.append(Line(number, tuple(given["argv"]), given.get("expect_error")))
    if not found:
        raise FormatError("the script has no command")
    return found


class Runner:
    """한 script의 실행. `link`가 떠 있는 runtime을 모두 쥔다."""

    def __init__(
        self,
        *,
        environ: Mapping[str, str],
        commands: Mapping[str, Mapping[str, registry.Command]],
        link: PipeLink | None = None,
    ):
        from fcl.cli import main as cli  # main이 이 모듈을 import한다

        self._link = PipeLink() if link is None else link
        self._environ, self._registered = environ, commands
        self._later = cli.run_later
        self._names = cli.outside(commands)
        self._parser = parser.build(self._names)

    def run(self, lines: Sequence[Line]) -> int:
        code = output.EXIT_DONE
        try:
            for line in lines:
                if code := self._line(line):
                    break
        finally:
            for state in self._link.states:
                code = self._stop(state) or code
        return code

    def _line(self, line: Line) -> int:
        command, data, error = self._parse_and_run(line.argv)
        record = _record(line.number, command, data, error)
        code = output.exit_code(error)
        if line.expect_error is not None:
            record["expected"] = error is not None and error.code == line.expect_error
            code = output.EXIT_DONE if record["expected"] else code or output.EXIT_ERROR
        _emit(record)
        if code and line.expect_error is not None:
            told = error.code if error else "no error"
            print(f"fcl script: line {line.number}: expected {line.expect_error}, got {told}",
                  file=sys.stderr)  # fmt: skip
        elif code:
            print(f"fcl script: line {line.number}: {error}", file=sys.stderr)
        return code

    def _stop(self, state: Path) -> int:
        options = argparse.Namespace(state=state)
        data, error = _attempt(session_stop, options, Context(self._link, self._environ, ()))
        if state in self._link.states:  # 답하지 못했다
            self._link.end(state)
        _emit(_record(None, "session stop", data, error))
        if error is not None:
            print(f"fcl script: closing the session: {error}", file=sys.stderr)
        return output.exit_code(error)

    def _parse_and_run(self, argv: Sequence[str]) -> tuple[str, dict | None, ContractError | None]:
        """명령의 이름, 결과, 오류. 오류가 있어도 그때까지의 결과가 있을 수 있다."""
        if argv[0] == NAME:
            return NAME, None, FormatError("a script does not run a script")
        if argv[0] in self._names:
            return argv[0], None, self._run_outside(argv)
        said = io.StringIO()
        try:
            with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
                options = self._parser.parse_args(argv)
        except SystemExit:  # parser의 오류와 --help
            lines = said.getvalue().strip().splitlines()
            return " ".join(argv[:1]), None, FormatError(lines[-1] if lines else "bad arguments")
        context = Context(self._link, self._environ, argv)
        return options.name, *_attempt(parser.ENTRIES[options.name].run, options, context)

    def _run_outside(self, argv: Sequence[str]) -> ContractError | None:
        """parser 밖의 명령. 종료 코드만 돌려주므로 stdout은 결과 줄과 섞이지 않게 stderr로 보낸다."""
        try:
            with contextlib.redirect_stdout(sys.stderr):
                if argv[0] in self._registered.get(parser.PROGRAM, {}):
                    main = registry.load_command(parser.PROGRAM, argv[0], self._registered)
                    code = main(argv[1:])
                elif argv[0] == eval_cmd.NAME:
                    code = eval_cmd.main(argv[1:], environ=self._environ, link=self._link)
                else:
                    code = self._later(argv[0])
        except ContractError as error:
            return error
        except OSError as error:
            return ContractError(INTERNAL, f"a file cannot be read or written: {error}")
        except SystemExit as stop:  # parser의 오류(글은 stderr에 있다)와 --help
            code = stop.code
        if code == output.EXIT_DONE:
            return None
        known = {output.EXIT_REFUSED: BAD_REQUEST, output.EXIT_INVALID: LEDGER_MISMATCH}
        return ContractError(known.get(code, INTERNAL), f"{argv[0]} ended with the exit code {code}")


def _attempt(command, options, context) -> tuple[dict | None, ContractError | None]:
    try:
        return command(options, context), None
    except CommandError as error:
        return error.data, error
    except ContractError as error:
        return None, error
    except OSError as error:
        return None, ContractError(INTERNAL, f"a file cannot be read or written: {error}")


def _record(
    number: int | None, command: str, data: dict | None, error: ContractError | None
) -> dict:
    record: dict = {"line": number, "command": command, "ok": error is None}
    record["exit_code"] = output.exit_code(error)
    if data is not None:
        record["result"] = data
    if error is not None:
        record["error"] = {"code": error.code, "message": error.message}
    return record


def _emit(record: Mapping) -> None:
    print(output.as_json(record), flush=True)


def main(
    argv: Sequence[str],
    *,
    environ: Mapping[str, str],
    commands: Mapping[str, Mapping[str, registry.Command]] = registry.COMMANDS,
    link: PipeLink | None = None,
) -> int:
    own = StrictParser(prog=f"{parser.PROGRAM} {NAME}", description=HELP)
    own.add_argument("--file", required=True, type=Path,
                     help='줄마다 인자의 JSON 배열, 또는 {"argv": […], "expect_error": "<코드>"}')  # fmt: skip
    options = own.parse_args(argv)
    return Runner(environ=environ, commands=commands, link=link).run(read_lines(options.file))

"""`fcl-runtime` console script의 진입점: 모델과 state를 쥔 프로세스를 표준 입출력에 잇는다.

`fcl-runtime [--config <파일>]`. 요청과 응답은 docs/22 C2의 JSON 줄이고, 설정 파일은
`fcl.runtime.config`가 읽는다. 사람이 직접 쓰는 명령이 아니라 CLI가 띄우는 프로세스다.

설정 파일도 정답 폴더 아래의 것이면(`fcl.runtime.guard`의 판단) 열지 않고 종료 코드 2로 끝난다.
"""

from __future__ import annotations

import sys
from pathlib import Path

from fcl.contracts.errors import ContractError
from fcl.runtime import guard
from fcl.runtime.args import StrictParser
from fcl.runtime.config import read_config
from fcl.runtime.server import claim_stdout, serve


def _refused() -> None:
    print("fcl-runtime: a config file under a folder named oracle is not opened", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = StrictParser(
        prog="fcl-runtime",
        description="표준 입력의 JSON 요청을 한 줄씩 받아 표준 출력에 한 줄로 답하는 runtime 프로세스",
    )
    parser.add_argument(
        "--config", type=Path, help="실행 설정 파일(JSON). 없으면 세계 없는 세션이다"
    )
    options = parser.parse_args(argv)
    config = None
    if options.config is not None:
        try:
            with guard.watching(_refused):
                config = read_config(options.config)
        except ContractError as error:
            parser.error(str(error))
    return serve(sys.stdin.buffer, claim_stdout(), config=config)


if __name__ == "__main__":
    sys.exit(main())

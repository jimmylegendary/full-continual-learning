"""시험의 군(`path_group`)을 여는 runtime 프로세스. backend는 진짜 torch이고 군만 시험의 것이다.

    python -m tests.p0.path_group_runtime [--config <실행 설정>] [--adapter SleeplessPathGroup]

제품의 등록표에는 이 군이 없고, `fcl/`에는 이것을 여는 인자도 환경 변수도 없다. 등록표를 넓히는 것은 이
프로세스의 `main` 안뿐이다. 그래서 실제 `.venv/bin/fcl`로는 이 군을 열 수 없고, 시험은 CLI를 자기 프로세스에서
부르면서 띄울 명령(`RUNTIME`)을 넘긴다. transformer 군은 제품의 등록표 그대로다.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from fcl.contracts import registry
from fcl.runtime.config import read_config
from fcl.runtime.server import claim_stdout, serve
from tests.p0.runtime_doubles import CODE

GROUP, ARM = "melete", "mel-full"
RUNTIME = (sys.executable, "-m", "tests.p0.path_group_runtime")


def adapter_path(name: str) -> str:
    """등록표가 부르는 이름."""
    return f"tests.p0.path_group:{name}"


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.p0.path_group_runtime")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--adapter", default="PathGroup")
    options = parser.parse_args()
    registry.ARMS[GROUP][ARM] = None  # 이 프로세스에서만 연다
    return serve(
        sys.stdin.buffer,
        claim_stdout(),
        config=options.config and read_config(options.config),
        groups={**registry.GROUP_ADAPTERS, GROUP: adapter_path(options.adapter)},
        code_state=CODE,
    )


if __name__ == "__main__":
    sys.exit(main())

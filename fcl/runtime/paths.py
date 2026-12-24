"""run 폴더의 자리와, 원격 실행의 결과 폴더 밖에 쓰지 않는다는 검사.

`FCL_RESULTS_DIR`이 있으면(원격 실행) 모든 산출물은 그 아래에만 쓴다. 코드 폴더에 파일이 하나라도
생기면 원격 도구의 대조에서 그 run이 INVALID가 된다. 경로는 symlink를 푼 뒤 견주고, 쓰는 쪽은
돌려받은 경로를 쓴다. 검사 뒤에 누가 폴더를 link로 바꾸는 것은 막지 않는다(한계).

거부는 `FormatError`이고 오류 글에 경로를 싣지 않는다.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from fcl.contracts.errors import FormatError

RESULTS_DIR_ENV = "FCL_RESULTS_DIR"
# 결과 폴더가 정해지지 않았을 때의 run 폴더(작업 폴더 기준, docs/18 §13.4)
DEFAULT_RUNS_DIR = "experiments/p0/runs"


def runs_dir(value: str | os.PathLike | None, environ: Mapping[str, str]) -> Path:
    """`--runs-dir`의 값(없으면 None)과 환경에서 run 폴더를 정한다. run마다 그 아래에 폴더를 만든다.

    값이 없으면 `$FCL_RESULTS_DIR/runs`, 그 변수가 없으면 `experiments/p0/runs`다.
    """
    if value is None:
        value = (
            os.path.join(environ[RESULTS_DIR_ENV], "runs")
            if environ.get(RESULTS_DIR_ENV)
            else DEFAULT_RUNS_DIR
        )
    return check_under_results(value, environ)


def check_under_results(path: str | os.PathLike, environ: Mapping[str, str]) -> Path:
    """`path`를 symlink까지 푼 절대 경로로 돌려준다.

    `FCL_RESULTS_DIR`이 있으면 그 폴더이거나 그 아래여야 한다. 없으면 어느 폴더든 받는다. run
    폴더와 세션의 상태 폴더가 함께 쓴다.
    """
    resolved = _resolve(path)
    if RESULTS_DIR_ENV in environ:
        # 빈 값을 「없음」으로 읽으면 코드 폴더에 쓸 수 있으므로 거부한다.
        if not resolved.is_relative_to(_resolve(environ[RESULTS_DIR_ENV])):
            raise FormatError(f"a path outside {RESULTS_DIR_ENV}")
    return resolved


def _resolve(path: str | os.PathLike) -> Path:
    text = os.fspath(path)
    if not text:
        raise FormatError("an empty path")
    try:
        return Path(text).resolve()
    except (OSError, RuntimeError, ValueError):  # 도는 link, NUL byte
        raise FormatError("a path cannot be resolved") from None

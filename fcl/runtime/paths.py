"""경로를 푸는 함수, run 폴더의 자리, 원격 실행의 결과 폴더 밖에 쓰지 않는다는 검사.

`FCL_RESULTS_DIR`이 있으면(원격 실행) 모든 산출물은 그 아래에만 쓴다. 코드 폴더에 파일이 하나라도
생기면 원격 도구의 대조에서 그 run이 INVALID가 된다. 경로는 `real_path`로 symlink를 푼 뒤 견주고,
쓰는 쪽은 돌려받은 경로를 쓴다. 풀지 못한 경로는 거부한다. 검사 뒤에 누가 폴더를 link로 바꾸는 것은
막지 않는다(한계).

거부는 `FormatError`이고 오류 글에 경로를 싣지 않는다.
"""

from __future__ import annotations

import errno
import os
import stat
from collections.abc import Mapping
from pathlib import Path

from fcl.contracts.errors import FormatError

RESULTS_DIR_ENV = "FCL_RESULTS_DIR"
# 결과 폴더가 정해지지 않았을 때의 run 폴더(작업 폴더 기준, docs/18 §13.4)
DEFAULT_RUNS_DIR = "experiments/p0/runs"
_LINK_LIMIT = 40  # 커널이 한 번에 따라가는 link의 수


def real_path(path: str | bytes | os.PathLike) -> Path:
    """커널이 `path`로 닿는 자리: link와 `..`를 앞에서부터 하나씩 푼 절대 경로.

    `..`는 앞 이름을 푼 자리에서 올라간다. 없는 이름부터는 묻지 않고 글자대로 붙인다: 만들 자리이거나
    커널이 열지 못하는 경로다. 없는 이름 뒤에 `..`가 있으면 FileNotFoundError다.

    풀 수 없으면 값을 주지 않는다: 묻거나 읽지 못한 이름의 OSError, 도는 link의 ELOOP, 파일 이름으로 쓸
    수 없는 글의 ValueError가 그대로 나간다. 표준 라이브러리의 풀이는 그 실패를 삼키고 link를 link가
    아닌 것으로 읽는다. `/proc`에는 가리키는 글이 자리가 아닌 link(pipe)가 있고, 그 값은 글자일 뿐이다.
    """
    text = os.fsdecode(path)
    if b"\0" in os.fsencode(text):
        raise ValueError("a path has a null byte")
    place = "/" if text.startswith("/") else os.getcwd()
    waiting = text.split("/")[::-1]  # 아직 풀지 않은 이름. 다음 것이 맨 뒤다
    links = 0
    while waiting:
        name = waiting.pop()
        if name in ("", "."):
            continue
        if name == "..":
            place = os.path.dirname(place)
            continue
        step = os.path.join(place, name)
        try:
            target = os.readlink(step) if stat.S_ISLNK(os.lstat(step).st_mode) else None
        except (FileNotFoundError, NotADirectoryError):
            rest = [name for name in reversed(waiting) if name not in ("", ".")]
            if ".." in rest:
                raise FileNotFoundError(
                    errno.ENOENT, "a path goes up from a name that is not there"
                ) from None
            return Path(step, *rest)
        if target is None:
            place = step
            continue
        links += 1
        if links > _LINK_LIMIT:
            raise OSError(errno.ELOOP, "a path goes through too many links")
        if target.startswith("/"):
            place = "/"
        waiting += target.split("/")[::-1]
    return Path(place)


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
        return real_path(text)
    except (OSError, ValueError):  # 묻지 못한 이름, 도는 link, 없는 이름 뒤의 `..`, NUL byte
        raise FormatError("a path cannot be resolved") from None

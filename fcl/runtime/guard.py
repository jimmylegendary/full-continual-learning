"""정답 폴더를 **실수로 여는 것을 잡는 장치**(docs/22 §1).

runtime은 정답 폴더를 모르고 어떤 경로로도 받지 않는다. 그래도 코드의 실수로 열 수 있으므로,
세션을 도는 동안 경로 성분에 `oracle`이 있는 파일을 여는 시도를 `sys.addaudithook`으로 막고
알린다. 준 경로와, symlink를 푼 경로를 모두 본다.

한계: runtime과 정답 폴더는 같은 사용자의 것이므로 **일부러 여는 것은 막지 못한다**. 이 hook이
보지 못하는 길은 자식 프로세스, Python의 `open`을 거치지 않는 native library의 읽기, 이름이 다른
hard link, 폴더의 file descriptor를 기준으로 연 상대 경로다. 정답을 못 보게 하는 보장은 이것이
아니라 채점을 다른 프로세스에서 하는 것과, 정답 경로를 주지 않는 것이다.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import PurePath
from typing import Any

ORACLE_DIR = "oracle"

# audit hook은 뗄 수 없으므로 프로세스에 하나만 걸고, 지켜보는 쪽이 없으면 아무것도 하지 않는다.
_watchers: list[Callable[[], object]] = []
_installed = False


def _in_oracle(path: Any) -> bool:
    if not isinstance(path, (str, bytes, os.PathLike)):
        return False  # 이미 열린 file descriptor
    given = os.path.abspath(os.fsdecode(path))
    return ORACLE_DIR in PurePath(given).parts or (
        ORACLE_DIR in PurePath(os.path.realpath(given)).parts
    )


def _hook(event: str, args: tuple) -> None:
    if event == "open" and _watchers and _in_oracle(args[0]):
        for notify in tuple(_watchers):
            notify()
        raise PermissionError(f"a file under a folder named {ORACLE_DIR} is not opened here")


@contextmanager
def watching(notify: Callable[[], object]) -> Iterator[None]:
    """블록 안에서 정답 폴더의 파일을 여는 시도마다 `notify`를 부르고 PermissionError를 낸다."""
    global _installed
    if not _installed:
        sys.addaudithook(_hook)
        _installed = True
    _watchers.append(notify)
    try:
        yield
    finally:
        _watchers.remove(notify)

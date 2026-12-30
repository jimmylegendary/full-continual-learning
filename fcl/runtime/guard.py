"""정답 폴더를 **실수로 여는 것을 잡는 장치**(docs/22 §1).

runtime은 정답 폴더를 모르고 어떤 경로로도 받지 않는다. 그래도 코드의 실수로 열 수 있으므로,
세션을 도는 동안 경로 성분에 `oracle`이 있는 파일을 여는 시도와 그런 폴더의 목록을 보는 시도
(`os.listdir`, `os.scandir`)를 `sys.addaudithook`으로 막고 알린다. 글자로 정리한 경로와, 커널처럼
푼 경로(`paths.real_path`: link를 따라가고, link 뒤의 `..`는 link가 가리키는 자리에서 올라간다)를
모두 본다.

풀 수 없는 경로(이름 하나를 묻지 못했다, 도는 link)는 열리지도 보이지도 않는다: 그 오류가 그대로
나가고, 정답 폴더의 것인지 모르므로 알리지 않는다. 없는 이름 뒤에 `..`가 있는 경로는 커널도 열지
못하므로 글자로 정리한 경로만 본다.

한계: runtime과 정답 폴더는 같은 사용자의 것이므로 **일부러 여는 것은 막지 못한다**. 이 hook이
보지 못하는 길은 자식 프로세스, Python의 `open`을 거치지 않는 native library의 읽기, 이름이 다른
hard link, 폴더의 file descriptor를 기준으로 연 상대 경로와 그 descriptor로 본 목록, 경로를 주지 않고 본
현재 폴더의 목록, 풀고 나서 열기 앞에 바뀐 link다. 파일이 있는지와 크기를 묻는 것(`os.stat`)은 막지
않는다. 정답을 못 보게 하는 보장은 이것이 아니라 채점을 다른 프로세스에서 하는 것과, 정답 경로를
주지 않는 것이다.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import PurePath
from typing import Any

from fcl.runtime.paths import real_path

ORACLE_DIR = "oracle"
_EVENTS = frozenset({"open", "os.listdir", "os.scandir"})  # 첫 인자가 경로인 이벤트

# audit hook은 뗄 수 없으므로 프로세스에 하나만 걸고, 지켜보는 쪽이 없으면 아무것도 하지 않는다.
_watchers: list[Callable[[], object]] = []
_installed = False


def _in_oracle(path: Any) -> bool:
    if not isinstance(path, (str, bytes, os.PathLike)):
        return False  # 이미 열린 file descriptor. 목록 보기에서는 None(현재 폴더)일 수도 있다
    if ORACLE_DIR in PurePath(os.path.abspath(os.fsdecode(path))).parts:
        return True
    try:
        return ORACLE_DIR in real_path(path).parts
    except FileNotFoundError:  # 커널도 열지 못한다. 다른 오류면 열리지 않게 올린다
        return False


def _hook(event: str, args: tuple) -> None:
    if event in _EVENTS and _watchers and _in_oracle(args[0]):
        for notify in tuple(_watchers):
            notify()
        raise PermissionError(f"nothing under a folder named {ORACLE_DIR} is opened or listed here")


@contextmanager
def watching(notify: Callable[[], object]) -> Iterator[None]:
    """블록 안에서 정답 폴더를 열거나 보는 시도마다 `notify`를 부르고 PermissionError를 낸다."""
    global _installed
    if not _installed:
        sys.addaudithook(_hook)
        _installed = True
    _watchers.append(notify)
    try:
        yield
    finally:
        _watchers.remove(notify)

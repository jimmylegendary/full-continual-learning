"""일반 글 파일의 형식과 검사(README.md 7절 「일반 글」, criteria.md 1절 「ΔPPL의 식」).

JSONL이고 줄 하나가 구간 하나다. 파일의 순서가 문서 순서다.

    {"window": 0, "title": "Pride and Prejudice",
     "repository": "standardebooks/jane-austen_pride-and-prejudice",
     "commit": "91ffbebc833e7e4d06730afbb81a6024dc92e7cc", "text": "<구간의 본문>"}

구간은 32개이고(`window`는 0부터의 번호) 등록한 실행에서는 두 책이 16개씩이다. 구간마다 special
token 없이 나눈 앞 256 token을 쓴다. 256보다 짧은 구간이 하나라도 있으면 오류다.

실제 파일을 만드는 것은 이 모듈의 일이 아니다. 고르는 규칙과 만드는 스크립트는 그 파일과 함께 커밋한다.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path

from experiments.p1.spk1.judge import limits
from experiments.p1.spk1.judge.settings import GENERAL_TEXT_SOURCES

SOURCE_KEYS = ("title", "repository", "commit")
KEYS = ("window", *SOURCE_KEYS, "text")
PER_BOOK = limits.WINDOWS // len(GENERAL_TEXT_SOURCES)


class GeneralTextError(ValueError):
    """일반 글 파일이 형식에 맞지 않는다."""


def read(path: str | Path, *, rehearsal: bool = False) -> list[dict]:
    """구간들을 파일의 순서로. `rehearsal`에서는 등록한 두 책이 아니어도 된다."""
    try:
        lines = Path(path).read_bytes().decode("utf-8").removesuffix("\n").split("\n")
        windows = [json.loads(line) for line in lines]
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise GeneralTextError(f"the general text is not JSON lines: {error}") from None
    for number, window in enumerate(windows):
        if not isinstance(window, dict) or set(window) != set(KEYS):
            raise GeneralTextError(f"window {number}: exactly the keys {KEYS}")
        if window["window"] != number:
            raise GeneralTextError(f"window {number}: numbered from 0 in the order of the file")
        if any(not isinstance(window[key], str) or not window[key] for key in KEYS[1:]):
            raise GeneralTextError(f"window {number}: the source and the text are strings")
    if len(windows) != limits.WINDOWS:
        raise GeneralTextError(f"{limits.WINDOWS} windows are required, not {len(windows)}")
    if not rehearsal:
        counts = Counter(tuple(window[key] for key in SOURCE_KEYS) for window in windows)
        registered = [tuple(book[key] for key in SOURCE_KEYS) for book in GENERAL_TEXT_SOURCES]
        if counts != dict.fromkeys(registered, PER_BOOK):
            raise GeneralTextError(f"{PER_BOOK} windows from each of the two registered books")
    return windows


def sources(windows: Sequence[dict]) -> list[dict]:
    """실행 설정에 적는 출처. 처음 나온 순서다."""
    found = dict.fromkeys(tuple(window[key] for key in SOURCE_KEYS) for window in windows)
    return [dict(zip(SOURCE_KEYS, source)) for source in found]


def token_windows(windows: Sequence[dict], encode: Callable[[str], Sequence[int]]) -> list[list]:
    """구간마다의 앞 256 token. `encode`는 special token을 붙이지 않는다."""
    found = []
    for window in windows:
        tokens = list(encode(window["text"]))
        if len(tokens) < limits.WINDOW_TOKENS:
            raise GeneralTextError(
                f"window {window['window']}: {len(tokens)} tokens, "
                f"at least {limits.WINDOW_TOKENS} are required"
            )
        found.append(tokens[: limits.WINDOW_TOKENS])
    return found

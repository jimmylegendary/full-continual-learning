"""등록된 두 책의 고정 commit에서 일반 글 32구간을 만든다.

    python -m experiments.p1.spk1.general_text --book <첫 책의 저장소 폴더>
        --book <둘째 책의 저장소 폴더> --base-dir s135=<폴더> --base-dir s360=<폴더> --out <파일>

책은 git에 든 것만 읽는다(작업 트리의 파일은 읽지 않는다). 기반의 폴더에서는 tokenizer.json만 읽는다.
구간을 고르거나 건너뛰는 인자, 규칙의 수를 바꾸는 인자는 없다. 규칙에 맞지 않으면 고치지 않고 멈춘다.

표준 출력에 구간마다 한 줄과 끝에 파일의 sha256 한 줄을 쓴다. 문단 번호는 그 장 파일의 문단만 0부터
센 것이고, 글자 수에는 문단 사이의 줄바꿈이 든다. 종료 코드는 썼으면 0, 거부했으면 2다.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import NamedTuple
from xml.etree import ElementTree

from experiments.p1.spk1.common import rows
from experiments.p1.spk1.common.ids import BASES
from experiments.p1.spk1.judge import limits
from experiments.p1.spk1.judge.settings import GENERAL_TEXT_SOURCES
from experiments.p1.spk1.toy_world.files import load_tokenizers

PER_BOOK = 16
WINDOW_CHARACTERS = 1_600

TEXT_FOLDER = "src/epub/text"
CHAPTER = re.compile(r"src/epub/text/chapter-([0-9]+)\.xhtml")
GIT_COMMANDS = ("cat-file", "ls-tree", "show")

_XHTML = "{http://www.w3.org/1999/xhtml}"
BODY, SECTION, P = (_XHTML + name for name in ("body", "section", "p"))
INLINE = frozenset(_XHTML + name for name in ("abbr", "em", "i", "span"))
# word joiner와 hair space는 지우고, 줄을 바꾸지 않는 빈칸 둘은 빈칸으로 바꾼다
CHARACTERS = {0x2060: None, 0x200A: None, 0x00A0: " ", 0x202F: " "}


class Paragraph(NamedTuple):
    chapter: str  # 장 파일의 이름
    number: int  # 그 장 파일의 문단 가운데 몇째인가(0부터)
    run: int  # 사이에 아무것도 끼지 않고 이어지는 문단들은 같은 번호다
    text: str


# --- 책의 글(규칙 1과 2) -----------------------------------------------------------------------


def git(folder: str | os.PathLike, command: str, *arguments: str) -> bytes:
    """읽기만 하는 git 명령. 밖에서 준 `GIT_*` 변수가 다른 저장소를 가리키지 않게 지운다."""
    if command not in GIT_COMMANDS:
        raise ValueError(f"only {GIT_COMMANDS} of git are used, not {command!r}")
    environ = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    done = subprocess.run(
        ["git", "-C", str(folder), command, *arguments],
        capture_output=True, env=environ, check=False,
    )  # fmt: skip
    if done.returncode != 0:
        raise ValueError(f"git {command} failed in {folder}: {arguments[-1]}")
    return done.stdout


def require_commit(folder: str | os.PathLike, commit: str) -> None:
    try:
        git(folder, "cat-file", "-e", f"{commit}^{{commit}}")
    except ValueError:
        raise ValueError(f"the folder {folder} does not have the commit {commit}") from None


def clean(text: str) -> str:
    """문단의 글. 차례가 규칙이다: 지우고, 바꾸고, 줄이고, 자른다."""
    return re.sub(r"[ \t\r\n\f\v]+", " ", text.translate(CHARACTERS)).strip(" ")


def _chapters(folder: str | os.PathLike, commit: str) -> list[str]:
    """장 파일의 경로를 번호의 순서로."""
    listed = git(folder, "ls-tree", "-r", "--name-only", commit, "--", TEXT_FOLDER)
    names = listed.decode("utf-8", "replace").split("\n")
    found = [(int(match[1]), name) for name in names if (match := CHAPTER.fullmatch(name))]
    return [name for _, name in sorted(found)]


def _section(payload: bytes, name: str) -> ElementTree.Element:
    try:
        root = ElementTree.fromstring(payload)
    except (ElementTree.ParseError, LookupError, ValueError) as error:
        raise ValueError(f"{name} is not XML: {error}") from None
    children = [child for body in root.findall(BODY) for child in body]
    if [child.tag for child in children] != [SECTION]:
        raise ValueError(f"{name}: the body has not exactly one section in it")
    return children[0]


def _texts(section: ElementTree.Element) -> Iterator[str | None]:
    """`section`의 문단의 글을 문서의 순서로. 이어짐이 끊기는 자리는 None이다."""
    yield None
    for child in section:
        if child.tag == SECTION:
            yield from _texts(child)
            continue
        text = ""
        if child.tag == P and not child.attrib:
            if all(inner.tag in INLINE for inner in child.iterfind(".//*")):
                text = clean("".join(child.itertext()))
        yield text or None
    yield None


def read_paragraphs(folder: str | os.PathLike, commit: str) -> list[Paragraph]:
    """책의 모든 문단을 책의 순서로."""
    require_commit(folder, commit)
    found, run = [], 0
    for path in _chapters(folder, commit):
        name, number = path.rpartition("/")[2], 0
        for text in _texts(_section(git(folder, "show", f"{commit}:{path}"), name)):
            if text is None:
                run += 1
            else:
                found.append(Paragraph(name, number, run, text))
                number += 1
    return found


# --- 구간(규칙 3) ------------------------------------------------------------------------------


def _gather(paragraphs: Sequence[Paragraph], first: int) -> range:
    """`first`에서 시작한 구간의 문단의 자리."""
    size = 0
    for at in range(first, len(paragraphs)):
        if at > first and paragraphs[at].run != paragraphs[at - 1].run:
            first, size = at, 0
        size += len(paragraphs[at].text)
        if size >= WINDOW_CHARACTERS:
            return range(first, at + 1)
    raise ValueError(f"the book ends before {WINDOW_CHARACTERS} characters are gathered")


def choose(paragraphs: Sequence[Paragraph]) -> list[list[Paragraph]]:
    """책 하나의 구간 16개."""
    starts, length = [], 0
    for one in paragraphs:
        starts.append(length)
        length += len(one.text)
    found, used = [], set()
    for k in range(PER_BOOK):
        base_point = k * length // PER_BOOK
        first = next((at for at, start in enumerate(starts) if start >= base_point), None)
        if first is None:
            raise ValueError(f"no paragraph starts at or after the base point of window {k}")
        try:
            taken = _gather(paragraphs, first)
        except ValueError as error:
            raise ValueError(f"window {k}: {error}") from None
        if not used.isdisjoint(taken):
            raise ValueError(f"window {k}: a paragraph is in two windows")
        used.update(taken)
        found.append([paragraphs[at] for at in taken])
    return found


# --- 파일(규칙 4) ------------------------------------------------------------------------------


def make(
    books: Sequence[Mapping[str, str]],
    folders: Sequence[str | os.PathLike],
    counters: Mapping[str, Callable[[str], int]],
) -> tuple[bytes, list[dict]]:
    """(파일의 bytes, 구간마다의 요약). `counters`는 기반마다 글의 token 수를 센다."""
    lines, summaries = [], []
    for book, folder in zip(books, folders, strict=True):
        try:
            windows = choose(read_paragraphs(folder, book["commit"]))
        except ValueError as error:
            raise ValueError(f"{book['title']}: {error}") from None
        for taken in windows:
            number, text = len(lines), "\n\n".join(one.text for one in taken)
            tokens = {base: count(text) for base, count in counters.items()}
            for base, count in tokens.items():
                if count < limits.WINDOW_TOKENS:
                    raise ValueError(
                        f"window {number} ({book['title']}, {taken[0].chapter}): {count} tokens "
                        f"of {base}, at least {limits.WINDOW_TOKENS} are required"
                    )
            record = {
                "window": number,
                "title": book["title"],
                "repository": book["repository"],
                "commit": book["commit"],
                "text": text,
            }
            lines.append(json.dumps(record, ensure_ascii=False) + "\n")
            summaries.append({
                "window": number,
                "chapter": taken[0].chapter,
                "paragraph": taken[0].number,
                "paragraphs": len(taken),
                "characters": len(text),
                "tokens": tokens,
            })  # fmt: skip
    if len(lines) != limits.WINDOWS:
        raise ValueError(f"{limits.WINDOWS} windows are required, not {len(lines)}")
    return "".join(lines).encode("utf-8"), summaries


def _said(summary: Mapping) -> str:
    shown = [f"{key} {value}" for key, value in summary.items() if key != "tokens"]
    counts = [f"{base} {count}" for base, count in summary["tokens"].items()]
    return " ".join([*shown, "tokens", *counts])


# --- 명령 --------------------------------------------------------------------------------------


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):
        """쓰는 법을 찍지 않고 까닭 한 줄로 거부한다."""
        raise ValueError(message)


def _pair(text: str) -> tuple[str, str]:
    base, separator, folder = text.partition("=")
    if not separator or not folder:
        raise argparse.ArgumentTypeError("write it as <base>=<folder>")
    return base, folder


def _counter(encoder) -> Callable[[str], int]:
    return lambda text: len(encoder.encode(text, add_special_tokens=False).ids)


def _counters(folders: Mapping[str, str]) -> dict[str, Callable[[str], int]]:
    """등록된 tokenizer인지 보고, 기반마다의 token 수를 세는 함수."""
    try:
        encoders, digests = load_tokenizers(folders)
    except Exception as error:  # tokenizers는 읽지 못한 파일에 Exception 자체를 낸다
        raise ValueError(f"a tokenizer could not be read: {error}") from None
    for base, digest in digests.items():
        if digest != BASES[base].files["tokenizer.json"]:
            raise ValueError(f"the tokenizer.json of {base} is not the registered one: {digest}")
    return {base: _counter(encoders[base]) for base in BASES}


def _run(argv: list[str] | None) -> list[str]:
    """파일을 쓰고, 표준 출력에 찍을 줄을 돌려준다."""
    parser = _Parser(prog="python -m experiments.p1.spk1.general_text", allow_abbrev=False)
    parser.add_argument("--book", type=Path, action="append", default=[], metavar="폴더",
                        help="책의 저장소. 등록된 순서로 책마다 한 번")  # fmt: skip
    parser.add_argument("--base-dir", type=_pair, action="append", default=[], metavar="기반=폴더",
                        help="tokenizer.json이 있는 폴더. 기반마다 한 번")  # fmt: skip
    parser.add_argument("--out", type=Path, required=True, metavar="파일", help="새로 만들 파일")
    options = parser.parse_args(argv)
    books, folders = GENERAL_TEXT_SOURCES, dict(options.base_dir)
    if len(options.book) != len(books):
        raise ValueError(f"--book is given {len(books)} times, once for each registered book")
    if len(options.base_dir) != len(BASES) or set(folders) != set(BASES):
        raise ValueError(f"--base-dir is given once for each of {tuple(BASES)}")
    if os.path.lexists(options.out):
        raise ValueError(f"{options.out} is already there")
    for book, folder in zip(books, options.book):
        require_commit(folder, book["commit"])
    payload, summaries = make(books, options.book, _counters(folders))
    rows.create_once(options.out, payload)
    digest = hashlib.sha256(payload).hexdigest()
    last = f"sha256 {digest} bytes {len(payload)} windows {len(summaries)}"
    return [*map(_said, summaries), last]


def main(argv: list[str] | None = None) -> int:
    try:
        lines = _run(argv)
    except (ValueError, OSError) as error:
        print("error:", " ".join(str(error).split()), file=sys.stderr)
        return 2
    print("\n".join(lines))
    return 0

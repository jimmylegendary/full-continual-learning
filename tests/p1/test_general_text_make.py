"""일반 글 파일을 만드는 명령: 규칙 넷, 거부, 커밋한 파일.

책은 시험이 임시 폴더의 저장소에 커밋한 가짜이고 tokenizer는 낱말 하나짜리 소형이다. 네트워크, 실제 책,
실제 tokenizer, 가중치를 쓰지 않는다. 기대값은 손으로 적었다(책의 commit 번호만 그 저장소에서 읽는다).
"""

from __future__ import annotations

import ast
import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from tokenizers import Tokenizer, pre_tokenizers
from tokenizers.models import WordLevel
from tokenizers.processors import TemplateProcessing

from experiments.p1.spk1.common import codehash, ids
from experiments.p1.spk1.general_text import make
from experiments.p1.spk1.runner import general_text as reader

ROOT = Path(codehash.REPO_ROOT)
PACKAGE = ROOT / "experiments/p1/spk1/general_text"
MADE = PACKAGE / "general_text.jsonl"
RULES = PACKAGE / "RULES.md"
README = ROOT / "experiments/p1/spk1/README.md"
MODULE = "experiments.p1.spk1.general_text"
XHTML = "http://www.w3.org/1999/xhtml"


# --- 가짜 책과 소형 tokenizer ----------------------------------------------------------------


def run_git(folder: Path, *arguments: str) -> str:
    environ = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    done = subprocess.run(
        ["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
         *arguments],
        capture_output=True, text=True, env=environ, check=True,
    )  # fmt: skip
    return done.stdout.strip()


def page(body: str) -> str:
    """장 파일 하나. `body`는 body 요소의 안이다."""
    return (
        f'<?xml version="1.0" encoding="utf-8"?>\n<html xmlns="{XHTML}" '
        f'xmlns:epub="http://www.idpf.org/2007/ops">\n<head><title>T</title></head>\n'
        f"<body>{body}</body>\n</html>\n"
    )


def chapter(inside: str) -> str:
    return page(f'<section id="c" epub:type="chapter">{inside}</section>')


def commit_book(folder: Path, chapters: dict[str, str]) -> str:
    """`chapters`는 파일 이름(`/`가 있으면 저장소에서 본 경로) -> 글. commit 번호를 돌려준다."""
    folder.mkdir(parents=True)
    run_git(folder, "init", "-q")
    for name, text in chapters.items():
        path = folder / (name if "/" in name else f"src/epub/text/{name}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
    run_git(folder, "add", "-A")
    run_git(folder, "commit", "-q", "-m", "a book")
    return run_git(folder, "rev-parse", "HEAD")


def read(tmp_path: Path, chapters: dict[str, str] | str) -> list[make.Paragraph]:
    """가짜 책의 문단. 글 하나를 주면 장 하나의 `section`의 안이다."""
    if isinstance(chapters, str):
        chapters = {"chapter-1.xhtml": chapter(chapters)}
    folder = tmp_path / "book"
    return make.read_paragraphs(folder, commit_book(folder, chapters))


def texts(tmp_path: Path, chapters: dict[str, str] | str) -> list[str]:
    return [one.text for one in read(tmp_path, chapters)]


def filler(mark: str, length: int) -> str:
    """`mark`로 시작하는 길이 `length`의 글. 네 글자마다 낱말 하나와 `-` 하나다."""
    text = (f"{mark} " + "a-b " * (length // 4 + 1))[: length - 1] + "."
    assert len(text) == length
    return text


def paragraph(mark: str, length: int) -> str:
    return f"<p>{filler(mark, length)}</p>"


def counted(words: int, dashes: int) -> str:
    """낱말이 `words`개이고 `-`로 나눈 조각이 `dashes`개인 1,600자."""
    text = "a " * (words - 1) + "b-" * (dashes - 1)
    return text + "c" * (1600 - len(text))


# 구간마다 4,000자(1,600 + 2,400)인 책. 길이가 64,000이라 구간 k의 기준점은 4,000k다. 그러니 구간 k는
# 문단 k.0 하나다.
def segments(book: str = "", **changed: str) -> list[str]:
    """구간마다의 글. `s3="…"`은 구간 3의 자리를 바꾼다(길이의 합은 4,000이어야 한다)."""
    found = [
        paragraph(f"{book}{k}.0", 1600) + paragraph(f"{book}{k}.1", 2400) for k in range(16)
    ]
    for name, inside in changed.items():
        found[int(name[1:])] = inside
    return found


def chosen(tmp_path: Path, inside: str) -> list[list[str]]:
    """구간마다의 문단의 글."""
    return [[one.text for one in window] for window in make.choose(read(tmp_path, inside))]


def tokenizer(split) -> Tokenizer:
    """낱말을 모두 같은 token으로 세는 tokenizer. special token을 붙이면 하나가 는다."""
    found = Tokenizer(WordLevel({"[UNK]": 0, "<s>": 1}, unk_token="[UNK]"))
    found.pre_tokenizer = split
    found.post_processor = TemplateProcessing(single="<s> $A", special_tokens=[("<s>", 1)])
    return found


class Bench:
    """책 둘과 tokenizer 둘. 명령이 읽는 등록된 책의 목록과 tokenizer의 등록 hash만 바꾼다."""

    def __init__(self, tmp_path: Path, monkeypatch, one: str = "", two: str = "") -> None:
        self.out = tmp_path / "out.jsonl"
        self.folders = [tmp_path / "one", tmp_path / "two"]
        insides = [one or "".join(segments("A")), two or "".join(segments("B"))]
        self.commits = [
            commit_book(folder, {"chapter-1.xhtml": chapter(inside)})
            for folder, inside in zip(self.folders, insides)
        ]
        books = [
            {"title": "Café One", "repository": "test/one", "commit": self.commits[0]},
            {"title": "Two", "repository": "test/two", "commit": self.commits[1]},
        ]
        monkeypatch.setattr(make, "GENERAL_TEXT_SOURCES", books)
        # s135는 빈칸으로, s360은 `-`로 나눈 조각을 센다
        self.bases = {}
        splits = {
            "s135": pre_tokenizers.WhitespaceSplit(),
            "s360": pre_tokenizers.Split("-", "removed"),
        }
        for base, split in splits.items():
            self.bases[base] = tmp_path / base
            self.bases[base].mkdir()
            path = self.bases[base] / "tokenizer.json"
            tokenizer(split).save(str(path))
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            monkeypatch.setitem(ids.BASES[base].files, "tokenizer.json", digest)

    def argv(self, folders=None, bases=None) -> list[str]:
        folders = self.folders if folders is None else folders
        bases = list(self.bases.items()) if bases is None else bases
        words = [word for folder in folders for word in ("--book", str(folder))]
        words += [word for base, folder in bases for word in ("--base-dir", f"{base}={folder}")]
        return [*words, "--out", str(self.out)]


@pytest.fixture
def bench(tmp_path, monkeypatch) -> Bench:
    return Bench(tmp_path, monkeypatch)


def refused(argv: list[str], out: Path, capsys, reason: str) -> None:
    """종료 코드 2, 까닭 한 줄, 파일 없음."""
    assert make.main(argv) == 2
    said = capsys.readouterr()
    assert said.out == "" and said.err.count("\n") == 1 and said.err.startswith("error: ")
    assert reason in said.err, said.err
    assert not os.path.lexists(out)
    assert not [one for one in out.parent.iterdir() if out.name in one.name]  # 쓰다 만 것도 없다


# --- 명령 ------------------------------------------------------------------------------------


def expected_file(bench: Bench) -> bytes:
    """`segments`의 책 둘의 파일."""
    one, two = bench.commits
    lines = [
        f'{{"window": {k}, "title": "Café One", "repository": "test/one", '
        f'"commit": "{one}", "text": "{filler(f"A{k}.0", 1600)}"}}\n'
        for k in range(16)
    ]
    lines += [
        f'{{"window": {16 + k}, "title": "Two", "repository": "test/two", '
        f'"commit": "{two}", "text": "{filler(f"B{k}.0", 1600)}"}}\n'
        for k in range(16)
    ]
    return "".join(lines).encode("utf-8")


def test_the_command_writes_the_file_and_says_each_window(bench, capsys):
    assert make.main(bench.argv()) == 0
    said = capsys.readouterr()
    expected = expected_file(bench)
    assert bench.out.read_bytes() == expected
    assert not expected.startswith(b"\xef\xbb\xbf") and expected.count(b"\n") == 32
    lines = said.out.splitlines()
    assert len(lines) == 33 and said.err == ""
    # "A0.0 " 뒤에 "a-b "가 398번이고 끝의 세 글자가 "a-."이다: 낱말 400, `-` 399
    assert lines[0] == (
        "window 0 chapter chapter-1.xhtml paragraph 0 paragraphs 1 characters 1600 "
        "tokens s135 400 s360 400"
    )
    # 구간 1은 셋째 문단이다(번호 2)
    assert lines[17].startswith("window 17 chapter chapter-1.xhtml paragraph 2 paragraphs 1 ")
    digest = hashlib.sha256(expected).hexdigest()
    assert lines[32] == f"sha256 {digest} bytes {len(expected)} windows 32"


def test_the_same_input_gives_the_same_bytes(bench, capsys):
    assert make.main(bench.argv()) == 0
    first, said = bench.out.read_bytes(), capsys.readouterr().out
    bench.out.unlink()
    assert make.main(bench.argv()) == 0
    assert bench.out.read_bytes() == first and capsys.readouterr().out == said


def test_the_lines_of_the_output_count_only_paragraphs(tmp_path, monkeypatch, capsys):
    """문단 번호는 장 파일마다 0부터 센 문단의 번호이고, 글자 수에는 줄바꿈 둘이 든다."""
    parts = segments("A")
    parts[0] = '<p class="x">no</p><p><br/></p>' + parts[0]
    parts[1] = paragraph("A1.0", 800) + paragraph("A1.1", 900) + paragraph("A1.2", 2300)
    # 구간 2부터 다음 장이다. 구간 2의 첫 문단의 앞에 문단이 못 된 p가 둘 있다
    parts[2] = "<p><sup>1</sup></p><p> </p>" + parts[2]
    bench = Bench(tmp_path, monkeypatch, one="unused")
    commit = commit_book(tmp_path / "three", {
        "chapter-1.xhtml": chapter("".join(parts[:2])),
        "chapter-2.xhtml": chapter("".join(parts[2:])),
    })  # fmt: skip
    make.GENERAL_TEXT_SOURCES[0]["commit"] = commit
    assert make.main(bench.argv(folders=[tmp_path / "three", bench.folders[1]])) == 0
    lines = capsys.readouterr().out.splitlines()
    where = [line.split(" tokens ")[0] for line in lines[:4]]
    assert where == [
        "window 0 chapter chapter-1.xhtml paragraph 0 paragraphs 1 characters 1600",
        "window 1 chapter chapter-1.xhtml paragraph 2 paragraphs 2 characters 1702",
        "window 2 chapter chapter-2.xhtml paragraph 0 paragraphs 1 characters 1600",
        "window 3 chapter chapter-2.xhtml paragraph 2 paragraphs 1 characters 1600",
    ]


@pytest.mark.parametrize("count", [0, 1, 3])
def test_the_number_of_books_is_that_of_the_registration(bench, capsys, count):
    folders = [*bench.folders, bench.folders[0]][:count]
    refused(bench.argv(folders=folders), bench.out, capsys, "--book")


def test_a_folder_without_the_registered_commit_is_refused(bench, capsys):
    refused(bench.argv(folders=bench.folders[::-1]), bench.out, capsys, "does not have the commit")


def test_a_folder_that_is_not_there_is_refused(bench, tmp_path, capsys):
    folders = [bench.folders[0], tmp_path / "nowhere"]
    refused(bench.argv(folders=folders), bench.out, capsys, "does not have the commit")


@pytest.mark.parametrize("change", ["missing", "unknown", "twice", "none", "no folder"])
def test_every_base_is_given_once(bench, capsys, change):
    (first, one), (second, two) = bench.bases.items()
    bases = {
        "missing": [(first, one)],
        "unknown": [(first, one), (second, two), ("s999", two)],
        "twice": [(first, one), (first, one), (second, two)],
        "none": [],
        "no folder": [(first, one), (second, "")],
    }[change]
    refused(bench.argv(bases=bases), bench.out, capsys, "--base-dir")


def test_a_folder_without_a_tokenizer_is_refused(bench, capsys):
    (bench.bases["s360"] / "tokenizer.json").unlink()
    refused(bench.argv(), bench.out, capsys, "tokenizer.json")


@pytest.mark.parametrize("payload", [None, b"not a tokenizer"], ids=["another", "broken"])
def test_a_tokenizer_that_is_not_the_registered_one_is_refused(bench, capsys, payload):
    path = bench.bases["s360"] / "tokenizer.json"
    path.write_bytes(payload or path.read_bytes() + b"\n")
    refused(bench.argv(), bench.out, capsys, "tokenizer")


@pytest.mark.parametrize("kind", ["file", "link"])
def test_an_existing_output_is_kept(bench, tmp_path, capsys, kind):
    if kind == "file":
        bench.out.write_bytes(b"before")
    else:
        bench.out.symlink_to(tmp_path / "nowhere")
    assert make.main(bench.argv()) == 2
    said = capsys.readouterr()
    assert said.out == "" and said.err.count("\n") == 1 and "already" in said.err
    if kind == "file":
        assert bench.out.read_bytes() == b"before"
    else:
        assert bench.out.is_symlink() and not (tmp_path / "nowhere").exists()


def test_an_output_folder_that_is_not_there_is_refused(bench, tmp_path, capsys):
    bench.out = tmp_path / "nowhere/out.jsonl"
    assert make.main(bench.argv()) == 2
    said = capsys.readouterr()
    assert said.err.count("\n") == 1 and not (tmp_path / "nowhere").exists()


@pytest.mark.parametrize("extra", [["--window", "3"], ["--skip", "1"], ["more"]])
def test_there_is_no_other_argument(bench, capsys, extra):
    refused([*bench.argv(), *extra], bench.out, capsys, "unrecognized")


BROKEN = {
    "the body has two sections": (page("<section/><section/>"), "one section"),
    "not XML": ("<html>", "XML"),
    "no paragraph at the base point": (
        chapter(paragraph("x", 1600) + paragraph("y", 100_000)), "no paragraph starts",
    ),
    "the book ends": (
        chapter("".join(segments("A", s15="<hr/>".join(paragraph("x", 1000) for _ in range(4))))),
        "the book ends",
    ),
    "two windows": (
        chapter("".join(segments("A", s3="<hr/>".join(paragraph("x", 1000) for _ in range(4))))),
        "two windows",
    ),
    "a short window": (
        chapter("".join(segments("A", s3=f"<p>{counted(255, 300)}</p>" + paragraph("y", 2400)))),
        "255 tokens",
    ),
}  # fmt: skip


@pytest.mark.parametrize("name", BROKEN)
def test_an_error_of_the_rules_leaves_no_file(bench, tmp_path, capsys, name):
    text, reason = BROKEN[name]
    commit = commit_book(tmp_path / "broken", {"chapter-1.xhtml": text})
    make.GENERAL_TEXT_SOURCES[1]["commit"] = commit
    argv = bench.argv(folders=[bench.folders[0], tmp_path / "broken"])
    refused(argv, bench.out, capsys, reason)


def test_the_module_is_a_command(tmp_path):
    """따로 띄운 명령에는 등록된 책과 hash가 그대로다. 빈 저장소에는 등록된 commit이 없다."""
    for name in ("one", "two"):
        (tmp_path / name).mkdir()
        run_git(tmp_path / name, "init", "-q")
    out = tmp_path / "out.jsonl"
    words = ["--book", tmp_path / "one", "--book", tmp_path / "two", "--base-dir",
             f"s135={tmp_path}", "--base-dir", f"s360={tmp_path}", "--out", out]  # fmt: skip
    done = subprocess.run(
        [sys.executable, "-m", MODULE, *map(str, words)],
        cwd=ROOT, capture_output=True, text=True, timeout=120,
    )  # fmt: skip
    assert done.returncode == 2 and done.stdout == ""
    assert done.stderr.count("\n") == 1 and "does not have the commit" in done.stderr
    assert "Traceback" not in done.stderr and not out.exists()


# --- 규칙 1: 책의 글 ---------------------------------------------------------------------------


def test_only_the_chapter_files_are_read_in_the_order_of_their_numbers(tmp_path):
    names = [
        "chapter-10.xhtml", "chapter-2.xhtml", "chapter-1.xhtml", "chapter-02.xhtml",
        "introduction.xhtml", "endnotes.xhtml", "chapter-3.xhtml.bak", "chapter-x.xhtml",
        "my-chapter-4.xhtml", "chapter-5-1.xhtml", "src/epub/text/more/chapter-6.xhtml",
        "src/epub/chapter-7.xhtml", "src/epub/text/chapter-8_xhtml",
    ]  # fmt: skip
    found = read(tmp_path, {name: chapter(f"<p>{name}</p>") for name in names})
    # 02와 2는 번호가 같아 이름의 문자열 순이다
    assert [one.text for one in found] == [
        "chapter-1.xhtml", "chapter-02.xhtml", "chapter-2.xhtml", "chapter-10.xhtml",
    ]  # fmt: skip
    assert [one.chapter for one in found] == [one.text for one in found]


@pytest.mark.parametrize(
    "body",
    ["", "<section/><section/>", "<section/><p>a</p>", "<div><section/></div>",
     '<section xmlns="urn:other"/>'],
)  # fmt: skip
def test_the_body_has_one_section(tmp_path, body):
    with pytest.raises(ValueError, match="one section"):
        read(tmp_path, {"chapter-1.xhtml": page(body)})


def test_a_section_inside_another_element_is_not_read(tmp_path):
    inside = (
        "<p>a</p><div><section><p>no</p></section></div>"
        "<blockquote><p>no</p></blockquote><header><p>no</p></header><p>b</p>"
    )
    assert texts(tmp_path, inside) == ["a", "b"]


def test_comments_are_dropped_and_references_are_characters(tmp_path):
    inside = "<!-- no --><p>a<!-- no -->b</p>loose<p>caf&#233; &amp; &#x201C;c&#x201D;</p>"
    assert texts(tmp_path, inside) == ["ab", "café & “c”"]


@pytest.mark.parametrize(
    "inside",
    ['<p class="x">no</p>', '<p epub:type="x">no</p>', "<p>no<br/>no</p>",
     '<p>no<a href="x">1</a></p>', "<p>no<sup>1</sup></p>", "<p><i>no<b>no</b></i></p>", '<p>no<i xmlns="urn:other">x</i></p>',
     '<p xmlns="urn:other">no</p>', "<blockquote><p>no</p></blockquote>"],
)  # fmt: skip
def test_what_is_not_a_paragraph(tmp_path, inside):
    assert texts(tmp_path, f"<p>a</p>{inside}<p>b</p>") == ["a", "b"]


def test_the_four_elements_may_be_nested_and_have_attributes(tmp_path):
    inside = (
        '<p>a <abbr epub:type="x">Mr.</abbr> <em>b</em> <span class="y" id="z">'
        '<i xml:lang="fr">c <abbr>d<em>e</em></abbr></i> f</span> g</p>'
    )
    assert texts(tmp_path, inside) == ["a Mr. b c de f g"]


def test_an_inner_section_is_read_where_it_stands(tmp_path):
    inside = (
        "<p>a</p><section><h3>T</h3><p>b</p><section><p>c</p></section><p>d</p></section><p>e</p>"
    )
    found = read(tmp_path, inside)
    assert [one.text for one in found] == ["a", "b", "c", "d", "e"]
    assert [one.number for one in found] == [0, 1, 2, 3, 4]


def test_the_commit_is_read_and_not_the_working_tree(tmp_path):
    commit = commit_book(tmp_path / "book", {"chapter-1.xhtml": chapter("<p>a</p>")})
    (tmp_path / "book/src/epub/text/chapter-1.xhtml").write_text(chapter("<p>changed</p>"))
    (tmp_path / "book/src/epub/text/chapter-2.xhtml").write_text(chapter("<p>new</p>"))
    assert [one.text for one in make.read_paragraphs(tmp_path / "book", commit)] == ["a"]


# --- 규칙 2: 문단의 글 -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "given, expected",
    [
        ("a\u2060b\u200ac", "abc"),
        ("a\u00a0b\u202fc", "a b c"),
        ("a \t\r\n\f\v b", "a b"),
        ("\n\t a\v", "a"),
        ("a \u2060 b", "a b"),
        ("a\u00a0 \u202fb", "a b"),
        ("\u00a0a\u202f", "a"),
        ("\u2060 a \u200a", "a"),
        ("\u2009a\u2009", "\u2009a\u2009"),
        ("a\u2009 \u2009b", "a\u2009 \u2009b"),
        ("\u3000“é”—\u2003", "\u3000“é”—\u2003"),
        ("\x85a\u2028", "\x85a\u2028"),
        (" \u2060\u00a0\n", ""),
    ],
)
def test_the_text_of_a_paragraph(given, expected):
    assert make.clean(given) == expected


def test_the_text_is_cleaned_in_the_book(tmp_path):
    inside = (
        "<p>\n\t\ta &#x2060; b<i>c</i>&#13;tail&#xA0;<em>d</em>\n\t\tend </p>"
        "<p>&#x2060; &#x200A;&#xA0;</p><p>&#x2009;x&#x2009;</p>"
    )
    found = read(tmp_path, inside)
    assert [one.text for one in found] == ["a bc tail d end", "\u2009x\u2009"]
    assert [one.number for one in found] == [0, 1]


def test_the_length_is_the_number_of_code_points(tmp_path):
    """BMP 밖의 글자 하나가 1이다: 1,599자와 그 글자 하나면 1,600이다."""
    reached = f"<p>\U0001d49c{filler('x', 1599)}</p>" + paragraph("y", 2400)
    assert chosen(tmp_path, "".join(segments(s3=reached)))[3] == ["\U0001d49c" + filler("x", 1599)]


# --- 규칙 3: 구간 ------------------------------------------------------------------------------


def test_the_base_points_are_the_floor_of_the_sixteenths(tmp_path):
    """길이 64,009. 기준점은 0, 4,000(.56), 8,001(.13), 12,001(.69), 16,002(.25), …다.

    문단 2는 4,000에서, 문단 6은 12,001에서 시작한다(기준점과 같다). 문단 4는 8,000에서
    시작한다(기준점보다 1 작다). 문단 6부터는 2,000마다다.
    """
    lengths = [2000, 2000, 2000, 2000, 2001, 2000, *[2000] * 25, 2008]
    assert sum(lengths) == 64_009
    found = chosen(tmp_path, "".join(paragraph(f"n{n}", size) for n, size in enumerate(lengths)))
    firsts = [0, 2, 5, 6, 9, 11, 13, 15, 17, 19, 21, 23, 25, 27, 29, 31]
    assert found == [[filler(f"n{n}", lengths[n])] for n in firsts]


@pytest.mark.parametrize(
    "lengths, taken",
    [((800, 800, 2400), 2), ((800, 799, 801, 1600), 3), ((1600, 2400), 1), ((1599, 1, 2400), 2),
     ((3000, 1000), 1)],
)  # fmt: skip
def test_a_window_ends_when_it_reaches_the_length(tmp_path, lengths, taken):
    """문단 사이의 줄바꿈은 길이의 합에 들지 않는다(1,599에서 멈추지 않는다)."""
    marks = [str(n) if size > 1 else "." for n, size in enumerate(lengths)]
    listed = [filler(mark, size) if size > 1 else "." for mark, size in zip(marks, lengths)]
    found = chosen(tmp_path, "".join(segments(s3="".join(f"<p>{one}</p>" for one in listed))))
    assert found[3] == listed[:taken]
    assert found[2] == [filler("2.0", 1600)] and found[4] == [filler("4.0", 1600)]


W, X, Y = paragraph("w", 800), paragraph("x", 800), paragraph("y", 800)
Z = paragraph("z", 1600)
BREAKS = {
    "an element that is not p": f"{W}<hr/>{X}{Y}{Z}",
    "a blockquote": f"{W}<blockquote><p>no</p></blockquote>{X}{Y}{Z}",
    "into an inner section": f"{W}<section>{X}{Y}</section>{Z}",
    "out of an inner section": f"<section>{W}</section>{X}{Y}{Z}",
    "an empty inner section": f"{W}<section/>{X}{Y}{Z}",
    "a p with an attribute": f'{W}<p class="x">no</p>{X}{Y}{Z}',
    "a p with another element": f"{W}<p>no<br/>no</p>{X}{Y}{Z}",
    "an empty p": f"{W}<p>&#x2060;</p>{X}{Y}{Z}",
    "the next chapter": f"{W}</section></body></html>|{X}{Y}{Z}",
}


@pytest.mark.parametrize("name", BREAKS)
def test_a_break_drops_what_was_gathered(tmp_path, name):
    inside = "".join(segments(s3=BREAKS[name]))
    if name == "the next chapter":
        one, two = inside.replace("</section></body></html>", "").split("|")
        chapters = {"chapter-1.xhtml": chapter(one), "chapter-2.xhtml": chapter(two)}
        paragraphs = read(tmp_path, chapters)
    else:
        paragraphs = read(tmp_path, inside)
    window = make.choose(paragraphs)[3]
    assert [one.text for one in window] == [filler("x", 800), filler("y", 800)]


def test_a_comment_and_loose_text_are_no_break(tmp_path):
    inside = "".join(segments(s3=f"{W}<!-- no -->loose{X}{Y}{Z}"))
    assert chosen(tmp_path, inside)[3] == [filler("w", 800), filler("x", 800)]


def test_the_paragraphs_are_joined_by_two_newlines(tmp_path, monkeypatch, capsys):
    bench = Bench(tmp_path, monkeypatch, one="".join(segments("A", s3=f"{W}{X}{Y}{Z}")))
    assert make.main(bench.argv()) == 0
    line = bench.out.read_bytes().split(b"\n")[3]
    expected = f'"text": "{filler("w", 800)}\\n\\n{filler("x", 800)}"}}'
    assert line.endswith(expected.encode("utf-8"))


@pytest.mark.parametrize(
    "inside, reason",
    [
        ("", "no paragraph starts"),
        (paragraph("x", 1600) + paragraph("y", 100_000), "no paragraph starts"),
        ("".join(segments(s15="<hr/>".join([X] * 5))), "the book ends"),
        # 구간 3의 마지막 1,000자가 구간 4의 첫 문단에 이어진다
        ("".join(segments(s3="<hr/>".join([paragraph("x", 1000)] * 4))), "two windows"),
    ],
    ids=["empty", "base point", "end", "twice"],
)
def test_the_errors_of_the_windows(tmp_path, inside, reason):
    with pytest.raises(ValueError, match=reason):
        chosen(tmp_path, inside)


def test_the_same_text_at_two_places_is_two_paragraphs(tmp_path):
    same = paragraph("same", 1600) + paragraph("y", 2400)
    found = chosen(tmp_path, "".join(segments(s3=same, s4=same)))
    assert found[3] == found[4] == [filler("same", 1600)]


# --- 규칙 4: 길이의 확인과 파일 ----------------------------------------------------------------


@pytest.mark.parametrize("book", ["one", "two"])
@pytest.mark.parametrize(
    "words, dashes, short", [(255, 300, "s135"), (300, 255, "s360"), (256, 256, None)]
)
def test_each_window_has_enough_tokens_in_both(
    tmp_path, monkeypatch, capsys, words, dashes, short, book
):
    """special token을 붙이면 256인 구간도 255다."""
    inside = f"<p>{counted(words, dashes)}</p>" + paragraph("y", 2400)
    bench = Bench(tmp_path, monkeypatch, **{book: "".join(segments("A", s3=inside))})
    if short:
        refused(bench.argv(), bench.out, capsys, f"255 tokens of {short}")
        return
    assert make.main(bench.argv()) == 0
    line = capsys.readouterr().out.splitlines()[3 if book == "one" else 19]
    assert line.endswith(" characters 1600 tokens s135 256 s360 256")


def test_characters_are_not_escaped(tmp_path, monkeypatch, capsys):
    start = "“Café” — \U0001d49c \\ "
    inside = f"<p>{start}{filler('x', 1600)}</p>" + paragraph("y", 2400 - len(start))
    bench = Bench(tmp_path, monkeypatch, two="".join(segments("B", s0=inside)))
    assert make.main(bench.argv()) == 0
    line = bench.out.read_bytes().split(b"\n")[16]
    head = (
        '{"window": 16, "title": "Two", "repository": "test/two", '
        f'"commit": "{bench.commits[1]}", "text": "“Café” — \U0001d49c \\\\ x a-b '
    )
    assert line.startswith(head.encode("utf-8"))


# --- 코드가 하지 않는 것 -----------------------------------------------------------------------


def sources() -> dict[str, str]:
    found = {path.name: path.read_text(encoding="utf-8") for path in PACKAGE.glob("*.py")}
    assert {"__init__.py", "__main__.py", "make.py"} <= set(found)
    return found


def test_the_package_has_no_network_and_one_place_for_git():
    calls = []
    for name, text in sources().items():
        tree = ast.parse(text)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported |= {one.name.split(".")[0] for one in node.names}
            elif isinstance(node, ast.ImportFrom):
                imported.add((node.module or "").split(".")[0])
        assert not imported & {"urllib", "http", "requests", "socket", "ftplib"}, name
        for function in [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)]:
            calls += [
                (name, function.name) for node in ast.walk(function)
                if isinstance(node, ast.Attribute) and ast.unparse(node.value) == "subprocess"
                and node.attr in ("run", "Popen", "call", "check_call", "check_output")
            ]  # fmt: skip
        assert "os.system" not in text and "os.popen" not in text
        assert text.count("subprocess.") == text.count("subprocess.run(")
    assert calls == [("make.py", "git")]


def test_the_package_does_not_name_what_it_made():
    for name, text in sources().items():
        assert "general_text.jsonl" not in text and "RULES.md" not in text, name


@pytest.mark.parametrize("command", ["fetch", "log", "config", "-c", "cat_file"])
def test_the_git_function_refuses_other_commands(tmp_path, command):
    with pytest.raises(ValueError, match="only"):
        make.git(tmp_path, command)


def test_a_git_directory_given_from_outside_is_not_used(tmp_path, monkeypatch):
    commit = commit_book(tmp_path / "book", {"chapter-1.xhtml": chapter("<p>a</p>")})
    commit_book(tmp_path / "other", {"chapter-1.xhtml": chapter("<p>other</p>")})
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "other/.git"))
    assert [one.text for one in make.read_paragraphs(tmp_path / "book", commit)] == ["a"]


# --- 커밋한 파일 -------------------------------------------------------------------------------


def test_the_committed_file_is_accepted_and_keeps_the_rules():
    windows = reader.read(MADE)
    assert len(windows) == 32
    for window in windows:
        lengths = [len(one) for one in window["text"].split("\n\n")]
        assert sum(lengths) >= 1600 > sum(lengths[:-1])
        assert not re.search("[\u2060\u200a\u00a0\u202f\t]|  ", window["text"])


def test_the_documents_have_the_hash_of_the_committed_file():
    payload = MADE.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    rules, readme = (path.read_text(encoding="utf-8") for path in (RULES, README))
    assert rules.count(f"`{digest}`") == 1 and f"{len(payload)} bytes" in rules
    assert readme.count(digest) == 1
    (part,) = re.findall(r"^\*\*일반 글\.\*\*.*?(?=^\*\*)", readme, flags=re.DOTALL | re.MULTILINE)
    assert digest in part and "general_text.jsonl" in part


def test_the_table_of_the_rules_is_that_of_the_file():
    rules = RULES.read_text(encoding="utf-8")
    rows = re.findall(
        r"^\| (\d+) \| `chapter-\d+\.xhtml` (\d+) \| (\d+) \| (\d+) \| (\d+) / (\d+) \|$",
        rules, flags=re.MULTILINE,
    )  # fmt: skip
    windows = reader.read(MADE)
    assert [int(row[0]) for row in rows] == list(range(32))
    for row, window in zip(rows, windows):
        assert int(row[2]) == len(window["text"].split("\n\n"))
        assert int(row[3]) == len(window["text"])
        assert int(row[4]) >= 256 and int(row[5]) >= 256

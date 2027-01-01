"""설계 문서의 계약 표와 고정 문장을 원문에서 읽어 확인한다."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from fcl.model.contracts.records import RECORDS_FILE
from fcl.model.contracts.terms import CONFUSIONS, LEFT_OUT, TERMS
from fcl.model.groups.placeholder import MARKER_FILE

ROOT = Path(__file__).resolve().parents[2]
DOCUMENT_PATH = ROOT / "docs/21-p1-melete-mvp.md"
DOCUMENT_TEXT = DOCUMENT_PATH.read_text(encoding="utf-8")


# `(문서 텍스트, 문장)`을 한 항목씩 더하면 문서의 고정 문장을 확장할 수 있다.
FIXED_SENTENCES: list[tuple[str, str]] = [
    (
        DOCUMENT_TEXT,
        "모델 쪽 군의 기록: arm의 정의, 조각마다의 판정과 쓰기, store의 이동, Sleep, 질문",
    ),
    (
        DOCUMENT_TEXT,
        "군의 자리가 비어 있다는 표지. 이 파일이 있는 run은 결과가 아니다",
    ),
    (
        DOCUMENT_TEXT,
        "`model_records.jsonl`의 줄과 칸은 `fcl/model/contracts/records.py`가, 줄끼리의 규칙과 `metrics.jsonl`과의 대조는 `fcl/model/contracts/record_checks.py`가 정한다.",
    ),
    (
        DOCUMENT_TEXT,
        "두 모듈을 `python -m`으로 부르면 규칙과 한계를 평문으로 낸다.",
    ),
    (
        DOCUMENT_TEXT,
        "합계는 언제나 `metrics.jsonl`에서 낸다.",
    ),
    (
        DOCUMENT_TEXT,
        "지금 정의한 arm의 정의와 설정의 칸은 `fcl/model/contracts/arms.py`가 hash로 고정한다(`python -m fcl.model.contracts.arms`).",
    ),
    (
        DOCUMENT_TEXT,
        "이 절의 결론: 세 경우의 판정, store의 층, 여섯 시계, 근거의 출처를 가리키는 낱말의 뜻을 계약 코드(`fcl/model/contracts/terms.py`)가 고정한다.",
    ),
    (
        DOCUMENT_TEXT,
        "아래 두 표의 글은 그 코드의 글과 같다.",
    ),
    (
        DOCUMENT_TEXT,
        "문서끼리 다르게 적은 곳과 이 계약이 정한 것은 `python -m fcl.model.contracts.terms`가 용어마다 낸다.",
    ),
    (
        DOCUMENT_TEXT,
        "시험마다 값을 어느 파일의 어느 칸에서 읽는지와 아직 자리가 없는 값은 `fcl/model/contracts/l0.py`에 있다(`python -m fcl.model.contracts.l0`).",
    ),
    (
        DOCUMENT_TEXT,
        "아홉 모두 NOT RUN이다.",
    ),
]

# 이 변경은 문장을 덧붙이는 일만 하므로 교체 전 문장은 없다.
REPLACED_SENTENCES: list[tuple[str, str]] = []


def _section(document: str, number: str) -> str:
    """Return the numbered level-three section, stopping at the next heading."""
    heading = re.search(rf"(?m)^### {re.escape(number)}\s[^\n]*", document)
    assert heading is not None, f"section {number} is missing"
    following = re.search(r"(?m)^#{1,3} \S", document[heading.end() :])
    end = heading.end() + following.start() if following else len(document)
    return document[heading.start() : end]


def _tables(section: str) -> list[list[list[str]]]:
    """Read consecutive Markdown table lines without constructing rows from code."""
    groups: list[list[str]] = []
    current: list[str] = []
    for line in section.splitlines():
        if line.lstrip().startswith("|"):
            current.append(line.strip())
        elif current:
            groups.append(current)
            current = []
    if current:
        groups.append(current)

    parsed: list[list[list[str]]] = []
    for group in groups:
        rows = []
        for line in group:
            assert line.startswith("|") and line.endswith("|"), line
            rows.append([cell.strip() for cell in line[1:-1].split("|")])
        parsed.append(rows)
    return parsed


def _table_rows(table: list[list[str]], expected_header: list[str]) -> list[list[str]]:
    assert len(table) >= 2
    assert table[0] == expected_header
    assert len(table[1]) == len(expected_header)
    assert all(re.fullmatch(r":?-{3,}:?", cell) for cell in table[1])
    assert all(len(row) == len(expected_header) for row in table[2:])
    return table[2:]


def _source_text(sources: tuple[tuple[str, str], ...]) -> str:
    by_file: dict[str, list[str]] = {}
    for path, section in sources:
        by_file.setdefault(Path(path).name, []).append(section)
    return "; ".join(
        f"{filename} {', '.join(sections)}" for filename, sections in by_file.items()
    )


def test_the_terms_table_matches_the_contract_in_order():
    tables = _tables(_section(DOCUMENT_TEXT, "1.7"))
    assert len(tables) == 2
    rows = _table_rows(tables[0], ["용어", "코드 이름", "뜻", "근거"])
    assert len(rows) == 28
    expected = [
        [term.name, term.code or "없음", term.meaning, _source_text(term.sources)]
        for term in TERMS
    ]
    assert rows == expected


def test_the_confusions_table_matches_the_contract_in_order():
    tables = _tables(_section(DOCUMENT_TEXT, "1.7"))
    assert len(tables) == 2
    rows = _table_rows(tables[1], ["이름", "섞지 않는 둘", "막는 검사"])
    assert len(rows) == 16
    expected = [
        [item.name, f"{item.left} / {item.right}", ", ".join(item.refused_by)]
        for item in CONFUSIONS
    ]
    assert rows == expected


def test_the_left_out_lines_match_the_contract_in_order():
    section = _section(DOCUMENT_TEXT, "1.7")
    lines = [line for line in section.splitlines() if line.startswith("- ")]
    assert lines == [f"- {name}: {reason}" for name, reason in LEFT_OUT]


def test_the_run_tree_names_match_the_two_contract_constants():
    section = _section(DOCUMENT_TEXT, "7.9")
    (figure,) = re.findall(r"(?ms)^```text\n(.*?)^```(?=\n|\Z)", section)
    filenames = tuple(
        re.match(r"\s*(\S+)", line).group(1)
        for line in figure.splitlines()
        if "모델 쪽 군의 기록" in line or "군의 자리가 비어 있다는 표지" in line
    )
    assert filenames == (RECORDS_FILE, MARKER_FILE)


@pytest.mark.parametrize(
    ("document", "sentence"), FIXED_SENTENCES, ids=range(len(FIXED_SENTENCES))
)
def test_the_fixed_sentences_appear_once(document: str, sentence: str):
    assert document.count(sentence) == 1


def test_the_replaced_sentences_are_absent():
    for document, sentence in REPLACED_SENTENCES:
        assert sentence not in document

"""설계 문서의 계약 표와 고정 문장을 원문에서 읽어 확인한다."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import fcl.model.contracts.arms as arms_contract
import fcl.model.contracts.records as records_contract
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
    (
        DOCUMENT_TEXT,
        " Sleep과 OL-1이 없는 `hope-nosleep`의 태그는 `Hope-Attention형{NMM:0, CMS:1(반복 적용), SM:0} + Sleep[없음]{KS:0, DR:0} / base=<id>@<revision> / fn=exact / grad=없음 / code=own / scale=0`이다. k_w = 1이면 CMS는 2다.",
    ),
    (
        DOCUMENT_TEXT,
        "이름 단서를 지운 조각(§5.5)에는 장소, 사람, 사물의 이름이 없다. 그러나 생성기가 지어낸 동사는 남고, 고정 낱말 목록 밖의 낱말이라 위의 규칙으로는 이름 집합에 든다. 그래서 `mel-lexroute`는 이 칸에서도 겹치는 동사로 항목을 고를 수 있다. 평가자 쪽에 조각마다 이 규칙을 글자로 흉내 낸 결과가 맞는지와 가장 최근 항목이 맞는지를 적고, 앞 조각과 context가 같은 조각과 돌아온 조각을 갈라 보고한다. 이 재료에서 두 arm의 차이는 작게 나올 수 있고 그것이 찾기 주장의 상한이다.",
    ),
    (
        DOCUMENT_TEXT,
        " 사용자의 답이 어느 대기 버퍼에 붙는지는 아직 정하지 않았다(OPEN, P1-T20).",
    ),
    (
        DOCUMENT_TEXT,
        ". store가 없는 arm의 빠른 상태에는 표시로 남길 항목이 없다. source를 철회하거나 바꾸면 A0와 B = 0에서 시작해 남은 조각을 받은 순서대로 다시 쓴다(바꾼 글은 원래 조각의 자리에 선다)",
    ),
    (
        DOCUMENT_TEXT,
        " 조각 k개는 두 종류의 창에서 고른다. 이어진 창은 c의 조각을 시간 순으로 한 칸씩 민 것이고, 수정 창은 옛 값을 말한 가장 가까운 앞 조각과 수정 조각을 함께 담은 것이다(수정 질문은 이어진 창에서 거의 나오지 않는다).",
    ),
    (
        DOCUMENT_TEXT,
        "(3) c에 관한 질문 n개(n = 4, [자리표시])에 답한다.",
    ),
    (
        DOCUMENT_TEXT,
        " u는 perplexity를 재는 일반 글과 같은 규칙으로, 평가에 쓰지 않은 다른 책 둘에서 새로 뽑는다. 평가용 구간은 학습에 넣지 않는다.",
    ),
    (
        DOCUMENT_TEXT,
        " 임시 값으로 낸 점수는 근거가 아니다. SPK-1 뒤에 바꾼다.",
    ),
    (
        DOCUMENT_TEXT,
        "| norm clip | [자리표시]. 지금 쓰는 임시 값 1.0 |",
    ),
    (
        DOCUMENT_TEXT,
        "| 안쪽 step 크기의 초기값 | [자리표시], dev 격자. 지금 쓰는 임시 값 1.0 |",
    ),
    (
        DOCUMENT_TEXT,
        "| A0의 출발값 | 행렬마다 평균 0, 표준편차 1/√(입력 차원)인 정규 분포. init_seed 0(임시) | 이 문서의 선택 | `fcl/model/fast/branch.py` |",
    ),
    (
        DOCUMENT_TEXT,
        ". 생성기의 관측 조각은 약 36 token이다(2026-12-31의 어림). 소규모 학습의 분량은 에피소드 수가 아니라 token 수로 정한다",
    ),
    (
        DOCUMENT_TEXT,
        "필드: train world id, context id, 조각 목록(piece id, 본문), 창의 종류(`window`: `run`, `revision`), 증강 변형",
    ),
    (
        DOCUMENT_TEXT,
        "모델 역할의 확장(P1-T28)이 식별 가능성을 audit한다: 지운 뒤에 남은 (role, verb) 칸이 앞의 조각에서 이미 드러났고, 그 결과가 맞는 context가 정확히 하나인가. 규칙표가 같은 context가 앞에 더 있으면 고르지 않는다. 식별할 수 없는 조각은 고르지 않는다. 지운 세계는 바탕 세계와 다른 폴더에 두고 바탕의 hash를 함께 적는다.",
    ),
    (
        DOCUMENT_TEXT,
        "| 이웃 context 쌍(구조 이웃) | 두 종류를 이름을 달리해 담는다. `structure`는 같은 구조(F1에서 같은 role과 verb 집합)이고 결과 규칙이 다른 두 context다. `structure-shared-cell`은 같은 (role, verb) 칸을 함께 갖고 그 가운데 결과가 다른 칸이 있는 두 context다. 쓰는 곳의 기본은 뒤의 것이다(앞의 것은 대부분의 세계에서 한 쌍도 나오지 않는다) |",
    ),
    (
        DOCUMENT_TEXT,
        "조각 안에서 context를 가리키는 글자 구간(장소 이름, 별칭, 사람 이름의 첫 등장)의 시작과 끝 offset(글자 단위. 끝은 그다음 글자의 자리다) |",
    ),
    (
        DOCUMENT_TEXT,
        "⑨용으로 store에 없는 context의 조각과 미리 쓴 사용자 답(아니라는 말과 장소 이름. 새 곳이라고 말하지 않는다).",
    ),
    (
        DOCUMENT_TEXT,
        "세계 20(dev-A 열, dev-B 열) × 조각 10(이웃 쌍과 단서가 어려운 조각 포함, §5.5)에서",
    ),
    (
        DOCUMENT_TEXT,
        ". 서명과 임계는 dev-A에서 고르고 dev-B는 되풀이의 확인에만 쓴다",
    ),
    (
        DOCUMENT_TEXT,
        "`mel-nosleep`, `replay-only`, `mel-randdelta`도 투입을 따로 돌리지 않는다(Sleep 전 snapshot이나 같은 state에 묻고, `replay-only`는 복사본에서 Sleep 대신 replay만 한다). `hope-nosleep`은 따로 투입한다(감독 세션이 정했다, 2026-12-31. 짝을 이루는 두 run이 서로의 투입에 기대지 않게 한다). 따로 도는 것은 `hope-nosleep`과 다른 `mel-` arm 열둘의 세션,",
    ),
    (
        DOCUMENT_TEXT,
        "학습 군 세션 = world × 렌더링 2 × seed 3 × 세션 15종(2026-12-31에 `hope-nosleep`의 세션을 더했다. 이 절의 표와 §5.9, §10.1의 수와 시간은 14종으로 낸 2026-12-03의 어림이고, 첫 실측 뒤 다시 낼 때 15종으로 센다. 세션은 투입을 따로 도는 단위다.",
    ),
    (
        DOCUMENT_TEXT,
        "`hope` 세션은 바닥 둘의 질문을 함께 묻는다(질문 3배. 위의 어림에서는 `hope-nosleep`까지 4배였다). `hope-nosleep`은 제 세션을 돈다.",
    ),
    (
        DOCUMENT_TEXT,
        " `hope-nosleep`은 P1-T08이 `hope`보다 먼저 만드는 arm이다. 통과 조건이 요구하는 네 arm에는 들지 않지만 같은 CLI로 돈다.",
    ),
    (
        DOCUMENT_TEXT,
        "| `hope-nosleep`(통과 조건에 들지 않는다) | ① ② ③ ④ ⑤ ⑥ ⑦ ⑪ ⑫ ⑬ | ⑧ ⑨ ⑩. store와 판정, 되묻기, Sleep이 없다 | `hope`에서 ⑩을 뺀 것이다. ⑫는 빠른 상태를 처음부터 다시 만든다(LD-12) |",
    ),
    (
        DOCUMENT_TEXT,
        "| 2027-01-01 | 계약 코드와 시험 재료의 설계에 맞춤 | §1.7 용어와 혼동 금지 표. §2.2 L0 항목의 계약 위치. §3.3 `hope-nosleep` 재현 수준 태그. §3.5 단서 제거 조각의 문자열 라우팅과 대기 버퍼. §3.10 LD-12의 빠른 상태 재구성. §4.2 OL-1의 에피소드 창과 임시값. §5.3 OL-1 에피소드의 창 필드. §5.5 단서 제거 audit과 이웃 쌍·cue span·형성 대본. §6.2 SPK-2의 dev-A 선택과 dev-B 확인. §6.3 `hope-nosleep` 별도 투입. §6.4 arm 정의와 설정 계약. §6.6 세션 수와 질문 배수. §7.9 모델 기록과 자리 표지. §8.3 `hope-nosleep`의 실행 단계와 통과 조건. 작업 번호·작업 시간·CP·LD·D 번호는 바꾸지 않았다. 1.7절을 새로 뒀다 | 감독 세션 결정(2026-12-31), `fcl/model/contracts` |",
    ),
]

REPLACED_SENTENCES: list[tuple[str, str]] = [
    (
        DOCUMENT_TEXT,
        "이름 단서를 지운 조각(§5.5)에서는 추출기가 이름을 찾지 못하므로 `mel-lexroute`는 가장 최근 항목을 고른다.",
    ),
    (
        DOCUMENT_TEXT,
        "(3) c에 관한 질문 n개에 답한다.",
    ),
    (
        DOCUMENT_TEXT,
        "| norm clip | [자리표시] |",
    ),
    (
        DOCUMENT_TEXT,
        "| 안쪽 step 크기의 초기값 | [자리표시], dev 격자 |",
    ),
    (
        DOCUMENT_TEXT,
        "필드: train world id, context id, 조각 목록(piece id, 본문), 증강 변형",
    ),
    (
        DOCUMENT_TEXT,
        "생성기가 식별 가능성을 audit한다(그 조각의 관계가 그때까지의 context 가운데 하나에만 맞는가). 식별할 수 없는 조각은 고르지 않는다.",
    ),
    (
        DOCUMENT_TEXT,
        "| 이웃 context 쌍(구조 이웃) | 같은 구조(F1에서 같은 role과 verb 집합)이고 결과 규칙이 다른 두 context |",
    ),
    (
        DOCUMENT_TEXT,
        "조각 안에서 context를 가리키는 token 구간(장소 이름, 별칭, 사람 이름의 첫 등장)의 시작과 끝 offset |",
    ),
    (
        DOCUMENT_TEXT,
        "⑨용으로 store에 없는 context의 조각과 미리 쓴 사용자 답.",
    ),
    (
        DOCUMENT_TEXT,
        "세계 20 × 조각 10(이웃 쌍과 단서가 어려운 조각 포함, §5.5)에서",
    ),
    (
        DOCUMENT_TEXT,
        "`mel-nosleep`, `hope-nosleep`, `replay-only`, `mel-randdelta`도 투입을 따로 돌리지 않는다(Sleep 전 snapshot이나 같은 state에 묻고, `replay-only`는 복사본에서 Sleep 대신 replay만 한다). 따로 도는 것은 다른 `mel-` arm 열둘의 세션,",
    ),
    (
        DOCUMENT_TEXT,
        "학습 군 세션 = world × 렌더링 2 × seed 3 × 세션 14종(투입을 따로 도는 단위다.",
    ),
    (
        DOCUMENT_TEXT,
        "`hope` 세션은 `hope-nosleep`과 바닥 둘의 질문을 함께 묻는다(질문 4배).",
    ),
]


def _fixed_sentence(prefix: str) -> str:
    matches = [
        sentence for _, sentence in FIXED_SENTENCES if sentence.startswith(prefix)
    ]
    assert len(matches) == 1, f"fixed sentence prefix {prefix!r} matched {len(matches)}"
    return matches[0]


def _section(document: str, number: str, heading_level: int = 3) -> str:
    """Return a numbered section up to the next heading at this level or above."""
    marker = "#" * heading_level
    heading = re.search(
        rf"(?m)^{re.escape(marker)} {re.escape(number)}\s[^\n]*", document
    )
    assert heading is not None, f"section {number} is missing"
    following = re.search(
        rf"(?m)^#{{1,{heading_level}}} \S", document[heading.end() :]
    )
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


def test_the_terms_section_heading_is_exact():
    assert _section(DOCUMENT_TEXT, "1.7").splitlines()[0] == "### 1.7 용어와 혼동 금지"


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
    for prefix in (
        "모델 쪽 군의 기록: arm의 정의",
        "군의 자리가 비어 있다는 표지.",
    ):
        assert _fixed_sentence(prefix) in figure

    record_sentences = tuple(
        _fixed_sentence(prefix)
        for prefix in (
            "`model_records.jsonl`의 줄과 칸은",
            "두 모듈을 `python -m`으로 부르면",
            "합계는 언제나",
        )
    )
    record_bullets = [
        line
        for line in section.splitlines()
        if line.startswith("- ")
        and all(sentence in line for sentence in record_sentences)
    ]
    assert len(record_bullets) == 1, (
        "7.9 must keep all three records sentences in one bullet"
    )


@pytest.mark.parametrize(
    ("section_number", "heading_level", "sentence_prefix"),
    [
        ("2.2", 3, "시험마다 값을 어느 파일의 어느 칸에서 읽는지"),
        ("2.2", 3, "아홉 모두 NOT RUN이다."),
        ("6.4", 3, "지금 정의한 arm의 정의와 설정의 칸"),
        ("8.3", 3, "| `hope-nosleep`(통과 조건에 들지 않는다) |"),
        ("13.", 2, "| 2027-01-01 |"),
    ],
    ids=[
        "section-2.2-l0-contract-location",
        "section-2.2-l0-not-run-notice",
        "section-6.4-arm-contract-notice",
        "section-8.3-hope-nosleep-row",
        "section-13-2027-01-01-change-row",
    ],
)
def test_selected_fixed_sentences_are_in_their_sections(
    section_number: str, heading_level: int, sentence_prefix: str
):
    section = _section(DOCUMENT_TEXT, section_number, heading_level)
    sentence = _fixed_sentence(sentence_prefix)
    target = section.splitlines() if sentence.startswith("|") else section
    assert sentence in target, (
        f"fixed sentence is missing from section {section_number}"
    )


def test_the_l0_contract_notice_follows_the_l0_table():
    section = _section(DOCUMENT_TEXT, "2.2")
    l0_table_end = re.search(r"(?m)^\| MP-L0-9 \|[^\n]*(?:\n\|[^\n]*)*", section)
    assert l0_table_end is not None, "L0 table is missing its MP-L0-9 row"
    after_l0_table = section[l0_table_end.end() :]
    assert _fixed_sentence("시험마다 값을 어느 파일의 어느 칸에서 읽는지") in after_l0_table
    assert _fixed_sentence("아홉 모두 NOT RUN이다.") in after_l0_table


def test_the_midpoint_intro_names_the_four_gate_arms():
    section = _section(DOCUMENT_TEXT, "8.3")
    arm_sentence = next(
        line.split(". ", 1)[0]
        for line in section.splitlines()
        if line.startswith("- **arm.**")
    )
    assert all(
        f"`{arm}`" in arm_sentence for arm in ("base", "ctx-full", "hope", "mel-full")
    )


def test_hope_nosleep_row_is_in_the_midpoint_arm_table():
    section = _section(DOCUMENT_TEXT, "8.3")
    table = re.search(r"(?m)^표 \(가\) [^\n]*\n\n(?:\|[^\n]*\n)+", section)
    assert table is not None, "table (가) is missing"
    row = _fixed_sentence("| `hope-nosleep`(통과 조건에 들지 않는다) |")
    assert row in table.group().splitlines()


@pytest.mark.parametrize(
    ("document", "sentence"), FIXED_SENTENCES, ids=range(len(FIXED_SENTENCES))
)
def test_the_fixed_sentences_appear_once(document: str, sentence: str):
    assert document.count(sentence) == 1


def test_the_replaced_sentences_are_absent():
    for document, sentence in REPLACED_SENTENCES:
        assert sentence not in document


def test_arms_render_does_not_repeat_missing_hope_nosleep_claim():
    assert "그 표 (가)에 hope-nosleep의 행이 없다" not in arms_contract.render()


def test_records_render_does_not_repeat_missing_model_records_claim():
    assert "7.9절의 run 폴더에는 이 파일이 없고" not in records_contract.render()


def test_records_render_heading_matches_the_documented_contract():
    text = records_contract.render()
    assert "이 계약이 정한 것(문서에 없다)." not in text
    assert "이 계약이 정한 것." in text.splitlines()

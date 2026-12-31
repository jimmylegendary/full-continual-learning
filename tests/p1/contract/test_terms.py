"""용어표와 혼동 금지 항목의 자료, 그리고 항목마다 표시가 붙은 시험이 있는지의 대조.

낱말, 코드의 이름, 항목, 막는 함수, 근거의 자리, 항목과 시험의 짝은 모두 손으로 적었다. 뜻이 근거의
문장과 맞는지는 사람이 읽어 확인하는 일이고 여기서 보지 않는다.
"""

from __future__ import annotations

import ast
import importlib
import re
import subprocess
import sys
from pathlib import Path

import pytest

from fcl.contracts.ledger import ORIGINS
from fcl.contracts.vocab import CASES, STORE_LAYERS
from fcl.model.contracts.terms import CONFUSIONS, LEFT_OUT, TERMS, render

ROOT = Path(__file__).resolve().parents[3]

# --- 용어 ---------------------------------------------------------------------------

# 낱말과, 「차이」에 꼭 있어야 하는 글자(차이가 없는 낱말은 None).
NAMES = {
    "schema": "D-51",
    "schema store": None,
    "context switch": None,
    "동화": "어느 경우의 일인지 적지 않는다",
    "조절": "LD-17",
    "형성": "LD-15",
    "되묻기": "LD-18",
    "정답 표지": "context 단위",
    "활성 slot": None,
    "올리기": "fcl store load",
    "층 이동": "내용 hash",
    "상주": "GPU",
    "내린 것": None,
    "보관": None,
    "Sleep": "mel-nostore",
    "공고화 표시": "이 계약이 정한 것",
    "경험": "정정",
    "root": "source_root_ids",
    "재전송": None,
    "token 위치": "sequence id",
    "recursion index": "docs/20 4절은 controller에 r=1과 r=2를 적고",
    "optimizer step": "write 행",
    "sleep 시계": "level clock",
    "wall time": None,
    "관측": None,
    "파생": "generated",
    "생성": None,
    "replay": "replay-only",
}
CODES = {
    "동화": "assimilate",
    "조절": "accommodate",
    "형성": "form",
    "상주": "resident",
    "내린 것": "lowered",
    "보관": "archived",
    "관측": "observed",
    "파생": "derived",
    "생성": "generated",
}
# 근거의 자리를 차례까지 묶는 낱말. 「차이」가 드는 절이 근거에 모두 있어야 한다.
TERM_SOURCES = {
    "동화": (
        ("docs/20-melete-core.md", "2절(CORE-5)"),
        ("docs/20-melete-core.md", "3절"),
        ("docs/21-p1-melete-mvp.md", "3.2절"),
        ("docs/21-p1-melete-mvp.md", "3.4절"),
        ("docs/21-p1-melete-mvp.md", "3.5절"),
        ("docs/21-p1-melete-mvp.md", "3.9절"),
    ),
    "recursion index": (
        ("docs/07-state-and-storage.md", "1절"),
        ("docs/07-state-and-storage.md", "3절"),
        ("docs/16-ideal-blueprint.md", "5절의 FL-2"),
        ("docs/16-ideal-blueprint.md", "5절의 FL-3"),
        ("docs/20-melete-core.md", "4절"),
        ("docs/21-p1-melete-mvp.md", "3.2절"),
        ("docs/21-p1-melete-mvp.md", "4.3절"),
    ),
}
# 저장소 기준 경로만. 절대 경로와 `..`은 이 꼴이 아니다.
PATH_FORM = r"docs/\d\d-[a-z0-9-]+\.md|fcl(/[a-z0-9_]+)+\.py"


def check_sources(sources):
    assert sources
    for path, section in sources:
        assert re.fullmatch(PATH_FORM, path), path
        assert section.strip()


def test_the_words_and_their_order():
    assert [term.name for term in TERMS] == list(NAMES)
    assert len(TERMS) == 28


@pytest.mark.parametrize("term", TERMS, ids=lambda term: term.name)
def test_a_word_has_a_meaning_and_sources(term):
    assert term.meaning.strip()
    check_sources(term.sources)


@pytest.mark.parametrize("term", TERMS, ids=lambda term: term.name)
def test_a_difference_between_documents_is_written_down(term):
    expected = NAMES[term.name]
    if expected is None:
        assert term.differs is None
    else:
        assert term.differs and expected in term.differs


@pytest.mark.parametrize("name", TERM_SOURCES)
def test_the_sources_of_a_word_in_their_order(name):
    (term,) = [term for term in TERMS if term.name == name]
    assert term.sources == TERM_SOURCES[name]


def test_the_names_in_the_code():
    assert {term.name: term.code for term in TERMS} == dict.fromkeys(NAMES) | CODES
    assert {"assimilate", "accommodate", "form"} <= set(CASES)
    assert {"resident", "lowered", "archived"} == set(STORE_LAYERS)
    assert {"observed", "derived", "generated"} == set(ORIGINS)


# --- 혼동 금지 항목 --------------------------------------------------------------------

REFUSED_BY = {
    "loop-not-experience": ("clocks.check_transition",),
    "replay-not-experience": ("clocks.check_transition",),
    "loop-not-token": ("clocks.check_transition",),
    "recursion-not-observation": ("clocks.check_transition", "clocks.Clocks"),
    "forward-not-optimizer": ("clocks.check_transition",),
    "optimizer-not-sleep": ("clocks.check_transition",),
    "wall-not-count": ("clocks.Clocks", "clocks.ticks"),
    "wall-across-processes": ("clocks.check_transition", "clocks.elapsed_ms"),
    "token-position-not-cost": ("clocks.ticks", "clocks.Clocks"),
    "layer-not-version": ("placement.check_move",),
    "layer-not-active": ("placement.Placement",),
    "consolidation-not-future": ("placement.check_consolidation",),
    "resend-not-root": ("source.Evidence.receive",),
    "same-id-not-same-root": ("source.Evidence.receive",),
    "generated-not-observed": ("source.Evidence.receive",),
    "internal-not-evidence": ("source.check_evidence", "source.check_used_roots"),
}


# 항목마다의 근거. 평문의 그 항목 자리에 이 줄이 있어야 한다.
ITEM_SOURCES = {
    "loop-not-experience": "docs/07-state-and-storage.md 1절",
    "replay-not-experience": (
        "docs/16-ideal-blueprint.md 2.4절; docs/09-roadmap.md 5절 P1의 「성립하는 보장」 (2)"
    ),
    "loop-not-token": "docs/07-state-and-storage.md 1절; docs/07-state-and-storage.md 3절",
    "recursion-not-observation": "docs/07-state-and-storage.md 1절",
    "forward-not-optimizer": "docs/07-state-and-storage.md 1절",
    "optimizer-not-sleep": "docs/21-p1-melete-mvp.md 3.7절",
    "wall-not-count": "docs/07-state-and-storage.md 1절",
    "wall-across-processes": (
        "docs/22-p0-p1-contract.md 3절의 C3; fcl/contracts/clock.py 모듈 설명"
    ),
    "token-position-not-cost": "docs/07-state-and-storage.md 1절",
    "layer-not-version": "docs/21-p1-melete-mvp.md 3.4절",
    "layer-not-active": "docs/21-p1-melete-mvp.md 3.4절",
    "consolidation-not-future": "docs/21-p1-melete-mvp.md 3.7절",
    "resend-not-root": "docs/07-state-and-storage.md 1절; docs/09-roadmap.md 5절 P1의 P1-T01",
    "same-id-not-same-root": "docs/07-state-and-storage.md 8절",
    "generated-not-observed": (
        "docs/07-state-and-storage.md 2절; docs/18-poc-nonparametric.md 7.1절(V0-24)"
    ),
    "internal-not-evidence": "docs/09-roadmap.md 5절 P1의 P1-T01",
}


def test_the_items_and_what_refuses_them():
    assert [(item.name, item.refused_by) for item in CONFUSIONS] == list(REFUSED_BY.items())
    assert len(CONFUSIONS) == 16


@pytest.mark.parametrize("item", CONFUSIONS, ids=lambda item: item.name)
def test_an_item_has_two_sides_sources_and_real_checks(item):
    assert item.left.strip() and item.right.strip() and item.left != item.right
    check_sources(item.sources)
    for dotted in item.refused_by:
        module, *names = dotted.split(".")
        found = importlib.import_module(f"fcl.model.contracts.{module}")
        for name in names:
            assert hasattr(found, name), dotted
            found = getattr(found, name)
        assert callable(found), dotted


def test_what_is_left_out_is_named_with_its_reason():
    assert [name for name, _ in LEFT_OUT] == [
        "level clock",
        "schema version",
        "parameter/representation version",
    ]
    assert all(reason.strip() for _, reason in LEFT_OUT)


# --- 항목과 시험의 대조 -----------------------------------------------------------------


# 항목마다 그 항목의 섞은 입력을 넣는 시험. 이 시험마다 그 항목의 표시가 붙어 있어야 한다.
PAIRS = {
    "loop-not-experience": ("test_a_loop_is_not_a_new_experience",),
    "replay-not-experience": (
        "test_a_replay_or_a_sleep_is_not_a_new_experience",
        "test_a_replay_inside_a_sleep_is_not_a_third_experience",
    ),
    "loop-not-token": ("test_a_loop_does_not_move_the_token_position",),
    "recursion-not-observation": (
        "test_an_observation_does_not_deepen_the_recursion",
        "test_a_recursion_depth_is_not_an_observation_count",
    ),
    "forward-not-optimizer": ("test_computing_without_an_update_is_not_an_optimizer_step",),
    "optimizer-not-sleep": ("test_an_update_and_a_finished_sleep_are_two_clocks",),
    "wall-not-count": (
        "test_a_number_or_a_loop_count_is_not_a_time",
        "test_ticks_does_not_count_time",
    ),
    "wall-across-processes": (
        "test_time_is_compared_only_inside_one_process",
        "test_a_resume_in_the_same_process_is_refused",
        "test_the_size_of_the_wait_is_not_a_rule",
        "test_a_resume_from_a_huge_value_starts_low",
    ),
    "token-position-not-cost": (
        "test_positions_of_two_sequences_have_no_distance",
        "test_a_bare_token_total_is_not_a_token_position",
    ),
    "layer-not-version": ("test_a_move_keeps_the_version_and_the_content",),
    "layer-not-active": ("test_being_in_the_active_slot_is_not_a_layer",),
    "consolidation-not-future": ("test_a_mark_later_than_now_is_refused",),
    "resend-not-root": (
        "test_a_resent_piece_is_the_same_root",
        "test_only_the_id_and_the_text_make_the_root",
        "test_the_same_text_without_an_id_is_one_root",
        "test_a_resend_gives_back_the_very_same_list",
    ),
    "same-id-not-same-root": ("test_a_changed_text_does_not_pass_as_a_resend",),
    "generated-not-observed": ("test_what_the_model_made_is_not_an_observation",),
    "internal-not-evidence": (
        "test_no_other_cause_adds_a_root",
        "test_a_root_that_was_never_received_is_refused",
        "test_a_replay_inside_a_sleep_is_not_a_third_experience",
    ),
}


def marks(source: str) -> set[tuple[str, str]]:
    """시험 파일의 글에서 `test_` 함수의 이름과 거기 붙은 `@confusion("…")`의 이름의 짝.

    pytest가 모으는 것처럼 파일의 맨 바깥 함수만 본다. 이 폴더의 시험은 class를 쓰지 않는다.
    """
    return {
        (node.name, mark.args[0].value)
        for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
        for mark in node.decorator_list
        if isinstance(mark, ast.Call)
        and isinstance(mark.func, ast.Name)
        and mark.func.id == "confusion"
        and len(mark.args) == 1
        and isinstance(mark.args[0], ast.Constant)
    }


def marked(source: str) -> set[str]:
    """시험 파일의 글에서 표시로 붙은 항목의 이름."""
    return {item for _, item in marks(source)}


def test_every_item_has_a_marked_test_and_every_mark_is_an_item():
    files = sorted(Path(__file__).parent.glob("test_*.py"))
    assert len(files) >= 4
    found = set().union(*(marked(path.read_text(encoding="utf-8")) for path in files))
    assert found == {item.name for item in CONFUSIONS}


@pytest.mark.parametrize("item", PAIRS)
def test_the_tests_of_an_item_carry_its_mark(item):
    files = sorted(Path(__file__).parent.glob("test_*.py"))
    found = set().union(*(marks(path.read_text(encoding="utf-8")) for path in files))
    assert [test for test in PAIRS[item] if (test, item) not in found] == []


def test_every_item_is_paired():
    assert list(PAIRS) == list(REFUSED_BY)
    assert all(PAIRS.values())


def test_the_scan_shows_a_missing_an_unknown_and_a_misplaced_mark():
    items = {"one", "two"}
    right = '@confusion("one")\n@other\ndef test_a(): ...\n\n@confusion("two")\ndef test_b(): ...\n'
    assert marked(right) == items
    assert marked(right.replace('@confusion("two")\n', "")) == {"one"}
    assert marked(right.replace('"two"', '"three"')) == {"one", "three"}
    assert marked(right.replace("def test_b", "def helper")) == {"one"}
    assert marks(right) == {("test_a", "one"), ("test_b", "two")}


# --- 평문 ---------------------------------------------------------------------------


def test_the_plain_text_has_everything_and_no_tags():
    text = render()
    for term in TERMS:
        for part in (term.name, term.code, term.meaning, term.differs):
            assert part is None or part in text
        for path, section in term.sources:
            assert f"{path} {section}" in text
    for item in CONFUSIONS:
        for part in (item.name, item.left, item.right, *item.refused_by):
            assert part in text
    for name, reason in LEFT_OUT:
        assert name in text and reason in text
    head = text[: text.index(TERMS[0].meaning)]
    assert "D-53" in head and "이 계약이 정한 것" in head
    assert not re.search(r"</?[A-Za-z]", text)


def test_the_plain_text_says_how_many_there_are():
    heads = re.findall(r"^(?:용어|혼동 금지 항목|다루지 않은 것) \d.*$", render(), re.MULTILINE)
    assert heads == [
        "용어 28개",
        "혼동 금지 항목 16개",
        "다루지 않은 것 3개(docs/07-state-and-storage.md 1절의 표에 있는 행)",
    ]


def test_the_head_names_the_assumption_and_what_this_contract_decided():
    head = render().split("\n1. schema\n")[0].splitlines()
    (assumption,) = [line for line in head if "D-53" in line]
    assert "대기" in assumption
    (start,) = [n for n, line in enumerate(head) if line.startswith("이 계약이 정한 것")]
    assert head[start + 1 : head.index("", start)] == [
        "- 원인마다 움직이는 시계의 표",
        "- sleep 시계는 그 state의 계보에서 끝난 Sleep의 횟수다",
        "- 공고화 표시를 그 Sleep의 번호로 적는다",
        "- 요청 도중 갱신한 뒤의 다시 읽기를 새 sequence로 시작한다",
        "- token 위치에 sequence id를 함께 적는다",
        "- 층 이동에서 version과 내용 hash가 그대로다",
        "- optimizer 시계 하나로 모든 update를 센다",
    ]


@pytest.mark.parametrize("name", ITEM_SOURCES)
def test_the_sources_of_an_item_stand_under_its_name(name):
    names = list(REFUSED_BY)
    assert list(ITEM_SOURCES) == names
    number = names.index(name) + 1
    after = f"\n{number + 1}. {names[number]}\n" if number < 16 else "\n다루지 않은 것 "
    items = render().split("\n혼동 금지 항목 ")[1]
    start = items.index(f"\n{number}. {name}\n")
    block = items[start : items.index(after, start)].splitlines()
    assert f"   근거: {ITEM_SOURCES[name]}" in block


def test_the_command_prints_the_same_text_without_torch():
    program = (
        "import runpy, sys; "
        "runpy.run_module('fcl.model.contracts.terms', run_name='__main__'); "
        "print(int('torch' in sys.modules))"
    )
    done = [
        subprocess.run([sys.executable, *args], cwd=ROOT, capture_output=True, check=True).stdout
        for args in (["-m", "fcl.model.contracts.terms"], ["-c", program])
    ]
    assert done[0].decode("utf-8") == render()
    assert done[1].decode("utf-8") == render() + "0\n"

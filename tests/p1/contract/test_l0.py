"""기능 보존 시험(MP-L0-1 ~ MP-L0-9)의 목록(docs/21-p1-melete-mvp.md 2.2절, 8.3절 표 (나)).

대상, 자리, 읽기의 글은 손으로 적었다. 목록의 꼴만 본다: 아홉 시험은 여기서 돌지 않는다. 하는 일,
재는 것, 통과의 글이 문서의 글과 같은지는 여기서 문서를 읽어 보지 않는다.
"""

from __future__ import annotations

import dataclasses
import re
import subprocess
import sys
from pathlib import Path

import pytest

from fcl.contracts import ledger, scoring
from fcl.contracts.errors import BAD_REQUEST
from fcl.model.contracts.arms import DEFINITIONS
from fcl.model.contracts.l0 import L0_TESTS, L0Test, Place, render
from fcl.model.contracts.records import RECORD_FIELDS
from tests.p1.contract.test_clocks import refused

ROOT = Path(__file__).resolve().parents[3]

HOPE, MEL = "hope", "mel-full"
# 이름, P1a의 대상, P1b에서 더하는 arm, P1a의 통과 조건인가
TARGETS = [
    ("MP-L0-1", (HOPE, MEL), "나머지 학습 군 arm", True),
    ("MP-L0-2", (MEL,), "없음", True),
    ("MP-L0-3", (MEL,), "없음", True),
    ("MP-L0-4", (MEL,), "없음", True),
    ("MP-L0-5", (MEL,), "나머지 mel- arm", True),
    ("MP-L0-6", (), "mel-full", False),
    ("MP-L0-7", (MEL,), "mel-nostore", True),
    ("MP-L0-8", (HOPE, MEL), "없음", True),
    ("MP-L0-9", (), "모든 arm", False),
]
NAMES = [row[0] for row in TARGETS]
# 하는 일, 재는 것, 통과의 글에 있어야 하는 글자
WORDS = {
    "MP-L0-1": ("빠른 가지(B = 0)", "greedy token 일치", "허용오차(§7.6)"),
    "MP-L0-2": ("왕복", "층별 적재 지연", "지연은 기록만"),
    "MP-L0-3": ("source 철회 전후", "chain 검증", "(`parent_versions`, `source_root_ids`)"),
    "MP-L0-4": ("자식 항목", "optimizer moment", "byte 단위로 같다"),
    "MP-L0-5": ("두 번 판정한다", "대기 context", "oracle 접근 0"),
    "MP-L0-6": ("구성 확인", "wall time", "증명의 근거로 세지 않는다"),
    "MP-L0-7": ("형성이나 답 불가", "세 요소의 존재", "100%"),
    "MP-L0-8": ("공고화 표시", "계보 필드", "출력이 같다"),
    "MP-L0-9": ("재현 수준 태그", "태그 누락 수", "위반 run은 INVALID"),
}
BENCH, CALLS, PREDICTIONS = "metrics.jsonl", "outputs/calls.jsonl", "outputs/predictions.jsonl"
MODEL, EVENTS, RESULT = "model_records.jsonl", "events.jsonl", "result.json"
REASKS = "outputs/reasks.jsonl"
PLACES = {
    "MP-L0-1": {CALLS: "ll_sum token_ids top_logprobs", PREDICTIONS: "raw_text"},
    "MP-L0-2": {BENCH: "store.source store.target store.wall_ms", MODEL: "store.content_sha256",
                PREDICTIONS: "raw_text", REASKS: "ask_index answer", CALLS: "token_ids ll_sum"},
    "MP-L0-3": {BENCH: "state.index_items state.store_bytes",
                MODEL: "piece.writes feed-end.writes store.item_id store.version store.source "
                       "store.target store.content_sha256"},
    "MP-L0-4": {MODEL: "store.content_sha256"},
    "MP-L0-5": {MODEL: "piece.judged", EVENTS: "oracle-blocked"},
    "MP-L0-6": {BENCH: "call.tflop_est call.wall_ms", MODEL: "piece.judged"},
    "MP-L0-7": {MODEL: "piece.judged piece.replies question.candidates question.reply",
                PREDICTIONS: "raw_text ask_back_struct", CALLS: "text"},
    "MP-L0-8": {MODEL: "sleep.sleep_index sleep.items", EVENTS: "save restore",
                PREDICTIONS: "raw_text", REASKS: "ask_index answer", CALLS: "token_ids ll_sum"},
    "MP-L0-9": {BENCH: "call.tokens_in_logical", MODEL: "arm.manifest", RESULT: "invalid_reasons"},
}  # fmt: skip
# 「자리 없음」의 글마다 있어야 하는 글자
NO_PLACE = {
    "MP-L0-1": [("어휘 전체의 log-prob", "상위 다섯", "고른 token")],
    "MP-L0-3": [
        ("철회 표시",),
        ("한 실행 안", "계보", "ledger.tsv", "prev_row_sha256", "verify_ledger"),
        ("철회 뒤", "후보"),
        ("감쇠", "전역 상태"),
        ("Sleep 직후", "state version"),
    ],
    "MP-L0-4": [("항목마다", "key", "통계", "optimizer moment", "hash")],
    "MP-L0-5": [("입력의 출처", "oracle-blocked", "거부")],
    "MP-L0-6": [("문단별 시간", "관측에서는 조각이 문단")],
    "MP-L0-7": [("후보별 추정", "호출", "연결")],
    "MP-L0-8": [("Sleep 전 state의 version",)],
    "MP-L0-9": [("base", "ctx-full", "재현 수준 태그", "미정")],
}
READING = (
    "대상은 응답을 내야 하는 입력이다: 새 버퍼를 연 조각과 되묻기로 정해진 질문. 세 요소의 100%는 그 "
    "가운데 가까운 후보가 있고 추정한 글을 값의 칸에 쓸 수 있는 입력에서 센다. 이 둘은 낸 응답이 "
    "아니라 그 앞의 기록(후보, 추정한 글)으로 정한다. 그런 입력이 하나도 없으면 NOT RUN이다. 후보가 "
    "없는 입력(store가 비었을 때)과 추정을 쓰지 못한 입력은 수를 따로 낸다. 되묻기의 꼴과 보류의 "
    "정규식은 응답을 내야 하는 모든 입력에서 본다."
)
every_test = pytest.mark.parametrize("test", L0_TESTS, ids=lambda test: test.name)

# --- 목록 ---------------------------------------------------------------------------


def test_the_nine_tests_and_their_arms():
    found = [(t.name, t.p1a_arms, t.later_arms, t.p1a_condition) for t in L0_TESTS]
    assert found == TARGETS


def test_the_seven_conditions_of_the_first_part():
    numbers = [int(test.name.removeprefix("MP-L0-")) for test in L0_TESTS if test.p1a_condition]
    assert numbers == [1, 2, 3, 4, 5, 7, 8]


def test_the_arms_are_defined_and_only_the_learned_ones():
    arms = {arm for test in L0_TESTS for arm in test.p1a_arms}
    assert arms <= {arm.name for arm in DEFINITIONS}
    assert not arms & {"base", "ctx-full"}


@every_test
def test_the_three_texts_are_in_their_columns(test):
    for text, words in zip((test.does, test.measures, test.passes), WORDS[test.name], strict=True):
        assert words in text
        assert text == text.strip() and "|" not in text


def test_the_reading_is_only_at_the_seventh():
    assert {test.name: test.note for test in L0_TESTS} == dict.fromkeys(NAMES, "") | {
        "MP-L0-7": READING
    }


# --- 상태 ---------------------------------------------------------------------------


def test_none_of_them_has_run():
    assert [test.status for test in L0_TESTS] == ["NOT RUN"] * 9
    assert "NOT RUN" in scoring.RESULT_STATUSES


def test_the_status_is_not_run_when_it_is_not_given():
    test = L0Test(
        name="x", does="d", measures="m", passes="p", p1a_arms=(), later_arms="없음",
        p1a_condition=False, places=(), no_place=(), note="",
    )  # fmt: skip
    assert test.status == "NOT RUN"
    assert dataclasses.replace(test, status="NOT RUN") == test


@pytest.mark.parametrize("status", ["PASS", "FAIL", "SEALED", None])
def test_a_result_cannot_be_written_here(status):
    with refused(BAD_REQUEST, "status", "NOT RUN"):
        dataclasses.replace(L0_TESTS[0], status=status)


# --- 자리 ---------------------------------------------------------------------------


@every_test
def test_the_places_of_a_test(test):
    found = {}
    for place in test.places:
        name = place.field if place.kind is None else f"{place.kind}.{place.field}"
        found.setdefault(place.file, []).append(name)
    assert found == {file: names.split() for file, names in PLACES[test.name].items()}


def test_the_places_are_real_columns():
    columns = {BENCH: ledger.ROW_COLUMNS, MODEL: RECORD_FIELDS}
    fields = {field.name for field in dataclasses.fields(scoring.Prediction)}
    for place in (place for test in L0_TESTS for place in test.places):
        if place.file in columns:
            assert place.field in columns[place.file][place.kind]
        elif place.file == PREDICTIONS:
            assert place.field in fields


@pytest.mark.parametrize(
    "place",
    [
        (BENCH, "store", "wall_ms"),
        (MODEL, "store", "item_id"),
        (PREDICTIONS, None, "raw_text"),
        (REASKS, None, "answer"),
        (CALLS, None, "top_logprobs"),
        (EVENTS, None, "save"),
        (RESULT, None, "invalid_reasons"),
    ],
    ids=lambda place: place[0],
)
def test_a_right_place(place):
    assert dataclasses.astuple(Place(*place)) == place


@pytest.mark.parametrize(
    "place",
    [
        (BENCH, "store", "item_id"),  # 모델 쪽 기록에만 있는 칸
        (BENCH, "piece", "root_id"),  # 모델 쪽 기록의 종류
        (BENCH, None, "wall_ms"),
        (MODEL, "store", "wall_ms"),  # 시험대의 장부에만 있는 칸
        (MODEL, "call", "tflop_est"),
        (MODEL, None, "seq"),
        (PREDICTIONS, None, "text"),  # 호출의 칸
        (PREDICTIONS, "store", "raw_text"),
        (CALLS, "generate", "text"),
        (EVENTS, None, ""),
        (RESULT, None, None),
        ("DONE", None, "status"),
        ("calls.jsonl", None, "text"),
        (None, None, "text"),
    ],
    ids=str,
)
def test_a_place_that_is_not_there(place):
    with refused(BAD_REQUEST, "place"):
        Place(*place)


def test_what_has_no_place():
    found = {test.name: test.no_place for test in L0_TESTS if test.no_place}
    assert list(found) == list(NO_PLACE)
    for name, texts in found.items():
        for text, words in zip(texts, NO_PLACE[name], strict=True):
            for word in words:
                assert word in text


# --- 평문 ---------------------------------------------------------------------------


def test_the_plain_text_has_every_test():
    head, *blocks = re.split(r"\n\n(?=\d\. MP-L0-)", render())
    assert [block.splitlines()[0] for block in blocks] == [
        f"{number}. {name}" for number, name in enumerate(NAMES, 1)
    ]
    for block, test, (_, arms, later, condition) in zip(blocks, L0_TESTS, TARGETS, strict=True):
        lines = block.splitlines()
        for line in (
            f"   하는 일: {test.does}",
            f"   재는 것: {test.measures}",
            f"   통과: {test.passes}",
            f"   P1a의 대상: {', '.join(arms) or '없음'}",
            f"   P1b에서 더하는 arm: {later}",
            f"   P1a의 통과 조건인가: {'예' if condition else '아니다'}",
            "   상태: NOT RUN",
        ):
            assert line in lines
        for file, names in PLACES[test.name].items():
            assert f"   - {file}: {', '.join(names.split())}" in lines
        for text in test.no_place:
            assert f"   - {text}" in lines
        assert ("   자리 없음: -" in lines) == (test.name not in NO_PLACE)
        notes = [line for line in lines if line.startswith("   이 계약의 읽기: ")]
        assert notes == ([f"   이 계약의 읽기: {READING}"] if test.name == "MP-L0-7" else [])
    assert "아홉 모두 아직 돌지 않았다(NOT RUN)" in head
    for words in ("D-51", "D-57", "D-77", "이 계약이 정한 것", "문서의 차이", "한계"):
        assert words in head


def test_the_plain_text_has_no_table_and_no_tag():
    text = render()
    assert text.endswith("\n") and not text.endswith("\n\n")
    assert "|" not in text and not re.search(r"</?[A-Za-z]", text)


def test_the_command_prints_the_same_text_without_heavy_libraries():
    heavy = "print([n for n in ('torch', 'transformers', 'numpy') if n in sys.modules])"
    program = (
        "import runpy, sys; "
        f"runpy.run_module('fcl.model.contracts.l0', run_name='__main__'); {heavy}"
    )
    done = [
        subprocess.run([sys.executable, *args], cwd=ROOT, capture_output=True, check=True).stdout
        for args in (
            ["-m", "fcl.model.contracts.l0"],
            ["-c", program],
            ["-c", f"import sys, fcl.model.contracts.l0; {heavy}"],
        )
    ]
    assert done[0].decode("utf-8") == render()
    assert done[1].decode("utf-8") == render() + "[]\n"
    assert done[2] == b"[]\n"

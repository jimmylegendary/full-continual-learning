"""장부의 대응표와 모델 쪽 기록의 한 줄의 꼴(docs/22-p0-p1-contract.md 3절 C3, docs/21 3.5절, 7.9절).

대응표와 칸의 이름은 손으로 적었다. 줄끼리의 규칙과 시험대의 장부와의 대조는 여기서 보지 않는다.
"""

from __future__ import annotations

import copy
import json
import math
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

import pytest

from fcl.contracts import ledger
from fcl.contracts.errors import ARM_NOT_AVAILABLE, BAD_REQUEST
from fcl.model.contracts import ask_reply, records
from fcl.model.contracts.arms import arm_manifest
from fcl.model.contracts.records import (
    LEDGER_MAP,
    RECORD_FIELDS,
    RECORD_TYPES,
    RECORDS_FILE,
    encode_record,
    parse_records,
    render,
)
from tests.p1.contract.test_arms import settings
from tests.p1.contract.test_clocks import refused
from tests.p1.contract.test_judging import accepted

ROOT = Path(__file__).resolve().parents[3]

YES, NO, OTHER = "있음", "없음", "뜻이 다름"
TABLE = [
    (1, "쓰기 step의 수", YES, "write.steps", "piece.writes rebuild.writes"),
    (2, "쓰기가 간 항목과 되돌림", NO, "", "piece.writes rebuild.writes"),
    (3, "store의 층 이동", YES, "store.source store.target store.moved_bytes",
     "store.source store.target"),
    (4, "옮긴 항목의 id, version, 내용 hash", NO, "",
     "store.item_id store.version store.content_sha256"),
    (5, "활성 slot에 올리기와 적재 지연", OTHER, "store.wall_ms", "piece.loads"),
    (6, "store 층별 bytes", YES, "state.store_bytes", ""),
    (7, "조각마다의 계산", YES, "call.tflop_est", "piece.tflop rebuild.tflop"),
    (8, "판정의 경우", NO, "", "piece.judged"),
    (9, "판정과 질문의 신호값과 후보", NO, "",
     "piece.judged question.candidates question.confidence"),
    (10, "loop 수", NO, "", "question.loops"),
    (11, "Sleep의 계산과 쓰기", YES,
     "segment.segment call.call_kind call.tflop_est write.call_kind write.steps",
     "sleep.steps sleep.tflop"),
    (12, "Sleep의 번호, replay한 root, 공고화한 항목", NO, "",
     "sleep.sleep_index sleep.replay_root_ids sleep.items"),
    (13, "조각에 대한 되묻기의 글", NO, "", "piece.replies"),
    (14, "arm의 설정 값", NO, "", "arm.manifest"),
    (15, "경험 시계", OTHER, "state.input_index", "piece.clocks"),
    (16, "token 위치", OTHER, "call.tokens_in_logical", "piece.clocks"),
    (17, "recursion 단계", NO, "", "piece.clocks"),
    (18, "optimizer step의 누계", YES, "write.steps", "arm.clocks piece.clocks"),
    (19, "sleep 시계", OTHER, "segment.segment", "sleep.clocks"),
    (20, "벽시계", OTHER, "segment.wall_ms segment.clock_id", "piece.clocks"),
    (21, "받은 근거의 root", YES, "state.root_id state.piece_id", "piece.root_id piece.piece_id"),
    (22, "store 항목의 근거 root", NO, "", "piece.writes rebuild.writes"),
]  # fmt: skip
NOTES = {
    5: ["층 이동의 시간", "load_ms"],
    8: ["call.ext의 case", "trace"],
    10: ["loop_count"],
    11: ["같은 Sleep 구간", "clock_id", "segment_seq", "tflop_est", "steps"],
    13: ["예측 파일"],
    14: ["arm_manifest_sha256"],
    15: ["구간마다 1부터", "서로 다른 root의 수"],
    16: ["비용"],
    18: ["시작값", "쓰기 step의 합을 더한다"],
    19: ["끝난 Sleep의 수"],
    20: ["경과 시간", "기록 시점"],
    21: ["철회와 교체", "events.jsonl", "응답"],
}

COMMON = ["record_type", "seq", "clocks"]
FIELDS = {
    "arm": ["manifest", "root_ids"],
    "piece": ["piece_id", "root_id", "judged", "writes", "loads", "replies", "tflop"],
    "feed-end": ["writes", "loads", "tflop"],
    "rebuild": ["root_id", "replacement_root_id", "writes", "tflop"],
    "store": ["item_id", "version", "content_sha256", "source", "target"],
    "question": ["item_id", "candidates", "confidence", "loads", "loops", "reply"],
    "sleep": ["sleep_index", "steps", "replay_root_ids", "items", "tflop"],
}
KINDS = ["arm", "piece", "feed-end", "rebuild", "store", "question", "sleep"]
every_kind = pytest.mark.parametrize("kind", KINDS)

R1, R2, R3 = "1" * 64, "2" * 64, "3" * 64
ESTIMATE = "not stated; if you mean Vell, then froze\nnot stated; do you mean Vell?"


def clocks(**changes):
    return {
        "experience": 2,
        "token": {"sequence_id": "s1", "index": 40},
        "recursion": 0,
        "optimizer": 2,
        "sleep": 0,
        "wall": {"clock_id": "clock-1", "monotonic_ns": 1000},
    } | changes


def judged(**changes):
    return {
        "piece_id": "o04",
        "root_id": R2,
        "part": 1,
        "case": "accommodate",
        "fit": 0.75,
        "gain": 0.5,
        "surprise": 1.5,
        "candidates": [{"item_id": "sch-1", "fit": 0.75}, {"item_id": "sch-2", "fit": 0.25}],
        "margin": 0.5,
        "loaded_item_id": "sch-1",
        "buffer_id": None,
        "opened_buffer": False,
        "thresholds_version": "t1",
        "tflop": 4.5,
    } | changes


def write(**changes):
    return {
        "item_id": "sch-1", "version": 2, "steps": 2, "kept": True, "source_root_ids": [R1, R2],
    } | changes  # fmt: skip


def line(kind, **changes):
    """그 종류의 맞는 줄. 부를 때마다 새 객체다."""
    load = {"item_id": "sch-1", "version": 1, "load_ms": 0.5}
    rest = {
        "arm": {"manifest": arm_manifest("mel-full", settings("mel-full")), "root_ids": [R3]},
        "piece": {
            "piece_id": "o04", "root_id": R2, "judged": [judged()], "writes": [write()],
            "loads": [load], "replies": ["not stated", ESTIMATE], "tflop": 4.5,
        },
        "feed-end": {"writes": [write(steps=5, kept=False)], "loads": [load], "tflop": 5.0},
        "rebuild": {
            "root_id": R1, "replacement_root_id": R3,
            "writes": [write(item_id=None, version=None, source_root_ids=[R3, R2])], "tflop": 5.0,
        },
        "store": {
            "item_id": "sch-1", "version": 1, "content_sha256": "a" * 64, "source": "lowered",
            "target": "resident",
        },
        "question": {
            "item_id": "F1-q6",
            "candidates": [{"item_id": "sch-1", "fit": 0.5}, {"item_id": "sch-2", "fit": -0.5}],
            "confidence": -0.25, "loads": [load], "loops": 0,
            "reply": "not stated; do you mean Vell?",
        },
        "sleep": {
            "sleep_index": 1, "steps": 11, "replay_root_ids": [R1, R1, R2],
            "items": [{"item_id": "sch-1", "version": 2}], "tflop": 7.0,
        },
    }[kind]  # fmt: skip
    record = {"record_type": kind, "seq": 1, "clocks": clocks(), **rest}
    return copy.deepcopy(record | changes)


def put(record, path, value):
    """`path`(key와 번호)의 자리를 `value`로 바꾼다."""
    *way, last = path
    for step in way:
        record = record[step]
    record[last] = value


def raw(record):
    """검사 없이 만든 한 줄. NaN과 무한대는 Python의 표기대로 나온다."""
    return json.dumps(record, ensure_ascii=False).encode("utf-8") + b"\n"


def refused_by_both(record, *words):
    """쓰기와 읽기가 모두 거부한다."""
    with refused(BAD_REQUEST, *words):
        encode_record(record)
    with refused(BAD_REQUEST, "line 1"):
        parse_records(raw(record))


# --- 대응표 --------------------------------------------------------------------------


def test_the_ledger_map():
    assert [
        (row.number, row.what, row.state, " ".join(row.bench), " ".join(row.model))
        for row in LEDGER_MAP
    ] == TABLE
    assert all(type(row.bench) is tuple and type(row.model) is tuple for row in LEDGER_MAP)


def test_the_states_of_the_ledger_map():
    states = [row.state for row in LEDGER_MAP]
    assert [states.count(state) for state in (YES, NO, OTHER)] == [7, 10, 5]
    for state, numbers in {
        YES: [1, 3, 6, 7, 11, 18, 21],
        NO: [2, 4, 8, 9, 10, 12, 13, 14, 17, 22],
        OTHER: [5, 15, 16, 19, 20],
    }.items():
        assert [row.number for row in LEDGER_MAP if row.state == state] == numbers
    for row in LEDGER_MAP:
        if row.state == NO:
            assert row.bench == () and row.model
        else:
            assert row.bench


def test_every_place_of_the_ledger_map_is_a_real_column():
    for row in LEDGER_MAP:
        for places, columns in ((row.bench, ledger.ROW_COLUMNS), (row.model, RECORD_FIELDS)):
            for place in places:
                kind, column = place.split(".")
                assert column in columns[kind], (row.number, place)


def test_the_notes_say_why():
    notes = {row.number: row.note for row in LEDGER_MAP}
    for number, words in NOTES.items():
        for word in words:
            assert word in notes[number]
    # 까닭에 든 ext의 칸은 시험대에 자리가 있다
    assert {"load_ms", "case", "loop_count"} <= set(ledger.EXT_FIELDS)


# --- 한 줄의 꼴 -----------------------------------------------------------------------


def test_the_names():
    assert RECORDS_FILE == "model_records.jsonl"
    assert RECORD_TYPES == ("arm", "piece", "feed-end", "rebuild", "store", "question", "sleep")
    assert RECORD_FIELDS == {kind: tuple(COMMON + FIELDS[kind]) for kind in KINDS}


@every_kind
def test_a_right_line_goes_round(kind):
    record = line(kind)
    assert list(record) == COMMON + FIELDS[kind]
    data = accepted(encode_record, record)
    assert data.endswith(b"\n") and data.count(b"\n") == 1
    assert accepted(parse_records, data) == [record]
    assert record == line(kind)  # 받은 dict를 고치지 않는다


def test_the_bytes_of_a_line():
    assert accepted(encode_record, line("store", seq=3)).decode("utf-8") == (
        '{"clocks":{"experience":2,"optimizer":2,"recursion":0,"sleep":0,'
        '"token":{"index":40,"sequence_id":"s1"},'
        '"wall":{"clock_id":"clock-1","monotonic_ns":1000}},'
        '"content_sha256":"' + "a" * 64 + '","item_id":"sch-1","record_type":"store","seq":3,'
        '"source":"lowered","target":"resident","version":1}\n'
    )


def test_a_file_of_seven_lines():
    lines = [line(kind, seq=number) for number, kind in enumerate(KINDS, 1)]
    data = b"".join(accepted(encode_record, record) for record in lines)
    assert accepted(parse_records, data) == lines
    assert accepted(parse_records, b"") == []


@pytest.mark.parametrize(
    ("kind", "column"), [(kind, column) for kind in KINDS for column in COMMON + FIELDS[kind]]
)
def test_a_missing_column(kind, column):
    record = line(kind)
    del record[column]
    refused_by_both(record, "record_type" if column == "record_type" else f"'{column}'")


@every_kind
def test_an_unknown_column(kind):
    refused_by_both(line(kind, extra=1), kind, "'extra'")


PARTS = {
    "piece-writes": ("piece", ["writes", 0]),
    "feed-end-writes": ("feed-end", ["writes", 0]),
    "rebuild-writes": ("rebuild", ["writes", 0]),
    "piece-loads": ("piece", ["loads", 0]),
    "feed-end-loads": ("feed-end", ["loads", 0]),
    "question-loads": ("question", ["loads", 0]),
    "sleep-items": ("sleep", ["items", 0]),
    "question-candidates": ("question", ["candidates", 0]),
    "judged-candidates": ("piece", ["judged", 0, "candidates", 0]),
}


@pytest.mark.parametrize("part", list(PARTS))
def test_every_part_is_closed(part):
    kind, path = PARTS[part]

    def found(record):
        for step in path:
            record = record[step]
        return record

    for column in list(found(line(kind))):
        record = line(kind)
        del found(record)[column]
        refused_by_both(record, kind, f"'{column}'")
    record = line(kind)
    found(record)["extra"] = 1
    refused_by_both(record, kind, "'extra'")


@pytest.mark.parametrize("kind", ["call", "", None, 1, ["arm"]])
def test_an_unknown_record_type(kind):
    refused_by_both(line("arm", record_type=kind), "record_type")


@pytest.mark.parametrize("record", [None, [], "arm", 1])
def test_a_line_that_is_not_an_object(record):
    refused_by_both(record, "record_type")


def test_broken_bytes():
    good = encode_record(line("store"))
    with refused(BAD_REQUEST, RECORDS_FILE, "newline"):
        parse_records(good[:-1])
    with refused(BAD_REQUEST, "newline"):
        parse_records(good + good[:-1])
    with refused(BAD_REQUEST, "newline"):
        parse_records(good + b"{")
    for broken in (b"{\n", b"not json\n", b"\xff\n", good[:-2] + b"\n"):
        with refused(BAD_REQUEST, "line 2", "JSON"):
            parse_records(good + broken)
    for blank in (b"\n", b"\n" + good, good + b"\n", good + b"\n" + good, good + b" \n"):
        with refused(BAD_REQUEST, "JSON"):
            parse_records(blank)
    with refused(BAD_REQUEST, "bytes"):
        parse_records(good.decode("utf-8"))


def test_a_line_with_the_same_key_twice_is_refused():
    good = encode_record(line("store"))
    duplicate = good.replace(b'"seq":1', b'"seq":1,"seq":1')
    assert duplicate != good
    with refused(BAD_REQUEST, "line 2", "JSON"):
        parse_records(good + duplicate)


# --- 값의 꼴 -------------------------------------------------------------------------

NOT_FINITE = [math.nan, math.inf, -math.inf]
NOT_COUNTS = [-1, 1.0, True, "1", None]
WRONG = [
    *(("piece", ["seq"], v) for v in (0, *NOT_COUNTS)),
    *(("piece", ["writes", 0, "steps"], v) for v in (0, *NOT_COUNTS)),
    *(("feed-end", ["writes", 0, "steps"], v) for v in (0, True)),
    *(("rebuild", ["writes", 0, "steps"], v) for v in (0, True)),
    *(("piece", ["writes", 0, "version"], v) for v in (0, *NOT_COUNTS)),
    *(("piece", ["loads", 0, "version"], v) for v in (0, *NOT_COUNTS)),
    *(("store", ["version"], v) for v in (0, *NOT_COUNTS)),
    *(("sleep", ["items", 0, "version"], v) for v in (0, *NOT_COUNTS)),
    *(("question", ["loops"], v) for v in NOT_COUNTS),
    *(("sleep", ["steps"], v) for v in NOT_COUNTS),
    *(("sleep", ["sleep_index"], v) for v in (0, *NOT_COUNTS)),
    *(
        (kind, path, v)
        for kind, path in (
            ("piece", ["loads", 0, "load_ms"]),
            ("feed-end", ["loads", 0, "load_ms"]),
            ("question", ["loads", 0, "load_ms"]),
            ("piece", ["tflop"]),
            ("feed-end", ["tflop"]),
            ("rebuild", ["tflop"]),
            ("sleep", ["tflop"]),
        )
        for v in (-1, -0.5, *NOT_FINITE, True, "1", 10**400)
    ),
    ("piece", ["loads", 0, "load_ms"], None),
    *(
        ("question", path, v)
        for path in (["confidence"], ["candidates", 0, "fit"])
        for v in (*NOT_FINITE, True, "1", 10**400, -(10**400))
    ),
    ("question", ["candidates", 0, "fit"], None),
    *(("store", [column], v) for column in ("source", "target") for v in ("disk", "", None)),
    *(("piece", ["writes", 0, "kept"], v) for v in (1, None, "true")),
    ("piece", ["writes", 0, "item_id"], None),
    ("feed-end", ["writes", 0, "item_id"], None),
    *(
        (kind, path, v)
        for kind, path in (
            ("piece", ["piece_id"]),
            ("piece", ["writes", 0, "item_id"]),
            ("piece", ["loads", 0, "item_id"]),
            ("store", ["item_id"]),
            ("question", ["item_id"]),
            ("question", ["candidates", 0, "item_id"]),
            ("sleep", ["items", 0, "item_id"]),
        )
        for v in ("", "a b", 1)
    ),
    *(
        (kind, path, None)
        for kind, path in (
            ("piece", ["loads", 0, "item_id"]),
            ("store", ["item_id"]),
            ("question", ["item_id"]),
            ("sleep", ["items", 0, "item_id"]),
        )
    ),
    *(
        (kind, path, v)
        for kind, path in (
            ("arm", ["root_ids", 0]),
            ("piece", ["root_id"]),
            ("rebuild", ["root_id"]),
            ("piece", ["writes", 0, "source_root_ids", 0]),
            ("store", ["content_sha256"]),
            ("sleep", ["replay_root_ids", 0]),
        )
        for v in ("f" * 63, "F" * 64, None)
    ),
    *(("rebuild", ["replacement_root_id"], v) for v in ("f" * 63, "F" * 64, 1)),
    *(
        (kind, [column], None)
        for kind, column in (
            ("arm", "root_ids"),
            ("piece", "judged"),
            ("piece", "writes"),
            ("piece", "loads"),
            ("piece", "replies"),
            ("question", "candidates"),
            ("sleep", "replay_root_ids"),
            ("sleep", "items"),
        )
    ),
]


@pytest.mark.parametrize(
    ("kind", "path", "value"),
    WRONG,
    ids=[f"{kind}-{'.'.join(map(str, path))}-{str(v)[:8]}" for kind, path, v in WRONG],
)
def test_a_wrong_value(kind, path, value):
    record = line(kind)
    put(record, path, value)
    refused_by_both(record, kind, next(p for p in path if isinstance(p, str)))


def test_a_float_that_cannot_be_written_as_json_is_refused_with_its_field():
    refused_by_both(line("sleep", tflop=1e23), "sleep record", "tflop")


def test_a_fraction_is_refused_with_its_field():
    with refused(BAD_REQUEST, "question record", "confidence"):
        encode_record(line("question", confidence=Fraction(-1, 4)))


def test_a_store_line_goes_to_another_layer():
    for layer in ("resident", "lowered", "archived"):
        refused_by_both(line("store", source=layer, target=layer), "source and target")
    accepted(encode_record, line("store", source="archived", target="lowered"))


def test_the_item_and_the_version_of_a_write_are_null_together():
    for kind in ("piece", "feed-end", "rebuild"):
        for changes in ({"item_id": None}, {"version": None}):
            record = line(kind, writes=[write(), write(**changes)])
            refused_by_both(record, kind, "writes[1]", "null together")
        record = line(kind, writes=[write(item_id=None, version=None)])
        assert parse_records(accepted(encode_record, record)) == [record]


def test_the_values_that_may_be_missing_or_zero():
    for record in (
        line("arm", root_ids=[]),
        line("piece", piece_id=None, judged=[], writes=[], loads=[], replies=[], tflop=None),
        line("piece", tflop=0),
        line("feed-end", writes=[], loads=[], tflop=None),
        line("feed-end", writes=[write(source_root_ids=[])]),
        line("rebuild", replacement_root_id=None, writes=[], tflop=0),
        line("rebuild", tflop=None),
        line("question", candidates=[], confidence=None, loads=[], loops=3, reply=None),
        line("sleep", steps=0, replay_root_ids=[], items=[], tflop=None),
    ):
        assert parse_records(accepted(encode_record, record)) == [record]


def test_a_candidate_of_a_question_comes_once():
    same = [{"item_id": "sch-1", "fit": 0.5}, {"item_id": "sch-1", "fit": 0.25}]
    refused_by_both(line("question", candidates=same), "candidates", "twice")


def test_question_candidate_fits_use_the_cosine_tolerance():
    for fit in (1.000001, -1.000001):
        record = line("question", candidates=[{"item_id": "sch-1", "fit": fit}])
        assert parse_records(accepted(encode_record, record)) == [record]
    for fit in (2, 1.01, -1.01):
        refused_by_both(
            line("question", candidates=[{"item_id": "sch-1", "fit": fit}]),
            "question record", "candidates",
        )


def test_a_refused_value_is_not_in_the_error():
    for record in (
        line("piece", replies=["the lamp Secretname froze"]),
        line("question", reply="the lamp Secretname froze"),
        line("question", item_id="Secretname froze"),
        line("piece", root_id="Secretname"),
    ):
        for call in (lambda r: encode_record(r), lambda r: parse_records(raw(r))):
            with refused(BAD_REQUEST) as caught:
                call(record)
            assert "Secretname" not in str(caught.value)


# --- 맡긴 검사 ------------------------------------------------------------------------


def test_the_manifest_is_checked_by_the_arms():
    record = line("arm")
    del record["manifest"]["k_w"]
    refused_by_both(record, "arm record", "missing k_w")
    refused_by_both(line("arm", manifest={}), "arm record")
    record = line("arm")
    record["manifest"]["store"] = False
    refused_by_both(record, "store")
    hope = line("arm", manifest=arm_manifest("hope", settings("hope")))
    assert parse_records(accepted(encode_record, hope)) == [hope]


def test_the_manifest_of_an_arm_that_is_not_defined_yet():
    record = line("arm")
    record["manifest"]["name"] = "mel-noask"
    with refused(ARM_NOT_AVAILABLE, "mel-noask"):
        encode_record(record)
    with refused(ARM_NOT_AVAILABLE, "mel-noask"):
        parse_records(raw(record))


@pytest.mark.parametrize("column", ["case", "margin", "thresholds_version", "tflop"])
def test_the_judgement_is_checked_by_its_own_type(column):
    second = judged(part=2)
    del second[column]
    refused_by_both(line("piece", judged=[judged(), second]), "judged[1]", f"'{column}'")


def test_the_rules_of_a_judgement_hold_in_a_line():
    for wrong in (
        judged(margin=0.25),
        judged(case="none"),
        judged(context_case="form"),
        judged(fit=math.nan),
        judged(opened_buffer=True),
    ):
        refused_by_both(line("piece", judged=[wrong]), "judged[0]")


@every_kind
def test_the_clocks_are_checked_by_their_own_type(kind):
    for column in clocks():
        record = line(kind)
        del record["clocks"][column]
        refused_by_both(record, kind, "clocks", f"'{column}'")
    refused_by_both(line(kind, clocks=clocks(optimizer=-1)), "clocks")
    refused_by_both(line(kind, clocks=clocks(step=1)), "clocks", "'step'")


@pytest.mark.parametrize(
    "text",
    [
        "Vell froze",
        "",
        "not stated\n",
        "not stated; if you mean Vell, then froze",
        "not stated; if you mean Vell, then froze\nnot stated; do you mean Pelun?",
        1,
        None,
    ],
)
def test_the_text_of_a_reply_is_checked(text):
    refused_by_both(line("piece", replies=["not stated", text]), "replies[1]")
    if text is not None:
        refused_by_both(line("question", reply=text), "question record: reply")


def test_the_three_forms_of_a_reply():
    texts = ["not stated", "not stated; do you mean Vell?", ESTIMATE]
    assert [ask_reply.parse_reply(text).kind for text in texts] == ["clean", "askback", "estimate"]
    accepted(encode_record, line("piece", replies=texts))
    for text in texts:
        accepted(encode_record, line("question", reply=text))


def test_what_is_left_to_the_check_between_lines():
    """번호의 이어짐, 시계의 셈, arm 줄의 자리, 판정과 줄의 root는 여기서 거부하지 않는다."""
    lines = [
        line("sleep", seq=9, sleep_index=4),
        line("arm", seq=2),
        line("piece", root_id=R1, replies=[]),
    ]
    data = b"".join(accepted(encode_record, record) for record in lines)
    assert accepted(parse_records, data) == lines


# --- 평문 ---------------------------------------------------------------------------


def block(text, head):
    """`head`로 시작하는 줄부터 다음 빈 줄까지."""
    return text[text.index(f"\n{head}") + 1 :].split("\n\n")[0].splitlines()


def test_the_plain_text_has_the_ledger_map():
    text = render()
    assert "대응표 22줄" in text and "있음 7, 없음 10, 뜻이 다름 5" in text
    for number, what, state, bench, model in TABLE:
        assert block(text, f"{number}. {what}\n")[1:4] == [
            f"   상태: {state}",
            f"   시험대의 자리: {bench.replace(' ', ', ') or '-'}",
            f"   모델 쪽의 자리: {model.replace(' ', ', ') or '-'}",
        ]


def test_the_plain_text_has_the_record_types_and_the_limits():
    text = render()
    for column in COMMON:
        assert f"\n- {column}: " in text
    for number, kind in enumerate(KINDS, 1):
        rows = block(text, f"{number}. {kind}: ")[1:]
        assert [row.split(":")[0].strip() for row in rows] == FIELDS[kind]
    for words in (
        "이 계약이 정한 것", "문서의 차이", "한계", RECORDS_FILE, "D-51", "D-53", "D-57",
        "아직 쓰지도 읽지도 않는다", "시험대의 대조는 이 파일을 보지 않는다", "_NOT_HERE_YET",
        "기록의 종류 7개", "기록의 종류 일곱", "되돌아감", "합계는 언제나 시험대의 장부에서 낸다",
    ):  # fmt: skip
        assert words in text
    assert "source의 철회와 교체, 앞의 저장본으로 되돌아감을 적는 종류가 아직 없다" not in text
    assert text.endswith("\n") and not text.endswith("\n\n")
    assert "|" not in text and "<" not in text
    for row in records.LEDGER_MAP:
        assert row.note in text


def test_the_command_prints_the_same_text_without_heavy_libraries():
    heavy = "print([n for n in ('torch', 'transformers', 'numpy') if n in sys.modules])"
    program = (
        "import runpy, sys; "
        f"runpy.run_module('fcl.model.contracts.records', run_name='__main__'); {heavy}"
    )
    done = [
        subprocess.run([sys.executable, *args], cwd=ROOT, capture_output=True, check=True).stdout
        for args in (
            ["-m", "fcl.model.contracts.records"],
            ["-c", program],
            ["-c", f"import sys, fcl.model.contracts.records; {heavy}"],
        )
    ]
    assert done[0].decode("utf-8") == render()
    assert done[1].decode("utf-8") == render() + "[]\n"
    assert done[2] == b"[]\n"

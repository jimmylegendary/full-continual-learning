"""판정 표지의 두 단위와 판정의 채점, 판정 기록(docs/21-p1-melete-mvp.md 3.5절, 5.4절).

표지의 글자, 행렬, 분수는 모두 손으로 적었다. 채점이 맞는다는 것은 산수가 맞는다는 뜻이고
판정이 잘된다는 뜻이 아니다. 시험대의 작은 세계 둘(ex-f1, ex-f2)의 관측 표지를 쓴다.
"""

from __future__ import annotations

import dataclasses
import itertools
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

import pytest

from fcl.contracts import canon, files
from fcl.contracts.errors import BAD_REQUEST, ContractError
from fcl.model.contracts import judging
from fcl.model.contracts.judging import (
    JUDGED_CASES,
    Candidate,
    ContextCase,
    ContextLabel,
    Judged,
    JudgeTrace,
    SchemaCase,
    SchemaLabel,
    context_labels,
    schema_labels,
    score_judged,
)
from tests.contract import mini_worlds
from tests.p1.contract.test_clocks import refused

ROOT = Path(__file__).resolve().parents[3]

CASE_OF = {"F": "form", "A": "accommodate", "S": "assimilate", "N": "none"}
ZERO = ((0, 0, 0), (0, 0, 0), (0, 0, 0))

# 관측 조각마다의 글자(위의 `CASE_OF`)와 context
CONTEXT_CASES = {"ex-f1": "FAAAAAAFAAASAAN", "ex-f2": "FAAAFAAASSN"}
SCHEMA_CASES = {"ex-f1": "FFFAAAAFFFASAAN", "ex-f2": "FFFAAASASSN"}
CONTEXTS = {
    "ex-f1": "c1 c1 c1 c1 c1 c1 c1 c2 c2 c2 c2 c1 c1 c1 c2".split(),
    "ex-f2": "c1 c1 c1 c1 c2 c2 c2 c1 c1 c1 c2".split(),
}
SCHEMAS = {
    "ex-f1": "sg1 sg1 sg1 sg1 sg1 sg1 sg1 sg2 sg2 sg2 sg2 sg1 sg1 sg1 sg2".split(),
    "ex-f2": ["F2-inherit"] * 11,
}
IDS = {
    "ex-f1": "o01 o02 o03 o04 o05 o06 o07 o08 o09 o10 o11 o12 o13 o14 o15".split(),
    "ex-f2": "p01 p02 p03 p04 p05 p06 p07 p08 p09 p10 p11".split(),
}
every_world = pytest.mark.parametrize("world", ["ex-f1", "ex-f2"])


def accepted(call, *args, **named):
    """맞는 입력의 결과. 거부되면 단언의 실패다."""
    try:
        return call(*args, **named)
    except ContractError as error:
        raise AssertionError(f"a right input was refused: {error}") from error


def names(letters):
    return [CASE_OF[letter] for letter in letters]


def label_list(ids, contexts, letters):
    return [
        ContextLabel(piece_id, context, ContextCase(case))
        for piece_id, context, case in zip(ids, contexts, names(letters), strict=True)
    ]


def answers(ids, letters):
    return [Judged(piece_id, case) for piece_id, case in zip(ids, names(letters), strict=True)]


def world_labels(world):
    return label_list(IDS[world], CONTEXTS[world], CONTEXT_CASES[world])


@pytest.fixture(scope="module")
def pieces_files(tmp_path_factory):
    found = {}
    for world, write in (("ex-f1", mini_worlds.write_ex_f1), ("ex-f2", mini_worlds.write_ex_f2)):
        folder = tmp_path_factory.mktemp("world")
        write(folder)
        found[world] = folder / files.PIECES_FILE
    return found


@pytest.fixture(scope="module")
def records(pieces_files):
    """세계마다의 (관측의 줄, 문서의 줄)."""
    found = {}
    for world, path in pieces_files.items():
        rows = files.read_piece_labels(path)
        found[world] = tuple(
            [row for row in rows if row["rendering"] == kind] for kind in ("obs", "doc")
        )
        assert all(found[world])
    return found


# --- 표지의 타입 ------------------------------------------------------------------------


def test_a_label_takes_only_the_case_of_its_own_unit():
    for wrong in (SchemaCase("form"), "form", None):
        with refused(BAD_REQUEST, "ContextLabel.case"):
            ContextLabel("o01", "c1", wrong)
    for wrong in (ContextCase("form"), "form", None):
        with refused(BAD_REQUEST, "SchemaLabel.case"):
            SchemaLabel("o01", "sg1", wrong)
    assert accepted(ContextLabel, "o01", "c1", ContextCase("form")).case.case == "form"
    assert accepted(SchemaLabel, "o01", "sg1", SchemaCase("form")).case.case == "form"


def test_the_two_units_are_never_equal():
    assert (ContextCase("form") == SchemaCase("form")) is False
    assert ContextCase("form") == ContextCase("form")


@pytest.mark.parametrize("kind", [ContextCase, SchemaCase])
def test_a_case_is_one_of_the_four_names(kind):
    for wrong in ("FORM", "", None, True, "form ", ["form"]):
        with refused(BAD_REQUEST, kind.__name__):
            kind(wrong)
    for name in ("form", "accommodate", "assimilate", "none"):
        assert accepted(kind, name).case == name


@pytest.mark.parametrize("wrong", ["", "o 1", "o1\n", None, 1])
def test_a_label_needs_ids(wrong):
    for make, place in (
        (lambda: ContextLabel(wrong, "c1", ContextCase("form")), "piece_id"),
        (lambda: ContextLabel("o01", wrong, ContextCase("form")), "context"),
        (lambda: SchemaLabel(wrong, "sg1", SchemaCase("form")), "piece_id"),
        (lambda: SchemaLabel("o01", wrong, SchemaCase("form")), "schema"),
        (lambda: Judged(wrong, "form"), "piece_id"),
    ):
        with refused(BAD_REQUEST, place):
            make()


@every_world
def test_the_labels_of_the_small_worlds(records, world):
    found = accepted(context_labels, records[world][0])
    assert type(found) is tuple
    assert [label.piece_id for label in found] == IDS[world]
    assert [label.context for label in found] == CONTEXTS[world]
    assert [label.case.case for label in found] == names(CONTEXT_CASES[world])

    found = accepted(schema_labels, records[world][0])
    assert type(found) is tuple
    assert [label.piece_id for label in found] == IDS[world]
    assert [label.schema for label in found] == SCHEMAS[world]
    assert [label.case.case for label in found] == names(SCHEMA_CASES[world])


@every_world
@pytest.mark.parametrize("read", [context_labels, schema_labels])
def test_a_document_label_is_refused(records, world, read):
    observed, documents = records[world]
    for rows in (documents, [*observed, documents[0]], [documents[0], *observed]):
        with refused(BAD_REQUEST, "rendering"):
            read(rows)


def test_each_reader_uses_only_its_own_columns(records):
    rows = records["ex-f1"][0]
    for read, own, other in (
        (context_labels, ("context", "context_case"), ("schema", "schema_case")),
        (schema_labels, ("schema", "schema_case"), ("context", "context_case")),
    ):
        without_other = [{k: v for k, v in row.items() if k not in other} for row in rows]
        assert accepted(read, without_other) == read(rows)
        for name in ("piece_id", *own):
            with refused(BAD_REQUEST, name):
                read([{k: v for k, v in rows[0].items() if k != name}])


@pytest.mark.parametrize("read", [context_labels, schema_labels])
def test_the_readers_take_a_list_of_objects(records, read):
    for wrong in (records["ex-f1"][0][0], None, "obs", ["obs"], [None], [{}]):
        with refused(BAD_REQUEST, "piece labels"):
            read(wrong)
    assert accepted(read, []) == ()


# --- 바꿔 넣은 표지 -----------------------------------------------------------------------


@every_world
def test_schema_labels_are_refused_by_type(records, world):
    judged = answers(IDS[world], CONTEXT_CASES[world].replace("N", "S"))
    right = world_labels(world)
    accepted(score_judged, judged, right, m=3)
    others = schema_labels(records[world][0])
    with refused(BAD_REQUEST, "labels[0]", "ContextLabel"):
        score_judged(judged, others, m=3)
    # 하나만 섞여도 거부한다. 맨 앞과 맨 뒤와 가운데
    for place in (0, 5, len(right) - 1):
        mixed = [*right[:place], others[place], *right[place + 1 :]]
        with refused(BAD_REQUEST, f"labels[{place}]", "ContextLabel"):
            score_judged(judged, mixed, m=3)


@pytest.mark.parametrize("m", [1, 3])
@every_world
def test_schema_values_in_the_context_column_are_refused_by_structure(records, world, m):
    swapped = context_labels(
        [
            {**row, "context_case": row["schema_case"], "schema_case": row["context_case"]}
            for row in records[world][0]
        ]
    )
    assert [label.case.case for label in swapped] == names(SCHEMA_CASES[world])
    # ex-f1의 o02, ex-f2의 p02: 그 context의 둘째인데 form이다
    with refused(BAD_REQUEST, "labels[1]", "first piece"):
        score_judged(answers(IDS[world], "S" * len(swapped)), swapped, m=m)


def test_the_first_piece_of_a_context_is_form():
    right = world_labels("ex-f1")
    judged = answers(IDS["ex-f1"], "S" * 15)
    with refused(BAD_REQUEST, "labels[0]", "first piece"):
        score_judged(judged[1:], right[1:], m=3)  # o01이 없다
    with refused(BAD_REQUEST, "labels[7]", "first piece"):
        score_judged(judged[:7] + judged[8:], right[:7] + right[8:], m=3)  # o08이 없다
    with refused(BAD_REQUEST, "labels[0]", "first piece"):
        score_judged(judged[-1:], right[-1:], m=3)  # 무관 조각 하나
    accepted(score_judged, judged[:9], right[:9], m=3)


# --- 무정보 응답의 손 셈 --------------------------------------------------------------------


def separate_forms(forms, accommodates, assimilates):
    """context마다 첫 조각이 form인 표지. 나머지는 모두 첫 context의 뒤에 온다."""
    letters = "F" * forms + "A" * accommodates + "S" * assimilates
    ids = [f"x{i}" for i in range(len(letters))]
    contexts = [f"c{i}" for i in range(forms)] + ["c0"] * (accommodates + assimilates)
    return ids, label_list(ids, contexts, letters)


@pytest.mark.parametrize(
    ("letter", "macro"),
    [("F", Fraction(2, 21)), ("A", Fraction(2, 9)), ("S", Fraction(1, 6))],
)
def test_always_the_same_answer(letter, macro):
    ids, labels = separate_forms(2, 6, 4)
    score = accepted(score_judged, answers(ids, letter * 12), labels, m=1)
    assert score.macro_f1 == macro
    assert type(score.macro_f1) is Fraction
    assert score.macro_f1 <= Fraction(1, 3)


def test_answers_spread_evenly_over_uneven_labels():
    ids, labels = separate_forms(3, 6, 3)
    score = accepted(score_judged, answers(ids, "FAS" + "FFAASS" + "FAS"), labels, m=1)
    assert score.matrix == ((1, 1, 1), (2, 2, 2), (1, 1, 1))
    assert score.f1 == (Fraction(2, 7), Fraction(2, 5), Fraction(2, 7))
    assert score.macro_f1 == Fraction(34, 105)
    assert score.accuracy == Fraction(1, 3)


def test_answers_spread_evenly_over_even_labels():
    ids, labels = separate_forms(3, 3, 3)
    score = accepted(score_judged, answers(ids, "FAS" * 3), labels, m=1)
    assert score.matrix == ((1, 1, 1), (1, 1, 1), (1, 1, 1))
    assert score.macro_f1 == Fraction(1, 3)


def test_the_mean_over_every_possible_answer():
    ids, labels = separate_forms(1, 1, 1)
    scores = [
        accepted(score_judged, answers(ids, letters), labels, m=1)
        for letters in itertools.product("FAS", repeat=3)
    ]
    assert len(scores) == 27
    assert sum(score.macro_f1 for score in scores) / 27 == Fraction(43, 162)
    assert sum(score.accuracy for score in scores) / 27 == Fraction(1, 3)
    assert {type(score.accuracy) for score in scores} == {Fraction}


@pytest.mark.parametrize(
    ("letter", "macro", "matrix"),
    [
        ("F", Fraction(1, 9), ((2, 0, 0), (7, 0, 0), (1, 0, 0))),
        ("A", Fraction(14, 51), ((0, 2, 0), (0, 7, 0), (0, 1, 0))),
        ("S", Fraction(2, 33), ((0, 0, 2), (0, 0, 7), (0, 0, 1))),
    ],
)
def test_always_the_same_answer_in_ex_f1(records, letter, macro, matrix):
    labels = context_labels(records["ex-f1"][0])
    score = accepted(score_judged, answers(IDS["ex-f1"], letter * 15), labels, m=3)
    assert (score.macro_f1, score.matrix) == (macro, matrix)


@pytest.mark.parametrize("letter", "FAS")
def test_always_the_same_answer_in_ex_f2(records, letter):
    labels = context_labels(records["ex-f2"][0])
    score = accepted(score_judged, answers(IDS["ex-f2"], letter * 11), labels, m=3)
    assert score.macro_f1 == Fraction(1, 6)
    assert [sum(row) for row in score.matrix] == [2, 2, 2]


# --- 따로 떼는 조각 -----------------------------------------------------------------------


def total(matrix):
    return sum(map(sum, matrix))


# 버퍼가 차기 전의 조각(o02, o03, o09, o10)에 form이라고 답하는 learner
WITH_BUFFER = "FFFAAAAFFFASAAS"


@pytest.mark.parametrize(("m", "sizes"), [(3, (10, 4, 1)), (2, (12, 2, 1)), (1, (14, 0, 1))])
def test_the_sizes_of_the_three_parts(m, sizes):
    judged = answers(IDS["ex-f1"], WITH_BUFFER)
    score = accepted(score_judged, judged, world_labels("ex-f1"), m=m)
    assert (total(score.matrix), total(score.after_form), sum(score.neutral)) == sizes
    assert score.m == m


def test_a_learner_with_a_buffer():
    judged = answers(IDS["ex-f1"], WITH_BUFFER)
    score = accepted(score_judged, judged, world_labels("ex-f1"), m=3)
    assert score.matrix == ((2, 0, 0), (0, 7, 0), (0, 0, 1))
    assert score.macro_f1 == 1
    assert score.after_form == ((0, 0, 0), (4, 0, 0), (0, 0, 0))
    assert score.neutral == (0, 0, 1)
    # 떼어 내지 않으면
    assert score_judged(judged, world_labels("ex-f1"), m=1).macro_f1 == Fraction(41, 54)


def test_a_neutral_piece_in_the_middle_counts_as_a_place():
    ids = ["x1", "x2", "x3", "x4", "x5"]
    labels = label_list(ids, ["c1", "c2", "c1", "c2", "c1"], "FFNAS")
    score = accepted(score_judged, answers(ids, "FFSAS"), labels, m=2)
    assert score.matrix == ((2, 0, 0), (0, 0, 0), (0, 0, 1))  # x1, x2, x5
    assert score.after_form == ((0, 0, 0), (0, 1, 0), (0, 0, 0))  # x4
    assert score.neutral == (0, 0, 1)  # x3
    assert score.f1 == (1, None, 1)
    assert score.macro_f1 is None
    assert score.accuracy == 1


@pytest.mark.parametrize(
    ("letter", "neutral"), [("F", (1, 0, 0)), ("A", (0, 1, 0)), ("S", (0, 0, 1))]
)
def test_what_a_neutral_piece_was_judged(letter, neutral):
    labels = label_list(["x1", "x2"], ["c1", "c1"], "FN")
    score = accepted(score_judged, answers(["x1", "x2"], "F" + letter), labels, m=3)
    assert score.neutral == neutral
    assert (score.matrix, score.after_form) == (((1, 0, 0), (0, 0, 0), (0, 0, 0)), ZERO)


# --- 채점의 입력 -------------------------------------------------------------------------


def test_the_judged_pieces_are_the_labelled_pieces():
    labels = label_list(["x1", "x2", "x3"], ["c1", "c1", "c1"], "FAS")
    right = answers(["x1", "x2", "x3"], "FAS")
    accepted(score_judged, right, labels, m=1)
    for wrong in (
        right[:2],
        [*right, Judged("x4", "form")],
        [right[0], right[2], right[1]],
        [right[0], right[1], right[1]],
        [],
    ):
        with refused(BAD_REQUEST, "piece_id"):
            score_judged(wrong, labels, m=1)


def test_a_piece_is_scored_once():
    labels = label_list(["x1", "x2", "x2"], ["c1", "c1", "c1"], "FAA")
    with refused(BAD_REQUEST, "piece_id", "twice"):
        score_judged(answers(["x1", "x2", "x2"], "FAA"), labels, m=1)


def test_none_is_not_a_judgement():
    for wrong in ("none", "FORM", "", None, True):
        with refused(BAD_REQUEST, "Judged.case"):
            Judged("o01", wrong)
    assert JUDGED_CASES == ("form", "accommodate", "assimilate")


def test_the_judged_have_their_type():
    labels = label_list(["x1"], ["c1"], "F")
    for wrong in ([ContextLabel("x1", "c1", ContextCase("form"))], ["form"], [("x1", "form")]):
        with refused(BAD_REQUEST, "judged[0]"):
            score_judged(wrong, labels, m=1)
    for wrong in (None, "form", iter([Judged("x1", "form")])):
        with refused(BAD_REQUEST, "judged"):
            score_judged(wrong, labels, m=1)
        with refused(BAD_REQUEST, "labels"):
            score_judged([Judged("x1", "form")], wrong, m=1)


@pytest.mark.parametrize("m", [0, -1, True, 3.0, None, "3"])
def test_m_is_an_int_of_1_or_more(m):
    with refused(BAD_REQUEST, "m is"):
        score_judged([], [], m=m)


def test_nothing_to_score():
    score = accepted(score_judged, [], [], m=3)
    assert (score.macro_f1, score.accuracy, score.f1) == (None, None, (None, None, None))
    assert (score.matrix, score.after_form, score.neutral) == (ZERO, ZERO, (0, 0, 0))


def test_a_case_that_is_nowhere_has_no_f1():
    labels = label_list(["x1", "x2"], ["c1", "c1"], "FA")
    score = accepted(score_judged, answers(["x1", "x2"], "FA"), labels, m=1)
    assert score.f1 == (1, 1, None)
    assert score.macro_f1 is None
    assert score.accuracy == 1


def test_a_case_that_was_only_judged_has_the_f1_0():
    labels = label_list(["x1", "x2"], ["c1", "c1"], "FA")
    score = accepted(score_judged, answers(["x1", "x2"], "FS"), labels, m=1)
    assert score.f1 == (1, 0, 0)
    assert score.macro_f1 == Fraction(1, 3)


def test_score_world_uses_context_labels_for_the_whole_world_and_a_prefix(pieces_files):
    path = pieces_files["ex-f1"]
    judged = answers(IDS["ex-f1"], WITH_BUFFER)
    whole = judging.score_world(judged, path, m=3)
    assert whole.matrix == ((2, 0, 0), (0, 7, 0), (0, 0, 1))
    assert whole.after_form == ((0, 0, 0), (4, 0, 0), (0, 0, 0))
    assert whole.neutral == (0, 0, 1) and whole.macro_f1 == 1

    prefix = judging.score_world(judged[:10], path, m=3, last_piece_id="o10")
    assert prefix.matrix == ((2, 0, 0), (0, 4, 0), (0, 0, 0))
    assert prefix.after_form == whole.after_form and prefix.neutral == (0, 0, 0)


def test_score_world_requires_the_exact_observation_ids(pieces_files, records):
    path = pieces_files["ex-f1"]
    judged = answers(IDS["ex-f1"], WITH_BUFFER)
    for wrong, cutoff in (
        (judged[:-1], None),
        ([judged[0], *judged[2:]], None),
        ([judged[0], judged[2], judged[1], *judged[3:]], None),
        ([judged[0], judged[1], judged[1], *judged[3:]], None),
        ([*judged[:-1], Judged("O15", "assimilate")], None),
        (judged[:11], "o10"),
        (judged[:9], "o10"),
    ):
        with refused(BAD_REQUEST, "piece_id"):
            judging.score_world(wrong, path, m=3, last_piece_id=cutoff)
    document_id = records["ex-f1"][1][0]["piece_id"]
    for cutoff in ("O10", document_id):
        with refused(BAD_REQUEST, "last_piece_id"):
            judging.score_world([], path, m=3, last_piece_id=cutoff)


def test_score_world_preserves_file_order_when_documents_are_interleaved(tmp_path, records):
    observed, documents = records["ex-f1"]
    path = tmp_path / files.PIECES_FILE
    files.write_piece_labels(path, [observed[0], observed[2], documents[0], observed[1]])
    judged = answers(["o01", "o03", "o02"], "FAA")
    score = judging.score_world(judged, path, m=1)
    assert score.matrix == ((1, 0, 0), (0, 2, 0), (0, 0, 0))
    with refused(BAD_REQUEST, "piece_id"):
        judging.score_world(answers(["o01", "o02", "o03"], "FAA"), path, m=1)


def test_score_world_requires_piece_label_file_format(tmp_path):
    path = tmp_path / files.PIECES_FILE
    path.parent.mkdir()
    path.write_bytes(b'{"piece_id":"o01","rendering":"obs"}\n')
    with refused(BAD_REQUEST, "pieces.jsonl"):
        judging.score_world([], path, m=1)


# --- 판정 기록 ----------------------------------------------------------------------------

KEYS = [
    "piece_id", "root_id", "part", "case", "fit", "gain", "surprise", "candidates", "margin",
    "loaded_item_id", "buffer_id", "opened_buffer", "thresholds_version", "tflop",
]  # fmt: skip


def item(item_id, fit):
    return {"item_id": item_id, "fit": fit}


# 빈 store
FORM = {
    "piece_id": "o01", "root_id": "a" * 64, "part": 1, "case": "form",
    "fit": None, "gain": None, "surprise": None, "candidates": [], "margin": None,
    "loaded_item_id": None, "buffer_id": "b1", "opened_buffer": True,
    "thresholds_version": "dev-1", "tflop": 1.0,
}  # fmt: skip
ACCOMMODATE = {
    "piece_id": "o04", "root_id": "b" * 64, "part": 1, "case": "accommodate",
    "fit": 0.75, "gain": 0.5, "surprise": 2.5,
    "candidates": [item("i1", 0.75), item("i2", 0.5)], "margin": 0.25,
    "loaded_item_id": "i2", "buffer_id": None, "opened_buffer": False,
    "thresholds_version": "dev-1", "tflop": 4.5,
}  # fmt: skip
# 세계의 조각이 아닌 글의 둘째 문단
ASSIMILATE = {
    "piece_id": None, "root_id": "c" * 64, "part": 2, "case": "assimilate",
    "fit": 1, "gain": -0.5, "surprise": 0, "candidates": [item("i1", 1)], "margin": None,
    "loaded_item_id": None, "buffer_id": None, "opened_buffer": False,
    "thresholds_version": "dev-1", "tflop": None,
}  # fmt: skip


@pytest.mark.parametrize(
    "record", [FORM, ACCOMMODATE, ASSIMILATE], ids=["form", "accommodate", "assimilate"]
)
def test_a_trace_goes_to_a_record_and_back(record):
    trace = accepted(JudgeTrace.from_record, record)
    assert trace.to_record() == record
    assert list(trace.to_record()) == KEYS
    assert type(trace.to_record()["candidates"]) is list
    assert JudgeTrace.from_record(trace.to_record()) == trace
    # 파일의 글로도
    assert JudgeTrace.from_record(canon.parse_json(canon.json_bytes(trace.to_record()))) == trace


def test_a_trace_made_from_its_values():
    trace = accepted(
        JudgeTrace,
        **{**ACCOMMODATE, "candidates": (Candidate("i1", 0.75), Candidate("i2", 0.5))},
    )
    assert trace == JudgeTrace.from_record(ACCOMMODATE)
    with pytest.raises(dataclasses.FrozenInstanceError):
        trace.case = "form"
    for wrong in ([Candidate("i1", 0.75)], (item("i1", 0.75),), None):
        with refused(BAD_REQUEST, "candidates"):
            JudgeTrace(**{**ACCOMMODATE, "candidates": wrong})


def test_the_judgement_of_a_trace():
    assert JudgeTrace.from_record(ACCOMMODATE).judged == Judged("o04", "accommodate")
    with refused(BAD_REQUEST, "piece_id"):
        _ = JudgeTrace.from_record(ASSIMILATE).judged  # 세계의 조각이 아니면 표지가 없다


def test_only_part_one_of_a_trace_can_be_scored():
    record = {**ACCOMMODATE, "part": 2}
    trace = JudgeTrace.from_record(record)
    assert trace.to_record() == record
    with refused(BAD_REQUEST, "part"):
        _ = trace.judged


@pytest.mark.parametrize("key", KEYS)
def test_a_missing_key_is_refused(key):
    for record in (FORM, ACCOMMODATE, ASSIMILATE):
        with refused(BAD_REQUEST, key):
            JudgeTrace.from_record({k: v for k, v in record.items() if k != key})


@pytest.mark.parametrize("key", ["context_case", "schema_case", "note"])
def test_an_unknown_key_is_refused(key):
    for record in (FORM, ACCOMMODATE, ASSIMILATE):
        with refused(BAD_REQUEST, key):
            JudgeTrace.from_record({**record, key: "form"})
    with refused(BAD_REQUEST, "candidates"):
        wrong = {**item("i1", 1), key: "form"}
        JudgeTrace.from_record({**ASSIMILATE, "candidates": [wrong]})


NAN, INF = float("nan"), float("inf")


@pytest.mark.parametrize(
    ("record", "changes", "word"),
    [
        # 후보가 없으면 form이고 fit이 없다
        (FORM, {"case": "accommodate", "buffer_id": None, "opened_buffer": False}, "case"),
        (FORM, {"case": "assimilate", "buffer_id": None, "opened_buffer": False}, "case"),
        (FORM, {"fit": 0.5}, "fit"),
        (FORM, {"loaded_item_id": "i1"}, "loaded_item_id"),
        # 후보가 있으면 fit은 첫 후보의 것이다
        (ACCOMMODATE, {"fit": 0.5}, "fit"),
        (ACCOMMODATE, {"fit": None}, "fit"),
        (ACCOMMODATE, {"candidates": [item("i1", 0.75), item("i1", 0.5)]}, "candidates"),
        # margin
        (ACCOMMODATE, {"margin": 0.26}, "margin"),
        (ACCOMMODATE, {"margin": -0.25}, "margin"),
        (ACCOMMODATE, {"margin": None}, "margin"),
        (ASSIMILATE, {"margin": 1}, "margin"),
        (FORM, {"margin": 0}, "margin"),
        # 대기 버퍼
        (FORM, {"buffer_id": None}, "buffer_id"),
        (FORM, {"buffer_id": None, "opened_buffer": False}, "buffer_id"),
        (ASSIMILATE, {"buffer_id": "b1"}, "buffer_id"),
        (ACCOMMODATE, {"buffer_id": "b1"}, "buffer_id"),
        (ASSIMILATE, {"opened_buffer": True}, "opened_buffer"),
        (ACCOMMODATE, {"opened_buffer": True}, "opened_buffer"),
        # 값의 꼴
        (ACCOMMODATE, {"case": "none"}, "case"),
        (ACCOMMODATE, {"case": None}, "case"),
        (ACCOMMODATE, {"part": 0}, "part"),
        (ACCOMMODATE, {"part": True}, "part"),
        (ACCOMMODATE, {"part": 1.0}, "part"),
        (ACCOMMODATE, {"piece_id": "o 4"}, "piece_id"),
        (ACCOMMODATE, {"root_id": None}, "root_id"),
        (ACCOMMODATE, {"root_id": "B" * 64}, "root_id"),
        (ACCOMMODATE, {"loaded_item_id": ""}, "loaded_item_id"),
        (FORM, {"buffer_id": ""}, "buffer_id"),
        (FORM, {"opened_buffer": 1}, "opened_buffer"),
        (FORM, {"opened_buffer": None}, "opened_buffer"),
        (FORM, {"thresholds_version": ""}, "thresholds_version"),
        (FORM, {"thresholds_version": None}, "thresholds_version"),
        (FORM, {"tflop": -1.0}, "tflop"),
        (FORM, {"candidates": None}, "candidates"),
        (ASSIMILATE, {"candidates": [{"item_id": "i1"}]}, "candidates"),
        (ASSIMILATE, {"candidates": [item("i 1", 1)]}, "item_id"),
    ],
)
def test_a_trace_that_breaks_one_rule_is_refused(record, changes, word):
    accepted(JudgeTrace.from_record, record)
    with refused(BAD_REQUEST, word):
        JudgeTrace.from_record({**record, **changes})


@pytest.mark.parametrize("wrong", [NAN, INF, -INF, True, False, "0.75", 10**400, Fraction(3, 4)])
@pytest.mark.parametrize("name", ["fit", "gain", "surprise", "margin", "tflop"])
def test_a_number_is_a_finite_int_or_float(name, wrong):
    with refused(BAD_REQUEST, name, "finite number"):
        JudgeTrace.from_record({**ACCOMMODATE, name: wrong})


@pytest.mark.parametrize("wrong", [NAN, INF, True, None, "1"])
def test_the_fit_of_a_candidate_is_a_finite_number(wrong):
    with refused(BAD_REQUEST, "Candidate.fit"):
        JudgeTrace.from_record({**ASSIMILATE, "fit": wrong, "candidates": [item("i1", wrong)]})


@pytest.mark.parametrize("name", ["gain", "surprise", "tflop"])
def test_a_trace_number_must_be_writable_as_json(name):
    with refused(BAD_REQUEST, name):
        JudgeTrace.from_record({**ACCOMMODATE, name: 1e23})
    trace = JudgeTrace.from_record({**ACCOMMODATE, name: 10**23})
    assert trace.to_record()[name] == 10**23


@pytest.mark.parametrize("sign", [-1, 1])
def test_every_candidate_fit_is_bounded_by_the_cosine_tolerance(sign):
    edge = sign * (1.0 + 1e-6)
    assert Candidate("i2", edge).fit == edge
    outside = sign * (1.0 + 2e-6)
    with refused(BAD_REQUEST, "Candidate.fit"):
        Candidate("i2", outside)
    record = {
        **ACCOMMODATE,
        "candidates": [item("i1", 0.75), item("i2", outside)],
        "margin": 0.75 - outside,
    }
    with refused(BAD_REQUEST, "Candidate.fit"):
        JudgeTrace.from_record(record)


def test_the_margin_is_the_plain_float_difference():
    record = {**ACCOMMODATE, "fit": 0.9, "candidates": [item("i1", 0.9), item("i2", 0.7)]}
    accepted(JudgeTrace.from_record, {**record, "margin": 0.20000000000000007})
    with refused(BAD_REQUEST, "margin"):
        JudgeTrace.from_record({**record, "margin": 0.2})


def test_the_fits_need_not_go_down():
    """부모를 대신한 자식은 부모의 자리에 든다."""
    candidates = [item("i1", 0.5), item("i2", 0.75), item("i3", 0.25)]
    record = {**ACCOMMODATE, "fit": 0.5, "candidates": candidates, "margin": -0.25}
    assert accepted(JudgeTrace.from_record, record).to_record() == record


def test_a_form_may_have_candidates_and_an_open_buffer():
    record = {**ACCOMMODATE, "case": "form", "buffer_id": "b1"}
    for opened in (True, False):
        accepted(JudgeTrace.from_record, {**record, "opened_buffer": opened})


def test_a_refused_value_is_not_in_the_error():
    secret = "Zephyr quartz"
    for name in ("piece_id", "root_id", "case", "gain", "loaded_item_id", "opened_buffer"):
        with refused(BAD_REQUEST, name) as caught:
            JudgeTrace.from_record({**ACCOMMODATE, name: secret})
        assert secret not in str(caught.value)


def test_a_record_is_an_object():
    for wrong in (None, [], "form", list(FORM.items())):
        with refused(BAD_REQUEST, "judge trace"):
            JudgeTrace.from_record(wrong)


def test_importing_the_module_loads_no_model_library():
    program = (
        "import sys, fcl.model.contracts.judging; "
        "print([name for name in ('torch', 'transformers', 'numpy') if name in sys.modules])"
    )
    done = subprocess.run(
        [sys.executable, "-c", program], cwd=ROOT, capture_output=True, text=True, check=True
    )
    assert done.stdout == "[]\n"

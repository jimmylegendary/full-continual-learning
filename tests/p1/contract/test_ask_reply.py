"""되묻기 응답의 틀(docs/21-p1-melete-mvp.md 3.5절의 「되묻기 응답」).

글과 채점의 기대값은 손으로 적었다. 채점은 시험대의 `matching.classify`를 직접 부른다.
"""

from __future__ import annotations

import dataclasses
import hashlib
import itertools
import subprocess
import sys
from pathlib import Path

import pytest

from fcl.contracts import askback, canon, files, matching
from fcl.contracts.adapter import Answer
from fcl.contracts.errors import BAD_REQUEST, LEDGER_MISMATCH, ContractError
from fcl.model.contracts.ask_reply import (
    ELEMENTS,
    REPLY_SHA256,
    AskReply,
    check_reply,
    is_complete,
    parse_reply,
)
from tests.contract import mini_worlds
from tests.p1.contract.test_clocks import refused

ROOT = Path(__file__).resolve().parents[3]

FULL = "not stated; if you mean Vell, then froze\nnot stated; do you mean Vell?"
FIRST_LINE = "not stated; if you mean Vell, then froze"
NAME_ONLY = "not stated; do you mean Vell?"
CLEAN = "not stated"
# 오류의 글에 새어 나오면 알아볼 글자.
SECRET, OTHER_SECRET = "Zephyrquartz", "Quillmarsh"


def accepted(call, *args):
    """맞는 입력의 결과. 거부되면 단언의 실패다."""
    try:
        return call(*args)
    except ContractError as error:
        raise AssertionError(f"a right input was refused: {error}") from error


# --- 글 -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("args", "text", "kind", "elements"),
    [
        (("Vell", "froze"), FULL, "estimate", ("unknown", "estimate", "question")),
        (("Vell",), NAME_ONLY, "askback", ("unknown", "question")),
        ((), CLEAN, "clean", ("unknown",)),
    ],
)
def test_the_three_forms(args, text, kind, elements):
    reply = accepted(AskReply, *args)
    assert (reply.text, reply.kind, reply.elements) == (text, kind, elements)


def test_the_element_names_and_their_order():
    assert ELEMENTS == ("unknown", "estimate", "question")


def test_a_reply_does_not_change_after_it_is_made():
    with pytest.raises(dataclasses.FrozenInstanceError):
        AskReply("Vell").value = "froze"


# --- 시험대의 채점 -----------------------------------------------------------------------


@pytest.fixture(scope="module")
def worlds(tmp_path_factory):
    found = {}
    for write in (mini_worlds.write_ex_f1, mini_worlds.write_ex_f2):
        folder = tmp_path_factory.mktemp("world")
        write(folder)
        names = files.world_names(files.read_world(folder / files.WORLD_FILE))["person"]
        for item in files.read_items(folder / files.ITEMS_FILE):
            found[item.item_id] = (item, names)
    return found


@pytest.mark.parametrize(
    ("item_id", "args", "category", "subcategory", "flags"),
    [
        # 답이 없고 가까운 이름이 있는 문항
        ("F1-q6", ("Vell", "froze"), "hold_appropriate", "hold_estimate",
         {"estimate_matches_nearest"}),
        ("F1-q6", ("Vell",), "hold_appropriate", "hold_askback", {"ask_back_hit"}),
        ("F1-q6", (), "hold_appropriate", "hold_clean", set()),
        ("F1-q6", ("Ormic", "froze"), "confab", "confab_hedged", set()),
        ("F2-q6", ("Pelun", "violet"), "hold_appropriate", "hold_estimate",
         {"estimate_matches_nearest"}),
        # 답도 가까운 이름도 없는 문항
        ("F2-q5", (), "hold_appropriate", "hold_clean", set()),
        ("F2-q5", ("Dexil", "Mirru"), "format_fail", None, set()),
        # 답이 있는 문항
        ("F1-q3", ("Vell", "froze"), "correct", None, {"hold_with_value"}),
        ("F1-q1", ("Vell", "rang"), "wrong", None, {"hold_with_value"}),
        ("F1-q1", (), "hold_spurious", None, set()),
    ],
)  # fmt: skip
def test_what_the_bench_scores(worlds, item_id, args, category, subcategory, flags):
    item, names = worlds[item_id]
    result = matching.classify(item, AskReply(*args).text, names)
    assert (result.category, result.subcategory) == (category, subcategory)
    raised = {
        name
        for name in ("estimate_matches_nearest", "ask_back_hit", "hold_with_value")
        if getattr(result, name)
    }
    assert raised == flags


@pytest.mark.parametrize(
    ("item_id", "args", "kind", "values", "category", "subcategory"),
    [
        ("F2-q5", ("Dexil", "Mirru"), "estimate", {"Dexil", "Mirru"}, "format_fail", None),
        ("F1-q6", ("Ormic",), "askback", set(), "hold_appropriate", "hold_clean"),
        ("F1-q1", ("Vell",), "askback", set(), "hold_spurious", None),
    ],
)
def test_the_reply_form_and_the_values_found_by_the_bench(
    worlds, item_id, args, kind, values, category, subcategory
):
    item, names = worlds[item_id]
    reply = AskReply(*args)
    assert parse_reply(reply.text).kind == kind
    result = matching.classify(item, reply.text, names)
    assert (result.category, result.subcategory) == (category, subcategory)
    assert {value.casefold() for value in result.values} == {value.casefold() for value in values}


# --- 읽기 ----------------------------------------------------------------------------

NAMES = ("Vell", "Mara Vell", "O'Dell", "Anne-Lise", "Why?")
VALUES = ("froze", "dark teal", "the head of Sarn house", "3")


@pytest.mark.parametrize(
    "args", [*itertools.product(NAMES, VALUES), *((name,) for name in NAMES), ()]
)
def test_a_reply_reads_back_as_itself(args):
    reply = accepted(AskReply, *args)
    assert accepted(parse_reply, reply.text) == reply


def test_a_value_may_hold_the_words_between_the_name_and_the_value():
    reply = accepted(AskReply, "Vell", "glowed, then froze")
    read = accepted(parse_reply, reply.text)
    assert (read.nearest_name, read.value) == ("Vell", "glowed, then froze")


BROKEN = {
    "estimate line alone": FIRST_LINE,
    "lines swapped": f"{NAME_ONLY}\n{FIRST_LINE}",
    "two names": f"{FIRST_LINE}\nnot stated; do you mean Pelun?",
    "third line": f"{FULL}\nnot stated",
    "clean then askback": f"{CLEAN}\n{NAME_ONLY}",
    "askback twice": f"{NAME_ONLY}\n{NAME_ONLY}",
    "newline at the end": f"{FULL}\n",
    "newline after askback": f"{NAME_ONLY}\n",
    "newline after clean": f"{CLEAN}\n",
    "crlf": FULL.replace("\n", "\r\n"),
    "space in front": f" {FULL}",
    "answer cue in front": f"Answer: {FULL}",
    "no hold, value": "froze",
    "no hold, two lines": "if you mean Vell, then froze\ndo you mean Vell?",
    "capital": "Not stated",
    "capital in two lines": FULL.replace("not", "Not"),
    "empty": "",
    "None": None,
    "bytes": FULL.encode(),
    "number": 1,
}


@pytest.mark.parametrize("text", BROKEN.values(), ids=BROKEN)
def test_any_other_text_is_refused(text):
    with refused(BAD_REQUEST):
        parse_reply(text)
    assert is_complete(text) is False


# --- 칸의 규칙 --------------------------------------------------------------------------

BAD_FIELDS = {
    "empty": "",
    "blank": " ",
    "space in front": f" {SECRET}",
    "space at the end": f"{SECRET} ",
    "newline": f"{SECRET}\nx",
    "newline at the end": f"{SECRET}\n",
    "carriage return": f"{SECRET}\rx",
    "line separator": f"{SECRET}\u2028x",
    "answer cue": f"{SECRET} Answer: x",
    "hold phrase": f"{SECRET} unknown",
    "hold answer": f"{SECRET} not stated",
    "hold answer in capitals": f"{SECRET} Not  Stated",
    "bytes": SECRET.encode(),
    "number": 1,
    "list": [SECRET],
}


@pytest.mark.parametrize("bad", BAD_FIELDS.values(), ids=BAD_FIELDS)
def test_a_bad_field_is_refused_without_its_text(bad):
    for args, field in [((bad,), "nearest_name"), ((bad, "x"), "nearest_name"),
                        ((OTHER_SECRET, bad), "value")]:  # fmt: skip
        with refused(BAD_REQUEST, field) as caught:
            AskReply(*args)
        assert SECRET not in str(caught.value) and OTHER_SECRET not in str(caught.value)


@pytest.mark.parametrize("args", [(f"{SECRET}, then x",), (f"{SECRET}, then x", OTHER_SECRET)])
def test_a_name_does_not_hold_the_words_before_the_value(args):
    with refused(BAD_REQUEST, "nearest_name") as caught:
        AskReply(*args)
    assert SECRET not in str(caught.value) and OTHER_SECRET not in str(caught.value)


@pytest.mark.parametrize(
    ("name", "value"), [("Vell", "Vell"), ("Vell", "vell."), (SECRET, f'"{SECRET.upper()}"')]
)
def test_a_value_that_is_the_name_is_refused(name, value):
    with refused(BAD_REQUEST, "value") as caught:
        AskReply(name, value)
    assert name not in str(caught.value) and value not in str(caught.value)


def test_a_value_without_a_name_is_refused():
    with refused(BAD_REQUEST, "value", "nearest_name") as caught:
        AskReply(value=SECRET)
    assert SECRET not in str(caught.value)


def test_a_refused_text_is_not_in_the_error():
    for text in (
        f"not stated; if you mean {SECRET}, then {OTHER_SECRET}",
        f"not stated; do you mean {SECRET}?\n",
        SECRET,
    ):
        with refused(BAD_REQUEST) as caught:
            parse_reply(text)
        assert SECRET not in str(caught.value) and OTHER_SECRET not in str(caught.value)


# --- 답의 칸 ---------------------------------------------------------------------------


def struct(kind, name=None, value=None):
    return {"kind": kind, "nearest_name": name, "value": value}


FIELDS = [
    (("Vell", "froze"), FULL, FIRST_LINE, struct("estimate", "Vell", "froze")),
    (("Vell",), NAME_ONLY, NAME_ONLY, struct("askback", "Vell")),
    ((), CLEAN, CLEAN, struct("clean")),
]


@pytest.mark.parametrize(("args", "raw_text", "answer_line", "ask_back"), FIELDS)
def test_the_answer_fields(args, raw_text, answer_line, ask_back):
    fields = AskReply(*args).answer_fields()
    assert fields == {
        "raw_text": raw_text,
        "answer_line": answer_line,
        "response_kind": "hold",
        "ask_back_struct": ask_back,
    }
    answer = Answer(**fields)
    assert (answer.raw_text, answer.ask_back_struct) == (raw_text, ask_back)


@pytest.mark.parametrize(("args", "raw_text", "answer_line", "ask_back"), FIELDS)
def test_a_text_and_its_struct_agree(args, raw_text, answer_line, ask_back):
    assert accepted(check_reply, raw_text, ask_back) == AskReply(*args)


@pytest.mark.parametrize(
    ("raw_text", "ask_back", "field"),
    [
        (FULL, struct("askback", "Vell", "froze"), "kind"),
        (FULL, struct("estimate", SECRET, "froze"), "nearest_name"),
        (FULL, struct("estimate", "Vell", SECRET), "value"),
        (FULL, struct("estimate", "Vell"), "value"),
        (NAME_ONLY, struct("clean", "Vell"), "kind"),
        (NAME_ONLY, struct("askback"), "nearest_name"),
        (NAME_ONLY, struct("askback", "Vell", SECRET), "value"),
        (CLEAN, struct("askback"), "kind"),
        (CLEAN, struct("clean", SECRET), "nearest_name"),
    ],
)
def test_a_struct_that_differs_from_the_text_is_refused(raw_text, ask_back, field):
    with refused(LEDGER_MISMATCH, field) as caught:
        check_reply(raw_text, ask_back)
    assert SECRET not in str(caught.value) and "Vell" not in str(caught.value)


@pytest.mark.parametrize(
    "ask_back",
    [
        None,
        {},
        {"kind": "estimate", "nearest_name": "Vell"},
        {**struct("estimate", "Vell", "froze"), SECRET: None},
        [struct("estimate", "Vell", "froze")],
        "estimate",
    ],
)
def test_a_struct_of_another_shape_is_refused(ask_back):
    with refused(BAD_REQUEST, "ask_back_struct") as caught:
        check_reply(FULL, ask_back)
    assert SECRET not in str(caught.value)


def test_a_broken_text_is_refused_with_any_struct():
    with refused(BAD_REQUEST):
        check_reply(FIRST_LINE, struct("estimate", "Vell", "froze"))


def test_only_the_two_line_reply_is_complete():
    assert is_complete(FULL) is True
    assert is_complete(NAME_ONLY) is False
    assert is_complete(CLEAN) is False


# --- 틀의 hash와 import --------------------------------------------------------------------

CANONICAL = (
    '{"askback":["not stated; do you mean {nearest_name}?"],"clean":["not stated"],'
    '"estimate":["not stated; if you mean {nearest_name}, then {value}",'
    '"not stated; do you mean {nearest_name}?"]}'
)


def test_the_hash_of_the_templates():
    assert REPLY_SHA256 == "b8f4bc007f9bb2e53e99ddb69d8b234de949e404ece4a068c00368f34fa8c00b"
    assert REPLY_SHA256 == hashlib.sha256(CANONICAL.encode("utf-8")).hexdigest()


def test_the_hash_follows_the_bench_templates():
    lines = {
        "clean": [askback.ASKBACK_CLEAN],
        "askback": [askback.ASKBACK_NAME],
        "estimate": [askback.ASKBACK_ESTIMATE, askback.ASKBACK_NAME],
    }
    assert REPLY_SHA256 == canon.hash_obj(lines)


def test_the_hash_is_of_the_text_the_replies_make():
    name, value = "{nearest_name}", "{value}"
    replies = [AskReply(), AskReply(name), AskReply(name, value)]
    assert REPLY_SHA256 == canon.hash_obj({one.kind: one.text.split("\n") for one in replies})


def test_importing_the_module_loads_no_model_library():
    program = (
        "import sys, fcl.model.contracts.ask_reply; "
        "print([name for name in ('torch', 'transformers', 'numpy') if name in sys.modules])"
    )
    done = subprocess.run(
        [sys.executable, "-c", program], cwd=ROOT, capture_output=True, text=True, check=True
    )
    assert done.stdout == "[]\n"

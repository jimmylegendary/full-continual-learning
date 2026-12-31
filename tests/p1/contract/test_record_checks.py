"""모델 쪽 기록의 줄끼리의 규칙과 시험대의 장부와의 대조(docs/22-p0-p1-contract.md 3절 C3).

장부의 행은 시험대의 `MeterRecorder`로 만들고, 기록의 줄과 끝의 값은 손으로 적었다. 거부하는 예는
맞는 짝에서 그 규칙에 닿는 칸만 바꾼 것이고, 오류의 글에 그 규칙의 낱말이 있는지 본다.
"""

from __future__ import annotations

import copy
import subprocess
import sys
from pathlib import Path

import pytest

from fcl.contracts.adapter import StateSize
from fcl.contracts.errors import ARM_NOT_AVAILABLE, BAD_REQUEST, LEDGER_MISMATCH, FormatError
from fcl.contracts.meter import MeterContext
from fcl.model.contracts.arms import arm_manifest
from fcl.model.contracts.record_checks import check_against_ledger, check_records, render
from fcl.model.contracts.records import encode_record, parse_records
from tests.contract.test_meter import recorder
from tests.p1.contract.test_arms import settings
from tests.p1.contract.test_clocks import refused
from tests.p1.contract.test_judging import accepted

ROOT = Path(__file__).resolve().parents[3]

R1, R2, R3, R4 = "1" * 64, "2" * 64, "3" * 64, "4" * 64
OLD = [digit * 64 for digit in "56789"]
SIZE = StateSize(state_bytes=10, files=0, index_items=1, records=0, summary_tokens=0,
                 store_bytes={"resident": 10, "lowered": 0, "archived": 0})  # fmt: skip


# --- 장부 -----------------------------------------------------------------------------

UP = ("store", "lowered", "resident")
DOWN = ("store", "resident", "lowered")
LOOK = ("loglik", 1.0)
STATE = ("state",)


def _do(meter, work):
    for kind, *values in work:
        if kind == "state":
            meter.state(SIZE)
        elif kind == "store":
            meter.store_move(source=values[0], target=values[1], moved_bytes=1000, wall_ms=3)
        elif kind == "write":
            meter.write_step(values[0], steps=values[1])
        else:
            backward = int(kind in ("train", "sleep"))
            meter.call(kind, tokens_in_logical=10, tokens_out=0, wall_ms=1.0,
                       n_backward=backward, tflop_est=values[0])  # fmt: skip


def fed(root, piece, *work):
    """입력 하나. 넣은 일의 끝에 state 행이 있다."""
    return ("input", root, piece, [*work, STATE])


def ledger_of(*segments):
    """구간 (이름, 일, 일, …)마다 시험대의 계량기로 만든 행."""
    meter, rows, timer = recorder(MeterContext(item_or_piece_id="q1"), segment=None)
    for name, *work in segments:
        if name == "feed":
            timer.reopen_feed()
        timer.open(name, "in")
        for one in work:
            if one[0] == "input":
                with meter.feeding(one[1], one[2]):
                    _do(meter, one[3])
            else:
                _do(meter, [one])
        rows.append(timer.close())
    return rows


P1 = fed(R1, "o01", LOOK)
P2 = fed(R2, "o04", LOOK, LOOK, UP, ("train", 2.5), ("write", "train", 2))
P3 = fed(R3, "o12", LOOK, LOOK)
END = (("train", 5.0), ("write", "train", 5), STATE)
FEED = ("feed", P1, P2, P3, *END)
SLEEP = ("sleep", ("sleep", 7.0), ("write", "sleep", 11))


def rows_of_example():
    return ledger_of(FEED, SLEEP)


# --- 기록 -----------------------------------------------------------------------------


def at(experience, optimizer, sleep):
    return {
        "experience": experience,
        "token": {"sequence_id": "s1", "index": 40},
        "recursion": 0,
        "optimizer": optimizer,
        "sleep": sleep,
        "wall": {"clock_id": "clock-1", "monotonic_ns": 1000},
    }


def judged(piece, root, case, tflop, **changes):
    form = case == "form"
    return {
        "piece_id": piece, "root_id": root, "part": 1, "case": case,
        "fit": None if form else 0.75, "gain": None, "surprise": 1.5,
        "candidates": [] if form else [{"item_id": "sch-1", "fit": 0.75}],
        "margin": None, "loaded_item_id": None, "buffer_id": "buf-1" if form else None,
        "opened_buffer": form, "thresholds_version": "t1", "tflop": tflop,
    } | changes  # fmt: skip


def write(steps, *roots, item="sch-1", version=2, kept=True):
    return {"item_id": item, "version": version, "steps": steps, "kept": kept,
            "source_root_ids": list(roots)}  # fmt: skip


def arm(name="mel-full", roots=(), clocks=None, **config):
    return {"record_type": "arm", "clocks": clocks or at(0, 0, 0),
            "manifest": arm_manifest(name, settings(name, **config)),
            "root_ids": list(roots)}  # fmt: skip


def piece(piece_id, root, clocks, tflop, judgements=(), writes=(), replies=()):
    return {"record_type": "piece", "clocks": clocks, "piece_id": piece_id, "root_id": root,
            "judged": list(judgements), "writes": list(writes), "loads": [],
            "replies": list(replies), "tflop": tflop}  # fmt: skip


def store(source, target, clocks):
    return {"record_type": "store", "clocks": clocks, "item_id": "sch-1", "version": 1,
            "content_sha256": "a" * 64, "source": source, "target": target}  # fmt: skip


def feed_end(clocks, *writes, tflop=5.0):
    return {"record_type": "feed-end", "clocks": clocks, "writes": list(writes), "loads": [],
            "tflop": tflop}  # fmt: skip


def rebuild(root, clocks, *writes, replacement=None, tflop=0):
    return {
        "record_type": "rebuild", "clocks": clocks, "root_id": root,
        "replacement_root_id": replacement, "writes": list(writes), "tflop": tflop,
    }  # fmt: skip


def question(clocks, **changes):
    return {"record_type": "question", "clocks": clocks, "item_id": "F1-q3", "candidates": [],
            "confidence": None, "loads": [], "loops": 0, "reply": None} | changes  # fmt: skip


def sleep(index, clocks, *roots, steps=11, tflop=7.0, items=()):
    return {"record_type": "sleep", "clocks": clocks, "sleep_index": index, "steps": steps,
            "replay_root_ids": list(roots), "items": list(items), "tflop": tflop}  # fmt: skip


def lines(*records):
    """seq를 1부터 붙인 새 목록."""
    return [copy.deepcopy(record) | {"seq": seq} for seq, record in enumerate(records, 1)]


FORMED = piece("o01", R1, at(1, 0, 0), 1.0, [judged("o01", R1, "form", 1.0)], (), ["not stated"])
MOVED = store("lowered", "resident", at(1, 0, 0))
ADJUSTED = piece("o04", R2, at(2, 2, 0), 4.5, [judged("o04", R2, "accommodate", 4.5)],
                 [write(2, R1, R2)])  # fmt: skip
KNOWN = piece("o12", R3, at(3, 2, 0), 2.0, [judged("o12", R3, "assimilate", 2.0)])
FED = feed_end(at(3, 7, 0), write(5, R1, R2, version=3))
SLEPT = sleep(1, at(3, 18, 1), R1, R1, R3, items=[{"item_id": "sch-1", "version": 3}])


def example():
    """mel-full의 일곱 줄: arm, piece, store, piece, piece, feed-end, sleep."""
    return lines(arm(), FORMED, MOVED, ADJUSTED, KNOWN, FED, SLEPT)


ARM, FIRST, STORE, SECOND, THIRD, FEED_END, SLEEP_LINE = range(7)


def put(record, *path):
    """마지막 값을 그 앞의 자리에 넣는다."""
    *way, last, value = path
    for step in way:
        record = record[step]
    record[last] = value


def changed(*changes):
    """맞는 일곱 줄에서 자리마다 값을 바꾼 것."""
    records = example()
    for change in changes:
        put(records, *change)
    return records


def both(records, rows):
    assert accepted(check_records, records) is None
    assert accepted(check_against_ledger, records, rows) is None


def mismatched(records, rows, *words):
    """기록 안에서는 맞고 장부와 어긋난다."""
    accepted(check_records, records)
    with refused(LEDGER_MISMATCH, *words):
        check_against_ledger(records, rows)


# --- 맞는 예 ---------------------------------------------------------------------------


def test_the_example_passes_both():
    records, rows = example(), rows_of_example()
    both(records, rows)
    both(parse_records(b"".join(map(encode_record, records))), rows)
    end = records[-1]["clocks"]
    assert (end["experience"], end["optimizer"], end["sleep"]) == (3, 18, 1)
    tflops = [record["tflop"] for record in records if "tflop" in record]
    assert tflops == [1.0, 4.5, 2.0, 5.0, 7.0]


def test_the_checks_do_not_change_what_they_get():
    records, rows = example(), rows_of_example()
    before = copy.deepcopy((records, rows))
    both(records, rows)
    assert (records, rows) == before


def hope_example():
    """(기록, 장부). 조각마다 loglik 1.0, train 2.5, 쓰기 1."""

    def one(steps, *roots):
        return write(steps, *roots, item=None, version=None)

    records = lines(
        arm("hope", k_w=1),
        piece("o01", R1, at(1, 1, 0), 3.5, (), [one(1, R1)]),
        piece("o04", R2, at(2, 2, 0), 3.5, (), [one(1, R1, R2)]),
        piece("o12", R3, at(3, 3, 0), 3.5, (), [one(1, R1, R2, R3)]),
        feed_end(at(3, 8, 0), one(5, R1, R2, R3)),
        sleep(1, at(3, 19, 1), R1, R2, R3),
    )
    work = (LOOK, ("train", 2.5), ("write", "train", 1))
    inputs = [fed(root, name, *work) for root, name in ((R1, "o01"), (R2, "o04"), (R3, "o12"))]
    return records, ledger_of(("feed", *inputs, *END), SLEEP)


def test_hope_passes_both():
    both(*hope_example())


def test_a_start_that_is_not_zero():
    records = example()
    records[0] = {**arm(roots=OLD, clocks=at(5, 40, 2)), "seq": 1}
    counts = [(6, 40, 2), (6, 40, 2), (7, 42, 2), (8, 42, 2), (8, 47, 2), (8, 58, 3)]
    for record, count in zip(records[1:], counts, strict=True):
        record["clocks"] = at(*count)
    records[-1]["sleep_index"] = 3
    records[-1]["replay_root_ids"] = [OLD[0], R1]
    both(records, rows_of_example())


def test_two_feed_segments_with_a_task_between():
    rows = ledger_of(
        ("feed", P1, P2, ("train", 5.0), ("write", "train", 5), STATE),
        ("task", LOOK, ("generate", 0.5)),
        ("feed", P3, STATE),
        SLEEP,
    )
    records = lines(
        arm(), FORMED, MOVED, ADJUSTED,
        feed_end(at(2, 7, 0), write(5, R1, R2, version=3)),
        question(at(2, 7, 0), candidates=[{"item_id": "sch-1", "fit": 0.5}],
                 reply="not stated; do you mean Vell?"),
        KNOWN | {"clocks": at(3, 7, 0)},
        feed_end(at(3, 7, 0), tflop=0),
        SLEPT,
    )  # fmt: skip
    both(records, rows)


def two_moves():
    """(기록, 장부). 조각 2는 lowered에서 resident로, 조각 3은 그 반대로 옮긴다."""
    rows = ledger_of(("feed", P1, P2, fed(R3, "o12", LOOK, DOWN, LOOK), *END), SLEEP)
    down = store("resident", "lowered", at(2, 2, 0))
    return lines(arm(), FORMED, MOVED, ADJUSTED, down, KNOWN, FED, SLEPT), rows


def test_two_store_moves_in_two_pieces():
    both(*two_moves())


def test_the_answer_of_the_user_as_the_last_input():
    rows = ledger_of(
        ("feed", P1, P2, P3, fed(R4, None, ("train", 3.0), ("write", "train", 4)), *END), SLEEP
    )
    records = lines(
        arm(), FORMED, MOVED, ADJUSTED, KNOWN,
        piece(None, R4, at(4, 6, 0), 3.0, (), [write(4, R4, item="sch-2", version=1)]),
        FED | {"clocks": at(4, 11, 0)},
        SLEPT | {"clocks": at(4, 22, 1)},
    )  # fmt: skip
    both(records, rows)


def test_the_same_piece_twice_is_one_experience():
    again = piece("o01", R1, at(1, 0, 0), 1.0, [judged("o01", R1, "assimilate", 1.0)])
    accepted(check_records, lines(arm(), FORMED, again))
    with refused(LEDGER_MISMATCH, "clocks", "experience"):
        check_records(lines(arm(), FORMED, again | {"clocks": at(2, 0, 0)}))


def test_a_document_has_a_judgement_for_each_part():
    parts = [judged("d1", R1, "form", 1.0), judged("d1", R1, "assimilate", 2.5, part=2)]
    formed = write(3, R1)  # 형성의 쓰기는 줄 하나로 보지 않는다
    document = piece("d1", R1, at(1, 3, 0), 3.5, parts, [formed], ["not stated"])
    accepted(check_records, lines(arm(), document))
    parts[1]["part"] = 3
    with refused(LEDGER_MISMATCH, "part"):
        check_records(lines(arm(), document))


def test_two_new_buffers_need_two_replies():
    parts = [
        judged("d1", R1, "form", 1.0),
        judged("d1", R1, "form", 1.0, part=2, buffer_id="buf-2"),
    ]
    document = piece("d1", R1, at(1, 0, 0), 2.0, parts, replies=["not stated"] * 2)
    accepted(check_records, lines(arm(), document))
    with refused(LEDGER_MISMATCH, "1 replies for 2", "opened_buffer"):
        check_records(lines(arm(), document | {"replies": ["not stated"]}))


def test_the_second_sleep_index_matches_its_clock():
    records = lines(*example(), sleep(2, at(3, 29, 2), R1, R3))
    rows = ledger_of(FEED, SLEEP, SLEEP)
    both(records, rows)
    records[-1]["sleep_index"] = 1
    with refused(LEDGER_MISMATCH, "record 8", "sleep_index", "2"):
        check_against_ledger(records, rows)


def test_unknown_amounts_match_an_unknown_amount():
    records = changed((SECOND, "judged", 0, "tflop", None), (SECOND, "tflop", None))
    rows = ledger_of(
        ("feed", P1, fed(R2, "o04", LOOK, ("loglik", None), UP, ("write", "train", 2)), P3, *END),
        SLEEP,
    )
    both(records, rows)


def test_the_tolerance_of_tflop():
    near, far = 4.5 * (1 + 1e-10), 4.5 * (1 + 1e-8)
    both(changed((SECOND, "tflop", near)), rows_of_example())
    both(changed((SECOND, "judged", 0, "tflop", near), (SECOND, "tflop", near)), rows_of_example())
    with refused(LEDGER_MISMATCH, "judged", "tflop"):
        check_records(changed((SECOND, "tflop", far)))
    mismatched(
        changed((SECOND, "judged", 0, "tflop", far), (SECOND, "tflop", far)),
        rows_of_example(), "record 4", "tflop",
    )  # fmt: skip


def test_judged_tflop_sum_overflow_is_a_format_error():
    parts = [
        judged("d1", R1, "form", 10**308, part=index, buffer_id=f"buf-{index}")
        for index in (1, 2)
    ]
    document = piece("d1", R1, at(1, 0, 0), 1, parts, replies=["not stated"] * 2)
    encoded = b"".join(map(encode_record, lines(arm(), document)))
    assert encoded.count(str(10**308).encode()) == 2
    records = parse_records(encoded)
    with pytest.raises(FormatError) as caught:
        check_records(records)
    assert caught.value.code == BAD_REQUEST
    assert "tflop" in caught.value.message


def test_only_model_operations_are_summed():
    """임베딩과 도구의 행은 연산량이 null이어도 합에 들지 않는다."""
    embedded = fed(R1, "o01", LOOK, ("embed", None))
    both(example(), ledger_of(("feed", embedded, P2, P3, *END), SLEEP))


# --- 기록 안의 어긋남 --------------------------------------------------------------------

WRONG_INSIDE = {
    "arm second": (lines(FORMED, arm(), MOVED, ADJUSTED, KNOWN, FED, SLEPT), "arm record"),
    "two arms": (lines(arm(), arm(), FORMED, MOVED, ADJUSTED, KNOWN, FED, SLEPT), "arm record"),
    "no line": ([], "arm record"),
    "seq skips 3": (changed(*((i, "seq", i + 2) for i in range(2, 7))), "record 3", "seq"),
    "roots of the arm": (changed((ARM, "root_ids", [R4])), "record 1", "experience"),
    "experience + 1": (changed((SECOND, "clocks", at(3, 2, 0))), "record 4", "experience"),
    "experience of the feed end": (changed((FEED_END, "clocks", at(4, 7, 0))), "experience"),
    "undone write is not counted": (
        changed((SECOND, "writes", 0, "kept", False), (SECOND, "clocks", at(2, 0, 0)),
                (THIRD, "clocks", at(3, 0, 0)), (FEED_END, "clocks", at(3, 5, 0)),
                (SLEEP_LINE, "clocks", at(3, 16, 1))),
        "record 4", "optimizer",
    ),
    "optimizer - 1": (changed((SLEEP_LINE, "clocks", at(3, 17, 1))), "record 7", "optimizer"),
    "sleep clock": (changed((SLEEP_LINE, "clocks", at(3, 18, 0))), "record 7", "clocks", "sleep"),
    "sleep_index": (changed((SLEEP_LINE, "sleep_index", 2)), "sleep_index"),
    "source root of a piece": (
        changed((SECOND, "writes", 0, "source_root_ids", [R1, R4])), "record 4", "source_root_ids",
    ),
    "source root that comes later": (
        changed((SECOND, "writes", 0, "source_root_ids", [R3])), "record 4", "source_root_ids",
    ),
    "source root of the feed end": (
        changed((FEED_END, "writes", 0, "source_root_ids", [R4])), "record 6", "source_root_ids",
    ),
    "replayed root": (changed((SLEEP_LINE, "replay_root_ids", [R1, R4])), "replay_root_ids"),
    "judged root_id": (changed((SECOND, "judged", 0, "root_id", R1)), "judged", "root_id"),
    "judged piece_id": (changed((SECOND, "judged", 0, "piece_id", "o05")), "judged", "piece_id"),
    "part from 2": (changed((SECOND, "judged", 0, "part", 2)), "judged", "part"),
    "sum of tflop": (changed((SECOND, "judged", 0, "tflop", 4.0)), "judged", "tflop"),
    "judged tflop is null": (changed((SECOND, "judged", 0, "tflop", None)), "judged", "tflop"),
    "only the line is null": (changed((SECOND, "tflop", None)), "judged", "tflop"),
    "no reply for a new buffer": (changed((FIRST, "replies", [])), "replies", "opened_buffer"),
    "reply without a new buffer": (
        changed((SECOND, "replies", ["not stated"])), "replies", "opened_buffer",
    ),
}  # fmt: skip


@pytest.mark.parametrize("name", WRONG_INSIDE)
def test_records_that_do_not_agree(name):
    records, *words = WRONG_INSIDE[name]
    with refused(LEDGER_MISMATCH, *words):
        check_records(records)
    with refused(LEDGER_MISMATCH, *words):  # 장부와 견주기 앞에 같은 까닭으로 멈춘다
        check_against_ledger(records, rows_of_example())


def test_the_clocks_of_a_question_are_checked():
    accepted(check_records, lines(arm(), FORMED, question(at(1, 0, 0))))
    with refused(LEDGER_MISMATCH, "record 3 (question)", "optimizer"):
        check_records(lines(arm(), FORMED, question(at(1, 1, 0))))


def test_the_clocks_of_a_store_line_are_not_compared():
    both(changed((STORE, "clocks", at(2, 1, 0))), rows_of_example())


def test_the_form_of_a_line_comes_first():
    with refused(BAD_REQUEST, "record 4", "steps"):
        check_records(changed((SECOND, "writes", 0, "steps", 0)))
    with refused(BAD_REQUEST, "the same root twice"):
        check_records(lines(arm(roots=[R1, R1], clocks=at(1, 0, 0))))
    with refused(ARM_NOT_AVAILABLE, "record 1", "mel-nostore"):
        check_records(changed((ARM, "manifest", "name", "mel-nostore")))
    for wrong in (None, b"", iter(example()), {"a": 1}):
        with refused(BAD_REQUEST, "list"):
            check_records(wrong)


# --- arm의 정의 ------------------------------------------------------------------------


def of_hope(place=None, *path, extra=None):
    """hope의 맞는 기록에서 한 칸을 바꾸거나 feed-end 뒤에 한 줄을 더한 것."""
    records, _ = hope_example()
    if place is not None:
        put(records, place, *path)
    if extra is not None:
        records.insert(5, extra)
    return lines(*records)


WRONG_FOR_HOPE = {
    "store line": (of_hope(extra=store("lowered", "resident", at(3, 8, 0))), "store"),
    "judgement": (of_hope(1, "judged", [judged("o01", R1, "form", 3.5, opened_buffer=False)]),
                  "judge"),
    "reply to a piece": (of_hope(1, "replies", ["not stated"]), "ask_back"),
    "reply to a question": (of_hope(extra=question(at(3, 8, 0), reply="not stated")), "ask_back"),
    "candidates of a question": (
        of_hope(extra=question(at(3, 8, 0), candidates=[{"item_id": "sch-1", "fit": 0.5}])),
        "judge",
    ),
    "undone write": (of_hope(1, "writes", 0, "kept", False), "rollback"),
    "undone write at the end": (of_hope(4, "writes", 0, "kept", False), "rollback"),
}  # fmt: skip


@pytest.mark.parametrize("name", WRONG_FOR_HOPE)
def test_a_record_of_a_part_the_arm_does_not_have(name):
    records, word = WRONG_FOR_HOPE[name]
    with refused(LEDGER_MISMATCH, f"the arm 'hope' has no {word}"):
        check_records(records)


def test_hope_may_answer_a_question():
    accepted(check_records, of_hope(extra=question(at(3, 8, 0))))


def test_a_question_without_a_judge_has_no_confidence():
    with refused(LEDGER_MISMATCH, "question", "confidence"):
        check_records(of_hope(extra=question(at(3, 8, 0), confidence=-0.5)))


def test_hope_that_never_writes():
    records = lines(
        arm("hope"),
        piece("o01", R1, at(1, 0, 0), 1.0),
        piece("o04", R2, at(2, 0, 0), 1.0),
        piece("o12", R3, at(3, 0, 0), 1.0),
        feed_end(at(3, 0, 0), tflop=0),
        sleep(1, at(3, 11, 1), R1),
    )
    inputs = [fed(root, name, LOOK) for root, name in ((R1, "o01"), (R2, "o04"), (R3, "o12"))]
    rows = ledger_of(("feed", *inputs, STATE), SLEEP)
    with refused(LEDGER_MISMATCH, "record 2", "writes", "every piece"):
        check_records(records)
    with refused(LEDGER_MISMATCH, "record 2", "writes", "every piece"):
        check_against_ledger(records, rows)


NOT_JUDGED = ((FIRST, "judged", []), (FIRST, "replies", []))


@pytest.mark.parametrize(
    "changes",
    [(*NOT_JUDGED, (SECOND, "judged", []), (THIRD, "judged", [])), NOT_JUDGED,
     ((THIRD, "judged", []),)],
    ids=["all", "the first", "the third"],
)  # fmt: skip
def test_mel_full_judges_every_piece(changes):
    with refused(LEDGER_MISMATCH, "judged is empty"):
        check_records(changed(*changes))


def test_accommodate_writes_and_assimilate_does_not():
    without = changed(
        (SECOND, "writes", []), (SECOND, "clocks", at(2, 0, 0)), (THIRD, "clocks", at(3, 0, 0)),
        (FEED_END, "clocks", at(3, 5, 0)), (SLEEP_LINE, "clocks", at(3, 16, 1)),
    )  # fmt: skip
    with refused(LEDGER_MISMATCH, "record 4", "accommodate"):
        check_records(without)
    with_one = changed(
        (THIRD, "writes", [write(1, R3)]), (THIRD, "clocks", at(3, 3, 0)),
        (FEED_END, "clocks", at(3, 8, 0)), (SLEEP_LINE, "clocks", at(3, 19, 1)),
    )  # fmt: skip
    with refused(LEDGER_MISMATCH, "record 5", "assimilate"):
        check_records(with_one)


def test_one_accommodate_among_the_parts_needs_a_write():
    parts = [judged("d1", R1, "accommodate", 1.0), judged("d1", R1, "assimilate", 1.0, part=2)]
    accepted(check_records, lines(arm(), piece("d1", R1, at(1, 2, 0), 2.0, parts, [write(2, R1)])))
    with refused(LEDGER_MISMATCH, "accommodate"):
        check_records(lines(arm(), piece("d1", R1, at(1, 0, 0), 2.0, parts)))


def test_all_kept_accommodate_writes_need_the_piece_root():
    writes = [write(1, R1, R2), write(1, R1)]
    with refused(LEDGER_MISMATCH, "record 4", "writes[1]", "source_root_ids", "root_id"):
        check_records(changed((SECOND, "writes", writes)))
    writes[1]["kept"] = False
    both(changed((SECOND, "writes", writes)), rows_of_example())


def test_the_thresholds_version_must_match_the_manifest():
    config = (ARM, "manifest", "thresholds_version", "t1")
    both(changed(config), rows_of_example())
    stale = (THIRD, "judged", 0, "thresholds_version", "t2")
    both(changed(stale), rows_of_example())  # 설정 값이 없을 때는 견주지 않는다
    with refused(LEDGER_MISMATCH, "record 5", "thresholds_version"):
        check_records(changed(config, stale))


def test_the_number_of_candidates():
    candidates = [{"item_id": f"sch-{n}", "fit": 0.75} for n in (1, 2, 3, 4)]
    change = ((THIRD, "judged", 0, "margin", 0.0),)
    both(changed(*change, (THIRD, "judged", 0, "candidates", candidates[:3])), rows_of_example())
    with refused(LEDGER_MISMATCH, "record 5", "candidates", "3"):
        check_records(changed(*change, (THIRD, "judged", 0, "candidates", candidates)))


def test_the_number_of_question_candidates():
    candidates = [{"item_id": f"sch-{n}", "fit": 0.75} for n in (1, 2, 3, 4)]
    right = question(at(3, 18, 1), candidates=candidates[:3], confidence=-0.5)
    both(lines(*example(), right), rows_of_example())
    with refused(LEDGER_MISMATCH, "question", "candidates", "3"):
        check_records(lines(*example(), right | {"candidates": candidates}))


@pytest.mark.parametrize("fit", [2, 1.01, -1.01])
def test_question_candidate_fit_is_bounded_before_ledger_comparison(fit):
    records = lines(
        *example(),
        question(at(3, 18, 1), candidates=[{"item_id": "sch-1", "fit": fit}]),
    )
    for check in (
        lambda: check_records(records),
        lambda: check_against_ledger(records, rows_of_example()),
    ):
        with refused(BAD_REQUEST, "question record", "candidates"):
            check()


def test_an_undone_write_of_mel_full_counts():
    both(changed((SECOND, "writes", 0, "kept", False)), rows_of_example())


# --- 다시 만들기와 살아 있는 근거 ---------------------------------------------------------


def fast_write(steps, *roots):
    return write(steps, *roots, item=None, version=None)


@pytest.mark.parametrize("name", ["hope", "hope-nosleep"])
def test_the_piece_write_steps_must_match_k_w(name):
    two_steps = piece("o01", R1, at(1, 2, 0), 2.5, writes=[fast_write(2, R1)])
    accepted(check_records, lines(arm(name), two_steps))
    accepted(check_records, lines(arm(name, k_w=2), two_steps))
    with refused(LEDGER_MISMATCH, "record 2", "steps", "k_w"):
        check_records(lines(arm(name, k_w=1), two_steps))


HOPE_NO_SLEEP = arm("hope-nosleep")
FAST_FIRST = piece("o01", R1, at(1, 1, 0), 2.5, writes=[fast_write(1, R1)])
FAST_SECOND = piece("o04", R2, at(2, 2, 0), 2.5, writes=[fast_write(1, R1, R2)])
FAST_THIRD = piece("o12", R3, at(3, 3, 0), 2.5, writes=[fast_write(1, R1, R2, R3)])
ONLY_SECOND = rebuild(R1, at(2, 3, 0), fast_write(1, R2), tflop=2.5)


def test_rebuilds_can_remove_replace_and_receive_the_same_root_again():
    records = lines(
        HOPE_NO_SLEEP, FAST_FIRST, FAST_SECOND, ONLY_SECOND,
        rebuild(R2, at(3, 4, 0), fast_write(1, R3), replacement=R3, tflop=2.5),
        rebuild(R3, at(3, 4, 0)),
        piece("o01", R1, at(3, 5, 0), 2.5, writes=[fast_write(1, R1)]),
        rebuild(R1, at(3, 6, 0), fast_write(1, R2), replacement=R2, tflop=2.5),
        feed_end(at(3, 6, 0), tflop=0),
    )
    accepted(check_records, records)


@pytest.mark.parametrize(
    ("history", "words"),
    [
        ([FAST_FIRST, rebuild(R4, at(1, 1, 0))], ("record 3 (rebuild)", "not live")),
        ([FAST_FIRST, rebuild(R1, at(1, 1, 0)), rebuild(R1, at(1, 1, 0))],
         ("record 4 (rebuild)", "not live")),
        ([FAST_FIRST, FAST_SECOND,
          rebuild(R1, at(2, 3, 0), fast_write(1, R2), replacement=R2)],
         ("record 4 (rebuild)", "already live")),
        ([FAST_FIRST, rebuild(R1, at(1, 1, 0), replacement=R1)],
         ("record 3 (rebuild)", "already live")),
        ([FAST_FIRST, FAST_SECOND, ONLY_SECOND | {"writes": [fast_write(1, R1, R2)]}],
         ("record 4 (rebuild)", "source_root_ids", "retracted")),
        ([FAST_FIRST, FAST_SECOND | {"writes": [fast_write(1, R2)]}],
         ("record 3 (piece)", "source_root_ids", "all live roots")),
        ([FAST_FIRST, FAST_SECOND, ONLY_SECOND | {"writes": [], "clocks": at(2, 2, 0)}],
         ("record 4 (rebuild)", "writes", "live roots")),
        ([FAST_FIRST, rebuild(R1, at(1, 2, 0), fast_write(1))],
         ("record 3 (rebuild)", "writes", "no live roots")),
        ([FAST_FIRST, FAST_SECOND, ONLY_SECOND | {"clocks": at(2, 2, 0)}],
         ("record 4 (rebuild)", "optimizer")),
        ([sleep(1, at(0, 0, 1), steps=0, tflop=0)], ("record 2 (sleep)", "has no sleep")),
        ([FAST_FIRST | {"writes": [fast_write(1, R1), fast_write(2, R1)],
                        "clocks": at(1, 3, 0)}],
         ("record 2 (piece)", "more than one write")),
        ([FAST_FIRST | {"writes": [write(1, R1)]}], ("record 2 (piece)", "item_id", "version")),
    ],
    ids=[
        "never-received", "twice-retracted", "replace-with-live", "replace-with-itself",
        "retracted-write", "missing-live-root", "empty-with-live-roots", "writes-with-no-live-roots",
        "optimizer-delta", "no-sleep", "split-write", "store-item",
    ],
)  # fmt: skip
def test_invalid_rebuild_history_and_arm_usage(history, words):
    with refused(LEDGER_MISMATCH, *words):
        check_records(lines(HOPE_NO_SLEEP, *history))


def test_sleep_can_only_replay_live_roots():
    history = (arm("hope"), FAST_FIRST, FAST_SECOND, ONLY_SECOND)
    accepted(check_records, lines(*history, sleep(1, at(2, 14, 1), R2, R2)))
    with refused(LEDGER_MISMATCH, "record 5 (sleep)", "replay_root_ids", "retracted"):
        check_records(lines(*history, sleep(1, at(2, 14, 1), R1, R2)))


# --- 장부와의 어긋남 --------------------------------------------------------------------


def test_two_pieces_in_another_order():
    """종류의 차례는 같고 조각만 바뀌었다."""
    swapped = lines(
        arm(), FORMED, MOVED, KNOWN | {"clocks": at(2, 0, 0)}, ADJUSTED | {"clocks": at(3, 2, 0)},
        FED, SLEPT,
    )  # fmt: skip
    mismatched(swapped, rows_of_example(), "record 4", "root_id")


def test_a_missing_piece():
    without = lines(
        arm(), FORMED, MOVED, ADJUSTED, FED | {"clocks": at(2, 7, 0)},
        SLEPT | {"clocks": at(2, 18, 1), "replay_root_ids": [R1]},
    )  # fmt: skip
    mismatched(without, rows_of_example(), "record 5", "order")


def test_the_piece_id_is_compared_too():
    records = changed((THIRD, "piece_id", "o13"), (THIRD, "judged", 0, "piece_id", "o13"))
    mismatched(records, rows_of_example(), "record 5", "piece_id")


@pytest.mark.parametrize("wrong_id", [None, "o02"])
def test_non_probe_calls_in_a_piece_share_must_have_its_id(wrong_id):
    first = fed(R1, "o01", LOOK, ("embed", None))
    rows = ledger_of(("feed", first, P2, P3, *END), SLEEP)
    [call] = [row for row in rows if row.get("call_kind") == "embed"]
    assert call["item_or_piece_id"] == "o01" and call["probe"] is False
    call["item_or_piece_id"] = wrong_id
    mismatched(example(), rows, "record 2", "item_or_piece_id")
    call["probe"] = True
    both(example(), rows)


WRONG_AMOUNT = {
    "steps of piece 2": (
        changed((SECOND, "writes", 0, "steps", 3), (SECOND, "clocks", at(2, 3, 0)),
                (THIRD, "clocks", at(3, 3, 0)), (FEED_END, "clocks", at(3, 8, 0)),
                (SLEEP_LINE, "clocks", at(3, 19, 1))),
        "record 4", "steps",
    ),
    "steps of the feed end": (
        changed((FEED_END, "writes", 0, "steps", 4), (FEED_END, "clocks", at(3, 6, 0)),
                (SLEEP_LINE, "clocks", at(3, 17, 1))),
        "record 6", "steps",
    ),
    "steps of the sleep": (
        changed((SLEEP_LINE, "steps", 10), (SLEEP_LINE, "clocks", at(3, 17, 1))),
        "record 7", "steps",
    ),
    "tflop of piece 2": (
        changed((SECOND, "tflop", 4.0), (SECOND, "judged", 0, "tflop", 4.0)), "record 4", "tflop",
    ),
    "tflop of the feed end": (changed((FEED_END, "tflop", 5.5)), "record 6", "tflop"),
    "tflop of the sleep": (changed((SLEEP_LINE, "tflop", None)), "record 7", "tflop"),
    "same sum in another piece": (
        changed((SECOND, "writes", []), (SECOND, "clocks", at(2, 0, 0)),
                (SECOND, "judged", 0, "case", "assimilate"),
                (THIRD, "writes", [write(2, R3)]), (THIRD, "judged", 0, "case", "accommodate")),
        "record 4", "steps",
    ),
    "source of the move": (changed((STORE, "source", "archived")), "record 3", "source"),
    "target of the move": (changed((STORE, "target", "archived")), "record 3", "target"),
    "another move": (
        lines(arm(), FORMED, MOVED, MOVED, ADJUSTED, KNOWN, FED, SLEPT), "order",
    ),
    "no sleep": (lines(arm(), FORMED, MOVED, ADJUSTED, KNOWN, FED), "order", "sleep"),
    "no feed end": (
        lines(arm(), FORMED, MOVED, ADJUSTED, KNOWN, SLEPT | {"clocks": at(3, 13, 1)}),
        "order", "feed-end",
    ),
    "feed end before the last piece": (
        lines(arm(), FORMED, MOVED, ADJUSTED,
              feed_end(at(2, 7, 0), write(5, R1, R2)), KNOWN | {"clocks": at(3, 7, 0)}, SLEPT),
        "order",
    ),
}  # fmt: skip


@pytest.mark.parametrize("name", WRONG_AMOUNT)
def test_records_that_are_not_what_the_ledger_says(name):
    records, *words = WRONG_AMOUNT[name]
    mismatched(records, rows_of_example(), *words)


def test_an_unknown_amount_in_the_ledger():
    rows = rows_of_example()
    assert (rows[2]["call_kind"], rows[2]["tflop_est"]) == ("loglik", 1.0)
    rows[2] = rows[2] | {"tflop_est": None}
    mismatched(example(), rows, "record 4", "tflop")


def test_two_store_moves_in_another_place():
    records, rows = two_moves()
    kinds = [record["record_type"] for record in records]
    assert kinds == ["arm", "piece", "store", "piece", "store", "piece", "feed-end", "sleep"]
    moved = lines(*records[:3], records[4], records[3], *records[5:])
    mismatched(moved, rows, "order")
    swapped = copy.deepcopy(records)
    for place, source, target in ((2, "resident", "lowered"), (4, "lowered", "resident")):
        swapped[place] |= {"source": source, "target": target}
    mismatched(swapped, rows, "record 3", "source")


# --- 어느 줄에도 들지 않은 쓰기, 끝나지 않은 장부 ----------------------------------------------

LOOSE = "write row"


@pytest.mark.parametrize("steps", [1, 0])
def test_a_write_in_a_task_segment(steps):
    task = ("task", LOOK, ("write", "train", steps))
    both(example(), ledger_of(FEED, SLEEP, task[:2]))
    mismatched(example(), ledger_of(FEED, SLEEP, task), LOOSE)


def test_a_write_in_a_prep_segment():
    timer_rows = ledger_of(FEED, SLEEP)
    meter, rows, timer = recorder(MeterContext(), segment="prep")
    meter.write_step("train", steps=1)
    rows.append(timer.close())
    rows = [row | {"clock_id": "clock-0"} for row in rows]
    mismatched(example(), rows + timer_rows, LOOSE)
    both(example(), rows[1:] + timer_rows)


def test_a_write_between_two_inputs():
    rows = ledger_of(("feed", P1, ("write", "train", 1), STATE, P2, P3, *END), SLEEP)
    mismatched(example(), rows, "order", "rebuild")
    mismatched(
        example(), ledger_of(("feed", P1, STATE, P2, P3, *END), SLEEP), "order", "rebuild"
    )


def test_a_write_of_a_retraction_after_the_last_input():
    rows = ledger_of(("feed", P1, P2, P3, ("write", "train", 1), STATE, *END), SLEEP)
    mismatched(example(), rows, "order", "rebuild")
    merged = changed(
        (FEED_END, "writes", 0, "steps", 6), (FEED_END, "clocks", at(3, 8, 0)),
        (SLEEP_LINE, "clocks", at(3, 19, 1)),
    )  # fmt: skip
    mismatched(merged, rows, "record 6", "order", "rebuild")


def test_the_end_of_a_feed_segment():
    late = ledger_of(("feed", P1, P2, P3, *END, ("write", "train", 1)), SLEEP)
    mismatched(example(), late, LOOSE)
    missing = ledger_of(("feed", P1, P2, P3, *END[:2]), SLEEP)
    mismatched(example(), missing, "record 6", "order", "sleep")
    stopped = lines(arm(), FORMED, MOVED, ADJUSTED, KNOWN, SLEPT | {"clocks": at(3, 13, 1)})
    both(stopped, ledger_of(("feed", P1, P2, P3), SLEEP))


def test_a_feed_end_cannot_match_a_nonfinal_state():
    work = (("train", 2.5), ("write", "train", 1))
    rows = ledger_of(("feed", fed(R1, "o01", *work), STATE, fed(R2, "o04", *work), STATE))
    first_end = feed_end(at(1, 1, 0), tflop=0)
    final_end = feed_end(at(2, 2, 0), tflop=0)
    second = FAST_SECOND | {"writes": [fast_write(1, R2)]}
    both(lines(HOPE_NO_SLEEP, FAST_FIRST, rebuild(R1, at(1, 1, 0)), second, final_end), rows)
    mismatched(
        lines(HOPE_NO_SLEEP, FAST_FIRST, first_end, FAST_SECOND, final_end),
        rows, "record 3 (feed-end)", "order", "rebuild",
    )  # fmt: skip


def _feed_order_case(name):
    work = (("train", 2.5), ("write", "train", 1))
    first = fed(R1, "o01", *work)
    second = fed(R2, "o04", *work)
    if name == "terminal-state-after-close":
        rows = ledger_of(("feed", first, STATE))
        rows = [*rows[:-2], *rows[-2:][::-1]]
        return lines(HOPE_NO_SLEEP, FAST_FIRST), rows
    if name == "segment-before-input":
        rows = ledger_of(("feed", first))
        return lines(HOPE_NO_SLEEP, FAST_FIRST), [rows[-1], *rows[:-1]]
    if name in ("input-after-terminal-state-and-close", "input-call-before-close-state-after"):
        records = lines(
            HOPE_NO_SLEEP, FAST_FIRST, feed_end(at(1, 1, 0), tflop=0), FAST_SECOND
        )
        rows = ledger_of(("feed", first, STATE, second))
        if name == "input-after-terminal-state-and-close":
            rows = [*rows[:4], rows[-1], *rows[4:-1]]
        else:
            rows = [*rows[:6], rows[-1], *rows[6:-1]]
        return records, rows
    if name == "write-after-close":
        rows = ledger_of(("feed", first, *work))
        return lines(HOPE_NO_SLEEP, FAST_FIRST), [*rows[:3], rows[-1], *rows[3:-1]]
    raise AssertionError(name)


@pytest.mark.parametrize(
    "name",
    [
        "terminal-state-after-close",
        "segment-before-input",
        "input-after-terminal-state-and-close",
        "input-call-before-close-state-after",
        "write-after-close",
    ],
)
def test_closed_feed_order_does_not_claim_later_rows(name):
    records, rows = _feed_order_case(name)
    if name == "write-after-close":
        mismatched(records, rows, LOOSE)
    else:
        mismatched(records, rows, "closed feed segment")


def test_distinct_feed_clock_ids_keep_independent_segment_sequences():
    work = (("train", 2.5), ("write", "train", 1))
    first, second = fed(R1, "o01", *work), fed(R2, "o04", *work)
    rows = ledger_of(("feed", first, STATE), ("feed", second, STATE))
    first_segment = next(
        place for place, row in enumerate(rows)
        if row["row_type"] == "segment" and row["segment_seq"] == 1
    )
    for row in rows[first_segment + 1:]:
        row["clock_id"] = "clock-b"
        row["segment_seq"] = 1

    records = lines(
        HOPE_NO_SLEEP,
        FAST_FIRST,
        feed_end(at(1, 1, 0), tflop=0),
        FAST_SECOND,
        feed_end(at(2, 2, 0), tflop=0),
    )
    feed_segments = [row for row in rows if row["row_type"] == "segment"]
    assert [(row["clock_id"], row["segment_seq"]) for row in feed_segments] == [
        ("clock-a", 1), ("clock-b", 1),
    ]
    assert [row["call_index"] for row in rows if row["row_type"] == "call"] == [1, 2]
    both(records, rows)


def test_feed_and_sleep_can_use_the_same_segment_number_in_separate_clocks():
    rows = rows_of_example()
    for row in rows:
        if row["segment"] == "sleep":
            row.update(clock_id="clock-b", segment_seq=1)
    assert [
        (row["clock_id"], row["segment_seq"], row["segment"])
        for row in rows if row["row_type"] == "segment"
    ] == [("clock-a", 1, "feed"), ("clock-b", 1, "sleep")]
    both(example(), rows)


def test_two_rebuilds_can_end_a_feed_segment_without_feed_end():
    work = (("train", 2.5), ("write", "train", 1))
    inputs = (fed(R1, "o01", *work), fed(R2, "o04", *work), fed(R3, "o12", *work))
    rows = ledger_of(("feed", *inputs, *work, *work, STATE, *work, STATE))
    first = rebuild(R2, at(3, 5, 0), fast_write(2, R1, R3), tflop=5.0)
    second = rebuild(R1, at(3, 6, 0), fast_write(1, R3), tflop=2.5)
    prefix = (HOPE_NO_SLEEP, FAST_FIRST, FAST_SECOND, FAST_THIRD)
    both(lines(*prefix, first, second), rows)
    mismatched(lines(*prefix, first), rows, "end of the records", "rebuild")
    mismatched(lines(*prefix, first, second, rebuild(R3, at(3, 6, 0))), rows, "no more")
    swapped_first = first | {"writes": [fast_write(1, R1, R3)], "clocks": at(3, 4, 0)}
    swapped_second = second | {"writes": [fast_write(2, R3)]}
    mismatched(lines(*prefix, swapped_first, swapped_second), rows, "record 5 (rebuild)", "steps")


def test_a_write_of_another_kind():
    fed_by_sleep = ledger_of(
        ("feed", P1, P2, fed(R3, "o12", LOOK, LOOK, ("write", "sleep", 1)), *END), SLEEP
    )
    mismatched(example(), fed_by_sleep, LOOSE)
    slept_by_train = ledger_of(FEED, (*SLEEP, ("write", "train", 1)))
    mismatched(example(), slept_by_train, LOOSE)


def test_a_state_row_in_a_sleep_segment_does_not_divide_it():
    halves = ("sleep", ("sleep", 3.0), ("write", "sleep", 5), STATE, ("sleep", 4.0),
              ("write", "sleep", 6), STATE)  # fmt: skip
    both(example(), ledger_of(FEED, halves))


def test_a_row_after_its_segment_was_closed():
    rows = rows_of_example()
    [place] = [i for i, row in enumerate(rows) if row.get("steps") == 5]
    rows.append(rows.pop(place))
    mismatched(example(), rows, "record 6", "steps")


def test_a_sleep_write_after_its_segment_was_closed():
    """닫는 행 뒤로 옮긴 쓰기는 앞에 같은 구간의 행이 남아 있어도 그 Sleep의 몫이 아니다."""
    records, rows = example(), rows_of_example()
    both(records, rows)
    [place] = [i for i, row in enumerate(rows) if row.get("steps") == 11]
    assert (rows[place - 1]["row_type"], rows[place + 1]["row_type"]) == ("call", "segment")
    rows.append(rows.pop(place))
    mismatched(records, rows, "record 7", "steps")


def test_a_call_after_the_end_of_a_feed_is_not_noticed():
    """평문에 적은 한계: 투입을 끝낸 state 행 뒤의 계산은 어느 줄의 것도 아니다."""
    both(example(), ledger_of(("feed", P1, P2, P3, *END, LOOK), SLEEP))
    assert "번호 없는 state 행 뒤에 쓰기 없이 call 행만" in render()


def test_a_ledger_that_is_not_finished():
    rows = rows_of_example()
    numbered = [row for row in rows if row["row_type"] == "state" and row["input_index"]]
    numbered[1]["input_index"] = 1  # 1, 1, 3
    mismatched(example(), rows, "one state row for each input")
    rows = rows_of_example()
    [feed] = [row for row in rows if row["row_type"] == "segment" and row["segment"] == "feed"]
    feed["n_inputs"] = 4
    mismatched(example(), rows, "one state row for each input")
    mismatched(example(), [], "the ledger is empty")
    # 과제 구간은 없어도 되고 투입 구간은 있어야 한다
    mismatched(lines(arm()), ledger_of(SLEEP), "feed")


# --- 평문 -----------------------------------------------------------------------------


def test_the_plain_text():
    text = render()
    for head, count in (("기록 안의 규칙", 9), ("장부와 잇는 규칙", 7)):
        block = text[text.index(f"\n{head}") + 1 :].split("\n\n")[0].splitlines()[1:]
        assert f"{head} {count}개" in text
        assert [row.split(".")[0] for row in block] == [str(n + 1) for n in range(count)]
    for words in (
        "이 계약이 정한 것", "한계", "D-51", "D-53", "D-57", "1e-9", "빠진 것을 알지 못한다",
        "규칙 열여섯", "question 줄은 장부와 견주지 않는다", "call 행", "NOT RUN",
        "store 줄의 시계", "recursion", "벽시계", "문단의 수",
        "저장 뒤에 묻고 중단", "seq가 겹친다", "SourceLedger.received",
        "source_root_ids의 크기", "조각 수의 제곱", "쓰기가 없는 마지막 rebuild", "events.jsonl",
        "앞의 저장본으로 되돌아간 실행", "item_id와 version이 null",
        "구간 번호의 연속성", "호출 번호의 역전", "판정이 거르는 군의 step", "공고화의 부모-자식 관계",
    ):  # fmt: skip
        assert words in text
    assert "이을 기록의 종류가 아직 없다" not in text
    assert text.endswith("\n") and not text.endswith("\n\n")
    assert "|" not in text and "<" not in text


def test_the_command_prints_the_same_text_without_heavy_libraries():
    heavy = "print([n for n in ('torch', 'transformers', 'numpy') if n in sys.modules])"
    program = (
        "import runpy, sys; "
        f"runpy.run_module('fcl.model.contracts.record_checks', run_name='__main__'); {heavy}"
    )
    done = [
        subprocess.run([sys.executable, *args], cwd=ROOT, capture_output=True, check=True).stdout
        for args in (
            ["-m", "fcl.model.contracts.record_checks"],
            ["-c", program],
            ["-c", f"import sys, fcl.model.contracts.record_checks; {heavy}"],
        )
    ]
    assert done[0].decode("utf-8") == render()
    assert done[1].decode("utf-8") == render() + "[]\n"
    assert done[2] == b"[]\n"

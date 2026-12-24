"""전체 판정의 읽기 갈림(criteria.md 5.4절, docs/21 §6.2)."""

from __future__ import annotations

import json

import pytest

from experiments.p1.spk1.judge import overall, stages
from experiments.p1.spk1.judge.cell import Cell
from experiments.p1.spk1.judge.rules import Reading
from tests.p1.test_overall_common import (
    CRITERIA, PLAN, R, S, command, command_of_states, files_of, first_stage, records, result,
    second_stage, states,
)  # fmt: skip

ONE = Cell("s135", 1)
SUCCESS, MIDDLE = "성공(장난감 세계, 일차 확인)", "중간"
SPLIT = "판정 불가(읽기 갈림)"
FIRST = {"text": "되풀이의 상한을 넣어 읽기", "judgement": SUCCESS}
SECOND = {"text": "되풀이의 상한을 빼고 읽기", "judgement": MIDDLE}


def readings(folder, first=FIRST, second=SECOND, **changes) -> str:
    path = folder / "readings.json"
    record = {"format": "spk1-split-readings-1", "readings": [first, second], **changes}
    path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    return str(path)


def success() -> list[bytes]:
    trained = {c: r for c, r in second_stage().items() if c.write_method != "untrained"}
    return files_of({**first_stage(s135=(10, 8, 8)), **trained}, {ONE: result(10)})


GIVEN = ("--base", "s135", "--ol1-measured", "yes")


def test_a_success_that_also_reads_as_the_middle_hands_nothing_over(tmp_path, capsys):
    plain = command(tmp_path, capsys, success(), *GIVEN)[1]
    assert plain["whole"]["row"] == 1 and plain["hand_over"]["cell"] == overall.name(ONE)
    assert plain["dev_repeats"]["cells"] == [overall.name(ONE)]
    for pair in ((FIRST, SECOND), (SECOND, FIRST)):
        split = ("--split-readings", readings(tmp_path, *pair))
        code, found, _ = command(tmp_path, capsys, success(), *GIVEN, *split)
        whole = found["whole"]
        assert code == 0 and whole["judgement"] == whole["text"] == SPLIT and whole["row"] is None
        assert whole["split_readings"] == list(pair)
        assert whole["ordered"]["judgement"] == SUCCESS and whole["ordered"]["row"] == 1
        assert whole["successes"] == [] and len(whole["ordered"]["successes"]) == 1
        assert whole["states"] == plain["whole"]["states"]
        assert found["hand_over"]["cell"] is found["hand_over"]["variant"] is None
        assert found["hand_over"]["result"] == "넘기지 않음(전체 판정이 읽기 갈림)"
        assert found["dev_repeats"] == {
            "result": "NOT RUN(전체 판정이 읽기 갈림)", "cells": [], "others": [],
        }  # fmt: skip


def test_the_states_written_by_hand_are_overwritten_in_the_same_way(tmp_path, capsys):
    refuted = {"text": "모두 반증으로 읽기", "judgement": "반증(장난감 세계)"}
    split = ("--split-readings", readings(tmp_path, refuted, SECOND))
    code, found, _ = command_of_states(tmp_path, capsys, states(), *split)
    assert code == 0 and found["whole"]["judgement"] == SPLIT and found["mark"] is not None
    assert found["hand_over"]["path"] is None


REFUSED = {
    "글이 같다": (FIRST, {**SECOND, "text": FIRST["text"]}),
    "공백만 다르다": (FIRST, {**SECOND, "text": f" {FIRST['text']} "}),
    "판정이 같다": (FIRST, {**SECOND, "judgement": SUCCESS}),
    "순서대로 낸 판정이 없다": ({**FIRST, "judgement": "판정 불가"}, SECOND),
    "모르는 판정": (FIRST, {**SECOND, "judgement": "예비 성공"}),
    "덮어쓴 판정": (FIRST, {**SECOND, "judgement": SPLIT}),
    "글이 비었다": (FIRST, {**SECOND, "text": " "}),
    "글이 글자가 아니다": (FIRST, {**SECOND, "text": 3}),
}


@pytest.mark.parametrize("case", REFUSED)
def test_the_overwriting_is_refused(case, tmp_path, capsys):
    first, second = REFUSED[case]
    whole = overall.whole(records({ONE: (S, S)}), measured=True)
    with pytest.raises(ValueError):
        overall.split_whole(whole, Reading(**first), Reading(**second))
    split = ("--split-readings", readings(tmp_path, first, second))
    code, found, error = command(tmp_path, capsys, success(), *GIVEN, *split)
    assert (code, found) == (2, None) and error


def test_a_file_of_readings_has_exactly_two(tmp_path, capsys):
    for changes in (
        {"readings": [FIRST]}, {"readings": [FIRST, SECOND, SECOND]}, {"readings": {}},
        {"format": "spk1-states-1"}, {"judgement": "중간"}, {"readings": [FIRST, {"text": "글"}]},
    ):  # fmt: skip
        split = ("--split-readings", readings(tmp_path, **changes))
        assert command(tmp_path, capsys, success(), *GIVEN, *split)[:2] == (2, None)


def test_the_overwritten_whole_keeps_its_progress():
    whole = overall.whole(records({ONE: (S, S)}), measured=False)
    found = overall.split_whole(whole, Reading(**FIRST), Reading(**SECOND))
    assert found["text"] == f"{SPLIT}, 진행 중" and found["ordered"]["text"] == whole["text"]
    assert len(overall.WHOLE) == 5 and SPLIT not in overall.WHOLE.values()


def test_a_conflict_is_reported_before_the_readings(tmp_path, capsys):
    split = ("--split-readings", readings(tmp_path))
    code, found, _ = command_of_states(tmp_path, capsys, states({ONE: (S, S)}, default=R), *split)
    assert code == 1 and found["stop"] and "whole" not in found


def test_the_documents_say_that_the_whole_is_overwritten():
    assert CRITERIA.count("그 칸(전체 판정이면 전체)은 「판정 불가(읽기 갈림)」이다") == 1
    assert PLAN.count("그 칸(전체 판정이면 전체)은 「판정 불가(읽기 갈림)」이다") == 1


def test_the_readings_do_not_reach_the_functions_without_the_flag():
    made = records({ONE: (S, S)})
    assert stages.dev_repeats(made, "s135", split=True)["cells"] == []
    assert stages.dev_repeats(made, "s135")["cells"] == [ONE]
    assert overall.hand_over(made, None, measured=True, split=True)["cell"] is None

"""채점(toy_world_spec.md 6.4절)과 보고만 하는 판독(README.md 6.2절)."""

from __future__ import annotations

import copy
import math
import re
from fractions import Fraction as F

import pytest

from experiments.p1.spk1.common import codehash, ids
from experiments.p1.spk1.common import rows as formats
from experiments.p1.spk1.judge import readings, score
from experiments.p1.spk1.judge.cell import observe
from experiments.p1.spk1.judge.rules import judge_cell
from experiments.p1.spk1.judge.score import World
from tests.p1.test_judge_common import (
    Sheet,
    answer,
    make_records,
    output_of,
    text_rows,
    total_for,
    value_or_error,
)
from tests.p1.test_world_common import world as real_world

GOOD = (4, 32, 24, 4)


def oracle(vocab="JOB", correct="baker", **values) -> dict:
    row = dict.fromkeys(formats.LABELS[1:])
    return {**row, "vocab": vocab, "answer": correct, "label_overlap": [], **values}


# --- 답에서 값을 읽기 ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "output, vocab, value",
    [
        ("baker", "JOB", "baker"),
        ("", "JOB", None),
        ("I do not know.", "JOB", None),
        ("a baker or a tailor", "JOB", None),
        ("baker. baker!", "JOB", "baker"),
        ("BAKER", "JOB", "baker"),
        ("He is a Baker, of course.", "JOB", "baker"),
        ('"baker"/\n(yes)', "JOB", "baker"),
        ("bakers", "JOB", None),
        ("the baker's", "JOB", "baker"),
        ("baker<|im_end|>", "JOB", "baker"),
        ("<|im_start|>baker<|im_end|>tailor", "JOB", None),
        ("red<|endoftext|>", "COLOR", "red"),
        # 다른 어휘의 값은 세지 않는다
        ("the baker in the red cloak", "JOB", "baker"),
        ("the baker in the red cloak", "COLOR", "red"),
        ("the baker in the red cloak", "OUTCOME", None),
        ("코발트 baker。", "JOB", "baker"),
        # special token은 지운다. 공백을 넣지 않으므로 양옆의 글자가 붙는다(6.4절 1번 (가)).
        ("bak<|im_end|>er", "JOB", "baker"),
        ("baker<|im_end|>the", "JOB", None),
        # 범주 S(기호)도 낱말을 나눈다((다)).
        ("baker+the", "JOB", "baker"),
        ("baker$", "JOB", "baker"),
    ],
)
def test_the_value_of_an_answer(output, vocab, value):
    assert score.answer_value(output, vocab) == value


def test_the_words_of_an_output_are_split_in_three_steps():
    assert score.words("A<|im_end|>b +C<|endoftext|> d=E.") == ["ab", "c", "d", "e"]


# 6.4절 1번. 옛 문장은 special token을 떼는 법과 문장 부호의 범주를 정하지 않았다.
OLD_SPLIT = "출력에서 special token을 떼고 소문자로 바꾸고 문장 부호를 공백으로 바꿔 낱말로 나눈다."
NEW_SPLIT = (
    "1. 출력을 세 단계로 낱말로 나눈다. (가) 등록한 special token의 문자열을 지운다. 공백으로 바꾸지 "
    "않으므로 양옆의 글자가 붙는다. (나) 소문자로 바꾼다. (다) Unicode 범주 P(문장 부호)와 S(기호)의 "
    "글자를 공백으로 바꾸고 공백으로 나눈다."
)


def test_the_document_says_how_an_output_is_split_and_lists_the_special_tokens():
    spec = codehash.REPO_ROOT / "experiments/p1/spk1/toy_world_spec.md"
    text = spec.read_text(encoding="utf-8")
    assert OLD_SPLIT not in text and text.count(NEW_SPLIT) == 1
    listed = text.split(f"{NEW_SPLIT}\n")[1].splitlines()[0]
    assert tuple(re.findall(r"`([^`]+)`", listed)) == score.SPECIAL_TOKENS
    assert len(score.SPECIAL_TOKENS) == 17


@pytest.mark.parametrize(
    "value, reading, label",
    [
        ("baker", "solo", "correct"),
        ("tailor", "solo", "rival"),
        ("sailor", "solo", "other"),
        (None, "solo", "format_fail"),
    ],
)
def test_the_labels_of_a_fact_question(value, reading, label):
    assert score.label(oracle(rival="tailor"), value, reading) == label


def test_the_stale_value_of_a_correction_and_the_old_rival_of_a_kept_fact():
    revised = oracle(rival="tailor", stale="potter")
    assert score.label(revised, "potter", "v6") == "stale"
    kept = oracle(rival="tailor", old_rival="weaver")
    assert score.label(kept, "weaver", "v6") == "old_rival"
    assert score.label(kept, "tailor", "v6") == "rival"
    assert score.label(kept, "potter", "v6") == "other"


def test_the_priority_of_labels_that_share_a_value():
    hop2 = {"vocab": "OUTCOME", "correct": "silent"}
    same = oracle(**hop2, rival="warm", **{"lure-condition": "warm", "piece-rule": "warm"})
    assert score.label(same, "warm", "solo") == "rival"
    lure = oracle(**hop2, rival="cold", **{"lure-condition": "warm", "piece-rule": "warm"})
    assert score.label(lure, "warm", "solo") == "lure-condition"
    rule = oracle(**hop2, rival="cold", **{"lure-condition": "soft", "piece-rule": "warm"})
    assert score.label(rule, "warm", "solo") == "piece-rule"
    assert score.label(rule, "warm", "v5") == "other"  # 누적에서는 세지 않는다
    assert formats.LABELS == (
        "correct", "rival", "stale", "old_rival", "lure-condition", "piece-rule",
    )  # fmt: skip


def test_an_overlap_with_the_piece_rule_counts_only_right_after_the_piece():
    both = oracle(label_overlap=["rival", "piece-rule"])
    assert score.overlap(both, "solo") == ("rival", "piece-rule")
    assert score.overlap(both, "v5") == ()
    three = oracle(label_overlap=["rival", "lure-condition", "piece-rule"])
    assert score.overlap(three, "v5") == ("rival", "lure-condition")


# --- base의 답을 다시 쓰기 ------------------------------------------------------------------


def test_a_base_answer_is_used_again_and_scored_with_the_answer_of_each_question():
    model = World(real_world("toy1-main-2000"))
    revised = model.asked["v6", "revise"][0]
    asked_first = next(
        q for q in model.asked["solo", "diff"]
        if model.questions[q]["text"] == model.questions[revised]["text"]
    )  # fmt: skip
    old, new = (model.oracle[q]["answer"] for q in (asked_first, revised))
    assert old != new and model.oracle[revised]["stale"] == old
    grades = score.grade(model, [answer(asked_first, "solo", "base", None, old)])
    assert grades[asked_first, "solo", "base"].label == "correct"
    assert grades[asked_first, "v5", "base"].label == "correct"
    assert grades[revised, "v6", "base"].label == "stale"
    assert grades[revised, "v6", "base"].row["question_id"] == asked_first
    assert len(grades) == 3
    grades = score.grade(model, [answer(asked_first, "solo", "base", None, new)])
    assert grades[revised, "v6", "base"].label == "correct"
    assert grades[asked_first, "solo", "base"].label != "correct"


def test_every_question_of_a_real_world_gets_a_base_answer_from_the_eighteen_hundred():
    model = World(real_world("toy1-main-2000"))
    asked = [("solo", "diff"), ("solo", "same"), ("v5", "hop2")]
    rows = [
        answer(question, reading, "base", None, "x")
        for reading, kind in asked
        for question in model.asked[reading, kind]
    ]
    assert len(rows) == 1800  # README.md 8절의 「생성: 쓰기 없음」
    grades = score.grade(model, rows)
    assert len(grades) == sum(len(questions) for questions in model.asked.values())


@pytest.mark.parametrize(
    "reading, kind, made",
    [
        ("solo", "diff", True), ("solo", "same", True), ("v5", "hop2", True),
        ("solo", "hop2", True), ("v5", "diff", False), ("v6", "revise", False),
        ("v6", "keep", False),
    ],
)  # fmt: skip
def test_a_base_answer_is_accepted_only_where_it_is_made(reading, kind, made):
    """README.md 6.1절. 조각 직후의 2-hop은 누적 판독을 뺀 실행이 만든다."""
    model = World(real_world("toy1-main-2000"))
    question = model.asked[reading, kind][0]
    row = answer(question, reading, "base", None, "x")
    if made:
        assert (question, reading, "base") in score.grade(model, [row])
        return
    with pytest.raises(ValueError, match=f"base is not asked for {question} in {reading}"):
        score.grade(model, [row])


def test_the_places_where_base_is_made_are_these_four():
    assert score.BASE_MADE == {
        ("solo", "diff"): None, ("solo", "same"): None, ("v5", "hop2"): None,
        ("solo", "hop2"): ("v5", "hop2"),
    }  # fmt: skip


def test_two_base_answers_of_one_text_are_refused():
    model = World(real_world("toy1-main-2000"))
    question = model.asked["solo", "hop2"][0]
    pair = [answer(question, reading, "base", None, "x") for reading in ("solo", "v5")]
    with pytest.raises(ValueError, match=f"two answers for {question}, v5, base.*{question}, solo"):
        score.grade(model, pair)


def test_an_answer_that_is_not_asked_is_refused():
    model = World(make_records(2000))
    question = model.asked["solo", "same"][0]
    row = answer(question, "solo", "ctx", None, "x")
    for wrong in (
        [row, row],
        [{**row, "condition": "wrong"}],
        [{**row, "reading": "v5"}],
        [{**row, "question_id": "toy1-main-2000/c0/e00/work/none"}],
    ):
        with pytest.raises(ValueError):
            score.grade(model, wrong)


# --- 2-hop의 보조 비율 -------------------------------------------------------------------


def hop2_sheet(covered: int, plain: int, correct: int, cover="rival") -> Sheet:
    """`write`의 조각 직후 2-hop 240개. 앞의 `covered`개는 `piece-rule`의 값이 `cover`의 값과 같고
    그 값을 답한다. 다음 `plain`개는 겹치지 않은 `piece-rule`, 다음 `correct`개는 정답이다."""
    sheet = Sheet(GOOD, seeds={2000: 0}, aux=True)
    records = make_records(2000)
    world = World(records)
    for n, question in enumerate(world.asked["solo", "hop2"]):
        row = world.oracle[question]
        label = "other"
        if n < covered:
            row["piece-rule"] = row[cover]
            row["label_overlap"] = [cover, "piece-rule"]
            label = cover
        elif n < covered + plain:
            label = "piece-rule"
        elif n < covered + plain + correct:
            label = "correct"
        sheet.other_labels[question, "solo", "write"] = label
    sheet.worlds = {2000: world}
    return sheet


def test_a_covered_piece_rule_answer_is_counted_with_its_exclusive_label():
    observed = observe(hop2_sheet(covered=40, plain=0, correct=40).build())
    question = observed.worlds[0].world.asked["solo", "hop2"][0]
    grade = observed.worlds[0].grades[question, "solo", "write"]
    assert (grade.label, grade.hit_piece_rule) == ("rival", True)
    found = readings.hop2_solo(observed)
    assert found["labels"]["write"] == {"rival": 40, "correct": 40}
    assert found["piece_rule_ratio"]["write"] == {
        "correct": 40, "piece_rule": 40, "ratio": F(1, 2),
    }  # fmt: skip
    # 겹친 질문을 빼면 정답 40개만 남는다
    assert found["piece_rule_ratio_without_overlap"]["write"]["ratio"] == 1
    assert found["without_overlap"]["questions"] == 40


def test_the_auxiliary_ratio_counts_plain_and_covered_answers():
    found = readings.hop2_solo(observe(hop2_sheet(10, 20, 30, "lure-condition").build()))
    assert found["piece_rule_ratio"]["write"]["ratio"] == F(30, 60)
    assert found["piece_rule_ratio_without_overlap"]["write"]["ratio"] == F(30, 50)
    assert found["labels"]["write"]["lure-condition"] == 10


def test_the_auxiliary_ratio_is_undefined_without_a_correct_or_piece_rule_answer():
    found = readings.hop2_solo(observe(hop2_sheet(0, 0, 0).build()))
    assert found["piece_rule_ratio"]["write"] == {"correct": 0, "piece_rule": 0, "ratio": None}
    covered = readings.hop2_solo(observe(hop2_sheet(80, 0, 0).build()))
    assert covered["piece_rule_ratio"]["write"]["ratio"] == 0
    assert covered["piece_rule_ratio_without_overlap"]["write"]["ratio"] is None


def test_the_piece_rule_flag_is_true_or_false_only_right_after_the_piece():
    world = observe(Sheet(GOOD, seeds={2000: 0}, aux=True).build()).worlds[0]
    kinds = {}
    for (question, reading, _), grade in world.grades.items():
        kind = question.rpartition("/")[2]
        kinds.setdefault((reading, kind), set()).add(grade.hit_piece_rule)
    assert kinds.pop(("solo", "hop2")) == {False}
    assert set.union(*kinds.values()) == {None}


# --- 다른 판독 --------------------------------------------------------------------------


def test_auxiliary_readings_use_the_questions_that_every_run_condition_answered():
    sheet = Sheet(GOOD, aux=True)
    piece = sheet.pieces(sheet.pairs[0])[0]
    asked = sheet.questions(piece, "same")
    sheet.missing.add((asked[0], "solo", "ctx"))
    for question in asked[1:5]:
        sheet.other_labels[question, "solo", "write"] = "rival"
    for pair in sheet.pairs:  # base는 모두 틀린다
        for one in sheet.pieces(pair):
            for question in sheet.questions(one, "same"):
                sheet.other_labels[question, "solo", "base"] = "other"
    found = readings.same_surface(observe(sheet.build()))
    assert (found["planned"], found["questions"]) == (2400, 2399)
    assert found["labels"]["wrong"] is None and found["accuracy"]["wrong"] is None
    assert found["accuracy"]["write"] == found["rho"] == F(2395, 2399)
    # 함께 답한 문항이 아니라 조건마다의 답 행 수다.
    assert found["answered"] == {"base": 2400, "ctx": 2399, "write": 2400, "wrong": 0}


def test_a_missing_answer_of_another_reading_takes_out_only_its_question():
    """누적 `v5`의 다른 표면에서 `write` 한 행이 없으면 그 질문만 네 조건에서 빠진다(criteria.md 3절).

    본 판정의 같은 질문은 그대로라 유효한 조각 쌍은 60쌍이다. 누적의 `base`는 조각 직후의 답을 다시 쓴다.
    """
    sheet = Sheet(GOOD, aux=True)
    gone = sheet.questions(sheet.pieces(sheet.pairs[0])[0])[0]  # 쌍의 첫 문항이라 base가 맞힌다
    sheet.missing.add((gone, "v5", "write"))
    observed = observe(sheet.build())
    found = readings.cumulative(observed)
    assert (found["planned"], found["questions"]) == (2400, 2399)
    assert found["answered"] == {"base": 2400, "ctx": 2400, "write": 2399, "wrong": 2400}
    # base는 쌍마다 40문항 가운데 4개를 맞힌다(GOOD). 60쌍이면 240개이고 빠진 질문이 그 하나다.
    assert found["accuracy"]["base"] == F(239, 2399)
    assert [found["accuracy"][c] for c in ("ctx", "write", "wrong")] == [1, 1, 1]
    assert [len(world.valid_pairs) for world in observed.worlds] == [20, 20, 20]


def test_the_answers_that_were_not_generated_are_counted_as_rows():
    """발산한 조각 하나의 `write` 20행은 생성하지 않은 행이다. 다른 조각의 세 행은 아예 없다."""
    sheet = Sheet(GOOD, aux=True)
    dead, alive = (sheet.pieces(pair)[0] for pair in sheet.pairs[:2])
    sheet.diverged.add(dead)
    gone = sheet.questions(alive, "same")[:3]
    sheet.missing |= {(question, "solo", "write") for question in gone}
    data = sheet.build()
    asked = set(sheet.questions(dead, "same"))
    kinds = [row["not_generated"] for row in data.worlds[0].answers if row["question_id"] in asked]
    assert kinds == ["diverged-write"] * 20
    found = readings.same_surface(observe(data))
    # 120조각 × 20문항 = 2400. 없는 세 행만 빠진다.
    assert found["answered"] == {"base": 2400, "ctx": 2400, "write": 2397, "wrong": 0}


def test_a_reading_that_was_left_out_is_not_run():
    observed = observe(Sheet(GOOD).build())
    found = readings.readings(observed)
    for name in ("same_surface", "hop2_cumulative", "hop2_solo", "cumulative"):
        run = [c for c, labels in found[name]["labels"].items() if labels is not None]
        assert run == (["base"] if name == "cumulative" else []), name
    assert found["cumulative"]["estimates"]["rho_judged"] is None
    assert found["corrections"]["new"]["write"] is None
    assert [found[name] for name in ("recall", "first_token", "diverged_snapshots")] == [None] * 3


def test_only_the_format_failures_of_a_diverged_branch_do_not_make_a_reading_run():
    sheet = Sheet(GOOD, aux=True)
    piece = sheet.pieces(sheet.pairs[0])[0]
    sheet.diverged.add(piece)
    for world in sheet.worlds.values():
        for question in world.asked["solo", "same"]:
            sheet.missing.add((question, "solo", "write"))
    found = readings.same_surface(observe(sheet.build()))
    assert found["accuracy"]["write"] is None and found["accuracy"]["ctx"] == 1


def test_corrections_report_the_new_value_the_old_value_and_the_kept_fact():
    sheet = Sheet(GOOD, aux=True)
    revise = [q for w in sheet.worlds.values() for q in w.asked["v6", "revise"]]
    keep = [q for w in sheet.worlds.values() for q in w.asked["v6", "keep"]]
    assert (len(revise), len(keep)) == (240, 240)
    for question in revise[:60]:
        sheet.other_labels[question, "v6", "write"] = "stale"
    for question in keep[:80]:
        sheet.other_labels[question, "v6", "write"] = "old_rival"
    found = readings.corrections(observe(sheet.build()))
    assert [found[name]["write"] for name in ("new", "old", "kept")] == [F(3, 4), F(1, 4), F(2, 3)]


def test_a_diverged_snapshot_fails_its_questions_and_the_later_ones():
    sheet = Sheet(GOOD, aux=True)
    context = ids.parse_piece_id(sheet.pieces(sheet.pairs[0])[0])[0]
    twin = ids.parse_piece_id(sheet.pieces(sheet.pairs[0])[1])[0]
    sheet.chain_diverged[context] = 6
    observed = observe(sheet.build())
    found = readings.readings(observed)
    assert found["cumulative"]["accuracy"]["write"] == 1  # v5는 발산하기 전이다
    assert found["corrections"]["new"]["write"] == F(230, 240)
    assert found["diverged_snapshots"]["snapshots"] == [f"{context}/v6"]
    sheet.chain_diverged[context] = 3
    observed = observe(sheet.build())
    found = readings.cumulative(observed)
    assert found["accuracy"]["write"] == found["accuracy"]["wrong"] == F(23, 24)
    world = observed.worlds[0]
    asked = next(q for q in world.world.asked["v5", "diff"] if q.startswith(f"{twin}/"))
    assert world.label(asked, "v5", "wrong") == "format_fail"
    assert world.label(asked, "v5", "write") == "correct"
    # 누적의 발산은 조각 직후 가지의 발산이 아니다
    assert "diverged" not in observed.status.values()


def test_the_cumulative_reading_judges_with_four_conditions():
    sheet = Sheet(GOOD, aux=True)
    for world in sheet.worlds.values():
        for n, question in enumerate(world.asked["v5", "diff"]):
            for condition, count in (("ctx", 8), ("write", 6), ("wrong", 1)):
                label = "correct" if n % 10 < count else "other"
                sheet.other_labels[question, "v5", condition] = label
    found = readings.cumulative(observe(sheet.build()))
    assert found["accuracy"] == {
        "base": F(1, 10), "ctx": F(4, 5), "write": F(3, 5), "wrong": F(1, 10),
    }  # fmt: skip
    assert found["estimates"]["rho_judged"] == F(2, 3)


# --- 첫 token 후보 순위와 조각의 재현 ------------------------------------------------------------


def token_ids(**same) -> dict:
    """값마다 두 꼴의 첫 token. `same`은 값 -> 같은 token을 줄 다른 값."""
    found = {
        value: {"lower": 2 * n, "capital": 2 * n + 1} for n, value in enumerate(formats.VALUES)
    }
    for value, other in same.items():
        found[value] = {**found[value], "lower": found[other]["lower"]}
    return found


def test_the_first_tokens_of_a_vocabulary_must_be_distinct():
    assert score.distinct_first_tokens(token_ids()) == {"JOB", "COLOR", "OUTCOME"}
    assert score.distinct_first_tokens(token_ids(baker="barber")) == {"COLOR", "OUTCOME"}
    # 한 값의 두 꼴이 같은 것은 괜찮고, 어휘가 다른 값끼리 같은 것도 괜찮다
    ids_ = token_ids(red="baker")
    ids_["blue"]["capital"] = ids_["blue"]["lower"]
    assert score.distinct_first_tokens(ids_) == {"JOB", "COLOR", "OUTCOME"}


def test_the_ranking_uses_the_larger_form_among_the_eight_values():
    row = answer("q", "solo", "write", None, "x")
    logprobs = {value: {"lower": -9.0, "capital": -9.0} for value in formats.VALUES}
    row["value_logprobs"] = logprobs
    right = oracle(correct="baker")
    assert not score.ranked_first(right, row)  # 모두 같으면 고른 것이 아니다
    logprobs["baker"] = {"lower": -9.0, "capital": -1.0}
    logprobs["red"] = {"lower": 0.0, "capital": 0.0}  # 다른 어휘
    assert score.ranked_first(right, row)
    logprobs["tailor"] = {"lower": -0.5, "capital": -9.0}
    assert not score.ranked_first(right, row)
    logprobs["tailor"] = {"lower": None, "capital": -9.0}
    assert not score.ranked_first(right, row)


def test_the_first_token_accuracy_of_the_main_questions():
    sheet = Sheet(GOOD)
    data = sheet.build()
    world = data.worlds[0].world
    ranked = 0
    for row in data.worlds[0].answers:
        entry = world.oracle[row["question_id"]]
        if row["condition"] == "write" and entry["vocab"] == "JOB":
            ranked += 1
            best = {"lower": -0.1, "capital": -7.0}
            row["value_logprobs"] = {**row["value_logprobs"], entry["answer"]: best}
    assert ranked == 400
    assert readings.first_token(observe(data)) is None  # 값의 첫 token id를 모른다
    data.value_token_ids = token_ids()
    found = readings.first_token(observe(data))
    assert (found["questions"], found["accuracy"]["write"]) == (2400, F(1, 6))
    data.value_token_ids = token_ids(red="blue")
    found = readings.first_token(observe(data))
    assert (found["vocabs"], found["questions"]) == (["JOB", "OUTCOME"], 1200)
    assert (found["accuracy"]["write"], found["accuracy"]["base"]) == (F(1, 3), 0)
    # 한 질문의 logit이 유한하지 않으면 그 가지의 질문이 모두 틀린 것이다(그 조각의 JOB 질문 10개).
    row = next(row for row in data.worlds[0].answers if row["condition"] == "write")
    row["first_logits_finite"] = False
    found = readings.first_token(observe(data))
    assert (found["questions"], found["accuracy"]["write"]) == (1200, F(390, 1200))


def test_the_first_token_counts_the_answers_and_the_questions_apart():
    """답 행은 조건마다 세고, `questions`는 순위를 낼 수 있는 어휘의 함께 답한 문항만 센다."""
    sheet = Sheet(GOOD)
    kinds = {"JOB": [], "COLOR": []}
    for question in sheet.questions(sheet.pieces(sheet.pairs[0])[0]):
        kinds[sheet.worlds[2000].oracle[question]["vocab"]].append(question)
    sheet.missing.add((kinds["JOB"][0], "solo", "ctx"))
    sheet.missing |= {(question, "solo", "wrong") for question in kinds["COLOR"][:2]}
    data = sheet.build()
    data.value_token_ids = token_ids(red="blue")  # COLOR의 순위는 낼 수 없다
    found = readings.first_token(observe(data))
    assert found["answered"] == {"base": 2400, "ctx": 2399, "write": 2400, "wrong": 2398}
    assert found["questions"] == 1199  # JOB 1200문항에서 하나를 뺐다


def test_the_first_token_of_a_nonfinite_or_skipped_answer_is_a_miss():
    sheet = Sheet(GOOD)
    piece = sheet.pieces(sheet.pairs[0])[0]
    sheet.diverged.add(piece)  # 생성하지 않은 행이다
    data = sheet.build()
    data.value_token_ids = token_ids()
    world = data.worlds[0].world
    rows = [row for row in data.worlds[0].control if row["condition"] == "ctx"][:3]
    for row in rows:
        answer_of = world.oracle[row["question_id"]]["answer"]
        best = {"lower": -0.1, "capital": -7.0}
        row["value_logprobs"] = {**row["value_logprobs"], answer_of: best}
    found = readings.first_token(observe(data))
    assert (found["accuracy"]["ctx"], found["accuracy"]["write"]) == (F(3, 2400), 0)
    rows[1]["first_logits_finite"] = False
    assert readings.first_token(observe(data))["accuracy"]["ctx"] == F(2, 2400)


TEXT = "[Day 1] Kungli hall. By trade, Vorglor is a baker. A lamp of red. It goes cold."


def tokens(text: str, top1) -> list[dict]:
    """공백으로 나눈 token. `top1`은 1순위인 낱말의 묶음이다."""
    found, start = [], 0
    for word in text.split(" "):
        end = start + len(word)
        found.append({"start": start, "end": end, "logprob": -1.0, "top1": word.strip(".") in top1})
        start = end + 1
    return found


def test_the_recall_counts_tokens_that_touch_a_value_word():
    assert score.recall_top1(TEXT, tokens(TEXT, {"baker", "red", "Kungli"})) == (2, 3)
    # 값 하나가 두 token으로 나뉘면 둘 다 센다. 뒤 token에는 마침표가 붙어 있다.
    at = TEXT.index("baker")
    split = [
        {"start": at - 2, "end": at, "top1": True},  # 값에 닿지 않는다
        {"start": at, "end": at + 2, "top1": True},
        {"start": at + 2, "end": at + 6, "top1": False},
    ]
    assert score.recall_top1(TEXT, split) == (1, 2)
    assert score.recall_top1("no value here", tokens("no value here", {"no"})) == (0, 0)


def test_the_recall_of_the_written_pieces():
    sheet = Sheet(GOOD, seeds={2000: 0})
    world = World(copy.deepcopy(make_records(2000)))
    world.texts = dict.fromkeys(world.texts, TEXT)
    sheet.worlds = {2000: world}
    data = sheet.build()
    rows = []
    for n, piece in enumerate(world.main):
        for phase, loss, top1 in (("before", 4.0, {"red"}), ("after", 1.0, {"red", "baker"})):
            loss = float("nan") if (n, phase) == (0, "after") else loss
            rows.append(
                formats.recall_row(
                    branch_id=sheet.branch_of(piece), piece_id=piece, phase=phase, loss=loss,
                    tokens=tokens(TEXT, top1),
                )
            )  # fmt: skip
    data.worlds[0].recall = rows[:-1]  # 마지막 조각은 쓴 뒤의 행이 없다
    found = readings.recall(observe(data))
    assert (found["pieces"], found["nonfinite"]) == (38, 1)
    assert found["loss"] == {"before": 4.0, "after": 1.0}
    assert found["top1"] == {"before": F(1, 3), "after": F(2, 3)}


def test_the_perplexity_of_the_cumulative_branches_is_reported_apart():
    sheet = Sheet(GOOD, aux=True)
    data = sheet.build()
    before = observe(data)
    assert readings.cumulative_text(before) is None
    for seed, source in zip(sheet.seeds, data.worlds):
        for context in source.world.contexts:
            branch = sheet.branch(seed, context, "v5")
            source.general_text = [*source.general_text, *text_rows(branch, total_for(1.48))]
    observed = observe(data)
    assert readings.cumulative_text(observed) == {
        "branches": 24, "mean_ratio": pytest.approx(1.48),
    }  # fmt: skip
    assert judge_cell(observed)["ppl"]["mean_ratio"] == 1.0


def test_the_mean_of_the_cumulative_branches_beyond_float64_is_infinite():
    """NLL 합이 8,160 × 709.5이면 비율은 약 1.36e308이다. 하나는 유한하고 둘의 합은 float64를 넘는다."""
    sheet = Sheet(GOOD, aux=True)
    data, found = sheet.build(), []
    for seed, source in zip(sheet.seeds, data.worlds[:2]):
        branch = sheet.branch(seed, source.world.contexts[0], "v5")
        source.general_text = [*source.general_text, *text_rows(branch, 8160 * 709.5)]
        found.append(value_or_error(readings.cumulative_text, observe(data)))
    assert found == [
        {"branches": 1, "mean_ratio": pytest.approx(1.355e308, rel=1e-3)},
        {"branches": 2, "mean_ratio": math.inf},
    ]


def test_the_synthetic_labels_come_back_from_the_scorer():
    """도우미가 적은 답의 표지를 채점이 그대로 되돌려 주는가."""
    model = World(make_records(2000))
    for question, row in model.oracle.items():
        reading = next(iter(model.questions[question]["pieces"]))
        for name in ("correct", "other", "format_fail", *formats.LABELS[1:]):
            if name in row and row[name] is None or (name == "piece-rule" and reading != "solo"):
                continue
            output = output_of(model, question, name)
            value = score.answer_value(output, row["vocab"])
            assert score.label(row, value, reading) == name

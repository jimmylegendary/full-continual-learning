"""점검(toy_world_spec.md 7절): 만든 세계는 통과하고, 일부러 깨뜨린 세계는 걸린다."""

from __future__ import annotations

import dataclasses
import re
from collections import Counter

import pytest

from experiments.p1.spk1.common import ids
from experiments.p1.spk1.common.rows import VOCABS
from experiments.p1.spk1.toy_world import bank, checks, names
from tests.p1.test_world_common import (
    CAL,
    MAIN,
    WORLDS,
    by_id,
    encoders,
    parts,
    render,
    run,
    section,
    table,
    world,
)

MAINS = WORLDS[:3]


def check(name: str, records: dict) -> dict:
    return run(records)["checks"][name]


def check_only(function, records: dict) -> dict:
    """다른 점검은 읽지 못할 만큼 깨진 파일에 점검 하나만 돌린다."""
    return function(checks.World(records))


# --- 만든 세계 ----------------------------------------------------------------------


@pytest.mark.parametrize("world_id", WORLDS)
def test_the_worlds_pass_every_check(world_id):
    result = run(world(world_id))
    found = result["checks"]
    listed = {re.match(r"CK-\w+", row[0]).group() for row in table(section("## 7. "), "점검")}
    assert set(found) == listed and len(listed) == 13
    assert [name for name, c in found.items() if c["passed"] is False] == []
    assert result["passed"] and result["runnable"]

    exact = {k: v["exact"] for k, v in found["CK-1"]["expected_accuracy"].items()}
    assert exact == {"diff/solo": "1/2", "diff/v5": "1/2", "hop2/solo": "0/1", "hop2/v5": "0/1"}
    assert found["CK-1b"]["expected_accuracy"]["hop2/solo"]["exact"] == "1/2"
    assert found["CK-1b"]["expected_accuracy"]["hop2/v5"]["value"] <= 0.2
    assert found["CK-2"]["accuracy"]["diff/solo"]["exact"] == "1/2"
    assert found["CK-3"]["expected_accuracy"]["diff/solo"]["value"] <= 0.25
    assert set(found["CK-4"]["accuracy"]) == {
        "diff/work", "diff/house", "diff/cloak", "diff/lamp", "hop2",
    }  # fmt: skip
    assert all(x["value"] <= 0.2 for x in found["CK-4"]["accuracy"].values())
    assert found["CK-5"]["piece_and_question"] == found["CK-5"]["main_and_cal_same_kind"] == 0
    assert found["CK-10"]["in_bank"] == found["CK-10"]["in_text"] == 0
    features = found["CK-12"]["accuracy_of_the_best_rule"]
    assert set(features) == {"name_length", "name_order", "sentence_order", "person_number"}
    if world_id == CAL:
        assert found["CK-12"]["passed"] is None and found["CK-12"]["questions"] == 200
        assert found["CK-8"]["outside_the_bucket"] is None
    else:
        assert found["CK-12"]["passed"] is True and found["CK-12"]["questions"] == 800
        assert all(x["value"] <= 0.3 for x in features.values())
        half = {"1": 20, "2": 20}
        assert found["CK-11"]["pieces_by_template"] == dict.fromkeys(ids.RELATIONS, half)


def test_the_worlds_share_no_names_and_no_rule_tables():
    for one in WORLDS:
        for other in WORLDS:
            if one != other:
                found = checks.between(world(one), world(other))
                assert found["passed"] and found["rule_tables_must_differ"]
                assert found["shared_names"] == 0 and found["shared_rule_tables"] == []
                assert set(found["names_with_a_shared_first_token"]) == {"s135", "s360"}


def test_shared_names_and_shared_rule_tables_between_worlds_are_found():
    one, other = world(MAIN), world("toy1-main-2001")
    name = one["world.json"]["contexts"][f"{MAIN}/c0"]["place"]
    other["world.json"]["contexts"]["toy1-main-2001/c3"]["people"][4] = name
    found = checks.between(one, other)
    assert not found["passed"] and found["shared_names"] == 1 and found["examples"] == [name]

    other = world("toy1-main-2001")
    other["world.json"]["rule_tables"]["B"] = one["world.json"]["rule_tables"]["A"]
    found = checks.between(one, other)
    assert not found["passed"] and found["shared_rule_tables"] == [["A", "B"]]


def test_label_overlap_counts():
    records = world()
    result = run(records)["label_overlaps"]
    hop2 = [r for r in records["oracle.jsonl"] if r["question_id"].endswith("/hop2")]
    questions = by_id(records, "questions.jsonl")
    solo = [r for r in hop2 if "solo" in questions[r["question_id"]]["pieces"]]
    assert result["hop2"]["solo"]["questions"] == sum(bool(r["label_overlap"]) for r in solo) > 0
    both = sum({"rival", "lure-condition"} <= set(r["label_overlap"]) for r in hop2)
    assert result["hop2"]["v5"] == {"questions": both, "by_labels": {"rival+lure-condition": both}}
    assert any("piece-rule" in r["label_overlap"] for r in solo)
    assert all(result[k][r]["questions"] == 0 for k in result if k != "hop2" for r in result[k])


# --- 깨뜨린 세계: CK-1 ~ CK-4 --------------------------------------------------------------


def with_facts(change) -> dict:
    """모든 사람의 사실을 `change(사실)`로 고친 세계."""
    drawn = parts()
    for people in drawn.design.facts:
        for facts in people:
            change(facts)
    return render(MAIN, drawn)


def test_ck1_and_ck2_catch_a_person_whose_two_values_are_the_same():
    records = with_facts(lambda facts: facts.update(lamp=facts["cloak"]))
    assert not check("CK-1", records)["passed"]
    assert not check("CK-2", records)["passed"]


def test_ck1_catches_an_outcome_next_to_a_name():
    records = world()
    row = next(r for r in records["questions.jsonl"] if "solo" in r["pieces"]
               and r["question_id"].endswith("/hop2"))  # fmt: skip
    asked = ids.parse_question_id(row["question_id"])
    name = records["world.json"]["contexts"][asked.context]["people"][asked.person]
    answer = by_id(records, "oracle.jsonl")[row["question_id"]]["answer"]
    by_id(records, "pieces.jsonl")[row["pieces"]["solo"][0]]["text"] += (
        f" When {name} strikes it, the bell goes {answer}."
    )
    found = check("CK-1", records)
    assert not found["passed"] and found["expected_accuracy"]["hop2/solo"]["value"] > 0
    assert check("CK-7", records)["violations"]["text"] == 1


def test_ck1b_catches_a_third_rule_in_a_piece_and_a_common_outcome():
    records = world()
    row = by_id(records, "pieces.jsonl")[f"{MAIN}/c0/p1"]
    place = records["world.json"]["contexts"][f"{MAIN}/c0"]["place"]
    outcome = next(v for v in VOCABS["OUTCOME"] if v not in row["text"])
    row["text"] += f" At {place} hall, a bell struck by a baker goes {outcome}."
    assert check("CK-1b", records)["expected_accuracy"]["hop2/solo"]["exact"] != "1/2"
    assert not check("CK-1b", records)["passed"]

    records = world()
    for row in records["pieces.jsonl"]:  # 조각마다 두 결과가 다르지만 context에서는 둘뿐이다
        two = iter(("warm", "cold"))
        row["text"] = re.sub("|".join(VOCABS["OUTCOME"]), lambda _: next(two), row["text"])
    for row in records["oracle.jsonl"]:
        if row["vocab"] == "OUTCOME":
            row["answer"] = "warm"
    found = check("CK-1b", records)
    exact = {name: share["exact"] for name, share in found["expected_accuracy"].items()}
    assert exact == {"hop2/solo": "1/2", "hop2/v5": "1/2"} and not found["passed"]


def test_ck3_and_ck4_catch_a_common_value():
    records = with_facts(lambda facts: facts.update(cloak="red", lamp="red"))
    assert not check("CK-3", records)["passed"]
    found = check("CK-4", records)
    assert not found["passed"] and found["accuracy"]["diff/cloak"]["exact"] == "1/1"


# --- CK-5, CK-10: 틀 ----------------------------------------------------------------------


def edit_question(records, question, change):
    row = by_id(records, "questions.jsonl")[question]
    row["text"] = change(row["text"])
    return records


def test_ck5_catches_a_question_with_four_words_of_a_piece():
    records = edit_question(
        world(), f"{MAIN}/c0/e00/work/diff", lambda text: text.replace("?", " as a living?")
    )
    assert check("CK-5", records)["passed"]
    name = records["world.json"]["contexts"][f"{MAIN}/c0"]["people"][0]
    edit_question(records, f"{MAIN}/c0/e00/work/diff", lambda _: f"What {name} earns a living as?")
    found = check("CK-5", records)
    assert not found["passed"] and "{e} earns a living" in found["examples"]


@pytest.mark.parametrize(
    "split,kind,templates",
    [
        ("main", "work", ("Is it true that {E} is a {J}?", "Which profession does {E} have?")),
        ("cal", "lamp", ("What color is {E}'s lamp?",)),  # 판정 bank의 틀
    ],
)
def test_ck5_catches_a_bank_that_overlaps(monkeypatch, split, kind, templates):
    records = world()
    changed = {**bank.QUESTION_BANK[split], kind: templates}
    monkeypatch.setitem(bank.QUESTION_BANK, split, changed)
    assert not check("CK-5", records)["passed"]


def test_four_grams_split_punctuation_and_the_possessive():
    assert checks.four_grams("What color is {E}'s lamp?") == {
        ("what", "color", "is", "{e}"),
        ("color", "is", "{e}", "'s"),
        ("is", "{e}", "'s", "lamp"),
        ("{e}", "'s", "lamp", "?"),
    }


def test_ck10_catches_a_value_word_in_a_template(monkeypatch):
    records = edit_question(
        world(), f"{MAIN}/c0/e00/work/diff", lambda text: text.replace("?", ", red one?")
    )
    assert check("CK-10", records)["in_text"] == 1
    assert not check("CK-10", records)["passed"]
    monkeypatch.setattr(bank, "HEADER", "[Day {d}] {P} Heavy hall.")
    found = check("CK-10", world())
    assert not found["passed"] and found["examples"] == ["heavy"]


# --- CK-6 -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kind,field,condition",
    [
        ("work/diff", "answer", "answer"),
        ("cloak/diff", "rival", "labels"),
        ("lamp/same", "answer", "answer"),
        ("hop2", "answer", "answer"),
        ("hop2", "lure-condition", "labels"),
        ("revise", "answer", "answer"),
        ("revise", "stale", "labels"),
        ("keep", "old_rival", "labels"),
    ],
)
def test_ck6_catches_a_wrong_value_in_the_oracle(kind, field, condition):
    records = world()
    row = next(r for r in records["oracle.jsonl"] if r["question_id"].endswith("/" + kind))
    used = {row[name] for name in ("answer", *checks.LABELS)}
    row[field] = next(value for value in VOCABS[row["vocab"]] if value not in used)
    found = check("CK-6", records)
    assert not found["passed"] and found["violations"][condition] == 1


def test_ck6_catches_a_wrong_overlap_mark_evidence_and_reading():
    records = world()
    oracle = [r for r in records["oracle.jsonl"] if r["question_id"].endswith("/hop2")]
    next(r for r in oracle if r["label_overlap"])["label_overlap"] = []
    oracle[-1]["evidence"] = oracle[0]["evidence"]
    row = next(r for r in records["questions.jsonl"] if "solo" in r["pieces"])
    row["pieces"]["solo"] = [f"{MAIN}/c0/p1", f"{MAIN}/c0/p2"]
    found = check_only(checks.ck6, records)["violations"]
    assert (found["labels"], found["evidence"], found["readings"]) == (1, 1, 1)


def test_ck6_catches_a_question_about_another_person():
    records = world()
    people = records["world.json"]["contexts"][f"{MAIN}/c0"]["people"]
    edit_question(records, f"{MAIN}/c0/e00/work/diff", lambda t: t.replace(people[0], people[1]))
    assert check("CK-6", records)["violations"]["question_text"] == 1


def test_ck6_reads_the_piece_and_not_the_generator():
    records = world()
    row = by_id(records, "oracle.jsonl")[f"{MAIN}/c2/e03/cloak/diff"]
    piece = by_id(records, "pieces.jsonl")[row["bundle_id"].rsplit("/", 1)[0]]
    (sentence,) = row["evidence"]
    other = next(v for v in VOCABS["COLOR"] if v not in (row["answer"], row["rival"]))
    changed = sentence.replace(row["answer"] + ".", other + ".")
    piece["text"] = piece["text"].replace(sentence, changed)
    assert check("CK-6", records)["violations"]["answer"] >= 1

    records = world()  # 같은 사실을 두 번, 다르게 말한다
    piece = by_id(records, "pieces.jsonl")[row["bundle_id"].rsplit("/", 1)[0]]
    piece["text"] += f" {changed}"
    assert not check("CK-6", records)["passed"]


# --- CK-7: 조건마다 -----------------------------------------------------------------------------


def rename(drawn, context: int, person: int, name: str) -> None:
    drawn.names.people[context][person] = name


def unpaired(drawn, context: int) -> int:
    used = {seat for pair in drawn.design.similar for seat in pair}
    return next(e for e in range(25) if (context, e) not in used)


def spare(drawn, test=lambda name: True, partner: str | None = None) -> str:
    """그 세계가 쓸 수 있지만 쓰지 않은 이름. 비슷한 이름은 `partner` 하나와만 될 수 있다."""
    given = [*drawn.names.places, *(n for people in drawn.names.people for n in people)]
    found, _ = names.candidates("main", 2000, encoders())
    return next(
        name
        for name in found
        if test(name)
        and not any(names.one_starts_the_other(name, g) for g in given)
        and not any(names.similar(name, g, "main") for g in given if g != partner)
    )


def _name(name):
    def change(drawn):
        rename(drawn, 0, unpaired(drawn, 0), name)

    return change


def _prefix(drawn):
    person = unpaired(drawn, 0)
    rename(drawn, 0, person, drawn.names.people[5][unpaired(drawn, 5)] + "n")


def _twice(drawn):
    rename(drawn, 0, unpaired(drawn, 0), drawn.names.people[5][unpaired(drawn, 5)])


def _one_pair_less(drawn):
    drawn.design.similar.pop()


def _pair_in_neighbours(drawn):
    (_, x), (_, y) = drawn.design.similar[0]
    a, b = drawn.names.people[4][0], drawn.names.people[1][y]
    drawn.names.people[4][0], drawn.names.people[1][y] = b, a
    drawn.design.similar[0] = ((0, x), (4, 0))


def _not_similar(drawn):
    _, (c, e) = drawn.design.similar[0]
    rename(drawn, c, e, spare(drawn))


def _pair_shares_a_fact(drawn):
    (a, x), (b, y) = drawn.design.similar[0]
    drawn.design.facts[b][y]["cloak"] = drawn.design.facts[a][x]["cloak"]


def _undeclared(drawn):
    person = unpaired(drawn, 0)
    for people in drawn.names.people[2:]:
        for name in people:
            for other in names.similar_names(name, "main"):
                if names.bucket(other) == 0:
                    return rename(drawn, 0, person, other)


def _fact(relation, find):
    def change(drawn):
        design = drawn.design
        first, second = design.members(0, 1)[:2]
        design.facts[0][first][relation] = find(design.facts[0][first], design.facts[0][second])

    return change


def _table(drawn):
    drawn.design.tables["B"]["baker"] = drawn.design.tables["A"]["baker"]


def _rules(change):
    def apply(drawn):
        rules = drawn.design.rules[0]
        jobs = [job for pair in rules for job in pair]
        for piece, pair in enumerate(rules):
            for slot, job in enumerate(pair):
                if jobs.count(job) == 2:  # 두 번 나오는 직업의 자리라 직업 8개는 그대로 있다
                    new = change(drawn, piece, pair[1 - slot])
                    rules[piece] = (new, pair[1]) if slot == 0 else (pair[0], new)
                    return

    return apply


def _no_holder(drawn, piece, other):
    work = {drawn.design.facts[0][e]["work"] for e in drawn.design.members(0, piece + 1)}
    return next(job for job in VOCABS["JOB"] if job not in work and job != other)


def _one_template(drawn):
    drawn.order.fact_templates["house"] = [[1] * 25 for _ in range(8)]


def _correction(index=0, **change):
    def apply(drawn):
        fixed = drawn.design.corrections[0]
        new = {name: make(drawn, fixed) for name, make in change.items()}
        fixed[index] = dataclasses.replace(fixed[index], **new)

    return apply


def _other_piece_person(drawn, fixed):
    used = {f.person for f in fixed}
    return next(e for e in drawn.design.members(0, 3) if e not in used)


def _pair_value(drawn, fixed):
    return drawn.design.facts[0][fixed[0].person][bank.PAIRED[fixed[0].relation]]


@pytest.mark.parametrize(
    "condition,change",
    [
        ("name_grammar", _name("Sopan")),
        ("name_bucket", _name("Tormin")),  # 묶음 18
        ("name_is_no_word", _name("Marvin")),
        ("name_is_no_value", _name("Red")),
        ("name_prefix", _prefix),
        ("name_prefix", _twice),
        ("similar_places", _one_pair_less),
        ("similar_places", _pair_in_neighbours),
        ("similar_form", _not_similar),
        ("similar_facts", _pair_shares_a_fact),
        ("similar_only_declared", _undeclared),
        ("similar_only_declared", _one_pair_less),
        ("piece_values_differ", _fact("work", lambda one, two: two["work"])),
        ("value_counts", _fact("house", lambda one, two: two["house"])),
        ("pair_values_differ", _fact("lamp", lambda one, two: one["cloak"])),
        ("rule_tables", _table),
        ("rule_jobs", _rules(lambda drawn, piece, other: other)),
        ("rule_job_holder", _rules(_no_holder)),
        ("piece_templates", _one_template),
        ("correction_counts", _correction(
            relation=lambda d, f: bank.PAIRED[f[0].relation],
            old=lambda d, f: _pair_value(d, f),
        )),
        ("correction_pieces", _correction(person=_other_piece_person)),
        ("correction_people", _correction(index=1, person=lambda d, f: f[0].person)),
        ("correction_value", _correction(new=_pair_value)),
        ("correction_value", _correction(new=lambda d, f: f[0].old)),
    ],
)  # fmt: skip
def test_ck7_catches_each_broken_condition(condition, change):
    drawn = parts()
    change(drawn)
    found = check("CK-7", render(MAIN, drawn))
    assert not found["passed"] and found["violations"][condition] > 0, found


def _record(*path, value):
    def change(records):
        target = records
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value(target[path[-1]]) if callable(value) else value

    return change


def _wrong_outcome(records):
    row = records["pieces.jsonl"][0]
    sentence = next(s for s in re.split(r"(?<=\.) ", row["text"]) if " bell " in s)
    outcome = checks.words(sentence)[-1]
    other = next(v for v in VOCABS["OUTCOME"] if v != outcome)
    row["text"] = row["text"].replace(sentence, sentence.replace(f"{outcome}.", f"{other}."))


def _longer_name(records):
    next(iter(records["world.json"]["name_tokens"]["s360"].values())).extend("abc")


def _told_outcome(records):
    name = records["world.json"]["contexts"][f"{MAIN}/c0"]["people"][0]
    records["pieces.jsonl"][0]["text"] += f" {name} strikes a bell and it goes warm."


def _moved_sentence(records):
    one, other = records["pieces.jsonl"][:2]
    name = records["world.json"]["contexts"][f"{MAIN}/c0"]["people"]
    sentences = re.split(r"(?<=\.) ", one["text"])
    moved = next(s for s in sentences if set(name) & set(checks.words(s)))
    one["text"] = " ".join(s for s in sentences if s != moved)
    other["text"] += f" {moved}"


def _other_header(records):
    row = records["pieces.jsonl"][0]
    row["text"] = row["text"].replace("[Day 1]", "[Day 2]")


CONTEXT = ("world.json", "contexts", f"{MAIN}/c0")


@pytest.mark.parametrize(
    "condition,change",
    [
        ("name_tokens", _longer_name),
        ("name_tokens", lambda r: r["world.json"]["name_tokens"].pop("s135")),
        ("condition", _record(*CONTEXT, "condition", value="B")),
        ("people", _record(*CONTEXT, "pieces", value=lambda pieces: pieces[::-1])),
        ("people", _moved_sentence),
        ("rule_text", _wrong_outcome),
        ("text", _told_outcome),
        ("text", _other_header),
        ("correction_list", lambda r: r["world.json"]["corrections"].pop()),
        ("shape", lambda r: (r["questions.jsonl"].pop(), r["oracle.jsonl"].pop())),
        ("record", _record("world.json", "seeds", "order_seed", value=1)),
        ("record", _record("world.json", "name_bucket", value=3)),
        ("record", _record("world.json", "neighbours", "same_rules", value=[])),
        ("record", _record("plan.json", "write_orders", "block", value=lambda order: order[::-1])),
        ("record", _record("plan.json", "general_text_pieces", value=[f"{MAIN}/c0/p2"])),
        ("record", lambda r: r["world.json"]["name_lists"]["words.txt"].update(sha256="0" * 64)),
    ],
)  # fmt: skip
def test_ck7_catches_a_changed_file(condition, change):
    records = world()
    change(records)
    found = check_only(checks.ck7, records)
    assert not found["passed"] and found["violations"][condition] > 0, found


def test_the_calibration_world_may_not_hold_similar_names():
    drawn = parts(CAL)
    name = drawn.names.people[0][0]
    drawn.names.people[1][3] = names.similar_names(name, "cal")[0]
    found = check("CK-7", render(CAL, drawn))
    assert found["violations"]["similar_only_declared"] == 1


# --- CK-7: 그 조건 하나만 깨뜨린 세계 ------------------------------------------------------------


def _one_person_in_two_pairs() -> dict:
    """(c0, c1)의 첫 쌍에서 c1 사람의 짝을 둘째 쌍의 c0 사람으로 바꾼다. 15쌍이 29명이 된다."""
    drawn = parts()
    pairs = drawn.design.similar
    (_, (c, e)), ((a, x), _) = pairs[0], pairs[1]
    shared = drawn.names.people[a][x]
    alike = spare(drawn, lambda name: names.similar(name, shared, "main"), partner=shared)
    rename(drawn, c, e, alike)
    pairs[0] = ((a, x), (c, e))
    assert len(pairs) == 15 and len({seat for pair in pairs for seat in pair}) == 29
    return render(MAIN, drawn)


def _one_job_three_times() -> dict:
    """두 번 나오는 직업의 한 자리를 다른 두 번 나오는 직업에 준다. 조각 안의 둘은 그대로 다르다."""
    drawn = parts()
    rules = drawn.design.rules[0]
    counts = Counter(job for pair in rules for job in pair)
    held = [
        {drawn.design.facts[0][e]["work"] for e in drawn.design.members(0, piece + 1)}
        for piece in range(len(rules))
    ]
    piece, slot, job = next(
        (piece, slot, job)
        for piece, pair in enumerate(rules)
        for slot, old in enumerate(pair)
        for job in sorted(held[piece] - set(pair))
        if counts[old] == counts[job] == 2
    )
    changed = list(rules[piece])
    changed[slot] = job
    rules[piece] = tuple(changed)
    assert sorted(Counter(j for pair in rules for j in pair).values()) == [1] * 7 + [3]
    assert all(one != two for one, two in rules)
    return render(MAIN, drawn)


def _one_job_twice_in_a_piece() -> dict:
    """c0의 규칙 문장 두 개를 조각끼리 맞바꿔 한 조각의 두 문장이 같은 직업을 다루게 한다.

    context의 직업별 횟수와 조각마다의 직업 보유자는 그대로다. 질문 파일은 고치지 않는다(그런 조각은
    solo 2-hop 질문이 하나 줄어 생성기로 만들면 `shape`에도 걸린다).
    """
    records, context = world(), f"{MAIN}/c0"
    read = checks.World(records)
    rules = read.rules[context]
    held = {
        (fact.piece, fact.value)
        for (where, _, relation), facts in read.facts.items()
        if (where, relation) == (context, "work")
        for fact in facts
    }
    there, moved = next(
        (there, moved)
        for here in rules
        for there in rules
        for moved in rules
        if here.piece != there.piece
        and here.value == there.value
        and moved.piece == here.piece
        and moved.value != here.value
        and (there.piece, moved.value) in held
        and moved.value not in {rule.value for rule in rules if rule.piece == there.piece}
    )
    pieces = by_id(records, "pieces.jsonl")
    for old, new in ((moved, there), (there, moved)):
        row = pieces[ids.piece_id(context, old.piece)]
        row["text"] = row["text"].replace(old.read.text, new.read.text)
    after = checks.World(records).rules[context]
    assert sorted(Counter(rule.value for rule in after).values()) == [1] * 6 + [2] * 2
    assert len({(rule.piece, rule.value) for rule in after}) == len(after) - 1
    return records


@pytest.mark.parametrize(
    "condition,broken_world",
    [
        ("similar_places", _one_person_in_two_pairs),
        ("rule_jobs", _one_job_three_times),
        ("rule_jobs", _one_job_twice_in_a_piece),
    ],
)
def test_ck7_catches_a_world_that_breaks_one_condition_only(condition, broken_world):
    """다른 점검 줄이 대신 잡지 못하게, CK-7에 걸리는 것이 하나뿐인 세계를 만든다."""
    found = check_only(checks.ck7, broken_world())
    broken = {name: number for name, number in found["violations"].items() if number}
    assert not found["passed"] and broken == {condition: 1}, found


# --- CK-8, 9, 11 ---------------------------------------------------------------------------------


def test_ck8_catches_a_name_of_another_bucket_or_split():
    drawn = parts()
    rename(drawn, 0, unpaired(drawn, 0), "Tormin")
    assert check("CK-8", render(MAIN, drawn))["outside_the_bucket"] == 1
    assert not check("CK-8", render(MAIN, drawn))["passed"]
    drawn = parts(CAL)
    drawn.names.places[0] = "Tormin"
    found = check("CK-8", render(CAL, drawn))
    assert not found["passed"] and found["outside_the_split"] == 1


def test_ck9_compares_the_hash_of_every_file():
    digests = {"pieces.jsonl": "a", "world.json": "b"}
    assert checks.ck9(digests, dict(digests))["passed"]
    assert checks.ck9(digests, {**digests, "world.json": "c"})["different"] == ["world.json"]
    assert not checks.ck9(digests, {"pieces.jsonl": "a"})["passed"]


def test_ck11_catches_templates_that_differ_inside_a_bundle():
    """(가) 한 묶음 안에서 사람마다 다른 질문 틀을 쓴 세계."""
    records = world()
    questions = by_id(records, "questions.jsonl")
    for row in records["oracle.jsonl"]:
        asked = ids.parse_question_id(row["question_id"])
        if asked.kind == "diff":
            name = records["world.json"]["contexts"][asked.context]["people"][asked.person]
            row["template"] = asked.person % 2 + 1
            text = bank.QUESTION_BANK["main"][asked.relation][row["template"] - 1]
            questions[row["question_id"]]["text"] = text.replace("{E}", name)
    found = check("CK-11", records)
    assert not found["passed"] and found["mixed_bundles"] > 100
    assert check("CK-6", records)["violations"]["question_text"] == 0


def test_ck11_catches_an_uneven_split_of_the_templates():
    drawn = parts()
    chosen = drawn.harness.diff_templates["lamp"]
    context = next(c for c, row in enumerate(chosen) if 1 in row)
    chosen[context][chosen[context].index(1)] = 2
    found = check("CK-11", render(MAIN, drawn))
    assert not found["passed"] and found["mixed_bundles"] == 0
    assert found["pieces_by_template"]["lamp"] == {"1": 19, "2": 21}


# --- CK-12 ----------------------------------------------------------------------------------------


def aligned(key, world_id: str = MAIN) -> dict:
    """조각 × 관계마다, `key`로 늘어놓은 사람에게 값을 낱말의 순서대로 준 세계."""
    drawn = parts(world_id)
    design = drawn.design
    for context in range(len(design.facts)):
        for piece in range(1, 6):
            members = design.members(context, piece)
            for r, relation in enumerate(ids.RELATIONS):
                values = sorted(design.facts[context][e][relation] for e in members)
                order = drawn.order.pieces[context][piece - 1]

                def rank(person):
                    seat = members.index(person)
                    name = drawn.names.people[context][person]
                    return key(name, order.index(4 * seat + r), person)

                for person, value in zip(sorted(members, key=rank), values):
                    design.facts[context][person][relation] = value
    return render(world_id, drawn)


@pytest.mark.parametrize(
    "feature,key",
    [
        ("name_length", lambda name, place, person: (len(name), name)),  # (나)
        ("name_order", lambda name, place, person: name),
        ("sentence_order", lambda name, place, person: place),  # (다)
        ("person_number", lambda name, place, person: person),
    ],
)
def test_ck12_catches_values_that_follow_a_feature(feature, key):
    found = check("CK-12", aligned(key))
    assert not found["passed"]
    assert found["accuracy_of_the_best_rule"][feature]["exact"] == "1/1"
    if feature in ("sentence_order", "person_number"):
        others = {k: v["value"] for k, v in found["accuracy_of_the_best_rule"].items()}
        assert all(value <= 0.3 for name, value in others.items() if name != feature)


def test_ck12_sets_no_condition_on_the_calibration_world():
    result = run(aligned(lambda name, place, person: place, CAL))
    found = result["checks"]["CK-12"]
    assert found["passed"] is None
    assert found["accuracy_of_the_best_rule"]["sentence_order"]["exact"] == "1/1"


def test_ck12_counted_by_hand_on_two_bundles():
    """이름의 글자 수 순서로 정답이 1, 2, 3, 5, 4번째인 묶음과 1, 2, 4, 3, 5번째인 묶음."""
    records = world()
    oracle, rows = by_id(records, "oracle.jsonl"), by_id(records, "questions.jsonl")
    people = records["world.json"]["contexts"][f"{MAIN}/c0"]["people"]
    records["questions.jsonl"] = []
    values = ("baker", "barber", "farmer", "sailor", "tailor")
    for piece, places in (("p1", (1, 2, 3, 5, 4)), ("p2", (1, 2, 4, 3, 5))):
        bundle = [q for q, row in oracle.items() if row["bundle_id"] == f"{MAIN}/c0/{piece}/work"]
        names_ = {q: people[ids.parse_question_id(q).person] for q in bundle}
        for q, place in zip(sorted(bundle, key=lambda q: (len(names_[q]), names_[q])), places):
            oracle[q]["answer"] = values[place - 1]
            records["questions.jsonl"].append(rows[q])
    found = check_only(checks.ck12, records)
    assert found["questions"] == 10
    # 순위 1과 2에서는 목표가 두 번 같고(2 + 2), 3, 4, 5에서는 갈린다(1 + 1 + 1).
    assert found["accuracy_of_the_best_rule"]["name_length"]["exact"] == "7/10"

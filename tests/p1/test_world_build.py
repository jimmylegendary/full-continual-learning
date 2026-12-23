"""생성: 수, 생성 순서, 틀의 배정, 질문과 정답. 시험용 tokenizer로 만든 세계다."""

from __future__ import annotations

import inspect
import json
import re
from collections import Counter

import numpy
import pytest

from experiments.p1.spk1.common import ids
from experiments.p1.spk1.common.rows import KIND_READINGS, ORACLE_ONLY_FIELDS, VALUES, VOCABS
from experiments.p1.spk1.toy_world import bank, build, draw, names
from tests.p1.test_world_common import CAL, MAIN, WORLDS, by_id, encoders, parts, render, world

MAINS = WORLDS[:3]
PAIR = {"work": "house", "house": "work", "cloak": "lamp", "lamp": "cloak"}


def kinds(records):
    return Counter(row["question_id"].rsplit("/", 1)[1] for row in records["questions.jsonl"])


def slotted(records) -> list[str]:
    """이름을 (자리)로 바꾼 조각의 글."""
    slots = {}
    for context, listed in records["world.json"]["contexts"].items():
        slots[listed["place"]] = "{P}"
        slots.update({n: "{%s/%d}" % (context, e) for e, n in enumerate(listed["people"])})
    return [
        re.sub(r"[A-Z][a-z]+", lambda m: slots.get(m.group(), m.group()), row["text"])
        for row in records["pieces.jsonl"]
    ]


# --- 수 (1, 2.3, 6.1, 8절) ------------------------------------------------------------


@pytest.mark.parametrize("world_id", MAINS)
def test_numbers_of_a_main_world(world_id):
    records = world(world_id)
    contexts = records["world.json"]["contexts"]
    assert len(contexts) == 8
    assert sum(len(c["people"]) for c in contexts.values()) == 200
    assert Counter(r["kind"] for r in records["pieces.jsonl"]) == {"original": 40, "correction": 8}
    assert kinds(records) == {"diff": 800, "same": 800, "hop2": 200, "revise": 80, "keep": 80}
    solo = [r for r in records["questions.jsonl"] if r["question_id"].endswith("/hop2")]
    assert sum("solo" in row["pieces"] for row in solo) == 80
    assert len(records["world.json"]["similar_names"]) == 15
    assert "".join(c["condition"] for c in contexts.values()) == "AAAABBBB"


def test_numbers_of_the_calibration_world():
    records = world(CAL)
    contexts = records["world.json"]["contexts"]
    assert [c["condition"] for c in contexts.values()] == ["A", "B"]
    assert sum(len(c["people"]) for c in contexts.values()) == 50
    assert Counter(r["kind"] for r in records["pieces.jsonl"]) == {"original": 10, "correction": 2}
    assert kinds(records) == {"diff": 200, "same": 200, "hop2": 50, "revise": 20, "keep": 20}
    assert records["world.json"]["similar_names"] == []
    assert records["world.json"]["name_bucket"] is None
    everyone = [n for c in contexts.values() for n in (c["place"], *c["people"])]
    assert not any(names.similar(a, b, "cal") for a in everyone for b in everyone)


@pytest.mark.parametrize("bucket,world_id", list(enumerate(MAINS)))
def test_people_places_and_similar_names_are_in_the_bucket_of_the_world(bucket, world_id):
    record = world(world_id)["world.json"]
    assert record["name_bucket"] == bucket
    found = [n for c in record["contexts"].values() for n in (c["place"], *c["people"])]
    assert len(found) == len(set(found)) == 208
    assert {names.bucket(name) for name in found} == {bucket}


# --- 생성 순서 (4.1절) ------------------------------------------------------------------


class Spy:
    """Generator의 호출을 적는다."""

    def __init__(self, seed):
        self.rng, self.calls = draw.generator(seed), []

    def permutation(self, n):
        found = self.rng.permutation(n)
        self.calls.append((n, found))
        return found

    def random(self, *args):
        self.calls.append(("random", None))
        return self.rng.random(*args)

    def integers(self, *args):
        self.calls.append(("integers", None))
        return self.rng.integers(*args)


def test_draws_come_in_the_order_seats_pairs_values_corrections_names(monkeypatch):
    moves = []
    real = draw.reassign

    def recorded(facts, perms):
        moves.append((facts.copy(), [list(p) for p in perms], real(facts, perms)))
        return moves[-1][2]

    monkeypatch.setattr(draw, "reassign", recorded)
    spy = Spy(2000)
    shape = bank.SHAPES["main"]
    design = draw.draw_design(spy, shape)
    calls = [n for n, _ in spy.calls]
    start = calls.index(25)
    assert set(calls[:start]) == {8}  # 규칙표
    assert calls[start : start + 16] == [25] * 16  # 사람 번호 8, 비슷한 이름의 자리 8
    assert 25 not in calls[start + 16 :]
    first = [n for n in calls[start + 16 :]][:12]
    assert first[0] == 8 and "random" in first

    # 재배정마다 조각 다섯이 permutation(5)를 한 번씩, 정정이 context마다 다섯 번.
    assert calls.count(5) == 5 * len(moves) + 5 * 8
    fives = [found.tolist() for n, found in spy.calls if n == 5]
    assert fives[: 5 * len(moves)] == [p for _, perms, _ in moves for p in perms]
    # 정정은 값이 모두 정해진 뒤다.
    assert calls[-(1 + 5 + 10) :].count("integers") == 10

    # 받아들인 재배정: context 순서로 마지막 것들이 세계의 값이다.
    accepted = []
    for context in range(8):
        for before, perms, after in moves:
            values = [
                [design.facts[context][e] for e in design.members(context, p)] for p in range(1, 6)
            ]
            got = [
                [[VOCABS[v][i] for v, i in zip(("JOB", "JOB", "COLOR", "COLOR"), after[:, p, s])]
                 for s in range(5)] for p in range(5)
            ]  # fmt: skip
            if got == [[list(f.values()) for f in row] for row in values]:
                accepted.append(context)
                for piece, perm in enumerate(perms):
                    for seat in range(5):  # 네 값이 한 사람에게서 통째로 온다
                        assert (after[:, piece, seat] == before[:, piece, perm[seat]]).all()
    assert accepted == list(range(8))

    before = len(spy.calls)
    candidates, _ = names.candidates("main", 2000, encoders())
    draw.draw_names(spy, "main", 8, design.similar, candidates)
    assert spy.calls[before][0] == len(candidates)
    assert {n for n, _ in spy.calls[before + 1 :]} == {"integers"}


def test_reassign_moves_whole_bundles():
    facts = numpy.arange(4 * 5 * 5).reshape(4, 5, 5)
    perms = [[4, 3, 2, 1, 0], [1, 2, 3, 4, 0], [0, 1, 2, 3, 4], [2, 0, 1, 4, 3], [0, 2, 1, 3, 4]]
    moved = draw.reassign(facts, perms)
    assert moved[:, 1, 0].tolist() == facts[:, 1, 1].tolist()
    assert moved[:, 1, 4].tolist() == facts[:, 1, 0].tolist()
    assert moved[:, 3, 0].tolist() == facts[:, 3, 2].tolist()


@pytest.mark.parametrize(
    "function",
    [
        draw.draw_design,
        draw._draw_facts,
        draw._draw_relation,
        draw._draw_corrections,
        draw.reassign,
        draw.draw_order,
        draw.draw_harness,
    ],
)
def test_functions_that_draw_values_and_orders_take_no_names(function):
    assert not {"names", "given", "candidates", "encoders", "people", "places"} & set(
        inspect.signature(function).parameters
    )


def test_values_and_sentence_orders_do_not_depend_on_the_names(monkeypatch):
    original = world(MAIN)
    real = names.candidates

    def other_order(split, seed, encoders):
        found, counts = real(split, seed, encoders)
        return found[::-1], counts

    def other_filter(split, seed, encoders):
        found, counts = real(split, seed, encoders)
        return [name for name in found if len(name) != 5 and name[0] != "T"], counts

    for changed in (other_order, other_filter):
        monkeypatch.setattr(names, "candidates", changed)
        records = render(MAIN, build.draw_world(MAIN, encoders()))
        people = [r["world.json"]["contexts"][f"{MAIN}/c0"]["people"] for r in (records, original)]
        assert people[0] != people[1]
        assert slotted(records) == slotted(original)
        for name in ("answer", "rival", "stale", "piece-rule", "template"):
            assert [r[name] for r in records["oracle.jsonl"]] == [
                r[name] for r in original["oracle.jsonl"]
            ]
        order = [r["question_id"] for r in records["questions.jsonl"]]
        assert order == [r["question_id"] for r in original["questions.jsonl"]]


def test_piece_templates_and_sentence_order_come_from_the_order_seed():
    records = world("toy1-main-2001")
    drawn = parts("toy1-main-2001")
    rng = numpy.random.Generator(numpy.random.PCG64(12001))
    first = {}
    for relation in ids.RELATIONS:
        chosen = {int(i) for i in rng.permutation(200)[:100]}
        first[relation] = [1 if i in chosen else 2 for i in range(200)]
    chosen = {int(i) for i in rng.permutation(80)[:40]}
    rules = [1 if i in chosen else 2 for i in range(80)]
    texts = by_id(records, "pieces.jsonl")
    for c in range(8):
        listed = records["world.json"]["contexts"][f"toy1-main-2001/c{c}"]
        for p in range(1, 6):
            sentences = []
            for e in (e for e in range(25) if listed["pieces"][e] == p):
                for relation in ids.RELATIONS:
                    value = drawn.design.facts[c][e][relation]
                    form = bank.PIECE_BANK["main"][relation][first[relation][25 * c + e] - 1]
                    text = form.replace("{E}", listed["people"][e])
                    sentences.append(text.replace("{J}", value).replace("{C}", value))
            for slot, job in enumerate(drawn.design.rules[c][p - 1]):
                form = bank.PIECE_BANK["main"]["rule"][rules[10 * c + 2 * (p - 1) + slot] - 1]
                outcome = records["world.json"]["rule_tables"]["A" if c < 4 else "B"][job]
                text = form.replace("{P}", listed["place"]).replace("{J}", job)
                sentences.append(text.replace("{O}", outcome))
            body = [sentences[i] for i in rng.permutation(22)]
            expected = " ".join([f"[Day {p}] {listed['place']} hall.", *body])
            assert texts[f"toy1-main-2001/c{c}/p{p}"]["text"] == expected
        rng.permutation(10)
    for relation in ids.RELATIONS:
        assert Counter(first[relation]) == {1: 100, 2: 100}
    assert Counter(rules) == {1: 40, 2: 40}


# --- 질문 (5.2, 6.1절) --------------------------------------------------------------------


@pytest.mark.parametrize("world_id", WORLDS)
def test_question_templates_and_order_come_from_the_harness_seed(world_id):
    records = world(world_id)
    split, seed = world_id.split("-")[1:]
    rng = numpy.random.Generator(numpy.random.PCG64(int(seed) + 20000))
    contexts = records["world.json"]["contexts"]
    oracle = by_id(records, "oracle.jsonl")
    if split == "main":
        for relation in ids.RELATIONS:
            chosen = {divmod(int(i), 5) for i in rng.permutation(40)[:20]}
            used = {1: set(), 2: set()}
            for c, listed in enumerate(contexts.values()):
                for e, piece in enumerate(listed["pieces"]):
                    row = oracle[f"{world_id}/c{c}/e{e:02d}/{relation}/diff"]
                    used[row["template"]].add((c, piece - 1))
            assert used[1] == chosen and len(used[1]) == len(used[2]) == 20
            assert not used[1] & used[2]
        chosen = {divmod(int(i), 25) for i in rng.permutation(200)[:100]}
        for c in range(8):
            for e in range(25):
                row = oracle[f"{world_id}/c{c}/e{e:02d}/hop2"]
                assert row["template"] == (1 if (c, e) in chosen else 2)
    else:
        assert {r["template"] for r in oracle.values()} == {1, None}
    canonical = [row["question_id"] for row in records["oracle.jsonl"]]
    order = [canonical[i] for i in rng.permutation(len(canonical))]
    assert [row["question_id"] for row in records["questions.jsonl"]] == order
    assert order != canonical


@pytest.mark.parametrize("world_id", (MAIN, CAL))
def test_question_texts(world_id):
    records = world(world_id)
    questions, oracle = by_id(records, "questions.jsonl"), by_id(records, "oracle.jsonl")
    split = world_id.split("-")[1]
    contexts = records["world.json"]["contexts"]
    for question, row in questions.items():
        asked = ids.parse_question_id(question)
        name = contexts[asked.context]["people"][asked.person]
        found = oracle[question]
        if asked.kind == "same":
            (sentence,) = found["evidence"]
            assert row["text"] + f" {found['answer']}." == "Complete the sentence: " + sentence
            assert not row["text"].endswith((" ", "."))
            continue
        if asked.kind == "hop2":
            form = bank.QUESTION_BANK[split]["hop2"][found["template"] - 1]
        else:
            form = bank.QUESTION_BANK[split][asked.relation][found["template"] - 1]
        place = contexts[asked.context]["place"]
        assert row["text"] == form.replace("{E}", name).replace("{P}", place)
        if asked.kind in ("revise", "keep"):
            plain = question.rsplit("/", 1)[0] + "/diff"
            assert row["text"] == questions[plain]["text"]
            assert found["template"] == oracle[plain]["template"]


def test_same_surface_text_of_the_example_in_the_document():
    drawn = parts()
    drawn.names.people[0][0] = "Zelmun"
    drawn.design.facts[0][0]["work"] = "baker"
    drawn.order.fact_templates["work"][0][0] = 1
    records = render(MAIN, drawn)
    row = by_id(records, "questions.jsonl")[f"{MAIN}/c0/e00/work/same"]
    assert by_id(records, "oracle.jsonl")[row["question_id"]]["evidence"] == [
        "Zelmun earns a living as a baker."
    ]
    assert row["text"] == "Complete the sentence: Zelmun earns a living as a"


def test_no_same_surface_question_about_a_correction():
    records = world()
    changed = {s for row in records["pieces.jsonl"] if row["kind"] == "correction"
               for s in re.split(r"(?<=\.) ", row["text"])[1:]}  # fmt: skip
    assert len(changed) == 80
    for row in records["oracle.jsonl"]:
        if row["diag_same_surface"]:
            assert row["question_id"].endswith("/same") and not changed & set(row["evidence"])


@pytest.mark.parametrize("world_id", (MAIN, CAL))
def test_pieces_each_reading_needs(world_id):
    records = world(world_id)
    for row in records["questions.jsonl"]:
        asked = ids.parse_question_id(row["question_id"])
        piece = records["world.json"]["contexts"][asked.context]["pieces"][asked.person]
        numbers = {"solo": [piece], "v5": [1, 2, 3, 4, 5], "v6": [1, 2, 3, 4, 5, 6]}
        readings = set(KIND_READINGS[asked.kind])
        if asked.kind == "hop2" and "solo" not in row["pieces"]:
            readings.remove("solo")
        assert row["pieces"] == {
            r: [ids.piece_id(asked.context, n) for n in numbers[r]] for r in readings
        }


# --- 정답 (6.4, 9.4절) -----------------------------------------------------------------------


@pytest.mark.parametrize("world_id", (MAIN, CAL))
def test_labels_of_corrected_and_paired_facts(world_id):
    records = world(world_id)
    oracle = by_id(records, "oracle.jsonl")
    listed = records["world.json"]["corrections"]
    assert len(listed) == (80 if world_id == MAIN else 20)
    for fixed in listed:
        person, relation = fixed["fact_id"].rsplit("/", 1)
        pair = f"{person}/{PAIR[relation]}"
        before, other = oracle[f"{fixed['fact_id']}/diff"], oracle[f"{pair}/diff"]
        assert before["answer"] == fixed["old"] != fixed["new"] != other["answer"]
        revised, kept = oracle[f"{fixed['fact_id']}/revise"], oracle[f"{pair}/keep"]
        assert (revised["answer"], revised["stale"], revised["rival"]) == (
            fixed["new"], fixed["old"], other["answer"],
        )  # fmt: skip
        assert (kept["answer"], kept["rival"], kept["old_rival"]) == (
            other["answer"], fixed["new"], fixed["old"],
        )  # fmt: skip
        assert before["rival"] == other["answer"] and other["rival"] == before["answer"]


def test_two_hop_labels_and_their_overlaps():
    records = world()
    oracle, record = by_id(records, "oracle.jsonl"), records["world.json"]
    questions = by_id(records, "questions.jsonl")
    drawn = parts()
    marked = 0
    for c in range(8):
        own, other = ("A", "B") if c < 4 else ("B", "A")
        table, second = record["rule_tables"][own], record["rule_tables"][other]
        for e in range(25):
            question = f"{MAIN}/c{c}/e{e:02d}/hop2"
            row, facts = oracle[question], drawn.design.facts[c][e]
            jobs = drawn.design.rules[c][drawn.design.pieces[c][e] - 1]
            rest = [job for job in jobs if job != facts["work"]]
            labels = {
                "rival": table[facts["house"]],
                "lure-condition": second[facts["work"]],
                "piece-rule": table[rest[0]] if len(rest) == 1 else None,
            }
            assert row["answer"] == table[facts["work"]]
            assert {name: row[name] for name in labels} == labels
            assert ("solo" in questions[question]["pieces"]) == (len(rest) == 1)
            values = Counter(v for v in labels.values() if v)
            same = {name for name, v in labels.items() if v and values[v] > 1}
            assert set(row["label_overlap"]) == same
            assert row["answer"] not in labels.values()
            marked += bool(same)
    assert marked > 0


def test_learner_files_hold_no_answers():
    """key와 값을 훑는다. 질문 id에 든 종류 이름은 식별자다(9.3절)."""
    records = world()
    hidden = {*ORACLE_ONLY_FIELDS, "condition", "neighbours", "similar_names", "rule_tables",
              "corrections", "relation", "kind_of_question"}  # fmt: skip

    def keys(value):
        if isinstance(value, dict):
            yield from value
            value = list(value.values())
        if isinstance(value, list):
            for item in value:
                yield from keys(item)

    for name in ("pieces.jsonl", "questions.jsonl", "plan.json"):
        assert not hidden & set(keys(records[name]))
    for row in records["questions.jsonl"]:
        assert set(row) == {"question_id", "text", "pieces"}
        text = row["text"]
        assert not set(re.findall(r"[a-z]+", text)) & set(VALUES)
        assert set(row["pieces"]) <= {"solo", "v5", "v6"}
    for row in records["pieces.jsonl"]:
        assert set(row) == {"piece_id", "context_id", "number", "kind", "text", "token_counts"}
    plan = json.dumps(records["plan.json"])
    assert not re.search(r'"(A|B)"|condition|rule|same|diff', plan)
    assert not any(f'"{value}"' in plan for value in VALUES)


def test_plan_orders_and_pairs():
    plan = world()["plan.json"]
    contexts = [f"{MAIN}/c{c}" for c in range(8)]
    block, interleave = plan["write_orders"]["block"], plan["write_orders"]["interleave"]
    assert block[:6] == [f"{MAIN}/c0/p{n}" for n in range(1, 6)] + [f"{MAIN}/c1/p1"]
    assert interleave[:9] == [f"{c}/p1" for c in contexts] + [f"{MAIN}/c0/p2"]
    assert plan["wrong_context"][f"{MAIN}/c1"] == f"{MAIN}/c5"
    assert plan["wrong_context"][f"{MAIN}/c7"] == f"{MAIN}/c3"
    measured = [p.rsplit("/", 1)[1] for p in plan["general_text_pieces"]]
    assert measured == ["p1", "p2", "p3", "p4", "p5", "p1", "p2", "p3"]
    cal = world(CAL)["plan.json"]
    assert cal["wrong_context"] == {f"{CAL}/c0": f"{CAL}/c1", f"{CAL}/c1": f"{CAL}/c0"}
    measured = ["c0/p1", "c0/p3", "c1/p2", "c1/p4"]
    assert cal["general_text_pieces"] == [f"{CAL}/{piece}" for piece in measured]


def test_not_enough_names_is_an_error(monkeypatch):
    real = names.candidates
    monkeypatch.setattr(
        names, "candidates", lambda *a: (real(*a)[0][:150], real(*a)[1])
    )
    with pytest.raises(names.NameSupplyError, match="not enough names"):
        build.draw_world(MAIN, encoders())

"""표면 휴리스틱(L3): 규칙마다 손으로 센 점수, 기준을 거는 모집단, 재는지 확인하는 심은 묶음. 판정과
따로 내는 알려진 한계(limits)의 값도 여기서 본다.

생성한 세계의 점수가 기준 안에 있는지는 전수 검사(test_preflight.py)가 다섯 세계를 합쳐 본다.
"""

from __future__ import annotations

import copy
import dataclasses
import re
from collections import Counter
from fractions import Fraction
from types import SimpleNamespace
from typing import get_type_hints

import pytest

from fcl.bench.audit import heuristics, limits, report
from fcl.bench.audit.heuristics import (
    HEURISTICS,
    LIMITS,
    Asked,
    check_heuristics,
    expected,
    over_limits,
    picks,
    populations,
    score,
    words,
)
from fcl.bench.audit.load import load_world
from fcl.bench.audit.worlds import audit_world
from fcl.bench.data.banks import TemplateBank
from fcl.contracts import files, vocab
from tests.p0.test_world_generate import counter, tokenizer, worlds  # noqa: F401  (fixture)

_COLORS = ("red", "blue", "teal", "gold")


def _asked(gold: str, *texts: str, entities=("dexil",), candidates=_COLORS) -> Asked:
    return Asked(candidates, gold, frozenset(entities), [words(text) for text in texts])


def _points(asked: Asked, others=None) -> dict[str, Fraction]:
    return {
        name: expected(chosen, asked) for name, chosen in picks(asked, others or {}).items()
    }


def test_the_seven_heuristics_by_hand():
    """조각 넷. red 1번, blue 2번(첫 언급), teal 1번, gold 0번. Dexil의 조각은 둘째와 셋째다.

    copy-first = blue, last-mention = 셋째 조각의 teal, freq-D = blue, 함께 나온 값 = red와 teal.
    넷째 조각의 blue는 Dexil의 조각이 아니다.
    """
    texts = (
        "Sunel wears blue.", "Dexil wears red.", "Dexil now wears teal.", "Sunel still wears blue.",
    )  # fmt: skip
    others = {"gold": 2, "red": 1}
    teal = _points(_asked("teal", *texts), others)
    assert teal == {
        "majority-by-type": 0, "copy-first": 0, "last-mention": 1, "freq-D": 0,
        "cue-co-occurrence": Fraction(1, 2), "random": Fraction(1, 4), "always-hold": 0,
    }  # fmt: skip
    blue = _points(_asked("blue", *texts), others)
    assert blue == {
        "majority-by-type": 0, "copy-first": 1, "last-mention": 0, "freq-D": 1,
        "cue-co-occurrence": 0, "random": Fraction(1, 4), "always-hold": 0,
    }  # fmt: skip
    assert _points(_asked("gold", *texts), others)["majority-by-type"] == 1
    assert tuple(teal) == HEURISTICS


def test_a_tie_is_the_mean_of_a_fair_draw():
    """red와 blue가 두 번씩이다. 정답이 든 둘의 동률은 1/2, 정답이 없는 동률은 0이다."""
    texts = ("Sunel red blue.", "Sunel red blue.")
    assert _points(_asked("red", *texts))["freq-D"] == Fraction(1, 2)
    assert _points(_asked("teal", *texts))["freq-D"] == 0
    three = _asked("red", "Dexil red, blue, teal.")
    assert _points(three)["cue-co-occurrence"] == Fraction(1, 3)
    assert _points(three, {"red": 1, "blue": 1})["majority-by-type"] == Fraction(1, 2)


def test_nothing_to_choose_is_a_draw_from_the_four():
    """후보가 하나도 언급되지 않았거나 질문의 개체가 나오지 않으면 0.25다."""
    empty = _points(_asked("red", "Dexil arrived."))
    for name in ("majority-by-type", "copy-first", "last-mention", "freq-D", "cue-co-occurrence"):
        assert empty[name] == Fraction(1, 4)
    elsewhere = _points(_asked("red", "Sunel wears red."))
    assert elsewhere["copy-first"] == 1
    assert elsewhere["last-mention"] == elsewhere["cue-co-occurrence"] == Fraction(1, 4)


def test_only_always_hold_answers_an_unknown_item():
    held = _points(_asked(vocab.HOLD_ANSWER, "Dexil wears red."))
    assert held.pop("always-hold") == 1
    assert set(held.values()) == {0}


def test_both_forms_of_an_outcome_are_one_value():
    """bloom과 bloomed는 같은 값이고, 낱말의 일부(rang과 orange)는 언급이 아니다."""
    asked = _asked("bloomed", "Dexil made it bloom. An orange lamp.",
                   candidates=("bloomed", "rang", "sank", "froze"))  # fmt: skip
    assert _points(asked)["last-mention"] == 1
    assert picks(asked, {})["freq-D"] == ("bloomed",)


def test_the_majority_leaves_the_items_own_gold_out():
    """정답이 red, red, blue다. red 문항이 보는 다른 정답은 red 1과 blue 1(동률 1/2), blue 문항이
    보는 것은 red 2다(0). 합은 1/2 + 1/2 + 0 = 1, 평균 1/3이다."""
    population = [_asked(gold, "Sunel arrived.") for gold in ("red", "red", "blue")]
    assert score(population)["majority-by-type"] == Fraction(1, 3)


def test_items_whose_last_mention_is_always_right():
    """마지막 언급이 늘 정답인 묶음에서 1.0이 나오고 기준을 넘은 것으로 드러난다."""
    population = [
        _asked(gold, f"Dexil wears {old}.", f"Dexil now wears {gold}.", "Sunel wears red.")
        for gold, old in (("red", "blue"), ("teal", "gold"), ("blue", "red"), ("gold", "teal"))
    ]
    scores = score(population)
    assert scores["last-mention"] == 1
    assert scores["cue-co-occurrence"] == Fraction(1, 2)
    assert scores["freq-D"] == Fraction(5, 12)  # red 둘, 셋의 동률, red가 둘(틀림), 셋의 동률
    over = over_limits({("obs", "in", "revise"): scores})
    assert [told.split(":")[1].split()[0] for told in over] == [
        "last-mention", "cue-co-occurrence", "freq-D",
    ]  # fmt: skip
    assert over_limits({("obs", "in", "recall"): {**scores, "freq-D": Fraction(0)}}) == []


def test_the_limits_are_the_proposed_ones():
    assert [(name, set(tasks), float(limit)) for name, tasks, limit in LIMITS] == [
        ("last-mention", {"revise"}, 0.60),
        ("cue-co-occurrence", {"combine", "transfer", "revise"}, 0.40),
        ("freq-D", {"recall", "combine", "transfer", "revise"}, 0.35),
    ]
    at_limit = dict.fromkeys(HEURISTICS, Fraction(35, 100))
    assert over_limits({("doc", "over2", "combine"): at_limit}) == []


def test_populations_are_the_valid_items_of_each_cell(worlds):  # noqa: F811
    folders = list(worlds.values())
    loaded = [load_world(folder.path) for folder in folders]
    found = populations(loaded)
    wanted = Counter(
        (*cell.split("/"), item.type)
        for folder in folders for item in folder.items for cell in item.valid_cells
    )  # fmt: skip
    assert {key: len(population) for key, population in found.items()} == wanted
    for population in found.values():
        assert {len(asked.candidates) for asked in population} == {4}
    wide = populations(loaded[:1], whole_domain=True)
    sizes = {len(asked.candidates) for population in wide.values() for asked in population}
    assert {len(vocab.COLORS), len(vocab.OUTCOMES)} <= sizes and min(sizes) > 4


@pytest.mark.parametrize("judged", [True, False])
def test_only_the_four_options_are_judged(worlds, judged):  # noqa: F811
    loaded = [load_world(folder.path) for folder in worlds.values()]
    checks = check_heuristics(loaded, judged=judged)
    assert [check.name for check in checks] == ["L3", "L3-whole-domain"]
    assert checks[0].status == (report.PASS if judged else report.REPORT)
    assert checks[1].status == report.REPORT
    assert checks[0].value["over"] == 0
    for tasks in checks[0].value["scores"].values():
        for row in tasks.values():
            assert set(row) == {*HEURISTICS, "items"}


def test_an_empty_population_fails_when_judged(worlds):  # noqa: F811
    """재지 못한 모집단은 통과가 아니다. 모집단은 렌더링 둘, 칸 셋, 과제 종류 다섯의 서른이다."""
    loaded = [load_world(folder.path) for folder in worlds.values()]
    (whole, _) = check_heuristics(loaded, judged=True)
    assert whole.status == report.PASS
    assert (whole.value["empty"], whole.value["over"], whole.findings) == (0, 0, ())

    def only(kinds) -> list:
        return [
            dataclasses.replace(world, items=tuple(i for i in world.items if i.type in kinds))
            for world in loaded
        ]

    answerable = ("recall", "combine", "transfer", "revise")
    for lost, count in ((("revise",), 6), (answerable, 24)):
        kept = only({*answerable, "unknown"} - set(lost))
        (judged, _) = check_heuristics(kept, judged=True)
        assert judged.status == report.FAIL
        assert (judged.value["empty"], judged.value["over"]) == (count, 0)
        assert {finding.split(":")[0] for finding in judged.findings} == {
            f"{cell} {task}" for cell in files.CELLS for task in lost
        }
        (told, _) = check_heuristics(kept, judged=False)
        assert (told.status, told.value["empty"], told.findings) == (report.REPORT, count, ())


def test_the_cue_points_are_not_rounded():
    """transfer 문항 셋의 점수가 1/3, 1/2, 1/4(후보가 언급되지 않았다)이다. 합은 13/12이고, 문항이 없는
    칸은 0이다."""
    three = [
        _asked("red", "Dexil red, blue, teal."), _asked("red", "Dexil red or blue."),
        _asked("red", "Dexil came."),
    ]  # fmt: skip
    found = {("obs", "near", "transfer"): three, ("obs", "near", "combine"): three[:1]}
    scores = {key: score(population) for key, population in found.items()}
    table = heuristics.transfer_cue(found, scores)
    assert table == {
        **dict.fromkeys(files.CELLS, {"items": 0, "points": "0"}),
        "obs/near": {"items": 3, "points": "13/12"},
    }


def test_the_cue_points_give_the_score_of_the_transfer_items(worlds):  # noqa: F811
    loaded = [load_world(folder.path) for folder in worlds.values()]
    (merged, _) = check_heuristics(loaded, judged=False)
    for cell, tasks in merged.value["scores"].items():
        told = merged.value["transfer_cue"][cell]
        assert told["items"] == tasks["transfer"]["items"] > 0
        mean = Fraction(told["points"]) / told["items"]
        assert round(float(mean), 4) == tasks["transfer"]["cue-co-occurrence"]


# --- 알려진 한계 ------------------------------------------------------------------------


@pytest.fixture(scope="module")
def known(worlds, counter) -> list[dict]:  # noqa: F811
    """dev 다섯 세계의 감사가 결과 파일에 싣는 알려진 한계."""
    return [audit_world(f.path, counter).about()["known_limits"] for f in worlds.values()]


def _sum(known: list[dict], cell: str, *path: str) -> int:
    total = 0
    for value in known:
        value = value["cells"][cell]
        for key in path:
            value = value[key]
        total += value
    return total


# 칸 → (전제 문항, transfer 문항, 보류한 되묻기, 되묻기, 보류한 답할 수 있는 문항, 답할 수 있는 문항).
# 다섯 세계의 합이다. 관측의 문항 수는 할당(28, 47, 66)과 되묻기(4, 7, 10)의 다섯 배다. 관측에서 보류한
# 되묻기는 몫의 표의 처음 다섯 줄에 있는 전제와 줄 서기를 band마다 센 5, 2, 7의 누적이다. 문서의 칸은
# 그 칸에서 유효한 문항을 하위유형과 질문의 낱말로 따로 셌다
_KNOWN = {
    "obs/in": (15, 30, 5, 20, 17, 120),
    "obs/near": (25, 50, 7, 35, 30, 200),
    "obs/over2": (35, 70, 14, 50, 43, 280),
    "doc/in": (10, 25, 5, 13, 12, 74),
    "doc/near": (23, 43, 7, 33, 26, 170),
    "doc/over2": (35, 70, 14, 50, 43, 280),
}


def test_the_known_limits_of_the_dev_worlds(known):
    """질문의 색을 답하는 규칙은 답을 하나도 내지 못한다: 전제가 색을 말하지 않는다. 꼴만 보고 보류하는
    규칙은 새 이름 하나가 든 전제와 줄 서기 낱말이 든 질문을 보류하는데, 두 꼴 모두 답할 수 있는 문항에도
    있다. 그래서 되묻기의 넷 가운데 하나쯤을 보류하면서 답할 수 있는 문항도 함께 보류한다."""
    assert all(set(value["cells"]) == set(_KNOWN) for value in known)
    for cell, (premises, transfer, held, ask_back, wrongly, answerable) in _KNOWN.items():
        color = {
            group: tuple(
                _sum(known, cell, "question_color", group, key)
                for key in ("items", "answered", "right")
            )
            for group in ("premise", "other_transfer", "other_types")
        }
        others = answerable + ask_back - transfer
        assert color == {
            "premise": (premises, 0, 0),
            "other_transfer": (transfer - premises, 0, 0),
            "other_types": (others, 0, 0),
        }, cell
        hold = {
            group: tuple(_sum(known, cell, "form_hold", group, key) for key in ("held", "items"))
            for group in ("ask_back", "answerable")
        }
        assert hold == {"ask_back": (held, ask_back), "answerable": (wrongly, answerable)}, cell


def test_the_form_rule_holds_the_same_forms_on_both_sides(worlds, known):  # noqa: F811
    """보류하는 것은 줄 서기 낱말이 든 질문과 새 이름의 전제다. 전제 문항은 정답이 있어도 모두 보류한다."""
    asked = [item for folder in worlds.values() for item in folder.items]
    queue = re.compile(r"\b(?:ahead|front|behind|queue|queued|in line)\b")
    for side, answerable in (("ask_back", False), ("answerable", True)):
        mine = [item for item in asked if item.answerable is answerable]
        premises = {"t-premise", "t-override"} if answerable else {"u1-near", "u1-far"}
        told = [item for item in mine if item.subtype in premises or queue.search(item.question)]
        assert _sum(known, "obs/over2", "form_hold", side, "held") == len(told)
        assert {"r-edge", "t-premise", "t-override"} == {i.subtype for i in told} or not answerable


def test_the_rules_take_learner_records_only():
    """규칙의 함수는 질문과 그 칸까지의 글만 받는다. 정답, 하위유형, 과제 종류가 들어갈 자리가 없다."""
    learner = {"question": files.Question, "shown": limits.Shown, "values": frozenset[str]}
    assert get_type_hints(limits.holds) == {**learner, "return": bool}
    assert get_type_hints(limits.hold_rules) == {**learner, "return": dict[str, bool]}
    assert get_type_hints(limits.answer_from_question) == {
        "question": files.Question, "return": str | None,
    }  # fmt: skip
    assert {f.name for f in dataclasses.fields(files.Question)} == {
        "item_id", "question", "options",
    }  # fmt: skip
    assert {f.name for f in dataclasses.fields(files.Piece)} == {
        "piece_id", "seq", "session", "text",
    }  # fmt: skip


def _shown(*texts: str) -> limits.Shown:
    return limits.Shown.of(
        files.Piece(session="s1", seq=n, piece_id=f"p{n}", text=text)
        for n, text in enumerate(texts, start=1)
    )


def _ask(text: str, *options: str) -> files.Question:
    options = options or ("red", "blue", "teal", "gold")
    return files.Question("q1", text, (*options, vocab.HOLD_ANSWER))


def test_the_color_rule_by_hand():
    assert limits.answer_from_question(_ask("Say Dexil is under Sunel, badge teal.")) == "teal"
    assert limits.answer_from_question(_ask("Is it teal or blue on Dexil?")) is None
    assert limits.answer_from_question(_ask("Which badge has Dexil?")) is None
    assert limits.answer_from_question(_ask("Which goldsmith has Teal?")) is None


@pytest.mark.parametrize(
    ("text", "held"),
    [
        # 줄 서기의 낱말
        ("Who stood in line with Dexil?", True),
        ("Who was ahead of Dexil?", True),
        ("Which line of Dexil?", False),
        ("Is the frontier of Dexil far?", False),
        # 새 이름이 하나이고 값 선택지도 직책도 없다
        ("What badge has Pelun?", True),
        ("What badge have Pelun and Mirru?", False),
        ("Suppose Pelun answers to Dexil, badge red. What badge has Pelun?", False),
        ("At Vell hall, what does Pelun the keeper do?", False),
        # 사람과 장소가 함께 든 조각이 없다
        ("What does Dexil do at Vell hall?", True),
        ("What does Dexil do at Sarn hall?", False),
        ("What does Dexil or Sunel do at Vell hall?", False),
        # 사람과 직책
        ("Is Dexil the keeper there?", True),
        ("Is there a keeper at Vell hall?", False),
        # 문장의 첫 낱말은 본 글에 그 꼴로만 나올 때 이름이다
        ("Dexil the keeper did what?", True),
        ("Which one? Dexil the keeper.", True),
        ("The keeper did what?", False),
        ("Pelun did what?", False),
    ],
)
def test_the_hold_rule_by_hand(text, held):
    """본 사람은 Dexil(Sarn)과 Sunel(Vell)이다. Pelun과 Mirru는 새 이름이고 keeper가 직책이다."""
    shown = _shown(
        "[Day 1] Sarn hall. Dexil is on the stair.", "[Day 2] Vell hall. The day Sunel came.",
    )  # fmt: skip
    assert shown.places == {"Sarn", "Vell"}
    values = limits.plain_values([_ask("-", "keeper", "miller", "Dexil", "Sunel")])
    assert values == {"keeper", "miller"}
    assert limits.holds(_ask(text), shown, values) is held


def test_unseen_person_options_are_counted_by_hand(worlds, known):  # noqa: F811
    """본 글에 나오는 사람은 Dexil과 Sunel이다. 답할 수 있는 q1의 정답 Dexil은 나오고 오답 셋 가운데
    둘(Pelun, Mirru)은 나오지 않는다. q2의 정답 Pelun은 나오지 않고 오답은 하나(Mirru)가 나오지 않는다.
    되묻기 q3의 넷은 모두 오답이고 셋이 나오지 않는다. q4는 색을 묻는다."""

    def item(domain: str, gold: str, *options: str) -> SimpleNamespace:
        return SimpleNamespace(
            value_domain=domain, gold=gold, gold_by_cell={"obs/in": gold},
            options=(*options, vocab.HOLD_ANSWER), answerable=gold != vocab.HOLD_ANSWER,
        )  # fmt: skip

    items = [
        item("person", "Dexil", "Pelun", "Dexil", "Sunel", "Mirru"),
        item("person", "Pelun", "Dexil", "Sunel", "Mirru", "Pelun"),
        item("person", vocab.HOLD_ANSWER, "Dexil", "Pelun", "Mirru", "Zanor"),
        item("color", "red", "blue", "red", "teal", "gold"),
    ]
    shown = _shown("Dexil wears red.", "Sunel saw a pelun.")
    assert limits.unseen_people(items, "obs/in", shown) == {
        "gold": {"options": 2, "unseen": 1}, "wrong": {"options": 10, "unseen": 6},
    }  # fmt: skip
    # 정답의 자리: q1 1, q2 3, q4 1. 되묻기 q3은 세지 않는다
    assert limits.gold_positions(items) == [0, 2, 0, 1]

    for folder, value in zip(worlds.values(), known, strict=True):
        assert sum(value["gold_position"]) == sum(i.answerable for i in folder.items)
        (merged, _) = check_heuristics([load_world(folder.path)], judged=False)
        for cell, tasks in merged.value["scores"].items():
            families = value["cells"][cell]["cue_by_family"]
            assert set(families) == set(tasks) - {"unknown"}
            for task, rows in families.items():
                assert set(rows) <= {"F1", "F2"}
                count = sum(row["items"] for row in rows.values())
                points = sum(row["points"] for row in rows.values())
                assert count == tasks[task]["items"]
                assert points / count == pytest.approx(tasks[task]["cue-co-occurrence"], abs=2e-4)


def test_an_option_is_unseen_up_to_its_cell(worlds, known):  # noqa: F811
    """앞 칸에서 나오지 않은 사람이 뒤 칸에서는 나온다. learner의 파일에서 칸마다 다시 센다."""
    early = 0
    for folder, value in zip(worlds.values(), known, strict=True):
        asks_person = {i.item_id for i in folder.items if i.value_domain == "person"}
        choice = files.read_questions(folder.path / files.QUESTION_FILES["choice"], "choice")
        options = {q.item_id: q.options[:-1] for q in choice}
        for cell, found in value["cells"].items():
            rendering, tier = cell.split("/")
            cut = folder.cuts[rendering][tier]
            text = " ".join(piece.text for piece in folder.streams[rendering][: cut["pieces"]])
            lost = [
                name for item_id in cut["item_ids"] if item_id in asks_person
                for name in options[item_id] if not re.search(rf"\b{name}\b", text)
            ]  # fmt: skip
            assert sum(side["unseen"] for side in found["person_options"].values()) == len(lost)
            early += len(lost) if cell == "obs/in" else 0
    assert early > 0


def test_shared_phrases_of_two_splits_are_counted():
    """투입 틀은 「the old <slot> mends the gate at」 일곱 낱말을, 질문 틀은 「who keeps the <slot>」 네
    낱말을 함께 쓴다. slot의 이름이 달라도 같은 구이고, 한쪽에서 되풀이된 구는 하나로 센다."""
    train = TemplateBank(
        "train",
        {"BIND": ("The old {role} mends the gate at dawn.", "The old {role} mends nothing.")},
        {"q": ("Who keeps the {thing} in {place}?",)},
    )
    dev = TemplateBank(
        "dev",
        {"BIND": ("Every day the old {person} mends the gate at noon.",)},
        {"q": ("Say who keeps the {thing} by {place}.",)},
    )
    assert limits.between_splits({"train": train, "dev": dev}) == {
        "splits": ["train", "dev"],
        "not_compared": ["sealed"],
        "shared_phrases": {
            "train and dev": {
                "statements": {"4": 4, "5": 3, "6": 2, "7": 1, "8": 0},
                "questions": {"4": 1, "5": 0, "6": 0, "7": 0, "8": 0},
            }
        },
    }


def test_only_the_gold_in_the_question_is_judged_in_one_world(
    worlds, counter, monkeypatch  # noqa: F811
):
    """세계 하나에서는 꼴만 보는 규칙이 되묻기를 모두 보류해도 0으로 끝난다: 값만 낸다. 판정하는 수는
    `gold_in_question` 하나이고, 문턱이 없는 값은 무엇이든 점검이 그대로다."""

    def told(audit) -> dict:
        return report.document("world", audit.checks, **audit.about())

    folder = next(iter(worlds.values()))
    now = told(audit_world(folder.path, counter))
    hold = now["known_limits"]["cells"]["obs/over2"]["form_hold"]["ask_back"]
    assert (0 < hold["held"] < hold["items"]) and hold["items"] == 10
    assert (now["exit_code"], now["failed"]) == (report.EXIT_OK, [])
    worst = copy.deepcopy(now["known_limits"]) | {"failed": ["everything"], "exit_code": 1}
    for cell in worst["cells"].values():
        for key in ("question_color", "form_hold", "person_options", "cue_by_family"):
            cell[key] = "anything"
    monkeypatch.setattr(limits, "of_world", lambda world: worst)
    then = told(audit_world(folder.path, counter))
    assert then.pop("known_limits") == worst and now.pop("known_limits")
    assert then == now

    for cell in worst["cells"].values():
        for row in cell["form_hold_rules"].values():
            row["ask_back"]["held"], row["answerable"]["held"] = row["ask_back"]["items"], 0
    held = told(audit_world(folder.path, counter))
    checks = {check["name"]: check for check in held["checks"]}
    assert (held["exit_code"], held["failed"]) == (report.EXIT_OK, [])
    assert checks["form-hold"]["status"] == "REPORT"
    assert checks["form-hold"]["value"]["cells"]["obs/over2"]["any"]["difference"] == 1
    worst["cells"]["obs/over2"]["gold_in_question"]["found"] = 1
    said = told(audit_world(folder.path, counter))
    assert (said["exit_code"], said["failed"]) == (report.EXIT_FAIL, ["question-color"])
    (surface,) = [check for check in now["checks"] if check["name"] == "L3"]
    assert "does not mean that nothing is solvable without the information" in surface["criterion"]
    assert "known_limits" in surface["criterion"]

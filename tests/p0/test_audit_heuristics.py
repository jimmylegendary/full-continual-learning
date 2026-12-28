"""표면 휴리스틱(L3): 규칙마다 손으로 센 점수, 기준을 거는 모집단, 재는지 확인하는 심은 묶음.

생성한 세계의 점수가 기준 안에 있는지는 전수 검사(test_preflight.py)가 다섯 세계를 합쳐 본다.
"""

from __future__ import annotations

from collections import Counter
from fractions import Fraction

import pytest

from fcl.bench.audit import report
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
from fcl.contracts import vocab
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

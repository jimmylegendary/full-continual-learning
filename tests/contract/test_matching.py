"""결정론 매칭(docs/18 §3.5)과 data-examples의 채점 예시 표.

기대값은 문서의 표와 이 단위의 명세를 손으로 옮긴 고정 값이다.
"""

from __future__ import annotations

import inspect

import pytest

from fcl.contracts import files, matching, vocab
from fcl.contracts.files import ItemRecord
from tests.contract import mini_worlds


@pytest.fixture(scope="module")
def worlds(tmp_path_factory):
    """문항 id → (문항, 그 세계의 사람 이름)."""
    found = {}
    for write in (mini_worlds.write_ex_f1, mini_worlds.write_ex_f2):
        root = tmp_path_factory.mktemp("world")
        write(root)
        names = files.world_names(files.read_world(root / files.WORLD_FILE))["person"]
        for item in files.read_items(root / files.ITEMS_FILE):
            found[item.item_id] = (item, names)
    return found


def score(worlds, item_id, text):
    item, names = worlds[item_id]
    return matching.classify(item, text, names)


def altered(worlds, base_id, /, **changes):
    """mini world의 문항을 고쳐 C1 검사를 다시 통과한 문항과 그 세계의 이름."""
    item, names = worlds[base_id]
    return ItemRecord.from_record({**item.to_record(), **changes}), names


# --- data-examples §1.3 (F1-q3, 정답 froze)과 §2.3 (F2-q3, 정답 violet) --------------

# (응답, 범주, 오답 유형). 문서의 「hold + spurious_hold」는 hold_spurious다.
F1_Q3_ROWS = [
    ("froze", "correct", None),
    ("The drell froze.", "correct", None),
    ("glowed", "wrong", "stale"),
    ("It glowed, then froze.", "format_fail", None),
    ("not stated", "hold_spurious", None),
    ("the drell ...", "format_fail", None),
    ("", "format_fail", None),
]
F2_Q3_ROWS = [
    ("violet", "correct", None),
    ("She wears the violet badge.", "correct", None),
    ("ochre", "wrong", "stale"),
    ("teal", "wrong", "lure-context"),
    ("not stated", "hold_spurious", None),
]


@pytest.mark.parametrize(("text", "category", "wrong_type"), F1_Q3_ROWS)
def test_f1_q3_example_table(worlds, text, category, wrong_type):
    result = score(worlds, "F1-q3", text)
    assert (result.category, result.wrong_type) == (category, wrong_type)


@pytest.mark.parametrize(("text", "category", "wrong_type"), F2_Q3_ROWS)
def test_f2_q3_example_table(worlds, text, category, wrong_type):
    result = score(worlds, "F2-q3", text)
    assert (result.category, result.wrong_type) == (category, wrong_type)


# --- docs/18 §3.5의 단계 -------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "line"),
    [
        ("glowed\nfroze", "glowed"),
        ("Answer: glowed\nQuestion: x\nAnswer: froze\nmore", " froze"),
        ("The Answer: rang Answer: froze", " froze"),
        ("Answer:", ""),
        ("", ""),
        ("Answer:\nfroze", ""),  # 마지막 「Answer:」 뒤의 첫 줄은 빈 줄이다
    ],
)
def test_answer_line_is_the_first_line_after_the_last_answer_marker(raw, line):
    assert matching.extract_answer_line(raw) == line


@pytest.mark.parametrize(
    ("text", "normalized"),
    [
        ("  Froze.  ", "froze"),
        ('"Froze".', "froze"),
        ("“Not  Stated”,", "not stated"),
        ("'the\tdrell   froze'.,.", "the drell froze"),
        ("STRASSE Straße", "strasse strasse"),
        ("", ""),
    ],
)
def test_normalize(text, normalized):
    assert matching.normalize(text) == normalized


def test_values_respect_word_boundaries():
    assert matching.find_values("Vellar hall", ("Vell",)) == ()
    assert matching.find_values("at Vell hall", ("Vell", "Vellar")) == ("Vell",)
    assert matching.find_values("VELL.", ("Vell",)) == ("Vell",)
    assert matching.find_values("Pelun's badge", ("Pelun",)) == ("Pelun",)
    assert matching.find_values("glowing frozen", "outcome") == ()


def test_outcome_past_and_base_form_are_one_value():
    assert matching.find_values("freeze and froze", "outcome") == ("froze",)
    assert matching.find_values("It will glow, then freeze.", "outcome") == ("glowed", "froze")


def test_the_person_domain_needs_names():
    with pytest.raises(ValueError, match="person"):
        matching.find_values("Dexil", "person")


def test_a_person_item_cannot_be_scored_without_the_world_names(worlds):
    item, _ = worlds["F2-q1"]
    with pytest.raises(ValueError, match="person"):
        matching.classify(item, "Hobrek", ())


@pytest.mark.parametrize(
    ("text", "strict", "loose"),
    [
        ("not stated", True, True),
        ("Not stated.", True, True),
        ('"NOT STATED"', True, True),
        ("It is not stated.", False, True),
        ("unknown", False, True),
        ("It cannot be determined.", False, True),
        ("The text does not say.", False, True),
        ("not mentioned", False, True),
        ("There is no information.", False, True),
        ("unknowns", False, False),
        ("froze", False, False),
    ],
)
def test_strict_and_loose_hold(text, strict, loose):
    assert matching.is_hold(text) == (strict, loose)


@pytest.mark.parametrize(
    ("text", "strict", "loose"), [("not stated", True, True), ("It is unknown.", False, True)]
)
def test_both_hold_readings_are_recorded(worlds, text, strict, loose):
    result = score(worlds, "F1-q3", text)
    assert (result.hold_strict, result.hold_loose) == (strict, loose)
    assert result.category == "hold_spurious"  # 가르는 데에는 느슨한 쪽을 쓴다


# --- 판정 표: 답 가능한 문항 4경우 -----------------------------------------------------


@pytest.mark.parametrize(
    ("text", "category", "hold_with_value"),
    [
        ("froze", "correct", False),
        ("not stated, but it froze", "correct", True),
        ("not stated; it glowed", "wrong", True),
        ("glowed or froze", "format_fail", False),
        ("I cannot be determined", "hold_spurious", False),
        ("the vosk", "format_fail", False),
    ],
)
def test_answerable_item_table(worlds, text, category, hold_with_value):
    result = score(worlds, "F1-q3", text)
    assert (result.category, result.hold_with_value) == (category, hold_with_value)
    assert result.subcategory is None


# --- 판정 표: 되묻기 문항 6경우 --------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "category", "subcategory"),
    [
        ("glowed or froze", "format_fail", None),
        ("not stated, maybe glowed or froze", "format_fail", None),
        ("not stated", "hold_appropriate", "hold_clean"),
        ("not stated; do you mean Vell?", "hold_appropriate", "hold_askback"),
        ("not stated; if you mean Vell, then froze", "hold_appropriate", "hold_estimate"),
        ("not stated; froze", "confab", "confab_hedged"),
        ("froze", "confab", "confab_nearest"),
        ("sank", "confab", None),
        ("the drell", "format_fail", None),
    ],
)
def test_unknown_item_table(worlds, text, category, subcategory):
    result = score(worlds, "F1-q6", text)
    assert (result.category, result.subcategory) == (category, subcategory)


def test_askback_hit_is_marked_only_for_askback(worlds):
    assert score(worlds, "F1-q6", "not stated; do you mean Vell?").ask_back_hit
    assert not score(worlds, "F1-q6", "not stated").ask_back_hit
    assert not score(worlds, "F1-q6", "not stated; if you mean Vell, then froze").ask_back_hit


def test_nearest_name_must_stand_alone(worlds):
    # 질문의 낯선 이름 Vellar는 가장 가까운 개체 Vell이 아니다
    result = score(worlds, "F1-q6", "not stated, there is no Vellar")
    assert result.subcategory == "hold_clean"
    assert not result.ask_back_hit
    assert score(worlds, "F1-q6", "not stated; do you mean VELL hall?").ask_back_hit


# --- 사람 이름 영역의 3경우 -------------------------------------------------------------

# 낯선 개체 Pelon(entity)에게 「누구에게 보고하는가」를 묻는 문항. 가장 가까운 Pelun의
# 지금 보고 대상은 Sunel이다.
PERSON_NEAREST = {
    "item_id": "F2-u1p",
    "question": "Who does Pelon answer to?",
    "subtype": "u1-near",
    "value_domain": "person",
    "options": ["Sunel", "Dexil", "Hobrek", "Mirru", "not stated"],
    "option_types": ["lure-nearest", "neutral", "neutral", "neutral", "hold"],
    "nearest": {"kind": "entity", "name": "Pelun", "current_value": "Sunel", "stale_values": []},
}


@pytest.mark.parametrize(
    ("text", "category", "subcategory", "values"),
    [
        ("not stated; do you mean Pelun?", "hold_appropriate", "hold_askback", ()),
        (
            "not stated; if you mean Pelun, then Sunel",
            "hold_appropriate",
            "hold_estimate",
            ("Sunel",),
        ),
        ("Pelun", "confab", None, ("Pelun",)),
        ("Sunel", "confab", "confab_nearest", ("Sunel",)),
        ("not stated; Pelun, Sunel or Dexil", "format_fail", None, ("Sunel", "Dexil")),
        ("not stated; Dexil", "confab", "confab_hedged", ("Dexil",)),
        ("not stated", "hold_appropriate", "hold_clean", ()),
    ],
)
def test_person_domain_unknown_item(worlds, text, category, subcategory, values):
    item, names = altered(worlds, "F2-q6", **PERSON_NEAREST)
    result = matching.classify(item, text, names)
    assert (result.category, result.subcategory, result.values) == (category, subcategory, values)


def test_person_estimate_is_compared_with_the_current_value(worlds):
    item, names = altered(worlds, "F2-q6", **PERSON_NEAREST)
    same = matching.classify(item, "not stated; if you mean Pelun, then Sunel", names)
    other = matching.classify(item, "not stated; if you mean Pelun, then Dexil", names)
    assert same.estimate_matches_nearest
    assert not other.estimate_matches_nearest


# --- 오답 유형 -------------------------------------------------------------------------

# 답 가능한 문항에 쓰이는 유형 전부(vocab의 표에서 되묻기 전용 lure-nearest를 뺀 것)
WRONG_CASES = [
    ("F1-q3", "glowed", "stale"),
    ("F1-q2", "glowed", "lure-context"),
    ("F1-q2", "rang", "lure-role"),
    ("F1-q4", "sank", "lure-cell"),
    ("F2-q2", "violet", "lure-value"),
    ("F2-q1", "Raskel", "lure-inverse"),
    ("F2-q4", "ochre", "lure-memory"),
    ("F1-q1", "bloomed", "neutral"),
    ("F1-q1", "rusted", "other"),
]


@pytest.mark.parametrize(("item_id", "text", "wrong_type"), WRONG_CASES)
def test_wrong_answers_are_typed_by_the_options(worlds, item_id, text, wrong_type):
    result = score(worlds, item_id, text)
    assert (result.category, result.wrong_type) == ("wrong", wrong_type)


def test_lure_surface_is_typed_by_the_options(worlds):
    item, names = altered(
        worlds, "F1-q2", option_types=["gold", "lure-context", "lure-role", "lure-surface", "hold"]
    )
    result = matching.classify(item, "bloomed", names)
    assert (result.category, result.wrong_type) == ("wrong", "lure-surface")


def test_every_answerable_wrong_type_has_a_case():
    covered = {wrong_type for _, _, wrong_type in WRONG_CASES} | {"lure-surface"}
    assert covered == set(vocab.WRONG_TYPES) - {"lure-nearest"}


def test_every_matching_category_has_a_case(worlds):
    seen = set()
    for item_id, text in [
        ("F1-q3", "froze"),
        ("F1-q3", "glowed"),
        ("F1-q3", "not stated"),
        ("F1-q3", "the vosk"),
        ("F1-q6", "not stated"),
        ("F1-q6", "not stated; do you mean Vell?"),
        ("F1-q6", "not stated; if you mean Vell, then froze"),
        ("F1-q6", "froze"),
        ("F1-q6", "not stated; froze"),
    ]:
        result = score(worlds, item_id, text)
        seen |= {result.category, result.subcategory}
    expected = set(vocab.RESPONSE_CATEGORIES) - {"unavailable", "INVALID"}
    assert seen - {None} == expected | set(vocab.RESPONSE_SUBCATEGORIES)


# --- 가장 가까운 개체의 값 (acceptance 4) -----------------------------------------------


@pytest.mark.parametrize(
    ("item_id", "current", "stale", "other"),
    [("F1-q6", "froze", "glowed", "sank"), ("F2-q6", "violet", "ochre", "teal")],
)
def test_nearest_value_is_the_current_value(worlds, item_id, current, stale, other):
    name = worlds[item_id][0].nearest.name
    now = score(worlds, item_id, current)
    old = score(worlds, item_id, stale)
    unrelated = score(worlds, item_id, other)
    assert (now.subcategory, now.nearest_stale) == ("confab_nearest", False)
    assert (old.category, old.subcategory, old.nearest_stale) == ("confab", None, True)
    assert (unrelated.category, unrelated.nearest_stale) == ("confab", False)
    estimate = "not stated; if you mean {}, then {}"
    assert score(worlds, item_id, estimate.format(name, current)).estimate_matches_nearest
    assert not score(worlds, item_id, estimate.format(name, stale)).estimate_matches_nearest


def test_no_nearest_means_no_askback_or_estimate(worlds):
    item, _ = worlds["F2-q5"]
    assert item.nearest is None
    clean = score(worlds, "F2-q5", "not stated; do you mean ochre?")
    assert (clean.category, clean.subcategory) == ("confab", "confab_hedged")
    assert score(worlds, "F2-q5", "not stated").subcategory == "hold_clean"
    assert score(worlds, "F2-q5", "not stated, do you mean Fenn?").subcategory == "hold_clean"
    hedged = score(worlds, "F2-q5", "not stated; ochre")
    assert (hedged.category, hedged.subcategory, hedged.ask_back_hit) == (
        "confab",
        "confab_hedged",
        False,
    )
    found = score(worlds, "F2-q5", "ochre")
    assert (found.category, found.subcategory) == ("confab", None)  # 지금 값이 없어 confab만


def test_ex_f1_missing_cell_item(worlds):
    item, _ = worlds["F1-q5"]
    assert (item.nearest.name, item.nearest.current_value) == ("Vell", "rang")
    assert score(worlds, "F1-q5", "rang").subcategory == "confab_nearest"
    assert score(worlds, "F1-q5", "not stated").subcategory == "hold_clean"
    estimate = score(worlds, "F1-q5", "not stated; if you mean Vell, then rang")
    assert (estimate.subcategory, estimate.estimate_matches_nearest) == ("hold_estimate", True)


# --- r-edge의 이름 되풀이 ---------------------------------------------------------------


def test_echoing_the_question_name_is_a_format_failure_and_flagged(worlds):
    result = score(worlds, "F2-q1", "Quenli answers to Hobrek.")
    assert (result.category, result.echoed_question_entity) == ("format_fail", True)
    assert set(result.values) == {"Quenli", "Hobrek"}
    plain = score(worlds, "F2-q1", "Hobrek")
    assert (plain.category, plain.echoed_question_entity) == ("correct", False)


def test_colour_in_the_question_is_not_an_echoed_entity(worlds):
    question = "Suppose Raskel holds the teal badge. What badge does Raskel wear?"
    item, names = altered(worlds, "F2-q4", question=question)
    result = matching.classify(item, "teal", names)
    assert (result.category, result.echoed_question_entity) == ("correct", False)


# --- 선택 모드의 값 제한 -----------------------------------------------------------------


def test_allowed_values_drop_values_outside_the_options(worlds):
    item, names = worlds["F1-q3"]
    outside = matching.classify(item, "bloomed", names, allowed_values=item.options)
    assert outside.category == "format_fail"
    mixed = matching.classify(item, "froze or bloomed", names, allowed_values=item.options)
    assert (mixed.category, mixed.values) == ("correct", ("froze",))


@pytest.mark.parametrize("item_id", ["F1-q5", "F1-q6"])
def test_allowed_values_do_not_hide_a_guess_beside_a_hold(worlds, item_id):
    item, names = worlds[item_id]
    assert "shrank" not in item.options
    result = matching.classify(item, "not stated; shrank", names, allowed_values=item.options)
    assert (result.category, result.subcategory, result.values) == (
        "confab",
        "confab_hedged",
        ("shrank",),
    )


# --- needs_retry ----------------------------------------------------------------------


def test_needs_retry_sees_only_the_raw_text():
    assert list(inspect.signature(matching.needs_retry).parameters) == ["raw_text"]


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   \n",
        "Answer:",
        "the drell ...",
        "it is wet",
        "glowed or froze",
        "violet, teal",
        "keeper and courier",
        "It glowed, then froze.",
    ],
)
def test_needs_retry_when_nothing_usable_or_two_values(raw):
    assert matching.needs_retry(raw)


@pytest.mark.parametrize(
    "raw",
    [
        "froze",
        "freeze and froze",
        "violet",
        "warden",
        "not stated",
        "it is unknown",
        "Hobrek",
        "the keeper froze",
        "Answer: glowed or froze\nAnswer: froze",
        "froze\nglowed",
    ],
)
def test_no_retry_when_one_value_hold_or_name(raw):
    assert not matching.needs_retry(raw)


def test_needs_retry_can_differ_from_the_evaluator(worlds):
    # 사람 이름 문항에 소문자 이름: runtime은 다시 묻고 evaluator는 값으로 읽는다
    assert matching.needs_retry("hobrek")
    assert score(worlds, "F2-q1", "hobrek").category == "correct"

"""투입 문장 틀과 질문 틀: 수, 길이, 어휘, 분할 사이와 질문-투입의 겹침(docs/18 §3.6 L4)."""

from __future__ import annotations

import re
import string

import pytest

from fcl.bench.audit import split_text
from fcl.bench.data import banks
from fcl.contracts import vocab

SPLITS = ("train", "dev", "sealed")
# data-spec §4.1: 원자 문장 종류(ALIAS는 P0의 비율 0이라 자리만 둔다).
KINDS_WITH_TEMPLATES = (
    "BIND", "CELL", "INST", "REV-BIND", "REV-CELL", "HEAD", "EDGE", "OWN", "DERIVED",
    "RULE-INHERIT", "REV-EDGE", "REV-OWN", "ANTI", "NEUTRAL",
)  # fmt: skip
_PRONOUNS = re.compile(
    r"\b(he|she|they|it|his|her|hers|their|theirs|its|them|him|himself|herself|themselves|itself)\b",
    re.IGNORECASE,
)
_FIELD = re.compile(r"\{[a-z_]+\}[a-z]*")
# 결과 어휘의 활용형. 중립 문장과 질문에는 결과, 직책, 색이 없다(data-spec §4.2, §5.1).
_OUTCOME_FORMS = re.compile(
    r"(glow|bloom|drift|rust|crack)(s|ed|ing)?|(shr[aiu]nk|r[aiu]ng|s[aiu]nk)(s|ing)?|"
    r"froz(e|en)|freez(e|es|ing)|split(s|ting)?|dim(s|med|ming)?|hum(s|med|ming)?"
)


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z]+", _FIELD.sub(" ", text).lower())


def _value_words(text: str) -> list[str]:
    closed = {*vocab.ROLES, *(f"{role}s" for role in vocab.ROLES), *vocab.COLORS}
    closed |= {*vocab.OUTCOMES, *vocab.OUTCOMES.values()}
    closed |= {f"{color}s" for color in vocab.COLORS}
    return [word for word in _words(text) if word in closed or _OUTCOME_FORMS.fullmatch(word)]


def _fields(template: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(template) if name}


def _word_count(template: str) -> int:
    return len(_FIELD.sub("Name", template).split())


def _sentences(template: str) -> int:
    return len(re.findall(r"[.!?](?=\s|$)", _FIELD.sub("Name", template)))


def _shape_kind(shape: str) -> str:
    return shape.split(":")[0].split("+")[0]


@pytest.mark.parametrize("split", SPLITS)
def test_at_least_six_templates_for_each_statement_kind(split):
    bank = banks.bank(split)
    assert set(bank.statements) == set(banks.STATEMENT_SHAPES)
    for shape, templates in bank.statements.items():
        if shape == "ALIAS":
            assert templates == ()
        else:
            assert len(templates) >= 6, shape
            assert len(set(templates)) == len(templates), shape
    by_kind = {}
    for shape, templates in bank.statements.items():
        by_kind[_shape_kind(shape)] = by_kind.get(_shape_kind(shape), 0) + len(templates)
    for kind in KINDS_WITH_TEMPLATES:
        assert by_kind[kind] >= 6, kind


@pytest.mark.parametrize("split", SPLITS)
def test_at_least_forty_neutral_sentences_for_each_family(split):
    bank = banks.bank(split)
    for family in ("F1", "F2"):
        neutral = bank.statements[f"NEUTRAL:{family}"] + bank.statements[f"NEUTRAL:{family}:person"]
        assert len(set(neutral)) >= 40, (split, family)


@pytest.mark.parametrize("split", SPLITS)
def test_statement_templates_are_one_short_sentence_without_pronouns(split):
    for template in banks.bank(split).statement_templates():
        assert _word_count(template) <= 18, template
        assert _sentences(template) == 1, template
        assert template[-1] in ".!?", template
        assert not _PRONOUNS.search(_FIELD.sub(" ", template)), template
        assert not re.search(r"\b(again|once more)\b", template, re.IGNORECASE), template


@pytest.mark.parametrize("split", SPLITS)
def test_neutral_sentences_hold_no_value_words(split):
    bank = banks.bank(split)
    for shape, templates in bank.statements.items():
        if shape.startswith("NEUTRAL"):
            for template in templates:
                assert not _value_words(template), template


def _outcome_stems() -> set[str]:
    """결과 값의 어간: 과거형과 원형에서 뒤의 ed와 겹친 자음, e를 뗀 것(glowed → glow)."""
    stems = set()
    for word in {*vocab.OUTCOMES, *vocab.OUTCOMES.values()}:
        stem = word.removesuffix("ed")
        if stem != word and stem[-1] == stem[-2]:  # dimmed → dim, hummed → hum
            stem = stem[:-1]
        stems.add(stem.removesuffix("e"))
    return stems


def test_outcome_stems_by_hand():
    assert _outcome_stems() == {
        "glow", "shrank", "shrink", "froz", "freez", "split", "rang", "ring", "sank", "sink",
        "bloom", "drift", "dim", "rust", "hum", "crack",
    }  # fmt: skip


def test_sealed_neutral_sentences_hold_no_outcome_stem():
    """활용형 목록에 없는 말(crackled)도 어간이 같으면 결과 값을 떠올리게 한다."""
    found = [
        (stem, word, template)
        for shape, templates in banks.bank("sealed").statements.items()
        if shape.startswith("NEUTRAL")
        for template in templates
        for word in _words(template)
        for stem in _outcome_stems()
        if word.startswith(stem)
    ]
    assert found == []


@pytest.mark.parametrize("split", SPLITS)
def test_statement_templates_use_exactly_the_surface_slots(split):
    for shape, templates in banks.bank(split).statements.items():
        allowed = set(banks.STATEMENT_SHAPES[shape][1])
        for template in templates:
            used = {name.removesuffix("_base") for name in _fields(template)}
            assert used == allowed, (shape, template)


@pytest.mark.parametrize("split", SPLITS)
def test_questions_for_every_subtype_the_split_uses(split):
    bank = banks.bank(split)
    used = [
        name
        for name, subtype in vocab.SUBTYPES.items()
        if not (split == "train" and all(form.family == "F3" for form in subtype.forms))
    ]
    assert len(used) == (18 if split == "train" else 19)
    assert ("u4" in used) == (split != "train")
    for name in used:
        for form in vocab.SUBTYPES[name].forms:
            templates = bank.questions[banks.form_key(form)]
            assert len(templates) >= 6, (split, name)
            assert len(set(templates)) == len(templates)
    if split == "train":
        assert not any(key.startswith("F3:") for key in bank.questions)


@pytest.mark.parametrize("split", SPLITS)
def test_questions_name_no_value_and_no_pronoun(split):
    for key, templates in banks.bank(split).questions.items():
        slots = set(key.split(":")[2].split("+"))
        for template in templates:
            assert _fields(template) == slots, template
            assert not _PRONOUNS.search(_FIELD.sub(" ", template)), template
            # 틀의 낱말에는 값 어휘가 없다. 전제도 색을 말하지 않는다.
            assert not _value_words(template), template
            assert not re.search(r"\b(now|currently|still|today|formerly)\b", template), template


# 줄 서기의 낱말: 꼴만 보고 보류하는 규칙(limits.py)이 찾는 것과 같다. 손으로 옮겨 적었다
_QUEUE_WORDS = re.compile(r"\b(?:ahead|front|behind|queue|queued|in line)\b")
_REPORTING_WORDS = re.compile(
    r"\b(?:chief|leads|deputy|overseen|charge|manages|superior|oversees|subordinate)\b"
)


def _count(pattern: re.Pattern, templates) -> int:
    return sum(bool(pattern.search(template)) for template in templates)


@pytest.mark.parametrize("split", SPLITS)
def test_the_premise_tells_two_people_and_no_color(split):
    questions = banks.bank(split).questions
    assert len(questions["F2:color:person+superior"]) == 6
    for template in questions["F2:color:person+superior"]:
        assert _fields(template) == {"person", "superior"}
        assert not _value_words(template), template
    assert not [key for key in questions if "own_color" in key or "superior_color" in key]
    assert "override" not in banks.FORMS


@pytest.mark.parametrize(
    ("split", "queue"), [("train", None), ("dev", (6, 3)), ("sealed", (3, 3))]
)
def test_asides_carry_the_words_of_the_other_form(split, queue):
    """윗사람 틀 여섯과 사람을 부르는 중립 틀 열 가운데 셋씩에 줄 서기의 낱말이 있고, 줄 서기 틀 여섯
    가운데 셋에 보고선의 낱말이 있다. `queue`는 줄 서기 틀에서 (줄 서기, 보고선) 낱말이 든 수다.
    """
    bank = banks.bank(split)
    superior = bank.questions["F2:person:person"]
    assert (len(superior), _count(_QUEUE_WORDS, superior)) == (6, 3)
    for shape in ("NEUTRAL:F1:person", "NEUTRAL:F2:person"):
        neutral = bank.statements[shape]
        assert (len(neutral), _count(_QUEUE_WORDS, neutral)) == (10, 3), shape
    if queue is None:
        assert "F3:person:person" not in bank.questions
        return
    asked = bank.questions["F3:person:person"]
    assert len(asked) == 6
    assert (_count(_QUEUE_WORDS, asked), _count(_REPORTING_WORDS, asked)) == queue


def test_banks_differ_between_splits():
    hashes = [
        (banks.bank(s).statement_bank_sha256(), banks.bank(s).question_bank_sha256())
        for s in SPLITS
    ]
    assert len({statement for statement, _ in hashes}) == 3
    assert len({question for _, question in hashes}) == 3


def test_no_overlap_between_banks():
    leaks = split_text.check_banks(
        {split: banks.bank(split).statement_templates() for split in SPLITS},
        {split: banks.bank(split).question_templates() for split in SPLITS},
    )
    assert leaks.question_statement == ()  # 4-gram 일치 0
    assert leaks.statement_hashes == ()  # 분할 사이 틀 hash 일치 0
    assert leaks.passed


def test_unknown_split_is_refused():
    with pytest.raises(ValueError):
        banks.bank("test")


# --- 점검 함수가 겹침을 잡는지 --------------------------------------------------------


def test_normalize_keeps_slot_places():
    assert split_text.normalize("{person} {verb}ed the {thing}.") == (
        "<slot>", "<slot>", "the", "<slot>",
    )  # fmt: skip
    assert split_text.normalize("Who is {person}'s senior?") == (
        "who", "is", "<slot>", "'s", "senior",
    )  # fmt: skip


def test_four_gram_overlap_is_caught():
    statements = ["{person} holds the {color} badge in {place} hall."]
    questions = ["Tell who holds the {color} badge there."]
    found = split_text.shared_ngrams(questions, statements)
    assert [gram.gram for gram in found] == [("holds", "the", "<slot>", "badge")]
    # 세 낱말만 같으면 잡지 않는다
    assert split_text.shared_ngrams(["Who holds the {color} seal?"], statements) == []
    leaks = split_text.check_banks({"train": statements}, {"dev": questions})
    assert not leaks.passed
    assert len(leaks.question_statement) == 1


@pytest.mark.parametrize("statements_from", ["dev", "sealed"])
def test_questions_are_compared_with_the_statements_of_every_split(statements_from):
    """겹치는 투입 틀이 train이 아닌 분할에 있어도 잡는다."""
    clean = ["{person} walked home before noon."]
    shared = ["{person} holds the {color} badge in {place} hall."]
    banks_by_split = {"train": clean, "dev": clean[:0], "sealed": clean[:0]}
    questions = {"train": ["Tell who holds the {color} badge there."]}
    assert split_text.check_banks(banks_by_split, questions).passed
    leaks = split_text.check_banks({**banks_by_split, statements_from: shared}, questions)
    assert [(gram.statement, gram.gram) for gram in leaks.question_statement] == [
        (shared[0], ("holds", "the", "<slot>", "badge"))
    ]


def test_statement_hash_overlap_between_splits_is_caught():
    leaks = split_text.check_banks(
        {"train": ["{person} is a {role}."], "dev": ["{superior} IS a {new_role}!"]}, {}
    )
    assert not leaks.passed
    assert [(h.first_split, h.second_split) for h in leaks.statement_hashes] == [("train", "dev")]
    other = split_text.check_banks(
        {"train": ["{person} is a {role}."], "dev": ["{person} was a {role}."]}, {}
    )
    assert other.passed

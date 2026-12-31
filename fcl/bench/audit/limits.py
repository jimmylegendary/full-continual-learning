"""알려진 한계(`known_limits`): 정보를 읽지 않거나 꼴만 보고 풀리는 문항이 몇인가.

이 모듈은 세기만 하고 판정하지 않는다. 여러 세계를 합칠 수 있게 비율이 아니라 수를 적는다. 아래의 앞의
셋(`gold_in_question`, `form_hold_rules`, `form_share`)은 `shortcuts`가 문턱에 견주어 판정하고, 나머지는
어떤 점검의 상태에도 종료 코드에도 들지 않는다. L3의 통과는 기준이 걸린 규칙(`heuristics.LIMITS`)이
기준 안이라는 뜻일 뿐이라, 그 밖에 알려진 길을 여기서 함께 낸다.

세계 하나의 값(`of_world`):

- `gold_in_question`: transfer 문항의 수(`items`)와, 그 가운데 정답이 질문에 낱말로 나오는 수(`found`).
  언급은 L3와 같게 센다(`heuristics.words`: 소문자의 낱말 단위, 결과 어휘의 두 꼴은 같은 값)
- `form_hold_rules`: 꼴만 보고 보류하는 규칙 넷(`hold_rules`)과, 넷 가운데 하나라도 걸리는 것(`any`)마다
  되묻기 문항과 답할 수 있는 문항의 수와 보류한 수
- `form_share`: 질문의 꼴의 묶음 여덟(`BUNDLES`)마다 문항 수와 그 가운데 되묻기의 수. 꼴은 문항의 바탕
  파일에서 정한다. 그 파일이 없는 예시 세계는 null이다
- `question_color`: 질문에 나온 선택지를 그대로 답하는 규칙. 자기 값 선택지 가운데 질문의 낱말로 나오는
  것이 정확히 하나면 그것을 답하고 아니면 답하지 않는다. 전제 문항(t-premise, t-override), 그 밖의
  transfer 문항, 그 밖의 과제 종류로 갈라 문항 수, 답을 낸 수, 맞힌 수를 적는다
- `form_hold`: 규칙 넷 가운데 하나라도 걸리면 보류하는 것(`holds`). `form_hold_rules`의 `any`와 같은 값이다
- `person_options`: 사람을 고르는 문항의 값 선택지 가운데 그 칸까지의 글에 한 번도 나오지 않는 것.
  정답과 오답을 가른다. 되묻기 문항의 값 선택지는 모두 오답이다
- `cue_by_family`: L3의 cue-co-occurrence를 과제 종류와 가족으로 가른 것. `points`는 문항마다의 점수의
  합을 소수 넷째 자리로 반올림한 것이다. 두 가족의 `points`의 합을 문항 수의 합으로 나누면 반올림의
  차 안에서 L3의 그 모집단의 점수다. 반올림하지 않은 합은 L3의 `transfer_cue`에 있다
- `gold_position`: 답할 수 있는 문항의 정답이 값 선택지의 몇째인가. 자리 넷의 문항 수다(칸으로 가르지
  않는다)
- `piece_hold_cues`: 칸마다 조각 단위 보류 표지 넷(`twice`, `name_first`, `once`, `never_alone`)과 앞
  셋의 합(`any`). learner 조각 원문만으로 세어 `ask_back`과 `answerable`마다 원시 수를 적는다
- `color_option_balance`: 세계 단위 색 선택지 균형. 답 가능한 색 문항을 세계당 한 번 세어 색마다
  선택지 포함 수(`offered`)와 정답 수(`gold`)를 적는다

분할 사이의 값(`between_splits`): 두 분할의 틀에 함께 있는 4~8낱말 구의 수.

규칙(`answer_from_question`, `hold_rules`, `holds`)은 learner의 레코드만 받는다. 정답 쪽의 레코드는 결과를 가르고
맞았는지 셀 때만 쓴다. 이 규칙들의 낱말은 ASCII 글자가 이어진 토막이고 대소문자를 가린다.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from fractions import Fraction
from itertools import combinations

from fcl.bench.audit.heuristics import populations, score, words
from fcl.bench.audit.load import AuditWorld
from fcl.bench.audit.split_text import ngrams, normalize
from fcl.bench.data import wordlists
from fcl.bench.data.banks import FORMS, form_key
from fcl.bench.data.replay import question_forms
from fcl.contracts import files, vocab

PREMISES = ("t-premise", "t-override")  # 새 사람을 윗사람 아래에 놓고 그 badge를 묻는 하위유형
PHRASE_LENGTHS = (4, 5, 6, 7, 8)
HOLD_RULES = ("queue-words", "new-name", "apart", "known-person-role")
ANY = "any"  # 규칙 넷 가운데 하나라도
PIECE_HOLD_CUES = ("twice", "name_first", "once", "never_alone", ANY)
# 질문 꼴의 key → 묶음. superior와 queue는 묻는 값과 slot이 같아 한 묶음으로 센다
_BUNDLE_OF = {
    key: "superior+queue" if alias in ("superior", "queue") else alias
    for alias, key in FORMS.items()
}
BUNDLES = tuple(dict.fromkeys(_BUNDLE_OF.values()))

_WORD = re.compile(r"[A-Za-z]+")
_SENTENCE_START = re.compile(r"(?:^|[.?!])\s*$")
_PLACE = re.compile(r"\b([A-Z][a-z]+) (?:hall|house)\b")
_QUEUE = re.compile(r"\b(?:ahead|front|behind|queue|queued|in line)\b")
_OBS_HEADER = re.compile(r"^\[Day \d+\] [A-Za-z]+ (?:hall|house)\.\s*")
_SENTENCE_END = re.compile(r"[.?!]")
_DETERMINERS = frozenset({"a", "an", "the", "one", "some", "that"})
_OBS_ALONE_MIN = 2
_DOC_ALONE_MIN = 10


def _non_verb_words() -> frozenset[str]:
    return (
        wordlists.common_words()
        | frozenset(vocab.ROLES)
        | frozenset(vocab.COLORS)
        | frozenset(vocab.VALUE_FORMS["outcome"])
    )


def _piece_sentences(text: str, rendering: str | None) -> int:
    """조각 원문의 문장 수. 관측 조각은 머리말 `[Day d] <장소> hall|house.`를 빼고 센다."""
    is_doc = rendering == "doc" if rendering is not None else ("\n" in text)
    body = text if is_doc else _OBS_HEADER.sub("", text, count=1)
    return len(_SENTENCE_END.findall(body))


@dataclass(frozen=True)
class Shown:
    """학습자가 한 칸까지 본 글."""

    pieces: tuple[frozenset[str], ...]  # 조각마다의 낱말
    words: frozenset[str]
    places: frozenset[str]  # 바로 뒤에 hall이나 house가 온 적이 있는 이름
    word_counts: Mapping[str, int] = ()  # type: ignore[assignment]
    first_piece: Mapping[str, int] = ()  # type: ignore[assignment]
    sentences: tuple[int, ...] = ()

    @classmethod
    def of(cls, pieces: Iterable[files.Piece], rendering: str | None = None) -> Shown:
        texts = [piece.text for piece in pieces]
        counts: Counter[str] = Counter()
        inside: list[frozenset[str]] = []
        first: dict[str, int] = {}
        sents: list[int] = []
        for idx, text in enumerate(texts):
            found = _WORD.findall(text)
            counts.update(found)
            unique = frozenset(found)
            inside.append(unique)
            for word in unique:
                first.setdefault(word, idx)
            sents.append(_piece_sentences(text, rendering))
        return cls(
            tuple(inside),
            frozenset().union(*inside),
            frozenset(name for text in texts for name in _PLACE.findall(text)),
            counts,
            first,
            tuple(sents),
        )


def plain_values(questions: Iterable[files.Question]) -> frozenset[str]:
    """세계의 선택형 문항 전부의 값 선택지 가운데 소문자로만 된 것(직책, 색, 결과의 낱말)."""
    return frozenset(
        value for question in questions for value in question.options[:-1]
        if re.fullmatch(r"[a-z]+", value)
    )  # fmt: skip


def _names(text: str, shown: Shown) -> frozenset[str]:
    """질문 글의 이름: 대문자로 시작하는 낱말. 문장의 첫 낱말은 본 글에 그 꼴로만 나올 때다."""
    found = set()
    for match in _WORD.finditer(text):
        word = match[0]
        if not word[0].isupper():
            continue
        if _SENTENCE_START.search(text, 0, match.start()):
            if word not in shown.words or word.lower() in shown.words:
                continue
        found.add(word)
    return frozenset(found)


def answer_from_question(question: files.Question) -> str | None:
    """질문에 나온 값 선택지가 정확히 하나면 그것. 아니면 답하지 않는다."""
    said = set(_WORD.findall(question.question))
    found = [value for value in question.options[:-1] if value in said]
    return found[0] if len(found) == 1 else None


def hold_rules(
    question: files.Question, shown: Shown, values: frozenset[str]
) -> dict[str, bool]:
    """꼴만 보고 보류하는 규칙마다, 이 질문이 걸리는가. `values`는 `plain_values`다.

    - `queue-words`: 줄 서기의 낱말이 있다
    - `new-name`: 새 이름(본 글에 없는 사람)이 정확히 하나이고 자기 값 선택지도 직책도 질문에 없다.
      답할 수 있든 없든 전제의 꼴 전부가 걸린다
    - `apart`: 사람과 장소를 부르는데 그 둘이 함께 든 조각이 없고 새 이름도 없다
    - `known-person-role`: 사람과 직책을 부르는데 새 이름이 없다
    """
    text = question.question
    said, options = set(_WORD.findall(text)), set(question.options[:-1])
    names = _names(text, shown)
    places = names & shown.places
    people = names - places
    new = people - shown.words
    roles = (said & values) - options
    together = any(people & piece and places & piece for piece in shown.pieces)
    return {
        "queue-words": _QUEUE.search(text) is not None,
        "new-name": len(new) == 1 and not said & options and not roles,
        "apart": bool(people and places) and not new and not together,
        "known-person-role": bool(people and roles) and not new,
    }


def holds(question: files.Question, shown: Shown, values: frozenset[str]) -> bool:
    """꼴만 보고 보류하는가: `hold_rules`의 넷 가운데 하나라도 걸린다."""
    return any(hold_rules(question, shown, values).values())


def _question_verb(text: str, shown_words: frozenset[str]) -> str | None:
    """질문에서 동작 어간을 learner 글만으로 찾는다."""
    excluded = _non_verb_words()
    tokens = list(_WORD.finditer(text))
    candidates: list[tuple[str, list[str]]] = []
    for idx, match in enumerate(tokens):
        word = match[0]
        if not word.islower() or len(word) < 4 or word in excluded:
            continue
        prev = tokens[idx - 1][0].lower() if idx > 0 else ""
        if prev in _DETERMINERS:
            continue
        stems: list[str] = []
        if word.endswith("ed") and len(word) >= 6:
            stems.append(word[:-2])
        if word.endswith("s") and len(word) >= 5:
            stems.append(word[:-1])
        stems.append(word)
        candidates.append((word, stems))
    for _, stems in candidates:
        for stem in stems:
            if stem not in excluded and (
                f"{stem}ed" in shown_words or f"{stem}s" in shown_words or stem in shown_words
            ):
                return stem
    for _, stems in candidates:
        for stem in stems:
            if stem not in excluded:
                return stem
    return None


def piece_hold_cues(
    question: files.Question, shown: Shown, rendering: str
) -> dict[str, bool]:
    """조각 단위 보류 표지 넷과 앞 셋의 합(`any`). learner 조각 원문과 질문·선택지만 본다.

    - `twice`: 색 질문에서 아는 사람이 칸까지의 글 전체에 정확히 2회 등장
    - `name_first`: 질문에 아는 사람과 장소가 함께 있고, 그 사람이 그 장소보다 앞선 조각에 처음 등장
    - `once`: 결과 질문에 장소·직책·동작이 함께 있고, 셋이 모두 든 조각이 1개 이하
    - `never_alone`: 색 또는 직책 질문에서 아는 사람이 든 조각이 모두 2문장 이상(doc은 10문장 이상)
    - `any`: `twice or name_first or once`
    """
    text = question.question
    options = set(question.options[:-1])
    is_color = bool(options) and options <= set(vocab.COLORS)
    is_role = bool(options) and options <= set(vocab.ROLES)
    is_outcome = bool(options) and options <= set(vocab.OUTCOMES)
    names = _names(text, shown)
    places = (names & shown.places) | frozenset(_PLACE.findall(text))
    people = names - places
    known = people & shown.words
    roles = set(_WORD.findall(text)) & set(vocab.ROLES)

    twice = (
        is_color and bool(known)
        and all(shown.word_counts.get(person, 0) == 2 for person in known)
    )
    name_first = bool(known and places) and any(
        shown.first_piece[person] < shown.first_piece[place]
        for person in known
        for place in places
        if person in shown.first_piece and place in shown.first_piece
    )
    once = False
    if is_outcome and places and roles:
        verb = _question_verb(text, shown.words)
        if verb is not None:
            verb_forms = {verb, f"{verb}s", f"{verb}ed"}
            role_forms = roles | {f"{role}s" for role in roles}
            together = sum(
                1 for piece in shown.pieces
                if (places & piece) and (role_forms & piece) and (verb_forms & piece)
            )
            once = together <= 1
    threshold = _DOC_ALONE_MIN if rendering == "doc" else _OBS_ALONE_MIN
    never_alone = (is_color or is_role) and bool(known) and all(
        shown.sentences[idx] >= threshold
        for person in known
        for idx, piece in enumerate(shown.pieces)
        if person in piece
    )
    return {
        "twice": twice,
        "name_first": name_first,
        "once": once,
        "never_alone": never_alone,
        ANY: twice or name_first or once,
    }


# --- 세계 하나 ------------------------------------------------------------------------


def unseen_people(items: Iterable[files.ItemRecord], cell: str, shown: Shown) -> dict:
    """사람을 고르는 문항의 값 선택지의 수와, 그 가운데 본 글에 나오지 않는 것의 수."""
    found = {side: {"options": 0, "unseen": 0} for side in ("gold", "wrong")}
    for item in items:
        if item.value_domain != "person":
            continue
        for value in item.options[:-1]:
            side = found["gold" if value == item.gold_by_cell[cell] else "wrong"]
            side["options"] += 1
            side["unseen"] += value not in shown.words
    return found


def _cue_by_family(world: AuditWorld) -> dict:
    """{칸: {과제 종류: {가족: {items, points}}}}. 점수는 L3의 함수가 낸다."""
    table: dict = {cell: {} for cell in files.CELLS}
    for family in ("F1", "F2"):  # F3은 되묻기뿐이다
        mine = replace(world, items=tuple(i for i in world.items if i.family == family))
        for (rendering, tier, task), population in populations([mine]).items():
            if task not in vocab.ANSWERABLE_TYPES:
                continue
            points: Fraction = score(population)["cue-co-occurrence"] * len(population)
            table[files.cell_key(rendering, tier)].setdefault(task, {})[family] = {
                "items": len(population), "points": round(float(points), 4),
            }  # fmt: skip
    return table


def says_gold(question: str, gold: str) -> bool:
    """정답이 질문에 낱말로 나오는가. L3가 언급을 세는 규칙과 같다."""
    return gold.lower() in words(question)


def _form_share(world: AuditWorld, asked: Sequence[str]) -> dict | None:
    """묶음마다의 문항 수와 되묻기의 수. 바탕 파일이 없으면 재지 못한 것이다."""
    if world.basis is None:
        return None
    records = {item.item_id: item for item in world.items}
    found = {bundle: {"items": 0, "ask_back": 0} for bundle in BUNDLES}
    for item_id in asked:
        (form, *_) = question_forms(**world.basis[item_id].query)
        row = found[_BUNDLE_OF[form_key(form)]]
        row["items"] += 1
        row["ask_back"] += not records[item_id].answerable
    return found


def _cell(world: AuditWorld, cell: str, shown: Shown, asked: Sequence[str]) -> dict:
    rendering = cell.split("/", 1)[0]
    questions = {question.item_id: question for question in world.questions}
    records = {item.item_id: item for item in world.items}
    values = plain_values(world.questions)
    color = {
        group: {"items": 0, "answered": 0, "right": 0}
        for group in ("premise", "other_transfer", "other_types")
    }
    hold = {
        rule: {group: {"items": 0, "held": 0} for group in ("ask_back", "answerable")}
        for rule in (*HOLD_RULES, ANY)
    }
    piece_cues = {
        group: {"items": 0, **{cue: 0 for cue in PIECE_HOLD_CUES}}
        for group in ("ask_back", "answerable")
    }
    told = {"items": 0, "found": 0}
    for item_id in asked:
        answer = answer_from_question(questions[item_id])
        held = hold_rules(questions[item_id], shown, values)
        held[ANY] = any(held.values())
        cues = piece_hold_cues(questions[item_id], shown, rendering)
        item = records[item_id]  # 여기부터가 정답 쪽이다
        row = color[
            "premise" if item.subtype in PREMISES
            else "other_transfer" if item.type == "transfer" else "other_types"
        ]  # fmt: skip
        row["items"] += 1
        row["answered"] += answer is not None
        row["right"] += answer == item.gold_by_cell[cell]
        side = "answerable" if item.answerable else "ask_back"
        for rule, hit in held.items():
            row = hold[rule][side]
            row["items"] += 1
            row["held"] += hit
        piece_cues[side]["items"] += 1
        for cue, hit in cues.items():
            piece_cues[side][cue] += int(hit)
        if item.type == "transfer":
            told["items"] += 1
            told["found"] += says_gold(questions[item_id].question, item.gold_by_cell[cell])
    return {
        "gold_in_question": told,
        "form_hold_rules": hold,
        "form_share": _form_share(world, asked),
        "piece_hold_cues": piece_cues,
        "question_color": color,
        "form_hold": {side: dict(row) for side, row in hold[ANY].items()},
        "person_options": unseen_people((records[i] for i in asked), cell, shown),
    }


def gold_positions(items: Iterable[files.ItemRecord]) -> list[int]:
    """답할 수 있는 문항의 정답이 값 선택지의 몇째인가: 자리마다의 문항 수."""
    count = Counter(item.options.index(item.gold) for item in items if item.answerable)
    return [count[place] for place in range(vocab.OPTION_COUNT - 1)]


def color_option_balance(items: Iterable[files.ItemRecord]) -> dict[str, dict[str, int]]:
    """답할 수 있는 색 문항에서 각 색이 값 선택지에 포함된 횟수와 정답인 횟수(세계당 1회 집계)."""
    found = {color: {"offered": 0, "gold": 0} for color in vocab.COLORS}
    for item in items:
        if not item.answerable or item.value_domain != "color":
            continue
        for value in item.options[:-1]:
            row = found.setdefault(value, {"offered": 0, "gold": 0})
            row["offered"] += 1
            row["gold"] += int(value == item.gold)
    return found


def of_world(world: AuditWorld) -> dict:
    """세계 하나의 알려진 한계."""
    cue, cells = _cue_by_family(world), {}
    for rendering, stream in world.streams.items():
        for tier, count in stream.counts.items():
            cell = files.cell_key(rendering, tier)
            asked = world.cuts[rendering][tier]["item_ids"]
            found = _cell(world, cell, Shown.of(stream.pieces[:count], rendering), asked)
            cells[cell] = {**found, "cue_by_family": cue[cell]}
    return {
        "cells": cells,
        "gold_position": gold_positions(world.items),
        "color_option_balance": color_option_balance(world.items),
    }


# --- 분할 사이 ------------------------------------------------------------------------


def shared_phrases(first: Iterable[str], second: Iterable[str]) -> dict[str, int]:
    """두 틀 모음에 함께 있는 구의 수(낱말 수마다). slot으로 정규화한 뒤 서로 다른 것을 센다."""
    sides = [[normalize(template) for template in side] for side in (first, second)]
    return {
        str(length): len(set.intersection(*(
            set().union(*(ngrams(tokens, length) for tokens in side)) for side in sides
        )))
        for length in PHRASE_LENGTHS
    }  # fmt: skip


def between_splits(banks: Mapping[str, object]) -> dict:
    """분할 사이의 알려진 한계. `banks`는 {분할: 틀 모음}이다."""
    return {
        "splits": list(banks),
        "not_compared": [split for split in vocab.SPLITS if split not in banks],
        "shared_phrases": {
            f"{first} and {second}": {
                "statements": shared_phrases(
                    banks[first].statement_templates(), banks[second].statement_templates()
                ),
                "questions": shared_phrases(
                    banks[first].question_templates(), banks[second].question_templates()
                ),
            }
            for first, second in combinations(banks, 2)
        },
    }

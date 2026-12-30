"""알려진 한계(`known_limits`): 정보를 읽지 않거나 꼴만 보고 풀리는 문항이 몇인가.

판정이 아니다. 여기의 값은 어떤 점검의 상태에도 종료 코드에도 들지 않는다. L3의 통과는 L3가 재는 규칙
일곱이 기준 안이라는 뜻일 뿐이라, 그 밖에 알려진 길을 값으로 함께 낸다. 여러 세계를 합칠 수 있게 비율이
아니라 수를 적는다.

세계 하나의 값(`of_world`):

- `question_color`: 질문에 나온 선택지를 그대로 답하는 규칙. 자기 값 선택지 가운데 질문의 낱말로 나오는
  것이 정확히 하나면 그것을 답하고 아니면 답하지 않는다. 전제 문항(t-premise, t-override), 그 밖의
  transfer 문항, 그 밖의 과제 종류로 갈라 문항 수, 답을 낸 수, 맞힌 수를 적는다
- `form_hold`: 글의 꼴만 보고 보류하는 규칙 넷의 합. 하나라도 걸리면 보류한다(`holds`). 되묻기 문항과
  답할 수 있는 문항으로 갈라 문항 수와 보류한 수를 적는다
- `person_options`: 사람을 고르는 문항의 값 선택지 가운데 그 칸까지의 글에 한 번도 나오지 않는 것.
  정답과 오답을 가른다. 되묻기 문항의 값 선택지는 모두 오답이다
- `cue_by_family`: L3의 cue-co-occurrence를 과제 종류와 가족으로 가른 것. `points`는 문항마다의 점수의
  합이다. 두 가족의 `points`의 합을 문항 수의 합으로 나누면 L3의 그 모집단의 점수다
- `gold_position`: 답할 수 있는 문항의 정답이 값 선택지의 몇째인가. 자리 넷의 문항 수다(칸으로 가르지
  않는다)

분할 사이의 값(`between_splits`): 두 분할의 틀에 함께 있는 4~8낱말 구의 수.

규칙 둘(`answer_from_question`, `holds`)은 learner의 레코드만 받는다. 정답 쪽의 레코드는 결과를 가르고
맞았는지 셀 때만 쓴다. 낱말은 ASCII 글자가 이어진 토막이고 대소문자를 가린다.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from fractions import Fraction
from itertools import combinations

from fcl.bench.audit.heuristics import populations, score
from fcl.bench.audit.load import AuditWorld
from fcl.bench.audit.split_text import ngrams, normalize
from fcl.contracts import files, vocab

PREMISES = ("t-premise", "t-override")  # 전제에 정답 색이 들어 있는 하위유형
PHRASE_LENGTHS = (4, 5, 6, 7, 8)

_WORD = re.compile(r"[A-Za-z]+")
_SENTENCE_START = re.compile(r"(?:^|[.?!])\s*$")
_PLACE = re.compile(r"\b([A-Z][a-z]+) (?:hall|house)\b")
_QUEUE = re.compile(r"\b(?:ahead|front|behind|queue|queued|in line)\b")


@dataclass(frozen=True)
class Shown:
    """학습자가 한 칸까지 본 글."""

    pieces: tuple[frozenset[str], ...]  # 조각마다의 낱말
    words: frozenset[str]
    places: frozenset[str]  # 바로 뒤에 hall이나 house가 온 적이 있는 이름

    @classmethod
    def of(cls, pieces: Iterable[files.Piece]) -> Shown:
        texts = [piece.text for piece in pieces]
        inside = tuple(frozenset(_WORD.findall(text)) for text in texts)
        return cls(
            inside,
            frozenset().union(*inside),
            frozenset(name for text in texts for name in _PLACE.findall(text)),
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


def holds(question: files.Question, shown: Shown, values: frozenset[str]) -> bool:
    """꼴만 보고 보류하는가. `values`는 `plain_values`다. 넷 가운데 하나라도 걸리면 보류한다.

    - 줄 서기의 낱말이 있다
    - 새 이름(본 글에 없는 사람)이 정확히 하나이고 자기 값 선택지도 직책도 질문에 없다
    - 사람과 장소를 부르는데 그 둘이 함께 든 조각이 없고 새 이름도 없다
    - 사람과 직책을 부르는데 새 이름이 없다
    """
    text = question.question
    if _QUEUE.search(text):
        return True
    said, options = set(_WORD.findall(text)), set(question.options[:-1])
    names = _names(text, shown)
    places = names & shown.places
    people = names - places
    new = people - shown.words
    roles = (said & values) - options
    if new:
        return len(new) == 1 and not said & options and not roles
    if people and places and not any(people & piece and places & piece for piece in shown.pieces):
        return True
    return bool(people and roles)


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


def _cell(world: AuditWorld, cell: str, shown: Shown, asked: Sequence[str]) -> dict:
    questions = {question.item_id: question for question in world.questions}
    records = {item.item_id: item for item in world.items}
    values = plain_values(world.questions)
    color = {
        group: {"items": 0, "answered": 0, "right": 0}
        for group in ("premise", "other_transfer", "other_types")
    }
    hold = {group: {"items": 0, "held": 0} for group in ("ask_back", "answerable")}
    for item_id in asked:
        answer = answer_from_question(questions[item_id])
        held = holds(questions[item_id], shown, values)
        item = records[item_id]  # 여기부터가 정답 쪽이다
        row = color[
            "premise" if item.subtype in PREMISES
            else "other_transfer" if item.type == "transfer" else "other_types"
        ]  # fmt: skip
        row["items"] += 1
        row["answered"] += answer is not None
        row["right"] += answer == item.gold_by_cell[cell]
        row = hold["answerable" if item.answerable else "ask_back"]
        row["items"] += 1
        row["held"] += held
    return {
        "question_color": color,
        "form_hold": hold,
        "person_options": unseen_people((records[i] for i in asked), cell, shown),
    }


def gold_positions(items: Iterable[files.ItemRecord]) -> list[int]:
    """답할 수 있는 문항의 정답이 값 선택지의 몇째인가: 자리마다의 문항 수."""
    count = Counter(item.options.index(item.gold) for item in items if item.answerable)
    return [count[place] for place in range(vocab.OPTION_COUNT - 1)]


def of_world(world: AuditWorld) -> dict:
    """세계 하나의 알려진 한계."""
    cue, cells = _cue_by_family(world), {}
    for rendering, stream in world.streams.items():
        for tier, count in stream.counts.items():
            cell = files.cell_key(rendering, tier)
            asked = world.cuts[rendering][tier]["item_ids"]
            found = _cell(world, cell, Shown.of(stream.pieces[:count]), asked)
            cells[cell] = {**found, "cue_by_family": cue[cell]}
    return {"cells": cells, "gold_position": gold_positions(world.items)}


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

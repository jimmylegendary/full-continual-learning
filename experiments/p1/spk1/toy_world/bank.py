"""toy_world_spec.md의 표를 옮긴 상수. 틀의 자리는 `{E}`, `{P}`, `{J}`, `{C}`, `{O}`다.

값 어휘(2.1절)는 `common.rows.VOCABS`에 있다. 정정 문장의 틀 번호는 언제나 1이다.
"""

from __future__ import annotations

from dataclasses import dataclass

from experiments.p1.spk1.common import ids

VOWELS = ("a", "e", "i", "o", "u")
CODAS = ("", "n", "r", "l", "s", "m")
ONSETS = {  # 3절
    "main": ("t", "k", "v", "dr", "m", "br", "z", "gl"),
    "cal": ("s", "p", "f", "tr", "n", "cl"),
    "train": ("b", "d", "g", "h", "j", "l", "r", "w", "kr", "pl"),
}

HEADER = "[Day {d}] {P} hall."
SAME_SURFACE_PREFIX = "Complete the sentence: "
INSTRUCTION = "Answer with one word."
NOTES = "Notes:"

RULE = "rule"
HOP2 = "hop2"

PIECE_BANK = {  # 5.1절
    "main": {
        "work": ("{E} earns a living as a {J}.", "By trade, {E} is a {J}."),
        "house": ("{E} shares a house with a {J}.", "Living under one roof with {E} is a {J}."),
        "cloak": ("The cloak that {E} wears is {C}.", "{E} goes about in a cloak of {C}."),
        "lamp": ("The lamp that {E} carries is {C}.", "{E} lights the way with a lamp of {C}."),
        RULE: (
            "At {P} hall, a bell struck by a {J} goes {O}.",
            "At {P} hall, any bell a {J} strikes comes out {O}.",
        ),
    },
    "cal": {
        "work": ("{E} makes ends meet in the job of {J}.",),
        "house": ("The person who rooms with {E} has this trade: {J}.",),
        "cloak": ("On windy days {E} puts on a cloak colored {C}.",),
        "lamp": ("At night {E} holds up a lamp colored {C}.",),
        RULE: ("In {P} hall, bells that a {J} hits become {O}.",),
    },
}
CORRECTION_BANK = {  # 5.1절의 정정 행
    "main": {
        "work": "{E} has changed trades and is now a {J}.",
        "house": "{E} has moved and now shares a house with a {J}.",
        "cloak": "{E} has a new cloak now, and it is {C}.",
        "lamp": "{E} has a new lamp now, and it is {C}.",
    },
    "cal": {
        "work": "{E} left that work and took up a new one: {J}.",
        "house": "Someone new rooms with {E}: a {J}.",
        "cloak": "{E} swapped cloaks; the present one is {C}.",
        "lamp": "{E} swapped lamps; the present one is {C}.",
    },
}
QUESTION_BANK = {  # 5.2절
    "main": {
        "work": ("What is {E}'s job?", "Which profession does {E} have?"),
        "house": (
            "What job does {E}'s housemate have?",
            "What is the profession of the person living with {E}?",
        ),
        "cloak": ("What color is {E}'s cloak?", "Name the color of {E}'s cloak."),
        "lamp": ("What color is {E}'s lamp?", "Name the color of {E}'s lamp."),
        HOP2: (
            "{E} strikes a bell at {P} hall. What is the bell like afterwards?",
            "What happens to a bell in {P} hall after {E} strikes it?",
        ),
    },
    "cal": {
        "work": ("Tell me the occupation of {E}.",),
        "house": ("Someone lives with {E}. What does that person do for work?",),
        "cloak": ("The cloak of {E}: which color?",),
        "lamp": ("The lamp of {E}: which color?",),
        HOP2: ("Suppose {E} hits the big bell of {P} hall. Describe the bell after that.",),
    },
}

PAIRED = {"work": "house", "house": "work", "cloak": "lamp", "lamp": "cloak"}  # 2.2절
VALUE_SLOT = {"work": "J", "house": "J", "cloak": "C", "lamp": "C"}

PEOPLE_PER_PIECE = 5
RULES_PER_PIECE = 2
CORRECTIONS_PER_PIECE = 2


@dataclass(frozen=True)
class Shape:
    """세계의 규모와 이웃(1, 2.3, 2.4, 3절 4번, 8절)."""

    conditions: tuple[str, ...]  # context 번호 -> 규칙표
    different_rules: tuple[tuple[int, int], ...]  # 규칙이 다른 이웃. 「틀린 조각」의 짝
    similar_pairs: tuple[tuple[int, int, int], ...]  # (context, context, 비슷한 이름의 쌍 수)
    general_text: tuple[tuple[int, int], ...]  # ΔPPL을 재는 (context, 조각)

    @property
    def contexts(self) -> int:
        return len(self.conditions)

    @property
    def same_rules(self) -> tuple[tuple[int, int], ...]:
        """개체만 다른 이웃: 같은 표를 쓰는 context끼리."""
        return tuple(
            (a, b)
            for a in range(self.contexts)
            for b in range(a + 1, self.contexts)
            if self.conditions[a] == self.conditions[b]
        )


SHAPES = {
    "main": Shape(
        conditions=("A",) * 4 + ("B",) * 4,
        different_rules=((0, 4), (1, 5), (2, 6), (3, 7)),
        similar_pairs=((0, 1, 4), (2, 3, 4), (4, 5, 4), (6, 7, 3)),
        general_text=tuple((c, c % ids.ORIGINAL_PIECES + 1) for c in range(8)),
    ),
    "cal": Shape(
        conditions=("A", "B"),
        different_rules=((0, 1),),
        similar_pairs=(),
        general_text=((0, 1), (0, 3), (1, 2), (1, 4)),
    ),
}

CAL_SEED = 1000
MAIN_FIRST_SEED = 2000
JUDGEMENT_SEEDS = (2000, 2001, 2002)
REPEAT_SEEDS = tuple(range(2003, 2015))
RESERVE_SEEDS = tuple(range(2015, 2020))
NAME_BUCKETS = 20

NEAR_PIECE_TOKENS = 256
MAX_PIECE_TOKENS = 320


def seeds(split: str, world_seed: int) -> dict[str, int]:
    """8절의 seed 다섯."""
    return {
        "world_seed": world_seed,
        "order_seed": world_seed + 10000,
        "harness_seed": world_seed + 20000,
        "bootstrap_seed": world_seed + 50000,
        "init_seed": 100 if split == "cal" else world_seed - MAIN_FIRST_SEED,
    }


def correction_counts(context: int) -> dict[str, int]:
    """4.2절: 관계 (c mod 4)와 ((c + 1) mod 4)를 3개씩, 나머지를 2개씩."""
    more = {context % 4, (context + 1) % 4}
    return {relation: 3 if i in more else 2 for i, relation in enumerate(ids.RELATIONS)}


def fill(template: str, **slots: str) -> str:
    for slot, text in slots.items():
        template = template.replace("{%s}" % slot, str(text))
    return template

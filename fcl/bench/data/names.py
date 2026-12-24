"""지어낸 이름과 이름의 여섯 검사(docs/18 §3.8, data-spec §3.4).

이름은 음절(두음 + 모음 + 받침)로 만든다. 받침은 없어도 된다(없음은 받침 집합의 원소가
아니다). 동사 어간은 받침으로 끝난다: 뒤에 `ed`와 `s`가 붙는다. 두음은 자음 글자만으로, 모음은
모음 글자로 시작해서, 이름의 첫 자음 묶음이 곧 첫 음절의 두음이다. 그래서 분할마다 두음이
서로소면 두 분할이 같은 이름 문자열을 낼 수 없다.

검사 여섯은 주입한 `TokenCounter`로 돈다.

1. 앞에 공백을 붙인 이름의 token 수가 2~4다.
2. 그 token 조각 가운데 4글자 이상의 영어 단어와 같은 것이 없다(대소문자 무시).
3. 영어 단어도 흔한 사람 이름도 아니다. 동사 어간은 `ed`, `s`가 붙은 꼴도 단어가 아니어야 한다.
4. 한 세계 안에서 어떤 이름도 다른 이름의 접두가 아니다(같은 이름도 접두다. 대소문자 무시).
5. 근접 이름 쌍은 편집 거리(치환, 삽입, 삭제) 1~2이고 token 수 차이가 1 이하다.
6. 한 문항의 선택지 넷은 글자 수 차이 2 이하, token 수 차이 1 이하다.

5의 「두 이름은 서로 다른 context」와 6을 실제 문항에 거는 것은 세계를 만드는 쪽의 일이다.

`NameProvider`는 근접 쌍이 아닌 사람 이름끼리 편집 거리를 3 이상으로 둔다. 그래서 우연히
생긴 쌍이 근접 쌍의 비율(15%)이나 낯선 이름의 되묻기 문항을 흐리지 않는다.

한 tokenizer에서 통과한 이름은 다른 tokenizer에서 통과한다는 뜻이 아니다. 저장소의 시험은
시험용 소형 tokenizer(`tests/p0/tiny_model.py`)를 쓰며, 그 통과는 실제 SmolLM2 tokenizer에서의
통과를 말하지 않는다.
"""

from __future__ import annotations

import bisect
import hashlib
import random
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence, Set
from dataclasses import dataclass

from fcl.bench.data import wordlists
from fcl.bench.data.tokens import TokenCounter
from fcl.contracts import vocab

KINDS = ("person", "place", "thing", "verb")

TOKENS_MIN, TOKENS_MAX = 2, 4  # 검사 1
COMMON_PIECE_MIN = 4  # 검사 2: 이 길이 이상의 영어 단어와 같은 조각을 거른다
NEAR_DISTANCE = (1, 2)  # 검사 5
NEAR_TOKEN_SPREAD = 1
OPTION_CHAR_SPREAD, OPTION_TOKEN_SPREAD = 2, 1  # 검사 6
NEAR_PERSON_SHARE = 0.15  # 사람 가운데 근접 쌍에 드는 비율(data-spec §3.4 규칙 5)

# 검사마다의 거절 이름. 순서가 `NameProvider`가 거는 순서다.
REJECT_REASONS = (
    "shape", "token-count", "common-piece", "dictionary", "prefix", "too-near", "pair",
)  # fmt: skip


@dataclass(frozen=True)
class Syllables:
    """한 분할이 쓰는 두음, 모음, 받침."""

    onsets: tuple[str, ...]
    vowels: tuple[str, ...]
    codas: tuple[str, ...]


# 두음 24개(train 12, dev 6, sealed 6), 모음 15개(겹모음 포함), 받침 21개(겹받침 포함)를 분할마다
# 서로소로 나눈다. 두음은 자음 글자만으로, 모음은 a e i o u로 시작하게 둔다. 받침에는 `s`, `h`,
# `x`, `z`, `y`로 끝나는 것이 없다(동사에 `s`를 붙인다).
INVENTORY: Mapping[str, Syllables] = {
    "train": Syllables(
        ("b", "f", "h", "j", "l", "p", "s", "v", "br", "gr", "pl", "sn"),
        ("a", "o", "ai", "ee", "ou"),
        ("l", "n", "r", "k", "nd", "st", "rm"),
    ),
    "dev": Syllables(
        ("d", "k", "n", "cr", "sw", "tr"),
        ("e", "u", "ea", "oa", "ie"),
        ("m", "t", "d", "lk", "rn", "nt", "sk"),
    ),
    "sealed": Syllables(
        ("g", "m", "r", "t", "dr", "fl"),
        ("i", "au", "ei", "oi", "oo"),
        ("p", "g", "b", "mp", "rk", "lt", "ft"),
    ),
}


@dataclass(frozen=True)
class Shape:
    min_length: int
    max_length: int
    syllables: tuple[int, ...]
    capitalized: bool
    closed_end: bool  # 마지막 음절에 받침이 있어야 하는가


SHAPES: Mapping[str, Shape] = {
    "person": Shape(6, 8, (2,), True, False),
    "place": Shape(4, 6, (1, 2), True, False),
    "thing": Shape(4, 6, (1, 2), False, False),
    "verb": Shape(4, 6, (1, 2), False, True),
}


class NameSupplyError(RuntimeError):
    """검사를 통과하는 새 이름을 만들지 못했다."""


def surface_forms(kind: str, name: str) -> tuple[str, ...]:
    """글에 나오는 꼴. 동사는 어간과 `ed`, `s`가 붙은 꼴이다."""
    return (name, f"{name}ed", f"{name}s") if kind == "verb" else (name,)


def edit_distance(first: str, second: str) -> int:
    """치환, 삽입, 삭제의 최소 횟수(대소문자 무시). 인접 전치는 2다."""
    first, second = first.lower(), second.lower()
    row = list(range(len(second) + 1))
    for i, left in enumerate(first, start=1):
        previous, row[0] = row[0], i
        for j, right in enumerate(second, start=1):
            previous, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, previous + (left != right))
    return row[-1]


# --- 여섯 검사 -------------------------------------------------------------------


def check_shape(kind: str, name: str) -> bool:
    """ASCII 글자, 종류의 글자 수, 첫 글자의 대소문자."""
    shape = SHAPES[kind]
    if not (name.isascii() and name.isalpha()):
        return False
    if not shape.min_length <= len(name) <= shape.max_length:
        return False
    head = name[0].isupper() if shape.capitalized else name[0].islower()
    return head and name[1:].islower()


def check_token_count(name: str, counter: TokenCounter) -> bool:
    """검사 1."""
    return TOKENS_MIN <= counter.count(f" {name}") <= TOKENS_MAX


def check_common_pieces(name: str, counter: TokenCounter, words: Set[str]) -> bool:
    """검사 2."""
    pieces = (piece.strip().casefold() for piece in counter.pieces(f" {name}"))
    return not any(len(piece) >= COMMON_PIECE_MIN and piece in words for piece in pieces)


def check_dictionary(kind: str, name: str, words: Set[str], people: Set[str]) -> bool:
    """검사 3."""
    forms = (form.casefold() for form in surface_forms(kind, name))
    return not any(form in words or form in people for form in forms)


def check_no_prefix(name: str, others: Iterable[str]) -> bool:
    """검사 4: `name`이 `others`의 어느 것의 접두도 아니고 그 반대도 아니다."""
    name = name.lower()
    return not any(
        other.lower().startswith(name) or name.startswith(other.lower()) for other in others
    )


def check_near_pair(first: str, second: str, counter: TokenCounter) -> bool:
    """검사 5의 쌍 조건."""
    low, high = NEAR_DISTANCE
    spread = abs(counter.count(f" {first}") - counter.count(f" {second}"))
    return low <= edit_distance(first, second) <= high and spread <= NEAR_TOKEN_SPREAD


def check_options(options: Sequence[str], counter: TokenCounter) -> bool:
    """검사 6: 선택지 넷(값만. 마지막의 `not stated`는 뺀다)."""
    if len(options) != vocab.OPTION_COUNT - 1:
        raise ValueError(f"check 6 takes the {vocab.OPTION_COUNT - 1} value options")
    lengths = [len(option) for option in options]
    tokens = [counter.count(f" {option}") for option in options]
    return (
        max(lengths) - min(lengths) <= OPTION_CHAR_SPREAD
        and max(tokens) - min(tokens) <= OPTION_TOKEN_SPREAD
    )


def failed_name_check(
    kind: str, name: str, counter: TokenCounter, words: Set[str], people: Set[str]
) -> str | None:
    """꼴과 검사 1~3 가운데 처음 걸린 것의 이름. 모두 통과하면 None."""
    if not check_shape(kind, name):
        return "shape"
    if not check_token_count(name, counter):
        return "token-count"
    if not check_common_pieces(name, counter, words):
        return "common-piece"
    if not check_dictionary(kind, name, words, people):
        return "dictionary"
    return None


def audit_names(
    names: Mapping[str, Sequence[str]],
    counter: TokenCounter,
    *,
    words: Set[str] | None = None,
    people: Set[str] | None = None,
) -> list[tuple[str, str, str]]:
    """한 세계의 이름 묶음({종류: 이름들})에 꼴과 검사 1~4를 건다. 위반은 (종류, 이름, 검사)다."""
    words = wordlists.common_words() if words is None else words
    people = wordlists.common_names() if people is None else people
    everything = sorted((name.lower(), kind, name) for kind in names for name in names[kind])
    found = []
    for index, (lowered, kind, name) in enumerate(everything):
        if reason := failed_name_check(kind, name, counter, words, people):
            found.append((kind, name, reason))
        # 정렬돼 있으므로 접두 관계는 바로 뒤의 이름에서 드러난다
        if index + 1 < len(everything) and everything[index + 1][0].startswith(lowered):
            found.append((kind, name, "prefix"))
    return found


# --- 이름 공급자 -------------------------------------------------------------------


def _deletions(word: str) -> set[str]:
    """글자를 0~2개 지운 꼴. 편집 거리 2 이하인 두 낱말은 이 가운데 하나를 함께 가진다."""
    once = {word[:i] + word[i + 1 :] for i in range(len(word))}
    twice = {item[:i] + item[i + 1 :] for item in once for i in range(len(item))}
    return {word, *once, *twice}


Part = tuple[str, str, str]  # (두음, 모음, 받침)


def _spell(kind: str, parts: Sequence[Part]) -> str:
    text = "".join(onset + vowel + coda for onset, vowel, coda in parts)
    return text.capitalize() if SHAPES[kind].capitalized else text


class NameProvider:
    """분할의 음절로 새 이름을 주고 이미 준 이름을 기억한다. 세계 하나에 하나를 만든다.

    같은 분할, seed, tokenizer, 호출 순서면 같은 이름이 나온다. `rejected`는
    (종류, 검사 이름)마다 거른 후보의 수다. 검사는 `REJECT_REASONS`의 순서로 걸고 처음 걸린
    것만 센다.
    """

    def __init__(
        self,
        split: str,
        seed: int,
        counter: TokenCounter,
        *,
        words: Set[str] | None = None,
        people: Set[str] | None = None,
        max_attempts: int = 20_000,
    ):
        if split not in vocab.SPLITS:
            raise ValueError(f"unknown split: {split!r}")
        self.split = split
        self.inventory = INVENTORY[split]
        self.counter = counter
        self.words = wordlists.common_words() if words is None else words
        self.people = wordlists.common_names() if people is None else people
        self.max_attempts = max_attempts
        digest = hashlib.sha256(f"fcl.names:{split}:{seed}".encode()).digest()
        self._random = random.Random(int.from_bytes(digest, "big"))
        self._names: dict[str, list[str]] = {kind: [] for kind in KINDS}
        self._sorted: list[str] = []  # 모든 종류의 이름, 소문자
        self._taken: set[str] = set()
        self._person_parts: dict[str, tuple[Part, ...]] = {}
        self._person_index: dict[str, set[str]] = {}  # 지운 꼴 → 사람 이름
        self.rejected: Counter[tuple[str, str]] = Counter()

    @property
    def names(self) -> dict[str, tuple[str, ...]]:
        """종류마다 준 순서대로."""
        return {kind: tuple(found) for kind, found in self._names.items()}

    def person(self) -> str:
        return self._new("person")

    def place(self) -> str:
        return self._new("place")

    def thing(self) -> str:
        return self._new("thing")

    def verb(self) -> str:
        return self._new("verb")

    def near_person(self, name: str) -> str:
        """이미 준 사람 `name`과 편집 거리 1~2, token 수 차 1 이하인 새 이름.

        음절의 두음, 모음, 받침을 같은 분할의 다른 것으로 바꿔 만든다. 그래서 새 이름도 분할의
        음절을 벗어나지 않는다. 하나를 바꾼 후보를 먼저 보고, 모두 걸리면 둘을 바꾼 후보 가운데
        편집 거리가 2 이하인 것을 본다.
        """
        if name not in self._person_parts:
            raise ValueError("near_person takes a person name that this provider gave")
        base = self._person_parts[name]
        for candidates in (self._one_change(base), self._two_changes(base)):
            self._random.shuffle(candidates)
            for parts in candidates:
                candidate = _spell("person", parts)
                if edit_distance(name, candidate) <= NEAR_DISTANCE[1] and self._check(
                    "person", candidate, allowed_near=name, partner=name
                ):
                    return self._accept("person", candidate, parts)
        raise NameSupplyError(f"no near name passes the checks for a {self.split} person")

    # --- 안쪽 ---------------------------------------------------------------

    def _new(self, kind: str) -> str:
        for _ in range(self.max_attempts):
            parts = self._compose(kind)
            candidate = _spell(kind, parts)
            if self._check(kind, candidate):
                return self._accept(kind, candidate, parts)
        raise NameSupplyError(f"no new {kind} name passes the checks in the {self.split} split")

    def _compose(self, kind: str) -> tuple[Part, ...]:
        shape, choose = SHAPES[kind], self._random.choice
        count = choose(shape.syllables)
        parts = []
        for number in range(count):
            closed = shape.closed_end and number == count - 1
            codas = self.inventory.codas if closed else ("", *self.inventory.codas)
            parts.append(
                (choose(self.inventory.onsets), choose(self.inventory.vowels), choose(codas))
            )
        return tuple(parts)

    def _one_change(self, parts: tuple[Part, ...]) -> list[tuple[Part, ...]]:
        pools = (self.inventory.onsets, self.inventory.vowels, ("", *self.inventory.codas))
        changed = []
        for number, part in enumerate(parts):
            for slot, pool in enumerate(pools):
                for other in pool:
                    if other != part[slot]:
                        replaced = (*part[:slot], other, *part[slot + 1 :])
                        changed.append((*parts[:number], replaced, *parts[number + 1 :]))
        return changed

    def _two_changes(self, parts: tuple[Part, ...]) -> list[tuple[Part, ...]]:
        found = dict.fromkeys(
            twice for once in self._one_change(parts) for twice in self._one_change(once)
        )
        found.pop(parts, None)  # 되돌아온 것
        return list(found)

    def _check(
        self, kind: str, name: str, *, allowed_near: str | None = None, partner: str | None = None
    ) -> bool:
        reason = failed_name_check(kind, name, self.counter, self.words, self.people)
        if reason is None and self._is_prefix_of_taken(name.lower()):
            reason = "prefix"
        if reason is None and kind == "person" and self._is_too_near(name, allowed_near):
            reason = "too-near"
        if reason is None and partner is not None:
            if not check_near_pair(partner, name, self.counter):
                reason = "pair"
        if reason is not None:
            self.rejected[kind, reason] += 1
        return reason is None

    def _is_prefix_of_taken(self, name: str) -> bool:
        if any(name[:length] in self._taken for length in range(1, len(name) + 1)):
            return True
        position = bisect.bisect_left(self._sorted, name)
        return position < len(self._sorted) and self._sorted[position].startswith(name)

    def _is_too_near(self, name: str, allowed: str | None) -> bool:
        close = {
            other
            for key in _deletions(name.lower())
            for other in self._person_index.get(key, ())
            if other != allowed
        }
        return any(edit_distance(name, other) <= NEAR_DISTANCE[1] for other in close)

    def _accept(self, kind: str, name: str, parts: tuple[Part, ...]) -> str:
        lowered = name.lower()
        self._names[kind].append(name)
        self._taken.add(lowered)
        bisect.insort(self._sorted, lowered)
        if kind == "person":
            self._person_parts[name] = parts
            for key in _deletions(lowered):
                self._person_index.setdefault(key, set()).add(name)
        return name

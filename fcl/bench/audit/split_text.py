"""분할 사이의 글 누수 점검: 틀의 겹침(docs/18 §3.6 L4)과 이름의 겹침(L5).

L4의 기준은 「D bank와 Q bank 사이의 4-gram 일치 0, 분할 사이 D 틀 hash 일치 0」이다. 틀을
slot으로 정규화한 뒤 잰다: `{slot}`과 그 뒤에 붙은 글자(`{verb}ed`)는 `<slot>` 하나가 되고,
글은 소문자로 바꾸고, 문장 부호는 버린다. 질문 틀은 **모든 분할**의 투입 틀과 대조한다
(한 분할의 질문이 다른 분할의 투입 문장에서 나온 것도 누수다).

L5는 이름 문자열의 분할 사이 일치(0이어야 한다)와 첫 token 일치율(보고만 한다)이다.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from itertools import combinations

SLOT = "<slot>"
NGRAM = 4

_SLOT_FIELD = re.compile(r"\{[a-z_]+\}[a-z]*")
_TOKEN = re.compile(r"<slot>|[a-z0-9]+|'[a-z]+")


def normalize(template: str) -> tuple[str, ...]:
    """틀을 slot 자리를 남긴 낱말 열로 바꾼다."""
    return tuple(_TOKEN.findall(_SLOT_FIELD.sub(f" {SLOT} ", template).lower()))


def ngrams(tokens: tuple[str, ...], n: int = NGRAM) -> set[tuple[str, ...]]:
    """이어진 낱말 n개의 묶음."""
    return {tokens[start : start + n] for start in range(len(tokens) - n + 1)}


def template_hash(template: str) -> str:
    """정규화한 틀의 sha256."""
    return hashlib.sha256(" ".join(normalize(template)).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class SharedGram:
    """질문 틀과 투입 틀이 같이 갖는 4-gram 하나."""

    question: str
    statement: str
    gram: tuple[str, ...]


def shared_ngrams(
    questions: Iterable[str], statements: Iterable[str], n: int = NGRAM
) -> list[SharedGram]:
    """질문 틀과 투입 틀이 같이 갖는 n-gram. 없으면 빈 목록이다."""
    owners: dict[tuple[str, ...], str] = {}
    for statement in statements:
        for gram in ngrams(normalize(statement), n):
            owners.setdefault(gram, statement)
    found = []
    for question in questions:
        for gram in sorted(ngrams(normalize(question), n)):
            if gram in owners:
                found.append(SharedGram(question, owners[gram], gram))
    return found


@dataclass(frozen=True)
class SharedHash:
    """두 분할에 있는, 정규화하면 같은 투입 틀."""

    first_split: str
    second_split: str
    first_template: str
    second_template: str


def shared_template_hashes(statements_by_split: Mapping[str, Iterable[str]]) -> list[SharedHash]:
    """분할 쌍마다 hash가 같은 투입 틀. 없으면 빈 목록이다."""
    hashed = {
        split: {template_hash(template): template for template in templates}
        for split, templates in statements_by_split.items()
    }
    found = []
    for first, second in combinations(hashed, 2):
        for digest in sorted(hashed[first].keys() & hashed[second].keys()):
            found.append(SharedHash(first, second, hashed[first][digest], hashed[second][digest]))
    return found


@dataclass(frozen=True)
class BankLeaks:
    """L4의 두 점검 결과. 둘 다 비어 있어야 통과다."""

    question_statement: tuple[SharedGram, ...]
    statement_hashes: tuple[SharedHash, ...]

    @property
    def passed(self) -> bool:
        return not self.question_statement and not self.statement_hashes


def check_banks(
    statements_by_split: Mapping[str, Iterable[str]],
    questions_by_split: Mapping[str, Iterable[str]],
) -> BankLeaks:
    """분할별 투입 틀과 질문 틀의 L4 점검."""
    statements = {split: tuple(templates) for split, templates in statements_by_split.items()}
    every_statement = tuple(t for templates in statements.values() for t in templates)
    grams: list[SharedGram] = []
    for templates in questions_by_split.values():
        grams.extend(shared_ngrams(templates, every_statement))
    return BankLeaks(tuple(grams), tuple(shared_template_hashes(statements)))


@dataclass(frozen=True)
class NameLeaks:
    """L5의 결과. `first_token_rates[(a, b)]`는 a의 이름 가운데 첫 token이 b의 이름에도
    첫 token으로 있는 이름의 비율이다.
    """

    shared_strings: tuple[tuple[str, str, str], ...]
    first_token_rates: Mapping[tuple[str, str], float]


def check_names(names_by_split: Mapping[str, Iterable[str]], counter) -> NameLeaks:
    """분할 사이의 이름 문자열 일치(대소문자 무시)와 첫 token 일치율.

    첫 token은 문장 안의 자리처럼 앞에 빈칸을 둔 ` 이름`에서 잰다.
    """
    names = {split: tuple(values) for split, values in names_by_split.items()}
    lowered = {split: {name.lower() for name in values} for split, values in names.items()}
    shared = tuple(
        (first, second, name)
        for first, second in combinations(names, 2)
        for name in sorted(lowered[first] & lowered[second])
    )
    firsts = {
        split: [counter.pieces(f" {name}")[0].lower() for name in values]
        for split, values in names.items()
    }
    rates = {}
    for first in names:
        for second in names:
            if first == second or not firsts[first]:
                continue
            seen = set(firsts[second])
            rates[first, second] = sum(token in seen for token in firsts[first]) / len(firsts[first])
    return NameLeaks(shared, rates)

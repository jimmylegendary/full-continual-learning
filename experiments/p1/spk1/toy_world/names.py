"""이름의 문법, 이름 묶음, 후보 거르기(toy_world_spec.md 3절).

`candidates(split, world_seed, encoders)`는 그 세계가 쓸 수 있는 이름을 문법의 순서로 주고,
거른 수를 단계마다 센다. 같은 세계의 다른 이름을 보는 제약(앞부분, 비슷한 이름)은
`draw.draw_names`가 이름을 붙일 때 본다.

문서가 비워 둔 것과 여기서 정한 것:

- 거르는 순서는 묶음, token 수, 영어 낱말 목록, 사람 이름 목록, 값 낱말이다. 이름 하나는
  처음 걸린 단계에서 한 번만 센다. 순서는 남는 이름을 바꾸지 않는다.
- 목록과는 소문자로 바꿔 견준다. 두 목록은 이 이름 문법에 맞는 낱말만 담은 자료 파일이고
  출처는 `data/SOURCE.json`에 있다. 파일의 sha256이 그 기록과 다르면 쓰지 않는다.
- 「비슷한 이름」은 두음이 모두 같고 모음 둘과 받침 둘 가운데 정확히 하나가 다른 이름이다.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import re
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path

from experiments.p1.spk1.common.rows import VALUES
from experiments.p1.spk1.toy_world import bank

DATA = Path(__file__).resolve().parent / "data"
SOURCE = "SOURCE.json"
WORDS = "words.txt"
GIVEN_NAMES = "given_names.txt"
NAME_TOKENS = (2, 3)


class NameSupplyError(ValueError):
    """이름이 모자라거나 목록 파일이 기록과 다르다."""


def _pattern(onsets) -> re.Pattern:
    syllable = "(%s)([%s])(%s)" % (
        "|".join(sorted(onsets, key=len, reverse=True)),
        "".join(bank.VOWELS),
        "|".join(bank.CODAS),
    )
    return re.compile(syllable * 2)


_SPLIT_PATTERNS = {split: _pattern(onsets) for split, onsets in bank.ONSETS.items()}
_ANY_PATTERN = _pattern(itertools.chain.from_iterable(bank.ONSETS.values()))


def fits_grammar(word: str) -> bool:
    """세 분할의 두음을 모두 합친 문법에 맞는 소문자 낱말인가."""
    return _ANY_PATTERN.fullmatch(word) is not None


def syllables(name: str, split: str) -> tuple[str, ...] | None:
    """(두음, 모음, 받침, 두음, 모음, 받침). 그 분할의 이름이 아니면 None."""
    if name != name.lower().capitalize():
        return None
    found = _SPLIT_PATTERNS[split].fullmatch(name.lower())
    return found.groups() if found else None


def grammar(split: str) -> list[str]:
    onsets = bank.ONSETS[split]
    parts = (onsets, bank.VOWELS, bank.CODAS) * 2
    return ["".join(name).capitalize() for name in itertools.product(*parts)]


def bucket(name: str) -> int:
    """3절 5번의 묶음 번호."""
    digest = hashlib.sha256(name.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") % bank.NAME_BUCKETS


def similar(one: str, other: str, split: str) -> bool:
    a, b = syllables(one, split), syllables(other, split)
    if a is None or b is None or (a[0], a[3]) != (b[0], b[3]):
        return False
    return sum(x != y for x, y in zip(a, b)) == 1


def similar_names(name: str, split: str) -> list[str]:
    """모음 하나나 받침 하나만 다른 이름 전부. 순서가 정해져 있다."""
    parts = syllables(name, split)
    changed = []
    for place, options in ((1, bank.VOWELS), (2, bank.CODAS), (4, bank.VOWELS), (5, bank.CODAS)):
        for option in options:
            if option != parts[place]:
                changed.append("".join(parts[:place] + (option,) + parts[place + 1 :]))
    return [text.capitalize() for text in changed]


def one_starts_the_other(one: str, other: str) -> bool:
    return one.startswith(other) or other.startswith(one)


@lru_cache(maxsize=1)
def lists() -> tuple[dict[str, frozenset], dict]:
    """({파일: 낱말}, SOURCE.json의 기록)."""
    record = json.loads((DATA / SOURCE).read_text(encoding="utf-8"))
    words = {}
    for name in (WORDS, GIVEN_NAMES):
        payload = (DATA / name).read_bytes()
        if hashlib.sha256(payload).hexdigest() != record[name]["sha256"]:
            raise NameSupplyError(f"{name} is not the file that {SOURCE} describes")
        words[name] = frozenset(payload.decode("ascii").split())
    return words, record


def tokens(encoder, name: str) -> list[str]:
    """앞에 공백을 붙여 나눈 token."""
    return encoder.encode(" " + name, add_special_tokens=False).tokens


def candidates(split: str, world_seed: int, encoders: Mapping) -> tuple[list[str], dict]:
    names = grammar(split)
    counts = {"grammar": len(names)}

    def keep(stage: str, test) -> None:
        nonlocal names
        kept = [name for name in names if test(name)]
        counts[stage] = len(names) - len(kept)
        names = kept

    if split == "main":
        wanted = world_seed - bank.MAIN_FIRST_SEED
        keep("other_bucket", lambda name: bucket(name) == wanted)
    keep(
        "token_count",
        lambda name: all(len(tokens(e, name)) in NAME_TOKENS for e in encoders.values()),
    )
    words, _ = lists()
    keep("english_word", lambda name: name.lower() not in words[WORDS])
    keep("given_name", lambda name: name.lower() not in words[GIVEN_NAMES])
    keep("value_word", lambda name: name.lower() not in VALUES)
    counts["left"] = len(names)
    return names, counts

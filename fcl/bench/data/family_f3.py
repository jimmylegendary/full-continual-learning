"""F3: 순서(줄)의 최소 정의(docs/18 §3.8, data-spec §7.2).

F3은 되묻기 u4에만 쓴다. 투입에는 F3의 문장을 넣지 않으므로 원자 문장도 context도 만들지 않고,
이미 나온 사람에게 순서를 묻는 질문의 slot만 만든다. train에는 절대 없다.
"""

from __future__ import annotations

import random
from collections.abc import Iterable, Sequence

from fcl.contracts import vocab
from fcl.contracts.errors import FormatError

SPLITS = tuple(split for split in vocab.SPLITS if split != "train")


def stands_before(line: Iterable[tuple[str, str]], first: str, second: str) -> bool:
    """「A가 B 앞에 섰다」의 쌍들에서 `first`가 `second`보다 앞인가. 관계는 전이적이다."""
    behind: dict[str, set[str]] = {}
    for ahead, after in line:
        behind.setdefault(ahead, set()).add(after)
    reached: set[str] = set()
    frontier = set(behind.get(first, ()))
    while frontier:
        reached |= frontier
        frontier = {name for person in frontier for name in behind.get(person, ())} - reached
    return second in reached


def queue_slots(split: str, persons: Sequence[str], rng: random.Random) -> dict[str, str]:
    """u4 질문(「누가 {person} 바로 앞에 섰는가」)의 slot. `persons`는 투입에 나온 사람들이다."""
    if split not in SPLITS:
        raise FormatError(f"F3 is only for {SPLITS}, not {split!r}")
    if not persons:
        raise ValueError("an F3 question asks about a person that the stream names")
    return {"person": rng.choice(list(persons))}

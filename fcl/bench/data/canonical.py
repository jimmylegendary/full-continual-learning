"""이름을 지운 구조의 hash와 분할 사이의 중복 검사 L10(docs/18 §3.6, data-spec §7.1, §7.3).

이름을 지운다는 것은 직책, 동사, 결과, 사람, 색의 이름과 함께 그 순서도 지운다는 뜻이다. 표의
행끼리, 열끼리 자리를 바꾼 것과 같은 사람에게 보고하는 사람끼리 자리를 바꾼 것은 같은 구조다.
행(직책)과 열(동사)을 맞바꾼 것은 다른 구조다. 남는 것은 어느 칸들이 같은 결과인가, 어느
사람들이 같은 자기 badge인가뿐이다.

**「중복 0」은 세계 단위에 건다.** 이름을 지운 context 하나의 모양은 몇 가지뿐이다(2x2 규칙표는
일곱 가지다). 그래서 context 단위의 겹침은 어느 분할에서도 피할 수 없고 비율로만 보고한다.
세계의 모양은 그 세계의 모든 context 모양을 정렬한 목록이고, 두 분할이 같은 세계 모양을 가지면
중복이다. 이것은 문서의 「split 사이에 같은 canonical hash 금지」를 이 생성기가 읽은 방식이다.

구멍 칸(`hidden`)의 표시는 보지 않는다. 구멍은 투입에서 빼는 칸이지 규칙표의 모양이 아니다.
결과를 모르는(null) 칸은 어느 결과와도 다른 칸으로 센다.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from itertools import permutations

from fcl.contracts.canon import hash_obj


def context_shape(record: Mapping) -> list:
    """계약의 context 레코드의 이름을 지운 정해진 꼴."""
    if record["family"] == "F1":
        return ["F1", _table_shape(record["table"])]
    return ["F2", _forest_shape(record["members"])]


def _table_shape(rows: Iterable[Mapping]) -> list[list[int]]:
    """행과 열의 모든 순서 가운데 사전순으로 가장 앞선 꼴.

    결과에는 처음 나온 순서로 1부터 번호를 붙인다. 0은 결과를 모르는 칸이다.
    """
    table = {(row["role"], row["verb"]): row["outcome"] for row in rows}
    roles = list(dict.fromkeys(role for role, _ in table))
    verbs = list(dict.fromkeys(verb for _, verb in table))
    if len(table) != len(roles) * len(verbs):
        raise ValueError("the rule table has a missing cell")

    def numbered(role_order: tuple[str, ...], verb_order: tuple[str, ...]) -> list[list[int]]:
        numbers: dict[str | None, int] = {None: 0}
        return [
            [numbers.setdefault(table[role, verb], len(numbers)) for verb in verb_order]
            for role in role_order
        ]

    return min(
        numbered(role_order, verb_order)
        for role_order in permutations(roles)
        for verb_order in permutations(verbs)
    )


def _forest_shape(members: Iterable[Mapping]) -> list:
    """보고선의 꼴. 사람 하나는 [자기 badge의 번호, 아래 사람들(정렬)]이다.

    번호 0은 자기 badge가 없음, 1은 혼자만 가진 색, 2부터는 둘 이상이 함께 가진 색이다. 함께
    가진 색이 여럿이면 번호를 붙이는 모든 방법 가운데 가장 앞선 꼴을 쓴다.
    """
    members = list(members)
    below: dict[str | None, list[Mapping]] = {}
    for member in members:
        below.setdefault(member["superior"], []).append(member)
    count = Counter(member["own_color"] for member in members)
    shared = [color for color, number in count.items() if color is not None and number > 1]

    def shape(person: Mapping, numbers: Mapping[str | None, int]) -> list:
        under = [shape(other, numbers) for other in below.get(person["person"], ())]
        return [numbers.get(person["own_color"], 1), sorted(under)]

    def forest(order: tuple[str, ...]) -> list:
        numbers = {None: 0, **{color: number for number, color in enumerate(order, start=2)}}
        return sorted(shape(head, numbers) for head in below.get(None, ()))

    return min(forest(order) for order in permutations(shared))


def context_structure_hash(record: Mapping) -> str:
    return hash_obj(context_shape(record))


def world_structure_hash(contexts: Iterable[Mapping]) -> str:
    """모든 context 모양의 정렬된 목록의 hash."""
    return hash_obj(sorted(context_structure_hash(record) for record in contexts))


def duplicate_worlds(world_hashes: Mapping[str, Iterable[str]]) -> dict[str, tuple[str, ...]]:
    """{분할: 세계 hash들}에서 둘 이상의 분할에 있는 세계 hash와 그 분할들. 비어야 통과다(L10)."""
    homes: dict[str, list[str]] = {}
    for split, hashes in world_hashes.items():
        for value in set(hashes):
            homes.setdefault(value, []).append(split)
    return {value: tuple(homes[value]) for value in sorted(homes) if len(homes[value]) > 1}


def context_overlap(
    context_hashes: Mapping[str, Iterable[str]],
) -> dict[tuple[str, str], float]:
    """{(분할 A, 분할 B): A의 context 가운데 같은 모양이 B에도 있는 비율}. 보고용이다."""
    lists = {split: list(hashes) for split, hashes in context_hashes.items()}
    kinds = {split: set(hashes) for split, hashes in lists.items()}
    return {
        (first, second): sum(value in kinds[second] for value in lists[first]) / len(lists[first])
        for first in lists
        for second in lists
        if first != second and lists[first]
    }

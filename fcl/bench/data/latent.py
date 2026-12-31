"""세계의 잠재 구조가 함께 쓰는 모양: context 하나, 수정 후보, 난수, 사람 이름 뽑기.

잠재 구조는 글보다 먼저 만든다. `family_f1`과 `family_f2`가 context를 표집해 `LatentContext`를
주고, 다음 단계(시간선)가 그 안의 원자 문장을 골라 순서와 날짜를 붙인다. 그래서 여기서 만드는
원자 문장의 `day`는 모두 None이다. 이름은 부르는 쪽이 준 공급자(`NameSource`)에게서만 얻는다.

원자 문장의 id는 `<context>-<글자><번호>`다: f = 사실, c = 규칙표 칸의 진술, e = 사례나 파생
값, s = 재진술, r = 수정, a = 비권위 재언급. context의 id가 세계 안에서 겹치지 않으면 문장
id도 겹치지 않는다.
"""

from __future__ import annotations

import dataclasses
import hashlib
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from fcl.bench.data.names import NEAR_PERSON_SHARE, NameSupplyError

VERBS_PER_WORLD = 12  # data-spec §3.1. 직책 6, 결과 12, 색 10은 vocab에 있다
MAX_ATTEMPTS = 10_000  # 거부 표집의 상한
_NEAR_BASES = 5  # 근접 이름의 짝으로 시도해 볼 사람 수

Count = int | tuple[int, int]  # 값 하나이거나, 고르게 뽑을 [아래, 위](양 끝 포함)


class LatentError(RuntimeError):
    """조건에 맞는 잠재 구조를 만들지 못했다."""


class NameSource(Protocol):
    """이름 공급자. `names.NameProvider`가 이 꼴이다."""

    def person(self) -> str: ...
    def place(self) -> str: ...
    def thing(self) -> str: ...
    def verb(self) -> str: ...
    def near_person(self, name: str) -> str: ...


@dataclass(frozen=True)
class Revision:
    """수정 하나(REV-*)와, 뒤따를 비권위 재언급(없으면 None).

    `anti`는 `statement`보다 뒤에만 놓을 수 있다. 언제 넣을지는 시간선이 정한다.
    """

    statement: dict
    anti: dict | None = None


@dataclass(frozen=True)
class LatentContext:
    """context(장소나 집) 하나의 잠재 구조와 원자 문장 후보.

    - `latent`: 처음 상태. 계약의 world.json에 쓰는 규칙표(F1)나 구성원(F2)의 행이다.
    - `facts`: 소속(BIND) 또는 머리·보고선·자기 badge. 이 순서로 읽으면 앞뒤가 맞는다.
    - `rules`: 규칙표 칸의 진술(CELL). 규칙을 진술하는 렌더링만 쓴다. 구멍 칸은 없다.
    - `events`: 칸을 드러내는 사례(INST) 또는 파생 값(DERIVED). 처음 상태의 값을 말하므로 그
      값을 바꾸는 수정보다 앞에만 놓을 수 있다.
    - `restates`: 같은 사례를 다시 말하는 INST(`events`와 같은 제약).
    - `revisions`: 수정 후보. 뒤의 것은 앞의 것이 일어난 상태에서 계산했으므로 순서를 지킨다.
      모두 넣어야 하는 것은 아니다. 하나를 빼면 그 뒤의 것을 `propose_*`로 다시 만든다.
    - `near`: (이 context의 사람, 다른 context에 있는 철자가 가까운 사람)
    - `iso_of`: 규칙표를 베낀 앞 context의 id
    """

    context: str
    family: str
    place: str
    schema: str
    persons: tuple[str, ...]
    latent: tuple[Mapping, ...]
    facts: tuple[dict, ...]
    rules: tuple[dict, ...] = ()
    events: tuple[dict, ...] = ()
    restates: tuple[dict, ...] = ()
    revisions: tuple[Revision, ...] = ()
    things: tuple[str, ...] = ()
    near: tuple[tuple[str, str], ...] = ()
    iso_of: str | None = None

    def record(self) -> dict:
        """계약의 `world.json`에 들어가는 context 레코드."""
        return {
            "context": self.context,
            "family": self.family,
            "place": self.place,
            "schema": self.schema,
            {"F1": "table", "F2": "members"}[self.family]: [dict(row) for row in self.latent],
        }

    def statements(self) -> tuple[dict, ...]:
        """원자 문장 후보 전부. 이 순서로 재생하면 어긋나지 않는다."""
        revised = [
            statement
            for revision in self.revisions
            for statement in (revision.statement, revision.anti)
            if statement is not None
        ]
        return (*self.facts, *self.rules, *self.events, *self.restates, *revised)


def seeded_random(seed: int, *labels: str) -> random.Random:
    """세계 seed와 쓰임새마다 따로 도는 난수. 같은 인자면 같은 열이다."""
    text = ":".join(("fcl.latent", str(seed), *labels))
    return random.Random(int.from_bytes(hashlib.sha256(text.encode()).digest(), "big"))


def make_statement(stmt: str, kind: str, context: str | None, **slots) -> dict:
    return {"stmt": stmt, "kind": kind, "context": context, "day": None, "slots": slots}


# --- 매개변수 -----------------------------------------------------------------------


def check_params(params) -> None:
    """매개변수마다 그 class의 `RANGES`(data-spec의 범위) 안인지 본다."""
    for field in dataclasses.fields(params):
        low, high = params.RANGES[field.name]
        value = getattr(params, field.name)
        ends = value if isinstance(value, tuple) else (value, value)
        numeric = int if isinstance(field.default, int) else (int, float)
        if (
            len(ends) != 2
            or any(isinstance(end, bool) or not isinstance(end, numeric) for end in ends)
            or not low <= ends[0] <= ends[1] <= high
        ):
            raise ValueError(f"{field.name}={value!r} is outside {low}..{high}")


def draw_count(rng: random.Random, count: Count) -> int:
    return rng.randint(*count) if isinstance(count, tuple) else count


# --- 이름 ----------------------------------------------------------------------------


def draw_verbs(names: NameSource) -> tuple[str, ...]:
    """세계 하나가 쓰는 동사 어간. context들이 이 어휘를 나눠 쓴다."""
    return tuple(names.verb() for _ in range(VERBS_PER_WORLD))


def draw_persons(
    rng: random.Random, names: NameSource, count: int, others: Sequence[LatentContext]
) -> tuple[tuple[str, ...], tuple[tuple[str, str], ...]]:
    """새 context의 사람 `count`명과 근접 이름 쌍.

    쌍의 짝은 `others`(앞의 다른 context들)의 사람이고, 한 사람은 쌍 하나에만 든다. 새 사람이
    근접 이름일 확률을 `NEAR_PERSON_SHARE`의 절반으로 두면 쌍에 드는 사람이 그 비율이 된다.
    """
    paired = {name for other in others for pair in other.near for name in pair}
    free = [name for other in others for name in other.persons if name not in paired]
    persons, near = [], []
    for _ in range(count):
        name = None
        if free and rng.random() < NEAR_PERSON_SHARE / 2:
            for base in rng.sample(free, min(_NEAR_BASES, len(free))):
                try:
                    name = names.near_person(base)
                except NameSupplyError:
                    continue  # 이 사람과 가까운 이름이 남지 않았다. 다른 사람으로 다시 한다
                near.append((name, base))
                free.remove(base)
                break
        persons.append(names.person() if name is None else name)
    return tuple(persons), tuple(near)

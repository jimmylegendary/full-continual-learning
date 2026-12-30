"""칸 하나의 행을 모아 조각, 이웃 쌍, 가지의 상태로 만든다(criteria.md 1절과 3절).

`observe(CellInput)`이 `Observed`를 준다. 파일을 읽지 않고, 임계값을 보지 않는다.

- 칸의 가지는 (세계, 기반, 자리, 쓰기 설정 hash, k, init_seed, 판독)으로 계산한 id다. 다른 칸의
  가지로 낸 행이 섞여 있어도 버리므로 이 칸의 발산 수에 닿지 않는다. 그런 행이 shard에 있으면
  읽는 쪽(`runs.py`)이 순서 1의 문제로 적는다.
- 유효한 조각: 본 판정 질문 20개의 출력이 네 조건 모두에 있다. 쓰기 중에 발산한 가지를 쓴
  조건은 행이 없어도 있는 것으로 본다(모두 형식 실패다). 질문이 없는 조각은 유효하지 않다. 끝나지
  않은 실행 단위의 행은 읽는 쪽(`runs.py`)이 넣지 않는다.
- 「생성하지 않음(발산)」으로 적힌 행인데 meta.json에 쓰기 단계의 발산이 없으면 출력이 없는
  것으로 본다.
- `base`나 `ctx`의 본 판정 생성에 유한하지 않은 첫 답 자리 logit이 있으면 `problems`에 더한다
  (순서 1).
- 누적 가지는 그 context의 앞 snapshot 가운데 쓰기 중에 발산한 것이 있으면 발산한 것이다.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from experiments.p1.spk1.common import ids
from experiments.p1.spk1.judge import divergence, score
from experiments.p1.spk1.judge.divergence import DIVERGED
from experiments.p1.spk1.judge.score import CORRECT, FORMAT_FAIL, MAIN, RIVAL, Grade, World

CONDITIONS = ids.CONDITIONS


@dataclass(frozen=True)
class Cell:
    """(기반, 가지의 자리와 rank, 증강, 쓰기 방식, k). criteria.md 1절의 「판정의 칸」."""

    base: str
    k: int
    site: str = ids.SITE_DOWN_ALL_R8
    augmentation: str = "none"
    write_method: str = "untrained"


@dataclass
class WorldInput:
    """세계 하나에서 이 칸이 읽는 것. 없는 것은 비워 둔다."""

    world: World
    init_seed: int
    write_hash: str
    control: Sequence[Mapping] = ()  # 이 기반의 base와 ctx의 답 행
    answers: Sequence[Mapping] = ()  # write와 wrong의 답 행
    metas: Mapping[str, Mapping] = field(default_factory=dict)  # 가지 id -> meta.json
    general_text: Sequence[Mapping] = ()  # 쓴 가지의 일반 글 행
    recall: Sequence[Mapping] = ()


@dataclass
class CellInput:
    cell: Cell
    worlds: Sequence[WorldInput]
    empty_text: Sequence[Mapping] | None = None  # 빈 가지의 일반 글 행
    problems: Sequence[str] = ()  # 이 칸을 INVALID로 만드는 것(순서 1)
    value_token_ids: Mapping | None = None


@dataclass
class Piece:
    id: str
    branch: str
    valid: bool
    labels: dict[str, tuple[str, ...] | None]  # 조건 -> 표지 20개(질문 id 순). 없으면 None

    def count(self, condition: str, name: str) -> int:
        return self.labels[condition].count(name)


@dataclass
class ObservedWorld:
    source: WorldInput
    solo: dict[str, str]  # 조각 id -> 가지 id
    pieces: dict[str, Piece]
    status: dict[str, str]  # 조각 직후 가지 id -> 상태
    chain_diverged: dict[str, int]  # context id -> 누적에서 발산한 snapshot의 번호
    grades: dict[tuple[str, str, str], Grade]

    @property
    def world(self) -> World:
        return self.source.world

    @property
    def valid_pairs(self) -> list[tuple[Piece, Piece]]:
        found = [(self.pieces[a], self.pieces[b]) for a, b in self.world.pairs]
        return [pair for pair in found if pair[0].valid and pair[1].valid]

    def uses_diverged(self, question: str, reading: str, condition: str) -> bool:
        """발산한 가지(누적에서는 그 snapshot이나 앞 snapshot)로 답하는가."""
        if condition not in ("write", "wrong"):
            return False
        context, place = self.world.branch_place(question, reading, condition)
        if reading == "solo":
            return self.status[self.solo[ids.piece_id(context, int(place[-1]))]] == DIVERGED
        return context in self.chain_diverged and self.chain_diverged[context] <= int(reading[1:])

    def label(self, question: str, reading: str, condition: str) -> str | None:
        """발산과 유한하지 않은 보조 생성까지 반영한 표지. 출력이 없으면 None."""
        if self.uses_diverged(question, reading, condition):
            return FORMAT_FAIL
        grade = self.grades.get((question, reading, condition))
        if grade is None or not grade.generated:
            return None
        return grade.label if grade.finite else FORMAT_FAIL

    def hit_piece_rule(self, question: str, reading: str, condition: str) -> bool | None:
        """발산까지 반영한 `hit_piece_rule`. 조각 직후 2-hop이 아니면 None이다.

        최종 표지가 format_fail이면 답이 없으므로 거짓이다(toy_world_spec.md 6.4절).
        """
        grade = self.grades[question, reading, condition]
        if grade.hit_piece_rule is None:
            return None
        return grade.hit_piece_rule and self.label(question, reading, condition) != FORMAT_FAIL


@dataclass
class Observed:
    cell: Cell
    worlds: list[ObservedWorld]
    problems: list[str]
    empty_text: Sequence[Mapping] | None
    value_token_ids: Mapping | None

    @property
    def status(self) -> dict[str, str]:
        return {branch: s for world in self.worlds for branch, s in world.status.items()}


def branch_id(cell: Cell, source: WorldInput, context: str, reading: str) -> str:
    return ids.branch_id(
        context, cell.base, cell.site, source.write_hash, cell.k, source.init_seed, reading
    )


def own_branches(cell: Cell, source: WorldInput) -> dict[tuple[str, str], str]:
    """(context id, 가지의 판독) -> 가지 id. 조각 직후 다섯과 누적 여섯이다."""
    readings = [f"solo-p{n}" for n in range(1, ids.ORIGINAL_PIECES + 1)]
    readings += [f"v{n}" for n in range(1, ids.CORRECTION_NUMBER + 1)]
    return {
        (context, reading): branch_id(cell, source, context, reading)
        for context in source.world.contexts
        for reading in readings
    }


def pieces_of_branch(plan: Mapping, branch: str) -> list[str]:
    """가지의 id가 뜻하는 쓴 조각들(쓴 차례대로). `plan`은 그 세계의 plan.json이다.

    조각 직후(`solo-pN`)는 그 context의 N번 조각 하나, 누적(`vN`)은 `context_pieces`의 앞 N개다.
    그 세계의 가지의 id가 아니면 빈 목록이다.
    """
    try:
        found = ids.parse_branch_id(branch)
    except ValueError:
        return []
    pieces, number = plan["context_pieces"].get(found.context, []), int(found.reading[-1])
    return pieces[:number] if found.reading.startswith("v") else pieces[number - 1 : number]


def solo_place(piece: str) -> tuple[str, str]:
    context, number = ids.parse_piece_id(piece)
    return context, f"solo-p{number}"


def observe_world(cell: Cell, source: WorldInput) -> ObservedWorld:
    world = source.world
    own = own_branches(cell, source)
    mine = set(own.values())
    rows = [row for row in source.answers if row["branch_id"] in mine]
    grades = score.grade(world, [*source.control, *rows])
    metas = {branch: source.metas.get(branch) for branch in mine}
    solo = {piece: own[solo_place(piece)] for piece in world.main}

    def main(piece: str, condition: str) -> list[Grade | None]:
        return [grades.get((q, MAIN[0], condition)) for q in world.main[piece]]

    def flags(piece: str, condition: str) -> list[bool | None]:
        return [None if g is None else g.finite for g in main(piece, condition)]

    # 조각의 유효함은 쓰기 단계의 발산만 알면 정해지고, 가지의 상태는 유효함까지 알아야 정해진다.
    valid = {}
    for piece in world.main:
        writer = {"write": piece, "wrong": world.neighbour(piece)}
        valid[piece] = bool(world.main[piece]) and all(
            divergence.write_diverged(metas[solo[writer[c]]] if c in writer else None)
            or None not in flags(piece, c)
            for c in CONDITIONS
        )
    status = {
        solo[piece]: divergence.branch_status(
            metas[solo[piece]],
            flags(piece, "write") + flags(world.neighbour(piece), "wrong"),
            valid[piece],
        )
        for piece in world.main
    }
    chain_diverged = {}
    for context in world.contexts:
        for number in range(1, ids.CORRECTION_NUMBER + 1):
            if divergence.write_diverged(metas[own[context, f"v{number}"]]):
                chain_diverged[context] = number
                break

    observed = ObservedWorld(source, solo, {}, status, chain_diverged, grades)
    for piece, questions in world.main.items():
        labels = {}
        for condition in CONDITIONS:
            found = tuple(observed.label(q, MAIN[0], condition) for q in questions)
            labels[condition] = None if None in found else found
        observed.pieces[piece] = Piece(piece, solo[piece], valid[piece], labels)
    return observed


def nonfinite_control(observed: ObservedWorld) -> Counter:
    """조건 -> `base`, `ctx`의 본 판정 생성 가운데 첫 답 자리 logit이 유한하지 않은 수."""
    found = Counter()
    for questions in observed.world.main.values():
        for question in questions:
            for condition in ("base", "ctx"):
                grade = observed.grades.get((question, MAIN[0], condition))
                found[condition] += grade is not None and grade.finite is False
    return +found


def nonfinite_problems(world_id: str, found: Mapping[str, int]) -> list[str]:
    """그 수(조건 -> 수)가 순서 1인 까닭. 0인 조건에는 없다. 재는 실행 단위도 이것으로 INVALID가 된다."""
    return [
        f"{world_id}: {condition}의 본 판정 생성 {count}개에서 첫 답 자리 logit이 유한하지 않다"
        for condition, count in sorted(found.items())
        if count
    ]


def observe(data: CellInput) -> Observed:
    worlds = [observe_world(data.cell, source) for source in data.worlds]
    problems = list(data.problems)
    for observed in worlds:
        problems += nonfinite_problems(observed.world.id, nonfinite_control(observed))
    return Observed(data.cell, worlds, problems, data.empty_text, data.value_token_ids)


def pair_counts(pair: tuple[Piece, Piece]) -> dict[str, int]:
    """쌍 하나(40문항)의 조건마다 맞힌 수와, `write`의 `rival` 수."""
    counts = {c: sum(piece.count(c, CORRECT) for piece in pair) for c in CONDITIONS}
    counts[RIVAL] = sum(piece.count("write", RIVAL) for piece in pair)
    return counts

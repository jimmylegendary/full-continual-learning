"""문항의 근거와 식별 가능성 검사 L12(data-spec §5.7, §7.3).

근거는 답을 정한 문장들이다(`replay.resolve`). 직접 말한 문장 하나로 답하면 그 문장뿐이고, 상속
규칙을 써야 답이 나오면 규칙의 근거가 더해진다: 규칙을 진술하는 렌더링에서는 규칙 문장, 관측
렌더링에서는 서로 다른 구성원의 파생 값 두 건과 그것을 풀이하는 보고선과 badge 문장이다.
data-examples F2-q2, F2-q3의 예시는 파생 값을 한 건만 적었지만 여기서는 규칙대로 두 건이다.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from fcl.bench.data.replay import ReplayError, WorldState, resolve
from fcl.contracts import vocab


def evidence_pieces(
    stmts: Collection[str], pieces: Sequence[tuple[str, Sequence[str]]]
) -> tuple[str, ...]:
    """문장들이 든 조각의 id(투입 순서). `pieces`는 (조각 id, 문장 id들)의 열이다.

    여러 조각에 나오는 문장(문서마다 되풀이되는 규칙 진술)은 다른 근거가 든 조각에서 찾고,
    없으면 처음 나온 조각을 쓴다.
    """
    homes = {
        stmt: [piece for piece, inside in pieces if stmt in inside] for stmt in dict.fromkeys(stmts)
    }
    if lost := [stmt for stmt, found in homes.items() if not found]:
        raise ValueError(f"no piece holds the evidence statements {lost}")
    chosen = {found[0] for found in homes.values() if len(found) == 1}
    for found in homes.values():
        if not chosen.intersection(found):
            chosen.add(found[0])
    return tuple(piece for piece, _ in pieces if piece in chosen)


def item_pieces(
    subtype: str,
    slots: Mapping[str, str],
    statements: Mapping[str, Mapping],
    pieces: Sequence[tuple[str, Sequence[str]]],
) -> tuple[str, ...]:
    """문항에 답하는 데 필요한 조각(투입 순서). 정해지지 않는 문항이면 비어 있다.

    `statements`는 {문장 id: 원자 문장}이다. 조각에 실제로 실린 문장만 재생하므로 규칙이
    진술되는지는 `pieces`가 정한다.
    """
    state = WorldState.replay(statements[stmt] for _, inside in pieces for stmt in inside)
    return evidence_pieces(resolve(subtype, slots, state).evidence, pieces)


@dataclass(frozen=True)
class Identified:
    """L12의 판정. `reason`은 통과면 None이고, 모호하면 다음 가운데 하나다.

    - conflict: 문장들이 모순되거나 답이 둘 이상이다
    - undetermined: 근거나 전체가 답을 정하지 못한다
    - mismatch: 근거만의 답, 전체의 답, 문항에 적힌 정답이 서로 다르다
    """

    reason: str | None
    from_evidence: str | None = None
    from_all: str | None = None

    @property
    def ok(self) -> bool:
        return self.reason is None


def identify(
    subtype: str,
    slots: Mapping[str, str],
    statements: Sequence[Mapping],
    evidence: Collection[str],
    *,
    gold: str | None = None,
    state: WorldState | None = None,
) -> Identified:
    """근거 문장만 재생해도 정답이 하나로 정해지고 전체 재생의 정답과 같은가.

    `statements`는 한 렌더링의 문장 전부(투입 순서), `evidence`는 그 가운데 근거의 id다. `gold`를
    주면 문항에 적힌 정답과도 견준다. `state`는 이미 전체를 재생한 상태가 있을 때 준다. 정답이
    보류인 되묻기 문항은 대상이 아니다.
    """
    if not vocab.SUBTYPES[subtype].answerable:
        raise ValueError(f"L12 is for answerable items, not {subtype}")
    if lost := set(evidence) - {statement["stmt"] for statement in statements}:
        raise ValueError(f"the evidence is not in the statements: {sorted(lost)}")
    only = [statement for statement in statements if statement["stmt"] in evidence]
    try:
        alone = resolve(subtype, slots, WorldState.replay(only, partial=True)).value
        whole = resolve(subtype, slots, state or WorldState.replay(statements)).value
    except ReplayError:  # AmbiguousAnswer도 여기 든다
        return Identified("conflict")
    if alone is None or whole is None:
        return Identified("undetermined", alone, whole)
    if alone != whole or gold not in (None, whole):
        return Identified("mismatch", alone, whole)
    return Identified(None, alone, whole)

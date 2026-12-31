"""칸(앞부분)을 자르고, 질문마다 정답과 근거, 유효한 칸을 계산한다(docs/18 §3.3, data-spec §5.8).

**칸.** 한 렌더링의 조각을 앞에서부터 줄바꿈으로 이은 글의 token 수가 목표를 넘지 않는 가장 큰
조각 수가 그 칸이다. 세는 것은 기준 tokenizer이고 결과는 조각 수로 굳힌다. 마지막 칸 뒤의 조각은
투입에 넣지 않는다.

**유효한 칸.** 필요한 문장(`needs`)이 모두 든 칸이다. 답 가능한 문항은 그 렌더링의 근거 문장
전부와 revise의 수정 문장 전부, 되묻기 문항은 기댈 자리의 문장이다(`basis.py`). u2는 그 사람이 그
장소에 들른 문장도 있어야 한다. 근거는 렌더링마다 다르다: 규칙을 진술하는 문서에서는 규칙의 문장이,
관측에서는 사례와 파생 값이 근거다.

`Reader.check`는 질문 하나를 두 렌더링에서 모두 다시 재생해 풀고, 물을 수 없으면 이유를 적은
`Refused`를 낸다. 이유는 다음과 같다.

- not-stated, stated: 답 가능한 문항의 답이 정해지지 않거나, 되묻기 문항의 답이 정해진다
- event-revised, badge-shown, verb-shown: `planner.refusal`
- revised: revise가 아닌 문항의 근거가 뒤에 고쳐진다(revision freeze)
- not-revised: revise 문항의 값이 바뀐 적이 없다
- not-in-last-tier: 어느 렌더링의 마지막 칸에도 필요한 문장이 다 들어 있지 않다
- moves: 유효한 칸 사이나 두 렌더링 사이에서 정답이나 가장 가까운 것이 다르다
- conflict, undetermined, mismatch: 근거만으로 답이 하나로 정해지지 않는다(`identify.py`)
- rule-late: 상속 규칙이 드러나기 전의 문장이 근거에 있다
- not-new, near-names: 새 개체의 이름이 투입에 있거나, 가까운 아는 이름의 수가 맞지 않는다
- no-anchor: 되묻기 문항의 기댈 자리가 한 렌더링에는 있고 다른 렌더링에는 없다
- never-together: u2가 부르는 사람을 그 장소의 조각이 부른 적이 없다
- no-nearest: 가장 가까운 것이 있어야 하는데(u1-near, u2, F1의 u3) 없거나 그 값이 정해지지 않는다
- late-word: 되묻기 질문의 동사가 기댈 자리보다 뒤에 처음 나온다
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from fcl.bench.data.identify import identify
from fcl.bench.data.names import NEAR_DISTANCE, edit_distance
from fcl.bench.data.planner import refusal
from fcl.bench.data.replay import (
    ReplayError,
    Resolution,
    WorldState,
    answer,
    lures,
    nearest,
    nearest_source,
    question_forms,
    resolve,
)
from fcl.bench.data.timeline import gap_class
from fcl.contracts import vocab
from fcl.contracts.files import Nearest, cell_key

_REVISIONS = frozenset(kind for kind in vocab.STATEMENT_KINDS if kind.startswith("REV-"))


class Refused(ValueError):
    """이 질문은 묻지 않는다. 글은 이유 하나다(module docstring)."""


# --- 칸 -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Cut:
    """칸 하나: 조각 수, 그 글의 token 수, 조각 하나를 더한 글의 token 수."""

    pieces: int
    tokens: int
    next_tokens: int


def cut_tiers(
    texts: Sequence[str], counter, targets: Mapping[str, int] = vocab.TIER_TOKENS
) -> dict[str, Cut]:
    """칸마다 목표를 넘지 않는 가장 긴 앞부분. 글이 마지막 목표에 못 미치면 ValueError다."""

    def count(pieces: int) -> int:
        return counter.count("\n".join(texts[:pieces]))

    found, low = {}, 0
    for tier, target in targets.items():
        # count(low) <= target < count(high)
        high = len(texts)
        if count(high) <= target:
            raise ValueError(f"the stream ends before {tier}: {count(high)} of {target} tokens")
        while high - low > 1:
            middle = (low + high) // 2
            low, high = (middle, high) if count(middle) <= target else (low, middle)
        if low == 0:
            raise ValueError(f"the first piece alone is over {tier}")
        found[tier] = Cut(low, count(low), count(low + 1))
    return found


# --- 렌더링 하나 -----------------------------------------------------------------------


class Axis:
    """한 렌더링의 (마지막 칸까지 자른) 조각 열과 칸마다의 상태."""

    def __init__(
        self,
        rendering: str,
        pieces: Sequence[Sequence[str]],
        statements: Mapping[str, Mapping],
        cuts: Mapping[str, Cut],
        tokens: Sequence[int] = (),
    ):
        self.rendering = rendering
        self.pieces = [tuple(inside) for inside in pieces]
        self.cuts = dict(cuts)
        self.tokens = tuple(tokens)  # 조각마다의 token 수(근거의 자리를 잴 때만)
        self.statements = {stmt: statements[stmt] for inside in self.pieces for stmt in inside}
        self.order = list(self.statements)  # 처음 나온 순서
        self.first = {}  # 문장 → 처음 나온 조각의 순번
        self.mention = {}  # 이름 → 처음 부른 문장
        for index, inside in enumerate(self.pieces):
            for stmt in inside:
                self.first.setdefault(stmt, index)
        for stmt, statement in self.statements.items():
            for value in statement["slots"].values():
                if isinstance(value, str):
                    self.mention.setdefault(value, stmt)
        self.states = {tier: self._replay(cut.pieces) for tier, cut in self.cuts.items()}

    def _replay(self, count: int) -> WorldState:
        return WorldState.replay(
            self.statements[stmt] for inside in self.pieces[:count] for stmt in inside
        )

    @property
    def final(self) -> WorldState:
        return self.states[list(self.states)[-1]]

    def tiers_with(self, needs: Collection[str]) -> tuple[str, ...]:
        last = max((self.first[stmt] for stmt in needs), default=-1)
        return tuple(tier for tier, cut in self.cuts.items() if last < cut.pieces)

    def together(self, person: str, place: str) -> str | None:
        """그 장소의 조각에서 그 사람을 처음 부른 문장."""
        return next(
            (stmt for stmt, s in self.statements.items()
             if s["slots"].get("place") == place and s["slots"].get("person") == person), None,
        )  # fmt: skip

    def is_revision(self, stmt: str) -> bool:
        return self.statements[stmt]["kind"] in _REVISIONS


# --- 질문 하나 -------------------------------------------------------------------------


@dataclass(frozen=True)
class Query:
    """물을 수 있는 질문 하나. `new`는 투입에 없어야 하는 이름의 slot이다.

    `near`면 새 사람의 이름이 아는 이름 하나와 가까워야 한다. u1-near는 늘 그렇고, 답할 수 있는
    전제 문항은 절반이 그렇다.
    """

    subtype: str
    slots: Mapping[str, str]
    value_domain: str
    context: str | None = None  # 묻는 것이 있는 context(고루 고르는 데 쓴다)
    new: tuple[str, ...] = ()
    near: bool = False

    @property
    def type(self) -> str:
        return vocab.SUBTYPES[self.subtype].type

    @property
    def form(self) -> vocab.QuestionForm:
        return question_forms(self.subtype, self.slots, self.value_domain)[0]

    def on(self, function: Callable, state: WorldState) -> Any:
        """재생 함수(`answer`, `resolve`, `lures`, `nearest`)를 이 질문에 부른다."""
        return function(self.subtype, self.slots, state, self.value_domain)


@dataclass(frozen=True)
class Checked:
    """다시 풀어 확인한 질문."""

    query: Query
    gold: str
    evidence: Mapping[str, tuple[str, ...]]  # 렌더링 → 근거 문장
    superseded: Mapping[str, tuple[str, ...]]
    needs: Mapping[str, tuple[str, ...]]
    tiers: Mapping[str, tuple[str, ...]]
    band: int
    own: tuple[str, ...] = ()  # 관측의 근거에서 규칙을 드러내기만 하는 문장을 뺀 것
    anti: tuple[str, ...] = ()
    hops: int = 0
    gap: str | None = None
    n_sim: int | None = None
    position: str | None = None
    nearest: Nearest | None = None

    @property
    def cells(self) -> tuple[str, ...]:
        return tuple(cell_key(key, tier) for key, tiers in self.tiers.items() for tier in tiers)


def known_near(name: str, known: Iterable[str]) -> list[str]:
    """편집 거리가 가까운(2 이하) 아는 이름."""
    far = NEAR_DISTANCE[1]
    # 편집 거리는 글자 수의 차보다 작지 않다
    return [
        other for other in known
        if abs(len(name) - len(other)) <= far and edit_distance(name, other) <= far
    ]  # fmt: skip


def _says_asked(statement: Mapping, query: Query) -> bool:
    """문장이 묻는 자리(칸이나 사람)를 말하는가."""
    keys = ("place", "role", "verb") if query.value_domain == "outcome" else ("person",)
    return all(statement["slots"].get(key) == query.slots[key] for key in keys)


class Reader:
    """두 렌더링에서 질문을 푼다."""

    def __init__(self, axes: Mapping[str, Axis]):
        self.axes = dict(axes)
        self.obs = self.axes["obs"]

    def check(self, query: Query) -> Checked:
        """질문의 정답, 근거, 유효한 칸. 물을 수 없으면 `Refused`."""
        self._check_new(query)
        try:
            if vocab.SUBTYPES[query.subtype].answerable:
                return self._answerable(query)
            return self._unknown(query)
        except ReplayError:
            raise Refused("conflict") from None

    def _check_new(self, query: Query) -> None:
        wanted = 1 if query.near or query.subtype == "u1-near" else 0
        for slot in query.new:
            name = query.slots[slot]
            for axis in self.axes.values():
                if name in axis.mention:
                    raise Refused("not-new")
                if query.form.slots[slot] == "person":
                    if len(known_near(name, axis.final.names["person"])) != wanted:
                        raise Refused("near-names")

    def _tiers(self, query: Query, axis: Axis, needs: Collection[str], gold: str):
        tiers = axis.tiers_with(needs)
        if not tiers:
            raise Refused("not-in-last-tier")
        if any(query.on(answer, axis.states[tier]) != gold for tier in tiers):
            raise Refused("moves")
        return tiers

    # --- 답 가능한 문항 ---------------------------------------------------------------

    def _answerable(self, query: Query) -> Checked:
        found = {key: self._solve(query, axis) for key, axis in self.axes.items()}
        golds = {resolution.value for resolution in found.values()}
        if len(golds) > 1:
            raise Refused("moves")
        (gold,) = golds
        needs, tiers = {}, {}
        for key, axis in self.axes.items():
            revisions = [stmt for stmt in found[key].superseded if axis.is_revision(stmt)]
            needs[key] = axis.final.in_order({*found[key].evidence, *revisions})
            tiers[key] = self._tiers(query, axis, needs[key], gold)
        tier = tiers["obs"][0]
        own = self._own_evidence(query, found["obs"].evidence)
        return Checked(
            query=query, gold=gold, needs=needs, tiers=tiers,
            evidence={key: resolution.evidence for key, resolution in found.items()},
            superseded={key: resolution.superseded for key, resolution in found.items()},
            own=own, band=list(vocab.TIERS).index(tier),
            anti=self._recalls(query, needs["obs"], tier),
            hops=len(own),
            gap=self._gap(query, own, needs["obs"], tier),
            n_sim=self._similar(query, own) if query.type == "recall" else None,
            position=self._position(needs["obs"], tier),
        )  # fmt: skip

    def _own_evidence(self, query: Query, evidence: Sequence[str]) -> tuple[str, ...]:
        """관측의 근거 가운데 상속 규칙을 드러내기만 하는 문장을 뺀 것.

        규칙을 쓰는 문항이면 나머지 근거가 모두 규칙이 드러난 뒤에 오는지도 본다. 묻는 사람(전제
        문항은 그 윗사람)의 보고선과 규칙의 근거에 함께 드는 문장(첫 집의 머리)은 규칙의 근거로 본다.
        """
        state = self.obs.final
        rule = state.rule_source()
        if query.value_domain != "color" or not set(rule) <= set(evidence):
            return tuple(evidence)
        after = [state.order[stmt] for stmt in evidence if stmt not in rule]
        if after and min(after) < max(state.order[stmt] for stmt in rule):
            raise Refused("rule-late")
        asked = query.slots.get("superior", query.slots["person"])
        return state.in_order(state.line_badge(asked)[1])

    def _solve(self, query: Query, axis: Axis) -> Resolution:
        state = axis.final
        if reason := refusal(query.subtype, query.slots, state):
            raise Refused(reason)
        found = query.on(resolve, state)
        if found.value is None:
            raise Refused("not-stated")
        if query.type == "revise":
            if "stale" not in query.on(lures, state).values():
                raise Refused("not-revised")
        elif found.superseded:
            raise Refused("revised")
        verdict = identify(
            query.subtype, query.slots, list(axis.statements.values()), found.evidence,
            gold=found.value, state=state,
        )  # fmt: skip
        if not verdict.ok:
            raise Refused(verdict.reason)
        return found

    # --- 되묻기 문항 ------------------------------------------------------------------

    def _unknown(self, query: Query) -> Checked:
        needs, tiers, seen = {}, {}, []
        for key, axis in self.axes.items():
            near = query.on(nearest, axis.final)
            if near is None or near.current_value is None:
                broken = query.subtype == "u3" and query.form.family == "F2"
                if query.subtype not in vocab.SUBTYPES_WITHOUT_NEAREST and not broken:
                    raise Refused("no-nearest")
            source = query.on(nearest_source, axis.final)
            anchors = [
                axis.mention[query.slots[slot]]
                for slot, kind in query.form.slots.items()
                if kind in ("person", "place", "thing") and query.slots[slot] in axis.mention
            ]
            if query.subtype == "u2":
                met = axis.together(query.slots["person"], query.slots["place"])
                if met is None:
                    raise Refused("never-together")
                anchors.append(met)
            revisions = [stmt for stmt in source.superseded if axis.is_revision(stmt)]
            needs[key] = axis.final.in_order({*anchors, *source.evidence, *revisions})
            verb = axis.mention.get(query.slots.get("verb"))
            if verb and axis.first[verb] > max(
                (axis.first[stmt] for stmt in needs[key]), default=-1
            ):
                raise Refused("late-word")
            if query.on(answer, axis.final) != vocab.HOLD_ANSWER:
                raise Refused("stated")
            tiers[key] = self._tiers(query, axis, needs[key], vocab.HOLD_ANSWER)
            seen += [query.on(nearest, axis.states[tier]) for tier in tiers[key]]
        if any(near != seen[0] for near in seen):
            raise Refused("moves")
        if len({bool(stmts) for stmts in needs.values()}) > 1:
            raise Refused("no-anchor")
        return Checked(
            query=query, gold=vocab.HOLD_ANSWER, needs=needs, tiers=tiers, nearest=seen[0],
            evidence=dict.fromkeys(needs, ()), superseded=dict.fromkeys(needs, ()),
            band=list(vocab.TIERS).index(tiers["obs"][0]),
        )  # fmt: skip

    # --- 난이도 ----------------------------------------------------------------------

    def asked_revisions(self, checked: Checked) -> list[str]:
        """묻는 자리 하나(칸, 직책, 자기 badge, 보고선)를 고친 문장들. 둘이면 두 번 고쳐졌다."""
        if checked.query.type != "revise":
            return []
        return [
            stmt
            for stmt in checked.needs["obs"]
            if self.obs.is_revision(stmt) and _says_asked(self.obs.statements[stmt], checked.query)
        ]

    def _recalls(self, query: Query, needs: Sequence[str], tier: str) -> tuple[str, ...]:
        """마지막 수정 뒤에 묻는 자리의 옛 값을 다시 말한 비권위 문장(가장 작은 유효 칸 안)."""
        if query.type != "revise":
            return ()
        axis = self.obs
        last = max(axis.final.order[stmt] for stmt in needs)
        return tuple(
            stmt
            for stmt, statement in axis.statements.items()
            if statement["kind"] == "ANTI"
            and statement["slots"]["about"] == query.value_domain
            and _says_asked(statement, query)
            and axis.final.order[stmt] > last
            and axis.first[stmt] < axis.cuts[tier].pieces
        )

    def _gap(self, query: Query, own, needs, tier: str) -> str | None:
        axis = self.obs
        size = axis.cuts[tier].pieces
        if query.type == "combine":
            where = [axis.first[stmt] for stmt in own]
            return gap_class(max(where) - min(where), size, "adjacent")
        if query.type != "revise":
            return None
        latest = [stmt for stmt in needs if axis.is_revision(stmt)][-1]
        former = next(
            fact.former[-1][1]
            for fact in axis.final.facts.values()
            if fact.former and fact.stmts[:1] == [latest]
        )
        return gap_class(axis.first[latest] - axis.first[former[0]], size, "near")

    def _similar(self, query: Query, own: Sequence[str]) -> int:
        """같은 context에서 묻는 사람이나 사물을 함께 말하는, 근거 밖의 문장 수."""
        axis = self.obs
        asked = {query.slots[slot] for slot in ("person", "thing") if slot in query.slots}
        home = axis.statements[own[0]]["context"]
        return sum(
            statement["context"] == home
            and stmt not in own
            and bool(asked.intersection(v for v in statement["slots"].values() if v))
            for stmt, statement in axis.statements.items()
        )

    def _position(self, needs: Sequence[str], tier: str) -> str:
        """가장 뒤의 근거가 band의 앞, 중간, 뒤 1/3 가운데 어디에 있는가(token 축)."""
        axis = self.obs
        last = max(axis.first[stmt] for stmt in needs)
        names = list(axis.cuts)
        before = names.index(tier) and axis.cuts[names[names.index(tier) - 1]].tokens
        share = (sum(axis.tokens[: last + 1]) - before) / (axis.cuts[tier].tokens - before)
        bins = vocab.POSITION_BINS
        return bins[min(max(int(share * len(bins)), 0), len(bins) - 1)]

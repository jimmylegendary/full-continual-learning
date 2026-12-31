"""원자 문장을 시간순으로 재생해 정답, 근거, 오답 유형을 계산한다(data-spec §3.3, §5, §6.2).

사람이 붙이는 값은 없다. `WorldState`가 문장을 하나씩 받아 상태를 고치고, `resolve`가 질문
(하위유형과 slot)의 답과 그 답을 정한 문장들을 함께 낸다. `answer`와 `lures`, `nearest`는
그 상태를 읽는다.

**현재 badge**는 재귀 정의다: 자기 badge가 있으면 그것, 없으면 보고하는 사람의 현재 badge.

**상속 규칙이 드러나는 때**: 규칙 문장(RULE-INHERIT)이 나온 때이거나, 자기 badge가 없는 서로
다른 구성원의 파생 값(DERIVED)이 둘 나온 때다. 자기 badge를 가진 사람(head도 그렇다)의 파생 값은
이미 아는 badge를 되풀이할 뿐이라 증거로 세지 않는다. 파생 값은 그때까지의
보고선과 badge로 풀이될 때만 센다. 시간선은 보고선과 badge를 파생 값보다 앞에 두므로(§4.4) 온전한
세계에서는 늘 풀이되고, 근거 문장만 재생할 때(`identify`)에만 차이가 난다: 풀이에 필요한 문장이
빠지면 규칙이 드러나지 않는다.

**정답은 드러난 것만으로 정해진다.** 정해지지 않으면 not stated다. 상속으로 정해지는 badge는
규칙이 드러난 뒤에만 답이 된다. 자기 badge는 문장이 직접 말하므로 규칙이 필요 없다.

문장이 앞과 모순되면(수정 없이 다른 값, 옛 값이 지금 값과 다른 수정, 수정보다 앞선 ANTI)
`ReplayError`다. 오류를 낸 상태는 버린다. 문장의 형식은 보지 않는다(`files.check_statement`).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from fcl.bench.data.names import NEAR_DISTANCE, edit_distance
from fcl.contracts import vocab
from fcl.contracts.files import Nearest

RULE_EXAMPLES = 2  # 규칙을 드러내는 데 필요한 서로 다른 구성원의 파생 값 수


class ReplayError(ValueError):
    """문장 열이 스스로 모순된다."""


class AmbiguousAnswer(ReplayError):
    """질문의 답이 하나로 정해지지 않고 둘 이상이다."""


@dataclass
class Fact:
    """상태의 한 자리. `stmts`는 지금 값을 말한 문장들, `former`는 고쳐지기 전의 (값, 문장들)."""

    value: str | None
    stmts: list[str] = field(default_factory=list)
    former: list[tuple[str | None, tuple[str, ...]]] = field(default_factory=list)

    def source(self) -> tuple[str, ...]:
        """지금 값을 처음 말한 문장."""
        return tuple(self.stmts[:1])

    def superseded(self) -> tuple[str, ...]:
        return tuple(stmt for _, stmts in self.former for stmt in stmts)

    def former_values(self) -> tuple[str, ...]:
        """지금 값과 다른 옛 값. 오래된 것부터."""
        values = dict.fromkeys(value for value, _ in self.former)
        return tuple(value for value in values if value not in (None, self.value))

    def values(self) -> tuple[str, ...]:
        """지금 값과 옛 값 모두."""
        now = () if self.value is None else (self.value,)
        return (*now, *self.former_values())


Key = tuple[str, ...]  # (자리의 종류, 이름들…)


class WorldState:
    """지금까지의 문장이 정하는 상태.

    `partial=True`는 근거 문장만 골라 재생할 때다: 사이의 수정이 빠져 있을 수 있으므로 수정이
    말하는 옛 값이 지금 값과 달라도 받는다.
    """

    def __init__(self, *, partial: bool = False):
        self.partial = partial
        # role(place, person), cell(place, role, verb), superior(person), own(person),
        # worn(person: 파생 값이 보인 badge. badge가 바뀌면 지운다)
        self.facts: dict[Key, Fact] = {}
        # (place, person, verb, thing) → {결과: 처음 말한 문장}
        self.events: dict[Key, dict[str, str]] = {}
        self.members: dict[str, dict[str, None]] = {}  # 집 → 구성원(나온 순서)
        self.heads: dict[str, str] = {}  # 집 → head
        self.names: dict[str, dict[str, None]] = {"person": {}, "place": {}, "thing": {}}
        self.former_badges: dict[str, list[str]] = {}  # 사람 → 고쳐지기 전의 badge들
        self.badge_changes: dict[str, list[str]] = {}  # 사람 → 그 사람의 badge를 바꾼 수정 문장들
        self.order: dict[str, int] = {}  # 문장 id → 처음 나온 자리
        self._said_badges: dict[str, set[str]] = {}  # 문장이 직접 말한 badge
        self._aliases: dict[str, str] = {}
        self._rule_stmt: str | None = None
        self._rule_examples: dict[str, tuple[str, ...]] = {}  # 구성원 → 파생 값과 그 풀이

    @classmethod
    def replay(cls, statements: Iterable[Mapping], *, partial: bool = False) -> WorldState:
        state = cls(partial=partial)
        for statement in statements:
            state.apply(statement)
        return state

    # --- 읽기 ---------------------------------------------------------------------

    @property
    def rule_revealed(self) -> bool:
        return self._rule_stmt is not None or len(self._rule_examples) >= RULE_EXAMPLES

    def rule_source(self) -> tuple[str, ...]:
        """상속 규칙을 드러낸 문장들: 규칙 문장 하나, 없으면 파생 값 두 건과 그 풀이."""
        if self._rule_stmt is not None:
            return (self._rule_stmt,)
        if not self.rule_revealed:
            return ()
        return tuple(stmt for support in self._rule_examples.values() for stmt in support)

    def fact(self, *key: str) -> Fact | None:
        return self.facts.get(key)

    def value(self, *key: str) -> str | None:
        fact = self.facts.get(key)
        return None if fact is None else fact.value

    def in_order(self, stmts: Iterable[str]) -> tuple[str, ...]:
        """문장 id들을 처음 나온 순서로, 겹치지 않게."""
        return tuple(sorted(set(stmts), key=self.order.__getitem__))

    def places_of(self, person: str) -> tuple[str, ...]:
        """그 사람이 직책을 가진 장소들(정상인 세계에서는 하나다)."""
        return tuple(key[1] for key in self.facts if key[0] == "role" and key[2] == person)

    def house_of(self, person: str) -> str | None:
        return next((place for place, people in self.members.items() if person in people), None)

    def house_colors(self, person: str) -> tuple[str, ...]:
        """그 사람의 집에서 자기 badge로 나온 색들(옛 값도). 윗사람으로만 불린 사람은 아랫사람의
        집이다.
        """
        home = self.house_of(person) or next(
            (self.house_of(key[1]) for key, fact in self.facts.items()
             if key[0] == "superior" and fact.value == person), None,
        )  # fmt: skip
        found = [self.fact("own", other) for other in self.members.get(home, ())]
        return tuple(dict.fromkeys(value for fact in found if fact for value in fact.values()))

    def line_badge(self, person: str) -> tuple[str | None, tuple[str, ...], tuple[str, ...]]:
        """(현재 badge, 그것을 정한 문장들, 그 자리의 고쳐진 문장들). 규칙이 드러났는지는 보지
        않는다. 보고선이 끊겨 있으면 badge가 None이다.
        """
        support: list[str] = []
        superseded: list[str] = []
        seen: set[str] = set()
        while person not in seen:
            seen.add(person)
            if (own := self.fact("own", person)) is not None:
                support += own.source()
                superseded += own.superseded()
                if own.value is not None:
                    return own.value, tuple(support), tuple(superseded)
            superior = self.fact("superior", person)
            if superior is None or superior.value is None:
                return None, tuple(support), tuple(superseded)
            support += superior.source()
            superseded += superior.superseded()
            person = superior.value
        raise ReplayError(f"the lines of reporting form a loop at {person}")

    def colors(self) -> tuple[str, ...]:
        """투입이 말한 badge 전부(처음 나온 순서)."""
        return tuple(
            dict.fromkeys(
                value
                for key, fact in self.facts.items()
                if key[0] in ("own", "worn")
                for value in fact.values()
            )
        )

    # --- 고치기 --------------------------------------------------------------------

    def apply(self, statement: Mapping) -> None:
        """문장 하나를 상태에 더한다."""
        stmt, kind, s = statement["stmt"], statement["kind"], statement["slots"]
        self.order.setdefault(stmt, len(self.order))
        for slot, spec in vocab.STATEMENT_KINDS[kind].slots.items():
            if spec.type in self.names and s[slot] is not None:
                self.names[spec.type].setdefault(s[slot])

        match kind:
            case "NEUTRAL":
                pass
            case "ALIAS":
                self._aliases[s["alias"]] = s["place"]
            case "BIND":
                self._learn(("role", s["place"], s["person"]), s["role"], stmt)
            case "CELL":
                self._learn(("cell", s["place"], s["role"], s["verb"]), s["outcome"], stmt)
            case "INST":
                self._learn(("role", s["place"], s["person"]), s["role"], stmt)
                self._learn(("cell", s["place"], s["role"], s["verb"]), s["outcome"], stmt)
                event = (s["place"], s["person"], s["verb"], s["thing"])
                self.events.setdefault(event, {}).setdefault(s["outcome"], stmt)
            case "REV-BIND":
                self._revise(("role", s["place"], s["person"]), s["old_role"], s["new_role"], stmt)
            case "REV-CELL":
                key = ("cell", s["place"], s["role"], s["verb"])
                self._revise(key, s["old_outcome"], s["new_outcome"], stmt)
            case "HEAD":
                self._join(s["place"], s["person"])
                self.heads[s["place"]] = s["person"]
                self._learn(("superior", s["person"]), None, stmt)
                self._learn_own(s["person"], s["color"], stmt)
            case "EDGE":
                self._join(s["place"], s["person"])
                self._learn(("superior", s["person"]), s["superior"], stmt)
                if s["own_color"] is not None:
                    self._learn_own(s["person"], s["own_color"], stmt)
            case "OWN":
                self._join(s["place"], s["person"])
                self._learn_own(s["person"], s["color"], stmt)
            case "DERIVED":
                self._show_badge(s["place"], s["person"], s["color"], stmt)
            case "RULE-INHERIT":
                self._rule_stmt = self._rule_stmt or stmt
            case "REV-EDGE":
                self._revise_line(
                    "superior", s["place"], s["person"], s["old_superior"], s["new_superior"], stmt
                )
            case "REV-OWN":
                self._revise_line(
                    "own", s["place"], s["person"], s["old_color"], s["new_color"], stmt
                )
                if s["new_color"] is not None:
                    self._said_badges.setdefault(s["person"], set()).add(s["new_color"])
            case "ANTI":
                if s["old_value"] == self._anti_current(s):
                    raise ReplayError(f"{stmt} recalls a value that still holds")
            case _:
                raise ValueError(f"unknown statement kind: {kind!r}")

    def _learn(self, key: Key, value: str | None, stmt: str) -> None:
        fact = self.facts.setdefault(key, Fact(value))
        if fact.value != value:
            raise ReplayError(f"{stmt} says {value!r} for {key}, but it is {fact.value!r}")
        fact.stmts.append(stmt)

    def _learn_own(self, person: str, color: str, stmt: str) -> None:
        self._learn(("own", person), color, stmt)
        self._said_badges.setdefault(person, set()).add(color)

    def _join(self, place: str, person: str) -> None:
        self.members.setdefault(place, {}).setdefault(person)

    def _show_badge(self, place: str, person: str, color: str, stmt: str) -> None:
        self._join(place, person)
        badge, support, _ = self.line_badge(person)
        if badge is not None and badge != color:
            raise ReplayError(f"{stmt} shows {color} on {person}, but the badge is {badge}")
        self._learn(("worn", person), color, stmt)
        self._said_badges.setdefault(person, set()).add(color)
        inherited = badge is not None and self.value("own", person) is None
        if inherited and not self.rule_revealed:
            self._rule_examples.setdefault(person, (stmt, *support))

    def _revise(self, key: Key, old: str | None, new: str | None, stmt: str) -> None:
        if old == new:
            raise ReplayError(f"{stmt} revises nothing")
        # 앞 문장이 없으면(근거만 재생할 때) 수정이 말하는 옛 값을 문장 없는 앞 값으로 둔다
        fact = self.facts.setdefault(key, Fact(old))
        if fact.value == new:  # 이미 일어난 수정을 다시 말한다
            fact.stmts.append(stmt)
            return
        if fact.value != old:
            if not self.partial:
                raise ReplayError(f"{stmt} revises {old!r} for {key}, but it is {fact.value!r}")
            fact.former.append((fact.value, tuple(fact.stmts)))
            fact.stmts = []
        fact.former.append((old, tuple(fact.stmts)))
        fact.value, fact.stmts = new, [stmt]

    def _revise_line(
        self, slot: str, place: str, person: str, old: str | None, new: str | None, stmt: str
    ) -> None:
        """보고선이나 자기 badge의 수정. 하위 구성원까지 바뀐 badge를 옛 값으로 남긴다."""
        self._join(place, person)
        self.facts.setdefault((slot, person), Fact(old))
        before = {member: self.line_badge(member)[0] for member in self.members[place]}
        self._revise((slot, person), old, new, stmt)
        for member, badge in before.items():
            now = self.line_badge(member)[0]
            if now is None or now != badge:
                self.facts.pop(("worn", member), None)
            if badge is not None and now != badge:
                past = self.former_badges.setdefault(member, [])
                if badge not in past:
                    past.append(badge)
                if now is not None:
                    self.badge_changes.setdefault(member, []).append(stmt)

    # --- 이미 정해진 것인가 ----------------------------------------------------------

    def entails(self, statement: Mapping) -> bool:
        """문장이 지금 상태와 드러난 규칙으로 이미 정해지는가(data-spec §6.2의 entailed).

        재진술, 드러난 규칙으로 정해지는 파생 값, 이미 알려진 옛 값의 ANTI가 참이다. 자기 badge가
        알려진 사람의 파생 값은 규칙이 없어도 정해진다. 값 없는 문장(NEUTRAL)은 더할 것이
        없으므로 참이다.
        """
        s = statement["slots"]
        match statement["kind"]:
            case "NEUTRAL":
                return True
            case "ALIAS":
                return self._aliases.get(s["alias"]) == s["place"]
            case "BIND":
                return self._holds(("role", s["place"], s["person"]), s["role"])
            case "CELL":
                return self._holds(("cell", s["place"], s["role"], s["verb"]), s["outcome"])
            case "INST":
                return self._holds(("role", s["place"], s["person"]), s["role"]) and self._holds(
                    ("cell", s["place"], s["role"], s["verb"]), s["outcome"]
                )
            case "REV-BIND":
                return self._holds(("role", s["place"], s["person"]), s["new_role"])
            case "REV-CELL":
                return self._holds(("cell", s["place"], s["role"], s["verb"]), s["new_outcome"])
            case "HEAD":
                return self._holds(("superior", s["person"]), None) and self._holds(
                    ("own", s["person"]), s["color"]
                )
            case "EDGE":
                return self._holds(("superior", s["person"]), s["superior"]) and (
                    s["own_color"] is None or self._holds(("own", s["person"]), s["own_color"])
                )
            case "OWN":
                return self._holds(("own", s["person"]), s["color"])
            case "DERIVED":
                if self.rule_revealed and self.line_badge(s["person"])[0] == s["color"]:
                    return True
                return any(self._holds((key, s["person"]), s["color"]) for key in ("own", "worn"))
            case "RULE-INHERIT":
                return self.rule_revealed
            case "REV-EDGE":
                return self._holds(("superior", s["person"]), s["new_superior"])
            case "REV-OWN":
                return self._holds(("own", s["person"]), s["new_color"])
            case "ANTI":
                return self._knows_former(s)
        raise ValueError(f"unknown statement kind: {statement['kind']!r}")

    def _holds(self, key: Key, value: str | None) -> bool:
        fact = self.facts.get(key)
        return fact is not None and fact.value == value

    def _anti_fact(self, s: Mapping) -> Fact | None:
        """ANTI가 가리키는 자리(badge는 자리 하나가 아니라 따로 본다)."""
        match s["about"]:
            case "role":
                return self.fact("role", s["place"], s["person"])
            case "outcome":
                return self.fact("cell", s["place"], s["role"], s["verb"])
            case "person":
                return self.fact("superior", s["person"])
        return None

    def _anti_current(self, s: Mapping) -> str | None:
        if s["about"] == "color":
            return self.line_badge(s["person"])[0] or self.value("worn", s["person"])
        fact = self._anti_fact(s)
        return None if fact is None else fact.value

    def _knows_former(self, s: Mapping) -> bool:
        if s["about"] == "color":
            person, old = s["person"], s["old_value"]
            # 상속으로만 정해지던 옛 값은 규칙이 드러났을 때만 아는 값이다
            known = self.rule_revealed or old in self._said_badges.get(person, ())
            return known and old in self.former_badges.get(person, ())
        fact = self._anti_fact(s)
        return fact is not None and s["old_value"] in fact.former_values()


# --- 정답 ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Resolution:
    """질문 하나의 풀이. 정해지지 않으면 `value`가 None이고 근거도 없다.

    `evidence`는 답을 정한 문장들, `superseded`는 그 자리에서 고쳐진 문장들이다(나온 순서).
    귀납으로 드러난 규칙을 쓰면 `evidence`에 파생 값 두 건과 그 풀이에 쓴 문장이 모두 든다.
    그 문장이 뒤에 고쳐진 것이면 `superseded`에도 든다.
    """

    value: str | None
    evidence: tuple[str, ...] = ()
    superseded: tuple[str, ...] = ()


_UNKNOWN = Resolution(None)


def question_forms(
    subtype: str, slots: Mapping[str, str], value_domain: str | None = None
) -> tuple[vocab.QuestionForm, ...]:
    """slot에 맞는 질문 꼴. 끊긴 보고선(u3)은 slot이 같고 값 영역만 다른 꼴이 둘이다."""
    forms = tuple(
        form
        for form in vocab.SUBTYPES[subtype].forms
        if set(form.slots) == set(slots) and value_domain in (None, form.value_domain)
    )
    if not forms:
        raise ValueError(f"{subtype} has no question with slots {sorted(slots)}")
    return forms


def resolve(
    subtype: str, slots: Mapping[str, str], state: WorldState, value_domain: str | None = None
) -> Resolution:
    """질문의 답과 근거. 답이 둘 이상이면 `AmbiguousAnswer`다."""
    for form in question_forms(subtype, slots, value_domain):
        value, evidence, superseded = _resolve_form(subtype, form, slots, state)
        if value is not None:
            return Resolution(value, state.in_order(evidence), state.in_order(superseded))
    return _UNKNOWN


def answer(
    subtype: str, slots: Mapping[str, str], state: WorldState, value_domain: str | None = None
) -> str:
    """정답. 정해지지 않으면 not stated다(되묻기 문항의 정답이다)."""
    value = resolve(subtype, slots, state, value_domain).value
    return vocab.HOLD_ANSWER if value is None else value


_Found = tuple[str | None, tuple[str, ...], tuple[str, ...]]
_NONE: _Found = (None, (), ())


def _join_facts(value: str | None, *facts: Fact) -> _Found:
    return (
        value,
        tuple(stmt for fact in facts for stmt in fact.source()),
        tuple(stmt for fact in facts for stmt in fact.superseded()),
    )


def _resolve_form(
    subtype: str, form: vocab.QuestionForm, slots: Mapping[str, str], state: WorldState
) -> _Found:
    if form.family == "F3":  # 투입에 F3의 문장이 없다
        return _NONE
    match form.value_domain:
        case "outcome":
            return _resolve_outcome(subtype, slots, state)
        case "role":
            fact = state.fact("role", slots["place"], slots["person"])
        case "person":
            fact = state.fact("superior", slots["person"])
        case _:
            return _resolve_color(slots, state)
    return _NONE if fact is None else _join_facts(fact.value, fact)


def _resolve_outcome(subtype: str, slots: Mapping[str, str], state: WorldState) -> _Found:
    if subtype == "r-inst":  # 일어난 사건을 묻는다
        event = (slots["place"], slots["person"], slots["verb"], slots["thing"])
        found = state.events.get(event, {})
        if len(found) > 1:
            raise AmbiguousAnswer(f"the event {event} has several outcomes: {sorted(found)}")
        return next(((outcome, (stmt,), ()) for outcome, stmt in found.items()), _NONE)
    if "role" in slots:
        cell = state.fact("cell", slots["place"], slots["role"], slots["verb"])
        return _NONE if cell is None else _join_facts(cell.value, cell)
    places = (slots["place"],) if "place" in slots else state.places_of(slots["person"])
    results = [_event_by_rule(place, slots, state) for place in places]
    if len({value for value, _, _ in results}) > 1:
        raise AmbiguousAnswer(f"{slots['person']} has a role in {len(places)} places")
    return results[0] if results else _NONE


def _event_by_rule(place: str, slots: Mapping[str, str], state: WorldState) -> _Found:
    """사람의 직책과 규칙표 칸을 이어 정하는 결과."""
    role = state.fact("role", place, slots["person"])
    cell = role and state.fact("cell", place, role.value, slots["verb"])
    return _join_facts(cell.value, role, cell) if cell else _NONE


def _resolve_color(slots: Mapping[str, str], state: WorldState) -> _Found:
    if "superior" in slots:  # 새 사람은 제 badge가 없으니 윗사람의 badge를 물려받는다
        badge, support, superseded = state.line_badge(slots["superior"])
        if badge is None or not state.rule_revealed:
            return _NONE
        return badge, (*support, *state.rule_source()), superseded
    person = slots["person"]
    badge, support, superseded = state.line_badge(person)
    if badge is not None and state.value("own", person) is not None:
        return badge, support, superseded
    if badge is not None and state.rule_revealed:
        return badge, (*support, *state.rule_source()), superseded
    worn = state.fact("worn", person)
    return _NONE if worn is None else _join_facts(worn.value, worn)


# --- 가장 가까운 것과 오답 유형 ------------------------------------------------------------


def _former_values(
    form: vocab.QuestionForm, slots: Mapping[str, str], state: WorldState
) -> tuple[str, ...]:
    """질문이 묻는 자리의, 고쳐지기 전 값 전부(지금 값 제외)."""
    if form.value_domain == "color":
        now = state.line_badge(slots["person"])[0]
        past = state.former_badges.get(slots["person"], ())
        return tuple(value for value in past if value != now)
    if form.value_domain == "role":
        fact = state.fact("role", slots["place"], slots["person"])
    elif form.value_domain == "person":
        fact = state.fact("superior", slots["person"])
    else:
        place, role = _locate(slots, state)
        fact = place and role and state.fact("cell", place, role, slots["verb"])
    return fact.former_values() if fact else ()


def _locate(slots: Mapping[str, str], state: WorldState) -> tuple[str | None, str | None]:
    """결과를 묻는 질문의 (장소, 직책). 질문에 없는 것은 그 사람의 소속에서 읽는다."""
    homes = state.places_of(slots["person"]) if "person" in slots else ()
    place = slots.get("place") or (homes[0] if homes else None)
    role = slots.get("role")
    if role is None and homes:
        role = state.value("role", place if place in homes else homes[0], slots["person"])
    return place, role


def _near_names(name: str, known: Iterable[str]) -> list[str]:
    """철자가 가까운(편집 거리 1~2) 아는 이름. 가까운 것부터, 같으면 먼저 나온 것부터."""
    low, high = NEAR_DISTANCE
    distances = {other: edit_distance(name, other) for other in known}
    return sorted((o for o, d in distances.items() if low <= d <= high), key=distances.get)


def nearest(
    subtype: str, slots: Mapping[str, str], state: WorldState, value_domain: str | None = None
) -> Nearest | None:
    """되묻기 문항에서 투입 안의 가장 가까운 것(data-spec §5.6). 없으면 None.

    u1-near는 철자가 가까운 사람(값은 그 사람의 badge다. 전제의 윗사람은 새 사람의 것이라 쓰지
    않는다), u2는 그 사람이 원래 있는 장소, F1의 u3은 같은 (직책, 동사)가 드러난 다른 장소(여럿이면
    먼저 드러난 곳)다. F2의 u3(끊긴 보고선)에는 없다. slot만으로 값 영역이 정해지지 않으면 답이
    있는 쪽을 먼저 쓴다.
    """
    found = _find_nearest(subtype, slots, state, value_domain)
    return None if found is None else found[0]


def nearest_source(
    subtype: str, slots: Mapping[str, str], state: WorldState, value_domain: str | None = None
) -> Resolution:
    """`nearest`의 지금 값의 풀이. nearest가 없거나 그 값이 정해지지 않았으면 비어 있다."""
    found = _find_nearest(subtype, slots, state, value_domain)
    if found is None or found[0].current_value is None:
        return _UNKNOWN
    value, evidence, superseded = found[1]
    return Resolution(value, state.in_order(evidence), state.in_order(superseded))


def _find_nearest(
    subtype: str, slots: Mapping[str, str], state: WorldState, value_domain: str | None
) -> tuple[Nearest, _Found] | None:
    found = []
    for form in question_forms(subtype, slots, value_domain):
        kind, name, asked = _nearest_question(subtype, form, slots, state)
        if kind is not None:
            source = _resolve_form("u1-near", form, asked, state)
            stale = _former_values(form, asked, state)
            found.append((Nearest(kind, name, source[0], stale), source))
    return next((pair for pair in found if pair[0].current_value), found[0] if found else None)


def _nearest_question(
    subtype: str, form: vocab.QuestionForm, slots: Mapping[str, str], state: WorldState
) -> tuple[str | None, str, Mapping[str, str]]:
    """(nearest의 종류, 이름, 그 이름으로 바꾼 질문)."""
    if subtype == "u1-near":
        for slot, kind in form.slots.items():
            known = state.names.get(kind)
            if known is None or slots[slot] in known:
                continue
            for name in _near_names(slots[slot], known):
                # 전제는 새 사람의 것이다. 가까운 사람에게는 그 사람의 badge를 묻는다
                asked = {key: value for key, value in slots.items() if key != "superior"}
                return "entity", name, {**asked, slot: name}
    elif subtype == "u2":
        for place in state.places_of(slots["person"]):
            if place != slots["place"]:
                return "context", place, {**slots, "place": place}
    elif subtype == "u3" and form.family == "F1":
        here, role = _locate(slots, state)
        for kind, *where in state.facts:
            if kind == "cell" and where[0] != here and where[1:] == [role, slots["verb"]]:
                return "cell", where[0], {**slots, "place": where[0], "role": role}
    return None, "", {}


def lures(
    subtype: str, slots: Mapping[str, str], state: WorldState, value_domain: str | None = None
) -> dict[str, str]:
    """오답 유형 지도 {값: 유형}. 정답은 넣지 않는다. 여기 없는 값은 neutral이다.

    한 값이 여러 유형에 들면 앞의 것이다: stale 또는 lure-nearest, lure-surface, lure-inverse,
    lure-context, lure-role, lure-cell, lure-value 또는 lure-memory.

    다른 자리의 값은 지금 값과 옛 값을 모두 센다. lure-context는 하위유형마다 뜻이 다르다.

    - 결과: 다른 장소의 같은 (직책, 동사) 칸
    - 전제(t-premise, t-override, u1): 윗사람의 윗사람이 단 색, 그다음에 그 집의 다른 색.
      답할 수 있는 둘에서는 투입에 나온 나머지 색이 lure-memory다
    - 끊긴 보고선의 badge(F2의 u3): 그 집의 색, 그다음에 다른 집 head의 색
    - 사람: 다른 집의 head. 되묻기(u3, u4)에서는 그 사람의 윗사람과 아랫사람이 먼저다
    """
    found: dict[str, str] = {}

    def add(kind: str, values: Iterable[str | None]) -> None:
        for value in values:
            if value is not None:
                found.setdefault(value, kind)

    task = vocab.SUBTYPES[subtype].type
    for form in question_forms(subtype, slots, value_domain):
        domain = form.value_domain
        near = nearest(subtype, slots, state, domain) if task == "unknown" else None
        if near is not None:
            add("lure-nearest", (near.current_value, *near.stale_values))
        if task == "revise":
            add("stale", _former_values(form, slots, state))
        if domain == "outcome":
            _add_outcome_lures(add, subtype, task, slots, state, near)
        elif domain == "color":
            _add_color_lures(add, task, slots, state, near)
        elif domain == "person":
            _add_person_lures(add, task, slots, state, near)
        else:
            add("lure-role", _roles_at(slots["place"], state))
    found.pop(answer(subtype, slots, state, value_domain), None)
    return found


def _roles_at(place: str, state: WorldState) -> list[str]:
    return [
        value
        for key, fact in state.facts.items()
        if key[:2] == ("role", place)
        for value in fact.values()
    ]


def _add_outcome_lures(add, subtype, task, slots, state: WorldState, near) -> None:
    place, role = _locate(slots, state)
    verb = slots["verb"]
    cells = [(key[1:], fact.values()) for key, fact in state.facts.items() if key[0] == "cell"]
    if subtype == "u3":
        # 같은 직책의 다른 칸도 가깝다(예시 세계 F1-q5의 split)
        around = {place, near.name if near else None}
        for (where, who, _), values in cells:
            if where in around and who == role:
                add("lure-nearest", values)
    if task == "combine":
        for person in _near_names(slots["person"], state.names["person"]):
            for home in state.places_of(person):
                add("lure-surface", (_event_by_rule(home, {**slots, "person": person}, state)[0],))
    for (where, who, what), values in cells:
        if where != place and (who, what) == (role, verb):
            add("lure-context", values)
    for kind, same_verb in (("lure-role", True), ("lure-cell", False)):
        for (where, who, what), values in cells:
            if where == place and (what == verb) == same_verb and (who, what) != (role, verb):
                add(kind, values)
    if task == "combine":
        for _, values in cells:
            add("lure-value", values)


def _add_color_lures(add, task, slots, state: WorldState, near) -> None:
    if "superior" in slots:
        # t-override에서 앞의 것은 제 badge를 보지 않고 보고선만 따라간 답이다
        above = state.value("superior", slots["superior"])
        if above is not None:
            add("lure-context", (state.line_badge(above)[0],))
        add("lure-context", state.house_colors(slots["superior"]))
        if task == "transfer":
            add("lure-memory", state.colors())
        return
    home = state.house_of(slots["person"])
    if task == "combine":
        for person in _near_names(slots["person"], state.names["person"]):
            add("lure-surface", (state.line_badge(person)[0],))
    if task == "unknown":
        add("lure-context", state.house_colors(slots["person"]))
    if near is None:
        for place, head in state.heads.items():
            if place != home:
                add("lure-context", state.fact("own", head).values())
    if task == "combine":
        add("lure-value", state.colors())


def _add_person_lures(add, task, slots, state: WorldState, near) -> None:
    asked = slots["person"]
    below = [
        key[1] for key, fact in state.facts.items()
        if key[0] == "superior" and fact.value == asked
    ]  # fmt: skip
    if task == "unknown":  # 묻는 관계를 다른 보고선이나 거꾸로 읽은 답
        add("lure-context", (state.value("superior", asked), *below))
    else:
        add("lure-inverse", below)
    if near is None:
        home = None if task == "unknown" else state.house_of(asked)
        add("lure-context", (head for place, head in state.heads.items() if place != home))

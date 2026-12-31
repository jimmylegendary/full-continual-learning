"""「있어야 하는 문장」을 질의와 문장에서 따로 정한다(data-spec §5.6, §5.8).

생성기가 적은 `needs`와 견주려고 다시 짠 것이다. 재생 상태(`replay.WorldState`)의 근거 계산도 쓰지
않는다. 자리(직책, 규칙표의 칸, 보고선, 자기 badge)마다 값이 바뀐 이력만 모으고, 거기서 읽는다.

- 답 가능한 문항: 답을 정하는 자리마다, 고쳐진 적이 없으면 그 값을 처음 말한 문장, 고쳐졌으면 그
  값을 바꾼 수정 문장 전부. 상속 규칙을 써야 하면 규칙의 근거를 더한다.
- 전제 문항(t-premise, t-override): 새 사람은 윗사람의 badge를 물려받는다. 윗사람의 badge를 정하는
  자리마다의 문장과 상속 규칙의 근거다.
- 되묻기 문항: 질문이 부르는 아는 사람, 장소, 사물이 처음 나오는 문장과, 가장 가까운 것이 있으면
  그것의 지금 값을 정하는 문장들. u2는 그 사람이 그 장소에 들른 문장을 더한다. 문장들이 묻는 것을
  말하지 않는지도 본다: 전제는 윗사람의 badge, u2는 그 장소의 직책, u3은 규칙표의 칸이나 보고선이다.
  하나라도 말하면 답이 정해지는 질문이므로 되묻기의 바탕이 없다.
- 상속 규칙의 근거: 규칙을 진술하는 렌더링이면 그 문장. 아니면 자기 badge가 없는 서로 다른 구성원의
  파생 값 두 건과, 그때 그 사람의 badge를 정하는 문장들.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from fcl.bench.audit.load import AuditWorld, Stream
from fcl.bench.data.basis import ItemBasis
from fcl.bench.data.names import NEAR_DISTANCE, edit_distance
from fcl.bench.data.replay import question_forms
from fcl.contracts import vocab
from fcl.contracts.files import ItemRecord

Key = tuple[str, ...]


class NoGround(ValueError):
    """문장들에서 답이나 가장 가까운 것을 정할 수 없다."""


@dataclass
class Place:
    """값이 놓이는 자리 하나의 이력."""

    value: str | None
    said: str  # 처음 말한 문장
    changes: list[str] = field(default_factory=list)  # 값을 바꾼 수정 문장(차례대로)

    @property
    def needs(self) -> tuple[str, ...]:
        return tuple(self.changes) or (self.said,)

    @property
    def source(self) -> str:
        """지금 값을 정한 문장."""
        return self.changes[-1] if self.changes else self.said


# 문장 종류 → 그것이 바꾸는 자리와 새 값
_REVISED = {
    "REV-BIND": lambda s: (("role", s["place"], s["person"]), s["new_role"]),
    "REV-CELL": lambda s: (("cell", s["place"], s["role"], s["verb"]), s["new_outcome"]),
    "REV-EDGE": lambda s: (("superior", s["person"]), s["new_superior"]),
    "REV-OWN": lambda s: (("own", s["person"]), s["new_color"]),
}


def _told(kind: str, s: Mapping) -> list[tuple[Key, str | None]]:
    """수정이 아닌 문장이 말하는 (자리, 값)."""
    told = []
    if kind in ("BIND", "INST"):
        told.append((("role", s["place"], s["person"]), s["role"]))
    if kind in ("CELL", "INST"):
        told.append((("cell", s["place"], s["role"], s["verb"]), s["outcome"]))
    if kind == "INST":
        told.append((("event", s["place"], s["person"], s["verb"], s["thing"]), s["outcome"]))
    if kind in ("HEAD", "OWN"):
        told.append((("own", s["person"]), s["color"]))
    if kind == "HEAD":
        told.append((("superior", s["person"]), None))
    if kind == "EDGE":
        told.append((("superior", s["person"]), s["superior"]))
        if s["own_color"] is not None:
            told.append((("own", s["person"]), s["own_color"]))
    return told


class History:
    """문장 열에서 모은 자리마다의 이력, 이름이 처음 나온 문장, 상속 규칙의 근거."""

    def __init__(self, statements: Iterable[Mapping]):
        self.places: dict[Key, Place] = {}
        self.named: dict[str, str] = {}  # 이름 → 처음 나온 문장
        self.kinds: dict[str, list[str]] = {"person": [], "place": [], "thing": []}
        self.stated_rule: str | None = None
        self.shown: dict[str, tuple[str, ...]] = {}  # 구성원 → 파생 값과 그때의 풀이
        self.worn: dict[str, str] = {}  # 사람 → 그 사람의 badge를 직접 말한 파생 값의 문장
        self.met: dict[tuple[str, str], str] = {}  # (장소, 사람) → 그 장소에서 처음 부른 문장
        for statement in statements:
            self._add(statement)

    def _add(self, statement: Mapping) -> None:
        stmt, kind, s = statement["stmt"], statement["kind"], statement["slots"]
        for slot, spec in vocab.STATEMENT_KINDS[kind].slots.items():
            if spec.type in self.kinds and s[slot] is not None and s[slot] not in self.named:
                self.named[s[slot]] = stmt
                self.kinds[spec.type].append(s[slot])
        if s.get("place") is not None and s.get("person") is not None:
            self.met.setdefault((s["place"], s["person"]), stmt)
        if kind == "DERIVED":
            self.worn.setdefault(s["person"], stmt)
        for key, value in _told(kind, s):
            self.places.setdefault(key, Place(value, stmt))
        if kind in _REVISED:
            key, value = _REVISED[kind](s)
            place = self.places.setdefault(key, Place(None, stmt))
            if place.value != value or place.said == stmt:
                place.value = value
                place.changes.append(stmt)
        elif kind == "RULE-INHERIT":
            self.stated_rule = self.stated_rule or stmt
        elif kind == "DERIVED" and len(self.shown) < 2 and s["person"] not in self.shown:
            line = self.line(s["person"])
            inherits = self.value("own", s["person"]) is None
            if inherits and line and line[-1].value == s["color"]:
                self.shown[s["person"]] = (stmt, *(place.source for place in line))

    def value(self, *key: str) -> str | None:
        place = self.places.get(key)
        return None if place is None else place.value

    def line(self, person: str) -> list[Place]:
        """badge를 정하는 자리들: 자기 badge가 나올 때까지 보고선을 따라간다. 끊기면 빈 목록."""
        found, seen = [], set()
        while person not in seen:
            seen.add(person)
            own, above = self.places.get(("own", person)), self.places.get(("superior", person))
            if own is not None:
                found.append(own)
                if own.value is not None:
                    return found
            if above is None or above.value is None:
                return []
            found.append(above)
            person = above.value
        return []

    def rule(self) -> tuple[str, ...]:
        """상속 규칙의 근거."""
        if self.stated_rule is not None:
            return (self.stated_rule,)
        if len(self.shown) < 2:
            raise NoGround("nothing reveals the inheritance rule")
        return tuple(stmt for support in self.shown.values() for stmt in support)

    def home(self, person: str) -> str:
        """그 사람이 직책을 가진 장소."""
        homes = [key[1] for key in self.places if key[0] == "role" and key[2] == person]
        if len(homes) != 1:
            raise NoGround(f"{person} has a role in {len(homes)} places")
        return homes[0]


@dataclass(frozen=True)
class Ground:
    """질문 하나의 답(정해지지 않으면 None), 있어야 하는 문장, 답을 정한 문장(근거)."""

    value: str | None
    needs: frozenset[str] = frozenset()
    evidence: frozenset[str] = frozenset()


def _known(history: History, *keys: Key) -> list[Place]:
    if lost := [key for key in keys if key not in history.places]:
        raise NoGround(f"nothing says {lost[0]}")
    return [history.places[key] for key in keys]


def _ground(value: str | None, places: Iterable[Place], more: Iterable[str] = ()) -> Ground:
    places, more = list(places), set(more)
    return Ground(
        value,
        frozenset(more.union(*(place.needs for place in places))),
        frozenset(more.union(place.source for place in places)),
    )


def answer_ground(
    form: vocab.QuestionForm, subtype: str, slots: Mapping[str, str], history: History
) -> Ground:
    """답 가능한 질문의 근거. 답이 정해지지 않으면 `NoGround`다."""
    if form.value_domain == "color":
        asked = slots.get("superior", slots["person"])
        line = history.line(asked)
        if not line:
            raise NoGround(f"nothing says the badge of {asked}")
        inherited = "superior" in slots or history.value("own", asked) is None
        return _ground(line[-1].value, line, history.rule() if inherited else ())
    if form.value_domain == "person":
        places = _known(history, ("superior", slots["person"]))
    elif form.value_domain == "role":
        places = _known(history, ("role", slots["place"], slots["person"]))
    elif subtype == "r-inst":
        event = ("event", slots["place"], slots["person"], slots["verb"], slots["thing"])
        places = _known(history, event)
    else:
        place, role, places = slots.get("place"), slots.get("role"), []
        if role is None:
            place = place or history.home(slots["person"])
            places = _known(history, ("role", place, slots["person"]))
            role = places[0].value
        places += _known(history, ("cell", place, role, slots["verb"]))
    if places[-1].value is None:
        raise NoGround("the answer is empty")
    return _ground(places[-1].value, places)


def _hole(slots: Mapping[str, str], history: History) -> tuple[str, str | None]:
    """결과를 묻는 되묻기의 (장소, 직책). 질문에 없는 것은 그 사람의 소속에서 읽는다."""
    place = slots.get("place") or history.home(slots["person"])
    return place, slots.get("role") or history.value("role", place, slots["person"])


def check_unsaid(basis: ItemBasis, history: History) -> None:
    """되묻기 문항이 묻는 것을 문장들이 말하지 않는지 본다. 말하면 `NoGround`다."""
    slots, (form, *_) = basis.slots, question_forms(**basis.query)
    if basis.subtype == "u2" or form.family == "F1":
        place, role = _hole(slots, history)
        if basis.subtype == "u2" and role is not None:
            raise NoGround(f"{slots['person']} has a role in {place}")
        if basis.subtype != "u2" and role is None:
            raise NoGround(f"nothing says the role of {slots['person']} in {place}")
        if role is not None and ("cell", place, role, slots["verb"]) in history.places:
            raise NoGround(f"the outcome of {role} and {slots['verb']} in {place} is told")
    elif form.family == "F2" and form.value_domain == "color":
        asked = slots.get("superior", slots["person"])
        if history.line(asked) or asked in history.worn:
            raise NoGround(f"the badge of {asked} is told")
    elif form.family == "F2" and ("superior", slots["person"]) in history.places:
        raise NoGround(f"the superior of {slots['person']} is told")


def nearest_names(name: str, known: Iterable[str]) -> tuple[int | None, list[str]]:
    """아는 이름까지의 가장 짧은 편집 거리와 그 거리의 이름들."""
    distances = {other: edit_distance(name, other) for other in known}
    if not distances:
        return None, []
    low = min(distances.values())
    return low, [other for other, distance in distances.items() if distance == low]


@dataclass(frozen=True)
class Near:
    """되묻기 문항의 가장 가까운 것: 종류, 이름, 지금 값과 그것을 정하는 문장."""

    kind: str
    name: str
    ground: Ground


def nearest_ground(basis: ItemBasis, history: History) -> Near | None:
    """되묻기 문항의 가장 가까운 것을 문장에서 찾는다. u1-far, u4, F2의 u3에는 없다(None)."""
    slots, (form, *_) = basis.slots, question_forms(**basis.query)
    if basis.subtype == "u1-near":
        new = [
            slot for slot, kind in form.slots.items()
            if kind in history.kinds and slots[slot] not in history.named
        ]  # fmt: skip
        if len(new) != 1:
            raise NoGround(f"the question has {len(new)} unknown names, not one")
        slot = new[0]
        distance, names = nearest_names(slots[slot], history.kinds[form.slots[slot]])
        if distance is None or not NEAR_DISTANCE[0] <= distance <= NEAR_DISTANCE[1]:
            raise NoGround(f"no known name is near {slots[slot]}")
        if len(names) > 1:
            raise NoGround(f"{len(names)} known names are equally near {slots[slot]}")
        # 전제의 윗사람은 새 사람의 것이다. 가까운 사람은 그 사람의 badge가 값이다
        asked = {key: value for key, value in slots.items() if key != "superior"} | {slot: names[0]}
        return Near("entity", names[0], answer_ground(form, basis.subtype, asked, history))
    if basis.subtype == "u2":
        home = history.home(slots["person"])
        if home == slots["place"]:
            raise NoGround(f"{slots['person']} is of the place that is asked")
        asked = {**slots, "place": home}
        return Near("context", home, answer_ground(form, basis.subtype, asked, history))
    if basis.subtype == "u3" and form.family == "F1":
        here, role = _hole(slots, history)
        for key, place in history.places.items():
            if key[0] == "cell" and key[1] != here and key[2:] == (role, slots["verb"]):
                return Near("cell", key[1], _ground(place.value, [place]))
        raise NoGround(f"no other place tells the outcome of {role} and {slots['verb']}")
    return None


@dataclass(frozen=True)
class Grounds:
    """한 렌더링에서 문항 하나의 바탕."""

    value: str
    needs: tuple[str, ...]
    evidence: tuple[str, ...]
    near: Near | None = None


class Finder:
    """세계 하나의 문항마다 바탕을 정한다."""

    def __init__(self, world: AuditWorld):
        self.world = world
        self.histories = {
            key: History(stream.statements.values()) for key, stream in world.streams.items()
        }

    def find(self, rendering: str, item: ItemRecord, basis: ItemBasis) -> Grounds:
        """바탕. 정할 수 없으면 `NoGround`다."""
        stream: Stream = self.world.streams[rendering]
        history = self.histories[rendering]
        if vocab.SUBTYPES[basis.subtype].answerable:
            (form,) = question_forms(**basis.query)
            ground = answer_ground(form, basis.subtype, basis.slots, history)
            return Grounds(
                ground.value, stream.ordered(ground.needs), stream.ordered(ground.evidence)
            )
        kinds = question_forms(**basis.query)[0].slots
        anchors = {
            history.named[name] for slot, name in basis.slots.items()
            if kinds[slot] in history.kinds and name in history.named
        }  # fmt: skip
        check_unsaid(basis, history)
        near = nearest_ground(basis, history)
        needs = anchors | (near.ground.needs if near else set())
        if basis.subtype == "u2":
            place, person = basis.slots["place"], basis.slots["person"]
            if (place, person) not in history.met:
                raise NoGround(f"{place} never names {person}")
            needs |= {history.met[place, person]}
        return Grounds(vocab.HOLD_ANSWER, stream.ordered(needs), (), near)

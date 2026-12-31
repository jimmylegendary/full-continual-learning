"""세계 하나를 만든다: 조각과 문서의 글, 불투명한 id, 문항과 선택지, 표지, 근거 글.

`build_world`가 계획(`planner`), 시간선(`timeline`), 칸(`cuts`)을 차례로 부르고 파일에 쓸 것을
모두 담은 `World`를 돌려준다. 파일은 `writer.py`가 쓴다. 할당이나 시간선의 조건을 채우지 못하면
난수를 바꿔 세계를 통째로 다시 만들고(최대 `ATTEMPTS`번), 그래도 안 되면 이유를 모은
`PlanError`다. 규칙을 풀지 않는다. 버린 시도와 버린 문항의 이유는 감사 기록에 남는다.

**문서.** 한 방문의 사건을 문서 1~3건으로 나누고, 방문의 마지막 날짜를 문서의 날짜로 쓴다. 문서는
날짜 순서다. 규칙표 칸의 진술은 그 장소의 첫 문서에, 상속 규칙은 집마다 첫 문서에 있다. 이어서
돌아온 두 방문의 family가 같으면 소식 문서 하나로 묶는다(전체의 30%까지).

**문항.** 자리(`planner.ItemSlot`)마다 그 band에서 물을 수 있는 질문을 모두 다시 풀어(`cuts.Reader`)
확인한 것 가운데 하나를 고른다. 바라는 난이도에 맞고, 근거를 다른 문항과 나누지 않고, 근거의
자리와 context가 덜 쓰인 것이 먼저다.

**선택지.** 값 넷과 not stated다. 중립 선택지는 오답 유형 지도(`replay.lures`)에 없는 값이고, 관측
투입 전체에서 나온 횟수가 정답의 ±1인 것을 쓴다. 그런 값이 없으면 `neutral_absent`를 단다. 되묻기
문항에는 견줄 정답이 없어 가장 가까운 것의 값과 견주고 표지를 달지 않는다. 질문의 개체와 함께 나온
값을 몇 개 넣을지는 답할 수 있는 문항을 본뜬다(`_BESIDE`). 글자 수와 token 수의
차(검사 6)를 맞추지 못한 질문은 버린다. 답 가능한 문항에서는 정답만 질문의 개체와 같은 조각에 나오거나
정답이 가장 자주 나온 값이 되지 않게 고른다(`surface.py`. 문항을 고를 때도 본다).

**id.** 조각, 세션, 문항, 세계의 id는 HMAC(세계 seed, 쓰임새와 순번)의 앞 12 hex다. 문항은 id의
순서로 놓아 계획한 순서가 드러나지 않는다.
"""

from __future__ import annotations

import hashlib
import hmac
import itertools
import random
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, field

from fcl.bench.data import family_f2, family_f3
from fcl.bench.data.banks import FORMS, form_key
from fcl.bench.data.basis import ItemBasis
from fcl.bench.data.cuts import Axis, Checked, Cut, Query, Reader, Refused, cut_tiers
from fcl.bench.data.hooks import PieceDraft, WorldHook
from fcl.bench.data.identify import evidence_pieces
from fcl.bench.data.labels import label_pieces
from fcl.bench.data.latent import seeded_random
from fcl.bench.data.names import KINDS, NameSupplyError, check_options
from fcl.bench.data.planner import ItemSlot, PlanError, Planner, WorldParams, check_plan, plan_items
from fcl.bench.data.render import get_renderer, render_question, render_statement
from fcl.bench.data.replay import lures, resolve
from fcl.bench.data.splits import SplitMaterials
from fcl.bench.data.surface import Balance, CellSurface, Surface
from fcl.bench.data.timeline import Placed, Timeline, boundaries, draw_sessions, lay_out
from fcl.contracts import vocab
from fcl.contracts.files import ItemRecord, Piece

# 첫 집에 보고선의 수정(v-rewire)이 걸린 시도는 badge 색 셋의 조건(`planner`)에 거의 늘 걸려 버려진다.
# 둘에 하나꼴이므로 넉넉히 둔다. 버린 이유는 감사 기록의 dropped에 남는다
ATTEMPTS = 40
ANTI_MIN = 0.25  # revise 문항 가운데 비권위 재언급이 있는 것의 하한(docs/18 §3.4)
_NO_NAME = "?" * 20  # 새 이름을 넣을 자리표시. 어느 이름과도 편집 거리가 멀다
_OPTION_POOL = 9  # 선택지로 견줘 볼 오답 후보와 중립 후보의 상한
# 회수 문항이 계획한 하위유형을 떠나는 값. 들른 사람을 먼저 묻는 값(8)이 r-inst의 자리를 r-bind로
# 바꾸지 못하게 그보다 크다: 사례에 나온 사람은 다른 장소에 들르지 않는다
_RECALL_SWAP = 20
# 되묻기의 선택지에 질문의 개체와 함께 나온 값을 0, 1, 2, 3, 4개 넣을 무게. dev 예순 세계의 답할 수 있는
# 문항에서 한 번 센 문항 수다(재는 스크립트의 `beside`). key는 값 영역이고, 질문에 장소가 있으면 뒤에
# place를 붙인다
_BESIDE = {
    "outcomeplace": (0, 17, 136, 615, 304), "outcome": (1, 5, 24, 75, 106),
    "roleplace": (0, 0, 165, 195, 37), "color": (113, 360, 492, 369, 136),
    "person": (0, 145, 62, 3, 0),
}  # fmt: skip
# 구멍을 rule이나 happened-role의 꼴로 물을 때, 구멍의 직책과 동사가 함께 든 obs 조각이 0, 1, 2, 3, 4개
# 이상인 후보의 값. 답할 수 있는 같은 꼴의 분포에서 먼 수일수록 크다
_HOLE_COSTS = {"rule": (8, 6, 2, 0, 0), "happened-role": (6, 0, 0, 2, 6)}


def opaque_id(seed: int, *labels: object) -> str:
    """HMAC(세계 seed, 쓰임새와 순번)의 앞 12 hex."""
    message = ":".join(str(label) for label in labels)
    return hmac.new(str(seed).encode(), message.encode(), hashlib.sha256).hexdigest()[:12]


# --- 만들어진 것 -----------------------------------------------------------------------


@dataclass(frozen=True)
class BuiltPiece:
    draft: PieceDraft
    text: str
    variants: tuple[int, ...]
    renderer: str
    notices: frozenset[str]
    piece: Piece  # learner의 조각
    label: Mapping  # oracle의 표지


@dataclass(frozen=True)
class BuiltItem:
    record: ItemRecord
    basis: ItemBasis
    oracle_ctx: Mapping
    checked: Checked


@dataclass
class World:
    """파일에 쓰기 직전의 세계."""

    seed: int
    split: str
    world_id: str
    layout: str
    params: WorldParams
    record: Mapping  # 계약의 world.json
    pieces: Mapping[str, Sequence[BuiltPiece]]
    cuts: Mapping[str, Mapping[str, Cut]]
    items: Sequence[BuiltItem]
    names: Mapping[str, Sequence[str]]  # 종류마다 만든 이름 전부(질문에만 나오는 것도)
    materials: SplitMaterials
    hook: WorldHook  # 이 세계를 만든 훅. 파일을 쓸 때 `extra_files`를 부른다
    trace: Mapping = field(default_factory=dict)  # 감사 기록이 읽는, 만드는 동안의 기록
    tokenizer: Mapping[str, str] = field(default_factory=dict, kw_only=True)

    def _for_hook(self) -> World:
        return deepcopy(self, {id(self.hook): WorldHook()})


# --- 글 -----------------------------------------------------------------------------


@dataclass(frozen=True)
class _Document:
    """문서 한 건이 될 것. `statements`는 문서의 절 순서로 늘어놓은 것이다."""

    family: str
    day: int
    order: int  # 같은 날의 문서끼리의 순서: 마지막 사건의 관측 순번
    statements: tuple[dict, ...]
    visit: int
    notices: frozenset[str] = frozenset()

    @property
    def contexts(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(s["context"] for s in self.statements if s["context"]))


class _Writer:
    """문장을 글로 바꾼다. 문장마다 고른 틀을 기억해 다시 만들어도 같은 글이다."""

    def __init__(self, seed: int, bank, hook: WorldHook, rng: random.Random):
        self.seed, self.bank, self.hook, self.rng = seed, bank, hook, rng
        self._variants: dict[tuple[str, str], int] = {}

    def render(self, draft: PieceDraft, notices: frozenset[str] = frozenset()):
        """(글, 틀 번호들, 렌더러의 이름)."""
        variants = [
            self._variants.setdefault((draft.rendering, s["stmt"]), self.rng.randrange(1 << 16))
            for s in draft.statements
        ]
        name = draft.rendering
        if type(self.hook) is not WorldHook:
            name = self.hook.renderer(deepcopy(draft)) or name
        extra = {"notices": notices} if name == "doc" else {}
        text = get_renderer(name)(
            draft.statements, family=draft.family, day=draft.day, bank=self.bank,
            variants=variants, **extra,
        ).text  # fmt: skip
        return text, variants, name


def obs_drafts(seed: int, placed: Sequence[Placed]) -> list[PieceDraft]:
    seen: set[str] = set()
    drafts = []
    for ordinal, piece in enumerate(placed):
        drafts.append(
            PieceDraft(
                seed, "obs", ordinal, (piece.context,), piece.family, piece.day,
                piece.statements, piece.context not in seen, piece.visit > 1,
            )
        )  # fmt: skip
        seen.add(piece.context)
    return drafts


def documents(
    placed: Sequence[Placed], rules: Mapping[str, Sequence[dict]], params: WorldParams
) -> list[_Document]:
    """방문마다의 문서. `rules`는 {context: 규칙표 칸의 진술}이다(집은 상속 규칙 하나)."""
    visits: dict[tuple[str, int], list[tuple[int, Placed]]] = {}
    for index, piece in enumerate(placed):
        visits.setdefault((piece.context, piece.visit), []).append((index, piece))
    found: list[_Document] = []
    for (context, number), pieces in visits.items():
        events = [
            s for _, piece in pieces for s in piece.statements
            if s["kind"] != "INST" or not s["slots"]["restate"] or number > 1
        ]  # fmt: skip
        family, day, last = pieces[-1][1].family, pieces[-1][1].day, pieces[-1][0]
        count = -(-len(events) // params.doc_events)
        for part in range(count):
            some = events[len(events) * part // count : len(events) * (part + 1) // count]
            stated = rules[context] if number == 1 and part == 0 else ()
            found.append(_Document(family, day, last, _in_sections((*stated, *some)), number))
    found.sort(key=lambda document: (document.day, document.order))
    return _mix(found, params.doc_mixed_max)


# 문서의 절 순서(render의 `_SECTIONS`): 명단이나 규칙, 관습, 연대기, 소식
_SECTION = {
    "RULE-INHERIT": 0, "BIND": 1, "HEAD": 1, "EDGE": 1, "OWN": 1, "CELL": 2,
    "INST": 3, "DERIVED": 3, "NEUTRAL": 3,
}  # fmt: skip


def _in_sections(statements: Sequence[dict]) -> tuple[dict, ...]:
    return tuple(sorted(statements, key=lambda s: _SECTION.get(s["kind"], 4)))


def _mix(found: Sequence[_Document], share: float) -> list[_Document]:
    """돌아온 두 방문의 소식을 한 문서로 묶는다. 뒤의 문서 자리와 날짜를 쓴다."""
    merged: list[_Document | None] = list(found)
    room = int(share * len(found))
    waiting: dict[str, int] = {}
    for index, document in enumerate(found):
        if document.visit == 1 or not room:
            continue
        before = waiting.pop(document.family, None)
        if before is None or index - before > 6 or found[before].contexts == document.contexts:
            waiting[document.family] = index
            continue
        statements = (*found[before].statements, *document.statements)
        merged[index] = _Document(
            document.family, document.day, document.order, statements, document.visit,
            frozenset(s["stmt"] for s in statements),
        )  # fmt: skip
        merged[before] = None
        room -= 1
    return [document for document in merged if document is not None]


# --- 질문 후보 -------------------------------------------------------------------------


class Candidates:
    """세계가 물을 수 있는 질문. 하위유형마다 관측 투입의 마지막 상태에서 모두 만든다.

    새 이름이 드는 질문은 자리만 만든다(`new`의 slot이 비어 있는 글이다). 고른 뒤에 이름을 넣고
    다시 확인한다.
    """

    def __init__(self, reader: Reader, split: str, rng):
        self.reader, self.split, self.rng = reader, split, rng
        axis = reader.obs
        self.state = axis.final
        self.home = {
            s["slots"]["place"]: s["context"] for s in axis.statements.values() if s["context"]
        }
        self.cells: dict[str, list[tuple[str, str]]] = {}  # 장소 → 드러난 칸
        self.roles: dict[str, dict[str, str]] = {}  # 장소 → {사람: 지금 직책}
        for key, fact in self.state.facts.items():
            if key[0] == "cell":
                self.cells.setdefault(key[1], []).append(key[2:])
            elif key[0] == "role":
                self.roles.setdefault(key[1], {})[key[2]] = fact.value
        self.things: dict[str, list[tuple[str, str]]] = {}  # 장소 → (사물, 그것에 한 동사)
        for place, _, verb, thing in self.state.events:
            self.things.setdefault(place, []).append((thing, verb))

    def of(self, subtype: str, band: int | None = None) -> list[Query]:
        """그 하위유형의 질문들. `band`는 쓰지 않는다: 질문의 band는 다시 풀어야 정해진다."""
        make = getattr(self, "_" + subtype.replace("-", "_"))
        return list(make())

    def _query(self, subtype: str, domain: str, at: str, new: tuple = (), **slots) -> Query:
        """`at`은 묻는 것이 있는 장소다."""
        return Query(subtype, slots, domain, self.home[at], new)

    def _thing(self, place: str, verb: str) -> str:
        """그 장소의 아는 사물. 같은 동사의 사례에 나온 것은 되도록 피한다: 사물만으로 답이 보인다."""
        used = {thing for thing, how in self.things[place] if how == verb}
        things = list(dict.fromkeys(thing for thing, _ in self.things[place]))
        return self.rng.choice([thing for thing in things if thing not in used] or things)

    def _r_inst(self):
        for place, person, verb, thing in self.state.events:
            yield self._query(
                "r-inst", "outcome", place, place=place, person=person, verb=verb, thing=thing
            )

    def _bindings(self, subtype: str):
        for place, people in self.roles.items():
            for person in people:
                yield self._query(subtype, "role", place, place=place, person=person)

    def _r_bind(self):
        return self._bindings("r-bind")

    def _v_bind(self):
        for query in self._bindings("v-bind"):
            if self.state.fact("role", query.slots["place"], query.slots["person"]).former:
                yield query

    def _v_rule(self):
        for place, cells in self.cells.items():
            for role, verb in cells:
                if self.state.fact("cell", place, role, verb).former:
                    yield self._query(
                        "v-rule", "outcome", place, place=place, role=role, verb=verb,
                        thing=self._thing(place, verb),
                    )  # fmt: skip

    def _bridges(self, subtype: str):
        for place, cells in self.cells.items():
            for person, held in self.roles.get(place, {}).items():
                for role, verb in cells:
                    if role == held:
                        slots = {"person": person, "verb": verb}
                        slots["thing"] = self._thing(place, verb)
                        if subtype == "c-bridge-role":
                            slots["place"] = place
                        yield self._query(subtype, "outcome", place, **slots)

    def _c_bridge_role(self):
        return self._bridges("c-bridge-role")

    def _c_bridge_place(self):
        return self._bridges("c-bridge-place")

    def _t_new_entities(self):
        for place, cells in self.cells.items():
            for role, verb in cells:
                yield self._query(
                    "t-new-entities", "outcome", place, ("person", "thing"),
                    place=place, person="", role=role, verb=verb, thing="",
                )  # fmt: skip

    def _members(self):
        for place, people in self.state.members.items():
            for person in people:
                yield place, person

    def _r_edge(self):
        for place, person in self._members():
            if self.state.value("superior", person) is not None:
                yield self._query("r-edge", "person", place, person=person)

    def _r_own(self):
        for place, person in self._members():
            if self.state.value("own", person) is not None:
                yield self._query("r-own", "color", place, person=person)

    def _c_chain(self):
        for place, person in self._members():
            if self.state.value("own", person) is None:
                yield self._query("c-chain", "color", place, person=person)

    def _changed_badges(self, subtype: str):
        """badge가 바뀐 사람. v-own은 자기 badge의 수정이, v-rewire는 재배선이 바꾼 사람이다.

        v-rewire는 재배선된 그 사람이 아니라 badge가 따라 바뀐 아랫사람을 묻는다. 그 재배선 앞뒤로
        badge가 달라야 한다: 다른 수정으로 이미 바뀐 색 아래로 옮겨진 사람은 아니다. 자기 badge와
        보고선이 모두 고쳐진 사람도 묻지 않는다: 보고선의 수정은 그 사람의 일인데 답의 근거에 없다.
        """
        state = self.state
        for place, person in self._members():
            if person not in state.former_badges:
                continue
            _, support, _ = state.line_badge(person)
            kinds = {stmt: self.reader.obs.statements[stmt]["kind"] for stmt in support}
            rewires = {stmt for stmt, kind in kinds.items() if kind == "REV-EDGE"}
            own, line = state.fact("own", person), state.fact("superior", person)
            moved = own is not None and line is not None and bool(line.former)
            if "REV-OWN" in kinds.values() and (own is not None or not rewires) and not moved:
                found = "v-own"
            elif rewires.intersection(state.badge_changes.get(person, ())) and not line.former:
                found = "v-rewire"
            else:
                continue
            if found == subtype:
                yield self._query(subtype, "color", place, person=person)

    def _v_rewire(self):
        return self._changed_badges("v-rewire")

    def _v_own(self):
        return self._changed_badges("v-own")

    def _premises(self, subtype: str):
        """새 사람을 아는 사람 아래에 놓는다. 그 윗사람에게 자기 badge가 있는가가 둘을 가른다."""
        for place, person in self._members():
            above = self.state.value("superior", person)
            own = self.state.value("own", person)
            if above is None or (own is not None) != (subtype == "t-override"):
                continue
            if own is not None and self.state.line_badge(above)[0] in (None, own):
                continue  # 위에서 내려오는 색과 달라야 한다
            yield self._query(subtype, "color", place, ("person",), person="", superior=person)

    def _t_premise(self):
        return self._premises("t-premise")

    def _t_override(self):
        return self._premises("t-override")

    # 되묻기 ----------------------------------------------------------------------

    def _broken(self):
        """(집, badge가 정해지지 않는 아는 사람): 보고선에 투입이 말하지 않은 칸이 있다."""
        for key, fact in self.state.facts.items():
            if key[0] == "superior" and fact.value is not None:
                for person in (key[1], fact.value):
                    known = self.state.line_badge(person)[0] or self.state.value("worn", person)
                    if known is None:
                        yield self.state.house_of(key[1]), person

    def _u1_far(self):
        """새 사람을 badge가 정해지지 않는 사람 아래에 놓는다. u1-near도 이 질문에 가까운 이름을
        넣은 것이다.
        """
        for place, person in dict.fromkeys(self._broken()):
            yield self._query("u1-far", "color", place, ("person",), person="", superior=person)

    def _u2(self):
        """아는 사람을 그가 들르기만 한 장소에서 묻는다."""
        axis = self.reader.obs
        for statement in axis.statements.values():
            place, person = (statement["slots"].get(key) for key in ("place", "person"))
            if statement["kind"] != "NEUTRAL" or person is None or place not in self.roles:
                continue
            for home in self.state.places_of(person):
                if home == place:
                    continue
                yield self._query("u2", "role", place, place=place, person=person)
                role = self.roles[home][person]
                used = {verb for _, verb in self.cells.get(place, ())}
                verbs = [v for held, v in self.cells.get(home, ()) if held == role and v in used]
                if verbs and place in self.things:
                    yield self._query(
                        "u2", "outcome", place, place=place, person=person,
                        verb=verbs[0], thing=self._thing(place, verbs[0]),
                    )  # fmt: skip

    def _u3(self):
        """드러나지 않은 자리. F1은 그 장소에 저마다 나온 직책과 동사의 짝, F2는 보고선의 한 칸이다.

        F1의 구멍 하나를 네 꼴로 묻는다: 그 직책의 아는 사람마다 장소를 부르거나 부르지 않고, 새
        사람과 직책을 부르고, 사람 없이 직책만 부른다(v-rule의 꼴).
        """
        for place, cells in self.cells.items():
            verbs = dict.fromkeys(verb for _, verb in cells)
            roles = dict.fromkeys([*self.roles[place].values(), *(role for role, _ in cells)])
            for role, verb in itertools.product(roles, verbs):
                if (role, verb) in cells:
                    continue
                where = {"place": place, "verb": verb}
                yield self._query(
                    "u3", "outcome", place, ("person", "thing"),
                    person="", role=role, thing="", **where,
                )  # fmt: skip
                yield self._query(
                    "u3", "outcome", place, role=role, thing=self._thing(place, verb), **where
                )
                for person, held in self.roles[place].items():
                    # 고쳐서 그 직책이 된 사람은 묻지 않는다. 되묻기의 근거(needs)에 그 수정이 들지 않아
                    # 근거만으로는 옛 직책의 결과가 나올 수 있다(감사의 gold-from-needs)
                    if held != role or self.state.facts["role", place, person].former:
                        continue
                    known = {"person": person, "verb": verb, "thing": self._thing(place, verb)}
                    yield self._query("u3", "outcome", place, place=place, **known)
                    yield self._query("u3", "outcome", place, **known)
        for place, person in dict.fromkeys(self._broken()):
            yield self._query("u3", "color", place, person=person)
            if self.state.value("superior", person) is None:
                yield self._query("u3", "person", place, person=person)

    def _u4(self):
        for name in self.state.names["person"]:
            slots = family_f3.queue_slots(self.split, [name], self.rng)
            yield Query("u4", slots, "person")


# --- 만들기 ---------------------------------------------------------------------------


class _CachingCounter:
    """같은 글을 여러 번 세지 않는다(선택지의 검사)."""

    def __init__(self, counter):
        self._counter, self._counts = counter, {}

    def count(self, text: str) -> int:
        if text not in self._counts:
            self._counts[text] = self._counter.count(text)
        return self._counts[text]


class _Builder:
    def __init__(self, materials, seed, counter, params, hook, attempt):
        self.materials, self.seed, self.counter = materials, seed, counter
        self.params, self.hook, self.attempt = params, hook, attempt
        self.split = materials.split
        self.layout = params.layout_of(seed)
        self.provider = materials.name_provider(seed, counter)
        self.writer = _Writer(seed, materials.bank, hook, self._rng("variants"))
        self.short = _CachingCounter(counter)
        self.dropped: Counter[tuple[str, str]] = Counter()  # (하위유형, 이유) → 버린 후보
        self.near_name_exhausted = False

    def _rng(self, label: str) -> random.Random:
        return seeded_random(self.seed, label, str(self.attempt))

    # --- 조각 ----------------------------------------------------------------------

    def _measure(self, placed: Placed, ordinal: int) -> int:
        self._so_far.append(placed)
        text, _, _ = self.writer.render(obs_drafts(self.seed, self._so_far)[ordinal])
        return self.counter.count(("\n" if ordinal else "") + text)

    def _pieces(self) -> tuple[Timeline, dict[str, list], dict[str, dict[str, Cut]]]:
        """시간선과, 렌더링마다 마지막 칸까지 자른 (draft, 글, 틀, 렌더러, 소식)의 열."""
        self._so_far: list[Placed] = []
        timeline = lay_out(self.planner, self.params, self.layout, self._rng("time"), self._measure)
        while True:
            found = {
                "obs": [
                    (draft, *self.writer.render(draft), frozenset())
                    for draft in obs_drafts(self.seed, timeline.placed)
                ],
                "doc": self._documents(timeline),
            }
            texts = {key: [text for _, text, *_ in pieces] for key, pieces in found.items()}
            lengths = [self.counter.count("\n".join(stream)) for stream in texts.values()]
            if min(lengths) > max(vocab.TIER_TOKENS.values()):
                break
            timeline.extend()
        cuts = {key: cut_tiers(stream, self.counter) for key, stream in texts.items()}
        for rendering, pieces in found.items():
            del pieces[list(cuts[rendering].values())[-1].pieces :]
        return timeline, found, cuts

    def _documents(self, timeline: Timeline) -> list:
        rules = {
            plan.context: plan.latent.rules or (family_f2.RULE_STATEMENT,)
            for plan in self.planner.plans
        }
        found, seen = [], set()
        for ordinal, document in enumerate(documents(timeline.placed, rules, self.params)):
            contexts = document.contexts
            draft = PieceDraft(
                self.seed, "doc", ordinal, contexts, document.family, document.day,
                document.statements, not seen.issuperset(contexts), document.visit > 1,
            )  # fmt: skip
            seen.update(contexts)
            found.append((draft, *self.writer.render(draft, document.notices), document.notices))
        return found

    def _finish_pieces(self, found, record) -> tuple[dict[str, list[BuiltPiece]], dict]:
        """세션을 나누고 id와 표지를 붙인다."""
        built, sessions = {}, {}
        has_hook = type(self.hook) is not WorldHook
        for rendering, pieces in found.items():
            bounds = self.params.obs_session if rendering == "obs" else self.params.doc_session
            turns = boundaries([draft.contexts for draft, *_ in pieces])
            sizes, redraws = draw_sessions(
                turns, bounds, self.params.aligned_max, self._rng(f"sessions-{rendering}")
            )
            sessions[rendering] = {"sizes": sizes, "redraws": redraws}
            stream = [
                (opaque_id(self.seed, "session", rendering, number), seq)
                for number, size in enumerate(sizes)
                for seq in range(1, size + 1)
            ]
            learner = [
                Piece(session, seq, opaque_id(self.seed, rendering, draft.ordinal), text)
                for (session, seq), (draft, text, *_) in zip(stream, pieces, strict=True)
            ]
            parts = [_paragraphs(draft) for draft, *_ in pieces]
            labels = label_pieces(record, rendering, learner, parts)
            built[rendering] = [
                BuiltPiece(
                    draft, text, tuple(variants), name, notices, piece,
                    {**label, "cue_hard": has_hook and bool(self.hook.cue_hard(deepcopy(draft)))},
                )
                for (draft, text, variants, name, notices), piece, label in zip(
                    pieces, learner, labels, strict=True
                )
            ]  # fmt: skip
        return built, sessions

    # --- 세계 ----------------------------------------------------------------------

    def build(self) -> World:
        rng = self._rng("plan")
        slots = plan_items(self.split, rng, self.params.anti_items, seed=self.seed)
        self.planner = Planner(self.params, slots, self.provider, rng)
        timeline, found, cuts = self._pieces()
        record = self._record(found)
        statements = {s["stmt"]: s for s in record["statements"]}
        axes = {
            rendering: Axis(
                rendering,
                [[s["stmt"] for s in draft.statements] for draft, *_ in pieces],
                statements, cuts[rendering],
                [self.counter.count(("\n" if i else "") + text)
                 for i, (_, text, *_) in enumerate(pieces)],
            )
            for rendering, pieces in found.items()
        }  # fmt: skip
        self.reader = Reader(axes)
        pieces, sessions = self._finish_pieces(found, record)
        self.obs_words = Counter(
            word for piece in pieces["obs"] for word in re.findall(r"[A-Za-z]+", piece.text)
        )
        self.surface = Surface(
            {key: [piece.text for piece in stream] for key, stream in pieces.items()},
            {key: {tier: cut.pieces for tier, cut in found.items()} for key, found in cuts.items()},
        )
        items = self._items(slots, pieces, record["world_id"])
        check_plan(self.split, [item.record for item in items])
        return World(
            seed=self.seed, split=self.split, world_id=record["world_id"], layout=self.layout,
            params=self.params, record=record, pieces=pieces, cuts=cuts, items=items,
            names=self.provider.names, materials=self.materials, hook=self.hook,
            trace={
                "slots": slots, "plans": self.planner.plans, "redrawn": self.planner.redrawn,
                "visits": timeline.visits, "sessions": sessions, "dropped": self.dropped,
                "rejected_names": self.provider.rejected, "reader": self.reader,
            },
        )  # fmt: skip

    def _record(self, found) -> dict:
        """투입에 나온 문장과 context만 담은 world.json."""
        statements = {
            s["stmt"]: s
            for rendering in vocab.RENDERINGS
            for draft, *_ in found[rendering]
            for s in draft.statements
        }
        used = {s["context"] for s in statements.values()}
        contexts = [plan.latent.record() for plan in self.planner.plans if plan.context in used]
        return {
            "world_id": f"w-{opaque_id(self.seed, 'world')}",
            "contexts": contexts,
            "statements": list(statements.values()),
        }

    # --- 문항 ----------------------------------------------------------------------

    def _items(self, slots: Sequence[ItemSlot], pieces, world_id: str) -> list[BuiltItem]:
        rng = self._rng("items")
        self.candidates = Candidates(self.reader, self.split, rng)
        self._asked: set[tuple] = set()  # 이미 쓴 질의(꼴과 slot)
        self._checked: dict[str, list[Checked]] = {}
        self._used: Counter[str] = Counter()  # 근거 문장 → 쓴 문항 수
        self._contexts: Counter[str | None] = Counter()
        self._bins: Counter[tuple[int, str | None]] = Counter()
        self._golds: Counter[tuple[str, str]] = Counter()
        self.balance = Balance()
        chosen = {}
        # 후보가 적은 자리부터 고른다
        order = sorted(range(len(slots)), key=lambda i: (not slots[i].twice, not slots[i].anti))
        for number in order:
            chosen[number] = self._choose(slots[number], rng)
        items = [
            self._finish_item(*chosen[number], f"{number}", pieces, world_id)
            for number in range(len(slots))
        ]
        revise = [item.record for item in items if item.record.type == "revise"]
        recalled = sum(bool(item.anti_stmts) for item in revise)
        if recalled < ANTI_MIN * len(revise):
            raise PlanError(f"only {recalled} of {len(revise)} revise items have an old-value echo")
        return sorted(items, key=lambda item: item.record.item_id)

    def _check(self, query: Query) -> Checked | None:
        try:
            return self.reader.check(query)
        except Refused as refused:
            self.dropped[query.subtype, str(refused)] += 1
            return None

    def _pool(self, subtype: str, band: int) -> list[Checked]:
        """그 하위유형의 확인한 후보. 한 번 풀어 두고 자리마다 나눠 쓴다."""
        if subtype not in self._checked:
            found = [self._check(query) for query in self._drafts(subtype)]
            self._checked[subtype] = [checked for checked in found if checked is not None]
        return [checked for checked in self._checked[subtype] if checked.band == band]

    def _drafts(self, subtype: str):
        """후보 질문. 새 이름의 자리에는 자리표시를 넣는다."""
        for query in self.candidates.of(subtype):
            if query.new:
                yield _with(query, dict.fromkeys(query.new, _NO_NAME))
            else:
                yield query

    def _choose(self, slot: ItemSlot, rng: random.Random):
        """자리에 맞는 후보를 좋은 것부터 보아, 선택지까지 만들어지는 첫 후보."""
        subtypes = [slot.subtype]
        if slot.type in ("recall", "combine", "revise"):  # 같은 유형과 family의 다른 하위유형도 된다
            subtypes = [
                name
                for name, spec in vocab.SUBTYPES.items()
                if (spec.type, spec.family) == (slot.type, slot.family)
            ]
        if slot.subtype == "u1-near":  # 후보는 u1-far와 같다. 이름만 가까운 것을 넣는다
            subtypes = ["u1-far"]
        found = [
            (self._cost(slot, checked), rng.random(), checked)
            for name in subtypes
            for checked in self._pool(name, slot.band)
            # 되묻기의 꼴은 표(`planner.UNKNOWN_SHARES`)가 정한 그대로다. 그 꼴의 후보가 없으면 다른
            # 꼴로 채우지 않고 세계를 다시 뽑는다
            if slot.form is None or form_key(checked.query.form) == FORMS[slot.form]
        ]
        found = [checked for *_, checked in sorted(found, key=lambda row: row[:2])]
        tries = [(checked, slot.subtype == "u1-near") for checked in found]
        # 답할 수 있는 전제 문항도 절반은 새 이름을 아는 이름과 가깝게 만든다. 되묻기에만 가까운 이름이
        # 있으면 이름이 답할 수 있는가를 알려준다. 가까운 이름을 만들지 못하면 먼 이름을 쓴다
        if slot.type == "transfer" and slot.family == "F2" and rng.random() < 0.5:
            tries = [(checked, True) for checked in found] + tries
        missing = self.dropped[slot.subtype, "no-name"]
        for checked, near in tries:
            query = checked.query
            if slot.twice and len(self.reader.asked_revisions(checked)) < 2:
                break
            if query.new:
                checked = self._named(slot, query, rng, near)
                if checked is None:
                    continue
            if _signature(checked.query) in self._asked:
                self.dropped[query.subtype, "asked-twice"] += 1
                continue
            options = self._options(checked, rng)
            if options is None:
                self.dropped[query.subtype, "options"] += 1
                continue
            self._remember(checked)
            self._asked.add(_signature(checked.query))
            return checked, options
        if slot.subtype == "u1-near":
            self.near_name_exhausted = self.dropped[slot.subtype, "no-name"] > missing
        raise PlanError(
            f"no question left for {slot.subtype} in band {slot.band} "
            f"(twice={slot.twice}, {len(found)} candidates)"
        )

    def _named(self, slot: ItemSlot, query: Query, rng, near: bool) -> Checked | None:
        """새 이름을 넣어 다시 확인한 질문."""
        if "superior" not in query.slots:
            return self._check(_with(query, self._new_names(query)))
        subtype = slot.subtype if slot.type == "unknown" else query.subtype
        if not near:
            return self._check(_with(query, self._new_names(query), subtype=subtype))
        for base in self._near_bases(slot.band, query.slots["superior"], rng)[:6]:
            try:
                name = self.provider.near_person(base)
            except NameSupplyError:
                self.dropped[subtype, "no-name"] += 1
                continue
            checked = self._check(_with(query, {"person": name}, subtype=subtype, near=True))
            if checked is not None and checked.band == slot.band:
                return checked
        return None

    def _near_bases(self, band: int, superior: str, rng: random.Random) -> list[str]:
        """새 이름을 가깝게 만들 사람: 그 band까지 badge가 정해지는 사람들. 전제의 윗사람은 뺀다."""
        axis, found = self.reader.obs, []
        for people in axis.final.members.values():
            for person in people:
                known = Query("c-chain", {"person": person}, "color").on(resolve, axis.final)
                tiers = axis.tiers_with({*known.evidence, *known.superseded})
                if person == superior or known.value is None or not tiers:
                    continue
                if list(vocab.TIERS).index(tiers[0]) <= band:
                    found.append(person)
        return rng.sample(found, len(found))

    def _new_names(self, query: Query) -> dict[str, str]:
        kinds = query.form.slots
        return {slot: getattr(self.provider, kinds[slot])() for slot in query.new}

    def _cost(self, slot: ItemSlot, checked: Checked) -> int:
        """작을수록 좋다. 바라는 난이도와 꼴, 겹치지 않는 근거, 고른 자리와 context의 순서다.

        되묻기가 묻는 사람을 투입에 나온 횟수로 고르지 않는다: 끊긴 보고선의 두 사람이 나오는 횟수를
        답할 수 있는 문항의 것과 같게 뽑았으므로(`planner.BROKEN_MENTIONS`), 자주 나온 이름을 먼저 쓰면
        답이 없는 쪽만 많이 나온 이름으로 치우친다.
        """
        query = checked.query
        shared = sum(self._used[stmt] for stmt in checked.own)
        return (
            200 * (slot.twice and len(self.reader.asked_revisions(checked)) < 2)
            + 100 * (slot.anti and not checked.anti)
            + 12 * shared
            + (_RECALL_SWAP if slot.type == "recall" else 6)
            * (query.subtype != slot.subtype and slot.type != "unknown")
            + 6 * (slot.gap is not None and checked.gap != slot.gap)
            + 4 * (slot.hops is not None and checked.hops != slot.hops)
            + 2 * self._bins[slot.band, checked.position]
            + self._contexts[query.context]
            - 8 * self._visits_elsewhere(query)
            # 답할 수 있는 전제의 윗사람만: 되묻기의 윗사람이 나온 횟수는 이미 그 몫을 따라 뽑았다
            + 2 * (query.type != "unknown")
            * max(0, self.obs_words[query.slots.get("superior", "")] - 2)
            + 3 * self._golds[query.value_domain, checked.gold]
            + 4 * self._is_head_color(checked)
            + round(8 * self._tilt(checked))
            + self._hole_cost(slot, checked)
        )

    def _hole_cost(self, slot: ItemSlot, checked: Checked) -> int:
        """구멍을 rule이나 happened-role의 꼴로 물을 때, 구멍의 직책과 동사가 함께 든 obs 조각의 수에 따른
        값(`_HOLE_COSTS`). planner는 그 수를 넓게 뽑아 두고(`planner.HOLE_TOGETHER`), 여기서 꼴마다 답할
        수 있는 쪽의 수에 가까운 구멍을 먼저 고른다. 그러지 않으면 그 수가 하나 이하인 rule 꼴은 늘 답이
        없다(답할 수 있는 rule 문항은 고친 칸을 묻는다).
        """
        slots = checked.query.slots
        if slot.form not in _HOLE_COSTS or not {"place", "role", "verb"} <= slots.keys():
            return 0
        axis = self.reader.obs

        def says(piece: Sequence[str], key: str) -> bool:
            return any(
                axis.statements[stmt]["kind"] in ("BIND", "INST")
                and axis.statements[stmt]["slots"].get("place") == slots["place"]
                and axis.statements[stmt]["slots"].get(key) == slots[key]
                for stmt in piece
            )  # fmt: skip

        count = sum(says(piece, "role") and says(piece, "verb") for piece in axis.pieces)
        costs = _HOLE_COSTS[slot.form]
        return costs[min(count, len(costs) - 1)]

    def _is_head_color(self, checked: Checked) -> bool:
        """정답이 그 집 head의 색인가. 그런 문항만 고르면 집에서 맨 먼저 나온 색이 답이 된다."""
        state, slots = self.reader.obs.final, checked.query.slots
        if checked.query.value_domain != "color" or checked.gold == vocab.HOLD_ANSWER:
            return False
        head = state.heads.get(state.house_of(slots.get("superior", slots["person"])))
        return head is not None and state.value("own", head) == checked.gold

    def _visits_elsewhere(self, query: Query) -> bool:
        """답할 수 있는 F1 문항이 다른 장소에도 들른 사람을 묻는가. 되묻기(u2)의 사람은 늘 그렇다."""
        person = query.slots.get("person")
        if query.type == "unknown" or query.form.family != "F1" or person is None:
            return False
        axis = self.reader.obs
        homes = axis.final.places_of(person)
        return any(
            s["kind"] == "NEUTRAL" and s["slots"]["person"] == person
            and s["slots"]["place"] not in homes
            for s in axis.statements.values()
        )  # fmt: skip

    def _remember(self, checked: Checked) -> None:
        self._used.update(checked.own)
        self._contexts[checked.query.context] += 1
        self._bins[checked.band, checked.position] += 1
        if checked.gold != vocab.HOLD_ANSWER:
            self._golds[checked.query.value_domain, checked.gold] += 1

    # --- 선택지 ---------------------------------------------------------------------

    def _seen_by(self, checked: Checked) -> list[CellSurface]:
        """문항이 유효한 칸마다, 질문의 개체(사람, 장소, 사물)와 함께 나온 낱말."""
        query = checked.query
        entities = [
            query.slots[slot] for slot, kind in query.form.slots.items()
            if kind in ("person", "place", "thing")
        ]  # fmt: skip
        return self.surface.seen_by(entities, checked.tiers)

    def _values(self, domain: str):
        return {
            "outcome": tuple(dict.fromkeys(vocab.OUTCOMES)), "color": vocab.COLORS,
            "role": vocab.ROLES, "person": self.reader.obs.final.names["person"],
        }[domain]  # fmt: skip

    def _tilt(self, checked: Checked) -> float:
        """어떤 선택지를 골라도 이 문항이 더하는, 표면만 보고 맞는 쪽의 치우침(`surface.Balance`)."""
        query = checked.query
        if query.type == "unknown":
            return 0.0
        values = self._values(query.value_domain)
        return self.balance.floor(query.type, self._seen_by(checked), checked.gold, values)

    def _mentions(self, domain: str, value: str) -> int:
        """관측 투입의 글에 그 값이 나온 횟수(결과는 두 꼴을 함께 센다)."""
        forms = [form for form, held in vocab.VALUE_FORMS.get(domain, {}).items() if held == value]
        return sum(self.obs_words[form] for form in forms or [value])

    def _options(self, checked: Checked, rng: random.Random):
        """(값, 유형)의 열과 neutral_absent. 검사 6을 지키는 묶음이 없으면 None."""
        query, domain = checked.query, checked.query.value_domain
        axis = self.reader.obs
        wrong = query.on(lures, axis.final)
        early = query.on(lures, axis.states[checked.tiers["obs"][0]])
        hidden = {*query.slots.values()} if domain == "person" else set()
        answerable = checked.gold != vocab.HOLD_ANSWER
        values = self._values(domain)
        near = checked.nearest.current_value if checked.nearest else None
        if checked.nearest and domain == "person":
            hidden.add(checked.nearest.name)
        reference = checked.gold if answerable else near
        others = [value for value in values if value not in hidden and value != checked.gold]
        rng.shuffle(others)
        typed = sorted((v for v in others if v in wrong), key=lambda v: (v not in early))
        typed.sort(key=lambda v: wrong[v] not in ("stale", "lure-nearest"))
        plain = [value for value in others if value not in wrong]
        even = {
            value for value in others
            if reference is None
            or abs(self._mentions(domain, value) - self._mentions(domain, reference)) <= 1
        }  # fmt: skip
        matched = even.difference(wrong)
        plain.sort(key=lambda v: v not in matched)
        two = query.type == "recall" and query.subtype != "r-edge"
        neutrals = 2 if two or (query.type == "unknown" and domain == "role") else 1
        cells = self._seen_by(checked) if answerable else []
        must, beside, wanted = [], frozenset(), 0  # 꼭 넣을 값, 함께 나온 값과 그것을 둘 수
        if not answerable:
            must, beside, wanted = self._stand_in(checked, others, rng)
        exact = not answerable and domain != "color"  # 색은 아래에서 그 집의 색을 더 넣는다
        if "superior" in query.slots:
            must += self._premise_lures(checked, 1 if answerable or must else 2, must)
        elif domain == "color" and not answerable:  # 그 집의 색이 둘이 되게 한다
            house = axis.final.house_colors(query.slots["person"])
            must += [color for color in house if color not in must][: 2 - len(must)]
        pool = [*_varied(typed, wrong)[:_OPTION_POOL], *plain[:_OPTION_POOL]]
        pool += [value for value in must if value not in pool]

        def merit(group: tuple[str, ...]) -> tuple[int, float]:
            kinds = {wrong[value] for value in group if value in wrong}
            count = sum(value in matched for value in group)
            return ("stale" in kinds) + (near in group) + sum(v in group for v in must), (
                40 * (count > 0)
                - 10 * abs(count - neutrals)
                - 20 * sum(value not in wrong and value not in matched for value in group)
                + 3 * len(kinds)
                + sum(value in early for value in group)
                + sum(value in even for value in group)
                - 16 * self.balance.cost(query.type, cells, checked.gold, group)
                - 60 * exact * abs(sum(v in beside for v in group) - wanted)
            )

        size = vocab.OPTION_COUNT - 1 - answerable
        for group in sorted(itertools.combinations(pool, size), key=merit, reverse=True):
            chosen = [checked.gold, *group] if answerable else list(group)
            if not check_options(chosen, self.short):
                continue
            kinds = {checked.gold: "gold"} if answerable else {}
            self.balance.add(query.type, cells, checked.gold, group)
            typed_options = [(v, kinds.get(v) or wrong.get(v, "neutral")) for v in chosen]
            return typed_options, answerable and not matched.intersection(group)
        return None

    def _stand_in(self, checked: Checked, others: Sequence[str], rng):
        """되묻기에서 정답의 자리를 대신할 값들(질문의 개체와 가장 많은 칸에서 함께 나온 것), 함께 나온
        값 전부, 선택지 넷에 둘 함께 나온 값의 수.

        답할 수 있는 문항의 선택지에는 질문의 개체와 함께 나온 값(정답과 같은 장소의 오답)이 있다.
        되묻기에만 적으면 선택지와 투입의 동시 출현만으로 답할 수 있는가가 드러난다. 그래서 몇 개를
        둘지를 답할 수 있는 문항에서 잰 비율(`_BESIDE`)로 뽑는다.
        """
        query = checked.query
        where = "place" if "place" in query.slots else ""
        weights = _BESIDE[query.value_domain + where]
        count = rng.choices(range(len(weights)), weights)[0]
        cells = self._seen_by(checked)
        beside = {value: sum(value in cell.beside for cell in cells) for value in others}
        ranked = sorted((v for v, n in beside.items() if n), key=lambda v: -beside[v])
        return ranked[:count], frozenset(ranked), count

    def _premise_lures(self, checked: Checked, count: int, taken: Sequence[str]) -> list[str]:
        """전제 문항의 오답에 꼭 넣을 색: 윗사람의 윗사람이 단 색, 없으면 그 집의 다른 색.

        t-premise, t-override, u1이 같은 규칙을 쓴다. 정답(되묻기에서는 그 자리를 대신할 값)과 함께
        그 집의 색이 둘이 된다.
        """
        state, slots = self.reader.obs.final, checked.query.slots
        above = state.value("superior", slots["superior"])
        over = state.line_badge(above)[0] if above is not None else None
        house = [over, *state.house_colors(slots["superior"])]
        known = (None, checked.gold, *taken)
        return [color for color in dict.fromkeys(house) if color not in known][:count]

    # --- 문항 레코드 ------------------------------------------------------------------

    def _finish_item(self, checked: Checked, options, label: str, pieces, world_id: str):
        query = checked.query
        item_id = opaque_id(self.seed, "item", label)
        rng = self._rng(f"item-{item_id}")
        typed, neutral_absent = options
        rng.shuffle(typed)
        text = render_question(
            query.subtype, query.value_domain, query.slots, self.materials.bank,
            rng.randrange(1 << 16),
        ).text  # fmt: skip
        spec = vocab.SUBTYPES[query.subtype]
        record = ItemRecord(
            item_id=item_id, world_id=world_id, type=spec.type, subtype=query.subtype,
            family=query.form.family, value_domain=query.value_domain, question=text,
            options=(*(value for value, _ in typed), vocab.HOLD_ANSWER),
            gold=checked.gold, option_types=(*(kind for _, kind in typed), "hold"),
            evidence_stmts=_union(checked.evidence), superseded_stmts=_union(checked.superseded),
            anti_stmts=checked.anti, hops=checked.hops, gap_class=checked.gap,
            n_sim=checked.n_sim, position_bin=checked.position, band=checked.band,
            case_q=spec.case_q, answerable=spec.answerable, nearest=checked.nearest,
            valid_cells=checked.cells, gold_by_cell=dict.fromkeys(checked.cells, checked.gold),
            neutral_absent=neutral_absent,
        )  # fmt: skip
        basis = ItemBasis(item_id, query.subtype, query.slots, query.value_domain, checked.needs)
        context = {"item_id": item_id}
        for rendering in vocab.RENDERINGS:
            evidence, former = checked.evidence[rendering], checked.superseded[rendering]
            context[rendering] = {
                "min": self._excerpt(pieces[rendering], evidence),
                "conflict": self._excerpt(pieces[rendering], evidence, former) if former else None,
            }
        return BuiltItem(record, basis, context, checked)

    def _excerpt(self, pieces: Sequence[BuiltPiece], evidence, former=()) -> str:
        """근거가 든 조각에 고쳐진 문장이 든 조각을 더한 것(원래 순서). 문서는 제목과 날짜, 그
        문장들의 줄만 남긴다. 근거가 없으면 빈 글이다.
        """
        inside = [(p.piece.piece_id, [s["stmt"] for s in p.draft.statements]) for p in pieces]
        # 여러 문서에 되풀이되는 규칙 문장은 근거를 고를 때 정한 문서에서만 남긴다
        homes = [(set(evidence_pieces(stmts, inside)), stmts) for stmts in (evidence, former)]
        texts = []
        for piece in pieces:
            kept = {s for home, stmts in homes if piece.piece.piece_id in home for s in stmts}
            if kept:
                whole = piece.renderer != "doc"
                texts.append(piece.text if whole else self._cut_lines(piece, kept))
        return "\n".join(texts)

    def _cut_lines(self, piece: BuiltPiece, stmts) -> str:
        """문서에서 `stmts`가 아닌 문장의 줄과, 남은 문장이 없는 절의 제목을 뺀 글."""
        kept, dropped = set(), set()
        for statement, variant in zip(piece.draft.statements, piece.variants, strict=True):
            text = render_statement(
                statement, self.materials.bank, variant, family=piece.draft.family
            ).text
            (kept if statement["stmt"] in stmts else dropped).add(text)
        title, date, *rest = piece.text.split("\n")
        lines, headings = [title, date], []
        for line in rest:
            text = re.sub(r"^Day \d+: ", "", line)
            if text in kept:
                lines += [*headings, line]
                headings = []
            elif line == "":  # 절마다 빈 줄로 시작한다
                headings = [line]
            elif text not in dropped:  # 절의 제목이나 장소의 제목(두 장소의 소식)
                headings = [*headings[:2], line]
        return "\n".join(lines)


def _with(
    query: Query, names: Mapping[str, str], *, subtype: str | None = None, near: bool = False
) -> Query:
    slots = {**query.slots, **names}
    subtype = subtype or query.subtype
    return Query(subtype, slots, query.value_domain, query.context, query.new, near)


def _signature(query: Query) -> tuple:
    """질의: 꼴과 slot. 하위유형이 달라도 이것이 같으면 같은 것을 묻는다."""
    return form_key(query.form), frozenset(query.slots.items())


def _varied(values: Sequence[str], kinds: Mapping[str, str]) -> list[str]:
    """유형이 앞에서부터 고루 나오게 다시 늘어놓는다."""
    count: Counter[str] = Counter()
    ranked = []
    for value in values:
        ranked.append((count[kinds[value]], len(ranked), value))
        count[kinds[value]] += 1
    return [value for *_, value in sorted(ranked)]


def _union(by_rendering: Mapping[str, Sequence[str]]) -> tuple[str, ...]:
    """두 렌더링의 문장을 합친 것. 관측의 것이 먼저다."""
    return tuple(dict.fromkeys(stmt for key in vocab.RENDERINGS for stmt in by_rendering[key]))


def _paragraphs(draft: PieceDraft) -> list[tuple[str, list[str]]]:
    """조각의 문단: context마다 하나. 상속 규칙의 문장은 그 문서의 집에 든다."""
    parts: dict[str, list[str]] = {context: [] for context in draft.contexts}
    for statement in draft.statements:
        parts[statement["context"] or draft.contexts[0]].append(statement["stmt"])
    return list(parts.items())


def build_world(
    materials: SplitMaterials,
    seed: int,
    counter,
    *,
    params: WorldParams | None = None,
    hook: WorldHook | None = None,
) -> World:
    """세계 하나. `materials`는 `splits.load_split`, `counter`는 `tokens.TokenCounter`의 것이다."""
    params = params or WorldParams()
    hook = WorldHook() if hook is None else hook
    tokenizer = dict(counter.record())
    failures: list[str] = []
    reasons: Counter[str] = Counter()
    name_details: Counter[str] = Counter()
    for attempt in range(ATTEMPTS):
        builder = None
        try:
            builder = _Builder(materials, seed, counter, params, hook, attempt)
            world = builder.build()
        except (PlanError, NameSupplyError) as error:
            reason = str(error)
            reasons[reason] += 1
            near_exhausted = builder is not None and builder.near_name_exhausted
            if isinstance(error, NameSupplyError) or near_exhausted:
                names = builder.provider.names if builder is not None else {}
                issued = {kind: len(names.get(kind, ())) for kind in KINDS}
                detail = "person near-name refusals, " if near_exhausted else ""
                reason = f"{reason} ({detail}names issued: {issued})"
                name_details[reason] += 1
            failures.append(reason)
            continue
        world.trace = {**world.trace, "failures": failures}
        world.tokenizer = tokenizer
        if type(hook) is not WorldHook:
            view = world._for_hook()
            hook.visit_world(view)
            for pieces in view.pieces.values():
                for piece in pieces:
                    hook.visit_piece(view, piece)
            for item in view.items:
                hook.visit_item(view, item)
        return world
    details = f". Name supply: {dict(name_details)}" if name_details else ""
    raise PlanError(f"no world for seed {seed} in {ATTEMPTS} attempts: {dict(reasons)}{details}")

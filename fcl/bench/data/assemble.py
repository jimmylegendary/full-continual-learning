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
문항에는 견줄 정답이 없어 가장 가까운 것의 값과 견주고 표지를 달지 않는다. 글자 수와 token 수의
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
from dataclasses import dataclass, field

from fcl.bench.data import family_f2, family_f3
from fcl.bench.data.basis import ItemBasis
from fcl.bench.data.cuts import Axis, Checked, Cut, Query, Reader, Refused, cut_tiers
from fcl.bench.data.hooks import PieceDraft, WorldHook
from fcl.bench.data.identify import evidence_pieces
from fcl.bench.data.labels import label_pieces
from fcl.bench.data.latent import seeded_random
from fcl.bench.data.names import NameSupplyError, check_options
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
        name = self.hook.renderer(draft) or draft.rendering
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

    def __init__(self, reader: Reader, split: str, examples: Mapping[int, Sequence[str]], rng):
        self.reader, self.split, self.examples, self.rng = reader, split, examples, rng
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

    def of(self, subtype: str, band: int) -> list[Query]:
        """그 하위유형의 질문들. band는 근거를 band마다 따로 두는 유형만 본다."""
        make = getattr(self, "_" + subtype.replace("-", "_"))
        return list(make(band) if subtype in ("t-premise", "t-override") else make())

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
        axis = self.reader.obs
        for place, person in self._members():
            if person not in self.state.former_badges:
                continue
            _, support, _ = self.state.line_badge(person)
            kinds = {axis.statements[stmt]["kind"] for stmt in support}
            own = self.state.fact("own", person)
            owned = "REV-OWN" in kinds and (own is not None or "REV-EDGE" not in kinds)
            found = "v-own" if owned else "v-rewire" if "REV-EDGE" in kinds else None
            if found == subtype:
                yield self._query(subtype, "color", place, person=person)

    def _v_rewire(self):
        return self._changed_badges("v-rewire")

    def _v_own(self):
        return self._changed_badges("v-own")

    def _premises(self, subtype: str, band: int, color_slot: str):
        for example in self.examples.get(band, (None,)) if band else (None,):
            for color in vocab.COLORS:
                slots = {"person": "", "superior": "", color_slot: color}
                yield Query(subtype, slots, "color", example, ("person", "superior"), example)

    def _t_premise(self, band: int):
        return self._premises("t-premise", band, "superior_color")

    def _t_override(self, band: int):
        return self._premises("t-override", band, "own_color")

    # 되묻기 ----------------------------------------------------------------------

    def _u1_near(self):
        """새 이름은 `near`의 사람과 가까운 것으로 뒤에 넣는다."""
        for place, person in self._members():
            for domain in ("person", "color"):
                yield Query(
                    "u1-near", {"person": person}, domain, self.home.get(place), ("person",)
                )

    def _u1_far(self):
        for place in self.roles:
            yield self._query("u1-far", "role", place, ("person",), place=place, person="")
        for domain in ("person", "color"):  # 기댈 자리가 없다. band 0에만 있다
            yield Query("u1-far", {"person": ""}, domain, None, ("person",))

    def _u2(self):
        """아는 사람을 앞에 나온 다른 장소에서 묻는다. 그래서 band는 그 사람의 장소가 정한다."""
        places = list(self.roles)
        for number, home in enumerate(places[1:], start=1):
            for person, role in self.roles[home].items():
                for place in self.rng.sample(places[:number], min(2, number)):
                    yield self._query("u2", "role", place, place=place, person=person)
                    verbs = [verb for held, verb in self.cells.get(home, ()) if held == role]
                    if verbs and place in self.things:
                        yield self._query(
                            "u2", "outcome", place, place=place, person=person,
                            verb=verbs[0], thing=self._thing(place, verbs[0]),
                        )  # fmt: skip

    def _u3(self):
        """구멍 칸: 그 장소가 쓰는 직책과 동사의 짝 가운데 드러나지 않은 것."""
        for place, cells in self.cells.items():
            verbs = list(dict.fromkeys(verb for _, verb in cells))
            for person, role in self.roles[place].items():
                for verb in verbs:
                    if (role, verb) not in cells:
                        yield self._query(
                            "u3", "outcome", place, place=place, person=person, role=role,
                            verb=verb, thing=self._thing(place, verb),
                        )  # fmt: skip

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
                    {**label, "cue_hard": bool(self.hook.cue_hard(draft))},
                )
                for (draft, text, variants, name, notices), piece, label in zip(
                    pieces, learner, labels, strict=True
                )
            ]  # fmt: skip
        return built, sessions

    # --- 세계 ----------------------------------------------------------------------

    def build(self) -> World:
        rng = self._rng("plan")
        slots = plan_items(self.split, rng, self.params.anti_items)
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
        examples: dict[int, list[str]] = {}
        for band, context in self._example_houses():
            examples.setdefault(band, []).append(context)
        self.candidates = Candidates(self.reader, self.split, examples, rng)
        self._checked: dict[tuple[str, int | None], list[Checked]] = {}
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

    def _example_houses(self):
        """(band, 집): 파생 값만으로 규칙이 드러나는 집과, 그 근거가 다 나오는 칸."""
        axis = self.reader.obs
        for plan in self.planner.plans:
            if plan.latent.family != "F2":
                continue
            rule = axis.local(plan.context).rule_source()
            tiers = axis.tiers_with(rule) if rule else ()
            if tiers:
                yield list(vocab.TIERS).index(tiers[0]), plan.context

    def _check(self, query: Query) -> Checked | None:
        try:
            return self.reader.check(query)
        except Refused as refused:
            self.dropped[query.subtype, str(refused)] += 1
            return None

    def _pool(self, subtype: str, band: int) -> list[Checked]:
        """그 하위유형의 확인한 후보. 한 번 풀어 두고 자리마다 나눠 쓴다."""
        local = band if subtype in ("t-premise", "t-override") else None
        key = (subtype, local)
        if key not in self._checked:
            found = [self._check(q) for q in self._drafts(subtype, band)]
            self._checked[key] = [checked for checked in found if checked is not None]
        return [checked for checked in self._checked[key] if checked.band == band]

    def _drafts(self, subtype: str, band: int):
        """후보 질문. 새 이름의 자리에는 자리표시를 넣는다. 가까운 이름은 실제로 만든다."""
        for query in self.candidates.of(subtype, band):
            if subtype == "u1-near":
                yield query
            elif query.new:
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
        if slot.subtype == "u1-near":
            found = self._near_candidates(slot.band, rng)
        else:
            found = [
                (self._cost(slot, checked), rng.random(), checked)
                for name in subtypes
                for checked in self._pool(name, slot.band)
                if checked.query.form.family == slot.family  # u1-far는 두 family의 질문이 있다
            ]
            found = [checked for *_, checked in sorted(found, key=lambda row: row[:2])]
        for checked in found:
            query = checked.query
            if slot.twice and len(self.reader.asked_revisions(checked)) < 2:
                break
            if query.new and slot.subtype != "u1-near":
                checked = self._check(_with(query, self._new_names(query)))
                if checked is None:
                    continue
            options = self._options(checked, rng)
            if options is None:
                self.dropped[query.subtype, "options"] += 1
                continue
            self._remember(checked)
            return checked, options
        raise PlanError(
            f"no question left for {slot.subtype} in band {slot.band} "
            f"(twice={slot.twice}, {len(found)} candidates)"
        )

    def _near_candidates(self, band: int, rng: random.Random) -> list[Checked]:
        """u1-near: band 안에서 값이 정해지는 사람을 골라, 그와 가까운 새 이름을 만들어 확인한다."""
        axis, found = self.reader.obs, []
        queries = self.candidates.of("u1-near", band)
        rng.shuffle(queries)
        for query in queries:
            base = query.slots["person"]
            asked = "r-edge" if query.value_domain == "person" else "c-chain"
            known = Query(asked, {"person": base}, query.value_domain).on(resolve, axis.final)
            tiers = axis.tiers_with({*known.evidence, *known.superseded})
            if known.value is None or not tiers or list(vocab.TIERS).index(tiers[0]) != band:
                continue
            try:
                name = self.provider.near_person(base)
            except NameSupplyError:
                self.dropped["u1-near", "no-name"] += 1
                continue
            checked = self._check(_with(query, {"person": name}))
            if checked is not None and checked.band == band:
                found.append(checked)
            if len(found) == 3:  # 선택지를 맞추지 못할 때를 위해 몇 개만 더 만든다
                break
        return found

    def _new_names(self, query: Query) -> dict[str, str]:
        kinds = query.form.slots
        return {slot: getattr(self.provider, kinds[slot])() for slot in query.new}

    def _cost(self, slot: ItemSlot, checked: Checked) -> int:
        """작을수록 좋다. 바라는 난이도, 겹치지 않는 근거, 고른 자리와 context의 순서다."""
        query = checked.query
        shared = sum(self._used[stmt] for stmt in checked.own)
        return (
            200 * (slot.twice and len(self.reader.asked_revisions(checked)) < 2)
            + 100 * (slot.anti and not checked.anti)
            + 12 * shared
            + 6 * (query.subtype != slot.subtype)
            + 6 * (slot.gap is not None and checked.gap != slot.gap)
            + 4 * (slot.hops is not None and checked.hops != slot.hops)
            + 2 * self._bins[slot.band, checked.position]
            + self._contexts[query.context]
            + 3 * self._golds[query.value_domain, checked.gold]
            + round(4 * self._tilt(checked))
        )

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
        pool = [*_varied(typed, wrong)[:_OPTION_POOL], *plain[:_OPTION_POOL]]
        neutrals = 2 if query.type in ("recall", "unknown") and query.subtype != "r-edge" else 1
        cells = self._seen_by(checked) if answerable else []

        def merit(group: tuple[str, ...]) -> tuple[int, float]:
            kinds = {wrong[value] for value in group if value in wrong}
            count = sum(value in matched for value in group)
            return ("stale" in kinds) + (near in group), (
                40 * (count > 0)
                - 10 * abs(count - neutrals)
                - 20 * sum(value not in wrong and value not in matched for value in group)
                + 3 * len(kinds)
                + sum(value in early for value in group)
                + sum(value in even for value in group)
                - 16 * self.balance.cost(query.type, cells, checked.gold, group)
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


def _with(query: Query, names: Mapping[str, str]) -> Query:
    slots = {**query.slots, **names}
    return Query(query.subtype, slots, query.value_domain, query.context, query.new, query.example)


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
    params, hook = params or WorldParams(), hook or WorldHook()
    failures: list[str] = []
    for attempt in range(ATTEMPTS):
        builder = _Builder(materials, seed, counter, params, hook, attempt)
        try:
            world = builder.build()
        except PlanError as error:
            failures.append(str(error))
            continue
        world.trace = {**world.trace, "failures": failures}
        hook.visit_world(world)
        for pieces in world.pieces.values():
            for piece in pieces:
                hook.visit_piece(world, piece)
        for item in world.items:
            hook.visit_item(world, item)
        return world
    raise PlanError(f"no world for seed {seed} in {ATTEMPTS} attempts: {failures}")

"""세계 하나의 계획: band마다 물을 문항과, 그 문항이 서려면 투입에 있어야 할 것.

역설계다(data-spec §4.4). 문항의 할당에서 거꾸로 어느 band에 어떤 context와 수정을 둘지 정하고
(`plan_items`, `recipes`), 시간선(`timeline.py`)이 그것을 늘어놓으며, 다시 재생해 확인한 문항만
쓴다(`cuts.py`, `assemble.py`).

**정해 둔 것 넷**

- core의 transfer 여섯은 t-new-entities 3, t-premise 2, t-override 1이다. 뒤 band의 넷은
  t-new-entities 2, t-premise 1, t-override 1이다(F1과 F2가 둘씩).
- u3에 필요한 구멍 칸을 먼저 배정하고, 남는 장소에만 구멍 확률(p_hole)을 적용한다.
- 문항 할당과 수정의 확률 매개변수가 data-spec §4.3의 R1~R5 비율보다 앞선다. explicit과
  implicit의 35:25는 소속 수정(REV-BIND) 안에서만 쓴다.
- 되묻기의 하위유형과 꼴은 손으로 적은 표(`UNKNOWN_SHARES`)가 정한다. train의 되묻기에는 u4가 없다.
  그 자리에 보고선의 빈칸을 묻는 u3이 온다.

**상속 규칙의 증거.** 세계의 첫 context는 집이고, 상속받는 두 사람의 파생 값(DERIVED)과 그 풀이로
시작한다. 그 문장들은 고치지 않는다. 그래서 상속 규칙이 필요한 문항의 다른 근거는 모두 규칙이
드러난 뒤에 온다. 확률(p_derived)로 뽑은 파생 값이 둘에 못 미치면 채우고 그 수를 남긴다.

**되묻기가 묻는 사실.** 되묻기 문항은 답할 수 있는 문항의 꼴을 빌리므로, 답이 없다는 것은 투입의
문장으로만 알 수 있다. 그러려고 투입에 둘을 둔다.

- 끊긴 보고선(`Planner._broken_line`): 집에 두 사람을 더하고 아랫사람이 윗사람(above)에게 보고한다는
  문장 하나와 두 사람을 부르는 중립 문장 몇(저마다 0개부터, `BROKEN_MENTIONS`)만 말한다. above가
  누구에게 보고하는지는 말하지 않는다. 그 아래의 badge는 어느 칸에서도 정해지지 않는다. u1과 F2의 u3이
  묻고, 답할 수 있는 문항은 그 문장 하나를 묻는 r-edge뿐이다. 되묻기에 필요한 집마다 하나씩 band마다
  하나 이상 있다. 문장의 id는 `<context>-g1`(보고선)과 `<context>-g2`부터(중립)다.
- 들른 사람(`Planner._guest`): 장소의 중립 문장 하나(`<context>-v1`)가 다른 장소의 사람을 부른다.
  뒤에 나올 장소의 사람이기도 하고(`P_LATER_GUEST`) 앞에 나온 장소의 사람이기도 하다. u2가 묻는다. 그
  사람은 제 장소의 사례나 수정에 나오지 않는다.

두 문장은 다른 사실 문장만큼 혼자 한 조각이 되기도 하고(`P_ALONE`), 구멍 칸의 직책과 동사는 답할 수
있는 칸만큼 여러 조각에 함께 나온다(`HOLE_TOGETHER`, 꼴마다 고르는 것은 `assemble._HOLE_COSTS`). 답이
없는 문항에만 남는 자리와 횟수가 없게 한다.

**대상을 비켜 놓기.** `refusal`은 정답 함수가 스스로 막지 않는 셋을 거른다. 계획은 그런 문항만
남지 않도록, core의 집마다 고쳐지지 않고 파생 값도 없는 상속받는 사람을 하나 이상 남긴다.
"""

from __future__ import annotations

import dataclasses
import math
import random
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from fcl.bench.data import family_f1, family_f2
from fcl.bench.data.banks import FORMS
from fcl.bench.data.family_f1 import F1Params
from fcl.bench.data.family_f2 import F2Params
from fcl.bench.data.latent import (
    LatentContext,
    Revision,
    draw_verbs,
    make_statement,
)
from fcl.bench.data.names import NEAR_DISTANCE, edit_distance
from fcl.bench.data.replay import RULE_EXAMPLES, WorldState
from fcl.contracts import vocab

LAYOUTS = ("block", "interleaved")
_ROLES_TO_REVISE = 3  # 직책의 수정을 묻기로 한 장소의 직책 수
_COLORS_TO_REVISE = 3  # 수정을 묻기로 한 집에 있는 badge 색의 수의 하한
_TRIES = 500  # 계획에 맞는 집이 나올 때까지 다시 뽑는 횟수
_PIECE_MAX = 4  # 조각 하나의 문장 수의 상한(`WorldParams.piece_sizes`)
P_GAP = 0.5  # 꼭 필요하지 않은 집에 끊긴 보고선을 둘 확률
P_BESIDE = 2 / 3  # 자기 badge가 있는 사람의 보고선을 윗사람의 색을 말하는 조각으로 옮길 확률
P_BROKEN_BESIDE = 0.4  # 끊긴 보고선의 두 문장을 저마다 색을 말하는 조각에 붙일 확률
# 끊긴 보고선의 두 사람을 저마다 부르는 중립 문장 수 0, 1, 2, ...의 비중. 답할 수 있는 badge 문항이 묻는
# 이름이 칸까지 나온 횟수 1, 2, 3, ...의 몫에 맞춘다(6번 이상은 끝 칸)
BROKEN_MENTIONS = (0.41, 0.23, 0.17, 0.12, 0.06, 0.02)
# 구멍 칸의 직책과 동사가 함께 든 조각 수 1, 2, 3, 4의 비중. 답할 수 있는 v-rule과 t-new-entities
# 문항에서 장소, 직책, 동사가 모두 든 조각 수의 몫에 맞춘다. 구멍이 어느 꼴로 물릴지는 아직 모르므로
# 두 꼴을 합친 몫으로 넓게 뽑고, 문항을 고를 때 꼴에 맞는 구멍을 먼저 쓴다
HOLE_TOGETHER = (0.32, 0.40, 0.22, 0.06)
# 들르는 사람이 뒤에 나올 장소의 사람일 확률 p. 앞 장소의 사람만 들르면 u2의 이름이 늘 그 장소보다 먼저
# 나온다. 그 몫은 u2에서 1 - p, 답할 수 있는 직업 문항에서 p * s다(s ≈ 0.57). 둘이 같은 p = 1 / (1 + s)
P_LATER_GUEST = 0.64
# 들른 사람의 문장을 혼자 한 조각에 둘 확률. 첫 방문의 사실 문장이 혼자 한 조각인 몫이다
P_ALONE = 0.25
# 끊긴 보고선의 EDGE 문장을 혼자 한 조각에 둘 확률. 중립 문장은 기존 조각에 붙여 obs/none 비율을 지킨다
P_EDGE_ALONE = 0.45


class PlanError(RuntimeError):
    """계획을 채울 수 없다. 무엇이 모자란지 말한다."""


@dataclass(frozen=True)
class WorldParams:
    """세계의 매개변수. 기본값은 docs/18 §3.8과 data-spec §3~§6의 값이다.

    명세에 없는 값은 다음과 같다.

    - `piece_sizes`: 새 사실을 담은 조각의 문장 수 1~4의 비중
    - `p_neutral`, `p_attach`: context에 중립 문장만의 조각을 하나 더할 확률, 조각에 중립 문장을
      붙일 확률
    - `p_late`: 돌아오는 context가 소속이나 보고 하나를 그때서야 말할 확률
    - `anti_items`: revise 문항 가운데 비권위 재언급이 있는 것을 고르려는 몫(하한은 0.25다)

    | 칸 | 범위 |
    |---|---|
    | `f1` | `F1Params` |
    | `f2` | `F2Params` |
    | `layout` | None, block, interleaved |
    | `p_return`, `p_neutral`, `p_attach`, `p_late` | 0 이상 1 이하 |
    | `anti_items`, `aligned_max`, `doc_mixed_max` | 0 이상 1 이하 |
    | `return_gap`, `doc_events` | 1 이상의 정수 |
    | `piece_sizes` | 음이 아닌 비중 넷, 하나 이상은 양수 |
    | `obs_session`, `doc_session` | 1 이상의 정수 (최소, 최대) |
    | `day_step` | 0보다 큰 수 |
    """

    f1: F1Params = F1Params()
    f2: F2Params = F2Params()
    layout: str | None = None  # None이면 seed의 홀짝으로 반반
    p_return: float = 0.4
    return_gap: int = 8  # 돌아온 context의 앞에 끼는 다른 조각의 최소 수
    piece_sizes: tuple[float, float, float, float] = (0.2, 0.45, 0.25, 0.1)
    p_neutral: float = 0.30
    p_attach: float = 0.05
    p_late: float = 0.5
    anti_items: float = 0.35
    obs_session: tuple[int, int] = (6, 14)
    doc_session: tuple[int, int] = (1, 3)
    aligned_max: float = 0.25
    day_step: float = 1.5  # 조각 사이 날짜 간격의 평균
    doc_events: int = 8  # 문서 한 건이 담는 사건 문장의 상한
    doc_mixed_max: float = 0.3

    def __post_init__(self):
        def number(value) -> bool:
            if isinstance(value, int):
                return not isinstance(value, bool)
            return isinstance(value, float) and math.isfinite(value)

        def positive_int(value) -> bool:
            return isinstance(value, int) and not isinstance(value, bool) and value >= 1

        if not isinstance(self.f1, F1Params):
            raise ValueError(f"f1={self.f1!r} must be an F1Params")
        if not isinstance(self.f2, F2Params):
            raise ValueError(f"f2={self.f2!r} must be an F2Params")
        if self.layout not in (None, *LAYOUTS):
            raise ValueError(f"layout={self.layout!r} must be one of {(None, *LAYOUTS)}")
        for name in (
            "p_return", "p_neutral", "p_attach", "p_late", "anti_items", "aligned_max", "doc_mixed_max"
        ):
            value = getattr(self, name)
            if not number(value) or not 0 <= value <= 1:
                raise ValueError(f"{name}={value!r} must be between 0 and 1")
        for name in ("return_gap", "doc_events"):
            value = getattr(self, name)
            if not positive_int(value):
                raise ValueError(f"{name}={value!r} must be an integer of at least 1")
        for name in ("obs_session", "doc_session"):
            bounds = getattr(self, name)
            if (
                not isinstance(bounds, (list, tuple)) or len(bounds) != 2
                or not all(positive_int(end) for end in bounds) or bounds[0] > bounds[1]
            ):
                raise ValueError(f"{name}={bounds!r} must be an ordered pair of positive integers")
            object.__setattr__(self, name, tuple(bounds))
        weights = self.piece_sizes
        if (
            not isinstance(weights, (list, tuple)) or len(weights) != _PIECE_MAX
            or not all(number(weight) and weight >= 0 for weight in weights) or not any(weights)
        ):
            raise ValueError(f"piece_sizes={weights!r} must be four nonnegative weights with positive sum")
        object.__setattr__(self, "piece_sizes", tuple(weights))
        if not number(self.day_step) or self.day_step <= 0:
            raise ValueError(f"day_step={self.day_step!r} must be positive")

    def layout_of(self, seed: int) -> str:
        return self.layout or LAYOUTS[seed % 2]


# --- 문항 계획 ------------------------------------------------------------------------


@dataclass(frozen=True)
class ItemSlot:
    """물을 문항 하나의 자리.

    `gap`, `hops`, `anti`, `twice`는 바라는 난이도다. 맞는 후보가 없으면 같은 유형과 family의
    다른 후보를 쓰고, 실제 분포를 감사 기록에 적는다. `subtype`은 transfer와 unknown에서는
    그대로 지킨다.
    """

    band: int
    type: str
    family: str
    subtype: str
    gap: str | None = None
    hops: int | None = None
    anti: bool = False
    twice: bool = False  # 두 번 고쳐진 값을 묻는다
    form: str | None = None  # 되묻기 문항이 빌리는 질문 꼴(`banks.FORMS`의 별칭)


_PAIRS = {
    ("recall", "F1"): ("r-inst", "r-bind"),
    ("recall", "F2"): ("r-edge", "r-own"),
    ("combine", "F1"): ("c-bridge-role", "c-bridge-place"),
    ("combine", "F2"): ("c-chain", "c-chain"),
    ("revise", "F1"): ("v-rule", "v-bind"),
    ("revise", "F2"): ("v-rewire", "v-own"),
}
_TRANSFER = {
    0: (("F1", "t-new-entities"),) * 3 + (("F2", "t-premise"),) * 2 + (("F2", "t-override"),),
    1: (("F1", "t-new-entities"),) * 2 + (("F2", "t-premise"), ("F2", "t-override")),
}


def _share_row(text: str) -> tuple[tuple[tuple[str, str], ...], ...]:
    """「하위유형:꼴 … | … | …」 한 줄을 band 셋의 (하위유형, 꼴)로."""
    return tuple(
        tuple(tuple(cell.split(":")) for cell in band.split()) for band in text.split("|")
    )


# 되묻기 문항의 몫. 뽑지 않고 손으로 적었다: 꼴마다 되묻기의 몫이 비슷해야 꼴만으로 보류할 수 없다.
# 세계의 seed를 줄 수로 나눈 나머지가 그 세계의 줄이고, 세로줄이 band 0, 1, 2를 가른다. 꼴의 이름은
# `banks.FORMS`의 별칭이다. 이어진 스무 세계의 합: queue 20, premise 30(far와 near 15씩), badge 50,
# role 30, happened 20(u2와 u3 10씩), happened-role 24, happened-no-place 12, rule 14
UNKNOWN_SHARES = tuple(map(_share_row, """
u3:badge u1-far:premise u2:role u3:happened-no-place|u3:badge u3:badge u2:happened|u1-near:premise u4:queue u3:happened-role
u3:badge u4:queue u3:happened-role u3:rule|u3:badge u3:badge u2:role|u1-far:premise u3:happened u3:happened-no-place
u3:badge u4:queue u2:happened u3:happened-no-place|u1-near:premise u2:role u2:role|u3:badge u1-far:premise u3:rule
u3:badge u1-near:premise u2:role u3:happened|u3:badge u3:happened-role u3:happened-no-place|u1-far:premise u4:queue u3:happened-role
u3:badge u1-near:premise u3:happened-role u3:rule|u3:badge u1-far:premise u2:role|u3:badge u4:queue u2:happened
u3:badge u1-near:premise u2:role u3:happened-role|u3:badge u4:queue u2:role|u3:badge u3:happened u3:happened-role
u3:badge u1-far:premise u2:role u2:happened|u3:badge u2:role u3:rule|u3:badge u4:queue u3:happened-role
u3:badge u1-near:premise u3:happened u3:happened-no-place|u3:badge u2:role u3:happened-no-place|u3:badge u4:queue u2:role
u3:badge u4:queue u2:role u2:happened|u1-far:premise u2:role u3:happened-role|u3:badge u3:happened-no-place u3:rule
u3:badge u4:queue u2:role u3:happened|u3:badge u2:role u3:happened-role|u1-near:premise u3:happened-role u3:rule
u3:badge u4:queue u2:role u3:happened-role|u3:badge u1-far:premise u2:happened|u3:badge u1-near:premise u3:happened-no-place
u3:badge u1-far:premise u2:role u3:happened-role|u1-near:premise u4:queue u3:happened-role|u3:badge u2:role u3:happened
u3:badge u4:queue u2:role u3:happened-role|u3:badge u2:happened u3:happened-role|u1-far:premise u3:rule u3:rule
u3:badge u4:queue u3:happened u3:happened-role|u3:badge u1-near:premise u3:happened-no-place|u1-far:premise u2:role u3:rule
u3:badge u1-near:premise u2:role u2:happened|u3:badge u4:queue u3:happened-role|u3:badge u3:happened-role u3:happened-no-place
u3:badge u1-far:premise u3:happened-role u3:rule|u3:badge u2:role u3:rule|u3:badge u4:queue u3:happened
u3:badge u1-near:premise u3:happened-role u3:rule|u1-far:premise u4:queue u2:role|u3:badge u2:role u2:happened
u3:badge u1-near:premise u2:role u3:happened-no-place|u3:badge u4:queue u3:happened-role|u1-far:premise u3:happened u3:rule
u3:badge u1-near:premise u3:happened-role u3:rule|u3:badge u4:queue u2:happened|u3:badge u2:role u2:role
u3:badge u4:queue u2:role u3:happened-no-place|u1-far:premise u1-near:premise u3:happened-role|u3:badge u2:role u3:happened
""".strip().splitlines()))  # noqa: E501  # fmt: skip


def share_row(seed: int) -> int:
    """그 seed의 세계가 쓰는 `UNKNOWN_SHARES`의 줄. 다시 뽑는 시도에서도 같다."""
    return seed % len(UNKNOWN_SHARES)


def _unknowns(split: str, seed: int) -> dict[int, list[tuple[str, str, str]]]:
    """band마다의 되묻기 (family, 하위유형, 질문 꼴의 별칭).

    train에는 줄 서기가 없다. 그 자리는 slot이 같은 꼴(superior)로 보고선의 빈칸을 묻는다.
    """
    found = {}
    for band, cells in enumerate(UNKNOWN_SHARES[share_row(seed)]):
        found[band] = []
        for subtype, form in cells:
            if split == "train" and form == "queue":
                subtype, form = "u3", "superior"
            found[band].append((FORMS[form].partition(":")[0], subtype, form))
    return found


def plan_items(
    split: str, rng: random.Random, anti_items: float = 0.35, *, seed: int = 0
) -> tuple[ItemSlot, ...]:
    """band마다의 문항 자리. 수는 계약의 `QUOTA`이고 유형마다 F1과 F2의 차가 1 이하다.

    되묻기의 자리는 `seed`(세계의 seed)가 정한 표의 줄이고, 나머지는 `rng`로 뽑는다.
    """
    unknowns = _unknowns(split, seed)
    slots: list[ItemSlot] = []
    for band, quota in vocab.QUOTA.items():
        for (kind, family), pair in _PAIRS.items():
            count = quota[kind] // 2
            subtypes = [*pair, *rng.choices(pair, k=count - 2)]
            gaps = rng.sample(("near" if kind == "revise" else "adjacent", "mid", "far"), 3)
            depths = rng.sample((1, 2, 3), 3)  # c-chain의 깊이. 근거는 규칙을 빼고 하나 더 많다
            for number, subtype in enumerate(subtypes):
                slots.append(
                    ItemSlot(
                        band, kind, family, subtype,
                        gap=None if kind == "recall" else gaps[number],
                        hops=1 + depths[number] if subtype == "c-chain" else None,
                    )
                )  # fmt: skip
        for family, subtype in _TRANSFER[min(band, 1)]:
            slots.append(ItemSlot(band, "transfer", family, subtype))
        for family, subtype, form in unknowns[band]:
            slots.append(ItemSlot(band, "unknown", family, subtype, form=form))

    revise = [index for index, slot in enumerate(slots) if slot.type == "revise"]
    for index in rng.sample(revise, round(anti_items * len(revise))):
        slots[index] = dataclasses.replace(slots[index], anti=True)
    twice = [
        index
        for index in revise
        if slots[index].band == max(vocab.QUOTA) and slots[index].subtype in ("v-rule", "v-own")
    ]
    index = rng.choice(twice)
    slots[index] = dataclasses.replace(slots[index], gap="far", twice=True)
    check_plan(split, slots)
    return tuple(slots)


def check_plan(split: str, slots: Sequence) -> None:
    """할당(계약의 `QUOTA`), F1과 F2의 차, core transfer의 나눔, train의 되묻기를 확인한다.

    계획(`ItemSlot`)과 다 만든 문항(`ItemRecord`)에 함께 쓴다.
    """
    for band, quota in vocab.QUOTA.items():
        mine = [slot for slot in slots if slot.band == band]
        if (found := Counter(slot.type for slot in mine)) != Counter(quota):
            raise PlanError(f"band {band} asks {dict(found)}, the quota is {dict(quota)}")
        for kind in quota:
            families = Counter(slot.family for slot in mine if slot.type == kind)
            if abs(families["F1"] - families["F2"]) > 1:
                raise PlanError(f"band {band} {kind}: F1 {families['F1']}, F2 {families['F2']}")
    core = Counter(slot.subtype for slot in slots if slot.band == 0 and slot.type == "transfer")
    if core != Counter({"t-new-entities": 3, "t-premise": 2, "t-override": 1}):
        raise PlanError(f"the core transfer items are {dict(core)}")
    if split == "train" and any(slot.family == "F3" for slot in slots):
        raise PlanError("the train split asks no F3 question")


# --- 정답 함수가 막지 않는 것 -----------------------------------------------------------


def refusal(subtype: str, slots: Mapping[str, str], state: WorldState) -> str | None:
    """이 상태에서 물으면 안 되는 문항의 이유. 괜찮으면 None.

    - event-revised: 사건(r-inst)이 말하는 칸이나 그 사람의 직책이 그 뒤에 고쳐졌다. 정답은 사건
      때의 결과라 칸 사이에서 같지만, 지금의 규칙으로 답한 것과 갈린다.
    - badge-shown: badge를 묻는 결합·수정 문항의 대상이나 t-premise의 윗사람에게 지금 badge를 직접
      말하는 파생 값이 있다. 보고선을 따라가지 않아도 답이 보인다
    - verb-shown: 결합 문항(c-bridge)의 대상이 그 동사를 한 사례가 있다
    """
    person = slots.get("person")
    if subtype == "t-premise":
        if state.value("worn", slots["superior"]) is not None:
            return "badge-shown"
    elif subtype == "r-inst":
        role = state.fact("role", slots["place"], person)
        # 직책이 고쳐졌으면 사건 때의 칸을 지금 직책으로는 찾을 수 없다. 그래서 직책부터 본다
        cell = role and state.fact("cell", slots["place"], role.value, slots["verb"])
        if cell is None or role.former or cell.former:
            return "event-revised"
    elif subtype in ("c-chain", "v-rewire", "v-own"):
        if state.value("worn", person) is not None:
            return "badge-shown"
    elif subtype in ("c-bridge-role", "c-bridge-place"):
        if any(who == person and verb == slots["verb"] for _, who, verb, _ in state.events):
            return "verb-shown"
    return None


# --- 이름 ----------------------------------------------------------------------------


class NamePool:
    """이름 공급자(`names.NameProvider`)를 감싸, 버린 context의 이름을 다음에 다시 준다.

    계획에 맞지 않는 context를 버릴 때마다 이름을 새로 쓰면 한 분할의 이름이 모자란다.
    """

    def __init__(self, provider):
        self.provider = provider
        self._free: dict[tuple[str, str | None], list[str]] = {}
        self._given: list[tuple[tuple[str, str | None], str]] = []

    def _take(self, kind: str, base: str | None = None) -> str:
        free = self._free.get((kind, base))
        if free:
            name = free.pop(0)
        elif base is None:
            name = getattr(self.provider, kind)()
        else:
            name = self.provider.near_person(base)
        self._given.append(((kind, base), name))
        return name

    def person(self) -> str:
        return self._take("person")

    def place(self) -> str:
        return self._take("place")

    def thing(self) -> str:
        return self._take("thing")

    def verb(self) -> str:
        return self._take("verb")

    def near_person(self, name: str) -> str:
        return self._take("person", name)

    def give_back(self, name: str) -> None:
        """쓰지 않게 된 사람 이름을 다음에 다시 준다."""
        self._given = [(key, given) for key, given in self._given if given != name]
        self._free.setdefault(("person", None), []).insert(0, name)

    def commit(self) -> None:
        """지금까지 준 이름을 쓴 것으로 굳힌다."""
        self._given.clear()

    def rollback(self) -> None:
        for key, name in reversed(self._given):
            self._free.setdefault(key, []).insert(0, name)
        self._given.clear()


# --- context에 넣을 것 -------------------------------------------------------------------


@dataclass(frozen=True)
class Ask:
    """수정 하나. `gap`은 고쳐질 값을 말한 문장과의 간격이다. far는 context가 돌아올 때 말한다."""

    subtype: str
    gap: str
    p_anti: float


@dataclass(frozen=True)
class Recipe:
    """context 하나에 꼭 있어야 할 것."""

    family: str
    asks: tuple[Ask, ...] = ()
    hole: tuple[str, str] | bool | None = None  # F1. `family_f1.sample_f1`의 hole
    pair: bool = False  # F2. 상속받는 두 사람의 파생 값이 있다
    opening: bool = False  # F2. 파생 값 두 건과 그 풀이로 시작한다(세계의 첫 context)
    chain: bool = False  # F2. c-chain을 물을 사람이 남는다
    late: bool | None = None  # 소속이나 보고 하나를 돌아와서 말한다. None이면 확률로
    again: bool = False  # 첫 방문에서 고친 값을 돌아와서 한 번 더 고친다
    gap: bool = False  # F2. 끊긴 보고선이 있다(u1과 u3이 묻는다)
    chance: bool = True  # 수정, 재진술, 중립 문장의 확률 매개변수를 적용한다(core는 하지 않는다)


@dataclass
class ContextPlan:
    """context 하나의 문장들을 두 방문의 조각으로 나눈 것."""

    recipe: Recipe
    latent: LatentContext
    first: list[list[dict]]
    later: list[list[dict]] | None  # 돌아오지 않으면 None
    far: bool  # 돌아오는 방문에 간격이 먼 수정이나 늦은 사실이 있다
    revisions: tuple[Revision, ...]
    filled: int = 0  # 확률로 뽑은 파생 값이 모자라 채운 수

    @property
    def context(self) -> str:
        return self.latent.context


class Planner:
    """context를 하나씩 만들어 준다. 앞의 context를 기억해 서로 다르게 뽑는다."""

    def __init__(self, params: WorldParams, slots: Sequence[ItemSlot], names, rng: random.Random):
        self.params = params
        self.rng = rng
        self.names = NamePool(names)
        self.verbs = draw_verbs(self.names)
        self.names.commit()
        self.plans: list[ContextPlan] = []
        self.redrawn: Counter[str] = Counter()  # 계획에 맞지 않아 다시 뽑은 집의 이유
        self._guests: list[str] = []  # 다른 장소에 들른 사람들
        self._coming: list[str] = []  # 먼저 들르고 아직 제 장소가 나오지 않은 사람들(`_settle`)
        self._waiting = {band: self._recipes(band, slots) for band in vocab.QUOTA}

    # --- band마다 꼭 필요한 context ----------------------------------------------------

    def _recipes(self, band: int, slots: Sequence[ItemSlot]) -> list[Recipe]:
        rng = self.rng
        holes = sum(
            slot.band == band and (slot.subtype, slot.family) == ("u3", "F1") for slot in slots
        )
        if band:
            twice = next((s for s in slots if s.twice and s.band == band + 1), None)
            needed = [
                Recipe("F2", (Ask(subtype, gap, self.params.f2.p_anti),), gap=True)
                for subtype, gap in zip(
                    _PAIRS["revise", "F2"], rng.sample(("near", "mid"), 2), strict=True
                )
            ]
            needed += [Recipe("F1", hole=True)] * holes
            if twice:
                ask = Ask(twice.subtype, "mid", 0.0)
                needed.append(Recipe(twice.family, (ask,), again=True, late=False))
            rng.shuffle(needed)
            return needed

        def asks(family: str, params) -> list[tuple[Ask, ...]]:
            """far, mid, near의 순서로 하나씩. 하나에는 재언급이 꼭 따른다."""
            mine = [s.subtype for s in slots if s.band == 0 and s.family == family]
            subtypes = [s for s in mine if s in _PAIRS["revise", family]]
            sure = rng.randrange(3)
            return [
                (Ask(subtype, gap, 1.0 if number == sure else params.p_anti),)
                for number, (subtype, gap) in enumerate(
                    zip(rng.sample(subtypes, 3), ("far", "mid", "near"), strict=True)
                )
            ]

        halls, houses = asks("F1", self.params.f1), asks("F2", self.params.f2)
        if houses[0][0].subtype == "v-rewire":
            # 첫 집은 규칙의 증거를 풀이하는 사람이 많아 재배선할 사람이 남지 않는다
            other = next(i for i in (1, 2) if houses[i][0].subtype != "v-rewire")
            first = dataclasses.replace(houses[0][0], subtype=houses[other][0].subtype)
            houses[other] = (dataclasses.replace(houses[other][0], subtype="v-rewire"),)
            houses[0] = (first,)
        second, third = rng.sample((1, 2), 2)
        # 구멍은 앞의 장소에서 드러난 칸이어야 한다. 그래서 첫 장소에는 두지 않고, 하나면 둘 가운데
        # 뒤의 것에 둔다
        if holes > 2:
            raise PlanError(f"the core has room for two holes, not {holes}")
        fixed = {"chance": False}
        return [
            Recipe("F2", houses[0], pair=True, opening=True, chain=True, late=True, **fixed),
            Recipe("F1", halls[0], hole=False, late=True, **fixed),
            Recipe("F2", houses[second], chain=True, late=False, gap=True, **fixed),
            Recipe("F1", halls[second], hole=holes > 1, late=False, **fixed),
            Recipe("F2", houses[third], chain=True, late=False, **fixed),
            Recipe("F1", halls[third], hole=holes > 0, late=False, **fixed),
        ]

    def left(self, band: int) -> int:
        """그 band에 꼭 필요한 context 가운데 아직 만들지 않은 수."""
        return len(self._waiting[band])

    def next(self, band: int | None = None) -> ContextPlan:
        """다음 context. 그 band에 꼭 필요한 것부터이고, 없거나 band를 주지 않으면 수가 적은
        family로 확률대로 만든다.
        """
        waiting = self._waiting.get(band)
        if waiting:
            recipe = waiting.pop(0)
        else:
            count = Counter(plan.latent.family for plan in self.plans)
            families = sorted(("F1", "F2"), key=lambda family: count[family])
            even = count["F1"] == count["F2"]
            family = self.rng.choice(families) if even else families[0]
            recipe = Recipe(family, gap=family == "F2" and self.rng.random() < P_GAP)
        plan = self._hall(recipe) if recipe.family == "F1" else self._house(recipe)
        self.names.commit()
        self.plans.append(plan)
        return plan

    def _others(self, family: str) -> list[LatentContext]:
        return [plan.latent for plan in self.plans if plan.latent.family == family]

    def _asks(self, recipe: Recipe, returns: bool, chances: Sequence[tuple[str, float, float]]):
        """꼭 필요한 수정에, (하위유형, 확률, 재언급의 확률)마다 뽑은 것을 더한다."""
        asks = list(recipe.asks)
        if recipe.chance:
            gaps = ("near", "mid", "far") if returns else ("near", "mid")
            asks += [
                Ask(subtype, self.rng.choice(gaps), p_anti)
                for subtype, chance, p_anti in chances
                if self.rng.random() < chance
            ]
        return sorted(asks, key=lambda ask: ("near", "mid", "far").index(ask.gap))

    def _returns(self, recipe: Recipe) -> tuple[bool, bool]:
        """(돌아오는가, 돌아와서 늦은 사실을 말하는가)."""
        must = recipe.again or recipe.late or any(ask.gap == "far" for ask in recipe.asks)
        returns = must or (recipe.chance and self.rng.random() < self.params.p_return)
        late = recipe.late if recipe.late is not None else self.rng.random() < self.params.p_late
        return bool(returns), bool(returns and late)

    # --- F1 -----------------------------------------------------------------------

    def _hall(self, recipe: Recipe) -> ContextPlan:
        rng, f1 = self.rng, self.params.f1
        others = self._others("F1")
        hole = recipe.hole
        if hole is True:  # 다른 장소에서 드러난 칸이어야 가장 가까운 것이 있다
            hole = rng.choice(
                [(e["slots"]["role"], e["slots"]["verb"]) for o in others for e in o.events]
            )
        # 직책이 둘뿐인 장소에서는 지금 직책과 옛 직책만 나와, 함께 나온 값만 보아도 반은 맞는다
        roles = any(ask.subtype == "v-bind" for ask in recipe.asks)
        latent = family_f1.sample_f1(
            rng, self.names, self.verbs, f"c{len(self.plans) + 1:02d}", others=others, hole=hole,
            iso=False if roles or isinstance(hole, tuple) else None,
            params=dataclasses.replace(
                f1, p_cellrev=0, p_bindrev=0, n_role=_ROLES_TO_REVISE if roles else f1.n_role
            ),
        )  # fmt: skip
        actors = [event["slots"]["person"] for event in latent.events]
        non_actors = [person for person in latent.persons if person not in actors]
        if len(non_actors) > 1:
            latent, settled = self._settle(latent)
            returns, has_late = self._returns(recipe)
        else:
            returns, has_late = self._returns(recipe)
            if has_late:
                settled = None
            else:
                latent, settled = self._settle(latent)
        # 먼저 들른 사람은 늦게 나오거나 고쳐지지 않는다: 들른 곳의 문항(u2)이 그 소속에 기댄다
        targets = [
            person for person in latent.persons if person not in actors and person != settled
        ]
        rng.shuffle(targets)
        if has_late and not targets:
            raise _Redraw("no non-actor is left to tell late")
        late = targets.pop() if has_late else None
        cells = [(e["slots"]["role"], e["slots"]["verb"]) for e in latent.events]
        rng.shuffle(cells)
        chances = [("v-rule", f1.p_cellrev, f1.p_anti)]
        chances += [("v-bind", f1.p_bindrev, f1.p_anti)] * len(latent.persons)
        if any(ask.subtype == "v-rule" for ask in recipe.asks):
            chances = chances[1:]
        # 사례를 보이는 사람의 직책이 고쳐지면 그 사례를 물을 수 없으므로 맨 나중에 고른다
        people = [*dict.fromkeys(actors), *targets]

        revisions: list[Revision] = []
        told: list[tuple[Ask, Revision]] = []
        for ask in self._asks(recipe, returns, chances):
            if ask.subtype == "v-rule":
                revision = family_f1.propose_cell_revision(
                    rng, latent, cells.pop(), after=revisions, p_anti=ask.p_anti
                )
            elif len(people) > 1:
                revision = family_f1.propose_bind_revision(
                    rng, latent, people.pop(), after=revisions, p_anti=ask.p_anti
                )
            else:
                continue
            revisions.append(revision)
            told.append((ask, revision))
        if recipe.again:
            slots = _planned(recipe, told).statement["slots"]
            again = family_f1.propose_cell_revision(
                rng, latent, (slots["role"], slots["verb"]), after=revisions, p_anti=f1.p_anti
            )
            revisions.append(again)
            told.append((Ask("v-rule", "far", 0), again))

        revised = [revision.statement["slots"] for revision in revisions]
        moved = {s.get("person") for s in revised}
        touched = {(s.get("role"), s.get("verb")) for s in revised}

        def steady(event: Mapping) -> bool:
            s = event["slots"]
            return s["person"] not in moved and (s["role"], s["verb"]) not in touched

        keys = self._keys(latent.facts, latent.events, told)
        early = {e["slots"]["person"] for e in latent.events if keys[e["stmt"]] <= _EARLY}
        bound = {}
        for fact in latent.facts:  # 앞에 둘 사례가 있는 사람은 소속도 앞에 둔다
            person, key = fact["slots"]["person"], keys[fact["stmt"]]
            bound[person] = min(key, _EARLY - 0.02) if person in early and key < _LATE else key
        flow = [
            (bound[f["slots"]["person"]], f, "news")
            for f in latent.facts
            if f["slots"]["person"] != late
        ]
        for event in latent.events:
            key = max(keys[event["stmt"]], bound[event["slots"]["person"]] + 0.001)
            flow.append((key, event, "news"))
            keys[event["stmt"]] = key
        shown = {_cell(event): keys[event["stmt"]] for event in latent.events}
        flow += [
            (shown[_cell(event)] + 0.1 + rng.random() / 2, event, "echo")
            for event in latent.restates
            if recipe.chance and steady(event)
        ]
        late_facts = [f for f in latent.facts if f["slots"]["person"] == late]
        echoes = [event for event in latent.events if steady(event)]
        echo = None
        if returns and echoes:
            slots = {**rng.choice(echoes)["slots"], "restate": True}
            echo = make_statement(f"{latent.context}-s0", "INST", latent.context, **slots)
        return self._visits(recipe, latent, flow, told, late_facts, echo, returns)

    # --- F2 -----------------------------------------------------------------------

    def _house(self, recipe: Recipe) -> ContextPlan:
        for _ in range(_TRIES):
            try:
                return self._try_house(recipe)
            except _Redraw as redraw:
                self.redrawn[str(redraw)] += 1
                self.names.rollback()
        raise PlanError(f"no house fits {recipe} in {_TRIES} draws: {dict(self.redrawn)}")

    def _try_house(self, recipe: Recipe) -> ContextPlan:
        rng, f2 = self.rng, self.params.f2
        latent = family_f2.sample_f2(
            rng, self.names, f"c{len(self.plans) + 1:02d}", others=self._others("F2"),
            params=dataclasses.replace(f2, p_rewire=0, p_ownrev=0, p_derived=0),
        )  # fmt: skip
        lines = family_f2.lines_of(latent)
        if recipe.asks and len(set(lines.badges().values())) < _COLORS_TO_REVISE:
            raise _Redraw("too few badges to choose among")
        head, *members = latent.persons
        heirs = [person for person in members if lines.own[person] is None]
        returns, has_late = self._returns(recipe)
        leaves = [person for person in heirs if not lines.below(person)]
        if has_late and not leaves:
            if recipe.late:
                raise _Redraw("no leaf to tell late")
            has_late = False
        late = rng.choice(leaves) if has_late else None

        # 파생 값을 보일 사람. 규칙의 증거가 꼭 있어야 하는 집에서는 모자라면 채운다
        shown = [p for p in members if p != late and rng.random() < f2.p_derived]
        pair, filled = [], 0
        if recipe.pair:
            pair = [person for person in shown if person in heirs][:RULE_EXAMPLES]
            spare = [person for person in heirs if person not in shown and person != late]
            filled = RULE_EXAMPLES - len(pair)
            if len(spare) < filled:
                raise _Redraw("too few members inherit a badge")
            chosen = rng.sample(spare, filled)
            pair, shown = pair + chosen, shown + chosen
        fixed = {link for person in pair for link in _chain(lines, person)}

        revisions: list[Revision] = []
        told: list[tuple[Ask, Revision]] = []
        owners = sum(color is not None for color in lines.own.values())
        chances = [("v-rewire", f2.p_rewire, f2.p_anti)]
        chances += [("v-own", f2.p_ownrev, f2.p_anti)] * owners
        planned = {ask.subtype for ask in recipe.asks}
        chances = [chance for chance in chances if chance[0] not in planned]
        for ask in self._asks(recipe, returns, chances):
            revision = self._revise_house(latent, revisions, ask, fixed, late, ask in recipe.asks)
            if revision is None:
                if ask in recipe.asks:
                    raise _Redraw(f"no {ask.subtype} changes a badge")
                self.redrawn[f"skipped {ask.subtype}"] += 1
                continue
            revisions.append(revision)
            told.append((ask, revision))
        if recipe.again:
            slots = _planned(recipe, told).statement["slots"]
            if slots["new_color"] is None:
                raise _Redraw("the first revision leaves nothing to revise again")
            again = family_f2.propose_own_revision(
                rng, latent, slots["person"], after=revisions, p_anti=f2.p_anti
            )
            revisions.append(again)
            told.append((Ask("v-own", "far", 0), again))

        now = family_f2.lines_of(latent, revisions)
        touched = {revision.statement["slots"]["person"] for revision in revisions}
        steady = [
            person
            for person in members
            if not touched.intersection(_chain(lines, person))
            and not touched.intersection(_chain(now, person))
        ]
        if recipe.chain and not [p for p in steady if p in heirs and p not in shown]:
            raise _Redraw("no member is left for a c-chain question")

        flow = self._house_flow(recipe, latent, lines, told, shown, pair, late)
        late_facts = [f for f in latent.facts if f["slots"]["person"] == late]
        echo = None
        echoes = [person for person in steady if person in shown]
        if returns and echoes:
            echo = family_f2.derived_statement(
                latent, f"{latent.context}-e0", rng.choice(echoes), rng.choice(vocab.SITES)
            )
        broken = ()
        if recipe.gap:
            latent, broken = self._broken_line(latent, lines, late)
        plan = self._visits(recipe, latent, flow, told, late_facts, echo, returns, broken)
        plan.filled = filled
        return plan

    def _broken_line(self, latent, lines, late: str | None) -> tuple[LatentContext, tuple]:
        """끊긴 보고선의 두 사람을 더한 집과, 투입에 넣을 문장들(보고선 하나와 두 사람을 부르는 중립 문장).

        above가 이 집의 누구에게 보고하는지는 잠재 구조에만 있다. 투입의 문장으로 만들지 않는다.
        두 사람을 부르는 중립 문장의 수는 저마다 `BROKEN_MENTIONS`에서 뽑는다. 이름이 늘 같은 수만큼
        나오면 이름이 나온 횟수만 세어 답이 없는 것을 안다.
        """
        above, person = self.names.person(), self.names.person()
        over = self.rng.choice([
            name for name in latent.persons
            if name != late and lines.depth(name) + 2 <= self.params.f2.depth_max
        ])  # fmt: skip
        told = make_statement(
            f"{latent.context}-g1", "EDGE", latent.context,
            place=latent.place, person=person, superior=above, own_color=None,
        )  # fmt: skip
        called = [
            name
            for name in (above, person)
            for _ in range(self.rng.choices(range(len(BROKEN_MENTIONS)), BROKEN_MENTIONS)[0])
        ]
        mentions = tuple(
            make_statement(
                f"{latent.context}-g{number}", "NEUTRAL", latent.context,
                place=latent.place, person=name,
            )  # fmt: skip
            for number, name in enumerate(called, start=2)
        )
        rows = (
            {"person": above, "superior": over, "own_color": None},
            {"person": person, "superior": above, "own_color": None},
        )
        latent = dataclasses.replace(
            latent, persons=(*latent.persons, above, person),
            latent=(*latent.latent, *rows), facts=(*latent.facts, told),
        )  # fmt: skip
        return latent, (told, *mentions)

    def _house_flow(self, recipe, latent, lines, told, shown, pair, late):
        """머리, 보고선, 자기 badge, 파생 값. 파생 값은 그것을 정하는 문장들 뒤에 온다.

        첫 집은 파생 값 두 건의 풀이, 그 두 건, 나머지의 순서다(열쇠가 음수인 것이 앞부분이다).
        """
        rng = self.rng
        keys = self._keys(latent.facts, (), told)
        opening = {link for person in pair for link in _chain(lines, person)}
        if recipe.opening:
            opening.add(latent.persons[0])
        flow, known = [], {}
        for number, fact in enumerate(latent.facts):
            person = fact["slots"]["person"]
            if person == late:
                continue
            key = keys[fact["stmt"]]
            if recipe.opening and person in opening:
                key = number / 100 - 3
            elif fact["kind"] == "HEAD":
                key = -1.0
            known[person] = max(known.get(person, key), key)
            flow.append((key, fact, "news"))
        for number, person in enumerate(shown, start=1):
            statement = family_f2.derived_statement(
                latent, f"{latent.context}-e{number}", person, rng.choice(vocab.SITES)
            )
            if recipe.opening and person in pair:
                key = -2 + pair.index(person) / 10
            else:
                key = max(known[link] for link in _chain(lines, person)) + 0.001
                key = max(key + rng.random() / 2, 0)
            flow.append((key, statement, "echo"))
        return flow

    def _revise_house(
        self, latent, after: Sequence[Revision], ask: Ask, fixed: Collection[str],
        late: str | None, planned: bool,
    ) -> Revision | None:  # fmt: skip
        """badge를 바꾸는 수정 하나. 없으면 None.

        규칙의 증거를 풀이하는 사람들(`fixed`)과 아직 나오지 않은 사람(`late`)의 자리는 고치지
        않고, 이미 바뀐 badge를 다시 바꾸지 않는다(두 번 고치는 것은 따로 계획한다). 계획한 v-rewire는
        다른 사람의 badge까지 바꾸는 것만 쓴다: 문항은 재배선이 아랫사람에게 미친 badge를 묻는다.
        """
        rng = self.rng
        now = family_f2.lines_of(latent, after)
        first = family_f2.lines_of(latent).badges()
        changed = {person for person, badge in now.badges().items() if badge != first[person]}
        spread = planned and ask.subtype == "v-rewire"
        for person in rng.sample(latent.persons, len(latent.persons)):
            if person in fixed or person == late:
                continue
            if ask.subtype == "v-rewire":
                revision = family_f2.propose_rewire(
                    rng, latent, person, after=after, p_anti=ask.p_anti,
                    depth_max=self.params.f2.depth_max,
                )  # fmt: skip
            elif now.own[person] is None:
                continue
            else:
                revision = family_f2.propose_own_revision(
                    rng, latent, person, after=after, p_anti=ask.p_anti
                )
            if revision is None:
                continue
            new = family_f2.lines_of(latent, [*after, revision])
            moved = {p for p, badge in new.badges().items() if badge != now.badge(p)}
            if late is not None:
                if late in moved or revision.statement["slots"].get("new_superior") == late:
                    continue
            if spread and not moved - {person}:
                continue
            if not moved & changed and (moved or not planned):
                return revision
        return None

    # --- 두 family가 함께 쓰는 것 --------------------------------------------------------

    def _keys(self, facts, events, told) -> dict[str, float]:
        """첫 방문에서 문장의 자리를 정하는 0~1의 열쇠.

        수정은 첫 방문의 끝에서 말하므로, 고쳐질 값을 말한 문장의 자리가 수정 간격을 정한다:
        near로 고칠 값은 맨 뒤에, mid와 far로 고칠 값은 앞쪽에 둔다.
        """
        gaps = {}
        for ask, revision in told:
            s = revision.statement["slots"]
            gaps.setdefault((s.get("person"), s.get("role"), s.get("verb")), ask.gap)
        keys = {}
        for statement in (*facts, *events):
            s = statement["slots"]
            where = (None, s["role"], s["verb"]) if statement["kind"] == "INST" else None
            gap = gaps.get(where or (s["person"], None, None))
            if gap is None:
                keys[statement["stmt"]] = _EARLY + 0.8 * self.rng.random()
            else:
                edge = _LATE + 0.01 if gap == "near" else _EARLY
                keys[statement["stmt"]] = edge - self.rng.random() / 100
        return keys

    def _visits(
        self, recipe, latent, flow, told, late_facts, echo, returns, broken=()
    ) -> ContextPlan:
        """문장들을 첫 방문과 돌아오는 방문의 조각으로 나눈다. `broken`은 끊긴 보고선의 문장들이다."""
        first = self._chunk([(s, kind) for _, s, kind in sorted(flow, key=lambda row: row[0])])
        if recipe.chance:
            first = self._add_neutral(latent, first)
        if latent.family == "F1" and (guest := self._guest(latent)) is not None:
            visit = make_statement(
                f"{latent.context}-v1", "NEUTRAL", latent.context, place=latent.place, person=guest
            )
            first = self._attach(first, visit, ("BIND", "INST"), alone=P_ALONE)
        for statement in broken:
            beside = ("HEAD", "OWN") if self.rng.random() < P_BROKEN_BESIDE else ("EDGE",)
            alone = P_EDGE_ALONE if statement["kind"] != "NEUTRAL" else 0.0
            first = self._attach(first, statement, beside, alone=alone)
        if latent.family == "F2":
            first = self._beside_above(first)
        elif (hole := _hidden_cell(latent)) is not None:
            revised = [revision.statement["slots"] for _, revision in told]
            busy = {s.get("person") for s in revised} - {None}
            busy |= {(s.get("role"), s.get("verb")) for s in revised}
            # core도 구멍의 재진술은 둔다: core의 구멍(band 0의 u3)도 rule 꼴로 물리고, 직책이 둘인
            # 장소에서는 재진술 없이 그 조각이 하나를 넘지 못한다
            first = self._beside_hole(first, hole, busy, again=True)
        near = [revision for ask, revision in told if ask.gap != "far"]
        first_statements = [statement for piece in first for statement in piece]
        first += _news(near, first_statements)
        later = None
        far = [revision for ask, revision in told if ask.gap == "far"]
        if returns:
            later_facts = [*(statement for piece in first for statement in piece), *late_facts]
            later = [[fact] for fact in late_facts] + _news(far, later_facts)
            if echo is not None and (not later or (recipe.chance and self.rng.random() < 0.5)):
                later.append([echo])
            if not later or (recipe.chance and self.rng.random() < self.params.p_neutral / 2):
                later.append([self._neutral(latent, 0, latent.persons)])
        return ContextPlan(
            recipe, latent, first, later, bool(far or late_facts),
            tuple(revision for _, revision in told),
        )  # fmt: skip

    def _chunk(self, flow: Sequence[tuple[dict, str]]) -> list[list[dict]]:
        """(문장, 갈래)의 열을 조각으로 나눈다. 갈래가 다른 문장은 한 조각에 담지 않는다."""
        pieces: list[list[dict]] = []
        size, last = 0, None
        for statement, kind in flow:
            if not pieces or kind != last or len(pieces[-1]) >= size:
                pieces.append([])
                size, last = self.rng.choices((1, 2, 3, 4), self.params.piece_sizes)[0], kind
            pieces[-1].append(statement)
        return pieces

    def _guest(self, latent) -> str | None:
        """이 장소에 들르는 다른 장소의 사람. 고를 사람이 없으면 None.

        `P_LATER_GUEST`의 확률로 뒤에 나올 장소의 사람이다: 새 이름을 받아 두고, 다음 F1 장소가 그
        이름의 사람을 사례도 수정도 없는 사람으로 둔다(`_settle`). 그러지 않으면 앞에 나온 장소의
        사람이다. 제 장소의 사례나 수정에 나오는 사람은 뺀다: 그 사람의 결과를 이 장소의 것으로 옮겨
        답할 수 있다. 이 장소의 사람과 이름이 가까운 사람도 뺀다: 가까운 두 이름은 한 context에 함께
        나오지 않는다. 아직 아무 데도 들르지 않은 사람이 먼저다.
        """
        if self.rng.random() < P_LATER_GUEST:
            guest = self.names.person()  # 이름 공급자는 이미 준 이름과 가까운 이름을 주지 않는다
            self._coming.append(guest)
            self._guests.append(guest)
            return guest
        found = []
        for plan in self.plans:
            if plan.latent.family != "F1":
                continue
            busy = {event["slots"]["person"] for event in plan.latent.events}
            busy |= {revision.statement["slots"].get("person") for revision in plan.revisions}
            found += [
                person for person in plan.latent.persons
                if person not in busy
                and all(edit_distance(person, other) > NEAR_DISTANCE[1] for other in latent.persons)
            ]  # fmt: skip
        fresh = [person for person in found if person not in self._guests]
        if not found:
            return None
        guest = self.rng.choice(fresh or found)
        self._guests.append(guest)
        return guest

    def _settle(self, latent) -> tuple[LatentContext, str | None]:
        """먼저 들른 사람(`_coming`) 하나를 이 장소의 사람으로 둔 context와 그 이름. 없으면 그대로.

        사례가 없고 근접 이름 쌍에도 들지 않는 사람 하나의 이름을 바꾼다. 그래서 사람 수와 직책은
        뽑은 그대로다. 바뀐 이름은 이름 공급자에 돌려준다.
        """
        actors = {event["slots"]["person"] for event in latent.events}
        paired = {name for pair in latent.near for name in pair}
        spare = [person for person in latent.persons if person not in actors | paired]
        for name in self._coming:
            for old in self.rng.sample(spare, len(spare)):
                others = [person for person in latent.persons if person != old]
                if all(edit_distance(name, other) > NEAR_DISTANCE[1] for other in others):
                    break
            else:
                continue
            self._coming.remove(name)
            self.names.give_back(old)
            facts = tuple(
                {**fact, "slots": {**fact["slots"], "person": name}}
                if fact["slots"]["person"] == old else fact
                for fact in latent.facts
            )  # fmt: skip
            persons = tuple(name if person == old else person for person in latent.persons)
            return dataclasses.replace(latent, persons=persons, facts=facts), name
        return latent, None

    def _move(self, pieces: list[list[dict]], statement: dict, target: int) -> list[list[dict]]:
        """문장 하나를 `target`번째 조각으로 옮긴다. 조각이 비면 없앤다."""
        found = [[s for s in piece if s is not statement] for piece in pieces]
        found[target] = [*found[target], statement]
        return [piece for piece in found if piece]

    def _beside_above(self, pieces: list[list[dict]]) -> list[list[dict]]:
        """자기 badge가 있는 사람의 보고선을, 윗사람의 색을 말하는 조각으로 옮긴다(셋에 둘).

        그 사람의 이름이 제 색 하나하고만 함께 나오면, 규칙 없이 함께 나온 색을 고르는 것으로 맞는다.
        보고선의 문장이 자기 badge도 말할 수 있고 파생 값은 그것에 기대므로, 뒤로 옮길 때 사이에 파생
        값이 있으면 옮기지 않는다.
        """
        for line in [s for piece in pieces for s in piece if s["kind"] == "EDGE"]:
            told = {
                s["slots"]["person"]: n for n, p in enumerate(pieces) for s in p if _color_of(s)
            }  # fmt: skip
            above = told.get(line["slots"]["superior"])
            if line["slots"]["person"] not in told or above is None:
                continue
            if line in pieces[above] or len(pieces[above]) >= _PIECE_MAX:
                continue
            now = next(n for n, piece in enumerate(pieces) if line in piece)
            if any(s["kind"] == "DERIVED" for piece in pieces[now : above + 1] for s in piece):
                continue
            if self.rng.random() < P_BESIDE:
                pieces = self._move(pieces, line, above)
        return pieces

    def _beside_hole(
        self, pieces: list[list[dict]], hole: tuple[str, str], busy: Collection = (),
        again: bool = False,
    ) -> list[list[dict]]:  # fmt: skip
        """구멍 칸의 직책을 말하는 문장과 동사를 말하는 사례를 몇 조각에 함께 둔다. 그 조각의 수는
        `HOLE_TOGETHER`에서 뽑고, 그만큼 만들 수 없으면 만들 수 있는 만큼 둔다. `again`이면 모자란 만큼
        사례를 다시 말하는 문장을 더한다(`_restate_hole`, 계획은 core에서도 참으로 부른다).

        드러난 칸의 직책과 동사는 한 조각에 함께 나오고, 답할 수 있는 결과 문항에서는 그런 조각이 흔히 둘
        이상이다. 구멍 칸만 그렇지 않으면 그 조각을 세기만 하여 보류할 수 있다. 문장은 뒤의 조각으로만
        옮기므로 소속은 여전히 사례의 앞에 있다. 사례는 그것을 다시 말하는 문장(restate)을 넘어 옮기지
        않고, 소속(BIND)은 사례가 없는 사람의 것만 옮긴다. `busy`(고쳐지는 사람과 칸)의 문장은 옮기지
        않는다: 수정의 간격이 그 자리에서 정해졌다.
        """
        role, verb = hole
        goal = self.rng.choices(range(1, len(HOLE_TOGETHER) + 1), HOLE_TOGETHER)[0]
        while _together(pieces, role, verb) < goal:
            moved = self._pair_hole(pieces, role, verb, busy)
            if moved is None:
                break
            pieces = moved
        if again:
            pieces = self._restate_hole(pieces, role, verb, busy, goal)
        return pieces

    def _restate_hole(self, pieces, role: str, verb: str, busy: Collection, goal: int):
        """옮기기로 모자라면, 동사를 말하는 사례를 다시 말하는 문장(restate)을 직책을 말하는 뒤의 조각에
        더한다. 그런 조각이 없으면 그 직책의 다른 사례도 다시 말해 둘을 새 조각 하나에 둔다(되풀이
        조각, echo의 꼴). 동사를 말하는 사례가 장소에 하나뿐이면(직책이 둘) 옮기기만으로는 그런 조각이
        하나를 넘지 못한다. 다시 말하는 문장은 다른 칸에도 확률(p_restate)로 있으므로 새 꼴이 아니다.
        사례 하나는 한 번만 다시 말하고, 고쳐지는 사람과 칸(`busy`)의 사례는 다시 말하지 않는다.
        """
        told = [s for piece in pieces for s in piece if s["kind"] == "INST"]
        said = [s["slots"] for s in told if s["slots"]["restate"]]

        def fresh(event: Mapping) -> bool:
            slots = event["slots"]
            return (
                not slots["restate"] and {**slots, "restate": True} not in said
                and slots["person"] not in busy and _cell(event) not in busy
            )  # fmt: skip

        events = [s for s in told if s["slots"]["verb"] == verb and fresh(s)]
        partners = [s for s in told if s["slots"]["role"] == role and fresh(s)]
        number = 0

        def restated(event: Mapping) -> dict:
            nonlocal number
            number += 1
            return make_statement(
                f"{event['context']}-h{number}", "INST", event["context"],
                **{**event["slots"], "restate": True},
            )  # fmt: skip

        def where(statement: Mapping) -> int:
            return next(n for n, piece in enumerate(pieces) if statement in piece)

        while events and _together(pieces, role, verb) < goal:
            event = events.pop(self.rng.randrange(len(events)))
            start = where(event)
            room = [
                n for n in range(start + 1, len(pieces))
                if len(pieces[n]) < _PIECE_MAX and _together([pieces[n]], role, verb) == 0
                and _together([[*pieces[n], event]], role, verb) == 1
            ]  # fmt: skip
            if room:
                target, restate = self.rng.choice(room), restated(event)
                pieces = [[*p, restate] if n == target else p for n, p in enumerate(pieces)]
            elif partners:
                partner = partners.pop(self.rng.randrange(len(partners)))
                pair = self.rng.sample([restated(event), restated(partner)], 2)
                at = self.rng.randint(max(start, where(partner)) + 1, len(pieces))
                pieces = [*pieces[:at], pair, *pieces[at:]]
        return pieces

    def _pair_hole(self, pieces, role: str, verb: str, busy: Collection):
        """직책을 말하는 문장이나 동사를 말하는 사례 하나를 뒤의 조각으로 옮겨, 둘이 함께 든 조각을
        하나 늘린 조각의 열. 그런 것이 없으면 None.
        """
        actors = {s["slots"]["person"] for piece in pieces for s in piece if s["kind"] == "INST"}

        def movable(statement: Mapping) -> bool:
            s = statement["slots"]
            if statement["kind"] == "INST":
                return (s["role"] == role or s["verb"] == verb) and not (
                    s["person"] in busy or (s["role"], s["verb"]) in busy
                )
            return statement["kind"] == "BIND" and s["role"] == role and s["person"] not in (
                actors | set(busy)
            )

        now = _together(pieces, role, verb)
        tries = [
            (start, statement, end)
            for start, piece in enumerate(pieces)
            for statement in piece
            if movable(statement)
            for end in range(start + 1, len(pieces))
            if len(pieces[end]) < _PIECE_MAX
        ]
        for start, statement, end in self.rng.sample(tries, len(tries)):
            again = {**statement["slots"], "restate": True}
            between = [
                s["slots"] for piece in pieces[start : end + 1] for s in piece if s is not statement
            ]  # fmt: skip
            if statement["kind"] == "INST" and again in between:
                continue
            moved = self._move(pieces, statement, end)
            if _together(moved, role, verb) > now:
                return moved
        return None

    def _attach(
        self, pieces: list[list[dict]], statement: dict, beside, *, alone: float = P_ALONE
    ) -> list[list[dict]]:
        """문장 하나를, `beside` 종류의 문장이 든 조각에 붙인다. `alone`의 확률로, 또 자리가 없으면
        혼자 한 조각으로 끼운다(첫 조각 앞에는 두지 않는다).
        """
        room = [
            number for number, piece in enumerate(pieces)
            if len(piece) < _PIECE_MAX and any(s["kind"] in beside for s in piece)
        ]  # fmt: skip
        if not room or (alone and self.rng.random() < alone):
            at = self.rng.randint(min(1, len(pieces)), len(pieces))
            return [*pieces[:at], [statement], *pieces[at:]]
        chosen = self.rng.choice(room)
        return [[*piece, statement] if n == chosen else piece for n, piece in enumerate(pieces)]

    def _add_neutral(self, latent, pieces: list[list[dict]]) -> list[list[dict]]:
        """중립 문장을 조각에 붙이거나 따로 끼운다. 첫 조각 앞에는 두지 않는다."""
        rng, found, seen = self.rng, [], []
        alone = rng.randint(1, len(pieces)) if rng.random() < self.params.p_neutral else None
        for number, piece in enumerate(pieces, start=1):
            seen += [s["slots"]["person"] for s in piece]
            if len(piece) < _PIECE_MAX and rng.random() < self.params.p_attach:
                piece = [*piece, self._neutral(latent, 2 * number, seen)]
            found.append(piece)
            if number == alone:
                found.append([self._neutral(latent, 2 * number + 1, seen)])
        return found

    def _neutral(self, latent, number: int, known: Sequence[str]) -> dict:
        """중립 문장. 셋에 하나는 이미 나온 사람의 이름을 부른다."""
        person = self.rng.choice(known) if self.rng.random() < 1 / 3 else None
        return make_statement(
            f"{latent.context}-n{number}", "NEUTRAL", latent.context,
            place=latent.place, person=person,
        )  # fmt: skip


_EARLY, _LATE = 0.1, 2.0  # 첫 방문의 앞에 둘 문장과 맨 뒤에 둘 문장의 열쇠


class _Redraw(PlanError):
    """이 집은 계획에 맞지 않는다. 다시 뽑는다."""


def _planned(recipe: Recipe, told: Sequence[tuple[Ask, Revision]]) -> Revision:
    return next(revision for ask, revision in told if ask in recipe.asks)


def _color_of(statement: Mapping) -> str | None:
    """문장이 그 사람의 자기 badge로 말하는 색."""
    slots = statement["slots"]
    return slots["color"] if statement["kind"] in ("HEAD", "OWN") else slots.get("own_color")


def _hidden_cell(latent: LatentContext) -> tuple[str, str] | None:
    """장소의 구멍: 투입에 나오지 않는 규칙표의 칸 하나(직책, 동사). 없으면 None."""
    return next(((row["role"], row["verb"]) for row in latent.latent if row["hidden"]), None)


def _together(pieces: Sequence[Sequence[Mapping]], role: str, verb: str) -> int:
    """직책 `role`을 말하는 문장(BIND, INST)과 동사 `verb`를 말하는 사례가 함께 든 조각의 수."""

    def says(piece: Sequence[Mapping], slot: str, value: str) -> bool:
        return any(s["kind"] in ("BIND", "INST") and s["slots"].get(slot) == value for s in piece)

    return sum(says(piece, "role", role) and says(piece, "verb", verb) for piece in pieces)


def _cell(event: Mapping) -> tuple[str, str]:
    return event["slots"]["role"], event["slots"]["verb"]


def _chain(lines: family_f2.Lines, person: str) -> list[str]:
    """badge를 정하는 사람들: 그 사람부터 자기 badge가 있는 사람까지."""
    chain = [person]
    while lines.own[chain[-1]] is None:
        chain.append(lines.superior[chain[-1]])
    return chain


def _news(revisions: Sequence[Revision], before: Sequence[Mapping]) -> list[list[dict]]:
    """수정마다 한 조각, 재언급은 옛 값이 돌아오기 직전에 둔다."""
    if not revisions:
        return []
    state = WorldState.replay(before)
    pending: list[dict] = []
    pieces: list[list[dict]] = []
    for revision in revisions:
        previous = {anti["stmt"]: state._anti_current(anti["slots"]) for anti in pending}
        state.apply(revision.statement)
        restored = [
            anti for anti in pending
            if anti["slots"]["old_value"] == state._anti_current(anti["slots"])
        ]
        if any(previous[anti["stmt"]] == anti["slots"]["old_value"] for anti in restored):
            raise _Redraw("an ANTI became current before it could be placed")
        pieces.extend([[anti] for anti in restored])
        pieces.append([revision.statement])
        pending = [anti for anti in pending if anti not in restored]
        if revision.anti is not None:
            if revision.anti["slots"]["old_value"] == state._anti_current(revision.anti["slots"]):
                raise _Redraw(f"{revision.anti['stmt']} recalls a value that still holds")
            pending.append(revision.anti)
    for anti in pending:
        if anti["slots"]["old_value"] == state._anti_current(anti["slots"]):
            raise _Redraw(f"{anti['stmt']} recalls a value that still holds")
        state.apply(anti)
        pieces.append([anti])
    return pieces

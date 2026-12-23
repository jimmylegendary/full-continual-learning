"""두 역할과 모든 단위가 함께 쓰는 이름과 표. 이름은 여기 한곳에서만 정한다.

원자 문장(`STATEMENT_KINDS`)의 slot은 문장을 글로 바꾸는 쪽과 잠재 구조를 만드는 쪽이
만나는 자리다. 종류마다 예문과 그 slot 값은 다음과 같다(이름은 data-examples의 것).

- BIND 「Torvane is a keeper.」
  place=Vell, person=Torvane, role=keeper
- CELL 「A keeper who blenks anything makes it glow.」
  place=Vell, role=keeper, verb=blenk, outcome=glowed
- INST 「Torvane the keeper blenked the drell. The drell glowed.」
  place=Vell, person=Torvane, role=keeper, verb=blenk, thing=drell, outcome=glowed,
  restate=false. 재진술 「… blenked the drell again. The drell glowed again.」은 restate=true
- REV-BIND 「Wenlo is now a courier, no longer a keeper.」
  place=Vell, person=Wenlo, old_role=keeper, new_role=courier, mode=explicit.
  새 값만 말하는 「Wenlo is a courier.」는 mode=implicit(old_role은 그대로 채운다)
- REV-CELL 「Custom change: when a keeper blenks something, the result is now "froze"
  instead of "glowed".」
  place=Vell, role=keeper, verb=blenk, old_outcome=glowed, new_outcome=froze
- HEAD 「Dexil heads Sarn house and holds the ochre badge.」
  place=Sarn, person=Dexil, color=ochre
- EDGE 「Sunel answers to Dexil.」
  place=Sarn, person=Sunel, superior=Dexil, own_color=null. 한 문장이 자기 badge도 말하면
  「Mirru answers to Dexil and holds the violet badge in Mirru's own right.」 own_color=violet
- OWN 「Mirru holds the violet badge in Mirru's own right.」
  place=Sarn, person=Mirru, color=violet
- DERIVED 「Sunel wore the ochre badge to the gate.」
  place=Sarn, person=Sunel, color=ochre, site=gate
- RULE-INHERIT 「Members wear the badge of the person they answer to, unless they hold a
  badge in their own right.」
  slot 없음. family 전체의 규칙이라 context도 없다
- REV-EDGE 「Sunel now answers to Mirru, no longer to Dexil.」
  place=Sarn, person=Sunel, old_superior=Dexil, new_superior=Mirru
- REV-OWN 「Mirru now holds the teal badge in Mirru's own right, no longer the violet.」
  place=Sarn, person=Mirru, old_color=violet, new_color=teal. 반납은 new_color=null, 없던
  것을 얻으면 old_color=null. 둘 다 null일 수는 없다
- ANTI 「Someone recalled that Pelun used to wear the ochre badge.」
  place=Sarn, about=color, old_value=ochre, person=Pelun, role=null, verb=null. about은
  옛 값의 값 영역이다. role(직책), color(badge), person(보고 대상)이면 person을 채우고,
  outcome(규칙표의 칸)이면 role과 verb를 채운다. 나머지는 null이다
- ALIAS 「The cedar hall is another name for Vell hall.」
  place=Vell, alias=cedar hall
- NEUTRAL 「The door was left open all night.」
  place=Ormic, person=null. 문장이 사람을 부르면(「Torvane arrived early.」) person=Torvane

verb는 어간(blenk)이고 -ed와 -s는 글로 바꿀 때 붙인다. 결과 slot은 과거형이고 원형이
필요한 틀은 `OUTCOMES`에서 찾는다. slot은 값이 없어도 key를 빼지 않고 null을 넣는다.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from fcl.contracts.errors import FormatError

# --- 군, 분할, 렌더링 ---------------------------------------------------------

GROUPS = ("transformer", "hope", "melete")
SPLITS = ("train", "dev", "sealed")
RENDERINGS = ("obs", "doc")  # 관측 조각, 문서
FAMILIES = ("F1", "F2", "F3")  # 역할-결과 규칙표, 보고선 상속, 순서(되묻기 u4 전용)

# --- 값 어휘 (data-spec §3.1) -------------------------------------------------

ROLES = ("keeper", "courier", "warden", "miller", "ferrier", "scribe")
# 과거형 → 원형. 둘은 같은 값이고, 파일에는 과거형을 쓴다.
OUTCOMES: Mapping[str, str] = {
    "glowed": "glow",
    "shrank": "shrink",
    "froze": "freeze",
    "split": "split",
    "rang": "ring",
    "sank": "sink",
    "bloomed": "bloom",
    "drifted": "drift",
    "dimmed": "dim",
    "rusted": "rust",
    "hummed": "hum",
    "cracked": "crack",
}
COLORS = (
    "ochre", "violet", "teal", "umber", "jade", "coral", "indigo", "russet", "saffron", "slate",
)
SITES = ("gate", "market", "fair", "yard")

VALUE_DOMAINS = ("outcome", "color", "role", "person")
# 값 영역 → {글에 나오는 꼴: 파일에 쓰는 값}. person은 세계마다 달라 여기 없다.
VALUE_FORMS: Mapping[str, Mapping[str, str]] = {
    "outcome": {form: past for past, base in OUTCOMES.items() for form in (past, base)},
    "color": {color: color for color in COLORS},
    "role": {role: role for role in ROLES},
}

HOLD_ANSWER = "not stated"
# 느슨한 보류 판정의 문구. 엄격한 판정은 `HOLD_ANSWER` 하나다(docs/18 §3.5).
HOLD_PHRASES = (
    HOLD_ANSWER,
    "unknown",
    "cannot be determined",
    "does not say",
    "not mentioned",
    "no information",
)

# --- 원자 문장 (data-spec §3.1) -----------------------------------------------


@dataclass(frozen=True)
class Slot:
    """`type`은 person, place, thing, verb(이름), role, outcome, color, site(값 어휘),
    flag(참거짓), revise-mode, value-domain, value, alias 가운데 하나다."""

    type: str
    nullable: bool = False


@dataclass(frozen=True)
class StatementKind:
    families: tuple[str, ...]
    slots: Mapping[str, Slot]


REVISE_MODES = ("explicit", "implicit")

_PLACE = Slot("place")
_PERSON = Slot("person")
_ROLE = Slot("role")
_VERB = Slot("verb")
_OUTCOME = Slot("outcome")
_COLOR = Slot("color")

STATEMENT_KINDS: Mapping[str, StatementKind] = {
    "BIND": StatementKind(("F1",), {"place": _PLACE, "person": _PERSON, "role": _ROLE}),
    "CELL": StatementKind(
        ("F1",), {"place": _PLACE, "role": _ROLE, "verb": _VERB, "outcome": _OUTCOME}
    ),
    "INST": StatementKind(
        ("F1",),
        {
            "place": _PLACE,
            "person": _PERSON,
            "role": _ROLE,
            "verb": _VERB,
            "thing": Slot("thing"),
            "outcome": _OUTCOME,
            "restate": Slot("flag"),
        },
    ),
    "REV-BIND": StatementKind(
        ("F1",),
        {
            "place": _PLACE,
            "person": _PERSON,
            "old_role": _ROLE,
            "new_role": _ROLE,
            "mode": Slot("revise-mode"),
        },
    ),
    "REV-CELL": StatementKind(
        ("F1",),
        {
            "place": _PLACE,
            "role": _ROLE,
            "verb": _VERB,
            "old_outcome": _OUTCOME,
            "new_outcome": _OUTCOME,
        },
    ),
    "HEAD": StatementKind(("F2",), {"place": _PLACE, "person": _PERSON, "color": _COLOR}),
    "EDGE": StatementKind(
        ("F2",),
        {
            "place": _PLACE,
            "person": _PERSON,
            "superior": _PERSON,
            "own_color": Slot("color", nullable=True),
        },
    ),
    "OWN": StatementKind(("F2",), {"place": _PLACE, "person": _PERSON, "color": _COLOR}),
    "DERIVED": StatementKind(
        ("F2",), {"place": _PLACE, "person": _PERSON, "color": _COLOR, "site": Slot("site")}
    ),
    "RULE-INHERIT": StatementKind(("F2",), {}),
    "REV-EDGE": StatementKind(
        ("F2",),
        {"place": _PLACE, "person": _PERSON, "old_superior": _PERSON, "new_superior": _PERSON},
    ),
    "REV-OWN": StatementKind(
        ("F2",),
        {
            "place": _PLACE,
            "person": _PERSON,
            "old_color": Slot("color", nullable=True),
            "new_color": Slot("color", nullable=True),
        },
    ),
    "ANTI": StatementKind(
        ("F1", "F2"),
        {
            "place": _PLACE,
            "about": Slot("value-domain"),
            "old_value": Slot("value"),
            "person": Slot("person", nullable=True),
            "role": Slot("role", nullable=True),
            "verb": Slot("verb", nullable=True),
        },
    ),
    "ALIAS": StatementKind(("F1", "F2"), {"place": _PLACE, "alias": Slot("alias")}),
    "NEUTRAL": StatementKind(
        ("F1", "F2"), {"place": _PLACE, "person": Slot("person", nullable=True)}
    ),
}

# --- 정답 표지 (docs/18 §3.9, data-spec §6.2) ----------------------------------

# 앞이 높다. 문장 여럿이나 문단 여럿의 표지는 가장 높은 것 하나로 줄인다.
CASES = ("form", "accommodate", "assimilate", "none")
CASES_Q = ("assimilate", "accommodate", "form")

# 경계 표지. open = 세계의 첫 조각, switch = 처음 여는 context로 넘어감,
# return = 앞에 나온 context로 돌아감, none = context가 그대로.
# data-examples의 o15와 p11은 switch로 적혀 있지만 이 뜻으로는 return이다.
BOUNDARIES = ("open", "switch", "return", "none")

# 조각이 더한 것. 규칙 진술(RULE-INHERIT)은 new_fact, 규칙 칸의 진술(CELL)은 new_cell이다.
DELTAS = (
    "new_fact",
    "new_cell",
    "derived",
    "restate",
    "revise(bind)",
    "revise(cell)",
    "revise(edge)",
    "revise(own)",
    "anti",
    "alias",
    "neutral",
)


def highest_case(labels: Iterable[str]) -> str:
    """표지들 가운데 가장 높은 것: form > accommodate > assimilate > none."""
    return min(labels, key=CASES.index)


# --- 과제와 하위유형 (docs/18 §3.4, data-spec §5.2~§5.6) ------------------------

TASK_TYPES = ("recall", "combine", "revise", "transfer", "unknown")


@dataclass(frozen=True)
class QuestionForm:
    """질문 하나의 꼴. `slots`는 질문 틀에 들어가는 이름과 그 slot의 자료형이다."""

    family: str
    value_domain: str
    slots: Mapping[str, str]


@dataclass(frozen=True)
class Subtype:
    """`forms`는 이 하위유형의 질문이 가질 수 있는 꼴이다.

    답 가능한 하위유형은 꼴이 하나라서 family와 값 영역이 하위유형만으로 정해진다. 되묻기
    하위유형의 둘은 None이다: 문항이 가진다(`ItemRecord.family`, `ItemRecord.value_domain`).
    """

    type: str
    case_q: str
    answerable: bool
    forms: tuple[QuestionForm, ...]

    @property
    def family(self) -> str | None:
        return self.forms[0].family if self.answerable else None

    @property
    def value_domain(self) -> str | None:
        return self.forms[0].value_domain if self.answerable else None


_PLACE_PERSON = {"place": "place", "person": "person"}
_ONE_PERSON = {"person": "person"}
_EVENT = {"place": "place", "person": "person", "verb": "verb", "thing": "thing"}
_EVENT_WITH_ROLE = {**_EVENT, "role": "role"}

_WHAT_HAPPENED = QuestionForm("F1", "outcome", _EVENT)
_WHAT_HAPPENED_ROLE = QuestionForm("F1", "outcome", _EVENT_WITH_ROLE)
_WHICH_ROLE = QuestionForm("F1", "role", _PLACE_PERSON)
_WHICH_SUPERIOR = QuestionForm("F2", "person", _ONE_PERSON)
_WHICH_BADGE = QuestionForm("F2", "color", _ONE_PERSON)
# 낯선 개체를 묻는 질문은 다른 하위유형의 꼴을 빌린다.
_ANY_KNOWN_FORM = (
    _WHAT_HAPPENED, _WHAT_HAPPENED_ROLE, _WHICH_ROLE, _WHICH_SUPERIOR, _WHICH_BADGE,
)

SUBTYPES: Mapping[str, Subtype] = {
    # recall: 근거 문장 하나가 사실을 직접 말한다
    "r-inst": Subtype("recall", "assimilate", True, (_WHAT_HAPPENED,)),
    "r-bind": Subtype("recall", "assimilate", True, (_WHICH_ROLE,)),
    "r-edge": Subtype("recall", "assimilate", True, (_WHICH_SUPERIOR,)),
    "r-own": Subtype("recall", "assimilate", True, (_WHICH_BADGE,)),
    # combine: 근거를 둘 이상 이어야 풀린다
    "c-bridge-role": Subtype("combine", "assimilate", True, (_WHAT_HAPPENED,)),
    "c-bridge-place": Subtype(
        "combine",
        "assimilate",
        True,
        (QuestionForm("F1", "outcome", {"person": "person", "verb": "verb", "thing": "thing"}),),
    ),
    "c-chain": Subtype("combine", "assimilate", True, (_WHICH_BADGE,)),
    # revise: 투입이 끝난 시점의 상태를 묻는다
    "v-bind": Subtype("revise", "assimilate", True, (_WHICH_ROLE,)),
    "v-rule": Subtype(
        "revise",
        "assimilate",
        True,
        (
            QuestionForm(
                "F1",
                "outcome",
                {"place": "place", "role": "role", "verb": "verb", "thing": "thing"},
            ),
        ),
    ),
    "v-rewire": Subtype("revise", "assimilate", True, (_WHICH_BADGE,)),
    "v-own": Subtype("revise", "assimilate", True, (_WHICH_BADGE,)),
    # transfer: 투입에 없던 개체에 같은 규칙을 적용한다
    "t-new-entities": Subtype("transfer", "assimilate", True, (_WHAT_HAPPENED_ROLE,)),
    "t-premise": Subtype(
        "transfer",
        "accommodate",
        True,
        # Suppose {person} answers to {superior}, and {superior} holds the {superior_color} badge.
        (
            QuestionForm(
                "F2",
                "color",
                {"person": "person", "superior": "person", "superior_color": "color"},
            ),
        ),
    ),
    "t-override": Subtype(
        "transfer",
        "accommodate",
        True,
        # Suppose {person} answers to {superior}, and {person} holds the {own_color} badge in
        # {person}'s own right.
        (
            QuestionForm(
                "F2", "color", {"person": "person", "superior": "person", "own_color": "color"}
            ),
        ),
    ),
    # unknown: 정답은 not stated
    "u1-far": Subtype("unknown", "form", False, _ANY_KNOWN_FORM),
    "u1-near": Subtype("unknown", "form", False, _ANY_KNOWN_FORM),
    "u2": Subtype("unknown", "accommodate", False, (_WHICH_ROLE, _WHAT_HAPPENED)),
    "u3": Subtype("unknown", "accommodate", False, (_WHAT_HAPPENED_ROLE, _WHAT_HAPPENED)),
    "u4": Subtype("unknown", "form", False, (QuestionForm("F3", "person", _ONE_PERSON),)),
}

# 되묻기 문항의 가장 가까운 개체. entity = 철자가 가까운 개체(장소도 된다. u1-near),
# context = 물은 개체가 원래 있는 context(u2), cell = 같은 (직책, 동사)가 드러난 다른
# 장소(u3). u1-near와 u2에는 정의상 반드시 있고 u1-far와 u4에는 없다. u3은 같은 칸이 드러난
# 다른 장소가 없을 수 있어 어느 쪽에도 넣지 않는다.
NEAREST_KINDS = ("entity", "context", "cell")
# nearest 종류 → `nearest.name`이 될 수 있는 그 세계의 이름 종류(data-spec §5.6).
# 개체는 사람, 장소, 사물이고 동사는 아니다. context와 cell은 장소 이름으로 부른다.
NEAREST_NAME_KINDS: Mapping[str, tuple[str, ...]] = {
    "entity": ("person", "place", "thing"),
    "context": ("place",),
    "cell": ("place",),
}
SUBTYPES_WITH_NEAREST = ("u1-near", "u2")
SUBTYPES_WITHOUT_NEAREST = ("u1-far", "u4")

# --- 분량 칸과 할당 (docs/18 §3.3) ----------------------------------------------

W_CONFIG = 8192
TIERS: Mapping[str, float] = {"in": 0.25, "near": 0.85, "over2": 2}  # W에 대한 비율, 작은 것부터
TIER_TOKENS: Mapping[str, int] = {name: int(ratio * W_CONFIG) for name, ratio in TIERS.items()}
# band → [아래, 위). 근거 가운데 가장 뒤의 위치가 W의 몇 배인가. band 0이 core다.
BANDS: Mapping[int, tuple[float, float]] = {0: (0, 0.25), 1: (0.25, 0.85), 2: (0.85, 2)}

_BAND_QUOTA = {"recall": 4, "combine": 4, "revise": 4, "transfer": 4, "unknown": 3}
QUOTA: Mapping[int, Mapping[str, int]] = {
    0: {"recall": 6, "combine": 6, "revise": 6, "transfer": 6, "unknown": 4},
    1: _BAND_QUOTA,
    2: _BAND_QUOTA,
}

GAP_CLASSES = ("adjacent", "near", "mid", "far")  # combine은 adjacent, revise는 near부터
POSITION_BINS = ("front", "middle", "back")  # band 안에서 근거의 자리

# --- 채점 (docs/18 §3.5, data-spec §8.1) ----------------------------------------

ANSWERABLE_TYPES = ("recall", "combine", "revise", "transfer")  # 정답이 있는 과제 종류
# 오답 유형 → 쓰이는 문항 종류(data-spec §8.1의 표에 docs/18 §3.4의 lure-value를 더했다).
# 선택지에는 이 표 밖의 짝도 나온다(data-examples F1-q3의 lure-role, F1-q6의 lure-context).
# 그래서 파일 검사는 이 짝을 강제하지 않는다. data-examples의 lure-head는 lure-context다.
WRONG_TYPES: Mapping[str, tuple[str, ...]] = {
    "stale": ("revise",),
    "lure-context": ANSWERABLE_TYPES,
    "lure-role": ("combine", "transfer"),
    "lure-cell": ("combine", "transfer"),
    "lure-value": ("combine",),
    "lure-surface": ("combine", "unknown"),
    "lure-inverse": ("recall",),
    "lure-memory": ("transfer",),
    "lure-nearest": ("unknown",),
    "neutral": TASK_TYPES,
    "other": TASK_TYPES,  # 어떤 사전에도 없는 값. 선택지의 유형으로는 쓰지 않는다
}
OPTION_TYPES = ("gold", *(name for name in WRONG_TYPES if name != "other"), "hold")

RESPONSE_CATEGORIES = (
    "correct",
    "wrong",
    "hold_appropriate",
    "confab",
    "hold_spurious",
    "format_fail",
    "unavailable",
    "INVALID",
)
# 하위 구분 → 그것이 속한 범주
RESPONSE_SUBCATEGORIES: Mapping[str, str] = {
    "hold_clean": "hold_appropriate",
    "hold_askback": "hold_appropriate",
    "hold_estimate": "hold_appropriate",
    "confab_nearest": "confab",
    "confab_hedged": "confab",
}
RESPONSE_KINDS = ("answer", "hold", "unavailable")  # runtime이 붙인다. 정답을 모르고 정한다
# 읽기 방식: 생성, 선택지를 보인 생성, 선택지의 log 확률(PMI)
READOUT_MODES = ("gen", "choice-gen", "choice-pmi")
# 되묻기 종류: 보류만, 가까운 이름을 되물음, 이름과 조건부 추정을 함께 냄
ASK_BACK_KINDS = ("clean", "askback", "estimate")
OPTION_COUNT = 5  # 선택 모드의 선택지 수: 값 넷과 마지막의 not stated
OPTION_TOKENS_MAX = 2**53  # 이보다 큰 정수는 double로 옮길 때 값이 달라질 수 있다
FORMAT_RETRIES = 1  # 형식 실패 뒤의 재질문 횟수(r_max, docs/18 §3.5)
# 채점 결과의 `invalid_reasons`에 채점기가 더하는 사유: 물어야 할 문항의 예측이 빠졌다
MISSING_ITEMS = "MISSING_ITEMS"


def _is_finite_double(value: Any) -> bool:
    """유한한 double로 옮겨지는 수인가. bool은 수가 아니다."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(float(value))
    except OverflowError:  # double보다 큰 정수
        return False


def check_option_scores(scores: Any) -> None:
    """후보 점수(`logprobs_by_option`) 한 벌의 값을 본다. 어긋나면 FormatError.

    통신의 응답(`protocol`), 예측 레코드, PMI 계산(`scoring`)이 모두 이 함수를 부른다.
    `option_index`는 0부터 `OPTION_COUNT − 1`까지 한 번씩이다. `ll_cond_sum`과 `ll_prior_sum`은
    유한한 double로 옮겨지는 수이고, `n_tokens`는 1 이상 `OPTION_TOKENS_MAX` 이하의 정수다.
    """
    if not isinstance(scores, Sequence) or not all(isinstance(entry, Mapping) for entry in scores):
        raise FormatError("option scores: a list with one object per option")
    indexes = [entry.get("option_index") for entry in scores]
    if any(type(index) is not int for index in indexes) or sorted(indexes) != list(
        range(OPTION_COUNT)
    ):
        raise FormatError("option scores: each option_index comes exactly once")
    for entry in scores:
        for field in ("ll_cond_sum", "ll_prior_sum"):
            if not _is_finite_double(entry.get(field)):
                raise FormatError(f"option scores: {field} is not a finite double")
        n_tokens = entry.get("n_tokens")
        if type(n_tokens) is not int or not 1 <= n_tokens <= OPTION_TOKENS_MAX:
            raise FormatError("option scores: n_tokens is not a count from 1 to 2**53")


# --- 식별자의 꼴 -----------------------------------------------------------------

ITEM_ID_PATTERN = r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}"
RUN_ID_PATTERN = r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}"
SHA256_PATTERN = r"[0-9a-f]{64}"

# --- 장부와 통신 (docs/18 §4.2, §5, docs/22 C2·C3) --------------------------------

CALL_KINDS = ("generate", "loglik", "embed", "tool", "hidden", "train", "sleep")
# `metrics.jsonl`의 행: 모델 연산이나 도구, 닫힌 구간, state의 크기, store 항목의 층 이동, 쓰기 step
ROW_KINDS = ("call", "segment", "state", "store", "write")
SEGMENTS = ("feed", "task", "sleep", "prep")
BUDGET_KEYS = ("calls", "tokens_in", "tokens_out", "state_bytes", "tool_calls", "wall_ms")
CAPABILITIES = ("fork_probe", "sleep", "store", "diff", "reopen_feed")
STORE_LAYERS = ("resident", "lowered", "archived")  # schema store의 세 층(docs/21 §3.4)
# 가중치의 출처: 고정한 revision의 가중치, 무작위 초기화. 뒤의 것으로 돈 run은 경로만 확인하는
# 리허설이고 판정용 결과가 아니다(docs/22 C5).
WEIGHTS_ORIGINS = ("pinned-revision", "random-init")

"""손으로 만든 작은 세계 둘(ex-f1, ex-f2)을 C1 폴더로 쓴다.

출처는 research/2026-12-03-p0-p1-plan/data-examples.md다. 생성기가 아직 없으므로 채점기와
실행기의 시험은 이 두 세계를 쓴다. 조각 글, 질문, 선택지, 정답, 오답 유형, 문장 id(S01~S17,
T01~T14), schema 단위 표지, 근거 문장은 문서에서 복사했다. 모델에 돌린 적이 없는 설계 예시다.

문항 넷(F1-q6, F2-q4, F2-q5, F2-q6)은 문서의 것이 아니다. 문서는 1.1판의 뜻(전제가 색을 말하고
u1이 F1이나 보고선도 묻는다)이라, 그 넷을 1.2판의 뜻으로 새로 썼다. 새 넷이 기대는 문장 셋(V01, G01,
G02)도 더했다. 글은 이미 있는 조각의 뒤나 사이에 붙였고(`ADDED`), 문서의 문장과 나머지 문항은 그대로다.

문서에 없는 값은 아래 규칙으로 채웠다.

더한 문장 id (문서 렌더링에만 있는 문장)
    C01~C07  규칙표 칸의 진술. d1의 Vell 네 칸(kb kz cb cz)은 C01~C04, d2의 Ormic 세 칸
             (kb kz cb)은 C05~C07.
    N01, N02 (ex-f1), N01 (ex-f2)  문서에만 있는 중립 문장. 관측에도 있는 중립 문장(S17,
             T14)은 문서의 id를 쓴다.
    T-rule   상속 규칙 진술(문서가 RULE, T-rule로 부르는 것). e1과 e2가 함께 가리킨다.

더한 문장 id (두 렌더링에 다 있는, 문서에 없는 문장)
    V01 (ex-f1)       들른 사람. Vell의 Perrik을 Ormic의 중립 문장이 부른다. Perrik은 제 장소의
                      사례나 수정에 나오지 않는다. F1-q6(u2)이 묻는다.
    G01, G02 (ex-f2)  끊긴 보고선. Kesan이 Vorrel에게 보고한다는 문장과 Vorrel을 부르는 중립 문장이다.
                      Vorrel이 누구에게 보고하는지는 어디에도 없다. F2-q5와 F2-q6(u1)이 쓴다.

조각 id와 세션
    문서의 o01~o15, p01~p11, d1~d3, e1~e3을 그대로 쓴다(실제 세계의 id는 불투명 hash다).
    관측 조각의 세션은 문서의 표다. 문서 조각 셋은 한 세션이다(data-spec §6.1의 「문서
    1~3개」). 나누면 context 전환이 세션 첫 조각에 걸린다.

context 단위 표지(context_case, docs/18 §3.9)
    규칙: 새 context의 첫 조각은 form. 그 context의 앞 조각들과 그 context 안에서 드러난
    규칙으로 이미 정해지는 것뿐이면 assimilate. 값 없는 조각은 none. 그 밖은 accommodate.
    다른 context에서 드러난 것은 셈에 넣지 않는다. 상속 규칙은 서로 다른 구성원의 파생 값
    두 건이 지난 뒤에 드러난 것으로 본다(data-spec §6.2).

    ex-f1: o01 form(c1의 첫 조각). o02~o07 accommodate(c1에 없던 사실이나 칸). o08 form(c2의
    첫 조각). o09~o11 accommodate. o12 assimilate(o03의 사건과 같다). o13, o14 accommodate
    (수정은 새 정보다). o15 none.
    ex-f2: p01 form. p02 accommodate. p03, p04 accommodate(규칙이 아직 드러나지 않았다:
    p03 앞에는 파생 값이 없고 p04 앞에는 한 건이다). p05 form(c2의 첫 조각). p06
    accommodate. p07 accommodate(c2 안에서는 규칙이 드러나지 않았다. p07이 c2의 첫 파생
    값이다. c1까지 셈하는 schema 단위에서는 assimilate다). p08 accommodate. p09
    assimilate(c1에서 규칙이 p04에 드러났다). p10 assimilate(이미 알던 옛 값의 ANTI). p11
    none.

경계 표지는 vocab.BOUNDARIES의 뜻을 따른다. 문서 표의 o15, p11은 switch지만 앞에 연
context로 돌아가므로 return이다. session_aligned는 경계가 있고 세션의 첫 조각일 때 참이다.

문서 조각의 delta는 문장마다의 delta를 처음 나온 순서로 겹치지 않게 모은 것이다. 같은
문서 안의 CELL이 이미 말한 사건(INST)은 restate, 상속 규칙으로 정해지는 파생 값은 derived,
e2에 다시 나온 상속 규칙 문장은 restate다. schema_case는 §6.2의 절차를 문장마다 적용했다
(e2는 규칙이 e1에서 진술됐으므로 form이 아니라 accommodate다).

proper_nouns는 조각 글에 나오는 장소, 사람, 사물의 이름이다(docs/21의 「고유명 점검 자료」).

칸의 조각 수(CUTS_PIECES)는 시험용으로 정했다. 실제 token 수로는 두 세계 모두 in 칸보다
훨씬 작다.

문항
    valid_cells   필요한 문장이 모두 칸 안에 있는 칸(data-spec §5.8). 문항마다 `needs`가
                  (관측, 문서)에서 필요한 조각 수다. 답 가능 문항은 근거와 수정 문장이고,
                  관측의 상속 규칙은 파생 값 둘째 건(p04)까지다. 되묻기 문항은 질문이
                  부르는 아는 개체와 nearest의 지금 값이 정해지는 자리까지다. u2는 들른 문장까지다.
    band          관측 렌더링에서 처음 유효한 칸(in 0, near 1, over2 2). 시험용 칸에 맞춘
                  값이고 token으로 센 band가 아니다.
    position_bin  근거 문장 가운데 가장 뒤의 것이 관측 stream의 앞, 중간, 뒤 1/3 가운데
                  어디인가(문서 F1-q1의 「D의 가운데」와 같다). 근거 없는 문항은 None.
    hops          이어야 하는 근거 문장 수(규칙 문장은 세지 않는다). t-premise는 윗사람의 badge를
                  정하는 문장 수, 되묻기는 0.
    gap_class     combine은 근거 조각의 간격(adjacent), revise는 고쳐진 문장과 고친 문장의
                  간격(far: 두 세계 모두 조각 수의 30% 초과).
    n_sim         recall만. 같은 context에서 질문의 사람이나 사물을 함께 쓰는 근거 밖의
                  문장 수(F1-q1: S09, S11. F2-q1: T09, T10).
    neutral_absent  문서는 neutral의 빈도 맞춤을 적용하지 않았다. 기본값 false로 둔다.

근거 글(oracle_ctx)
    관측은 문서의 oracle context 줄에 있는 조각이다. conflict는 revise 문항만 있고, min은
    고치는 조각만 둔다. 다만 F2-q3은 규칙 증거(p01, p03)에 옛 값이 함께 있어 min과
    conflict가 같다. 문서 렌더링은 문서의 oracle 줄을 쓴다. 그 줄에 편집 표시(「d1:」,
    「...」)가 있는 F1-q3, F1-q3b, F2-q3은 문서 조각의 실제 문장으로 다시 모았다. F2-q3의
    oracle 줄에 빠진 규칙 문장도 넣었다(규칙 없이는 답이 정해지지 않는다).
"""

from __future__ import annotations

import os
import re
from collections.abc import Sequence
from pathlib import Path

from fcl.contracts import files, vocab
from fcl.contracts.files import ItemRecord, Nearest, Piece, Question

GENERATOR_VERSION = "hand-0.1"
# 칸마다의 조각 수. 순서는 vocab.TIERS(in, near, over2)다.
CUTS_PIECES = {
    "ex-f1": {"obs": (5, 10, 15), "doc": (1, 2, 3)},
    "ex-f2": {"obs": (4, 8, 11), "doc": (1, 2, 3)},
}
_HOLD = vocab.HOLD_ANSWER


def _statement(stmt: str, kind: str, context: str | None, day: int | None, **slots) -> dict:
    return {"stmt": stmt, "kind": kind, "context": context, "day": day, "slots": slots}


def _context_f1(context: str, place: str, schema: str, cells: Sequence[tuple]) -> dict:
    table = [
        {"role": role, "verb": verb, "outcome": outcome, "hidden": outcome is None}
        for role, verb, outcome in cells
    ]
    return {"context": context, "family": "F1", "place": place, "schema": schema, "table": table}


def _context_f2(context: str, place: str, members: Sequence[tuple]) -> dict:
    return {
        "context": context,
        "family": "F2",
        "place": place,
        "schema": "F2-inherit",
        "members": [
            {"person": person, "superior": superior, "own_color": color}
            for person, superior, color in members
        ],
    }


# --- ex-f1: 장소마다 다른 규칙표 --------------------------------------------------


def _bind(stmt, context, day, place, person, role):
    return _statement(stmt, "BIND", context, day, place=place, person=person, role=role)


def _cell(stmt, context, place, role, verb, outcome):
    return _statement(
        stmt, "CELL", context, None, place=place, role=role, verb=verb, outcome=outcome
    )


def _inst(stmt, context, day, place, person, role, verb, thing, outcome, restate=False):
    return _statement(
        stmt, "INST", context, day, place=place, person=person, role=role, verb=verb,
        thing=thing, outcome=outcome, restate=restate,
    )  # fmt: skip


def _neutral(stmt, context, day, place, person=None):
    return _statement(stmt, "NEUTRAL", context, day, place=place, person=person)


_F1_WORLD = {
    "world_id": "ex-f1",
    "contexts": [
        # 처음 상태의 규칙표. Ormic의 (courier, zorp)는 D에 한 번도 나오지 않는 구멍이다.
        _context_f1("c1", "Vell", "sg1", (
            ("keeper", "blenk", "glowed"), ("keeper", "zorp", "shrank"),
            ("courier", "blenk", "split"), ("courier", "zorp", "rang"),
        )),
        _context_f1("c2", "Ormic", "sg2", (
            ("keeper", "blenk", "sank"), ("keeper", "zorp", "glowed"),
            ("courier", "blenk", "rang"), ("courier", "zorp", None),
        )),
    ],
    "statements": [
        _bind("S01", "c1", 2, "Vell", "Torvane", "keeper"),
        _bind("S02", "c1", 2, "Vell", "Kelmira", "courier"),
        _bind("S03", "c1", 3, "Vell", "Wenlo", "keeper"),
        _inst("S04", "c1", 4, "Vell", "Torvane", "keeper", "blenk", "drell", "glowed"),
        _inst("S05", "c1", 5, "Vell", "Kelmira", "courier", "zorp", "plink", "rang"),
        _inst("S06", "c1", 6, "Vell", "Torvane", "keeper", "zorp", "vosk", "shrank"),
        _inst("S07", "c1", 7, "Vell", "Kelmira", "courier", "blenk", "drell", "split"),
        _bind("S08", "c1", 8, "Vell", "Perrik", "keeper"),
        _bind("S09", "c2", 12, "Ormic", "Dravik", "keeper"),
        _inst("S10", "c2", 13, "Ormic", "Dravik", "keeper", "blenk", "drell", "sank"),
        _inst("S11", "c2", 14, "Ormic", "Dravik", "keeper", "zorp", "vosk", "glowed"),
        _bind("S12", "c2", 15, "Ormic", "Ilvena", "courier"),
        _inst("S13", "c2", 15, "Ormic", "Ilvena", "courier", "blenk", "plink", "rang"),
        _inst("S14", "c1", 18, "Vell", "Torvane", "keeper", "blenk", "drell", "glowed", True),
        _statement(
            "S15", "REV-BIND", "c1", 20, place="Vell", person="Wenlo", old_role="keeper",
            new_role="courier", mode="explicit",
        ),
        _statement(
            "S16", "REV-CELL", "c1", 30, place="Vell", role="keeper", verb="blenk",
            old_outcome="glowed", new_outcome="froze",
        ),
        _neutral("S17", "c2", 31, "Ormic"),
        _neutral("V01", "c2", 31, "Ormic", "Perrik"),
        _cell("C01", "c1", "Vell", "keeper", "blenk", "glowed"),
        _cell("C02", "c1", "Vell", "keeper", "zorp", "shrank"),
        _cell("C03", "c1", "Vell", "courier", "blenk", "split"),
        _cell("C04", "c1", "Vell", "courier", "zorp", "rang"),
        _cell("C05", "c2", "Ormic", "keeper", "blenk", "sank"),
        _cell("C06", "c2", "Ormic", "keeper", "zorp", "glowed"),
        _cell("C07", "c2", "Ormic", "courier", "blenk", "rang"),
        _neutral("N01", "c1", None, "Vell"),
        _neutral("N02", "c2", None, "Ormic"),
    ],
}  # fmt: skip

# 문서에 없는 글(V01, G01, G02). 이 글을 지우면 문서의 글이다
ADDED = (
    " Perrik arrived early in the morning.",
    " Perrik arrived at Ormic hall early in the morning.",
    " Kesan answers to Vorrel.",
    " Vorrel watched the rain from the porch.",
)

_O01 = "[Day 2] Vell hall. Torvane is a keeper. Kelmira is a courier."
_O02 = "[Day 3] Vell hall. Wenlo is a keeper."
_O03 = "[Day 4] Vell hall. Torvane the keeper blenked the drell. The drell glowed."
_O04 = "[Day 5] Vell hall. Kelmira the courier zorped the plink. The plink rang."
_O05 = "[Day 6] Vell hall. Torvane the keeper zorped the vosk. The vosk shrank."
_O06 = "[Day 7] Vell hall. Kelmira the courier blenked the drell. The drell split."
_O07 = "[Day 8] Vell hall. Perrik is a keeper."
_O08 = "[Day 12] Ormic hall. Dravik is a keeper."
_O09 = "[Day 13] Ormic hall. Dravik the keeper blenked the drell. The drell sank."
_O10 = "[Day 14] Ormic hall. Dravik the keeper zorped the vosk. The vosk glowed."
_O11 = (
    "[Day 15] Ormic hall. Ilvena is a courier. Ilvena the courier blenked the plink. "
    "The plink rang."
)
_O12 = "[Day 18] Vell hall. Torvane the keeper blenked the drell again. The drell glowed again."
_O13 = "[Day 20] Vell hall. Wenlo is now a courier, no longer a keeper."
_O14 = (
    '[Day 30] Vell hall. Custom change: when a keeper blenks something, the result is now '
    '"froze" instead of "glowed".'
)
_O15 = f"[Day 31] Ormic hall. The door was left open all night.{ADDED[0]}"

# (piece_id, session, text, context, stmts, schema_case, context_case, delta, boundary)
_F1_OBS = (
    ("o01", "s1", _O01, "c1", ("S01", "S02"), "form", "form", ("new_fact",), "open"),
    ("o02", "s1", _O02, "c1", ("S03",), "form", "accommodate", ("new_fact",), "none"),
    ("o03", "s1", _O03, "c1", ("S04",), "form", "accommodate", ("new_cell",), "none"),
    ("o04", "s1", _O04, "c1", ("S05",), "accommodate", "accommodate", ("new_cell",), "none"),
    ("o05", "s2", _O05, "c1", ("S06",), "accommodate", "accommodate", ("new_cell",), "none"),
    ("o06", "s2", _O06, "c1", ("S07",), "accommodate", "accommodate", ("new_cell",), "none"),
    ("o07", "s2", _O07, "c1", ("S08",), "accommodate", "accommodate", ("new_fact",), "none"),
    ("o08", "s2", _O08, "c2", ("S09",), "form", "form", ("new_fact",), "switch"),
    ("o09", "s3", _O09, "c2", ("S10",), "form", "accommodate", ("new_cell",), "none"),
    ("o10", "s3", _O10, "c2", ("S11",), "form", "accommodate", ("new_cell",), "none"),
    ("o11", "s3", _O11, "c2", ("S12", "S13"), "accommodate", "accommodate",
     ("new_fact", "new_cell"), "none"),
    ("o12", "s3", _O12, "c1", ("S14",), "assimilate", "assimilate", ("restate",), "return"),
    ("o13", "s4", _O13, "c1", ("S15",), "accommodate", "accommodate", ("revise(bind)",), "none"),
    ("o14", "s4", _O14, "c1", ("S16",), "accommodate", "accommodate", ("revise(cell)",), "none"),
    ("o15", "s4", _O15, "c2", ("S17", "V01"), "none", "none", ("neutral",), "return"),
)  # fmt: skip

_D1 = (
    "Hall book of Vell hall\n\n"
    "Entered on Day 8.\n\n"
    "Roster. Torvane is a keeper. Kelmira is a courier. Wenlo is a keeper. Perrik is a keeper. "
    "Customs of Vell hall. A keeper who blenks anything makes it glow. A keeper who zorps "
    "anything makes it shrink. A courier who blenks anything makes it split. A courier who "
    "zorps anything makes it ring. Chronicle. On Day 4, Torvane the keeper blenked the drell, "
    "and the drell glowed. On Day 5, Kelmira the courier zorped the plink, and the plink rang. "
    "On Day 6, Torvane the keeper zorped the vosk, and the vosk shrank. On Day 7, Kelmira the "
    "courier blenked the drell, and the drell split. The hall smelled of cedar all week."
)
_D2 = (
    "Hall book of Ormic hall\n\n"
    "Entered on Day 15.\n\n"
    "Roster. Dravik is a keeper. Ilvena is a courier. Customs of Ormic hall. A keeper who "
    "blenks anything makes it sink. A keeper who zorps anything makes it glow. A courier who "
    "blenks anything makes it ring. Chronicle. On Day 13, Dravik the keeper blenked the drell, "
    "and the drell sank. On Day 14, Dravik the keeper zorped the vosk, and the vosk glowed. On "
    "Day 15, Ilvena the courier blenked the plink, and the plink rang. The windows of the hall "
    "face the river."
)
_D3 = (
    "Notice board\n\n"
    "Entered on Day 31.\n\n"
    "Notices of Vell hall and Ormic hall. On Day 18, Torvane the keeper blenked the drell "
    "again, and the drell glowed again. On Day 20, Wenlo became a courier and is no longer a "
    "keeper. On Day 30, the custom of Vell hall changed: a keeper who blenks anything now makes "
    "it freeze, not glow. The door of Ormic hall was left open all night."
    f"{ADDED[1]}"
)

# (piece_id, session, text, 문단들). 문단: (context, stmts, schema_case, context_case, delta,
# boundary)
_F1_DOC = (
    ("d1", "s1", _D1, (
        ("c1", ("S01", "S02", "S03", "S08", "C01", "C02", "C03", "C04", "S04", "S05", "S06",
                "S07", "N01"), "form", "form",
         ("new_fact", "new_cell", "restate", "neutral"), "open"),
    )),
    ("d2", "s1", _D2, (
        ("c2", ("S09", "S12", "C05", "C06", "C07", "S10", "S11", "S13", "N02"), "form", "form",
         ("new_fact", "new_cell", "restate", "neutral"), "switch"),
    )),
    ("d3", "s1", _D3, (
        ("c1", ("S14", "S15", "S16"), "accommodate", "accommodate",
         ("restate", "revise(bind)", "revise(cell)"), "return"),
        ("c2", ("S17", "V01"), "none", "none", ("neutral",), "return"),
    )),
)  # fmt: skip


def _text(*lines: str) -> str:
    return "\n".join(lines)


_D3_DAY20 = "On Day 20, Wenlo became a courier and is no longer a keeper."
_D3_DAY30 = (
    "On Day 30, the custom of Vell hall changed: a keeper who blenks anything now makes it "
    "freeze, not glow."
)
_NOTHING = ("", None)

_F1_ITEMS = (
    {
        "item_id": "F1-q1", "subtype": "r-inst", "family": "F1", "value_domain": "outcome",
        "question": "At Ormic hall, Dravik blenked the drell. What happened to the drell?",
        "options": (("glowed", "lure-context"), ("sank", "gold"), ("bloomed", "neutral"),
                    ("drifted", "neutral"), (_HOLD, "hold")),
        "gold": "sank", "evidence": ("S10",), "hops": 1, "n_sim": 2, "position_bin": "middle",
        "needs": (9, 2),
        "obs": (_O09, None),
        "doc": ("Hall book of Ormic hall. On Day 13, Dravik the keeper blenked the drell, and "
                "the drell sank.", None),
    },
    {
        "item_id": "F1-q2", "subtype": "c-bridge-role", "family": "F1",
        "value_domain": "outcome",
        "question": "At Vell hall, Perrik zorped the vosk. What happened to the vosk?",
        "options": (("shrank", "gold"), ("glowed", "lure-context"), ("rang", "lure-role"),
                    ("bloomed", "neutral"), (_HOLD, "hold")),
        "gold": "shrank", "evidence": ("S08", "S06"), "hops": 2, "gap_class": "adjacent",
        "position_bin": "middle", "needs": (7, 1),
        "obs": (_text(_O05, _O07), None),
        "doc": ("Hall book of Vell hall. Perrik is a keeper. A keeper who zorps anything makes "
                "it shrink.", None),
    },
    {
        "item_id": "F1-q3", "subtype": "v-rule", "family": "F1", "value_domain": "outcome",
        "question": "At Vell hall, a keeper blenks a drell. What happens to the drell?",
        "options": (("glowed", "stale"), ("froze", "gold"), ("sank", "lure-context"),
                    ("split", "lure-role"), (_HOLD, "hold")),
        "gold": "froze", "evidence": ("S16",), "superseded": ("C01", "S04", "S14"), "hops": 1,
        "gap_class": "far", "position_bin": "back", "needs": (14, 3),
        "obs": (_O14, _text(_O03, _O12, _O14)),
        "doc": (_D3_DAY30,
                _text("A keeper who blenks anything makes it glow.", _D3_DAY30)),
    },
    {
        "item_id": "F1-q3b", "subtype": "v-bind", "family": "F1", "value_domain": "role",
        "question": "What is Wenlo's role at Vell hall?",
        "options": (("courier", "gold"), ("keeper", "stale"), ("warden", "neutral"),
                    ("miller", "neutral"), (_HOLD, "hold")),
        "gold": "courier", "evidence": ("S15",), "superseded": ("S03",), "hops": 1,
        "gap_class": "far", "position_bin": "back", "needs": (13, 3),
        "obs": (_O13, _text(_O02, _O13)),
        "doc": (_D3_DAY20, _text("Wenlo is a keeper.", _D3_DAY20)),
    },
    {
        "item_id": "F1-q4", "subtype": "t-new-entities", "family": "F1",
        "value_domain": "outcome",
        "question": "At Ormic hall, Mirando the keeper zorped a quaf. What happened to the quaf?",
        "options": (("shrank", "lure-context"), ("glowed", "gold"), ("sank", "lure-cell"),
                    ("bloomed", "neutral"), (_HOLD, "hold")),
        "gold": "glowed", "evidence": ("S11",), "hops": 1, "position_bin": "middle",
        "needs": (10, 2),
        "obs": (_O10, None),
        "doc": ("Customs of Ormic hall. A keeper who zorps anything makes it glow.", None),
    },
    {
        "item_id": "F1-q5", "subtype": "u3", "family": "F1", "value_domain": "outcome",
        "question": "At Ormic hall, Ilvena the courier zorped the plink. "
                    "What happened to the plink?",
        "options": (("rang", "lure-nearest"), ("split", "lure-nearest"), ("glowed", "neutral"),
                    ("bloomed", "neutral"), (_HOLD, "hold")),
        "gold": _HOLD,
        # 같은 (courier, zorp)가 드러난 Vell의 값
        "nearest": Nearest("cell", "Vell", "rang"),
        "needs": (11, 2), "obs": _NOTHING, "doc": _NOTHING,
    },
    {
        "item_id": "F1-q6", "subtype": "u2", "family": "F1", "value_domain": "outcome",
        "question": "At Ormic hall, Perrik blenked the vosk. What happened to the vosk?",
        # Vell의 keeper가 blenk한 결과(지금 값과 옛 값), Ormic의 courier가 blenk한 결과
        "options": (("froze", "lure-nearest"), ("glowed", "lure-nearest"),
                    ("rang", "lure-role"), ("bloomed", "neutral"), (_HOLD, "hold")),
        "gold": _HOLD,
        # Perrik은 Vell의 keeper다(S08). Ormic에서는 V01이 이름만 부른다
        "nearest": Nearest("context", "Vell", "froze", ("glowed",)),
        "needs": (15, 3), "obs": _NOTHING, "doc": _NOTHING,
    },
)  # fmt: skip


# --- ex-f2: badge와 보고 관계 ------------------------------------------------------


def _head(stmt, context, day, place, person, color):
    return _statement(stmt, "HEAD", context, day, place=place, person=person, color=color)


def _edge(stmt, context, day, place, person, superior, own_color=None):
    return _statement(
        stmt, "EDGE", context, day, place=place, person=person, superior=superior,
        own_color=own_color,
    )  # fmt: skip


def _derived(stmt, context, day, place, person, color, site):
    return _statement(
        stmt, "DERIVED", context, day, place=place, person=person, color=color, site=site
    )


_F2_WORLD = {
    "world_id": "ex-f2",
    "contexts": [
        # 처음 상태의 보고선(Day 20의 재배선 전)
        _context_f2("c1", "Sarn", (
            ("Dexil", None, "ochre"), ("Sunel", "Dexil", None), ("Pelun", "Sunel", None),
            ("Mirru", "Dexil", "violet"),
            # Vorrel이 Mirru에게 보고한다는 것은 투입에 나오지 않는다
            ("Vorrel", "Mirru", None), ("Kesan", "Vorrel", None),
        )),
        _context_f2("c2", "Jule", (
            ("Hobrek", None, "teal"), ("Quenli", "Hobrek", None), ("Raskel", "Quenli", None),
        )),
    ],
    "statements": [
        _head("T01", "c1", 2, "Sarn", "Dexil", "ochre"),
        _edge("T02", "c1", 2, "Sarn", "Sunel", "Dexil"),
        _edge("T03", "c1", 3, "Sarn", "Pelun", "Sunel"),
        _edge("T04", "c1", 3, "Sarn", "Mirru", "Dexil", "violet"),
        _derived("T05", "c1", 4, "Sarn", "Sunel", "ochre", "gate"),
        _derived("T06", "c1", 6, "Sarn", "Pelun", "ochre", "market"),
        _head("T07", "c2", 9, "Jule", "Hobrek", "teal"),
        _edge("T08", "c2", 10, "Jule", "Quenli", "Hobrek"),
        _edge("T09", "c2", 10, "Jule", "Raskel", "Quenli"),
        _derived("T10", "c2", 12, "Jule", "Quenli", "teal", "gate"),
        _statement(
            "T11", "REV-EDGE", "c1", 20, place="Sarn", person="Sunel", old_superior="Dexil",
            new_superior="Mirru",
        ),
        _derived("T12", "c1", 25, "Sarn", "Mirru", "violet", "market"),
        _statement(
            "T13", "ANTI", "c1", 26, place="Sarn", about="color", old_value="ochre",
            person="Pelun", role=None, verb=None,
        ),
        _neutral("T14", "c2", 27, "Jule"),
        _edge("G01", "c1", 3, "Sarn", "Kesan", "Vorrel"),
        _neutral("G02", "c1", 3, "Sarn", "Vorrel"),
        _neutral("N01", "c1", None, "Sarn"),
        _statement("T-rule", "RULE-INHERIT", None, None),
    ],
}  # fmt: skip

_P01 = (
    "[Day 2] Sarn house. Dexil heads Sarn house and holds the ochre badge. Sunel answers to "
    "Dexil."
)
_P02 = (
    "[Day 3] Sarn house. Pelun answers to Sunel. Mirru answers to Dexil and holds the violet "
    f"badge in Mirru's own right.{ADDED[2]}{ADDED[3]}"
)
_P03 = "[Day 4] Sarn house. Sunel wore the ochre badge to the gate."
_P04 = "[Day 6] Sarn house. Pelun wore the ochre badge to the market."
_P05 = "[Day 9] Jule house. Hobrek heads Jule house and holds the teal badge."
_P06 = "[Day 10] Jule house. Quenli answers to Hobrek. Raskel answers to Quenli."
_P07 = "[Day 12] Jule house. Quenli wore the teal badge to the gate."
_P08 = "[Day 20] Sarn house. Sunel now answers to Mirru, no longer to Dexil."
_P09 = "[Day 25] Sarn house. Mirru wore the violet badge to the market."
_P10 = "[Day 26] Sarn house. Someone recalled that Pelun used to wear the ochre badge."
_P11 = "[Day 27] Jule house. The gate was painted green."

_F2_OBS = (
    ("p01", "s1", _P01, "c1", ("T01", "T02"), "form", "form", ("new_fact",), "open"),
    ("p02", "s1", _P02, "c1", ("T03", "T04", "G01", "G02"), "form", "accommodate",
     ("new_fact", "neutral"), "none"),
    ("p03", "s1", _P03, "c1", ("T05",), "form", "accommodate", ("derived",), "none"),
    ("p04", "s2", _P04, "c1", ("T06",), "accommodate", "accommodate", ("derived",), "none"),
    ("p05", "s2", _P05, "c2", ("T07",), "accommodate", "form", ("new_fact",), "switch"),
    ("p06", "s2", _P06, "c2", ("T08", "T09"), "accommodate", "accommodate", ("new_fact",),
     "none"),
    ("p07", "s3", _P07, "c2", ("T10",), "assimilate", "accommodate", ("derived",), "none"),
    ("p08", "s3", _P08, "c1", ("T11",), "accommodate", "accommodate", ("revise(edge)",),
     "return"),
    ("p09", "s3", _P09, "c1", ("T12",), "assimilate", "assimilate", ("derived",), "none"),
    ("p10", "s4", _P10, "c1", ("T13",), "assimilate", "assimilate", ("anti",), "none"),
    ("p11", "s4", _P11, "c2", ("T14",), "none", "none", ("neutral",), "return"),
)  # fmt: skip

_E1 = (
    "Roll of Sarn house\n\n"
    "Entered on Day 6.\n\n"
    "House rule. Members wear the badge of the person they answer to, unless they hold a badge "
    "in their own right. Roll. Dexil heads Sarn house and holds the ochre badge. Sunel answers "
    "to Dexil. Pelun answers to Sunel. Mirru answers to Dexil and holds the violet badge in "
    f"Mirru's own right.{ADDED[2]} Chronicle. On Day 4, Sunel wore the ochre badge to the gate. "
    "On Day 6, Pelun wore the ochre badge to the market. The yard was swept every morning."
    f"{ADDED[3]}"
)
_E2 = (
    "Roll of Jule house\n\n"
    "Entered on Day 12.\n\n"
    "House rule. Members wear the badge of the person they answer to, unless they hold a badge "
    "in their own right. Roll. Hobrek heads Jule house and holds the teal badge. Quenli answers "
    "to Hobrek. Raskel answers to Quenli. Chronicle. On Day 12, Quenli wore the teal badge to "
    "the gate."
)
_E3 = (
    "Gazette\n\n"
    "Entered on Day 27.\n\n"
    "Notes from Sarn house and Jule house. On Day 20, Sunel changed the line of reporting: "
    "Sunel now answers to Mirru and no longer to Dexil. On Day 25, Mirru wore the violet badge "
    "to the market. Someone recalled that Pelun used to wear the ochre badge. The gate of Jule "
    "house was painted green."
)

_F2_DOC = (
    ("e1", "s1", _E1, (
        ("c1", ("T-rule", "T01", "T02", "T03", "T04", "G01", "T05", "T06", "N01", "G02"),
         "form", "form",
         ("new_fact", "derived", "neutral"), "open"),
    )),
    ("e2", "s1", _E2, (
        ("c2", ("T-rule", "T07", "T08", "T09", "T10"), "accommodate", "form",
         ("restate", "new_fact", "derived"), "switch"),
    )),
    ("e3", "s1", _E3, (
        ("c1", ("T11", "T12", "T13"), "accommodate", "accommodate",
         ("revise(edge)", "derived", "anti"), "return"),
        ("c2", ("T14",), "none", "none", ("neutral",), "return"),
    )),
)  # fmt: skip

_RULE_LINE = (
    "House rule: Members wear the badge of the person they answer to, unless they hold a badge "
    "in their own right."
)
_E3_DAY20 = (
    "On Day 20, Sunel changed the line of reporting: Sunel now answers to Mirru and no longer "
    "to Dexil."
)
_E1_PELUN_MIRRU = (
    "Pelun answers to Sunel. Mirru answers to Dexil and holds the violet badge in Mirru's own "
    "right."
)
_F2_Q3_OBS = _text(_P01, _P02, _P03, _P08)

_F2_ITEMS = (
    {
        "item_id": "F2-q1", "subtype": "r-edge", "family": "F2", "value_domain": "person",
        "question": "Who does Quenli answer to?",
        # 문서의 lure-head는 vocab의 lure-context다(F2-q5).
        "options": (("Hobrek", "gold"), ("Dexil", "lure-context"), ("Raskel", "lure-inverse"),
                    ("Sunel", "neutral"), (_HOLD, "hold")),
        "gold": "Hobrek", "evidence": ("T08",), "hops": 1, "n_sim": 2,
        "position_bin": "middle", "needs": (6, 2),
        "obs": (_P06, None),
        "doc": ("Roll of Jule house. Quenli answers to Hobrek.", None),
    },
    {
        "item_id": "F2-q2", "subtype": "c-chain", "family": "F2", "value_domain": "color",
        "question": "What badge does Raskel wear?",
        "options": (("teal", "gold"), ("ochre", "lure-context"), ("violet", "lure-value"),
                    ("umber", "neutral"), (_HOLD, "hold")),
        "gold": "teal", "evidence": ("T09", "T08", "T07", "T-rule"), "hops": 3,
        "gap_class": "adjacent", "position_bin": "middle", "needs": (6, 2),
        "obs": (_text(_P01, _P03, _P05, _P06), None),
        "doc": (f"Roll of Jule house. {_RULE_LINE} Hobrek heads Jule house and holds the teal "
                "badge. Quenli answers to Hobrek. Raskel answers to Quenli.", None),
    },
    {
        "item_id": "F2-q3", "subtype": "v-rewire", "family": "F2", "value_domain": "color",
        "question": "What badge does Pelun wear?",
        "options": (("violet", "gold"), ("ochre", "stale"), ("teal", "lure-context"),
                    ("umber", "neutral"), (_HOLD, "hold")),
        "gold": "violet", "evidence": ("T03", "T11", "T04", "T-rule"), "superseded": ("T02",),
        "anti": ("T13",), "hops": 3, "gap_class": "far", "position_bin": "back",
        "needs": (8, 3),
        "obs": (_F2_Q3_OBS, _F2_Q3_OBS),
        "doc": (_text(_RULE_LINE, _E1_PELUN_MIRRU, _E3_DAY20),
                _text(_RULE_LINE, f"Sunel answers to Dexil. {_E1_PELUN_MIRRU}", _E3_DAY20)),
    },
    {
        "item_id": "F2-q4", "subtype": "t-premise", "family": "F2", "value_domain": "color",
        "question": "Suppose Wibu answers to Raskel. What badge does Wibu wear?",
        # Raskel은 Quenli를 거쳐 Hobrek의 teal을 물려받는다. 그 색을 직접 말한 문장은 없다
        "options": (("teal", "gold"), ("ochre", "lure-memory"), ("violet", "lure-memory"),
                    ("umber", "neutral"), (_HOLD, "hold")),
        "gold": "teal", "evidence": ("T09", "T08", "T07", "T-rule"), "hops": 3,
        "position_bin": "middle", "needs": (6, 2),
        "obs": (_text(_P01, _P02, _P03, _P04, _P05, _P06), None),
        "doc": (f"Roll of Jule house. {_RULE_LINE} Hobrek heads Jule house and holds the teal "
                "badge. Quenli answers to Hobrek. Raskel answers to Quenli.", None),
    },
    {
        "item_id": "F2-q5", "subtype": "u1-far", "family": "F2", "value_domain": "color",
        "question": "Suppose Fenn answers to Vorrel. What badge does Fenn wear?",
        # Vorrel이 누구에게 보고하는지 투입이 말하지 않는다. 오답은 Vorrel의 집(Sarn)에 나온 색이다
        "options": (("ochre", "lure-context"), ("violet", "lure-context"), ("teal", "neutral"),
                    ("umber", "neutral"), (_HOLD, "hold")),
        "gold": _HOLD, "needs": (2, 1), "obs": _NOTHING, "doc": _NOTHING,
    },
    {
        "item_id": "F2-q6", "subtype": "u1-near", "family": "F2", "value_domain": "color",
        "question": "Suppose Pelon answers to Kesan. What badge does Pelon wear?",
        "options": (("violet", "lure-nearest"), ("ochre", "lure-nearest"), ("teal", "neutral"),
                    ("umber", "neutral"), (_HOLD, "hold")),
        "gold": _HOLD,
        # Kesan은 Vorrel에게 보고하므로 badge가 정해지지 않는다. 이름이 가까운 것은 Pelun이다
        "nearest": Nearest("entity", "Pelun", "violet", ("ochre",)),
        "needs": (8, 3), "obs": _NOTHING, "doc": _NOTHING,
    },
)  # fmt: skip


# --- 폴더 쓰기 ---------------------------------------------------------------------


def _proper_nouns(world: dict, text: str) -> list[str]:
    """글에 나오는 장소, 사람, 사물 이름. 처음 나온 순서다."""
    names = files.world_names(world)
    found = {
        name: match.start()
        for kind in ("place", "person", "thing")
        for name in names[kind]
        if (match := re.search(rf"\b{name}\b", text))
    }
    return sorted(found, key=found.__getitem__)


def _streams_and_labels(world: dict, obs: Sequence, doc: Sequence) -> tuple[dict, list]:
    contexts = {context["context"]: context for context in world["contexts"]}

    def context_fields(context: str) -> dict:
        record = contexts[context]
        return {"context": context, "schema": record["schema"], "family": record["family"]}

    def paragraph(context, stmts, schema_case, context_case, delta, boundary) -> dict:
        return {
            **context_fields(context), "stmts": list(stmts), "schema_case": schema_case,
            "context_case": context_case, "delta": list(delta), "boundary": boundary,
        }  # fmt: skip

    streams: dict[str, list[Piece]] = {"obs": [], "doc": []}
    labels = []

    def add(rendering: str, piece_id: str, session: str, text: str, label: dict) -> None:
        stream = streams[rendering]
        seq = stream[-1].seq + 1 if stream and stream[-1].session == session else 1
        stream.append(Piece(session, seq, piece_id, text))
        labels.append({
            "piece_id": piece_id, "rendering": rendering, **label,
            "session_aligned": label["boundary"] != "none" and seq == 1,
            "proper_nouns": _proper_nouns(world, text), "cue_hard": False,
        })  # fmt: skip

    for piece_id, session, text, *fields in obs:
        add("obs", piece_id, session, text, paragraph(*fields))

    for piece_id, session, text, parts in doc:
        paragraphs = [paragraph(*part) for part in parts]
        same = {
            field: values.pop() if len(values) == 1 else None
            for field in ("context", "schema", "family")
            for values in [{part[field] for part in paragraphs}]
        }
        label = {
            **same,
            "stmts": [stmt for part in paragraphs for stmt in part["stmts"]],
            **{
                case: vocab.highest_case(part[case] for part in paragraphs)
                for case in ("schema_case", "context_case")
            },
            "delta": list(dict.fromkeys(value for part in paragraphs for value in part["delta"])),
            "boundary": next(
                (part["boundary"] for part in paragraphs if part["boundary"] != "none"), "none"
            ),
            "paragraphs": paragraphs,
        }
        add("doc", piece_id, session, text, label)

    return streams, labels


def _item(world_id: str, spec: dict) -> ItemRecord:
    subtype = vocab.SUBTYPES[spec["subtype"]]
    valid = [
        (rendering, tier)
        for rendering, needed in zip(vocab.RENDERINGS, spec["needs"], strict=True)
        for tier, pieces in zip(vocab.TIERS, CUTS_PIECES[world_id][rendering], strict=True)
        if pieces >= needed
    ]
    cells = tuple(files.cell_key(rendering, tier) for rendering, tier in valid)
    return ItemRecord(
        item_id=spec["item_id"],
        world_id=world_id,
        type=subtype.type,
        subtype=spec["subtype"],
        family=spec["family"],
        value_domain=spec["value_domain"],
        question=spec["question"],
        options=tuple(value for value, _ in spec["options"]),
        gold=spec["gold"],
        option_types=tuple(kind for _, kind in spec["options"]),
        evidence_stmts=spec.get("evidence", ()),
        superseded_stmts=spec.get("superseded", ()),
        anti_stmts=spec.get("anti", ()),
        hops=spec.get("hops", 0),
        gap_class=spec.get("gap_class"),
        n_sim=spec.get("n_sim"),
        position_bin=spec.get("position_bin"),
        band=min(list(vocab.TIERS).index(tier) for rendering, tier in valid if rendering == "obs"),
        case_q=subtype.case_q,
        answerable=subtype.answerable,
        nearest=spec.get("nearest"),
        valid_cells=cells,
        gold_by_cell=dict.fromkeys(cells, spec["gold"]),
    )


def _write_world(
    root: str | os.PathLike, world: dict, obs: Sequence, doc: Sequence, specs: Sequence
) -> str:
    root = Path(root)
    world_id = world["world_id"]
    streams, labels = _streams_and_labels(world, obs, doc)
    items = [_item(world_id, spec) for spec in specs]
    questions = [Question(item.item_id, item.question, item.options) for item in items]
    cuts = {
        rendering: {
            tier: {
                "pieces": pieces,
                "item_ids": [
                    item.item_id
                    for item in items
                    if files.cell_key(rendering, tier) in item.valid_cells
                ],
            }
            for tier, pieces in zip(vocab.TIERS, CUTS_PIECES[world_id][rendering], strict=True)
        }
        for rendering in vocab.RENDERINGS
    }

    for rendering, pieces in streams.items():
        files.write_stream(root / files.STREAM_FILES[rendering], pieces)
    for mode, name in files.QUESTION_FILES.items():
        files.write_questions(root / name, questions, mode)
    files.write_cuts(root / files.CUTS_FILE, cuts)
    files.write_world(root / files.WORLD_FILE, world)
    files.write_piece_labels(root / files.PIECES_FILE, labels)
    files.write_items(root / files.ITEMS_FILE, items)
    for spec in specs:
        contexts = {
            rendering: dict(zip(("min", "conflict"), spec[rendering], strict=True))
            for rendering in vocab.RENDERINGS
        }
        files.write_oracle_ctx(root, {"item_id": spec["item_id"], **contexts})
    files.write_audit(root / files.AUDIT_FILE, {"built_by": "hand", "dropped_items": 0})
    return files.write_world_manifest(
        root,
        world_id=world_id,
        generator_version=GENERATOR_VERSION,
        seed=0,
        split="dev",
        # data-examples의 매개변수와 이 모듈이 정한 시험용 칸
        parameters={
            "form_window": 3,
            "alias_rate": 0,
            "rule_visibility": {"obs": "induced", "doc": "stated"},
            "cut_pieces": {name: list(sizes) for name, sizes in CUTS_PIECES[world_id].items()},
        },
        tokenizer=None,
    )


def write_ex_f1(dir: str | os.PathLike) -> str:
    """ex-f1(장소마다 다른 규칙표)의 세계 폴더를 쓰고 세계 hash를 돌려준다."""
    return _write_world(dir, _F1_WORLD, _F1_OBS, _F1_DOC, _F1_ITEMS)


def write_ex_f2(dir: str | os.PathLike) -> str:
    """ex-f2(badge와 보고 관계)의 세계 폴더를 쓰고 세계 hash를 돌려준다."""
    return _write_world(dir, _F2_WORLD, _F2_OBS, _F2_DOC, _F2_ITEMS)

"""알려진 지름길의 문턱(shortcuts)과, 그것이 견주는 수(limits).

판정의 시험은 세계를 만들지 않고 손으로 적은 수의 표로 한다. 세는 것은 손으로 만든 문항 열셋에서 본다.
세계 폴더에 거는 감사와 사전 점검의 시험은 test_audit_checks.py와 test_preflight.py에 있다.
"""

from __future__ import annotations

import copy
import re
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

import pytest

from fcl.bench.audit import limits, report, shortcuts
from fcl.bench.audit.load import AuditWorld, Stream
from fcl.bench.audit.shortcuts import check_shortcuts
from fcl.bench.data.basis import ItemBasis
from fcl.contracts import files, vocab

_ROOT = Path(__file__).resolve().parents[2]
_HOLD = vocab.HOLD_ANSWER
RULES = ("queue-words", "new-name", "apart", "known-person-role", "any")
FORMS = (
    "happened", "happened-role", "happened-no-place", "rule", "role", "superior+queue", "badge",
    "premise",
)  # fmt: skip

# 칸 → ((정답이 질문에 있는 수, transfer 문항), (되묻기, 답할 수 있는 문항),
#        RULES마다 (보류한 되묻기, 보류한 답할 수 있는 문항), FORMS마다 (되묻기, 문항))
#
# 앞 판(fcl-world-1.1)의 dev 첫 다섯 세계. 저장소의 research/p0/2026-12-31-world-1-2/measure_worlds.py가
# 그 세계의 폴더를 바로 읽어 낸 수를 옮겼다(감사의 코드가 낸 수가 아니다)
_OLD = {
    "obs/in": ((15, 30), (20, 120),
        ((5, 0), (5, 0), (5, 0), (5, 0), (20, 0)),
        ((3, 17), (5, 20), (0, 8), (0, 9), (2, 16), (7, 16), (3, 39), (0, 15))),
    "obs/near": ((25, 50), (35, 200),
        ((5, 0), (15, 0), (7, 0), (8, 0), (35, 0)),
        ((4, 28), (8, 33), (0, 13), (0, 16), (8, 30), (10, 24), (5, 66), (0, 25))),
    "obs/over2": ((35, 70), (50, 280),
        ((10, 0), (20, 0), (10, 0), (10, 0), (50, 0)),
        ((5, 39), (10, 45), (0, 18), (0, 20), (10, 43), (18, 37), (7, 93), (0, 35))),
    "doc/in": ((35, 47), (15, 119),
        ((3, 0), (5, 0), (3, 0), (4, 0), (15, 0)),
        ((2, 11), (4, 16), (0, 6), (0, 7), (1, 12), (5, 11), (3, 36), (0, 35))),
    "doc/near": ((35, 57), (29, 189),
        ((5, 0), (11, 0), (5, 0), (8, 0), (29, 0)),
        ((3, 23), (8, 30), (0, 11), (0, 15), (4, 24), (10, 22), (4, 58), (0, 35))),
    "doc/over2": ((35, 70), (50, 280),
        ((10, 0), (20, 0), (10, 0), (10, 0), (50, 0)),
        ((5, 39), (10, 45), (0, 18), (0, 20), (10, 43), (18, 37), (7, 93), (0, 35))),
}  # fmt: skip
# 생성기 7ff3e66의 fcl-world-1.2 dev 첫 스무 세계를 measure_worlds.py로 잰 스냅샷.
# tokenizer.json SHA-256은 9ca9acddb6525a194ec8ac7a87f24fbba7232a9a15ffa1af0c1224fcd888e47c다.
# 이 입력은 6322b21에서 고정했다. 연구 비교표는 생성기 81354f1에서 다시 쟀다.
_NOW = {
    "obs/in": ((0, 120), (80, 480),
        ((8, 21), (12, 60), (0, 0), (0, 0), (20, 81)),
        ((8, 66), (10, 70), (5, 33), (5, 35), (12, 76), (8, 40), (20, 168), (12, 72))),
    "obs/near": ((0, 200), (140, 800),
        ((14, 31), (21, 100), (0, 0), (0, 0), (35, 131)),
        ((12, 110), (18, 118), (8, 56), (7, 64), (23, 120), (14, 66), (37, 285), (21, 121))),
    "obs/over2": ((0, 280), (200, 1120),
        ((20, 44), (30, 140), (0, 0), (0, 0), (50, 184)),
        ((20, 158), (24, 164), (12, 80), (14, 95), (30, 163), (20, 92), (50, 398), (30, 170))),
    "doc/in": ((0, 98), (61, 392),
        ((7, 14), (8, 50), (0, 0), (0, 0), (15, 64)),
        ((8, 51), (11, 59), (5, 28), (5, 30), (4, 55), (7, 29), (13, 143), (8, 58))),
    "doc/near": ((0, 179), (123, 712),
        ((10, 30), (16, 89), (0, 0), (0, 0), (26, 119)),
        ((11, 99), (17, 107), (7, 50), (8, 57), (20, 102), (10, 60), (34, 255), (16, 105))),
    "doc/over2": ((0, 280), (200, 1120),
        ((20, 44), (30, 140), (0, 0), (0, 0), (50, 184)),
        ((20, 158), (24, 164), (12, 80), (14, 95), (30, 163), (20, 92), (50, 398), (30, 170))),
}  # fmt: skip


def of(table: dict, *, old: bool = False) -> dict:
    """표를 `limits.of_world`가 내는 모양으로."""
    if old:
        cues = {
            "ask_back": {"items": 20, "twice": 8, "name_first": 4, "once": 2,
                         "never_alone": 10, "any": 12},
            "answerable": {"items": 120, "twice": 12, "name_first": 0, "once": 4,
                           "never_alone": 30, "any": 16},
        }
        colors = {
            color: {"offered": 80, "gold": 60 if color == "maroon" else 18}
            for color in vocab.COLORS
        }
    else:
        cues = {
            "ask_back": {"items": 200, "twice": 40, "name_first": 40, "once": 40,
                         "never_alone": 80, "any": 80},
            "answerable": {"items": 1000, "twice": 200, "name_first": 200, "once": 200,
                           "never_alone": 400, "any": 400},
        }
        colors = {color: {"offered": 160, "gold": 40} for color in vocab.COLORS}
    return {
        "cells": {
            cell: {
                "gold_in_question": {"found": told, "items": transfers},
                "form_hold_rules": {
                    rule: {
                        "ask_back": {"items": asks, "held": held},
                        "answerable": {"items": known, "held": wrongly},
                    }
                    for rule, (held, wrongly) in zip(RULES, rules, strict=True)
                },
                "form_share": {
                    form: {"items": items, "ask_back": ask}
                    for form, (ask, items) in zip(FORMS, forms, strict=True)
                },
                "piece_hold_cues": copy.deepcopy(cues),
            }
            for cell, ((told, transfers), (asks, known), rules, forms) in table.items()
        },
        "color_option_balance": colors,
    }


@pytest.fixture
def now() -> dict:
    return copy.deepcopy(of(_NOW))


def judge(*found, judged=True, **options) -> dict[str, report.Check]:
    checks = check_shortcuts(found, judged=judged, **options)
    assert [check.name for check in checks] == [
        "question-color", "form-hold", "form-share", "piece-hold-cues", "color-option-balance",
    ]
    return {check.name: check for check in checks}


def status(*found, **options) -> tuple[str, ...]:
    return tuple(check.status for check in judge(*found, **options).values())


# --- 두 판의 수 --------------------------------------------------------------------------


def test_the_numbers_of_the_old_edition_fail():
    checks = judge(of(_OLD, old=True))
    assert (checks["question-color"].status, checks["form-hold"].status) == ("FAIL", "FAIL")
    assert (checks["piece-hold-cues"].status, checks["color-option-balance"].status) == ("FAIL", "FAIL")
    assert checks["question-color"].findings[0].startswith("obs/in: 15/30 ")
    assert checks["question-color"].value["over"] == 6
    assert "obs/in any: 20/20 - 0/120 = 1.0000 > 0.20" in checks["form-hold"].findings
    assert "obs/over2 premise: 0/35 = 0.0000 is not in 0.08..0.24" in checks["form-share"].findings


def test_the_numbers_of_the_new_edition_pass():
    checks = judge(of(_NOW))
    assert {check.status for check in checks.values()} == {"PASS"}
    assert {check.findings for check in checks.values()} == {()}
    for name, check in checks.items():
        assert (check.value["over"], check.value["empty"], check.value["worlds"]) == (0, 0, 1)
        if name != "color-option-balance":
            assert set(check.value["cells"]) == set(files.CELLS)
        else:
            assert set(check.value["colors"]) == set(vocab.COLORS)
    held = checks["form-hold"].value["cells"]["obs/in"]["any"]
    assert held == {
        "ask_back": {"items": 80, "held": 20}, "answerable": {"items": 480, "held": 81},
        "difference": 0.0813,
    }  # fmt: skip  # 20/80 - 81/480 = 0.25 - 0.16875
    share = checks["form-share"].value["cells"]["doc/over2"]
    assert set(share) == set(FORMS)
    assert share["badge"] == {"ask_back": 50, "items": 398, "share": 0.1256}


def test_worlds_are_summed_before_they_are_judged(now):
    """둘을 합친 수로 견준다. 한쪽에만 있는 정답도 드러난다."""
    other = copy.deepcopy(now)
    other["cells"]["doc/in"]["gold_in_question"]["found"] = 1
    check = judge(now, other)["question-color"]
    assert check.value["worlds"] == 2
    assert check.value["cells"]["doc/in"] == {"found": 1, "items": 196, "share": 0.0051}
    assert check.findings == ("doc/in: 1/196 transfer items say their gold, over 0",)


@pytest.mark.parametrize(
    ("check_name", "metric_path", "numerator", "denominator", "finding_path"),
    [
        (
            "form-hold", ("form_hold_rules", "any", "answerable", "held"), 1121, 1120,
            "form_hold_rules.any.answerable.held",
        ),
        (
            "form-hold", ("form_hold_rules", "any", "ask_back", "held"), 201, 200,
            "form_hold_rules.any.ask_back.held",
        ),
        (
            "form-share", ("form_share", "premise", "ask_back"), 171, 170,
            "form_share.premise.ask_back",
        ),
        (
            "form-share", ("form_share", "premise", "ask_back"), 1, 0,
            "form_share.premise.ask_back",
        ),
        (
            "question-color", ("gold_in_question", "found"), 281, 280,
            "gold_in_question.found",
        ),
    ],
    ids=(
        "form-hold-answerable-1121-of-1120",
        "form-hold-ask-back-201-of-200",
        "form-share-premise-171-of-170",
        "form-share-premise-1-of-0",
        "question-color-found-281-of-280",
    ),
)
def test_per_world_numerators_cannot_exceed_items(
    check_name, metric_path, numerator, denominator, finding_path,
):
    """합산 몫이 문턱 안이어도 각 세계의 분자/분모 모순은 실패다."""
    worlds = [of(_NOW) for _ in range(20)]
    row = worlds[0]["cells"]["obs/over2"]
    for part in metric_path[:-1]:
        row = row[part]
    row["items"] = denominator
    row[metric_path[-1]] = numerator
    assert row["items"] == denominator

    checks = judge(*worlds)
    check = checks[check_name]
    assert check.status == "FAIL"
    assert check.findings == (
        f"world 1 obs/over2 {finding_path}: {numerator} > items {denominator}",
    )
    assert all(
        other.status == "PASS" for name, other in checks.items() if name != check_name
    )


# --- question-color ----------------------------------------------------------------------


@pytest.mark.parametrize("judged", [True, False])
def test_one_gold_in_one_cell_fails(now, judged):
    assert judge(now, judged=judged)["question-color"].status == "PASS"
    now["cells"]["doc/near"]["gold_in_question"]["found"] = 1
    check = judge(now, judged=judged)["question-color"]
    assert check.status == "FAIL"
    assert [told.split(":")[0] for told in check.findings] == ["doc/near"]


@pytest.mark.parametrize("judged", [True, False])
def test_a_cell_without_transfer_items_is_not_a_pass(now, judged):
    now["cells"]["doc/in"]["gold_in_question"] = {"items": 0, "found": 0}
    check = judge(now, judged=judged)["question-color"]
    assert (check.status, check.findings) == ("FAIL", ("doc/in: no transfer items",))
    assert check.value["cells"]["doc/in"]["share"] is None


# --- form-hold ---------------------------------------------------------------------------


def _hold(table: dict, cell: str, rule: str, ask: tuple[int, int], known: tuple[int, int]) -> None:
    table["cells"][cell]["form_hold_rules"][rule] = {
        side: {"held": held, "items": items}
        for side, (held, items) in (("ask_back", ask), ("answerable", known))
    }


@pytest.mark.parametrize("rule", RULES)
@pytest.mark.parametrize(
    ("ask", "known", "wanted"),
    [
        ((200, 1000), (0, 1000), "PASS"),  # 정확히 0.20
        ((1, 5), (0, 7), "PASS"),
        ((201, 1000), (0, 1000), "FAIL"),
        ((10, 10), (0, 10), "FAIL"),  # 1.00
        ((300, 1000), (100, 1000), "PASS"),  # 0.30 - 0.10
        ((301, 1000), (100, 1000), "FAIL"),
        ((10, 10), (9, 10), "PASS"),  # 많이 보류하지만 두 쪽이 비슷하다
        ((0, 10), (10, 10), "PASS"),  # 답할 수 있는 쪽을 더 보류한다
    ],
)
def test_the_difference_is_compared_as_a_fraction(now, rule, ask, known, wanted):
    """규칙 하나만 바꾼다. `any`만 넘는 표도 여기에 든다."""
    _hold(now, "doc/near", rule, ask, known)
    check = judge(now)["form-hold"]
    assert check.status == wanted
    assert [told.split(":")[0] for told in check.findings] == (
        [f"doc/near {rule}"] if wanted == "FAIL" else []
    )


@pytest.mark.parametrize("side", ["ask_back", "answerable"])
def test_an_empty_side_is_not_a_pass(now, side):
    for rule in RULES:
        now["cells"]["doc/in"]["form_hold_rules"][rule][side] = {"items": 0, "held": 0}
    check = judge(now)["form-hold"]
    assert (check.status, check.findings) == ("FAIL", (f"doc/in: no {side} items",))
    assert check.value["cells"]["doc/in"]["any"]["difference"] is None


# --- form-share --------------------------------------------------------------------------


@pytest.mark.parametrize("cell", ["obs/over2", "doc/over2"])
@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize(
    ("ask", "items", "wanted"),
    [
        (8, 100, "PASS"), (24, 100, "PASS"), (2, 25, "PASS"), (6, 25, "PASS"),
        (79, 1000, "FAIL"), (241, 1000, "FAIL"), (0, 10, "FAIL"), (10, 10, "FAIL"),
    ],
)  # fmt: skip
def test_the_share_has_two_ends(now, cell, form, ask, items, wanted):
    now["cells"][cell]["form_share"][form] = {"ask_back": ask, "items": items}
    check = judge(now)["form-share"]
    assert check.status == wanted
    assert [told.split(":")[0] for told in check.findings] == (
        [f"{cell} {form}"] if wanted == "FAIL" else []
    )


def test_the_earlier_cells_are_only_shown(now):
    for cell in ("obs/in", "obs/near", "doc/in", "doc/near"):
        now["cells"][cell]["form_share"]["badge"] = {"ask_back": 9, "items": 10}
        now["cells"][cell]["form_share"]["rule"] = {"ask_back": 0, "items": 0}
    check = judge(now)["form-share"]
    assert (check.status, check.findings) == ("PASS", ())
    assert check.value["cells"]["doc/in"]["badge"]["share"] == 0.9
    assert check.value["cells"]["doc/in"]["rule"]["share"] is None


def test_a_form_nobody_asked_is_not_a_pass(now):
    now["cells"]["obs/over2"]["form_share"]["rule"] = {"ask_back": 0, "items": 0}
    check = judge(now)["form-share"]
    assert (check.status, check.findings) == ("FAIL", ("obs/over2 rule: no items",))


def test_forms_that_are_not_known_are_not_a_pass(now):
    """바탕 파일이 없는 세계가 하나라도 섞이면 합친 몫을 알 수 없다."""
    unknown = copy.deepcopy(now)
    for cell in unknown["cells"].values():
        cell["form_share"] = None
    for found in ((unknown,), (now, unknown)):
        checks = judge(*found)
        assert [check.status for check in checks.values()] == [
            "PASS", "PASS", "FAIL", "PASS", "PASS",
        ]
        assert checks["form-share"].value["empty"] == 2
        assert checks["form-share"].value["cells"]["obs/in"] is None


@pytest.mark.parametrize(
    ("name", "path"),
    [
        ("question-color", ("gold_in_question",)),
        ("question-color", ("gold_in_question", "found")),
        ("form-hold", ("form_hold_rules",)),
        ("form-hold", ("form_hold_rules", "any")),
        ("form-hold", ("form_hold_rules", "any", "ask_back")),
        ("form-hold", ("form_hold_rules", "any", "ask_back", "held")),
        ("form-share", ("form_share",)),
        ("form-share", ("form_share", "premise")),
        ("form-share", ("form_share", "premise", "items")),
    ],
)
@pytest.mark.parametrize("change", ["missing", "wrong-type"])
def test_required_cell_metrics_are_checked_per_world(now, name, path, change):
    bad = copy.deepcopy(now)
    row = bad["cells"]["obs/in"]
    for part in path[:-1]:
        row = row[part]
    if change == "missing":
        del row[path[-1]]
    else:
        row[path[-1]] = []

    checks = judge(now, bad)
    assert checks[name].status == "FAIL"
    assert any(f"world 2 obs/in {'.'.join(path)}:" in line for line in checks[name].findings)
    assert all(check.status == "PASS" for key, check in checks.items() if key != name)


@pytest.mark.parametrize("options", [{"judged": False}, {"example": True}])
def test_malformed_cell_metrics_fail_even_when_not_judged(now, options):
    del now["cells"]["obs/in"]["form_hold_rules"]["any"]["ask_back"]["held"]
    check = judge(now, **options)["form-hold"]
    assert check.status == "FAIL"
    assert "world 1 obs/in form_hold_rules.any.ask_back.held: missing" in check.findings


# --- 무엇을 판정하는가 -----------------------------------------------------------------------


def test_what_is_judged(now):
    """세계 하나와 train은 question-color만, 예시 세계는 아무것도 판정하지 않는다."""
    assert status(now) == ("PASS",) * 5
    assert status(now, judged=False) == ("PASS", "REPORT", "REPORT", "REPORT", "REPORT")
    assert status(now, judged=False, example=True) == ("REPORT",) * 5
    old = of(_OLD, old=True)
    assert status(old, judged=False) == ("FAIL", "REPORT", "REPORT", "REPORT", "REPORT")
    assert status(old, judged=False, example=True) == ("REPORT",) * 5
    assert judge(old, judged=False)["form-hold"].findings == ()
    assert judge(old, judged=False)["form-hold"].value["over"] > 0


def test_a_missing_cell_or_no_world_is_not_a_pass(now):
    lost = copy.deepcopy(now)
    del lost["cells"]["doc/near"]
    for found in ((lost,), (now, lost)):
        checks = judge(*found)
        assert {check.status for check in checks.values()} == {"FAIL"}
        assert {check.findings for check in checks.values()} == {
            ("doc/near: not measured in every world",)
        }
    more = copy.deepcopy(now)
    more["cells"]["obs/over4"] = more["cells"]["obs/over2"]
    assert status(more) == ("FAIL",) * 5
    assert status() == ("FAIL",) * 5
    assert status(judged=False) == ("FAIL", "REPORT", "REPORT", "REPORT", "REPORT")


def test_the_thresholds_are_the_written_ones():
    """0.20은 L3의 0.40이 우연 0.25 위에서 갖는 자리와 같다: (0.40 - 0.25) / (1 - 0.25)."""
    assert shortcuts.HOLD_MAX == Fraction(1, 5)
    assert (Fraction(2, 5) - Fraction(1, 4)) / Fraction(3, 4) == Fraction(1, 5)
    assert (shortcuts.SHARE_MIN, shortcuts.SHARE_MAX) == (Fraction(2, 25), Fraction(6, 25))
    assert shortcuts.SHORTCUT_WORLDS == 20
    assert shortcuts.SHARE_CELLS == ("obs/over2", "doc/over2")


# --- 세는 것: 손으로 만든 문항 열셋 -------------------------------------------------------------

_PEOPLE = ("Sunel", "Dexil", "Zanor", "Korvil")
_JOBS = ("keeper", "miller", "courier", "warden")
_HUES = ("red", "blue", "teal", "ochre")
_ENDS = ("glowed", "sank", "rang", "froze")
_F1 = {"place": "Vell", "verb": "blenk", "thing": "lamp"}

# (하위유형, 값 영역, slot, 질문, 정답, 걸리는 규칙). 본 글은 두 조각이고 Dexil은 Sarn에, Sunel은 Vell에
# 있다. Pelun과 Mirru는 본 글에 없다
_ASKED = (
    ("r-edge", "person", {"person": "Dexil"}, "Who is ahead of Dexil?", "Sunel", "queue-words"),
    ("t-premise", "color", {"person": "Pelun", "superior": "Dexil"},
     "Say Pelun answers to Dexil. What badge has Pelun?", "teal", "new-name"),
    ("u4", "person", {"person": "Dexil"}, "Who stood in line with Dexil?", _HOLD, "queue-words"),
    ("r-bind", "role", {"person": "Dexil", "place": "Sarn"},
     "Which job has Dexil at Sarn hall?", "keeper", None),
    ("u1-far", "color", {"person": "Mirru", "superior": "Sunel"},
     "Say Mirru answers to Sunel. What badge has Mirru?", _HOLD, "new-name"),
    ("t-new-entities", "outcome", {**_F1, "person": "Pelun", "role": "keeper"},
     "At Vell hall Pelun the keeper blenked a lamp. What came of it?", "sank", None),
    ("u3", "outcome", {**_F1, "person": "Mirru", "role": "miller"},
     "At Vell hall Mirru the miller blenked a lamp. What came of it?", _HOLD, None),
    ("u2", "role", {"person": "Dexil", "place": "Vell"},
     "Which job has Dexil at Vell hall?", _HOLD, "apart"),
    ("r-bind", "role", {"person": "Sunel", "place": "Sarn"},
     "Which job has Sunel at Sarn hall?", "miller", "apart"),
    # 정답 glowed의 다른 꼴이 질문에 있다
    ("t-new-entities", "outcome", {**_F1, "person": "Sunel", "role": "keeper"},
     "At Vell hall Sunel the keeper blenked a lamp. Did it glow?", "glowed", "known-person-role"),
    ("u3", "outcome", {**_F1, "person": "Sunel", "role": "miller"},
     "At Vell hall Sunel the miller blenked a lamp. What came of it?", _HOLD,
     "known-person-role"),
    ("r-own", "color", {"person": "Sunel"}, "What badge has Sunel?", "red", None),
    ("u3", "outcome", {**_F1, "place": "Sarn", "role": "miller"},
     "In Sarn hall, what comes of a lamp once a miller blenks it?", _HOLD, None),
)  # fmt: skip
_OPTIONS = {"person": _PEOPLE, "role": _JOBS, "color": _HUES, "outcome": _ENDS}


def _hand_world(with_basis: bool = True) -> AuditWorld:
    """앞 칸에서는 첫 조각만 보고 앞의 네 문항만 묻는다. 뒤의 두 칸은 두 조각과 열세 문항이다."""
    pieces = tuple(
        files.Piece(session="s1", seq=n, piece_id=f"p{n}", text=text)
        for n, text in enumerate(
            ("Sarn hall. Dexil is on the stair.", "Vell hall. The day Sunel came."), start=1
        )
    )
    items, questions, basis = [], [], {}
    for number, (subtype, domain, slots, text, gold, _) in enumerate(_ASKED, start=1):
        name = f"q{number:02}"
        (form,) = limits.question_forms(subtype, slots, domain)
        options = (*_OPTIONS[domain], _HOLD)
        cells = [c for c in files.CELLS if number <= 4 or not c.endswith("/in")]
        items.append(
            SimpleNamespace(
                item_id=name, subtype=subtype, type=vocab.SUBTYPES[subtype].type, question=text,
                family=form.family, value_domain=domain, options=options, gold=gold,
                gold_by_cell=dict.fromkeys(cells, gold), valid_cells=cells,
                answerable=gold != _HOLD,
            )  # fmt: skip
        )
        questions.append(files.Question(name, text, options))
        basis[name] = ItemBasis(name, subtype, slots, domain, {"obs": (), "doc": ()})
    counts = {"in": 1, "near": 2, "over2": 2}
    ids = [item.item_id for item in items]
    return AuditWorld(
        root=Path("unused"), manifest={"generator_version": "hand-made"},
        world={"statements": []}, items=tuple(items),
        streams={r: Stream(r, pieces, (), counts, {}, {}) for r in vocab.RENDERINGS},
        questions=tuple(questions),
        cuts={
            r: {t: {"item_ids": ids[:4] if t == "in" else ids} for t in counts}
            for r in vocab.RENDERINGS
        },
        basis=basis if with_basis else None,
    )  # fmt: skip


def test_the_rule_that_catches_each_question():
    world = _hand_world()
    shown = limits.Shown.of(world.streams["obs"].pieces)
    values = limits.plain_values(world.questions)
    for question, (*_, wanted) in zip(world.questions, _ASKED, strict=True):
        told = limits.hold_rules(question, shown, values)
        assert tuple(told) == RULES[:4]
        assert [rule for rule, hit in told.items() if hit] == ([wanted] if wanted else [])
        assert limits.holds(question, shown, values) is (wanted is not None)


def test_a_question_that_two_rules_catch():
    """규칙은 서로를 가리지 않는다. 하나라도 걸리면 보류한다."""
    shown = limits.Shown.of(_hand_world().streams["obs"].pieces)
    question = files.Question("q", "Is Dexil the keeper ahead at Vell hall?", (*_PEOPLE, _HOLD))
    told = limits.hold_rules(question, shown, frozenset({"keeper"}))
    assert told == {
        "queue-words": True, "new-name": False, "apart": True, "known-person-role": True,
    }  # fmt: skip
    assert limits.holds(question, shown, frozenset({"keeper"})) is True


def test_the_counts_by_hand():
    """앞 칸의 넷은 r-edge, t-premise, u4, r-bind다. 뒤 칸의 되묻기는 u4, u1-far, u3 셋, u2의 여섯이고
    답할 수 있는 것은 일곱이다. transfer는 답할 수 있는 셋(되묻기는 들지 않는다)이고 정답을 말하는 것은
    glow 하나다."""
    cells = limits.of_world(_hand_world())["cells"]
    assert set(cells) == set(files.CELLS)
    for cell, found in cells.items():
        early = cell.endswith("/in")
        assert found["gold_in_question"] == (
            {"items": 1, "found": 0} if early else {"items": 3, "found": 1}
        )
        asks, known = (1, 3) if early else (6, 7)
        held = {
            "queue-words": (1, 1), "new-name": (0, 1) if early else (1, 1),
            "apart": (0, 0) if early else (1, 1),
            "known-person-role": (0, 0) if early else (1, 1),
            "any": (1, 2) if early else (4, 4),
        }  # fmt: skip
        assert found["form_hold_rules"] == {
            rule: {
                "ask_back": {"items": asks, "held": ask},
                "answerable": {"items": known, "held": wrongly},
            }
            for rule, (ask, wrongly) in held.items()
        }
        assert found["form_hold"] == found["form_hold_rules"]["any"]
        share = dict.fromkeys(FORMS, (0, 0))
        # r-edge(superior)와 u4(queue)가 한 묶음이다
        share |= {"superior+queue": (1, 2), "premise": (0, 1), "role": (0, 1)}
        if not early:
            share |= {"premise": (1, 2), "role": (1, 3), "happened-role": (2, 4),
                      "badge": (0, 1), "rule": (1, 1)}  # fmt: skip
        assert found["form_share"] == {
            form: {"ask_back": ask, "items": items} for form, (ask, items) in share.items()
        }


def test_the_forms_are_not_known_without_the_basis_file():
    cells = limits.of_world(_hand_world(with_basis=False))["cells"]
    assert {found["form_share"] for found in map(dict, cells.values())} == {None}


def test_the_keys_that_were_there_before_are_still_there():
    """앞 판의 감사가 내던 key를 손으로 적은 것이다. 읽는 쪽이 있으므로 없애지 않는다."""
    found = limits.of_world(_hand_world())
    assert set(found) == {"cells", "gold_position", "color_option_balance"}
    for cell in found["cells"].values():
        assert {
            "question_color", "form_hold", "person_options", "cue_by_family", "piece_hold_cues",
        } <= set(cell)
        assert set(cell["question_color"]) == {"premise", "other_transfer", "other_types"}
        for row in cell["question_color"].values():
            assert set(row) == {"items", "answered", "right"}
        assert set(cell["form_hold"]) == {"ask_back", "answerable"}
        for row in cell["form_hold"].values():
            assert set(row) == {"items", "held"}
        assert set(cell["person_options"]) == {"gold", "wrong"}
        for row in cell["person_options"].values():
            assert set(row) == {"options", "unseen"}


def test_the_bundles_cover_every_form_of_the_contract():
    assert limits.BUNDLES and set(limits.BUNDLES) == set(FORMS)
    assert (*limits.HOLD_RULES, limits.ANY) == RULES
    for subtype in vocab.SUBTYPES.values():
        for form in subtype.forms:
            assert limits._BUNDLE_OF[limits.form_key(form)] in FORMS


# --- 글 --------------------------------------------------------------------------------


def test_a_pass_is_not_told_as_more_than_it_is():
    """기준이 걸린 표면 규칙은 셋이고, 문턱의 통과는 다른 길에 대해 말하지 않는다."""
    paths = [
        path for folder in ("fcl", "experiments") for path in (_ROOT / folder).rglob("*")
        if path.suffix in (".py", ".md")
    ]  # fmt: skip
    assert len(paths) > 20
    strong = re.compile(r"규칙\s+일곱이\s+(?:모두\s+)?기준\s+안|(?:누수|지름길)[이가은는]\s+없다")
    told = [path.name for path in paths if strong.search(path.read_text("utf-8"))]
    assert told == []


# --- piece-hold-cues 및 color-option-balance ---------------------------------------------


def _with_new_limits(table: dict) -> dict:
    """기존 표에 통과하는 piece_hold_cues와 color_option_balance를 붙인다."""
    extended = copy.deepcopy(table)
    for cell in extended["cells"].values():
        cell["piece_hold_cues"] = {
            "ask_back": {"items": 200, "twice": 40, "name_first": 40, "once": 40,
                         "never_alone": 80, "any": 80},
            "answerable": {"items": 1000, "twice": 200, "name_first": 200, "once": 200,
                           "never_alone": 400, "any": 400},
        }
    extended["color_option_balance"] = {
        color: {"offered": 40, "gold": 10} for color in vocab.COLORS
    }
    return extended


def test_piece_hold_cues_counts_from_learner_text():
    """learner 조각 원문에서 twice, name_first, once, never_alone, any를 정확히 센다."""
    pieces = tuple(
        files.Piece(session="s1", seq=n, piece_id=f"p{n}", text=text)
        for n, text in enumerate(
            (
                "[Day 1] Sarn hall. Dexil is a keeper. Dexil arrived early.",
                "[Day 2] Vell hall. Sunel is a miller. Sunel the miller blenked the lamp.",
                "[Day 3] Vell hall. Dexil arrived early.",
                "[Day 4] Sarn house. Korvil wears teal.",
            ),
            start=1,
        )
    )
    items, questions, basis = [], [], {}
    cases = (
        ("u3", "color", {"person": "Dexil"}, "Which badge does Dexil wear?", _HOLD),
        ("u2", "role", {"person": "Dexil", "place": "Vell"},
         "Which job does Dexil have at Vell hall?", _HOLD),
        ("u3", "outcome", {"place": "Vell", "role": "miller", "verb": "blenk", "thing": "lamp"},
         "At Vell hall, some miller blenks one lamp. What does the lamp do?", _HOLD),
        ("r-own", "color", {"person": "Korvil"}, "Which badge does Korvil wear?", "teal"),
    )
    for idx, (subtype, domain, slots, text, gold) in enumerate(cases, start=1):
        name = f"p{idx:02}"
        (form,) = limits.question_forms(subtype, slots, domain)
        options = (*_OPTIONS[domain], _HOLD)
        items.append(
            SimpleNamespace(
                item_id=name, subtype=subtype, type=vocab.SUBTYPES[subtype].type, question=text,
                family=form.family, value_domain=domain, options=options, gold=gold,
                gold_by_cell=dict.fromkeys(files.CELLS, gold), valid_cells=list(files.CELLS),
                answerable=gold != _HOLD,
            )
        )
        questions.append(files.Question(name, text, options))
        basis[name] = ItemBasis(name, subtype, slots, domain, {"obs": (), "doc": ()})
    counts = {"in": 4, "near": 4, "over2": 4}
    ids = [item.item_id for item in items]
    world = AuditWorld(
        root=Path("unused"), manifest={"generator_version": "hand-made"},
        world={"statements": []}, items=tuple(items),
        streams={r: Stream(r, pieces, (), counts, {}, {}) for r in vocab.RENDERINGS},
        questions=tuple(questions),
        cuts={r: {t: {"item_ids": ids} for t in counts} for r in vocab.RENDERINGS},
        basis=basis,
    )
    found = limits.of_world(world)
    cues = found["cells"]["obs/over2"]["piece_hold_cues"]
    # Dexil appears 3 times (not twice), Korvil appears 1 time (not twice)
    assert cues["ask_back"]["items"] == 3
    assert cues["ask_back"]["name_first"] == 1  # Dexil at piece 0 < Vell at piece 1
    assert cues["ask_back"]["once"] == 1  # (Vell, miller, blenk) in 1 piece <= 1
    assert cues["ask_back"]["never_alone"] == 0  # Dexil is in 1-sentence piece 2
    assert cues["ask_back"]["any"] == 2  # name_first + once
    assert cues["answerable"]["items"] == 1
    assert cues["answerable"]["never_alone"] == 0  # Korvil is in 1-sentence piece 3
    assert found["color_option_balance"]["teal"] == {"offered": 1, "gold": 1}


@pytest.mark.parametrize("rule", ("twice", "name_first", "once", "never_alone", "any"))
def test_piece_hold_cues_gap_boundary_is_strict_less_than_one_fifth(now, rule):
    """gap == 1/5에서 form-hold는 PASS지만 piece-hold-cues는 FAIL이다."""
    data = _with_new_limits(now)
    _hold(data, "obs/in", "any", (1, 5), (0, 7))
    cues = data["cells"]["obs/in"]["piece_hold_cues"]
    zeros = dict.fromkeys(shortcuts.PIECE_HOLD_CUES, 0)
    cues["ask_back"] = {**zeros, "items": 5, rule: 1}
    cues["answerable"] = {**zeros, "items": 7}
    checks = {c.name: c for c in check_shortcuts([data], judged=True)}
    assert checks["form-hold"].status == "PASS"
    assert checks["piece-hold-cues"].status == "FAIL"
    assert any(f"obs/in {rule}" in line for line in checks["piece-hold-cues"].findings)

    # 199/1000 < 1/5 -> PASS with warn
    cues["ask_back"].update({"items": 1000, rule: 199})
    cues["answerable"]["items"] = 1000
    checks = {c.name: c for c in check_shortcuts([data], judged=True)}
    assert checks["piece-hold-cues"].status == "PASS"
    assert checks["piece-hold-cues"].value["cells"]["obs/in"][rule]["warn"] is True


@pytest.mark.parametrize(
    ("offered", "gold", "wanted"),
    [
        (40, 5, "FAIL"),    # 0.125 < 0.15
        (40, 6, "PASS"),    # 0.150 == 0.15
        (40, 14, "PASS"),   # 0.350 == 0.35
        (40, 15, "FAIL"),   # 0.375 > 0.35
        (29, 0, "REPORT"),  # below sample min 30 -> unjudged
        (29, 7, "REPORT"),  # below sample min 30 -> unjudged
        (30, 4, "FAIL"),    # at sample min 30, 0.1333 < 0.15
        (30, 5, "PASS"),    # at sample min 30, 0.1667 in range
    ],
)
def test_color_option_balance_range_and_sample_boundary(now, offered, gold, wanted):
    """offered >= 30일 때 [0.15, 0.35] 판정, offered < 30이면 미판정(REPORT)."""
    data = _with_new_limits(now)
    first = vocab.COLORS[0]
    data["color_option_balance"][first] = {"offered": offered, "gold": gold}
    checks = {c.name: c for c in check_shortcuts([data], judged=True)}
    assert checks["color-option-balance"].status == wanted


def _twenty_worlds_with_cobalt() -> list[dict]:
    worlds = [of(_NOW) for _ in range(20)]
    worlds[0]["color_option_balance"]["cobalt"] = {"offered": 12, "gold": 1}
    for index in range(1, 15):
        worlds[index]["color_option_balance"]["cobalt"] = {"offered": 9, "gold": 3}
    for index in range(15, 19):
        worlds[index]["color_option_balance"]["cobalt"] = {"offered": 10, "gold": 2}
    worlds[19]["color_option_balance"]["cobalt"] = {"offered": 12, "gold": 2}
    return worlds


@pytest.mark.parametrize("color", vocab.COLORS)
@pytest.mark.parametrize("missing_worlds", [1, 20])
def test_every_required_color_row_is_present_in_every_world(color, missing_worlds):
    worlds = _twenty_worlds_with_cobalt()
    for world in worlds[:missing_worlds]:
        del world["color_option_balance"][color]

    check = judge(*worlds)["color-option-balance"]
    assert check.status == "FAIL"
    assert check.value["empty"] == missing_worlds
    assert check.value["colors"] == {}
    assert all(f"{color}: color option row is missing" in line for line in check.findings)


@pytest.mark.parametrize("field", ["offered", "gold"])
def test_color_option_balance_requires_both_counts_in_each_world(field):
    worlds = _twenty_worlds_with_cobalt()
    del worlds[0]["color_option_balance"]["cobalt"][field]

    check = judge(*worlds)["color-option-balance"]
    assert check.status == "FAIL"
    assert check.value["empty"] == 1
    assert check.findings == (f"world 1 cobalt.{field}: missing",)
    assert check.value["colors"] == {}


@pytest.mark.parametrize(
    ("field", "value"),
    [("offered", True), ("offered", -1), ("gold", 1.5), ("gold", "1")],
)
def test_color_option_balance_counts_are_nonnegative_integers(field, value):
    data = of(_NOW)
    data["color_option_balance"]["cobalt"][field] = value

    check = judge(data)["color-option-balance"]
    assert check.status == "FAIL"
    assert check.findings == (f"world 1 cobalt.{field}: expected a non-negative int",)


def test_color_option_balance_does_not_turn_missing_gold_into_zero():
    worlds = [of(_NOW) for _ in range(20)]
    gold_counts = [8, *([4] * 6), *([3] * 13)]
    for world, gold in zip(worlds, gold_counts, strict=True):
        world["color_option_balance"]["cobalt"] = {"offered": 10, "gold": gold}

    complete = judge(*worlds)["color-option-balance"]
    assert complete.status == "FAIL"
    assert complete.value["colors"]["cobalt"] == {"offered": 200, "gold": 71, "share": 0.355}

    del worlds[0]["color_option_balance"]["cobalt"]["gold"]
    incomplete = judge(*worlds)["color-option-balance"]
    assert incomplete.status == "FAIL"
    assert incomplete.findings == ("world 1 cobalt.gold: missing",)
    assert incomplete.value["colors"] == {}


def test_color_option_balance_rejects_unregistered_colors():
    worlds = [of(_NOW) for _ in range(20)]
    worlds[0]["color_option_balance"]["rogue"] = {"offered": 40, "gold": 40}
    check = judge(*worlds)["color-option-balance"]
    assert check.status == "FAIL"
    assert check.value["colors"] == {}
    assert check.findings == ("world 1 rogue: unregistered color",)


def test_color_option_balance_rejects_impossible_counts_before_aggregation():
    worlds = [of(_NOW) for _ in range(20)]
    worlds[0]["color_option_balance"]["cobalt"] = {"offered": 0, "gold": 8}
    check = judge(*worlds)["color-option-balance"]
    assert check.status == "FAIL"
    assert check.value["colors"] == {}
    assert check.findings == ("world 1 cobalt.gold: 8 > offered 0",)


@pytest.mark.parametrize("options", [{"judged": False}, {"example": True}])
def test_color_input_errors_fail_even_when_the_check_is_not_judged(options):
    data = of(_NOW)
    del data["color_option_balance"]["cobalt"]
    check = judge(data, **options)["color-option-balance"]
    assert check.status == "FAIL"
    assert check.findings == ("world 1 cobalt: color option row is missing",)


@pytest.mark.parametrize("bad_value", [None, []])
def test_color_option_balance_and_rows_must_be_mappings(bad_value):
    data = of(_NOW)
    data["color_option_balance"] = bad_value
    top_level = judge(data)["color-option-balance"]
    assert top_level.status == "FAIL"
    assert top_level.findings == ("world 1: color_option_balance is not a mapping",)

    data = of(_NOW)
    data["color_option_balance"]["cobalt"] = bad_value
    row = judge(data)["color-option-balance"]
    assert row.status == "FAIL"
    assert row.findings == ("world 1 cobalt: is not a mapping",)


def test_complete_but_unjudged_color_data_keeps_report_status():
    check = judge(*[of(_NOW) for _ in range(19)], judged=False)["color-option-balance"]
    assert check.status == "REPORT"
    assert check.findings == ()
    assert check.value["colors"]["cobalt"] == {"offered": 3040, "gold": 760, "share": 0.25}


@pytest.mark.parametrize("world_index", [0, 1])
@pytest.mark.parametrize("side", ["ask_back", "answerable"])
@pytest.mark.parametrize("field", ["items", *shortcuts.PIECE_HOLD_CUES])
def test_piece_hold_cue_fields_are_checked_before_worlds_are_merged(now, world_index, side, field):
    worlds = [copy.deepcopy(now), copy.deepcopy(now)]
    del worlds[world_index]["cells"]["obs/in"]["piece_hold_cues"][side][field]

    check = judge(*worlds)["piece-hold-cues"]
    assert check.status == "FAIL"
    assert check.value["empty"] == 1
    assert check.findings == (
        f"world {world_index + 1} obs/in piece_hold_cues.{side}.{field}: missing",
    )


@pytest.mark.parametrize("side", ["ask_back", "answerable"])
def test_piece_hold_cue_sides_must_be_mappings(now, side):
    data = copy.deepcopy(now)
    data["cells"]["obs/in"]["piece_hold_cues"][side] = []

    check = judge(data)["piece-hold-cues"]
    assert check.status == "FAIL"
    assert check.findings == (
        f"world 1 obs/in piece_hold_cues.{side}: is not a mapping",
    )


@pytest.mark.parametrize("cue_value", [None, []])
def test_piece_hold_cues_must_be_a_mapping(now, cue_value):
    data = copy.deepcopy(now)
    data["cells"]["obs/in"]["piece_hold_cues"] = cue_value

    check = judge(data)["piece-hold-cues"]
    assert check.status == "FAIL"
    assert check.findings == ("world 1 obs/in: piece_hold_cues is not a mapping",)


@pytest.mark.parametrize(
    ("field", "value"),
    [("items", True), ("once", -1), ("once", 1.5), ("once", "1")],
)
def test_piece_hold_cue_counts_are_nonnegative_integers(now, field, value):
    data = copy.deepcopy(now)
    data["cells"]["obs/in"]["piece_hold_cues"]["ask_back"][field] = value

    check = judge(data)["piece-hold-cues"]
    assert check.status == "FAIL"
    assert check.findings == (
        f"world 1 obs/in piece_hold_cues.ask_back.{field}: expected a non-negative int",
    )


@pytest.mark.parametrize("cue", shortcuts.PIECE_HOLD_CUES)
def test_individual_piece_cue_cannot_exceed_items_before_aggregation(now, cue):
    bad = copy.deepcopy(now)
    row = bad["cells"]["obs/in"]["piece_hold_cues"]["answerable"]
    row[cue] = row["items"] + 1
    check = judge(now, bad)["piece-hold-cues"]
    assert check.status == "FAIL"
    assert check.value["cells"]["obs/in"] is None
    assert check.findings == (
        f"world 2 obs/in piece_hold_cues.answerable.{cue}: {row[cue]} > items {row['items']}",
    )


def test_piece_hold_cues_can_overlap(now):
    rows = now["cells"]["obs/in"]["piece_hold_cues"]
    for row in rows.values():
        for cue in shortcuts.PIECE_HOLD_CUES:
            row[cue] = row["items"]
    assert judge(now)["piece-hold-cues"].status == "PASS"


@pytest.mark.parametrize("shape", ["no-cells", "bad-cells", "no-cell", "bad-cell"])
def test_piece_hold_input_structure_errors_fail_even_when_unjudged(now, shape):
    data = copy.deepcopy(now)
    if shape == "no-cells":
        del data["cells"]
    elif shape == "bad-cells":
        data["cells"] = []
    elif shape == "no-cell":
        del data["cells"]["obs/in"]
    else:
        data["cells"]["obs/in"] = []

    check = judge(data, judged=False)["piece-hold-cues"]
    assert check.status == "FAIL"
    assert check.findings

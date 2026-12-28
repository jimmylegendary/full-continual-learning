"""시간선과 세션(data-spec §4.4, §6.3, docs/18 §3.4, §3.8).

dev 다섯 세계의 폴더에서 조각의 순서, 표지, 날짜를 직접 센다(시험용 tokenizer로 만든 세계다).
"""

from __future__ import annotations

import random
from collections import Counter
from itertools import pairwise

import pytest

from fcl.bench.data.assemble import build_world
from fcl.bench.data.planner import LAYOUTS, PlanError, WorldParams
from fcl.bench.data.replay import WorldState
from fcl.bench.data.splits import first_seeds, load_split
from fcl.bench.data.timeline import aligned_share, boundaries, draw_sessions, gap_class
from tests.p0.test_world_generate import counter, worlds  # noqa: F401

SESSION = {"obs": (6, 14), "doc": (1, 3)}


def _contexts(folder, rendering: str) -> list[tuple[str, ...]]:
    """조각마다의 context들(표지의 문단에서)."""
    found = []
    for label in folder.labels[rendering]:
        parts = label.get("paragraphs") or [label]
        found.append(tuple(part["context"] for part in parts))
    return found


# --- 다섯 세계(기준 7) -------------------------------------------------------------------


def test_old_values_are_told_again_for_a_quarter_of_the_revise_items(worlds):  # noqa: F811
    for folder in worlds.values():
        revise = [item for item in folder.items if item.type == "revise"]
        assert len(revise) == 6 + 4 + 4
        recalled = [item for item in revise if item.anti_stmts]
        assert len(recalled) >= 4  # 14의 25%는 3.5다
        order = folder.order["obs"]
        for item in recalled:
            slots = folder.basis[item.item_id].slots
            needs = folder.basis[item.item_id].needs["obs"]
            count = folder.cuts["obs"][("in", "near", "over2")[item.band]]["pieces"]
            inside = {stmt for label in folder.labels["obs"][:count] for stmt in label["stmts"]}
            for stmt in item.anti_stmts:
                told = folder.statements[stmt]
                assert told["kind"] == "ANTI"
                assert told["slots"]["about"] == item.value_domain
                assert told["slots"]["old_value"] != item.gold
                keys = ("place", "role", "verb") if item.subtype == "v-rule" else ("person",)
                assert all(told["slots"][key] == slots[key] for key in keys)
                assert order.index(stmt) > max(order.index(need) for need in needs)
                assert stmt in inside
        audited = folder.audit["items"]
        assert audited["revise_with_anti"] == len(recalled)
        assert audited["revise_with_anti_share"] == round(len(recalled) / 14, 4)


def test_contexts_come_back_after_eight_pieces(worlds):  # noqa: F811
    """같은 context의 이어진 두 조각 사이에 낀 조각의 수. 차례로 놓는 세계(block)에서는 0이거나 8
    이상이고, 번갈아 놓는 세계(interleaved)에서는 함께 열린 짝의 조각 1~2도 있다.
    """
    layouts = Counter()
    for folder in worlds.values():
        layout = folder.built.layout
        layouts[layout] += 1
        last, gaps = {}, []
        for index, (context,) in enumerate(_contexts(folder, "obs")):
            if context in last:
                gaps.append(index - last[context] - 1)
            last[context] = index
        close = {gap for gap in gaps if gap < 8}
        assert close <= ({0} if layout == "block" else {0, 1, 2})
        returns = sorted(gap for gap in gaps if gap >= 8)
        assert len(returns) >= 5
        assert folder.audit["timeline"]["return_gaps"] == returns
        assert folder.audit["timeline"]["layout"] == layout
    assert set(layouts) == {"block", "interleaved"}


def test_sessions_have_their_sizes(worlds):  # noqa: F811
    for folder in worlds.values():
        for rendering, stream in folder.streams.items():
            sizes = list(Counter(piece.session for piece in stream).values())
            low, high = SESSION[rendering]
            assert all(low <= size <= high for size in sizes[:-1])
            assert 1 <= sizes[-1] <= high
            numbers = [piece.seq for piece in stream]
            assert numbers == [seq for size in sizes for seq in range(1, size + 1)]


def test_context_changes_rarely_open_a_session(worlds):  # noqa: F811
    """표지의 경계(첫 조각은 빼고)와, 세계의 첫 조각까지 넣은 셈 둘 다 0.25 이하다."""
    for folder in worlds.values():
        for rendering, stream in folder.streams.items():
            labels = folder.labels[rendering]
            changed = [index for index, b in enumerate(labels) if b["boundary"] in CHANGES]
            opens = [index for index in changed if stream[index].seq == 1]
            assert len(changed) > 20
            assert len(opens) / len(changed) <= 0.25
            # 세계의 첫 조각(open)은 늘 세션의 첫 조각이다
            assert [i for i, b in enumerate(labels) if b["session_aligned"]] == [0, *opens]
            assert folder.audit["timeline"]["sessions"][rendering]["aligned_share"] <= 0.25


CHANGES = ("switch", "return")


def test_days_never_go_back(worlds):  # noqa: F811
    for folder in worlds.values():
        for rendering, labels in folder.labels.items():
            days = [_day(folder, rendering, label) for label in labels]
            assert all(first <= second for first, second in pairwise(days))
            assert days[0] >= 1
        # 관측에서 같은 context의 이어진 두 조각은 날짜가 다르다
        contexts = _contexts(folder, "obs")
        days = [_day(folder, "obs", label) for label in folder.labels["obs"]]
        for (first, one), (second, two) in pairwise(zip(contexts, days, strict=True)):
            assert first != second or one < two


def _day(folder, rendering: str, label: dict) -> int:
    """조각의 날짜: 관측은 문장들의 날짜, 문서는 글의 「Entered on Day n.」."""
    if rendering == "obs":
        (day,) = {folder.statements[stmt]["day"] for stmt in label["stmts"]}
        return day
    piece = next(p for p in folder.streams["doc"] if p.piece_id == label["piece_id"])
    entered = piece.text.split("\n")[1]
    assert entered.startswith("Entered on Day ")
    day = int(entered.removeprefix("Entered on Day ").rstrip("."))
    told = [folder.statements[stmt]["day"] for stmt in label["stmts"]]
    assert max(filter(None, told)) <= day
    return day


def test_an_observation_holds_at_most_four_statements(worlds):  # noqa: F811
    for folder in worlds.values():
        sizes = Counter(len(label["stmts"]) for label in folder.labels["obs"])
        assert set(sizes) == {1, 2, 3, 4}
        assert folder.audit["lengths"]["obs"]["sentences"] == {
            str(size): count for size, count in sizes.items()
        }


def test_statements_follow_what_they_depend_on(worlds):  # noqa: F811
    """data-spec §4.4의 3: 소속이 사례보다, 드러난 칸이 그 수정보다, 보고선이 파생 값보다, 수정이
    재언급보다 앞이다. 조각의 순서대로 하나씩 재생하며 본다.
    """
    for folder in worlds.values():
        for rendering in ("obs", "doc"):
            state, revised, seen = WorldState(), set(), Counter()
            for stmt in folder.order[rendering]:
                statement = folder.statements[stmt]
                kind, slots = statement["kind"], statement["slots"]
                if kind == "INST":
                    assert state.value("role", slots["place"], slots["person"]) == slots["role"]
                elif kind == "REV-CELL":
                    cell = slots["place"], slots["role"], slots["verb"]
                    assert state.value("cell", *cell) == slots["old_outcome"]
                elif kind == "DERIVED":
                    assert state.line_badge(slots["person"])[0] == slots["color"]
                elif kind == "ANTI":
                    assert statement["context"] in revised
                if kind.startswith("REV-"):
                    revised.add(statement["context"])
                seen[kind] += 1
                state.apply(statement)
            assert {"INST", "REV-CELL", "DERIVED", "ANTI"} <= set(seen)


def test_both_layouts_come_from_the_seed_or_the_parameters():
    params = WorldParams()
    names = [params.layout_of(seed) for seed in first_seeds("dev", 6)]
    assert Counter(names) == {layout: 3 for layout in LAYOUTS}
    assert WorldParams(layout="block").layout_of(1) == "block"
    with pytest.raises(ValueError, match="layout"):
        WorldParams(layout="random")
    with pytest.raises(ValueError, match="return_gap"):
        WorldParams(return_gap=0)


def test_a_core_that_does_not_fit_stops_with_the_numbers(counter):  # noqa: F811
    """돌아올 때까지의 간격을 40조각으로 하면 core가 첫 칸에 들지 않는다. 규칙을 풀지 않고 멈춘다."""
    with pytest.raises(PlanError, match=r"in 40 attempts: .*would return after \d+ pieces"):
        params = WorldParams(return_gap=40)
        build_world(load_split("dev"), first_seeds("dev", 1)[0], counter, params=params)


# --- 손으로 센 것 ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("between", "size", "closest", "expected"),
    [
        (2, 100, "adjacent", "adjacent"), (3, 100, "adjacent", "mid"),
        (3, 100, "near", "near"), (4, 100, "near", "mid"),
        (30, 100, "near", "mid"), (31, 100, "near", "far"),
        (3, 9, "adjacent", "far"),
    ],
)  # fmt: skip
def test_gap_class(between, size, closest, expected):
    assert gap_class(between, size, closest) == expected


def test_boundaries_and_aligned_share_by_hand():
    """context가 a a b (b c) c a다. 바뀌는 조각은 첫째(열림), 셋째, 넷째, 일곱째다."""
    turns = boundaries([("a",), ("a",), ("b",), ("b", "c"), ("c",), ("c",), ("a",)])
    assert turns == [True, False, True, True, False, False, True]
    assert aligned_share([2, 5], turns) == 2 / 4  # 첫째와 셋째 조각이 세션의 첫 조각이다
    assert aligned_share([4, 3], turns) == 1 / 4


def test_sessions_are_drawn_again_until_few_changes_open_one():
    turns = [index % 7 == 0 for index in range(210)]
    sizes, redraws = draw_sessions(turns, (6, 14), 0.1, random.Random(5))
    assert sum(sizes) == 210 and redraws > 0
    assert all(6 <= size <= 14 for size in sizes[:-1]) and 1 <= sizes[-1] <= 14
    assert aligned_share(sizes, turns) <= 0.1


def test_sessions_that_cannot_keep_the_share_stop(monkeypatch):
    """세션이 모두 조각 하나면 바뀌는 조각이 모두 세션의 첫 조각이다."""
    monkeypatch.setattr("fcl.bench.data.timeline._SESSION_DRAWS", 50)
    with pytest.raises(PlanError, match="keeps the aligned share at 0.25: it is 1.000"):
        draw_sessions([True] * 12, (1, 1), 0.25, random.Random(0))

"""칸, 문항 할당, 유효한 칸, 문항의 바탕(docs/18 §3.3, data-spec §5.8).

dev 다섯 세계는 test_world_generate.py의 것을 함께 쓴다(시험용 tokenizer로 만든 것이고, 실제
tokenizer에서의 크기를 말하지 않는다). 기대하는 개수는 docs/18 §3.4와 수용 기준에서 손으로
옮겨 적었다.
"""

from __future__ import annotations

import dataclasses
import json
import random
import re
import shutil
from collections import Counter

import pytest

from fcl.bench.data.basis import (
    ITEM_BASIS_FILE,
    ItemBasis,
    cells_holding,
    read_item_basis,
    write_item_basis,
)
from fcl.bench.data.cuts import Cut, Query, Reader, Refused, cut_tiers
from fcl.bench.data.planner import PlanError, check_plan, plan_items
from fcl.bench.data.replay import nearest_source, question_forms, resolve
from fcl.contracts import files
from fcl.contracts.errors import FormatError
from tests.p0.test_world_generate import (  # noqa: F401  (fixture를 함께 쓴다)
    HALL,
    HOUSE,
    Folder,
    counter,
    reader_of,
    train,
    worlds,
)

TARGETS = {"in": 2048, "near": 6963, "over2": 16384}
CORE = {"recall": 6, "combine": 6, "revise": 6, "transfer": 6, "unknown": 4}
LATER = {"recall": 4, "combine": 4, "revise": 4, "transfer": 4, "unknown": 3}
ASKED = {"in": 28, "near": 47, "over2": 66}


# --- 칸(기준 2) -------------------------------------------------------------------------


def test_cells_are_the_longest_prefixes_under_their_targets(worlds, counter):  # noqa: F811
    for folder in worlds.values():
        for rendering, stream in folder.streams.items():
            texts = [piece.text for piece in stream]
            sizes = [folder.cuts[rendering][tier]["pieces"] for tier in TARGETS]
            assert 0 < sizes[0] < sizes[1] < sizes[2] == len(stream)
            for tier, target in TARGETS.items():
                size = folder.cuts[rendering][tier]["pieces"]
                audited = folder.audit["cuts"][rendering][tier]
                assert audited["pieces"] == size and audited["target"] == target
                assert audited["tokens"] == counter.count("\n".join(texts[:size])) <= target
                assert audited["tokens_with_next_piece"] > target
                if size < len(texts):
                    longer = counter.count("\n".join(texts[: size + 1]))
                    assert audited["tokens_with_next_piece"] == longer


def test_the_same_cuts_are_in_the_manifest(worlds):  # noqa: F811
    for folder in worlds.values():
        manifest = files.read_world_manifest(folder.path)
        assert manifest["parameters"]["cut_pieces"] == {
            rendering: {tier: cut["pieces"] for tier, cut in cuts.items()}
            for rendering, cuts in folder.cuts.items()
        }


class _Words:
    """낱말을 token으로 세는 셈."""

    def count(self, text: str) -> int:
        return len(text.split())


def test_cut_tiers_by_hand():
    """조각의 낱말 수가 2, 3, 4, 1, 5다. 앞에서부터의 합은 2, 5, 9, 10, 15다."""
    texts = ["a a", "b b b", "c c c c", "d", "e e e e e"]
    found = cut_tiers(texts, _Words(), {"in": 5, "near": 9, "over2": 14})
    assert found == {"in": Cut(2, 5, 9), "near": Cut(3, 9, 10), "over2": Cut(4, 10, 15)}
    with pytest.raises(ValueError, match="ends before over2: 15 of 15"):
        cut_tiers(texts, _Words(), {"in": 5, "over2": 15})
    with pytest.raises(ValueError, match="first piece alone"):
        cut_tiers(texts, _Words(), {"in": 1})


# --- 할당(기준 3) ------------------------------------------------------------------------


# 몫의 표의 처음 다섯 줄에서 core의 (u1, u2, u3, u4). 손으로 셌다
CORE_ASKS = [(1, 1, 2, 0), (0, 0, 3, 1), (0, 1, 2, 1), (1, 1, 2, 0), (1, 0, 3, 0)]


def test_each_cell_asks_the_quota(worlds):  # noqa: F811
    for folder, asks in zip(worlds.values(), CORE_ASKS, strict=True):
        for tier, count in ASKED.items():
            asked = folder.cuts["obs"][tier]["item_ids"]
            assert len(asked) == count
            assert set(asked) == {i.item_id for i in folder.items if f"obs/{tier}" in i.valid_cells}
        for band, quota in enumerate((CORE, LATER, LATER)):
            mine = [item for item in folder.items if item.band == band]
            assert Counter(item.type for item in mine) == quota
            for kind in quota:
                families = Counter(item.family for item in mine if item.type == kind)
                assert abs(families["F1"] - families["F2"]) <= 1
                assert families["F3"] == sum(item.subtype == "u4" for item in mine) * (
                    kind == "unknown"
                )
        core = Counter(item.subtype for item in folder.items if item.band == 0)
        transfer = {"t-new-entities": 3, "t-premise": 2, "t-override": 1}
        assert {name: core[name] for name in transfer} == transfer
        assert (core["u1-near"] + core["u1-far"], core["u2"], core["u3"], core["u4"]) == asks


def test_core_case_labels(worlds):  # noqa: F811
    """core의 답할 수 있는 문항은 assimilate 21과 accommodate 3(새 개체를 전제로 준 셋)이다."""
    for folder in worlds.values():
        core = [item for item in folder.items if item.band == 0]
        known = Counter(item.case_q for item in core if item.answerable)
        assert known == {"assimilate": 21, "accommodate": 3}
        assert sum(not item.answerable for item in core) == 4
        assert {i.subtype for i in core if i.answerable and i.case_q == "accommodate"} == {
            "t-premise", "t-override",
        }  # fmt: skip


def test_the_audit_counts_both_renderings(worlds):  # noqa: F811
    """band는 그 렌더링에서 처음 유효한 칸이다. 문서의 실제 개수도 문항 파일에서 다시 센다."""
    for folder in worlds.values():
        for rendering in ("obs", "doc"):
            found, cells = {}, {}
            for number, tier in enumerate(TARGETS):
                valid = [i for i in folder.items if f"{rendering}/{tier}" in i.valid_cells]
                cells[tier] = len(valid)
                assert len(folder.cuts[rendering][tier]["item_ids"]) == len(valid)
                smaller = f"{rendering}/{list(TARGETS)[number - 1]}"
                new = [i for i in valid if number == 0 or smaller not in i.valid_cells]
                found[str(number)] = {
                    kind: dict(Counter(i.family for i in new if i.type == kind))
                    for kind in sorted({i.type for i in new})
                }
            audited = folder.audit["quota"][rendering]
            assert (audited["cells"], audited["bands"]) == (cells, found)
        assert folder.audit["quota"]["obs"]["cells"] == ASKED
        assert folder.audit["quota"]["doc"]["cells"]["over2"] == 66


def test_plans_that_break_the_quota_are_refused():
    slots = list(plan_items("dev", random.Random(3)))
    check_plan("dev", slots)

    def changed(old: dict, new: dict):
        index = next(
            i for i, slot in enumerate(slots) if all(getattr(slot, k) == v for k, v in old.items())
        )
        return [*slots[:index], dataclasses.replace(slots[index], **new), *slots[index + 1 :]]

    core = {"band": 0, "type": "transfer"}
    broken = {
        "the quota is": slots[1:],
        "band 1 asks": changed({"band": 1, "type": "recall"}, {"type": "revise"}),
        "band 0 recall: F1 2, F2 4": changed(
            {"band": 0, "type": "recall", "family": "F1"}, {"family": "F2"}
        ),
        "core transfer": changed(core | {"subtype": "t-override"}, {"subtype": "t-premise"}),
    }
    for says, plan in broken.items():
        with pytest.raises(PlanError, match=says):
            check_plan("dev", plan)
    with pytest.raises(PlanError, match="no F3 question"):
        check_plan("train", slots)


@pytest.mark.parametrize("split", ["train", "dev", "sealed"])
def test_every_plan_keeps_the_fixed_shares(split):
    """세계와 난수가 바뀌어도 할당이 그대로다. 되묻기의 자리는 세계마다 표의 한 줄이다."""
    for seed in range(40):
        slots = plan_items(split, random.Random(seed), seed=seed)
        check_plan(split, slots)
        asked = [slot for slot in slots if slot.type == "unknown"]
        # core에는 자기 badge를 모르는 사람 하나, 전제나 줄 서기 하나, 장소를 묻는 것 둘이다
        core = Counter(slot.form for slot in asked if slot.band == 0)
        queue = "superior" if split == "train" else "queue"
        assert (core["badge"], core["premise"] + core[queue]) == (1, 1)
        places = [slot for slot in asked if slot.family == "F1"]
        assert sum(slot.band == 0 for slot in places) == 2
        assert {slot.subtype for slot in places} <= {"u2", "u3"}
        assert sum(slot.family == "F3" for slot in asked) == (0 if split == "train" else 1)
        assert sum(slot.anti for slot in slots) >= 4  # 14의 25%
        (twice,) = [slot for slot in slots if slot.twice]
        assert (twice.band, twice.gap) == (2, "far")


# --- 유효한 칸(기준 4) --------------------------------------------------------------------


def _cells(folder: Folder, needs: dict) -> set[str]:
    """문장이 모두 든 칸. 조각 표지와 칸 파일에서 직접 센다."""
    found = set()
    for rendering, stmts in needs.items():
        for tier in TARGETS:
            count = folder.cuts[rendering][tier]["pieces"]
            inside = {s for label in folder.labels[rendering][:count] for s in label["stmts"]}
            if inside.issuperset(stmts):
                found.add(f"{rendering}/{tier}")
    return found


def _revisions(folder: Folder, stmts) -> set[str]:
    return {stmt for stmt in stmts if folder.statements[stmt]["kind"].startswith("REV-")}


def test_answerable_items_need_their_evidence_and_every_revision(worlds):  # noqa: F811
    for folder in worlds.values():
        for item in folder.items:
            if not item.answerable:
                continue
            basis = folder.basis[item.item_id]
            for rendering, needs in basis.needs.items():
                order = folder.order[rendering]
                assert list(needs) == sorted(needs, key=order.index)
                found = resolve(state=folder.state(rendering), **basis.query)
                assert set(needs) == {*found.evidence, *_revisions(folder, found.superseded)}
                # 묻는 자리를 고친 문장은 하나도 빠지지 않는다
                direct = _direct_revisions(folder, basis, order)
                assert direct <= set(needs)
                assert item.type == "revise" or not _revisions(folder, needs)
            assert set(item.valid_cells) == _cells(folder, basis.needs)


def _direct_revisions(folder: Folder, basis, order) -> set[str]:
    """묻는 칸, 직책, 사람의 badge와 보고선을 고친 문장. 원자 문장을 훑어 직접 찾는다."""
    slots, found = basis.slots, set()
    for stmt in order:
        statement = folder.statements[stmt]
        told = statement["slots"]
        if basis.subtype == "v-rule" and statement["kind"] == "REV-CELL":
            same = all(told[key] == slots[key] for key in ("place", "role", "verb"))
        elif basis.subtype == "v-bind" and statement["kind"] == "REV-BIND":
            same = (told["place"], told["person"]) == (slots["place"], slots["person"])
        elif basis.subtype in ("v-own", "v-rewire"):
            line = statement["kind"] in ("REV-OWN", "REV-EDGE")
            same = line and told["person"] == slots["person"]
        else:
            same = False
        if same:
            found.add(stmt)
    return found


def _anchors(folder: Folder, basis, rendering: str) -> set[str]:
    """되묻기 문항이 기댈 자리: 질문이 부르는 아는 이름이 처음 나오는 문장, 가장 가까운 것의 지금
    값을 정하는 문장. u2는 그 사람이 그 장소에 들렀다는 문장도 있어야 한다.
    """
    (form,) = question_forms(**basis.query)
    named = {basis.slots[slot] for slot, kind in form.slots.items() if kind in KINDS}
    found = set()
    for name in named:
        told = [s for s in folder.order[rendering] if name in _values(folder.statements[s])]
        found.update(told[:1])
    if basis.subtype == "u2":
        where = basis.slots["person"], basis.slots["place"]
        visits = [
            s for s in folder.order[rendering]
            if (folder.statements[s]["slots"].get("person"),
                folder.statements[s]["slots"].get("place")) == where
        ]  # fmt: skip
        assert folder.statements[visits[0]]["kind"] == "NEUTRAL"
        found.add(visits[0])
    source = nearest_source(state=folder.state(rendering), **basis.query)
    return {*found, *source.evidence, *_revisions(folder, source.superseded)}


KINDS = ("person", "place", "thing")


def _values(statement: dict) -> list:
    return [value for value in statement["slots"].values() if isinstance(value, str)]


def test_unknown_items_need_their_anchors(worlds):  # noqa: F811
    later = 0
    for folder in worlds.values():
        for item in folder.items:
            if item.type != "unknown":
                continue
            basis = folder.basis[item.item_id]
            for rendering, needs in basis.needs.items():
                assert set(needs) == _anchors(folder, basis, rendering)
            assert set(item.valid_cells) == _cells(folder, basis.needs)
            assert basis.needs["obs"] and basis.needs["doc"]
            if item.band:
                later += 1
                smaller = list(TARGETS)[: item.band]
                assert not {f"obs/{tier}" for tier in smaller} & set(item.valid_cells)
                missing = set(basis.needs["obs"]) - {
                    stmt
                    for label in folder.labels["obs"][: folder.cuts["obs"][smaller[-1]]["pieces"]]
                    for stmt in label["stmts"]
                }
                assert missing
            if item.subtype == "u1-far":  # 아는 이름은 새 사람의 윗사람뿐이다
                (first,) = basis.needs["obs"]
                assert basis.slots["superior"] in _values(folder.statements[first])
    assert later == 5 * 6


def test_no_train_ask_back_is_free_of_anchors(train):  # noqa: F811
    """되묻기는 모두 투입이 부른 이름 하나는 부른다. 아무것도 부르지 않는 질문은 그것만으로 되묻기인
    줄 알 수 있다. 근거 글은 비어 있다.
    """
    asked = [item for item in train.items if item.record.type == "unknown"]
    assert len(asked) == 10
    for item in asked:
        assert item.basis.needs["obs"] and item.basis.needs["doc"]
        assert item.oracle_ctx["obs"] == item.oracle_ctx["doc"] == {"min": "", "conflict": None}


def test_an_item_revised_twice_waits_for_the_second_revision(worlds):  # noqa: F811
    found = 0
    for folder in worlds.values():
        for item in folder.items:
            basis = folder.basis[item.item_id]
            twice = _direct_revisions(folder, basis, folder.order["obs"])
            if item.subtype not in ("v-rule", "v-own") or len(twice) < 2:
                continue
            found += 1
            for rendering in ("obs", "doc"):
                order = folder.order[rendering]
                last = max(twice, key=order.index)
                told = folder.statements[last]["slots"]
                assert (told.get("new_outcome") or told.get("new_color")) in (item.gold, None)
                for tier in TARGETS:
                    count = folder.cuts[rendering][tier]["pieces"]
                    labels = folder.labels[rendering][:count]
                    inside = any(last in label["stmts"] for label in labels)
                    assert inside or f"{rendering}/{tier}" not in item.valid_cells
                    asked = folder.cuts[rendering][tier]["item_ids"]
                    assert (item.item_id in asked) == (f"{rendering}/{tier}" in item.valid_cells)
            assert item.item_id in folder.audit["items"]["revised_twice"]
            assert "obs/in" not in item.valid_cells
    assert found >= 1


def test_the_band_is_the_smallest_valid_cell(worlds):  # noqa: F811
    for folder in worlds.values():
        for item in folder.items:
            valid = [n for n, tier in enumerate(TARGETS) if f"obs/{tier}" in item.valid_cells]
            assert item.band == min(valid)
            assert valid == list(range(item.band, 3))


# 작은 세계에서 거르는 이유들 --------------------------------------------------------------

_ROLE_SLOTS = {"place": "Vell", "person": "Orrick"}


@pytest.mark.parametrize(
    ("statements", "query", "reason"),
    [
        (HALL, Query("r-bind", {"place": "Vell", "person": "Nobody"}, "role"), "not-stated"),
        (HALL, Query("v-bind", _ROLE_SLOTS, "role"), "not-revised"),
        (HALL, Query("t-new-entities", {"place": "Vell", "person": "Orrick", "role": "keeper",
                     "verb": "karv", "thing": "sorrel"}, "outcome", new=("person", "thing")),
         "not-new"),
        (HALL, Query("u3", {"place": "Vell", "person": "Orrick", "role": "keeper", "verb": "narp",
                     "thing": "bramit"}, "outcome"), "no-nearest"),
        (HOUSE, Query("u1-near", {"person": "Sefton", "superior": "Maren"}, "color",
                      new=("person",)), "not-new"),
        (HOUSE[:4], Query("c-chain", {"person": "Orrick"}, "color"), "not-stated"),
    ],
)  # fmt: skip
def test_questions_that_cannot_be_asked(statements, query, reason):
    with pytest.raises(Refused, match=f"^{reason}$"):
        reader_of(*statements).check(query)


def test_an_anchor_that_only_one_rendering_tells_is_refused():
    """기댈 자리가 문서에만 있으면 관측에서는 기댈 것이 없는 채로 모든 칸에서 묻게 된다."""
    slots = {"person": "Nobody", "superior": "Maren"}
    asked = Query("u1-far", slots, "color", new=("person",))
    both = reader_of(*HALL, ("NEUTRAL", {"place": "Dorn", "person": "Maren"}))
    assert both.check(asked).needs == {"obs": ("S5",), "doc": ("S5",)}
    neither = reader_of(*HALL)
    assert neither.check(asked).needs == {"obs": (), "doc": ()}
    for told, silent in (("doc", "obs"), ("obs", "doc")):
        reader = Reader({told: both.axes[told], silent: neither.axes[silent]})
        with pytest.raises(Refused, match="^no-anchor$"):
            reader.check(asked)


def test_a_fact_revised_later_is_not_asked_as_recall():
    role = {"place": "Vell", "person": "Orrick", "old_role": "keeper", "new_role": "scribe"}
    reader = reader_of(*HALL, ("REV-BIND", role | {"mode": "explicit"}))
    with pytest.raises(Refused, match="^revised$"):
        reader.check(Query("r-bind", _ROLE_SLOTS, "role"))
    found = reader.check(Query("v-bind", _ROLE_SLOTS, "role"))
    assert (found.gold, found.needs["obs"]) == ("scribe", ("S5",))


# --- 문항의 바탕(기준 5) -------------------------------------------------------------------


def test_the_basis_file_follows_the_item_file(worlds):  # noqa: F811
    for folder in worlds.values():
        lines = (folder.path / ITEM_BASIS_FILE).read_text(encoding="utf-8").splitlines()
        records = [json.loads(line) for line in lines]
        assert [r["item_id"] for r in records] == [item.item_id for item in folder.items]
        for record, item in zip(records, folder.items, strict=True):
            assert set(record) == {"item_id", "query", "needs"}
            assert set(record["query"]) == {"subtype", "slots", "value_domain"}
            assert set(record["needs"]) == {"obs", "doc"}
            assert record["query"]["subtype"] == item.subtype
            assert record["query"]["value_domain"] == item.value_domain
            for rendering, needs in record["needs"].items():
                assert set(needs) <= set(folder.order[rendering])
            assert _cells(folder, record["needs"]) == set(item.valid_cells)
            by_function = {
                f"{rendering}/{tier}"
                for rendering, needs in record["needs"].items()
                for tier in cells_holding(
                    needs,
                    [label["stmts"] for label in folder.labels[rendering]],
                    {tier: cut["pieces"] for tier, cut in folder.cuts[rendering].items()},
                )
            }
            assert by_function == set(item.valid_cells)


def test_the_basis_is_counted_in_the_world_hash_and_hidden_from_the_learner(worlds):  # noqa: F811
    for folder in worlds.values():
        manifest = files.read_world_manifest(folder.path)
        assert ITEM_BASIS_FILE in manifest["files"]
        assert ITEM_BASIS_FILE.startswith("oracle/")
        names = [name for name in manifest["files"] if name.startswith("learner/")]
        learner = "".join((folder.path / name).read_text(encoding="utf-8") for name in names)
        assert len(names) == 5
        assert not re.search(r'"(needs|query|slots|subtype|gold|evidence_stmts|stmts)"', learner)
        assert not re.search(r"\bc\d\d-[a-z]\d", learner)  # 문장 id


def test_cells_holding_by_hand():
    pieces, cuts = [["a", "b"], ["c"], ["a", "d"]], {"in": 1, "near": 2, "over2": 3}
    assert cells_holding(["a"], pieces, cuts) == ("in", "near", "over2")
    assert cells_holding(["a", "c"], pieces, cuts) == ("near", "over2")
    assert cells_holding(["d"], pieces, cuts) == ("over2",)
    assert cells_holding([], pieces, cuts) == ("in", "near", "over2")
    assert cells_holding(["d"], pieces, {"in": 1, "near": 2}) == ()
    with pytest.raises(ValueError, match="'x'"):
        cells_holding(["a", "x"], pieces, cuts)


@pytest.fixture
def copy(tmp_path, worlds):  # noqa: F811
    folder = next(iter(worlds.values()))
    shutil.copytree(folder.path, tmp_path / "world")
    return tmp_path / "world"


def _broken_lines(lines: list[dict]) -> dict[str, list[dict]]:
    first, second, *rest = lines
    stray = {**second, "item_id": "0" * 12}
    query = {**first["query"], "slots": {**first["query"]["slots"], "verb": "x", "thing": "y"}}
    return {
        "unknown key": [{**first, "note": "x"}, second, *rest],
        "unknown key in the query": [
            {**first, "query": {**first["query"], "gold": "x"}}, second, *rest,
        ],
        "unknown rendering": [{**first, "needs": {**first["needs"], "raw": []}}, second, *rest],
        "missing key": [{"item_id": first["item_id"], "query": first["query"]}, second, *rest],
        "slots of no question": [{**first, "query": query | {"subtype": "r-edge"}}, second, *rest],
        "used twice": [first, first, *rest],
        "not in the item file": [first, stray, *rest],
        "do not follow": [second, first, *rest],
        "one line less": [second, *rest],
    }  # fmt: skip


_CASES = [
    "unknown key", "unknown key in the query", "unknown rendering", "missing key",
    "slots of no question", "used twice", "not in the item file", "do not follow", "one line less",
]  # fmt: skip


@pytest.mark.parametrize("case", _CASES)
def test_reading_a_broken_basis_is_refused(copy, case):
    path = copy / ITEM_BASIS_FILE
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert len(read_item_basis(copy)) == 66
    broken = _broken_lines(lines)
    assert list(broken) == _CASES
    path.write_text("".join(json.dumps(line) + "\n" for line in broken[case]), encoding="utf-8")
    says = case if case in ("used twice", "not in the item file", "do not follow") else "item basis"
    with pytest.raises(FormatError, match=says):
        read_item_basis(copy)


def test_reading_a_cut_basis_file_is_refused(copy):
    path = copy / ITEM_BASIS_FILE
    path.write_bytes(path.read_bytes()[:-1])
    with pytest.raises(FormatError, match="no newline"):
        read_item_basis(copy)


def test_writing_a_broken_basis_is_refused(copy):
    records = read_item_basis(copy)
    path = copy / ITEM_BASIS_FILE
    before = path.read_bytes()
    first, second, *rest = records
    stray = dataclasses.replace(second, item_id="0" * 12)
    no_question = dataclasses.replace(first, slots={"room": "x"})
    another_key = dataclasses.replace(first, needs={**first.needs, "raw": ()})
    for says, broken in {
        "used twice": [first, first, *rest],
        "not in the item file": [first, stray, *rest],
        "do not follow": [second, first, *rest],
        "has no": [no_question, second, *rest],
        "raw": [another_key, second, *rest],
    }.items():
        with pytest.raises(FormatError, match=says):
            write_item_basis(copy, broken)
        assert path.read_bytes() == before
    with pytest.raises(FormatError, match="item basis"):
        ItemBasis.from_record({**first.to_record(), "note": "x"})
    write_item_basis(copy, records)
    assert path.read_bytes() == before


@pytest.mark.parametrize("subtype", ["t-premise", "t-override", "u1-far", "u1-near"])
def test_a_premise_that_tells_a_color_is_refused(subtype):
    """전제는 두 사람만 말한다. 색을 함께 말하는 줄은 읽지도 쓰지도 않는다."""

    def record(**colors: str) -> dict:
        slots = {"person": "Jaxen", "superior": "Mirru", **colors}
        query = {"subtype": subtype, "slots": slots, "value_domain": "color"}
        return {"item_id": "0" * 12, "query": query, "needs": {"obs": [], "doc": []}}

    assert ItemBasis.from_record(record()).slots == {"person": "Jaxen", "superior": "Mirru"}
    for colors in ({"superior_color": "violet"}, {"own_color": "teal", "superior_color": "ochre"}):
        with pytest.raises(FormatError, match="item basis"):
            ItemBasis.from_record(record(**colors))

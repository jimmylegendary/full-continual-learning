"""재는 스크립트(measure_worlds.py)의 수를 손 셈과 견준다.

세계는 여기서 JSON으로 직접 쓴 작은 폴더다(관측 조각 다섯, 문서 셋, 문항 열셋). 생성기도 감사도 쓰지
않는다. 기대값은 아래의 글을 읽고 손으로 셌고, 셈을 시험 옆에 적었다. 계약의 형식 검사를 받는 세계가
아니라 스크립트가 읽는 자리만 있는 세계다.
"""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

import pytest

from fcl.bench.data.splits import first_seeds

SCRIPT = Path(__file__).parents[2] / "research/p0/2026-12-31-world-1-2/measure_worlds.py"
DEV, NEXT = first_seeds("dev", 2)
(TRAIN,) = first_seeds("train", 1)
OUTCOMES = ("glowed", "froze", "rang", "sank")
ROLES = ("keeper", "courier", "warden", "miller")

# --- 투입 ------------------------------------------------------------------------------

OBS = (
    "[Day 1] Vell hall. Torvane is a keeper. Quillon the keeper blenked the drell. "
    "The drell glowed.",
    "[Day 2] Sarn house. Dexil heads Sarn house and holds the ochre badge. "
    "Mirru answers to Dexil and holds the violet badge.",
    "[Day 3] Ormic hall. Wenlo is a courier. Wenlo the courier blenked the sorrit. "
    "The sorrit froze.",
    "[Day 4] Sarn house. Torvi answers to Mirru. Kesan answers to Vorrel.",
    "[Day 5] Ormic hall. Torvane arrived early.",
)
# 규칙의 결과는 원형으로만 나온다(Ormic의 freeze). Sarn의 문서는 violet을 ochre보다 먼저 말한다
DOC = (
    "Ledger of Vell hall\nEntered on Day 1.\n\nRoster.\nTorvane is a keeper.\n\n"
    "Customs of Vell hall.\nA keeper who blenks anything makes that thing glow.\n\n"
    "Chronicle.\nDay 1: Quillon the keeper blenked the drell, and the drell glowed.",
    "Roll of Sarn house\nEntered on Day 4.\n\nRoll.\n"
    "Mirru answers to Dexil and holds the violet badge.\n"
    "Dexil heads Sarn house and holds the ochre badge.\n"
    "Torvi answers to Mirru.\nKesan answers to Vorrel.",
    "Ledger of Ormic hall\nEntered on Day 5.\n\nRoster.\nWenlo is a courier.\n\n"
    "Customs of Ormic hall.\nA courier who blenks anything makes that thing freeze.\n\n"
    "Chronicle.\nDay 5: Torvane arrived early.",
)
OBS_STMTS = (("a1", "a2"), ("b1", "b2"), ("c1", "c2"), ("b3", "b4"), ("c3",))
DOC_STMTS = (("a1", "a3", "a2"), ("b2", "b1", "b3", "b4"), ("c1", "c4", "c3"))
CUTS = {"obs": {"in": 3, "near": 4, "over2": 5}, "doc": {"in": 1, "near": 2, "over2": 3}}


def _edge(person: str, superior: str, own_color: str | None = None):
    slots = {"place": "Sarn", "person": person, "superior": superior, "own_color": own_color}
    return "EDGE", "sarn", slots


STATEMENTS = {
    "a1": ("BIND", "vell", {"place": "Vell", "person": "Torvane", "role": "keeper"}),
    "a2": ("INST", "vell", {"place": "Vell", "person": "Quillon", "role": "keeper",
                            "verb": "blenk", "thing": "drell", "outcome": "glowed"}),
    "a3": ("CELL", "vell", {"place": "Vell", "role": "keeper", "verb": "blenk",
                            "outcome": "glowed"}),
    "b1": ("HEAD", "sarn", {"place": "Sarn", "person": "Dexil", "color": "ochre"}),
    "b2": _edge("Mirru", "Dexil", "violet"),
    "b3": _edge("Torvi", "Mirru"),
    "b4": _edge("Kesan", "Vorrel"),
    "c1": ("BIND", "ormic", {"place": "Ormic", "person": "Wenlo", "role": "courier"}),
    "c2": ("INST", "ormic", {"place": "Ormic", "person": "Wenlo", "role": "courier",
                             "verb": "blenk", "thing": "sorrit", "outcome": "froze"}),
    "c3": ("NEUTRAL", "ormic", {"place": "Ormic", "person": "Torvane"}),
    "c4": ("CELL", "ormic", {"place": "Ormic", "role": "courier", "verb": "blenk",
                             "outcome": "froze"}),
}  # fmt: skip

# --- 문항 ------------------------------------------------------------------------------

_TYPE = {"r": "recall", "v": "revise", "t": "transfer", "u": "unknown"}
_EVENT = (
    "In {place} hall, {person}, a {role} by trade, {verb}ed a {thing}. What did the {thing} do?"
)


def item(name, subtype, family, domain, band, question, options, gold=None, **slots):
    """문항 하나. gold가 없으면 되묻기다. 관측에서는 band의 칸부터, 문서에서는 over2에서만 유효하다."""
    text = question.format(**slots)
    tiers = ("in", "near", "over2")[band:]
    record = {
        "item_id": name, "type": _TYPE[subtype[0]], "subtype": subtype, "family": family,
        "value_domain": domain, "question": text, "options": [*options, "not stated"],
        "gold": gold or "not stated", "answerable": gold is not None, "band": band,
        "valid_cells": [*(f"obs/{tier}" for tier in tiers), "doc/over2"],
    }  # fmt: skip
    query = {"subtype": subtype, "slots": slots, "value_domain": domain}
    return record, {"item_id": name, "query": query, "needs": {"obs": [], "doc": []}}


_SERVES = "Say {person} serves {superior}. What colour is {person}'s badge?"
_JOB = "Which job does {person} have at {place} hall?"
ITEMS = (
    item("i01", "r-inst", "F1", "outcome", 0,
         "What did the {thing} do after {person} had {verb}ed that {thing} in {place} hall?",
         OUTCOMES, "glowed", place="Vell", person="Quillon", verb="blenk", thing="drell"),
    # Torvane은 Vell의 사람이고 Ormic에 들른 기록이 다섯째 조각에 있다
    item("i02", "u2", "F1", "role", 2, _JOB, ROLES, place="Ormic", person="Torvane"),
    # Quillon과 Ormic은 어느 조각에도 함께 없다
    item("i03", "u2", "F1", "role", 0, _JOB, ROLES, place="Ormic", person="Quillon"),
    item("i04", "t-premise", "F2", "color", 1,
         "If {person} is placed under {superior}, which colour does {person} show?",
         ("violet", "ochre", "teal", "jade"), "violet", person="Jaxen", superior="Torvi"),
    item("i05", "t-override", "F2", "color", 0, _SERVES,
         ("ochre", "violet", "teal", "slate"), "violet", person="Jaxen", superior="Mirru"),
    item("i06", "u1-far", "F2", "color", 1, _SERVES,
         ("ochre", "violet", "teal", "jade"), person="Mirren", superior="Vorrel"),
    item("i07", "t-new-entities", "F1", "outcome", 0, _EVENT,
         ("glowed", "sank", "froze", "hummed"), "froze",
         place="Ormic", person="Perrik", role="courier", verb="blenk", thing="nerv"),
    item("i08", "u4", "F3", "person", 0, "Who stood just ahead of {person} in the queue?",
         ("Torvane", "Quillon", "Dexil", "Mirru"), person="Wenlo"),
    item("i09", "r-edge", "F2", "person", 1,
         "{person} has joined the queue. Who stands one level over {person} on the family chart?",
         ("Dexil", "Mirru", "Wenlo", "Quillon"), "Mirru", person="Torvi"),
    item("i10", "u3", "F1", "outcome", 0, _EVENT, ("glowed", "rang", "sank", "hummed"),
         place="Vell", person="Quillon", role="courier", verb="blenk", thing="drell"),
    item("i11", "u3", "F2", "color", 1, "Which badge does {person} wear?",
         ("ochre", "violet", "teal", "jade"), person="Kesan"),
    item("i12", "v-rule", "F1", "outcome", 0,
         "At {place} hall, some {role} {verb}s one {thing}. What does the {thing} do?",
         ("froze", "glowed", "rang", "hummed"), "glowed",
         place="Vell", role="keeper", verb="blenk", thing="drell"),
    # Vell에는 glowed만 나온다. 정답 sank는 Vell과 함께 나오지 않는다
    item("i13", "t-new-entities", "F1", "outcome", 0, _EVENT,
         ("glowed", "sank", "rang", "hummed"), "sank",
         place="Vell", person="Perrik", role="courier", verb="blenk", thing="nerv"),
)  # fmt: skip


def _write(path: Path, records) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")


def write_world(
    root: Path, name: str, split: str = "dev", seed: int = DEV, version: str = "fcl-world-1.2",
    items=ITEMS,
) -> Path:  # fmt: skip
    """세계 폴더 하나. 스크립트가 읽는 파일만 쓴다."""
    folder = root / name
    labels = []
    for rendering, texts, stmts in (("obs", OBS, OBS_STMTS), ("doc", DOC, DOC_STMTS)):
        _write(folder / f"learner/stream.{rendering}.jsonl", [{"text": text} for text in texts])
        labels += [{"rendering": rendering, "stmts": list(told)} for told in stmts]
    cuts = {
        rendering: {tier: {"pieces": count, "item_ids": []} for tier, count in tiers.items()}
        for rendering, tiers in CUTS.items()
    }
    statements = [
        {"stmt": stmt, "kind": kind, "context": context, "day": 1, "slots": slots}
        for stmt, (kind, context, slots) in STATEMENTS.items()
    ]
    _write(folder / "learner/cuts.json", [cuts])
    _write(folder / "oracle/pieces.jsonl", labels)
    _write(folder / "oracle/world.json", [{"contexts": [], "statements": statements}])
    _write(folder / "oracle/items.jsonl", [record for record, _ in items])
    _write(folder / "oracle/item_basis.jsonl", [basis for _, basis in items])
    manifest = {"split": split, "seed": seed, "generator_version": version}
    _write(folder / "world_manifest.json", [manifest])
    return folder


def run(worlds: Path, out: Path, *more: str) -> subprocess.CompletedProcess:
    command = [sys.executable, "-I", str(SCRIPT), "--worlds", str(worlds), "--out", str(out)]
    return subprocess.run([*command, *more], capture_output=True, text=True, check=False)


def measured(tmp_path: Path, *more: str) -> dict:
    out = tmp_path / "values.json"
    done = run(tmp_path / "worlds", out, *more)
    assert done.returncode == 0, done.stderr
    return json.loads(out.read_text(encoding="utf-8"))["splits"]


def refused(tmp_path: Path, says: str, *more: str) -> None:
    out = tmp_path / "values.json"
    done = run(tmp_path / "worlds", out, *more)
    assert (done.returncode, says in done.stderr) == (2, True), done.stderr
    assert not out.exists()


@pytest.fixture(scope="module")
def dev(tmp_path_factory) -> dict:
    root = tmp_path_factory.mktemp("measure")
    write_world(root / "worlds", "dev-a")
    return measured(root)["dev"]


# --- 규칙의 수 --------------------------------------------------------------------------


def _hold(cell: dict) -> dict:
    """규칙 → (되묻기에서 보류, 되묻기 수, 답 가능에서 보류, 답 가능 수, 차)."""
    return {
        rule: (row["ask_back"]["held"], row["ask_back"]["items"], row["answerable"]["held"],
               row["answerable"]["items"], row["difference"])
        for rule, row in cell["hold"].items()
    }  # fmt: skip


def test_the_four_rules_and_any(dev):
    """in 칸의 되묻기는 i03, i08, i10이고 답 가능한 것은 i01, i05, i07, i12, i13이다. 걸리는 것:

    queue-words i08, new-name i05(Jaxen), apart i03, known-person-role i10(Quillon과 courier).
    near에서 되묻기 i06, i11과 답 가능한 i04, i09가 든다: queue-words에 i09, new-name에 i04와 i06이
    더 걸린다. over2에서 드는 i02는 다섯째 조각에 Torvane과 Ormic이 함께 있어 어디에도 걸리지 않는다.
    """
    assert _hold(dev["cells"]["obs/in"]) == {
        "queue-words": (1, 3, 0, 5, "1/3"),
        "new-name": (0, 3, 1, 5, "-1/5"),
        "apart": (1, 3, 0, 5, "1/3"),
        "known-person-role": (1, 3, 0, 5, "1/3"),
        "any": (3, 3, 1, 5, "4/5"),
    }
    assert _hold(dev["cells"]["obs/near"]) == {
        "queue-words": (1, 5, 1, 7, "2/35"),
        "new-name": (1, 5, 2, 7, "-3/35"),
        "apart": (1, 5, 0, 7, "1/5"),
        "known-person-role": (1, 5, 0, 7, "1/5"),
        "any": (4, 5, 3, 7, "13/35"),
    }
    last = {
        "queue-words": (1, 6, 1, 7, "1/42"),
        "new-name": (1, 6, 2, 7, "-5/42"),
        "apart": (1, 6, 0, 7, "1/6"),
        "known-person-role": (1, 6, 0, 7, "1/6"),
        "any": (4, 6, 3, 7, "5/21"),
    }
    assert _hold(dev["cells"]["obs/over2"]) == last
    assert _hold(dev["cells"]["doc/over2"]) == last


def test_a_cell_without_items_has_no_difference(dev):
    for cell in ("doc/in", "doc/near"):
        found = dev["cells"][cell]
        assert set(_hold(found).values()) == {(0, 0, 0, 0, None)}
        assert found["question_gold"] == {"items": 0, "told": 0}
        assert found["cue"] == {"items": 0, "points": "0"}
        assert {row["share"] for row in found["forms"].values()} == {None}


def test_the_eight_form_bundles(dev):
    """superior(i09)와 queue(i08)는 slot이 같아 한 묶음이다. 장소가 없는 사건을 묻는 문항은 없다."""
    found = {
        form: (row["ask_back"], row["items"], row["share"])
        for form, row in dev["cells"]["obs/over2"]["forms"].items()
    }
    assert found == {
        "happened": (0, 1, "0"),
        "happened-role": (1, 3, "1/3"),
        "happened-no-place": (0, 0, None),
        "rule": (0, 1, "0"),
        "role": (2, 2, "1"),
        "superior+queue": (1, 2, "1/2"),
        "badge": (1, 1, "1"),
        "premise": (1, 3, "1/3"),
    }


def test_values_that_come_with_the_names_of_the_question(dev):
    """문항마다의 점수.

    - i05(Mirru): 둘째 조각에 ochre와 violet이 있다. 1/2
    - i07(Ormic): 관측에는 froze, 문서에는 그 원형 freeze만 있다. 둘 다 1
    - i13(Vell): glowed만 있고 정답 sank는 없다. 0
    - i04(Torvi): 관측의 조각에는 색이 없다. 1/4. 문서에는 violet과 ochre가 있다. 1/2
    """
    cue = {name: cell["cue"] for name, cell in dev["cells"].items()}
    assert cue["obs/in"] == {"items": 3, "points": "3/2"}  # 1/2 + 1 + 0
    assert cue["obs/near"] == cue["obs/over2"] == {"items": 4, "points": "7/4"}
    assert cue["doc/over2"] == {"items": 4, "points": "2"}  # 1/2 + 1/2 + 1 + 0


def test_no_transfer_question_tells_its_gold(dev):
    asked = {name: cell["question_gold"] for name, cell in dev["cells"].items()}
    assert asked["obs/in"] == {"items": 3, "told": 0}
    assert asked["obs/over2"] == asked["doc/over2"] == {"items": 4, "told": 0}


# --- 칸과 상관없는 수 ---------------------------------------------------------------------


def test_the_counts_over_the_whole_world(dev):
    assert dev["ask_back"] == {
        "0": {"happened-role": 1, "queue": 1, "role": 1},
        "1": {"badge": 1, "premise": 1},
        "2": {"role": 1},
    }
    (world,) = dev["by_world"]
    assert (world["world"], world["seed"]) == ("dev-a", DEV)
    assert world["ask_back"] == [
        [0, "happened-role", "u3"], [0, "queue", "u4"], [0, "role", "u2"],
        [1, "badge", "u3"], [1, "premise", "u1-far"], [2, "role", "u2"],
    ]  # fmt: skip
    assert dev["recall"] == {
        "r-edge": {"items": 1, "per_world": "1"}, "r-inst": {"items": 1, "per_world": "1"},
    }  # fmt: skip
    assert dev["gold_positions"] == {
        "recall": [1, 1, 0, 0],  # i01 첫째, i09 둘째
        "revise": [0, 1, 0, 0],  # i12
        "transfer": [1, 2, 1, 0],  # i04 첫째, i05와 i13 둘째, i07 셋째
    }


def test_the_first_color_of_the_house(dev):
    """관측에서 Sarn의 첫 색은 ochre(b1), 문서에서는 violet(b2)이다. i04와 i05의 정답은 violet이다."""
    assert dev["first_color"] == {
        "obs": {"items": 2, "hits": 0, "share": "0"},
        "doc": {"items": 2, "hits": 2, "share": "1"},
    }


def test_templates_are_told_apart_by_blanking_the_slots(dev):
    found = {
        (row["form"], row["template"]): (row["items"], row["ask_back"], row["gold_positions"])
        for row in dev["templates"]
    }
    assert len(found) == 9
    assert found["happened-role", _EVENT] == (3, 1, [0, 1, 1, 0])  # i07, i10, i13
    assert found["premise", _SERVES] == (2, 1, [0, 1, 0, 0])  # i05, i06
    assert found["role", _JOB] == (2, 2, [0, 0, 0, 0])  # i02, i03
    rule = "At {place} hall, some {role} {verb}s one {thing}. What does the {thing} do?"
    assert found["rule", rule] == (1, 0, [0, 1, 0, 0])


def test_values_beside_the_question(dev):
    """유효한 칸 어디서든 질문의 개체와 한 조각에 나온 값 선택지의 수(0~4)마다의 문항 수."""
    assert dev["beside"] == {
        # i04, i05와 되묻기 i06, i11: Sarn의 문서에 ochre와 violet이 있다
        "color": {"answerable": [0, 0, 2, 0, 0], "ask_back": [0, 0, 2, 0, 0]},
        # i01, i07, i12, i13과 되묻기 i10: 장소마다 결과가 하나다
        "outcome+place": {"answerable": [0, 4, 0, 0, 0], "ask_back": [0, 1, 0, 0, 0]},
        # i09: Dexil과 Mirru. i08: Wenlo와 함께 나온 사람은 문서의 Torvane 하나다
        "person": {"answerable": [0, 0, 1, 0, 0], "ask_back": [0, 1, 0, 0, 0]},
        # i02와 i03: keeper(Vell)와 courier(Ormic)
        "role+place": {"answerable": [0, 0, 0, 0, 0], "ask_back": [0, 0, 2, 0, 0]},
    }


# --- 모집단의 규칙 -----------------------------------------------------------------------


def test_the_output_begins_with_what_was_measured(tmp_path):
    """분할을 섞지 않고, 분할마다 분할, 판, 쓴 세계의 수와 이름이 맨 앞에 온다."""
    write_world(tmp_path / "worlds", "dev-a")
    write_world(tmp_path / "worlds", "dev-b", seed=NEXT)
    write_world(tmp_path / "worlds/more", "train-a", split="train", seed=TRAIN)
    found = measured(tmp_path)
    assert list(found) == ["dev", "train"]
    head = {split: list(values.items())[:5] for split, values in found.items()}
    assert head["dev"] == [
        ("split", "dev"), ("generator_version", "fcl-world-1.2"), ("world_count", 2),
        ("worlds", ["dev-a", "dev-b"]), ("seeds", [DEV, NEXT]),
    ]  # fmt: skip
    assert [value for _, value in head["train"]] == [
        "train", "fcl-world-1.2", 1, ["train-a"], [TRAIN],
    ]  # fmt: skip
    # 같은 세계 둘이면 수는 두 배이고 몫은 그대로다
    assert _hold(found["dev"]["cells"]["obs/in"])["any"] == (6, 6, 2, 10, "4/5")
    assert found["dev"]["cells"]["obs/in"]["cue"] == {"items": 6, "points": "3"}
    assert _hold(found["train"]["cells"]["obs/in"])["any"] == (3, 3, 1, 5, "4/5")


def test_only_the_asked_seeds_are_used(tmp_path):
    write_world(tmp_path / "worlds", "dev-a")
    write_world(tmp_path / "worlds", "dev-b", seed=NEXT)
    write_world(tmp_path / "worlds", "train-a", split="train", seed=TRAIN)
    found = measured(tmp_path, "--seeds", f"{NEXT}:1")
    assert {split: values["worlds"] for split, values in found.items()} == {"dev": ["dev-b"]}


def test_a_missing_seed_is_refused(tmp_path):
    write_world(tmp_path / "worlds", "dev-a")
    refused(tmp_path, f"no world: [{NEXT}]", "--seeds", f"{DEV}:2")


def test_two_versions_in_a_split_are_refused(tmp_path):
    write_world(tmp_path / "worlds", "dev-a")
    write_world(tmp_path / "worlds", "dev-b", seed=NEXT, version="fcl-world-1.1")
    refused(tmp_path, "2 versions: ['fcl-world-1.1', 'fcl-world-1.2']")
    # 두 판이 다른 분할에 있으면 섞이지 않는다
    write_world(tmp_path / "apart/worlds", "dev-a")
    write_world(tmp_path / "apart/worlds", "t", split="train", seed=TRAIN, version="fcl-world-1.1")
    found = measured(tmp_path / "apart")
    assert [values["generator_version"] for values in found.values()] == [
        "fcl-world-1.2", "fcl-world-1.1",
    ]  # fmt: skip


def test_the_same_world_twice_is_refused(tmp_path):
    write_world(tmp_path / "worlds", "dev-a")
    write_world(tmp_path / "worlds", "dev-b")
    refused(tmp_path, f"two worlds of the seeds [{DEV}]")


def test_an_empty_folder_is_refused(tmp_path):
    (tmp_path / "worlds").mkdir()
    refused(tmp_path, "no world to measure")


def test_an_existing_output_is_refused(tmp_path):
    write_world(tmp_path / "worlds", "dev-a")
    out = tmp_path / "values.json"
    out.write_text("kept", encoding="utf-8")
    done = run(tmp_path / "worlds", out)
    assert (done.returncode, "already exists" in done.stderr) == (2, True)
    assert out.read_text(encoding="utf-8") == "kept"


def test_the_slots_of_the_edition_before(tmp_path):
    """앞 판의 전제에는 색의 slot이 하나 더 있다. 빼고 premise로 센다. u1은 실제 slot대로 센다."""
    told = "Say {person} serves {superior}, who wears the {superior_color} badge. Which is worn?"
    kept = "Say {person} serves {superior} but owns the {own_color} badge. Which is worn?"
    colors = ("violet", "ochre", "teal", "jade")
    items = (
        item("i01", "t-premise", "F2", "color", 0, told, colors, "violet",
             person="Jaxen", superior="Mirru", superior_color="violet"),
        item("i02", "t-override", "F2", "color", 0, kept, colors, "jade",
             person="Jaxen", superior="Mirru", own_color="jade"),
        item("i03", "u1-near", "F2", "color", 0, "Which badge does {person} wear?", colors,
             person="Mirra"),
        item("i04", "u1-far", "F2", "person", 0, "Who is directly above {person}?",
             ("Dexil", "Mirru", "Torvi", "Kesan"), person="Jaxen"),
        item("i05", "u1-far", "F1", "role", 0, _JOB, ROLES, place="Vell", person="Jaxen"),
        # 어느 꼴에도 들지 않는 문항은 slot의 이름으로 남는다
        item("i06", "u1-far", "F1", "outcome", 0, "What if {person} {verb}s?", OUTCOMES,
             person="Jaxen", verb="blenk"),
    )  # fmt: skip
    write_world(tmp_path / "worlds", "dev-a", version="fcl-world-1.1", items=items)
    cell = measured(tmp_path)["dev"]["cells"]["obs/in"]
    asked = {form: (row["ask_back"], row["items"]) for form, row in cell["forms"].items()}
    assert {form: count for form, count in asked.items() if count != (0, 0)} == {
        "premise": (0, 2), "badge": (1, 1), "superior+queue": (1, 1), "role": (1, 1),
        "F1:outcome:person+verb": (1, 1),
    }  # fmt: skip
    # 두 전제 모두 정답의 색을 질문이 말한다. 그래서 새 이름이 있어도 new-name에 걸리지 않는다
    assert cell["question_gold"] == {"items": 2, "told": 2}
    assert _hold(cell)["new-name"] == (4, 4, 0, 2, "1")


# --- 스크립트의 글 -----------------------------------------------------------------------


def test_the_script_stands_alone():
    """표준 라이브러리만 부르고(fcl도 부르지 않는다), 저장소 밖의 경로가 글에 없다."""
    text = SCRIPT.read_text(encoding="utf-8")
    called = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Import):
            called |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0
            called.add(node.module.split(".")[0])
    assert called and called <= sys.stdlib_module_names
    assert "importlib" not in called and "__import__" not in text
    assert not [root for root in ("/home", "/mnt", "/dev/", "/root", "/tmp") if root in text]

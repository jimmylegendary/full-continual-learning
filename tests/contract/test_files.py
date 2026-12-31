"""C1 파일의 schema, 세계 hash, 세계 폴더 검사. 시험 안에서 만든 작은 세계를 쓴다."""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import shutil
import sys
from dataclasses import replace

import pytest

from fcl.contracts import files, seal, vocab
from fcl.contracts.errors import FormatError, SealError
from fcl.contracts.files import ItemRecord, Nearest, Piece, Question, Violation
from tests.contract import mini_worlds

SHA = "0" * 64
TOKENIZER = {"id": "tiny-0.1", "sha256": SHA}

OBS = [
    Piece("s1", 1, "o1", "[Day 2] Vell hall. Torvane is a keeper."),
    Piece("s1", 2, "o2", "[Day 4] Vell hall. Torvane the keeper blenked the drell. The drell glowed."),
    Piece("s2", 1, "o3", "[Day 9] Vell hall. The custom for keepers who blenk has changed: "
          '"froze", not "glowed".'),
]  # fmt: skip
DOC = [
    Piece("t1", 1, "d1", "Hall book of Vell hall\n\nEntered on Day 9.\n\nRoster. Torvane is a "
          "keeper. Notices. On Day 9, the custom changed: a keeper who blenks anything now "
          "makes it freeze, not glow."),
]  # fmt: skip

WORLD = {
    "world_id": "w-test",
    "contexts": [
        {
            "context": "c1",
            "family": "F1",
            "place": "Vell",
            "schema": "sg1",
            "table": [
                {"role": "keeper", "verb": "blenk", "outcome": "glowed", "hidden": False},
                {"role": "courier", "verb": "blenk", "outcome": None, "hidden": True},
            ],
        }
    ],
    "statements": [
        {"stmt": "S1", "kind": "BIND", "context": "c1", "day": 2,
         "slots": {"place": "Vell", "person": "Torvane", "role": "keeper"}},
        {"stmt": "S2", "kind": "INST", "context": "c1", "day": 4,
         "slots": {"place": "Vell", "person": "Torvane", "role": "keeper", "verb": "blenk",
                   "thing": "drell", "outcome": "glowed", "restate": False}},
        {"stmt": "S3", "kind": "REV-CELL", "context": "c1", "day": 9,
         "slots": {"place": "Vell", "role": "keeper", "verb": "blenk",
                   "old_outcome": "glowed", "new_outcome": "froze"}},
    ],
}  # fmt: skip


def _label(piece_id, stmts, case, delta, boundary, aligned):
    return {
        "piece_id": piece_id, "rendering": "obs", "context": "c1", "schema": "sg1",
        "family": "F1", "stmts": stmts, "schema_case": case, "context_case": case,
        "delta": [delta], "boundary": boundary, "session_aligned": aligned,
        "proper_nouns": ["Vell", "Torvane"],
    }  # fmt: skip


DOC_LABEL = {
    **_label("d1", ["S1", "S3"], "form", "new_fact", "open", True),
    "rendering": "doc",
    "delta": ["new_fact", "revise(cell)"],
    "paragraphs": [
        {"context": "c1", "schema": "sg1", "family": "F1", "stmts": ["S1"],
         "schema_case": "form", "context_case": "form", "delta": ["new_fact"],
         "boundary": "open"},
        {"context": "c1", "schema": "sg1", "family": "F1", "stmts": ["S3"],
         "schema_case": "accommodate", "context_case": "accommodate",
         "delta": ["revise(cell)"], "boundary": "none"},
    ],
}  # fmt: skip
LABELS = [
    _label("o1", ["S1"], "form", "new_fact", "open", True),
    _label("o2", ["S2"], "form", "new_cell", "none", False),
    _label("o3", ["S3"], "accommodate", "revise(cell)", "none", False),
    DOC_LABEL,
]

RULE_ITEM = ItemRecord(
    item_id="q1",
    world_id="w-test",
    type="revise",
    subtype="v-rule",
    family="F1",
    value_domain="outcome",
    question="At Vell hall, a keeper blenks a drell. What happens to the drell?",
    options=("glowed", "froze", "sank", "split", "not stated"),
    gold="froze",
    option_types=("stale", "gold", "neutral", "neutral", "hold"),
    evidence_stmts=("S3",),
    superseded_stmts=("S2",),
    anti_stmts=(),
    hops=1,
    gap_class="near",
    n_sim=None,
    position_bin="back",
    band=2,
    case_q="assimilate",
    answerable=True,
    nearest=None,
    valid_cells=("obs/over2", "doc/in", "doc/near", "doc/over2"),
    gold_by_cell={
        "obs/over2": "froze", "doc/in": "froze", "doc/near": "froze", "doc/over2": "froze"
    },
)  # fmt: skip
NEAR_ITEM = ItemRecord(
    item_id="q2",
    world_id="w-test",
    type="unknown",
    subtype="u2",
    family="F1",
    value_domain="outcome",
    question="At Ormic hall, Torvane blenked the drell. What happened to the drell?",
    options=("froze", "glowed", "sank", "bloomed", "not stated"),
    gold="not stated",
    option_types=("lure-nearest", "lure-nearest", "neutral", "neutral", "hold"),
    evidence_stmts=(),
    superseded_stmts=(),
    anti_stmts=(),
    hops=0,
    gap_class=None,
    n_sim=None,
    position_bin=None,
    band=0,
    case_q="accommodate",
    answerable=False,
    nearest=Nearest("context", "Vell", "froze", ("glowed",)),
    valid_cells=files.CELLS,
    gold_by_cell=dict.fromkeys(files.CELLS, "not stated"),
)
STRANGER_ITEM = replace(
    NEAR_ITEM, subtype="u1-near", family="F2", value_domain="color",
    question="Suppose Pelon answers to Kesan. What badge does Pelon wear?",
    options=("violet", "ochre", "teal", "umber", "not stated"),
    nearest=Nearest("entity", "Pelun", "violet", ("ochre",)),
)  # fmt: skip
ITEMS = [RULE_ITEM, NEAR_ITEM]
QUESTIONS = [Question(item.item_id, item.question, item.options) for item in ITEMS]
CUTS = {
    "obs": {
        "in": {"pieces": 1, "item_ids": ["q2"]},
        "near": {"pieces": 2, "item_ids": ["q2"]},
        "over2": {"pieces": 3, "item_ids": ["q1", "q2"]},
    },
    "doc": {tier: {"pieces": 1, "item_ids": ["q1", "q2"]} for tier in ("in", "near", "over2")},
}


def _seal_world(root, **changes):
    fields = {
        "world_id": "w-test", "generator_version": "hand-0.1", "seed": 7, "split": "dev",
        "parameters": {"form_window": 3, "p_hole": 0.15}, "tokenizer": TOKENIZER,
    }  # fmt: skip
    return files.write_world_manifest(root, **{**fields, **changes})


def write_small_world(root):
    for rendering, pieces in (("obs", OBS), ("doc", DOC)):
        files.write_stream(root / files.STREAM_FILES[rendering], pieces)
    for mode, name in files.QUESTION_FILES.items():
        files.write_questions(root / name, QUESTIONS, mode)
    files.write_cuts(root / files.CUTS_FILE, CUTS)
    files.write_world(root / files.WORLD_FILE, WORLD)
    files.write_piece_labels(root / files.PIECES_FILE, LABELS)
    files.write_items(root / files.ITEMS_FILE, ITEMS)
    files.write_oracle_ctx(root, {
        "item_id": "q1",
        "obs": {"min": OBS[2].text, "conflict": f"{OBS[1].text}\n{OBS[2].text}"},
        "doc": {"min": DOC[0].text, "conflict": DOC[0].text},
    })  # fmt: skip
    files.write_oracle_ctx(root, {
        "item_id": "q2",
        "obs": {"min": "", "conflict": None},
        "doc": {"min": "", "conflict": None},
    })  # fmt: skip
    files.write_audit(root / files.AUDIT_FILE, {"dropped_items": 0})
    return _seal_world(root)


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "world"
    write_small_world(root)
    return root


def _records(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _rewrite(path, records):
    path.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")


# --- 읽기와 쓰기 -------------------------------------------------------------------


def test_every_file_reads_back(world):
    assert files.read_stream(world / "learner/stream.obs.jsonl") == OBS
    assert files.read_stream(world / "learner/stream.doc.jsonl") == DOC
    assert files.read_questions(world / "learner/questions.choice.jsonl", "choice") == QUESTIONS
    assert files.read_questions(world / "learner/questions.gen.jsonl", "gen") == [
        Question(question.item_id, question.question) for question in QUESTIONS
    ]
    assert files.read_cuts(world / "learner/cuts.json") == CUTS
    assert files.read_world(world / "oracle/world.json") == WORLD
    assert files.read_items(world / "oracle/items.jsonl") == ITEMS
    assert files.read_oracle_ctx(world / "oracle/oracle_ctx/q2.json")["obs"]["min"] == ""
    assert files.read_audit(world / "oracle/audit.json") == {"dropped_items": 0}
    manifest = files.read_world_manifest(world)
    assert manifest["world_sha256"] == files.world_hash(world)
    assert manifest["split"] == "dev" and manifest["seed"] == 7
    assert "world_manifest.json" not in manifest["files"]


def test_learner_lines_hold_only_the_documented_keys(world):
    keys = {
        "learner/stream.obs.jsonl": {"session", "seq", "piece_id", "text"},
        "learner/stream.doc.jsonl": {"session", "seq", "piece_id", "text"},
        "learner/questions.gen.jsonl": {"item_id", "question"},
        "learner/questions.choice.jsonl": {"item_id", "question", "options"},
    }
    for name, expected in keys.items():
        for record in _records(world / name):
            assert set(record) == expected


def test_piece_labels_default_cue_hard_to_false(world):
    path = world / "oracle/pieces.jsonl"
    assert [record["cue_hard"] for record in _records(path)] == [False] * 4
    read = files.read_piece_labels(path)
    assert {"schema_case", "context_case", "proper_nouns", "cue_hard"} <= set(read[0])
    without = {key: value for key, value in read[0].items() if key != "cue_hard"}
    assert files.normalize_piece_label(without)["cue_hard"] is False
    assert files.normalize_piece_label({**without, "cue_hard": True})["cue_hard"] is True


def test_writing_is_deterministic(world, tmp_path):
    again = tmp_path / "again"
    assert write_small_world(again) == files.world_hash(world)
    for path in sorted(world.rglob("*")):
        if path.is_file():
            data = path.read_bytes()
            assert (again / path.relative_to(world)).read_bytes() == data
            assert data.endswith(b"\n") and b"\r" not in data
    # 키의 순서가 달라도 같은 bytes다
    files.write_cuts(again / files.CUTS_FILE, {"doc": CUTS["doc"], "obs": CUTS["obs"]})
    assert (again / files.CUTS_FILE).read_bytes() == (world / files.CUTS_FILE).read_bytes()


def test_text_may_hold_unicode_line_separators(tmp_path):
    pieces = [Piece("s1", 1, "a", "가\u2028나\n다\x85"), Piece("s1", 2, "b", "끝")]
    files.write_stream(tmp_path / "stream", pieces)
    assert files.read_stream(tmp_path / "stream") == pieces


def test_token_counts(world):
    counts = {"o1": 9, "o2": 17, "o3": 20, "d1": 50}
    files.write_token_counts(
        world, tokenizer_id="tiny-0.1", tokenizer_sha256=SHA, pieces=counts
    )
    path = world / "token_counts.tiny-0.1.json"
    assert files.read_token_counts(path)["pieces"] == counts
    assert files.validate_world_dir(world) == []
    renamed = path.rename(world / "token_counts.other.json")
    with pytest.raises(FormatError):
        files.read_token_counts(renamed)
    for name in ("org/model", "../x", ""):
        with pytest.raises(FormatError):
            files.token_counts_file(name)


SPLIT_MATERIALS = {
    "schema_version": "fcl.split-materials/v0",
    "split": "train",
    "families": ["F1", "F2"],
    "names": {"person": ["Torvane"], "place": ["Vell"], "thing": ["drell"], "verb": ["blenk"]},
    "statement_bank_sha256": SHA,
    "question_bank_sha256": SHA,
    "seed_ranges": [{"name": "train", "first": 0, "last": 999}],
    "structure_hashes": {"world": [SHA], "context": []},
}


def test_split_materials(tmp_path):
    path = tmp_path / files.SPLIT_MATERIALS_NAME
    files.write_split_materials(path, SPLIT_MATERIALS)
    assert files.read_split_materials(path) == SPLIT_MATERIALS
    for change in (
        {"families": ["F1", "F3"]},  # F3은 train에 넣지 않는다
        {"seed_ranges": [{"name": "train", "first": 2, "last": 1}]},
        {"split": "test"},
        {"gold": []},
    ):
        with pytest.raises(FormatError):
            files.write_split_materials(path, {**SPLIT_MATERIALS, **change})


def test_sealed_split_materials_have_no_seed_range(tmp_path):
    path = tmp_path / files.SPLIT_MATERIALS_NAME
    sealed = {**SPLIT_MATERIALS, "split": "sealed", "seed_ranges": []}
    files.write_split_materials(path, sealed)
    assert files.read_split_materials(path) == sealed
    ranged = {**sealed, "seed_ranges": SPLIT_MATERIALS["seed_ranges"]}
    with pytest.raises(FormatError):
        files.write_split_materials(path, ranged)
    path.write_text(json.dumps(ranged), encoding="utf-8")
    with pytest.raises(FormatError):
        files.read_split_materials(path)


# --- learner schema ----------------------------------------------------------------

ORACLE_KEYS = {
    "context": "c1", "schema_case": "form", "context_case": "form", "gold": "froze",
    "stmts": ["S1"],
}  # fmt: skip


@pytest.mark.parametrize("key", ORACLE_KEYS)
def test_learner_records_refuse_oracle_keys(key):
    extra = {key: ORACLE_KEYS[key]}
    gen = Question("q1", "What?").to_record()
    Piece.from_record(OBS[0].to_record())
    Question.from_record(gen, "gen")
    Question.from_record(QUESTIONS[0].to_record(), "choice")
    with pytest.raises(FormatError):
        Piece.from_record({**OBS[0].to_record(), **extra})
    with pytest.raises(FormatError):
        Question.from_record({**gen, **extra}, "gen")
    with pytest.raises(FormatError):
        Question.from_record({**QUESTIONS[0].to_record(), **extra}, "choice")


@pytest.mark.parametrize("key", ORACLE_KEYS)
def test_cuts_refuse_oracle_keys(key, tmp_path):
    for path in ((), ("obs",), ("obs", "in")):
        record = copy.deepcopy(CUTS)
        target = record
        for step in path:
            target = target[step]
        target[key] = ORACLE_KEYS[key]
        with pytest.raises(FormatError):
            files.write_cuts(tmp_path / "cuts.json", record)


def test_generation_questions_do_not_show_options():
    with pytest.raises(FormatError):
        Question.from_record(QUESTIONS[0].to_record(), "gen")


@pytest.mark.parametrize(
    "options",
    [
        ["glowed", "froze", "sank", "not stated"],
        ["not stated", "glowed", "froze", "sank", "split"],
        ["glowed", "glowed", "sank", "split", "not stated"],
    ],
)
def test_choice_questions_need_four_values_and_not_stated_last(options):
    with pytest.raises(FormatError):
        Question.from_record({"item_id": "q1", "question": "What?", "options": options}, "choice")


@pytest.mark.parametrize(
    "pieces",
    [
        [replace(OBS[0], seq=2)],
        [OBS[0], replace(OBS[1], seq=3)],
        [OBS[0], OBS[2], OBS[1]],
        [OBS[0], replace(OBS[1], piece_id="o1")],
        [replace(OBS[0], text="")],
    ],
    ids=["starts-at-2", "gap", "session-comes-back", "same-piece-id", "empty-text"],
)
def test_streams_refuse_broken_order(pieces, tmp_path):
    with pytest.raises(FormatError):
        files.write_stream(tmp_path / "stream", pieces)


# --- oracle schema -----------------------------------------------------------------


@pytest.mark.parametrize("domain", ["outcome", "color", "role", "person"])
def test_items_accept_the_four_value_domains(domain):
    options = {
        "outcome": ("froze", "glowed", "sank", "split"),
        "color": ("violet", "ochre", "teal", "umber"),
        "role": ("courier", "keeper", "warden", "miller"),
        "person": ("Dexil", "Hobrek", "Sunel", "Mirru"),
    }[domain]
    # 네 값 영역을 모두 묻는 하위유형은 없다
    subtype, family, nearest = {
        "outcome": ("u3", "F1", None), "color": ("u1-far", "F2", None),
        "role": ("u2", "F1", Nearest("context", "Vell", "courier")),
        "person": ("u3", "F2", None),
    }[domain]  # fmt: skip
    item = replace(
        NEAR_ITEM, subtype=subtype, family=family, value_domain=domain,
        options=(*options, "not stated"), nearest=nearest,
    )  # fmt: skip
    assert ItemRecord.from_record(item.to_record()) == item


@pytest.mark.parametrize(
    ("subtype", "case_q", "may_be_null", "may_be_set"),
    [
        ("u1-far", "accommodate", True, False),
        ("u1-near", "accommodate", False, True),
        ("u2", "accommodate", False, True),
        ("u3", "accommodate", True, True),
    ],
)
def test_the_subtype_decides_whether_there_is_a_nearest(subtype, case_q, may_be_null, may_be_set):
    item = STRANGER_ITEM if subtype.startswith("u1") else NEAR_ITEM
    record = {**item.to_record(), "subtype": subtype, "case_q": case_q}
    for nearest, allowed in ((None, may_be_null), (record["nearest"], may_be_set)):
        changed = {**record, "nearest": nearest}
        if allowed:
            assert ItemRecord.from_record(changed).to_record() == changed
        else:
            with pytest.raises(FormatError):
                ItemRecord.from_record(changed)


def test_nearest_is_a_full_object():
    record = NEAR_ITEM.to_record()
    assert record["nearest"] == {
        "kind": "context", "name": "Vell", "current_value": "froze", "stale_values": ["glowed"]
    }  # fmt: skip
    assert ItemRecord.from_record(record).nearest.current_value == "froze"
    hole = {"kind": "cell", "name": "Vell", "current_value": None, "stale_values": []}
    assert ItemRecord.from_record({**record, "nearest": hole}).nearest.current_value is None
    for change in ({"kind": "piece"}, {"name": ""}, {"current_value": "freeze"}, {"gold": "x"}):
        with pytest.raises(FormatError):
            ItemRecord.from_record({**record, "nearest": {**record["nearest"], **change}})
    with pytest.raises(FormatError):
        ItemRecord.from_record({**record, "nearest": {"kind": "context", "name": "Vell"}})


@pytest.mark.parametrize(
    ("item", "change"),
    [
        (RULE_ITEM, {"family": "F2"}),
        (RULE_ITEM, {"type": "recall"}),
        (RULE_ITEM, {"value_domain": "badge"}),
        (RULE_ITEM, {"value_domain": "role"}),
        (RULE_ITEM, {"answerable": False}),
        (RULE_ITEM, {"case_q": "form"}),
        (RULE_ITEM, {"gold": "sank"}),
        (RULE_ITEM, {"gold": "freeze"}),
        (RULE_ITEM, {"options": ["glowed", "froze", "sank", "bell", "not stated"]}),
        (RULE_ITEM, {"option_types": ["stale", "gold", "gold", "neutral", "hold"]}),
        (RULE_ITEM, {"option_types": ["stale", "gold", "neutral", "other", "hold"]}),
        (RULE_ITEM, {"evidence_stmts": []}),
        (RULE_ITEM, {"gold_by_cell": {"obs/over2": "froze"}}),
        (RULE_ITEM, {"valid_cells": ["obs/over4"]}),
        (RULE_ITEM, {"valid_cells": [], "gold_by_cell": {}}),
        (NEAR_ITEM, {"valid_cells": [], "gold_by_cell": {}}),
        # 유효한 결과값이지만 선택지에 없다
        (RULE_ITEM, {"gold_by_cell": {**RULE_ITEM.gold_by_cell, "obs/over2": "bloomed"}}),
        (RULE_ITEM, {"gold_by_cell": {**RULE_ITEM.gold_by_cell, "doc/in": "not stated"}}),
        (NEAR_ITEM, {"gold_by_cell": {**NEAR_ITEM.gold_by_cell, "doc/in": "froze"}}),
        (RULE_ITEM, {"nearest": NEAR_ITEM.to_record()["nearest"]}),
        (RULE_ITEM, {"band": 3}),
        (RULE_ITEM, {"band": 1.0}),
        (RULE_ITEM, {"raw_text": "x"}),
        (NEAR_ITEM, {"gold": "froze"}),
        (NEAR_ITEM, {"option_types": ["gold", "lure-nearest", "neutral", "neutral", "hold"]}),
        (STRANGER_ITEM, {"subtype": "u1-far"}),
        (STRANGER_ITEM, {"case_q": "form"}),
    ],
)
def test_items_refuse_contradictions(item, change):
    record = item.to_record()
    ItemRecord.from_record(record)
    with pytest.raises(FormatError):
        ItemRecord.from_record({**record, **change})


def test_option_types_of_a_cell_before_the_revision():
    record = {
        **RULE_ITEM.to_record(),
        "option_types": ["stale", "gold", "lure-context", "lure-role", "hold"],
        "gold_by_cell": {**RULE_ITEM.gold_by_cell, "doc/in": "glowed"},
    }
    item = ItemRecord.from_record(record)
    # 앞 칸에서는 옛 값이 정답이고 froze는 아직 어디에도 나오지 않은 값이다
    assert item.option_types_in("doc/in") == (
        "gold", "neutral", "lure-context", "lure-role", "hold"
    )  # fmt: skip
    for cell in ("obs/over2", "doc/near", "doc/over2"):
        assert item.option_types_in(cell) == ("stale", "gold", "lure-context", "lure-role", "hold")
    assert NEAR_ITEM.option_types_in("obs/in") == (
        "lure-nearest", "lure-nearest", "neutral", "neutral", "hold"
    )  # fmt: skip
    for cell in ("obs/in", "obs/over4", "in"):
        with pytest.raises(FormatError):
            item.option_types_in(cell)


def test_the_items_of_a_cell():
    late = replace(RULE_ITEM, item_id="q0")
    assert files.cell_item_ids([NEAR_ITEM, RULE_ITEM, late], "obs", "over2") == ("q0", "q1", "q2")
    assert files.cell_item_ids(iter([NEAR_ITEM, RULE_ITEM]), "obs", "near") == ("q2",)
    assert files.cell_item_ids([RULE_ITEM], "obs", "in") == ()
    for rendering, tier in (("text", "in"), ("obs", "over4")):
        with pytest.raises(FormatError):
            files.cell_item_ids(ITEMS, rendering, tier)


@pytest.mark.parametrize("field", ["family", "value_domain", "nearest", "gold", "band"])
def test_items_need_every_field(field):
    record = RULE_ITEM.to_record()
    del record[field]
    with pytest.raises(FormatError):
        ItemRecord.from_record(record)


@pytest.mark.parametrize(
    "change",
    [
        {"schema_case": "accommodate"},
        {"context_case": "none"},
        {"stmts": ["S1"]},
        {"context": None},
        {"boundary": "none"},
        {"paragraphs": []},
        {"paragraphs": ...},
        {"case": "form"},
    ],
    ids=lambda change: next(iter(change)),
)
def test_document_labels_follow_their_paragraphs(change):
    record = {key: value for key, value in {**DOC_LABEL, **change}.items() if value is not ...}
    files.normalize_piece_label(DOC_LABEL)
    with pytest.raises(FormatError):
        files.normalize_piece_label(record)


def test_a_document_of_two_contexts_has_no_single_context():
    first, second = DOC_LABEL["paragraphs"]
    second = {**second, "context": "c2", "schema": "sg2", "boundary": "switch"}
    record = {**DOC_LABEL, "paragraphs": [{**first, "boundary": "none"}, second]}
    with pytest.raises(FormatError):
        files.normalize_piece_label(record)
    record |= {"context": None, "schema": None, "boundary": "switch"}
    assert files.normalize_piece_label(record)["family"] == "F1"


def test_observation_labels_have_no_paragraphs():
    with pytest.raises(FormatError):
        files.normalize_piece_label({**LABELS[0], "paragraphs": DOC_LABEL["paragraphs"]})


ANTI = {"place": "Sarn", "about": "color", "old_value": "ochre", "person": "Pelun",
        "role": None, "verb": None}  # fmt: skip
REV_OWN = {"place": "Sarn", "person": "Mirru", "old_color": "violet", "new_color": None}


@pytest.mark.parametrize(
    ("kind", "slots", "valid"),
    [
        ("ANTI", ANTI, True),
        ("ANTI", {**ANTI, "about": "person", "old_value": "Dexil"}, True),
        ("ANTI", {**ANTI, "about": "outcome", "old_value": "glowed", "person": None,
                  "role": "keeper", "verb": "blenk"}, True),
        ("ANTI", {**ANTI, "person": None}, False),
        ("ANTI", {**ANTI, "role": "keeper"}, False),
        ("ANTI", {**ANTI, "old_value": "glowed"}, False),
        ("REV-OWN", REV_OWN, True),
        ("REV-OWN", {**REV_OWN, "old_color": None}, False),
        ("RULE-INHERIT", {}, False),  # context가 있으면 안 된다
        ("NEUTRAL", {"place": "Sarn", "person": None}, True),
        ("NEUTRAL", {"place": "Sarn"}, False),
        ("OWN", {"place": "Sarn", "person": "Mirru", "color": "glowed"}, False),
        ("QUEUE", {}, False),
    ],
)  # fmt: skip
def test_statements(kind, slots, valid):
    record = {"stmt": "T1", "kind": kind, "context": "c1", "day": None, "slots": slots}
    if valid:
        files.check_statement(record)
    else:
        with pytest.raises(FormatError):
            files.check_statement(record)


def test_the_inheritance_rule_belongs_to_no_context():
    files.check_statement(
        {"stmt": "R", "kind": "RULE-INHERIT", "context": None, "day": 6, "slots": {}}
    )


def test_world_refuses_broken_statement_lists():
    def broken(index, **change):
        record = copy.deepcopy(WORLD)
        record["statements"][index].update(change)
        return record

    files.check_world(WORLD)
    own = {"kind": "OWN", "slots": {"place": "Vell", "person": "Torvane", "color": "teal"}}
    for record in (broken(1, stmt="S1"), broken(1, context="c9"), broken(1, **own)):
        with pytest.raises(FormatError):
            files.check_world(record)


def test_world_names_are_the_names_in_the_statements():
    names = {"person": ("Torvane",), "place": ("Vell",), "thing": ("drell",), "verb": ("blenk",)}
    assert files.world_names(WORLD) == names
    anti = {"stmt": "S4", "kind": "ANTI", "context": "c1", "day": 9,
            "slots": {**ANTI, "place": "Vell", "about": "person", "old_value": "Dexil"}}  # fmt: skip
    names = files.world_names({**WORLD, "statements": [*WORLD["statements"], anti]})
    assert names["person"] == ("Dexil", "Pelun", "Torvane")


# --- 세계 hash와 manifest ------------------------------------------------------------


def test_world_hash_of_two_fixed_files(tmp_path):
    (tmp_path / "learner").mkdir()
    (tmp_path / "learner/b.txt").write_bytes(b"beta\n")
    (tmp_path / "learner-a.txt").write_bytes(b"alpha\n")
    # 경로 문자열 순이라 `learner-a.txt`가 `learner/b.txt`보다 앞이다("-" < "/")
    listing = (
        '[["learner-a.txt","' + hashlib.sha256(b"alpha\n").hexdigest() + '"],'
        '["learner/b.txt","' + hashlib.sha256(b"beta\n").hexdigest() + '"]]'
    )
    expected = hashlib.sha256(listing.encode()).hexdigest()
    assert files.world_hash(tmp_path) == expected
    (tmp_path / "world_manifest.json").write_bytes(b"anything")
    (tmp_path / "token_counts.tiny.json").write_bytes(b"anything")
    assert files.world_hash(tmp_path) == expected


def test_world_hash_ignores_token_counts_only(world):
    before = files.world_hash(world)
    for tokenizer_id, count in (("tiny", 1), ("tiny", 2), ("other", 3)):
        files.write_token_counts(
            world, tokenizer_id=tokenizer_id, tokenizer_sha256=SHA, pieces={"o1": count}
        )
        assert files.world_hash(world) == before
    for name in files.file_hashes(world):
        path = world / name
        data = path.read_bytes()
        path.write_bytes(data[:-2] + bytes([data[-2] ^ 1]) + data[-1:])
        assert files.world_hash(world) != before, name
        path.write_bytes(data)
    assert files.world_hash(world) == before
    (world / "oracle/token_counts.tiny.json").write_bytes(b"{}")  # 폴더 바로 아래가 아니다
    assert files.world_hash(world) != before


def test_three_manifests_have_their_own_names_and_schemas(world, tmp_path):
    from fcl.runtime import manifest as run_manifest

    names = {files.WORLD_MANIFEST_NAME, seal.SEAL_NAME, run_manifest.MANIFEST_NAME}
    assert names == {"world_manifest.json", "seal_manifest.json", "manifest.json"}
    versions = {
        files.WORLD_MANIFEST_SCHEMA_VERSION,
        seal.SEAL_SCHEMA_VERSION,
        run_manifest.MANIFEST_SCHEMA_VERSION,
    }
    assert len(versions) == 3

    world_record = files.read_world_manifest(world)
    with pytest.raises(run_manifest.ManifestError):
        run_manifest.validate_manifest(world_record)
    seal_path = tmp_path / seal.SEAL_NAME
    seal_path.write_text(json.dumps(world_record), encoding="utf-8")
    with pytest.raises(seal.SealError):
        seal.load_seal(seal_path)
    for version in versions - {files.WORLD_MANIFEST_SCHEMA_VERSION}:
        (world / files.WORLD_MANIFEST_NAME).write_text(
            json.dumps({**world_record, "schema_version": version}), encoding="utf-8"
        )
        with pytest.raises(FormatError):
            files.read_world_manifest(world)


def test_a_sealed_world_takes_its_seed_from_the_seal(world):
    seal_hash = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    link = {"manifest_sha256": seal_hash, "index": 1}
    _seal_world(world, split="sealed", seal=link, seed=1420179400446679990)
    assert files.validate_world_dir(world) == []
    for changes in (
        {"split": "sealed", "seal": link, "seed": 7},
        {"split": "sealed", "seal": None},
        {"split": "dev", "seal": link},
    ):
        with pytest.raises(FormatError):
            _seal_world(world, **changes)


# --- 세계 폴더의 검사 -----------------------------------------------------------------


def test_the_small_world_has_no_violation(world):
    assert files.validate_world_dir(world) == []


def _found(root):
    return {(violation.code, violation.path) for violation in files.validate_world_dir(root)}


def _edit_line(name, index, **changes):
    def edit(root):
        records = _records(root / name)
        records[index].update(changes)
        _rewrite(root / name, records)

    return edit


def _edit_cuts(rendering, tier, **changes):
    def edit(root):
        record = copy.deepcopy(CUTS)
        record[rendering][tier].update(changes)
        (root / files.CUTS_FILE).write_text(json.dumps(record), encoding="utf-8")

    return edit


def _drop_line(name, index):
    def edit(root):
        records = _records(root / name)
        del records[index]
        _rewrite(root / name, records)

    return edit


def _add_file(name):
    return lambda root: (root / name).write_text("{}", encoding="utf-8")


OBS_FILE, DOC_FILE = files.STREAM_FILES["obs"], files.STREAM_FILES["doc"]
GEN_FILE, CHOICE_FILE = files.QUESTION_FILES["gen"], files.QUESTION_FILES["choice"]
CASES = {
    "oracle-key-in-stream": (_edit_line(OBS_FILE, 1, gold="froze"), {("schema", OBS_FILE)}),
    "oracle-key-in-questions": (_edit_line(GEN_FILE, 0, stmts=["S3"]), {("schema", GEN_FILE)}),
    "tier-with-fewer-pieces": (
        _edit_cuts("obs", "near", pieces=4), {("schema", files.CUTS_FILE)}
    ),
    "tier-without-smaller-items": (
        _edit_cuts("obs", "near", item_ids=[]), {("schema", files.CUTS_FILE)}
    ),
    "tier-longer-than-the-stream": (
        _edit_cuts("doc", "over2", pieces=2), {("id", files.CUTS_FILE)}
    ),
    "unknown-item-in-cuts": (
        _edit_cuts("obs", "over2", item_ids=["q1", "q2", "q9"]), {("id", files.CUTS_FILE)}
    ),
    "cuts-differ-from-valid-cells": (
        _edit_cuts("obs", "near", item_ids=["q1", "q2"]), {("id", files.ITEMS_FILE)}
    ),
    "valid-cells-differ-from-the-cuts": (
        _edit_line(
            files.ITEMS_FILE, 0, valid_cells=["obs/over2"], gold_by_cell={"obs/over2": "froze"}
        ),
        {("id", files.ITEMS_FILE)},
    ),
    "same-piece-id-in-one-stream": (
        _edit_line(OBS_FILE, 1, piece_id="o1"), {("schema", OBS_FILE)}
    ),
    "same-piece-id-in-both-streams": (
        _edit_line(DOC_FILE, 0, piece_id="o1"), {("id", DOC_FILE), ("id", files.PIECES_FILE)}
    ),
    "piece-without-label": (_drop_line(files.PIECES_FILE, 1), {("id", files.PIECES_FILE)}),
    "question-without-item": (
        _drop_line(files.ITEMS_FILE, 0),
        {("id", files.ITEMS_FILE), ("id", "oracle/oracle_ctx/q1.json")},
    ),
    "question-differs-between-modes": (
        _edit_line(GEN_FILE, 0, question="What?"), {("id", CHOICE_FILE)}
    ),
    "unknown-statement-in-label": (
        _edit_line(files.PIECES_FILE, 0, stmts=["S9"]), {("id", files.PIECES_FILE)}
    ),
    "unknown-statement-in-item": (
        _edit_line(files.ITEMS_FILE, 0, evidence_stmts=["S9"]), {("id", files.ITEMS_FILE)}
    ),
    "unknown-context-in-label": (
        _edit_line(files.PIECES_FILE, 0, context="c9"), {("id", files.PIECES_FILE)}
    ),
    "other-world": (
        _edit_line(files.ITEMS_FILE, 0, world_id="w-other"), {("id", "world_manifest.json")}
    ),
    "missing-stream": (
        lambda root: (root / DOC_FILE).unlink(), {("missing-file", DOC_FILE)}
    ),
    "missing-oracle-context": (
        lambda root: (root / "oracle/oracle_ctx/q1.json").unlink(),
        {("missing-file", "oracle/oracle_ctx/q1.json")},
    ),
    "unchecked-file-for-the-learner": (
        _add_file("learner/notes.json"), {("unknown-file", "learner/notes.json")}
    ),
    "extra-oracle-file": (_add_file("oracle/pairs.json"), set()),
}  # fmt: skip


@pytest.mark.parametrize("name", CASES)
def test_defects_are_found_by_their_own_check(world, name):
    """manifest를 다시 써서 hash가 맞게 한 뒤에도 그 결함의 검사가 잡는지 본다."""
    edit, expected = CASES[name]
    edit(world)
    _seal_world(world)
    assert _found(world) == expected


def test_changed_files_do_not_match_their_hashes(world):
    path = world / files.AUDIT_FILE
    path.write_bytes(path.read_bytes().replace(b"0", b"1"))
    assert _found(world) == {
        ("file-hash", files.AUDIT_FILE), ("world-hash", "world_manifest.json")
    }  # fmt: skip


def test_unlisted_and_removed_files_do_not_match_the_manifest(world):
    _add_file("oracle/pairs.json")(world)
    (world / files.AUDIT_FILE).unlink()
    assert _found(world) == {
        ("missing-file", files.AUDIT_FILE),
        ("file-hash", files.AUDIT_FILE),
        ("file-hash", "oracle/pairs.json"),
        ("world-hash", "world_manifest.json"),
    }


def test_links_are_refused(world):
    (world / "learner/link").symlink_to(world / "oracle")
    assert ("unknown-file", "learner/link") in _found(world)
    with pytest.raises(FormatError):
        files.world_hash(world)


def test_token_counts_of_other_pieces_are_found(world):
    files.write_token_counts(world, tokenizer_id="t", tokenizer_sha256=SHA, pieces={"o1": 1})
    assert _found(world) == {("id", "token_counts.t.json")}


def test_a_missing_folder_and_a_missing_manifest(world, tmp_path):
    assert files.validate_world_dir(tmp_path / "nowhere") == [
        Violation("missing-file", ".", "the world folder does not exist")
    ]
    (world / "world_manifest.json").unlink()
    assert _found(world) == {("missing-file", "world_manifest.json")}
    shutil.rmtree(world / "learner")
    assert len(_found(world)) == 6


def test_violations_do_not_show_the_refused_value(world):
    _edit_line(OBS_FILE, 0, gold="violet-secret")(world)
    _edit_line(files.ITEMS_FILE, 0, gold="violet-secret")(world)
    violations = files.validate_world_dir(world)
    assert {violation.code for violation in violations} >= {"schema"}
    assert "violet-secret" not in repr(violations)


# --- 선택지, 사람 이름, 가장 가까운 개체의 이름 (예시 세계의 사본) -----------------------

WRITERS = {"ex-f1": mini_worlds.write_ex_f1, "ex-f2": mini_worlds.write_ex_f2}
MANIFEST_FIELDS = (
    "world_id", "generator_version", "seed", "split", "parameters", "tokenizer", "seal"
)  # fmt: skip


def _mini_world(tmp_path, name):
    root = tmp_path / name
    WRITERS[name](root)
    return root


def _edit_item(root, item_id, change):
    """문항 레코드 하나를 고치고, 선택형 질문의 선택지와 manifest를 그에 맞춘다."""
    records = _records(root / files.ITEMS_FILE)
    [record] = [record for record in records if record["item_id"] == item_id]
    change(record)
    _rewrite(root / files.ITEMS_FILE, records)
    questions = _records(root / CHOICE_FILE)
    [question] = [question for question in questions if question["item_id"] == item_id]
    question["options"] = record["options"]
    _rewrite(root / CHOICE_FILE, questions)
    manifest = files.read_world_manifest(root)
    files.write_world_manifest(root, **{name: manifest[name] for name in MANIFEST_FIELDS})


def _rename(old, new):
    """정답과 선택지와 칸별 정답에서 값 `old`를 `new`로 바꾼다."""

    def change(record):
        record["options"] = [new if option == old else option for option in record["options"]]
        record["gold"] = new if record["gold"] == old else record["gold"]
        record["gold_by_cell"] = {
            cell: new if gold == old else gold for cell, gold in record["gold_by_cell"].items()
        }

    return change


def _nearest(**changes):
    return lambda record: record["nearest"].update(changes)


@pytest.mark.parametrize("name", WRITERS)
def test_the_example_worlds_have_no_violation(tmp_path, name):
    assert files.validate_world_dir(_mini_world(tmp_path, name)) == []


@pytest.mark.parametrize("twin", ["hobrek", "HOBREK"])
def test_options_differ_after_casefolding(tmp_path, twin):
    """채점은 casefold로 견주므로 대소문자만 다른 선택지 둘은 정답이 둘인 것과 같다."""
    root = _mini_world(tmp_path, "ex-f2")
    [item] = [item for item in files.read_items(root / files.ITEMS_FILE) if item.item_id == "F2-q1"]
    record = item.to_record()
    assert record["options"] == ["Hobrek", "Dexil", "Raskel", "Sunel", "not stated"]
    record["options"][1] = twin
    with pytest.raises(FormatError):
        ItemRecord.from_record(record)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("Hobrek", "Hobrex"),  # 정답과 그 선택지가 세계에 없는 이름이다
        ("Hobrek", "hobrek"),  # 이름의 대소문자는 세계의 표기가 기준이다
        ("Dexil", "Dexol"),  # 오답 선택지
        ("Sunel", "Jule"),  # 세계에 있지만 사람 이름이 아니다
    ],
)
def test_person_options_and_golds_are_people_of_the_world(tmp_path, old, new):
    root = _mini_world(tmp_path, "ex-f2")
    _edit_item(root, "F2-q1", _rename(old, new))
    assert _found(root) == {("id", files.ITEMS_FILE)}


@pytest.mark.parametrize(
    ("world_name", "item_id", "changes"),
    [
        ("ex-f1", "F1-q6", {"name": "Vellz"}),
        ("ex-f2", "F2-q6", {"name": "Pelunz"}),
        ("ex-f2", "F2-q6", {"name": "pelun"}),
        # 종류: entity는 개체(사람, 장소, 사물)이고 context와 cell은 장소다
        ("ex-f2", "F2-q6", {"name": "gate"}),
        ("ex-f1", "F1-q6", {"name": "blenk"}),
        ("ex-f1", "F1-q5", {"name": "Torvane"}),
        ("ex-f1", "F1-q6", {"kind": "context", "name": "drell"}),
    ],
)
def test_the_nearest_name_is_a_name_of_the_world(tmp_path, world_name, item_id, changes):
    root = _mini_world(tmp_path, world_name)
    _edit_item(root, item_id, _nearest(**changes))
    assert _found(root) == {("id", files.ITEMS_FILE)}


@pytest.mark.parametrize(
    ("world_name", "item_id", "changes"),
    [
        ("ex-f2", "F2-q6", {"name": "Sunel"}),
        ("ex-f2", "F2-q6", {"name": "Sarn"}),
        ("ex-f1", "F1-q5", {"kind": "context", "name": "Ormic"}),
    ],
)
def test_other_names_of_the_right_kind_pass(tmp_path, world_name, item_id, changes):
    """실제로 가장 가까운 후보인지는 생성기의 감사가 본다."""
    root = _mini_world(tmp_path, world_name)
    _edit_item(root, item_id, _nearest(**changes))
    assert files.validate_world_dir(root) == []


# --- 상수는 vocab의 것이다 ----------------------------------------------------------


def _load_copy(monkeypatch, module):
    """지금의 vocab 값으로 모듈의 사본을 만든다. 원래 모듈은 그대로다."""
    spec = importlib.util.spec_from_file_location(f"{module.__name__}_copy", module.__file__)
    copy_module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, copy_module)
    spec.loader.exec_module(copy_module)
    return copy_module


def test_the_id_hash_and_option_count_come_from_vocab(monkeypatch, tmp_path):
    monkeypatch.setattr(vocab, "ITEM_ID_PATTERN", r"[a-z]{3}")
    monkeypatch.setattr(vocab, "SHA256_PATTERN", r"[0-9a-f]{8}")
    monkeypatch.setattr(vocab, "OPTION_COUNT", 4)
    copied = _load_copy(monkeypatch, files)
    copied_seal = _load_copy(monkeypatch, seal)

    record = {"item_id": "abc", "question": "?", "options": ["a", "b", "c", "not stated"]}
    assert copied.Question.from_record(record, "choice").item_id == "abc"
    for changes in ({"item_id": "q1"}, {"options": ["a", "b", "c", "d", "not stated"]}):
        with pytest.raises(FormatError):
            copied.Question.from_record({**record, **changes}, "choice")
    assert copied._ITEM.schema["properties"]["option_types"]["minItems"] == 4
    assert copied._ITEM.schema["properties"]["option_types"]["maxItems"] == 4
    hex_body = copied_seal.SEAL_SCHEMA["properties"]["manifest_sha256"]["pattern"]
    assert hex_body.startswith("^(?:[0-9a-f]{8})")
    counts = {"tokenizer_id": "t", "pieces": {}}
    copied.write_token_counts(tmp_path, tokenizer_sha256="0" * 8, **counts)
    copied_seal.derive_sealed_seed("0" * 8, 0)
    with pytest.raises(FormatError):
        copied.write_token_counts(tmp_path, tokenizer_sha256="0" * 64, **counts)
    with pytest.raises(SealError):
        copied_seal.derive_sealed_seed("0" * 64, 0)

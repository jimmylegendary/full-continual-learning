"""Model-free retrieval coverage from replayed answer evidence."""

from __future__ import annotations

import json
import shutil
from dataclasses import replace

import pytest

from fcl.bench.audit.load import load_world
from fcl.bench.data.basis import ItemBasis, read_item_basis, write_item_basis
from fcl.bench.data.identify import evidence_pieces
from fcl.bench.data.replay import resolve
from fcl.bench.eval import main, oracle_input, rag_recall
from fcl.contracts import files, vocab
from fcl.contracts.seal import derive_sealed_seed
from tests.contract import mini_worlds
from tests.contract.test_seal import BODY_SHA256


@pytest.fixture
def f1(tmp_path):
    root = tmp_path / "world"
    mini_worlds.write_ex_f1(root)
    slots = {
        "F1-q1": {"place": "Ormic", "person": "Dravik", "verb": "blenk", "thing": "drell"},
        "F1-q2": {"place": "Vell", "person": "Perrik", "verb": "zorp", "thing": "vosk"},
        "F1-q3": {"place": "Vell", "role": "keeper", "verb": "blenk", "thing": "drell"},
        "F1-q3b": {"place": "Vell", "person": "Wenlo"},
        "F1-q4": {
            "place": "Ormic", "person": "Mirando", "role": "keeper",
            "verb": "zorp", "thing": "quaf",
        },
        "F1-q5": {
            "place": "Ormic", "person": "Ilvena", "role": "courier", "verb": "zorp",
            "thing": "plink",
        },
        "F1-q6": {"place": "Ormic", "person": "Perrik", "verb": "blenk", "thing": "vosk"},
    }
    items = files.read_items(root / files.ITEMS_FILE)
    write_item_basis(
        root,
        [
            ItemBasis(
                item.item_id,
                item.subtype,
                slots[item.item_id],
                item.value_domain,
                {rendering: () for rendering in vocab.RENDERINGS},
            )
            for item in items
        ],
    )
    original = files.read_world_manifest(root)
    files.write_world_manifest(
        root,
        world_id=original["world_id"],
        generator_version=original["generator_version"],
        seed=original["seed"],
        split=original["split"],
        parameters=original["parameters"],
        tokenizer=original["tokenizer"],
    )
    return root


def _arguments(root, *, expected_world=None, split=None):
    manifest = files.read_world_manifest(root)
    return [
        "rag-recall",
        "--oracle-dir",
        str(root / "oracle"),
        "--split",
        split or manifest["split"],
        "--expected-world",
        expected_world or manifest["world_sha256"],
    ]


def _cells(result):
    return {(cell["rendering"], cell["tier"]): cell for cell in result["cells"]}


def _tasks(cell):
    return {row["task"]: row for row in cell["tasks"]}


def _refresh_manifest(root):
    prior = files.read_world_manifest(root)
    return files.write_world_manifest(
        root,
        world_id=prior["world_id"],
        generator_version=prior["generator_version"],
        seed=prior["seed"],
        split=prior["split"],
        parameters=prior["parameters"],
        tokenizer=prior["tokenizer"],
        seal=prior["seal"],
    )


def _replay_target(root):
    basis_rows = read_item_basis(root)
    basis = {row.item_id: row for row in basis_rows}
    world = load_world(root, basis)
    candidates = []
    for rendering in vocab.RENDERINGS:
        stream = world.streams[rendering]
        for tier in vocab.TIERS:
            count = world.cuts[rendering][tier]["pieces"]
            inside = [
                (piece.piece_id, labels)
                for piece, labels in zip(
                    stream.pieces[:count], stream.inside[:count], strict=True
                )
            ]
            ids = files.cell_item_ids(world.items, rendering, tier)
            for item_id in ids:
                item = next(row for row in world.items if row.item_id == item_id)
                if not item.answerable:
                    continue
                answer = resolve(state=stream.states[tier], **basis[item_id].query)
                if not answer.evidence:
                    continue
                current = evidence_pieces(answer.evidence, inside)
                former = evidence_pieces(answer.superseded, inside) if answer.superseded else ()
                union = None
                try:
                    union = evidence_pieces(item.evidence_stmts, inside)
                except ValueError:
                    pass
                candidates.append(
                    (rendering, tier, item, answer, current, former, union, stream, count)
                )
    return candidates


def test_all_current_evidence_is_required_and_superseded_is_additional(f1, monkeypatch):
    candidates = _replay_target(f1)
    current_case, extra_statement = next(
        (row, stmt)
        for row in candidates
        if len(row[4]) <= rag_recall.K
        for stmt in (
            evidence
            for _, labels in zip(row[7].pieces[: row[8]], row[7].inside[: row[8]], strict=True)
            for evidence in labels
            if evidence not in row[3].evidence and evidence not in row[2].evidence_stmts
        )
    )
    rendering, tier, item, _, current_ids, _, _, _, _ = current_case
    updated = [
        replace(
            existing,
            evidence_stmts=(*existing.evidence_stmts, extra_statement),
        )
        if existing.item_id == item.item_id
        else existing
        for existing in files.read_items(f1 / files.ITEMS_FILE)
    ]
    files.write_items(f1 / files.ITEMS_FILE, updated)
    _refresh_manifest(f1)
    manifest = files.read_world_manifest(f1)
    current_question = next(
        question
        for question in files.read_questions(f1 / files.QUESTION_FILES["gen"], "gen")
        if question.item_id == item.item_id
    )

    class SelectedIndex:
        def __init__(self, pieces, selected, target_question):
            self.pieces = tuple(pieces)
            self.selected = set(selected)
            self.target_question = target_question

        def select(self, question):
            if question != self.target_question:
                return ()
            return tuple(piece for piece in self.pieces if piece.piece_id in self.selected)

    target = set(current_ids)
    monkeypatch.setattr(
        rag_recall,
        "BM25Index",
        lambda *, pieces: SelectedIndex(pieces, target, current_question.question),
    )
    result = rag_recall.evaluate(f1, manifest, renderings=(rendering,), tiers=(tier,))
    cell = _cells(result)[(rendering, tier)]
    task = _tasks(cell)[item.type]
    assert task["current"] == {"numerator": 1, "denominator": 1, "recall_at_8": 1.0}

    partial_case = next(row for row in candidates if 1 < len(row[4]) <= rag_recall.K)
    rendering, tier, item, _, current_ids, _, _, _, _ = partial_case
    question = next(
        row
        for row in files.read_questions(f1 / files.QUESTION_FILES["gen"], "gen")
        if row.item_id == item.item_id
    )
    monkeypatch.setattr(
        rag_recall,
        "BM25Index",
        lambda *, pieces: SelectedIndex(pieces, {current_ids[0]}, question.question),
    )
    result = rag_recall.evaluate(f1, manifest, renderings=(rendering,), tiers=(tier,))
    task = _tasks(_cells(result)[(rendering, tier)])[item.type]
    assert task["current"] == {"numerator": 0, "denominator": 1, "recall_at_8": 0.0}

    revision_case = next(
        row
        for row in candidates
        if row[2].type == "revise"
        and row[5]
        and set(row[4]).isdisjoint(row[5])
        and len(row[5]) <= rag_recall.K
    )
    rendering, tier, item, _, current_ids, former_ids, _, _, _ = revision_case
    question = next(
        row
        for row in files.read_questions(f1 / files.QUESTION_FILES["gen"], "gen")
        if row.item_id == item.item_id
    )
    old_only = set(former_ids)
    complete = set(current_ids) | old_only
    monkeypatch.setattr(
        rag_recall,
        "BM25Index",
        lambda *, pieces: SelectedIndex(pieces, complete, question.question),
    )
    result = rag_recall.evaluate(f1, manifest, renderings=(rendering,), tiers=(tier,))
    task = _tasks(_cells(result)[(rendering, tier)])["revise"]
    assert task["with_superseded"]["numerator"] == 1
    assert task["with_superseded"]["denominator"] >= 1
    assert task["with_superseded"]["recall_at_8"] == (
        task["with_superseded"]["numerator"] / task["with_superseded"]["denominator"]
    )

    monkeypatch.setattr(
        rag_recall,
        "BM25Index",
        lambda *, pieces: SelectedIndex(pieces, old_only, question.question),
    )
    result = rag_recall.evaluate(f1, manifest, renderings=(rendering,), tiers=(tier,))
    task = _tasks(_cells(result)[(rendering, tier)])["revise"]
    assert task["current"]["numerator"] == 0
    assert task["with_superseded"]["numerator"] == 0
    assert task["with_superseded"]["denominator"] >= 1
    assert task["with_superseded"]["recall_at_8"] == 0.0


def test_command_reports_rendering_cell_and_task_axes(f1, capsys):
    assert main.main(_arguments(f1)) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["k"] == rag_recall.K
    assert {cell["rendering"] for cell in result["cells"]} == set(vocab.RENDERINGS)
    assert {cell["tier"] for cell in result["cells"]} == set(vocab.TIERS)
    for cell in result["cells"]:
        tasks = _tasks(cell)
        assert tuple(tasks) == vocab.TASK_TYPES
        assert cell["current"]["numerator"] == sum(
            row["current"]["numerator"] for row in tasks.values()
        )
        assert cell["current"]["denominator"] == sum(
            row["current"]["denominator"] for row in tasks.values()
        )
        assert cell["with_superseded"]["denominator"] == tasks["revise"][
            "with_superseded"
        ]["denominator"]
    assert any(cell["excluded_ask_back"] for cell in result["cells"])
    assert all(cell["excluded_empty_evidence"] == 0 for cell in result["cells"])
    assert all(
        task["current"]["recall_at_8"] is None
        for cell in result["cells"]
        for task_name, task in _tasks(cell).items()
        if task_name == "unknown"
    )


def test_empty_population_has_a_null_recall():
    assert rag_recall._metric(0, 0) == {
        "numerator": 0,
        "denominator": 0,
        "recall_at_8": None,
    }


def test_empty_evidence_is_counted_and_excluded(f1, monkeypatch):
    original = rag_recall.resolve

    def without_evidence(*, state, **query):
        answer = original(state=state, **query)
        return type(answer)(answer.value, (), ())

    monkeypatch.setattr(rag_recall, "resolve", without_evidence)
    result = rag_recall.evaluate(
        f1,
        files.read_world_manifest(f1),
        renderings=(vocab.RENDERINGS[0],),
        tiers=(tuple(vocab.TIERS)[-1],),
    )
    cell = result["cells"][0]
    assert cell["excluded_empty_evidence"] > 0
    assert cell["current"]["denominator"] == 0
    assert cell["current"]["recall_at_8"] is None


def test_sealed_world_is_refused_before_enumeration_or_replay(f1, tmp_path, monkeypatch, capsys):
    sealed = tmp_path / "sealed"
    shutil.copytree(f1, sealed)
    original = files.read_world_manifest(sealed)
    expected = files.write_world_manifest(
        sealed,
        world_id=original["world_id"],
        generator_version=original["generator_version"],
        seed=derive_sealed_seed(BODY_SHA256, 0),
        split="sealed",
        parameters=original["parameters"],
        tokenizer=original["tokenizer"],
        seal={"manifest_sha256": BODY_SHA256, "index": 0},
    )

    def sentinel(*args, **kwargs):
        pytest.fail("world enumeration or replay ran before sealed preflight")

    monkeypatch.setattr(oracle_input.os, "listdir", sentinel)
    monkeypatch.setattr(rag_recall, "load_world", sentinel)
    assert main.main(_arguments(sealed, expected_world=expected, split="sealed")) == 2
    assert "sealed" in capsys.readouterr().err


def test_world_hash_is_refused_before_enumeration_or_replay(f1, monkeypatch, capsys):
    def sentinel(*args, **kwargs):
        pytest.fail("world enumeration or replay ran before hash preflight")

    monkeypatch.setattr(oracle_input.os, "listdir", sentinel)
    monkeypatch.setattr(rag_recall, "load_world", sentinel)
    assert main.main(_arguments(f1, expected_world="0" * 64)) == 2
    assert "world hash" in capsys.readouterr().err

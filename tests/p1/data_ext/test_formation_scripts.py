from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from fcl.bench.data import assemble, labels, render, replay
from fcl.bench.data.banks import bank
from fcl.bench.data.hooks import PieceDraft
from fcl.contracts import canon, files, matching, vocab
from fcl.contracts.errors import BAD_REQUEST, ContractError, FormatError
from fcl.model.data_ext import cue_audit, cue_hard, ext_base, formation_scripts as formation
from fcl.model.data_ext.extension import (
    BASE_FILES,
    CUE_FILES,
    NAME_SPANS,
    NEIGHBOURS,
    QUESTION_PAIRS,
    QUESTIONS,
    build_question_registry,
    make_question_id,
    read_extension,
    write_extension,
)

_SEED = 1000001
_PLACE = {"A": "Mera", "B": "Pold", "C": "Venn", "D": "Torm"}
_PERSON = {"A": "Tavin", "B": "Peln", "C": "Wenra", "D": "Kerd"}
_THING = {"A": "crulk", "B": "frulk", "C": "drulk", "D": "brulk"}
_RETURN = "AAABABB"
_MIXED = "AAADDDBCBC"
_AT_THRESHOLD = "AAADDDBBCBC"


def _world(order):
    counts = Counter()
    obs = []
    contexts = [{"context": c, "family": "F1", "place": _PLACE[c], "schema": "a" if c in "AD" else c}
                for c in dict.fromkeys(order)]
    for index, context in enumerate(order):
        day = index + 1
        count = counts[context]
        place, person, thing = _PLACE[context], _PERSON[context], _THING[context]
        role = {"place": place, "person": person, "role": "keeper"}
        inst = {
            "stmt": f"i-{day}", "kind": "INST", "context": context, "day": day,
            "slots": {**role, "thing": thing, "verb": "kerm", "outcome": "froze", "restate": False},
        }
        bind = {"stmt": f"b-{day}", "kind": "BIND", "context": context, "day": day, "slots": role}
        statements = (bind, inst) if count == 0 else (inst,)
        rendered = render.render_piece(statements, family="F1", day=day, bank=bank("dev"),
                                       variants=(0,) * len(statements))
        piece = files.Piece("session", day, f"p-{day}", rendered.text)
        draft = PieceDraft(_SEED, "obs", index, (context,), "F1", day, statements,
                           count == 0, count > 0 and context != order[index - 1])
        obs.append(assemble.BuiltPiece(draft, rendered.text, rendered.variants, "obs",
                                       frozenset(), piece, {}))
        counts[context] += 1
    record = {"world_id": "w-hand", "contexts": contexts,
              "statements": [stmt for piece in obs for stmt in piece.draft.statements]}
    parts = [[(piece.draft.contexts[0], [stmt["stmt"] for stmt in piece.draft.statements])] for piece in obs]
    marked = labels.label_pieces(record, "obs", [piece.piece for piece in obs], parts)
    return SimpleNamespace(
        split="dev", world_id="w-hand", seed=_SEED, record=record,
        pieces={"obs": [replace(piece, label=label) for piece, label in zip(obs, marked, strict=True)]},
    )


def _script(world, kind):
    return next(script for script in formation.formation_scripts(world) if script.header["script"] == kind)


def _rows(script, kind):
    return [row for row in script.oracle if row["kind"] == kind]


def _change(script, row, **changes):
    return replace(script, oracle=tuple({**entry, **changes} if entry is row else entry
                                        for entry in script.oracle))


def test_return_preserves_original_observations_and_answer_boundary():
    world = _world(_RETURN)
    script = _script(world, "return")
    assert script.header["known"] == ["A"]
    assert script.header["fresh"] == ["B"]
    assert [row["seq"] for row in script.learner] == list(range(1, 8))
    assert [row["piece_id"] for row in script.learner] == [piece.piece.piece_id for piece in world.pieces["obs"]]
    assert [row["text"].encode() for row in script.learner] == [piece.text.encode() for piece in world.pieces["obs"]]
    (reply,) = _rows(script, "reply")
    assert (reply["after"], reply["context"], reply["observed_count"]) == (4, "B", 1)
    assert not reply["reached_m"]
    assert labels.proper_nouns(reply["answer"], _PLACE.values()) == ["Pold"]
    formation.validate_script(script, world)


@pytest.mark.parametrize(("gap", "present"), [(19, True), (20, False)])
def test_return_window_is_measured_in_the_base_stream(gap, present):
    world = _world("AAAB" + "C" * gap + "A")
    scripts = formation.formation_scripts(world)
    assert any(script.header["script"] == "return" and script.header["fresh"] == ["B"]
               for script in scripts) is present


@pytest.mark.parametrize(("damage", "message"), [
    ("swap", "base order"),
    ("hole", "context prefix"),
])
def test_invalid_observation_order_or_prefix_is_refused(damage, message):
    world = _world(_RETURN)
    script = _script(world, "return")
    learner = list(script.learner)
    if damage == "swap":
        learner[1], learner[2] = learner[2], learner[1]
    else:
        del learner[1]
    changed = replace(script, learner=tuple({**row, "seq": seq} for seq, row in enumerate(learner, 1)))
    with pytest.raises(ContractError, match=message):
        formation.validate_script(changed, world)


@pytest.mark.parametrize("damage", ["early", "place"])
def test_return_refuses_early_or_misdirected_reply(damage):
    world = _world(_RETURN)
    script = _script(world, "return")
    (reply,) = _rows(script, "reply")
    if damage == "early":
        changed = _change(script, reply, after=3)
        message = "reply timing"
    else:
        changed = _change(script, reply, answer=reply["answer"].replace("Pold", "Mera"))
        message = "reply text"
    with pytest.raises(ContractError, match=message):
        formation.validate_script(changed, world)


@pytest.mark.parametrize(("order", "counts", "pending"), [
    (_MIXED, [2, 1], True),
    (_AT_THRESHOLD, [3, 1], False),
], ids=["both-pending", "at-threshold"])
def test_mixed_schedules_two_locations_and_counts_at_b_return(order, counts, pending):
    world = _world(order)
    script = _script(world, "mixed")
    assert script.header["known"] == ["A", "D"]
    assert script.header["fresh"] == ["B", "C"]
    assert script.header["both_below_m"] is pending
    assert [(row["after"], row["context"]) for row in _rows(script, "step") if row["opens_buffer"]] == [
        (7, "B"), (order.index("C") + 1, "C"),
    ]
    replies = _rows(script, "reply")
    assert [(reply["after"], reply["context"]) for reply in replies] == [(7 + counts[0], "B"), (7 + counts[0], "C")]
    assert [reply["observed_count"] for reply in replies] == counts
    assert [reply["reached_m"] for reply in replies] == [not pending, False]
    assert [labels.proper_nouns(reply["answer"], _PLACE.values()) for reply in replies] == [["Pold"], ["Venn"]]
    formation.validate_script(script, world)


@pytest.mark.parametrize("damage", ["early", "context", "place"])
def test_mixed_refuses_early_or_misdirected_reply(damage):
    world = _world(_MIXED)
    script = _script(world, "mixed")
    first, second = _rows(script, "reply")
    if damage == "early":
        changed = _change(script, second, after=7)
        message = "reply timing"
    elif damage == "context":
        changed = _change(script, second, context=first["context"])
        message = "reply timing"
    else:
        changed = _change(script, second, answer=first["answer"])
        message = "reply text"
    with pytest.raises(ContractError, match=message):
        formation.validate_script(changed, world)


def test_ask_replays_told_sentence_before_rescoring_the_same_question(monkeypatch):
    world = _world(_RETURN)
    states = []
    answer = formation._answer

    def observe(query, state):
        value = answer(query, state)
        states.append((query.subtype, dict(query.slots), set(state.order), value))
        return value

    monkeypatch.setattr(formation, "_answer", observe)
    script = _script(world, "ask")
    assert script.script_id != _script(world, "return").script_id
    events = [row for row in script.oracle if row.get("after") == 3]
    assert [row["kind"] for row in events] == ["step", "question", "reply", "question"]
    _, initial, reply, repeated = events
    assert (initial["stage"], repeated["stage"]) == ("before_reply", "after_reply")
    question_id = initial["question_id"]
    assert repeated["question_id"] == question_id
    assert initial["gold"] == repeated["gold"] == vocab.HOLD_ANSWER
    assert "Pold" in script.question_texts[question_id]
    assert not any("Pold" in row["text"] for row in script.learner[:3])
    assert reply["observed_count"] == 0 and not reply["reached_m"]
    first = world.pieces["obs"][3]
    told = first.draft.statements[0]
    assert reply["told_stmt"] == told["stmt"]
    sentence = render.render_statement(told, bank("dev"), first.variants[0], family="F1").text
    assert reply["answer"].endswith(sentence) and sentence in first.text
    (observed,) = [row for row in _rows(script, "question")
                   if row["question_id"] == question_id and row["stage"] == "followup"]
    assert (observed["after"], observed["gold"]) == (4, "froze")
    prior = {stmt["stmt"] for piece in world.pieces["obs"][:3] for stmt in piece.draft.statements}
    resolved = [(ids, gold) for subtype, slots, ids, gold in states
                if (subtype, slots) == (initial["subtype"], initial["slots"])]
    assert (prior, vocab.HOLD_ANSWER) in resolved
    assert (prior | {reply["told_stmt"]}, vocab.HOLD_ANSWER) in resolved
    formation.validate_script(script, world)


@pytest.mark.parametrize("damage", ["gold", "marker", "foreign-name", "foreign-sentence"])
def test_ask_refuses_the_question_gold_markers_and_foreign_content(damage):
    world = _world(_RETURN)
    script = _script(world, "ask")
    (reply,) = _rows(script, "reply")
    (_, _, post) = [row for row in _rows(script, "question")
                    if row["question_id"] == _rows(script, "question")[0]["question_id"]]
    foreign = world.pieces["obs"][0]
    statement = render.render_statement(foreign.draft.statements[0], bank("dev"),
                                        foreign.variants[0], family="F1").text
    extra = {"gold": vocab.OUTCOMES[post["gold"]], "marker": "new",
             "foreign-name": "Tavin", "foreign-sentence": statement}[damage]
    changed = _change(script, reply, answer=f"{reply['answer']} {extra}.")
    with pytest.raises(ContractError, match="reply text"):
        formation.validate_script(changed, world)


def test_ask_excludes_exposed_followups_and_keeps_original_denominator():
    world = _world(_RETURN)
    ordinary = _script(world, "return")
    script = _script(world, "ask")
    (reply,) = _rows(script, "reply")
    candidates = _rows(ordinary, "question")
    exposed = {row["question_id"] for row in candidates
               if row["gold"] in matching.find_values(reply["answer"], row["value_domain"])}
    remaining = {row["question_id"] for row in _rows(script, "question") if row["stage"] == "followup"}
    assert exposed
    assert set(script.header["excluded_followup_ids"]) == exposed
    assert script.header["followup_candidate_count"] == len(candidates) == len(exposed) + len(remaining)
    assert not exposed & remaining
    assert set(script.question_texts) == remaining
    leaked = next(row for row in candidates if row["question_id"] in exposed)
    changed = replace(script, oracle=(*script.oracle, leaked),
                      question_texts={**script.question_texts, leaked["question_id"]: ordinary.question_texts[leaked["question_id"]]})
    with pytest.raises(ContractError, match="question references"):
        formation.validate_script(changed, world)


def test_oracle_labels_are_recalculated_on_the_partial_stream():
    world = _world("DAAABCABB")
    script = _script(world, "return")
    base_labels = {piece.piece.piece_id: piece.label for piece in world.pieces["obs"]}
    steps = _rows(script, "step")
    assert all(step["context_case"] == base_labels[step["piece_id"]]["context_case"] for step in steps)
    first = steps[0]
    assert first["boundary"] == "open" and base_labels[first["piece_id"]]["boundary"] == "switch"
    assert first["schema_case"] == "form" and base_labels[first["piece_id"]]["schema_case"] == "accommodate"
    for field in ("boundary", "schema_case"):
        with pytest.raises(ContractError, match="partial observation stream"):
            formation.validate_script(_change(script, first, **{field: base_labels[first["piece_id"]][field]}), world)


def test_learner_script_refuses_kind_in_id_or_reply_text_in_obs():
    world = _world(_RETURN)
    script = _script(world, "ask")
    assert len(script.script_id) == 18 and script.script_id.startswith("s-")
    assert script.learner == _script(world, "return").learner
    with pytest.raises(ContractError, match="opaque hash"):
        formation.validate_script(replace(script, script_id=f"ask-{script.script_id}"), world)
    first, *rest = script.learner
    (reply,) = _rows(script, "reply")
    tampered = {**first, "text": f"{first['text']} {reply['answer']}"}
    with pytest.raises(ContractError, match="observation text differs"):
        formation.validate_script(replace(script, learner=(tampered, *rest)), world)


def test_oracle_rows_refuse_extra_fields():
    world = _world(_RETURN)
    script = _script(world, "ask")
    for kind in ("header", "step", "reply", "question"):
        row = _rows(script, kind)[0]
        with pytest.raises(ContractError, match="Additional properties"):
            formation.validate_script(_change(script, row, extra=True), world)


@pytest.fixture(scope="module")
def verified_inputs(counter, tmp_path_factory):
    root = tmp_path_factory.mktemp("formation-world")
    base = root / "base-input"
    source = root / "cue-input"
    ext_base.build_ext_base("dev-A", _SEED, counter, base)
    (verified,) = cue_hard.build_cue_hard(base, counter, source)
    assert verified.cue_world is not None
    return base, source, verified


def _tree(root):
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def _jsonl(data):
    return [canon.parse_json(line) for line in data.splitlines()]


def _script_extension(folder, base, script=None):
    script_id = "s-0123456789abcdef"
    question_text = "Which outcome is being recalled?"
    question_id = make_question_id(base.world_id, question_text)
    learner_path = f"learner/scripts/{script_id}.jsonl"
    oracle_path = f"oracle/scripts/{script_id}.jsonl"
    if script is None:
        learner = ({"seq": 1, "piece_id": "p-1", "kind": "obs", "text": "[Day 1] Mera hall."},)
        oracle = (
            {
                "kind": "header", "script_id": script_id, "script": "return", "known": ["A"],
                "fresh": ["B"], "m": 3, "both_below_m": False, "followup_candidate_count": 1,
                "excluded_followup_ids": [],
            },
            {
                "kind": "step", "after": 1, "piece_id": "p-1", "context": "A", "opens_buffer": False,
                "context_case": "form", "schema_case": "form", "boundary": "open",
            },
            {
                "kind": "reply", "after": 1, "context": "B", "answer": "No, none of those. I mean Pold hall.",
                "told_stmt": None, "observed_count": 0, "reached_m": False,
            },
            {
                "kind": "question", "after": 1, "question_id": question_id, "context": "B", "gold": "froze",
                "subtype": "r-inst", "value_domain": "outcome",
                "slots": {"place": "Pold", "person": "Peln", "verb": "kerm", "thing": "frulk"},
                "stage": "followup",
            },
        )
        question_texts = [question_text]
    else:
        old_to_new = {
            old_id: make_question_id(base.world_id, text)
            for old_id, text in script.question_texts.items()
        }
        question_texts = list(script.question_texts.values())
        learner = script.learner
        oracle_rows = []
        for original in script.oracle:
            row = dict(original)
            if row["kind"] == "header":
                row["script_id"] = script_id
            elif row["kind"] == "question":
                row["question_id"] = old_to_new[row["question_id"]]
            oracle_rows.append(row)
        oracle = tuple(oracle_rows)
        question_id = next(row["question_id"] for row in oracle if row["kind"] == "question")
        question_text = dict(zip(old_to_new.values(), question_texts, strict=True))[question_id]
    write_extension(
        folder, part="dev-repeat+thin-path", column=base.seed_range, base=base, cue_world=None, rules={},
        files_map={
            QUESTIONS: build_question_registry(base.world_id, question_texts),
            QUESTION_PAIRS: (), NEIGHBOURS: (), NAME_SPANS: (),
            cue_audit.ITEMS: (), cue_audit.ROUTES: (), learner_path: learner, oracle_path: oracle,
        },
        allowed_files=BASE_FILES | CUE_FILES | {learner_path, oracle_path},
    )
    return folder, script_id, question_id, learner_path, oracle_path


def _extension_contents(folder):
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in folder.rglob("*") if path.is_file() and path.name != "manifest.json"
    }


def _consume_extension(folder, base, allowed_files, consumer, out):
    if consumer == "reader":
        return read_extension(folder, base=base, allowed_files=allowed_files)
    return write_extension(
        out, part="dev-repeat+thin-path", column=base.seed_range, base=base,
        cue_world=None, rules={}, files_map=_extension_contents(folder), allowed_files=allowed_files,
    )


def _rehash_extension(folder, updates):
    record = canon.parse_json((folder / "manifest.json").read_bytes())
    for name, rows in updates.items():
        data = rows if isinstance(rows, bytes) else b"".join(canon.json_bytes(row) + b"\n" for row in rows)
        (folder / name).write_bytes(data)
        record["files"][name] = hashlib.sha256(data).hexdigest()
    (folder / "manifest.json").write_bytes(canon.json_bytes(record) + b"\n")


def _replaced_script_question(folder, base, oracle_path, oracle, text, *, gold=None):
    question = next(row for row in oracle if row["kind"] == "question")
    question["question_id"] = make_question_id(base.world_id, text)
    if gold is not None:
        question["gold"] = gold
    _rehash_extension(folder, {
        oracle_path: oracle,
        QUESTIONS: build_question_registry(base.world_id, [text]),
    })


@pytest.mark.parametrize("damage", [
    "header-extra", "step-extra", "reply-extra", "question-extra", "step-question-id", "reply-question-id",
])
def test_rehashed_oracle_script_rows_are_closed(verified_inputs, tmp_path, damage):
    _, _, verified = verified_inputs
    folder, _, _, _, oracle_path = _script_extension(tmp_path / "extension", verified.base)
    oracle = _jsonl((folder / oracle_path).read_bytes())
    row = {
        "header-extra": oracle[0], "step-extra": oracle[1], "reply-extra": oracle[2],
        "question-extra": oracle[3], "step-question-id": oracle[1], "reply-question-id": oracle[2],
    }[damage]
    if damage.endswith("question-id"):
        question_text = "A separate attack question for an excluded row?"
        attack_id = make_question_id(verified.base.world_id, question_text)
        row["question_id"] = attack_id
        questions = build_question_registry(
            verified.base.world_id, ["Which outcome is being recalled?", question_text],
        )
        _rehash_extension(folder, {oracle_path: oracle, QUESTIONS: questions})
    else:
        row["extra"] = True
        _rehash_extension(folder, {oracle_path: oracle})
    with pytest.raises(FormatError, match="Additional properties"):
        read_extension(
            folder, base=verified.base,
            allowed_files=BASE_FILES | CUE_FILES | {
                "learner/scripts/s-0123456789abcdef.jsonl", oracle_path,
            },
        )


@pytest.mark.parametrize("damage", ["header-path", "step-after", "step-piece-id"])
def test_rehashed_oracle_script_path_and_step_pairs_match(verified_inputs, tmp_path, damage):
    _, _, verified = verified_inputs
    folder, _, _, _, oracle_path = _script_extension(tmp_path / "extension", verified.base)
    oracle = _jsonl((folder / oracle_path).read_bytes())
    if damage == "header-path":
        oracle[0]["script_id"] = "s-ffffffffffffffff"
    elif damage == "step-after":
        oracle[1]["after"] = 2
    else:
        oracle[1]["piece_id"] = "p-2"
    _rehash_extension(folder, {oracle_path: oracle})
    with pytest.raises(FormatError):
        read_extension(
            folder, base=verified.base,
            allowed_files=BASE_FILES | CUE_FILES | {
                "learner/scripts/s-0123456789abcdef.jsonl", oracle_path,
            },
        )


@pytest.mark.parametrize("consumer", ["reader", "writer"])
def test_rehashed_added_followup_must_be_evaluable_as_question_form(verified_inputs, tmp_path, consumer):
    _, _, verified = verified_inputs
    folder, _, _, learner_path, oracle_path = _script_extension(tmp_path / "extension", verified.base)
    oracle = _jsonl((folder / oracle_path).read_bytes())
    original = next(row for row in oracle if row["kind"] == "question")
    text = "Which role was discussed?"
    question_id = make_question_id(verified.base.world_id, text)
    assert question_id != original["question_id"]
    added = {
        **original, "question_id": question_id, "gold": "keeper", "subtype": "r-inst",
        "value_domain": "role", "slots": {},
    }
    oracle[0]["followup_candidate_count"] = 2
    oracle.append(added)
    _rehash_extension(folder, {
        oracle_path: oracle,
        QUESTIONS: build_question_registry(
            verified.base.world_id, ["Which outcome is being recalled?", text],
        ),
    })
    registry = _jsonl((folder / QUESTIONS).read_bytes())
    manifest = canon.parse_json((folder / "manifest.json").read_bytes())
    assert oracle[0]["followup_candidate_count"] == 2
    assert [row["question_id"] for row in registry] == sorted(row["question_id"] for row in registry)
    assert {row["question_id"] for row in registry} == {original["question_id"], question_id}
    assert all(
        manifest["files"][name] == hashlib.sha256((folder / name).read_bytes()).hexdigest()
        for name in (oracle_path, QUESTIONS)
    )
    out = tmp_path / "published"
    with pytest.raises(FormatError):
        _consume_extension(
            folder, verified.base,
            BASE_FILES | CUE_FILES | {learner_path, oracle_path}, consumer, out,
        )
    if consumer == "writer":
        assert not out.exists()


@pytest.mark.parametrize("consumer", ["reader", "writer"])
@pytest.mark.parametrize("slots", [
    {"place": "Pold"},
    {"place": "Pold", "person": "Peln", "thing": "frulk"},
], ids=["missing-slot", "extra-slot"])
def test_rehashed_script_supported_form_rejects_missing_or_extra_slots(
    verified_inputs, tmp_path, consumer, slots,
):
    _, _, verified = verified_inputs
    folder, _, _, learner_path, oracle_path = _script_extension(tmp_path / "extension", verified.base)
    oracle = _jsonl((folder / oracle_path).read_bytes())
    question = next(row for row in oracle if row["kind"] == "question")
    question.update(subtype="r-bind", value_domain="role", slots=slots, gold="keeper")
    _rehash_extension(folder, {oracle_path: oracle})
    out = tmp_path / "published"
    with pytest.raises(FormatError):
        _consume_extension(
            folder, verified.base,
            BASE_FILES | CUE_FILES | {learner_path, oracle_path}, consumer, out,
        )
    if consumer == "writer":
        assert not out.exists()


@pytest.mark.parametrize("damage", [
    "question-too-late", "reply-too-late", "question-before-step", "reply-before-step",
    "event-after-is-stale",
])
@pytest.mark.parametrize("consumer", ["reader", "writer"])
def test_rehashed_script_questions_and_replies_follow_step_order(verified_inputs, tmp_path, damage, consumer):
    _, _, verified = verified_inputs
    folder, _, _, learner_path, oracle_path = _script_extension(tmp_path / "extension", verified.base)
    oracle = _jsonl((folder / oracle_path).read_bytes())
    header, step, reply, question = oracle
    learner = _jsonl((folder / learner_path).read_bytes())
    if damage == "question-too-late":
        question["after"] = 2
    elif damage == "reply-too-late":
        reply["after"] = 2
    elif damage == "question-before-step":
        oracle = [header, question, step, reply]
    elif damage == "reply-before-step":
        oracle = [header, reply, step, question]
    else:
        second_step = {
            **step, "after": 2, "piece_id": "p-2", "context": "B",
        }
        learner.append({"seq": 2, "piece_id": "p-2", "kind": "obs", "text": "[Day 2] Pold hall."})
        oracle = [header, step, second_step, reply, {**question, "after": 2}]
    _rehash_extension(folder, {learner_path: learner, oracle_path: oracle})
    out = tmp_path / "published"
    with pytest.raises(FormatError):
        _consume_extension(
            folder, verified.base,
            BASE_FILES | CUE_FILES | {learner_path, oracle_path}, consumer, out,
        )
    if consumer == "writer":
        assert not out.exists()


@pytest.mark.parametrize("consumer", ["reader", "writer"])
def test_rehashed_script_requires_at_least_one_paired_step(verified_inputs, tmp_path, consumer):
    _, _, verified = verified_inputs
    folder, _, _, learner_path, oracle_path = _script_extension(tmp_path / "extension", verified.base)
    oracle = [row for row in _jsonl((folder / oracle_path).read_bytes()) if row["kind"] != "step"]
    _rehash_extension(folder, {learner_path: b"", oracle_path: oracle})
    out = tmp_path / "published"
    with pytest.raises(FormatError):
        _consume_extension(
            folder, verified.base,
            BASE_FILES | CUE_FILES | {learner_path, oracle_path}, consumer, out,
        )
    if consumer == "writer":
        assert not out.exists()


def test_rehashed_script_header_excluded_followups_are_not_question_references(verified_inputs, tmp_path):
    _, _, verified = verified_inputs
    folder, _, _, _, oracle_path = _script_extension(tmp_path / "extension", verified.base)
    oracle = _jsonl((folder / oracle_path).read_bytes())
    oracle[0]["excluded_followup_ids"] = [make_question_id(verified.base.world_id, "excluded candidate")]
    _rehash_extension(folder, {oracle_path: oracle})
    read_extension(
        folder, base=verified.base,
        allowed_files=BASE_FILES | CUE_FILES | {
            "learner/scripts/s-0123456789abcdef.jsonl", oracle_path,
        },
    )


@pytest.mark.parametrize("form", ["froze", "freeze"])
def test_rehashed_script_question_rejects_gold_and_outcome_form_leak(verified_inputs, tmp_path, form):
    _, _, verified = verified_inputs
    folder, _, _, _, oracle_path = _script_extension(tmp_path / "extension", verified.base)
    oracle = _jsonl((folder / oracle_path).read_bytes())
    leaked_text = f"Which outcome is being recalled? {form.upper()}."
    _replaced_script_question(folder, verified.base, oracle_path, oracle, leaked_text)
    with pytest.raises(FormatError, match="contains its answer"):
        read_extension(
            folder, base=verified.base,
            allowed_files=BASE_FILES | CUE_FILES | {
                "learner/scripts/s-0123456789abcdef.jsonl", oracle_path,
            },
        )


def test_rehashed_script_skips_answer_scan_for_hold_gold(verified_inputs, tmp_path):
    _, _, verified = verified_inputs
    ask = _script(_world(_RETURN), "ask")
    folder, _, _, learner_path, oracle_path = _script_extension(
        tmp_path / "extension", verified.base, ask,
    )
    oracle = _jsonl((folder / oracle_path).read_bytes())
    (before,) = [row for row in oracle if row["kind"] == "question" and row["stage"] == "before_reply"]
    original_id = before["question_id"]
    lifecycle = [row for row in oracle if row["kind"] == "question" and row["question_id"] == original_id]
    assert [row["stage"] for row in lifecycle] == ["before_reply", "after_reply", "followup"]
    text = f"Which outcome was mentioned as {vocab.HOLD_ANSWER} before it was known?"
    held_id = make_question_id(verified.base.world_id, text)
    assert held_id != original_id
    for row in lifecycle:
        row["question_id"] = held_id
        if row["stage"] in ("before_reply", "after_reply"):
            row["gold"] = vocab.HOLD_ANSWER
    registry_texts = [
        text if row["question_id"] == original_id else row["text"]
        for row in _jsonl((folder / QUESTIONS).read_bytes())
    ]
    _rehash_extension(folder, {
        oracle_path: oracle,
        QUESTIONS: build_question_registry(verified.base.world_id, registry_texts),
    })
    assert [row["question_id"] for row in lifecycle] == [held_id, held_id, held_id]
    assert lifecycle[-1]["gold"] != vocab.HOLD_ANSWER
    read_extension(
        folder, base=verified.base,
        allowed_files=BASE_FILES | CUE_FILES | {learner_path, oracle_path},
    )


def test_rehashed_ask_rejects_hold_on_followup(verified_inputs, tmp_path):
    _, _, verified = verified_inputs
    ask = _script(_world(_RETURN), "ask")
    folder, _, _, learner_path, oracle_path = _script_extension(
        tmp_path / "extension", verified.base, ask,
    )
    oracle = _jsonl((folder / oracle_path).read_bytes())
    followup = next(row for row in oracle if row["kind"] == "question" and row["stage"] == "followup")
    followup["gold"] = vocab.HOLD_ANSWER
    _rehash_extension(folder, {oracle_path: oracle})
    with pytest.raises(FormatError):
        read_extension(
            folder, base=verified.base,
            allowed_files=BASE_FILES | CUE_FILES | {learner_path, oracle_path},
        )


def test_rehashed_non_ask_script_rejects_hold_gold(verified_inputs, tmp_path):
    _, _, verified = verified_inputs
    folder, _, _, learner_path, oracle_path = _script_extension(tmp_path / "extension", verified.base)
    oracle = _jsonl((folder / oracle_path).read_bytes())
    question = next(row for row in oracle if row["kind"] == "question")
    question["gold"] = vocab.HOLD_ANSWER
    _rehash_extension(folder, {oracle_path: oracle})
    with pytest.raises(FormatError):
        read_extension(
            folder, base=verified.base,
            allowed_files=BASE_FILES | CUE_FILES | {learner_path, oracle_path},
        )


@pytest.mark.parametrize("damage", ["empty", "non-string-kind"])
def test_rehashed_oracle_script_rejects_empty_or_invalid_rows(verified_inputs, tmp_path, damage):
    _, _, verified = verified_inputs
    folder, _, _, _, oracle_path = _script_extension(tmp_path / "extension", verified.base)
    rows = b"" if damage == "empty" else [{"kind": 7}]
    _rehash_extension(folder, {oracle_path: rows, QUESTIONS: []})
    with pytest.raises(FormatError):
        read_extension(
            folder, base=verified.base,
            allowed_files=BASE_FILES | CUE_FILES | {
                "learner/scripts/s-0123456789abcdef.jsonl", oracle_path,
            },
        )


def test_cumulative_cli_preserves_cue_and_replays_bytes(verified_inputs, tokenizer_folder, tmp_path):
    base, source, verified = verified_inputs
    world_id = verified.base.world_id
    first, second = tmp_path / "first", tmp_path / "second"
    for out in (first, second):
        assert formation.main([
            "--tokenizer", str(tokenizer_folder), "--base", str(base), "--input", str(source), "--out", str(out),
        ]) == 0
    assert _tree(first) == _tree(second)
    cue_dir = Path("cue-worlds") / world_id
    assert _tree(first / cue_dir) == _tree(source / cue_dir)
    ext_dir = first / "ext" / world_id
    tree = _tree(ext_dir)
    allowed = set(tree) - {"manifest.json"}
    manifest = read_extension(ext_dir, base=verified.base, allowed_files=allowed)
    assert (manifest.part, manifest.cue_world) == ("dev-repeat+thin-path", verified.cue_world)
    assert manifest.rules == {**verified.rules, "formation_scripts": "formation-script-1"}
    for name in (BASE_FILES | CUE_FILES) - {QUESTIONS}:
        assert tree[name] == (source / "ext" / world_id / name).read_bytes()
    source_questions = _jsonl((source / "ext" / world_id / QUESTIONS).read_bytes())
    registry = _jsonl(tree[QUESTIONS])
    assert all(row in registry for row in source_questions)
    assert all(row["question_id"] == "q-" + hashlib.sha256(f"{world_id}:{row['text']}".encode()).hexdigest()[:16]
               for row in registry)
    base_obs = {row["piece_id"]: row["text"]
                for row in _jsonl((base / "base" / world_id / files.STREAM_FILES["obs"]).read_bytes())}
    learner = {Path(name).stem: _jsonl(tree[name]) for name in allowed if name.startswith("learner/scripts/")}
    oracle = {Path(name).stem: _jsonl(tree[name]) for name in allowed if name.startswith("oracle/scripts/")}
    assert learner and learner.keys() == oracle.keys()
    assert {rows[0]["script"] for rows in oracle.values()} == {"return", "mixed", "ask"}
    for script_id, rows in learner.items():
        assert len(script_id) == 18 and script_id.startswith("s-") and int(script_id[2:], 16) >= 0
        assert all(row.keys() == {"seq", "piece_id", "kind", "text"}
                   and row["kind"] == "obs" and row["text"] == base_obs[row["piece_id"]] for row in rows)
        assert oracle[script_id][0]["script_id"] == script_id
    refs = {row["question_id"] for rows in oracle.values() for row in rows if row["kind"] == "question"}
    assert {row["question_id"] for row in registry} == refs | {row["question_id"] for row in source_questions}


def test_cli_without_cue_reference_never_opens_or_publishes_one(verified_inputs, counter, tmp_path, monkeypatch):
    base, _, verified = verified_inputs
    source, out = tmp_path / "input", tmp_path / "output"
    (without,) = cue_hard.build_cue_hard(base, counter, source, share=0)
    assert without.cue_world is None

    def unexpected(*args, **kwargs):
        pytest.fail("a cue world was opened without a reference")

    monkeypatch.setattr(formation, "open_cue_world", unexpected)
    (manifest,) = formation.build_formation_scripts(base, source, counter, out)
    assert manifest.base == verified.base and manifest.cue_world is None
    assert not (out / "cue-worlds").exists()


def test_cli_rejects_missing_referenced_cue_before_publication(verified_inputs, counter, tmp_path):
    base, source, _ = verified_inputs
    copied, out = tmp_path / "input", tmp_path / "output"
    shutil.copytree(source / "ext", copied / "ext")
    with pytest.raises(ContractError, match="cue world folders"):
        formation.build_formation_scripts(base, copied, counter, out)
    assert not out.exists()


@pytest.mark.parametrize("path_case", [
    "parent-traversal", "source-link", "out-link", "same", "ancestor", "descendant", "exists", "tokenizer",
])
def test_cli_refuses_unsafe_paths_without_writes(tmp_path, capsys, path_case):
    base, source, tokenizer = [tmp_path / name for name in ("base", "source", "tokenizer")]
    for folder in (base, source, tokenizer):
        folder.mkdir()
    out = tmp_path / "output"
    if path_case == "parent-traversal":
        out = base / ".." / "output"
    elif path_case == "source-link":
        link = tmp_path / "link"
        link.symlink_to(source, target_is_directory=True)
        source = link
    elif path_case == "out-link":
        out.symlink_to(tmp_path / "absent", target_is_directory=True)
    elif path_case == "same":
        out = base
    elif path_case == "ancestor":
        out = tmp_path
    elif path_case == "descendant":
        out = source / "out"
    elif path_case == "exists":
        out.mkdir()
    else:
        out = tokenizer / "out"
    before = set(tmp_path.rglob("*"))
    with pytest.raises(ContractError) as error:
        formation.check_cli_paths(out=out, inputs=(base, source), tokenizer=tokenizer)
    assert error.value.code == BAD_REQUEST
    assert formation.main(["--base", str(base), "--input", str(source), "--tokenizer", str(tokenizer),
                           "--out", str(out)]) == 2
    assert capsys.readouterr().err.startswith("refused: BAD_REQUEST:")
    assert set(tmp_path.rglob("*")) == before


def test_formation_import_does_not_load_weight_libraries():
    result = subprocess.run(
        [sys.executable, "-B", "-c",
         "import sys; import fcl.model.data_ext.formation_scripts; "
         "assert {'torch', 'transformers'}.isdisjoint(sys.modules)"],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr

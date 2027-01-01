"""기록한 context로 채점 요청을 다시 만든다. 정해 둔 생성 출력과 무작위 초기화 모델을 쓴다."""

from __future__ import annotations

import json
import shutil
import sys
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from types import ModuleType

import pytest

from fcl.bench.arms import adapter as arm_adapter, ctx_compact
from fcl.bench.arms import rag as rag_arm
from fcl.bench.arms.adapter import TransformerAdapter
from fcl.bench.arms.carry import request_parts
from fcl.bench.arms.manifest import ARM_MODULES
from fcl.bench.eval import integrity, report
from fcl.contracts import canon, files, registry
from fcl.contracts.adapter import Answer, GeneratedText, SourcePiece, digest_state
from fcl.contracts.errors import INTERNAL, LEDGER_MISMATCH, FormatError
from fcl.runtime import manifest as records
from tests.p0 import runtime_doubles as doubles
from tests.p0.test_arm_ctx_compact import compact_registered
from tests.p0.test_eval_score import GIT, Harness, Scripted, copy_run, f1, relist, scored, worlds
from tests.p0.test_model_records import RECORDS, RecordingGroup

__all__ = ["compact_registered", "f1", "worlds"]

DERIVED = "outputs/derived.jsonl"
RAW_NOTES = ("First note", "  Second note  ", "Third note", "Fourth note")
NEW_ROOT = "f" * 64
NOTE_PROMPT = "Update the notes:\n"
PROBE_PROMPT = "Read a copy of the notes."


def test_diagnostic_parts_require_an_explicit_question_binding(tmp_path):
    path = tmp_path / "derived.jsonl"
    part = {"diagnostic": {
        "root_id": NEW_ROOT, "spans": [{"start": 0, "end": 1}], "text_sha256": NEW_ROOT,
    }}
    row = {"kind": "context", "item_id": "i1", "tier": "in", "ask_index": 1, "parts": [part]}
    path.write_bytes(canon.json_bytes(row) + b"\n")
    with pytest.raises(FormatError, match="question binding"):
        integrity._read_derived(path)
    row["question_request_sha256"] = NEW_ROOT
    path.write_bytes(canon.json_bytes(row) + b"\n")
    assert integrity._read_derived(path).requests == {("i1", "in", 1): NEW_ROOT}


def build_context(context):
    return "\n".join(part.text for part in context)


@contextmanager
def open_arm(patch, name):
    module = ModuleType(name)
    module.NAME = name
    module.CONTEXT_SCHEME = "recorded-newline"
    module.CONTEXT_FROM_RECORDS = True
    module.build_context = build_context
    original = dict(registry.ARMS["transformer"]), dict(ARM_MODULES)
    with patch.context() as marked:
        marked.setitem(registry.ARMS["transformer"], name, None)
        marked.setitem(ARM_MODULES, name, module)
        yield
    assert (registry.ARMS["transformer"], ARM_MODULES) == original


@pytest.fixture
def registered(monkeypatch):
    with open_arm(monkeypatch, "ctx-compact"), open_arm(monkeypatch, "rag"):
        yield


@pytest.fixture
def registered_bm25(monkeypatch):
    monkeypatch.setitem(registry.ARMS["transformer"], rag_arm.NAME, None)
    yield


@pytest.fixture(scope="session")
def little_world(tmp_path_factory, f1):
    """앞 칸과 끝 칸에 모두 있는 문항 둘만 남긴 손 세계."""
    world = tmp_path_factory.mktemp("two-questions")
    shutil.copytree(f1, world, dirs_exist_ok=True)
    manifest = files.read_world_manifest(world)
    cuts = files.read_cuts(world / files.CUTS_FILE)
    keep = set(cuts["doc"]["near"]["item_ids"][:2])
    assert len(keep) == 2 and keep <= set(cuts["doc"]["over2"]["item_ids"])
    for rendering in cuts.values():
        for cell in rendering.values():
            cell["item_ids"] = [item for item in cell["item_ids"] if item in keep]
    files.write_cuts(world / files.CUTS_FILE, cuts)
    items = files.read_items(world / files.ITEMS_FILE)
    for item in items:
        if item.item_id not in keep:
            (world / files.oracle_ctx_file(item.item_id)).unlink()
    files.write_items(world / files.ITEMS_FILE, [item for item in items if item.item_id in keep])
    for mode, path in files.QUESTION_FILES.items():
        questions = files.read_questions(world / path, mode)
        files.write_questions(world / path, [q for q in questions if q.item_id in keep], mode)
    fields = ("world_id", "generator_version", "seed", "split", "parameters", "tokenizer", "seal")
    files.write_world_manifest(world, **{name: manifest[name] for name in fields})
    return world


class NoteBackend(Scripted):
    def __init__(self, *args):
        super().__init__(*args)
        self.notes = iter(RAW_NOTES)

    def _answer(self, prompt, retry_index):
        if prompt.startswith(NOTE_PROMPT):
            return next(self.notes, "Later note")
        if prompt == PROBE_PROMPT:
            return RAW_NOTES[1]
        return super()._answer(prompt, retry_index)


class IdenticalBackend(Scripted):
    def _answer(self, prompt, retry_index):
        if prompt.startswith(NOTE_PROMPT):
            return "A note"
        return super()._answer(prompt, retry_index)


class ListingArm(TransformerAdapter):
    """시험에서 고른 parts를 실제 답 경로에 준다."""

    def selected(self, question):
        return tuple(self._pieces)

    def ask(self, question, mode):
        context = self.selected(question)
        parts = request_parts(self._arm, context, question, mode, chat_template=self._chat_template)
        answer = self._score_options(parts) if mode == "choice-pmi" else self._generate(parts)
        return replace(answer, context=context)


class SelectEnds(ListingArm):
    def selected(self, question):
        if len(self._pieces) < 2:
            return tuple(self._pieces)
        return self._pieces[0], self._pieces[-1]


class SelectNone(ListingArm):
    def selected(self, question):
        return ()


class NoteArm(ListingArm):
    def open_session(self, spec, backend, meter):
        super().open_session(spec, backend, meter)
        self.note = None

    def capabilities(self):
        return replace(super().capabilities(), sleep=True, fork_probe=True)

    def _make(self, text):
        prompt = NOTE_PROMPT + (self.note.text if self.note else "") + "\n" + text
        raw = self._backend.generate(prompt, max_new_tokens=8).text
        roots = tuple(piece.root_id for piece in self._pieces)
        self.note = GeneratedText(raw.strip(), roots, generation_index=1, trim="strip")
        return replace(self._change(), made=(self.note,))

    def feed_piece(self, piece):
        super().feed_piece(piece)
        return self._make(piece.text)

    def sleep(self):
        return self._make("Refresh what was retained.")

    def replace_source(self, root_id, replacement, remaining):
        super().replace_source(root_id, replacement, remaining)
        return self._make(replacement.text)

    def fork_probe(self, questions, mode):
        raw = self._backend.generate(PROBE_PROMPT, max_new_tokens=8).text
        return [Answer(raw, raw.strip(), "answer", context=self.selected(questions[0]))]

    def selected(self, question):
        return (self.note,) if self.note is not None else ()

    def state_digest(self):
        return digest_state({"pieces": self._pieces, "note": self.note})

    def save(self, directory):
        super().save(directory)
        value = None if self.note is None else [self.note.text, self.note.root_ids]
        (directory / "note.json").write_bytes(canon.json_bytes(value))

    def restore(self, directory):
        change = super().restore(directory)
        value = canon.parse_json((directory / "note.json").read_bytes())
        self.note = None if value is None else GeneratedText(value[0], tuple(value[1]))
        return change


class PairOfNotes(NoteArm):
    def feed_piece(self, piece):
        first = super().feed_piece(piece).made[0]
        second = replace(self._make(piece.text).made[0], generation_index=2)
        self.note = second
        return replace(self._change(), made=(first, second))


class ChangingNote(NoteArm):
    def capabilities(self):
        return replace(super().capabilities(), store=True)

    def end_feed(self):
        return self._make("Finish the notes.")

    def retract_source(self, root_id, remaining):
        super().retract_source(root_id, remaining)
        return self._make("Review the remaining pieces.")

    def store(self, action, item_id=None):
        if action == "offload":
            return [], self._make("Keep a note about the stored item.")
        return [{"item_id": item_id}], self._change()


def notes(root, world, *, adapter=NoteArm, backend=NoteBackend, **changes):
    return Harness(root, world, tiers=["over2"], arm="ctx-compact", adapter=adapter,
                   backend=backend, **changes)


def roots(harness):
    return [canon.root_id(piece.piece_id, piece.text) for piece in harness.stream]


def add(client, pieces):
    result = client.ok("experience_add", {"pieces": [{"kind": "doc", **p.to_record()} for p in pieces]})
    assert set(result) == {"pieces", "state_size"}


def answer(client, harness, item):
    response = harness.ask(client, item)
    assert response.error is None, response.error
    assert "context" not in response.data


def test_the_made_texts_and_the_lists_are_recorded(tmp_path, little_world, registered):
    harness = notes(tmp_path, little_world)
    run = harness.play(ask=lambda client, item: answer(client, harness, item))
    path = run / DERIVED
    entries = doubles.lines(path)
    count = harness.cuts["over2"]["pieces"]
    expected = [
        {
            "kind": "made", "index": index, "tier": "over2", "call_index": index,
            "trim": "strip", "root_ids": roots(harness)[:index], "text": raw.strip(),
            "text_sha256": canon.sha256_hex(raw.strip().encode()),
        }
        for index, raw in enumerate(RAW_NOTES[:count], start=1)
    ]
    assert entries == expected + [
        {"kind": "context", "item_id": item, "tier": "over2", "ask_index": 1,
         "parts": [{"made": count}]}
        for item in harness.asked_in("over2")
    ]
    outputs = records.read_done(run)["outputs"]
    assert outputs[DERIVED] == canon.sha256_file(path)
    result, meta = scored(run, little_world)
    assert result["invalid_reasons"] == []
    assert meta["ledger_checks"]["made_texts"] is True
    assert meta["question_match"] is True


def test_finishing_retracting_and_moving_can_make_text(tmp_path, registered):
    first, second = (SourcePiece.from_payload(doubles.piece(n)).root_id for n in (1, 2))
    with doubles.running(adapter=ChangingNote) as client:
        payload = doubles.start_payload(tmp_path, arm="ctx-compact", seeds={"world_seed": None})
        client.ok("session_start", payload)
        client.feed(1, 2)
        client.ok("store", {"action": "offload", "item_id": "p2"})
        client.ok("source_retract", {"root_id": first})
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    *made, context = doubles.lines(tmp_path / "runs/r1" / DERIVED)
    assert [row["call_index"] for row in made] == [1, 2, 3, 4, 5]
    assert [row["root_ids"] for row in made] == [
        [first], [first, second], [first, second], [second], [second],
    ]
    assert context["parts"] == [{"made": 5}]
    assert doubles.done(tmp_path)["status"] == "OK"


@pytest.mark.parametrize("adapter", [SelectEnds, SelectNone])
def test_a_list_of_pieces_without_a_made_text_is_enough(
    tmp_path, little_world, registered, adapter
):
    harness = Harness(tmp_path, little_world, tiers=["over2"], arm="rag", adapter=adapter)
    run = harness.play()
    first, *_, last = roots(harness)[:harness.cuts["over2"]["pieces"]]
    parts = [] if adapter is SelectNone else [{"piece": first}, {"piece": last}]
    assert doubles.lines(run / DERIVED) == [
        {"kind": "context", "item_id": item, "tier": "over2", "ask_index": 1, "parts": parts}
        for item in harness.asked_in("over2")
    ]
    _, meta = scored(run, little_world)
    assert meta["ledger_checks"]["made_texts"] is True and meta["question_match"] is True
    if adapter is SelectNone:
        (run / DERIVED).unlink()
        relist(run)
        _, meta = scored(run, little_world)
        assert meta["ledger_checks"]["made_texts"] is True and meta["question_match"] is False
        assert meta["question_difference"]["kind"] == "context"


@pytest.mark.parametrize("mode", ["gen", "choice-gen", "choice-pmi"])
def test_registered_bm25_rebuilds_question_requests_and_raw_calls(
    tmp_path, little_world, registered_bm25, mode,
):
    harness = Harness(tmp_path, little_world, tiers=["over2"], arm=rag_arm.NAME, mode=mode)
    run = harness.play()
    _, meta = scored(run, little_world, mode=mode)
    assert integrity.is_bm25_arm("rag")
    assert meta["question_match"] is True
    run_record = integrity.open_run(run)
    activity = integrity.question_activity(
        run_record, integrity.read_records(run_record, ended=True), ["over2"],
    )
    asked = len(harness.asked_in("over2"))
    assert activity == {
        "over2": {"asked": asked, "searched": asked, "answer_calls": asked, "unavailable": 0}
    }
    if mode == "choice-pmi":
        assert len(doubles.calls(doubles.metrics(tmp_path))) > asked


def test_registered_bm25_rejects_derived_order_changes(
    tmp_path, little_world, registered_bm25,
):
    harness = Harness(tmp_path, little_world, tiers=["over2"], arm=rag_arm.NAME)
    run = harness.play()
    _, meta = scored(run, little_world)
    assert meta["question_match"] is True
    entries = doubles.lines(run / DERIVED)
    context = next(row for row in entries if row["kind"] == "context")
    assert len(context["parts"]) > 1
    context["parts"].reverse()
    save_lines(run / DERIVED, entries)
    relist(run)

    _, meta = scored(run, little_world)
    assert meta["question_match"] is False
    assert meta["question_difference"]["kind"] == "context"


def test_registered_bm25_reasks_are_checked_without_inflating_first_counts(
    tmp_path, f1, registered_bm25,
):
    harness = Harness(tmp_path, f1, tiers=["in"], arm=rag_arm.NAME)

    def ask_twice(client, item):
        answer(client, harness, item)
        answer(client, harness, item)

    run = harness.play(ask=ask_twice)
    _, meta = scored(run, f1)
    assert meta["question_match"] is True
    derived = doubles.lines(run / DERIVED)
    assert [(row["item_id"], row["ask_index"]) for row in derived] == [
        (harness.asked_in("in")[0], 1), (harness.asked_in("in")[0], 2),
    ]
    assert len(doubles.lines(run / "outputs/reasks.jsonl")) == 1
    assert meta["question_activity"] == {
        "in": {"asked": 1, "searched": 1, "answer_calls": 1, "unavailable": 0}
    }
    assert len(doubles.calls(doubles.metrics(tmp_path))) == 2


def test_registered_bm25_requires_ask_indexes_on_task_calls(
    tmp_path, f1, registered_bm25,
):
    harness = Harness(tmp_path, f1, tiers=["in"], arm=rag_arm.NAME)
    run = harness.play()
    rows = doubles.metrics(tmp_path)
    for row in rows:
        if row["row_type"] == "call" and row["segment"] == "task":
            row.pop("ask_index", None)
    save_lines(run / "metrics.jsonl", rows)
    relist(run)

    run_record = integrity.open_run(run)
    found = integrity.read_records(run_record, ended=True)
    predictions, _ = integrity.read_predictions(run / "outputs/predictions.jsonl")
    difference = integrity.compare_questions(
        run_record, found, integrity.World(Path(f1), "doc"),
        [prediction for _, prediction in predictions], integrity.arm_template(run_record),
    )
    assert difference == {
        "kind": "answer", "item_id": harness.asked_in("in")[0], "tier": "in",
    }


def test_registered_bm25_checks_unique_asked_count_against_task_segment_inputs(
    tmp_path, f1, registered_bm25,
):
    harness = Harness(tmp_path, f1, tiers=["in"], arm=rag_arm.NAME)
    run = harness.play()
    rows = doubles.metrics(tmp_path)
    task = next(
        row for row in rows
        if row["row_type"] == "segment" and row["segment"] == "task" and row["tier"] == "in"
    )
    task["n_inputs"] = 0
    save_lines(run / "metrics.jsonl", rows)
    relist(run)

    run_record = integrity.open_run(run)
    found = integrity.read_records(run_record, ended=True)
    predictions, _ = integrity.read_predictions(run / "outputs/predictions.jsonl")
    checks, _ = integrity.check_ledger(
        run_record, found, integrity.World(Path(f1), "doc"),
        [prediction for _, prediction in predictions], ["in"], {},
    )
    assert checks["asked_items"] is False


def runtime_prompt_counter(tokenizer_dir):
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(tokenizer_dir, local_files_only=True)
    template_hash = canon.sha256_hex(tokenizer.chat_template.encode())

    class PromptCounter:
        sha256 = canon.sha256_file(tokenizer_dir / "tokenizer.json")
        chat_template_sha256 = template_hash

        def count_prompt(self, text, *, chat_template):
            if chat_template:
                text = tokenizer.apply_chat_template(
                    [{"role": "user", "content": text}], tokenize=False,
                    add_generation_prompt=True,
                )
                return len(tokenizer(text, add_special_tokens=False)["input_ids"])
            return len(tokenizer(text, add_special_tokens=True)["input_ids"])

    return PromptCounter()


def test_registered_bm25_validates_empty_calls_unavailable_proofs_and_report(
    tmp_path, f1, registered_bm25, monkeypatch,
):
    from tests.p0 import tiny_model
    from transformers import AutoTokenizer

    tokenizer_dir = tiny_model.build_tiny_tokenizer(
        tiny_model.default_corpus()[:100], tmp_path / "prompt-tokenizer", 400,
    )
    prompt_counter = runtime_prompt_counter(tokenizer_dir)

    class CountingBackend(Scripted):
        def __init__(self, *args):
            super().__init__(*args)
            self._runtime_tokenizer = AutoTokenizer.from_pretrained(
                tokenizer_dir, local_files_only=True,
            )
            self.model_record["tokenizer_sha256"] = prompt_counter.sha256
            self.model_record["chat_template_sha256"] = prompt_counter.chat_template_sha256
            self.model_record["files"].update({
                name: canon.sha256_file(tokenizer_dir / name)
                for name in (
                    "tokenizer.json", "tokenizer_config.json", "special_tokens_map.json",
                    "added_tokens.json", "chat_template.jinja", "config.json",
                )
                if (tokenizer_dir / name).is_file()
            })

        def count_tokens(self, prompt):
            text = self._runtime_tokenizer.apply_chat_template(
                [{"role": "user", "content": prompt}], tokenize=False,
                add_generation_prompt=True,
            )
            count = len(self._runtime_tokenizer(text, add_special_tokens=False)["input_ids"])
            if self._token_counts is not None:
                self._token_counts[canon.sha256_hex(prompt.encode())] = count
            return count

    class EmptySelectionIndex:
        index_bytes = 0
        index_items = 0

        def __init__(self, pieces=()):
            pass

        def add_piece(self, piece):
            pass

        def select(self, question_text):
            return ()

    monkeypatch.setattr(rag_arm, "BM25Index", EmptySelectionIndex)
    monkeypatch.setattr(arm_adapter, "BM25Index", EmptySelectionIndex)
    harness = Harness(
        tmp_path, f1, tiers=["in"], arm=rag_arm.NAME, served_w=1, backend=CountingBackend,
    )

    def ask_twice(client, item):
        answer(client, harness, item)
        answer(client, harness, item)

    run = harness.play(ask=ask_twice)
    calls = run / "outputs/calls.jsonl"
    assert calls.is_file() and calls.read_bytes() == b""
    assert [row["ask_index"] for row in doubles.lines(run / "events.jsonl")
            if row["event"] == "unavailable"] == [1, 2]
    result, meta = scored(run, f1, extra=("--tokenizer", str(tokenizer_dir)))
    assert result["invalid_reasons"] == []
    assert meta["question_match"] is True
    expected = {"asked": 1, "searched": 1, "answer_calls": 0, "unavailable": 1}
    assert meta["question_activity"] == {"in": expected}
    assert doubles.lines(run / DERIVED)[0]["parts"] == []

    described = report.describe_run(run)
    assert described["question_activity"] == expected
    assert described["tiers"]["in"]["question_activity"] == expected
    built = report.build([run])
    published = json.loads(built[report.REPORT_JSON])
    assert published["runs"][0]["question_activity"] == expected
    assert published["runs"][0]["tiers"]["in"]["question_activity"] == expected

    scored_run = integrity.open_run(run)
    found = integrity.read_records(scored_run, ended=True)
    world = integrity.World(Path(f1), "doc")
    prediction_rows, _ = integrity.read_predictions(run / "outputs/predictions.jsonl")
    predictions = [prediction for _, prediction in prediction_rows]
    chat_template = integrity.arm_template(scored_run)
    base_proof = next(
        event for event in doubles.lines(run / "events.jsonl") if event["event"] == "unavailable"
    )
    assert integrity.compare_questions(
        scored_run, found, world, predictions, chat_template, tokenizer=prompt_counter,
    ) is None

    missing_calls = copy_run(run, tmp_path / "missing-calls")
    (missing_calls / "outputs/calls.jsonl").unlink()
    missing_run = integrity.open_run(missing_calls)
    with pytest.raises(FileNotFoundError):
        integrity.compare_questions(
            missing_run, integrity.read_records(missing_run, ended=True), world, predictions,
            chat_template, tokenizer=prompt_counter,
        )

    wrong_index = copy_run(run, tmp_path / "wrong-index")
    events_path = wrong_index / "events.jsonl"
    events = doubles.lines(events_path)
    proof = next(event for event in events if event["event"] == "unavailable")
    proof["ask_index"] = 2
    save_lines(events_path, events)
    relist(wrong_index)
    wrong_run = integrity.open_run(wrong_index)
    wrong_difference = integrity.compare_questions(
        wrong_run, integrity.read_records(wrong_run, ended=True), world, predictions,
        chat_template, tokenizer=prompt_counter,
    )
    assert wrong_difference == {
        "kind": "unavailable", "item_id": harness.asked_in("in")[0], "tier": "in",
    }

    missing_proof = copy_run(run, tmp_path / "missing-proof")
    events_path = missing_proof / "events.jsonl"
    events = [event for event in doubles.lines(events_path) if event["event"] != "unavailable"]
    save_lines(events_path, events)
    relist(missing_proof)
    missing_run = integrity.open_run(missing_proof)
    missing_difference = integrity.compare_questions(
        missing_run, integrity.read_records(missing_run, ended=True), world, predictions,
        chat_template, tokenizer=prompt_counter,
    )
    assert missing_difference == {
        "kind": "unavailable", "item_id": harness.asked_in("in")[0], "tier": "in",
    }

    wrong_length = copy_run(run, tmp_path / "wrong-length")
    events_path = wrong_length / "events.jsonl"
    events = doubles.lines(events_path)
    proof = next(event for event in events if event["event"] == "unavailable")
    proof["tokens_in"] += 1
    save_lines(events_path, events)
    relist(wrong_length)
    wrong_length_run = integrity.open_run(wrong_length)
    wrong_length_difference = integrity.compare_questions(
        wrong_length_run, integrity.read_records(wrong_length_run, ended=True), world, predictions,
        chat_template, tokenizer=prompt_counter,
    )
    assert wrong_length_difference == {
        "kind": "unavailable", "item_id": harness.asked_in("in")[0], "tier": "in",
    }

    answered_harness = Harness(
        tmp_path / "answered", f1, tiers=["in"], arm=rag_arm.NAME, backend=CountingBackend,
    )
    answered_run = answered_harness.play()
    call_bearing = copy_run(run, tmp_path / "call-bearing")
    call_root = call_bearing.parent.parent
    metrics = doubles.metrics(call_root)
    answer_rows = doubles.metrics(tmp_path / "answered")
    metrics.extend(row for row in answer_rows if row["row_type"] == "call")
    save_lines(call_bearing / "metrics.jsonl", metrics)
    save_lines(
        call_bearing / "outputs/calls.jsonl",
        doubles.lines(answered_run / "outputs/calls.jsonl"),
    )
    relist(call_bearing)
    call_run = integrity.open_run(call_bearing)
    call_difference = integrity.compare_questions(
        call_run, integrity.read_records(call_run, ended=True), world, predictions,
        chat_template, tokenizer=prompt_counter,
    )
    assert call_difference == {
        "kind": "unavailable", "item_id": harness.asked_in("in")[0], "tier": "in",
    }

    answered_record = integrity.open_run(answered_run)
    answered_predictions, _ = integrity.read_predictions(
        answered_run / "outputs/predictions.jsonl",
    )
    answered_events_path = answered_run / "events.jsonl"
    answered_events = doubles.lines(answered_events_path)
    answered_events.append(base_proof)
    save_lines(answered_events_path, answered_events)
    relist(answered_run)
    answered_record = integrity.open_run(answered_run)
    answered_difference = integrity.compare_questions(
        answered_record, integrity.read_records(answered_record, ended=True), world,
        [prediction for _, prediction in answered_predictions],
        integrity.arm_template(answered_record),
    )
    assert answered_difference == {
        "kind": "unavailable", "item_id": harness.asked_in("in")[0], "tier": "in",
    }


def save_lines(path, entries):
    path.write_bytes(b"".join(canon.json_bytes(entry) + b"\n" for entry in entries))


@pytest.mark.parametrize("case", list("abcdefghijklmno"))
def test_a_changed_list_or_text_is_caught(tmp_path, little_world, registered, case):
    """DONE까지 맞춘 변경의 판정표.

    INVALID, RC 3, made_texts
    (a) 만든 글의 한 글자. (b) 글자와 글의 hash. (c) 만든 글 두 줄의 차례.
    (d) 가운데 만든 글 삭제. (e) 다른 생성의 call_index. (f) 다음 조각의 root.
    (g) 세계에 없는 root. (h) 빈칸을 지운 글의 trim을 identity로.
    (i) parts가 없는 만든 글 번호를 가리킴. (n) 같은 글을 낸 투입 중 probe의 call_index.
    (o) 한 호출에서 만든 같은 글 둘의 call_index를 같게 함.

    question_match false, RC 0
    (j) parts의 두 조각을 뒤집음. (k) 조각 하나 삭제. (l) 다른 조각으로 교체.
    (m) 질문의 목록 한 줄 삭제.
    """
    if case in "jklm":
        harness = Harness(tmp_path, little_world, tiers=["over2"], arm="rag", adapter=SelectEnds)
    elif case == "o":
        harness = notes(tmp_path, little_world, adapter=PairOfNotes, backend=IdenticalBackend)
    else:
        harness = notes(tmp_path, little_world)

    def feed(client, tier):
        if case != "n":
            harness.feed(client, tier)
            return
        add(client, harness.stream[:2])
        item = harness.asked_in(tier)[0]
        client.ok("fork_probe", {"questions": [harness.questions[item].to_record()], "mode": "gen"})
        add(client, harness.stream[2:harness.cuts[tier]["pieces"]])
        client.ok("end_feed")

    original = harness.play(feed=feed)
    _, meta = scored(original, little_world)
    assert meta["ledger_checks"]["made_texts"] is True and meta["question_match"] is True
    if case == "n":
        contexts = [line for line in doubles.lines(original / DERIVED) if line["kind"] == "context"]
        assert [(line["item_id"], line["ask_index"]) for line in contexts] == [
            (item, 1) for item in harness.asked_in("over2")
        ]
    run = copy_run(original, tmp_path / "changed")
    path = run / DERIVED
    entries = doubles.lines(path)
    if case in "ab":
        entries[0]["text"] = "X" + entries[0]["text"][1:]
        if case == "b":
            entries[0]["text_sha256"] = canon.sha256_hex(entries[0]["text"].encode())
    elif case == "c":
        entries[0], entries[1] = entries[1], entries[0]
    elif case == "d":
        del entries[1]
    elif case == "e":
        entries[0]["call_index"] = entries[1]["call_index"]
    elif case in "fg":
        entries[0]["root_ids"].append(roots(harness)[1] if case == "f" else NEW_ROOT)
    elif case == "h":
        entries[1]["trim"] = "identity"
    elif case == "i":
        entries[-1]["parts"] = [{"made": 100}]
    elif case == "j":
        entries[0]["parts"].reverse()
    elif case == "k":
        entries[0]["parts"].pop()
    elif case == "l":
        entries[0]["parts"][1] = {"piece": roots(harness)[1]}
    elif case == "m":
        del entries[0]
    elif case == "n":
        call, = [row for row in doubles.calls(doubles.metrics(tmp_path)) if row["probe"]]
        entries[1]["call_index"] = call["call_index"]
    elif case == "o":
        assert entries[0]["text"] == entries[1]["text"]
        entries[1]["call_index"] = entries[0]["call_index"]
    save_lines(path, entries)
    relist(run)
    invalid = case not in "jklm"
    result, meta = scored(run, little_world, code=3 if invalid else 0)
    assert meta["ledger_checks"]["done_files"] is True
    assert meta["ledger_checks"]["made_texts"] is not invalid
    if invalid:
        assert any("made_texts" in reason for reason in result["invalid_reasons"])
    else:
        assert result["invalid_reasons"] == []
        assert meta["question_match"] is False
        assert meta["question_difference"]["kind"] == ("context" if case == "m" else "request")


@pytest.mark.parametrize("as_piece", [False, True])
def test_replacement_roots_can_be_missing_from_the_world(tmp_path, little_world, registered, as_piece):
    harness = (
        Harness(tmp_path, little_world, tiers=["over2"], arm="rag", adapter=SelectEnds)
        if as_piece else notes(tmp_path, little_world)
    )

    def feed(client, tier):
        add(client, harness.stream[:harness.cuts[tier]["pieces"]])
        replaced = client.ok("source_replace", {"root_id": roots(harness)[0], "text": "New text."})
        assert replaced["root_id"] not in roots(harness)
        client.ok("end_feed")

    run = harness.play(feed=feed)
    _, meta = scored(run, little_world)
    assert meta["ledger_checks"]["made_texts"] is True and meta["stream_match"] is False
    assert meta["question_match"] is not as_piece
    if as_piece:
        assert meta["question_difference"]["kind"] == "context"


class FaultyNote(NoteArm):
    fault = {}

    def feed_piece(self, piece):
        change = super().feed_piece(piece)
        if piece.seq == 3:
            return replace(change, made=(replace(change.made[0], **self.fault),))
        return change


@pytest.mark.parametrize("fault", [
    {"generation_index": 2}, {"generation_index": 0}, {"text": "unrelated"},
    {"trim": "unrecognized"}, {"root_ids": (NEW_ROOT,)},
])
def test_the_group_does_not_say_which_call_it_was(tmp_path, registered, monkeypatch, fault):
    monkeypatch.setattr(FaultyNote, "fault", fault)
    path = tmp_path / "runs/r1" / DERIVED
    with doubles.running(adapter=FaultyNote) as client:
        payload = doubles.start_payload(tmp_path, arm="ctx-compact", seeds={"world_seed": None})
        client.ok("session_start", payload)
        client.feed(1, 2)
        assert [row["call_index"] for row in doubles.lines(path)] == [1, 2]
        assert client.refused("experience_add", {"pieces": [doubles.piece(3)]}) == INTERNAL
        assert client.refused("end_feed") == INTERNAL
        client.ok("shutdown")
    assert [row["index"] for row in doubles.lines(path)] == [1, 2]
    assert doubles.done(tmp_path)["status"] == "INVALID"


class UnknownPart(ListingArm):
    part = None

    def selected(self, question):
        return (self.part,)


@pytest.mark.parametrize("part", [
    GeneratedText("Unknown note."), SourcePiece.from_payload({"kind": "doc", "text": "Never received."}),
])
def test_a_question_cannot_claim_an_unknown_part(tmp_path, registered, monkeypatch, part):
    monkeypatch.setattr(UnknownPart, "part", part)
    with doubles.running(adapter=UnknownPart) as client:
        payload = doubles.start_payload(tmp_path, arm="rag", seeds={"world_seed": None})
        client.ok("session_start", payload)
        client.feed(1)
        client.ok("end_feed")
        assert client.refused("ask", {**doubles.question("i1"), "mode": "gen"}) == INTERNAL
        client.ok("shutdown")
    failed, = doubles.events(tmp_path, "ask-failed")
    assert (failed["item_id"], failed["error_code"]) == ("i1", INTERNAL)
    assert not (tmp_path / "runs/r1" / DERIVED).exists()


class Roots(tuple):
    pass


class NoteText(str):
    pass


class InvalidMade(NoteArm):
    malformed = None

    def feed_piece(self, piece):
        change = super().feed_piece(piece)
        return replace(change, made=self.malformed(change.made)) if piece.seq == 2 else change


def check_invalid_made(tmp_path, monkeypatch, malformed):
    monkeypatch.setattr(InvalidMade, "malformed", staticmethod(malformed))
    path = tmp_path / "runs/r1" / DERIVED
    with doubles.running(adapter=InvalidMade) as client:
        payload = doubles.start_payload(tmp_path, arm="ctx-compact", seeds={"world_seed": None})
        client.ok("session_start", payload)
        client.feed(1)
        before = path.read_bytes()
        assert client.refused("experience_add", {"pieces": [doubles.piece(2)]}) == INTERNAL
        client.ok("shutdown")
    assert path.read_bytes() == before


@pytest.mark.parametrize("container", [Roots, iter, list])
def test_made_text_roots_must_be_a_plain_tuple(tmp_path, registered, monkeypatch, container):
    def malformed(made):
        (note,) = made
        return (replace(note, root_ids=container(note.root_ids)),)

    check_invalid_made(tmp_path, monkeypatch, malformed)


@pytest.mark.parametrize("made", [False, [], {}])
def test_even_empty_made_must_be_a_tuple(tmp_path, registered, monkeypatch, made):
    check_invalid_made(tmp_path, monkeypatch, lambda valid: made)


class InvalidContext(NoteArm):
    malformed = None

    def ask(self, question, mode):
        answer = super().ask(question, mode)
        return replace(answer, context=self.malformed(self))


@pytest.mark.parametrize("malformed", [
    pytest.param(lambda group: {}, id="mapping"),
    pytest.param(lambda group: "", id="string"),
    pytest.param(lambda group: [], id="list"),
    pytest.param(lambda group: False, id="boolean"),
    pytest.param(lambda group: (replace(group._pieces[0], text=b"X"),), id="source-bytes"),
    pytest.param(lambda group: (replace(group.note, root_ids=Roots(group.note.root_ids)),),
                 id="made-root-subclass"),
    pytest.param(lambda group: (replace(group.note, root_ids=iter(group.note.root_ids)),),
                 id="made-root-iterator"),
    pytest.param(lambda group: (replace(group.note, text=NoteText(group.note.text)),),
                 id="made-text-subclass"),
])
def test_invalid_answer_context_cannot_be_written(tmp_path, registered, monkeypatch, malformed):
    monkeypatch.setattr(InvalidContext, "malformed", staticmethod(malformed))
    path = tmp_path / "runs/r1" / DERIVED
    with doubles.running(adapter=InvalidContext) as client:
        payload = doubles.start_payload(tmp_path, arm="ctx-compact", seeds={"world_seed": None})
        client.ok("session_start", payload)
        client.feed(1)
        client.ok("end_feed")
        before = path.read_bytes()
        assert client.refused("ask", {**doubles.question("i1"), "mode": "gen"}) == INTERNAL
        client.ok("shutdown")
    assert path.read_bytes() == before
    (event,) = doubles.events(tmp_path, "ask-failed")
    assert event["error_code"] == INTERNAL


@contextmanager
def note_process(harness, shutdown, *, compact=False):
    config = harness.arguments["config"]
    path = harness.root / f"{shutdown}.json"
    config_record = {
        "on_shutdown": shutdown, "rendering": harness.rendering, "world": dict(config.world),
        "readout_mode": harness.mode,
        "tiers": [{"tier": tier.name, "pieces": tier.pieces} for tier in config.tiers],
    }
    path.write_bytes(canon.json_bytes(config_record))
    command = [sys.executable, "-m", "tests.p0.test_derived_context", str(path)]
    if compact:
        command.append("--compact")
    with doubles.child(command, harness.root) as client:
        yield client
    assert client.exit_code == 0, client.stderr


def test_the_numbers_of_the_made_texts_go_on(tmp_path, little_world, registered):
    harness = Harness(tmp_path, little_world, tiers=["near", "over2"], arm="ctx-compact",
                      adapter=NoteArm, backend=NoteBackend)
    early = harness.cuts["near"]["pieces"]
    first, second = harness.asked_in("near")
    path = harness.run / DERIVED
    with note_process(harness, "suspend") as client:
        client.ok("session_start", harness.payload)
        add(client, harness.stream[:early])
        client.ok("save", {"snapshot": "before-sleep"})
        client.ok("sleep")
        client.ok("restore", {"snapshot": "before-sleep"})
        client.ok("end_feed")
        answer(client, harness, first)
        assert doubles.lines(path)[-1]["parts"] == [{"made": early}]
        client.ok("sleep", {"reopen": True})
        client.ok("end_feed")
        client.ok("shutdown")
    suspended = doubles.events(tmp_path)[-1]
    assert suspended["event"] == "suspend"
    assert suspended["derived_sha256"] == canon.sha256_file(path)
    assert [line["index"] for line in doubles.lines(path) if line["kind"] == "made"] == list(
        range(1, early + 3)
    )

    with note_process(harness, "close") as resumed:
        assert client.pid != resumed.pid
        resumed.ok("session_start", harness.payload)
        resumed.ok("restore")
        resumed.ok("end_feed")
        answer(resumed, harness, second)
        assert doubles.lines(path)[-1]["parts"] == [{"made": early + 2}]
        harness.feed(resumed, "over2")
        for item in harness.asked_in("over2"):
            answer(resumed, harness, item)
        resumed.ok("shutdown")
    all_made = [line["index"] for line in doubles.lines(path) if line["kind"] == "made"]
    assert all_made == list(range(1, harness.cuts["over2"]["pieces"] + 3))
    _, meta = scored(harness.run, little_world)
    assert meta["ledger_checks"]["made_texts"] is True and meta["question_match"] is True


@pytest.mark.parametrize("where", ["close", "resume"])
@pytest.mark.parametrize("damage", ["changed", "added", "removed"])
def test_the_optional_context_file_is_protected(tmp_path, registered, where, damage):
    close = doubles.world_config(1, readout_mode="gen")
    config = replace(close, on_shutdown="suspend") if where == "resume" else close
    group = NoteArm if damage != "added" else TransformerAdapter
    arm = "ctx-compact" if damage != "added" else "ctx-full"
    payload = doubles.start_payload(tmp_path, arm=arm)
    path = tmp_path / "runs/r1" / DERIVED

    def tamper():
        if damage == "changed":
            path.write_bytes(path.read_bytes() + b"{}\n")
        elif damage == "added":
            path.write_bytes(b"{}\n")
        else:
            path.unlink()

    with doubles.running(config=config, adapter=group) as client:
        client.ok("session_start", payload)
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        if where == "close":
            tamper()
        client.ok("shutdown")
    if where == "close":
        assert any(DERIVED in why for why in doubles.invalid(tmp_path))
        assert doubles.invalid(tmp_path).count(f"{DERIVED} is not the one this run wrote") == 1
        return
    last = doubles.events(tmp_path)[-1]
    assert last["event"] == "suspend"
    if damage == "added":
        assert "derived_sha256" not in last and not path.exists()
    else:
        assert last["derived_sha256"] == canon.sha256_file(path)
    tamper()
    before = doubles.tree(tmp_path)
    with doubles.running(config=close, adapter=group) as client:
        assert client.refused("session_start", payload) == LEDGER_MISMATCH
    assert doubles.tree(tmp_path) == before


@pytest.mark.parametrize("name", [RECORDS, DERIVED])
@pytest.mark.parametrize("callback", ["state_digest", "weights_sha256"])
@pytest.mark.parametrize("damage", ["none", "changed", "removed", "truncated", "torn", "added"])
def test_optional_files_are_checked_after_the_last_callback(
    tmp_path, registered, monkeypatch, name, callback, damage
):
    if damage == "added":
        group, arm = doubles.AdapterDouble, "ctx-full"
    elif name == RECORDS:
        group, arm = RecordingGroup, "ctx-full"
    else:
        group, arm = NoteArm, "ctx-compact"
    path = tmp_path / "runs/r1" / name
    owner = group if callback == "state_digest" else doubles.BackendDouble
    original = getattr(owner, callback)
    closing, called = False, []

    def at_close(self):
        value = original(self)
        if closing:
            called.append(callback)
            if damage == "changed":
                data = path.read_bytes()
                edited = data.replace(b'"kind":', b'"changed":', 1)
                assert edited != data
                path.write_bytes(edited)
            elif damage == "removed":
                path.unlink()
            elif damage == "truncated":
                path.write_bytes(b"")
            elif damage == "torn":
                with path.open("ab") as stream:
                    stream.write(b"{\n")
            elif damage == "added":
                path.write_bytes(b'{"kind":"unexpected"}\n')
        return value

    monkeypatch.setattr(owner, callback, at_close)
    config = doubles.world_config(1, readout_mode="gen")
    with doubles.running(config=config, adapter=group) as client:
        client.ok("session_start", doubles.start_payload(tmp_path, arm=arm))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        assert path.is_file() is (damage != "added")
        closing = True
        client.ok("shutdown")
    assert called == [callback]
    if damage == "none":
        assert doubles.done(tmp_path)["status"] == "OK"
    else:
        assert doubles.invalid(tmp_path).count(f"{name} is not the one this run wrote") == 1


def test_a_summary_is_replayed_with_the_randomly_initialized_torch_model(
    tmp_path, little_world, registered
):
    from tests.p0 import tiny_model

    harness = notes(tmp_path, little_world)
    tokenizer = tiny_model.build_tiny_tokenizer(
        tiny_model.default_corpus()[:400], tmp_path / "tokenizer", 700
    )
    model = tiny_model.build_tiny_model(tokenizer, tmp_path / "tiny", seed=0)
    harness.arguments["config"] = replace(harness.arguments["config"], model_dir=str(model))
    harness.arguments["open_backend"] = None
    harness.payload["base"] = f"local:fcl-tests/tiny@{'0' * 40}"
    run = harness.play(ask=lambda client, item: answer(client, harness, item))
    _, meta = scored(run, little_world)
    assert meta["rehearsal"] is True
    assert meta["ledger_checks"]["made_texts"] is True and meta["question_match"] is True


def test_provenance_fields_do_not_get_into_a_digest_or_an_answer():
    note = GeneratedText("note", (NEW_ROOT,))
    provenance = replace(note, generation_index=1, trim="strip")
    assert digest_state({"note": note}) == digest_state({"note": provenance})
    record = Answer("yes", "yes", "answer", context=(provenance,)).to_record()
    assert set(record) == {
        "raw_text", "answer_line", "response_kind", "retry_texts", "trace", "logprobs_by_option",
        "ask_back_struct",
    }


class CompactTraceBackend(Scripted):
    def encode(self, text, *, template):
        # Long observation chunks and short notes with the same token counter.
        return tuple(range(64 * len(text.split())))

    def _answer(self, prompt, retry_index):
        if prompt.startswith("Write one"):
            return "  short note  "
        return super()._answer(prompt, retry_index)


def _rebind_compact_marker(run, old_digest, entry):
    event_name = "compact-end-feed" if entry["method"] == "end_feed" else "compact-operation"
    events_path = run / "events.jsonl"
    events = doubles.lines(events_path)
    marker = next(
        event for event in events
        if event.get("event") == event_name and event.get("derived_sha256") == old_digest
    )
    marker["derived_sha256"] = canon.sha256_hex(canon.json_bytes(entry))
    events_path.write_bytes(b"".join(canon.json_bytes(event) + b"\n" for event in events))


def test_compact_resume_reuses_the_same_publication_without_a_feed_call(
    tmp_path, little_world, compact_registered,
):
    harness = Harness(tmp_path, little_world, arm=ctx_compact.NAME, tiers=["near", "over2"],
                      served_w=8192, backend=CompactTraceBackend)
    first, second = harness.asked_in("near")
    with note_process(harness, "suspend", compact=True) as client:
        client.ok("session_start", harness.payload)
        harness.feed(client, "near")
        answer(client, harness, first)
        saved = client.ok("save", {"snapshot": "compact"})["state_digest"]
        client.ok("shutdown")

    transcript = harness.run / DERIVED
    previous = [row for row in doubles.lines(transcript) if row["kind"] == "context"][-1]
    calls = harness.run / "outputs/calls.jsonl"
    counts = len(doubles.lines(calls))
    assert doubles.events(tmp_path)[-1]["derived_sha256"] == canon.sha256_file(transcript)
    with note_process(harness, "close", compact=True) as resumed:
        resumed.ok("session_start", harness.payload)
        assert resumed.ok("restore")["state_digest"] == saved
        assert resumed.ok("end_feed")["state_digest"] == saved
        assert len(doubles.lines(calls)) == counts
        answer(resumed, harness, second)
        assert doubles.lines(transcript)[-1]["parts"] == previous["parts"]
        harness.feed(resumed, "over2")
        for item in harness.asked_in("over2"):
            answer(resumed, harness, item)
        resumed.ok("shutdown")
    _, meta = scored(harness.run, little_world)
    assert meta["ledger_checks"]["made_texts"] is meta["question_match"] is True


def test_compact_replays_cumulative_input_and_the_final_publication(
    tmp_path, little_world, compact_registered,
):
    run = Harness(tmp_path, little_world, arm=ctx_compact.NAME, tiers=["near", "over2"],
                  served_w=8192, backend=CompactTraceBackend).play()
    derived = doubles.lines(run / DERIVED)
    made = [row for row in derived if row["kind"] == "made"]
    operations = [row for row in derived if row["kind"] == "compact"]
    attempts = [attempt for row in operations for attempt in row["attempts"]]
    assert len(made) == len(attempts) > 2
    assert attempts[0]["previous"] is None
    assert any(attempt["previous_revision"] for attempt in attempts)
    assert derived[-1]["parts"] == [{"made": made[-1]["index"]}]
    assert all(row["trim"] == "strip" and row["text"] == "short note" for row in made)
    _, meta = scored(run, little_world)
    assert meta["ledger_checks"]["made_texts"] is meta["stream_match"] is meta["question_match"] is True


@pytest.mark.parametrize(("case", "reason"), [
    ("prior", "previous summary revision"),
    ("prompt", "previous notes and source ranges"),
    ("stale", "current summary revision"),
    ("blank", "summary acceptance rule"),
    ("missing", "unrecorded generation"),
    ("range", "source range"),
])
def test_integrity_rejects_forged_compact_transcript(
    tmp_path, little_world, compact_registered, case, reason,
):
    run = Harness(tmp_path, little_world, arm=ctx_compact.NAME, tiers=["near", "over2"],
                  served_w=8192, backend=CompactTraceBackend).play()
    path = run / DERIVED
    transcript = doubles.lines(path)
    chunk = next(row for row in transcript if row["kind"] == "compact"
                 and any(attempt["previous"] for attempt in row["attempts"]))
    original_digest = canon.sha256_hex(canon.json_bytes(chunk))
    attempt = next(attempt for attempt in chunk["attempts"] if attempt["previous"])
    if case == "prior":
        attempt["previous_revision"] += 1
    elif case == "prompt":
        attempt["prompt_sha256"] = "1" * 64
    elif case == "stale":
        last = transcript[-1]
        last["parts"] = [{"made": last["parts"][0]["made"] - 1}]
    elif case == "blank":
        made = next(row for row in transcript if row.get("publication") == attempt["publication"])
        raw_path = run / "outputs/calls.jsonl"
        raw = doubles.lines(raw_path)
        next(row for row in raw if row["call_index"] == made["call_index"])["text"] = "  "
        raw_path.write_bytes(b"".join(canon.json_bytes(row) + b"\n" for row in raw))
        made.update(text="", text_sha256=canon.sha256_hex(b""))
        attempt["trimmed_tokens"] = 0
    elif case == "range":
        attempt["spans"][0]["start"] += 1
    else:
        chunk["attempts"] = []
    path.write_bytes(b"".join(canon.json_bytes(row) + b"\n" for row in transcript))
    if case != "stale":
        _rebind_compact_marker(run, original_digest, chunk)
    relist(run)
    result, meta = scored(run, little_world, code=3)
    assert meta["ledger_checks"]["made_texts"] is False
    assert any(reason in detail for detail in result["invalid_reasons"]), result


def test_integrity_rejects_a_stale_compact_operation_marker(
    tmp_path, little_world, compact_registered,
):
    run = Harness(tmp_path, little_world, arm=ctx_compact.NAME, tiers=["near", "over2"],
                  served_w=8192, backend=CompactTraceBackend).play()
    path = run / DERIVED
    transcript = doubles.lines(path)
    chunk = next(row for row in transcript if row["kind"] == "compact"
                 and any(attempt["previous"] for attempt in row["attempts"]))
    attempt = next(attempt for attempt in chunk["attempts"] if attempt["previous"])
    attempt["previous_revision"] += 1
    path.write_bytes(b"".join(canon.json_bytes(row) + b"\n" for row in transcript))
    relist(run)
    result, meta = scored(run, little_world, code=3)
    assert meta["ledger_checks"]["made_texts"] is False
    assert any(
        "compact operation marker differs from its record" in detail
        for detail in result["invalid_reasons"]
    ), result


def main():
    from fcl.runtime.config import read_config
    from fcl.runtime.server import serve
    from tests.p0.test_eval_score import Opener

    if "--compact" in sys.argv:
        with pytest.MonkeyPatch.context() as patch:
            patch.setitem(registry.ARMS["transformer"], ctx_compact.NAME, None)
            return serve(
                sys.stdin.buffer, sys.stdout.buffer, config=read_config(sys.argv[1]),
                groups=doubles.table(TransformerAdapter),
                open_backend=Opener({}, "pinned-revision", CompactTraceBackend), code_state=GIT,
            )

    with open_arm(pytest.MonkeyPatch(), "ctx-compact"):
        return serve(
            sys.stdin.buffer, sys.stdout.buffer, config=read_config(sys.argv[1]),
            groups={"transformer": f"{__spec__.name}:NoteArm"},
            open_backend=Opener({}, "pinned-revision", NoteBackend), code_state=GIT,
        )


if __name__ == "__main__":
    sys.exit(main())

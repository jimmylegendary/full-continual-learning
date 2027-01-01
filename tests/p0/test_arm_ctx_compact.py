"""Cumulative chunking, publication, replay, and the transformer adapter contract."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from fcl.bench.arms import ctx_compact as compact
from fcl.bench.arms.adapter import TransformerAdapter
from fcl.contracts import registry
from fcl.contracts.adapter import Generation, SourcePiece
from fcl.contracts.canon import parse_json, root_id, sha256_hex
from fcl.contracts.errors import INTERNAL, ContractError
from fcl.contracts.files import Question
from fcl.runtime.recorder import CALLS_NAME, COMPACT_RECORD, DERIVED_NAME, TOTALS_NAME
from tests.contract.conformance import AdapterConformance, Subject
from tests.contract.test_adapter_conformance import TINY
from tests.p0 import runtime_doubles as doubles
from tests.p0.test_eval_score import GIT, Opener, Scripted

@pytest.fixture
def compact_registered(monkeypatch):
    monkeypatch.setitem(registry.ARMS["transformer"], compact.NAME, None)


@pytest.fixture(scope="module")
def compact_tiny_dir(tmp_path_factory):
    from tests.p0 import tiny_model

    root = tmp_path_factory.mktemp("compact-model")
    tiny_model.build_tiny_tokenizer(tiny_model.default_corpus()[:400], root / "tokenizer", 700)
    # A fixed random initialization with short, nonempty greedy outputs on the fixture inputs.
    return tiny_model.build_tiny_model(root / "tokenizer", root / "model", 41)


class TestCompactConformance(AdapterConformance):
    @pytest.fixture
    def subject(self, compact_registered, compact_tiny_dir):
        return Subject(TransformerAdapter, compact.NAME, str(compact_tiny_dir), TINY, served_w=8192)


def piece(number, text):
    return SourcePiece.from_payload({**doubles.piece(number), "text": text})


class CharacterBackend:
    def __init__(self, replies=(), served_w=8192):
        self.model_record = {"chat_template_sha256": None}
        self.spec = SimpleNamespace(served_w=served_w)
        self.replies = iter(replies)
        self.calls = []

    def encode(self, text, *, template):
        return tuple(range(len(text)))

    def count_tokens(self, text):
        return len(text)

    def generate(self, prompt, *, max_new_tokens, retry_index=0):
        self.calls.append((prompt, max_new_tokens, retry_index))
        if prompt.startswith("Write one"):
            output = next(self.replies, f" note {sha256_hex(prompt.encode())[:12]} ")
        else:
            output = "The answer."
        return Generation(output, self.encode(output, template=False), len(prompt))


def opened(backend):
    adapter = TransformerAdapter()
    adapter.open_session(SimpleNamespace(arm=compact.NAME, checkpoint=None, diagnostic_input=None), backend, None)
    return adapter


@pytest.mark.parametrize(("size", "committed", "tail"), [(2047, 0, 1), (2048, 1, 0), (2049, 1, 1)])
def test_chunk_boundaries_and_split_preserve_every_character(size, committed, tail):
    source = piece(1, "é" * size)
    texts = {source.root_id: source.text}
    chunks, pending = compact.pack_piece((), source, texts, len)
    assert (len(chunks), len(pending)) == (committed, tail)
    parts = [*chunks, *((pending,) if pending else ())]
    assert "".join(compact.joined(group, texts) for group in parts) == source.text
    assert all(span.root_id == source.root_id for group in parts for span in group)
    if committed:
        assert len(compact.joined(chunks[0], texts)) == 2048


def test_join_is_retokenized_and_a_whole_piece_keeps_its_boundary():
    first, second = piece(1, "a" * 1500), piece(2, "b" * 1000)
    texts = {source.root_id: source.text for source in (first, second)}
    chunks, tail = compact.pack_piece((), first, texts, len)
    assert chunks == []
    chunks, pending = compact.pack_piece(tail, second, texts, len)
    assert chunks == [(compact.Span.whole(first),)]
    assert pending == (compact.Span.whole(second),)

    left, right = piece(3, "a" * 1023), piece(4, "b" * 1023)
    texts = {source.root_id: source.text for source in (left, right)}
    chunks, pending = compact.pack_piece((compact.Span.whole(left),), right, texts, len)
    assert chunks == [(compact.Span.whole(left), compact.Span.whole(right))] and pending == ()
    assert len(compact.joined(chunks[0], texts)) == 2048


def test_summary_settings_seal_both_prompts(compact_registered):
    settings = opened(CharacterBackend()).arm_manifest()
    assert (settings["chunk_tokens"], settings["summary_max_tokens"], settings["summary_max_new_tokens"]) == (
        2048, 410, 512,
    )
    assert settings["summary_prompt_version"] == 1 and settings["summary_retry_limit"] == 1
    assert settings["summary_prompt_sha256"] == sha256_hex(compact.SUMMARY_PROMPT.encode())
    assert settings["summary_retry_prompt_sha256"] == sha256_hex(compact.RETRY_PROMPT.encode())
    assert compact.CONTEXT_FROM_RECORDS is True


def test_only_one_retry_and_exactly_410_tokens_is_accepted(compact_registered):
    backend = CharacterBackend(["b" * 411, "   " + "a" * 410 + "  "])
    adapter = opened(backend)
    source = piece(1, "observed")
    adapter.feed_piece(source)
    change = adapter.end_feed()
    assert [attempt[2] for attempt in backend.calls] == [0, 1]
    assert all(attempt[1] == 512 for attempt in backend.calls)
    assert [attempt["outcome"] for attempt in adapter.drain_records()] == ["over_limit", "accepted"]
    made, = change.made
    assert (made.text, made.root_ids, made.generation_index, made.trim) == (
        "a" * 410, (source.root_id,), 2, "strip",
    )
    assert change.size.summary_tokens == 410
    assert change.size.state_bytes == len(source.text.encode()) + 410
    assert adapter.ask(Question("q1", "What happened?"), "gen").context == (made,)


def test_two_oversized_outputs_leave_no_summary_and_no_third_call(compact_registered):
    backend = CharacterBackend(["a" * 411, "b" * 411, "stay unused"])
    adapter = opened(backend)
    adapter.feed_piece(piece(1, "text"))
    before = adapter.state_digest()
    with pytest.raises(ContractError, match="exceeded the token cap twice") as failed:
        adapter.end_feed()
    assert failed.value.code == INTERNAL
    assert [entry[2] for entry in backend.calls] == [0, 1]
    assert adapter.state_digest() == before
    assert adapter.ask(Question("q1", "What happened?"), "gen").context == ()
    attempts = adapter.drain_records()
    assert [entry["outcome"] for entry in attempts] == ["over_limit", "over_limit"]
    assert all("publication" not in entry for entry in attempts)


def test_later_chunk_failure_does_not_commit_any_summary_from_that_feed(compact_registered):
    backend = CharacterBackend(["candidate", "a" * 411, "b" * 411])
    adapter = opened(backend)
    before = adapter.state_digest()
    with pytest.raises(ContractError, match="exceeded the token cap twice"):
        adapter.feed_piece(piece(1, "x" * 4097))
    assert adapter.state_digest() == before
    assert adapter._compactor.state.visible is None
    assert [attempt["outcome"] for attempt in adapter.drain_records()] == [
        "accepted", "over_limit", "over_limit",
    ]


@pytest.mark.parametrize("output", ["", "\t  \n"])
def test_blank_summary_is_rejected_without_retry(compact_registered, output):
    backend = CharacterBackend([output])
    adapter = opened(backend)
    adapter.feed_piece(piece(1, "text"))
    with pytest.raises(ContractError, match="compact summary is empty"):
        adapter.end_feed()
    assert len(backend.calls) == 1
    attempt, = adapter.drain_records()
    assert (attempt["outcome"], attempt["trimmed_tokens"]) == ("blank", 0)
    assert adapter._compactor.state.visible is None


def test_tail_is_reused_as_source_and_never_as_previous_notes(compact_registered):
    backend = CharacterBackend(["committed note", "temporary note", "next note"])
    adapter = opened(backend)
    first, tail, new = piece(1, "x" * 2048), piece(2, "earlier tail"), piece(3, "new piece")
    first_change = adapter.feed_piece(first)
    assert first_change.made[0].root_ids == (first.root_id,)
    adapter.feed_piece(tail)
    assert adapter.end_feed().made[0].text == "temporary note"
    adapter.feed_piece(new)
    made, = adapter.end_feed().made
    assert made.root_ids == (first.root_id, tail.root_id, new.root_id)
    assert backend.calls[-1][0] == compact.render_summary(
        "committed note", f"{tail.text}{compact.PIECE_SEPARATOR}{new.text}", 0,
    )
    assert adapter._compactor.state.temporary.revision == 2


def test_empty_next_close_keeps_digest_and_makes_no_generation(compact_registered):
    backend = CharacterBackend()
    adapter = opened(backend)
    adapter.feed_piece(piece(1, "tail"))
    adapter.end_feed()
    before = adapter.state_digest()
    count = len(backend.calls)
    assert adapter.end_feed().made == ()
    assert len(backend.calls) == count
    assert adapter.state_digest() == before


def test_completed_restore_keeps_digest_and_makes_no_generation(compact_registered, tmp_path):
    adapter = opened(CharacterBackend())
    adapter.feed_piece(piece(1, "tail"))
    made, = adapter.end_feed().made
    original = adapter.state_digest()
    adapter.save(tmp_path)

    backend = CharacterBackend()
    resumed = opened(backend)
    resumed.restore(tmp_path)
    assert resumed.end_feed().made == ()
    assert backend.calls == []
    assert resumed.state_digest() == original
    context, = resumed.ask(Question("q1", "What happened?"), "gen").context
    assert context.publication == made.publication


@pytest.mark.parametrize("operation", ["retract", "replace"])
def test_rebuild_matches_fresh_state(compact_registered, operation):
    initial = [piece(1, "x" * 2048), piece(2, "y" * 2048), piece(3, "tail")]
    rebuilt = opened(CharacterBackend())
    for source in initial:
        rebuilt.feed_piece(source)
    rebuilt.end_feed()
    if operation == "retract":
        remaining = [initial[0], initial[2]]
        rebuilt.retract_source(initial[1].root_id, remaining)
    else:
        replacement = piece(2, "replacement" * 112)
        remaining = [initial[0], replacement, initial[2]]
        rebuilt.replace_source(initial[1].root_id, replacement, remaining)
    rebuilt.end_feed()
    fresh = opened(CharacterBackend())
    for source in remaining:
        fresh.feed_piece(source)
    fresh.end_feed()
    assert rebuilt.state_digest() == fresh.state_digest()
    question = Question("q1", "What happened?")
    answer, control = rebuilt.ask(question, "gen"), fresh.ask(question, "gen")
    assert answer.raw_text == control.raw_text
    assert answer.context[0].text == control.context[0].text
    assert answer.context[0].root_ids == tuple(source.root_id for source in remaining)
    assert len(rebuilt.drain_records()) > len(fresh.drain_records())


class RetriedCompactBackend(Scripted):
    def _answer(self, prompt, retry_index):
        if prompt.startswith("Write one"):
            return " ".join(["note"] * 411) if retry_index == 0 else " compact note "
        return super()._answer(prompt, retry_index)


def test_summary_calls_are_metered_as_feed_and_not_answer_requests(compact_registered, tmp_path):
    with doubles.running(
        adapter=TransformerAdapter, open_backend=Opener({}, "random-init", RetriedCompactBackend),
        code_state=GIT,
    ) as client:
        client.ok("session_start", doubles.start_payload(
            tmp_path, arm=compact.NAME, seeds={"world_seed": None},
        ))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    run = tmp_path / "runs/r1"
    calls = [row for row in doubles.metrics(tmp_path) if row["row_type"] == "call"]
    assert [(row["segment"], row["retry_index"]) for row in calls] == [("feed", 0), ("feed", 1), ("task", 0)]
    assert [raw["call_index"] for raw in doubles.lines(run / CALLS_NAME)] == [1, 2, 3]
    totals = doubles.done(tmp_path)
    assert totals["status"] == "OK"
    rollup = parse_json((run / TOTALS_NAME).read_bytes())
    assert rollup["answer_requests"] == 1
    rows = doubles.lines(run / DERIVED_NAME)
    assert [row["call_index"] for row in rows if row["kind"] == "made"] == [2]
    assert [row["attempts"][-1]["trimmed_tokens"] for row in rows
            if row["kind"] == COMPACT_RECORD and row["attempts"]] == [2]


def test_restore_selects_the_saved_publication_even_when_text_and_roots_repeat(compact_registered, tmp_path):
    with doubles.running(
        adapter=TransformerAdapter, open_backend=Opener({}, "random-init", RetriedCompactBackend),
        code_state=GIT,
    ) as client:
        client.ok("session_start", doubles.start_payload(
            tmp_path, arm=compact.NAME, seeds={"world_seed": None},
        ))
        client.feed(1)
        client.ok("end_feed")
        client.ask("first")
        client.ok("save", {"snapshot": "first"})
        original = root_id("p1", "Piece 1.")
        replaced = client.ok("source_replace", {
            "root_id": original, "text": "Different piece.", "reopen": True,
        })["root_id"]
        client.ok("end_feed")
        client.ok("source_replace", {"root_id": replaced, "text": "Piece 1.", "reopen": True})
        client.ok("end_feed")
        client.ask("second")
        client.ok("restore", {"snapshot": "first", "reopen": True})
        client.ok("end_feed")
        client.ask("restored")
        client.ok("shutdown")
    rows = doubles.lines(tmp_path / "runs/r1" / DERIVED_NAME)
    assert [row["parts"] for row in rows if row["kind"] == "context"] == [
        [{"made": 1}], [{"made": 3}], [{"made": 1}],
    ]


def write_compact_tokenizer(directory):
    from tokenizers import Tokenizer, models, pre_tokenizers

    tokenizer = Tokenizer(models.WordLevel({"[UNK]": 0}, unk_token="[UNK]"))
    tokenizer.pre_tokenizer = pre_tokenizers.WhitespaceSplit()
    path = directory / "tokenizer.json"
    tokenizer.save(str(path))
    return path


def compact_opener(scenario):
    class PolicyBackend(RetriedCompactBackend):
        def _answer(self, prompt, retry_index):
            if prompt.startswith("Write one"):
                if scenario == "blank":
                    return " \t "
                if scenario == "twice" or (scenario == "mixed" and retry_index == 0):
                    return " ".join(["note"] * 411)
            return super()._answer(prompt, retry_index)

    def open_backend(spec, meter, *, model_dir=None, raw_sink=None, before_op=None):
        from fcl.contracts.canon import sha256_file

        backend = Opener({}, "random-init", PolicyBackend)(
            spec, meter, model_dir=model_dir, raw_sink=raw_sink, before_op=before_op,
        )
        digest = sha256_file(Path(model_dir) / "tokenizer.json")
        backend.model_record["files"]["tokenizer.json"] = digest
        backend.model_record["tokenizer_sha256"] = digest
        return backend

    return open_backend

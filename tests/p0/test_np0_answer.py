from __future__ import annotations

from collections import deque
from dataclasses import replace

import pytest

from fcl.bench.arms import np0, np0_records as records
from fcl.bench.arms.adapter import TransformerAdapter
from fcl.bench.arms.manifest import ARM_MODULES
from fcl.contracts import registry, vocab
from fcl.contracts.adapter import BackendSpec, Capabilities, GeneratedText, Generation, Score, SourcePiece, StateSize
from fcl.contracts.askback import render_askback
from fcl.contracts.canon import json_bytes, parse_json, sha256_hex
from fcl.contracts.errors import BUDGET_EXCEEDED, UNSUPPORTED_OP, ContractError, FormatError
from fcl.contracts.files import Question, question_request_sha256
from fcl.contracts.prompt import PROMPT_TEMPLATE_SHA256, render_prompt, render_retry

_OPTIONS = ("Granite", "Eleanor", "Lydia", "Blue", vocab.HOLD_ANSWER)


class _Backend:
    def __init__(self, *answers: str):
        self.spec = BackendSpec("fixture", None, "cpu", "float32", 4096)
        self.answers = deque(answers)
        self.calls: list[tuple] = []
        self.token_requests: list[tuple] = []
        self.fail_at: int | None = None

    def encode(self, text, *, template):
        self.token_requests.append(("encode", text, template))
        return tuple(range(len(text.split())))

    def count_tokens(self, prompt):
        self.token_requests.append(("count", prompt))
        return len(prompt) + 4

    def _record(self, *call):
        if len(self.calls) == self.fail_at:
            raise ContractError(BUDGET_EXCEEDED, "fixture stopped during a model operation")
        self.calls.append(call)

    def loglik(self, context, continuations):
        continuation, = continuations
        self._record("loglik", context, continuation)
        count = len(continuation.split())
        return (Score((-2.0 if "[observed]" in context else -1.0) * count, count),)

    def generate(self, prompt, *, max_new_tokens, retry_index=0, token_logprobs=False):
        text = "  A recorded pattern.  " if prompt.endswith("Summary:") else (
            self.answers.popleft() if self.answers else "Amber"
        )
        self._record("generate", prompt, max_new_tokens, retry_index, token_logprobs, text)
        return Generation(text, (1,), len(prompt) + 4)


@pytest.fixture(autouse=True)
def _register_arm(monkeypatch):
    monkeypatch.setitem(registry.ARMS["transformer"], "np0", None)
    monkeypatch.setitem(ARM_MODULES, "np0", np0)


def _piece(text: str) -> SourcePiece:
    return SourcePiece.from_payload({"kind": "doc", "text": text})


def _new(backend: _Backend, state: records.Np0State | None = None) -> np0.Np0:
    arm = np0.Np0(backend, chat_template=True)
    if state is not None:
        arm.state = state
    return arm


def _create(state, piece, text="A generated note."):
    return records.apply_create(state, piece, GeneratedText(text, (piece.root_id,)))


def _one(backend, text="amber crossing", generated="A generated note."):
    piece = _piece(text)
    return _new(backend, _create(records.empty_state(), piece, generated)), piece


def _key(piece, version=1):
    return {"schema_id": records.make_schema_id(piece.root_id), "version": version}


def _sha(text):
    return sha256_hex(text.encode("utf-8"))


def _decision(op, before, after, calls, **fields):
    return {
        "kind": "np0_decision", "schema_version": "fcl.np0-decision/v1", "op": op,
        "state_before": before, "state_after": after, "call_count": calls, **fields,
    }


def _ask_decision(question, mode, digest, calls, observed=(), generated=(), versions=(), **result):
    return _decision(
        "ask", digest, digest, calls, item_id=question.item_id, mode=mode,
        question_request_sha256=question_request_sha256(question, mode),
        selected_versions=list(versions), observed_root_ids=[piece.root_id for piece in observed],
        generated_refs=[{"text_sha256": _sha(part.text), "root_ids": list(part.root_ids)} for part in generated],
        **result,
    )


def test_capabilities_and_arm_manifest():
    assert np0.CONTEXT_FROM_RECORDS is True
    assert _new(_Backend()).capabilities() == Capabilities(diff=True, reopen_feed=True)
    for chat_template in (True, False):
        settings = np0.arm_settings(chat_template)
        assert settings["arm"] == "np0"
        assert settings["context"] == np0.CONTEXT_SCHEME
        assert settings["chat_template_applied"] is chat_template
        assert settings["prompt_template_sha256"] == PROMPT_TEMPLATE_SHA256
        assert settings["answer_reserve_tokens"] == settings["max_new_tokens"] == 40
        assert settings["retry_limit"] == 1
        assert tuple(settings["readout_modes"]) == ("gen", "choice-gen")
        assert settings["state_schema_version"] == "fcl.np0-state/v1"
        assert settings["decision_schema_version"] == "fcl.np0-decision/v1"


@pytest.mark.parametrize("mode", ["choice-pmi", "unknown"])
def test_rejects_other_modes_before_backend_access(mode):
    backend = _Backend()
    arm = _new(backend)
    with pytest.raises(ContractError) as caught:
        arm.ask(Question("q1", "amber", _OPTIONS), mode)
    assert caught.value.code == UNSUPPORTED_OP
    assert backend.calls == backend.token_requests == []
    assert arm.drain_records() == []


@pytest.mark.parametrize("mode", ["gen", "choice-gen"])
def test_context_orders_observations_and_generated_heads(mode):
    first, best, newest, branch, weak, unrelated, held = map(_piece, (
        "amber river base", "amber river ridge older", "amber river newer",
        "amber river ridge coast", "amber recent", "granite plateau", "amber river ridge held",
    ))
    state = _create(records.empty_state(), first, "Parent note.")
    parent = _key(first)["schema_id"]
    state = records.apply_read(state, best, parent)
    state = records.apply_read(state, newest, parent)
    branch_note = GeneratedText("Branch note.", (best.root_id, newest.root_id, branch.root_id))
    state = records.apply_branch(state, branch, parent, branch_note)
    state = records.apply_read(state, weak, parent)
    state = _create(state, unrelated)
    state = records.apply_hold(state, held)

    backend = _Backend("Amber")
    arm = _new(backend, state)
    question = Question("q1", "ＡＭＢＥＲ amber river ridge", _OPTIONS)
    digest = arm.state_digest()
    answer = arm.ask(question, mode)

    observed = (best, newest, branch)
    generated = (branch_note, GeneratedText("Parent note.", (first.root_id,)))
    assert answer.context == (*observed, *generated)
    joined = (
        "[observed]\namber river ridge older\n[observed]\namber river newer\n"
        "[observed]\namber river ridge coast\n[generated]\nBranch note.\n[generated]\nParent note."
    )
    prompt = render_prompt(joined, question.question, _OPTIONS if mode == "choice-gen" else None)
    assert backend.calls == [("generate", prompt, 40, 0, False, "Amber")]
    assert answer.response_kind == "answer" and answer.answer_line == "Amber"
    result = {"route": "answer", "reason": "coverage_met", "coverage": 1.0}
    assert answer.trace == {"np0": result}
    assert arm.state_digest() == digest and arm.state is state
    decision, = arm.drain_records()
    assert decision == _ask_decision(
        question, mode, digest, 1, observed, generated, (_key(branch), _key(first)), **result,
    )
    assert type(decision["call_count"]) is int and type(decision["coverage"]) is float


def test_equal_overlaps_repeat_in_creation_order():
    # The canonical map order runs opposite to creation order.
    pieces = sorted(
        (_piece(f"amber river {suffix}") for suffix in ("west", "east", "south")),
        key=lambda piece: records.make_schema_id(piece.root_id), reverse=True,
    )
    state = records.empty_state()
    for index, piece in enumerate(pieces):
        state = _create(state, piece, f"Note {index}.")
    backend = _Backend()
    arm = _new(backend, state)
    question = Question("q1", "amber river")
    expected = (
        *pieces[:2], GeneratedText("Note 0.", (pieces[0].root_id,)),
        GeneratedText("Note 1.", (pieces[1].root_id,)),
    )
    contexts = [arm.ask(question, "gen").context for _ in range(4)]
    assert contexts == [expected] * 4, "equal overlaps must keep creation order"
    assert len({call[1] for call in backend.calls}) == 1
    assert len(backend.calls) == 4


def test_selection_keeps_one_observation_per_root():
    first, second = _piece("amber first"), _piece("amber second")
    state = _create(_create(records.empty_state(), first), second)
    # Exercise selection defensively with overlapping memberships.
    memberships = dict(state.memberships)
    memberships[_key(second)["schema_id"]] = (first.root_id, second.root_id)
    heads, observed = np0._select_context(replace(state, memberships=memberships), {"amber"})
    assert len(heads) == 2
    assert observed == (first, second), "a shared root must appear once in stream order"


def test_only_the_active_version_is_used():
    first, correction = _piece("amber crossing"), _piece("amber crossing ridge")
    state = _create(records.empty_state(), first, "Old note.")
    current = GeneratedText("Current note.", (first.root_id, correction.root_id))
    state = records.apply_update(state, correction, _key(first)["schema_id"], current)
    arm = _new(_Backend(), state)
    answer = arm.ask(Question("q1", "amber ridge"), "gen")
    assert answer.context == (first, correction, current)
    assert arm.drain_records()[0]["selected_versions"] == [_key(first, 2)]


def test_generated_vocabulary_does_not_satisfy_coverage():
    backend = _Backend("Unknown")
    arm, _ = _one(backend, generated="lantern harbor")
    answer = arm.ask(Question("q1", "ＡＭＢＥＲ amber lantern harbor"), "gen")
    assert answer.response_kind == "hold", "generated terms cannot satisfy observed coverage"
    assert answer.trace == {
        "np0": {"route": "hold_clean", "reason": "no_verified_name", "coverage": 1 / 3},
    }
    assert arm.drain_records()[0]["coverage"] == 1 / 3


@pytest.mark.parametrize(
    ("text", "question", "reply", "name"),
    [
        ("amber (Eleanor).", "amber forest harbor", "Answer:  Eleanor \nLydia", "Eleanor"),
        ("amber Eleanorville _Eleanor Eleanor2", "amber forest harbor", "Eleanor", None),
        ("amber eleanor", "amber forest harbor", "Eleanor", None),
        ("amber Eleanor", "amber ＥＬＥＡＮＯＲ forest harbor dune", "Eleanor", None),
        ("amber crossing", "amber forest harbor", "Lydia", None),
        ("amber crossing", "amber forest harbor", "Granite", None),
        ("amber crossing", "amber forest harbor", "Nora", None),
        ("amber Eleanor", "amber forest harbor", "Eleanor!", None),
        ("amber Eleanor", "amber forest harbor", "Eleanor Lydia", None),
        ("amber Eleanor", "amber forest harbor", "???", None),
    ],
    ids=["exact", "word-boundaries", "case", "question", "generated", "option", "absent", "punctuation",
         "multiple", "no-format-retry"],
)
def test_structured_hold_verifies_a_name_against_selected_live_text(text, question, reply, name):
    backend = _Backend(reply)
    piece, excluded = _piece(text), _piece("Nora outside the selected schema")
    state = _create(records.empty_state(), piece, "Generated note on Lydia.")
    state = _create(state, excluded)
    arm = _new(backend, state)
    asked = Question("q1", question, _OPTIONS)
    digest = arm.state_digest()

    answer = arm.ask(asked, "choice-gen")

    kind = "askback" if name else "clean"
    assert answer.ask_back_struct == {"kind": kind, "nearest_name": name, "value": None}, (
        "askback names require a matching word in the selected observations"
    )
    public = render_askback(kind, name, None)
    assert (answer.response_kind, answer.raw_text, answer.answer_line, answer.retry_texts) == (
        "hold", public, public, (),
    )
    generated = GeneratedText("Generated note on Lydia.", (piece.root_id,))
    assert answer.context == (piece, generated)
    first = render_prompt(f"[observed]\n{text}\n[generated]\n{generated.text}", question, _OPTIONS)
    assert backend.calls == [("generate", first, 40, 0, False, reply)]
    coverage = 2 / 5 if question.startswith("amber ＥＬＥＡＮＯＲ") else 1 / 3
    result = {"route": f"hold_{kind}", "reason": "verified_name" if name else "no_verified_name",
              "coverage": coverage}
    assert answer.trace == {"np0": result}
    assert arm.drain_records() == [
        _ask_decision(asked, "choice-gen", digest, 1, (piece,), (generated,), (_key(piece),), **result)
    ]


@pytest.mark.parametrize("text", ["!!!", "forests harbor"])
def test_empty_context_still_generates_once(text):
    backend = _Backend("???")
    arm, _ = _one(backend, "granite Eleanor Lydia blue")
    question = Question("q1", text, _OPTIONS)
    digest = arm.state_digest()
    answer = arm.ask(question, "choice-gen")
    prompt = render_prompt("", text, _OPTIONS)
    assert backend.calls == [("generate", prompt, 40, 0, False, "???")], (
        "a structured hold requires exactly one first generation"
    )
    assert answer.context == () and prompt.startswith("Question:")
    assert answer.ask_back_struct == {"kind": "clean", "nearest_name": None, "value": None}
    assert arm.drain_records() == [
        _ask_decision(question, "choice-gen", digest, 1, route="hold_clean", reason="no_verified_name", coverage=0.0)
    ]


@pytest.mark.parametrize("retry_fits", [True, False])
def test_retry_keeps_the_first_context_and_stops_after_one(retry_fits):
    backend = _Backend("???", "!!!")
    arm, piece = _one(backend)
    question = Question("q1", "amber ridge")
    prompt = render_prompt("[observed]\namber crossing\n[generated]\nA generated note.", question.question)
    retry = render_retry(prompt, "???")
    retry_tokens = len(retry) + 4
    backend.spec = replace(backend.spec, served_w=retry_tokens + 40 - (not retry_fits))
    digest = arm.state_digest()

    answer = arm.ask(question, "gen")

    expected = [("generate", prompt, 40, 0, False, "???")]
    if retry_fits:
        expected.append(("generate", retry, 40, 1, False, "!!!"))
    assert backend.calls == expected, "one retry must use the same first prompt and context"
    assert backend.token_requests == [("count", prompt), ("count", retry)]
    assert answer.context == (piece, GeneratedText("A generated note.", (piece.root_id,)))
    assert answer.raw_text == "???" and answer.answer_line == ("!!!" if retry_fits else "???")
    assert answer.retry_texts == (("!!!",) if retry_fits else ())
    assert arm.state_digest() == digest
    decision, = arm.drain_records()
    assert (decision["route"], decision["coverage"], decision["call_count"]) == ("answer", 0.5, len(expected))
    if retry_fits:
        assert "retry_skipped" not in answer.trace
    else:
        assert answer.trace["retry_skipped"] == {
            "reason": "context limit", "text_sha256": _sha(retry), "tokens_in": retry_tokens,
            "reserve_tokens": 40, "served_w": retry_tokens + 39,
        }


def test_voluntary_hold_stays_on_the_answer_route():
    backend = _Backend(vocab.HOLD_ANSWER)
    arm, _ = _one(backend)
    answer = arm.ask(Question("q1", "amber"), "gen")
    assert answer.response_kind == "hold" and answer.ask_back_struct is None
    assert answer.trace == {"np0": {"route": "answer", "reason": "coverage_met", "coverage": 1.0}}
    assert len(backend.calls) == arm.drain_records()[0]["call_count"] == 1


@pytest.mark.parametrize("question_text", ["amber", "amber forests harbor"])
@pytest.mark.parametrize("excess", [0, 1], ids=["fits", "over-by-one"])
def test_answer_window_at_exact_boundary(question_text, excess):
    backend = _Backend("Amber")
    arm, piece = _one(backend)
    question = Question("q1", question_text)
    generated = GeneratedText("A generated note.", (piece.root_id,))
    prompt = render_prompt("[observed]\namber crossing\n[generated]\nA generated note.", question_text)
    window = len(prompt) + 4 + 40 - excess
    backend.spec = replace(backend.spec, served_w=window)
    digest = arm.state_digest()
    answer = arm.ask(question, "gen")

    assert backend.token_requests == [("count", prompt)]
    assert answer.context == (piece, generated)
    coverage = 1 / len(question_text.split())
    if excess:
        assert backend.calls == [], "a prompt one token over the answer window must make no model call"
        assert (answer.response_kind, answer.raw_text, answer.answer_line) == ("unavailable", "", None)
        assert answer.trace["unavailable"] == {
            "reason": "context limit", "text_sha256": _sha(prompt), "tokens_in": len(prompt) + 4,
            "reserve_tokens": 40, "served_w": window,
        }
        result = {"route": "unavailable", "reason": "answer_window", "coverage": coverage}
    else:
        assert backend.calls == [("generate", prompt, 40, 0, False, "Amber")]
        assert answer.response_kind == ("answer" if coverage == 1.0 else "hold")
        route, reason = ("answer", "coverage_met") if coverage == 1.0 else ("hold_clean", "no_verified_name")
        result = {"route": route, "reason": reason, "coverage": coverage}
    assert answer.trace["np0"] == result
    assert arm.drain_records() == [
        _ask_decision(question, "gen", digest, 1 - excess, (piece,), (generated,), (_key(piece),), **result)
    ]


def test_ask_and_drain_leave_state_read_only_and_publish_fifo_once():
    backend = _Backend("???", "Amber", "Amber")
    arm = _new(backend)
    initial_digest = arm.state_digest()
    piece = _piece("amber crossing")
    change = arm.feed_piece(piece)
    state = arm.state
    digest = arm.state_digest()
    initial_diff = arm.diff()
    question = Question("q1", "amber")
    first = arm.ask(question, "gen")
    second = arm.ask(question, "gen")
    assert (first.retry_texts, second.retry_texts) == (("Amber",), ())
    assert arm.state is state and arm.state_digest() == arm.digest_state() == digest
    assert arm.diff() == initial_diff
    before_drain = (tuple(backend.calls), tuple(backend.token_requests))

    rows = arm.drain_records()

    assert [row["op"] for row in rows] == ["feed_piece", "ask", "ask"]
    feed, *asks = rows
    assert feed == _decision(
        "feed_piece", initial_digest, digest, 2, root_id=piece.root_id, steps=feed["steps"],
    )
    step, = feed["steps"]
    assert (step["action"], step["result_version"]) == ("create", _key(piece))
    for row, call_count in zip(asks, (2, 1), strict=True):
        assert row == _ask_decision(
            question, "gen", digest, call_count, (piece,), change.made, (_key(piece),),
            coverage=1.0, route="answer", reason="coverage_met",
        )
    assert arm.drain_records() == [], "each decision is published exactly once"
    assert (tuple(backend.calls), tuple(backend.token_requests)) == before_drain
    assert arm.state is state and arm.state_digest() == digest


def test_runtime_reask_writes_empty_context_and_keeps_raw_candidate(tmp_path, monkeypatch):
    from tests.p0 import runtime_doubles as doubles

    original_open = TransformerAdapter.open_session

    def bind(self, spec, backend, meter):
        original_open(self, spec, backend, meter)
        subject = np0.Np0(backend, chat_template=self._chat_template)
        self._settings = np0.arm_settings(self._chat_template)
        for name in ("feed_piece", "end_feed", "ask", "state_digest", "drain_records"):
            setattr(self, name, getattr(subject, name))

    monkeypatch.setattr(TransformerAdapter, "open_session", bind)
    monkeypatch.setattr(doubles, "REPLY", "Eleanor")
    with doubles.running(adapter=TransformerAdapter) as client:
        start = doubles.start_payload(tmp_path, arm="np0", seeds={"world_seed": None})
        client.ok("session_start", start)
        client.ok("experience_add", {"pieces": [doubles.piece(1, "amber Eleanor")]})
        client.ok("end_feed")
        first = client.ask("q1", "forests harbor")
        middle = client.ask("q2", "amber forests harbor")
        again = client.ask("q1", "forests harbor")
        client.ok("shutdown")

    assert first["raw_text"] == again["raw_text"] == render_askback("clean")
    assert middle["raw_text"] == render_askback("askback", "Eleanor")
    assert first["retry_texts"] == middle["retry_texts"] == again["retry_texts"] == []
    run = tmp_path / "runs" / "r1"
    decisions = doubles.lines(run / "model_records.jsonl")
    assert [row["op"] for row in decisions] == ["feed_piece", "ask", "ask", "ask"]
    assert [row["item_id"] for row in decisions[1:]] == ["q1", "q2", "q1"]
    assert [row["call_count"] for row in decisions[1:]] == [1, 1, 1]
    assert decisions[1] == decisions[3]
    derived = doubles.lines(run / "outputs" / "derived.jsonl")
    assert [row["kind"] for row in derived] == ["made", "context", "context", "context"]
    first_context, middle_context, again_context = derived[1:]
    assert first_context == {"kind": "context", "item_id": "q1", "tier": "in", "ask_index": 1, "parts": []}
    assert again_context == {**first_context, "ask_index": 2}
    assert middle_context["parts"] == [{"piece": decisions[0]["root_id"]}, {"made": 1}]
    reask, = doubles.lines(run / "outputs" / "reasks.jsonl")
    assert (reask["item_id"], reask["ask_index"], reask["answer"]["raw_text"]) == ("q1", 2, first["raw_text"])
    raw = doubles.lines(run / "outputs" / "calls.jsonl")[2:]
    calls = doubles.calls(doubles.metrics(tmp_path))[2:]
    assert [row["call_index"] for row in raw] == [row["call_index"] for row in calls]
    assert [row["text"] for row in raw] == ["Eleanor"] * 3
    assert [(row["ask_index"], row["probe"], row["retry_index"]) for row in calls] == [
        (1, False, 0), (1, False, 0), (2, False, 0),
    ]
    assert doubles.done(tmp_path)["status"] == "OK"


def test_empty_state_and_last_retraction_use_the_same_snapshot(tmp_path):
    backend = _Backend()
    arm = _new(backend)
    empty_digest = arm.state_digest()
    assert arm.end_feed().size == arm.end_feed().size == StateSize()
    assert backend.calls == backend.token_requests == []
    assert arm.state_digest() == empty_digest
    initial = tmp_path / "initial"
    initial.mkdir()
    arm.save(initial)
    assert (initial / "pieces.jsonl").read_bytes() == b""
    empty_json = (initial / "np0.json").read_bytes()
    assert records.deserialize_state_files(b"", empty_json) == records.empty_state()

    root = _piece("café amber")
    arm.feed_piece(root)
    before_retract = (len(backend.calls), len(backend.token_requests))
    change = arm.retract_source(root.root_id, ())
    assert change.size == StateSize() and change.made == ()
    assert change.trace == {"replay_policy": "same-config-greedy", "steps": []}
    assert arm.state_digest() == empty_digest
    assert arm.end_feed().size == StateSize()
    final = tmp_path / "final"
    final.mkdir()
    arm.save(final)
    assert (final / "pieces.jsonl").read_bytes() == b""
    assert (final / "np0.json").read_bytes() == empty_json
    restored = arm.restore(initial)
    assert restored.size == StateSize() and restored.made == ()
    assert (len(backend.calls), len(backend.token_requests)) == before_retract
    feed, retract = arm.drain_records()
    assert retract == _decision(
        "retract_source", feed["state_after"], empty_digest, 0,
        old_root_id=root.root_id, new_root_id=None, remaining_root_ids=[],
        steps=[], replay_policy="same-config-greedy",
    )
    assert arm.drain_records() == []


def test_save_restore_reuses_validated_state_without_republishing(tmp_path):
    backend = _Backend("Amber", "Amber")
    arm = _new(backend)
    piece = _piece("café amber")
    size = arm.feed_piece(piece).size
    digest = arm.state_digest()
    old = arm.ask(Question("q1", "amber"), "gen")
    arm.save(tmp_path)
    assert {path.name for path in tmp_path.iterdir()} == {"np0.json", "pieces.jsonl"}
    assert size.state_bytes == sum(path.stat().st_size for path in tmp_path.iterdir())
    assert size.index_items == 1 and size.records == 2
    assert arm.state_digest() == digest
    assert len(arm.drain_records()) == 2

    new_backend = _Backend("Amber")
    resumed = _new(new_backend)
    change = resumed.restore(tmp_path)
    assert change.size == size and change.made == ()
    assert resumed.state_digest() == digest
    assert resumed.end_feed() == resumed.end_feed() == change
    assert resumed.state_digest() == digest
    assert new_backend.calls == new_backend.token_requests == []
    assert resumed.drain_records() == []
    assert resumed.diff() == {"added": {"pieces": 0, "bytes": 0}, "removed": {"pieces": 0, "bytes": 0}}
    answer = resumed.ask(Question("q1", "amber"), "gen")
    assert answer == old

    extra = _piece("another observation")
    arm.feed_piece(extra)
    arm.drain_records()
    assert arm.restore(tmp_path).size == size
    assert arm.state_digest() == digest and arm.state.pieces == (piece,)
    assert arm.drain_records() == []


@pytest.mark.parametrize("broken", ["root", "head", "provenance"])
def test_failed_restore_preserves_state_baseline_and_pending_records(tmp_path, broken):
    backend = _Backend()
    arm = _new(backend)
    initial = _piece("amber")
    arm.feed_piece(initial)
    arm.save(tmp_path)
    arm.restore(tmp_path)
    arm.drain_records()
    extra = _piece("river")
    arm.feed_piece(extra)
    state, digest, diff = arm.state, arm.state_digest(), arm.diff()
    snapshot = tmp_path / ("pieces.jsonl" if broken == "root" else "np0.json")
    data = parse_json(snapshot.read_bytes())
    if broken == "root":
        data["text"] = "changed source text"
    elif broken == "head":
        data["active_heads"][0]["version"] = True
    else:
        data["schemas"][0]["abstraction"]["root_ids"] = []
    snapshot.write_bytes(json_bytes(data) + b"\n")
    before = (tuple(backend.calls), tuple(backend.token_requests))
    with pytest.raises(FormatError):
        arm.restore(tmp_path)
    assert arm.state is state and arm.state_digest() == digest and arm.diff() == diff
    assert (tuple(backend.calls), tuple(backend.token_requests)) == before
    feed, = arm.drain_records()
    assert feed["root_id"] == extra.root_id


@pytest.mark.parametrize("op", ["retract_source", "replace_source"])
def test_source_change_replays_order_and_counts_from_the_restored_baseline(tmp_path, op):
    backend = _Backend()
    arm = _new(backend)
    first, old, last, replacement = map(_piece, ("amber", "obsidian", "coast", "écho"))
    for piece in (first, old, last):
        arm.feed_piece(piece)
    arm.drain_records()
    arm.save(tmp_path)
    arm.restore(tmp_path)
    before = arm.state_digest()
    calls = len(backend.calls)
    if op == "replace_source":
        remaining, new_root = (first, replacement, last), replacement.root_id
        change = arm.replace_source(old.root_id, replacement, remaining)
    else:
        remaining, new_root = (first, last), None
        change = arm.retract_source(old.root_id, remaining)
    assert arm.state.pieces == remaining
    assert change.trace["replay_policy"] == "same-config-greedy"
    assert [part.generation_index for part in change.made] == list(range(1, len(remaining) + 1))
    assert all(old.root_id not in part.root_ids for part in change.made)

    fresh_backend = _Backend()
    fresh = _new(fresh_backend)
    for piece in remaining:
        fresh.feed_piece(piece)
    assert arm.state_digest() == fresh.state_digest()
    decision, = arm.drain_records()
    assert decision == _decision(
        op, before, fresh.state_digest(), len(backend.calls) - calls,
        old_root_id=old.root_id, new_root_id=new_root,
        remaining_root_ids=[piece.root_id for piece in remaining],
        steps=decision["steps"], replay_policy="same-config-greedy",
    )
    assert [step["root_id"] for step in decision["steps"]] == decision["remaining_root_ids"]
    assert [step["scores"][0]["call_ordinal"] for step in decision["steps"]] == list(
        range(1, 2 * len(remaining), 2)
    )
    assert arm.diff() == {
        "removed": {"pieces": 1, "bytes": len(old.text.encode())},
        "added": {"pieces": int(new_root is not None), "bytes": len(replacement.text.encode()) if new_root else 0},
    }
    question = Question("q1", "écho coast")
    actual, expected = arm.ask(question, "gen"), fresh.ask(question, "gen")
    assert actual.to_record() == expected.to_record()
    assert backend.calls[-1][1] == fresh_backend.calls[-1][1]


@pytest.mark.parametrize("op", ["feed_piece", "retract_source", "replace_source"])
def test_interrupted_model_operation_preserves_state_and_decisions(op):
    backend = _Backend()
    arm = _new(backend)
    first, old, last, replacement = map(_piece, ("amber", "river", "coast", "stone"))
    for piece in (first, old, last):
        arm.feed_piece(piece)
    state, digest, diff = arm.state, arm.state_digest(), arm.diff()
    spent = len(backend.calls)
    success_before_failure = 1 if op == "feed_piece" else 2
    backend.fail_at = spent + success_before_failure
    arguments = {
        "feed_piece": (replacement,),
        "retract_source": (old.root_id, (first, last)),
        "replace_source": (old.root_id, replacement, (first, replacement, last)),
    }
    with pytest.raises(ContractError) as caught:
        getattr(arm, op)(*arguments[op])
    assert caught.value.code == BUDGET_EXCEEDED
    assert len(backend.calls) == spent + success_before_failure
    assert arm.state is state and arm.state_digest() == digest and arm.diff() == diff
    assert [row["root_id"] for row in arm.drain_records()] == [first.root_id, old.root_id, last.root_id]
    assert arm.drain_records() == []

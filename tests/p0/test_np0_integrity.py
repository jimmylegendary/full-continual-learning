"""Integrity checks for np0 output, decision, and question records."""

from __future__ import annotations

import argparse
import json
import os
import shutil
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from fcl.bench.arms import carry, np0, np0_records
from fcl.bench.arms.adapter import TransformerAdapter
from fcl.bench.eval import integrity, report, score
from fcl.contracts import canon, files, ledger, scoring
from fcl.contracts.canon import root_id
from fcl.contracts.adapter import BackendSpec, GeneratedText, Generation, Score, SessionSpec, SourcePiece
from fcl.contracts.errors import ContractError, FormatError, LEDGER_MISMATCH
from fcl.runtime import manifest as records
from fcl.runtime import session as runtime_session
from fcl.runtime.config import RunConfig
from tests.contract import mini_worlds
from tests.p0 import runtime_doubles as doubles


class _PromptCounter:
    """A deterministic tokenizer view for the scripted backend."""

    sha256 = doubles.HASH
    chat_template_sha256 = None

    def count_prompt(self, prompt: str, *, chat_template: bool) -> int:
        assert chat_template is False
        return len(prompt.split())

    def encode(self, text: str, *, template: bool) -> tuple[int, ...]:
        assert template is False
        return tuple(range(len(text.split())))


class _Scripted(doubles.BackendDouble):
    """A deterministic backend that records the closed runtime wire shape."""

    answers: dict[str, str | tuple[str, ...]] = {}
    generation_tokens = doubles.TOKENS_OUT

    def _answer(self, prompt: str, retry_index: int) -> str:
        for question, answer in self.answers.items():
            if f"Question: {question}\n" in prompt:
                return answer if isinstance(answer, str) else answer[retry_index]
        return doubles.REPLY

    def generate(self, prompt, *, max_new_tokens, retry_index=0, token_logprobs=False):
        text = self._answer(prompt, retry_index)
        tokens_in = self.count_tokens(prompt)
        token_ids = tuple(range(self.generation_tokens))
        self._report(
            "generate", prompt,
            {
                "text": text,
                "token_ids": list(token_ids),
                "top_logprobs": [
                    [
                        [token_id + 10 * rank, -rank / 10]
                        for rank in range(5)
                    ]
                    for token_id in token_ids
                ],
                "retry_index": retry_index,
                "tokens_in": tokens_in,
            },
            tokens_in_logical=tokens_in,
            tokens_out=len(token_ids),
            n_forward=len(token_ids),
            retry_index=retry_index,
        )
        return Generation(text, token_ids, tokens_in)


class _Np0Scripted(_Scripted):
    """Keep np0's logical context and continuation counts exact in the fixture."""

    def loglik(self, context, continuations):
        scores = []
        for continuation in continuations:
            n_tokens = len(self.encode(continuation, template=False))
            value = -1.0 * n_tokens
            raw = {
                "ll_sum": value,
                "n_tokens": n_tokens,
                "continuation_sha256": canon.sha256_hex(continuation.encode("utf-8")),
                "tokens_in": self.count_tokens(context),
            }
            self._report(
                "loglik", context, raw, tokens_in_logical=self.count_tokens(context),
                tokens_out=n_tokens,
            )
            scores.append(Score(value, n_tokens))
        return tuple(scores)


class _FortyTokenScripted(_Np0Scripted):
    """Match the runtime's forty-token, one-forward-per-token generation limit."""

    generation_tokens = 40


class _AbortSecondQuestionGenerate(_Np0Scripted):
    """Record one partial forward when the same question is generated a second time."""

    def __init__(self, spec, meter, raw_sink=None, before_op=None, *, record=None):
        super().__init__(spec, meter, raw_sink, before_op, record=record)
        self.question_generations = {}

    def generate(self, prompt, *, max_new_tokens, retry_index=0, token_logprobs=False):
        question = next(
            (question for question in self.answers if f"Question: {question}\n" in prompt), None,
        )
        if question is None:
            return super().generate(
                prompt, max_new_tokens=max_new_tokens, retry_index=retry_index,
                token_logprobs=token_logprobs,
            )
        count = self.question_generations.get(question, 0) + 1
        self.question_generations[question] = count
        if count != 2:
            return super().generate(
                prompt, max_new_tokens=max_new_tokens, retry_index=retry_index,
                token_logprobs=token_logprobs,
            )

        tokens_in = self.count_tokens(prompt)
        self._report(
            "generate", prompt,
            {
                "text": "",
                "token_ids": [],
                "top_logprobs": [],
                "retry_index": retry_index,
                "tokens_in": tokens_in,
            },
            tokens_in_logical=tokens_in,
            tokens_out=0,
            n_forward=1,
            retry_index=retry_index,
        )
        raise RuntimeError("scripted generation aborted after one forward")


class Harness:
    """Small bank-free world runner for integrity tests."""

    def __init__(
        self, root, world, *, arm="np0", rendering="doc", mode="gen", tiers=None,
        run_id="r1", answers=None, budget=None, origin="random-init", backend=_Np0Scripted,
        adapter=TransformerAdapter,
        served_w=2048,
    ):
        self.root, self.world = Path(root), Path(world)
        self.arm, self.rendering, self.mode, self.run_id = arm, rendering, mode, run_id
        self.run = self.root / "runs" / run_id
        self.cuts = files.read_cuts(self.world / files.CUTS_FILE)[rendering]
        self.tiers = tiers or [tier for tier, cell in self.cuts.items() if cell["item_ids"]]
        self.stream = files.read_stream(self.world / files.STREAM_FILES[rendering])
        kind = "gen" if mode == "gen" else "choice"
        questions = files.read_questions(self.world / files.QUESTION_FILES[kind], kind)
        self.questions = {question.item_id: question for question in questions}
        manifest = files.read_world_manifest(self.world)
        world_record = {
            "generator_version": manifest["generator_version"],
            "world_sha256": manifest["world_sha256"],
            "split_id": manifest["split"],
            "seal_manifest_sha256": (manifest["seal"] or {}).get("manifest_sha256"),
            "reference_tokenizer_sha256": doubles.HASH,
        }
        run_record = {
            "rendering": rendering,
            "tiers": [{"tier": tier, "pieces": self.cuts[tier]["pieces"]} for tier in self.tiers],
            "world": world_record,
            **({"readout_mode": mode}),
        }
        given = answers or {}
        answer_map = {
            question.question: given.get(question.item_id, "glowed") for question in questions
        }
        backend_opener = _BackendOpener(answer_map, origin, backend)
        self.arguments = {
            "adapter": adapter,
            "open_backend": backend_opener,
            "config": RunConfig.from_record(run_record),
            "code_state": doubles.CODE,
        }
        self.payload = doubles.start_payload(
            self.root,
            run_id=run_id,
            arm=arm,
            served_w=served_w,
            budget=budget,
            seeds={"world_seed": manifest["seed"]},
        )
        cells = [
            carry.Cell(
                tier,
                self.stream[: self.cuts[tier]["pieces"]],
                [self.questions[item] for item in self.cuts[tier]["item_ids"]],
                None,
            )
            for tier in self.tiers
        ]
        self.plan = carry.plan_carry(arm, cells, mode, chat_template=False)

    def feed(self, client, tier, pieces=None):
        place = self.tiers.index(tier)
        start = self.cuts[self.tiers[place - 1]]["pieces"] if place else 0
        pieces = self.stream[start : self.cuts[tier]["pieces"]] if pieces is None else pieces
        reopen = {"reopen": True} if place else {}
        if pieces:
            rows = [
                {
                    "kind": self.rendering,
                    "text": piece.text,
                    "session": piece.session,
                    "seq": piece.seq,
                    "piece_id": piece.piece_id,
                }
                for piece in pieces
            ]
            client.ok("experience_add", {"pieces": rows, **reopen})
            reopen = {}
        client.ok("end_feed", reopen)

    def ask(self, client, item_id, **changes):
        question = replace(self.questions[item_id], **changes)
        options = {} if self.mode == "gen" else {"options": list(question.options)}
        payload = {"item_id": item_id, "question": question.question, "mode": self.mode, **options}
        return client.send("ask", payload)

    def asked_in(self, tier):
        moved = {line.item_id for line in self.plan.carried if line.tier == tier}
        return [item_id for item_id in self.cuts[tier]["item_ids"] if item_id not in moved]

    def write_carried(self):
        if self.plan.carried:
            carry.write_carried(self.run / carry.CARRIED_FILE, self.plan.carried)

    def play(self, *, feed=None, ask=None, after=None):
        with doubles.running(**self.arguments) as client:
            client.ok("session_start", self.payload)
            for tier in self.tiers:
                (feed or self.feed)(client, tier)
                for item_id in self.asked_in(tier):
                    (ask or self.ask)(client, item_id)
            if after is not None:
                after(client)
            client.ok("shutdown")
        self.write_carried()
        return self.run


class _BackendOpener:
    def __init__(self, answers, origin, backend):
        self.answers, self.origin, self.backend = answers, origin, backend

    def __call__(self, spec, meter, *, model_dir=None, raw_sink=None, before_op=None):
        spec = replace(spec, revision=spec.revision or doubles.REVISION)
        opened = self.backend(spec, meter, raw_sink, before_op)
        opened.weights_origin, opened.answers = self.origin, self.answers
        return opened


@pytest.fixture(scope="session")
def f1(tmp_path_factory):
    path = tmp_path_factory.mktemp("np0-world") / "ex_f1"
    mini_worlds.write_ex_f1(path)
    return path


def copy_run(run: Path, root: Path) -> Path:
    target = root / "runs" / run.name
    shutil.copytree(run, target)
    return target


def relist(run: Path) -> None:
    outputs, _ = records.hash_outputs(run)
    done = json.loads((run / records.DONE_NAME).read_bytes())
    done["outputs"] = {name: digest for name, digest in outputs.items() if name not in integrity.AFTER_DONE}
    (run / records.DONE_NAME).write_bytes(canon.json_bytes(done) + b"\n")


def scored(run, world, mode="gen", code=0, extra=()):
    # The test tokenizer is supplied by the caller; parse the same CLI options as score.main.
    parser = argparse.ArgumentParser()
    score.add_arguments(parser)
    options = parser.parse_args([
        "--run-dir", str(run), "--oracle-dir", str(world / "oracle"), "--mode", mode, *extra,
    ])
    assert score.command(options, os.environ) == code
    result = scoring.read_result(run / scoring.RESULT_FILE)
    assert (result["status"], result["grade"]) == ("NOT RUN", 0)
    return result, json.loads((run / score.SCORE_META_FILE).read_bytes())


def report_command(argv):
    """Call the report CLI handler while keeping eval.main out of this synthetic fixture."""
    parser = argparse.ArgumentParser()
    report.add_arguments(parser)
    options = parser.parse_args(argv)
    try:
        return report.command(options, os.environ)
    except ContractError as error:
        if error.code == LEDGER_MISMATCH:
            return scoring.EXIT_INVALID_RUN
        raise


@pytest.fixture
def prompt_tokenizer(monkeypatch, tmp_path):
    monkeypatch.setattr(score, "_RuntimePromptTokenizer", lambda _path, _model: _PromptCounter())
    return tmp_path / "fixture-tokenizer"


@pytest.fixture
def np0_run(tmp_path, f1):
    harness = Harness(
        tmp_path / "source", f1, arm="np0", rendering="doc", mode="gen", tiers=["in"],
        origin="random-init", backend=_Np0Scripted,
    )
    return harness.play()


def _score(run: Path, world: Path, tokenizer: Path, *, code: int = 0):
    return scored(run, world, code=code, extra=("--tokenizer", str(tokenizer)))


def _edit_jsonl(path: Path, change) -> None:
    rows = [json.loads(line) for line in path.read_bytes().splitlines()]
    updated = change(rows)
    path.write_bytes(b"".join(canon.json_bytes(row) + b"\n" for row in updated))


def _edit_json(path: Path, change) -> None:
    record = json.loads(path.read_bytes())
    updated = change(record)
    path.write_bytes(canon.json_bytes(updated) + b"\n")


@pytest.fixture
def np0_two_context_run(tmp_path, f1):
    harness = Harness(
        tmp_path / "two-contexts", f1, arm="np0", rendering="doc", mode="gen",
        tiers=["in", "near"], origin="random-init", backend=_Np0Scripted,
    )
    return harness.play()


@pytest.mark.parametrize(
    "mutation,needs_two_contexts",
    [
        ("made-extra-key", False),
        ("context-extra-key", False),
        ("duplicate-context", False),
        ("context-order", True),
        ("boolean-index", False),
        ("gapped-index-and-reference", False),
    ],
)
def test_np0_derived_rows_enforce_closed_shape_and_order(
    tmp_path, f1, np0_run, np0_two_context_run, prompt_tokenizer,
    mutation, needs_two_contexts,
):
    source = np0_two_context_run if needs_two_contexts else np0_run
    run = copy_run(source, tmp_path / "copy")

    def change(rows):
        made = next(row for row in rows if row["kind"] == "made")
        contexts = [row for row in rows if row["kind"] == "context"]
        if mutation == "made-extra-key":
            made["unexpected"] = "extra"
        elif mutation == "context-extra-key":
            contexts[0]["unexpected"] = "extra"
        elif mutation == "duplicate-context":
            index = rows.index(contexts[0])
            rows.insert(index + 1, dict(contexts[0]))
        elif mutation == "context-order":
            assert len(contexts) >= 2
            positions = [index for index, row in enumerate(rows) if row["kind"] == "context"]
            rows[positions[0]], rows[positions[1]] = rows[positions[1]], rows[positions[0]]
        elif mutation == "boolean-index":
            made["index"] = True
        elif mutation == "gapped-index-and-reference":
            made["index"] = 9
            references = [
                part for row in contexts for part in row["parts"] if part.get("made") == 1
            ]
            assert references
            for part in references:
                part["made"] = 9
        else:
            raise AssertionError(f"unknown mutation: {mutation}")
        return rows

    _edit_jsonl(run / "outputs/derived.jsonl", change)
    relist(run)
    result, meta = _score(run, f1, prompt_tokenizer, code=3)
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


def test_np0_mixed_tier_made_and_context_rows_keep_publication_order(
    tmp_path, f1, np0_two_context_run, prompt_tokenizer,
):
    run = copy_run(np0_two_context_run, tmp_path / "copy")

    def change(rows):
        made_in = next(
            row for row in rows if row["kind"] == "made" and row.get("tier") == "in"
        )
        made_near = next(
            row for row in rows if row["kind"] == "made" and row.get("tier") == "near"
        )
        context_in = next(
            row for row in rows if row["kind"] == "context" and row.get("tier") == "in"
        )
        in_position, context_position, near_position = (
            rows.index(made_in), rows.index(context_in), rows.index(made_near),
        )
        assert in_position < context_position < near_position
        assert near_position == context_position + 1
        rows[context_position], rows[near_position] = rows[near_position], rows[context_position]
        return rows

    _edit_jsonl(run / "outputs/derived.jsonl", change)
    relist(run)
    result, meta = _score(run, f1, prompt_tokenizer, code=3)
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


def _same_generated_identity_after_restore_run(root, world):
    harness = _np0_harness(root, world, tiers=("in",))
    item_id = "F1-q2"
    piece = harness.stream[0]
    piece_row = {
        "kind": harness.rendering,
        "text": piece.text,
        "session": piece.session,
        "seq": piece.seq,
        "piece_id": piece.piece_id,
    }
    with doubles.running(**harness.arguments) as client:
        client.ok("session_start", harness.payload)
        client.ok("save", {"snapshot": "empty-state"})
        client.ok("experience_add", {"pieces": [piece_row]})
        client.ok("restore", {"snapshot": "empty-state", "reopen": True})
        client.ok("experience_add", {"pieces": [piece_row]})
        client.ok("end_feed")
        harness.ask(client, item_id)
        client.ok("shutdown")
    harness.write_carried()
    return harness.run


def test_np0_context_reference_keeps_latest_repeated_publication_after_restore(
    tmp_path, f1, prompt_tokenizer,
):
    source = _same_generated_identity_after_restore_run(tmp_path / "repeated", f1)
    reference_only_run = copy_run(source, tmp_path / "reference-only")
    run = copy_run(source, tmp_path / "copy")
    baseline, baseline_meta = _score(source, f1, prompt_tokenizer)
    assert baseline["invalid_reasons"] == []
    assert baseline["ledger_match"] is True
    assert baseline_meta["ledger_checks"]["made_texts"] is True
    assert baseline_meta["question_match"] is True

    def point_to_stale_publication(rows, *, move_latest=False):
        made = [row for row in rows if row["kind"] == "made"]
        contexts = [row for row in rows if row["kind"] == "context"]
        assert len(made) == 2 and len(contexts) == 1
        first, second = made
        context = contexts[0]
        assert first["index"] == 1 and second["index"] == 2
        assert first["text"] == second["text"]
        assert first["root_ids"] == second["root_ids"]
        references = [part for part in context["parts"] if part.get("made") == 2]
        assert references
        for reference in references:
            reference["made"] = 1
        if move_latest:
            rows.remove(second)
            context_position = rows.index(context)
            rows.insert(context_position + 1, second)
        return rows

    _edit_jsonl(reference_only_run / "outputs/derived.jsonl", point_to_stale_publication)
    relist(reference_only_run)
    reference_result, reference_meta = _score(reference_only_run, f1, prompt_tokenizer)
    assert reference_result["invalid_reasons"] == []
    assert reference_result["ledger_match"] is True
    assert reference_meta["ledger_checks"]["made_texts"] is True
    assert reference_meta["question_match"] is False
    assert reference_meta["question_difference"]["kind"] == "context"

    def move_latest_behind_context(rows):
        return point_to_stale_publication(rows, move_latest=True)

    _edit_jsonl(run / "outputs/derived.jsonl", move_latest_behind_context)
    relist(run)
    result, meta = _score(run, f1, prompt_tokenizer, code=3)
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


@pytest.mark.parametrize(
    "mutation",
    ["raw-tokens-in", "raw-retry-index", "raw-empty-token-ids", "raw-missing-lf"],
)
def test_np0_raw_backend_fields_must_match_the_metered_calls(
    tmp_path, f1, np0_run, prompt_tokenizer, mutation,
):
    run = copy_run(np0_run, tmp_path / "copy")
    metrics = [json.loads(line) for line in (run / "metrics.jsonl").read_bytes().splitlines()]
    if mutation == "raw-missing-lf":
        calls_path = run / "outputs/calls.jsonl"
        data = calls_path.read_bytes()
        assert data.endswith(b"\n")
        calls_path.write_bytes(data[:-1])
    elif mutation == "raw-tokens-in":
        metric = next(row for row in metrics if row.get("row_type") == "call" and row["call_kind"] == "loglik")
        assert metric["tokens_in_logical"] > 1
        call_index = metric["call_index"]
        field, value = "tokens_in", 1
    else:
        metric = next(
            row for row in metrics
            if row.get("row_type") == "call" and row["call_kind"] == "generate"
            and row.get("item_or_piece_id") == "F1-q2"
        )
        assert metric["retry_index"] == 0
        call_index = metric["call_index"]
        if mutation == "raw-empty-token-ids":
            field, value = "token_ids", []
        else:
            field, value = "retry_index", 1

    if mutation != "raw-missing-lf":
        def change(rows):
            raw = next(row for row in rows if row["call_index"] == call_index)
            assert raw[field] != value
            raw[field] = value
            return rows

        _edit_jsonl(run / "outputs/calls.jsonl", change)
    relist(run)
    result, meta = _score(run, f1, prompt_tokenizer, code=3)
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


def test_np0_generation_token_must_be_the_recorded_greedy_choice(
    tmp_path, f1, np0_run, prompt_tokenizer,
):
    run = copy_run(np0_run, tmp_path / "copy")
    metric = next(
        row for row in ledger.parse_metrics((run / "metrics.jsonl").read_bytes())
        if row["row_type"] == "call" and row["call_kind"] == "generate"
        and row["item_or_piece_id"] == "F1-q2"
    )

    def choose_second_rank(rows):
        raw = next(row for row in rows if row["call_index"] == metric["call_index"])
        assert len(raw["token_ids"]) >= 1 and len(raw["top_logprobs"][0]) >= 2
        first, second = raw["token_ids"][0], raw["top_logprobs"][0][1][0]
        assert first != second
        raw["token_ids"][0] = second
        return rows

    _edit_jsonl(run / "outputs/calls.jsonl", choose_second_rank)
    relist(run)
    result, meta = _score(run, f1, prompt_tokenizer, code=3)
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


@pytest.mark.parametrize(
    "target,token_count",
    [("question", 0), ("question", 39), ("abstraction", 0)],
    ids=["question-zero", "question-truncated", "abstraction-zero"],
)
def test_np0_completed_generation_token_count_matches_forward_count(
    tmp_path, f1, prompt_tokenizer, target, token_count,
):
    source = _np0_harness(
        tmp_path / "forty-token-source", f1, backend=_FortyTokenScripted,
    ).play()
    run = copy_run(source, tmp_path / "copy")
    metrics = ledger.parse_metrics((run / "metrics.jsonl").read_bytes())

    def is_target(row):
        if row["row_type"] != "call" or row["call_kind"] != "generate":
            return False
        if target == "question":
            return row["item_or_piece_id"] == "F1-q2"
        return row["item_or_piece_id"] != "F1-q2"

    metric = next(row for row in metrics if is_target(row))
    assert metric["tokens_out"] == metric["n_forward"] == 40

    def change_generated_tokens(rows):
        raw = next(row for row in rows if row["call_index"] == metric["call_index"])
        assert raw["text"] and len(raw["token_ids"]) == metric["n_forward"]
        raw["token_ids"] = raw["token_ids"][:token_count]
        raw["top_logprobs"] = raw["top_logprobs"][:token_count]
        return rows

    _edit_jsonl(run / "outputs/calls.jsonl", change_generated_tokens)
    metrics = [
        {**row, "tokens_out": token_count}
        if row.get("call_index") == metric["call_index"] else row
        for row in metrics
    ]
    _write_rebound_metrics(run, metrics)
    result, meta = _score(run, f1, prompt_tokenizer, code=3)
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


def test_np0_aborted_partial_question_generation_remains_valid(
    tmp_path, f1, prompt_tokenizer,
):
    harness = _np0_harness(
        tmp_path / "partial-question", f1, backend=_AbortSecondQuestionGenerate,
    )
    (item_id,) = harness.asked_in("in")

    def ask_twice(client, asked_item):
        first = harness.ask(client, asked_item)
        second = harness.ask(client, asked_item)
        assert first.error is None
        assert second.error is not None

    run = harness.play(ask=ask_twice)
    metrics = ledger.parse_metrics((run / "metrics.jsonl").read_bytes())
    partial = next(
        row for row in metrics
        if row["row_type"] == "call" and row["call_kind"] == "generate"
        and row["item_or_piece_id"] == item_id and row.get("ask_index") == 2
    )
    assert partial["tokens_out"] == 0 and partial["n_forward"] == 1
    raw_rows = [
        json.loads(line) for line in (run / "outputs/calls.jsonl").read_bytes().splitlines()
    ]
    raw = next(
        row for row in raw_rows if row["call_index"] == partial["call_index"]
    )
    assert raw["text"] == "" and raw["token_ids"] == [] and raw["top_logprobs"] == []

    result, meta = _score(run, f1, prompt_tokenizer)
    assert result["invalid_reasons"] == []
    assert result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True
    assert meta["question_match"] is False
    assert meta["question_difference"]["kind"] == "ask-failed"
    assert meta["evidence_eligible"] is False


def test_report_rejects_tampered_contamination_metadata(tmp_path, f1, np0_run, prompt_tokenizer):
    run = copy_run(np0_run, tmp_path / "copy")

    def contaminate_start(rows):
        start = next(row for row in rows if row["event"] == "start")
        start["contaminated"] = True
        return rows

    _edit_jsonl(run / "events.jsonl", contaminate_start)
    relist(run)
    _, meta = _score(run, f1, prompt_tokenizer)
    assert meta["contaminated"] is True
    _edit_json(run / score.SCORE_META_FILE, lambda current: {**current, "contaminated": False})

    with pytest.raises(ContractError) as caught:
        score.check_scored(integrity.open_run(run))
    assert caught.value.code == LEDGER_MISMATCH

    with pytest.raises(ContractError) as caught:
        report.describe_run(run, oracle_dir=f1 / "oracle", tokenizer=prompt_tokenizer)
    assert caught.value.code == LEDGER_MISMATCH


def test_report_rejects_tampered_reasked_tiers_metadata(tmp_path, f1, np0_run, prompt_tokenizer):
    run = copy_run(np0_run, tmp_path / "copy")
    _, meta = _score(run, f1, prompt_tokenizer)
    assert meta["reasked_tiers"] == []
    _edit_json(
        run / score.SCORE_META_FILE,
        lambda current: {**current, "reasked_tiers": ["in"]},
    )

    with pytest.raises(ContractError) as caught:
        report.describe_run(run, oracle_dir=f1 / "oracle", tokenizer=prompt_tokenizer)
    assert caught.value.code == LEDGER_MISMATCH


def test_np0_reconstructed_state_bytes_must_match_feed_end_event(
    tmp_path, f1, np0_run, prompt_tokenizer,
):
    run = copy_run(np0_run, tmp_path / "copy")

    def change(rows):
        end = next(
            row for row in rows
            if row["event"] == "segment-close" and row.get("segment") == "feed"
        )
        assert end["state_bytes"] > 1
        end["state_bytes"] = 1
        return rows

    _edit_jsonl(run / "events.jsonl", change)
    relist(run)
    result, meta = _score(run, f1, prompt_tokenizer, code=3)
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


@pytest.mark.parametrize("field,value", [("index_items", 0), ("records", 0), ("state_bytes", 1)])
def test_np0_reconstructed_input_state_counters_match_the_metered_row(
    tmp_path, f1, np0_run, prompt_tokenizer, field, value,
):
    run = copy_run(np0_run, tmp_path / "copy")

    def change(rows):
        empty = next(
            row for row in rows
            if row["row_type"] == "state" and row.get("input_index") is None
        )
        assert empty["state_bytes"] == 0 and empty["index_items"] == 0 and empty["records"] == 0
        target = next(
            row for row in rows
            if row["row_type"] == "state" and row.get("input_index") == 1
        )
        assert target["state_bytes"] > 1 and target["index_items"] == 1 and target["records"] > 0
        target[field] = value
        return rows

    metrics = ledger.parse_metrics((run / "metrics.jsonl").read_bytes())
    _write_rebound_metrics(run, change(metrics))
    result, meta = _score(run, f1, prompt_tokenizer, code=3)
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


def test_np0_empty_state_zero_bytes_remains_valid(tmp_path, f1, np0_run, prompt_tokenizer):
    run = copy_run(np0_run, tmp_path / "copy")
    metrics = ledger.parse_metrics((run / "metrics.jsonl").read_bytes())
    empty = next(
        row for row in metrics
        if row["row_type"] == "state" and row.get("input_index") is None
    )
    assert empty["state_bytes"] == empty["index_items"] == empty["records"] == 0
    result, meta = _score(run, f1, prompt_tokenizer)
    assert result["invalid_reasons"] == []
    assert result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True


def test_decision_shape_rejects_boolean_count_after_done_is_rebound(tmp_path, f1, np0_run, prompt_tokenizer):
    run = copy_run(np0_run, tmp_path / "copy")

    def change(rows):
        row = next(item for item in rows if item["op"] == "feed_piece")
        row["call_count"] = True
        return rows

    _edit_jsonl(run / "model_records.jsonl", change)
    relist(run)
    result, meta = _score(run, f1, prompt_tokenizer, code=3)
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False
    assert meta["evidence_eligible"] is False


def test_decision_score_must_match_raw_and_meter_calls(tmp_path, f1, np0_run, prompt_tokenizer):
    run = copy_run(np0_run, tmp_path / "copy")

    def change(rows):
        row = next(item for item in rows if item["op"] == "feed_piece")
        step = row["steps"][0]
        assert step["scores"]
        step["scores"][0]["ll_sum"] += 0.5
        return rows

    _edit_jsonl(run / "model_records.jsonl", change)
    relist(run)
    result, meta = _score(run, f1, prompt_tokenizer, code=3)
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False
    assert "LEDGER_MISMATCH" in result["invalid_reasons"]


def test_missing_decision_is_invalid_after_done_is_rebound(tmp_path, f1, np0_run, prompt_tokenizer):
    run = copy_run(np0_run, tmp_path / "copy")
    _edit_jsonl(
        run / "model_records.jsonl",
        lambda rows: [row for row in rows if row["op"] != "feed_piece"],
    )
    relist(run)
    result, meta = _score(run, f1, prompt_tokenizer, code=3)
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


def test_changed_made_text_is_invalid_after_done_is_rebound(tmp_path, f1, np0_run, prompt_tokenizer):
    run = copy_run(np0_run, tmp_path / "copy")

    def change(rows):
        row = next(item for item in rows if item["kind"] == "made")
        row["text"] += " altered"
        return rows

    _edit_jsonl(run / "outputs/derived.jsonl", change)
    relist(run)
    result, meta = _score(run, f1, prompt_tokenizer, code=3)
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


def test_well_formed_context_reorder_is_a_difference_not_an_invalid_run(
    tmp_path, f1, np0_run, prompt_tokenizer,
):
    run = copy_run(np0_run, tmp_path / "copy")

    def change(rows):
        row = next(item for item in rows if item["kind"] == "context")
        assert len(row["parts"]) >= 2
        row["parts"] = list(reversed(row["parts"]))
        return rows

    _edit_jsonl(run / "outputs/derived.jsonl", change)
    relist(run)
    result, meta = _score(run, f1, prompt_tokenizer)
    assert result["invalid_reasons"] == []
    assert result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True
    assert meta["question_match"] is False
    assert meta["question_difference"]["kind"] == "context"
    assert meta["evidence_eligible"] is False


def test_np0_rejects_carried_items(tmp_path, f1, np0_run, prompt_tokenizer):
    run = copy_run(np0_run, tmp_path / "copy")
    (run / "carried.jsonl").write_bytes(
        canon.json_bytes({"item_id": "F1-q2", "tier": "near", "source_tier": "in"}) + b"\n"
    )
    result, meta = _score(run, f1, prompt_tokenizer, code=3)
    assert meta["evidence_eligible"] is False
    assert any("예측을 옮기지 않는 arm임" in reason for reason in result["invalid_reasons"])


def test_valid_question_difference_blocks_evidence_without_invalidating_run(
    tmp_path, f1, prompt_tokenizer,
):
    harness = Harness(
        tmp_path / "changed-question", f1, arm="np0", rendering="doc", mode="gen", tiers=["in"],
        origin="random-init", backend=_Np0Scripted,
    )
    original = harness.questions["F1-q2"].question

    def changed_question(client, item_id):
        return harness.ask(client, item_id, question=f"{original} Please add a brief detail.")

    run = harness.play(ask=changed_question)
    result, meta = _score(run, f1, prompt_tokenizer)
    assert result["invalid_reasons"] == []
    assert result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True
    assert meta["question_match"] is False
    assert meta["question_difference"] is not None
    assert meta["evidence_eligible"] is False


@pytest.mark.parametrize("change_question, expected", [(False, None), (True, False)], ids=["unknown", "visible-difference"])
def test_external_replacement_question_comparison(tmp_path, f1, prompt_tokenizer, change_question, expected):
    harness = Harness(
        tmp_path / "unavailable-question", f1, arm="np0", rendering="doc", mode="gen", tiers=["in"],
        origin="random-init", backend=_Np0Scripted,
    )
    first_piece = harness.stream[0]
    old_root = root_id(first_piece.piece_id, first_piece.text)
    original = harness.questions["F1-q2"].question

    def replace_before_question(client, item_id):
        client.ok("source_replace", {
            "root_id": old_root,
            "text": "A replacement source unavailable in the evaluation world.",
            "reopen": True,
        })
        client.ok("end_feed")
        if change_question:
            return harness.ask(client, item_id, question=f"{original} Please add a brief detail.")
        return harness.ask(client, item_id)

    run = harness.play(ask=replace_before_question)
    result, meta = _score(run, f1, prompt_tokenizer)
    assert result["invalid_reasons"] == []
    assert result["ledger_match"] is True
    assert meta["stream_match"] is False
    assert meta["question_match"] is expected
    assert (meta["question_difference"] is not None) is (expected is False)
    assert meta["evidence_eligible"] is False


def test_question_comparison_unavailable_is_unknown(
    tmp_path, f1, np0_run, prompt_tokenizer, monkeypatch,
):
    run = copy_run(np0_run, tmp_path / "copy")

    def unavailable(*_args, **_kwargs):
        raise integrity.QuestionComparisonUnavailable()

    monkeypatch.setattr(integrity, "compare_questions", unavailable)
    result, meta = _score(run, f1, prompt_tokenizer)
    assert result["invalid_reasons"] == []
    assert result["ledger_match"] is True
    assert meta["question_match"] is None
    assert meta["question_difference"] is None
    assert meta["evidence_eligible"] is False


def test_report_rejects_changed_comparison_proof(tmp_path, f1, np0_run, prompt_tokenizer):
    run = copy_run(np0_run, tmp_path / "copy")
    _score(run, f1, prompt_tokenizer)
    proof = run / integrity.SCORE_COMPARISONS_FILE
    proof.write_bytes(b"0" * 64 + b"\n")

    with pytest.raises(ContractError) as caught:
        report.describe_run(run, oracle_dir=f1 / "oracle", tokenizer=prompt_tokenizer)
    assert caught.value.code == LEDGER_MISMATCH

    report_dir = tmp_path / "report"
    assert report_command([
        "--run-dir", str(run), "--oracle-dir", str(f1 / "oracle"),
        "--tokenizer", str(prompt_tokenizer), "--out-dir", str(report_dir),
    ]) == 3
    assert not report_dir.exists()


def test_np0_score_without_comparison_proof_is_rejected_without_world(
    tmp_path, f1, np0_run, prompt_tokenizer,
):
    run = copy_run(np0_run, tmp_path / "copy")
    _score(run, f1, prompt_tokenizer)
    (run / integrity.SCORE_COMPARISONS_FILE).unlink()

    with pytest.raises(ContractError) as caught:
        score.check_scored(integrity.open_run(run))
    assert caught.value.code == LEDGER_MISMATCH


def test_unavailable_token_count_is_rechecked_by_score(tmp_path, f1, prompt_tokenizer):
    harness = Harness(
        tmp_path / "unavailable", f1, arm="np0", rendering="doc", mode="gen", tiers=["in"],
        origin="random-init", served_w=40, backend=_Np0Scripted,
    )
    run = harness.play()
    baseline, baseline_meta = _score(run, f1, prompt_tokenizer)
    assert baseline["invalid_reasons"] == []
    assert baseline["ledger_match"] is True
    assert baseline_meta["question_match"] is True
    events_path = run / "events.jsonl"

    def change(rows):
        row = next(item for item in rows if item["event"] == "unavailable")
        row["tokens_in"] += 1
        return rows

    _edit_jsonl(events_path, change)
    relist(run)
    result, meta = _score(run, f1, prompt_tokenizer)
    assert result["invalid_reasons"] == []
    assert result["ledger_match"] is True
    assert meta["question_match"] is False
    assert meta["question_difference"] is not None
    assert meta["evidence_eligible"] is False


class _NoCallsBackend:
    def __init__(self):
        self.spec = BackendSpec("fixture", None, "cpu", "float32", 4096)
        self.model_record = {"chat_template_sha256": None}

    def count_tokens(self, _prompt):
        raise AssertionError("restore or a token-empty input must not call the backend")

    def encode(self, _text, *, template):
        raise AssertionError("restore or a token-empty input must not call the backend")

    def loglik(self, _context, _continuations):
        raise AssertionError("restore or a token-empty input must not call the backend")

    def generate(self, _prompt, *, max_new_tokens, retry_index=0, token_logprobs=False):
        raise AssertionError("restore or a token-empty input must not call the backend")


def test_adapter_restore_rejects_missing_active_version_without_adopting_state(tmp_path):
    source = SourcePiece.from_payload({"kind": "doc", "text": "amber river record"})
    initial = np0_records.apply_create(
        np0_records.empty_state(), source, GeneratedText("A compact note.", (source.root_id,))
    )
    pieces_bytes, state_bytes = np0_records.serialize_state_files(initial)
    folder = tmp_path / "snapshot"
    folder.mkdir()
    (folder / "pieces.jsonl").write_bytes(pieces_bytes)
    (folder / "np0.json").write_bytes(state_bytes)

    spec = SessionSpec(
        group="transformer", base="local:fixture", arm="np0", state_dir=str(tmp_path / "state"),
        run_dir=str(tmp_path / "run"), device="cpu", dtype="float32", served_w=4096,
        seeds={"world_seed": None, "harness_seed": 0, "init_seed": None, "order_seed": None, "sample_seed": None},
        budget={"wall_ms": None, "calls": None, "tokens_in": None, "tokens_out": None, "state_bytes": None},
    )
    adapter = TransformerAdapter()
    adapter.open_session(spec, _NoCallsBackend(), SimpleNamespace())
    adapter.restore(folder)

    pending = SourcePiece.from_payload({"kind": "doc", "text": "!!!"})
    adapter.feed_piece(pending)
    prior_digest = adapter.state_digest()
    changed = json.loads((folder / "np0.json").read_bytes())
    changed["active_heads"][0]["version"] = 2
    (folder / "np0.json").write_bytes(canon.json_bytes(changed) + b"\n")

    with pytest.raises(FormatError):
        adapter.restore(folder)
    assert adapter.state_digest() == prior_digest
    assert [piece.root_id for piece in adapter._np0.state.pieces] == [source.root_id, pending.root_id]
    decisions = adapter.drain_records()
    assert [row["op"] for row in decisions] == ["feed_piece"]
    assert decisions[0]["root_id"] == pending.root_id


# A03 call-boundary cases use same-item retries across adjacent task segments.
def _np0_harness(
    root, world, *, tiers=("in",), adapter=TransformerAdapter, backend=_Np0Scripted,
):
    return Harness(
        root, world, arm="np0", rendering="doc", mode="gen", tiers=list(tiers),
        origin="random-init", backend=backend, adapter=adapter,
    )


def _set_retry_answer(harness, item_id):
    opener = harness.arguments["open_backend"]
    answers = dict(opener.answers)
    answers[harness.questions[item_id].question] = ("", "")
    opener.answers = answers


def _write_rebound_metrics(run, rows):
    rows = list(rows)
    metrics_bytes = b"".join(canon.json_bytes(row) + b"\n" for row in rows)
    (run / "metrics.jsonl").write_bytes(metrics_bytes)
    totals = ledger.report_totals(rows)
    (run / "totals.json").write_bytes(canon.json_bytes(totals) + b"\n")

    def bind_end(events):
        end = next(event for event in events if event.get("event") == "end")
        end["metrics_sha256"] = canon.sha256_hex(metrics_bytes)
        return events

    _edit_jsonl(run / "events.jsonl", bind_end)
    relist(run)


def _save_restore_same_feed_run(root, world):
    harness = _np0_harness(root, world, tiers=("in",))
    piece = harness.stream[0]
    piece_row = {
        "kind": harness.rendering,
        "text": piece.text,
        "session": piece.session,
        "seq": piece.seq,
        "piece_id": piece.piece_id,
    }
    with doubles.running(**harness.arguments) as client:
        client.ok("session_start", harness.payload)
        client.ok("save", {"snapshot": "empty-state"})
        client.ok("experience_add", {"pieces": [piece_row]})
        client.ok("save", {"snapshot": "fed-state"})
        client.ok("restore", {"snapshot": "empty-state", "reopen": True})
        client.ok("restore", {"snapshot": "fed-state", "reopen": True})
        client.ok("end_feed")
        harness.ask(client, "F1-q2")
        client.ok("shutdown")
    harness.write_carried()
    return harness.run


def test_np0_save_cannot_move_across_restore_within_same_feed(
    tmp_path, f1, prompt_tokenizer,
):
    source = _save_restore_same_feed_run(tmp_path / "save-restore", f1)
    run = copy_run(source, tmp_path / "copy")
    baseline, baseline_meta = _score(source, f1, prompt_tokenizer)
    assert baseline["invalid_reasons"] == []
    assert baseline["ledger_match"] is True
    assert baseline_meta["ledger_checks"]["made_texts"] is True
    assert baseline_meta["question_match"] is True

    def swap_save_and_restore(rows):
        save_index = next(
            index for index, row in enumerate(rows)
            if row.get("event") == "save" and row.get("snapshot") == "fed-state"
        )
        restore_index = next(
            index for index, row in enumerate(rows)
            if row.get("event") == "restore" and row.get("snapshot") == "empty-state"
        )
        assert restore_index == save_index + 1
        rows[save_index], rows[restore_index] = rows[restore_index], rows[save_index]
        return rows

    _edit_jsonl(run / "events.jsonl", swap_save_and_restore)
    relist(run)
    result, meta = _score(run, f1, prompt_tokenizer, code=3)
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


def test_np0_save_event_state_bytes_match_the_saved_state(
    tmp_path, f1, prompt_tokenizer,
):
    source = _save_restore_same_feed_run(tmp_path / "save-size", f1)
    run = copy_run(source, tmp_path / "copy")
    baseline, baseline_meta = _score(source, f1, prompt_tokenizer)
    assert baseline["invalid_reasons"] == []
    assert baseline["ledger_match"] is True
    assert baseline_meta["ledger_checks"]["made_texts"] is True

    def change_saved_size(rows):
        saved = next(
            row for row in rows
            if row.get("event") == "save" and row.get("snapshot") == "fed-state"
        )
        assert saved["state_bytes"] > 1
        saved["state_bytes"] = 1
        return rows

    _edit_jsonl(run / "events.jsonl", change_saved_size)
    relist(run)
    result, meta = _score(run, f1, prompt_tokenizer, code=3)
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


def _move_first_retry_to_second_attempt_segment(run, item_id):
    rows = [json.loads(line) for line in (run / "metrics.jsonl").read_bytes().splitlines()]
    source = next(
        row for row in rows if row["row_type"] == "call" and row["item_or_piece_id"] == item_id
        and row.get("ask_index") == 1 and row["retry_index"] == 1
    )
    target_call = next(
        row for row in rows if row["row_type"] == "call" and row["item_or_piece_id"] == item_id
        and row.get("ask_index") == 2 and row["retry_index"] == 0
    )
    target = target_call["clock_id"], target_call["segment_seq"]
    assert (source["clock_id"], source["segment_seq"]) != target
    rows.remove(source)
    source["clock_id"], source["segment_seq"] = target
    rows.insert(rows.index(target_call), source)
    _write_rebound_metrics(run, rows)


def _same_item_retry_run(root, world, *, monkeypatch, suspend=False):
    harness = _np0_harness(root, world)
    (item_id,) = harness.asked_in("in")
    _set_retry_answer(harness, item_id)
    if not suspend:
        original_ask = runtime_session.Session._ask

        def close_after_ask(session, payload):
            answer = original_ask(session, payload)
            session._close_task()
            return answer

        monkeypatch.setattr(runtime_session.Session, "_ask", close_after_ask)
    config = harness.arguments["config"]
    first_arguments = harness.arguments
    if suspend:
        first_arguments = {
            **harness.arguments,
            "config": replace(config, on_shutdown="suspend"),
        }
    if suspend:
        with doubles.running(**first_arguments) as client:
            client.ok("session_start", harness.payload)
            harness.feed(client, "in")
            harness.ask(client, item_id)
            client.ok("shutdown")
        with doubles.running(**harness.arguments) as client:
            client.ok("session_start", harness.payload)
            client.ok("restore")
            client.ok("end_feed")
            harness.ask(client, item_id)
            client.ok("shutdown")
    else:
        with doubles.running(**first_arguments) as client:
            client.ok("session_start", harness.payload)
            harness.feed(client, "in")
            harness.ask(client, item_id)
            harness.ask(client, item_id)
            client.ok("shutdown")
    return harness.run, item_id


def test_np0_retry_calls_stay_in_one_adjacent_same_tier_task(
    tmp_path, f1, prompt_tokenizer, monkeypatch,
):
    run, item_id = _same_item_retry_run(tmp_path / "adjacent", f1, monkeypatch=monkeypatch)
    task_segments = [
        row for row in integrity.read_records(integrity.open_run(run), ended=True).rows
        if row["row_type"] == "segment" and row["segment"] == "task"
    ]
    assert len(task_segments) == 2
    assert task_segments[0]["clock_id"] == task_segments[1]["clock_id"]
    assert task_segments[0]["segment_seq"] + 1 == task_segments[1]["segment_seq"]
    _move_first_retry_to_second_attempt_segment(run, item_id)
    result, meta = _score(run, f1, prompt_tokenizer, code=3)
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


def test_np0_retry_calls_stay_in_one_task_across_resume(tmp_path, f1, prompt_tokenizer, monkeypatch):
    run, item_id = _same_item_retry_run(
        tmp_path / "resumed", f1, monkeypatch=monkeypatch, suspend=True,
    )
    task_segments = [
        row for row in integrity.read_records(integrity.open_run(run), ended=True).rows
        if row["row_type"] == "segment" and row["segment"] == "task"
    ]
    assert len(task_segments) == 2
    assert task_segments[0]["clock_id"] != task_segments[1]["clock_id"]
    _move_first_retry_to_second_attempt_segment(run, item_id)
    result, meta = _score(run, f1, prompt_tokenizer, code=3)
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


def test_np0_rebuild_call_range_stays_in_its_event_segment(tmp_path, f1):
    harness = _np0_harness(tmp_path / "rebuild", f1)
    first_piece = harness.stream[0]
    old_root = root_id(first_piece.piece_id, first_piece.text)

    def replace_source(client):
        client.ok("source_replace", {
            "root_id": old_root, "text": "A changed source fragment.", "reopen": True,
        })
        client.ok("end_feed")

    run = harness.play(after=replace_source)
    run_object = integrity.open_run(run)
    found = integrity.read_records(run_object, ended=True)
    integrity._np0_operations(run_object, found)
    call_rows = [row for row in found.rows if row["row_type"] == "call" and not row["probe"]]
    decisions = [json.loads(line) for line in (run / "model_records.jsonl").read_bytes().splitlines()]
    cursor = 0
    rebuild_call = None
    for decision in decisions:
        owned = call_rows[cursor:cursor + decision["call_count"]]
        cursor += decision["call_count"]
        if decision["op"] == "replace_source":
            assert owned
            rebuild_call = owned[-1]
            break
    assert rebuild_call is not None
    initial_feed = next(
        row for row in found.rows
        if row["row_type"] == "segment" and row["segment"] == "feed" and row["tier"] == "in"
    )
    initial_key = initial_feed["clock_id"], initial_feed["segment_seq"]
    assert (rebuild_call["clock_id"], rebuild_call["segment_seq"]) != initial_key
    changed_rows = [dict(row) for row in found.rows]
    for row in changed_rows:
        if row.get("row_type") == "call" and row.get("call_index") == rebuild_call["call_index"]:
            row["clock_id"], row["segment_seq"] = initial_key
    altered = replace(found, rows=tuple(changed_rows))
    with pytest.raises(FormatError):
        integrity._np0_operations(run_object, altered)


class _FailContextAt(TransformerAdapter):
    fail_at = 2

    def open_session(self, spec, backend, meter):
        super().open_session(spec, backend, meter)
        self._asks_seen = {}

    def ask(self, question, mode):
        answer = super().ask(question, mode)
        count = self._asks_seen.get(question.item_id, 0) + 1
        self._asks_seen[question.item_id] = count
        if count == self.fail_at:
            return replace(answer, context=("not-a-context-part",))
        return answer


class _FailFirstContext(_FailContextAt):
    fail_at = 1


@pytest.mark.parametrize("fail_at", [1, 2], ids=["first-attempt-fails", "later-reask-fails"])
def test_np0_failed_decision_is_not_a_successful_reask(
    tmp_path, f1, prompt_tokenizer, fail_at,
):
    adapter = _FailFirstContext if fail_at == 1 else _FailContextAt
    harness = _np0_harness(
        tmp_path / "failed-ask", f1, tiers=("in",), adapter=adapter,
    )
    (item_id,) = harness.asked_in("in")

    def ask_twice(client, item):
        first = harness.ask(client, item)
        second = harness.ask(client, item)
        assert (first.error is not None) is (fail_at == 1)
        assert (second.error is not None) is (fail_at == 2)

    run = harness.play(ask=ask_twice)
    result, meta = _score(run, f1, prompt_tokenizer)
    assert result["invalid_reasons"] == []
    assert result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True
    assert meta["question_match"] is False
    assert meta["question_difference"]["kind"] == "ask-failed"
    found = integrity.read_records(integrity.open_run(run), ended=True)
    activity = integrity.np0_activity(integrity.open_run(run), found, ["in"])
    counts = activity["by_tier"]["in"]
    assert counts["routes"]["answer"] == 1
    assert counts["reasks"] == 0
    assert len([
        row for row in found.events
        if row.get("event") == "asked" and row.get("item_id") == item_id
    ]) == 2


def _run_restoring_before_first_ask(root, world):
    harness = _np0_harness(root, world, tiers=("in",))
    item_id = "F1-q2"
    with doubles.running(**harness.arguments) as client:
        client.ok("session_start", harness.payload)
        harness.feed(client, "in")
        client.ok("save", {"snapshot": "saved-state"})
        client.ok("restore", {"snapshot": "saved-state", "reopen": True})
        client.ok("end_feed")
        harness.ask(client, item_id)
        client.ok("shutdown")
    return harness.run


def test_np0_first_question_after_restore_replays_its_full_prefix(tmp_path, f1, prompt_tokenizer):
    run = _run_restoring_before_first_ask(tmp_path / "restore-positive", f1)
    result, meta = _score(run, f1, prompt_tokenizer)
    assert result["invalid_reasons"] == []
    assert result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True
    assert meta["question_match"] is True


@pytest.mark.parametrize("tamper", ["state-before", "adjusted-score"])
def test_np0_restore_does_not_hide_prefix_decision_tampering(
    tmp_path, f1, prompt_tokenizer, tamper,
):
    original = _run_restoring_before_first_ask(tmp_path / "restore-prefix", f1)
    run = copy_run(original, tmp_path / "copy")

    def change(rows):
        decision = next(row for row in rows if row.get("op") == "feed_piece")
        if tamper == "state-before":
            decision["state_before"] = "1" * 64
            return rows
        decision["steps"][0]["scores"][0]["adjusted"] = 2.0
        return rows

    _edit_jsonl(run / "model_records.jsonl", change)
    relist(run)
    result, meta = _score(run, f1, prompt_tokenizer, code=3)
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


# Integrity regressions below use a decoder-aware scripted backend.  Its text is
# split across real recorded token ids, so truncating IDs while keeping the
# original text is observable without re-encoding a completed string.
_DECODE_PARTS: dict[int, str] = {}
_NEXT_TEST_TOKEN = 10_000
_TEST_TEMPLATE_SHA256 = "b" * 64
_TEST_EOS_TOKEN = 9_999
_DECODE_PARTS[_TEST_EOS_TOKEN] = "<end>"
_LONG_ANSWER = (
    "This response connects the observed details into one clear explanation and preserves the "
    "important relationships for a careful reader."
)[:117]
_LONG_ABSTRACTION = (
    "This summary keeps the source observations together, states their shared pattern, and "
    "retains the details needed for later questions."
)[:133]


def _register_decoded_text(text: str, count: int) -> tuple[int, ...]:
    global _NEXT_TEST_TOKEN
    assert type(count) is int and count > 0
    quotient, remainder = divmod(len(text), count)
    parts = []
    cursor = 0
    for index in range(count):
        width = quotient + (index < remainder)
        parts.append(text[cursor:cursor + width])
        cursor += width
    assert cursor == len(text)
    token_ids = tuple(range(_NEXT_TEST_TOKEN, _NEXT_TEST_TOKEN + count))
    _NEXT_TEST_TOKEN += count + 17
    _DECODE_PARTS.update(zip(token_ids, parts, strict=True))
    return token_ids


class _DecodedPromptCounter(_PromptCounter):
    """Test tokenizer that decodes the scripted backend's token fragments."""

    def __init__(self, *, templated=False, stop_token_ids=()):
        self.templated = templated
        self.chat_template_sha256 = _TEST_TEMPLATE_SHA256 if templated else None
        self.stop_token_ids = tuple(stop_token_ids)

    def render_prompt(self, prompt: str) -> str:
        return f"<user>\n{prompt}\n</user><assistant>" if self.templated else prompt

    def count_prompt(self, prompt: str, *, chat_template: bool) -> int:
        assert chat_template is self.templated
        return len((self.render_prompt(prompt) if chat_template else prompt).split())

    def encode(self, text: str, *, template: bool) -> tuple[int, ...]:
        rendered = self.render_prompt(text) if template else text
        return tuple(range(len(rendered.split())))

    def decode(
        self, token_ids, *, skip_special_tokens=True, clean_up_tokenization_spaces=False,
    ) -> str:
        return "".join(
            _DECODE_PARTS.get(token_id, "\ufffd")
            for token_id in token_ids
            if not skip_special_tokens or token_id not in self.stop_token_ids
        )


class _DecodedNp0Scripted(_Np0Scripted):
    """Produce 40-token generations whose decoded text is exactly the raw text."""

    templated = False
    stop_ids = ()
    generation_tokens = 40

    def __init__(self, spec, meter, raw_sink=None, before_op=None, *, record=None):
        super().__init__(spec, meter, raw_sink, before_op, record=record)
        if self.templated:
            self.model_record["chat_template_sha256"] = _TEST_TEMPLATE_SHA256

    @property
    def stop_token_ids(self):
        return tuple(self.stop_ids)

    def _input_text(self, prompt: str) -> str:
        return f"<user>\n{prompt}\n</user><assistant>" if self.templated else prompt

    def count_tokens(self, prompt: str) -> int:
        return len(self._input_text(prompt).split())

    def encode(self, text: str, *, template: bool):
        value = self._input_text(text) if template else text
        return tuple(range(len(value.split())))

    def generate(self, prompt, *, max_new_tokens, retry_index=0, token_logprobs=False):
        if prompt.startswith("Summarize the common pattern"):
            text = _LONG_ABSTRACTION
        else:
            text = self._answer(prompt, retry_index)
        if text == "" and self.stop_ids:
            token_ids = (self.stop_ids[0],)
            tops = [[[token_ids[0], -0.1], [token_ids[0] + 1, -0.2]]]
            tokens_out = 1
        else:
            token_ids = _register_decoded_text(f"  {text}", self.generation_tokens)
            _DECODE_PARTS[token_ids[-1]] += "\n"
            tops = [
                [[token_id, -0.1], [token_id - 1_000, -0.2]]
                for token_id in token_ids
            ]
            tokens_out = len(token_ids)
        tokens_in = self.count_tokens(prompt)
        input_sha256 = canon.sha256_hex(self._input_text(prompt).encode("utf-8"))
        self._report(
            "generate", prompt,
            {
                "text": text,
                "token_ids": list(token_ids),
                "top_logprobs": tops,
                "retry_index": retry_index,
                "tokens_in": tokens_in,
                "input_sha256": input_sha256,
            },
            tokens_in_logical=tokens_in,
            tokens_out=tokens_out,
            n_forward=tokens_out,
            retry_index=retry_index,
        )
        return Generation(text, token_ids, tokens_in)

    def loglik(self, context, continuations):
        scores = []
        tokens_in = self.count_tokens(context)
        input_sha256 = canon.sha256_hex(self._input_text(context).encode("utf-8"))
        for continuation in continuations:
            n_tokens = len(self.encode(continuation, template=False))
            value = -1.0 * n_tokens
            self._report(
                "loglik", context,
                {
                    "ll_sum": value,
                    "n_tokens": n_tokens,
                    "continuation_sha256": canon.sha256_hex(continuation.encode("utf-8")),
                    "tokens_in": tokens_in,
                    "input_sha256": input_sha256,
                },
                tokens_in_logical=tokens_in,
                tokens_out=n_tokens,
                n_forward=1,
            )
            scores.append(Score(value, n_tokens))
        return tuple(scores)


class _TemplatedDecodedNp0Scripted(_DecodedNp0Scripted):
    templated = True


class _EosFirstDecodedNp0Scripted(_DecodedNp0Scripted):
    stop_ids = (_TEST_EOS_TOKEN,)


def _install_decoded_tokenizer(monkeypatch, *, templated=False, stop_token_ids=()):
    tokenizer = _DecodedPromptCounter(
        templated=templated, stop_token_ids=stop_token_ids,
    )
    monkeypatch.setattr(score, "_RuntimePromptTokenizer", lambda _path, _model: tokenizer)
    return tokenizer


def _score_with_installed_tokenizer(run, world, tmp_path, *, code=0):
    return _score(run, world, tmp_path / "fixture-tokenizer", code=code)


def _decoded_run(root, world, *, answers=None, backend=_DecodedNp0Scripted, adapter=TransformerAdapter):
    return Harness(
        root, world, arm="np0", rendering="doc", mode="gen", tiers=["in"],
        origin="random-init", backend=backend, adapter=adapter, answers=answers,
    ).play()


def _generation_call(run, *, target="answer", item_id="F1-q2"):
    rows = ledger.parse_metrics((run / "metrics.jsonl").read_bytes())
    if target == "abstraction":
        return next(
            row for row in rows if row["row_type"] == "call" and row["call_kind"] == "generate"
            and row["item_or_piece_id"] != item_id
        )
    return next(
        row for row in rows if row["row_type"] == "call" and row["call_kind"] == "generate"
        and row["item_or_piece_id"] == item_id
        and row["retry_index"] == (1 if target == "retry" else 0)
    )


def _change_generation_count(run, metric, count, *, add_token=False):
    def change_calls(rows):
        raw = next(row for row in rows if row["call_index"] == metric["call_index"])
        if add_token:
            final_chunk = _DECODE_PARTS[raw["token_ids"][-1]]
            assert final_chunk.endswith("\n")
            # Move the newline to the extra token so only the generation cap is violated.
            last_ids = (*_register_decoded_text(final_chunk[:-1], 1), *_register_decoded_text("\n", 1))
            raw["token_ids"][-1:] = last_ids
            raw["top_logprobs"][-1:] = [
                [[token_id, -0.1], [token_id - 1_000, -0.2]] for token_id in last_ids
            ]
        else:
            raw["token_ids"] = raw["token_ids"][:count]
            raw["top_logprobs"] = raw["top_logprobs"][:count]
        return rows

    _edit_jsonl(run / "outputs/calls.jsonl", change_calls)
    metrics = ledger.parse_metrics((run / "metrics.jsonl").read_bytes())
    updated = [
        {**row, "tokens_out": count, "n_forward": count}
        if row.get("call_index") == metric["call_index"] else row
        for row in metrics
    ]
    _write_rebound_metrics(run, updated)


@pytest.mark.parametrize(
    "target,token_count",
    [("answer", 1), ("answer", 39), ("answer", 41),
     ("abstraction", 1), ("abstraction", 39), ("abstraction", 41)],
    ids=[
        "answer-one", "answer-thirty-nine", "answer-forty-one",
        "abstraction-one", "abstraction-thirty-nine", "abstraction-forty-one",
    ],
)
def test_np0_completed_generation_text_is_reconstructed_from_recorded_ids(
    tmp_path, f1, monkeypatch, target, token_count,
):
    _install_decoded_tokenizer(monkeypatch)
    answer = _LONG_ANSWER
    assert len(answer.encode("utf-8")) == 117
    assert len(_LONG_ABSTRACTION.encode("utf-8")) == 133
    source = _decoded_run(tmp_path / "source", f1, answers={"F1-q2": answer})
    baseline, baseline_meta = _score_with_installed_tokenizer(source, f1, tmp_path)
    assert baseline["invalid_reasons"] == []
    assert baseline["ledger_match"] is True
    assert baseline_meta["ledger_checks"]["made_texts"] is True
    run = copy_run(source, tmp_path / "copy")
    metric = _generation_call(run, target=target)
    assert metric["tokens_out"] == metric["n_forward"] == 40
    _change_generation_count(run, metric, token_count, add_token=token_count == 41)
    result, meta = _score_with_installed_tokenizer(run, f1, tmp_path, code=3)
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False

    if target == "abstraction" and token_count == 41:
        short = copy_run(source, tmp_path / "short")
        _change_generation_count(short, _generation_call(short, target=target), 1)
        result, meta = _score_with_installed_tokenizer(short, f1, tmp_path, code=3)
        assert result["ledger_match"] is False
        assert meta["ledger_checks"]["made_texts"] is False


@pytest.mark.parametrize(
    "target,answers,question",
    [
        ("answer", {"F1-q2": _LONG_ANSWER}, None),
        ("retry", {"F1-q2": ("zzzzzz", _LONG_ANSWER)}, None),
        ("hold", {"F1-q2": _LONG_ANSWER}, "A distant subject has no matching source detail."),
    ],
    ids=["first-answer-cap", "format-retry-cap", "structured-hold-cap"],
)
def test_np0_answer_paths_enforce_the_generation_limit(
    tmp_path, f1, monkeypatch, target, answers, question,
):
    _install_decoded_tokenizer(monkeypatch)
    harness = Harness(
        tmp_path / "source", f1, arm="np0", rendering="doc", mode="gen", tiers=["in"],
        origin="random-init", backend=_DecodedNp0Scripted, answers=answers,
    )

    def ask(client, item_id):
        return harness.ask(client, item_id, **({"question": question} if question else {}))

    run = harness.play(ask=ask)
    baseline, baseline_meta = _score_with_installed_tokenizer(run, f1, tmp_path)
    assert baseline["invalid_reasons"] == []
    assert baseline["ledger_match"] is True
    if target == "hold":
        decisions = [json.loads(line) for line in (run / "model_records.jsonl").read_bytes().splitlines()]
        assert next(record for record in decisions if record["op"] == "ask")["route"] == "hold_clean"
    assert baseline_meta["ledger_checks"]["made_texts"] is True
    changed = copy_run(run, tmp_path / "copy")
    metric = _generation_call(changed, target="retry" if target == "retry" else "answer")
    assert metric["tokens_out"] == metric["n_forward"] == 40
    _change_generation_count(changed, metric, 41, add_token=True)
    result, meta = _score_with_installed_tokenizer(changed, f1, tmp_path, code=3)
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


def test_np0_eos_first_token_remains_a_real_completed_generation(
    tmp_path, f1, monkeypatch,
):
    _install_decoded_tokenizer(monkeypatch)
    source = _decoded_run(
        tmp_path / "source", f1,
        answers={"F1-q2": ("", _LONG_ANSWER)}, backend=_EosFirstDecodedNp0Scripted,
    )
    baseline, baseline_meta = _score_with_installed_tokenizer(source, f1, tmp_path)
    assert baseline["invalid_reasons"] == []
    assert baseline["ledger_match"] is True
    assert baseline_meta["ledger_checks"]["made_texts"] is True
    eos_call = _generation_call(source, target="answer")
    raw = next(
        json.loads(line) for line in (source / "outputs/calls.jsonl").read_bytes().splitlines()
        if json.loads(line)["call_index"] == eos_call["call_index"]
    )
    assert raw["text"] == ""
    assert raw["token_ids"] == [_TEST_EOS_TOKEN]
    assert eos_call["tokens_out"] == eos_call["n_forward"] == 1
    assert _TEST_EOS_TOKEN in json.loads((source / "manifest.json").read_bytes())["execution"]["decode"]["stop_token_ids"]
    changed = copy_run(source, tmp_path / "copy")
    retry_metric = _generation_call(changed, target="retry")
    _change_generation_count(changed, retry_metric, 1)
    result, meta = _score_with_installed_tokenizer(changed, f1, tmp_path, code=3)
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


@pytest.mark.parametrize(
    "target,mutation",
    [
        ("answer", "swapped-scores"), ("answer", "null-score"),
        ("answer", "duplicate-id"), ("answer", "tie-descending-id"),
        ("abstraction", "swapped-scores"), ("abstraction", "null-score"),
        ("abstraction", "duplicate-id"), ("abstraction", "tie-descending-id"),
    ],
    ids=[
        "answer-swapped-scores", "answer-null-score", "answer-duplicate-id", "answer-tie-descending-id",
        "abstraction-swapped-scores", "abstraction-null-score", "abstraction-duplicate-id",
        "abstraction-tie-descending-id",
    ],
)
def test_np0_completed_top_candidates_are_finite_unique_and_greedy(
    tmp_path, f1, monkeypatch, target, mutation,
):
    _install_decoded_tokenizer(monkeypatch)
    source = _decoded_run(tmp_path / "source", f1, answers={"F1-q2": _LONG_ANSWER})
    baseline, baseline_meta = _score_with_installed_tokenizer(source, f1, tmp_path)
    assert baseline["invalid_reasons"] == []
    assert baseline["ledger_match"] is True
    assert baseline_meta["ledger_checks"]["made_texts"] is True
    run = copy_run(source, tmp_path / "copy")
    metric = _generation_call(run, target=target)

    def change(rows):
        raw = next(row for row in rows if row["call_index"] == metric["call_index"])
        top = raw["top_logprobs"][0]
        assert len(top) == 2 and raw["token_ids"][0] == top[0][0]
        if mutation == "swapped-scores":
            top[0][1], top[1][1] = top[1][1], top[0][1]
        elif mutation == "null-score":
            top[0][1] = None
        elif mutation == "duplicate-id":
            top[1][0] = top[0][0]
        elif mutation == "tie-descending-id":
            assert top[0][0] > top[1][0]
            top[0][1] = top[1][1] = -0.1
        else:
            raise AssertionError(mutation)
        return rows

    _edit_jsonl(run / "outputs/calls.jsonl", change)
    relist(run)
    result, meta = _score_with_installed_tokenizer(run, f1, tmp_path, code=3)
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


@pytest.mark.parametrize(
    "target",
    ["answer", "retry", "abstraction", "loglik"],
    ids=["templated-answer", "templated-retry", "templated-abstraction", "templated-loglik"],
)
def test_np0_templated_input_sha256_matches_reconstructed_backend_input(
    tmp_path, f1, monkeypatch, target,
):
    _install_decoded_tokenizer(monkeypatch, templated=True)
    source = _decoded_run(
        tmp_path / "source", f1,
        answers={"F1-q2": ("zzzzzz", _LONG_ANSWER)},
        backend=_TemplatedDecodedNp0Scripted,
    )
    baseline, baseline_meta = _score_with_installed_tokenizer(source, f1, tmp_path)
    assert baseline["invalid_reasons"] == []
    assert baseline["ledger_match"] is True
    assert baseline_meta["ledger_checks"]["made_texts"] is True
    rows = ledger.parse_metrics((source / "metrics.jsonl").read_bytes())
    if target == "loglik":
        metric = next(row for row in rows if row["row_type"] == "call" and row["call_kind"] == "loglik")
    else:
        metric = _generation_call(source, target=target)
    raw = next(
        json.loads(line) for line in (source / "outputs/calls.jsonl").read_bytes().splitlines()
        if json.loads(line)["call_index"] == metric["call_index"]
    )
    assert raw["input_sha256"] != raw["prompt_sha256"]
    assert json.loads((source / "manifest.json").read_bytes())["model"]["chat_template_sha256"] == _TEST_TEMPLATE_SHA256
    run = copy_run(source, tmp_path / "copy")

    def change(rows):
        call = next(row for row in rows if row["call_index"] == metric["call_index"])
        call["input_sha256"] = "e" * 64
        return rows

    _edit_jsonl(run / "outputs/calls.jsonl", change)
    relist(run)
    result, meta = _score_with_installed_tokenizer(run, f1, tmp_path, code=3)
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


def test_np0_loglik_forward_count_is_one_for_each_candidate(
    tmp_path, f1, monkeypatch,
):
    _install_decoded_tokenizer(monkeypatch)
    source = _decoded_run(tmp_path / "source", f1, answers={"F1-q2": _LONG_ANSWER})
    baseline, baseline_meta = _score_with_installed_tokenizer(source, f1, tmp_path)
    assert baseline["invalid_reasons"] == []
    assert baseline["ledger_match"] is True
    assert baseline_meta["ledger_checks"]["made_texts"] is True
    run = copy_run(source, tmp_path / "copy")
    metric = next(
        row for row in ledger.parse_metrics((run / "metrics.jsonl").read_bytes())
        if row["row_type"] == "call" and row["call_kind"] == "loglik"
    )
    assert metric["n_forward"] == 1
    rows = ledger.parse_metrics((run / "metrics.jsonl").read_bytes())
    changed = [
        {**row, "n_forward": 2} if row.get("call_index") == metric["call_index"] else row
        for row in rows
    ]
    _write_rebound_metrics(run, changed)
    result, meta = _score_with_installed_tokenizer(run, f1, tmp_path, code=3)
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


def _inject_probe_call(run):
    rows = ledger.parse_metrics((run / "metrics.jsonl").read_bytes())
    task_call = next(row for row in rows if row["row_type"] == "call" and row["segment"] == "task")
    call_index = max(row["call_index"] for row in rows if row["row_type"] == "call") + 1
    probe_metric = {
        **task_call,
        "call_index": call_index,
        "probe": True,
    }
    del probe_metric["ask_index"]
    segment_position = next(
        index for index, row in enumerate(rows)
        if row["row_type"] == "segment" and row["segment"] == "task"
    )
    rows.insert(segment_position, probe_metric)
    calls_path = run / "outputs/calls.jsonl"

    def copy_call(calls):
        original = next(row for row in calls if row["call_index"] == task_call["call_index"])
        return [*calls, {**original, "call_index": call_index}]

    _edit_jsonl(calls_path, copy_call)
    _write_rebound_metrics(run, rows)


def test_np0_rejects_metered_probe_without_np0_probe_capability(
    tmp_path, f1, monkeypatch,
):
    _install_decoded_tokenizer(monkeypatch)
    harness = Harness(
        tmp_path / "source", f1, arm="np0", rendering="doc", mode="gen", tiers=["in"],
        origin="random-init", backend=_DecodedNp0Scripted,
    )
    (item_id,) = harness.asked_in("in")

    def try_unsupported_probe(client):
        response = client.send(
            "fork_probe", {"questions": [harness.questions[item_id].to_record()], "mode": "gen"},
        )
        assert response.error is not None
        assert response.error.code == "UNSUPPORTED_OP"

    source = harness.play(after=try_unsupported_probe)
    baseline, baseline_meta = _score_with_installed_tokenizer(source, f1, tmp_path)
    assert baseline["invalid_reasons"] == []
    assert baseline["ledger_match"] is True
    assert baseline_meta["ledger_checks"]["made_texts"] is True
    run = copy_run(source, tmp_path / "copy")
    _inject_probe_call(run)
    result, meta = _score_with_installed_tokenizer(run, f1, tmp_path, code=3)
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


# Independent regression tests for suspend identity, checkpoint identity, state spans,
# restored counts, and stale made references with an unknown external state.


def _suspend_reusing_save_run(root, world):
    harness = _np0_harness(root, world, tiers=("in",))
    suspended_arguments = {
        **harness.arguments,
        "config": replace(harness.arguments["config"], on_shutdown="suspend"),
    }
    with doubles.running(**suspended_arguments) as client:
        client.ok("session_start", harness.payload)
        harness.feed(client, "in")
        client.ok("save", {"snapshot": "user-state"})
        client.ok("shutdown")
    with doubles.running(**harness.arguments) as client:
        client.ok("session_start", harness.payload)
        client.ok("restore")
        client.ok("end_feed")
        for item_id in harness.asked_in("in"):
            response = harness.ask(client, item_id)
            assert response.error is None
        client.ok("shutdown")
    harness.write_carried()
    return harness.run


def _rebind_suspend_prefix(run):
    path = run / "events.jsonl"
    rows = [json.loads(line) for line in path.read_bytes().splitlines()]
    suspend_index = next(i for i, row in enumerate(rows) if row.get("event") == "suspend")
    prefix = b"".join(canon.json_bytes(row) + b"\n" for row in rows[:suspend_index])
    rows[suspend_index]["events_sha256"] = canon.sha256_hex(prefix)
    path.write_bytes(b"".join(canon.json_bytes(row) + b"\n" for row in rows))
    relist(run)


@pytest.mark.parametrize(
    "mutation",
    ["delete-save", "rename-save", "change-save-bundle", "change-resume-bundle"],
    ids=["missing-prior-save", "wrong-save-name", "wrong-save-bundle", "resume-bundle-mismatch"],
)
def test_np0_suspend_resume_requires_one_saved_identity(
    tmp_path, f1, prompt_tokenizer, mutation,
):
    source = _suspend_reusing_save_run(tmp_path / mutation, f1)
    baseline, baseline_meta = _score(source, f1, prompt_tokenizer)
    assert baseline["invalid_reasons"] == []
    assert baseline["ledger_match"] is True
    assert baseline_meta["ledger_checks"]["made_texts"] is True
    assert baseline_meta["question_match"] is True
    events = [json.loads(line) for line in (source / "events.jsonl").read_bytes().splitlines()]
    resumes = [row for row in events if row.get("event") == "resume"]
    restores = [row for row in events if row.get("event") == "restore"]
    assert len(resumes) == len(restores) == 1
    assert events.index(restores[0]) == events.index(resumes[0]) + 1
    assert restores[0]["segment"] == "prep"
    run = copy_run(source, tmp_path / "copy")

    def change(rows):
        saves = [row for row in rows if row.get("event") == "save"]
        assert len(saves) == 1
        if mutation == "delete-save":
            rows.remove(saves[0])
        elif mutation == "rename-save":
            saves[0]["snapshot"] = "renamed-state"
        elif mutation == "change-save-bundle":
            saves[0]["bundle_sha256"] = "f" * 64
        else:
            resume = next(row for row in rows if row.get("event") == "resume")
            resume["bundle_sha256"] = "f" * 64
        return rows

    _edit_jsonl(run / "events.jsonl", change)
    if mutation != "change-resume-bundle":
        _rebind_suspend_prefix(run)
    else:
        relist(run)
    result, meta = _score(run, f1, prompt_tokenizer, code=3)
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


def _same_empty_state_distinct_manifests_run(root, world):
    harness = _np0_harness(root, world, tiers=("in",))
    with doubles.running(**harness.arguments) as client:
        client.ok("session_start", harness.payload)
        client.ok("save", {"snapshot": "empty-a"})
        client.ok("save", {"snapshot": "empty-b"})
        client.ok("restore", {"snapshot": "empty-a"})
        client.ok("restore", {"snapshot": "empty-b"})
        harness.feed(client, "in")
        for item_id in harness.asked_in("in"):
            harness.ask(client, item_id)
        client.ok("shutdown")
    harness.write_carried()
    return harness.run


def _conflicting_bundle_run(root, world):
    harness = _np0_harness(root, world, tiers=("in",))
    piece = harness.stream[0]
    with doubles.running(**harness.arguments) as client:
        client.ok("session_start", harness.payload)
        client.ok("save", {"snapshot": "empty-state"})
        client.ok("experience_add", {"pieces": [_piece_row(harness, piece)]})
        client.ok("save", {"snapshot": "fed-state"})
        client.ok("end_feed")
        for item_id in harness.asked_in("in"):
            harness.ask(client, item_id)
        client.ok("shutdown")
    harness.write_carried()
    return harness.run


def test_np0_one_bundle_hash_cannot_name_different_states(tmp_path, f1, prompt_tokenizer):
    same_state_run = _same_empty_state_distinct_manifests_run(tmp_path / "same-state", f1)
    same_state, same_state_meta = _score(same_state_run, f1, prompt_tokenizer)
    assert same_state["invalid_reasons"] == []
    assert same_state["ledger_match"] is True
    assert same_state_meta["question_match"] is True
    same_state_events = [
        json.loads(line) for line in (same_state_run / "events.jsonl").read_bytes().splitlines()
    ]
    same_state_saves = [row for row in same_state_events if row.get("event") == "save"]
    assert [row["snapshot"] for row in same_state_saves] == ["empty-a", "empty-b"]
    assert same_state_saves[0]["state_digest"] == same_state_saves[1]["state_digest"]
    assert same_state_saves[0]["state_bytes"] == same_state_saves[1]["state_bytes"]
    assert same_state_saves[0]["bundle_sha256"] != same_state_saves[1]["bundle_sha256"]

    source = _conflicting_bundle_run(tmp_path / "different-states", f1)
    baseline, baseline_meta = _score(source, f1, prompt_tokenizer)
    assert baseline["invalid_reasons"] == []
    assert baseline["ledger_match"] is True
    assert baseline_meta["ledger_checks"]["made_texts"] is True
    run = copy_run(source, tmp_path / "copy")

    def reuse_empty_bundle_hash(rows):
        empty = next(
            row for row in rows
            if row.get("event") == "save" and row.get("snapshot") == "empty-state"
        )
        fed = next(
            row for row in rows
            if row.get("event") == "save" and row.get("snapshot") == "fed-state"
        )
        assert (empty["state_digest"], empty["state_bytes"]) != (
            fed["state_digest"], fed["state_bytes"],
        )
        fed["bundle_sha256"] = empty["bundle_sha256"]
        return rows

    _edit_jsonl(run / "events.jsonl", reuse_empty_bundle_hash)
    relist(run)
    result, meta = _score(run, f1, prompt_tokenizer, code=3)
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


def _piece_row(harness, piece):
    return {
        "kind": harness.rendering,
        "text": piece.text,
        "session": piece.session,
        "seq": piece.seq,
        "piece_id": piece.piece_id,
    }


def _rebuild_span_run(root, world):
    harness = _np0_harness(root, world, tiers=("near",))
    first_piece, second_piece = harness.stream[:2]
    old_root = root_id(first_piece.piece_id, first_piece.text)
    with doubles.running(**harness.arguments) as client:
        client.ok("session_start", harness.payload)
        client.ok("experience_add", {"pieces": [_piece_row(harness, first_piece)]})
        client.ok("source_replace", {
            "root_id": old_root,
            "text": "A replacement source fragment for the span test.",
            "reopen": True,
        })
        client.ok("experience_add", {"pieces": [_piece_row(harness, second_piece)]})
        client.ok("end_feed")
        for item_id in harness.asked_in("near"):
            harness.ask(client, item_id)
        client.ok("shutdown")
    harness.write_carried()
    return harness.run


def _move_boundary_row_inside_next_piece(run, event_name):
    rows = [json.loads(line) for line in (run / "metrics.jsonl").read_bytes().splitlines()]
    events = [json.loads(line) for line in (run / "events.jsonl").read_bytes().splitlines()]
    boundary_event = next(row for row in events if row.get("event") == event_name)
    boundary_rows = []
    for row in rows:
        if (
            row.get("row_type") != "state" or row.get("segment") != "feed"
            or row.get("input_index") is not None
            or row.get("state_bytes") != boundary_event["state_bytes"]
        ):
            continue
        key = row["clock_id"], row["segment_seq"]
        position = rows.index(row)
        if any(
            later.get("row_type") == "state" and later.get("input_index") is not None
            and (later["clock_id"], later["segment_seq"]) == key
            for later in rows[position + 1:]
        ):
            boundary_rows.append(row)
    assert boundary_rows
    boundary = boundary_rows[0]
    boundary_position = rows.index(boundary)
    key = boundary["clock_id"], boundary["segment_seq"]
    input_rows = [
        row for row in rows[boundary_position + 1:]
        if row.get("row_type") == "state" and row.get("input_index") is not None
        and (row["clock_id"], row["segment_seq"]) == key
    ]
    assert input_rows
    target_input = input_rows[0]
    target_position = rows.index(target_input)
    calls = [
        row for row in rows[boundary_position + 1:target_position]
        if row.get("row_type") == "call" and (row["clock_id"], row["segment_seq"]) == key
    ]
    assert calls
    rows.remove(boundary)
    rows.insert(rows.index(calls[0]) + 1, boundary)
    _write_rebound_metrics(run, rows)


@pytest.mark.parametrize(
    "kind", ["restore", "rebuild"], ids=["restore-state-crosses-input", "rebuild-state-crosses-input"],
)
def test_np0_input_call_span_cannot_cross_state_boundary(
    tmp_path, f1, prompt_tokenizer, kind,
):
    if kind == "restore":
        source = _same_generated_identity_after_restore_run(tmp_path / "restore-span", f1)
    else:
        source = _rebuild_span_run(tmp_path / "rebuild-span", f1)
    baseline, baseline_meta = _score(source, f1, prompt_tokenizer)
    assert baseline["invalid_reasons"] == []
    assert baseline["ledger_match"] is True
    assert baseline_meta["ledger_checks"]["made_texts"] is True
    run = copy_run(source, tmp_path / "copy")
    _move_boundary_row_inside_next_piece(run, kind)
    result, meta = _score(run, f1, prompt_tokenizer, code=3)
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


@pytest.mark.parametrize(
    "phase,bad_count",
    [("ordinary", 0), ("ordinary", 77), ("resume", 0), ("resume", 77)],
    ids=["ordinary-zero", "ordinary-oversized", "resume-zero", "resume-oversized"],
)
def test_np0_restore_count_matches_known_reconstructed_state(
    tmp_path, f1, prompt_tokenizer, phase, bad_count,
):
    if phase == "ordinary":
        source = _save_restore_same_feed_run(tmp_path / "ordinary-count", f1)
        snapshot = "fed-state"
    else:
        source = _suspend_reusing_save_run(tmp_path / "resume-count", f1)
        snapshot = "user-state"
    baseline, baseline_meta = _score(source, f1, prompt_tokenizer)
    assert baseline["invalid_reasons"] == []
    assert baseline["ledger_match"] is True
    assert baseline_meta["ledger_checks"]["made_texts"] is True
    run = copy_run(source, tmp_path / "copy")

    def change_count(rows):
        restore = next(
            row for row in rows
            if row.get("event") == "restore" and row.get("snapshot") == snapshot
        )
        restore["count"] = bad_count
        return rows

    _edit_jsonl(run / "events.jsonl", change_count)
    relist(run)
    result, meta = _score(run, f1, prompt_tokenizer, code=3)
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


def _external_replace_repeated_made_run(root, world):
    harness = _np0_harness(root, world, tiers=("in", "near"))
    target = "F1-q2"
    assert target in harness.asked_in("near")
    first_near_piece = harness.stream[harness.cuts["in"]["pieces"]]
    old_root = root_id(first_near_piece.piece_id, first_near_piece.text)
    with doubles.running(**harness.arguments) as client:
        client.ok("session_start", harness.payload)
        harness.feed(client, "in")
        for item_id in harness.asked_in("in"):
            harness.ask(client, item_id)
        harness.feed(client, "near")
        harness.ask(client, target)
        client.ok("source_replace", {
            "root_id": old_root,
            "text": "A replacement source unavailable in the evaluation world.",
            "reopen": True,
        })
        client.ok("end_feed")
        harness.ask(client, target)
        for item_id in harness.asked_in("near"):
            if item_id != target:
                harness.ask(client, item_id)
        client.ok("shutdown")
    harness.write_carried()
    return harness.run


def test_np0_unknown_external_state_still_rejects_stale_made_reference(
    tmp_path, f1, prompt_tokenizer,
):
    source = _external_replace_repeated_made_run(tmp_path / "unknown-made", f1)
    baseline, baseline_meta = _score(source, f1, prompt_tokenizer)
    assert baseline["invalid_reasons"] == []
    assert baseline["ledger_match"] is True
    assert baseline_meta["ledger_checks"]["made_texts"] is True
    assert baseline_meta["stream_match"] is False
    assert baseline_meta["question_match"] is None
    assert baseline_meta["question_difference"] is None

    run = copy_run(source, tmp_path / "copy")

    def point_context_to_previous_publication(rows):
        made_rows = [row for row in rows if row.get("kind") == "made"]
        groups = {}
        for row in made_rows:
            identity = row["text_sha256"], tuple(row["root_ids"])
            groups.setdefault(identity, []).append(row)
        context = next(
            row for row in rows
            if row.get("kind") == "context" and row.get("item_id") == "F1-q2"
            and row.get("tier") == "near" and row.get("ask_index") == 2
        )
        used = {part["made"] for part in context["parts"] if "made" in part}
        repeated = next(
            publications for publications in groups.values()
            if len(publications) >= 2 and publications[-1]["index"] in used
        )
        latest, previous = repeated[-1]["index"], repeated[-2]["index"]
        for part in context["parts"]:
            if part.get("made") == latest:
                part["made"] = previous
        assert any(part.get("made") == previous for part in context["parts"])
        return rows

    _edit_jsonl(run / "outputs/derived.jsonl", point_context_to_previous_publication)
    relist(run)
    result, meta = _score(run, f1, prompt_tokenizer)
    assert result["invalid_reasons"] == []
    assert result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True
    assert meta["stream_match"] is False
    assert meta["question_match"] is False
    assert meta["question_difference"]["kind"] == "context"
    assert meta["evidence_eligible"] is False


def test_np0_one_bundle_hash_cannot_name_distinct_snapshots(tmp_path, f1, prompt_tokenizer):
    source = _same_empty_state_distinct_manifests_run(tmp_path / "distinct-snapshots", f1)
    baseline, baseline_meta = _score(source, f1, prompt_tokenizer)
    assert baseline["invalid_reasons"] == []
    assert baseline["ledger_match"] is True
    assert baseline_meta["question_match"] is True
    run = copy_run(source, tmp_path / "copy")

    def reuse_first_snapshot_hash(rows):
        first_save = next(
            row for row in rows
            if row.get("event") == "save" and row.get("snapshot") == "empty-a"
        )
        second_save = next(
            row for row in rows
            if row.get("event") == "save" and row.get("snapshot") == "empty-b"
        )
        second_restore = next(
            row for row in rows
            if row.get("event") == "restore" and row.get("snapshot") == "empty-b"
        )
        assert (first_save["state_digest"], first_save["state_bytes"]) == (
            second_save["state_digest"], second_save["state_bytes"],
        )
        assert first_save["bundle_sha256"] != second_save["bundle_sha256"]
        second_save["bundle_sha256"] = first_save["bundle_sha256"]
        second_restore["bundle_sha256"] = first_save["bundle_sha256"]
        return rows

    _edit_jsonl(run / "events.jsonl", reuse_first_snapshot_hash)
    relist(run)
    result, meta = _score(run, f1, prompt_tokenizer, code=3)
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


# Attempt-partition tests use a character decoder so scripted output IDs can
# be checked exactly without relying on a model tokenizer.
class _AttemptDecodeTokenizer:
    sha256 = doubles.HASH
    chat_template_sha256 = None

    def count_prompt(self, prompt, *, chat_template):
        assert chat_template is False
        return len(prompt.split())

    def encode(self, text, *, template):
        assert template is False
        return tuple(range(len(text.split())))

    def decode(self, token_ids):
        eos = doubles.TOKENS_OUT - 1
        return "".join(chr(token) for token in token_ids if token != eos)


def _use_attempt_tokenizer(monkeypatch):
    monkeypatch.setattr(
        score, "_RuntimePromptTokenizer", lambda _path, _model: _AttemptDecodeTokenizer(),
    )


class _AttemptQuestionBackend(_Np0Scripted):
    """One-token-per-forward generation with explicit failed-attempt shapes."""

    fail_after_prefix_attempts = ()
    fail_before_call_attempts = ()
    nonfinite_attempts = ()
    empty_attempts = ()
    fail_retry = False

    def __init__(self, spec, meter, raw_sink=None, before_op=None, *, record=None):
        super().__init__(spec, meter, raw_sink, before_op, record=record)
        self.question_calls = {}

    @staticmethod
    def _question_for_prompt(prompt, answers):
        return next(
            (question for question in answers if f"Question: {question}\n" in prompt), None,
        )

    def _emit_generation(self, prompt, text, token_ids, *, retry_index, n_forward, nonfinite=False):
        tokens_in = self.count_tokens(prompt)
        top_logprobs = []
        for position, token in enumerate(token_ids):
            top = []
            for rank in range(5):
                score_value = -0.1 * rank
                if nonfinite and position == 0 and rank == 1:
                    nonfinite_value = float("nan")
                    score_value = None if nonfinite_value != nonfinite_value else nonfinite_value
                top.append([token + rank, score_value])
            top_logprobs.append(top)
        self._report(
            "generate", prompt,
            {
                "text": text,
                "token_ids": list(token_ids),
                "top_logprobs": top_logprobs,
                "retry_index": retry_index,
                "tokens_in": tokens_in,
            },
            tokens_in_logical=tokens_in,
            tokens_out=len(token_ids),
            n_forward=n_forward,
            retry_index=retry_index,
        )

    def generate(self, prompt, *, max_new_tokens, retry_index=0, token_logprobs=False):
        question = self._question_for_prompt(prompt, self.answers)
        attempt = None
        if question is not None:
            attempt = self.question_calls.get(question, 0) + 1
            self.question_calls[question] = attempt
            if attempt in self.fail_before_call_attempts:
                raise RuntimeError("scripted failure before the first model call")

        text = self._answer(prompt, retry_index)
        if question is not None and attempt in self.empty_attempts:
            text = ""
        eos = doubles.TOKENS_OUT - 1

        if question is not None and self.fail_retry and retry_index == 1:
            text = self._answer(prompt, retry_index)
            partial_text = text[:3]
            partial_ids = tuple(ord(char) for char in partial_text)
            self._emit_generation(
                prompt, partial_text, partial_ids, retry_index=retry_index, n_forward=4,
            )
            raise RuntimeError("scripted retry interrupted on its fourth forward")

        if question is not None and attempt in self.fail_after_prefix_attempts:
            partial_text = text[:3]
            partial_ids = tuple(ord(char) for char in partial_text)
            self._emit_generation(
                prompt, partial_text, partial_ids, retry_index=retry_index, n_forward=4,
            )
            raise RuntimeError("scripted question interrupted on its fourth forward")

        if question is not None and attempt in self.nonfinite_attempts:
            text = text[:max_new_tokens]
            token_ids = tuple(ord(char) for char in text)
            self._emit_generation(
                prompt, text, token_ids, retry_index=retry_index,
                n_forward=len(token_ids), nonfinite=True,
            )
            from fcl.contracts.errors import INTERNAL
            raise ContractError(INTERNAL, "the model produced a log-probability that is not finite")

        text = text[:max_new_tokens]
        token_ids = tuple(ord(char) for char in text)
        n_forward = len(token_ids)
        if len(text) < max_new_tokens:
            token_ids = (*token_ids, eos)
            n_forward += 1
        if not token_ids:
            token_ids, n_forward = (eos,), 1
        self._emit_generation(
            prompt, text, token_ids, retry_index=retry_index, n_forward=n_forward,
        )
        return Generation(text, token_ids, self.count_tokens(prompt))


def _attempt_backend(
    *, fail_after_prefix_attempts=(), fail_before_call_attempts=(), nonfinite_attempts=(),
    empty_attempts=(), fail_retry=False,
):
    return type(
        "_AttemptBackend",
        (_AttemptQuestionBackend,),
        {
            "fail_after_prefix_attempts": tuple(fail_after_prefix_attempts),
            "fail_before_call_attempts": tuple(fail_before_call_attempts),
            "nonfinite_attempts": tuple(nonfinite_attempts),
            "empty_attempts": tuple(empty_attempts),
            "fail_retry": fail_retry,
        },
    )


def _set_attempt_answer(harness, item_id, answer):
    opener = harness.arguments["open_backend"]
    answers = dict(opener.answers)
    answers[harness.questions[item_id].question] = answer
    opener.answers = answers


@pytest.mark.parametrize(
    "pattern,fail_attempts,successful_attempts",
    [
        ("FS", (1,), (2,)),
        ("SFS", (2,), (1, 3)),
        ("SFF", (2, 3), (1,)),
    ],
    ids=["FS", "SFS", "SFF"],
)
def test_np0_failed_question_attempts_keep_their_own_call_ranges(
    tmp_path, f1, prompt_tokenizer, monkeypatch, pattern, fail_attempts, successful_attempts,
):
    _use_attempt_tokenizer(monkeypatch)
    harness = _np0_harness(
        tmp_path / pattern, f1, backend=_attempt_backend(fail_after_prefix_attempts=fail_attempts),
    )
    (item_id,) = harness.asked_in("in")
    _set_attempt_answer(harness, item_id, "A" * 40)

    def ask_pattern(client, asked_item):
        outcomes = [harness.ask(client, asked_item) for _ in pattern]
        assert [index for index, result in enumerate(outcomes, 1) if result.error is None] == list(
            successful_attempts
        )

    run = harness.play(ask=ask_pattern)
    done = json.loads((run / records.DONE_NAME).read_bytes())
    assert done["status"] == "OK"
    result, meta = _score(run, f1, prompt_tokenizer)
    assert result["invalid_reasons"] == []
    assert result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True
    assert meta["question_match"] is False
    assert meta["question_difference"]["kind"] == "ask-failed"

    rows = ledger.parse_metrics((run / "metrics.jsonl").read_bytes())
    question_calls = [
        row for row in rows if row["row_type"] == "call" and row["segment"] == "task"
        and row["item_or_piece_id"] == item_id
    ]
    assert {row["ask_index"] for row in question_calls} == set(range(1, len(pattern) + 1))
    for row in question_calls:
        if row["ask_index"] in fail_attempts:
            assert row["tokens_out"] == 3 and row["n_forward"] == 4
        else:
            assert row["tokens_out"] == 40 and row["n_forward"] == 40
    derived = [
        json.loads(line) for line in (run / "outputs/derived.jsonl").read_bytes().splitlines()
    ]
    contexts = [row for row in derived if row.get("kind") == "context" and row.get("item_id") == item_id]
    assert sorted(row["ask_index"] for row in contexts) == list(successful_attempts)


def test_np0_failed_question_without_a_call_does_not_shift_reask(
    tmp_path, f1, prompt_tokenizer, monkeypatch,
):
    _use_attempt_tokenizer(monkeypatch)
    harness = _np0_harness(
        tmp_path / "no-call-first", f1,
        backend=_attempt_backend(fail_before_call_attempts=(1,)),
    )
    (item_id,) = harness.asked_in("in")
    _set_attempt_answer(harness, item_id, "A" * 40)

    def ask_twice(client, asked_item):
        failed = harness.ask(client, asked_item)
        succeeded = harness.ask(client, asked_item)
        assert failed.error is not None
        assert succeeded.error is None

    run = harness.play(ask=ask_twice)
    done = json.loads((run / records.DONE_NAME).read_bytes())
    assert done["status"] == "OK"
    result, meta = _score(run, f1, prompt_tokenizer)
    assert result["invalid_reasons"] == []
    assert result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True
    assert meta["question_match"] is False
    assert meta["question_difference"]["kind"] == "ask-failed"
    rows = ledger.parse_metrics((run / "metrics.jsonl").read_bytes())
    task_calls = [
        row for row in rows if row["row_type"] == "call" and row["segment"] == "task"
        and row["item_or_piece_id"] == item_id
    ]
    assert task_calls and {row["ask_index"] for row in task_calls} == {2}
    derived = [
        json.loads(line) for line in (run / "outputs/derived.jsonl").read_bytes().splitlines()
    ]
    assert [row["ask_index"] for row in derived
            if row.get("kind") == "context" and row.get("item_id") == item_id] == [2]


@pytest.mark.parametrize(
    "mutation",
    [("forward", 2), ("forward", 5), ("prior-null", None)],
    ids=["too-small", "too-large", "prior-null"],
)
def test_np0_partial_retry_forward_count_is_bounded(
    tmp_path, f1, prompt_tokenizer, monkeypatch, mutation,
):
    _use_attempt_tokenizer(monkeypatch)
    mutation_kind, wrong_forward_count = mutation

    # A nonfinite backend result after one successful answer remains a valid
    # DONE run, and preserves the failed attempt's null top score.
    nonfinite_harness = _np0_harness(
        tmp_path / f"nonfinite-positive-{mutation_kind}-{wrong_forward_count}", f1,
        backend=_attempt_backend(nonfinite_attempts=(2,)),
    )
    (nonfinite_item,) = nonfinite_harness.asked_in("in")
    _set_attempt_answer(nonfinite_harness, nonfinite_item, "A" * 40)

    def success_then_nonfinite_failure(client, asked_item):
        first = nonfinite_harness.ask(client, asked_item)
        second = nonfinite_harness.ask(client, asked_item)
        assert first.error is None
        assert second.error is not None

    nonfinite_run = nonfinite_harness.play(ask=success_then_nonfinite_failure)
    nonfinite_result, nonfinite_meta = _score(nonfinite_run, f1, prompt_tokenizer)
    assert nonfinite_result["invalid_reasons"] == []
    assert nonfinite_result["ledger_match"] is True
    assert nonfinite_meta["ledger_checks"]["made_texts"] is True
    assert nonfinite_meta["question_difference"]["kind"] == "ask-failed"
    nonfinite_raw = [
        json.loads(line) for line in (nonfinite_run / "outputs/calls.jsonl").read_bytes().splitlines()
    ]
    assert any(
        pair[1] is None for raw in nonfinite_raw for top in raw.get("top_logprobs", [])
        for pair in top
    )

    harness = _np0_harness(
        tmp_path / f"partial-retry-{mutation_kind}-{wrong_forward_count}", f1,
        backend=_attempt_backend(empty_attempts=(2,), fail_retry=True),
    )
    (item_id,) = harness.asked_in("in")
    _set_attempt_answer(harness, item_id, "A" * 40)

    def success_then_failed_retry(client, asked_item):
        first = harness.ask(client, asked_item)
        second = harness.ask(client, asked_item)
        assert first.error is None
        assert second.error is not None

    source = harness.play(ask=success_then_failed_retry)
    baseline_result, baseline_meta = _score(source, f1, prompt_tokenizer)
    assert baseline_result["invalid_reasons"] == []
    assert baseline_result["ledger_match"] is True
    assert baseline_meta["ledger_checks"]["made_texts"] is True
    assert baseline_meta["question_difference"]["kind"] == "ask-failed"
    rows = ledger.parse_metrics((source / "metrics.jsonl").read_bytes())
    failed_attempt = [
        row for row in rows if row["row_type"] == "call" and row["segment"] == "task"
        and row["item_or_piece_id"] == item_id and row["ask_index"] == 2
    ]
    assert [row["retry_index"] for row in failed_attempt] == [0, 1]
    partial_call = next(row for row in failed_attempt if row["retry_index"] == 1)
    assert partial_call["tokens_out"] == 3 and partial_call["n_forward"] == 4

    run = copy_run(source, tmp_path / f"tampered-{mutation_kind}-{wrong_forward_count}")
    if mutation_kind == "forward":
        changed_rows = [
            {**row, "n_forward": wrong_forward_count}
            if row.get("call_index") == partial_call["call_index"] else row
            for row in ledger.parse_metrics((run / "metrics.jsonl").read_bytes())
        ]
        _write_rebound_metrics(run, changed_rows)
    else:
        complete_call = next(row for row in failed_attempt if row["retry_index"] == 0)

        def make_completed_top_nonfinite(raw_rows):
            raw = next(row for row in raw_rows if row["call_index"] == complete_call["call_index"])
            raw["top_logprobs"][0][0][1] = None
            return raw_rows

        _edit_jsonl(run / "outputs/calls.jsonl", make_completed_top_nonfinite)
        relist(run)
    result, meta = _score(run, f1, prompt_tokenizer, code=3)
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


class _FailChangedSourceAbstractionBackend(_AttemptQuestionBackend):
    replacement_text = "A changed source fragment."

    def generate(self, prompt, *, max_new_tokens, retry_index=0, token_logprobs=False):
        if self.replacement_text in prompt:
            partial_text = "rep"
            partial_ids = tuple(ord(char) for char in partial_text)
            self._emit_generation(
                prompt, partial_text, partial_ids, retry_index=retry_index, n_forward=4,
            )
            from fcl.contracts.errors import INTERNAL
            raise ContractError(INTERNAL, "scripted replacement abstraction failed")
        return super().generate(
            prompt, max_new_tokens=max_new_tokens, retry_index=retry_index,
            token_logprobs=token_logprobs,
        )


def test_np0_source_replace_failure_marker_must_match_its_feed_segment(
    tmp_path, f1, prompt_tokenizer, monkeypatch,
):
    _use_attempt_tokenizer(monkeypatch)
    harness = _np0_harness(
        tmp_path / "replace-marker", f1, backend=_FailChangedSourceAbstractionBackend,
    )
    (item_id,) = harness.asked_in("in")
    _set_attempt_answer(harness, item_id, "A" * 40)
    first_piece = harness.stream[0]
    old_root = root_id(first_piece.piece_id, first_piece.text)
    replacement_text = _FailChangedSourceAbstractionBackend.replacement_text

    def replace_source(client):
        response = client.send("source_replace", {
            "root_id": old_root, "text": replacement_text, "reopen": True,
        })
        assert response.error is not None

    run = harness.play(after=replace_source)
    baseline_result, baseline_meta = _score(run, f1, prompt_tokenizer, code=3)
    assert baseline_meta["ledger_checks"]["made_texts"] is True

    run_object = integrity.open_run(run)
    found = integrity.read_records(run_object, ended=True)
    intervals = integrity._np0_segment_intervals(found)
    feed_intervals = [entry for entry in intervals if entry[1]["segment"] == "feed"]
    assert len(feed_intervals) >= 2
    earlier_key, earlier_row, earlier_open, earlier_close, _, _ = feed_intervals[0]
    failure_index = next(
        index for index, event in enumerate(found.events)
        if event.get("event") == "group-failed" and "replace_source" in event.get("reason", "")
    )
    event_segments = integrity._np0_event_segment_map(found, intervals)
    assert event_segments[failure_index][0] != earlier_key

    events = [
        json.loads(line) for line in (run / "events.jsonl").read_bytes().splitlines()
    ]
    failure_event = events.pop(failure_index)
    close_index = next(
        index for index in range(earlier_open + 1, len(events))
        if events[index].get("event") == "segment-close"
        and events[index].get("segment") == "feed" and events[index].get("tier") == earlier_row["tier"]
    )
    events.insert(close_index, failure_event)
    _edit_jsonl(run / "events.jsonl", lambda _rows: events)
    relist(run)
    result, meta = _score(run, f1, prompt_tokenizer, code=3)
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


# Regressions from the independent integrity audit. Keep these cases selected by `-k np0_red_`.
def _score_without_exit_assertion(run, world, tokenizer):
    """Read score artifacts even when the expected regression should change the exit code."""
    parser = argparse.ArgumentParser()
    score.add_arguments(parser)
    options = parser.parse_args([
        "--run-dir", str(run), "--oracle-dir", str(world / "oracle"), "--mode", "gen",
        "--tokenizer", str(tokenizer),
    ])
    exit_code = score.command(options, os.environ)
    result = scoring.read_result(run / scoring.RESULT_FILE)
    meta = json.loads((run / score.SCORE_META_FILE).read_bytes())
    return exit_code, result, meta


@pytest.fixture(scope="module")
def _np0_red_real_cpu_model(tmp_path_factory):
    """A local CPU model with a tokenizer whose vocabulary matches the model output head."""
    from transformers import AutoTokenizer
    from tests.p0 import tiny_model

    root = tmp_path_factory.mktemp("np0-red-real-cpu")
    tokenizer_dir = tiny_model.build_tiny_tokenizer(
        tiny_model.default_corpus()[:400], root / "tokenizer", 700,
    )
    model_dir = tiny_model.build_tiny_model(tokenizer_dir, root / "model", 41)
    tokenizer = AutoTokenizer.from_pretrained(model_dir, local_files_only=True)
    config = json.loads((model_dir / "config.json").read_bytes())
    assert len(tokenizer) == config["vocab_size"]
    assert len(tokenizer) >= 5
    return model_dir


def _real_cpu_generation_run(root, world, model_dir, *, stop_plan):
    """Run production TorchBackend on CPU, forcing only the q2 output token choices."""
    from transformers import AutoTokenizer
    from fcl.runtime.backend.loader import open_backend

    model_dir = Path(model_dir)
    tokenizer = AutoTokenizer.from_pretrained(model_dir, local_files_only=True)
    vocab_size = len(tokenizer)
    eos_id = tokenizer.eos_token_id
    safe_id = tokenizer.encode("x", add_special_tokens=False)[0]
    newline_ids = tokenizer.encode("\n", add_special_tokens=False)
    assert type(eos_id) is int and 0 <= eos_id < vocab_size
    assert 0 <= safe_id < vocab_size and safe_id != eos_id
    assert "\n" not in tokenizer.decode([safe_id], skip_special_tokens=True)
    assert len(newline_ids) == 1
    newline_id = newline_ids[0]

    harness = _np0_harness(root, world, tiers=("in",))
    question_text = harness.questions["F1-q2"].question
    plan_name, stop_at = stop_plan
    active = {"answer": False, "position": 0}
    handles = []

    def open_real_backend(spec, meter, *, model_dir=None, raw_sink=None, before_op=None):
        backend = open_backend(
            spec, meter, model_dir=model_dir, raw_sink=raw_sink, before_op=before_op,
        )

        def force_logits(module, args, kwargs, output):
            input_ids = kwargs.get("input_ids")
            if input_ids is None and args:
                input_ids = args[0]
            assert input_ids is not None
            if input_ids.shape[-1] > 1:
                prompt = tokenizer.decode(
                    input_ids[0].tolist(), skip_special_tokens=False,
                    clean_up_tokenization_spaces=False,
                )
                active["answer"] = question_text in prompt
                active["position"] = 0
            if not active["answer"]:
                return output
            active["position"] += 1
            position = active["position"]
            if plan_name == "eos":
                chosen_id = eos_id if position == stop_at else safe_id
            elif plan_name == "newline":
                chosen_id = newline_id if position == stop_at else safe_id
            elif plan_name == "cap":
                chosen_id = safe_id
            else:
                raise AssertionError(plan_name)
            output.logits.fill_(-1000.0)
            output.logits[..., chosen_id] = 1000.0
            return output

        handles.append(backend._model.register_forward_hook(force_logits, with_kwargs=True))
        return backend

    harness.arguments["config"] = replace(
        harness.arguments["config"], model_dir=str(model_dir),
    )
    harness.arguments["open_backend"] = open_real_backend
    harness.payload = {**harness.payload, "base": "local:fcl-tests/random-init-tiny"}
    try:
        run = harness.play()
    finally:
        for handle in handles:
            handle.remove()
    manifest = records.read_manifest(run)
    assert manifest["model"]["files"]["config.json"]
    assert manifest["model"]["files"]["tokenizer.json"] == manifest["model"]["tokenizer_sha256"]
    assert manifest["execution"]["decode"]["max_new_tokens"] == 40
    assert eos_id in manifest["execution"]["decode"]["stop_token_ids"]
    assert manifest["model"]["files"]["tokenizer.json"] == canon.sha256_hex(
        (model_dir / "tokenizer.json").read_bytes()
    )
    assert json.loads((model_dir / "config.json").read_bytes())["vocab_size"] == vocab_size
    return run, vocab_size


@pytest.mark.parametrize(
    "eos_position,target",
    [(2, "answer"), (40, "answer"), (7, "answer"), (7, "retry")],
    ids=["eos-second-answer", "eos-at-cap-answer", "eos-seventh-answer", "eos-seventh-retry"],
)
def test_np0_red_completed_generation_cannot_drop_early_eos(
    tmp_path, f1, _np0_red_real_cpu_model, eos_position, target,
):
    source, _ = _real_cpu_generation_run(
        tmp_path / "source", f1, _np0_red_real_cpu_model, stop_plan=("eos", eos_position),
    )
    code, result, meta = _score_without_exit_assertion(source, f1, _np0_red_real_cpu_model)
    assert code == 0
    assert result["invalid_reasons"] == []
    assert result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True
    metric = _generation_call(source, target=target)
    assert metric["tokens_out"] == metric["n_forward"] == eos_position

    run = copy_run(source, tmp_path / "stripped-eos")
    metric = _generation_call(run, target=target)

    def strip_terminal_eos(rows):
        raw = next(row for row in rows if row["call_index"] == metric["call_index"])
        assert raw["token_ids"][-1] == json.loads((run / "manifest.json").read_bytes())["execution"]["decode"]["stop_token_ids"][0]
        raw["token_ids"].pop()
        raw["top_logprobs"].pop()
        return rows

    _edit_jsonl(run / "outputs/calls.jsonl", strip_terminal_eos)
    metrics = ledger.parse_metrics((run / "metrics.jsonl").read_bytes())
    _write_rebound_metrics(run, [
        {**row, "tokens_out": eos_position - 1, "n_forward": eos_position - 1}
        if row.get("call_index") == metric["call_index"] else row
        for row in metrics
    ])
    code, result, meta = _score_without_exit_assertion(run, f1, _np0_red_real_cpu_model)
    assert result["invalid_reasons"]
    assert code == 3
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


@pytest.mark.parametrize(
    "stop_plan,expected_tokens",
    [(('cap', None), 40), (('newline', 2), 2)],
    ids=["max-cap-without-stop", "newline-after-text"],
)
def test_np0_red_completion_stop_controls_remain_valid(
    tmp_path, f1, _np0_red_real_cpu_model, stop_plan, expected_tokens,
):
    run, _ = _real_cpu_generation_run(
        tmp_path / "control", f1, _np0_red_real_cpu_model, stop_plan=stop_plan,
    )
    code, result, meta = _score_without_exit_assertion(run, f1, _np0_red_real_cpu_model)
    assert code == 0
    assert result["invalid_reasons"] == []
    assert result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True
    assert _generation_call(run, target="answer")["tokens_out"] == expected_tokens


def _replay_restore_boundary_run(root, world, operation):
    harness = _np0_harness(root, world, tiers=("near",))
    first, second = harness.stream[:2]
    old_root = root_id(second.piece_id, second.text)
    with doubles.running(**harness.arguments) as client:
        client.ok("session_start", harness.payload)
        client.ok("experience_add", {"pieces": [_piece_row(harness, first), _piece_row(harness, second)]})
        client.ok("save", {"snapshot": "both"})
        client.ok("restore", {"snapshot": "both", "reopen": True})
        if operation == "retract":
            client.ok("source_retract", {"root_id": old_root, "reopen": True})
        elif operation == "replace":
            client.ok("source_replace", {
                "root_id": old_root, "text": "A replacement source fragment for replay.",
                "reopen": True,
            })
        else:
            raise AssertionError(operation)
        client.ok("end_feed")
        for item_id in harness.asked_in("near"):
            harness.ask(client, item_id)
        client.ok("shutdown")
    harness.write_carried()
    return harness.run


def _move_restore_row_after_first_replay_call(run):
    events = [json.loads(line) for line in (run / "events.jsonl").read_bytes().splitlines()]
    restore = next(row for row in events if row.get("event") == "restore" and row.get("segment") == "feed")
    rows = ledger.parse_metrics((run / "metrics.jsonl").read_bytes())
    matching = [
        (position, row) for position, row in enumerate(rows)
        if row.get("row_type") == "state" and row.get("segment") == "feed"
        and row.get("input_index") is None and row.get("state_bytes") == restore["state_bytes"]
    ]
    assert matching
    restore_position, restore_row = matching[0]
    first_call = next(
        row for row in rows[restore_position + 1:]
        if row.get("row_type") == "call" and row.get("segment") == "feed"
    )
    rows.remove(restore_row)
    first_call_position = rows.index(first_call)
    rows.insert(first_call_position + 1, restore_row)
    _write_rebound_metrics(run, rows)


@pytest.mark.parametrize("operation", ["retract", "replace"], ids=["retract-replay", "replace-replay"])
def test_np0_red_restore_state_cannot_split_source_replay_calls(
    tmp_path, f1, prompt_tokenizer, operation,
):
    source = _replay_restore_boundary_run(tmp_path / operation, f1, operation)
    code, result, meta = _score_without_exit_assertion(source, f1, prompt_tokenizer)
    assert code == 0
    assert result["invalid_reasons"] == []
    assert result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True
    run = copy_run(source, tmp_path / "copy")
    _move_restore_row_after_first_replay_call(run)
    code, result, meta = _score_without_exit_assertion(run, f1, prompt_tokenizer)
    assert result["invalid_reasons"]
    assert code == 3
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


def _suspended_only_run(root, world):
    harness = _np0_harness(root, world, tiers=("in",))
    arguments = {
        **harness.arguments,
        "config": replace(harness.arguments["config"], on_shutdown="suspend"),
    }
    with doubles.running(**arguments) as client:
        client.ok("session_start", harness.payload)
        harness.feed(client, "in")
        client.ok("save", {"snapshot": "user-state"})
        client.ok("shutdown")
    return harness.run


@pytest.mark.parametrize(
    "field", ["events_sha256", "calls_sha256", "model_records_sha256"],
    ids=["suspend-events-hash", "suspend-calls-hash", "suspend-decisions-hash"],
)
def test_np0_red_completed_resume_preserves_suspend_prefix_hashes(
    tmp_path, f1, prompt_tokenizer, field,
):
    suspended = _suspended_only_run(tmp_path / "suspended", f1)
    assert runtime_session.read_suspension(suspended).event[field]
    altered_suspension = copy_run(suspended, tmp_path / "altered-suspended")
    _edit_jsonl(altered_suspension / "events.jsonl", lambda rows: [
        {**row, field: "1" * 64} if row.get("event") == "suspend" else row for row in rows
    ])
    with pytest.raises(ContractError) as caught:
        runtime_session.read_suspension(altered_suspension)
    assert caught.value.code == LEDGER_MISMATCH

    resumed = _suspend_reusing_save_run(tmp_path / "resumed", f1)
    code, result, meta = _score_without_exit_assertion(resumed, f1, prompt_tokenizer)
    assert code == 0
    assert result["invalid_reasons"] == []
    assert result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True
    run = copy_run(resumed, tmp_path / "copy")
    _edit_jsonl(run / "events.jsonl", lambda rows: [
        {**row, field: "1" * 64} if row.get("event") == "suspend" else row for row in rows
    ])
    relist(run)
    code, result, meta = _score_without_exit_assertion(run, f1, prompt_tokenizer)
    assert result["invalid_reasons"]
    assert code == 3
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


def _near_restore_boundary_run(root, world):
    harness = _np0_harness(root, world, tiers=("near",), backend=_DecodedNp0Scripted)
    first, second = harness.stream[:2]
    with doubles.running(**harness.arguments) as client:
        client.ok("session_start", harness.payload)
        client.ok("experience_add", {"pieces": [_piece_row(harness, first)]})
        client.ok("save", {"snapshot": "first"})
        client.ok("restore", {"snapshot": "first", "reopen": True})
        client.ok("experience_add", {"pieces": [_piece_row(harness, second)], "reopen": True})
        client.ok("save", {"snapshot": "both"})
        client.ok("end_feed")
        for item_id in harness.asked_in("near"):
            harness.ask(client, item_id)
        client.ok("shutdown")
    harness.write_carried()
    return harness.run


def _insert_unattributed_state_row(run, state_bytes):
    rows = ledger.parse_metrics((run / "metrics.jsonl").read_bytes())
    events = [json.loads(line) for line in (run / "events.jsonl").read_bytes().splitlines()]
    restore = next(row for row in events if row.get("event") == "restore" and row.get("snapshot") == "first")
    restore_position, restore_row = next(
        (position, row) for position, row in enumerate(rows)
        if row.get("row_type") == "state" and row.get("segment") == "feed"
        and row.get("input_index") is None and row.get("state_bytes") == restore["state_bytes"]
    )
    assert restore["state_bytes"] == 2487
    clone = {**restore_row, "state_bytes": state_bytes}
    rows.insert(restore_position + 1, clone)
    _write_rebound_metrics(run, rows)


@pytest.mark.parametrize(
    "state_bytes", [2487, 1000000], ids=["duplicate-known-state", "unattributed-million-byte-state"],
)
def test_np0_red_state_rows_must_have_one_producing_event(
    tmp_path, f1, monkeypatch, state_bytes,
):
    _install_decoded_tokenizer(monkeypatch)
    source = _near_restore_boundary_run(tmp_path / "source", f1)
    tokenizer = tmp_path / "fixture-tokenizer"
    code, result, meta = _score_without_exit_assertion(source, f1, tokenizer)
    assert code == 0
    assert result["invalid_reasons"] == []
    assert result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True
    run = copy_run(source, tmp_path / "copy")
    _insert_unattributed_state_row(run, state_bytes)
    code, result, meta = _score_without_exit_assertion(run, f1, tokenizer)
    assert result["invalid_reasons"]
    assert code == 3
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


def _external_replace_then_near_run(root, world):
    harness = _np0_harness(root, world, tiers=("near",))
    first = harness.stream[0]
    second = harness.stream[1]
    old_root = root_id(first.piece_id, first.text)
    with doubles.running(**harness.arguments) as client:
        client.ok("session_start", harness.payload)
        client.ok("experience_add", {"pieces": [_piece_row(harness, first)]})
        client.ok("source_replace", {
            "root_id": old_root, "text": "A changed source fragment.", "reopen": True,
        })
        client.ok("experience_add", {"pieces": [_piece_row(harness, second)], "reopen": True})
        client.ok("end_feed")
        for item_id in harness.asked_in("near"):
            harness.ask(client, item_id)
        client.ok("shutdown")
    harness.write_carried()
    return harness.run, old_root


@pytest.mark.parametrize(
    "setup,mutation",
    [
        ("replaced-near", "piece-only-replacement"),
        ("replaced-near", "append-replaced-piece"),
        ("replaced-in", "swap-observed-pieces"),
        ("replaced-in", "prepend-original-piece"),
        ("replaced-in", "append-unreferenced-made"),
    ],
    ids=[
        "context-piece-replaced", "context-piece-appended", "context-pieces-reordered",
        "context-old-piece-added", "context-made-outside-generated-refs-added",
    ],
)
def test_np0_red_unknown_question_state_reports_observable_context_difference(
    tmp_path, f1, prompt_tokenizer, setup, mutation,
):
    if setup == "replaced-near":
        source = _external_replace_repeated_made_run(tmp_path / "source", f1)
        item_id = "F1-q2"
        tier = "near"
        target_context = lambda row: row.get("kind") == "context" and row.get("item_id") == item_id and row.get("tier") == tier and row.get("ask_index") == 2
        decision_rows = [
            json.loads(line) for line in (source / "model_records.jsonl").read_bytes().splitlines()
        ]
        new_piece_root = next(row["new_root_id"] for row in decision_rows if row.get("op") == "replace_source")
        first_piece = files.read_stream(f1 / files.STREAM_FILES["doc"])[0]
        original_piece_root = root_id(first_piece.piece_id, first_piece.text)
    elif setup == "replaced-in":
        source, original_piece_root = _external_replace_then_near_run(tmp_path / "source", f1)
        item_id = "F1-q4"
        tier = "near"
        target_context = lambda row: row.get("kind") == "context" and row.get("item_id") == item_id and row.get("tier") == tier
        new_piece_root = None
    else:
        raise AssertionError(setup)

    code, result, meta = _score_without_exit_assertion(source, f1, prompt_tokenizer)
    assert code == 0
    assert result["invalid_reasons"] == []
    assert result["ledger_match"] is True
    assert meta["question_match"] is None
    assert meta["question_difference"] is None
    run = copy_run(source, tmp_path / "copy")

    def change_context(rows):
        context = next(row for row in rows if target_context(row))
        pieces = [index for index, part in enumerate(context["parts"]) if "piece" in part]
        if mutation == "piece-only-replacement":
            assert pieces and new_piece_root is not None
            context["parts"][pieces[0]] = {"piece": new_piece_root}
        elif mutation == "append-replaced-piece":
            assert new_piece_root is not None
            context["parts"].append({"piece": new_piece_root})
        elif mutation == "swap-observed-pieces":
            assert len(pieces) == 2
            first, second = pieces
            context["parts"][first], context["parts"][second] = (
                context["parts"][second], context["parts"][first],
            )
        elif mutation == "prepend-original-piece":
            context["parts"].insert(0, {"piece": original_piece_root})
        elif mutation == "append-unreferenced-made":
            made_one = next(
                row for row in rows if row.get("kind") == "made" and row.get("index") == 1
            )
            decisions = [
                json.loads(line)
                for line in (run / "model_records.jsonl").read_bytes().splitlines()
            ]
            ask = next(
                row for row in decisions
                if row.get("op") == "ask" and row.get("item_id") == item_id
            )
            identity = made_one["text_sha256"], tuple(made_one["root_ids"])
            assert identity not in {
                (ref["text_sha256"], tuple(ref["root_ids"])) for ref in ask["generated_refs"]
            }
            context["parts"].append({"made": 1})
        else:
            raise AssertionError(mutation)
        return rows

    _edit_jsonl(run / "outputs/derived.jsonl", change_context)
    relist(run)
    code, result, meta = _score_without_exit_assertion(run, f1, prompt_tokenizer)
    assert result["invalid_reasons"] == []
    assert result["ledger_match"] is True
    assert meta["question_match"] is False
    assert meta["question_difference"]["kind"] == "context"
    assert meta["evidence_eligible"] is False


@pytest.mark.parametrize("mutation", ["positive-logprob", "truncate-top-k"], ids=["positive-score", "short-candidate-list"])
def test_np0_red_real_backend_candidates_match_verified_vocab_and_logprob_domain(
    tmp_path, f1, _np0_red_real_cpu_model, mutation,
):
    source, vocab_size = _real_cpu_generation_run(
        tmp_path / "source", f1, _np0_red_real_cpu_model, stop_plan=("cap", None),
    )
    code, baseline, baseline_meta = _score_without_exit_assertion(
        source, f1, _np0_red_real_cpu_model,
    )
    assert code == 0
    assert baseline["invalid_reasons"] == []
    assert baseline["ledger_match"] is True
    assert baseline_meta["ledger_checks"]["made_texts"] is True
    metric = _generation_call(source, target="answer")
    run = copy_run(source, tmp_path / "copy")

    def change_candidates(rows):
        raw = next(row for row in rows if row["call_index"] == metric["call_index"])
        first = raw["top_logprobs"][0]
        assert len(first) == 5
        assert all(0 <= pair[0] < vocab_size for pair in first)
        if mutation == "positive-logprob":
            first[0][1] = 1.0
        else:
            raw["top_logprobs"][0] = [first[0]]
        return rows

    _edit_jsonl(run / "outputs/calls.jsonl", change_candidates)
    relist(run)
    code, result, meta = _score_without_exit_assertion(run, f1, _np0_red_real_cpu_model)
    assert result["invalid_reasons"]
    assert code == 3
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


# Candidate integrity regressions run the actual CPU backend with only logits
# controlled by hooks, using a six-token answer followed by EOS.
def _real_cpu_candidate_run(root, world, model_dir, *, failed_prefix=False, nonfinite_second=False):
    from transformers import AutoTokenizer
    from fcl.runtime.backend.loader import open_backend
    from fcl.contracts.errors import INTERNAL

    model_dir = Path(model_dir)
    tokenizer = AutoTokenizer.from_pretrained(model_dir, local_files_only=True)
    vocab_size = len(tokenizer)
    eos_id = tokenizer.eos_token_id
    pad_id = tokenizer.pad_token_id
    answer_ids = tokenizer.encode("Answer: Barney", add_special_tokens=False)
    assert type(eos_id) is int and 0 <= eos_id < vocab_size
    assert type(pad_id) is int and 0 <= pad_id < vocab_size
    assert len(answer_ids) <= 6 and eos_id not in answer_ids
    assert vocab_size == 700 and vocab_size - 1 not in answer_ids
    answer_ids = [*answer_ids, *([pad_id] * (6 - len(answer_ids)))]
    assert tokenizer.decode(
        answer_ids, skip_special_tokens=True, clean_up_tokenization_spaces=False,
    ).lstrip() == "Answer: Barney"

    candidate_id = vocab_size - 1
    harness = _np0_harness(root, world, tiers=("in",))
    assert harness.asked_in("in") == ["F1-q2"]
    question_text = harness.questions["F1-q2"].question
    active = {"answer": False, "position": 0, "attempt": 0}
    handles = []

    def open_real_backend(spec, meter, *, model_dir=None, raw_sink=None, before_op=None):
        backend = open_backend(
            spec, meter, model_dir=model_dir, raw_sink=raw_sink, before_op=before_op,
        )

        def force_logits(module, args, kwargs, output):
            input_ids = kwargs.get("input_ids")
            if input_ids is None and args:
                input_ids = args[0]
            assert input_ids is not None
            if input_ids.shape[-1] > 1:
                prompt = tokenizer.decode(
                    input_ids[0].tolist(), skip_special_tokens=False,
                    clean_up_tokenization_spaces=False,
                )
                active["answer"] = question_text in prompt
                active["position"] = 0
                if active["answer"]:
                    active["attempt"] += 1
            if not active["answer"]:
                return output

            active["position"] += 1
            position = active["position"]
            attempt = active["attempt"]
            if failed_prefix and attempt == 1 and position == 4:
                raise ContractError(INTERNAL, "scripted finite prefix interruption")
            if nonfinite_second and attempt == 2 and position == 1:
                output.logits.fill_(float("nan"))
                return output

            chosen_id = eos_id if position == 7 else answer_ids[position - 1]
            output.logits.fill_(-1000.0)
            output.logits[..., chosen_id] = 1000.0
            if chosen_id != candidate_id:
                output.logits[..., candidate_id] = 900.0
            return output

        handles.append(backend._model.register_forward_hook(force_logits, with_kwargs=True))
        return backend

    harness.arguments["config"] = replace(
        harness.arguments["config"], model_dir=str(model_dir),
    )
    harness.arguments["open_backend"] = open_real_backend
    harness.payload = {**harness.payload, "base": "local:fcl-tests/random-init-tiny"}

    if failed_prefix or nonfinite_second:
        def ask_twice(client, item_id):
            first = harness.ask(client, item_id)
            second = harness.ask(client, item_id)
            if failed_prefix:
                assert first.error is not None and first.error.code == INTERNAL
                assert second.error is None
            else:
                assert first.error is None
                assert second.error is not None and second.error.code == INTERNAL
    else:
        ask_twice = None

    try:
        run = harness.play(ask=ask_twice)
    finally:
        for handle in handles:
            handle.remove()
    return run, vocab_size


def _raw_call_for_metric(run, metric):
    rows = [
        json.loads(line)
        for line in (run / "outputs/calls.jsonl").read_bytes().splitlines()
    ]
    return next(row for row in rows if row["call_index"] == metric["call_index"])


def _assert_integrity_rejected(code, result, meta):
    assert code == 3
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


@pytest.fixture(scope="module")
def _cpu_candidate_source(tmp_path_factory, f1, _np0_red_real_cpu_model):
    return _real_cpu_candidate_run(
        tmp_path_factory.mktemp("cpu-candidate-source"), f1, _np0_red_real_cpu_model,
    )


@pytest.fixture(scope="module")
def _cpu_failed_prefix_source(tmp_path_factory, f1, _np0_red_real_cpu_model):
    return _real_cpu_candidate_run(
        tmp_path_factory.mktemp("cpu-failed-prefix-source"), f1, _np0_red_real_cpu_model,
        failed_prefix=True,
    )


@pytest.fixture(scope="module")
def _cpu_nonfinite_source(tmp_path_factory, f1, _np0_red_real_cpu_model):
    return _real_cpu_candidate_run(
        tmp_path_factory.mktemp("cpu-nonfinite-source"), f1, _np0_red_real_cpu_model,
        nonfinite_second=True,
    )


@pytest.mark.parametrize(
    "mutation", ["emitted-700", "candidate-700"],
    ids=["emitted-id-past-output-width", "nonselected-id-past-output-width"],
)
def test_np0_generation_rejects_ids_past_model_output_width(
    tmp_path, f1, _np0_red_real_cpu_model, _cpu_candidate_source, mutation,
):
    source, vocab_size = _cpu_candidate_source
    run = copy_run(source, tmp_path / mutation)
    code, baseline, baseline_meta = _score_without_exit_assertion(
        run, f1, _np0_red_real_cpu_model,
    )
    assert code == 0
    assert baseline["invalid_reasons"] == [] and baseline["ledger_match"] is True
    assert baseline_meta["ledger_checks"]["made_texts"] is True
    metric = _generation_call(run, target="answer")
    original = _raw_call_for_metric(run, metric)
    assert metric["tokens_out"] == metric["n_forward"] == 7
    assert original["token_ids"][-1] in json.loads(
        (run / "manifest.json").read_bytes()
    )["execution"]["decode"]["stop_token_ids"]

    if mutation == "emitted-700":
        insertion = len(original["token_ids"]) - 1

        def add_unavailable_selected_id(rows):
            raw = next(row for row in rows if row["call_index"] == metric["call_index"])
            candidate_row = [list(pair) for pair in raw["top_logprobs"][insertion - 1]]
            assert all(pair[0] < vocab_size for pair in candidate_row)
            candidate_row[0][0] = vocab_size
            raw["token_ids"].insert(insertion, vocab_size)
            raw["top_logprobs"].insert(insertion, candidate_row)
            return rows

        _edit_jsonl(run / "outputs/calls.jsonl", add_unavailable_selected_id)
        raw_changed = _raw_call_for_metric(run, metric)
        from transformers import AutoTokenizer
        tokenizer = AutoTokenizer.from_pretrained(_np0_red_real_cpu_model, local_files_only=True)
        decoded = tokenizer.decode(
            raw_changed["token_ids"][:-1], skip_special_tokens=True,
            clean_up_tokenization_spaces=False,
        ).lstrip().partition("\n")[0]
        assert decoded == original["text"] == "Answer: Barney"
        assert len(raw_changed["token_ids"]) == 8
        _write_rebound_metrics(run, [
            {**row, "tokens_out": 8, "n_forward": 8}
            if row.get("call_index") == metric["call_index"] else row
            for row in ledger.parse_metrics((run / "metrics.jsonl").read_bytes())
        ])
    else:
        def add_unavailable_nonselected_id(rows):
            raw = next(row for row in rows if row["call_index"] == metric["call_index"])
            assert len(raw["top_logprobs"][0]) == 5
            raw["top_logprobs"][0][-1][0] = vocab_size
            return rows

        _edit_jsonl(run / "outputs/calls.jsonl", add_unavailable_nonselected_id)
        relist(run)

    code, result, meta = _score_without_exit_assertion(run, f1, _np0_red_real_cpu_model)
    _assert_integrity_rejected(code, result, meta)


def test_np0_generation_candidate_id_699_remains_valid(
    tmp_path, f1, _np0_red_real_cpu_model, _cpu_candidate_source,
):
    source, vocab_size = _cpu_candidate_source
    run = copy_run(source, tmp_path / "valid-boundary-id")
    metric = _generation_call(run, target="answer")
    raw = _raw_call_for_metric(run, metric)
    ids = [pair[0] for pair in raw["top_logprobs"][0]]
    assert vocab_size == 700 and 699 in ids
    assert all(0 <= token < vocab_size for token in ids)
    code, result, meta = _score_without_exit_assertion(run, f1, _np0_red_real_cpu_model)
    assert code == 0
    assert result["invalid_reasons"] == [] and result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True


def test_np0_generation_near_normalized_candidate_mass_remains_valid(
    tmp_path, f1, _np0_red_real_cpu_model, _cpu_candidate_source,
):
    import math

    source, _ = _cpu_candidate_source
    run = copy_run(source, tmp_path / "near-normalized-pair")
    metric = _generation_call(run, target="answer")

    def set_near_normalized_pair(rows):
        raw = next(row for row in rows if row["call_index"] == metric["call_index"])
        top = raw["top_logprobs"][0]
        assert top[0][0] < top[1][0]
        top[0][1] = -0.6931472
        top[1][1] = -0.6931472
        return rows

    _edit_jsonl(run / "outputs/calls.jsonl", set_near_normalized_pair)
    relist(run)
    changed = _raw_call_for_metric(run, metric)
    mass = math.fsum(math.exp(pair[1]) for pair in changed["top_logprobs"][0])
    assert mass == pytest.approx(2 * math.exp(-0.6931472), abs=1e-12)
    code, result, meta = _score_without_exit_assertion(run, f1, _np0_red_real_cpu_model)
    assert code == 0
    assert result["invalid_reasons"] == [] and result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True


def test_np0_generation_rejects_candidate_logprob_mass_two(
    tmp_path, f1, _np0_red_real_cpu_model, _cpu_candidate_source,
):
    import math

    source, _ = _cpu_candidate_source
    run = copy_run(source, tmp_path / "mass-two")
    metric = _generation_call(run, target="answer")

    def make_mass_two(rows):
        raw = next(row for row in rows if row["call_index"] == metric["call_index"])
        top = raw["top_logprobs"][0]
        assert top[0][1] == 0.0 and top[0][0] < top[1][0]
        top[1][1] = 0.0
        return rows

    _edit_jsonl(run / "outputs/calls.jsonl", make_mass_two)
    relist(run)
    changed = _raw_call_for_metric(run, metric)
    assert math.fsum(math.exp(pair[1]) for pair in changed["top_logprobs"][0]) == 2.0
    code, result, meta = _score_without_exit_assertion(run, f1, _np0_red_real_cpu_model)
    _assert_integrity_rejected(code, result, meta)


@pytest.mark.parametrize(
    "mutation",
    ["positive-score", "top-one", "candidate-700", "duplicate-id", "tie-order", "mass-two"],
    ids=["failed-prefix-positive-score", "failed-prefix-top-one", "failed-prefix-id-700",
         "failed-prefix-duplicate-id", "failed-prefix-lower-id-tie-order", "failed-prefix-mass-two"],
)
def test_np0_finite_failed_prefix_candidate_integrity(
    tmp_path, f1, _np0_red_real_cpu_model, _cpu_failed_prefix_source, mutation,
):
    import math

    source, vocab_size = _cpu_failed_prefix_source
    run = copy_run(source, tmp_path / mutation)
    code, baseline, baseline_meta = _score_without_exit_assertion(
        run, f1, _np0_red_real_cpu_model,
    )
    assert code == 0
    assert baseline["invalid_reasons"] == [] and baseline["ledger_match"] is True
    assert baseline_meta["question_difference"]["kind"] == "ask-failed"
    metrics = ledger.parse_metrics((run / "metrics.jsonl").read_bytes())
    partial = next(
        row for row in metrics if row["row_type"] == "call" and row["segment"] == "task"
        and row["item_or_piece_id"] == "F1-q2" and row["ask_index"] == 1
    )
    assert partial["tokens_out"] == 3 and partial["n_forward"] == 4
    original = _raw_call_for_metric(run, partial)
    assert len(original["token_ids"]) == 3
    assert all(len(top) == 5 for top in original["top_logprobs"])
    assert all(pair[1] is not None for top in original["top_logprobs"] for pair in top)

    def change_prefix(rows):
        raw = next(row for row in rows if row["call_index"] == partial["call_index"])
        top = raw["top_logprobs"][0]
        if mutation == "positive-score":
            top[0][1] = 1.0
        elif mutation == "top-one":
            for position in raw["top_logprobs"]:
                del position[1:]
        elif mutation == "candidate-700":
            top[-1][0] = vocab_size
        elif mutation == "duplicate-id":
            top[-1][0] = top[-2][0]
        elif mutation == "tie-order":
            assert top[-2][1] == top[-1][1]
            top[-2][0], top[-1][0] = top[-1][0], top[-2][0]
        elif mutation == "mass-two":
            assert top[0][1] == 0.0 and top[0][0] < top[1][0]
            top[1][1] = 0.0
        else:
            raise AssertionError(mutation)
        return rows

    _edit_jsonl(run / "outputs/calls.jsonl", change_prefix)
    relist(run)
    changed = _raw_call_for_metric(run, partial)
    if mutation == "mass-two":
        assert math.fsum(math.exp(pair[1]) for pair in changed["top_logprobs"][0]) == 2.0
    code, result, meta = _score_without_exit_assertion(run, f1, _np0_red_real_cpu_model)
    _assert_integrity_rejected(code, result, meta)


def test_np0_genuine_internal_nonfinite_prefix_keeps_null_candidate_scores_valid(
    tmp_path, f1, _np0_red_real_cpu_model, _cpu_nonfinite_source,
):
    source, _ = _cpu_nonfinite_source
    run = copy_run(source, tmp_path / "genuine-nonfinite")
    code, result, meta = _score_without_exit_assertion(run, f1, _np0_red_real_cpu_model)
    assert code == 0
    assert result["invalid_reasons"] == [] and result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True
    assert meta["question_difference"]["kind"] == "ask-failed"
    metrics = ledger.parse_metrics((run / "metrics.jsonl").read_bytes())
    failed = next(
        row for row in metrics if row["row_type"] == "call" and row["segment"] == "task"
        and row["item_or_piece_id"] == "F1-q2" and row["ask_index"] == 2
    )
    raw = _raw_call_for_metric(run, failed)
    assert raw["top_logprobs"][0]
    assert all(pair[1] is None for pair in raw["top_logprobs"][0])
    assert any(pair[1] is not None for top in raw["top_logprobs"][1:] for pair in top)


# Suspension-prefix regressions use the production CPU backend and real session resume.
_NP0_SUSPENSION_FILE_FIELDS = {
    "metrics_sha256": "metrics.jsonl",
    "calls_sha256": "outputs/calls.jsonl",
    "model_records_sha256": runtime_session.MODEL_RECORDS_NAME,
    "derived_sha256": runtime_session.DERIVED_NAME,
    "reasks_sha256": "outputs/reasks.jsonl",
}


def _np0_red_suspension_snapshot(run):
    suspension = runtime_session.read_suspension(run)
    event = dict(suspension.event)
    bodies = {}
    for field, name in _NP0_SUSPENSION_FILE_FIELDS.items():
        path = run / name
        bodies[field] = path.read_bytes() if path.is_file() else None
    event_lines = (run / "events.jsonl").read_bytes().splitlines(keepends=True)
    assert event_lines and json.loads(event_lines[-1])["event"] == "suspend"
    bodies["events_prefix"] = b"".join(event_lines[:-1])
    prediction_path = run / scoring.PREDICTIONS_FILE
    bodies["predictions"] = prediction_path.read_bytes() if prediction_path.is_file() else None
    for field, body in bodies.items():
        if field in _NP0_SUSPENSION_FILE_FIELDS:
            if field in event:
                assert body is not None
                assert event[field] == canon.sha256_hex(body)
            else:
                assert body is None
    assert event["events_sha256"] == canon.sha256_hex(bodies["events_prefix"])
    return {"event": event, "bodies": bodies}


def _np0_red_rebind_later_suspension_events(run, after_ordinal):
    path = run / "events.jsonl"
    rows = [json.loads(line) for line in path.read_bytes().splitlines()]
    prefix = bytearray()
    ordinal = 0
    for row in rows:
        if row.get("event") == "suspend":
            ordinal += 1
            if ordinal > after_ordinal:
                row["events_sha256"] = canon.sha256_hex(bytes(prefix))
        prefix.extend(canon.json_bytes(row) + b"\n")
    path.write_bytes(bytes(prefix))
    relist(run)


def _np0_red_real_suspension_run(
    root, world, model_dir, *, suspension_count=2, ask_before_second_suspend=True,
    suspend_at_start=False,
):
    from transformers import AutoTokenizer
    from fcl.runtime.backend.loader import open_backend

    model_dir = Path(model_dir)
    tokenizer = AutoTokenizer.from_pretrained(model_dir, local_files_only=True)
    vocab_size = len(tokenizer)
    eos_id = tokenizer.eos_token_id
    answer_ids = tuple(tokenizer.encode("Answer: Barney", add_special_tokens=False))
    question_text = ""
    harness = _np0_harness(root, world, tiers=("in",))
    question_text = harness.questions["F1-q2"].question
    assert type(eos_id) is int and 0 <= eos_id < vocab_size
    assert answer_ids and all(0 <= token_id < vocab_size for token_id in answer_ids)
    assert tokenizer.decode(
        list(answer_ids), skip_special_tokens=False, clean_up_tokenization_spaces=False,
    ) == "Answer: Barney"

    active = {"answer": False, "position": 0}
    handles = []

    def open_real_backend(spec, meter, *, model_dir=None, raw_sink=None, before_op=None):
        backend = open_backend(
            spec, meter, model_dir=model_dir, raw_sink=raw_sink, before_op=before_op,
        )

        def force_logits(module, args, kwargs, output):
            input_ids = kwargs.get("input_ids")
            if input_ids is None and args:
                input_ids = args[0]
            assert input_ids is not None
            if input_ids.shape[-1] > 1:
                prompt = tokenizer.decode(
                    input_ids[0].tolist(), skip_special_tokens=False,
                    clean_up_tokenization_spaces=False,
                )
                active["answer"] = question_text in prompt
                active["position"] = 0
            if not active["answer"]:
                return output
            active["position"] += 1
            position = active["position"]
            chosen_id = answer_ids[position - 1] if position <= len(answer_ids) else eos_id
            output.logits.fill_(-1000.0)
            output.logits[..., chosen_id] = 1000.0
            return output

        handles.append(backend._model.register_forward_hook(force_logits, with_kwargs=True))
        return backend

    base_arguments = {
        **harness.arguments,
        "config": replace(harness.arguments["config"], model_dir=str(model_dir)),
        "open_backend": open_real_backend,
    }
    suspend_arguments = {
        **base_arguments,
        "config": replace(base_arguments["config"], on_shutdown="suspend"),
    }
    harness.arguments = base_arguments
    harness.payload = {**harness.payload, "base": "local:fcl-tests/random-init-tiny"}
    suspensions = []

    try:
        with doubles.running(**suspend_arguments) as client:
            client.ok("session_start", harness.payload)
            if not suspend_at_start:
                harness.feed(client, "in")
                response = harness.ask(client, "F1-q2")
                assert response.error is None
            client.ok("shutdown")
        suspensions.append(_np0_red_suspension_snapshot(harness.run))

        if suspension_count == 2:
            assert not suspend_at_start
            with doubles.running(**suspend_arguments) as client:
                client.ok("session_start", harness.payload)
                client.ok("restore")
                client.ok("end_feed")
                if ask_before_second_suspend:
                    response = harness.ask(client, "F1-q2")
                    assert response.error is None
                client.ok("shutdown")
            suspensions.append(_np0_red_suspension_snapshot(harness.run))

            with doubles.running(**base_arguments) as client:
                client.ok("session_start", harness.payload)
                client.ok("restore")
                client.ok("end_feed")
                response = harness.ask(client, "F1-q2")
                assert response.error is None
                client.ok("shutdown")
        else:
            assert suspension_count == 1
            with doubles.running(**base_arguments) as client:
                client.ok("session_start", harness.payload)
                client.ok("restore")
                if suspend_at_start:
                    harness.feed(client, "in")
                else:
                    client.ok("end_feed")
                response = harness.ask(client, "F1-q2")
                assert response.error is None
                client.ok("shutdown")
        harness.write_carried()
    finally:
        for handle in handles:
            handle.remove()
    return harness.run, suspensions


@pytest.fixture(scope="module")
def _np0_red_real_three_suspend_source(tmp_path_factory, f1, _np0_red_real_cpu_model):
    run, suspensions = _np0_red_real_suspension_run(
        tmp_path_factory.mktemp("np0-three-suspends"), f1, _np0_red_real_cpu_model,
        suspension_count=2,
    )
    code, result, meta = _score_without_exit_assertion(run, f1, _np0_red_real_cpu_model)
    assert code == 0
    assert result["invalid_reasons"] == []
    assert result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True
    event_names = [row["event"] for row in (
        json.loads(line) for line in (run / "events.jsonl").read_bytes().splitlines()
    )]
    assert event_names.count("suspend") == 2
    assert event_names[-1] == "end"
    final_counts = {
        "metrics_sha256": 17,
        "calls_sha256": 5,
        "model_records_sha256": 4,
        "derived_sha256": 4,
        "reasks_sha256": 2,
    }
    for field, expected in final_counts.items():
        assert len((run / _NP0_SUSPENSION_FILE_FIELDS[field]).read_bytes().splitlines()) == expected
    assert (run / scoring.PREDICTIONS_FILE).is_file()
    return run, suspensions


@pytest.fixture(scope="module")
def _np0_red_real_single_suspend_source(tmp_path_factory, f1, _np0_red_real_cpu_model):
    run, suspensions = _np0_red_real_suspension_run(
        tmp_path_factory.mktemp("np0-single-suspend"), f1, _np0_red_real_cpu_model,
        suspension_count=1,
    )
    code, result, meta = _score_without_exit_assertion(run, f1, _np0_red_real_cpu_model)
    assert code == 0
    assert result["invalid_reasons"] == []
    assert result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True
    return run, suspensions


@pytest.fixture(scope="module")
def _np0_red_real_unchanged_prefix_source(tmp_path_factory, f1, _np0_red_real_cpu_model):
    run, suspensions = _np0_red_real_suspension_run(
        tmp_path_factory.mktemp("np0-unchanged-prefix"), f1, _np0_red_real_cpu_model,
        suspension_count=2, ask_before_second_suspend=False,
    )
    code, result, meta = _score_without_exit_assertion(run, f1, _np0_red_real_cpu_model)
    assert code == 0
    assert result["invalid_reasons"] == []
    assert result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True
    return run, suspensions


@pytest.fixture(scope="module")
def _np0_red_real_empty_prefix_source(tmp_path_factory, f1, _np0_red_real_cpu_model):
    run, suspensions = _np0_red_real_suspension_run(
        tmp_path_factory.mktemp("np0-empty-prefix"), f1, _np0_red_real_cpu_model,
        suspension_count=1, suspend_at_start=True,
    )
    code, result, meta = _score_without_exit_assertion(run, f1, _np0_red_real_cpu_model)
    assert code == 0
    assert result["invalid_reasons"] == []
    assert result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True
    return run, suspensions


@pytest.mark.parametrize(
    "field",
    ["metrics_sha256", "calls_sha256", "model_records_sha256", "derived_sha256", "reasks_sha256"],
    ids=["metrics", "calls", "model-records", "derived", "reasks"],
)
def test_np0_red_suspension_hash_cannot_reuse_the_prior_suspend_prefix(
    tmp_path, f1, _np0_red_real_cpu_model, _np0_red_real_three_suspend_source, field,
):
    source, suspensions = _np0_red_real_three_suspend_source
    assert len(suspensions) == 2
    first, second = (snapshot["event"] for snapshot in suspensions)
    assert field in first and field in second
    assert first[field] != second[field]
    expected_counts = [
        {"metrics_sha256": 9, "calls_sha256": 3, "model_records_sha256": 2,
         "derived_sha256": 2, "reasks_sha256": 0},
        {"metrics_sha256": 13, "calls_sha256": 4, "model_records_sha256": 3,
         "derived_sha256": 3, "reasks_sha256": 1},
    ]
    for snapshot, counts in zip(suspensions, expected_counts, strict=True):
        for name, expected in counts.items():
            body = snapshot["bodies"][name]
            assert body is not None
            assert len(body.splitlines()) == expected
            assert snapshot["event"][name] == canon.sha256_hex(body)

    run = copy_run(source, tmp_path / "substitution")

    def substitute_first_prefix(rows):
        events = [row for row in rows if row.get("event") == "suspend"]
        assert len(events) == 2
        events[1][field] = events[0][field]
        return rows

    _edit_jsonl(run / "events.jsonl", substitute_first_prefix)
    _np0_red_rebind_later_suspension_events(run, after_ordinal=2)
    code, result, meta = _score_without_exit_assertion(run, f1, _np0_red_real_cpu_model)
    assert code == 3
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


@pytest.mark.parametrize(
    "field",
    ["metrics_sha256", "calls_sha256", "model_records_sha256", "derived_sha256"],
    ids=["metrics-one-line", "calls-one-line", "model-records-one-line", "derived-one-line"],
)
def test_np0_red_single_suspend_hash_covers_every_row_written_before_suspend(
    tmp_path, f1, _np0_red_real_cpu_model, _np0_red_real_single_suspend_source, field,
):
    source, suspensions = _np0_red_real_single_suspend_source
    assert len(suspensions) == 1
    snapshot = suspensions[0]
    body = snapshot["bodies"][field]
    assert body is not None
    lines = body.splitlines(keepends=True)
    expected_counts = {
        "metrics_sha256": 9,
        "calls_sha256": 3,
        "model_records_sha256": 2,
        "derived_sha256": 2,
    }
    assert len(lines) == expected_counts[field]
    one_line_hash = canon.sha256_hex(lines[0])
    assert one_line_hash != snapshot["event"][field]
    run = copy_run(source, tmp_path / "short-prefix")

    def shorten_prefix(rows):
        suspend = next(row for row in rows if row.get("event") == "suspend")
        suspend[field] = one_line_hash
        return rows

    _edit_jsonl(run / "events.jsonl", shorten_prefix)
    relist(run)
    code, result, meta = _score_without_exit_assertion(run, f1, _np0_red_real_cpu_model)
    assert code == 3
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


@pytest.mark.parametrize(
    "field", ["model_records_sha256", "derived_sha256"],
    ids=["model-records", "derived"],
)
def test_np0_red_nonempty_optional_suspend_hash_cannot_be_omitted(
    tmp_path, f1, _np0_red_real_cpu_model, _np0_red_real_three_suspend_source, field,
):
    source, suspensions = _np0_red_real_three_suspend_source
    assert field in suspensions[0]["event"]
    assert len(suspensions[0]["bodies"][field].splitlines()) == 2
    run = copy_run(source, tmp_path / "missing-optional-hash")

    def omit_first_hash(rows):
        suspend = next(row for row in rows if row.get("event") == "suspend")
        suspend.pop(field)
        return rows

    _edit_jsonl(run / "events.jsonl", omit_first_hash)
    _np0_red_rebind_later_suspension_events(run, after_ordinal=1)
    code, result, meta = _score_without_exit_assertion(run, f1, _np0_red_real_cpu_model)
    assert code == 3
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


def test_np0_suspend_genuine_equal_hashes_allow_zero_appended_output_rows(
    f1, _np0_red_real_cpu_model, _np0_red_real_unchanged_prefix_source,
):
    source, suspensions = _np0_red_real_unchanged_prefix_source
    assert len(suspensions) == 2
    first, second = (snapshot["event"] for snapshot in suspensions)
    assert first["metrics_sha256"] != second["metrics_sha256"]
    assert len(suspensions[0]["bodies"]["metrics_sha256"].splitlines()) < len(
        suspensions[1]["bodies"]["metrics_sha256"].splitlines()
    )
    for field in ("calls_sha256", "model_records_sha256", "derived_sha256", "reasks_sha256"):
        assert first[field] == second[field]
        assert suspensions[0]["bodies"][field] == suspensions[1]["bodies"][field]


def test_np0_suspend_empty_optional_files_may_appear_after_restore(
    f1, _np0_red_real_cpu_model, _np0_red_real_empty_prefix_source,
):
    source, suspensions = _np0_red_real_empty_prefix_source
    assert len(suspensions) == 1
    snapshot = suspensions[0]
    event = snapshot["event"]
    assert len(snapshot["bodies"]["metrics_sha256"].splitlines()) == 2
    assert len(snapshot["bodies"]["calls_sha256"].splitlines()) == 0
    assert len(snapshot["bodies"]["reasks_sha256"].splitlines()) == 0
    assert "model_records_sha256" not in event
    assert "derived_sha256" not in event
    assert snapshot["bodies"]["model_records_sha256"] is None
    assert snapshot["bodies"]["derived_sha256"] is None
    assert (source / "model_records.jsonl").is_file()
    assert (source / "outputs/derived.jsonl").is_file()


def test_np0_red_successful_end_feed_requires_final_state_row(
    tmp_path, f1, prompt_tokenizer,
):
    harness = _np0_harness(tmp_path / "source", f1)
    source = harness.play()
    code, baseline, baseline_meta = _score_without_exit_assertion(
        source, f1, prompt_tokenizer,
    )
    assert code == 0
    assert baseline["invalid_reasons"] == []
    assert baseline["ledger_match"] is True
    assert baseline_meta["ledger_checks"]["made_texts"] is True

    events = [json.loads(line) for line in (source / "events.jsonl").read_bytes().splitlines()]
    feed_open = next(i for i, row in enumerate(events) if row.get("event") == "segment-open" and row.get("segment") == "feed")
    feed_close = next(i for i, row in enumerate(events) if row.get("event") == "segment-close" and row.get("segment") == "feed")
    task_open = next(i for i, row in enumerate(events) if row.get("event") == "segment-open" and row.get("segment") == "task")
    asked = next(i for i, row in enumerate(events) if row.get("event") == "asked")
    task_close = next(i for i, row in enumerate(events) if row.get("event") == "segment-close" and row.get("segment") == "task")
    ended = next(i for i, row in enumerate(events) if row.get("event") == "end")
    assert feed_open < feed_close < task_open < asked < task_close < ended

    rows = ledger.parse_metrics((source / "metrics.jsonl").read_bytes())
    (feed_segment,) = [
        row for row in rows if row["row_type"] == "segment" and row["segment"] == "feed"
    ]
    key = feed_segment["clock_id"], feed_segment["segment_seq"]
    terminal = [
        row for row in rows
        if row["row_type"] == "state" and row["segment"] == "feed"
        and (row["clock_id"], row["segment_seq"]) == key and row["input_index"] is None
    ]
    (terminal_row,) = terminal
    assert terminal_row["state_bytes"] == events[feed_close]["state_bytes"]
    assert rows.index(terminal_row) == rows.index(feed_segment) - 1

    run = copy_run(source, tmp_path / "missing-terminal-row")
    changed = ledger.parse_metrics((run / "metrics.jsonl").read_bytes())
    changed.pop(next(i for i, row in enumerate(changed) if row == terminal_row))
    _write_rebound_metrics(run, changed)
    code, result, meta = _score_without_exit_assertion(run, f1, prompt_tokenizer)
    assert code == 3
    assert result["invalid_reasons"]
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


def test_np0_red_unended_feed_suspend_can_resume_and_close(
    tmp_path, f1, prompt_tokenizer,
):
    harness = _np0_harness(tmp_path / "unended", f1)
    suspended_args = {
        **harness.arguments,
        "config": replace(harness.arguments["config"], on_shutdown="suspend"),
    }
    pieces = harness.stream[:harness.cuts["in"]["pieces"]]
    with doubles.running(**suspended_args) as client:
        client.ok("session_start", harness.payload)
        client.ok("experience_add", {"pieces": [_piece_row(harness, piece) for piece in pieces]})
        client.ok("shutdown")

    suspension = runtime_session.read_suspension(harness.run)
    assert suspension.event["snapshot"]
    assert not (harness.run / records.DONE_NAME).exists()
    before_resume = ledger.parse_metrics((harness.run / "metrics.jsonl").read_bytes())
    (first_feed,) = [
        row for row in before_resume
        if row["row_type"] == "segment" and row["segment"] == "feed"
    ]
    first_key = first_feed["clock_id"], first_feed["segment_seq"]
    assert not any(
        row["row_type"] == "state" and row["segment"] == "feed"
        and (row["clock_id"], row["segment_seq"]) == first_key and row["input_index"] is None
        for row in before_resume
    )

    with doubles.running(**harness.arguments) as client:
        client.ok("session_start", harness.payload)
        client.ok("restore")
        client.ok("end_feed")
        for item_id in harness.asked_in("in"):
            harness.ask(client, item_id)
        client.ok("shutdown")
    harness.write_carried()

    code, result, meta = _score_without_exit_assertion(harness.run, f1, prompt_tokenizer)
    assert code == 0
    assert result["invalid_reasons"] == []
    assert result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True
    rows = ledger.parse_metrics((harness.run / "metrics.jsonl").read_bytes())
    feed_segments = [
        row for row in rows if row["row_type"] == "segment" and row["segment"] == "feed"
    ]
    assert len(feed_segments) == 2
    first_key = feed_segments[0]["clock_id"], feed_segments[0]["segment_seq"]
    second_key = feed_segments[1]["clock_id"], feed_segments[1]["segment_seq"]
    assert first_key[0] != second_key[0]
    assert not any(
        row["row_type"] == "state" and row["segment"] == "feed"
        and (row["clock_id"], row["segment_seq"]) == first_key and row["input_index"] is None
        for row in rows
    )
    (resumed_close_sample,) = [
        row for row in rows if row["row_type"] == "state" and row["segment"] == "feed"
        and (row["clock_id"], row["segment_seq"]) == second_key and row["input_index"] is None
    ]
    assert rows.index(resumed_close_sample) == rows.index(feed_segments[1]) - 1

    events = [json.loads(line) for line in (harness.run / "events.jsonl").read_bytes().splitlines()]
    suspend = next(i for i, row in enumerate(events) if row.get("event") == "suspend")
    resume = next(i for i, row in enumerate(events) if row.get("event") == "resume")
    restore = next(i for i, row in enumerate(events) if row.get("event") == "restore")
    task_open = next(i for i, row in enumerate(events) if row.get("event") == "segment-open" and row.get("segment") == "task")
    task_close = next(i for i, row in enumerate(events) if row.get("event") == "segment-close" and row.get("segment") == "task")
    ended = next(i for i, row in enumerate(events) if row.get("event") == "end")
    assert events[restore].get("segment") == "prep"
    assert suspend < resume < restore < task_open < task_close < ended


def test_np0_red_prep_restore_of_closed_feed_needs_no_new_feed_segment(
    tmp_path, f1, prompt_tokenizer,
):
    source = _suspend_reusing_save_run(tmp_path / "closed-feed", f1)
    code, result, meta = _score_without_exit_assertion(source, f1, prompt_tokenizer)
    assert code == 0
    assert result["invalid_reasons"] == []
    assert result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True

    events = [json.loads(line) for line in (source / "events.jsonl").read_bytes().splitlines()]
    feed_close = next(i for i, row in enumerate(events) if row.get("event") == "segment-close" and row.get("segment") == "feed")
    save = next(i for i, row in enumerate(events) if row.get("event") == "save")
    suspend = next(i for i, row in enumerate(events) if row.get("event") == "suspend")
    resume = next(i for i, row in enumerate(events) if row.get("event") == "resume")
    restore = next(i for i, row in enumerate(events) if row.get("event") == "restore")
    task_open = next(i for i, row in enumerate(events) if row.get("event") == "segment-open" and row.get("segment") == "task")
    asked = next(i for i, row in enumerate(events) if row.get("event") == "asked")
    task_close = next(i for i, row in enumerate(events) if row.get("event") == "segment-close" and row.get("segment") == "task")
    ended = next(i for i, row in enumerate(events) if row.get("event") == "end")
    assert events[restore].get("segment") == "prep"
    assert feed_close < save < suspend < resume < restore < task_open < asked < task_close < ended

    rows = ledger.parse_metrics((source / "metrics.jsonl").read_bytes())
    feed_segments = [
        row for row in rows if row["row_type"] == "segment" and row["segment"] == "feed"
    ]
    assert len(feed_segments) == 1
    feed_key = feed_segments[0]["clock_id"], feed_segments[0]["segment_seq"]
    assert feed_key[0] != next(
        row["clock_id"] for row in rows if row["row_type"] == "segment" and row["segment"] == "task"
    )
    assert sum(
        row["row_type"] == "state" and row["segment"] == "feed"
        and (row["clock_id"], row["segment_seq"]) == feed_key and row["input_index"] is None
        for row in rows
    ) == 1


def test_np0_red_reopen_closed_feed_records_new_terminal_state_row(
    tmp_path, f1, prompt_tokenizer,
):
    harness = _np0_harness(tmp_path / "reopened", f1)
    with doubles.running(**harness.arguments) as client:
        client.ok("session_start", harness.payload)
        harness.feed(client, "in")
        client.ok("save", {"snapshot": "closed-feed"})
        client.ok("restore", {"snapshot": "closed-feed", "reopen": True})
        client.ok("end_feed")
        for item_id in harness.asked_in("in"):
            harness.ask(client, item_id)
        client.ok("shutdown")
    harness.write_carried()

    code, result, meta = _score_without_exit_assertion(harness.run, f1, prompt_tokenizer)
    assert code == 0
    assert result["invalid_reasons"] == []
    assert result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True

    events = [json.loads(line) for line in (harness.run / "events.jsonl").read_bytes().splitlines()]
    opens = [i for i, row in enumerate(events) if row.get("event") == "segment-open" and row.get("segment") == "feed"]
    closes = [i for i, row in enumerate(events) if row.get("event") == "segment-close" and row.get("segment") == "feed"]
    restore = next(i for i, row in enumerate(events) if row.get("event") == "restore")
    task_open = next(i for i, row in enumerate(events) if row.get("event") == "segment-open" and row.get("segment") == "task")
    ended = next(i for i, row in enumerate(events) if row.get("event") == "end")
    assert len(opens) == len(closes) == 2
    assert events[restore].get("segment") == "feed"
    assert opens[1] < restore < closes[1] < task_open < ended

    rows = ledger.parse_metrics((harness.run / "metrics.jsonl").read_bytes())
    feed_segments = [
        row for row in rows if row["row_type"] == "segment" and row["segment"] == "feed"
    ]
    assert len(feed_segments) == 2
    assert feed_segments[0]["clock_id"] == feed_segments[1]["clock_id"]
    assert feed_segments[0]["segment_seq"] + 1 == feed_segments[1]["segment_seq"]
    second_key = feed_segments[1]["clock_id"], feed_segments[1]["segment_seq"]
    restored_position, terminal_position = [
        position for position, row in enumerate(rows)
        if row["row_type"] == "state" and row["segment"] == "feed"
        and (row["clock_id"], row["segment_seq"]) == second_key and row["input_index"] is None
    ]
    assert restored_position == terminal_position - 1
    assert terminal_position == rows.index(feed_segments[1]) - 1


@pytest.mark.parametrize(
    "close", ["unended_shutdown", "end_feed_failure"],
    ids=["unended-shutdown", "failed-first-end-feed"],
)
def test_np0_red_unended_feed_close_has_no_terminal_state_row(
    tmp_path, f1, prompt_tokenizer, monkeypatch, close,
):
    harness = _np0_harness(tmp_path / close, f1)
    if close == "end_feed_failure":
        def fail_end_feed(_adapter):
            raise ContractError("INTERNAL", "scripted end_feed failure")

        monkeypatch.setattr(TransformerAdapter, "end_feed", fail_end_feed)

    pieces = harness.stream[:harness.cuts["in"]["pieces"]]
    with doubles.running(**harness.arguments) as client:
        client.ok("session_start", harness.payload)
        client.ok("experience_add", {"pieces": [_piece_row(harness, piece) for piece in pieces]})
        if close == "end_feed_failure":
            response = client.send("end_feed")
            assert response.error is not None
        client.ok("shutdown")
    harness.write_carried()

    code, result, meta = _score_without_exit_assertion(harness.run, f1, prompt_tokenizer)
    assert code == 3
    assert result["invalid_reasons"]
    assert meta["ledger_checks"]["made_texts"] is True
    done = json.loads((harness.run / records.DONE_NAME).read_bytes())
    assert done["status"] == "INVALID"
    events = [json.loads(line) for line in (harness.run / "events.jsonl").read_bytes().splitlines()]
    failures = [
        (i, row) for i, row in enumerate(events)
        if row.get("event") == "group-failed" and "end_feed" in row.get("reason", "")
    ]
    closed = next(
        i for i, row in enumerate(events)
        if row.get("event") == "segment-close" and row.get("segment") == "feed"
    )
    if close == "end_feed_failure":
        ((failure_index, _),) = failures
        assert failure_index < closed
    else:
        assert failures == []

    rows = ledger.parse_metrics((harness.run / "metrics.jsonl").read_bytes())
    (feed_segment,) = [
        row for row in rows if row["row_type"] == "segment" and row["segment"] == "feed"
    ]
    key = feed_segment["clock_id"], feed_segment["segment_seq"]
    assert not any(
        row["row_type"] == "state" and row["segment"] == "feed"
        and (row["clock_id"], row["segment_seq"]) == key and row["input_index"] is None
        for row in rows
    )


def test_np0_reopened_feed_can_suspend_with_only_the_restore_state_sample(
    tmp_path, f1, prompt_tokenizer,
):
    harness = _np0_harness(tmp_path / "reopened-suspension", f1)
    suspend_arguments = {
        **harness.arguments,
        "config": replace(harness.arguments["config"], on_shutdown="suspend"),
    }
    with doubles.running(**suspend_arguments) as client:
        client.ok("session_start", harness.payload)
        harness.feed(client, "in")
        client.ok("save", {"snapshot": "closed-feed"})
        client.ok("restore", {"snapshot": "closed-feed", "reopen": True})
        client.ok("shutdown")

    suspension = runtime_session.read_suspension(harness.run)
    assert suspension.event["snapshot"] == "closed-feed"
    reopened = suspension.rows[-1]
    assert reopened["row_type"] == "segment" and reopened["segment"] == "feed"
    reopened_key = reopened["clock_id"], reopened["segment_seq"]
    assert [row["row_type"] for row in suspension.rows
            if (row["clock_id"], row["segment_seq"]) == reopened_key] == ["state", "segment"]

    with doubles.running(**harness.arguments) as client:
        client.ok("session_start", harness.payload)
        client.ok("restore")
        client.ok("end_feed")
        for item_id in harness.asked_in("in"):
            assert harness.ask(client, item_id).error is None
        client.ok("shutdown")
    harness.write_carried()

    rows = ledger.parse_metrics((harness.run / "metrics.jsonl").read_bytes())
    assert sum(row["row_type"] == "segment" and row["segment"] == "feed" for row in rows) == 2
    code, result, meta = _score_without_exit_assertion(harness.run, f1, prompt_tokenizer)
    assert code == 0 and result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True


@pytest.mark.parametrize("change", ["restore-open", "rebuild"])
def test_np0_resumed_task_confirms_a_preceding_end_feed_sample(
    tmp_path, f1, prompt_tokenizer, change,
):
    harness = _np0_harness(tmp_path / "source", f1)
    suspend_arguments = {
        **harness.arguments,
        "config": replace(harness.arguments["config"], on_shutdown="suspend"),
    }
    piece = harness.stream[0]
    with doubles.running(**suspend_arguments) as client:
        client.ok("session_start", harness.payload)
        if change == "restore-open":
            client.ok("experience_add", {"pieces": [_piece_row(harness, piece)]})
            client.ok("save", {"snapshot": "open-feed"})
            client.ok("restore", {"snapshot": "open-feed"})
        else:
            harness.feed(client, "in")
            client.ok("source_retract", {"root_id": root_id(piece.piece_id, piece.text), "reopen": True})
        client.ok("end_feed")
        client.ok("save", {"snapshot": "closed-feed"})
        client.ok("shutdown")

    suspended = runtime_session.read_suspension(harness.run)
    assert suspended.event["snapshot"] == "closed-feed"
    sample, segment = suspended.rows[-2:]
    assert sample["row_type"] == "state" and sample["input_index"] is None
    assert segment["row_type"] == "segment" and segment["segment"] == "feed"
    assert segment["n_inputs"] == int(change == "restore-open")

    with doubles.running(**harness.arguments) as client:
        client.ok("session_start", harness.payload)
        client.ok("restore")
        client.ok("end_feed")
        for item_id in harness.asked_in("in"):
            assert harness.ask(client, item_id).error is None
        client.ok("shutdown")
    harness.write_carried()
    code, result, meta = _score_without_exit_assertion(harness.run, f1, prompt_tokenizer)
    assert code == 0 and result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True

    run = copy_run(harness.run, tmp_path / "missing-terminal-row")
    rows = ledger.parse_metrics((run / "metrics.jsonl").read_bytes())
    stop = len(suspended.rows)
    assert rows.pop(stop - 2) == sample
    _write_rebound_metrics(run, rows)
    prefix = b"".join((run / "metrics.jsonl").read_bytes().splitlines(keepends=True)[:stop - 1])

    def rebind_suspension(events):
        suspend = next(event for event in events if event["event"] == "suspend")
        suspend["metrics_sha256"] = canon.sha256_hex(prefix)
        return events

    _edit_jsonl(run / "events.jsonl", rebind_suspension)
    _rebind_suspend_prefix(run)
    _assert_integrity_rejected(*_score_without_exit_assertion(run, f1, prompt_tokenizer))


# Probability-mass bounds use the verified output width only for normalized generation.
def _np0_normalized_candidate_call(run, target):
    metric = _generation_call(run, target=target)
    raw = _raw_call_for_metric(run, metric)
    assert metric["call_kind"] == "generate"
    assert raw["token_ids"]
    assert len(raw["top_logprobs"][0]) == 5
    assert raw["top_logprobs"][0][0][0] == raw["token_ids"][0]
    return metric, raw


def _np0_natural_cpu_candidate_run(root, world, model_dir):
    from transformers import AutoTokenizer
    from fcl.runtime.backend.loader import open_backend

    model_dir = Path(model_dir)
    tokenizer = AutoTokenizer.from_pretrained(model_dir, local_files_only=True)
    harness = _np0_harness(root, world, tiers=("in",))

    def open_real_backend(spec, meter, *, model_dir=None, raw_sink=None, before_op=None):
        return open_backend(
            spec, meter, model_dir=model_dir, raw_sink=raw_sink, before_op=before_op,
        )

    harness.arguments["config"] = replace(
        harness.arguments["config"], model_dir=str(model_dir),
    )
    harness.arguments["open_backend"] = open_real_backend
    harness.payload = {**harness.payload, "base": "local:fcl-tests/random-init-tiny"}
    return harness.play(), len(tokenizer)


@pytest.fixture(scope="module")
def _cpu_natural_candidate_source(tmp_path_factory, f1, _np0_red_real_cpu_model):
    return _np0_natural_cpu_candidate_run(
        tmp_path_factory.mktemp("cpu-natural-candidate-source"), f1, _np0_red_real_cpu_model,
    )


def _np0_normalized_candidate_rewrite_first_row(run, metric, scores):
    assert len(scores) == 5

    def change(rows):
        raw = next(row for row in rows if row["call_index"] == metric["call_index"])
        top = raw["top_logprobs"][0]
        assert len(top) == len(scores)
        for pair, value in zip(top, scores, strict=True):
            pair[1] = value
        return rows

    _edit_jsonl(run / integrity.CALLS_NAME, change)
    relist(run)
    return _raw_call_for_metric(run, metric)


def _np0_normalized_candidate_rewrite_last_score(run, metric, value):
    def change(rows):
        raw = next(row for row in rows if row["call_index"] == metric["call_index"])
        top = raw["top_logprobs"][0]
        assert len(top) == 5
        assert top[-2][1] >= value
        top[-1][1] = value
        return rows

    _edit_jsonl(run / integrity.CALLS_NAME, change)
    relist(run)
    return _raw_call_for_metric(run, metric)


def _np0_normalized_candidate_bounds(raw, output_size):
    import math

    scores = [pair[1] for pair in raw["top_logprobs"][0]]
    mass = math.fsum(math.exp(value) for value in scores)
    upper = mass + (output_size - len(scores)) * math.exp(scores[-1])
    return mass, upper


def _np0_normalized_candidate_expect_mass_error(raw, metric, *, output_size, completed):
    with pytest.raises(FormatError) as caught:
        integrity._np0_validate_raw_call(
            raw, metric, completed=completed, max_new_tokens=None,
            output_size=output_size, check_probability_mass=True,
        )
    assert caught.value.message == "np0 generate raw fields differ from their metric row"


@pytest.mark.parametrize("target", ["abstraction", "answer"], ids=["feed", "task"])
def test_np0_normalized_candidate_impossible_tail_is_rejected(
    tmp_path, f1, _cpu_natural_candidate_source, _np0_red_real_cpu_model, target,
):
    source, output_size = _cpu_natural_candidate_source
    run = copy_run(source, tmp_path)
    code, baseline, baseline_meta = _score_without_exit_assertion(
        run, f1, _np0_red_real_cpu_model,
    )
    assert code == 0
    assert baseline["invalid_reasons"] == [] and baseline["ledger_match"] is True
    assert baseline_meta["ledger_checks"]["made_texts"] is True
    metric, original = _np0_normalized_candidate_call(run, target)
    original_mass, original_upper = _np0_normalized_candidate_bounds(original, output_size)
    assert original["top_logprobs"][0][-1][1] == pytest.approx(-6.24, abs=0.1)
    assert original_upper == pytest.approx(1.36, abs=0.2)
    assert original_mass < 1.0

    raw = _np0_normalized_candidate_rewrite_last_score(run, metric, -20.0)
    mass, upper = _np0_normalized_candidate_bounds(raw, output_size)
    assert raw["top_logprobs"][0][-1][1] == -20.0
    assert mass == pytest.approx(0.0081, abs=0.002)
    assert upper == pytest.approx(0.0081, abs=0.002)
    _np0_normalized_candidate_expect_mass_error(
        raw, metric, output_size=output_size, completed=True,
    )

    code, result, meta = _score_without_exit_assertion(run, f1, _np0_red_real_cpu_model)
    _assert_integrity_rejected(code, result, meta)


def test_np0_normalized_candidate_finite_failed_prefix_cannot_have_impossible_mass(
    tmp_path, f1, _cpu_failed_prefix_source, _np0_red_real_cpu_model,
):
    import math

    source, output_size = _cpu_failed_prefix_source
    run = copy_run(source, tmp_path)
    code, baseline, baseline_meta = _score_without_exit_assertion(
        run, f1, _np0_red_real_cpu_model,
    )
    assert code == 0
    assert baseline["invalid_reasons"] == [] and baseline["ledger_match"] is True
    assert baseline_meta["question_difference"]["kind"] == "ask-failed"
    metric = next(
        row for row in ledger.parse_metrics((run / integrity.METRICS_NAME).read_bytes())
        if row["row_type"] == "call" and row["segment"] == "task"
        and row["call_kind"] == "generate" and row["n_forward"] == row["tokens_out"] + 1
    )
    original = _raw_call_for_metric(run, metric)
    assert len(original["top_logprobs"][0]) == 5
    assert metric["tokens_out"] == 3 and metric["n_forward"] == 4
    assert all(pair[1] is not None for top in original["top_logprobs"] for pair in top)
    assert original["top_logprobs"][0][0][1] == 0.0

    scores = [pair[1] for pair in original["top_logprobs"][0]]
    assert scores[-1] < -20.0 and all(value <= 0.0 for value in scores[1:])
    scores[0] = -1.0
    raw = _np0_normalized_candidate_rewrite_first_row(run, metric, scores)
    mass, upper = _np0_normalized_candidate_bounds(raw, output_size)
    assert mass < 1.0 - 1e-4
    assert upper == pytest.approx(math.exp(-1.0), abs=2e-7)
    _np0_normalized_candidate_expect_mass_error(
        raw, metric, output_size=output_size, completed=False,
    )

    code, result, meta = _score_without_exit_assertion(run, f1, _np0_red_real_cpu_model)
    _assert_integrity_rejected(code, result, meta)


def test_np0_normalized_candidate_probability_drop_to_minus_one_is_rejected(
    tmp_path, f1, _cpu_candidate_source, _np0_red_real_cpu_model,
):
    import math

    source, output_size = _cpu_candidate_source
    run = copy_run(source, tmp_path)
    metric, original = _np0_normalized_candidate_call(run, "answer")
    scores = [pair[1] for pair in original["top_logprobs"][0]]
    assert scores[0] == 0.0
    assert scores[-1] < -20.0 and all(value <= 0.0 for value in scores[1:])
    scores[0] = -1.0

    raw = _np0_normalized_candidate_rewrite_first_row(run, metric, scores)
    mass, upper = _np0_normalized_candidate_bounds(raw, output_size)
    assert raw["top_logprobs"][0][0][1] == -1.0
    assert upper == pytest.approx(math.exp(-1.0), abs=2e-7)
    _np0_normalized_candidate_expect_mass_error(
        raw, metric, output_size=output_size, completed=True,
    )

    code, result, meta = _score_without_exit_assertion(run, f1, _np0_red_real_cpu_model)
    _assert_integrity_rejected(code, result, meta)


def test_np0_normalized_candidate_original_cpu_output_remains_valid(
    tmp_path, f1, _cpu_natural_candidate_source, _np0_red_real_cpu_model,
):
    source, output_size = _cpu_natural_candidate_source
    run = copy_run(source, tmp_path)
    metric, raw = _np0_normalized_candidate_call(run, "answer")
    mass, upper = _np0_normalized_candidate_bounds(raw, output_size)
    assert raw["top_logprobs"][0][-1][1] == pytest.approx(-6.24, abs=0.1)
    assert upper == pytest.approx(1.36, abs=0.2)
    code, result, meta = _score_without_exit_assertion(run, f1, _np0_red_real_cpu_model)
    assert code == 0
    assert result["invalid_reasons"] == [] and result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True


@pytest.mark.parametrize("target", ["abstraction", "answer"], ids=["feed", "task"])
@pytest.mark.parametrize("control", ["minus-six-four", "near-uniform"], ids=["minus-6-4", "near-uniform"])
def test_np0_normalized_candidate_feasible_tail_controls_remain_valid(
    tmp_path, f1, _cpu_natural_candidate_source, _np0_red_real_cpu_model, target, control,
):
    import math

    source, output_size = _cpu_natural_candidate_source
    run = copy_run(source, tmp_path)
    metric, _ = _np0_normalized_candidate_call(run, target)
    if control == "minus-six-four":
        raw = _np0_normalized_candidate_rewrite_last_score(run, metric, -6.4)
    else:
        base = -math.log(output_size)
        delta = math.log1p(0.0025)
        scores = [base + delta + 3e-9, base + delta + 2e-9, base + delta + 1e-9, base + delta, base]
        raw = _np0_normalized_candidate_rewrite_first_row(run, metric, scores)
    mass, upper = _np0_normalized_candidate_bounds(raw, output_size)
    assert mass <= 1.0 + 1e-4
    assert upper >= 1.0 - 1e-4
    if control == "minus-six-four":
        assert upper == pytest.approx(1.1646, abs=0.05)
    else:
        assert upper == pytest.approx(1.000014285714286, abs=1e-10)

    code, result, meta = _score_without_exit_assertion(run, f1, _np0_red_real_cpu_model)
    assert code == 0
    assert result["invalid_reasons"] == [] and result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True


def test_np0_normalized_candidate_full_width_uses_mass_tolerance(
    _cpu_candidate_source,
):
    import math

    source, _ = _cpu_candidate_source
    metric = _generation_call(source, target="answer")
    original = _raw_call_for_metric(source, metric)
    template = json.loads(canon.json_bytes(original))
    metric_row = json.loads(canon.json_bytes(metric))
    weights = [0.4, 0.3, 0.15, 0.1, 0.05]

    def full_width_raw(total):
        raw = json.loads(canon.json_bytes(template))
        raw["token_ids"] = [0] * len(raw["token_ids"])
        raw["top_logprobs"] = [
            [[token_id, math.log(weight * total)] for token_id, weight in enumerate(weights)]
            for _ in raw["token_ids"]
        ]
        return raw

    within_tolerance = full_width_raw(1.0 - 5e-5)
    integrity._np0_validate_raw_call(
        within_tolerance, metric_row, completed=True, max_new_tokens=None,
        output_size=5, check_probability_mass=True,
    )

    below_tolerance = full_width_raw(1.0 - 2e-4)
    _np0_normalized_candidate_expect_mass_error(
        below_tolerance, metric_row, output_size=5, completed=True,
    )


def test_np0_normalized_candidate_unknown_width_keeps_partial_mass_unverified(
    _cpu_natural_candidate_source,
):
    source, _ = _cpu_natural_candidate_source
    metric = _generation_call(source, target="answer")
    raw = json.loads(canon.json_bytes(_raw_call_for_metric(source, metric)))
    values = [-1.0, -7.0, -8.0, -9.0, -20.0]
    for pair, value in zip(raw["top_logprobs"][0], values, strict=True):
        pair[1] = value

    integrity._np0_validate_raw_call(
        raw, metric, completed=True, max_new_tokens=None,
        output_size=None, check_probability_mass=True,
    )


def test_np0_normalized_candidate_unverified_backend_keeps_ranked_scores(
    tmp_path, f1, np0_run, prompt_tokenizer,
):
    run = copy_run(np0_run, tmp_path)
    metric, _ = _np0_normalized_candidate_call(run, "answer")
    raw = _np0_normalized_candidate_rewrite_first_row(
        run, metric, [-1.0, -7.0, -8.0, -9.0, -20.0],
    )
    assert raw["top_logprobs"][0][0][0] == raw["token_ids"][0]
    result, meta = _score(run, f1, prompt_tokenizer)
    assert result["invalid_reasons"] == [] and result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True


def _np0_reopened_feed_save_real_run(root, world, model_dir, case):
    from fcl.runtime.backend.loader import open_backend

    model_dir = Path(model_dir)
    harness = _np0_harness(root, world, tiers=("in",))
    harness.payload = {**harness.payload, "base": "local:test/model"}
    opened = []

    def open_real_backend(spec, meter, *, model_dir=None, raw_sink=None, before_op=None):
        backend = open_backend(
            spec, meter, model_dir=model_dir, raw_sink=raw_sink, before_op=before_op,
        )
        assert backend.spec.device == "cpu"
        assert type(backend).__name__ == "TorchBackend"
        opened.append(type(backend).__name__)
        return backend

    base_arguments = {
        **harness.arguments,
        "config": replace(harness.arguments["config"], model_dir=str(model_dir)),
        "open_backend": open_real_backend,
    }
    suspend_arguments = {
        **base_arguments,
        "config": replace(base_arguments["config"], on_shutdown="suspend"),
    }

    with doubles.running(**suspend_arguments) as client:
        client.ok("session_start", harness.payload)
        if case == "unended_auto":
            piece = harness.stream[0]
            client.ok("experience_add", {"pieces": [_piece_row(harness, piece)]})
            client.ok("save", {"snapshot": "initial-unended"})
            client.ok("save", {"snapshot": "newer-unended"})
            client.ok("restore", {"snapshot": "initial-unended", "reopen": True})
        else:
            harness.feed(client, "in")
            client.ok("save", {"snapshot": "initial-closed"})
            if case == "closed_older_auto":
                client.ok("save", {"snapshot": "newer-closed"})
                client.ok("restore", {"snapshot": "initial-closed", "reopen": True})
            elif case == "rebuild_auto":
                client.ok("restore", {"snapshot": "initial-closed", "reopen": True})
                piece = harness.stream[0]
                client.ok("source_retract", {
                    "root_id": root_id(piece.piece_id, piece.text), "reopen": True,
                })
            elif case in {"named", "unnamed"}:
                client.ok("restore", {"snapshot": "initial-closed", "reopen": True})
                client.ok("end_feed")
                if case == "named":
                    client.ok("save", {"snapshot": "reopened-closed"})
                else:
                    client.ok("save", {})
            elif case == "reuse":
                client.ok("restore", {"snapshot": "initial-closed", "reopen": True})
            else:
                raise AssertionError(case)
        client.ok("shutdown")

    suspension = runtime_session.read_suspension(harness.run)
    with doubles.running(**base_arguments) as client:
        client.ok("session_start", harness.payload)
        client.ok("restore")
        client.ok("end_feed")
        (item_id,) = harness.asked_in("in")
        assert harness.ask(client, item_id).error is None
        client.ok("shutdown")
    harness.write_carried()

    assert len(opened) == 2
    return harness, suspension


def _np0_reopened_feed_save_bundle(harness, snapshot):
    path = harness.root / "state" / harness.run_id / "snapshots" / f"{snapshot}.json"
    return json.loads(path.read_bytes())


@pytest.mark.parametrize(
    "case",
    ["named", "unnamed", "reuse", "closed_older_auto", "unended_auto", "rebuild_auto"],
    ids=[
        "red-named-save",
        "red-unnamed-save",
        "control-reuse-snapshot",
        "control-closed-older-auto-save",
        "control-unended-auto-save",
        "control-rebuild-auto-save",
    ],
)
def test_np0_reopened_feed_save_requires_final_state_row(
    tmp_path, f1, _np0_red_real_cpu_model, case,
):
    harness, suspension = _np0_reopened_feed_save_real_run(
        tmp_path / case, f1, _np0_red_real_cpu_model, case,
    )
    code, result, meta = _score_without_exit_assertion(
        harness.run, f1, _np0_red_real_cpu_model,
    )
    assert code == 0
    assert result["invalid_reasons"] == []
    assert result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True
    if case in {"named", "unnamed"}:
        assert meta["stream_match"] is True
        assert meta["question_match"] is True

    events = [
        json.loads(line) for line in (harness.run / "events.jsonl").read_bytes().splitlines()
    ]
    saves = [event for event in events if event.get("event") == "save"]
    (suspend_event,) = [event for event in events if event.get("event") == "suspend"]
    assert suspension.event["bundle_sha256"] == suspend_event["bundle_sha256"]
    if case == "named":
        assert [event["snapshot"] for event in saves] == [
            "initial-closed", "reopened-closed",
        ]
    elif case == "unnamed":
        assert [event["snapshot"] for event in saves[:1]] == ["initial-closed"]
        assert len(saves) == 2 and saves[-1]["snapshot"].startswith("auto-")
    elif case == "reuse":
        assert [event["snapshot"] for event in saves] == ["initial-closed"]
    elif case == "closed_older_auto":
        assert [event["snapshot"] for event in saves[:2]] == [
            "initial-closed", "newer-closed",
        ]
        assert len(saves) == 3 and saves[-1]["snapshot"].startswith("auto-")
    elif case == "unended_auto":
        assert [event["snapshot"] for event in saves[:2]] == [
            "initial-unended", "newer-unended",
        ]
        assert len(saves) == 3 and saves[-1]["snapshot"].startswith("auto-")
    else:
        assert [event["snapshot"] for event in saves[:1]] == ["initial-closed"]
        assert len(saves) == 2 and saves[-1]["snapshot"].startswith("auto-")
    (suspend_save,) = [
        event for event in saves
        if event["bundle_sha256"] == suspend_event["bundle_sha256"]
    ]
    assert suspend_save["snapshot"] == suspend_event["snapshot"]
    bundle = _np0_reopened_feed_save_bundle(harness, suspend_event["snapshot"])
    assert bundle["feed_ended"] is (case not in {"unended_auto", "rebuild_auto"})

    before_resume = list(suspension.rows)
    suspended_feed_segments = [
        row for row in before_resume
        if row["row_type"] == "segment" and row["segment"] == "feed"
    ]
    expected_suspended_segments = 1 if case == "unended_auto" else 2
    assert len(suspended_feed_segments) == expected_suspended_segments
    if case == "unended_auto":
        key = suspended_feed_segments[0]["clock_id"], suspended_feed_segments[0]["segment_seq"]
        feed_states = [
            row for row in before_resume
            if row["row_type"] == "state" and row["segment"] == "feed"
            and (row["clock_id"], row["segment_seq"]) == key
        ]
        assert len(feed_states) == 2
        assert feed_states[0]["input_index"] is not None
        assert feed_states[1]["input_index"] is None
    else:
        reopened_key = (
            suspended_feed_segments[-1]["clock_id"], suspended_feed_segments[-1]["segment_seq"],
        )
        reopened_states = [
            (index, row) for index, row in enumerate(before_resume)
            if row["row_type"] == "state" and row["segment"] == "feed"
            and (row["clock_id"], row["segment_seq"]) == reopened_key
            and row["input_index"] is None
        ]
        expected_states = 2 if case in {"named", "unnamed", "rebuild_auto"} else 1
        assert len(reopened_states) == expected_states
        if case in {"named", "unnamed"}:
            terminal_position, terminal_row = reopened_states[-1]
            assert terminal_position == 8
            assert terminal_position == before_resume.index(suspended_feed_segments[-1]) - 1
        elif case == "rebuild_auto":
            rebuild_events = [
                event for event in events
                if event.get("event") == "rebuild" and event.get("segment") == "feed"
            ]
            assert len(rebuild_events) == 1
            assert reopened_states[-1][0] < before_resume.index(suspended_feed_segments[-1])
        else:
            terminal_row = None

    resumes = [event for event in events if event.get("event") == "resume"]
    prep_restores = [
        event for event in events
        if event.get("event") == "restore" and event.get("segment") == "prep"
    ]
    task_opens = [
        event for event in events
        if event.get("event") == "segment-open" and event.get("segment") == "task"
    ]
    asks = [event for event in events if event.get("event") == "asked"]
    task_closes = [
        event for event in events
        if event.get("event") == "segment-close" and event.get("segment") == "task"
    ]
    ends = [event for event in events if event.get("event") == "end"]
    assert len(resumes) == len(prep_restores) == len(task_opens) == len(asks) == 1
    assert len(task_closes) == len(ends) == 1
    assert events.index(resumes[0]) < events.index(prep_restores[0]) < events.index(
        task_opens[0]
    ) < events.index(asks[0]) < events.index(task_closes[0]) < events.index(ends[0])

    if case not in {"named", "unnamed"}:
        return

    run = copy_run(harness.run, tmp_path / "missing-final-state")
    original_events = [
        json.loads(line) for line in (run / "events.jsonl").read_bytes().splitlines()
    ]
    changed = ledger.parse_metrics((run / "metrics.jsonl").read_bytes())
    assert changed.pop(terminal_position) == terminal_row
    _write_rebound_metrics(run, changed)
    prefix_count = len(suspension.rows) - 1
    metric_lines = (run / "metrics.jsonl").read_bytes().splitlines(keepends=True)
    prefix = b"".join(metric_lines[:prefix_count])

    def rebind_first_suspend(rows):
        event = next(row for row in rows if row.get("event") == "suspend")
        event["metrics_sha256"] = canon.sha256_hex(prefix)
        return rows

    _edit_jsonl(run / "events.jsonl", rebind_first_suspend)
    _rebind_suspend_prefix(run)
    integrity.check_done_files(integrity.open_run(run), records.read_done(run))
    rebound_events = [
        json.loads(line) for line in (run / "events.jsonl").read_bytes().splitlines()
    ]
    changed_fields = {
        (new.get("event"), key)
        for old, new in zip(original_events, rebound_events, strict=True)
        for key in old.keys() | new.keys()
        if old.get(key) != new.get(key)
    }
    assert changed_fields == {
        ("suspend", "metrics_sha256"), ("end", "metrics_sha256"),
    }

    code, result, meta = _score_without_exit_assertion(run, f1, _np0_red_real_cpu_model)
    assert code == 3
    assert any(
        "np0 end_feed has no final feed state row" in reason
        for reason in result["invalid_reasons"]
    )
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


# Partial candidate integrity regressions use the production CPU backend.
def _np0_partial_candidates_run(root, world, model_dir):
    from transformers import AutoTokenizer
    from fcl.runtime.backend.loader import open_backend
    from fcl.contracts.errors import INTERNAL

    model_dir = Path(model_dir)
    tokenizer = AutoTokenizer.from_pretrained(model_dir, local_files_only=True)
    vocab_size = len(tokenizer)
    eos_id = tokenizer.eos_token_id
    pad_id = tokenizer.pad_token_id
    answer_ids = tokenizer.encode("Answer: Barney", add_special_tokens=False)
    assert type(eos_id) is int and 0 <= eos_id < vocab_size
    assert type(pad_id) is int and 0 <= pad_id < vocab_size
    assert len(answer_ids) <= 6 and eos_id not in answer_ids
    assert vocab_size == 700 and vocab_size - 1 not in answer_ids
    answer_ids = [*answer_ids, *([pad_id] * (6 - len(answer_ids)))]
    assert tokenizer.decode(
        answer_ids, skip_special_tokens=True, clean_up_tokenization_spaces=False,
    ).lstrip() == "Answer: Barney"

    harness = _np0_harness(root, world, tiers=("in",))
    tier = harness.tiers[0]
    item_id = harness.asked_in(tier)[0]
    question_text = harness.questions[item_id].question
    active = {"answer": False, "position": 0, "attempt": 0, "failure_seen": False}
    handles = []

    def open_real_backend(spec, meter, *, model_dir=None, raw_sink=None, before_op=None):
        backend = open_backend(
            spec, meter, model_dir=model_dir, raw_sink=raw_sink, before_op=before_op,
        )

        def force_logits(module, args, kwargs, output):
            input_ids = kwargs.get("input_ids")
            if input_ids is None and args:
                input_ids = args[0]
            assert input_ids is not None
            if input_ids.shape[-1] > 1:
                prompt = tokenizer.decode(
                    input_ids[0].tolist(), skip_special_tokens=False,
                    clean_up_tokenization_spaces=False,
                )
                active["answer"] = question_text in prompt
                active["position"] = 0
                if active["answer"]:
                    active["attempt"] += 1
            if not active["answer"]:
                return output

            active["position"] += 1
            position = active["position"]
            if active["attempt"] == 2 and position == 1:
                active["failure_seen"] = True
                output.logits.fill_(float("-inf"))
                for token_id, value in zip(
                    (100, 101, 102, 103), (1000.0, 999.0, 998.0, 997.0), strict=True,
                ):
                    output.logits[..., token_id] = value
                return output

            chosen_id = eos_id if position == 7 else answer_ids[position - 1]
            output.logits.fill_(-1000.0)
            output.logits[..., chosen_id] = 1000.0
            candidate_id = vocab_size - 1
            if chosen_id != candidate_id:
                output.logits[..., candidate_id] = 900.0
            return output

        handles.append(backend._model.register_forward_hook(force_logits, with_kwargs=True))
        return backend

    harness.arguments["config"] = replace(
        harness.arguments["config"], model_dir=str(model_dir),
    )
    harness.arguments["open_backend"] = open_real_backend
    harness.payload = {**harness.payload, "base": "local:fcl-tests/random-init-tiny"}

    def ask_twice(client, asked_item_id):
        first = harness.ask(client, asked_item_id)
        second = harness.ask(client, asked_item_id)
        assert first.error is None
        assert second.error is not None and second.error.code == INTERNAL

    try:
        run = harness.play(ask=ask_twice)
    finally:
        for handle in handles:
            handle.remove()
    assert active["failure_seen"] is True
    return run, vocab_size


def _np0_partial_candidates_failed_call(run):
    metrics = ledger.parse_metrics((run / integrity.METRICS_NAME).read_bytes())
    failed = [
        row for row in metrics
        if row["row_type"] == "call" and row["call_kind"] == "generate"
        and row["segment"] == "task" and row["ask_index"] == 2
    ]
    assert len(failed) == 1
    metric = failed[0]
    assert 1 <= metric["tokens_out"] == metric["n_forward"] <= 40
    raw = _raw_call_for_metric(run, metric)
    assert len(raw["token_ids"]) == metric["tokens_out"]
    assert len(raw["top_logprobs"]) == metric["tokens_out"]
    return metric, raw


@pytest.fixture(scope="module")
def _np0_partial_candidates_mixed_source(
    tmp_path_factory, f1, _np0_red_real_cpu_model,
):
    return _np0_partial_candidates_run(
        tmp_path_factory.mktemp("partial-candidates-mixed"), f1, _np0_red_real_cpu_model,
    )


def test_np0_partial_candidates_mixed_null_failed_prefix_is_accepted(
    f1, _np0_red_real_cpu_model, _np0_partial_candidates_mixed_source,
):
    run, _ = _np0_partial_candidates_mixed_source
    code, result, meta = _score_without_exit_assertion(
        run, f1, _np0_red_real_cpu_model,
    )
    assert code == 0
    assert result["invalid_reasons"] == []
    assert result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True
    assert meta["question_match"] is False
    assert meta["question_difference"]["kind"] == "ask-failed"

    failed, raw = _np0_partial_candidates_failed_call(run)
    top = raw["top_logprobs"][0]
    finite = [pair for pair in top if pair[1] is not None]
    nulls = [pair for pair in top if pair[1] is None]
    assert failed["ask_index"] == 2
    assert len(top) == 5 and len(finite) == 4 and len(nulls) == 1
    assert [pair[0] for pair in finite] == [100, 101, 102, 103]
    assert all(pair[1] <= 0.0 for pair in finite)
    assert len({pair[0] for pair in top}) == 5
    assert raw["token_ids"][0] == top[0][0]


@pytest.mark.parametrize(
    "mutation",
    [
        "positive-score", "duplicate-finite-id", "duplicate-null-id",
        "reversed-finite-order", "finite-tie-wrong-id-order", "finite-mass-over-one",
    ],
    ids=[
        "positive-finite-score-with-null", "duplicate-finite-id-with-null",
        "duplicate-null-pair-id", "reversed-finite-order-with-null",
        "finite-tie-lower-id-order-with-null", "finite-mass-over-one-with-null",
    ],
)
def test_np0_partial_candidates_rejects_tampered_finite_subset(
    tmp_path, f1, _np0_red_real_cpu_model, _np0_partial_candidates_mixed_source, mutation,
):
    import math

    source, _ = _np0_partial_candidates_mixed_source
    run = copy_run(source, tmp_path / mutation)
    partial, _ = _np0_partial_candidates_failed_call(run)

    def change_candidates(rows):
        raw = next(row for row in rows if row["call_index"] == partial["call_index"])
        top = raw["top_logprobs"][0]
        finite = [pair for pair in top if pair[1] is not None]
        nulls = [pair for pair in top if pair[1] is None]
        assert len(finite) == 4 and len(nulls) == 1
        if mutation == "positive-score":
            finite[0][1] = 1.0
        elif mutation == "duplicate-finite-id":
            finite[1][0] = finite[0][0]
        elif mutation == "duplicate-null-id":
            nulls[0][0] = finite[2][0]
        elif mutation == "reversed-finite-order":
            finite[0][1], finite[1][1] = finite[1][1], finite[0][1]
        elif mutation == "finite-tie-wrong-id-order":
            finite[1][0], finite[2][0] = finite[2][0], finite[1][0]
            finite[1][1] = finite[2][1]
        elif mutation == "finite-mass-over-one":
            finite[0][1] = 0.0
            finite[1][1] = 0.0
        else:
            raise AssertionError(mutation)
        return rows

    _edit_jsonl(run / integrity.CALLS_NAME, change_candidates)
    relist(run)
    _, changed = _np0_partial_candidates_failed_call(run)
    if mutation == "finite-mass-over-one":
        mass = math.fsum(
            math.exp(pair[1]) for pair in changed["top_logprobs"][0]
            if pair[1] is not None
        )
        assert mass > 1.0

    code, result, meta = _score_without_exit_assertion(
        run, f1, _np0_red_real_cpu_model,
    )
    _assert_integrity_rejected(code, result, meta)
    assert set(result["invalid_reasons"]) == {
        "장부 대조 made_texts: np0 generate raw fields differ from their metric row",
        LEDGER_MISMATCH,
    }


def test_np0_partial_candidates_sort_is_stable_around_nan_ties_and_negative_infinity():
    import math
    import torch

    scores = torch.tensor(
        [float("nan"), math.log(0.25), math.log(0.5), math.log(0.25), float("-inf")],
        dtype=torch.float64,
    )
    ordered, indices = torch.sort(scores, descending=True, stable=True)
    assert indices.tolist() == [0, 2, 1, 3, 4]
    assert torch.isnan(ordered[0]) and torch.isneginf(ordered[-1])
    assert indices[2:4].tolist() == [1, 3]
    finite = [float(value) for value in ordered if math.isfinite(float(value))]
    assert finite == sorted(finite, reverse=True)
    assert math.fsum(math.exp(value) for value in finite) == pytest.approx(1.0, abs=1e-12)


def _np0_feed_state_proof_run(root, world, model_dir, case):
    from fcl.runtime.backend.loader import open_backend

    model_dir = Path(model_dir)
    harness = _np0_harness(root, world, tiers=("in",))
    opened = []

    def open_real_backend(spec, meter, *, model_dir=None, raw_sink=None, before_op=None):
        backend = open_backend(
            spec, meter, model_dir=model_dir, raw_sink=raw_sink, before_op=before_op,
        )
        assert backend.spec.device == "cpu"
        assert type(backend).__name__ == "TorchBackend"
        opened.append(type(backend).__name__)
        return backend

    config = harness.arguments["config"]
    if case == "old-restore-midopen-input-suspend":
        # An unbounded session can add a new input to the already closed tier.
        config = RunConfig()
        harness.payload["seeds"] = {**harness.payload["seeds"], "world_seed": None}
    base_arguments = {
        **harness.arguments,
        "config": replace(config, model_dir=str(model_dir)),
        "open_backend": open_real_backend,
    }
    suspend_arguments = {
        **base_arguments,
        "config": replace(base_arguments["config"], on_shutdown="suspend"),
    }
    harness.arguments = base_arguments
    harness.payload = {**harness.payload, "base": "local:test/fixture"}

    with doubles.running(**suspend_arguments) as client:
        client.ok("session_start", harness.payload)
        if case in {
            "restore-midopen-final-save", "restore-midopen-direct-suspend",
            "double-unnamed-save", "reused-auto-name", "older-save-restore-direct-suspend",
        }:
            harness.feed(client, "in")
            if case == "reused-auto-name":
                client.ok("save", {"snapshot": "auto-1"})
                client.ok("save", {"snapshot": "newer-closed"})
                client.ok("restore", {"snapshot": "auto-1", "reopen": True})
                client.ok("end_feed")
                client.ok("save", {"snapshot": "auto-1"})
            else:
                client.ok("save", {"snapshot": "initial-closed"})
                if case in {"double-unnamed-save", "older-save-restore-direct-suspend"}:
                    client.ok("save", {"snapshot": "newer-closed"})
                client.ok("restore", {"snapshot": "initial-closed", "reopen": True})
                if case in {"restore-midopen-final-save", "restore-midopen-direct-suspend"}:
                    client.ok("save", {"snapshot": "mid-open"})
                    if case == "restore-midopen-final-save":
                        client.ok("end_feed")
                        client.ok("save", {})
                elif case == "double-unnamed-save":
                    client.ok("end_feed")
                    client.ok("save", {})
                    client.ok("save", {})
        elif case == "single-input-midopen-suspend":
            client.ok("experience_add", {"pieces": [_piece_row(harness, harness.stream[0])]})
            client.ok("save", {"snapshot": "mid-open"})
        elif case == "old-restore-midopen-input-suspend":
            first_piece, second_piece = harness.stream[:2]
            client.ok("experience_add", {"pieces": [_piece_row(harness, first_piece)]})
            client.ok("end_feed")
            client.ok("save", {"snapshot": "initial-closed"})
            client.ok("save", {"snapshot": "newer-closed"})
            client.ok("restore", {"snapshot": "initial-closed", "reopen": True})
            client.ok("save", {"snapshot": "mid-open"})
            client.ok("experience_add", {"pieces": [_piece_row(harness, second_piece)]})
        else:
            raise AssertionError(case)
        client.ok("shutdown")

    suspension = runtime_session.read_suspension(harness.run)
    if case == "old-restore-midopen-input-suspend":
        assert len(opened) == 1
        return harness.run, suspension
    with doubles.running(**base_arguments) as client:
        client.ok("session_start", harness.payload)
        client.ok("restore")
        client.ok("end_feed")
        (item_id,) = harness.asked_in("in")
        assert harness.ask(client, item_id).error is None
        client.ok("shutdown")
    harness.write_carried()

    assert len(opened) == 2
    return harness.run, suspension


def _np0_assert_valid_feed_state_proof(run, world, tokenizer):
    code, result, meta = _score_without_exit_assertion(run, world, tokenizer)
    assert code == 0
    assert result["invalid_reasons"] == []
    assert result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True
    assert meta["stream_match"] is True
    assert meta["question_match"] is True


def _np0_delete_reopened_terminal_row_and_rebind(run, suspension):
    original_events = [
        json.loads(line) for line in (run / "events.jsonl").read_bytes().splitlines()
    ]
    changed = ledger.parse_metrics((run / integrity.METRICS_NAME).read_bytes())
    assert len(changed) > 8
    terminal = changed[8]
    assert terminal["row_type"] == "state"
    assert terminal["segment"] == "feed"
    assert terminal["input_index"] is None
    assert suspension.rows[8] == terminal
    assert changed.pop(8) == terminal
    _write_rebound_metrics(run, changed)

    prefix_count = len(suspension.rows) - 1
    metric_lines = (run / integrity.METRICS_NAME).read_bytes().splitlines(keepends=True)
    assert len(metric_lines) >= prefix_count
    prefix = b"".join(metric_lines[:prefix_count])

    def rebind_first_suspend(events):
        event = next(row for row in events if row.get("event") == "suspend")
        event["metrics_sha256"] = canon.sha256_hex(prefix)
        return events

    _edit_jsonl(run / "events.jsonl", rebind_first_suspend)
    _rebind_suspend_prefix(run)
    integrity.check_done_files(integrity.open_run(run), records.read_done(run))
    rebound_events = [
        json.loads(line) for line in (run / "events.jsonl").read_bytes().splitlines()
    ]
    changed_fields = {
        (new.get("event"), key)
        for old, new in zip(original_events, rebound_events, strict=True)
        for key in old.keys() | new.keys()
        if old.get(key) != new.get(key)
    }
    assert changed_fields == {
        ("suspend", "metrics_sha256"), ("end", "metrics_sha256"),
    }


@pytest.mark.parametrize(
    "case",
    ["restore-midopen-final-save", "double-unnamed-save", "reused-auto-name"],
    ids=[
        "restore-initial-closed-save-midopen-end-feed-save-unnamed",
        "restore-initial-closed-end-feed-two-unnamed-saves",
        "overwrite-reused-auto-name-after-reopen",
    ],
)
def test_np0_reopened_feed_terminal_row_is_required_after_unambiguous_save(
    tmp_path, f1, _np0_red_real_cpu_model, case,
):
    source, suspension = _np0_feed_state_proof_run(
        tmp_path / "source", f1, _np0_red_real_cpu_model, case,
    )
    _np0_assert_valid_feed_state_proof(source, f1, _np0_red_real_cpu_model)
    events = [json.loads(line) for line in (source / "events.jsonl").read_bytes().splitlines()]
    if case == "restore-midopen-final-save":
        reopened_restore = next(
            row for row in events if row.get("event") == "restore"
            and row.get("snapshot") == "initial-closed" and row.get("segment") == "feed"
        )
        midopen_save = next(
            row for row in events if row.get("event") == "save" and row.get("snapshot") == "mid-open"
        )
        close_index = next(
            index for index, row in enumerate(events)
            if row.get("event") == "segment-close" and row.get("segment") == "feed"
            and index > events.index(midopen_save)
        )
        unnamed_index = next(
            index for index, row in enumerate(events)
            if row.get("event") == "save" and row.get("snapshot", "").startswith("auto-")
            and index > close_index
        )
        assert events.index(reopened_restore) < events.index(midopen_save) < close_index < unnamed_index
    elif case == "double-unnamed-save":
        closes = [
            index for index, row in enumerate(events)
            if row.get("event") == "segment-close" and row.get("segment") == "feed"
        ]
        unnamed = [
            index for index, row in enumerate(events)
            if row.get("event") == "save" and row.get("snapshot", "").startswith("auto-")
        ]
        assert len(unnamed) == 2
        assert closes[-1] < unnamed[0] < unnamed[1]
    else:
        saves = [row for row in events if row.get("event") == "save"]
        assert [row["snapshot"] for row in saves] == ["auto-1", "newer-closed", "auto-1"]

    run = copy_run(source, tmp_path / "missing-terminal-row")
    _np0_delete_reopened_terminal_row_and_rebind(run, suspension)
    code, result, meta = _score_without_exit_assertion(
        run, f1, _np0_red_real_cpu_model,
    )
    assert code == 3
    assert any(
        "np0 end_feed has no final feed state row" in reason
        for reason in result["invalid_reasons"]
    )
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


@pytest.mark.parametrize(
    "case",
    [
        "restore-midopen-direct-suspend", "single-input-midopen-suspend",
        "old-restore-midopen-input-suspend", "older-save-restore-direct-suspend",
    ],
    ids=[
        "direct-suspend-after-midopen-has-no-post-close-save",
        "single-input-midopen-suspend-remains-valid",
        "old-closed-restore-midopen-then-input-suspend-no-close-requirement",
        "one-auto-save-after-older-restore-remains-valid",
    ],
)
def test_np0_reopened_feed_suspend_controls_remain_valid(
    tmp_path, f1, _np0_red_real_cpu_model, case,
):
    source, _ = _np0_feed_state_proof_run(
        tmp_path / case, f1, _np0_red_real_cpu_model, case,
    )
    if case == "old-restore-midopen-input-suspend":
        events = [json.loads(line) for line in (source / "events.jsonl").read_bytes().splitlines()]
        restore_index = next(
            index for index, row in enumerate(events)
            if row.get("event") == "restore" and row.get("snapshot") == "initial-closed"
            and row.get("segment") == "feed"
        )
        midopen_index = next(
            index for index, row in enumerate(events)
            if row.get("event") == "save" and row.get("snapshot") == "mid-open"
        )
        shutdown_close_index = next(
            index for index, row in enumerate(events)
            if index > midopen_index and row.get("event") == "segment-close"
            and row.get("segment") == "feed"
        )
        assert restore_index < midopen_index < shutdown_close_index
        assert events[shutdown_close_index]["count"] == 1
        required = integrity._np0_required_feed_close_samples(events, {shutdown_close_index})
        assert shutdown_close_index not in required
        return
    _np0_assert_valid_feed_state_proof(source, f1, _np0_red_real_cpu_model)
    events = [json.loads(line) for line in (source / "events.jsonl").read_bytes().splitlines()]
    suspends = [index for index, row in enumerate(events) if row.get("event") == "suspend"]
    assert len(suspends) == 1
    suspend_index = suspends[0]
    closes = [
        index for index, row in enumerate(events[:suspend_index])
        if row.get("event") == "segment-close" and row.get("segment") == "feed"
    ]
    assert closes
    saves_after_close = [
        row for row in events[closes[-1] + 1:suspend_index] if row.get("event") == "save"
    ]
    if case == "restore-midopen-direct-suspend":
        assert saves_after_close == []
    elif case == "older-save-restore-direct-suspend":
        assert len(saves_after_close) == 1
        assert saves_after_close[0]["snapshot"].startswith("auto-")


@pytest.mark.parametrize(
    "mutation",
    ["fourth-score", "first-score", "null-between-finite", "null-before-finite"],
    ids=[
        "mixed-null-fourth-score-minus-twenty",
        "mixed-null-first-score-minus-one",
        "mixed-null-moved-between-finite-candidates",
        "mixed-null-before-finite-candidates-on-normalized-backend",
    ],
)
def test_np0_partial_candidates_normalized_mixed_null_prefix_rejects_tampering(
    tmp_path, f1, _np0_red_real_cpu_model, _np0_partial_candidates_mixed_source, mutation,
):
    import math

    source, output_size = _np0_partial_candidates_mixed_source
    baseline_code, baseline, baseline_meta = _score_without_exit_assertion(
        source, f1, _np0_red_real_cpu_model,
    )
    assert baseline_code == 0
    assert baseline["invalid_reasons"] == [] and baseline["ledger_match"] is True
    assert baseline_meta["ledger_checks"]["made_texts"] is True
    assert baseline_meta["question_difference"]["kind"] == "ask-failed"
    run = copy_run(source, tmp_path / mutation)
    metric, raw = _np0_partial_candidates_failed_call(run)
    top = raw["top_logprobs"][0]
    assert len(top) == 5
    assert [pair[0] for pair in top] == [100, 101, 102, 103, 0]
    assert [pair[1] is None for pair in top] == [False, False, False, False, True]

    def change_first_row(rows):
        changed = next(row for row in rows if row["call_index"] == metric["call_index"])
        candidates = changed["top_logprobs"][0]
        if mutation == "fourth-score":
            candidates[3][1] = -20.0
        elif mutation == "first-score":
            candidates[0][1] = -1.0
        elif mutation == "null-between-finite":
            candidates[3], candidates[4] = candidates[4], candidates[3]
        elif mutation == "null-before-finite":
            finite_scores = [pair[1] for pair in candidates[:4]]
            null_id = candidates[4][0]
            candidates[:] = [
                [candidates[0][0], None],
                [null_id, finite_scores[0]],
                [candidates[1][0], finite_scores[1]],
                [candidates[2][0], finite_scores[2]],
                [candidates[3][0], finite_scores[3]],
            ]
        else:
            raise AssertionError(mutation)
        return rows

    _edit_jsonl(run / integrity.CALLS_NAME, change_first_row)
    relist(run)
    changed_metric, changed_raw = _np0_partial_candidates_failed_call(run)
    changed_top = changed_raw["top_logprobs"][0]
    assert changed_raw["token_ids"][0] == changed_top[0][0]
    assert changed_metric["ask_index"] == 2
    assert len({pair[0] for pair in changed_top}) == 5
    if mutation == "fourth-score":
        scores = [pair[1] for pair in changed_top if pair[1] is not None]
        mass = math.fsum(math.exp(value) for value in scores)
        upper = mass + (output_size - len(scores)) * math.exp(scores[-1])
        assert changed_top[3][1] == -20.0
        assert upper < 0.9999
    elif mutation == "first-score":
        finite_mass = math.fsum(
            math.exp(pair[1]) for pair in changed_top if pair[1] is not None
        )
        assert changed_top[0][1] == -1.0
        assert finite_mass < 0.9999
    elif mutation == "null-between-finite":
        assert changed_top[3][1] is None
        assert changed_top[0][1] >= changed_top[1][1] >= changed_top[2][1] >= changed_top[4][1]
    else:
        assert changed_top[0][1] is None
        assert changed_top[0][0] == changed_raw["token_ids"][0]
        assert all(pair[1] is not None for pair in changed_top[1:])
        assert [pair[1] for pair in changed_top[1:]] == sorted(
            (pair[1] for pair in changed_top[1:]), reverse=True,
        )
        assert math.fsum(math.exp(pair[1]) for pair in changed_top[1:]) == pytest.approx(
            0.9999999459608271, abs=1e-7,
        )

    code, result, meta = _score_without_exit_assertion(
        run, f1, _np0_red_real_cpu_model,
    )
    assert code == 3
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False
    assert set(result["invalid_reasons"]) == {
        "장부 대조 made_texts: np0 generate raw fields differ from their metric row",
        LEDGER_MISMATCH,
    }

def _np0_reopened_feed_two_save_auto_run(root, world, model_dir, auto_name):
    from fcl.runtime.backend.loader import open_backend

    model_dir = Path(model_dir)
    harness = _np0_harness(root, world, tiers=("in",))
    opened = []

    def open_real_backend(spec, meter, *, model_dir=None, raw_sink=None, before_op=None):
        backend = open_backend(
            spec, meter, model_dir=model_dir, raw_sink=raw_sink, before_op=before_op,
        )
        assert backend.spec.device == "cpu"
        assert type(backend).__name__ == "TorchBackend"
        opened.append(type(backend).__name__)
        return backend

    base_arguments = {
        **harness.arguments,
        "config": replace(harness.arguments["config"], model_dir=str(model_dir)),
        "open_backend": open_real_backend,
    }
    suspend_arguments = {
        **base_arguments,
        "config": replace(base_arguments["config"], on_shutdown="suspend"),
    }
    harness.arguments = base_arguments

    with doubles.running(**suspend_arguments) as client:
        client.ok("session_start", harness.payload)
        harness.feed(client, "in")
        client.ok("save", {"snapshot": "initial-closed"})
        client.ok("save", {"snapshot": "newer-closed"})
        client.ok("restore", {"snapshot": "initial-closed", "reopen": True})
        client.ok("end_feed")
        client.ok("save", {"snapshot": auto_name})
        client.ok("shutdown")

    suspension = runtime_session.read_suspension(harness.run)
    with doubles.running(**base_arguments) as client:
        client.ok("session_start", harness.payload)
        client.ok("restore")
        client.ok("end_feed")
        (item_id,) = harness.asked_in("in")
        assert harness.ask(client, item_id).error is None
        client.ok("shutdown")
    harness.write_carried()

    assert len(opened) == 2
    return harness.run, suspension


@pytest.mark.parametrize(
    "auto_name",
    ["auto-1", "auto-2"],
    ids=["previously-unseen-auto-one", "previously-unseen-auto-two"],
)
def test_np0_reopened_feed_two_saves_auto_snapshot_requires_terminal_state_row(
    tmp_path, f1, _np0_red_real_cpu_model, auto_name,
):
    source, suspension = _np0_reopened_feed_two_save_auto_run(
        tmp_path / "source", f1, _np0_red_real_cpu_model, auto_name,
    )
    _np0_assert_valid_feed_state_proof(source, f1, _np0_red_real_cpu_model)
    events = [
        json.loads(line) for line in (source / "events.jsonl").read_bytes().splitlines()
    ]
    saves = [row for row in events if row.get("event") == "save"]
    assert [row["snapshot"] for row in saves] == [
        "initial-closed", "newer-closed", auto_name,
    ]
    assert suspension.event["snapshot"] == auto_name

    run = copy_run(source, tmp_path / "missing-terminal-row")
    _np0_delete_reopened_terminal_row_and_rebind(run, suspension)
    code, result, meta = _score_without_exit_assertion(
        run, f1, _np0_red_real_cpu_model,
    )
    assert code == 3
    assert set(result["invalid_reasons"]) == {
        "장부 대조 made_texts: np0 end_feed has no final feed state row",
        LEDGER_MISMATCH,
    }
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False


def test_np0_direct_suspend_after_two_saves_uses_auto_three_and_remains_valid(
    tmp_path, f1, _np0_red_real_cpu_model,
):
    run, suspension = _np0_feed_state_proof_run(
        tmp_path / "direct-suspend", f1, _np0_red_real_cpu_model,
        "older-save-restore-direct-suspend",
    )
    _np0_assert_valid_feed_state_proof(run, f1, _np0_red_real_cpu_model)
    events = [
        json.loads(line) for line in (run / "events.jsonl").read_bytes().splitlines()
    ]
    saves = [row for row in events if row.get("event") == "save"]
    suspends = [row for row in events if row.get("event") == "suspend"]
    assert [row["snapshot"] for row in saves] == [
        "initial-closed", "newer-closed", "auto-3",
    ]
    assert len(suspends) == 1
    assert suspends[0]["snapshot"] == "auto-3"
    assert suspension.event["snapshot"] == "auto-3"


def _np0_partial_candidates_injected_source(root, world, model_dir, finite_logits):
    from transformers import AutoTokenizer
    from fcl.runtime.backend.loader import open_backend
    from fcl.contracts.errors import INTERNAL

    model_dir = Path(model_dir)
    tokenizer = AutoTokenizer.from_pretrained(model_dir, local_files_only=True)
    vocab_size = len(tokenizer)
    eos_id = tokenizer.eos_token_id
    pad_id = tokenizer.pad_token_id
    answer_ids = tokenizer.encode("Answer: Barney", add_special_tokens=False)
    assert type(eos_id) is int and 0 <= eos_id < vocab_size
    assert type(pad_id) is int and 0 <= pad_id < vocab_size
    assert len(answer_ids) <= 6 and eos_id not in answer_ids
    assert vocab_size == 700 and vocab_size - 1 not in answer_ids
    answer_ids = [*answer_ids, *([pad_id] * (6 - len(answer_ids)))]
    assert tokenizer.decode(
        answer_ids, skip_special_tokens=True, clean_up_tokenization_spaces=False,
    ).lstrip() == "Answer: Barney"

    harness = _np0_harness(root, world, tiers=("in",))
    tier = harness.tiers[0]
    item_id = harness.asked_in(tier)[0]
    question_text = harness.questions[item_id].question
    active = {"answer": False, "position": 0, "attempt": 0, "failure_seen": False}
    handles = []

    def open_real_backend(spec, meter, *, model_dir=None, raw_sink=None, before_op=None):
        backend = open_backend(
            spec, meter, model_dir=model_dir, raw_sink=raw_sink, before_op=before_op,
        )
        assert backend.spec.device == "cpu"
        assert type(backend).__name__ == "TorchBackend"

        def force_logits(module, args, kwargs, output):
            input_ids = kwargs.get("input_ids")
            if input_ids is None and args:
                input_ids = args[0]
            assert input_ids is not None
            if input_ids.shape[-1] > 1:
                prompt = tokenizer.decode(
                    input_ids[0].tolist(), skip_special_tokens=False,
                    clean_up_tokenization_spaces=False,
                )
                active["answer"] = question_text in prompt
                active["position"] = 0
                if active["answer"]:
                    active["attempt"] += 1
            if not active["answer"]:
                return output

            active["position"] += 1
            position = active["position"]
            if active["attempt"] == 2 and position == 1:
                active["failure_seen"] = True
                if finite_logits is None:
                    output.logits.fill_(float("nan"))
                else:
                    output.logits.fill_(float("-inf"))
                    for token_id, value in finite_logits:
                        output.logits[..., token_id] = value
                return output

            chosen_id = eos_id if position == 7 else answer_ids[position - 1]
            output.logits.fill_(-1000.0)
            output.logits[..., chosen_id] = 1000.0
            candidate_id = vocab_size - 1
            if chosen_id != candidate_id:
                output.logits[..., candidate_id] = 900.0
            return output

        handles.append(backend._model.register_forward_hook(force_logits, with_kwargs=True))
        return backend

    harness.arguments["config"] = replace(
        harness.arguments["config"], model_dir=str(model_dir),
    )
    harness.arguments["open_backend"] = open_real_backend

    def ask_twice(client, asked_item_id):
        first = harness.ask(client, asked_item_id)
        second = harness.ask(client, asked_item_id)
        assert first.error is None
        assert second.error is not None and second.error.code == INTERNAL

    try:
        run = harness.play(ask=ask_twice)
    finally:
        for handle in handles:
            handle.remove()
    assert active["failure_seen"] is True
    return run, vocab_size


@pytest.fixture(scope="module")
def _np0_partial_candidates_three_finite_source(
    tmp_path_factory, f1, _np0_red_real_cpu_model,
):
    return _np0_partial_candidates_injected_source(
        tmp_path_factory.mktemp("partial-candidates-three-finite"),
        f1, _np0_red_real_cpu_model, ((100, 1000.0), (101, 999.0), (102, 998.0)),
    )


@pytest.fixture(scope="module")
def _np0_partial_candidates_all_null_source(
    tmp_path_factory, f1, _np0_red_real_cpu_model,
):
    return _np0_partial_candidates_injected_source(
        tmp_path_factory.mktemp("partial-candidates-all-null"),
        f1, _np0_red_real_cpu_model, None,
    )


@pytest.fixture(scope="module")
def _np0_partial_candidates_zero_finite_source(
    tmp_path_factory, f1, _np0_red_real_cpu_model,
):
    return _np0_partial_candidates_injected_source(
        tmp_path_factory.mktemp("partial-candidates-zero-finite"),
        f1, _np0_red_real_cpu_model, ((0, 1000.0), (101, 999.0), (102, 998.0)),
    )


@pytest.mark.parametrize(
    "case",
    ["four-finite-null-id", "three-finite-null-swap", "all-null-last-pair-swap"],
    ids=[
        "four-finite-null-id-zero-to-one",
        "three-finite-trailing-null-ids-swapped",
        "all-null-final-ids-three-four-swapped",
    ],
)
def test_np0_real_cpu_null_candidate_tie_order_mutations_are_rejected(
    tmp_path, f1, _np0_red_real_cpu_model, _np0_partial_candidates_mixed_source,
    _np0_partial_candidates_three_finite_source, _np0_partial_candidates_all_null_source,
    case,
):
    if case == "four-finite-null-id":
        source, _ = _np0_partial_candidates_mixed_source
        expected_ids = [100, 101, 102, 103, 0]
    elif case == "three-finite-null-swap":
        source, _ = _np0_partial_candidates_three_finite_source
        expected_ids = [100, 101, 102, 0, 1]
    else:
        source, _ = _np0_partial_candidates_all_null_source
        expected_ids = [0, 1, 2, 3, 4]

    baseline_code, baseline, baseline_meta = _score_without_exit_assertion(
        source, f1, _np0_red_real_cpu_model,
    )
    assert baseline_code == 0
    assert baseline["invalid_reasons"] == [] and baseline["ledger_match"] is True
    assert baseline_meta["ledger_checks"]["made_texts"] is True
    assert baseline_meta["question_difference"]["kind"] == "ask-failed"

    run = copy_run(source, tmp_path / case)
    metric, raw = _np0_partial_candidates_failed_call(run)
    top = raw["top_logprobs"][0]
    assert [pair[0] for pair in top] == expected_ids
    assert [pair[1] is None for pair in top] == (
        [False, False, False, False, True]
        if case == "four-finite-null-id"
        else [False, False, False, True, True]
        if case == "three-finite-null-swap"
        else [True, True, True, True, True]
    )

    def change_first_row(rows):
        changed = next(row for row in rows if row["call_index"] == metric["call_index"])
        candidates = changed["top_logprobs"][0]
        if case == "four-finite-null-id":
            candidates[4][0] = 1
        elif case in {"three-finite-null-swap", "all-null-last-pair-swap"}:
            candidates[3], candidates[4] = candidates[4], candidates[3]
        else:
            raise AssertionError(case)
        return rows

    _edit_jsonl(run / integrity.CALLS_NAME, change_first_row)
    relist(run)
    _, changed_raw = _np0_partial_candidates_failed_call(run)
    changed_top = changed_raw["top_logprobs"][0]
    if case == "four-finite-null-id":
        assert [pair[0] for pair in changed_top] == [100, 101, 102, 103, 1]
    elif case == "three-finite-null-swap":
        assert [pair[0] for pair in changed_top] == [100, 101, 102, 1, 0]
    else:
        assert [pair[0] for pair in changed_top] == [0, 1, 2, 4, 3]

    code, result, meta = _score_without_exit_assertion(
        run, f1, _np0_red_real_cpu_model,
    )
    assert code == 3
    assert result["ledger_match"] is False
    assert meta["ledger_checks"]["made_texts"] is False
    assert set(result["invalid_reasons"]) == {
        "장부 대조 made_texts: np0 generate raw fields differ from their metric row",
        LEDGER_MISMATCH,
    }


@pytest.mark.parametrize(
    "case",
    ["mixed", "three-finite", "all-null", "finite-id-zero"],
    ids=[
        "mixed-ask-failed-original", "three-finite-ask-failed-original",
        "all-null-ask-failed-original", "finite-zero-null-ids-one-two",
    ],
)
def test_np0_real_cpu_null_candidate_original_orders_remain_valid(
    f1, _np0_red_real_cpu_model, _np0_partial_candidates_mixed_source,
    _np0_partial_candidates_three_finite_source, _np0_partial_candidates_all_null_source,
    _np0_partial_candidates_zero_finite_source, case,
):
    if case == "mixed":
        run, _ = _np0_partial_candidates_mixed_source
        expected_ids = [100, 101, 102, 103, 0]
        expected_nulls = [0]
    elif case == "three-finite":
        run, _ = _np0_partial_candidates_three_finite_source
        expected_ids = [100, 101, 102, 0, 1]
        expected_nulls = [0, 1]
    elif case == "all-null":
        run, _ = _np0_partial_candidates_all_null_source
        expected_ids = [0, 1, 2, 3, 4]
        expected_nulls = [0, 1, 2, 3, 4]
    else:
        run, _ = _np0_partial_candidates_zero_finite_source
        expected_ids = [0, 101, 102, 1, 2]
        expected_nulls = [1, 2]

    code, result, meta = _score_without_exit_assertion(run, f1, _np0_red_real_cpu_model)
    assert code == 0
    assert result["invalid_reasons"] == [] and result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True
    assert meta["question_difference"]["kind"] == "ask-failed"
    metric, raw = _np0_partial_candidates_failed_call(run)
    assert metric["ask_index"] == 2
    top = raw["top_logprobs"][0]
    assert [pair[0] for pair in top] == expected_ids
    assert [pair[0] for pair in top if pair[1] is None] == expected_nulls
    if case == "all-null":
        assert [pair[0] for pair in top] == [0, 1, 2, 3, 4]
        assert all(pair[1] is None for pair in top)


class _UnnormalizedNullTieAttemptBackend(_AttemptQuestionBackend):
    """A scripted backend with an intentionally unordered null suffix."""

    nonfinite_attempts = (2,)

    def _emit_generation(self, prompt, text, token_ids, *, retry_index, n_forward, nonfinite=False):
        if not nonfinite:
            return super()._emit_generation(
                prompt, text, token_ids, retry_index=retry_index,
                n_forward=n_forward, nonfinite=nonfinite,
            )
        tokens_in = self.count_tokens(prompt)
        top_logprobs = []
        for position, token in enumerate(token_ids):
            if position == 0:
                top = [[token, -0.25], [4, None], [1, None], [3, None], [2, None]]
            else:
                top = [[token + rank, -0.1 * rank] for rank in range(5)]
            top_logprobs.append(top)
        self._report(
            "generate", prompt,
            {
                "text": text,
                "token_ids": list(token_ids),
                "top_logprobs": top_logprobs,
                "retry_index": retry_index,
                "tokens_in": tokens_in,
            },
            tokens_in_logical=tokens_in,
            tokens_out=len(token_ids),
            n_forward=n_forward,
            retry_index=retry_index,
        )


def test_np0_non_normalized_backend_keeps_unordered_null_ties_valid(
    tmp_path, f1, monkeypatch,
):
    _use_attempt_tokenizer(monkeypatch)
    harness = _np0_harness(
        tmp_path / "non-normalized-control", f1,
        backend=_UnnormalizedNullTieAttemptBackend,
    )
    (item_id,) = harness.asked_in("in")
    _set_attempt_answer(harness, item_id, "A" * 40)

    def success_then_failed_nonfinite(client, asked_item):
        first = harness.ask(client, asked_item)
        second = harness.ask(client, asked_item)
        assert first.error is None
        assert second.error is not None

    run = harness.play(ask=success_then_failed_nonfinite)
    metric = next(
        row for row in ledger.parse_metrics((run / integrity.METRICS_NAME).read_bytes())
        if row["row_type"] == "call" and row["segment"] == "task"
        and row["ask_index"] == 2 and row["call_kind"] == "generate"
    )
    raw = _raw_call_for_metric(run, metric)
    top = raw["top_logprobs"][0]
    assert [pair[0] for pair in top] == [raw["token_ids"][0], 4, 1, 3, 2]
    assert [pair[1] for pair in top] == [-0.25, None, None, None, None]

    code, result, meta = _score_without_exit_assertion(run, f1, tmp_path)
    assert code == 0
    assert result["invalid_reasons"] == [] and result["ledger_match"] is True
    assert meta["ledger_checks"]["made_texts"] is True
    assert meta["question_difference"]["kind"] == "ask-failed"

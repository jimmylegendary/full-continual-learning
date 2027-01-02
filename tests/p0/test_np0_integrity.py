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

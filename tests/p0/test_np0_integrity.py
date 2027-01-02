"""Integrity checks for np0 output, decision, and question records."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from fcl.bench.arms import np0, np0_records
from fcl.bench.arms.adapter import TransformerAdapter
from fcl.bench.eval import integrity, main, report, score
from fcl.contracts import canon
from fcl.contracts.canon import root_id
from fcl.contracts.adapter import BackendSpec, GeneratedText, Score, SessionSpec, SourcePiece
from fcl.contracts.errors import ContractError, FormatError, LEDGER_MISMATCH
from tests.p0 import runtime_doubles as doubles
from tests.p0.test_eval_score import Harness, Scripted, copy_run, f1, relist, scored, worlds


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


class _Np0Scripted(Scripted):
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
            }
            self._report(
                "loglik", context, raw, tokens_in_logical=self.count_tokens(context),
                tokens_out=n_tokens,
            )
            scores.append(Score(value, n_tokens))
        return tuple(scores)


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
    assert main.main([
        "report", "--run-dir", str(run), "--oracle-dir", str(f1 / "oracle"),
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

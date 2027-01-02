"""End-to-end checks for the np0 arm using only local synthetic materials."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fcl.bench.arms.carry import request_parts
from fcl.bench.arms.adapter import TransformerAdapter
from fcl.contracts.adapter import GeneratedText, SourcePiece
from fcl.contracts.canon import root_id, sha256_hex
from fcl.contracts.errors import BUDGET_EXCEEDED, ContractError
from fcl.contracts.files import Question, question_request_sha256
from fcl.contracts.vocab import HOLD_ANSWER
from fcl.runtime import manifest as records
from fcl.runtime.source_ledger import SOURCE_LEDGER_NAME
from tests.p0 import runtime_doubles as doubles


ARMS = ("base", "ctx-full", "ctx-compact", "rag", "oracle-ctx", "np0")
ARMS_TEXT = ",".join(ARMS)


@pytest.fixture(scope="session")
def worlds(tmp_path_factory):
    from tests.contract import mini_worlds

    folder = tmp_path_factory.mktemp("worlds")
    mini_worlds.write_ex_f1(folder / "f1")
    mini_worlds.write_ex_f2(folder / "f2")
    return folder


@pytest.fixture(scope="session")
def f1(worlds):
    return worlds / "f1"


@pytest.fixture(scope="session")
def bench(tmp_path_factory):
    """Load the CLI harness only when a command-backed E2E case needs it."""
    from tests.p0.test_cli_journey import Bench

    found = Bench(tmp_path_factory.mktemp("bench"))
    yield found
    found.close()


@pytest.fixture(scope="module")
def compact_tiny_dir(tmp_path_factory):
    """Build the model fixture only for E2E cases that exercise the CLI model path."""
    from tests.p0 import tiny_model

    root = tmp_path_factory.mktemp("compact-model")
    tiny_model.build_tiny_tokenizer(tiny_model.default_corpus()[:400], root / "tokenizer", 700)
    return tiny_model.build_tiny_model(root / "tokenizer", root / "model", 41)


@pytest.fixture(scope="module")
def oracle_dev(tmp_path_factory):
    """Build the diagnostic world only when a world-backed E2E test needs it."""
    from tests.p0.test_data_names import build_test_counter
    from tests.p0.test_world_generate import write_folder

    folder = tmp_path_factory.mktemp("diagnostic-world")
    tok = folder / "tokenizer"
    tok.mkdir()
    counter = build_test_counter(tok)
    world = write_folder(folder, "dev", 1000000, counter)
    return world, counter, tok / "tokenizer.json"


def _start(bench, root: Path, name: str, *, mode: str = "gen", on_stop: str = "suspend") -> dict:
    from tests.p0.test_cli_journey import PLACE, TINY

    return bench.ok(
        "session", "start", "--group", "transformer", "--base", TINY, "--arm", "np0",
        "--state", root / "state" / name, "--model-dir", bench.model, *PLACE,
        "--runs-dir", root / "runs", "--run-id", name, "--mode", mode, "--on-stop", on_stop,
    )


def _on(bench, root: Path, name: str, *argv) -> dict:
    return bench.ok(*argv, "--state", root / "state" / name)


def _add(bench, root: Path, name: str, text: str, label: str) -> str:
    path = root / f"{label}.txt"
    path.write_text(text, encoding="utf-8")
    response = _on(bench, root, name, "experience", "add", "--file", path, "--kind", "doc")
    assert response["added"] == 1
    return response["pieces"][0]["root_id"]


def _ask(bench, root: Path, name: str, question: str, *, options: tuple[str, ...] = ()) -> dict:
    argv = ["ask", "--question", question]
    for option in options:
        argv += ["--option", option]
    return _on(bench, root, name, *argv)["answers"][0]


def _rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def _context_signature(run: Path, context: dict) -> tuple:
    made = {
        row["index"]: (row["text_sha256"], tuple(row["root_ids"]))
        for row in _rows(run / "outputs/derived.jsonl") if row["kind"] == "made"
    }
    return tuple(
        ("piece", part["piece"]) if "piece" in part
        else ("made", *made[part["made"]])
        for part in context["parts"]
    )


class _ReplayFailureBackend(doubles.OpenBackendDouble):
    """Fail the second model call only after a replay has started."""

    def __init__(self):
        super().__init__()
        self.fail_replay = False
        self.replay_calls = 0

    def __call__(self, spec, meter, *, model_dir=None, raw_sink=None, before_op=None):
        def before():
            if self.fail_replay:
                self.replay_calls += 1
                if self.replay_calls == 2:
                    raise ContractError(BUDGET_EXCEEDED, "fixture interrupted a replay")
            if before_op is not None:
                before_op()

        return super().__call__(
            spec, meter, model_dir=model_dir, raw_sink=raw_sink, before_op=before,
        )


def test_manual_save_suspend_resume_preserves_answer_and_state(tmp_path, bench):
    """A separate runtime restores the saved state without replaying old outputs."""
    from tests.p0.test_cli_journey import TINY

    root = tmp_path / "manual-resume"
    opened = _start(bench, root, "resume")
    root_id = _add(
        bench, root, "resume", "Amber river notes describe a copper lantern.", "first-piece"
    )
    _on(bench, root, "resume", "experience", "close")
    saved = _on(bench, root, "resume", "save", "--snapshot", "checkpoint")
    first = _ask(bench, root, "resume", "What does amber river describe?")
    run = root / "runs" / "resume"
    assert opened["pid"]
    assert saved["state_digest"] == _on(bench, root, "resume", "session", "status")["state_digest"]
    first_context = [row for row in _rows(run / "outputs/derived.jsonl") if row["kind"] == "context"]
    assert len(first_context) == 1
    assert any(part.get("piece") == root_id for part in first_context[0]["parts"])

    stopped = _on(bench, root, "resume", "session", "stop")
    assert stopped["run_state"] == "SUSPENDED"
    before = {
        name: (run / name).read_bytes()
        for name in (
            "model_records.jsonl", "outputs/derived.jsonl", "outputs/calls.jsonl",
        )
    }
    old_calls = _rows(run / "outputs/calls.jsonl")
    old_made = [row for row in _rows(run / "outputs/derived.jsonl") if row["kind"] == "made"]

    resumed = bench.ok(
        "session", "resume", "--state", root / "state" / "resume", "--run", run,
        "--model-dir", bench.model, "--base", TINY, "--on-stop", "close",
    )
    assert resumed["restored"]["state_digest"] == saved["state_digest"]
    assert resumed["pid"] != opened["pid"]
    assert {name: (run / name).read_bytes() for name in before} == before

    _on(bench, root, "resume", "experience", "close")
    again = _ask(bench, root, "resume", "What does amber river describe?")
    assert again == first
    ended = _on(bench, root, "resume", "session", "stop")
    assert ended["run_state"] == "OK"

    calls = _rows(run / "outputs/calls.jsonl")
    assert [line["call_index"] for line in calls] == list(range(1, len(calls) + 1))
    assert len(calls) > len(old_calls)
    for name, prefix in before.items():
        assert (run / name).read_bytes().startswith(prefix)
    assert [row for row in _rows(run / "outputs/derived.jsonl") if row["kind"] == "made"] == old_made
    decisions = _rows(run / "model_records.jsonl")
    assert [row["op"] for row in decisions].count("feed_piece") == 1
    assert [row["op"] for row in decisions].count("ask") == 2
    assert decisions[0]["root_id"] == root_id
    contexts = [row for row in _rows(run / "outputs/derived.jsonl") if row["kind"] == "context"]
    assert len(contexts) == 2 and contexts[0]["parts"] == contexts[1]["parts"]
    assert contexts[0]["ask_index"] == 1 and contexts[1]["ask_index"] == 2
    assert records.read_done(run)["status"] == "OK"


@pytest.mark.parametrize("change", ["retract", "replace"])
def test_source_replay_matches_fresh_session_with_middle_insertion(tmp_path, bench, change):
    """Replay keeps a replacement between its retained neighbors and matches a fresh run."""
    from tests.p0.test_cli_journey import TINY

    root = tmp_path / change
    _start(bench, root, "edited")
    first_root = _add(bench, root, "edited", "Amber river marks the eastern gate.", "first")
    old_root = _add(bench, root, "edited", "Obsidian marker is kept in the west.", "old")
    last_root = _add(bench, root, "edited", "Coast records follow the eastern gate.", "last")
    _on(bench, root, "edited", "experience", "close")
    saved = _on(bench, root, "edited", "save", "--snapshot", "checkpoint")
    _on(bench, root, "edited", "session", "stop")
    resumed = bench.ok(
        "session", "resume", "--state", root / "state" / "edited", "--run", root / "runs" / "edited",
        "--model-dir", bench.model, "--base", TINY, "--on-stop", "close",
    )
    assert resumed["restored"]["state_digest"] == saved["state_digest"]
    edited_run = root / "runs" / "edited"
    prior = {
        name: (edited_run / name).read_bytes()
        for name in ("model_records.jsonl", "outputs/derived.jsonl", "outputs/calls.jsonl")
    }
    prior_made = [
        row["index"] for row in _rows(edited_run / "outputs/derived.jsonl") if row["kind"] == "made"
    ]

    replacement_path = root / "replacement.txt"
    replacement_text = "Amber river replacement sits between both notes."
    replacement_path.write_text(replacement_text, encoding="utf-8")
    if change == "retract":
        change_record = _on(bench, root, "edited", "source", "retract", "--root", old_root)
        expected_texts = (
            "Amber river marks the eastern gate.",
            "Coast records follow the eastern gate.",
        )
    else:
        change_record = _on(
            bench, root, "edited", "source", "replace", "--root", old_root,
            "--file", replacement_path,
        )
        expected_texts = (
            "Amber river marks the eastern gate.", replacement_text,
            "Coast records follow the eastern gate.",
        )
    _on(bench, root, "edited", "experience", "close")
    edited_answer = _ask(bench, root, "edited", "What follows amber river?")
    edited_status = _on(bench, root, "edited", "session", "status")

    _start(bench, root, "fresh", on_stop="close")
    for index, text in enumerate(expected_texts):
        _add(bench, root, "fresh", text, f"fresh-{index}")
    _on(bench, root, "fresh", "experience", "close")
    fresh_answer = _ask(bench, root, "fresh", "What follows amber river?")
    fresh_status = _on(bench, root, "fresh", "session", "status")
    fresh_run = root / "runs" / "fresh"

    assert edited_status["state_digest"] == fresh_status["state_digest"]
    assert edited_answer == fresh_answer
    for name, prefix in prior.items():
        assert (edited_run / name).read_bytes().startswith(prefix)
    edited_calls = _rows(edited_run / "outputs/calls.jsonl")
    assert [row["call_index"] for row in edited_calls] == list(range(1, len(edited_calls) + 1))
    edited_made = [
        row["index"] for row in _rows(edited_run / "outputs/derived.jsonl") if row["kind"] == "made"
    ]
    assert edited_made == sorted(set(edited_made))
    assert edited_made[:len(prior_made)] == prior_made
    assert len(edited_made) > len(prior_made)
    edited_changes = [
        row for row in _rows(edited_run / "model_records.jsonl")
        if row["op"] in ("retract_source", "replace_source")
    ]
    assert len(edited_changes) == 1
    replay = edited_changes[0]
    assert replay["old_root_id"] == old_root
    fresh_roots = [
        row["root_id"] for row in _rows(fresh_run / "model_records.jsonl") if row["op"] == "feed_piece"
    ]
    assert replay["remaining_root_ids"] == fresh_roots
    assert fresh_roots[0] == first_root and fresh_roots[-1] == last_root
    if change == "replace":
        assert replay["new_root_id"] == fresh_roots[1]
        assert fresh_roots[1] not in (first_root, last_root, old_root)
    else:
        assert replay["new_root_id"] is None
        assert fresh_roots == [first_root, last_root]

    edited_context = [row for row in _rows(edited_run / "outputs/derived.jsonl") if row["kind"] == "context"][-1]
    fresh_context = [row for row in _rows(fresh_run / "outputs/derived.jsonl") if row["kind"] == "context"][-1]
    assert _context_signature(edited_run, edited_context) == _context_signature(fresh_run, fresh_context)
    assert _rows(fresh_run / "outputs/derived.jsonl")
    assert _on(bench, root, "edited", "session", "stop")["run_state"] == "OK"
    assert _on(bench, root, "fresh", "session", "stop")["run_state"] == "OK"


def test_cli_restore_rejects_changed_saved_file_hash(tmp_path, bench):
    from tests.p0.test_cli_journey import TINY

    root = tmp_path / "changed-save"
    _start(bench, root, "changed")
    _add(bench, root, "changed", "Amber river describes a quiet path.", "piece")
    _on(bench, root, "changed", "experience", "close")
    saved = _on(bench, root, "changed", "save", "--snapshot", "checkpoint")
    _on(bench, root, "changed", "session", "stop")

    state = root / "state" / "changed"
    run = root / "runs" / "changed"
    versions = list((state / "versions").glob("v*"))
    assert len(versions) == 1
    state_file = versions[0] / "np0.json"
    before = state_file.read_bytes()
    state_file.write_bytes(before + b" ")
    model_records_before = (run / "model_records.jsonl").read_bytes()
    calls_before = (run / "outputs/calls.jsonl").read_bytes()

    rejected = bench.fcl(
        "session", "resume", "--state", state, "--run", run,
        "--model-dir", bench.model, "--base", TINY, "--on-stop", "close", "--json",
    )
    assert rejected.returncode != 0
    assert records.read_manifest(run)
    assert not (run / "DONE").exists()
    assert (run / "model_records.jsonl").read_bytes() == model_records_before
    assert (run / "outputs/calls.jsonl").read_bytes() == calls_before
    assert saved["snapshot"] == "checkpoint"
    assert _rows(run / "events.jsonl")[-1]["event"] == "suspend"


def test_replay_failure_keeps_state_ledger_and_decisions_but_keeps_spent_calls(tmp_path):
    backend = _ReplayFailureBackend()
    run = tmp_path / "runs" / "atomic"
    state = tmp_path / "state" / "atomic"
    piece_rows = [
        doubles.piece(1, "amber river notes describe a copper lantern"),
        doubles.piece(2, "cobalt mountain records describe a silver bell"),
        doubles.piece(3, "forest marker describes a quiet road"),
    ]
    with doubles.running(adapter=TransformerAdapter, open_backend=backend) as client:
        client.ok("session_start", doubles.start_payload(
            tmp_path, run_id="atomic", arm="np0", seeds={"world_seed": None},
        ))
        for record in piece_rows:
            client.ok("experience_add", {"pieces": [record]})
        client.ok("end_feed")
        before_digest = client.digest()
        ledger_path = state / SOURCE_LEDGER_NAME
        decisions_path = run / "model_records.jsonl"
        raw_path = run / "outputs/calls.jsonl"
        metrics_path = run / "metrics.jsonl"
        before_ledger = ledger_path.read_bytes()
        before_decisions = decisions_path.read_bytes()
        before_raw = [row for row in _rows(raw_path) if "call_index" in row]
        before_metrics = [row for row in _rows(metrics_path) if row["row_type"] == "call"]
        old_root = root_id(piece_rows[1]["piece_id"], piece_rows[1]["text"])

        backend.fail_replay = True
        refused = client.send("source_retract", {"root_id": old_root, "reopen": True})
        assert refused.error is not None and refused.error.code == BUDGET_EXCEEDED
        assert backend.replay_calls == 2
        assert client.digest() == before_digest
        assert ledger_path.read_bytes() == before_ledger
        assert decisions_path.read_bytes() == before_decisions
        after_raw = [row for row in _rows(raw_path) if "call_index" in row]
        after_metrics = [row for row in _rows(metrics_path) if row["row_type"] == "call"]
        assert len(after_raw) == len(before_raw) + 1
        assert len(after_metrics) == len(before_metrics) + 1
        assert after_raw[-1]["call_index"] == before_raw[-1]["call_index"] + 1
        client.ok("shutdown")


def test_six_arm_eval_is_complete_and_rerun_is_idempotent(
    bench, oracle_dev, tmp_path, compact_tiny_dir,
):
    from tests.p0.test_p02d_e2e import eval_argv, ledger_for, read_json, small_obs_world

    source = oracle_dev[0].path
    world, selected_item, prefix = small_obs_world(
        bench, source, compact_tiny_dir, tmp_path / "small-dev",
    )
    assert prefix <= 5
    runs = tmp_path / "runs"
    place = ("--device", "cpu", "--dtype", "float32", "--served-w", "8192")
    argv = eval_argv(
        bench, world, runs, ARMS_TEXT, "--json", "--tokenizer", compact_tiny_dir,
        model_dir=compact_tiny_dir, place=place,
    )
    first_process = bench.fcl(*argv, HF_HOME=str(world / "oracle"))
    if first_process.returncode != 0:
        batch = json.loads(first_process.stdout)
        summaries = []
        for row in batch.get("runs", []):
            summary = {key: row.get(key) for key in (
                "arm", "run_id", "did", "ledger", "reason", "status", "grade",
                "stream_match", "question_match",
            )}
            meta_path = runs / str(row.get("run_id")) / "score_meta.json"
            if meta_path.is_file():
                meta = read_json(meta_path)
                summary["invalid_reasons"] = meta.get("invalid_reasons")
                summary["ledger_checks"] = meta.get("ledger_checks")
            summaries.append(summary)
        pytest.fail(json.dumps({"runs": summaries, "start_failures": batch.get("start_failures")}, ensure_ascii=False))
    assert first_process.stderr == ""
    first = json.loads(first_process.stdout)
    assert [row["arm"] for row in first["runs"]] == list(ARMS)
    assert first["start_failures"] == first["replaced"] == []
    assert len({row["run_id"] for row in first["runs"]}) == 6
    assert len(ledger_for(runs)) == 6

    for row in first["runs"]:
        run = runs / row["run_id"]
        result = read_json(run / "result.json")
        meta = read_json(run / "score_meta.json")
        assert (row["did"], row["ledger"], row["reason"]) == ("ran", "OK", None)
        assert records.read_done(run)["status"] == "OK"
        assert (result["status"], result["grade"], result["ledger_match"]) == ("NOT RUN", 0, True)
        assert result["invalid_reasons"] == []
        assert (meta["stream_match"], meta["question_match"]) == (True, True)
        assert meta["ledger_checks"] and all(value is True for value in meta["ledger_checks"].values())
        assert (meta["rehearsal"], meta["evidence_eligible"]) == (True, False)
        assert {line["item_id"] for line in _rows(run / "outputs/predictions.jsonl")} == {selected_item}

    np0_run = runs / next(row["run_id"] for row in first["runs"] if row["arm"] == "np0")
    np0_row = next(row for row in first["runs"] if row["arm"] == "np0")
    assert (np0_row["did"], np0_row["ledger"], np0_row["reason"]) == ("ran", "OK", None)
    assert np0_row["stream_match"] is np0_row["question_match"] is True
    assert (np0_row["status"], np0_row["grade"]) == ("NOT RUN", 0)
    assert (np0_row["rehearsal"], np0_row["evidence_eligible"]) == (True, False)
    assert records.read_done(np0_run)["status"] == "OK"
    meta = read_json(np0_run / "score_meta.json")
    assert all(value is True for value in meta["ledger_checks"].values())
    assert (meta["stream_match"], meta["question_match"]) == (True, True)
    assert meta["evidence_eligible"] is False
    assert {row["item_id"] for row in _rows(np0_run / "outputs/predictions.jsonl")} == {selected_item}
    derived = _rows(np0_run / "outputs/derived.jsonl")
    made = {row["index"] for row in derived if row["kind"] == "made"}
    contexts = [row for row in derived if row["kind"] == "context"]
    assert made and len(contexts) == 1
    assert any(part.get("made") in made for part in contexts[0]["parts"])
    decisions = _rows(np0_run / "model_records.jsonl")
    assert any(row["op"] == "feed_piece" for row in decisions)
    assert any(row["op"] == "ask" and row["item_id"] == selected_item for row in decisions)

    report_record = read_json(Path(first["out_dir"]) / "report.json")
    assert len(report_record["runs"]) == 6
    assert all(row["status"] == "NOT RUN" and row["grade"] == 0 for row in report_record["runs"])
    assert next(row for row in report_record["runs"] if row["arm"] == "np0")["np0_activity"]

    ledger_before = (runs / "ledger.tsv").read_bytes()
    done_before = {row["run_id"]: (runs / row["run_id"] / "DONE").read_bytes() for row in first["runs"]}
    scores_before = {
        row["run_id"]: {
            name: (runs / row["run_id"] / name).read_bytes()
            for name in ("result.json", "score_meta.json", "score_comparisons.sha256")
        }
        for row in first["runs"]
    }
    second_process = bench.fcl(*argv, HF_HOME=str(world / "oracle"))
    assert (second_process.returncode, second_process.stderr) == (0, ""), second_process
    second = json.loads(second_process.stdout)
    assert [row["run_id"] for row in second["runs"]] == [row["run_id"] for row in first["runs"]]
    second_did = {row["arm"]: row["did"] for row in second["runs"]}
    assert second_did["oracle-ctx"] == "scored"
    assert all(did == "skipped" for arm, did in second_did.items() if arm != "oracle-ctx")
    assert (runs / "ledger.tsv").read_bytes() == ledger_before
    assert {row["run_id"]: (runs / row["run_id"] / "DONE").read_bytes() for row in second["runs"]} == done_before
    assert {
        row["run_id"]: {
            name: (runs / row["run_id"] / name).read_bytes()
            for name in ("result.json", "score_meta.json", "score_comparisons.sha256")
        }
        for row in second["runs"]
    } == scores_before


def test_doc_tiers_ask_repeated_item_without_carry(tmp_path, bench, f1):
    from tests.p0.test_p02d_e2e import eval_argv, read_json

    runs = tmp_path / "runs"
    completed = bench.fcl(
        *eval_argv(
            bench, f1, runs, "np0", "--json", "--tokenizer", bench.model, "--mode", "choice-gen",
            rendering="doc", volume="in,near,over2", model_dir=bench.model,
        ),
    )
    assert (completed.returncode, completed.stderr) == (0, ""), completed
    output = json.loads(completed.stdout)
    row, = output["runs"]
    assert (row["arm"], row["ledger"]) == ("np0", "OK")
    run = runs / row["run_id"]
    assert records.read_manifest(run)["execution"]["readout_mode"] == "choice-gen"
    predictions = _rows(run / "outputs/predictions.jsonl")
    repeated = [(item["item_id"], item["tier"]) for item in predictions if item["item_id"] == "F1-q2"]
    assert repeated == [("F1-q2", "in"), ("F1-q2", "near"), ("F1-q2", "over2")]
    assert not (run / "carried.jsonl").exists()
    asks = [entry for entry in _rows(run / "model_records.jsonl") if entry["op"] == "ask"]
    assert len([entry for entry in asks if entry["item_id"] == "F1-q2"]) == 3
    assert all(entry["mode"] == "choice-gen" for entry in asks)
    result = read_json(run / "result.json")
    meta = read_json(run / "score_meta.json")
    assert result["ledger_match"] is True
    assert (meta["stream_match"], meta["question_match"]) == (True, True)


def test_choice_gen_runs_as_generation_with_options(tmp_path, bench):
    root = tmp_path / "choice-gen"
    _start(bench, root, "choice", mode="choice-gen", on_stop="close")
    root_id = _add(bench, root, "choice", "Amber river records mention a copper lantern.", "piece")
    _on(bench, root, "choice", "experience", "close")
    answer = _ask(
        bench, root, "choice", "What does amber river record?",
        options=("a copper lantern", "a blue badge", "a winter road", "a green orchard"),
    )
    run = root / "runs" / "choice"
    calls = _rows(run / "outputs/calls.jsonl")
    assert calls
    assert answer["response_kind"] in {"answer", "hold"}
    question_text = "What does amber river record?"
    options = ("a copper lantern", "a blue badge", "a winter road", "a green orchard", HOLD_ANSWER)
    item_id = "q-" + sha256_hex("\n".join((question_text, *options)).encode("utf-8"))[:16]
    question = Question(item_id, question_text, options)
    context_row, = [row for row in _rows(run / "outputs/derived.jsonl") if row["kind"] == "context"]
    pieces = {root_id: SourcePiece.from_payload({"kind": "doc", "text": "Amber river records mention a copper lantern."})}
    generated = {
        row["index"]: GeneratedText(
            row["text"], tuple(row["root_ids"]), generation_index=row["call_index"], trim=row["trim"],
        )
        for row in _rows(run / "outputs/derived.jsonl") if row["kind"] == "made"
    }
    context = tuple(
        pieces[part["piece"]] if "piece" in part else generated[part["made"]]
        for part in context_row["parts"]
    )
    manifest = records.read_manifest(run)
    settings = request_parts(
        "np0", context, question, "choice-gen",
        chat_template=manifest["model"]["chat_template_sha256"] is not None,
    )
    prompt_sha = sha256_hex(settings["prompt"].encode("utf-8"))
    metrics = _rows(run / "metrics.jsonl")
    ask_call_indexes = {
        line["call_index"] for line in metrics
        if line["row_type"] == "call" and line.get("ask_index") == 1
    }
    ask_calls = [line for line in calls if line["call_index"] in ask_call_indexes]
    assert ask_calls and all(line["call_kind"] == "generate" for line in ask_calls)
    first_calls = [line for line in ask_calls if line.get("retry_index") == 0]
    assert first_calls and any(line["prompt_sha256"] == prompt_sha for line in first_calls)
    decisions = _rows(run / "model_records.jsonl")
    ask_decision, = [line for line in decisions if line["op"] == "ask"]
    assert ask_decision["mode"] == "choice-gen"
    assert ask_decision["question_request_sha256"] == question_request_sha256(question, "choice-gen")
    assert _on(bench, root, "choice", "session", "stop")["run_state"] == "OK"

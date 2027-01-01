"""Acceptance journeys for the five open transformer arms and single-session controls.

All model-backed commands use the repository's random-init tiny model. Their answers are
not evidence about task quality or phase completion.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from fcl.contracts import files, ledger
from fcl.contracts.canon import root_id, sha256_file
from fcl.runtime import manifest as records
from tests.p0 import clean_tree, runtime_doubles as doubles
from tests.p0.test_arm_ctx_compact import compact_tiny_dir
from tests.p0.test_cli_eval import _compact_cli, asking
from tests.p0.test_cli_journey import PLACE, TINY, bench, cli, f1, questions, stream, worlds
from tests.p0.test_oracle_ctx import dev as oracle_dev

__all__ = ["bench", "cli", "f1", "oracle_dev", "worlds"]

ARMS = ("base", "ctx-full", "ctx-compact", "rag", "oracle-ctx")
ARMS_TEXT = ",".join(ARMS)


def read_json(path: Path) -> dict:
    return json.loads(path.read_bytes())


def cli_json(bench, *argv, expected=0) -> dict:
    done = bench.fcl(*argv, "--json")
    assert done.returncode == expected, (done.stdout, done.stderr)
    if expected == 0:
        assert done.stderr == ""
    return json.loads(done.stdout) if done.stdout else {}


def eval_argv(
    bench, world: Path, runs: Path, arms: str, *extra, rendering="obs", volume="in",
    model_dir: Path | None = None, place=PLACE,
) -> tuple:
    model_dir = bench.model if model_dir is None else model_dir
    return (
        "eval", "--suite", "tr1b", "--layer", "S", "--worlds", "dev", "--world-dir", world,
        "--arms", arms, "--base", TINY, "--model-dir", model_dir, *place,
        "--rendering", rendering, "--volume", volume, "--runs-dir", runs, *extra,
    )


def ledger_for(runs: Path) -> list[dict]:
    return list(ledger.verify_ledger((runs / "ledger.tsv").read_bytes()))


def small_obs_world(bench, source: Path, model: Path, target: Path) -> tuple[Path, str, int]:
    """Make a test-only reduced cut from generated dev; the copy is not an audited volume cut.

    The stream, questions, item basis, and per-item oracle-context snippets remain as generated.
    Item validity, the cut, and manifest are aligned in the copy so all five arms share one request.
    """
    original = files.read_world_manifest(source)
    projection_path = target.parent / f"{target.name}-projection.json"
    tokenizer_sha = sha256_file(model / "tokenizer.json")
    exported = clean_tree.run(
        bench.code, "fcl-eval", "oracle-export", "--oracle-dir", source / "oracle",
        "--split", "dev", "--expected-world", original["world_sha256"],
        "--rendering", "obs", "--volume", "in", "--arm", "oracle-ctx",
        "--tokenizer", model, "--expected-tokenizer", tokenizer_sha,
        "--out", projection_path,
    )
    assert exported.returncode == 0, exported.stderr
    projection = read_json(projection_path)
    stream = files.read_stream(source / files.STREAM_FILES["obs"])
    positions = {root_id(piece.piece_id, piece.text): index + 1 for index, piece in enumerate(stream)}
    candidates = []
    for row in projection["cells"][0]["rows"]:
        roots = {part["root_id"] for part in row["parts"]}
        if roots and roots <= positions.keys():
            candidates.append((max(positions[root] for root in roots), row["item_id"]))
    prefix, item_id = min(candidates)

    shutil.copytree(source, target)
    items = files.read_items(target / files.ITEMS_FILE)
    selected = next(item for item in items if item.item_id == item_id)
    obs_in = files.cell_key("obs", "in")
    assert obs_in in selected.valid_cells
    cuts = files.read_cuts(target / files.CUTS_FILE)
    cuts["obs"]["in"]["pieces"] = prefix
    cuts["obs"]["in"]["item_ids"] = [item_id]
    files.write_cuts(target / files.CUTS_FILE, cuts)
    updated = []
    for item in items:
        if item.item_id == item_id:
            updated.append(item)
            continue
        valid_cells = tuple(cell for cell in item.valid_cells if cell != obs_in)
        gold_by_cell = {cell: gold for cell, gold in item.gold_by_cell.items() if cell in valid_cells}
        updated.append(replace(item, valid_cells=valid_cells, gold_by_cell=gold_by_cell))
    files.write_items(target / files.ITEMS_FILE, updated)
    parameters = dict(original["parameters"])
    if "cut_pieces" in parameters:
        sizes = list(parameters["cut_pieces"]["obs"])
        sizes[0] = prefix
        parameters["cut_pieces"] = {**parameters["cut_pieces"], "obs": sizes}
    files.write_world_manifest(
        target, world_id=original["world_id"], generator_version=original["generator_version"],
        seed=original["seed"], split=original["split"], parameters=parameters,
        tokenizer=original["tokenizer"], seal=original["seal"],
    )
    violations = files.validate_world_dir(target)
    assert violations == [], violations[:5]
    return target, item_id, prefix


def test_five_arm_eval_is_complete_and_rerun_is_idempotent(bench, oracle_dev, tmp_path, compact_tiny_dir):
    """One CLI call runs five arms on a test-only short cut and records it once."""
    world, selected_item, prefix = small_obs_world(
        bench, oracle_dev[0].path, compact_tiny_dir, tmp_path / "small-dev",
    )
    assert prefix <= 5
    runs = tmp_path / "runs"
    place = ("--device", "cpu", "--dtype", "float32", "--served-w", "8192")
    argv = eval_argv(bench, world, runs, ARMS_TEXT, "--json", model_dir=compact_tiny_dir, place=place)
    done = bench.fcl(*argv, HF_HOME=str(world / "oracle"))
    assert (done.returncode, done.stderr) == (0, ""), done
    first = json.loads(done.stdout)
    assert [(row["arm"], row["rendering"]) for row in first["runs"]] == [
        (arm, "obs") for arm in ARMS
    ]
    assert first["start_failures"] == first["replaced"] == []
    assert all(row["question_match"] is True and row["stream_match"] is True for row in first["runs"])
    run_ids = [row["run_id"] for row in first["runs"]]
    assert len(run_ids) == len(set(run_ids)) == len(ARMS)
    for row in first["runs"]:
        assert (row["did"], row["ledger"], row["reason"]) == ("ran", "OK", None)
        assert row["stream_match"] is row["question_match"] is True
        assert (row["status"], row["grade"]) == ("NOT RUN", 0)
        assert (row["rehearsal"], row["evidence_eligible"]) == (True, False)
        run = runs / row["run_id"]
        assert records.read_done(run)["status"] == "OK"
        meta = read_json(run / "score_meta.json")
        assert meta["stream_match"] is meta["question_match"] is True
        assert (meta["rehearsal"], meta["evidence_eligible"]) == (True, False)
        assert {prediction["item_id"] for prediction in doubles.lines(run / "outputs/predictions.jsonl")} == {
            selected_item
        }
        manifest = records.read_manifest(run)
        assert manifest["execution"]["arm"] == row["arm"]
        assert manifest["data"]["rendering"] == "obs"

    ledger_before = (runs / "ledger.tsv").read_bytes()
    done_before = {run_id: (runs / run_id / "DONE").read_bytes() for run_id in run_ids}
    assert [row["run_id"] for row in ledger_for(runs)] == run_ids
    report = read_json(Path(first["out_dir"]) / "report.json")
    assert all(
        sum(
            counts["n"] for counts in row["tiers"]["in"]["scores"]["by_type"].values()
            if type(counts["n"]) is int
        ) == 1
        for row in report["runs"]
    )
    assert [(row["arm"], row["rendering"]) for row in report["runs"]] == [
        (arm, "obs") for arm in ARMS
    ]
    assert all(
        row["status"] == "NOT RUN" and row["grade"] == 0
        and row["rehearsal"] and not row["evidence_eligible"]
        for row in report["runs"]
    )

    rerun_done = bench.fcl(*argv, HF_HOME=str(world / "oracle"))
    assert (rerun_done.returncode, rerun_done.stderr) == (0, ""), rerun_done
    rerun = json.loads(rerun_done.stdout)
    assert [row["run_id"] for row in rerun["runs"]] == run_ids
    assert (runs / "ledger.tsv").read_bytes() == ledger_before
    assert {run_id: (runs / run_id / "DONE").read_bytes() for run_id in run_ids} == done_before
    assert [row["run_id"] for row in ledger_for(runs)] == run_ids


def test_oracle_variant_jobs_keep_each_requested_setting(bench, oracle_dev, tmp_path):
    """k=4/16 seal separate jobs; k=64 stays an explicit NOT RUN job at this cut."""
    world = oracle_dev[0].path
    runs = tmp_path / "runs"
    done = bench.fcl(
        *eval_argv(
            bench, world, runs, "oracle-ctx+k", "--oracle-k", "4,16,64",
            "--json", rendering="obs", volume="in",
        ),
    )
    assert done.returncode == 1, (done.stdout, done.stderr)
    data = json.loads(done.stdout)
    jobs = [row for row in data["runs"] if row["arm"] == "oracle-ctx+k"]
    assert len(jobs) == 2 and all(row["ledger"] == "OK" for row in jobs)
    sealed = {}
    for row in jobs:
        manifest = records.read_manifest(runs / row["run_id"])
        diagnostic = manifest["execution"]["diagnostic_input"]
        sealed[diagnostic["k"]] = (row["run_id"], diagnostic["sha256"])
        assert diagnostic["fill_tokens"] is None
        assert row["stream_match"] is row["question_match"] is True
    assert set(sealed) == {4, 16}
    assert len({run_id for run_id, _ in sealed.values()}) == 2
    assert len({digest for _, digest in sealed.values()}) == 2
    failure, = data["start_failures"]
    assert (failure["variant"], failure["reason"]) == (
        {"flag": "--oracle-k", "value": "64"}, "NOT RUN",
    )
    assert len(ledger_for(runs)) == len(jobs)


def test_oracle_fill_records_served_window_unavailable_and_unconstructible(
    bench, oracle_dev, tmp_path, compact_tiny_dir,
):
    """A built 1024-token context is unavailable at W=512; 8192 is NOT RUN if it cannot be built."""
    world = oracle_dev[0].path
    runs = tmp_path / "runs"
    place = ("--device", "cpu", "--dtype", "float32", "--served-w", "512")
    done = bench.fcl(*eval_argv(
        bench, world, runs, "oracle-ctx-fill", "--oracle-fill-tokens", "1024,8192",
        "--json", rendering="obs", volume="in", model_dir=compact_tiny_dir, place=place,
    ))
    assert done.returncode == 1, (done.stdout, done.stderr)
    data = json.loads(done.stdout)
    jobs = [row for row in data["runs"] if row["arm"] == "oracle-ctx-fill"]
    assert len(jobs) == 1 and jobs[0]["ledger"] == "OK"
    run = runs / jobs[0]["run_id"]
    diagnostic = records.read_manifest(run)["execution"]["diagnostic_input"]
    assert (diagnostic["k"], diagnostic["fill_tokens"]) == (None, 1024)
    assert jobs[0]["question_match"] is jobs[0]["stream_match"] is True
    report = read_json(Path(data["out_dir"]) / "report.json")
    card, = report["runs"]
    assert card["diagnostic"]["fill_tokens"] == 1024
    assert card["diagnostic"]["served_w"] == 512
    assert card["tiers"]["in"]["scores"]["unavailable"] > 0
    assert len(data["start_failures"]) == 1
    assert "NOT RUN" in data["start_failures"][0]["reason"]
    assert len(ledger_for(runs)) == 1


def test_ctx_compact_double_overflow_returns_rc3_and_reports_attempts(cli, f1, monkeypatch):
    """A controlled backend makes the second over-limit summary a reported INVALID run."""
    found = _compact_cli(cli, monkeypatch, "twice")
    runs = found.root / "runs"
    data = found.run(*asking(
        f1, found.root / "model", "--runs-dir", runs, "--arms", "ctx-compact",
        "--volume", "near", "--rendering", "obs", base=f"local:{doubles.MODEL}@{'0' * 40}",
    ), code=3)
    row, = data["runs"]
    assert row["ledger"] == "INVALID"
    run = runs / row["run_id"]
    assert records.read_done(run)["status"] == "INVALID"
    derived = doubles.lines(run / "outputs/derived.jsonl")
    attempts = [attempt for entry in derived if entry["kind"] == "compact" for attempt in entry["attempts"]]
    assert [attempt["outcome"] for attempt in attempts] == ["over_limit", "over_limit"]
    assert [attempt["retry_index"] for attempt in attempts] == [0, 1]
    assert not any(entry["kind"] == "made" for entry in derived)
    report = read_json(Path(data["out_dir"]) / "report.json")
    assert report["compact_activity"]["failed_twice"] == 1
    assert report["compact_activity"]["raw_calls"] == 2
    assert report["runs"][0]["status"] == "NOT RUN" and report["runs"][0]["grade"] == 0
    assert len(ledger_for(runs)) == 1


def test_oracle_session_resume_checks_the_input_and_keeps_paths_private(bench, oracle_dev, tmp_path):
    """An exported input is resumed by its sealed bytes, with a mismatched replacement refused."""
    world = oracle_dev[0].path
    manifest = files.read_world_manifest(world)
    tokenizer_sha = sha256_file(bench.model / "tokenizer.json")
    diagnostic = tmp_path / "diagnostic" / "input.json"
    diagnostic.parent.mkdir()
    exported = clean_tree.run(
        bench.code, "fcl-eval", "oracle-export", "--oracle-dir", world / "oracle",
        "--split", "dev", "--expected-world", manifest["world_sha256"],
        "--rendering", "obs", "--volume", "in,near", "--arm", "oracle-ctx",
        "--tokenizer", bench.model, "--expected-tokenizer", tokenizer_sha,
        "--out", diagnostic,
    )
    assert exported.returncode == 0, exported.stderr
    assert diagnostic.is_file()

    runs, state = tmp_path / "runs", tmp_path / "state" / "diagnostic-session"
    start = cli_json(
        bench, "session", "start", "--group", "transformer", "--arm", "oracle-ctx",
        "--base", TINY, "--model-dir", bench.model, *PLACE,
        "--world-dir", world, "--rendering", "obs", "--volume", "in,near",
        "--state", state, "--runs-dir", runs, "--run-id", "oracle-session",
        "--diagnostic-input", diagnostic, "--on-stop", "suspend",
    )
    run = runs / start["run_id"]
    manifest_bytes = (run / "manifest.json").read_bytes()
    public = records.read_manifest(run)
    assert str(diagnostic).encode() not in manifest_bytes
    flags = public["environment"]["flags"]
    assert not {"--diagnostic-input", "--tokenizer", "--oracle-dir"} & set(flags)
    assert public["execution"]["diagnostic_input"]["sha256"] == sha256_file(diagnostic)

    cli_json(bench, "experience", "add", "--session-file", stream(world, "obs"), "--state", state)
    cli_json(bench, "experience", "close", "--state", state)
    cli_json(bench, "task", "--set", questions(world), "--state", state)
    cli_json(bench, "save", "--snapshot", "kept", "--state", state)
    suspended = cli_json(bench, "session", "stop", "--state", state)
    assert suspended["run_state"] == "SUSPENDED"

    changed = tmp_path / "diagnostic" / "changed.json"
    changed.write_bytes(diagnostic.read_bytes() + b" ")
    events_before = (run / "events.jsonl").read_bytes()
    rejected = bench.fcl(
        "session", "resume", "--state", state, "--run", run,
        "--model-dir", bench.model, "--base", TINY, "--diagnostic-input", changed,
        "--on-stop", "close", "--json",
    )
    assert rejected.returncode == 2 and "diagnostic" in rejected.stderr.lower()
    assert (run / "events.jsonl").read_bytes() == events_before

    resumed = cli_json(
        bench, "session", "resume", "--state", state, "--run", run,
        "--model-dir", bench.model, "--base", TINY, "--diagnostic-input", diagnostic,
        "--on-stop", "close",
    )
    assert resumed["run_id"] == start["run_id"]
    cli_json(bench, "experience", "close", "--state", state)
    added_near = cli_json(
        bench, "experience", "add", "--session-file", stream(world, "obs"), "--state", state,
    )
    assert added_near["cell"] == "near" and added_near["added"] > 0
    cli_json(bench, "experience", "close", "--state", state)
    cli_json(bench, "task", "--set", questions(world), "--state", state)
    stopped = cli_json(bench, "session", "stop", "--state", state)
    assert stopped["run_state"] == "OK"
    assert records.read_done(run)["status"] == "OK"
    report_dir = tmp_path / "oracle-report"
    report = cli_json(
        bench, "report", "--run", run, "--oracle-dir", world / "oracle",
        "--tokenizer", bench.model, "--out-dir", report_dir,
    )
    assert report["status"] == "NOT RUN" and report["grade"] == 0
    assert (run / "score_meta.json").is_file()
    assert read_json(run / "score_meta.json")["question_match"] is True

    stale_input = tmp_path / "diagnostic" / "retract.json"
    reexported = clean_tree.run(
        bench.code, "fcl-eval", "oracle-export", "--oracle-dir", world / "oracle",
        "--split", "dev", "--expected-world", manifest["world_sha256"],
        "--rendering", "obs", "--volume", "near", "--arm", "oracle-ctx",
        "--tokenizer", bench.model, "--expected-tokenizer", tokenizer_sha,
        "--out", stale_input,
    )
    assert reexported.returncode == 0, reexported.stderr
    stale_state, stale_runs = tmp_path / "stale-state", tmp_path / "stale-runs"
    stale_start = cli_json(
        bench, "session", "start", "--group", "transformer", "--arm", "oracle-ctx",
        "--base", TINY, "--model-dir", bench.model, *PLACE,
        "--world-dir", world, "--rendering", "obs", "--volume", "near",
        "--state", stale_state, "--runs-dir", stale_runs, "--run-id", "oracle-retract",
        "--diagnostic-input", stale_input, "--on-stop", "close",
    )
    stale_run = stale_runs / stale_start["run_id"]
    added = cli_json(
        bench, "experience", "add", "--session-file", stream(world, "obs"), "--state", stale_state,
    )
    cli_json(bench, "experience", "close", "--state", stale_state)
    projection = read_json(stale_input)
    all_roots = {piece["root_id"] for piece in added["pieces"]}
    input_row = next(
        row for cell in projection["cells"] if cell["tier"] == "near"
        for row in cell["rows"]
        if row["parts"] and {part["root_id"] for part in row["parts"]} < all_roots
    )
    item_id = input_row["item_id"]
    selected = {part["root_id"] for part in input_row["parts"]}
    unselected = next(iter(all_roots - selected))
    cli_json(bench, "ask", "--set", questions(world), "--item", item_id, "--state", stale_state)
    cli_json(bench, "source", "retract", "--root", unselected, "--state", stale_state)
    cli_json(bench, "experience", "close", "--state", stale_state)
    assert cli_json(
        bench, "ask", "--set", questions(world), "--item", item_id, "--state", stale_state,
    )["answers"][0]["item_id"] == item_id
    selected_root = next(iter(selected))
    cli_json(bench, "source", "retract", "--root", selected_root, "--state", stale_state)
    cli_json(bench, "experience", "close", "--state", stale_state)
    stale = bench.fcl(
        "ask", "--set", questions(world), "--item", item_id, "--state", stale_state, "--json",
    )
    assert stale.returncode == 2 and "diagnostic" in stale.stderr.lower()
    assert records.read_manifest(stale_run)["execution"]["arm"] == "oracle-ctx"
    stopped = cli_json(bench, "session", "stop", "--state", stale_state)
    assert stopped["run_state"] in ("OK", "INVALID")


@pytest.mark.parametrize("arm", ["rag", "ctx-compact"])
def test_rag_and_compact_sessions_restore_replace_retract_and_ask(
    bench, f1, tmp_path, arm, compact_tiny_dir,
):
    """Both source-selecting arms survive save/restore and rebuild after source edits."""
    model = compact_tiny_dir if arm == "ctx-compact" else bench.model
    served_w = "8192" if arm == "ctx-compact" else PLACE[-1]
    place = ("--device", "cpu", "--dtype", "float32", "--served-w", served_w)
    runs, state, run_id = tmp_path / arm / "runs", tmp_path / arm / "state" / "session", f"{arm}-session"
    runs.mkdir(parents=True)
    start = cli_json(
        bench, "session", "start", "--group", "transformer", "--arm", arm,
        "--base", TINY, "--model-dir", model, *place,
        "--world-dir", f1, "--rendering", "doc", "--volume", "in,near",
        "--state", state, "--runs-dir", runs, "--run-id", run_id, "--on-stop", "suspend",
    )
    added_in = cli_json(bench, "experience", "add", "--session-file", stream(f1), "--state", state)
    cli_json(bench, "experience", "close", "--state", state)
    cli_json(bench, "task", "--set", questions(f1), "--state", state)
    added_near = cli_json(bench, "experience", "add", "--session-file", stream(f1), "--state", state)
    cli_json(bench, "experience", "close", "--state", state)
    cli_json(bench, "task", "--set", questions(f1), "--state", state)
    saved = cli_json(bench, "save", "--snapshot", "kept", "--state", state)
    original_digest = saved["state_digest"]

    suspended = cli_json(bench, "session", "stop", "--state", state)
    assert suspended["run_state"] == "SUSPENDED"
    resumed = cli_json(
        bench, "session", "resume", "--state", state, "--run", runs / run_id,
        "--model-dir", model, "--base", TINY, "--on-stop", "close",
    )
    assert resumed["run_id"] == run_id
    cli_json(bench, "experience", "close", "--state", state)
    assert cli_json(bench, "session", "status", "--state", state)["state_digest"] == original_digest

    near_root = added_near["pieces"][0]["root_id"]
    replacement = tmp_path / arm / "replacement.txt"
    replacement.write_text("The porter moved the note to the station.", encoding="utf-8")
    replaced = cli_json(
        bench, "source", "replace", "--root", near_root, "--file", replacement, "--state", state,
    )
    assert replaced["root_id"] != near_root
    cli_json(bench, "experience", "close", "--state", state)
    cli_json(bench, "ask", "--set", questions(f1), "--item", "F1-q1", "--state", state)
    assert cli_json(bench, "session", "status", "--state", state)["state_digest"] != original_digest

    restored = cli_json(bench, "restore", "--snapshot", "kept", "--state", state)
    assert restored["state_digest"] == original_digest
    cli_json(bench, "experience", "close", "--state", state)
    cli_json(bench, "ask", "--set", questions(f1), "--item", "F1-q1", "--state", state)
    assert cli_json(bench, "session", "status", "--state", state)["state_digest"] == original_digest

    retracted = cli_json(bench, "source", "retract", "--root", near_root, "--state", state)
    assert retracted["state_digest"] != original_digest
    cli_json(bench, "experience", "close", "--state", state)
    cli_json(bench, "ask", "--set", questions(f1), "--item", "F1-q1", "--state", state)
    stopped = cli_json(bench, "session", "stop", "--state", state)
    assert stopped["run_state"] == "OK"
    run = runs / start["run_id"]
    assert records.read_done(run)["status"] == "OK"
    assert read_json(run / "manifest.json")["execution"]["arm"] == arm


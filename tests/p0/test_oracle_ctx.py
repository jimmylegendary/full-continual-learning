"""Evidence projection, runtime binding, and independent diagnostic scoring."""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import replace
from types import SimpleNamespace

import pytest
from tokenizers import Tokenizer, models, pre_tokenizers

from fcl.bench.arms.manifest import arm_settings
from fcl.bench.arms.oracle_ctx import build_context
from fcl.bench.audit.load import Stream
from fcl.bench.data.tokens import TokenCounter
from fcl.bench.eval import main, oracle_input, report, score
from fcl.cli import commands
from fcl.contracts import canon, files, registry
from fcl.contracts.adapter import arm_manifest_sha256
from fcl.contracts.diagnostic import (
    DIAGNOSTIC_ARMS,
    DIAGNOSTIC_NAME,
    FILL_VALUES,
    K_VALUES,
    decode_input,
    diagnostic_bytes,
)
from fcl.contracts.errors import ContractError, FormatError
from fcl.runtime import manifest as records
from fcl.runtime.recorder import DERIVED_NAME, read_suspension
from tests.p0 import runtime_doubles as doubles
from tests.p0.test_data_names import build_test_counter
from tests.p0.test_eval_score import (
    Harness,
    Scripted,
    append,
    copy_run,
    f1,
    good,
    reseal,
    rewrite_manifest,
    save,
    scored,
    sealed_world,
    worlds,
)
from tests.p0.test_world_generate import write_folder

__all__ = ["f1", "good", "worlds"]


@pytest.fixture(scope="module")
def dev(tmp_path_factory):
    folder = tmp_path_factory.mktemp("diagnostic-world")
    tok = folder / "tokenizer"
    tok.mkdir()
    counter = build_test_counter(tok)
    world = write_folder(folder, "dev", 1000000, counter)
    return world, counter, tok / "tokenizer.json"


@pytest.fixture
def arms(monkeypatch):
    check = registry.check_arm

    def permitted(group, arm):
        if group != "transformer" or arm not in DIAGNOSTIC_ARMS:
            return check(group, arm)

    monkeypatch.setattr(registry, "check_arm", permitted)


def project(dev, rendering="obs", tiers=("over2",), arm="oracle-ctx", **selection):
    world, counter, _ = dev
    return oracle_input.build_input(
        world.path, files.read_world_manifest(world.path), rendering=rendering, tiers=tiers,
        arm=arm, harness_seed=0, tokenizer=counter, **selection,
    )


def exporter(dev, out, *, rendering="obs", arm="oracle-ctx"):
    world, counter, tok = dev
    manifest = files.read_world_manifest(world.path)
    return [
        "oracle-export", "--oracle-dir", str(world.path / "oracle"), "--split", "dev",
        "--expected-world", manifest["world_sha256"], "--rendering", rendering, "--volume", "over2",
        "--arm", arm, "--tokenizer", str(tok), "--expected-tokenizer", counter.sha256,
        "--out", str(out),
    ]


@pytest.mark.parametrize("rendering", ["obs", "doc"])
def test_export_matches_min_conflict_and_empty_context(dev, tmp_path, rendering):
    world, counter, _ = dev
    out = tmp_path / "input.json"
    command = exporter(dev, out, rendering=rendering)
    assert main.main(command) == 0
    projection = project(dev, rendering)
    assert out.read_bytes() == projection.data
    inode = out.stat().st_ino
    assert main.main(command) == 0 and out.stat().st_ino == inode
    plain = json.loads(projection.data)
    assert type(plain["world_seed"]) is int and plain["world_seed"] == 1000000
    assert projection.data == canon.json_bytes(plain) + b"\n"
    assert all(word not in projection.data for word in (b'"gold"', b'"option_types"', b'oracle/'))
    piece_map = {
        canon.root_id(piece.piece_id, piece.text): piece.text for piece in world.streams[rendering]
    }
    rows = projection.cells["over2"].rows
    observed = set()
    for item in world.items:
        if item.item_id not in rows:
            continue
        row = rows[item.item_id]
        ctx = world.ctx(item.item_id)[rendering]
        actual = build_context(row.parts)
        assert actual == ctx["conflict" if item.type == "revise" else "min"]
        assert row.context_tokens == counter.count(actual)
        assert all(part.matches(piece_map[part.root_id]) for part in row.parts)
        observed.add(item.type)
        if item.type == "unknown":
            assert row.parts == () and row.context_tokens == 0
    assert {"revise", "unknown"} <= observed


@pytest.mark.parametrize(("changed", "expected"), [
    ("missing-former", "conflict differs"),
    ("wrong-former", "conflict differs"),
    ("free-text", "min differs"),
], ids=("missing-former", "wrong-former", "free-text"))
def test_canonical_oracle_checks_both_strings(dev, tmp_path, changed, expected):
    world, counter, _ = dev
    item = next(item for item in world.items if item.type == "revise"
                and world.ctx(item.item_id)["doc"]["min"] != world.ctx(item.item_id)["doc"]["conflict"])
    copy = tmp_path / "world"
    shutil.copytree(world.path, copy)
    path = copy / files.oracle_ctx_file(item.item_id)
    ctx = files.read_oracle_ctx(path)
    if changed == "free-text":
        ctx["doc"]["min"] += "\nAn unrelated sentence."
    elif changed == "missing-former":
        ctx["doc"]["conflict"] = ctx["doc"]["min"]
    else:
        ctx["doc"]["conflict"] = f"{world.streams['doc'][0].text}\n{ctx['doc']['min']}"
    files.write_oracle_ctx(copy, ctx)
    rewrite_manifest(copy)
    manifest = files.read_world_manifest(copy)
    root, verified = oracle_input.open_oracle(
        copy / "oracle", split="dev", expected_world=manifest["world_sha256"]
    )
    with pytest.raises(FormatError, match=expected):
        oracle_input.build_input(
            root, verified, rendering="obs", tiers=("over2",),
            arm="oracle-ctx", harness_seed=0, tokenizer=counter,
        )


def test_a_diagnostic_file_has_closed_records_and_no_oracle_path(dev):
    projection = project(dev)
    data = json.loads(projection.data)
    data["gold"] = "hidden"
    raw = diagnostic_bytes(data)
    with pytest.raises(FormatError, match="gold"):
        decode_input(raw, canon.sha256_hex(raw))
    del data["gold"]
    row = next(row for row in data["cells"][0]["rows"] if row["parts"])
    part = row["parts"][0]
    part["text"] = "oracle/items.jsonl"
    part["text_sha256"] = canon.sha256_hex(part["text"].encode())
    part["spans"] = [{"start": 0, "end": len(part["text"])}]
    raw = diagnostic_bytes(data)
    with pytest.raises(FormatError, match="oracle path"):
        decode_input(raw, canon.sha256_hex(raw))


def test_distractors_are_a_ranked_prefix_in_the_same_cut(dev):
    world, _, _ = dev
    stream = world.streams["obs"]
    index = {canon.root_id(piece.piece_id, piece.text): i for i, piece in enumerate(stream)}
    selected = [
        project(dev, arm="oracle-ctx+k", k=k).cells["over2"] for k in K_VALUES
    ]
    evidence = project(dev).cells["over2"].rows
    seen = 0
    for item_id, row in evidence.items():
        choices = [cell.rows[item_id] for cell in selected]
        if any(choice.reason for choice in choices):
            continue
        roots = [{part.root_id for part in choice.parts} for choice in choices]
        base = {part.root_id for part in row.parts}
        assert base < roots[0] < roots[1] < roots[2]
        assert [len(values - base) for values in roots] == list(K_VALUES)
        for cell, choice in zip(selected, choices, strict=True):
            order = [index[part.root_id] for part in choice.parts]
            assert order == sorted(set(order)) and max(order) < cell.pieces
        seen += 1
    assert seen > 0


def test_a_short_cut_is_explicitly_not_run(dev):
    world, _, _ = dev
    tier = next(tier for tier, cut in world.cuts["doc"].items()
                if cut["item_ids"] and cut["pieces"] < max(K_VALUES))
    cell = project(dev, "doc", (tier,), "oracle-ctx+k", k=max(K_VALUES)).cells[tier]
    assert cell.status == "NOT RUN"
    assert {row.reason for row in cell.rows.values()} == {"too-few-distractors"}


def test_candidates_exclude_future_evidence_duplicates_and_wrong_family():
    pieces = tuple(
        files.Piece("s1", i + 1, f"p{i}", text) for i, text in enumerate(
            ["now", "old", "other family", "one", "future"]
        )
    )
    physical = (*pieces[:4], pieces[3], pieces[4])
    labels = [
        {"stmts": ["evidence"], "family": "F1"},
        {"stmts": ["superseded"], "family": "F1"},
        {"stmts": ["other"], "family": "F2"},
        {"stmts": ["ok"], "family": "F1"},
        {"stmts": ["ok"], "family": "F1"},
        {"stmts": ["future"], "family": "F1"},
    ]
    stream = Stream("obs", physical, tuple(labels), {}, {}, {})
    item = SimpleNamespace(item_id="question", family="F1")
    args = stream, 5, {"evidence", "superseded"}, "f" * 64, 83, item
    ranked = oracle_input._candidates(*args, same_family=True)
    assert [(index, part.text) for index, part in ranked] == [(3, "one")]
    ranked = oracle_input._candidates(*args, same_family=False)
    assert {index for index, _ in ranked} == {2, 3} and len(ranked) == 2


@pytest.fixture
def byte_counter(tmp_path):
    folder = tmp_path / "bytes"
    folder.mkdir()
    alphabet = sorted(pre_tokenizers.ByteLevel.alphabet())
    tokenizer = Tokenizer(models.BPE({text: i for i, text in enumerate(alphabet)}, []))
    tokenizer.pre_tokenizer = pre_tokenizers.ByteLevel(add_prefix_space=False)
    tokenizer.save(str(folder / "tokenizer.json"))
    return TokenCounter(folder), folder


@pytest.mark.parametrize("target", FILL_VALUES)
def test_fill_retokenizes_the_join_at_utf8_boundaries(byte_counter, target):
    tokenizer, _ = byte_counter
    base = oracle_input._part(files.Piece("s1", 1, "p1", "évidence"))
    long = oracle_input._part(files.Piece("s1", 2, "p2", "é" + "a" * target))
    parts = {0: base}
    size, reason = oracle_input._fill(parts, [(1, long)], target, tokenizer)
    actual = build_context(tuple(parts.values()))
    assert (size, reason) == (target, None)
    assert tokenizer.count(actual) == target
    assert sum(tokenizer.count(part.text) for part in parts.values()) == target - 1
    assert long.text.startswith(parts[1].text)
    assert parts[1].matches(long.text)


def test_fill_impossibility_is_explicit(byte_counter):
    tokenizer, _ = byte_counter
    base = oracle_input._part(files.Piece("s1", 1, "p1", "enough"))
    assert oracle_input._fill({0: base}, [], 5, tokenizer) == (6, "evidence-over-target")
    assert oracle_input._fill({0: base}, [], 512, tokenizer) == (6, "exact-length-unavailable")
    no_boundary = oracle_input._part(files.Piece("s1", 2, "p2", "é" * 512))
    assert oracle_input._fill({0: base}, [(1, no_boundary)], 512, tokenizer) == (
        6, "exact-length-unavailable"
    )


def _harness(dev, tmp_path, *, rendering="obs", tiers=("over2",), served_w=2048):
    world, counter, _ = dev
    projection = project(dev, rendering, tiers)
    source = tmp_path / "projection.json"
    oracle_input.publish(source, projection)

    class DiagnosticBackend(Scripted):
        def __init__(self, spec, meter, raw_sink, before_op):
            super().__init__(spec, meter, raw_sink, before_op,
                             record={"tokenizer_sha256": counter.sha256})

        def count_tokens(self, prompt):
            length = counter.count(prompt)
            if self._token_counts is not None:
                self._token_counts[canon.sha256_hex(prompt.encode())] = length
            return length

    harness = Harness(
        tmp_path, world.path, arm="oracle-ctx", rendering=rendering, tiers=tiers,
        answers={item.item_id: item.gold for item in world.items}, backend=DiagnosticBackend,
        served_w=served_w, seeds={"harness_seed": projection.harness_seed}, diagnostic=projection,
    )
    harness.arguments["config"] = replace(
        harness.arguments["config"], diagnostic_input=str(source),
        diagnostic_input_sha256=projection.sha256,
    )
    return harness, projection


def test_runtime_seals_the_input_and_binds_each_use(arms, dev, monkeypatch, tmp_path):
    world, _, tok = dev
    harness, projection = _harness(dev, tmp_path, served_w=40)
    run = harness.play()
    assert (run / DIAGNOSTIC_NAME).read_bytes() == projection.data
    assert records.read_done(run)["outputs"][DIAGNOSTIC_NAME] == projection.sha256
    assert records.read_manifest(run)["execution"]["diagnostic_input"] == projection.seal
    uses = doubles.lines(run / DERIVED_NAME)
    asked = {event["item_id"]: event["request_sha256"]
             for event in doubles.lines(run / "events.jsonl") if event["event"] == "asked"}
    assert uses and len(uses) == len(asked)
    for row in uses:
        want = projection.row(row["tier"], row["item_id"])
        assert row["question_request_sha256"] == asked[row["item_id"]]
        assert row["parts"] == [part.reference() for part in want.parts]
    result, meta = scored(run, world.path, extra=("--tokenizer", str(tok)))
    assert result["invalid_reasons"] == []
    assert meta["question_match"] is True and meta["evidence_blockers"] == ["diagnostic_arm"]
    assert len(doubles.lines(run / "outputs/calls.jsonl")) == 0
    published = report.describe_run(run, oracle_dir=world.path / "oracle", tokenizer=tok)
    assert published["diagnostic"]["served_w"] == 40
    assert "진단 과제별 정답률" in report.render_markdown([published])
    requests = []

    def evaluate(argv, context):
        requests.append(argv)
        return main.main([os.fspath(part) for part in argv])

    monkeypatch.setattr(commands, "_evaluate", evaluate)
    commands.report(
        SimpleNamespace(run=run, oracle_dir=world.path / "oracle", out_dir=tmp_path / "report"),
        commands.Context(None, {"FCL_EVAL_TOKENIZER": str(tok)}, ()),
    )
    assert [argv[0] for argv in requests] == ["score", "report"]
    assert all(argv[argv.index("--tokenizer") + 1] == str(tok) for argv in requests)


def test_runtime_refuses_oracle_transport_before_any_file_open(arms, dev, tmp_path):
    world, _, _ = dev
    harness, _ = _harness(dev, tmp_path)
    harness.arguments["config"] = replace(
        harness.arguments["config"], diagnostic_input=str(world.path / "oracle" / "items.jsonl"),
    )
    with doubles.running(**harness.arguments) as client:
        refused = client.send("session_start", harness.payload)
        assert refused.error.code == "BAD_REQUEST" and "unsafe path" in refused.error.message
    assert not harness.run.exists()


@pytest.mark.parametrize("op", ["source_retract", "source_replace"])
def test_retract_or_replace_only_refuses_affected_questions(arms, dev, tmp_path, op):
    harness, projection = _harness(dev, tmp_path)
    rows = list(projection.cells["over2"].rows.values())
    affected = next(row for row in rows if row.parts)
    root = affected.parts[0].root_id
    unaffected = next(row for row in rows if root not in {part.root_id for part in row.parts})
    with doubles.running(**harness.arguments) as client:
        client.ok("session_start", harness.payload)
        client.ok("experience_add", {"pieces": [
            {"kind": harness.rendering, **piece.to_record()}
            for piece in harness.stream[:harness.cuts["over2"]["pieces"]]
        ]})
        args = {"text": "A replacement."} if op == "source_replace" else {}
        client.ok(op, {"root_id": root, **args})
        client.ok("end_feed")
        refused = harness.ask(client, affected.item_id)
        assert refused.error.code == "BAD_REQUEST" and "no longer live" in refused.error.message
        assert harness.ask(client, unaffected.item_id).error is None


def test_suspend_and_restore_keep_the_diagnostic_seal(arms, dev, tmp_path):
    harness, projection = _harness(dev, tmp_path)
    config = harness.arguments["config"]
    harness.arguments["config"] = replace(config, on_shutdown="suspend")
    with doubles.running(**harness.arguments) as client:
        client.ok("session_start", harness.payload)
        harness.feed(client, "over2")
        client.ok("shutdown")
    suspended = read_suspension(harness.run)
    assert suspended.event["diagnostic_input_sha256"] == projection.sha256
    file = harness.run / DIAGNOSTIC_NAME
    file.write_bytes(projection.data + b"\n")
    with pytest.raises(ContractError, match="diagnostic-input.json is not the one"):
        read_suspension(harness.run)
    file.write_bytes(projection.data)
    harness.arguments["config"] = config
    with doubles.running(**harness.arguments) as client:
        client.ok("session_start", harness.payload)
        client.ok("restore")
        client.ok("end_feed")
        for item_id in harness.asked_in("over2"):
            assert harness.ask(client, item_id).error is None
        client.ok("shutdown")
    assert records.read_done(harness.run)["outputs"][DIAGNOSTIC_NAME] == projection.sha256


def test_score_rejects_a_coherently_rehashed_diagnostic_submission(arms, dev, tmp_path):
    world, counter, tok = dev
    harness, projection = _harness(dev, tmp_path)
    run = harness.play()
    record = json.loads(projection.data)
    record["cells"][0]["rows"][0]["context_tokens"] += 1
    data = diagnostic_bytes(record)
    sha = canon.sha256_hex(data)
    save(run / DIAGNOSTIC_NAME, data)
    settings = arm_settings("oracle-ctx", False, diagnostic={**projection.seal, "sha256": sha},
                            tokenizer_sha256=counter.sha256)
    reseal(run, execution__diagnostic_input__sha256=sha,
           execution__arm_manifest_sha256=arm_manifest_sha256(settings))
    assert records.verify_outputs(run, records.read_done(run))["mismatched"] == []
    with pytest.raises(FormatError, match="independently reconstructed bytes"):
        score.evaluate(run, world.path / "oracle", "gen", tokenizer=tok)


def test_score_interim_and_ledger_require_the_identical_tokenizer(arms, dev, byte_counter, tmp_path):
    world, _, tok = dev
    _, alternative = byte_counter
    harness, _ = _harness(dev, tmp_path)
    run = harness.play()
    scored(run, world.path, extra=("--tokenizer", str(tok)))
    active = copy_run(run, tmp_path / "active")
    (active / "DONE").unlink()
    valid = score.evaluate(active, world.path / "oracle", "gen", interim=True, tokenizer=tok)
    assert valid.result["invalid_reasons"] == []
    ledger = tmp_path / "ledger.tsv"
    for given, why in ((None, "tokenizer.*required"), (alternative, "tokenizer SHA-256 differs")):
        with pytest.raises(FormatError, match=why):
            score.evaluate(run, world.path / "oracle", "gen", tokenizer=given)
        with pytest.raises(FormatError, match=why):
            score.evaluate(active, world.path / "oracle", "gen", interim=True, tokenizer=given)
        extra = () if given is None else ("--tokenizer", str(given))
        append(run, world.path, ledger, code=2, extra=extra)
        assert not ledger.exists()
    append(run, world.path, ledger, extra=("--tokenizer", str(tok)))
    assert ledger.exists()


@pytest.mark.parametrize("mismatch", ["split", "world-hash", "seal"])
def test_manifest_is_verified_before_oracle_listing(f1, good, monkeypatch, tmp_path, mismatch):
    run = copy_run(good, tmp_path)
    world = f1 if mismatch != "seal" else sealed_world(tmp_path / "sealed", f1)
    scored(run, f1)
    manifest = files.read_world_manifest(world)
    split, sha = manifest["split"], manifest["world_sha256"]
    if mismatch == "split":
        split = "train"
        reseal(run, data__split_id=split)
    elif mismatch == "world-hash":
        sha = "0" * 64
        reseal(run, data__world_sha256=sha)
    else:
        reseal(run, data__split_id=split, data__seal_manifest_sha256=manifest["seal"]["manifest_sha256"])
    assert records.read_manifest(run)["data"]["split_id"] == split
    visited = []
    listdir = os.listdir

    def watched(path):
        if os.fspath(path) == str(world / "oracle"):
            visited.append("oracle")
        return listdir(path)

    monkeypatch.setattr(os, "listdir", watched)
    for command in (
        ["score", "--run-dir", str(run), "--mode", "gen"],
        ["ledger", "append", "--run-dir", str(run), "--ledger", str(tmp_path / "ledger.tsv")],
        ["oracle-export", "--split", split, "--expected-world", sha, "--rendering", "obs",
         "--arm", "oracle-ctx", "--expected-tokenizer", "0" * 64, "--out", str(tmp_path / "out")],
    ):
        assert main.main([*command, "--oracle-dir", str(world / "oracle")]) == 2
    assert visited == []

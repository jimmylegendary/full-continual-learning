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
from fcl.bench.eval import integrity, main, oracle_input, report, score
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
    relist,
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


def _harness(
    dev, tmp_path, *, rendering="obs", tiers=("over2",), served_w=2048,
    prompt_tokenizer=None, model_record=None,
):
    world, counter, _ = dev
    projection = project(dev, rendering, tiers)
    source = tmp_path / "projection.json"
    oracle_input.publish(source, projection)

    class DiagnosticBackend(Scripted):
        def __init__(self, spec, meter, raw_sink, before_op):
            super().__init__(spec, meter, raw_sink, before_op,
                             record={
                                 "tokenizer_sha256": counter.sha256,
                                 "files": {"tokenizer.json": counter.sha256},
                                 **(model_record or {}),
                             })

        def count_tokens(self, prompt):
            length = (
                prompt_tokenizer.count_prompt(prompt, chat_template=True)
                if prompt_tokenizer is not None else counter.count(prompt)
            )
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


def _prompt_of_exact_size(runtime_tokenizer, *, chat_template, target):
    low, high = 0, target + 8
    while low < high:
        middle = (low + high) // 2
        prompt = " ".join(["hello"] * middle)
        measured = runtime_tokenizer.count_prompt(prompt, chat_template=chat_template)
        if measured < target:
            low = middle + 1
        else:
            high = middle
    prompt = " ".join(["hello"] * low)
    assert runtime_tokenizer.count_prompt(prompt, chat_template=chat_template) == target
    return prompt


@pytest.fixture
def templated_prompt_tokenizer(tmp_path):
    from tokenizers import Tokenizer, models, pre_tokenizers
    from transformers import PreTrainedTokenizerFast

    raw = Tokenizer(models.WordLevel(
        {"[UNK]": 0, "<s>": 1, "hello": 2, "user": 3, "assistant": 4, ":": 5},
        unk_token="[UNK]",
    ))
    raw.pre_tokenizer = pre_tokenizers.Whitespace()
    template = (
        "{{ bos_token }}{% for message in messages %}{{ message['role'] }}: "
        "{{ message['content'] }}{% endfor %}{% if add_generation_prompt %}assistant:{% endif %}"
    )
    saved = PreTrainedTokenizerFast(
        tokenizer_object=raw, unk_token="[UNK]", bos_token="<s>", chat_template=template,
    )
    folder = tmp_path / "chat-tokenizer"
    saved.save_pretrained(folder)
    hashes = {
        name: canon.sha256_file(folder / name)
        for name in score._RuntimePromptTokenizer._FILES if (folder / name).is_file()
    }
    model = {
        "files": hashes,
        "tokenizer_sha256": hashes["tokenizer.json"],
        "chat_template_sha256": canon.sha256_hex(template.encode()),
    }
    return score._RuntimePromptTokenizer(folder, model), model


def _unavailable_proof(text, tokens, *, index=1):
    return {
        "ask_index": index,
        "text_sha256": canon.sha256_hex(text.encode()),
        "tokens_in": tokens,
        "reserve_tokens": 40,
        "served_w": 2048,
    }


def test_diagnostic_unavailable_checks_chat_template_length_and_reask_index(templated_prompt_tokenizer):
    tokenizer, model = templated_prompt_tokenizer
    run = SimpleNamespace(arm="oracle-ctx", manifest={"model": model})
    available = _prompt_of_exact_size(tokenizer, chat_template=True, target=2008)
    available_proof = _unavailable_proof(available, 2009)
    assert 2008 + 40 == 2048
    assert not integrity._unavailable_matches(
        [available_proof], 2048, {"prompt": available}, 40, run=run,
        tokenizer=tokenizer, chat_template=True,
    )

    too_long = _prompt_of_exact_size(tokenizer, chat_template=True, target=2010)
    valid_reask = _unavailable_proof(too_long, 2010, index=2)
    assert integrity._unavailable_matches(
        [valid_reask], 2048, {"prompt": too_long}, 40, run=run,
        tokenizer=tokenizer, chat_template=True, ask_index=2,
    )
    wrong_reask = {**valid_reask, "ask_index": 1}
    assert not integrity._unavailable_matches(
        [wrong_reask], 2048, {"prompt": too_long}, 40, run=run,
        tokenizer=tokenizer, chat_template=True, ask_index=2,
    )


def test_diagnostic_unavailable_checks_plain_token_length(byte_counter):
    counter, folder = byte_counter
    tok = folder / "tokenizer.json"
    digest = counter.sha256
    model = {
        "files": {"tokenizer.json": digest},
        "tokenizer_sha256": digest,
        "chat_template_sha256": None,
    }
    tokenizer = score._RuntimePromptTokenizer(tok, model)
    run = SimpleNamespace(arm="oracle-ctx", manifest={"model": model})
    prompt = "a" * 2008
    assert tokenizer.count_prompt(prompt, chat_template=False) == 2008
    inflated = _unavailable_proof(prompt, 2009)
    assert not integrity._unavailable_matches(
        [inflated], 2048, {"prompt": prompt}, 40, run=run,
        tokenizer=tokenizer, chat_template=False,
    )


def test_reasked_diagnostic_unavailable_uses_the_sealed_chat_prompt_length(arms, dev, tmp_path):
    world, _, _ = dev
    asset_dir, prompt_tokenizer, model_record = _chat_assets_with_dev_tokenizer(dev, tmp_path)
    harness, _ = _harness(
        dev, tmp_path / "reasked", served_w=40,
        prompt_tokenizer=prompt_tokenizer, model_record=model_record,
    )

    def ask_twice(client, item_id):
        first = harness.ask(client, item_id)
        second = harness.ask(client, item_id)
        assert first.error is None and second.error is None

    run = harness.play(ask=ask_twice)
    tokenizer = asset_dir / "tokenizer.json"
    _, pristine = scored(run, world.path, extra=("--tokenizer", str(tokenizer)))
    assert pristine["question_match"] is True

    events = doubles.lines(run / "events.jsonl")
    proof_index = next(
        index for index, event in enumerate(events)
        if event["event"] == "unavailable" and event["ask_index"] == 2
    )
    proof = events[proof_index]
    events[proof_index] = {**proof, "tokens_in": proof["tokens_in"] + 1}
    save(run / "events.jsonl", b"".join(canon.json_bytes(event) + b"\n" for event in events))
    relist(run)

    _, meta = scored(run, world.path, extra=("--tokenizer", str(tokenizer)))
    assert meta["question_match"] is False
    assert meta["question_difference"] == {
        "kind": "unavailable", "item_id": proof["item_id"], "tier": proof["tier"],
    }


def _chat_assets_with_dev_tokenizer(dev, root):
    from transformers import AutoTokenizer

    _, counter, tokenizer_path = dev
    folder = root / "chat-model"
    folder.mkdir(parents=True)
    for name in score._RuntimePromptTokenizer._FILES:
        source = tokenizer_path.parent / name
        if source.is_file():
            shutil.copyfile(source, folder / name)
    fast = AutoTokenizer.from_pretrained(folder, local_files_only=True, trust_remote_code=False)
    template = fast.chat_template
    hashes = {
        name: canon.sha256_file(folder / name)
        for name in score._RuntimePromptTokenizer._FILES if (folder / name).is_file()
    }
    hashes["model.safetensors"] = doubles.HASH
    model_record = {
        "files": hashes,
        "tokenizer_sha256": counter.sha256,
        "chat_template_sha256": canon.sha256_hex(template.encode()),
    }
    model = {"files": hashes, **{key: value for key, value in model_record.items()
                                  if key != "files"}}
    prompt_tokenizer = score._RuntimePromptTokenizer(folder, model)
    assert prompt_tokenizer.chat_template_sha256 == model["chat_template_sha256"]
    return folder, prompt_tokenizer, model_record


def _integrated_chat_inflated_length(arms, dev, tmp_path):
    world, _, _ = dev
    asset_dir, prompt_tokenizer, model_record = _chat_assets_with_dev_tokenizer(dev, tmp_path)
    tiers = ("in", "near", "over2")
    low, low_projection = _harness(
        dev, tmp_path / "low", tiers=tiers, served_w=40,
        prompt_tokenizer=prompt_tokenizer, model_record=model_record,
    )
    low_run = low.play()
    high, high_projection = _harness(
        dev, tmp_path / "high", tiers=tiers, served_w=2048,
        prompt_tokenizer=prompt_tokenizer, model_record=model_record,
    )
    run = high.play()

    low_events = doubles.lines(low_run / "events.jsonl")
    declined = {
        (event["item_id"], event["tier"], event["ask_index"]): event
        for event in low_events if event["event"] == "unavailable"
    }
    assert len(declined) > 0
    for (item_id, tier, _), proof in declined.items():
        row = low_projection.row(tier, item_id)
        question = low.questions[item_id]
        parts = integrity.request_parts(
            "oracle-ctx", row.parts, question, "gen", chat_template=True,
        )
        measured = prompt_tokenizer.count_prompt(parts["prompt"], chat_template=True)
        assert proof["tokens_in"] == measured and measured + 40 > 40
    events = doubles.lines(run / "events.jsonl")
    asked = [event for event in events if event["event"] == "asked"]
    assert len(asked) == len(declined)
    for event in asked:
        row = high_projection.row(event["tier"], event["item_id"])
        question = high.questions[event["item_id"]]
        parts = integrity.request_parts(
            "oracle-ctx", row.parts, question, "gen", chat_template=True,
        )
        actual = prompt_tokenizer.count_prompt(parts["prompt"], chat_template=True)
        assert actual + 40 <= 2048
        inflated = {
            **declined[(event["item_id"], event["tier"], 1)],
            "tokens_in": 2049,
            "served_w": 2048,
        }
        index = events.index(event)
        events.insert(index + 1, inflated)
    events_path = run / "events.jsonl"
    save(events_path, b"".join(canon.json_bytes(event) + b"\n" for event in events))
    relist(run)
    return run, world, asset_dir, high_projection


def test_integrated_chat_declines_with_inflated_2049_lengths_are_rejected(arms, dev, tmp_path):
    run, world, tokenizer, _ = _integrated_chat_inflated_length(arms, dev, tmp_path)
    _, meta = scored(run, world.path, extra=("--tokenizer", str(tokenizer)))
    assert meta["question_match"] is False


def test_integrated_chat_declines_with_inflated_lengths_cannot_enter_ledger(arms, dev, tmp_path):
    run, world, tokenizer, _ = _integrated_chat_inflated_length(arms, dev, tmp_path)
    scored(run, world.path, extra=("--tokenizer", str(tokenizer)))
    ledger_path = tmp_path / "ledger.tsv"
    append(run, world.path, ledger_path, code=2, extra=("--tokenizer", str(tokenizer)))
    assert not ledger_path.exists()


def test_diagnostic_unavailable_cannot_coexist_with_an_answer_call(arms, dev, tmp_path):
    world, _, tokenizer = dev
    declined_harness, _ = _harness(dev, tmp_path / "declined", served_w=40)
    declined_run = declined_harness.play()
    answered_harness, _ = _harness(dev, tmp_path / "answered", served_w=2048)
    run = answered_harness.play()

    proof = next(
        event for event in doubles.lines(declined_run / "events.jsonl")
        if event["event"] == "unavailable"
    )
    item_id, tier = proof["item_id"], proof["tier"]
    assert any(
        line["item_or_piece_id"] == item_id and line["call_kind"] == "generate"
        for line in doubles.lines(run / "outputs/calls.jsonl")
    )
    events = doubles.lines(run / "events.jsonl")
    asked_index = next(
        index for index, event in enumerate(events)
        if event["event"] == "asked" and event["item_id"] == item_id and event["tier"] == tier
    )
    events.insert(asked_index + 1, {**proof, "served_w": 2048})
    save(run / "events.jsonl", b"".join(canon.json_bytes(event) + b"\n" for event in events))
    relist(run)

    _, meta = scored(run, world.path, extra=("--tokenizer", str(tokenizer)))
    assert meta["question_match"] is False
    assert meta["question_difference"] == {
        "kind": "unavailable", "item_id": item_id, "tier": tier,
    }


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

from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from fcl.bench.audit.report import FAIL, NOT_RUN, PASS, REPORT, not_run, zero
from fcl.bench.audit.shortcuts import SHORTCUTS
from fcl.bench.audit.worlds import audit_world
from fcl.bench.data import assemble, render, replay, writer
from fcl.bench.data.banks import bank
from fcl.bench.data.basis import ITEM_BASIS_FILE
from fcl.bench.data.cuts import Cut
from fcl.bench.data.hooks import PieceDraft
from fcl.bench.data.splits import load_split
from fcl.contracts import canon, files, vocab
from fcl.contracts.errors import BAD_REQUEST, ContractError, FormatError
from fcl.model.data_ext import cue_audit, cue_hard, report as data_report, worlds
from fcl.model.data_ext.extension import (
    BASE_FILES,
    CUE_FILES,
    NAME_SPANS,
    NEIGHBOURS,
    QUESTION_PAIRS,
    QUESTIONS,
    SCHEMA_VERSION,
    ExtensionManifest,
    build_question_registry,
    check_base_world,
    make_question_id,
    read_extension,
    write_extension,
)

SEED = 1000001
MARKER = "oracle/cue_hard.json"
PLACES = {"a": "Mera", "b": "Pold"}


def _statement(stmt, kind, context="a", **slots):
    return {"stmt": stmt, "kind": kind, "context": context, "day": 1,
            "slots": {"place": PLACES[context], **slots}}


def _inst(stmt, context="a", *, person="Tavin", thing="crulk", verb="kerm", outcome="froze"):
    return _statement(stmt, "INST", context, person=person, thing=thing,
                      role="keeper", verb=verb, outcome=outcome, restate=False)


def _revision(stmt, old, new):
    return _statement(stmt, "REV-CELL", role="keeper", verb="kerm", old_outcome=old, new_outcome=new)


def _obs(ordinal, *statements, boundary="none", variant=0, first=False):
    context = statements[0]["context"]
    rendered = render.render_piece(
        statements, family="F1", day=1, bank=bank("dev"), variants=(variant,) * len(statements),
    )
    draft = PieceDraft(SEED, "obs", ordinal, (context,), "F1", 1, statements, first, boundary == "return")
    piece = files.Piece("session", ordinal + 1, f"p-{ordinal}", rendered.text)
    return assemble.BuiltPiece(draft, rendered.text, rendered.variants, "obs", frozenset(), piece,
                              {"boundary": boundary})


def _plan(context, **table):
    latent = SimpleNamespace(family="F1", place=PLACES[context], latent=[
        {"role": "keeper", "verb": verb, "outcome": value} for verb, value in table.items()
    ])
    return SimpleNamespace(context=context, latent=latent)


def _hand_world(obs, *, plans=(), items=()):
    return SimpleNamespace(
        split="dev", seed=SEED, world_id="w-hand", trace={"plans": plans}, items=items,
        names={}, record={"statements": [stmt for piece in obs for stmt in piece.draft.statements]},
        pieces={"obs": obs}, cuts={"obs": {"in": Cut(len(obs), 0, 1)}},
    )


def _ranks(ordinals):
    return sorted(ordinals, key=lambda i: hashlib.sha256(f"cue-erase-1:{SEED}:{i}".encode()).digest())


def _ordinals(selection):
    return tuple(piece.ordinal for piece in selection.pieces)


@pytest.mark.parametrize(("case", "expected"), [
    ("known", (2,)), ("open-only", ()), ("competitor", ()), ("initial-twin", ()),
    ("conflict", ()), ("bind", ()),
])
def test_known_uses_prior_matching_cells_without_conflicts(case, expected):
    a = [_inst("initial-a", verb="other" if case == "open-only" else "kerm")]
    b = _inst("initial-b", "b", verb="other" if case in ("known", "initial-twin", "bind") else "kerm",
              outcome="froze" if case == "competitor" else "sank")
    plan_a = _plan("a", kerm="froze", other="froze")
    plan_b = _plan("b", kerm="froze" if case in ("competitor", "initial-twin") else "sank",
                   other="froze" if case == "initial-twin" else "sank")
    subject = [_inst("candidate")]
    if case == "conflict":
        a.append(_inst("another-cell", verb="other", outcome="sank"))
        subject.append(_statement("old", "ANTI", about="outcome", old_value="dimmed",
                                  role="keeper", verb="other", person=None))
    if case == "bind":
        subject.append(_statement("bind", "BIND", role="scribe", person="Tolen"))
    obs = [_obs(0, *a, boundary="open", first=True), _obs(1, b, boundary="switch", first=True),
           _obs(2, *subject, boundary="return")]
    world = _hand_world(obs, plans=(plan_a, plan_b))
    got = cue_hard.select_cue_hard(world, share=1)
    assert _ordinals(got) == expected, "only the unique known matching table is eligible"
    if case == "bind":
        assert got.known["return"] == 1
        assert got.eligible["return"] == 0


def test_first_piece_does_not_enter_population():
    # Give the first piece a quota boundary to exercise the first-piece guard directly.
    world = _hand_world([_obs(0, _inst("first"), first=True)], plans=(_plan("a", kerm="froze"),))
    assert cue_hard.select_cue_hard(world, share=1).population == {"none": 0, "return": 0}


def test_erasure_leaves_only_rule_cells_and_anonymous_neutral():
    inst = _inst("instance")
    neutral = _statement("aside", "NEUTRAL", person="Tavin")
    nameless = _statement("aside-without-person", "NEUTRAL", person=None)
    rev = _revision("fix", "froze", "sank")
    anti = _statement("old", "ANTI", about="outcome", old_value="froze",
                      role="keeper", verb="kerm", person=None)
    weak = list(cue_hard._weak_statements([_obs(3, inst, neutral, rev, anti), _obs(4, nameless)], {3, 4}))
    assert weak == [_statement("instance", "CELL", role="keeper", verb="kerm", outcome="froze"),
                    _statement("aside", "NEUTRAL", person=None), rev, anti, nameless]
    templates = bank("dev")
    options = set()
    for variant in range(6):
        piece = _obs(3, inst, neutral, rev, anti, variant=variant)
        text = cue_hard._erased_text(piece, templates)
        assert text.startswith("[Day 1] ")
        assert "Someone" in text
        assert all(name not in text for name in ("Mera", "Tavin", "crulk"))
        for stmt, source_variant in zip(piece.draft.statements[2:], piece.variants[2:], strict=True):
            assert render.render_statement(stmt, templates, source_variant, family="F1").text in text
        options.add(text.partition(" Someone")[0])
    assert len(options) == 6
    assert cue_hard._erased_text(_obs(4, nameless), templates) == (
        "[Day 1] " + render.render_statement(nameless, templates, 0, family="F1").text
    )


@pytest.mark.parametrize("comparison", ["gold", "nearest"])
@pytest.mark.parametrize("copies", [1, 2], ids=["single", "combined"])
def test_replay_skips_harmful_candidate_and_fills_quota(copies, comparison):
    ranked = _ranks(range(1, 11))
    supporting = set(ranked[:copies])
    obs = [_obs(0, _inst("first"), boundary="open", first=True)]
    for i in range(1, 11):
        slots = {"person": "Tolen", "thing": "plirm"} if i in supporting else {}
        obs.append(_obs(i, _inst(f"obs-{i}", **slots)))
    if comparison == "gold":
        query = {"subtype": "r-inst", "value_domain": "outcome", "slots":
                 {"place": "Mera", "person": "Tolen", "thing": "plirm", "verb": "kerm"}}
        gold, nearest = "froze", None
    else:
        query = {"subtype": "u2", "value_domain": "role", "slots": {"place": "Pold", "person": "Tolen"}}
        gold, nearest = vocab.HOLD_ANSWER, files.Nearest("context", "Mera", "keeper")
    cell = files.cell_key("obs", "in")
    item = SimpleNamespace(
        basis=SimpleNamespace(query=query), record=SimpleNamespace(
            item_id="item", valid_cells=(cell,), answerable=comparison == "gold",
            gold_by_cell={cell: gold}, nearest=nearest,
        ),
    )
    world = _hand_world(obs, plans=(_plan("a", kerm="froze"),), items=(item,))
    got = cue_hard.select_cue_hard(world)
    assert got.population["none"] == 10 and got.targets["none"] == 2
    expected = [ordinal for ordinal in ranked if ordinal != ranked[copies - 1]][:2]
    assert _ordinals(got) == tuple(sorted(expected)), "cumulative weakening must reject the harmful candidate"
    assert got.replay_rejections == 1


def test_sha_order_does_not_prefer_lexical_router_misses():
    # The last-ranked candidate adds a verb known to the competing context only.
    ranked = _ranks(range(2, 12))
    missed = ranked[-1]
    obs = [
        _obs(0, _inst("b1", "b", outcome="sank"), _inst("b2", "b", verb="trelm"), boundary="open", first=True),
        _obs(1, _inst("a1"), boundary="switch", first=True),
    ]
    for ordinal in range(2, 12):
        stmts = [_inst(f"regular-{ordinal}")]
        if ordinal == missed:
            stmts.append(_inst("new-cell", verb="trelm"))
        obs.append(_obs(ordinal, *stmts))
    world = _hand_world(obs, plans=(_plan("a", kerm="froze", trelm="froze"),
                                    _plan("b", kerm="sank", trelm="froze")))
    all_candidates = cue_hard.select_cue_hard(world, share=1)
    variant = [replace(p, text=cue_hard._erased_text(p, bank("dev"))) if p.draft.ordinal >= 2 else p
               for p in obs]
    routes = {row["piece_id"]: row for row in cue_audit.cue_routes(
        SimpleNamespace(**{**vars(world), "pieces": {"obs": variant}}), all_candidates,
    )}
    assert routes[f"p-{missed}"]["route_hit"] is False
    assert all(routes[f"p-{i}"]["route_hit"] for i in ranked[:2])
    assert _ordinals(cue_hard.select_cue_hard(world)) == tuple(sorted(ranked[:2])), "selection uses only the SHA order"


@pytest.mark.parametrize("values", [
    ("froze", "sank", "dimmed"),
    ("froze", "sank", "dimmed", "sank"),
    ("froze", "sank", "dimmed", "froze"),
], ids=["double", "triple-first-answer-returns", "triple-original-returns"])
def test_revision_rows_keep_each_anchor_and_a_separate_base_denominator(values):
    obs = [_obs(0, _inst("start", outcome=values[0]), boundary="open", first=True)]
    for ordinal, (old, new) in enumerate(zip(values, values[1:]), 1):
        obs.append(_obs(ordinal, _revision(f"rev-{ordinal}", old, new)))
    basis_item = SimpleNamespace(
        record=SimpleNamespace(answerable=True, item_id="base-item"),
        checked=SimpleNamespace(evidence={"obs": (f"rev-{len(values) - 1}",)}),
    )
    world = _hand_world(obs, plans=(_plan("a", kerm=values[0]),), items=(basis_item,))
    world.cuts = {"obs": {}}
    rows, texts = cue_audit.cue_items(world, cue_hard.select_cue_hard(world, share=1), thing="trusk")
    base = [row for row in rows if row["kind"] == "base"]
    questions = [row for row in rows if row["kind"] == "v-rule"]
    assert base == [{"kind": "base", "item_id": "base-item"}], "base and additional populations have separate rows"
    assert len({row["question_id"] for row in questions}) == 1
    assert [row["gold"] for row in questions] == list(values[1:]), "anchor gold comes from the revision prefix"
    assert [row["final_valid"] for row in questions] == [False] * (len(values) - 2) + [True]
    for ordinal, (row, text) in enumerate(zip(questions, texts, strict=True), 1):
        assert row == {"kind": "v-rule", "question_id": make_question_id(world.world_id, text),
                       "subtype": "v-rule", "gold": values[ordinal], "revision_stmt": f"rev-{ordinal}",
                       "piece_id": f"p-{ordinal}", "eval_after_piece_id": f"p-{ordinal}",
                       "final_valid": ordinal == len(values) - 1}
        assert row["gold"] not in text


@pytest.fixture(scope="module")
def generated(counter, tmp_path_factory):
    root = tmp_path_factory.mktemp("cue-worlds")
    world = assemble.build_world(load_split("dev"), SEED, counter)
    base_dir = root / "input" / "base" / world.world_id
    base_sha = writer.write_world(world, counter, base_dir)
    base = check_base_world(base_dir, "dev-A", SEED, counter, expected_sha256=base_sha)
    selection = cue_hard.select_cue_hard(world)
    assert selection.pieces
    variant = cue_hard.rebuild_cue_world(world, selection, counter, base_sha256=base_sha)
    cue_dir = root / "variant"
    digest = writer.write_world(variant, counter, cue_dir)
    manifest = ExtensionManifest(SCHEMA_VERSION, "dev-repeat", "dev", "dev-A", base,
                                 replace(base, world_sha256=digest), {}, {})
    ext_dir = root / "input" / "ext" / world.world_id
    original = write_extension(
        ext_dir, part="dev-repeat", column="dev-A", base=base, cue_world=None, rules={},
        files_map=dict.fromkeys(BASE_FILES, ()), allowed_files=BASE_FILES,
    )
    return SimpleNamespace(world=world, base=base_dir, cue=cue_dir, variant=variant, selection=selection,
                           manifest=manifest, original=original, input=root / "input", ext=ext_dir)


def _json(path, record):
    path.write_bytes(canon.json_bytes(record) + b"\n")


def _cue_extension(folder, base, cue_world):
    text = "Which clue was recorded first?"
    question_id = make_question_id(base.world_id, text)
    base_row = {"kind": "base", "item_id": "base-item"}
    rule_row = {
        "kind": "v-rule", "question_id": question_id, "gold": "froze", "subtype": "v-rule",
        "revision_stmt": "rev-1", "piece_id": "p-1", "eval_after_piece_id": "p-1", "final_valid": True,
    }
    route_row = {
        "piece_id": "p-1", "boundary": "open", "route_hit": False,
        "route_roles_out_hit": False, "recent_hit": False, "extracted_count": 0,
    }
    write_extension(
        folder, part="dev-repeat", column=base.seed_range, base=base, cue_world=cue_world, rules={},
        files_map={
            QUESTIONS: build_question_registry(base.world_id, [text]), QUESTION_PAIRS: (),
            NEIGHBOURS: (), NAME_SPANS: (), cue_audit.ITEMS: (base_row, rule_row),
            cue_audit.ROUTES: (route_row,),
        },
        allowed_files=BASE_FILES | CUE_FILES,
    )
    return question_id, text


def _rehash_extension(folder, updates):
    record = canon.parse_json((folder / "manifest.json").read_bytes())
    for name, rows in updates.items():
        data = b"".join(canon.json_bytes(row) + b"\n" for row in rows)
        (folder / name).write_bytes(data)
        record["files"][name] = hashlib.sha256(data).hexdigest()
    (folder / "manifest.json").write_bytes(canon.json_bytes(record) + b"\n")


@pytest.mark.parametrize("damage", ["base-unknown", "base-question-id", "rule-unknown", "route-question-id"])
def test_rehashed_cue_oracle_rows_are_closed(generated, tmp_path, damage):
    folder = tmp_path / "extension"
    _, question_text = _cue_extension(folder, generated.original.base, generated.manifest.cue_world)
    items = [canon.parse_json(line) for line in (folder / cue_audit.ITEMS).read_bytes().splitlines()]
    routes = [canon.parse_json(line) for line in (folder / cue_audit.ROUTES).read_bytes().splitlines()]
    if damage == "base-unknown":
        items[0]["extra"] = True
    elif damage == "rule-unknown":
        items[1]["extra"] = True
    if damage in ("base-question-id", "route-question-id"):
        attack_text = "Which separate clue was recorded later?"
        attack_id = make_question_id(generated.original.base.world_id, attack_text)
        target = items[0] if damage == "base-question-id" else routes[0]
        target["question_id"] = attack_id
        questions = build_question_registry(generated.original.base.world_id, [question_text, attack_text])
        _rehash_extension(folder, {cue_audit.ITEMS: items, cue_audit.ROUTES: routes, QUESTIONS: questions})
    else:
        _rehash_extension(folder, {cue_audit.ITEMS: items, cue_audit.ROUTES: routes})
    with pytest.raises(FormatError, match="Additional properties"):
        read_extension(folder, base=generated.original.base, allowed_files=BASE_FILES | CUE_FILES)


@pytest.mark.parametrize("form", ["froze", "freeze"])
def test_rehashed_cue_question_rejects_gold_and_outcome_form_leak(generated, tmp_path, form):
    folder = tmp_path / "extension"
    old_question_id, old_text = _cue_extension(folder, generated.original.base, generated.manifest.cue_world)
    items = [canon.parse_json(line) for line in (folder / cue_audit.ITEMS).read_bytes().splitlines()]
    leaked_text = f"{old_text} {form.upper()}."
    new_question_id = make_question_id(generated.original.base.world_id, leaked_text)
    items[1]["question_id"] = new_question_id
    questions = build_question_registry(generated.original.base.world_id, [leaked_text])
    assert old_question_id != new_question_id
    _rehash_extension(folder, {cue_audit.ITEMS: items, QUESTIONS: questions})
    with pytest.raises(FormatError, match="contains its answer"):
        read_extension(folder, base=generated.original.base, allowed_files=BASE_FILES | CUE_FILES)


def test_rehashed_cue_question_answer_substrings_are_not_word_matches(generated, tmp_path):
    folder = tmp_path / "extension"
    old_question_id, old_text = _cue_extension(folder, generated.original.base, generated.manifest.cue_world)
    items = [canon.parse_json(line) for line in (folder / cue_audit.ITEMS).read_bytes().splitlines()]
    safe_text = f"{old_text} The note used the word defroze."
    new_question_id = make_question_id(generated.original.base.world_id, safe_text)
    items[1]["question_id"] = new_question_id
    _rehash_extension(folder, {
        cue_audit.ITEMS: items,
        QUESTIONS: build_question_registry(generated.original.base.world_id, [safe_text]),
    })
    assert old_question_id != new_question_id
    read_extension(folder, base=generated.original.base, allowed_files=BASE_FILES | CUE_FILES)


def _rehash(folder):
    manifest = files.read_world_manifest(folder)
    keys = ("world_id", "generator_version", "seed", "split", "parameters", "tokenizer")
    return files.write_world_manifest(folder, **{key: manifest[key] for key in keys})


def test_zero_erasure_leaves_every_world_file_identical(generated, counter, tmp_path):
    selection = cue_hard.select_cue_hard(generated.world, share=0)
    variant = cue_hard.rebuild_cue_world(generated.world, selection, counter,
                                        base_sha256=generated.manifest.base.world_sha256)
    out = tmp_path / "empty"
    writer.write_world(variant, counter, out)
    worlds.check_same(generated.base, out)
    assert not (out / MARKER).exists()


def test_zero_erasure_publishes_only_the_extension(generated, counter, tmp_path, monkeypatch):
    monkeypatch.setattr(cue_hard, "load_verified_base", lambda *args: generated.world)

    def unexpected(*args, **kwargs):
        pytest.fail("zero selection tried to open a variant")

    monkeypatch.setattr(cue_hard, "open_cue_world", unexpected)
    out = tmp_path / "result"
    (manifest,) = cue_hard.build_cue_hard(generated.input, counter, out, share=0)
    ext = out / "ext" / generated.world.world_id
    assert read_extension(ext, base=generated.original.base, allowed_files=BASE_FILES | CUE_FILES) == manifest
    assert manifest.cue_world is None
    assert not (out / "cue-worlds").exists()
    assert (ext / cue_audit.ITEMS).read_bytes() == (ext / cue_audit.ROUTES).read_bytes() == b""


def test_cue_reader_and_base_reader_keep_the_two_hashes_distinct(generated, counter):
    manifest = generated.manifest
    # The generic world checker verifies either file ledger under the same seed.
    ordinary = worlds.check_world(generated.base, "dev-A", SEED, counter)
    derived = worlds.check_world(generated.cue, "dev-A", SEED, counter)
    assert ordinary["world_id"] == derived["world_id"]
    assert ordinary["world_sha256"] != derived["world_sha256"]
    assert cue_hard.open_cue_world(generated.cue, manifest=manifest, counter=counter) == manifest.cue_world
    with pytest.raises(ContractError, match="cue-hard world"):
        check_base_world(generated.cue, "dev-A", SEED, counter)
    with pytest.raises(ContractError, match="cue world files"):
        cue_hard.open_cue_world(generated.base, manifest=manifest, counter=counter)


@pytest.mark.parametrize(("damage", "message"), [
    ("swap", "base SHA-256"), ("wrong-cue-sha", "reference or SHA-256"),
    ("missing-marker", "cue world files"), ("stale-marker", "base SHA-256"),
    ("marker-pieces", "labels differ"), ("token-counts", "token counts differ"),
    ("cut-counts", "cut tokens differ"), ("oracle-min", "oracle context differs"),
    ("oracle-conflict", "oracle context differs"),
])
def test_cue_reader_rejects_inconsistent_world_even_with_a_valid_file_ledger(generated, counter, tmp_path, damage, message):
    cue = tmp_path / "cue"
    shutil.copytree(generated.cue, cue)
    manifest = generated.manifest
    marker_path = cue / MARKER
    marker = canon.parse_json(marker_path.read_bytes())
    if damage == "swap":
        manifest = replace(manifest, base=manifest.cue_world, cue_world=manifest.base)
    elif damage == "wrong-cue-sha":
        manifest = replace(manifest, cue_world=replace(manifest.cue_world, world_sha256="a" * 64))
    else:
        if damage == "missing-marker":
            marker_path.unlink()
        elif damage == "stale-marker":
            _json(marker_path, {**marker, "base_world_sha256": "a" * 64})
        elif damage == "marker-pieces":
            _json(marker_path, {**marker, "pieces": marker["pieces"][:-1]})
        elif damage == "token-counts":
            path = cue / files.token_counts_file(counter.id)
            counts = files.read_token_counts(path)
            counts["pieces"][marker["pieces"][0]] += 1
            _json(path, counts)
        elif damage == "cut-counts":
            path = cue / files.AUDIT_FILE
            audit = files.read_audit(path)
            audit["cuts"]["obs"]["in"]["tokens"] += 1
            _json(path, audit)
        else:
            item = next(item for item in generated.world.items if item.checked.superseded["obs"])
            path = cue / files.oracle_ctx_file(item.record.item_id)
            context = files.read_oracle_ctx(path)
            context["obs"][damage.removeprefix("oracle-")] += " Drift."
            _json(path, context)
        manifest = replace(manifest, cue_world=replace(manifest.cue_world, world_sha256=_rehash(cue)))
    assert worlds.check_world(cue, "dev-A", SEED, counter)["world_id"] == manifest.base.world_id
    with pytest.raises(ContractError, match=message):
        cue_hard.open_cue_world(cue, manifest=manifest, counter=counter)


def test_rebuild_keeps_fixed_cut_payloads_and_updates_text_dependents(generated, counter):
    base, cue = generated.base, generated.cue
    fixed = (files.CUTS_FILE, *files.QUESTION_FILES.values(), files.STREAM_FILES["doc"],
             files.WORLD_FILE, files.ITEMS_FILE, ITEM_BASIS_FILE)
    for name in fixed:
        assert (base / name).read_bytes() == (cue / name).read_bytes(), name
    assert files.validate_world_dir(cue) == []
    assert generated.variant.record == generated.world.record
    stream = files.read_stream(cue / files.STREAM_FILES["obs"])
    old_stream = files.read_stream(base / files.STREAM_FILES["obs"])
    assert [piece.piece_id for piece, old in zip(stream, old_stream, strict=True) if piece.text != old.text] == list(
        generated.selection.piece_ids,
    )
    cut_records = files.read_audit(cue / files.AUDIT_FILE)["cuts"]["obs"]
    for tier, cut in generated.world.cuts["obs"].items():
        current = cut_records[tier]
        tokens = counter.count("\n".join(piece.text for piece in stream[:cut.pieces]))
        if cut.pieces < len(stream):
            more = counter.count("\n".join(piece.text for piece in stream[:cut.pieces + 1]))
        else:
            more = tokens + cut.next_tokens - cut.tokens
        assert (current["pieces"], current["tokens"], current["tokens_with_next_piece"]) == (cut.pieces, tokens, more)
    obs = {piece.piece_id: piece.text for piece in stream}
    label_rows = [row for row in files.read_piece_labels(cue / files.PIECES_FILE) if row["rendering"] == "obs"]
    assert [row["piece_id"] for row in label_rows if row["cue_hard"]] == list(generated.selection.piece_ids)
    assert all(not row["proper_nouns"] for row in label_rows if row["cue_hard"])
    changed = 0
    for item in generated.world.items:
        path = files.oracle_ctx_file(item.record.item_id)
        expected = {}
        for field in ("min", "conflict"):
            use = set(item.checked.evidence["obs"])
            former = item.checked.superseded["obs"]
            if field == "conflict":
                use.update(former)
            expected[field] = None if field == "conflict" and not former else "\n".join(
                obs[row["piece_id"]] for row in label_rows if use.intersection(row["stmts"])
            )
        stored = files.read_oracle_ctx(cue / path)
        old = files.read_oracle_ctx(base / path)
        assert stored["doc"] == old["doc"]
        assert stored["obs"] == expected, "observation oracle min and conflict use the rebuilt text"
        changed += stored["obs"] != old["obs"]
    assert changed > 0


def test_stage_writes_recounted_tokens_and_cumulative_question_rows(generated, counter, tmp_path, monkeypatch):
    monkeypatch.setattr(cue_hard, "load_verified_base", lambda *args: generated.world)
    out = tmp_path / "out"
    (manifest,) = cue_hard.build_cue_hard(generated.input, counter, out)
    cue = out / "cue-worlds" / generated.world.world_id
    ext = out / "ext" / generated.world.world_id
    stored = files.read_token_counts(cue / files.token_counts_file(counter.id))
    assert stored["pieces"] == {piece.piece_id: counter.count(piece.text)
                                for path in files.STREAM_FILES.values() for piece in files.read_stream(cue / path)}
    assert read_extension(ext, base=generated.manifest.base, allowed_files=BASE_FILES | CUE_FILES) == manifest
    questions = [canon.parse_json(line) for line in (ext / QUESTIONS).read_bytes().splitlines()]
    assert [row["question_id"] for row in questions] == sorted(row["question_id"] for row in questions)
    assert all(set(row) == {"question_id", "text"} for row in questions)
    assert all(row["question_id"] == make_question_id(manifest.base.world_id, row["text"]) for row in questions)
    items = [canon.parse_json(line) for line in (ext / cue_audit.ITEMS).read_bytes().splitlines()]
    assert {row["question_id"] for row in questions} == {row["question_id"] for row in items if row["kind"] == "v-rule"}
    routes = [canon.parse_json(line) for line in (ext / cue_audit.ROUTES).read_bytes().splitlines()]
    assert [row["piece_id"] for row in routes] == list(generated.selection.piece_ids)
    assert all(set(row) == {"piece_id", "boundary", "route_hit", "route_roles_out_hit", "recent_hit", "extracted_count"}
               for row in routes)


@pytest.fixture(scope="module")
def clean_audit(generated, counter):
    result = audit_world(generated.cue, counter)
    assert [check.name for check in result.checks if check.status == FAIL] == ["cuts"]
    return result


def _run_cue_audit_entrypoint(entrypoint, generated, counter, out, monkeypatch):
    if entrypoint == "direct":
        return cue_audit.audit_cue_world(
            generated.manifest.base, generated.cue, generated.selection, counter,
        )
    monkeypatch.setattr(cue_hard, "load_verified_base", lambda *args: generated.world)
    return cue_hard.build_cue_hard(generated.input, counter, out)


@pytest.mark.parametrize("entrypoint", ["direct", "build"])
def test_clean_cue_audit_has_a_complete_unique_cut_exception(
    generated, clean_audit, counter, tmp_path, monkeypatch, entrypoint,
):
    names = [check.name for check in clean_audit.checks]
    required = set(data_report._world_audit_requirements(clean_audit.checks))
    by_name = {check.name: check for check in clean_audit.checks}
    cuts = [check for check in clean_audit.checks if check.name == "cuts"]
    reported = {
        "L3", "L3-whole-domain", "settled-before-first-valid-cell",
        *data_report._REPORTED_CHECKS, *SHORTCUTS[1:],
    }
    assert set(data_report._WORLD_BASE_CHECKS) <= set(names)
    assert required | set(SHORTCUTS) <= set(names)
    assert len(names) == len(set(names))
    assert len(cuts) == 1 and cuts[0].status == FAIL
    assert cuts[0].value == len(cuts[0].findings) > 0
    assert all(finding in cue_audit._CUT_FINDINGS for finding in cuts[0].findings)
    assert all(check.status != FAIL for check in clean_audit.checks if check.name != "cuts")
    assert all(by_name[name].status == REPORT for name in reported)
    assert all(by_name[name].status == PASS for name in required - reported - {"cuts"})
    assert by_name["question-color"].status == PASS
    assert not any(check.status == NOT_RUN and check.required for check in clean_audit.checks)
    out = tmp_path / "out"
    result = _run_cue_audit_entrypoint(entrypoint, generated, counter, out, monkeypatch)
    if entrypoint == "direct":
        assert result.checks == clean_audit.checks
    else:
        assert len(result) == 1
        assert out.is_dir()


@pytest.mark.parametrize("entrypoint", ["direct", "build"])
@pytest.mark.parametrize("missing", [
    "contract", "V0-36", "L4", "cuts", "evidence-density", "cuts-only",
], ids=["contract", "exposure", "L4", "cuts-omitted", "report-check", "cuts-only"])
def test_cue_audit_rejects_missing_expected_check(
    generated, clean_audit, counter, tmp_path, monkeypatch, entrypoint, missing,
):
    required = set(data_report._world_audit_requirements(clean_audit.checks))
    if missing == "cuts-only":
        checks = (next(check for check in clean_audit.checks if check.name == "cuts"),)
    else:
        assert missing in required
        checks = tuple(check for check in clean_audit.checks if check.name != missing)
    monkeypatch.setattr(cue_audit, "audit_world", lambda *args: replace(clean_audit, checks=checks))
    out = tmp_path / "out" if entrypoint == "build" else None
    with pytest.raises(FormatError) as raised:
        _run_cue_audit_entrypoint(entrypoint, generated, counter, out, monkeypatch)
    if out is not None:
        assert not out.exists()
    assert raised.value.code == BAD_REQUEST


@pytest.mark.parametrize("entrypoint", ["direct", "build"])
def test_cue_audit_rejects_duplicate_check_name(
    generated, clean_audit, counter, tmp_path, monkeypatch, entrypoint,
):
    duplicate = next(check for check in clean_audit.checks if check.name == "L4")
    checks = (*clean_audit.checks, duplicate)
    monkeypatch.setattr(cue_audit, "audit_world", lambda *args: replace(clean_audit, checks=checks))
    out = tmp_path / "out" if entrypoint == "build" else None
    with pytest.raises(FormatError) as raised:
        _run_cue_audit_entrypoint(entrypoint, generated, counter, out, monkeypatch)
    if out is not None:
        assert not out.exists()
    assert raised.value.code == BAD_REQUEST


@pytest.mark.parametrize("entrypoint", ["direct", "build"])
def test_cue_audit_rejects_not_run_expected_check_without_required_flag(
    generated, clean_audit, counter, tmp_path, monkeypatch, entrypoint,
):
    checks = tuple(
        not_run(check.name, "unexpectedly not run") if check.name == "L4" else check
        for check in clean_audit.checks
    )
    monkeypatch.setattr(cue_audit, "audit_world", lambda *args: replace(clean_audit, checks=checks))
    out = tmp_path / "out" if entrypoint == "build" else None
    with pytest.raises(FormatError) as raised:
        _run_cue_audit_entrypoint(entrypoint, generated, counter, out, monkeypatch)
    if out is not None:
        assert not out.exists()
    assert raised.value.code == BAD_REQUEST


@pytest.mark.parametrize("damage", ["over-limit", "L4", "required-not-run"])
def test_mixed_cue_audit_findings_prevent_publication(generated, clean_audit, counter, tmp_path, monkeypatch, damage):
    checks = list(clean_audit.checks)
    if damage == "over-limit":
        index = next(i for i, check in enumerate(checks) if check.name == "cuts")
        old = checks[index]
        checks[index] = replace(old, value=old.value + 1, findings=(*old.findings, "obs/in: 2050 tokens, over 2048"))
    elif damage == "L4":
        checks.append(zero("L4", "no overlap", ("forbidden overlap",)))
    else:
        checks.append(not_run("mandatory", "missing", required=True))
    monkeypatch.setattr(cue_audit, "audit_world", lambda *args: replace(clean_audit, checks=tuple(checks)))
    monkeypatch.setattr(cue_hard, "load_verified_base", lambda *args: generated.world)
    out = tmp_path / "out"
    with pytest.raises(ContractError, match="cue world audit rejected"):
        cue_hard.build_cue_hard(generated.input, counter, out)
    assert not out.exists()


@pytest.mark.parametrize("alias", [
    "parent-traversal", "input-symlink", "output-symlink", "tokenizer-symlink",
    "existing-output", "input-under-output", "output-under-input", "output-under-tokenizer",
])
def test_cli_rejects_unsafe_paths_before_writing(tmp_path, capsys, alias):
    source, tokenizer, out = (tmp_path / name for name in ("source", "tokenizer", "result"))
    source.mkdir()
    tokenizer.mkdir()
    if alias == "parent-traversal":
        out = source / ".." / "result"
    elif alias == "input-symlink":
        link = tmp_path / "source-link"
        link.symlink_to(source, target_is_directory=True)
        source = link
    elif alias == "output-symlink":
        out.symlink_to(tmp_path / "absent")
    elif alias == "tokenizer-symlink":
        (tokenizer / "tokenizer.json").symlink_to(tmp_path / "absent")
    elif alias == "existing-output":
        out.mkdir()
    elif alias == "input-under-output":
        out = tmp_path
    elif alias == "output-under-input":
        out = source / "result"
    else:
        out = tokenizer / "result"
    before = sorted(path.relative_to(tmp_path) for path in tmp_path.rglob("*"))
    assert cue_hard.main(["--tokenizer", str(tokenizer), "--input", str(source), "--out", str(out)]) == 2
    assert "BAD_REQUEST" in capsys.readouterr().err
    assert sorted(path.relative_to(tmp_path) for path in tmp_path.rglob("*")) == before


@pytest.mark.parametrize("module", ["cue_hard", "cue_audit"])
def test_cue_modules_import_without_weight_libraries(module):
    code = (f"import sys, fcl.model.data_ext.{module}; "
            "assert not {'torch', 'transformers'} & sys.modules.keys()")
    subprocess.run([sys.executable, "-B", "-c", code], cwd=Path(__file__).resolve().parents[3], check=True)

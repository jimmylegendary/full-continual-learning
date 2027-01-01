"""File contracts, three question layers, initial neighbours and name mentions."""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from fcl.bench.data import render, replay
from fcl.bench.data.assemble import BuiltPiece, World
from fcl.bench.data.banks import bank
from fcl.bench.data.hooks import PieceDraft, WorldHook
from fcl.bench.data.latent import LatentContext, make_statement
from fcl.bench.data.planner import WorldParams
from fcl.contracts import canon, files
from fcl.contracts.errors import BAD_REQUEST, LEDGER_MISMATCH, SEAL_INVALID, ContractError, FormatError
from fcl.model.data_ext import cue_hard, ext_base, extension, formation_scripts, ol1_episodes
from fcl.model.data_ext.name_spans import name_spans
from fcl.model.data_ext.neighbours import neighbours
from fcl.model.data_ext.question_pairs import QuestionPair, question_leaks, question_pairs

SEED = 1_000_001
ROOT = Path(__file__).resolve().parents[3]


def _json(path, record):
    path.write_bytes(canon.json_bytes(record) + b"\n")


def _rows(path):
    return [canon.parse_json(line) for line in path.read_bytes().splitlines()]


def _manifest(folder):
    return canon.parse_json((folder / "manifest.json").read_bytes())


def _rewrite(folder, changes):
    manifest = _manifest(folder)
    for name, rows in changes.items():
        data = extension.jsonl_bytes(rows)
        (folder / name).write_bytes(data)
        manifest["files"][name] = hashlib.sha256(data).hexdigest()
    _json(folder / "manifest.json", manifest)


def _ref(**changes):
    return replace(extension.BaseRef(
        "w-fixture", SEED, "dev-A", "a" * 64, "fixture-generator",
        {"id": "fixture-tokenizer", "sha256": "b" * 64},
    ), **changes)


def _pair():
    return QuestionPair(
        "piece", "context-e0", "context", "froze", "world",
        "Complete the sentence: The crulk", "What did the crulk do?", "What would a trel do?",
        "Ysrel", "trel",
    )


def _contents(ref):
    pair = _pair()
    return {
        extension.QUESTIONS: extension.build_question_registry(ref.world_id, pair.texts),
        extension.QUESTION_PAIRS: [pair.record(ref.world_id)],
        extension.NEIGHBOURS: [],
        extension.NAME_SPANS: [{"piece_id": "piece", "spans": []}],
    }


@pytest.fixture
def written(tmp_path):
    folder = tmp_path / "extension"
    ref = _ref()
    manifest = extension.write_extension(
        folder, part="dev-repeat", column="dev-A", base=ref, cue_world=None,
        rules={"question_pairs": "qpair-1", "neighbours": "neighbour-1", "name_spans": "name-span-1"},
        files_map=_contents(ref), allowed_files=extension.BASE_FILES,
    )
    return folder, manifest


def _read(written):
    folder, manifest = written
    return extension.read_extension(folder, base=manifest.base, allowed_files=extension.BASE_FILES)


def test_extension_round_trip_and_question_ids(written):
    folder, manifest = written
    assert _read(written) == manifest
    assert (folder / "manifest.json").read_bytes() == canon.json_bytes(_manifest(folder)) + b"\n"
    learner = _rows(folder / extension.QUESTIONS)
    assert [row["question_id"] for row in learner] == sorted({
        layer["question_id"] for layer in _rows(folder / extension.QUESTION_PAIRS)[0]["layers"].values()
    })
    for row in learner:
        assert set(row) == {"question_id", "text"}
        digest = hashlib.sha256(f"{manifest.base.world_id}:{row['text']}".encode()).hexdigest()
        assert row["question_id"] == "q-" + digest[:16]
    pair = _pair()
    modified = replace(pair, gold="sank", valid_when="piece-alone")
    assert modified.record(manifest.base.world_id)["layers"] == pair.record(manifest.base.world_id)["layers"]
    assert extension.build_question_registry(manifest.base.world_id, pair.texts * 2) == learner


def test_read_extension_rejects_rehashed_unreferenced_question(written):
    folder, manifest = written
    rows = extension.build_question_registry(manifest.base.world_id, (*_pair().texts, "A spare question?"))
    _rewrite(folder, {extension.QUESTIONS: rows})
    with pytest.raises(ContractError, match="learner question IDs and oracle references differ") as error:
        _read(written)
    assert error.value.code == LEDGER_MISMATCH


def test_read_extension_rejects_wrong_base(written):
    folder, _ = written
    record = _manifest(folder)
    record["base"]["world_sha256"] = "e" * 64
    _json(folder / "manifest.json", record)
    with pytest.raises(ContractError, match="extension base reference differs") as error:
        _read(written)
    assert error.value.code == LEDGER_MISMATCH


def test_read_extension_rejects_changed_oracle(written):
    folder, _ = written
    path = folder / extension.NAME_SPANS
    path.write_bytes(extension.jsonl_bytes([{"piece_id": "another-piece", "spans": []}]))
    with pytest.raises(ContractError, match="SHA-256 differs for oracle/name_spans.jsonl") as error:
        _read(written)
    assert error.value.code == LEDGER_MISMATCH


def test_read_extension_rejects_rehashed_oracle_with_wrong_schema(written):
    folder, _ = written
    row = {"piece_id": "piece", "spans": [], "answer": "froze"}
    _rewrite(folder, {extension.NAME_SPANS: [row]})
    with pytest.raises(ContractError, match="oracle/name_spans.jsonl.*Additional properties") as error:
        _read(written)
    assert error.value.code == BAD_REQUEST


@pytest.mark.parametrize("rehash_id", [False, True], ids=["stale-id", "new-id"])
def test_read_extension_rejects_an_answer_appended_to_question_text(written, rehash_id):
    folder, manifest = written
    learner = _rows(folder / extension.QUESTIONS)
    pairs = _rows(folder / extension.QUESTION_PAIRS)
    layer = pairs[0]["layers"]["other"]
    row = next(row for row in learner if row["question_id"] == layer["question_id"])
    row["text"] += " " + pairs[0]["gold"]
    if rehash_id:
        layer["question_id"] = row["question_id"] = extension.make_question_id(manifest.base.world_id, row["text"])
    learner.sort(key=lambda row: row["question_id"])
    _rewrite(folder, {extension.QUESTIONS: learner, extension.QUESTION_PAIRS: pairs})
    message = "contains its answer" if rehash_id else "question ID does not match its text"
    with pytest.raises(ContractError, match=message):
        _read(written)


def test_read_extension_rejects_a_missing_question(written):
    folder, _ = written
    _rewrite(folder, {extension.QUESTIONS: _rows(folder / extension.QUESTIONS)[1:]})
    with pytest.raises(ContractError, match="learner question IDs and oracle references differ"):
        _read(written)


def test_read_extension_rejects_a_learner_oracle_field(written):
    folder, _ = written
    questions = _rows(folder / extension.QUESTIONS)
    questions[0]["gold"] = "froze"
    _rewrite(folder, {extension.QUESTIONS: questions})
    with pytest.raises(ContractError, match="learner/questions.jsonl.*Additional properties"):
        _read(written)


@pytest.mark.parametrize("name", ["/oracle/extra.jsonl", "../extra.jsonl", "oracle//extra.jsonl", "oracle/extra.jsonl"])
def test_writer_refuses_unapproved_paths_before_writing(tmp_path, name):
    ref = _ref()
    contents = _contents(ref) | {name: []}
    with pytest.raises(ContractError) as error:
        extension.write_extension(
            tmp_path / "output", part="dev-repeat", column="dev-A", base=ref, cue_world=None,
            rules={}, files_map=contents, allowed_files=contents,
        )
    assert error.value.code == BAD_REQUEST
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("mode", ["extra-file", "symlink", "manifest-path"])
def test_reader_refuses_unapproved_paths(written, mode):
    folder, _ = written
    if mode == "extra-file":
        (folder / "oracle" / "extra.jsonl").touch()
    elif mode == "symlink":
        path = folder / extension.NEIGHBOURS
        path.unlink()
        path.symlink_to(folder / extension.NAME_SPANS)
    else:
        record = _manifest(folder)
        record["files"]["../outside.jsonl"] = "a" * 64
        _json(folder / "manifest.json", record)
    with pytest.raises(ContractError) as error:
        _read(written)
    assert error.value.code == BAD_REQUEST


@pytest.mark.parametrize("stage", ["dev-repeat", "dev-repeat+thin-path"])
def test_common_writer_checks_cumulative_question_references(tmp_path, stage):
    ref = _ref()
    cue = replace(ref, world_sha256="c" * 64)
    extra = "What changed after the earlier observation?"
    extra_id = extension.make_question_id(ref.world_id, extra)
    contents = _contents(ref)
    contents[extension.QUESTIONS] = extension.build_question_registry(ref.world_id, (*_pair().texts, extra))
    contents["oracle/cue_hard_items.jsonl"] = [{
        "kind": "v-rule", "question_id": extra_id, "gold": "sank", "subtype": "v-rule",
        "revision_stmt": "rev-1", "piece_id": "piece", "eval_after_piece_id": "piece",
        "final_valid": True,
    }]
    contents[extension.CUE_ROUTES] = [{
        "piece_id": "piece", "boundary": "open", "route_hit": False,
        "route_roles_out_hit": False, "recent_hit": False, "extracted_count": 0,
    }]
    if stage == "dev-repeat+thin-path":
        script_id = "s-0123456789abcdef"
        contents[f"learner/scripts/{script_id}.jsonl"] = [
            {"seq": 1, "piece_id": "piece", "kind": "obs", "text": "An observation."},
        ]
        contents[f"oracle/scripts/{script_id}.jsonl"] = [
            {
                "kind": "header", "script_id": script_id, "script": "return", "known": ["A"],
                "fresh": ["B"], "m": 3, "both_below_m": False, "followup_candidate_count": 1,
                "excluded_followup_ids": [],
            },
            {
                "kind": "step", "after": 1, "piece_id": "piece", "context": "A", "opens_buffer": False,
                "context_case": "form", "schema_case": "form", "boundary": "open",
            },
            {
                "kind": "reply", "after": 1, "context": "B",
                "answer": "No, none of those. I mean Pold hall.", "told_stmt": None,
                "observed_count": 0, "reached_m": False,
            },
            {
                "kind": "question", "after": 1, "question_id": extra_id, "context": "B", "gold": "sank",
                "subtype": "r-inst", "value_domain": "outcome",
                "slots": {"place": "Pold", "person": "Peln", "verb": "kerm", "thing": "frulk"},
                "stage": "followup",
            },
        ]
    dest = tmp_path / "extension"
    manifest = extension.write_extension(
        dest, part=stage, column="dev-A", base=ref, cue_world=cue, rules={},
        files_map=contents, allowed_files=contents,
    )
    assert extension.read_extension(dest, base=ref, allowed_files=contents) == manifest
    assert manifest.cue_world == cue


def test_collection_keeps_one_column_tokenizer_generator_and_world_each(written):
    _, manifest = written
    other = replace(manifest, base=replace(manifest.base, world_id="different", seed=SEED + 1))
    extension.check_collection(iter((manifest, other)))
    with pytest.raises(ContractError, match="duplicate world ID"):
        extension.check_collection([manifest, manifest])
    for mismatch in (
        replace(other, column="dev-B", base=replace(other.base, seed_range="dev-B", seed=2_000_000)),
        replace(other, base=replace(other.base, tokenizer={"id": "other", "sha256": "d" * 64})),
        replace(other, base=replace(other.base, generator_version="different")),
    ):
        with pytest.raises(ContractError, match="mixes columns, tokenizers or generators"):
            extension.check_collection([manifest, mismatch])


def _snapshot(root):
    return {
        path.relative_to(root): (
            path.readlink() if path.is_symlink() else path.read_bytes() if path.is_file() else None
        )
        for path in root.rglob("*")
    }


def _double_slash(path):
    return "/" + str(path)


@pytest.mark.parametrize("source_kind", ["input", "tokenizer"])
def test_cli_paths_refuse_double_slash_source_overlap(tmp_path, source_kind):
    source = tmp_path / "source"
    source.mkdir()
    (source / "sentinel").write_bytes(b"original\n")
    before = _snapshot(tmp_path)
    with pytest.raises(FormatError, match="double-slash root"):
        if source_kind == "input":
            extension.check_cli_paths(out=source / "output", inputs=(_double_slash(source),))
        else:
            extension.check_cli_paths(out=source / "output", tokenizer=_double_slash(source))
    assert _snapshot(tmp_path) == before


@pytest.fixture(scope="module")
def cli_stages(generated, counter, tmp_path_factory):
    base, _ = generated
    cue = tmp_path_factory.mktemp("cli-cue") / "input"
    cue_hard.build_cue_hard(base, counter, cue)
    return base, cue


def _copy_cue_stage(cue, tmp_path):
    source = shutil.copytree(cue, tmp_path / "cue-input")
    folders = list((source / "ext").iterdir())
    assert len(folders) == 1
    ext_dir = folders[0]
    record = _manifest(ext_dir)
    return source, ext_dir, record, extension.BaseRef(**record["base"])


def _drop_cue_reference(ext_dir):
    record = _manifest(ext_dir)
    record["cue_world"] = None
    _json(ext_dir / "manifest.json", record)


def _reference_free_cue_copy(cue, tmp_path, remaining):
    source, ext_dir, _, base_ref = _copy_cue_stage(cue, tmp_path)
    items = _rows(ext_dir / extension.CUE_ITEMS)
    routes = _rows(ext_dir / extension.CUE_ROUTES)
    changes = {extension.CUE_ITEMS: items, extension.CUE_ROUTES: routes}
    if remaining == "items":
        changes[extension.CUE_ROUTES] = []
    else:
        question_ids = {row["question_id"] for row in items if row["kind"] == "v-rule"}
        changes[extension.CUE_ITEMS] = []
        changes[extension.QUESTIONS] = [
            row for row in _rows(ext_dir / extension.QUESTIONS)
            if row["question_id"] not in question_ids
        ]
    _rewrite(ext_dir, changes)
    _drop_cue_reference(ext_dir)
    shutil.rmtree(source / "cue-worlds")
    return source, ext_dir, base_ref


def _forge_route_piece(routes, items, piece_id):
    anchors = {
        anchor
        for row in items if row["kind"] == "v-rule"
        for anchor in (row["piece_id"], row["eval_after_piece_id"])
    }
    route = next((row for row in routes if row["piece_id"] not in anchors), routes[0])
    previous = route["piece_id"]
    route["piece_id"] = piece_id
    for row in items:
        if row["kind"] == "v-rule":
            if row["piece_id"] == previous:
                row["piece_id"] = piece_id
            if row["eval_after_piece_id"] == previous:
                row["eval_after_piece_id"] = piece_id
    return routes, items


@pytest.mark.parametrize("remaining", ["items", "routes"])
def test_extension_writer_rejects_cue_rows_without_a_cue_reference(remaining, tmp_path):
    ref = _ref()
    contents = _contents(ref)
    contents[extension.CUE_ITEMS] = (
        [{"kind": "base", "item_id": "item"}] if remaining == "items" else []
    )
    contents[extension.CUE_ROUTES] = (
        [{
            "piece_id": "piece", "boundary": "none", "route_hit": False,
            "route_roles_out_hit": False, "recent_hit": False, "extracted_count": 0,
        }]
        if remaining == "routes" else []
    )
    dest = tmp_path / "extension"
    with pytest.raises(FormatError):
        extension.write_extension(
            dest, part="dev-repeat", column="dev-A", base=ref, cue_world=None,
            rules={}, files_map=contents, allowed_files=extension.BASE_FILES | extension.CUE_FILES,
        )
    assert not dest.exists()


@pytest.mark.parametrize("target", ["route-piece", "base-item"], ids=["forged-route-piece", "unknown-base-item"])
def test_formation_scripts_rejects_cue_rows_outside_the_cue_world(
    cli_stages, counter, tmp_path, target,
):
    base, cue = cli_stages
    source, ext_dir, _, _ = _copy_cue_stage(cue, tmp_path)
    if target == "route-piece":
        rows = _rows(ext_dir / extension.CUE_ROUTES)
        items = _rows(ext_dir / extension.CUE_ITEMS)
        assert rows
        rows, items = _forge_route_piece(rows, items, "unlisted-observation")
        _rewrite(ext_dir, {extension.CUE_ROUTES: rows, extension.CUE_ITEMS: items})
    else:
        rows = _rows(ext_dir / extension.CUE_ITEMS)
        assert any(row["kind"] == "base" for row in rows)
        row = next(row for row in rows if row["kind"] == "base")
        row["item_id"] = "unlisted-item"
        _rewrite(ext_dir, {extension.CUE_ITEMS: rows})

    out = tmp_path / "formation-output"
    with pytest.raises(FormatError):
        formation_scripts.build_formation_scripts(base, source, counter, out)
    assert not out.exists()


@pytest.mark.parametrize("remaining", ["items", "routes"])
def test_read_extension_rejects_cue_rows_without_a_cue_reference(
    cli_stages, remaining, tmp_path,
):
    _, cue = cli_stages
    _, ext_dir, base_ref = _reference_free_cue_copy(cue, tmp_path, remaining)

    with pytest.raises(FormatError):
        extension.read_extension(
            ext_dir, base=base_ref, allowed_files=extension.BASE_FILES | extension.CUE_FILES,
        )


@pytest.mark.parametrize("remaining", ["items", "routes"])
def test_formation_scripts_rejects_cue_rows_without_a_cue_reference(
    cli_stages, counter, remaining, tmp_path,
):
    base, cue = cli_stages
    source, _, _ = _reference_free_cue_copy(cue, tmp_path, remaining)

    out = tmp_path / "formation-output"
    with pytest.raises(FormatError):
        formation_scripts.build_formation_scripts(base, source, counter, out)
    assert not out.exists()


@pytest.mark.parametrize("mutation", ["duplicate", "empty"], ids=["duplicate-route-id", "missing-routes"])
def test_read_extension_rejects_duplicate_or_missing_route_ids(cli_stages, mutation, tmp_path):
    _, cue = cli_stages
    _, ext_dir, _, base_ref = _copy_cue_stage(cue, tmp_path)
    routes = _rows(ext_dir / extension.CUE_ROUTES)
    assert routes
    if mutation == "duplicate":
        routes.append(dict(routes[0]))
    else:
        routes = []
    _rewrite(ext_dir, {extension.CUE_ROUTES: routes})

    with pytest.raises(FormatError):
        extension.read_extension(
            ext_dir, base=base_ref, allowed_files=extension.BASE_FILES | extension.CUE_FILES,
        )


@pytest.mark.parametrize("mutation", ["piece_id", "eval_after_piece_id", "mismatched-pair"])
def test_read_extension_rejects_v_rule_anchor_outside_route_rows(cli_stages, mutation, tmp_path):
    _, cue = cli_stages
    _, ext_dir, _, base_ref = _copy_cue_stage(cue, tmp_path)
    items = _rows(ext_dir / extension.CUE_ITEMS)
    row = next(row for row in items if row["kind"] == "v-rule")
    if mutation == "mismatched-pair":
        route_ids = [entry["piece_id"] for entry in _rows(ext_dir / extension.CUE_ROUTES)]
        row["eval_after_piece_id"] = next(piece_id for piece_id in route_ids if piece_id != row["piece_id"])
    else:
        row[mutation] = "unlisted-anchor"
    _rewrite(ext_dir, {extension.CUE_ITEMS: items})

    with pytest.raises(FormatError):
        extension.read_extension(
            ext_dir, base=base_ref, allowed_files=extension.BASE_FILES | extension.CUE_FILES,
        )


@pytest.mark.parametrize("mutation", ["forged", "missing-id", "reordered"])
def test_open_cue_world_rejects_route_list_that_differs_from_marker(
    cli_stages, counter, mutation, tmp_path,
):
    _, cue = cli_stages
    source, ext_dir, _, base_ref = _copy_cue_stage(cue, tmp_path)
    routes = _rows(ext_dir / extension.CUE_ROUTES)
    items = _rows(ext_dir / extension.CUE_ITEMS)
    assert len(routes) > 1
    if mutation == "forged":
        routes, items = _forge_route_piece(routes, items, "unlisted-observation")
    elif mutation == "missing-id":
        anchors = {
            anchor
            for row in items if row["kind"] == "v-rule"
            for anchor in (row["piece_id"], row["eval_after_piece_id"])
        }
        index = next(index for index, row in enumerate(routes) if row["piece_id"] not in anchors)
        routes.pop(index)
    else:
        routes.reverse()
    _rewrite(ext_dir, {extension.CUE_ROUTES: routes, extension.CUE_ITEMS: items})
    manifest = extension.read_extension(
        ext_dir, base=base_ref, allowed_files=extension.BASE_FILES | extension.CUE_FILES,
    )
    cue_dir = source / "cue-worlds" / manifest.cue_world.world_id

    with pytest.raises(FormatError):
        cue_hard.open_cue_world(cue_dir, manifest=manifest, counter=counter, ext_dir=ext_dir)


@pytest.mark.parametrize(("command", "overlap"), [
    ("ext_base", "tokenizer"),
    ("cue_hard", "tokenizer"),
    ("cue_hard", "input"),
    ("formation_scripts", "tokenizer"),
    ("formation_scripts", "base"),
    ("formation_scripts", "input"),
    ("ol1_episodes", "tokenizer"),
])
def test_cli_entrypoints_refuse_double_slash_output_overlap_before_mutation(
    command, overlap, cli_stages, tokenizer_folder, tmp_path, capsys,
):
    base_source, cue_source = cli_stages
    tokenizer = tmp_path / "tokenizer"
    shutil.copytree(tokenizer_folder, tokenizer)

    base = input_dir = None
    if command == "cue_hard":
        input_dir = tmp_path / "input"
        shutil.copytree(base_source, input_dir)
    elif command == "formation_scripts":
        base = tmp_path / "base"
        input_dir = tmp_path / "input"
        shutil.copytree(base_source, base)
        shutil.copytree(cue_source, input_dir)

    source = {"tokenizer": tokenizer, "base": base, "input": input_dir}[overlap]
    target = source / "blocked-output"
    out = _double_slash(target)
    if command == "ext_base":
        module = ext_base
        argv = ["--tokenizer", str(tokenizer), "--partition", "dev-A", "--seed", str(SEED), "--out", out]
    elif command == "cue_hard":
        module = cue_hard
        argv = ["--tokenizer", str(tokenizer), "--input", str(input_dir), "--out", out]
    elif command == "formation_scripts":
        module = formation_scripts
        argv = ["--tokenizer", str(tokenizer), "--base", str(base), "--input", str(input_dir), "--out", out]
    else:
        module = ol1_episodes
        argv = ["--tokenizer", str(tokenizer), "--count", "1", "--out", out]

    before = _snapshot(tmp_path)
    status = module.main(argv)
    after = _snapshot(tmp_path)
    error = capsys.readouterr().err
    assert status == 2, (status, target.exists())
    assert "refused: BAD_REQUEST: a path has a double-slash root" in error
    assert after == before


@pytest.mark.parametrize(("out", "input_path", "tokenizer", "message"), [
    ("unused/../new", "input", "tokenizer", "parent traversal"),
    ("new", "input/../input", "tokenizer", "parent traversal"),
    ("new", "input", "tokenizer/../tokenizer", "parent traversal"),
    ("link/new", "input", "tokenizer", "symbolic link"),
    ("new", "link", "tokenizer", "symbolic link"),
    ("new", "input", "tok-link", "symbolic link"),
    ("dangling", "input", "tokenizer", "symbolic link"),
    ("input", "input", "tokenizer", "overlaps"),
    ("input/new", "input", "tokenizer", "overlaps"),
    ("new", "new/input", "tokenizer", "overlaps"),
    ("tokenizer/new", "input", "tokenizer", "overlaps"),
    ("existing", "input", "tokenizer", "already exists"),
])
def test_cli_paths_are_refused_with_no_filesystem_change(tmp_path, out, input_path, tokenizer, message):
    for name in ("input", "existing", "tokenizer"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "sentinel").write_bytes(b"original\n")
    (tmp_path / "link").symlink_to(tmp_path / "input", target_is_directory=True)
    (tmp_path / "tok-link").symlink_to(tmp_path / "tokenizer", target_is_directory=True)
    (tmp_path / "dangling").symlink_to(tmp_path / "missing")
    before = _snapshot(tmp_path)
    with pytest.raises(ContractError, match=message) as error:
        extension.check_cli_paths(out=tmp_path / out, inputs=(tmp_path / input_path,), tokenizer=tmp_path / tokenizer)
    assert error.value.code == BAD_REQUEST
    assert _snapshot(tmp_path) == before


@pytest.mark.parametrize(("column", "seed", "message"), [
    ("dev-B", SEED, "belongs to dev-A"), ("sealed", 1, "sealed"), ("train", 0, "requires a dev"),
])
def test_cli_refuses_wrong_partition_before_creating_output(tokenizer_folder, counter, tmp_path, capsys, column, seed, message):
    dest = tmp_path / "output"
    assert ext_base.main([
        "--tokenizer", str(tokenizer_folder), "--partition", column, "--seed", str(seed), "--out", str(dest),
    ]) == 2
    assert message in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_base_reader_refuses_seal_before_examining_derived_marker(tmp_path):
    _json(tmp_path / files.WORLD_MANIFEST_NAME, {"split": "sealed"})
    (tmp_path / "oracle").symlink_to(tmp_path / "missing", target_is_directory=True)
    before = _snapshot(tmp_path)
    with pytest.raises(ContractError, match="sealed") as error:
        extension.check_base_world(tmp_path, "dev-A", SEED, None)
    assert error.value.code == SEAL_INVALID
    assert _snapshot(tmp_path) == before


@pytest.fixture(scope="module")
def generated(counter, tmp_path_factory):
    out = tmp_path_factory.mktemp("generated") / "worlds"
    manifest = ext_base.build_ext_base("dev-A", SEED, counter, out)
    return out, manifest


def test_generated_base_and_extension_are_verified(generated, counter, tmp_path):
    out, manifest = generated
    base = out / "base" / manifest.base.world_id
    assert extension.check_base_world(base, "dev-A", SEED, counter) == manifest.base
    assert extension.read_extension(out / "ext" / manifest.base.world_id, base=manifest.base, allowed_files=extension.BASE_FILES) == manifest
    with pytest.raises(ContractError, match="base world SHA-256 differs"):
        extension.check_base_world(base, "dev-A", SEED, counter, expected_sha256="0" * 64)
    with pytest.raises(ContractError, match="belongs to dev-A"):
        extension.check_base_world(base, "dev-B", SEED, counter)
    staged = tmp_path / "replay"
    world = ext_base.load_verified_base(base, manifest.base, counter, staged)
    assert world.world_id == manifest.base.world_id
    assert _snapshot(base) == _snapshot(staged)


@pytest.mark.parametrize("evidence", ["marker", "label"])
def test_base_reader_refuses_derived_world(generated, counter, tmp_path, evidence):
    out, manifest = generated
    folder = shutil.copytree(out / "base" / manifest.base.world_id, tmp_path / "copy")
    if evidence == "marker":
        _json(folder / "oracle" / "cue_hard.json", {})
    else:
        labels = files.read_piece_labels(folder / files.PIECES_FILE)
        labels[0]["cue_hard"] = True
        files.write_piece_labels(folder / files.PIECES_FILE, labels)
    before = _snapshot(folder)
    with pytest.raises(ContractError, match="cue-hard"):
        extension.check_base_world(folder, "dev-A", SEED, counter)
    assert _snapshot(folder) == before


def _obs(piece_id, statements, *, text=None, nouns=()):
    context = statements[0]["context"]
    variants = (0,) * len(statements)
    if text is None:
        text = render.render_piece(statements, family="F1", day=1, bank=bank("dev"), variants=variants).text
    draft = PieceDraft(SEED, "obs", 0, (context,), "F1", 1, tuple(statements), True, False)
    return BuiltPiece(
        draft, text, variants, "obs", frozenset(), files.Piece("session", 1, piece_id, text),
        {"proper_nouns": list(nouns)},
    )


def _world(observations, plans=(), *, names=None, items=(), provider=None):
    return World(
        SEED, "dev", "w-fixture", "fixture", WorldParams(),
        {"statements": [s for obs in observations for s in obs.draft.statements]},
        {"obs": tuple(observations), "doc": ()}, {}, items, names or {},
        SimpleNamespace(name_provider=lambda seed, counter: provider), WorldHook(),
        {"plans": [SimpleNamespace(latent=plan, context=plan.context) for plan in plans]},
    )


def _inst(context="a", place="Mera", person="Tavin", thing="crulk", outcome="froze"):
    return make_statement(
        f"{context}-e0", "INST", context, place=place, person=person, thing=thing,
        verb="kern", role="keeper", outcome=outcome, restate=False,
    )


def _revision():
    return make_statement(
        "a-r0", "REV-CELL", "a", place="Mera", verb="kern", role="keeper",
        old_outcome="froze", new_outcome="sank",
    )


def _question_world(*, revised=False):
    people = iter(("Tavin", "Petra", "Velo", "Ysrel"))
    things = iter(("crulk", "trel", "drust", "snord"))
    provider = SimpleNamespace(person=people.__next__, thing=things.__next__)
    initial = _obs("piece-a", (_inst(),), nouns=("Mera", "Tavin", "crulk"))
    extras = (_obs("piece-r", (_revision(),)),) if revised else ()
    plan = LatentContext("a", "F1", "Mera", "schema-a", ("Tavin", "Petra"), (), (), things=("crulk", "trel"))
    known_items = (SimpleNamespace(basis=SimpleNamespace(slots={"person": "Velo", "thing": "drust"})),)
    return _world(
        (initial, *extras), (plan,), names={"person": ("Tavin",), "place": ("Mera",),
        "thing": ("crulk",), "verb": ("kern",)}, items=known_items, provider=provider,
    )


def test_structure_questions_use_world_unused_names():
    world = _question_world()
    (pair,) = question_pairs(world, None)
    assert pair.new_person == "Ysrel"
    assert pair.new_thing == "snord"
    assert "Ysrel" in pair.structure and "snord" in pair.structure
    assert "Tavin" in pair.other and "crulk" in pair.other


@pytest.mark.parametrize("revised", [False, True], ids=["stable", "revised"])
def test_question_pair_replays_inst_before_and_after_revision(revised):
    world = _question_world(revised=revised)
    (pair,) = question_pairs(world, None)
    obs = world.pieces["obs"]
    statement = obs[0].draft.statements[0]
    alone = replay.WorldState.replay((statement,), partial=True)
    final = replay.WorldState.replay(s for piece in obs for s in piece.draft.statements)
    other = {key: statement["slots"][key] for key in ("place", "person", "thing", "verb")}
    structure = other | {"role": "keeper", "person": "Ysrel", "thing": "snord"}
    for state in (alone, final):
        assert replay.resolve("r-inst", other, state).value == "froze"
    assert replay.resolve("t-new-entities", structure, alone).value == "froze"
    assert replay.resolve("t-new-entities", structure, final).value == ("sank" if revised else "froze")
    assert pair.gold == "froze"
    assert pair.record(world.world_id)["valid_when"] == ("piece-alone" if revised else "world")
    sentence = render.render_statement(statement, bank("dev"), 0, family="F1").text
    assert sentence.endswith(" froze.") and sentence in obs[0].text
    assert pair.same == "Complete the sentence: " + sentence.removesuffix(" froze.")
    assert {key for key, layer in pair.record(world.world_id)["layers"].items() if "diag_same_surface" in layer} == {"same"}
    assert question_leaks(world, [pair]) == {
        "other": {"templates": 0, "obs": 0, "doc": 0}, "structure": {"templates": 0, "obs": 0, "doc": 0},
    }


def test_actual_rendered_question_overlap_is_refused():
    (pair,) = question_pairs(_question_world(), None)
    world = _question_world()
    (piece,) = world.pieces["obs"]
    world.pieces["doc"] = (replace(piece, text=pair.other),)
    with pytest.raises(ContractError, match="shares a 4-gram with input"):
        list(question_pairs(world, None))


def test_a_4gram_cannot_cross_an_input_sentence_boundary():
    world = _question_world()
    (pair,) = question_pairs(world, None)
    (piece,) = world.pieces["obs"]
    world.pieces["doc"] = (replace(piece, text="Mera hall. Kerned the crulk."),)
    slots = {"person": "Tavin", "place": "Mera", "thing": "crulk", "verb": "kern"}
    for variant in range(6):
        other = render.render_question("r-inst", "outcome", slots, bank("dev"), variant).text
        assert question_leaks(world, [replace(pair, other=other)])["other"]["doc"] == 0


def _neighbour_fixture(*, distinct_axes=False):
    observations, plans = [], []
    for context, place, person, thing, value in (
        ("a", "Mera", "Tavin", "crulk", "froze"),
        ("b", "Quera", "Javin", "trel", "sank"),
        ("c", "Oera", "Besril", "drust", "froze"),
    ):
        role = "scribe" if distinct_axes and context == "b" else "miller"
        table = (
            {"role": "keeper", "verb": "kern", "outcome": value},
            {"role": "keeper", "verb": "doat", "outcome": "rang"},
            {"role": role, "verb": "kern", "outcome": "glowed"},
            {"role": role, "verb": "doat", "outcome": "cracked"},
        )
        plans.append(LatentContext(context, "F1", place, f"schema-{context}", (person,), table, (), things=(thing,)))
        obs = _obs(f"piece-{context}", (_inst(context, place, person, thing, value),))
        observations.append(obs)
    if distinct_axes:
        return _world(observations[:2], plans[:2][::-1])
    observations.append(_obs("piece-r", (_revision(),)))
    return _world(observations, plans[::-1])


def test_strict_neighbours_are_also_shared_cell_neighbours():
    rows = list(neighbours(_neighbour_fixture()))
    assert [row["contexts"] for row in rows if row["kind"] == "structure"] == [["a", "b"], ["b", "c"]]
    assert [row["contexts"] for row in rows if row["kind"] == "structure-shared-cell"] == [["a", "b"], ["b", "c"]]


def test_shared_cell_neighbours_can_have_different_axes():
    assert list(neighbours(_neighbour_fixture(distinct_axes=True))) == [{
        "kind": "structure-shared-cell", "contexts": ["a", "b"], "later_first_piece": "piece-b",
        "shared_cells": 2, "different_cells": 1, "table_at": "initial",
    }]


def test_entity_neighbours_use_initial_tables_and_observation_order():
    world = _neighbour_fixture()
    final = replay.WorldState.replay(s for piece in world.pieces["obs"] for s in piece.draft.statements)
    assert final.value("cell", "Mera", "keeper", "kern") == "sank"
    assert final.value("cell", "Oera", "keeper", "kern") == "froze"
    assert [row for row in neighbours(world) if row["kind"] == "entity"] == [{
        "kind": "entity", "contexts": ["a", "c"], "later_first_piece": "piece-c",
        "shared_cells": 4, "different_cells": 0, "table_at": "initial",
    }]


def _span_fixture():
    text = "Mera hall. Tavin met Tavin near a crulk."
    return _world((_obs("piece", (_inst(),), text=text, nouns=("Mera", "Tavin", "crulk")),))


def test_name_spans_mark_only_the_first_mention():
    (row,) = name_spans(_span_fixture())
    assert [span for span in row.spans if span["kind"] == "person"] == [
        {"kind": "person", "start": 11, "end": 16},
    ]
    assert row.spans[0] == {"kind": "place", "start": 0, "end": 4}


def test_name_spans_count_things_without_publishing_them():
    (row,) = name_spans(_span_fixture())
    assert row.thing_count == 1
    assert [span["kind"] for span in row.record()["spans"]] == ["place", "person"]


def test_name_spans_use_character_offsets_and_alias_boundaries():
    text = "앞 é. Mera hall. Old Stepside and Old Steps. Tavin saw Tavin at Old Steps."
    alias = make_statement("a-f0", "ALIAS", "a", place="Mera", alias="Old Steps")
    obs = _obs("piece", (_inst(), alias), text=text, nouns=("Mera", "Tavin"))
    (row,) = name_spans(_world((obs,)))
    alias_start = text.index("Old Steps.")
    assert [span["start"] for span in row.spans] == [text.index("Mera"), alias_start, text.index("Tavin")]
    assert [span["kind"] for span in row.spans] == ["place", "alias", "person"]
    assert [text[span["start"]:span["end"]] for span in row.spans] == ["Mera", "Old Steps", "Tavin"]


def test_name_spans_refuse_a_mismatch_with_proper_nouns():
    world = _span_fixture()
    world.pieces["obs"][0].label["proper_nouns"] = ["Mera", "crulk", "Tavin"]
    with pytest.raises(ContractError, match="name mentions differ from proper_nouns"):
        list(name_spans(world))


@pytest.mark.parametrize("module", ["extension", "ext_base", "question_pairs", "neighbours", "name_spans"])
def test_new_modules_import_without_model_dependencies(module):
    program = (
        "import importlib, sys\n"
        "importlib.import_module('fcl.model.data_ext.' + sys.argv[1])\n"
        "assert not {'torch', 'transformers'} & set(sys.modules)\n"
    )
    result = subprocess.run([sys.executable, "-B", "-c", program, module], cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr

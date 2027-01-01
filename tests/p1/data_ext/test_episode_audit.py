from __future__ import annotations

import re
import shutil

import pytest

from fcl.bench.audit import split_text
from fcl.bench.audit.measures import new_names
from fcl.bench.audit.report import FAIL, NOT_RUN, PASS
from fcl.bench.audit.splits import SEALED, _load
from fcl.bench.data.banks import bank
from fcl.bench.data.render import render_question
from fcl.contracts import canon, files
from fcl.contracts.errors import ContractError
from fcl.model.data_ext import episode_audit as audit
from fcl.model.data_ext import ol1_episodes as ol1
from fcl.model.data_ext.extension import make_question_id

_BANDS = ("train", "dev-A", "dev-B")


@pytest.fixture(scope="module")
def sample(counter, tmp_path_factory):
    out = tmp_path_factory.mktemp("episode-sample") / "train"
    ol1.write_episodes(1, counter, out)
    return out


@pytest.fixture(scope="module")
def inputs(made):
    return tuple([made[band].folder] for band in _BANDS)


def _result(root, inputs, counter):
    return {check.name: check for check in audit.audit_episode_splits(root, *inputs, counter).checks}


def _edit_stream(source, out, edit):
    shutil.copytree(source, out)
    episode_path = out / ol1.EPISODES_FILE
    records = [canon.parse_json(line) for line in episode_path.read_bytes().splitlines()]
    edit(records[0])
    episode_path.write_bytes(b"".join(canon.json_bytes(row) + b"\n" for row in records))
    manifest_path = out / ol1.MANIFEST_FILE
    manifest = canon.parse_json(manifest_path.read_bytes())
    manifest["files"][ol1.EPISODES_FILE] = canon.sha256_file(episode_path)
    manifest_path.write_bytes(canon.json_bytes(manifest) + b"\n")
    return out


def _question(row, text):
    question = row["questions"][0]
    question["text"] = text
    question["question_id"] = make_question_id(row["world_id"], text)


def test_public_split_audit_compares_each_band(sample, inputs, counter):
    result = audit.audit_episode_splits(sample, *inputs, counter)
    checks = {check.name: check for check in result.checks}
    assert result.passed, {name: check.findings for name, check in checks.items() if check.status == FAIL}
    assert {check.name for check in checks.values() if check.status == NOT_RUN} == {SEALED}
    for name in ("contract", "seeds", "generator-version", "F3-in-train", "L4", "L5", "L10"):
        assert checks[name].status == PASS
    for band in _BANDS[1:]:
        for q in ("train", "dev"):
            for d in ("train", "dev"):
                assert checks[f"{band}/{q}-Q/{d}-D"].value == 0


@pytest.mark.parametrize("location", ["answer", "question", "piece"])
def test_rehashed_stream_with_dev_name_fails_the_surface_audit(sample, inputs, counter, tmp_path, location):
    (root,) = inputs[1]
    dev_only_name = sorted(new_names(_load(root)))[0]

    def replace(row):
        if location == "answer":
            row["questions"][0]["gold"] = dev_only_name
        elif location == "question":
            _question(row, row["questions"][0]["text"] + f" {dev_only_name}?")
        else:
            row["pieces"][0]["text"] += f" {dev_only_name}."

    path = _edit_stream(sample, tmp_path / "tampered", replace)
    checks = _result(path, inputs, counter)
    assert checks["L4"].status == PASS
    name_check = checks["dev-A/names"]
    assert name_check.status == FAIL, "actual episode text or answer leaks a dev name"
    assert dev_only_name.lower() in name_check.findings
    assert checks["dev-A/new-names"].status == FAIL


@pytest.mark.parametrize("suffix", ["", "ed", "s"], ids=["stem", "ed", "s"])
def test_rehashed_stream_with_dev_verb_fails_the_surface_audit(sample, inputs, counter, tmp_path, suffix):
    (root,) = inputs[2]
    word = files.read_world(root / files.WORLD_FILE)
    verb = sorted(files.world_names(word)["verb"])[0] + suffix

    def replace(row):
        row["pieces"][0]["text"] += f" {verb.upper()}."

    path = _edit_stream(sample, tmp_path / "tampered", replace)
    checks = _result(path, inputs, counter)
    assert checks["L4"].status == PASS
    check = checks["dev-B/verb-inflections" if suffix else "dev-B/verb-stems"]
    assert check.status == FAIL, "actual episode text leaks a dev verb surface form"
    assert verb in check.findings


@pytest.mark.parametrize("kind", ["question", "statement"])
def test_rehashed_stream_with_dev_template_fails_the_surface_audit(sample, inputs, counter, tmp_path, kind):
    dev = bank("dev")

    def replace(row):
        if kind == "question":
            text = render_question("r-bind", "role", {"place": "Lomar", "person": "Tamera"}, dev, 0).text
            _question(row, text)
        else:
            row["pieces"][0]["text"] = dev.statements["BIND"][0].format(
                place="Lomar", person="Tamera", role="keeper",
            )

    path = _edit_stream(sample, tmp_path / "tampered", replace)
    checks = _result(path, inputs, counter)
    assert checks["L4"].status == PASS
    assert checks["bank/all-hashes"].status == PASS
    for band in ("dev-A", "dev-B"):
        assert checks[f"{band}/{kind}-hashes"].status == FAIL, "actual episode uses a dev template"


def test_rehashed_question_with_dev_statement_gram_is_detected(sample, inputs, counter, tmp_path):
    grams = {
        gram for template in bank("dev").statement_templates()
        for gram in split_text.ngrams(split_text.normalize(template)) if split_text.SLOT not in gram
    }
    phrase = " ".join(sorted(grams)[0])
    path = _edit_stream(sample, tmp_path / "tampered", lambda row: _question(row, f"Why {phrase}?"))
    checks = _result(path, inputs, counter)
    assert checks["L4"].status == PASS
    for band in ("dev-A", "dev-B"):
        assert checks[f"{band}/train-Q/dev-D"].status == FAIL
        assert phrase in checks[f"{band}/train-Q/dev-D"].findings


@pytest.mark.parametrize("defect", ["hash", "unknown-file", "symlink", "tokenizer", "manifest-path"])
def test_train_episode_folder_contract(sample, inputs, counter, tmp_path, defect):
    root = tmp_path / "copied"
    shutil.copytree(sample, root)
    path = root / ol1.EPISODES_FILE
    manifest = root / ol1.MANIFEST_FILE
    if defect == "hash":
        first, remaining = path.read_bytes().split(b"\n", 1)
        episode = canon.parse_json(first)
        episode["questions"][0]["gold"] = "tampered"
        path.write_bytes(canon.json_bytes(episode) + b"\n" + remaining)
    elif defect == "unknown-file":
        (root / "unexpected").touch()
    elif defect == "symlink":
        path.unlink()
        path.symlink_to(sample / path.name)
    elif defect == "tokenizer":
        record = canon.parse_json(manifest.read_bytes())
        record["tokenizer"]["sha256"] = "0" * 64
        manifest.write_bytes(canon.json_bytes(record) + b"\n")
    else:
        record = canon.parse_json(manifest.read_bytes())
        record["files"]["../episodes.jsonl"] = record["files"].pop(ol1.EPISODES_FILE)
        manifest.write_bytes(canon.json_bytes(record) + b"\n")
    with pytest.raises(ContractError, match=re.compile("episode|symbolic link|valid JSON")):
        audit.audit_episode_splits(root, *inputs, counter)


@pytest.mark.parametrize("defect", ["empty", "wrong-band", "repeat", "world-hash"])
def test_world_folder_provenance_is_checked(sample, inputs, counter, tmp_path, defect):
    train, a, b = inputs
    if defect == "empty":
        b = []
    elif defect == "wrong-band":
        a, b = b, a
    elif defect == "repeat":
        a = a * 2
    else:
        copy = tmp_path / "world"
        shutil.copytree(b[0], copy)
        path = copy / files.WORLD_MANIFEST_NAME
        manifest = canon.parse_json(path.read_bytes())
        manifest["world_sha256"] = "0" * 64
        path.write_bytes(canon.json_bytes(manifest) + b"\n")
        b = [copy]
    with pytest.raises(ContractError):
        audit.audit_episode_splits(sample, train, a, b, counter)

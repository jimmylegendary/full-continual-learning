from __future__ import annotations

import re
import shutil
from dataclasses import replace
from string import Formatter

import pytest

from fcl.bench.audit import split_text
from fcl.bench.audit.measures import new_names
from fcl.bench.audit.report import FAIL, NOT_RUN, PASS, REPORT
from fcl.bench.audit.splits import SEALED, _load
from fcl.bench.data.banks import bank
from fcl.bench.data.render import render_question
from fcl.contracts import canon, files, vocab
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


def _edit_stream(source, out, edit, counter=None, record_index=0):
    shutil.copytree(source, out)
    episode_path = out / ol1.EPISODES_FILE
    records = [canon.parse_json(line) for line in episode_path.read_bytes().splitlines()]
    edit(records[record_index])
    episode_path.write_bytes(b"".join(canon.json_bytes(row) + b"\n" for row in records))
    manifest_path = out / ol1.MANIFEST_FILE
    manifest = canon.parse_json(manifest_path.read_bytes())
    manifest["files"][ol1.EPISODES_FILE] = canon.sha256_file(episode_path)
    if counter is not None:
        piece_tokens = sum(
            counter.count(piece["text"] + "\n") for row in records for piece in row["pieces"]
        )
        question_tokens = sum(
            counter.count(f'{question["text"]}\nAnswer: {question["gold"]}\n')
            for row in records for question in row["questions"]
        )
        total = piece_tokens + question_tokens
        manifest["tokens"] = {
            "pieces": piece_tokens, "questions": question_tokens, "total": total,
        }
        manifest["estimated_worlds_for_50m"] = (
            (ol1.TOKEN_BUDGET * manifest["count"] + total - 1) // total if total else None
        )
    manifest_path.write_bytes(canon.json_bytes(manifest) + b"\n")
    return out


def _template_slots(template, text):
    parts, seen = [], set()
    for literal, field, _, _ in Formatter().parse(template):
        parts.append(re.escape(literal))
        if field is None:
            continue
        if field in seen:
            parts.append(f"(?P={field})")
        else:
            parts.append(f"(?P<{field}>[A-Za-z0-9'-]+)")
            seen.add(field)
    match = re.fullmatch("".join(parts), text)
    return match.groupdict() if match else None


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


def test_rehashed_dev_question_with_whitespace_keeps_its_slots_and_gold(
    sample, inputs, counter, tmp_path,
):
    train = bank("train")
    dev = bank("dev")
    rows = [
        canon.parse_json(line)
        for line in (sample / ol1.EPISODES_FILE).read_bytes().splitlines()
    ]
    record_index, original = next(
        (index, question)
        for index, row in enumerate(rows)
        for question in row["questions"]
        if question["subtype"] == "t-new-entities"
    )
    slots = None
    for template in train.question_templates():
        slots = _template_slots(template, original["text"])
        if slots is not None:
            break
    assert slots is not None, "the emitted question must retain its original slots"
    form = next(
        form for form in vocab.SUBTYPES[original["subtype"]].forms
        if set(form.slots) == set(slots)
    )
    question = render_question(original["subtype"], form.value_domain, slots, dev, 0).text
    spaced_question = question.replace(" ", "  ", 1)
    assert spaced_question != question
    assert all(value in spaced_question for value in slots.values())
    golds = {}

    def replace(episode):
        target = next(q for q in episode["questions"] if q["question_id"] == original["question_id"])
        existing_gold = target["gold"]
        target["text"] = spaced_question
        target["question_id"] = make_question_id(episode["world_id"], spaced_question)
        golds["before"] = existing_gold
        golds["after"] = target["gold"]

    path = _edit_stream(sample, tmp_path / "tampered", replace, counter, record_index)
    checks = _result(path, inputs, counter)
    assert checks["L4"].status == PASS
    assert golds["after"] == golds["before"]
    for band in ("dev-A", "dev-B"):
        check = checks[f"{band}/question-hashes"]
        assert check.status == FAIL, "actual episode uses a whitespace-variant dev question"


@pytest.mark.parametrize(
    "decoration", ["doubled-space", "prefix", "suffix"],
    ids=["doubled-first-space", "sentence-prefix", "sentence-suffix"],
)
def test_rehashed_two_sentence_dev_question_is_detected_with_prefix_or_suffix(
    sample, inputs, counter, tmp_path, decoration,
):
    train, dev = bank("train"), bank("dev")
    rows = [
        canon.parse_json(line)
        for line in (sample / ol1.EPISODES_FILE).read_bytes().splitlines()
    ]
    source = None
    for record_index, row in enumerate(rows):
        for question in row["questions"]:
            if question["subtype"] != "r-edge":
                continue
            slots = next(
                (found for template in train.question_templates()
                 if (found := _template_slots(template, question["text"])) is not None),
                None,
            )
            if slots is not None and "person" in slots:
                source = record_index, dict(question), slots
                break
        if source is not None:
            break
    assert source is not None, "the seed-zero stream must include an r-edge person question"
    record_index, original, slots = source
    rendered = render_question("r-edge", "person", slots, dev, 3)
    assert rendered.variants == (3,)
    sentences = [
        part for part in re.split(r"(?<=[.?!])\s+|\n", rendered.text.strip()) if part
    ]
    assert len(sentences) == 2
    question_text = rendered.text.replace(" ", "  ", 1)
    if decoration == "prefix":
        question_text = "Please answer. " + question_text
    elif decoration == "suffix":
        question_text += " Please answer."
    assert "  " in question_text
    assert slots["person"] in question_text

    def replace(row):
        target = next(q for q in row["questions"] if q["question_id"] == original["question_id"])
        target["text"] = question_text
        target["question_id"] = make_question_id(row["world_id"], question_text)

    path = _edit_stream(sample, tmp_path / "tampered", replace, counter, record_index)
    rewritten = [
        canon.parse_json(line)
        for line in (path / ol1.EPISODES_FILE).read_bytes().splitlines()
    ][record_index]
    actual = next(q for q in rewritten["questions"] if q["text"] == question_text)
    assert actual["question_id"] == make_question_id(rewritten["world_id"], question_text)
    assert actual["question_id"] != original["question_id"]
    for field in ("gold", "evidence_pieces", "superseded_pieces"):
        assert actual[field] == original[field]
    assert rewritten["episode_id"] == rows[record_index]["episode_id"]

    manifest = canon.parse_json((path / ol1.MANIFEST_FILE).read_bytes())
    episode_path = path / ol1.EPISODES_FILE
    assert manifest["files"][ol1.EPISODES_FILE] == canon.sha256_file(episode_path)
    all_rows = [canon.parse_json(line) for line in episode_path.read_bytes().splitlines()]
    question_tokens = sum(
        counter.count(f'{question["text"]}\nAnswer: {question["gold"]}\n')
        for row in all_rows for question in row["questions"]
    )
    assert manifest["tokens"]["questions"] == question_tokens
    assert manifest["tokens"]["total"] == manifest["tokens"]["pieces"] + question_tokens
    total = manifest["tokens"]["total"]
    assert manifest["estimated_worlds_for_50m"] == (
        (ol1.TOKEN_BUDGET * manifest["count"] + total - 1) // total if total else None
    )

    result = audit.audit_episode_splits(path, *inputs, counter)
    checks = {check.name: check for check in result.checks}
    for band in ("dev-A", "dev-B"):
        assert checks[f"{band}/question-hashes"].status == FAIL
    assert not result.passed


@pytest.mark.parametrize("decoration", ["prefix", "suffix"], ids=["sentence-prefix", "sentence-suffix"])
def test_rehashed_public_multi_sentence_statement_is_detected_with_prefix_or_suffix(
    sample, inputs, counter, tmp_path, decoration,
):
    dev = bank("dev")
    values = {
        field: "Tamera"
        for template in dev.statement_templates()
        for _, field, _, _ in Formatter().parse(template)
        if field is not None
    }
    rendered = []
    for template in dev.statement_templates():
        try:
            text = template.format(**values)
        except KeyError:
            continue
        sentences = [part for part in re.split(r"(?<=[.?!])\s+|\n", text.strip()) if part]
        if len(sentences) == 1 and text.endswith((".", "?", "!")):
            rendered.append(text)
        if rendered:
            break
    assert rendered, "the public bank must provide a renderable statement sentence"
    public_statement = rendered[0]
    split_at = public_statement.index(" ")
    multi_sentence = (
        public_statement[:split_at] + ". " + public_statement[split_at + 1:]
    )
    assert split_text.normalize(multi_sentence) == split_text.normalize(public_statement)
    assert len([
        part for part in re.split(r"(?<=[.?!])\s+|\n", multi_sentence.strip()) if part
    ]) == 2
    if decoration == "prefix":
        statement = "Please answer. " + multi_sentence + " Thank you."
    else:
        statement = "Thank you. " + multi_sentence + " Please answer."

    def replace(row):
        row["pieces"][0]["text"] = statement

    path = _edit_stream(sample, tmp_path / "tampered", replace, counter)
    result = audit.audit_episode_splits(path, *inputs, counter)
    checks = {check.name: check for check in result.checks}
    for band in ("dev-A", "dev-B"):
        assert checks[f"{band}/statement-hashes"].status == FAIL
    assert not result.passed


@pytest.mark.parametrize(
    "surface, variant, prefix, lf_count, double_first_space",
    [
        ("question", 3, "Please answer. ", 2, True),
        ("question", 0, "Please answer. ", 3, False),
        ("statement", None, "Please answer. ", 3, False),
        ("question", 0, "Please answer\n", 0, False),
        ("question", 0, "Please answer\n", 3, False),
    ],
    ids=["r-edge-variant-3", "r-edge-variant-0", "statement", "prefix-lf", "mixed-lf"],
)
def test_rehashed_dev_surface_with_internal_lfs_is_detected(
    sample, inputs, counter, tmp_path, surface, variant, prefix, lf_count, double_first_space,
):
    train, dev = bank("train"), bank("dev")

    def replace(row):
        if surface == "statement":
            template = dev.statement_templates()[0]
            fields = {
                field
                for _, field, _, _ in Formatter().parse(template)
                if field is not None
            }
            body = template.format(**{field: "Tamera" for field in fields})
            if lf_count:
                body, replaced = re.subn(r"(?<=[A-Za-z]) +(?=[A-Za-z])", "\n", body, count=lf_count)
                assert replaced == lf_count
            text = prefix + body
            row["pieces"][0]["text"] = text
            return

        original = None
        slots = None
        for question in row["questions"]:
            if question["subtype"] != "r-edge":
                continue
            slots = next(
                (found for template in train.question_templates()
                 if (found := _template_slots(template, question["text"])) is not None),
                None,
            )
            if slots is not None and "person" in slots:
                original = question
                break
        assert original is not None and slots is not None
        rendered = render_question("r-edge", "person", slots, dev, variant)
        assert rendered.variants == (variant,)
        body = rendered.text
        if double_first_space:
            body = body.replace(" ", "  ", 1)
        if lf_count:
            body, replaced = re.subn(r"(?<=[A-Za-z]) +(?=[A-Za-z])", "\n", body, count=lf_count)
            assert replaced == lf_count
        else:
            assert "\n" not in body
        text = prefix + body
        original["text"] = text
        original["question_id"] = make_question_id(row["world_id"], text)

    path = _edit_stream(sample, tmp_path / "tampered", replace, counter)
    result = audit.audit_episode_splits(path, *inputs, counter)
    checks = {check.name: check for check in result.checks}
    check_name = "question-hashes" if surface == "question" else "statement-hashes"
    band_statuses = tuple(checks[f"{band}/{check_name}"].status for band in ("dev-A", "dev-B"))
    assert (result.passed, band_statuses) == (False, (FAIL, FAIL))


@pytest.mark.parametrize("surface", ["question", "statement"])
def test_unmatched_multi_sentence_text_does_not_create_public_template_hash(
    sample, inputs, counter, tmp_path, surface,
):
    text = "Zorvel. Quentil. Nefru."

    def replace(row):
        if surface == "question":
            _question(row, text)
        else:
            row["pieces"][0]["text"] = text

    path = _edit_stream(sample, tmp_path / "tampered", replace, counter)
    result = audit.audit_episode_splits(path, *inputs, counter)
    checks = {check.name: check for check in result.checks}
    assert result.passed
    for band in ("dev-A", "dev-B"):
        assert checks[f"{band}/question-hashes"].status == PASS
        assert checks[f"{band}/statement-hashes"].status == PASS


def test_split_audit_requires_nonempty_checks():
    assert not audit.SplitAudit(()).passed


def test_split_audit_rejects_a_missing_public_core_or_band_check(sample, inputs, counter):
    result = audit.audit_episode_splits(sample, *inputs, counter)
    assert result.passed
    required = {
        "contract", "generator-version", "seeds", "F3-in-train", "L4", "L5", "L10",
        "bank/question-hashes", "bank/statement-hashes", "bank/all-hashes",
        "L5-first-token", "L10-context-overlap", SEALED,
    }
    per_band = (
        "names", "new-names", "verb-stems", "verb-inflections", "question-hashes",
        "statement-hashes", "train-Q/train-D", "train-Q/dev-D", "dev-Q/train-D", "dev-Q/dev-D",
    )
    required.update(f"{band}/{name}" for band in ("dev-A", "dev-B") for name in per_band)
    assert required <= {check.name for check in result.checks}
    for missing in sorted(required):
        incomplete = audit.SplitAudit(tuple(
            check for check in result.checks if check.name != missing
        ))
        assert not incomplete.passed, f"missing required check {missing} must not pass"


def test_split_audit_requires_pass_for_required_checks_and_keeps_report_semantics(
    sample, inputs, counter,
):
    result = audit.audit_episode_splits(sample, *inputs, counter)
    checks = {check.name: check for check in result.checks}
    assert result.passed
    assert checks["L5-first-token"].status == REPORT
    assert checks["L10-context-overlap"].status == REPORT
    assert checks[SEALED].status == NOT_RUN

    changed = tuple(
        replace(check, status=REPORT) if check.name == "contract" else check
        for check in result.checks
    )
    assert not audit.SplitAudit(changed).passed


@pytest.mark.parametrize(
    "prefix", ["Day  1: ", "[Day  1] Lomar hall. "],
    ids=["dated-prefix", "episode-header"],
)
def test_rehashed_dev_statement_whitespace_keeps_base_outcome_slot(
    sample, inputs, counter, tmp_path, prefix,
):
    dev = bank("dev")
    template = next(text for text in dev.statement_templates() if "{outcome_base}" in text)
    base_outcome = vocab.OUTCOMES["froze"]
    assert base_outcome == "freeze"
    values = {
        "place": "Lomar", "person": "Tamera", "thing": "silver ring",
        "role": "keeper", "verb": "turn", "outcome": "froze",
        "outcome_base": base_outcome, "old_outcome": "froze",
        "old_outcome_base": base_outcome, "new_outcome": "froze",
        "new_outcome_base": base_outcome,
    }
    statement = template.format(**values)
    spaced_statement = statement.replace(" ", "  ", 1)
    assert "freeze" in spaced_statement

    def replace(row):
        row["pieces"][0]["text"] = prefix + spaced_statement

    path = _edit_stream(sample, tmp_path / "tampered", replace, counter)
    checks = _result(path, inputs, counter)
    assert checks["L4"].status == PASS
    for band in ("dev-A", "dev-B"):
        check = checks[f"{band}/statement-hashes"]
        assert check.status == FAIL, "actual episode uses a whitespace-variant dev statement"


def test_rehashed_episode_only_name_in_dev_statement_gram_fails_q_d_audit(
    sample, inputs, counter, tmp_path,
):
    train_bank, dev_bank = bank("train"), bank("dev")
    episode_only_name = "Qzxvren"
    public_templates = (
        *train_bank.question_templates(), *train_bank.statement_templates(),
        *dev_bank.question_templates(), *dev_bank.statement_templates(),
    )
    public_words = {
        token
        for template in public_templates
        for token in split_text.normalize(template)
        if token != split_text.SLOT
    }
    public_words.update(
        word.lower()
        for forms in vocab.VALUE_FORMS.values()
        for word in (*forms.keys(), *forms.values())
    )
    public_words.update(word.lower() for pair in vocab.OUTCOMES.items() for word in pair)
    public_words.update(word.lower() for word in vocab.SITES)
    all_world_words = audit._world_words((*inputs[0], *inputs[1], *inputs[2]))
    public_words.update(all_world_words.names | all_world_words.verbs | all_world_words.inflections)
    assert episode_only_name.lower() not in public_words

    gram = ("fair", "thought", split_text.SLOT, "still")
    assert any(
        gram in split_text.ngrams(split_text.normalize(template))
        for template in dev_bank.statement_templates()
    )
    question_tokens = ("fair", "thought", episode_only_name.lower(), "still")
    assert not any(
        len(tokens := split_text.normalize(template)) == len(question_tokens)
        and all(template_token == split_text.SLOT or template_token == question_token
                for template_token, question_token in zip(tokens, question_tokens, strict=True))
        for template in public_templates
    ), "the substituted 4-gram must not be a complete public bank template"
    question_text = "fair thought " + episode_only_name + " still?"

    def replace(row):
        _question(row, question_text)

    path = _edit_stream(sample, tmp_path / "tampered", replace, counter)
    checks = _result(path, inputs, counter)
    assert checks["L4"].status == PASS
    expected_gram = " ".join(gram)
    for band in ("dev-A", "dev-B"):
        check = checks[f"{band}/train-Q/dev-D"]
        assert check.status == FAIL, "an episode-only name obscures a dev statement 4-gram"
        assert expected_gram in check.findings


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

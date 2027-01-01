from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from fcl.bench.data import replay
from fcl.bench.data.cuts import Query
from fcl.bench.data.splits import load_split
from fcl.contracts import canon, vocab
from fcl.contracts.errors import BAD_REQUEST, ContractError
from fcl.model.data_ext import ol1_episodes as ol1
from fcl.model.data_ext import worlds


@pytest.fixture(scope="module")
def train(counter):
    return next(worlds.train_worlds(1, counter))


@pytest.mark.parametrize(("count", "start"), [
    (True, 0), (0, 0), (-1, 0), (1, True), (1, -1), (1, 1_000_000), (1, 2_000_000),
    (1, 2**63), (2, 999_999),
], ids=["bool-count", "zero", "negative", "bool-seed", "below", "dev-a", "dev-b", "outside", "overflow"])
def test_invalid_range_leaves_no_output(count, start, counter, tmp_path):
    target = tmp_path / "new"
    code = None
    try:
        ol1.write_episodes(count, counter, target, start=start)
    except ContractError as error:
        code = error.code
    assert (code, list(tmp_path.iterdir())) == (BAD_REQUEST, []), "range refused before creating output"
    with pytest.raises(ContractError, match=BAD_REQUEST):
        ol1.iter_episodes(count, counter, start)


def test_train_worlds_are_requested_lazily_in_order(monkeypatch, counter):
    calls = []

    def source(count, passed_counter, start=0):
        calls.append((count, passed_counter, start))
        return iter(())

    monkeypatch.setattr(worlds, "train_worlds", source)
    result = ol1.iter_episodes(3, counter, start=16)
    assert calls == [(3, counter, 16)]
    assert next(result, None) is None


def test_cli_refuses_split_selection(tokenizer_folder, tmp_path):
    out = tmp_path / "new"
    with pytest.raises(SystemExit) as caught:
        ol1.main(["--tokenizer", str(tokenizer_folder), "--count", "1", "--out", str(out), "--split", "sealed"])
    assert caught.value.code == 2
    assert not out.exists()


def test_cli_checks_all_paths_before_writing(tokenizer_folder, tmp_path, capsys):
    tokenizer_link = tmp_path / "alias"
    tokenizer_link.symlink_to(tokenizer_folder, target_is_directory=True)
    existing = tmp_path / "exists"
    existing.mkdir()
    marker = existing / "sentinel"
    marker.write_text("original", encoding="utf-8")
    cases = [
        (tokenizer_link, tmp_path / "alias-output"),
        (tokenizer_folder, tmp_path / "alias" / "child"),
        (tokenizer_folder, tmp_path / ".." / "new"),
        (tokenizer_folder, tokenizer_folder),
        (tokenizer_folder, tokenizer_folder / "child"),
        (tokenizer_folder, tokenizer_folder.parent),
        (tokenizer_folder, existing),
    ]
    before = set(tmp_path.iterdir())
    for source, target in cases:
        assert ol1.main(["--tokenizer", str(source), "--count", "1", "--out", str(target)]) == 2
        assert BAD_REQUEST in capsys.readouterr().err
    assert set(tmp_path.iterdir()) == before
    assert marker.read_text(encoding="utf-8") == "original"
    assert not (tokenizer_folder / "child").exists()


def test_generation_uses_no_world_folders_or_dev_materials(monkeypatch, counter):
    from fcl.bench.data import materials

    calls = []
    load = materials.load_split
    path_open = Path.open

    def train_split(split, *args, **kwargs):
        calls.append(split)
        assert split == "train"
        return load(split, *args, **kwargs)

    def guarded_open(path, *args, **kwargs):
        assert "oracle" not in path.parts
        return path_open(path, *args, **kwargs)

    def forbidden(*args, **kwargs):
        pytest.fail("train episode generation accessed a world folder")

    monkeypatch.setattr(materials, "load_split", train_split)
    monkeypatch.setattr(Path, "open", guarded_open)
    monkeypatch.setattr(worlds, "check_world", forbidden)
    monkeypatch.setattr(worlds, "make_world", forbidden)
    first = next(ol1.iter_episodes(1, counter))
    assert first.seed == 0
    assert calls == ["train"]


def test_full_observation_candidates_include_dependent_subtypes(train):
    kinds = {query.subtype for queries in ol1._candidate_queries(train).values() for query in queries}
    expected = {"v-rewire", "v-rule", "c-bridge-role", "c-bridge-place"}
    assert expected <= kinds, "complete observation candidates include rule, rewire and bridge questions"
    assert kinds <= set(ol1.SUBTYPES)


def _statement(stmt, kind, *, context="a", place="Lomar", **slots):
    return {"stmt": stmt, "kind": kind, "context": context, "slots": {"place": place, **slots}}


def _neutral(stmt, context="a"):
    return _statement(stmt, "NEUTRAL", context=context, person=None)


def _bind(stmt="old", role="keeper", person="Tamera"):
    return _statement(stmt, "BIND", person=person, role=role)


def _revise(stmt="new", old="keeper", new="courier", person="Tamera"):
    return _statement(stmt, "REV-BIND", person=person, old_role=old, new_role=new, mode="explicit")


def _fixture(counter, monkeypatch, rows, queries):
    obs = tuple(
        SimpleNamespace(
            draft=SimpleNamespace(contexts=(statements[0]["context"],), statements=statements),
            piece=SimpleNamespace(piece_id=f"piece-{i}"), text=f"observation {i}.",
        )
        for i, statements in enumerate(rows)
    )
    statements = {stmt["stmt"]: stmt for group in rows for stmt in group}
    final = replay.WorldState.replay(statements.values(), partial=True)
    world = SimpleNamespace(
        seed=0, world_id="w-fixture", pieces={"obs": obs}, names={},
        materials=load_split("train"), trace={"reader": SimpleNamespace(obs=SimpleNamespace(final=final))},
    )
    monkeypatch.setattr(ol1, "_candidate_queries", lambda _: {"a": queries})
    return ol1._WorldEpisodes(world, counter)


_BIND_QUERY = Query("r-bind", {"place": "Lomar", "person": "Tamera"}, "role", "a")


def _piece_ids(episode):
    return tuple(piece.piece_id for piece in episode.pieces)


def _revision_episodes(material):
    return [episode for episode in material.episodes() if episode.window == "revision"]


def test_run_windows_are_context_local_stride_one():
    positions = {"a": [0, 3, 4, 7], "b": [1, 2, 5, 6]}
    assert list(ol1._run_windows(positions)) == [
        ("a", (0,)), ("a", (3,)), ("a", (4,)), ("a", (7,)),
        ("b", (1,)), ("b", (2,)), ("b", (5,)), ("b", (6,)),
        ("a", (0, 3, 4)), ("a", (3, 4, 7)), ("b", (1, 2, 5)), ("b", (2, 5, 6)),
    ], "run windows retain context order and slide by one"


def test_revision_uses_three_pieces_and_the_previous_context_piece(counter, monkeypatch):
    material = _fixture(counter, monkeypatch, [
        [_bind()], [_neutral("b0", "b")], [_neutral("a1")], [_neutral("a2")],
        [_neutral("b1", "b")], [_revise()],
    ], [_BIND_QUERY])
    got = _revision_episodes(material)
    assert [_piece_ids(ep) for ep in got] == [("piece-0", "piece-3", "piece-5")], (
        "revision must use exactly three pieces and the context predecessor"
    )
    assert got[0].questions[0].evidence_pieces == ("piece-5",)
    assert got[0].questions[0].superseded_pieces == ("piece-0",)


@pytest.mark.parametrize(("kind", "prior_kind", "key", "prior_slot", "old", "value", "wrong", "new"), [
    ("REV-BIND", "BIND", {"person": "Tamera"}, "role", "old_role", "keeper", "warden", {"new_role": "courier"}),
    ("REV-CELL", "CELL", {"role": "keeper", "verb": "narl"}, "outcome", "old_outcome", "glowed", "sank", {"new_outcome": "froze"}),
    ("REV-EDGE", "EDGE", {"person": "Tamera"}, "superior", "old_superior", "Aloron", "Dosira", {"new_superior": "Jemera"}),
    ("REV-OWN", "OWN", {"person": "Tamera"}, "color", "old_color", "jade", "coral", {"new_color": "teal"}),
], ids=["bind", "cell", "edge", "own"])
def test_old_pairs_require_exact_target_and_stated_value(kind, prior_kind, key, prior_slot, old, value, wrong, new):
    revision = _statement("rev", kind, **key, **{old: value}, **new)
    candidates = [
        _statement("exact", prior_kind, **key, **{prior_slot: value}),
        _statement("different-value", prior_kind, **key, **{prior_slot: wrong}),
        _statement("different-place", prior_kind, place="Vamir", **key, **{prior_slot: value}),
    ]
    assert ol1._old_pairs([revision], candidates) == {("rev", "exact")}, "old target and value must both match"


def test_revision_rejects_wrong_prior_value_and_another_revision_in_the_piece(counter, monkeypatch):
    other_query = Query("r-bind", {"place": "Lomar", "person": "Jemera"}, "role", "a")
    material = _fixture(counter, monkeypatch, [
        [_bind("true-other"), _bind("wrong", "miller", "Jemera")],
        [_neutral("between")],
        [_revise("other-revision"), _revise("wrong-revision", "scribe", "warden", "Jemera")],
    ], [other_query])
    assert not _revision_episodes(material), "a different revision in the piece cannot supply the anchor"
    assert any(q.type == "revise" for ep in material.episodes() for q in ep.questions)


@pytest.mark.parametrize(("evidence", "expected"), [
    (("new",), "recall"), (("new", "second"), "combine"),
], ids=["recall", "combine"])
def test_revision_subtype_with_no_superseded_statement_is_reclassified(evidence, expected):
    got = replay.Resolution("courier", evidence, ())
    assert ol1._question_type("v-bind", got) == expected, "an isolated update is classified by support size"


def test_revision_takes_the_closest_valid_old_piece(counter, monkeypatch):
    material = _fixture(counter, monkeypatch, [
        [_bind("first")], [_bind("again")], [_neutral("before")],
        [_neutral("foreign", "b")], [_revise()],
    ], [_BIND_QUERY])
    got = _revision_episodes(material)
    assert [_piece_ids(ep) for ep in got] == [("piece-1", "piece-2", "piece-4")]


def test_revision_replaces_a_matching_run_and_uses_the_second_predecessor(counter, monkeypatch):
    material = _fixture(counter, monkeypatch, [
        [_neutral("before-old")], [_neutral("foreign", "b")], [_bind()], [_revise()],
    ], [_BIND_QUERY])
    same_window = [
        ep.window for ep in material.episodes() if _piece_ids(ep) == ("piece-0", "piece-2", "piece-3")
    ]
    assert same_window == ["revision"], "an overlapping run is replaced exactly once"


def test_revision_must_keep_a_question_anchored_after_three_piece_replay(counter, monkeypatch):
    event = _statement("event", "INST", person="Tamera", role="keeper", verb="narl", thing="delmor",
                       outcome="glowed", restate=False)
    correction = _statement("cell-update", "REV-CELL", role="keeper", verb="narl",
                            old_outcome="glowed", new_outcome="froze")
    bridge = Query("c-bridge-role", {"place": "Lomar", "person": "Tamera", "verb": "narl", "thing": "zellam"},
                   "outcome", "a")
    recall = Query("r-inst", {"place": "Lomar", "person": "Tamera", "verb": "narl", "thing": "delmor"},
                   "outcome", "a")
    material = _fixture(counter, monkeypatch, [[event], [_revise()], [correction]], [recall, bridge])
    assert any(solution.result.superseded for solution in material._solutions("a", (0, 2)))
    assert not _revision_episodes(material), "revision needs an anchored question from the three-piece replay"


def test_window_gold_can_differ_from_the_complete_world(counter, monkeypatch):
    material = _fixture(counter, monkeypatch, [[_bind()], [_revise()]], [_BIND_QUERY])
    full = material.world.trace["reader"].obs.final
    assert replay.resolve("r-bind", _BIND_QUERY.slots, full).value == "courier"
    first = next(material.episodes())
    assert first.questions[0].gold == "keeper", "gold comes from the partial window"


def test_evidence_and_superseded_pieces_are_local(counter, monkeypatch):
    material = _fixture(counter, monkeypatch, [
        [_bind()], [_neutral("foreign", "b")], [_neutral("between")], [_revise()],
    ], [_BIND_QUERY])
    first = next(material.episodes())
    assert first.questions[0].evidence_pieces == ("piece-0",), "current evidence stays in its own window"
    (revision,) = _revision_episodes(material)
    assert revision.questions[0].evidence_pieces == ("piece-3",)
    assert revision.questions[0].superseded_pieces == ("piece-0",)
    for episode in material.episodes():
        for q in episode.questions:
            assert set(q.evidence_pieces + q.superseded_pieces) <= set(_piece_ids(episode))


def test_order_and_empty_augmentation_are_fixed(counter, monkeypatch):
    material = _fixture(counter, monkeypatch, [[_bind()], [_revise()]], [_BIND_QUERY])
    rows = [ep.record() for ep in material.episodes()]
    assert [row["pieces"][0]["piece_id"] for row in rows] == ["piece-0", "piece-1"], "fixed window order"
    for row in rows:
        assert row["augmentation"] == "none"
        assert row["unrelated_text_id"] is None, "unrelated text is absent"
        assert set(row) == {
            "episode_id", "world_id", "seed", "context", "k", "window", "pieces",
            "augmentation", "unrelated_text_id", "questions",
        }
        assert canon.parse_json(canon.json_bytes(row))["k"] == 1


def test_token_count_uses_observations_and_answer_separators(counter, monkeypatch):
    material = _fixture(counter, monkeypatch, [[_bind()]], [_BIND_QUERY])
    episode = next(material.episodes())
    (question,) = episode.questions
    assert question.gold != vocab.HOLD_ANSWER
    assert ol1.token_counts(episode, counter) == (
        counter.count("observation 0.\n"), counter.count(f"{question.text}\nAnswer: keeper\n"),
    )


@pytest.mark.parametrize("name", ["ol1_episodes", "episode_audit"])
def test_import_in_a_fresh_process_is_lightweight(name):
    code = (
        f"import sys; import fcl.model.data_ext.{name}; "
        "assert not {'torch', 'transformers'} & sys.modules.keys()"
    )
    subprocess.run([sys.executable, "-B", "-c", code], check=True, timeout=30)

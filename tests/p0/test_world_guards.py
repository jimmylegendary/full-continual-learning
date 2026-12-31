"""Refusals and redraws at the boundaries of world generation and writing."""

from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

from fcl.bench.data import __main__ as command
from fcl.bench.data import assemble, materials, writer
from fcl.bench.audit import report
from fcl.bench.audit.__main__ import audit_world
from fcl.bench.data.banks import FORMS, form_key
from fcl.bench.data.cuts import Query
from fcl.bench.data.hooks import WorldHook
from fcl.bench.data.latent import Revision, make_statement
from fcl.bench.data.names import NameSupplyError
from fcl.bench.data.planner import (
    UNKNOWN_SHARES,
    PlanError,
    WorldParams,
    _Redraw,
    _news,
    check_plan,
    plan_items,
    share_row,
)
from fcl.bench.data.replay import ReplayError, WorldState
from fcl.bench.data.splits import first_seeds, load_split
from fcl.bench.data.tokens import TokenCounter
from fcl.contracts import files, vocab
from fcl.contracts.errors import FormatError
from tests.p0.test_world_generate import _files_of, write_folder
from tests.p0.test_world_generate import counter, tokenizer, train  # noqa: F401


@pytest.fixture(scope="module")
def plain(counter, tmp_path_factory):  # noqa: F811
    return write_folder(tmp_path_factory.mktemp("plain"), "dev", first_seeds("dev", 1)[0], counter)


def _limit_verbs(provider):
    """The third request runs out, after exactly two verbs and no other names."""
    verb = provider.verb

    def limited():
        if len(provider.names["verb"]) == 2:
            provider.max_attempts = 0
        return verb()

    provider.verb = limited


def _assert_world_replays_and_audits(world, counter, out):
    assert len(world.items) == 66
    check_plan(world.split, world.trace["slots"])
    check_plan(world.split, [item.record for item in world.items])

    statements = {statement["stmt"]: statement for statement in world.record["statements"]}
    for rendering in vocab.RENDERINGS:
        WorldState.replay(
            statements[stmt]
            for piece in world.pieces[rendering]
            for stmt in piece.label["stmts"]
        )

    digest = writer.write_world(world, counter, out)
    assert digest == files.world_hash(out)
    audit = audit_world(out, counter)
    assert report.exit_code(audit.checks) == report.EXIT_OK, [
        (check.name, check.status, check.value)
        for check in audit.checks
        if check.status == report.FAIL or (check.status == report.NOT_RUN and check.required)
    ]


def test_news_redraws_an_anti_that_is_current_after_its_own_revision():
    place, role, verb = "Sarn", "keeper", "blenk"
    before = [
        make_statement(
            "c00-i1", "CELL", "c00", place=place, role=role, verb=verb, outcome="glowed"
        )
    ]
    revision = make_statement(
        "c00-r1", "REV-CELL", "c00", place=place, role=role, verb=verb,
        old_outcome="glowed", new_outcome="froze",
    )
    anti = make_statement(
        "c00-a1", "ANTI", "c00", place=place, about="outcome", old_value="froze",
        person=None, role=role, verb=verb,
    )

    with pytest.raises(_Redraw, match="c00-a1 recalls a value that still holds"):
        _news([Revision(revision, anti)], before)


def test_news_places_a_restored_value_recall_between_the_two_revisions():
    place, role, verb = "Sarn", "keeper", "blenk"
    before = [
        make_statement(
            "c08-i1", "CELL", "c08", place=place, role=role, verb=verb, outcome="glowed"
        )
    ]
    r2 = make_statement(
        "c08-r2", "REV-CELL", "c08", place=place, role=role, verb=verb,
        old_outcome="glowed", new_outcome="froze",
    )
    a2 = make_statement(
        "c08-a2", "ANTI", "c08", place=place, about="outcome", old_value="glowed",
        person=None, role=role, verb=verb,
    )
    r3 = make_statement(
        "c08-r3", "REV-CELL", "c08", place=place, role=role, verb=verb,
        old_outcome="froze", new_outcome="glowed",
    )

    pieces = _news([Revision(r2, a2), Revision(r3)], before)
    assert [[statement["stmt"] for statement in piece] for piece in pieces] == [
        ["c08-r2"], ["c08-a2"], ["c08-r3"]
    ]
    replayed = WorldState.replay(
        [*before, *(statement for piece in pieces for statement in piece)]
    )
    assert replayed.value("cell", place, role, verb) == "glowed"


def test_the_first_exhausted_attempt_is_redrawn_deterministically(monkeypatch, counter, tmp_path):  # noqa: F811
    actual_build = assemble._Builder.build
    attempts = []

    def build(builder):
        assert builder.attempt == len(attempts)
        attempts.append(builder.attempt)
        if len(attempts) == 1:
            _limit_verbs(builder.provider)
        return actual_build(builder)

    monkeypatch.setattr(assemble._Builder, "build", build)
    seed = first_seeds("dev", 2)[-1]
    hashes, runs = [], []
    for folder in ("first", "second"):
        attempts.clear()
        out = tmp_path / folder
        hashes.append(writer.generate(load_split("dev"), seed, counter, out))
        assert attempts[:2] == [0, 1]
        assert attempts == list(range(len(attempts)))
        runs.append(list(attempts))
        dropped = files.read_audit(out / files.AUDIT_FILE)["dropped"]["worlds"]
        assert len(dropped) == len(attempts) - 1
        assert "no new verb name" in dropped[0]
    assert runs[0] == runs[1]
    assert hashes[0] == hashes[1]


def test_revision_retry_and_public_generation_never_leak_replay_errors(counter, tmp_path):
    builder = assemble._Builder(
        load_split("train"), 50, counter, WorldParams(), WorldHook(), 4
    )
    try:
        direct = builder.build()
    except ReplayError as error:
        pytest.fail(f"attempt 4 leaked ReplayError: {error}")
    except (_Redraw, PlanError) as error:
        assert str(error)
        direct = None

    assert hasattr(builder, "reader")
    for rendering in vocab.RENDERINGS:
        order = builder.reader.axes[rendering].order
        assert order.index("c08-r2") < order.index("c08-a2") < order.index("c08-r3")
    if direct is not None:
        direct.tokenizer = dict(counter.record())
        _assert_world_replays_and_audits(direct, counter, tmp_path / "attempt-4")

    try:
        public = assemble.build_world(
            load_split("train"), 50, counter, params=WorldParams(aligned_max=0.03)
        )
    except ReplayError as error:
        pytest.fail(f"public build_world leaked ReplayError: {error}")
    except _Redraw as error:
        pytest.fail(f"public build_world leaked an internal redraw: {error}")
    except PlanError as error:
        assert type(error) is PlanError
        assert str(error)
        assert "seed 50" in str(error)
        assert "attempts" in str(error)
    else:
        _assert_world_replays_and_audits(public, counter, tmp_path / "public")


@pytest.fixture
def exhausted(monkeypatch):
    actual_build = assemble._Builder.build
    attempts = []

    def build(builder):
        attempts.append(builder.attempt)
        _limit_verbs(builder.provider)
        return actual_build(builder)

    monkeypatch.setattr(assemble._Builder, "build", build)
    return attempts


def _assert_name_report(message, seed):
    assert f"seed {seed}" in message
    assert "40 attempts" in message
    assert "'no new verb name passes the checks in the dev split': 40" in message
    for kind, count in {"person": 0, "place": 0, "thing": 0, "verb": 2}.items():
        assert f"'{kind}': {count}" in message


def test_exhaustion_reports_the_limit_and_names_issued(exhausted, counter):  # noqa: F811
    seed = first_seeds("dev", 1)[0]
    with pytest.raises(PlanError) as caught:
        assemble.build_world(load_split("dev"), seed, counter)
    assert exhausted == list(range(40))
    _assert_name_report(str(caught.value), seed)


def test_the_command_refuses_an_exhausted_world(exhausted, tokenizer, tmp_path, capsys):  # noqa: F811
    seed = first_seeds("dev", 1)[0]
    out = tmp_path / "world"
    rc = command.main([
        "generate", "--split", "dev", "--seed", str(seed), "--tokenizer", tokenizer, "--out", str(out),
    ])
    printed = capsys.readouterr()
    assert rc == 1
    assert printed.out == ""
    (line,) = printed.err.splitlines()
    assert line.startswith("refused: ")
    assert not out.exists()
    _assert_name_report(line, seed)


def _no_near_name(_base):
    raise NameSupplyError("no near name passes the checks for a dev person")


def test_a_candidate_without_a_near_name_does_not_discard_the_world(monkeypatch, counter, plain):  # noqa: F811
    named = assemble._Builder._named
    refused = []

    def fail_one_candidate(builder, slot, query, rng, near):
        if slot.subtype != "u1-near" or refused:
            return named(builder, slot, query, rng, near)
        with monkeypatch.context() as patch:
            patch.setattr(builder.provider, "near_person", _no_near_name)
            result = named(builder, slot, query, rng, near)
        refused.append(query)
        assert result is None
        return result

    monkeypatch.setattr(assemble._Builder, "_named", fail_one_candidate)
    world = assemble.build_world(load_split("dev"), plain.built.seed, counter)
    assert len(refused) == 1
    assert any(item.record.subtype == "u1-near" for item in world.items)
    assert world.trace["dropped"]["u1-near", "no-name"] >= 1
    assert world.trace["failures"] == plain.built.trace["failures"]


# The first dev seed takes the first row of the share table. Only its last band
# has a u1-near slot, so a farther name cannot fill that slot on a redraw.
FIRST_ASK_BACKS = Counter({
    (0, "u3", "badge"): 1, (0, "u1-far", "premise"): 1, (0, "u2", "role"): 1,
    (0, "u3", "happened-no-place"): 1, (1, "u3", "badge"): 2, (1, "u2", "happened"): 1,
    (2, "u1-near", "premise"): 1, (2, "u4", "queue"): 1, (2, "u3", "happened-role"): 1,
})
_FORM_ALIAS = {value: alias for alias, value in FORMS.items()}


def _expected_ask_backs(seed: int) -> Counter:
    return Counter(
        (band, subtype, form)
        for band, cells in enumerate(UNKNOWN_SHARES[share_row(seed)])
        for subtype, form in cells
    )


@pytest.mark.parametrize("row_offset", [0, 2], ids=["row-0", "row-2"])
@pytest.mark.parametrize("always", [False, True], ids=["first-attempt", "every-attempt"])
def test_a_required_near_slot_redraws_the_same_share_row(monkeypatch, counter, row_offset, always):  # noqa: F811
    real_build = assemble._Builder.build
    attempts = []
    dev = load_split("dev")
    seed = first_seeds("dev", row_offset + 1)[row_offset]
    expected = _expected_ask_backs(seed)
    if row_offset == 0:
        assert expected == FIRST_ASK_BACKS
    (near_band,) = [band for band, subtype, _ in expected if subtype == "u1-near"]

    def build(builder):
        rng = builder._rng("plan")
        slots = plan_items("dev", rng, 0.35, seed=builder.seed)
        asks = Counter((s.band, s.subtype, s.form) for s in slots if s.type == "unknown")
        assert asks == expected
        attempts.append(builder.attempt)
        if not always and len(attempts) > 1:
            return real_build(builder)

        (slot,) = (s for s in slots if s.subtype == "u1-near")
        query = Query("u1-far", {"person": "Tavren", "superior": "Morlis"}, "color", new=("person",))
        builder._pool = lambda _subtype, _band: [SimpleNamespace(query=query)]
        builder._cost = lambda *_args: 0
        builder._near_bases = lambda *_args: ["Tamlin"]
        builder.provider.near_person = _no_near_name
        builder._choose(slot, rng)
        pytest.fail("the required near slot cannot be filled")

    monkeypatch.setattr(assemble._Builder, "build", build)
    if always:
        with pytest.raises(
            PlanError, match=rf"40 attempts: .*no question left for u1-near in band {near_band}"
        ):
            assemble.build_world(dev, seed, counter)
        assert attempts == list(range(40))
    else:
        world = assemble.build_world(dev, seed, counter)
        assert attempts[:2] == [0, 1]
        assert world.trace["failures"][0].startswith(
            f"no question left for u1-near in band {near_band}"
        )
        trace_asks = Counter(
            (slot.band, slot.subtype, slot.form)
            for slot in world.trace["slots"]
            if slot.type == "unknown"
        )
        item_asks = Counter(
            (item.record.band, item.record.subtype, _FORM_ALIAS[form_key(item.checked.query.form)])
            for item in world.items
            if item.record.type == "unknown"
        )
        assert trace_asks == expected
        assert item_asks == expected


@pytest.mark.parametrize("difference", ["name", "contents"])
def test_the_writer_refuses_a_different_tokenizer(plain, counter, tokenizer, tmp_path, difference):  # noqa: F811
    if difference == "name":
        other = TokenCounter(tokenizer, tokenizer_id="renamed-tokenizer")
    else:
        folder = tmp_path / "tokenizer"
        folder.mkdir()
        data = (Path(tokenizer) / "tokenizer.json").read_bytes()
        (folder / "tokenizer.json").write_bytes(data + b"\n")
        other = TokenCounter(folder, tokenizer_id=counter.id)

    out = tmp_path / "parent" / "world"
    with pytest.raises(writer.WorldFolderError) as caught:
        writer.write_world(plain.built, other, out)
    assert repr(counter.record()) in str(caught.value)
    assert repr(other.record()) in str(caught.value)
    assert not out.parent.exists()


def test_a_new_counter_with_the_same_record_writes_the_same_world(plain, tokenizer, tmp_path):  # noqa: F811
    counter = TokenCounter(tokenizer)
    assert writer.write_world(plain.built, counter, tmp_path / "world") == files.world_hash(plain.path)


@pytest.mark.parametrize("correct_first", [False, True])
def test_the_material_record_refuses_a_world_from_another_split(plain, train, correct_first):  # noqa: F811
    worlds = [train, plain.built] if correct_first else [plain.built]
    with pytest.raises(FormatError) as caught:
        materials.material_record(load_split("train"), iter(worlds))
    assert all(word in str(caught.value) for word in (plain.built.world_id, "dev", "train"))


def test_the_material_writer_refuses_a_mixed_split_before_creating_the_folder(
    plain, train, counter, tmp_path, monkeypatch  # noqa: F811
):
    worlds = iter([train, plain.built])
    monkeypatch.setattr(materials, "build_world", lambda *_args, **_kwargs: next(worlds))
    out = tmp_path / "parent" / "materials"
    with pytest.raises(FormatError) as caught:
        materials.write_materials(load_split("train"), first_seeds("train", 2), counter, out)
    assert plain.built.world_id in str(caught.value)
    assert not out.parent.exists()


def _change_draft(draft):
    for statement in draft.statements:
        if statement["day"]:
            statement["day"] = 0


def _change_world(world):
    world.record["statements"][0]["day"] = 0
    world.trace["failures"].append("changed by visitor")


class MutatingHook(WorldHook):
    def __init__(self, target):
        self.target = target
        self.called = False

    def renderer(self, piece):
        if self.target == "renderer":
            self.called = True
            _change_draft(piece)
        return None

    def cue_hard(self, piece):
        if self.target == "cue_hard":
            self.called = True
            _change_draft(piece)
        return False

    def visit_world(self, world):
        if self.target == "visit_world":
            self.called = True
            _change_world(world)

    def visit_piece(self, world, piece):
        if self.target == "visit_piece":
            self.called = True
            piece.label["cue_hard"] = True
            _change_draft(piece.draft)

    def visit_item(self, world, item):
        if self.target == "visit_item":
            self.called = True
            key = next(iter(item.basis.slots))
            item.basis.slots[key] = "Tamlik"

    def extra_files(self, world):
        if self.target == "extra_files":
            self.called = True
            _change_world(world)
        return {}


@pytest.mark.parametrize(
    "target", ["renderer", "cue_hard", "visit_world", "visit_piece", "visit_item", "extra_files"]
)
def test_hook_argument_mutation_does_not_change_any_world_file(plain, counter, tmp_path, target):  # noqa: F811
    hook = MutatingHook(target)
    folder = write_folder(tmp_path, "dev", plain.built.seed, counter, hook=hook)
    assert hook.called
    assert files.world_hash(folder.path) == files.world_hash(plain.path)
    assert _files_of(folder.path) == _files_of(plain.path)


def test_all_visitors_share_one_world_and_its_own_pieces_and_items(counter):  # noqa: F811
    class Visits(WorldHook):
        def visit_world(self, world):
            self.visited = world
            self.pieces = {id(piece) for pieces in world.pieces.values() for piece in pieces}
            self.items = {id(item) for item in world.items}

        def visit_piece(self, world, piece):
            assert world is self.visited
            assert any(piece is other for other in world.pieces[piece.draft.rendering])
            self.pieces.remove(id(piece))

        def visit_item(self, world, item):
            assert world is self.visited
            assert any(item is other for other in world.items)
            self.items.remove(id(item))

    hook = Visits()
    world = assemble.build_world(load_split("dev"), first_seeds("dev", 1)[0], counter, hook=hook)
    assert hook.visited is not world
    assert not hook.pieces
    assert not hook.items


def test_hook_cannot_mutate_shared_question_form_slots_or_later_worlds(plain, counter, tmp_path):  # noqa: F811
    """A visitor cannot alter shared QuestionForm.slots or poison subsequent unhooked worlds."""
    original = dict(vocab.SUBTYPES["t-new-entities"].forms[0].slots)

    class FormMutatingHook(WorldHook):
        def __init__(self):
            self.checked = 0
            self.refused = 0

        def visit_item(self, world, item):
            if item.record.subtype == "t-new-entities":
                self.checked += 1
                try:
                    item.checked.query.form.slots["person"] = "thing"
                except TypeError:
                    self.refused += 1

    hook = FormMutatingHook()
    try:
        hooked = write_folder(tmp_path / "hooked", "dev", plain.built.seed, counter, hook=hook)
        later = write_folder(tmp_path / "later", "dev", plain.built.seed, counter)
        assert hook.checked > 0
        assert hook.refused == hook.checked
        assert dict(vocab.SUBTYPES["t-new-entities"].forms[0].slots) == original
        assert files.world_hash(hooked.path) == files.world_hash(plain.path)
        assert files.world_hash(later.path) == files.world_hash(plain.path)
    finally:
        slots = vocab.SUBTYPES["t-new-entities"].forms[0].slots
        if isinstance(slots, dict):
            slots.clear()
            slots.update(original)


def test_world_params_normalizes_mutable_lists_to_tuples(plain, counter, tmp_path):  # noqa: F811
    """Mutating caller lists after constructing WorldParams does not change params or manifest."""
    piece_sizes = [0.2, 0.45, 0.25, 0.1]
    obs_session = [6, 14]
    doc_session = [1, 3]
    params = WorldParams(
        piece_sizes=piece_sizes, obs_session=obs_session, doc_session=doc_session
    )
    piece_sizes[:] = [0, 0, 0, 0]
    obs_session[:] = [0, 0]
    doc_session[:] = [0, 0]

    assert isinstance(params.piece_sizes, tuple) and params.piece_sizes == (0.2, 0.45, 0.25, 0.1)
    assert isinstance(params.obs_session, tuple) and params.obs_session == (6, 14)
    assert isinstance(params.doc_session, tuple) and params.doc_session == (1, 3)

    world = assemble.build_world(load_split("dev"), plain.built.seed, counter, params=params)
    out = tmp_path / "world"
    digest = writer.write_world(world, counter, out)
    manifest = files.read_world_manifest(out)
    assert manifest["parameters"]["world"]["piece_sizes"] == [0.2, 0.45, 0.25, 0.1]
    assert manifest["parameters"]["world"]["obs_session"] == [6, 14]
    assert manifest["parameters"]["world"]["doc_session"] == [1, 3]
    assert digest == files.world_hash(plain.path)

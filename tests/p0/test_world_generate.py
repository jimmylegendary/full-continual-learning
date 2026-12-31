"""세계 만들기: 명령, 정답과 거를 것, 이름, 가장 가까운 것, 근거 글, 표지, 학습용 재료, 봉인.

세계는 시험용 tokenizer(`tests/p0/tiny_model.py --world-names`와 같은 것)로 만든다. 실제
tokenizer로 만든 세계의 크기나 통과를 말하지 않는다. sealed 세계는 시험용 봉인으로만 만들고,
세계의 매개변수는 줄이지 않았다(어휘 4,096으로 이름이 모자라지 않는다).

dev 다섯 세계는 한 번만 만들어 test_world_*.py가 나눠 쓴다(`worlds`). 폴더는 읽기만 하고, 고쳐
볼 시험은 사본을 만든다. 점검은 되도록 쓴 파일과 계약의 읽기 함수, 원자 문장의 재생으로 하고
생성기가 스스로 적은 값을 믿지 않는다.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import pytest

from fcl.bench.data import __main__ as command
from fcl.bench.data import assemble, cuts, writer
from fcl.bench.data.assemble import World, build_world
from fcl.bench.data.basis import read_item_basis
from fcl.bench.data.cuts import Axis, Cut, Query, Reader, Refused
from fcl.bench.data.family_f2 import F2Params
from fcl.bench.data.identify import identify
from fcl.bench.data.latent import make_statement
from fcl.bench.data.materials import material_record, train_worlds
from fcl.bench.data.names import audit_names, check_near_pair, edit_distance
from fcl.bench.data.planner import WorldParams
from fcl.bench.data.replay import WorldState, answer, resolve
from fcl.bench.data.splits import first_seeds, load_split
from fcl.contracts import files, seal, vocab
from fcl.contracts.canon import hash_obj
from fcl.contracts.errors import SealError
from tests.p0.test_data_names import build_test_counter

_ROOT = Path(__file__).resolve().parents[2]
_SHARED: dict = {}  # 세계를 만드는 데 드는 시간이 길어, 시험 파일들이 함께 쓰는 것


@dataclass(frozen=True)
class Folder:
    """쓴 세계 폴더 하나. 읽는 것은 계약의 함수로 한다. `built`는 메모리의 세계다."""

    path: Path
    built: World

    @cached_property
    def world(self) -> dict:
        return files.read_world(self.path / files.WORLD_FILE)

    @cached_property
    def statements(self) -> dict[str, dict]:
        return {s["stmt"]: s for s in self.world["statements"]}

    @cached_property
    def items(self) -> list[files.ItemRecord]:
        return files.read_items(self.path / files.ITEMS_FILE)

    @cached_property
    def basis(self) -> dict:
        return {line.item_id: line for line in read_item_basis(self.path)}

    @cached_property
    def cuts(self) -> dict:
        return files.read_cuts(self.path / files.CUTS_FILE)

    @cached_property
    def audit(self) -> dict:
        return files.read_audit(self.path / files.AUDIT_FILE)

    @cached_property
    def streams(self) -> dict[str, list[files.Piece]]:
        names = files.STREAM_FILES.items()
        return {key: files.read_stream(self.path / name) for key, name in names}

    @cached_property
    def labels(self) -> dict[str, list[dict]]:
        """렌더링마다의 조각 표지. 순서는 투입의 순서다."""
        found = {rendering: [] for rendering in vocab.RENDERINGS}
        for label in files.read_piece_labels(self.path / files.PIECES_FILE):
            found[label["rendering"]].append(label)
        return found

    @cached_property
    def order(self) -> dict[str, list[str]]:
        """렌더링마다 문장 id가 처음 나온 순서."""
        return {
            key: list(dict.fromkeys(stmt for label in labels for stmt in label["stmts"]))
            for key, labels in self.labels.items()
        }

    def state(self, rendering: str, tier: str = "over2") -> WorldState:
        """칸 하나까지의 조각을 재생한 상태."""
        key = rendering, tier
        states = self.__dict__.setdefault("_states", {})
        if key not in states:
            count = self.cuts[rendering][tier]["pieces"]
            states[key] = WorldState.replay(
                self.statements[stmt]
                for label in self.labels[rendering][:count]
                for stmt in label["stmts"]
            )
        return states[key]

    def ctx(self, item_id: str) -> dict:
        return files.read_oracle_ctx(self.path / files.oracle_ctx_file(item_id))


@pytest.fixture(scope="session")
def counter(tmp_path_factory):
    if "counter" not in _SHARED:
        folder = tmp_path_factory.mktemp("world-tokenizer")
        _SHARED.update(counter=build_test_counter(folder), tokenizer=str(folder))
    return _SHARED["counter"]


def write_folder(root: Path, split: str, seed: int, counter, **options) -> Folder:
    world = build_world(load_split(split), seed, counter, **options)
    path = root / f"{split}-{seed}"
    writer.write_world(world, counter, path)
    return Folder(path, world)


@pytest.fixture(scope="session")
def worlds(counter, tmp_path_factory) -> dict[int, Folder]:
    """dev 다섯 세계(dev-A의 작은 seed부터). {seed: 폴더}."""
    if "worlds" not in _SHARED:
        root = tmp_path_factory.mktemp("dev-worlds")
        _SHARED["worlds"] = {
            seed: write_folder(root, "dev", seed, counter) for seed in first_seeds("dev", 5)
        }
    return _SHARED["worlds"]


@pytest.fixture(scope="session")
def train(counter) -> World:
    if "train" not in _SHARED:
        _SHARED["train"] = next(train_worlds(first_seeds("train", 1), counter))
    return _SHARED["train"]


@pytest.fixture
def tokenizer(counter) -> str:
    """시험용 tokenizer의 폴더."""
    return _SHARED["tokenizer"]


def _run(*args, hash_seed: str = "0") -> subprocess.CompletedProcess:
    environment = {**os.environ, "PYTHONHASHSEED": hash_seed, "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run(
        [sys.executable, "-m", "fcl.bench.data", *map(str, args)],
        capture_output=True, text=True, cwd=_ROOT, env=environment, check=False,
    )  # fmt: skip


def _raise(error: OSError):
    raise error


def _files_of(folder: Path) -> dict[str, bytes]:
    return {
        Path(root, name).relative_to(folder).as_posix(): Path(root, name).read_bytes()
        for root, _, names in os.walk(folder, onerror=_raise)
        for name in names
    }


# --- 명령(기준 1) ---------------------------------------------------------------------


def test_the_seeds_command_prints_the_first_dev_seeds():
    """dev-A는 1,000,000부터다(splits.py의 범위에서 손으로 읽은 값)."""
    done = _run("seeds", "--split", "dev", "--count", 5)
    assert (done.returncode, done.stderr) == (0, "")
    assert done.stdout == "1000000\n1000001\n1000002\n1000003\n1000004\n"


@pytest.mark.parametrize(
    ("args", "printed"),
    [
        (["--split", "train", "--count", "2"], "0\n1\n"),
        (["--split", "dev", "--band", "dev-B", "--count", "2"], "2000000\n2000001\n"),
    ],
)
def test_the_seeds_command_takes_a_split_and_a_band(capsys, args, printed):
    assert command.main(["seeds", *args]) == 0
    assert capsys.readouterr().out == printed


@pytest.mark.parametrize(
    "args",
    [
        ["--split", "sealed", "--count", "1"],
        ["--split", "dev", "--band", "dev-C", "--count", "1"],
        ["--split", "dev", "--count", "0"],
        ["--split", "dev", "--band", "dev-A", "--count", "1000001"],
        ["--split", "dev"],
    ],
)
def test_the_seeds_command_refuses_other_arguments(capsys, args):
    with pytest.raises(SystemExit) as stopped:
        command.main(["seeds", *args])
    assert stopped.value.code == 2
    assert capsys.readouterr().out == ""


def test_two_runs_of_the_command_write_the_same_world(tmp_path, tokenizer, worlds):
    """hash의 난수가 다른 두 process가 bytes까지 같은 폴더를 쓴다."""
    seed = first_seeds("dev", 5)[1]
    hashes = []
    for hash_seed in ("1", "2"):
        done = _run(
            "generate", "--split", "dev", "--seed", seed, "--tokenizer", tokenizer,
            "--out", tmp_path / hash_seed, hash_seed=hash_seed,
        )  # fmt: skip
        assert done.returncode == 0, done.stderr
        hashes.append(done.stdout.strip())
        assert files.validate_world_dir(tmp_path / hash_seed) == []
    first, second = _files_of(tmp_path / "1"), _files_of(tmp_path / "2")
    assert first == second == _files_of(worlds[seed].path)
    assert hashes == [files.world_hash(worlds[seed].path)] * 2


def test_every_contract_file_is_written_and_valid(worlds):
    for folder in worlds.values():
        assert files.validate_world_dir(folder.path) == []
        found = set(_files_of(folder.path))
        (counts,) = [name for name in found if name.startswith("token_counts.")]
        contexts = {f"oracle/oracle_ctx/{item.item_id}.json" for item in folder.items}
        assert len(contexts) == 66
        assert found == {
            "learner/stream.obs.jsonl", "learner/stream.doc.jsonl", "learner/questions.gen.jsonl",
            "learner/questions.choice.jsonl", "learner/cuts.json", "oracle/world.json",
            "oracle/pieces.jsonl", "oracle/items.jsonl", "oracle/item_basis.jsonl",
            "oracle/audit.json", "world_manifest.json", counts, *contexts,
        }  # fmt: skip


def test_another_seed_makes_another_world(worlds):
    hashes = {files.world_hash(folder.path) for folder in worlds.values()}
    ids = {folder.world["world_id"] for folder in worlds.values()}
    assert len(hashes) == len(ids) == len(worlds) == 5
    pieces = [piece.piece_id for w in worlds.values() for s in w.streams.values() for piece in s]
    items = [item.item_id for folder in worlds.values() for item in folder.items]
    assert len(set(pieces)) == len(pieces)
    assert len(set(items)) == len(items) == 5 * 66


def test_a_token_count_file_of_another_tokenizer_leaves_the_world_hash(tmp_path, worlds):
    folder = worlds[first_seeds("dev", 1)[0]]
    copy = tmp_path / "world"
    shutil.copytree(folder.path, copy)
    ids = [piece.piece_id for stream in folder.streams.values() for piece in stream]
    files.write_token_counts(
        copy, tokenizer_id="other-tokenizer", tokenizer_sha256="ab" * 32,
        pieces=dict.fromkeys(ids, 7),
    )  # fmt: skip
    assert len(_files_of(copy)) == len(_files_of(folder.path)) + 1
    assert files.world_hash(copy) == files.world_hash(folder.path)
    assert files.validate_world_dir(copy) == []


@pytest.mark.parametrize("band", ["dev-A", "dev-B"])
def test_the_manifest_names_the_seed_band(tmp_path, counter, worlds, band):
    (seed,) = first_seeds("dev", 1, band)
    folder = worlds.get(seed) or write_folder(tmp_path, "dev", seed, counter)
    manifest = files.read_world_manifest(folder.path)
    assert manifest["parameters"]["seed_range"] == band
    assert (manifest["seed"], manifest["split"], manifest["seal"]) == (seed, "dev", None)
    assert manifest["tokenizer"] == {"id": counter.id, "sha256": counter.sha256}


@pytest.mark.parametrize("name", ["generate", "materials"])
def test_an_existing_folder_is_refused(tmp_path, capsys, tokenizer, name):
    out = tmp_path / "out"
    out.mkdir()
    (out / "note.txt").write_text("keep", encoding="utf-8")
    more = ["--seed", "1000000"] if name == "generate" else ["--count", "1"]
    split = "dev" if name == "generate" else "train"
    args = [name, "--split", split, "--tokenizer", tokenizer, "--out", str(out), *more]
    assert command.main(args) == 1
    assert "already exists" in capsys.readouterr().err
    assert _files_of(out) == {"note.txt": b"keep"}


def test_an_output_path_that_cannot_be_read_is_not_taken_as_missing(tmp_path, capsys, tokenizer):
    closed = tmp_path / "closed"
    closed.mkdir()
    closed.chmod(0)
    try:
        args = ["--split", "dev", "--seed", "1000000", "--tokenizer", tokenizer]
        assert command.main(["generate", *args, "--out", str(closed / "out")]) == 1
        assert "Permission denied" in capsys.readouterr().err
    finally:
        closed.chmod(0o700)
    assert list(closed.iterdir()) == []


@pytest.mark.parametrize(
    ("split", "seed"),
    [("dev", "999999"), ("dev", "3000000"), ("dev", "-1"), ("train", "1000000"), ("train", "x")],
)
def test_a_seed_outside_the_split_writes_nothing(tmp_path, capsys, tokenizer, split, seed):
    out = tmp_path / "out"
    with pytest.raises(SystemExit) as stopped:
        command.main(
            ["generate", "--split", split, f"--seed={seed}", "--tokenizer", tokenizer,
             "--out", str(out)]
        )  # fmt: skip
    assert stopped.value.code == 2
    assert "seed" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


# --- 정답과 거를 것(기준 6) ---------------------------------------------------------------


def _words(folder: Folder) -> set[str]:
    texts = (piece.text for stream in folder.streams.values() for piece in stream)
    return {word for text in texts for word in re.findall(r"[A-Za-z]+", text)}


def _evidence(folder: Folder, item, rendering: str) -> list[str]:
    """렌더링 하나의 근거. 그 렌더링에서 다시 푼 것이고, 뒤 band의 전제 문항만 문항의 것이다."""
    query = folder.basis[item.item_id].query
    if item.type == "transfer" and item.value_domain == "color" and rendering == "obs":
        return [stmt for stmt in item.evidence_stmts if stmt in set(folder.order["obs"])]
    return list(resolve(state=folder.state(rendering), **query).evidence)


def test_answers_replayed_from_the_evidence_match(worlds):
    """근거와 정답을 다시 계산한다. 정답은 유효한 칸 사이에서 같다(revision freeze)."""
    for folder in worlds.values():
        for item in folder.items:
            query = folder.basis[item.item_id].query
            golds = {
                cell: answer(state=folder.state(*cell.split("/")), **query)
                for cell in item.valid_cells
            }
            assert golds == item.gold_by_cell
            assert set(golds.values()) == {item.gold}
            assert bool(item.evidence_stmts) == item.answerable
            if item.answerable:
                found = {s for key in vocab.RENDERINGS for s in _evidence(folder, item, key)}
                assert found == set(item.evidence_stmts)


def test_evidence_alone_decides_every_answer(worlds):
    for folder in worlds.values():
        for item in folder.items:
            if not item.answerable:
                continue
            query = folder.basis[item.item_id].query
            for rendering in vocab.RENDERINGS:
                verdict = identify(
                    query["subtype"], query["slots"],
                    [folder.statements[stmt] for stmt in folder.order[rendering]],
                    _evidence(folder, item, rendering),
                    gold=item.gold, state=folder.state(rendering),
                )  # fmt: skip
                assert verdict.ok, (item.item_id, rendering, verdict.reason)


def test_no_statement_tells_a_combine_answer(worlds):
    """c-chain의 사람에게는 자기 badge도 파생 값도 없고, c-bridge의 사람에게는 그 동사의 사례가
    없다. 결합 문항은 band마다 여섯, 넷, 넷이다.
    """
    seen = Counter()
    for folder in worlds.values():
        for item in folder.items:
            if item.type != "combine":
                continue
            slots = folder.basis[item.item_id].slots
            for statement in folder.statements.values():
                told = statement["slots"]
                if told.get("person") != slots["person"]:
                    continue
                if item.value_domain == "color":
                    assert statement["kind"] not in ("OWN", "DERIVED", "HEAD", "REV-OWN")
                else:
                    assert statement["kind"] != "INST" or told["verb"] != slots["verb"]
            seen[item.subtype] += 1
    assert sum(seen.values()) == 5 * (6 + 4 + 4)
    assert set(seen) == {"c-chain", "c-bridge-role", "c-bridge-place"}


NEW_SLOTS = {
    "t-new-entities": ("person", "thing"), "t-premise": ("person",), "t-override": ("person",),
    "u1-far": ("person",), "u1-near": ("person",),
}  # fmt: skip


def test_new_entities_are_not_in_the_stream(worlds):
    for folder in worlds.values():
        words = _words(folder)
        for item in folder.items:
            slots = folder.basis[item.item_id].slots
            new = [slots[slot] for slot in NEW_SLOTS.get(item.subtype, ())]
            assert not words.intersection(new)
            assert all(name in item.question for name in slots.values() if name in new)
            if "superior" in slots:  # 새 사람의 윗사람은 투입이 아는 사람이다
                assert slots["superior"] in words


def test_the_three_unguarded_cases_do_not_occur(worlds):
    """정답 함수가 스스로 막지 않는 셋: 뒤에 고쳐진 사건, 지금 badge를 말하는 파생 값, 그 동사의
    사례. 원자 문장의 순서로 직접 센다.
    """
    asked = Counter()
    for folder in worlds.values():
        for rendering in vocab.RENDERINGS:
            told = [folder.statements[stmt] for stmt in folder.order[rendering]]
            for item in folder.items:
                slots = folder.basis[item.item_id].slots
                if item.subtype == "r-inst":
                    event = folder.order[rendering].index(item.evidence_stmts[0])
                    where = told[event]["slots"]
                    later = [s["slots"] | {"kind": s["kind"]} for s in told[event:]]
                    assert not [
                        s for s in later
                        if s["kind"] == "REV-CELL"
                        and all(s[key] == where[key] for key in ("place", "role", "verb"))
                    ]  # fmt: skip
                    assert not [
                        s for s in later
                        if s["kind"] == "REV-BIND" and s["person"] == where["person"]
                    ]  # fmt: skip
                elif item.subtype in ("c-chain", "v-rewire", "v-own"):
                    needs = folder.basis[item.item_id].needs[rendering]
                    revised = [
                        i for i, s in enumerate(told)
                        if s["stmt"] in needs and s["kind"].startswith("REV-")
                    ]  # fmt: skip
                    assert bool(revised) == (item.type == "revise")
                    assert not [
                        s for s in told[max(revised, default=-1) + 1 :]
                        if s["kind"] == "DERIVED" and s["slots"]["person"] == slots["person"]
                    ]  # fmt: skip
                elif item.subtype.startswith("c-bridge"):
                    assert not [
                        s for s in told
                        if s["kind"] == "INST"
                        and (s["slots"]["person"], s["slots"]["verb"])
                        == (slots["person"], slots["verb"])
                    ]  # fmt: skip
                else:
                    continue
                asked[item.subtype] += 1
    assert {"r-inst", "c-chain", "v-rewire", "v-own", "c-bridge-role"} <= set(asked)


def reader_of(*statements) -> Reader:
    """문장마다 한 조각인 작은 세계. 칸 셋이 모두 끝까지다. 두 렌더링이 같다."""
    told = {}
    for number, (kind, slots) in enumerate(statements, start=1):
        context = "c1" if slots["place"] == "Vell" else "c2"
        record = make_statement(f"S{number}", kind, context, **slots)
        told[record["stmt"]] = {**record, "day": number}
    cuts = dict.fromkeys(vocab.TIERS, Cut(len(told), 10, 20))
    pieces = [[stmt] for stmt in told]
    return Reader(
        {key: Axis(key, pieces, told, cuts, [1] * len(told)) for key in vocab.RENDERINGS}
    )


def _bind(person: str, role: str, place: str = "Vell"):
    return "BIND", {"place": place, "person": person, "role": role}


def _inst(person: str, role: str, verb: str, outcome: str, thing: str, place: str = "Vell"):
    return "INST", {
        "place": place, "person": person, "role": role, "verb": verb, "thing": thing,
        "outcome": outcome, "restate": False,
    }  # fmt: skip


HALL = (
    _bind("Tamlin", "keeper"),
    _bind("Orrick", "keeper"),
    _inst("Tamlin", "keeper", "karv", "glowed", "bramit"),
    _inst("Tamlin", "keeper", "zolt", "split", "dorvel"),
)
EVENT = Query(
    "r-inst", {"place": "Vell", "person": "Tamlin", "verb": "karv", "thing": "bramit"}, "outcome"
)
BRIDGE = Query(
    "c-bridge-role",
    {"place": "Vell", "person": "Orrick", "verb": "karv", "thing": "dorvel"},
    "outcome",
)


def test_an_event_whose_cell_or_role_is_revised_later_is_refused():
    """정답은 사건 때의 결과(glowed)라 어느 칸에서나 같다. 그래서 따로 걸러야 한다."""
    assert reader_of(*HALL).check(EVENT).gold == "glowed"
    cell = {"place": "Vell", "role": "keeper", "verb": "karv"}
    other = {"place": "Vell", "role": "keeper", "verb": "zolt"}
    values = {"old_outcome": "glowed", "new_outcome": "froze"}
    role = {"place": "Vell", "person": "Tamlin", "old_role": "keeper", "new_role": "scribe"}
    for revision in [("REV-CELL", cell | values), ("REV-BIND", role | {"mode": "explicit"})]:
        reader = reader_of(*HALL, revision)
        assert EVENT.on(answer, reader.obs.final) == "glowed"
        with pytest.raises(Refused, match="^event-revised$"):
            reader.check(EVENT)
    # 다른 칸의 수정은 거르지 않는다
    values = {"old_outcome": "split", "new_outcome": "froze"}
    assert reader_of(*HALL, ("REV-CELL", other | values)).check(EVENT).gold == "glowed"


def test_a_bridge_question_with_a_case_of_its_own_is_refused():
    assert reader_of(*HALL).check(BRIDGE).gold == "glowed"
    shown = _inst("Orrick", "keeper", "karv", "glowed", "pellin")
    with pytest.raises(Refused, match="^verb-shown$"):
        reader_of(*HALL, shown).check(BRIDGE)
    another_verb = _inst("Orrick", "keeper", "zolt", "split", "pellin")
    assert reader_of(*HALL, another_verb).check(BRIDGE).gold == "glowed"


def _edge(person: str, superior: str):
    return "EDGE", {"place": "Vell", "person": person, "superior": superior, "own_color": None}


def _worn(person: str, color: str):
    return "DERIVED", {"place": "Vell", "person": person, "color": color, "site": "gate"}


HOUSE = (
    ("HEAD", {"place": "Vell", "person": "Maren", "color": "teal"}),
    _edge("Tamlin", "Maren"),
    _edge("Orrick", "Maren"),
    _worn("Tamlin", "teal"),
    _worn("Orrick", "teal"),
    _edge("Sefton", "Maren"),
    ("OWN", {"place": "Vell", "person": "Corwen", "color": "coral"}),
    _edge("Corwen", "Maren"),
    _edge("Pellin", "Sefton"),
)
REWIRED = (
    "REV-EDGE",
    {"place": "Vell", "person": "Pellin", "old_superior": "Sefton", "new_superior": "Corwen"},
)
GIVEN = (
    "REV-OWN",
    {"place": "Vell", "person": "Corwen", "old_color": "coral", "new_color": "slate"},
)


@pytest.mark.parametrize(
    ("subtype", "person", "gold", "revision"),
    [
        ("c-chain", "Pellin", "teal", None),
        ("v-rewire", "Pellin", "coral", REWIRED),
        ("v-own", "Corwen", "slate", GIVEN),
    ],
)
def test_a_badge_question_with_the_badge_shown_is_refused(subtype, person, gold, revision):
    query = Query(subtype, {"person": person}, "color")
    told = [*HOUSE, *([revision] if revision else [])]
    assert reader_of(*told).check(query).gold == gold
    with pytest.raises(Refused, match="^badge-shown$"):
        reader_of(*told, _worn(person, gold)).check(query)
    if revision:  # 마지막 수정보다 앞의 파생 값은 옛 badge라 거르지 않는다
        old = {"Pellin": "teal", "Corwen": "coral"}[person]
        assert reader_of(*HOUSE, _worn(person, old), revision).check(query).gold == gold


def test_dropped_questions_are_counted_with_their_reasons(worlds):
    for folder in worlds.values():
        dropped = folder.audit["dropped"]["questions"]
        assert dropped["r-inst"]["event-revised"] > 0
        assert dropped["c-chain"]["badge-shown"] > 0
        assert dropped["c-bridge-role"]["verb-shown"] > 0
        assert all(count > 0 for reasons in dropped.values() for count in reasons.values())


# --- 이름과 선택지(기준 8, 17) -------------------------------------------------------------


def _all_names(folder: Folder) -> dict[str, list[str]]:
    """투입의 이름과 질문에만 나오는 이름."""
    names = {kind: set(found) for kind, found in files.world_names(folder.world).items()}
    for item in folder.items:
        slots = folder.basis[item.item_id].slots
        for slot in NEW_SLOTS.get(item.subtype, ()):
            names["thing" if slot == "thing" else "person"].add(slots[slot])
    return {kind: sorted(found) for kind, found in names.items()}


def test_the_names_of_five_worlds_do_not_run_out(worlds):
    """다섯 세계 모두 이름이 모자라지 않았다. 세계마다 사람 200명은 넘는다.

    버린 시도가 있으면 까닭은 계획(집, 물을 후보, 옛 값의 재언급, core의 크기)이 맞지 않은 것뿐이다.
    이름이 모자라면 `NameSupplyError`로 멈추므로 세계가 만들어지지 않는다.
    """
    allowed = (
        "no house fits Recipe(", "no question left for v-", "no question left for u2 ",
        "only 3 of 14 revise items", "the core contexts take ",
    )  # fmt: skip
    for folder in worlds.values():
        for reason in folder.audit["dropped"]["worlds"]:
            assert reason.startswith(allowed), reason
        assert len(files.world_names(folder.world)["person"]) > 200


def test_names_pass_checks_1_to_4(worlds, counter):
    for folder in worlds.values():
        assert audit_names(_all_names(folder), counter) == []


def _close_people(folder: Folder) -> list[tuple[str, str]]:
    """투입에 나오는 사람 가운데 편집 거리가 2 이하인 쌍 전부."""
    people = files.world_names(folder.world)["person"]
    letters = {name: Counter(name.lower()) for name in people}
    found = []
    for index, first in enumerate(people):
        for second in people[index + 1 :]:
            one, two = letters[first], letters[second]
            # 글자 묶음의 차는 편집 거리보다 크지 않다. 느린 계산을 줄인다
            if max((one - two).total(), (two - one).total()) <= 2:
                if edit_distance(first, second) <= 2:
                    found.append((first, second))
    return found


def _shared_contexts(folder: Folder, pair: tuple[str, str]) -> set[str]:
    """두 이름이 함께 나오는 context들."""
    where = {name: set() for name in pair}
    for statement in folder.statements.values():
        for name in where.keys() & {v for v in statement["slots"].values() if isinstance(v, str)}:
            where[name].add(statement["context"])
    return where[pair[0]] & where[pair[1]]


def test_near_names_are_in_different_contexts(worlds, counter):
    for folder in worlds.values():
        pairs = _close_people(folder)
        assert len(pairs) >= 5
        for pair in pairs:
            assert check_near_pair(*pair, counter)
            assert _shared_contexts(folder, pair) == set()
    # 같은 context의 두 사람을 넣으면 걸린다
    context = next(s["context"] for s in folder.statements.values() if s["kind"] == "BIND")
    first, second, *_ = [
        s["slots"]["person"] for s in folder.statements.values()
        if s["kind"] == "BIND" and s["context"] == context
    ]  # fmt: skip
    assert _shared_contexts(folder, (first, second)) == {context}


def test_the_values_of_an_item_are_alike(worlds, counter):
    """검사 6. 값 넷의 글자 수 차는 2 이하, token 수 차는 1 이하다."""
    for folder in worlds.values():
        for item in folder.items:
            *values, last = item.options
            assert last == "not stated" and len(set(values)) == 4
            lengths = [len(value) for value in values]
            tokens = [counter.count(f" {value}") for value in values]
            assert max(lengths) - min(lengths) <= 2, item.options
            assert max(tokens) - min(tokens) <= 1, item.options
            assert ("gold" in item.option_types) == item.answerable
            if item.answerable:
                assert item.options[item.option_types.index("gold")] == item.gold


def test_a_question_without_alike_values_is_dropped_or_drawn_again(monkeypatch, counter):
    """cobalt가 든 묶음을 모두 거부하면, 정답이 cobalt인 질문은 버리고 나머지는 다시 뽑는다."""
    real = assemble.check_options

    def refuse(values, held):
        return "cobalt" not in values and real(values, held)

    monkeypatch.setattr(assemble, "check_options", refuse)
    seed = first_seeds("dev", 1)[0]
    world = build_world(load_split("dev"), seed, counter)
    assert not [item for item in world.items if "cobalt" in item.record.options]
    assert sum(n for (_, why), n in world.trace["dropped"].items() if why == "options") > 0
    assert len(world.items) == 66


def test_neutral_values_are_mentioned_as_often_as_the_answer(worlds):
    """중립 선택지는 관측 투입에서 나온 횟수가 정답의 ±1인 값이다. 그런 것이 없으면 표시가 있다."""
    marked = Counter()
    for folder in worlds.values():
        text = " ".join(piece.text for piece in folder.streams["obs"])
        words = Counter(re.findall(r"[A-Za-z]+", text))
        for item in folder.items:
            if not item.answerable:
                assert not item.neutral_absent
                continue
            forms = vocab.VALUE_FORMS.get(item.value_domain, {})
            count = {
                value: sum(words[form] for form, held in forms.items() if held == value)
                or words[value]
                for value in item.options[:-1]
            }
            close = [
                value
                for value, kind in zip(item.options, item.option_types, strict=True)
                if kind == "neutral" and abs(count[value] - count[item.gold]) <= 1
            ]
            assert item.neutral_absent == (not close)
            marked[item.neutral_absent] += 1
        audited = folder.audit["items"]["neutral_absent"]
        assert sum(audited.values()) == sum(item.neutral_absent for item in folder.items)
    assert marked[True] and marked[False]


# --- 가장 가까운 것(기준 9) ----------------------------------------------------------------


def test_the_nearest_entity_is_the_closest_known_name(worlds):
    seen = Counter()
    for folder in worlds.values():
        state = folder.state("obs")
        for item in folder.items:
            slots = folder.basis[item.item_id].slots
            if item.type != "unknown":
                assert item.nearest is None
                continue
            seen[item.subtype] += 1
            if item.subtype in ("u1-near", "u1-far"):
                people = files.world_names(folder.world)["person"]
                distances = {name: edit_distance(slots["person"], name) for name in people}
                close = [name for name, distance in distances.items() if distance <= 2]
            if item.subtype == "u1-near":
                assert close == [item.nearest.name]
                assert item.nearest.kind == "entity"
                assert distances[item.nearest.name] == min(distances.values())
            elif item.subtype == "u2":
                homes = {
                    s["slots"]["place"] for s in folder.statements.values()
                    if s["kind"] == "BIND" and s["slots"]["person"] == slots["person"]
                }  # fmt: skip
                assert homes == {item.nearest.name} != {slots["place"]}
                assert item.nearest.kind == "context"
            elif item.subtype == "u3" and item.family == "F1":
                # 장소를 부르지 않는 꼴은 그 사람의 장소를 묻는다
                place = slots.get("place") or next(iter(state.places_of(slots["person"])))
                role = slots.get("role") or state.value("role", place, slots["person"])
                cell = role, slots["verb"]
                places = {key[1] for key in state.facts if key[0] == "cell" and key[2:] == cell}
                assert place not in places
                assert item.nearest.name in places
                assert item.nearest.kind == "cell"
            else:
                assert item.nearest is None
                if item.subtype == "u1-far":
                    assert close == []
            if item.nearest:
                assert item.nearest.current_value
    # 다섯 세계는 몫의 표에서 처음 다섯 줄이다. 줄마다 손으로 센 것을 차례로 더했다
    assert seen == {
        "u1-near": 1 + 0 + 1 + 1 + 1, "u1-far": 1 + 1 + 1 + 1 + 1, "u2": 2 + 1 + 3 + 1 + 2,
        "u3": 5 + 7 + 4 + 6 + 5, "u4": 1 + 1 + 1 + 1 + 1,
    }  # fmt: skip


def _near_question(name: str) -> Query:
    """Vessa는 `UNTOLD`에서 badge가 정해지지 않는다."""
    slots = {"person": name, "superior": "Vessa"}
    return Query("u1-near", slots, "color", new=("person",))


UNTOLD = (*HOUSE, ("NEUTRAL", {"place": "Vell", "person": "Vessa"}))


def test_a_new_name_needs_exactly_one_close_known_name():
    reader = reader_of(*UNTOLD)
    found = reader.check(_near_question("Tamlik"))
    assert (found.nearest.name, found.nearest.current_value) == ("Tamlin", "teal")
    with pytest.raises(Refused, match="^near-names$"):
        reader.check(_near_question("Braddock"))  # 가까운 이름이 없다
    both = reader_of(*UNTOLD, _edge("Tamlit", "Maren"))
    with pytest.raises(Refused, match="^near-names$"):  # Tamlin과 Tamlit이 모두 가깝다
        both.check(_near_question("Tamlik"))


def test_a_name_close_to_two_known_names_is_drawn_again(monkeypatch, counter):
    """처음 두 이름을 아는 이름 둘과 가깝다고 하면, 버리고 다시 만든 이름으로 묻는다."""
    real, refused = cuts.known_near, []

    def close(name, known):
        found = real(name, known)
        if len(found) == 1 and len(refused) < 2:
            refused.append(name)
            return [*found, "Another"]
        return found

    monkeypatch.setattr(cuts, "known_near", close)
    world = build_world(load_split("dev"), first_seeds("dev", 1)[0], counter)
    assert len(refused) == 2
    dropped = Counter()
    for (_, reason), count in world.trace["dropped"].items():
        dropped[reason] += count
    assert dropped["near-names"] >= 2
    people = files.world_names(world.record)["person"]
    new = [i.basis.slots["person"] for i in world.items if "superior" in i.basis.slots]
    close = [name for name in new if len(real(name, people)) == 1]
    assert close and not set(new) & set(refused)


# --- 근거 글(기준 10) --------------------------------------------------------------------


def _needs_rule(folder: Folder, item) -> bool:
    """관측에서 상속 규칙이 필요한 문항: 근거에 파생 값이 있는 badge 문항."""
    return item.value_domain == "color" and any(
        folder.statements[stmt]["kind"] == "DERIVED" for stmt in item.evidence_stmts
    )


def _heirs_shown(folder: Folder, stmts) -> dict[str, str]:
    """`stmts`의 파생 값 가운데 그때 자기 badge가 없는 사람의 것. {사람: 문장}."""
    found, state = {}, WorldState()
    for stmt in folder.order["obs"]:
        statement = folder.statements[stmt]
        person = statement["slots"].get("person")
        if statement["kind"] == "DERIVED" and stmt in stmts:
            if state.value("own", person) is None:
                found.setdefault(person, stmt)
        state.apply(statement)
    return found


def test_the_smallest_context_holds_the_evidence_pieces(worlds):
    for folder in worlds.values():
        texts = [piece.text for piece in folder.streams["obs"]]
        for item in folder.items:
            context = folder.ctx(item.item_id)
            if not item.answerable:
                empty = {"min": "", "conflict": None}
                assert (context["obs"], context["doc"]) == (empty, empty)
                continue

            def pieces(stmts, folder=folder, texts=texts):
                """문장이 처음 나온 관측 조각들의 글."""
                wanted, left = set(stmts), []
                for label, text in zip(folder.labels["obs"], texts, strict=True):
                    if wanted.intersection(label["stmts"]):
                        left.append(text)
                        wanted.difference_update(label["stmts"])
                return "\n".join(left)

            evidence = _evidence(folder, item, "obs")
            assert context["obs"]["min"] == pieces(evidence)
            former = [stmt for stmt in item.superseded_stmts if stmt in folder.order["obs"]]
            expected = pieces([*evidence, *former]) if former else None
            assert context["obs"]["conflict"] == expected
            assert (item.type == "revise") == (expected is not None)


def test_the_document_context_is_cut_from_the_documents(worlds):
    """문서의 min은 원래 문서의 줄만 같은 순서로 담고, 근거의 이름과 값이 모두 있다."""
    for folder in worlds.values():
        whole = [line for piece in folder.streams["doc"] for line in piece.text.split("\n")]
        for item in folder.items:
            if not item.answerable:
                continue
            context = folder.ctx(item.item_id)["doc"]
            lines = iter(whole)
            assert all(line in lines for line in context["min"].split("\n"))
            assert "Entered on Day" in context["min"]
            words = set(re.findall(r"[A-Za-z]+", context["min"]))
            for stmt in _evidence(folder, item, "doc"):
                slots = folder.statements[stmt]["slots"]
                people = (slots.get(key) for key in ("person", "superior", "new_superior"))
                assert words.issuperset(filter(None, people))
            if item.type == "revise":
                # 옛 값이 근거 문장(자기 badge도 말하는 보고) 안에 있으면 min과 같다
                lines = iter(context["conflict"].split("\n"))
                assert all(line in lines for line in context["min"].split("\n"))
            else:
                assert context["conflict"] is None


def test_rule_items_hold_two_shown_heirs(worlds):
    """상속 규칙이 필요한 문항의 근거와 min에는 자기 badge가 없는 두 사람의 파생 값이 있고, 두
    문장은 그 문항의 다른 근거(묻는 사람의 보고선)보다 앞에 있다. 두 파생 값의 풀이(보고선과
    머리)는 규칙의 근거라 다른 근거로 세지 않는다.
    """
    seen = Counter()
    for folder in worlds.values():
        order = {stmt: index for index, stmt in enumerate(folder.order["obs"])}
        state = folder.state("obs")
        first = _heirs_shown(folder, set(order))
        opening = sorted(order[stmt] for stmt in first.values())[:2]
        for item in folder.items:
            if not _needs_rule(folder, item):
                continue
            shown = _heirs_shown(folder, item.evidence_stmts)
            assert len(shown) == 2
            text = folder.ctx(item.item_id)["obs"]["min"]
            badges = {folder.statements[stmt]["slots"]["color"] for stmt in shown.values()}
            assert all(word in text for word in {*shown, *badges})
            seen[item.subtype] += 1
            if item.type == "transfer":
                continue
            assert sorted(order[stmt] for stmt in shown.values()) == opening
            rule = {stmt for person in shown for stmt in state.line_badge(person)[1]}
            others = set(_evidence(folder, item, "obs")) - rule - set(shown.values())
            assert others and min(order[stmt] for stmt in others) > max(opening)
    assert set(seen) >= {"c-chain", "v-rewire", "t-premise", "t-override"}


def test_missing_rule_examples_are_filled_and_counted(tmp_path, counter, worlds):
    """파생 값을 하나도 뽑지 않는 세계(p_derived 0)에서도 첫 집에 둘을 채우고 그 수를 적는다."""
    params = WorldParams(f2=F2Params(p_derived=0))
    folder = write_folder(tmp_path, "dev", first_seeds("dev", 1)[0], counter, params=params)
    counted = folder.audit["rule_examples"]
    assert counted["filled"]["first_house"] == 2 == counted["needed"]
    # 뒤 집의 규칙을 쓰는 문항이 없어, 뒤 집에는 더 채우지 않는다
    assert counted["filled"]["later_houses"] == 0
    assert counted["members_shown_inheriting"] == len(_heirs_shown(folder, folder.statements))
    rule = [item for item in folder.items if _needs_rule(folder, item)]
    assert rule and all(len(_heirs_shown(folder, i.evidence_stmts)) == 2 for i in rule)
    assert sum(f.audit["rule_examples"]["filled"]["first_house"] for f in worlds.values()) < 10


# --- 표지(기준 11) ----------------------------------------------------------------------

LABEL_RANGES = {  # docs/18 §3.9의 목표(조각 기준)
    "form": (0.10, 0.20), "accommodate": (0.50, 0.65),
    "assimilate": (0.12, 0.25), "none": (0.05, 0.10),
}  # fmt: skip


def test_label_shares_are_in_the_audit_with_their_causes(worlds):
    for folder in worlds.values():
        for rendering, labels in folder.labels.items():
            audited = folder.audit["labels"][rendering]
            for unit in ("schema", "context"):
                count = Counter(label[f"{unit}_case"] for label in labels)
                assert audited[unit]["count"] == dict(count)
            count = Counter(label["schema_case"] for label in labels)
            outside = {
                case
                for case, (low, high) in LABEL_RANGES.items()
                if not low <= round(count[case] / len(labels), 4) <= high
            }
            assert set(audited["schema"]["outside_target"]) == outside
            for case, found in audited["schema"]["outside_target"].items():
                assert found["cause"] and tuple(found["target"]) == LABEL_RANGES[case]
        assert folder.audit["labels"]["obs"]["schema"]["outside_target"] == {}
        assert folder.audit["labels"]["doc"]["schema"]["outside_target"]  # 문서는 벗어난다


def test_the_plan_and_the_real_shares_are_in_the_audit(worlds):
    """정해 둔 것 넷(core transfer의 나눔, 구멍 칸, 수정의 비율, 되묻기의 종류)과 난이도의 실제 수.

    장소의 구멍을 묻는 u3은 몫의 표의 처음 다섯 줄에 2, 4, 2, 4, 2개다(손으로 셌다).
    """
    for folder, wanted in zip(worlds.values(), (2, 4, 2, 4, 2), strict=True):
        plan, items = folder.audit["plan"], folder.audit["items"]
        assert plan["transfer"]["0"] == {"t-new-entities": 3, "t-override": 1, "t-premise": 2}
        unknown = Counter(i.subtype for i in folder.items if i.type == "unknown" and i.band == 0)
        assert plan["unknown"]["0"] == unknown
        assert plan["core_case_q"]["assimilate/answerable"] == 21
        assert plan["core_case_q"]["accommodate/answerable"] == 3
        kinds = Counter(s["kind"] for s in folder.statements.values())
        revisions = {kind: n for kind, n in kinds.items() if kind.startswith("REV-")}
        assert plan["revisions"]["statements"] == revisions
        assert plan["revisions"]["anti_statements"] == kinds["ANTI"]
        modes = [s["slots"]["mode"] for s in folder.statements.values() if s["kind"] == "REV-BIND"]
        assert plan["revisions"]["bind_modes"] == Counter(modes)
        halls = [c for c in folder.world["contexts"] if c["family"] == "F1"]
        holes = sum(any(row["hidden"] for row in hall["table"]) for hall in halls)
        assert plan["holes"]["assigned"] + plan["holes"]["drawn"] == holes
        asked = [i for i in folder.items if i.subtype == "u3" and i.family == "F1"]
        assert plan["holes"]["assigned"] == len(asked) == wanted
        assert plan["contexts"]["F1"] == len(halls)
        answerable = Counter((i.band, i.position_bin) for i in folder.items if i.answerable)
        assert {
            (int(band), place): count
            for band, places in items["positions"].items()
            for place, count in places.items()
        } == answerable
        assert sum(items["gaps"]["combine"].values()) == 14 == sum(items["gaps"]["revise"].values())
        assert set(items["gaps"]["revise"]) == {"near", "mid", "far"}


def test_documents_state_the_rules_once_per_context(worlds):
    """규칙표의 칸(구멍은 빼고)은 그 장소의 첫 문서에, 상속 규칙은 집마다 첫 문서에 있다."""
    together = 0
    for folder in worlds.values():
        contexts = {context["context"]: context for context in folder.world["contexts"]}
        first = {}
        for index, label in enumerate(folder.labels["doc"]):
            for part in label.get("paragraphs") or [label]:
                first.setdefault(part["context"], (index, part["stmts"]))
        stated = Counter()
        for index, label in enumerate(folder.labels["doc"]):
            for stmt in label["stmts"]:
                if folder.statements[stmt]["kind"] in ("CELL", "RULE-INHERIT"):
                    stated[index] += 1
        for context, (index, stmts) in first.items():
            rules = [folder.statements[s] for s in stmts if s in folder.statements]
            rules = [s for s in rules if s["kind"] in ("CELL", "RULE-INHERIT")]
            assert stated.pop(index) == len(rules)
            if contexts[context]["family"] == "F2":
                assert [s["kind"] for s in rules] == ["RULE-INHERIT"]
            else:
                told = {(s["slots"]["role"], s["slots"]["verb"]) for s in rules}
                table = contexts[context]["table"]
                assert told == {(r["role"], r["verb"]) for r in table if not r["hidden"]}
        assert not stated
        mixed = sum(len(label.get("paragraphs") or [1]) > 1 for label in folder.labels["doc"])
        assert mixed <= 0.3 * len(folder.labels["doc"])
        together += mixed
    assert together  # 두 장소의 소식을 묶은 문서는 추첨이라 한 세계에는 없을 수 있다


def test_the_oracle_folder_is_for_the_owner_only(worlds):
    for folder in worlds.values():
        assert stat.S_IMODE((folder.path / "oracle").stat().st_mode) == 0o700
        assert (folder.path / "learner").is_dir()


# --- 학습용 재료와 봉인(기준 13) -------------------------------------------------------------


def _write_seal(folder: Path, name: str) -> tuple[Path, str]:
    manifest = {"purpose": f"test seal {name}, not a real cohort"}
    digest = hash_obj(manifest)
    record = {
        "schema_version": seal.SEAL_SCHEMA_VERSION, "manifest": manifest,
        "manifest_sha256": digest, "tag": "test/seal",
    }  # fmt: skip
    path = folder / f"{name}.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    return path, digest


def test_a_train_world_asks_no_order_question(train):
    unknown = Counter(
        (item.record.band, item.record.subtype)
        for item in train.items
        if item.record.type == "unknown"
    )
    assert {subtype[:2] for _, subtype in unknown} == {"u1", "u2", "u3"}
    assert Counter(band for band, _ in unknown.elements()) == {0: 4, 1: 3, 2: 3}
    assert {item.record.family for item in train.items} == {"F1", "F2"}
    assert {context["family"] for context in train.record["contexts"]} == {"F1", "F2"}
    assert len(train.items) == 66


def test_train_worlds_take_train_seeds_only(counter):
    with pytest.raises(ValueError, match="train seed range"):
        next(train_worlds(first_seeds("dev", 1), counter))


def test_the_materials_command_writes_the_contract_file(tmp_path, capsys, tokenizer, train):
    out = tmp_path / "materials"
    args = ["--split", "train", "--tokenizer", tokenizer, "--out", str(out)]
    assert command.main(["materials", *args, "--count", "1"]) == 0
    assert "1 worlds" in capsys.readouterr().out
    assert set(_files_of(out)) == {"split_materials.json"}
    record = files.read_split_materials(out / "split_materials.json")
    assert (record["split"], record["families"]) == ("train", ["F1", "F2"])
    assert record == material_record(load_split("train"), [train])
    in_stream = files.world_names(train.record)
    assert all(set(in_stream[kind]) <= set(record["names"][kind]) for kind in in_stream)


@pytest.mark.parametrize("name", ["generate", "materials"])
def test_sealed_needs_the_matching_seal(tmp_path, capsys, tokenizer, name):
    path, digest = _write_seal(tmp_path, "one")
    before = sorted(tmp_path.iterdir())
    more = ["--index", "0"] if name == "generate" else ["--count", "1"]
    args = [name, "--split", "sealed", "--tokenizer", tokenizer, *more]
    args += ["--out", str(tmp_path / "out")]
    for given in [
        ["--seal", str(tmp_path / "gone.json"), "--seal-hash", digest],
        ["--seal", str(path), "--seal-hash", "0" * 64],
        [],
    ]:
        assert command.main([*args, *given]) == 1
        assert "SEAL_INVALID" in capsys.readouterr().err
        assert sorted(tmp_path.iterdir()) == before


def test_sealed_materials_come_from_the_seeds_of_the_seal(tmp_path, tokenizer):
    path, digest = _write_seal(tmp_path, "one")
    out = tmp_path / "materials"
    args = ["--split", "sealed", "--seal", str(path), "--seal-hash", digest, "--count", "1"]
    assert command.main(["materials", *args, "--tokenizer", tokenizer, "--out", str(out)]) == 0
    record = files.read_split_materials(out / "split_materials.json")
    assert (record["split"], record["seed_ranges"]) == ("sealed", [])
    assert len(record["structure_hashes"]["world"]) == 1


@pytest.mark.parametrize(
    "args",
    [
        ["--split", "dev"],
        ["--split", "dev", "--index", "0"],
        ["--split", "dev", "--seed", "1000000", "--index", "0"],
        ["--split", "dev", "--seed", "1000000", "--seal", "x.json"],
        ["--split", "sealed", "--seed", "1"],
        ["--split", "sealed", "--index", "-1"],
    ],
)
def test_arguments_that_do_not_fit_the_split_are_refused(tmp_path, capsys, args):
    out = str(tmp_path / "out")
    with pytest.raises(SystemExit) as stopped:
        command.main(["generate", "--tokenizer", "t", "--out", out, *args])
    assert stopped.value.code == 2
    assert capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_a_sealed_world_belongs_to_its_seal(tmp_path, capsys, tokenizer):
    """시험용 봉인 둘로 확인한다. 실제 봉인이 아니다."""
    path, digest = _write_seal(tmp_path, "one")
    other, other_digest = _write_seal(tmp_path, "two")
    out = tmp_path / "sealed"
    args = ["--split", "sealed", "--index", "1", "--seal", str(path), "--seal-hash", digest]
    args += ["--tokenizer", tokenizer, "--out", str(out)]
    assert command.main(["generate", *args]) == 0
    assert capsys.readouterr().out.strip() == files.world_hash(out)
    assert files.validate_world_dir(out) == []
    manifest = files.read_world_manifest(out)
    assert manifest["seal"] == {"manifest_sha256": digest, "index": 1}
    assert manifest["seed"] == seal.derive_sealed_seed(digest, 1)
    assert manifest["parameters"]["seed_range"] is None
    seal.check_world_seal(manifest, seal.verify_seal(path, digest))
    with pytest.raises(SealError):
        seal.check_world_seal(manifest, seal.verify_seal(other, other_digest))

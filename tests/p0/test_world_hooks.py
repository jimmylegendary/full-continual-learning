"""확장 훅: 생성기 파일을 고치지 않고 렌더러, 표지, 출력 파일을 더한다(`fcl/bench/data/hooks.py`).

시험의 훅은 장소를 처음 부른 뒤의 F1 관측 조각 다섯에 하나를, 머리글에서 장소 이름을 뺀 글로
바꾼다. 세계는 시험용 tokenizer로 만든다.
"""

from __future__ import annotations

import dataclasses
import json
from collections import Counter

import pytest

from fcl.bench.data import render, writer
from fcl.bench.data.assemble import build_world
from fcl.bench.data.hooks import WorldHook, check_extra_path
from fcl.bench.data.render import Rendered, get_renderer, register_renderer
from fcl.bench.data.splits import first_seeds, load_split
from fcl.contracts import files
from tests.p0.test_world_generate import counter, worlds, write_folder  # noqa: F401

EXTRA_FILE = "oracle/hidden_places.json"


def _hidden_place(statements, *, day, **options) -> Rendered:
    whole = get_renderer("obs")(statements, day=day, **options)
    _, sentences = whole.text.split(" hall. ", 1)
    return Rendered(f"[Day {day}] {sentences}", whole.variants)


class HidePlaces(WorldHook):
    def __init__(self):
        self.seen = Counter()
        self.hidden = []

    def _chosen(self, piece) -> bool:
        late = piece.family == "F1" and not piece.first
        return piece.rendering == "obs" and late and piece.ordinal % 5 == 0

    def renderer(self, piece):
        return "hidden-place" if self._chosen(piece) else None

    def cue_hard(self, piece):
        return self._chosen(piece)

    def visit_world(self, world):
        self.seen["world"] += 1

    def visit_piece(self, world, piece):
        self.seen[piece.draft.rendering] += 1
        if piece.label["cue_hard"]:
            self.hidden.append(piece.piece.piece_id)

    def visit_item(self, world, item):
        self.seen["item"] += 1

    def extra_files(self, world):
        text = json.dumps({"world": world.world_id, "pieces": self.hidden})
        return {EXTRA_FILE: text.encode(), "hook_note.txt": b"a file at the top\n"}


@pytest.fixture(scope="module")
def hooked(counter, tmp_path_factory):  # noqa: F811
    renderers = dict(render._RENDERERS)
    register_renderer("hidden-place", _hidden_place)
    hook = HidePlaces()
    try:
        root = tmp_path_factory.mktemp("hooked")
        yield write_folder(root, "dev", first_seeds("dev", 1)[0], counter, hook=hook), hook
    finally:
        render._RENDERERS.clear()
        render._RENDERERS.update(renderers)


def test_a_hook_changes_texts_labels_and_files(hooked, worlds):  # noqa: F811
    folder, hook = hooked
    assert files.validate_world_dir(folder.path) == []
    labels = folder.labels["obs"]
    texts = {piece.piece_id: piece.text for piece in folder.streams["obs"]}
    hard = [label for label in labels if label["cue_hard"]]
    assert len(hard) >= 10
    for label in labels:
        header, place = texts[label["piece_id"]].split("] ")[0], _place(folder, label)
        assert header.startswith("[Day ")
        assert (f"] {place} h" in texts[label["piece_id"]]) == (not label["cue_hard"])
    assert not any(label["cue_hard"] for label in folder.labels["doc"])
    assert folder.audit["labels"]["obs"]["cue_hard"] == len(hard)
    # 짧아진 조각이 칸과 정답의 계산에 들어간다
    assert len(folder.items) == 66
    plain = worlds[folder.built.seed]
    assert files.world_hash(folder.path) != files.world_hash(plain.path)


def _place(folder, label) -> str:
    (place,) = {folder.statements[stmt]["slots"]["place"] for stmt in label["stmts"]}
    return place


def test_an_extra_file_is_part_of_the_world(hooked):
    folder, hook = hooked
    record = json.loads((folder.path / EXTRA_FILE).read_text(encoding="utf-8"))
    hard = [label["piece_id"] for label in folder.labels["obs"] if label["cue_hard"]]
    assert record == {"world": folder.world["world_id"], "pieces": hard}
    manifest = files.read_world_manifest(folder.path)
    assert {EXTRA_FILE, "hook_note.txt"} <= set(manifest["files"])


def test_every_piece_and_item_is_visited_once(hooked):
    folder, hook = hooked
    counts = {rendering: len(stream) for rendering, stream in folder.streams.items()}
    assert hook.seen == {"world": 1, "item": 66, **counts}


def test_a_draft_says_where_a_context_opens_and_returns(worlds):  # noqa: F811
    for folder in worlds.values():
        opened, left = set(), {}
        for index, piece in enumerate(folder.built.pieces["obs"]):
            (context,) = piece.draft.contexts
            assert piece.draft.first == (context not in opened)
            if piece.draft.returning and not left[context][1]:
                assert index - left[context][0] - 1 >= 8
            opened.add(context)
            left[context] = index, piece.draft.returning
        assert any(returning for _, returning in left.values())


def test_a_hook_that_does_nothing_leaves_the_world_hash(tmp_path, counter, worlds):  # noqa: F811
    (seed,) = first_seeds("dev", 1)
    folder = write_folder(tmp_path, "dev", seed, counter, hook=WorldHook())
    assert files.world_hash(folder.path) == files.world_hash(worlds[seed].path)


@pytest.mark.parametrize("name", ["oracle/pairs.jsonl", "oracle/a/b.json", "note.txt"])
def test_extra_files_go_to_the_oracle_or_the_top(name):
    assert check_extra_path(name) == name


@pytest.mark.parametrize(
    "name",
    [
        "learner/hint.json", "other/hint.json", "/tmp/hint.json", "../hint.json",
        "oracle/../learner/hint.json", "oracle//hint.json", "", "oracle", "learner",
        "oracle/items.jsonl", "oracle/item_basis.jsonl", "oracle/audit.json",
        "oracle/oracle_ctx/hint.json", "world_manifest.json", "token_counts.other.json",
    ],
)  # fmt: skip
def test_other_extra_paths_are_refused_before_anything_is_written(
    tmp_path, counter, worlds, name  # noqa: F811
):
    class Extra(WorldHook):
        def extra_files(self, world):
            return {name: b"x"}

    world = dataclasses.replace(next(iter(worlds.values())).built, hook=Extra())
    with pytest.raises(ValueError, match="extra file|the generator uses"):
        writer.write_world(world, counter, tmp_path / "out")
    assert list(tmp_path.iterdir()) == []


def test_an_unknown_renderer_stops_the_build(counter):  # noqa: F811
    class Unknown(WorldHook):
        def renderer(self, piece):
            return "not-registered"

    with pytest.raises(ValueError, match="no renderer named 'not-registered'"):
        build_world(load_split("dev"), first_seeds("dev", 1)[0], counter, hook=Unknown())

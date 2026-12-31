"""P1의 분할의 세계를 시험대의 생성기로 만들고, 검사하고, 다시 만들어 견준다.

시험용 소형 tokenizer로 만든 세계다. 세계 hash의 값은 적지 않는다: 생성기가 바뀌면 값도 바뀌는
것이 맞고, 여기서 보는 것은 같은 seed를 두 번 만들어 같다는 것이다.
"""

from __future__ import annotations

import ast
import dataclasses
import inspect
import json
import os
import shutil
import subprocess
import sys
from importlib.util import resolve_name
from pathlib import Path

import pytest

import fcl.model
from fcl.bench.data.writer import WorldFolderError
from fcl.bench.data.assemble import opaque_id
from fcl.contracts import files
from fcl.contracts.errors import BAD_REQUEST, LEDGER_MISMATCH, SEAL_INVALID
from fcl.contracts.seal import derive_sealed_seed
from fcl.model.data_ext import worlds
from fcl.model.data_ext.worlds import (
    READERS,
    check_same,
    check_world,
    make_world,
    replay,
    train_worlds,
)
from tests.contract import mini_worlds
from tests.p0.test_data_names import hand_counter
from tests.p1.contract.test_clocks import refused

ROOT = Path(__file__).resolve().parents[3]
MANIFEST = "world_manifest.json"


@pytest.fixture
def copy(made, tmp_path):
    """dev-A 1000000의 사본. 고쳐도 된다."""
    return Path(shutil.copytree(made["dev-A"].folder, tmp_path / "copy"))


def _edit(folder, **changes):
    """manifest의 칸을 바꾼다. 계약의 쓰기 함수를 지나지 않으므로 어긋난 것도 쓸 수 있다."""
    path = folder / MANIFEST
    record = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**record, **changes}), encoding="utf-8")


def _change_a_byte(path):
    data = bytearray(path.read_bytes())
    place = len(data) // 2
    data[place] = ord("x") if data[place] != ord("x") else ord("y")
    path.write_bytes(data)


# --- 만들기 ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "seed", "split", "band"),
    [
        ("dev-A", 1000000, "dev", "dev-A"),
        ("dev-B", 2000000, "dev", "dev-B"),
        ("train", 0, "train", "train"),
    ],
)
def test_a_made_world_is_the_one_asked_for(made, name, seed, split, band):
    world = made[name]
    manifest = json.loads((world.folder / MANIFEST).read_text(encoding="utf-8"))
    assert (manifest["split"], manifest["parameters"]["seed_range"]) == (split, band)
    assert (world.partition, world.seed, manifest["seed"]) == (name, seed, seed)
    assert world.world_id == manifest["world_id"]
    assert world.world_sha256 == manifest["world_sha256"]
    assert files.validate_world_dir(world.folder) == []


def test_the_record_of_a_made_world_cannot_be_changed(made):
    with pytest.raises(dataclasses.FrozenInstanceError):
        made["dev-A"].partition = "dev-B"


@pytest.mark.parametrize(
    ("name", "seed", "code"),
    [
        ("dev-A", 2000000, BAD_REQUEST),
        ("dev-B", 1000000, BAD_REQUEST),
        ("dev-A", 1000010, BAD_REQUEST),
        ("train", 1000000, BAD_REQUEST),
        ("dev-C", 1000000, BAD_REQUEST),
        ("sealed", 1, SEAL_INVALID),
    ],
)
def test_what_is_not_in_the_partition_is_not_made(counter, tmp_path, name, seed, code):
    with refused(code):
        make_world(name, seed, counter, tmp_path / "world")
    assert list(tmp_path.iterdir()) == []


def test_a_folder_that_exists_is_left_alone(counter, tmp_path):
    with pytest.raises(WorldFolderError):
        make_world("dev-A", 1000000, counter, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_make_world_checks_the_written_folder(counter, tmp_path, monkeypatch):
    calls = []

    def checked(folder, name, seed, used_counter):
        assert (folder / MANIFEST).is_file()
        calls.append((folder, name, seed, used_counter))
        return check_world(folder, name, seed, used_counter)

    monkeypatch.setattr(worlds, "check_world", checked)
    out = tmp_path / "world"
    assert make_world("dev-A", 1000000, counter, out).folder == out
    assert calls == [(out, "dev-A", 1000000, counter)]


# --- 청한 세계인가 ----------------------------------------------------------------------


def test_the_world_asked_for_is_accepted(made, counter):
    for world in made.values():
        manifest = check_world(world.folder, world.partition, world.seed, counter)
        assert manifest == check_world(world.folder, world.partition, world.seed)
        assert manifest == files.read_world_manifest(world.folder)


@pytest.mark.parametrize(
    ("name", "seed", "field"),
    [
        ("dev-B", 1000000, "parameters.seed_range: "),
        ("dev-A", 1000001, "seed: "),
        ("dev-A", 1000000.0, "seed: "),
        ("train", 1000000, "split: "),
    ],
)
def test_a_world_under_another_name_or_seed_is_refused(made, name, seed, field):
    with refused(LEDGER_MISMATCH, field) as caught:
        check_world(made["dev-A"].folder, name, seed)
    assert caught.value.message.startswith(field)


def test_a_world_of_another_generator_is_refused(copy):
    _edit(copy, generator_version="fcl-world-0.9")
    with refused(LEDGER_MISMATCH, "generator_version", "fcl-world-0.9"):
        check_world(copy, "dev-A", 1000000)


@pytest.mark.parametrize("name", ["learner/stream.obs.jsonl", "oracle/items.jsonl"])
def test_a_changed_file_is_refused(copy, name):
    _change_a_byte(copy / name)
    with refused(LEDGER_MISMATCH, "world_sha256"):
        check_world(copy, "dev-A", 1000000)


@pytest.mark.parametrize("change", ["digest", "missing", "extra"])
def test_a_changed_file_ledger_is_refused(copy, change):
    recorded = files.read_world_manifest(copy)["files"]
    name = files.CUTS_FILE
    if change == "digest":
        value = recorded[name]
        recorded[name] = ("0" if value[0] != "0" else "1") + value[1:]
    elif change == "missing":
        del recorded[name]
    else:
        recorded["extra.json"] = "0" * 64
    _edit(copy, files=recorded)
    with refused(LEDGER_MISMATCH, "files"):
        check_world(copy, "dev-A", 1000000)


def test_a_changed_manifest_world_id_is_refused(copy):
    _edit(copy, world_id="another-world")
    with refused(LEDGER_MISMATCH, "world_id"):
        check_world(copy, "dev-A", 1000000)


@pytest.mark.parametrize("name", [files.WORLD_FILE, files.ITEMS_FILE])
def test_a_different_world_id_in_a_rehashed_file_is_refused(copy, name):
    path = copy / name
    if name == files.WORLD_FILE:
        files.write_world(path, {**files.read_world(path), "world_id": "another-world"})
    else:
        first, *others = files.read_items(path)
        files.write_items(path, [dataclasses.replace(first, world_id="another-world"), *others])
    manifest = files.read_world_manifest(copy)
    keys = ("world_id", "generator_version", "parameters", "tokenizer", "seed", "split")
    files.write_world_manifest(copy, **{key: manifest[key] for key in keys})
    with refused(LEDGER_MISMATCH, "world_id"):
        check_world(copy, "dev-A", 1000000)


def test_a_world_of_another_tokenizer_is_refused(made, tmp_path):
    other = hand_counter(tmp_path / "other", (" the",))
    with refused(LEDGER_MISMATCH, "tokenizer"):
        check_world(made["dev-A"].folder, "dev-A", 1000000, other)


def _rewrite_manifest(folder, manifest):
    """시험 폴더의 manifest를 현재 파일 목록으로 다시 쓴다."""
    return files.write_world_manifest(
        folder,
        world_id=manifest["world_id"],
        generator_version=manifest["generator_version"],
        seed=manifest["seed"],
        split=manifest["split"],
        parameters=manifest["parameters"],
        tokenizer=manifest["tokenizer"],
    )


def test_a_generator_world_id_is_bound_to_its_seed(made, copy):
    manifest = files.read_world_manifest(copy)
    forged = "w-000000000000"
    files.write_world(copy / files.WORLD_FILE, {**files.read_world(copy / files.WORLD_FILE), "world_id": forged})
    items = files.read_items(copy / files.ITEMS_FILE)
    files.write_items(copy / files.ITEMS_FILE, [dataclasses.replace(item, world_id=forged) for item in items])
    manifest["world_id"] = forged
    _rewrite_manifest(copy, manifest)

    with refused(LEDGER_MISMATCH, "world_id"):
        check_world(copy, "dev-A", 1000000)
    assert made["dev-A"].world_id == f"w-{opaque_id(1000000, 'world')}"


@pytest.mark.parametrize(
    "name",
    [files.CUTS_FILE, files.ITEMS_FILE, files.WORLD_FILE, "oracle/item_basis.jsonl"],
    ids=["cuts", "items", "world", "item-basis"],
)
def test_a_missing_file_in_a_rehashed_world_is_refused_as_bad_request(made, copy, name):
    manifest = files.read_world_manifest(copy)
    (copy / name).unlink()
    _rewrite_manifest(copy, manifest)

    with refused(BAD_REQUEST, name):
        check_world(copy, "dev-A", 1000000)


def test_a_validator_io_failure_is_a_contract_error(copy, monkeypatch):
    def fail(_):
        raise OSError("validator could not read the world")

    monkeypatch.setattr(files, "validate_world_dir", fail)
    with refused(BAD_REQUEST, "world"):
        check_world(copy, "dev-A", 1000000)


def test_a_huge_requested_seed_is_a_contract_error(copy):
    with refused(LEDGER_MISMATCH, "seed"):
        check_world(copy, "dev-A", 10 ** 5000)


def test_a_world_made_by_hand_is_refused(tmp_path):
    mini_worlds.write_ex_f1(tmp_path / "hand")
    with refused(LEDGER_MISMATCH, "seed"):
        check_world(tmp_path / "hand", "dev-A", 1000000)
    # seed까지 맞춰 적어도 대역의 이름이 없다
    _edit(tmp_path / "hand", seed=1000000)
    with refused(LEDGER_MISMATCH, "seed_range"):
        check_world(tmp_path / "hand", "dev-A", 1000000)


def test_an_unknown_name_is_refused(made):
    with refused(BAD_REQUEST, "dev-C"):
        check_world(made["dev-A"].folder, "dev-C", 1000000)
    with refused(SEAL_INVALID):
        check_world(made["dev-A"].folder, "sealed", 1000000)


# --- 봉인 ---------------------------------------------------------------------------

SEAL = {"manifest_sha256": "ab" * 32, "index": 0}


def _seal_properly(folder):
    record = files.read_world_manifest(folder)
    keep = ("world_id", "generator_version", "parameters", "tokenizer")
    files.write_world_manifest(
        folder,
        **{key: record[key] for key in keep},
        seed=derive_sealed_seed(SEAL["manifest_sha256"], SEAL["index"]),
        split="sealed",
        seal=SEAL,
    )
    assert files.read_world_manifest(folder)["split"] == "sealed"


@pytest.mark.parametrize("bare", [False, True], ids=["whole", "manifest-only"])
@pytest.mark.parametrize(
    "seal",
    [
        pytest.param(_seal_properly, id="sealed"),
        pytest.param(lambda folder: _edit(folder, split="sealed"), id="split-only"),
        pytest.param(lambda folder: _edit(folder, seal=SEAL), id="seal-only"),
        pytest.param(lambda folder: _edit(folder, split="sealed", seal=SEAL), id="other-seed"),
    ],
)
def test_a_sealed_world_is_refused_before_anything_else_is_read(copy, seal, bare):
    seal(copy)
    if bare:
        shutil.rmtree(copy / "learner")
        shutil.rmtree(copy / "oracle")
    with refused(SEAL_INVALID, "sealed"):
        check_world(copy, "dev-A", 1000000)


@pytest.mark.parametrize("mark", [{"split": "sealed"}, {"seal": SEAL}])
@pytest.mark.parametrize("sealed_first", [True, False])
def test_check_same_refuses_either_sealed_folder_before_hashing(
    made, copy, mark, sealed_first, monkeypatch,
):
    _edit(copy, **mark)

    def unexpected_hash(_):
        pytest.fail("a file was hashed before both manifests were checked")

    monkeypatch.setattr(files, "file_hashes", unexpected_hash)
    open_folder = made["dev-A"].folder
    pair = (copy, open_folder) if sealed_first else (open_folder, copy)
    with refused(SEAL_INVALID, "sealed"):
        check_same(*pair)


def test_check_same_accepts_a_hand_made_dev_world(tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    mini_worlds.write_ex_f1(first)
    shutil.copytree(first, second)
    assert check_same(first, second) is None


# --- 다시 만들기 ------------------------------------------------------------------------


@pytest.mark.parametrize(("name", "seed"), [("dev-A", 1000000), ("train", 0)])
def test_the_same_seed_gives_the_same_world(made, counter, tmp_path, name, seed):
    assert replay(name, seed, counter, tmp_path / "replay") == made[name].world_sha256


def test_replay_compares_the_two_written_folders(made, counter, tmp_path, monkeypatch):
    calls = []

    def compared(first, second):
        calls.append((first, second))
        check_same(first, second)

    monkeypatch.setattr(worlds, "check_same", compared)
    out = tmp_path / "replay"
    assert replay("dev-A", 1000000, counter, out) == made["dev-A"].world_sha256
    assert calls == [(out / "first", out / "second")]


def test_a_replay_needs_a_new_folder(counter, tmp_path):
    with pytest.raises(WorldFolderError):
        replay("dev-A", 1000000, counter, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_the_world_does_not_depend_on_the_hash_seed_of_python(made, tokenizer_folder, tmp_path):
    program = (
        "import sys\n"
        "from fcl.bench.data.tokens import TokenCounter\n"
        "from fcl.model.data_ext.worlds import make_world\n"
        "world = make_world('dev-A', 1000000, TokenCounter(sys.argv[1]), sys.argv[2])\n"
        "print(world.world_sha256)\n"
    )
    found = [
        subprocess.run(
            [sys.executable, "-c", program, str(tokenizer_folder), str(tmp_path / seed)],
            cwd=ROOT, env={**os.environ, "PYTHONHASHSEED": seed},
            capture_output=True, text=True, check=True,
        ).stdout
        for seed in ("0", "1")
    ]  # fmt: skip
    assert found[0] == found[1] == made["dev-A"].world_sha256 + "\n"
    check_same(tmp_path / "0", tmp_path / "1")


@pytest.mark.parametrize("change", [_change_a_byte, Path.unlink], ids=["changed", "missing"])
@pytest.mark.parametrize(
    "name", ["learner/cuts.json", "oracle/world.json", MANIFEST, "token_counts.other.json"]
)
def test_two_folders_that_differ_in_one_file_are_refused(made, copy, tmp_path, name, change):
    whole = Path(shutil.copytree(made["dev-A"].folder, tmp_path / "whole"))
    for folder in (whole, copy):
        (folder / "token_counts.other.json").write_text('{"pieces":{}}', encoding="utf-8")
    assert check_same(whole, copy) is None
    change(copy / name)
    for pair in ((whole, copy), (copy, whole)):
        with refused(LEDGER_MISMATCH, name):
            check_same(*pair)


# --- 학습의 재료 ------------------------------------------------------------------------


def test_the_train_worlds_come_in_order(counter):
    worlds = list(train_worlds(2, counter))
    assert [(world.seed, world.split) for world in worlds] == [(0, "train"), (1, "train")]
    assert [world.seed for world in train_worlds(1, counter, start=1)] == [1]


def test_the_last_train_seed_may_be_asked_for(counter):
    assert iter(train_worlds(1, counter, start=999999))  # 세계는 꺼낼 때 만든다


@pytest.mark.parametrize(
    ("count", "start"),
    [(2, 999999), (0, 0), (-1, 0), (True, 0), (1.0, 0), (1, -1), (1, True), (1, 1000000)],
)
def test_other_train_worlds_are_refused_at_the_call(counter, count, start):
    with refused(BAD_REQUEST):
        train_worlds(count, counter, start=start)  # 꺼내지 않는다


def test_no_argument_chooses_the_split():
    assert list(inspect.signature(train_worlds).parameters) == ["count", "counter", "start"]


# --- 정답을 읽는 자리 --------------------------------------------------------------------

PACKAGE = Path(fcl.model.__file__).parent
DATA_EXT = "fcl.model.data_ext"
ANSWER_READS = (
    DATA_EXT,
    "fcl.bench.audit.load.load_world",
    "fcl.bench.audit.worlds.audit_world",
    "fcl.bench.audit.worlds.load_world",
    "fcl.bench.data.assemble.build_world",
    "fcl.bench.data.basis.read_item_basis",
    "fcl.bench.data.materials.train_worlds",
)


def _argument(call, index, keyword):
    positional = call.args[index] if index < len(call.args) else None
    return next((arg.value for arg in call.keywords if arg.arg == keyword), positional)


def _reference(node, aliases, package):
    if isinstance(node, ast.Name):
        return aliases.get(node.id, node.id)
    if isinstance(node, ast.Attribute):
        if base := _reference(node.value, aliases, package):
            return f"{base}.{node.attr}"
    if isinstance(node, ast.Call):
        called = _reference(node.func, aliases, package)
        if called not in ("importlib.import_module", "import_module", "builtins.__import__", "__import__"):
            return called
        name = _argument(node, 0, "name")
        if not isinstance(name, ast.Constant) or not isinstance(name.value, str):
            return None
        if called in ("builtins.__import__", "__import__"):
            level = _argument(node, 4, "level")
            if not isinstance(level, ast.Constant) or type(level.value) is not int:
                return name.value if not name.value.startswith(".") and level is None else None
            if level.value == 0:
                return name.value if not name.value.startswith(".") else None
            relative = name.value if name.value.startswith(".") else "." * level.value + name.value
            return resolve_name(relative, package)
        if not name.value.startswith("."):
            return name.value
        target_package = _argument(node, 1, "package")
        if isinstance(target_package, ast.Constant) and isinstance(target_package.value, str):
            return resolve_name(name.value, target_package.value) if target_package.value else None
        if isinstance(target_package, ast.Name) and target_package.id == "__package__":
            return resolve_name(name.value, package)
    return None


def _references(source: str, package: str) -> set[str]:
    """가져온 이름과 직접 참조를 찾는다. 실행 중에 생기는 이름이나 파일 읽기는 볼 수 없다."""
    class Bindings(ast.NodeVisitor):
        def __init__(self):
            self.names = set()
            self.globals = set()
            self.nonlocals = set()

        def visit_Name(self, node):
            if isinstance(node.ctx, (ast.Store, ast.Del)):
                self.names.add(node.id)

        def visit_Import(self, node):
            for alias in node.names:
                self.names.add(alias.asname or alias.name.split(".", 1)[0])

        def visit_ImportFrom(self, node):
            for alias in node.names:
                if alias.name != "*":
                    self.names.add(alias.asname or alias.name)

        def visit_FunctionDef(self, node):
            self.names.add(node.name)

        visit_AsyncFunctionDef = visit_FunctionDef

        def visit_ClassDef(self, node):
            self.names.add(node.name)

        def visit_Lambda(self, node):
            return

        def visit_ListComp(self, node):
            return

        visit_SetComp = visit_ListComp
        visit_DictComp = visit_ListComp
        visit_GeneratorExp = visit_ListComp

        def visit_ExceptHandler(self, node):
            if node.name:
                self.names.add(node.name)
            if node.type:
                self.visit(node.type)
            for statement in node.body:
                self.visit(statement)

        def visit_Global(self, node):
            self.globals.update(node.names)

        def visit_Nonlocal(self, node):
            self.nonlocals.update(node.names)

    class Reader(ast.NodeVisitor):
        def __init__(
            self,
            aliases: dict[str, str | None] | None = None,
            found=None,
            callable_aliases: dict[str, str | None] | None = None,
        ):
            self.aliases: dict[str, str | None] = {} if aliases is None else aliases
            self.callable_aliases = self.aliases if callable_aliases is None else callable_aliases
            self.found: set[str] = set() if found is None else found
            self.deferred: list[ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda] = []
            self.callables: dict[str, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda] = {}
            self.scanned: dict[ast.AST, tuple[tuple[str, str | None], ...]] = {}

        def scan_body(self, body, process_deferred=True):
            for node in body:
                self.visit(node)
            if process_deferred:
                self.scan_deferred()

        def scan_deferred(self):
            for node in self.deferred:
                self.scan_callable(node)

        def visit_Module(self, node):
            self.scan_body(node.body)

        def visit_Import(self, node):
            for alias in node.names:
                self.found.add(alias.name)
                bound = alias.name.split(".", 1)[0]
                name = alias.asname or bound
                self.aliases[name] = alias.name if alias.asname else bound
                self.callables.pop(name, None)

        def visit_ImportFrom(self, node):
            base = resolve_name("." * node.level + (node.module or ""), package)
            self.found.add(base)
            for alias in node.names:
                qualified = f"{base}.{alias.name}"
                self.found.add(qualified)
                name = alias.asname or alias.name
                self.aliases[name] = qualified
                self.callables.pop(name, None)

        def visit_Assign(self, node):
            self.visit(node.value)
            value = self.aliases.get(node.value.id) if isinstance(node.value, ast.Name) else None
            if (
                isinstance(node.value, ast.Name)
                and node.value.id == "__import__"
                and node.value.id not in self.aliases
            ):
                value = "__import__"
            callable_node = None
            if isinstance(node.value, ast.Lambda):
                callable_node = node.value
            elif isinstance(node.value, ast.Name):
                callable_node = self.callables.get(node.value.id)
            for target in node.targets:
                if isinstance(target, ast.Name):
                    self.aliases[target.id] = value
                    if callable_node is None:
                        self.callables.pop(target.id, None)
                    else:
                        self.callables[target.id] = callable_node
                else:
                    self.visit(target)

        def visit_Attribute(self, node):
            if name := _reference(node, self.aliases, package):
                self.found.add(name)
            self.generic_visit(node)

        def visit_Call(self, node):
            if name := _reference(node, self.aliases, package):
                self.found.add(name)
            self.generic_visit(node)
            if isinstance(node.func, ast.Name) and (function := self.callables.get(node.func.id)):
                self.scan_callable(function)
            elif isinstance(node.func, ast.Lambda):
                self.scan_callable(node.func)

        def _visit_function_header(self, node):
            for decorator in node.decorator_list:
                self.visit(decorator)
            for value in (*node.args.defaults, *(v for v in node.args.kw_defaults if v is not None)):
                self.visit(value)
            for argument in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs):
                if argument.annotation is not None:
                    self.visit(argument.annotation)
            if node.args.vararg and node.args.vararg.annotation is not None:
                self.visit(node.args.vararg.annotation)
            if node.args.kwarg and node.args.kwarg.annotation is not None:
                self.visit(node.args.kwarg.annotation)
            if node.returns is not None:
                self.visit(node.returns)

        def visit_FunctionDef(self, node):
            self._visit_function_header(node)
            self.aliases[node.name] = None
            self.callables[node.name] = node
            self.deferred.append(node)

        visit_AsyncFunctionDef = visit_FunctionDef

        def visit_ClassDef(self, node):
            for decorator in node.decorator_list:
                self.visit(decorator)
            for base in node.bases:
                self.visit(base)
            for keyword in node.keywords:
                self.visit(keyword.value)
            child = Reader(dict(self.aliases), self.found, self.callable_aliases)
            child.scan_body(node.body, process_deferred=False)
            self.deferred.extend(child.deferred)
            self.aliases[node.name] = None
            self.callables.pop(node.name, None)

        def _local_names(self, node):
            bindings = Bindings()
            for statement in node.body:
                bindings.visit(statement)
            args = node.args
            names = bindings.names - bindings.globals - bindings.nonlocals
            names.update(self._argument_names(args))
            return names

        @staticmethod
        def _argument_names(arguments):
            return {node.arg for node in ast.iter_child_nodes(arguments) if isinstance(node, ast.arg)}

        def scan_scope(self, body, local_names=(), outer_aliases=None):
            aliases = dict(self.callable_aliases if outer_aliases is None else outer_aliases)
            aliases.update({name: None for name in local_names})
            child = Reader(aliases, self.found)
            if isinstance(body, list):
                child.scan_body(body)
            else:
                child.visit(body)
                child.scan_deferred()

        def scan_callable(self, node):
            snapshot = tuple(sorted(self.aliases.items()))
            if self.scanned.get(node) == snapshot:
                return
            self.scanned[node] = snapshot
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.scan_scope(node.body, self._local_names(node), self.callable_aliases)
            else:
                self.scan_scope(node.body, self._argument_names(node.args), self.callable_aliases)

        def visit_Lambda(self, node):
            for value in (*node.args.defaults, *(v for v in node.args.kw_defaults if v is not None)):
                self.visit(value)
            self.deferred.append(node)

        def _shadow_target(self, node):
            if isinstance(node, ast.Name):
                self.aliases[node.id] = None
                self.callables.pop(node.id, None)
            elif isinstance(node, (ast.Tuple, ast.List)):
                for item in node.elts:
                    self._shadow_target(item)
            elif isinstance(node, ast.Starred):
                self._shadow_target(node.value)
            else:
                self.visit(node)

        def _visit_comprehension(self, node):
            generators = node.generators
            if not generators:
                return
            self.visit(generators[0].iter)
            child = Reader(dict(self.aliases), self.found)
            for index, generator in enumerate(generators):
                if index:
                    child.visit(generator.iter)
                child._shadow_target(generator.target)
                for condition in generator.ifs:
                    child.visit(condition)
            if isinstance(node, ast.DictComp):
                child.visit(node.key)
                child.visit(node.value)
            else:
                child.visit(node.elt)
            child.scan_deferred()

        def visit_ListComp(self, node):
            self._visit_comprehension(node)

        visit_SetComp = visit_ListComp
        visit_DictComp = visit_ListComp
        visit_GeneratorExp = visit_ListComp

    reader = Reader()
    reader.visit(ast.parse(source))
    return reader.found


def _reads(source: str, package: str, *targets: str) -> bool:
    """글이 `targets`의 모듈이나 함수를 직접 가져오거나 참조하는가."""
    return any(
        name == target or name.startswith(f"{target}.")
        for name in _references(source, package)
        for target in targets
    )


def _modules() -> dict[str, tuple[str, str]]:
    """fcl/model 아래의 모든 모듈. {이름: (글, 그 모듈이 든 package)}."""
    found = {}
    for path in sorted(PACKAGE.rglob("*.py")):
        package = ".".join(("fcl", "model", *path.parent.relative_to(PACKAGE).parts))
        name = package if path.stem == "__init__" else f"{package}.{path.stem}"
        found[name] = path.read_text(encoding="utf-8"), package
    return found


@pytest.mark.parametrize(
    "source",
    [
        "import fcl.model.data_ext.worlds",
        "from fcl.model.data_ext import worlds",
        "from fcl.model import data_ext",
        "from ..data_ext import worlds",
        "from .. import data_ext",
        "def late():\n    from fcl.model.data_ext.worlds import train_worlds",
        "importlib.import_module('fcl.model.data_ext.worlds')",
        "importlib.import_module(name='fcl.model.data_ext.worlds')",
        "importlib.import_module('.report', package='fcl.model.data_ext')",
        "importlib.import_module('.report', 'fcl.model.data_ext')",
        "import importlib as il\nil.import_module('fcl.model.data_ext.worlds')",
        "from importlib import import_module as im\nim(name='fcl.model.data_ext.report')",
    ],
)
def test_the_scan_sees_a_reader(source):
    assert _reads(source, "fcl.model.groups", DATA_EXT)


@pytest.mark.parametrize(
    "source",
    [
        "from fcl.model.contracts import arms",
        "from . import data_ext",  # fcl.model.groups.data_ext
        "import fcl.model.data_extra",
        "importlib.import_module('pathlib', 'fcl.model.data_ext')",
        "import importlib as il\nclass Other:\n    def import_module(self, name):\n        return name\nil = Other()\nw = il.import_module('fcl.model.data_ext.worlds')",
        "text = 'fcl.model.data_ext'",
    ],
)
def test_the_scan_leaves_others_alone(source):
    assert not _reads(source, "fcl.model.groups", DATA_EXT)


@pytest.mark.parametrize(
    "source",
    [
        "from fcl.bench.audit.worlds import audit_world as audit\naudit(path, counter)",
        "from fcl.bench.audit import worlds as w\nw.audit_world(path, counter)",
        "import fcl.bench.audit.worlds\nfcl.bench.audit.worlds.audit_world(path, counter)",
        "from fcl.bench.audit.load import load_world",
        "from fcl.bench.data import materials\nmaterials.train_worlds(seeds, counter)",
        "import importlib as il\nil.import_module('fcl.bench.audit.worlds').audit_world(path, c)",
    ],
)
def test_the_scan_sees_direct_answer_readers(source):
    assert _reads(source, "fcl.model.groups", *ANSWER_READS)


@pytest.mark.parametrize(
    "source",
    [
        "import importlib as il\ndef unrelated():\n    il = None\nw = il.import_module('fcl.model.data_ext.worlds')",
        "def load():\n    return il.import_module('fcl.model.data_ext.worlds')\nimport importlib as il\nw = load()",
        "import importlib as il\ndef load():\n    return il.import_module('fcl.model.data_ext.worlds')\nw = load()\nimport pathlib as il",
        "import importlib as il\nload = lambda: il.import_module('fcl.model.data_ext.worlds')\nreader = load\nw = reader()\nimport pathlib as il",
        "import importlib as il\nw = (lambda: il.import_module('fcl.model.data_ext.worlds'))()\nimport pathlib as il",
    ],
    ids=[
        "function-local-shadow",
        "late-module-alias",
        "call-before-alias-rebinding",
        "lambda-assignment-and-name-alias-before-rebinding",
        "immediate-lambda-call-before-rebinding",
    ],
)
def test_the_scan_sees_answer_readers_across_scopes(source):
    assert _reads(source, "fcl.model.groups", *ANSWER_READS)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            "import importlib as il\nclass Local:\n    il = None\nw = il.import_module('fcl.model.data_ext.worlds')",
            True,
        ),
        (
            "import importlib as il\nclass Local:\n    il = None\n    w = il.import_module('fcl.model.data_ext.worlds')",
            False,
        ),
        (
            "import importlib as il\nclass Local:\n    il = None\n    def load():\n        return il.import_module('fcl.model.data_ext.worlds')\n    w = load()\nimport pathlib as il",
            True,
        ),
        (
            "import importlib as il\n[w for il in values]\nw = il.import_module('fcl.model.data_ext.worlds')",
            True,
        ),
        (
            "import importlib as il\nresult = [il.import_module('fcl.model.data_ext.worlds') for il in values]",
            False,
        ),
        (
            "def outer():\n    def load():\n        return il.import_module('fcl.model.data_ext.worlds')\n    import importlib as il\n    return load()",
            True,
        ),
        (
            "import importlib as il\nclass Other:\n    def import_module(self, name):\n        return name\ndef load():\n    return il.import_module('fcl.model.data_ext.worlds')\nil = Other()\nw = load()",
            False,
        ),
    ],
    ids=[
        "class-scope-does-not-rebind-module",
        "class-binding-shadows-later-class-use",
        "method-skips-class-local-binding",
        "comprehension-target-does-not-rebind-module",
        "comprehension-target-shadows-use",
        "nested-function-sees-late-enclosing-alias",
        "deferred-function-sees-fake-object-rebinding",
    ],
)
def test_the_scan_respects_scope_local_bindings(source, expected):
    assert _reads(source, "fcl.model.groups", *ANSWER_READS) is expected


@pytest.mark.parametrize(
    "source",
    [
        "import importlib as il\nw=il.import_module('fcl.model.data_ext.worlds')\nimport pathlib as il",
        "import importlib\nlib=importlib\nw=lib.import_module('fcl.model.data_ext.worlds')",
        "w=__import__('data_ext',globals(),locals(),fromlist=['worlds'],level=2)",
    ],
    ids=["alias-rebound-after-use", "assignment-alias", "relative-import-level"],
)
def test_the_scan_sees_the_three_previously_missed_readers(source):
    assert _reads(source, "fcl.model.groups", *ANSWER_READS)


def test_the_scan_sees_a_reader_before_same_line_alias_rebinding():
    source = (
        "import importlib as il\n"
        "w=il.import_module('fcl.model.data_ext.worlds'); import pathlib as il"
    )
    assert _reads(source, "fcl.model.groups", *ANSWER_READS)


def test_the_scan_resolves_positional_relative_import_level():
    source = "w=__import__('data_ext',globals(),locals(),['worlds'],2)"
    assert _reads(source, "fcl.model.groups", *ANSWER_READS)


def test_the_scan_allows_a_type_without_answers():
    assert not _reads(
        "from fcl.bench.audit.worlds import WorldAudit", "fcl.model.groups", *ANSWER_READS,
    )


def test_only_the_readers_import_the_materials():
    modules = _modules()
    assert {"fcl.model", "fcl.model.contracts.arms", "fcl.model.data_ext.worlds"} <= set(modules)
    found = [
        name
        for name, (source, package) in modules.items()
        if not f"{name}.".startswith(f"{DATA_EXT}.") and _reads(source, package, *ANSWER_READS)
    ]
    assert READERS == ()
    assert found == sorted(READERS)


def test_the_materials_do_not_import_the_runtime_or_the_groups():
    own = {name: at for name, at in _modules().items() if f"{name}.".startswith(f"{DATA_EXT}.")}
    assert len(own) >= 3
    for name, (source, package) in own.items():
        for target in ("fcl.runtime", "fcl.model.groups", "experiments", "tests"):
            assert not _reads(source, package, target), (name, target)


def test_importing_the_module_does_not_load_heavy_modules():
    program = (
        "import sys, fcl.model.data_ext.worlds; "
        "print([n for n in ('torch', 'transformers', 'numpy') if n in sys.modules])"
    )
    done = subprocess.run(
        [sys.executable, "-c", program], cwd=ROOT, capture_output=True, text=True, check=True
    )
    assert done.stdout == "[]\n"

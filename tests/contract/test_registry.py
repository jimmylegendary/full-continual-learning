"""등록표: 군, arm, 확장 명령. 그리고 계약 모듈이 구현 쪽을 import하지 않는다는 검사."""

from __future__ import annotations

import ast
import inspect
import os
import subprocess
import sys
from pathlib import Path

import pytest

import fcl.contracts
from fcl.bench.arms import manifest as arm_manifest
from fcl.contracts import canon, protocol, registry
from fcl.contracts.adapter import GroupAdapter
from fcl.contracts.errors import ContractError
from fcl.contracts.registry import Command


class PartialAdapter(GroupAdapter):
    """불러오기만 시험한다. 메서드가 없어 객체를 만들 수 없다."""


def command_main(argv):
    return len(argv)


HERE = "tests.contract.test_registry"


def _code(call):
    with pytest.raises(ContractError) as caught:
        call()
    return caught.value.code


# --- 군 ---------------------------------------------------------------------------


def test_transformer_is_a_string_path():
    path = registry.group_adapter_path("transformer")
    assert path == "fcl.bench.arms.adapter:TransformerAdapter"


@pytest.mark.parametrize("group", ["melete"])
def test_later_groups_say_when(group):
    for call in (registry.group_adapter_path, registry.load_group_adapter):
        with pytest.raises(ContractError, match="P1부터") as caught:
            call(group)
        assert caught.value.code == "GROUP_NOT_AVAILABLE"


def test_hope_is_registered_as_a_lazily_loaded_adapter():
    assert registry.group_adapter_path("hope") == "fcl.model.groups.hope:HopeAdapter"
    adapter = registry.load_group_adapter("hope")
    assert (adapter.__module__, adapter.__name__) == ("fcl.model.groups.hope", "HopeAdapter")
    registry.check_arm("hope", "hope-nosleep")
    assert registry.PLANNED_GROUPS == {"melete": "P1"}


@pytest.mark.parametrize("group", ["", "mamba", "Transformer", "transformer "])
def test_an_unknown_group_is_another_error(group):
    assert _code(lambda: registry.group_adapter_path(group)) == "BAD_REQUEST"


def test_the_table_can_be_given():
    table = {"hope": f"{HERE}:PartialAdapter"}
    assert registry.load_group_adapter("hope", table) is PartialAdapter
    assert _code(lambda: registry.load_group_adapter("transformer", table)) == "BAD_REQUEST"


@pytest.mark.parametrize(
    "path",
    [
        "no.such.module:X",
        f"{HERE}:NoSuchName",
        HERE,  # 이름이 없다
        f"{HERE}:command_main",  # 군 어댑터가 아니다
        f"{HERE}:HERE",
    ],
)
def test_a_broken_entry_is_an_internal_error(path):
    assert _code(lambda: registry.load_group_adapter("x", {"x": path})) == "INTERNAL"


def test_only_arguments_change_the_table():
    tree = ast.parse(inspect.getsource(registry))
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    assert not names & {"os", "sys", "environ", "getenv", "argv"}


# --- arm --------------------------------------------------------------------------


OPEN_TRANSFORMER_ARMS = (
    "base", "ctx-full", "ctx-compact", "rag", "oracle-ctx", "oracle-ctx+k", "oracle-ctx-fill",
)  # fmt: skip


@pytest.mark.parametrize("arm", OPEN_TRANSFORMER_ARMS)
def test_open_arms_have_implementations(arm):
    registry.check_arm("transformer", arm)
    assert arm in arm_manifest.ARM_MODULES
    assert arm_manifest.arm_module(arm) is arm_manifest.ARM_MODULES[arm]


@pytest.mark.parametrize(
    "arm", ["np0", "agent", "base-agent", "np1", "np2", "insight", "concept", "ctx-trunc"]
)  # fmt: skip
def test_later_arms_say_when(arm):
    with pytest.raises(ContractError, match="P0-2부터") as caught:
        registry.check_arm("transformer", arm)
    assert caught.value.code == "ARM_NOT_AVAILABLE"


def test_unknown_arms():
    assert _code(lambda: registry.check_arm("transformer", "ctx")) == "BAD_REQUEST"
    assert _code(lambda: registry.check_arm("hope", "base")) == "BAD_REQUEST"
    registry.check_arm("hope", "hope", {"hope": {"hope": None}})


# docs/18 §4와 실행 행렬, docs/09의 절제 arm, docs/21의 적응 arm에서 손으로 옮긴 41개.
TRANSFORMER_NOW = OPEN_TRANSFORMER_ARMS
TRANSFORMER_P0_2 = (
    "np0", "agent", "base-agent", "np1", "np2", "insight", "concept", "ctx-trunc",
)  # fmt: skip
TRANSFORMER_P1 = (
    "ctx-full-adapt", "rag-adapt", "ft-full", "ft-lora", "ft-replay", "ft-full-adapt",
    "ft-lora-adapt", "ft-replay-adapt",
)  # fmt: skip
HOPE_ARMS = ("hope", "hope-nosleep")
MELETE_ARMS = (
    "mel-full", "mel-alwayswrite", "mel-fixdepth", "mel-lexroute", "mel-noask", "mel-nosleep",
    "mel-nostore", "mel-nostore-cap", "mel-noswitch", "mel-oracle", "mel-randalloc",
    "mel-randdelta", "mel-randjudge", "mel-revalloc", "mel-untrained", "replay-only",
)  # fmt: skip
ALL_ARMS = (
    *TRANSFORMER_NOW, *TRANSFORMER_P0_2, *TRANSFORMER_P1, *HOPE_ARMS, *MELETE_ARMS,
)


def test_the_table_holds_the_forty_one_arm_names_once():
    names = [name for arms in registry.ARMS.values() for name in arms]
    assert len(ALL_ARMS) == 41
    assert len(names) == len(set(names)) == 41
    assert set(names) == set(ALL_ARMS)


def test_the_group_of_an_arm_follows_its_name():
    assert set(registry.ARMS) == {"transformer", "hope", "melete"}
    assert set(registry.ARMS["hope"]) == set(HOPE_ARMS)
    assert set(registry.ARMS["melete"]) == set(MELETE_ARMS)
    assert set(registry.ARMS["transformer"]) == {
        *TRANSFORMER_NOW, *TRANSFORMER_P0_2, *TRANSFORMER_P1
    }
    # replay-only는 mel-로 시작하지 않고 mel-full 세션 안에서 도는 대조다.
    assert {name for name in registry.ARMS["melete"] if not name.startswith("mel-")} == {
        "replay-only"
    }


def test_replay_only_is_a_control_for_melete_from_p1():
    with pytest.raises(ContractError, match="P1부터") as caught:
        registry.check_arm("melete", "replay-only")
    assert caught.value.code == "ARM_NOT_AVAILABLE"


def test_each_arm_says_from_which_phase_on_it_can_be_there():
    phases = {
        name: phase for arms in registry.ARMS.values() for name, phase in arms.items()
    }
    expected = dict.fromkeys(TRANSFORMER_NOW)
    expected |= dict.fromkeys(TRANSFORMER_P0_2, "P0-2")
    expected |= dict.fromkeys((*TRANSFORMER_P1, "hope", *MELETE_ARMS), "P1")
    expected["hope-nosleep"] = None
    assert phases == expected


@pytest.mark.parametrize(
    "group, arm",
    [("transformer", a) for a in (*TRANSFORMER_P0_2, *TRANSFORMER_P1)]
    + [("hope", "hope")]
    + [("melete", a) for a in MELETE_ARMS],
)
def test_closed_arms_are_unavailable(group, arm):
    with pytest.raises(ContractError) as caught:
        registry.check_arm(group, arm)
    assert caught.value.code == "ARM_NOT_AVAILABLE"


def test_manifest_lists_exactly_the_open_transformer_arms():
    open_arms = {
        name for name, phase in registry.ARMS["transformer"].items() if phase is None
    }
    assert open_arms == set(OPEN_TRANSFORMER_ARMS)
    assert set(arm_manifest.ARM_MODULES) == open_arms


def test_every_arm_name_fits_the_protocol():
    check = canon.compile_schema(protocol.OPS["session_start"].payload["properties"]["arm"])
    for name in ALL_ARMS:
        assert check.is_valid(name), name


# --- 확장 명령 ----------------------------------------------------------------------


def test_commands_are_registered_the_same_way():
    assert registry.COMMANDS == {"fcl": {}, "fcl-eval": {}}
    table = {"fcl": {"train": Command(f"{HERE}:command_main", "학습")}}
    assert registry.load_command("fcl", "train", table)(["outer", "--seed", "1"]) == 3
    assert _code(lambda: registry.load_command("fcl", "train")) == "BAD_REQUEST"
    assert _code(lambda: registry.load_command("fcl-eval", "train", table)) == "BAD_REQUEST"
    broken = {"fcl": {"train": Command(f"{HERE}:HERE", "")}}
    assert _code(lambda: registry.load_command("fcl", "train", broken)) == "INTERNAL"


# --- import의 방향 (docs/22 §1) -------------------------------------------------------

CONTRACTS = Path(fcl.contracts.__file__).parent
# 폴더를 나열해 얻는다. 모듈이 늘면 저절로 검사 대상이 된다. 패키지는 폴더의 이름이다.
MODULES = sorted(
    path.relative_to(CONTRACTS).with_suffix("").as_posix().replace("/", ".")
    for path in CONTRACTS.rglob("*.py")
)
FORBIDDEN = ("fcl.model", "fcl.runtime", "fcl.bench", "fcl.cli", "torch", "numpy", "transformers")
# 동적 import가 허용되는 자리: (모듈, 함수). 둘 다 표에 적힌 `모듈:이름` 글을 받아 부를
# 때에만 import한다. 다른 곳에서 동적 import를 쓰면 이 검사가 걸린다.
DYNAMIC_IMPORTS_ALLOWED = {
    ("registry", "_load"),  # 등록표의 군 어댑터와 확장 명령
    ("scoring", "ScoringExtensions.load"),  # 모델 역할의 채점 확장
}
DYNAMIC_IMPORTERS = {"import_module", "__import__"}


def _is_forbidden(name):
    return any(name == root or name.startswith(root + ".") for root in FORBIDDEN)


def _package_of(module):
    return ".".join(["fcl", "contracts", *module.split(".")[:-1]])


def _source(module):
    return (CONTRACTS / f"{module.replace('.', '/')}.py").read_text(encoding="utf-8")


def _imported(source, package="fcl.contracts"):
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            parts = package.split(".")
            parent = parts[: len(parts) - node.level + 1] if node.level else []
            base = ".".join([*parent, *filter(None, [node.module])])
            yield base
            yield from (f"{base}.{alias.name}" for alias in node.names)


def _text(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _targets(call):
    """동적 import 호출이 부르는 모듈의 이름들. 글로 적혀 있지 않으면 None."""
    keywords = {keyword.arg: keyword.value for keyword in call.keywords}
    name = _text(call.args[0] if call.args else keywords.get("name"))
    if name is None:
        return None
    if name.startswith("."):  # import_module(".x", "package")
        package = _text(call.args[1] if len(call.args) > 1 else keywords.get("package"))
        if package is None:
            return None
        dots = len(name) - len(name.lstrip("."))
        parts = package.split(".")
        return [".".join([*parts[: len(parts) - dots + 1], name.lstrip(".")])]
    fromlist = call.args[3] if len(call.args) > 3 else keywords.get("fromlist")
    if fromlist is None:
        return [name]
    if not isinstance(fromlist, (ast.List, ast.Tuple)):
        return None
    items = [_text(item) for item in fromlist.elts]
    return None if None in items else [name, *(f"{name}.{item}" for item in items)]


def _dynamic_imports(source):
    """동적 import를 가리키는 자리마다 (감싼 class와 함수의 이름, 부르는 모듈 또는 None)."""
    tree = ast.parse(source)
    names = DYNAMIC_IMPORTERS | {
        alias.asname
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
        if alias.name in DYNAMIC_IMPORTERS and alias.asname
    }
    calls = {node.func: node for node in ast.walk(tree) if isinstance(node, ast.Call)}

    def walk(node, scope):
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            scope = [*scope, node.name]
        used = (isinstance(node, ast.Name) and node.id in names) or (
            isinstance(node, ast.Attribute) and node.attr in DYNAMIC_IMPORTERS
        )
        if used:
            yield ".".join(scope), _targets(calls[node]) if node in calls else None
        for child in ast.iter_child_nodes(node):
            yield from walk(child, scope)

    yield from walk(tree, [])


def _forbidden(source, module="x", package="fcl.contracts"):
    """계약 모듈 하나의 위반: 금지 대상의 import와 허용되지 않은 자리의 동적 import."""
    found = [name for name in _imported(source, package) if _is_forbidden(name)]
    for scope, targets in _dynamic_imports(source):
        found += [name for name in targets or () if _is_forbidden(name)]
        if (module, scope) not in DYNAMIC_IMPORTS_ALLOWED:
            found.append(f"dynamic import in {scope or '<module>'}")
    return found


def test_the_scan_covers_every_module_of_the_folder():
    known = {
        "__init__", "adapter", "askback", "budget", "canon", "clock", "errors", "files", "ledger",
        "matching", "prompt", "protocol", "registry", "scoring", "seal", "vocab",
    }  # fmt: skip
    assert known <= set(MODULES)
    assert len(MODULES) == len(list(CONTRACTS.rglob("*.py")))


@pytest.mark.parametrize("module", MODULES)
def test_contract_modules_do_not_import_the_implementations(module):
    assert _forbidden(_source(module), module, _package_of(module)) == []


def test_the_allowed_sites_of_dynamic_imports_are_the_ones_in_use():
    found = {
        (module, scope) for module in MODULES for scope, _ in _dynamic_imports(_source(module))
    }
    assert found == DYNAMIC_IMPORTS_ALLOWED


@pytest.mark.parametrize(
    "line",
    [
        "import torch",
        "import torch.nn as nn",
        "from torch import Tensor",
        "import numpy as np",
        "from transformers import AutoModel",
        "from fcl.runtime.manifest import x",
        "from fcl import bench",
        "import fcl.cli.main",
        "from fcl import cli",
        "from ..model import x",
        "from .. import runtime",
        "if TYPE_CHECKING:\n    import torch",
        "def f():\n    import fcl.model",
    ],
)
def test_the_import_scan_sees_every_form(line):
    assert _forbidden(line)
    assert not _forbidden("import torchlike\nfrom fcl.contracts import vocab\nfrom . import canon")


DYNAMIC_SOURCES = [
    "import importlib\nimportlib.import_module('fcl.runtime.manifest')",
    "from importlib import import_module\ndef f():\n    return import_module('fcl.runtime')",
    "from importlib import import_module as load\nload('torch')",
    "import importlib as il\nil.import_module(name='numpy')",
    "__import__('fcl.bench')",
    "import builtins\nbuiltins.__import__('transformers')",
    "__import__('fcl', fromlist=['cli'])",
    "import importlib\nimportlib.import_module('.manifest', 'fcl.runtime')",
    "import importlib\nimportlib.import_module('..model', package='fcl.contracts')",
]


@pytest.mark.parametrize("source", DYNAMIC_SOURCES)
def test_a_dynamic_import_of_a_forbidden_package_is_found(source):
    assert any(_is_forbidden(name) for name in _forbidden(source))


def test_an_allowed_site_cannot_name_a_forbidden_package():
    source = (
        "from importlib import import_module\n"
        "def _load():\n"
        "    import_module('fcl.runtime')"
    )
    assert _forbidden(source, "registry") == ["fcl.runtime"]


def test_a_dynamic_import_needs_an_allowed_site():
    source = "from importlib import import_module\ndef _load(path):\n    import_module(path)"
    assert _forbidden(source, "registry") == []
    assert _forbidden(source, "ledger") == ["dynamic import in _load"]
    reference = "import importlib\nloader = importlib.import_module"
    assert _forbidden(reference) == ["dynamic import in <module>"]


def test_importing_every_contract_module_loads_no_forbidden_package(tmp_path):
    names = [
        ".".join(["fcl", "contracts", *module.split(".")]).removesuffix(".__init__")
        for module in MODULES
    ]
    code = (
        "import importlib, sys\n"
        "for name in sys.argv[1:]:\n"
        "    importlib.import_module(name)\n"
        "print(*sorted(sys.modules), sep='\\n')"
    )
    env = {**os.environ, "PYTHONPATH": str(CONTRACTS.parents[1]), "PYTHONDONTWRITEBYTECODE": "1"}
    result = subprocess.run(
        [sys.executable, "-c", code, *names],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        check=True,
    )
    loaded = result.stdout.split()
    assert set(names) <= set(loaded)
    assert [name for name in loaded if _is_forbidden(name)] == []

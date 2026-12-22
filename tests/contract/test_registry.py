"""등록표: 군, arm, 확장 명령. 그리고 계약 모듈이 구현 쪽을 import하지 않는다는 검사."""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

import pytest

import fcl.contracts
from fcl.contracts import registry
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


@pytest.mark.parametrize("group", ["hope", "melete"])
def test_later_groups_say_when(group):
    for call in (registry.group_adapter_path, registry.load_group_adapter):
        with pytest.raises(ContractError, match="P1부터") as caught:
            call(group)
        assert caught.value.code == "GROUP_NOT_AVAILABLE"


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


@pytest.mark.parametrize("arm", ["base", "ctx-full"])
def test_arms_of_this_phase(arm):
    registry.check_arm("transformer", arm)


@pytest.mark.parametrize("arm", ["ctx-compact", "rag", "np0", "agent"])
def test_later_arms_say_when(arm):
    with pytest.raises(ContractError, match="P0-2부터") as caught:
        registry.check_arm("transformer", arm)
    assert caught.value.code == "ARM_NOT_AVAILABLE"


def test_unknown_arms():
    assert _code(lambda: registry.check_arm("transformer", "ctx")) == "BAD_REQUEST"
    assert _code(lambda: registry.check_arm("hope", "base")) == "BAD_REQUEST"
    registry.check_arm("hope", "hope", {"hope": {"hope": None}})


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

CHECKED = ("canon", "errors", "vocab", "files", "seal", "protocol", "adapter", "registry")
FORBIDDEN = ("fcl.model", "fcl.runtime", "fcl.bench", "torch")


def _imported(source):
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            package = "fcl.contracts".split(".")[: 3 - node.level] if node.level else []
            base = ".".join([*package, *filter(None, [node.module])])
            yield base
            yield from (f"{base}.{alias.name}" for alias in node.names)


def _forbidden(source):
    return [
        name
        for name in _imported(source)
        if any(name == root or name.startswith(root + ".") for root in FORBIDDEN)
    ]


@pytest.mark.parametrize("module", CHECKED)
def test_contract_modules_do_not_import_the_implementations(module):
    source = Path(fcl.contracts.__file__).with_name(f"{module}.py").read_text(encoding="utf-8")
    assert "fcl.contracts.errors" in list(_imported(source)) or module in ("errors", "vocab")
    assert _forbidden(source) == []


@pytest.mark.parametrize(
    "line",
    [
        "import torch",
        "import torch.nn as nn",
        "from torch import Tensor",
        "from fcl.runtime.manifest import x",
        "from fcl import bench",
        "from ..model import x",
        "from .. import runtime",
        "if TYPE_CHECKING:\n    import torch",
        "def f():\n    import fcl.model",
    ],
)
def test_the_import_scan_sees_every_form(line):
    assert _forbidden(line)
    assert not _forbidden("import torchlike\nfrom fcl.contracts import vocab\nfrom . import canon")

"""`fcl.model`의 import 규칙."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import fcl.model

PACKAGE = Path(fcl.model.__file__).parent
FORBIDDEN = ("experiments", "tests")


def _imported(source: str) -> list[str]:
    """import 문과 `import_module`·`__import__`의 문자열 인자에 나온 모듈 이름."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            found.append(node.module or "")
        elif isinstance(node, ast.Call):
            name = getattr(node.func, "attr", getattr(node.func, "id", ""))
            if name in ("import_module", "__import__"):
                found += [
                    arg.value
                    for arg in node.args
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str)
                ]
    return found


def test_the_scan_sees_the_forms_it_must():
    source = (
        "import experiments.p1\nfrom tests.p1 import x\n"
        "importlib.import_module('experiments')\n__import__('tests')\n"
    )
    assert [name.split(".")[0] for name in _imported(source)] == [
        "experiments",
        "tests",
        "experiments",
        "tests",
    ]


def test_the_model_package_does_not_import_experiments_or_tests():
    files = sorted(PACKAGE.rglob("*.py"))
    assert files
    for path in files:
        names = _imported(path.read_text(encoding="utf-8"))
        assert not [n for n in names if n.split(".")[0] in FORBIDDEN], path.name


def test_importing_the_model_package_does_not_load_torch():
    program = "import sys, fcl.model; print(int('torch' in sys.modules))"
    result = subprocess.run(
        [sys.executable, "-c", program], capture_output=True, text=True, timeout=120, check=True
    )
    assert result.stdout.strip() == "0"

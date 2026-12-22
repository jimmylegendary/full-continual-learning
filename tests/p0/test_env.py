"""공용 환경의 시험(네트워크와 실제 SSH 없이 돈다)."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
import torch
import transformers
from huggingface_hub import constants as hf_constants

import fcl

# 시험 모듈을 불러온 시점의 값. 격리가 fixture에서만 걸리면 여기서 실제 사용자 환경이 보인다.
_ENV_AT_IMPORT = dict(os.environ)
_HF_HOME_CONSTANT_AT_IMPORT = hf_constants.HF_HOME

VENV_BIN = Path(sys.executable).parent


def test_package_and_version():
    assert fcl.__version__.startswith("0.")


def test_python_and_torch_are_the_cpu_variant():
    assert sys.version_info[:2] == (3, 12)
    assert torch.version.cuda is None
    assert torch.cuda.is_available() is False
    assert torch.__version__.startswith("2.9.1")
    assert transformers.__version__ == "4.57.6"


def test_isolation_is_applied_before_test_modules_import_libraries():
    root = _ENV_AT_IMPORT["FCL_TEST_ISOLATION_ROOT"]
    assert Path(root).parent == Path(tempfile.gettempdir())
    for name in ("HOME", "XDG_CACHE_HOME", "HF_HOME"):
        assert _ENV_AT_IMPORT[name].startswith(root + os.sep), name
    assert _ENV_AT_IMPORT["HF_HUB_OFFLINE"] == "1"
    assert _ENV_AT_IMPORT["TRANSFORMERS_OFFLINE"] == "1"
    # huggingface_hub는 import 시점에 경로를 상수로 굳힌다.
    assert _HF_HOME_CONSTANT_AT_IMPORT.startswith(root + os.sep)
    assert hf_constants.HF_HUB_OFFLINE is True
    assert str(Path.home()).startswith(root + os.sep)


@pytest.mark.parametrize("command", ["fcl", "fcl-runtime", "fcl-eval"])
@pytest.mark.parametrize("args", [[], ["--help"]])
def test_console_script_places_exit_2_with_notice(command, args):
    result = subprocess.run(
        [str(VENV_BIN / command), *args], capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 2
    assert "아직 구현되지 않았다" in result.stderr
    assert result.stdout == ""

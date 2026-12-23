"""공용 시험 설정: 시험이 실제 사용자 폴더와 모델 캐시에 닿지 않게 한다.

격리는 fixture가 아니라 이 모듈을 불러오는 시점에 건다. pytest는 시험 모듈보다
conftest를 먼저 불러오므로, 시험 모듈의 최상위 `import torch`·`import transformers`
(그리고 그것들이 import 시점에 읽는 cache 경로 상수)가 이미 격리된 환경을 본다.
"""

from __future__ import annotations

import atexit
import os
import shutil
import tempfile

import pytest

ISOLATION_ROOT = tempfile.mkdtemp(prefix="fcl-tests-")

_REDIRECTED = {
    "HOME": "home",
    "XDG_CACHE_HOME": "cache",
    "XDG_CONFIG_HOME": "config",
    "XDG_DATA_HOME": "data",
    "XDG_STATE_HOME": "state",
    "HF_HOME": "hf",
    "TORCH_HOME": "torch",
}
# 위 폴더보다 앞서 해석되거나 실제 접속 정보를 실어 오는 변수는 지운다.
_REMOVED = (
    "HF_HUB_CACHE",
    "HUGGINGFACE_HUB_CACHE",
    "HF_DATASETS_CACHE",
    "HF_ASSETS_CACHE",
    "HF_XET_CACHE",
    "TRANSFORMERS_CACHE",
    "PYTORCH_TRANSFORMERS_CACHE",
    "PYTORCH_PRETRAINED_BERT_CACHE",
    "HF_TOKEN",
    "HF_TOKEN_PATH",
    "HUGGING_FACE_HUB_TOKEN",
    "SSH_AUTH_SOCK",
)

for _name, _subdir in _REDIRECTED.items():
    _path = os.path.join(ISOLATION_ROOT, _subdir)
    os.makedirs(_path, exist_ok=True)
    os.environ[_name] = _path
for _name in list(os.environ):
    if _name in _REMOVED or _name.startswith("FCL_REMOTE_"):
        del os.environ[_name]
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
os.environ["FCL_TEST_ISOLATION_ROOT"] = ISOLATION_ROOT


def _remove_isolation_root() -> None:
    shutil.rmtree(ISOLATION_ROOT, ignore_errors=True)


atexit.register(_remove_isolation_root)


def pytest_unconfigure(config) -> None:
    _remove_isolation_root()


@pytest.fixture(autouse=True, scope="session")
def _no_temporary_folders_after_a_clean_run(request, tmp_path_factory):
    """모두 통과한 시험은 `tmp_path` 폴더를 남기지 않는다. 실패가 있으면 원인을 보게 둔다."""
    yield
    if request.session.testsfailed == 0 and request.config.option.basetemp is None:
        shutil.rmtree(tmp_path_factory.getbasetemp(), ignore_errors=True)

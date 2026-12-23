"""코드 경로의 내용 hash(README.md 7절)와 등록 문서 넷의 sha256.

대상 목록은 `.git`이 있으면 `git ls-files -z`, 없으면 원격 동기화 기록(`SYNC.json`)의
파일 목록(link 포함)에서 얻는다. 파일의 sha256은 언제나 그 자리의 bytes에서 낸다.
commit은 쓰지 않는다(실행 설정 파일이 같은 저장소에 커밋되기 때문이다).

문서가 비워 둔 것과 여기서 정한 것: `SYNC.json`에 있는 파일이 폴더에 하나라도 없으면,
대상이 아닌 파일이어도 오류다. 대상 파일이 git 목록에 있는데 없어도 오류다.

문서의 sha256은 코드에 상수로 두지 않는다. 실행 설정에 적힌 값과 견주는 것은 설정을
읽는 쪽의 일이다.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

from fcl.runtime.manifest import sha256_file
from fcl.runtime.remote.codecheck import CodeCheckError, SYNC_JSON, read_record

# experiments/p1/spk1/common/codehash.py -> 저장소(또는 동기화한 코드 폴더)의 뿌리
REPO_ROOT = Path(__file__).resolve().parents[4]

REGISTERED_DOCUMENTS = (
    "experiments/p1/spk1/README.md",
    "experiments/p1/spk1/criteria.md",
    "experiments/p1/spk1/toy_world_spec.md",
    "experiments/p1/n2_first_measurement.md",
)
CRITERIA_DOCUMENT = "experiments/p1/spk1/criteria.md"

_ROOT_FILES = ("pyproject.toml", "uv.lock")


class CodeHashError(Exception):
    """대상 목록을 얻을 수 없거나 목록의 파일이 없다."""


def is_target(path: str) -> bool:
    """README.md 7절 1: `fcl/`의 모든 파일, spk1의 `.py`, `pyproject.toml`, `uv.lock`."""
    return (
        path.startswith("fcl/")
        or (path.startswith("experiments/p1/spk1/") and path.endswith(".py"))
        or path in _ROOT_FILES
    )


def git(root: Path, *arguments: str) -> bytes:
    """`root`의 git 명령. 밖에서 준 `GIT_*` 변수가 다른 저장소를 가리키지 않게 지운다."""
    environ = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    try:
        result = subprocess.run(
            ["git", "-C", str(root), *arguments], capture_output=True, env=environ, check=False
        )
    except OSError as error:
        raise CodeHashError(f"git could not run: {error.strerror}") from None
    if result.returncode != 0:
        raise CodeHashError(f"git {arguments[0]} failed")
    return result.stdout


def _listed(root: Path) -> list[str]:
    if os.path.lexists(root / ".git"):
        names = git(root, "ls-files", "-z").split(b"\0")
        return [name.decode("utf-8") for name in names if name]
    try:
        record = read_record(root)
    except CodeCheckError as error:
        raise CodeHashError(f"no .git and {error}") from None
    files, links = record.get("files"), record.get("links")
    if not isinstance(files, dict) or not isinstance(links, dict):
        raise CodeHashError(f"{SYNC_JSON} has no file list")
    names = [*files, *links]
    missing = sorted(name for name in names if not os.path.lexists(root / name))
    if missing:
        raise CodeHashError(f"files of {SYNC_JSON} are missing: {missing[:5]}")
    return names


def code_files(root: str | os.PathLike = REPO_ROOT) -> list[list[str]]:
    """README.md 7절 1 ~ 3: [경로, sha256] 쌍을 경로의 code point 순으로."""
    root = Path(root)
    pairs = []
    for name in sorted(set(filter(is_target, _listed(root)))):
        try:
            pairs.append([name, sha256_file(root / name)])
        except OSError as error:
            raise CodeHashError(f"cannot read {name}: {error.strerror}") from None
    return pairs


def code_sha256(root: str | os.PathLike = REPO_ROOT) -> str:
    """README.md 7절 4와 5."""
    text = json.dumps(code_files(root), ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def registered_documents(root: str | os.PathLike = REPO_ROOT) -> dict[str, str]:
    """등록 문서 넷의 지금 sha256. 파일이 없으면 오류다."""
    root = Path(root)
    hashes = {}
    for name in REGISTERED_DOCUMENTS:
        try:
            hashes[name] = sha256_file(root / name)
        except OSError as error:
            raise CodeHashError(f"cannot read {name}: {error.strerror}") from None
    return hashes

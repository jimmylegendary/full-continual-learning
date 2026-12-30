"""도는 코드의 commit과, 기록된 것에서 바뀌었는가(KS-02).

`read_code_state`의 결과가 run manifest의 `code`이고 `source`에 읽은 곳을 남긴다.

- `git`: 코드 폴더에 `.git`이 있다. commit은 HEAD이고, 바뀐 추적 파일이나 추적하지 않는 파일이
  있으면 dirty다(`.gitignore`가 거르는 것은 뺀다). `diff_sha256`은 HEAD와의 diff와 추적하지 않는
  파일의 이름·내용의 hash다.
- `bootstrap`: git이 없는 원격 인스턴스. bootstrap이 남긴 `SYNC.json`과 파일을 다시 대조하고,
  다르면 dirty다. `diff_sha256`은 다른 점의 목록의 hash다.

둘 다 없거나, git이 실패하거나 경고를 냈으면(표준 오류에 한 글자라도) 무엇이 도는지 알 수 없으므로
오류다. dirty인 run은 끝낼 때 `DONE`이 INVALID다.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path

import fcl
from fcl.contracts.canon import json_bytes, sha256_hex
from fcl.contracts.errors import INTERNAL, ContractError
from fcl.runtime.manifest import sha256_file
from fcl.runtime.paths import real_path
from fcl.runtime.remote import codecheck

LOCK_FILE = "uv.lock"


def code_root() -> Path:
    """`fcl` package가 든 폴더."""
    try:
        return real_path(fcl.__file__).parents[1]
    except (OSError, ValueError):
        raise ContractError(INTERNAL, "the code folder cannot be resolved") from None


def lock_sha256(root: Path | None = None) -> str:
    try:
        return sha256_file((root or code_root()) / LOCK_FILE)
    except OSError:
        raise ContractError(INTERNAL, f"the code folder has no readable {LOCK_FILE}") from None


def _git(root: Path, *arguments: str) -> bytes:
    # 밖에서 준 GIT_*가 다른 저장소를 가리키지 않게 뺀다. 나머지 환경은 그대로 넘긴다. 잠금을
    # 쓰지 않으므로 상태를 읽는 일이 저장소의 index를 고치지 않는다.
    environ = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    result = subprocess.run(
        ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(root), *arguments],
        capture_output=True, env=environ, check=False,
    )  # fmt: skip
    # git은 열지 못한 폴더를 경고만 하고 0으로 끝난다: 낸 목록에 그 폴더가 없다.
    if result.returncode or result.stderr:
        raise ContractError(INTERNAL, f"git {arguments[0]} failed; the code state is unknown")
    return result.stdout


def _from_git(root: Path) -> dict:
    commit = _git(root, "rev-parse", "--verify", "HEAD").decode().strip()
    changed = _git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    difference = None
    if changed:
        digest = hashlib.sha256(changed)
        digest.update(_git(root, "diff", "--binary", "--no-ext-diff", "--no-textconv", "HEAD"))
        untracked = _git(root, "ls-files", "-z", "--others", "--exclude-standard")
        for name in filter(None, untracked.split(b"\0")):
            path = root / os.fsdecode(name)
            content = os.readlink(path) if path.is_symlink() else sha256_file(path)
            digest.update(name + b"\0" + os.fsencode(content) + b"\0")
        difference = digest.hexdigest()
    return {
        "commit": commit,
        "dirty": bool(changed),
        "diff_sha256": difference,
        "source": "git",
    }


def _from_sync(root: Path) -> dict:
    try:
        record = codecheck.read_record(root)
        found = codecheck.differences(root, record)
    except (codecheck.CodeCheckError, OSError):
        raise ContractError(INTERNAL, "the code folder cannot be compared to its record") from None
    return {
        "commit": record["commit"],
        "dirty": bool(found),
        "diff_sha256": sha256_hex(json_bytes(found)) if found else None,
        "content_sha256": record["content_sha256"],
        "source": "bootstrap",
    }


def read_code_state(root: Path | None = None) -> dict:
    root = root or code_root()
    if os.path.lexists(root / ".git"):
        return _from_git(root)
    if os.path.lexists(root / codecheck.SYNC_JSON):
        return _from_sync(root)
    raise ContractError(
        INTERNAL, f"the code folder has neither .git nor {codecheck.SYNC_JSON}"
    )

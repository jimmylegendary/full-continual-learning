"""코드 상태가 깨끗한 사본: 지금의 코드를 임시 폴더에 복사해 새 git 저장소로 만들고 커밋한다.

runtime은 커밋하지 않은 코드로 돈 run을 INVALID로 닫는다(KS-02). 시험은 고치는 중인 worktree에서도
돌아야 하므로 실제 명령을 끝까지 부르는 시험은 이 사본에서 돈다. 제품 코드에는 더러운 트리를 받아 주는
길이 없고, 여기서도 worktree의 git에는 아무것도 하지 않는다.

    root = clean_tree.make(tmp_path / "code")
    clean_tree.run(root, "fcl-eval", "score", …)

명령은 worktree의 `.venv/bin`의 것이고 `PYTHONPATH`가 사본을 가리킨다. `make`는 그 환경의 `fcl`이
사본의 것인지 확인한 뒤에 돌려준다. 사본의 commit은 worktree의 commit이 아니다.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import fcl

SOURCE = Path(fcl.__file__).resolve().parents[1]
VENV_BIN = Path(sys.prefix) / "bin"
COPIED = ("fcl", "tests", "experiments/p0", "pyproject.toml", "uv.lock")
OPTIONAL = ("experiments/p0",)
_IGNORED = shutil.ignore_patterns("__pycache__", "*.py[cod]")


def environ(root: Path) -> dict[str, str]:
    """사본의 코드를 쓰고 거기에 바이트코드를 남기지 않는 환경."""
    kept = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    return {
        **kept, "PYTHONPATH": str(root), "PYTHONDONTWRITEBYTECODE": "1", "OMP_NUM_THREADS": "2",
        "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
    }  # fmt: skip


def _ignore(folder: str, names: list[str]) -> set[str]:
    """실행 기록(`experiments/p0/runs`)은 코드가 아니다."""
    runs = {"runs"} if Path(folder) == SOURCE / "experiments/p0" else set()
    return _IGNORED(folder, names) | (runs & set(names))


def _copy(root: Path) -> None:
    for name in COPIED:
        source, target = SOURCE / name, root / name
        try:
            os.lstat(source)
        except FileNotFoundError:  # 다른 오류는 올린다: 있는지 모르는 것은 없는 것이 아니다
            if name in OPTIONAL:
                continue
            raise
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, target, symlinks=True, ignore=_ignore)
        else:
            shutil.copyfile(source, target)


def make(root: Path) -> Path:
    """`root`(없는 폴더)에 사본을 만들고 그 폴더를 돌려준다."""
    root = Path(root).resolve()
    if root.is_relative_to(SOURCE):
        raise ValueError("the copy is made outside the repository")
    root.mkdir(parents=True)
    _copy(root)
    author = ("-c", "user.name=fcl tests", "-c", "user.email=tests@example.invalid")
    for arguments in (
        ("init", "--quiet"),
        ("add", "--all"),
        (*author, "commit", "--quiet", "--message", "copy"),
    ):
        subprocess.run(
            ["git", *arguments], cwd=root, env=environ(root), check=True, capture_output=True,
            timeout=120,
        )  # fmt: skip
    found = run(root, "python", "-c", "import fcl; print(fcl.__file__)")
    if Path(found.stdout.strip()) != root / "fcl/__init__.py":
        raise RuntimeError("the commands do not use the copied code")
    return root


def run(root: Path, command: str, *arguments: object, **options) -> subprocess.CompletedProcess:
    """사본의 폴더에서 `.venv/bin/<command>`를 부른다. `options`는 `subprocess.run`의 것이다."""
    given = {"capture_output": True, "text": True, "timeout": 300, "env": environ(root), **options}
    return subprocess.run([str(VENV_BIN / command), *map(str, arguments)], cwd=root, **given)

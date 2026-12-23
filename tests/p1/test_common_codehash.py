"""코드 경로의 내용 hash(README.md 7절의 다섯 단계)와 등록 문서의 sha256."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from experiments.p1.spk1.common import codehash
from fcl.runtime.remote import codecheck

# 저장소에 커밋하는 파일.
TRACKED = {
    "fcl/__init__.py": b"x = 1\n",
    "fcl/model/data.json": b'{"a": 1}\r\n',  # .py가 아닌 파일. 줄 끝은 그대로
    "fcl/model/이름.txt": "가나\n".encode(),
    "experiments/p1/spk1/common/ids.py": b"y = 2\n",
    "experiments/p1/spk1/run.py": b"z = 3\n",
    "experiments/p1/spk1/README.md": b"# readme\n",
    "experiments/p1/spk1/settings.json": b"{}\n",
    "experiments/p1/n2/measure.py": b"n = 2\n",
    "docs/note.md": b"note\n",
    "pyproject.toml": b"[project]\n",
    "uv.lock": b"version = 1\n",
    "setup.py": b"\n",
}
# 손으로 적은 대상 목록(경로의 code point 순). README·settings·n2·docs·setup.py는 없다.
EXPECTED = [
    "experiments/p1/spk1/common/ids.py",
    "experiments/p1/spk1/run.py",
    "fcl/__init__.py",
    "fcl/model/data.json",
    "fcl/model/이름.txt",
    "pyproject.toml",
    "uv.lock",
]
UNTRACKED = {"fcl/untracked.py": b"u\n", "experiments/p1/spk1/untracked.py": b"v\n"}


def _write(root: Path, files) -> None:
    for name, payload in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)


def _git(root: Path, *arguments: str) -> None:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run(
        ["git", "-C", str(root), *identity, *arguments], check=True, capture_output=True
    )


@pytest.fixture
def repository(tmp_path):
    root = tmp_path / "repo"
    _write(root, TRACKED)
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "files")
    _write(root, UNTRACKED)
    return root


def _expected_hash() -> str:
    pairs = [[name, hashlib.sha256(TRACKED[name]).hexdigest()] for name in EXPECTED]
    text = json.dumps(pairs, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _synced(tmp_path: Path, repository: Path) -> Path:
    """`.git` 없이 추적 파일과 SYNC.json만 있는 폴더(원격 코드 폴더의 모양)."""
    folder = tmp_path / "code"
    _write(folder, {name: (repository / name).read_bytes() for name in TRACKED})
    files = {name: hashlib.sha256(TRACKED[name]).hexdigest() for name in TRACKED}
    record = {
        "commit": "a" * 40,
        "content_sha256": codecheck.content_sha256(files, {}),
        "files": files,
        "links": {},
    }
    (folder / "SYNC.json").write_text(json.dumps(record, sort_keys=True), encoding="utf-8")
    return folder


def test_the_hash_follows_the_five_steps(repository):
    assert [name for name, _ in codehash.code_files(repository)] == EXPECTED
    assert codehash.code_sha256(repository) == _expected_hash()


def test_non_ascii_names_are_written_as_their_characters(repository):
    names = [name for name, _ in codehash.code_files(repository)]
    assert "fcl/model/이름.txt" in names
    assert not any("\\" in name or '"' in name for name in names)


def test_a_changed_byte_changes_the_hash(repository):
    before = codehash.code_sha256(repository)
    (repository / "fcl/model/data.json").write_bytes(b'{"a": 1}\n')  # CRLF를 LF로
    assert codehash.code_sha256(repository) != before


def test_a_synced_folder_without_git_gives_the_same_hash(tmp_path, repository):
    folder = _synced(tmp_path, repository)
    assert not (folder / ".git").exists()
    assert codehash.code_sha256(folder) == codehash.code_sha256(repository) == _expected_hash()


@pytest.mark.parametrize("name", ["fcl/model/data.json", "uv.lock", "docs/note.md"])
def test_a_file_in_the_record_that_is_missing_is_an_error(tmp_path, repository, name):
    folder = _synced(tmp_path, repository)
    (folder / name).unlink()
    with pytest.raises(codehash.CodeHashError, match="missing"):
        codehash.code_sha256(folder)


def test_a_tracked_file_that_was_removed_is_an_error(repository):
    (repository / "uv.lock").unlink()
    with pytest.raises(codehash.CodeHashError):
        codehash.code_sha256(repository)


def test_a_folder_with_neither_git_nor_record_is_an_error(tmp_path):
    with pytest.raises(codehash.CodeHashError):
        codehash.code_sha256(tmp_path)


def test_git_variables_of_the_caller_do_not_point_elsewhere(repository, monkeypatch, tmp_path):
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "elsewhere"))
    assert codehash.code_sha256(repository) == _expected_hash()


def test_this_repository_has_targets():
    names = [name for name, _ in codehash.code_files()]
    assert "fcl/__init__.py" in names and "uv.lock" in names
    assert all(codehash.is_target(name) for name in names)


def test_the_registered_documents_are_hashed_from_their_bytes(tmp_path):
    documents = [
        "experiments/p1/spk1/README.md",
        "experiments/p1/spk1/criteria.md",
        "experiments/p1/spk1/toy_world_spec.md",
        "experiments/p1/n2_first_measurement.md",
    ]
    assert list(codehash.registered_documents()) == documents
    root = tmp_path / "copy"
    for name in documents:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(codehash.REPO_ROOT / name, root / name)
    expected = {
        name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in documents
    }
    assert codehash.registered_documents(root) == expected
    (root / documents[1]).write_bytes(b"changed\n")
    assert codehash.registered_documents(root)[documents[1]] != expected[documents[1]]
    (root / documents[0]).unlink()
    with pytest.raises(codehash.CodeHashError):
        codehash.registered_documents(root)

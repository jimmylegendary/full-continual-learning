"""인스턴스에서 도는 부분: 코드 폴더를 bootstrap이 남긴 `SYNC.json`과 대조한다.

`python -m fcl.runtime.remote.codecheck --code-dir <폴더> [--marker <ready.json>]`

기록에 있는 일반 파일은 sha256이, link는 대상이 같아야 하고, 기록에 없는 파일과 link가
없어야 한다. 동기화 기록 둘(`SYNC.json`, `SYNC.sha256`)은 대조에서 뺀다. 빈 폴더는 보지
않는다. `--marker`를 주면 bootstrap 성공 표지가 commit, variant, 끝난 시각을 모두 갖춰야
하고, 그 commit이 이 폴더의 commit과 같아야 한다.

바뀐 코드로 실행이 시작되는 것을 막는 검사다. 기록까지 함께 고치는 사람은 막지 않는다.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import sys
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from fcl.runtime.args import StrictParser
from fcl.runtime.manifest import sha256_file

SYNC_SCHEMA_VERSION = "fcl.sync/v0"
SYNC_JSON = "SYNC.json"
SYNC_SUMS = "SYNC.sha256"
# bootstrap이 지원하는 variant. 성공 표지를 쓰는 bootstrap도 이것을 가져다 쓴다.
VARIANTS = ("cpu", "cu128")
_SHOWN = 20
_COMMIT = re.compile(r"[0-9a-f]{40}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_FINISHED_AT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")


class CodeCheckError(Exception):
    """기록을 읽을 수 없거나 코드 폴더가 기록과 다르다."""


def content_sha256(files: Mapping[str, str], links: Mapping[str, str]) -> str:
    """추적 파일과 link 전체의 hash. 보내는 쪽과 받는 쪽이 같은 식을 쓴다."""
    entries = {**files, **{path: "link:" + target for path, target in links.items()}}
    digest = hashlib.sha256()
    for path in sorted(entries):
        digest.update(f"{entries[path]}  {path}\n".encode("utf-8"))
    return digest.hexdigest()


def read_record(code_dir: Path) -> dict:
    """`SYNC.json`에서 commit과 내용 hash까지 읽을 수 있는 기록만 돌려준다."""
    try:
        record = json.loads((code_dir / SYNC_JSON).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise CodeCheckError(f"{SYNC_JSON} cannot be read") from None
    for key, pattern in (("commit", _COMMIT), ("content_sha256", _SHA256)):
        value = record.get(key) if isinstance(record, dict) else None
        if not isinstance(value, str) or not pattern.fullmatch(value):
            raise CodeCheckError(f"{SYNC_JSON} has no usable {key}")
    return record


def _present(code_dir: Path) -> dict[str, int]:
    """폴더 아래의 파일과 link(폴더를 가리키는 link 포함)의 상대 경로와 mode."""

    def unreadable(error: OSError) -> None:
        raise CodeCheckError(f"a folder cannot be read: {error.strerror}")

    entries = {}
    for directory, subdirectories, files in os.walk(code_dir, onerror=unreadable):
        for name in subdirectories + files:
            path = os.path.join(directory, name)
            mode = os.lstat(path).st_mode
            if not stat.S_ISDIR(mode):
                entries[os.path.relpath(path, code_dir)] = mode
    return entries


def differences(code_dir: Path, record: Mapping) -> list[str]:
    """기록과 다른 점. 빈 목록이면 같다."""
    files, links = record.get("files"), record.get("links")
    if not isinstance(files, dict) or not isinstance(links, dict):
        return [f"{SYNC_JSON} has no file list"]
    if content_sha256(files, links) != record["content_sha256"]:
        return [f"{SYNC_JSON}: the file list does not match its content hash"]
    present = _present(code_dir)
    found = []
    for path, expected in files.items():
        mode = present.get(path)
        if mode is None:
            found.append(f"missing file: {path!a}")
        elif not stat.S_ISREG(mode):
            found.append(f"not a regular file: {path!a}")
        elif sha256_file(code_dir / path) != expected:
            found.append(f"changed file: {path!a}")
    for path, target in links.items():
        mode = present.get(path)
        if mode is None or not stat.S_ISLNK(mode):
            found.append(f"missing link: {path!a}")
        elif os.readlink(code_dir / path) != target:
            found.append(f"changed link target: {path!a}")
    extra = set(present) - set(files) - set(links) - {SYNC_JSON, SYNC_SUMS}
    found += [f"not in the record: {path!a}" for path in sorted(extra)]
    return found


def _is_utc_time(value: object) -> bool:
    """`2026-12-23T00:00:00Z` 꼴이고 달력에 있는 시각인가."""
    if not isinstance(value, str) or not _FINISHED_AT.fullmatch(value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:  # 2월 30일, 24시, 60분
        return False
    return True


def _marker_commit(marker: Path) -> str:
    """bootstrap 성공 표지의 commit. 표지의 세 값이 모두 제 꼴일 때만 돌려준다."""
    try:
        record = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise CodeCheckError("the bootstrap marker cannot be read") from None
    if not isinstance(record, dict):
        raise CodeCheckError("the bootstrap marker is not a JSON object")
    commit = record.get("commit")
    usable = {
        "commit": isinstance(commit, str) and _COMMIT.fullmatch(commit),
        "variant": record.get("variant") in VARIANTS,
        "finished_at": _is_utc_time(record.get("finished_at")),
    }
    for key, good in usable.items():
        if not good:
            raise CodeCheckError(f"the bootstrap marker has no usable {key}")
    return commit


def check(code_dir: Path, marker: Path | None = None) -> None:
    """다르면 `CodeCheckError`."""
    code_dir = code_dir.resolve()
    record = read_record(code_dir)
    if marker is not None:
        if not _marker_commit(marker) == record["commit"] == code_dir.name:
            raise CodeCheckError("the current code is not the commit that bootstrap finished")
    try:
        found = differences(code_dir, record)
    except OSError as error:
        raise CodeCheckError(f"a file cannot be read: {error.strerror}") from None
    if found:
        more = len(found) - _SHOWN
        shown = found[:_SHOWN] + ([f"and {more} more"] if more > 0 else [])
        raise CodeCheckError("\n".join(shown))


def main(argv: list[str] | None = None) -> int:
    parser = StrictParser(prog="python -m fcl.runtime.remote.codecheck")
    parser.add_argument("--code-dir", required=True, type=Path)
    parser.add_argument("--marker", type=Path, help="bootstrap success marker to compare")
    options = parser.parse_args(argv)
    try:
        check(options.code_dir, options.marker)
    except CodeCheckError as error:
        print(f"code check failed (run bootstrap again):\n{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

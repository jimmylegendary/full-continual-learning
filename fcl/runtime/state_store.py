"""상태 폴더: 잠금과, 이름 붙은 저장본(snapshot)의 원자적 저장(docs/07 §5, docs/18 §2.3).

    <state_dir>/
      lock                   이 폴더를 연 세션이 쥐는 잠금
      source_ledger.jsonl    받은 조각의 기록(`source_ledger`)
      versions/v000001/      군의 어댑터가 쓴 파일. 저장할 때마다 새 판이다
      snapshots/<이름>.json   그 저장본의 bundle manifest. 판 하나를 가리킨다

**저장의 차례.** 새 판의 파일을 임시 이름(`v000002.partial`)의 폴더에 쓰고 fsync한 뒤 제 이름으로
바꾼다. bundle manifest도 임시 이름으로 쓰고 fsync한 뒤 마지막에 한 번의 `os.replace`로 제자리에
놓는다. 저장본은 그 순간에만 바뀐다. 그 앞의 어디에서 프로세스가 죽어도 앞의 저장본은 그대로
읽히고, 남은 임시 폴더는 가리키는 manifest가 없어 읽히지 않는다(지우지는 않는다). 같은 이름으로
다시 저장하면 새 판으로 바뀐 뒤에 옛 판의 폴더를 지운다.

**판의 번호.** 남아 있는 판 폴더(임시 폴더 포함)와 모든 bundle manifest가 가리키는 번호 가운데 가장
큰 수의 다음 수다. 폴더가 없어진 판의 번호도 다시 쓰지 않는다: 다시 쓰면 그 manifest가 남의 파일을
가리키거나, 같은 이름의 옛 판을 지우면서 방금 쓴 판을 지운다.

**잠금.** `lock` 파일의 `flock`이다. 두 번째로 여는 쪽은 기다리지 않고 STATE_LOCKED를 받는다.
프로세스가 어떻게 끝나든 커널이 풀므로 죽은 세션의 잠금이 남지 않는다. 같은 host의 프로세스
사이에서만 뜻이 있다.

**열지 못한 세션.** 새 세션이 쓸 폴더였으면 연 뒤에 생긴 항목만 지운다(`abandon`). 열기 전부터 있던
것은 `lock`까지 그대로 남는다.

**bundle manifest v0.** docs/07 §5의 필드 가운데 지금 뜻이 있는 것이다.

| 필드 | 값 |
|---|---|
| `artifact_id`, `version` | `<run_id>/v<판 번호>`와 판 번호(1부터) |
| `parent_versions` | 이 세션이 바로 앞에 저장했거나 복원한 저장본의 `artifact_id` |
| `source_root_ids` | 지금 유효한 조각의 root ID. 순서가 있다 |
| `base_model_revision`, `base_model_files`, `tokenizer_revision` | 기반의 revision(무작위 초기화면 null), 파일의 sha256, tokenizer 파일의 sha256 |
| `serialization_format`, `content_hashes` | 군의 어댑터가 쓴 파일 그대로라는 표지와 그 파일마다의 sha256 |
| `state_digest`, `state_size` | 저장할 때의 값 |
| `tier`, `received_pieces`, `feed_ended` | 칸, 받은 서로 다른 조각의 수(철회해도 줄지 않는다), 그 칸의 투입이 끝났는가 |
| `source_ledger_lines` | 그때까지의 source ledger 줄 수 |
| `replay_recipe` | 저장본 없이 다시 만드는 법: source ledger의 그 줄들을 넣을 군, arm, 장치, 렌더링, 칸 |
"""

from __future__ import annotations

import contextlib
import fcntl
import os
import re
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from itertools import count
from pathlib import Path

from fcl.contracts import vocab
from fcl.contracts.canon import (
    check_record,
    closed_object,
    compile_schema,
    json_bytes,
    nullable,
    parse_json,
    pattern,
    sha256_file,
    sha256_hex,
)
from fcl.contracts.errors import (
    INTERNAL,
    LEDGER_MISMATCH,
    STATE_LOCKED,
    ContractError,
    FormatError,
)
from fcl.runtime.source_ledger import SOURCE_LEDGER_NAME

LOCK_NAME = "lock"
BUNDLE_SCHEMA_VERSION = "fcl.state-bundle/v0"
SERIALIZATION_FORMAT = "fcl.adapter-files/v0"

_COUNT = {"type": "integer", "minimum": 0}
_TEXT = {"type": "string", "minLength": 1}
_SHA256 = pattern(vocab.SHA256_PATTERN)
_TIER = {"enum": list(vocab.TIERS)}
_BUNDLE = compile_schema(
    closed_object(
        {
            "schema_version": {"const": BUNDLE_SCHEMA_VERSION},
            "artifact_id": _TEXT,
            "run_id": _TEXT,
            "snapshot": pattern(vocab.ITEM_ID_PATTERN),
            "version": {"type": "integer", "minimum": 1},
            "created_at": _TEXT,
            "parent_versions": {"type": "array", "items": _TEXT},
            "source_root_ids": {"type": "array", "items": _SHA256},
            "base_model_revision": nullable(_TEXT),
            "base_model_files": {"type": "object", "additionalProperties": _SHA256},
            "tokenizer_revision": _SHA256,
            "serialization_format": {"const": SERIALIZATION_FORMAT},
            "content_hashes": {"type": "object", "additionalProperties": _SHA256},
            "state_digest": _SHA256,
            "state_size": {"type": "object"},
            "tier": _TIER,
            "received_pieces": _COUNT,
            "feed_ended": {"type": "boolean"},
            "source_ledger_lines": _COUNT,
            "replay_recipe": closed_object(
                {
                    "group": _TEXT,
                    "arm": _TEXT,
                    "arm_manifest_sha256": _SHA256,
                    "device": _TEXT,
                    "rendering": nullable({"enum": list(vocab.RENDERINGS)}),
                    "tiers": {
                        "type": "array",
                        "items": closed_object({"tier": _TIER, "pieces": nullable(_COUNT)}),
                    },
                }
            ),
        }
    )
)


@dataclass(frozen=True)
class Bundle:
    """저장본 하나. `sha256`은 bundle manifest 파일의 것이고 `folder`는 어댑터가 쓴 폴더다."""

    record: Mapping
    sha256: str
    folder: Path

    @property
    def name(self) -> str:
        return self.record["snapshot"]


def _sync(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _content_hashes(folder: Path) -> dict[str, str]:
    """폴더 안의 모든 파일의 sha256. 일반 파일과 폴더가 아닌 것이 있으면 오류다."""
    found = {}
    for path in sorted(folder.rglob("*")):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ContractError(INTERNAL, "a snapshot has an entry that is not a plain file")
        if path.is_file():
            found[path.relative_to(folder).as_posix()] = sha256_file(path)
    return found


def _lock(path: Path) -> int:
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # 여는 사이에 앞 세션이 실패해 폴더를 지웠으면 이 잠금은 이미 없는 파일의 것이다
        held = os.path.samestat(os.fstat(descriptor), os.stat(path))
    except (BlockingIOError, FileNotFoundError):
        held = False
    if not held:
        os.close(descriptor)
        raise ContractError(STATE_LOCKED, "another session has this state folder open")
    return descriptor


class StateStore:
    """상태 폴더 하나를 잠그고 연다. 이미 잠겨 있으면 STATE_LOCKED다.

    `fresh`는 새 세션이 쓸 수 있는 폴더인가다: 없었거나 비었거나, 조각을 하나도 받지 못하고 죽은
    세션의 것이다. 우리 것이 아닌(잠금 파일이 없는데 비어 있지 않은) 폴더는 건드리지 않는다.
    """

    def __init__(self, folder: str | os.PathLike):
        self.folder = Path(folder)
        self._versions = self.folder / "versions"
        self._manifests = self.folder / "snapshots"
        self._existed = self.folder.exists()
        if self._existed and (
            not self.folder.is_dir()
            or (any(self.folder.iterdir()) and not (self.folder / LOCK_NAME).exists())
        ):
            raise FormatError("the state folder is not empty")
        self.folder.mkdir(parents=True, exist_ok=True)
        lock = self.folder / LOCK_NAME
        had_lock = os.path.lexists(lock)
        self._descriptor: int | None = _lock(lock)
        names = {entry.name for entry in self.folder.iterdir()} - {LOCK_NAME}
        self._found = names | ({LOCK_NAME} if had_lock else set())  # 열기 전부터 있던 항목
        ledger = self.folder / SOURCE_LEDGER_NAME
        self.fresh = names <= {SOURCE_LEDGER_NAME} and not (names and ledger.stat().st_size)

    def release(self) -> None:
        """잠금을 푼다. 다시 불러도 된다."""
        if self._descriptor is not None:
            os.close(self._descriptor)
            self._descriptor = None

    def abandon(self) -> None:
        """열지 못한 세션이 부른다. 새 폴더였으면 연 뒤에 생긴 것만 지우고 잠금을 푼다.

        `lock`은 맨 나중에 지운다: 그 이름이 없어진 때부터 다른 세션이 이 폴더를 열 수 있다.
        """
        if self.fresh:
            entries = sorted(self.folder.glob("*"), key=lambda entry: entry.name == LOCK_NAME)
            with contextlib.suppress(OSError):  # 지우지 못한 것은 남는다. 잠금은 그래도 푼다
                for entry in entries:
                    if entry.name in self._found:
                        continue
                    if entry.is_dir() and not entry.is_symlink():
                        shutil.rmtree(entry, ignore_errors=True)
                    else:
                        entry.unlink()
                if not self._existed:
                    self.folder.rmdir()  # 그 사이에 다른 세션이 연 폴더면 비어 있지 않아 남는다
        self.release()

    # --- 저장 -------------------------------------------------------------------------

    def _numbers(self) -> list[int]:
        """이미 쓴 판의 번호: 있는 폴더(저장하다 죽은 임시 폴더도)와, manifest가 가리키는 것."""
        found = (re.match(r"v(\d+)", entry.name) for entry in self._versions.iterdir())
        pointed = map(self._version_of, self._manifests.glob("*.json"))
        return [
            *(int(match[1]) for match in found if match),
            *(version for version in pointed if version is not None),
        ]

    def commit(
        self, name: str | None, write: Callable[[Path], object], record: Mapping
    ) -> Bundle:
        """새 판을 저장한다. `write`는 빈 폴더에 파일을 쓰는 함수(어댑터의 `save`)다.

        `record`는 bundle manifest에서 이 함수가 정하는 것(판, 이름, 파일의 hash)을 뺀 나머지다.
        `name`이 None이면 쓰지 않은 이름 `auto-<번호>`를 짓는다. 예외가 나면 앞의 저장본이 그대로다.
        """
        self._versions.mkdir(exist_ok=True)
        self._manifests.mkdir(exist_ok=True)
        version = max(self._numbers(), default=0) + 1
        if name is None:
            names = (f"auto-{number}" for number in count(version))
            name = next(n for n in names if not (self._manifests / f"{n}.json").exists())
        path = self._manifests / f"{name}.json"
        replaced = self._version_of(path)
        folder = self._folder(version)
        partial = folder.with_name(f"{folder.name}.partial")
        staged = path.with_name(f".{path.name}.partial")
        partial.mkdir()
        try:
            write(partial)
            hashes = _content_hashes(partial)
            for entry in (*partial.rglob("*"), partial):
                _sync(entry)
            os.rename(partial, folder)
            _sync(self._versions)
            full = {
                "schema_version": BUNDLE_SCHEMA_VERSION,
                "artifact_id": f"{record['run_id']}/v{version}",
                "snapshot": name,
                "version": version,
                "serialization_format": SERIALIZATION_FORMAT,
                "content_hashes": hashes,
                **record,
            }
            check_record(full, _BUNDLE, "bundle")
            data = json_bytes(full) + b"\n"
            staged.write_bytes(data)
            _sync(staged)
        except BaseException:
            shutil.rmtree(partial, ignore_errors=True)
            shutil.rmtree(folder, ignore_errors=True)
            raise
        os.replace(staged, path)
        _sync(self._manifests)
        _sync(self.folder)
        # 번호가 옳으면 `replaced`는 늘 `version`보다 작다. 뒤의 조건은 닿지 않는 방어다.
        if replaced is not None and replaced != version:
            shutil.rmtree(self._folder(replaced), ignore_errors=True)
        return Bundle(full, sha256_hex(data), folder)

    def _folder(self, version: int) -> Path:
        return self._versions / f"v{version:06d}"

    def _version_of(self, path: Path) -> int | None:
        """그 manifest가 가리키는 판. 없거나 읽을 수 없으면 None(세지 않고 지우지도 않는다)."""
        try:
            version = parse_json(path.read_bytes())["version"]
        except (OSError, ContractError, LookupError, TypeError):
            return None
        return version if type(version) is int else None

    # --- 읽기 -------------------------------------------------------------------------

    def read(self, name: str | None = None) -> Bundle:
        """저장본을 찾아 파일마다의 sha256까지 견준다. `name`이 None이면 가장 나중에 저장한 것이다.

        없으면 BAD_REQUEST, manifest와 파일이 다르면 LEDGER_MISMATCH다.
        """
        if name is None:
            paths = self._manifests.glob("*.json")
            path = max(paths, key=lambda path: self._version_of(path) or 0, default=None)
        else:
            path = self._manifests / f"{name}.json"
        if path is None or not path.is_file():
            raise FormatError("the state folder has no such snapshot")
        data = path.read_bytes()
        try:
            record = parse_json(data)
            check_record(record, _BUNDLE, "bundle")
        except FormatError as error:
            raise ContractError(LEDGER_MISMATCH, error.message) from None
        folder = self._folder(record["version"])
        if (
            record["snapshot"] != path.stem
            or not folder.is_dir()
            or _content_hashes(folder) != record["content_hashes"]
        ):
            raise ContractError(
                LEDGER_MISMATCH, "the files of the snapshot differ from its bundle manifest"
            )
        return Bundle(record, sha256_hex(data), folder)

"""상태 폴더: 잠금과, 이름 붙은 저장본(snapshot)의 원자적 저장(docs/07 §5, docs/18 §2.3).

    <state_dir>/
      lock                   이 폴더를 연 세션이 쥐는 잠금
      source_ledger.jsonl    받은 조각의 기록(`source_ledger`)
      versions/v000001/      군의 어댑터가 쓴 파일. 저장할 때마다 새 판이다
      snapshots/<이름>.json   그 저장본의 bundle manifest. 판 하나를 가리킨다

**저장의 차례.** 새 판의 파일을 임시 이름(`v000002.partial`)의 폴더에 쓰고 fsync한 뒤 제 이름으로
바꾼다. bundle manifest도 임시 이름으로 쓰고 fsync한 뒤 마지막에 한 번의 `os.replace`로 제자리에
놓는다. 저장본은 그 순간에만 바뀐다. 그 앞의 어디에서 프로세스가 죽어도 앞의 저장본은 그대로
읽히고, 남은 임시 폴더는 가리키는 manifest가 없어 읽히지 않는다(지우지는 않는다). 그 앞에서 예외가
나면 쓰던 것을 치워 `versions`와 `snapshots`가 저장하기 앞과 같다.

제자리에 놓은 뒤에는 `snapshots`와 상태 폴더를 fsync한다. 여기서 실패하면 새 판이 디스크에 남을지 알 수
없으므로 `UnfinishedSave`로 앞의 실패와 구별해 알리고, 옛 판의 폴더는 지우지 않는다.

**옛 판의 폴더.** 같은 이름으로 다시 저장하면 fsync까지 끝난 뒤에 옛 판의 폴더를 지운다. 바꾼
manifest가 그 이름의 것이고 이 run의 것이며 다른 manifest가 그 판을 가리키지 않을 때뿐이다. 다른 이름의
manifest를 복사해 둔 것이면 그 폴더는 그 이름의 저장본이 쓴다. 읽을 수 없는 manifest가 하나라도 있으면
무엇을 가리키는지 모르므로 지우지 않는다. 남은 폴더는 자리만 차지한다. 이름들은 알지만 하나를 읽지 못한
때의 규칙이다: `snapshots`를 열지 못하면 저장이 실패한다(아래). 고른 폴더가 방금 게시한 판의
것이어도 지우지 않는다: 바꾼 manifest를 번호를 셀 때는 읽지 못했다가 옛 판을 고를 때 읽었으면 그것이 새
판과 같은 번호를 가리킬 수 있다.

**판의 번호.** 이 `StateStore`가 아는 가장 큰 번호의 다음 수다. 아는 번호는 스스로 낸 것(실패한 저장의
것도), 열 때와 저장할 때 상태 폴더에 있는 판 폴더(임시 폴더 포함)와 그때 읽힌 bundle manifest의 것, 읽은
저장본의 것이다. 한 프로세스 안에서는 폴더와 manifest가 함께 없어진 판의 번호도 다시 쓰지 않는다: 다시
쓰면 남은 manifest가 남의 파일을 가리키거나, 새 저장본이 자신을 `parent_versions`에 적는다.

한계: 프로세스가 끝난 뒤(중단한 동안)에 판의 폴더와 그것을 가리키는 manifest가 함께 없어지면 새
프로세스는 그 번호를 모른다. 그것이 가장 큰 번호였으면 다음 저장이 다시 쓰고, 같은 `artifact_id`가 앞뒤로
내용이 다른 두 판의 것이 된다.

**읽기와 훑기의 실패.** 저장 장치가 한때 답하지 못한 것(OSError)을 「없음」이나 「빈 목록」으로 읽지
않는다. 폴더를 여는 일이 하나라도 실패하면 그것을 부른 요청이 실패한다. 없는 폴더만 비어 있는 것이다.

- 열 때: 판의 번호를 세지 못하면 세션을 열지 않는다. 판의 번호를 모르면 남의 번호를 다시 쓸 수 있다.
- 저장할 때: 번호를 세거나, 옛 판을 고르거나, 새 판의 파일을 훑다가(hash와 fsync) 실패하면 저장이
  실패하고 상태 폴더는 그 앞과 같다. 파일 하나가 빠진 목록으로 게시한 저장본은 복원되지 않는다.
- 읽을 때: 판의 폴더를 훑지 못하면 manifest와 다른지 알 수 없으므로 LEDGER_MISMATCH가 아니라 그 오류다.
- 이름 없이 읽을 때: `*.json`을 모두 읽어야 어느 것이 가장 나중인지 안다. 하나라도 읽지 못하면 그 오류다.
  읽었지만 JSON이 아니거나 `version`이 정수가 아닌 것과 폴더는 저장본이 아니므로 고르지 않는다.
- 읽지 못한 manifest 하나는 번호를 셀 때는 세지 않고, 옛 판을 고를 때는 아무것도 지우지 않게 한다. 둘 다
  저장을 막지 않는다.
- 열 때 `lock`이 있었는지 알 수 없으면 있던 것으로 본다. 그 시작이 실패해도 지우지 않으므로, 실은 없던
  것이면 `lock`만 든 폴더가 남는다. 조각을 받기 앞에 죽은 세션의 것과 같아 다음 시작이 그대로 쓴다.

지우는 쪽은 반대다: 실패한 일을 치우다가 지우지 못한 것은 남긴다.

**잠금.** `lock` 파일의 `flock`이다. 두 번째로 여는 쪽은 기다리지 않고 STATE_LOCKED를 받는다.
프로세스가 어떻게 끝나든 커널이 풀므로 죽은 세션의 잠금이 남지 않는다. 같은 host의 프로세스
사이에서만 뜻이 있다.

**열지 못한 세션.** 새 세션이 쓸 폴더였으면 연 뒤에 생긴 항목만 지운다(`abandon`). 열기 전부터 있던
것은 `lock`까지 그대로 남는다. 잠근 뒤에 이 class의 초기화가 끝나지 못한 때도 같다: 그때까지 만든 것은
없던 폴더와 없던 `lock`뿐이라 그 둘을 치운다(없던 것을 아는 때다). 어떤 예외로 나가든 잠금은 푼다.

**bundle manifest v0.** docs/07 §5의 필드 가운데 지금 뜻이 있는 것이다.

| 필드 | 값 |
|---|---|
| `artifact_id`, `version` | `<run_id>/v<판 번호>`와 판 번호(1부터) |
| `parent_versions` | 이 세션이 바로 앞에 저장했거나 복원한 저장본의 `artifact_id` |
| `source_root_ids` | 지금 유효한 조각의 root ID. 순서가 있다 |
| `base_model_revision`, `base_model_files`, `tokenizer_revision` | 기반의 revision(무작위 초기화면 null), 파일의 sha256, tokenizer 파일의 sha256 |
| `checkpoint_sha256` | 학습된 것을 받은 세션이면 그 파일의 sha256. 받지 않았으면 key가 없다 |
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
from fcl.runtime.manifest import may_exist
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
        },
        {"checkpoint_sha256": _SHA256},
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


def _entries(folder: Path) -> list[Path]:
    """폴더 안의 모든 것, 아래 폴더의 것까지. link는 따라가지 않는다.

    열지 못한 폴더가 하나라도 있으면 OSError다. `Path.rglob`은 그것을 빈 폴더로 읽는다.
    """
    found = []
    for path in folder.iterdir():
        found.append(path)
        if not path.is_symlink() and path.is_dir():
            found += _entries(path)
    return found


def _content_hashes(folder: Path) -> dict[str, str]:
    """폴더 안의 모든 파일의 sha256. 일반 파일과 폴더가 아닌 것이 있으면 오류다."""
    found = {}
    for path in sorted(_entries(folder)):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ContractError(INTERNAL, "a snapshot has an entry that is not a plain file")
        if path.is_file():
            found[path.relative_to(folder).as_posix()] = sha256_file(path)
    return found


class UnfinishedSave(ContractError):
    """manifest를 제자리에 놓은 뒤에 실패한 저장. 그 이름은 이미 새 판을 가리킨다."""

    def __init__(self, cause: str):
        super().__init__(
            INTERNAL, f"a save was not finished after its snapshot was in place ({cause})"
        )


def _parsed(data: bytes) -> dict:
    """검사하지 않은 manifest의 내용. JSON의 객체가 아니면 빈 것이다."""
    try:
        record = parse_json(data)
    except ContractError:
        return {}
    return record if isinstance(record, dict) else {}


def _version_in(record: Mapping) -> int | None:
    """manifest가 가리키는 판. 정수가 아니면 None이다."""
    version = record.get("version")
    return version if type(version) is int else None


def _locked() -> ContractError:
    return ContractError(STATE_LOCKED, "another session has this state folder open")


def _lock(path: Path) -> int:
    """잠근 descriptor. 잠그지 못하면 어떤 예외로 나가든 닫는다."""
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BaseException as error:
        os.close(descriptor)
        if isinstance(error, BlockingIOError):
            raise _locked() from None
        raise
    return descriptor


def _is_there(descriptor: int, path: Path) -> bool:
    """잠근 파일이 아직 그 이름의 것인가. 여는 사이에 앞 세션이 실패해 지웠으면 아니다."""
    try:
        return os.path.samestat(os.fstat(descriptor), os.stat(path))
    except FileNotFoundError:
        return False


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
        had_lock = may_exist(lock)
        self._descriptor: int | None = _lock(lock)
        try:
            held = _is_there(self._descriptor, lock)
            if held:
                self._look(had_lock)
        except BaseException:
            self._undo(had_lock)
            raise
        if not held:
            self.release()
            raise _locked()

    def _look(self, had_lock: bool) -> None:
        """잠근 폴더에 이미 있는 것을 본다."""
        names = {entry.name for entry in self.folder.iterdir()} - {LOCK_NAME}
        # 열기 전부터 있던 항목. `lock`은 있었는지 모를 때도 든다
        self._found = names | ({LOCK_NAME} if had_lock else set())
        ledger = self.folder / SOURCE_LEDGER_NAME
        self.fresh = names <= {SOURCE_LEDGER_NAME} and not (names and ledger.stat().st_size)
        self._highest = max(self._numbers(), default=0)  # 아는 판의 번호 가운데 가장 큰 것

    def _undo(self, had_lock: bool) -> None:
        """초기화가 끝나지 못했다. 이 시작이 만든 것(없던 `lock`과 없던 폴더)만 치우고 잠금을 푼다.

        `lock`이 있었는지 모르면 있던 것으로 받는다: `lock`도, 그것이 든 폴더도 남는다.
        """
        with contextlib.suppress(OSError):
            if not had_lock:
                (self.folder / LOCK_NAME).unlink()
            if not self._existed:
                self.folder.rmdir()
        self.release()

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

    def _manifest_paths(self) -> list[Path]:
        """`snapshots`의 `*.json`. 그 폴더가 없으면 비었고, 열지 못하면 OSError다."""
        found = self._manifests.iterdir() if self._manifests.is_dir() else ()
        return [path for path in found if path.name.endswith(".json")]

    def _numbers(self) -> list[int]:
        """이미 쓴 판의 번호: 있는 폴더(저장하다 죽은 임시 폴더도)와, manifest가 가리키는 것.

        두 폴더 가운데 하나라도 열지 못하면 OSError다. 읽지 못한 manifest는 세지 않는다.
        """
        folders = self._versions.iterdir() if self._versions.is_dir() else ()
        found = (re.match(r"v(\d+)", entry.name) for entry in folders)
        pointed = map(self._version_of, self._manifest_paths())
        return [
            *(int(match[1]) for match in found if match),
            *(version for version in pointed if version is not None),
        ]

    def commit(
        self, name: str | None, write: Callable[[Path], object], record: Mapping
    ) -> Bundle:
        """새 판을 저장한다. `write`는 빈 폴더에 파일을 쓰는 함수(어댑터의 `save`)다.

        `record`는 bundle manifest에서 이 함수가 정하는 것(판, 이름, 파일의 hash)을 뺀 나머지다.
        `name`이 None이면 쓰지 않은 이름 `auto-<번호>`를 짓는다. 예외가 나면 앞의 저장본이 그대로다:
        상태 폴더의 폴더 하나를 열지 못한 것(OSError)도 예외다.
        `UnfinishedSave`만 다르다: 새 저장본이 이미 제자리에 있다. 돌려준 저장본의 판 폴더는 늘 있다: 옛
        판의 폴더로 고른 것이 그것이면 지우지 않는다.
        """
        self._highest = version = max([self._highest, *self._numbers()]) + 1
        if name is None:
            names = (f"auto-{number}" for number in count(version))
            name = next(n for n in names if not (self._manifests / f"{n}.json").exists())
        path = self._manifests / f"{name}.json"
        replaced = self._replaced(path, record["run_id"])
        folder = self._folder(version)
        partial = folder.with_name(f"{folder.name}.partial")
        staged = path.with_name(f".{path.name}.partial")
        missing = [parent for parent in (self._versions, self._manifests) if not parent.exists()]

        def withdraw() -> None:
            shutil.rmtree(partial, ignore_errors=True)
            shutil.rmtree(folder, ignore_errors=True)
            for remove in (staged.unlink, *(parent.rmdir for parent in missing)):
                with contextlib.suppress(OSError):
                    remove()

        try:
            for parent in missing:
                parent.mkdir()
            partial.mkdir()
            write(partial)
            hashes = _content_hashes(partial)
            for entry in (*_entries(partial), partial):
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
            withdraw()
            raise
        try:
            os.replace(staged, path)
        except OSError:
            withdraw()
            raise
        try:
            _sync(self._manifests)
            _sync(self.folder)
        except Exception as error:
            raise UnfinishedSave(type(error).__name__) from error
        if replaced is not None and replaced != folder:
            shutil.rmtree(replaced, ignore_errors=True)
        return Bundle(full, sha256_hex(data), folder)

    def _replaced(self, path: Path, run_id: str) -> Path | None:
        """`path`를 바꾸면 아무도 쓰지 않게 되는 판의 폴더. 확실하지 않으면 None이다.

        읽지 못한 manifest가 있으면 확실하지 않다. `snapshots`를 열지 못하면 무엇이 있는지도 모르므로
        OSError다.
        새 판의 번호는 그때 읽은 manifest들의 것보다 클 뿐이다. `path`를 번호를 셀 때는 읽지 못했다가
        여기서 읽었으면 이 폴더가 새 판의 것일 수 있다. 그것은 지우는 쪽(`commit`)이 본다.
        """
        record, version = self._peek(path), self._version_of(path)
        if record.get("snapshot") != path.stem or record.get("run_id") != run_id:
            return None
        others = [self._version_of(o) for o in self._manifest_paths() if o != path]
        if version is None or version in others or None in others:
            return None
        return self._folder(version)

    def _folder(self, version: int) -> Path:
        return self._versions / f"v{version:06d}"

    def _peek(self, path: Path) -> dict:
        """검사하지 않은 manifest의 내용. 없거나 읽을 수 없으면 빈 것이다.

        번호를 셀 때와 옛 판을 고를 때만 쓴다: 둘 다 모르는 것 하나가 있어도 되는 자리다.
        """
        try:
            return _parsed(path.read_bytes())
        except OSError:
            return {}

    def _version_of(self, path: Path) -> int | None:
        """그 manifest가 가리키는 판. 없거나 읽을 수 없으면 None이다."""
        return _version_in(self._peek(path))

    # --- 읽기 -------------------------------------------------------------------------

    def _latest(self) -> Path | None:
        """판의 번호가 가장 큰 manifest. 없으면 None이다. 하나라도 읽지 못하면 OSError다.

        그 사이에 없어진 것과 폴더는 읽을 파일이 아니므로 읽지 못한 것이 아니다.
        """
        versions = {}
        for path in self._manifest_paths():
            with contextlib.suppress(FileNotFoundError, IsADirectoryError):
                version = _version_in(_parsed(path.read_bytes()))
                if version is not None:
                    versions[path] = version
        return max(versions, key=versions.get, default=None)

    def read(self, name: str | None = None) -> Bundle:
        """저장본을 찾아 파일마다의 sha256까지 견준다. `name`이 None이면 가장 나중에 저장한 것이다.

        없으면 BAD_REQUEST, manifest와 파일이 다르면 LEDGER_MISMATCH다. 읽거나 훑지 못하면 없는지도
        다른지도 알 수 없으므로 그 OSError가 그대로 나간다.
        """
        path = self._latest() if name is None else self._manifests / f"{name}.json"
        if path is None or not path.is_file():
            raise FormatError("the state folder has no such snapshot")
        data = path.read_bytes()
        try:
            record = parse_json(data)
            check_record(record, _BUNDLE, "bundle")
        except FormatError as error:
            raise ContractError(LEDGER_MISMATCH, error.message) from None
        self._highest = max(self._highest, record["version"])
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

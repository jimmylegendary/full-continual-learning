"""P1의 분할의 이름과 seed로 시험대의 생성기를 부른다(docs/21-p1-melete-mvp.md 5.2절).

세계를 만드는 것은 시험대의 `fcl.bench.data`이고 여기서는 부르기, 만든 것이 청한 것인지의 검사,
같은 seed로 다시 만들어 견주기만 한다. manifest의 split은 dev의 두 대역에서 똑같이 dev라서, 어느
대역의 세계인지는 `parameters.seed_range`까지 보아야 안다(`check_world`).

정답을 읽는 자리(docs/22-p0-p1-contract.md 3절의 C1: 「학습기는 학습용 분할의 정답만 읽고, runtime은
어떤 정답 경로도 받지 않는다」)

1. 정답이 든 세계를 주는 함수는 `train_worlds` 하나다. 분할을 고르는 인자가 없어 dev를 청할 수
   없고, 안에서 부르는 시험대의 함수도 train 밖의 seed를 거부한다.
2. `READERS`는 `fcl.model`의 다른 모듈이 이 package나 시험에 열거한 시험대의 정답 접근 함수를
   직접 가져오거나 참조할 때 적용한다. 시험은 import 문과 문자열 리터럴을 쓴 동적 import를
   정적으로 본다. 다른 모듈을 거치는 호출, 실행 중에 조합한 모듈 이름, 실제 파일 읽기는 이 시험의
   범위 밖이다. runtime의 정답 경로 차단은 `SessionSpec`과 runtime의 경로 검사에서 한다.
3. 이 package는 `fcl.runtime`과 `fcl.model.groups`를 import하지 않는다.
4. 군의 어댑터가 받는 `SessionSpec`에 정답의 경로가 없는 것은 시험대의 계약 시험이 본다.

가정: 정보 D는 같은 생성기의 합성 세계와 지어낸 세계 문서다(D-56의 추천안). 그래서 학습의 재료와
시험의 재료가 생성기 하나에서 나온다.

한계: 같은 tokenizer로 만든 것만 견준다. 칸의 자르는 점이 tokenizer에 기대므로 tokenizer가 다르면
세계 hash도 다르다. 세계의 내용이 계약과 맞는지는 생성기가 쓸 때 `validate_world_dir`로 보고, 누수는
시험대의 감사가 본다. 생성이나 재생 중에 멈추면 미완성 폴더가 남을 수 있다.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fcl.bench.data import materials, writer
from fcl.bench.data.assemble import World, opaque_id
from fcl.bench.data.basis import ITEM_BASIS_FILE
from fcl.bench.audit.load import is_example
from fcl.bench.data.splits import load_split
from fcl.bench.data.tokens import TokenCounter
from fcl.contracts import files
from fcl.contracts.canon import parse_json, sha256_file
from fcl.contracts.errors import LEDGER_MISMATCH, ContractError, FormatError, SealError
from fcl.model.data_ext.partitions import Partition, _shown, partition, partition_of

# 정답을 읽어도 되는 `fcl.model`의 모듈(점으로 이은 이름, 이름 순서). 학습기를 만드는 작업이 그
# 모듈을 더할 때 그 이름을 여기에 더한다. 군의 어댑터와 runtime 쪽의 모듈은 더하지 않는다.
READERS: tuple[str, ...] = ()


@dataclass(frozen=True)
class MadeWorld:
    """만들어 검사까지 지난 세계 하나."""

    partition: str
    seed: int
    world_id: str
    world_sha256: str
    folder: Path


def _check_pair(name: str, seed: int) -> Partition:
    """이름과 seed가 짝이 맞는 분할. sealed는 SEAL_INVALID, 그 밖의 어긋남은 BAD_REQUEST."""
    part = partition(name)
    if (owner := partition_of(seed)) != name:
        raise FormatError(f"seed {seed} belongs to {owner}, not to {name}")
    return part


def make_world(name: str, seed: int, counter: TokenCounter, out: str | os.PathLike) -> MadeWorld:
    """분할 `name`의 세계 하나를 새 폴더 `out`에 만든다. 짝이 틀리면 폴더를 만들지 않는다.

    이미 있는 폴더면 시험대의 `WorldFolderError`가 그대로 나온다. 쓰기나 확인 중에 실패하면
    미완성 폴더가 남을 수 있다.
    """
    part = _check_pair(name, seed)
    writer.generate(load_split(part.split), seed, counter, out)
    manifest = check_world(out, name, seed, counter)
    return MadeWorld(name, seed, manifest["world_id"], manifest["world_sha256"], Path(out))


def _refuse_sealed(folder: str | os.PathLike) -> None:
    """manifest만 먼저 열어 봉인된 세계를 거부한다."""
    path = Path(folder) / files.WORLD_MANIFEST_NAME
    try:
        raw = parse_json(path.read_bytes())
    except OSError as error:
        raise ContractError(LEDGER_MISMATCH, f"{path.name} cannot be read") from error
    if not isinstance(raw, dict):
        raise FormatError("the world manifest must be an object")
    # 봉인의 짝이 깨진 경우에도 계약 읽기의 BAD_REQUEST보다 앞서 거부한다.
    if raw.get("split") == "sealed" or raw.get("seal") is not None:
        raise SealError("the folder holds a sealed world")


def _check_manifest(
    folder: str | os.PathLike, name: str, seed: int, counter: TokenCounter | None,
) -> dict:
    """다른 세계 파일을 열기 전에 분할과 세계 생성 조건을 견준다."""
    _refuse_sealed(folder)
    manifest = files.read_world_manifest(folder)
    part = partition(name)
    _match("split", manifest["split"], part.split)
    _match("seed", manifest["seed"], seed)
    _match("parameters.seed_range", manifest["parameters"].get("seed_range"), part.band)
    _match("generator_version", manifest["generator_version"], writer.GENERATOR_VERSION)
    if not is_example(manifest):
        try:
            expected_id = f"w-{opaque_id(seed, 'world')}"
        except (ValueError, OverflowError):
            raise FormatError("seed is too large to derive a world_id") from None
        _match("world_id", manifest["world_id"], expected_id)
    if counter is not None:
        _match("tokenizer", manifest["tokenizer"], counter.record())
    return manifest


def check_world(
    folder: str | os.PathLike, name: str, seed: int, counter: TokenCounter | None = None
) -> dict:
    """폴더의 세계가 분할 `name`의 `seed`인지 보고 manifest를 돌려준다. 아니면 LEDGER_MISMATCH.

    봉인된 세계는 SEAL_INVALID이고, 그때는 manifest 말고 어느 파일도 열지 않는다. `seed`가 그
    분할의 것인지는 보지 않는다(`make_world`가 본다). 파일 hash와 세계 id를 견주기 위해 oracle/의
    파일도 읽고 manifest만 돌려준다.
    """
    folder = Path(folder)
    manifest = _check_manifest(folder, name, seed, counter)
    try:
        violations = files.validate_world_dir(folder)
    except OSError as error:
        raise FormatError(f"the world folder cannot be validated ({type(error).__name__})") from None
    except ContractError as error:
        raise FormatError(f"the world folder cannot be validated ({error.message})") from None
    if not is_example(manifest):
        basis_path = folder / ITEM_BASIS_FILE
        try:
            if not basis_path.is_file():
                raise FormatError(f"{ITEM_BASIS_FILE} is missing from a generated world")
        except OSError as error:
            raise FormatError(
                f"{ITEM_BASIS_FILE} cannot be checked ({type(error).__name__})"
            ) from None
    if violations:
        missing = [violation for violation in violations if violation.code == "missing-file"]
        if missing:
            found = "; ".join(f"{violation.path}: {violation.detail}" for violation in missing)
            raise FormatError(f"the world folder is missing required files: {found}")
        if any(violation.code == "world-hash" for violation in violations):
            raise ContractError(LEDGER_MISMATCH, "world_sha256: the world hash differs from the manifest")
        file_hashes = [violation for violation in violations if violation.code == "file-hash"]
        if file_hashes:
            names = ", ".join(violation.path for violation in file_hashes)
            raise ContractError(LEDGER_MISMATCH, f"files: recorded hashes differ from {names}")
        manifest_ids = [
            violation for violation in violations
            if violation.code == "id" and violation.path == files.WORLD_MANIFEST_NAME
        ]
        if manifest_ids:
            raise ContractError(LEDGER_MISMATCH, f"world_id: {manifest_ids[0].detail}")
        found = "; ".join(f"{violation.code} {violation.path}: {violation.detail}" for violation in violations)
        raise FormatError(f"the world folder violates its file contract: {found}")
    return manifest


def _match(field: str, found: Any, expected: Any) -> None:
    if type(found) is not type(expected) or found != expected:
        raise ContractError(
            LEDGER_MISMATCH,
            f"{field}: the manifest has {_shown(found)}, not {_shown(expected)}",
        )


def _all_hashes(folder: str | os.PathLike) -> dict[str, str]:
    """폴더의 모든 파일의 {상대 경로: sha256}. 세계 hash에 들지 않는 두 종류도 넣는다."""
    hashes = files.file_hashes(folder)
    # `file_hashes`가 빼는 것은 폴더 바로 아래의 manifest와 token 수 파일뿐이다
    outside = [p for p in Path(folder).iterdir() if p.is_file() and p.name not in hashes]
    return hashes | {path.name: sha256_file(path) for path in outside}


def check_same(a: str | os.PathLike, b: str | os.PathLike) -> None:
    """두 세계의 봉인을 먼저 확인하고 파일 이름과 bytes를 견준다."""
    for folder in (a, b):
        try:
            _refuse_sealed(folder)
        except FormatError as error:
            message = f"{files.WORLD_MANIFEST_NAME} cannot be read: {error.message}"
            raise ContractError(LEDGER_MISMATCH, message) from error
    one, two = _all_hashes(a), _all_hashes(b)
    for name in sorted(one.keys() | two.keys()):
        if one.get(name) != two.get(name):
            how = "differs between" if name in one and name in two else "is in only one of"
            raise ContractError(LEDGER_MISMATCH, f"{name} {how} the two world folders")


def replay(name: str, seed: int, counter: TokenCounter, folder: str | os.PathLike) -> str:
    """새 폴더에 같은 세계를 두 번 만들어 견준다. 중간에 실패하면 미완성 폴더가 남을 수 있다."""
    folder = writer.check_new_folder(folder)
    first = make_world(name, seed, counter, folder / "first")
    second = make_world(name, seed, counter, folder / "second")
    check_same(first.folder, second.folder)
    return first.world_sha256


def train_worlds(count: int, counter: TokenCounter, start: int = 0) -> Iterator[World]:
    """정답이 든 세계다. 학습기만 읽는다(이 모듈의 머리에 적은 네 가지).

    train의 seed `start`부터 차례로 `count`개를 메모리에 만들어 하나씩 준다. 파일을 쓰지 않는다.
    인자는 부르는 때에 검사하고, 세계는 꺼낼 때 만든다.
    """
    if type(count) is not int or count < 1:
        raise FormatError(f"count must be a positive integer, not {count!r}")
    _check_pair("train", start)
    _check_pair("train", start + count - 1)
    return materials.train_worlds(range(start, start + count), counter)

"""사전 명세 봉인의 확인과 sealed seed(docs/18 §3.6, data-spec §9.6).

sealed 분할을 만들거나 읽는 모든 코드는 `verify_seal`을 거친다. 기대하는 hash는 봉인
파일이 아닌 곳(run manifest, 공개된 tag)에서 가져와야 확인이 된다.

봉인 파일 `seal_manifest.json`의 내용은 넷이다.

- `schema_version`
- `manifest`: 사전 명세 본문(data-spec §9.6의 표). 안쪽 형식은 봉인을 하는 phase가 정한다.
- `manifest_sha256`: 본문의 정규 JSON의 sha256. 이것이 「manifest hash」다.
- `tag`: 그 hash를 올린 git tag나 commit의 이름. 이 모듈은 이름이 있는지만 본다. 공개
  저장소에 정말 있는지는 git으로 확인한다.

확인된 봉인이 곧 그 세계의 봉인은 아니다. 세계 hash는 세계 manifest를 빼고 계산하므로, sealed
세계를 읽는 코드는 `check_world_seal`로 세계 manifest에 적힌 봉인과 견준다.
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from fcl.contracts import vocab
from fcl.contracts.canon import (
    check_record,
    closed_object,
    compile_schema,
    hash_obj,
    parse_json,
    pattern,
)
from fcl.contracts.errors import FormatError, SealError

SEAL_NAME = "seal_manifest.json"
SEAL_SCHEMA_VERSION = "fcl.seal-manifest/v0"

SEAL_SCHEMA = closed_object(
    {
        "schema_version": {"const": SEAL_SCHEMA_VERSION},
        "manifest": {"type": "object", "minProperties": 1},
        "manifest_sha256": pattern(vocab.SHA256_PATTERN),
        "tag": pattern(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}"),
    }
)
_SEAL = compile_schema(SEAL_SCHEMA)


@dataclass(frozen=True)
class Seal:
    manifest: dict
    manifest_sha256: str
    tag: str


def load_seal(path: str | os.PathLike) -> Seal:
    """봉인 파일을 읽는다. 없거나, 빠진 값이 있거나, 본문의 hash가 다르면 SealError."""
    try:
        data = Path(path).read_bytes()
    except OSError as error:
        raise SealError(f"cannot read the seal file ({type(error).__name__})") from None
    try:
        record = parse_json(data)
        check_record(record, _SEAL, "seal")
        actual = hash_obj(record["manifest"])
    except FormatError as error:
        raise SealError(error.message) from None
    if actual != record["manifest_sha256"]:
        raise SealError("the manifest body does not match manifest_sha256")
    return Seal(record["manifest"], record["manifest_sha256"], record["tag"])


def verify_seal(path: str | os.PathLike, expected_hash: str) -> Seal:
    """봉인 파일의 manifest hash가 `expected_hash`와 같은지 확인하고 내용을 돌려준다."""
    seal = load_seal(path)
    if seal.manifest_sha256 != expected_hash:
        raise SealError("the seal is not the expected one")
    return seal


def check_world_seal(world_manifest: Mapping, seal: Seal) -> None:
    """이 세계가 `seal`(`verify_seal`이 돌려준 봉인)의 sealed 세계인가. 아니면 SealError.

    `world_manifest`는 `files.read_world_manifest`가 읽은 레코드다. 분할(`split`)이 sealed이고, 거기
    적힌 봉인(`seal`)의 `manifest_sha256`이 확인된 봉인의 것이어야 한다. seed가 그 hash에서 나왔는지는
    세계 manifest의 검사가 본다.
    """
    if world_manifest.get("split") != "sealed":
        raise SealError(f"the world is of the split {world_manifest.get('split')!r}, not sealed")
    named = world_manifest.get("seal")
    if not isinstance(named, Mapping):
        raise SealError("the world manifest names no seal")
    found = named.get("manifest_sha256")
    if found != seal.manifest_sha256:
        raise SealError(
            f"the world is of the seal {str(found)[:12]}, "
            f"the verified one is {seal.manifest_sha256[:12]}"
        )


def derive_sealed_seed(seal_hash: str, i: int) -> int:
    """`i`번째 sealed 세계의 seed(부호 없는 64-bit).

    SHA-256(manifest hash의 raw 32바이트 + ASCII `sealed` + `i`의 부호 없는 64-bit
    big-endian)의 앞 8바이트를 big-endian으로 읽는다.
    """
    if not isinstance(seal_hash, str) or re.fullmatch(vocab.SHA256_PATTERN, seal_hash) is None:
        raise SealError("the manifest hash must be 64 lowercase hex digits")
    if type(i) is not int or not 0 <= i < 2**64:
        raise SealError("the sealed world index must be an unsigned 64-bit integer")
    digest = hashlib.sha256(bytes.fromhex(seal_hash) + b"sealed" + i.to_bytes(8, "big")).digest()
    return int.from_bytes(digest[:8], "big")

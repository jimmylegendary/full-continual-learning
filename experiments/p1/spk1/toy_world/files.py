"""세계 폴더의 읽기와 쓰기, 세계 hash, tokenizer 읽기.

    <out>/worlds/<세계 id>/
      pieces.jsonl  questions.jsonl  plan.json     모델을 돌리는 쪽이 읽는다
      oracle.jsonl  world.json  checks.json        정답이 있다. 채점과 감사만 읽는다

세계 hash는 여섯 파일의 [이름, sha256] 쌍을 이름의 code point 순으로 늘어놓고
`json.dumps(목록, ensure_ascii=False, separators=(",", ":"))`를 UTF-8로 쓴 bytes의 sha256이다.
코드 경로의 내용 hash(README.md 7절)와 같은 꼴이다. 폴더에 다른 파일이 있으면 내지 않는다.

tokenizer는 폴더의 `tokenizer.json`만 읽는다. 가중치를 올리지 않는다.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Mapping
from pathlib import Path

from tokenizers import Tokenizer

from experiments.p1.spk1.common import rows
from fcl.runtime.manifest import sha256_file

ROW_FILES = {"pieces.jsonl": "piece", "questions.jsonl": "question", "oracle.jsonl": "oracle"}
WORLD, PLAN, CHECKS = "world.json", "plan.json", "checks.json"
RECORD_FILES = (*ROW_FILES, WORLD, PLAN)


def json_bytes(record, indent: int | None = None) -> bytes:
    text = json.dumps(
        record,
        ensure_ascii=False,
        indent=indent,
        separators=None if indent else (",", ":"),
        sort_keys=True,
        allow_nan=False,
    )
    return (text + "\n").encode("utf-8")


def write_records(folder: str | os.PathLike, records: Mapping) -> None:
    """점검 결과를 뺀 다섯 파일."""
    folder = Path(folder)
    for name, kind in ROW_FILES.items():
        rows.write_rows(folder / name, kind, records[name])
    rows.write_plan(folder / PLAN, records[PLAN])
    rows.create_once(folder / WORLD, json_bytes(records[WORLD]))


def write_checks(folder: str | os.PathLike, result: Mapping) -> None:
    rows.create_once(Path(folder) / CHECKS, json_bytes(result, indent=1))


def read_records(folder: str | os.PathLike) -> dict:
    folder = Path(folder)
    records = {name: rows.read_rows(folder / name, kind) for name, kind in ROW_FILES.items()}
    records[PLAN] = rows.read_plan(folder / PLAN)
    records[WORLD] = json.loads((folder / WORLD).read_bytes())
    return records


def read_checks(folder: str | os.PathLike) -> dict:
    return json.loads((Path(folder) / CHECKS).read_bytes())


def hashes(folder: str | os.PathLike, names=RECORD_FILES) -> dict[str, str]:
    return {name: sha256_file(Path(folder) / name) for name in sorted(names)}


def world_sha256(folder: str | os.PathLike) -> str:
    expected = sorted((*RECORD_FILES, CHECKS))
    if sorted(os.listdir(folder)) != expected:
        raise ValueError(f"a world folder has exactly these files: {expected}")
    pairs = [[name, digest] for name, digest in hashes(folder, expected).items()]
    text = json.dumps(pairs, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_tokenizers(folders: Mapping[str, str | os.PathLike]) -> tuple[dict, dict[str, str]]:
    """(짧은 이름마다의 tokenizer, tokenizer.json의 sha256)."""
    encoders, digests = {}, {}
    for key, folder in folders.items():
        path = Path(folder) / "tokenizer.json"
        if not path.is_file():
            raise ValueError(f"the tokenizer folder of {key} has no tokenizer.json")
        encoder = Tokenizer.from_file(str(path))
        encoder.no_truncation()
        encoder.no_padding()
        encoders[key], digests[key] = encoder, sha256_file(path)
    return encoders, digests

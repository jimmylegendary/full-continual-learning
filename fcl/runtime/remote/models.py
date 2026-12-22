"""인스턴스에서 도는 부분: revision을 고정해 모델을 받고 파일별 sha256을 남긴다."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable
from pathlib import Path

from fcl.runtime.manifest import sha256_file
from fcl.runtime.remote.connection import UsageError

MODEL_FILES_SCHEMA_VERSION = "fcl.model-files/v0"
# 추론에 쓰는 파일. 저장소의 다른 형식(onnx 등)은 받지 않는다.
DEFAULT_PATTERNS = ("*.json", "*.safetensors", "*.txt", "*.model", "*.jinja")
_TOKENIZER_FILES = ("tokenizer.json", "tokenizer.model")
_WEIGHT_INDEX = "model.safetensors.index.json"
_SPEC = re.compile(
    r"([A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*)@([0-9a-f]{40})"
)


def parse_model_spec(spec: str) -> tuple[str, str]:
    match = _SPEC.fullmatch(spec)
    if match is None:
        raise UsageError("model: use <org>/<name>@<40 hex commit revision>")
    return match.group(1), match.group(2)


def hash_snapshot(snapshot: Path) -> dict[str, str]:
    """snapshot의 파일별 sha256. Hugging Face cache의 link는 따라간다."""
    return {
        path.relative_to(snapshot).as_posix(): sha256_file(path)
        for path in sorted(snapshot.rglob("*"))
        if path.is_file()
    }


def _is_shard_name(name: object) -> bool:
    """snapshot 바로 아래의 `.safetensors` 파일 이름인가. 구분자가 없어 밖을 가리키지 못한다."""
    return (
        isinstance(name, str)
        and name.endswith(".safetensors")
        and "/" not in name
        and "\\" not in name
    )


def _index_shards(snapshot: Path) -> list[str]:
    """가중치 색인이 가리키는 조각 이름. 색인이 없으면 빈 목록이다.

    읽을 수 없거나 조각 이름이 규칙에 어긋나면 `ValueError`다.
    """
    index = snapshot / _WEIGHT_INDEX
    if not index.is_file():
        return []
    try:
        names = list(json.loads(index.read_bytes())["weight_map"].values())
    except (ValueError, KeyError, TypeError, AttributeError):
        names = []
    if not names:
        raise ValueError(f"a readable weight_map in {_WEIGHT_INDEX}")
    for name in names:
        if not _is_shard_name(name):
            raise ValueError(
                f"a plain *.safetensors file name for every shard in {_WEIGHT_INDEX}, "
                f"which names {name!a}"
            )
    return sorted(set(names))


def missing_files(snapshot: Path) -> list[str]:
    """모델을 올리는 데 필요한데 snapshot에 없는 것. 빈 목록이면 다 있다."""
    missing = []
    if not (snapshot / "config.json").is_file():
        missing.append("config.json")
    if not any((snapshot / name).is_file() for name in _TOKENIZER_FILES):
        missing.append("a tokenizer file (" + " or ".join(_TOKENIZER_FILES) + ")")
    if not any(path.is_file() for path in snapshot.glob("*.safetensors")):
        missing.append(
            "safetensors weights (this project loads only safetensors; a model published "
            "only in other formats is not accepted)"
        )
    try:
        missing += [name for name in _index_shards(snapshot) if not (snapshot / name).is_file()]
    except ValueError as error:
        missing.append(str(error))
    return missing


def download(
    spec: str, patterns: list[str], out_dir: Path, snapshot_download: Callable[..., str]
) -> Path:
    repo_id, revision = parse_model_spec(spec)
    out = out_dir / f"{repo_id.replace('/', '--')}@{revision}.json"
    out.unlink(missing_ok=True)  # 확인에 실패하면 앞서 만든 목록도 남기지 않는다.
    snapshot = Path(
        snapshot_download(repo_id=repo_id, revision=revision, allow_patterns=patterns)
    )
    if snapshot.name != revision:
        raise RuntimeError(f"{repo_id}: the downloaded snapshot is not the pinned revision")
    missing = missing_files(snapshot)
    if missing:
        raise RuntimeError(f"{repo_id}: the download is incomplete, missing: {'; '.join(missing)}")
    files = hash_snapshot(snapshot)
    unlisted = [name for name in _index_shards(snapshot) if name not in files]
    if unlisted:
        raise RuntimeError(f"{repo_id}: shards not in the hash list: {'; '.join(unlisted)}")
    record = {
        "schema_version": MODEL_FILES_SCHEMA_VERSION,
        "repo_id": repo_id,
        "revision": revision,
        "files": files,
    }
    out.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m fcl.runtime.remote.models")
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--model", required=True, action="append")
    parser.add_argument("--pattern", action="append")
    options = parser.parse_args(argv)
    from huggingface_hub import snapshot_download

    for spec in options.model:
        patterns = options.pattern or list(DEFAULT_PATTERNS)
        try:
            print(download(spec, patterns, options.out_dir, snapshot_download).name)
        except RuntimeError as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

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


def download(
    spec: str, patterns: list[str], out_dir: Path, snapshot_download: Callable[..., str]
) -> Path:
    repo_id, revision = parse_model_spec(spec)
    snapshot = Path(
        snapshot_download(repo_id=repo_id, revision=revision, allow_patterns=patterns)
    )
    if snapshot.name != revision:
        raise RuntimeError(f"{repo_id}: the downloaded snapshot is not the pinned revision")
    files = hash_snapshot(snapshot)
    if not files:
        raise RuntimeError(f"{repo_id}: no file matched the patterns")
    record = {
        "schema_version": MODEL_FILES_SCHEMA_VERSION,
        "repo_id": repo_id,
        "revision": revision,
        "files": files,
    }
    out = out_dir / f"{repo_id.replace('/', '--')}@{revision}.json"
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
        print(download(spec, patterns, options.out_dir, snapshot_download).name)
    return 0


if __name__ == "__main__":
    sys.exit(main())

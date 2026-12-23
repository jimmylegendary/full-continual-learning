"""장난감 세계의 시험이 함께 쓰는 것. tokenizer는 시험용이다(실제 기반의 것이 아니다)."""

from __future__ import annotations

import copy
import functools
import json
import re
from pathlib import Path

from experiments.p1.spk1.common import ids
from experiments.p1.spk1.common.codehash import REPO_ROOT
from experiments.p1.spk1.toy_world import build, checks
from tests.p1 import tiny_model

SPEC = REPO_ROOT / "experiments/p1/spk1/toy_world_spec.md"
MAIN = "toy1-main-2000"
CAL = "toy1-cal-1000"
WORLDS = (MAIN, "toy1-main-2001", "toy1-main-2002", CAL)
DIGESTS = {key: "0" * 64 for key in ids.BASES}


@functools.lru_cache(maxsize=1)
def encoders() -> dict:
    tokenizer = tiny_model.build_tokenizer().backend_tokenizer
    return {key: tokenizer for key in ids.BASES}


def save_tokenizer(folder: Path) -> Path:
    tiny_model.build_tokenizer().save_pretrained(folder)
    return folder


@functools.lru_cache(maxsize=None)
def _parts(world_id: str) -> build.Parts:
    return build.draw_world(world_id, encoders())


def parts(world_id: str = MAIN) -> build.Parts:
    """고쳐 써도 되는 사본."""
    return copy.deepcopy(_parts(world_id))


def render(world_id: str, drawn: build.Parts) -> dict:
    """파일에 쓰고 다시 읽은 것과 같은 꼴."""
    return json.loads(json.dumps(build.world_records(world_id, drawn, encoders(), DIGESTS)))


@functools.lru_cache(maxsize=None)
def _text(world_id: str) -> str:
    return json.dumps(build.world_records(world_id, _parts(world_id), encoders(), DIGESTS))


def world(world_id: str = MAIN) -> dict:
    """세계의 다섯 파일. 고쳐 써도 되는 사본이다."""
    return json.loads(_text(world_id))


def run(records: dict) -> dict:
    return checks.run(records, {}, {})


def by_id(records: dict, name: str) -> dict:
    key = {"pieces.jsonl": "piece_id"}.get(name, "question_id")
    return {row[key]: row for row in records[name]}


# --- 명세의 표 ---------------------------------------------------------------------


def section(title: str) -> str:
    """`## 3. ` 또는 `### 5.1 `처럼 시작하는 절의 글(다음 제목 앞까지)."""
    text = SPEC.read_text(encoding="utf-8")
    start = text.index(f"\n{title}") + 1
    following = re.search(r"\n#{2,3} ", text[start + 1 :])
    return text[start:] if following is None else text[start : start + 1 + following.start()]


def table(text: str, first: str) -> list[list[str]]:
    """머리의 첫 칸이 `first`인 표의 줄(머리와 구분선은 뺀다)."""
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(f"| {first} |"))
    rows = []
    for line in lines[start + 2 :]:
        if not line.startswith("|"):
            break
        rows.append([cell.strip() for cell in line.strip("|").split("|")])
    return rows


def quoted(cell: str) -> tuple[str, ...]:
    """칸 안에서 `...`로 감싼 글."""
    return tuple(re.findall(r"`([^`]+)`", cell))

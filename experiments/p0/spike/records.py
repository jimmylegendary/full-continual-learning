"""결과 폴더의 이름과 쓰기, part의 꼴, 근거 표시.

part는 계획한 자식 하나의 결과이고 자식마다 정확히 하나다. 자식이 끝까지 갔으면 자식이 쓰고, part 없이
끝났으면 부모가 쓴다. 부모가 쓴 part의 `weights_origin`은 null이다: 출처는 모델을 연 backend만 안다.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping
from pathlib import Path

from fcl.contracts import vocab
from fcl.contracts.canon import json_bytes, parse_json

RUN_FILE, WORLDS_FILE, WORLDS_DIR = "run.json", "worlds.json", "worlds"
ENDINGS_FILE = "endings.json"  # 부모가 본 자식마다의 끝
QUICK_FILE, SPIKE_FILE, TABLES_FILE = "quick.json", "spike.json", "tables.md"
PARTS, RAW, LOGS = "parts", "raw", "logs"

RUN_SCHEMA = "fcl.spike-run/v1"
PART_SCHEMA = "fcl.spike-part/v0"
OUTCOMES = ("ok", "oom", "error", "timeout")
VALUED = ("ok", "oom")  # 값을 낸 것
PINNED = "pinned-revision"
_PART_KEYS = frozenset(
    {
        "schema_version", "model", "model_id", "revision", "weights_origin", "device", "dtype",
        "name", "stage", "item", "config", "outcome", "reason", "world_hashes", "code",
        "omp_num_threads", "elapsed_s", "calls", "value",
    }
)  # fmt: skip


def temporary(path: Path) -> Path:
    """다 쓰기 전의 이름. 점으로 시작하는 것은 part로 읽지 않는다."""
    return path.with_name(f".{path.name}.{os.getpid()}.tmp")


def publish(written: Path, path: Path) -> None:
    """임시 이름을 제자리로 옮긴다. 이미 있으면 FileExistsError다."""
    try:
        path.lstat()
    except FileNotFoundError:
        written.rename(path)
        return
    raise FileExistsError(f"{path.name} is already there")


def write_once(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    written = temporary(path)
    with open(written, "xb") as stream:
        stream.write(data)
    publish(written, path)


def write_json(path: Path, record: Mapping) -> None:
    write_once(path, json_bytes(record) + b"\n")


def read_json(path: Path):
    return parse_json(path.read_bytes())


def part_path(folder: Path, label: str, name: str) -> Path:
    return folder / PARTS / label / f"{name}.json"


def split_name(name: str) -> tuple[str, str, str]:
    """`<단계>.<항목>.<설정>`. 설정에는 점이 있을 수 있다."""
    stage, item, config = name.split(".", 2)
    return stage, item, config


def make_part(
    run: Mapping, label: str, name: str, *, outcome: str, reason: Mapping | None = None,
    value: Mapping | None = None, elapsed_s: float, weights_origin: str | None = None,
    dtype: str | None = None, world_hashes: Mapping | None = None,
    omp_num_threads: str | None = None, calls: Mapping | None = None,
) -> dict:  # fmt: skip
    model = next(model for model in run["models"] if model["label"] == label)
    stage, item, config = split_name(name)
    return {
        "schema_version": PART_SCHEMA,
        "model": label,
        "model_id": model["id"],
        "revision": model["revision"],
        "weights_origin": weights_origin,
        "device": run["arguments"]["device"],
        "dtype": dtype,
        "name": name,
        "stage": stage,
        "item": item,
        "config": config,
        "outcome": outcome,
        "reason": reason,
        "world_hashes": world_hashes,
        "code": run["code"],
        "omp_num_threads": omp_num_threads,
        "elapsed_s": round(elapsed_s, 3),
        "calls": calls,
        "value": value,
    }


def check_part(record: object, label: str, name: str) -> None:
    """그 자식의 part인가. 아니면 ValueError다."""
    if not isinstance(record, dict) or set(record) != _PART_KEYS:
        raise ValueError("not a part")
    if (record["schema_version"], record["model"], record["name"]) != (PART_SCHEMA, label, name):
        raise ValueError("the part of another child")
    if (record["stage"], record["item"], record["config"]) != split_name(name):
        raise ValueError("the part contradicts its name")
    if record["outcome"] not in OUTCOMES:
        raise ValueError("an unknown outcome")
    if record["weights_origin"] not in (None, *vocab.WEIGHTS_ORIGINS):
        raise ValueError("an unknown origin of the weights")
    if (record["outcome"] == "ok" and record["value"] is None) or (
        record["outcome"] not in VALUED and record["value"] is not None
    ):
        raise ValueError("the value does not fit the outcome")


def reason_text(reason: Mapping | None) -> str:
    """`reason`을 한 줄로."""
    if reason is None:
        return ""
    match reason["kind"]:
        case "exception":
            text = f"{reason['name']}: {reason['text']}"
        case "signal":
            text = f"신호 {reason['signal']}로 끝났다"
        case "exit":
            text = f"part를 쓰지 않고 종료 코드 {reason['exit_code']}로 끝났다"
        case "timeout":
            text = f"시간 한도 {reason['limit_s']}초를 넘어 부모가 끝냈다"
        case _:
            text = str(reason.get("text", reason["kind"]))
    line = " ".join(text.split())
    return line if len(line) <= 300 else line[:300] + " …"


# --- 근거 표시 -----------------------------------------------------------------------


def evidence_gaps(parts: Iterable[Mapping], clean: bool) -> list[str]:
    """고정 가중치와 깨끗한 코드로 잰 것이라고 말하지 못하는 까닭 전부.

    error와 timeout의 part는 값이 없어 출처를 보지 않는다. 값을 낸 part가 하나도 없으면 「모두 고정
    revision」이 저절로 참이 되므로 따로 센다.
    """
    origins = [part["weights_origin"] for part in parts if part["outcome"] in VALUED]
    gaps = []
    if not clean:
        gaps.append("코드 상태가 깨끗하지 않음")
    if any(origin != PINNED for origin in origins):
        gaps.append("가중치의 출처가 고정 revision이 아님")
    if not origins:
        gaps.append("값을 낸 part가 없음")
    return gaps


def is_evidence(parts: Iterable[Mapping], clean: bool, rehearsal: bool, small: bool) -> bool:
    return not rehearsal and not small and not evidence_gaps(parts, clean)


def headline(parts: Iterable[Mapping], clean: bool, rehearsal: bool, small: bool) -> str:
    """tables.md의 첫 줄."""
    if rehearsal:
        return "무작위 초기화 소형 모델, 근거 아님"
    if small:
        return "줄인 실행, 근거 아님"
    if gaps := evidence_gaps(parts, clean):
        return f"근거 아님: {', '.join(gaps)}"
    return "고정 revision의 가중치, 깨끗한 코드, 줄이지 않은 실행"


def flags(run: Mapping, parts: Iterable[Mapping]) -> dict:
    """결과 파일마다 붙이는 표시. `parts`는 그 파일에 든 것이다."""
    arguments = run["arguments"]
    rehearsal, small = arguments["rehearsal"], arguments["small"]
    return {
        "rehearsal": rehearsal,
        "small": small,
        "evidence": is_evidence(parts, not run["code"]["dirty"], rehearsal, small),
    }

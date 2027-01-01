"""실행 설정 파일(`fcl-runtime --config <파일>`): 프로토콜에 자리가 없는 값.

JSON 객체 하나이고 모르는 key는 거부한다.

| key | 값 |
|---|---|
| `model_dir` | 모델 파일이 있는 폴더. 없으면 backend가 로컬 cache에서 찾는다 |
| `on_shutdown` | shutdown이 하는 일. `close`(기본값)는 run을 닫고 `DONE`을 쓴다. `suspend`는 저장하고 중단해 다음 프로세스가 같은 run을 잇게 한다 |
| `rendering` | 조각의 렌더링(`obs`, `doc`) |
| `tiers` | `[{"tier": "in", "pieces": 12}, …]`. 작은 칸부터, `pieces`는 그 칸까지의 누적 조각 수 |
| `readout_mode` | run의 읽기 방식(`gen`, `choice-gen`, `choice-pmi`). run manifest에 봉인되고 다른 방식의 질문은 거부된다. 없으면 봉인하지 않고 어느 방식이든 받는다 |
| `diagnostic_input`, `diagnostic_input_sha256` | 진단 전송 파일과 기대 SHA-256. 세계 설정과 함께 쓴다 |
| `world` | `generator_version`, `world_sha256`, `split_id`, `seal_manifest_sha256`(null 가능), `reference_tokenizer_sha256` |
| `flags` | 세션을 연 명령의 인자에서 run manifest의 허용 목록에 있는 것(`manifest.select_flags`가 준 객체: `{"--arm": "ctx-full", …}`). 봉인할 때 `environment.flags`가 된다 |

`world`가 있으면 `rendering`과 `tiers`도 있어야 하고, 없으면 둘 다 없어야 한다. 세계가 없는
세션은 칸이 `in` 하나이고 조각 수의 경계가 없다.

**칸의 목록에는 물을 문항이 있는 칸만 적는다.** 채점 결과는 문항 없는 칸을 싣지 않고 장부는
과제 없는 칸이 있는 run을 끝난 run으로 받지 않는다. runtime은 정답 쪽 파일을 읽지 않아 이
전제를 스스로 확인하지 못한다. 전제가 깨진 run은 닫을 때의 자기 점검(`recorder`)이 INVALID로
만든다. 새 조각이 없는 칸은 `pieces`가 앞 칸과 같다.

`flags`는 여기서도 같은 허용 목록과 형식으로 다시 본다. 목록에 없는 이름과 형식에 맞지 않는 값은
거부한다.

정답 폴더를 적는 자리는 없다. 세계의 hash는 받은 값을 그대로 적고, 맞는지는 채점이 세계 폴더와
견준다.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fcl.contracts import vocab
from fcl.contracts.canon import (
    check_record,
    closed_object,
    compile_schema,
    nullable,
    parse_json,
    pattern,
)
from fcl.contracts.errors import FormatError
from fcl.runtime.manifest import MANIFEST_SCHEMA_V0, ManifestError, select_flags

ON_SHUTDOWN = ("close", "suspend")

_SHA256 = pattern(vocab.SHA256_PATTERN)
_DATA = MANIFEST_SCHEMA_V0["properties"]["data"]["properties"]  # manifest에 적을 수 있는 꼴
_CONFIG = compile_schema(
    closed_object(
        {},
        {
            "model_dir": pattern(r"[^\x00]+"),
            "on_shutdown": {"enum": list(ON_SHUTDOWN)},
            "rendering": {"enum": list(vocab.RENDERINGS)},
            "tiers": {
                "type": "array",
                "minItems": 1,
                "items": closed_object(
                    {
                        "tier": {"enum": list(vocab.TIERS)},
                        "pieces": {"type": "integer", "minimum": 0},
                    }
                ),
            },
            "readout_mode": {"enum": list(vocab.READOUT_MODES)},
            "diagnostic_input": pattern(r"[^\x00]+"),
            "diagnostic_input_sha256": _SHA256,
            "world": closed_object(
                {
                    "generator_version": _DATA["generator_version"],
                    "world_sha256": _SHA256,
                    "split_id": _DATA["split_id"],
                    "seal_manifest_sha256": nullable(_SHA256),
                    "reference_tokenizer_sha256": _SHA256,
                }
            ),
            "flags": {"type": "object", "additionalProperties": {"type": ["string", "boolean"]}},
        },
    )
)


@dataclass(frozen=True)
class Tier:
    name: str
    pieces: int | None  # 이 칸까지의 누적 조각 수. None이면 경계가 없다(세계 없는 세션)


@dataclass(frozen=True)
class RunConfig:
    """기본값은 세계 없는 세션이다."""

    model_dir: str | None = None
    on_shutdown: str = "close"
    rendering: str | None = None
    tiers: tuple[Tier, ...] = (Tier("in", None),)
    world: Mapping[str, str | None] | None = None
    readout_mode: str | None = None
    flags: Mapping[str, str | bool] = field(default_factory=dict)
    diagnostic_input: str | None = None
    diagnostic_input_sha256: str | None = None

    @classmethod
    def from_record(cls, record: Any) -> RunConfig:
        check_record(record, _CONFIG, "config")
        given = dict(record)
        if len({"world", "rendering", "tiers"} & set(given)) not in (0, 3):
            raise FormatError("config: world, rendering and tiers come together")
        diagnostic = {"diagnostic_input", "diagnostic_input_sha256"} & given.keys()
        if diagnostic and (len(diagnostic) != 2 or "world" not in given):
            raise FormatError("config: diagnostic input, its SHA-256 and a world come together")
        if "world" in given:
            given["tiers"] = tuple(Tier(row["tier"], row["pieces"]) for row in given["tiers"])
            _check_tiers(given["tiers"])
            world = given["world"]
            if world["split_id"] == "sealed" and world["seal_manifest_sha256"] is None:
                raise FormatError("config: the sealed split needs its seal manifest hash")
        try:
            known = select_flags(flag_arguments(given.get("flags", {})))
        except ManifestError as error:
            raise FormatError(f"config: {error}") from None
        if known != given.get("flags", {}):
            raise FormatError("config: flags has a name outside the run manifest's allowlist")
        return cls(**given)


def flag_arguments(flags: Mapping[str, str | bool]) -> list[str]:
    """`select_flags`가 준 객체를 그 함수가 다시 읽을 명령 인자로."""
    return [name if value is True else f"{name}={value}" for name, value in flags.items()]


def _check_tiers(tiers: tuple[Tier, ...]) -> None:
    places = [list(vocab.TIERS).index(tier.name) for tier in tiers]
    if places != sorted(set(places)):
        raise FormatError("config: tiers go from the smallest up, each once")
    counts = [tier.pieces for tier in tiers]
    if counts != sorted(counts):
        raise FormatError("config: pieces is cumulative and cannot become smaller")


def read_config(path: str | os.PathLike) -> RunConfig:
    try:
        data = Path(path).read_bytes()
    except OSError as error:
        raise FormatError(f"config: the file cannot be read ({type(error).__name__})") from None
    return RunConfig.from_record(parse_json(data))

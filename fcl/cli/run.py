"""run 폴더와, 세션을 연 설정의 사본을 읽는다.

**run의 상태.** `DONE`이 있으면 거기 적힌 상태(OK, INVALID, FAILED)이고, 없으면 `events.jsonl`의 끝 줄로
가른다: `suspend`면 `SUSPENDED`(`fcl session resume`이 잇는다), 아니면 `UNFINISHED`다. 끝나지 않은 run은
돌고 있거나 shutdown 없이 죽은 것이고, 죽은 것은 이을 수 없다. 폴더가 있다는 것만으로는 run이 시작됐다고
보지 않는다.

**설정의 사본**(`<상태 폴더>.cli/session.json`)에는 run manifest에 없는 것이 있다: 칸마다의 누적 조각 수,
끝낼 때 하는 일, 유휴 상한. 모델 폴더와 진단 전송 경로는 적지 않는다. 진단 입력은 run manifest의 hash와
attested copy로 이어받는다. run 폴더는 통신 폴더에서 본 상대 경로라, 둘을 함께 옮기면 그대로 맞는다.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from fcl.cli import transport
from fcl.contracts.canon import check_record, closed_object, compile_schema, parse_json
from fcl.contracts.errors import INTERNAL, ContractError, FormatError
from fcl.runtime import manifest as records
from fcl.runtime.config import RunConfig

SETTINGS_SCHEMA_VERSION = "fcl.cli-session/v0"
SUSPENDED = "SUSPENDED"
UNFINISHED = "UNFINISHED"

_TEXT = {"type": "string", "minLength": 1}
_SETTINGS = compile_schema(
    closed_object(
        {
            "schema_version": {"const": SETTINGS_SCHEMA_VERSION},
            "run_id": _TEXT,
            "run_dir": _TEXT,
            "config": {"type": "object"},  # `RunConfig`가 검사한다
            "idle_timeout": {"type": "integer", "minimum": 1},
        }
    )
)


class Run:
    """run 폴더 하나. 읽기만 한다."""

    def __init__(self, path: Path):
        self.path = path

    def manifest(self) -> dict:
        try:
            return records.read_manifest(self.path)
        except (OSError, records.ManifestError) as error:
            text = str(error) if isinstance(error, records.ManifestError) else type(error).__name__
            raise FormatError(f"the run folder has no readable run manifest ({text})") from None

    def done(self) -> dict | None:
        """`DONE`. 없으면 None이고, 있는데 읽을 수 없으면 오류다."""
        try:
            return records.read_done(self.path)
        except FileNotFoundError:
            return None
        except (OSError, ValueError, RecursionError) as error:
            raise ContractError(INTERNAL, f"DONE cannot be read ({type(error).__name__})") from None

    def events(self) -> list[dict]:
        """읽을 수 있는 이벤트. 프로세스가 죽으며 쓰다 만 끝 줄은 뺀다."""
        try:
            data = (self.path / records.EVENTS_NAME).read_bytes()
        except FileNotFoundError:
            return []
        found = []
        for line in data.splitlines(keepends=True):
            try:
                event = parse_json(line)
            except FormatError:
                event = None
            if not line.endswith(b"\n") or not isinstance(event, dict):
                event = {}
            found.append(event)
        return found

    def state(self) -> tuple[str, str | None]:
        """상태와, 그것이 OK가 아닌 `DONE`이면 까닭."""
        if (done := self.done()) is not None:
            return done["status"], done["reason"]
        events = self.events()
        ended = bool(events) and events[-1].get("event") == "suspend"
        return (SUSPENDED if ended else UNFINISHED), None

    def tier(self) -> str:
        """지금 칸: 칸을 실은 마지막 이벤트의 것. 아직 없으면 첫 칸이다."""
        tiers = self.manifest()["data"]["tiers"]
        for event in reversed(self.events()):
            if event.get("tier") in tiers:
                return event["tier"]
        return tiers[0]


@dataclass(frozen=True)
class Settings:
    """세션을 연 설정. `config`는 모델 폴더를 뺀 실행 설정이다."""

    run_dir: Path
    config: Mapping
    idle_timeout: int

    @property
    def run(self) -> Run:
        return Run(self.run_dir)

    @property
    def pieces(self) -> dict[str, int | None]:
        """칸 → 누적 조각 수. 세계가 없는 세션은 경계가 없다."""
        return {tier.name: tier.pieces for tier in RunConfig.from_record(self.config).tiers}

    def write(self, state: Path) -> None:
        comm = transport.make_comm_dir(state)
        config = {
            name: value
            for name, value in self.config.items()
            if name not in {"model_dir", "diagnostic_input", "diagnostic_input_sha256"}
        }
        record = {
            "schema_version": SETTINGS_SCHEMA_VERSION,
            "run_id": self.run_dir.name,
            "run_dir": os.path.relpath(self.run_dir, comm),
            "config": config,
            "idle_timeout": self.idle_timeout,
        }
        transport.write_atomically(comm / transport.SETTINGS, record)


def read_settings(state: Path) -> Settings:
    comm = transport.comm_dir(state)
    try:
        record = parse_json((comm / transport.SETTINGS).read_bytes())
    except (FileNotFoundError, NotADirectoryError):
        raise FormatError(
            f"no session was started on this state folder ({comm.name}/{transport.SETTINGS} "
            "is missing)"
        ) from None
    check_record(record, _SETTINGS, transport.SETTINGS)
    RunConfig.from_record(record["config"])
    run_dir = Path(os.path.abspath(comm / record["run_dir"]))
    if run_dir.name != record["run_id"]:
        raise FormatError(f"{transport.SETTINGS}: run_dir is not the folder of the run")
    return Settings(run_dir, record["config"], record["idle_timeout"])

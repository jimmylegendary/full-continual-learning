"""Melete 군의 빈 자리. 쓰지도 배우지도 답하지도 않는다.

군의 기제가 들어오기 앞에 그 군이 시험대의 계약(세션, 장부, 저장과 복원, 채점)을 지나는지만 본다.
동작하는 군처럼 보이지 않게 하는 것이 셋이다.

- **답.** 모델을 부르지 않고 모든 질문에 `unavailable`로 답한다. 기반 모델에 질문만 물어 답하면 이 군의
  이름으로 `base`의 점수가 찍힌다. 채점은 채점한 문항 0, 정답률 NOT RUN이 된다.
- **설정.** `arm_manifest`에 `placeholder`가 있다. 정의된 arm의 설정이 쓰는 `definition_sha256`은 두지 않고
  들어올 정의의 hash를 `planned_definition_sha256`에 적는다. 그래서 `arms.check_manifest`가 거부한다.
- **표지.** run 폴더에 `placeholder.json`을 쓴다.

문서에 없는 표지 파일과 빈 자리의 설정 칸은 이 코드가 정한다.

조각은 시험대의 조각 버퍼(`TransformerAdapter`)에 쌓는다. 그래서 철회, 교체, 저장, 복원은 실제로 된다. state의
bytes는 그 버퍼의 크기이고 배운 것이 아니다. 능력은 투입을 다시 여는 것뿐이다. 정의에 있는 Sleep과 store를
흉내 내지 않고 UNSUPPORTED_OP로 거부한다.

**표지를 쓰는 때.** run manifest를 봉인한 뒤 표지를 확인하는 첫 호출이다. 여는 동안 쓴 파일은 시작이 실패하면
남으므로 그때는 쓰지 않는다. 중단할 때 저장본을 남기는 호출도 표지를 확인한다. 시험대의 중단 이벤트에는 표지의
hash가 없다. 새 세션의 첫 state digest는 표지를 만들지 않는다. 표지를 쓰거나 run을 이어받은 뒤에는 state digest도
호출마다 파일을 읽어 기대하는 bytes와 견준다. 파일을 읽을 수 없거나 bytes가 다르면 LEDGER_MISMATCH를 내고 그 실패를
세션에 latch한다. 파일을 되돌려도 이후 state digest는 계속 LEDGER_MISMATCH다. 이어받은 run인지는 열 때 run
폴더에 `manifest.json`이 있는가로 안다. shutdown에는 어댑터 호출이 따로 없다. runtime이 닫는 과제 구간이나
중단 저장본을 점검하며 state digest를 부를 때만 마지막 확인이 일어난다.

runtime은 `experience_add`, 철회, 교체를 원천 장부에 먼저 기록한 뒤 어댑터를 부른다. 그래서 표지 검사 실패가
나면 해당 요청이 장부에 남을 수 있지만, 어댑터는 표지를 확인한 뒤에만 조각 버퍼를 바꾸므로 그 버퍼는 그대로다.

진짜 어댑터는 이 class를 고치지 않고 새로 만든다.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from pathlib import Path

from fcl.bench.arms.adapter import TransformerAdapter
from fcl.bench.arms.manifest import MAX_NEW_TOKENS
from fcl.contracts.adapter import (
    Answer,
    Backend,
    Capabilities,
    GroupAdapter,
    Meter,
    SessionSpec,
    SourcePiece,
    StateChange,
    arm_manifest_sha256,
)
from fcl.contracts.canon import (
    check_record,
    closed_object,
    compile_schema,
    json_bytes,
    parse_json,
    pattern,
)
from fcl.contracts.errors import LEDGER_MISMATCH, ContractError, FormatError
from fcl.contracts.files import Question
from fcl.contracts.vocab import SHA256_PATTERN
from fcl.model.contracts.arms import DEFINITION_SHA256, definition
from fcl.runtime.manifest import MANIFEST_NAME

MARKER_FILE = "placeholder.json"
MARKER_SCHEMA = "fcl.model.placeholder/v0"
NOTE = "빈 자리다. 이 run은 이 군의 결과가 아니다"

_NAME = {"type": "string", "minLength": 1}
_MARKER = compile_schema(
    closed_object(
        {
            "schema_version": {"const": MARKER_SCHEMA},
            "group": _NAME,
            "arm": _NAME,
            "planned_definition_sha256": pattern(SHA256_PATTERN),
            "arm_manifest_sha256": pattern(SHA256_PATTERN),
            "note": {"const": NOTE},
        }
    )
)


def placeholder_manifest(group: str, arm: str) -> dict:
    """빈 자리의 arm 설정. `arm`이 `group`의 정의된 arm이 아니면 거부한다.

    `max_new_tokens`는 run manifest가 1 이상의 정수를 요구해서 둔다. 답을 만들지 않으므로 뜻이 없다.
    """
    if definition(arm).group != group:
        raise FormatError(f"placeholder: arm '{arm}' is not an arm of the group '{group}'")
    return {
        "arm": arm,
        "group": group,
        "placeholder": True,
        "answers": "none",
        "writes": "none",
        "sleep": "none",
        "store": False,
        "planned_definition_sha256": DEFINITION_SHA256[arm],
        "max_new_tokens": MAX_NEW_TOKENS,
    }


def marker_bytes(group: str, arm: str) -> bytes:
    """표지 파일의 내용: 정규 JSON 한 줄."""
    manifest = placeholder_manifest(group, arm)
    record = {
        "schema_version": MARKER_SCHEMA,
        "group": group,
        "arm": arm,
        "planned_definition_sha256": manifest["planned_definition_sha256"],
        "arm_manifest_sha256": arm_manifest_sha256(manifest),
        "note": NOTE,
    }
    return json_bytes(record) + b"\n"


def read_marker(run_dir: str | Path) -> dict | None:
    """run 폴더의 표지. 파일이 없으면 None이고, 정규 JSON 한 줄이 아니거나 칸이 틀리면 거부한다.

    칸의 꼴만 본다. 두 hash가 지금 코드의 정의와 설정의 것인지는 보지 않는다.
    """
    try:
        data = (Path(run_dir) / MARKER_FILE).read_bytes()
    except FileNotFoundError:
        return None
    record = parse_json(data)
    check_record(record, _MARKER, MARKER_FILE)
    if json_bytes(record) + b"\n" != data:
        raise FormatError(f"{MARKER_FILE}: not one line of canonical JSON")
    return record


class PlaceholderAdapter(TransformerAdapter):
    """군 하나의 빈 자리. 하위 class가 `GROUP`과 `ARM`을 준다."""

    GROUP: str
    ARM: str

    def capabilities(self) -> Capabilities:
        return Capabilities(reopen_feed=True)

    def open_session(self, spec: SessionSpec, backend: Backend, meter: Meter) -> None:
        if (spec.group, spec.arm) != (self.GROUP, self.ARM):
            raise FormatError(
                f"placeholder of {self.GROUP}/{self.ARM}: cannot open {spec.group}/{spec.arm}"
            )
        # 조각 버퍼만 빌린다. 시험대의 것은 자기 군의 arm으로만 열리고, 그 arm의 답과 설정은 아래에서 덮는다
        bench = dataclasses.replace(spec, group="transformer", arm="base")
        super().open_session(bench, backend, meter)
        self._run_dir = Path(spec.run_dir)
        self._resumed = (self._run_dir / MANIFEST_NAME).exists()
        self._marked = False
        self._broken = False

    def arm_manifest(self) -> Mapping:
        return placeholder_manifest(self.GROUP, self.ARM)

    def _mark(self) -> None:
        """봉인 뒤의 호출마다 부른다. 새 run의 첫 호출은 표지를 쓰고, 그 뒤에는 견준다."""
        if self._broken:
            raise ContractError(
                LEDGER_MISMATCH, f"{MARKER_FILE} failed a previous marker check"
            )
        try:
            path, data = self._run_dir / MARKER_FILE, marker_bytes(self.GROUP, self.ARM)
            if self._resumed or self._marked:
                try:
                    matches = path.read_bytes() == data
                except OSError:
                    matches = False
                if not matches:
                    raise ContractError(
                        LEDGER_MISMATCH,
                        f"{MARKER_FILE} does not match the expected placeholder marker",
                    )
            else:
                with path.open("xb") as file:
                    file.write(data)
            self._marked = True
        except Exception:
            self._broken = True
            raise

    def state_digest(self) -> str:
        """표지가 이미 있거나 실패를 latch했으면 먼저 표지를 다시 확인한다."""
        if self._broken or self._marked or self._resumed:
            self._mark()
        return super().state_digest()

    # --- state: 표지를 본 뒤 조각 버퍼의 것을 그대로 부른다 ----------------------------------

    def feed_piece(self, piece: SourcePiece) -> StateChange:
        self._mark()
        return super().feed_piece(piece)

    def end_feed(self) -> StateChange:
        self._mark()
        return super().end_feed()

    def retract_source(self, root_id: str, remaining: Sequence[SourcePiece]) -> StateChange:
        self._mark()
        return super().retract_source(root_id, remaining)

    def replace_source(
        self, root_id: str, replacement: SourcePiece, remaining: Sequence[SourcePiece]
    ) -> StateChange:
        self._mark()
        return super().replace_source(root_id, replacement, remaining)

    def save(self, directory: Path) -> None:
        self._mark()
        super().save(directory)

    def restore(self, directory: Path) -> StateChange:
        self._mark()
        return super().restore(directory)

    # --- 답과 없는 능력 -----------------------------------------------------------------

    def ask(self, question: Question, mode: str) -> Answer:
        self._mark()
        planned = {
            "group": self.GROUP,
            "arm": self.ARM,
            "planned_definition_sha256": DEFINITION_SHA256[self.ARM],
        }
        return Answer("", None, "unavailable", trace={"placeholder": planned})

    def diff(self) -> Mapping:
        return GroupAdapter.diff(self)  # 조각 버퍼의 것을 쓰지 않는다: UNSUPPORTED_OP

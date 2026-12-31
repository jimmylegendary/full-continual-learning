"""감사 결과의 모양: 점검마다 이름, 값, 기준, 상태. 종료 코드도 여기서 정한다.

    {"schema_version": "fcl.audit/v0", ..., "checks": [
        {"name": "L12", "value": 0, "criterion": "0 ambiguous items", "status": "PASS"}, ...]}

상태는 넷이다.

- PASS, FAIL: 기준이 있는 점검의 판정
- REPORT: 판정하지 않고 값만 낸다
- NOT RUN: 돌리지 않았다. `reason`이 까닭을 말한다. 통과가 아니다

`reason`과 `findings`(어긋난 것의 앞 20개. 수가 칸이나 세계의 수로 정해지는 점검은 모두 적는다)는 있을
때만 있다. `value`가 어긋난 것의 전체 수다. 재지 못한 것, 비어 있는 것, 읽지 못한 것은 PASS로 적지 않는다.

`checks` 옆의 `known_limits`는 세기만 한 값이다(`limits`). 그 자체에는 상태가 없고 `failed`와 종료 코드에
들지 않는다. 그 가운데 셋은 `shortcuts`의 점검이 판정한다. 세계를 읽지 못했거나 재다가 멈췄으면 null이다.

종료 코드: 0 = 어긋난 것이 없다, 1 = FAIL이 있거나 읽지 못했다, 2 = 잘못된 인자나 거부, 4 = FAIL은
없지만 그 명령이 해야 하는 비교 하나가 돌지 않았다(`required`인 NOT RUN. 봉인이 없는 sealed의 비교, 주지
않은 분할과의 비교, 다른 tokenizer로 나눈 세계의 칸, 사전 점검에서 세계가 모자란 판정).
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fcl.contracts.canon import json_bytes
from fcl.contracts.errors import FormatError
from fcl.runtime.paths import check_under_results, real_path

SCHEMA_VERSION = "fcl.audit/v0"
PASS, FAIL, REPORT, NOT_RUN = "PASS", "FAIL", "REPORT", "NOT RUN"
FINDINGS_MAX = 20
EXIT_OK, EXIT_FAIL, EXIT_REFUSED, EXIT_INCOMPLETE = 0, 1, 2, 4

# 이 패키지가 돌리지 않는 점검(docs/18 §3.6의 표)과 그 까닭
NOT_RUN_HERE = {
    "L1": "needs a model: the base arm without the stream",
    "L2": "needs a trained classifier over the options of the train items",
    "L6": "needs a model: the completion probe without the stream",
    "L7": "needs a seal: the sentence about the valid date goes with sealed results",
    "L8": "needs a product agent and its tool log",
    "L9": "the runtime tests open the oracle path (tests/p0/test_runtime_guard.py)",
}


@dataclass(frozen=True)
class Check:
    name: str
    value: Any
    criterion: str
    status: str
    reason: str | None = None
    findings: tuple[str, ...] = ()
    required: bool = field(default=False, compare=False)  # NOT RUN이면 종료 코드에 드러난다

    def to_record(self) -> dict:
        record = {
            "name": self.name, "value": self.value, "criterion": self.criterion,
            "status": self.status,
        }  # fmt: skip
        if self.reason is not None:
            record["reason"] = self.reason
        if self.findings:
            record["findings"] = list(self.findings)
        return record


def zero(name: str, criterion: str, findings: Iterable[str], value: dict | None = None) -> Check:
    """어긋난 것이 0건이어야 하는 점검. `value`를 주면 그 옆에 `violations`로 수를 적는다."""
    found = tuple(findings)
    counted = len(found) if value is None else {"violations": len(found), **value}
    return Check(
        name, counted, criterion, FAIL if found else PASS, findings=found[:FINDINGS_MAX]
    )


def report(name: str, value: Any, criterion: str = "reported, not judged") -> Check:
    return Check(name, value, criterion, REPORT)


def not_run(name: str, reason: str, criterion: str = "-", *, required: bool = False) -> Check:
    return Check(name, None, criterion, NOT_RUN, reason, required=required)


def not_run_here() -> list[Check]:
    return [not_run(name, reason) for name, reason in NOT_RUN_HERE.items()]


def exit_code(checks: Sequence[Check]) -> int:
    if any(check.status == FAIL for check in checks):
        return EXIT_FAIL
    if any(check.status == NOT_RUN and check.required for check in checks):
        return EXIT_INCOMPLETE
    return EXIT_OK


def document(command: str, checks: Sequence[Check], **about: Any) -> dict:
    """파일로 쓰는 감사 결과."""
    return {
        "schema_version": SCHEMA_VERSION,
        "command": command,
        **about,
        "checks": [check.to_record() for check in checks],
        "failed": [check.name for check in checks if check.status == FAIL],
        "exit_code": exit_code(checks),
    }


def resolved(path: str | os.PathLike) -> Path:
    """`real_path`의 값. 풀 수 없으면 FormatError다."""
    try:
        return real_path(path)
    except (OSError, ValueError):
        raise FormatError("a path cannot be resolved") from None


def new_output(
    path: str | os.PathLike, inputs: Iterable[str | os.PathLike], environ=os.environ
) -> Path:
    """아직 없는, 입력 폴더 밖의 자리. 결과 폴더(`FCL_RESULTS_DIR`)가 있으면 그 아래여야 한다."""
    out = check_under_results(path, environ)
    if any(out.is_relative_to(resolved(folder)) for folder in inputs):
        raise FormatError("--out is outside the folders that are read")
    try:
        out.lstat()
    except FileNotFoundError:
        return out
    except OSError:
        raise FormatError("--out cannot be checked") from None
    raise FormatError("--out already exists")


def write(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "xb") as stream:
        stream.write(json_bytes(record) + b"\n")



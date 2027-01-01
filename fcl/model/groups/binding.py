"""arm의 정의, 시험대의 등록표, run manifest를 잇는 검사.

arm의 이름은 세 곳에 있다: 정의(`fcl.model.contracts.arms`), 등록표(`fcl.contracts.registry`), run마다의
manifest. run manifest에는 설정의 hash 하나만 있고 정의의 hash는 그 안에 덮여 있어 글자로 보이지 않는다.

- `registry_state`: 등록표에서 두 군이 함께 닫혀 있는가, HOPE만 열려 있는가, 함께 열려 있는가.
- `identify_run`: run 폴더 하나가 무엇인가. `bench`는 시험대의 arm, `placeholder`는 빈 자리, `defined`는
  정의된 arm의 진짜 어댑터의 것이다.
- `check_not_placeholder`: 빈 자리의 run을 군의 결과로 쓰지 못하게 한다.

run 폴더를 읽기만 한다. run manifest가 봉인한 것과 같은지, run이 온전히 끝났는지는 보지 않는다: 시험대의
채점(`fcl.bench.eval`)의 몫이다.

python -m fcl.model.groups.binding

은 이어짐, 등록표의 현재 상태와 바꿀 내용을 평문으로 낸다.

가정: P1을 P1a와 P1b로 나눈다(D-77의 추천안 (c)). 등록표에서 연 군마다 arm 하나만 열며, HOPE를 먼저
열고 Melete는 뒤에 연다. 등록표는 닫힘, HOPE만 열림, 두 군 열림을 허용하고, 그 밖의 상태는 거부한다.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from fcl.bench.eval.integrity import Run, arm_template, open_run
from fcl.contracts import registry
from fcl.contracts.adapter import arm_manifest_sha256
from fcl.contracts.errors import (
    GROUP_NOT_AVAILABLE,
    LEDGER_MISMATCH,
    ContractError,
    FormatError,
)
from fcl.model.contracts.arms import DEFINITION_SHA256, DEFINITIONS, ArmDefinition, definition
from fcl.model.contracts.records import RECORDS_FILE, parse_records
from fcl.model.groups.placeholder import MARKER_FILE, marker_bytes, placeholder_manifest

# 등록표를 열 때 `GROUP_ADAPTERS`에 넣을 줄과, `ARMS`에서 쓸 수 있게 할 arm
ADAPTER_PATHS: Mapping[str, str] = {
    "hope": "fcl.model.groups.hope:HopeAdapter",
    "melete": "fcl.model.groups.melete:MeleteAdapter",
}
ARM_OF_GROUP: Mapping[str, str] = {"hope": "hope-nosleep", "melete": "mel-full"}

# 정의의 칸 가운데 기제가 있는지를 말하는 것
_MECHANISMS = ("fast_branch", "writes", "judge", "rollback", "store", "sleep", "ask_back")


def _mismatch(problem: str) -> ContractError:
    return ContractError(LEDGER_MISMATCH, problem)


# --- 등록표 ---------------------------------------------------------------------------


def _group_state(group: str, adapters: Mapping, arms: Mapping, planned: Mapping) -> str | None:
    """군 하나의 상태. 어댑터, arm, 예정의 표가 서로 맞지 않으면 None이다."""
    phases = arms.get(group, {})
    usable = [arm for arm, phase in phases.items() if phase is None]
    arm = ARM_OF_GROUP[group]
    if (
        group not in adapters
        and usable == []
        and arm in phases
        and planned.get(group) == phases[arm]
    ):
        return "closed"
    if adapters.get(group) == ADAPTER_PATHS[group] and usable == [arm] and group not in planned:
        return "open"
    return None


def registry_state(
    adapters: Mapping[str, str] = registry.GROUP_ADAPTERS,
    arms: Mapping[str, Mapping[str, str | None]] = registry.ARMS,
    planned: Mapping[str, str] = registry.PLANNED_GROUPS,
) -> str:
    """두 군의 등록 조합을 반환한다. HOPE만 연 상태는 "hope-only"다."""
    states = {group: _group_state(group, adapters, arms, planned) for group in ARM_OF_GROUP}
    if broken := [group for group, state in states.items() if state is None]:
        raise _mismatch(
            f"registry: {', '.join(broken)}: the adapter, the arms and the planned groups disagree"
        )
    pair = (states["hope"], states["melete"])
    allowed = {
        ("closed", "closed"): "closed",
        ("open", "closed"): "hope-only",
        ("open", "open"): "open",
    }
    if pair not in allowed:
        shown = ", ".join(f"{group} is {state}" for group, state in states.items())
        raise _mismatch(f"registry: only HOPE may be open alone, but {shown}")
    return allowed[pair]


# --- 정의 -----------------------------------------------------------------------------


def missing(arm: str) -> tuple[str, ...]:
    """정의에는 있고 빈 자리에는 없는 기제의 칸. 빈 자리가 없는 arm은 BAD_REQUEST.

    빈 자리는 mel-full에 있다.
    """
    record = definition(arm).to_record()
    if arm != ARM_OF_GROUP["melete"]:
        raise FormatError(f"arm '{arm}' has no placeholder")
    return tuple(name for name in _MECHANISMS if record[name] not in (False, "none"))


# --- run 폴더 ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RunArm:
    """run 하나의 arm. `kind`는 bench, placeholder, defined의 하나다.

    `definition_sha256`은 이름의 정의의 hash다. bench와 placeholder의 run이 그 정의대로 돌았다는 뜻이
    아니다: bench의 설정에는 정의의 hash가 없고, 빈 자리는 정의의 기제를 갖지 않는다.
    """

    run_id: str
    group: str
    arm: str
    kind: str
    definition_sha256: str
    arm_manifest_sha256: str


def _read(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as error:
        raise _mismatch(f"{path.name} cannot be read ({type(error).__name__})") from None


def _recorded_manifest(data: bytes, arm: str) -> Mapping:
    """모델 쪽 기록의 arm 줄의 설정. `parse_records`가 그것을 `arms.check_manifest`로 본다."""
    records = parse_records(data)
    if [r["record_type"] == "arm" for r in records] != [True] + [False] * (len(records) - 1):
        raise _mismatch(f"{RECORDS_FILE}: the arm record comes first and only once")
    manifest = records[0]["manifest"]
    if manifest["name"] != arm:
        raise _mismatch(f"{RECORDS_FILE} is not that of the arm '{arm}'")
    return manifest


def _kind(run: Run) -> str:
    group, arm = run.execution["group"], run.arm
    marker, records = _read(run.path / MARKER_FILE), _read(run.path / RECORDS_FILE)
    if marker is not None and records is not None:
        raise _mismatch(f"both {MARKER_FILE} and {RECORDS_FILE} are there")
    if definition(arm).group != group:
        raise _mismatch(f"arm '{arm}' is not an arm of the group '{group}'")
    if marker is None and records is None:
        if not run.in_arm_group:
            raise _mismatch(f"group '{group}': neither {MARKER_FILE} nor {RECORDS_FILE} is there")
        if arm_template(run) is None:
            raise _mismatch(f"arm_manifest_sha256 is not that of the bench's arm '{arm}'")
        return "bench"
    if marker is not None:
        if arm != ARM_OF_GROUP["melete"]:
            raise _mismatch(f"{MARKER_FILE}: arm '{arm}' has no placeholder")
        if marker != marker_bytes(group, arm):
            raise _mismatch(f"{MARKER_FILE} is not that of the arm '{arm}'")
        kind, manifest = "placeholder", placeholder_manifest(group, arm)
    else:
        kind, manifest = "defined", _recorded_manifest(records, arm)
    if arm_manifest_sha256(manifest) != run.execution.get("arm_manifest_sha256"):
        raise _mismatch(f"arm_manifest_sha256 is not that of the {kind} arm '{arm}'")
    return kind


def identify_run(run_dir: str | Path) -> RunArm:
    """run 폴더가 어느 arm의 것이고 어떤 종류인가. 기록이 서로 맞지 않으면 LEDGER_MISMATCH.

    run manifest를 읽지 못하거나 세계가 없는 run은 BAD_REQUEST다(시험대의 `open_run`).
    """
    run = open_run(run_dir)
    try:
        kind = _kind(run)
    except ContractError as error:
        raise _mismatch(f"run '{run.run_id}': {error.message}") from None
    return RunArm(
        run_id=run.run_id,
        group=run.execution["group"],
        arm=run.arm,
        kind=kind,
        definition_sha256=DEFINITION_SHA256[run.arm],
        arm_manifest_sha256=run.execution["arm_manifest_sha256"],
    )


def check_not_placeholder(run_dir: str | Path) -> RunArm:
    """`identify_run`의 결과. 빈 자리의 run이면 GROUP_NOT_AVAILABLE.

    run을 결과로 쓰는 쪽은 채점의 확인(`check_scored`)까지 부른다.
    """
    found = identify_run(run_dir)
    if found.kind == "placeholder":
        raise ContractError(
            GROUP_NOT_AVAILABLE,
            f"run '{found.run_id}' is a placeholder: it is not a result of the group "
            f"'{found.group}'",
        )
    return found


# --- 평문 ------------------------------------------------------------------------------

_STATE_WORDS = {
    "closed": "지금 등록표는 닫혀 있다: 두 군의 어댑터와 arm을 쓸 수 없다.",
    "hope-only": "지금 등록표는 HOPE 군의 hope-nosleep을 열었다. hope와 Melete 군은 P1부터다.",
    "open": "지금 등록표는 열려 있다: 두 군의 이름으로 도는 것은 아래의 어댑터다.",
}
_DECIDED = (
    "닫힘, HOPE만 열림, 두 군 열림을 허용한다. Melete만 열리거나 어댑터와 arm과 예정의 표가 서로 맞지 "
    "않으면 거부한다. 각 열린 군에서는 지정 arm 하나만 허용한다.",
    f"run의 종류는 run 폴더의 파일로 정한다. {ARM_OF_GROUP['melete']}에 {MARKER_FILE}만 있으면 빈 자리"
    f"(placeholder), {RECORDS_FILE}만 있으면 정의된 arm(defined)이다. 시험대의 arm(bench)은 두 파일이 없다. "
    "자격 없는 arm에 표지가 있거나 두 파일이 함께 있거나 "
    "두 군의 run에서 모두 빠지면 거부한다.",
    "정한 종류의 설정을 다시 만들거나 읽어 그 hash가 run manifest의 execution.arm_manifest_sha256과 같은지 "
    "본다. 다르면 거부한다.",
    f"{RECORDS_FILE}에서는 arm 줄이 맨 앞에 하나뿐인지와 그 설정만 본다. 나머지 줄끼리의 규칙은 보지 않는다.",
)


def _places(arm: ArmDefinition) -> list[str]:
    """정의의 hash가 글자로 실리는 칸. run manifest에는 어느 arm의 것도 글자로 없다."""
    real = f"{RECORDS_FILE}의 arm 줄, manifest의 definition_sha256"
    if arm.name == ARM_OF_GROUP["melete"]:
        return [
            f"정의의 hash가 실리는 칸(빈 자리): {MARKER_FILE}의 planned_definition_sha256",
            f"정의의 hash가 실리는 칸(진짜 어댑터): {real}",
        ]
    if arm.group in ARM_OF_GROUP:
        return [f"정의의 hash가 실리는 칸(진짜 어댑터): {real}"]
    return ["정의의 hash가 실리는 칸: 없다. arm의 이름으로 정의의 표(DEFINITION_SHA256)에서 찾는다"]


def render() -> str:
    """정의, 등록표, run manifest의 이어짐의 평문. 같은 자료와 등록표면 늘 같은 글이다."""
    lines = [
        "arm의 정의, 시험대의 등록표, run manifest의 이어짐(docs/21-p1-melete-mvp.md 8.3절, "
        "docs/22-p0-p1-contract.md 1절)",
        "",
        _STATE_WORDS[registry_state()],
        "hope-nosleep은 빠른 가지에 쓰고 답한다. mel-full은 빈 자리다. hope는 Sleep이 갖춰진 뒤에 연다.",
        "",
        "기댄 가정: P1을 P1a와 P1b로 나눈다(D-77의 추천안 (c)). 등록표에서 연 군마다 arm 하나만 열며, "
        "HOPE를 먼저 열고 Melete는 뒤에 연다. 허용 상태는 닫힘, HOPE만 열림, 두 군 열림이다.",
        "",
        "문서에 없어 이 코드가 정한 것",
        *(f"  {number}. {item}" for number, item in enumerate(_DECIDED, 1)),
        "",
        f"arm {len(DEFINITIONS)}개. run manifest에는 설정의 hash(execution.arm_manifest_sha256)만 있고 정의의 "
        "hash는 글자로 없다.",
    ]
    for number, arm in enumerate(DEFINITIONS, 1):
        phase = registry.ARMS[arm.group][arm.name]
        lines += [
            "",
            f"{number}. {arm.name}",
            f"   군: {arm.group}",
            f"   등록표: {'지금 쓸 수 있다' if phase is None else f'{phase}부터'}",
            *(f"   {place}" for place in _places(arm)),
        ]
        if arm.name == ARM_OF_GROUP["melete"]:
            lines.append("   빈 자리에 아직 없는 것: " + ", ".join(missing(arm.name)))
    lines += [
        "",
        "등록표를 바꿀 것(fcl/contracts/registry.py)",
        "  1. GROUP_ADAPTERS에 넣을 HOPE 군의 줄",
        f'     "hope": "{ADAPTER_PATHS["hope"]}"',
        "  2. ARMS에서 쓸 수 있게 할 HOPE arm",
        '     hope의 "hope-nosleep": None',
        "  3. PLANNED_GROUPS에서 뺄 군: hope",
        "     Melete 군은 P1에 예정되어 있으며 T07b에서 다룬다.",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    print(render(), end="")

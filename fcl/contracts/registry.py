"""등록표: 군 이름, arm 이름, 확장 명령을 구현의 자리와 잇는다(docs/22 §1).

runtime과 CLI는 모델 역할의 코드를 직접 import하지 않고 여기의 문자열로 찾는다. 모델
역할은 구현이 생기면 표에 줄을 더한다. 표를 바꾸는 길은 함수의 인자뿐이다. 환경 변수나
명령 옵션으로는 바꿀 수 없다.

구현의 자리는 `패키지.모듈:이름` 꼴의 문자열이고, 부를 때 비로소 import한다.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from importlib import import_module
from typing import Any

from fcl.contracts import errors
from fcl.contracts.adapter import GroupAdapter
from fcl.contracts.errors import ContractError, FormatError

# --- 군 --------------------------------------------------------------------------

GROUP_ADAPTERS: Mapping[str, str] = {
    "transformer": "fcl.bench.arms.adapter:TransformerAdapter",
    "hope": "fcl.model.groups.hope:HopeAdapter",
}
# 이름은 정해졌지만 구현이 아직 없는 군과 그것이 들어오는 phase
PLANNED_GROUPS: Mapping[str, str] = {"melete": "P1"}


def group_adapter_path(group: str, table: Mapping[str, str] = GROUP_ADAPTERS) -> str:
    """군 어댑터의 자리. 아직 없는 군은 GROUP_NOT_AVAILABLE, 모르는 이름은 BAD_REQUEST."""
    if group in table:
        return table[group]
    if group in PLANNED_GROUPS:
        raise ContractError(
            errors.GROUP_NOT_AVAILABLE, f"group '{group}': {PLANNED_GROUPS[group]}부터"
        )
    raise FormatError("unknown group")


def load_group_adapter(
    group: str, table: Mapping[str, str] = GROUP_ADAPTERS
) -> type[GroupAdapter]:
    adapter = _load(group_adapter_path(group, table))
    if not (isinstance(adapter, type) and issubclass(adapter, GroupAdapter)):
        raise ContractError(errors.INTERNAL, f"group '{group}': not a GroupAdapter")
    return adapter


# --- arm -------------------------------------------------------------------------

# 군 → arm → 그 phase보다 앞에는 없다는 표시. None이면 지금 쓸 수 있다. 이 값은 그 phase에
# 반드시 들어온다는 약속이 아니다(선택 arm과 진단 arm이 있다). 이름이 유효한지와도 별개다:
# 표에 있는 이름은 아직 없어도 유효한 arm 이름이고, run manifest는 이 표의 이름을 모두 받는다.
# 군은 이름을 따른다: `hope`, `hope-nosleep`은 hope, `mel-`로 시작하는 것은 melete, 나머지는
# transformer. `hope`, melete, `*-adapt`, `ft-*`는 "P1", 그 밖은 "P0-2"다(docs/18 §4).
# `replay-only`는 이름 규칙의 예외다. melete의 `mel-full` 세션 안에서 도는 대조다.
ARMS: Mapping[str, Mapping[str, str | None]] = {
    "transformer": {
        "base": None,
        "ctx-full": None,
        "ctx-compact": None,
        "rag": None,
        "np0": "P0-2",
        "agent": "P0-2",
        "oracle-ctx": None,
        "oracle-ctx+k": None,
        "oracle-ctx-fill": None,
        "base-agent": "P0-2",
        "np1": "P0-2",
        "np2": "P0-2",
        "insight": "P0-2",
        "concept": "P0-2",
        "ctx-trunc": "P0-2",
        "ctx-full-adapt": "P1",
        "rag-adapt": "P1",
        "ft-full": "P1",
        "ft-lora": "P1",
        "ft-replay": "P1",
        "ft-full-adapt": "P1",
        "ft-lora-adapt": "P1",
        "ft-replay-adapt": "P1",
    },
    "hope": {
        "hope": "P1",
        "hope-nosleep": None,
    },
    "melete": {
        "mel-full": "P1",
        "mel-alwayswrite": "P1",
        "mel-fixdepth": "P1",
        "mel-lexroute": "P1",
        "mel-noask": "P1",
        "mel-nosleep": "P1",
        "mel-nostore": "P1",
        "mel-nostore-cap": "P1",
        "mel-noswitch": "P1",
        "mel-oracle": "P1",
        "mel-randalloc": "P1",
        "mel-randdelta": "P1",
        "mel-randjudge": "P1",
        "mel-revalloc": "P1",
        "mel-untrained": "P1",
        "replay-only": "P1",
    },
}


def check_arm(
    group: str, arm: str, table: Mapping[str, Mapping[str, str | None]] = ARMS
) -> None:
    """쓸 수 있으면 그냥 돌아온다. 아직 없으면 ARM_NOT_AVAILABLE, 모르는 이름은 BAD_REQUEST."""
    arms = table.get(group, {})
    if arm not in arms:
        raise FormatError(f"unknown arm of the group '{group}'")
    if (phase := arms[arm]) is not None:
        raise ContractError(errors.ARM_NOT_AVAILABLE, f"arm '{arm}': {phase}부터")


# --- 확장 명령 ---------------------------------------------------------------------


@dataclass(frozen=True)
class Command:
    """`path`는 `main(argv) -> 종료 코드` 함수의 자리다. `argv`는 명령 이름 뒤의 인자다.

    `help`가 따로 있어서 도움말을 낼 때는 구현을 import하지 않는다.
    """

    path: str
    help: str


# console script → 하위 명령의 이름 → 구현. 모델 역할의 하위 명령이 들어오는 자리다.
# 정답 폴더를 읽는 명령(모델 역할 전용 채점)은 fcl-eval에만 둔다(docs/22 C4).
COMMANDS: Mapping[str, Mapping[str, Command]] = {"fcl": {}, "fcl-eval": {}}


def load_command(
    program: str, name: str, table: Mapping[str, Mapping[str, Command]] = COMMANDS
) -> Callable[[Sequence[str]], int]:
    command = table.get(program, {}).get(name)
    if command is None:
        raise FormatError(f"unknown command of {program}")
    main = _load(command.path)
    if not callable(main):
        raise ContractError(errors.INTERNAL, f"command '{name}': not callable")
    return main


# ---------------------------------------------------------------------------------


def _load(path: str) -> Any:
    module, _, name = path.partition(":")
    try:
        return getattr(import_module(module), name)
    except (ImportError, AttributeError) as error:
        raise ContractError(errors.INTERNAL, f"cannot load {path}") from error

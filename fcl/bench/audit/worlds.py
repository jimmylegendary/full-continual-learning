"""세계 하나의 감사: 점검을 차례로 돌려 결과를 모은다.

첫 점검은 계약의 폴더 검사다. 그것이 어긋나면 뒤의 점검이 읽을 레코드가 없으므로 표지 비노출(V0-36)만
JSON 그대로 돌리고 나머지는 까닭과 함께 NOT RUN으로 적는다.

점검과 따로 `known_limits`(limits)를 함께 낸다. 세기만 한 값이고, 그 가운데 셋을 `shortcuts`가 판정한다.
세계 하나에서는 질문이 정답을 말하는가(question-color)만 판정하고 나머지 둘은 값만 낸다.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from fcl.bench.audit import exposure, limits, measures, validity
from fcl.bench.audit.heuristics import check_heuristics
from fcl.bench.audit.load import AuditWorld, check_seal, is_example, load_world
from fcl.bench.audit.report import FAIL, Check, not_run, not_run_here, zero
from fcl.bench.audit.shortcuts import SHORTCUTS, check_shortcuts
from fcl.bench.data.basis import ITEM_BASIS_FILE, ItemBasis, read_item_basis
from fcl.contracts import files
from fcl.contracts.errors import ContractError
from fcl.contracts.seal import Seal

_AFTER_CONTRACT = (
    *validity.BASIS_CHECKS, "near-names", "L11", "cuts", "L4", "L3", "L3-whole-domain",
    *SHORTCUTS, "new-name-rule", "session-start-as-switch", "label-distribution", "piece-lengths",
    "evidence-density",
)  # fmt: skip
_BASIS_FILE_CHECK = "item-basis-file"


@dataclass(frozen=True)
class WorldAudit:
    """`world`는 계약의 검사를 지나고 재생되는 세계의 것이다. 아니면 None이고 `known_limits`도 그렇다.

    `known_limits`는 재다가 멈췄을 때도 None이다. 그때는 `known-limits`가 FAIL이다.
    """

    manifest: Mapping | None
    checks: tuple[Check, ...]
    world: AuditWorld | None
    known_limits: Mapping | None = None

    def about(self) -> dict:
        """결과 파일의 맨 위에 점검과 나란히 적는 것."""
        if self.manifest is None:
            return {"world": None, "known_limits": None}
        told = {key: self.manifest[key] for key in
                ("world_id", "split", "seed", "generator_version", "world_sha256")}
        return {"world": {**told, "example": is_example(self.manifest)},
                "known_limits": self.known_limits}  # fmt: skip


def contract_check(root: Path, seal: Seal | None = None) -> Check:
    """계약의 폴더 검사. 읽지 못한 것도 어긋난 것이다.

    sealed 세계는 그 봉인을 확인했을 때만 읽는다(SealError). 세계 manifest를 읽지 못하면 어느
    분할인지 모르므로 폴더를 더 열지 않는다.
    """
    criterion = "0 violations of the world folder contract"
    try:
        manifest = files.read_world_manifest(root)
    except (OSError, ContractError) as error:
        reason = f"{files.WORLD_MANIFEST_NAME} cannot be read ({type(error).__name__})"
        return zero("contract", criterion, [reason])
    check_seal(manifest, seal)
    try:
        found = [f"{v.code} {v.path}: {v.detail}" for v in files.validate_world_dir(root)]
    except (OSError, ContractError) as error:
        found = [f"cannot be read ({type(error).__name__})"]
    return zero("contract", criterion, found)


def _basis(root: Path, example: bool) -> tuple[Check, dict[str, ItemBasis] | None]:
    """바탕 파일. 손으로 만든 예시 세계에만 없을 수 있다."""
    criterion = "the file is there and readable"
    try:
        records = read_item_basis(root)
    except FileNotFoundError:
        if example:
            reason = f"a hand-made example has no {ITEM_BASIS_FILE}"
            return not_run(_BASIS_FILE_CHECK, reason, criterion), None
        found = ["the file is missing"]
    except (OSError, ContractError) as error:
        found = [f"cannot be read ({type(error).__name__})"]
    else:
        return zero(_BASIS_FILE_CHECK, criterion, ()), {b.item_id: b for b in records}
    return zero(_BASIS_FILE_CHECK, criterion, found), None


def _run(name: str, check: Callable[[], Check | list[Check]]) -> list[Check]:
    """점검 하나. 레코드가 말이 되지 않아 끝까지 재지 못하면 그 점검이 FAIL이다."""
    try:
        found = check()
    except (OSError, ContractError, ValueError, LookupError) as error:
        return [Check(name, None, "the check can be run", FAIL,
                      f"stopped at {type(error).__name__}: {error}")]  # fmt: skip
    return [found] if isinstance(found, Check) else found


def _shortcuts(world: AuditWorld) -> tuple[dict | None, list[Check]]:
    """알려진 한계와 그 판정. 무엇 때문에 재지 못했든 다른 점검의 결과는 남고 FAIL이 까닭을 말한다."""
    try:
        known = limits.of_world(world)
    except Exception as error:
        reason = f"stopped at {type(error).__name__}: {error}"
        failed = Check("known-limits", None, "the known limits can be measured", FAIL, reason)
        return None, [failed, *(not_run(n, "the known limits were not measured")
                                for n in SHORTCUTS)]  # fmt: skip
    return known, _run(
        "shortcuts", lambda: check_shortcuts([known], judged=False, example=world.example)
    )


def audit_world(root: str | os.PathLike, counter, *, seal: Seal | None = None) -> WorldAudit:
    """세계 폴더 하나의 점검 전부. `root`는 이미 푼 경로다. 세계 폴더에는 쓰지 않는다.

    sealed 세계인데 확인한 봉인이 없거나 다른 봉인의 것이면 SealError다.
    """
    root = Path(root)
    checks = [contract_check(root, seal)]
    try:
        manifest = files.read_world_manifest(root)
    except (OSError, ContractError):
        manifest = None
    if checks[0].status == FAIL:
        if manifest is None:
            checks.append(not_run("V0-36", "the split of the world is not known"))
        else:
            checks += _run("V0-36", lambda: exposure.check_exposure(root))
        checks += [not_run(n, "the contract check failed") for n in _AFTER_CONTRACT]
        return WorldAudit(manifest, (*checks, *not_run_here()), None)

    basis_check, basis = _basis(root, is_example(manifest))
    try:
        world = load_world(root, basis)
    except (OSError, ContractError, ValueError, LookupError) as error:
        checks += [
            basis_check,
            Check("replay", None, "the statements of every cell replay", FAIL,
                  f"stopped at {type(error).__name__}: {error}"),
            *_run("V0-36", lambda: exposure.check_exposure(root)),
            *(not_run(name, "the statements do not replay") for name in _AFTER_CONTRACT),
        ]  # fmt: skip
        return WorldAudit(manifest, (*checks, *not_run_here()), None)
    checks += [zero("replay", "the statements of every cell replay", ()), basis_check]
    if basis is None:
        checks += [
            not_run(name, f"needs {ITEM_BASIS_FILE}")
            for name in (*validity.BASIS_CHECKS, "evidence-density")
        ]
    else:
        checks += _run("validity", lambda: validity.check_validity(world))
    known, shortcuts = _shortcuts(world)
    checks += [
        *_run("near-names", lambda: measures.check_near_names(world, counter)),
        *_run("L11", lambda: measures.check_option_lengths(world, counter)),
        *_run("cuts", lambda: measures.check_cuts(world, counter)),
        *_run("V0-36", lambda: exposure.check_exposure(root)),
        *_run("L4", lambda: measures.check_world_templates(world)),
        *_run("L3", lambda: check_heuristics([world], judged=False)),
        *shortcuts,
        *_run("reported", lambda: measures.reported_values(world, counter)),
        *not_run_here(),
    ]
    return WorldAudit(manifest, tuple(checks), world, known)


def failures(checks: Iterable[Check]) -> list[str]:
    return [check.name for check in checks if check.status == FAIL]

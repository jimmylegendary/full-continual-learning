"""세 분할이 겹치지 않는가(docs/18 §3.6). 이 검사는 저장소에서 이 모듈 하나에만 둔다.

- L4: 틀 묶음 사이의 4-gram과 hash. 코드에 든 묶음을 본다
- L5: 세계에 나온 이름과 질문에만 나온 이름의 문자열 일치. 첫 token 일치율은 값만 낸다
- L10: 이름을 지운 세계 구조의 중복. context 하나의 겹침은 비율로만 낸다(`canonical`)
- seed: 자기 분할의 범위에 있고 두 번 쓰이지 않는다. train에는 F3의 문항이 없다
- 생성기의 판: 세계가 모두 지금의 판이다. 판이 다른 세계는 한 결과에 합치지 않는다

sealed는 재료만 견준다: 봉인 파일과 기대 hash가 있으면 sealed의 틀 묶음과, 봉인에서 나온 seed로 지은
이름을 다른 분할과 견주고 세계는 만들지 않는다. 봉인이 없으면 그 비교는 돌지 않고, 그 사실이 종료
코드에 드러난다(`report.EXIT_INCOMPLETE`). sealed의 이름은 종류마다 청한 수를 다 지어야 한다: 모자라면
견준 것이 적으므로 어긋난 것이다. 이름을 하나도 견주지 못했으면 돌지 않은 것이다.

세계가 하나도 없으면 seed와 판을 견준 것이 아니므로 FAIL이고, train 세계가 없으면 F3-in-train은 L5, L10과
함께 NOT RUN이다.

세계를 다시 읽지 못하면 그 세계의 `read:<폴더>`가 FAIL이고 나머지 비교는 돌지 않는다.
"""

from __future__ import annotations

import os
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from fcl.bench.audit import split_text
from fcl.bench.audit.load import AuditWorld, is_example, load_world
from fcl.bench.audit.measures import new_names
from fcl.bench.audit.report import FAIL, PASS, REPORT, Check, not_run, report, zero
from fcl.bench.audit.worlds import contract_check
from fcl.bench.data.banks import TemplateBank
from fcl.bench.data.basis import ITEM_BASIS_FILE, read_item_basis
from fcl.bench.data.canonical import (
    context_overlap,
    context_structure_hash,
    duplicate_worlds,
    world_structure_hash,
)
from fcl.bench.data.names import KINDS, NameSupplyError
from fcl.bench.data.splits import load_split, sealed_seed, split_of_seed
from fcl.contracts.errors import ContractError
from fcl.contracts.seal import Seal, derive_sealed_seed

OPEN_SPLITS = ("train", "dev")
SEALED = "sealed-materials"
NO_WORLD = "no world was given"


def check_banks(banks: Mapping[str, object]) -> Check:
    """L4: 분할마다의 틀 묶음(`banks.TemplateBank`)."""
    leaks = split_text.check_banks(
        {split: bank.statement_templates() for split, bank in banks.items()},
        {split: bank.question_templates() for split, bank in banks.items()},
    )
    found = [
        f"4-gram {' '.join(gram.gram)!r}: {gram.question!r} and {gram.statement!r}"
        for gram in leaks.question_statement
    ] + [
        f"{pair.first_split} and {pair.second_split} share {pair.first_template!r}"
        for pair in leaks.statement_hashes
    ]
    return zero(
        "L4",
        "0 4-grams shared by question and statement templates; "
        "0 statement templates shared by two splits",
        found, {"splits": sorted(banks)},
    )  # fmt: skip


def check_split_names(names: Mapping[str, Iterable[str]], counter) -> list[Check]:
    """L5: {분할: 이름들}."""
    leaks = split_text.check_names(names, counter)
    found = [f"{name} is in {first} and {second}" for first, second, name in leaks.shared_strings]
    rates = {
        f"{first} in {second}": round(rate, 4)
        for (first, second), rate in leaks.first_token_rates.items()
    }
    counts = {split: len(set(values)) for split, values in names.items()}
    return [
        zero("L5", "0 names shared by two splits", found, {"names": counts}),
        report("L5-first-token", rates),
    ]


def check_structures(contexts: Mapping[str, Sequence[Sequence[Mapping]]]) -> list[Check]:
    """L10: {분할: 세계마다의 context 레코드들}."""
    worlds = {
        split: [world_structure_hash(world) for world in found]
        for split, found in contexts.items()
    }
    shapes = {
        split: [context_structure_hash(context) for world in found for context in world]
        for split, found in contexts.items()
    }
    found = [
        f"world structure {value[:12]} is in {list(splits)}"
        for value, splits in duplicate_worlds(worlds).items()
    ]
    counts = {split: len(values) for split, values in worlds.items()}
    overlap = {
        f"{first} in {second}": round(rate, 4)
        for (first, second), rate in context_overlap(shapes).items()
    }
    return [
        zero("L10", "0 world structures shared by two splits", found, {"worlds": counts}),
        report("L10-context-overlap", overlap, "reported: single contexts have few shapes"),
    ]


def check_versions(manifests: Sequence[Mapping]) -> Check:
    """세계들의 생성기 판이 한 가지이고 지금의 판이다. 어긋나면 세계마다의 판을 모두 적는다.

    손으로 만든 예시 세계만의 묶음은 지난다. 예시와 만든 세계가 섞이면 판이 다른 것이다. 지금의 판은
    생성기의 상수를 부를 때 읽는다: 이 패키지를 불러오는 것만으로 생성기가 불리지 않게 한다.
    """
    from fcl.bench.data.writer import GENERATOR_VERSION

    versions = Counter(manifest["generator_version"] for manifest in manifests)
    examples = bool(manifests) and all(map(is_example, manifests))
    good = examples or list(versions) == [GENERATOR_VERSION]
    found = [f"{m['world_id']}: {m['generator_version']}" for m in manifests]
    return Check(
        "generator-version", {"versions": dict(versions), "now": GENERATOR_VERSION},
        "every world is of the generator version of this code; hand-made examples only among "
        "themselves",
        PASS if good else FAIL, findings=() if good else tuple(found or [NO_WORLD]),
    )  # fmt: skip


def check_seeds(manifests: Sequence[Mapping]) -> Check:
    """seed가 자기 분할의 것이고 세계마다 다르다. 세계가 없으면 견준 것이 없다."""
    found, seen = [] if manifests else [NO_WORLD], {}
    for manifest in manifests:
        split, seed, name = manifest["split"], manifest["seed"], manifest["world_id"]
        if split == "sealed":
            named = manifest["seal"]
            good = seed == derive_sealed_seed(named["manifest_sha256"], named["index"])
            good = good and split_of_seed(seed) is None
        else:
            good = split_of_seed(seed) == split
        if not good:
            found.append(f"{name}: seed {seed} is not one of the {split} split")
        if seed in seen:
            found.append(f"{name}: seed {seed} is the seed of {seen[seed]} too")
        seen.setdefault(seed, name)
    return zero("seeds", "0 seeds outside their split or used twice", found)


def check_families(worlds: Sequence[AuditWorld]) -> Check:
    """train 세계에 F3의 문항이 없다. train 세계가 없으면 재지 못한 것이다."""
    criterion = "0 items of the family F3 in train worlds"
    train = [world for world in worlds if world.manifest["split"] == "train"]
    if not train:
        reason = "no world of the train split was given"
        return not_run("F3-in-train", reason, criterion, required=True)
    found = [
        f"{world.manifest['world_id']}: {item.item_id}"
        for world in train for item in world.items if item.family == "F3"
    ]  # fmt: skip
    return zero("F3-in-train", criterion, found)


@dataclass(frozen=True)
class SealedNames:
    """지은 이름(서로 다른 것)과, 종류마다 청한 수와 지은 수.

    지은 수는 이름을 받아 낸 횟수다. 세계마다 따로 지으므로 두 세계의 이름이 같을 수 있고, 그것은
    모자란 것이 아니다.
    """

    names: tuple[str, ...]
    asked: Mapping[str, int]
    made: Mapping[str, int]

    @property
    def short(self) -> list[str]:
        return [
            f"{kind}: {self.made[kind]} of the {asked} names could be made"
            for kind, asked in self.asked.items() if self.made[kind] < asked
        ]  # fmt: skip


def sealed_names(
    seal_file: str | os.PathLike,
    expected: str,
    counter,
    *,
    worlds: int,
    per_kind: Mapping[str, int],
) -> SealedNames:
    """봉인에서 나온 seed로 지은 sealed의 이름. 세계 `worlds`개에 해당하는 만큼이다."""
    materials = load_split("sealed", seal_path=seal_file, expected_hash=expected)
    found: dict[str, None] = {}
    made = dict.fromkeys(per_kind, 0)
    for index in range(worlds):
        provider = materials.name_provider(sealed_seed(seal_file, expected, index), counter)
        for kind, count in per_kind.items():
            for _ in range(count):
                try:
                    found[getattr(provider, kind)()] = None
                except NameSupplyError:  # 이 분할의 이름이 다했다. 모자란 수로 드러난다
                    break
                made[kind] += 1
    asked = {kind: worlds * count for kind, count in per_kind.items()}
    return SealedNames(tuple(found), asked, made)


def _load(root: Path) -> AuditWorld:
    try:
        basis = {record.item_id: record for record in read_item_basis(root)}
    except FileNotFoundError:  # 예시 세계. 생성한 세계의 것은 세계 감사가 잡는다
        basis = None
    return load_world(root, basis)


def names_of(world: AuditWorld) -> set[str]:
    return {name for names in world.names.values() for name in names} | new_names(world)


def load_banks(
    seal: Seal | None = None, seal_file: str | os.PathLike | None = None
) -> dict[str, TemplateBank]:
    """견줄 분할의 틀 모음. sealed의 것은 확인한 봉인이 있을 때만 든다."""
    banks = {split: load_split(split).bank for split in OPEN_SPLITS}
    if seal is not None:
        sealed = load_split("sealed", seal_path=seal_file, expected_hash=seal.manifest_sha256)
        banks["sealed"] = sealed.bank
    return banks


def audit_splits(
    roots: Sequence[Path],
    counter,
    *,
    seal: Seal | None = None,
    seal_file: str | os.PathLike | None = None,
    banks: Mapping[str, TemplateBank] | None = None,
) -> list[Check]:
    """세계 폴더들의 분할 사이 점검. `seal`은 `seal_file`을 기대 hash로 확인한 것이다.

    `banks`는 부르는 쪽이 이미 읽은 `load_banks`의 값이다. 없으면 여기서 읽는다.
    """
    checks, worlds, reason = [], [], "a world broke the contract"
    for root in roots:
        check = contract_check(root, seal)
        if check.status == FAIL:
            checks.append(Check(f"contract:{root.name}", check.value, check.criterion, FAIL,
                                findings=check.findings))  # fmt: skip
            continue
        try:
            worlds.append(_load(root))
        except (OSError, ContractError, ValueError, LookupError) as error:
            reason = "a world could not be read"
            told = f"stopped at {type(error).__name__}: {error}"
            checks.append(zero(f"read:{root.name}", "the world can be read again", [told]))
    if checks:
        names = ("generator-version", "seeds", "F3-in-train", "L4", "L5", "L10", SEALED)
        return checks + [not_run(name, reason) for name in names]
    checks.append(zero("contract", "0 violations of the world folder contract", ()))
    if lost := [w.manifest["world_id"] for w in worlds if w.basis is None and not w.example]:
        checks.append(zero("item-basis-file", f"{ITEM_BASIS_FILE} is there", lost))

    by_split: dict[str, list[AuditWorld]] = {}
    for world in worlds:
        by_split.setdefault(world.manifest["split"], []).append(world)
    manifests = [world.manifest for world in worlds]
    checks += [
        check_versions(manifests),
        check_seeds(manifests),
        check_families(worlds),
        check_banks(load_banks(seal, seal_file) if banks is None else banks),
    ]
    names = {
        split: set().union(*(names_of(world) for world in found))
        for split, found in by_split.items()
    }
    made = None
    lost = [split for split in OPEN_SPLITS if split not in by_split]
    if lost:
        reason = f"no world of the {' and '.join(lost)} split was given"
        checks += [not_run(name, reason, required=True) for name in ("L5", "L10")]
    else:
        if seal is not None:
            largest = max(by_split["dev"], key=lambda world: len(names_of(world)))
            per_kind = {kind: len(largest.names[kind]) for kind in KINDS}
            made = sealed_names(seal_file, seal.manifest_sha256, counter,
                                worlds=len(by_split["dev"]), per_kind=per_kind)  # fmt: skip
            names["sealed"] = names.get("sealed", set()).union(made.names)
        checks += check_split_names({split: sorted(found) for split, found in names.items()},
                                    counter)  # fmt: skip
        checks += check_structures(
            {split: [w.world["contexts"] for w in found] for split, found in by_split.items()}
        )
    if seal is None:
        reason = "the templates and names of the sealed split need a seal and its expected hash"
        checks.append(not_run(SEALED, reason, "part of L4 and L5", required=True))
    elif made is None:
        reason = "L5 did not run, so no name of the sealed split was compared"
        checks.append(not_run(SEALED, reason, "part of L4 and L5", required=True))
    else:
        value = {"names": len(names["sealed"]), "asked": dict(made.asked), "made": dict(made.made)}
        checks.append(
            Check(
                SEALED, value,
                "every name that was asked for is made; compared in L4 and L5; "
                "no sealed world is made, so L10 leaves it out",
                FAIL if made.short else REPORT, findings=tuple(made.short),
            )
        )  # fmt: skip
    return checks

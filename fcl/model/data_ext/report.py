"""재료의 보고: 관측 수별 식별 가능 질의 비율, 누수 감사, 두 dev의 겹침(docs/21-p1-melete-mvp.md
9.1절의 정보 원천).

감사는 시험대의 `fcl.bench.audit`을 부르기만 한다. 점검의 이름, 상태, 값은 시험대의 `Check` 그대로이고
여기서 더하는 것은 무엇을 본 점검인가(`Scoped`)와 「누수 0건」의 뜻(`leaks_zero`)뿐이다. 세계를 만들지
않고 모델에 묻지 않는다. 만드는 것은 이 package의 명령이다(`python -m fcl.model.data_ext`).

식별 가능 질의 비율은 (그 칸에서 답할 수 있는 문항의 수) ÷ (그 세계에서 답할 수 있는 문항의 수)다.
재료의 성질이고 모델의 점수가 아니다. 문서에 없어 이 코드가 정한 것은 `_DECIDED`에 있다.

가정: 정보 D는 같은 생성기의 합성 세계와 지어낸 세계 문서다(D-56의 추천안).
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from statistics import median

from fcl.bench.audit import report as bench, validity
from fcl.bench.audit.heuristics import check_heuristics
from fcl.bench.audit.report import Check
from fcl.bench.audit.splits import SEALED, audit_splits, check_structures
from fcl.bench.audit.worlds import WorldAudit, audit_world
from fcl.bench.data import writer
from fcl.bench.data.canonical import world_structure_hash
from fcl.bench.data.tokens import TokenCounter
from fcl.contracts import files, vocab
from fcl.contracts.errors import BAD_REQUEST, LEDGER_MISMATCH, ContractError
from fcl.model.data_ext import worlds as world_folders
from fcl.model.data_ext.partitions import PARTITIONS
from fcl.model.data_ext.worlds import MadeWorld, replay

SCHEMA_VERSION = "fcl.model.data-report/v0"
JUDGED_WORLDS = 5  # 시험대의 L3의 기준은 dev 다섯 세계를 합친 모집단의 것이다
BETWEEN = "between"
WHOLE = "over2"  # 세계 전체를 준 칸
DEV_A, DEV_B = (part.name for part in PARTITIONS.values() if part.split == "dev")
_WORLD_BASE_CHECKS = ("contract", "V0-36", "L3", "L4", "cuts")
_POST_CONTRACT_CHECKS = (
    *validity.BASIS_CHECKS, "near-names", "L11", "cuts", "L4", "L3", "L3-whole-domain",
    "new-name-rule", "session-start-as-switch", "label-distribution", "piece-lengths",
    "evidence-density",
)  # fmt: skip
_REPORTED_CHECKS = (
    "new-name-rule", "session-start-as-switch", "label-distribution", "piece-lengths",
    "evidence-density",
)  # fmt: skip

ASSUMPTION = "정보 D는 같은 생성기의 합성 세계와 지어낸 세계 문서다(D-56의 추천안)."
_DECIDED = (
    "식별 가능 질의 비율의 분모는 그 세계에서 답할 수 있는 문항 전체다. 되묻기 문항은 분자에도 "
    "분모에도 없다.",
    "「관측 수」는 그 칸까지 넣은 누적 조각 수다.",
    "누수 0건의 뜻은 아래 「누수 감사」에 적었다.",
    "계약의 검사에서 실패한 세계가 있는 분할은 남은 세계로 L3를 판정하지 않고 비율도 합치지 않는다.",
)
ZERO_MEANS = (
    "돌린 점검의 FAIL이 0이고, 꼭 돌아야 하는 점검 가운데 NOT RUN이 분할 사이의 "
    "sealed-materials 하나뿐이고, "
    "보고에 든 dev의 분할마다 세계를 합친 L3가 꼭 하나씩 있고 PASS인 것이다. 돌리지 않은 점검과 "
    "known_limits(정보를 읽지 않아도 풀리는 문항의 수)는 이 말에 들지 않는다."
)
NOTES = (
    "1/3/10 관측에서 식별 가능한 query 집합이 달라지면 같은 case의 학습곡선인 것처럼 보고하지 "
    "않는다(docs/08-evaluation.md).",
    "식별 가능 질의 비율은 재료의 성질이고 모델의 점수가 아니다.",
    "비율은 세 누적 분량 칸(in, near, over2)의 것이다. 관측 0/1/3/10의 칸은 생성기에 없어 NOT RUN",
    "sealed와의 대조는 NOT RUN",
    "이 생성기의 세계에서 transfer와 unknown의 점수는 근거로 쓰지 않는다. 정보를 읽지 않아도 풀리는 "
    "문항이 있다(known_limits).",
    "칸의 자르는 점과 규칙표의 모양이 tokenizer에 기댄다. 다른 tokenizer로 만든 세계에서는 조각 수, "
    "비율, 겹침이 다르므로 다시 낸다.",
)


# --- 식별 가능 질의 비율 ------------------------------------------------------------------


@dataclass(frozen=True)
class Cell:
    """세계 하나의 칸 하나. `pieces`는 그 칸까지의 누적 조각 수다."""

    rendering: str
    tier: str
    pieces: int
    identifiable: int  # 그 칸에서 답할 수 있는 문항
    answerable: int  # 그 세계에서 답할 수 있는 문항

    @property
    def ratio(self) -> Fraction:
        return Fraction(self.identifiable, self.answerable)


def identifiable(folder: str | os.PathLike) -> tuple[Cell, ...]:
    """비봉인 세계의 칸 여섯. 차례는 obs의 in, near, over2, doc의 in, near, over2다."""
    folder = Path(folder)
    world_folders._refuse_sealed(folder)
    items = [item for item in files.read_items(folder / files.ITEMS_FILE) if item.answerable]
    cuts = files.read_cuts(folder / files.CUTS_FILE)
    return tuple(
        Cell(
            rendering, tier, cuts[rendering][tier]["pieces"],
            len(files.cell_item_ids(items, rendering, tier)), len(items),
        )
        for rendering in vocab.RENDERINGS for tier in vocab.TIERS
    )  # fmt: skip


@dataclass(frozen=True)
class Spread:
    """분할 하나의 칸 하나를 세계들에 걸쳐 본 것. 조각 수와 비율은 (최소, 중앙, 최대)다."""

    partition: str
    rendering: str
    tier: str
    worlds: int
    pieces: tuple[float, float, float]
    ratio: tuple[Fraction, Fraction, Fraction]


def summary(rows: Iterable[tuple[str, Sequence[Cell]]]) -> tuple[Spread, ...]:
    """`rows`는 세계마다의 (분할, `identifiable`의 값)이다. 비율은 `Fraction`으로 셈한다."""
    found: dict[tuple[str, str, str], list[Cell]] = {}
    for name, cells in rows:
        for cell in cells:
            found.setdefault((name, cell.rendering, cell.tier), []).append(cell)
    return tuple(
        Spread(
            *key, len(cells),
            _spread([cell.pieces for cell in cells]), _spread([cell.ratio for cell in cells]),
        )
        for key, cells in found.items()
    )  # fmt: skip


def _spread(values: Sequence) -> tuple:
    return min(values), median(values), max(values)


# --- 감사 ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Scoped:
    """점검 하나와 그것이 본 것.

    `scope`는 세계 하나면 "dev-A/1000000" 꼴, 분할의 세계를 합친 것이면 분할의 이름, 분할 사이면
    "between"이다.
    """

    scope: str
    check: Check

    def to_record(self) -> dict:
        return {
            **self.check.to_record(), "scope": self.scope, "required": self.check.required
        }  # fmt: skip


def between_bands(
    dev_a: Sequence[Sequence[Mapping]], dev_b: Sequence[Sequence[Mapping]]
) -> list[Check]:
    """두 dev의 구조의 겹침(L10과 L10-context-overlap). 인자는 세계마다의 context 목록이다.

    시험대의 `audit_splits`는 manifest의 split으로 묶어 두 대역을 dev 하나로 보므로 둘 사이를 견주지
    않는다. 그래서 대역의 이름을 key로 주어 따로 부른다. 한쪽이 비면 견준 것이 없으므로 NOT RUN이다.
    """
    if not dev_a or not dev_b:
        reason = f"needs worlds of both {DEV_A} and {DEV_B}"
        return [bench.not_run("L10", reason, required=True)]
    return check_structures({DEV_A: dev_a, DEV_B: dev_b})


def merged_surface(audits: Sequence[WorldAudit]) -> list[Check]:
    """dev의 분할 하나의 세계를 합친 L3. 세계 하나라도 읽지 못했으면 나머지로 판정하지 않는다."""
    lost = sum(audit.world is None for audit in audits)
    if lost:
        reason = f"{lost} of the {len(audits)} worlds broke the contract or do not replay"
        return [bench.not_run("L3", reason, required=True)]
    enough = len(audits) >= JUDGED_WORLDS
    checks = check_heuristics([audit.world for audit in audits], judged=enough)
    if not enough:
        reason = f"the limits are for {JUDGED_WORLDS} dev worlds merged, not {len(audits)}"
        checks.append(bench.not_run("L3-limits", reason, required=True))
    return checks


def leaks_zero(scoped: Iterable[Scoped], bands: Iterable[str]) -> bool:
    """누수 0건인가. 뜻은 `ZERO_MEANS`에 있다. `bands`는 보고에 든 dev의 분할의 이름이다."""
    scoped = list(scoped)
    if any(one.check.status == bench.FAIL for one in scoped):
        return False
    lacking = [
        (one.check.name, one.scope) for one in scoped
        if one.check.status == bench.NOT_RUN and one.check.required
    ]  # fmt: skip
    if lacking != [(SEALED, BETWEEN)]:
        return False
    merged = [
        [one.check.status for one in scoped if (one.scope, one.check.name) == (band, "L3")]
        for band in bands
    ]
    return all(statuses == [bench.PASS] for statuses in merged)


# --- 보고 ---------------------------------------------------------------------------


def replayed(world: MadeWorld, counter: TokenCounter, folder: str | os.PathLike) -> dict:
    """`world`를 새 폴더 `folder` 안에 두 번 다시 만들어 셋이 같은지 본 결과."""
    told = {"partition": world.partition, "seed": world.seed, "world_sha256": world.world_sha256}
    original = Path(world.folder)
    try:
        if not original.is_dir():
            return {
                **told, "same": False,
                "reason": f"{files.WORLD_MANIFEST_NAME} is missing from the original world folder",
            }
        source = original.resolve()
        output = Path(folder).resolve()
        targets = (output, output / "first", output / "second")
        for target in targets:
            resolved = target.resolve()
            if (
                source == resolved or source in resolved.parents or resolved in source.parents
            ):
                raise ContractError(BAD_REQUEST, "the original world folder overlaps the replay output path")
    except (OSError, RuntimeError, ValueError) as error:
        raise ContractError(
            BAD_REQUEST, f"the original or replay path cannot be resolved ({type(error).__name__})"
        ) from None
    try:
        found = replay(world.partition, world.seed, counter, folder)
        if found != world.world_sha256:
            return {**told, "same": False, "reason": f"the world made again has the hash {found}"}
        world_folders.check_same(world.folder, Path(folder) / "first")
    except ContractError as error:
        if error.code != LEDGER_MISMATCH:
            raise
        return {**told, "same": False, "reason": error.message}
    return {**told, "same": True}


def _scoped_checks(scope: str, checks: Sequence[Check], *expected: str) -> list[Scoped]:
    """감사 호출이 내야 할 점검을 확인한 뒤 범위를 붙인다."""
    if missing := sorted(set(expected) - {check.name for check in checks}):
        raise ContractError(LEDGER_MISMATCH, f"{scope}: missing audit checks {', '.join(missing)}")
    return [Scoped(scope, check) for check in checks]


def _world_audit_requirements(checks: Sequence[Check]) -> tuple[str, ...]:
    """성공, 계약 실패, 재생 실패에서 world audit가 내야 할 고정 이름."""
    by_name = {check.name: check for check in checks}
    expected = list(_WORLD_BASE_CHECKS)
    contract = by_name.get("contract")
    if contract is None or contract.status != bench.PASS:
        return tuple(expected)

    replay_check = by_name.get("replay")
    expected += ["replay", "item-basis-file"]
    if replay_check is None or replay_check.status != bench.PASS:
        # replay 실패 뒤에는 나머지 점검이 각각 NOT RUN으로 기록된다.
        expected.extend(_POST_CONTRACT_CHECKS)
        return tuple(expected)

    expected += ["near-names", "L11", "cuts", "L4", "L3"]
    basis_file = by_name.get("item-basis-file")
    validity_error = by_name.get("validity")
    if validity_error is not None and validity_error.status == bench.FAIL and (
        validity_error.reason or ""
    ).startswith("stopped at "):
        expected.append("validity")
    else:
        expected.extend(validity.BASIS_CHECKS)

    l3 = by_name.get("L3")
    l3_exception = l3 is not None and l3.status == bench.FAIL and (l3.reason or "").startswith("stopped at ")
    if not l3_exception:
        expected.append("L3-whole-domain")

    reported = by_name.get("reported")
    reported_exception = (
        reported is not None and reported.status == bench.FAIL
        and (reported.reason or "").startswith("stopped at ")
    )
    if reported_exception:
        expected.append("reported")
    else:
        expected.extend(_REPORTED_CHECKS[:-1])
        if basis_file is not None and basis_file.status == bench.PASS:
            expected.append("evidence-density")
    return tuple(expected)


def build(worlds: Sequence[MadeWorld], counter: TokenCounter) -> dict:
    """만든 세계들의 보고. `replay`는 비어 있고 다시 만드는 쪽이 `replayed`의 값으로 채운다."""
    if not isinstance(worlds, Sequence) or isinstance(worlds, (str, bytes, bytearray)):
        raise ContractError(BAD_REQUEST, "worlds must be a non-string sequence")
    if any(not isinstance(world, MadeWorld) for world in worlds):
        raise ContractError(BAD_REQUEST, "worlds must contain only MadeWorld values")
    try:
        has_counter = callable(getattr(counter, "count", None)) and callable(getattr(counter, "record", None))
    except Exception:
        has_counter = False
    if not has_counter:
        raise ContractError(BAD_REQUEST, "counter must provide callable count and record methods")

    named: dict[str, MadeWorld] = {}
    for world in worlds:
        if type(world.partition) is not str or type(world.seed) is not int:
            raise ContractError(BAD_REQUEST, "each MadeWorld needs a string partition and exact integer seed")
        if not isinstance(world.folder, (str, os.PathLike)):
            raise ContractError(BAD_REQUEST, "each MadeWorld folder must be path-like")
        if type(world.world_id) is not str or type(world.world_sha256) is not str:
            raise ContractError(BAD_REQUEST, "each MadeWorld needs string world_id and world_sha256")
        world_folders._check_pair(world.partition, world.seed)
        name = f"{world.partition}/{world.seed}"
        if name in named:
            raise ContractError(LEDGER_MISMATCH, f"duplicate world {name}")
        named[name] = world

    world_ids: set[str] = set()
    world_hashes: set[str] = set()
    for world in worlds:
        if world.world_id in world_ids:
            raise ContractError(LEDGER_MISMATCH, f"duplicate world_id {world.world_id}")
        if world.world_sha256 in world_hashes:
            raise ContractError(LEDGER_MISMATCH, f"duplicate world_sha256 {world.world_sha256}")
        world_ids.add(world.world_id)
        world_hashes.add(world.world_sha256)

    for world in worlds:
        name = f"{world.partition}/{world.seed}"
        manifest = world_folders._check_manifest(world.folder, world.partition, world.seed, counter)
        world_folders._match("world_id", manifest["world_id"], world.world_id)
        world_folders._match("world_sha256", manifest["world_sha256"], world.world_sha256)

    audits = {name: audit_world(Path(world.folder).resolve(), counter) for name, world in named.items()}
    by_partition: dict[str, dict[int, WorldAudit]] = {}
    for name, world in named.items():
        by_partition.setdefault(world.partition, {})[world.seed] = audits[name]
    bands = [name for name in (DEV_A, DEV_B) if name in by_partition]

    overlap, same = _overlap(by_partition.get(DEV_A, {}), by_partition.get(DEV_B, {}))
    scoped = []
    for name, audit in audits.items():
        scoped += _scoped_checks(name, audit.checks, *_world_audit_requirements(audit.checks))
    for band in bands:
        group = list(by_partition[band].values())
        expected = ["L3"]
        if all(audit.world is not None for audit in group):
            expected.append("L3-whole-domain")
            if len(group) < JUDGED_WORLDS:
                expected.append("L3-limits")
        scoped += _scoped_checks(band, merged_surface(group), *expected)
    folders = [Path(world.folder).resolve() for world in named.values()]
    scoped += _scoped_checks(
        BETWEEN, audit_splits(folders, counter), "seeds", "F3-in-train", "L4", "L5", "L10", SEALED,
    )
    expected = ["L10"]
    if any(check.name == "L10" and check.status != bench.NOT_RUN for check in overlap):
        expected.append("L10-context-overlap")
    scoped += _scoped_checks(BETWEEN, overlap, *expected)

    return {
        "schema_version": SCHEMA_VERSION,
        "tokenizer": counter.record(),
        "generator_version": writer.GENERATOR_VERSION,
        "partitions": {
            part: [
                {"seed": world.seed, "world_id": world.world_id, "world_sha256": world.world_sha256}
                for world in worlds if world.partition == part
            ]
            for part in by_partition
        },
        "replay": [],
        "identifiable": _identifiable(named, audits),
        "structure_overlap": {
            "checks": [check.to_record() for check in overlap], "same_worlds": same,
        },
        "audit": {
            "failed": sum(one.check.status == bench.FAIL for one in scoped),
            "not_run": _not_run(scoped),
            "leaks_zero": leaks_zero(scoped, bands),
            "leaks_zero_means": ZERO_MEANS,
            "exit_code": bench.exit_code([one.check for one in scoped]),
            "checks": [one.to_record() for one in scoped],
        },
        "known_limits": [{"scope": name, **audit.about()} for name, audit in audits.items()],
        "notes": list(NOTES),
    }  # fmt: skip


def _overlap(
    dev_a: Mapping[int, WorldAudit], dev_b: Mapping[int, WorldAudit]
) -> tuple[list[Check], list[dict]]:
    """두 dev의 겹침의 점검과, 구조가 같은 세계의 seed의 짝."""
    if any(audit.world is None for audit in (*dev_a.values(), *dev_b.values())):
        reason = "a dev world broke the contract or does not replay"
        return [bench.not_run("L10", reason, required=True)], []
    first, second = (
        {seed: audit.world.world["contexts"] for seed, audit in found.items()}
        for found in (dev_a, dev_b)
    )
    shapes = {seed: world_structure_hash(contexts) for seed, contexts in second.items()}
    same = [
        {DEV_A: seed, DEV_B: other}
        for seed, contexts in first.items()
        for other, shape in shapes.items() if world_structure_hash(contexts) == shape
    ]  # fmt: skip
    return between_bands(list(first.values()), list(second.values())), same


def _identifiable(named: Mapping[str, MadeWorld], audits: Mapping[str, WorldAudit]) -> dict:
    """세계마다의 칸과 분할마다의 합계. 읽지 못한 세계가 있는 분할은 합치지 않는다."""
    cells = {
        name: None if audits[name].world is None else identifiable(world.folder)
        for name, world in named.items()
    }
    left_out = sorted({named[name].partition for name, found in cells.items() if found is None})
    rows = [
        (named[name].partition, found)
        for name, found in cells.items() if named[name].partition not in left_out
    ]  # fmt: skip
    return {
        "worlds": [
            {
                "scope": name,
                "cells": None if found is None else [
                    {
                        "rendering": cell.rendering, "tier": cell.tier, "pieces": cell.pieces,
                        "ratio": _ratio(cell.identifiable, cell.answerable),
                    }
                    for cell in found
                ],
            }
            for name, found in cells.items()
        ],
        "summary": [
            {
                "partition": one.partition, "rendering": one.rendering, "tier": one.tier,
                "worlds": one.worlds,
                "pieces": dict(zip(_SPREAD, one.pieces, strict=True)),
                "ratio": {
                    key: _ratio(value.numerator, value.denominator)
                    for key, value in zip(_SPREAD, one.ratio, strict=True)
                },
            }
            for one in summary(rows)
        ],
        "not_summarized": left_out,
    }  # fmt: skip


_SPREAD = ("min", "median", "max")


def _ratio(numerator: int, denominator: int) -> dict:
    return {
        "numerator": numerator, "denominator": denominator, "value": numerator / denominator
    }  # fmt: skip


def _not_run(scoped: Iterable[Scoped]) -> list[dict]:
    """돌지 않은 점검. 이름, 까닭, 필수 여부가 같은 것을 묶고 그 범위를 적는다."""
    found: dict[tuple, list[str]] = {}
    for one in scoped:
        check = one.check
        if check.status == bench.NOT_RUN:
            found.setdefault((check.name, check.reason, check.required), []).append(one.scope)
    return [
        {"name": name, "reason": reason, "required": required, "scopes": scopes}
        for (name, reason, required), scopes in found.items()
    ]


def exit_code(record: Mapping) -> int:
    """보고의 종료 코드. 뜻은 시험대의 감사 명령과 같고, 재생이 어긋나도 1이다."""
    if not all(one["same"] for one in record["replay"]):
        return bench.EXIT_FAIL
    return record["audit"]["exit_code"]


# --- 평문 ---------------------------------------------------------------------------


def render(record: Mapping) -> str:
    """보고의 평문. 점검마다의 값과 known_limits의 전부는 JSON에만 있다."""
    tokenizer = record["tokenizer"]
    if tokenizer.get("random_init_marker"):
        origin = "시험용 소형 tokenizer다(폴더에 무작위 초기화 모델의 표지가 있다)."
    else:
        origin = "폴더에 시험용의 표지가 없다. 어느 모델의 것인지는 이 명령이 확인하지 않았다."
    failed_worlds = sorted({
        check["scope"] for check in record["audit"]["checks"]
        if check["status"] == bench.FAIL and "/" in check["scope"]
    })
    lines = [
        "P1의 재료의 보고(docs/21-p1-melete-mvp.md 9.1절의 정보 원천)",
        "",
        f"세계 생성 출처 fcl.bench.data.writer ({record['generator_version']})",
        f"감사 tokenizer {tokenizer['id']}",
        f"  {origin}",
        f"  sha256 {tokenizer['sha256']}",
        "평문에서 생략한 점검 수치와 전체 known_limits는 report.json에 있다.",
    ]
    if failed_worlds:
        lines.append(f"개별 세계 확인 실패 {', '.join(failed_worlds)}")
    lines += [
        "",
        f"기댄 가정: {ASSUMPTION}",
        "",
        "문서에 없어 이 코드가 정한 것",
        *_numbered(_DECIDED),
        "",
        "읽는 법과 한계",
        *_numbered(record["notes"]),
        "",
        "분할과 세계",
    ]
    for name in PARTITIONS:  # JSON에서 읽은 자료는 이름의 차례가 다르다
        worlds = record["partitions"].get(name)
        if worlds is None:
            continue
        lines.append(f"  {name}: {len(worlds)}개")
        lines += [f"    seed {one['seed']}  세계 hash {one['world_sha256']}" for one in worlds]
    lines += ["", "결정론 재생(같은 seed로 두 번 더 만들어 견줌)"]
    for one in record["replay"]:
        told = "같다" if one["same"] else f"어긋났다: {one['reason']}"
        lines.append(f"  {one['partition']}/{one['seed']}: {told}")
    if not record["replay"]:
        lines.append("  NOT RUN")
    return "\n".join(
        [
            *lines, "", *_render_identifiable(record["identifiable"]),
            "", *_render_overlap(record["structure_overlap"]),
            "", *_render_audit(record["audit"]),
            "", *_render_limits(record["known_limits"]),
            "", f"종료 코드: {exit_code(record)}",
        ]
    ) + "\n"  # fmt: skip


def _numbered(items: Iterable[str]) -> list[str]:
    return [f"  {number}. {item}" for number, item in enumerate(items, 1)]


def _share(ratio: Mapping) -> str:
    return f"{ratio['numerator']}/{ratio['denominator']} ({ratio['value']:.3f})"


def _render_identifiable(found: Mapping) -> list[str]:
    lines = ["관측 수별 식별 가능 질의 비율(최소, 중앙, 최대)"]
    for one in found["summary"]:
        pieces = ", ".join(f"{one['pieces'][key]:g}" for key in _SPREAD)
        ratios = ", ".join(_share(one["ratio"][key]) for key in _SPREAD)
        lines += [
            f"  {one['partition']} {one['rendering']} {one['tier']}, 세계 {one['worlds']}개",
            f"    누적 조각 수: {pieces}",
            f"    비율: {ratios}",
        ]
    lines += [
        f"  {name}: 읽지 못한 세계가 있어 합치지 않았다" for name in found["not_summarized"]
    ]
    lines += ["", "세계마다의 비율(누적 조각 수: 답할 수 있는 문항 / 세계 전체의 것)"]
    for world in found["worlds"]:
        if world["cells"] is None:
            lines.append(f"  {world['scope']}: 읽지 못했다")
            continue
        for rendering in vocab.RENDERINGS:
            cells = ", ".join(
                f"{cell['tier']} {cell['pieces']}: "
                f"{cell['ratio']['numerator']}/{cell['ratio']['denominator']}"
                for cell in world["cells"] if cell["rendering"] == rendering
            )  # fmt: skip
            lines.append(f"  {world['scope']} {rendering}: {cells}")
    return lines


def _render_overlap(found: Mapping) -> list[str]:
    lines = [f"{DEV_A}와 {DEV_B} 사이의 구조(이름을 지운 규칙표와 그래프의 모양)의 겹침"]
    for check in found["checks"]:
        if check["status"] == bench.NOT_RUN:
            lines.append(f"  {check['name']}: NOT RUN({check['reason']})")
        elif check["name"] == "L10":
            count = check["value"]["violations"]
            lines.append(f"  세계 단위의 겹침 {count}({check['name']} {check['status']})")
        else:
            rates = check["value"]
            told = "겹친다" if any(rates.values()) else "겹치지 않는다"
            lines.append(f"  context 단위는 {told}({check['name']}, 판정하지 않는다)")
            lines += [f"    {pair}: {rate}" for pair, rate in rates.items()]
    lines += [
        "  구조가 같은 두 세계: " + ", ".join(f"{name} {seed}" for name, seed in pair.items())
        for pair in found["same_worlds"]
    ]
    return lines


def _render_audit(audit: Mapping) -> list[str]:
    checks = audit["checks"]
    told = "참" if audit["leaks_zero"] else "거짓"
    counts = ", ".join(
        f"{status} {sum(check['status'] == status for check in checks)}"
        for status in (bench.PASS, bench.FAIL, bench.REPORT, bench.NOT_RUN)
    )
    lines = [
        "누수 감사(시험대의 점검을 부른 것)",
        f"  누수 0건: {told}",
        f"  그 뜻: {audit['leaks_zero_means']}",
        f"  점검 {len(checks)}개: {counts}",
        f"  FAIL {audit['failed']}개",
    ]
    for check in checks:
        if check["status"] == bench.FAIL:
            reason = f": {check['reason']}" if "reason" in check else ""
            lines.append(f"    {check['name']} [{check['scope']}]{reason}")
            lines += [f"      {line}" for line in check.get("findings", ())]
    lines.append("  NOT RUN(통과가 아니다)")
    for one in audit["not_run"]:
        needed = "꼭 돌아야 한다" if one["required"] else "이 감사가 돌리지 않는 것"
        lines += [
            f"    {one['name']}, {needed}: {one['reason']}",
            f"      {len(one['scopes'])}곳: {', '.join(one['scopes'])}",
        ]
    lines.append("  분할의 세계를 합치거나 분할 사이를 본 점검")
    for check in checks:
        if "/" in check["scope"] or check["status"] == bench.NOT_RUN:
            continue
        line = f"    {check['name']} [{check['scope']}]: {check['status']}"
        if check["name"].startswith("L10"):  # 분할 사이의 것과 두 dev 사이의 것이 함께 있다
            line += f" ({', '.join(sorted(check['value'].get('worlds', check['value'])))})"
        lines.append(line)
    return lines


def _render_limits(found: Iterable[Mapping]) -> list[str]:
    """정보를 읽지 않아도 풀리는 문항의 수. 세계 전체를 준 칸(over2)의 것만 적는다."""
    lines = [
        "알려진 한계(판정하지 않는다. over2의 칸이고 모든 칸의 값은 JSON의 known_limits에 있다)",
        "  전제 = 전제 문항에서 질문에 나온 선택지를 그대로 답해 맞힌 수(transfer)",
        "  보류 = 되묻기 문항에서 글의 꼴만 보고 보류한 수(unknown)",
    ]
    for world in found:
        if world["known_limits"] is None:
            lines.append(f"  {world['scope']}: 읽지 못했다")
            continue
        for rendering in vocab.RENDERINGS:
            cell = world["known_limits"]["cells"][files.cell_key(rendering, WHOLE)]
            premise, held = cell["question_color"]["premise"], cell["form_hold"]["ask_back"]
            lines.append(
                f"  {world['scope']} {rendering}: 전제 {premise['right']}/{premise['items']}, "
                f"보류 {held['held']}/{held['items']}"
            )
    return lines

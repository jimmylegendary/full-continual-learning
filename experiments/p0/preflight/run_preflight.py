"""유료 실행 전의 전수 검사: dev와 train 세계를 만들어 감사하고, 합친 dev에서 표면 휴리스틱의 기준과
알려진 지름길의 문턱을 본다.

    python experiments/p0/preflight/run_preflight.py --tokenizer <폴더> --out <새 폴더>

모델을 부르지 않고 CPU만 쓴다. dev는 `--dev-from`(기본은 dev의 첫 seed)부터 이어진 `--dev`개(기본 20),
train은 첫 seed부터 `--train`개(기본 5)를 만든다. dev의 seed는 모두 dev의 첫 범위 안이어야 한다. sealed
세계는 만들지 않는다: `--seal-file`과 `--expected-seal`을 주면 이름과 틀만 견준다.

합친 세계의 판정: L3은 dev 다섯 이상, form-hold·form-share·piece-hold-cues·color-option-balance는
dev 스물 이상에서 한다. 모자라면 `L3-limits`나 `shortcut-limits`가 NOT RUN이다. question-color는
세계가 몇이든 두 분할 모두에서 판정한다. 합친 train의 나머지는 값만 낸다. 판이 지금의 것이 아닌
세계가 있으면 합치지 않는다.

`--out`에 쓰는 것:

- `worlds/<분할>-<seed>/`: 만든 세계
- `audit/<분할>-<seed>.json`, `audit/splits.json`: `python -m fcl.bench.audit`과 같은 결과. 세계의
  것에는 `asked-for`(세계가 청한 분할, seed, 생성기 판의 것인가)와 `untouched`가 더 있다
- `summary.json`: 세계마다의 판정과 걸린 시간, 합친 세계의 점검, 전체의 종료 코드

종료 코드는 `fcl.bench.audit.report`와 같다: 0 전부 통과, 1 어긋난 것이 있거나 세계를 만들지 못했다,
2 잘못된 인자나 거부, 4 어긋난 것은 없지만 돌지 않은 비교가 있다(봉인이 없는 sealed의 비교, dev 세계가
모자란 판정).
"""

from __future__ import annotations

import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path

from fcl.bench.audit import limits, report
from fcl.bench.audit.heuristics import check_heuristics
from fcl.bench.audit.shortcuts import SHORTCUT_WORLDS, check_shortcuts
from fcl.bench.audit.splits import OPEN_SPLITS, audit_splits, check_versions, load_banks
from fcl.bench.audit.worlds import WorldAudit, audit_world
from fcl.bench.data import writer
from fcl.bench.data.names import NameSupplyError
from fcl.bench.data.planner import PlanError
from fcl.bench.data.splits import SEED_RANGES, SplitMaterials, first_seeds, load_split
from fcl.bench.data.tokens import TokenCounter
from fcl.contracts import files
from fcl.contracts.errors import ContractError
from fcl.contracts.seal import verify_seal
from fcl.runtime.args import StrictParser

SCHEMA_VERSION = "fcl.preflight/v0"
JUDGED_WORLDS = 5  # L3의 기준은 dev 다섯 세계를 합친 모집단의 것이다(data-spec §7.3)
TRAIN_WORLDS = 5
_DEV = SEED_RANGES["dev"][0]  # dev의 첫 범위. 다른 대역은 이 명령으로 만들지 않는다
_NOT_MADE = (ContractError, NameSupplyError, PlanError, ValueError)


def _parser() -> StrictParser:
    parser = StrictParser(prog="run_preflight.py", description="audit worlds before any paid run")
    parser.add_argument("--tokenizer", required=True, help="folder with tokenizer.json")
    parser.add_argument("--dev", type=int, default=SHORTCUT_WORLDS, help="number of dev worlds")
    parser.add_argument("--train", type=int, default=TRAIN_WORLDS, help="number of train worlds")
    parser.add_argument("--dev-from", type=int, default=_DEV.first, help="seed of the first one")
    parser.add_argument("--out", required=True, help="a folder that does not exist yet")
    parser.add_argument("--seal-file", help="the seal file")
    parser.add_argument("--expected-seal", metavar="SHA256", help="its expected hash")
    return parser


def _dev_seeds(first: int, count: int) -> tuple[int, ...]:
    """`first`부터 이어진 seed `count`개. 하나라도 dev의 첫 범위 밖이면 ValueError다."""
    if count < 1 or first < _DEV.first or first + count - 1 > _DEV.last:
        raise ValueError(f"the seeds must be one or more within {_DEV.first}..{_DEV.last}")
    return tuple(range(first, first + count))


def _asked_for(audit: WorldAudit, split: str, seed: int) -> report.Check:
    """세계의 manifest가 청한 세계의 것인가. 폴더의 이름은 이 스크립트가 붙인 것이라 보지 않는다."""
    wanted = {"split": split, "seed": seed, "generator_version": writer.GENERATOR_VERSION}
    if audit.manifest is None:
        found = [f"{files.WORLD_MANIFEST_NAME} cannot be read"]
    else:
        found = [
            f"{key} is {audit.manifest[key]!r}, not {value!r}"
            for key, value in wanted.items() if audit.manifest[key] != value
        ]  # fmt: skip
    return report.zero("asked-for", "the split, seed and generator version asked for", found)


def _one_world(
    materials: SplitMaterials, seed: int, counter: TokenCounter, out: Path
) -> tuple[dict, WorldAudit | None]:
    """세계 하나를 만들고 감사한다. (요약의 한 줄, 합친 모집단에 넣을 감사)를 돌려준다.

    만들지 못했거나 청한 세계가 아니면 넣을 감사가 None이다.
    """
    name = f"{materials.split}-{seed}"
    root, started = out / "worlds" / name, time.monotonic()
    row: dict = {"world": name, "split": materials.split, "seed": seed}
    try:
        written = writer.generate(materials, seed, counter, root)
    except _NOT_MADE as error:
        row |= {"exit_code": report.EXIT_FAIL, "failed": ["generate"],
                "reason": f"not made ({type(error).__name__}: {error})"}  # fmt: skip
        return row, None
    made = time.monotonic()
    audit = audit_world(root, counter)
    asked = _asked_for(audit, materials.split, seed)
    checks = [*audit.checks, asked]
    changed = [] if files.world_hash(root) == written else ["the world hash changed"]
    checks.append(report.zero("untouched", "the audit leaves the world as it was", changed))
    record = report.document("world", checks, tokenizer=counter.record(), **audit.about())
    report.write(out / "audit" / f"{name}.json", record)
    row |= {
        "world_sha256": written,
        "exit_code": record["exit_code"],
        "failed": record["failed"],
        "generate_s": round(made - started, 2),
        "audit_s": round(time.monotonic() - made, 2),
    }
    return row, audit if asked.status == report.PASS else None


def _surface(audits: Sequence[WorldAudit], split: str) -> list[report.Check]:
    """합친 세계의 L3과 알려진 지름길. 세계가 모자라면 판정하지 못한 것으로 드러낸다."""
    worlds = [audit.world for audit in audits if audit.world is not None]
    if not worlds:
        reason = f"no {split} world that was asked for could be read"
        return [report.not_run(name, reason, required=True) for name in ("L3", "question-color")]
    version = check_versions([world.manifest for world in worlds])
    if version.status == report.FAIL:
        reason = "worlds of another generator version are not merged"
        return [version, *(report.not_run(name, reason) for name in ("L3", "question-color"))]
    known = [audit.known_limits for audit in audits if audit.known_limits is not None]
    dev = split == "dev"
    checks = [
        *check_heuristics(worlds, judged=dev and len(worlds) >= JUDGED_WORLDS),
        version,
        *check_shortcuts(known, judged=dev and len(known) >= SHORTCUT_WORLDS),
    ]
    for name, need, have in (
        ("L3-limits", JUDGED_WORLDS, len(worlds)),
        ("shortcut-limits", SHORTCUT_WORLDS, len(known)),
    ):
        if dev and have < need:
            reason = f"the limits are for {need} or more dev worlds merged, not {have}"
            checks.append(report.not_run(name, reason, required=True))
    return checks


def run(
    tokenizer: Path, wanted: Mapping[str, Sequence[int]], out: Path, seal=None, seal_file=None
) -> dict:
    """`wanted`는 {분할: 만들 seed들}이다."""
    started = time.monotonic()
    counter = TokenCounter(tokenizer)
    # 봉인을 읽지 못하면 세계를 만들기 전에 거부한다
    banks = load_banks(seal, seal_file)
    (out / "worlds").mkdir(parents=True)
    rows, audits = [], {split: [] for split in OPEN_SPLITS}
    for split, chosen in wanted.items():
        materials = load_split(split)
        for seed in chosen:
            row, audit = _one_world(materials, seed, counter, out)
            rows.append(row)
            if audit is not None:
                audits[split].append(audit)
            print(f"{row['world']}: exit {row['exit_code']}", *row["failed"], flush=True)

    made = [out / "worlds" / row["world"] for row in rows if "world_sha256" in row]
    between = audit_splits(made, counter, seal=seal, seal_file=seal_file, banks=banks)
    known = limits.between_splits(banks)
    record = report.document("splits", between, tokenizer=counter.record(),
                             worlds=[root.name for root in made], known_limits=known)  # fmt: skip
    report.write(out / "audit" / "splits.json", record)

    surface = {split: _surface(audits[split], split) for split in OPEN_SPLITS}
    codes = {row["exit_code"] for row in rows}
    codes |= {record["exit_code"], *(report.exit_code(checks) for checks in surface.values())}
    code = next((c for c in (report.EXIT_FAIL, report.EXIT_INCOMPLETE) if c in codes),
                report.EXIT_OK)  # fmt: skip
    summary = {
        "schema_version": SCHEMA_VERSION,
        "generator_version": writer.GENERATOR_VERSION,
        "tokenizer": counter.record(),
        "seeds": {split: list(chosen) for split, chosen in wanted.items()},
        "worlds": rows,
        "splits": {
            "exit_code": record["exit_code"],
            "failed": record["failed"],
            "not_run": [c.name for c in between if c.status == report.NOT_RUN and c.required],
        },
        "merged": {split: [c.to_record() for c in checks] for split, checks in surface.items()},
        "elapsed_s": round(time.monotonic() - started, 2),
        "exit_code": code,
    }
    report.write(out / "summary.json", summary)
    return summary


def _tell(summary: dict) -> None:
    for split, checks in summary["merged"].items():
        for check in checks:
            for line in check.get("findings", ()):
                print(f"{check['status']} {check['name']} {split}: {line}", file=sys.stderr)
            if check["status"] == report.NOT_RUN:
                print(f"NOT RUN {check['name']} {split}: {check['reason']}", file=sys.stderr)
    for name in summary["splits"]["failed"]:
        print(f"FAIL {name}: see audit/splits.json", file=sys.stderr)
    for name in summary["splits"]["not_run"]:
        print(f"NOT RUN {name}: see audit/splits.json", file=sys.stderr)
    print(f"preflight: exit {summary['exit_code']} after {summary['elapsed_s']} s")


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if (args.seal_file is None) != (args.expected_seal is None):
        parser.error("--seal-file and --expected-seal go together")
    try:
        train = first_seeds("train", args.train)
    except ValueError as error:
        parser.error(f"--train: {error}")
    try:
        dev = _dev_seeds(args.dev_from, args.dev)
    except ValueError as error:
        parser.error(f"--dev, --dev-from: {error}")
    try:
        tokenizer = report.resolved(args.tokenizer)
        out = report.new_output(args.out, [tokenizer])
        seal = seal_file = None
        if args.seal_file is not None:
            seal_file = report.resolved(args.seal_file)
            seal = verify_seal(seal_file, args.expected_seal)
        summary = run(tokenizer, {"train": train, "dev": dev}, out, seal, seal_file)
    except ContractError as error:
        print(f"refused: {error}", file=sys.stderr)
        return report.EXIT_REFUSED
    except OSError as error:
        print(f"cannot read or write ({type(error).__name__})", file=sys.stderr)
        return report.EXIT_FAIL
    _tell(summary)
    return summary["exit_code"]


if __name__ == "__main__":
    sys.exit(main())

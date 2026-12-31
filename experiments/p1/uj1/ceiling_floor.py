"""dev-A의 바닥(`base`)과 `ctx-full`의 채점 결과를 나란히 싣고, 천장의 칸은 NOT RUN으로 둔다.

    python -m experiments.p1.uj1.ceiling_floor --run <run 폴더> [--run …] \\
        --world-dir <세계 폴더> [--world-dir …] --out <새 폴더>

천장은 근거 조각만 준 arm `oracle-ctx`의 것이고(docs/21-p1-melete-mvp.md 6.4절) 시험대에 아직 없다. 다른 arm의
수로 그 칸을 채우지 않는다. 임계는 문서의 자리표시라 판정하지 않고 수만 싣는다. 표의 수는 채점 결과에서 얻고
세계 폴더는 파일 hash와 세계 id를 확인할 때 읽는다.

**받는 run.** 채점이 끝난 `base`와 `ctx-full`의 run이다. run마다 빈 자리가 아닌가, 채점이 지금의 그 run의 것이고
유효한가, 조각과 질문이 모두 일치하는가, 가중치의 출처가 run manifest의 것인가를 확인한다. 모든 run의 채점을
확인한 뒤 세계 폴더를 읽고, 봉인된 세계를 거부하고, 각 run이 함께 준 dev-A의 세계에 속하는지 본다.
dev-A인지는 run manifest의 seed로 정한다: 세계 폴더의 manifest는 세계 hash에 들지 않아 고쳐도 hash가 같다.
하나라도 어긋나면 아무것도 쓰지 않는다.

**짝.** 세계 hash, 렌더링, 읽기 방식, 모델이 같은 `base`와 `ctx-full`이다. 모델이 다른 run은 함께 받지 않는다.
짝이 없는 조건은 합에 넣지 않고 `not_run`에 적는다.

`--out`에 쓰는 것은 `ceiling_floor.json`과 같은 내용의 평문 `ceiling_floor.txt`다.

문서에 없어 이 코드가 정한 것

1. 채점 파일 둘이 다 있는데 run이나 채점의 형식이 틀리면, 채점하지 않은 것이 아니라 채점 뒤에 바뀐 것으로 본다.
2. 모델이 같은지는 파일의 hash와 함께 run manifest의 모델 칸 전부와 context 한도(W)로 본다.
3. 한 조건의 두 run이 돈 칸이 다르면 함께 돈 칸만 합에 넣고, 나머지 칸은 `not_run`에 적는다.
4. 어느 run의 것도 아닌 세계 폴더와, 같은 세계를 두 번 준 것은 거부한다.

종료 코드: 0 = 표를 썼다, 2 = 거부했다, 4 = 표를 썼지만 짝이 없어 빠진 조건이 있다. 천장이 NOT RUN인 것은 늘
그러하므로 종료 코드에 들지 않는다.

한계: 채점 파일을 서로 맞게 모두 고친 것은 다시 채점해야 안다(`fcl-eval ledger append`가 그렇게 한다). run을 돌기
앞에 고친 세계 manifest의 seed는 run manifest에 그대로 봉인되므로 여기서 알 수 없다.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from fcl.bench.eval import places
from fcl.bench.eval.integrity import SCORE_META_FILE, Run, open_run
from fcl.bench.eval.score import check_scored
from fcl.contracts import files, scoring, vocab
from fcl.contracts.errors import LEDGER_MISMATCH, ContractError, FormatError
from fcl.model.data_ext.partitions import PARTITIONS, partition_of
from fcl.model.data_ext.worlds import _refuse_sealed, check_world
from fcl.model.groups.binding import check_not_placeholder
from fcl.runtime.args import StrictParser

SCHEMA_VERSION = "fcl.model.ceiling-floor/v0"
JSON_FILE, TEXT_FILE = "ceiling_floor.json", "ceiling_floor.txt"
PARTITION = "dev-A"
FLOOR, FULL, CEILING = "base", "ctx-full", "oracle-ctx"
NOT_RUN = "NOT RUN"
RANDOM_INIT = "random-init"

EXIT_WRITTEN, EXIT_REFUSED, EXIT_NOT_RUN = 0, 2, 4

CEILING_REASON = "근거 조각만 주는 arm이 시험대에 아직 없다"
NOTE_RANDOM = "근거 아님(무작위 초기화)"
NOTES = (
    "바닥(base)은 조각 없이 물어 이름만으로 맞히는 정도다.",
    "ctx-full은 그 칸까지의 조각을 모두 읽을 때다. 위쪽의 비교다.",
    "천장(oracle-ctx)은 근거 조각만 읽을 때다. 아직 없어 NOT RUN이고 다른 arm의 수로 채우지 않는다.",
    "임계는 자리표시라 판정하지 않는다. 수만 싣는다.",
    "칸마다 답할 수 있는 문항의 집합이 다르다. 칸 사이를 학습곡선으로 잇지 않는다(docs/08-evaluation.md 7절).",
    "transfer와 unknown의 점수는 근거로 쓰지 않는다. 정보를 읽지 않아도 풀리는 문항이 있다"
    "(docs/22-p0-p1-contract.md의 C4).",
    "unknown의 정답은 알맞은 보류다. 채점이 0인 칸의 비율은 없다(null). 0이 아니다.",
)


def _mismatch(problem: str) -> ContractError:
    return ContractError(LEDGER_MISMATCH, problem)


# --- 표: 수만 받는다. 파일을 읽지 않는다 -----------------------------------------------------------


@dataclass(frozen=True)
class Scored:
    """채점된 run 하나에서 표가 쓰는 것. `counts`는 칸 → 과제 → (정답, 채점, 문항)이다."""

    run_id: str
    arm: str
    world_id: str
    world_sha256: str
    rendering: str
    mode: str
    counts: Mapping[str, Mapping[str, tuple[int, int, int]]]

    @property
    def condition(self) -> tuple[str, ...]:
        """짝의 조건. 모델은 여기에 없다: 다른 모델의 run은 함께 받지 않는다(`one_model`)."""
        return self.world_sha256, self.rendering, self.mode


def rate(correct: int, scored: int) -> float | None:
    """정답 ÷ 채점. 채점이 0이면 비율이 없다."""
    return correct / scored if scored else None


def _numbers(correct: int, scored: int, n: int) -> dict:
    return {"correct": correct, "scored": scored, "n": n, "accuracy": rate(correct, scored)}


def _side(arm: str, runs: Sequence[Scored], tier: str, task: str) -> dict:
    """한 arm의 합과 세계마다의 수."""
    found = [run.counts[tier][task] for run in runs]
    return {
        "arm": arm,
        **_numbers(*(sum(column) for column in zip(*found, strict=True))),
        "worlds": [
            {"world_id": run.world_id, "run_id": run.run_id, **_numbers(*counts)}
            for run, counts in zip(runs, found, strict=True)
        ],
    }


def table(runs: Iterable[Scored]) -> tuple[list[dict], list[dict]]:
    """(렌더링 × 읽기 방식 × 칸 × 과제의 줄, 짝이 없어 합에 들지 않은 조건). 준 차례와 상관없이 같다.

    같은 조건에 같은 arm이 둘이면 BAD_REQUEST다.
    """
    conditions: dict[tuple, dict[str, Scored]] = {}
    for run in sorted(runs, key=lambda run: (run.world_id, run.run_id)):
        arms = conditions.setdefault(run.condition, {})
        if run.arm in arms:
            raise FormatError(
                f"runs '{arms[run.arm].run_id}' and '{run.run_id}': two runs of the arm "
                f"'{run.arm}' in one condition"
            )
        arms[run.arm] = run

    pairs: dict[tuple, list[dict[str, Scored]]] = {}
    not_run = []
    for arms in conditions.values():
        for tier in vocab.TIERS:
            there = [run for run in arms.values() if tier in run.counts]
            if len(there) == 2:
                pairs.setdefault((there[0].rendering, there[0].mode, tier), []).append(arms)
            elif there:
                [run] = there
                absent = FULL if run.arm == FLOOR else FLOOR
                not_run.append({
                    "status": NOT_RUN, "arm": absent, "world_id": run.world_id,
                    "world_sha256": run.world_sha256, "rendering": run.rendering, "mode": run.mode,
                    "tier": tier,
                    "reason": f"같은 조건의 이 칸에 이 arm의 수가 없어 {run.arm}의 run({run.run_id})도 합에 넣지 않았다",
                })  # fmt: skip

    rows = [
        {
            "rendering": rendering, "mode": mode, "tier": tier, "type": task,
            "floor": _side(FLOOR, [arms[FLOOR] for arms in found], tier, task),
            "ctx_full": _side(FULL, [arms[FULL] for arms in found], tier, task),
            "ceiling": {"arm": CEILING, "status": NOT_RUN, "reason": CEILING_REASON},
        }
        for rendering in vocab.RENDERINGS for mode in vocab.READOUT_MODES for tier in vocab.TIERS
        if (found := pairs.get((rendering, mode, tier)))
        for task in vocab.TASK_TYPES
    ]  # fmt: skip
    return rows, not_run


# --- 읽기 ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Read:
    """검사를 지난 run 하나."""

    run: Run
    scored: Scored
    world: Mapping  # 세계 폴더의 manifest
    blockers: tuple[str, ...]  # 채점이 적은, 근거 자격을 막은 조건


def read_scoring(folder: Path) -> tuple[Run, dict, dict]:
    """(run, `result.json`, `score_meta.json`). 빈 자리, 채점 뒤에 바뀐 것, INVALID인 run은 거부한다."""
    try:
        arm = check_not_placeholder(folder).arm
        run = open_run(folder)
        result, meta = check_scored(run)
    except FormatError as error:
        if all((folder / name).is_file() for name in (scoring.RESULT_FILE, SCORE_META_FILE)):
            raise _mismatch(f"a run changed after it was scored: {error.message}") from None
        raise
    if arm not in (FLOOR, FULL):
        raise FormatError(f"run '{run.run_id}': the arm '{arm}' is not in this table")
    if result["invalid_reasons"]:
        raise _mismatch(f"run '{run.run_id}' was scored as INVALID")
    if unmatched := [name for name in ("stream_match", "question_match") if meta[name] is not True]:
        raise _mismatch(f"run '{run.run_id}': scoring did not confirm {', '.join(unmatched)}")
    origin = run.weights_origin
    if (meta["weights_origin"], meta["rehearsal"]) != (origin, origin == RANDOM_INIT):
        raise _mismatch(
            f"run '{run.run_id}': {SCORE_META_FILE} and the run manifest differ in the origin of "
            "the weights"
        )
    return run, result, meta


def read_worlds(folders: Iterable[Path]) -> dict[str, Path]:
    """세계 hash → 폴더. manifest만 열어 봉인된 세계를 거부한다. hash는 `world_of`가 견준다."""
    worlds: dict[str, Path] = {}
    for folder in folders:
        _refuse_sealed(folder)
        manifest = files.read_world_manifest(folder)
        digest = manifest["world_sha256"]
        if digest in worlds:
            raise FormatError("--world-dir: a world is given twice")
        worlds[digest] = folder
    return worlds


def world_of(run: Run, worlds: Mapping[str, Path]) -> dict:
    """run의 세계의 manifest. dev-A의 것이 아니면 BAD_REQUEST, 폴더가 맞지 않으면 LEDGER_MISMATCH."""
    seed, data = run.execution["seeds"]["world_seed"], run.data
    if partition_of(seed) != PARTITION:
        raise FormatError(f"run '{run.run_id}': the world of seed {seed} is not in {PARTITION}")
    folder = worlds.get(data["world_sha256"])
    if folder is None:
        raise _mismatch(f"run '{run.run_id}': its world is not among the given world folders")
    manifest = check_world(folder, PARTITION, seed)
    own = {
        "split": data["split_id"], "generator_version": data["generator_version"],
        "tokenizer": data.get("reference_tokenizer_sha256"),
    }  # fmt: skip
    given = {**manifest, "tokenizer": (manifest["tokenizer"] or {}).get("sha256")}
    if wrong := [name for name in own if own[name] != given[name]]:
        raise _mismatch(f"run '{run.run_id}': the world folder has another {', '.join(wrong)}")
    return manifest


def read_run(run: Run, result: Mapping, meta: Mapping, worlds: Mapping[str, Path]) -> Read:
    world = world_of(run, worlds)
    counts = {
        tier: {
            task: (row["correct"], row["scored"], row["n"])
            for task, row in summary["by_type"].items()
        }
        for tier, summary in result["tiers"].items()
    }
    scored = Scored(
        run.run_id, run.arm, world["world_id"], world["world_sha256"], run.rendering,
        result["mode"], counts,
    )  # fmt: skip
    return Read(run, scored, world, tuple(meta["evidence_blockers"]))


def one_model(runs: Sequence[Run]) -> dict:
    """모든 run이 함께 쓴 모델. 다르면 LEDGER_MISMATCH."""
    first, *others = [
        {**run.manifest["model"],
         "served_context_w": run.execution["harness"]["served_context_w"]}
        for run in runs
    ]  # fmt: skip
    for run, model in zip(runs[1:], others, strict=True):
        if model != first:
            names = sorted(name for name in first.keys() | model.keys()
                           if first.get(name) != model.get(name))  # fmt: skip
            raise _mismatch(
                f"runs '{runs[0].run_id}' and '{run.run_id}': the models differ in {', '.join(names)}"
            )
    shown = ("id", "revision", "weights_origin", "dtype", "served_context_w", "files")
    return {name: first.get(name) for name in shown}


def build(run_dirs: Sequence[Path], world_dirs: Sequence[Path]) -> dict:
    """폴더들을 읽어 레코드를 만든다. 쓰지 않는다."""
    scored_runs = [read_scoring(folder) for folder in run_dirs]
    worlds = read_worlds(world_dirs)
    found = [read_run(run, result, meta, worlds) for run, result, meta in scored_runs]
    model = one_model([one.run for one in found])
    rows, not_run = table(one.scored for one in found)
    used = {one.world["world_sha256"]: one.world for one in found}
    if worlds.keys() - used.keys():
        raise FormatError("--world-dir: a world folder is of none of the runs")
    rehearsal = model["weights_origin"] == RANDOM_INIT

    notes = [NOTE_RANDOM] if rehearsal else []
    notes += NOTES
    notes.append(
        f"세계는 {PARTITION}의 {PARTITIONS[PARTITION].count}개 가운데 {len(used)}개다. 여기에 없는 세계, "
        f"렌더링, 칸은 {NOT_RUN}이다."
    )
    blocked = sorted((one.run.run_id, one.blockers) for one in found if one.blockers)
    if blocked:
        listed = "; ".join(f"{run_id}({', '.join(names)})" for run_id, names in blocked)
        notes.append(f"근거 자격이 없는 run과 그것을 막은 조건: {listed}")
    return {
        "schema_version": SCHEMA_VERSION,
        "rehearsal": rehearsal,
        "model": model,
        "worlds": [
            {
                "partition": PARTITION, "seed": world["seed"], "world_id": world["world_id"],
                "world_sha256": world["world_sha256"],
                "generator_version": world["generator_version"],
                "tokenizer_sha256": world["tokenizer"]["sha256"],
            }
            for world in sorted(used.values(), key=lambda world: world["seed"])
        ],
        "rows": rows,
        "not_run": not_run,
        "notes": notes,
    }  # fmt: skip


# --- 평문 ---------------------------------------------------------------------------------------


def _shown(numbers: Mapping) -> str:
    accuracy = numbers["accuracy"]
    text = "비율 없음(채점 0)" if accuracy is None else f"비율 {accuracy:.3f}"
    return f"{numbers['correct']}/{numbers['scored']}/{numbers['n']}, {text}"


def render(record: Mapping) -> str:
    """레코드와 같은 내용의 평문. 무작위 초기화 모델의 것이면 첫 줄이 그 말이다."""
    notes, model = list(record["notes"]), record["model"]
    lines = [notes.pop(0)] if record["rehearsal"] else []
    lines += [
        f"{PARTITION}의 천장·바닥 보고({record['schema_version']}). 천장은 {NOT_RUN}이다",
        "",
        *(f"{number}. {note}" for number, note in enumerate(notes, 1)),
        "",
        f"모델 {model['id']}, revision {model['revision']}, 가중치의 출처 {model['weights_origin']}, "
        f"{model['dtype']}, W {model['served_context_w']}",
        *(f"  {name}: {digest}" for name, digest in sorted(model["files"].items())),
        "",
        f"세계 {len(record['worlds'])}개",
    ]
    for world in record["worlds"]:
        lines += [
            f"  {world['world_id']}: {world['partition']}, seed {world['seed']}, 생성기 "
            f"{world['generator_version']}",
            f"    세계 hash {world['world_sha256']}",
            f"    tokenizer hash {world['tokenizer_sha256']}",
        ]
    lines += ["", f"표 {len(record['rows'])}줄. 수는 정답/채점/문항이고 비율은 정답 ÷ 채점(소수 셋째 자리까지)이다"]
    for row in record["rows"]:
        lines += ["", f"{row['rendering']}, {row['tier']}, {row['type']}({row['mode']})"]
        for name, side in (("바닥 ", row["floor"]), ("", row["ctx_full"])):
            lines.append(f"  {name}{side['arm']}: 합 {_shown(side)}")
            lines += [
                f"    {one['world_id']}: {_shown(one)} (run {one['run_id']})" for one in side["worlds"]
            ]
        ceiling = row["ceiling"]
        lines.append(f"  천장 {ceiling['arm']}: {ceiling['status']}. {ceiling['reason']}")
    lines += ["", f"짝이 없어 합에 들지 않은 조건 {len(record['not_run'])}개"]
    lines += [
        f"  {one['status']}: {one['arm']}, 세계 {one['world_id']}, {one['rendering']}, {one['tier']}"
        f"({one['mode']}). {one['reason']}"
        for one in record["not_run"]
    ]
    return "\n".join(lines) + "\n"


# --- 명령 ---------------------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = StrictParser(
        prog="python -m experiments.p1.uj1.ceiling_floor",
        description="dev-A의 바닥과 ctx-full의 채점 결과를 나란히 싣는다",
    )
    parser.add_argument("--run", required=True, action="append", type=Path,
                        help="채점한 base나 ctx-full의 run 폴더. 여러 번 준다")  # fmt: skip
    parser.add_argument("--world-dir", required=True, action="append", type=Path,
                        help="그 run들의 세계 폴더. 여러 번 준다")  # fmt: skip
    parser.add_argument("--out", required=True, type=Path, help="아직 없는 폴더")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    options = _parser().parse_args(argv)
    try:
        if os.path.lexists(options.out):
            raise FormatError("--out is already there")
        out = places.output_dir(
            options.out, "--out", os.environ, runs=options.run, worlds=options.world_dir
        )
        record = build(options.run, options.world_dir)
        out.mkdir(parents=True)
    except (ContractError, OSError) as error:
        text = str(error) if isinstance(error, ContractError) else type(error).__name__
        print(f"refused: {text}", file=sys.stderr)
        return EXIT_REFUSED
    data = json.dumps(record, ensure_ascii=False, indent=1, allow_nan=False)
    (out / JSON_FILE).write_text(data + "\n", encoding="utf-8")
    (out / TEXT_FILE).write_text(render(record), encoding="utf-8")

    code = EXIT_NOT_RUN if record["not_run"] else EXIT_WRITTEN
    if record["rehearsal"]:
        print(NOTE_RANDOM)
    print(
        f"표 {len(record['rows'])}줄, 짝이 없는 조건 {len(record['not_run'])}개, "
        f"천장 {NOT_RUN}, exit {code}"
    )
    return code


if __name__ == "__main__":
    sys.exit(main())

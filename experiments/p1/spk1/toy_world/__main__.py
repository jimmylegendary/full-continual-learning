"""장난감 세계를 만들고 점검한다. 모델 가중치를 올리지 않는다.

    python -m experiments.p1.spk1.toy_world generate --split main|cal --seeds 2000 2001 2002
        --tokenizer s135=<폴더> --tokenizer s360=<폴더> --out <폴더>
    python -m experiments.p1.spk1.toy_world check --world <세계 폴더>
        [--against <다른 세계 폴더>]... [--report <파일>]

`generate`는 세계마다 한 줄, `check`는 보고 하나를 표준 출력에 JSON으로 쓴다. 종료 코드는 모두
통과하고 실행할 수 있으면 0, 점검이 어긋나거나 조각이 320 token을 넘거나 이름이 모자라면 1, 인자가
틀렸거나 파일을 읽을 수 없으면 2다. 점검이 어긋난 세계도 파일은 남긴다. 이미 있는 세계 폴더에는 쓰지 않는다.

되풀이 세계(2003 ~ 2014)는 `--repeat-worlds`, 새 등록용 예비(2015 ~ 2019)는 `--reserve-worlds`가
있을 때만 만든다. 학습 분할과 2020 이상은 뒤 라운드의 일이다.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from experiments.p1.spk1.common import ids, rows
from experiments.p1.spk1.common.shard import ShardError, check_output_root
from experiments.p1.spk1.toy_world import bank, build, checks, files, names


def check_seeds(split: str, seeds: list[int], *, repeat: bool, reserve: bool) -> None:
    """만들 수 있는 세계인가(8절)."""
    if len(set(seeds)) != len(seeds):
        raise ValueError("a seed is given twice")
    for seed in seeds:
        if split == "train" or (split == "main" and seed > bank.RESERVE_SEEDS[-1]):
            raise NotImplementedError(f"뒤 라운드: {split} 분할의 world_seed {seed}")
        if split == "cal":
            if seed != bank.CAL_SEED:
                raise ValueError(f"the calibration world is world_seed {bank.CAL_SEED}")
        elif seed in bank.REPEAT_SEEDS:
            if not repeat:
                raise ValueError(f"{seed} is a repeat world: give --repeat-worlds")
        elif seed in bank.RESERVE_SEEDS:
            if not reserve:
                raise ValueError(f"{seed} is kept for a new registration: give --reserve-worlds")
        elif seed not in bank.JUDGEMENT_SEEDS:
            raise ValueError(f"{seed} is not a world_seed of the main split")


def make_world(out: Path, world_id: str, encoders, digests) -> dict:
    """세계 하나를 만들고, 한 번 더 만들어 견주고(CK-9), 점검을 적는다."""
    folder = out / "worlds" / world_id
    records = build.build_world(world_id, encoders, digests)
    folder.mkdir(parents=True)
    files.write_records(folder, records)
    with tempfile.TemporaryDirectory() as again:
        files.write_records(again, build.build_world(world_id, encoders, digests))
        rebuilt = files.hashes(again)
    result = checks.run(files.read_records(folder), files.hashes(folder), rebuilt)
    files.write_checks(folder, result)
    return {
        "world_id": world_id,
        "world_sha256": files.world_sha256(folder),
        "files": files.hashes(folder, (*files.RECORD_FILES, files.CHECKS)),
        "passed": result["passed"],
        "runnable": result["runnable"],
        "failed": [name for name, check in result["checks"].items() if check["passed"] is False],
        "piece_tokens": result["piece_tokens"],
        "name_candidates": result["name_candidates"],
    }


def generate(options) -> int:
    check_seeds(
        options.split, options.seeds, repeat=options.repeat_worlds, reserve=options.reserve_worlds
    )
    folders = dict(options.tokenizer)
    if len(options.tokenizer) != len(ids.BASES) or set(folders) != set(ids.BASES):
        raise ValueError(f"--tokenizer is given once for each of {tuple(ids.BASES)}")
    out = check_output_root(options.out)
    worlds = [ids.world_id(options.split, seed) for seed in options.seeds]
    for world in worlds:
        if (out / "worlds" / world).exists():
            raise ValueError(f"the folder of {world} is already there")
    encoders, digests = files.load_tokenizers(folders)
    good = True
    for world in worlds:
        line = make_world(out, world, encoders, digests)
        print(json.dumps(line, ensure_ascii=False, sort_keys=True), flush=True)
        good = good and line["runnable"]
    return 0 if good else 1


def check(options) -> int:
    folders = [options.world, *options.against]
    report_path = options.report
    if report_path is not None:
        where = check_output_root(report_path)
        if any(folder.resolve() in where.parents for folder in folders):
            raise ValueError("a report is not written inside a world folder")
        if where.exists():
            raise ValueError("the report is already there")
    records, recorded = files.read_records(options.world), files.read_checks(options.world)
    result = checks.run(
        records, files.hashes(options.world), recorded["checks"]["CK-9"]["rebuilt"]
    )
    against = [checks.between(records, files.read_records(folder)) for folder in options.against]
    report = {
        **result,
        "world_sha256": files.world_sha256(options.world),
        "same_as_recorded": result == recorded,
        "against": against,
    }
    text = json.dumps(report, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    if report_path is not None:
        rows.create_once(where, text.encode("utf-8"))
    print(text, end="")
    good = result["runnable"] and result == recorded and all(found["passed"] for found in against)
    return 0 if good else 1


def _tokenizer(text: str) -> tuple[str, str]:
    key, separator, folder = text.partition("=")
    if not separator or not folder:
        raise argparse.ArgumentTypeError("write it as <name>=<folder>")
    return key, folder


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m experiments.p1.spk1.toy_world")
    commands = parser.add_subparsers(dest="command", required=True)
    make = commands.add_parser("generate")
    make.add_argument("--split", choices=ids.SPLITS, required=True)
    make.add_argument("--seeds", type=int, nargs="+", required=True)
    make.add_argument("--tokenizer", type=_tokenizer, action="append", required=True)
    make.add_argument("--out", type=Path, required=True)
    make.add_argument("--repeat-worlds", action="store_true")
    make.add_argument("--reserve-worlds", action="store_true")
    look = commands.add_parser("check")
    look.add_argument("--world", type=Path, required=True)
    look.add_argument("--against", type=Path, action="append", default=[])
    look.add_argument("--report", type=Path)
    options = parser.parse_args(argv)
    try:
        return generate(options) if options.command == "generate" else check(options)
    except names.NameSupplyError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    except (ShardError, ValueError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

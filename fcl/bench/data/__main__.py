"""합성 세계의 명령.

    python -m fcl.bench.data seeds --split dev --count 5
    python -m fcl.bench.data generate --split dev --seed <n> --tokenizer <폴더> --out <새 폴더>
    python -m fcl.bench.data materials --split train --tokenizer <폴더> --out <새 폴더>

sealed에는 봉인 파일과 기대하는 hash가 있어야 하고(`--seal`, `--seal-hash`), seed 대신 순번
(`--index`)을 준다. sealed의 seed는 봉인에서 나오므로 `seeds`로 볼 수 없다.

종료 코드: 0 성공, 2 잘못된 인자(범위 밖의 seed 포함), 1 그 밖의 거부(봉인이 맞지 않음, 폴더가 이미
있음, 세계를 만들지 못함). 거부하면 아무 파일도 쓰지 않는다. 훅은 Python으로만 넘긴다.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence

from fcl.bench.data import materials as training
from fcl.bench.data import writer
from fcl.bench.data.names import NameSupplyError
from fcl.bench.data.planner import PlanError
from fcl.bench.data.splits import (
    SEED_RANGES,
    SplitMaterials,
    check_seed,
    first_seeds,
    load_split,
    sealed_seed,
)
from fcl.bench.data.tokens import TokenCounter
from fcl.contracts import vocab
from fcl.contracts.errors import ContractError
from fcl.runtime.args import StrictParser

_OPEN_SPLITS = tuple(split for split, spans in SEED_RANGES.items() if spans)
_REFUSALS = (ContractError, NameSupplyError, PlanError, writer.WorldFolderError, OSError)


def _parser() -> StrictParser:
    parser = StrictParser(prog="python -m fcl.bench.data", description="make synthetic worlds")
    commands = parser.add_subparsers(dest="command", required=True)

    seeds = commands.add_parser("seeds", help="print the first seeds of a split, one per line")
    seeds.add_argument("--split", choices=_OPEN_SPLITS, required=True)
    seeds.add_argument("--band", help="seed range of the split (default: its first one)")
    seeds.add_argument("--count", type=int, required=True)

    generate = commands.add_parser("generate", help="write one world into a new folder")
    generate.add_argument("--seed", type=int, help="train and dev only")
    generate.add_argument("--index", type=int, help="sealed only: which world of the seal")
    materials = commands.add_parser("materials", help="write split_materials.json to a new folder")
    materials.add_argument("--count", type=int, default=training.MATERIAL_WORLDS, help="worlds")
    for command in (generate, materials):
        command.add_argument("--split", choices=vocab.SPLITS, required=True)
        command.add_argument("--tokenizer", required=True, help="folder with tokenizer.json")
        command.add_argument("--tokenizer-id", help="id to record (default: from its hash)")
        command.add_argument("--out", required=True, help="a folder that does not exist yet")
        command.add_argument("--seal", help="sealed only: the seal file")
        command.add_argument("--seal-hash", help="sealed only: the expected manifest hash")
    return parser


def _load(parser: StrictParser, args) -> SplitMaterials:
    """분할의 재료. sealed의 인자가 다 있는지와 봉인을 여기서 확인한다."""
    given = [args.seal is not None, args.seal_hash is not None]
    if args.split != "sealed" and any(given):
        parser.error(f"the {args.split} split takes no --seal and no --seal-hash")
    return load_split(args.split, seal_path=args.seal, expected_hash=args.seal_hash)


def _seeds_of(args, count: int) -> list[int]:
    if args.split == "sealed":
        return [sealed_seed(args.seal, args.seal_hash, index) for index in range(count)]
    return list(first_seeds(args.split, count))


def _generate(parser: StrictParser, args) -> str:
    sealed = args.split == "sealed"
    if (args.seed is None) != sealed or (args.index is None) == sealed:
        parser.error("give --seed for train and dev, and --index for sealed")
    if not sealed:
        try:
            check_seed(args.split, args.seed)
        except ValueError as error:
            parser.error(str(error))
    elif args.index < 0:
        parser.error("--index counts from 0")
    materials = _load(parser, args)
    seed = sealed_seed(args.seal, args.seal_hash, args.index) if sealed else args.seed
    counter = TokenCounter(args.tokenizer, args.tokenizer_id)
    return writer.generate(materials, seed, counter, args.out, seal_index=args.index)


def _materials(parser: StrictParser, args) -> str:
    if args.count < 1:
        parser.error("--count is at least 1")
    materials = _load(parser, args)
    counter = TokenCounter(args.tokenizer, args.tokenizer_id)
    training.write_materials(materials, _seeds_of(args, args.count), counter, args.out)
    return f"{args.count} worlds"


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.command == "seeds":
        try:
            print(*first_seeds(args.split, args.count, args.band), sep="\n")
        except ValueError as error:
            parser.error(str(error))
        return 0
    try:
        print({"generate": _generate, "materials": _materials}[args.command](parser, args))
    except _REFUSALS as error:
        print(f"refused: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

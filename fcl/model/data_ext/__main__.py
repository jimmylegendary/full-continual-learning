"""재료의 보고를 내는 명령.

    python -m fcl.model.data_ext --tokenizer <폴더> --out <새 폴더> [--train 5] [--dev 10]

train의 앞 `--train`개와 두 dev의 앞 `--dev`개씩을 `<out>/worlds/<분할>-<seed>/`에 만들고, 분할마다 첫
seed를 `<out>/replay/` 아래에 다시 만들어 견주고, `report.json`과 `report.txt`를 쓴다. 모델을 부르지
않는다.

종료 코드는 시험대의 감사 명령과 같은 뜻이다: 0 = 어긋난 것이 없다, 1 = FAIL이 있거나 재생이 어긋났다,
2 = 인자나 폴더가 틀렸다(아무것도 만들지 않는다), 4 = FAIL은 없지만 꼭 돌아야 하는 점검이 돌지 않았다.
sealed의 재료가 없는 저장소에서는 4가 정상이다. 세계를 만들다 난 예외는 감싸지 않는다.
출력 폴더를 만든 뒤 생성이나 보고 중에 실패하면 미완성 폴더와 파일이 남을 수 있다.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from fcl.bench.audit import report as bench
from fcl.bench.data.tokens import TokenCounter
from fcl.contracts.errors import ContractError
from fcl.model.data_ext import report
from fcl.model.data_ext.partitions import PARTITIONS, seeds
from fcl.model.data_ext.worlds import make_world

# 무작위 초기화 소형 모델의 폴더에 있는 표지(tests/p0/tiny_model.py가 쓴다)
RANDOM_INIT_MARKER = "RANDOM_INIT.json"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m fcl.model.data_ext", description="report on the P1 worlds",
        allow_abbrev=False,
    )  # fmt: skip
    parser.add_argument("--tokenizer", required=True, help="folder with tokenizer.json")
    parser.add_argument("--out", required=True, help="a folder that does not exist yet")
    parser.add_argument("--train", type=int, default=5, help="number of train worlds")
    parser.add_argument("--dev", type=int, default=10, help="number of worlds of each dev band")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        chosen = {
            name: seeds(name, args.train if part.split == "train" else args.dev)
            for name, part in PARTITIONS.items()
        }
        tokenizer = bench.resolved(args.tokenizer)
        out = bench.new_output(args.out, [tokenizer])
        counter = TokenCounter(tokenizer)
        out.mkdir(parents=True)
    except (ContractError, OSError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return bench.EXIT_REFUSED

    made = [
        make_world(name, seed, counter, out / "worlds" / f"{name}-{seed}")
        for name, wanted in chosen.items() for seed in wanted
    ]  # fmt: skip
    record = report.build(made, counter)
    record["tokenizer"]["random_init_marker"] = (tokenizer / RANDOM_INIT_MARKER).is_file()
    record["replay"] = [
        report.replayed(world, counter, out / "replay" / f"{world.partition}-{world.seed}")
        for world in made if world.seed == chosen[world.partition][0]
    ]  # fmt: skip
    bench.write(out / "report.json", record)
    (out / "report.txt").write_text(report.render(record), encoding="utf-8")

    code = report.exit_code(record)
    audit = record["audit"]
    print(f"FAIL {audit['failed']}, leaks_zero {audit['leaks_zero']}, exit {code}")
    return code


if __name__ == "__main__":
    sys.exit(main())

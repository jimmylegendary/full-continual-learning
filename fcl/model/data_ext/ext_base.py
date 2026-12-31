"""Generate and verify the base world and its dev extension in sibling folders."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from fcl.bench.data import assemble, writer
from fcl.bench.data.splits import load_split
from fcl.bench.data.tokens import TokenCounter
from fcl.contracts.errors import LEDGER_MISMATCH, ContractError, FormatError
from fcl.model.data_ext import name_spans, neighbours, question_pairs, worlds
from fcl.model.data_ext.extension import (
    BASE_FILES,
    NAME_SPANS,
    NEIGHBOURS,
    QUESTION_PAIRS,
    QUESTIONS,
    BaseRef,
    ExtensionManifest,
    build_question_registry,
    check_base_world,
    check_cli_paths,
    write_extension,
)


def build_ext_base(column: str, seed: int, counter: TokenCounter, out: Path) -> ExtensionManifest:
    target = check_cli_paths(out=out)
    part = worlds._check_pair(column, seed)
    if part.split != "dev":
        raise FormatError("the extension requires a dev partition")
    world = assemble.build_world(load_split(part.split), seed, counter)
    pairs = tuple(question_pairs.question_pairs(world, counter))
    world_id = world.world_id
    contents = {
        QUESTIONS: build_question_registry(world_id, (text for pair in pairs for text in pair.texts)),
        QUESTION_PAIRS: [pair.record(world_id) for pair in pairs],
        NEIGHBOURS: list(neighbours.neighbours(world)),
        NAME_SPANS: [row.record() for row in name_spans.name_spans(world)],
    }
    target.mkdir(parents=True)
    base_dir = target / "base" / world_id
    digest = writer.write_world(world, counter, base_dir)
    base = check_base_world(base_dir, column, seed, counter, expected_sha256=digest)
    return write_extension(
        target / "ext" / world_id, part="dev-repeat", column=column, base=base, cue_world=None,
        rules={"question_pairs": question_pairs.RULE, "neighbours": neighbours.RULE, "name_spans": name_spans.RULE},
        files_map=contents, allowed_files=BASE_FILES,
    )


def load_verified_base(base_dir: Path, ref: BaseRef, counter: TokenCounter, stage: Path) -> assemble.World:
    """Recover a World and compare its written files at the new stage path to base_dir."""
    stage = check_cli_paths(out=stage, inputs=(base_dir,))
    found = check_base_world(base_dir, ref.seed_range, ref.seed, counter, expected_sha256=ref.world_sha256)
    if found != ref:
        raise ContractError(LEDGER_MISMATCH, "the base reference differs from the world")
    part = worlds._check_pair(ref.seed_range, ref.seed)
    world = assemble.build_world(load_split(part.split), ref.seed, counter)
    writer.write_world(world, counter, stage)
    worlds.check_same(base_dir, stage)
    return world


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--tokenizer", required=True, help="directory containing tokenizer.json")
    parser.add_argument("--partition", required=True, help="dev-A or dev-B")
    parser.add_argument("--seed", required=True, type=int)
    parser.add_argument("--out", required=True, help="new output directory")
    args = parser.parse_args(argv)
    try:
        out = check_cli_paths(out=args.out, tokenizer=args.tokenizer)
        counter = TokenCounter(args.tokenizer)
        manifest = build_ext_base(args.partition, args.seed, counter, out)
    except (ContractError, OSError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    print(f"{manifest.base.world_id} {manifest.base.world_sha256}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""학습용 재료와 분할의 재료 기록(`split_materials.json`).

모델 쪽은 이 파일의 함수와 훅(`hooks.WorldHook`)만 쓰고 생성기를 고치지 않는다.

- `train_worlds(seeds, counter, ...)`: 학습용 세계를 메모리에 만들어 하나씩 준다. 조각의 글과
  표지, 문항과 정답이 모두 `assemble.World`에 있다. train의 seed만 받는다. train 세계에는 F3이
  없고 되묻기는 u1-far, u1-near, u2, u3뿐이다.
- `write_materials(...)`: 분할의 이름, 틀 묶음의 hash, 구조 hash를 계약의 파일로 쓴다. 분할 사이의
  중복을 견주는 데 쓴다. 이름과 구조 hash는 그 분할의 앞에서부터 `count`개 세계에서 모은다.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Iterator

from fcl.bench.data.assemble import World, build_world
from fcl.bench.data.canonical import context_structure_hash, world_structure_hash
from fcl.bench.data.hooks import WorldHook
from fcl.bench.data.names import KINDS
from fcl.bench.data.planner import WorldParams
from fcl.bench.data.splits import SplitMaterials, check_seed, load_split
from fcl.bench.data.tokens import TokenCounter
from fcl.bench.data.writer import check_new_folder
from fcl.contracts import files
from fcl.contracts.errors import FormatError

MATERIAL_WORLDS = 5  # 재료 기록이 훑는 세계의 수


def train_worlds(
    seeds: Iterable[int],
    counter: TokenCounter,
    *,
    params: WorldParams | None = None,
    hook: WorldHook | None = None,
) -> Iterator[World]:
    materials = load_split("train")
    for seed in seeds:
        check_seed("train", seed)
        yield build_world(materials, seed, counter, params=params, hook=hook)


def material_record(materials: SplitMaterials, worlds: Iterable[World]) -> dict:
    """계약의 split materials 기록. 이름은 세계를 만들며 쓴 것 전부(질문에만 나오는 것도)다."""
    names: dict[str, set[str]] = {kind: set() for kind in KINDS}
    shapes: dict[str, set[str]] = {"world": set(), "context": set()}
    for world in worlds:
        if world.split != materials.split:
            raise FormatError(
                f"world {world.world_id} has split {world.split!r}, materials have split {materials.split!r}"
            )
        for kind in KINDS:
            names[kind].update(world.names[kind])
        contexts = world.record["contexts"]
        shapes["world"].add(world_structure_hash(contexts))
        shapes["context"].update(context_structure_hash(context) for context in contexts)
    return materials.record(
        {kind: sorted(found) for kind, found in names.items()},
        {unit: sorted(found) for unit, found in shapes.items()},
    )


def write_materials(
    materials: SplitMaterials,
    seeds: Iterable[int],
    counter: TokenCounter,
    out: str | os.PathLike,
    *,
    params: WorldParams | None = None,
) -> dict:
    """새 폴더 `out`에 split_materials.json을 쓰고 그 내용을 돌려준다."""
    out = check_new_folder(out)
    worlds = (build_world(materials, seed, counter, params=params) for seed in seeds)
    record = material_record(materials, worlds)
    out.mkdir(parents=True)
    files.write_split_materials(out / files.SPLIT_MATERIALS_NAME, record)
    return record

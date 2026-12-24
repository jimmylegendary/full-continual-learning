"""여러 칸의 판정을 시험하는 도우미. 상태는 손으로 적은 사전이고 모델 출력이 아니다.

`result`는 순서표가 낸 것만 적는다. 그 결과가 어느 칸, 어느 세계, 어느 설정의 것인지는 `filled`가
실행기가 적는 모양으로 채운다. 틀린 값을 시험할 때는 결과에 그 값을 먼저 적어 둔다.
"""

from __future__ import annotations

import dataclasses
import json
from fractions import Fraction as F

from experiments.p1.spk1.common import codehash
from experiments.p1.spk1.judge import rules, stages, tables
from experiments.p1.spk1.judge.cell import Cell
from experiments.p1.spk1.judge.overall import REQUIRED_CELLS, Found, slot
from experiments.p1.spk1.judge.runs import CellOutcome, Runs
from tests.p1.test_judge_tables import settings_record

SPK1 = codehash.REPO_ROOT / "experiments/p1/spk1"
CRITERIA = (SPK1 / "criteria.md").read_text(encoding="utf-8")
README = (SPK1 / "README.md").read_text(encoding="utf-8")
PLAN = (codehash.REPO_ROOT / "docs/21-p1-melete-mvp.md").read_text(encoding="utf-8")

S, R, M, U = "성공", "반증", "중간", "판정 불가(표본)"
INVALID, NONE = "INVALID", "NOT RUN"
CALIBRATION, BASE_CTX = "판정 불가(보정 단계)", "판정 불가(base·ctx)"
BASES = ("s135", "s360")
OTHER = {"s135": "s360", "s360": "s135"}
PASSED = {"s135": [], "s360": []}
# criteria.md 5.3절의 세계의 표
JUDGED_SEEDS = (2000, 2001, 2002)
REPEAT_SEEDS = {
    1: (2003, 2004, 2005), 2: (2006, 2007, 2008), 3: (2009, 2010, 2011), 4: (2012, 2013, 2014),
}  # fmt: skip


def stage(cell: Cell) -> int:
    return REQUIRED_CELLS[cell].stage


def rank_site(k: int, base: str = "s135", site: str = "down-all-r4") -> Cell:
    return Cell(base, k, site)


def ol1(k: int, base: str = "s135", method: str = "ol1-first") -> Cell:
    return Cell(base, k, write_method=method)


def later(k: int, base: str = "s135", augmentation: str = "b", method: str = "untrained") -> Cell:
    return Cell(base, k, augmentation=augmentation, write_method=method)


def records(given=None, default=R, flags=None) -> list[Found]:
    """58칸. `given`은 칸 -> 판정이나 (판정, 되풀이의 판정), `default`는 나머지의 판정이거나 함수다."""
    given, flags, made = dict(given or {}), flags or {}, []
    for cell in REQUIRED_CELLS:
        value = given.pop(cell, None)
        if value is None:
            value = default(cell) if callable(default) else default
        judged, repeated = value if isinstance(value, tuple) else (value, NONE)
        made.append(Found(cell, judged, repeated, tuple(flags.get(cell, ()))))
    assert not given, f"not required: {given}"
    return made


def result(order: int, also=(), rho=None) -> dict:
    """`rules.judge_cell`의 결과에서 이 단위가 읽는 것. `also`는 걸린 행 아래에서 참인 순서다."""
    assert all(n > order for n in also)
    return {
        "judgement": rules.JUDGEMENTS[order],
        "order": order,
        "orders": {str(n): n == order or n in also for n in range(1, 11)},
        "flags": [],
        "estimates": {"rho_judged": rho},
    }


def identity(cell: Cell, **changes) -> dict:
    """그 칸을 돌린 설정의 값. 기반마다, 쓰기 방식마다 실제처럼 다르다."""
    trained = cell.write_method != "untrained"
    return {
        "eta": None if trained else "0.1",
        "code_sha256": "c" * 64,
        "documents": {"criteria.md": "d" * 64, "toy_world_spec.md": "e" * 64},
        "general_text_sha256": "f" * 64,
        "base_revision": f"revision of {cell.base}",
        "base_files": {"model.safetensors": "1" * 64, "tokenizer.json": "2" * 64},
        "write_settings": {
            "a0_rule": "normal-std-inv-sqrt-in", "augmentation": cell.augmentation,
            "dtype": "fp32", "loss": "next-token-ce-mean", "norm_clip": 1.0,
            "ol1_checkpoint_sha256": "3" * 64 if trained else None,
            "write_method": cell.write_method,
        },
        "calibration_sha256": "4" * 64,
        **changes,
    }  # fmt: skip


def worlds(*seeds: int) -> dict:
    return {f"toy1-main-{seed}": {"pairs": 20} for seed in seeds}


def filled(results: dict, *, repeat: bool = False) -> dict:
    """결과마다 칸, 쓴 세계, 식별 값을 채운다. 이미 적힌 값은 그대로 둔다."""
    made = {}
    for cell, one in results.items():
        at = {"none": 1 if cell == Cell(cell.base, cell.k) else 2, "b": 3, "c": 4}[
            cell.augmentation
        ]
        seeds = REPEAT_SEEDS[at] if repeat else JUDGED_SEEDS
        ran = {"cell": vars(cell), "by_world": worlds(*seeds), "identity": identity(cell)}
        made[cell] = {**ran, **one} if isinstance(one, dict) else one
    return made


def plan_of(results=None, repeats=None, gates=None, measured=False) -> stages.Plan:
    return stages.plan(
        gates or PASSED, filled(results or {}), filled(repeats or {}, repeat=True),
        measured=measured,
    )  # fmt: skip


def first_stage(s135=(8, 8, 8), s360=(8, 8, 8)) -> dict[Cell, dict]:
    """단계 1의 여섯 칸. 값은 걸린 순서이거나 (걸린 순서, 그 아래에서 참인 순서들)."""
    made = {}
    for base, orders in (("s135", s135), ("s360", s360)):
        for k, order in zip((1, 3, 10), orders, strict=True):
            order, also = order if isinstance(order, tuple) else (order, ())
            made[Cell(base, k)] = result(order, also)
    return made


def second_stage(skip=()) -> dict[Cell, dict]:
    """단계 2의 32칸이 모두 반증인 결과. ρ_판정은 1/10이다."""
    return {
        cell: result(8, rho=F(1, 10))
        for cell in REQUIRED_CELLS
        if stage(cell) == 2 and cell.base not in skip
    }


def every(first=None, *, method: str = "ol1-first") -> dict[Cell, dict]:
    """네 단계를 모두 돈 58칸. 모두 반증이고 `first`는 단계 1을 갈아 넣는다."""
    made = {**(first or first_stage()), **second_stage()}
    for cell in REQUIRED_CELLS:
        if stage(cell) > 2:
            if cell.write_method == "ol1-one":
                cell = dataclasses.replace(cell, write_method=method)
            made[cell] = result(8)
    return made


def file_of(results=None, repeats=None, *, rehearsal: bool = False) -> bytes:
    """judge 명령이 쓰는 result.json. `tables.result`가 내는 모양 그대로다."""

    def outcomes(given, repeat):
        return [
            CellOutcome(cell, one["identity"]["eta"], one, None, [])
            for cell, one in filled(given or {}, repeat=repeat).items()
        ]

    settings = settings_record(rehearsal=rehearsal)
    record = tables.result(
        settings, outcomes(results, False), Runs({}, {}, {}), repeats=outcomes(repeats, True)
    )
    return json.dumps(record, ensure_ascii=False).encode("utf-8")


def files_of(results, repeats=None) -> list[bytes]:
    """판정은 단계마다 파일 하나, 되풀이는 파일 하나."""
    at = {cell: stage(slot(cell)) for cell in results}
    numbers = sorted({*at.values()})
    made = [file_of({c: one for c, one in results.items() if at[c] == n}) for n in numbers]
    return [*made, file_of(repeats=repeats)] if repeats else made


def states(given=None, default=R, flags=None, **changed) -> dict:
    """손으로 적은 상태 파일."""
    cells = [
        {"cell": vars(r.cell), "judged": r.judged, "repeated": r.repeated, "flags": list(r.flags)}
        for r in records(given, default, flags)
    ]
    record = {
        "format": "spk1-states-1", "counts_as_evidence": False, "base": "s135",
        "ol1_measured": True, "cells": cells,
    }  # fmt: skip
    return {**record, **changed}


def command(folder, capsys, files: list[bytes], *extra: str) -> tuple[int, dict | None, str]:
    """결과 파일들로 명령줄을 부른다. (종료 코드, 표준 출력의 JSON, 표준 오류)."""
    paths = []
    for n, payload in enumerate(files):
        path = folder / f"result-{n}.json"
        path.write_bytes(payload)
        paths.append(str(path))
    given = extra or ("--base", "s135", "--ol1-measured", "yes")
    code = stages.main(["--results", *paths, *given])
    out, error = capsys.readouterr()
    return code, json.loads(out) if out else None, error


def command_of_states(folder, capsys, record: dict, *extra: str) -> tuple[int, dict | None, str]:
    path = folder / "states.json"
    path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    code = stages.main([str(path), *extra])
    out, error = capsys.readouterr()
    return code, json.loads(out) if out else None, error

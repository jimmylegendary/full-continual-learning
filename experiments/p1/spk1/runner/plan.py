"""shard 목록과 호출 수. README.md 8절의 식을 기반·세계·k의 부분에서 계산한다.

수는 셋으로 나눠 센다.

- `COUNTED`: README.md 8절의 합계 표에 있는 쓰기 step, 생성, 일반 글 forward.
- `OUTSIDE`: 그 표에 넣지 않은 호출(함수 보존 점검, 복원 검사, 조각의 재현, 보정의 빈 가지 일반 글).
- 실행이 남기는 「하지 않은 수」는 `shards.py`가 센다. 계획 = 한 것 + 하지 않은 것이다.

「생성」의 수는 답하는 질문의 수(답 행의 수)이고 generate 호출의 수가 아니다.

시간은 적지 않는다. 첫 실측의 결과를 주면 그것이 근거가 되는 측정일 때만 어림을 덧붙인다
(`estimate`). 실측 파일에서 읽는 것은 다음뿐이다(다른 key는 보지 않는다).

    {"counts_as_evidence": true,
     "rows": [{"item": "write_step" | "generation" | "general_text",
               "base": "s135", "revision": "<40자>", "dtype": "fp32", "device": "cuda", "batch": 1,
               "repeats": 50, "discarded": false, "counts_as_evidence": true,
               "seconds": <호출 하나의 중앙값>}, ...]}

`write_step`은 256 token 조각의 쓰기 step 1번, `generation`은 질문 하나(입력과 이어 쓰기 전부),
`general_text`는 256 token forward 1번이다.

문서가 비워 둔 것과 여기서 정한 것:

- 예산 때문에 빼는 것(`skip`)은 README.md 8절의 순서에서 앞의 몇 개인가로만 받는다. 그래서 순서를
  어기거나 본 판정, 누적 쓰기, 가지의 저장을 빼는 방법이 없다.
- 누적 판독을 빼면 조각 직후의 2-hop이 다시 쓸 `base`의 답이 없어진다. 그때는 `base`가 조각 직후의
  2-hop에 직접 답한다.
- 일반 글 shard에는 조각이 없다. 함수 보존 점검은 첫 구간으로 한다.
- 되풀이는 본 판정 질문만 네 조건으로 묻는다. 누적 가지가 없고 예산 때문에 빼는 것도 없다. 함수 보존
  점검, 복원 검사(저장하는 가지에만), 조각의 재현은 판정과 같은 규칙으로 센다.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from experiments.p1.spk1.common import ids, shard
from experiments.p1.spk1.judge import eta as eta_rules
from experiments.p1.spk1.judge import limits
from experiments.p1.spk1.judge.score import ASKED, MAIN
from experiments.p1.spk1.judge.settings import CALIBRATION, JUDGEMENT, REPEAT
from experiments.p1.spk1.toy_world import bank

COUNTED = ("write_steps", "generations", "general_text")
OUTSIDE = ("function_check", "restore_check", "reconstruction", "empty_general_text")

# README.md 8절: 예산을 넘을 것 같을 때 생성을 빼는 순서
CUMULATIVE_WRONG, SAME_SURFACE, CUMULATIVE = "누적 판독의 틀린 조각", "같은 표면", "누적 판독"
SKIP_ORDER = (CUMULATIVE_WRONG, SAME_SURFACE, CUMULATIVE)

# (판독, 종류) -> context 하나의 질문 수(toy_world_spec.md 5절)
PER_CONTEXT = {
    ("solo", "diff"): 100,
    ("solo", "same"): 100,
    ("solo", "hop2"): 10,
    ("v5", "diff"): 100,
    ("v5", "hop2"): 25,
    ("v6", "revise"): 10,
    ("v6", "keep"): 10,
}
# base의 답은 본문이 같은 질문에 한 번만 만든다. 2-hop은 누적의 것을 조각 직후가 다시 쓴다.
BASE_ORDER = sorted(PER_CONTEXT, key=lambda place: place == ("solo", "hop2"))
# base가 새로 답하지 않는 자리 -> 그 답을 이미 낸 자리
_REUSED = {
    ("v5", "diff"): MAIN,
    ("v6", "revise"): MAIN,
    ("v6", "keep"): MAIN,
    ("solo", "hop2"): ("v5", "hop2"),
}

# 센 것 -> 실측 파일의 item
ITEMS = {
    "write_steps": "write_step",
    "generations": "generation",
    "general_text": "general_text",
}
REPEATS = 50  # n2_first_measurement.md 1절의 호출 단위의 반복 수
ESTIMATE = "어림"


# --- 무엇을 묻나 ------------------------------------------------------------------------


def asks(phase: str, place: tuple[str, str], condition: str, skip: int = 0) -> bool:
    """이 단계에서 (판독, 종류)를 이 조건으로 묻는가. `skip`은 `SKIP_ORDER`에서 뺀 수다."""
    if condition not in ASKED[place]:
        return False
    if phase == CALIBRATION:
        return place == MAIN and condition != "wrong"
    if phase == REPEAT:
        return place == MAIN
    reading, kind = place
    dropped = SKIP_ORDER[:skip]
    cumulative = reading != "solo"
    return not (
        (CUMULATIVE_WRONG in dropped and cumulative and condition == "wrong")
        or (SAME_SURFACE in dropped and kind == "same")
        or (CUMULATIVE in dropped and cumulative)
    )


# --- 수 ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Size:
    """세계 하나의 크기."""

    contexts: int
    measured: int  # 일반 글을 재는 조각 직후 가지의 수


def size_of(world: str) -> Size:
    shape = bank.SHAPES[ids.parse_world_id(world).split]
    return Size(len(shape.conditions), len(shape.general_text))


def shard_counts(shard_id: str, phase: str, *, skip: int = 0, size: Size | None = None) -> Counter:
    """shard 하나가 할 호출의 수."""
    found = ids.parse_shard_id(shard_id)
    counts = Counter(function_check=2)
    if found.kind == "general-text":
        name = "empty_general_text" if phase == CALIBRATION else "general_text"
        counts[name] = limits.WINDOWS
        return counts
    size = size or size_of(found.world)

    def questions(*conditions: str) -> int:
        return size.contexts * sum(
            number
            for place, number in PER_CONTEXT.items()
            for condition in conditions
            if asks(phase, place, condition, skip)
        )

    if found.kind == "control":
        reused = sum(
            PER_CONTEXT[place]
            for place, source in _REUSED.items()
            if asks(phase, place, "base", skip) and asks(phase, source, "base", skip)
        )
        counts["generations"] = questions("base", "ctx") - size.contexts * reused
        return counts
    pieces = size.contexts * ids.ORIGINAL_PIECES
    counts["generations"] = questions("write", "wrong")
    counts["write_steps"] = pieces * found.k
    counts["general_text"] = size.measured * limits.WINDOWS
    if phase == JUDGEMENT:
        counts["write_steps"] += size.contexts * ids.CORRECTION_NUMBER * found.k
        counts["general_text"] += size.contexts * limits.WINDOWS
    if phase != CALIBRATION:
        counts["reconstruction"] = pieces
        counts["restore_check"] = 2 * _stored(size, phase)
    return counts


def _stored(size: Size, phase: str) -> int:
    """write shard 하나에서 텐서를 저장하는 가지: 일반 글을 재는 조각 직후 가지와, 판정의 누적 가지."""
    snapshots = size.contexts * ids.CORRECTION_NUMBER if phase == JUDGEMENT else 0
    return snapshots + size.measured


def stored_branches(shard_id: str, phase: str = JUDGEMENT) -> int:
    """텐서를 저장하는 가지의 수(toy_world_spec.md 9.4절). 보정 가지는 저장하지 않는다."""
    found = ids.parse_shard_id(shard_id)
    if found.kind != "write" or ids.parse_world_id(found.world).split == "cal":
        return 0
    return _stored(size_of(found.world), phase)


def total(shards: Iterable[str], phase: str, skip: int = 0) -> Counter:
    return sum((shard_counts(one, phase, skip=skip) for one in shards), Counter())


# --- shard 목록 --------------------------------------------------------------------------


def base_shards(base: str, worlds: Iterable[str]) -> list[str]:
    """빈 가지의 shard: 일반 글과, 세계마다의 대조."""
    controls = [ids.shard_id(base, world, kind="control") for world in worlds]
    return [ids.shard_id(base, kind="general-text"), *controls]


def judgement_shards(
    bases: Iterable[str], worlds: Iterable[str], steps: Iterable[int]
) -> list[str]:
    worlds, steps = list(worlds), list(steps)
    return [
        name
        for base in bases
        for name in (
            *base_shards(base, worlds),
            *(ids.shard_id(base, w, kind="write", k=k) for w in worlds for k in steps),
        )
    ]


def repeat_shards(cells: Iterable[Mapping], worlds: Iterable[str]) -> list[str]:
    """`cells`는 되풀이 설정의 `repeat.cells`다. 칸이 없는 기반의 shard는 없다."""
    worlds, steps = list(worlds), {}
    for cell in cells:
        steps.setdefault(cell["base"], []).append(cell["k"])
    return [name for base in steps for name in judgement_shards([base], worlds, steps[base])]


def calibration_shards(base: str, world: str, etas: Mapping[int, Iterable[str]]) -> list[str]:
    """`etas`는 k -> η의 십진 글자들이다."""
    return [
        ids.shard_id(base, world, kind="write", k=k, eta=float(eta))
        for k, texts in etas.items()
        for eta in texts
    ]


def reachable_etas() -> set[float]:
    """규칙(criteria.md 4절)이 돌리라고 할 수 있는 η의 전부."""
    grid = list(eta_rules.FIRST_GRID)
    for _ in range(eta_rules.WIDENINGS):
        grid += [min(grid) / 10, max(grid) * 10]
    return {float(eta * factor) for eta in grid for factor in (1, *eta_rules.NARROW)}


def remaining(
    planned: Iterable[str], run_folders: Iterable[str | Path], settings_sha256: str | None = None
) -> list[str]:
    """run 폴더들에서 OK로 끝나지 않은 shard. DONE과 파일을 대조해 OK를 정한다.

    `run_folders`는 shard 폴더가 바로 아래에 있는 폴더다. shard가 하나도 없는 폴더는 오류다(위치를
    잘못 준 것을 「모두 남았다」로 읽지 않는다). 실행 설정을 주면 다른 설정으로 돈 shard도 오류다.
    """
    for folder in run_folders:
        if not any(_is_shard(path.name) for path in Path(folder).iterdir()):
            raise ValueError(f"no shard folder is directly inside {folder}")
    done = set()
    for record in shard.collect(run_folders).finished.values():
        if settings_sha256 not in (None, record.config["settings_sha256"]):
            raise ValueError(f"{record.shard_id} was run with other settings")
        done.add(record.shard_id)
    return [name for name in planned if name not in done]


def _is_shard(name: str) -> bool:
    try:
        ids.parse_shard_id(name)
    except ValueError:
        return False
    return True


# --- 출력 ---------------------------------------------------------------------------------


def _record(counts: Mapping[str, int], names: Iterable[str]) -> dict[str, int]:
    return {name: counts[name] for name in names if counts[name]}


def _plan(shards: list[str], phase: str, skip: int = 0) -> dict:
    counts = total(shards, phase, skip)
    stored = Counter()
    for name in shards:
        stored[ids.parse_shard_id(name).base] += stored_branches(name, phase)
    return {
        "shards": shards,
        "shard_count": len(shards),
        "counts": _record(counts, COUNTED),
        "outside": _record(counts, OUTSIDE),
        "stored_branches": dict(stored),
        "not_run": list(SKIP_ORDER[:skip]),
    }


def judgement_plan(bases, worlds, steps, skip: int = 0) -> dict:
    return _plan(judgement_shards(bases, worlds, steps), JUDGEMENT, skip)


def repeat_plan(cells: Iterable[Mapping], worlds: Iterable[str]) -> dict:
    return _plan(repeat_shards(cells, worlds), REPEAT)


def calibration_plan(bases, world: str, steps, etas: int) -> dict:
    """η를 `etas`개 돌 때. 어느 η인지는 앞의 결과가 정하므로 목록에는 첫 격자까지만 든다."""
    grid = [eta_rules.decimal_text(eta) for eta in eta_rules.FIRST_GRID]
    first = [
        name
        for base in bases
        for name in (
            *base_shards(base, [world]),
            *calibration_shards(base, world, {k: grid for k in steps}),
        )
    ]
    counts = total(first, CALIBRATION)
    one = Counter()
    for base in bases:
        one += total(calibration_shards(base, world, {k: grid[:1] for k in steps}), CALIBRATION)
    for _ in range(etas - len(grid)):
        counts += one
    return {
        "etas": etas,
        "first_shards": first,
        "shard_count": len(first) + len(bases) * len(steps) * (etas - len(grid)),
        "counts": _record(counts, COUNTED),
        "outside": _record(counts, OUTSIDE),
    }


# --- 시간의 어림 ---------------------------------------------------------------------------


def _row_problems(row: Mapping, base: str) -> list[str]:
    """이 행이 근거가 되는 측정이 아닌 까닭."""
    problems = []
    if row.get("counts_as_evidence") is not True:
        problems.append("근거가 되는 측정이라는 표시(counts_as_evidence)가 참이 아니다")
    if row.get("discarded") is not False:
        problems.append("버린 측정이거나 버리지 않았다는 표시가 없다")
    if row.get("revision") != ids.BASES[base].revision:
        problems.append("가중치의 revision이 등록한 것이 아니다")
    if row.get("device") != "cuda":
        problems.append("GPU에서 잰 것이 아니다")
    if (row.get("dtype"), row.get("batch")) != ("fp32", 1):
        problems.append("fp32, batch 1로 잰 것이 아니다")
    repeats = row.get("repeats")
    if type(repeats) is not int or repeats < REPEATS:
        problems.append(f"반복 수가 정한 {REPEATS}보다 적다")
    seconds = row.get("seconds")
    if type(seconds) not in (int, float) or not 0 < seconds < float("inf"):
        problems.append("시간이 양수가 아니다")
    return problems


def estimate(measured, counts: Mapping[str, Mapping[str, int]]) -> dict:
    """`counts`는 기반 -> `COUNTED`의 수다. 하나라도 근거가 없으면 어림하지 않고 까닭을 적는다."""
    problems = []
    if not isinstance(measured, Mapping) or measured.get("counts_as_evidence") is not True:
        problems.append("파일에 근거가 되는 측정이라는 표시(counts_as_evidence)가 없다")
    rows = measured.get("rows") if isinstance(measured, Mapping) else None
    rows = [row for row in rows if isinstance(row, Mapping)] if isinstance(rows, list) else []
    seconds: dict[str, float] = {}
    for base, planned in counts.items():
        for item in (name for name in COUNTED if planned.get(name)):
            found = [r for r in rows if (r.get("base"), r.get("item")) == (base, ITEMS[item])]
            if len(found) != 1:
                problems.append(f"{base}, {item}: 측정이 하나가 아니다({len(found)}개)")
                continue
            why = _row_problems(found[0], base)
            problems += [f"{base}, {item}: {one}" for one in why]
            if not why:
                seconds[base] = seconds.get(base, 0.0) + planned[item] * found[0]["seconds"]
    if problems:
        return {"refused": problems}
    return {
        ESTIMATE: {base: round(value) for base, value in seconds.items()},
        "unit": "초",
        "note": (
            "어림이다. 프로세스 하나로 하나씩 이어 돌 때의 값이고 표 밖의 호출과 적재는 넣지 "
            "않았다. 생성은 실측이 쓴 입력 길이로 셈해 ctx의 긴 입력은 이보다 오래 걸린다"
        ),
    }


def read_measurement(path: str | Path):
    try:
        return json.loads(Path(path).read_bytes())
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None


"""첫 실측의 상수, 고정 입력, 시계와 반복, 메모리, 판정의 순수 함수. 모델을 올리지 않는다.

문서가 비워 둔 것과 여기서 정한 것:

- 고정 입력은 seed 0의 한 흐름(`fixed_inputs`)에서 자리를 나눠 쓴다. 길이 n의 forward는 그
  흐름의 `forward` 조각의 앞 n개다.
- 호출 단위(50번)는 forward, 이어 쓰기 한 token, 질문을 읽고 16 token을 이어 쓰는 생성 호출,
  쓰기 1 step이다. 묶음 단위(3번)는 여러 step을 잇는 3 step과 10 step의 쓰기다. M5(단위 20개)와
  M6(바깥 step 10번)은 문서가 정한 자기 횟수를 쓴다. M2의 적재와 대조는 한 번이다.
- M5에서 「모두 돌고 있던 구간」의 처리량은 구간에 겹친 몫(겹친 시간 ÷ 그 단위의 시간)을 모두
  더해 구간의 길이로 나눈 것이다. 단위 시간의 중앙값은 구간 안에 온전히 든 단위에서 낸다.
- M4와 M5의 쓰기 step 크기는 0.1이다(`WRITE_ETA`, η 격자의 한 값). 시간은 step 크기에 거의
  달리지 않는다. 발산하면 그 항목은 오류다.
- vCPU와 RAM은 보이는 값과 cgroup v2의 한도 가운데 작은 쪽이다(`machine`). 컨테이너는 한도보다 많은
  core를 보일 수 있다. vCPU의 한도는 내림한 정수(최소 1)로 쓴다.
"""

from __future__ import annotations

import hashlib
import math
import re
import statistics
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy

from experiments.p1.spk1.common import ids
from experiments.p1.spk1.common.rows import MAX_NEW_TOKENS

SCHEMA_VERSION = "fcl.n2-first-measurement/v0"
SEED = 0
ITEMS = ("m1", "m2", "m3", "m4", "m5", "m6")
DTYPES = ("fp32", "bf16")
TORCH_DTYPES = {"fp32": "float32", "bf16": "bfloat16"}
GPU_CLASSES = ("24", "48")

WARMUP = 1
LENGTHS = (1, 16, 64, 256, 1024)
QUESTION_BATCHES = (1, 8, 32)
PIECE_TOKENS = 256
QUESTION_TOKENS = 120
NEW_TOKENS = MAX_NEW_TOKENS  # 16

WRITE_ETA = 0.1
CLIP_NORM = ids.write_settings(eta=WRITE_ETA)["norm_clip"]  # SPK-1의 쓰기 설정의 값
WRITE_STEPS = (1, 3, 10)

M5_WRITE_STEPS = 3
M5_QUESTIONS = 20
M5_TOLERANCE = 0.05

# M6(n2_first_measurement.md 8절). 안쪽 step 크기, KL 무게, 바깥 학습률은 근거 없는 출발값이고
# docs/21의 자리표시를 정하는 값이 아니다.
M6_PIECES = (3, 1)  # 에피소드의 조각 수: 기본, 작은 것
M6_WRITE_STEPS = 3
M6_QUESTION_TOKENS = 128
M6_ANSWER_TOKENS = 8
M6_GENERAL_TOKENS = 256
M6_INNER_STEP = 0.1
M6_KL_WEIGHT = 1.0
M6_OUTER_LR = 0.001
M6_RELATIVE_FLOOR = 1e-3
M6_METHODS = ("second", "first")

FIT_FRACTION = 0.9
GIB = 2**30


@dataclass(frozen=True)
class Repeats:
    """반복의 수."""

    call: int
    bundle: int
    units: int  # M5의 프로세스마다의 단위
    procs: tuple[int, ...]  # M5의 p
    outer: int  # M6의 바깥 step


FULL = Repeats(call=50, bundle=3, units=20, procs=(1, 2, 4, 8, 12), outer=10)
REHEARSAL = Repeats(call=3, bundle=2, units=3, procs=(1, 2), outer=2)


def threads_for(procs: int, vcpu: int, rehearsal: bool) -> int:
    """모델 프로세스 하나의 계산 스레드. 실제 측정은 vCPU ÷ p의 내림(최소 1)이고, 리허설은
    모든 모델 프로세스를 합쳐 2개 이하다."""
    return max(1, (2 if rehearsal else vcpu) // procs)


# --- 기계의 크기 --------------------------------------------------------------------------

CGROUP = Path("/sys/fs/cgroup")  # cgroup v2. 컨테이너 안에서 자기 한도가 보이는 자리
UNREAD_LIMIT = "한도를 읽지 못함"


def _limit_words(path: Path, count: int) -> list[int] | None:
    """한도 파일의 양의 정수 `count`개. 한도가 없거나(`max`) 읽지 못하면 None."""
    try:
        words = [int(word) for word in path.read_text(encoding="ascii").split()]
    except (OSError, ValueError):
        return None
    return words if len(words) == count and min(words) > 0 else None


def machine(vcpu: int, memory_bytes: int, cgroup: Path = CGROUP) -> dict:
    """보이는 값(`visible`), cgroup의 한도(`limit`), 쓰는 값(`used`. 둘 가운데 작은 쪽)."""

    def record(visible: int, limit: float | None, whole: int | None) -> dict:
        if limit is None:
            return {"visible": visible, "limit": None, "used": visible, "note": UNREAD_LIMIT}
        return {"visible": visible, "limit": limit, "used": min(visible, whole), "note": None}

    quota, period = _limit_words(cgroup / "cpu.max", 2) or (None, 1)
    (memory,) = _limit_words(cgroup / "memory.max", 1) or (None,)
    return {
        "vcpu": record(vcpu, None, None)
        if quota is None
        else record(vcpu, quota / period, max(1, quota // period)),
        "memory_bytes": record(memory_bytes, memory, memory),
    }


# --- 고정 입력 ---------------------------------------------------------------------------

SLICES = {
    "forward": max(LENGTHS),
    "questions": max(QUESTION_BATCHES) * QUESTION_TOKENS,
    "next": 1,
    "pieces": max(M6_PIECES) * PIECE_TOKENS,
    "episode_question": M6_QUESTION_TOKENS,
    "general": M6_GENERAL_TOKENS,
}


def allowed_ids(tokenizer) -> list[int]:
    """special token을 뺀 어휘."""
    special = set(tokenizer.all_special_ids)
    special |= {index for index, token in tokenizer.added_tokens_decoder.items() if token.special}
    return [index for index in range(len(tokenizer)) if index not in special]


def fixed_inputs(allowed: Sequence[int]) -> dict[str, list[int]]:
    rng = numpy.random.Generator(numpy.random.PCG64(SEED))
    drawn = rng.choice(numpy.asarray(allowed, dtype=numpy.int64), size=sum(SLICES.values()))
    found, start = {}, 0
    for name, size in SLICES.items():
        found[name] = [int(token) for token in drawn[start : start + size]]
        start += size
    return found


def ids_sha256(token_ids: Sequence[int]) -> str:
    """little-endian int64 bytes의 sha256."""
    return hashlib.sha256(numpy.asarray(token_ids, dtype="<i8").tobytes()).hexdigest()


def pieces_of(inputs: Mapping[str, Sequence[int]], count: int) -> list[list[int]]:
    return [
        list(inputs["pieces"][i * PIECE_TOKENS : (i + 1) * PIECE_TOKENS]) for i in range(count)
    ]


def questions_of(inputs: Mapping[str, Sequence[int]], count: int) -> list[list[int]]:
    found = inputs["questions"]
    return [list(found[i * QUESTION_TOKENS : (i + 1) * QUESTION_TOKENS]) for i in range(count)]


# --- 시계와 반복 -------------------------------------------------------------------------


def _nothing() -> None:
    pass


def sync_for(device: str) -> Callable[[], None]:
    """GPU 작업의 앞뒤에서 부르는 동기화."""
    if device != "cuda":
        return _nothing
    import torch

    return torch.cuda.synchronize


def summary(seconds: Sequence[float]) -> dict:
    return {
        "seconds": statistics.median(seconds),
        "min_seconds": min(seconds),
        "max_seconds": max(seconds),
        "repeats": len(seconds),
        "warmup": WARMUP,
    }


def measure(
    run: Callable,
    repeats: int,
    *,
    setup: Callable | None = None,
    sync: Callable[[], None] = _nothing,
    clock: Callable[[], float] = time.perf_counter,
) -> dict:
    """준비 실행 `WARMUP`번을 버리고 `repeats`번을 잰다. `setup`은 재지 않고, 있으면 그 값을
    `run`에 준다."""
    seconds = []
    for index in range(WARMUP + repeats):
        arguments = () if setup is None else (setup(),)
        sync()
        start = clock()
        run(*arguments)
        sync()
        end = clock()
        if index >= WARMUP:
            seconds.append(end - start)
    return summary(seconds)


# --- 메모리 ------------------------------------------------------------------------------


def reset_peak(device: str) -> None:
    if device == "cuda":
        import torch

        torch.cuda.reset_peak_memory_stats()


def peak_memory(device: str) -> dict | None:
    """(GiB). CPU에서는 재지 못한다."""
    if device != "cuda":
        return None
    import torch

    return {
        "peak_allocated_gib": torch.cuda.max_memory_allocated() / GIB,
        "peak_reserved_gib": torch.cuda.max_memory_reserved() / GIB,
        "total_gib": torch.cuda.get_device_properties(0).total_memory / GIB,
    }


def fits(status: str, memory: Mapping | None) -> bool | None:
    """「들어간다」: OOM 없이 끝나고 예약의 최댓값이 전체의 0.9배 이하. 알 수 없으면 None."""
    if status == "oom":
        return False
    if status != "ok" or memory is None:
        return None
    return memory["peak_reserved_gib"] <= FIT_FRACTION * memory["total_gib"]


def counts_as_evidence(*, real_weights: bool, gpu: bool, reduced: bool, discarded: bool) -> bool:
    return real_weights and gpu and not reduced and not discarded


# --- 오류 ---------------------------------------------------------------------------------

_PATH = re.compile(r"(?<![\w.<])/[^\s'\"(),:]+")


def is_oom(error: BaseException) -> bool:
    text = str(error).lower()
    return (
        isinstance(error, MemoryError)
        or type(error).__name__ == "OutOfMemoryError"
        or "out of memory" in text
        or "can't allocate memory" in text
    )


def scrub(text: str) -> str:
    """절대 경로를 지우고 한 줄로 만든다(결과에 인스턴스의 경로를 남기지 않는다)."""
    return " ".join(_PATH.sub("<경로>", text).split())[:500]


def describe(error: BaseException) -> str:
    return scrub(f"{type(error).__name__}: {error}")


# --- 계산 ---------------------------------------------------------------------------------


def fit_line(lengths: Sequence[int], seconds: Sequence[float]) -> dict:
    """`t(n) = t_l + n × t_tok`의 최소제곱. 잔차는 절댓값의 최댓값이다."""
    n = numpy.asarray(lengths, dtype=numpy.float64)
    t = numpy.asarray(seconds, dtype=numpy.float64)
    design = numpy.stack([numpy.ones_like(n), n], axis=1)
    (t_l, t_tok), *_ = numpy.linalg.lstsq(design, t, rcond=None)
    residual = numpy.abs(t - (t_l + n * t_tok)).max()
    return {"t_l": float(t_l), "t_tok": float(t_tok), "max_residual": float(residual)}


def choose_procs(throughputs: Mapping[int, float | None]) -> int | None:
    """처리량이 가장 높은 p. 가장 높은 값의 95% 이상이면 비슷한 것이고 작은 p를 고른다.
    「불가」(None)는 후보가 아니다."""
    valid = {p: value for p, value in throughputs.items() if value is not None}
    if not valid:
        return None
    best = max(valid.values())
    return min(p for p, value in valid.items() if value >= best * (1 - M5_TOLERANCE))


def common_window(spans: Sequence[Sequence[Sequence[float]]]) -> tuple[float, float]:
    """프로세스마다의 (시작, 끝) 목록에서 모두 돌고 있던 구간."""
    return max(one[0][0] for one in spans), min(one[-1][1] for one in spans)


def window_throughput(spans: Sequence[Sequence[Sequence[float]]]) -> dict:
    low, high = common_window(spans)
    units = [unit for one in spans for unit in one]
    if high <= low:
        return {"units_per_minute": None, "unit_seconds": None, "units_in_window": 0.0}
    share = sum(max(0.0, min(end, high) - max(start, low)) / (end - start) for start, end in units)
    inside = [end - start for start, end in units if start >= low and end <= high]
    return {
        "units_per_minute": share / (high - low) * 60,
        "unit_seconds": statistics.median(inside or [end - start for start, end in units]),
        "units_in_window": share,
    }


def judge_gradients(first: Sequence[float], second: Sequence[float]) -> dict:
    """8절의 유효성. `first`는 1차 근사(g1), `second`는 2차 미분(g2)의 A0 gradient다."""
    g1 = numpy.asarray(first, dtype=numpy.float64).ravel()
    g2 = numpy.asarray(second, dtype=numpy.float64).ravel()

    def norm(values) -> float | None:
        if not numpy.isfinite(values).all():
            return None
        return float(numpy.linalg.norm(values))

    n1, n2 = norm(g1), norm(g2)
    result = {"g1_norm": n1, "g2_norm": n2, "relative_difference": None, "valid": False}
    if n1 is None or n2 is None or not (math.isfinite(n1) and math.isfinite(n2)):
        return {**result, "reason": "유한하지 않은 원소가 있다"}
    if n1 == 0:
        return {**result, "reason": "‖g1‖이 0이다"}
    if n2 == 0:
        return {**result, "reason": "‖g2‖가 0이다"}
    relative = float(numpy.linalg.norm(g2 - g1)) / n1
    result["relative_difference"] = relative
    if relative < M6_RELATIVE_FLOOR:
        return {**result, "reason": "상대 차이가 1e-3 미만이라 두 값이 같은 것으로 본다"}
    return {**result, "valid": True, "reason": None}

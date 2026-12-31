"""자식 하나: 모델을 열어 항목 하나를 재고 part 하나를 쓴다.

part를 썼으면 outcome이 무엇이든 종료 코드 0이다. 0이 아닌 코드나 신호는 part를 쓰지 못했거나 쓴 뒤에
무엇이 잘못됐다는 뜻이고 부모가 적는다.
"""

from __future__ import annotations

import os
import time
import traceback
from collections import Counter
from collections.abc import Callable, Mapping
from functools import cached_property
from pathlib import Path

from experiments.p0.spike import records, worlds
from experiments.p0.spike.plan import Child
from experiments.p0.spike.registry import ITEMS
from fcl.contracts.canon import json_bytes
from fcl.contracts.clock import SegmentClock
from fcl.contracts.meter import MeterRecorder

SERVED_W = 8192


def judge(
    measure: Callable[[], Mapping], so_far: Callable[[], Mapping | None] = lambda: None
) -> tuple[str, Mapping | None, dict | None]:
    """재고 (outcome, 값, 까닭)으로 가른다.

    `torch.cuda.OutOfMemoryError`만 oom이고 그때의 값은 `so_far()`(그때까지 잰 것)다. 그 밖의 예외는 글에
    무엇이 있든 error이고 값이 없다.
    """
    import torch

    try:
        value = measure()
        json_bytes(value)  # 파일에 쓸 수 없는 값은 여기서 드러난다
        return "ok", value, None
    except Exception as error:
        traceback.print_exc()
        reason = {"kind": "exception", "name": type(error).__name__, "text": str(error)}
        if isinstance(error, torch.cuda.OutOfMemoryError):
            return "oom", so_far(), reason
        return "error", None, reason


class Context:
    """재는 함수가 받는 것.

    - `child`, `device`, `small`: 무엇을 재는가
    - `worlds`: 고른 문항이 있는 세계들
    - `open(dtype)`: 모델을 연다. 그 뒤에 `backend`와 `meter`를 쓴다. 과제 구간이 열려 있다
    - `so_far`: oom이 났을 때 part에 남길 값. 재는 함수가 채운다
    """

    def __init__(self, folder: Path, run: Mapping, child: Child, model_dir: Path | None):
        self.child, self.device = child, run["arguments"]["device"]
        self.small: bool = run["arguments"]["small"]
        self.so_far: Mapping | None = None
        self.dtype = self.backend = self.meter = None
        self._folder, self._model_dir = folder, model_dir
        self._base = next(m["base"] for m in run["models"] if m["label"] == child.model)
        self._raw = folder / records.RAW / child.model / f"{child.name}.jsonl"
        self._stream = None
        self.rows: list[Mapping] = []

    @cached_property
    def worlds(self) -> list[worlds.World]:
        return worlds.read_worlds(self._folder)

    def open(self, dtype: str):
        from fcl.runtime.backend.loader import open_backend, spec_from_base

        self.dtype = dtype
        clock = SegmentClock(f"{self.child.model}-{self.child.name}".replace(".", "-"))
        self.meter = MeterRecorder(clock, self.rows.append)
        clock.open("task", worlds.TIER)
        self._raw.parent.mkdir(parents=True, exist_ok=True)
        self._stream = open(records.temporary(self._raw), "xb")
        spec = spec_from_base(
            self._base, device=self.device, dtype=dtype, served_w=SERVED_W,
            model_dir=self._model_dir,
        )  # fmt: skip
        self.backend = open_backend(
            spec, self.meter, model_dir=self._model_dir, raw_sink=self._keep_raw
        )
        return self.backend

    def _keep_raw(self, raw: Mapping) -> None:
        asked = self.meter.context.item_or_piece_id
        self._stream.write(json_bytes({**raw, "item_or_piece_id": asked}) + b"\n")

    def close(self) -> None:
        """원시 기록을 제자리로 옮긴다."""
        if self._stream is not None:
            self._stream.close()
            records.publish(records.temporary(self._raw), self._raw)
            self._stream = None

    def about(self) -> dict:
        """part에 적는, 연 모델과 부른 것의 사실. 열지 못했으면 출처가 null이다."""
        calls = [row for row in self.rows if row["row_type"] == "call"]
        read = self.__dict__.get("worlds")  # 읽은 적이 있을 때만
        return {
            "weights_origin": None if self.backend is None else self.backend.weights_origin,
            "dtype": self.dtype,
            "world_hashes": read and {str(world.seed): world.world_hash for world in read},
            "calls": {
                "by_kind": dict(Counter(row["call_kind"] for row in calls)),
                "tokens_in": sum(row["tokens_in_logical"] for row in calls),
                "tokens_out": sum(row["tokens_out"] for row in calls),
            },
        }


def measure_child(folder: Path, label: str, name: str, model_dir: Path | None) -> int:
    run, child = records.read_json(folder / records.RUN_FILE), Child.from_name(label, name)
    context = Context(folder, run, child, model_dir)
    started = time.monotonic()

    def measure() -> Mapping:
        try:
            return ITEMS[child.item].measure(context)
        finally:
            context.close()

    outcome, value, reason = judge(measure, lambda: context.so_far)
    part = records.make_part(
        run, label, name, outcome=outcome, reason=reason, value=value,
        elapsed_s=time.monotonic() - started,
        omp_num_threads=os.environ.get("OMP_NUM_THREADS"), **context.about(),
    )  # fmt: skip
    records.write_json(records.part_path(folder, label, name), part)
    print(f"{label} {name}: {outcome}", flush=True)
    return 0

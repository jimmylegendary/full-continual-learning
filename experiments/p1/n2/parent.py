"""항목마다 새 프로세스를 띄우고, 앞뒤의 상태를 적고, 결과를 모은다. 모델을 올리지 않는다.

`<out>/run.json`(실행의 종류), `items/<key>.json`(끝난 항목), `logs/<key>.log`(자식의 표준 오류),
`n2.json`과 `tables.md`를 쓴다. `items/`에 결과가 있는 항목은 다시 돌지 않는다(OOM과 오류도
결과다). 다시 재려면 그 파일을 사람이 옮긴다.

문서가 비워 둔 것과 여기서 정한 것:

- 「다른 프로세스가 GPU를 쓰고 있다」는 측정 앞이나 뒤에 compute 프로세스가 있거나, 측정 중에
  자기 모델 프로세스 수보다 많을 때다(컨테이너에서 pid가 어긋나도 세는 수는 같다). nvidia-smi로
  볼 수 없으면 확인하지 못한 것이라 버린 것으로 적는다. CPU에서는 보지 않는다.
- 48GB 급의 재측정(`previous`)은 앞 결과에서 OOM인 M6 행만 고른다. 같은 attention 구현으로
  돈다. 환경과 준비(M1, M2)는 재측정이 아니라서 고른 행이 있을 때만 함께 잰다. 고른 행이 없으면
  아무것도 돌지 않는다.
- M2~M5의 처리에 쓰는 attention은 SPK-1과 같은 eager다. M6의 1차 근사는 라이브러리의 기본
  구현으로, 2차 미분은 M6의 첫 시도(probe)가 고른 구현으로 잰다. gradient를 견줄 때는 2차
  미분의 구현을 두 방식에 함께 쓴다.
- GPU에서는 항목마다 측정 중에 본 nvidia-smi 프로세스 사용량 합의 최댓값(GiB)을 항목과 메모리
  칸의 `gpu_smi_gib`에 적는다. 한 번도 보지 못했으면 None이다. M5의 행은 모두 돌던 구간의
  값을 따로 갖는다.
- GPU의 이름은 자식이 알린다. 알리지 못하면 부모가 nvidia-smi에서 읽는다.
- 자식이 실제 가중치가 아니라고 한 까닭(`real_weights_reason`)은 항목의 요약에도 옮긴다.
- 보이는 vCPU·RAM과 cgroup의 한도는 `n2.json`의 `machine`에 적는다(`common.machine`). thread 수와 M5의
  p의 상한은 그 `used`에서 정한다. 상한보다 큰 p의 M5 항목은 만들지 않는다.
"""

from __future__ import annotations

import json
import os
import queue
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path

from experiments.p1.n2 import tables
from experiments.p1.n2.common import (
    CLIP_NORM,
    DTYPES,
    FULL,
    GIB,
    ITEMS,
    LENGTHS,
    M5_QUESTIONS,
    M5_WRITE_STEPS,
    M6_ANSWER_TOKENS,
    M6_GENERAL_TOKENS,
    M6_INNER_STEP,
    M6_KL_WEIGHT,
    M6_METHODS,
    M6_OUTER_LR,
    M6_PIECES,
    M6_QUESTION_TOKENS,
    M6_WRITE_STEPS,
    PIECE_TOKENS,
    QUESTION_BATCHES,
    QUESTION_TOKENS,
    SCHEMA_VERSION,
    SEED,
    WARMUP,
    WRITE_ETA,
    Repeats,
    choose_procs,
    counts_as_evidence,
    scrub,
    threads_for,
    window_throughput,
)
from experiments.p1.spk1.common import codehash, ids
from experiments.p1.spk1.common.shard import check_output_root
from fcl.runtime.facts import host_state, utc_now

CHILD = [sys.executable, "-m", "experiments.p1.n2.child"]
READY_TIMEOUT = 900.0
ITEM_TIMEOUT = 7200.0
STOP_SECONDS = 5.0
UNKNOWN_GPU = "이름을 읽지 못한 GPU"
SAMPLE_SECONDS = 2.0
SETTLE_TRIES = 3
BANNER = "이 측정은 SPK-1 단계 2의 OL-1 측정을 대신하지 않는다."
REHEARSAL_BANNER = (
    "리허설: 무작위 초기화 소형 모델, CPU, 줄인 반복. 시간과 메모리는 어떤 어림의 근거도 아니다."
)
ITEMS_DIR, LOGS_DIR = "items", "logs"
RESULT_NAME, TABLES_NAME, HEADER_NAME = "n2.json", "tables.md", "run.json"
# 일감의 종류 -> 실패한 항목이 남기는 행의 이름
FAILURE_MEASURE = {
    "m2": "m2",
    "m3": "m3",
    "m4": "m4",
    "m5": "m5",
    "m6probe": "m6.probe",
    "m6cmp": "m6.compare",
    "m6": "m6.throughput",
}
_KINDS = ("m1", "m2", "m3", "m4", "m5", "m6probe", "m6cmp", "m6")


@dataclass
class Context:
    out: Path
    device: str  # cpu, cuda
    rehearsal: bool
    repeats: Repeats
    base_dirs: Mapping[str, str]
    vcpu: int
    run_id: str | None = None
    probes: dict[str, str] = field(default_factory=dict)  # 기반 -> 2차 미분의 구현


# --- 무엇을 돌리나 ------------------------------------------------------------------------


def item(kind, base=None, dtype="fp32", p=None, pieces=None, method=None, attention=None) -> dict:
    if attention is None and kind in ("m2", "m3", "m4", "m5"):
        attention = "eager"
    if kind == "m6probe" or method == "first":
        attention = attention or "default"
    parts = [kind, base]
    parts += [dtype] if kind in ("m3", "m4") else []
    parts += [] if p is None else [f"p{p}"]
    parts += [] if pieces is None else [f"e{pieces}"]
    parts += [] if method is None else [method]
    return {
        "key": "_".join(part for part in parts if part),
        "kind": kind,
        "base": base,
        "dtype": dtype,
        "p": p,
        "pieces": pieces,
        "method": method,
        "attention": attention,
    }


def plan_items(
    bases, chosen, repeats: Repeats, previous: Mapping | None = None, vcpu: int | None = None
) -> list[dict]:
    """돌 항목. `previous`는 24GB 급의 n2.json이다(48GB 급의 재측정). `vcpu`를 주면 그보다 큰 p의
    M5 항목은 만들지 않는다."""
    chosen = [name for name in ITEMS if name in chosen]
    if previous is not None:
        again = [
            row
            for row in previous["rows"]
            if "m6" in chosen
            and row["measure"] in ("m6.compare", "m6.throughput")
            and row["status"] == "oom"
            and row["base"] in bases
        ]
        if not again:
            return []
        found = [item("m1")] if "m1" in chosen else []
        if "m2" in chosen:
            found += [item("m2", base) for base in bases if any(r["base"] == base for r in again)]
        return found + [
            item(
                "m6cmp" if row["measure"] == "m6.compare" else "m6",
                row["base"],
                pieces=row["pieces"],
                method=row.get("method"),
                attention=row["attention_request"],
            )
            for row in again
        ]
    found = [item("m1")] if "m1" in chosen else []
    found += [item("m2", base) for base in bases if "m2" in chosen]
    for kind in ("m3", "m4"):
        if kind in chosen:
            found += [item(kind, base, dtype=dtype) for base in bases for dtype in DTYPES]
    if "m5" in chosen:
        procs = [p for p in repeats.procs if vcpu is None or p <= vcpu]
        found += [item("m5", base, p=p) for base in bases for p in procs]
    if "m6" in chosen:
        found += [item("m6probe", base) for base in bases]
        found += [item("m6cmp", base, pieces=n) for base in bases for n in M6_PIECES]
        found += [
            item("m6", base, pieces=n, method=method)
            for base in bases
            for method in M6_METHODS
            for n in M6_PIECES
        ]
    return found


def _order(record: Mapping) -> tuple:
    return (
        _KINDS.index(record["kind"]),
        list(ids.BASES).index(record["base"]) if record["base"] in ids.BASES else -1,
        DTYPES.index(record["dtype"]),
        record["p"] or 0,
        M6_METHODS.index(record["method"]) if record["method"] else 0,
        -(record["pieces"] or 0),
    )


# --- 관찰 ---------------------------------------------------------------------------------


def _smi(*query: str) -> list[list[str]] | None:
    try:
        done = subprocess.run(
            ["nvidia-smi", *query, "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode:
        return None
    return [[part.strip() for part in line.split(",")] for line in done.stdout.split("\n") if line]


def _number(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


def gpu_apps() -> list[float] | None:
    """compute 프로세스마다의 GPU 메모리(MiB). 볼 수 없으면 None."""
    rows = _smi("--query-compute-apps=pid,used_memory")
    if rows is None:
        return None
    return [_number(row[-1]) or 0.0 for row in rows]


def smi_peak_gib(samples) -> float | None:
    """표본에서 본 compute 프로세스 메모리 합의 최댓값(GiB). 한 번도 보지 못했으면 None."""
    peak = max((sum(one["apps"]) for one in samples if one["apps"]), default=0.0)
    return peak / 1024 if peak > 0 else None


def gpu_name() -> str:
    """자식이 GPU의 이름을 알리지 못했을 때 부모가 읽는다."""
    rows = _smi("--query-gpu=name")
    return rows[0][0] if rows and rows[0][0] else UNKNOWN_GPU


def gpu_state() -> dict | None:
    rows = _smi("--query-gpu=clocks.sm,temperature.gpu,utilization.gpu")
    if not rows:
        return None
    clock, temperature, utilization = (_number(value) for value in rows[0])
    return {"clock_mhz": clock, "temperature_c": temperature, "utilization_percent": utilization}


def settled_apps(device: str) -> list[float] | None:
    """앞 프로세스가 GPU를 놓을 시간을 조금 준다."""
    if device != "cuda":
        return []
    for attempt in range(SETTLE_TRIES):
        apps = gpu_apps()
        if not apps:
            return apps
        if attempt + 1 < SETTLE_TRIES:
            time.sleep(2)
    return apps


def observe(device: str) -> dict:
    return {
        "at": utc_now(),
        "host": host_state(),
        "gpu": gpu_state() if device == "cuda" else None,
    }


def cpu_times() -> tuple[float, float] | None:
    """(바쁜 시간, 전체 시간)."""
    try:
        with open("/proc/stat", encoding="ascii") as stream:
            values = [float(value) for value in stream.readline().split()[1:9]]
    except (OSError, ValueError):
        return None
    return sum(values) - values[3] - values[4], sum(values)


def sample(device: str) -> dict:
    cuda = device == "cuda"
    return {
        "time": time.monotonic(),
        "cpu": cpu_times(),
        "apps": gpu_apps() if cuda else None,
        "gpu": gpu_state() if cuda else None,
    }


class Sampler:
    def __init__(self, device: str, seconds: float | None = None) -> None:
        self.device, self.seconds = device, seconds or SAMPLE_SECONDS
        self.samples: list[dict] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        while not self._stop.wait(self.seconds):
            self.samples.append(sample(self.device))

    def __enter__(self):
        self.samples.append(sample(self.device))
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._stop.set()
        self._thread.join()
        self.samples.append(sample(self.device))


def contamination(device: str, before, samples, after, processes: int) -> str | None:
    """이 측정을 버리는 까닭. 버리지 않으면 None."""
    if device != "cuda":
        return None
    if before is None or after is None or any(one is None for one in samples):
        return "nvidia-smi로 다른 프로세스를 확인하지 못했다"
    if before:
        return "측정 전에 GPU를 쓰는 다른 프로세스가 있었다"
    if any(len(one) > processes for one in samples):
        return "측정 중에 GPU를 쓰는 다른 프로세스가 있었다"
    if after:
        return "측정 뒤에 GPU를 쓰는 다른 프로세스가 남아 있었다"
    return None


# --- 프로세스 -----------------------------------------------------------------------------


def environment(threads: int) -> dict[str, str]:
    return {
        **os.environ,
        "PYTHONHASHSEED": "0",
        "CUBLAS_WORKSPACE_CONFIG": ":4096:8",
        "OMP_NUM_THREADS": str(threads),
        "MKL_NUM_THREADS": str(threads),
        "TOKENIZERS_PARALLELISM": "false",
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def _spawn(threads: int, log):
    return subprocess.Popen(
        CHILD,
        cwd=codehash.REPO_ROOT,
        env=environment(threads),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=log,
        text=True,
        encoding="utf-8",
    )


def _stop(children) -> None:
    """자기가 띄운 프로세스만 끝낸다."""
    for child in children:
        if child.poll() is None:
            child.terminate()
    deadline = time.monotonic() + STOP_SECONDS
    for child in children:
        try:
            child.wait(max(0.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def _job(context: Context, one: Mapping, threads: int) -> str:
    base = one["base"]
    return (
        json.dumps(
            {
                **one,
                "base_dir": None if base is None else str(context.base_dirs[base]),
                "device": context.device,
                "threads": threads,
                "repeats": asdict(context.repeats),
                "parent": os.getpid(),
            }
        )
        + "\n"
    )


def _ending(code: int, log: Path) -> str:
    text = f"자식 프로세스가 결과 없이 종료 코드 {code}로 끝났다"
    if code == -signal.SIGKILL:
        text += "(SIGKILL. 메모리 부족일 수 있다)"
    try:
        tail = log.read_text(encoding="utf-8", errors="replace").strip().split("\n")[-3:]
    except OSError:
        tail = []
    return scrub(" ".join([text, *tail]))


def _failure(reason: str, status: str = "error") -> dict:
    return {"status": status, "error": reason, "rows": [], "data": {}}


def _with_smi(result: Mapping, peak: float | None) -> dict:
    """nvidia-smi의 프로세스 사용량을 항목과 그 메모리 칸에 적는다."""

    def noted(holder: Mapping) -> dict:
        if not holder.get("memory"):
            return dict(holder)
        return {**holder, "memory": {**holder["memory"], "gpu_smi_gib": peak}}

    rows = [noted(row) for row in result["rows"]]
    return {**result, "rows": rows, "data": noted(result["data"]), "gpu_smi_gib": peak}


def run_single(context: Context, one: Mapping, threads: int, log: Path) -> dict:
    before_apps = settled_apps(context.device)
    before = observe(context.device)
    timed_out = False
    with log.open("w", encoding="utf-8") as stream, Sampler(context.device) as sampler:
        child = _spawn(threads, stream)
        try:
            try:
                out, _ = child.communicate(_job(context, one, threads), timeout=ITEM_TIMEOUT)
            except subprocess.TimeoutExpired:
                timed_out = True
                child.kill()
                out, _ = child.communicate()
        finally:
            _stop([child])
    after = observe(context.device)
    after_apps = settled_apps(context.device)
    lines = [line for line in out.split("\n") if line.strip()]
    try:
        result = json.loads(lines[-1])
    except (IndexError, ValueError):
        result = _failure(_ending(child.returncode, log))
    if timed_out:
        result = _failure(f"{ITEM_TIMEOUT:.0f}초 안에 끝나지 않았다")
    reason = contamination(
        context.device, before_apps, [s["apps"] for s in sampler.samples], after_apps, 1
    )
    result = _with_smi(result, smi_peak_gib(sampler.samples))
    return {**result, "before": before, "after": after, "discard_reason": reason}


class _Workers:
    """M5의 p개 프로세스. 준비 장벽, 함께 시작, 결과."""

    def __init__(self, context: Context, one: Mapping, threads: int, logs: Path) -> None:
        self.p, self.logs = one["p"], logs
        self.children, self.lines = [], queue.Queue()
        self.context, self.one, self.threads = context, one, threads

    def __enter__(self):
        for index in range(self.p):
            path = self.logs / f"{self.one['key']}_w{index}.log"
            with path.open("w", encoding="utf-8") as stream:
                child = _spawn(self.threads, stream)
            self.children.append(child)
            try:
                child.stdin.write(_job(self.context, {**self.one, "worker": index}, self.threads))
                child.stdin.flush()
            except BrokenPipeError:
                pass  # 죽었다. 장벽이 본다.
            threading.Thread(target=self._read, args=(index, child), daemon=True).start()
        return self

    def __exit__(self, *exc) -> None:
        _stop(self.children)

    def _read(self, index: int, child) -> None:
        for line in child.stdout:
            self.lines.put((index, line))
        self.lines.put((index, None))

    def dead(self, index: int) -> str:
        child = self.children[index]
        try:
            code = child.wait(STOP_SECONDS)
        except subprocess.TimeoutExpired:
            code = None
        return _ending(code, self.logs / f"{self.one['key']}_w{index}.log")

    def next(self, deadline: float, watch) -> tuple[int, dict | None] | str:
        """(일꾼, 메시지. 출력이 닫히면 None)나 실패한 까닭. `watch`는 기다리는 동안 부른다."""
        while True:
            try:
                index, line = self.lines.get(timeout=0.1)
            except queue.Empty:
                watch()
                if time.monotonic() > deadline:
                    return "준비나 일이 시간 안에 끝나지 않았다"
                continue
            if line is None:
                return index, None
            try:
                return index, json.loads(line)
            except ValueError:
                return f"일꾼 {index}의 출력을 읽지 못했다"


def _failed_worker(message: Mapping) -> dict:
    """실패를 알린 일꾼의 결과. 자식이 적은 값(GPU의 이름, 실제 가중치인가, 메모리)은 남긴다."""
    failed = _failure(message.get("error") or "일꾼이 일을 마치지 못했다", message["status"])
    return {**failed, "data": dict(message.get("data") or {})}


def run_parallel(context: Context, one: Mapping, threads: int, logs: Path) -> dict:
    """M5 하나(p개의 프로세스)."""
    p = one["p"]
    before_apps = settled_apps(context.device)
    before = observe(context.device)
    samples, last = [], [0.0]

    def watch(every: float) -> None:
        if time.monotonic() - last[0] >= every:
            last[0] = time.monotonic()
            samples.append(sample(context.device))

    finished: dict[int, dict] = {}
    failure = None
    go = None
    with _Workers(context, one, threads, logs) as workers:
        ready: set[int] = set()
        deadline = time.monotonic() + READY_TIMEOUT
        while failure is None and len(ready) < p:
            got = workers.next(deadline, lambda: watch(SAMPLE_SECONDS))
            if isinstance(got, str):
                failure = _failure(f"준비 전에 {got}")
            elif got[1] is None:
                failure = _failure(f"준비 전에 {workers.dead(got[0])}")
            elif got[1].get("ready"):
                ready.add(got[0])
            else:
                failure = _failed_worker(got[1])
        if failure is None:
            go = time.monotonic()
            watch(0)
            for child in workers.children:
                try:
                    child.stdin.write("go\n")
                    child.stdin.flush()
                except BrokenPipeError:
                    pass  # 죽었다. 아래에서 본다.
            deadline = go + ITEM_TIMEOUT
        while failure is None and len(finished) < p:
            got = workers.next(deadline, lambda: watch(0.5))
            if isinstance(got, str):
                failure = _failure(got)
                continue
            index, message = got
            if message is None:
                if index not in finished:  # 결과를 낸 뒤의 닫힘은 실패가 아니다
                    failure = _failure(workers.dead(index))
            elif message["status"] != "ok":
                failure = _failed_worker(message)
            else:
                finished[index] = message
        watch(0)
    after = observe(context.device)
    after_apps = settled_apps(context.device)
    reason = contamination(
        context.device, before_apps, [s["apps"] for s in samples], after_apps, p
    )
    extra = {"before": before, "after": after, "discard_reason": reason}
    peak = smi_peak_gib(samples)
    if failure is not None:
        return {**_with_smi(failure, peak), **extra}
    combined = _combine(context, one, finished, samples, go, threads)
    # M5의 메모리 칸은 일꾼 하나의 값이라 프로세스 모두의 합은 항목에만 적는다
    return {**combined, "gpu_smi_gib": peak, **extra}


def _combine(context, one, finished, samples, go, threads) -> dict:
    workers = [finished[i] for i in range(one["p"])]
    data = workers[0]["data"]
    spans = [w["data"]["spans"] for w in workers]
    low, high = max(s[0][0] for s in spans), min(s[-1][1] for s in spans)
    inside = [s for s in samples if low <= s["time"] <= high]
    cpu = None
    if len(inside) >= 2 and inside[0]["cpu"] and inside[-1]["cpu"]:
        busy = inside[-1]["cpu"][0] - inside[0]["cpu"][0]
        total = inside[-1]["cpu"][1] - inside[0]["cpu"][1]
        cpu = None if total <= 0 else 100 * busy / total
    utilization = [
        s["gpu"]["utilization_percent"]
        for s in inside
        if s["gpu"] and s["gpu"]["utilization_percent"] is not None
    ]
    reserved = [w["data"]["memory"] for w in workers]
    row = {
        "measure": "m5",
        "p": one["p"],
        "seconds": None,
        "repeats": context.repeats.units,
        "reduced": context.repeats.units < FULL.units,
        "attention": data.get("attention"),
        "threads": threads,
        **window_throughput(spans),
        "gpu_reserved_gib": None if None in reserved else sum(
            m["peak_reserved_gib"] for m in reserved
        ),
        "gpu_smi_gib": smi_peak_gib(inside),
        "gpu_utilization_percent": sum(utilization) / len(utilization) if utilization else None,
        "cpu_utilization_percent": cpu,
        "ram_gib": sum(w["data"]["rss_gib"] for w in workers),
        "go": go,
        "spans": spans,
    }
    row["seconds"] = row.pop("unit_seconds")
    return {
        "status": "ok",
        "error": None,
        "rows": [row],
        "data": {**data, "spans": None, "workers": one["p"]},
    }


# --- 결과의 묶음 --------------------------------------------------------------------------


def _revision(base: str | None) -> str | None:
    if base is None:
        return None
    return ids.BASES[base].revision if base in ids.BASES else ids.TINY_MODEL_REVISION


def rows_of(record: Mapping, rehearsal: bool, repeats: Repeats, run_id: str | None) -> list[dict]:
    """항목의 행에 기반, 장치, 반복·버림·근거의 표시를 붙인다. 실패한 항목은 오류의 행을 낸다."""
    rows = list(record["rows"])
    if record["status"] != "ok" and record["kind"] in FAILURE_MEASURE:
        rows.append(
            {
                "measure": FAILURE_MEASURE[record["kind"]],
                "status": record["status"],
                "error": record["error"],
                "seconds": None,
                "reduced": repeats != FULL,
            }
        )
    data = record["data"]
    device = record["device"]
    discarded = record["discard_reason"] is not None
    found = []
    for row in rows:
        full = {
            "item": row["measure"],
            "base": record["base"],
            "revision": _revision(record["base"]),
            "dtype": record["dtype"],
            "batch": 1,
            "p": record["p"],
            "pieces": record["pieces"],
            "method": record["method"],
            "attention": data.get("attention") or record["attention"],
            "attention_request": record["attention"],
            "device": device,
            "device_name": data.get("device_name") if device == "cuda" else "cpu",
            "status": "ok",
            "error": None,
            "seconds": None,
            "reduced": repeats != FULL,
            "discarded": discarded,
            "discard_reason": record["discard_reason"],
            "run_id": run_id,
            **row,
        }
        full["counts_as_evidence"] = full["status"] in ("ok", "oom") and counts_as_evidence(
            real_weights=bool(data.get("real_weights")),
            gpu=device == "cuda",
            reduced=full["reduced"],
            discarded=discarded,
        )
        found.append(full)
    return found


def m5_choice(rows) -> dict:
    """기반마다 고른 p. 버린 것과 「불가」는 후보가 아니다."""
    found: dict[str, dict] = {}
    for row in rows:
        if row["measure"] == "m5":
            value = None
            if row["status"] == "ok" and not row["discarded"]:
                value = row.get("units_per_minute")
            found.setdefault(row["base"], {})[row["p"]] = value
    return {base: choose_procs(values) for base, values in found.items()}


def assemble(header: Mapping, records: list[dict], repeats: Repeats) -> dict:
    records = sorted(records, key=_order)
    rehearsal = header["rehearsal"]
    rows, environment_block, inputs, items = [], None, {}, []
    for record in records:
        if record["kind"] == "m1":
            environment_block = {
                **record["data"].get("environment", {}),
                "status": record["status"],
                "error": record["error"],
                "discarded": record["discard_reason"] is not None,
                "discard_reason": record["discard_reason"],
                "run_id": record["run_id"],
            }
        rows += rows_of(record, rehearsal, repeats, record["run_id"])
        if record["base"] and record["data"].get("input_sha256"):
            inputs.setdefault(record["base"], record["data"]["input_sha256"])
        summary = {
            key: record[key]
            for key in (
                "key",
                "kind",
                "base",
                "status",
                "error",
                "discard_reason",
                "before",
                "after",
                "threads",
                "run_id",
            )
        } | {
            "memory": record["data"].get("memory"),
            "gpu_smi_gib": record.get("gpu_smi_gib"),
        }
        if reason := record["data"].get("real_weights_reason"):
            summary["real_weights_reason"] = reason
        items.append(summary)
    return {
        "schema_version": SCHEMA_VERSION,
        "description": REHEARSAL_BANNER if rehearsal else BANNER,
        "note": BANNER,
        "written_at": utc_now(),
        "rehearsal": rehearsal,
        "gpu_class": header["gpu_class"],
        "run_id": header["run_id"],
        "counts_as_evidence": not rehearsal and any(row["counts_as_evidence"] for row in rows),
        "settings": settings(repeats),
        "environment": environment_block,
        "input_sha256": inputs,
        "items": items,
        "rows": rows,
        "m5_choice": m5_choice(rows),
        "previous": header.get("previous"),
        "machine": header.get("machine"),
    }


def settings(repeats: Repeats) -> dict:
    return {
        "seed": SEED,
        "warmup": WARMUP,
        "call_repeats": repeats.call,
        "bundle_repeats": repeats.bundle,
        "lengths": list(LENGTHS),
        "question_batches": list(QUESTION_BATCHES),
        "question_tokens": QUESTION_TOKENS,
        "piece_tokens": PIECE_TOKENS,
        "write_eta": WRITE_ETA,
        "norm_clip": CLIP_NORM,
        "m5": {
            "procs": list(repeats.procs),
            "units": repeats.units,
            "write_steps": M5_WRITE_STEPS,
            "questions": M5_QUESTIONS,
            "reduced_note": None
            if repeats.procs == FULL.procs
            else "p를 1과 2로만 돌았다(줄였다)",
        },
        "m6": {
            "pieces": list(M6_PIECES),
            "write_steps": M6_WRITE_STEPS,
            "question_tokens": M6_QUESTION_TOKENS,
            "answer_tokens": M6_ANSWER_TOKENS,
            "general_tokens": M6_GENERAL_TOKENS,
            "inner_step_size": M6_INNER_STEP,
            "kl_weight": M6_KL_WEIGHT,
            "outer_learning_rate": M6_OUTER_LR,
            "outer_steps": repeats.outer,
        },
    }


# --- 실행 ---------------------------------------------------------------------------------


def write_atomic(path: Path, text: str) -> None:
    part = path.with_name(path.name + ".part")
    part.write_text(text, encoding="utf-8")
    os.replace(part, path)


def _write_json(path: Path, value) -> None:
    write_atomic(path, json.dumps(value, ensure_ascii=False, indent=1, allow_nan=False) + "\n")


def open_out(out: str | os.PathLike, header: Mapping) -> Path:
    """결과 폴더. 다른 종류의 실행 결과가 있는 폴더는 거부한다."""
    folder = check_output_root(out)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / HEADER_NAME
    if path.exists():
        known = json.loads(path.read_bytes())
        for key in ("rehearsal", "gpu_class", "previous"):
            if known[key] != header[key]:
                raise ValueError(f"the output folder holds a run with another {key}")
    else:
        _write_json(path, header)
    (folder / ITEMS_DIR).mkdir(exist_ok=True)
    (folder / LOGS_DIR).mkdir(exist_ok=True)
    return folder


def save_outputs(context: Context, header: Mapping) -> dict:
    records = [json.loads(p.read_bytes()) for p in (context.out / ITEMS_DIR).glob("*.json")]
    document = assemble(header, records, context.repeats)
    _write_json(context.out / RESULT_NAME, document)
    write_atomic(context.out / TABLES_NAME, tables.render(document))
    return document


def run_item(context: Context, one: Mapping) -> dict:
    if one["attention"] is None:
        one = {**one, "attention": context.probes.get(one["base"], "default")}
    p = one["p"] or 1
    threads = threads_for(p, context.vcpu, context.rehearsal)
    logs = context.out / LOGS_DIR
    if one["kind"] == "m5":
        result = run_parallel(context, one, threads, logs)
    else:
        result = run_single(context, one, threads, logs / f"{one['key']}.log")
    if context.device == "cuda" and not result["data"].get("device_name"):
        result = {**result, "data": {**result["data"], "device_name": gpu_name()}}
    return {
        **one,
        **result,
        "device": context.device,
        "threads": threads,
        "run_id": context.run_id,
    }


def print_plan(items: list[dict], repeats: Repeats, skipped: int) -> None:
    print(f"돌릴 항목 {len(items) - skipped}개(끝난 항목 {skipped}개는 건너뛴다)")
    for one in items:
        print(f"  {one['key']}")
    print(
        f"반복: 준비 {WARMUP}, 호출 {repeats.call}, 묶음 {repeats.bundle}, "
        f"M5 단위 {repeats.units}와 p {list(repeats.procs)}, M6 바깥 step {repeats.outer}"
        + ("" if repeats == FULL else " (줄였다)")
    )


def run(context: Context, header: Mapping, items: list[dict]) -> int:
    folder = context.out / ITEMS_DIR
    print_plan(items, context.repeats, sum((folder / f"{i['key']}.json").exists() for i in items))
    errors = False
    for one in items:
        path = folder / f"{one['key']}.json"
        if path.exists():
            record = json.loads(path.read_bytes())
            print(f"건너뜀: {one['key']}(끝남)", flush=True)
        else:
            record = run_item(context, one)
            _write_json(path, record)
            print(f"{one['key']}: {record['status']}", flush=True)
            save_outputs(context, header)
        errors |= record["status"] == "error"
        if record["kind"] == "m6probe":
            chosen = [r["chosen"] for r in record["rows"] if r["measure"] == "m6.probe"]
            context.probes[record["base"]] = chosen[0] if chosen else "default"
    document = save_outputs(context, header)
    print(f"{RESULT_NAME}, {TABLES_NAME}를 썼다. 근거: {document['counts_as_evidence']}")
    return 1 if errors else 0

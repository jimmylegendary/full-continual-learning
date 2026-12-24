"""GPU에서만 생기는 칸을 가짜 nvidia-smi와 가짜 자식으로 시험한다. 측정이 아니다.

가짜 nvidia-smi는 살아 있는 자식의 표지만 compute 프로세스로 세고(메모리는 표지에 적힌 값),
센 것을 표지로 남긴다. 가짜 자식은 자기가 세어진 것을 보고 끝나므로 표본을 놓치지 않는다.
성공하는 병렬 항목의 일꾼은 둘이 함께 세어진 표본이 둘 더 쌓인 뒤에 끝난다.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest
import torch
import transformers

from experiments.p1.n2 import child, common, parent
from tests.p1.test_n2_weights import registered_folder

SMI = """#!/bin/sh
case "$1" in
 --query-compute-apps*)
   n=0
   for f in {folder}/alive.*; do
     [ -e "$f" ] || continue
     pid=${{f##*.}}
     kill -0 "$pid" 2>/dev/null || continue
     echo "$pid, $(cat "$f")"
     : > "{folder}/seen.$pid"
     n=$((n+1))
   done
   if [ "$n" -ge 2 ]; then echo x >> "{folder}/together"; fi ;;
 --query-gpu=name) echo "Fake GPU parent" ;;
 *) echo "1500, 50, 80" ;;
esac
"""

# m2와 s360의 m5는 OOM, m3과 m4와 조각 1개의 m6은 성공, 조각 3개의 m6은 결과 없이 죽는다.
# s135의 m5는 일꾼마다 2048 MiB를 쓰고 성공한다.
CHILD = r"""
import glob, json, os, sys, time

folder = sys.argv[1]
job = json.loads(sys.stdin.readline())
kind = job["kind"]
parallel_ok = kind == "m5" and job["base"] == "s135"
limit = time.monotonic() + 60


def wait(done):
    while not done():
        if time.monotonic() > limit:
            sys.exit(3)
        time.sleep(0.02)


def mark(name, text):
    part = f"{folder}/part.{os.getpid()}"
    with open(part, "w") as stream:
        stream.write(text)
    os.replace(part, f"{folder}/{name}.{os.getpid()}")


def samples():
    try:
        with open(f"{folder}/together") as stream:
            return len(stream.read().split())
    except FileNotFoundError:
        return 0


mark("alive", "2048" if parallel_ok else "3072")
wait(lambda: os.path.exists(f"{folder}/seen.{os.getpid()}"))
if parallel_ok:
    print(json.dumps({"ready": True}), flush=True)
    sys.stdin.readline()
    start = time.monotonic()
    mark("started", "")
    wait(lambda: len(glob.glob(f"{folder}/started.*")) >= 2)
    before = samples()
    wait(lambda: samples() >= before + 2)
    worker = {
        "real_weights": True,
        "device_name": "Fake GPU child",
        "attention": "eager",
        "spans": [[start, time.monotonic()]],
        "rss_gib": 1.0,
        "memory": {"peak_allocated_gib": 1.0, "peak_reserved_gib": 1.5, "total_gib": 24.0},
    }
    print(json.dumps({"status": "ok", "error": None, "rows": [], "data": worker}), flush=True)
    sys.exit(0)
if kind == "m6" and job["pieces"] == 3:
    os._exit(7)
memory = {"peak_allocated_gib": 1.0, "peak_reserved_gib": 2.0, "total_gib": 24.0}
data = {"real_weights": True, "device_name": "Fake GPU child", "memory": memory}
row = {"seconds": 0.5, "repeats": 50, "reduced": False}
rows = {
    "m3": [{"measure": "m3.continue", **row}],
    "m4": [{"measure": "m4.write1", **row}, {"measure": "m4.derived", "memory": memory}],
    "m6": [{"measure": "m6.throughput", "pieces": 1, "method": "first", "memory": memory,
            "tokens_per_second": 10.0, **row}],
}
if kind in ("m2", "m5"):
    result = {"status": "oom", "error": "OutOfMemoryError: simulated", "rows": [], "data": data}
else:
    result = {"status": "ok", "error": None, "rows": rows[kind], "data": data}
print(json.dumps(result), flush=True)
"""


def fake_smi(folder: Path, monkeypatch) -> None:
    path = folder / "nvidia-smi"
    path.write_text(SMI.format(folder=folder), encoding="utf-8")
    path.chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")


@pytest.fixture(scope="module")
def measured(tmp_path_factory):
    """가짜 GPU에서의 한 번의 실행. (n2.json, items 폴더)."""
    folder = tmp_path_factory.mktemp("gpu")
    header = {"rehearsal": False, "gpu_class": "24", "run_id": "sim", "previous": None}
    with pytest.MonkeyPatch.context() as patch:
        fake_smi(folder, patch)
        patch.setattr(parent, "CHILD", [sys.executable, "-c", CHILD, str(folder)])
        patch.setattr(parent, "SAMPLE_SECONDS", 0.05)
        out = parent.open_out(tmp_path_factory.mktemp("out") / "n2", header)
        context = parent.Context(
            out=out,
            device="cuda",
            rehearsal=False,
            repeats=common.FULL,
            base_dirs={"s360": "unused"},
            vcpu=8,
            run_id="sim",
        )
        items = [
            parent.item("m2", "s360"),
            parent.item("m3", "s360"),
            parent.item("m4", "s360"),
            parent.item("m5", "s360", p=2),
            parent.item("m6", "s360", pieces=1, method="first"),
            parent.item("m6", "s360", pieces=3, method="second", attention="eager"),
        ]
        assert parent.run(context, header, items) == 1  # 결과 없이 죽은 항목이 있다
    return json.loads((out / "n2.json").read_text(encoding="utf-8")), out / "items"


SINGLE = ("m2_s360", "m3_s360_fp32", "m4_s360_fp32", "m6_s360_e1_first", "m6_s360_e3_second")


def test_every_row_on_a_gpu_names_the_gpu(measured):
    document, _ = measured
    assert {row["device"] for row in document["rows"]} == {"cuda"}
    names = {(row["measure"], row["status"]): row["device_name"] for row in document["rows"]}
    assert names == {
        ("m2", "oom"): "Fake GPU child",
        ("m3.continue", "ok"): "Fake GPU child",
        ("m4.write1", "ok"): "Fake GPU child",
        ("m4.derived", "ok"): "Fake GPU child",
        ("m5", "oom"): "Fake GPU child",
        ("m6.throughput", "ok"): "Fake GPU child",
        # 자식이 결과를 내지 못하면 부모가 nvidia-smi에서 읽는다
        ("m6.throughput", "error"): "Fake GPU parent",
    }


def test_a_failed_parallel_item_keeps_what_its_worker_reported(measured):
    document, _ = measured
    (row,) = [row for row in document["rows"] if row["measure"] == "m5"]
    assert (row["status"], row["discarded"]) == ("oom", False)
    assert row["counts_as_evidence"] is True  # 실제 가중치, GPU, 줄이지 않음, 버리지 않음


def test_a_parallel_item_that_finishes_adds_up_its_two_processes(tmp_path, monkeypatch):
    """성공한 병렬 항목과 OOM인 병렬 항목을 함께 돈다. 일꾼 둘이 2048 MiB씩 쓰면 4.0 GiB다."""
    fake_smi(tmp_path, monkeypatch)
    monkeypatch.setattr(parent, "CHILD", [sys.executable, "-c", CHILD, str(tmp_path)])
    monkeypatch.setattr(parent, "SAMPLE_SECONDS", 0.05)
    header = {"rehearsal": False, "gpu_class": "24", "run_id": "sim", "previous": None}
    out = parent.open_out(tmp_path / "n2", header)
    context = parent.Context(
        out=out,
        device="cuda",
        rehearsal=False,
        repeats=common.FULL,
        base_dirs={"s135": "unused", "s360": "unused"},
        vcpu=8,
        run_id="sim",
    )
    items = [parent.item("m5", "s135", p=2), parent.item("m5", "s360", p=2)]
    assert parent.run(context, header, items) == 0  # OOM도 결과다
    document = json.loads((out / "n2.json").read_text(encoding="utf-8"))
    rows = {row["base"]: row for row in document["rows"] if row["measure"] == "m5"}
    assert (rows["s135"]["status"], rows["s135"]["gpu_smi_gib"]) == ("ok", 4.0)
    assert rows["s135"]["gpu_reserved_gib"] == 3.0  # nvidia-smi의 값이 아니라 torch의 합
    assert rows["s360"]["status"] == "oom"
    found = {one["key"]: one for one in document["items"]}
    assert found["m5_s135_p2"]["gpu_smi_gib"] == 4.0
    record = json.loads((out / "items" / "m5_s135_p2.json").read_text(encoding="utf-8"))
    assert record["gpu_smi_gib"] == 4.0


def test_the_process_usage_of_nvidia_smi_is_kept_for_every_single_item(measured):
    document, folder = measured
    items = {one["key"]: one for one in document["items"]}
    for key in SINGLE:
        record = json.loads((folder / f"{key}.json").read_text(encoding="utf-8"))
        assert record["gpu_smi_gib"] == items[key]["gpu_smi_gib"] == 3.0, key
        if key == "m6_s360_e3_second":  # 결과 없이 죽었다: 메모리 칸이 없다
            assert items[key]["memory"] is None
            continue
        assert record["data"]["memory"]["gpu_smi_gib"] == 3.0, key
        assert items[key]["memory"]["gpu_smi_gib"] == 3.0, key
    blocks = [row["memory"] for row in document["rows"] if "memory" in row]
    assert len(blocks) == 2 and all(block["gpu_smi_gib"] == 3.0 for block in blocks)
    assert items["m5_s360_p2"]["gpu_smi_gib"] in (3.0, 6.0)  # 표본에 든 일꾼의 수에 달렸다


def test_an_unreadable_gpu_name_is_still_named(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))  # nvidia-smi가 없다
    assert parent.gpu_name() == parent.UNKNOWN_GPU
    fake_smi(tmp_path, monkeypatch)
    assert parent.gpu_name() == "Fake GPU parent"


def test_the_usage_is_the_largest_sum_over_the_samples():
    samples = [{"apps": []}, {"apps": [1024.0, 512.0]}, {"apps": [1024.0]}, {"apps": None}]
    assert parent.smi_peak_gib(samples) == 1.5
    assert parent.smi_peak_gib([{"apps": []}, {"apps": [0.0]}]) is None  # 한 번도 보지 못했다


@pytest.mark.parametrize("step", ["load", "preparation"])
def test_an_oom_while_loading_still_says_the_weights_are_real(step, tmp_path, monkeypatch):
    registered_folder(tmp_path, monkeypatch)  # 등록한 여섯 파일이 있어야 실제 가중치다

    def no_memory(*args, **kwargs):
        raise torch.cuda.OutOfMemoryError("simulated")

    monkeypatch.setattr(child.lm, "load_base", no_memory)
    monkeypatch.setattr(transformers.AutoTokenizer, "from_pretrained", no_memory)
    job = {
        "base": "s135",
        "base_dir": str(tmp_path),
        "dtype": "fp32",
        "device": "cpu",
        "threads": torch.get_num_threads(),
    }
    report = child.Report()
    with pytest.raises(torch.cuda.OutOfMemoryError):
        if step == "load":
            child.load(job, report)
        else:
            child.preparation(job, report, None)
    assert report.data["real_weights"] is True
    # 소형 모델의 표지가 있으면 실제 가중치가 아니다
    (tmp_path / child.TINY_CARD).write_text("{}", encoding="utf-8")
    report = child.Report()
    with pytest.raises(torch.cuda.OutOfMemoryError):
        if step == "load":
            child.load(job, report)
        else:
            child.preparation(job, report, None)
    assert report.data["real_weights"] is False

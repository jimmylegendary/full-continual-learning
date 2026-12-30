"""첫 실측의 순수 함수와 근거 표시. 시간 값은 시험하지 않는다(가짜 시계를 쓴다)."""

from __future__ import annotations

import copy
import hashlib

import numpy
import pytest
import torch

from experiments.p1.n2 import common, parent, tables
from experiments.p1.spk1.common import ids
from experiments.p1.spk1.runner import plan
from tests.p1.test_fast_common import tokenizer

# --- 고정 입력 ----------------------------------------------------------------------------


def test_the_inputs_are_seeded_token_ids_without_special_tokens():
    built = tokenizer()
    allowed = common.allowed_ids(built)
    special = set(built.all_special_ids)
    assert special and not special & set(allowed)
    assert set(allowed) | special == set(range(len(built)))
    found = common.fixed_inputs(allowed)
    assert found == common.fixed_inputs(allowed)
    assert {name: len(value) for name, value in found.items()} == common.SLICES
    assert all(set(value) <= set(allowed) for value in found.values())
    whole = numpy.random.Generator(numpy.random.PCG64(0)).choice(
        numpy.asarray(allowed), size=sum(common.SLICES.values())
    )
    assert [t for value in found.values() for t in value] == whole.tolist()
    digest = hashlib.sha256(numpy.asarray(found["pieces"], "<i8").tobytes()).hexdigest()
    assert common.ids_sha256(found["pieces"]) == digest


def test_the_pieces_and_questions_have_the_documented_lengths():
    inputs = common.fixed_inputs(range(3, 100))
    assert [len(p) for p in common.pieces_of(inputs, 3)] == [256] * 3
    assert [len(q) for q in common.questions_of(inputs, 20)] == [120] * 20
    assert common.LENGTHS == (1, 16, 64, 256, 1024)
    assert common.QUESTION_BATCHES == (1, 8, 32)


# --- 시계와 반복 ---------------------------------------------------------------------------


@pytest.mark.parametrize("repeats", [common.FULL.call, common.FULL.bundle])
def test_one_warmup_is_dropped_and_the_clock_is_read_between_syncs(repeats):
    # 준비 실행은 100초, 잰 실행은 30, 1, 2초의 되풀이라 중앙값과 평균이 다르다
    durations = [100.0] + [(30.0, 1.0, 2.0)[i % 3] for i in range(repeats)]
    ticks = iter([t for i, d in enumerate(durations) for t in (1000.0 * i, 1000.0 * i + d)])
    events = []

    def clock():
        events.append("clock")
        return next(ticks)

    found = common.measure(
        lambda argument: events.append(f"run {argument}"),
        repeats,
        setup=lambda: events.append("setup") or len(events),
        sync=lambda: events.append("sync"),
        clock=clock,
    )
    cycles = [events[i : i + 6] for i in range(0, len(events), 6)]
    assert len(cycles) == repeats + 1  # 준비 실행 1번
    for cycle in cycles:
        assert [one.split()[0] for one in cycle] == [
            "setup", "sync", "clock", "run", "sync", "clock",
        ]  # fmt: skip
    assert found["repeats"] == repeats and found["warmup"] == 1
    # 50번이면 30초와 1초가 17번, 2초가 16번이라 작은 것부터 25·26번째가 2초다. 3번이면 1, 2, 30의
    # 가운데가 2초다. 준비 실행의 100초가 섞이면 최대가 100이 된다
    assert (found["seconds"], found["min_seconds"], found["max_seconds"]) == (2.0, 1.0, 30.0)


def test_the_gpu_is_synchronised_and_the_cpu_is_not(monkeypatch):
    called = []
    monkeypatch.setattr(torch.cuda, "synchronize", lambda: called.append(1))
    common.sync_for("cpu")()
    assert not called
    common.measure(lambda: None, 2, sync=common.sync_for("cuda"), clock=lambda: 0.0)
    assert len(called) == 2 * (1 + 2)  # 실행마다 시계 앞뒤


# --- 계산 ----------------------------------------------------------------------------------


def test_the_line_fit_recovers_the_fixed_and_per_token_cost():
    found = common.fit_line(common.LENGTHS, [3 + 0.02 * n for n in common.LENGTHS])
    assert found["t_l"] == pytest.approx(3, abs=1e-9)
    assert found["t_tok"] == pytest.approx(0.02, abs=1e-12)
    assert found["max_residual"] == pytest.approx(0, abs=1e-9)
    bent = common.fit_line([0, 1, 2], [0.0, 2.0, 1.0])
    assert bent["max_residual"] == pytest.approx(1.0)


@pytest.mark.parametrize(
    ("values", "chosen"),
    [
        ((10, 18, 30, 31, 29), 4),
        ((10, 18, 30, 33, 29), 8),
        ((10, 18, 30, None, 29), 4),
        ((95, 100, None, None, None), 1),  # 정확히 95%도 5% 안이다
        ((94, 100, None, None, None), 2),
        ((None, None, None, None, None), None),
    ],
)
def test_the_smallest_process_count_within_five_percent_is_chosen(values, chosen):
    assert common.choose_procs(dict(zip((1, 2, 4, 8, 12), values))) == chosen


def test_a_process_that_was_not_possible_or_discarded_is_not_chosen():
    row = {"measure": "m5", "base": "s135", "status": "ok", "discarded": False}
    rows = [
        {**row, "p": 1, "units_per_minute": 10.0},
        {**row, "p": 2, "units_per_minute": 50.0, "status": "oom"},
        {**row, "p": 4, "units_per_minute": 90.0, "discarded": True},
    ]
    assert parent.m5_choice(rows) == {"s135": 1}


def test_the_thread_rule_and_the_rehearsal_limit():
    assert [common.threads_for(p, 8, False) for p in (1, 2, 4, 8, 12)] == [8, 4, 2, 1, 1]
    for p in common.REHEARSAL.procs:
        assert p * common.threads_for(p, 64, True) <= 2
    assert common.REHEARSAL.procs == (1, 2)


# --- 기계의 크기: 보이는 값과 cgroup의 한도 ----------------------------------------------------

RAM = 269509197824  # 251 GiB
UNREAD = "한도를 읽지 못함"
EVERY = {1: 48, 2: 24, 4: 12, 8: 6, 12: 4}  # 48 core에서 p -> thread 수
MACHINES = {
    # 이름 -> (cpu.max, memory.max, vCPU의 기록, RAM의 기록, p -> thread 수)
    "한도 있음": (
        "1100000 100000\n",
        "60129542144\n",  # 56 GiB
        {"visible": 48, "limit": 11.0, "used": 11, "note": None},
        {"visible": RAM, "limit": 60129542144, "used": 60129542144, "note": None},
        {1: 11, 2: 5, 4: 2, 8: 1},
    ),
    "max": (
        "max 100000\n",
        "max\n",
        {"visible": 48, "limit": None, "used": 48, "note": UNREAD},
        {"visible": RAM, "limit": None, "used": RAM, "note": UNREAD},
        EVERY,
    ),
    "파일 없음": (
        None,
        None,
        {"visible": 48, "limit": None, "used": 48, "note": UNREAD},
        {"visible": RAM, "limit": None, "used": RAM, "note": UNREAD},
        EVERY,
    ),
    "보이는 값보다 큰 한도": (
        "6400000 100000\n",
        "549755813888\n",  # 512 GiB
        {"visible": 48, "limit": 64.0, "used": 48, "note": None},
        {"visible": RAM, "limit": 549755813888, "used": RAM, "note": None},
        EVERY,
    ),
}


def cgroup(folder, cpu, memory):
    """cgroup v2의 폴더를 흉내 낸다. None인 파일은 만들지 않는다."""
    for name, text in (("cpu.max", cpu), ("memory.max", memory)):
        if text is not None:
            (folder / name).write_text(text, encoding="ascii")
    return folder


@pytest.mark.parametrize("name", MACHINES)
def test_the_smaller_of_the_visible_value_and_the_limit_is_used(name, tmp_path):
    cpu, memory, vcpu, ram, threads = MACHINES[name]
    found = common.machine(48, RAM, cgroup(tmp_path, cpu, memory))
    assert found == {"vcpu": vcpu, "memory_bytes": ram}
    used = found["vcpu"]["used"]
    items = parent.plan_items(["s135", "s360"], ["m5"], common.FULL, vcpu=used)
    for base in ("s135", "s360"):
        procs = [one["p"] for one in items if one["base"] == base]
        assert {p: common.threads_for(p, used, False) for p in procs} == threads


@pytest.mark.parametrize(
    ("cpu", "limit", "used"), [("1150000 100000", 11.5, 11), ("50000 100000", 0.5, 1)]
)
def test_a_fractional_cpu_limit_is_rounded_down_to_at_least_one(cpu, limit, used, tmp_path):
    found = common.machine(48, RAM, cgroup(tmp_path, cpu, None))["vcpu"]
    assert (found["limit"], found["used"], found["note"]) == (limit, used, None)


@pytest.mark.parametrize("text", ["", "abc", "0 100000", "100000", "-1 100000"])
def test_a_limit_that_is_not_a_limit_is_unread(text, tmp_path):
    found = common.machine(48, RAM, cgroup(tmp_path, text, text))
    assert found["vcpu"] == {"visible": 48, "limit": None, "used": 48, "note": UNREAD}


def test_the_registered_process_counts_are_unchanged():
    assert common.FULL.procs == (1, 2, 4, 8, 12)
    assert tables.PROCS_ORDER == (1, 2, 4, 8, 12)


def test_only_the_interval_in_which_every_process_ran_counts():
    spans = [[(0.0, 1.0), (1.0, 2.0), (2.0, 3.0)], [(0.5, 1.5), (1.5, 2.5)]]
    assert common.common_window(spans) == (0.5, 2.5)
    found = common.window_throughput(spans)
    # 겹친 몫: 0.5 + 1 + 0.5 + 1 + 1 = 4 단위를 2초에
    assert found["units_in_window"] == pytest.approx(4.0)
    assert found["units_per_minute"] == pytest.approx(120.0)
    assert found["unit_seconds"] == pytest.approx(1.0)
    apart = common.window_throughput([[(0.0, 1.0)], [(2.0, 3.0)]])
    assert apart["units_per_minute"] is None


def test_the_unit_time_of_the_parallel_item_is_the_median():
    # 단위 시간 1, 2, 30초. 셋 다 구간 안에 들어 중앙값은 2초다(평균은 11초)
    spans = [[(0.0, 1.0), (1.0, 3.0), (3.0, 33.0)]]
    assert common.window_throughput(spans)["unit_seconds"] == 2.0


# --- 유효성(8절) ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("first", "second", "valid", "relative"),
    [
        ((1.0, 0.0), (0.0, 0.0), False, None),
        ((0.0, 0.0), (1.0, 0.0), False, None),
        ((1.0, float("nan")), (1.0, 0.0), False, None),
        ((1.0, 0.0), (float("inf"), 0.0), False, None),
        ((1.0, 2.0), (1.0, 2.0), False, 0.0),
        ((1.0, 0.0), (1.0, 5e-4), False, 5e-4),
        ((1.0, 0.0), (1.0, 2e-3), True, 2e-3),
    ],
)
def test_the_gradient_check(first, second, valid, relative):
    found = common.judge_gradients(first, second)
    assert found["valid"] is valid and (found["reason"] is None) is valid
    if relative is None:
        assert found["relative_difference"] is None
    else:
        assert found["relative_difference"] == pytest.approx(relative)


def test_the_norms_are_in_float64():
    big = numpy.float32([3e30, 4e30])
    found = common.judge_gradients(big, 2 * big)
    assert found["g1_norm"] == pytest.approx(5e30, rel=1e-6)
    assert found["g2_norm"] == pytest.approx(1e31, rel=1e-6) and found["valid"]


# --- 메모리와 근거 -------------------------------------------------------------------------


def test_fits_means_no_oom_and_at_most_nine_tenths():
    def memory(reserved):
        return {"peak_allocated_gib": 1.0, "peak_reserved_gib": reserved, "total_gib": 24.0}

    assert common.fits("ok", memory(21.6)) is True
    assert common.fits("ok", memory(21.7)) is False
    assert common.fits("oom", None) is False
    assert common.fits("ok", None) is None and common.fits("error", memory(1.0)) is None


def test_evidence_needs_all_four():
    all_true = {"real_weights": True, "gpu": True, "reduced": False, "discarded": False}
    assert common.counts_as_evidence(**all_true)
    for key in all_true:
        assert not common.counts_as_evidence(**{**all_true, key: not all_true[key]})


def _record(kind, rows, **data) -> dict:
    return {
        **parent.item(kind, "s135", p=1 if kind == "m5" else None),
        "status": "ok",
        "error": None,
        "rows": rows,
        "data": {"real_weights": True, "device_name": "a GPU", **data},
        "device": "cuda",
        "discard_reason": None,
        "before": None,
        "after": None,
        "threads": 1,
        "run_id": "n2-run",
    }


def _document(records, repeats=common.FULL, rehearsal=False) -> dict:
    header = {"rehearsal": rehearsal, "gpu_class": "24", "run_id": "n2-run", "previous": None}
    return parent.assemble(header, records, repeats)


def _rows():
    row = {"seconds": 0.5, "repeats": 50, "reduced": False}
    return [
        _record("m3", [{"measure": "m3.question", "item": "generation", **row}]),
        _record(
            "m4",
            [
                {"measure": "m4.write1", "item": "write_step", **row},
                {"measure": "m4.general_text", "item": "general_text", **row},
            ],
        ),
    ]


@pytest.mark.parametrize(
    ("broken", "evidence"),
    [
        ({}, True),
        ({"data": {"real_weights": False, "device_name": "a GPU"}}, False),
        ({"device": "cpu"}, False),
        ({"discard_reason": "another process"}, False),
        ({"rows": "reduced"}, False),
    ],
)
def test_the_flags_of_a_row(broken, evidence):
    records = _rows()
    for record in records:
        if broken.get("rows") == "reduced":
            record["rows"] = [{**row, "reduced": True} for row in record["rows"]]
        else:
            record.update(copy.deepcopy(broken))
    document = _document(records)
    assert [row["counts_as_evidence"] for row in document["rows"]] == [evidence] * 3
    assert document["counts_as_evidence"] is evidence
    for row in document["rows"]:
        assert row["revision"] == ids.BASES["s135"].revision
        assert row["reduced"] in (True, False) and row["discarded"] in (True, False)
        assert row["device_name"] == ("cpu" if broken.get("device") == "cpu" else "a GPU")


def test_the_runner_reads_the_result_of_a_real_measurement():
    counts = {"s135": {"write_steps": 2, "generations": 3, "general_text": 4}}
    found = plan.estimate(_document(_rows()), counts)
    assert found[plan.ESTIMATE] == {"s135": round(0.5 * 9)}
    reduced = [{**r, "rows": [{**x, "repeats": 3, "reduced": True} for x in r["rows"]]}
               for r in _rows()]  # fmt: skip
    assert "refused" in plan.estimate(_document(reduced), counts)
    assert "refused" in plan.estimate(_document(_rows(), rehearsal=True), counts)


def test_a_failed_item_leaves_a_row_with_the_error():
    record = {**_record("m4", []), "status": "oom", "error": "OOM!", "data": {}}
    (row,) = _document([record])["rows"]
    assert (row["measure"], row["status"], row["error"]) == ("m4", "oom", "OOM!")
    assert row["seconds"] is None and not row["counts_as_evidence"]


# --- 준비 시간의 합(4절) -----------------------------------------------------------------


def _preparation_record(base: str, load: float, hashed: float) -> dict:
    once = {"repeats": 1, "reduced": False}
    rows = [
        {"measure": "m2.load", "seconds": load, **once},
        {
            "measure": "m2.hash",
            "seconds": hashed,
            "bytes": 10,
            "files": {},
            "chat_template_sha256": "0" * 64,
            **once,
        },
    ]
    return {**_record("m2", rows), **parent.item("m2", base)}


def test_the_total_from_the_request_to_the_first_forward_adds_the_hash_time():
    timings = {
        "request_to_reachable": 1000.0,
        "environment": 200.0,
        "download_s135": 30.0,
        "download_s360": 4.0,
    }

    def total(hash_135: float, hash_360: float) -> str:
        records = [
            _preparation_record("s135", 3.0, hash_135),
            _preparation_record("s360", 5.0, hash_360),
        ]
        text = tables.render(_document(records), {"timings_s": timings})
        (line,) = [x for x in text.split("\n") if x.startswith("| 합: 요청 → 첫 forward |")]
        return line.split(" | ")[1]

    # 1000 + 200 + 30 + 4에 sha256 대조(두 기반)와 첫 기반의 적재 → 첫 forward 3초를 더한다
    assert total(100.0, 200.0) == "1537 s"
    assert total(0.0004, 0.0004) == "1237 s"


# --- 표: 기계의 크기와 driver ---------------------------------------------------------------


def test_a_process_count_over_the_limit_is_shown_as_not_measured(tmp_path):
    limited = cgroup(tmp_path, "1100000 100000", "60129542144")
    records = [
        {
            **_record("m5", [{"measure": "m5", "p": p, "units_per_minute": 5.0 * p, "seconds": 11.0,
                              "repeats": 20, "reduced": False}]),
            **parent.item("m5", "s135", p=p),
        }
        for p in (1, 2, 4, 8)
    ]  # fmt: skip
    header = {
        "rehearsal": False, "gpu_class": "24", "run_id": "n2-run", "previous": None,
        "machine": common.machine(48, RAM, limited),
    }  # fmt: skip
    document = parent.assemble(header, records, common.FULL)
    assert document["schema_version"] == "fcl.n2-first-measurement/v0"
    assert document["machine"] == header["machine"]
    lines = tables.render(document).split("\n")
    shown = [line for line in lines if line.startswith("| 135M | 12 |")]
    assert shown == ["| 135M | 12 |" + " 재지 못함(이 실행에서 재지 않음) |" * 8]
    assert "- vCPU: 보이는 값 48, cgroup의 한도 11, 쓴 값 11" in lines
    assert "- RAM: 보이는 값 251.0 GiB, cgroup의 한도 56.0 GiB, 쓴 값 56.0 GiB" in lines
    assert "- M5: vCPU보다 큰 p(12)는 재지 않았다." in lines


def test_an_unread_limit_is_written_in_the_notes(tmp_path):
    lines = tables.machine_notes(common.machine(48, RAM, tmp_path), [])
    assert lines == [
        "- vCPU: 보이는 값 48, 한도를 읽지 못함, 쓴 값 48",
        "- RAM: 보이는 값 251.0 GiB, 한도를 읽지 못함, 쓴 값 251.0 GiB",
    ]


@pytest.mark.parametrize(
    ("head", "shown"),
    [
        (
            "| NVIDIA-SMI 550.54.15   Driver Version: 550.54.15   CUDA Version: 12.4 |",
            "driver 550.54.15, CUDA 12.4",
        ),
        (
            "| NVIDIA-SMI 610.57.04   KMD Version: 610.57.04   CUDA UMD Version: 13.3 |",
            "driver 610.57.04, CUDA 13.3",
        ),
        ("| NVIDIA-SMI 610.57.04 |", "재지 못함(session의 값이 null이거나 읽을 수 없음)"),
    ],
)
def test_both_header_lines_of_the_driver_are_read(head, shown):
    text = tables.render(_document(_rows()), {"probe": {"nvidia_smi": head}})
    (line,) = [x for x in text.split("\n") if x.startswith("| GPU driver, driver가 알리는 CUDA |")]
    assert line == f"| GPU driver, driver가 알리는 CUDA | {shown} | 해당 없음 |"


# --- 버리는 측정 ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("before", "samples", "after", "processes", "discarded"),
    [
        ([], [[100.0]], [], 1, False),
        ([1.0], [[100.0]], [], 1, True),
        ([], [[100.0, 5.0]], [], 1, True),
        ([], [[100.0, 5.0]], [], 2, False),
        ([], [[100.0]], [1.0], 1, True),
        (None, [[100.0]], [], 1, True),
        ([], [None], [], 1, True),
    ],
)
def test_another_gpu_process_discards_the_measurement(before, samples, after, processes, discarded):
    reason = parent.contamination("cuda", before, samples, after, processes)
    assert (reason is not None) is discarded
    assert parent.contamination("cpu", before, samples, after, processes) is None


def test_error_text_keeps_no_path():
    error = RuntimeError("cannot open /data/someone/weights/model.bin (at /x/y): bad")
    text = common.describe(error)
    assert "someone" not in text and "/x/y" not in text and "bad" in text
    assert common.describe(ValueError("flash/math backend")) == "ValueError: flash/math backend"
    assert common.is_oom(torch.cuda.OutOfMemoryError("x")) and common.is_oom(MemoryError())
    assert common.is_oom(RuntimeError("CUDA out of memory. Tried to allocate"))
    assert not common.is_oom(RuntimeError("no"))


# --- 고르는 항목 ----------------------------------------------------------------------------


def test_the_full_plan_has_every_item_in_the_documented_order():
    found = parent.plan_items(["s135", "s360"], common.ITEMS, common.FULL)
    keys = [one["key"] for one in found]
    assert len(set(keys)) == len(keys) == 1 + 2 + 4 + 4 + 10 + 2 + 4 + 8
    assert keys[:3] == ["m1", "m2_s135", "m2_s360"]
    assert [one["p"] for one in found if one["kind"] == "m5"][:5] == [1, 2, 4, 8, 12]
    m6 = [(o["base"], o["method"], o["pieces"]) for o in found if o["kind"] == "m6"]
    assert m6[:4] == [
        ("s135", "second", 3), ("s135", "second", 1), ("s135", "first", 3), ("s135", "first", 1),
    ]  # fmt: skip
    assert {one["attention"] for one in found if one["kind"] == "m6cmp"} == {None}
    assert {one["attention"] for one in found if one["method"] == "first"} == {"default"}


def _previous(*rows) -> dict:
    found = [
        {
            "measure": "m6.throughput",
            "base": base,
            "pieces": pieces,
            "method": method,
            "status": status,
            "attention_request": "eager" if method == "second" else "default",
        }
        for base, pieces, method, status in rows
    ]
    return {"rows": found}


def test_the_48gb_run_takes_only_the_m6_rows_that_ran_out_of_memory():
    previous = _previous(
        ("s135", 3, "second", "oom"),
        ("s135", 1, "second", "ok"),  # 0.9배를 넘어도 OOM이 아니면 고르지 않는다
        ("s360", 3, "first", "error"),
        ("s360", 1, "first", "oom"),
    )
    previous["rows"][1]["fits"] = False
    previous["rows"].append(
        {"measure": "m6.compare", "base": "s135", "pieces": 3, "status": "oom",
         "attention_request": "eager"}  # fmt: skip
    )
    found = parent.plan_items(["s135", "s360"], common.ITEMS, common.FULL, previous)
    assert [one["key"] for one in found] == [
        "m1", "m2_s135", "m2_s360",
        "m6_s135_e3_second", "m6_s360_e1_first", "m6cmp_s135_e3",
    ]  # fmt: skip
    assert [one["attention"] for one in found[3:]] == ["eager", "default", "eager"]
    only_m6 = parent.plan_items(["s135"], ["m3", "m6"], common.FULL, previous)
    assert [one["key"] for one in only_m6] == ["m6_s135_e3_second", "m6cmp_s135_e3"]
    assert parent.plan_items(["s135"], ["m1", "m2"], common.FULL, previous) == []
    fitting = _previous(("s135", 3, "second", "ok"), ("s135", 1, "first", "error"))
    assert parent.plan_items(["s135"], common.ITEMS, common.FULL, fitting) == []

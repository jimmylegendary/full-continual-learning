"""첫 실측의 명령을 소형 모델로 끝까지 돌린다. 시간 값은 시험하지 않는다.

리허설은 무작위 초기화 소형 모델, CPU, 줄인 반복이다. 여기의 수는 어떤 어림의 근거도 아니다.
오류와 OOM은 자식의 처리 함수를 바꿔 흉내 낸다(자식은 그래도 새 프로세스다).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from experiments.p1.n2 import __main__ as command
from experiments.p1.n2 import common, parent, tables
from experiments.p1.spk1.common import ids
from experiments.p1.spk1.common.codehash import REPO_ROOT
from experiments.p1.spk1.runner import plan
from tests.p1 import tiny_model

DOCUMENT = REPO_ROOT / "experiments" / "p1" / "n2_first_measurement.md"
ENVIRONMENT = {
    **os.environ,
    "OMP_NUM_THREADS": "2",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": str(REPO_ROOT),
}


def read(out: Path) -> dict:
    return json.loads((out / "n2.json").read_text(encoding="utf-8"))


def rows_of(document: dict, measure: str, **keys) -> list[dict]:
    return [
        row
        for row in document["rows"]
        if row["measure"] == measure and all(row.get(k) == v for k, v in keys.items())
    ]


@pytest.fixture(scope="module")
def tiny(tmp_path_factory) -> Path:
    folder = tmp_path_factory.mktemp("tiny") / "model"
    tiny_model.build(folder, 0)
    return folder


def argv(tiny: Path, out: Path, *more) -> list[str]:
    return ["--rehearsal", "--base-dir", f"tiny={tiny}", "--out", str(out), *more]


def shell(*arguments: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "experiments.p1.n2", *arguments],
        cwd=REPO_ROOT, env=ENVIRONMENT, capture_output=True, text=True, timeout=900,
    )  # fmt: skip


@pytest.fixture(scope="module")
def rehearsal(tiny, tmp_path_factory):
    """명령 그대로의 리허설 한 번. (끝난 프로세스, 결과 폴더)."""
    out = tmp_path_factory.mktemp("rehearsal") / "out"
    return shell(*argv(tiny, out)), out


@pytest.fixture(scope="module")
def document(rehearsal) -> dict:
    done, out = rehearsal
    assert done.returncode == 0, done.stdout + done.stderr
    return read(out)


# --- 리허설 --------------------------------------------------------------------------------


def test_the_rehearsal_runs_to_the_end_and_is_not_evidence(rehearsal, document):
    done, out = rehearsal
    assert (out / "tables.md").is_file()
    assert "줄였다" in done.stdout and "어림" not in done.stdout.replace("어림의 근거", "")
    assert document["rehearsal"] and document["counts_as_evidence"] is False
    assert "어림의 근거도 아니다" in document["description"]
    assert {item["status"] for item in document["items"]} == {"ok"}
    assert len(document["rows"]) > 30
    for row in document["rows"]:
        assert row["counts_as_evidence"] is False
        assert row["revision"] == ids.TINY_MODEL_REVISION
        assert (row["device"], row["device_name"]) == ("cpu", "cpu")
        assert row["reduced"] in (True, False) and row["discarded"] is False
    assert document["environment"]["cuda_available"] is False
    assert document["environment"]["bf16_supported"] is None
    assert document["input_sha256"]["tiny"].keys() == common.SLICES.keys()


def test_the_repeats_are_reduced_and_say_so(document):
    settings = document["settings"]
    assert (settings["call_repeats"], settings["bundle_repeats"], settings["warmup"]) == (3, 2, 1)
    assert settings["m5"]["reduced_note"] == "p를 1과 2로만 돌았다(줄였다)"
    forward = rows_of(document, "m3.forward", dtype="fp32")
    assert [row["length"] for row in forward] == [1, 16, 64, 256, 1024]
    assert all(row["repeats"] == 3 and row["reduced"] for row in forward)
    assert all(row["min_seconds"] <= row["seconds"] <= row["max_seconds"] for row in forward)
    assert rows_of(document, "m4.write3", dtype="fp32")[0]["repeats"] == 2


def test_calls_and_writes_are_measured_in_both_dtypes(document):
    for dtype in common.DTYPES:
        (fit,) = rows_of(document, "m3.fit", dtype=dtype)
        assert {"t_l", "t_tok", "max_residual"} <= fit.keys()
        questions = rows_of(document, "m3.question", dtype=dtype)
        assert [row["batch"] for row in questions] == [1, 8, 32]
        for row in questions:
            assert row["per_question_seconds"] == pytest.approx(row["seconds"] / row["batch"])
        (derived,) = rows_of(document, "m4.derived", dtype=dtype)
        (forward,) = rows_of(document, "m4.forward", dtype=dtype)
        (write1,) = rows_of(document, "m4.write1", dtype=dtype)
        assert derived["t_w_seconds"] == pytest.approx(write1["seconds"] - forward["seconds"])
        assert derived["c_w"] == pytest.approx(write1["seconds"] / forward["seconds"])
        assert derived["memory"] is None  # CPU


def test_the_runner_finds_one_row_of_each_kind_and_refuses_a_rehearsal(document):
    for item in ("generation", "write_step", "general_text"):
        (row,) = [r for r in document["rows"] if r["item"] == item]
        assert (row["base"], row["dtype"], row["batch"]) == ("tiny", "fp32", 1)
    # 실행기의 어림은 등록한 기반만 안다. 이름을 바꿔 주어도 리허설의 값은 거부한다.
    renamed = {**document, "rows": [{**row, "base": "s135"} for row in document["rows"]]}
    refused = plan.estimate(renamed, {"s135": {"write_steps": 1}})["refused"]
    assert any("counts_as_evidence" in reason for reason in refused)


def test_the_parallel_item_starts_together_with_at_most_two_threads(document, rehearsal):
    rows = rows_of(document, "m5")
    assert [row["p"] for row in rows] == [1, 2]
    for row in rows:
        assert row["p"] * row["threads"] <= 2 and row["repeats"] == 3 and row["reduced"]
        assert len(row["spans"]) == row["p"]
        assert all(len(spans) == 3 for spans in row["spans"])
        assert all(start >= row["go"] for spans in row["spans"] for start, _ in spans)
        assert row["units_per_minute"] > 0 and row["ram_gib"] > 0
        assert row["gpu_reserved_gib"] is None and row["gpu_utilization_percent"] is None
    assert all(item["threads"] <= 2 for item in document["items"])
    assert document["m5_choice"]["tiny"] in (1, 2)
    _, out = rehearsal
    record = json.loads((out / "items" / "m5_tiny_p2.json").read_text())
    counted = record["data"]["counters"]["judgement"]["main"]
    assert counted["generate_calls"] == counted["questions"] == 20 * (3 + 1)  # 준비 1번 포함


def test_the_outer_loop_rows(document):
    (probe,) = rows_of(document, "m6.probe")
    # CPU의 기본 구현은 두 번 미분하지 못한다. 실제 오류를 받고 eager로 옮긴다.
    assert probe["default"] == "sdpa" and probe["second_order_ok"] is False
    assert "derivative" in probe["default_error"] and probe["chosen"] == "eager"
    rows = rows_of(document, "m6.throughput")
    assert [(r["method"], r["pieces"], r["tokens"]) for r in rows] == [
        ("second", 3, 896), ("second", 1, 384), ("first", 3, 896), ("first", 1, 384),
    ]  # fmt: skip
    for row in rows:
        assert row["general_tokens"] == 256 and row["repeats"] == 2
        assert row["tokens_per_second"] == pytest.approx(row["tokens"] / row["seconds"])
        assert row["attention"] == ("eager" if row["method"] == "second" else "sdpa")
    for row in rows_of(document, "m6.compare"):
        assert row["attention"] == "eager" and row["valid"]
        assert [c["attention"] for c in row["calls"]] == ["eager", "eager"]
    assert len(rows_of(document, "m6.compare")) == 2
    m6 = document["settings"]["m6"]
    assert (m6["inner_step_size"], m6["kl_weight"], m6["outer_learning_rate"]) == (0.1, 1.0, 0.001)


# --- 표 ------------------------------------------------------------------------------------


def table_headers(text: str) -> list[str]:
    lines = text.split("\n")
    return [
        line for line, under in zip(lines, lines[1:])
        if line.startswith("|") and under.startswith("|---")
    ]  # fmt: skip


def table_rows(text: str) -> list[list[str]]:
    return [
        [cell.strip() for cell in line.strip("|").split(" | ")]
        for line in text.split("\n")
        if line.startswith("| ") and not line.startswith("|---")
    ]


def registered_headers() -> list[str]:
    """문서 3~8절의 표 머리."""
    text = DOCUMENT.read_text(encoding="utf-8")
    start, end = text.index("\n## 3. "), text.index("\n## 9. ")
    return table_headers(text[start:end])


def test_the_table_headers_are_those_of_the_document(rehearsal, document):
    text = (rehearsal[1] / "tables.md").read_text(encoding="utf-8")
    assert len(registered_headers()) == 8
    assert table_headers(text) == registered_headers()
    seventh = text[text.index("## 9. M7") : text.index("## 덧붙임")]
    assert [line for line in seventh.split("\n")[1:] if line] == ["미룸"]


def test_every_cell_is_filled(rehearsal, document):
    text = (rehearsal[1] / "tables.md").read_text(encoding="utf-8")
    assert "실측 뒤 채운다" not in text
    for row in table_rows(text):
        assert all(row), row
    assert "재지 못함(CPU)" in text and "재지 못함(session.json 없음)" in text
    assert "어림의 근거도 아니다" in text


SESSION = {
    "timings_s": {
        "request_to_reachable": 100.0,
        "environment": 200.0,
        "download_s135": 30.0,
        "download_s360": 40.0,
    },
    "probe": {
        "os_release": 'NAME="Ubuntu"\nPRETTY_NAME="Ubuntu 22.04.4 LTS"\n',
        "uname": "Linux secret-host-name 5.15.0-97-generic #1 SMP x86_64",
        "nvidia_smi": "| Driver Version: 550.54.15   CUDA Version: 12.4 |\nGPU-secret-uuid",
        "python3": "Python 3.10.12",
        "nproc": "16\n",
        "free": "       total  used\nMem:    62Gi   3Gi\n",
        "df": "Filesystem Size Used Avail Use% Mounted on\n/dev/secret 100G 1G 99G 1% /\n",
    },
    "timings_method": "원격 도구의 출력 줄의 시각",
}


def merged(rehearsal, tmp_path, session) -> str:
    (tmp_path / "session.json").write_text(json.dumps(session), encoding="utf-8")
    arguments = [
        "tables", "--result", str(rehearsal[1] / "n2.json"),
        "--session", str(tmp_path / "session.json"), "--out", str(tmp_path / "merged.md"),
    ]  # fmt: skip
    assert command.main(arguments) == 0
    return (tmp_path / "merged.md").read_text(encoding="utf-8")


def cells(text: str, name: str) -> list[str]:
    (row,) = [row for row in table_rows(text) if row[0] == name]
    return row[1:]


def test_the_session_fills_the_environment_and_preparation_tables(rehearsal, document, tmp_path):
    text = merged(rehearsal, tmp_path, SESSION)
    assert table_headers(text) == registered_headers()
    assert cells(text, "OS와 kernel") == [
        "Ubuntu 22.04.4 LTS, kernel 5.15.0-97-generic", "해당 없음",
    ]  # fmt: skip
    assert cells(text, "GPU driver, driver가 알리는 CUDA")[0] == "driver 550.54.15, CUDA 12.4"
    assert cells(text, "처음 들어 있던 Python")[0] == "Python 3.10.12"
    assert cells(text, "vCPU 수, RAM, 남은 디스크")[0] == "vCPU 16, RAM 62Gi, 남은 디스크 99G"
    assert "secret" not in text
    assert cells(text, "만들기 요청 → 접속 가능")[0] == "100 s"
    (load,) = rows_of(document, "m2.load")
    (hashed,) = rows_of(document, "m2.hash")
    expected = 100 + 200 + 30 + 40 + hashed["seconds"] + load["seconds"]
    assert cells(text, "합: 요청 → 첫 forward")[0] == f"{expected:.4g} s"
    name = "tiny 가중치, tokenizer, chat template"
    revision, shas = cells(text, name)
    assert revision == ids.TINY_MODEL_REVISION
    for file in ("model.safetensors", "tokenizer.json"):
        assert f"{file} {hashed['files'][file]['sha256']}" in shas
    assert hashed["chat_template_sha256"] in shas


def test_the_disk_is_that_of_the_root_mount_not_of_the_last_line(rehearsal, tmp_path):
    """GPU 인스턴스의 `df -h`는 tmpfs 같은 것이 뒤에 붙는다."""
    df = SESSION["probe"]["df"] + "tmpfs 14G 0 14G 0% /proc/acpi\nshm 8G 0 7G 0% /dev/shm\n"
    session = {**SESSION, "probe": {**SESSION["probe"], "df": df}}
    text = merged(rehearsal, tmp_path, session)
    assert cells(text, "vCPU 수, RAM, 남은 디스크")[0].endswith("남은 디스크 99G")
    assert tables.available_disk("Filesystem Size Used Avail Use% Mounted on\n") is None


def test_a_null_in_the_session_leaves_the_total_unmeasured(rehearsal, document, tmp_path):
    timings = {**SESSION["timings_s"], "environment": None}
    probe = {**SESSION["probe"], "nvidia_smi": None}
    text = merged(rehearsal, tmp_path, {"timings_s": timings, "probe": probe})
    assert cells(text, "합: 요청 → 첫 forward")[0].startswith("재지 못함(")
    assert "environment" in cells(text, "합: 요청 → 첫 forward")[0]
    assert cells(text, "환경 준비(Python과 패키지)")[0].startswith("재지 못함(")
    assert cells(text, "GPU driver, driver가 알리는 CUDA")[0].startswith("재지 못함(")


def test_a_finished_item_is_not_run_again(rehearsal, document, tiny, monkeypatch, capsys):
    _, out = rehearsal
    before = {p.name: p.stat().st_mtime_ns for p in (out / "items").iterdir()}
    monkeypatch.setattr(parent, "CHILD", [sys.executable, "-c", "raise SystemExit(9)"])
    assert command.main(argv(tiny, out)) == 0
    assert {p.name: p.stat().st_mtime_ns for p in (out / "items").iterdir()} == before
    assert capsys.readouterr().out.count("건너뜀") == len(before)


def test_another_kind_of_run_does_not_reuse_the_folder(rehearsal, document, tiny, capsys):
    _, out = rehearsal
    assert command.main(argv(tiny, out, "--gpu-class", "48", "--previous",
                             str(out / "n2.json"))) == 2  # fmt: skip
    assert "another gpu_class" in capsys.readouterr().err


@pytest.mark.parametrize(
    "more",
    [["--bases", "s135"], ["--gpu-class", "48"], ["--previous", "x.json"]],
)
def test_arguments_that_do_not_fit_are_refused(tiny, tmp_path, more, capsys):
    assert command.main(argv(tiny, tmp_path / "out", *more)) == 2
    assert not (tmp_path / "out").exists()


def test_a_real_measurement_needs_a_gpu_class_and_cuda(tmp_path, monkeypatch, capsys):
    assert command.main(["--out", str(tmp_path / "out")]) == 2
    monkeypatch.setattr(command, "cuda_available", lambda: False)
    assert command.main(["--gpu-class", "24", "--out", str(tmp_path / "out")]) == 2
    assert "CUDA" in capsys.readouterr().err and not (tmp_path / "out").exists()


# --- 기계의 크기 ---------------------------------------------------------------------------


def test_the_cgroup_limit_reaches_the_plan_and_the_threads(tiny, tmp_path, monkeypatch):
    """보이는 값 48 core, 한도 11 core. 항목, thread 수, 결과 파일이 모두 한도를 따른다."""
    limits = tmp_path / "cgroup"
    limits.mkdir()
    (limits / "cpu.max").write_text("1100000 100000\n")
    (limits / "memory.max").write_text("1073741824\n")
    monkeypatch.setattr(os, "sched_getaffinity", lambda pid: set(range(48)))
    monkeypatch.setattr(command, "cuda_available", lambda: True)
    monkeypatch.setattr(command, "model_folder", lambda base: str(tiny))  # cache가 없다
    options = command.parser().parse_args([
        "--gpu-class", "24", "--items", "m5", "--out", str(tmp_path / "out"),
        "--base-dir", f"s135={tiny}", "--base-dir", f"s360={tiny}",
    ])  # fmt: skip
    context, header, items = command.prepare(options, limits)
    assert [(one["base"], one["p"]) for one in items] == [
        ("s135", 1), ("s135", 2), ("s135", 4), ("s135", 8),
        ("s360", 1), ("s360", 2), ("s360", 4), ("s360", 8),
    ]  # fmt: skip
    assert header["machine"]["vcpu"] == {"visible": 48, "limit": 11.0, "used": 11, "note": None}
    ram = header["machine"]["memory_bytes"]
    assert (ram["limit"], ram["note"]) == (1073741824, None) and ram["visible"] > 0
    done = {"status": "ok", "error": None, "rows": [], "data": {"device_name": "a GPU"}}
    monkeypatch.setattr(parent, "run_parallel", lambda context, one, threads, logs: done)
    threads = {one["p"]: parent.run_item(context, one)["threads"] for one in items}
    assert threads == {1: 11, 2: 5, 4: 2, 8: 1}


def test_the_rehearsal_writes_the_size_of_its_machine(document):
    found = document["machine"]
    assert set(found) == {"vcpu", "memory_bytes"}
    for record in found.values():
        assert set(record) == {"visible", "limit", "used", "note"}
        assert 0 < record["used"] <= record["visible"]
        assert (record["limit"] is None) == (record["note"] == "한도를 읽지 못함")


def test_a_folder_of_the_earlier_form_is_continued(tmp_path):
    """앞 형식의 run.json에는 기계의 크기가 없다."""
    header = {"rehearsal": False, "gpu_class": "24", "run_id": "n2-run", "previous": None}
    parent.open_out(tmp_path / "out", header)
    again = {**header, "machine": common.machine(4, 2**30, tmp_path)}
    assert parent.open_out(tmp_path / "out", again) == tmp_path / "out"


# --- 오류, OOM, 죽는 프로세스 --------------------------------------------------------------

FAULTS = r"""
import os, sys, torch
from experiments.p1.n2 import child, outer

real = dict(child.HANDLERS)

def wrap(name, broken):
    def handler(job, report, channel):
        report.data["pid"] = os.getpid()
        broken(job, report, channel)
    child.HANDLERS[name] = handler

def calls(job, report, channel):
    if job["dtype"] == "fp32":
        raise torch.cuda.OutOfMemoryError("simulated CUDA out of memory")
    real["m3"](job, report, channel)

def writes(job, report, channel):
    if job["dtype"] == "fp32":
        raise RuntimeError("simulated failure while reading /data/someone/weights")
    real["m4"](job, report, channel)

def probe(job, report, channel):
    def broken(*args, **kwargs):
        raise RuntimeError("simulated: the second derivative of the default is not implemented")
    outer.outer_gradients = broken
    real["m6probe"](job, report, channel)

def throughput(job, report, channel):
    if job["method"] == "first" and job["pieces"] == 3:
        raise RuntimeError("CUDA out of memory. simulated")
    real["m6"](job, report, channel)

wrap("m3", calls)
wrap("m4", writes)
wrap("m6probe", probe)
wrap("m6cmp", real["m6cmp"])
wrap("m6", throughput)
sys.exit(child.main())
"""


@pytest.fixture(scope="module")
def faults(tiny, tmp_path_factory):
    out = tmp_path_factory.mktemp("faults") / "out"
    patch = pytest.MonkeyPatch()
    patch.setattr(parent, "CHILD", [sys.executable, "-c", FAULTS])
    for key, value in ENVIRONMENT.items():
        patch.setenv(key, value)
    try:
        code = command.main(argv(tiny, out, "--items", "m3", "m4", "m6"))
    finally:
        patch.undo()
    return code, out


def test_errors_and_oom_stay_in_their_rows_and_the_rest_runs(faults):
    code, out = faults
    assert code == 1  # 오류인 항목이 있다
    found = read(out)
    status = {item["key"]: item["status"] for item in found["items"]}
    assert status == {
        "m3_tiny_fp32": "oom", "m3_tiny_bf16": "ok",
        "m4_tiny_fp32": "error", "m4_tiny_bf16": "ok",
        "m6probe_tiny": "ok", "m6cmp_tiny_e3": "ok", "m6cmp_tiny_e1": "ok",
        "m6_tiny_e3_second": "ok", "m6_tiny_e1_second": "ok",
        "m6_tiny_e3_first": "oom", "m6_tiny_e1_first": "ok",
    }  # fmt: skip
    (row,) = rows_of(found, "m3", dtype="fp32")
    assert row["status"] == "oom" and "simulated CUDA out of memory" in row["error"]
    (row,) = rows_of(found, "m4", dtype="fp32")
    assert row["status"] == "error" and "simulated failure" in row["error"]
    assert "someone" not in row["error"]
    assert rows_of(found, "m4.derived", dtype="bf16")
    pids = [
        json.loads(path.read_text())["data"]["pid"]
        for path in (out / "items").iterdir()
        if json.loads(path.read_text())["data"].get("pid")
    ]
    assert len(pids) >= 5 and len(set(pids)) == len(pids)  # 항목마다 새 프로세스


def test_a_simulated_double_backward_error_moves_to_eager(faults):
    found = read(faults[1])
    (probe,) = rows_of(found, "m6.probe")
    assert probe["chosen"] == "eager" and "simulated" in probe["default_error"]
    for row in rows_of(found, "m6.throughput", method="second"):
        assert row["attention"] == "eager" and row["status"] == "ok"
    assert {row["attention"] for row in rows_of(found, "m6.compare")} == {"eager"}


def test_an_oom_row_does_not_fit_and_the_tables_say_so(faults):
    found = read(faults[1])
    (row,) = rows_of(found, "m6.throughput", pieces=3, method="first")
    assert row["status"] == "oom" and row["seconds"] is None
    text = (faults[1] / "tables.md").read_text(encoding="utf-8")
    assert table_headers(text) == registered_headers()
    (oom,) = [r for r in table_rows(text) if r[:3] == ["tiny", "조각 3개", "1차 근사"]]
    assert oom[5:10] == ["OOM", "들어가지 않는다(OOM)", "OOM", "48GB 급에서 다시 잰다",
                         "48GB 급에서 다시 잰다"]  # fmt: skip
    assert "재지 못함(OOM)" in text and "simulated failure" in text


def test_the_48gb_run_measures_only_the_oom_rows_again(faults, tiny, tmp_path, monkeypatch):
    for key, value in ENVIRONMENT.items():
        monkeypatch.setenv(key, value)
    out = tmp_path / "out48"
    code = command.main(argv(tiny, out, "--gpu-class", "48", "--previous",
                             str(faults[1] / "n2.json"), "--items", "m1", "m2", "m6"))  # fmt: skip
    assert code == 0
    found = read(out)
    assert [item["key"] for item in found["items"]] == ["m1", "m2_tiny", "m6_tiny_e3_first"]
    (row,) = rows_of(found, "m6.throughput")
    assert (row["pieces"], row["method"], row["attention"]) == (3, "first", "sdpa")
    text = (out / "tables.md").read_text(encoding="utf-8")
    assert table_headers(text) == registered_headers()
    (again,) = [r for r in table_rows(text) if r[:3] == ["tiny", "조각 3개", "1차 근사"]]
    assert again[5] == "OOM" and again[8] == "재지 못함(CPU)"
    (other,) = [r for r in table_rows(text) if r[:3] == ["tiny", "조각 3개", "2차 미분"]]
    assert other[8:10] == ["해당 없음", "해당 없음"]


def test_a_48gb_run_without_an_oom_row_runs_nothing(rehearsal, document, tiny, tmp_path,
                                                    monkeypatch, capsys):  # fmt: skip
    monkeypatch.setattr(parent, "CHILD", [sys.executable, "-c", "raise SystemExit(9)"])
    out = tmp_path / "out48"
    code = command.main(argv(tiny, out, "--gpu-class", "48", "--previous",
                             str(rehearsal[1] / "n2.json")))  # fmt: skip
    assert code == 0 and "돌릴 항목이 없다" in capsys.readouterr().out
    assert not list((out / "items").iterdir()) and read(out)["rows"] == []


CALLS = r"""
import os, sys
from experiments.p1.n2 import child, outer

real = outer.outer_gradients
running = {}


def wrap(name, handler):
    def noted(job, report, channel):
        running["key"] = job["key"]
        handler(job, report, channel)

    child.HANDLERS[name] = noted


def recorded(model, attachment, a0, log_eta, one, *, first_order):
    with open(os.environ["N2_TEST_CALLS"], "a") as stream:
        order = "first" if first_order else "second"
        stream.write(f"{running['key']} {model.config._attn_implementation} {order}\n")
    return real(model, attachment, a0, log_eta, one, first_order=first_order)


for name, handler in list(child.HANDLERS.items()):
    wrap(name, handler)
outer.outer_gradients = recorded
sys.exit(child.main())
"""


def test_the_second_derivative_is_first_tried_with_the_default_attention_then_eager_is_used(
    tiny, tmp_path, monkeypatch
):
    """8절: 먼저 라이브러리의 기본 구현으로 2차 미분을 돌리고, 안 되면 eager로 잰다. CPU의 기본
    구현(sdpa)은 두 번 미분하지 못한다. 호출마다의 구현과 차수를 순서대로 견준다."""
    for key, value in {**ENVIRONMENT, "N2_TEST_CALLS": str(tmp_path / "calls")}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(parent, "CHILD", [sys.executable, "-c", CALLS])
    out = tmp_path / "out"
    assert command.main(argv(tiny, out, "--items", "m6")) == 0
    calls = [line.split() for line in (tmp_path / "calls").read_text().splitlines()]
    assert calls[0] == ["m6probe_tiny", "sdpa", "second"]  # 기본 구현을 실제로 불렀다
    expected = [["m6probe_tiny", "sdpa", "second"]]
    for pieces in (3, 1):  # gradient 견주기는 2차 미분의 구현 하나로 두 방식
        key = f"m6cmp_tiny_e{pieces}"
        expected += [[key, "eager", "first"], [key, "eager", "second"]]
    for method, attention in (("second", "eager"), ("first", "sdpa")):
        for pieces in (3, 1):  # 준비 1번과 리허설의 바깥 step 2번
            expected += [[f"m6_tiny_e{pieces}_{method}", attention, method]] * 3
    assert calls == expected
    (probe,) = rows_of(read(out), "m6.probe")
    assert (probe["default"], probe["chosen"]) == ("sdpa", "eager")


DEATHS = r"""
import os, sys, torch
from experiments.p1.n2 import child

real = child.HANDLERS["m5"]

def worker(job, report, channel):
    with open(os.environ["N2_TEST_PIDS"], "a") as stream:
        stream.write(f"{job['p']} {job['worker']} {os.getpid()}\n")
    if job["p"] == 1:
        raise torch.cuda.OutOfMemoryError("simulated CUDA out of memory")
    if job["worker"] == 1:
        os._exit(137)  # 준비 전에 죽는다
    real(job, report, channel)

child.HANDLERS["m5"] = worker
sys.exit(child.main())
"""


def alive(pid: int) -> bool:
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0]
    except OSError:
        return False
    return state not in ("Z", "X")


def test_a_worker_that_dies_before_ready_makes_that_process_count_impossible(
    tiny, tmp_path, monkeypatch
):
    for key, value in {**ENVIRONMENT, "N2_TEST_PIDS": str(tmp_path / "pids")}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(parent, "CHILD", [sys.executable, "-c", DEATHS])
    out = tmp_path / "out"
    assert command.main(argv(tiny, out, "--items", "m5")) == 1
    found = read(out)
    first, second = rows_of(found, "m5")
    assert (first["p"], first["status"]) == (1, "oom") and "simulated" in first["error"]
    assert (second["p"], second["status"]) == (2, "error")
    assert "준비 전에" in second["error"] and "137" in second["error"]
    assert found["m5_choice"] == {"tiny": None}
    pids = [line.split() for line in (tmp_path / "pids").read_text().split("\n") if line]
    assert {(p, w) for p, w, _ in pids} >= {("1", "0"), ("2", "1")}
    assert not any(alive(int(pid)) for _, _, pid in pids)
    text = (out / "tables.md").read_text(encoding="utf-8")
    assert "불가(OOM)" in text and "불가(준비 전에" in text


def test_the_ready_barrier_has_a_time_limit(tiny, tmp_path, monkeypatch):
    monkeypatch.setattr(parent, "CHILD", [sys.executable, "-c", "import time; time.sleep(60)"])
    monkeypatch.setattr(parent, "READY_TIMEOUT", 1.0)
    out = tmp_path / "out"
    assert command.main(argv(tiny, out, "--items", "m5")) == 1
    rows = rows_of(read(out), "m5")
    assert [row["p"] for row in rows] == [1, 2]
    assert all(row["status"] == "error" and "시간 안에" in row["error"] for row in rows)

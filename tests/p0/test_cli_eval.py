"""`fcl eval`의 시험: 거부, 묶음의 실행과 옮기기, 다시 부르기, 요청과 봉인의 대조, 경로의 분리.

- 실제 명령의 시험은 `.venv/bin/fcl`을 코드가 깨끗한 사본에서 부르고, 모델은 **무작위 초기화 소형 모델**이다.
  보이는 것은 명령과 기록의 동작뿐이고 답의 품질과 phase 종료의 근거가 아니다.
- 나머지는 `main`을 이 프로세스에서 부른다. 띄우기 앞의 거부에는 runtime이 없고, 대조와 경로의 시험은 군과
  backend가 대역인 진짜 자식 프로세스를 쓴다.
"""

from __future__ import annotations

import contextlib
import dataclasses
import fcntl
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

from fcl.cli import commands, eval_cmd, output, transport
from fcl.bench.eval import integrity, score
from fcl.contracts import errors, files, ledger
from fcl.contracts.canon import hash_obj, json_bytes, sha256_file
from fcl.contracts.errors import ContractError, FormatError
from fcl.contracts.seal import derive_sealed_seed
from fcl.runtime import manifest as records
from fcl.runtime.config import RunConfig
from tests.contract.test_seal import BODY, BODY_SHA256
from tests.p0 import clean_tree, runtime_doubles as doubles
from tests.p0.test_arm_ctx_compact import compact_tiny_dir
from tests.p0.test_oracle_ctx import dev as diagnostic_dev
from tests.p0.test_cli_journey import (  # fixture도 함께 가져온다
    ASKED, DOUBLE, PLACE, TINY, Bench, Cli, bench, cli, closed, f1, lines, marked, places_in,
    refused, rewrite_manifest, sealed_world, usage_error, wait_until, with_mark, worlds,
)  # fmt: skip

__all__ = ["bench", "cli", "closed", "compact_tiny_dir", "f1", "lines", "worlds"]

DOC = ("--rendering", "doc")
BASE = ("--arms", "base", *DOC)
# ex-f1의 문서 렌더링에서 base가 옮길 문항. 위의 ASKED에서 손으로 골랐다: base의 요청은 칸과 무관해, 앞 칸에서
# 물은 문항을 처음 물은 칸에서 가져온다
CARRIED = [
    {"item_id": "F1-q2", "tier": "near", "source_tier": "in"},
    {"item_id": "F1-q1", "tier": "over2", "source_tier": "near"},
    {"item_id": "F1-q2", "tier": "over2", "source_tier": "in"},
    {"item_id": "F1-q4", "tier": "over2", "source_tier": "near"},
    {"item_id": "F1-q5", "tier": "over2", "source_tier": "near"},
]
SCORING = ("result.json", "score_meta.json")
SEALED_DOUBLE = f"{DOUBLE}@{doubles.REVISION}"  # 대역이 여는 revision. 고정 표에 없어 적어 주어야 한다


def asking(world: Path, model: Path, *extra, base=TINY, place=PLACE, split="dev", layer="S") -> tuple:
    return ("eval", "--suite", "tr1b", "--layer", layer, "--worlds", split, "--world-dir", world,
            "--base", base, "--model-dir", model, *place, *extra)  # fmt: skip


def batch(bench: Bench, world: Path, runs: Path, *extra, code=0, **options) -> dict:
    """실제 명령 한 번의 결과 레코드. 오류의 글은 `error`에 싣는다."""
    done = bench.fcl(*asking(world, bench.model, "--runs-dir", runs, "--json", *extra, **options))
    assert done.returncode == code, done
    assert (done.stderr != "") == (code != 0), done.stderr
    return {**json.loads(done.stdout), "error": done.stderr}


def by_arm(data: dict) -> dict[tuple[str, str], dict]:
    return {(row["arm"], row["rendering"]): row for row in data["runs"]}


def ledger_rows(runs: Path) -> list[dict]:
    try:
        return list(ledger.verify_ledger((runs / "ledger.tsv").read_bytes()))
    except FileNotFoundError:
        return []


def read(path: Path) -> dict:
    return json.loads(path.read_bytes())


def calls_by_cell(run: Path) -> dict[str, list[str]]:
    """칸 → 그 칸의 과제 구간에서 모델을 부른 문항. 구간의 번호로 칸을 안다."""
    rows = doubles.lines(run / "metrics.jsonl")
    tiers = {row["segment_seq"]: row["tier"] for row in rows if row["row_type"] == "segment"}
    found: dict[str, list[str]] = {}
    for row in rows:
        if row["row_type"] == "call":
            assert row["segment"] == "task"
            found.setdefault(tiers[row["segment_seq"]], []).append(row["item_or_piece_id"])
    return found


def rewrite_lines(path: Path, change) -> None:
    """장부의 줄마다 `change`를 하고 다시 이은 장부. 사슬은 맞다."""
    rows, data = ledger.verify_ledger(path.read_bytes()), b""
    for row in rows:
        del row["prev_row_sha256"]
        change(row)
        data = ledger.append_ledger(data, row)
    path.write_bytes(data)


def edit_manifest(run: Path, change) -> None:
    """run manifest를 고치고 첫 이벤트와 `DONE`이 말하는 hash를 그것에 맞춘다."""
    manifest = read(run / "manifest.json")
    change(manifest)
    old = sha256_file(run / "manifest.json")
    os.chmod(run / "manifest.json", 0o600)
    (run / "manifest.json").write_bytes(json_bytes(manifest) + b"\n")
    new, events = sha256_file(run / "manifest.json"), run / "events.jsonl"
    listed = sha256_file(events)
    events.write_text(events.read_text().replace(old, new))
    text = (run / "DONE").read_text().replace(old, new)
    (run / "DONE").write_text(text.replace(listed, sha256_file(events)))


def is_whole(row: dict) -> bool:
    return row["ledger"] == "OK" and row["stream_match"] is row["question_match"] is True


# --- (1), (2), (6) 묶음 하나 ----------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class Batch:
    data: dict
    results: Path
    seen: dict[int, dict[str, bytes]]  # 도는 동안 본 runtime 프로세스
    left: list[int]  # 끝난 뒤에 남은 프로세스

    @property
    def runs(self) -> Path:
        return self.results / "runs"

    def folder(self, arm: str, rendering="doc") -> Path:
        return self.runs / by_arm(self.data)[arm, rendering]["run_id"]


PF_FORKNOEXEC = 0x40  # linux/sched.h: 갈라진 뒤 아직 exec하지 않았다


def runtime_argv(pid: int) -> bytes | None:
    """runtime 프로세스의 인자. 다른 프로세스면 None이고, 끝난 프로세스면 OSError다.

    runtime이 자식을 띄우는 순간의 갈라진 복사본은 exec 앞까지 인자, 환경, 연 파일이 runtime과 같다. 그래서
    exec했는지를 인자보다 먼저 묻는다: 나중에 물으면 그 사이에 exec한 자식을 runtime으로 센다.
    """
    # 이름 칸에는 공백과 ')'가 들 수 있어 마지막 ')' 뒤에서 센다. flags는 stat의 아홉째 칸이다
    flags = Path(f"/proc/{pid}/stat").read_bytes().rpartition(b")")[2].split()[6]
    if int(flags) & PF_FORKNOEXEC:
        return None
    argv = Path(f"/proc/{pid}/cmdline").read_bytes()
    return argv if b"fcl.runtime.main" in argv.split(b"\0") else None


class Watch(threading.Thread):
    """도는 동안 runtime 프로세스의 인자, 환경, 실행 설정을 모은다."""

    def __init__(self, mark: str):
        super().__init__()
        self._mark, self._over, self.seen = mark, threading.Event(), {}

    def run(self):
        while not self._over.wait(0.02):
            for pid in marked(self._mark):
                with contextlib.suppress(OSError):  # 그 사이에 끝났다
                    if (argv := runtime_argv(pid)) is None:
                        continue
                    found = self.seen.setdefault(pid, {})
                    found["argv"] = argv
                    found["environ"] = Path(f"/proc/{pid}/environ").read_bytes()
                    number = os.path.basename(argv.rstrip(b"\0").rpartition(b"\0")[2]).decode()
                    found["config"] = Path(f"/proc/{pid}/fd/{number}").read_bytes()

    def __exit__(self, *_):
        self._over.set()
        self.join()

    def __enter__(self):
        self.start()
        return self


@pytest.fixture(scope="session")
def first(bench, f1, tmp_path_factory) -> Batch:
    """무작위 초기화 소형 모델로 돈 묶음 하나: arm 둘, 렌더링 둘. 시험은 이것을 고치지 않는다."""
    results = tmp_path_factory.mktemp("eval") / "results"
    results.mkdir()
    with Watch(bench.mark) as watch:
        done = bench.fcl(
            *asking(f1, bench.model, "--arms", "base,ctx-full", "--volume", "in,near,over2"), "--json",
            FCL_RESULTS_DIR=str(results), HF_HOME=f"{f1}/oracle",
        )  # fmt: skip
    assert (done.returncode, done.stderr) == (0, ""), done
    return Batch(json.loads(done.stdout), results, watch.seen, marked(bench.mark))


@pytest.fixture
def again(first, tmp_path) -> Path:
    """`first`의 run 폴더들의 사본. 고쳐도 된다."""
    return Path(shutil.copytree(first.runs, tmp_path / "again"))


def test_one_run_for_each_arm_and_rendering_with_one_line_each(first):
    data = first.data
    assert [(row["arm"], row["rendering"]) for row in data["runs"]] == [
        ("base", "obs"), ("base", "doc"), ("ctx-full", "obs"), ("ctx-full", "doc"),
    ]  # fmt: skip
    for row in data["runs"]:
        assert is_whole(row) and row["did"] == "ran" and row["reason"] is None
        # 무작위 초기화 모델의 답은 판정의 근거가 아니다
        assert (row["status"], row["grade"]) == ("NOT RUN", 0)
        assert (row["evidence_eligible"], row["rehearsal"]) == (False, True)
        assert records.is_run_id(row["run_id"]) and "." not in row["run_id"]
        manifest = read(first.runs / row["run_id"] / "manifest.json")
        assert manifest["execution"]["readout_mode"] == "gen"  # 기본값
    assert [row["run_id"] for row in ledger_rows(first.runs)] == [r["run_id"] for r in data["runs"]]
    assert data["ledger_head"] == ledger.ledger_head((first.runs / "ledger.tsv").read_bytes())
    assert (data["start_failures"], data["replaced"]) == ([], [])
    report = read(Path(data["out_dir"]) / "report.json")
    assert {run["arm"] for run in report["runs"]} == {"base", "ctx-full"}
    assert len(report["runs"]) == 4


def test_the_recorded_flags_are_the_ones_given(first, bench, f1, tmp_path):
    flags = read(first.folder("base") / "manifest.json")["environment"]["flags"]
    assert flags["--arms"] == "base,ctx-full"
    assert set(flags) <= set(records.VALUE_FLAG_ALLOWLIST) | set(records.BOOL_FLAG_ALLOWLIST)
    data = batch(bench, f1, tmp_path / "runs", *BASE, "--volume", "in", "--mode", "gen")
    flags = read(tmp_path / "runs" / data["runs"][0]["run_id"] / "manifest.json")["environment"]["flags"]
    assert (flags["--arms"], flags["--volume"]) == ("base", "in")
    assert (flags["--suite"], flags["--layer"], flags["--worlds"]) == ("tr1b", "S", "dev")


def test_carried_items_are_not_asked_again(first):
    run = first.folder("base")
    calls = calls_by_cell(run)
    moved = {(line["item_id"], line["tier"]) for line in CARRIED}
    for tier, items in ASKED.items():
        assert calls[tier] == [item for item in items if (item, tier) not in moved], tier
    assert doubles.lines(run / "carried.jsonl") == CARRIED
    result = read(run / "result.json")
    assert result["ledger_match"] is True and len(result["carried_sha256"]) == 64
    assert "carried.jsonl" not in records.read_done(run)["outputs"]  # DONE 뒤에 썼다


def test_ctx_full_carries_nothing(first):
    run = first.folder("ctx-full")
    assert calls_by_cell(run) == ASKED
    assert not (run / "carried.jsonl").exists()
    assert "carried_sha256" not in read(run / "result.json")


def test_only_plain_files_are_left_and_no_process(first):
    hashes, irregular = records.hash_outputs(first.results)
    assert irregular == [] and first.left == []
    assert "runs/ledger.tsv" in hashes
    # FCL_RESULTS_DIR이 있으면 모든 것이 그 아래다
    assert {name.split("/")[0] for name in hashes} == {"runs"}


def test_the_runtime_processes_never_see_the_world_or_gold_folder(first, f1):
    """(V0-19) 실제 명령의 runtime 프로세스 넷에서 본다. 봉투는 아래의 대역 시험이 본다."""
    whole = [seen for seen in first.seen.values() if len(seen) == 3]
    assert len(whole) == 4  # run마다 runtime 하나다
    for seen in whole:
        assert json.loads(seen["config"])["world"]["world_sha256"] == files.world_hash(f1)
        assert json.loads(seen["config"])["on_shutdown"] == "close"
        for name, body in seen.items():
            assert os.fsencode(f1) not in body and b"oracle" not in body, name


# 흉내 runtime. exec 없이 갈라진 복사본 하나와 exec한 자식 하나를 두고 그 pid를 알린다. 셋은 환경과 연 파일이
# 같고, 복사본은 인자까지 부모와 같다
FORKING_RUNTIME = """
import os, signal, subprocess, sys

role, config = sys.argv[2:]
if role == "parent" and (copy := os.fork()):
    again = [*sys.orig_argv[:-2], "child", config]
    child = subprocess.Popen(again, pass_fds=(int(os.path.basename(config)),))
    print(copy, child.pid, flush=True)
signal.pause()
"""


def test_a_forked_copy_of_a_runtime_is_not_taken_for_a_runtime(tmp_path):
    """runtime이 자식을 띄우는 순간을 멈춰 둔 것이다. runtime이 exec해 띄운 runtime은 센다."""
    mark = f"fcl-test-{uuid.uuid4().hex}"
    (tmp_path / "config").write_bytes(b"{}")
    with open(tmp_path / "config", "rb") as config:
        parent = subprocess.Popen(
            [sys.executable, "-c", FORKING_RUNTIME, "fcl.runtime.main", "parent",
             f"/proc/self/fd/{config.fileno()}"],
            env=with_mark(os.environ, mark), pass_fds=(config.fileno(),), stdout=subprocess.PIPE,
        )  # fmt: skip
    try:
        copy, child = map(int, parent.stdout.readline().split())
        with Watch(mark) as watch:
            wait_until(lambda: child in watch.seen)
        assert sorted(marked(mark)) == sorted([parent.pid, copy, child])  # 표지로는 셋이 걸린다
        assert set(watch.seen) == {parent.pid, child}
        assert sorted(runtimes(SimpleNamespace(mark=mark))) == sorted([parent.pid, child])
    finally:
        parent.kill()  # 스스로 끝나지 않는다. 부모가 먼저라 더 생기지 않는다
        parent.wait()
        for pid in marked(mark):
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
        parent.stdout.close()
        wait_until(lambda: marked(mark) == [])


@pytest.mark.parametrize("mode", ["choice-gen", "choice-pmi"])
def test_every_run_reads_in_the_given_mode(bench, f1, tmp_path, mode):
    data = batch(bench, f1, tmp_path / "runs", *BASE, "--volume", "in", "--mode", mode)
    (row,) = data["runs"]
    run = tmp_path / "runs" / row["run_id"]
    assert is_whole(row) and data["readout_mode"] == mode
    assert read(run / "manifest.json")["execution"]["readout_mode"] == mode
    assert read(run / "result.json")["mode"] == mode


def test_cells_over_the_limit_make_no_call_and_the_run_is_whole(bench, f1, tmp_path):
    """W 600에서 ex-f1의 문서 하나는 들고 둘은 넘는다. 넘은 칸의 문항은 모두 unavailable이다."""
    place = (*PLACE[:-1], "600")
    data = batch(bench, f1, tmp_path / "runs", "--arms", "ctx-full", *DOC, place=place)
    (row,) = data["runs"]
    run = tmp_path / "runs" / row["run_id"]
    kinds = Counter((r["tier"], r["response_kind"] == "unavailable")
                    for r in doubles.lines(run / "outputs/predictions.jsonl"))  # fmt: skip
    assert kinds == {("in", False): 1, ("near", True): 4, ("over2", True): 7}
    assert calls_by_cell(run) == {"in": ASKED["in"]}
    assert is_whole(row) and [r["status"] for r in ledger_rows(run.parent)] == ["OK"]


# --- (2) 옮기기의 나머지 ---------------------------------------------------------------------------------


@pytest.fixture(scope="session")
def twice(f1, tmp_path_factory) -> Path:
    """문서 렌더링의 첫 칸을 둘째 칸과 같게 고친 ex-f1: 문항의 집합도 누적 조각도 같다."""
    folder = Path(shutil.copytree(f1, tmp_path_factory.mktemp("twice") / "world"))
    cuts = files.read_cuts(folder / files.CUTS_FILE)
    cuts["doc"]["in"] = cuts["doc"]["near"]
    files.write_cuts(folder / files.CUTS_FILE, cuts)
    small, large = files.cell_key("doc", "in"), files.cell_key("doc", "near")
    items = []
    for item in files.read_items(folder / files.ITEMS_FILE):
        if large in item.valid_cells and small not in item.valid_cells:
            at = item.valid_cells.index(large)
            cells = (*item.valid_cells[:at], small, *item.valid_cells[at:])
            gold = {**item.gold_by_cell, small: item.gold_by_cell[large]}
            item = dataclasses.replace(item, valid_cells=cells, gold_by_cell=gold)
        items.append(item)
    files.write_items(folder / files.ITEMS_FILE, items)
    rewrite_manifest(folder)
    return folder


def test_a_cell_whose_items_could_all_be_carried_is_asked_again(bench, twice, tmp_path):
    data = batch(bench, twice, tmp_path / "runs", *BASE, "--volume", "in,near")
    (row,) = data["runs"]
    run = tmp_path / "runs" / row["run_id"]
    assert is_whole(row)
    assert calls_by_cell(run) == {"in": ASKED["near"], "near": ASKED["near"]}
    assert not (run / "carried.jsonl").exists()
    told = (Path(data["out_dir"]) / "report.md").read_text()
    assert [line for line in told.splitlines() if row["run_id"] in line and "near 칸" in line]


def test_an_edited_carried_line_makes_the_run_invalid(first, again, bench, f1):
    run = again / first.folder("base").name
    for name in SCORING:
        (run / name).unlink()
    (again / "ledger.tsv").unlink()
    path = run / "carried.jsonl"
    edited = path.read_text().replace(
        '"F1-q1","source_tier":"near"', '"F1-q1","source_tier":"in"')  # fmt: skip
    assert edited != path.read_text()
    path.write_text(edited)
    data = batch(bench, f1, again, *BASE, code=3)
    (row,) = data["runs"]
    assert (row["did"], row["ledger"]) == ("scored", "INVALID") and row["reason"]
    assert row["reason"] == "; ".join(read(run / "result.json")["invalid_reasons"])
    assert path.read_text() == edited  # 있는 기록은 덮지 않는다

    # (ㄱ) 다 된 INVALID run은 건너뛰지만 종료 코드는 그대로 0이 아니다
    before = doubles.tree(run)
    data = batch(bench, f1, again, *BASE, code=3)
    assert (data["runs"][0]["did"], data["runs"][0]["ledger"]) == ("skipped", "INVALID")
    assert doubles.tree(run) == before and len(ledger_rows(again)) == 1


# --- (3) 다시 부르기 ------------------------------------------------------------------------------------


def test_finished_runs_are_skipped(first, again, bench, f1):
    before = {name: body for name, body in doubles.tree(again).items() if ".report" not in name}
    done = bench.fcl(*asking(f1, bench.model, "--runs-dir", again, "--arms", "base,ctx-full"))
    assert (done.returncode, done.stderr) == (0, "")
    # 기본 출력은 표다
    for row in first.data["runs"]:
        (line,) = [line for line in done.stdout.splitlines() if row["run_id"] in line]
        assert line.split()[3:5] == ["skipped", "OK"]
    assert "start_failures" in done.stdout and first.data["ledger_head"] in done.stdout
    after = {name: body for name, body in doubles.tree(again).items() if ".report" not in name}
    assert after == before


@pytest.mark.parametrize("missing", [
    (), SCORING, ("carried.jsonl", *SCORING), ("score_meta.json",),
])  # fmt: skip
def test_a_closed_run_is_scored_and_gets_its_line_without_running(first, again, bench, f1, missing):
    """(ㄴ) `DONE`만 있거나, 결과는 있고 줄이 없다."""
    run = again / first.folder("base").name
    (again / "ledger.tsv").unlink()
    for name in missing:
        (run / name).unlink()
    args = (*BASE, "--phase", "Trial_2")
    data = batch(bench, f1, again, *args)
    assert data["runs"][0]["did"] == "scored" and is_whole(data["runs"][0])
    assert doubles.lines(run / "carried.jsonl") == CARRIED
    assert doubles.tree(run) == doubles.tree(first.folder("base"))  # 다시 돌지 않았다
    assert [(row["run_id"], row["phase"]) for row in ledger_rows(again)] == [(run.name, "Trial_2")]
    head = data["ledger_head"]
    data = batch(bench, f1, again, *args)
    assert (data["runs"][0]["did"], data["ledger_head"]) == ("skipped", head)


@pytest.mark.parametrize("score_file", ["intact", "stale", "missing"])
def test_an_ok_line_with_another_phase_is_refused_before_scoring(
    first, again, closed, bench, f1, monkeypatch, score_file,
):
    run = again / first.folder("base").name
    path = run / "score_meta.json"
    if score_file == "stale":
        path.write_bytes(b"{}")
    elif score_file == "missing":
        path.unlink()
    before, calls = doubles.tree(again), watch_scorer(monkeypatch)
    data = closed.run(*asking(f1, bench.model, "--runs-dir", again, *BASE, "--phase", "Trial_2"), code=3)
    (row,) = data["runs"]
    assert (row["run_id"], row["did"], row["ledger"]) == (run.name, "refused", "OK")
    assert row["reason"].startswith("LEDGER_MISMATCH") and "another phase" in row["reason"]
    assert calls == [] and data["out_dir"] is None
    assert doubles.tree(again) == before


def test_no_carried_file_is_made_when_nothing_is_carried(first, again, bench, f1):
    run = again / first.folder("ctx-full").name
    (again / "ledger.tsv").unlink()
    for name in SCORING:
        (run / name).unlink()
    data = batch(bench, f1, again, "--arms", "ctx-full", *DOC)
    assert is_whole(data["runs"][0]) and not (run / "carried.jsonl").exists()


def test_a_refused_line_is_told_each_time(first, again, bench, f1):
    """닫은 뒤에 산출물이 바뀐 run: 장부가 줄을 받지 않는다."""
    run = again / first.folder("base").name
    (again / "ledger.tsv").unlink()
    with open(run / "outputs/calls.jsonl", "ab") as stream:
        stream.write(b"{}\n")
    for _ in range(2):
        data = batch(bench, f1, again, *BASE, code=3)
        (row,) = data["runs"]
        assert row["ledger"] is None and "LEDGER_MISMATCH" in row["reason"]
        assert row["run_id"] in data["error"] and ledger_rows(again) == []


def test_a_line_of_another_result_is_told(first, again, bench, f1):
    run = again / first.folder("base").name
    result = read(run / "result.json")
    (run / "result.json").write_text(json.dumps(result, indent=1))
    data = batch(bench, f1, again, *BASE, code=3)
    assert "LEDGER_MISMATCH" in data["runs"][0]["reason"]
    assert len(ledger_rows(again)) == 4


def watch_scorer(monkeypatch) -> list[str]:
    """이 뒤로 부르는 `fcl-eval`의 하위 명령."""
    calls, evaluate = [], commands._evaluate

    def recorded(arguments, context):
        calls.append(arguments[0])
        return evaluate(arguments, context)

    monkeypatch.setattr(commands, "_evaluate", recorded)
    return calls


def _lose_the_carried(run, book):
    (run / "carried.jsonl").unlink()


def _shorten_the_carried(run, book):
    path = run / "carried.jsonl"
    path.write_bytes(b"".join(path.read_bytes().splitlines(keepends=True)[:-1]))


def _take_another_line(*columns):
    """다른 폴더의 같은 이름의 run의 줄. 결과의 hash는 같을 수 있다."""

    def take(run, book):
        rewrite_lines(book, lambda row: row["run_id"] == run.name and row.update(
            dict.fromkeys(columns, "a" * 64)))  # fmt: skip

    return take


_another_line = _take_another_line("manifest_sha256", "metrics_sha256")


@pytest.mark.parametrize(("damage", "says", "scored"), [
    (_lose_the_carried, "carried.jsonl", True), (_shorten_the_carried, "carried.jsonl", True),
    (_another_line, "manifest.json", True), (_take_another_line("manifest_sha256"), "manifest.json", True),
    (_take_another_line("metrics_sha256"), "metrics.jsonl", True),
    (_take_another_line("result_sha256"), "result.json", True), (_another_line, "manifest.json", False),
], ids=["no carried", "short carried", "another line", "another manifest", "another metrics",
        "another result", "another line, scored again"])  # fmt: skip
def test_a_scored_run_that_does_not_fit_its_records_is_not_skipped(
    first, again, closed, bench, f1, monkeypatch, damage, says, scored
):
    """채점한 뒤에 바뀐 기록과, 이 폴더의 것이 아닌 장부의 줄. 다시 채점하는 길에서도 줄을 견준다."""
    run, book = again / first.folder("base").name, again / "ledger.tsv"
    damage(run, book)
    if not scored:
        for name in SCORING:
            (run / name).unlink()
    calls, before = watch_scorer(monkeypatch), book.read_bytes()
    data = closed.run(*asking(f1, bench.model, "--runs-dir", again, *BASE), code=3)
    (row,) = data["runs"]
    assert (row["run_id"], row["did"]) == (run.name, "refused")
    assert row["reason"].startswith("LEDGER_MISMATCH") and says in row["reason"]
    assert calls == ([] if scored else ["score"])  # 보고서에 들지 않는다
    assert data["out_dir"] is None and book.read_bytes() == before


@pytest.mark.parametrize(("damage", "other_hash", "refused_file"), [
    pytest.param("missing", None, None, id="no-meta"),
    pytest.param("null", None, None, id="no-done-hash"),
    pytest.param("v1", None, None, id="earlier-meta"),
    pytest.param("bad meta", None, None, id="malformed-meta"),
    pytest.param("bad result", None, None, id="malformed-result"),
    pytest.param("null", "manifest_sha256", "manifest.json", id="another-manifest"),
    pytest.param("v1", "metrics_sha256", "metrics.jsonl", id="another-metrics"),
    pytest.param("v1", "result_sha256", "result.json", id="another-result"),
    pytest.param("changed DONE", None, "DONE", id="changed-DONE"),
    pytest.param("short carried", None, "carried.jsonl", id="short-carried-with-no-done-hash"),
])  # fmt: skip
def test_a_run_whose_line_fits_is_scored_again(
    first, again, closed, bench, f1, monkeypatch, damage, other_hash, refused_file
):
    original = first.folder("base")
    run, book = again / original.name, again / "ledger.tsv"
    path = run / "score_meta.json"
    meta = read(path)
    if damage == "missing":
        path.unlink()
    elif damage == "bad meta":
        path.write_bytes(b"{")
    elif damage == "bad result":
        (run / "result.json").write_bytes(b"{")
    elif damage == "changed DONE":
        mark = run / "DONE"
        mark.write_bytes(mark.read_bytes() + b"\n")
    else:
        if damage == "v1":
            meta["schema_version"] = "fcl.score-meta/v1"
        else:
            meta["done_sha256"] = None
        path.write_bytes(json_bytes(meta) + b"\n")
        if damage == "short carried":
            _shorten_the_carried(run, book)
    if other_hash:
        _take_another_line(other_hash)(run, book)

    calls = watch_scorer(monkeypatch)
    before, kept = book.read_bytes(), doubles.tree(run)
    data = closed.run(*asking(f1, bench.model, "--runs-dir", again, *BASE),
                      code=3 if refused_file else 0)  # fmt: skip
    (row,) = data["runs"]
    assert row["run_id"] == run.name and row["ledger"] == "OK"
    assert book.read_bytes() == before
    assert len(ledger_rows(again)) == len(ledger_rows(first.runs))
    if refused_file is None:
        assert row["did"] == "scored" and is_whole(row)
        assert calls == ["score", "report"] and data["out_dir"] is not None
        assert doubles.tree(run) == doubles.tree(original)
    else:
        assert row["did"] == "refused"
        assert row["reason"].startswith("LEDGER_MISMATCH") and refused_file in row["reason"]
        assert data["out_dir"] is None
        if other_hash == "result_sha256":
            assert calls == ["score"]
            assert doubles.tree(run) == doubles.tree(original)
        else:
            assert calls == [] and doubles.tree(run) == kept


@pytest.mark.parametrize("damage", [
    "none", "torn-result", "result-schema", "earlier-meta", "missing-check", "string-check",
    "derived-and-string-check", "upgrade",
])
def test_changed_done_precedes_a_score_format_recovery(
    first, again, closed, bench, f1, monkeypatch, damage
):
    original = first.folder("base")
    run, book = again / original.name, again / "ledger.tsv"
    result, meta_path, mark = (run / name for name in (*SCORING, "DONE"))
    meta = read(meta_path)
    assert meta["done_sha256"] == sha256_file(mark)
    if damage == "torn-result":
        result.write_bytes(b"{")
    elif damage == "result-schema":
        malformed = read(result)
        del malformed["grade"]
        result.write_bytes(json_bytes(malformed) + b"\n")
    elif damage == "earlier-meta":
        meta["schema_version"] = "fcl.score-meta/v1"
    elif damage in {"missing-check", "upgrade"}:
        assert meta["ledger_checks"].pop("made_texts") is True
    elif damage in {"string-check", "derived-and-string-check"}:
        meta["ledger_checks"]["made_texts"] = "true"
    meta_path.write_bytes(json_bytes(meta) + b"\n")
    if damage == "derived-and-string-check":
        path = run / "outputs/derived.jsonl"
        assert not path.exists()
        derived = {"kind": "context", "item_id": "F1-q2", "tier": "in",
                   "ask_index": 1, "parts": []}  # fmt: skip
        path.write_bytes(json_bytes(derived) + b"\n")
        done = read(mark)
        done["outputs"]["outputs/derived.jsonl"] = sha256_file(path)
        mark.write_bytes(json_bytes(done) + b"\n")
    elif damage != "upgrade":
        mark.write_bytes(mark.read_bytes() + b"\n")

    upgrade = damage == "upgrade"
    assert (meta["done_sha256"] == sha256_file(mark)) is upgrade
    calls = watch_scorer(monkeypatch)
    before, kept = book.read_bytes(), doubles.tree(run)
    data = closed.run(*asking(f1, bench.model, "--runs-dir", again, *BASE), code=0 if upgrade else 3)
    (row,) = data["runs"]
    assert row["run_id"] == run.name and book.read_bytes() == before
    if upgrade:
        assert row["did"] == "scored" and is_whole(row)
        assert calls == ["score", "report"] and data["out_dir"] is not None
        assert doubles.tree(run) == doubles.tree(original)
    else:
        assert row["did"] == "refused" and row["reason"].startswith("LEDGER_MISMATCH")
        assert "DONE" in row["reason"]
        assert calls == [] and data["out_dir"] is None
        assert doubles.tree(run) == kept


@pytest.mark.parametrize("version", ["earlier", "torn"])
@pytest.mark.parametrize("damage", [_lose_the_carried, _shorten_the_carried], ids=["gone", "short"])
def test_changed_carried_precedes_a_meta_format_recovery(
    first, again, closed, bench, f1, monkeypatch, version, damage
):
    run, book = again / first.folder("base").name, again / "ledger.tsv"
    path = run / "score_meta.json"
    meta = read(path)
    assert meta["done_sha256"] == sha256_file(run / "DONE")
    assert read(run / "result.json")["carried_sha256"] == sha256_file(run / "carried.jsonl")
    if version == "earlier":
        meta["schema_version"] = "fcl.score-meta/v1"
        path.write_bytes(json_bytes(meta) + b"\n")
    else:
        path.write_bytes(b"{")
    damage(run, book)
    calls = watch_scorer(monkeypatch)
    before, kept = book.read_bytes(), doubles.tree(run)
    data = closed.run(*asking(f1, bench.model, "--runs-dir", again, *BASE), code=3)
    (row,) = data["runs"]
    assert (row["run_id"], row["did"]) == (run.name, "refused")
    assert row["reason"].startswith("LEDGER_MISMATCH") and "carried.jsonl" in row["reason"]
    assert calls == [] and data["out_dir"] is None
    assert book.read_bytes() == before and doubles.tree(run) == kept


def test_a_score_made_again_can_disprove_question_match(first, again, closed, bench, f1, monkeypatch):
    run = again / first.folder("base").name
    path, mark = run / "score_meta.json", run / "DONE"
    raw = run / "outputs/calls.jsonl"
    calls = doubles.lines(raw)
    answer = next(line for line in calls if line["call_kind"] == "generate")
    answer["text"] += " altered"
    raw.write_bytes(b"".join(json_bytes(line) + b"\n" for line in calls))
    done = read(mark)
    done["outputs"]["outputs/calls.jsonl"] = sha256_file(raw)
    mark.write_bytes(json_bytes(done) + b"\n")
    meta = {**read(path), "schema_version": "fcl.score-meta/v1", "done_sha256": sha256_file(mark)}
    path.write_bytes(json_bytes(meta) + b"\n")
    book, result = again / "ledger.tsv", run / "result.json"
    before = book.read_bytes(), result.read_bytes()

    invoked = watch_scorer(monkeypatch)
    data = closed.run(*asking(f1, bench.model, "--runs-dir", again, *BASE), code=3)
    (row,) = data["runs"]
    assert (row["did"], row["ledger"], row["question_match"]) == ("scored", "OK", False)
    assert invoked == ["score", "report"]
    assert (book.read_bytes(), result.read_bytes()) == before


def test_a_failed_line_is_not_used_for_a_scored_run(first, again, closed, bench, f1, monkeypatch):
    run, book = again / first.folder("base").name, again / "ledger.tsv"
    rewrite_lines(book, lambda row: row["run_id"] == run.name and row.update(
        status="FAILED", task_score=None))  # fmt: skip
    calls, before = watch_scorer(monkeypatch), doubles.tree(again)
    data = closed.run(*asking(f1, bench.model, "--runs-dir", again, *BASE), code=3)
    (row,) = data["runs"]
    assert (row["did"], row["ledger"]) == ("refused", "FAILED")
    assert "LEDGER_MISMATCH" in row["reason"] and "DONE" in row["reason"]
    assert calls == [] and data["out_dir"] is None
    assert doubles.tree(again) == before


def test_runs_that_were_not_touched_are_skipped_without_a_runtime_or_the_scorer(
    again, closed, bench, f1, monkeypatch
):
    calls = watch_scorer(monkeypatch)
    data = closed.run(*asking(f1, bench.model, "--runs-dir", again, "--arms", "base,ctx-full"))
    assert [row["did"] for row in data["runs"]] == ["skipped"] * 4 and all(map(is_whole, data["runs"]))
    assert calls == ["report"]


@pytest.mark.parametrize("value", [False, None])
@pytest.mark.parametrize("name", ["stream_match", "question_match"])
def test_a_score_meta_only_comparison_edit_with_stale_proof_is_refused(
    first, again, closed, bench, f1, name, value, monkeypatch
):
    """score_meta만 바꾸고 비교 proof를 유지하면 값은 신뢰하지 않고 보고서를 만들지 않는다."""
    run = again / first.folder("base").name
    path = run / "score_meta.json"
    proof = run / integrity.SCORE_COMPARISONS_FILE
    proof_before = proof.read_bytes()
    meta = read(path)
    meta[name] = value
    meta["evidence_eligible"] = False
    meta["evidence_blockers"].append(name)
    if value is False and name == "stream_match":
        meta["stream_difference"] = {"kind": "piece", "tier": "in", "position": 1}
    if value is False and name == "question_match":
        meta["question_difference"] = {"kind": "answer", "item_id": "F1-q2", "tier": "in"}
    path.write_text(json.dumps(meta))
    book = again / "ledger.tsv"
    before, kept = book.read_bytes(), doubles.tree(run)
    calls = watch_scorer(monkeypatch)
    data = closed.run(*asking(f1, bench.model, "--runs-dir", again, *BASE), code=3)
    (row,) = data["runs"]
    assert (row["run_id"], row["did"], row["ledger"]) == (run.name, "refused", "OK")
    assert row[name] is None and row["reason"].startswith("LEDGER_MISMATCH")
    assert calls == [] and data["out_dir"] is None
    assert book.read_bytes() == before and doubles.tree(run) == kept
    assert proof.read_bytes() == proof_before


def test_a_legacy_matching_score_without_comparison_sha_keeps_its_weight_blocker(
    first, again, closed, bench, f1, monkeypatch
):
    run = again / first.folder("base", "doc").name
    proof = run / integrity.SCORE_COMPARISONS_FILE
    proof.unlink()
    meta = read(run / "score_meta.json")
    assert meta["weights_origin"] == "random-init"
    assert "weights_origin" in meta["evidence_blockers"]

    calls = watch_scorer(monkeypatch)
    data = closed.run(*asking(f1, bench.model, "--runs-dir", again, *BASE))
    (row,) = data["runs"]
    assert (row["did"], row["stream_match"], row["question_match"]) == ("skipped", True, True)
    assert (row["evidence_eligible"], row["rehearsal"]) == (False, True)
    assert calls == ["report"]
    assert not proof.exists()


def patch_cell_requests(monkeypatch, alter):
    original = eval_cmd.worlds.cell_requests

    def patched(*args, **options):
        for op, payload in original(*args, **options):
            yield alter(op, payload)

    monkeypatch.setattr(eval_cmd.worlds, "cell_requests", patched)


def test_a_legacy_ctx_full_doc_question_edit_is_refused_against_the_world(
    cli, bench, f1, monkeypatch
):
    found = cli()
    found.link = transport.PipeLink()
    found.environ["PYTHONPATH"] = str(bench.code)
    runs = found.root / "runs"
    args = asking(f1, bench.model, "--runs-dir", runs, "--arms", "ctx-full", *DOC)
    changed = []

    def alter_question(op, payload):
        if op == "ask" and payload.get("item_id") == "F1-q2" and not changed:
            body = {**payload, "question": payload["question"] + "."}
            changed.append(body["question"])
            return op, body
        return op, payload

    patch_cell_requests(monkeypatch, alter_question)
    scored = found.run(*args, code=3)
    (scored_row,) = scored["runs"]
    run = runs / scored_row["run_id"]
    assert changed and scored_row["did"] == "ran"
    assert scored_row["question_match"] is False
    meta_path = run / "score_meta.json"
    meta = read(meta_path)
    assert meta["question_difference"] is not None
    meta["question_match"] = True
    meta["question_difference"] = None
    meta["evidence_blockers"] = [
        blocker for blocker in meta["evidence_blockers"] if blocker != "question_match"
    ]
    meta["evidence_eligible"] = not meta["evidence_blockers"]
    assert "weights_origin" in meta["evidence_blockers"]
    meta_path.write_bytes(json_bytes(meta) + b"\n")
    (run / integrity.SCORE_COMPARISONS_FILE).unlink(missing_ok=True)

    calls = watch_scorer(monkeypatch)
    refused = found.run(*args, code=3)
    (row,) = refused["runs"]
    assert row["did"] == "refused" and row["reason"].startswith("LEDGER_MISMATCH")
    assert calls == []


def test_a_legacy_base_obs_stream_edit_after_piece_swap_is_refused(
    cli, bench, f1, monkeypatch
):
    found = cli()
    found.link = transport.PipeLink()
    found.environ["PYTHONPATH"] = str(bench.code)
    runs = found.root / "runs"
    args = asking(
        f1, bench.model, "--runs-dir", runs, "--arms", "base", "--rendering", "obs",
        "--volume", "in,near,over2",
    )
    swaps = []

    def swap_near(op, payload):
        if op == "experience_add" and "reopen" not in payload and not swaps:
            pieces = list(payload["pieces"])
            assert len(pieces) >= 3
            pieces[1], pieces[2] = pieces[2], pieces[1]
            swaps.append(True)
            return op, {**payload, "pieces": pieces}
        return op, payload

    patch_cell_requests(monkeypatch, swap_near)
    scored = found.run(*args, code=3)
    (scored_row,) = scored["runs"]
    run = runs / scored_row["run_id"]
    assert swaps == [True] and scored_row["stream_match"] is False
    meta_path = run / "score_meta.json"
    meta = read(meta_path)
    assert meta["stream_difference"] is not None
    meta["stream_match"] = True
    meta["stream_difference"] = None
    meta["evidence_blockers"] = [
        blocker for blocker in meta["evidence_blockers"] if blocker != "stream_match"
    ]
    meta["evidence_eligible"] = not meta["evidence_blockers"]
    assert "weights_origin" in meta["evidence_blockers"]
    meta_path.write_bytes(json_bytes(meta) + b"\n")
    (run / integrity.SCORE_COMPARISONS_FILE).unlink(missing_ok=True)

    calls = watch_scorer(monkeypatch)
    refused = found.run(*args, code=3)
    (row,) = refused["runs"]
    assert row["did"] == "refused" and row["reason"].startswith("LEDGER_MISMATCH")
    assert calls == []


def test_reuse_note_uses_the_meta_returned_by_the_world_checker(
    first, again, closed, bench, f1, monkeypatch
):
    run = again / first.folder("base", "obs").name
    saved = read(run / "score_meta.json")
    assert saved["stream_match"] is True and saved["question_match"] is True
    (run / integrity.SCORE_COMPARISONS_FILE).unlink()
    original = eval_cmd.check_scored_with_done
    checked = []

    def changed_verified(run_record, **proof):
        checked.append(proof)
        result, meta, done = original(run_record, **proof)
        if run_record.run_id == run.name:
            meta = {**meta, "stream_match": None, "question_match": False}
        return result, meta, done

    monkeypatch.setattr(eval_cmd, "check_scored_with_done", changed_verified)
    calls = watch_scorer(monkeypatch)
    data = closed.run(*asking(f1, bench.model, "--runs-dir", again, "--arms", "base", "--rendering", "obs"),
                      code=3)  # fmt: skip
    (row,) = data["runs"]
    assert (row["did"], row["stream_match"], row["question_match"]) == ("skipped", None, False)
    assert checked[0]["oracle_dir"] == f1 / "oracle"
    assert checked[0]["tokenizer"] is None
    assert checked[0]["seal_file"] is None and checked[0]["expected_seal"] is None
    assert calls == ["report"]


def test_sealed_reuse_checks_comparisons_with_the_given_seal(
    cli, f1, seal_file, tmp_path, monkeypatch
):
    world = sealed_world(f1, tmp_path / "sealed")
    found = cli()
    given = ("--seal-file", seal_file, "--expected-seal", BODY_SHA256)
    args = wanted(found, world, *given, *DOC, "--volume", "in", split="sealed")
    (started,) = found.run(*args, code=3)["runs"]
    assert started["ledger"] == "INVALID"

    original = eval_cmd.check_scored_with_done
    checked = []

    def record_proof(run_record, **proof):
        checked.append(proof)
        return original(run_record, **proof)

    monkeypatch.setattr(eval_cmd, "check_scored_with_done", record_proof)
    (reused,) = found.run(*args, code=3)["runs"]
    assert reused["did"] == "skipped"
    assert checked[0]["oracle_dir"] == world / "oracle"
    assert checked[0]["seal_file"] == seal_file
    assert checked[0]["expected_seal"] == BODY_SHA256


def runtimes(bench: Bench) -> list[int]:
    found = []
    for pid in marked(bench.mark):
        with contextlib.suppress(OSError):
            if runtime_argv(pid) is not None:
                found.append(pid)
    return found


@pytest.mark.parametrize("with_the_command", [False, True])
def test_a_run_whose_runtime_was_killed_is_replaced(bench, first, f1, tmp_path, with_the_command):
    """(ㄷ) 봉인한 뒤에 runtime만 죽었거나, 명령도 함께 죽었다."""
    runs, name = tmp_path / "runs", first.folder("base").name
    phase = ("--phase", "Trial_2")
    asked = asking(f1, bench.model, "--arms", "base,ctx-full", *DOC, "--runs-dir", runs, "--json", *phase)
    child = subprocess.Popen(
        [str(clean_tree.VENV_BIN / "fcl"), *map(str, asked)], cwd=bench.code, text=True,
        env=with_mark(clean_tree.environ(bench.code), bench.mark), stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )  # fmt: skip
    try:
        until = time.monotonic() + 60
        while not (runs / name / "events.jsonl").exists():
            assert time.monotonic() < until and child.poll() is None
            time.sleep(0.002)
        (pid,) = runtimes(bench)
        os.kill(pid, signal.SIGSTOP)
        assert not (runs / name / "DONE").exists()
        if with_the_command:
            child.kill()
            child.wait()
        os.kill(pid, signal.SIGKILL)
        out, _ = child.communicate(timeout=120)
    finally:
        child.kill()
        child.wait()
    if with_the_command:
        wait_until(lambda: marked(bench.mark) == [])
        assert ledger_rows(runs) == []
    else:  # 그 run은 FAILED이고 다음 run은 돈다
        assert child.returncode == 1
        killed, other = json.loads(out)["runs"]
        assert (killed["run_id"], killed["ledger"], killed["status"]) == (name, "FAILED", None)
        assert killed["reason"] and is_whole(other)
    kept = doubles.tree(runs / name)

    for did in ("ran", "skipped"):
        data = batch(bench, f1, runs, *BASE, *phase)
        (row,) = data["runs"]
        assert (row["run_id"], row["did"]) == (f"{name}-2", did) and is_whole(row)
        assert data["replaced"] == [{"run_id": name, "ledger": "FAILED"}]
        lined = Counter((r["run_id"], r["status"]) for r in ledger_rows(runs) if r["arm"] == "base")
        assert lined == {(name, "FAILED"): 1, (f"{name}-2", "OK"): 1}
        assert {r["phase"] for r in ledger_rows(runs)} == {"Trial_2"}
    before = doubles.tree(runs)
    data = batch(bench, f1, runs, *BASE, "--phase", "Other", code=3)
    (row,) = data["runs"]
    assert (row["run_id"], row["did"], row["ledger"]) == (name, "refused", "FAILED")
    assert row["reason"].startswith("LEDGER_MISMATCH") and "another phase" in row["reason"]
    assert doubles.tree(runs) == before
    assert doubles.tree(runs / name) == kept  # 폴더는 그대로 둔다


@pytest.mark.parametrize(("kind", "code", "error"), [
    ("only the manifest", 1, errors.INTERNAL), ("another manifest", 3, errors.LEDGER_MISMATCH),
])  # fmt: skip
def test_a_run_whose_seal_cannot_be_checked_waits_for_a_person(
    first, bench, f1, tmp_path, kind, code, error
):
    """(ㄷ) 봉인을 확인할 수 없는 run에는 줄이 없다. 사람이 치울 때까지 종료 코드가 0이 아니다.

    첫 이벤트를 쓰기 앞에 죽은 것은 오류이고, 봉인한 값과 다른 manifest는 어긋난 기록이다.
    """
    source, runs = first.folder("base"), tmp_path / "runs"
    run = runs / source.name
    run.mkdir(parents=True)
    shutil.copy(source / "manifest.json", run)
    if kind == "another manifest":
        started = (source / "events.jsonl").read_bytes().splitlines(keepends=True)[0]
        (run / "events.jsonl").write_bytes(started)
        os.chmod(run / "manifest.json", 0o600)
        with open(run / "manifest.json", "ab") as stream:
            stream.write(b"\n")
    kept = doubles.tree(run)
    for did in ("ran", "skipped"):
        data = batch(bench, f1, runs, *BASE, code=code)
        (failure,) = data["start_failures"]
        assert failure == {"run_id": run.name, "code": error, "reason": "봉인을 확인할 수 없는 run"}
        (row,) = data["runs"]
        assert (row["run_id"], row["did"]) == (f"{run.name}-2", did) and is_whole(row)
        assert [r["run_id"] for r in ledger_rows(runs)] == [f"{run.name}-2"]
        assert doubles.tree(run) == kept
    shutil.rmtree(run)
    data = batch(bench, f1, runs, *BASE)
    assert data["runs"][0]["run_id"] == f"{run.name}-2" and data["start_failures"] == []


def test_a_suspended_run_is_left_alone(first, bench, f1, tmp_path):
    runs, name = tmp_path / "runs", first.folder("base").name
    state = tmp_path / "state"
    bench.ok("session", "start", "--group", "transformer", "--base", TINY, "--arm", "base", "--state",
             state, "--model-dir", bench.model, *PLACE, "--runs-dir", runs, "--run-id", name,
             "--world-dir", f1, *DOC)  # fmt: skip
    bench.ok("session", "stop", "--state", state)
    kept = doubles.tree(runs)
    data = batch(bench, f1, runs, *BASE, code=1)
    (failure,) = data["start_failures"]
    assert (failure["run_id"], failure["reason"]) == (name, "중단된 run")
    assert data["runs"] == [] and doubles.tree(runs) == kept


def test_a_run_of_another_command_is_left_alone(first, again, bench, f1):
    """그 run을 띄운 명령이 아직 있으면(통신 폴더의 잠금) 죽은 run으로 보지 않는다."""
    run = again / first.folder("base").name
    (again / "ledger.tsv").unlink()
    (run / "DONE").unlink()
    kept = doubles.tree(run)
    with open(again / f"{run.name}.state.cli/lock", "rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = batch(bench, f1, again, *BASE, code=1)
    assert [failure["run_id"] for failure in data["start_failures"]] == [run.name]
    assert (data["runs"], ledger_rows(again), doubles.tree(run)) == ([], [], kept)


def test_a_run_alive_on_another_state_folder_is_left_alone(first, bench, f1, tmp_path):
    """낱 명령의 세션이 같은 run id로 살아 있다. 상태 폴더는 묶음이 보는 자리에 없다."""
    runs, name = tmp_path / "runs", first.folder("ctx-full").name
    state = tmp_path / "elsewhere/state"
    asked = ("--arms", "ctx-full", *DOC)
    bench.ok("session", "start", "--group", "transformer", "--base", TINY, "--arm", "ctx-full", "--state",
             state, "--model-dir", bench.model, *PLACE, "--runs-dir", runs, "--run-id", name,
             "--world-dir", f1, *DOC, "--on-stop", "close")  # fmt: skip
    kept = doubles.tree(runs)
    data = batch(bench, f1, runs, *asked, code=1)
    (failure,) = data["start_failures"]
    assert (failure["run_id"], failure["reason"]) == (name, "다른 프로세스가 돌고 있는 run")
    assert (data["runs"], data["replaced"], data["ledger_head"]) == ([], [], None)
    assert doubles.tree(runs) == kept  # 장부도 둘째 run도 없다

    for _ in ASKED:
        bench.ok("experience", "add", "--session-file", f1 / "learner/stream.doc.jsonl", "--state", state)
        bench.ok("experience", "close", "--state", state)
        bench.ok("task", "--set", f1 / "learner/questions.gen.jsonl", "--state", state)
    bench.ok("session", "stop", "--state", state)
    (row,) = batch(bench, f1, runs, *asked)["runs"]
    assert (row["run_id"], row["did"]) == (name, "scored") and is_whole(row)
    assert [(r["run_id"], r["status"]) for r in ledger_rows(runs)] == [(name, "OK")]
    assert not (runs / f"{name}-2").exists() and marked(bench.mark) == []


@contextlib.contextmanager
def locking(path: Path):
    """그 파일이나 폴더의 잠금을 쥔 동안."""
    fd = os.open(path, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def test_how_long_the_batch_waits_for_a_run_that_is_ending(tmp_path, monkeypatch):
    """죽은 runtime의 잠금은 차례로 풀린다: 상태 폴더의 것을 기다렸으면 run 폴더의 것도 기다린다."""
    attempt = eval_cmd.Attempt(SimpleNamespace(name="r1"), tmp_path)
    attempt.folder.mkdir()
    attempt.state.mkdir()
    (attempt.state / "lock").touch()
    assert not eval_cmd._is_going_on(attempt)
    held, slept = contextlib.ExitStack(), []
    state = held.enter_context(contextlib.ExitStack())
    state.enter_context(locking(attempt.state / "lock"))
    held.enter_context(locking(attempt.folder))

    def sleep(_):
        slept.append(len(slept))
        if len(slept) == 2:
            state.close()
        if len(slept) == 4:
            held.close()

    monkeypatch.setattr(eval_cmd.time, "sleep", sleep)
    assert not eval_cmd._is_going_on(attempt)
    assert len(slept) == 4

    slept.clear()
    with locking(attempt.folder):  # 기다린 적이 없으면 한 번만 본다
        assert eval_cmd._is_going_on(attempt)
    assert slept == []
    monkeypatch.setattr(eval_cmd, "_ORPHAN_LIMIT", 0.0)
    with locking(attempt.state / "lock"):
        assert eval_cmd._is_going_on(attempt)


def name_of(found: Cli, monkeypatch, *argv) -> str:
    """그 요청의 run id. 아무것도 돌지 않는다."""
    seen = []
    with monkeypatch.context() as patch:
        patch.setattr(eval_cmd._Batch, "one", lambda self, job: seen.append(job.name))
        found.run(*argv)
    (name,) = seen
    return name


@pytest.mark.parametrize("lined", [False, True], ids=["no line", "a FAILED line"])
def test_a_dead_run_of_another_request_is_not_replaced(cli, f1, monkeypatch, lined):
    """이 요청의 run id를 이름으로 쓰고 다른 arm으로 돌다 죽었다."""
    found = cli()
    asked = wanted(found, f1, *DOC, base=SEALED_DOUBLE)
    name = name_of(found, monkeypatch, *asked)
    found.start("--world-dir", f1, *DOC, arm="ctx-full", base=SEALED_DOUBLE, run_id=name)
    os.kill(found.link.pid(found.state()), signal.SIGKILL)
    found.link.end(found.state())
    runs, run = found.root / "runs", found.run_dir(name)
    if lined:  # 다른 요청이 붙인 줄이 있어도 어긋난 기록이다
        append = ("ledger", "append", "--run-dir", run, "--ledger", runs / "ledger.tsv", "--failed", "x")
        commands._evaluate(append, commands.Context(found.link, found.environ, ()))
    kept = doubles.tree(runs)
    for _ in range(2):
        data = found.run(*asked, code=3)
        (row,) = data["runs"]
        assert (row["run_id"], row["did"]) == (name, "refused")
        assert row["reason"].startswith("LEDGER_MISMATCH") and "another arm than" in row["reason"]
        assert (data["replaced"], data["start_failures"]) == ([], [])
        assert doubles.tree(runs) == kept
    assert [r["status"] for r in ledger_rows(runs)] == ["FAILED"] * lined


@pytest.mark.parametrize(("same", "ended", "code"), [
    pytest.param(False, False, 3, id="another-dead"),
    pytest.param(True, False, 1, id="same-dead"),
    pytest.param(False, True, 3, id="another-ended"),
])  # fmt: skip
def test_a_refused_start_does_not_bury_another_request(cli, f1, monkeypatch, same, ended, code):
    found, sealed, released = cli(), [], []
    runs = found.root / "runs"

    @contextlib.contextmanager
    def launch_refusing(state, launch):
        def refuse(op, payload):
            assert op == "session_start"
            run = Path(payload["run_dir"])
            assert not run.exists()
            entrant = {**payload, "state_dir": str(state.with_name("other"))}
            if not same:
                entrant["arm"] = "ctx-full"
            with doubles.running(config=RunConfig.from_record(launch.config)) as other:
                other.ok("session_start", entrant)
                if ended:
                    other.ok("shutdown")
            sealed.append((run, doubles.tree(run)))
            raise errors.ContractError(errors.BAD_REQUEST, "the start was refused")

        yield SimpleNamespace(call=refuse)

    monkeypatch.setattr(found.link, "launch", launch_refusing)
    monkeypatch.setattr(found.link, "end", released.append)
    data = found.run(*wanted(found, f1, *DOC), code=code)
    ((run, before),), (row,) = sealed, data["runs"]
    assert released == [run.with_suffix(".state")]
    assert row["run_id"] == run.name and data["replaced"] == []
    assert (run / "DONE").exists() == ended and doubles.tree(run) == before
    if same:
        assert (row["did"], row["ledger"]) == ("ran", "FAILED")
        assert "the start was refused" in row["reason"]
        assert [(line["run_id"], line["status"]) for line in ledger_rows(runs)] == [(run.name, "FAILED")]
    else:
        assert (row["did"], row["ledger"]) == ("refused", None)
        assert row["reason"].startswith("LEDGER_MISMATCH") and "another arm than" in row["reason"]
        assert not (runs / "ledger.tsv").exists()


@pytest.mark.parametrize("status", ["OK", "INVALID"])
def test_a_scored_run_that_lost_its_end_mark_is_not_replaced(first, again, closed, bench, f1, status):
    """죽은 run이 아니다: 장부에 채점한 줄이 있다."""
    run, book = again / first.folder("base").name, again / "ledger.tsv"
    if status == "INVALID":
        rewrite_lines(book, lambda row: row["run_id"] == run.name and row.update(
            status="INVALID", task_score=None))  # fmt: skip
    (run / "DONE").unlink()
    kept = doubles.tree(again)
    for _ in range(2):
        data = closed.run(*asking(f1, bench.model, "--runs-dir", again, *BASE), code=3)
        (failure,) = data["start_failures"]
        assert failure == {
            "run_id": run.name, "code": errors.LEDGER_MISMATCH, "reason": "채점된 run의 DONE이 없다"
        }  # fmt: skip
        assert (data["runs"], data["replaced"]) == ([], []) and doubles.tree(again) == kept


@pytest.mark.parametrize("scored", [False, True], ids=["only DONE", "scored"])
def test_an_end_mark_that_cannot_be_read_is_told_each_time(first, again, closed, bench, f1, scored):
    run, book = again / first.folder("base").name, again / "ledger.tsv"
    if not scored:
        book.unlink()
        for name in SCORING:
            (run / name).unlink()
    (run / "DONE").write_bytes(b"{")
    before = book.read_bytes() if scored else None
    for _ in range(2):
        data = closed.run(*asking(f1, bench.model, "--runs-dir", again, *BASE), code=3)
        (row,) = data["runs"]
        assert row["run_id"] == run.name and "DONE cannot be read" in row["reason"]
        assert (data["replaced"], data["start_failures"], data["out_dir"]) == ([], [], None)
        assert (book.read_bytes() if book.exists() else None) == before


def test_the_number_of_a_run_that_was_cleared_away_is_not_used_again(first, bench, f1, tmp_path):
    """앞의 두 run의 폴더는 치웠고 장부의 줄만 있다."""
    runs, name = tmp_path / "runs", first.folder("base").name
    runs.mkdir()
    (line,) = [row for row in ledger_rows(first.runs) if row["run_id"] == name]
    del line["prev_row_sha256"]
    died = {**line, "status": "FAILED", "task_score": None, "result_sha256": None}
    book = ledger.append_ledger(ledger.append_ledger(b"", died), {**line, "run_id": f"{name}-2"})
    (runs / "ledger.tsv").write_bytes(book)
    (row,) = batch(bench, f1, runs, *BASE)["runs"]
    assert (row["run_id"], row["did"]) == (f"{name}-3", "ran") and is_whole(row)
    after = (runs / "ledger.tsv").read_bytes()
    assert after.startswith(book) and len(ledger_rows(runs)) == 3
    assert not (runs / name).exists() and not (runs / f"{name}-2").exists()


def test_a_run_the_runtime_refuses_to_start_is_listed(bench, f1, tmp_path):
    """(ㄹ) 소형 모델의 최대 context보다 큰 W다. 봉인하기 전에 거부되고 줄이 없다."""
    place = (*PLACE[:-1], "999999")
    data = batch(bench, f1, tmp_path / "runs", "--arms", "base,ctx-full", *DOC, place=place, code=1)
    failures = data["start_failures"]
    assert [failure["code"] for failure in failures] == [errors.BAD_REQUEST] * 2
    assert [f["run_id"].rpartition("-")[0] for f in failures] == ["base-doc", "ctx-full-doc"]
    assert all("served_w" in failure["reason"] for failure in failures)
    assert (data["runs"], data["ledger_head"]) == ([], None)
    assert ledger_rows(tmp_path / "runs") == []


def test_a_run_over_its_budget_is_closed_and_scored_invalid(bench, f1, tmp_path):
    budget = tmp_path / "budget.json"
    budget.write_text('{"calls": 2}')
    runs = tmp_path / "runs"
    args = (*BASE, "--budget-file", budget)
    data = batch(bench, f1, runs, *args, "--phase", "Trial_2", code=3)
    (row,) = data["runs"]
    assert (row["did"], row["ledger"]) == ("ran", "INVALID") and row["reason"]
    run = runs / row["run_id"]
    assert records.read_done(run)["status"] == "INVALID"

    # (ㄱ) DONE이 INVALID이고 결과와 장부 줄이 있는 run: 건너뛰어도 목록에 남고 종료 코드는 0이 아니다
    assert all((run / name).exists() for name in SCORING) and len(ledger_rows(runs)) == 1
    before = doubles.tree(run)
    again = batch(bench, f1, runs, *args, "--phase", "Trial_2", code=3)
    (skipped,) = again["runs"]
    assert (skipped["run_id"], skipped["did"], skipped["ledger"]) == (run.name, "skipped", "INVALID")
    assert again["ledger_head"] == data["ledger_head"] and doubles.tree(run) == before
    assert [(r["run_id"], r["status"], r["phase"]) for r in ledger_rows(runs)] == [
        (run.name, "INVALID", "Trial_2")
    ]
    before = doubles.tree(runs)
    refused = batch(bench, f1, runs, *args, "--phase", "Other", code=3)
    (wrong,) = refused["runs"]
    assert (wrong["run_id"], wrong["did"], wrong["ledger"]) == (run.name, "refused", "INVALID")
    assert wrong["reason"].startswith("LEDGER_MISMATCH") and "another phase" in wrong["reason"]
    assert doubles.tree(runs) == before


def test_the_run_id_is_made_from_the_request(closed, f1, twice, monkeypatch):
    """요청의 항목 하나만 달라도 다른 run id다. 같은 요청은 늘 같은 run id다."""
    seen = []

    def one(self, job):
        seen.append(job.name)

    monkeypatch.setattr(eval_cmd._Batch, "one", one)
    budget = closed.root / "budget.json"
    budget.write_text('{"calls": 100}')

    def name(*extra, world=f1, arms="base", rendering="doc", **options) -> str:
        seen.clear()
        closed.run(*asking(world, closed.root / "model", "--runs-dir", closed.root / "runs", "--arms",
                           arms, "--rendering", rendering, *extra, **options))  # fmt: skip
        return seen[0]

    def placed(at, value):
        return (*PLACE[:at], value, *PLACE[at + 1 :])

    def name_with_world_field(**changes):
        world_config = eval_cmd.worlds.World.config

        def one_field(world, rendering, cells):
            config = world_config(world, rendering, cells)
            return {**config, "world": {**config["world"], **changes}}

        # 분할과 봉인의 값만 따로 바꾼다. 세계를 다시 봉인하면 seed도 달라진다.
        with monkeypatch.context() as patch:
            patch.setattr(eval_cmd.worlds.World, "config", one_field)
            return name()

    def like(folder, **changes) -> Path:
        """내용은 `dated`와 같고 manifest의 그 항목만 다른 세계."""
        world = Path(shutil.copytree(f1, closed.root / folder))
        seed = derive_sealed_seed(BODY_SHA256, 3)  # 봉인한 세계의 seed는 봉인에서 나온다
        rewrite_manifest(world, seed=seed, **{"tokenizer": {"id": "t", "sha256": "1" * 64}, **changes})
        assert files.world_hash(world) == files.world_hash(f1)
        return world

    seal = closed.root / "seal.json"
    write_seal(seal)
    sealed = like("sealed", split="sealed", seal={"manifest_sha256": BODY_SHA256, "index": 3})
    given = ("--seal-file", seal, "--expected-seal", BODY_SHA256)
    revision = f"{TINY}@{'c' * 40}"
    names = [
        name(world=like("dated")), name(*given, world=sealed, split="sealed"),
        name(world=like("train-tokenizer", tokenizer={"id": "t", "sha256": "2" * 64})),
        name(world=like("generator", generator_version="another")),
        name(), name(world=twice), name(arms="ctx-full"), name(rendering="obs"), name(base=DOUBLE),
        name(base=revision), name("--volume", "in,near"), name("--mode", "choice-gen"),
        name("--harness-seed", "1"), name("--budget-file", budget), name(place=placed(1, "cuda")),
        name(place=placed(3, "bfloat16")), name(place=placed(5, "1024")),
        name_with_world_field(split_id="train"), name_with_world_field(seal_manifest_sha256=BODY_SHA256),
    ]  # fmt: skip
    learned = closed.root / "learned"
    learned.mkdir()
    for file, data in (("a", b"learned 1"), ("b", b"learned 2"), ("c", b"learned 1")):
        (learned / file).write_bytes(data)
    names += [name("--checkpoint", learned / "a"), name("--checkpoint", learned / "b")]
    assert len(set(names)) == len(names)
    assert name("--checkpoint", learned / "c") == names[-2]  # 이름만 다르다
    assert name(world=closed.root / "dated") == names[0]
    assert name() == name(arms="base,ctx-full") == name("--volume", "over2,in,near") == names[4]


def test_a_request_without_a_checkpoint_keeps_its_name():
    """손으로 적은 요청 하나의 정체. 기댓값은 checkpoint의 자리가 생기기 앞의 코드가 낸 것이다."""
    world = {"generator_version": "g1", "world_sha256": "1" * 64, "split_id": "dev",
             "seal_manifest_sha256": None, "reference_tokenizer_sha256": "2" * 64}  # fmt: skip
    config = {
        "world": world, "rendering": "doc", "readout_mode": "gen",
        "tiers": [{"tier": "in", "pieces": 1}, {"tier": "near", "pieces": 2}],
    }  # fmt: skip
    seeds = dict.fromkeys(("init_seed", "order_seed", "sample_seed"))
    job = {
        "group": "transformer", "arm": "ctx-full", "base": "local:org/model",
        "seeds": {**seeds, "world_seed": 7, "harness_seed": 0}, "budget": {"calls": 100},
        "device": "cpu", "dtype": "float32", "served_w": 2048,
    }  # fmt: skip
    before = "0c743f776e289f54baecde2b9ed6da04a0dda3b343da25c0548a9652be241e32"
    asked = eval_cmd._request(job, config, "c" * 40)
    assert hash_obj(asked) == before and "checkpoint_sha256" not in asked
    given = [eval_cmd._request(job, config, "c" * 40, digit * 64) for digit in "34"]
    assert [found["checkpoint_sha256"] for found in given] == ["3" * 64, "4" * 64]


def test_oracle_parameter_values_are_part_of_identity():
    world = {"generator_version": "g1", "world_sha256": "1" * 64, "split_id": "dev",
             "seal_manifest_sha256": None, "reference_tokenizer_sha256": "2" * 64}  # fmt: skip
    config = {
        "world": world, "rendering": "doc", "readout_mode": "gen",
        "tiers": [{"tier": "in", "pieces": 1}],
    }  # fmt: skip
    seeds = dict.fromkeys(("init_seed", "order_seed", "sample_seed"))
    job = {
        "group": "transformer", "arm": "oracle-ctx+k", "base": "local:org/model",
        "seeds": {**seeds, "world_seed": 7, "harness_seed": 0}, "budget": {"calls": 100},
        "device": "cpu", "dtype": "float32", "served_w": 2048,
    }  # fmt: skip
    projection = "a" * 64
    variants = [
        {**config, "flags": {"--oracle-k": value}, "diagnostic_input_sha256": projection}
        for value in ("4", "16")
    ]
    names = [hash_obj(eval_cmd._request(job, value, "c" * 40)) for value in variants]
    assert len(set(names)) == len(names)


def test_oracle_fill_values_are_part_of_identity():
    config = {
        "world": {"generator_version": "g1", "world_sha256": "1" * 64, "split_id": "dev",
                  "seal_manifest_sha256": None, "reference_tokenizer_sha256": "2" * 64},
        "rendering": "obs", "readout_mode": "gen", "tiers": [{"tier": "in", "pieces": 1}],
        "diagnostic_input_sha256": "a" * 64,
    }  # fmt: skip
    job = {
        "group": "transformer", "arm": "oracle-ctx-fill", "base": "local:org/model",
        "seeds": {**dict.fromkeys(("init_seed", "order_seed", "sample_seed")), "world_seed": 7,
                  "harness_seed": 0},
        "budget": {"calls": 100}, "device": "cpu", "dtype": "float32", "served_w": 2048,
    }  # fmt: skip
    names = [
        hash_obj(eval_cmd._request(job, {**config, "flags": {"--oracle-fill-tokens": value}}, "c" * 40))
        for value in ("512", "1024")
    ]
    assert len(set(names)) == len(names)


def test_oracle_projection_hash_is_part_of_identity():
    config = {
        "world": {"generator_version": "g1", "world_sha256": "1" * 64, "split_id": "dev",
                  "seal_manifest_sha256": None, "reference_tokenizer_sha256": "2" * 64},
        "rendering": "obs", "readout_mode": "gen", "tiers": [{"tier": "in", "pieces": 1}],
        "flags": {"--oracle-k": "4"},
    }  # fmt: skip
    job = {
        "group": "transformer", "arm": "oracle-ctx+k", "base": "local:org/model",
        "seeds": {**dict.fromkeys(("init_seed", "order_seed", "sample_seed")), "world_seed": 7,
                  "harness_seed": 0},
        "budget": {"calls": 100}, "device": "cpu", "dtype": "float32", "served_w": 2048,
    }  # fmt: skip
    first = eval_cmd._request(job, {**config, "diagnostic_input_sha256": "a" * 64}, "c" * 40)
    changed = eval_cmd._request(job, {**config, "diagnostic_input_sha256": "b" * 64}, "c" * 40)
    assert hash_obj(first) != hash_obj(changed)
    assert "diagnostic_input" not in first


def test_oracle_export_uses_the_model_tokenizer_and_private_staging(closed, diagnostic_dev):
    world, counter, tokenizer = diagnostic_dev
    results = closed.root / "results"
    environ = {**closed.environ, "FCL_RESULTS_DIR": str(results)}
    opened = eval_cmd.worlds.World(world.path)
    diagnostic = eval_cmd._export_diagnostic(
        opened, (), "obs", ("over2",), "oracle-ctx", None, tokenizer, counter.sha256, 0,
        commands.Context(closed.link, environ, ()),
    )
    assert (diagnostic.world_sha256, diagnostic.rendering, diagnostic.arm) == (
        opened.sha256, "obs", "oracle-ctx",
    )
    assert diagnostic.tokenizer_sha256 == counter.sha256
    assert not results.exists()


def test_unconstructible_oracle_variant_is_reported_without_a_runtime(closed, diagnostic_dev):
    world, counter, tokenizer = diagnostic_dev
    shutil.copyfile(tokenizer, closed.root / "model/tokenizer.json")
    tier = next(
        tier for tier, cut in world.cuts["doc"].items()
        if cut["item_ids"] and cut["pieces"] < max(eval_cmd.oracle_input.K_VALUES)
    )
    data = closed.run(*wanted(
        closed, world.path, "--arms", "oracle-ctx+k", "--oracle-k", "64", "--rendering", "doc",
        "--volume", tier, "--tokenizer", tokenizer,
    ), code=1)
    assert data["runs"] == [] and data["out_dir"] is None
    (failure,) = data["start_failures"]
    assert failure["arm"] == "oracle-ctx+k"
    assert failure["variant"] == {"flag": "--oracle-k", "value": "64"}
    assert failure["reason"] == "NOT RUN"
    assert failure["tiers"] == [{"tier": tier, "reasons": ["too-few-distractors"]}]


@pytest.mark.parametrize("kind", ["folder", "link", "nothing", "answers"])
def test_a_checkpoint_that_is_no_regular_file_is_refused(closed, f1, kind):
    """묶음도 runtime과 같은 파일만 받고, 아무것도 띄우기 앞에 거부한다."""
    real, link, answers = (closed.root / name for name in ("real", "link", "oracle"))
    real.write_bytes(b"learned")
    link.symlink_to(real)
    answers.mkdir()
    (answers / "real").write_bytes(b"learned")
    given = {"folder": closed.root / "model", "link": link, "nothing": closed.root / "none",
             "answers": answers / "real"}[kind]  # fmt: skip
    refused(closed, *wanted(closed, f1, "--checkpoint", given), says="checkpoint")


# --- (4) 아무것도 만들기 앞의 거부 -------------------------------------------------------------------------


def wanted(found: Cli, world: Path, *extra, **options) -> tuple:
    given = {"base": SEALED_DOUBLE, **options}
    arms = () if "--arms" in extra else ("--arms", "base")
    return asking(world, found.root / "model", "--runs-dir", found.root / "runs", *arms, *extra, **given)


@pytest.mark.parametrize(
    ("group", "arm", "code"),
    [
        ("hope", "hope", errors.ARM_NOT_AVAILABLE),
        ("melete", "mel-full", errors.GROUP_NOT_AVAILABLE),
    ],
)
def test_unavailable_group_and_arm_are_refused(closed, f1, group, arm, code):
    refused(
        closed,
        *wanted(closed, f1, "--group", group, "--arms", arm),
        code=code,
        says="P1부터",
    )


@pytest.mark.parametrize("arms", ["np1", "base,np1"])
def test_arms_of_the_next_phase_are_refused(closed, f1, arms):
    found = wanted(closed, f1, "--arms", arms)
    refused(closed, *found, code=errors.ARM_NOT_AVAILABLE, says="P0-2부터")


def test_np0_choice_pmi_is_refused_before_a_batch_starts(closed, f1):
    refused(
        closed, *wanted(closed, f1, "--arms", "np0", "--mode", "choice-pmi"),
        code=errors.BAD_REQUEST, says="np0",
    )


def test_np0_scorer_rejects_choice_pmi_before_reading_world(monkeypatch, tmp_path):
    monkeypatch.setattr(
        integrity, "open_run", lambda run_dir: SimpleNamespace(arm="np0", sealed_mode=None),
    )
    with pytest.raises(FormatError, match="np0 supports only gen and choice-gen"):
        score.evaluate(tmp_path / "run", tmp_path / "oracle", "choice-pmi")


def test_np0_session_error_shuts_down_and_preserves_the_original_failure(monkeypatch, tmp_path):
    primary = ContractError(errors.BAD_REQUEST, "primary failure")
    calls, ended = [], []

    class ChannelSpy:
        def call(self, operation, payload=None):
            calls.append(operation)
            if operation == "session_start":
                return {"capabilities": []}
            if operation == "shutdown":
                raise RuntimeError("cleanup refused")
            raise AssertionError(operation)

    channel = ChannelSpy()

    class LinkSpy:
        @contextlib.contextmanager
        def launch(self, state, launch):
            yield channel

        def end(self, state):
            ended.append(state)

    job = eval_cmd.Job("np0-job", "np0", "doc", (), None, {}, {})
    attempt = eval_cmd.Attempt(job, tmp_path)
    batch = eval_cmd._Batch(SimpleNamespace(environ={}), LinkSpy(), None)
    monkeypatch.setattr(
        eval_cmd, "Run", lambda folder: SimpleNamespace(manifest=lambda: {}),
    )

    def fail_after_start(*args):
        raise primary

    monkeypatch.setattr(batch, "_check", fail_after_start)
    error, accepted = batch._session(attempt)

    assert accepted is True
    assert error is primary
    assert calls == ["session_start", "shutdown"]
    assert ended == [attempt.state]


def test_runtime_prompt_tokenizer_encodes_continuation_without_special_tokens(tmp_path):
    from tokenizers import Tokenizer, models, pre_tokenizers, processors

    raw = Tokenizer(models.WordLevel(
        {"[UNK]": 0, "<s>": 1, "</s>": 2, "hello": 3}, unk_token="[UNK]"
    ))
    raw.pre_tokenizer = pre_tokenizers.Whitespace()
    raw.post_processor = processors.BertProcessing(("</s>", 2), ("<s>", 1))
    path = tmp_path / "tokenizer.json"
    raw.save(str(path))
    digest = sha256_file(path)
    runtime = score._RuntimePromptTokenizer(path, {
        "files": {"tokenizer.json": digest},
        "tokenizer_sha256": digest,
        "chat_template_sha256": None,
    })

    assert runtime.encode("hello", template=False) == raw.encode(
        "hello", add_special_tokens=False
    ).ids
    assert runtime.encode("hello", template=True) == raw.encode(
        "hello", add_special_tokens=True
    ).ids


def test_the_layer_and_the_bases_of_a_later_phase_are_refused(closed, f1):
    later = {"code": errors.UNSUPPORTED_OP, "says": "P0-3부터"}
    refused(closed, *wanted(closed, f1, layer="R"), **later)
    refused(closed, *wanted(closed, f1, base="product:codex"), **later)


@pytest.mark.parametrize(("extra", "says"), [
    (("--phase", "bad phase"), "ledger phase"),
    (("--arms", "base,base"), "--arms"),
    (("--arms", "other"), ""),
    (("--group", "other"), ""),
    (("--rendering", "doc,pdf"), "--rendering"),
    (("--volume", "in,far"), "volume"),
    (("--task-types", "recall"), "--task-types"),
    (("--task-types", "recall,combine,revise,transfer"), "--task-types"),
    (("--task-types", "recall,combine,revise,transfer,unknown,recall"), "--task-types"),
    (("--seal-file", "x"), "--worlds sealed"),
])  # fmt: skip
def test_names_that_are_not_known_or_not_whole_are_refused(closed, f1, extra, says):
    refused(closed, *wanted(closed, f1, *extra), says=says)


@pytest.mark.parametrize(("extra", "says"), [
    (("--arms", "oracle-ctx+k"), "--oracle-k is required"),
    (("--arms", "base", "--oracle-k", "4"), "only with oracle-ctx+k"),
    (("--arms", "oracle-ctx+k", "--oracle-k", "4,4"), "--oracle-k"),
    (("--arms", "oracle-ctx+k", "--oracle-k", "8"), "--oracle-k"),
    (("--arms", "oracle-ctx-fill", "--oracle-fill-tokens", "512,512"), "--oracle-fill-tokens"),
    (("--arms", "oracle-ctx-fill", "--oracle-k", "4"), "only with oracle-ctx+k"),
])
def test_oracle_variant_lists_are_validated_before_runtime(closed, f1, extra, says):
    refused(closed, *wanted(closed, f1, *extra), says=says)


def test_an_oracle_variant_option_cannot_be_repeated(capsys):
    given = (
        "eval", "--suite", "tr1b", "--layer", "S", "--worlds", "dev", "--world-dir", "w",
        "--arms", "oracle-ctx+k", "--base", TINY, "--model-dir", "m",
    )
    assert "given more than once" in usage_error(
        [*given, "--oracle-k", "4", "--oracle-k", "16"], capsys
    )


def test_all_five_task_types_are_accepted(closed, f1, monkeypatch):
    monkeypatch.setattr(eval_cmd._Batch, "one", lambda self, job: None)
    closed.run(*wanted(closed, f1, "--task-types", "unknown,recall,combine,revise,transfer"))


def test_there_is_no_way_to_ask_a_part_of_the_items(capsys):
    given = ("eval", "--suite", "tr1b", "--layer", "S", "--worlds", "dev", "--world-dir", "w", "--arms",
             "base", "--base", TINY, "--model-dir", "m")  # fmt: skip
    for option in ("--items", "--item", "--limit", "--subset", "--sample"):
        assert "unrecognized arguments" in usage_error([*given, option, "F1-q1"], capsys)
    assert "given more than once" in usage_error([*given, "--arms", "ctx-full"], capsys)


def write_seal(path: Path) -> Path:
    """시험용 봉인. 실제 봉인이 아니다."""
    path.write_text(json.dumps({"schema_version": "fcl.seal-manifest/v0", "manifest": BODY,
                                "manifest_sha256": BODY_SHA256, "tag": "p0-seal-1"}))  # fmt: skip
    return path


@pytest.fixture
def seal_file(tmp_path) -> Path:
    return write_seal(tmp_path / "seal.json")


def test_a_sealed_world_is_opened_only_with_its_seal(closed, f1, seal_file, tmp_path, monkeypatch):
    world = sealed_world(f1, tmp_path / "sealed")
    other = Path(shutil.copytree(world, tmp_path / "other"))
    rewrite_manifest(other, seed=derive_sealed_seed("b" * 64, 3),
                     seal={"manifest_sha256": "b" * 64, "index": 3})  # fmt: skip
    given = ("--seal-file", seal_file, "--expected-seal", BODY_SHA256)
    invalid = {"code": errors.SEAL_INVALID}
    with monkeypatch.context() as patch:
        patch.setattr(files, "read_items", None)  # 문항을 열었으면 부른다
        for extra in ((), given[:2], given[2:], (*given[:3], "0" * 64)):
            refused(closed, *wanted(closed, world, *extra, split="sealed"), **invalid)
        refused(closed, *wanted(closed, other, *given, split="sealed"), **invalid)
        refused(closed, *wanted(closed, world), **invalid)  # dev로 적어도 열리지 않는다
    refused(closed, *wanted(closed, f1, *given, split="sealed"), **invalid)  # 봉인되지 않은 세계


def test_the_split_of_the_world_is_the_one_asked_for(closed, f1, tmp_path):
    world = Path(shutil.copytree(f1, tmp_path / "calibration"))
    splits = [name for name in files.vocab.SPLITS if name not in ("dev", "sealed")]
    rewrite_manifest(world, split=splits[0])
    refused(closed, *wanted(closed, world), says=splits[0])


def test_the_seal_is_passed_to_the_scorer_only(cli, f1, seal_file, tmp_path, monkeypatch, lines):
    """시험용 봉인으로 봉인한 세계를 끝까지 돈다. runtime은 대역이라 채점은 INVALID다."""
    world, found, calls = sealed_world(f1, tmp_path / "sealed"), cli(), []
    evaluate = commands._evaluate

    def recorded(arguments, context):
        calls.append(list(map(str, arguments)))
        return evaluate(arguments, context)

    monkeypatch.setattr(commands, "_evaluate", recorded)
    given = ["--seal-file", str(seal_file), "--expected-seal", BODY_SHA256]
    data = found.run(*wanted(found, world, *given, *DOC, "--volume", "in", split="sealed"), code=3)
    assert data["runs"][0]["ledger"] == "INVALID"
    assert [words[0] for words in calls] == ["score", "ledger", "report"]
    for words in calls[:2]:
        at = words.index("--seal-file")
        assert words[at : at + 4] == given
    assert b"seal.json" not in b"".join(lines)


@pytest.mark.parametrize("sealed_first", [False, True], ids=["dev first", "sealed first"])
def test_a_dev_world_and_a_sealed_one_do_not_share_a_run(cli, f1, seal_file, tmp_path, sealed_first):
    """내용과 seed가 같고 분할과 봉인만 다르다. runtime은 대역이라 채점은 INVALID다."""
    sealed, dev = sealed_world(f1, tmp_path / "sealed"), Path(shutil.copytree(f1, tmp_path / "dev"))
    rewrite_manifest(dev, seed=files.read_world_manifest(sealed)["seed"])
    assert files.world_hash(dev) == files.world_hash(sealed)
    found, place = cli(), (*DOC, "--volume", "in")
    given = ("--seal-file", seal_file, "--expected-seal", BODY_SHA256)
    asked = [
        wanted(found, dev, *place, base=SEALED_DOUBLE),
        wanted(found, sealed, *given, *place, base=SEALED_DOUBLE, split="sealed"),
    ]
    if sealed_first:
        asked.reverse()
    (one,) = found.run(*asked[0], code=3)["runs"]
    kept = doubles.tree(found.run_dir(one["run_id"]))
    (other,) = found.run(*asked[1], code=3)["runs"]
    assert (one["did"], other["did"]) == ("ran", "ran") and one["run_id"] != other["run_id"]
    splits = [found.manifest(row["run_id"])["data"]["split_id"] for row in (one, other)]
    assert splits == (["sealed", "dev"] if sealed_first else ["dev", "sealed"])
    assert doubles.tree(found.run_dir(one["run_id"])) == kept
    assert [r["run_id"] for r in ledger_rows(found.root / "runs")] == [one["run_id"], other["run_id"]]


def test_a_broken_world_folder_is_refused(closed, f1, tmp_path):
    world = Path(shutil.copytree(f1, tmp_path / "broken"))
    with open(world / "learner/stream.doc.jsonl", "ab") as stream:
        stream.write(b"\n")
    refused(closed, *wanted(closed, world))
    refused(closed, *wanted(closed, tmp_path / "none"))


def test_folders_inside_the_world_folder_are_refused(closed, f1, tmp_path):
    world = Path(shutil.copytree(f1, tmp_path / "world"))
    before = doubles.tree(world)
    link = tmp_path / "link"
    link.symlink_to(world)
    for place in (world / "runs", link / "runs"):
        given = asking(world, closed.root / "model", "--arms", "base", "--runs-dir", place, base=DOUBLE)
        refused(closed, *given, says="outside the world folder")
    refused(closed, *wanted(closed, world, "--out-dir", link / "out"), says="outside the world folder")
    assert doubles.tree(world) == before


def test_the_report_of_a_batch_stays_out_of_every_world(closed, first, again, bench, f1, worlds):
    own, other = (Path(shutil.copytree(world, closed.root / name))
                  for name, world in (("own", f1), ("other", worlds / "f2")))  # fmt: skip
    asked = asking(own, bench.model, "--runs-dir", again, *BASE)
    for world in (own, other):
        for place in places_in(world, closed.root / f"lk-{world.name}"):
            refused(closed, *asked, "--out-dir", place, says="outside the world folder")
        assert files.validate_world_dir(world) == []
    # 기본 자리가 세계를 가리키는 link인 것도 같다
    default = again / Path(closed.run(*asked)["out_dir"]).name
    shutil.rmtree(default)
    default.symlink_to(other)
    refused(closed, *asked, says="outside the world folder")
    out = closed.root / "new/folder"
    assert closed.run(*asked, "--out-dir", out)["out_dir"] == str(out)
    assert (out / "report.json").is_file() and (out / "report.md").is_file()


def test_a_batch_report_stays_out_of_the_runs_it_will_make(closed, f1, monkeypatch):
    """지금은 없는 폴더라 표지로는 알 수 없다."""
    runs, link = closed.root / "runs", closed.root / "lk"
    runs.mkdir()
    link.symlink_to(runs)
    asked, seen = wanted(closed, f1, "--arms", "base,ctx-full", *DOC), []
    with monkeypatch.context() as patch:
        patch.setattr(eval_cmd._Batch, "one", lambda self, job: seen.append(job.name))
        closed.run(*asked)
        assert len(seen) == 2
        for place in (runs / f"{seen[0]}.kept", runs / f"{seen[0]}-x", closed.root / seen[0]):
            closed.run(*asked, "--out-dir", place)  # run 폴더의 이름이 아니다
    for name in seen[:2]:
        for place in (name, f"{name}/sub/deep", f"{name}-2", f"{name}-17/sub"):
            for base in (runs, link):
                refused(closed, *asked, "--out-dir", base / place, says="outside the run folder")
        way = closed.root / f"way-{name}"  # 적힌 자리에는 그 이름이 없다
        way.symlink_to(runs / name)
        refused(closed, *asked, "--out-dir", way, says="outside the run folder")
    # 그 이름의 자리에 다른 곳을 가리키는 link가 있어도 run 폴더의 이름이다
    (closed.root / "elsewhere").mkdir()
    (runs / seen[1]).symlink_to(closed.root / "elsewhere")
    refused(closed, *asked, "--out-dir", link / seen[1] / "sub", says="outside the run folder")


@pytest.mark.parametrize("suffix", ["", "-2", "-17/sub"], ids=["run", "second", "numbered child"])
def test_default_report_link_into_a_run_is_refused_before_start(closed, f1, suffix):
    asked = wanted(closed, f1, "--rendering", "doc", "--volume", "in")
    own = eval_cmd.StrictParser(prog="fcl eval", description=eval_cmd.HELP)
    eval_cmd.add_arguments(own)
    options = own.parse_args(list(map(str, asked[1:])))
    plan = eval_cmd._plan(
        options, commands.Context(closed.link, closed.environ, list(map(str, asked[1:])))
    )
    target = plan.runs / f"{plan.jobs[0].name}{suffix}"
    target.mkdir(parents=True)
    sentinel = target / "report.json"
    sentinel.write_bytes(b"keep this output")
    plan.out.symlink_to(target)
    refused(closed, *asked, says="outside the run folder")
    assert sentinel.read_bytes() == b"keep this output"


def test_a_batch_report_stays_out_of_every_run_folder(first, again, closed, bench, f1):
    """이 요청의 run과, 같은 폴더의 다른 요청의 run."""
    asked = asking(f1, bench.model, "--runs-dir", again, *BASE)
    for arm in ("base", "ctx-full"):
        run = again / first.folder(arm).name
        for place in places_in(run, closed.root / f"lk-{arm}"):
            refused(closed, *asked, "--out-dir", place, says="outside the run folder")
    others = asking(f1, bench.model, "--runs-dir", again, "--arms", "base,ctx-full")
    closed.run(*others)  # 건너뛰는 길이 두 채점 파일과 줄을 다시 견준다


def test_a_batch_report_through_a_link_is_refused(closed, f1):
    out = closed.root / "out"
    out.mkdir()
    (closed.root / "mine").write_text("mine")
    for name in ("report.json", "report.md"):
        (out / name).symlink_to(closed.root / "mine")
        refused(closed, *wanted(closed, f1, "--out-dir", out), says="is not a regular file")
        (out / name).unlink()


@pytest.mark.parametrize("linked", [True, False], ids=["a link out", "a folder"])
def test_the_carried_record_stays_in_the_results_folder(first, tmp_path, closed, bench, f1, linked):
    results, outside = tmp_path / "results", tmp_path / "outside"
    runs = Path(shutil.copytree(first.runs, results / "runs"))
    run = runs / first.folder("base").name
    for name in ("carried.jsonl", *SCORING):
        (run / name).unlink()
    (runs / "ledger.tsv").unlink()
    if linked:
        run.rename(outside)
        run.symlink_to(outside)
    closed.environ["FCL_RESULTS_DIR"] = str(results)
    before = doubles.tree(tmp_path)
    data = closed.run(*asking(f1, bench.model, *BASE), code=3 if linked else 0)
    (row,) = data["runs"]
    if linked:
        assert row["did"] == "refused" and "FCL_RESULTS_DIR" in row["reason"]
        assert doubles.tree(tmp_path) == before
    else:
        assert (row["did"], row["ledger"]) == ("scored", "OK")
        assert doubles.lines(run / "carried.jsonl") == CARRIED
    assert not [name for name in os.listdir(runs) if name.endswith(".carried.jsonl")]


def test_nothing_starts_on_a_broken_ledger(closed, first, f1):
    runs = closed.root / "runs"
    runs.mkdir()
    data = (first.runs / "ledger.tsv").read_bytes()
    broken = data.replace(b"\tOK\t", b"\tFAILED\t", 1)
    assert broken != data
    (runs / "ledger.tsv").write_bytes(broken)
    before = doubles.tree(closed.root)
    error = closed.run(*wanted(closed, f1), code=3)["error"]
    assert error["code"] == errors.LEDGER_MISMATCH and doubles.tree(closed.root) == before


# --- (5) 요청과 봉인된 것의 대조 ----------------------------------------------------------------------------


class Swapping(transport.PipeLink):
    """runtime에 요청과 다른 것을 넘기는 길. 봉인된 run manifest가 요청과 달라진다."""

    config: dict = {}
    payload: dict = {}

    @contextlib.contextmanager
    def launch(self, state, launch):
        given = dataclasses.replace(launch, config={**launch.config, **self.config})
        with super().launch(state, given) as channel:
            call = channel.call

            def swapped(op, payload=None, **options):
                more = self.payload if op == "session_start" else {}
                return call(op, {**(payload or {}), **more}, **options)

            channel.call = swapped
            yield channel


@pytest.mark.parametrize(("config", "payload", "says"), [
    ({"readout_mode": "choice-gen"}, {}, "mode"),
    ({"rendering": "obs"}, {}, "rendering"),
    ({"tiers": [{"tier": "in", "pieces": 1}]}, {}, "cells"),
    ({}, {"arm": "ctx-full"}, "arm"),
    ({}, {"base": "local:fcl-tests/other"}, "base"),
    ({}, {"served_w": 1024}, "served_w"),
])  # fmt: skip
def test_a_run_sealed_with_something_else_is_not_scored(cli, f1, monkeypatch, config, payload, says):
    calls, evaluate = [], commands._evaluate

    def recorded(arguments, context):
        calls.append(arguments[0])
        return evaluate(arguments, context)

    monkeypatch.setattr(commands, "_evaluate", recorded)
    found = cli(link=Swapping)
    found.link.config, found.link.payload = config, payload
    asked = wanted(found, f1, *DOC, "--volume", "in,near")
    data = found.run(*asked, code=1)
    (row,) = data["runs"]
    assert "LEDGER_MISMATCH" in row["reason"] and says in row["reason"]
    assert "score" not in calls and row["status"] is None
    run = found.run_dir(row["run_id"])
    assert not (run / "result.json").exists() and not (run / "DONE").exists()


@pytest.mark.parametrize(("part", "name", "value", "says"), [
    ("execution", "group", "hope", "group"),
    ("execution", "arm", "ctx-full", "arm"),
    ("model", "id", "fcl-tests/other", "base"),
    ("data", "rendering", "obs", "rendering"),
    ("data", "tiers", ["in", "near"], "cells"),
    ("execution", "readout_mode", "choice-gen", "mode"),
    ("data", "split_id", "train", "split_id"),
    ("data", "generator_version", "another", "generator_version"),
    ("data", "seal_manifest_sha256", "b" * 64, "seal_manifest_sha256"),
    ("data", "reference_tokenizer_sha256", "b" * 64, "reference_tokenizer_sha256"),
])  # fmt: skip
def test_a_closed_run_of_another_request_is_not_scored(
    first, again, closed, f1, bench, monkeypatch, part, name, value, says
):
    """다시 부를 때도 같다: 그 run id의 폴더에 다른 요청의 run이 있다. runtime도 채점기도 부르지 않는다."""
    run = again / first.folder("base").name
    (again / "ledger.tsv").unlink()
    for scoring_file in SCORING:
        (run / scoring_file).unlink()
    edit_manifest(run, lambda manifest: manifest[part].update({name: value}))
    monkeypatch.setattr(commands, "_evaluate", None)  # 채점했으면 부른다
    data = closed.run(*asking(f1, bench.model, "--runs-dir", again, *BASE), code=3)
    (row,) = data["runs"]
    assert row["run_id"] == run.name and row["did"] == "refused"
    assert row["reason"].startswith("LEDGER_MISMATCH") and f"another {says} than" in row["reason"]
    assert not (run / "result.json").exists() and ledger_rows(again) == []


def test_a_revision_that_was_left_out_is_the_pinned_one(cli, f1, monkeypatch):
    """`@revision`을 적지 않은 요청도 고정 표의 revision을 청한 것이다. runtime은 대역이라 INVALID다."""
    from fcl.runtime.backend.loader import PINNED_MODELS

    found, (model_id, pinned) = cli(), next(iter(PINNED_MODELS.items()))
    asked = (*DOC, "--volume", "in")
    opened = found.run(*wanted(found, f1, *asked, base=f"local:{model_id}@{pinned.revision}"), code=3)
    (row,) = opened["runs"]
    assert (row["did"], row["ledger"]) == ("ran", "INVALID")
    short = wanted(found, f1, *asked, base=f"local:{model_id}")
    (skipped,) = found.run(*short, code=3)["runs"]  # 같은 요청이다
    assert (skipped["run_id"], skipped["did"]) == (row["run_id"], "skipped")

    edit_manifest(found.run_dir(row["run_id"]), lambda manifest: manifest["model"].update(revision="e" * 40))
    calls = watch_scorer(monkeypatch)
    (row,) = found.run(*short, code=3)["runs"]
    assert (row["run_id"], row["did"]) == (skipped["run_id"], "refused") and calls == []
    assert row["reason"].startswith("LEDGER_MISMATCH") and "another revision than" in row["reason"]


# --- 끝의 종료 코드 ----------------------------------------------------------------------------------------


def test_the_worst_of_several_exit_codes():
    """INVALID나 어긋난 기록, 오류, 거부, 0의 차례다."""
    worst = output.worst_exit_code
    assert worst([]) == worst([0, 0]) == 0
    assert worst([0, 2]) == 2 and worst([2, 0, 1]) == worst([1, 2]) == 1
    assert worst([1, 2, 3, 0]) == worst([3, 1]) == worst([2, 3]) == 3


@pytest.mark.parametrize(("invalid", "refusal", "code"), [
    (False, None, 0), (False, errors.BAD_REQUEST, 1), (False, errors.INTERNAL, 1),
    (True, None, 3), (True, errors.BAD_REQUEST, 3), (True, errors.INTERNAL, 3),
])  # fmt: skip
def test_a_refused_report_does_not_hide_an_invalid_run(
    first, again, closed, bench, f1, monkeypatch, invalid, refusal, code
):
    run = again / first.folder("base").name
    if invalid:
        (again / "ledger.tsv").unlink()
        for name in SCORING:
            (run / name).unlink()
        _shorten_the_carried(run, None)
    evaluate = commands._evaluate

    def refusing(arguments, context):
        if arguments[0] == "report" and refusal:
            raise errors.ContractError(refusal, "no report today")
        return evaluate(arguments, context)

    monkeypatch.setattr(commands, "_evaluate", refusing)
    data = closed.run(*asking(f1, bench.model, "--runs-dir", again, *BASE), code=code)
    (row,) = data["runs"]
    assert row["ledger"] == ("INVALID" if invalid else "OK")
    assert (data["out_dir"] is None) == (refusal is not None)
    if refusal:
        assert "no report today" in data["error"]["message"]
    if invalid:
        assert run.name in data["error"]["message"]


@pytest.mark.parametrize(("invalid", "code"), [(True, 3), (False, 1)], ids=["invalid", "whole"])
def test_a_report_that_cannot_be_started_is_told_with_the_runs(
    first, again, closed, bench, f1, monkeypatch, invalid, code
):
    run = again / first.folder("base").name
    if invalid:
        (again / "ledger.tsv").unlink()
        for name in SCORING:
            (run / name).unlink()
        _shorten_the_carried(run, None)
    asked = asking(f1, bench.model, "--runs-dir", again, *BASE)
    before = closed.run(*asked, code=3 if invalid else 0)
    (row,) = before["runs"]
    assert row["ledger"] == ("INVALID" if invalid else "OK")
    assert before["out_dir"] is not None
    evaluate = commands._evaluate

    def unavailable(arguments, context):
        if arguments[0] == "report":
            raise OSError("the report process could not be started")
        return evaluate(arguments, context)

    monkeypatch.setattr(commands, "_evaluate", unavailable)
    data = closed.run(*asked, code=code)
    assert data["runs"] == [{**row, "did": "skipped"}]
    assert data["ledger_head"] == before["ledger_head"]
    assert data["out_dir"] is None and data["start_failures"] == []
    assert "no report: INTERNAL: OSError" in data["error"]["message"]


# --- (6) 경로의 분리 -------------------------------------------------------------------------------------


def test_no_envelope_or_record_of_the_runtime_names_the_world_folder(cli, f1, lines):
    """(V0-19) 봉투와 runtime이 쓴 파일 전부. 세계 폴더는 적힌 경로(link)로도 푼 경로로도 없다."""
    found = cli()
    link = found.root / "lw"
    link.symlink_to(f1)
    launched, launch = [], found.link.launch

    def recorded(state, given):
        launched.append(given)
        return launch(state, given)

    found.link.launch = recorded
    found.environ |= {"LANG": f"{f1}/oracle", "TMPDIR": str(link), "TZ": "UTC"}
    data = found.run(*wanted(found, link, "--arms", "base,ctx-full", *DOC), code=3)
    assert len(data["runs"]) == len(launched) == 2
    for given in launched:
        assert given.environ["TZ"] == "UTC" and not {"LANG", "TMPDIR"} & set(given.environ)
    seen = {f"line {number}": line for number, line in enumerate(lines)}
    seen |= {f"launch {n}": json.dumps([g.config, g.environ]).encode() for n, g in enumerate(launched)}
    seen |= {f"file {name}": body or b"" for name, body in doubles.tree(found.root / "runs").items()
             if ".report" not in name}  # fmt: skip
    assert any(b'"session_start"' in line for line in lines)
    assert any(name.endswith("manifest.json") for name in seen)
    for name, body in seen.items():
        for path in (f1, link):
            assert os.fsencode(path) not in body, name
        assert b"oracle" not in body, name
    assert marked(found.mark) == [] and found.link.states == ()


# --- `fcl script`에서 -----------------------------------------------------------------------------------


def test_a_script_runs_a_batch_too(bench, first, again, f1):
    """원격 실행의 길. 결과 줄은 하나이고 표는 stderr로 간다."""
    path = again.parent / "commands.jsonl"
    asked = asking(f1, bench.model, "--runs-dir", again, *BASE)
    path.write_text(json.dumps(list(map(str, asked))) + "\n")
    done = bench.fcl("script", "--file", path)
    assert done.returncode == 0, done
    (record,) = map(json.loads, done.stdout.splitlines())
    assert (record["command"], record["ok"]) == ("eval", True)
    assert first.data["ledger_head"] in done.stderr


def _rag_batch_runtime():
    import argparse

    from transformers import AutoTokenizer

    from fcl.bench.arms.adapter import TransformerAdapter
    from fcl.contracts import canon, registry
    from fcl.runtime.config import read_config
    from fcl.runtime.server import serve
    from tests.p0.test_eval_score import GIT

    parser = argparse.ArgumentParser()
    parser.add_argument("scenario", choices=("rag",))
    parser.add_argument("--config", required=True, type=Path)
    options = parser.parse_args()
    config = read_config(options.config)
    registry.ARMS["transformer"]["rag"] = None

    class PromptBackend(doubles.BackendDouble):
        def __init__(self, spec, meter, raw_sink=None, before_op=None, *, model_dir=None):
            super().__init__(spec, meter, raw_sink, before_op)
            self._prompt_tokenizer = AutoTokenizer.from_pretrained(
                str(model_dir), local_files_only=True,
            )
            self.model_record["tokenizer_sha256"] = canon.sha256_file(
                Path(model_dir) / "tokenizer.json"
            )
            template = self._prompt_tokenizer.chat_template
            self.model_record["chat_template_sha256"] = (
                None if template is None else canon.sha256_hex(template.encode())
            )
            self.model_record["files"].update({
                name: canon.sha256_file(Path(model_dir) / name)
                for name in (
                    "config.json", "tokenizer.json", "tokenizer_config.json",
                    "special_tokens_map.json", "chat_template.jinja", "model.safetensors",
                )
                if (Path(model_dir) / name).is_file()
            })
            self.model_max_context = 8192

        def count_tokens(self, prompt):
            tokenizer = self._prompt_tokenizer
            rendered = prompt
            if tokenizer.chat_template:
                rendered = tokenizer.apply_chat_template(
                    [{"role": "user", "content": prompt}], tokenize=False,
                    add_generation_prompt=True,
                )
                count = len(tokenizer(rendered, add_special_tokens=False)["input_ids"])
            else:
                count = len(tokenizer(rendered, add_special_tokens=True)["input_ids"])
            if self._token_counts is not None:
                self._token_counts[canon.sha256_hex(prompt.encode())] = count
            return count

    def open_backend(spec, meter, *, model_dir=None, raw_sink=None, before_op=None):
        return PromptBackend(spec, meter, raw_sink, before_op, model_dir=model_dir)

    return serve(
        sys.stdin.buffer, sys.stdout.buffer, config=config,
        groups=doubles.table(TransformerAdapter), open_backend=open_backend, code_state=GIT,
    )


def _rag_cli(cli, monkeypatch):
    from fcl.contracts import registry

    found = cli()
    found.link = transport.PipeLink(command=(sys.executable, "-B", "-m", __name__, "rag"))
    monkeypatch.setitem(registry.ARMS["transformer"], "rag", None)
    return found


def _run_maybe_invalid(found, *argv):
    code, stdout, stderr = found.call(*argv, "--json")
    data = json.loads(stdout) if stdout else {}
    assert code in (0, 3), (code, data.get("start_failures"), stderr)
    return code, data


def _inline_evaluator(monkeypatch):
    from fcl.bench.eval import main as evaluator

    calls = []

    def evaluate(arguments, context):
        argv = [os.fspath(value) for value in arguments]
        calls.append(tuple(argv))
        stdout, stderr = io.StringIO(), io.StringIO()
        before = dict(os.environ)
        try:
            os.environ.clear()
            os.environ.update(context.environ)
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = evaluator.main(argv)
        finally:
            os.environ.clear()
            os.environ.update(before)
        if code in (0, 3):
            return code
        line = next((line for line in reversed(stderr.getvalue().splitlines())
                     if line.startswith("fcl-eval: ")), "")
        fields = line.split(": ", 2)
        if len(fields) == 3:
            code = fields[1] if fields[1].isupper() else "INTERNAL"
            message = fields[2] if code == fields[1] else line.removeprefix("fcl-eval: ")
            raise errors.ContractError(code, message)
        raise errors.ContractError("INTERNAL", f"evaluator exited {code}")

    monkeypatch.setattr(commands, "_evaluate", evaluate)
    return calls


def _rag_cli_args(
    world: Path, model: Path, runs: Path, *, arms="rag", tokenizer=None, base=SEALED_DOUBLE,
) -> tuple:
    extra = ("--runs-dir", runs, "--arms", arms, "--volume", "in", *DOC)
    if tokenizer is not None:
        extra += ("--tokenizer", tokenizer)
    return asking(
        world, model, *extra, base=base,
        place=("--device", "cpu", "--dtype", "float32", "--served-w", "128"),
    )


def test_rag_only_accepts_an_explicit_tokenizer_for_an_over_limit_request(cli, bench, f1, monkeypatch):
    found = _rag_cli(cli, monkeypatch)
    eval_calls = _inline_evaluator(monkeypatch)
    tokenizer = bench.model / "tokenizer.json"
    runs = found.root / "runs"
    data = found.run(*_rag_cli_args(f1, bench.model, runs, tokenizer=tokenizer))

    row = by_arm(data)["rag", "doc"]
    run = runs / row["run_id"]
    manifest = read(run / "manifest.json")
    meta = read(run / "score_meta.json")
    assert manifest["execution"]["harness"]["served_context_w"] == 128
    assert manifest["model"]["tokenizer_sha256"] == sha256_file(tokenizer)
    assert (row["did"], row["ledger"], row["question_match"]) == ("ran", "OK", True)
    assert meta["question_activity"]["in"] == {
        "asked": 1, "searched": 1, "answer_calls": 0, "unavailable": 1,
    }
    assert (run / "outputs/calls.jsonl").read_bytes() == b""
    context, = [line for line in doubles.lines(run / "outputs/derived.jsonl")
                if line["kind"] == "context"]
    assert context["parts"]
    unavailable = [event for event in doubles.lines(run / "events.jsonl")
                   if event["event"] == "unavailable"]
    assert len(unavailable) == 1
    for command in ("score", "ledger"):
        matched = [call for call in eval_calls if call[0] == command and str(run) in call]
        assert len(matched) == 1
        assert matched[0][matched[0].index("--tokenizer") + 1] == str(tokenizer)


def test_rag_in_a_mixed_batch_uses_the_model_tokenizer_for_score_and_ledger(
    cli, bench, f1, monkeypatch,
):
    found = _rag_cli(cli, monkeypatch)
    eval_calls = _inline_evaluator(monkeypatch)
    tokenizer = bench.model / "tokenizer.json"
    runs = found.root / "runs"
    code, data = _run_maybe_invalid(
        found, *_rag_cli_args(f1, bench.model, runs, arms="rag,base")
    )

    row = by_arm(data)["rag", "doc"]
    run = runs / row["run_id"]
    manifest = read(run / "manifest.json")
    meta = read(run / "score_meta.json")
    assert manifest["execution"]["harness"]["served_context_w"] == 128
    assert manifest["model"]["tokenizer_sha256"] == sha256_file(tokenizer)
    assert (row["did"], row["ledger"], row["question_match"]) == ("ran", "OK", True)
    assert meta["question_activity"]["in"] == {
        "asked": 1, "searched": 1, "answer_calls": 0, "unavailable": 1,
    }
    assert (run / "outputs/calls.jsonl").read_bytes() == b""
    for command in ("score", "ledger"):
        matched = [call for call in eval_calls if call[0] == command and str(run) in call]
        assert len(matched) == 1
        assert matched[0][matched[0].index("--tokenizer") + 1] == str(tokenizer)
    assert code == 0


def test_a_rag_score_without_question_activity_is_resettled(cli, bench, f1, monkeypatch):
    found = _rag_cli(cli, monkeypatch)
    eval_calls = _inline_evaluator(monkeypatch)
    runs = found.root / "runs"
    args = _rag_cli_args(f1, bench.model, runs)
    initial = found.run(*args)
    row = by_arm(initial)["rag", "doc"]
    run = runs / row["run_id"]
    assert row["question_match"] is True
    assert read(run / "score_meta.json")["question_activity"] is not None
    ledger_before = (runs / "ledger.tsv").read_bytes()

    meta = read(run / "score_meta.json")
    meta["question_activity"] = None
    (run / "score_meta.json").write_bytes(json_bytes(meta) + b"\n")
    scored_before = (run / "result.json").read_bytes()
    meta_before = (run / "score_meta.json").read_bytes()
    rewrite_lines(runs / "ledger.tsv", lambda line: line.update(manifest_sha256="0" * 64))
    mismatched_ledger = (runs / "ledger.tsv").read_bytes()
    score_calls = len([call for call in eval_calls if call[0] == "score" and str(run) in call])

    refused_code, refused = _run_maybe_invalid(found, *args)
    (refused_row,) = refused["runs"]
    assert refused_code == 3
    assert refused_row["did"] == "refused" and refused_row["reason"].startswith("LEDGER_MISMATCH")
    assert (run / "result.json").read_bytes() == scored_before
    assert (run / "score_meta.json").read_bytes() == meta_before
    assert (runs / "ledger.tsv").read_bytes() == mismatched_ledger
    assert len([call for call in eval_calls if call[0] == "score" and str(run) in call]) == score_calls

    (runs / "ledger.tsv").write_bytes(ledger_before)
    previous_scores = len([call for call in eval_calls if call[0] == "score" and str(run) in call])

    code, repeated = _run_maybe_invalid(found, *args)
    (again,) = repeated["runs"]
    assert (code, again["did"], again["question_match"], again["ledger"]) == (0, "scored", True, "OK")
    assert read(run / "score_meta.json")["question_activity"]["in"] == {
        "asked": 1, "searched": 1, "answer_calls": 0, "unavailable": 1,
    }
    assert (runs / "ledger.tsv").read_bytes() == ledger_before
    assert len([call for call in eval_calls if call[0] == "score" and str(run) in call]) \
        == previous_scores + 1


def test_an_incompletely_scored_rag_run_is_not_reused_as_skipped(cli, bench, f1, monkeypatch):
    from fcl.bench.eval import main as evaluator
    from fcl.contracts import scoring

    found = _rag_cli(cli, monkeypatch)
    eval_calls = _inline_evaluator(monkeypatch)
    runs = found.root / "runs"
    args = _rag_cli_args(f1, bench.model, runs)
    _, data = _run_maybe_invalid(found, *args)
    row = by_arm(data)["rag", "doc"]
    assert (row["did"], row["ledger"]) == ("ran", "OK")
    run = runs / row["run_id"]
    result_before = (run / "result.json").read_bytes()
    book = runs / "ledger.tsv"

    def evaluate_legacy(arguments):
        stdout, stderr = io.StringIO(), io.StringIO()
        before = dict(os.environ)
        try:
            os.environ.clear()
            os.environ.update(found.environ)
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                return evaluator.main(list(map(os.fspath, arguments)))
        finally:
            os.environ.clear()
            os.environ.update(before)

    assert evaluate_legacy(("score", "--run-dir", run, "--oracle-dir", f1 / "oracle",
                            "--mode", "gen")) == scoring.EXIT_SCORED
    legacy_meta = read(run / "score_meta.json")
    assert legacy_meta["question_match"] is not True
    assert legacy_meta["question_activity"] is None
    assert (run / "result.json").read_bytes() == result_before
    book.unlink()
    assert evaluate_legacy(("ledger", "append", "--run-dir", run, "--oracle-dir", f1 / "oracle",
                            "--ledger", book)) == scoring.EXIT_SCORED
    ledger_before = book.read_bytes()

    previous_scores = len([call for call in eval_calls if call[0] == "score" and str(run) in call])
    repeated_code, repeated = _run_maybe_invalid(found, *args)
    (again,) = repeated["runs"]
    assert again["did"] != "skipped"
    if again["did"] == "scored":
        assert repeated_code == 0
        assert again["question_match"] is True
        assert read(run / "score_meta.json")["question_activity"]["in"] == {
            "asked": 1, "searched": 1, "answer_calls": 0, "unavailable": 1,
        }
        assert (run / "result.json").read_bytes() == result_before
        assert book.read_bytes() == ledger_before
        assert len([call for call in eval_calls if call[0] == "score" and str(run) in call]) \
            == previous_scores + 1
    else:
        assert again["did"] == "refused" and again["reason"].startswith("LEDGER_MISMATCH")
        assert repeated_code == 3
        assert (run / "result.json").read_bytes() == result_before
        assert book.read_bytes() == ledger_before


def _compact_batch_runtime():
    import argparse

    from fcl.bench.arms.adapter import TransformerAdapter
    from fcl.contracts import registry
    from fcl.runtime.config import read_config
    from fcl.runtime.server import serve
    from tests.p0.test_arm_ctx_compact import compact_opener
    from tests.p0.test_eval_score import GIT

    parser = argparse.ArgumentParser()
    parser.add_argument("scenario")
    parser.add_argument("--config", required=True, type=Path)
    options = parser.parse_args()
    config = read_config(options.config)
    scenario = options.scenario
    if scenario == "mixed" and config.rendering == "obs":
        scenario = "twice"
    registry.ARMS["transformer"]["ctx-compact"] = None
    return serve(
        sys.stdin.buffer, sys.stdout.buffer, config=config, groups=doubles.table(TransformerAdapter),
        open_backend=None if scenario == "real" else compact_opener(scenario), code_state=GIT,
    )


def _compact_cli(cli, monkeypatch, scenario):
    from fcl.contracts import registry
    from tests.p0.test_arm_ctx_compact import write_compact_tokenizer

    monkeypatch.setitem(registry.ARMS["transformer"], "ctx-compact", None)
    # Open the arm in the separate evaluator process as well as in the CLI and runtime.
    evaluator = (
        "from fcl.contracts import registry\n"
        "registry.ARMS['transformer']['ctx-compact'] = None\n"
        "from fcl.bench.eval.main import main\n"
        "raise SystemExit(main())\n"
    )
    monkeypatch.setattr(commands, "EVAL", (sys.executable, "-B", "-c", evaluator))
    found = cli()
    if scenario != "real":
        write_compact_tokenizer(found.root / "model")
    found.link = transport.PipeLink(command=(sys.executable, "-m", __name__, scenario))
    return found


def test_compact_batch_reports_completed_and_twice_oversized_runs(cli, f1, monkeypatch):
    found = _compact_cli(cli, monkeypatch, "mixed")
    runs = found.root / "runs"
    argv = asking(
        f1, found.root / "model", "--runs-dir", runs, "--arms", "ctx-compact",
        "--volume", "near", "--rendering", "doc,obs", base=f"{DOUBLE}@{'0' * 40}",
    )
    data = found.run(*argv, code=3)
    by_rendering = {row["rendering"]: row for row in data["runs"]}
    assert {name: row["ledger"] for name, row in by_rendering.items()} == {"doc": "OK", "obs": "INVALID"}
    assert not data["start_failures"]
    assert by_rendering["doc"]["question_match"] is by_rendering["doc"]["stream_match"] is True
    invalid = runs / by_rendering["obs"]["run_id"]
    assert records.read_done(invalid)["status"] == "INVALID"
    assert any(row["error_code"] == "INTERNAL" for row in doubles.lines(invalid / "events.jsonl")
               if row["event"] == "group-failed")
    assert not any(row["kind"] == "made" for row in doubles.lines(invalid / "outputs/derived.jsonl"))
    out = Path(data["out_dir"])
    report = read(out / "report.json")
    assert len(report["runs"]) == 2
    totals = report["compact_activity"]
    assert totals["first_compliance"] == {"numerator": 0, "denominator": 2}
    assert totals["after_retry_compliance"] == {"numerator": 1, "denominator": 2}
    assert (totals["failed_twice"], totals["blank_outputs"], totals["raw_calls"]) == (1, 0, 4)
    assert all(row["rehearsal"] and not row["evidence_eligible"] for row in report["runs"])
    completed = next(row for row in report["runs"] if row["rendering"] == "doc")
    assert completed["costs"]["answer_requests"] == 4
    markdown = (out / "report.md").read_text()
    assert "누적 요약 상한 준수" in markdown
    assert "| 전체 |  | 두 번 초과 | 1 |" in markdown
    assert "| 전체 |  | 요약 raw 호출 | 4 |" in markdown
    before = {row["run_id"]: read(runs / row["run_id"] / "DONE") for row in data["runs"]}
    repeated = found.run(*argv, code=3)
    assert len(ledger_rows(runs)) == 2
    assert before == {row["run_id"]: read(runs / row["run_id"] / "DONE") for row in repeated["runs"]}


@pytest.mark.parametrize(("scenario", "operation_error", "counter", "raw_calls"), [
    ("blank", "INTERNAL", "blank_outputs", 1),
    ("input", "BAD_REQUEST", "input_limit", 0),
    ("budget", "BUDGET_EXCEEDED", "budget_interrupted", 2),
])
def test_compact_batch_closes_and_reports_other_summary_failures(
    cli, f1, monkeypatch, scenario, operation_error, counter, raw_calls,
):
    found = _compact_cli(cli, monkeypatch, scenario)
    runs = found.root / "runs"
    place = ("--device", "cpu", "--dtype", "float32", "--served-w", "512") if scenario == "input" else PLACE
    extra = ()
    if scenario == "budget":
        budget = found.root / "budget.json"
        budget.write_text('{"calls": 1}')
        extra = ("--budget-file", budget)
    data = found.run(*asking(
        f1, found.root / "model", "--runs-dir", runs, "--arms", "ctx-compact",
        "--volume", "in", *DOC, *extra, base=f"{DOUBLE}@{'0' * 40}", place=place,
    ), code=3)
    row, = data["runs"]
    assert row["ledger"] == "INVALID"
    run = runs / row["run_id"]
    assert records.read_done(run)["status"] == "INVALID"
    journal = doubles.lines(run / "outputs/derived.jsonl")
    assert [entry["error"] for entry in journal if entry["kind"] == "compact" and entry["error"]] == [
        operation_error,
    ]
    assert all(entry["kind"] != "made" for entry in journal)
    report = read(Path(data["out_dir"]) / "report.json")["compact_activity"]
    assert report[counter] == 1 and report["raw_calls"] == raw_calls
    assert report["published"] == 0 and report["after_retry_compliance"]["denominator"] == 1


def test_compact_batch_replays_a_random_init_chat_model(cli, f1, monkeypatch, compact_tiny_dir):
    found = _compact_cli(cli, monkeypatch, "real")
    runs = found.root / "runs"
    data = found.run(*asking(
        f1, compact_tiny_dir, "--runs-dir", runs, "--arms", "ctx-compact",
        "--volume", "in", *DOC, place=("--device", "cpu", "--dtype", "float32", "--served-w", "8192"),
    ))
    row, = data["runs"]
    assert row["rehearsal"] and not row["evidence_eligible"] and is_whole(row)
    run = runs / row["run_id"]
    assert records.read_done(run)["status"] == "OK"
    assert records.read_manifest(run)["model"]["chat_template_sha256"]
    card, = read(Path(data["out_dir"]) / "report.json")["runs"]
    assert card["compact_activity"]["published"] == card["compact_activity"]["raw_calls"] == 1
    calls = [row for row in doubles.lines(run / "metrics.jsonl") if row["row_type"] == "call"]
    assert card["costs"]["answer_requests"] == sum(call["segment"] == "task" for call in calls) > 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["rag"]:
        sys.exit(_rag_batch_runtime())
    sys.exit(_compact_batch_runtime())

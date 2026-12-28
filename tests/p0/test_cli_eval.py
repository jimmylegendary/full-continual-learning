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
import json
import os
import shutil
import signal
import subprocess
import threading
import time
from collections import Counter
from pathlib import Path

import pytest

from fcl.cli import commands, eval_cmd, transport
from fcl.contracts import errors, files, ledger
from fcl.contracts.seal import derive_sealed_seed
from fcl.runtime import manifest as records
from tests.contract.test_seal import BODY, BODY_SHA256
from tests.p0 import clean_tree, runtime_doubles as doubles
from tests.p0.test_cli_journey import (  # fixture도 함께 가져온다
    ASKED, DOUBLE, PLACE, TINY, Bench, Cli, bench, cli, closed, f1, lines, marked, refused,
    rewrite_manifest, sealed_world, usage_error, wait_until, with_mark, worlds,
)  # fmt: skip

__all__ = ["bench", "cli", "closed", "f1", "lines", "worlds"]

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


class Watch(threading.Thread):
    """도는 동안 runtime 프로세스의 인자, 환경, 실행 설정을 모은다."""

    def __init__(self, mark: str):
        super().__init__()
        self._mark, self._over, self.seen = mark, threading.Event(), {}

    def run(self):
        while not self._over.wait(0.02):
            for pid in marked(self._mark):
                with contextlib.suppress(OSError):  # 그 사이에 끝났다
                    argv = Path(f"/proc/{pid}/cmdline").read_bytes()
                    if b"fcl.runtime.main" not in argv.split(b"\0"):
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
    data = batch(bench, f1, again, *BASE)
    assert data["runs"][0]["did"] == "scored" and is_whole(data["runs"][0])
    assert doubles.lines(run / "carried.jsonl") == CARRIED
    assert doubles.tree(run) == doubles.tree(first.folder("base"))  # 다시 돌지 않았다
    assert [row["run_id"] for row in ledger_rows(again)] == [run.name]
    head = data["ledger_head"]
    data = batch(bench, f1, again, *BASE)
    assert (data["runs"][0]["did"], data["ledger_head"]) == ("skipped", head)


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


@pytest.mark.parametrize("value", [False, None])
@pytest.mark.parametrize("name", ["stream_match", "question_match"])
def test_a_run_that_did_not_get_the_world_as_it_is_ends_the_command_in_error(
    first, again, closed, bench, f1, name, value
):
    """장부의 줄이 OK여도 투입이나 질문이 세계의 것과 다르면(또는 견주지 못했으면) 온전하지 않다."""
    path = again / first.folder("base").name / "score_meta.json"
    path.write_text(json.dumps({**read(path), name: value}))
    data = closed.run(*asking(f1, bench.model, "--runs-dir", again, *BASE), code=3)
    (row,) = data["runs"]
    assert (row["did"], row["ledger"], row[name]) == ("skipped", "OK", value)


def runtimes(bench: Bench) -> list[int]:
    found = []
    for pid in marked(bench.mark):
        with contextlib.suppress(OSError):
            if b"fcl.runtime.main" in Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0"):
                found.append(pid)
    return found


@pytest.mark.parametrize("with_the_command", [False, True])
def test_a_run_whose_runtime_was_killed_is_replaced(bench, first, f1, tmp_path, with_the_command):
    """(ㄷ) 봉인한 뒤에 runtime만 죽었거나, 명령도 함께 죽었다."""
    runs, name = tmp_path / "runs", first.folder("base").name
    asked = asking(f1, bench.model, "--arms", "base,ctx-full", *DOC, "--runs-dir", runs, "--json")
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
        data = batch(bench, f1, runs, *BASE)
        (row,) = data["runs"]
        assert (row["run_id"], row["did"]) == (f"{name}-2", did) and is_whole(row)
        assert data["replaced"] == [{"run_id": name, "ledger": "FAILED"}]
        lined = Counter((r["run_id"], r["status"]) for r in ledger_rows(runs) if r["arm"] == "base")
        assert lined == {(name, "FAILED"): 1, (f"{name}-2", "OK"): 1}
    assert doubles.tree(runs / name) == kept  # 폴더는 그대로 둔다


@pytest.mark.parametrize("kind", ["only the manifest", "another manifest"])
def test_a_run_whose_seal_cannot_be_checked_waits_for_a_person(first, bench, f1, tmp_path, kind):
    """(ㄷ) 봉인을 확인할 수 없는 run에는 줄이 없다. 사람이 치울 때까지 종료 코드가 0이 아니다."""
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
        data = batch(bench, f1, runs, *BASE, code=1)
        (failure,) = data["start_failures"]
        assert (failure["run_id"], failure["reason"]) == (run.name, "봉인을 확인할 수 없는 run")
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
    data = batch(bench, f1, runs, *BASE, "--budget-file", budget, code=3)
    (row,) = data["runs"]
    assert (row["did"], row["ledger"]) == ("ran", "INVALID") and row["reason"]
    run = runs / row["run_id"]
    assert records.read_done(run)["status"] == "INVALID"

    # (ㄱ) DONE이 INVALID이고 결과와 장부 줄이 있는 run: 건너뛰어도 목록에 남고 종료 코드는 0이 아니다
    assert all((run / name).exists() for name in SCORING) and len(ledger_rows(runs)) == 1
    before = doubles.tree(run)
    again = batch(bench, f1, runs, *BASE, "--budget-file", budget, code=3)
    (skipped,) = again["runs"]
    assert (skipped["run_id"], skipped["did"], skipped["ledger"]) == (run.name, "skipped", "INVALID")
    assert again["ledger_head"] == data["ledger_head"] and doubles.tree(run) == before
    assert [(r["run_id"], r["status"]) for r in ledger_rows(runs)] == [(run.name, "INVALID")]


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

    revision = f"{TINY}@{'c' * 40}"
    names = [
        name(), name(world=twice), name(arms="ctx-full"), name(rendering="obs"), name(base=DOUBLE),
        name(base=revision), name("--volume", "in,near"), name("--mode", "choice-gen"),
        name("--harness-seed", "1"), name("--budget-file", budget), name(place=placed(1, "cuda")),
        name(place=placed(3, "bfloat16")), name(place=placed(5, "1024")),
    ]  # fmt: skip
    assert len(set(names)) == len(names)
    assert name() == name(arms="base,ctx-full") == name("--volume", "over2,in,near") == names[0]


# --- (4) 아무것도 만들기 앞의 거부 -------------------------------------------------------------------------


def wanted(found: Cli, world: Path, *extra, **options) -> tuple:
    given = {"base": DOUBLE, **options}
    arms = () if "--arms" in extra else ("--arms", "base")
    return asking(world, found.root / "model", "--runs-dir", found.root / "runs", *arms, *extra, **given)


@pytest.mark.parametrize("group", ["hope", "melete"])
def test_groups_of_a_later_phase_are_refused(closed, f1, group):
    refused(closed, *wanted(closed, f1, "--group", group), code=errors.GROUP_NOT_AVAILABLE, says="P1부터")


@pytest.mark.parametrize("arms", ["rag", "base,ctx-compact", "oracle-ctx"])
def test_arms_of_the_next_phase_are_refused(closed, f1, arms):
    found = wanted(closed, f1, "--arms", arms)
    refused(closed, *found, code=errors.ARM_NOT_AVAILABLE, says="P0-2부터")


def test_the_layer_and_the_bases_of_a_later_phase_are_refused(closed, f1):
    later = {"code": errors.UNSUPPORTED_OP, "says": "P0-3부터"}
    refused(closed, *wanted(closed, f1, layer="R"), **later)
    refused(closed, *wanted(closed, f1, base="product:codex"), **later)


@pytest.mark.parametrize(("extra", "says"), [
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


def test_all_five_task_types_are_accepted(closed, f1, monkeypatch):
    monkeypatch.setattr(eval_cmd._Batch, "one", lambda self, job: None)
    closed.run(*wanted(closed, f1, "--task-types", "unknown,recall,combine,revise,transfer"))


def test_there_is_no_way_to_ask_a_part_of_the_items(capsys):
    given = ("eval", "--suite", "tr1b", "--layer", "S", "--worlds", "dev", "--world-dir", "w", "--arms",
             "base", "--base", TINY, "--model-dir", "m")  # fmt: skip
    for option in ("--items", "--item", "--limit", "--subset", "--sample"):
        assert "unrecognized arguments" in usage_error([*given, option, "F1-q1"], capsys)
    assert "given more than once" in usage_error([*given, "--arms", "ctx-full"], capsys)


@pytest.fixture
def seal_file(tmp_path) -> Path:
    """시험용 봉인. 실제 봉인이 아니다."""
    path = tmp_path / "seal.json"
    path.write_text(json.dumps({"schema_version": "fcl.seal-manifest/v0", "manifest": BODY,
                                "manifest_sha256": BODY_SHA256, "tag": "p0-seal-1"}))  # fmt: skip
    return path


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
])  # fmt: skip
def test_a_closed_run_of_another_request_is_not_scored(
    first, again, closed, f1, bench, monkeypatch, part, name, value, says
):
    """다시 부를 때도 같다: 그 run id의 폴더에 다른 요청의 run이 있다. runtime도 채점기도 부르지 않는다."""
    run = again / first.folder("base").name
    (again / "ledger.tsv").unlink()
    for scoring_file in SCORING:
        (run / scoring_file).unlink()
    manifest = read(run / "manifest.json")
    manifest[part][name] = value
    os.chmod(run / "manifest.json", 0o600)
    (run / "manifest.json").write_text(json.dumps(manifest))
    monkeypatch.setattr(commands, "_evaluate", None)  # 채점했으면 부른다
    data = closed.run(*asking(f1, bench.model, "--runs-dir", again, *BASE), code=3)
    (row,) = data["runs"]
    assert row["run_id"] == run.name and row["did"] == "refused"
    assert row["reason"].startswith("LEDGER_MISMATCH") and f"another {says} than" in row["reason"]
    assert not (run / "result.json").exists() and ledger_rows(again) == []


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

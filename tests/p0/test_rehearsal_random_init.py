"""종료 gate 스크립트(`experiments/p0/gate`)의 시험. **무작위 초기화 소형 모델, 종료 gate의 근거 아님.**

- 리허설 한 번을 실제 자식 프로세스로 돈다(`--reduced`: 관측 렌더링, in과 over2 칸, ⑥과 ⑦). 코드는 깨끗한 사본이고
  모델 폴더는 Hugging Face cache처럼 link로 된 것이다. 전체 범위의 리허설은 여기서 돌지 않는다.
- 고장: 채점 앞의 run에 손을 대거나 runtime을 죽이고 실제 스크립트가 FAIL로 잡는지 본다. 이 파일을
  `python -m`으로 부르면 그 고장을 넣은 스크립트가 된다(`_broken_main`).
- 조건: 끝난 결과 폴더의 사본에서 기록 하나를 고치고 판정만 다시 한다. 모델을 부르지 않는다. run 폴더의 파일을
  고친 뒤에는 `_bind`로 그 run의 hash를 다시 맞춘다: 맞추지 않으면 파일이 바뀌었다는 것만 드러난다.

실제 가중치로 도는 길은 여기서 NOT RUN이다. 고정 모델은 이름만 쓴다.
"""

from __future__ import annotations

import ast
import contextlib
import functools
import importlib
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest

from fcl.bench.eval import integrity
from fcl.bench.eval.report import describe_run, render_markdown
from fcl.contracts import files, ledger, vocab
from fcl.contracts.canon import json_bytes, root_id, sha256_hex
from fcl.runtime import manifest as records
from tests.p0 import clean_tree
from tests.p0.test_cli_journey import TINY, marked, with_mark

GATE = Path("experiments/p0/gate")
SCRIPT = GATE / "run_gate.py"
PINNED = "local:HuggingFaceTB/SmolLM2-135M-Instruct"  # 이름만 쓴다. 가중치는 없다
PINNED_REVISION = "12fd25f77366fa6b3b4b768ec3050bf629380bac"
FORBIDDEN = ("fcl.runtime.server", "fcl.runtime.backend", "fcl.bench.arms")
STEPS = ["start", "①", "②", "③", "④", "⑤", "⑥", "⑦", "determinism", "outputs"]


def _import_gate(root: Path):
    """스크립트의 두 모듈. 스크립트는 자기 폴더를 앞에 두고 돈다."""
    if str(root / GATE) not in sys.path:
        sys.path.insert(0, str(root / GATE))
    return importlib.import_module("run_gate"), importlib.import_module("gate_judge")


script, judging = _import_gate(clean_tree.SOURCE)
import gate_world  # noqa: E402


SESSION_RUN = "session/runs/gate-session"
COMPARED_RUN = "session/runs/gate-without"
STATE = "session/state/gate-session"


# --- 자식 프로세스에서 도는 고장 -----------------------------------------------------------------------


def _rewrite(path: Path, change) -> None:
    """파일의 bytes를 바꾼다. 사본이 hard link여도 원본은 그대로다."""
    data = change(path.read_bytes())
    path.unlink()
    path.write_bytes(data)


def _edit_line(path: Path, number: int, change) -> None:
    def edit(data: bytes) -> bytes:
        lines = data.splitlines()
        lines[number] = json_bytes(change(json.loads(lines[number])))
        return b"\n".join(lines) + b"\n"

    _rewrite(path, edit)


def _run_of(folder: Path, arm: str) -> Path:
    """그 폴더에 있는 그 arm의 run 폴더 하나. 곁의 상태 폴더와 보고서는 이름에 점이 있다."""
    (name,) = [name for name in os.listdir(folder) if name.startswith(f"{arm}-") and "." not in name]
    return folder / name


def _drop_a_call_row(batch: Path) -> None:
    """ctx-full의 장부에서 호출 행 하나를 지운다."""

    def drop(data):
        lines = data.splitlines(keepends=True)
        del lines[next(i for i, line in enumerate(lines) if b'"row_type":"call"' in line)]
        return b"".join(lines)

    _rewrite(_run_of(batch, "ctx-full") / "metrics.jsonl", drop)


def _change_an_answer(batch: Path) -> None:
    """ctx-full의 답 하나를 채점 앞에 바꾼다."""
    path = _run_of(batch, "ctx-full") / "outputs/predictions.jsonl"
    _edit_line(path, 0, lambda row: {**row, "raw_text": "another answer"})


def _carry_an_unasked_item(batch: Path) -> None:
    """옮긴 기록의 한 줄을, 가져온 칸에 예측이 없는 문항으로 바꾼다."""
    run = _run_of(batch, "base")
    carried = {json.loads(line)["item_id"]
               for line in (run / "carried.jsonl").read_bytes().splitlines()}  # fmt: skip
    asked = [json.loads(line) for line in (run / "outputs/predictions.jsonl").read_bytes().splitlines()]
    later = next(row["item_id"] for row in asked if row["tier"] == "over2")
    assert later not in carried
    _edit_line(run / "carried.jsonl", 0, lambda row: {**row, "item_id": later})


_TAMPER = {
    "metrics-line": _drop_a_call_row,
    "changed-output": _change_an_answer,
    "carried-line": _carry_an_unasked_item,
}


def _batch_before_scoring(fault: str, source: Path, gate) -> None:
    """끝난 묶음의 run을 채점 앞의 상태로 되돌리고 손을 댄 뒤, 실제 fcl eval이 채점하게 한다."""
    batch = gate / "batch"
    shutil.copytree(source / "batch", batch, ignore=shutil.ignore_patterns("*.report", "ledger.tsv"))
    for arm in judging.ARMS:
        for name in ("result.json", "score_meta.json"):
            (_run_of(batch, arm) / name).unlink()
    _TAMPER[fault](batch)
    gate.batch()


def _batch_with_a_killed_runtime(gate) -> None:
    """ctx-full의 과제를 하던 runtime을 SIGKILL로 끝낸다."""
    killed = []

    def kill():
        until = time.monotonic() + 240
        while time.monotonic() < until and not killed:
            time.sleep(0.01)
            try:
                events = (_run_of(gate / "batch", "ctx-full") / "events.jsonl").read_bytes()
            except (FileNotFoundError, ValueError):
                continue  # 아직 앞의 run이다
            lines = events.split(b"\n")
            if sum(b'"asked"' in line for line in lines) >= 3:
                pid = json.loads(lines[0])["pid"]
                assert pid in marked(gate.mark)
                os.kill(pid, signal.SIGKILL)
                killed.append(pid)

    watcher = threading.Thread(target=kill)
    watcher.start()
    gate.batch()
    watcher.join()
    if not killed:
        raise RuntimeError("no runtime was killed")


def _broken_main(fault: str, source: str, *argv: str) -> int:
    """`run_gate.py`의 본체를 고장 하나와 함께 돈다. session-ledger의 고장 말고는 ⑥, ⑦, 재현을 돌지 않는다."""
    script, _ = _import_gate(Path.cwd())
    if fault == "pinned-answer":  # 고정 revision의 모델이라는 models check의 답
        real = script.Gate.command

        def command(gate, name, *argv, **facts):
            record = real(gate, name, *argv, **facts)
            record["output"]["model"]["revision"] = PINNED_REVISION
            gate.write(f"commands/{name}.json", record)
            return record

        script.Gate.command = command
        return script.main(argv)
    if fault == "session-ledger":  # 처음부터 끝까지 돌고 그 명령 하나만 없는 run 폴더를 받는다
        real_command = script.Gate.command

        def without_a_run(gate, name, *argv, **facts):
            if name == "session-ledger":
                argv = [gate / "gone" if word == gate / SESSION_RUN else word for word in argv]
            return real_command(gate, name, *argv, **facts)

        script.Gate.command = without_a_run
        return script.main(argv)
    stages = [script.Gate.finish]
    if fault == "killed-runtime":
        stages.insert(0, _batch_with_a_killed_runtime)
    elif fault in _TAMPER:
        batch = functools.partial(_batch_before_scoring, fault, Path(source))
        batch.__name__ = fault
        stages.insert(0, batch)
    script.run = functools.partial(script.run, stages=stages)
    return script.main(argv)


# --- 한 번 돈 리허설 ---------------------------------------------------------------------------------


@dataclass
class Place:
    """코드가 깨끗한 사본, 무작위 초기화 소형 모델, 그리고 결과 밖에 쓰면 드러나는 빈 폴더 둘."""

    folder: Path

    def __post_init__(self):
        self.code = clean_tree.make(self.folder / "code")
        self.mark = f"fcl-test-{uuid.uuid4().hex}"
        self.home, self.tmp = self.folder / "home", self.folder / "tmp"
        self.home.mkdir()
        self.tmp.mkdir()
        blobs = self.folder / "hub/blobs"
        made = clean_tree.run(self.code, "python", "-m", "tests.p0.tiny_model", "--out", blobs,
                              "--seed", 0, "--world-names")  # fmt: skip
        assert made.returncode == 0, made.stderr
        self.model = self.folder / "hub/snapshots/random"
        self.model.mkdir(parents=True)
        for path in blobs.iterdir():
            (self.model / path.name).symlink_to(os.path.relpath(path, self.model))

    def python(self, *argv, results: Path | None = None):
        given = with_mark(clean_tree.environ(self.code), self.mark)
        given |= {"HOME": str(self.home), "TMPDIR": str(self.tmp)}
        given.pop("FCL_RESULTS_DIR", None)
        if results is not None:
            given["FCL_RESULTS_DIR"] = str(results)
        return clean_tree.run(self.code, "python", *argv, env=given, timeout=900)

    def gate(self, results: Path | None, *argv, base=TINY, broken=()):
        """스크립트를 부르고 (끝난 프로세스, 결과 레코드)를 돌려준다."""
        head = ("-m", "tests.p0.test_rehearsal_random_init", *broken) if broken else (SCRIPT,)
        ended = self.python(*head, "--base", base, "--model-dir", self.model, *argv, results=results)
        path = results and results / "gate_result.json"
        there = path is not None and records.may_exist(path)
        return ended, json.loads(path.read_bytes()) if there else None

    def names(self) -> list[str]:
        return tree(self.code)

    def close(self) -> None:
        for pid in marked(self.mark):
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)


def tree(folder: Path) -> list[str]:
    def stop(error):
        raise error

    return sorted(
        os.path.relpath(os.path.join(top, name), folder)
        for top, folders, names in os.walk(folder, onerror=stop) for name in (*folders, *names)
    )  # fmt: skip


@pytest.fixture(scope="module")
def place(tmp_path_factory):
    found = Place(tmp_path_factory.mktemp("gate"))
    yield found
    found.close()


@pytest.fixture(scope="module")
def rehearsed(place):
    """줄인 리허설 한 번. 뒤의 시험은 이 세계와 모델과 기록을 나눠 쓴다."""
    before, out = place.names(), place.folder / "results"
    ended, record = place.gate(out, "--rehearsal", "--reduced")
    assert record is not None, (ended.stdout, ended.stderr)
    return out, ended, record, before


@pytest.fixture
def finished(rehearsed, tmp_path):
    """끝난 결과 폴더의 사본. hard link이므로 고칠 때는 `_rewrite`로만 고친다."""
    target = tmp_path / "copy"
    shutil.copytree(rehearsed[0], target, copy_function=os.link)
    return target


def _states(steps) -> dict[str, str]:
    return {step["step"]: step["status"] for step in steps}


def _condition(steps, name: str) -> dict:
    (found,) = [row for step in steps for row in step["conditions"] if row["name"] == name]
    return found


def _failed(record) -> set[tuple[str, str]]:
    return {(row["step"], row["condition"]) for row in record["not_passed"]
            if row["status"] == "FAIL"}  # fmt: skip


# --- 리허설 -----------------------------------------------------------------------------------------


def test_a_random_init_rehearsal_passes_every_step_and_is_not_the_exit_gate(rehearsed):
    """무작위 초기화 소형 모델: 모든 단계가 PASS이고, 결과에 종료 gate가 아니라고 찍힌다."""
    _, ended, record, _ = rehearsed
    assert (ended.returncode, record["exit_code"], record["not_passed"]) == (0, 0, []), ended.stderr
    assert _states(record["steps"]) == dict.fromkeys(STEPS, "PASS")
    assert (record["rehearsal"], record["counts_as_exit_gate"], record["full_scope"]) == (
        True, False, False,
    )  # fmt: skip
    for step in record["steps"]:
        assert step["conditions"]
        for row in step["conditions"]:
            assert row["text"] and row["evidence"].keys() == {"commands", "run_ids", "values"}
    used = {name for step in record["steps"][1:8] for row in step["conditions"]
            for name in row["evidence"]["commands"]}  # fmt: skip
    assert {"eval", "session-first", "session-second", "session-without", "session-report"} <= used


def test_the_judge_rejects_the_old_error_for_hope(rehearsed, place):
    """성공한 실제 거부 기록에 옛 비교 코드를 넣은 판정기는 ①에서 FAIL이다."""
    out = rehearsed[0]
    script = [json.loads(line) for line in (out / "scripts/later-groups.jsonl").read_text().splitlines()]

    def option(line, name):
        return line["argv"][line["argv"].index(f"--{name}") + 1]

    assert [(option(line, "group"), option(line, "arm"), line["expect_error"]) for line in script] == [
        ("hope", "hope", "ARM_NOT_AVAILABLE"),
        ("melete", "mel-full", "GROUP_NOT_AVAILABLE"),
    ]
    command = json.loads((out / "commands/later-groups.json").read_bytes())
    assert (command["exit_code"], command["processes_left"]) == (0, 0)
    assert [line["expected"] for line in command["output"]] == [True, True]
    assert [line["error"]["code"] for line in command["output"]] == [
        "ARM_NOT_AVAILABLE", "GROUP_NOT_AVAILABLE",
    ]
    assert not records.may_exist(out / "later/runs")
    assert not records.may_exist(out / "later/state")

    judge = place.code / GATE / "gate_judge.py"
    source = judge.read_text(encoding="utf-8")
    current = 'line["expected"] is True and line["error"]["code"] == expected'
    stale = (
        'line["expected"] is True and line["error"]["code"] == (\n'
        '            GROUP_NOT_AVAILABLE if expected == ARM_NOT_AVAILABLE else expected\n'
        "        )"
    )
    assert source.count(current) == 1
    try:
        judge.write_text(source.replace(current, stale, 1), encoding="utf-8")
        ended = clean_tree.run(place.code, "python", GATE / "gate_judge.py", out)
    finally:
        judge.write_text(source, encoding="utf-8")
    assert judge.read_text(encoding="utf-8") == source
    assert ended.returncode == 1, ended.stderr
    result = json.loads(ended.stdout)
    assert result["exit_code"] == 1 and result["status"] == "FAIL"
    assert _failed(result) == {("①", "later-groups-refused")}
    row = _condition(result["steps"], "later-groups-refused")
    assert row["evidence"]["values"]["errors"]["hope"]["code"] == "ARM_NOT_AVAILABLE"
    assert row["evidence"]["values"]["errors"]["melete"]["code"] == "GROUP_NOT_AVAILABLE"


def test_the_rehearsal_asks_every_item_of_its_cells_with_a_random_init_model(rehearsed):
    """무작위 초기화 소형 모델: 관측의 in 28과 over2 66 문항. ctx-full의 over2는 모두 불가다."""
    record = rehearsed[2]
    items = _condition(record["steps"], "all-items")["evidence"]["values"]["items"]
    assert len(items) == 2 and all(row == {"in": 28, "over2": 66} for row in items.values())
    calls = _condition(record["steps"], "over-limit")["evidence"]["values"]["calls"]
    (full,) = [row for name, row in calls.items() if name.startswith("ctx-full")]
    assert full["over2"] == 0 < full["in"]


def test_the_result_names_what_real_commands_cannot_reach(rehearsed):
    limits = {row["what"]: row for row in rehearsed[2]["limits"]}
    (check,) = [row for what, row in limits.items() if "V0-21" in what]
    assert check["status"] == "실제 명령으로는 NOT RUN"
    for name in check["covered_by"]:
        path, _, test = name.partition("::")
        assert f"def {test}(" in (clean_tree.SOURCE / path).read_text(encoding="utf-8")
    refused = _condition(rehearsed[2]["steps"], "other-base-refused")["evidence"]["values"]
    assert refused["error"]["code"] == "REVISION_MISMATCH"
    assert refused["stage"] == ["명령의 대조(runtime을 띄우기 전)"] * 2
    assert any("/proc" in row["why"] and "시간 한도를 두지 않는다" in row["why"] for row in limits.values())
    assert all(row.keys() == {"what", "status", "why", "covered_by"} for row in limits.values())
    assert any("원격 감싸개" in what and row["status"] == "NOT RUN" for what, row in limits.items())


def test_a_random_init_rehearsal_writes_only_under_the_results_folder(place, rehearsed):
    """원격 실행과 같은 조건(FCL_RESULTS_DIR): 산출물이 그 아래에만 있고 프로세스가 남지 않는다."""
    out, _, record, before = rehearsed
    assert place.names() == before  # .git도 견준다
    assert tree(place.home) == [] and tree(place.tmp) == []
    assert marked(place.mark) == []
    outputs, irregular = records.hash_outputs(out)
    assert irregular == []
    tops = {name.partition("/")[0] for name in outputs}
    assert {"world", "batch", "session", "repeat-1", "repeat-2", "gate_result.json"} <= tops
    assert {path.name for path in place.folder.iterdir()} == {"code", "home", "tmp", "hub", "results"}
    told = (out / "gate_result.json").read_text() + "".join(
        path.read_text() for path in (out / "commands").iterdir()
    )
    assert str(place.folder) not in told  # 결과를 옮겨도 읽히고 host의 폴더를 싣지 않는다


def test_the_script_uses_only_commands():
    """runtime, backend, arm의 코드를 import하지 않는다. 문항이나 arm을 줄이는 인자도 없다."""
    folder = clean_tree.SOURCE / GATE
    sources = [path for path in folder.iterdir() if path.suffix == ".py"]
    assert {path.name for path in sources} == {"run_gate.py", "gate_judge.py", "gate_world.py"}
    for path in sources:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module, *(f"{node.module}.{alias.name}" for alias in node.names)]
            for name in names:
                assert not name.startswith(FORBIDDEN), (path.name, name)
    code = (
        f"import sys; sys.path.insert(0, {str(folder)!r}); import run_gate; "
        f"print([n for n in sys.modules if n.startswith({(*FORBIDDEN, 'torch')!r})])"
    )
    found = clean_tree.run(clean_tree.SOURCE, "python", "-c", code)
    assert (found.returncode, found.stdout.strip()) == (0, "[]"), found.stderr
    options = {name for action in script._parser()._actions for name in action.option_strings}
    assert options == {
        "-h", "--help", "--base", "--model-dir", "--tokenizer-dir", "--world-dir", "--device",
        "--dtype", "--out-dir", "--rehearsal", "--reduced",
    }  # fmt: skip


def test_the_model_folder_is_read_before_the_first_command(rehearsed):
    """실행 전의 모델과 코드의 목록은 models check보다 먼저 적힌다."""
    plan = json.loads((rehearsed[0] / "plan.json").read_bytes())
    first = json.loads((rehearsed[0] / "commands/models-check.json").read_bytes())
    assert first["order"] == 1
    assert first["output"]["model"]["files"].items() <= plan["model_files"]["model"].items()
    assert "RANDOM_INIT.json" in plan["model_files"]["tokenizer"]


def test_the_full_scope_is_fixed():
    assert judging.SCOPE == {
        "arms": ("base", "ctx-full"), "tiers": ("in", "near", "over2"), "renderings": ("obs", "doc"),
    }  # fmt: skip


# --- 거부 -------------------------------------------------------------------------------------------


def _refused_at_start(ended, record) -> set[str]:
    """종료 코드 2이고 시작 조건 뒤의 단계가 모두 NOT RUN이다. 걸린 조건의 이름을 돌려준다."""
    assert (ended.returncode, record["exit_code"]) == (2, 2), ended.stderr
    assert record["status"] == "FAIL" and record["counts_as_exit_gate"] is False
    assert set(list(_states(record["steps"]).values())[1:]) == {"NOT RUN"}
    return {name for step, name in _failed(record) if step == "start"}


def test_a_random_init_model_needs_the_rehearsal_flag(place, tmp_path):
    """무작위 초기화 소형 모델을 --rehearsal 없이 주면 세계도 만들지 않고 거부한다."""
    found = _refused_at_start(*place.gate(tmp_path / "out"))
    assert found == {"model-kind"} and not records.may_exist(tmp_path / "out/world")


def test_a_rehearsal_does_not_take_a_pinned_model(place, tmp_path):
    """고정 모델의 이름은 models check에서, 고정 revision이라는 답은 그 다음 조건에서 거부된다."""
    named = _refused_at_start(*place.gate(tmp_path / "name", "--rehearsal", base=PINNED))
    assert "models-check" in named
    ended, record = place.gate(tmp_path / "out", "--rehearsal", broken=("pinned-answer", "-"))
    assert _refused_at_start(ended, record) == {"model-kind"}


def test_changed_code_and_a_broken_world_stop_the_gate(place, rehearsed, tmp_path):
    changed = place.code / "tests/p0/later.txt"
    changed.write_text("x")
    try:
        found = _refused_at_start(*place.gate(tmp_path / "dirty", "--rehearsal", "--reduced"))
    finally:
        changed.unlink()
    assert found == {"code-clean"}

    world = tmp_path / "world"
    shutil.copytree(rehearsed[0] / "world", world)
    stream = world / files.STREAM_FILES["obs"]
    _edit_line(stream, 0, lambda row: {**row, "text": row["text"] + " And more."})
    given = ("--rehearsal", "--reduced", "--world-dir", world)
    assert _refused_at_start(*place.gate(tmp_path / "audit", *given)) == {"world-audit"}


def test_bad_arguments_are_refused_before_anything_is_written(place, tmp_path):
    def refused(results, *argv) -> str:
        ended, record = place.gate(results, *argv)
        assert ended.returncode == 2 and record is None, ended.stderr
        return ended.stderr

    assert "--reduced goes with --rehearsal" in refused(tmp_path / "a", "--reduced")
    assert not records.may_exist(tmp_path / "a")
    assert "--out-dir or the environment variable" in refused(None, "--rehearsal")
    (tmp_path / "used").mkdir()
    (tmp_path / "used/file").write_text("x")
    assert "not empty" in refused(tmp_path / "used", "--rehearsal")
    gone = ("--rehearsal", "--tokenizer-dir", tmp_path / "gone")
    assert "FileNotFoundError" in refused(tmp_path / "a", *gone)
    assert "outside" in refused(None, "--rehearsal", "--out-dir", place.code / "results")
    assert "outside FCL_RESULTS_DIR" in refused(
        tmp_path / "b", "--rehearsal", "--out-dir", tmp_path / "c"
    )


# --- 고장 난 run -------------------------------------------------------------------------------------


BROKEN_RUNS = [
    ("metrics-line", {("②", "stream-match"), ("④", "ledger-match"), ("④", "run-files")}),
    ("changed-output", {("④", "ledger-match"), ("④", "run-files")}),
    ("carried-line", {("③", "all-items"), ("④", "ledger-match")}),
    ("killed-runtime", {("③", "all-items"), ("④", "batch-ended")}),
]


@pytest.mark.parametrize(("fault", "wanted"), BROKEN_RUNS)
def test_a_broken_run_of_a_random_init_model_fails(place, rehearsed, tmp_path, fault, wanted):
    """무작위 초기화 소형 모델: 실제 스크립트가 고장 난 run을 FAIL로 끝내고 걸린 단계와 조건을 댄다."""
    ended, record = place.gate(
        tmp_path / "out", "--rehearsal", "--reduced", "--world-dir", rehearsed[0] / "world",
        broken=(fault, rehearsed[0]),
    )  # fmt: skip
    assert (ended.returncode, record["status"], record["exit_code"]) == (1, "FAIL", 1), ended.stderr
    assert record["errors"] == []
    assert wanted <= _failed(record), record["not_passed"]
    states = _states(record["steps"])
    assert states["start"] == "PASS" and {states["⑥"], states["⑦"]} == {"NOT RUN"}
    for _, name in wanted:
        assert name in ended.stderr
    assert marked(place.mark) == []


def test_a_failed_command_that_nothing_else_reads_fails_the_gate(place, rehearsed, tmp_path):
    """무작위 초기화 소형 모델: 처음부터 끝까지 돈 스크립트에서 세션의 장부를 보이는 명령만 실패한다."""
    ended, record = place.gate(
        tmp_path / "out", "--rehearsal", "--reduced", "--world-dir", rehearsed[0] / "world",
        broken=("session-ledger", "-"),
    )  # fmt: skip
    assert (ended.returncode, record["status"], record["errors"]) == (1, "FAIL", []), ended.stderr
    assert record["not_passed"] == [
        {"step": "⑥", "condition": "closed-and-scored", "status": "FAIL"},
        {"step": "outputs", "condition": "commands-ended", "status": "FAIL"},
    ]
    values = _condition(record["steps"], "commands-ended")["evidence"]["values"]
    assert values["wrong_exit"].keys() == {"session-ledger"} and values["missing"] == []
    assert marked(place.mark) == []


# --- 조건 하나씩 --------------------------------------------------------------------------------------


def _edit(path: Path, change) -> None:
    _rewrite(path, lambda data: json_bytes(change(json.loads(data))))


def _judged(out: Path, step: str) -> dict:
    (found,) = judging.judge(judging.Facts(out), (step,))
    return found


def _not_pass(steps) -> set[tuple[str, str]]:
    return {(step["step"], row["name"]) for step in steps for row in step["conditions"]
            if row["status"] != "PASS"}  # fmt: skip


def _lines(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def _write_lines(path: Path, rows) -> None:
    _rewrite(path, lambda _: b"".join(json_bytes(row) + b"\n" for row in rows))


def _edit_done(run: Path, change=lambda done: done) -> None:
    """`DONE`을 고치고 채점 파일이 적은 그 hash를 맞춘다."""
    _edit(run / "DONE", change)
    _score_again(run, done_sha256=records.sha256_file(run / "DONE"))


def _score_again(run: Path, **facts) -> None:
    """채점 파일(있으면)이 적은 사실을 바꾼다."""
    if records.may_exist(run / "score_meta.json"):
        _edit(run / "score_meta.json", lambda meta: {**meta, **facts})


def _bind(run: Path) -> None:
    """고친 run 폴더의 hash를 다시 맞춘다: 이벤트의 manifest, `DONE`의 목록, 채점 파일의 묶음.

    남는 것은 고친 값의 뜻뿐이다. 장부의 줄(`ledger.tsv`)은 맞추지 않는다.
    """
    sealed = records.sha256_file(run / "manifest.json")
    events = _lines(run / "events.jsonl")
    if events[0]["manifest_sha256"] != sealed:
        _write_lines(run / "events.jsonl", [
            {**row, "manifest_sha256": sealed} if "manifest_sha256" in row else row for row in events
        ])  # fmt: skip
    _score_again(run, manifest_sha256=sealed)
    _edit_done(run, lambda done: {
        **done, "outputs": {name: records.sha256_file(run / name) for name in done["outputs"]},
    })  # fmt: skip


def _bound(change):
    """run 폴더 하나를 고치는 함수(그 폴더를 돌려준다)의 뒤에 hash를 맞춘다."""

    @functools.wraps(change)
    def both(out):
        _bind(change(out))

    return both


def _batch(out: Path, arm: str = "base") -> Path:
    return _run_of(out / "batch", arm)


def _at(where, name: str, change):
    """`where(out)`의 run 폴더에 있는 JSON 파일 하나를 고치고 hash를 맞춘다."""

    def both(out):
        run = where(out)
        _edit(run / name, change)
        _bind(run)

    return both


def _in(path: str, change):
    """결과 폴더의 JSON 파일 하나를 고친다. run 폴더 밖의 것이다."""
    return lambda out: _edit(out / path, change)


def _with(*path, value):
    """그 자리의 값 하나를 바꾸는 함수. 값이 함수이면 있던 값에 부른다."""

    def change(record):
        inner = record
        for key in path[:-1]:
            inner = inner[key]
        inner[path[-1]] = value(inner[path[-1]]) if callable(value) else value
        return record

    return change


def _last_reasks(out: Path, change) -> None:
    """철회 뒤에 다시 물은 답을 모두 바꾼다."""

    def edit(data):
        rows = [json.loads(line) for line in data.splitlines()]
        return b"".join(json_bytes(change(row) if i >= 6 else row) + b"\n" for i, row in enumerate(rows))

    _rewrite(out / SESSION_RUN / "outputs/reasks.jsonl", edit)


def test_the_answers_after_a_retraction_do_not_decide(finished):
    """⑦의 답 변화율과 유지율은 값이다. 두 값을 양 끝으로 밀어도 판정이 같다."""
    before = _judged(finished, "⑦")
    assert before["status"] == "PASS"
    first = {}
    for line in (finished / SESSION_RUN / "outputs/predictions.jsonl").read_bytes().splitlines():
        row = json.loads(line)
        first[row["item_id"]] = row

    def answered(row, text):
        kept = {name: first[row["item_id"]][name] for name in ("response_kind", "retry_texts")}
        return {**row, "answer": {**row["answer"], **kept, "raw_text": text}}

    seen = []
    for text in ("another answer", None):
        _last_reasks(finished, lambda row, text=text: answered(
            row, first[row["item_id"]]["raw_text"] if text is None else text))  # fmt: skip
        values = judging.retraction_values(judging.Facts(finished))
        seen.append((values["grounded_changed_rate"], values["other_kept_rate"]))
        assert _judged(finished, "⑦") == before
    assert seen == [(1.0, 0.0), (0.0, 1.0)]
    assert values["grounded_items"] >= 1 and values["grounded_items"] + values["other_items"] == 28


def _another_digest(out):
    def change(record):
        close = next(r for r in record["output"] if r["command"] == "experience close")
        close["result"]["state_digest"] = "0" * 64
        return record

    _edit(out / "commands/session-without.json", change)


def _another_prompt(out):
    path = out / COMPARED_RUN / "outputs/calls.jsonl"
    _edit_line(path, 3, lambda row: {**row, "prompt_sha256": "0" * 64})
    _bind(out / COMPARED_RUN)


def _the_prompt_of_before(out):
    """두 세션의 prompt가 같아도 철회 앞의 것과 같으면 안 된다."""
    calls = out / SESSION_RUN / "outputs/calls.jsonl"
    lines = [json.loads(line) for line in calls.read_bytes().splitlines()]
    item = lines[0]["item_or_piece_id"]
    old = lines[0]["prompt_sha256"]
    for path in (calls, out / COMPARED_RUN / "outputs/calls.jsonl"):
        rows = path.read_bytes().splitlines()
        last = max(i for i, row in enumerate(rows)
                   if json.loads(row)["item_or_piece_id"] == item
                   and json.loads(row)["retry_index"] == 0)  # fmt: skip
        _edit_line(path, last, lambda row: {**row, "prompt_sha256": old})
    _bind(out / SESSION_RUN)
    _bind(out / COMPARED_RUN)


def _another_root(out):
    def change(record):
        record["source_root_ids"][5] = "0" * 64
        return record

    _edit(out / STATE / "snapshots/after-retract.json", change)


def _another_answer(out):
    _edit_line(out / SESSION_RUN / "outputs/reasks.jsonl", 2,
               lambda row: {**row, "answer": {**row["answer"], "raw_text": "another answer"}})  # fmt: skip
    _bind(out / SESSION_RUN)


def _another_token(out):
    """다시 물은 첫 문항의 출력 token id 하나."""
    path = out / SESSION_RUN / "outputs/calls.jsonl"
    rows = [json.loads(line) for line in path.read_bytes().splitlines()]
    item = json.loads((out / SESSION_RUN / "outputs/reasks.jsonl").read_bytes().splitlines()[0])["item_id"]
    second = [i for i, row in enumerate(rows)
              if row["item_or_piece_id"] == item and row["retry_index"] == 0][1]  # fmt: skip
    _edit_line(path, second, lambda row: {**row, "token_ids": [*row["token_ids"][:-1], 0]})
    _bind(out / SESSION_RUN)


def _same_pid(out):
    path = out / SESSION_RUN / "events.jsonl"
    events = [json.loads(line) for line in path.read_bytes().splitlines()]
    number = next(i for i, row in enumerate(events) if row["event"] == "resume")
    _edit_line(path, number, lambda row: {**row, "pid": events[0]["pid"]})
    _bind(out / SESSION_RUN)


def _hashed_nothing(out):
    """앞뒤가 같지만 아무 파일도 hash하지 않은 대조."""
    nothing = dict.fromkeys(("run", "state"), {"count": 0, "files": {}, "irregular": []})
    _edit(out / "commands/other-base.json",
          lambda record: {**record, "session_before": nothing, "session_after": nothing})  # fmt: skip


def _weights(event):
    """그 이벤트에 적힌 가중치 hash. start와 end는 묶음의 run, resume과 suspend는 ⑥의 run에 있다."""

    def change(out):
        batch = event in ("start", "end")
        folder = _run_of(out / "batch", "base") if batch else out / SESSION_RUN
        path = folder / "events.jsonl"
        events = [json.loads(line) for line in path.read_bytes().splitlines()]
        number = next(i for i, row in enumerate(events) if row["event"] == event)
        _edit_line(path, number, lambda row: {**row, "weights_sha256": "0" * 64})
        _bind(folder)

    return change


def _meta(name, value):
    """채점이 적은 사실 하나를 바꾼다."""

    def change(out):
        _edit(_run_of(out / "batch", "base") / "score_meta.json", lambda row: {**row, name: value})

    return change


def _answered_over_the_limit(out):
    path = _run_of(out / "batch", "ctx-full") / "outputs/predictions.jsonl"
    rows = [json.loads(line) for line in path.read_bytes().splitlines()]
    number = next(i for i, row in enumerate(rows) if row["tier"] == "over2")
    _edit_line(path, number, lambda row: {**row, "response_kind": "answer"})


def _unavailable_in_the_core(out):
    path = _run_of(out / "batch", "ctx-full") / "outputs/predictions.jsonl"
    _edit_line(path, 0, lambda row: {**row, "response_kind": "unavailable"})


def _a_call_over_the_limit(out):
    path = _run_of(out / "batch", "ctx-full") / "metrics.jsonl"
    rows = [json.loads(line) for line in path.read_bytes().splitlines()]
    (over,) = [row["segment_seq"] for row in rows if row["row_type"] == "segment"
               and (row["segment"], row["tier"]) == ("task", "over2")]  # fmt: skip
    number = max(i for i, row in enumerate(rows) if row["row_type"] == "call")
    _edit_line(path, number, lambda row: {**row, "segment_seq": over})


def _report_without_the_mark(out):
    (name,) = [name for name in os.listdir(out / "batch") if name.endswith(".report")]
    _rewrite(out / "batch" / name / "report.md",
             lambda data: data.replace(judging.REHEARSAL.encode(), b""))  # fmt: skip


def _early_task_accepted(out):
    def change(record):
        next(r for r in record["output"] if r["command"] == "task")["expected"] = False
        return record

    _edit(out / "commands/session-first.json", change)


def _another_repeat(out):
    run = _run_of(out / "repeat-2", "base")
    _edit_line(run / "outputs/predictions.jsonl", 0, lambda row: {**row, "raw_text": "another answer"})
    _bind(run)


def _another_token_count(out):
    path = _run_of(out / "repeat-2", "ctx-full") / "metrics.jsonl"
    lines = path.read_bytes().splitlines()
    number = next(i for i, line in enumerate(lines) if b'"row_type":"call"' in line)
    _edit_line(path, number, lambda row: {**row, "tokens_out": row["tokens_out"] - 1})
    _bind(path.parent)


def _another_model_file(out):
    def change(record):
        record["model_files"]["model"]["config.json"] = "0" * 64
        return record

    _edit(out / "after.json", change)


def _another_code_file(out):
    def change(record):
        record["code_files"]["names"].append("fcl/__pycache__")
        return record

    _edit(out / "after.json", change)


def _another_process_count(**counts):
    """eval의 기록의 남은 프로세스의 수. None이면 그 칸이 없는 기록이다."""

    def change(record):
        found = {**record, **counts}
        return {name: value for name, value in found.items() if name not in counts or value is not None}

    return _in("commands/eval.json", change)


def _a_link(out):
    (out / "batch/link").symlink_to("/nonexistent")


# 명령의 기록


def _exit(name: str, code: int = 1):
    return _in(f"commands/{name}.json", _with("exit_code", value=code))


def _shown(name: str, command: str, *path, value, nth: int = 0):
    """script의 기록에서 그 명령의 `nth`째 줄의 값 하나를 바꾼다."""

    def change(record):
        _with(*path, value=value)([row for row in record["output"] if row["command"] == command][nth])
        return record

    return _in(f"commands/{name}.json", change)


def _without(*names):
    """그 명령들의 기록이 없는 결과 폴더."""

    def change(out):
        for name in names:
            (out / f"commands/{name}.json").unlink()

    return change


def _an_unplanned_command(out):
    shutil.copyfile(out / "commands/eval.json", out / "commands/eval-again.json")


def _a_given_world(out):
    """세계를 받은 실행의 모양: 세계를 만드는 명령의 기록이 없다."""
    _edit(out / "plan.json", _with("world_given", value=True))
    _without("world-seeds", "world-generate")(out)


def _another_piece_retracted(out):
    """계획에 적힌 철회 대상이 다른 조각이다."""
    world = gate_world.World(out / "world")
    chosen = world.choose()
    piece = next(piece for piece in world.pieces if piece.piece_id != chosen.piece_id)
    other = {"piece_id": piece.piece_id, "root_id": root_id(piece.piece_id, piece.text)}
    _edit(out / "plan.json", _with("session", "retracted", value=lambda row: {**row, **other}))


def _swapped_roots(pieces):
    return [pieces[1], pieces[0], *pieces[2:]]


def _task_row(name: str, value):
    """`fcl ledger show`의 출력에서 run 전체의 과제 줄의 수 하나."""

    def change(record):
        (row,) = [row for row in record["output"]["rows"]
                  if (row["cell"], row["segment"]) == ("(run)", "task")]  # fmt: skip
        row[name] = value(row[name])
        return record

    return change


# run 폴더


def _session(out: Path) -> Path:
    return out / SESSION_RUN


def _compared(out: Path) -> Path:
    return out / COMPARED_RUN


def _repeat(out: Path, arm: str = "base", name: str = "repeat-2") -> Path:
    return _run_of(out / name, arm)


def _event(where, old: str, new: str):
    """세션을 여닫은 이벤트 하나의 이름을 바꾼다."""

    def change(out):
        events = _lines(where(out) / "events.jsonl")
        (number,) = [i for i, row in enumerate(events) if row["event"] == old]
        _edit_line(where(out) / "events.jsonl", number, lambda row: {**row, "event": new})
        return where(out)

    return _bound(change)


def _closed_as_invalid(out):
    _edit_done(_batch(out), lambda done: {**done, "status": "INVALID", "reason": "a broken record"})


def _an_extra_file(out):
    (_batch(out) / "outputs/notes.txt").write_text("x")


def _predictions_not_listed(out):
    _edit_done(_batch(out), lambda done: {**done, "outputs": {
        name: digest for name, digest in done["outputs"].items() if name != "outputs/predictions.jsonl"
    }})  # fmt: skip


def _of_another_run(out):
    _edit_done(_batch(out), lambda done: {**done, "run_id": _batch(out, "ctx-full").name})


def _without_done(where):
    return lambda out: (where(out) / "DONE").unlink()


def _drop_calls(run: Path, dropped) -> None:
    """장부의 호출 행과 그것과 짝인 원시 줄을 함께 뺀다."""
    calls, rows, kept = iter(_lines(run / "outputs/calls.jsonl")), [], []
    for row in _lines(run / "metrics.jsonl"):
        call = next(calls) if row["row_type"] == "call" else None
        if call is not None and dropped(row):
            continue
        rows.append(row)
        kept += [] if call is None else [call]
    _write_lines(run / "metrics.jsonl", rows)
    _write_lines(run / "outputs/calls.jsonl", kept)


@_bound
def _answers_without_a_call(out):
    """base의 over2에서 새로 답한 문항은 있는데 그 구간의 호출이 없다."""
    run = _batch(out)
    (over,) = [(row["clock_id"], row["segment_seq"]) for row in _lines(run / "metrics.jsonl")
               if row["row_type"] == "segment" and (row["segment"], row["tier"]) == ("task", "over2")]  # fmt: skip
    _drop_calls(run, lambda row: (row["clock_id"], row["segment_seq"]) == over)
    return run


@_bound
def _a_moved_item_answered_too(out):
    run = _batch(out)
    moved = _lines(run / "carried.jsonl")[0]
    rows = _lines(run / "outputs/predictions.jsonl")
    (first,) = [row for row in rows if row["item_id"] == moved["item_id"]]
    _write_lines(run / "outputs/predictions.jsonl", [*rows, {**first, "tier": moved["tier"]}])
    return run


@_bound
def _an_answer_less(out):
    run = _batch(out, "ctx-full")
    _write_lines(run / "outputs/predictions.jsonl", _lines(run / "outputs/predictions.jsonl")[:-1])
    return run


@_bound
def _a_first_call_less(out):
    """다시 물은 여섯 문항 밖의 문항 하나의, 철회 앞의 호출이 없다."""
    run, reasked = _session(out), json.loads((out / "plan.json").read_bytes())["session"]["reasked"]
    calls = [row for row in _lines(run / "metrics.jsonl") if row["row_type"] == "call"]
    first = calls[0]["clock_id"], calls[0]["segment_seq"]
    item = next(row["item_or_piece_id"] for row in calls if row["item_or_piece_id"] not in reasked)
    _drop_calls(run, lambda row: (row["clock_id"], row["segment_seq"], row["item_or_piece_id"])
                == (*first, item))  # fmt: skip
    return run


@_bound
def _unavailable_twice(out):
    """다시 물은 문항의 두 답이 모두 불가다. 두 답은 서로 같다."""
    run = _session(out)
    item = _lines(run / "outputs/reasks.jsonl")[0]["item_id"]
    _write_lines(run / "outputs/predictions.jsonl", [
        {**row, "response_kind": "unavailable"} if row["item_id"] == item else row
        for row in _lines(run / "outputs/predictions.jsonl")
    ])  # fmt: skip
    _edit_line(run / "outputs/reasks.jsonl", 0,
               lambda row: {**row, "answer": {**row["answer"], "response_kind": "unavailable"}})  # fmt: skip
    return run


def _reasks_after(change):
    """철회 뒤에 물은 줄들의 목록을 바꾼다."""

    @_bound
    def both(out):
        path = _session(out) / "outputs/reasks.jsonl"
        rows = _lines(path)
        _write_lines(path, [*rows[:6], *change(rows[6:])])
        return _session(out)

    return both


def _empty_repeats(out):
    """두 되풀이가 모두 아무것도 묻지 않았다. 서로 같기는 하다."""
    for name in judging.REPEATS:
        run = _repeat(out, "ctx-full", name)
        for path in ("outputs/predictions.jsonl", "outputs/calls.jsonl", "metrics.jsonl"):
            _write_lines(run / path, [])
        _bind(run)


def _one_repeat_twice(out):
    run = _repeat(out)
    shutil.rmtree(run)
    run.symlink_to(Path("..", "repeat-1", run.name))


def _one_folder_twice(out):
    """둘째 되풀이의 폴더 전체가 첫째를 가리킨다. run 폴더 자체는 link가 아니다."""
    shutil.rmtree(out / "repeat-2")
    (out / "repeat-2").symlink_to("repeat-1")


# 묶음의 이름표, 채점 파일, 장부의 줄


def _of_eval(change):
    """묶음 실행의 출력에 있는 run의 행들."""
    return _in("commands/eval.json", _with("output", "runs", value=change))


def _other_arm(row):
    return {**row, "arm": next(arm for arm in judging.ARMS if arm != row["arm"])}


def _two_renderings(out):
    """묶음에 문서 렌더링의 run 둘이 더 있는 모양. 관측의 run의 사본에 이름표만 바꾼 것이다."""
    made = []
    for arm in judging.ARMS:
        source = _batch(out, arm)
        target = source.with_name(source.name.replace("-obs-", "-doc-"))
        shutil.copytree(source, target, copy_function=os.link)
        _edit(target / "manifest.json", lambda row, name=target.name: {
            **row, "run_id": name, "data": {**row["data"], "rendering": "doc"}})  # fmt: skip
        made.append({"run_id": target.name, "arm": arm, "rendering": "doc"})
    _of_eval(lambda rows: [*rows, *made])(out)
    _edit(out / "plan.json", _with("scope", "renderings", value=["obs", "doc"]))


def _swapped_renderings(rows):
    other = {"obs": "doc", "doc": "obs"}
    return [{**row, "rendering": other[row["rendering"]]} if row["arm"] == "base" else row for row in rows]


def _both_arms(change):
    def both(out):
        for arm in judging.ARMS:
            change(lambda out, arm=arm: _batch(out, arm))(out)

    return both


def _manifest(where, *path, value):
    return _at(where, "manifest.json", _with(*path, value=value))


ANOTHER = "0" * 64
_another_tokenizer = _manifest(_batch, "data", "reference_tokenizer_sha256", value=ANOTHER)


def _swapped(name: str):
    """두 arm의 채점 파일을 맞바꾼다."""

    def change(out):
        one, two = (_batch(out, arm) / name for arm in judging.ARMS)
        left, right = one.read_bytes(), two.read_bytes()
        _rewrite(one, lambda _: right)
        _rewrite(two, lambda _: left)

    return change


def _a_moved_line_less(out):
    path = _batch(out) / "carried.jsonl"
    _write_lines(path, _lines(path)[:-1])


def _ledger_line(column: str, value: str):
    """장부의 끝 줄의 값 하나. 사슬의 끝 hash는 맞춘다."""

    def change(out):
        path = out / "batch/ledger.tsv"
        *before, last = path.read_bytes().splitlines()
        cells = last.decode().split("\t")
        assert cells[ledger.LEDGER_COLUMNS.index(column)] != value
        cells[ledger.LEDGER_COLUMNS.index(column)] = value
        last = "\t".join(cells).encode()
        _rewrite(path, lambda _: b"\n".join([*before, last]) + b"\n")
        _edit(out / "commands/eval.json", _with("output", "ledger_head", value=sha256_hex(last)))

    return change


# 보고서


def _report_file(name: str):
    def path(out):
        (found,) = [entry for entry in os.listdir(out / "batch") if entry.endswith(".report")]
        return out / "batch" / found / name

    return path


def _report_text(change):
    def both(out):
        _rewrite(_report_file("report.md")(out),
                 lambda data: change(data.decode(), _batch(out).name).encode())  # fmt: skip

    return both


def _another_report_grade(out):
    _edit(_report_file("report.json")(out), _with("runs", 0, "grade", value=1))


def _no_row_of_a_run(text, run_id):
    return "".join(line for line in text.splitlines(keepends=True) if not line.startswith(f"| {run_id} |"))


def _all_marks_on_one_run(text, run_id):
    """표시의 총수는 그대로이고 모두 한 run의 첫 행에 있다."""
    mark, lines = judging.REHEARSAL, text.splitlines(keepends=True)
    others = [i for i, line in enumerate(lines) if mark in line and not line.startswith(f"| {run_id} |")]
    for i in others:
        lines[i] = lines[i].replace(mark, "근거 아님")
    own = next(i for i, line in enumerate(lines) if line.startswith(f"| {run_id} |"))
    lines[own] = lines[own].replace(mark, ", ".join([mark] * (len(others) + 1)))
    found = "".join(lines)
    assert others and found.count(mark) == text.count(mark)
    return found


_empty_report = _report_text(lambda text, run_id: "")
_report_without_a_run = _report_text(_no_row_of_a_run)
_report_with_moved_marks = _report_text(_all_marks_on_one_run)
_report_with_a_mark = _report_text(lambda text, run_id: f"{text}\n{judging.REHEARSAL}\n")
_report_without_a_tier = _report_text(lambda text, run_id: text.replace("| over2 |", "| near |"))


# 고친 기록 하나와, 그것이 FAIL로 만드는 그 단계의 조건 하나
CHANGES = [
    ("start", "code-clean", _in("plan.json", _with("code", "dirty", value=True))),
    ("start", "model-kind", _in("plan.json", _with("rehearsal", value=False))),
    ("start", "model-kind", _in("plan.json", _with("scope", "tiers", value=["in"]))),
    ("start", "world-audit", _exit("world-seeds")),
    ("start", "world-audit", _exit("world-generate")),
    ("start", "world-audit", _exit("world-audit")),
    ("start", "world-audit", lambda out: _edit_line(
        out / "world" / files.STREAM_FILES["obs"], 0, lambda row: {**row, "text": row["text"] + " More."})),
    ("①", "opened", _shown("session-first", "session start", "result", "model", "id", value="another/model")),
    ("①", "opened", _shown("session-first", "session start", "result", "state_digest", value="")),
    ("①", "sealed-model", _manifest(_session, "code", "commit", value="1" * 40)),
    ("①", "sealed-model", _manifest(_batch, "code", value=lambda code: {
        **code, "dirty": True, "diff_sha256": ANOTHER})),
    ("①", "sealed-model", _manifest(_batch, "model", "files", "config.json", value=ANOTHER)),
    ("①", "sealed-model", _manifest(_session, "data", "reference_tokenizer_sha256", value=ANOTHER)),
    ("①", "sealed-model", _manifest(_session, "data", value=lambda data: {
        name: value for name, value in data.items() if name != "reference_tokenizer_sha256"})),
    ("①", "later-groups-refused", _in(
        "commands/later-groups.json", _with("output", 0, "error", "code", value="GROUP_NOT_AVAILABLE"))),
    ("①", "later-groups-refused", _in(
        "commands/later-groups.json", _with("output", 1, "error", "code", value="BAD_REQUEST"))),
    ("①", "later-groups-refused", lambda out: (out / "later/runs").mkdir(parents=True)),
    ("②", "root-ids", _shown(
        "session-first", "experience add", "result", "pieces", 5, "root_id", value=ANOTHER)),
    ("②", "source-ledger", lambda out: _edit_line(
        out / "batch" / f"{_batch(out).name}.state" / "source_ledger.jsonl", 3,
        lambda row: {**row, "root_id": ANOTHER})),
    ("②", "stream-match", _meta("stream_match", False)),
    ("②", "stream-match", _meta("stream_match", None)),
    ("③", "question-match", _meta("question_match", False)),
    ("③", "task-after-close", _early_task_accepted),
    ("③", "all-items", _a_moved_item_answered_too),
    ("③", "all-items", _an_answer_less),
    ("③", "all-items", _in(f"world/{files.CUTS_FILE}", _with(
        "obs", "near", "item_ids", value=lambda items: items[:-1]))),
    ("③", "over-limit", _answered_over_the_limit),
    ("③", "over-limit", _unavailable_in_the_core),
    ("③", "over-limit", _a_call_over_the_limit),
    ("③", "over-limit", _answers_without_a_call),
    ("④", "batch-ended", _exit("eval")),
    ("④", "batch-ended", _of_eval(lambda rows: [{**rows[0], "ledger": "FAILED"}, *rows[1:]])),
    ("④", "run-files", _closed_as_invalid),
    ("④", "run-files", _an_extra_file),
    ("④", "run-files", _predictions_not_listed),
    ("④", "run-files", _of_another_run),
    ("④", "evidence-eligible", _meta("evidence_eligible", True)),
    ("④", "evidence-eligible", _meta("manifest_sha256", ANOTHER)),
    ("④", "evidence-eligible", _meta("done_sha256", ANOTHER)),
    ("④", "evidence-eligible", _swapped("score_meta.json")),
    ("④", "evidence-eligible", _a_moved_line_less),
    ("④", "evidence-eligible", lambda out: (_batch(out) / "carried.jsonl").unlink()),
    ("④", "report", _report_without_the_mark),
    ("④", "report", _report_with_moved_marks),
    ("④", "report", _report_without_a_tier),
    ("④", "ledger-chain", _exit("ledger-verify")),
    ("④", "ledger-chain", _another_tokenizer),  # 줄은 봉인한 manifest의 hash를 적는다
    ("④", "ledger-chain", _in("commands/eval.json", _with("output", "ledger_head", value=ANOTHER))),
    *(("④", "ledger-chain", _ledger_line(column, value)) for column, value in (
        ("manifest_sha256", ANOTHER), ("metrics_sha256", ANOTHER), ("result_sha256", ANOTHER),
        ("arm", "base"), ("rendering", "doc"))),
    ("④", "ledger-show", _in("commands/ledger-show.json", _task_row("tokens_in", lambda n: n + 1))),
    ("⑤", "same-path", _both_arms(lambda where: _manifest(where, "data", "world_sha256", value=ANOTHER))),
    ("⑤", "same-path", _both_arms(
        lambda where: _manifest(where, "execution", "arm_manifest_sha256", value=ANOTHER))),
    ("⑤", "same-path", _another_tokenizer),
    ("⑤", "same-questions", _an_answer_less),
    ("⑥", "suspended", _shown("session-first", "session stop", "result", "run_state", value="OK")),
    ("⑥", "suspended", _in("commands/session-first.json", _with("processes_left", value=1))),
    ("⑥", "same-answers", _another_answer),
    ("⑥", "same-answers", _another_token),
    ("⑥", "same-answers", _unavailable_twice),
    ("⑥", "new-process", _same_pid),
    ("⑥", "new-process", _event(_session, "resume", "start")),
    ("⑥", "new-process", _event(_session, "suspend", "end")),
    ("⑥", "other-base-refused", _hashed_nothing),
    ("⑥", "other-base-refused", _in("commands/other-base.json", _with(
        "session_after", "state", "files", value=lambda found: {**found, "lock": ANOTHER}))),
    ("⑥", "other-base-refused", _in("commands/other-base.json", _with(
        "session_after", "run", "files", "events.jsonl", value=ANOTHER))),
    ("⑥", "other-base-refused", _in(
        "commands/other-base.json", _with("output", 1, "error", "code", value="BAD_REQUEST"))),
    ("⑥", "closed-and-scored", _exit("session-ledger")),
    ("⑥", "closed-and-scored", _in(
        "commands/session-ledger.json", _with("output", "run_id", value="gate-without"))),
    ("⑥", "closed-and-scored", _in(
        "commands/session-ledger.json", _task_row("model_ops", lambda n: n - 1))),
    ("⑥", "closed-and-scored", _without_done(_session)),
    ("⑥", "closed-and-scored", lambda out: _score_again(_session(out), manifest_sha256=ANOTHER)),
    ("⑦", "same-state", _another_digest),
    ("⑦", "same-state", _without_done(_compared)),
    ("⑦", "same-state", _reasks_after(lambda rows: rows[:1])),
    ("⑦", "same-state", _reasks_after(lambda rows: [])),
    ("⑦", "same-state", _reasks_after(lambda rows: [*rows, rows[0]])),
    ("⑦", "same-prompts", _another_prompt),
    ("⑦", "same-prompts", _the_prompt_of_before),
    ("⑦", "same-prompts", _a_first_call_less),
    ("⑦", "roots-kept", _another_root),
    ("⑦", "roots-kept", _shown(
        "session-without", "experience add", "result", "pieces", value=lambda rows: rows[:-1])),
    ("⑦", "roots-kept", _shown(
        "session-without", "experience add", "result", "pieces", value=_swapped_roots)),
    ("⑦", "roots-kept", _in("plan.json", _with("session", "retracted", "grounded", value=[]))),
    ("determinism", "weights-unchanged", _weights("start")),
    ("determinism", "weights-unchanged", _weights("end")),
    ("determinism", "weights-unchanged", _weights("suspend")),
    ("determinism", "weights-unchanged", _weights("resume")),
    ("determinism", "weights-unchanged", _event(_repeat, "end", "suspend")),
    ("determinism", "two-runs", _another_repeat),
    ("determinism", "two-runs", _another_token_count),
    ("determinism", "two-runs", _without_done(_repeat)),
    ("determinism", "two-runs", _empty_repeats),
    ("determinism", "two-runs", _one_repeat_twice),
    ("determinism", "two-runs", _one_folder_twice),
    ("determinism", "two-runs", _manifest(_repeat, "execution", "harness", "served_context_w", value=4096)),
    ("determinism", "model-files", _another_model_file),
    ("outputs", "commands-ended", _exit("session-ledger")),
    ("outputs", "commands-ended", _exit("world-seeds")),
    ("outputs", "commands-ended", _an_unplanned_command),
    ("outputs", "commands-ended", _in("plan.json", _with("world_given", value=True))),
    ("outputs", "commands-ended", _in(
        "plan.json", lambda plan: {name: plan[name] for name in plan if name != "world_given"})),
    ("outputs", "code-folder", _another_code_file),
    ("outputs", "no-process-left", _another_process_count(processes_left=1)),
    ("outputs", "no-process-left", _another_process_count(processes_after_kill=1)),
    ("outputs", "no-process-left", _another_process_count(processes_after_kill=None)),
    ("outputs", "no-process-left", _in("commands/eval.json", _with("processes_after_kill", value=None))),
    ("outputs", "regular-files", _a_link),
]  # fmt: skip

# 고친 기록 하나가 그 단계의 조건 여럿을 함께 깨는 것. 까닭은 줄마다 있다
TOGETHER = [
    # 모델을 확인하지 못했으면 어떤 모델인지도 모른다
    ("start", {"models-check", "model-kind"}, _exit("models-check")),
    # 장부의 줄도 result.json의 hash를 적는다
    ("④", {"evidence-eligible", "ledger-chain"}, _swapped("result.json")),
    # 등급은 채점 파일, 보고서, 장부의 줄이 함께 적는다
    ("④", {"not-judged", "evidence-eligible", "report", "ledger-chain"},
     lambda out: _edit(_batch(out) / "result.json", _with("grade", value=1))),
    # 이름표가 틀리면 어느 run의 것인지 알 수 없다: 묶음의 run을 쓰는 조건이 모두 FAIL이다
    ("④", {"not-judged", "ledger-match", "run-files", "evidence-eligible", "report", "ledger-chain",
           "ledger-show"},
     _of_eval(lambda rows: [_other_arm(row) for row in rows])),
    ("⑤", {"same-path", "same-questions"}, _of_eval(lambda rows: [_other_arm(row) for row in rows])),
    ("⑤", {"same-path", "same-questions"}, _of_eval(lambda rows: [*rows, rows[0]])),
    ("⑤", {"same-path", "same-questions"}, _of_eval(lambda rows: [rows[0], rows[0]])),
    # 계획의 대상은 철회한 root와도 견준다
    ("⑦", {"same-state", "roots-kept"}, _another_piece_retracted),
]  # fmt: skip


@pytest.mark.parametrize(("step", "name", "change"), CHANGES)
def test_one_changed_record_fails_its_condition(finished, step, name, change):
    """기록 하나를 고치면 그 조건만 FAIL이 된다."""
    assert _judged(finished, step)["status"] == "PASS"
    change(finished)
    found = _judged(finished, step)
    assert found["status"] == "FAIL"
    assert {row["name"] for row in found["conditions"] if row["status"] != "PASS"} == {name}


@pytest.mark.parametrize(("step", "names", "change"), TOGETHER)
def test_a_changed_record_fails_exactly_the_conditions_that_read_it(finished, step, names, change):
    change(finished)
    found = _judged(finished, step)
    assert {row["name"] for row in found["conditions"] if row["status"] == "FAIL"} == names
    assert {row["status"] for row in found["conditions"] if row["name"] not in names} <= {"PASS"}


def test_the_changes_do_not_reach_the_records_they_are_made_from(rehearsed, tmp_path):
    """사본은 hard link다. 위의 고침을 모두 해 보아도 원본의 파일은 그대로다."""
    before = records.hash_outputs(rehearsed[0])
    for number, (_, _, change) in enumerate([*CHANGES, *TOGETHER]):
        copy = tmp_path / str(number)
        shutil.copytree(rehearsed[0], copy, copy_function=os.link)
        change(copy)
        shutil.rmtree(copy)
    assert records.hash_outputs(rehearsed[0]) == before


# 단계 → 조건. 조건을 빼거나 이름을 바꾸면 여기서 드러난다
CONDITIONS = {
    "start": ["models-check", "model-kind", "code-clean", "world-audit"],
    "①": ["opened", "sealed-model", "later-groups-refused"],
    "②": ["root-ids", "source-ledger", "stream-match"],
    "③": ["task-after-close", "all-items", "question-match", "over-limit"],
    "④": ["batch-ended", "not-judged", "ledger-match", "run-files", "evidence-eligible", "report",
          "ledger-chain", "ledger-show"],
    "⑤": ["same-path", "same-questions"],
    "⑥": ["suspended", "other-base-refused", "new-process", "same-answers", "closed-and-scored"],
    "⑦": ["same-state", "same-prompts", "roots-kept"],
    "determinism": ["two-runs", "weights-unchanged", "model-files"],
    "outputs": ["commands-ended", "code-folder", "regular-files", "no-process-left"],
}  # fmt: skip


def test_every_condition_has_a_record_that_fails_it():
    """조건 39개의 표는 고정이고, 저마다 그것을 FAIL로 만드는 시험이 있다."""
    table = {(step, name) for step, names in CONDITIONS.items() for name in names}
    assert list(CONDITIONS) == STEPS and len(table) == 39
    assert [(one.step, one.name) for one in judging.CONDITIONS] == [
        (step, name) for step, names in CONDITIONS.items() for name in names
    ]
    changed = {(step, name) for step, name, _ in CHANGES}
    changed |= {(step, name) for step, names, _ in TOGETHER for name in names}
    by_script = {pair for _, wanted in BROKEN_RUNS for pair in wanted}
    assert changed | by_script == table


# --- 조건마다의 나머지: 까닭과 대조군 -------------------------------------------------------------------------


@pytest.mark.parametrize(("where", "step", "name"), [
    (_batch, "④", "run-files"), (_session, "⑥", "closed-and-scored"),
    (_compared, "⑦", "same-state"), (_repeat, "determinism", "two-runs"),
])  # fmt: skip
def test_a_changed_file_of_a_closed_run_is_named(finished, where, step, name):
    """파일 하나의 bytes만 바뀌었고 아무 hash도 맞추지 않은 기록."""
    _rewrite(where(finished) / "totals.json", lambda data: data + b" ")
    found = _judged(finished, step)
    assert {row["name"] for row in found["conditions"] if row["status"] != "PASS"} == {name}
    row = _condition([found], name)
    assert row["status"] == "FAIL" and "totals.json" in json.dumps(row["evidence"]["values"])


def test_the_files_after_done_are_those_of_the_scorer():
    """채점기의 모듈은 arm의 코드를 불러 스크립트가 import하지 못한다. 목록이 갈라지면 여기서 드러난다."""
    assert judging.AFTER_DONE == integrity.AFTER_DONE
    assert set(judging.MUST_BE_LISTED) <= set(integrity.REQUIRED_OUTPUTS)


def test_a_missing_command_is_not_run_and_a_given_world_needs_no_maker(finished):
    _without("session-ledger")(finished)
    found = _judged(finished, "outputs")
    assert {row["name"]: row["status"] for row in found["conditions"] if row["status"] != "PASS"} == {
        "commands-ended": "NOT RUN"
    }
    assert "session-ledger" in _condition([found], "commands-ended")["evidence"]["values"]["reason"]


def test_a_world_that_was_given_has_no_command_that_made_it(finished):
    _a_given_world(finished)
    steps = judging.judge(judging.Facts(finished), ("start", "outputs"))
    assert _not_pass(steps) == set()
    _edit(finished / "plan.json", _with("world_given", value=False))
    (start, outputs) = judging.judge(judging.Facts(finished), ("start", "outputs"))
    assert _condition([start], "world-audit")["status"] == "NOT RUN"
    assert _condition([outputs], "commands-ended")["status"] == "NOT RUN"


@pytest.mark.parametrize("name", ["world-seeds", "world-generate"])
def test_the_command_that_did_not_make_the_world_is_named(finished, name):
    _exit(name, 3)(finished)
    values = _condition([_judged(finished, "start")], "world-audit")["evidence"]["values"]
    assert values["wrong_exit"] == {name: 3}


def test_a_plan_without_the_new_field_fails_by_its_name(finished):
    """앞의 판이 남긴 계획: 받은 세계인지 알 수 없으면 돌기로 한 명령도 알 수 없다."""
    _edit(finished / "plan.json", lambda plan: {name: plan[name] for name in plan if name != "world_given"})
    row = _condition([_judged(finished, "outputs")], "commands-ended")
    assert row["status"] == "FAIL" and "world_given" in row["evidence"]["values"]["reason"]


@pytest.mark.parametrize("change", [_another_repeat, _another_token_count])
def test_repeats_that_differ_are_told_from_broken_ones(finished, change):
    change(finished)
    values = _condition([_judged(finished, "determinism")], "two-runs")["evidence"]["values"]
    assert values["different"] in (["base/obs"], ["ctx-full/obs"]) and values["broken"] == {}


def test_renderings_that_change_places_are_seen(finished):
    """렌더링 둘을 흉내 낸 기록은 PASS이고, 한 arm의 두 이름표를 맞바꾸면 FAIL이다."""
    _two_renderings(finished)
    assert _condition([_judged(finished, "⑤")], "same-path")["status"] == "PASS"
    _of_eval(_swapped_renderings)(finished)
    row = _condition([_judged(finished, "⑤")], "same-path")
    assert row["status"] == "FAIL" and "eval shows" in row["evidence"]["values"]["reason"]


def test_a_refusal_with_another_text_is_unknown_and_does_not_decide(finished):
    """거부의 단계는 줄마다 글로 적는다. 아는 글이 아니면 미확인이고 상태는 그대로다."""
    _in("commands/other-base.json", _with("output", 1, "error", "message", value="no"))(finished)
    row = _condition([_judged(finished, "⑥")], "other-base-refused")
    assert row["status"] == "PASS"
    assert row["evidence"]["values"]["stage"] == [judging.AT_COMMAND, judging.AT_UNKNOWN]


def test_the_texts_of_the_runtime_are_those_of_its_code():
    """단계를 가르는 글이 runtime의 코드에 그대로 있다."""
    folder = clean_tree.SOURCE / "fcl/runtime"
    code = "".join(path.read_text(encoding="utf-8") for path in folder.rglob("*.py"))
    assert [text for text in judging.REFUSED_AT[judging.AT_RUNTIME] if text not in code] == []
    told = "the base weights are not those of the suspended run"
    assert judging._refused_at(told) == judging.AT_RUNTIME


def test_the_rows_are_read_from_what_the_report_writes(rehearsed):
    """행을 읽는 도우미의 형식은 보고서를 만드는 코드가 실제로 낸 글의 것이다."""
    out = rehearsed[0]
    listed = json.loads(_report_file("report.json")(out).read_bytes())["runs"]
    # report.json은 없는 값을 글로 채웠으므로 run 폴더에서 다시 만든다
    runs = [describe_run(out / "batch" / row["run_id"]) for row in listed]
    text = render_markdown(runs)
    assert text == _report_file("report.md")(out).read_text(encoding="utf-8")
    rows = judging._marked_rows(text)
    for run in runs:
        own = rows[run["run_id"]]
        assert own and all(cells[0] == judging.REHEARSAL for cells in own)
        assert own[0][-1] == run["world_sha256"]
        assert ["near", "NOT RUN"] in [cells[1:] for cells in own]  # 돌지 않은 칸
    noted = [{**runs[0], "invalid_reasons": ["a reason"]}, runs[1]]
    text = render_markdown(noted)
    assert f"- {runs[0]['run_id']}: INVALID" in text  # 덧붙임의 줄은 행이 아니다
    assert len(judging._marked_rows(text)[runs[0]["run_id"]]) == len(rows[runs[0]["run_id"]])


def test_the_first_check_is_in_the_evidence_of_every_condition_that_reads_it(rehearsed):
    steps = judging.judge(judging.Facts(rehearsed[0]))
    for name in ("model-kind", "sealed-model", "model-files"):
        used = _condition(steps, name)["evidence"]["commands"]
        assert "models-check" in used, name


def test_a_partly_asked_retraction_has_no_rates(finished):
    _reasks_after(lambda rows: rows[:1])(finished)
    values = judging.retraction_values(judging.Facts(finished))
    assert (values["grounded_changed_rate"], values["other_kept_rate"]) == (None, None)
    assert values["asked_items"] == 1 and values["reason"]


def test_a_command_that_did_not_run_is_not_a_pass(finished):
    """기록이 없으면 NOT RUN이고 전체도 PASS가 아니다. 0이 아닌 코드로 끝난 명령은 FAIL이다."""
    (finished / "commands/session-without.json").unlink()
    found = _judged(finished, "⑦")
    assert {row["status"] for row in found["conditions"]} == {"NOT RUN"}
    steps = judging.judge(judging.Facts(finished))
    assert judging.overall(steps) == "NOT RUN"

    _edit(finished / "commands/session-second.json", lambda record: {**record, "exit_code": 1})
    assert _judged(finished, "⑦")["status"] == "FAIL"


def test_stages_that_did_not_run_end_with_a_code_other_than_zero(place, rehearsed, tmp_path):
    """무작위 초기화 소형 모델: FAIL이 없어도 돌지 않은 단계가 있으면 NOT RUN이고 종료 코드가 4다."""
    ended, record = place.gate(
        tmp_path / "out", "--rehearsal", "--reduced", "--world-dir", rehearsed[0] / "world",
        broken=("nothing-ran", "-"),
    )  # fmt: skip
    assert (ended.returncode, record["status"], record["errors"]) == (4, "NOT RUN", [])
    assert set(list(_states(record["steps"]).values())[1:8]) == {"NOT RUN"}


def _as_pinned(out: Path) -> None:
    """리허설의 기록을 고정 모델의 기본 실행이 남길 모양으로 바꾼다. 조건을 시험하는 가짜 기록이다.

    고친 run마다 hash를 다시 맞춘다. 장부의 줄과 세션을 연 명령의 출력은 리허설의 것 그대로다(`PINNED_LEFT`).
    """
    _edit(out / "plan.json", lambda plan: {**plan, "rehearsal": False})

    def checked(record):
        record["output"]["model"]["revision"] = PINNED_REVISION
        return record

    _edit(out / "commands/models-check.json", checked)
    (report,) = [out / "batch" / name for name in os.listdir(out / "batch") if name.endswith(".report")]
    for name in ("report.json", "report.md"):
        _rewrite(report / name, lambda data: data.replace(b'"rehearsal":true', b'"rehearsal":false')
                 .replace(judging.REHEARSAL.encode(), "근거 자격 있음".encode()))  # fmt: skip
    for run in [*(_run_of(out / "batch", arm) for arm in judging.ARMS), out / SESSION_RUN]:
        model = {"revision": PINNED_REVISION, "weights_origin": "pinned-revision"}
        _edit(run / "manifest.json", lambda row: {**row, "model": {**row["model"], **model}})
        _edit(run / "score_meta.json", lambda row: {
            **row, "rehearsal": False, "evidence_eligible": True, "evidence_blockers": []})  # fmt: skip
        _bind(run)


def test_a_real_run_needs_eligible_evidence(finished):
    """기본 실행의 조건: 리허설의 기록으로는 FAIL이고, 근거 자격이 있는 기록이면 PASS다."""
    _edit(finished / "plan.json", lambda plan: {**plan, "rehearsal": False})
    steps = judging.judge(judging.Facts(finished), ("start", "①", "④"))
    assert {(s["step"], r["name"]) for s in steps for r in s["conditions"] if r["status"] == "FAIL"} == {
        ("start", "model-kind"), ("①", "sealed-model"), ("④", "evidence-eligible"), ("④", "report"),
    }  # fmt: skip
    _as_pinned(finished)
    steps = judging.judge(judging.Facts(finished), ("start", "①", "④"))
    for step, name in (("start", "model-kind"), ("①", "sealed-model"),
                       ("④", "evidence-eligible"), ("④", "report")):  # fmt: skip
        assert _condition(steps, name)["status"] == "PASS", (step, name)


# 리허설의 기록을 기본 실행의 모양으로 바꾼 뒤에도 PASS가 아닌 조건
PINNED_LEFT = {
    ("①", "opened"),  # 세션을 연 명령의 출력에는 무작위 초기화의 revision이 남아 있다
    ("④", "ledger-chain"),  # 장부의 줄은 고치기 앞의 manifest의 hash를 적었다
}


@pytest.fixture
def pinned(finished):
    _as_pinned(finished)
    return finished


def test_the_records_of_a_real_run_leave_the_known_conditions(pinned):
    """고정 모델의 기본 실행 모양에서 PASS가 아닌 것은 다시 맞추지 않은 기록의 것뿐이다."""
    assert _not_pass(judging.judge(judging.Facts(pinned))) == PINNED_LEFT


@pytest.mark.parametrize(("name", "change"), [
    ("evidence-eligible", _meta("evidence_eligible", False)),
    ("report", _empty_report),
    ("report", _report_without_a_run),
    ("report", _another_report_grade),
    ("report", _report_with_a_mark),
])  # fmt: skip
def test_one_changed_record_of_a_real_run_fails_its_condition(pinned, name, change):
    change(pinned)
    steps = judging.judge(judging.Facts(pinned))
    assert _condition(steps, name)["status"] == "FAIL"
    assert _not_pass(steps) == PINNED_LEFT | {("④", name)}


@pytest.mark.parametrize("change", [_empty_report, _report_without_a_run, _another_report_grade])
def test_a_report_of_a_rehearsal_shows_every_run(finished, change):
    change(finished)
    assert _not_pass([_judged(finished, "④")]) == {("④", "report")}


@pytest.mark.parametrize("real", [False, True])
@pytest.mark.parametrize("value", [None, 0, "", "true"])
def test_eligibility_is_true_or_false(finished, real, value):
    """참도 거짓도 아닌 근거 자격은 리허설에서도 기본 실행에서도 맞지 않는다."""
    if real:
        _as_pinned(finished)
    _meta("evidence_eligible", value)(finished)
    steps = judging.judge(judging.Facts(finished))
    assert _condition(steps, "evidence-eligible")["status"] == "FAIL"
    assert _not_pass(steps) == (PINNED_LEFT if real else set()) | {("④", "evidence-eligible")}


# --- 스크립트의 부분 ------------------------------------------------------------------------------------


def _options(folder: Path, **given) -> SimpleNamespace:
    names = {"base": TINY, "model_dir": folder / "model", "tokenizer_dir": None, "world_dir": None,
             "device": "cpu", "dtype": "float32", "rehearsal": True, "reduced": True}  # fmt: skip
    return SimpleNamespace(**{**names, **given})


@pytest.mark.parametrize(("code", "called"), [
    (1, ["world-seeds"]), (0, ["world-seeds", "world-generate", "world-audit"]),
])  # fmt: skip
def test_a_world_is_not_made_from_the_output_of_a_failed_command(tmp_path, monkeypatch, code, called):
    names = []

    def command(gate, name, *argv, **facts):
        names.append(name)
        return {"exit_code": code if name == "world-seeds" else 0, "output": 1000000}

    monkeypatch.setattr(script.Gate, "command", command)
    script.Gate(_options(tmp_path), tmp_path / "out").world()
    assert names == called


def test_a_start_that_raises_is_not_an_empty_success(tmp_path, monkeypatch, capsys):
    """조건을 하나도 매기지 못한 단계는 PASS가 아니고, 요약에 그 단계가 있다."""

    def start(gate):
        raise OSError("no")

    monkeypatch.setattr(script.Gate, "start", start)
    record = script.run(_options(tmp_path), tmp_path)
    assert (record["exit_code"], record["status"]) == (2, "FAIL")
    assert record["not_passed"] == [
        {"step": step, "condition": None, "status": "NOT RUN"} for step in STEPS
    ]
    script._tell(record)
    assert "start: OSError" in capsys.readouterr().err
    assert judging._worst([]) == judging.overall([]) == "NOT RUN"


def test_values_that_cannot_be_computed_say_so_and_do_not_decide(rehearsed, finished, monkeypatch):
    def broken(facts):
        raise ZeroDivisionError

    monkeypatch.setattr(script.Gate, "start",
                        lambda gate: judging.judge(judging.Facts(gate.out), ("start",)))  # fmt: skip
    monkeypatch.setattr(judging, "retraction_values", broken)
    (finished / "gate_result.json").unlink()  # hard link다: 새로 쓰게 한다
    record = script.run(_options(finished), finished, stages=())
    assert record["values"] == {"retraction": {"error": "ZeroDivisionError"}}
    assert (record["status"], record["exit_code"], record["not_passed"]) == ("PASS", 0, [])
    assert _names_and_states(record["steps"]) == _names_and_states(rehearsed[2]["steps"])


def test_a_left_process_is_counted_and_ended(tmp_path):
    """끝내기 앞의 수와, 끝낸 뒤에 다시 센 수."""
    gate = script.Gate(_options(tmp_path), tmp_path)
    left = subprocess.Popen(["sleep", "60"], env=gate.environ)
    try:
        assert gate._end_left() == (1, 0)
        assert left.wait(timeout=10) == -signal.SIGKILL
        assert gate._end_left() == (0, 0)
    finally:
        left.kill()
        left.wait()


def test_a_process_that_does_not_end_is_counted_again(tmp_path, monkeypatch):
    """끝내라고 한 뒤에도 남은 프로세스는 다시 센 수에 있다. 프로세스를 찾는 자리와 시계는 대역이다."""
    clock = iter(range(0, 1000, 2))
    monkeypatch.setattr(script, "time", SimpleNamespace(monotonic=lambda: next(clock), sleep=lambda _: None))
    monkeypatch.setattr(script, "_marked", lambda mark: [7, 8])
    told = []
    monkeypatch.setattr(script.os, "kill", lambda pid, number: told.append((pid, number)))
    assert script.Gate(_options(tmp_path), tmp_path)._end_left() == (2, 2)
    assert told == [(7, signal.SIGKILL), (8, signal.SIGKILL)]


# --- 다시 판정 -----------------------------------------------------------------------------------------


def _names_and_states(steps) -> list:
    return [(step["step"], step["status"], [(row["name"], row["status"]) for row in step["conditions"]])
            for step in steps]  # fmt: skip


def _judge_again(out: Path):
    """실제 명령으로 다시 판정한다. (종료 코드, 출력). 폴더에는 아무것도 쓰지 않는다."""
    before = tree(out), records.hash_outputs(out)
    ended = clean_tree.run(clean_tree.SOURCE, "python", GATE / "gate_judge.py", out)
    assert (tree(out), records.hash_outputs(out)) == before
    return ended.returncode, json.loads(ended.stdout) if ended.stdout else ended.stderr


def test_a_moved_result_folder_is_judged_the_same(rehearsed, finished):
    code, found = _judge_again(finished)
    assert (code, found["exit_code"], found["status"], found["not_passed"]) == (0, 0, "PASS", [])
    assert _names_and_states(found["steps"]) == _names_and_states(rehearsed[2]["steps"])
    assert (found["counts_as_exit_gate"], found["full_scope"], found["rehearsal"]) == (False, False, True)


@pytest.mark.parametrize(("change", "wanted", "status"), [
    (_exit("session-ledger"), 1, "FAIL"),
    (_without("session-ledger"), 4, "NOT RUN"),
    (_in("gate_result.json", _with("errors", value=["session: OSError: no"])), 1, "FAIL"),
    (lambda out: _rewrite(out / "gate_result.json", lambda _: b"{"), 1, "FAIL"),
    (lambda out: (out / "gate_result.json").unlink(), 0, "PASS"),
    (_in("plan.json", _with("scope", "tiers", value=["in"])), 2, "FAIL"),
])  # fmt: skip
def test_a_changed_result_folder_is_judged_from_its_records(finished, change, wanted, status):
    """저장된 판정이 PASS여도 기록에서 다시 매긴다. 저장된 것 가운데 잇는 것은 errors뿐이다."""
    change(finished)
    code, found = _judge_again(finished)
    assert (code, found["exit_code"], found["status"]) == (wanted, wanted, status)
    assert found["counts_as_exit_gate"] is False
    assert ("없다" in found["note"]) is not records.may_exist(finished / "gate_result.json")
    if wanted == 2:
        assert [row["condition"] for row in found["not_passed"]] == ["model-kind", *[None] * 9]


def test_a_refused_or_unreadable_folder_is_refused_again(place, finished, tmp_path):
    """무작위 초기화 소형 모델: 시작에서 거부된 결과 폴더와, 계획을 읽지 못하는 폴더는 2다."""
    assert _refused_at_start(*place.gate(tmp_path / "out")) == {"model-kind"}
    code, found = _judge_again(tmp_path / "out")
    assert (code, found["exit_code"]) == (2, 2)
    assert ("start", "model-kind") in _failed(found)
    _rewrite(finished / "plan.json", lambda _: b"{")
    assert _judge_again(finished)[0] == 2
    (finished / "plan.json").unlink()
    assert _judge_again(finished)[0] == 2
    gone = clean_tree.run(clean_tree.SOURCE, "python", GATE / "gate_judge.py", tmp_path / "gone")
    assert gone.returncode == 2 and not records.may_exist(tmp_path / "gone")


@pytest.mark.parametrize(("scope", "rehearsal", "counts"), [
    (judging.SCOPE, False, True), (judging.SCOPE, True, False), (judging.REDUCED, False, False),
])  # fmt: skip
def test_only_a_whole_real_pass_counts_as_the_exit_gate(scope, rehearsal, counts):
    steps = [{"step": step, "status": "PASS"} for step in STEPS]
    plan = {name: list(values) for name, values in scope.items()}
    assert judging.conclude(steps, [], plan, rehearsal)["counts_as_exit_gate"] is counts
    assert judging.conclude(steps, ["x"], plan, rehearsal)["counts_as_exit_gate"] is False
    steps[3] = {"step": "③", "status": "NOT RUN"}
    found = judging.conclude(steps, [], plan, rehearsal)
    assert (found["exit_code"], found["counts_as_exit_gate"]) == (4, False)


# --- 철회할 조각과 그 조각만 없는 세계 -----------------------------------------------------------------------


def test_the_retracted_piece_follows_the_rule(rehearsed):
    world = gate_world.World(rehearsed[0] / "world")
    chosen = world.choose()
    own = world.stmts[chosen.piece_id]
    assert chosen == world.choose() and chosen.first_in_session
    core = [item for item in world.items
            if item.answerable and item.band == 0 and own & set(item.evidence_stmts)]  # fmt: skip
    assert core and {item.item_id for item in core} <= set(chosen.grounded)
    others = [piece for piece in world.pieces if piece.piece_id != chosen.piece_id]
    assert len(others) == len(world.pieces) - 1
    assert not any(own & world.stmts[piece.piece_id] for piece in others)


@pytest.mark.parametrize("position", [0, 1, 10, -1])
def test_the_world_without_a_piece_is_a_whole_world(rehearsed, tmp_path, position):
    """그 조각의 글만 없고, 남은 조각은 차례와 글이 그대로이며 폴더의 검사를 지난다. -1은 마지막 조각이다."""
    world = gate_world.World(rehearsed[0] / "world")
    position %= len(world.pieces)
    gone = world.pieces[position].piece_id
    gate_world.write_without(world, gone, tmp_path / "w")
    assert files.validate_world_dir(tmp_path / "w") == []
    found = gate_world.World(tmp_path / "w")
    assert found.roots() == [root for i, root in enumerate(world.roots()) if i != position]
    assert {tier: found.cuts["obs"][tier]["pieces"] for tier in vocab.TIERS} == {
        tier: world.cuts["obs"][tier]["pieces"] - 1 for tier in vocab.TIERS
    }


if __name__ == "__main__":
    sys.exit(_broken_main(*sys.argv[1:]))

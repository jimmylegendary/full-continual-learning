"""종료 gate 스크립트(`experiments/p0/gate`)의 시험. **무작위 초기화 소형 모델, 종료 gate의 근거 아님.**

- 리허설 한 번을 실제 자식 프로세스로 돈다(`--reduced`: 관측 렌더링, in과 over2 칸, ⑥과 ⑦). 코드는 깨끗한 사본이고
  모델 폴더는 Hugging Face cache처럼 link로 된 것이다. 전체 범위의 리허설은 여기서 돌지 않는다.
- 고장: 채점 앞의 run에 손을 대거나 runtime을 죽이고 실제 스크립트가 FAIL로 잡는지 본다. 이 파일을
  `python -m`으로 부르면 그 고장을 넣은 스크립트가 된다(`_broken_main`).
- 조건: 끝난 결과 폴더의 사본에서 기록 하나를 고치고 판정만 다시 한다. 모델을 부르지 않는다.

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
import sys
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import pytest

from fcl.contracts import files, vocab
from fcl.contracts.canon import json_bytes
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


_, judging = _import_gate(clean_tree.SOURCE)
import gate_world  # noqa: E402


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
    """`run_gate.py`의 본체를 고장 하나와 함께 돈다. ⑥, ⑦, 재현은 돌지 않는다."""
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
    assert refused["error"]["code"] == "REVISION_MISMATCH" and "명령의 대조" in refused["stage"]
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
    script, _ = _import_gate(clean_tree.SOURCE)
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


@pytest.mark.parametrize(
    ("fault", "wanted"),
    [
        ("metrics-line", {("②", "stream-match"), ("④", "ledger-match"), ("④", "run-files")}),
        ("changed-output", {("④", "ledger-match"), ("④", "run-files")}),
        ("carried-line", {("③", "all-items"), ("④", "ledger-match")}),
        ("killed-runtime", {("③", "all-items"), ("④", "batch-ended")}),
    ],
)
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


# --- 조건 하나씩 --------------------------------------------------------------------------------------


def _edit(path: Path, change) -> None:
    _rewrite(path, lambda data: json_bytes(change(json.loads(data))))


def _judged(out: Path, step: str) -> dict:
    (found,) = judging.judge(judging.Facts(out), (step,))
    return found


SESSION_RUN = "session/runs/gate-session"
STATE = "session/state/gate-session"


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
    path = out / "session/runs/gate-without/outputs/calls.jsonl"
    _edit_line(path, 3, lambda row: {**row, "prompt_sha256": "0" * 64})


def _the_prompt_of_before(out):
    """두 세션의 prompt가 같아도 철회 앞의 것과 같으면 안 된다."""
    calls = out / SESSION_RUN / "outputs/calls.jsonl"
    lines = [json.loads(line) for line in calls.read_bytes().splitlines()]
    item = lines[0]["item_or_piece_id"]
    old = lines[0]["prompt_sha256"]
    for path in (calls, out / "session/runs/gate-without/outputs/calls.jsonl"):
        rows = path.read_bytes().splitlines()
        last = max(i for i, row in enumerate(rows)
                   if json.loads(row)["item_or_piece_id"] == item
                   and json.loads(row)["retry_index"] == 0)  # fmt: skip
        _edit_line(path, last, lambda row: {**row, "prompt_sha256": old})


def _another_root(out):
    def change(record):
        record["source_root_ids"][5] = "0" * 64
        return record

    _edit(out / STATE / "snapshots/after-retract.json", change)


def _another_answer(out):
    _edit_line(out / SESSION_RUN / "outputs/reasks.jsonl", 2,
               lambda row: {**row, "answer": {**row["answer"], "raw_text": "another answer"}})  # fmt: skip


def _another_token(out):
    """다시 물은 첫 문항의 출력 token id 하나."""
    path = out / SESSION_RUN / "outputs/calls.jsonl"
    rows = [json.loads(line) for line in path.read_bytes().splitlines()]
    item = json.loads((out / SESSION_RUN / "outputs/reasks.jsonl").read_bytes().splitlines()[0])["item_id"]
    second = [i for i, row in enumerate(rows)
              if row["item_or_piece_id"] == item and row["retry_index"] == 0][1]  # fmt: skip
    _edit_line(path, second, lambda row: {**row, "token_ids": [*row["token_ids"][:-1], 0]})


def _same_pid(out):
    path = out / SESSION_RUN / "events.jsonl"
    events = [json.loads(line) for line in path.read_bytes().splitlines()]
    number = next(i for i, row in enumerate(events) if row["event"] == "resume")
    _edit_line(path, number, lambda row: {**row, "pid": events[0]["pid"]})


def _changed_session(out):
    _edit(out / "commands/other-base.json",
          lambda record: {**record, "session_after": {"files": {}, "irregular": []}})  # fmt: skip


def _weights(event):
    """그 이벤트에 적힌 가중치 hash. start와 end는 묶음의 run, resume과 suspend는 ⑥의 run에 있다."""

    def change(out):
        batch = event in ("start", "end")
        folder = _run_of(out / "batch", "base") if batch else out / SESSION_RUN
        path = folder / "events.jsonl"
        events = [json.loads(line) for line in path.read_bytes().splitlines()]
        number = next(i for i, row in enumerate(events) if row["event"] == event)
        _edit_line(path, number, lambda row: {**row, "weights_sha256": "0" * 64})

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
    path = _run_of(out / "repeat-2", "base") / "outputs/predictions.jsonl"
    _edit_line(path, 0, lambda row: {**row, "raw_text": "another answer"})


def _another_token_count(out):
    path = _run_of(out / "repeat-2", "ctx-full") / "metrics.jsonl"
    lines = path.read_bytes().splitlines()
    number = next(i for i, line in enumerate(lines) if b'"row_type":"call"' in line)
    _edit_line(path, number, lambda row: {**row, "tokens_out": row["tokens_out"] - 1})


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


def _a_process_left(out):
    _edit(out / "commands/eval.json", lambda record: {**record, "processes_left": 1})


def _a_link(out):
    (out / "batch/link").symlink_to("/nonexistent")


@pytest.mark.parametrize(
    ("step", "name", "change"),
    [
        ("②", "stream-match", _meta("stream_match", False)),
        ("②", "stream-match", _meta("stream_match", None)),
        ("③", "question-match", _meta("question_match", False)),
        ("③", "task-after-close", _early_task_accepted),
        ("③", "over-limit", _answered_over_the_limit),
        ("③", "over-limit", _unavailable_in_the_core),
        ("③", "over-limit", _a_call_over_the_limit),
        ("④", "evidence-eligible", _meta("evidence_eligible", True)),
        ("④", "report", _report_without_the_mark),
        ("⑥", "same-answers", _another_answer),
        ("⑥", "same-answers", _another_token),
        ("⑥", "new-process", _same_pid),
        ("⑥", "other-base-refused", _changed_session),
        ("⑦", "same-state", _another_digest),
        ("⑦", "same-prompts", _another_prompt),
        ("⑦", "same-prompts", _the_prompt_of_before),
        ("⑦", "roots-kept", _another_root),
        ("determinism", "weights-unchanged", _weights("start")),
        ("determinism", "weights-unchanged", _weights("end")),
        ("determinism", "weights-unchanged", _weights("suspend")),
        ("determinism", "weights-unchanged", _weights("resume")),
        ("determinism", "two-runs", _another_repeat),
        ("determinism", "two-runs", _another_token_count),
        ("determinism", "model-files", _another_model_file),
        ("outputs", "code-folder", _another_code_file),
        ("outputs", "no-process-left", _a_process_left),
        ("outputs", "regular-files", _a_link),
    ],
)  # fmt: skip
def test_one_changed_record_fails_its_condition(finished, step, name, change):
    """기록 하나를 고치면 그 조건만 FAIL이 된다."""
    assert _judged(finished, step)["status"] == "PASS"
    change(finished)
    found = _judged(finished, step)
    assert found["status"] == "FAIL"
    assert {row["name"] for row in found["conditions"] if row["status"] != "PASS"} == {name}


def test_a_command_that_did_not_run_is_not_a_pass(finished):
    """기록이 없으면 NOT RUN이고 전체도 PASS가 아니다. 0이 아닌 코드로 끝난 명령은 FAIL이다."""
    (finished / "commands/session-without.json").unlink()
    found = _judged(finished, "⑦")
    assert found["status"] == "NOT RUN" and _condition([found], "roots-kept")["status"] == "PASS"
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
    """리허설의 기록을 고정 모델의 기본 실행이 남길 모양으로 바꾼다. 조건을 시험하는 가짜 기록이다."""
    _edit(out / "plan.json", lambda plan: {**plan, "rehearsal": False})

    def checked(record):
        record["output"]["model"]["revision"] = PINNED_REVISION
        return record

    _edit(out / "commands/models-check.json", checked)
    (report,) = [out / "batch" / name for name in os.listdir(out / "batch") if name.endswith(".report")]
    for name in ("report.json", "report.md"):
        _rewrite(report / name, lambda data: data.replace(b'"rehearsal":true', b'"rehearsal":false')
                 .replace(judging.REHEARSAL.encode(), b""))  # fmt: skip
    for run in [*(_run_of(out / "batch", arm) for arm in judging.ARMS), out / SESSION_RUN]:
        model = {"revision": PINNED_REVISION, "weights_origin": "pinned-revision"}
        _edit(run / "manifest.json", lambda row: {**row, "model": {**row["model"], **model}})
        _edit(run / "score_meta.json", lambda row: {
            **row, "rehearsal": False, "evidence_eligible": True, "evidence_blockers": []})  # fmt: skip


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


@pytest.mark.parametrize("position", [0, 1, 10, 41])
def test_the_world_without_a_piece_is_a_whole_world(rehearsed, tmp_path, position):
    """그 조각의 글만 없고, 남은 조각은 차례와 글이 그대로이며 폴더의 검사를 지난다."""
    world = gate_world.World(rehearsed[0] / "world")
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

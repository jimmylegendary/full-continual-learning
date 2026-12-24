"""`fcl` 명령의 시험: 인자, 거부, 봉인의 대조, 요청의 차례, 이어받기, 그리고 사용자 여정(UJ0 ①~⑦).

- 여정은 실제 `.venv/bin/fcl`을 코드가 깨끗한 사본에서 부르고, 모델은 **무작위 초기화 소형 모델**이다. 보이는
  것은 명령과 기록의 동작뿐이고 답의 품질과 phase 종료의 근거가 아니다. 여정의 명령 목록과 검사는
  `test_cli_script`가 `fcl script`의 길로 한 번 더 돈다.
- 나머지는 `main`을 이 프로세스에서 부른다. runtime은 군과 backend가 대역인 진짜 자식 프로세스다
  (`runtime_doubles`). 이 프로세스에서 돌리면 runtime의 막이가 CLI의 정답 폴더 읽기까지 막는다.
"""

from __future__ import annotations

import ast
import contextlib
import dataclasses
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

import fcl.cli
from fcl.cli import commands, main, output, parser, transport, world
from fcl.contracts import errors, files, ledger, registry, scoring
from fcl.contracts.canon import root_id
from fcl.contracts.errors import ContractError, FormatError
from fcl.contracts.registry import Command
from fcl.contracts.seal import derive_sealed_seed
from fcl.runtime import manifest as records
from fcl.runtime.args import StrictParser
from fcl.runtime.config import RunConfig, flag_arguments
from tests.contract import mini_worlds
from tests.contract.test_seal import BODY_SHA256
from tests.p0 import clean_tree, runtime_doubles as doubles

TINY = "local:fcl-tests/random-init-tiny"
DOUBLE = f"local:{doubles.MODEL}"
PLACE = ("--device", "cpu", "--dtype", "float32", "--served-w", "2048")
# ex-f1의 문서 렌더링에서 칸마다 묻는 문항(data-examples에서 손으로 옮겼다)
ASKED = {
    "in": ["F1-q2"],
    "near": ["F1-q1", "F1-q2", "F1-q4", "F1-q5"],
    "over2": ["F1-q1", "F1-q2", "F1-q3", "F1-q3b", "F1-q4", "F1-q5", "F1-q6"],
}
NAMES = (
    "models check", "session start", "session resume", "session stop", "session status",
    "experience add", "experience close", "task", "ask", "ledger show", "report", "script", "diff",
    "save", "restore", "source retract", "source replace",
)  # fmt: skip


@pytest.fixture(scope="session")
def worlds(tmp_path_factory):
    folder = tmp_path_factory.mktemp("worlds")
    mini_worlds.write_ex_f1(folder / "f1")
    mini_worlds.write_ex_f2(folder / "f2")
    return folder


@pytest.fixture(scope="session")
def f1(worlds):
    return worlds / "f1"


def questions(folder: Path, kind="gen") -> Path:
    return folder / f"learner/questions.{kind}.jsonl"


def stream(folder: Path, rendering="doc") -> Path:
    return folder / f"learner/stream.{rendering}.jsonl"


def marked(mark: str) -> list[int]:
    """환경 변수의 값에 `mark`가 든 프로세스. 시험이 띄운 것과 그 자식만 걸린다."""
    found = []
    for name in os.listdir("/proc"):
        if not name.isdigit() or int(name) == os.getpid():
            continue
        try:
            environ = Path(f"/proc/{name}/environ").read_bytes()
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            continue  # 끝났거나 남의 프로세스다
        if mark.encode() in environ:
            found.append(int(name))
    return found


def entries(folder: Path) -> list[Path]:
    """폴더 아래의 모든 것. 읽지 못하면 오류다."""

    def stop(error):
        raise error

    return [Path(top, name) for top, folders, names in os.walk(folder, onerror=stop)
            for name in (*folders, *names)]  # fmt: skip


class Cli:
    """이 프로세스에서 부르는 `fcl`과, 자식 프로세스인 대역 runtime."""

    def __init__(self, root: Path, *, adapter="AdapterDouble", link=transport.PipeLink, **options):
        self.root, self.mark = root, f"fcl-test-{uuid.uuid4().hex}"
        self.environ = {
            **os.environ, "PYTHONPATH": str(clean_tree.SOURCE), "PYTHONDONTWRITEBYTECODE": "1",
            "FCL_CLI_TEST_MARK": self.mark,
        }  # fmt: skip
        self.link = link(command=(*doubles.DOUBLE_RUNTIME, "--adapter", adapter), **options)
        (root / "model").mkdir(exist_ok=True)

    def run(self, *argv, code=0) -> dict:
        """결과 레코드. `code`가 0이 아니면 오류의 코드와 글도 `error`에 싣는다."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            found = main.main([*map(str, argv), "--json"], environ=self.environ, link=self.link)
        assert found == code, (out.getvalue(), err.getvalue())
        data = json.loads(out.getvalue()) if out.getvalue() else {}
        assert (err.getvalue() != "") == (code != 0)
        if code:
            _, name, text = err.getvalue().split(": ", 2)
            data["error"] = {"code": name, "message": text}
        return data

    def state(self, name="s") -> Path:
        return self.root / "state" / name

    def start(self, *extra, name="s", arm="ctx-full", run_id="r1", code=0) -> dict:
        return self.run(
            "session", "start", "--group", "transformer", "--base", DOUBLE, "--arm", arm,
            "--state", self.state(name), "--model-dir", self.root / "model", *PLACE,
            "--runs-dir", self.root / "runs", "--run-id", run_id, *extra, code=code,
        )  # fmt: skip

    def on(self, *argv, name="s", code=0) -> dict:
        """떠 있는 세션의 명령."""
        return self.run(*argv, "--state", self.state(name), code=code)

    def feed(self, world_dir: Path, *, name="s", rendering="doc") -> dict:
        added = self.on("experience", "add", "--session-file", stream(world_dir, rendering), name=name)
        self.on("experience", "close", name=name)
        return added

    def run_dir(self, run_id="r1") -> Path:
        return self.root / "runs" / run_id

    def manifest(self, run_id="r1") -> dict:
        return records.read_manifest(self.run_dir(run_id))

    def close(self) -> None:
        """남은 것을 끝낸다. 시험이 띄운 PID에만 신호를 보낸다."""
        for pid in marked(self.mark):
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)


@pytest.fixture
def cli(tmp_path):
    made = []

    def make(folder="", **options) -> Cli:
        root = tmp_path / folder
        root.mkdir(exist_ok=True)
        made.append(Cli(root, **options))
        return made[-1]

    yield make
    for found in made:
        found.close()


class NoRuntime:
    """runtime을 띄우면 실패하는 길. 띄우기 앞의 거부를 본다."""

    def check(self, environ):
        pass

    def launch(self, state, launch):
        raise AssertionError("a runtime was launched")

    attach = end = launch


@pytest.fixture
def closed(cli):
    """runtime을 띄우지 않는 `Cli`."""
    found = cli()
    found.link = NoRuntime()
    return found


def refused(found: Cli, *argv, code=errors.BAD_REQUEST, says="") -> str:
    """종료 코드 2로 거부되고 아무 폴더도 생기지 않았다."""
    before = doubles.tree(found.root)
    error = found.run(*argv, code=2)["error"]
    assert error["code"] == code and says in error["message"], error
    assert doubles.tree(found.root) == before
    return error["message"]


def starting(found: Cli, *extra, group="transformer", base=DOUBLE, arm="ctx-full") -> tuple:
    return ("session", "start", "--group", group, "--base", base, "--arm", arm, "--state",
            found.state(), "--model-dir", found.root / "model", "--runs-dir", found.root / "runs",
            "--run-id", "r1", *extra)  # fmt: skip


# --- (1) 명령과 인자 --------------------------------------------------------------------------------


def test_help_shows_every_command():
    done = subprocess.run([str(clean_tree.VENV_BIN / "fcl"), "--help"], capture_output=True,
                          text=True, timeout=60)  # fmt: skip
    assert (done.returncode, done.stderr) == (0, "")
    listed = done.stdout.partition("명령:\n")[2].splitlines()
    for name in NAMES:
        assert [line for line in listed if line.startswith(f"  {name}  ")], name
    assert "구현되지 않았다" not in done.stdout


MINIMAL = {
    "models check": ("--base", DOUBLE, "--model-dir", "m"),
    "session start": ("--group", "g", "--base", "b", "--arm", "a", "--state", "s", "--model-dir", "m"),
    "session resume": ("--state", "s", "--run", "r", "--model-dir", "m"),
    "session stop": ("--state", "s"),
    "session status": ("--state", "s"),
    "experience add": ("--state", "s"),
    "experience close": ("--state", "s"),
    "task": ("--state", "s", "--set", "q"),
    "ask": ("--state", "s", "--question", "q"),
    "ledger show": ("--state", "s"),
    "report": ("--state", "s", "--oracle-dir", "o"),
    "diff": ("--state", "s"),
    "save": ("--state", "s"),
    "restore": ("--state", "s"),
    "source retract": ("--state", "s", "--root", "r"),
    "source replace": ("--state", "s", "--root", "r", "--file", "f"),
}  # fmt: skip


def usage_error(argv, capsys) -> str:
    with pytest.raises(SystemExit) as caught:
        main.main(argv)
    assert caught.value.code == 2
    return capsys.readouterr().err


@pytest.mark.parametrize("name", [*MINIMAL, "script"])
def test_shortened_and_repeated_arguments_are_refused(name, capsys):
    words = name.split()
    given = MINIMAL.get(name, ("--file", "f"))
    option = given[0]
    assert "given more than once" in usage_error([*words, *given, option, "again"], capsys)
    shorter = [*words, *given]
    shorter[len(words)] = option[:-1]
    said = usage_error(shorter, capsys).splitlines()[-1]
    assert "required" in said and option in said  # 줄여 쓴 것은 그 인자를 준 것이 아니다
    assert "unrecognized arguments: --jso" in usage_error([*words, *given, "--jso"], capsys)


def test_every_parser_is_strict_and_every_command_has_help(capsys):
    def walk(found, words):
        assert type(found) is StrictParser
        with pytest.raises(SystemExit) as caught:
            found.parse_args(["--help"]) if found.add_help else sys.exit(0)
        assert caught.value.code == 0 and capsys.readouterr().out.startswith("usage") == found.add_help
        subs = [action for action in found._actions if hasattr(action, "choices")
                and isinstance(action.choices, dict)]  # fmt: skip
        for sub in subs:
            for name, inner in sub.choices.items():
                walk(inner, (*words, name))
        if not subs and found.add_help:
            leaves.append(" ".join(words))

    leaves = []
    walk(parser.build({}), ())
    assert sorted(leaves) == sorted(MINIMAL) == sorted(parser.ENTRIES)


def test_no_option_is_the_beginning_of_a_recorded_flag():
    """run manifest의 허용 목록은 자기 이름의 앞부분을 줄여 쓴 것으로 보고 거부한다."""
    flags = (*records.VALUE_FLAG_ALLOWLIST, *records.BOOL_FLAG_ALLOWLIST)
    options = {option for entry in parser.ENTRIES.values() for option in _options(entry)} - {"-h"}
    assert "--arm" in options & set(flags)
    assert not [option for option in options - set(flags)
                if any(flag.startswith(option) for flag in flags)]  # fmt: skip


def test_limit_is_refused_until_its_phase(capsys):
    for argv in (["limit"], ["limit", "show"], ["limit", "guard", "--help"]):
        assert main.main(argv) == 2
        out, err = capsys.readouterr()
        assert out == "" and "P0-3부터" in err and "구현되지 않았다" not in err


def outside(argv):
    print("outside", *argv)
    return 5


def test_a_registered_command_is_attached_and_loaded_only_when_called(capsys):
    table = {"fcl": {
        "schema": Command(f"{__name__}:outside", "명령 하나를 더한다"),
        "absent": Command("tests.no_such_module:main", "부르지 않으면 import하지 않는다"),
    }}  # fmt: skip
    assert main.main(["schema", "ls", "--any", "x"], commands=table) == 5
    assert capsys.readouterr().out == "outside ls --any x\n"
    with pytest.raises(SystemExit) as caught:
        main.main(["--help"], commands=table)
    assert caught.value.code == 0
    shown = capsys.readouterr().out
    assert "명령 하나를 더한다" in shown and "부르지 않으면 import하지 않는다" in shown
    assert main.main(["absent"], commands=table) == 1
    with pytest.raises(SystemExit):
        main.main(["schema"])  # 표에 없으면 모르는 명령이다


@pytest.mark.parametrize("name", ["task", "session", "script", "eval"])
def test_a_registered_command_cannot_take_a_name_in_use(name, capsys):
    table = {"fcl": {name: Command(f"{__name__}:outside", "x")}}
    assert main.main(["task", "--state", "s", "--set", "q"], commands=table) == 1
    assert "two commands have the same name" in capsys.readouterr().err


def test_the_cli_imports_no_model_role_and_no_torch():
    folder = Path(fcl.cli.__file__).parent
    sources = [entry.path for entry in os.scandir(folder) if entry.name.endswith(".py")]
    assert len(sources) > 5
    for path in sources:
        for node in ast.walk(ast.parse(Path(path).read_bytes())):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else (
                [f"{node.module}.{a.name}" for a in node.names]
                if isinstance(node, ast.ImportFrom) else []
            )  # fmt: skip
            assert not [name for name in names if f"{name}.".startswith("fcl.model.")], path
    code = "import sys, fcl.cli.main; print([n for n in sys.modules if n in ('torch', 'fcl.model')])"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert done.stdout.strip() == "[]", done.stderr


# --- (9) 띄우기 앞의 거부 -----------------------------------------------------------------------------


@pytest.mark.parametrize(("group", "arm"), [("hope", "hope"), ("melete", "mel-full")])
def test_groups_of_a_later_phase_are_refused(closed, group, arm):
    found = starting(closed, group=group, arm=arm)
    refused(closed, *found, code=errors.GROUP_NOT_AVAILABLE, says="P1부터")


# docs/18 §4에서 P0-2에 들어오는 arm. 손으로 옮겼다
@pytest.mark.parametrize("arm", [
    "ctx-compact", "rag", "np0", "agent", "oracle-ctx", "oracle-ctx+k", "oracle-ctx-fill",
    "base-agent", "np1", "np2", "insight", "concept", "ctx-trunc",
])  # fmt: skip
def test_arms_of_the_next_phase_are_refused(closed, arm):
    refused(closed, *starting(closed, arm=arm), code=errors.ARM_NOT_AVAILABLE, says="P0-2부터")


def test_a_product_base_is_refused(closed):
    found = starting(closed, base="product:codex")
    refused(closed, *found, code=errors.UNSUPPORTED_OP, says="P0-3부터")
    refused(closed, "models", "check", "--base", "product:codex", "--model-dir",
            closed.root / "model", code=errors.UNSUPPORTED_OP, says="P0-3부터")  # fmt: skip


def test_names_and_values_that_are_not_known_are_refused(closed):
    refused(closed, *starting(closed, group="other"))
    refused(closed, *starting(closed, arm="other"))
    refused(closed, *starting(closed, base="local:one"), says="--base")
    refused(closed, *starting(closed, "--device", "tpu"), says="--device")
    refused(closed, *starting(closed)[:-1], "a.b", says="--run-id")
    missing = [str(word) for word in starting(closed)]
    missing[missing.index("--model-dir") + 1] = str(closed.root / "none")
    refused(closed, *missing, says="--model-dir")


@pytest.mark.parametrize("value", ["0", "-1", "1.5", "none", "inf", ""])
def test_an_idle_timeout_is_a_whole_number_from_one(value, capsys):
    argv = ["session", "start", *MINIMAL["session start"], f"--idle-timeout={value}"]
    assert "--idle-timeout" in usage_error(argv, capsys)


def test_the_default_idle_timeout_is_half_an_hour():
    found = parser.build({}).parse_args(["session", "start", *MINIMAL["session start"]])
    assert (found.idle_timeout, found.on_stop, found.mode) == (1800, "suspend", "gen")


def test_a_budget_file_has_the_six_items_only(closed):
    path = closed.root / "budget.json"
    for body, says in (('{"calls": 1, "steps": 2}', "steps"), ("[1]", "one JSON object"),
                       ('{"calls": -1}', "calls"), ("{", "")):  # fmt: skip
        path.write_text(body)
        refused(closed, *starting(closed, "--budget-file", path), says=says)
    refused(closed, *starting(closed, "--budget-file", closed.root / "none.json"))


def test_a_run_folder_that_is_there_is_not_used_again(closed):
    (closed.root / "runs/r1").mkdir(parents=True)
    refused(closed, *starting(closed), says="already there")


def test_a_world_that_breaks_the_contract_is_refused(closed, f1):
    broken = closed.root / "broken"
    shutil.copytree(f1, broken)
    path = broken / "learner/stream.doc.jsonl"
    path.write_bytes(path.read_bytes().replace(b"Vell", b"Velt", 1))
    found = starting(closed, "--world-dir", broken, "--rendering", "doc")
    assert str(broken) not in refused(closed, *found, says="breaks the contract")
    (broken / "world_manifest.json").unlink()
    refused(closed, *found, says="world_manifest.json")


def sealed_world(source: Path, target: Path) -> Path:
    """시험용 봉인으로 봉인한 세계. 실제 sealed 분할이 아니다."""
    shutil.copytree(source, target)
    manifest = files.read_world_manifest(source)
    files.write_world_manifest(
        target, world_id=manifest["world_id"], generator_version=manifest["generator_version"],
        seed=derive_sealed_seed(BODY_SHA256, 3), split="sealed", parameters=manifest["parameters"],
        tokenizer=None, seal={"manifest_sha256": BODY_SHA256, "index": 3},
    )  # fmt: skip
    assert files.validate_world_dir(target) == []
    return target


def test_a_sealed_world_is_not_opened(closed, f1, monkeypatch):
    found = sealed_world(f1, closed.root / "sealed")
    monkeypatch.setattr(files, "validate_world_dir", None)  # 열었으면 부른다
    monkeypatch.setattr(files, "world_hash", None)
    refused(closed, *starting(closed, "--world-dir", found, "--rendering", "doc"),
            code=errors.SEAL_INVALID)  # fmt: skip
    options = {option for entry in parser.ENTRIES.values() for option in _options(entry)}
    assert not [option for option in options if "seal" in option]


def _options(entry) -> list[str]:
    found = StrictParser()
    entry.add_arguments(found)
    return list(found._option_string_actions)


def test_a_sealed_stream_or_question_file_is_not_opened_either(cli, f1):
    found = cli()
    hidden = sealed_world(f1, found.root / "sealed")
    found.start("--world-dir", f1, "--rendering", "doc")
    for argv in (
        ("experience", "add", "--session-file", stream(hidden)),
        ("task", "--set", questions(hidden)),
    ):
        found.on("experience", "close", code=2)
        assert found.on(*argv, code=2)["error"]["code"] == errors.SEAL_INVALID
    found.on("session", "stop")


# --- (5) run 폴더의 자리 -----------------------------------------------------------------------------


def test_the_run_folder_default_is_in_the_repository_folder(cli, monkeypatch):
    found = cli()
    monkeypatch.chdir(found.root)
    argv = [word for word in starting(found, *PLACE)]
    del argv[argv.index("--runs-dir") : argv.index("--runs-dir") + 2]
    assert found.run(*argv)["run_dir"] == str(found.root / "experiments/p0/runs/r1")
    found.on("session", "stop")


def test_a_remote_job_writes_under_its_results_folder(cli):
    found = cli()
    results = found.root / "results"
    results.mkdir()
    found.environ["FCL_RESULTS_DIR"] = str(results)
    argv = [str(word) for word in starting(found, *PLACE)]
    assert found.run(*argv, code=2)["error"]["message"].strip() == "a path outside FCL_RESULTS_DIR"
    argv[argv.index("--state") + 1] = str(results / "state")
    assert "outside" in found.run(*argv, code=2)["error"]["message"]  # --runs-dir이 밖이다
    del argv[argv.index("--runs-dir") : argv.index("--runs-dir") + 2]
    assert found.run(*argv)["run_dir"] == str(results / "runs/r1")
    found.run("session", "stop", "--state", results / "state")
    assert records.hash_outputs(results)[1] == []


# --- (6) 칸 --------------------------------------------------------------------------------------


@pytest.mark.parametrize(("volume", "says"), [
    ("in,in", "twice"), ("in,over4", "over4"), ("", "unknown cell"), ("in,", "unknown cell"),
    ("near, in", "unknown cell"),
])  # fmt: skip
def test_a_volume_names_each_known_cell_once(closed, f1, volume, says):
    found = starting(closed, "--world-dir", f1, "--rendering", "doc", "--volume", volume)
    refused(closed, *found, says=says)


def test_a_cell_without_questions_is_left_out_and_its_pieces_count_on(closed, f1):
    opened = world.World(f1)
    cells = opened.cells("obs")
    assert [(cell.tier, cell.pieces) for cell in cells] == [("near", 10), ("over2", 15)]
    assert [cell.tier for cell in opened.cells("obs", "over2,near")] == ["near", "over2"]
    assert [(c.tier, c.pieces) for c in opened.cells("doc", "over2,in")] == [("in", 1), ("over2", 3)]
    config = RunConfig.from_record(opened.config("obs", cells))
    assert [(tier.name, tier.pieces) for tier in config.tiers] == [("near", 10), ("over2", 15)]
    assert config.world["world_sha256"] == files.world_hash(f1)
    found = starting(closed, "--world-dir", f1, "--rendering", "obs", "--volume", "in")
    refused(closed, *found, says="no question")


def test_the_cells_of_the_cuts_file_and_the_items_must_agree(f1, monkeypatch):
    opened = world.World(f1)
    monkeypatch.setattr(files, "cell_item_ids", lambda items, rendering, tier: ("F1-q1",))
    with pytest.raises(FormatError, match="differ in the cell doc/in"):
        opened.cells("doc")


def test_a_world_and_a_rendering_come_together(closed, f1):
    refused(closed, *starting(closed, "--world-dir", f1), says="--rendering")
    for extra in (("--rendering", "doc"), ("--volume", "in")):
        refused(closed, *starting(closed, *extra), says="--world-dir")


# --- (10) (11) 봉인한 것과 요청한 것 -------------------------------------------------------------------


def test_the_run_manifest_holds_what_was_asked_for(cli, f1):
    found = cli()
    budget = found.root / "budget.json"
    budget.write_text('{"calls": 9, "wall_ms": 1e9}')
    opened = found.start(
        "--world-dir", f1, "--rendering", "doc", "--volume", "over2,in", "--budget-file", budget,
        "--harness-seed", "7", "--mode", "choice-gen", arm="base",
    )  # fmt: skip
    manifest = found.manifest()
    execution, data = manifest["execution"], manifest["data"]
    assert (execution["group"], execution["arm"]) == ("transformer", "base")
    assert (data["rendering"], data["tiers"]) == ("doc", ["in", "over2"])
    assert data["world_sha256"] == files.world_hash(f1)
    assert execution["readout_mode"] == "choice-gen"
    assert execution["seeds"] == {
        "world_seed": files.read_world_manifest(f1)["seed"], "harness_seed": 7, "init_seed": None,
        "order_seed": None, "sample_seed": None,
    }  # fmt: skip
    assert execution["session_budget"] == {
        "calls": 9, "wall_ms": 1e9, "tokens_in": None, "tokens_out": None, "state_bytes": None,
        "tool_calls": None,
    }  # fmt: skip
    # 허용 목록에 있는 인자만 남는다. 경로를 받는 인자는 목록에 없다
    assert manifest["environment"]["flags"] == {
        "--group": "transformer", "--base": DOUBLE, "--arm": "base", "--volume": "over2,in",
        "--served-w": "2048", "--device": "cpu", "--dtype": "float32",
    }  # fmt: skip
    assert opened["arm_manifest_sha256"] == execution["arm_manifest_sha256"]
    assert [row["cell"] for row in opened["cells"]] == ["in", "over2"]
    found.on("session", "stop")


@pytest.mark.parametrize(("section", "field", "value", "says"), [
    ("execution", "group", "hope", "group"), ("execution", "arm", "base", "arm"),
    ("model", "id", "other/model", "base"), ("data", "rendering", "obs", "rendering"),
    ("data", "tiers", ["in"], "cells"), ("execution", "readout_mode", "choice-gen", "mode"),
    ("environment", "flags", {"--arm": "ctx-full"}, "flags"),
])  # fmt: skip
def test_a_manifest_with_another_condition_closes_the_session(
    cli, f1, monkeypatch, section, field, value, says
):
    found = cli()
    real = commands.Run.manifest

    def changed(self):
        manifest = real(self)
        manifest[section][field] = value
        return manifest

    monkeypatch.setattr(commands.Run, "manifest", changed)
    error = found.start("--world-dir", f1, "--rendering", "doc", code=3)["error"]
    assert error["code"] == errors.LEDGER_MISMATCH and f"another {says} than" in error["message"]
    assert found.link.states == () and marked(found.mark) == []
    assert not (found.root / "state/s.cli/session.json").exists()


@pytest.mark.parametrize("flags", [
    {"--model-dir": "x"}, {"--vol": "in"}, {"--arm": "other"}, {"--arm": True}, {"--trace": "x"},
    {"--trace": False}, {"--volume": "in,in"}, {"--arm=base": "x"}, {"--": True}, {"transformer": "x"},
])  # fmt: skip
def test_the_runtime_checks_the_flags_again(flags):
    with pytest.raises(FormatError):
        RunConfig.from_record({"flags": flags})


def test_the_runtime_seals_the_flags_of_its_config(tmp_path):
    flags = {"--arm": "ctx-full", "--trace": True, "--volume": "in"}
    assert records.select_flags(flag_arguments(flags)) == flags
    config = doubles.world_config(1, flags=flags)
    with doubles.running(config=config) as client:
        client.ok("session_start", doubles.start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert records.read_manifest(tmp_path / "runs/r1")["environment"]["flags"] == flags
    with doubles.running(config=doubles.world_config(1)) as client:
        client.ok("session_start", doubles.start_payload(tmp_path, run_id="r2"))
        client.ok("shutdown")
    assert records.read_manifest(tmp_path / "runs/r2")["environment"]["flags"] == {}


@pytest.mark.parametrize("mode", ["gen", "choice-gen", "choice-pmi"])
def test_the_session_seals_its_readout_mode(cli, f1, mode):
    found = cli()
    for name, extra in (("w", ("--world-dir", f1, "--rendering", "doc", "--volume", "in")), ("n", ())):
        found.start("--mode", mode, *extra, name=name, run_id=name)
        assert found.manifest(name)["execution"]["readout_mode"] == mode
        with found.link.attach(found.state(name)) as channel:
            if name == "n":
                (found.root / "p.txt").write_text("The mill opened in spring.")
                found.on("experience", "add", "--file", found.root / "p.txt", "--kind", "doc", name=name)
                found.on("experience", "close", name=name)
            else:
                found.feed(f1, name=name)
            other = "gen" if mode != "gen" else "choice-gen"
            options = {} if other == "gen" else {"options": ["a", "b", "c", "d", "not stated"]}
            asked = {"item_id": "i", "question": "What?", "mode": other, **options}
            response = channel.ask("ask", asked)
        assert response.error.code == errors.BAD_REQUEST and mode in response.error.message
        found.on("session", "stop", name=name)


# --- 예측은 응답하기 전에 쓰인다 ------------------------------------------------------------------------


class FailingAtThree(doubles.AdapterDouble):
    def ask(self, asked, mode):
        if asked.item_id == "i3":
            raise ValueError("no answer")
        return super().ask(asked, mode)


def test_an_answer_is_on_the_disk_before_it_is_told(tmp_path):
    path = tmp_path / "runs/r1/outputs/predictions.jsonl"

    def written():
        return [found.item_id for found in scoring.read_predictions(path)]

    with doubles.running(config=doubles.world_config(1), adapter=FailingAtThree) as client:
        client.ok("session_start", doubles.start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        assert written() == []
        client.ask("i1")
        assert written() == ["i1"]
        batch = [doubles.question(name) for name in ("i2", "i3", "i4")]
        assert client.refused("task_batch", {"questions": batch, "mode": "gen"}) == errors.INTERNAL
        assert written() == ["i1", "i2"]  # 뒤 문항이 실패해도 앞의 답은 남는다
        client.ask("i1")
        assert written() == ["i1", "i2"]  # 다시 물은 답은 예측이 아니다
        before = path.read_bytes()
        client.ok("shutdown")
    assert path.read_bytes() == before
    assert doubles.done(tmp_path)["status"] == "OK"


def test_a_prediction_file_that_went_away_is_not_made_again(tmp_path):
    path = tmp_path / "runs/r1/outputs/predictions.jsonl"
    with doubles.running(config=doubles.world_config(1)) as client:
        client.ok("session_start", doubles.start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        path.unlink()
        assert client.refused("ask", {**doubles.question("i2"), "mode": "gen"}) == errors.INTERNAL
        assert not path.exists()
        client.ok("shutdown")
    found = doubles.done(tmp_path)
    assert found["status"] == "INVALID" and "outputs/predictions.jsonl" in found["reason"]

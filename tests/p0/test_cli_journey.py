"""`fcl` 명령의 시험: 인자, 거부, 봉인의 대조, 요청의 차례, 이어받기, 그리고 사용자 여정(UJ0 ①~⑦).

- 여정은 실제 `.venv/bin/fcl`을 코드가 깨끗한 사본에서 부르고, 모델은 **무작위 초기화 소형 모델**이다. 보이는
  것은 명령과 기록의 동작뿐이고 답의 품질과 phase 종료의 근거가 아니다. 여정의 명령 목록과 검사는
  `test_cli_script`가 `fcl script`의 길로 한 번 더 돈다.
- 나머지는 `main`을 이 프로세스에서 부른다. runtime은 군과 backend가 대역인 진짜 자식 프로세스다
  (`runtime_doubles`). 이 프로세스에서 돌리면 runtime의 막이가 CLI의 정답 폴더 읽기까지 막는다.
"""

from __future__ import annotations

import ast
import builtins
import contextlib
import dataclasses
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import uuid
from hashlib import sha256
from pathlib import Path

import pytest

import fcl.cli
from fcl.cli import commands, main, output, parser, transport, world
from fcl.contracts import errors, files, ledger, registry, scoring
from fcl.contracts.canon import root_id
from fcl.contracts.diagnostic import SELECTOR_VERSION, diagnostic_bytes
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
    "save", "restore", "source retract", "source replace", "sleep", "store ls", "store show",
    "store offload", "store load",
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


def with_mark(environ: dict, mark: str) -> dict:
    """runtime에 넘어가는 이름(`PATH`)에 표지를 둔다. 목록 밖의 이름은 runtime에 닿지 않아 찾지 못한다."""
    return {**environ, "PATH": os.pathsep.join((environ["PATH"], f"/nonexistent/{mark}"))}


def watch_opens(monkeypatch) -> list[str]:
    """이 프로세스가 이 뒤로 여는 파일의 경로(link를 푼 것). `Path.read_bytes`도 `io.open`을 지난다."""
    seen, real = [], io.open

    def opened(file, *args, **kwargs):
        if isinstance(file, str | os.PathLike):
            seen.append(os.path.realpath(file))
        return real(file, *args, **kwargs)

    monkeypatch.setattr(io, "open", opened)
    monkeypatch.setattr(builtins, "open", opened)
    return seen


def opened_under(seen: list[str], folder: Path) -> set[str]:
    return {path for path in seen if path.startswith(os.path.realpath(folder) + os.sep)}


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
        self.environ = with_mark(
            {**os.environ, "PYTHONPATH": str(clean_tree.SOURCE), "PYTHONDONTWRITEBYTECODE": "1"},
            self.mark,
        )
        self.link = link(command=(*doubles.DOUBLE_RUNTIME, "--adapter", adapter), **options)
        (root / "model").mkdir(exist_ok=True)

    def call(self, *argv) -> tuple[int, str, str]:
        """종료 코드와 stdout, stderr."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main.main([*map(str, argv)], environ=self.environ, link=self.link)
        return code, out.getvalue(), err.getvalue()

    def run(self, *argv, code=0) -> dict:
        """결과 레코드. `code`가 0이 아니면 오류의 코드와 글도 `error`에 싣는다."""
        found, out, err = self.call(*argv, "--json")
        assert found == code, (out, err)
        data = json.loads(out) if out else {}
        assert (err != "") == (code != 0)
        if code:
            _, name, text = err.split(": ", 2)
            data["error"] = {"code": name, "message": text}
        return data

    def state(self, name="s") -> Path:
        return self.root / "state" / name

    def start(self, *extra, code=0, **names) -> dict:
        return self.run(*starting(self, *PLACE, *extra, **names), code=code)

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


def starting(
    found: Cli, *extra, group="transformer", base=DOUBLE, arm="ctx-full", name="s", run_id="r1"
) -> tuple:
    return ("session", "start", "--group", group, "--base", base, "--arm", arm, "--state",
            found.state(name), "--model-dir", found.root / "model", "--runs-dir", found.root / "runs",
            "--run-id", run_id, *extra)  # fmt: skip


def write_diagnostic_input(
    path: Path,
    world_dir: Path,
    *,
    arm="oracle-ctx",
    rendering="doc",
    volume="in",
    harness_seed=0,
    k=None,
    fill_tokens=None,
) -> Path:
    """Small canonical diagnostic fixture with the exact world partition for CLI transport tests."""
    found = world.World(world_dir)
    cells = found.cells(rendering, volume)
    body = {
        "schema_version": "fcl.diagnostic-input/v1",
        "selector_version": SELECTOR_VERSION,
        "world_sha256": found.sha256,
        "split_id": found.manifest["split"],
        "seal_manifest_sha256": (found.manifest["seal"] or {}).get("manifest_sha256"),
        "world_seed": found.seed,
        "rendering": rendering,
        "arm": arm,
        "harness_seed": harness_seed,
        "tokenizer_sha256": doubles.HASH,
        "k": k,
        "fill_tokens": fill_tokens,
        "cells": [
            {
                "tier": cell.tier,
                "pieces": cell.pieces,
                "status": "ready",
                "rows": [
                    {
                        "item_id": item_id,
                        "context_tokens": fill_tokens or 0,
                        "parts": [],
                        "reason": None,
                    }
                    for item_id in cell.item_ids
                ],
            }
            for cell in cells
        ],
    }
    path.write_bytes(diagnostic_bytes(body))
    return path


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
    "sleep": ("--state", "s"),
    "store ls": ("--state", "s"),
    "store show": ("--state", "s", "i"),
    "store offload": ("--state", "s", "i"),
    "store load": ("--state", "s", "i"),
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


@pytest.mark.parametrize(
    ("group", "arm", "code"),
    [
        ("hope", "hope", errors.ARM_NOT_AVAILABLE),
        ("melete", "mel-full", errors.GROUP_NOT_AVAILABLE),
    ],
)
def test_unavailable_group_and_arm_are_refused(closed, group, arm, code):
    found = starting(closed, group=group, arm=arm)
    refused(closed, *found, code=code, says="P1부터")


def test_an_arm_from_another_group_is_a_bad_request(closed):
    refused(
        closed,
        *starting(closed, group="hope", arm="base"),
        code=errors.BAD_REQUEST,
        says="unknown arm",
    )


# P0-2 arm은 개방 이후에도 닫힌 Transformer arm의 사전 거부를 유지한다.
@pytest.mark.parametrize(("arm", "phase"), [
    ("agent", "P0-2"), ("base-agent", "P0-2"), ("np1", "P0-2"), ("np2", "P0-2"),
    ("insight", "P0-2"), ("concept", "P0-2"), ("ctx-trunc", "P0-2"),
    ("ctx-full-adapt", "P1"),
])  # fmt: skip
def test_arms_of_the_next_phase_are_refused(closed, arm, phase):
    refused(
        closed, *starting(closed, arm=arm), code=errors.ARM_NOT_AVAILABLE, says=f"{phase}부터",
    )


def test_np0_rejects_choice_pmi_before_session_start(closed):
    refused(
        closed, *starting(closed, "--mode", "choice-pmi", arm="np0"),
        code=errors.BAD_REQUEST, says="np0",
    )


@pytest.mark.parametrize(
    "arm", ["base", "ctx-full", "rag", "ctx-compact", "np0", "oracle-ctx", "oracle-ctx+k", "oracle-ctx-fill"]
)
def test_open_transformer_arms_pass_the_registry_gate(arm):
    registry.check_arm("transformer", arm)


@pytest.mark.parametrize(
    ("arm", "k", "fill_tokens", "flag", "value"),
    [
        ("oracle-ctx", None, None, None, None),
        ("oracle-ctx+k", 16, None, "--oracle-k", "16"),
        ("oracle-ctx-fill", None, 1024, "--oracle-fill-tokens", "1024"),
    ],
)
def test_a_diagnostic_start_seals_bytes_without_transport_path_in_flags(
    cli, f1, arm, k, fill_tokens, flag, value
):
    found = cli()
    source = write_diagnostic_input(
        found.root / "diagnostic.json", f1, arm=arm, k=k, fill_tokens=fill_tokens
    )
    opened = found.start(
        "--world-dir", f1, "--rendering", "doc", "--volume", "in",
        "--diagnostic-input", source, *(() if flag is None else (flag, value)), arm=arm,
    )
    manifest = found.manifest()
    sealed = manifest["execution"]["diagnostic_input"]
    assert sealed == {
        "sha256": sha256(source.read_bytes()).hexdigest(), "k": k, "fill_tokens": fill_tokens,
    }
    assert (found.run_dir() / "outputs/diagnostic-input.json").read_bytes() == source.read_bytes()
    assert os.fspath(source) not in json.dumps(manifest)
    flags = manifest["environment"]["flags"]
    assert "--diagnostic-input" not in flags and os.fspath(source) not in json.dumps(flags)
    if flag is None:
        assert "--oracle-k" not in flags and "--oracle-fill-tokens" not in flags
    else:
        assert flags[flag] == value
    assert opened["run_id"] == "r1"
    assert found.on("session", "stop")["run_state"] == "SUSPENDED"


def test_a_diagnostic_input_is_required_and_cannot_open_a_non_diagnostic_arm(closed, f1):
    world_args = ("--world-dir", f1, "--rendering", "doc", "--volume", "in")
    refused(closed, *starting(closed, *world_args, arm="oracle-ctx"), says="--diagnostic-input")
    refused(
        closed,
        *starting(closed, *world_args, "--diagnostic-input", closed.root / "missing.json", arm="base"),
        says="goes with an oracle arm",
    )


def test_a_malformed_diagnostic_input_is_refused_before_runtime(closed, f1):
    source = closed.root / "diagnostic.json"
    source.write_bytes(b"{}\n")
    refused(
        closed,
        *starting(
            closed, "--world-dir", f1, "--rendering", "doc", "--volume", "in",
            "--diagnostic-input", source, arm="oracle-ctx",
        ),
        says="diagnostic input",
    )


def test_diagnostic_variant_flags_must_match_the_input_before_runtime(closed, f1):
    source = write_diagnostic_input(
        closed.root / "diagnostic.json", f1, arm="oracle-ctx+k", k=16
    )
    refused(
        closed,
        *starting(
            closed, "--world-dir", f1, "--rendering", "doc", "--volume", "in",
            "--diagnostic-input", source, "--oracle-k", "4", arm="oracle-ctx+k",
        ),
        says="does not match",
    )


@pytest.mark.parametrize("explicit", [False, True])
def test_resume_accepts_an_explicit_file_or_the_attested_copy(cli, f1, explicit):
    found = cli()
    source = write_diagnostic_input(found.root / "diagnostic.json", f1)
    found.start(
        "--world-dir", f1, "--rendering", "doc", "--volume", "in",
        "--diagnostic-input", source, arm="oracle-ctx",
    )
    assert found.on("session", "stop")["run_state"] == "SUSPENDED"
    expected = found.manifest()["execution"]["diagnostic_input"]["sha256"]
    given = ("--diagnostic-input", source) if explicit else ()
    if not explicit:
        source.unlink()
    resumed = resume(found, "--on-stop", "close", *given)
    assert resumed["run_id"] == "r1" and resumed["restored"]["pieces"] == 0
    stored = transport.comm_dir(found.state()) / transport.SETTINGS
    assert "diagnostic_input" not in stored.read_text()
    assert found.manifest()["execution"]["diagnostic_input"]["sha256"] == expected
    assert found.on("session", "stop", code=3)["run_state"] == "INVALID"


def test_resume_rejects_a_different_explicit_diagnostic_file_before_runtime(cli, f1):
    found = cli()
    source = write_diagnostic_input(found.root / "diagnostic.json", f1)
    found.start(
        "--world-dir", f1, "--rendering", "doc", "--volume", "in",
        "--diagnostic-input", source, arm="oracle-ctx",
    )
    assert found.on("session", "stop")["run_state"] == "SUSPENDED"
    other = write_diagnostic_input(found.root / "other.json", f1, harness_seed=1)
    found.link = NoRuntime()
    error = resume(found, "--diagnostic-input", other, code=2)["error"]
    assert error["code"] == errors.BAD_REQUEST and "SHA-256 differs" in error["message"]
    assert commands.Run(found.run_dir()).state() == ("SUSPENDED", None)


def test_an_older_diagnostic_run_resumes_with_its_flags_unchanged(cli, f1, monkeypatch):
    found = cli()
    source = write_diagnostic_input(
        found.root / "diagnostic.json", f1, arm="oracle-ctx+k", k=16
    )
    synthesize = commands._diagnostic_flags
    monkeypatch.setattr(
        commands, "_diagnostic_flags", lambda flags, arm, diagnostic, **options: dict(flags)
    )
    found.start(
        "--world-dir", f1, "--rendering", "doc", "--volume", "in",
        "--diagnostic-input", source, arm="oracle-ctx+k",
    )
    monkeypatch.setattr(commands, "_diagnostic_flags", synthesize)
    before = found.manifest()
    assert before["execution"]["diagnostic_input"]["k"] == 16
    assert "--oracle-k" not in before["environment"]["flags"]
    assert found.on("session", "stop")["run_state"] == "SUSPENDED"
    source.unlink()
    resumed = resume(found, "--on-stop", "close")
    assert resumed["run_id"] == "r1"
    assert "--oracle-k" not in found.manifest()["environment"]["flags"]
    assert found.on("session", "stop", code=3)["run_state"] == "INVALID"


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


@pytest.mark.parametrize("command", ["start", "resume"])
def test_the_help_tells_the_two_ways_a_session_ends(capsys, command):
    with pytest.raises(SystemExit) as caught:
        main.main(["session", command, "--help"])
    shown = " ".join(capsys.readouterr().out.split())
    assert caught.value.code == 0 and "--on-stop {close,suspend}" in shown
    assert "suspend는 저장하고 중단한다: DONE이 없고 session resume으로 잇는다" in shown
    assert "close는 run을 닫고 DONE을 쓴다: 판정용 채점은 이렇게 닫은 run에 한다" in shown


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


def test_nothing_of_a_run_is_under_a_folder_named_oracle(closed):
    """runtime의 막이는 그 이름의 폴더에 있는 run 파일도 열지 않는다."""
    place = closed.root / "oracle/model"
    place.mkdir(parents=True)
    argv = list(starting(closed))
    for option in ("--state", "--runs-dir", "--model-dir"):
        changed = list(argv)
        changed[changed.index(option) + 1] = place
        refused(closed, *changed, says="named oracle")


def test_a_run_is_not_kept_in_the_world_folder(closed, f1):
    """그러면 세계 폴더의 경로가 runtime에 가고 그 세계는 계약의 검사를 지나지 못한다."""
    inside = closed.root / "f1"
    shutil.copytree(f1, inside)
    argv = [*starting(closed), "--world-dir", inside, "--rendering", "doc"]
    for option in ("--state", "--runs-dir"):
        changed = list(argv)
        changed[changed.index(option) + 1] = inside / "learner/new"
        refused(closed, *changed, says="outside the world folder")


def at_each_failure(found: Cli, monkeypatch, link: Path, argv, codes, change=None) -> None:
    """`link`를 묻는 lstat이 k번째 한 번만, 또는 늘 실패해도 그 명령은 거부되고 아무것도 만들지 않는다.

    실패가 없을 때는 종료 코드 2다. `codes`는 실패할 때의 종료 코드다.
    """
    before = doubles.tree(found.root)

    def story(number):
        with monkeypatch.context() as patch:
            fault = doubles.fault_on_lstat(patch, link, number)
            code, out, err = found.call(*argv)
        assert code in ((2,) if number == 0 else codes) and out == "", (number, code, err)
        assert err.count("\n") == 1 and err.startswith("fcl: ")
        if code == 2:  # 풀지 못했다는 글에는 경로가 없다
            assert str(found.root) not in err
        assert fault.failed == (fault.met if number is None else min(number, 1))
        assert doubles.tree(found.root) == before
        return fault.met

    doubles.every_time(story)
    assert story(None) > 0


@pytest.mark.parametrize("option", ["--state", "--runs-dir", "--model-dir"])
def test_a_link_that_cannot_be_asked_does_not_hide_the_oracle_folder(closed, monkeypatch, option):
    (closed.root / "oracle/model").mkdir(parents=True)
    link = closed.root / "lk"
    link.symlink_to(closed.root / "oracle")
    argv = list(starting(closed))
    argv[argv.index(option) + 1] = link / "model"
    refused(closed, *argv, says="named oracle")
    at_each_failure(closed, monkeypatch, link, argv, codes=(2,))


@pytest.mark.parametrize("option", ["--state", "--runs-dir"])
def test_a_link_that_cannot_be_asked_does_not_hide_the_world_folder(closed, f1, monkeypatch, option):
    inside, link = closed.root / "f1", closed.root / "lk"
    shutil.copytree(f1, inside)
    link.symlink_to(inside)
    argv = [*starting(closed), "--world-dir", link, "--rendering", "doc"]
    for place in (inside, link):
        argv[argv.index(option) + 1] = place / "learner/new"
        refused(closed, *argv, says="outside the world folder")
        # 세계의 파일을 읽는 자리의 실패는 1이다
        at_each_failure(closed, monkeypatch, link, argv, codes=(1, 2))


class Seen(NoRuntime):
    """runtime에 넘기려던 환경만 받아 두고 거부한다."""

    environ = None

    def launch(self, state, launch):
        self.environ = launch.environ
        raise FormatError("enough")


def test_the_real_place_of_the_world_is_hidden_or_nothing_is_launched(closed, f1, monkeypatch):
    link = closed.root / "lk"
    link.symlink_to(f1)
    closed.environ |= {"TMPDIR": f"{f1}/oracle", "TZ": str(link)}
    argv = [*starting(closed), "--world-dir", link, "--rendering", "doc"]

    def story(number):
        closed.link = Seen()
        with monkeypatch.context() as patch:
            fault = doubles.fault_on_lstat(patch, link, number)
            code, _, err = closed.call(*argv)
        assert code in ((2,) if number == 0 else (1, 2)), err
        given = closed.link.environ
        assert (given is None) == (number != 0)
        if given is not None:
            assert "PATH" in given and not {"TMPDIR", "TZ"} & set(given)
        return fault.met

    doubles.every_time(story)
    story(None)


def test_a_world_that_breaks_the_contract_is_refused(closed, f1):
    broken = closed.root / "broken"
    shutil.copytree(f1, broken)
    path = broken / "learner/stream.doc.jsonl"
    path.write_bytes(path.read_bytes().replace(b"Vell", b"Velt", 1))
    found = starting(closed, "--world-dir", broken, "--rendering", "doc")
    assert str(broken) not in refused(closed, *found, says="breaks the contract")
    (broken / "world_manifest.json").unlink()
    refused(closed, *found, says="world_manifest.json")


def places_in(folder: Path, link: Path) -> tuple[Path, ...]:
    """그 폴더 자신, 그 안의 새 이름들, 여기서 만드는 두 link(그 폴더와 그 안의 폴더를 가리킨다)의 아래.

    안의 폴더를 가리키는 link에서는 적힌 자리의 위쪽 어디에도 그 폴더의 표지가 없다.
    """
    link.symlink_to(folder)
    inner = link.with_name(f"{link.name}-in")
    inner.symlink_to(next(entry.path for entry in os.scandir(folder) if entry.is_dir()))
    return folder, folder / "new", folder / "outputs/new/deep", link, link / "new", inner / "new"


def rewrite_manifest(folder: Path, **changes) -> None:
    """고친 세계 폴더의 manifest를 다시 쓴다. 그 세계는 계약의 검사를 지난다."""
    names = ("world_id", "generator_version", "seed", "split", "parameters", "tokenizer", "seal")
    kept = files.read_world_manifest(folder)
    files.write_world_manifest(folder, **{**{name: kept[name] for name in names}, **changes})
    assert files.validate_world_dir(folder) == []


def sealed_world(source: Path, target: Path) -> Path:
    """시험용 봉인으로 봉인한 세계. 실제 sealed 분할이 아니다."""
    shutil.copytree(source, target)
    rewrite_manifest(
        target, seed=derive_sealed_seed(BODY_SHA256, 3), split="sealed",
        seal={"manifest_sha256": BODY_SHA256, "index": 3},
    )  # fmt: skip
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


def test_a_sealed_stream_or_question_file_is_not_opened_either(cli, f1, monkeypatch):
    found = cli()
    hidden = sealed_world(f1, found.root / "sealed")
    found.start("--world-dir", f1, "--rendering", "doc")
    seen = watch_opens(monkeypatch)
    for argv in (
        ("experience", "add", "--session-file", stream(hidden)),
        ("task", "--set", questions(hidden)),
        ("ask", "--set", questions(hidden), "--item", "F1-q2"),
    ):
        found.on("experience", "close", code=2)
        assert found.on(*argv, code=2)["error"]["code"] == errors.SEAL_INVALID, argv
    assert opened_under(seen, hidden) == {os.path.realpath(hidden / files.WORLD_MANIFEST_NAME)}
    found.on("session", "stop")


def detour(root: Path, world_dir: Path) -> Path:
    """link 뒤의 `..`로 `world_dir`에 닿는 경로. `..`를 글자로 지우면 없는 폴더(`deep`의 안)가 된다."""
    (root / "deep").mkdir()
    (root / "deep/l").symlink_to(world_dir / "learner")
    return root / "deep/l/.."


def test_a_session_without_a_world_opens_no_file_of_a_sealed_one(cli, f1, monkeypatch):
    found = cli()
    hidden = sealed_world(f1, found.root / "sealed")
    around = detour(found.root, hidden)
    assert os.path.samefile(questions(around), questions(hidden))
    pointed = found.root / "questions.gen.jsonl"  # sealed 세계의 문항 파일을 가리키는 link
    pointed.symlink_to(questions(hidden))
    text = found.root / "one.txt"
    text.write_text("The mill opened in spring.")
    found.start("--on-stop", "close")
    row = found.on("experience", "add", "--file", text, "--kind", "obs")["pieces"][0]
    found.on("experience", "close")
    seen, before = watch_opens(monkeypatch), found.on("session", "status")
    for argv in (
        ("task", "--set", questions(hidden)),
        ("task", "--set", questions(around)),
        ("ask", "--set", questions(around), "--item", "F1-q1"),
        ("experience", "add", "--file", around / "oracle/items.jsonl", "--kind", "doc"),
        ("experience", "add", "--session-file", stream(around)),
        ("source", "replace", "--root", row["root_id"], "--file", stream(around)),
        ("ask", "--set", questions(hidden), "--item", "F1-q1"),
        ("task", "--set", pointed),
        ("ask", "--set", pointed, "--item", "F1-q1"),
        ("experience", "add", "--session-file", stream(hidden)),
        ("experience", "add", "--file", stream(hidden), "--kind", "doc"),
        ("experience", "add", "--file", hidden / "oracle/items.jsonl", "--kind", "doc"),
        ("source", "replace", "--root", row["root_id"], "--file", stream(hidden)),
    ):
        code, out, err = found.call(*argv, "--state", found.state())
        assert (code, out) == (2, "") and err.startswith("fcl: SEAL_INVALID"), (argv, err)
        assert found.on("session", "status") == before, argv
        assert answers_of(found.run_dir(), "predictions") == [], argv
    assert opened_under(seen, hidden) == {os.path.realpath(hidden / files.WORLD_MANIFEST_NAME)}
    # sealed가 아닌 세계의 문항 파일은 세계 없는 세션이 그대로 읽어 묻는다
    assert len(found.on("task", "--set", questions(f1))["answers"]) == len(ASKED["over2"])
    assert opened_under(seen, f1) >= {os.path.realpath(questions(f1))}
    assert found.on("session", "stop")["run_state"] == "OK"


def test_a_link_in_a_sealed_world_is_not_followed_out_of_it(cli, f1, monkeypatch):
    """적힌 자리가 sealed 세계의 안이면 실제 파일이 밖에 있어도 거부한다."""
    found = cli()
    hidden = sealed_world(f1, found.root / "sealed")
    outer = {name: found.root / name for name in ("asked", "fed", "text", "budget")}
    shutil.copyfile(questions(f1), outer["asked"])
    shutil.copyfile(stream(f1), outer["fed"])
    outer["text"].write_text("The mill opened in spring.")
    outer["budget"].write_text("{}")
    inner = {name: hidden / "learner" / name for name in outer}
    for name, path in inner.items():
        path.symlink_to(outer[name])
    found.start("--on-stop", "close")
    row = found.on("experience", "add", "--file", outer["text"], "--kind", "obs")["pieces"][0]
    found.on("experience", "close")
    seen = watch_opens(monkeypatch)
    for argv in (
        ("task", "--set", inner["asked"]),
        ("ask", "--set", inner["asked"], "--item", "F1-q1"),
        ("experience", "add", "--session-file", inner["fed"]),
        ("experience", "add", "--file", inner["text"], "--kind", "doc"),
        ("source", "replace", "--root", row["root_id"], "--file", inner["text"]),
    ):
        assert found.on(*argv, code=2)["error"]["code"] == errors.SEAL_INVALID, argv
    late = starting(found, "--budget-file", inner["budget"], name="late", run_id="late")
    assert found.run(*late, code=2)["error"]["code"] == errors.SEAL_INVALID
    assert not {str(path) for path in outer.values()} & set(seen)
    assert len(found.on("task", "--set", outer["asked"])["answers"]) == len(ASKED["over2"])
    assert found.on("session", "stop")["run_state"] == "OK"


def test_the_files_of_another_world_are_read_where_the_kernel_opens_them(cli, f1, monkeypatch):
    found = cli()
    around, pointed = detour(found.root, f1), found.root / "asked"
    pointed.symlink_to(questions(f1))
    text = found.root / "one.txt"
    text.write_text("The mill opened in spring.")
    found.start("--on-stop", "close")
    found.on("experience", "add", "--file", text, "--kind", "obs")
    found.on("experience", "close")
    seen = watch_opens(monkeypatch)
    assert len(found.on("task", "--set", questions(around))["answers"]) == len(ASKED["over2"])
    assert opened_under(seen, f1) == {
        os.path.realpath(path) for path in (f1 / files.WORLD_MANIFEST_NAME, questions(f1))
    }
    assert found.on("session", "stop")["run_state"] == "OK"
    # 세계가 있는 세션도 그 파일의 실제 자리에서 세계를 찾는다
    found.start("--world-dir", f1, "--rendering", "doc", "--volume", "in", name="w", run_id="w")
    assert found.on("experience", "add", "--session-file", stream(around), name="w")["added"] == 1
    found.on("experience", "close", name="w")
    for path in (questions(around), pointed):
        answers = found.on("task", "--set", path, name="w")["answers"]
        assert [answer["item_id"] for answer in answers] == ASKED["in"]
    found.on("session", "stop", name="w")


def turning(look, link: Path, target: Path):
    """`look`이 검사를 마친 바로 뒤에 `link`가 `target`을 가리키게 되는 것."""

    def looked(path):
        found = look(path)
        link.unlink()
        link.symlink_to(target)
        return found

    return looked


def test_the_place_that_was_checked_is_the_one_that_is_read(cli, f1, monkeypatch):
    """받은 경로를 다시 풀지 않는다: 검사 뒤에 link가 sealed 세계로 바뀌어도 검사한 파일을 읽는다."""
    found = cli()
    hidden = sealed_world(f1, found.root / "sealed")
    link, text = found.root / "lk", found.root / "one.txt"
    text.write_text("The mill opened in spring.")
    budget = found.root / "budget.json"
    budget.write_text('{"calls": 9}')
    seen = watch_opens(monkeypatch)

    def run(target, *argv):
        link.unlink(missing_ok=True)
        link.symlink_to(target)
        with monkeypatch.context() as patch:
            patch.setattr(world, "refuse_sealed", turning(world.refuse_sealed, link, stream(hidden)))
            return found.run(*argv)

    run(budget, *starting(found, *PLACE, "--on-stop", "close", "--budget-file", link))
    assert found.manifest()["execution"]["session_budget"]["calls"] == 9
    state = ("--state", found.state())
    fed = run(text, "experience", "add", "--file", link, "--kind", "obs", *state)
    assert fed["pieces"][0]["root_id"] == root_id(None, text.read_text())
    found.on("experience", "close")
    assert len(run(questions(f1), "task", "--set", link, *state)["answers"]) == len(ASKED["over2"])
    found.on("session", "stop")
    assert opened_under(seen, hidden) == set()


def test_a_path_that_cannot_be_opened_is_told_like_a_missing_file(cli, f1, monkeypatch):
    """없는 이름 뒤의 `..`는 커널이 열지 못한다. 글자로 지운 자리에 파일이 있어도 열지 않는다."""
    found = cli()
    hidden = sealed_world(f1, found.root / "sealed")
    text = found.root / "one"
    shutil.copyfile(questions(f1), text)
    found.start()
    found.on("experience", "add", "--file", text, "--kind", "obs")
    found.on("experience", "close")
    seen = watch_opens(monkeypatch)
    missing, cut = found.root / "gone/one", found.root / "gone/../one"
    for argv in (
        ("task", "--set"),
        ("ask", "--item", "F1-q1", "--set"),
        ("experience", "add", "--kind", "obs", "--file"),
        ("experience", "add", "--session-file"),
        ("source", "replace", "--root", "r", "--file"),
    ):
        told = [found.on(*argv, path, code=2)["error"] for path in (missing, cut)]
        assert told[0] == told[1] and told[0]["code"] == errors.BAD_REQUEST, argv
        within = found.on(*argv, hidden / "gone/../learner/questions.gen.jsonl", code=2)["error"]
        assert within["code"] == errors.SEAL_INVALID, argv
    assert str(text) not in seen and str(cut) not in seen
    assert opened_under(seen, hidden) == {os.path.realpath(hidden / files.WORLD_MANIFEST_NAME)}
    found.on("session", "stop")


def test_a_place_that_cannot_be_asked_is_never_opened(tmp_path, f1, monkeypatch):
    around = detour(tmp_path, f1)
    given, real = questions(around), Path(os.path.realpath(questions(f1)))
    around_the_world = [tmp_path / "deep", tmp_path / "deep/l"]
    for look, asked in (
        (world.refuse_sealed, [*around_the_world, f1 / "learner", real]),
        (lambda path: world.world_of(path)[0].path / "learner" / real.name, around_the_world),
    ):
        for name in asked:

            def story(number, look=look, name=name):
                with monkeypatch.context() as patch:
                    fault = doubles.fault_on_lstat(patch, name, number)
                    if number == 0:
                        assert look(given) == real
                    else:
                        with pytest.raises(FormatError, match="cannot be read"):
                            look(given)
                        assert fault.failed == 1
                return fault.met

            doubles.every_time(story)
    # 위쪽 폴더에 세계의 manifest가 있는지 물을 수 없어도 거부한다
    for folder in (tmp_path / "deep", tmp_path, f1):
        with monkeypatch.context() as patch:
            fault = doubles.fault_on_lstat(patch, folder / files.WORLD_MANIFEST_NAME, None)
            with pytest.raises(FormatError, match="cannot be read"):
                world.refuse_sealed(given)
            assert fault.failed == 1


def test_a_budget_file_of_a_sealed_world_is_not_opened(closed, f1, monkeypatch):
    hidden = sealed_world(f1, closed.root / "sealed")
    around = detour(closed.root, hidden)
    seen = watch_opens(monkeypatch)
    for path in (stream(hidden), stream(around)):
        error = closed.run(*starting(closed, "--budget-file", path), code=2)["error"]
        assert error["code"] == errors.SEAL_INVALID, path
    assert opened_under(seen, hidden) == {os.path.realpath(hidden / files.WORLD_MANIFEST_NAME)}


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
    within = list(argv)
    within[within.index("--runs-dir") + 1] = str(results / "runs")
    refused(found, *within, says="outside FCL_RESULTS_DIR")  # --state만 밖이다
    argv[argv.index("--state") + 1] = str(results / "state")
    assert "outside" in found.run(*argv, code=2)["error"]["message"]  # --runs-dir이 밖이다
    del argv[argv.index("--runs-dir") : argv.index("--runs-dir") + 2]
    assert found.run(*argv)["run_dir"] == str(results / "runs/r1")
    found.run("session", "stop", "--state", results / "state")
    assert records.hash_outputs(results)[1] == []


STATE_COMMANDS = {
    name: [*name.split(), *given] for name, given in {
        "session status": (), "session stop": (), "experience close": (), "save": (), "restore": (),
        "diff": (), "ledger show": (), "report": ("--oracle-dir", "o"), "task": ("--set", "q"),
        "ask": ("--question", "q"), "source retract": ("--root", "r"),
        "experience add": ("--session-file", "f"),
        "sleep": (), "store ls": (), "store show": ("i",), "store offload": ("i",),
        "store load": ("i",),
    }.items()
}  # fmt: skip


def test_the_folder_beside_the_state_folder_is_in_the_results_folder_too(cli):
    """통신 폴더(`<상태 폴더>.cli`)도 산출물의 자리다."""
    found = cli()
    results = found.root / "results"
    results.mkdir()
    (found.root / "results.cli").mkdir()
    resume_ = ("session", "resume", "--run", results / "runs/r1", "--model-dir", found.root / "model")
    commands_ = [*STATE_COMMANDS.values(), resume_]
    for folder, states in (
        (results, (results, found.root / "s", results / "../s")),
        # 상태 폴더는 밖인데 통신 폴더는 결과 폴더다
        (found.root / "results.cli", (results,)),
    ):
        found.environ["FCL_RESULTS_DIR"] = str(folder)
        for state in states:
            argv = list(starting(found, *PLACE))
            argv[argv.index("--state") + 1] = state
            argv[argv.index("--runs-dir") + 1] = folder / "runs"
            refused(found, *argv, says="outside FCL_RESULTS_DIR")
            for command in commands_:
                refused(found, *command, "--state", state, says="outside FCL_RESULTS_DIR")
    assert os.listdir(results) == os.listdir(found.root / "results.cli") == []


def test_without_a_results_folder_the_state_folder_is_anywhere(cli):
    found = cli()
    assert found.start()["state_dir"] == str(found.state())
    assert (found.root / "state/s.cli/lock").exists()
    found.on("session", "stop")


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


def test_the_observation_rendering_runs_the_cells_with_questions_only(cli, f1):
    found = cli()
    opened = found.start("--world-dir", f1, "--rendering", "obs", "--on-stop", "close")
    assert [row["cell"] for row in opened["cells"]] == found.manifest()["data"]["tiers"] == [
        "near", "over2",
    ]  # fmt: skip
    for cell, added in (("near", 10), ("over2", 5)):  # 뺀 in의 다섯 조각은 near에 든다
        fed = found.feed(f1, rendering="obs")
        assert (fed["cell"], fed["added"]) == (cell, added)
        assert found.on("task", "--set", questions(f1))["cell"] == cell
    assert found.on("session", "stop")["run_state"] == "OK"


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


# --- (7) 요청의 차례 ---------------------------------------------------------------------------------


@pytest.fixture
def lines(monkeypatch):
    """이 프로세스의 CLI가 runtime과 주고받은 줄 전부. 차례 그대로다."""
    kept: list[bytes] = []

    class Recording(transport.Channel):
        def _write(self, data, until):
            kept.append(bytes(data))
            super()._write(data, until)

        def _line(self, until):
            kept.append(super()._line(until))
            return kept[-1]

    monkeypatch.setattr(transport, "Channel", Recording)
    return kept


def sent(lines) -> list[tuple[str, dict]]:
    """보낸 요청. status는 CLI가 자리를 알려고 묻는 것이라 뺀다."""
    found = [json.loads(line) for line in lines]
    return [(r["op"], r["payload"]) for r in found if r.get("op", "status") != "status"]


def test_every_arm_gets_the_same_requests_in_the_same_order(cli, f1, lines):
    found, seen = cli(), {}
    for arm in ("base", "ctx-full"):
        lines.clear()
        found.start("--world-dir", f1, "--rendering", "doc", name=arm, arm=arm, run_id=arm)
        for _ in ASKED:
            found.feed(f1, name=arm)
            found.on("task", "--set", questions(f1), name=arm)
        found.on("session", "stop", name=arm)
        seen[arm] = sent(lines)
    pieces = [{"kind": "doc", **record} for record in doubles.lines(stream(f1))]
    texts = {record["item_id"]: record for record in doubles.lines(questions(f1))}
    expected = []
    for number, items in enumerate(ASKED.values()):  # ex-f1의 문서는 칸마다 하나씩 는다
        again = {"reopen": True} if number else {}
        expected += [("experience_add", {"pieces": [pieces[number]], **again}), ("end_feed", {})]
        expected += [("ask", {**texts[item], "mode": "gen"}) for item in items]
    for arm, (opened, *rest) in seen.items():
        assert (opened[0], opened[1]["arm"]) == ("session_start", arm)
        assert rest == [*expected, ("shutdown", {})]


def test_the_function_that_makes_the_requests_of_a_cell(f1):
    """낱 명령이 보낸 것과 같은 차례를 한 번에 만든다. 묶음 실행이 쓴다."""
    opened, made, before = world.World(f1), [], 0
    for cell in opened.cells("obs"):
        pieces = [world.piece_record(piece, "obs") for piece in opened.stream("obs")]
        made += world.cell_requests(
            pieces[before : cell.pieces], opened.questions(cell, "choice-pmi"), "choice-pmi",
            reopen=before > 0,
        )  # fmt: skip
        before = cell.pieces
    # 관측 렌더링에서 near는 열 조각과 세 문항, over2는 다섯 조각과 일곱 문항이다(data-examples)
    assert [op for op, _ in made] == [
        "experience_add", "end_feed", *["ask"] * 3, "experience_add", "end_feed", *["ask"] * 7,
    ]  # fmt: skip
    assert [len(payload["pieces"]) for op, payload in made if op == "experience_add"] == [10, 5]
    assert [payload.get("reopen") for _, payload in made if "item_id" not in payload] == [
        None, None, True, None,
    ]  # fmt: skip
    assert {len(payload["options"]) for op, payload in made if op == "ask"} == {5}
    assert world.cell_requests([], [], "gen", reopen=True) == [("end_feed", {"reopen": True})]


def test_a_cell_without_new_pieces_is_opened_and_closed_by_one_request(cli, f1, lines):
    found = cli()
    thin = found.root / "thin"
    shutil.copytree(f1, thin)
    cuts = files.read_cuts(thin / files.CUTS_FILE)
    cuts["doc"]["in"]["pieces"] = 2  # near의 조각이 모두 첫 칸에 든다
    files.write_cuts(thin / files.CUTS_FILE, cuts)
    rewrite_manifest(thin)
    found.start("--world-dir", thin, "--rendering", "doc", "--volume", "in,near", "--on-stop", "close")
    assert found.feed(thin)["added"] == 2
    found.on("task", "--set", questions(thin))
    lines.clear()
    added = found.on("experience", "add", "--session-file", stream(thin))
    assert (added["cell"], added["added"]) == ("near", 0) and sent(lines) == []
    assert found.on("experience", "close")["cell"] == "near"
    assert sent(lines) == [("end_feed", {"reopen": True})]
    answers = found.on("task", "--set", questions(thin), "--cell", "near")["answers"]
    assert [answer["item_id"] for answer in answers] == ASKED["near"]
    refusal = found.on("experience", "close", code=2)["error"]["message"]
    assert found.on("session", "stop")["run_state"] == "OK", refusal


# --- (12) 세계와 정답의 경로 ----------------------------------------------------------------------------


def processes_of(found: Cli, when: str) -> tuple[dict, dict]:
    """떠 있는 지킴이와 runtime의 명령 인자, 환경, 작업 폴더. 그리고 그 pid."""
    pids = transport.read_pids(transport.comm_dir(found.state()))
    seen = {}
    for name, process in pids.items():
        for part in ("cmdline", "environ"):
            seen[f"{when} {name} {part}"] = Path(f"/proc/{process['pid']}/{part}").read_bytes()
        seen[f"{when} {name} cwd"] = os.readlink(f"/proc/{process['pid']}/cwd").encode()
    return seen, pids


def test_the_world_and_gold_paths_reach_no_part_of_the_runtime(cli, f1, lines, monkeypatch):
    found = cli(link=transport.FifoLink)
    monkeypatch.chdir(f1)  # shell이 세계 폴더에서 불렀어도
    found.environ |= {
        "PWD": str(f1), "OLDPWD": str(f1 / "oracle"), "FCL_CLI_GOLD": f"{f1}/oracle", "W": str(f1),
    }  # fmt: skip
    found.start("--world-dir", f1, "--rendering", "doc", "--volume", "in,near")
    seen, pids = processes_of(found, "start")
    argv = seen["start runtime cmdline"].split(b"\0")
    number = os.path.basename(argv[argv.index(b"--config") + 1]).decode()
    config = Path(f"/proc/{pids['runtime']['pid']}/fd/{number}").read_bytes()
    assert json.loads(config)["world"]["world_sha256"] == files.world_hash(f1)
    seen["config"] = config
    for cell in ("in", "near"):
        found.feed(f1)
        found.on("task", "--set", questions(f1))
        # 대역의 arm manifest는 지금 코드의 arm이 내는 것이 아니라 INVALID다. 채점은 끝까지 돈다
        report = found.on("report", "--oracle-dir", f1 / "oracle", code=3)
        assert report["interim"] and {row["cell"] for row in report["scores"]} >= {cell}
    found.on("source", "retract", "--root", root_id("d1", doubles.lines(stream(f1))[0]["text"]))
    found.on("session", "stop")
    found.run("session", "resume", "--state", found.state(), "--run", found.run_dir(),
              "--model-dir", found.root / "model")  # fmt: skip
    seen |= processes_of(found, "resume")[0]  # resume은 세계 폴더를 모른다
    found.on("session", "stop")
    for when in ("start", "resume"):
        assert os.fsencode(found.mark) in seen[f"{when} runtime environ"]  # 볼 것이 있는 환경이다
    assert len(lines) > 40 and any(b'"session_start"' in line for line in lines)
    seen |= {f"line {number}": line for number, line in enumerate(lines)}
    seen |= {f"file {name}": body or b"" for name, body in doubles.tree(found.root).items()}
    assert any(name.endswith("s.cli/runtime.log") for name in seen)
    for name, body in seen.items():
        assert os.fsencode(f1) not in body and b"oracle" not in body, name


def test_no_listed_variable_carries_the_world_folder_to_the_runtime(cli, f1):
    """허용 목록의 이름이라도 값에 세계 폴더의 경로가 있으면 넘기지 않는다. 적힌 경로와 푼 경로 모두다."""
    found = cli(link=transport.FifoLink)
    link = found.root / "lw"
    link.symlink_to(f1)
    found.environ |= {"LANG": f"{f1}/oracle", "TMPDIR": str(link), "TZ": "UTC"}
    found.start("--world-dir", link, "--rendering", "doc", "--volume", "in")
    seen, _ = processes_of(found, "start")
    for name in ("keeper", "runtime"):
        given = dict(pair.split(b"=", 1) for pair in seen[f"start {name} environ"].split(b"\0") if pair)
        assert given[b"TZ"] == b"UTC" and os.fsencode(found.mark) in given[b"PATH"]
        assert not {b"LANG", b"TMPDIR"} & set(given)
    found.on("session", "stop")


# --- 끝난 모양과 이어받기 ----------------------------------------------------------------------------------


def resume(found: Cli, *extra, name="s", run_id="r1", code=0) -> dict:
    return found.run("session", "resume", "--state", found.state(name), "--run", found.run_dir(run_id),
                     "--model-dir", found.root / "model", *extra, code=code)  # fmt: skip


def wait_until(is_true, limit=30.0) -> None:
    until = time.monotonic() + limit
    while not is_true():
        assert time.monotonic() < until, "it did not happen in time"
        time.sleep(0.05)


def nothing_left(found: Cli, name="s") -> bool:
    """띄운 프로세스가 없고 FIFO와 pid 파일도 없다."""
    left = set(os.listdir(transport.comm_dir(found.state(name))))
    return not marked(found.mark) and not left & {"requests", "replies", "pids.json"}


def kill_runtime(found: Cli, name="s") -> None:
    """runtime만 강제로 끝내고 지킴이가 치우기를 기다린다."""
    pids = transport.read_pids(transport.comm_dir(found.state(name)))
    os.kill(pids["runtime"]["pid"], signal.SIGKILL)
    wait_until(lambda: nothing_left(found, name))


def answers_of(run_dir: Path, name: str) -> list[dict]:
    """`predictions`나 `reasks`의 답. 두 파일에 함께 있는 값만 남겨 견줄 수 있게 한다."""
    kept = ("raw_text", "retry_texts", "response_kind", "logprobs_by_option")
    return [
        {"item_id": row["item_id"], "tier": row["tier"],
         **{field: row.get("answer", row).get(field) for field in kept}}
        for row in doubles.lines(run_dir / f"outputs/{name}.jsonl")
    ]  # fmt: skip


def test_a_stop_suspends_or_closes_as_it_was_opened(cli, f1):
    found = cli()
    for name, way, state in (("a", (), "SUSPENDED"), ("b", ("--on-stop", "close"), "OK")):
        opened = found.start("--world-dir", f1, "--rendering", "doc", "--volume", "in", *way,
                             name=name, run_id=name)  # fmt: skip
        assert "--on-stop close" in opened["notes"][-1] or state == "OK"
        found.feed(f1, name=name)
        found.on("task", "--set", questions(f1), name=name)
        stopped = found.on("session", "stop", name=name)
        assert stopped["run_state"] == state
        done = commands.Run(found.run_dir(name)).done()
        assert (done and done["status"]) == (None if state == "SUSPENDED" else "OK")
        assert stopped.get("done") == (done and {"status": "OK", "reason": None})
        assert ("중단" in stopped["notes"][0]) == (state == "SUSPENDED")
        error = found.on("task", "--set", questions(f1), name=name, code=2)["error"]["message"]
        assert ("suspended" if state == "SUSPENDED" else "closed as OK") in error


@pytest.mark.parametrize("on_stop", ["suspend", "close"])
def test_a_stop_that_ends_invalid_says_so(cli, f1, on_stop):
    found = cli()
    found.start("--world-dir", f1, "--rendering", "doc", "--volume", "in", "--on-stop", on_stop)
    found.feed(f1)
    found.on("task", "--set", questions(f1))
    with open(found.run_dir() / "outputs/reasks.jsonl", "ab") as stream_:
        stream_.write(b'{"item_id": "F1-q2"}\n')
    stopped = found.on("session", "stop", code=3)
    end = records.read_done(found.run_dir())
    assert end["status"] == stopped["run_state"] == "INVALID"
    assert stopped["done"] == {"status": "INVALID", "reason": end["reason"]}
    assert stopped["error"]["code"] == errors.LEDGER_MISMATCH
    assert "INVALID" in stopped["error"]["message"] and end["reason"] in stopped["error"]["message"]
    assert "중단" not in json.dumps(stopped, ensure_ascii=False)
    again = found.on("session", "stop", code=2)["error"]["message"]  # 유휴 상한으로 이미 닫힌 때도 이 길이다
    assert f"closed as INVALID: {end['reason']}" in again and "suspended" not in again
    assert "closed (INVALID)" in resume(found, code=2)["error"]["message"]


def test_a_run_whose_runtime_died_is_neither_ok_nor_suspended(cli, f1):
    for link in (transport.FifoLink, transport.PipeLink):
        found = cli(link.__name__, link=link)
        found.start("--world-dir", f1, "--rendering", "doc", "--volume", "in")
        found.feed(f1)
        if link is transport.FifoLink:
            kill_runtime(found)
            error = found.on("session", "stop", code=2)["error"]["message"]
        else:
            os.kill(found.link.pid(found.state()), signal.SIGKILL)
            stopped = found.on("session", "stop", code=1)
            assert stopped["run_state"] == "UNFINISHED" and stopped["done"] is None
            error = stopped["error"]["message"]
        assert "unfinished" in error and "suspended" not in error
        status = found.on("session", "status")
        assert (status["run_state"], status["live"], status["pid"]) == ("UNFINISHED", False, None)
        assert commands.Run(found.run_dir()).done() is None and nothing_left(found)
        assert "unfinished" in resume(found, code=2)["error"]["message"]


def test_a_session_starts_on_a_new_state_folder(cli):
    found = cli(link=transport.FifoLink)
    found.start()
    status = found.on("session", "status")
    assert (status["live"], status["pieces"], status["session_state"]) == (True, 0, "feed_open")
    assert sorted(marked(found.mark)) == sorted([status["pid"], status["keeper_pid"]])
    inside = {path.name for path in entries(found.state())}  # runtime이 만든 것뿐이다
    assert not {"requests", "replies", "pids.json", "session.json", "runtime.log"} & inside
    found.on("session", "stop")
    assert nothing_left(found)


def test_the_state_folder_of_a_session_that_died_before_any_piece_is_used_again(cli):
    found = cli(link=transport.FifoLink)
    found.start()
    kill_runtime(found)
    found.start(run_id="r2")
    text = found.root / "one.txt"
    text.write_text("The mill opened in spring.")
    assert found.on("experience", "add", "--file", text, "--kind", "obs")["added"] == 1
    kill_runtime(found)
    # 조각을 받은 뒤 죽은 세션의 state는 새 run에 줄 수 없다
    error = found.start(run_id="r3", code=2)["error"]
    assert error["code"] == errors.BAD_REQUEST
    assert nothing_left(found) and not commands.records.may_exist(found.run_dir("r3"))


CUT_OFF = """
import os, sys
from fcl.cli import commands, main, transport
commands.Settings.write = lambda settings, state: os._exit(9)
main.main(sys.argv[1:], link=transport.FifoLink(command=[COMMAND]))
"""


def test_a_start_that_was_killed_leaves_a_session_that_can_be_stopped(cli):
    """열린 세션의 설정을 적기 앞에 죽은 `session start`. 다른 명령은 앞선 run의 설정을 쓰지 않는다."""
    found = cli(link=transport.FifoLink)
    program = CUT_OFF.replace("[COMMAND]", repr(doubles.DOUBLE_RUNTIME))
    for number in (1, 2):  # 둘째는 앞선 run의 설정이 남아 있다
        argv = map(str, starting(found, *PLACE, run_id=f"cut{number}"))
        done = subprocess.run([sys.executable, "-c", program, *argv], env=found.environ, timeout=60,
                              cwd=clean_tree.SOURCE)  # fmt: skip
        assert done.returncode == 9 and len(marked(found.mark)) == 2
        for argv in (("session", "status"), ("experience", "close"), ("save",)):
            assert "was cut off" in found.on(*argv, code=2)["error"]["message"]
        error = found.on("session", "stop", code=1)["error"]["message"]
        assert "the session is ended" in error and nothing_left(found)
        if number == 1:
            shutil.rmtree(found.state())  # 중단한 세션이 저장본을 남겼다
            found.start("--on-stop", "close")
            kill_runtime(found)
    assert found.on("session", "status")["run_id"] == "r1"


def test_an_idle_session_is_suspended_and_goes_on_later(cli, f1):
    found = cli(link=transport.FifoLink)
    found.start("--world-dir", f1, "--rendering", "doc", "--volume", "in,near", "--idle-timeout", "3")
    found.feed(f1)
    found.on("task", "--set", questions(f1))
    first = found.on("session", "status")["pid"]
    wait_until(lambda: nothing_left(found))
    status = found.on("session", "status")
    assert (status["live"], status["run_state"]) == (False, "SUSPENDED")
    opened = resume(found, "--idle-timeout", "600")
    assert opened["restored"]["pieces"] == 1 and opened["cell"] == "in"
    assert found.on("session", "status")["pid"] not in (None, first)
    found.on("experience", "close")
    found.on("task", "--set", questions(f1))
    assert answers_of(found.run_dir(), "reasks") == answers_of(found.run_dir(), "predictions") != []
    assert found.feed(f1)["cell"] == "near"
    found.on("task", "--set", questions(f1))
    assert found.on("session", "stop")["run_state"] == "SUSPENDED"
    resume(found, "--on-stop", "close")  # 판정용 채점에 쓸 run으로 닫는다
    found.on("experience", "close")
    assert found.on("session", "stop")["done"] == {"status": "OK", "reason": None}


@pytest.mark.parametrize("on_stop", ["suspend", "close"])
def test_a_run_over_its_budget_is_told_when_it_goes_on_and_can_be_stopped(cli, f1, on_stop):
    found = cli()
    budget = found.root / "budget.json"
    budget.write_text('{"calls": 2}')
    found.start("--world-dir", f1, "--rendering", "doc", "--volume", "near", "--budget-file", budget)
    found.feed(f1)
    asked = found.on("task", "--set", questions(f1), code=1)
    assert asked["error"]["code"] == errors.BUDGET_EXCEEDED
    assert [answer["item_id"] for answer in asked["answers"]] == ASKED["near"][:2]
    assert [row["item_id"] for row in asked["failed"]] == ASKED["near"][2:3]  # 뒤 문항은 묻지 않았다
    assert found.on("session", "stop")["run_state"] == "SUSPENDED"
    opened = resume(found, "--on-stop", on_stop, code=1)
    assert opened["error"]["code"] == errors.BUDGET_EXCEEDED and opened["run_id"] == "r1"
    assert "session stop" in opened["error"]["message"]
    assert found.on("session", "status")["live"] is True
    refusal = found.on("experience", "close", code=1)["error"]["code"]
    assert refusal == errors.BUDGET_EXCEEDED
    stopped = found.on("session", "stop")
    assert stopped["run_state"] == ("OK" if on_stop == "close" else "SUSPENDED")


def test_a_run_goes_on_from_another_place(cli, f1):
    found = cli("old")
    found.start("--world-dir", f1, "--rendering", "doc", "--volume", "in")
    found.feed(f1)
    found.on("session", "stop")
    moved = cli("new")
    for name in ("state", "runs"):
        shutil.move(found.root / name, moved.root / name)
    opened = resume(moved, "--base", DOUBLE, "--on-stop", "close")
    assert opened["run_dir"] == str(moved.run_dir()) and opened["restored"]["pieces"] == 1
    assert moved.on("session", "status")["run_dir"] == str(moved.run_dir())
    moved.on("experience", "close")
    moved.on("task", "--set", questions(f1))
    assert moved.on("session", "stop")["run_state"] == "OK"


def test_what_cannot_go_on_is_refused_before_a_runtime(cli, f1):
    found = cli()
    for run_id, way in (("open", "suspend"), ("other", "suspend"), ("closed", "close")):
        found.start("--world-dir", f1, "--rendering", "doc", "--volume", "in", "--on-stop", way,
                    name=run_id, run_id=run_id)  # fmt: skip
        found.feed(f1, name=run_id)
        found.on("task", "--set", questions(f1), name=run_id)
        found.on("session", "stop", name=run_id)
    found.link, before = NoRuntime(), doubles.tree(found.root)
    for name, run_id, extra, code, says in (
        ("open", "open", ("--base", "local:fcl-tests/other"), errors.REVISION_MISMATCH, "--base"),
        ("open", "open", ("--base", f"{DOUBLE}@{'e' * 40}"), errors.REVISION_MISMATCH, "--base"),
        ("open", "open", ("--base", "product:codex"), errors.UNSUPPORTED_OP, "P0-3부터"),
        ("closed", "closed", (), errors.BAD_REQUEST, "closed (OK)"),
        ("open", "other", (), errors.BAD_REQUEST, "is another run (open)"),
        ("none", "open", (), errors.BAD_REQUEST, "no session was started"),
        ("open", "none", (), errors.BAD_REQUEST, "no readable run manifest"),
    ):
        error = resume(found, *extra, name=name, run_id=run_id, code=2)["error"]
        assert error["code"] == code and says in error["message"], (name, run_id, extra)
    assert doubles.tree(found.root) == before
    error = found.run("session", "resume", "--state", found.state("open"), "--run",
                      found.run_dir("open"), "--model-dir", found.root / "none", code=2)["error"]  # fmt: skip
    assert "--model-dir" in error["message"]


# --- 나머지 명령 -----------------------------------------------------------------------------------------


def test_a_session_without_a_world(cli, f1):
    found = cli(adapter="DiffAdapterDouble")
    found.start("--on-stop", "close")
    text, other = found.root / "one.txt", found.root / "two.txt"
    text.write_text("The mill opened in spring.")
    other.write_text("The mill opened in autumn.")
    row = found.on("experience", "add", "--file", text, "--kind", "obs")["pieces"][0]
    assert row["root_id"] == root_id(None, text.read_text())
    # 세계의 stream은 세계 없는 세션에도 넣을 수 있다. 같은 조각은 두 번 넣지 않는다
    assert found.on("experience", "add", "--session-file", stream(f1), "--cell", "near")["added"] == 2
    assert found.on("experience", "add", "--session-file", stream(f1), "--cell", "over2")["added"] == 1
    question = ("ask", "--question", "When did the mill open?")
    assert found.on(*question, code=2)["error"]["code"] == errors.FEED_NOT_CLOSED
    found.on("experience", "close")
    item_id = found.on(*question)["answers"][0]["item_id"]
    assert found.on(*question)["answers"][0]["item_id"] == item_id
    assert [row["item_id"] for row in answers_of(found.run_dir(), "reasks")] == [item_id]
    assert "breaks" not in found.on("save", "--snapshot", "before")
    digest = found.on("session", "status")["state_digest"]
    changed = found.on("source", "replace", "--root", row["root_id"], "--file", other)
    assert changed["notes"] == [commands._REBUILT]
    shown = found.on("diff")
    assert text.read_text() not in json.dumps(shown) and other.read_text() in json.dumps(shown)
    assert found.on(*question, code=2)["error"]["code"] == errors.FEED_NOT_CLOSED
    restored = found.on("restore", "--snapshot", "before")
    assert any("철회와 교체도 되돌아갔다" in note for note in restored["notes"])
    assert found.on("session", "status")["state_digest"] == digest
    found.on("source", "retract", "--root", row["root_id"])
    found.on("experience", "close")
    assert found.on("report", "--oracle-dir", f1 / "oracle", code=2)["error"]["message"].strip() == (
        "a run without a world has no gold answers to score with"
    )
    assert found.on("session", "stop")["run_state"] == "OK"


def test_a_session_with_a_world_takes_its_own_files_only(cli, worlds, f1):
    found = cli()
    found.start("--world-dir", f1, "--rendering", "doc", "--volume", "in,near")
    text = found.root / "one.txt"
    text.write_text("The mill opened in spring.")
    add = ("experience", "add", "--session-file")
    for argv, says in (
        (("experience", "add", "--file", text, "--kind", "obs"), "its stream only"),
        (("experience", "add", "--file", text), "come together"),
        (("experience", "add"), "give one of"),
        ((*add, text), "a stream file"),
        ((*add, stream(worlds / "f2")), "another world"),
        ((*add, stream(f1, "obs")), "the doc stream"),
        ((*add, stream(f1), "--cell", "near"), "at the cell in, not near"),
        ((*add, questions(f1)), "a stream file"),
    ):
        assert says in found.on(*argv, code=2)["error"]["message"], argv
    found.feed(f1)
    outside_file = found.root / "questions.gen.jsonl"
    shutil.copyfile(questions(f1), outside_file)
    for argv, says in (
        (("task", "--set", outside_file), "its world only"),
        (("task", "--set", questions(worlds / "f2")), "another world"),
        (("task", "--set", questions(f1, "choice")), "gen question file"),
        (("task", "--set", questions(f1), "--cell", "near"), "at the cell in, not near"),
        (("ask", "--set", questions(f1), "--item", "F1-q1"), "of the cell in"),
        (("ask", "--set", questions(f1)), "come together"),
        (("ask", "--question", "What?"), "its world only"),
        (("ask",), "give one of"),
    ):
        assert says in found.on(*argv, code=2)["error"]["message"], argv
    assert answers_of(found.run_dir(), "predictions") == []  # 거부된 것은 묻지 않았다
    asked = found.on("ask", "--set", questions(f1), "--item", "F1-q2")
    assert [answer["item_id"] for answer in asked["answers"]] == ["F1-q2"]
    found.on("session", "stop")


def test_the_choice_modes_need_four_options(cli):
    found = cli()
    found.start("--mode", "choice-gen")
    text = found.root / "one.txt"
    text.write_text("The mill opened in spring.")
    found.on("experience", "add", "--file", text, "--kind", "obs")
    found.on("experience", "close")
    ask = ("ask", "--question", "When?")
    four = [word for name in ("May", "June", "July", "August") for word in ("--option", name)]
    assert "needs 4 options" in found.on(*ask, code=2)["error"]["message"]
    assert "needs 4 options" in found.on(*ask, *four[:-1], "not stated", code=2)["error"]["message"]
    assert len(found.on(*ask, *four)["answers"]) == 1
    found.on("session", "stop")


def test_the_ledger_is_shown_by_cell_and_segment(cli, f1):
    found = cli()
    found.start("--world-dir", f1, "--rendering", "doc", "--volume", "in,near", "--on-stop", "close")
    found.feed(f1)
    found.on("task", "--set", questions(f1))
    # near의 네 문항은 열린 과제 구간에 있다
    found.feed(f1)
    found.on("task", "--set", questions(f1))
    rows = found.on("ledger", "show")["rows"]
    assert {(row["cell"], row["segment"]): row["model_ops"] for row in rows
            if row["segment"] == "task"} == {("in", "task"): 1, ("(run)", "task"): 1,
                                             ("(open)", "task"): 4}  # fmt: skip
    found.on("session", "stop")
    shown = found.run("ledger", "show", "--run", found.run_dir(), "--segment", "task")
    assert shown["run_state"] == "OK" and {row["segment"] for row in shown["rows"]} == {"task"}
    assert {row["cell"]: row["model_ops"] for row in shown["rows"]} == {"in": 1, "near": 4, "(run)": 5}
    assert found.on("ledger", "show", code=0)["run_state"] == "OK"


def closed_run(found: Cli, f1: Path) -> Path:
    """문항을 모두 물은 닫힌 run의 폴더. runtime은 대역이다."""
    found.start("--world-dir", f1, "--rendering", "doc", "--volume", "in", "--on-stop", "close")
    found.feed(f1)
    found.on("task", "--set", questions(f1))
    assert found.on("session", "stop")["run_state"] == "OK"
    return found.run_dir()


def test_a_report_stays_out_of_the_run_folder(cli, f1, monkeypatch):
    found = cli()
    run, link = closed_run(found, f1), found.root / "lk"
    link.symlink_to(run)
    report = ("report", "--oracle-dir", f1 / "oracle", "--run")
    for argv in ((*report, run, "--out-dir", link / "sub"), (*report, link, "--out-dir", run / "sub")):
        refused(found, *argv, says="outside the run folder")
        at_each_failure(found, monkeypatch, link, argv, codes=(2,))
    # 상태 폴더에서 안 run 폴더의 경로에 link가 있다: run 폴더들을 옮기고 그 자리에 link를 두었다
    runs, moved = run.parent, found.root / "moved"
    runs.rename(moved)
    runs.symlink_to(moved)
    argv = ("report", "--oracle-dir", f1 / "oracle", "--state", found.state(), "--out-dir",
            moved / "r1/sub")  # fmt: skip
    refused(found, *argv, says="outside the run folder")
    at_each_failure(found, monkeypatch, runs, argv, codes=(2,))


def test_a_report_stays_out_of_every_world_folder(cli, f1, worlds):
    found = cli()
    run = closed_run(found, f1)
    own, other = (Path(shutil.copytree(world, found.root / name))
                  for name, world in (("own", f1), ("other", worlds / "f2")))  # fmt: skip
    report = ("report", "--oracle-dir", own / "oracle", "--run", run, "--out-dir")
    for world in (own, other):
        for place in places_in(world, found.root / f"lk-{world.name}"):
            refused(found, *report, place, says="outside the world folder")
        assert files.validate_world_dir(world) == []
    # 대역이라 채점은 INVALID지만 보고서는 나온다. 0인 것은 아래의 소형 모델의 시험이 본다
    found.run(*report, found.root / "new/folder", code=3)
    assert (found.root / "new/folder/report.json").is_file()


def test_a_report_stays_out_of_every_run_folder(cli, f1):
    found = cli()
    run = closed_run(found, f1)
    ended = Path(shutil.copytree(run, found.root / "ended/r2"))
    for folder in (run, ended):
        for place in places_in(folder, found.root / f"lk-{folder.name}"):
            refused(found, "report", "--oracle-dir", f1 / "oracle", "--run", run, "--out-dir", place,
                    says="outside the run folder")  # fmt: skip


def test_a_report_through_a_link_is_refused(cli, f1):
    """채점보다 먼저 본다: run 폴더에도 쓴 것이 없다."""
    found = cli()
    run, out = closed_run(found, f1), found.root / "out"
    out.mkdir()
    (found.root / "mine").write_text("mine")
    for name in ("report.json", "report.md"):
        (out / name).symlink_to(found.root / "mine")
        refused(found, "report", "--oracle-dir", f1 / "oracle", "--run", run, "--out-dir", out,
                says="is not a regular file")  # fmt: skip
        (out / name).unlink()


def test_an_end_mark_that_cannot_be_read_is_told_by_the_report(cli, f1):
    found = cli()
    run = closed_run(found, f1)
    argv = ("report", "--oracle-dir", f1 / "oracle", "--run", run)
    for data in (b"{", b"[]", b"[" * 100_000, None):
        (run / "DONE").unlink()
        (run / "DONE").mkdir() if data is None else (run / "DONE").write_bytes(data)
        before = doubles.tree(found.root)
        code, out, err = found.call(*argv)
        assert (code, out, err.count("\n")) == (1, "", 1)
        assert err.startswith("fcl: INTERNAL: DONE cannot be read")
        assert doubles.tree(found.root) == before


def test_a_busy_session_is_told_in_time(cli, monkeypatch):
    found = cli(link=transport.FifoLink)
    found.start()
    monkeypatch.setattr(commands, "_STATUS_LIMIT", 0.2)
    with transport.locked(transport.comm_dir(found.state())):
        status = found.on("session", "status")
    assert (status["live"], status["busy"]) == (True, True) and status["pid"] is not None
    assert found.on("session", "status")["busy"] is False
    found.on("session", "stop")


def test_the_session_of_a_script_is_not_taken_for_a_dead_one(cli, f1):
    """`fcl script`가 도는 동안 낱 명령은 그 세션에 닿지 못하지만 끝났다고 하지도 않는다."""
    found = cli()
    found.start("--world-dir", f1, "--rendering", "doc", "--volume", "in")
    script_link, found.link = found.link, transport.FifoLink()
    status = found.on("session", "status")
    assert (status["live"], status["busy"], status["pid"]) == (True, True, None)
    for argv in (("experience", "close"), ("session", "stop")):
        assert "a fcl script that runs its session" in found.on(*argv, code=2)["error"]["message"]
    found.link = script_link
    found.on("session", "stop")
    found.link = transport.FifoLink()
    status = found.on("session", "status")
    assert (status["live"], status["busy"], status["run_state"]) == (False, False, "SUSPENDED")


# --- (4) 원격의 길 ------------------------------------------------------------------------------------


def test_a_remote_job_does_not_open_a_session_on_a_fifo(cli, f1):
    found = cli(link=transport.FifoLink)
    results = found.root / "results"
    results.mkdir()
    found.environ["FCL_RESULTS_DIR"] = str(results)
    argv = ("session", "start", "--group", "transformer", "--base", DOUBLE, "--arm", "base",
            "--state", results / "state", "--model-dir", found.root / "model")  # fmt: skip
    refused(found, *argv, says="use fcl script")
    refused(found, "session", "resume", "--state", results / "state", "--run", results / "runs/r1",
            "--model-dir", found.root / "model", says="use fcl script")  # fmt: skip
    assert marked(found.mark) == []


# --- (7) 출력 -------------------------------------------------------------------------------------------


def test_the_default_output_is_a_table_and_errors_go_to_stderr(cli, f1, capsys):
    found = cli()

    def say(*argv, code=0):
        given = [*map(str, argv), "--state", str(found.state())]
        assert main.main(given, environ=found.environ, link=found.link) == code
        return capsys.readouterr()

    found.start("--world-dir", f1, "--rendering", "doc", "--volume", "in")
    out, err = say("task", "--set", questions(f1), code=2)
    assert out == "" and err.startswith("fcl: FEED_NOT_CLOSED: ") and err.count("\n") == 1
    out, err = say("experience", "add", "--session-file", stream(f1), "--trace")
    first = doubles.lines(stream(f1))[0]
    assert err == "" and f"  d1        {root_id('d1', first['text'])}\n" in out
    say("experience", "close")
    out, err = say("task", "--set", questions(f1))
    assert err == "" and "answers:\n" in out and "F1-q2" in out
    with pytest.raises(json.JSONDecodeError):
        json.loads(out)
    say("session", "stop")


def test_the_exit_code_tells_the_kind_of_failure():
    """모든 오류 코드가 거부(2), 어긋난 기록(3), 오류(1) 가운데 하나다."""
    told = {code: output.exit_code(ContractError(code, "x")) for code in errors.ERROR_CODES}
    assert output.exit_code(None) == 0 and set(told.values()) == {1, 2, 3}
    assert {code for code, value in told.items() if value == 3} == {errors.LEDGER_MISMATCH}
    assert {code for code, value in told.items() if value == 1} >= {
        errors.INTERNAL, errors.BUDGET_EXCEEDED, errors.STATE_MUTATED,
    }  # fmt: skip


# --- (8) 사용자 여정: 실제 명령과 무작위 초기화 소형 모델 -----------------------------------------------------


class Bench:
    """코드가 깨끗한 사본과 **무작위 초기화 소형 모델**. 답의 품질과 phase 종료의 근거가 아니다."""

    def __init__(self, folder: Path):
        self.code, self.model = clean_tree.make(folder / "code"), folder / "model"
        self.mark = f"fcl-test-{uuid.uuid4().hex}"
        made = clean_tree.run(self.code, "python", "-m", "tests.p0.tiny_model", "--out", self.model,
                              "--seed", 0)  # fmt: skip
        assert made.returncode == 0, made.stderr

    def fcl(self, *argv, **environ) -> subprocess.CompletedProcess:
        """사본의 코드로 도는 실제 `.venv/bin/fcl` 프로세스 하나."""
        given = with_mark({**clean_tree.environ(self.code), **environ}, self.mark)
        return clean_tree.run(self.code, "fcl", *argv, env=given)

    def ok(self, *argv, **environ) -> dict:
        done = self.fcl(*argv, "--json", **environ)
        assert (done.returncode, done.stderr) == (0, ""), done
        return json.loads(done.stdout)

    def close(self) -> None:
        for pid in marked(self.mark):
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)


@pytest.fixture(scope="session")
def bench(tmp_path_factory):
    found = Bench(tmp_path_factory.mktemp("bench"))
    yield found
    found.close()


@dataclasses.dataclass(frozen=True)
class Step:
    name: str
    argv: tuple[str, ...]
    refused: str | None = None  # 이 코드로 거부되어야 하는 명령


def opening(bench: Bench, place: Path, name: str, *extra) -> tuple[str, ...]:
    """`session start`의 인자. 상태 폴더와 run 폴더의 이름이 `name`이다."""
    given = ("session", "start", "--group", "transformer", "--base", TINY, "--state",
             place / "state" / name, "--model-dir", bench.model, *PLACE, "--runs-dir",
             place / "runs", "--run-id", name, *extra)  # fmt: skip
    return tuple(map(str, given))


def journey(bench: Bench, place: Path, folder: Path) -> list[Step]:
    """UJ0 ①~⑦의 명령. FIFO의 길과 `fcl script`의 길이 같은 목록을 돈다.

    root ID는 `experience add`가 보인 것과 같은 계약의 함수로 미리 만든다.
    """
    steps = []

    def step(name, *argv, refused=None):
        steps.append(Step(name, tuple(map(str, argv)), refused))

    def on(run_id, name, *argv, refused=None):
        step(f"{run_id} {name}", *argv, "--state", place / "state" / run_id, refused=refused)

    ask, add = ("task", "--set", questions(folder)), ("experience", "add", "--session-file", stream(folder))
    close, status = ("experience", "close"), ("session", "status")
    report = ("report", "--oracle-dir", folder / "oracle")
    first = doubles.lines(stream(folder))[0]
    data = ("--world-dir", folder, "--rendering", "doc")

    step("check", "models", "check", "--base", TINY, "--model-dir", bench.model, *PLACE)  # ①
    step("r1 start", *opening(bench, place, "r1", "--arm", "ctx-full", *data, "--volume", "in,near"))
    on("r1", "early task", *ask, refused=errors.FEED_NOT_CLOSED)  # ③
    on("r1", "add in", *add)  # ②
    on("r1", "close in", *close)
    on("r1", "task in", *ask)
    on("r1", "interim report", *report)  # ④
    on("r1", "status", *status)
    on("r1", "add near", *add)
    on("r1", "close near", *close)
    on("r1", "task near", *ask)
    on("r1", "status near", *status)
    on("r1", "save", "save")  # ⑥
    on("r1", "suspend", "session", "stop")
    step("r1 resume", "session", "resume", "--state", place / "state/r1", "--run", place / "runs/r1",
         "--model-dir", bench.model, "--base", TINY, "--on-stop", "close")  # fmt: skip
    on("r1", "status again", *status)
    on("r1", "close again", *close)
    on("r1", "task again", *ask)
    on("r1", "retract", "source", "retract", "--root", root_id(first["piece_id"], first["text"]))  # ⑦
    on("r1", "close retracted", *close)
    on("r1", "task retracted", *ask)
    on("r1", "diff", "diff")
    on("r1", "ledger", "ledger", "show")
    on("r1", "stop", "session", "stop")
    on("r1", "report", *report)
    step("r2 start", *opening(bench, place, "r2", "--arm", "base", *data, "--volume", "near",
                              "--on-stop", "close"))  # ⑤ # fmt: skip
    on("r2", "add near", *add)
    on("r2", "close near", *close)
    on("r2", "task near", *ask)
    on("r2", "stop", "session", "stop")
    on("r2", "report", *report)
    return steps


def check_journey(found: dict[str, dict], bench: Bench, place: Path, folder: Path) -> None:
    """`found`는 명령의 이름 → 결과 레코드(거부된 명령은 오류 코드)."""
    r1, r2 = place / "runs/r1", place / "runs/r2"
    sealed = {run: records.read_manifest(run) for run in (r1, r2)}
    # ① 모델과 세션의 정체
    weights = sha256((bench.model / "model.safetensors").read_bytes()).hexdigest()
    checked = found["check"]
    assert checked["model"]["files"]["model.safetensors"] == weights
    assert checked["model"]["revision"] == "0" * 40 and set(checked["abilities"]) >= {"generate", "loglik"}
    assert (checked["served_w"], checked["model_max_context"]) == (2048, 8192)
    assert commands.RANDOM_INIT_NOTE in checked["notes"]
    for run, name in ((r1, "r1 start"), (r2, "r2 start")):
        assert found[name]["arm_manifest_sha256"] == sealed[run]["execution"]["arm_manifest_sha256"]
        assert re.fullmatch("[0-9a-f]{64}", found[name]["state_digest"])
        assert sealed[run]["model"]["files"]["model.safetensors"] == weights
    # ② 조각마다의 root ID
    pieces = doubles.lines(stream(folder))
    for name, given in (("r1 add in", pieces[:1]), ("r1 add near", pieces[1:2]), ("r2 add near", pieces[:2])):
        assert [(row["piece_id"], row["root_id"]) for row in found[name]["pieces"]] == [
            (piece["piece_id"], root_id(piece["piece_id"], piece["text"])) for piece in given
        ]  # fmt: skip
    # ③ 투입을 닫기 전의 거부와 닫은 뒤의 답
    assert found["r1 early task"] == errors.FEED_NOT_CLOSED
    for name, cell in (("r1 task in", "in"), ("r1 task near", "near"), ("r2 task near", "near")):
        assert found[name]["cell"] == cell
        assert [answer["item_id"] for answer in found[name]["answers"]] == ASKED[cell]
    # ④ 별도 프로세스의 채점: 닫지 않은 run은 중간 보고, 닫은 run은 보고서
    interim = found["r1 interim report"]
    assert (interim["interim"], interim["ledger_match"], interim["run_state"]) == (
        True, None, "UNFINISHED",
    )  # fmt: skip
    assert {row["cell"] for row in interim["scores"]} == {"in"}
    for run, name, cells in ((r1, "r1 report", {"in", "near"}), (r2, "r2 report", {"near"})):
        assert (found[name]["interim"], found[name]["ledger_match"]) == (False, True)
        assert (found[name]["status"], found[name]["grade"]) == ("NOT RUN", 0)
        assert found[name]["invalid_reasons"] == [] and found[name]["run_state"] == "OK"
        assert {row["cell"] for row in found[name]["scores"]} == cells
        text = (place / f"runs/{run.name}.report/report.md").read_text()
        assert "무작위 초기화 모델, 근거 아님" in text
        assert records.read_done(run)["status"] == "OK"
    # ⑤ arm과 칸을 바꾼 run
    for run, arm, cells in ((r1, "ctx-full", ["in", "near"]), (r2, "base", ["near"])):
        assert (sealed[run]["execution"]["arm"], sealed[run]["data"]["tiers"]) == (arm, cells)
    # ⑥ 저장하고 끝낸 뒤 다른 프로세스에서 다시 물은 답
    assert found["r1 status"]["pid"] == found["r1 status near"]["pid"]
    assert found["r1 status again"]["pid"] not in (None, found["r1 status"]["pid"])
    assert found["r1 suspend"]["run_state"] == "SUSPENDED" and "done" not in found["r1 suspend"]
    assert found["r1 status again"]["state_digest"] == found["r1 save"]["state_digest"]
    near = [row for row in answers_of(r1, "predictions") if row["tier"] == "near"]
    again = answers_of(r1, "reasks")
    assert again[: len(near)] == near and [row["item_id"] for row in near] == ASKED["near"]
    assert all(row["raw_text"] for row in near)
    # ⑦ 철회한 뒤의 같은 문항. state가 다르고, 철회한 조각만큼 입력이 짧다
    assert [row["item_id"] for row in again[len(near) :]] == ASKED["near"]
    asked = [row["state_digest"] for row in doubles.lines(r1 / "outputs/reasks.jsonl")]
    assert set(asked[:4]) == {found["r1 save"]["state_digest"]}
    assert len(set(asked[4:])) == 1 and asked[4] != asked[0]
    before, after = [max(call["tokens_in_logical"] for call in calls) for calls in (
        task_calls(place, "r1")[-2], task_calls(place, "r1")[-1])]  # fmt: skip
    assert after < before
    assert found["r1 stop"]["done"] == found["r2 stop"]["done"] == {"status": "OK", "reason": None}


def task_calls(place: Path, run_id: str) -> list[list[dict]]:
    """과제 구간마다의 call 행."""
    found: dict[tuple, list] = {}
    for row in doubles.calls(doubles.metrics(place, run_id)):
        if row["segment"] == "task":
            found.setdefault((row["clock_id"], row["segment_seq"]), []).append(row)
    return list(found.values())


def test_the_user_journey_with_a_random_init_tiny_model(bench, f1, tmp_path):
    """UJ0 ①~⑦을 명령마다 다른 `.venv/bin/fcl` 프로세스로 돈다. 모델은 무작위 초기화 소형 모델이다."""
    found = {}
    for step in journey(bench, tmp_path, f1):
        done = bench.fcl(*step.argv, "--json")
        if step.refused is not None:
            assert (done.returncode, done.stdout) == (2, ""), (step, done.stderr)
            found[step.name] = done.stderr.split(": ")[1]
            continue
        assert (done.returncode, done.stderr) == (0, ""), (step, done.stderr)
        found[step.name] = json.loads(done.stdout)
        if step.name == "r1 status":
            assert len(marked(bench.mark)) == 2  # 지킴이와 runtime
    check_journey(found, bench, tmp_path, f1)
    assert marked(bench.mark) == []
    for run_id in ("r1", "r2"):
        assert sorted(os.listdir(tmp_path / f"state/{run_id}.cli")) == [
            "lock", "runtime.log", "session.json",
        ]  # fmt: skip


def one_cell(bench: Bench, place: Path, name: str, world: Path, *extra) -> tuple:
    """첫 칸의 조각을 넣고 닫은 세션. 문항은 아직 묻지 않았다. 그 세션의 `--state`를 돌려준다."""
    data = ("--world-dir", world, "--rendering", "doc", "--volume", "in")
    state = ("--state", place / "state" / name)
    bench.ok(*opening(bench, place, name, "--arm", "ctx-full", *data, *extra))
    bench.ok("experience", "add", "--session-file", stream(world), *state)
    bench.ok("experience", "close", *state)
    return state


def test_a_refused_report_leaves_the_world_and_the_scores(bench, f1, tmp_path):
    """보고서가 세계 폴더에 생기면 다음 보고가 정상 run의 채점 파일을 INVALID로 덮었다."""
    world, run = Path(shutil.copytree(f1, tmp_path / "world")), tmp_path / "runs/r1"
    state = one_cell(bench, tmp_path, "r1", world, "--on-stop", "close")
    bench.ok("task", "--set", questions(world), *state)
    assert bench.ok("session", "stop", *state)["run_state"] == "OK"

    report = ("report", "--oracle-dir", world / "oracle", "--run", run, "--out-dir")
    bench.ok(*report, tmp_path / "new/folder")
    names = ("result.json", "score_meta.json")
    kept, before = [(run / name).read_bytes() for name in names], doubles.tree(world)
    done = bench.fcl(*report, world)
    assert (done.returncode, done.stdout) == (2, "") and "outside the world folder" in done.stderr
    assert doubles.tree(world) == before and files.validate_world_dir(world) == []
    bench.ok("session", "stop", *one_cell(bench, tmp_path, "r2", world))  # 그 세계로 새 세션이 열린다
    assert bench.ok(*report, tmp_path / "new/folder")["invalid_reasons"] == []
    assert [(run / name).read_bytes() for name in names] == kept


def test_a_report_that_fails_leaves_no_folder(bench, f1, tmp_path):
    out, run = tmp_path / "new/deep/report", tmp_path / "runs/r1"
    report = ("report", "--oracle-dir", f1 / "oracle")

    def fails(*argv, says):
        done = bench.fcl(*argv)
        assert done.returncode != 0 and done.stdout == "" and says in done.stderr, done
        assert not (tmp_path / "new").exists() and not (tmp_path / "runs/r1.report").exists()

    # (가) 아직 다 물은 칸이 없다. 다 물으면 없던 폴더에 중간 보고가 나온다
    state = one_cell(bench, tmp_path, "r1", f1, "--on-stop", "close")
    fails(*report, *state, "--out-dir", out, says="no tier to score")
    fails(*report, *state, says="no tier to score")
    bench.ok("task", "--set", questions(f1), *state)
    assert bench.ok(*report, *state, "--out-dir", out)["interim"] is True
    assert sorted(os.listdir(out)) == ["interim.json", "interim.score_meta.json"]
    shutil.rmtree(tmp_path / "new")
    bench.ok("session", "stop", *state)
    # (다) 계약을 어긴 세계
    broken = Path(shutil.copytree(f1, tmp_path / "broken"))
    (broken / "learner/stream.obs.jsonl").unlink()
    fails("report", "--oracle-dir", broken / "oracle", "--run", run, "--out-dir", out,
          says="breaks the contract")  # fmt: skip
    # (나) 읽기 방식이 적히지 않은 run
    manifest = json.loads((run / "manifest.json").read_bytes())
    del manifest["execution"]["readout_mode"]
    (run / "manifest.json").unlink()
    (run / "manifest.json").write_text(json.dumps(manifest))
    fails(*report, "--run", run, "--out-dir", out, says="no readout mode")
    assert not (run / "result.json").exists()


@pytest.mark.parametrize("mode", ["gen", "choice-gen", "choice-pmi"])
def test_the_readout_modes_with_a_random_init_tiny_model(bench, f1, tmp_path, mode):
    """방식은 세션을 열 때 정해진다. 모델은 무작위 초기화 소형 모델이다."""
    data = ("--world-dir", f1, "--rendering", "doc", "--volume", "in", "--on-stop", "close")
    bench.ok(*opening(bench, tmp_path, "r1", "--arm", "ctx-full", "--mode", mode, *data))
    assert records.read_manifest(tmp_path / "runs/r1")["execution"]["readout_mode"] == mode
    state = ("--state", tmp_path / "state/r1")
    bench.ok("experience", "add", "--session-file", stream(f1), *state)
    bench.ok("experience", "close", *state)
    other = "gen" if mode != "gen" else "choice-gen"
    with transport.FifoLink().attach(tmp_path / "state/r1") as channel:
        options = {} if other == "gen" else {"options": ["a", "b", "c", "d", "not stated"]}
        asked = {"item_id": "F1-q2", "question": "What?", "mode": other, **options}
        assert channel.ask("ask", asked).error.code == errors.BAD_REQUEST
    kind = "gen" if mode == "gen" else "choice"
    answers = bench.ok("task", "--set", questions(f1, kind), *state)["answers"]
    assert [answer["item_id"] for answer in answers] == ["F1-q2"]
    bench.ok("session", "stop", *state)
    (calls,) = task_calls(tmp_path, "r1")
    (answer,) = answers_of(tmp_path / "runs/r1", "predictions")
    if mode == "choice-pmi":  # 선택지 다섯마다 조건부와 사전 확률 한 번씩이고 다시 묻지 않는다
        assert [call["call_kind"] for call in calls] == ["loglik"] * 10
        assert answer["retry_texts"] == [] and len(answer["logprobs_by_option"]) == 5
    else:
        assert {call["call_kind"] for call in calls} == {"generate"} and len(calls) <= 2
        assert answer["logprobs_by_option"] is None
    report = bench.ok("report", "--oracle-dir", f1 / "oracle", *state)
    assert (report["ledger_match"], report["run_state"]) == (True, "OK")
    assert scoring.read_result(tmp_path / "runs/r1/result.json")["mode"] == mode
    assert marked(bench.mark) == []


def test_what_is_left_out_of_a_start_is_the_default_of_the_runtime(bench, tmp_path):
    """장치, dtype, W를 생략하면 runtime이 알린 값을 쓴다. 모델은 무작위 초기화 소형 모델이다."""
    argv = [word for word in opening(bench, tmp_path, "r1", "--arm", "base") if word not in PLACE]
    opened = bench.ok(*argv)
    assert opened["notes"][0] == commands.RANDOM_INIT_NOTE
    execution = records.read_manifest(tmp_path / "runs/r1")["execution"]
    assert (execution["device"], execution["harness"]["served_context_w"]) == ("cpu", 8192)
    bench.ok("session", "stop", "--state", tmp_path / "state/r1")
    assert marked(bench.mark) == []


@pytest.mark.parametrize("use_environment", [False, True])
def test_a_compact_report_passes_the_tokenizer_to_score_and_report(cli, f1, monkeypatch, use_environment):
    found = cli()
    found.start(
        "--world-dir", f1, "--rendering", "doc", "--volume", "in", "--on-stop", "close",
        arm="ctx-compact",
    )
    found.on("session", "stop", code=3)
    tokenizer = found.root / "tokenizer.json"
    if use_environment:
        found.environ["FCL_EVAL_TOKENIZER"] = str(tokenizer)
        option = ()
    else:
        option = ("--tokenizer", tokenizer)
    calls = []

    def evaluate(arguments, context):
        calls.append(tuple(map(os.fspath, arguments)))
        return scoring.EXIT_SCORED

    monkeypatch.setattr(commands, "_evaluate", evaluate)
    monkeypatch.setattr(
        scoring,
        "read_result",
        lambda path: {
            "status": "NOT RUN", "grade": 0, "ledger_match": False,
            "invalid_reasons": [], "tiers": {},
        },
    )
    found.on("report", "--oracle-dir", f1 / "oracle", *option)
    assert len(calls) == 2
    for args in calls:
        assert "--tokenizer" in args and args[args.index("--tokenizer") + 1] == str(tokenizer)
    assert "--oracle-dir" in calls[1] and str(f1 / "oracle") in calls[1]

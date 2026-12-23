"""공용 인자 parser와, 그것을 쓰는 fcl/runtime/의 명령: 줄여 쓴 인자와 되풀이된 인자의 거부.

원격 명령은 인자만 해석하고 실행하지 않는다(`Recorder`). 네트워크와 실제 SSH는 쓰지 않는다.
"""

from __future__ import annotations

import argparse
import ast
import os
import shlex
import subprocess
import sys
from pathlib import Path

import huggingface_hub
import pytest

import fcl
from fcl.runtime import facts
from fcl.runtime.args import StrictParser
from fcl.runtime.remote import cli as remote_cli
from fcl.runtime.remote import codecheck as remote_codecheck
from fcl.runtime.remote import job as remote_job
from fcl.runtime.remote import models as remote_models
from tests.p0.test_env import Recorder, _connection_args

SPEC = "example-org/example-model@" + "c" * 40


def _exit_code(call, *args, **kwargs):
    try:
        return call(*args, **kwargs)
    except SystemExit as stopped:
        return stopped.code


# --- parser ----------------------------------------------------------------------


def _parser(**kwargs):
    parser = StrictParser(prog="x", **kwargs)
    parser.add_argument("-n", "--name")
    parser.add_argument("--level", type=int, default=3)
    parser.add_argument("--fast", action="store_true")
    parser.add_argument("--words", nargs="*")
    parser.add_argument("--item", action="append", default=[])
    parser.add_argument("--more", action="extend", nargs="+", default=[])
    parser.add_argument("--up", action="count", default=0)
    return parser


def _refused(parser, argv, capsys):
    with pytest.raises(SystemExit) as stopped:
        parser.parse_args(argv)
    assert stopped.value.code == 2
    return capsys.readouterr().err


@pytest.mark.parametrize(
    "argv, option",
    [
        (["--name", "first", "--name", "second"], "--name"),
        (["--name=first", "--name", "second"], "--name"),
        (["--name", "same", "--name=same"], "--name"),
        (["-n", "first", "--name", "second"], "--name"),
        (["--level", "1", "--fast", "--level", "3"], "--level"),
        (["--fast", "--fast"], "--fast"),
        (["--words", "a", "--words", "b"], "--words"),
    ],
)
def test_an_option_that_takes_one_value_cannot_be_given_twice(capsys, argv, option):
    error = _refused(_parser(), argv, capsys)
    assert option in error and "more than once" in error
    assert "first" not in error and "second" not in error


@pytest.mark.parametrize("argv", [["--nam", "a"], ["--nam=a"], ["--fas"], ["--it", "a"]])
@pytest.mark.parametrize("kwargs", [{}, {"allow_abbrev": True}], ids=["default", "asked-for"])
def test_a_shortened_option_is_refused(capsys, argv, kwargs):
    assert "unrecognized arguments" in _refused(_parser(**kwargs), argv, capsys)


def test_options_made_for_repetition_can_be_repeated():
    argv = ["--item", "a", "--item=a", "--more", "b", "c", "--more", "d", "--up", "--up"]
    options = _parser().parse_args(argv)
    assert (options.item, options.more, options.up) == (["a", "a"], ["b", "c", "d"], 2)


def test_defaults_and_a_second_use_of_the_same_parser():
    parser = _parser()
    for _ in range(2):  # 앞의 해석에서 나온 인자를 기억하지 않는다
        options = parser.parse_args(["--name", "a"])
        assert (options.name, options.level, options.fast, options.words) == ("a", 3, False, None)


def test_the_rules_hold_in_subcommands_and_for_shared_options(capsys):
    # argparse의 부분 명령 parser는 `allow_abbrev`를 이어받지 않는다.
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--host-name")
    parser = StrictParser(prog="x")
    sub = parser.add_subparsers(dest="command").add_parser("go", parents=[shared])
    sub.add_argument("--target")
    assert "unrecognized" in _refused(parser, ["go", "--targ", "a"], capsys)
    assert "unrecognized" in _refused(parser, ["go", "--host", "a"], capsys)
    for option in ("--target", "--host-name"):
        error = _refused(parser, ["go", option, "a", option, "b"], capsys)
        assert "more than once" in error
    options = parser.parse_args(["go", "--target", "a", "--host-name", "b"])
    assert (options.command, options.target, options.host_name) == ("go", "a", "b")


# --- fcl/runtime/의 명령 -------------------------------------------------------------


def _remote(command, *own, rest=()):
    def arguments(tmp_path):
        return [command, *_connection_args(tmp_path)], [part.format(tmp=tmp_path) for part in own]

    def call(argv, recorder):
        return remote_cli.main([*argv, *rest], environ={}, runner=recorder)

    return arguments, call


def _local(main, *own, rest=(), before=()):
    def arguments(tmp_path):
        return list(before), [part.format(tmp=tmp_path) for part in own]

    return arguments, lambda argv, recorder: main([*argv, *rest])


CONNECTION = {"--host": "host.example.invalid", "--port": "2222", "--user": "runner",
              "--key-file": "k", "--known-hosts": "h", "--remote-dir": "work"}
# 명령 → ((앞의 인자, 자기 인자)와 부르는 법, 값 하나짜리 인자, 여러 번 주는 인자, 값 없는 인자)
COMMANDS = {
    "remote inspect": (_remote("inspect"), CONNECTION, {}, ["--accept-new-host-key"]),
    "remote bootstrap": (
        _remote("bootstrap", "--variant", "cpu", "--repo", "{tmp}"),
        {**CONNECTION, "--variant": "cpu", "--repo": ".", "--uv-version": "0.10.2",
         "--results-dir": "out"},
        {"--model": SPEC, "--model-file-pattern": "*.json"}, ["--accept-new-host-key"]),
    "remote run": (
        _remote("run", "--run-id", "r1", rest=["--", "true"]),
        {**CONNECTION, "--run-id": "r1"}, {"--expect": "a"}, ["--accept-new-host-key"]),
    "remote status": (
        _remote("status", "--run-id", "r1"),
        {**CONNECTION, "--run-id": "r1", "--tail": "5"}, {}, ["--accept-new-host-key"]),
    "remote fetch": (
        _remote("fetch", "--run-id", "r1", "--results-dir", "{tmp}/back"),
        {**CONNECTION, "--run-id": "r1", "--results-dir": "out"}, {}, ["--accept-new-host-key"]),
    "job run": (
        _local(remote_job.main, "--run-dir", "{tmp}/r1", "--run-id", "r1",
               before=["run"], rest=["--", "true"]),
        {"--run-dir": "r1", "--run-id": "r1", "--grace-seconds": "1", "--linger-seconds": "1"},
        {"--expect": "a"}, []),
    "job status": (
        _local(remote_job.main, "--run-dir", "{tmp}/r1", before=["status"]),
        {"--run-dir": "r1", "--tail": "5"}, {}, []),
    "codecheck": (
        _local(remote_codecheck.main, "--code-dir", "{tmp}"),
        {"--code-dir": ".", "--marker": "ready.json"}, {}, []),
    "models": (
        _local(remote_models.main, "--out-dir", "{tmp}", "--model", SPEC),
        {"--out-dir": "."}, {"--model": SPEC, "--pattern": "*.json"}, []),
    "facts": (_local(facts.main, "--out", "{tmp}/env.json"), {"--out": "env.json"}, {},
              ["--require-cuda"]),
}


@pytest.fixture(autouse=True)
def nothing_is_downloaded_or_written_elsewhere(tmp_path, monkeypatch):
    def refuse(**kwargs):
        raise RuntimeError("no download in tests")

    monkeypatch.setattr(huggingface_hub, "snapshot_download", refuse)
    monkeypatch.chdir(tmp_path)  # 상대 경로로 준 출력이 저장소에 생기지 않는다


def _call(name, tmp_path, *extra):
    """명령의 온전한 인자 뒤(`--`의 앞)에 `extra`를 더해 부른다."""
    (arguments, call), *_ = COMMANDS[name]
    before, own = arguments(tmp_path)
    recorder = Recorder()
    return _exit_code(call, [*before, *own, *extra], recorder), recorder


def _cases(kind):
    cases = []
    for name, (_, single, repeated, switches) in COMMANDS.items():
        options = {
            "single": list(single.items()),
            "repeated": list(repeated.items()),
            "switch": [(switch, None) for switch in switches],
        }[kind]
        for option, value in options:
            cases.append(pytest.param(name, option, value, id=f"{name}{option}"))
    return cases


@pytest.mark.parametrize("name", COMMANDS)
def test_the_whole_arguments_are_accepted(tmp_path, name):
    # 아래의 거부가 다른 까닭이 아님을 보인다. 할 일이 없어 실패하는 것은 종료 코드 1이다.
    code, _ = _call(name, tmp_path)
    if name == "job run":  # run 폴더가 없어 인자와 상관없이 2다. 명령은 뜨지 않는다.
        (tmp_path / "r1").mkdir()
        code, _ = _call(name, tmp_path)
    assert code in (0, 1)


@pytest.mark.parametrize("name, option, value", _cases("single"))
@pytest.mark.parametrize("form", ["two-words", "equals"])
def test_a_repeated_option_exits_2(tmp_path, capsys, name, option, value, form):
    once = [option, value] if form == "two-words" else [f"{option}={value}"]
    code, recorder = _call(name, tmp_path, *once, option, value)
    error = capsys.readouterr().err
    assert code == 2 and recorder.calls == []
    assert f"argument {option}: given more than once" in error


@pytest.mark.parametrize("name, option, value", _cases("switch"))
def test_a_repeated_switch_exits_2(tmp_path, capsys, name, option, value):
    code, recorder = _call(name, tmp_path, option, option)
    assert code == 2 and recorder.calls == []
    assert f"argument {option}: given more than once" in capsys.readouterr().err


@pytest.mark.parametrize(
    "name, option, value", [*_cases("single"), *_cases("repeated"), *_cases("switch")]
)
def test_a_shortened_option_exits_2(tmp_path, capsys, name, option, value):
    short = option[:-1]
    code, recorder = _call(name, tmp_path, *([short] if value is None else [f"{short}={value}"]))
    assert code == 2 and recorder.calls == []
    assert f"unrecognized arguments: {short}" in capsys.readouterr().err


@pytest.mark.parametrize("name, option, value", _cases("repeated"))
def test_an_option_for_many_values_can_be_repeated(tmp_path, name, option, value):
    if name == "job run":
        (tmp_path / "r1").mkdir()
    code, _ = _call(name, tmp_path, option, value, f"{option}={value}")
    assert code in (0, 1)


def test_every_parser_of_the_runtime_is_the_strict_one():
    folder = Path(fcl.__file__).parent / "runtime"
    plain, strict = [], set()
    for path in sorted(folder.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                called = getattr(node.func, "attr", getattr(node.func, "id", None))
                if called == "ArgumentParser":
                    plain.append(path.name)
                elif called == "StrictParser":
                    strict.add(path.relative_to(folder).as_posix())
    assert plain == []
    assert strict >= {"facts.py", "remote/cli.py", "remote/codecheck.py", "remote/job.py",
                      "remote/models.py"}


# --- 그대로 넘기는 명령 -------------------------------------------------------------

COMMAND = ["python", "x.py", "--run-id", "a", "--run-id", "b", "--exp", "c", "--hos=d",
           "--expect", "e", "--expect", "e", "--", "--tai", "1", "two words"]


def test_the_command_of_a_run_is_passed_as_it_is(tmp_path, capsys):
    recorder = Recorder(stdout="4242 1\n")
    argv = ["run", *_connection_args(tmp_path), "--run-id", "r1", "--expect", "out", "--",
            *COMMAND]
    assert remote_cli.main(argv, environ={}, runner=recorder) == 0
    (call,) = recorder.calls
    wrapper = call[-1][call[-1].index("fcl.runtime.remote.job run"):]
    assert f"--run-id r1 --expect=out -- {shlex.join(COMMAND)} \\\n" in wrapper


@pytest.mark.parametrize("word", ["--expec=a b", "--host-nam=x y", "-x"])
def test_an_unknown_option_is_not_taken_for_the_command_of_a_run(tmp_path, capsys, word):
    # argparse는 빈칸이 든 모르는 인자를 위치 인자로 읽는다. 그러면 줄여 쓴 인자가 명령이 된다.
    recorder = Recorder(stdout="4242 1\n")
    argv = ["run", *_connection_args(tmp_path), "--run-id", "r1", word, "--", "true"]
    assert _exit_code(remote_cli.main, argv, environ={}, runner=recorder) == 2
    assert recorder.calls == [] and "unrecognized arguments" in capsys.readouterr().err


def test_the_module_commands_exit_2_as_a_process(tmp_path):
    # 원격 script가 부르는 꼴 그대로 띄워 종료 코드를 본다.
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    root = str(Path(fcl.__file__).parents[1])
    for module, argv in (
        ("fcl.runtime.facts", ["--out", "a", "--out", "b"]),
        ("fcl.runtime.remote.codecheck", ["--code-dir", ".", "--marke", "x"]),
        ("fcl.runtime.remote.job", ["status", "--run-dir", "r1", "--tail", "1", "--tail", "2"]),
        ("fcl.runtime.remote", ["status", "--run-id", "r1", "--run-id", "r2"]),
    ):
        result = subprocess.run(
            [sys.executable, "-m", module, *argv], cwd=tmp_path, capture_output=True, text=True,
            timeout=60, check=False, env={**env, "PYTHONPATH": root},
        )
        assert result.returncode == 2, (module, result.stderr)
    assert list(tmp_path.iterdir()) == []

"""`fcl script`의 시험: 한 프로세스가 명령을 차례로 돌고, runtime은 그 자식이며, 끝나면 아무것도 남지 않는다.

여정(UJ0 ①~⑦)은 `test_cli_journey`의 명령 목록과 검사를 그대로 쓴다. 실제 `.venv/bin/fcl`과 **무작위
초기화 소형 모델**이고, 답의 품질과 phase 종료의 근거가 아니다. 나머지 시험의 runtime은 군과 backend가
대역인 자식 프로세스다.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import signal
import subprocess
import sys
import time
from hashlib import sha256
from pathlib import Path

import pytest

from fcl.cli import main, output, script, transport
from fcl.contracts import errors, files
from fcl.contracts.registry import Command
from fcl.runtime import manifest as records
from tests.p0 import clean_tree, runtime_doubles as doubles
from tests.p0.test_cli_journey import (  # fixture도 함께 가져온다
    PLACE, TINY, Cli, bench, check_journey, cli, detour, entries, f1, journey, marked, opened_under,
    opening, questions, sealed_world, starting, stream, turning, wait_until,
    watch_opens, worlds,
)  # fmt: skip

__all__ = ["bench", "cli", "f1", "worlds"]


def write(path: Path, *commands) -> Path:
    path.write_text("".join(json.dumps(command) + "\n" for command in commands))
    return path


def argv(*words) -> list[str]:
    return list(map(str, words))


def fails(code: str, *words) -> dict:
    return {"argv": argv(*words), "expect_error": code}


def outside(words) -> int:
    print("outside", *words)
    return int(words[0]) if words else 0


COMMANDS = {"fcl": {"schema": Command(f"{__name__}:outside", "명령 하나를 더한다")}}


class Script:
    """이 프로세스에서 도는 `fcl script`와 대역 runtime."""

    def __init__(self, cli):
        self.cli: Cli = cli()
        self.root = self.cli.root
        self.err = ""

    def run(self, *commands, code=0) -> list[dict]:
        """줄마다의 결과."""
        path, out, err = write(self.root / "commands.jsonl", *commands), io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                found = script.main(["--file", str(path)], environ=self.cli.environ,
                                    commands=COMMANDS, link=self.cli.link)  # fmt: skip
            except errors.ContractError as error:
                found = output.exit_code(error)
                self.err = error.message
        assert found == code, (out.getvalue(), err.getvalue())
        self.err += err.getvalue()
        assert marked(self.cli.mark) == [] and self.cli.link.states == ()
        return [json.loads(line) for line in out.getvalue().splitlines()]

    def start(self, *extra, **names) -> list[str]:
        return argv(*starting(self.cli, *PLACE, *extra, **names))

    def on(self, *words) -> list[str]:
        return argv(*words, "--state", self.cli.state())


@pytest.fixture
def scripted(cli):
    return Script(cli)


def world_of(f1) -> tuple:
    return ("--world-dir", f1, "--rendering", "doc", "--volume", "in")


# --- 줄과 결과 ----------------------------------------------------------------------------------------


def test_one_process_runs_the_lines_in_order(scripted, f1):
    s = scripted
    found = s.run(
        s.start(*world_of(f1), "--on-stop", "close"),
        fails(errors.FEED_NOT_CLOSED, *s.on("task", "--set", questions(f1))),
        s.on("experience", "add", "--session-file", stream(f1)),
        s.on("experience", "close"),
        s.on("session", "status"),
        s.on("task", "--set", questions(f1)),
        s.on("session", "status"),
        s.on("session", "stop"),
    )
    assert [record["line"] for record in found] == list(range(1, 9))
    assert [record["command"] for record in found] == [
        "session start", "task", "experience add", "experience close", "session status", "task",
        "session status", "session stop",
    ]  # fmt: skip
    assert [record["ok"] for record in found] == [True, False, *[True] * 6]
    assert found[1] == {
        "line": 2, "command": "task", "ok": False, "exit_code": 2, "expected": True,
        "error": {"code": "FEED_NOT_CLOSED", "message": found[1]["error"]["message"]},
    }  # fmt: skip
    assert found[4]["result"]["pid"] == found[6]["result"]["pid"] != os.getpid()
    assert found[4]["result"]["keeper_pid"] is None
    assert found[7]["result"]["done"] == {"status": "OK", "reason": None}
    assert sorted(os.listdir(transport.comm_dir(s.cli.state()))) == ["lock", "session.json"]
    assert s.err == ""


def test_a_failed_line_stops_the_script_and_closes_the_runtime(scripted, f1):
    s = scripted
    found = s.run(
        s.start(*world_of(f1)),
        s.on("task", "--set", questions(f1)),
        s.on("experience", "close"),
        code=2,
    )
    assert [(record["line"], record["ok"]) for record in found] == [(1, True), (2, False), (None, True)]
    assert found[1]["error"]["code"] == errors.FEED_NOT_CLOSED and "expected" not in found[1]
    assert found[2]["command"] == "session stop"
    assert found[2]["result"]["run_state"] == "SUSPENDED"
    assert "line 2: FEED_NOT_CLOSED" in s.err


@pytest.mark.parametrize(("expected", "command", "code", "told"), [
    (errors.BUDGET_EXCEEDED, ("experience", "add"), 2, "got BAD_REQUEST"),
    (errors.FEED_NOT_CLOSED, ("session", "status"), 1, "got no error"),
])  # fmt: skip
def test_an_expected_failure_that_does_not_come_is_a_failure(scripted, expected, command, code, told):
    s = scripted
    found = s.run(s.start(), fails(expected, *s.on(*command)), s.on("experience", "close"), code=code)
    assert [record["line"] for record in found] == [1, 2, None]
    assert found[1]["expected"] is False and told in s.err


def test_a_session_left_open_is_stopped_at_the_end(scripted, f1):
    s = scripted
    found = s.run(s.start(*world_of(f1)))
    assert [record["line"] for record in found] == [1, None]
    assert found[1]["result"]["run_state"] == "SUSPENDED"
    # 투입을 마치지 않은 run을 닫으면 INVALID다. 마지막에 닫은 것의 실패도 script의 실패다
    found = s.run(s.start(*world_of(f1), "--on-stop", "close", name="s2", run_id="r2"), code=3)
    assert found[1]["error"]["code"] == errors.LEDGER_MISMATCH
    assert found[1]["result"]["run_state"] == "INVALID"


def test_two_sessions_at_once_are_both_stopped(scripted):
    s = scripted
    again = fails(errors.BAD_REQUEST, *s.start(run_id="r3"))
    found = s.run(s.start(), s.start(name="s2", run_id="r2"), again)
    assert "a live session is on this state folder" in found[2]["error"]["message"]
    assert [record["result"]["run_id"] for record in found[3:]] == ["r1", "r2"]


def test_a_runtime_that_died_ends_the_script(scripted, monkeypatch):
    s = scripted
    real = transport.PipeLink.attach

    def attach(self, state, **options):
        os.kill(self.pid(state), signal.SIGKILL)
        return real(self, state, **options)

    monkeypatch.setattr(transport.PipeLink, "attach", attach)
    found = s.run(s.start(), s.on("experience", "close"), code=1)
    assert [record["error"]["code"] for record in found[1:]] == [errors.INTERNAL] * 2
    assert found[2]["result"]["run_state"] == "UNFINISHED"


@pytest.mark.parametrize("line", [
    '["session", "stop"', "[]", '["task", 1]', '"task"', '{"argv": ["task"]}',
    '{"argv": ["task"], "expect_error": "NO_SUCH_CODE"}',
    '{"argv": ["task"], "expect_error": "INTERNAL", "shell": "x"}',
])  # fmt: skip
def test_no_line_runs_when_one_is_malformed(scripted, capsys, line):
    path = scripted.root / "commands.jsonl"
    path.write_text(json.dumps(scripted.start()) + "\n" + line + "\n")
    assert main.main(["script", "--file", str(path)], environ=scripted.cli.environ) == 2
    out, err = capsys.readouterr()
    assert out == "" and err.startswith("fcl: BAD_REQUEST: line 2: ")
    assert sorted(os.listdir(scripted.root)) == ["commands.jsonl", "model"]


def test_a_script_without_a_command_or_a_file_is_refused(scripted, capsys):
    path = scripted.root / "commands.jsonl"
    path.write_text("\n\n")
    for given, says in ((path, "no command"), (scripted.root / "none", "cannot be read")):
        assert main.main(["script", "--file", str(given)]) == 2
        out, err = capsys.readouterr()
        assert out == "" and says in err


def test_script_uses_diagnostic_session_arguments_and_tokenizer_report_option(scripted, f1):
    s = scripted
    found = s.run(
        fails(
            errors.BAD_REQUEST,
            *s.start(*world_of(f1), arm="oracle-ctx"),
        ),
        fails(
            errors.BAD_REQUEST,
            "report", "--state", s.cli.state(), "--oracle-dir", f1 / "oracle",
            "--tokenizer", s.root / "tokenizer.json",
        ),
    )
    assert [record["command"] for record in found] == ["session start", "report"]
    assert [record["expected"] for record in found] == [True, True]
    assert s.err == ""


def test_a_script_file_of_a_sealed_world_is_not_opened(scripted, f1, monkeypatch, capsys):
    s = scripted
    hidden = sealed_world(f1, s.root / "sealed")
    outer = write(s.root / "commands.jsonl", ["schema"])
    inner = hidden / "learner/commands.jsonl"  # sealed 세계 안의 link가 밖의 파일을 가리킨다
    inner.symlink_to(outer)
    before, seen = doubles.tree(s.root), watch_opens(monkeypatch)
    for path in (questions(hidden), questions(detour(s.root, hidden)), inner):
        assert main.main(["script", "--file", str(path)], environ=s.cli.environ) == 2
        out, err = capsys.readouterr()
        assert out == "" and err.startswith("fcl: SEAL_INVALID") and err.count("\n") == 1, path
    assert opened_under(seen, hidden) == {os.path.realpath(hidden / files.WORLD_MANIFEST_NAME)}
    assert str(outer) not in seen
    after = doubles.tree(s.root)
    assert {name: after[name] for name in before} == before
    assert set(after) - set(before) == {"deep", "deep/l"}  # 이 시험이 만든 것뿐이다


def test_the_script_file_that_was_checked_is_the_one_that_is_read(scripted, f1, monkeypatch, capsys):
    s = scripted
    hidden, link = sealed_world(f1, s.root / "sealed"), s.root / "lk"
    link.symlink_to(write(s.root / "commands.jsonl", ["schema"]))
    monkeypatch.setattr(script, "refuse_sealed", turning(script.refuse_sealed, link, questions(hidden)))
    seen = watch_opens(monkeypatch)
    assert main.main(["script", "--file", str(link)], environ=s.cli.environ, commands=COMMANDS) == 0
    assert json.loads(capsys.readouterr().out)["command"] == "schema"
    assert opened_under(seen, hidden) == set()


def test_a_script_file_is_read_where_the_kernel_opens_it(scripted, capsys):
    s = scripted
    kept = s.root / "world/learner"
    kept.mkdir(parents=True)
    write(kept / "commands.jsonl", ["schema"])
    path = detour(s.root, kept.parent) / "learner/commands.jsonl"
    for given in (kept / "commands.jsonl", path):
        assert main.main(["script", "--file", str(given)], environ=s.cli.environ, commands=COMMANDS) == 0
        assert json.loads(capsys.readouterr().out)["command"] == "schema"
    for given in (s.root / "gone/commands.jsonl", s.root / "gone/../world/learner/commands.jsonl"):
        assert main.main(["script", "--file", str(given)], environ=s.cli.environ) == 2
        assert capsys.readouterr().err == (
            "fcl: BAD_REQUEST: --file cannot be read (FileNotFoundError)\n"
        )


def test_the_lines_are_read_by_the_parser_of_the_commands(scripted):
    s = scripted
    for line, says in (
        (s.on("task", "--se", "q"), "--set"),
        ([*s.on("diff"), "--state", "x"], "given more than once"),
        (["no-such-command"], "no-such-command"),
        (["script", "--file", "x"], "does not run a script"),
        (["task", "--help"], ""),
    ):
        (record,) = s.run(line, code=2)
        assert record["error"]["code"] == errors.BAD_REQUEST
        assert says in record["error"]["message"], line


def test_the_commands_outside_the_parser(scripted):
    s = scripted
    found = s.run(["schema", "0"], fails(errors.UNSUPPORTED_OP, "limit", "show"),
                  fails(errors.BAD_REQUEST, "eval"), ["schema", "5"], ["schema"], code=1)  # fmt: skip
    assert [(r["command"], r["exit_code"]) for r in found] == [
        ("schema", 0), ("limit", 2), ("eval", 2), ("schema", 1),
    ]  # fmt: skip
    assert "outside 0\n" in s.err  # 그 명령의 글은 결과 줄과 섞이지 않는다


def test_no_line_goes_through_a_shell(scripted, monkeypatch):
    s = scripted
    monkeypatch.chdir(s.root)
    text = s.root / "one.txt"
    text.write_text("The mill opened in spring.")
    asked = "$(touch made); `touch made` > made | touch made & *"
    s.run(
        s.start(),
        s.on("experience", "add", "--file", text, "--kind", "obs"),
        s.on("experience", "close"),
        s.on("ask", "--question", asked),
    )
    assert "made" not in {path.name for path in entries(s.root)}
    (row,) = doubles.lines(s.cli.run_dir() / "outputs/calls.jsonl")
    assert row["prompt_sha256"] == sha256(asked.encode()).hexdigest()  # 글 그대로 갔다


# --- 원격의 길 -----------------------------------------------------------------------------------------


KILLED = """
import os, sys
from fcl.cli import script, transport
from fcl.contracts.registry import Command
wait = {"fcl": {"wait": Command("tests.p0.test_cli_script:wait", "x")}}
link = transport.PipeLink(command=sys.argv[2:])
sys.exit(script.main(["--file", sys.argv[1]], environ=os.environ, commands=wait, link=link))
"""


def wait(words) -> int:
    print("waiting", file=sys.stderr, flush=True)
    time.sleep(600)
    return 0


def test_a_script_killed_by_a_signal_leaves_no_runtime(scripted):
    """script가 죽으면 runtime은 표준 입력의 끝을 보고 스스로 끝난다."""
    s = scripted
    path = write(s.root / "commands.jsonl", s.start(), ["wait"])
    child = subprocess.Popen(
        [sys.executable, "-c", KILLED, str(path), *doubles.DOUBLE_RUNTIME], cwd=clean_tree.SOURCE,
        env=s.cli.environ, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )  # fmt: skip
    with child:
        assert json.loads(child.stdout.readline())["ok"] is True
        assert len(marked(s.cli.mark)) == 2
        child.kill()
    wait_until(lambda: marked(s.cli.mark) == [])
    assert records.hash_outputs(s.root / "state")[1] == []


def test_the_user_journey_in_a_remote_job_with_a_random_init_tiny_model(bench, f1, tmp_path):
    """UJ0 ①~⑦을 `fcl script` 하나로 돈다. 원격의 실행처럼 결과 폴더가 정해져 있다.

    모델은 무작위 초기화 소형 모델이고, 원격 host에서 돈 것이 아니다.
    """
    results = tmp_path / "results"
    results.mkdir()
    steps = journey(bench, results, f1)
    path = write(tmp_path / "commands.jsonl", *(
        list(step.argv) if step.refused is None else fails(step.refused, *step.argv) for step in steps
    ))  # fmt: skip
    done = bench.fcl("script", "--file", path, FCL_RESULTS_DIR=str(results))
    assert (done.returncode, done.stderr) == (0, ""), done.stderr
    lines = [json.loads(line) for line in done.stdout.splitlines()]
    assert [line["line"] for line in lines] == list(range(1, len(steps) + 1))
    found = {
        step.name: line["error"]["code"] if step.refused else line["result"]
        for step, line in zip(steps, lines, strict=True)
    }
    check_journey(found, bench, results, f1)
    # 전송이 INVALID로 치는 것이 없다: FIFO와 link와 남은 프로세스
    hashes, irregular = records.hash_outputs(results)
    assert irregular == [] and "runs/r1/DONE" in hashes
    assert all(path.is_dir() or path.is_file() for path in entries(results))
    assert marked(bench.mark) == []


def test_a_remote_script_that_fails_leaves_nothing_behind(bench, f1, tmp_path):
    """무작위 초기화 소형 모델."""
    results = tmp_path / "results"
    results.mkdir()
    state = results / "state/r1"
    path = write(
        tmp_path / "commands.jsonl",
        list(opening(bench, results, "r1", "--arm", "base", *world_of(f1))),
        argv("task", "--set", questions(f1), "--state", state),
        argv("session", "stop", "--state", state),
    )
    done = bench.fcl("script", "--file", path, FCL_RESULTS_DIR=str(results))
    assert done.returncode == 2 and "line 2: FEED_NOT_CLOSED" in done.stderr
    assert [json.loads(line)["line"] for line in done.stdout.splitlines()] == [1, 2, None]
    assert records.hash_outputs(results)[1] == [] and marked(bench.mark) == []
    outside_results = write(tmp_path / "other.jsonl", argv(
        *opening(bench, tmp_path / "elsewhere", "r1", "--arm", "base")))  # fmt: skip
    done = bench.fcl("script", "--file", outside_results, FCL_RESULTS_DIR=str(results))
    assert done.returncode == 2 and "outside FCL_RESULTS_DIR" in done.stderr
    # 같은 환경에서 낱 명령은 세션을 열지 않는다
    done = bench.fcl(*opening(bench, results, "r2", "--arm", "base"), FCL_RESULTS_DIR=str(results))
    assert done.returncode == 2 and "use fcl script" in done.stderr and TINY not in done.stderr
    assert marked(bench.mark) == []

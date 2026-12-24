"""원격 실행 감싸개의 시험: 입구의 검사, 프로세스 그룹, 끝 표지 `DONE`, 상태 조회.

감싸개와 명령은 실제 프로세스로 돈다(SSH와 네트워크 없음). 오류는 권한을 바꾸지 않고
주입한다(root로 돌려도 결과가 같다). 시험이 띄운 프로세스는 `FCL_RUN_DIR`로 알아보고
PID로만 끝낸다.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from fcl.runtime import manifest, remote
from fcl.runtime.remote import codecheck
from fcl.runtime.remote import cli as remote_cli
from fcl.runtime.remote import connection as remote_connection
from fcl.runtime.remote import job as remote_job
from fcl.runtime.remote import jobs as remote_jobs
from tests.p0.test_env import _manifest

PY = sys.executable
JOB_MODULE = "fcl.runtime.remote.job"
AT = "2026-12-23T00:00:00Z"


def _python(body):
    """결과 폴더를 `r`로 둔 Python 명령."""
    return [PY, "-c", f"import os; r = os.environ['FCL_RESULTS_DIR']; {body}"]


def _processes_of(folder):
    """환경의 `FCL_RUN_DIR`이 `folder` 아래인 프로세스. 감싸개가 띄운 명령의 자손 전부다."""
    marker = os.fsencode(f"FCL_RUN_DIR={folder.resolve()}{os.sep}")
    found = []
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            environ = Path(f"/proc/{name}/environ").read_bytes()
        except OSError:
            continue
        if any(item.startswith(marker) for item in environ.split(b"\0")):
            found.append(int(name))
    return found


@pytest.fixture(autouse=True)
def no_process_left(tmp_path):
    """시험이 끝났는데 명령의 프로세스가 남아 있으면 PID로 끝내고 시험을 실패시킨다."""
    yield
    left = _processes_of(tmp_path)
    for pid in left:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    assert left == [], "processes of the job were left running"


@pytest.fixture(autouse=True)
def code_folder(tmp_path, monkeypatch):
    """감싸개의 작업 폴더. `SYNC.json`이 코드 commit과 파일별 hash를 적고 있다."""
    folder = tmp_path / "code"
    folder.mkdir()
    (folder / "module.py").write_text("x = 1\n")
    files = {"module.py": hashlib.sha256(b"x = 1\n").hexdigest()}
    record = {"commit": "a" * 40, "content_sha256": codecheck.content_sha256(files, {}),
              "files": files, "links": {}}
    (folder / "SYNC.json").write_text(json.dumps(record))
    monkeypatch.chdir(folder)
    return folder


@pytest.fixture
def start(tmp_path, code_folder, no_process_left):
    """감싸개를 분리 프로세스로 띄운다. 남아 있으면 SIGTERM, 그래도 남으면 SIGKILL."""
    wrappers = []

    def launch(command, *options, run_id="r1"):
        run = tmp_path.resolve() / "runs" / run_id
        (run / "results").mkdir(parents=True)
        with open(run / "log.txt", "wb") as log:
            process = subprocess.Popen(
                [PY, "-m", JOB_MODULE, "run", "--run-dir", str(run), "--run-id", run_id,
                 *options, "--", *command],
                cwd=code_folder, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                start_new_session=True,
                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            )
        wrappers.append(process)
        return run, process

    yield launch
    for process in wrappers:
        if process.poll() is None:
            process.send_signal(signal.SIGTERM)
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)


def _wait_for(condition, what, seconds=30):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        time.sleep(0.02)


def _done(run, seconds=30):
    _wait_for((run / "DONE").exists, "DONE", seconds)
    return manifest.read_done(run)


def _alive(pid):
    try:
        data = Path(f"/proc/{pid}/stat").read_bytes()
    except OSError:
        return False
    return data.rpartition(b")")[2].split()[0] not in (b"Z", b"X")


def _written_pid(path):
    _wait_for(lambda: path.exists() and path.read_text().endswith("\n"), path.name)
    return int(path.read_text())


def _events(run):
    return [json.loads(line) for line in (run / "events.jsonl").read_text().splitlines()]


STOP_SIGNALS = (signal.SIGTERM, signal.SIGINT)


def _run_here(tmp_path, command, **options):
    """감싸개를 이 프로세스에서 돌린다(오류 주입용). 명령은 실제 프로세스다."""
    run = tmp_path.resolve() / "runs" / "r1"
    (run / "results").mkdir(parents=True)
    handlers = [signal.getsignal(s) for s in STOP_SIGNALS]
    try:
        code = remote_job.run_job(run, "r1", command, **options)
    finally:
        for signum, handler in zip(STOP_SIGNALS, handlers):
            signal.signal(signum, handler)
    return run, code


# --- run id -------------------------------------------------------------------

BAD_RUN_IDS = [
    "1.2.3.4", "r1.partial", ".x", "", "a" * 129, "-x", "_x", "a/b", "a b", "r1\n",
    # 키 모양은 DONE의 값 검사가 거부하므로 시작 전에 거부해야 한다(소스에 토큰을 두지 않는다).
    "sk-" + "a" * 20,
]
BOUNDARY_RUN_IDS = ["a", "a" * 128, "A_b-9_", "P0-R902"]


def _connection_args(tmp_path):
    key = tmp_path / "identity"
    known = tmp_path / "known"
    key.write_text("not a key\n")
    known.write_text("")
    return ["--host", "host.example.invalid", "--port", "2222", "--user", "runner",
            "--key-file", str(key), "--known-hosts", str(known)]


@pytest.mark.parametrize("run_id", BAD_RUN_IDS)
@pytest.mark.parametrize("command", ["run", "status", "fetch"])
def test_bad_run_id_is_refused_before_any_remote_command(tmp_path, command, run_id):
    calls = []

    def runner(argv, capture):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, "1 2\n", "")

    argv = [command, *_connection_args(tmp_path), f"--run-id={run_id}"]
    if command == "run":
        argv += ["--", "true"]
    if command == "fetch":
        argv += ["--results-dir", str(tmp_path / "back")]
    assert remote_cli.main(argv, environ={}, runner=runner) == 2
    assert calls == []


@pytest.mark.parametrize("run_id", BAD_RUN_IDS)
def test_manifest_and_done_refuse_the_same_run_ids(tmp_path, run_id):
    with pytest.raises(manifest.ManifestError):
        manifest.write_done(tmp_path, run_id=run_id, exit_code=0, status="OK",
                            finished_at=AT, outputs={})
    assert not (tmp_path / manifest.DONE_NAME).exists()
    for field in ("run_id", "parent_run_id"):
        with pytest.raises(manifest.ManifestError):
            _manifest(**{field: run_id})


@pytest.mark.parametrize("run_id", ["1.2.3.4", "r1.partial", ".x", "", "a" * 129,
                                    "sk-" + "a" * 20])
def test_wrapper_refuses_a_bad_run_id(tmp_path, run_id):
    run = tmp_path / "runs" / "x"
    (run / "results").mkdir(parents=True)
    result = subprocess.run(
        [PY, "-m", JOB_MODULE, "run", "--run-dir", str(run), f"--run-id={run_id}", "--",
         "true"],
        capture_output=True, text=True, timeout=60, cwd=tmp_path, check=False,
    )
    assert result.returncode == 2 and "run id" in result.stderr
    assert sorted(path.name for path in run.iterdir()) == ["results"]


def test_wrapper_refuses_a_run_folder_with_another_name(tmp_path):
    run = tmp_path / "runs" / "r1"
    (run / "results").mkdir(parents=True)
    result = subprocess.run(
        [PY, "-m", JOB_MODULE, "run", "--run-dir", str(run), "--run-id", "r2", "--", "true"],
        capture_output=True, text=True, timeout=60, cwd=tmp_path, check=False,
    )
    assert result.returncode == 2
    assert sorted(path.name for path in run.iterdir()) == ["results"]


@pytest.mark.parametrize("run_id", BOUNDARY_RUN_IDS)
def test_boundary_run_id_runs_from_start_to_done(start, run_id):
    assert remote_connection.check_run_id(run_id) == run_id
    run, process = start(["sh", "-c", 'echo x > "$FCL_RESULTS_DIR/x"'], run_id=run_id)
    done = _done(run)
    assert (done["run_id"], done["status"], done["exit_code"]) == (run_id, "OK", 0)
    assert process.wait(timeout=20) == 0
    state = remote_job.job_status(run, tail=0)
    assert (state["state"], state["status"]) == ("done", "OK")


# --- 입구의 검사 ------------------------------------------------------------------
# 거부는 종료 코드 2이고 아무것도 쓰지 않는다(`DONE`도 없다). 명령은 표지 파일을 만든다.


def _snapshot(folder):
    """폴더 아래의 이름과 내용. 폴더는 None, link는 대상이다."""
    return {
        str(path.relative_to(folder)):
            os.readlink(path) if path.is_symlink()
            else path.read_bytes() if path.is_file() else None
        for path in folder.rglob("*")
    }


def _refused_here(tmp_path, run, run_id="r1", **options):
    """`run_job`이 명령을 띄우지 않고 거부했고 run 폴더가 그대로인지 본다."""
    before = _snapshot(run)
    started = tmp_path / "started"
    assert remote_job.run_job(run, run_id, ["touch", str(started)], **options) == 2
    assert not started.exists() and _snapshot(run) == before


@pytest.mark.parametrize("run_id", ["1.2.3.4", "r1.partial", ".x", "a" * 129, "a b",
                                    "sk-" + "a" * 20])
def test_run_job_refuses_a_bad_run_id(tmp_path, run_id):
    run = tmp_path / "runs" / run_id  # 이름은 맞으므로 거부의 이유는 run id의 규칙뿐이다.
    (run / "results").mkdir(parents=True)
    _refused_here(tmp_path, run, run_id)


def _empty_run(tmp_path):
    run = tmp_path / "runs" / "r1"
    (run / "results").mkdir(parents=True)
    return run


def test_run_job_refuses_a_run_folder_with_another_name(tmp_path):
    _refused_here(tmp_path, _empty_run(tmp_path), "r2")


@pytest.mark.parametrize("path", ["../x", "/nowhere/x", "a//b", "", ".", "a\nb"])
def test_run_job_refuses_an_expected_output_outside_the_results(tmp_path, path):
    _refused_here(tmp_path, _empty_run(tmp_path), expect=["ok", path])


@pytest.mark.parametrize("name", ["grace_seconds", "linger_seconds"])
@pytest.mark.parametrize("value", [-1.0, float("inf"), float("nan")])
def test_run_job_refuses_a_wait_that_is_not_finite_or_is_negative(tmp_path, name, value):
    _refused_here(tmp_path, _empty_run(tmp_path), **{name: value})


@pytest.mark.parametrize("option", ["--grace-seconds", "--linger-seconds"])
@pytest.mark.parametrize("value", ["-1", "inf", "nan", "x"])
def test_the_command_line_refuses_the_same_waits(tmp_path, capsys, option, value):
    run = _empty_run(tmp_path)
    with pytest.raises(SystemExit) as stopped:
        remote_job.main(["run", "--run-dir", str(run), "--run-id", "r1",
                         f"{option}={value}", "--", "true"])
    assert stopped.value.code == 2 and f"argument {option}" in capsys.readouterr().err
    assert list(run.iterdir()) == [run / "results"]


def test_waits_of_zero_seconds_are_accepted(tmp_path):
    run, code = _run_here(tmp_path, ["true"], grace_seconds=0, linger_seconds=0)
    assert (code, manifest.read_done(run)["status"]) == (0, "OK")


@pytest.mark.parametrize("target", ["folder", "nowhere"])
def test_run_job_refuses_a_results_folder_that_is_a_link(tmp_path, target):
    run = tmp_path / "runs" / "r1"
    run.mkdir(parents=True)
    outside = tmp_path / "outside"
    if target == "folder":
        outside.mkdir()
    (run / "results").symlink_to(outside)
    _refused_here(tmp_path, run)
    assert not outside.exists() or list(outside.iterdir()) == []


def test_run_job_refuses_a_missing_run_folder(tmp_path):
    started = tmp_path / "started"
    assert remote_job.run_job(tmp_path / "runs" / "r1", "r1", ["touch", str(started)]) == 2
    assert not started.exists() and not (tmp_path / "runs").exists()


@pytest.mark.parametrize("signum", STOP_SIGNALS)
def test_a_stop_signal_before_the_launch_keeps_the_command_from_starting(
    tmp_path, monkeypatch, signum
):
    # 시작 이벤트를 쓰는 동안 신호가 온다. 띄웠다가 끝낸 것과 가리려고 띄우기도 센다.
    real_append = remote_job.append_event
    real_popen = subprocess.Popen
    launched = []
    command = ["touch", str(tmp_path / "started")]

    def append_event(run_dir, event, at, **fields):
        real_append(run_dir, event, at, **fields)
        if event == "start":
            os.kill(os.getpid(), signum)

    def popen(argv, *args, **kwargs):
        if argv == command:
            launched.append(argv)
        return real_popen(argv, *args, **kwargs)

    monkeypatch.setattr(remote_job, "append_event", append_event)
    monkeypatch.setattr(subprocess, "Popen", popen)
    run, code = _run_here(tmp_path, command)
    assert launched == [] and not (tmp_path / "started").exists()
    done = manifest.read_done(run)
    assert (code, done["status"]) == (1, "FAILED")
    assert done["reason"] == f"terminated by signal {int(signum)}"
    end = _events(run)[-1]
    assert (end["event"], end["status"], end["reason"]) == ("end", "FAILED", done["reason"])


# --- 이미 쓴 run 폴더 --------------------------------------------------------------


def _wrapper_again(run, code_folder, command):
    return subprocess.run(
        [PY, "-m", JOB_MODULE, "run", "--run-dir", str(run), "--run-id", run.name, "--",
         *command],
        capture_output=True, text=True, timeout=60, cwd=code_folder, check=False,
    )


def test_a_second_wrapper_in_the_same_run_folder_changes_nothing(tmp_path, start, code_folder):
    run, process = start(["sh", "-c", 'echo x > "$FCL_RESULTS_DIR/x"'])
    assert process.wait(timeout=60) == 0
    before = _snapshot(run)
    assert {"pid", "DONE", "events.jsonl"} <= set(before)
    started = tmp_path / "started"
    second = _wrapper_again(run, code_folder, ["touch", str(started)])
    assert second.returncode == 2 and "already" in second.stderr
    assert not started.exists()
    assert _snapshot(run) == before


def test_a_second_wrapper_does_not_disturb_a_running_one(tmp_path, start, code_folder):
    run, process = start(["sleep", "60"])
    _wait_for((run / "events.jsonl").exists, "the start event")
    before = _snapshot(run)
    second = _wrapper_again(run, code_folder, ["touch", str(tmp_path / "started")])
    assert second.returncode == 2 and not (tmp_path / "started").exists()
    assert _snapshot(run) == before
    assert remote_job.job_status(run, 0)["state"] == "running"


@pytest.mark.parametrize("name", ["pid", "DONE", "events.jsonl"])
@pytest.mark.parametrize("kind", ["file", "empty", "broken-link"])
def test_any_earlier_record_refuses_the_run_folder(tmp_path, name, kind):
    run = tmp_path / "runs" / "r1"
    run.mkdir(parents=True)  # 결과 폴더도 새로 만들지 않는다.
    if kind == "broken-link":
        (run / name).symlink_to("nowhere")
    else:
        (run / name).write_text("earlier\n" if kind == "file" else "")
    _refused_here(tmp_path, run)


def test_a_pid_file_that_appears_after_the_check_is_not_replaced(tmp_path, monkeypatch):
    run = _empty_run(tmp_path)
    real = remote_job._set_subreaper

    def late(on):
        if on:
            (run / "pid").write_text("another wrapper\n")
        return real(on)

    monkeypatch.setattr(remote_job, "_set_subreaper", late)
    started = tmp_path / "started"
    assert remote_job.run_job(run, "r1", ["touch", str(started)]) == 2
    assert not started.exists()
    assert _snapshot(run) == {"results": None, "pid": b"another wrapper\n"}


def test_the_pid_file_appears_with_its_whole_content(tmp_path, monkeypatch):
    # 보내는 쪽은 pid 파일이 생기는 순간 읽는다. 이름이 붙는 때의 내용을 본다.
    published = []
    real_link = os.link

    def link(source, target, **options):
        if Path(target).name == "pid":
            assert not os.path.lexists(target)
            published.append(Path(source).read_text())
        return real_link(source, target, **options)

    monkeypatch.setattr(os, "link", link)
    run, code = _run_here(tmp_path, ["true"])
    stat = Path(f"/proc/{os.getpid()}/stat").read_bytes()
    starttime = int(stat.rpartition(b")")[2].split()[19])
    assert code == 0 and published == [f"{os.getpid()} {starttime}\n"]
    assert (run / "pid").read_text() == published[0]
    assert set(_snapshot(run)) == {"pid", "results", "events.jsonl", "DONE"}


# --- 프로세스 그룹 ---------------------------------------------------------------


def test_sigterm_reaches_every_process_of_the_command(start):
    run, process = start(["sh", "-c", 'sleep 60 & echo $! > "$FCL_RUN_DIR/child"; wait'])
    child = _written_pid(run / "child")
    process.send_signal(signal.SIGTERM)
    done = _done(run)
    assert not _alive(child)
    assert done["status"] == "FAILED"
    assert done["reason"].startswith("terminated by signal 15")
    assert process.wait(timeout=20) == 1


def test_sigint_is_followed_by_sigkill_after_the_grace_period(start):
    # 비대화형 shell의 `&` 자손은 SIGINT를 무시한다. 유예 뒤 SIGKILL이 가야 한다.
    run, process = start(
        ["sh", "-c", 'sleep 60 & echo $! > "$FCL_RUN_DIR/child"; wait'],
        "--grace-seconds", "1",
    )
    child = _written_pid(run / "child")
    process.send_signal(signal.SIGINT)
    done = _done(run)
    assert not _alive(child)
    assert done["status"] == "FAILED"
    assert done["reason"].startswith("terminated by signal 2")
    assert _events(run)[-1]["terminated_processes"] >= 1


def test_descendant_that_ignores_sigterm_is_killed_after_the_grace_period(start):
    run, process = start(
        ["sh", "-c", 'trap "" TERM; sleep 60 & echo $! > "$FCL_RUN_DIR/child"; wait'],
        "--grace-seconds", "1",
    )
    child = _written_pid(run / "child")
    process.send_signal(signal.SIGTERM)
    started = time.monotonic()
    done = _done(run)
    assert time.monotonic() - started >= 0.9
    assert not _alive(child)
    assert done["status"] == "FAILED"
    assert done["exit_code"] == -signal.SIGKILL


def test_wrapper_waits_for_a_late_background_writer(start):
    run, process = start(
        ["sh", "-c",
         '(sleep 2; echo late > "$FCL_RESULTS_DIR/late") & echo a > "$FCL_RESULTS_DIR/a"']
    )
    done = _done(run)
    assert (done["status"], done["exit_code"], done["reason"]) == ("OK", 0, None)
    assert done["outputs"] == {
        "a": hashlib.sha256(b"a\n").hexdigest(),
        "late": hashlib.sha256(b"late\n").hexdigest(),
    }
    end = _events(run)[-1]
    assert end["waited_seconds"] >= 1.0 and end["terminated_processes"] == 0
    assert process.wait(timeout=20) == 0


def test_descendant_that_outlives_the_wait_is_ended_and_the_run_is_not_ok(start):
    loop = ('(while :; do echo x >> "$FCL_RESULTS_DIR/grow"; sleep 0.1; done) &'
            ' echo $! > "$FCL_RUN_DIR/child"')
    run, process = start(["sh", "-c", loop], "--linger-seconds", "1", "--grace-seconds", "2")
    done = _done(run)
    child = _written_pid(run / "child")
    assert not _alive(child)
    assert (done["status"], done["exit_code"]) == ("INVALID", 0)
    assert "still running after the command ended" in done["reason"]
    end = _events(run)[-1]
    assert end["waited_seconds"] >= 1.0 and end["terminated_processes"] >= 1
    time.sleep(3)
    assert not any(manifest.verify_outputs(run / "results", done).values())
    assert process.wait(timeout=20) == 1


def test_leftover_after_a_failing_command_keeps_the_failure(start):
    run, process = start(
        ["sh", "-c", 'sleep 60 & echo $! > "$FCL_RUN_DIR/child"; exit 3'],
        "--linger-seconds", "0.5", "--grace-seconds", "1",
    )
    done = _done(run)
    assert not _alive(_written_pid(run / "child"))
    assert (done["status"], done["exit_code"]) == ("FAILED", 3)
    assert done["reason"].startswith("exit code 3; ")
    assert "still running after the command ended" in done["reason"]


def test_the_wrapper_restores_the_signal_handlers_it_replaced(tmp_path):
    run = tmp_path.resolve() / "runs" / "r1"
    (run / "results").mkdir(parents=True)
    handlers = [signal.getsignal(s) for s in STOP_SIGNALS]
    assert remote_job.run_job(run, "r1", ["true"]) == 0
    assert [signal.getsignal(s) for s in STOP_SIGNALS] == handlers


def test_command_without_descendants_is_ok(start):
    run, process = start(["sh", "-c", 'echo y > "$FCL_RESULTS_DIR/y"'])
    done = _done(run)
    assert (done["status"], done["exit_code"], done["reason"]) == ("OK", 0, None)
    assert list(done["outputs"]) == ["y"]
    end = _events(run)[-1]
    assert end["waited_seconds"] < 1.0 and end["terminated_processes"] == 0
    assert process.wait(timeout=20) == 0


def test_descendant_in_its_own_process_group_is_still_tracked(start):
    # `timeout`이나 job control처럼 새 group을 만들어도 같은 세션에 남는다.
    code = (
        "import os, time\n"
        "if os.fork() == 0:\n"
        "    os.setpgid(0, 0)\n"
        "    open(os.environ['FCL_RUN_DIR'] + '/child', 'w').write(f'{os.getpid()}\\n')\n"
        "    time.sleep(60)\n"
    )
    run, process = start([PY, "-c", code], "--linger-seconds", "1", "--grace-seconds", "1")
    done = _done(run)
    assert not _alive(_written_pid(run / "child"))
    assert done["status"] == "INVALID"


def _assert_no_list_was_made(run, status):
    done = manifest.read_done(run)
    assert done["status"] == status
    assert done["outputs"] == {} and done["irregular"] == []
    assert "did not end after SIGKILL" in done["reason"]
    assert "results was not made" in done["reason"]
    assert "expected output" not in done["reason"]
    report = remote_jobs.check_fetched(run, "r1")
    assert report["copy_ok"] is False and report["unexpected"] == ["x"]
    return done


@pytest.mark.parametrize("exit_code, status", [(0, "INVALID"), (3, "FAILED")])
def test_a_process_that_survives_sigkill_ends_without_a_list_of_results(
    tmp_path, monkeypatch, exit_code, status
):
    # 커널에서 멈춘 프로세스는 만들 수 없어 남은 프로세스 목록을 주입한다.
    def stuck(session):
        return [remote_job._Process(session, "D", session, session, 1, 0)]

    monkeypatch.setattr(remote_job, "_session_members", stuck)
    monkeypatch.setattr(remote_job, "KILL_WAIT_SECONDS", 0.2)
    run, code = _run_here(
        tmp_path, ["sh", "-c", f'echo x > "$FCL_RESULTS_DIR/x"; exit {exit_code}'],
        grace_seconds=0.1, linger_seconds=0.1, expect=["absent"],
    )
    assert code == 1
    assert _assert_no_list_was_made(run, status)["exit_code"] == exit_code


def test_a_survivor_that_keeps_writing_leaves_no_list_of_results(tmp_path, monkeypatch):
    # 신호가 듣지 않는 것을 주입한다. 프로세스는 실제로 살아서 결과를 계속 바꾼다.
    monkeypatch.setattr(remote_job, "_signal_session", lambda *args: None)
    monkeypatch.setattr(remote_job, "KILL_WAIT_SECONDS", 0.2)
    loop = ('(while :; do echo x >> "$FCL_RESULTS_DIR/x"; sleep 0.05; done) &'
            ' echo $! > "$FCL_RUN_DIR/child"')
    try:
        run, code = _run_here(tmp_path, ["sh", "-c", loop],
                              grace_seconds=0.1, linger_seconds=0.1)
        assert code == 1 and _alive(_written_pid(run / "child"))
        _wait_for((run / "results" / "x").exists, "the writer")
        _assert_no_list_was_made(run, "INVALID")
    finally:
        _kill_escaped(tmp_path)


# --- 실행 뒤의 코드 대조 -----------------------------------------------------------


@pytest.mark.parametrize(
    "command, count",
    [
        ("echo x > made", 1),
        ("echo x > made; echo y >> module.py", 2),
        ("rm module.py", 1),
        ("ln -s module.py other", 1),
        ('(sleep 0.5; echo x > made) & echo a > "$FCL_RESULTS_DIR/a"', 1),
        ("printf ' ' >> SYNC.json; echo x > made", 1),
    ],
    ids=["added", "added-and-changed", "removed", "link", "late-descendant", "same-record"],
)
def test_a_command_that_changes_the_code_folder_is_not_ok(start, command, count):
    run, process = start(["sh", "-c", command])
    done = _done(run)
    assert (done["status"], done["exit_code"]) == ("INVALID", 0)
    assert "code folder changed" in done["reason"] and f"({count} " in done["reason"]
    assert process.wait(timeout=20) == 1


@pytest.mark.parametrize("command", ["rm SYNC.json", "echo '{}' > SYNC.json",
                                     "tr a c < SYNC.json > n; cat n > SYNC.json; rm n"],
                         ids=["removed", "broken", "another-record"])
def test_a_command_that_changes_the_code_record_is_not_ok(start, command):
    run, process = start(["sh", "-c", command])
    done = _done(run)
    assert done["status"] == "INVALID" and "code folder" in done["reason"]


def test_a_command_that_writes_only_results_keeps_the_code_check_quiet(start):
    run, process = start(["sh", "-c", 'cat module.py > "$FCL_RESULTS_DIR/copy"'])
    done = _done(run)
    assert (done["status"], done["reason"], list(done["outputs"])) == ("OK", None, ["copy"])


def test_a_failing_command_that_changed_the_code_folder_reports_both(start):
    run, process = start(["sh", "-c", "echo x > made; exit 3"])
    done = _done(run)
    assert (done["status"], done["exit_code"]) == ("FAILED", 3)
    assert done["reason"].startswith("exit code 3; ") and "code folder" in done["reason"]


@pytest.mark.parametrize("error", [OSError(5, "injected"), codecheck.CodeCheckError("injected"),
                                   TypeError("injected")], ids=lambda e: type(e).__name__)
def test_a_code_check_that_fails_is_not_ok(tmp_path, monkeypatch, capsys, error):
    def differences(code_dir, record):
        raise error

    monkeypatch.setattr(remote_job, "differences", differences, raising=False)
    run, code = _run_here(tmp_path, ["sh", "-c", 'echo x > "$FCL_RESULTS_DIR/x"'])
    done = manifest.read_done(run)
    assert (code, done["status"], list(done["outputs"])) == (1, "INVALID", ["x"])
    assert "code folder" in done["reason"] and "injected" not in done["reason"]
    assert "injected" in capsys.readouterr().err


# --- 훑기가 놓친 프로세스 ----------------------------------------------------------
# `/proc` 훑기는 한순간의 목록이 아니다. 훑는 사이에 fork하고 끝나면 빈 세션으로 보인다.

# 2초 동안 fork하고 부모가 끝나기를 되풀이한 뒤 마지막 자손이 결과를 쓴다.
CHAIN = """
import os, time
{setup}
end = time.monotonic() + 2
while time.monotonic() < end:
    if os.fork():
        os._exit(0)
    time.sleep(0.002)
open(os.environ['FCL_RESULTS_DIR'] + '/late', 'w').write('late')
"""


@pytest.mark.parametrize(
    "setup",
    ["", "if os.fork(): os._exit(0)\nos.setpgid(0, 0)"],
    ids=["same-group", "new-group"],
)
def test_a_fork_and_exit_chain_is_not_taken_for_an_empty_session(start, setup):
    run, process = start([PY, "-c", CHAIN.format(setup=setup)])
    done = _done(run)
    _wait_for((run / "results" / "late").exists, "the last writer")
    _wait_for(lambda: not _processes_of(run.parent), "the chain to end")
    assert (done["status"], done["exit_code"], done["reason"]) == ("OK", 0, None)
    assert done["outputs"] == {"late": hashlib.sha256(b"late").hexdigest()}
    assert _events(run)[-1]["terminated_processes"] == 0


LATE_WRITER = (
    "import os, time\n"
    "if os.fork():\n"
    "    os._exit(0)\n"
    "{setup}\n"
    "time.sleep(1)\n"
    "open(os.environ['FCL_RESULTS_DIR'] + '/late', 'w').write('late')\n"
)


@pytest.mark.parametrize(
    "setup, subreaper",
    [("", True), ("", False), ("os.setpgid(0, 0)", True)],
    ids=["same-group", "same-group-without-subreaper", "new-group"],
)
def test_a_listing_that_misses_a_live_process_does_not_end_the_wait(
    tmp_path, monkeypatch, setup, subreaper
):
    # 훑기가 놓친 것을 주입한다: 처음 여러 번은 아무것도 보이지 않는다.
    real = remote_job._session_members
    calls = []

    def blind(session):
        calls.append(session)
        return [] if len(calls) <= 5 else real(session)

    monkeypatch.setattr(remote_job, "_session_members", blind)
    if not subreaper:
        monkeypatch.setattr(remote_job, "_set_subreaper", lambda on: False, raising=False)
    run, code = _run_here(tmp_path, [PY, "-c", LATE_WRITER.format(setup=setup)])
    done = manifest.read_done(run)
    _wait_for((run / "results" / "late").exists, "the late writer")
    _wait_for(lambda: not _processes_of(tmp_path), "the late writer to end")
    assert (code, done["status"]) == (0, "OK")
    assert list(done["outputs"]) == ["late"]


def test_a_listing_with_only_a_just_ended_process_does_not_end_the_wait(
    tmp_path, monkeypatch
):
    # 방금 끝난 프로세스의 zombie만 보이고 그 자손은 빠진 훑기를 한 번 주입한다. subreaper가
    # 아니면 kernel에 자손 유무를 물을 수 없어 훑기와 그룹만으로 가려야 한다.
    real = remote_job._session_members
    calls = []

    def stale(session):
        calls.append(session)
        if len(calls) == 1:
            return [remote_job._Process(session, "Z", session, session, 1, 0)]
        return real(session)

    monkeypatch.setattr(remote_job, "_session_members", stale)
    monkeypatch.setattr(remote_job, "_set_subreaper", lambda on: False)
    run, code = _run_here(tmp_path, [PY, "-c", LATE_WRITER.format(setup="")])
    done = manifest.read_done(run)
    _wait_for((run / "results" / "late").exists, "the late writer")
    _wait_for(lambda: not _processes_of(tmp_path), "the late writer to end")
    assert (code, done["status"]) == (0, "OK")
    assert list(done["outputs"]) == ["late"]


# 주 명령의 자손 A는 새 세션으로 빠져나가 끝난 자식을 거두지 않는다.
ZOMBIE_KEEPER = """
import os, time
ready, told = os.pipe()
if os.fork():
    os.read(ready, 1)
    os._exit(0)
if os.fork() == 0:
    os._exit(0)
time.sleep(0.2)
os.setsid()
with open(os.environ['FCL_RUN_DIR'] + '/keeper', 'w') as stream:
    stream.write(f'{os.getpid()}\\n')
os.write(told, b'x')
time.sleep(60)
"""


@pytest.mark.parametrize("subreaper", [True, False], ids=["subreaper", "without-subreaper"])
def test_a_zombie_left_in_the_group_and_an_escaped_session_do_not_hold_done(
    tmp_path, monkeypatch, subreaper
):
    # zombie는 일을 하지 않는다. 새 세션을 만든 A는 알려진 한계라 기다리지도 끝내지도 않는다.
    if not subreaper:
        monkeypatch.setattr(remote_job, "_set_subreaper", lambda on: False, raising=False)
    try:
        run, code = _run_here(tmp_path, [PY, "-c", ZOMBIE_KEEPER], linger_seconds=10.0)
        done = manifest.read_done(run)
        keeper = _written_pid(run / "keeper")
        assert _alive(keeper)
        assert (code, done["status"], done["reason"]) == (0, "OK", None)
        end = _events(run)[-1]
        assert end["waited_seconds"] < 5.0 and end["terminated_processes"] == 0
    finally:
        _kill_escaped(tmp_path)


def _kill_escaped(tmp_path):
    """시험이 일부러 남긴 프로세스를 PID로 끝내고, 이 프로세스에 옮겨 온 자손을 거둔다."""

    def none_left():
        for pid in _processes_of(tmp_path):
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        return not _processes_of(tmp_path)

    _wait_for(none_left, "the remaining processes to end")
    try:
        while os.waitpid(-1, os.WNOHANG)[0]:
            pass
    except ChildProcessError:
        pass


def test_orphans_that_end_while_the_command_runs_are_reaped(start):
    # 감싸개가 고아를 넘겨받으면 거두는 일도 감싸개의 몫이다(zombie가 쌓이지 않게).
    body = """
import os, time
ready, told = os.pipe()
if os.fork() == 0:
    orphan = os.fork()
    if orphan == 0:
        time.sleep(0.2)
        os._exit(0)
    os.write(told, str(orphan).encode())
    os._exit(0)
os.wait()
orphan = os.read(ready, 32).decode()
deadline = time.monotonic() + 10
while os.path.exists('/proc/' + orphan):
    if time.monotonic() > deadline:
        raise SystemExit(9)
    time.sleep(0.02)
"""
    run, process = start([PY, "-c", body])
    done = _done(run)
    assert (done["status"], done["exit_code"]) == ("OK", 0)


def test_the_wrapper_stops_being_a_subreaper_when_the_job_ends(tmp_path):
    def flag():
        value = ctypes.c_int(-1)
        assert ctypes.CDLL(None).prctl(37, ctypes.byref(value), 0, 0, 0) == 0
        return value.value

    before = flag()
    _run_here(tmp_path, ["true"])
    assert flag() == before


# --- DONE은 언제나 남는다 ---------------------------------------------------------


def test_unreadable_folder_makes_the_run_invalid(tmp_path, monkeypatch, capsys):
    real = os.scandir

    def scandir(path="."):
        if os.fspath(path).endswith(os.path.join("results", "locked")):
            raise PermissionError(13, "Permission denied", os.fspath(path))
        return real(path)

    monkeypatch.setattr(os, "scandir", scandir)
    body = ("os.mkdir(r + '/locked'); open(r + '/locked/hidden', 'w').write('h'); "
            "open(r + '/ok', 'w').write('k')")
    run, code = _run_here(tmp_path, _python(body))
    done = manifest.read_done(run)
    assert code == 1 and (done["status"], done["exit_code"]) == ("INVALID", 0)
    assert "unreadable=1" in done["reason"]
    assert done["irregular"] == [{"path": "locked", "kind": "unreadable"}]
    assert list(done["outputs"]) == ["ok"]
    assert "locked" in capsys.readouterr().err


def test_unreadable_file_makes_the_run_invalid(tmp_path, monkeypatch, capsys):
    real = manifest.sha256_file

    def sha256_file(path):
        if path.name == "bad.bin":
            raise OSError(5, "Input/output error")
        return real(path)

    monkeypatch.setattr(manifest, "sha256_file", sha256_file)
    body = "open(r + '/bad.bin', 'w').write('b'); open(r + '/ok', 'w').write('k')"
    run, code = _run_here(tmp_path, _python(body))
    done = manifest.read_done(run)
    assert code == 1 and done["status"] == "INVALID"
    assert "unreadable=1" in done["reason"]
    assert done["irregular"] == [{"path": "bad.bin", "kind": "unreadable"}]
    assert list(done["outputs"]) == ["ok"]
    assert "bad.bin" in capsys.readouterr().err


def test_removed_results_folder_is_not_ok(start):
    run, process = start(["sh", "-c", 'rmdir "$FCL_RESULTS_DIR"'])
    done = _done(run)
    assert done["status"] == "INVALID" and "unreadable=1" in done["reason"]
    assert done["irregular"] == [{"path": None, "kind": "unreadable"}]


@pytest.mark.parametrize("broken", ["normal-done", "end-event"])
def test_done_remains_when_the_normal_record_cannot_be_written(
    tmp_path, monkeypatch, capsys, broken
):
    if broken == "normal-done":
        real_write = remote_job.write_done
        calls = []

        def write_done(*args, **kwargs):
            calls.append(kwargs["status"])
            if len(calls) == 1:
                raise OSError(28, "injected: no space left")
            return real_write(*args, **kwargs)

        monkeypatch.setattr(remote_job, "write_done", write_done)
    else:
        real_append = remote_job.append_event

        def append_event(run_dir, event, at, **fields):
            if event == "end":
                raise ValueError("injected: end event")
            return real_append(run_dir, event, at, **fields)

        monkeypatch.setattr(remote_job, "append_event", append_event)
    run, code = _run_here(tmp_path, ["true"])
    done = manifest.read_done(run)
    assert code == 1 and done["status"] == "FAILED" and done["run_id"] == "r1"
    assert done["reason"] and done["outputs"] == {}
    assert "injected" in capsys.readouterr().err
    if broken == "normal-done":  # 정상 경로의 OK 이벤트 뒤에 DONE과 같은 끝이 한 줄 더 있다.
        ends = [event for event in _events(run) if event["event"] == "end"]
        assert [event["status"] for event in ends] == ["OK", "FAILED"]
        assert _events(run)[-1] == ends[-1]
        for key in ("exit_code", "status", "reason"):
            assert ends[-1][key] == done[key]


def test_an_end_event_is_not_added_to_a_done_that_was_written(tmp_path, monkeypatch):
    # DONE은 쓰였는데 그 뒤에 오류가 났다. 기준 기록은 DONE이므로 다른 끝을 덧붙이지 않는다.
    real_write = remote_job.write_done

    def write_done(*args, **kwargs):
        real_write(*args, **kwargs)
        raise OSError(5, "injected: after the marker")

    monkeypatch.setattr(remote_job, "write_done", write_done)
    run, code = _run_here(tmp_path, ["true"])
    assert code == 1 and manifest.read_done(run)["status"] == "OK"
    assert [(e["event"], e.get("status")) for e in _events(run)] == [("start", None),
                                                                    ("end", "OK")]


@pytest.mark.parametrize("failures", [1, 1000])
def test_done_remains_and_the_command_stops_when_supervision_fails(
    tmp_path, monkeypatch, failures
):
    real = remote_job._session_members
    calls = []

    def broken(session):
        calls.append(session)
        if len(calls) <= failures:
            raise RuntimeError("injected: cannot list processes")
        return real(session)

    monkeypatch.setattr(remote_job, "_session_members", broken)
    command = ["sh", "-c", 'sleep 60 & echo $! > "$FCL_RUN_DIR/child"']
    run, code = _run_here(tmp_path, command, grace_seconds=1.0)
    done = manifest.read_done(run)
    assert code == 1 and done["status"] == "FAILED"
    assert done["reason"] == "wrapper error: RuntimeError"
    assert not _alive(_written_pid(run / "child"))


# 자손은 자기 그룹을 만든다. 주 명령은 곧바로 끝나거나 함께 남는다.
OTHER_GROUP = """
import os, signal, time
ready, told = os.pipe()
if os.fork():
    os.read(ready, 1)
    if {stays}:
        time.sleep(60)
    os._exit(0)
os.setpgid(0, 0)
{setup}
with open(os.environ['FCL_RUN_DIR'] + '/child', 'w') as stream:
    stream.write(f'{{os.getpid()}}\\n')
os.write(told, b'x')
time.sleep(60)
"""


@pytest.mark.parametrize("stays", [False, True], ids=["command-ended", "command-running"])
@pytest.mark.parametrize("failures", [1, 1000000], ids=["once", "always"])
def test_cleanup_reaches_another_group_when_the_listing_fails(
    tmp_path, monkeypatch, stays, failures
):
    # 첫 그룹이 비어도 자식이 남았다는 kernel의 답이 있으면 끝난 것이 아니다.
    real = remote_job._session_members
    calls = []

    def broken(session):
        calls.append(session)
        if len(calls) <= failures:
            raise RuntimeError("injected: cannot list processes")
        return real(session)

    monkeypatch.setattr(remote_job, "_session_members", broken)
    child = tmp_path / "runs" / "r1" / "child"
    if stays:  # 명령이 도는 동안의 오류. 자손이 자리를 잡은 뒤에 난다.
        def poll(main_pid):
            _written_pid(child)
            raise RuntimeError("injected: supervision")

        real_reap = remote_job._reap_orphans
        monkeypatch.setattr(
            remote_job, "_reap_orphans", lambda pid: poll(pid) if pid else real_reap(pid)
        )
    command = [PY, "-c", OTHER_GROUP.format(stays=stays, setup="")]
    run, code = _run_here(tmp_path, command, grace_seconds=20.0)
    ended = not _alive(_written_pid(child))  # 돌아온 때 이미 없어야 한다.
    if not ended:
        _kill_escaped(tmp_path)
    assert ended
    done = manifest.read_done(run)
    assert (code, done["status"], done["reason"]) == (1, "FAILED", "wrapper error: RuntimeError")


def test_cleanup_waits_the_grace_period_for_another_group_and_then_kills(
    tmp_path, monkeypatch
):
    def broken(session):
        raise RuntimeError("injected: cannot list processes")

    monkeypatch.setattr(remote_job, "_session_members", broken)
    command = [PY, "-c", OTHER_GROUP.format(
        stays=False, setup="signal.signal(signal.SIGTERM, signal.SIG_IGN)")]
    began = time.monotonic()
    run, code = _run_here(tmp_path, command, grace_seconds=1.0)
    waited = time.monotonic() - began
    ended = not _alive(_written_pid(run / "child"))
    if not ended:
        _kill_escaped(tmp_path)
    assert ended and 1.0 <= waited < 15.0


# --- 오류로 끝날 때 정리의 결과를 적는다 -----------------------------------------------
# 결과는 셋이다: 끝난 것을 확인함, 남아 있음, 확인하지 못함. 어느 것이든 FAILED이고 목록은 비어 있다.


def _hide_the_process_lists(patch, children=True):
    """`/proc` 전체와, `children`이면 직접 자식 목록도 읽지 못하게 한다."""
    real_listdir, real_read_text = os.listdir, Path.read_text

    def listdir(path="."):
        if os.fspath(path) == "/proc":
            raise PermissionError(13, "injected: process list")
        return real_listdir(path)

    def read_text(self, *args, **kwargs):
        if children and self.name == "children":
            raise PermissionError(13, "injected: children list")
        return real_read_text(self, *args, **kwargs)

    patch.setattr(os, "listdir", listdir)
    patch.setattr(Path, "read_text", read_text)


def _failed_wrapper(run, code, error):
    """`DONE`과 끝 이벤트가 같은 말을 하는 FAILED인지 보고, 오류 이름 뒤의 이유를 돌려준다."""
    done = manifest.read_done(run)
    assert (code, done["status"]) == (1, "FAILED")
    assert done["outputs"] == {} and done["irregular"] == []
    end = _events(run)[-1]
    assert (end["event"], end["status"], end["reason"]) == ("end", "FAILED", done["reason"])
    assert done["reason"].startswith(f"wrapper error: {error}")
    return done["reason"].removeprefix(f"wrapper error: {error}")


SLEEPER = ["sh", "-c", 'sleep 60 & echo $! > "$FCL_RUN_DIR/child"; echo x > "$FCL_RESULTS_DIR/x"']


def test_cleanup_that_the_kernel_confirms_adds_nothing_to_the_reason(tmp_path, monkeypatch):
    # 목록 둘을 모두 못 읽어도, 자식이 하나도 없다는 kernel의 답이 있으면 끝난 것이다.
    with monkeypatch.context() as patch:
        _hide_the_process_lists(patch)
        run, code = _run_here(tmp_path, SLEEPER, grace_seconds=20.0)
    assert not _alive(_written_pid(run / "child"))
    assert _failed_wrapper(run, code, "PermissionError") == ""


@pytest.mark.parametrize("listing", ["proc", "children-only"])
def test_a_process_left_after_the_cleanup_is_told_in_the_reason(tmp_path, monkeypatch, listing):
    # 신호가 듣지 않는 것을 주입한다(커널에서 멈춘 프로세스는 만들 수 없다). 자식은 실제로 산다.
    real = remote_job._session_members
    calls = []

    def broken(session):
        calls.append(session)
        if listing == "children-only" or len(calls) == 1:
            raise RuntimeError("injected: cannot list processes")
        return real(session)

    monkeypatch.setattr(remote_job, "KILL_WAIT_SECONDS", 0.2)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(remote_job, "_session_members", broken)
            patch.setattr(remote_job, "_signal_session", lambda *args: set())
            run, code = _run_here(tmp_path, SLEEPER, grace_seconds=0.1)
        assert _alive(_written_pid(run / "child"))
        reason = _failed_wrapper(run, code, "RuntimeError")
        assert "remain in the session" in reason and "confirm" not in reason
    finally:
        _kill_escaped(tmp_path)


def test_a_command_that_does_not_end_is_told_even_without_the_process_lists(
    tmp_path, monkeypatch
):
    # 주 명령이 아직 돈다는 것은 목록 없이도 안다.
    monkeypatch.setattr(remote_job, "KILL_WAIT_SECONDS", 0.2)

    def supervision(*args):
        raise RuntimeError("injected: supervision")

    try:
        with monkeypatch.context() as patch:
            _hide_the_process_lists(patch)
            patch.setattr(remote_job, "_supervise", supervision)
            patch.setattr(remote_job, "_signal_session", lambda *args: set())
            run, code = _run_here(tmp_path, ["sleep", "60"], grace_seconds=0.1)
        assert _processes_of(tmp_path)
        assert "remain in the session" in _failed_wrapper(run, code, "RuntimeError")
    finally:
        _kill_escaped(tmp_path)


@pytest.mark.parametrize("subreaper", [True, False], ids=["subreaper", "without-subreaper"])
def test_a_cleanup_that_cannot_be_confirmed_is_told_in_the_reason(
    tmp_path, monkeypatch, subreaper
):
    # 다른 그룹으로 옮겨 간 자손은 두 목록이 없으면 보이지 않는다. 신호도 가지 않는다(알려진 한계).
    monkeypatch.setattr(remote_job, "KILL_WAIT_SECONDS", 0.2)
    if not subreaper:
        monkeypatch.setattr(remote_job, "_set_subreaper", lambda on: False)
    try:
        with monkeypatch.context() as patch:
            _hide_the_process_lists(patch)
            began = time.monotonic()
            run, code = _run_here(
                tmp_path, [PY, "-c", OTHER_GROUP.format(stays=False, setup="")],
                # subreaper가 아니고 첫 그룹이 비었으면 더 볼 것이 없어 유예를 기다리지 않는다.
                grace_seconds=0.1 if subreaper else 20.0,
            )
            assert time.monotonic() - began < 10.0
        assert _alive(_written_pid(run / "child"))
        reason = _failed_wrapper(run, code, "PermissionError")
        assert "could not confirm" in reason and "SIGKILL" not in reason
    finally:
        _kill_escaped(tmp_path)


def test_a_cleanup_that_itself_fails_is_not_confirmed(tmp_path, monkeypatch):
    def broken(*args):
        raise RuntimeError("injected: cleanup")

    try:
        with monkeypatch.context() as patch:
            patch.setattr(remote_job, "_supervise", broken)
            patch.setattr(remote_job, "_terminate_session", broken)
            with pytest.raises(RuntimeError, match="cleanup"):
                _run_here(tmp_path, ["sleep", "60"])
        run = tmp_path / "runs" / "r1"
        assert "could not confirm" in _failed_wrapper(run, 1, "RuntimeError")
    finally:
        _kill_escaped(tmp_path)


def test_a_wrapper_error_before_the_command_says_nothing_about_processes(tmp_path, monkeypatch):
    def broken():
        raise RuntimeError("injected: before the command")

    monkeypatch.setattr(remote_job, "_code_record", broken)
    run, code = _run_here(tmp_path, ["true"])
    assert _failed_wrapper(run, code, "RuntimeError") == ""


def test_the_limits_of_the_cleanup_are_documented():
    text = " ".join(remote_job.__doc__.split())
    assert "직접 자식 목록을 둘 다 읽지 못하면 다른 그룹으로 옮겨 간 자손에게는 신호가 가지 않는다" in text
    kept, not_kept = " ".join(remote.__doc__.split()).split("지키지 않는 것(한계):")
    assert "남아 있거나 끝났는지 확인하지 못했으면 이유에 적는다" in kept
    assert "프로세스 목록 두 가지(`/proc` 전체와 직접 자식 목록)를 모두 읽지 못하는 경우" in not_kept


def test_name_that_is_not_utf8_does_not_lose_done(start):
    run, process = start(
        _python("open(os.path.join(os.fsencode(r), b'bad\\xff'), 'wb').write(b'x')")
    )
    done = _done(run)
    assert done["status"] == "INVALID" and "bad-name=1" in done["reason"]
    assert done["irregular"] == [{"path": None, "kind": "bad-name"}]
    assert done["outputs"] == {}


# --- irregular 목록 --------------------------------------------------------------

IRREGULAR_BODY = (
    "os.symlink('a', r + '/l'); os.mkfifo(r + '/p'); open(r + '/a', 'w').write('a'); "
    "open(r + '/c\\nd', 'w').write('c'); os.symlink('..', r + '/up')"
)


def test_done_lists_what_could_not_be_counted(start):
    run, process = start(_python(IRREGULAR_BODY))
    done = _done(run)
    assert done["status"] == "INVALID"
    assert done["irregular"] == [
        {"path": "l", "kind": "link"},
        {"path": "p", "kind": "special"},
        {"path": "up", "kind": "link"},
        {"path": None, "kind": "bad-name"},
    ]
    assert done["irregular_omitted"] == 0
    assert list(done["outputs"]) == ["a"]
    for part in ("link=2", "special=1", "bad-name=1"):
        assert part in done["reason"]


def test_irregular_list_is_capped_and_the_rest_counted(start):
    run, process = start(
        _python("[os.symlink('nowhere', f'{r}/l{i:03d}') for i in range(105)]")
    )
    done = _done(run)
    assert done["status"] == "INVALID" and "link=105" in done["reason"]
    assert len(done["irregular"]) == 100 and done["irregular_omitted"] == 5
    assert done["irregular"][0] == {"path": "l000", "kind": "link"}
    assert done["irregular"][-1] == {"path": "l099", "kind": "link"}


def test_ok_done_cannot_list_irregular_entries(tmp_path):
    entry = [{"path": "l", "kind": "link"}]
    with pytest.raises(manifest.ManifestError):
        manifest.write_done(tmp_path, run_id="r1", exit_code=0, status="OK", finished_at=AT,
                            outputs={}, irregular=entry)
    assert not (tmp_path / manifest.DONE_NAME).exists()
    with pytest.raises(manifest.ManifestError):
        manifest.write_done(tmp_path, run_id="r1", exit_code=0, status="INVALID",
                            reason="x", finished_at=AT, outputs={},
                            irregular=[{"path": "../l", "kind": "link"}])
    manifest.write_done(tmp_path, run_id="r1", exit_code=0, status="INVALID", reason="x",
                        finished_at=AT, outputs={}, irregular=entry)
    assert manifest.read_done(tmp_path)["irregular"] == entry


def test_verify_outputs_reports_irregular_entries(tmp_path):
    results = tmp_path / "results"
    results.mkdir()
    (results / "l").symlink_to("nowhere")
    done = {"outputs": {}}
    assert manifest.verify_outputs(results, done)["irregular"] == [
        {"path": "l", "kind": "link"}
    ]


# --- 기대 산출물 ------------------------------------------------------------------


@pytest.mark.parametrize(
    "body, status",
    [
        ("os.makedirs(r + '/a'); open(r + '/a/m.json', 'w').write('{}')", "OK"),
        ("pass", "INVALID"),
        ("os.makedirs(r + '/a/m.json')", "INVALID"),
        ("os.makedirs(r + '/a'); os.symlink('../real', r + '/a/m.json'); "
         "open(r + '/real', 'w').write('{}')", "INVALID"),
    ],
    ids=["present", "absent", "directory", "link"],
)
def test_missing_expected_output_makes_the_run_invalid(start, body, status):
    run, process = start(_python(body), "--expect", "a/m.json")
    done = _done(run)
    assert (done["status"], done["exit_code"]) == (status, 0)
    if status == "OK":
        assert done["reason"] is None
    else:
        assert "expected output" in done["reason"]


def test_every_expected_output_must_exist(start):
    run, process = start(_python("open(r + '/a', 'w').write('a')"),
                         "--expect", "a", "--expect", "b")
    done = _done(run)
    assert done["status"] == "INVALID" and "1 of 2" in done["reason"]


def test_failed_command_stays_failed_when_output_is_missing(start):
    run, process = start(["sh", "-c", "exit 4"], "--expect", "a")
    done = _done(run)
    assert (done["status"], done["reason"]) == ("FAILED", "exit code 4")


@pytest.mark.parametrize("path", ["../x", "/nowhere/x", "a/../../x", "a//b", "", ".", "a/"])
def test_expected_output_must_be_inside_the_results_folder(tmp_path, path):
    run = tmp_path / "runs" / "r1"
    (run / "results").mkdir(parents=True)
    result = subprocess.run(
        [PY, "-m", JOB_MODULE, "run", "--run-dir", str(run), "--run-id", "r1",
         "--expect", path, "--", "true"],
        capture_output=True, text=True, timeout=60, cwd=tmp_path, check=False,
    )
    assert result.returncode == 2 and "argument --expect" in result.stderr
    assert sorted(p.name for p in run.iterdir()) == ["results"]


# --- 인자 ----------------------------------------------------------------------


def test_the_arguments_of_the_command_are_passed_as_they_are(start):
    # 되풀이와 줄임의 거부는 감싸개의 인자에만 건다. `--` 뒤는 명령의 것이다.
    given = ["--run-id", "a", "--run-id", "b", "--grace", "1", "--expect", "x", "--exp=y", "--"]
    run, process = start([*_python("import json, sys; "
                                   "json.dump(sys.argv[1:], open(r + '/argv', 'w'))"), *given],
                         "--expect", "argv")
    assert _done(run)["status"] == "OK"
    assert json.loads((run / "results" / "argv").read_text()) == given


@pytest.mark.parametrize("word", ["--expec=a b", "--grace-second=1 2", "-x"])
def test_an_unknown_option_is_not_taken_for_the_command(tmp_path, capsys, word):
    # argparse는 빈칸이 든 모르는 인자를 위치 인자로 읽는다. 그러면 줄여 쓴 인자가 명령이 된다.
    run = _empty_run(tmp_path)
    with pytest.raises(SystemExit) as stopped:
        remote_job.main(["run", "--run-dir", str(run), "--run-id", "r1", word, "--", "true"])
    assert stopped.value.code == 2 and "unrecognized arguments" in capsys.readouterr().err
    assert list(run.iterdir()) == [run / "results"]


# --- 상태 조회 ----------------------------------------------------------------


def _done_folder(tmp_path, name, run_id):
    run = tmp_path / name
    (run / "results").mkdir(parents=True)
    manifest.write_done(run, run_id=run_id, exit_code=0, status="OK", finished_at=AT,
                        outputs={})
    return run


def test_status_rejects_a_done_marker_of_another_run(tmp_path):
    state = remote_job.job_status(_done_folder(tmp_path, "r1", "r2"), tail=5)
    assert state["state"] == "invalid" and "another run" in state["reason"]


def test_status_rejects_an_unreadable_done_marker(tmp_path):
    run = tmp_path / "r1"
    run.mkdir()
    (run / "DONE").write_text("{")
    state = remote_job.job_status(run, tail=5)
    assert state["state"] == "invalid" and state["reason"]


def test_status_is_running_only_for_this_runs_own_wrapper(tmp_path, start):
    other, wrapper = start(["sleep", "60"], run_id="other")
    _wait_for((other / "pid").exists, "pid file")
    recorded = (other / "pid").read_text()
    fields = recorded.split()
    pid, started = fields[0], fields[1] if len(fields) > 1 else "0"
    assert remote_job.job_status(other, 0)["state"] == "running"

    mine = tmp_path / "runs" / "mine"
    mine.mkdir(parents=True)
    for content in (recorded, f"{pid}\n"):  # 다른 run의 pid 파일, 시작 시각이 없는 기록
        (mine / "pid").write_text(content)
        assert remote_job.job_status(mine, 0)["state"] == "lost", content
    # 같은 PID라도 시작 시각이 다르면 다른 프로세스다(PID 재사용).
    (other / "pid").write_text(f"{pid} {int(started) + 1}\n")
    assert remote_job.job_status(other, 0)["state"] == "lost"
    (other / "pid").write_text(recorded)
    assert remote_job.job_status(other, 0)["state"] == "running"


def test_status_ignores_a_live_process_that_is_not_the_wrapper(tmp_path):
    sleeper = subprocess.Popen(["sleep", "30"])
    try:
        stat = Path(f"/proc/{sleeper.pid}/stat").read_bytes()
        starttime = int(stat.rpartition(b")")[2].split()[19])
        run = tmp_path / "r1"
        run.mkdir()
        (run / "pid").write_text(f"{sleeper.pid} {starttime}\n")
        assert remote_job.job_status(run, 0)["state"] == "lost"
    finally:
        sleeper.kill()
        sleeper.wait(timeout=10)


def test_launch_reads_the_pid_from_the_pid_file_line():
    connection = remote_connection.Connection(
        host="host.example.invalid", port=22, user="runner", key_file="k",
        known_hosts="h", remote_dir="fcl-remote",
    )

    def printing(stdout):
        return lambda argv, capture: subprocess.CompletedProcess(argv, 0, stdout, "")

    launched = remote_jobs.launch(connection, printing("4242 987654\n"), "r1", ["true"])
    assert launched == 4242
    for stdout in ("", "4242\n", "4242 987654 1\n", "x y\n"):
        with pytest.raises(remote_connection.RemoteError):
            remote_jobs.launch(connection, printing(stdout), "r1", ["true"])

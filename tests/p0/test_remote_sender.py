"""원격 도구의 보내는 쪽 시험: 회수, 보고, 출력 위치, 코드 대조, bootstrap 표지, 모델 확인,
도움말.

원격 script는 이 기계의 `sh -c`로, rsync는 원격 인자를 임시 폴더 경로로 바꿔 실제 rsync로
돌린다. 네트워크와 실제 SSH는 쓰지 않는다. uv 설치·`uv sync`·환경 사실 단계는 돌리지 않고
성공한 것으로 친다(네트워크가 필요하다). 모델 내려받기는 폴더를 만드는 함수로 바꿔 넣는다.
"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import huggingface_hub
import pytest

import fcl
from fcl.runtime import manifest
from fcl.runtime.remote import cli as remote_cli
from fcl.runtime.remote import codecheck as remote_codecheck
from fcl.runtime.remote import job as remote_job
from fcl.runtime.remote import jobs as remote_jobs
from fcl.runtime.remote import models as remote_models
from tests.p0.test_env import (
    Loopback,
    Recorder,
    _connection_args,
    _finished_run,
    _git,
    _repository,
    _wait_for,
)

AT = "2026-12-23T00:00:01Z"


def _snapshot(folder):
    """폴더 아래의 모든 항목과 내용(link는 대상)."""
    entries = {}
    for directory, subdirectories, files in os.walk(folder):
        for name in subdirectories + files:
            path = Path(directory) / name
            key = path.relative_to(folder).as_posix()
            if path.is_symlink():
                entries[key] = "link:" + os.readlink(path)
            elif path.is_file():
                entries[key] = hashlib.sha256(path.read_bytes()).hexdigest()
            else:
                entries[key] = "dir"
    return entries


class Shell(Loopback):
    """`Loopback`과 같되 `capture`를 실제 runner처럼 따르고 호출을 모은다."""

    def __init__(self, home, fail=None, during_uv_sync=None):
        super().__init__(home)
        self.fail = fail
        self.during_uv_sync = during_uv_sync
        self.calls = []

    def __call__(self, argv, capture):
        self.calls.append(list(argv))
        script = argv[-1] if argv[0] == "ssh" else " ".join(argv[3:])
        if self.fail and self.fail in script:
            return subprocess.CompletedProcess(argv, 1, "", "injected failure")
        if argv[0] == "ssh":
            if "sync --locked" in script and self.during_uv_sync:
                self.during_uv_sync()
            if any(step in script for step in ("astral.sh/uv", "sync --locked",
                                               "fcl.runtime.facts")):
                return subprocess.CompletedProcess(argv, 0, "", "")
            command = ["sh", "-c", script]
        else:
            command = ["rsync"] + [
                f"{self.home}/{a.split(':', 1)[1]}" if a.startswith("runner@") else a
                for a in argv[3:]
            ]
        return subprocess.run(
            command, cwd=self.home, capture_output=capture, text=True, timeout=120, check=False
        )


# --- 회수 --------------------------------------------------------------------


@pytest.fixture
def remote(tmp_path):
    """끝난 run `r1`이 있는 원격 폴더."""
    home = tmp_path / "remote-home"
    run = home / "fcl-remote" / "runs" / "r1"
    run.mkdir(parents=True)
    _finished_run(run)
    return SimpleNamespace(
        home=home, run=run, results=tmp_path / "local", runner=Shell(home),
        args=_connection_args(tmp_path),
    )


def _fetch(remote, run_id="r1", runner=None):
    argv = ["fetch", *remote.args, "--run-id", run_id, "--results-dir", str(remote.results)]
    return remote_cli.main(argv, environ={}, runner=runner or remote.runner)


def test_fetch_keeps_the_copies_of_other_runs(remote, capsys):
    # run id로 시작하는 이름의 완료 사본들. 어느 것도 받는 자리로 쓰이면 안 된다.
    for name in ("r1.partial", "r1-2", "r1_partial", "r10"):
        folder = remote.results / name
        folder.mkdir(parents=True)
        _finished_run(folder, run_id="r10")
        (folder / "kept.txt").write_text(name)
    before = _snapshot(remote.results)
    assert _fetch(remote) == 0
    after = _snapshot(remote.results)
    assert {k: v for k, v in after.items() if k in before} == before
    added = {k.split("/")[0] for k in set(after) - set(before)}
    assert added == {".partial", "r1"}
    assert list((remote.results / ".partial").iterdir()) == []


def test_fetch_receives_into_a_folder_no_run_id_can_name(remote, capsys):
    seen = []
    real = remote.runner

    def runner(argv, capture):
        seen.append(argv[-1])
        return real(argv, capture)

    assert _fetch(remote, runner=runner) == 0
    assert seen == [f"{remote.results / '.partial' / 'r1'}/"]
    assert not manifest.is_run_id(".partial")


@pytest.mark.parametrize("where", [".partial", ".partial/r1"])
def test_fetch_refuses_a_link_in_the_receiving_place(tmp_path, remote, capsys, where):
    outside = tmp_path / "outside"
    (outside / "r1").mkdir(parents=True)
    (outside / "r1" / "mine.txt").write_text("mine")
    (outside / "mine.txt").write_text("mine")
    before = _snapshot(outside)
    link = remote.results / where
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(outside)
    assert _fetch(remote) == 1
    assert "not a folder" in capsys.readouterr().err
    assert remote.runner.calls == []
    assert _snapshot(outside) == before
    assert link.is_symlink() and not (remote.results / "r1").exists()


@pytest.mark.parametrize("where", [".partial", ".partial/r1", "r1"])
@pytest.mark.parametrize("kind", ["file", "dangling-link", "link-to-folder"])
def test_fetch_refuses_what_is_not_a_folder(tmp_path, remote, capsys, where, kind):
    target = tmp_path / "target"
    if kind == "link-to-folder":
        target.mkdir()
    path = remote.results / where
    path.parent.mkdir(parents=True, exist_ok=True)
    if kind == "file":
        path.write_text("x")
    else:
        path.symlink_to(target)
    assert _fetch(remote) == 1
    assert "not a folder" in capsys.readouterr().err
    assert remote.runner.calls == []
    assert os.path.lexists(path)
    assert target.exists() is (kind == "link-to-folder")
    assert not target.exists() or list(target.iterdir()) == []


def test_fetch_refuses_a_results_folder_that_is_a_file(remote, capsys):
    remote.results.write_text("x")
    assert _fetch(remote) == 1
    assert "error:" in capsys.readouterr().err
    assert remote.runner.calls == []


def test_fetch_resumes_an_interrupted_copy(remote, capsys):
    staging = remote.results / ".partial" / "r1"
    (staging / "results" / "sub").mkdir(parents=True)
    (staging / "results" / "a.json").write_text("half")
    (staging / "results" / "stray").write_text("not in the remote run")
    complete = staging / "results" / "sub" / "b.txt"  # 앞서 다 받은 파일
    complete.write_text("b")
    inode = complete.stat().st_ino
    assert _fetch(remote) == 0
    assert not staging.exists()
    assert (remote.results / "r1" / "results" / "a.json").read_text() == "{}"
    assert not (remote.results / "r1" / "results" / "stray").exists()
    # 내용이 같은 파일은 다시 받지 않는다(다시 받으면 새 파일로 바뀐다).
    assert (remote.results / "r1" / "results" / "sub" / "b.txt").stat().st_ino == inode


def _leave_old_copy(remote, with_done):
    """`.partial/r1`에 같은 run id의 옛 결과 파일과, 원하면 옛 `DONE`을 남긴다.

    옛 파일은 원본과 크기·수정 시각이 같고 내용만 다르다. 인스턴스를 다시 만들고 같은
    run id를 다시 쓴 뒤의 모양이다. 옛 `DONE`은 옛 결과 파일과 서로 맞는다.
    """
    staging = remote.results / ".partial" / "r1"
    shutil.copytree(remote.run / "results", staging / "results")
    (staging / "results" / "a.json").write_text("[]")  # 원본은 "{}"
    old_files = ["results/a.json"]
    if with_done:
        outputs, _ = manifest.hash_outputs(staging / "results")
        manifest.write_done(staging, run_id="r1", exit_code=0, status="OK",
                            finished_at=AT, outputs=outputs)
        old_files.append("DONE")
    for name in old_files:
        original = (remote.run / name).stat()
        os.utime(staging / name, ns=(original.st_atime_ns, original.st_mtime_ns))
        # 시험의 전제.
        left = (staging / name).stat()
        assert (left.st_size, left.st_mtime_ns) == (original.st_size, original.st_mtime_ns)
        assert (staging / name).read_bytes() != (remote.run / name).read_bytes()


@pytest.mark.parametrize(
    "with_done", [True, False], ids=["old-done-and-result", "old-result-only"]
)
def test_fetch_replaces_old_files_that_have_the_same_size_and_time(remote, capsys, with_done):
    _leave_old_copy(remote, with_done)
    assert _fetch(remote) == 0
    final = remote.results / "r1"
    assert (final / "results" / "a.json").read_bytes() == b"{}"
    assert (final / "DONE").read_bytes() == (remote.run / "DONE").read_bytes()
    assert _snapshot(final) == _snapshot(remote.run)


# --- `DONE`은 일반 파일만 읽는다 ------------------------------------------------


def _replace_done(run, kind, keep):
    """`run`의 정상 `DONE`을 `keep`으로 옮기고 그 자리에 일반 파일이 아닌 것을 둔다."""
    record = keep / "record"
    shutil.move(run / "DONE", record)
    path = run / "DONE"
    if kind == "link":
        path.symlink_to(record)
    elif kind == "dangling-link":
        path.symlink_to(keep / "no-such-file")
    elif kind == "folder":
        path.mkdir()
    else:
        os.mkfifo(path)
    return record


NOT_FILES = ["link", "dangling-link", "folder", "fifo"]


@pytest.mark.parametrize("kind", NOT_FILES)
def test_check_fetched_reads_done_only_if_it_is_a_regular_file(tmp_path, kind):
    run = tmp_path / "run"
    run.mkdir()
    _finished_run(run)
    _replace_done(run, kind, tmp_path)
    report = remote_jobs.check_fetched(run, "r1")
    assert report["copy_ok"] is False and report["run_status"] is None
    assert "regular file" in report["problem"]


@pytest.mark.parametrize("kind", NOT_FILES)
def test_status_calls_a_done_that_is_not_a_regular_file_invalid(tmp_path, kind):
    run = tmp_path / "r1"
    run.mkdir()
    _finished_run(run)
    _replace_done(run, kind, tmp_path)
    # 따라가서 읽으면 fifo에서 멈춘다. 따로 띄우고 시간을 건다.
    result = subprocess.run(
        [sys.executable, "-m", "fcl.runtime.remote.job", "status", "--run-dir", str(run)],
        capture_output=True, text=True, timeout=30, check=True,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    state = json.loads(result.stdout)
    assert state["state"] == "invalid" and state["reason"]
    assert "status" not in state and "exit_code" not in state


def test_fetch_does_not_follow_a_link_named_done(tmp_path, remote, capsys):
    # 원격의 `DONE`이 link면 rsync는 받지 않고, 임시 사본에 있던 `DONE` link도 지우지 않는다.
    outside = tmp_path / "outside" / "DONE"
    outside.parent.mkdir()
    outside.write_bytes((remote.run / "DONE").read_bytes())  # 정상 기록
    (remote.run / "DONE").unlink()
    (remote.run / "DONE").symlink_to(remote.home / "elsewhere")
    staging = remote.results / ".partial" / "r1"
    staging.mkdir(parents=True)
    (staging / "DONE").symlink_to(outside)
    before = outside.read_bytes(), outside.stat().st_mtime_ns
    assert _fetch(remote) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["copy_ok"] is False and report["run_status"] is None
    assert "regular file" in report["problem"]
    assert (staging / "DONE").is_symlink()  # 전송이 link를 남긴 경우를 본 것이다
    assert not (remote.results / "r1").exists()
    assert (outside.read_bytes(), outside.stat().st_mtime_ns) == before


# --- 완료 기록의 일관성 ----------------------------------------------------------


def _edit_done(run, **changes):
    """`DONE`을 손으로 고친다. 쓰는 쪽의 검사를 지나지 않는다."""
    path = run / "DONE"
    record = {**json.loads(path.read_text()), **changes}
    path.write_text(json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n")


def test_a_done_that_says_ok_with_a_failing_exit_code_is_refused(remote, capsys):
    _edit_done(remote.run, exit_code=7)
    assert _fetch(remote) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["copy_ok"] is False and report["run_status"] is None and report["problem"]
    assert not (remote.results / "r1").exists()
    state = remote_job.job_status(remote.run, 0)
    assert state["state"] == "invalid" and "status" not in state


def test_a_run_stopped_by_a_signal_with_exit_code_0_is_fetched_as_failed(remote, capsys):
    _edit_done(remote.run, status="FAILED", reason="terminated by signal 15", exit_code=0)
    assert _fetch(remote) == 3
    report = json.loads(capsys.readouterr().out)
    assert report["copy_ok"] is True and report["run_status"] == "FAILED"
    assert remote_job.job_status(remote.results / "r1", 0)["state"] == "done"


def test_fetch_does_not_write_through_a_link_inside_the_receiving_folder(
    tmp_path, remote, capsys
):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "mine.txt").write_text("mine")
    staging = remote.results / ".partial" / "r1"
    staging.mkdir(parents=True)
    (staging / "results").symlink_to(outside)
    before = _snapshot(outside)
    assert _fetch(remote) == 0
    assert _snapshot(outside) == before
    assert not (remote.results / "r1" / "results").is_symlink()


def _end_as(remote, status, reason):
    """원격 `DONE`을 `status`로 다시 쓴다."""
    outputs = manifest.read_done(remote.run)["outputs"]
    (remote.run / "DONE").unlink()
    manifest.write_done(
        remote.run, run_id="r1", exit_code=0 if status != "FAILED" else 3, status=status,
        reason=reason, finished_at=AT, outputs=outputs,
    )


@pytest.mark.parametrize(
    "status, reason, code",
    [("OK", None, 0), ("FAILED", "exit code 3", 3), ("INVALID", "expected output is missing", 3)],
)
def test_fetch_report_separates_the_copy_from_the_run(remote, capsys, status, reason, code):
    _end_as(remote, status, reason)
    assert _fetch(remote) == code
    output = capsys.readouterr()
    report = json.loads(output.out)
    assert report["copy_ok"] is True and report["run_status"] == status
    assert report["reason"] == reason
    assert report["irregular"] == [] and report["irregular_omitted"] == 0
    assert "ok" not in report and "status" not in report
    assert report["path"] == str(remote.results / "r1")
    assert (remote.results / "r1" / "DONE").is_file()
    assert (status in output.err) is (status != "OK")


@pytest.mark.parametrize(
    "damage, run_status",
    [
        (lambda run: (run / "results" / "a.json").write_text("changed"), "OK"),
        (lambda run: (run / "results" / "a.json").unlink(), "OK"),
        (lambda run: (run / "DONE").unlink(), None),
        (lambda run: (run / "DONE").write_text("{"), None),
    ],
)
def test_fetch_exits_1_when_the_copy_differs_or_there_is_no_done(
    remote, capsys, damage, run_status
):
    damage(remote.run)
    assert _fetch(remote) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["copy_ok"] is False and report["run_status"] == run_status
    assert report["path"] == str(remote.results / ".partial" / "r1")
    assert not (remote.results / "r1").exists()


def test_fetch_exits_1_when_the_copy_of_a_failed_run_differs(remote, capsys):
    _end_as(remote, "FAILED", "exit code 3")
    (remote.run / "results" / "a.json").write_text("changed")
    assert _fetch(remote) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["copy_ok"] is False and report["run_status"] == "FAILED"


def test_fetch_exits_1_when_the_transfer_fails(remote, capsys):
    assert _fetch(remote, run_id="nothing-here") == 1
    assert "fetch failed with exit code" in capsys.readouterr().err


def test_fetch_argument_error_exits_2(remote, capsys):
    assert _fetch(remote, run_id="../r1") == 2
    with pytest.raises(SystemExit) as stopped:
        remote_cli.main(["fetch", "--no-such-option"], environ={})
    assert stopped.value.code == 2


def _help(command, capsys):
    with pytest.raises(SystemExit) as stopped:
        remote_cli.main([command, "--help"])
    assert stopped.value.code == 0
    return " ".join(capsys.readouterr().out.split())


def test_fetch_help_lists_the_exit_codes(capsys):
    text = _help("fetch", capsys)
    for part in ("exit code", "0: the copy matches DONE and the run is OK",
                 "3: the copy matches DONE but the run is not OK",
                 "1: the copy does not match DONE or there is no DONE",
                 "2: bad arguments", "copy_ok", "run_status"):
        assert part in text, part


# --- 인스턴스 (bootstrap부터) -------------------------------------------------


@pytest.fixture
def instance(tmp_path):
    """cli의 bootstrap을 끝낸 가짜 인스턴스. 코드에는 추적 link 하나가 있다."""
    package = Path(fcl.__file__).parent
    files = {
        f"fcl/{path.relative_to(package).as_posix()}": path.read_text(encoding="utf-8")
        for path in package.rglob("*.py")
    }
    repo, _ = _repository(tmp_path, files)
    (repo / "link.py").symlink_to("fcl/__init__.py")
    _git(repo, "add", "link.py")
    _git(repo, "commit", "-q", "-m", "link")
    home = tmp_path / "remote-home"
    root = home / "fcl-remote"
    python = root / "venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n')
    python.chmod(0o755)
    made = SimpleNamespace(
        home=home, root=root, repo=repo, args=_connection_args(tmp_path), runner=Shell(home),
    )
    assert _bootstrap(made) == 0
    made.commit = (root / "current").resolve().name
    made.code = root / "code" / made.commit
    return made


def _bootstrap(instance, runner=None, variant="cpu"):
    argv = ["bootstrap", *instance.args, "--variant", variant, "--repo", str(instance.repo)]
    return remote_cli.main(argv, environ={}, runner=runner or instance.runner)


def _run(instance, run_id, *command, expect=()):
    argv = ["run", *instance.args, "--run-id", run_id]
    for path in expect:
        argv += ["--expect", path]
    return remote_cli.main([*argv, "--", *command], environ={}, runner=instance.runner)


def _done(instance, run_id):
    run = instance.root / "runs" / run_id
    _wait_for(run / "DONE")
    return manifest.read_done(run)


def _refused(instance, capsys, run_id="refused"):
    capsys.readouterr()
    code = _run(instance, run_id, "true")
    run = instance.root / "runs" / run_id
    if code == 0:  # 거부했어야 하는 run이 떴다. 끝을 기다려 프로세스를 남기지 않는다.
        _wait_for(run / "DONE")
    assert code == 1
    assert not run.exists()
    return capsys.readouterr().err


def test_a_bootstrapped_instance_runs_and_the_result_is_fetched(tmp_path, instance, capsys):
    assert _run(instance, "good", "sh", "-c", 'echo y > "$FCL_RESULTS_DIR/y"') == 0
    assert _done(instance, "good")["status"] == "OK"
    capsys.readouterr()
    results = tmp_path / "back"
    argv = ["fetch", *instance.args, "--run-id", "good", "--results-dir", str(results)]
    assert remote_cli.main(argv, environ={}, runner=instance.runner) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["copy_ok"] is True and report["run_status"] == "OK" and report["files"] == 1
    copied = (results / "good" / "results" / "y").read_bytes()
    assert hashlib.sha256(copied).hexdigest() == hashlib.sha256(b"y\n").hexdigest()


def test_fetch_of_results_with_a_link_over_real_rsync(tmp_path, instance, capfd):
    command = 'echo a > "$FCL_RESULTS_DIR/a"; ln -s a "$FCL_RESULTS_DIR/l"'
    assert _run(instance, "linked", "sh", "-c", command) == 0
    assert _done(instance, "linked")["status"] == "INVALID"
    capfd.readouterr()
    results = tmp_path / "back"
    argv = ["fetch", *instance.args, "--run-id", "linked", "--results-dir", str(results)]
    assert remote_cli.main(argv, environ={}, runner=instance.runner) == 3
    # rsync의 출력이 stdout의 JSON 보고에 섞이면 안 된다.
    report = json.loads(capfd.readouterr().out)
    assert report["copy_ok"] is True and report["run_status"] == "INVALID"
    assert report["irregular"] == [{"path": "l", "kind": "link"}]
    assert report["copy_irregular"] == []
    assert (results / "linked" / "results" / "a").read_text() == "a\n"
    assert not os.path.lexists(results / "linked" / "results" / "l")


# --- 출력 위치의 약속 -----------------------------------------------------------


def test_run_help_says_where_results_must_go(capsys):
    text = _help("run", capsys)
    for part in ("$FCL_RESULTS_DIR", "are not fetched", "--expect"):
        assert part in text, part


def test_run_passes_expect_to_the_wrapper(tmp_path, capsys):
    recorder = Recorder(stdout="1 2\n")
    argv = ["run", *_connection_args(tmp_path), "--run-id", "r1", "--expect", "out.json",
            "--expect", "sub/a b;$x", "--expect=-dash", "--", "python", "x.py", "--expect", "no"]
    assert remote_cli.main(argv, environ={}, runner=recorder) == 0
    script = recorder.calls[0][-1]
    wrapper = script[script.index("fcl.runtime.remote.job run"):]
    before = wrapper[: wrapper.index(" -- ")]
    for path in ("out.json", "sub/a b;$x", "-dash"):
        assert shlex.quote("--expect=" + path) in before, path
    assert before.count("--expect=") == 3
    assert shlex.join(["python", "x.py", "--expect", "no"]) in wrapper


@pytest.mark.parametrize("path", ["", "../x", "/abs", "a//b", "a\nb"])
def test_run_refuses_an_expect_path_outside_the_results_folder(tmp_path, capsys, path):
    recorder = Recorder(stdout="1 2\n")
    argv = ["run", *_connection_args(tmp_path), "--run-id", "r1", f"--expect={path}",
            "--", "true"]
    assert remote_cli.main(argv, environ={}, runner=recorder) == 2
    assert "--expect" in capsys.readouterr().err
    assert recorder.calls == []


def test_a_missing_expected_output_makes_the_remote_run_invalid(instance, capsys):
    assert _run(instance, "short", "true", expect=["out.json"]) == 0
    done = _done(instance, "short")
    assert done["status"] == "INVALID" and "expected output is missing" in done["reason"]


# --- 코드 대조 ------------------------------------------------------------------


def _replace_with_link(path, target):
    path.unlink()
    path.symlink_to(target)


def _copy_then_link(tmp, code):
    """같은 내용을 가리키는 link로 바꾼다. sha256sum은 통과하지만 코드가 바뀌었다."""
    copy = tmp / "copy.py"
    copy.write_bytes((code / "fcl" / "__init__.py").read_bytes())
    _replace_with_link(code / "fcl" / "__init__.py", copy)


CODE_CHANGES = {
    "file-changed": lambda tmp, code: (code / "fcl" / "__init__.py").write_text("x = 1\n"),
    "file-removed": lambda tmp, code: (code / "fcl" / "__init__.py").unlink(),
    "file-to-link": _copy_then_link,
    "link-target": lambda tmp, code: _replace_with_link(code / "link.py", "fcl/__main__.py"),
    "link-to-file": lambda tmp, code: (
        (code / "link.py").unlink(), (code / "link.py").write_text("x = 1\n")),
    "file-added": lambda tmp, code: (code / "extra.txt").write_text("x"),
    "module-added": lambda tmp, code: (code / "fcl" / "runtime" / "extra.py").write_text("x"),
    "link-added": lambda tmp, code: (code / "other").symlink_to("fcl"),
    "record-removed": lambda tmp, code: (code / "SYNC.json").unlink(),
    "record-broken": lambda tmp, code: (code / "SYNC.json").write_text("{"),
    "record-without-commit": lambda tmp, code: (code / "SYNC.json").write_text("{}"),
    "record-edited": lambda tmp, code: (code / "SYNC.json").write_text(
        (code / "SYNC.json").read_text().replace('"content_sha256": "', '"content_sha256": "0')),
}


@pytest.mark.parametrize("change", CODE_CHANGES.values(), ids=CODE_CHANGES.keys())
def test_run_refuses_a_code_folder_that_differs_from_its_record(
    tmp_path, instance, capsys, change
):
    change(tmp_path, instance.code)
    error = _refused(instance, capsys)
    assert "code check failed" in error or "SYNC.json" in error


def _wrapper(tmp_path, monkeypatch, record, files=None, links=None):
    code = tmp_path / "code"
    code.mkdir()
    for name, text in (files or {}).items():
        (code / name).write_text(text)
    for name, target in (links or {}).items():
        (code / name).symlink_to(target)
    if record is not None:
        (code / "SYNC.json").write_text(record)
    monkeypatch.chdir(code)
    run = tmp_path.resolve() / "runs" / "r1"
    (run / "results").mkdir(parents=True)
    started = run / "started"
    return run, started, remote_job.run_job(run, "r1", ["touch", str(started)])


@pytest.mark.parametrize(
    "record",
    [None, "{", "{}", "[]", '{"commit": "abc", "content_sha256": "def"}',
     json.dumps({"commit": "a" * 40}), json.dumps({"commit": 1, "content_sha256": 2})],
    ids=["missing", "broken", "empty", "list", "short", "no-hash", "numbers"],
)
def test_wrapper_does_not_start_without_the_code_commit_and_hash(
    tmp_path, monkeypatch, capsys, record
):
    run, started, code = _wrapper(tmp_path, monkeypatch, record)
    assert code == 1 and not started.exists()
    done = manifest.read_done(run)
    assert done["status"] == "FAILED" and "SYNC.json" in done["reason"]
    assert "SYNC.json" in capsys.readouterr().err


def test_wrapper_starts_with_a_readable_record(tmp_path, monkeypatch):
    files, links = {"a.py": "x = 1\n"}, {"link.py": "a.py"}
    hashes = {name: hashlib.sha256(text.encode()).hexdigest() for name, text in files.items()}
    content = remote_codecheck.content_sha256(hashes, links)
    record = json.dumps({
        "schema_version": remote_codecheck.SYNC_SCHEMA_VERSION, "commit": "a" * 40,
        "content_sha256": content, "files": hashes, "links": links,
    })
    run, started, code = _wrapper(tmp_path, monkeypatch, record, files, links)
    assert code == 0 and started.exists()
    start = json.loads((run / "events.jsonl").read_text().splitlines()[0])
    assert start["code_commit"] == "a" * 40 and start["code_content_sha256"] == content


# --- bootstrap 성공 표지 ----------------------------------------------------------


def _marker(instance):
    return json.loads((instance.root / "ready.json").read_text())


def test_bootstrap_leaves_a_marker_for_its_commit_and_variant(instance, capsys):
    marker = _marker(instance)
    assert marker["commit"] == instance.commit and marker["variant"] == "cpu"
    assert marker["finished_at"].endswith("Z")
    assert _bootstrap(instance, variant="cu128") == 0
    assert _marker(instance)["variant"] == "cu128"


@pytest.mark.parametrize(
    "fail",
    ["files.from0", "SYNC.sha256", "sha256sum --quiet -c", "astral.sh/uv", "sync --locked",
     "fcl.runtime.facts", "codecheck"],
    ids=["sync-files", "sync-record", "verify", "install-uv", "uv-sync", "facts", "activate"],
)
def test_run_is_refused_after_a_bootstrap_that_failed_midway(instance, capsys, fail):
    assert _bootstrap(instance, Shell(instance.home, fail=fail)) == 1
    assert not (instance.root / "ready.json").exists()
    assert "bootstrap" in _refused(instance, capsys)
    # 다시 끝까지 하면 돈다.
    assert _bootstrap(instance) == 0
    assert _run(instance, "again", "true") == 0
    assert _done(instance, "again")["status"] == "OK"


def test_run_is_refused_without_the_marker(instance, capsys):
    (instance.root / "ready.json").unlink()
    assert "bootstrap" in _refused(instance, capsys)


def test_run_is_refused_when_current_is_another_commit_than_the_marker(instance, capsys):
    path = instance.root / "ready.json"
    path.write_text(path.read_text().replace(instance.commit, "0" * 40))
    assert "commit" in _refused(instance, capsys)


def test_bootstrap_does_not_mark_a_code_folder_that_differs(instance, capsys):
    # 설치 단계가 코드 폴더에 파일을 만들면 run이 늘 거부되므로 bootstrap이 먼저 알린다.
    added = instance.code / "built.txt"
    runner = Shell(instance.home, during_uv_sync=lambda: added.write_text("x"))
    assert _bootstrap(instance, runner) == 1
    assert not (instance.root / "ready.json").exists()


def test_bootstrap_again_replaces_a_code_folder_with_extra_files(instance, capsys):
    (instance.code / "left-by-a-job.txt").write_text("keep me")
    assert "code check failed" in _refused(instance, capsys)
    assert _bootstrap(instance) == 0
    assert _run(instance, "after", "true") == 0
    assert _done(instance, "after")["status"] == "OK"
    # 앞의 폴더는 지우지 않고 옮겨 둔다.
    (kept,) = (instance.root / "code-old").glob("*/*/left-by-a-job.txt")
    assert kept.read_text() == "keep me"


def test_bootstrap_of_a_new_commit_moves_the_marker(instance, capsys):
    (instance.repo / "more.py").write_text("MORE = 1\n")
    _git(instance.repo, "add", "more.py")
    _git(instance.repo, "commit", "-q", "-m", "more")
    assert _bootstrap(instance) == 0
    assert _marker(instance)["commit"] != instance.commit
    assert (instance.root / "current").resolve().name == _marker(instance)["commit"]
    assert _run(instance, "new", "true") == 0
    assert _done(instance, "new")["status"] == "OK"


def _write_marker(instance, record):
    (instance.root / "ready.json").write_text(json.dumps(record))


def _without(record, key):
    return {name: value for name, value in record.items() if name != key}


# 정상 표지에서 하나씩 어긋난 것. 코드 폴더와 commit은 그대로 맞다.
BAD_MARKERS = {
    "commit-only": lambda good: {"commit": good["commit"]},
    "no-variant": lambda good: _without(good, "variant"),
    "unknown-variant": lambda good: {**good, "variant": "cu999"},
    "variant-not-text": lambda good: {**good, "variant": ["cpu"]},
    "no-finished-at": lambda good: _without(good, "finished_at"),
    "finished-at-null": lambda good: {**good, "finished_at": None},
    "finished-at-number": lambda good: {**good, "finished_at": 1},
    "finished-at-with-offset": lambda good: {**good, "finished_at": "2026-12-23T00:00:01+09:00"},
    "finished-at-without-zone": lambda good: {**good, "finished_at": "2026-12-23T00:00:01"},
    "finished-at-with-newline": lambda good: {**good, "finished_at": AT + "\n"},
    "not-an-object": lambda good: [good["commit"]],
}


@pytest.mark.parametrize("change", BAD_MARKERS.values(), ids=BAD_MARKERS.keys())
def test_run_is_refused_with_an_incomplete_marker(instance, capsys, change):
    _write_marker(instance, change(_marker(instance)))
    assert "marker" in _refused(instance, capsys)


@pytest.mark.parametrize("variant", ["cpu", "cu128"])
def test_the_marker_bootstrap_writes_passes_the_code_check(instance, capsys, variant):
    # 쓰는 쪽(bootstrap의 마지막 단계)의 실제 script가 만든 표지를 읽는 쪽이 받는다.
    assert _bootstrap(instance, variant=variant) == 0
    assert _marker(instance)["variant"] == variant
    remote_codecheck.check(instance.code, instance.root / "ready.json")
    # 손으로 쓴 온전한 표지도 통과한다.
    _write_marker(instance, {"commit": instance.commit, "variant": variant, "finished_at": AT})
    remote_codecheck.check(instance.code, instance.root / "ready.json")


# --- 도움말 --------------------------------------------------------------------


def test_bootstrap_help_says_one_at_a_time(capsys):
    assert "한 원격 작업 폴더에 준비는 한 번에 하나" in _help("bootstrap", capsys)


def test_fetch_help_says_the_transfer_compares_contents(capsys):
    text = _help("fetch", capsys)
    for part in ("compares files by content", "--checksum",
                 "3: the copy matches DONE but the run is not OK"):
        assert part in text, part


# --- 모델 받기의 완전성 ------------------------------------------------------------

REVISION = "c" * 40
SPEC = f"example-org/example-model@{REVISION}"
RECORD = f"example-org--example-model@{REVISION}.json"
INDEX = "model.safetensors.index.json"
SHARDS = ["model-00001-of-00002.safetensors", "model-00002-of-00002.safetensors"]


def _index(*names):
    return json.dumps({"weight_map": {f"layer.{i}": name for i, name in enumerate(names)}})


def _download_function(tmp_path, files):
    def snapshot_download(repo_id, revision, allow_patterns):
        snapshot = tmp_path / "snapshots" / revision
        snapshot.mkdir(parents=True, exist_ok=True)
        for name, text in files.items():
            (snapshot / name).parent.mkdir(parents=True, exist_ok=True)
            (snapshot / name).write_text(text)
        return str(snapshot)

    return snapshot_download


INCOMPLETE = {
    "config-only": ({"config.json": "{}"}, ["tokenizer.json", "safetensors"]),
    "no-config": ({"tokenizer.json": "{}", "model.safetensors": "w"}, ["config.json"]),
    "no-tokenizer": (
        {"config.json": "{}", "model.safetensors": "w", "tokenizer_config.json": "{}"},
        ["tokenizer.json", "tokenizer.model"]),
    "no-weights": ({"config.json": "{}", "tokenizer.json": "{}"}, ["safetensors"]),
    "other-format-only": (
        {"config.json": "{}", "tokenizer.json": "{}", "pytorch_model.bin": "w"}, ["safetensors"]),
    "shard-missing": (
        {"config.json": "{}", "tokenizer.json": "{}", INDEX: _index(*SHARDS), SHARDS[0]: "w"},
        [SHARDS[1]]),
    "index-broken": (
        {"config.json": "{}", "tokenizer.json": "{}", INDEX: "{", SHARDS[0]: "w"}, [INDEX]),
    "index-empty": (
        {"config.json": "{}", "tokenizer.json": "{}", INDEX: "{}", SHARDS[0]: "w"}, [INDEX]),
}


def _with_index(name, **extra):
    """색인이 `name`을 조각으로 가리키는, 다른 것은 다 있는 모델."""
    files = {"config.json": "{}", "tokenizer.json": "{}", "model.safetensors": "w"}
    return {**files, INDEX: _index("model.safetensors", name), **extra}


# 조각 이름은 snapshot 바로 아래의 `.safetensors` 파일 이름이어야 한다. 가리키는 파일은
# 있으므로 「있다」만 보면 통과한다. `../x`는 snapshot의 상위 폴더에 쓰인다.
INCOMPLETE.update({
    "shard-in-parent-folder": (
        _with_index("../outside.safetensors", **{"../outside.safetensors": "w"}),
        [INDEX, "../outside.safetensors"]),
    "shard-in-subfolder": (
        _with_index("sub/x.safetensors", **{"sub/x.safetensors": "w"}),
        [INDEX, "sub/x.safetensors"]),
    "shard-with-backslash": (
        _with_index("a\\b.safetensors", **{"a\\b.safetensors": "w"}), [INDEX]),
    "shard-is-config": (_with_index("config.json"), [INDEX, "config.json"]),
    "shard-other-extension": (
        _with_index("model.bin", **{"model.bin": "w"}), [INDEX, "model.bin"]),
    "shard-is-this-folder": (_with_index("."), [INDEX]),
    "shard-is-parent-folder": (_with_index(".."), [INDEX]),
    "shard-is-not-text": (_with_index(1), [INDEX]),
})


@pytest.mark.parametrize("files, named", INCOMPLETE.values(), ids=INCOMPLETE.keys())
def test_incomplete_model_is_refused_without_a_hash_record(tmp_path, files, named):
    out = tmp_path / "out"
    out.mkdir()
    (out / RECORD).write_text("{}")  # 앞선 bootstrap이 남긴 목록도 남지 않아야 한다.
    with pytest.raises(RuntimeError) as caught:
        remote_models.download(
            SPEC, ["*"], out, _download_function(tmp_path, files)
        )
    for name in named:
        assert name in str(caught.value), name
    assert list(out.iterdir()) == []


@pytest.mark.parametrize(
    "files",
    [
        {"config.json": "{}", "tokenizer.json": "{}", "model.safetensors": "w"},
        {"config.json": "{}", "tokenizer.model": "t", "model.safetensors": "w"},
        {"config.json": "{}", "tokenizer.json": "{}", INDEX: _index(*SHARDS),
         SHARDS[0]: "w", SHARDS[1]: "w"},
    ],
    ids=["tokenizer-json", "tokenizer-model", "sharded"],
)
def test_complete_model_is_recorded(tmp_path, files):
    out = remote_models.download(SPEC, ["*"], tmp_path, _download_function(tmp_path, files))
    assert sorted(json.loads(out.read_text())["files"]) == sorted(files)


def test_a_shard_named_by_an_absolute_path_is_refused(tmp_path):
    outside = tmp_path / "outside.safetensors"
    outside.write_text("w")
    download = _download_function(tmp_path, _with_index(str(outside)))
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(RuntimeError, match=INDEX):
        remote_models.download(SPEC, ["*"], out, download)
    assert list(out.iterdir()) == []


def test_a_shard_that_is_not_in_the_hash_list_is_refused(tmp_path, monkeypatch):
    # 조각이 snapshot에 있어도 hash 목록에서 빠지면 목록을 남기지 않는다(빠짐을 주입한다).
    real = remote_models.hash_snapshot

    def without_the_second_shard(snapshot):
        files = real(snapshot)
        del files[SHARDS[1]]
        return files

    monkeypatch.setattr(remote_models, "hash_snapshot", without_the_second_shard)
    files = {"config.json": "{}", "tokenizer.json": "{}", INDEX: _index(*SHARDS),
             SHARDS[0]: "w", SHARDS[1]: "w"}
    out = tmp_path / "out"
    out.mkdir()
    (out / RECORD).write_text("{}")
    with pytest.raises(RuntimeError) as caught:
        remote_models.download(SPEC, ["*"], out, _download_function(tmp_path, files))
    assert SHARDS[1] in str(caught.value)
    assert list(out.iterdir()) == []


def test_models_command_fails_and_says_what_is_missing(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(
        huggingface_hub, "snapshot_download",
        _download_function(tmp_path, {"config.json": "{}"}),
    )
    out = tmp_path / "out"
    out.mkdir()
    assert remote_models.main(["--out-dir", str(out), "--model", SPEC]) == 1
    error = capsys.readouterr().err
    assert "tokenizer" in error and "safetensors" in error
    assert list(out.iterdir()) == []

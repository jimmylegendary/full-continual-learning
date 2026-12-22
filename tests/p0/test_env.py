"""공용 환경의 시험(네트워크와 실제 SSH 없이 돈다)."""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest
import torch
import transformers
from huggingface_hub import constants as hf_constants

import fcl
from fcl.runtime import facts, manifest
from fcl.runtime.remote import bootstrap as remote_bootstrap
from fcl.runtime.remote import cli as remote_cli
from fcl.runtime.remote import connection as remote_connection
from fcl.runtime.remote import models as remote_models

# 시험 모듈을 불러온 시점의 값. 격리가 fixture에서만 걸리면 여기서 실제 사용자 환경이 보인다.
_ENV_AT_IMPORT = dict(os.environ)
_HF_HOME_CONSTANT_AT_IMPORT = hf_constants.HF_HOME

VENV_BIN = Path(sys.executable).parent


def test_package_and_version():
    assert fcl.__version__.startswith("0.")


def test_python_and_torch_are_the_cpu_variant():
    assert sys.version_info[:2] == (3, 12)
    assert torch.version.cuda is None
    assert torch.cuda.is_available() is False
    assert torch.__version__.startswith("2.9.1")
    assert transformers.__version__ == "4.57.6"


def test_isolation_is_applied_before_test_modules_import_libraries():
    root = _ENV_AT_IMPORT["FCL_TEST_ISOLATION_ROOT"]
    assert Path(root).parent == Path(tempfile.gettempdir())
    for name in ("HOME", "XDG_CACHE_HOME", "HF_HOME"):
        assert _ENV_AT_IMPORT[name].startswith(root + os.sep), name
    assert _ENV_AT_IMPORT["HF_HUB_OFFLINE"] == "1"
    assert _ENV_AT_IMPORT["TRANSFORMERS_OFFLINE"] == "1"
    # huggingface_hub는 import 시점에 경로를 상수로 굳힌다.
    assert _HF_HOME_CONSTANT_AT_IMPORT.startswith(root + os.sep)
    assert hf_constants.HF_HUB_OFFLINE is True
    assert str(Path.home()).startswith(root + os.sep)


@pytest.mark.parametrize("command", ["fcl", "fcl-runtime", "fcl-eval"])
@pytest.mark.parametrize("args", [[], ["--help"]])
def test_console_script_places_exit_2_with_notice(command, args):
    result = subprocess.run(
        [str(VENV_BIN / command), *args], capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 2
    assert "아직 구현되지 않았다" in result.stderr
    assert result.stdout == ""


# --- run manifest와 DONE -----------------------------------------------------

H = "a" * 64
COMMIT = "b" * 40

FACTS = {
    "os": {"pretty_name": "Example Linux 1"},
    "cpu_model": "Example CPU w/ Graphics @ 2.00GHz",
    "cpu_count": 16,
    "memory_total_bytes": 1,
    "libraries": {"python": "3.12.3", "torch": "2.9.1+cpu", "transformers": "4.57.6",
                  "safetensors": "0.6.2"},
    "torch": {"cuda_build": None, "cuda_available": False},
    "gpus": [],
    "gpu_driver": None,
}


def _manifest(**overrides):
    arguments = dict(
        run_id="run-0001",
        created_at="2026-12-23T00:00:00Z",
        code={"commit": COMMIT, "dirty": False, "diff_sha256": None},
        environment=manifest.environment_record(
            facts=FACTS, lock_sha256=H, environ={"PYTHONHASHSEED": "0"},
            argv=["session", "start", "--arm", "ctx-full"], threads=8,
        ),
        model={
            "id": "example-org/example-model",
            "revision": COMMIT,
            "files": {"model.safetensors": H},
            "tokenizer_sha256": H,
            "chat_template_sha256": None,
            "dtype": "float32",
            "quantization": None,
        },
        data={"generator_version": "g1", "world_sha256": H, "split_id": "dev",
              "question_subset_id": None, "seal_manifest_sha256": None},
        world_seed=11, init_seed=None, order_seed=None, sample_seed=None, harness_seed=13,
        decode={"strategy": "greedy", "temperature": 0, "top_k": 1, "max_new_tokens": 32,
                "stop_token_ids": [2]},
        harness={"served_context_w": 8192, "batch_composition": None, "question_batch": 1,
                 "piece_group_size": None},
        group="transformer",
        arm="ctx-full",
        budget={"tokens": None, "steps": None, "wall_seconds": None, "flops": None},
        inputs={"world/stream.jsonl": H},
    )
    arguments.update(overrides)
    return manifest.build_manifest(**arguments)


def test_manifest_is_written_sealed_and_read(tmp_path):
    built = _manifest()
    sealed = manifest.write_manifest(tmp_path, built)
    path = tmp_path / manifest.MANIFEST_NAME
    assert sealed == hashlib.sha256(path.read_bytes()).hexdigest()
    assert manifest.read_manifest(tmp_path, sealed) == built
    # 봉인 뒤에는 다시 쓰지 못한다.
    with pytest.raises(FileExistsError):
        manifest.write_manifest(tmp_path, _manifest(run_id="run-0002"))
    assert manifest.read_manifest(tmp_path, sealed)["run_id"] == "run-0001"
    assert stat.S_IMODE(path.stat().st_mode) == 0o444
    assert [p.name for p in tmp_path.iterdir()] == [manifest.MANIFEST_NAME]


def test_manifest_detects_a_changed_file(tmp_path):
    sealed = manifest.write_manifest(tmp_path, _manifest())
    path = tmp_path / manifest.MANIFEST_NAME
    path.chmod(0o644)
    path.write_bytes(path.read_bytes().replace(b"run-0001", b"run-0009"))
    with pytest.raises(manifest.ManifestError, match="sealed sha256"):
        manifest.read_manifest(tmp_path, sealed)


def test_manifest_keeps_five_separate_seeds():
    seeds = _manifest(init_seed=3, order_seed=4, sample_seed=5)["execution"]["seeds"]
    assert seeds == {"world_seed": 11, "init_seed": 3, "order_seed": 4,
                     "sample_seed": 5, "harness_seed": 13}
    with pytest.raises(TypeError):
        manifest.build_manifest(run_id="x", world_seed=1)  # seed를 빠뜨릴 수 없다
    for bad in (None, "1", True, 1.0):
        with pytest.raises(manifest.ManifestError):
            _manifest(world_seed=bad)


def test_manifest_has_no_field_that_is_only_known_after_the_run():
    built = _manifest()
    keys = {key for _, key in _walk_keys(built)}
    assert not keys & {"finished_at", "ended_at", "exit_code", "status", "outputs", "reason"}


def _walk_keys(value, where=""):
    if isinstance(value, dict):
        for key, item in value.items():
            yield where, key
            yield from _walk_keys(item, key)


def test_environment_and_argv_are_filtered_by_allow_list(tmp_path):
    secret = "hf_" + "Z" * 32
    key_file = str(tmp_path / "keys" / "identity")
    environ = {
        "PYTHONHASHSEED": "0",
        "OMP_NUM_THREADS": "8",
        "HF_TOKEN": secret,
        "FCL_REMOTE_HOST": "host.example.invalid",
        "FCL_REMOTE_KEY_FILE": key_file,
        "HOME": str(tmp_path),
    }
    argv = ["--arm", "rag", "--base=local:example-org/example-model", "--trace",
            "--state", str(tmp_path / "state"), "--key-file", key_file,
            "--host", "host.example.invalid", "--api-key=" + secret]
    record = manifest.environment_record(
        facts={**FACTS, "account_balance": "12", "hostname": "somehost"},
        lock_sha256=H, environ=environ, argv=argv, threads=8,
    )
    assert record["env"] == {"PYTHONHASHSEED": "0", "OMP_NUM_THREADS": "8"}
    assert record["flags"] == {"--arm": "rag", "--trace": True,
                               "--base": "local:example-org/example-model"}
    built = _manifest(environment=record)
    manifest.write_manifest(tmp_path, built)
    text = (tmp_path / manifest.MANIFEST_NAME).read_text(encoding="utf-8")
    for leaked in (secret, key_file, str(tmp_path), "example.invalid", "somehost", "balance"):
        assert leaked not in text, leaked


@pytest.mark.parametrize(
    "section, patch",
    [
        ("environment", {"host": "host.example.invalid"}),
        ("environment", {"env": {"HF_TOKEN": "x"}}),
        ("environment", {"flags": {"--key-file": "identity"}}),
        ("code", {"remote_user": "someone"}),
        ("data", {"quota_used_percent": 3}),
    ],
)
def test_manifest_rejects_fields_outside_the_allow_list(section, patch):
    record = _manifest()[section]
    with pytest.raises(manifest.ManifestError):
        _manifest(**{section: {**record, **patch}})


def test_manifest_rejects_connection_info_and_paths_in_allowed_values(tmp_path):
    outside = str(tmp_path / "elsewhere")
    values = [
        outside,
        "local:" + outside,
        "see " + outside,
        "~/identity",
        ".".join(["192", "0", "2", "10"]),  # 문서용 예약 대역
        "hf_" + "Q" * 30,
        "sk-" + "q" * 30,
        "a\nb",
    ]
    for value in values:
        with pytest.raises(manifest.ManifestError):
            _manifest(harness={**_manifest()["execution"]["harness"],
                               "batch_composition": value})
    with pytest.raises(manifest.ManifestError):
        _manifest(inputs={outside: H})
    with pytest.raises(manifest.ManifestError):
        _manifest(inputs={"../outside.jsonl": H})
    # 평범한 이름은 키 모양 검사에 걸리지 않는다.
    assert _manifest(run_id="task-ctx-full-near-000001")["run_id"].startswith("task-")


def test_sealed_split_needs_the_seal_hash():
    data = _manifest()["data"]
    with pytest.raises(manifest.ManifestError, match="seal"):
        _manifest(data={**data, "split_id": "sealed"})
    assert _manifest(data={**data, "split_id": "sealed", "seal_manifest_sha256": H})


def test_dirty_tree_needs_its_diff_hash():
    with pytest.raises(manifest.ManifestError, match="diff_sha256"):
        _manifest(code={"commit": COMMIT, "dirty": True, "diff_sha256": None})


def test_done_is_written_once_and_read(tmp_path):
    results = tmp_path / "results"
    (results / "sub").mkdir(parents=True)
    (results / "a.json").write_text("{}")
    (results / "sub" / "b.txt").write_text("b")
    outputs, irregular = manifest.hash_outputs(results)
    assert list(outputs) == ["a.json", "sub/b.txt"] and irregular == []
    assert outputs["sub/b.txt"] == hashlib.sha256(b"b").hexdigest()
    manifest.write_done(tmp_path, run_id="run-0001", exit_code=0, status="OK",
                        finished_at="2026-12-23T00:00:01Z", outputs=outputs)
    done = manifest.read_done(tmp_path)
    assert done["exit_code"] == 0 and done["outputs"] == outputs
    with pytest.raises(FileExistsError):
        manifest.write_done(tmp_path, run_id="run-0001", exit_code=1, status="FAILED",
                            reason="exit code 1", finished_at="2026-12-23T00:00:02Z",
                            outputs={})
    assert manifest.read_done(tmp_path)["status"] == "OK"
    with pytest.raises(manifest.ManifestError, match="ended"):
        manifest.write_manifest(tmp_path, _manifest())


def test_done_needs_a_reason_and_relative_names(tmp_path):
    common = dict(run_id="r", exit_code=1, finished_at="2026-12-23T00:00:00Z")
    with pytest.raises(manifest.ManifestError, match="reason"):
        manifest.write_done(tmp_path, status="FAILED", outputs={}, **common)
    for name in ("../x", str(tmp_path / "x"), "a//b", ""):
        with pytest.raises(manifest.ManifestError):
            manifest.write_done(tmp_path, status="OK", outputs={name: H}, **common)
    assert not (tmp_path / manifest.DONE_NAME).exists()


def test_events_are_appended_with_allowed_fields_only(tmp_path):
    manifest.append_event(tmp_path, "start", "2026-12-23T00:00:00Z", pid=1, code_commit=COMMIT)
    manifest.append_event(tmp_path, "end", "2026-12-23T00:00:01Z", exit_code=0, status="OK")
    lines = (tmp_path / manifest.EVENTS_NAME).read_text().splitlines()
    assert [json.loads(line)["event"] for line in lines] == ["start", "end"]
    with pytest.raises(manifest.ManifestError):
        manifest.append_event(tmp_path, "end", "2026-12-23T00:00:02Z", remote_host="x")


def test_real_host_facts_fit_the_manifest(tmp_path):
    collected = facts.collect_facts()
    record = manifest.environment_record(
        facts=collected, lock_sha256=H, environ=os.environ, argv=[], threads=8,
    )
    built = _manifest(environment=record)
    assert built["environment"]["gpu_model"] is None
    assert built["environment"]["cuda"] is None
    manifest.append_event(tmp_path, "start", facts.utc_now(), host=facts.host_state())


# --- 원격 도구: 인자 조립 ------------------------------------------------------

DESTINATION = "runner@host.example.invalid"


class Recorder:
    """실행하지 않고 인자 목록만 모은다."""

    def __init__(self, on_call=None, stdout=""):
        self.calls = []
        self.on_call = on_call
        self.stdout = stdout

    def __call__(self, argv, capture):
        self.calls.append(list(argv))
        if self.on_call:
            self.on_call(list(argv))
        return subprocess.CompletedProcess(argv, 0, self.stdout, "")


def _connection_args(tmp_path, *extra):
    key = tmp_path / "identity"
    known = tmp_path / "known"
    key.write_text("not a key\n")
    known.write_text("")
    return ["--host", "host.example.invalid", "--port", "2222", "--user", "runner",
            "--key-file", str(key), "--known-hosts", str(known), *extra]


def _git(repo, *arguments):
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
         "-c", "commit.gpgsign=false", *arguments],
        check=True, capture_output=True,
    )


def _repository(tmp_path, files):
    repo = tmp_path / "repo"
    repo.mkdir()
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", "--all")
    _git(repo, "commit", "-q", "-m", "init")
    commit = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()
    return repo, commit


def test_remote_help_lists_the_four_commands(capsys):
    with pytest.raises(SystemExit) as stopped:
        remote_cli.main(["--help"])
    assert stopped.value.code == 0
    text = capsys.readouterr().out
    for command in ("bootstrap", "run", "status", "fetch"):
        assert f"\n    {command}" in text
    for word in ("terminate", "create", "destroy", "delete"):
        assert f"\n    {word}" not in text


@pytest.mark.parametrize(
    "argv",
    [
        ["bootstrap", "--variant", "cpu"],
        ["run", "--run-id", "r1", "--", "true"],
        ["status", "--run-id", "r1"],
        ["fetch", "--run-id", "r1"],
    ],
)
def test_remote_without_connection_information_fails(argv, capsys):
    recorder = Recorder()
    assert remote_cli.main(argv, environ={}, runner=recorder) == 2
    error = capsys.readouterr().err
    for name in ("HOST", "PORT", "USER", "KEY_FILE", "KNOWN_HOSTS"):
        assert f"FCL_REMOTE_{name}" in error
    assert recorder.calls == []


@pytest.mark.parametrize(
    "flag, value",
    [("--host", "-oProxyCommand=x"), ("--host", "a b"), ("--user", "x@y"), ("--port", "0"),
     ("--port", "ssh"), ("--remote-dir", "a/../b"), ("--remote-dir", "a;b")],
)
def test_remote_rejects_unsafe_connection_values(tmp_path, flag, value):
    recorder = Recorder()
    argv = [*_connection_args(tmp_path), f"{flag}={value}"]  # 뒤의 값이 앞의 값을 덮는다.
    assert remote_cli.main(["status", "--run-id", "r1", *argv], environ={}, runner=recorder) == 2
    assert recorder.calls == []


def test_remote_reads_connection_from_environment(tmp_path):
    values = _connection_args(tmp_path)
    environ = {
        "FCL_REMOTE_" + flag.lstrip("-").replace("-", "_").upper(): value
        for flag, value in zip(values[::2], values[1::2])
    }
    recorder = Recorder(stdout="{}\n")
    assert remote_cli.main(["status", "--run-id", "r1"], environ=environ, runner=recorder) == 0
    assert recorder.calls[0][-2] == DESTINATION


def test_ssh_arguments(tmp_path):
    recorder = Recorder(stdout="4242\n")
    argv = ["run", *_connection_args(tmp_path), "--run-id", "r1", "--",
            "python", "-c", "print('a b')", "$HOME;x"]
    assert remote_cli.main(argv, environ={}, runner=recorder) == 0
    (call,) = recorder.calls
    assert call[:3] == ["ssh", "-F", "/dev/null"]
    assert call[call.index("-i") + 1] == str(tmp_path / "identity")
    assert call[call.index("-p") + 1] == "2222"
    for option in ("IdentitiesOnly=yes", "BatchMode=yes", "StrictHostKeyChecking=yes",
                   f"UserKnownHostsFile={tmp_path / 'known'}",
                   "GlobalKnownHostsFile=/dev/null"):
        assert option in call
    assert call[-2] == DESTINATION
    script = call[-1]
    # 명령의 인자는 원격 shell이 다시 해석하지 못하게 따옴표로 감싼다.
    assert shlex.join(["python", "-c", "print('a b')", "$HOME;x"]) in script
    for part in ("setsid nohup", "fcl.runtime.remote.job run", 'mkdir "$run"',
                 "sha256sum --quiet -c SYNC.sha256", '> "$run/log.txt" 2>&1'):
        assert part in script


@pytest.mark.parametrize(
    "tail",
    [["run", "--run-id", "r1"], ["run", "--run-id", "../r1", "--", "true"],
     ["run", "--run-id", "r1;x", "--", "true"], ["status", "--run-id", "a/b"],
     ["fetch", "--run-id", "..", "--results-dir", "out"]],
)
def test_remote_rejects_a_missing_command_or_bad_run_id(tmp_path, tail):
    recorder = Recorder()
    argv = [tail[0], *_connection_args(tmp_path), *tail[1:]]
    assert remote_cli.main(argv, environ={}, runner=recorder) == 2
    assert recorder.calls == []


def test_accept_new_host_key_is_opt_in(tmp_path):
    recorder = Recorder(stdout="{}\n")
    argv = _connection_args(tmp_path, "--accept-new-host-key")
    assert remote_cli.main(["status", "--run-id", "r1", *argv], environ={},
                           runner=recorder) == 0
    assert "StrictHostKeyChecking=accept-new" in recorder.calls[0]


def test_bootstrap_arguments_and_sync_record(tmp_path):
    repo, commit = _repository(
        tmp_path, {"a.txt": "alpha\n", "pkg/b.py": "B = 1\n", ".gitignore": "secret.env\n"}
    )
    (repo / "secret.env").write_text("ignored\n")
    staged = {}

    def look(call):
        if call[0] != "rsync":
            return
        for argument in call:
            if argument.startswith("--files-from="):
                staged["list"] = Path(argument.split("=", 1)[1]).read_bytes()
            if argument.endswith("SYNC.json") and ":" not in argument:
                staged["record"] = json.loads(Path(argument).read_text())

    recorder = Recorder(on_call=look)
    model = "example-org/example-model@" + "c" * 40
    argv = ["bootstrap", *_connection_args(tmp_path), "--variant", "cpu",
            "--repo", str(repo), "--model", model,
            "--results-dir", str(tmp_path / "back")]
    assert remote_cli.main(argv, environ={}, runner=recorder) == 0

    assert staged["list"].split(b"\0") == [b".gitignore", b"a.txt", b"pkg/b.py", b""]
    record = staged["record"]
    assert record["commit"] == commit
    assert record["files"]["a.txt"] == hashlib.sha256(b"alpha\n").hexdigest()
    assert len(record["content_sha256"]) == 64

    ssh = [c[-1] for c in recorder.calls if c[0] == "ssh"]
    rsync = [c for c in recorder.calls if c[0] == "rsync"]
    for call in rsync:
        transport = shlex.split(call[call.index("-e") + 1])
        assert transport[:3] == ["ssh", "-F", "/dev/null"] and "-i" in transport
    assert rsync[0][-2:] == [f"{repo}/", f"{DESTINATION}:fcl-remote/code/{commit}/"]
    joined = "\n".join(ssh)
    assert '"$root/uv/uv" sync --locked --extra cpu\n' in joined
    assert "--extra cu128" not in joined and "--require-cuda" not in joined
    assert "https://astral.sh/uv/0.10.2/install.sh" in joined
    assert "fcl.runtime.facts" in joined
    assert f"--model {model}" in joined
    assert ssh[-1].endswith(f'ln -sfn "$root/code/{commit}" "$root/current"\n')
    assert rsync[-1][-1] == f"{tmp_path / 'back' / 'bootstrap' / commit}/"


def test_bootstrap_cu128_requires_a_cuda_device(tmp_path):
    repo, _ = _repository(tmp_path, {"a.txt": "a\n"})
    recorder = Recorder()
    argv = ["bootstrap", *_connection_args(tmp_path), "--variant", "cu128",
            "--repo", str(repo)]
    assert remote_cli.main(argv, environ={}, runner=recorder) == 0
    joined = "\n".join(c[-1] for c in recorder.calls)
    assert "--extra cu128" in joined and "--require-cuda" in joined
    assert "fcl.runtime.remote.models" not in joined


@pytest.mark.parametrize("change", ["modified", "untracked", "staged", "deleted"])
def test_bootstrap_refuses_a_dirty_tree(tmp_path, capsys, change):
    repo, _ = _repository(tmp_path, {"a.txt": "a\n"})
    if change == "modified":
        (repo / "a.txt").write_text("changed\n")
    elif change == "untracked":
        (repo / "new.txt").write_text("n\n")
    elif change == "staged":
        (repo / "new.txt").write_text("n\n")
        _git(repo, "add", "new.txt")
    else:
        (repo / "a.txt").unlink()
    recorder = Recorder()
    argv = ["bootstrap", *_connection_args(tmp_path), "--variant", "cpu", "--repo", str(repo)]
    assert remote_cli.main(argv, environ={}, runner=recorder) == 1
    assert "not clean" in capsys.readouterr().err
    assert recorder.calls == []


@pytest.mark.parametrize("model", ["org/name", "org/name@main", "name@" + "c" * 40,
                                   "org/name@" + "c" * 39, "o/n@" + "c" * 40 + ";x"])
def test_bootstrap_needs_a_pinned_model_revision(tmp_path, model):
    repo, _ = _repository(tmp_path, {"a.txt": "a\n"})
    recorder = Recorder()
    argv = ["bootstrap", *_connection_args(tmp_path), "--variant", "cpu",
            "--repo", str(repo), "--model", model]
    assert remote_cli.main(argv, environ={}, runner=recorder) == 2
    assert recorder.calls == []


def test_bootstrap_stops_at_the_first_failed_step(tmp_path):
    repo, _ = _repository(tmp_path, {"a.txt": "a\n"})
    calls = []

    def failing(argv, capture):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 12, "", "")

    argv = ["bootstrap", *_connection_args(tmp_path), "--variant", "cpu", "--repo", str(repo)]
    assert remote_cli.main(argv, environ={}, runner=failing) == 1
    assert len(calls) == 1


def test_model_download_records_each_file_hash(tmp_path):
    # 실제 내려받기는 여기서 하지 않는다. 내려받기 함수 자리에 폴더를 만드는 함수를 준다.
    revision = "c" * 40

    def fake_snapshot_download(repo_id, revision, allow_patterns):
        snapshot = tmp_path / "snapshots" / revision
        snapshot.mkdir(parents=True)
        (snapshot / "model.safetensors").write_bytes(b"weights")
        return str(snapshot)

    out = remote_models.download(
        f"example-org/example-model@{revision}", ["*.safetensors"], tmp_path,
        fake_snapshot_download,
    )
    record = json.loads(out.read_text())
    assert record["revision"] == revision
    assert record["files"] == {"model.safetensors": hashlib.sha256(b"weights").hexdigest()}


# --- 원격 도구: 회수 대조 ------------------------------------------------------


def _finished_run(folder, run_id="r1"):
    results = folder / "results"
    (results / "sub").mkdir(parents=True)
    (results / "a.json").write_text("{}")
    (results / "sub" / "b.txt").write_text("b")
    outputs, _ = manifest.hash_outputs(results)
    manifest.write_done(folder, run_id=run_id, exit_code=0, status="OK",
                        finished_at="2026-12-23T00:00:01Z", outputs=outputs)


def _fetch(tmp_path, damage):
    """원격 run 폴더를 만들고, rsync 자리에서 복사한 뒤 `damage`를 가해 fetch한다."""
    remote = tmp_path / "remote-run"
    _finished_run(remote)

    def copy(call):
        target = Path(call[-1])
        shutil.copytree(remote, target, dirs_exist_ok=True)
        damage(target)

    recorder = Recorder(on_call=copy)
    results = tmp_path / "local"
    argv = ["fetch", *_connection_args(tmp_path), "--run-id", "r1",
            "--results-dir", str(results)]
    code = remote_cli.main(argv, environ={}, runner=recorder)
    return code, results, recorder


def test_fetch_accepts_a_matching_copy(tmp_path, capsys):
    code, results, recorder = _fetch(tmp_path, lambda target: None)
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is True and report["files"] == 2 and report["status"] == "OK"
    assert (results / "r1" / "results" / "sub" / "b.txt").read_text() == "b"
    assert not (results / "r1.partial").exists()
    (call,) = recorder.calls
    assert call[0] == "rsync" and "-rtz" in call and "--delete" in call
    assert call[-2:] == [f"{DESTINATION}:fcl-remote/runs/r1/", f"{results / 'r1.partial'}/"]


@pytest.mark.parametrize(
    "damage, field, names",
    [
        (lambda t: (t / "results" / "a.json").unlink(), "missing", ["a.json"]),
        (lambda t: (t / "results" / "sub" / "b.txt").write_text("B"),
         "mismatched", ["sub/b.txt"]),
        (lambda t: (t / "results" / "c.txt").write_text("c"), "unexpected", ["c.txt"]),
        (lambda t: (t / "results" / "l").symlink_to("a.json"), "irregular", ["l"]),
    ],
)
def test_fetch_reports_a_copy_that_differs(tmp_path, capsys, damage, field, names):
    code, results, _ = _fetch(tmp_path, damage)
    assert code == 1
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is False and report[field] == names
    assert not (results / "r1").exists()


@pytest.mark.parametrize(
    "damage",
    [
        lambda t: (t / "DONE").unlink(),
        lambda t: (t / "DONE").write_text("{"),
        lambda t: (t / "DONE").write_text(
            (t / "DONE").read_text().replace('"run_id":"r1"', '"run_id":"r2"')),
        lambda t: (t / "DONE").write_text(
            (t / "DONE").read_text().replace('"a.json"', '"../a.json"')),
        lambda t: shutil.rmtree(t / "results"),
    ],
)
def test_fetch_fails_without_a_sound_done_marker(tmp_path, capsys, damage):
    code, results, _ = _fetch(tmp_path, damage)
    assert code == 1
    assert json.loads(capsys.readouterr().out)["problem"]
    assert not (results / "r1").exists()


def test_fetch_does_not_overwrite_an_earlier_copy(tmp_path):
    (tmp_path / "local" / "r1").mkdir(parents=True)
    code, _, recorder = _fetch(tmp_path, lambda target: None)
    assert code == 1 and recorder.calls == []


# --- 원격 도구: 원격 script를 이 기계의 shell에서 돌린다 ------------------------
# SSH 전송은 검사하지 않는다(네트워크 없음). ssh의 마지막 인자(script)는 `sh -c`로,
# rsync는 원격 인자를 임시 폴더 경로로 바꿔 실제 rsync로 돌린다.


class Loopback:
    def __init__(self, remote_home):
        self.home = remote_home

    def __call__(self, argv, capture):
        if argv[0] == "ssh":
            command = ["sh", "-c", argv[-1]]
        else:
            assert argv[:2] == ["rsync", "-e"]
            command = ["rsync"] + [
                f"{self.home}/{a.split(':', 1)[1]}" if a.startswith(DESTINATION + ":") else a
                for a in argv[3:]
            ]
        return subprocess.run(
            command, cwd=self.home, capture_output=True, text=True, timeout=120, check=False
        )


@pytest.fixture
def instance(tmp_path):
    """bootstrap에서 네트워크가 필요 없는 단계까지 한 가짜 인스턴스."""
    package = Path(fcl.__file__).parent
    files = {
        f"fcl/{path.relative_to(package).as_posix()}": path.read_text(encoding="utf-8")
        for path in package.rglob("*.py")
    }
    repo, commit = _repository(tmp_path, files)
    home = tmp_path / "remote-home"
    home.mkdir()
    arguments = _connection_args(tmp_path)
    connection = remote_connection.resolve_connection(
        remote_cli.build_parser().parse_args(["status", "--run-id", "x", *arguments]), {}
    )
    runner = Loopback(home)
    source = remote_bootstrap.read_source(repo)
    stage = tmp_path / "stage"
    stage.mkdir()
    remote_bootstrap.write_stage(source, stage)
    steps = dict(remote_bootstrap.plan_bootstrap(
        connection, source, stage, variant="cpu", models=[], patterns=[],
        uv_version="0.10.2", results_dir=None,
    ))
    for name in ("prepare", "sync tracked files", "sync record", "verify synced files",
                 "activate"):
        result = runner(steps[name], True)
        assert result.returncode == 0, (name, result.stderr)
    python = home / "fcl-remote" / "venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n')
    python.chmod(0o755)
    return connection, runner, home / "fcl-remote", commit, arguments


def _wait_for(path, seconds=60):
    deadline = time.monotonic() + seconds
    while not path.exists():
        assert time.monotonic() < deadline, f"no {path.name}"
        time.sleep(0.05)


def test_remote_scripts_run_a_job_and_fetch_it(tmp_path, instance, capsys):
    connection, runner, root, commit, arguments = instance
    code = (root / "code" / commit)
    assert json.loads((code / "SYNC.json").read_text())["commit"] == commit
    assert (root / "current").resolve() == code.resolve()

    writer = (
        "import os, sys, fcl; "
        "open(os.environ['FCL_RESULTS_DIR'] + '/out.txt', 'w').write(sys.argv[1]); "
        "print(fcl.__file__)"
    )
    awkward = "a b 'c' \"d\" $HOME; `id` \\ é"
    argv = ["run", *arguments, "--run-id", "job-1", "--", sys.executable, "-c", writer, awkward]
    assert remote_cli.main(argv, environ={}, runner=runner) == 0
    launched = json.loads(capsys.readouterr().out)
    run = root / "runs" / "job-1"
    _wait_for(run / "DONE")
    assert int((run / "pid").read_text()) == launched["pid"]
    assert (run / "results" / "out.txt").read_text(encoding="utf-8") == awkward
    # job은 동기화한 코드를 import한다.
    assert str(code.resolve()) in (run / "log.txt").read_text()
    events = [json.loads(line) for line in (run / "events.jsonl").read_text().splitlines()]
    assert [e["event"] for e in events] == ["start", "end"]
    assert events[0]["code_commit"] == commit and events[0]["host"]["load_average"]
    assert not list(code.rglob("__pycache__"))

    assert remote_cli.main(["status", *arguments, "--run-id", "job-1"], environ={},
                           runner=runner) == 0
    state = json.loads(capsys.readouterr().out)
    assert state["state"] == "done" and state["status"] == "OK" and state["outputs"] == 1

    results = tmp_path / "fetched"
    fetch = ["fetch", *arguments, "--run-id", "job-1", "--results-dir", str(results)]
    assert remote_cli.main(fetch, environ={}, runner=runner) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert (results / "job-1" / "results" / "out.txt").read_text(encoding="utf-8") == awkward

    # 같은 run id는 다시 띄우지 않는다.
    assert remote_cli.main(argv, environ={}, runner=runner) == 1
    assert (run / "results" / "out.txt").read_text(encoding="utf-8") == awkward


def test_remote_job_failure_and_damaged_result_are_reported(tmp_path, instance, capsys):
    connection, runner, root, commit, arguments = instance
    argv = ["run", *arguments, "--run-id", "job-2", "--",
            "sh", "-c", 'echo x > "$FCL_RESULTS_DIR/x"; exit 3']
    assert remote_cli.main(argv, environ={}, runner=runner) == 0
    run = root / "runs" / "job-2"
    _wait_for(run / "DONE")
    done = manifest.read_done(run)
    assert (done["exit_code"], done["status"], done["reason"]) == (3, "FAILED", "exit code 3")

    (run / "results" / "x").write_text("changed after DONE\n")
    capsys.readouterr()
    fetch = ["fetch", *arguments, "--run-id", "job-2",
             "--results-dir", str(tmp_path / "fetched")]
    assert remote_cli.main(fetch, environ={}, runner=runner) == 1
    assert json.loads(capsys.readouterr().out)["mismatched"] == ["x"]


def test_remote_job_can_be_stopped_by_its_pid(tmp_path, instance, capsys):
    connection, runner, root, commit, arguments = instance
    argv = ["run", *arguments, "--run-id", "job-3", "--", "sleep", "60"]
    assert remote_cli.main(argv, environ={}, runner=runner) == 0
    pid = json.loads(capsys.readouterr().out)["pid"]
    run = root / "runs" / "job-3"
    try:
        status = ["status", *arguments, "--run-id", "job-3"]
        assert remote_cli.main(status, environ={}, runner=runner) == 0
        assert json.loads(capsys.readouterr().out)["state"] == "running"
        os.kill(pid, signal.SIGTERM)
        _wait_for(run / "DONE")
    finally:
        if not (run / "DONE").exists():
            os.killpg(pid, signal.SIGKILL)  # job은 setsid로 띄운 자기 group의 leader다.
    done = manifest.read_done(run)
    assert done["status"] == "FAILED" and done["reason"] == "terminated by signal 15"


def test_remote_run_refuses_changed_code(instance, capsys):
    connection, runner, root, commit, arguments = instance
    (root / "code" / commit / "fcl" / "__init__.py").write_text("changed = True\n")
    argv = ["run", *arguments, "--run-id", "job-4", "--", "true"]
    assert remote_cli.main(argv, environ={}, runner=runner) == 1
    assert not (root / "runs" / "job-4").exists()

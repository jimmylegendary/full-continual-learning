"""공용 환경의 시험(네트워크와 실제 SSH 없이 돈다)."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
import torch
import transformers
from huggingface_hub import constants as hf_constants

import fcl
from fcl.runtime import manifest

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
        "192.0.2.10",
        "hf_" + "Q" * 30,
        "sk-" + "q" * 30,
        "a\nb",
    ]
    for value in values:
        with pytest.raises(manifest.ManifestError):
            _manifest(group="transformer", harness={**_manifest()["execution"]["harness"],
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

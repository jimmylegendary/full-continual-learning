"""공용 환경의 시험(네트워크와 실제 SSH 없이 돈다)."""

from __future__ import annotations

import copy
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
from fcl.contracts.errors import FormatError
from fcl.runtime import facts, manifest
from fcl.runtime.config import RunConfig
from fcl.runtime.remote import bootstrap as remote_bootstrap
from fcl.runtime.remote import cli as remote_cli
from fcl.runtime.remote import connection as remote_connection
from fcl.runtime.remote import models as remote_models

# 시험 모듈을 불러온 시점의 값. 격리가 fixture에서만 걸리면 여기서 실제 사용자 환경이 보인다.
_ENV_AT_IMPORT = dict(os.environ)
_HF_HOME_CONSTANT_AT_IMPORT = hf_constants.HF_HOME

VENV_BIN = Path(sys.executable).parent


def test_diagnostic_launch_fields_are_optional_and_travel_together():
    assert RunConfig.from_record({}).diagnostic_input is None
    for record in ({"diagnostic_input": "input.json"}, {"diagnostic_input_sha256": "a" * 64}):
        with pytest.raises(FormatError, match="come together"):
            RunConfig.from_record(record)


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


@pytest.mark.parametrize("args", [["--help"], ["eval", "--help"]])
def test_console_script_help_exits_0_without_a_notice(args):
    result = subprocess.run(
        [str(VENV_BIN / "fcl"), *args], capture_output=True, text=True, timeout=60
    )
    assert (result.returncode, result.stderr) == (0, "")
    assert "eval" in result.stdout
    for notice in ("구현되지 않았다", "not implemented", "아직 없다"):
        assert notice not in result.stdout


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


def _arguments(**overrides):
    """`build_manifest`가 받는 완전한 인자 묶음."""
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
    return arguments


def _manifest(**overrides):
    return manifest.build_manifest(**_arguments(**overrides))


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
    for bad in (None, "1", True, 1.0):
        with pytest.raises(manifest.ManifestError):
            _manifest(world_seed=bad)


@pytest.mark.parametrize(
    "seed", ["world_seed", "init_seed", "order_seed", "sample_seed", "harness_seed"]
)
def test_manifest_cannot_be_built_without_a_seed(seed):
    arguments = _arguments()
    assert manifest.build_manifest(**arguments)  # 빠뜨리기 전에는 완전한 호출이다
    del arguments[seed]
    with pytest.raises(TypeError, match=seed):
        manifest.build_manifest(**arguments)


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
        # 기계가 보고한 환경 사실은 형식 대신 값 검사가 막는다.
        with pytest.raises(manifest.ManifestError):
            _manifest(environment={**_manifest()["environment"], "cpu_model": value})
    with pytest.raises(manifest.ManifestError):
        _manifest(inputs={outside: H})
    with pytest.raises(manifest.ManifestError):
        _manifest(inputs={"../outside.jsonl": H})
    # 평범한 이름은 키 모양 검사에 걸리지 않는다.
    assert _manifest(run_id="task-ctx-full-near-000001")["run_id"].startswith("task-")


# --- manifest 값의 형식 --------------------------------------------------------
# 반례와 기대값은 docs/18 §2·§3·§4와 조사 기록의 실행 행렬에서 손으로 옮겼다.

VALUE_FLAGS = ["--group", "--base", "--arm", "--arms", "--suite", "--layer", "--worlds",
               "--volume", "--task-types", "--session-mode", "--kind", "--cell", "--served-w",
               "--device", "--dtype", "--oracle-k", "--oracle-fill-tokens"]
PRODUCT_FIELDS = ["version", "requested_model", "effort", "tools", "options"]
LIST_PRODUCT_FIELDS = {"tools", "options"}
BAD_VALUES = {
    "domain-host": "gpu-01.lab.example.invalid",
    "short-domain": "host.example",
    "user-at-host": "runner@host.example.invalid",
    "user-at-name": "runner@somehost",
    "ipv6": "2001:db8::1",
    "ipv6-loopback": "::1",
    "ipv6-zone": "fe80::1%eth0",
    "parent-path": "../keys/identity",
    "parent-file": "../x",
    "key-pem": "identity.pem",
    "key-rsa": "id_rsa",
    "key-ed25519": "id_ed25519",
    "key-pub": "id_ed25519.pub",
    "sentence": "the account has little quota left",
    "sentence-ko": "계정의 남은 사용량이 거의 없다",
    "trailing-newline": "low\n",
}


def test_value_flag_list_of_the_tests_is_complete():
    assert sorted(VALUE_FLAGS) == sorted(manifest.VALUE_FLAG_ALLOWLIST)


def test_diagnostic_transport_path_is_not_a_manifest_flag():
    assert "--diagnostic-input" not in manifest.VALUE_FLAG_ALLOWLIST
    assert "--diagnostic-input" not in manifest.BOOL_FLAG_ALLOWLIST
    assert manifest.select_flags(["session", "start", "--diagnostic-input", "input.json"]) == {}


def _with_flag(built, flag, value):
    record = copy.deepcopy(built)
    record["environment"]["flags"] = {flag: value}
    return record


def _assert_flag_rejected(flag, value):
    calls = [
        lambda: manifest.select_flags(["eval", flag, value]),
        lambda: manifest.select_flags([f"{flag}={value}"]),
        lambda: _manifest(environment={**_manifest()["environment"], "flags": {flag: value}}),
        lambda: manifest.validate_manifest(_with_flag(_manifest(), flag, value)),
    ]
    for call in calls:
        with pytest.raises(manifest.ManifestError) as caught:
            call()
        assert value not in str(caught.value)


@pytest.mark.parametrize("bad", BAD_VALUES.values(), ids=BAD_VALUES.keys())
@pytest.mark.parametrize("flag", VALUE_FLAGS)
def test_flag_values_outside_the_format_are_rejected(flag, bad):
    _assert_flag_rejected(flag, bad)


@pytest.mark.parametrize(
    "flag, value",
    [
        ("--base", "local:host.example.invalid"),
        ("--base", "local:../keys/identity"),
        ("--base", "local:org/../identity"),
        ("--base", "local:org/identity.pem"),
        ("--base", "local:runner@host/model"),
        ("--base", "local:org/model@main"),
        ("--base", "local:org/model@" + "a" * 39),
        ("--base", "local:org/model/more"),
        ("--base", "local:" + ".".join(["192", "0", "2", "10"]) + "/model"),
        ("--base", "product:ssh"),
        ("--base", "product:claude/runner@host"),
        ("--base", "product:claude/host.example.invalid"),
        ("--base", "product:claude/../x"),
        ("--base", "product:claude/identity.pem"),
        ("--base", "product:claude/model/high effort"),
        ("--base", "example-org/example-model"),
        ("--arm", "ctx-everything"),
        ("--arms", "base,ctx-everything"),
        ("--arms", "base,"),
        ("--arms", ",base"),
        ("--arms", "base,,rag"),
        ("--arms", "base, rag"),
        ("--group", "gpu-host"),
        ("--suite", "my-suite"),
        ("--layer", "O"),
        ("--worlds", "production"),
        ("--volume", "in,host.example"),
        ("--volume", "in,"),
        ("--task-types", "recall,runner@somehost"),
        ("--session-mode", "parallel"),
        ("--kind", "User Answer"),
        ("--kind", "a" * 65),
    ],
)
def test_wrapped_or_unknown_flag_values_are_rejected(flag, value):
    _assert_flag_rejected(flag, value)


@pytest.mark.parametrize("argv", [["eval", "--arms", ""], ["eval", "--arms="]])
def test_an_empty_arm_list_is_rejected(argv):
    with pytest.raises(manifest.ManifestError, match="--arms"):
        manifest.select_flags(argv)


# docs/18 §4와 실행 행렬, docs/09의 절제 arm, docs/21의 적응 arm에서 손으로 옮긴 것.
DOCUMENTED_ARMS = (
    "base", "ctx-full", "ctx-compact", "rag", "agent", "np0", "oracle-ctx", "oracle-ctx+k",
    "oracle-ctx-fill", "base-agent", "np1", "np2", "insight", "concept", "ctx-trunc", "hope",
    "hope-nosleep", "mel-full", "mel-nostore-cap", "mel-oracle", "ctx-full-adapt",
    "rag-adapt", "ft-lora", "ft-replay-adapt",
)


@pytest.mark.parametrize(
    "flag, value",
    [
        ("--group", "transformer"),
        ("--group", "hope"),
        ("--group", "melete"),
        ("--base", "local:HuggingFaceTB/SmolLM2-135M-Instruct"),
        ("--base", "local:HuggingFaceTB/SmolLM2-135M-Instruct@" + "0123456789" * 4),
        ("--base", "local:ibm-granite/granite-4.0-350m"),
        ("--base", "local:Qwen/Qwen3-0.6B"),
        ("--base", "product:claude"),
        ("--base", "product:claude/claude-sonnet-5-6"),
        ("--base", "product:codex/gpt-6.1-sol/medium"),
        ("--base", "product:agy/gemini-3.1-pro/high"),
        *[("--arm", arm) for arm in DOCUMENTED_ARMS],
        ("--arms", "base"),
        ("--arms", "base,ctx-full,ctx-compact,rag,agent,np0,oracle-ctx"),
        ("--arms", "oracle-ctx,oracle-ctx+k,oracle-ctx-fill"),
        ("--suite", "tr1b"),
        ("--layer", "S"),
        ("--layer", "R"),
        ("--worlds", "dev"),
        ("--worlds", "sealed"),
        ("--volume", "in,near,over2"),
        ("--volume", "over4,over8,L085,L200"),
        ("--task-types", "recall,combine,revise,transfer,unknown"),
        ("--session-mode", "seq"),
        ("--session-mode", "single"),
        ("--kind", "user-answer"),
        ("--oracle-k", "4"),
        ("--oracle-k", "16"),
        ("--oracle-k", "64"),
        ("--oracle-fill-tokens", "512"),
        ("--oracle-fill-tokens", "1024"),
        ("--oracle-fill-tokens", "2048"),
        ("--oracle-fill-tokens", "4096"),
        ("--oracle-fill-tokens", "6144"),
        ("--oracle-fill-tokens", "8192"),
    ],
)
def test_documented_flag_values_are_accepted(flag, value):
    assert manifest.select_flags([flag, value]) == {flag: value}
    overrides = {"environment": {**_manifest()["environment"], "flags": {flag: value}}}
    if (flag, value) == ("--worlds", "sealed"):  # 기록의 분할, 봉인 hash와 맞아야 한다
        overrides["data"] = {**_manifest()["data"], "split_id": "sealed",
                             "seal_manifest_sha256": H}
    manifest.validate_manifest(_manifest(**overrides))


@pytest.mark.parametrize("argv", [["--arm"], ["--arm", "--trace"], ["--arm="],
                                  ["--base", "--", "x"], ["--arm", "bad value", "--arm", "rag"]])
def test_an_allowed_flag_that_cannot_be_recorded_stops_the_run(argv):
    with pytest.raises(manifest.ManifestError):
        manifest.select_flags(argv)


@pytest.mark.parametrize(
    "argv",
    [["--trace=bad"], ["--trace="], ["--trace=1"],
     ["eval", "--arm", "rag", "--trace=see-this-nowhere"]],
)
def test_a_value_attached_to_a_flag_that_takes_none_stops_the_run(argv):
    with pytest.raises(manifest.ManifestError, match="--trace") as caught:
        manifest.select_flags(argv)
    value = argv[-1].partition("=")[2]
    assert not value or value not in str(caught.value)


def test_what_follows_the_end_of_flags_is_not_read():
    assert manifest.select_flags(["--trace", "--", "--trace=bad"]) == {"--trace": True}
    # 뒤는 다른 명령의 인자다. 되풀이와 줄임도 보지 않는다.
    rest = ["--trace", "--arm", "rag", "--arm", "base", "--vol", "in"]
    assert manifest.select_flags(["--arm", "np0", "--", *rest]) == {"--arm": "np0"}


@pytest.mark.parametrize(
    "argv",
    [["--arm", "base", "--arm", "rag"], ["--arm=base", "--arm", "rag"],
     ["--arm", "base", "--arm=rag"], ["--arm", "rag", "--arm", "rag"],
     ["--trace", "--trace"], ["--arms", "base", "--arms", "rag"],
     ["eval", "--volume", "in", "--trace", "--volume=near"]],
)
def test_an_allowed_flag_given_twice_stops_the_run(argv):
    # 값은 모두 유효하다. 덮어쓰면 기록에는 뒤의 값만 남는다.
    with pytest.raises(manifest.ManifestError, match="more than once") as caught:
        manifest.select_flags(argv)
    assert "rag" not in str(caught.value) and "near" not in str(caught.value)


@pytest.mark.parametrize(
    "argv",
    [["--vol", "in"], ["--vol=in"], ["--tra"], ["--task", "recall"], ["--served=8192"],
     ["--s", "tr1b"], ["--arm", "rag", "--vol", "in"], ["--volum=runner@somehost"]],
)
def test_a_shortened_allowed_flag_stops_the_run(argv):
    # 조용히 빼면 기록이 실제 실행과 달라진다.
    with pytest.raises(manifest.ManifestError, match="shortened") as caught:
        manifest.select_flags(argv)
    assert "somehost" not in str(caught.value)


def test_flags_outside_the_list_are_still_left_out():
    argv = ["--arm", "base", "--state", "a", "--state", "b", "--volumes", "x", "--groups=y",
            "-vol", "in", "--set", "q", "--no-trace"]
    # `--arm`은 `--arms`의 앞부분이지만 그 자체가 목록에 있는 인자다.
    assert manifest.select_flags(argv) == {"--arm": "base"}


# docs/18 §2.4의 `fcl eval` 줄에 있는 인자 여섯에 §3·§4의 값을 넣은 것.
def _eval_argv(arms):
    return ["eval", "--suite", "tr1b", "--layer", "S", "--worlds", "dev", "--arms", arms,
            "--volume", "in,near,over2", "--task-types", "recall,combine,revise,transfer,unknown"]


@pytest.mark.parametrize("arms", ["base,ctx-full", "ctx-full,oracle-ctx,oracle-ctx+k"])
def test_the_arms_of_an_eval_run_stay_in_the_record(tmp_path, arms):
    record = manifest.environment_record(
        facts=FACTS, lock_sha256=H, environ={}, argv=_eval_argv(arms), threads=8,
    )
    assert record["flags"] == {
        "--suite": "tr1b", "--layer": "S", "--worlds": "dev", "--arms": arms,
        "--volume": "in,near,over2", "--task-types": "recall,combine,revise,transfer,unknown",
    }
    manifest.write_manifest(tmp_path, _manifest(environment=record))
    read = manifest.read_manifest(tmp_path)
    assert read["environment"]["flags"]["--arms"] == arms


def test_the_arms_flag_belongs_to_v1_records():
    def flags(schema):
        return schema["properties"]["environment"]["properties"]["flags"]["properties"]

    for name in ("--arms", "--oracle-k", "--oracle-fill-tokens"):
        assert name in flags(manifest.MANIFEST_SCHEMA)
        assert name not in flags(manifest.MANIFEST_SCHEMA_V0)


@pytest.mark.parametrize(
    "flag, value",
    [("--volume", "in,in"), ("--volume", "in,near,in"), ("--task-types", "recall,recall"),
     ("--task-types", "recall,combine,recall"), ("--arms", "base,base"),
     ("--arms", "oracle-ctx+k,base,oracle-ctx+k")],
)
def test_a_list_flag_does_not_repeat_an_item(flag, value):
    _assert_flag_rejected(flag, value)
    with pytest.raises(manifest.ManifestError, match="repeats"):
        manifest.select_flags([flag, value])


def test_a_list_flag_value_has_at_most_256_characters():
    at_limit = ",".join(["in"] * 4 + ["L085"] * 49)
    over_limit = ",".join(["in"] + ["L085"] * 51)
    assert (len(at_limit), len(over_limit)) == (256, 257)
    # 256자는 길이에 걸리지 않고 중복에 걸린다. 257자는 형식(길이)에서 먼저 걸린다.
    with pytest.raises(manifest.ManifestError, match="repeats"):
        manifest.select_flags(["--volume", at_limit])
    with pytest.raises(manifest.ManifestError, match="format"):
        manifest.select_flags(["--volume", over_limit])
    with pytest.raises(manifest.ManifestError, match="format"):
        manifest.select_flags(["--task-types", ",".join(["recall"] * 40)])
    arms_at_limit, arms_over_limit = ",".join(["agent"] * 42 + ["hope"]), ",".join(["rag"] * 65)
    assert (len(arms_at_limit), len(arms_over_limit)) == (256, 259)
    with pytest.raises(manifest.ManifestError, match="repeats"):
        manifest.select_flags(["--arms", arms_at_limit])
    with pytest.raises(manifest.ManifestError, match="format"):
        manifest.select_flags(["--arms", arms_over_limit])
    with pytest.raises(manifest.ManifestError, match="maxLength"):
        manifest.validate_manifest(_with_flag(_manifest(), "--volume", over_limit))


def test_the_version_dot_limit_of_names_is_documented():
    # 숫자 사이의 점을 받아 통과하는 값이다. 막지 않고 한계로 적는다.
    value = "product:claude/a1.2b"
    assert manifest.select_flags(["--base", value]) == {"--base": value}
    assert "a1.2b" in manifest.__doc__


@pytest.mark.parametrize("arm", DOCUMENTED_ARMS)
def test_the_run_record_takes_the_same_arm_names_as_the_flag(tmp_path, arm):
    assert manifest.select_flags(["--arm", arm]) == {"--arm": arm}
    options = {
        "oracle-ctx": (None, None), "oracle-ctx+k": (4, None), "oracle-ctx-fill": (None, 512),
    }
    if arm in options:
        k, fill = options[arm]
        with pytest.raises(manifest.ManifestError, match="diagnostic input seal"):
            _manifest(arm=arm)
        record = _manifest(arm=arm, diagnostic_input={"sha256": H, "k": k, "fill_tokens": fill})
    else:
        record = _manifest(arm=arm)
    manifest.write_manifest(tmp_path, record)
    assert manifest.read_manifest(tmp_path)["execution"]["arm"] == arm


@pytest.mark.parametrize("arm", ["ctx-everything", "oracle-ctx+j", "CTX-FULL", "sft"])
def test_an_arm_outside_the_list_is_rejected_by_the_flag_and_the_record(arm):
    record = _manifest()
    record["execution"]["arm"] = arm
    for call in (
        lambda: manifest.select_flags(["--arm", arm]),
        lambda: _manifest(arm=arm),
        lambda: manifest.validate_manifest(record),
    ):
        with pytest.raises(manifest.ManifestError) as caught:
            call()
        assert arm not in str(caught.value)


def _worlds_parts(worlds, split, seal):
    environment = {**_manifest()["environment"],
                   "flags": {} if worlds is None else {"--worlds": worlds}}
    data = {**_manifest()["data"], "split_id": split, "seal_manifest_sha256": seal}
    return environment, data


@pytest.mark.parametrize(
    "worlds, split, seal",
    [("sealed", "dev", None), ("sealed", "dev", H), ("sealed", "train", H),
     ("sealed", "sealed", None), ("dev", "sealed", H), (None, "SEALED", None),
     (None, "Sealed", H), ("sealed", "SEALED", H), ("dev", "sEaLeD", None)],
)
def test_worlds_flag_and_split_that_disagree_are_rejected(tmp_path, worlds, split, seal):
    environment, data = _worlds_parts(worlds, split, seal)
    with pytest.raises(manifest.ManifestError):
        _manifest(environment=environment, data=data)
    # 손으로 쓴 기록은 읽을 때 걸린다.
    record = {**_manifest(), "environment": environment, "data": data}
    with pytest.raises(manifest.ManifestError):
        manifest.validate_manifest(record)
    (tmp_path / manifest.MANIFEST_NAME).write_text(json.dumps(record))
    with pytest.raises(manifest.ManifestError):
        manifest.read_manifest(tmp_path)


@pytest.mark.parametrize(
    "worlds, split, seal",
    [("sealed", "sealed", H), ("dev", "dev", None), ("dev", "train", None),
     (None, "sealed", H), (None, "dev", None)],
)
def test_worlds_flag_and_split_that_agree_are_accepted(tmp_path, worlds, split, seal):
    environment, data = _worlds_parts(worlds, split, seal)
    manifest.write_manifest(tmp_path, _manifest(environment=environment, data=data))
    assert manifest.read_manifest(tmp_path)["data"]["split_id"] == split


def _assert_product_rejected(field, value):
    product = {field: [value] if field in LIST_PRODUCT_FIELDS else value}
    record = _manifest()
    record["product"] = product
    for call in (lambda: _manifest(product=product),
                 lambda: manifest.validate_manifest(record)):
        with pytest.raises(manifest.ManifestError) as caught:
            call()
        assert value not in str(caught.value)


@pytest.mark.parametrize("bad", BAD_VALUES.values(), ids=BAD_VALUES.keys())
@pytest.mark.parametrize("field", PRODUCT_FIELDS)
def test_product_values_outside_the_format_are_rejected(field, bad):
    _assert_product_rejected(field, bad)


@pytest.mark.parametrize(
    "field, value",
    [
        *[("options", "--" + bad) for bad in (
            "host.example.invalid", "runner@host", "../x", "identity.pem", "id_rsa",
            "two words")],
        ("options", "--model=runner@host"),
        ("options", "--effort=high"),
        ("options", "-p"),
        ("version", ".".join(["192", "0", "2", "10"])),
        ("version", "2.1.3-host.example.invalid"),
        ("version", "2.1.3 (Claude Code)"),
        ("requested_model", ".".join(["192", "0", "2", "10"])),
        ("effort", "High"),
        ("tools", "Read(/etc)"),
    ],
)
def test_wrapped_product_values_are_rejected(field, value):
    _assert_product_rejected(field, value)


def test_real_looking_product_values_are_accepted():
    product = {
        "name": "codex",
        "version": "0.45.0-alpha.1",
        "requested_model": "gpt-6.1-sol",
        "effort": "xhigh",
        "auth_method": "subscription",
        "tools": ["Read", "WebFetch", "shell", "apply_patch", "read_file"],
        "options": ["--model", "--allowedTools", "--dangerously-bypass-approvals-and-sandbox"],
    }
    assert _manifest(product=product)["product"] == product
    for version in ("2.1.323", "1.5.13", "0.10", "2.1.0+abcdef1"):
        assert _manifest(product={"version": version})


FREE_TEXT_FIELDS = {
    "model.id": ("model", "id"),
    "model.dtype": ("model", "dtype"),
    "model.quantization": ("model", "quantization"),
    "data.generator_version": ("data", "generator_version"),
    "decode.strategy": ("execution", "decode", "strategy"),
    "harness.batch_composition": ("execution", "harness", "batch_composition"),
    **{f"env.{name}": ("environment", "env", name) for name in (
        "PYTHONHASHSEED", "CUBLAS_WORKSPACE_CONFIG", "OMP_NUM_THREADS", "MKL_NUM_THREADS",
        "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS", "TOKENIZERS_PARALLELISM",
        "HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "PYTHONDONTWRITEBYTECODE")},
}


@pytest.mark.parametrize("bad", ["domain-host", "user-at-host", "ipv6", "parent-file",
                                 "key-pem", "sentence", "sentence-ko"])
@pytest.mark.parametrize("field", FREE_TEXT_FIELDS)
def test_other_caller_supplied_strings_have_a_format_too(field, bad):
    record = _manifest()
    node = record
    *parents, leaf = FREE_TEXT_FIELDS[field]
    for key in parents:
        node = node[key]
    node[leaf] = BAD_VALUES[bad]
    with pytest.raises(manifest.ManifestError) as caught:
        manifest.validate_manifest(record)
    assert BAD_VALUES[bad] not in str(caught.value)


def test_usual_environment_values_are_accepted():
    environ = {
        "PYTHONHASHSEED": "random", "CUBLAS_WORKSPACE_CONFIG": ":4096:8",
        "OMP_NUM_THREADS": "8", "MKL_NUM_THREADS": "4,2", "OPENBLAS_NUM_THREADS": "1",
        "NUMEXPR_NUM_THREADS": "", "TOKENIZERS_PARALLELISM": "false",
        "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "True", "PYTHONDONTWRITEBYTECODE": "1",
    }
    record = {**_manifest()["environment"], "env": manifest.select_env(environ)}
    assert _manifest(environment=record)["environment"]["env"] == environ


# --- docstring의 대응 표와 schema ----------------------------------------------

OMITTABLE = "선택(key를 뺄 수 있음)"
NULLABLE = "필수(null 허용)"
REQUIRED = "필수"
ELSEWHERE = ("뒤 단위", "다른 산출물")


def _table_rows(document):
    rows = []
    for line in document.splitlines():
        if not line.startswith("|") or set(line) <= set("|-"):
            continue
        cells = tuple(cell.strip() for cell in line.strip("|").split("|"))
        if cells != ("필드", "구분", "저장 위치"):
            rows.append(cells)
    return rows


def _unwrap(node):
    """`anyOf [schema, null]`이면 (schema, True)."""
    if "anyOf" in node:
        return node["anyOf"][0], True
    return node, False


def _lineage(schema, path):
    """경로의 단계마다 (앞 경로, 필수 key인가, null 허용인가). 없는 경로는 None."""
    node, steps, seen = schema, [], []
    for key in path.split("."):
        node = _unwrap(node)[0]
        if key not in node.get("properties", {}):
            return None
        required = key in node.get("required", [])
        node = node["properties"][key]
        seen.append(key)
        steps.append((".".join(seen), required, _unwrap(node)[1]))
    return steps


def _category(required, nullable):
    if not required:
        return OMITTABLE
    return NULLABLE if nullable else REQUIRED


def _uncovered(schema, paths, prefix=""):
    """표의 어느 행도 덮지 않는 schema의 field. 아래 행이 없는 행은 그 아래 전부를 덮는다."""
    for key, child in _unwrap(schema)[0]["properties"].items():
        path = prefix + key
        below = any(other.startswith(path + ".") for other in paths)
        if path in paths and not below:
            continue
        if below:
            yield from _uncovered(child, paths, path + ".")
        else:
            yield path


def _table_problems(document, schema):
    problems, paths = [], {}
    for cells in _table_rows(document):
        if len(cells) != 3:
            problems.append(f"not three cells: {cells}")
            continue
        field, category, location = cells
        if location.startswith("manifest."):
            path = location.removeprefix("manifest.")
            if path in paths:
                problems.append(f"{path}: two rows")
            paths[path] = category
        elif category not in ELSEWHERE:
            problems.append(f"{field}: {category} needs a manifest path")
    for path, category in paths.items():
        steps = _lineage(schema, path)
        if steps is None:
            problems.append(f"{path}: not in the schema")
            continue
        if category != _category(*steps[-1][1:]):
            problems.append(f"{path}: table says {category}")
        for above, required, nullable in steps[:-1]:
            if (not required or nullable) and above not in paths:
                problems.append(f"{above}: optional or nullable object without its own row")
    problems += [f"{path}: no row" for path in _uncovered(schema, paths)]
    return problems


def test_field_table_matches_the_schema():
    assert _table_problems(manifest.__doc__, manifest.MANIFEST_SCHEMA) == []


def _manifest_rows():
    return [location.removeprefix("manifest.")
            for _, _, location in _table_rows(manifest.__doc__)
            if location.startswith("manifest.")]


def _parent_and_key(schema, path):
    *parents, key = path.split(".")
    node = schema
    for name in parents:
        node = _unwrap(node)[0]["properties"][name]
    return _unwrap(node)[0], key


def test_field_table_check_notices_a_changed_required_list():
    rows = _manifest_rows()
    assert len(rows) > 60
    for path in rows:
        schema = copy.deepcopy(manifest.MANIFEST_SCHEMA)
        parent, key = _parent_and_key(schema, path)
        required = set(parent.get("required", []))
        parent["required"] = sorted(required ^ {key})
        assert _table_problems(manifest.__doc__, schema), path


def test_field_table_check_notices_a_changed_null_rule():
    for path in _manifest_rows():
        schema = copy.deepcopy(manifest.MANIFEST_SCHEMA)
        parent, key = _parent_and_key(schema, path)
        if key not in parent.get("required", []):
            continue  # 뺄 수 있는 key는 null 여부와 무관하게 「선택」이다
        child, nullable = _unwrap(parent["properties"][key])
        parent["properties"][key] = child if nullable else {"anyOf": [child, {"type": "null"}]}
        assert _table_problems(manifest.__doc__, schema), path


def test_field_table_has_one_row_for_each_documented_field():
    fields = [cells[0] for cells in _table_rows(manifest.__doc__)]
    # 「등」으로 묶은 행이 없다(「전방 등가」의 「등」은 낱말의 일부다).
    assert not [field for field in fields if "등" in field.replace("등가", "")]
    # docs/21 §7.5의 bundle manifest 필드.
    for name in (
        "artifact_id", "parent_versions", "source_root_ids", "base_model_revision",
        "tokenizer_revision", "layer_bindings", "parameter_shapes", "norm/adapter_contract",
        "fast_weights", "slow_weights_or_deltas", "optimizer_moments", "update_counters",
        "consolidation_state", "applicability", "confidence_calibration", "validation_scope",
        "serialization_format", "content_hashes", "replay_recipe", "retention_policy",
        "deletion_dependencies", "migration_status",
    ):
        assert [c[1:] for c in _table_rows(manifest.__doc__) if c[0] == f"bundle: {name}"] == [
            ("다른 산출물", "저장 상태 manifest")
        ], name
    # docs/18 §13.3의 낱 필드 가운데 manifest 밖에 있거나 뒤 단위가 채우는 것.
    for name in ("시작 시각(UTC)", "종료 시각(UTC)", "응답한 모델", "구독 한도 사용률의 전후",
                 "출력 파일 hash 목록", "종료 상태", "종료 이유", "load average", "PSI",
                 "MemAvailable", "GPU 클럭 요약", "GPU 온도 요약", "OL-1 checkpoint id",
                 "OL-1 checkpoint hash", "재현 수준 태그", "판정 임계의 버전", "K_res",
                 "보관 이동 규칙", "sleep_ep", "증류 자료 비율", "r_s", "쓰기 증강의 단계",
                 "전방 등가 FLOPs", "학습되는 파라미터 수"):
        assert [field for field in fields if name in field], name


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


@pytest.mark.parametrize("kind", ["file", "folder", "link", "dangling-link"])
def test_manifest_is_not_written_where_the_name_done_is_taken(tmp_path, kind):
    run, target = tmp_path / "run", tmp_path / "target"
    run.mkdir()
    (run / "other").write_text("kept")
    path = run / manifest.DONE_NAME
    if kind == "file":
        path.write_text("x")
    elif kind == "folder":
        path.mkdir()
    else:
        if kind == "link":
            target.write_text("x")
        path.symlink_to(target)
    with pytest.raises(manifest.ManifestError, match="ended"):
        manifest.write_manifest(run, _manifest())
    assert sorted(p.name for p in run.iterdir()) == [manifest.DONE_NAME, "other"]
    assert (run / "other").read_text() == "kept"
    assert path.is_symlink() is kind.endswith("link")
    assert not path.is_symlink() or os.readlink(path) == str(target)
    assert target.exists() is (kind == "link")


def test_done_needs_a_reason_and_relative_names(tmp_path):
    common = dict(run_id="r", finished_at="2026-12-23T00:00:00Z")
    with pytest.raises(manifest.ManifestError, match="reason"):
        manifest.write_done(tmp_path, status="FAILED", outputs={}, exit_code=1, **common)
    for name in ("../x", str(tmp_path / "x"), "a//b", ""):
        with pytest.raises(manifest.ManifestError, match="relative"):
            manifest.write_done(tmp_path, status="OK", outputs={name: H}, exit_code=0, **common)
    assert not (tmp_path / manifest.DONE_NAME).exists()


def _write_done(folder, **fields):
    fields = {"exit_code": 0, "status": "OK", "outputs": {}, **fields}
    return manifest.write_done(folder, run_id="r1", finished_at="2026-12-23T00:00:01Z", **fields)


@pytest.mark.parametrize(
    "fields, word",
    [
        ({"status": "OK", "exit_code": 7}, "exit code"),
        ({"status": "OK", "reason": "exit code 7"}, "reason"),
        ({"status": "OK", "reason": ""}, "reason"),
        ({"status": "INVALID", "exit_code": 7, "reason": "x"}, "exit code"),
        ({"status": "INVALID"}, "reason"),
        ({"status": "FAILED", "exit_code": 1}, "reason"),
    ],
)
def test_done_that_contradicts_itself_is_not_written(tmp_path, fields, word):
    with pytest.raises(manifest.ManifestError, match=word):
        _write_done(tmp_path, **fields)
    assert list(tmp_path.iterdir()) == []


def test_done_that_contradicts_itself_is_not_read(tmp_path):
    _write_done(tmp_path)
    path = tmp_path / manifest.DONE_NAME
    path.write_bytes(path.read_bytes().replace(b'"exit_code":0', b'"exit_code":7'))
    with pytest.raises(manifest.ManifestError, match="exit code"):
        manifest.read_done(tmp_path)


def test_done_of_a_run_stopped_by_a_signal_keeps_exit_code_0(tmp_path):
    _write_done(tmp_path, status="FAILED", reason="terminated by signal 15")
    done = manifest.read_done(tmp_path)
    assert (done["status"], done["exit_code"]) == ("FAILED", 0)


_REAL_UNLINK = os.unlink


def _unlink_that_fails_for_the_temporary_done(path, *args, **kwargs):
    if Path(path).name.startswith(f".{manifest.DONE_NAME}."):
        raise OSError("injected unlink failure")
    return _REAL_UNLINK(path, *args, **kwargs)


def test_done_stays_written_when_removing_the_temporary_file_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(manifest.os, "unlink", _unlink_that_fails_for_the_temporary_done)
    sealed = _write_done(tmp_path, outputs={"a": H})
    payload = (tmp_path / manifest.DONE_NAME).read_bytes()
    assert hashlib.sha256(payload).hexdigest() == sealed
    assert manifest.read_done(tmp_path)["outputs"] == {"a": H}


def test_done_write_errors_before_publication_are_still_raised(tmp_path, monkeypatch):
    def link(source, target, **kwargs):
        raise OSError("injected link failure")

    # 정리까지 실패해도 먼저 난 오류가 올라온다.
    monkeypatch.setattr(manifest.os, "unlink", _unlink_that_fails_for_the_temporary_done)
    monkeypatch.setattr(manifest.os, "link", link)
    with pytest.raises(OSError, match="injected link failure"):
        _write_done(tmp_path)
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


def _connection_args_with(tmp_path, flag, value):
    """접속 인자에서 `flag`만 `value`로 바꾼 것. 그 인자는 한 번만 나온다."""
    arguments = _connection_args(tmp_path)
    if flag in arguments:
        at = arguments.index(flag)
        del arguments[at : at + 2]
    return [*arguments, f"{flag}={value}"]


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
    "flag, value, reason",
    [("--host", "-oProxyCommand=x", "host: not a host name"),
     ("--host", "a b", "host: not a host name"),
     ("--user", "x@y", "user: not a user name"),
     ("--port", "0", "port: not a TCP port number"),
     ("--port", "ssh", "port: not a TCP port number"),
     ("--remote-dir", "a/../b", "remote dir: use a plain path"),
     ("--remote-dir", "a;b", "remote dir: use a plain path")],
)
def test_remote_rejects_unsafe_connection_values(tmp_path, capsys, flag, value, reason):
    recorder = Recorder()
    argv = _connection_args_with(tmp_path, flag, value)
    assert remote_cli.main(["status", "--run-id", "r1", *argv], environ={}, runner=recorder) == 2
    assert reason in capsys.readouterr().err  # 되풀이가 아니라 그 값 때문에 거부됐다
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
    recorder = Recorder(stdout="4242 987654\n")  # pid 파일: PID와 시작 시각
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
                 "fcl.runtime.remote.codecheck", '> "$run/log.txt" 2>&1'):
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
    assert f'ln -sfn "$root/code/{commit}" "$root/current"\n' in ssh[-1]
    assert ssh[-1].endswith('mv "$root/ready.json.tmp" "$root/ready.json"\n')
    assert rsync[-1][-1] == f"{tmp_path / 'back' / 'bootstrap' / commit}/"


def test_bootstrap_cu128_script_arguments_ask_for_the_extra_and_the_cuda_check(tmp_path):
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
        (snapshot / "config.json").write_bytes(b"{}")
        (snapshot / "tokenizer.json").write_bytes(b"{}")
        return str(snapshot)

    out = remote_models.download(
        f"example-org/example-model@{revision}", ["*.safetensors", "*.json"], tmp_path,
        fake_snapshot_download,
    )
    record = json.loads(out.read_text())
    assert record["revision"] == revision
    assert sorted(record["files"]) == ["config.json", "model.safetensors", "tokenizer.json"]
    assert record["files"]["model.safetensors"] == hashlib.sha256(b"weights").hexdigest()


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
    assert report["copy_ok"] is True and report["files"] == 2 and report["run_status"] == "OK"
    assert (results / "r1" / "results" / "sub" / "b.txt").read_text() == "b"
    assert not (results / ".partial" / "r1").exists()
    (call,) = recorder.calls
    assert call[0] == "rsync" and "-rtz" in call and "--delete" in call
    staging = results / ".partial" / "r1"
    assert call[-2:] == [f"{DESTINATION}:fcl-remote/runs/r1/", f"{staging}/"]


@pytest.mark.parametrize(
    "damage, field, names",
    [
        (lambda t: (t / "results" / "a.json").unlink(), "missing", ["a.json"]),
        (lambda t: (t / "results" / "sub" / "b.txt").write_text("B"),
         "mismatched", ["sub/b.txt"]),
        (lambda t: (t / "results" / "c.txt").write_text("c"), "unexpected", ["c.txt"]),
        (lambda t: (t / "results" / "l").symlink_to("a.json"), "copy_irregular",
         [{"path": "l", "kind": "link"}]),
    ],
)
def test_fetch_reports_a_copy_that_differs(tmp_path, capsys, damage, field, names):
    code, results, _ = _fetch(tmp_path, damage)
    assert code == 1
    report = json.loads(capsys.readouterr().out)
    assert report["copy_ok"] is False and report[field] == names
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
    python = home / "fcl-remote" / "venv" / "bin" / "python"
    python.parent.mkdir(parents=True)  # `uv sync` 자리. activate가 이 python으로 코드를 대조한다.
    python.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n')
    python.chmod(0o755)
    for name in ("prepare", "sync tracked files", "sync record", "verify synced files",
                 "activate"):
        result = runner(steps[name], True)
        assert result.returncode == 0, (name, result.stderr)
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
    assert int((run / "pid").read_text().split()[0]) == launched["pid"]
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
    assert json.loads(capsys.readouterr().out)["copy_ok"] is True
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
            # 명령은 감싸개의 자식이 연 별도 세션에서 돈다. 그 그룹을 먼저 끝낸다.
            for child in Path(f"/proc/{pid}/task/{pid}/children").read_text().split():
                os.killpg(int(child), signal.SIGKILL)
            os.killpg(pid, signal.SIGKILL)  # job은 setsid로 띄운 자기 group의 leader다.
    done = manifest.read_done(run)
    assert done["status"] == "FAILED" and done["reason"] == "terminated by signal 15"


def test_remote_run_refuses_changed_code(instance, capsys):
    connection, runner, root, commit, arguments = instance
    (root / "code" / commit / "fcl" / "__init__.py").write_text("changed = True\n")
    argv = ["run", *arguments, "--run-id", "job-4", "--", "true"]
    assert remote_cli.main(argv, environ={}, runner=runner) == 1
    assert not (root / "runs" / "job-4").exists()


# --- 뒤 단위가 채울 빈 패키지 ------------------------------------------------------

EMPTY_PACKAGES = ("fcl.bench.data", "fcl.bench.arms", "fcl.bench.audit", "fcl.runtime.backend")


def _loaded_after(statement):
    code = f"import sys\n{statement}\nprint(*sorted(sys.modules), sep='\\n')"
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    result = subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60,
        check=True,
    )
    return set(result.stdout.split())


def test_importing_the_bench_package_loads_no_part_of_it():
    loaded = _loaded_after("import fcl.bench")
    assert "fcl.bench" in loaded
    assert not loaded & {"fcl.bench.data", "fcl.bench.eval", "fcl.bench.audit", "fcl.bench.arms"}


@pytest.mark.parametrize("name", EMPTY_PACKAGES)
def test_the_empty_packages_can_be_imported_and_say_what_they_are_for(name):
    loaded = _loaded_after(f"import {name}\nassert {name}.__doc__.strip()")
    assert name in loaded
    assert "torch" not in loaded

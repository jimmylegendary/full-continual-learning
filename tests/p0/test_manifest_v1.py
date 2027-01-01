"""run manifest v1: v0 읽기, 더해진 선택 필드, 세계 없는 세션, 세션 예산, arm 목록.

기대값은 명세와 docs에서 손으로 옮긴 것이다. `V0_RECORD`는 v1로 올리기 전의 schema를 읽고
손으로 적은 고정 기록이다(고친 코드로 만들지 않았다).
"""

from __future__ import annotations

import ast
import copy
import inspect
import json
import math

import pytest

from fcl.contracts import canon, protocol, registry
from fcl.contracts.budget import Budget
from fcl.contracts.errors import FormatError
from fcl.runtime import facts, manifest

H = "a" * 64
COMMIT = "b" * 40

V0_RECORD = """
{
  "schema_version": "fcl.run-manifest/v0",
  "run_id": "run-v0-fixed",
  "created_at": "2026-12-23T00:00:00Z",
  "code": {"commit": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", "dirty": false,
           "diff_sha256": null},
  "environment": {
    "lock_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "cpu_model": "Example CPU @ 2.00GHz",
    "cpu_count": 16,
    "threads": 8,
    "pinned_cores": [0, 1],
    "gpu_model": null,
    "gpu_count": 0,
    "gpu_memory_bytes": null,
    "gpu_driver": null,
    "cuda": null,
    "compute_capability": null,
    "libraries": {"python": "3.12.3", "torch": "2.9.1+cpu", "transformers": "4.57.6",
                  "safetensors": "0.6.2"},
    "env": {"PYTHONHASHSEED": "0"},
    "flags": {"--arm": "ctx-full", "--trace": true}
  },
  "model": {
    "id": "example-org/example-model",
    "revision": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "files": {"model.safetensors":
              "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
    "tokenizer_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "chat_template_sha256": null,
    "dtype": "float32",
    "quantization": null
  },
  "data": {
    "generator_version": "g1",
    "world_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "split_id": "dev",
    "question_subset_id": null,
    "seal_manifest_sha256": null
  },
  "execution": {
    "seeds": {"world_seed": 11, "init_seed": null, "order_seed": null, "sample_seed": null,
              "harness_seed": 13},
    "decode": {"strategy": "greedy", "temperature": 0, "top_k": 1, "max_new_tokens": 32,
               "stop_token_ids": [2]},
    "harness": {"served_context_w": 8192, "batch_composition": null, "question_batch": 1,
                "piece_group_size": null},
    "group": "transformer",
    "arm": "ctx-full",
    "checkpoint": null,
    "budget": {"tokens": null, "steps": null, "wall_seconds": null, "flops": null},
    "inputs": {"world/stream.jsonl":
               "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
    "order_file_sha256": null
  }
}
"""

SESSION_BUDGET = {
    "calls": 100,
    "tokens_in": 200000,
    "tokens_out": 5000,
    "state_bytes": None,
    "tool_calls": 0,
    "wall_ms": 1500.5,
}
REPRODUCTION = {
    "levels": {"NMM": 0, "CMS": 2, "SM": 0, "KS": 2, "DR": 0},
    "base": "HuggingFaceTB/SmolLM2-135M-Instruct@" + "0123456789" * 4,
    "fn": "exact",
    "grad": "first-order",
    "code": "own",
    "scale": "1/1000",
}
BRANCH = {"site": "down-all", "rank": 8, "k": [1, 2, 4], "eta": [0.1, 0.03]}


def _built(**overrides):
    arguments = dict(
        run_id="run-0001",
        created_at="2026-12-23T00:00:00Z",
        code={"commit": COMMIT, "dirty": False, "diff_sha256": None},
        environment=manifest.environment_record(
            facts={
                "cpu_model": "Example CPU", "cpu_count": 16,
                "libraries": {"python": "3.12.3", "torch": "2.9.1+cpu",
                              "transformers": "4.57.6", "safetensors": "0.6.2"},
            },
            lock_sha256=H, environ={}, argv=[], threads=8,
        ),
        model={"id": "example-org/example-model", "revision": COMMIT,
               "files": {"model.safetensors": H}, "tokenizer_sha256": H,
               "chat_template_sha256": None, "dtype": "float32", "quantization": None},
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


def _with(record, path, value):
    """`path`(점으로 나눈 key)에 `value`를 넣은 사본."""
    changed = copy.deepcopy(record)
    node = changed
    *parents, leaf = path.split(".")
    for key in parents:
        node = node[key]
    node[leaf] = value
    return changed


def _without(record, path):
    changed = copy.deepcopy(record)
    node = changed
    *parents, leaf = path.split(".")
    for key in parents:
        node = node[key]
    del node[leaf]
    return changed


def _accepted(record, folder):
    """검사, 쓰기, 읽기가 모두 받고 읽은 것이 같다."""
    manifest.validate_manifest(record)
    folder.mkdir(exist_ok=True)
    sealed = manifest.write_manifest(folder, record)
    assert manifest.read_manifest(folder, sealed) == record
    (folder / manifest.MANIFEST_NAME).unlink()


def _rejected(record, folder):
    """검사, 쓰기, 읽기가 모두 거부하고 파일이 생기지 않는다."""
    with pytest.raises(manifest.ManifestError):
        manifest.validate_manifest(record)
    folder.mkdir(exist_ok=True)
    with pytest.raises(manifest.ManifestError):
        manifest.write_manifest(folder, record)
    assert not (folder / manifest.MANIFEST_NAME).exists()
    # 손으로 쓴 파일은 읽을 때 걸린다.
    (folder / manifest.MANIFEST_NAME).write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(manifest.ManifestError):
        manifest.read_manifest(folder)
    (folder / manifest.MANIFEST_NAME).unlink()


# --- 판 -----------------------------------------------------------------------


def test_new_records_are_v1(tmp_path):
    assert manifest.MANIFEST_SCHEMA_VERSION == "fcl.run-manifest/v1"
    record = _built()
    assert record["schema_version"] == "fcl.run-manifest/v1"
    _accepted(record, tmp_path / "run")


def test_a_hand_written_v0_record_is_still_read(tmp_path):
    record = json.loads(V0_RECORD)
    manifest.validate_manifest(record)
    (tmp_path / manifest.MANIFEST_NAME).write_text(V0_RECORD, encoding="utf-8")
    assert manifest.read_manifest(tmp_path) == record


def test_a_v0_record_is_read_but_not_written(tmp_path):
    with pytest.raises(manifest.ManifestError, match="v1"):
        manifest.write_manifest(tmp_path, json.loads(V0_RECORD))
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    "path, value",
    [
        ("code.source", "git"),
        ("model.weights_origin", "pinned-revision"),
        ("data.no_world", False),
        ("data.tiers", ["in"]),
        ("data.rendering", "obs"),
        ("data.reference_tokenizer_sha256", H),
        ("execution.session_budget", SESSION_BUDGET),
        ("execution.arm_manifest_sha256", H),
        ("execution.contract_version", "fcl.contracts/v0"),
        ("execution.readout_mode", "gen"),
        ("execution.device", "cpu"),
        ("execution.decode.stop_rule", "eos-only"),
        ("reproduction", REPRODUCTION),
        ("thresholds_version", "thr-v1"),
        ("branch", BRANCH),
        ("environment.libraries.tokenizers", "0.22.2"),
        ("environment.flags.--cell", "in"),
        ("environment.flags.--served-w", "8192"),
        ("environment.flags.--device", "cpu"),
        ("environment.flags.--dtype", "float32"),
    ],
)
def test_a_v1_field_makes_a_v0_record_invalid_and_a_v1_record_stays_valid(tmp_path, path, value):
    old = _with(json.loads(V0_RECORD), path, value)
    with pytest.raises(manifest.ManifestError):
        manifest.validate_manifest(old)
    (tmp_path / manifest.MANIFEST_NAME).write_text(json.dumps(old), encoding="utf-8")
    with pytest.raises(manifest.ManifestError):
        manifest.read_manifest(tmp_path)
    # 같은 값이 v1에서는 받아들여진다.
    record = _with(_built(), path, value)
    if path == "execution.session_budget":
        assert record["execution"]["budget"] == dict.fromkeys(
            ("tokens", "steps", "wall_seconds", "flops"))
    manifest.validate_manifest(record)


def test_the_null_rules_of_v1_do_not_reach_v0():
    for path in ("model.revision", "data.world_sha256", "execution.seeds.world_seed"):
        with pytest.raises(manifest.ManifestError):
            manifest.validate_manifest(_with(json.loads(V0_RECORD), path, None))


@pytest.mark.parametrize(
    "path",
    [
        "extra", "code.extra", "model.extra", "data.extra", "execution.extra",
        "execution.budget.extra", "environment.libraries.numpy", "execution.decode.extra",
    ],
)
def test_v1_still_rejects_unknown_fields(tmp_path, path):
    _rejected(_with(_built(), path, "x"), tmp_path / "run")


def test_events_still_reject_unknown_fields(tmp_path):
    with pytest.raises(manifest.ManifestError, match="allow list"):
        manifest.append_event(tmp_path, "start", "2026-12-23T00:00:00Z", extra=1)
    assert not (tmp_path / manifest.EVENTS_NAME).exists()


@pytest.mark.parametrize("version", ["fcl.run-manifest/v2", "fcl.done/v0", None, 1])
def test_an_unknown_schema_version_is_rejected(tmp_path, version):
    _rejected(_with(_built(), "schema_version", version), tmp_path / "run")


# --- 가중치의 출처 -----------------------------------------------------------------


@pytest.mark.parametrize(
    "origin, revision, good",
    [
        ("pinned-revision", COMMIT, True),
        ("random-init", None, True),
        (None, COMMIT, True),  # 출처를 적지 않은 기록은 revision이 있어야 한다
        (None, None, False),
        ("pinned-revision", None, False),
        ("random-init", COMMIT, False),
    ],
)
def test_revision_is_null_exactly_for_random_weights(tmp_path, origin, revision, good):
    record = _with(_built(), "model.revision", revision)
    if origin is not None:
        record["model"]["weights_origin"] = origin
    (_accepted if good else _rejected)(record, tmp_path / "run")


@pytest.mark.parametrize("origin", ["pinned", "Random-Init", "", None, 1])
def test_weights_origin_is_one_of_the_contract_names(tmp_path, origin):
    _rejected(_with(_built(), "model.weights_origin", origin), tmp_path / "run")


# --- 세계 없는 세션 -------------------------------------------------------------------

WORLD_FIELDS = (
    "data.generator_version",
    "data.world_sha256",
    "data.split_id",
    "execution.seeds.world_seed",
)


def _no_world():
    record = _built()
    record["data"]["no_world"] = True
    for path in WORLD_FIELDS:
        record = _with(record, path, None)
    return record


def test_a_session_without_a_world_has_four_nulls(tmp_path):
    _accepted(_no_world(), tmp_path / "run")
    built = _built(
        data={"no_world": True, "generator_version": None, "world_sha256": None,
              "split_id": None, "question_subset_id": None, "seal_manifest_sha256": None},
        world_seed=None,
    )
    assert built["execution"]["seeds"]["world_seed"] is None
    _accepted(built, tmp_path / "built")


@pytest.mark.parametrize("path", WORLD_FIELDS)
def test_without_the_mark_none_of_the_four_may_be_null(tmp_path, path):
    _rejected(_with(_built(), path, None), tmp_path / "run")
    _rejected(_with(_with(_built(), "data.no_world", False), path, None), tmp_path / "false")


@pytest.mark.parametrize(
    "path, value",
    [("data.generator_version", "g1"), ("data.world_sha256", H), ("data.split_id", "dev"),
     ("execution.seeds.world_seed", 11)],
)
def test_with_the_mark_none_of_the_four_may_have_a_value(tmp_path, path, value):
    _rejected(_with(_no_world(), path, value), tmp_path / "run")


@pytest.mark.parametrize("value", [1, "true", None])
def test_the_no_world_mark_is_a_boolean(tmp_path, value):
    _rejected(_with(_built(), "data.no_world", value), tmp_path / "run")


def test_a_session_without_a_world_cannot_be_sealed_worlds(tmp_path):
    record = _with(_no_world(), "environment.flags", {"--worlds": "sealed"})
    _rejected(record, tmp_path / "run")


# --- 세션 예산 -------------------------------------------------------------------


def test_a_session_budget_round_trips_into_the_same_budget(tmp_path):
    record = _built(session_budget=SESSION_BUDGET)
    sealed = manifest.write_manifest(tmp_path, record)
    read = manifest.read_manifest(tmp_path, sealed)["execution"]["session_budget"]
    assert read == SESSION_BUDGET
    assert Budget.from_mapping(read) == Budget.from_mapping(SESSION_BUDGET)
    assert type(read["calls"]) is int and type(read["wall_ms"]) is float


def _contract_accepts(budget):
    try:
        canon.check_record(budget, canon.compile_schema(protocol.BUDGET_SCHEMA), "budget")
        Budget.from_mapping(budget)
    except FormatError:
        return False
    return True


BAD_BUDGETS = {
    "float-calls": {**SESSION_BUDGET, "calls": 1.0},
    "bool-calls": {**SESSION_BUDGET, "calls": True},
    "negative-calls": {**SESSION_BUDGET, "calls": -1},
    "missing-item": {k: v for k, v in SESSION_BUDGET.items() if k != "tool_calls"},
    "unknown-item": {**SESSION_BUDGET, "steps": 1},
    "text-item": {**SESSION_BUDGET, "tokens_in": "10"},
    "negative-wall": {**SESSION_BUDGET, "wall_ms": -0.5},
    "infinite-wall": {**SESSION_BUDGET, "wall_ms": math.inf},
    "nan-wall": {**SESSION_BUDGET, "wall_ms": math.nan},
    # 파일에 그대로 쓸 수 없는 실수. 계약의 `Budget`이 거부한다
    "unwritable-wall": {**SESSION_BUDGET, "wall_ms": 1e23},
    "null": None,
}


@pytest.mark.parametrize("budget", BAD_BUDGETS.values(), ids=BAD_BUDGETS.keys())
def test_what_the_contract_rejects_the_manifest_rejects(tmp_path, budget):
    assert budget is None or not _contract_accepts(budget)
    with pytest.raises(manifest.ManifestError):
        _built(session_budget={} if budget is None else budget)
    record = _with(_built(), "execution.session_budget", budget)
    with pytest.raises(manifest.ManifestError):
        manifest.write_manifest(tmp_path, record)
    assert list(tmp_path.iterdir()) == []
    (tmp_path / manifest.MANIFEST_NAME).write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(manifest.ManifestError):
        manifest.read_manifest(tmp_path)


@pytest.mark.parametrize(
    "limit", [2**53 + 1, 10**30, 10**5000], ids=["2**53+1", "10**30", "10**5000"])
def test_a_large_integer_limit_follows_the_contract(tmp_path, limit):
    budget = {**SESSION_BUDGET, "tokens_in": limit}
    assert _contract_accepts(budget)
    record = _built(session_budget=budget)
    sealed = manifest.write_manifest(tmp_path, record)
    read = manifest.read_manifest(tmp_path, sealed)["execution"]["session_budget"]
    assert type(read["tokens_in"]) is int and read["tokens_in"] == limit


@pytest.mark.parametrize("slot", ["tokens", "steps", "wall_seconds", "flops"])
def test_the_old_budget_slots_are_null_next_to_a_session_budget(tmp_path, slot):
    record = _with(_built(session_budget=SESSION_BUDGET), f"execution.budget.{slot}", 1)
    _rejected(record, tmp_path / "run")
    # session_budget이 없으면 옛 칸은 그대로 쓴다.
    _accepted(_with(_built(), f"execution.budget.{slot}", 1), tmp_path / "old")


def test_the_session_budget_schema_is_the_contract_object():
    properties = manifest.MANIFEST_SCHEMA["properties"]["execution"]["properties"]
    assert properties["session_budget"] is protocol.BUDGET_SCHEMA


# --- 더해진 선택 필드 -----------------------------------------------------------------

GOOD = {
    "code.source": ["git", "bootstrap", "test"],
    "data.tiers": [["in"], ["near"], ["in", "near", "over2"], ["near", "over2"]],
    "data.rendering": ["obs", "doc"],
    "data.reference_tokenizer_sha256": [H],
    "execution.arm_manifest_sha256": [H],
    "execution.contract_version": ["fcl.contracts/v0"],
    "execution.readout_mode": ["gen", "choice-gen", "choice-pmi"],
    "execution.device": ["cpu", "cuda", "cuda:0", "cuda:12"],
    "execution.decode.stop_rule": ["newline-after-text", "eos-only"],
    "reproduction": [REPRODUCTION, {**REPRODUCTION, "levels": {"KS": 3}, "base": "m",
                                    "grad": "second-order", "scale": "0.001"}],
    "thresholds_version": ["thr-v1", "2026-12-23", "p1.0"],
    "branch": [BRANCH, {"site": "down", "rank": 1, "k": [1], "eta": [1]}],
    "environment.libraries.tokenizers": ["0.22.2"],
}
BAD = {
    "code.source": ["rsync", "Git", None],
    "data.tiers": [[], ["near", "in"], ["in", "in"], ["in", "over4"], ["over2", "near"], "in",
                   None],
    "data.rendering": ["both", "OBS", None],
    "data.reference_tokenizer_sha256": ["a" * 63, "A" * 64, None],
    "execution.arm_manifest_sha256": ["abc", None],
    "execution.contract_version": ["fcl.contracts/v9", "v0", None],
    "execution.readout_mode": ["choice", "GEN", "", None],
    "execution.device": ["mps", "cuda:", "cuda:100", "CPU", "", None],
    "execution.decode.stop_rule": ["newline", "eos", None],
    "reproduction": [
        {**REPRODUCTION, "levels": {"KS": 4}},
        {**REPRODUCTION, "levels": {"KS": -1}},
        {**REPRODUCTION, "levels": {"KS": 1.0}},
        {**REPRODUCTION, "levels": {"KS": True}},
        {**REPRODUCTION, "levels": {}},
        {**REPRODUCTION, "levels": {"has space": 1}},
        {**REPRODUCTION, "fn": "the account has little quota left"},
        {**REPRODUCTION, "grad": "host.example.invalid"},
        {**REPRODUCTION, "code": "runner@somehost"},
        {**REPRODUCTION, "scale": "../x"},
        {**REPRODUCTION, "base": "identity.pem"},
        {**REPRODUCTION, "base": "org/model@main"},
        {**REPRODUCTION, "fn": "low\n"},
        {**REPRODUCTION, "code": "id_rsa"},
        {**REPRODUCTION, "extra": "x"},
        {k: v for k, v in REPRODUCTION.items() if k != "scale"},
        None,
    ],
    "thresholds_version": ["", "host.example.invalid", "a sentence", "id/../x", None],
    "branch": [
        {**BRANCH, "site": "Down All"},
        {**BRANCH, "rank": 0},
        {**BRANCH, "rank": 8.0},
        {**BRANCH, "rank": True},
        {**BRANCH, "k": []},
        {**BRANCH, "k": [0]},
        {**BRANCH, "k": [1, 1]},
        {**BRANCH, "k": [1.0]},
        {**BRANCH, "eta": []},
        {**BRANCH, "eta": [0]},
        {**BRANCH, "eta": [-0.1]},
        {**BRANCH, "eta": [0.1, 0.1]},
        {**BRANCH, "eta": [math.inf]},
        {**BRANCH, "eta": [math.nan]},
        {**BRANCH, "extra": 1},
        {k: v for k, v in BRANCH.items() if k != "eta"},
        None,
    ],
    "environment.libraries.tokenizers": ["", None],
}


def _cases(table):
    return [(path, index, value) for path, values in table.items()
            for index, value in enumerate(values)]


def _ids(table):
    return [f"{path}-{index}" for path, index, _ in _cases(table)]


@pytest.mark.parametrize("path, index, value", _cases(GOOD), ids=_ids(GOOD))
def test_an_optional_field_accepts(tmp_path, path, index, value):
    _accepted(_with(_built(), path, value), tmp_path / "run")


@pytest.mark.parametrize("path, index, value", _cases(BAD), ids=_ids(BAD))
def test_an_optional_field_rejects(tmp_path, path, index, value):
    record = _with(_built(), path, value)
    with pytest.raises(manifest.ManifestError):
        manifest.validate_manifest(record)
    with pytest.raises((manifest.ManifestError, ValueError)):
        manifest.write_manifest(tmp_path, record)
    assert list(tmp_path.iterdir()) == []


def test_the_build_function_takes_every_new_field(tmp_path):
    record = _built(
        session_budget=SESSION_BUDGET,
        arm_manifest_sha256=H,
        contract_version="fcl.contracts/v0",
        readout_mode="choice-pmi",
        device="cuda:0",
        reproduction=REPRODUCTION,
        thresholds_version="thr-v1",
        branch=BRANCH,
    )
    assert record["execution"]["session_budget"] == SESSION_BUDGET
    assert record["execution"]["arm_manifest_sha256"] == H
    assert record["execution"]["contract_version"] == "fcl.contracts/v0"
    assert record["execution"]["readout_mode"] == "choice-pmi"
    assert record["execution"]["device"] == "cuda:0"
    assert record["reproduction"] == REPRODUCTION
    assert record["thresholds_version"] == "thr-v1"
    assert record["branch"] == BRANCH
    _accepted(record, tmp_path / "run")
    # 주지 않은 것은 key가 없다.
    plain = _built()
    assert not {"reproduction", "thresholds_version", "branch"} & set(plain)
    assert not {"session_budget", "arm_manifest_sha256", "contract_version", "readout_mode",
                "device"} & set(plain["execution"])


@pytest.mark.parametrize("given", [{}, {"readout_mode": None, "device": None}])
def test_without_the_optional_fields_the_manifest_has_the_same_bytes_as_before(tmp_path, given):
    """손으로 적은 `V0_RECORD`의 값으로 만든다. 다른 것은 판의 이름과, 주지 않은 값의 null 셋이다."""
    old = json.loads(V0_RECORD)
    names = ("code", "environment", "model", "data")
    execution = dict(old["execution"])
    del execution["order_file_sha256"]
    record = manifest.build_manifest(
        run_id=old["run_id"], created_at=old["created_at"], **{name: old[name] for name in names},
        **execution.pop("seeds"), **execution, **given,
    )
    manifest.write_manifest(tmp_path, record)
    expected = {**old, "schema_version": "fcl.run-manifest/v1", "parent_run_id": None,
                "intent": None, "product": None}
    text = json.dumps(expected, sort_keys=True, separators=(",", ":"))
    assert (tmp_path / manifest.MANIFEST_NAME).read_bytes() == text.encode() + b"\n"


@pytest.mark.parametrize("given", [{"readout_mode": "choice"}, {"device": "mps"}])
def test_the_build_function_refuses_an_unknown_readout_mode_or_device(given):
    with pytest.raises(manifest.ManifestError):
        _built(**given)


def test_the_library_record_takes_tokenizers_when_the_facts_have_it():
    collected = facts.collect_facts()
    assert collected["libraries"]["tokenizers"] == "0.22.2"
    record = manifest.environment_record(
        facts=collected, lock_sha256=H, environ={}, argv=[], threads=1)
    assert record["libraries"]["tokenizers"] == "0.22.2"
    without = {**collected, "libraries": {**collected["libraries"], "tokenizers": None}}
    record = manifest.environment_record(
        facts=without, lock_sha256=H, environ={}, argv=[], threads=1)
    assert "tokenizers" not in record["libraries"]


# --- 더해진 인자 -------------------------------------------------------------------

FLAG_GOOD = {
    "--cell": ["in", "near", "over2"],
    "--served-w": ["1", "8192", "131072"],
    "--device": ["cpu", "cuda", "cuda:0", "cuda:12"],
    "--dtype": ["float32", "bfloat16", "float16"],
}
FLAG_BAD = {
    "--cell": ["over4", "in,near", "IN", ""],
    "--served-w": ["0", "-1", "08", "1.5", "8k", "1" * 10],
    "--device": ["mps", "cuda:", "cuda:100", "gpu0", "CPU"],
    "--dtype": ["float64", "fp16", "int8"],
}


@pytest.mark.parametrize(
    "flag, value", [(f, v) for f, values in FLAG_GOOD.items() for v in values])
def test_a_new_flag_accepts(tmp_path, flag, value):
    assert manifest.select_flags([flag, value]) == {flag: value}
    _accepted(_with(_built(), "environment.flags", {flag: value}), tmp_path / "run")


@pytest.mark.parametrize(
    "flag, value", [(f, v) for f, values in FLAG_BAD.items() for v in values])
def test_a_new_flag_rejects(tmp_path, flag, value):
    with pytest.raises(manifest.ManifestError):
        manifest.select_flags([f"{flag}={value}"])
    _rejected(_with(_built(), "environment.flags", {flag: value}), tmp_path / "run")


# --- events -----------------------------------------------------------------------

SHA_EVENT_FIELDS = (
    "root_id", "state_digest", "metrics_sha256", "source_ledger_sha256", "manifest_sha256",
    "bundle_sha256", "weights_sha256", "predictions_sha256", "calls_sha256", "reasks_sha256",
    "events_sha256", "model_records_sha256", "derived_sha256", "request_sha256", "text_sha256",
)
EVENT_GOOD = {
    "boot_id": ["0f8fad5b-d9cb-469f-a165-70867728950e", "0123456789abcdef" * 2],
    "segment": ["feed", "task", "sleep", "prep"],
    "tier": ["in", "near", "over2", None],
    "input_index": [1, 40, None],
    "piece_id": ["o-0001", None],
    "item_id": ["q_1"],
    "state_bytes": [0, 2**53 + 1],
    "rebuild": [True, False],
    "contaminated": [True, False],
    "count": [0, 7],
    "snapshot": ["s-1"],
    "error_code": [
        "UNSUPPORTED_OP", "GROUP_NOT_AVAILABLE", "ARM_NOT_AVAILABLE", "FEED_NOT_CLOSED",
        "FEED_CLOSED", "REVISION_MISMATCH", "STATE_MUTATED", "STATE_LOCKED", "BUDGET_EXCEEDED",
        "LEDGER_MISMATCH", "CLOCK_MISMATCH", "SEAL_INVALID", "BAD_REQUEST", "INTERNAL",
    ],
    "action": ["offload", "load"],
    "elapsed_ms": [0, 1500, 0.25],
    "ask_index": [1, 2],
    "tokens_in": [0, 32],
    "reserve_tokens": [0, 40],
    "served_w": [1, 8192],
    **{name: [H] for name in SHA_EVENT_FIELDS},
}
EVENT_BAD = {
    "boot_id": ["host-1", "a" * 31, None],
    "segment": ["warmup", "FEED", None],
    "tier": ["over4", "IN", 1],
    "input_index": [0, -1, 1.0, True, "1"],
    "piece_id": ["a b", "", "../x", 1],
    "item_id": ["q.1", None, ""],
    "state_bytes": [-1, 1.0, True, None],
    "rebuild": [1, "yes", None],
    "contaminated": [0, "no", None],
    "count": [-1, 1.5, True, None],
    "snapshot": ["../x", "a.b", None],
    "error_code": ["NO_SUCH_CODE", "bad_request", "", None, 1, "BAD_REQUEST: a message"],
    "action": ["ls", "show", "OFFLOAD", "", None],
    "elapsed_ms": [-1, -0.5, True, "1500", None],
    "ask_index": [0, -1, True, "1", None],
    "tokens_in": [-1, 1.5, True, "32", None],
    "reserve_tokens": [-1, 1.5, True, "40", None],
    "served_w": [0, -1, 1.5, True, "8192", None],
    **{name: ["a" * 63, "A" * 64, "sha256:" + H, None] for name in SHA_EVENT_FIELDS},
}


def test_the_event_tables_cover_every_new_field():
    new = {
        "boot_id", "segment", "tier", "input_index", "piece_id", "root_id", "item_id",
        "state_bytes", "state_digest", "rebuild", "contaminated", "count", "snapshot",
        "metrics_sha256", "source_ledger_sha256", "manifest_sha256", "bundle_sha256",
        "weights_sha256", "predictions_sha256", "calls_sha256", "reasks_sha256", "events_sha256",
        "model_records_sha256", "derived_sha256", "error_code", "action", "elapsed_ms",
        "request_sha256", "text_sha256", "ask_index", "tokens_in", "reserve_tokens", "served_w",
    }  # fmt: skip
    assert set(EVENT_GOOD) == set(EVENT_BAD) == new
    assert new <= set(manifest.EVENT_FIELD_ALLOWLIST)


@pytest.mark.parametrize(
    "name, value", [(n, v) for n, values in EVENT_GOOD.items() for v in values])
def test_an_event_field_accepts(tmp_path, name, value):
    manifest.append_event(tmp_path, "state", "2026-12-23T00:00:00Z", **{name: value})
    line = (tmp_path / manifest.EVENTS_NAME).read_text(encoding="utf-8")
    assert json.loads(line)[name] == value


@pytest.mark.parametrize(
    "name, value", [(n, v) for n, values in EVENT_BAD.items() for v in values])
def test_an_event_field_rejects(tmp_path, name, value):
    with pytest.raises(manifest.ManifestError, match=name) as caught:
        manifest.append_event(tmp_path, "state", "2026-12-23T00:00:00Z", **{name: value})
    assert not (tmp_path / manifest.EVENTS_NAME).exists()
    assert not isinstance(value, str) or len(value) < 4 or value not in str(caught.value)


def test_a_failed_question_is_an_event_with_its_code(tmp_path):
    at = "2026-12-23T00:00:00Z"
    failed = {"tier": "near", "item_id": "F1-q3", "error_code": "UNSUPPORTED_OP"}
    manifest.append_event(tmp_path, "ask-failed", at, **failed)
    line = (tmp_path / manifest.EVENTS_NAME).read_text(encoding="utf-8")
    assert line == (
        '{"at":"2026-12-23T00:00:00Z","error_code":"UNSUPPORTED_OP","event":"ask-failed",'
        '"item_id":"F1-q3","tier":"near"}\n'
    )
    with pytest.raises(manifest.ManifestError, match="error_code"):
        manifest.append_event(tmp_path, "ask-failed", at, **{**failed, "error_code": "REFUSED"})
    assert (tmp_path / manifest.EVENTS_NAME).read_text(encoding="utf-8") == line


# --- arm 이름의 원본 ------------------------------------------------------------------

ALL_ARMS = [name for arms in registry.ARMS.values() for name in arms]


def test_the_run_record_takes_its_arm_names_from_the_registry():
    assert manifest.FLAG_VALUE_FORMATS["--arm"]["enum"] == ALL_ARMS
    arm = manifest.MANIFEST_SCHEMA["properties"]["execution"]["properties"]["arm"]
    assert arm["enum"] == ALL_ARMS
    assert "replay-only" in arm["enum"]
    # 모듈에 arm 이름이 따로 적혀 있지 않다(`base`, `hope`는 다른 뜻으로도 쓰는 낱말이다).
    strings = {
        node.value
        for node in ast.walk(ast.parse(inspect.getsource(manifest)))
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }
    assert not strings & (set(ALL_ARMS) - {"base", "hope"})


def test_a_plus_in_an_arm_name_is_an_ordinary_character(tmp_path):
    assert manifest.select_flags(["--arm", "oracle-ctx+k"]) == {"--arm": "oracle-ctx+k"}
    _accepted(
        _built(
            arm="oracle-ctx+k",
            diagnostic_input={"sha256": H, "k": 4, "fill_tokens": None},
        ),
        tmp_path / "run",
    )
    # `+`가 정규식의 「하나 이상」으로 읽히면 앞의 글자가 되풀이된 이름이 통과한다.
    for wrong in ("oracle-ctxk", "oracle-ctxxk", "oracle-ctx+", "oracle-ctx k"):
        for call in (lambda: manifest.select_flags(["--arm", wrong]), lambda: _built(arm=wrong)):
            with pytest.raises(manifest.ManifestError):
                call()

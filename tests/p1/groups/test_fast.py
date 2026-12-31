"""빠른 가지의 쓰기, 계량, 다시 만들기와 저장본을 소형 CPU 모델로 검사한다."""

from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
import sys
from dataclasses import asdict, astuple, replace
from pathlib import Path

import pytest
import torch
from safetensors.torch import save_file

from fcl.bench.arms.manifest import arm_settings
from fcl.contracts.adapter import BackendSpec, SourcePiece, arm_manifest_sha256, digest_state
from fcl.contracts.errors import BAD_REQUEST, INTERNAL, FormatError
from fcl.model.contracts import arms
from fcl.model.fast.attach import attach
from fcl.model.fast.write import write_steps
from fcl.model.groups.fast import (
    A0_RULE,
    NO_AUGMENT,
    PROVISIONAL,
    STATE_FILE,
    STATE_VERSION,
    FastState,
    WriteRule,
    rebuild,
    write_piece,
)
from fcl.runtime.backend.loader import open_backend
from tests.p0.tiny_model import build_tiny_model, build_tiny_tokenizer
from tests.p1.contract.test_clocks import refused


_TEXTS = (
    "Mina left a blue lamp on the shelf.",
    "Ivo moved the crate into the hall.",
    "Ada counted four white shells by the pier.",
    "Oren placed a note under the gate.",
    "Lina carried the green cup to the yard.",
    "Neri unlocked the tall wooden cabinet.",
)
_NEW_TEXT = "Sora tucked a silver key beneath the rug."
_TENSOR_FILE = "branch.safetensors"
_PATH = "model.layers.0.mlp.down_proj"
_MISSING = object()


def _piece(text):
    return SourcePiece.from_payload({"kind": "obs", "text": text})


_PIECES = tuple(map(_piece, _TEXTS))
_NEW_PIECE = _piece(_NEW_TEXT)


class _RowMeter:
    """실제 backend와 쓰기 코드가 보낸 행을 부른 차례로 모은다."""

    def __init__(self):
        self.rows = []

    def call(self, call_kind, **values):
        self.rows.append({"kind": "call", "call_kind": call_kind, **values})

    def write_step(self, call_kind, *, steps):
        self.rows.append({"kind": "write", "call_kind": call_kind, "steps": steps})


@pytest.fixture(scope="module")
def model_dir(tmp_path_factory):
    folder = tmp_path_factory.mktemp("fast-model")
    tokenizer = build_tiny_tokenizer((*_TEXTS, _NEW_TEXT), folder / "tokenizer", 512)
    return build_tiny_model(tokenizer, folder / "model", seed=0)


def _backend(model_dir, dtype="float32", served_w=128):
    meter = _RowMeter()
    spec = BackendSpec("tiny-fast", None, "cpu", dtype, served_w)
    backend = open_backend(spec, meter, model_dir=model_dir, raw_sink=[].append)
    return backend, meter


def _hope_manifest(rule):
    common = {key: value for key, value in arm_settings("base", True).items()
              if key not in ("arm", "context")}
    return arms.arm_manifest("hope-nosleep", {
        **common,
        **asdict(rule),
        "ol1_checkpoint_id": None,
        "ol1_checkpoint_sha256": None,
        "repro_tag": "fast-test",
    })


def _rule(k_w=3, seed=0, eta=1.0):
    return WriteRule(seed, eta, k_w, 1.0, "normal-std-inv-sqrt-in", "none")


def _same_branch(actual, expected):
    assert actual is not None and expected is not None
    assert set(actual) == set(expected)
    for name in expected:
        for got, want in zip(actual[name], expected[name], strict=True):
            assert got.shape == want.shape
            assert got.dtype == want.dtype
            assert torch.equal(got, want), name


def _branch_hash(branch):
    if branch is None:
        return None
    digest = hashlib.sha256()
    for name, pair in sorted(branch.items()):
        for tensor in pair:
            header = (name, tuple(tensor.shape), str(tensor.dtype))
            digest.update(json.dumps(header).encode("utf-8"))
            digest.update(tensor.contiguous().view(torch.uint8).numpy().tobytes())
    return digest.hexdigest()


def _state_report(state):
    return {
        "branch": _branch_hash(state.branch),
        "live": list(state.live),
        "received": list(state.received),
        "updates": state.updates,
        "read": state.read,
        "fed": state.fed,
        "seq": state.seq,
    }


def _write_all(backend, meter, pieces):
    state = FastState()
    for piece in pieces:
        state, _ = write_piece(backend, meter, _rule(), state, piece)
    return state


@pytest.mark.parametrize(
    ("dtype", "steps", "seed"),
    [("float32", 1, 0), ("float32", 3, 0), ("bfloat16", 1, 0), ("bfloat16", 3, 0),
     ("float32", 3, 2001)],
    ids=["fp32-k1", "fp32-k3", "bf16-k1", "bf16-k3", "nonzero-seed"],
)
def test_write_matches_direct_and_is_metered(model_dir, dtype, steps, seed):
    backend, meter = _backend(model_dir, dtype)
    reference, _ = _backend(model_dir, dtype)
    original_weights = backend.weights_sha256()
    state, direct = FastState(), None
    rule = _rule(steps, seed)
    assert next(backend._model.parameters()).dtype == getattr(torch, dtype)

    for index, piece in enumerate(_PIECES, start=1):
        ids = reference.encode(piece.text, template=False)
        with reference.autograd("train") as model, attach(model, init_seed=seed) as branch:
            start = branch.state if direct is None else direct
            direct, record = write_steps(model, branch, start, ids, steps, 1.0, clip_norm=1.0)
        assert not record.diverged

        old_hash = _branch_hash(state.branch)
        previous = state
        state, tflop = write_piece(backend, meter, rule, previous, piece)
        assert _branch_hash(previous.branch) == old_hash
        _same_branch(state.branch, direct)
        assert all(tensor.dtype == torch.float32 for pair in state.branch.values() for tensor in pair)
        assert state.read == len(ids)
        assert state.updates == index * steps
        assert state.live == state.received == tuple(p.root_id for p in _PIECES[:index])

        assert len(meter.rows) == 2 * index
        call, write = meter.rows[-2:]
        assert call["kind"] == "call" and call["call_kind"] == "train"
        assert call["n_forward"] == call["n_backward"] == steps
        assert call["tokens_in_logical"] == steps * len(ids)
        assert call["tokens_out"] == 0
        assert call["tflop_est"] == tflop > 0
        assert write == {"kind": "write", "call_kind": "train", "steps": steps}

    assert sum(row["n_backward"] for row in meter.rows[::2]) == 6 * steps
    assert sum(row["steps"] for row in meter.rows[1::2]) == 6 * steps
    assert state.bytes == 6144  # 두 층의 (8 × 64, 32 × 8) fp32 행렬
    assert backend.weights_sha256() == original_weights


def test_equivalent_large_integer_and_float_write_clip(model_dir):
    integer_rule = replace(_rule(), write_clip=10**20)
    float_rule = replace(_rule(), write_clip=1e20)
    integer_manifest = _hope_manifest(integer_rule)
    float_manifest = _hope_manifest(float_rule)
    assert type(integer_manifest["write_clip"]) is int
    assert type(float_manifest["write_clip"]) is float
    assert arm_manifest_sha256(integer_manifest) == arm_manifest_sha256(float_manifest)

    integer_backend, integer_meter = _backend(model_dir)
    float_backend, float_meter = _backend(model_dir)
    integer_state, integer_tflop = write_piece(
        integer_backend, integer_meter, integer_rule, FastState(), _PIECES[0]
    )
    float_state, float_tflop = write_piece(
        float_backend, float_meter, float_rule, FastState(), _PIECES[0]
    )
    assert integer_state.updates == float_state.updates == 3
    assert _branch_hash(integer_state.branch) == _branch_hash(float_state.branch)
    _same_branch(integer_state.branch, float_state.branch)
    assert len(integer_meter.rows) == len(float_meter.rows) == 2
    for integer_row, float_row in zip(integer_meter.rows, float_meter.rows, strict=True):
        assert {key: value for key, value in integer_row.items() if key != "wall_ms"} == {
            key: value for key, value in float_row.items() if key != "wall_ms"
        }
    for meter, tflop in ((integer_meter, integer_tflop), (float_meter, float_tflop)):
        call, write = meter.rows
        assert call["kind"] == "call" and call["call_kind"] == "train"
        assert call["n_forward"] == call["n_backward"] == 3
        assert call["tflop_est"] == tflop > 0
        assert write == {"kind": "write", "call_kind": "train", "steps": 3}


def test_large_integer_write_clip_is_accepted_and_writes(model_dir):
    rule = replace(_rule(), write_clip=10**39)
    backend, meter = _backend(model_dir)
    state, tflop = write_piece(backend, meter, rule, FastState(), _PIECES[0])
    assert state.branch is not None and state.updates == 3
    assert tflop > 0
    assert meter.rows[0]["n_forward"] == meter.rows[0]["n_backward"] == 3
    assert meter.rows[1] == {"kind": "write", "call_kind": "train", "steps": 3}


def test_small_write_clip_changes_output_and_matches_direct_write(model_dir):
    backend, meter = _backend(model_dir)
    baseline, _ = write_piece(backend, meter, _rule(), FastState(), _PIECES[0])

    clip = 1e-6
    clipped_backend, clipped_meter = _backend(model_dir)
    clipped_rule = replace(_rule(), write_clip=clip)
    clipped, _ = write_piece(clipped_backend, clipped_meter, clipped_rule, FastState(), _PIECES[0])

    reference, _ = _backend(model_dir)
    ids = reference.encode(_PIECES[0].text, template=False)
    with reference.autograd("train") as model, attach(model, init_seed=clipped_rule.a0_seed) as branch:
        direct, record = write_steps(
            model, branch, branch.state, ids, clipped_rule.k_w, clipped_rule.eta, clip_norm=clip
        )
    assert not record.diverged
    assert any(record.clip_ratios)
    assert _branch_hash(clipped.branch) != _branch_hash(baseline.branch)
    _same_branch(clipped.branch, direct)


def test_token_limit_is_checked_before_opening_autograd(model_dir):
    backend, meter = _backend(model_dir, served_w=8)
    for text, count in (("!", 1), ("!!!!!!!!!", 9)):
        assert len(backend.encode(text, template=False)) == count
        with refused(BAD_REQUEST, "tokens"):
            write_piece(backend, meter, _rule(), FastState(), _piece(text))
        assert meter.rows == []

    for index, (text, count) in enumerate((("!!", 2), ("!!!!!!!!", 8)), start=1):
        assert len(backend.encode(text, template=False)) == count
        state, _ = write_piece(backend, meter, _rule(), FastState(), _piece(text))
        assert state.read == count
        assert len(meter.rows) == index * 2


def _hook_counts(model):
    assert all(not hasattr(module, "_fcl_fast_attached") for module in model.modules())
    assert all(parameter.grad is None for parameter in model.parameters())
    return {
        name: (len(module._forward_hooks), len(module._forward_pre_hooks),
               len(module._backward_hooks), len(module._backward_pre_hooks))
        for name, module in model.named_modules()
    }


def test_divergence_meters_completed_updates_and_detaches(model_dir):
    backend, meter = _backend(model_dir)
    starting = _write_all(backend, meter, _PIECES[:1])
    saved = _state_report(starting)
    original_hooks = _hook_counts(backend._model)
    meter.rows.clear()

    with refused(INTERNAL, "the write of a piece diverged at step 1"):
        write_piece(backend, meter, _rule(eta=10**39), starting, _PIECES[1])

    assert [row["kind"] for row in meter.rows] == ["call", "write"]
    assert meter.rows[0]["n_forward"] == meter.rows[0]["n_backward"] == 1
    assert meter.rows[1] == {"kind": "write", "call_kind": "train", "steps": 1}
    assert _state_report(starting) == saved
    assert _hook_counts(backend._model) == original_hooks


def test_divergence_before_update_has_no_write_row(model_dir):
    backend, meter = _backend(model_dir)
    state = _write_all(backend, meter, _PIECES[:1])
    poisoned = replace(state, branch={
        name: (torch.full_like(a, 1e30), torch.full_like(b, 1e30))
        for name, (a, b) in state.branch.items()
    })
    original_hooks = _hook_counts(backend._model)
    saved = _state_report(poisoned)
    meter.rows.clear()

    with refused(INTERNAL, "the write of a piece diverged at step 1"):
        write_piece(backend, meter, _rule(), poisoned, _PIECES[1])

    assert [row["kind"] for row in meter.rows] == ["call"]
    assert meter.rows[0]["n_forward"] == 1
    assert meter.rows[0]["n_backward"] == 0
    assert _state_report(poisoned) == saved
    assert _hook_counts(backend._model) == original_hooks


_REMAINDERS = {
    "remove": (*_PIECES[:2], *_PIECES[3:]),
    "replace": (*_PIECES[:2], _NEW_PIECE, *_PIECES[3:]),
}


def _in_new_process(model_dir, threads, snapshot=None):
    command = [sys.executable, "-m", "tests.p1.groups.test_fast", str(model_dir), str(threads)]
    if snapshot is not None:
        command.append(str(snapshot))
    result = subprocess.run(command, capture_output=True, text=True, timeout=120, check=True)
    report = json.loads(result.stdout)
    assert report.pop("pid") != os.getpid()
    assert report.pop("threads") == threads
    return report


@pytest.mark.parametrize("threads", [1, 4])
def test_rebuild_matches_fresh_writes_and_a_new_process(model_dir, threads):
    previous_threads = torch.get_num_threads()
    torch.set_num_threads(threads)
    try:
        backend, meter = _backend(model_dir)
        original = replace(_write_all(backend, meter, _PIECES), fed=True, seq=12)
        original_report = _state_report(original)
        assert original.updates == 18
        assert len(original.received) == 6
        reports = {}
        for action, (updates, received) in {"remove": (33, 6), "replace": (36, 7)}.items():
            pieces = _REMAINDERS[action]
            meter.rows.clear()
            actual, tflop = rebuild(backend, meter, _rule(), original, pieces)
            assert len(meter.rows) == 2 * len(pieces)
            assert tflop == math.fsum(row["tflop_est"] for row in meter.rows[::2])
            fresh = _write_all(backend, meter, pieces)
            _same_branch(actual.branch, fresh.branch)
            assert _branch_hash(actual.branch) == _branch_hash(fresh.branch)
            assert actual.live == fresh.live == tuple(piece.root_id for piece in pieces)
            expected_received = tuple(piece.root_id for piece in _PIECES)
            if action == "replace":
                expected_received += (_NEW_PIECE.root_id,)
            assert actual.received == expected_received
            assert len(actual.received) == received
            assert actual.updates == updates
            assert actual.read == fresh.read and actual.seq == 12 and actual.fed is False
            reports[action] = _state_report(actual)
        assert _state_report(original) == original_report
        assert _in_new_process(model_dir, threads) == reports
    finally:
        torch.set_num_threads(previous_threads)


def test_empty_rebuild_clears_branch_and_feed_flag(model_dir):
    backend, meter = _backend(model_dir)
    original = replace(_write_all(backend, meter, _PIECES), fed=True, seq=12)
    meter.rows.clear()
    actual, cost = rebuild(backend, meter, _rule(), original, ())
    assert actual.branch is None and actual.bytes == 0
    assert actual.live == ()
    assert actual.fed is False
    assert actual.read == original.read and actual.seq == 12
    assert actual.received == original.received and actual.updates == 18
    assert meter.rows == [] and cost == 0
    assert _digest(actual) == _digest(FastState())


def test_save_restores_all_fields_and_resumes_in_a_new_process(model_dir, tmp_path):
    backend, meter = _backend(model_dir)
    original = replace(_write_all(backend, meter, _PIECES), fed=True, seq=34)
    first, second = tmp_path / "first", tmp_path / "second"
    original.save(first)
    original.save(second)
    assert {path.name for path in first.iterdir()} == {"fast_state.json", "branch.safetensors"}
    for name in ("fast_state.json", "branch.safetensors"):
        assert (first / name).read_bytes() == (second / name).read_bytes()

    contents = (first / "fast_state.json").read_bytes()
    assert contents.endswith(b"\n") and contents.count(b"\n") == 1
    fields = json.loads(contents)
    assert set(fields) == {"version", "live", "received", "updates", "read", "fed", "seq"}
    assert fields == {
        "version": "fcl.model.fast-state/v0", "live": list(original.live),
        "received": list(original.received), "updates": 18, "read": original.read,
        "fed": True, "seq": 34,
    }
    assert all(type(fields[key]) is int for key in ("updates", "read", "seq"))
    assert all(text.encode("utf-8") not in contents for text in _TEXTS)

    loaded = FastState.load(first, torch.device("cpu"))
    assert _state_report(loaded) == _state_report(original)
    _same_branch(loaded.branch, original.branch)
    assert all(tensor.device.type == "cpu" for pair in loaded.branch.values() for tensor in pair)
    continued, _ = write_piece(backend, meter, _rule(), original, _NEW_PIECE)
    assert _in_new_process(model_dir, torch.get_num_threads(), first) == {
        "loaded": _state_report(original), "continued": _state_report(continued),
    }


def test_empty_state_round_trips_without_a_tensor_file(tmp_path):
    original = FastState()
    original.save(tmp_path)
    assert {path.name for path in tmp_path.iterdir()} == {"fast_state.json"}
    restored = FastState.load(tmp_path, "cpu")
    assert restored == original and restored.bytes == 0
    assert STATE_FILE == "fast_state.json" and STATE_VERSION == "fcl.model.fast-state/v0"


@pytest.fixture
def healthy_snapshot(tmp_path):
    root = _PIECES[0].root_id
    branch = {_PATH: (torch.zeros(8, 13), torch.ones(17, 8))}
    state = FastState(branch, (root,), (root,), 3, 9, True, 5)
    state.save(tmp_path)
    restored = FastState.load(tmp_path, "cpu")
    assert _state_report(restored) == _state_report(state)
    return tmp_path, state


def _alter_metadata(folder, field, value):
    path = folder / "fast_state.json"
    fields = json.loads(path.read_bytes())
    if value is _MISSING:
        del fields[field]
    else:
        fields[field] = value
    path.write_text(json.dumps(fields) + "\n", encoding="utf-8")


@pytest.mark.parametrize(
    ("field", "value"),
    [("version", "fcl.model.fast-state/v1"), ("seq", _MISSING), ("extra", 0),
     ("updates", -1), ("read", True), ("seq", "5"), ("seq", 5.0), ("live", "text"),
     ("received", [1]), ("fed", 1)],
    ids=["version", "missing-key", "extra-key", "negative", "boolean", "string", "float",
         "live-type", "received-type", "fed-type"],
)
def test_invalid_saved_metadata(healthy_snapshot, field, value):
    folder, _ = healthy_snapshot
    _alter_metadata(folder, field, value)
    with refused(BAD_REQUEST, "fast_state.json"):
        FastState.load(folder, "cpu")


@pytest.mark.parametrize("field", ["live", "received"])
@pytest.mark.parametrize(
    "root", ["x01", "A" * 64, "0" * 63 + "g"], ids=["short", "uppercase", "nonhex"]
)
def test_invalid_root_id_in_saved_metadata(healthy_snapshot, field, root):
    folder, state = healthy_snapshot
    roots = [root] if field == "live" else [*state.received, root]
    _alter_metadata(folder, field, roots)
    with refused(BAD_REQUEST, "fast_state.json", field, "SHA-256"):
        FastState.load(folder, "cpu")


def test_saved_live_roots_must_have_been_received(healthy_snapshot):
    folder, state = healthy_snapshot
    received = (*state.received, _PIECES[1].root_id)
    _alter_metadata(folder, "received", list(received))
    assert FastState.load(folder, "cpu").received == received

    _alter_metadata(folder, "live", [*state.live, _NEW_PIECE.root_id])
    with refused(BAD_REQUEST, "fast_state.json", "live", "received"):
        FastState.load(folder, "cpu")


def test_saved_live_roots_reject_duplicates(healthy_snapshot):
    folder, state = healthy_snapshot
    _alter_metadata(folder, "live", [*state.live, state.live[0]])
    with pytest.raises(FormatError, match="^BAD_REQUEST:") as caught:
        FastState.load(folder, "cpu")
    assert caught.value.code == BAD_REQUEST
    assert "fast_state.json" in caught.value.message and "live" in caught.value.message


def test_saved_received_roots_reject_duplicates(healthy_snapshot):
    folder, state = healthy_snapshot
    _alter_metadata(folder, "received", [*state.received, state.received[0]])
    with pytest.raises(FormatError, match="^BAD_REQUEST:") as caught:
        FastState.load(folder, "cpu")
    assert caught.value.code == BAD_REQUEST
    assert "fast_state.json" in caught.value.message and "received" in caught.value.message


def test_live_root_with_additional_received_root_round_trips(tmp_path):
    root_one, root_two = (_PIECES[index].root_id for index in (0, 1))
    branch = {_PATH: (torch.zeros(8, 13), torch.ones(17, 8))}
    original = FastState(branch, (root_one,), (root_one, root_two), 3, 9, True, 5)
    original.save(tmp_path)
    restored = FastState.load(tmp_path, "cpu")
    assert restored.live == (root_one,)
    assert restored.received == (root_one, root_two)
    assert _state_report(restored) == _state_report(original)
    _same_branch(restored.branch, original.branch)


@pytest.mark.parametrize("problem", ["missing", "unexpected"])
def test_tensor_file_must_match_live_roots(healthy_snapshot, problem):
    folder, _ = healthy_snapshot
    if problem == "missing":
        (folder / _TENSOR_FILE).unlink()
    else:
        _alter_metadata(folder, "live", [])
    with refused(BAD_REQUEST, _TENSOR_FILE):
        FastState.load(folder, "cpu")


@pytest.mark.parametrize("problem", ["empty", "unpaired", "rank", "transposed", "bf16", "nan"])
def test_invalid_saved_tensors(healthy_snapshot, problem):
    folder, state = healthy_snapshot
    a, b = state.branch[_PATH]
    a_name, b_name = f"{_PATH}.A", f"{_PATH}.B"
    tensors = {
        "empty": {},
        "unpaired": {a_name: a},
        "rank": {a_name: a[:4].clone(), b_name: b[:, :4].contiguous()},
        "transposed": {a_name: a.T.contiguous(), b_name: b.T.contiguous()},
        "bf16": {a_name: a.to(torch.bfloat16), b_name: b},
        "nan": {a_name: a, b_name: torch.full_like(b, float("nan"))},
    }[problem]
    save_file(tensors, folder / _TENSOR_FILE)
    words = (_TENSOR_FILE, "ValueError") if problem == "unpaired" else (_TENSOR_FILE,)
    with refused(BAD_REQUEST, *words):
        FastState.load(folder, "cpu")


def test_saved_tensor_with_wrong_b_rank_is_rejected(healthy_snapshot):
    folder, state = healthy_snapshot
    a, b = state.branch[_PATH]
    save_file({f"{_PATH}.A": a, f"{_PATH}.B": b[:, :4].contiguous()}, folder / _TENSOR_FILE)
    with pytest.raises(FormatError, match="^BAD_REQUEST:") as caught:
        FastState.load(folder, "cpu")
    assert caught.value.code == BAD_REQUEST
    assert _TENSOR_FILE in caught.value.message and "rank" in caught.value.message


def test_invalid_safetensors_header_names_the_file_and_error(healthy_snapshot):
    folder, _ = healthy_snapshot
    (folder / _TENSOR_FILE).write_bytes(b"not a safetensors header")
    with refused(BAD_REQUEST, _TENSOR_FILE, "SafetensorError"):
        FastState.load(folder, "cpu")


def _digest(state):
    return digest_state({"fast": state.digest_part()})


def test_digest_includes_tensor_name_shape_dtype_and_value(healthy_snapshot):
    _, state = healthy_snapshot
    a, b = state.branch[_PATH]
    for field, altered in {
        "name": {"other.layer": (a, b)},
        "shape": {_PATH: (a.reshape(13, 8), b)},
        "dtype": {_PATH: (a.view(torch.int32), b)},
        "value": {_PATH: (a + 1, b)},
    }.items():
        assert _digest(replace(state, branch=altered)) != _digest(state), field


def test_digest_includes_b_only_value_changes(healthy_snapshot):
    _, state = healthy_snapshot
    a, b = state.branch[_PATH]
    altered = replace(state, branch={_PATH: (a, b + 1)})
    assert _digest(altered) != _digest(state)


def test_successful_write_clears_fed_flag(model_dir):
    backend, meter = _backend(model_dir)
    starting = replace(_write_all(backend, meter, _PIECES[:1]), fed=True)
    updated, _ = write_piece(backend, meter, _rule(), starting, _PIECES[1])
    assert starting.fed is True
    assert updated.fed is False
    assert updated.live == (*starting.live, _PIECES[1].root_id)


def test_digest_excludes_all_six_metadata_fields(healthy_snapshot):
    _, state = healthy_snapshot
    for field, value in {
        "live": (_NEW_PIECE.root_id,), "received": (_NEW_PIECE.root_id,),
        "updates": 42, "read": 12, "fed": False, "seq": 20,
    }.items():
        assert _digest(replace(state, **{field: value})) == _digest(state), field


def test_provisional_write_rule():
    assert (A0_RULE, NO_AUGMENT) == ("normal-std-inv-sqrt-in", "none")
    assert astuple(PROVISIONAL) == (0, 1.0, 3, 1.0, "normal-std-inv-sqrt-in", "none")


@pytest.mark.parametrize("field", ["eta", "write_clip"])
@pytest.mark.parametrize("value", [0, -1, float("nan"), float("inf"), True, "1"])
def test_rejects_nonpositive_or_nonfinite_write_settings(field, value):
    with refused(BAD_REQUEST, field):
        replace(PROVISIONAL, **{field: value})


@pytest.mark.parametrize(
    ("field", "value"),
    [("k_w", 0), ("k_w", 6), ("k_w", 2.0), ("k_w", True), ("a0_seed", -1),
     ("a0_seed", 0.0), ("a0_seed", True), ("a0_rule", "other"), ("augment_stage", "other")],
)
def test_rejects_invalid_steps_seed_and_rules(field, value):
    with refused(BAD_REQUEST, field):
        replace(PROVISIONAL, **{field: value})


def test_accepts_write_rule_boundaries():
    low = replace(PROVISIONAL, a0_seed=0, k_w=1, eta=10**39)
    high = replace(PROVISIONAL, a0_seed=2001, k_w=5)
    assert (low.a0_seed, low.k_w, low.eta) == (0, 1, 10**39)
    assert (high.a0_seed, high.k_w) == (2001, 5)


if __name__ == "__main__":
    torch.set_num_threads(int(sys.argv[2]))
    backend, meter = _backend(Path(sys.argv[1]))
    if len(sys.argv) == 4:
        loaded = FastState.load(Path(sys.argv[3]), "cpu")
        continued, _ = write_piece(backend, meter, _rule(), loaded, _NEW_PIECE)
        report = {"loaded": _state_report(loaded), "continued": _state_report(continued)}
    else:
        start = replace(_write_all(backend, meter, _PIECES), fed=True, seq=12)
        report = {
            action: _state_report(rebuild(backend, meter, _rule(), start, pieces)[0])
            for action, pieces in _REMAINDERS.items()
        }
    print(json.dumps({"pid": os.getpid(), "threads": torch.get_num_threads(), **report}))

"""저장, 불러오기, 복원 검사(toy_world_spec.md 9.4절)."""

from __future__ import annotations

import hashlib
import json

import pytest
import torch
from safetensors import safe_open
from safetensors.torch import load_file, save_file

from experiments.p1.spk1.common import ids
from fcl.model.fast import store
from fcl.model.fast.attach import attach
from fcl.model.fast.branch import a0_sha256, tensor_sha256
from fcl.model.fast.write import write_steps
from tests.p1.test_fast_common import clone, model, same, tokens

# toy_world_spec.md 9.4절의 meta.json 항목 -> key. 저장소의 상수와 따로 적는다.
ITEMS = {
    "가지 id": ["branch_id"],
    "기반의 revision과 가중치 sha256": ["base_model_revision", "base_weights_sha256"],
    "자리와 rank": ["site", "rank"],
    "쓰는 행렬의 목록": ["matrices"],
    "k": ["k"],
    "쓰기 설정 전체와 그 hash": ["write_settings", "write_settings_sha256"],
    "init_seed": ["init_seed"],
    "A0의 sha256": ["a0_sha256"],
    "쓴 조각 id의 순서 있는 목록": ["source_root_ids"],
    "부모 가지 id": ["parent_versions"],
    "step마다의 손실과 clip 비율": ["losses", "clip_ratios"],
    "쓰기 단계의 발산 표시": ["diverged", "diverged_step"],
    "보조 생성의 비유한 수": ["aux_nonfinite_generations"],
    "텐서 내용의 sha256": ["content_hashes"],
    "복원 검사의 결과": ["restore_check"],
    "코드 경로의 내용 hash와 commit": ["code_sha256", "code_commit"],
}
KEYS = [key for keys in ITEMS.values() for key in keys]
PIECE_ID = "toy1-cal-1000/c0/p1"


def written_branch(k=3, eta=1.0):
    built = model(scale=12).requires_grad_(False)
    attachment = attach(built, init_seed=100)
    empty = attachment.state
    state, record = write_steps(built, attachment, empty, tokens(), k, eta)
    return attachment, empty, state, record


def caller_meta(empty, record, **over):
    settings = ids.write_settings(eta=1.0)
    digest = ids.write_settings_hash(settings)
    meta = {
        "branch_id": ids.branch_id(
            "toy1-cal-1000/c0", "s135", ids.SITE_DOWN_ALL_R8, digest, 3, 100, "solo-p1"
        ),
        "base_model_revision": ids.TINY_MODEL_REVISION,
        "base_weights_sha256": {"model.safetensors": "a" * 64},
        "site": "down-all",
        "rank": 8,
        "k": 3,
        "write_settings": settings,
        "write_settings_sha256": digest,
        "init_seed": 100,
        "a0_sha256": a0_sha256(empty),
        "source_root_ids": [PIECE_ID],
        "parent_versions": [],
        "losses": record.losses,
        "clip_ratios": record.clip_ratios,
        "diverged": record.diverged,
        "diverged_step": record.diverged_step,
        "aux_nonfinite_generations": 0,
        "code_sha256": "b" * 64,
        "code_commit": "c" * 40,
    }
    return {**meta, **over}


@pytest.fixture(scope="module")
def branch():
    return written_branch()


def save(folder, branch, **over):
    attachment, empty, state, record = branch
    over.setdefault("store_tensors", True)
    stored = over.pop("store_tensors")
    return store.save_branch(
        folder,
        state,
        caller_meta(empty, record, **over),
        store_tensors=stored,
        attachment=attachment,
        token_ids=tokens(),
    )


def test_the_write_settings_keys_are_those_of_the_run():
    assert sorted(store.WRITE_SETTING_KEYS) == sorted(ids.WRITE_SETTING_KEYS)
    assert sorted(store.META_KEYS) == sorted(KEYS)


def test_a_stored_branch_has_the_named_tensors_and_every_item(tmp_path, branch):
    attachment, empty, state, record = branch
    returned = save(tmp_path / "b", branch)
    paths = [f"model.layers.{i}.mlp.down_proj" for i in range(2)]
    with safe_open(tmp_path / "b" / "branch.safetensors", framework="pt") as handle:
        assert sorted(handle.keys()) == sorted(f"{p}.{s}" for p in paths for s in "AB")
        assert {handle.get_slice(k).get_dtype() for k in handle.keys()} == {"F32"}

    meta = json.loads((tmp_path / "b" / "meta.json").read_text(encoding="utf-8"))
    assert sorted(meta) == sorted(KEYS)
    assert meta == json.loads(json.dumps(returned))
    assert meta["matrices"] == [
        {"module_path": p, "in_dim": 128, "out_dim": 48, "rank": 8} for p in paths
    ]

    content, initial = hashlib.sha256(), hashlib.sha256()
    for path in sorted(paths):
        for tensor in state[path]:
            content.update(tensor.numpy().astype("<f4").tobytes())
        initial.update(empty[path][0].numpy().astype("<f4").tobytes())
    assert meta["content_hashes"] == {"tensors": content.hexdigest()}
    assert meta["a0_sha256"] == initial.hexdigest()
    assert meta["restore_check"] == {"content_sha256": True, "logits": True, "passed": True}
    assert same(store.load_tensors(tmp_path / "b"), state)


def test_a_branch_without_tensors_keeps_only_the_meta(tmp_path, branch):
    state = branch[2]
    meta = save(tmp_path, branch, store_tensors=False)
    assert [p.name for p in tmp_path.iterdir()] == ["meta.json"]
    assert meta["restore_check"] is None
    assert store.read_meta(tmp_path)["content_hashes"] == {"tensors": tensor_sha256(state)}


@pytest.mark.parametrize("key", KEYS)
def test_a_missing_item_refuses_the_save(tmp_path, branch, key):
    full = save(tmp_path / "full", branch)
    del full[key]
    (tmp_path / "again").mkdir()
    with pytest.raises(ValueError, match=key):
        store.write_meta(tmp_path / "again", full)
    assert not list((tmp_path / "again").iterdir())

    attachment, empty, state, record = branch
    meta = caller_meta(empty, record)
    if key in meta:
        del meta[key]
        with pytest.raises(ValueError, match=key):
            store.save_branch(tmp_path / "other", state, meta, store_tensors=False)
        assert not (tmp_path / "other").exists()


@pytest.mark.parametrize("key", sorted(ids.WRITE_SETTING_KEYS))
def test_a_missing_write_setting_refuses_the_save(tmp_path, branch, key):
    settings = ids.write_settings(eta=1.0)
    del settings[key]
    with pytest.raises(ValueError, match=key):
        save(tmp_path / "b", branch, write_settings=settings)
    assert not (tmp_path / "b").exists()


@pytest.mark.parametrize(
    "over",
    [
        {"code_commit": None},
        {"a0_sha256": "short"},
        {"base_weights_sha256": {}},
        {"diverged": True},  # step이 없다
        {"rank": 4},
        {"site": "every-5"},
        {"write_settings": ids.write_settings(eta=None, write_method="ol1-first",
                                              ol1_checkpoint_sha256="d" * 64)},
    ],
)
def test_an_empty_or_later_round_value_refuses_the_save(tmp_path, branch, over):
    with pytest.raises((ValueError, NotImplementedError)):
        save(tmp_path / "b", branch, **over)
    assert not (tmp_path / "b").exists()


def test_a_branch_folder_is_written_once(tmp_path, branch):
    save(tmp_path, branch)
    with pytest.raises(FileExistsError):
        save(tmp_path, branch)


def test_the_restore_check_fails_after_one_value_changes(tmp_path, branch):
    attachment, empty, state, record = branch
    meta = save(tmp_path, branch)
    kept = clone(attachment.state)
    check = dict(attachment=attachment, state=state, token_ids=tokens())
    assert store.restore_check(tmp_path, meta, **check)["passed"]

    # 파일은 맞고 메모리의 상태가 다르면 2번이 실패한다.
    other = {p: (a, b * 2) for p, (a, b) in state.items()}
    result = store.restore_check(tmp_path, meta, **{**check, "state": other})
    assert result == {"content_sha256": True, "logits": False, "passed": False}

    tensors = load_file(tmp_path / "branch.safetensors")
    tensors["model.layers.0.mlp.down_proj.B"][0, 0] += 1.0
    save_file(tensors, tmp_path / "branch.safetensors")
    result = store.restore_check(tmp_path, store.read_meta(tmp_path), **check)
    assert result == {"content_sha256": False, "logits": False, "passed": False}
    assert same(attachment.state, kept)  # 검사 뒤에 끼운 가지는 그대로다


def test_a_diverged_branch_with_nan_is_compared_by_bytes(tmp_path):
    attachment, empty, state, record = written_branch()
    path = attachment.paths[0]
    a, b = state[path]
    b = b.clone()
    b[0, 0] = float("nan")
    state = {**state, path: (a, b)}
    meta = caller_meta(empty, record, diverged=True, diverged_step=2, losses=[1.0, float("nan")])
    returned = store.save_branch(tmp_path, state, meta, store_tensors=True)
    assert returned["restore_check"] == {
        "content_sha256": True,
        "logits": "건너뜀(발산)",
        "passed": True,
    }
    loaded = store.load_tensors(tmp_path)
    assert not torch.equal(loaded[path][1], b)  # 값으로 견주면 NaN 때문에 다르다
    assert store.read_meta(tmp_path)["losses"] == [1.0, "nan"]
    json.loads(
        (tmp_path / "meta.json").read_text(encoding="utf-8"),
        parse_constant=lambda name: pytest.fail(f"non-standard JSON: {name}"),
    )


def test_a_healthy_branch_needs_the_model_for_the_check(tmp_path, branch):
    attachment, empty, state, record = branch
    with pytest.raises(ValueError, match="first piece"):
        store.save_branch(tmp_path / "b", state, caller_meta(empty, record), store_tensors=True)
    assert not (tmp_path / "b").exists()

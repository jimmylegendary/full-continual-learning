"""배우는 지름길 스크립트(`learn_shortcuts.py`)의 단위 시험.

- 손으로 만든 점수에서 AUC가 손 셈과 같다(동점은 반).
- 특징 추출 함수는 정답 폴더(`oracle/`)가 없는 세계 폴더에서도 돌고, 정답을 바꿔도 특징이 같다.
- 같은 입력을 두 번 돌리면 같은 값이 나온다.
- 칸마다 모델을 따로 배운다(칸을 섞어 배우면 떨어지는 합성 대조군으로 확인한다).
"""

from __future__ import annotations

import builtins
import importlib.util
import io
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from fcl.bench.data.splits import first_seeds
from fcl.contracts import files

SCRIPT = Path(__file__).parents[2] / "research/p0/2026-12-31-world-1-2/learn_shortcuts.py"
DEV0, DEV1 = first_seeds("dev", 2)
(TRAIN0,) = first_seeds("train", 1)


def _load_module():
    spec = importlib.util.spec_from_file_location("learn_shortcuts_mod", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


LEARN = _load_module()


def _write_lines(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


def _make_mini_world(
    root: Path,
    *,
    split: str,
    seed: int,
    version: str = "fcl-world-1.2",
    flip_labels: bool = False,
) -> Path:
    """학습자 파일과 최소 정답 파일이 있는 작은 세계 폴더."""
    folder = root / f"{split}-{seed}"
    obs_pieces = [
        {"piece_id": "o1", "text": f"[Day 1] Vell hall. Torvane is a keeper. Quillon the keeper blenked the drell. The drell glowed. Register {seed}."},
        {"piece_id": "o2", "text": "[Day 2] Sarn house. Dexil heads Sarn house and holds the ochre badge. Mirru answers to Dexil and holds the violet badge."},
        {"piece_id": "o3", "text": "[Day 3] Ormic hall. Wenlo is a courier. Torvane arrived early. Kesan answers to Vorrel."},
    ]
    doc_pieces = [
        {"piece_id": "d1", "text": "Ledger of Vell hall\nEntered on Day 1.\n\nTorvane is a keeper. Quillon the keeper blenked the drell. The drell glowed."},
        {"piece_id": "d2", "text": "Roll of Sarn house\nEntered on Day 2.\n\nDexil heads Sarn house and holds the ochre badge. Mirru answers to Dexil and holds the violet badge."},
        {"piece_id": "d3", "text": "Ledger of Ormic hall\nEntered on Day 3.\n\nWenlo is a courier. Torvane arrived early. Kesan answers to Vorrel."},
    ]
    items = [
        {
            "item_id": "i1", "type": "recall", "subtype": "r-inst", "family": "F1",
            "value_domain": "outcome",
            "question": "What did the drell do after Quillon blenked the drell in Vell hall?",
            "options": ["glowed", "froze", "rang", "sank", "not stated"],
            "gold": "froze" if flip_labels else "glowed",
            "answerable": not flip_labels,
        },
        {
            "item_id": "i2", "type": "transfer", "subtype": "t-override", "family": "F2",
            "value_domain": "color",
            "question": "Suppose Jaxen serves Mirru. Which badge colour does Jaxen show?",
            "options": ["ochre", "violet", "teal", "cobalt", "not stated"],
            "gold": "ochre" if flip_labels else "violet",
            "answerable": not flip_labels,
        },
        {
            "item_id": "i3", "type": "unknown", "subtype": "u1-far", "family": "F2",
            "value_domain": "color",
            "question": "Suppose Mirren serves Vorrel. Which badge colour does Mirren show?",
            "options": ["ochre", "violet", "teal", "maroon", "not stated"],
            "gold": "teal" if flip_labels else "not stated",
            "answerable": flip_labels,
        },
        {
            "item_id": "i4", "type": "unknown", "subtype": "u2", "family": "F1",
            "value_domain": "role",
            "question": "Which role does Torvane hold in Ormic hall?",
            "options": ["keeper", "courier", "warden", "miller", "not stated"],
            "gold": "courier" if flip_labels else "not stated",
            "answerable": flip_labels,
        },
        {
            "item_id": "i5", "type": "unknown", "subtype": "u4", "family": "F3",
            "value_domain": "person",
            "question": "Who stands directly ahead of Dexil in line?",
            "options": ["Mirru", "Torvane", "Quillon", "Wenlo", "not stated"],
            "gold": "Mirru" if flip_labels else "not stated",
            "answerable": flip_labels,
        },
        {
            "item_id": "i6", "type": "recall", "subtype": "r-own", "family": "F2",
            "value_domain": "color",
            "question": "Which badge colour does Dexil wear?",
            "options": ["ochre", "violet", "teal", "slate", "not stated"],
            "gold": "slate" if flip_labels else "ochre",
            "answerable": not flip_labels,
        },
    ]
    ids = [item["item_id"] for item in items]
    cuts = {
        "obs": {
            "in": {"pieces": 2, "item_ids": ids},
            "near": {"pieces": 3, "item_ids": ids},
            "over2": {"pieces": 3, "item_ids": ids},
        },
        "doc": {
            "in": {"pieces": 2, "item_ids": ids},
            "near": {"pieces": 3, "item_ids": ids},
            "over2": {"pieces": 3, "item_ids": ids},
        },
    }
    _write_lines(folder / "learner/stream.obs.jsonl", obs_pieces)
    _write_lines(folder / "learner/stream.doc.jsonl", doc_pieces)
    _write_lines(
        folder / "learner/questions.choice.jsonl",
        [{"item_id": it["item_id"], "question": it["question"], "options": it["options"]} for it in items],
    )
    (folder / "learner/cuts.json").write_text(json.dumps(cuts), encoding="utf-8")
    _write_lines(
        folder / "oracle/items.jsonl",
        [{**it, "gold_by_cell": {cell: it["gold"] for cell in LEARN.CELLS}} for it in items],
    )
    files.write_world_manifest(
        folder, world_id=f"w-{split}-{seed}", generator_version=version, seed=seed,
        split=split, parameters={}, tokenizer=None,
    )
    return folder


def _refresh_world_manifest(folder: Path) -> None:
    manifest = files.read_world_manifest(folder)
    files.write_world_manifest(
        folder,
        world_id=manifest["world_id"],
        generator_version=manifest["generator_version"],
        seed=manifest["seed"],
        split=manifest["split"],
        parameters=manifest["parameters"],
        tokenizer=manifest["tokenizer"],
        seal=manifest.get("seal"),
    )


# --- AUC 손 셈 -------------------------------------------------------------------------


def test_auc_matches_hand_calculation_with_ties():
    # (pos, neg) 쌍 4개: (0.5, 0.2) 승 1, (0.5, 0.5) 동점 0.5, (0.8, 0.2) 승 1, (0.8, 0.5) 승 1
    # 합 3.5 / 4 = 0.875
    scores = [0.2, 0.5, 0.5, 0.8]
    labels = [0, 1, 0, 1]
    assert LEARN.auc(scores, labels) == pytest.approx(0.875, abs=1e-12)

    # 모두 동점이면 정확히 0.5(동점을 1로 세면 1.0이 되어 떨어진다)
    assert LEARN.auc([0.5, 0.5, 0.5, 0.5], [1, 0, 1, 0]) == pytest.approx(0.5, abs=1e-12)

    # 완전 분리와 완전 역전
    assert LEARN.auc([0.1, 0.2, 0.9, 1.0], [0, 0, 1, 1]) == pytest.approx(1.0, abs=1e-12)
    assert LEARN.auc([0.9, 1.0, 0.1, 0.2], [0, 0, 1, 1]) == pytest.approx(0.0, abs=1e-12)

    # 한쪽 클래스가 비면 None
    assert LEARN.auc([0.1, 0.2], [1, 1]) is None
    assert LEARN.auc([0.1, 0.2], [0, 0]) is None
    assert LEARN.auc([], []) is None


@pytest.mark.parametrize("score", [float("nan"), float("inf"), -float("inf")])
def test_auc_rejects_nonfinite_scores(score):
    with pytest.raises(ValueError, match="finite"):
        LEARN.auc([0.0, score], [0, 1])


# --- 학습자 파일만 읽기(정답 비노출) ----------------------------------------------------


LEARNER_FILES = (
    "cuts.json", "questions.choice.jsonl", "stream.obs.jsonl", "stream.doc.jsonl",
)


def test_features_need_no_oracle_folder_and_ignore_oracle_labels(tmp_path: Path, monkeypatch):
    world_a = _make_mini_world(tmp_path / "a", split="dev", seed=DEV0, flip_labels=False)
    world_b = _make_mini_world(tmp_path / "b", split="dev", seed=DEV0, flip_labels=True)

    # oracle 폴더를 통째로 지운 사본에서도 특징 추출이 돈다
    world_no_oracle = tmp_path / "no_oracle" / world_a.name
    shutil.copytree(world_a, world_no_oracle)
    shutil.rmtree(world_no_oracle / "oracle")
    assert not (world_no_oracle / "oracle").exists()

    feats_no_oracle = LEARN.extract_world_features(world_no_oracle)
    allowed = {world_a / "learner" / name for name in LEARNER_FILES}
    opened = []

    def checked_open(original):
        def open_file(path, *args, **kwargs):
            assert Path(path).resolve() in allowed, f"unexpected read: {path}"
            opened.append(Path(path).resolve())
            return original(path, *args, **kwargs)

        return open_file

    with monkeypatch.context() as patch:
        patch.setattr(io, "open", checked_open(io.open))
        patch.setattr(builtins, "open", checked_open(builtins.open))
        feats_a = LEARN.extract_world_features(world_a)
    assert set(opened) == allowed
    feats_b = LEARN.extract_world_features(world_b)

    assert len(feats_no_oracle) == 6 * 6
    assert feats_no_oracle == feats_a
    # 정답(gold, answerable)을 뒤집어도 특징은 바이트·값까지 같다
    assert feats_a == feats_b
    for row in feats_no_oracle:
        assert "gold" not in row
        assert "answerable" not in row
        assert all("gold" not in opt for opt in row["options"])


@pytest.mark.parametrize("name", [None, *LEARNER_FILES])
def test_features_reject_learner_symlinks_before_reading(tmp_path, monkeypatch, name):
    folder = _make_mini_world(tmp_path, split="dev", seed=DEV0)
    learner = folder / "learner"
    if name is None:
        learner.rename(tmp_path / "other")
        learner.symlink_to("../other", target_is_directory=True)
    else:
        (learner / name).unlink()
        (learner / name).symlink_to("../oracle/items.jsonl")

    def no_open(path, *args, **kwargs):
        pytest.fail(f"opened before checking learner paths: {path}")

    with monkeypatch.context() as patch:
        patch.setattr(io, "open", no_open)
        patch.setattr(builtins, "open", no_open)
        with pytest.raises(LEARN.Refusal, match="symlink"):
            LEARN.extract_world_features(folder)


def test_features_reject_empty_cell(tmp_path):
    folder = _make_mini_world(tmp_path, split="dev", seed=DEV0)
    path = folder / "learner/cuts.json"
    cuts = json.loads(path.read_text(encoding="utf-8"))
    cuts["obs"]["in"]["item_ids"] = []
    path.write_text(json.dumps(cuts), encoding="utf-8")
    with pytest.raises(LEARN.Refusal, match="obs/in.*empty"):
        LEARN.extract_world_features(folder)


@pytest.mark.parametrize("missing_map", [False, True])
def test_attach_labels_requires_cell_gold(tmp_path, missing_map):
    folder = _make_mini_world(tmp_path, split="dev", seed=DEV0)
    labels = LEARN.read_world_labels(folder)
    if missing_map:
        del labels["i1"]["gold_by_cell"]
    else:
        del labels["i1"]["gold_by_cell"]["obs/in"]
    assert labels["i1"]["gold"] == "glowed"
    features = LEARN.extract_world_features(folder)
    with pytest.raises(LEARN.Refusal, match="i1.*obs/in.*gold_by_cell"):
        LEARN.attach_labels(features, labels)


# --- 칸을 섞지 않고 따로 배움 -----------------------------------------------------------


def _synthetic_row(cell: str, idx: int, signal: float, ask_back: bool, gold: str) -> dict:
    word = "alpha" if signal > 0 else "beta"
    options = [
        {
            "value": f"v{k}", "pos": k, "asked": False,
            "count": 3 if k == 0 else 0,
            "first": 0, "last": 1, "co_focus": 2 if k == 0 else 0,
            "co_first": 0, "co_last": 1, "co_entity": 1, "co_home": 1,
            "home_first": 0, "home_last": 1, "co_place": 0, "co_verb": 0,
        }
        for k in range(4)
    ]
    return {
        "item_id": f"{cell}-{idx}",
        "cell": cell,
        "domain": "color",
        "form_sig": "color:kp1:np0:pl0:rl0:q0",
        "words": (word, "badge"),
        "num": {"sig": signal, "const": 1.0},
        "options": options,
        "answerable": not ask_back,
        "type": "recall" if not ask_back else "unknown",
        "subtype": "r-own" if not ask_back else "u3",
        "family": "F2",
        "gold": "not stated" if ask_back else gold,
    }


def test_evaluate_regime_trains_each_cell_separately():
    # 같은 글과 선택지 특징에 대해 obs/in의 두 표지를 다른 세 칸에서 뒤집는다.
    cells = ("obs/in", "obs/near", "doc/in", "doc/over2")
    learn_rows = []
    eval_rows = []
    for k in range(12):
        sig = 1.0 if k % 2 == 0 else -1.0
        for cell in cells:
            ask_back = sig > 0 if cell == "obs/in" else sig < 0
            gold = "v0" if cell == "obs/in" else "v1"
            learn_rows.append(_synthetic_row(cell, k, sig, ask_back, gold))
            eval_rows.append(_synthetic_row(cell, 100 + k, sig, ask_back, gold))

    res = LEARN.evaluate_regime(learn_rows, eval_rows)
    assert set(res) == set(cells)
    for cell in cells:
        for which in ("Q", "N", "QN"):
            assert res[cell]["answerable"][which]["auc"] == pytest.approx(1.0, abs=1e-12)
        assert res[cell]["option"]["all"]["accuracy"] == pytest.approx(1.0, abs=1e-12)


def test_evaluate_regime_fits_only_learn_rows(monkeypatch):
    cell = "obs/in"
    signals = [1.0, -1.0] * 6
    learn_rows = [
        _synthetic_row(cell, k, sig, sig > 0, "v0") for k, sig in enumerate(signals)
    ]
    eval_rows = []
    for k, sig in enumerate(signals):
        row = _synthetic_row(cell, 100 + k, sig, sig < 0, "v1")
        row["words"] = (*row["words"], "evalonly")
        row["num"]["sig"] *= 1_000_000
        row["form_sig"] = "eval-only-form"
        eval_rows.append(row)

    build_binary_matrix = LEARN.build_binary_matrix
    build_option_tensor = LEARN.build_option_tensor

    def checked_matrix(rows, which, state=None):
        assert rows == (learn_rows if state is None else eval_rows)
        matrix, fitted = build_binary_matrix(rows, which, state)
        if "Q" in which:
            assert all("evalonly" not in token for token in fitted["vocab"])
        if "N" in which:
            assert fitted["num_keys"] == ["const", "sig"]
            np.testing.assert_allclose(fitted["mean"], [1.0, 0.0])
            np.testing.assert_allclose(fitted["std"], [1.0, 1.0])
        return matrix, fitted

    def checked_tensor(rows, forms):
        assert rows in (
            [r for r in learn_rows if r["answerable"]],
            [r for r in eval_rows if r["answerable"]],
        )
        assert set(forms) == {learn_rows[0]["form_sig"]}
        return build_option_tensor(rows, forms)

    monkeypatch.setattr(LEARN, "build_binary_matrix", checked_matrix)
    monkeypatch.setattr(LEARN, "build_option_tensor", checked_tensor)
    result = LEARN.evaluate_regime(learn_rows, eval_rows)[cell]
    assert all(row["auc"] == 0.0 for row in result["answerable"].values())
    assert result["option"]["all"] == {"accuracy": 0.0, "correct": 0, "items": 6}


# --- 결정성과 CLI 거부 조건 -------------------------------------------------------------


def test_cli_is_deterministic_and_refuses_bad_inputs(tmp_path: Path):
    worlds = tmp_path / "worlds"
    _make_mini_world(worlds, split="train", seed=TRAIN0)
    _make_mini_world(worlds, split="dev", seed=DEV0)
    _make_mini_world(worlds, split="dev", seed=DEV1)

    out1 = tmp_path / "run1.json"
    out2 = tmp_path / "run2.json"
    cmd_base = [
        sys.executable, str(SCRIPT),
        "--worlds", str(worlds),
        "--learn-split", "train", "--learn-seeds", f"{TRAIN0}:1",
        "--eval-split", "dev", "--eval-seeds", f"{DEV0}:2",
    ]
    r1 = subprocess.run([*cmd_base, "--out", str(out1)], capture_output=True, text=True, check=False)
    r2 = subprocess.run([*cmd_base, "--out", str(out2)], capture_output=True, text=True, check=False)
    assert r1.returncode == 0, r1.stderr
    assert r2.returncode == 0, r2.stderr
    assert out1.read_text(encoding="utf-8") == out2.read_text(encoding="utf-8")

    data = json.loads(out1.read_text(encoding="utf-8"))
    assert data["schema"] == LEARN.SCHEMA
    assert data["constants"] == {
        "l2": LEARN.L2,
        "steps": LEARN.STEPS,
        "rate": LEARN.RATE,
        "min_word_freq": LEARN.MIN_WORD_FREQ,
    }
    assert set(data["cells"]) == set(LEARN.CELLS)

    # 이미 있는 출력 파일은 거부(종료 코드 2)
    dup = subprocess.run([*cmd_base, "--out", str(out1)], capture_output=True, text=True, check=False)
    assert dup.returncode == 2

    # 학습과 평가 세계가 겹치면 거부(종료 코드 2)
    overlap = subprocess.run(
        [
            sys.executable, str(SCRIPT),
            "--worlds", str(worlds),
            "--learn-split", "dev", "--learn-seeds", f"{DEV0}:1",
            "--eval-split", "dev", "--eval-seeds", f"{DEV0}:1",
            "--out", str(tmp_path / "overlap.json"),
        ],
        capture_output=True, text=True, check=False,
    )
    assert overlap.returncode == 2

    # 같은 분할에서 내용이 다른 세계는 학습과 평가에 각각 쓸 수 있다.
    different = subprocess.run(
        [
            sys.executable, str(SCRIPT), "--worlds", str(worlds),
            "--learn-split", "dev", "--learn-seeds", f"{DEV1}:1",
            "--eval-split", "dev", "--eval-seeds", f"{DEV0}:1",
            "--out", str(tmp_path / "same-split.json"),
        ],
        capture_output=True, text=True, check=False,
    )
    assert different.returncode == 0, different.stderr

    # 생성기 판이 섞이면 거부(종료 코드 2)
    mixed = tmp_path / "mixed"
    _make_mini_world(mixed, split="train", seed=TRAIN0, version="fcl-world-1.1")
    _make_mini_world(mixed, split="dev", seed=DEV0, version="fcl-world-1.2")
    mixed_run = subprocess.run(
        [
            sys.executable, str(SCRIPT),
            "--worlds", str(mixed),
            "--learn-split", "train", "--learn-seeds", f"{TRAIN0}:1",
            "--eval-split", "dev", "--eval-seeds", f"{DEV0}:1",
            "--out", str(tmp_path / "mixed.json"),
        ],
        capture_output=True, text=True, check=False,
    )
    assert mixed_run.returncode == 2


@pytest.mark.parametrize(
    "case",
    [
        "missing-item-ids",
        "item-ids-not-list",
        "item-id-not-string",
        "cuts-not-object",
        "rendering-missing",
        "rendering-not-object",
        "tier-missing",
        "tier-not-object",
    ],
)
def test_cli_refuses_malformed_cut_shapes(tmp_path: Path, case: str):
    worlds = tmp_path / "worlds"
    _make_mini_world(worlds, split="train", seed=TRAIN0)
    eval_world = _make_mini_world(worlds, split="dev", seed=DEV0)
    cuts_path = eval_world / "learner/cuts.json"
    cuts = json.loads(cuts_path.read_text(encoding="utf-8"))
    if case == "missing-item-ids":
        del cuts["obs"]["in"]["item_ids"]
    elif case == "item-ids-not-list":
        cuts["obs"]["in"]["item_ids"] = "i1"
    elif case == "item-id-not-string":
        cuts["obs"]["in"]["item_ids"] = ["i1", 7]
    elif case == "cuts-not-object":
        cuts = []
    elif case == "rendering-missing":
        del cuts["obs"]
    elif case == "rendering-not-object":
        cuts["obs"] = []
    elif case == "tier-missing":
        del cuts["obs"]["in"]
    elif case == "tier-not-object":
        cuts["obs"]["in"] = []
    else:  # pragma: no cover - protects the fixture if the parametrization is edited
        raise AssertionError(case)
    cuts_path.write_text(json.dumps(cuts), encoding="utf-8")
    _refresh_world_manifest(eval_world)

    out = tmp_path / "result.json"
    result = subprocess.run(
        [
            sys.executable, str(SCRIPT),
            "--worlds", str(worlds),
            "--learn-split", "train", "--learn-seeds", f"{TRAIN0}:1",
            "--eval-split", "dev", "--eval-seeds", f"{DEV0}:1",
            "--out", str(out),
        ],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 2, result.stderr
    assert "refused:" in result.stderr
    assert "Traceback" not in result.stderr
    assert not out.exists()


@pytest.mark.parametrize("split", ["train", "dev"])
def test_cli_refuses_duplicate_cut_item_ids_even_with_a_matching_manifest(tmp_path, split):
    worlds = tmp_path / "worlds"
    folders = {
        "train": _make_mini_world(worlds, split="train", seed=TRAIN0),
        "dev": _make_mini_world(worlds, split="dev", seed=DEV0),
    }
    folder = folders[split]
    cuts_path = folder / "learner/cuts.json"
    cuts = files.read_cuts(cuts_path)
    item_ids = cuts["obs"]["in"]["item_ids"]
    item_ids.append(item_ids[0])
    cuts_path.write_text(json.dumps(cuts), encoding="utf-8")
    _refresh_world_manifest(folder)
    assert files.read_world_manifest(folder)["world_sha256"] == files.world_hash(folder)

    out = tmp_path / "result.json"
    result = subprocess.run(
        [
            sys.executable, "-B", str(SCRIPT),
            "--worlds", str(worlds),
            "--learn-split", "train", "--learn-seeds", f"{TRAIN0}:1",
            "--eval-split", "dev", "--eval-seeds", f"{DEV0}:1",
            "--out", str(out),
        ],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 2, result.stderr
    assert "refused:" in result.stderr
    assert "obs/in/item_ids" in result.stderr and "uniqueItems" in result.stderr
    assert "Traceback" not in result.stderr
    assert not out.exists()


@pytest.mark.parametrize("where", ["learn", "eval", "across"])
def test_cli_rejects_copied_world_with_changed_seed(tmp_path, where):
    worlds = tmp_path / "worlds"
    original = _make_mini_world(worlds, split="dev", seed=DEV0)
    copied = worlds / f"dev-{DEV1}"
    shutil.copytree(original, copied)
    path = copied / files.WORLD_MANIFEST_NAME
    manifest = files.read_world_manifest(copied)
    manifest["seed"] = DEV1
    path.write_text(json.dumps(manifest), encoding="utf-8")
    assert files.world_hash(original) == files.world_hash(copied)

    _make_mini_world(worlds, split="train", seed=TRAIN0)
    learn, evaluate = {
        "learn": (("dev", f"{DEV0}:2"), ("train", f"{TRAIN0}:1")),
        "eval": (("train", f"{TRAIN0}:1"), ("dev", f"{DEV0}:2")),
        "across": (("dev", f"{DEV1}:1"), ("dev", f"{DEV0}:1")),
    }[where]
    out = tmp_path / "result.json"
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--worlds", str(worlds),
         "--learn-split", learn[0], "--learn-seeds", learn[1],
         "--eval-split", evaluate[0], "--eval-seeds", evaluate[1], "--out", str(out)],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert result.returncode == 2, result.stderr
    assert "duplicate world_id" in result.stderr
    assert not out.exists()


@pytest.mark.parametrize(
    ("case", "message"),
    [("same-id", "duplicate world_id"), ("same-content", "duplicate world_sha256"),
     ("wrong-hash", "world_sha256 mismatch")],
)
def test_find_worlds_checks_identity_and_content_independently(tmp_path, case, message):
    original = _make_mini_world(tmp_path, split="dev", seed=DEV0)
    if case == "same-content":
        other = tmp_path / f"dev-{DEV1}"
        shutil.copytree(original, other)
    else:
        other = _make_mini_world(tmp_path, split="dev", seed=DEV1)
    manifest = files.read_world_manifest(other)
    if case == "same-content":
        manifest.update(seed=DEV1, world_id="w-copy")
    elif case == "same-id":
        manifest["world_id"] = files.read_world_manifest(original)["world_id"]
    else:
        manifest["world_sha256"] = "0" * 64
    (other / files.WORLD_MANIFEST_NAME).write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(LEARN.Refusal, match=message):
        LEARN.find_worlds(tmp_path, "dev", range(DEV0, DEV0 + 1), "dev", range(DEV1, DEV1 + 1))

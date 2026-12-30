"""전수 검사(experiments/p0/preflight): 두 분할의 다섯 세계씩을 실제로 만들어 돌린 한 번과, 종료 코드.

시험용 tokenizer로 돌린다. 여기서 통과한다고 실제 tokenizer에서 통과한다는 뜻이 아니다.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from fcl.bench.audit import heuristics, report
from fcl.bench.data.basis import ITEM_BASIS_FILE
from fcl.bench.data.planner import PlanError
from fcl.contracts import files
from tests.p0.test_audit_checks import rehash
from tests.p0.test_data_splits import _seal
from tests.p0.test_world_generate import _SHARED, counter, tokenizer  # noqa: F401  (fixture)

_ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = _ROOT / "experiments" / "p0" / "preflight" / "run_preflight.py"


@pytest.fixture(scope="module")
def preflight():
    spec = importlib.util.spec_from_file_location("run_preflight", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _summary(out: Path) -> dict:
    return json.loads((out / "summary.json").read_text("utf-8"))


@pytest.fixture(scope="module")
def whole(counter, tmp_path_factory):  # noqa: F811
    """봉인을 주고 명령을 한 번 돌린 것. (끝난 프로세스, 결과 폴더, 봉인 인자)"""
    root = tmp_path_factory.mktemp("preflight")
    path, digest = _seal(root)
    seal = ["--seal-file", str(path), "--expected-seal", digest]
    out = root / "out"
    done = subprocess.run(
        [sys.executable, str(_SCRIPT), "--tokenizer", _SHARED["tokenizer"], "--seeds", "5",
         "--out", str(out), *seal],
        capture_output=True, text=True, cwd=_ROOT, check=False,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": str(_ROOT)},
    )  # fmt: skip
    return done, out, seal


def test_five_worlds_of_two_splits_pass(whole):
    done, out, _ = whole
    assert (done.returncode, done.stderr) == (0, "")
    summary = _summary(out)
    assert summary["seeds"] == {
        "train": [0, 1, 2, 3, 4],
        "dev": [1000000, 1000001, 1000002, 1000003, 1000004],
    }
    assert [row["exit_code"] for row in summary["worlds"]] == [0] * 10
    assert {path.name for path in (out / "worlds").iterdir()} == {
        row["world"] for row in summary["worlds"]
    }
    assert summary["splits"] == {"exit_code": 0, "failed": [], "not_run": []}
    assert summary["exit_code"] == 0 and summary["elapsed_s"] > 0
    for row in summary["worlds"]:
        assert files.world_hash(out / "worlds" / row["world"]) == row["world_sha256"]
        audit = json.loads((out / "audit" / f"{row['world']}.json").read_text("utf-8"))
        assert audit["world"]["world_sha256"] == row["world_sha256"]
        assert {c["name"] for c in audit["checks"] if c["status"] == "PASS"} >= {
            "untouched", "asked-for", "oracle-min",
        }  # fmt: skip
        assert set(audit["known_limits"]["cells"]) == set(files.CELLS)
    between = json.loads((out / "audit" / "splits.json").read_text("utf-8"))
    assert between["known_limits"]["splits"] == ["train", "dev", "sealed"]


def test_the_surface_rules_stay_under_their_limits(whole):
    """dev 다섯을 합친 모집단(렌더링 둘, 칸 셋, 답 가능 유형 넷)마다 기준 안이다. 기준은 손으로 적는다."""
    (merged, wide) = _summary(whole[1])["merged"]["dev"]
    assert (merged["name"], merged["status"]) == ("L3", "PASS")
    assert (wide["name"], wide["status"]) == ("L3-whole-domain", "REPORT")
    assert merged["value"]["worlds"] == 5
    scores = merged["value"]["scores"]
    assert set(scores) == set(files.CELLS)
    for tasks in scores.values():
        assert set(tasks) == {"recall", "combine", "transfer", "revise", "unknown"}
        for task, row in tasks.items():
            if task != "unknown":
                assert row["freq-D"] <= 0.35 and row["random"] == 0.25
            if task in ("combine", "transfer", "revise"):
                assert row["cue-co-occurrence"] <= 0.40
        assert tasks["revise"]["last-mention"] <= 0.60


def test_the_train_worlds_are_reported_only(whole):
    train = _summary(whole[1])["merged"]["train"]
    assert {check["status"] for check in train} == {"REPORT"}


@pytest.fixture
def quick(preflight, whole, monkeypatch, tokenizer, tmp_path):  # noqa: F811
    """만드는 대신 이미 만든 세계를 옮겨 온다. `spoil`은 옮긴 세계를 고칠 함수다."""

    def run(*args, seeds=1, spoil=lambda root: None):
        def generate(materials, seed, counter, out):
            shutil.copytree(whole[1] / "worlds" / f"{materials.split}-{seed}", out)
            spoil(out)
            return files.world_hash(out)

        monkeypatch.setattr(preflight.writer, "generate", generate)
        out = tmp_path / "out"
        code = preflight.main(
            ["--tokenizer", tokenizer, "--seeds", str(seeds), "--out", str(out), *args]
        )
        return code, _summary(out)

    return run


def test_without_a_seal_the_exit_code_tells_it(quick, preflight, monkeypatch, capsys):
    monkeypatch.setattr(preflight, "JUDGED_WORLDS", 1)
    code, summary = quick()
    assert code == summary["exit_code"] == report.EXIT_INCOMPLETE == 4
    assert summary["splits"]["not_run"] == ["sealed-materials"]
    assert "NOT RUN sealed-materials" in capsys.readouterr().err


def test_fewer_dev_worlds_are_not_judged(quick, whole):
    code, summary = quick(*whole[2])
    assert code == report.EXIT_INCOMPLETE
    assert summary["splits"]["exit_code"] == 0
    status = {check["name"]: check["status"] for check in summary["merged"]["dev"]}
    assert status == {"L3": "REPORT", "L3-whole-domain": "REPORT", "L3-limits": "NOT RUN"}


def test_a_score_over_a_limit_fails(quick, preflight, whole, monkeypatch, capsys):
    """무작위의 점수 0.25보다 낮은 기준을 걸면 넘는다."""
    monkeypatch.setattr(preflight, "JUDGED_WORLDS", 1)
    monkeypatch.setattr(heuristics, "LIMITS", (("random", ("revise",), 0.2),))
    code, summary = quick(*whole[2])
    assert code == report.EXIT_FAIL
    assert summary["merged"]["dev"][0]["value"]["over"] == len(files.CELLS)
    assert "FAIL L3 dev: obs/in revise: random 0.2500 > 0.20" in capsys.readouterr().err


def test_a_broken_world_fails(quick, whole):
    def spoil(root):
        if root.name.startswith("train"):
            (root / ITEM_BASIS_FILE).unlink()
            rehash(root)

    code, summary = quick(*whole[2], spoil=spoil)
    assert code == report.EXIT_FAIL
    failed = {row["world"]: row["failed"] for row in summary["worlds"]}
    assert failed == {"train-0": ["item-basis-file"], "dev-1000000": []}


def test_a_world_that_is_not_the_one_asked_for_fails(quick, preflight, whole, monkeypatch):
    """dev 자리에 train 세계를, train 자리에 dev 세계를 두었다. 폴더의 이름은 맞다."""
    monkeypatch.setattr(preflight, "JUDGED_WORLDS", 1)
    other = {"dev-1000000": "train-0", "train-0": "dev-1000000"}

    def swap(root):
        shutil.rmtree(root)
        shutil.copytree(whole[1] / "worlds" / other[root.name], root)

    code, summary = quick(*whole[2], spoil=swap)
    assert code == summary["exit_code"] == report.EXIT_FAIL
    assert [row["failed"] for row in summary["worlds"]] == [["asked-for"]] * 2
    for checks in summary["merged"].values():  # 합칠 세계가 없다
        assert [(c["name"], c["status"]) for c in checks] == [("L3", "NOT RUN")]
    assert summary["splits"]["failed"] == []  # 분할 감사는 manifest가 말하는 분할로 견준다


@pytest.mark.parametrize(
    ("changed", "told"),
    [
        ({"split": "train"}, "split is 'train', not 'dev'"),
        ({"seed": 1000001}, "seed is 1000001, not 1000000"),
        ({"generator_version": "fcl-world-0.1"}, "generator_version is 'fcl-world-0.1', not"),
    ],
)
def test_each_part_of_what_was_asked_for_is_compared(
    quick, preflight, whole, monkeypatch, tmp_path, changed, told
):
    monkeypatch.setattr(preflight, "JUDGED_WORLDS", 1)

    def spoil(root):
        if root.name.startswith("dev"):
            rehash(root, **changed)

    code, summary = quick(*whole[2], spoil=spoil)
    assert code == report.EXIT_FAIL
    # 분할이 다르면 그 분할의 틀에서 나올 수 없는 줄이라 최소 근거 글도 다시 만들지 못한다
    others = ["oracle-min"] if "split" in changed else []
    assert {row["world"]: row["failed"] for row in summary["worlds"]} == {
        "train-0": [], "dev-1000000": [*others, "asked-for"],
    }  # fmt: skip
    audit = json.loads((tmp_path / "out" / "audit" / "dev-1000000.json").read_text("utf-8"))
    (check,) = [c for c in audit["checks"] if c["name"] == "asked-for"]
    assert len(check["findings"]) == 1 and check["findings"][0].startswith(told)
    assert [c["status"] for c in summary["merged"]["dev"]] == ["NOT RUN"]
    assert {c["status"] for c in summary["merged"]["train"]} == {"REPORT"}


def test_a_basis_file_that_cannot_be_read_still_gives_a_summary(
    quick, whole, tmp_path, capsys
):
    def spoil(root):
        if root.name.startswith("dev"):
            path = root / ITEM_BASIS_FILE
            path.write_bytes(path.read_bytes()[:-1])
            rehash(root)

    code, summary = quick(*whole[2], spoil=spoil)
    assert code == summary["exit_code"] == report.EXIT_FAIL
    assert {row["world"]: row["failed"] for row in summary["worlds"]} == {
        "train-0": [], "dev-1000000": ["item-basis-file"],
    }  # fmt: skip
    assert summary["splits"]["failed"] == ["read:dev-1000000"]
    between = json.loads((tmp_path / "out" / "audit" / "splits.json").read_text("utf-8"))
    status = {check["name"]: check["status"] for check in between["checks"]}
    assert status.pop("read:dev-1000000") == "FAIL"
    assert set(status) == {"seeds", "F3-in-train", "L4", "L5", "L10", "sealed-materials"}
    assert set(status.values()) == {"NOT RUN"}
    assert "FAIL read:dev-1000000" in capsys.readouterr().err


def test_a_world_that_cannot_be_made_fails(
    preflight, whole, tokenizer, tmp_path, monkeypatch  # noqa: F811
):
    def generate(*_args, **_kwargs):
        raise PlanError("no plan fits")

    monkeypatch.setattr(preflight.writer, "generate", generate)
    out = tmp_path / "out"
    args = ["--tokenizer", tokenizer, "--seeds", "1", "--out", str(out), *whole[2]]
    assert preflight.main(args) == report.EXIT_FAIL
    rows = _summary(out)["worlds"]
    assert [row["failed"] for row in rows] == [["generate"]] * 2
    assert "no plan fits" in rows[0]["reason"]


def test_wrong_arguments_write_nothing(preflight, whole, tokenizer, tmp_path, capsys):  # noqa: F811
    out = tmp_path / "out"
    base = ["--tokenizer", tokenizer, "--out", str(out)]
    for wrong in (["--seeds", "0"], ["--seeds", "5", *whole[2][:2]]):
        with pytest.raises(SystemExit) as stopped:
            preflight.main([*base, *wrong])
        assert stopped.value.code == report.EXIT_REFUSED
    seal = [*whole[2][:3], "0" * 64]
    assert preflight.main([*base, *seal]) == report.EXIT_REFUSED
    assert preflight.main(["--tokenizer", str(tmp_path), "--out", str(out)]) == report.EXIT_REFUSED
    assert not out.exists()
    out.mkdir()
    assert preflight.main(base) == report.EXIT_REFUSED
    assert list(out.iterdir()) == []
    capsys.readouterr()

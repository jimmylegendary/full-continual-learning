"""run 폴더 규칙(`fcl.runtime.paths`)과 run 산출물의 git 무시 규칙."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from fcl.contracts.errors import FormatError
from fcl.runtime import paths

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def results(tmp_path) -> dict[str, str]:
    """원격 실행의 환경. 결과 폴더와 그 옆 폴더, 밖 폴더가 있다."""
    for name in ("results", "results-other", "outside"):
        (tmp_path / name).mkdir()
    return {"FCL_RESULTS_DIR": str(tmp_path / "results")}


def test_without_a_results_folder_the_runs_folder_is_experiments_p0_runs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert paths.runs_dir(None, {}) == tmp_path.resolve() / "experiments" / "p0" / "runs"


def test_with_a_results_folder_the_runs_folder_is_under_it(tmp_path, results):
    assert paths.runs_dir(None, results) == (tmp_path / "results").resolve() / "runs"


@pytest.mark.parametrize("function", [paths.runs_dir, paths.check_under_results])
def test_a_folder_under_the_results_folder_is_taken(tmp_path, results, function):
    base = (tmp_path / "results").resolve()
    for given, expected in (
        (tmp_path / "results" / "runs", base / "runs"),
        (str(tmp_path / "results" / "a" / "b"), base / "a" / "b"),
        (tmp_path / "results", base),
        (tmp_path / "results" / "a" / ".." / "b", base / "b"),
    ):
        assert function(given, results) == expected


def test_a_relative_value_is_read_from_the_working_folder(tmp_path, results, monkeypatch):
    monkeypatch.chdir(tmp_path / "results")
    assert paths.runs_dir("runs", results) == (tmp_path / "results" / "runs").resolve()
    monkeypatch.chdir(tmp_path / "outside")
    with pytest.raises(FormatError):
        paths.runs_dir("experiments/p0/runs", results)


def _outside_cases(tmp_path):
    base = tmp_path / "results"
    (base / "out").symlink_to(tmp_path / "outside")
    (base / "dangling").symlink_to(tmp_path / "nowhere")
    (base / "loop").symlink_to(base / "loop")
    return {
        "parent": str(base / ".."),
        "parent-sibling": str(base / "runs" / ".." / ".." / "outside"),
        "link": str(base / "out"),
        "under-link": str(base / "out" / "runs"),
        "dangling-link": str(base / "dangling"),
        "loop": str(base / "loop" / "runs"),
        "name-prefix": str(tmp_path / "results-other"),
        "name-prefix-child": str(tmp_path / "results-other" / "runs"),
        "elsewhere": str(tmp_path / "outside"),
        "empty": "",
        "nul": str(base) + "\0x",
    }


@pytest.mark.parametrize("function", [paths.runs_dir, paths.check_under_results])
def test_a_folder_outside_the_results_folder_is_rejected(tmp_path, results, function):
    for name, value in _outside_cases(tmp_path).items():
        with pytest.raises(FormatError) as caught:
            function(value, results)
            pytest.fail(f"{name} was taken")
        assert str(tmp_path) not in str(caught.value), name  # 오류 글에 경로가 없다


def test_the_default_runs_folder_is_checked_too(tmp_path, results):
    (tmp_path / "results" / "runs").symlink_to(tmp_path / "outside")
    with pytest.raises(FormatError):
        paths.runs_dir(None, results)


def test_a_link_that_stays_inside_is_resolved(tmp_path, results):
    base = tmp_path / "results"
    (base / "real").mkdir()
    (base / "alias").symlink_to(base / "real")
    assert paths.runs_dir(base / "alias", results) == (base / "real").resolve()


def test_the_results_folder_itself_may_be_a_link(tmp_path, results):
    (tmp_path / "linked").symlink_to(tmp_path / "results")
    environ = {"FCL_RESULTS_DIR": str(tmp_path / "linked")}
    real = (tmp_path / "results").resolve()
    assert paths.check_under_results(tmp_path / "results" / "s", environ) == real / "s"
    assert paths.runs_dir(None, environ) == real / "runs"


@pytest.mark.parametrize("value", ["..", "outside", "results-other", "state"])
def test_without_a_results_folder_any_folder_is_taken(tmp_path, results, value):
    given = tmp_path / "results" / value
    assert paths.check_under_results(given, {}) == given.resolve()
    assert paths.runs_dir(given, {}) == given.resolve()


@pytest.mark.parametrize("function", [paths.runs_dir, paths.check_under_results])
def test_an_empty_results_folder_variable_is_not_read_as_unset(tmp_path, function):
    with pytest.raises(FormatError):
        function(tmp_path, {"FCL_RESULTS_DIR": ""})


def test_git_ignores_the_run_folders_of_both_phases(tmp_path):
    """저장소의 `.gitignore`만 둔 새 저장소에 묻는다(전역 설정은 시험 격리가 끊는다)."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, capture_output=True)
    shutil.copy(ROOT / ".gitignore", tmp_path / ".gitignore")

    def ignored(path: str) -> bool:
        result = subprocess.run(
            ["git", "-C", str(tmp_path), "check-ignore", "-q", path], capture_output=True
        )
        assert result.returncode in (0, 1), result.stderr
        return result.returncode == 0

    for phase in ("p0", "p1"):
        assert ignored(f"experiments/{phase}/runs/run-0001/manifest.json")
        assert ignored(f"experiments/{phase}/runs/run-0001/outputs/calls.jsonl")
    assert not ignored("experiments/p0/results/table.tsv")
    assert paths.DEFAULT_RUNS_DIR == "experiments/p0/runs"

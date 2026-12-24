"""run 폴더 규칙(`fcl.runtime.paths`)과 run 산출물의 git 무시 규칙."""

from __future__ import annotations

import ast
import errno
import inspect
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from fcl.contracts.errors import FormatError
from fcl.runtime import paths
from tests.p0.runtime_doubles import every_time, fault_on_lstat, fault_on_readlink

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def results(tmp_path) -> dict[str, str]:
    """원격 실행의 환경. 결과 폴더와 그 옆 폴더, 밖 폴더가 있다."""
    for name in ("results", "results-other", "outside"):
        (tmp_path / name).mkdir()
    return {"FCL_RESULTS_DIR": str(tmp_path / "results")}


# --- 경로를 푸는 함수 -------------------------------------------------------------------------------


@pytest.fixture
def place(tmp_path) -> Path:
    """폴더 `a/b/c`, 파일 둘, link들. 임시 폴더의 경로 자신에는 link가 없다."""
    root = tmp_path / "place"
    (root / "a/b/c").mkdir(parents=True)
    (root / "a/b/x").write_text("x")
    (root / "file.txt").write_text("file")
    for name, target in {
        "to-file": f"{root}/file.txt",
        "to-folder": f"{root}/a/b",
        "to-link": "to-file",
        "a/near": "b/x",  # link가 있는 폴더에서 푼다
        "a/up": "../file.txt",
        "l": "a/b/c",
        "l-up": "l/../x",  # link의 글 안에서도 link 뒤의 `..`다
        "nowhere": "a/gone",
        "me": "me",
        "one": "two",
        "two": "one",
    }.items():
        (root / name).symlink_to(target)
    return root


# 준 경로와 푼 자리. 둘 다 `place`에서 센 것이고 손으로 적었다
THERE = {
    "file.txt": "file.txt",
    "a/b": "a/b",
    "a/b/": "a/b",
    "a//b/./x": "a/b/x",
    "a/b/../b/x": "a/b/x",
    "to-file": "file.txt",
    "to-folder": "a/b",
    "to-folder/x": "a/b/x",
    "to-link": "file.txt",
    "a/near": "a/b/x",
    "a/up": "file.txt",
    "to-folder/../near": "a/b/x",
    "l/..": "a/b",
    "l/../x": "a/b/x",
    "l/../../../file.txt": "file.txt",
    "l-up": "a/b/x",
}
NOT_THERE = {
    "new.txt": "new.txt",
    "to-folder/new.txt": "a/b/new.txt",
    "l/../new.txt": "a/b/new.txt",
    "nowhere": "a/gone",  # link 자신의 자리가 아니다
}
NO_FOLDER = {
    "none/b": "none/b",
    "none//b/./to-file/d": "none/b/to-file/d",  # 없는 이름의 뒤라 묻지 않는다
    "to-folder/none/l": "a/b/none/l",
    "nowhere/x": "a/gone/x",
}


@pytest.mark.parametrize("how", ["absolute", "relative", "bytes", "path"])
def test_a_path_is_resolved_like_the_kernel_does(place, monkeypatch, how):
    def given(name):
        text = name if how == "relative" else f"{place}/{name}"
        return {"bytes": os.fsencode, "path": Path}.get(how, str)(text)

    monkeypatch.chdir(place if how == "relative" else "/")
    for name, expected in {**THERE, **NOT_THERE, **NO_FOLDER}.items():
        found = paths.real_path(given(name))
        assert isinstance(found, Path) and str(found) == f"{place}/{expected}", name
    for name in THERE:
        assert os.path.samefile(given(name), paths.real_path(given(name))), name
    for name in NOT_THERE:  # 만들 수 있는 자리다. 커널이 만든 파일이 푼 자리에 있다
        found = paths.real_path(given(name))
        assert not os.path.lexists(found), name
        with open(given(name), "w"):
            assert found.is_file() and not found.is_symlink(), name
        found.unlink()


def test_a_relative_path_starts_in_the_working_folder(place, monkeypatch):
    monkeypatch.chdir(place / "l")  # link를 지나 들어간 `a/b/c`다
    for name, expected in {".": "a/b/c", "..": "a/b", "../x": "a/b/x", "new": "a/b/c/new"}.items():
        assert str(paths.real_path(name)) == f"{place}/{expected}", name


@pytest.mark.parametrize("given", ["/", "/..", "/../..", "//", b"/", "/."])
def test_nothing_is_above_the_root(given):
    assert str(paths.real_path(given)) == "/"


@pytest.mark.parametrize(
    "name, error, code",
    [
        ("none/..", FileNotFoundError, errno.ENOENT),
        ("none/../file.txt", FileNotFoundError, errno.ENOENT),
        ("to-folder/none/../x", FileNotFoundError, errno.ENOENT),
        ("nowhere/../b", FileNotFoundError, errno.ENOENT),
        ("me", OSError, errno.ELOOP),
        ("me/x", OSError, errno.ELOOP),
        ("one", OSError, errno.ELOOP),
        ("two", OSError, errno.ELOOP),
        ("a\0b", ValueError, None),
        ("none/a\0b", ValueError, None),  # 묻지 않는 꼬리에 있어도 같다
        ("none/\ud800", ValueError, None),  # 파일 이름으로 쓸 수 없는 글자
    ],
)
def test_a_path_the_kernel_cannot_open_has_no_value(place, name, error, code):
    with pytest.raises((OSError, ValueError)):
        os.stat(f"{place}/{name}")
    with pytest.raises(error) as caught:
        paths.real_path(f"{place}/{name}")
    assert getattr(caught.value, "errno", None) == code
    assert str(place) not in str(caught.value)


def test_a_name_under_a_file_is_never_a_place_that_is_there(place):
    for name in ("file.txt/x", "to-file/x"):
        with pytest.raises(NotADirectoryError):
            os.stat(f"{place}/{name}")
        try:
            found = paths.real_path(f"{place}/{name}")
        except FileNotFoundError:
            continue
        assert not os.path.lexists(found), name


def test_as_many_links_as_the_kernel_follows(place):
    """`k1`은 파일을 가리키고 `k<n>`은 `k<n-1>`을 가리킨다."""
    for number in range(1, 42):
        (place / f"k{number}").symlink_to(f"k{number - 1}" if number > 1 else "file.txt")
    assert os.path.samefile(place / "k40", place / "file.txt")
    assert str(paths.real_path(place / "k40")) == f"{place}/file.txt"
    for ask in (os.stat, paths.real_path):
        with pytest.raises(OSError) as caught:
            ask(place / "k41")
        assert caught.value.errno == errno.ELOOP


@pytest.mark.parametrize("name", ["", "l", "a", "a/b", "a/b/c", "a/b/x"])
def test_a_name_that_cannot_be_asked_about_has_no_value(place, monkeypatch, name):
    """`l/../x`를 푸는 동안 묻는 이름마다. `l`은 link이고 나머지는 아니다."""
    fault = fault_on_lstat(monkeypatch, place / name, 1)
    with pytest.raises(OSError) as caught:
        paths.real_path(place / "l/../x")
    assert (caught.value.errno, fault.failed) == (errno.EIO, 1)
    assert str(paths.real_path(place / "l/../x")) == f"{place}/a/b/x"


def test_a_link_that_cannot_be_read_has_no_value(place, monkeypatch):
    fault = fault_on_readlink(monkeypatch, place / "to-file", 1)
    with pytest.raises(OSError) as caught:
        paths.real_path(place / "to-link")
    assert (caught.value.errno, fault.failed) == (errno.EIO, 1)


def test_the_function_asks_no_other_resolver():
    """그것들은 실패를 삼키거나 link 뒤의 `..`를 글자로 지운다."""
    nodes = list(ast.walk(ast.parse(inspect.getsource(paths.real_path))))
    called = {
        getattr(node.func, "attr", getattr(node.func, "id", None))
        for node in nodes
        if isinstance(node, ast.Call)
    }
    assert {"lstat", "readlink", "getcwd"} <= called
    assert called & {"realpath", "abspath", "resolve", "absolute"} == set()


# --- 결과 폴더의 검사 ------------------------------------------------------------------------------


def test_without_a_results_folder_the_runs_folder_is_experiments_p0_runs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert paths.runs_dir(None, {}) == tmp_path.resolve() / "experiments" / "p0" / "runs"


def test_with_a_results_folder_the_runs_folder_is_under_it(tmp_path, results):
    assert paths.runs_dir(None, results) == (tmp_path / "results").resolve() / "runs"


@pytest.mark.parametrize("function", [paths.runs_dir, paths.check_under_results])
def test_a_folder_under_the_results_folder_is_taken(tmp_path, results, function):
    base = (tmp_path / "results").resolve()
    (base / "a").mkdir()  # 뒤에 `..`가 오는 이름은 있어야 한다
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


@pytest.mark.parametrize("function", [paths.runs_dir, paths.check_under_results])
def test_dots_are_not_cancelled_as_text(tmp_path, results, function):
    """둘 다 글자로 지우면 결과 폴더 안의 `state`다."""
    (tmp_path / "outside/deep/er").mkdir(parents=True)
    (tmp_path / "results/l").symlink_to(tmp_path / "outside/deep/er")
    for name in ("l/../state", "missing/../state"):
        with pytest.raises(FormatError):
            function(f"{tmp_path}/results/{name}", results)
            pytest.fail(f"{name} was taken")


@pytest.mark.parametrize("function", [paths.runs_dir, paths.check_under_results])
@pytest.mark.parametrize("name", ["results", "results/alias", "results/real"])
def test_a_folder_that_cannot_be_asked_about_is_rejected(
    tmp_path, results, monkeypatch, function, name
):
    """그 이름을 묻는 k번째마다. `alias`는 안의 `real`을 가리킨다."""
    (tmp_path / "results/real").mkdir()
    (tmp_path / "results/alias").symlink_to("real")

    def story(number):
        with monkeypatch.context() as patch:
            fault = fault_on_lstat(patch, tmp_path / name, number)
            if number:
                with pytest.raises(FormatError, match="a path cannot be resolved"):
                    function(tmp_path / "results/alias/r1", results)
                assert fault.failed == 1
            else:
                found = function(tmp_path / "results/alias/r1", results)
                assert str(found) == f"{tmp_path}/results/real/r1"
        return fault.met

    every_time(story)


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

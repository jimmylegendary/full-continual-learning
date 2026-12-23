"""shard의 실행, 「끝남」의 판정, 복사, 여러 run 모아 읽기.

코드 폴더는 시험마다 만드는 작은 git 저장소다(`code_root`). 저장소의 코드가 시험 도중에
바뀌어도 결과가 달라지지 않고, 코드 hash가 다른 경우를 만들 수 있다.
"""

from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from experiments.p1.spk1.common import shard
from experiments.p1.spk1.common.codehash import code_sha256
from fcl.runtime import manifest

MAIN = "toy1-main-2001"
WRITE = f"spk1_s135_{MAIN}_write_k3"
CONTROL = f"spk1_s135_{MAIN}_control"
CAL = "spk1_s135_toy1-cal-1000_write_k3_eta0p1"
TEXT = "spk1_s135_empty_general-text"


def _git(root: Path, *arguments: str) -> None:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run(
        ["git", "-C", str(root), *identity, *arguments], check=True, capture_output=True
    )


def _repository(root: Path, body: str = "x = 1\n") -> Path:
    (root / "fcl").mkdir(parents=True)
    (root / "fcl" / "module.py").write_text(body)
    (root / "uv.lock").write_text("version = 1\n")
    (root / "pyproject.toml").write_text("[project]\n")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "files")
    return root


@pytest.fixture
def code_root(tmp_path):
    return _repository(tmp_path / "code")


def config(**overrides):
    built = {
        "settings_sha256": "1" * 64,
        "model": {
            "id": "random-init-tiny",
            "revision": "0" * 40,
            "files": {"model.safetensors": "2" * 64},
            "tokenizer_sha256": "3" * 64,
            "chat_template_sha256": "4" * 64,
            "dtype": "float32",
        },
        "world_sha256": "5" * 64,
        "generator_version": "toy1",
        "served_context_w": 8192,
        "stop_token_ids": [2],
        "counts_as_evidence": False,
    }
    built.update(overrides)
    return built


def body(results: Path) -> None:
    (results / "answers").mkdir()
    (results / "answers" / "a.jsonl").write_text('{"a":1}\n')


def never(results: Path) -> None:
    raise AssertionError("the body of a finished shard was run")


def run(root, code_root, shard_id=WRITE, settings=None, work=body):
    return shard.run_shard(
        root, shard_id, config() if settings is None else settings, work, code_root=code_root
    )


def _flip(path: Path) -> None:
    """파일의 한 글자를 바꾼다(길이는 그대로)."""
    path.chmod(0o644)
    data = bytearray(path.read_bytes())
    position = data.index(b"1")
    data[position : position + 1] = b"9"
    path.write_bytes(bytes(data))


# --- 정상 종료 -------------------------------------------------------------------


def test_a_finished_shard_has_the_shape_of_a_run_folder(tmp_path, code_root):
    outcome = run(tmp_path / "run", code_root)
    folder = tmp_path / "run" / WRITE
    assert (outcome.status, outcome.skipped, outcome.path) == ("OK", False, folder.resolve())
    assert sorted(p.name for p in folder.iterdir()) == [
        "DONE",
        "events.jsonl",
        "manifest.json",
        "results",
    ]
    results = folder / "results"
    assert sorted(p.name for p in results.iterdir()) == [
        "answers",
        "config.json",
        "manifest.sha256",
    ]
    done = manifest.read_done(folder)
    assert done["status"] == "OK" and done["run_id"] == WRITE
    assert sorted(done["outputs"]) == ["answers/a.jsonl", "config.json", "manifest.sha256"]
    assert manifest.verify_outputs(results, done) == {
        "missing": [],
        "mismatched": [],
        "unexpected": [],
        "irregular": [],
    }
    sealed = (results / "manifest.sha256").read_text().strip()
    assert sealed == hashlib.sha256((folder / "manifest.json").read_bytes()).hexdigest()
    record = manifest.read_manifest(folder, sealed)
    manifest.validate_manifest(record)
    assert record["execution"]["inputs"]["config.json"] == hashlib.sha256(
        (results / "config.json").read_bytes()
    ).hexdigest()
    events = [json.loads(line) for line in (folder / "events.jsonl").read_text().splitlines()]
    assert [event["event"] for event in events] == ["start", "end"]
    assert shard.shard_problems(folder) == []
    assert shard.finished(tmp_path / "run", WRITE)
    assert shard.finished(tmp_path / "run", WRITE, config(), code_root=code_root)


def test_the_manifest_of_a_world_shard_with_a_numeric_world(tmp_path, code_root):
    run(tmp_path, code_root, settings=config(criteria_sha256="ab" * 32))
    record = manifest.read_manifest(tmp_path / WRITE)
    manifest.validate_manifest(record)
    assert record["run_id"] == WRITE
    assert record["intent"] == {"hypothesis_id": "SPK-1", "seal_id": "criteria-" + "ab" * 8}
    assert record["data"]["split_id"] == "main"
    assert record["data"]["world_sha256"] == "5" * 64
    assert record["execution"]["group"] == "hope"
    assert record["execution"]["arm"] == "hope-nosleep"
    assert record["execution"]["seeds"] == {
        "world_seed": 2001,
        "init_seed": 1,
        "order_seed": 12001,
        "sample_seed": None,
        "harness_seed": 22001,
    }
    assert record["execution"]["decode"]["max_new_tokens"] == 16
    assert record["execution"]["decode"]["strategy"] == "greedy"
    assert record["environment"]["flags"] == {"--group": "hope", "--arm": "hope-nosleep"}
    assert record["model"]["quantization"] is None
    stored = json.loads((tmp_path / WRITE / "results" / "config.json").read_text())
    assert stored["world_seed"] == 2001
    assert stored["code_sha256"] == code_sha256(code_root)
    assert stored["counts_as_evidence"] is False


def test_the_control_shard_and_the_calibration_world(tmp_path, code_root):
    run(tmp_path, code_root, shard_id=CONTROL)
    run(tmp_path, code_root, shard_id=CAL)
    control = manifest.read_manifest(tmp_path / CONTROL)
    assert (control["execution"]["group"], control["execution"]["arm"]) == ("transformer", "base")
    assert control["intent"] == {"hypothesis_id": "SPK-1", "seal_id": None}
    assert control["data"]["split_id"] == "main"
    note = json.loads((tmp_path / CONTROL / "results" / "config.json").read_text())["note"]
    assert "ctx" in note and "base" in note
    cal = manifest.read_manifest(tmp_path / CAL)
    assert cal["data"]["split_id"] == "cal"
    assert cal["execution"]["seeds"]["init_seed"] == 100
    assert cal["execution"]["seeds"]["world_seed"] == 1000


def test_the_general_text_shard_has_no_world(tmp_path, code_root):
    run(tmp_path, code_root, shard_id=TEXT, settings=config(world_sha256="6" * 64))
    record = manifest.read_manifest(tmp_path / TEXT)
    assert record["data"]["split_id"] == "general-text"
    assert record["data"]["world_sha256"] == "6" * 64
    assert record["execution"]["seeds"]["world_seed"] == 0
    assert (record["execution"]["group"], record["execution"]["arm"]) == ("transformer", "base")
    stored = json.loads((tmp_path / TEXT / "results" / "config.json").read_text())
    assert stored["world_seed"] == 0 and "일반 글" in stored["note"]


def test_the_table_of_borrowed_arm_names_says_so():
    text = Path(shard.__file__).read_text(encoding="utf-8")
    assert "SPK-1의 가지는 학습된 checkpoint를 쓰는 docs/21의 그 arm이 아니다" in text
    assert "값을 그 arm의 값이라고 부르지 않는다" in text


def test_the_real_repository_can_be_the_code_folder(tmp_path):
    outcome = shard.run_shard(tmp_path, WRITE, config(), body)
    assert outcome.status == "OK"
    record = manifest.read_manifest(tmp_path / WRITE)
    head = subprocess.run(
        ["git", "-C", str(shard.REPO_ROOT), "rev-parse", "HEAD"], capture_output=True, text=True
    ).stdout.strip()
    assert record["code"]["commit"] == head


def test_a_synced_code_folder_without_git(tmp_path, code_root):
    folder = tmp_path / "synced"
    files = {}
    for name in ("fcl/module.py", "uv.lock", "pyproject.toml"):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes((code_root / name).read_bytes())
        files[name] = hashlib.sha256((folder / name).read_bytes()).hexdigest()
    record = {"commit": "c" * 40, "content_sha256": "d" * 64, "files": files, "links": {}}
    (folder / "SYNC.json").write_text(json.dumps(record))
    run(tmp_path / "run", folder)
    built = manifest.read_manifest(tmp_path / "run" / WRITE)
    assert built["code"] == {
        "commit": "c" * 40,
        "dirty": False,
        "diff_sha256": None,
        "content_sha256": "d" * 64,
    }
    stored = json.loads((tmp_path / "run" / WRITE / "results" / "config.json").read_text())
    assert stored["code_sha256"] == code_sha256(code_root)


def test_a_dirty_tree_is_recorded(tmp_path, code_root):
    (code_root / "fcl" / "module.py").write_text("x = 2\n")
    run(tmp_path, code_root)
    record = manifest.read_manifest(tmp_path / WRITE)
    assert record["code"]["dirty"] is True and len(record["code"]["diff_sha256"]) == 64


# --- 끝난 것으로 세지 않는 경우 --------------------------------------------------


def test_an_added_file_makes_the_shard_unfinished(tmp_path, code_root):
    run(tmp_path, code_root)
    (tmp_path / WRITE / "results" / "extra.txt").write_text("x")
    assert not shard.finished(tmp_path, WRITE)
    assert any("unexpected" in p for p in shard.shard_problems(tmp_path / WRITE))


def test_a_changed_character_in_the_config_makes_the_shard_unfinished(tmp_path, code_root):
    run(tmp_path, code_root)
    _flip(tmp_path / WRITE / "results" / "config.json")
    assert not shard.finished(tmp_path, WRITE)
    assert any("mismatched" in p for p in shard.shard_problems(tmp_path / WRITE))


def test_a_changed_character_in_the_manifest_makes_the_shard_unfinished(tmp_path, code_root):
    run(tmp_path, code_root)
    path = tmp_path / WRITE / "manifest.json"
    path.chmod(0o644)
    path.write_bytes(path.read_bytes().replace(b"SPK-1", b"SPK-2"))
    assert not shard.finished(tmp_path, WRITE)
    assert any("manifest.json" in p for p in shard.shard_problems(tmp_path / WRITE))


def test_a_config_that_the_manifest_does_not_name_is_not_finished(tmp_path, code_root):
    run(tmp_path, code_root)
    folder = tmp_path / WRITE
    path = folder / "results" / "config.json"
    path.write_bytes(path.read_bytes() + b" ")
    done = manifest.read_done(folder)
    done["outputs"]["config.json"] = manifest.sha256_file(path)
    (folder / "DONE").write_text(json.dumps(done))
    assert shard.shard_problems(folder) == [
        "config.json is not the configuration the manifest names"
    ]


def test_an_invalid_result_is_not_finished_and_is_returned(tmp_path, code_root):
    def invalid(results: Path) -> None:
        body(results)
        raise shard.ShardInvalid("the empty branch changed the output")

    outcome = run(tmp_path, code_root, work=invalid)
    assert (outcome.status, outcome.reason) == ("INVALID", "the empty branch changed the output")
    done = manifest.read_done(tmp_path / WRITE)
    assert (done["status"], done["exit_code"]) == ("INVALID", 0)
    assert not shard.finished(tmp_path, WRITE)


def test_an_invalid_reason_with_a_path_is_withheld(tmp_path, code_root):
    def invalid(results: Path) -> None:
        raise shard.ShardInvalid(f"bad file {results}")

    outcome = run(tmp_path, code_root, work=invalid)
    assert outcome.status == "INVALID"
    done = manifest.read_done(tmp_path / WRITE)
    assert str(tmp_path) not in done["reason"]
    assert str(tmp_path) not in (tmp_path / WRITE / "events.jsonl").read_text()


def test_an_error_is_recorded_as_failed_and_raised(tmp_path, code_root):
    def broken(results: Path) -> None:
        raise RuntimeError(f"cannot read {results}")

    with pytest.raises(RuntimeError):
        run(tmp_path, code_root, work=broken)
    done = manifest.read_done(tmp_path / WRITE)
    assert (done["status"], done["exit_code"]) == ("FAILED", 1)
    assert done["reason"] == "the body raised RuntimeError"
    assert not shard.finished(tmp_path, WRITE)


@pytest.mark.parametrize("target", ["config.json", "manifest.sha256"])
def test_a_body_that_touches_the_record_files_is_invalid(tmp_path, code_root, target):
    def meddle(results: Path) -> None:
        (results / target).unlink()
        (results / target).write_text("other\n")

    assert run(tmp_path, code_root, work=meddle).status == "INVALID"


def test_a_link_in_the_results_is_invalid(tmp_path, code_root):
    def linked(results: Path) -> None:
        (results / "link").symlink_to(results / "config.json")

    assert run(tmp_path, code_root, work=linked).status == "INVALID"


def test_a_killed_process_leaves_an_unfinished_folder_that_is_kept(tmp_path, code_root):
    marker = tmp_path / "running"
    program = f"""
import sys, time
from pathlib import Path
from experiments.p1.spk1.common import shard
sys.path.insert(0, {str(Path(__file__).parent)!r})
from test_common_shard import config

def body(results):
    (results / "partial.txt").write_text("half")
    Path({str(marker)!r}).write_text("x")
    time.sleep(120)

shard.run_shard({str(tmp_path / "run")!r}, {WRITE!r}, config(), body, code_root={str(code_root)!r})
"""
    environment = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "OMP_NUM_THREADS": "2"}
    child = subprocess.Popen(
        [sys.executable, "-c", program], cwd=shard.REPO_ROOT, env=environment
    )
    try:
        deadline = time.monotonic() + 120
        while not marker.exists():
            assert child.poll() is None, "the child ended before the body ran"
            assert time.monotonic() < deadline
            time.sleep(0.05)
    finally:
        if child.poll() is None:
            os.kill(child.pid, signal.SIGKILL)
        child.wait(timeout=30)

    folder = tmp_path / "run" / WRITE
    assert folder.is_dir() and not (folder / "DONE").exists()
    assert not shard.finished(tmp_path / "run", WRITE)
    assert shard.shard_problems(folder) == ["no DONE"]

    # 다시 돌면 지우지 않고 이름을 바꿔 남긴다.
    assert run(tmp_path / "run", code_root).status == "OK"
    kept = tmp_path / "run" / f"{WRITE}.aborted-1"
    assert (kept / "results" / "partial.txt").read_text() == "half"
    assert shard.finished(tmp_path / "run", WRITE)


# --- 건너뛰기와 거부 -------------------------------------------------------------


def test_a_finished_shard_with_the_same_configuration_is_skipped(tmp_path, code_root):
    run(tmp_path, code_root)
    done = (tmp_path / WRITE / "DONE").read_bytes()
    outcome = run(tmp_path, code_root, work=never)
    assert outcome.skipped and outcome.status == "OK"
    assert (tmp_path / WRITE / "DONE").read_bytes() == done
    assert [p.name for p in tmp_path.iterdir() if p.name != "code"] == [WRITE]


@pytest.mark.parametrize(
    "change",
    [{"settings_sha256": "9" * 64}, {"eta": 0.3}, {"world_sha256": "9" * 64}],
)
def test_a_finished_shard_with_another_configuration_is_refused(tmp_path, code_root, change):
    run(tmp_path / "run", code_root)
    before = (tmp_path / "run" / WRITE / "DONE").read_bytes()
    with pytest.raises(shard.ShardError, match="another configuration"):
        run(tmp_path / "run", code_root, settings=config(**change), work=never)
    assert (tmp_path / "run" / WRITE / "DONE").read_bytes() == before
    assert os.listdir(tmp_path / "run") == [WRITE]
    assert not shard.finished(tmp_path / "run", WRITE, config(**change), code_root=code_root)


def test_a_finished_shard_of_other_code_is_refused(tmp_path, code_root):
    run(tmp_path / "run", code_root)
    other = _repository(tmp_path / "other", "x = 2\n")
    with pytest.raises(shard.ShardError):
        run(tmp_path / "run", other, work=never)


@pytest.mark.parametrize(
    "settings",
    [
        {k: v for k, v in config().items() if k != "settings_sha256"},
        config(settings_sha256="short"),
        config(model={"id": "x"}),
        config(code_sha256="1" * 64),
        config(inputs={"config.json": "1" * 64}),
        config(eta=float("nan")),
        config(served_context_w=0),
    ],
)
def test_a_bad_configuration_leaves_no_folder(tmp_path, code_root, settings):
    with pytest.raises((shard.ShardError, manifest.ManifestError)):
        run(tmp_path / "run", code_root, settings=settings, work=never)
    assert not (tmp_path / "run").exists()


@pytest.mark.parametrize("place", ["repository", "code", "inside-another"])
def test_results_are_not_written_inside_a_work_tree(tmp_path, code_root, place):
    if place == "repository":
        root = shard.REPO_ROOT / "experiments" / "p1" / "runs-in-tree"
    elif place == "code":
        root = code_root / "results"
    else:
        root = _repository(tmp_path / "other") / "deep" / "down"
    with pytest.raises(shard.ShardError, match="inside"):
        run(root, code_root, work=never)
    assert not root.exists()


# --- 복사 ------------------------------------------------------------------------


@pytest.fixture
def previous(tmp_path, code_root):
    """앞 run `r1`: 끝난 shard 둘과 끝나지 않은 shard 하나."""
    runs = tmp_path / "runs"
    run(runs / "r1", code_root)
    run(runs / "r1", code_root, shard_id=CONTROL)

    def stop(results: Path) -> None:
        raise shard.ShardInvalid("stopped")

    run(runs / "r1", code_root, shard_id=CAL, work=stop)
    return runs


def test_finished_shards_are_copied_without_links(tmp_path, code_root, previous):
    report = shard.copy_finished(previous, "r1", "r2")
    assert sorted(report.copied) == sorted([CONTROL, WRITE])
    assert list(report.refused) == [CAL]
    assert sorted(os.listdir(previous / "r2")) == sorted([CONTROL, WRITE])
    for path in (previous / "r2").rglob("*"):
        original = previous / "r1" / path.relative_to(previous / "r2")
        assert not path.is_symlink()
        if path.is_file():
            assert path.read_bytes() == original.read_bytes()
            assert path.stat().st_ino != original.stat().st_ino
            assert path.stat().st_nlink == 1
    assert shard.finished(previous / "r2", WRITE, config(), code_root=code_root)
    assert run(previous / "r2", code_root, work=never).skipped


def test_copying_again_keeps_what_is_there(previous):
    shard.copy_finished(previous, "r1", "r2", shard_ids=[WRITE])
    report = shard.copy_finished(previous, "r1", "r2", shard_ids=[WRITE, "spk1_none"])
    assert report.present == [WRITE] and report.copied == []
    assert report.refused == {"spk1_none": ["not in the previous run"]}


def test_a_shard_whose_file_hash_differs_is_not_copied(previous):
    (previous / "r1" / WRITE / "results" / "answers" / "a.jsonl").write_text('{"a":2}\n')
    report = shard.copy_finished(previous, "r1", "r2")
    assert report.copied == [CONTROL]
    assert any("mismatched" in problem for problem in report.refused[WRITE])
    assert os.listdir(previous / "r2") == [CONTROL]


def test_a_copy_that_differs_from_its_source_is_not_kept(previous, monkeypatch):
    real = shard.shutil.copyfile

    def corrupt(source, target):
        real(source, target)
        if Path(source).name == "events.jsonl":
            with open(target, "ab") as stream:
                stream.write(b"x")

    monkeypatch.setattr(shard.shutil, "copyfile", corrupt)
    report = shard.copy_finished(previous, "r1", "r2")
    assert report.copied == []
    assert report.refused[WRITE] == ["the copy differs from the source"]
    assert os.listdir(previous / "r2") == []


def test_an_unfinished_folder_in_the_destination_is_kept_under_another_name(previous):
    (previous / "r2" / WRITE).mkdir(parents=True)
    report = shard.copy_finished(previous, "r1", "r2", shard_ids=[WRITE])
    assert report.copied == [WRITE]
    assert sorted(os.listdir(previous / "r2")) == [WRITE, f"{WRITE}.aborted-1"]


def test_run_folders_under_a_subfolder(tmp_path, code_root):
    runs = tmp_path / "runs"
    run(runs / "r1" / "results", code_root)
    report = shard.copy_finished(runs, "r1", "r2", subdir="results")
    assert report.copied == [WRITE]
    assert (runs / "r2" / "results" / WRITE / "DONE").is_file()


@pytest.mark.parametrize(
    "previous_name, run_name",
    [("../r1", "r2"), ("r1", "a/b"), ("r1", "r1"), ("/abs", "r2"), ("r.1", "r2")],
)
def test_only_runs_in_the_same_results_folder_can_be_named(previous, previous_name, run_name):
    with pytest.raises(shard.ShardError):
        shard.copy_finished(previous, previous_name, run_name)


def test_a_run_folder_reached_through_a_link_is_refused(tmp_path, previous):
    (previous / "linked").symlink_to(previous / "r1")
    with pytest.raises(shard.ShardError, match="link"):
        shard.copy_finished(previous, "linked", "r2")
    with pytest.raises(shard.ShardError):
        shard.copy_finished(previous, "r1", "r2", subdir="../..")


def test_a_copy_into_a_work_tree_is_refused(previous):
    _git(previous.parent, "init", "-q")
    with pytest.raises(shard.ShardError, match="work tree"):
        shard.copy_finished(previous, "r1", "r2")


# --- 모아 읽기 -------------------------------------------------------------------


def test_shards_of_several_runs_are_collected(tmp_path, code_root):
    run(tmp_path / "a", code_root)
    run(tmp_path / "b", code_root, shard_id=CAL)
    run(tmp_path / "b", code_root, shard_id=TEXT)

    def stop(results: Path) -> None:
        raise shard.ShardInvalid("stopped")

    run(tmp_path / "b", code_root, shard_id=CONTROL, work=stop)
    (tmp_path / "a" / f"spk1_s360_{MAIN}_control").mkdir()
    (tmp_path / "a" / f"{WRITE}.aborted-1").mkdir()
    (tmp_path / "a" / "log.txt").write_text("x")
    collection = shard.collect([tmp_path / "a", tmp_path / "b", tmp_path / "a"])
    assert set(collection.finished) == {
        shard.Key("s135", MAIN, "write", 3, None),
        shard.Key("s135", "toy1-cal-1000", "write", 3, 0.1),
        shard.Key("s135", None, "general-text", None, None),
    }
    record = collection.finished[shard.Key("s135", MAIN, "write", 3, None)]
    assert record.shard_id == WRITE and record.manifest["run_id"] == WRITE
    assert record.config["settings_sha256"] == "1" * 64
    unfinished = {item.shard_id: item.problems for item in collection.unfinished}
    assert unfinished == {
        CONTROL: ["DONE status is INVALID: stopped"],
        f"spk1_s360_{MAIN}_control": ["no DONE"],
    }


def test_the_same_shard_finished_twice_is_not_chosen(tmp_path, code_root):
    run(tmp_path / "a", code_root)
    run(tmp_path / "b", code_root)
    with pytest.raises(shard.ShardError) as error:
        shard.collect([tmp_path / "a", tmp_path / "b"])
    assert str(tmp_path / "a" / WRITE) in str(error.value)
    assert str(tmp_path / "b" / WRITE) in str(error.value)


def test_a_tampered_shard_is_not_counted_as_finished(tmp_path, code_root):
    run(tmp_path / "a", code_root)
    (tmp_path / "a" / WRITE / "results" / "extra").write_text("x")
    collection = shard.collect([tmp_path / "a"])
    assert collection.finished == {}
    assert [item.shard_id for item in collection.unfinished] == [WRITE]


def test_runs_of_different_code_are_not_mixed(tmp_path, code_root):
    run(tmp_path / "a", code_root)
    run(tmp_path / "b", _repository(tmp_path / "other", "x = 2\n"), shard_id=CONTROL)
    with pytest.raises(shard.ShardError, match="code"):
        shard.collect([tmp_path / "a", tmp_path / "b"])


def test_runs_of_different_settings_are_not_mixed(tmp_path, code_root):
    run(tmp_path / "a", code_root)
    run(tmp_path / "b", code_root, shard_id=CONTROL, settings=config(settings_sha256="9" * 64))
    with pytest.raises(shard.ShardError, match="settings"):
        shard.collect([tmp_path / "a", tmp_path / "b"])


def test_a_folder_that_does_not_exist_is_an_error(tmp_path):
    with pytest.raises(shard.ShardError):
        shard.collect([tmp_path / "nothing"])

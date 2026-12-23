"""실행 설정: 형식, 거부하는 것, 커밋된 파일인가, 보정 결과와 맞는가."""

from __future__ import annotations

import copy
import hashlib
import json
import shutil
from decimal import Decimal
from pathlib import Path

import pytest

from experiments.p1.spk1.common import codehash, ids
from experiments.p1.spk1.judge import eta, limits, settings
from experiments.p1.spk1.judge.settings import SettingsError
from tests.p1.test_common_shard import _git, _repository
from tests.p1.test_judge_files import CAL, MAIN, make_settings, save, sha, write_worlds


@pytest.fixture(scope="module")
def registered(tmp_path_factory) -> dict:
    """판정 단계의 등록된 설정 하나. 세계 hash는 실제 세계의 것이다."""
    folder = tmp_path_factory.mktemp("registered")
    text = folder / "general_text.jsonl"
    text.write_text("a general text\n")
    return make_settings(write_worlds(folder / "worlds", MAIN), text)


@pytest.fixture
def record(registered) -> dict:
    return copy.deepcopy(registered)


def calibration(record: dict) -> dict:
    """보정 단계의 설정. 아직 정하지 않은 것은 null이다."""
    return record | {
        "phase": "calibration", "worlds": {CAL: None}, "eta": None, "calibration_sha256": None,
        "general_text": {**record["general_text"], "sha256": None},
    }  # fmt: skip


def test_the_registered_settings_of_both_phases_are_accepted(record):
    settings.check(record)
    settings.check(calibration(record))
    assert settings.runnable_bases(record) == ["s135", "s360"]


# --- 임계를 바꾸는 자리가 없다 -----------------------------------------------------------------

THRESHOLDS = [name.lower() for name in vars(limits) if name.isupper()]


@pytest.mark.parametrize(
    "where",
    [(), ("general_text",), ("branch",), ("write_settings",), ("generation",), ("decode",),
     ("documents",), ("eta",), ("bases", "s135"), ("libraries",)],
)  # fmt: skip
def test_a_threshold_cannot_be_written_in_the_settings(where, record):
    assert {"success_rho", "max_ppl_ratio", "max_lost_branches", "min_pairs"} <= set(THRESHOLDS)
    for name in [*THRESHOLDS, "threshold", "rho_judged"]:
        changed = copy.deepcopy(record)
        inner = changed
        for key in where:
            inner = inner[key]
        inner[name] = 0.4
        with pytest.raises(SettingsError):
            settings.check(changed)


# --- 형식 ---------------------------------------------------------------------------


def _with(record, path, value):
    inner = record
    for key in path[:-1]:
        inner = inner[key]
    if value is KeyError:
        del inner[path[-1]]
    else:
        inner[path[-1]] = value
    return record


@pytest.mark.parametrize("key", settings.KEYS)
def test_every_key_is_required(key, record):
    with pytest.raises(SettingsError):
        settings.check(_with(record, (key,), KeyError))


BASE, TEXT = ("bases", "s135"), "general_text"
WRONG = [
    (("format",), "spk1-settings-2"),
    (("phase",), "phase-1"),
    (("rehearsal",), 0),
    (("rehearsal",), True),  # 실제 기반은 리허설이 아니다
    (("bases", "s360"), KeyError),
    ((*BASE, "model_id"), "random-init-tiny"),
    ((*BASE, "revision"), "1" * 40),
    ((*BASE, "files"), {}),
    ((*BASE, "files", "tokenizer.json"), KeyError),
    ((*BASE, "files", "model.safetensors"), "abc"),
    ((*BASE, "chat_template_sha256"), None),
    (("worlds", MAIN[0]), KeyError),
    (("worlds", CAL), "0" * 64),
    (("worlds", "toy2-main-2000"), "0" * 64),
    (("word_lists",), {}),
    ((TEXT, "windows"), 16),
    ((TEXT, "window_tokens"), 512),
    ((TEXT, "sources"), []),
    ((TEXT, "sources", 0, "commit"), "0" * 40),
    ((TEXT, "sources", 1, "commit"), "main"),
    (("write_settings", "eta"), 0.1),
    (("write_settings", "clip"), 2.0),
    (("write_settings", "dtype"), "bf16"),
    (("k",), [1, 3]),
    (("k",), [1, 3, 5]),
    (("k",), [True, 3, 10]),
    (("eta", "s135", "1"), 0.1),
    (("eta", "s135", "1"), "1e-1"),
    (("eta", "s135", "1"), "0.10"),
    (("eta", "s135", "1"), "-0.1"),
    (("eta", "s135", "1"), "0"),
    (("eta", "s135", "1"), "NaN"),
    (("eta", "s135", "1"), None),
    (("eta", "s135", "3"), KeyError),
    (("eta", "s360"), KeyError),
    (("eta", "s360"), "걸림"),
    (("generation", "main_batch"), 2),
    (("generation", "main_batch"), True),
    (("generation", "auxiliary_batch"), 0),
    (("generation", "auxiliary_batch"), 8),  # 「직렬」이라고 적힌 채다
    (("generation", "auxiliary_equivalence"), "직렬과의 동등성 미확인"),
    (("decode", "max_new_tokens"), 32),
    (("decode", "temperature"), 0.7),
    (("documents", "experiments/p1/spk1/criteria.md"), KeyError),
    (("libraries", "torch"), None),
    (("gpu",), None),
    # 판정 단계에서는 비어 있을 수 없는 것
    (("eta",), None),
    (("worlds", MAIN[1]), None),
    ((TEXT, "sha256"), None),
    (("calibration_sha256",), None),
    (("code_sha256",), None),
]


@pytest.mark.parametrize("path, value", WRONG)
def test_settings_that_are_refused(path, value, record):
    with pytest.raises(SettingsError):
        settings.check(_with(record, path, value))


@pytest.mark.parametrize(
    "path, value",
    [
        (("eta",), {"s135": {"1": "0.1"}}),
        (("calibration_sha256",), "0" * 64),
        (("worlds", CAL), KeyError),
        (("worlds", MAIN[0]), "0" * 64),
    ],
)
def test_calibration_settings_that_are_refused(path, value, record):
    with pytest.raises(SettingsError):
        settings.check(_with(calibration(record), path, value))


@pytest.mark.parametrize(
    "path, value",
    [
        (("worlds", "toy1-main-2003"), "0" * 64),
        (("worlds", "toy1-train-0"), "0" * 64),
        (("branch", "site"), "down-early-r8"),
        (("branch", "site"), "down-all-r16"),
        (("write_settings", "augmentation"), "paraphrase"),
        (("write_settings", "write_method"), "ol1"),
    ],
)
def test_what_a_later_round_runs_is_refused_by_name(path, value, record):
    with pytest.raises(NotImplementedError, match="뒤 라운드"):
        settings.check(_with(record, path, value))


def test_a_larger_auxiliary_batch_is_written_as_unchecked(record):
    record["generation"] = {
        "main_batch": 1, "auxiliary_batch": 8,
        "auxiliary_equivalence": "직렬과의 동등성 미확인",
    }  # fmt: skip
    settings.check(record)


def test_a_repeated_key_and_a_nonfinite_number_are_refused(record):
    payload = json.dumps(record).encode()
    assert settings.parse(payload) == record
    with pytest.raises(SettingsError):
        settings.parse(payload[:-1] + b', "gpu": "another"}')
    with pytest.raises(SettingsError):
        settings.parse(b'{"eta": NaN}')
    with pytest.raises(SettingsError):
        settings.parse(b"eta: 1")


def test_the_hash_of_the_settings_is_that_of_the_file(record, tmp_path):
    path = save(tmp_path / "settings.json", record)
    found = settings.load(path)
    assert (found.record, found.sha256) == (record, hashlib.sha256(path.read_bytes()).hexdigest())


def test_the_registered_books_are_those_of_the_procedure():
    text = (codehash.REPO_ROOT / "experiments/p1/spk1/README.md").read_text(encoding="utf-8")
    for source in settings.GENERAL_TEXT_SOURCES:
        assert source["title"] in text and source["commit"] in text


# --- 관문에 걸린 기반 -----------------------------------------------------------------------


def test_a_base_stopped_at_the_gate_is_not_judged_and_the_other_is(record):
    record["eta"]["s135"] = "보정 단계에서 걸림"
    settings.check(record)
    assert settings.runnable_bases(record) == ["s360"]
    settings.require_base(record, "s360")
    with pytest.raises(SettingsError, match="보정 단계에서 걸림"):
        settings.require_base(record, "s135")
    with pytest.raises(SettingsError):
        settings.require_base(record, "s1700")
    record["eta"]["s360"] = "보정 단계에서 걸림"
    with pytest.raises(SettingsError):
        settings.check(record)


def test_the_calibration_runs_every_base(record):
    for base in ("s135", "s360"):
        settings.require_base(calibration(record), base)


# --- (가) 동기화된 커밋의 파일인가 ----------------------------------------------------------------

NAMES = ["experiments/settings.json", "experiments/calibration.json"]


@pytest.fixture
def repository(tmp_path) -> Path:
    root = _repository(tmp_path / "code")
    (root / "experiments").mkdir()
    for name in NAMES:
        (root / name).write_text("{}\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "settings")
    return root


def problems(root: Path, names=NAMES) -> list[str]:
    return settings.committed_problems(names, root)


def test_the_committed_files_are_accepted(repository):
    assert problems(repository) == []
    assert problems(repository, [repository / name for name in NAMES]) == []


def test_a_settings_file_that_is_not_committed_is_refused(repository):
    (repository / "experiments/new.json").write_text("{}\n")
    assert problems(repository, ["experiments/new.json"]) == ["experiments/new.json is not tracked"]
    _git(repository, "add", "-A")  # 올렸지만 커밋하지 않았다
    assert problems(repository, ["experiments/new.json"]) == ["experiments/new.json is not in HEAD"]


@pytest.mark.parametrize("name", NAMES)
def test_a_file_that_was_edited_after_the_commit_is_refused(name, repository):
    (repository / name).write_text('{"eta": 1}\n')
    assert problems(repository) == [f"{name} differs from HEAD"]
    _git(repository, "add", "-A")
    assert problems(repository) == [f"{name} differs from HEAD"]


def test_a_missing_or_an_outside_file_is_refused(repository, tmp_path):
    (tmp_path / "outside.json").write_text("{}\n")
    assert len(problems(repository, [tmp_path / "outside.json", "experiments/none.json"])) == 2
    (repository / "experiments/link.json").symlink_to(tmp_path / "outside.json")
    assert len(problems(repository, ["experiments/link.json"])) == 1


@pytest.fixture
def synced(repository) -> Path:
    """`.git`이 없는 코드 폴더."""
    shutil.rmtree(repository / ".git")
    listed = {name: hashlib.sha256(b"{}\n").hexdigest() for name in NAMES}
    sync = {"commit": "1" * 40, "content_sha256": "2" * 64, "files": listed, "links": {}}
    save(repository / "SYNC.json", sync)
    return repository


def test_the_files_of_the_synced_commit_are_accepted(synced):
    assert problems(synced) == []


def test_files_that_are_not_those_of_the_synced_commit_are_refused(synced):
    (synced / "experiments/new.json").write_text("{}\n")
    assert problems(synced, ["experiments/new.json"]) == [
        "experiments/new.json is not in the synced commit"
    ]
    (synced / NAMES[1]).write_text('{"eta": 1}\n')
    assert problems(synced) == [f"{NAMES[1]} differs from the synced commit"]


def test_a_folder_without_a_record_of_the_commit_is_refused(synced):
    record = json.loads((synced / "SYNC.json").read_bytes())
    save(synced / "SYNC.json", {k: v for k, v in record.items() if k != "files"})
    assert len(problems(synced)) == 1
    (synced / "SYNC.json").unlink()
    assert len(problems(synced)) == 1


# --- (나) 보정 결과 ------------------------------------------------------------------------


def _calibrated(chosen: dict) -> dict:
    """한 기반의 보정 결과. k마다 정답률이 가장 높은 η를 `chosen`으로 정한다."""
    results = {}
    for k, best in chosen.items():
        grid = [*eta.FIRST_GRID, *(Decimal(best) * factor for factor in eta.NARROW)]
        results[k] = {
            value: eta.Candidate(value, 150 if value == Decimal(best) else 50, 200, -1.0, 1.0)
            for value in grid
        }
    return eta.calibration_record(eta.Gate(200, 20, 160, 0), results)


STOPPED = eta.calibration_record(eta.Gate(200, 46, 160, 0), {})


@pytest.fixture
def pair(record) -> tuple[dict, dict]:
    """(설정, 그 설정의 η를 낸 보정 결과)."""
    record["eta"] = {"s135": {"1": "0.1", "3": "1", "10": "0.1"}, "s360": "보정 단계에서 걸림"}
    found = {
        "format": "spk1-calibration-1", "rehearsal": False,
        "bases": {"s135": _calibrated({1: "0.1", 3: "1", 10: "0.1"}), "s360": STOPPED},
    }  # fmt: skip
    return record, found


def compare(record: dict, found: dict, digest: str | None = None) -> list[str]:
    payload = json.dumps(found).encode()
    record["calibration_sha256"] = digest or hashlib.sha256(payload).hexdigest()
    settings.check(record)
    return settings.calibration_problems(record, payload)


def test_settings_that_follow_their_calibration_are_accepted(pair):
    assert compare(*pair) == []


def test_a_calibration_file_with_another_hash_is_refused(pair):
    assert compare(*pair, digest=sha("another calibration")) == [
        "the calibration file is not the one in the settings"
    ]


@pytest.mark.parametrize("k, text", [("1", "0.3"), ("3", "0.1"), ("10", "0.03")])
def test_one_changed_step_size_is_refused(k, text, pair):
    record, found = pair
    record["eta"]["s135"][k] = text
    (problem,) = compare(record, found)
    assert problem.startswith("s135") and text in problem


def test_a_base_that_the_gate_stopped_cannot_be_given_a_step_size(pair):
    record, found = pair
    record["eta"]["s360"] = {"1": "0.1", "3": "0.1", "10": "0.1"}
    assert len(compare(record, found)) == 1


def test_a_base_that_passed_cannot_be_written_as_stopped(pair):
    record, found = pair
    found["bases"]["s360"] = _calibrated({1: "0.1", 3: "0.1", 10: "0.1"})
    assert len(compare(record, found)) == 1


def test_the_step_size_is_computed_again_and_the_written_choice_is_not_read(pair):
    record, found = pair
    found["bases"]["s135"]["k"]["1"]["chosen"] = "100"
    found["bases"]["s360"]["gate"]["conditions"] = []
    assert compare(record, found) == []
    # 결과를 고치면 다시 셈한 η가 달라진다.
    for one in found["bases"]["s135"]["k"]["1"]["candidates"]:
        one["correct"] = 199 if one["eta"] == "0.03" else one["correct"]
    assert len(compare(record, found)) == 1


def test_an_unfinished_calibration_is_refused(pair):
    record, found = pair
    del found["bases"]["s135"]["k"]["3"]["candidates"][-1]
    (problem,) = compare(record, found)
    assert "has not run" in problem
    del found["bases"]["s135"]
    assert compare(record, found) == ["s135: no calibration"]


def test_the_calibration_of_a_rehearsal_is_refused(pair):
    record, found = pair
    assert len(compare(record, found | {"rehearsal": True})) == 1
    assert len(compare(record, found | {"format": "spk1-calibration-0"})) == 1


def test_the_write_hash_of_a_cell_has_its_step_size(record):
    digest = eta.write_hash(record["write_settings"], "0.3")
    assert digest == ids.write_settings_hash(ids.write_settings(eta=0.3))
    assert digest != eta.write_hash(record["write_settings"], "0.1")

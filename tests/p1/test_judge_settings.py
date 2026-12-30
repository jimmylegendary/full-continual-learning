"""실행 설정: 형식, 거부하는 것, 커밋된 파일인가, 보정 결과와 맞는가."""

from __future__ import annotations

import copy
import hashlib
import json
import re
import shutil
from decimal import Decimal
from pathlib import Path

import pytest

from experiments.p1.spk1.common import codehash, ids
from experiments.p1.spk1.judge import eta, limits, settings, stages
from experiments.p1.spk1.judge.settings import SettingsError
from tests.p1.test_common_shard import _git, _repository
from tests.p1.test_judge_files import (
    CAL, MAIN, make_settings, register_invented, save, sha, write_worlds,
)  # fmt: skip


@pytest.fixture(scope="module")
def registered(tmp_path_factory) -> dict:
    """판정 단계의 등록된 설정 하나. 세계 hash는 실제 세계의 것이다."""
    folder = tmp_path_factory.mktemp("registered")
    text = folder / "general_text.jsonl"
    text.write_text("a general text\n")
    return make_settings(write_worlds(folder / "worlds", MAIN), text)


@pytest.fixture
def record(registered, monkeypatch) -> dict:
    """그 설정의 사본. 설정이 적은 지어낸 기반 파일을 등록한 것으로 바꿔 둔다."""
    register_invented(monkeypatch)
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


# --- 등록한 기반 파일 ------------------------------------------------------------------------


@pytest.fixture
def six(registered) -> dict:
    """등록 값을 바꿔치기하지 않은 판정 설정. 기반마다 README.md 7절의 표를 글자로 옮긴 여섯 파일이다."""
    from tests.p1.test_runner_stages import REGISTERED_FILES

    found = copy.deepcopy(registered)
    for place, base in enumerate(("s135", "s360")):
        files = {name: listed[place] for name, listed in REGISTERED_FILES.items()}
        found["bases"][base]["files"] = files
        assert len(files) == 6
    return found


@pytest.mark.parametrize("phase", ["judgement", "calibration", "repeat"])
def test_the_registered_files_are_accepted_and_others_may_be_there_too(phase, six):
    """실제로 받는 모델 폴더에는 등록하지 않은 이름의 파일이 함께 있다."""
    if phase != "judgement":
        six = calibration(six) if phase == "calibration" else repeating(six, *TWO)
    settings.check(six)
    six["bases"]["s360"]["files"]["README.md"] = "9" * 64
    settings.check(six)


def other_file(base: str, name: str, how: str) -> str:
    return f"등록한 기반 파일과 다르다: {base}의 {name}({how})"


def test_settings_with_two_invented_files_are_refused(registered):
    found = copy.deepcopy(registered)
    assert set(found["bases"]["s135"]["files"]) == {"model.safetensors", "tokenizer.json"}
    with pytest.raises(SettingsError) as error:
        settings.check(found)
    assert str(error.value).split("; ") == [
        other_file(base, name, how)
        for base in ("s135", "s360")
        for name, how in (
            ("config.json", "없다"),
            ("generation_config.json", "없다"),
            ("model.safetensors", "sha256이 다르다"),
            ("special_tokens_map.json", "없다"),
            ("tokenizer.json", "sha256이 다르다"),
            ("tokenizer_config.json", "없다"),
        )
    ]


@pytest.mark.parametrize("base", ["s135", "s360"])
@pytest.mark.parametrize(
    "name", ["config.json", "generation_config.json", "model.safetensors",
             "special_tokens_map.json", "tokenizer.json", "tokenizer_config.json"],
)  # fmt: skip
def test_settings_without_one_registered_file_are_refused(name, base, six):
    files = six["bases"][base]["files"]
    changed = {**files, name: "9" * 64}
    six["bases"][base]["files"] = changed
    with pytest.raises(SettingsError) as error:
        settings.check(six)
    assert str(error.value) == other_file(base, name, "sha256이 다르다")
    if name != "tokenizer.json":  # 그 이름이 없는 것은 형식이 먼저 거부한다
        del changed[name]
        with pytest.raises(SettingsError) as error:
            settings.check(six)
        assert str(error.value) == other_file(base, name, "없다")


def test_the_files_of_a_rehearsal_are_not_the_registered_ones(registered):
    found = copy.deepcopy(registered) | {"rehearsal": True}
    for one in found["bases"].values():
        one.update(model_id="random-init-tiny", revision="0" * 40)
    settings.check(found)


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
    for text in (b"Infinity", b"-Infinity", b"1e309", b"-1e309", b"9" * 400):
        with pytest.raises(SettingsError):
            settings.parse(b'{"eta": ' + text + b"}")
    assert settings.parse(b'{"eta": [1e308, 10, -0.5]}') == {"eta": [1e308, 10, -0.5]}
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


# --- 되풀이의 설정 -------------------------------------------------------------------------

REPEATED = ("toy1-main-2003", "toy1-main-2004", "toy1-main-2005")  # criteria.md 5.3절의 표
NOT_A_SUCCESS = "리허설이라 성공이 아닌 칸도 되풀이한다"


def one_cell(base: str, k: int, **changes) -> dict:
    """단계 1의 칸을 결과 파일의 `cell`의 꼴로."""
    return {
        "base": base, "k": k, "site": "down-all-r8", "augmentation": "none",
        "write_method": "untrained", **changes,
    }  # fmt: skip


def repeating(record: dict, *cells: dict, **changes) -> dict:
    """판정 설정 `record`에서 손으로 적은 되풀이 설정. `changes`는 `repeat` 아래의 값을 바꾼다."""
    return copy.deepcopy(record) | {
        "phase": "repeat",
        "worlds": {name: sha(name) for name in REPEATED},
        "repeat": {
            "stage": 1,
            "cells": [dict(one) for one in cells],
            "judgement_settings_sha256": sha("the settings of the judgement"),
            "judgement_results_sha256": sorted([sha("one result"), sha("another result")]),
            "ol1_measured": {"note": "사람이 준 값", "value": False},
            "without_success": {"note": None, "value": False},
            **changes,
        },
    }  # fmt: skip


TWO = (one_cell("s135", 3), one_cell("s360", 1))


def test_the_worlds_of_a_repeat_are_those_of_the_registered_table():
    assert settings.REPEAT_WORLDS == REPEATED
    seeds = stages.REPEAT_SEEDS[settings.REPEAT_STAGE]
    assert settings.REPEAT_WORLDS == tuple(ids.world_id("main", seed) for seed in seeds)


def test_the_settings_of_a_repeat_are_accepted(record):
    settings.check(repeating(record, *TWO))
    every = [one_cell(base, k) for base in ("s135", "s360") for k in (1, 3, 10)]
    settings.check(repeating(record, *every, ol1_measured={"note": "사람이 준 값", "value": True}))
    assert set(repeating(record)) - set(settings.KEYS) == {"repeat"}


REPEAT_WRONG = {
    "a threshold": (("success_rho",), 0.4, "exactly the keys"),
    "an unknown key of the repeat": (("repeat", "success_rho"), 0.4, "exactly the keys"),
    "no repeat": (("repeat",), KeyError, "exactly the keys"),
    "a repeat of null": (("repeat",), None, "exactly the keys"),
    "stage 5": (("repeat", "stage"), 5, "repeat.stage"),
    "stage true": (("repeat", "stage"), True, "repeat.stage"),
    "a judgement world": (("worlds", MAIN[0]), "0" * 64, "is not a world of the repeat phase"),
    "the calibration world": (("worlds", CAL), "0" * 64, "is not a world of the repeat phase"),
    "two worlds": (("worlds", REPEATED[1]), KeyError, "worlds: all of"),
    "no hash of a world": (("worlds", REPEATED[1]), None, "a sha256 is required"),
    "no cells": (("repeat", "cells"), [], "repeat.cells: a list"),
    "cells of null": (("repeat", "cells"), None, "repeat.cells: a list"),
    "a cell twice": (("repeat", "cells"), [TWO[0], TWO[0]], "each cell once"),
    "another order of the bases": (("repeat", "cells"), [TWO[1], TWO[0]], "each cell once"),
    "another order of k": (
        ("repeat", "cells"), [one_cell("s135", 10), one_cell("s135", 3)], "each cell once",
    ),
    "a cell without its site": (("repeat", "cells", 0, "site"), KeyError, "exactly the keys"),
    "k as text": (("repeat", "cells", 0, "k"), "3", "not a cell"),
    "k = 5": (("repeat", "cells", 0, "k"), 5, "k = 5 is not in the settings"),
    "another base": (("repeat", "cells", 0, "base"), "s1700", "s1700 has no step size"),
    "no hash of the judgement settings": (
        ("repeat", "judgement_settings_sha256"), None, "a sha256 is required",
    ),
    "no result file": (("repeat", "judgement_results_sha256"), [], "every result file"),
    "a result file of null": (
        ("repeat", "judgement_results_sha256"), [None], "a sha256 is required",
    ),
    "a result file twice": (
        ("repeat", "judgement_results_sha256"), ["1" * 64, "1" * 64], "each file once",
    ),
    "result files out of order": (
        ("repeat", "judgement_results_sha256"), ["2" * 64, "1" * 64], "sorted",
    ),
    "a measurement without its note": (("repeat", "ol1_measured", "note"), None, "사람이 준 값"),
    "a measurement of null": (("repeat", "ol1_measured", "value"), None, "true or false"),
    "not a success outside a rehearsal": (
        ("repeat", "without_success"), {"note": NOT_A_SUCCESS, "value": True}, "only a rehearsal",
    ),
    "a note that does not follow": (
        ("repeat", "without_success", "note"), NOT_A_SUCCESS, "repeat.without_success: write",
    ),
    # 판정 설정에서처럼 비어 있을 수 없는 것
    "no step sizes": (("eta",), None, "eta: the repeat phase"),
    "no calibration": (("calibration_sha256",), None, "calibration_sha256"),
    "no hash of the text": ((TEXT, "sha256"), None, "general_text.sha256"),
}  # fmt: skip


@pytest.mark.parametrize("name", REPEAT_WRONG)
def test_settings_of_a_repeat_that_are_refused(name, record):
    path, value, why = REPEAT_WRONG[name]
    with pytest.raises(SettingsError, match=re.escape(why)):
        settings.check(_with(repeating(record, *TWO), path, copy.deepcopy(value)))


@pytest.mark.parametrize("key", settings.REPEAT_KEYS)
def test_every_key_of_the_repeat_is_required(key, record):
    with pytest.raises(SettingsError, match="exactly the keys"):
        settings.check(_with(repeating(record, *TWO), ("repeat", key), KeyError))


@pytest.mark.parametrize(
    "path, value",
    [
        (("repeat", "stage"), 2),
        (("repeat", "stage"), 4),
        (("worlds", "toy1-main-2006"), "0" * 64),  # 단계 2의 되풀이 세계
        (("repeat", "cells", 0, "site"), "down-all-r16"),
        (("repeat", "cells", 0, "augmentation"), "b"),
        (("repeat", "cells", 0, "write_method"), "ol1-first"),
    ],
)
def test_the_repeat_of_a_later_stage_is_refused_by_name(path, value, record):
    with pytest.raises(NotImplementedError, match="뒤 라운드"):
        settings.check(_with(repeating(record, *TWO), path, value))


def test_a_cell_of_a_base_stopped_at_the_gate_is_not_repeated(record):
    record["eta"]["s360"] = "보정 단계에서 걸림"
    settings.check(repeating(record, TWO[0]))
    with pytest.raises(SettingsError, match="s360 has no step size"):
        settings.check(repeating(record, *TWO))
    settings.require_base(repeating(record, TWO[0]), "s135")
    with pytest.raises(SettingsError, match="보정 단계에서 걸림"):
        settings.require_base(repeating(record, TWO[0]), "s360")


def test_a_rehearsal_may_repeat_a_part(record):
    """세계의 일부, 설정의 k, 성공이 아닌 칸."""
    record |= {"rehearsal": True, "k": [3]}
    for base, one in record["bases"].items():
        one.update(model_id="random-init-tiny", revision="0" * 40)
        record["eta"][base] = {"3": "0.1"}
    unsuccessful = {"note": NOT_A_SUCCESS, "value": True}
    found = repeating(record, TWO[0], without_success=unsuccessful)
    del found["worlds"][REPEATED[0]]
    settings.check(found)
    with pytest.raises(SettingsError, match="k = 1 is not in the settings"):
        settings.check(repeating(record, *TWO))


@pytest.mark.parametrize("phase", ["calibration", "judgement"])
def test_the_other_phases_do_not_take_the_key_of_the_repeat(phase, record):
    given = record if phase == "judgement" else calibration(record)
    with pytest.raises(SettingsError, match="exactly the keys"):
        settings.check({**given, "repeat": repeating(record, *TWO)["repeat"]})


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
ONE_STOPPED = {"s135": {"1": "0.1", "3": "1", "10": "0.1"}, "s360": "보정 단계에서 걸림"}


def calibration_file(record: dict, bases: dict) -> dict:
    """`record`와 같은 코드, 일반 글, 기반, 쓰기 설정으로 돈 보정의 결과 파일."""
    return {
        "format": "spk1-calibration-1", "rehearsal": record["rehearsal"],
        "settings_sha256": sha("the settings of the calibration"),
        "code_sha256": record["code_sha256"],
        "world": CAL, "world_sha256": sha("the world of the calibration"),
        "general_text_sha256": record["general_text"]["sha256"],
        "models": {
            base: {"revision": one["revision"], "files": dict(one["files"])}
            for base, one in record["bases"].items()
        },
        "write_settings": {k: v for k, v in record["write_settings"].items() if k != "eta"},
        "bases": json.loads(json.dumps(bases)),
    }  # fmt: skip


def one_stopped(record: dict) -> dict:
    """η가 `ONE_STOPPED`가 되는 보정 결과 파일."""
    passed = _calibrated({1: "0.1", 3: "1", 10: "0.1"})
    return calibration_file(record, {"s135": passed, "s360": copy.deepcopy(STOPPED)})


@pytest.fixture
def stopped() -> dict:
    """관문에 걸린 기반의 기록. 시험이 고쳐도 모듈의 `STOPPED`는 그대로다."""
    return copy.deepcopy(STOPPED)


@pytest.fixture
def pair(record) -> tuple[dict, dict]:
    """(설정, 그 설정의 η를 낸 보정 결과)."""
    record["eta"] = copy.deepcopy(ONE_STOPPED)
    return record, one_stopped(record)


def raw(literal: str) -> str:
    """`written`이 따옴표 없이 적을 JSON 글자. `1e309`는 Python의 수로 적을 수 없다."""
    return f"raw:{literal}"


def written(found: dict) -> bytes:
    return re.sub(r'"raw:([^"]*)"', r"\1", json.dumps(found)).encode()


def compare(record: dict, found: dict, digest: str | None = None) -> list[str]:
    payload = written(found)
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


# --- 보정 결과의 값 ------------------------------------------------------------------------


def solo(
    c: int, piece: int, k: int = 1, *, base="s135", text="0.01", seed=100, world=CAL, clip=1.0
) -> str:
    """보정 세계의 조각 직후 가지 하나. `text`는 η이고 `clip`은 쓰기 설정의 norm_clip이다."""
    digest = eta.write_hash({**ids.write_settings(eta=1.0), "eta": None, "norm_clip": clip}, text)
    context = ids.context_id(world, c)
    return ids.branch_id(context, base, "down-all-r8", digest, k, seed, f"solo-p{piece}")


def first(**changes):
    """s135의 k = 1의 첫 후보(η 0.01)를 고친다."""
    return lambda found: found["bases"]["s135"]["k"]["1"]["candidates"][0].update(changes)


def lost(*branches: str, k: str = "1", place: int = 0):
    """s135의 후보 하나의 발산 목록을 이 가지들로 한다. 일반 글을 재지 않는 가지들이다."""

    def change(found: dict) -> None:
        one = found["bases"]["s135"]["k"][k]["candidates"][place]
        one.update(diverged=list(branches), mean_logprob=None)

    return change


def gate(where: str = "s135", /, **changes):
    return lambda found: found["bases"][where]["gate"].update(changes)


def twice(text: str, place: int, **changes):
    """k = 1에 η 0.1의 결과를 하나 더 넣는다. 넣은 것은 맞힌 수가 다르다."""

    def change(found: dict) -> None:
        listed = found["bases"]["s135"]["k"]["1"]["candidates"]
        (one,) = [one for one in listed if one["eta"] == "0.1"]
        listed.insert(place, {**one, "eta": text, "correct": 60, **changes})

    return change


def dropped(name: str):
    def change(found: dict) -> None:
        del found["bases"]["s135"]["k"]["1"]["candidates"][0][name]

    return change


EIGHT = [solo(c, piece) for c in (0, 1) for piece in (1, 2, 3, 4)]
HIGH, LOW = "바닥이 높다", "천장이 낮다"
COUNT = "0 이상 200 이하의 정수가 아니다"
LISTED = "발산 목록이 서로 다른 조각 직후 가지의 id가 아니다"
FOREIGN = "이(가) 이 후보의 가지("
TWICE = "k = 1: η 0.1의 결과가 2번 있다"
REFUSED = {
    # 같은 η가 두 번
    "a second 0.1 before": (twice("0.1", 0), TWICE),
    "a second 0.1 after": (twice("0.1", 7), TWICE),
    "a second 0.1 written as 0.10": (twice("0.10", 7), TWICE),
    "an equal second 0.1": (twice("0.1", 7, correct=150), TWICE),
    # 문항 수
    "gate questions 1": (gate(questions=1), "관문: 문항 수가 1이다"),
    "gate questions 0": (gate(questions=0), "관문: 문항 수가 0이다"),
    "gate questions 200.0": (gate(questions=200.0), "관문: 문항 수가 200.0이다"),
    "candidate questions 1": (first(questions=1), "k = 1, η 0.01: 문항 수가 1이다"),
    "candidate questions 0": (first(questions=0), "문항 수가 0이다"),
    "candidate questions 400": (first(questions=400), "문항 수가 400이다"),
    # 개수
    "gate base -1": (gate(base=-1), COUNT),
    "gate ctx 201": (gate(ctx=201), COUNT),
    "gate format_fail true": (gate(ctx_format_fail=True), COUNT),
    "gate base 20.0": (gate(base=20.0), COUNT),
    "gate ctx null": (gate(ctx=None), COUNT),
    "candidate correct -1": (first(correct=-1), COUNT),
    "candidate correct 201": (first(correct=201), COUNT),
    "candidate correct true": (first(correct=True), COUNT),
    "candidate correct 50.0": (first(correct=50.0), COUNT),
    "candidate correct text": (first(correct="50"), COUNT),
    "gate ctx 180 and format_fail 30": (
        gate(ctx=180, ctx_format_fail=30), "ctx에서 맞힌 수와 형식 실패 수의 합이 210이다",
    ),
    "gate ctx 160 and format_fail 41": (
        gate(ctx=160, ctx_format_fail=41), "ctx에서 맞힌 수와 형식 실패 수의 합이 201이다",
    ),
    # 실수
    "logprob 0.5": (first(mean_logprob=0.5), "log-prob의 평균은 0 이하다"),
    "logprob 1": (first(mean_logprob=1), "log-prob의 평균은 0 이하다"),
    "ratio 0": (first(mean_ratio=0), "perplexity의 비율은 0보다 크다"),
    "ratio 0.0": (first(mean_ratio=0.0), "perplexity의 비율은 0보다 크다"),
    "ratio -1.0": (first(mean_ratio=-1.0), "perplexity의 비율은 0보다 크다"),
    "ratio true": (first(mean_ratio=True), "유한한 수도 null도 아니다"),
    "ratio text": (first(mean_ratio="1.0"), "유한한 수도 null도 아니다"),
    "ratio missing": (dropped("mean_ratio"), "유한한 수도 null도 아니다"),
    "logprob false": (first(mean_logprob=False), "유한한 수도 null도 아니다"),
    "logprob missing": (dropped("mean_logprob"), "유한한 수도 null도 아니다"),
    "ratio 1e309": (first(mean_ratio=raw("1e309")), "the file has 1e309"),
    "logprob -1e309": (first(mean_logprob=raw("-1e309")), "the file has -1e309"),
    "ratio of 400 digits": (first(mean_ratio=raw("9" * 400)), "is not finite in float64"),
    "correct 1e309": (first(correct=raw("1e309")), "the file has 1e309"),
    "ratio NaN": (first(mean_ratio=raw("NaN")), "the file has NaN"),
    "ratio Infinity": (first(mean_ratio=raw("Infinity")), "the file has Infinity"),
    "logprob -Infinity": (first(mean_logprob=raw("-Infinity")), "the file has -Infinity"),
    "eta NaN": (first(eta="NaN"), "η가 유한한 양수의 십진 글자가 아닌"),
    "eta 1e400": (first(eta="1e400"), "η가 유한한 양수의 십진 글자가 아닌"),
    # 발산 목록
    "a logprob with a diverged branch": (
        first(diverged=[solo(0, 2)]), "평균 log-prob이 null이 아니다",
    ),
    "a ratio with a diverged branch of the text": (
        first(diverged=[solo(1, 4)], mean_logprob=None), "비율 평균이 null이 아니다",
    ),
    "181 correct with one diverged branch": (
        first(diverged=[solo(0, 2)], mean_logprob=None, correct=181), "많아야 180이다",
    ),
    "41 correct with eight diverged branches": (
        first(diverged=EIGHT, mean_logprob=None, mean_ratio=None, correct=41), "많아야 40이다",
    ),
    "a branch listed twice": (
        first(diverged=[solo(0, 2)] * 2, mean_logprob=None), LISTED,
    ),
    "a branch of another k": (first(diverged=[solo(0, 2, k=3)], mean_logprob=None), LISTED),
    "a branch of the other base": (lost(solo(0, 2, base="s360")), FOREIGN),
    "a branch of another step size": (lost(solo(0, 2, text="0.1")), FOREIGN),
    "a branch of another write setting": (lost(solo(0, 2, clip=2.0)), FOREIGN),
    "a branch of another init seed": (lost(solo(0, 2, seed=0)), FOREIGN),
    "a branch of another world": (lost(solo(0, 2, world="toy1-cal-1001")), FOREIGN),
    "a branch of the other base after its own": (
        lost(solo(0, 2), solo(1, 3, base="s360")), solo(1, 3, base="s360") + FOREIGN,
    ),
    "a branch of the first step size in the second": (
        lost(solo(0, 2, k=3, text="0.01"), k="3", place=1), "k = 3, η 0.1: 발산 목록의 ",
    ),
    "a name that is no branch": (first(diverged=["b"], mean_logprob=None), LISTED),
    "a list of null": (first(diverged=[None], mean_logprob=None), LISTED),
    "no list": (first(diverged=None), LISTED),
    # 걸린 조건
    "a missing condition": (gate("s360", conditions=[]), "s360: 관문: 개수에서 다시 낸"),
    "an extra condition": (gate("s360", conditions=[HIGH, LOW]), "s360: 관문: 개수에서 다시 낸"),
    "another condition": (gate("s360", conditions=[LOW]), "s360: 관문: 개수에서 다시 낸"),
    "a condition of a passed base": (gate(conditions=[HIGH]), "s135: 관문: 개수에서 다시 낸"),
    "conditions of null": (gate(conditions=None), "s135: 관문: 개수에서 다시 낸"),
}  # fmt: skip


@pytest.mark.parametrize("name", REFUSED)
def test_a_value_that_makes_no_sense_is_refused(name, pair):
    record, found = pair
    change, why = REFUSED[name]
    change(found)
    problems = compare(record, found)
    assert len(problems) == 1 and why in problems[0]


def test_the_place_of_a_repeated_step_size_does_not_change_the_reason(pair):
    """먼저 온 것이든 나중 온 것이든 어느 하나를 고르지 않는다."""
    record, found = pair
    listed = found["bases"]["s135"]["k"]["1"]["candidates"]
    ((place, one),) = [(n, one) for n, one in enumerate(listed) if one["eta"] == "0.1"]
    other = {**one, "correct": 60}
    problems = []
    for rows in ([one, other], [other, one]):
        listed[place : place + 1] = rows
        problems.append(compare(record, found))
        listed[place : place + 2] = [one]
    assert problems == [[f"s135: {TWICE}"]] * 2 and compare(record, found) == []


ACCEPTED = {
    "a ratio of null without a diverged branch": first(mean_ratio=None),
    "a logprob of null without a diverged branch": first(mean_logprob=None),
    "one diverged branch": first(diverged=[solo(0, 2)], mean_logprob=None),
    "a diverged branch of the text": first(
        diverged=[solo(0, 1)], mean_logprob=None, mean_ratio=None
    ),
    "40 correct with eight diverged branches": first(
        diverged=EIGHT, mean_logprob=None, mean_ratio=None, correct=40
    ),
    "an integer ratio": first(mean_ratio=1),
    "a logprob of 0": first(mean_logprob=0),
    "a logprob of 0.0": first(mean_logprob=0.0),
    "every question right or without a value": gate(ctx=180, ctx_format_fail=20),
    "a diverged branch of the second step size at k = 3": lost(
        solo(0, 2, k=3, text="0.1"), k="3", place=1
    ),
}


def test_a_positive_logprob_does_not_choose_another_step_size(pair):
    """맞힌 수가 같은 η 0.1과 0.3 가운데 평균 log-prob이 +0.5인 0.3이 골라졌다."""
    record, found = pair
    candidates = {one["eta"]: one for one in found["bases"]["s135"]["k"]["1"]["candidates"]}
    candidates["0.3"].update(correct=150, mean_logprob=0.5)
    assert candidates["0.1"]["correct"] == 150 and candidates["0.1"]["mean_logprob"] == -1.0
    record["eta"]["s135"]["1"] = "0.3"
    assert compare(record, found) == [
        "s135: k = 1, η 0.3: mean_logprob이 0.5이다. log-prob의 평균은 0 이하다"
    ]


@pytest.mark.parametrize("name", ACCEPTED)
def test_what_a_calibration_can_write_is_accepted(name, pair):
    record, found = pair
    ACCEPTED[name](found)
    assert compare(record, found) == []


def test_the_values_of_a_rehearsal_are_checked_too(registered):
    record = copy.deepcopy(registered)
    record["rehearsal"] = True
    for one in record["bases"].values():
        one.update(model_id="random-init-tiny", revision="0" * 40)
    record["eta"] = {"s135": ONE_STOPPED["s135"], "s360": ONE_STOPPED["s135"]}
    passed = _calibrated({1: "0.1", 3: "1", 10: "0.1"})
    found = calibration_file(record, {"s135": passed, "s360": passed})
    assert compare(record, found) == []
    for name in ("a second 0.1 after", "ratio 0", "a condition of a passed base"):
        spoiled = copy.deepcopy(found)
        REFUSED[name][0](spoiled)
        (problem,) = compare(record, spoiled)
        assert REFUSED[name][1] in problem


# --- 보정과 판정이 같은 조건에서 도는가 ------------------------------------------------------------


def _set(*path, value=KeyError):
    return lambda found: _with(found, path, value)


OTHER = "9" * 64
ANOTHER = {
    "the code": (_set("code_sha256", value=OTHER), "코드 경로의 내용 hash"),
    "no code": (_set("code_sha256"), "코드 경로의 내용 hash"),
    "the text": (_set("general_text_sha256", value=OTHER), "일반 글"),
    "a text of null": (_set("general_text_sha256", value=None), "일반 글"),
    "the revision": (_set("models", "s135", "revision", value="9" * 40), "s135의 revision"),
    "no revision": (_set("models", "s135", "revision"), "s135의 revision"),
    "the files of the stopped base": (
        _set("models", "s360", "files", "tokenizer.json", value=OTHER), "s360의 파일",
    ),
    "a missing file": (_set("models", "s135", "files", "model.safetensors"), "s135의 파일"),
    "the write settings": (_set("write_settings", "norm_clip", value=2.0), "쓰기 설정"),
    "no write settings": (_set("write_settings"), "쓰기 설정"),
}  # fmt: skip


WORLD_WHY = "보정 결과의 세계가 등록한 보정 세계가 아니다"
SHAPELESS = {
    "a judgement world": (_set("world", value="toy1-main-2000"), WORLD_WHY),
    "no world": (_set("world"), WORLD_WHY),
    "a list of worlds": (_set("world", value=[CAL]), WORLD_WHY),
    "63 characters of the world": (
        _set("world_sha256", value="9" * 63), "보정 결과의 세계의 sha256이 sha256의 꼴이 아니다",
    ),
    "no hash of the world": (
        _set("world_sha256"), "보정 결과의 세계의 sha256이 sha256의 꼴이 아니다",
    ),
    "a hash of the settings in capitals": (
        _set("settings_sha256", value="A" * 64), "보정 결과의 설정의 sha256이 sha256의 꼴이 아니다",
    ),
}  # fmt: skip


@pytest.mark.parametrize("rehearsal", [False, True])
@pytest.mark.parametrize("name", SHAPELESS)
def test_a_calibration_has_a_registered_world_and_real_hashes(name, rehearsal, pair):
    record, found = pair
    if rehearsal:
        record["rehearsal"] = True
        for one in record["bases"].values():
            one.update(model_id="random-init-tiny", revision="0" * 40)
        record["eta"]["s360"] = record["eta"]["s135"]
        passed = found["bases"]["s135"]
        found = calibration_file(record, {"s135": passed, "s360": passed})
    assert compare(record, found) == []
    change, why = SHAPELESS[name]
    change(found)
    (problem,) = compare(record, found)
    assert why in problem


@pytest.mark.parametrize("name", ANOTHER)
def test_a_calibration_of_another_run_is_refused(name, pair):
    record, found = pair
    change, what = ANOTHER[name]
    change(found)
    assert compare(record, found) == [f"보정 결과의 {what}이(가) 설정에 등록한 것과 다르다"]


@pytest.mark.parametrize(
    "path, what",
    [
        (("code_sha256",), "코드 경로의 내용 hash"),
        (("general_text", "sha256"), "일반 글"),
        (("bases", "s360", "files", "README.md"), "s360의 파일"),
    ],
)
def test_settings_that_changed_after_the_calibration_are_refused(path, what, pair):
    record, found = pair
    _with(record, path, OTHER)
    assert compare(record, found) == [f"보정 결과의 {what}이(가) 설정에 등록한 것과 다르다"]


def test_a_calibration_without_its_models_is_refused(pair):
    record, found = pair
    del found["models"]
    assert len(compare(record, found)) == 4  # 두 기반의 revision과 파일


def shard_record(record: dict, **libraries) -> tuple[dict, dict]:
    """설정과 같은 값을 적은 shard의 (config, manifest). manifest에는 견주는 자리만 있다."""
    base, documents = record["bases"]["s135"], record["documents"]
    config = {
        "settings_sha256": "5" * 64, "code_sha256": record["code_sha256"],
        "criteria_sha256": documents["experiments/p1/spk1/criteria.md"],
        "toy_world_spec_sha256": documents["experiments/p1/spk1/toy_world_spec.md"],
        "model": {
            "id": base["model_id"], "revision": base["revision"], "files": base["files"],
            "chat_template_sha256": base["chat_template_sha256"], "dtype": "float32",
        },
    }  # fmt: skip
    found = {name: value for name, value in {**record["libraries"], **libraries}.items() if value}
    return config, {"environment": {"libraries": found, "gpu_model": record["gpu"]}}


@pytest.mark.parametrize(
    "libraries, problems",
    [
        ({}, []),
        ({"tokenizers": "0.22.1"}, []),
        ({"tokenizers": "0.22.1", "torch": "2.0.0"}, ["라이브러리 판본"]),
        ({"safetensors": None}, ["라이브러리 판본"]),
    ],
    ids=["same", "one more name", "another version", "a missing name"],
)
def test_only_the_registered_libraries_of_a_shard_are_compared(libraries, problems, record):
    chosen = settings.Settings(record, "5" * 64)
    found = settings.shard_problems(chosen, "s135", *shard_record(record, **libraries))
    assert found == [f"{what}이(가) 설정에 등록한 것과 다르다" for what in problems]


def test_the_write_hash_of_a_cell_has_its_step_size(record):
    digest = eta.write_hash(record["write_settings"], "0.3")
    assert digest == ids.write_settings_hash(ids.write_settings(eta=0.3))
    assert digest != eta.write_hash(record["write_settings"], "0.1")

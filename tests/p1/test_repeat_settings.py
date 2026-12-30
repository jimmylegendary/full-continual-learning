"""되풀이의 실행 설정을 판정 설정과 판정 결과에서 만드는 명령 `runner settings --phase repeat`.

두 기반의 길은 커밋된 판정 설정, 지어낸 가중치 파일, 손으로 적은 판정 결과로 돈다. 기대하는 칸은
criteria.md 5.2절과 5.3절에서 손으로 낸 것이다. 모델은 올리지 않고, 여기의 판정은 SPK-1의 결과가 아니다.
"""

from __future__ import annotations

import copy
import hashlib
import json
import shutil
from fractions import Fraction
from pathlib import Path

import pytest

from experiments.p1.spk1.common import codehash
from experiments.p1.spk1.judge import __main__ as judge_command
from experiments.p1.spk1.judge import stages as judged_stages
from experiments.p1.spk1.judge.cell import Cell
from experiments.p1.spk1.runner import __main__ as command
from experiments.p1.spk1.runner import pool, stages
from tests.p1 import tiny_model
from tests.p1.test_judge_files import GPU, LIBRARIES, MAIN, make_settings, save, sha, write_worlds
from tests.p1.test_judge_settings import (
    NOT_A_SUCCESS,
    REPEATED,
    _calibrated,
    calibration,
    calibration_file,
    one_cell,
)
from tests.p1.test_overall_common import command as next_of
from tests.p1.test_overall_common import (
    file_of,
    files_of,
    first_stage,
    later,
    repeat_file,
    result,
    second_stage,
)
from tests.p1.test_runner_files import Place, save_windows, windows
from tests.p1.test_runner_stages import (
    BASES,
    SETTINGS,
    code,
    commit,
    digests,
    fake_files,
    here,
    never,
)

__all__ = ["code"]  # 빌려 온 fixture
ETA = {"1": "0.1", "3": "1", "10": "0.1"}
NOT_RUN = {"judgement": "NOT RUN", "order": None, "flags": []}
STOPPED = {
    "judgement": "판정 불가(보정 단계)", "order": None, "flags": [], "calibration": ["바닥이 높다"],
}  # fmt: skip
SUCCESS, REFUTED, INVALID, NO_PPL = 10, 8, 1, 9  # criteria.md 3절의 순서


class Judged:
    """판정까지 마친 저장소: 커밋된 판정 설정과 보정 결과, 되풀이 세계, 모델 폴더, 일반 글."""

    def __init__(self, root: Path, code: Path) -> None:
        self.folders = {base: root / "models" / base for base in BASES}
        for base, folder in self.folders.items():
            folder.mkdir(parents=True)
            for name, payload in fake_files()[base].items():
                (folder / name).write_bytes(payload)
        self.worlds = write_worlds(root / "worlds", REPEATED)
        self.text = save_windows(root / "general_text.jsonl", windows())
        template = sha(tiny_model.CHAT_TEMPLATE)
        self.record = make_settings(
            self.worlds, self.text,
            eta={base: dict(ETA) for base in BASES},
            code_sha256=codehash.code_sha256(code),
        )  # fmt: skip
        self.record["worlds"] = {name: sha(name) for name in MAIN}
        for base, one in self.record["bases"].items():
            one |= {"files": digests(self.folders[base]), "chat_template_sha256": template}
        self.code = root / "code"
        shutil.copytree(code, self.code)
        self.write(self.code, self.record)

    @staticmethod
    def write(root: Path, record: dict) -> None:
        """판정 설정과, 그 η를 낸 보정 결과를 `root`에 커밋한다."""
        steps = {int(k): text for k, text in ETA.items()}
        found = calibration_file(record, {base: _calibrated(steps) for base in BASES})
        payload = json.dumps(found).encode()
        (root / SETTINGS).mkdir(parents=True, exist_ok=True)
        (root / SETTINGS / "calibration.json").write_bytes(payload)
        digest = hashlib.sha256(payload).hexdigest()
        save(root / SETTINGS / "settings-judgement.json", record | {"calibration_sha256": digest})
        commit(root)


@pytest.fixture(scope="module")
def judged(code, tmp_path_factory) -> Judged:
    return Judged(tmp_path_factory.mktemp("judged"), code)


def written(folder: Path, name: str, payload: bytes, settings: Path, **changes) -> Path:
    """`file_of`의 결과 파일을 `settings`로 낸 것으로 적는다."""
    digest = hashlib.sha256(settings.read_bytes()).hexdigest()
    return save(folder / name, {**json.loads(payload), "settings_sha256": digest, **changes})


class Call:
    """`settings --phase repeat`를 부른다. `root`는 고쳐도 되는 저장소의 사본이거나 `judged.code`다."""

    def __init__(self, judged: Judged, folder: Path, patch, capsys) -> None:
        self.judged, self.folder, self.patch, self.capsys = judged, folder, patch, capsys
        self.out = folder / "made"
        self.at(judged.code)

    def at(self, root: Path) -> None:
        self.root = root
        here(self.patch, root)
        self.patch.setattr(pool, "run", never)
        self.settings = root / SETTINGS / "settings-judgement.json"
        self.calibration = root / SETTINGS / "calibration.json"

    def copy(self) -> Path:
        root = self.folder / "repository"
        shutil.copytree(self.judged.code, root)
        self.at(root)
        return root

    def results(self, given=None, repeats=None, name="result.json", **changes) -> Path:
        given = SOME if given is None else given
        return written(self.folder, name, file_of(given, repeats), self.settings, **changes)

    def argv(self, *results: Path, without=(), **changed) -> list[str]:
        folders = changed.pop("folders", self.judged.folders)
        given = {
            "--settings": self.settings, "--calibration": self.calibration, "--stage": 1,
            "--ol1-measured": "no", "--worlds-dir": self.judged.worlds,
            "--general-text": self.judged.text, "--out": self.out,
            **{"--" + name.replace("_", "-"): value for name, value in changed.items()},
        }  # fmt: skip
        flags = [str(one) for pair in given.items() if pair[0] not in without for one in pair]
        listed = ["--results", *map(str, results)] if results else []
        bases = [f"--base-dir={base}={folder}" for base, folder in folders.items()]
        return ["settings", "--phase", "repeat", *flags, *listed, *bases]

    def made(self, *results: Path, more=(), **changed) -> dict:
        assert command.main([*self.argv(*results, **changed), *map(str, more)]) == 0
        made = Path(changed.get("out", self.out)) / "settings-repeat.json"
        return json.loads(made.read_bytes())

    def refused(self, *results: Path, more=(), **changed) -> str:
        """종료 코드 2이고 아무것도 만들지 않는다. 까닭을 준다."""
        self.capsys.readouterr()
        assert command.main([*self.argv(*results, **changed), *map(str, more)]) == 2
        assert not self.out.exists()
        return self.capsys.readouterr().err.strip()


@pytest.fixture
def call(judged, tmp_path, monkeypatch, capsys) -> Call:
    return Call(judged, tmp_path, monkeypatch, capsys)


# 135M의 k = 3과 360M의 k = 1이 성공이고 나머지 넷이 반증이다.
SOME = first_stage((REFUTED, SUCCESS, REFUTED), (SUCCESS, REFUTED, REFUTED))
SOME_CELLS = [one_cell("s135", 3), one_cell("s360", 1)]


# --- 만든 것 -------------------------------------------------------------------------------


def test_the_settings_of_the_repeat_keep_those_of_the_judgement(call, judged):
    found = call.made(path := call.results())
    before = json.loads(call.settings.read_bytes())
    kept = {
        "format", "rehearsal", "bases", "word_lists", "general_text", "branch", "write_settings",
        "k", "eta", "calibration_sha256", "generation", "decode", "documents", "code_sha256",
    }  # fmt: skip
    assert {name: found[name] for name in kept} == {name: before[name] for name in kept}
    assert set(found) == kept | {"phase", "worlds", "libraries", "gpu", "repeat"}
    assert found["eta"] == {"s135": ETA, "s360": ETA}  # 되풀이하지 않는 칸의 것도 그대로다
    assert found["phase"] == "repeat" and list(found["worlds"]) == list(REPEATED)
    for name, digest in found["worlds"].items():
        pairs = [[one.name, hashlib.sha256(one.read_bytes()).hexdigest()]
                 for one in sorted((judged.worlds / name).iterdir())]  # fmt: skip
        assert digest == sha(json.dumps(pairs, separators=(",", ":")))
    assert found["repeat"] == {
        "stage": 1,
        "cells": SOME_CELLS,
        "judgement_settings_sha256": hashlib.sha256(call.settings.read_bytes()).hexdigest(),
        "judgement_results_sha256": [hashlib.sha256(path.read_bytes()).hexdigest()],
        "ol1_measured": {"note": "사람이 준 값", "value": False},
        "without_success": {"note": None, "value": False},
    }
    assert [one.name for one in call.out.iterdir()] == ["settings-repeat.json"]


def test_the_machine_is_the_one_that_makes_the_settings(call, monkeypatch):
    """판정의 것과 다른 기계에서도 만든다. 그 기계의 것을 적는다."""
    other = {"libraries": {**LIBRARIES, "torch": "2.9.2"}, "gpu": "Another GPU"}
    monkeypatch.setattr(stages, "_machine", lambda: other)
    found = call.made(call.results(), ol1_measured="yes")
    before = json.loads(call.settings.read_bytes())
    assert (before["libraries"], before["gpu"]) == (LIBRARIES, GPU)
    assert (found["libraries"], found["gpu"]) == (other["libraries"], "Another GPU")
    assert found["repeat"]["ol1_measured"] == {"note": "사람이 준 값", "value": True}


def test_the_same_input_gives_the_same_bytes(call, tmp_path):
    """결과 파일을 준 순서도 상관없다."""
    parts = [
        call.results({c: one for c, one in SOME.items() if c.base == base}, name=f"{base}.json")
        for base in BASES
    ]
    outs = [tmp_path / name for name in ("first", "second", "third")]
    for out, given in zip(outs, (parts, parts, parts[::-1]), strict=True):
        found = call.made(*given, out=out)
        assert found["repeat"]["cells"] == SOME_CELLS
        assert len(found["repeat"]["judgement_results_sha256"]) == 2
    assert len({(out / "settings-repeat.json").read_bytes() for out in outs}) == 1
    call.capsys.readouterr()
    assert command.main(call.argv(*parts, out=outs[0])) == 2  # 있는 파일을 덮지 않는다
    assert "FileExistsError" in call.capsys.readouterr().err


def test_the_sha256_is_printed(call):
    call.made(call.results())
    digest = hashlib.sha256((call.out / "settings-repeat.json").read_bytes()).hexdigest()
    assert json.loads(call.capsys.readouterr().out) == {"settings_sha256": digest}


# --- 되풀이할 칸 -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "s135, s360, cells",
    [
        ((SUCCESS, REFUTED, SUCCESS), (REFUTED,) * 3, [("s135", 1), ("s135", 10)]),
        ((REFUTED,) * 3, (REFUTED, REFUTED, SUCCESS), [("s360", 10)]),
        # 중간과 판정 불가는 되풀이하지 않고, 기다리지도 않는다.
        ((11, SUCCESS, 2), (7, 11, REFUTED), [("s135", 3)]),
    ],
)
def test_every_success_of_the_stage_is_repeated(s135, s360, cells, call):
    found = call.made(call.results(first_stage(s135, s360)))
    assert found["repeat"]["cells"] == [one_cell(base, k) for base, k in cells]


def with_cell(cell: Cell, one: dict) -> dict:
    """성공이 둘이고 `cell`의 결과만 바꾼 단계 1."""
    return {**SOME, cell: one}


LAST = Cell("s360", 10)
WAITING = {
    "not run": (with_cell(LAST, NOT_RUN), "NOT RUN"),
    "no result": ({c: one for c, one in SOME.items() if c != LAST}, "NOT RUN"),
    "invalid": (with_cell(LAST, result(INVALID)), "INVALID"),
    "no perplexity": (with_cell(LAST, result(NO_PPL)), "판정 불가(원능력 측정 없음)"),
}


@pytest.mark.parametrize("name", WAITING)
def test_nothing_is_made_while_a_cell_of_the_stage_is_open(name, call):
    """한 단계의 예비 성공은 그 단계의 판정이 모두 나온 뒤에 한 번에 되풀이한다."""
    given, state = WAITING[name]
    error = call.refused(call.results(given))
    assert "단계 1에 「되풀이한다」인 칸이 없다" in error
    cell = "단계 1, 135M, 전 층 r8, 학습 없는 쓰기, 증강 없음, k = 3"
    waited = f"단계 1, 360M, 전 층 r8, 학습 없는 쓰기, 증강 없음, k = 10 {state}"
    assert f"{cell}: 기다림(단계 1의 예비 성공을 한 번에 되풀이한다: {waited})" in error


def test_nothing_is_made_without_a_success(call):
    error = call.refused(call.results(first_stage()))
    assert "단계 1에 「되풀이한다」인 칸이 없다" in error
    assert error.count("끝남(반증)") == 6


def test_the_reason_of_a_stopped_plan_is_given_as_it_is(call, tmp_path):
    spoiled = copy.deepcopy(SOME)
    spoiled[Cell("s135", 3)]["flags"] = [{"name": "발산", "of": None}]
    path = call.results(spoiled)
    error = call.refused(path)
    (tmp_path / "again").mkdir()
    code, shown, _ = next_of(tmp_path / "again", call.capsys, [path.read_bytes()])
    assert code == 1 and "판정이 성공인데 「발산」 표시가 있다" in shown["stop"]
    assert error == f"error: Refused: {shown['stop']}"


@pytest.mark.parametrize("apart", [False, True], ids=["in the same file", "in another file"])
def test_a_file_with_a_repeat_makes_no_settings(apart, call):
    """INVALID인 되풀이 칸은 같은 설정으로 다시 돈다. 설정을 다시 만들지 않는다."""
    again = {Cell("s135", 3): result(INVALID)}
    given = [call.results(repeats=again)]
    if apart:
        given = [call.results(), call.results({}, again, name="repeat.json")]
    assert "되풀이의 결과(repeats)가 이미 있다" in call.refused(*given)
    assert json.loads(call.results().read_bytes())["repeats"] == []  # 빈 목록은 받는다
    call.made(call.results())


RECORD = {"stage": 1, "judgement_results_sha256": ["6" * 64]}


@pytest.mark.parametrize("apart", [False, True], ids=["in the same file", "in another file"])
@pytest.mark.parametrize("record", [RECORD, None])
def test_a_file_with_the_record_of_a_repeat_makes_no_settings(record, apart, call):
    """repeats가 비어 있어도 되풀이의 결과 파일이다."""
    if apart:
        path = call.results({}, name="repeat.json", repeat_run=record)
        given = [call.results(), path]
    else:
        given = [path := call.results(repeat_run=record)]
    assert json.loads(path.read_bytes())["repeats"] == []
    short = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
    assert (
        "판정 결과 파일에 되풀이의 결과(repeats)가 이미 있다: repeat_run만 적힌 결과 파일 "
        f"{short}"
    ) in call.refused(*given)


def test_one_cell_in_two_files_is_refused(call):
    error = call.refused(call.results(), call.results(name="other.json"))
    assert "한 칸의 결과가 둘이다" in error


# --- 만들지 않는 것 ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name, what",
    [
        ("runner/plan.py", "코드 경로의 내용 hash"),
        ("criteria.md", "criteria.md"),
        ("toy_world_spec.md", "toy_world_spec.md"),
    ],
)
def test_a_code_or_a_document_that_changed_is_refused(name, what, call):
    """작업 트리는 깨끗하다. 판정 뒤의 다른 커밋이 고쳤다."""
    root = call.copy()
    with open(root / "experiments/p1/spk1" / name, "a", encoding="utf-8") as handle:
        handle.write("# a change\n")
    commit(root)
    error = call.refused(call.results())
    assert error == f"error: Refused: {what}이(가) 설정에 등록한 것과 다르다"


def _other(*path, value="9" * 64):
    def change(record: dict) -> None:
        for key in path[:-1]:
            record = record[key]
        record[path[-1]] = value

    return change


OTHER_SETTINGS = {
    "the word list": (_other("word_lists", "words.txt"), "낱말 목록"),
    "the chat template": (_other("bases", "s360", "chat_template_sha256"), "s360의 chat template"),
}


@pytest.mark.parametrize("name", OTHER_SETTINGS)
def test_judgement_settings_with_another_value_than_now_are_refused(name, call, judged):
    """설정과 보정 결과는 커밋돼 있고 서로 맞는다."""
    change, what = OTHER_SETTINGS[name]
    record = copy.deepcopy(judged.record)
    change(record)
    judged.write(call.copy(), record)
    error = call.refused(call.results())
    assert error == f"error: Refused: {what}이(가) 설정에 등록한 것과 다르다"


def test_another_general_text_is_refused(call, tmp_path):
    text = save_windows(tmp_path / "text.jsonl", windows(words=401))
    error = call.refused(call.results(), general_text=text)
    assert error == "error: Refused: 일반 글이(가) 설정에 등록한 것과 다르다"


@pytest.mark.parametrize("base", BASES)
def test_another_file_of_a_model_folder_is_refused(base, call, judged, tmp_path):
    """되풀이할 칸이 없는 기반이라도 그렇다."""
    folder = tmp_path / "model"
    shutil.copytree(judged.folders[base], folder)
    (folder / "model.safetensors").write_bytes(b"other weights")
    given = call.results(first_stage((REFUTED,) * 3, (REFUTED, SUCCESS, REFUTED)))
    error = call.refused(given, folders={**judged.folders, base: folder})
    assert f"{base}의 가중치와 tokenizer 파일이(가) 설정에 등록한 것과 다르다" in error
    assert f"등록한 기반 파일과 다르다: {base}의 model.safetensors(sha256이 다르다)" in error


def test_the_folder_of_every_base_is_needed(call, judged):
    error = call.refused(call.results(), folders={"s135": judged.folders["s135"]})
    assert "--base-dir is missing for ['s360']" in error


def test_a_result_of_other_settings_is_refused(call):
    path = call.results(settings_sha256="4" * 64)
    error = call.refused(path)
    assert error == f"error: Refused: {path}의 실행 설정 sha256이(가) 설정에 등록한 것과 다르다"


def test_a_result_of_a_rehearsal_is_refused(call):
    path = call.results(counts_as_evidence=False, mark="리허설(근거 아님)")
    assert call.refused(path) == f"error: Refused: {path}: 판정 설정과 리허설인지가 다르다"


def test_a_file_that_is_no_result_is_named(call, tmp_path):
    path = save(tmp_path / "other.json", {"format": "spk1-states-1"})
    assert f"{path}: not a file of the format spk1-result-1" in call.refused(path)


def test_settings_of_another_phase_are_refused(call, judged, tmp_path):
    before = save(tmp_path / "calibration-settings.json", calibration(judged.record))
    assert "judgement phase" in call.refused(call.results(), settings=before)
    path = call.results()
    call.made(path)
    again = call.out / "settings-repeat.json"
    assert command.main(call.argv(path, settings=again, out=tmp_path / "again")) == 2
    assert "judgement phase" in call.capsys.readouterr().err and not (tmp_path / "again").exists()


def test_another_calibration_is_refused(call):
    found = json.loads(call.calibration.read_bytes()) | {"code_sha256": "9" * 64}
    other = save(call.copy() / SETTINGS / "other.json", found)
    commit(call.root)
    error = call.refused(call.results(), calibration=other)
    assert error == "error: Refused: the calibration file is not the one in the settings"


def test_a_calibration_that_does_not_fit_the_settings_is_refused(call):
    """sha256은 설정에 적힌 것이다. 거기서 다시 셈한 η가 설정의 η와 다르다."""
    root = call.copy()
    record = json.loads(call.settings.read_bytes())
    record["eta"]["s135"]["3"] = "3"
    save(call.settings, record)
    commit(root)
    assert "s135: the calibration gives" in call.refused(call.results())


@pytest.mark.parametrize("name", ["settings", "calibration"])
def test_a_file_that_is_not_the_committed_one_is_refused(name, call, tmp_path):
    outside = shutil.copy(getattr(call, name), tmp_path / f"{name}.json")
    error = call.refused(call.results(), **{name: outside})
    assert error == f"error: Refused: {name}.json is outside the code folder"


@pytest.mark.parametrize("left", [(), REPEATED[:2]], ids=["no world", "two worlds"])
def test_every_world_of_the_repeat_is_needed(left, call, judged, tmp_path):
    worlds = tmp_path / "worlds"
    worlds.mkdir()
    for name in left:
        shutil.copytree(judged.worlds / name, worlds / name)
    assert "FileNotFoundError" in call.refused(call.results(), worlds_dir=worlds)
    assert "FileNotFoundError" in call.refused(call.results(), worlds_dir=tmp_path / "nowhere")


@pytest.mark.parametrize(
    "more", [("--k", 3), ("--bases", "s135"), ("--aux-batch", 1)], ids=lambda more: more[0]
)
def test_no_cell_or_value_is_chosen_by_an_argument(more, call):
    error = call.refused(call.results(), more=more)
    assert error == f"error: Refused: the repeat settings do not take {more[0]}"


def test_the_worlds_are_not_chosen_outside_a_rehearsal(call):
    assert "worlds: all of" in call.refused(call.results(), more=("--world-seeds", 2003))
    error = call.refused(call.results(), more=("--world-seeds", 2000))
    assert "is not a world of the repeat phase" in error


def test_only_a_rehearsal_repeats_without_a_success(call):
    """성공이 있는 결과라도 그 인자를 받지 않는다."""
    error = call.refused(call.results(), more=["--repeat-without-success"])
    assert error == "error: Refused: --repeat-without-success is only for a --rehearsal"


@pytest.mark.parametrize("stage", [2, 3, 4])
def test_the_repeat_of_a_later_stage_is_a_later_round(stage, call):
    assert "뒤 라운드" in call.refused(call.results(), stage=stage)


@pytest.mark.parametrize("name", ["--settings", "--calibration", "--stage", "--ol1-measured"])
def test_what_the_repeat_needs_is_named(name, call):
    error = call.refused(call.results(), without=(name,))
    assert error == f"error: Refused: the repeat settings need {name}"
    assert "need --results" in call.refused()


@pytest.mark.parametrize("phase", ["calibration", "judgement"])
@pytest.mark.parametrize(
    "more",
    [("--results", "x"), ("--stage", 1), ("--ol1-measured", "no"), ("--repeat-without-success",)],
    ids=lambda more: more[0],
)
def test_the_other_phases_do_not_take_the_arguments_of_the_repeat(more, phase, call):
    argv = ["settings", "--phase", phase, "--worlds-dir", str(call.judged.worlds),
            "--general-text", str(call.judged.text), "--out", str(call.out)]  # fmt: skip
    assert command.main([*argv, *map(str, more)]) == 2
    assert f"the {phase} settings do not take {more[0]}" in call.capsys.readouterr().err
    assert not call.out.exists()


def test_every_reason_is_given_at_once(call, judged, tmp_path):
    path = call.results(first_stage(), settings_sha256="4" * 64)
    text = save_windows(tmp_path / "text.jsonl", windows(words=401))
    folder = tmp_path / "model"
    shutil.copytree(judged.folders["s360"], folder)
    (folder / "config.json").write_bytes(b"{}")
    folders = {**judged.folders, "s360": folder}
    error = call.refused(path, general_text=text, folders=folders)
    for why in ("일반 글이(가)", "s360의 가중치", "실행 설정 sha256이(가)", "인 칸이 없다"):
        assert why in error


# --- 다른 단계의 명령 --------------------------------------------------------------------------


def test_the_commands_of_the_other_phases_refuse_the_settings_of_a_repeat(call, judged, tmp_path):
    call.made(call.results())
    path = call.out / "settings-repeat.json"
    given = ["--settings", str(path), "--worlds-dir", str(judged.worlds),
             "--general-text", str(judged.text)]  # fmt: skip
    bases = [f"--base-dir={base}={folder}" for base, folder in judged.folders.items()]
    run, out = tmp_path / "run", tmp_path / "out"
    run.mkdir()
    for main, name, more in (
        (command.main, "judge", [*bases, "--calibration", str(call.calibration)]),
        (command.main, "calibrate", bases),
        (judge_command.main, "eta", [str(run)]),
    ):
        call.capsys.readouterr()
        assert main([name, *given, "--out", str(out), *more]) == 2
        shown, error = call.capsys.readouterr()
        assert shown == "" and "phase" in error and not out.exists()


# --- 리허설 --------------------------------------------------------------------------------


class Rehearsal:
    """소형 모델의 리허설 판정 설정(기반의 자리 하나, k 셋)과 되풀이 세계 하나."""

    def __init__(self, root: Path) -> None:
        self.place = Place(root)
        write_worlds(self.place.worlds, REPEATED[:1])
        self.settings = self.place.settings("settings", k=[1, 3, 10])

    def argv(self, out: Path, result: Path, *more) -> list[str]:
        return self.place.argv(
            "settings", out, "--phase", "repeat", "--settings", self.settings,
            "--calibration", self.settings.parent / "calibration.json", "--results", result,
            "--stage", 1, "--ol1-measured", "no", "--world-seeds", 2003, *more,
        )  # fmt: skip


@pytest.fixture(scope="module")
def rehearsal(tmp_path_factory) -> Rehearsal:
    return Rehearsal(tmp_path_factory.mktemp("rehearsal"))


FIRST, SECOND, THIRD = (Cell("s135", k) for k in (1, 3, 10))
OTHER_STOPPED = {Cell("s360", k): STOPPED for k in (1, 3, 10)}
WITHOUT = "--repeat-without-success"


def rehearsed(rehearsal: Rehearsal, folder: Path, given: dict, repeats=None) -> Path:
    payload = file_of(given, repeats, rehearsal=True)
    return written(folder, "result.json", payload, rehearsal.settings)


def test_a_rehearsal_repeats_every_cell_that_was_judged_from_a_world(rehearsal, tmp_path, capsys):
    """돌리지 않은 칸과 보정 단계에서 걸린 칸은 들지 않는다. INVALID인 칸은 든다."""
    given = {FIRST: result(REFUTED), SECOND: result(INVALID), THIRD: NOT_RUN, **OTHER_STOPPED}
    path = rehearsed(rehearsal, tmp_path, given)
    assert command.main(rehearsal.argv(tmp_path / "made", path, WITHOUT)) == 0
    found = json.loads((tmp_path / "made/settings-repeat.json").read_bytes())
    before = json.loads(rehearsal.settings.read_bytes())
    assert found["rehearsal"] is True and list(found["worlds"]) == [REPEATED[0]]
    assert found["repeat"]["cells"] == [one_cell("s135", 1), one_cell("s135", 3)]
    assert found["repeat"]["without_success"] == {"note": NOT_A_SUCCESS, "value": True}
    for name in ("bases", "eta", "k", "generation", "code_sha256", "general_text"):
        assert found[name] == before[name]
    capsys.readouterr()  # 계획은 그 설정에 있는 세계만 센다
    assert command.main(["plan", "--settings", str(tmp_path / "made/settings-repeat.json")]) == 0
    assert json.loads(capsys.readouterr().out)["repeat"]["shards"] == [
        "spk1_s135_empty_general-text",
        "spk1_s135_toy1-main-2003_control",
        "spk1_s135_toy1-main-2003_write_k1",
        "spk1_s135_toy1-main-2003_write_k3",
    ]


def test_a_rehearsal_without_the_argument_follows_the_plan(rehearsal, tmp_path, capsys):
    given = {FIRST: result(REFUTED), SECOND: result(SUCCESS), THIRD: result(REFUTED)}
    path = rehearsed(rehearsal, tmp_path, {**given, **OTHER_STOPPED})
    assert command.main(rehearsal.argv(tmp_path / "made", path)) == 0
    found = json.loads((tmp_path / "made/settings-repeat.json").read_bytes())
    assert found["repeat"]["cells"] == [one_cell("s135", 3)]
    assert found["repeat"]["without_success"] == {"note": None, "value": False}
    given[SECOND] = result(REFUTED)
    path = rehearsed(rehearsal, tmp_path, {**given, **OTHER_STOPPED})
    assert command.main(rehearsal.argv(tmp_path / "none", path)) == 2
    assert "「되풀이한다」인 칸이 없다" in capsys.readouterr().err and not (tmp_path / "none").exists()


def test_a_rehearsal_makes_no_settings_from_a_repeat(rehearsal, tmp_path, capsys):
    given = {FIRST: result(REFUTED), SECOND: result(SUCCESS), THIRD: result(REFUTED)}
    path = rehearsed(rehearsal, tmp_path, given, {SECOND: result(REFUTED)})
    assert command.main(rehearsal.argv(tmp_path / "made", path, WITHOUT)) == 2
    assert "되풀이의 결과(repeats)가 이미 있다" in capsys.readouterr().err
    path = rehearsed(rehearsal, tmp_path, {FIRST: NOT_RUN, **OTHER_STOPPED})
    assert command.main(rehearsal.argv(tmp_path / "made", path, WITHOUT)) == 2
    assert "세계를 돌려 낸 판정인 칸이 없다" in capsys.readouterr().err
    assert not (tmp_path / "made").exists()


def test_a_rehearsal_does_not_take_another_kind_of_result(rehearsal, tmp_path, capsys):
    path = written(tmp_path, "result.json", file_of({SECOND: result(SUCCESS)}), rehearsal.settings)
    assert command.main(rehearsal.argv(tmp_path / "made", path, WITHOUT)) == 2
    assert "판정 설정과 리허설인지가 다르다" in capsys.readouterr().err


def test_other_books_than_those_of_the_settings_are_refused(rehearsal, tmp_path, capsys):
    """글의 sha256은 같고 설정에 적힌 출처만 다르다."""
    record = json.loads(rehearsal.settings.read_bytes())
    record["general_text"]["sources"][0]["title"] = "Another book"
    other = Rehearsal.__new__(Rehearsal)
    other.place, other.settings = rehearsal.place, save(tmp_path / "settings.json", record)
    shutil.copy(rehearsal.settings.parent / "calibration.json", tmp_path)
    path = rehearsed(other, tmp_path, {FIRST: result(REFUTED)})
    assert command.main(other.argv(tmp_path / "made", path, WITHOUT)) == 2
    error = capsys.readouterr().err.strip()
    assert error == "error: Refused: 일반 글의 출처이(가) 설정에 등록한 것과 다르다"


# --- 함수 ----------------------------------------------------------------------------------


def test_the_cells_come_in_the_order_of_the_base_and_k():
    parts = [file_of({cell: one}) for cell, one in SOME.items()]
    for given in (parts, parts[::-1]):
        found = judged_stages.cells_to_repeat(given, 1, measured=False)
        assert found == [Cell("s135", 3), Cell("s360", 1)]
        every = judged_stages.cells_to_repeat(given, 1, measured=False, without_success=True)
        assert every == [Cell(base, k) for base in BASES for k in (1, 3, 10)]


@pytest.mark.parametrize("method", ["ol1-first", "ol1-second"])
def test_the_cells_of_a_later_stage_have_the_method_that_ran(method, tmp_path, capsys):
    """단계 3의 성공 둘. 받은 이름 그대로 만든 되풀이를 모으는 명령이 받는다."""
    chosen, plain = later(1, method=method), later(3, "s360")
    third = {later(k, base): result(REFUTED) for base in BASES for k in (1, 3, 10)}
    third |= {later(k, base, method=method): result(REFUTED) for base in BASES for k in (1, 3)}
    second = second_stage()
    second[Cell("s135", 1, write_method=method)] = result(REFUTED, rho=Fraction(1, 5))
    results = {**first_stage(), **second, **third}
    results |= {chosen: result(SUCCESS), plain: result(SUCCESS)}
    judged = files_of(results)
    found = judged_stages.cells_to_repeat(judged, 3, measured=True)
    assert [vars(cell) for cell in found] == [
        {"base": "s360", "k": 3, "site": "down-all-r8", "augmentation": "b",
         "write_method": "untrained"},
        {"base": "s135", "k": 1, "site": "down-all-r8", "augmentation": "b",
         "write_method": method},
    ]  # fmt: skip
    every = judged_stages.cells_to_repeat(judged, 3, measured=True, without_success=True)
    assert len(every) == 10 and set(every) == set(third)
    again = repeat_file({cell: result(SUCCESS) for cell in found}, judged)
    given = ("--base", "s135", "--ol1-measured", "yes")
    code, shown, _ = next_of(tmp_path, capsys, [*judged, again], *given)
    assert code == 0 and shown["whole"]["repeats"]["3"] == {"repeated": 2, "succeeded": 2}


def test_the_measurement_that_was_given_goes_to_the_plan():
    """관문을 통과한 기반이 없는데 측정이 있다는 것은 모순이다."""
    payload = file_of({Cell(base, k): STOPPED for base in BASES for k in (1, 3, 10)})
    with pytest.raises(judged_stages.Unwritten, match="OL-1의 측정이 있다"):
        judged_stages.cells_to_repeat([payload], 1, measured=True)
    with pytest.raises(judged_stages.Unwritten, match="인 칸이 없다"):
        judged_stages.cells_to_repeat([payload], 1, measured=False)

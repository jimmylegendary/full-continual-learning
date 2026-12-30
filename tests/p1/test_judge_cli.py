"""명령줄 `python -m experiments.p1.spk1.judge score|judge|eta`. 실제 세계와 실제 shard 폴더로 돈다.

모델은 없다. 답은 손으로 정한 맞힌 수에서 나온다. 여기서 나온 판정은 판정 코드의 시험이고 SPK-1의
결과가 아니다.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from experiments.p1.spk1.common import codehash, ids, rows, shard
from experiments.p1.spk1.judge import __main__ as command
from experiments.p1.spk1.judge import runs as run_folders
from experiments.p1.spk1.judge import settings, stages
from experiments.p1.spk1.judge.cell import Cell
from experiments.p1.spk1.toy_world import files
from tests.p1.test_judge_common import text_rows
from tests.p1.test_judge_files import (
    CAL,
    FACTS,
    GOOD,
    MAIN,
    Maker,
    main_questions,
    make_settings,
    register_invented,
    save,
    sha,
    write_worlds,
)
from tests.p1.test_judge_settings import (
    ANOTHER,
    ONE_STOPPED,
    REFUSED,
    SHAPELESS,
    _calibrated,
    calibration_file,
    one_stopped,
    stopped,
    written,
)
from tests.p1.test_world_common import world as real_world

STEPS = (1, 3, 10)
BASES = ("s135", "s360")
LOW = (4, 32, 8, 4)  # ρ_판정 = 0
ORIGINAL_BASES = ids.BASES  # 바꿔치기하지 않은 등록 값
SHUNNED = ("유의", "schema가 형성", "HOPE를 재현", "지속학습이 된다")  # criteria.md 7절


@pytest.fixture(autouse=True)
def fixed_facts(monkeypatch):
    monkeypatch.setattr(shard, "_facts", lambda: FACTS)
    register_invented(monkeypatch)


class Stage:
    """판정 세계 셋, 두 기반, k 셋의 shard. (기반, k)마다 성공하는 폴더와 반증되는 폴더가 있다."""

    def __init__(self, root: Path):
        self.root = root
        self.worlds = write_worlds(root / "worlds", MAIN)
        self.text = root / "general_text.jsonl"
        self.text.write_text("a general text\n")
        bases = {base: _calibrated(dict.fromkeys(STEPS, "0.1")) for base in BASES}
        self.calibration = save(
            root / "calibration.json",
            calibration_file(make_settings(self.worlds, self.text), bases),
        )
        self.folders = {base: root / "models" / base for base in BASES}
        for base, folder in self.folders.items():
            folder.mkdir(parents=True)
            (folder / "model.safetensors").write_text(f"{base} weights")
            (folder / "tokenizer.json").write_text("tokenizer")
        self.settings = self.save("settings.json")
        maker = Maker(self.settings)
        self.controls = {base: root / "runs" / f"control-{base}" for base in BASES}
        for base in BASES:
            maker.shard(self.controls[base], base, None)
            for name in MAIN:
                maker.shard(self.controls[base], base, name)
            for k in STEPS:
                for kind, counts in (("good", GOOD), ("low", LOW)):
                    for name in MAIN:
                        maker.shard(self.run(kind, base, k), base, name, k=k, counts=counts)

    def save(self, name: str, **changes) -> Path:
        digest = hashlib.sha256(self.calibration.read_bytes()).hexdigest()
        record = make_settings(self.worlds, self.text, calibration_sha256=digest, **changes)
        return save(self.root / name, record)

    def run(self, kind: str, base: str, k: int) -> Path:
        return self.root / "runs" / f"{kind}-{base}-k{k}"

    def runs(self, **kinds: str) -> list[Path]:
        """기반 -> k마다의 종류(「good good low」). 대조 shard의 폴더도 넣는다."""
        found = []
        for base, given in kinds.items():
            found.append(self.controls[base])
            found += [self.run(kind, base, k) for kind, k in zip(given.split(), STEPS)]
        return found

    def judge(self, out: Path, runs, *extra, **given) -> tuple[dict, str]:
        """명령줄로 판정한다. (result.json, tables.md)."""
        code = command.main(self.argv(out, runs, *extra, **given))
        assert code == 0
        return json.loads((out / "result.json").read_bytes()), (out / "tables.md").read_text()

    def argv(self, out: Path, runs, *extra, weights=None, calibration=True) -> list[str]:
        """`weights`는 기반 -> 모델 폴더. 주지 않으면 설정의 두 기반을 모두 준다.

        `calibration`이 거짓이면 `--calibration`을 뺀다.
        """
        given = self.folders if weights is None else weights
        if calibration:
            extra = (f"--calibration={self.calibration}", *extra)
        return [
            "judge", "--settings", str(self.settings), "--worlds-dir", str(self.worlds),
            "--general-text", str(self.text), "--out", str(out),
            *(f"--weights={base}={folder}" for base, folder in given.items()),
            *map(str, extra), *map(str, runs),
        ]  # fmt: skip


@pytest.fixture(scope="module")
def stage(tmp_path_factory) -> Stage:
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(shard, "_facts", lambda: FACTS)
        register_invented(patch)
        return Stage(tmp_path_factory.mktemp("stage"))


def table(text: str, name: str) -> list[list[str]]:
    """tables.md의 표 하나의 행(머리와 구분 줄은 뺀다)."""
    lines = text.split(f"**표 {name}. ")[1].splitlines()
    start = next(n for n, line in enumerate(lines) if line.startswith("|"))
    rows = []
    for line in lines[start:]:
        if not line.startswith("|"):
            break
        rows.append([cell.strip() for cell in line[1:-1].split("|")])
    return rows[2:]


# --- judge -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kind, judgement, order", [("good", "예비 성공", 10), ("low", "예비 반증", 8)]
)
def test_six_equal_cells_do_not_decide_the_whole(kind, judgement, order, stage, tmp_path):
    runs = stage.runs(s135=" ".join([kind] * 3), s360=" ".join([kind] * 3))
    record, text = stage.judge(tmp_path / "out", runs)
    assert [(c["cell"]["base"], c["cell"]["k"]) for c in record["cells"]] == [
        (base, k) for base in BASES for k in STEPS
    ]
    for cell in record["cells"]:
        assert (cell["judgement"], cell["order"], cell["pairs"]) == (judgement, order, 60)
        assert cell["problems"] == [] and cell["eta"] == "0.1"
        k = cell["cell"]["k"]
        assert sorted(cell["run_ids"]) == sorted(
            [f"spk1_{cell['cell']['base']}_{name}_write_k{k}" for name in MAIN]
            + [f"spk1_{cell['cell']['base']}_{name}_control" for name in MAIN]
            + [f"spk1_{cell['cell']['base']}_empty_general-text"]
        )
    whole = {"result": "NOT RUN", "why": "첫 부분만으로 채우지 않는다"}
    assert record["whole"] == whole
    assert {base: group["result"] for base, group in record["groups"].items()} == dict.fromkeys(
        BASES, judgement
    )
    smallest = "(가장 작은 k = 1)" if kind == "good" else ""
    assert [row[:2] for row in table(text, "E")] == [
        ["135M 첫 부분", judgement + smallest],
        ["360M 첫 부분", judgement + smallest],
        ["SPK-1 전체", "NOT RUN"],
    ]
    assert [row[-3] for row in table(text, "A")] == [judgement] * 6
    assert not [word for word in SHUNNED if word in text + json.dumps(record, ensure_ascii=False)]


def test_the_shape_of_a_judgement_has_nothing_of_a_repeat(stage, tmp_path):
    """key와 표의 제목을 글자로 적었다. 되풀이의 결과에만 더 적는 것이 여기 없다."""
    record, text = stage.judge(tmp_path / "out", stage.runs(s135="good"))
    assert set(record) == {
        "format", "counts_as_evidence", "mark", "settings_sha256", "documents", "code_sha256",
        "calibration_sha256", "compared_calibration_sha256", "auxiliary_batch",
        "auxiliary_equivalence", "problems", "weights_compared", "cells", "groups", "whole",
        "repeats", "unfinished", "runs",
    }  # fmt: skip
    assert record["repeats"] == [] and len(record["cells"]) == 6
    assert [line for line in text.splitlines() if line.startswith("**표 ")] == [
        "**표 A. 주 판정(조각 직후, 다른 표면)**",
        "**표 B. 세계별 값**",
        "**표 C. 진단과 보조 판독**",
        "**표 D. 되풀이(단계 1의 되풀이 세계 2003 ~ 2005. 조각 직후, 다른 표면)**",
        "**표 E. 묶은 결과**",
    ]
    assert "되풀이의 결과 파일" not in text and "진단 실행" not in text


def test_the_result_file_gives_the_plan_of_the_cells_in_memory(stage, tmp_path, capsys):
    """실제 모양의 결과: 칸마다의 식별 값과, 파일에서 되읽어 낸 다음 일이 메모리의 것과 같은가."""
    folders = stage.runs(s135="good low low", s360="low low low")
    stage.judge(tmp_path / "out", folders)
    chosen = settings.load(stage.settings)
    loaded = run_folders.load_worlds(chosen.record["worlds"], stage.worlds)
    outcomes = run_folders.judge(chosen, loaded, run_folders.collect(folders))
    memory = {outcome.cell: outcome.result for outcome in outcomes}
    first = Cell("s135", 1)
    write = dict(chosen.record["write_settings"])
    write.pop("eta", None)
    assert memory[first]["identity"] == {
        "eta": "0.1",
        "code_sha256": chosen.record["code_sha256"],
        "documents": chosen.record["documents"],
        "general_text_sha256": sha("a general text\n"),
        "base_revision": ids.BASES["s135"].revision,
        "base_files": chosen.record["bases"]["s135"]["files"],
        "write_settings": write,
        "calibration_sha256": hashlib.sha256(stage.calibration.read_bytes()).hexdigest(),
    }
    assert memory[first]["environment"] == {
        "settings_sha256": chosen.sha256, "libraries": chosen.record["libraries"],
        "gpu": chosen.record["gpu"], "auxiliary_batch": 1,
    }  # fmt: skip
    path = tmp_path / "out/result.json"
    read = stages.read_files([path.read_bytes()])
    assert list(read.results) == list(memory) and not read.repeats and not read.rehearsal
    for cell, result in memory.items():
        for name in "judgement flags orders estimates intervals by_world identity".split():
            assert read.results[cell][name] == result[name], (cell, name)
    plan = stages.plan(dict.fromkeys(BASES, []), memory, {}, measured=False)
    assert stages.plan_files(read, measured=False) == (plan, [])
    assert plan.stop is None and plan.steps[first].action == "되풀이한다"
    # 판정 세계의 결과를 그대로 되풀이로 쓰지 못한다.
    again = stages.plan(dict.fromkeys(BASES, []), memory, {first: memory[first]}, measured=False)
    assert "결과가 쓴 세계가" in again.stop
    capsys.readouterr()
    given = ["--results", str(path), "--base", "s135", "--ol1-measured", "no"]
    assert stages.main(given) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["whole"]["text"] == "판정 불가, 진행 중" and shown["counts_as_evidence"] is True
    assert shown["hand_over"]["result"] == "등록한 단계가 끝나지 않음"


def test_the_numbers_of_the_tables(stage, tmp_path):
    record, text = stage.judge(tmp_path / "out", stage.runs(s135="good low good"))
    first, second, *_, unrun = table(text, "A")
    # 쌍마다 (4, 32, 24, 4)/40. ρ = 5/7, ρ_이름 = (24 - 8)/(32 - 8) = 2/3
    assert first[:9] == ["135M", "1", "0.1", "60", "0.100", "0.800", "0.100", "", "0.600"]
    assert first[9:12] == ["0.200", "0.700 [0.700, 0.700]", "0.600 [0.600, 0.600]"]
    assert first[12:16] == ["0.714", "0.714", "0.667", "0.667 [0.667, 0.667]"]
    assert first[16:22] == [
        "+0.000% (+0.000%)", "1.000 [1.000, 1.000]", "0", "0", "NOT RUN", "10",
    ]  # fmt: skip
    assert first[22:24] == ["예비 성공", "NMM 0, 자기 수정 0, Sleep 0, CMS 2"]
    assert second[23] == "NMM 0, 자기 수정 0, Sleep 0, CMS 1(반복 적용)"
    assert second[15] == "0.000 [0.000, 0.000]"
    assert unrun[:4] == ["360M", "10", "0.1", "NOT RUN"] and unrun[22] == "NOT RUN"
    assert set(unrun[3:23]) == {"NOT RUN"} and unrun[-1] == "없음"
    assert table(text, "B")[0][:5] == ["135M", "1", "0.667", "0.667", "0.667"]
    assert table(text, "B")[3][2:5] == ["NOT RUN"] * 3
    judged = record["cells"][0]["estimates"]["rho_judged"]
    assert (judged["numerator"], judged["denominator"]) == (2, 3)
    assert record["cells"][0]["accuracy"]["write"]["correct"] == 24 * 60
    # 재지 않은 것은 표 C에서 NOT RUN이고 첫 token 순위는 본 판정 질문의 값이다.
    diagnosis = table(text, "C")[0]
    assert diagnosis[2:5] == ["NOT RUN"] * 3 and diagnosis[7] == "NOT RUN / NOT RUN / NOT RUN"
    assert diagnosis[9] == "NOT RUN" and diagnosis[10].count("/") == 3
    assert table(text, "D") == [["NOT RUN"] * 25]
    for name in "ABC":
        for row in table(text, name):
            measured = any(c.isdigit() for c in "".join(row[3:-2]))
            assert not measured or row[-1].startswith("spk1_"), row


def test_the_three_steps_of_a_base_are_grouped_by_the_registered_rule(stage, tmp_path):
    runs = stage.runs(s135="low good good", s360="low low low")
    record, text = stage.judge(tmp_path / "out", runs)
    assert record["groups"]["s135"]["result"] == "예비 성공" and record["groups"]["s135"]["k"] == 3
    assert table(text, "E")[0][1:3] == [
        "예비 성공(가장 작은 k = 3)",
        "5.1절. k = 1: 예비 반증, k = 3: 예비 성공, k = 10: 예비 성공",
    ]
    assert table(text, "E")[1][1] == "예비 반증"
    assert table(text, "E")[2][:3] == ["SPK-1 전체", "NOT RUN", "첫 부분만으로 채우지 않는다"]


def test_an_invalid_or_undecided_cell_has_no_preliminary(stage, tmp_path):
    """한 shard의 기록이 다른 칸은 INVALID, 대조가 없는 기반은 판정 불가다."""
    broken = tmp_path / "broken"
    maker = Maker(stage.settings)
    for name in MAIN:
        passed = name != MAIN[1]
        maker.shard(broken, "s135", name, k=1, function=passed)
    runs = [broken, *stage.runs(s135="low low low")[2:], stage.controls["s135"]]
    runs += stage.runs(s360="good low low")[1:]  # s360의 대조 shard가 없다
    record, text = stage.judge(tmp_path / "out", runs)
    assert [cell["judgement"] for cell in record["cells"]] == [
        "INVALID", "예비 반증", "예비 반증", *["판정 불가(표본)"] * 3,
    ]  # fmt: skip
    assert [group["result"] for group in record["groups"].values()] == ["판정 불가"] * 2
    assert "함수 보존 점검이 실패했다" in text and record["whole"]["result"] == "NOT RUN"


def test_a_stopped_base_is_undecided_and_the_other_base_goes_on(
    stage, stopped, tmp_path, monkeypatch
):
    found = json.loads(stage.calibration.read_bytes())
    found["bases"]["s360"] = stopped
    path = save(tmp_path / "calibration.json", found)
    monkeypatch.setattr(stage, "calibration", path)
    eta = {"s135": dict.fromkeys(map(str, STEPS), "0.1"), "s360": "보정 단계에서 걸림"}
    monkeypatch.setattr(stage, "settings", stage.save("stopped.json", eta=eta))
    maker, runs = Maker(stage.settings), tmp_path / "runs"
    maker.shard(runs, "s135", None)
    for name in MAIN:
        maker.shard(runs, "s135", name)
        maker.shard(runs, "s135", name, k=1)
    record, text = stage.judge(tmp_path / "out", [runs])
    judgements = [cell["judgement"] for cell in record["cells"]]
    assert judgements == ["예비 성공", "NOT RUN", "NOT RUN"] + ["판정 불가(보정 단계)"] * 3
    assert record["groups"]["s360"]["result"] == "판정 불가"
    row = table(text, "A")[3]
    assert row[2] == "없음" and set(row[3:21]) == {"NOT RUN"}
    assert row[22] == "판정 불가(보정 단계); 걸린 조건: 바닥이 높다"
    with pytest.raises(settings.SettingsError):
        settings.require_base(settings.load(stage.settings).record, "s360")


def test_a_rehearsal_is_marked_and_is_no_evidence(tmp_path):
    folder = tmp_path / "sources"
    worlds = write_worlds(folder / "worlds", MAIN)
    text = folder / "general_text.jsonl"
    text.write_text("a general text\n")
    path = save(
        tmp_path / "settings.json",
        make_settings(worlds, text, rehearsal=True, bases=["s135"], k=[1]),
    )
    maker, runs = Maker(path), tmp_path / "runs"
    maker.shard(runs, "s135", None)
    for name in MAIN:
        maker.shard(runs, "s135", name)
        maker.shard(runs, "s135", name, k=1)
    assert json.loads(path.read_bytes())["bases"]["s135"]["model_id"] == ids.TINY_MODEL_ID
    code = command.main(
        ["judge", "--settings", str(path), "--worlds-dir", str(worlds), "--general-text", str(text),
         "--out", str(tmp_path / "out"), str(runs)]
    )  # fmt: skip
    record = json.loads((tmp_path / "out/result.json").read_bytes())
    shown = (tmp_path / "out/tables.md").read_text()
    assert code == 0 and record["counts_as_evidence"] is False
    assert record["mark"] == "리허설(근거 아님)"
    assert table(shown, "A")[0][22] == "예비 성공; 리허설(근거 아님)"
    assert table(shown, "E")[0][1] == (
        "예비 성공(가장 작은 k = 1); 재지 않은 k: 3, 10; 리허설(근거 아님)"
    )
    assert [row[1] for row in table(shown, "E")[1:]] == ["NOT RUN", "NOT RUN"]
    assert "**리허설(근거 아님).**" in shown
    assert record["weights_compared"] == {"s135": "shard의 기록"}
    # 보정 결과를 주지 않은 리허설은 돌지만, 대조하지 않았다고 적는다.
    assert record["compared_calibration_sha256"] == "보정 대조 없음"
    assert "- 견준 보정 결과 파일 sha256: `보정 대조 없음`" in shown


def test_a_rehearsal_compares_the_calibration_that_it_is_given(tmp_path, capsys):
    worlds = write_worlds(tmp_path / "worlds", MAIN)
    text = tmp_path / "general_text.jsonl"
    text.write_text("a general text\n")
    given = {"rehearsal": True, "bases": ["s135"], "k": [1]}
    bases = {"s135": _calibrated({1: "0.1"})}
    found = calibration_file(make_settings(worlds, text, **given), bases)

    def judge(name: str) -> int:
        """`found`의 지금 내용으로 판정한다."""
        payload = written(found)
        (tmp_path / f"{name}.json").write_bytes(payload)
        digest = hashlib.sha256(payload).hexdigest()
        record = make_settings(worlds, text, **given, calibration_sha256=digest)
        path = save(tmp_path / f"{name}-settings.json", record)
        Maker(path).shard(tmp_path / f"{name}-runs", "s135", None)
        return command.main(
            ["judge", "--settings", str(path), "--worlds-dir", str(worlds),
             "--general-text", str(text), "--calibration", str(tmp_path / f"{name}.json"),
             "--out", str(tmp_path / name), str(tmp_path / f"{name}-runs")]
        )  # fmt: skip

    assert judge("same") == 0
    record = json.loads((tmp_path / "same/result.json").read_bytes())
    digest = hashlib.sha256((tmp_path / "same.json").read_bytes()).hexdigest()
    assert record["compared_calibration_sha256"] == digest and record["mark"] is not None
    found["code_sha256"] = "9" * 64
    assert judge("other") == 2 and not (tmp_path / "other").exists()
    assert "보정 결과의 코드 경로의 내용 hash이(가)" in capsys.readouterr().err


def test_a_registered_run_is_not_judged_without_its_calibration(stage, tmp_path, capsys):
    out, runs = tmp_path / "out", stage.runs(s135="good")
    assert command.main(stage.argv(out, runs, calibration=False)) == 2
    assert "--calibration is missing: nothing is judged" in capsys.readouterr().err
    assert not out.exists()


def test_the_result_has_the_hash_of_the_calibration_that_was_read(stage, tmp_path, monkeypatch):
    """설정에 적힌 값을 옮긴 것이 아니라 읽은 bytes에서 낸 것이다."""
    record, text = stage.judge(tmp_path / "out", stage.runs(s135="good"))
    digest = hashlib.sha256(stage.calibration.read_bytes()).hexdigest()
    assert record["compared_calibration_sha256"] == digest == record["calibration_sha256"]
    assert f"- 견준 보정 결과 파일 sha256: `{digest}`" in text
    # 대조를 건너뛰게 만들면 두 값이 갈린다.
    other = tmp_path / "other.json"
    other.write_bytes(stage.calibration.read_bytes() + b"\n")
    monkeypatch.setattr(stage, "calibration", other)
    monkeypatch.setattr(settings, "calibration_problems", lambda *_: [])
    record, _ = stage.judge(tmp_path / "again", stage.runs(s135="good"))
    digest = hashlib.sha256(other.read_bytes()).hexdigest()
    assert record["compared_calibration_sha256"] == digest != record["calibration_sha256"]


def test_a_rehearsal_says_which_bases_had_their_weights_compared(tmp_path):
    """모든 기반의 모델 폴더를 요구하지 않는 것은 리허설뿐이다. 주지 않은 기반은 견주었다고 적지 않는다."""
    folder = tmp_path / "sources"
    worlds = write_worlds(folder / "worlds", MAIN)
    text = folder / "general_text.jsonl"
    text.write_text("a general text\n")
    path = save(tmp_path / "settings.json", make_settings(worlds, text, rehearsal=True, k=[1]))
    model = tmp_path / "model"
    model.mkdir()
    (model / "model.safetensors").write_text("s135 weights")
    (model / "tokenizer.json").write_text("tokenizer")
    Maker(path).shard(tmp_path / "runs", "s135", None)
    code = command.main(
        ["judge", "--settings", str(path), "--worlds-dir", str(worlds), "--general-text", str(text),
         "--weights", f"s135={model}", "--out", str(tmp_path / "out"), str(tmp_path / "runs")]
    )  # fmt: skip
    record = json.loads((tmp_path / "out/result.json").read_bytes())
    assert code == 0 and record["weights_compared"] == {
        "s135": "모델 폴더의 파일과 shard의 기록",
        "s360": "shard의 기록",
    }


def test_a_registered_run_has_no_rehearsal_mark(stage, tmp_path):
    record, text = stage.judge(tmp_path / "out", stage.runs(s135="good"))
    assert record["mark"] is None and record["counts_as_evidence"] is True
    assert "리허설" not in text


def test_the_weights_that_are_given_are_compared(stage, tmp_path):
    folder = tmp_path / "model"
    folder.mkdir()
    (folder / "model.safetensors").write_text("s135 weights")
    (folder / "tokenizer.json").write_text("tokenizer")
    runs = stage.runs(s135="good", s360="good")
    given = {**stage.folders, "s135": folder}
    record, _ = stage.judge(tmp_path / "same", runs, weights=given)
    assert record["cells"][0]["judgement"] == "예비 성공"
    assert record["weights_compared"] == dict.fromkeys(BASES, "모델 폴더의 파일과 shard의 기록")
    (folder / "model.safetensors").write_text("other weights")
    record, _ = stage.judge(tmp_path / "other", runs, weights=given)
    assert [record["cells"][n]["judgement"] for n in (0, 3)] == ["INVALID", "예비 성공"]


@pytest.mark.parametrize("given", [(), ("s135",), ("s360",)])
def test_a_registered_run_is_not_judged_without_the_weights_of_every_base(
    given, stage, tmp_path, capsys
):
    """돈 기반의 것만 주어도 판정하지 않는다."""
    out, runs = tmp_path / "out", stage.runs(s135="good")
    argv = stage.argv(out, runs, weights={base: stage.folders[base] for base in given})
    assert command.main(argv) == 2
    missing = [base for base in BASES if base not in given]
    error = capsys.readouterr().err
    assert f"--weights is missing for {missing}" in error and not out.exists()


def test_the_result_does_not_depend_on_the_order_of_the_run_folders(stage, tmp_path):
    runs = stage.runs(s135="good good good")
    stage.judge(tmp_path / "one", runs)
    stage.judge(tmp_path / "two", runs[::-1])
    for name in ("result.json", "tables.md"):
        assert (tmp_path / "one" / name).read_bytes() == (tmp_path / "two" / name).read_bytes()


def test_the_command_does_not_import_torch(stage, tmp_path):
    """새 프로세스에는 등록 값의 바꿔치기가 없어 거기서 다시 한다. 시험 모듈은 torch를 올릴 수 있어 쓰지 않는다."""
    invented = {base: dict(one.files) for base, one in ids.BASES.items()}
    program = (
        "import dataclasses, sys\n"
        "from experiments.p1.spk1.common import ids\n"
        "from experiments.p1.spk1.judge.__main__ import main\n"
        f"for base, files in {invented!r}.items():\n"
        "    ids.BASES[base] = dataclasses.replace(ids.BASES[base], files=files)\n"
        "code = main(sys.argv[1:])\n"
        "assert not {'torch', 'transformers'} & set(sys.modules)\n"
        "sys.exit(code)\n"
    )
    argv = stage.argv(tmp_path / "out", stage.runs(s135="good"))
    done = subprocess.run(
        [sys.executable, "-c", program, *argv], cwd=codehash.REPO_ROOT, capture_output=True,
        text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )  # fmt: skip
    assert (done.returncode, done.stderr) == (0, "")
    assert json.loads((tmp_path / "out/result.json").read_bytes())["cells"][0]["order"] == 10


# --- 쓰기를 시작하지 않은 칸 ------------------------------------------------------------------


def test_another_text_is_order_1_only_where_a_write_was_started(stage, tmp_path):
    """NOT RUN을 순서 1보다 먼저 본다. 어긋남은 결과의 problems에 언제나 적힌다."""
    text = tmp_path / "another.jsonl"
    text.write_text("another text\n")
    why = "일반 글이(가) 설정에 등록한 것과 다르다"
    for name, runs, first in (
        ("started", stage.runs(s135="good"), "INVALID"),
        ("not started", [stage.controls["s135"]], "NOT RUN"),
    ):
        argv = stage.argv(tmp_path / name, runs)
        argv[argv.index(str(stage.text))] = str(text)
        assert command.main(argv) == 0
        record = json.loads((tmp_path / name / "result.json").read_bytes())
        assert [cell["judgement"] for cell in record["cells"]] == [first, *["NOT RUN"] * 5]
        assert record["problems"] == [why]
    record = json.loads((tmp_path / "started/result.json").read_bytes())
    assert record["cells"][0]["order"] == 1 and why in record["cells"][0]["problems"]


@pytest.mark.parametrize(
    "part, name, why",
    [
        ("documents", settings.CRITERIA, "criteria.md이(가) 설정에 등록한 것과 다르다"),
        ("documents", settings.SPEC, "toy_world_spec.md이(가) 설정에 등록한 것과 다르다"),
        ("word_lists", "words.txt", "낱말 목록이(가) 설정에 등록한 것과 다르다"),
    ],
)
def test_another_document_or_word_list_is_a_problem_without_a_write(
    part, name, why, stage, tmp_path
):
    """설정의 sha256 하나만 실제 파일과 다르다. 두 기반 모두 쓰기를 시작한 칸이 없다."""
    record = json.loads(stage.settings.read_bytes())
    record[part][name] = "9" * 64
    path, run, out = save(tmp_path / "settings.json", record), tmp_path / "run", tmp_path / "out"
    maker = Maker(path)
    for world in (None, *MAIN):
        maker.shard(run, "s135", world)
    argv = stage.argv(out, [run])
    argv[argv.index(str(stage.settings))] = str(path)
    assert command.main(argv) == 0
    record = json.loads((out / "result.json").read_bytes())
    assert [cell["judgement"] for cell in record["cells"]] == ["NOT RUN"] * 6
    assert record["problems"] == [why]


def test_an_invalid_control_of_a_base_without_a_write_is_only_unfinished(stage, tmp_path):
    broken = tmp_path / "broken"
    done = Maker(stage.settings).shard(broken, "s360", MAIN[0], invalid="it failed")
    others = [stage.controls["s135"], broken]
    record, _ = stage.judge(tmp_path / "out", others)
    assert [cell["judgement"] for cell in record["cells"]] == ["NOT RUN"] * 6
    assert record["problems"] == []
    assert done.shard_id in json.dumps(record["unfinished"], ensure_ascii=False)
    # 그 기반에서 쓰기를 시작한 칸에만 순서 1로 보인다.
    record, _ = stage.judge(tmp_path / "started", [*others, stage.run("good", "s360", 1)])
    assert [cell["judgement"] for cell in record["cells"]] == [
        *["NOT RUN"] * 3, "INVALID", "NOT RUN", "NOT RUN",
    ]  # fmt: skip
    assert any(done.shard_id in problem for problem in record["cells"][3]["problems"])
    assert done.shard_id in json.dumps(record["unfinished"], ensure_ascii=False)


def test_other_weights_of_a_base_without_a_write_are_not_seen(stage, tmp_path):
    """한계다. 쓰기를 시작한 칸이 없는 기반에서는 모델 폴더의 어긋남이 결과 어디에도 없다."""
    folder = tmp_path / "model"
    shutil.copytree(stage.folders["s360"], folder)
    given = {**stage.folders, "s360": folder}
    same, _ = stage.judge(tmp_path / "same", stage.runs(s135="good"), weights=given)
    (folder / "model.safetensors").write_text("other weights")
    other, _ = stage.judge(tmp_path / "other", stage.runs(s135="good"), weights=given)
    assert same == other and other["problems"] == []
    assert [cell["judgement"] for cell in other["cells"][3:]] == ["NOT RUN"] * 3


# --- 거부하는 것 ---------------------------------------------------------------------------


def test_outputs_are_not_overwritten_and_not_written_in_a_work_tree(stage, tmp_path, capsys):
    runs = stage.runs(s135="good")
    stage.judge(tmp_path / "out", runs)
    before = (tmp_path / "out/result.json").read_bytes()
    assert command.main(stage.argv(tmp_path / "out", runs)) == 2
    assert (tmp_path / "out/result.json").read_bytes() == before
    inside = codehash.REPO_ROOT / "experiments/p1/spk1/results-of-a-test"
    assert command.main(stage.argv(inside, runs)) == 2
    assert not inside.exists()
    assert capsys.readouterr().err.count("Error") == 2


def test_wrong_arguments_and_unreadable_inputs_give_exit_code_2(stage, tmp_path, capsys):
    runs = stage.runs(s135="good")
    out = tmp_path / "out"
    assert command.main(stage.argv(out, [tmp_path / "none"])) == 2
    for given in ((f"s1700={tmp_path}",), ("s135",), (f"s135={stage.folders['s135']}",) * 2):
        weights = [f"--weights={one}" for one in given]
        assert command.main(stage.argv(out, runs, *weights, weights={})) == 2
        assert "--weights: <base>=<folder> once a base" in capsys.readouterr().err
    other = save(tmp_path / "other.json", json.loads(stage.calibration.read_bytes()))
    other.write_text(other.read_text() + "\n")
    argv = stage.argv(out, runs, "--calibration", other, calibration=False)
    assert command.main(argv) == 2
    assert "the calibration file is not the one in the settings" in capsys.readouterr().err
    argv = stage.argv(out, runs)
    argv[argv.index(str(stage.settings))] = str(stage.calibration)
    assert command.main(argv) == 2
    assert not out.exists() and "Traceback" not in capsys.readouterr().err


def _spoiled(stage: Stage, folder: Path, change) -> list[str]:
    """`change`로 고친 보정 결과와, 그 파일의 sha256을 적은 설정으로 판정하는 인자."""
    record = make_settings(stage.worlds, stage.text, eta=ONE_STOPPED)
    found = one_stopped(record)
    change(record, found)
    payload = written(found)
    (folder / "calibration.json").write_bytes(payload)
    record["calibration_sha256"] = hashlib.sha256(payload).hexdigest()
    path = save(folder / "settings.json", record)
    argv = stage.argv(folder / "out", [stage.controls["s135"]], calibration=False)
    argv[argv.index(str(stage.settings))] = str(path)
    return [*argv, "--calibration", str(folder / "calibration.json")]


def test_the_calibration_of_the_refusals_is_itself_accepted(stage, tmp_path):
    assert command.main(_spoiled(stage, tmp_path, lambda *_: None)) == 0
    assert (tmp_path / "out/result.json").is_file()


@pytest.mark.parametrize("name", REFUSED)
def test_a_calibration_with_a_senseless_value_is_not_judged(name, stage, tmp_path, capsys):
    change, why = REFUSED[name]
    assert command.main(_spoiled(stage, tmp_path, lambda _, found: change(found))) == 2
    error = capsys.readouterr().err
    assert error.startswith("SettingsError: ") and why in error
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("name", ANOTHER)
def test_a_calibration_of_another_run_is_not_judged(name, stage, tmp_path, capsys):
    change, what = ANOTHER[name]
    assert command.main(_spoiled(stage, tmp_path, lambda _, found: change(found))) == 2
    assert f"보정 결과의 {what}이(가)" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("name", SHAPELESS)
def test_a_calibration_of_no_registered_world_or_without_real_hashes_is_not_judged(
    name, stage, tmp_path, capsys
):
    change, why = SHAPELESS[name]
    assert command.main(_spoiled(stage, tmp_path, lambda _, found: change(found))) == 2
    assert why in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize(
    "change, what",
    [
        (lambda one: one.update(code_sha256="9" * 64), "코드 경로의 내용 hash"),
        (lambda one: one["general_text"].update(sha256="9" * 64), "일반 글"),
        (lambda one: one["bases"]["s135"]["files"].update({"a.json": "9" * 64}), "s135의 파일"),
    ],
)
def test_settings_that_differ_from_their_calibration_are_not_judged(
    change, what, stage, tmp_path, capsys
):
    assert command.main(_spoiled(stage, tmp_path, lambda record, _: change(record))) == 2
    assert f"보정 결과의 {what}이(가)" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


def test_a_command_refuses_the_settings_of_the_other_phase(stage, calibrating, tmp_path, capsys):
    maker, runs, _ = calibrating
    out = tmp_path / "out"
    argv = stage.argv(out, stage.runs(s135="good"), weights={}, calibration=False)
    assert command.main(["eta", *argv[1:]]) == 2
    assert "not of the calibration phase" in capsys.readouterr().err
    argv = stage.argv(out, [runs])
    argv[argv.index(str(stage.settings))] = str(tmp_path / "settings.json")
    assert command.main(argv) == 2
    assert "not of the judgement phase" in capsys.readouterr().err
    assert maker.record["phase"] == "calibration" and not out.exists()


def test_settings_with_invented_files_are_not_judged(stage, tmp_path, monkeypatch, capsys):
    """지어낸 두 파일의 설정과, 그 두 파일의 폴더와 shard. 등록 값을 바꿔치기하지 않으면 거부된다."""
    out, argv = tmp_path / "out", stage.argv(tmp_path / "out", stage.runs(s135="good"))
    monkeypatch.setattr(ids, "BASES", ORIGINAL_BASES)
    capsys.readouterr()
    assert command.main(argv) == 2 and not out.exists()
    error = capsys.readouterr().err
    assert error.startswith("SettingsError: 등록한 기반 파일과 다르다: s135의 config.json(없다); ")
    register_invented(monkeypatch)
    assert command.main(argv) == 0 and out.exists()


# --- 근거 여부 ----------------------------------------------------------------------------

MARK = "근거 여부(counts_as_evidence)이(가) 설정에 등록한 것과 다르다"


def marked(stage: Stage, folder: Path, name: str, value) -> list[Path]:
    """135M의 k = 1과 그 대조 shard의 run 폴더. `name`의 config에만 근거 여부를 적는다."""
    run, maker = folder / "run", Maker(stage.settings)
    maker.shard(run, "s135", None, config=_mark(name, "empty", value))
    for world in MAIN:
        maker.shard(run, "s135", world, config=_mark(name, f"{world}_control", value))
        maker.shard(run, "s135", world, k=1, config=_mark(name, f"{world}_write", value))
    return [run]


def _mark(name: str, part: str, value) -> dict:
    return {"counts_as_evidence": value} if name == part else {}


@pytest.mark.parametrize("value", [False, None, 1])
@pytest.mark.parametrize(
    "name, shard_id",
    [
        ("toy1-main-2001_write", "spk1_s135_toy1-main-2001_write_k1"),
        ("toy1-main-2002_control", "spk1_s135_toy1-main-2002_control"),
        ("empty", "spk1_s135_empty_general-text"),
    ],
)
def test_a_shard_that_says_it_is_no_evidence_is_invalid(name, shard_id, value, stage, tmp_path):
    record, _ = stage.judge(tmp_path / "out", marked(stage, tmp_path, name, value))
    cell = record["cells"][0]
    assert (cell["order"], cell["problems"]) == (1, [f"{shard_id}: {MARK}"])


def test_a_shard_that_says_it_is_evidence_is_judged(stage, tmp_path):
    record, _ = stage.judge(tmp_path / "out", marked(stage, tmp_path, "toy1-main-2001_write", True))
    cell = record["cells"][0]
    assert (cell["order"], cell["problems"], cell["pairs"]) == (10, [], 60)


# --- score -------------------------------------------------------------------------------


def test_score_writes_a_label_for_every_answer(stage, tmp_path):
    out = tmp_path / "scores.jsonl"
    runs = [stage.run("good", "s135", 3), stage.controls["s135"]]
    argv = ["score", "--worlds-dir", str(stage.worlds), "--out", str(out), *map(str, runs)]
    assert command.main(argv) == 0
    rows = [json.loads(line) for line in out.read_bytes().splitlines()]
    keys = {(r["shard_id"], r["question_id"], r["reading"], r["condition"]) for r in rows}
    assert len(rows) == len(keys)
    # base의 답은 본문이 같은 누적 판독의 질문에도 다시 쓰인다. 여기서는 조각 직후만 센다.
    solo, rest = [], []
    for row in rows:
        main = row["reading"] == "solo" and row["question_id"].endswith("/diff")
        (solo if main else rest).append(row)
    assert {row["condition"] for row in rest} == {"base"}
    counts = Counter((row["condition"], row["label"]) for row in solo)
    # 세계 셋, 쌍 스물마다 40문항 가운데 (4, 32, 24, 4)
    assert counts == {
        ("base", "correct"): 240, ("base", "format_fail"): 2160,
        ("ctx", "correct"): 1920, ("ctx", "rival"): 480,
        ("write", "correct"): 1440, ("write", "format_fail"): 960,
        ("wrong", "correct"): 240, ("wrong", "format_fail"): 2160,
    }  # fmt: skip
    # 리허설이 아닌 shard의 줄은 근거다.
    assert {(row["mark"], row["counts_as_evidence"]) for row in rows} == {(None, True)}
    assert command.main(argv) == 2  # 이미 있다


@pytest.mark.parametrize("rehearsal, config", [(True, {}), (False, {"counts_as_evidence": False})])
def test_score_marks_every_line_of_a_shard_that_is_no_evidence(rehearsal, config, tmp_path):
    """score에는 설정 인자가 없어 shard의 config를 본다: 무작위 초기화 소형 모델의 id거나 근거가 아니라고
    적은 shard다."""
    worlds = write_worlds(tmp_path / "worlds", MAIN[:1])
    text = tmp_path / "general_text.jsonl"
    text.write_text("a general text\n")
    given = {"rehearsal": True, "bases": ["s135"]} if rehearsal else {}
    path = save(tmp_path / "settings.json", make_settings(worlds, text, k=[1], **given))
    maker, runs = Maker(path), tmp_path / "runs"
    assert (maker.record["bases"]["s135"]["model_id"] == ids.TINY_MODEL_ID) is rehearsal
    maker.shard(runs, "s135", MAIN[0], config=config)
    maker.shard(runs, "s135", MAIN[0], k=1, config=config)
    out = tmp_path / "scores.jsonl"
    argv = ["score", "--worlds-dir", str(worlds), "--out", str(out), str(runs)]
    assert command.main(argv) == 0
    rows = [json.loads(line) for line in out.read_bytes().splitlines()]
    assert len(rows) > 100
    assert {(row["mark"], row["counts_as_evidence"]) for row in rows} == {
        ("리허설(근거 아님)", False)
    }


# --- eta ---------------------------------------------------------------------------------


@pytest.fixture
def calibrating(tmp_path):
    """보정 단계의 설정과, 관문을 통과한 s135와 바닥이 높은 s360의 대조 shard."""
    worlds = write_worlds(tmp_path / "worlds", [CAL])
    text = tmp_path / "general_text.jsonl"
    text.write_text("a general text\n")
    path = save(tmp_path / "settings.json", make_settings(worlds, text, phase="calibration"))
    maker, runs = Maker(path), tmp_path / "runs"
    maker.shard(runs, "s135", CAL)
    maker.shard(runs, "s360", CAL, counts=(10, 32, 0, 0))

    def call(capsys, *extra) -> tuple[int, dict]:
        code = command.main(
            ["eta", "--settings", str(path), "--worlds-dir", str(worlds),
             "--general-text", str(text), *map(str, extra), str(runs)]
        )  # fmt: skip
        return code, json.loads(capsys.readouterr().out)

    return maker, runs, call


def test_the_steps_are_chosen_from_the_shards_of_the_calibration(calibrating, tmp_path, capsys):
    maker, runs, call = calibrating
    out = tmp_path / "calibration.json"
    grid = ["0.01", "0.1", "1", "10", "100"]
    code, shown = call(capsys, "--out", out)
    assert code == 3 and shown["state"] == "more" and not out.exists()
    assert shown["bases"]["s135"]["to_run"] == dict.fromkeys(["1", "3", "10"], grid)
    assert shown["bases"]["s360"]["state"] == "보정 단계에서 걸림"
    assert shown["bases"]["s360"]["gate"] == {
        "questions": 200, "base": 50, "ctx": 160, "ctx_format_fail": 0,
        "conditions": ["바닥이 높다"],
    }  # fmt: skip
    maker.shard(runs, "s135", None)

    def run(k: int, text: str) -> None:
        # k마다 η 하나의 정답률이 가장 높다: 1이면 0.1, 3이면 1, 10이면 100
        best = {1: "0.1", 3: "1", 10: "100"}[k]
        counts = (4, 32, 30 if text == best else 20, 0)
        ratio = 1.0 if text != "10" else 1.03
        maker.shard(runs, "s135", CAL, k=k, eta=text, counts=counts, ratio=ratio)

    for k in STEPS:
        for text in grid:
            run(k, text)
    code, shown = call(capsys)
    assert code == 3
    expected = {"1": ["0.03", "0.3"], "3": ["0.3", "3"], "10": ["1000"]}
    assert shown["bases"]["s135"]["to_run"] == expected
    for k, texts in (*expected.items(), ("10", ["30", "300"])):
        for text in texts:
            run(int(k), text)
    code, shown = call(capsys, "--out", out)
    assert code == 0 and shown["state"] == "chosen"
    assert shown["bases"]["s135"]["eta"] == {"1": "0.1", "3": "1", "10": "100"}
    payload = out.read_bytes()
    code, _ = call(capsys, "--out", tmp_path / "again.json")
    assert code == 0 and (tmp_path / "again.json").read_bytes() == payload
    # 이 파일이 판정 단계의 설정에서 그대로 쓰인다.
    record = json.loads(payload)
    assert record["settings_sha256"] == maker.sha256 and record["world"] == CAL
    assert record["bases"]["s360"]["k"] == {}
    chosen = maker.record | {
        "phase": "judgement",
        "calibration_sha256": hashlib.sha256(payload).hexdigest(),
        "eta": {"s135": {"1": "0.1", "3": "1", "10": "100"}, "s360": "보정 단계에서 걸림"},
    }  # fmt: skip
    assert settings.calibration_problems(chosen, payload) == []


def test_the_eta_of_a_rehearsal_is_marked_in_every_state(tmp_path, capsys):
    """더 돌릴 것이 있는 것, 멈춘 것, 끝난 것이 모두 「리허설(근거 아님)」이고 근거가 아니다."""
    worlds = write_worlds(tmp_path / "worlds", [CAL])
    text = tmp_path / "general_text.jsonl"
    text.write_text("a general text\n")
    record = make_settings(worlds, text, phase="calibration", rehearsal=True, bases=["s135"], k=[1])
    path = save(tmp_path / "settings.json", record)
    maker, runs = Maker(path), tmp_path / "runs"
    maker.shard(runs, "s135", None)
    maker.shard(runs, "s135", CAL)
    marked = {"mark": "리허설(근거 아님)", "counts_as_evidence": False}

    def call(*extra) -> tuple[int, dict]:
        code = command.main(
            ["eta", "--settings", str(path), "--worlds-dir", str(worlds),
             "--general-text", str(text), *map(str, extra), str(runs)]
        )  # fmt: skip
        shown = json.loads(capsys.readouterr().out)
        assert {key: shown[key] for key in marked} == marked
        return code, shown

    code, shown = call()
    assert (code, shown["state"]) == (3, "more")
    for eta in ("0.01", "0.1", "1", "10", "100", "0.03", "0.3"):
        counts = (4, 32, 30 if eta == "0.1" else 20, 0)
        maker.shard(runs, "s135", CAL, k=1, eta=eta, counts=counts)
    code, shown = call("--out", tmp_path / "calibration.json")
    assert (code, shown["state"]) == (0, "chosen")
    text.write_text("another text\n")
    code, shown = call()
    assert (code, shown["state"]) == (1, "stopped")


def test_a_calibration_with_diverged_branches_is_read_again(calibrating, tmp_path, capsys):
    """명령이 쓴 결과 파일에 발산한 가지가 k마다 둘 있고(η 100), 360M은 관문에 걸렸다."""
    maker, runs, call = calibrating
    maker.shard(runs, "s135", None)

    def metas(piece: str) -> dict:
        return {"diverged": True} if piece in (f"{CAL}/c0/p2", f"{CAL}/c1/p4") else {}

    for k in STEPS:
        for text in ("0.01", "0.1", "1", "10", "100", "0.03", "0.3"):
            counts = (4, 32, 30 if text == "0.1" else 20, 0)
            given = {"metas": metas} if text == "100" else {}
            maker.shard(runs, "s135", CAL, k=k, eta=text, counts=counts, **given)
    out = tmp_path / "calibration.json"
    assert call(capsys, "--out", out)[0] == 0
    record = json.loads(out.read_bytes())
    for k in STEPS:
        lost = {
            one["eta"]: one["diverged"]
            for one in record["bases"]["s135"]["k"][str(k)]["candidates"] if one["diverged"]
        }  # fmt: skip
        assert lost == {
            "100": [
                maker.branch("s135", k, "100", f"{CAL}/c0", "solo-p2"),
                maker.branch("s135", k, "100", f"{CAL}/c1", "solo-p4"),
            ]
        }
    chosen = maker.record | {
        "phase": "judgement",
        "calibration_sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
        "eta": {"s135": dict.fromkeys(("1", "3", "10"), "0.1"), "s360": "보정 단계에서 걸림"},
    }
    assert settings.calibration_problems(chosen, out.read_bytes()) == []


def test_a_step_size_outside_the_procedure_is_shown_and_not_chosen(calibrating, tmp_path, capsys):
    """η 7이 가장 많이 맞혀도 고르지 않는다. 표준 출력과 결과 파일에 그 값이 있다."""
    maker, runs, call = calibrating
    maker.shard(runs, "s135", None)
    for k in STEPS:
        for text in ("0.01", "0.1", "1", "10", "100", "0.03", "0.3"):
            counts = (4, 32, 30 if text == "0.1" else 20, 0)
            maker.shard(runs, "s135", CAL, k=k, eta=text, counts=counts)
    code, before = call(capsys)
    assert code == 0 and "unplanned" not in before["bases"]["s135"]
    maker.shard(runs, "s135", CAL, k=3, eta="7", counts=(4, 32, 32, 0))
    out = tmp_path / "calibration.json"
    code, after = call(capsys, "--out", out)
    assert code == 0 and after["bases"]["s135"].pop("unplanned", None) == {"3": ["7"]}
    assert after == before
    assert after["bases"]["s135"]["eta"] == {"1": "0.1", "3": "0.1", "10": "0.1"}
    steps = json.loads(out.read_bytes())["bases"]["s135"]["k"]
    assert {k: one["unplanned"] for k, one in steps.items()} == {"1": [], "3": ["7"], "10": []}


def test_a_missing_control_shard_is_asked_for(calibrating, capsys):
    _, runs, call = calibrating
    shutil.rmtree(runs / ids.shard_id("s360", CAL, kind="control"))
    code, shown = call(capsys)
    assert code == 3 and shown["bases"]["s360"] == {"to_run": "base와 ctx"}


@pytest.mark.parametrize("condition", ["base", "ctx"])
def test_the_calibration_stops_at_a_measurement_error(condition, calibrating, capsys):
    maker, runs, call = calibrating
    shutil.rmtree(runs / ids.shard_id("s360", CAL, kind="control"))
    question = main_questions(real_world(CAL))[f"{CAL}/c1/p3"][7]
    maker.shard(runs, "s360", CAL, nonfinite={(question, condition)})
    code, shown = call(capsys)
    assert code == 1 and shown["state"] == "stopped"
    assert condition in shown["problems"][0] and "유한하지 않다" in shown["problems"][0]


@pytest.mark.parametrize(
    "options",
    [{"function": False}, {"config": {"world_sha256": "9" * 64}}, {"invalid": "it failed"}],
)
def test_the_calibration_stops_at_a_shard_that_cannot_be_used(options, calibrating, capsys):
    maker, runs, call = calibrating
    maker.shard(runs, "s135", None)
    maker.shard(runs, "s135", CAL, k=3, eta="0.1", **options)
    code, shown = call(capsys)
    assert code == 1 and "write_k3_eta0p1" in shown["problems"][0]


def test_the_calibration_goes_on_when_an_invalid_shard_was_run_again(calibrating, tmp_path, capsys):
    maker, runs, call = calibrating
    maker.shard(runs, "s135", None)
    maker.shard(runs, "s135", CAL, k=3, eta="0.1", invalid="it failed")
    maker.shard(tmp_path / "again", "s135", CAL, k=3, eta="0.1")
    code, shown = call(capsys, tmp_path / "again")
    assert code == 3
    assert shown["bases"]["s135"]["to_run"]["3"] == ["0.01", "1", "10", "100"]


def test_the_calibration_stops_when_a_registered_file_changed(calibrating, tmp_path, capsys):
    _, _, call = calibrating
    (tmp_path / "general_text.jsonl").write_text("another text\n")
    code, shown = call(capsys)
    assert code == 1
    assert shown["problems"] == ["일반 글이(가) 설정에 등록한 것과 다르다"]


# --- 보정이 실제로 쓴 세계와 일반 글 ------------------------------------------------------------


class Measured:
    """두 기반이 모두 관문에 걸려 대조 shard만으로 끝나는 보정.

    `registered`가 거짓이면 설정의 세계와 일반 글의 sha256이 null이다. shard는 실제 값을 적는다.
    """

    def __init__(self, root: Path, registered: bool):
        worlds, text = write_worlds(root / "worlds", [CAL]), root / "general_text.jsonl"
        text.write_text("a general text\n")
        record = make_settings(worlds, text, phase="calibration")
        self.world, self.text = record["worlds"][CAL], record["general_text"]["sha256"]
        if not registered:
            record["worlds"] = {CAL: None}
            record["general_text"] = {**record["general_text"], "sha256": None}
        path = save(root / "settings.json", record)
        self.record, self.maker, self.runs = record, Maker(path), root / "runs"
        self.worlds, self.general_text_file, self.registered = worlds, text, registered
        self.out = root / "calibration.json"
        self.argv = [
            "eta", "--settings", str(path), "--worlds-dir", str(worlds), "--general-text",
            str(text), "--out", str(self.out), str(self.runs),
        ]  # fmt: skip

    def controls(self, base: str, **config) -> None:
        given = {"world_sha256": self.world, **config}
        self.maker.shard(self.runs, base, CAL, counts=(10, 32, 0, 0), config=given)

    def general_text(self, base: str, **config) -> None:
        self.maker.shard(self.runs, base, None, config={"world_sha256": self.text, **config})

    def write(self, base: str, **config) -> None:
        given = {"world_sha256": self.world, "general_text_sha256": self.text, **config}
        self.maker.shard(self.runs, base, CAL, k=1, eta="0.1", config=given)

    def call(self, capsys) -> tuple[int, dict]:
        capsys.readouterr()
        code = command.main(self.argv)
        return code, json.loads(capsys.readouterr().out)


    def given(self, old: Path, new: Path) -> None:
        """인자로 주는 세계 폴더나 일반 글 파일을 바꾼다. shard와 설정은 그대로다."""
        self.argv[self.argv.index(str(old))] = str(new)


@pytest.fixture(params=[True, False], ids=["registered", "null"])
def measured(request, tmp_path) -> Measured:
    return Measured(tmp_path, request.param)


def test_the_calibration_file_has_the_hashes_that_the_shards_wrote(measured, capsys):
    for base in BASES:
        measured.controls(base)
        measured.general_text(base)
    code, _ = measured.call(capsys)
    record, given = json.loads(measured.out.read_bytes()), measured.record
    assert code == 0 and record["bases"].keys() == set(BASES)
    assert record["world_sha256"] == measured.world
    assert record["general_text_sha256"] == measured.text
    assert record["code_sha256"] == given["code_sha256"]
    # 관문에 걸린 기반의 것도 있다.
    assert [one["gate"]["conditions"] for one in record["bases"].values()] == [["바닥이 높다"]] * 2
    assert record["models"] == {
        base: {name: given["bases"][base][name] for name in ("revision", "files")}
        for base in BASES
    }
    assert record["write_settings"] == {
        name: value for name, value in given["write_settings"].items() if name != "eta"
    }
    assert len(record["write_settings"]) == 7


OTHER_HASH = "9" * 64
ELSEWHERE = {
    "the world of a control shard": ("controls", {"world_sha256": OTHER_HASH}, "세계"),
    "the world of a write shard": ("write", {"world_sha256": OTHER_HASH}, "세계"),
    "the text of a write shard": ("write", {"general_text_sha256": OTHER_HASH}, "일반 글"),
    "the text of the text shard": ("general_text", {"world_sha256": OTHER_HASH}, "일반 글"),
}


@pytest.mark.parametrize("name", ELSEWHERE)
def test_shards_of_two_worlds_or_texts_are_not_calibrated(name, measured, capsys):
    kind, config, what = ELSEWHERE[name]
    for one in ("controls", "general_text", "write"):
        getattr(measured, one)("s135", **(config if one == kind else {}))
    for one in ("controls", "general_text"):
        getattr(measured, one)("s360")
    code, shown = measured.call(capsys)
    assert code == 1 and shown["state"] == "stopped" and not measured.out.exists()
    (problem,) = shown["problems"]
    assert f"{what}의 sha256이 서로 다르다" in problem and OTHER_HASH in problem


@pytest.mark.parametrize("value", [None, "missing", "9" * 63, "A" * 64, 9])
@pytest.mark.parametrize(
    "kind, name, what",
    [
        ("control", "world_sha256", "세계"),
        ("write", "world_sha256", "세계"),
        ("write", "general_text_sha256", "일반 글"),
        ("general-text", "world_sha256", "일반 글"),
    ],
)
def test_a_shard_without_a_real_hash_is_not_calibrated(
    kind, name, what, value, tmp_path, monkeypatch, capsys
):
    """세계의 sha256이 빈 shard는 저장 모듈이 만들지 않는다. 읽은 기록에서 지운다."""
    measured = Measured(tmp_path, registered=False)
    for base in BASES:
        measured.controls(base)
        measured.general_text(base)
    measured.write("s135")
    original = run_folders.collect

    def collect(folders):
        found = original(folders)
        for key, one in found.finished.items():
            if (key.base, key.kind) == ("s135", kind):
                assert name in one.config
                one.config[name] = value
                if value == "missing":
                    del one.config[name]
        return found

    monkeypatch.setattr(run_folders, "collect", collect)
    code, shown = measured.call(capsys)
    assert code == 1 and shown["state"] == "stopped" and not measured.out.exists()
    (problem,) = shown["problems"]
    assert f"{what}의 sha256이 없는 shard: spk1_s135_" in problem


@pytest.mark.parametrize("more", [False, True], ids=["chosen", "more"])
@pytest.mark.parametrize("changed", ["world.json", "checks.json", "the general text"])
def test_the_given_world_and_text_are_those_of_the_shards(
    changed, more, measured, tmp_path, capsys
):
    """보정을 마칠 때 준 세계 폴더와 일반 글 파일이 shard가 쓴 것인가. η가 남아 있어도 본다."""
    for base in BASES:
        measured.controls(base)
        measured.general_text(base)
    if more:  # s135는 관문을 통과해 돌릴 η가 남는다
        shutil.rmtree(measured.runs / ids.shard_id("s135", CAL, kind="control"))
        measured.maker.shard(measured.runs, "s135", CAL, config={"world_sha256": measured.world})
        measured.write("s135")
    code, shown = measured.call(capsys)
    assert (code, shown["state"]) == ((3, "more") if more else (0, "chosen"))
    assert measured.out.exists() is not more
    measured.out.unlink(missing_ok=True)

    if changed == "the general text":
        what, name, old = "일반 글", "일반 글", measured.text
        path = tmp_path / "another.jsonl"
        path.write_text("another text\n")
        measured.given(measured.general_text_file, path)
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        using = [ids.shard_id(base, None, kind="general-text") for base in BASES]
    else:
        what, name, old = "세계", f"세계 {CAL}", measured.world
        folder = tmp_path / "another"
        shutil.copytree(measured.worlds, folder)
        with open(folder / CAL / changed, "a", encoding="utf-8") as handle:
            handle.write("\n")
        measured.given(measured.worlds, folder)
        actual = files.world_sha256(folder / CAL)
        using = [ids.shard_id(base, CAL, kind="control") for base in BASES]
    if more:
        using.append(ids.shard_id("s135", CAL, kind="write", k=1, eta=0.1))
    code, shown = measured.call(capsys)
    assert (code, shown["state"]) == (1, "stopped") and "bases" not in shown
    assert not measured.out.exists()
    (problem,) = shown["problems"]
    if measured.registered:  # 설정과의 대조가 먼저 멈춘다
        assert problem == f"{name}이(가) 설정에 등록한 것과 다르다"
    else:
        assert problem == (
            f"준 {what}의 sha256이 shard가 적은 것과 다르다: 준 것 {actual}, "
            f"{old}: {', '.join(sorted(using))}"
        )


def test_a_null_text_hash_of_a_real_shard_is_not_calibrated(measured, capsys):
    for base in BASES:
        measured.controls(base)
        measured.general_text(base)
    measured.write("s135", general_text_sha256=None)
    code, shown = measured.call(capsys)
    assert code == 1 and "일반 글의 sha256이 없는 shard" in shown["problems"][0]
    assert not measured.out.exists()


def test_a_calibration_without_a_shard_of_the_text_is_not_written(measured, capsys):
    for base in BASES:
        measured.controls(base)
    code, shown = measured.call(capsys)
    assert code == 1 and "general_text_sha256" in shown["problems"][0]
    assert not measured.out.exists()


# --- 관문에 걸린 기반의 shard ------------------------------------------------------------------


def short_text(measured: Measured, base: str) -> None:
    """빈 가지의 일반 글이 31구간인 shard."""

    def body(results: Path) -> None:
        rows.write_rows(results / "general_text.jsonl", "general_text", text_rows(None, 0.0)[:31])

    config = {**measured.maker.config(base, None, None), "world_sha256": measured.text}
    name = ids.shard_id(base, None, kind="general-text")
    assert shard.run_shard(measured.runs, name, config, body).status == "OK"


def test_the_text_of_a_base_that_stopped_at_the_gate_is_compared(measured, capsys):
    """두 기반이 모두 관문에 걸려 다 돈 보정이다. 360M의 일반 글만 한 구간이 모자란다."""
    for base in BASES:
        measured.controls(base)
    measured.general_text("s135")
    short_text(measured, "s360")
    code, shown = measured.call(capsys)
    assert (code, shown["state"]) == (1, "stopped") and not measured.out.exists()
    assert shown["problems"] == [
        "spk1_s360_empty_general-text: 일반 글: 빈 가지에 32구간이 한 번씩 있지 않다"
    ]


@pytest.mark.parametrize("function", [True, False])
def test_a_write_of_a_base_that_stopped_at_the_gate_is_compared(function, measured, capsys):
    for base in BASES:
        measured.controls(base)
        measured.general_text(base)
    given = {"world_sha256": measured.world, "general_text_sha256": measured.text}
    done = measured.maker.shard(
        measured.runs, "s360", CAL, k=1, eta="0.1", function=function, config=given
    )
    code, shown = measured.call(capsys)
    if function:
        assert (code, shown["state"]) == (0, "chosen") and measured.out.is_file()
        assert shown["bases"]["s360"]["gate"]["conditions"] == ["바닥이 높다"]
        assert json.loads(measured.out.read_bytes())["bases"]["s360"]["k"] == {}
    else:
        assert (code, shown["state"]) == (1, "stopped") and not measured.out.exists()
        assert shown["problems"] == [f"{done.shard_id}: 함수 보존 점검이 실패했다"]


def test_a_base_that_stopped_at_the_gate_needs_no_more_shards(measured, capsys):
    """360M은 control뿐이다. 일반 글도 쓰기도 내지 않았다."""
    for base in BASES:
        measured.controls(base)
    measured.general_text("s135")
    code, shown = measured.call(capsys)
    assert (code, shown["state"]) == (0, "chosen") and measured.out.is_file()
    assert shown["bases"]["s360"]["gate"]["conditions"] == ["바닥이 높다"]


def test_the_step_sizes_of_the_shard_names_are_decimal(calibrating, capsys):
    maker, runs, _ = calibrating
    done = maker.shard(runs, "s135", CAL, k=1, eta="0.3")
    assert done.shard_id == f"spk1_s135_{CAL}_write_k1_eta0p3"
    config = json.loads((runs / done.shard_id / "results/config.json").read_bytes())
    assert config["write_settings"]["eta"] == 0.3 and config["settings_sha256"] != sha("")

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

from experiments.p1.spk1.common import codehash, ids, shard
from experiments.p1.spk1.judge import __main__ as command
from experiments.p1.spk1.judge import settings
from tests.p1.test_judge_files import (
    CAL,
    FACTS,
    GOOD,
    MAIN,
    Maker,
    main_questions,
    make_settings,
    save,
    sha,
    write_worlds,
)
from tests.p1.test_judge_settings import STOPPED, _calibrated
from tests.p1.test_world_common import world as real_world

STEPS = (1, 3, 10)
BASES = ("s135", "s360")
LOW = (4, 32, 8, 4)  # ρ_판정 = 0
SHUNNED = ("유의", "schema가 형성", "HOPE를 재현", "지속학습이 된다")  # criteria.md 7절


@pytest.fixture(autouse=True)
def fixed_facts(monkeypatch):
    monkeypatch.setattr(shard, "_facts", lambda: FACTS)


class Stage:
    """판정 세계 셋, 두 기반, k 셋의 shard. (기반, k)마다 성공하는 폴더와 반증되는 폴더가 있다."""

    def __init__(self, root: Path):
        self.root = root
        self.worlds = write_worlds(root / "worlds", MAIN)
        self.text = root / "general_text.jsonl"
        self.text.write_text("a general text\n")
        self.calibration = save(
            root / "calibration.json",
            {
                "format": "spk1-calibration-1", "rehearsal": False,
                "bases": {base: _calibrated(dict.fromkeys(STEPS, "0.1")) for base in BASES},
            },
        )  # fmt: skip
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

    def judge(self, out: Path, runs, *extra, weights=None) -> tuple[dict, str]:
        """명령줄로 판정한다. (result.json, tables.md)."""
        code = command.main(self.argv(out, runs, *extra, weights=weights))
        assert code == 0
        return json.loads((out / "result.json").read_bytes()), (out / "tables.md").read_text()

    def argv(self, out: Path, runs, *extra, weights=None) -> list[str]:
        """`weights`는 기반 -> 모델 폴더. 주지 않으면 설정의 두 기반을 모두 준다."""
        given = self.folders if weights is None else weights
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
    record, text = stage.judge(tmp_path / "out", runs, "--calibration", stage.calibration)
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


def test_a_stopped_base_is_undecided_and_the_other_base_goes_on(stage, tmp_path, monkeypatch):
    found = json.loads(stage.calibration.read_bytes())
    found["bases"]["s360"] = STOPPED
    path = save(tmp_path / "calibration.json", found)
    monkeypatch.setattr(stage, "calibration", path)
    eta = {"s135": dict.fromkeys(map(str, STEPS), "0.1"), "s360": "보정 단계에서 걸림"}
    monkeypatch.setattr(stage, "settings", stage.save("stopped.json", eta=eta))
    maker, runs = Maker(stage.settings), tmp_path / "runs"
    maker.shard(runs, "s135", None)
    for name in MAIN:
        maker.shard(runs, "s135", name)
        maker.shard(runs, "s135", name, k=1)
    record, text = stage.judge(tmp_path / "out", [runs], "--calibration", path)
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
    assert table(shown, "E")[0][1] == "예비 성공(가장 작은 k = 1); 리허설(근거 아님)"
    assert [row[1] for row in table(shown, "E")[1:]] == ["NOT RUN", "NOT RUN"]
    assert "**리허설(근거 아님).**" in shown
    assert record["weights_compared"] == {"s135": "shard의 기록"}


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
    program = (
        "import sys\n"
        "from experiments.p1.spk1.judge.__main__ import main\n"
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
    assert command.main(stage.argv(out, runs, "--calibration", other)) == 2
    argv = stage.argv(out, runs)
    argv[argv.index(str(stage.settings))] = str(stage.calibration)
    assert command.main(argv) == 2
    assert not out.exists() and "Traceback" not in capsys.readouterr().err


def test_a_command_refuses_the_settings_of_the_other_phase(stage, calibrating, tmp_path, capsys):
    maker, runs, _ = calibrating
    out = tmp_path / "out"
    argv = stage.argv(out, stage.runs(s135="good"), weights={})
    assert command.main(["eta", *argv[1:]]) == 2
    assert "not of the calibration phase" in capsys.readouterr().err
    argv = stage.argv(out, [runs])
    argv[argv.index(str(stage.settings))] = str(tmp_path / "settings.json")
    assert command.main(argv) == 2
    assert "not of the judgement phase" in capsys.readouterr().err
    assert maker.record["phase"] == "calibration" and not out.exists()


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
    assert command.main(argv) == 2  # 이미 있다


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
    chosen = {
        "k": [1, 3, 10], "rehearsal": False,
        "calibration_sha256": hashlib.sha256(payload).hexdigest(),
        "eta": {"s135": {"1": "0.1", "3": "1", "10": "100"}, "s360": "보정 단계에서 걸림"},
    }  # fmt: skip
    assert settings.calibration_problems(chosen, payload) == []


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


def test_the_step_sizes_of_the_shard_names_are_decimal(calibrating, capsys):
    maker, runs, _ = calibrating
    done = maker.shard(runs, "s135", CAL, k=1, eta="0.3")
    assert done.shard_id == f"spk1_s135_{CAL}_write_k1_eta0p3"
    config = json.loads((runs / done.shard_id / "results/config.json").read_bytes())
    assert config["write_settings"]["eta"] == 0.3 and config["settings_sha256"] != sha("")

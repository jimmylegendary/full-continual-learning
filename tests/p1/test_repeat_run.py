"""되풀이의 실행 명령 `runner repeat`: 모델에 묻기 전의 거부, shard가 묻는 것, 재개.

두 기반의 길은 커밋된 되풀이 설정, 지어낸 가중치 파일, 손으로 정한 맞힌 수의 shard로 돈다. 그 밖은 무작위
초기화 소형 모델의 리허설이다. 어느 것도 SPK-1의 결과가 아니다.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from collections import Counter
from pathlib import Path

import pytest

from experiments.p1.spk1.common import ids, rows
from experiments.p1.spk1.common.codehash import REPO_ROOT
from experiments.p1.spk1.judge import __main__ as judge_command
from experiments.p1.spk1.runner import __main__ as command
from experiments.p1.spk1.runner import pool, shards, stages
from experiments.p1.spk1.toy_world import files
from experiments.p1.spk1.toy_world.__main__ import make_world
from tests.p1.test_common_shard import _git
from tests.p1.test_judge_files import GPU, LIBRARIES, save
from tests.p1.test_judge_settings import NOT_A_SUCCESS, REPEATED, one_cell, repeating
from tests.p1.test_overall_common import first_stage
from tests.p1.test_repeat_settings import REFUTED, SUCCESS, Call, Judged
from tests.p1.test_runner_files import (
    PAIR,
    Place,
    answers,
    branch_metas,
    contents,
    counts,
    driver,
    environment,
    reduce,
    results,
    save_windows,
    windows,
)
from tests.p1.test_runner_pool import OPENS, altered, finish, ran, result
from tests.p1.test_runner_stages import BASES, SETTINGS, FakePool, code, commit, here, never

__all__ = ["code"]  # 빌려 온 fixture
DIAGNOSTIC = "진단 실행: NOT RUN(증강 (나)의 절차가 등록되지 않음)"
WORLD = REPEATED[0]
TEXT, CONTROL, WRITE = SHARDS = [
    "spk1_s135_empty_general-text", f"spk1_s135_{WORLD}_control", f"spk1_s135_{WORLD}_write_k1",
]  # fmt: skip


def shards_of(base: str, k: int) -> list[str]:
    """칸 하나의 되풀이: 일반 글 하나, 세계마다의 대조와 쓰기."""
    return [
        f"spk1_{base}_empty_general-text",
        *(f"spk1_{base}_{world}_control" for world in REPEATED),
        *(f"spk1_{base}_{world}_write_k{k}" for world in REPEATED),
    ]


# --- 커밋된 설정의 길 -------------------------------------------------------------------------


class Committed:
    """되풀이 설정이 커밋된 저장소 둘. 두 기반에 칸이 있는 것과 135M에만 있는 것."""

    def __init__(self, root: Path, code: Path) -> None:
        self.judged = judged = Judged(root / "judged", code)
        shutil.rmtree(judged.worlds)  # 다시 만들어 견주므로 이 폴더들의 tokenizer로 만든 세계여야 한다
        tokenizers = files.load_tokenizers(judged.folders)
        for world in REPEATED:
            make_world(judged.worlds.parent, world, *tokenizers)
        self.both = self._made(root / "both", first_stage((8, SUCCESS, 8), (SUCCESS, 8, 8)))
        self.one = self._made(root / "one", first_stage((8, SUCCESS, 8), (REFUTED,) * 3))

    def _made(self, folder: Path, given: dict) -> Path:
        folder.mkdir()
        with pytest.MonkeyPatch.context() as patch:
            call = Call(self.judged, folder, patch, None)
            repository = call.copy()
            call.made(call.results(given))
        shutil.copy(call.out / "settings-repeat.json", repository / SETTINGS)
        commit(repository)
        return repository


@pytest.fixture(scope="module")
def committed(code, tmp_path_factory) -> Committed:
    return Committed(tmp_path_factory.mktemp("committed"), code)


class Repeat:
    """`runner repeat`를 부른다. `root`는 고쳐도 되는 저장소의 사본이다."""

    def __init__(self, committed: Committed, given: Path, folder: Path, patch, capsys) -> None:
        self.judged, self.patch, self.capsys = committed.judged, patch, capsys
        self.root, self.out = folder / "repository", folder / "runs/run-1"
        shutil.copytree(given, self.root)
        here(patch, self.root)
        patch.setattr(pool, "run", never)
        self.settings = self.root / SETTINGS / "settings-repeat.json"

    def argv(self, *more, **changed) -> list[str]:
        folders = changed.pop("folders", self.judged.folders)
        given = {
            "settings": self.settings, "worlds_dir": self.judged.worlds,
            "general_text": self.judged.text, "out": self.out, **changed,
        }  # fmt: skip
        flags = [f"--{name.replace('_', '-')}={value}" for name, value in given.items()]
        bases = [f"--base-dir={base}={folder}" for base, folder in folders.items()]
        return ["repeat", *flags, *bases, *map(str, more)]

    def refused(self, *more, **changed) -> str:
        """종료 코드 2이고 shard 폴더가 없다. 자식을 띄우려고 했으면 `never`가 실패한다."""
        self.capsys.readouterr()
        assert command.main(self.argv(*more, **changed)) == 2
        assert not list(self.out.glob("spk1_*")) and not (self.out / "stage.json").exists()
        return self.capsys.readouterr().err.strip()

    def run(self, *more, scores=None, code=0, **changed) -> tuple[list[str], dict]:
        """(돈 shard들, stage.json)."""
        fake = FakePool(self.root, scores or (lambda one, eta: {}))
        self.patch.setattr(pool, "run", fake)
        assert command.main(self.argv(*more, **changed)) == code
        return fake.ran, json.loads(
            (Path(changed.get("out", self.out)) / "stage.json").read_bytes()
        )


@pytest.fixture
def repeat(committed, tmp_path, monkeypatch, capsys) -> Repeat:
    return Repeat(committed, committed.both, tmp_path, monkeypatch, capsys)


@pytest.fixture
def repeat_one(committed, tmp_path, monkeypatch, capsys) -> Repeat:
    return Repeat(committed, committed.one, tmp_path, monkeypatch, capsys)


def test_the_cells_of_the_settings_are_run_and_judged(repeat):
    ran, stage = repeat.run()
    assert ran == [*shards_of("s135", 3), *shards_of("s360", 1)]
    digest = hashlib.sha256(repeat.settings.read_bytes()).hexdigest()
    assert (stage["phase"], stage["settings_sha256"]) == ("repeat", digest)
    assert stage["diagnostic_run"] == DIAGNOSTIC and stage["counts_as_evidence"] is True
    assert stage["committed_settings"] == "커밋된 파일과 같다" and stage["scored"] is True
    # README.md 8절: 쓰기 칸 둘에 120k step, 생성 9,600 + 4,800c, 일반 글 768c + 32
    done = stage["done"]
    assert (done["write_steps"], done["generations"], done["general_text"]) == (
        120 * (3 + 1), 9600 + 9600, 2 * (768 + 32),
    )  # fmt: skip
    assert stage["done"] == stage["planned"] and stage["not_done"] == {}
    record = json.loads((repeat.out / "judge/result.json").read_bytes())
    assert [(one["cell"]["base"], one["cell"]["k"]) for one in record["repeats"]] == [
        ("s135", 3), ("s360", 1),
    ]  # fmt: skip
    assert [(one["order"], one["problems"]) for one in record["repeats"]] == [(10, [])] * 2
    assert record["cells"] == [] and record["counts_as_evidence"] is True
    # 있는 결과를 덮지 않는다.
    repeat.capsys.readouterr()
    assert command.main(repeat.argv()) == 2
    assert "already in the output folder" in repeat.capsys.readouterr().err


@pytest.mark.parametrize("given", [BASES, ("s135",)])
def test_the_folder_of_a_base_without_a_cell_is_needed_to_judge(given, repeat_one):
    """360M에는 되풀이할 칸이 없다. 그 폴더가 없으면 돌기만 하고 채점하지 않은 까닭을 적는다."""
    folders = {base: repeat_one.judged.folders[base] for base in given}
    ran, stage = repeat_one.run(folders=folders)
    assert ran == shards_of("s135", 3) and stage["finished_shards"] == 7
    assert stage["failed"] == stage["remaining"] == []
    scored = given == BASES
    assert stage["scored"] is scored
    assert (repeat_one.out / "judge/result.json").is_file() is scored
    if not scored:
        assert stage["note"].endswith("채점하지 않았다: s360")
        assert stage["diagnostic_run"] == DIAGNOSTIC


def test_a_part_is_run_by_the_shards_or_the_bases(repeat):
    chosen = [f"spk1_s360_{REPEATED[1]}_control", "spk1_s360_empty_general-text"]
    ran, stage = repeat.run("--shards", *chosen)
    assert sorted(ran) == sorted(chosen) and stage["scored"] is False
    left = [one for one in [*shards_of("s135", 3), *shards_of("s360", 1)] if one not in chosen]
    assert stage["remaining"] == left and not (repeat.out / "judge").exists()
    ran, stage = repeat.run("--bases", "s360", out=repeat.out.parent / "run-2")
    assert ran == shards_of("s360", 1) and stage["remaining"] == shards_of("s135", 3)


def test_only_the_shard_that_was_invalid_is_run_again(repeat, capsys):
    broken = f"spk1_s360_{REPEATED[1]}_write_k1"
    every = [*shards_of("s135", 3), *shards_of("s360", 1)]

    def one_fails(one, eta):
        failed = (one.base, one.world, one.kind) == ("s360", REPEATED[1], "write")
        return {"invalid": "it failed"} if failed else {}

    ran, stage = repeat.run(scores=one_fails, code=1)
    assert ran == every and stage["failed"] == [f"{broken}: it failed"]
    assert stage["remaining"] == [broken] and stage["scored"] is False
    plan = ["plan", "--settings", str(repeat.settings), "--remaining-from", str(repeat.out)]
    capsys.readouterr()
    assert command.main(plan) == 0 and capsys.readouterr().out.split() == [broken]
    second = repeat.out.parent / "run-2"
    _, stage = repeat.run("--resume-run", "run-1", out=second)
    assert stage["finished_shards"] == len(every) and stage["remaining"] == []
    # 끝나 있던 것은 다시 돌지 않고 그대로 옮긴다. manifest에는 시각이 있다.
    for name in every:
        same = [(run / name / "manifest.json").read_bytes() for run in (repeat.out, second)]
        assert (same[0] == same[1]) is (name != broken)
    record = json.loads((second / "judge/result.json").read_bytes())
    assert [one["order"] for one in record["repeats"]] == [10, 10]


# --- 모델에 묻기 전의 거부 ---------------------------------------------------------------------


def test_settings_of_the_judgement_are_refused(repeat):
    error = repeat.refused(settings=repeat.root / SETTINGS / "settings-judgement.json")
    assert error == "error: Refused: the settings are of the judgement phase, not repeat"


def test_a_file_of_a_world_that_changed_is_refused(repeat, tmp_path):
    worlds = tmp_path / "worlds"
    shutil.copytree(repeat.judged.worlds, worlds)
    with open(worlds / REPEATED[2] / "pieces.jsonl", "a", encoding="utf-8") as handle:
        handle.write("\n")
    error = repeat.refused(worlds_dir=worlds)
    assert error == f"error: Refused: 세계 {REPEATED[2]}이(가) 설정에 등록한 것과 다르다"


def test_a_world_that_its_seed_does_not_make_is_refused(repeat, tmp_path):
    """세계의 hash는 커밋된 설정과 같다. 같은 seed로 다시 만든 것과 다르다."""
    worlds = tmp_path / "worlds"
    shutil.copytree(repeat.judged.worlds, worlds)
    path = worlds / WORLD / "pieces.jsonl"
    path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    record = json.loads(repeat.settings.read_bytes())
    record["worlds"][WORLD] = files.world_sha256(worlds / WORLD)
    save(repeat.settings, record)
    commit(repeat.root)
    error = repeat.refused(worlds_dir=worlds)
    assert error == f"error: Refused: 다시 만든 세계 {WORLD}이(가) 설정에 등록한 것과 다르다"


def test_another_general_text_is_refused(repeat, tmp_path):
    text = save_windows(tmp_path / "text.jsonl", windows(words=401))
    error = repeat.refused(general_text=text)
    assert error == "error: Refused: 일반 글이(가) 설정에 등록한 것과 다르다"


@pytest.mark.parametrize("base", BASES)
def test_another_file_of_a_model_folder_is_refused(base, repeat_one, tmp_path):
    """360M에는 칸이 없다. 그래도 받은 폴더를 견준다."""
    folder = tmp_path / "model"
    shutil.copytree(repeat_one.judged.folders[base], folder)
    (folder / "model.safetensors").write_bytes(b"other weights")
    error = repeat_one.refused(folders={**repeat_one.judged.folders, base: folder})
    assert f"{base}의 가중치와 tokenizer 파일이(가) 설정에 등록한 것과 다르다" in error
    assert f"등록한 기반 파일과 다르다: {base}의 model.safetensors(sha256이 다르다)" in error


def test_the_folder_of_a_base_that_was_left_out_is_compared_too(repeat, tmp_path):
    folder = tmp_path / "model"
    shutil.copytree(repeat.judged.folders["s360"], folder)
    (folder / "model.safetensors").write_bytes(b"other weights")
    error = repeat.refused("--bases", "s135", folders={**repeat.judged.folders, "s360": folder})
    assert error == (
        "error: Refused: s360의 가중치와 tokenizer 파일이(가) 설정에 등록한 것과 다르다; "
        "등록한 기반 파일과 다르다: s360의 model.safetensors(sha256이 다르다)"
    )


@pytest.mark.parametrize(
    "name, what",
    [
        ("libraries", "라이브러리 판본이(가) 설정에 등록한 것과 다르다(torch: 설정 2.9.1, 이 기계 2.0.0)"),
        ("gpu", "GPU이(가) 설정에 등록한 것과 다르다(설정 Test GPU 24GB, 이 기계 Another GPU)"),
    ],
)
def test_another_machine_is_refused(name, what, repeat):
    other = {"libraries": {**LIBRARIES, "torch": "2.0.0"}, "gpu": "Another GPU"}
    machine = {"libraries": LIBRARIES, "gpu": GPU, name: other[name]}
    repeat.patch.setattr(stages, "_machine", lambda: machine)
    assert repeat.refused() == f"error: Refused: {what}"


@pytest.mark.parametrize("more", [("--k", 3), ("--world-seeds", 2003, 2004, 2005)])
def test_the_cells_and_the_worlds_are_not_narrowed(more, repeat):
    error = repeat.refused(*more)
    assert error == (
        f"error: Refused: the repeat runs every cell and world, it does not take {more[0]}"
    )


@pytest.mark.parametrize(
    "name",
    ["spk1_s135_toy1-main-2003_write_k1", "spk1_s360_toy1-main-2003_write_k3",
     "spk1_s135_toy1-main-2000_control", "x"],
)  # fmt: skip
def test_a_shard_that_is_not_in_the_plan_is_refused(name, repeat):
    assert repeat.refused("--shards", name).endswith(f"--shards: ['{name}'] is not in the plan")


def test_a_base_without_a_cell_is_not_run(repeat_one):
    assert "--bases: ['s360'] is not in" in repeat_one.refused("--bases", "s360")


def test_the_folder_of_a_base_with_a_cell_is_needed(repeat):
    missing = {"s135": repeat.judged.folders["s135"]}
    assert "--base-dir is missing for ['s360']" in repeat.refused(folders=missing)


@pytest.mark.parametrize("name", ["settings-repeat.json", "calibration.json"])
def test_a_file_that_is_not_the_committed_one_is_refused(name, repeat, tmp_path):
    outside = tmp_path / "outside"
    shutil.copytree(repeat.root / SETTINGS, outside)
    calibration = repeat.root / SETTINGS / "calibration.json"
    given = {"settings": repeat.settings, "calibration": calibration}
    part = "settings" if name.startswith("settings") else "calibration"
    error = repeat.refused(**{**given, part: outside / name})
    assert error == f"error: Refused: {name} is outside the code folder"
    _git(repeat.root, "rm", "-q", "--cached", f"{SETTINGS}/{name}")
    _git(repeat.root, "commit", "-q", "-m", "without the file")
    assert f"{SETTINGS}/{name} is not tracked" in repeat.refused()


def test_a_changed_tracked_file_is_refused(repeat):
    with open(repeat.root / "experiments/p1/spk1/README.md", "a", encoding="utf-8") as handle:
        handle.write("a change\n")
    assert "추적 파일이 바뀐 작업 트리다" in repeat.refused()


def test_another_step_size_than_the_calibration_gives_is_refused(repeat):
    record = json.loads(repeat.settings.read_bytes())
    record["eta"]["s135"]["3"] = "3"
    save(repeat.settings, record)
    commit(repeat.root)
    assert "s135: the calibration gives" in repeat.refused()


def test_the_arguments_of_the_command(repeat):
    assert "--rehearsal and the settings do not agree" in repeat.refused(
        "--rehearsal", folders={"tiny": repeat.judged.folders["s135"]}
    )
    for argv in (["repeat", "--worlds-dir", "w", "--general-text", "t"],
                 [*repeat.argv(), "--skip-optional", "1"]):  # fmt: skip
        with pytest.raises(SystemExit) as stopped:
            command.main(argv)
        assert stopped.value.code == 2


# --- 소형 모델: 판정에서 되풀이까지 ---------------------------------------------------------------


class Whole:
    """판정(세계 하나, k 하나, 보조 생성을 뺀 것) → 되풀이 설정 → 되풀이 → 채점을 명령으로 돈 것."""

    def __init__(self, root: Path) -> None:
        self.place = place = Place(root)
        make_world(root, WORLD, *files.load_tokenizers(dict.fromkeys(ids.BASES, place.tiny)))
        before = place.settings("settings", eta="10")
        self.calibration = before.parent / "calibration.json"
        self.judged = root / "judged"
        finish(self.start("judge", self.judged, "--settings", before, "--skip-optional", 3,
                          "--procs", 2))  # fmt: skip
        finish(self.start(
            "settings", root / "made", "--phase", "repeat", "--settings", before,
            "--calibration", self.calibration, "--results", self.judged / "judge/result.json",
            "--stage", 1, "--ol1-measured", "no", "--world-seeds", 2003,
            "--repeat-without-success",
        ))  # fmt: skip
        self.before, self.settings = before, root / "made/settings-repeat.json"
        self.runs = root / "runs"
        self.out = self.runs / "once"
        self.lines, _ = finish(self.repeat(self.out, "--procs", 2))

    def start(self, name: str, out: Path, *more, patches=()) -> subprocess.Popen:
        return subprocess.Popen(
            [*driver(self.place, *patches), *self.place.argv(name, out, *more)], cwd=REPO_ROOT,
            env=environment(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )  # fmt: skip

    def repeat(self, out: Path, *more, patches=()) -> subprocess.Popen:
        given = ("--settings", self.settings, "--calibration", self.calibration)
        return self.start("repeat", out, *given, *more, patches=patches)

    def judge(self, out: Path, *runs: Path) -> int:
        """run 폴더들을 되풀이 설정으로 판정한 종료 코드."""
        return judge_command.main([
            "judge", "--settings", str(self.settings), "--worlds-dir", str(self.place.worlds),
            "--general-text", str(self.place.text), "--calibration", str(self.calibration),
            f"--weights=s135={self.place.tiny}", "--out", str(out), *map(str, runs),
        ])  # fmt: skip


@pytest.fixture(scope="module")
def whole(tmp_path_factory) -> Whole:
    return Whole(tmp_path_factory.mktemp("whole"))


def test_the_repeat_follows_the_judgement(whole):
    assert sorted(ran(whole.lines)) == sorted(SHARDS)
    assert {one.name for one in whole.out.iterdir()} == {*SHARDS, "judge", "stage.json"}
    judged = json.loads((whole.judged / "judge/result.json").read_bytes())
    found = json.loads((whole.out / "judge/result.json").read_bytes())
    ((before,), (again,)) = judged["cells"], found["repeats"]
    assert again["cell"] == before["cell"] == one_cell("s135", 1)
    assert again["identity"] == before["identity"]
    assert list(before["by_world"]) == ["toy1-main-2000"] and list(again["by_world"]) == [WORLD]
    assert again["problems"] == [] and again["order"] not in (None, 1)
    digests = [hashlib.sha256(one.read_bytes()).hexdigest() for one in
               (whole.settings, whole.before, whole.judged / "judge/result.json")]  # fmt: skip
    assert again["environment"]["settings_sha256"] == digests[0]
    assert found["repeat_run"]["judgement_settings_sha256"] == digests[1]
    assert found["repeat_run"]["judgement_results_sha256"] == [digests[2]]
    assert found["repeat_run"]["without_success"] == NOT_A_SUCCESS
    for record in (found, json.loads((whole.out / "stage.json").read_bytes())):
        assert record["counts_as_evidence"] is False
    assert found["mark"] == "리허설(근거 아님)"
    shown = (whole.out / "judge/tables.md").read_text(encoding="utf-8")
    assert NOT_A_SUCCESS in shown and "**리허설(근거 아님).**" in shown


def test_a_repeat_asks_only_the_main_questions(whole):
    """세계 하나의 본 판정 질문은 800개다. 네 조건마다 한 번씩 묻는다."""
    found = Counter(
        (row["reading"], row["question_id"].rpartition("/")[2], row["condition"])
        for name in (CONTROL, WRITE)
        for row in answers(whole.out, name)
    )
    assert found == {("solo", "diff", c): 800 for c in ("base", "ctx", "write", "wrong")}
    for name in (CONTROL, WRITE):
        counters = counts(whole.out, name)["counters"]
        assert counters["main"]["generate_calls"] == counters["main"]["questions"] == 1600
        assert "aux" not in counters  # 설정의 보조 생성의 묶음 크기는 8이다
    assert json.loads(whole.settings.read_bytes())["generation"]["auxiliary_batch"] == 8


def test_the_branches_of_a_repeat(whole):
    """조각 직후 40개뿐이다. 일반 글을 재는 여덟(context c의 조각 c mod 5 + 1)만 텐서를 저장한다."""
    metas = branch_metas(whole.out, WRITE)
    places = {name: ids.parse_branch_id(name) for name in metas}
    contexts = [f"{WORLD}/c{c}" for c in range(8)]
    assert {(one.context, one.reading) for one in places.values()} == {
        (context, f"solo-p{n}") for context in contexts for n in range(1, 6)
    }
    measured = {(context, f"solo-p{c % 5 + 1}") for c, context in enumerate(contexts)}
    folder = results(whole.out, WRITE) / "branches"
    stored = {path.parent.relative_to(folder).as_posix() for path in folder.rglob("*.safetensors")}
    assert {(places[one].context, places[one].reading) for one in stored} == measured
    for name, meta in metas.items():
        assert (meta["restore_check"] is not None) is (name in stored)
        assert name not in stored or meta["restore_check"]["passed"] is True
        assert meta["init_seed"] == 3  # 세계 번호 − 2000(toy_world_spec.md 8절)
    texts = rows.read_rows(results(whole.out, WRITE) / "general_text.jsonl", "general_text")
    assert Counter(row["branch_id"] for row in texts) == dict.fromkeys(stored, 32)
    recalled = rows.read_rows(results(whole.out, WRITE) / "recall.jsonl", "recall")
    assert Counter(row["phase"] for row in recalled) == {"before": 40, "after": 40}
    empty = rows.read_rows(results(whole.out, TEXT) / "general_text.jsonl", "general_text")
    assert [row["branch_id"] for row in empty] == [None] * 32


def test_the_counts_of_a_repeat_are_those_of_its_plan(whole, capsys):
    assert command.main(["plan", "--settings", str(whole.settings)]) == 0
    planned = json.loads(capsys.readouterr().out)["repeat"]
    assert planned["shards"] == SHARDS
    # 세계 하나, k = 1: 조각 40개의 쓰기, 800문항의 네 조건, 가지 여덟과 빈 가지의 32구간
    expected = {
        "write_steps": 40, "generations": 3200, "general_text": 9 * 32, "function_check": 6,
        "restore_check": 16, "reconstruction": 40,
    }  # fmt: skip
    assert {**planned["counts"], **planned["outside"]} == expected
    total = Counter()
    for name in SHARDS:
        record = counts(whole.out, name)
        assert record["phase"] == "repeat" and record["done"] == record["planned"]
        assert record["not_done"] == {} and record["not_run"] == []
        total.update(record["planned"])
    assert total == expected
    stage = json.loads((whole.out / "stage.json").read_bytes())
    assert stage["planned"] == stage["done"] == expected and stage["not_done"] == {}
    assert stage["phase"] == "repeat" and stage["diagnostic_run"] == DIAGNOSTIC


# --- 소형 모델: 재개 -------------------------------------------------------------------------


def test_a_killed_repeat_goes_on_from_its_finished_shards(whole):
    process = whole.repeat(whole.runs / "killed")
    line = json.loads(process.stdout.readline())
    assert (line["shard_id"], line["status"]) == (TEXT, "OK")
    process.kill()
    process.communicate()
    second = whole.runs / "after-killed"
    lines, _ = finish(whole.repeat(second, "--resume-run", "killed", "--procs", 2))
    assert lines[0]["copied"] == [TEXT] and sorted(ran(lines)) == [CONTROL, WRITE]
    assert contents(second, SHARDS) == contents(whole.out, SHARDS)
    assert result(second / "judge") == result(whole.out / "judge")


def test_an_invalid_repeat_shard_is_run_again_and_the_last_run_is_judged(whole, tmp_path, capsys):
    """앞의 둘은 끝났고 빈 가지의 일반 글만 INVALID인 run을 잇는다."""
    for name in (CONTROL, WRITE):
        shutil.copytree(whole.out / name, whole.runs / "two" / name)
    broken = whole.runs / "broken"
    patch = altered(OPENS.replace("toy1-main-2000", WORLD))
    lines, _ = finish(whole.repeat(broken, "--resume-run", "two", patches=[patch]), code=1)
    assert ran(lines) == [TEXT] and len(lines[-1]["failed"]) == 1 and lines[-1]["scored"] is False
    assert whole.judge(tmp_path / "broken", broken) == 0
    (cell,) = json.loads((tmp_path / "broken/result.json").read_bytes())["repeats"]
    assert cell["order"] == 1 and "oracle.jsonl" in cell["problems"][0]
    assert f"- 135M, k = 1: {cell['problems'][0]}" in (tmp_path / "broken/tables.md").read_text()

    capsys.readouterr()
    remaining = ["plan", "--settings", str(whole.settings), "--remaining-from", str(broken)]
    assert command.main(remaining) == 0 and capsys.readouterr().out.split() == [TEXT]
    last = whole.runs / "last"
    lines, _ = finish(whole.repeat(last, "--resume-run", "broken"))
    assert sorted(lines[0]["copied"]) == [CONTROL, WRITE] and ran(lines) == [TEXT]
    assert result(last / "judge") == result(whole.out / "judge")
    assert whole.judge(tmp_path / "last", last) == 0
    (cell,) = json.loads((tmp_path / "last/result.json").read_bytes())["repeats"]
    assert cell["order"] not in (None, 1) and cell["problems"] == []

    # 같은 shard가 끝나 있는 두 폴더를 함께 주면 고르지 않고 멈춘다.
    capsys.readouterr()
    assert whole.judge(tmp_path / "both", broken, last) == 2
    assert "finished twice" in capsys.readouterr().err and not (tmp_path / "both").exists()


# --- 소형 모델: 발산 -------------------------------------------------------------------------


def test_a_branch_that_diverged_is_not_asked(tmp_path, monkeypatch):
    """줄인 세계(context 둘)에서 일반 글을 재는 가지 하나가 발산한다. 판정의 조각 직후와 같게 적는다."""
    place = Place(tmp_path / "place", PAIR)
    folder = place.worlds / WORLD
    folder.mkdir()
    files.write_records(folder, reduce(WORLD, PAIR))
    files.write_checks(folder, {"passed": True, "runnable": True})
    before = json.loads(place.settings("settings", eta="10").read_bytes())
    record = repeating(before, one_cell("s135", 1))
    record["worlds"] = {WORLD: files.world_sha256(folder)}
    runner = shards.Runner(
        settings=save(tmp_path / "settings.json", record), out=tmp_path / "run",
        worlds_dir=place.worlds, general_text=place.text, base_dirs={"s135": str(place.tiny)},
    )  # fmt: skip
    runner.load("s135")
    target = runner.encode(runner.world(WORLD).pieces[f"{WORLD}/c0/p1"])
    original = shards.write_steps

    def write(model, attachment, state, tokens, k, eta, **more):
        eta = 1e39 if tokens == target else eta
        return original(model, attachment, state, tokens, k, eta, **more)

    monkeypatch.setattr(shards, "write_steps", write)
    assert runner.run(WRITE).status == "OK"
    found = branch_metas(runner.out, WRITE)
    metas = {ids.parse_branch_id(name): meta for name, meta in found.items()}
    (dead,) = [name for name, meta in metas.items() if meta["diverged"]]
    assert (dead.context, dead.reading, len(metas)) == (f"{WORLD}/c0", "solo-p1", 10)
    written = answers(runner.out, WRITE)
    skipped = Counter(row["condition"] for row in written if row["not_generated"])
    assert skipped == {"write": 20, "wrong": 20}
    texts = rows.read_rows(results(runner.out, WRITE) / "general_text.jsonl", "general_text")
    (measured,) = {row["branch_id"] for row in texts}
    assert ids.parse_branch_id(measured).context == f"{WORLD}/c4" and len(texts) == 32
    found = counts(runner.out, WRITE)
    assert found["planned"] == {
        "function_check": 2, "generations": 400, "write_steps": 10, "general_text": 64,
        "reconstruction": 10, "restore_check": 4,
    }  # fmt: skip
    assert found["not_done"] == {
        "generations": 40, "general_text": 32, "restore_check": 2, "reconstruction": 1,
    }  # fmt: skip

"""보정, 실행 설정, 판정의 순서와, 모델에 묻기 전에 거부하는 것.

실제 기반의 길(커밋된 설정, 두 기반, 세 판정 세계)을 지어낸 가중치 파일과 가짜 점수로 돈다. 모델은
올리지 않는다. shard는 `Maker`가 손으로 정한 맞힌 수에서 만들고, 관문과 η 고르기와 판정은 실제
채점 프로세스가 한다. 여기서 나온 판정은 SPK-1의 결과가 아니다.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from experiments.p1.spk1.common import codehash, ids, shard
from experiments.p1.spk1.common.shard import Outcome
from experiments.p1.spk1.runner import __main__ as command
from experiments.p1.spk1.runner import plan, pool, stages
from experiments.p1.spk1.toy_world import files
from experiments.p1.spk1.toy_world.__main__ import make_world
from fcl.runtime.remote.codecheck import content_sha256
from tests.p1 import tiny_model
from tests.p1.test_common_shard import _git
from tests.p1.test_judge_files import CAL, FACTS, GPU, LIBRARIES, MAIN, Maker, save
from tests.p1.test_runner_files import Place, save_windows, windows

BASES = ("s135", "s360")
GRID = ["0.01", "0.1", "1", "10", "100"]
SETTINGS = "experiments/p1/spk1/settings"
PASSED, HIGH = (4, 32, 20, 0), (10, 32, 0, 0)  # 조각마다 40문항에서 맞힌 수: 네 조건
BEST = {1: "0.1", 3: "1", 10: "100"}


class Asked(AssertionError):
    """거부해야 하는 실행이 모델을 띄우려고 했다."""


def never(*_, **__):
    raise Asked("a model process was started")


@pytest.fixture(scope="module")
def code(tmp_path_factory) -> Path:
    """지금 작업 트리의 코드를 담은 깨끗한 저장소(문서 둘, 코드, 낱말 목록)."""
    root = tmp_path_factory.mktemp("code") / "repository"
    listed = codehash.git(
        codehash.REPO_ROOT, "ls-files", "-z", "--cached", "--others", "--exclude-standard",
        "--", "fcl", "experiments/p1/spk1", "pyproject.toml", "uv.lock", ".gitignore",
        *codehash.REGISTERED_DOCUMENTS,
    )  # fmt: skip
    for name in sorted(set(listed.decode().split("\0")) - {""}):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(codehash.REPO_ROOT / name, root / name)
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "the code")
    return root


class Real:
    """실제 기반의 실행에 드는 파일. 가중치는 지어낸 bytes이고 tokenizer는 시험용이다."""

    def __init__(self, root: Path, code: Path) -> None:
        self.root, self.code = root, code
        self.worlds = root / "worlds"
        self.folders = {base: root / "models" / base for base in BASES}
        for base, folder in self.folders.items():
            folder.mkdir(parents=True)
            tiny_model.build_tokenizer().save_pretrained(folder)
            (folder / "model.safetensors").write_bytes(f"{base} weights".encode())
        encoders, digests = files.load_tokenizers(self.folders)
        for world in (CAL, *MAIN):
            make_world(root, world, encoders, digests)
        self.text = save_windows(root / "general_text.jsonl", windows())

    def argv(self, name: str, out: Path, *more, **changed) -> list[str]:
        found = {"worlds": self.worlds, "text": self.text, "folders": self.folders, **changed}
        bases = [f"--base-dir={base}={folder}" for base, folder in found["folders"].items()]
        return [
            name, *bases, "--worlds-dir", str(found["worlds"]),
            "--general-text", str(found["text"]), "--out", str(out), *map(str, more),
        ]  # fmt: skip


def here(patch: pytest.MonkeyPatch, code: Path) -> None:
    """실행기가 `code`에서 도는 것처럼 한다. 채점 프로세스는 정말로 거기서 돈다."""
    patch.setattr(codehash, "REPO_ROOT", code)
    patch.setattr(stages, "ROOT", code)
    patch.setattr(stages, "_machine", lambda: {"libraries": LIBRARIES, "gpu": GPU})
    patch.setattr(shard, "_facts", lambda: FACTS)


class Counted(Maker):
    """실행기의 shard처럼 `counts.json`도 있다. 하지 않은 것은 없다."""

    def _body(self, results: Path, base, world, k, eta, **options) -> None:
        super()._body(results, base, world, k, eta, **options)
        phase = self.record["phase"]
        planned = dict(plan.shard_counts(results.parent.name, phase))
        save(results / "counts.json", {"planned": planned, "done": planned, "not_done": {}})


class FakePool:
    """`pool.run`의 자리. 모델 대신 맞힌 수에서 shard를 만든다."""

    def __init__(self, code: Path, scores) -> None:
        self.code, self.scores, self.rounds = code, scores, []

    def __call__(self, job, shards, *, procs, threads):
        maker = Counted(Path(job["settings"]), self.code)
        self.rounds.append(list(shards))
        done = []
        for name in shards:
            one = ids.parse_shard_id(name)
            text = None if one.eta is None else format(one.eta, "g")
            options = self.scores(one, text)
            outcome = maker.shard(
                Path(job["out"]), one.base, one.world, k=one.k, eta=text, **options
            )
            assert isinstance(outcome, Outcome) and outcome.shard_id == name
            done.append({"shard_id": name, "status": outcome.status, "reason": outcome.reason})
        return done

    @property
    def ran(self) -> list[str]:
        return [name for names in self.rounds for name in names]


def scores(high=()):
    """`high`의 기반은 바닥이 높아 관문에 걸린다. 나머지는 k마다 `BEST`의 η가 가장 낫다."""

    def of(one: ids.Shard, eta: str | None) -> dict:
        if one.world is None:
            return {}
        if one.kind == "control":
            return {"counts": HIGH if one.base in high else PASSED}
        return {"counts": (4, 32, 30 if eta == BEST[one.k] else 20, 0)}

    return of


class Calibrated:
    """보정 단계를 명령줄로 끝까지 돈 것."""

    def __init__(self, real: Real, root: Path, high=()) -> None:
        self.real, self.out = real, root / "run"
        with pytest.MonkeyPatch.context() as patch:
            here(patch, real.code)
            self.pool = FakePool(real.code, scores(high))
            patch.setattr(pool, "run", self.pool)
            made = real.argv("settings", root / "settings", "--phase", "calibration")
            assert command.main(made) == 0
            self.settings = root / "settings/settings-calibration.json"
            self.code = command.main(
                real.argv("calibrate", self.out, "--settings", self.settings)
            )
        self.stage = json.loads((self.out / "stage.json").read_bytes())
        self.file = self.out / "calibration.json"

    def judgement_settings(self, out: Path, *more) -> int:
        """`settings --phase judgement`의 종료 코드."""
        return command.main(
            self.real.argv(
                "settings", out, "--phase", "judgement", "--settings", self.settings,
                "--calibration", self.file, *more,
            )
        )  # fmt: skip


@pytest.fixture(scope="module")
def real(tmp_path_factory, code) -> Real:
    return Real(tmp_path_factory.mktemp("real"), code)


@pytest.fixture(scope="module")
def passed(real, tmp_path_factory) -> Calibrated:
    return Calibrated(real, tmp_path_factory.mktemp("passed"))


@pytest.fixture(scope="module")
def one_stopped(real, tmp_path_factory) -> Calibrated:
    return Calibrated(real, tmp_path_factory.mktemp("stopped"), high=["s360"])


@pytest.fixture
def elsewhere(real, monkeypatch) -> Real:
    """모델 프로세스를 띄우면 실패하는 자리."""
    here(monkeypatch, real.code)
    monkeypatch.setattr(pool, "run", never)
    return real


# --- 보정 --------------------------------------------------------------------------------


def names(base: str, k: int, etas) -> list[str]:
    return [ids.shard_id(base, CAL, kind="write", k=k, eta=float(eta)) for eta in etas]


def test_the_step_sizes_are_run_until_the_rule_ends(passed):
    assert passed.code == 0 and passed.stage["stopped_at_gate"] == []
    first, second, *later = passed.pool.rounds
    # base와 ctx가 먼저다. 쓰기는 관문을 본 뒤에 시작한다.
    assert first == [name for base in BASES for name in plan.base_shards(base, [CAL])]
    assert second == [name for b in BASES for k in (1, 3, 10) for name in names(b, k, GRID)]
    # k = 10은 100이 가장 나아 1000을 먼저 돌고, 그 뒤에 좁혀 본다.
    assert later == [
        [name for b in BASES for name in (
            *names(b, 1, ["0.03", "0.3"]), *names(b, 3, ["0.3", "3"]), *names(b, 10, ["1000"]))],
        [name for b in BASES for name in names(b, 10, ["30", "300"])],
    ]  # fmt: skip
    record = json.loads(passed.file.read_bytes())
    for base in BASES:
        for k, best in BEST.items():
            found = record["bases"][base]["k"][str(k)]
            assert found["chosen"] == best and found["to_run"] == []
            assert len(found["candidates"]) == (8 if k == 10 else 7)  # 모든 후보의 결과
    assert passed.stage["counts_as_evidence"] is True and passed.stage["note"] is None
    assert passed.stage["committed_settings"] == "보정 단계라 보지 않는다"


def test_the_judgement_settings_take_the_chosen_step_sizes(passed, elsewhere, tmp_path):
    assert passed.judgement_settings(tmp_path / "set") == 0
    record = json.loads((tmp_path / "set/settings-judgement.json").read_bytes())
    payload = (tmp_path / "set/calibration.json").read_bytes()
    assert payload == passed.file.read_bytes()
    assert record["calibration_sha256"] == hashlib.sha256(payload).hexdigest()
    assert record["eta"] == dict.fromkeys(BASES, {"1": "0.1", "3": "1", "10": "100"})
    assert list(record["worlds"]) == list(MAIN) and record["k"] == [1, 3, 10]
    assert record["bases"]["s360"]["files"].keys() >= {"model.safetensors", "tokenizer.json"}


def test_a_base_stopped_at_the_gate_is_not_written(one_stopped, elsewhere, tmp_path, capsys):
    assert one_stopped.code == 0 and one_stopped.stage["stopped_at_gate"] == ["s360"]
    written = [n for n in one_stopped.pool.ran if ids.parse_shard_id(n).kind == "write"]
    assert written and {ids.parse_shard_id(name).base for name in written} == {"s135"}
    found = json.loads(one_stopped.file.read_bytes())["bases"]["s360"]
    assert found["gate"]["conditions"] == ["바닥이 높다"] and found["k"] == {}

    assert one_stopped.judgement_settings(tmp_path / "set") == 0
    path = tmp_path / "set/settings-judgement.json"
    record = json.loads(path.read_bytes())
    assert record["eta"]["s360"] == "보정 단계에서 걸림"
    assert record["eta"]["s135"] == {"1": "0.1", "3": "1", "10": "100"}
    capsys.readouterr()
    argv = elsewhere.argv("judge", tmp_path / "run", "--settings", path, "--bases", "s360")
    assert command.main(argv) == 2
    assert "보정 단계에서 걸림" in capsys.readouterr().err
    assert command.main(["plan", "--settings", str(path)]) == 0
    shown = json.loads(capsys.readouterr().out)["judgement"]
    assert shown["shard_count"] == 13 and shown["counts"]["generations"] == 56400


def test_the_judgement_settings_are_not_made_with_another_code(
    passed, real, tmp_path, monkeypatch, capsys
):
    """보정한 뒤에 코드 경로의 파일 하나를 고쳐 커밋했다. 알리고 넘어가지 않는다."""
    root = tmp_path / "code"
    shutil.copytree(real.code, root)
    here(monkeypatch, root)
    assert passed.judgement_settings(tmp_path / "same") == 0
    with open(root / "experiments/p1/spk1/runner/plan.py", "a", encoding="utf-8") as handle:
        handle.write("# a change\n")
    commit(root)
    capsys.readouterr()
    assert passed.judgement_settings(tmp_path / "set") == 2
    error = capsys.readouterr().err
    assert "보정 결과의 코드 경로의 내용 hash이(가) 설정에 등록한 것과 다르다" in error
    assert not (tmp_path / "set").exists()


def _twice(found: dict) -> None:
    listed = found["bases"]["s135"]["k"]["1"]["candidates"]
    listed.append(dict(listed[0]))


@pytest.mark.parametrize(
    "change, why",
    [
        (_twice, "의 결과가 2번 있다"),
        (lambda found: found["write_settings"].update(norm_clip=2.0), "보정 결과의 쓰기 설정"),
        (lambda found: found["models"]["s360"].update(files={}), "보정 결과의 s360의 파일"),
    ],
)
def test_the_judgement_settings_are_not_made_from_a_changed_calibration(
    change, why, passed, elsewhere, tmp_path, capsys
):
    found = json.loads(passed.file.read_bytes())
    change(found)
    other = save(tmp_path / "calibration.json", found)
    assert passed.judgement_settings(tmp_path / "set", "--calibration", other) == 2
    assert why in capsys.readouterr().err and not (tmp_path / "set").exists()


def test_two_stopped_bases_leave_nothing_to_judge(real, elsewhere, tmp_path, capsys):
    both = Calibrated(real, tmp_path / "both", high=BASES)
    assert both.code == 0 and both.stage["stopped_at_gate"] == list(BASES)
    assert [ids.parse_shard_id(name).kind for name in both.pool.ran] == [
        "general-text", "control",
    ] * 2  # fmt: skip
    capsys.readouterr()
    assert both.judgement_settings(tmp_path / "set") == 2
    assert "every base was stopped" in capsys.readouterr().err
    assert not (tmp_path / "set").exists()  # 설정이 없으면 판정 단계도 없다


def test_an_invalid_shard_stops_the_calibration(real, tmp_path, monkeypatch, capsys):
    here(monkeypatch, real.code)

    def broken(one, eta):
        return {"invalid": "it failed"} if one.kind == "control" and one.base == "s360" else {}

    fake = FakePool(real.code, broken)
    monkeypatch.setattr(pool, "run", fake)
    assert command.main(real.argv("settings", tmp_path / "s", "--phase", "calibration")) == 0
    argv = real.argv("calibrate", tmp_path / "run", "--settings",
                     tmp_path / "s/settings-calibration.json")  # fmt: skip
    assert command.main(argv) == 1
    assert len(fake.rounds) == 1 and not (tmp_path / "run/calibration.json").exists()
    assert "it failed" in json.loads((tmp_path / "run/stage.json").read_bytes())["failed"][0]


def test_a_registered_run_needs_a_gpu(real, monkeypatch, tmp_path, capsys):
    """GPU가 없는 곳에서는 실제 기반의 설정을 만들 수 없다."""
    here(monkeypatch, real.code)
    monkeypatch.setattr(stages, "_machine", lambda: {"libraries": LIBRARIES, "gpu": None})
    argv = real.argv("settings", tmp_path / "s", "--phase", "calibration")
    assert command.main(argv) == 2 and "gpu" in capsys.readouterr().err


# --- 판정 단계: 커밋된 설정 ------------------------------------------------------------------


def commit_settings(calibrated: Calibrated, root: Path) -> Path:
    """설정과 보정 결과를 함께 커밋한 저장소."""
    with pytest.MonkeyPatch.context() as patch:
        here(patch, calibrated.real.code)
        assert calibrated.judgement_settings(root / "set") == 0
    shutil.copytree(calibrated.real.code, root / "code")
    shutil.copytree(root / "set", root / "code" / SETTINGS)
    commit(root / "code")
    return root / "code"


@pytest.fixture(scope="module")
def committed(passed, tmp_path_factory) -> Path:
    return commit_settings(passed, tmp_path_factory.mktemp("committed"))


def commit(root: Path) -> None:
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "a change")


@pytest.fixture
def judging(committed, real, tmp_path, monkeypatch):
    """(고쳐도 되는 저장소 사본, `judge`를 부르는 함수)."""
    root = tmp_path / "repository"
    shutil.copytree(committed, root)
    here(monkeypatch, root)
    monkeypatch.setattr(pool, "run", never)

    def call(capsys, *more, **changed) -> tuple[int, str]:
        path = changed.pop("settings", root / SETTINGS / "settings-judgement.json")
        out = tmp_path / "run"
        capsys.readouterr()
        code = command.main(real.argv("judge", out, "--settings", path, *more, **changed))
        assert not list(out.rglob("counts.json")) and not list(out.glob("spk1_*"))
        return code, capsys.readouterr().err

    return root, call


def test_the_committed_settings_are_run_and_judged(committed, real, tmp_path, monkeypatch):
    here(monkeypatch, committed)
    fake = FakePool(committed, lambda one, eta: {})
    monkeypatch.setattr(pool, "run", fake)
    path = committed / SETTINGS / "settings-judgement.json"
    assert command.main(real.argv("judge", tmp_path / "run", "--settings", path)) == 0
    assert len(fake.ran) == 26 and fake.ran == plan.judgement_shards(BASES, MAIN, [1, 3, 10])
    result = json.loads((tmp_path / "run/judge/result.json").read_bytes())
    assert result["counts_as_evidence"] is True and result["problems"] == []
    assert [cell["problems"] for cell in result["cells"]] == [[]] * 6
    assert {c["eta"] for c in result["cells"]} == {"0.1", "1", "100"}
    stage = json.loads((tmp_path / "run/stage.json").read_bytes())
    assert stage["committed_settings"] == "커밋된 파일과 같다" and stage["scored"] is True


@pytest.mark.parametrize("given", [BASES, ("s135",)])
def test_the_judgement_needs_the_folder_of_the_stopped_base_too(
    given, one_stopped, real, tmp_path, monkeypatch
):
    """s360은 관문에 걸려 돌지 않는다. 그 폴더가 있으면 채점에 건네고, 없으면 채점하지 않는다."""
    root = commit_settings(one_stopped, tmp_path)
    here(monkeypatch, root)
    fake, asked = FakePool(root, lambda one, eta: {}), []
    monkeypatch.setattr(pool, "run", fake)
    original = pool.judge
    monkeypatch.setattr(pool, "judge", lambda *argv: asked.append(argv) or original(*argv))
    folders = {base: real.folders[base] for base in given}
    path, out = root / SETTINGS / "settings-judgement.json", tmp_path / "run"
    assert command.main(real.argv("judge", out, "--settings", path, folders=folders)) == 0
    assert fake.ran == plan.judgement_shards(["s135"], MAIN, [1, 3, 10])
    stage = json.loads((out / "stage.json").read_bytes())
    assert stage["finished_shards"] == 13 and stage["failed"] == stage["remaining"] == []
    if given == BASES:
        (argv,) = asked
        weights = [one for one in argv if one.startswith("--weights")]
        assert weights == [f"--weights={base}={real.folders[base]}" for base in BASES]
        assert stage["scored"] is True and (out / "judge/result.json").is_file()
    else:
        assert asked == [] and not (out / "judge").exists() and stage["scored"] is False
        assert "--base-dir" in stage["note"] and stage["note"].endswith("채점하지 않았다: s360")


def test_settings_outside_a_commit_are_refused(judging, tmp_path, capsys):
    root, call = judging
    folder = tmp_path / "outside"
    shutil.copytree(root / SETTINGS, folder)
    code, error = call(capsys, settings=folder / "settings-judgement.json")
    assert code == 2 and "outside the code folder" in error
    new = root / SETTINGS / "new"
    shutil.copytree(folder, new)
    code, error = call(capsys, settings=new / "settings-judgement.json")
    assert code == 2 and "is not tracked" in error


@pytest.mark.parametrize("name", ["settings-judgement.json", "calibration.json"])
def test_a_file_that_changed_after_its_commit_is_refused(name, judging, capsys):
    root, call = judging
    path = root / SETTINGS / name
    path.write_bytes(path.read_bytes() + b"\n")
    code, error = call(capsys)
    assert code == 2 and f"{SETTINGS}/{name} differs from HEAD" in error


def test_the_calibration_is_committed_with_the_settings(judging, capsys):
    root, call = judging
    _git(root, "rm", "-q", "--cached", f"{SETTINGS}/calibration.json")
    _git(root, "commit", "-q", "-m", "only the settings")
    code, error = call(capsys)
    assert code == 2 and "calibration.json is not tracked" in error


def test_another_step_size_than_the_calibration_gives_is_refused(judging, capsys):
    root, call = judging
    path = root / SETTINGS / "settings-judgement.json"
    record = json.loads(path.read_bytes())
    record["eta"]["s135"]["3"] = "3"
    save(path, record)
    commit(root)
    code, error = call(capsys)
    assert code == 2 and "s135: the calibration gives" in error and "differs from HEAD" not in error


REGISTERED = {
    "criteria.md": "criteria.md이(가) 설정에 등록한 것과 다르다",
    "toy_world_spec.md": "toy_world_spec.md이(가) 설정에 등록한 것과 다르다",
    "runner/plan.py": "코드 경로의 내용 hash이(가) 설정에 등록한 것과 다르다",
}


@pytest.mark.parametrize("name", REGISTERED)
def test_a_registered_file_of_the_repository_that_changed_is_refused(name, judging, capsys):
    """작업 트리는 깨끗하다. 설정을 커밋한 뒤의 다른 커밋이 고쳤다."""
    root, call = judging
    with open(root / "experiments/p1/spk1" / name, "a", encoding="utf-8") as handle:
        handle.write("# a change\n")
    commit(root)
    code, error = call(capsys)
    assert code == 2 and REGISTERED[name] in error and "작업 트리" not in error


def test_another_world_text_or_weights_are_refused(judging, real, tmp_path, capsys):
    _, call = judging
    worlds = tmp_path / "worlds"
    shutil.copytree(real.worlds, worlds)
    with open(worlds / MAIN[2] / "pieces.jsonl", "a", encoding="utf-8") as handle:
        handle.write("\n")
    code, error = call(capsys, worlds=worlds)
    assert code == 2 and f"세계 {MAIN[2]}이(가)" in error
    text = save_windows(tmp_path / "text.jsonl", windows(words=401))
    code, error = call(capsys, text=text)
    assert code == 2 and "일반 글이(가)" in error
    folder = tmp_path / "s360"
    shutil.copytree(real.folders["s360"], folder)
    (folder / "model.safetensors").write_bytes(b"other weights")
    code, error = call(capsys, folders={**real.folders, "s360": folder})
    assert code == 2 and "s360의 가중치와 tokenizer 파일이(가)" in error


@pytest.mark.parametrize("name, what", [("gpu", "GPU"), ("libraries", "라이브러리 판본")])
def test_another_machine_than_the_registered_one_is_refused(
    name, what, judging, monkeypatch, capsys
):
    """돌린 뒤에 채점이 모두 INVALID로 보게 될 실행을 시작하지 않는다."""
    _, call = judging
    machine = {"libraries": LIBRARIES, "gpu": GPU}
    other = {"libraries": {**LIBRARIES, "torch": "2.0.0"}, "gpu": "Another GPU"}
    monkeypatch.setattr(stages, "_machine", lambda: {**machine, name: other[name]})
    code, error = call(capsys)
    assert code == 2 and f"{what}이(가) 설정에 등록한 것과 다르다" in error


def test_a_changed_tracked_file_is_refused(judging, capsys):
    """설정과 무관한 문서라도 그렇다."""
    root, call = judging
    with open(root / "experiments/p1/spk1/README.md", "a", encoding="utf-8") as handle:
        handle.write("a change\n")
    code, error = call(capsys)
    assert code == 2 and "추적 파일이 바뀐 작업 트리다" in error


def test_the_calibration_refuses_a_changed_tree_too(passed, judging, real, tmp_path, capsys):
    root, _ = judging
    (root / ".gitignore").write_text("a change\n")
    argv = real.argv("calibrate", tmp_path / "again", "--settings", passed.settings)
    assert command.main(argv) == 2
    assert "추적 파일이 바뀐 작업 트리다" in capsys.readouterr().err


def synced(root: Path, folder: Path) -> Path:
    """`.git` 없이 추적 파일과 SYNC.json만 있는 폴더."""
    names = codehash.git(root, "ls-files", "-z").decode().split("\0")[:-1]
    for name in names:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / name, folder / name)
    found = {name: hashlib.sha256((folder / name).read_bytes()).hexdigest() for name in names}
    record = {"commit": "a" * 40, "content_sha256": content_sha256(found, {}), "files": found,
              "links": {}}  # fmt: skip
    save(folder / "SYNC.json", record)
    return folder


def test_a_synced_folder_is_read_from_its_record(judging, tmp_path, monkeypatch, capsys):
    """인스턴스의 코드 폴더에는 `.git`이 없고 SYNC.json이 있다."""
    root, call = judging
    folder = synced(root, tmp_path / "synced")
    monkeypatch.setattr(codehash, "REPO_ROOT", folder)
    monkeypatch.setattr(stages, "ROOT", folder)
    path = folder / SETTINGS / "settings-judgement.json"
    assert stages.tree_problems(folder) == []
    with pytest.raises(Asked):  # 모든 대조를 지나 자식을 띄우는 데까지 간다
        call(capsys, settings=path)
    path.write_bytes(path.read_bytes() + b"\n")
    code, error = call(capsys, settings=path)
    assert code == 2 and "differs from the synced commit" in error and "작업 트리" in error


# --- 단계와 인자 ----------------------------------------------------------------------------


def test_the_judgement_needs_complete_settings(passed, judging, tmp_path, capsys):
    root, call = judging
    code, error = call(capsys, settings=passed.settings)
    assert code == 2 and "calibration phase, not judgement" in error
    record = json.loads((root / SETTINGS / "settings-judgement.json").read_bytes())
    for key, value in (("eta", None), ("calibration_sha256", None), ("gpu", None)):
        path = save(tmp_path / f"{key}.json", {**record, key: value})
        code, error = call(capsys, "--calibration", passed.file, settings=path)
        assert code == 2 and key in error
    code, error = call(capsys, settings=save(tmp_path / "part.json", {"phase": "judgement"}))
    assert code == 2 and "exactly the keys" in error
    with pytest.raises(SystemExit) as stopped:
        command.main(["judge", "--worlds-dir", "w", "--general-text", "t"])
    assert stopped.value.code == 2


@pytest.mark.parametrize("seed", [2000, 2002, 2003, 2019, 1001])
def test_the_calibration_refuses_every_other_world(seed, passed, elsewhere, tmp_path, capsys):
    argv = elsewhere.argv("calibrate", tmp_path / "run", "--settings", passed.settings,
                          "--world-seeds", seed)  # fmt: skip
    assert command.main(argv) == 2
    assert f"world_seed {seed} is not a world of the calibration" in capsys.readouterr().err
    assert not (tmp_path / "run").exists()


@pytest.mark.parametrize("seed, why", [(2003, "뒤 라운드"), (2019, "뒤 라운드"), (1000, "not a")])
def test_the_judgement_refuses_the_repeat_worlds(seed, why, judging, capsys):
    _, call = judging
    code, error = call(capsys, "--world-seeds", seed)
    assert code == 2 and why in error


def test_the_batch_of_the_settings_is_not_changed_by_an_argument(judging, capsys):
    _, call = judging
    code, error = call(capsys, "--aux-batch", 8)
    assert code == 2 and "--aux-batch" in error


def test_a_shard_that_is_not_in_the_plan_is_an_error(judging, passed, tmp_path, capsys):
    _, call = judging
    for name in ("spk1_s135_toy1-main-2003_control", "spk1_s135_toy1-main-2000_write_k2", "x"):
        code, error = call(capsys, "--shards", name)
        assert code == 2 and "is not in the plan" in error
    argv = passed.real.argv("calibrate", tmp_path / "cal", "--settings", passed.settings)
    asked = names("s135", 1, ["0.5"])
    assert command.main([*argv, "--shards", *asked]) == 2


def test_a_rehearsal_has_only_the_tiny_model(real, elsewhere, tmp_path, capsys):
    argv = ["--phase", "calibration", "--worlds-dir", str(real.worlds),
            "--general-text", str(real.text), "--out", str(tmp_path / "s")]  # fmt: skip
    tiny = f"tiny={real.folders['s135']}"
    for given in (
        ["--rehearsal", "--base-dir", f"s135={real.folders['s135']}"],
        ["--rehearsal", "--base-dir", tiny, "--base-dir", f"s360={real.folders['s360']}"],
        ["--rehearsal", "--base-dir", tiny, "--bases", "s135"],
        ["--base-dir", tiny],
    ):
        assert command.main(["settings", *argv, *given]) == 2
        assert "tiny" in capsys.readouterr().err
    assert not (tmp_path / "s").exists()


# --- 리허설의 길 ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def tiny(tmp_path_factory) -> Place:
    return Place(tmp_path_factory.mktemp("tiny"))


def test_a_rehearsal_says_which_check_it_skipped(tiny, tmp_path, monkeypatch, capsys):
    """커밋하지 않은 설정으로도 돈다. 관문에 걸린 뒤의 길로 간다고 적는다."""
    monkeypatch.setattr(shard, "_facts", lambda: FACTS)
    monkeypatch.setattr(stages, "_machine", lambda: {"libraries": LIBRARIES, "gpu": GPU})
    fake = FakePool(codehash.REPO_ROOT, scores(high=["s135"]))
    monkeypatch.setattr(pool, "run", fake)
    assert command.main(tiny.argv("settings", tmp_path / "s", "--phase", "calibration")) == 0
    path = tmp_path / "s/settings-calibration.json"
    assert command.main(tiny.argv("calibrate", tmp_path / "run", "--settings", path)) == 0
    stage = json.loads((tmp_path / "run/stage.json").read_bytes())
    assert stage["counts_as_evidence"] is False and stage["stopped_at_gate"] == ["s135"]
    assert stage["note"] == "리허설이라 관문 뒤의 경로도 돈다"
    assert stage["committed_settings"] == "리허설이라 건너뛰었다"
    assert stage["bases"]["s135"]["gate"]["conditions"] == ["바닥이 높다"]
    assert [n for n in fake.ran if ids.parse_shard_id(n).kind == "write"]
    given = ["--phase", "judgement", "--settings", path, "--calibration",
             tmp_path / "run/calibration.json", "--world-seeds", 2000, "--k", 3]  # fmt: skip
    assert command.main(tiny.argv("settings", tmp_path / "j", *given)) == 0
    record = json.loads((tmp_path / "j/settings-judgement.json").read_bytes())
    assert record["rehearsal"] is True and record["eta"] == {"s135": {"3": "1"}}
    assert list(record["worlds"]) == [MAIN[0]]


def test_a_world_that_its_seed_does_not_make_is_refused(tiny, tmp_path, monkeypatch, capsys):
    """세계의 hash가 설정과 같아도, 같은 seed로 다시 만든 세계와 다르면 돌지 않는다."""
    monkeypatch.setattr(pool, "run", never)
    worlds = tmp_path / "worlds"
    shutil.copytree(tiny.worlds, worlds)
    path = worlds / MAIN[0] / "pieces.jsonl"
    text = path.read_text(encoding="utf-8")
    changed = text.replace("cloak", "scarf", 1)
    assert changed != text
    path.write_text(changed, encoding="utf-8")
    place = Place.__new__(Place)
    place.__dict__.update(tiny.__dict__, root=tmp_path, worlds=worlds)
    settings = place.settings("settings")
    assert command.main(place.argv("judge", tmp_path / "run", "--settings", settings)) == 2
    assert f"다시 만든 세계 {MAIN[0]}이(가)" in capsys.readouterr().err
    assert [p.name for p in (tmp_path / "run").iterdir()] == []


def test_a_short_window_is_refused_before_the_model(tiny, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(pool, "run", never)
    place = Place.__new__(Place)
    place.__dict__.update(tiny.__dict__, root=tmp_path)
    place.text = save_windows(tmp_path / "text.jsonl", windows(words=10))
    settings = place.settings("settings")
    assert command.main(place.argv("judge", tmp_path / "run", "--settings", settings)) == 2
    assert "at least 256" in capsys.readouterr().err


def test_the_results_go_to_the_folder_of_the_remote_job(tmp_path, monkeypatch):
    monkeypatch.delenv("FCL_RESULTS_DIR", raising=False)
    with pytest.raises(stages.Refused, match="FCL_RESULTS_DIR"):
        stages.output_folder(None)
    monkeypatch.setenv("FCL_RESULTS_DIR", str(tmp_path / "results/run-2/results"))
    out, root, run, inside = stages.output_folder(None)
    assert (out, root, run, inside) == (
        tmp_path / "results/run-2/results", tmp_path / "results", "run-2", "results",
    )  # fmt: skip
    out, root, run, inside = stages.output_folder(str(tmp_path / "here"))
    assert (out, root, run, inside) == (tmp_path / "here", tmp_path, "here", "")


def test_the_scoring_process_does_not_load_a_model(code):
    line = (
        "import sys; from experiments.p1.spk1.judge import __main__;"
        "sys.exit('torch' in sys.modules or 'transformers' in sys.modules)"
    )
    assert subprocess.run([pool.JUDGE[0], "-c", line], cwd=code).returncode == 0

"""보정, 실행 설정, 판정의 순서와, 모델에 묻기 전에 거부하는 것.

실제 기반의 길(커밋된 설정, 두 기반, 세 판정 세계)을 지어낸 가중치 파일과 가짜 점수로 돈다. 모델은
올리지 않는다. shard는 `Maker`가 손으로 정한 맞힌 수에서 만들고, 관문과 η 고르기와 판정은 실제
채점 프로세스가 한다. 여기서 나온 판정은 SPK-1의 결과가 아니다. 등록한 기반 파일의 sha256은 시험마다
지어낸 파일의 것으로 바꿔 둔다(`here`). 등록 값 그대로인 시험은 그 바꿔치기를 되돌린다.
"""

from __future__ import annotations

import dataclasses
import functools
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from experiments.p1.spk1.common import codehash, ids, shard
from experiments.p1.spk1.common.shard import Outcome
from experiments.p1.spk1.runner import __main__ as command
from experiments.p1.spk1.runner import plan, pool, stages
from experiments.p1.spk1.toy_world import files
from experiments.p1.spk1.toy_world.__main__ import make_world
from fcl.runtime import facts
from fcl.runtime.remote.codecheck import content_sha256
from tests.p1 import tiny_model
from tests.p1.test_common_shard import _git
from tests.p1.test_judge_files import CAL, FACTS, GPU, LIBRARIES, MAIN, Maker, save
from tests.p1.test_judge_tables import README
from tests.p1.test_runner_files import Place, save_windows, windows
from tests.p1.test_world_common import table

BASES = ("s135", "s360")
GRID = ["0.01", "0.1", "1", "10", "100"]
SETTINGS = "experiments/p1/spk1/settings"
PASSED, HIGH = (4, 32, 20, 0), (10, 32, 0, 0)  # 조각마다 40문항에서 맞힌 수: 네 조건
BEST = {1: "0.1", 3: "1", 10: "100"}
# 파일 -> (135M, 360M)의 sha256. README.md 7절 「등록한 기반 파일」의 값을 코드가 아니라 글자로 적었다.
REGISTERED_FILES = {
    "config.json": (
        "8eb740e8bbe4cff95ea7b4588d17a2432deb16e8075bc5828ff7ba9be94d982a",
        "224f72354f10d617a359cc82ad15a3c96e866b9b2ffadb81997eeea9e88e22ee",
    ),
    "generation_config.json": (
        "87b916edaaab66b3899b9d0dd0752727dff6666686da0504d89ae0a6e055a013",
        "87b916edaaab66b3899b9d0dd0752727dff6666686da0504d89ae0a6e055a013",
    ),
    "model.safetensors": (
        "5af571cbf074e6d21a03528d2330792e532ca608f24ac70a143f6b369968ab8c",
        "e6bffe7435d7ddc10fd3b9a9efd429dafbacb1cb17015fb5562664e7532bf86e",
    ),
    "special_tokens_map.json": (
        "2b7379f3ae813529281a5c602bc5a11c1d4e0a99107aaa597fe936c1e813ca52",
        "2b7379f3ae813529281a5c602bc5a11c1d4e0a99107aaa597fe936c1e813ca52",
    ),
    "tokenizer.json": (
        "9ca9acddb6525a194ec8ac7a87f24fbba7232a9a15ffa1af0c1224fcd888e47c",
        "9ca9acddb6525a194ec8ac7a87f24fbba7232a9a15ffa1af0c1224fcd888e47c",
    ),
    "tokenizer_config.json": (
        "4ec77d44f62efeb38d7e044a1db318f6a939438425312dfa333b8382dbad98df",
        "4ec77d44f62efeb38d7e044a1db318f6a939438425312dfa333b8382dbad98df",
    ),
}
ORIGINAL_BASES = ids.BASES  # 바꿔치기하지 않은 등록 값
ORIGINAL_MACHINE = stages._machine  # 바꿔치기하지 않은 것
WRONG_SHARDS = "누적 판독의 틀린 조각"


class Asked(AssertionError):
    """거부해야 하는 실행이 모델을 띄우려고 했다."""


def never(*_, **__):
    raise Asked("a model process was started")


@pytest.fixture(scope="module")
def code(tmp_path_factory) -> Path:
    """지금 작업 트리의 코드를 담은 깨끗한 저장소(문서 둘, 코드, 낱말 목록).

    채점 프로세스는 이 저장소에서 돌며 등록한 기반 파일의 sha256을 여기의 common/ids.py에서 읽는다.
    그래서 거기에 적힌 값도 지어낸 파일의 것으로 바꿔 둔다.
    """
    root = tmp_path_factory.mktemp("code") / "repository"
    listed = codehash.git(
        codehash.REPO_ROOT, "ls-files", "-z", "--cached", "--others", "--exclude-standard",
        "--", "fcl", "experiments/p1/spk1", "pyproject.toml", "uv.lock", ".gitignore",
        *codehash.REGISTERED_DOCUMENTS,
    )  # fmt: skip
    for name in sorted(set(listed.decode().split("\0")) - {""}):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(codehash.REPO_ROOT / name, root / name)
    path = root / "experiments/p1/spk1/common/ids.py"
    text = path.read_text(encoding="utf-8")
    for name, listed in REGISTERED_FILES.items():
        for base, registered in zip(BASES, listed, strict=True):
            text = text.replace(registered, fake_digests()[base][name])
    path.write_text(text, encoding="utf-8")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "the code")
    return root


@functools.lru_cache(maxsize=1)
def fake_files() -> dict[str, dict[str, bytes]]:
    """기반 -> 모델 폴더의 파일. 가중치와 config는 지어낸 bytes이고 tokenizer는 시험용이다."""
    with tempfile.TemporaryDirectory() as folder:
        tiny_model.build_tokenizer().save_pretrained(folder)
        shared = {path.name: path.read_bytes() for path in Path(folder).iterdir()}
    shared |= {"config.json": b'{"model_type": "llama"}', "generation_config.json": b"{}"}
    return {base: {**shared, "model.safetensors": f"{base} weights".encode()} for base in BASES}


def fake_digests() -> dict[str, dict[str, str]]:
    return {
        base: {name: hashlib.sha256(payload).hexdigest() for name, payload in found.items()}
        for base, found in fake_files().items()
    }


def digests(folder: Path) -> dict[str, str]:
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in folder.iterdir()}


def register(patch: pytest.MonkeyPatch, files_of: dict[str, dict[str, str]]) -> None:
    """`files_of`(기반 -> 파일의 sha256)에서 등록한 이름의 값을 등록 값으로 바꿔 둔다."""
    changed = {
        base: dataclasses.replace(one, files={name: files_of[base][name] for name in one.files})
        for base, one in ORIGINAL_BASES.items()
    }
    patch.setattr(ids, "BASES", changed)


class Real:
    """실제 기반의 실행에 드는 파일. 가중치는 지어낸 bytes이고 tokenizer는 시험용이다."""

    def __init__(self, root: Path, code: Path) -> None:
        self.root, self.code = root, code
        self.worlds = root / "worlds"
        self.folders = {base: root / "models" / base for base in BASES}
        for base, folder in self.folders.items():
            folder.mkdir(parents=True)
            for name, payload in fake_files()[base].items():
                (folder / name).write_bytes(payload)
        tokenizers = files.load_tokenizers(self.folders)
        for world in (CAL, *MAIN):
            make_world(root, world, *tokenizers)
        self.text = save_windows(root / "general_text.jsonl", windows())

    def argv(self, name: str, out: Path, *more, **changed) -> list[str]:
        found = {"worlds": self.worlds, "text": self.text, "folders": self.folders, **changed}
        bases = [f"--base-dir={base}={folder}" for base, folder in found["folders"].items()]
        return [
            name, *bases, "--worlds-dir", str(found["worlds"]),
            "--general-text", str(found["text"]), "--out", str(out), *map(str, more),
        ]  # fmt: skip


def here(patch: pytest.MonkeyPatch, code: Path) -> None:
    """실행기가 `code`에서 도는 것처럼 하고, 지어낸 기반 파일을 등록한 것으로 한다.

    채점 프로세스는 정말로 `code`에서 돌고, 거기에는 지어낸 파일의 값이 등록 값으로 적혀 있다.
    """
    patch.setattr(codehash, "REPO_ROOT", code)
    patch.setattr(stages, "ROOT", code)
    patch.setattr(stages, "_machine", lambda: {"libraries": LIBRARIES, "gpu": GPU})
    patch.setattr(shard, "_facts", lambda: FACTS)
    register(patch, fake_digests())


class Counted(Maker):
    """실행기의 shard처럼 `counts.json`도 있다. 발산은 없고, `skip`개의 묶음을 뺐다고 적는다."""

    skip = 0

    def _body(self, results: Path, base, world, k, eta, **options) -> None:
        super()._body(results, base, world, k, eta, **options)
        phase = self.record["phase"]
        planned = dict(plan.shard_counts(results.parent.name, phase, skip=self.skip))
        record = {"planned": planned, "done": planned, "not_done": {}}
        save(results / "counts.json", {**record, "not_run": list(plan.SKIP_ORDER[: self.skip])})


class FakePool:
    """`pool.run`의 자리. 모델 대신 맞힌 수에서 shard를 만든다."""

    def __init__(self, code: Path, scores) -> None:
        self.code, self.scores, self.rounds = code, scores, []

    def __call__(self, job, shards, *, procs, threads):
        maker = Counted(Path(job["settings"]), self.code)
        maker.skip = job["skip"]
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


class Cut(FakePool):
    """둘째 묶음(쓰기)에서 shard 셋을 끝낸 뒤 자식이 죽는다."""

    def __call__(self, job, shards, **more):
        if not self.rounds:
            return super().__call__(job, shards, **more)
        super().__call__(job, shards[:3], **more)
        raise pool.ChildDied("a model process ended")


def test_a_calibration_that_was_cut_and_resumed_counts_every_shard_of_its_folder(
    passed, elsewhere, tmp_path, monkeypatch, capsys
):
    """끊기지 않은 보정(`passed`)과 셈이 같고, 보정 결과는 byte까지 같다."""
    given = "--settings", passed.settings
    monkeypatch.setattr(pool, "run", Cut(elsewhere.code, scores()))
    assert command.main(elsewhere.argv("calibrate", tmp_path / "run-1", *given)) == 1
    assert not (tmp_path / "run-1/stage.json").exists()
    fake = FakePool(elsewhere.code, scores())
    monkeypatch.setattr(pool, "run", fake)
    out = tmp_path / "run-2"
    capsys.readouterr()
    resumed = elsewhere.argv("calibrate", out, *given, "--resume-run", "run-1")
    assert command.main(resumed) == 0
    copied = json.loads(capsys.readouterr().out.splitlines()[0])["copied"]
    assert [one for one in copied if "_write_" in one]
    assert set(copied) - set(fake.ran)  # 옮겨 온 쓰기 shard는 다시 부르지 않는다
    assert (out / "calibration.json").read_bytes() == passed.file.read_bytes()
    stage = json.loads((out / "stage.json").read_bytes())
    for name in ("finished_shards", "planned", "done", "not_done", "not_run"):
        assert stage[name] == passed.stage[name], name
    assert stage["finished_shards"] == len(list(out.glob("spk1_*")))


def test_a_part_of_a_calibration_counts_a_shard_once(passed, elsewhere, tmp_path, monkeypatch):
    monkeypatch.setattr(pool, "run", FakePool(elsewhere.code, scores()))
    text, control = plan.base_shards("s135", [CAL])

    def stage(run: str, *more) -> dict:
        argv = elsewhere.argv("calibrate", tmp_path / run, "--settings", passed.settings, *more)
        assert command.main(argv) == 0
        return json.loads((tmp_path / run / "stage.json").read_bytes())

    assert stage("run-1", "--shards", text)["finished_shards"] == 1
    both = stage("run-2", "--resume-run", "run-1", "--shards", text, control)
    assert both["finished_shards"] == 2
    # 보정 세계의 base와 ctx는 200문항씩, 빈 가지의 일반 글은 32구간이다.
    assert both["done"]["generations"] == 400 and both["done"]["empty_general_text"] == 32
    other = stage("run-3", "--resume-run", "run-1", "--shards", control)
    assert (other["finished_shards"], other["done"]) == (2, both["done"])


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


# --- 뺀 묶음이 shard마다 다를 때 ----------------------------------------------------------------

ONE_CONTROL, ONE_WRITE = f"spk1_s135_{MAIN[0]}_control", f"spk1_s135_{MAIN[0]}_write_k1"
OTHER_CONTROL, ONE_TEXT = f"spk1_s135_{MAIN[1]}_control", "spk1_s135_empty_general-text"


@pytest.fixture
def staged(committed, real, tmp_path, monkeypatch):
    """shard 몇 개만 도는 `judge`를 부르고 stage.json을 주는 함수. `OTHER_CONTROL`은 INVALID다."""
    here(monkeypatch, committed)
    fake = FakePool(
        committed, lambda one, eta: {"invalid": "it failed"} if one.world == MAIN[1] else {}
    )
    monkeypatch.setattr(pool, "run", fake)
    path = committed / SETTINGS / "settings-judgement.json"

    def call(run: str, skip: int, shards, *more) -> dict:
        worlds = {ids.parse_shard_id(name).world for name in shards} - {None} or {MAIN[0]}
        seeds = sorted(ids.parse_world_id(world).seed for world in worlds)
        argv = real.argv("judge", tmp_path / run, "--settings", path, "--skip-optional", skip,
                         *more, "--world-seeds", *seeds, "--shards", *shards)  # fmt: skip
        assert command.main(argv) == int(OTHER_CONTROL in shards)
        return json.loads((tmp_path / run / "stage.json").read_bytes())

    return call


def left_out(stage: dict) -> tuple[list, dict]:
    return stage["not_run"], stage["not_run_in_some_shards"]


def test_what_was_left_out_comes_from_the_finished_shards(staged):
    """앞 실행은 아무것도 빼지 않았고, 옮겨 온 뒤의 나머지는 묶음 하나를 뺐다."""
    first = staged("run-1", 0, [ONE_CONTROL])
    assert left_out(first) == ([], {}) and first["finished_shards"] == 1
    mixed = staged("run-2", 1, [ONE_WRITE, ONE_TEXT], "--resume-run", "run-1")
    expected = ([], {WRONG_SHARDS: [ONE_TEXT, ONE_WRITE]})
    assert left_out(mixed) == expected and mixed["finished_shards"] == 3
    counts = [plan.shard_counts(name, "judgement", skip=skip)["generations"]
              for name, skip in ((ONE_CONTROL, 0), (ONE_WRITE, 1))]  # fmt: skip
    assert mixed["done"]["generations"] == sum(counts)
    # 이번 명령에서 끝난 것이 없으면 명령의 값이 무엇이든 두 값은 그대로다.
    for run, skip in (("run-3", 0), ("run-4", 3)):
        again = staged(run, skip, [OTHER_CONTROL], "--resume-run", "run-2")
        assert left_out(again) == expected and again["finished_shards"] == 3


def test_a_group_that_every_finished_shard_left_out_is_not_run(staged):
    every = staged("run-1", 1, [ONE_CONTROL, ONE_WRITE])
    assert left_out(every) == ([WRONG_SHARDS], {})
    for run, skip in (("run-2", 0), ("run-3", 2)):
        again = staged(run, skip, [OTHER_CONTROL], "--resume-run", "run-1")
        assert left_out(again) == ([WRONG_SHARDS], {})
    # 셋을 모두 뺀 shard가 하나 더해지면, 모두가 뺀 것은 여전히 앞의 하나다.
    more = staged("run-4", 3, [ONE_TEXT], "--resume-run", "run-1")
    assert left_out(more) == ([WRONG_SHARDS], {"같은 표면": [ONE_TEXT], "누적 판독": [ONE_TEXT]})


def test_the_value_of_the_command_is_written_only_when_nothing_finished(staged):
    stage = staged("run-1", 2, [OTHER_CONTROL])
    assert stage["finished_shards"] == 0
    assert left_out(stage) == ([WRONG_SHARDS, "같은 표면"], {})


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


# 설정(LIBRARIES, GPU)과 다른 기계 -> 거부의 글. 이 기계의 값만 바꾼다.
MACHINES = {
    "one library": (
        {"torch": "2.0.0"}, GPU,
        "라이브러리 판본이(가) 설정에 등록한 것과 다르다(torch: 설정 2.9.1, 이 기계 2.0.0)",
    ),
    "two libraries": (
        {"python": "3.12.9", "safetensors": "0.7.0"}, GPU,
        "라이브러리 판본이(가) 설정에 등록한 것과 다르다(python: 설정 3.12.0, 이 기계 3.12.9, "
        "safetensors: 설정 0.6.2, 이 기계 0.7.0)",
    ),
    "a library that is not installed": (
        {"safetensors": None}, GPU,
        "라이브러리 판본이(가) 설정에 등록한 것과 다르다(safetensors: 이 기계에 없음)",
    ),
    "only the GPU": (
        {}, "Another GPU",
        "GPU이(가) 설정에 등록한 것과 다르다(설정 Test GPU 24GB, 이 기계 Another GPU)",
    ),
    "no GPU": (
        {}, None, "GPU이(가) 설정에 등록한 것과 다르다(설정 Test GPU 24GB, 이 기계 없음)",
    ),
    "both": (
        {"torch": "2.0.0"}, "Another GPU",
        "라이브러리 판본이(가) 설정에 등록한 것과 다르다(torch: 설정 2.9.1, 이 기계 2.0.0); "
        "GPU이(가) 설정에 등록한 것과 다르다(설정 Test GPU 24GB, 이 기계 Another GPU)",
    ),
}  # fmt: skip


@pytest.mark.parametrize("name", MACHINES)
def test_the_refusal_names_what_differs_and_both_values(name, judging, monkeypatch, capsys):
    """같은 라이브러리의 이름은 없다."""
    _, call = judging
    changed, gpu, why = MACHINES[name]
    machine = {"libraries": {**LIBRARIES, **changed}, "gpu": gpu}
    monkeypatch.setattr(stages, "_machine", lambda: machine)
    code, error = call(capsys)
    assert code == 2 and error.strip() == f"error: Refused: {why}"


def test_a_name_on_one_side_only_is_told():
    here = {"python": "3.12.0", "torch": "2.9.1"}
    problems = stages.machine_problems(
        {"libraries": {"python": "3.12.0", "transformers": "4.57.6"}, "gpu": None},
        {"libraries": here, "gpu": "Test GPU 24GB"},
    )
    assert problems == [
        "라이브러리 판본이(가) 설정에 등록한 것과 다르다"
        "(transformers: 이 기계에 없음, torch: 설정에 없음)",
        "GPU이(가) 설정에 등록한 것과 다르다(설정 없음, 이 기계 Test GPU 24GB)",
    ]
    machine = {"libraries": here, "gpu": None}
    assert stages.machine_problems(machine, dict(machine)) == []


def installed(patch: pytest.MonkeyPatch, **changes) -> None:
    """tokenizers의 판본도 적는 기계. `_machine`은 원래의 것이다."""
    libraries = {"tokenizers": "0.22.1", **LIBRARIES, **changes}
    found = {"libraries": libraries, "gpus": [{"name": GPU}]}
    patch.setattr(facts, "collect_facts", lambda: found)
    patch.setattr(stages, "_machine", ORIGINAL_MACHINE)


def test_only_the_registered_libraries_are_compared(judging, monkeypatch, capsys):
    _, call = judging
    installed(monkeypatch)
    with pytest.raises(Asked):  # 모든 대조를 지나 자식을 띄우는 데까지 간다
        call(capsys)
    installed(monkeypatch, transformers="4.57.7")
    code, error = call(capsys)
    assert code == 2 and error.strip() == (
        "error: Refused: 라이브러리 판본이(가) 설정에 등록한 것과 다르다"
        "(transformers: 설정 4.57.6, 이 기계 4.57.7)"
    )


def test_the_settings_have_only_the_registered_libraries(elsewhere, tmp_path, monkeypatch):
    installed(monkeypatch)
    argv = elsewhere.argv("settings", tmp_path / "s", "--phase", "calibration")
    assert command.main(argv) == 0
    record = json.loads((tmp_path / "s/settings-calibration.json").read_bytes())
    assert record["libraries"] == {
        "python": "3.12.0", "torch": "2.9.1", "transformers": "4.57.6", "safetensors": "0.6.2",
    }  # fmt: skip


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


# --- 등록한 기반 파일 ------------------------------------------------------------------------


def test_the_registered_files_are_those_of_the_table():
    """코드의 값, 여기에 글자로 적은 값, README.md 7절의 표가 같다."""
    for place, base in enumerate(BASES):
        expected = {name: found[place] for name, found in REGISTERED_FILES.items()}
        assert dict(ORIGINAL_BASES[base].files) == expected
    assert README.count("**등록한 기반 파일.**") == 1
    shown = table(README.split("**등록한 기반 파일.**")[1], "파일")
    assert shown == [[f"`{one}`" for one in (name, *found)]
                     for name, found in REGISTERED_FILES.items()]  # fmt: skip


def one_byte(path: Path) -> None:
    payload = path.read_bytes()
    path.write_bytes(payload[:-1] + bytes([payload[-1] ^ 1]))


SPOILED = {"sha256이 다르다": one_byte, "없다": Path.unlink}


def spoiled(real: Real, root: Path, base: str, name: str, how: str) -> dict[str, Path]:
    """`base`의 폴더에서 파일 하나의 한 byte를 바꾸거나 그 파일을 지운 사본. 기반 -> 폴더."""
    folder = root / f"spoiled-{base}"
    shutil.copytree(real.folders[base], folder)
    SPOILED[how](folder / name)
    return {**real.folders, base: folder}


def refusal(base: str, name: str, how: str, kind: str = "SettingsError") -> str:
    """거부한 까닭의 전부. 다른 대조가 함께 걸렸으면 이 글과 같지 않다.

    설정을 읽으면 그 형식 검사가 먼저 거부하고(`SettingsError`), 폴더에서 설정을 만들 때는 실행기가
    거부한다(`Refused`).
    """
    return f"error: {kind}: 등록한 기반 파일과 다르다: {base}의 {name}({how})"


@pytest.mark.parametrize("how", SPOILED)
@pytest.mark.parametrize("name", REGISTERED_FILES)
def test_the_calibration_settings_are_not_made_from_other_base_files(
    name, how, elsewhere, tmp_path, capsys
):
    base = BASES[list(REGISTERED_FILES).index(name) % 2]
    folders = spoiled(elsewhere, tmp_path, base, name, how)
    argv = elsewhere.argv("settings", tmp_path / "s", "--phase", "calibration", folders=folders)
    assert command.main(argv) == 2
    assert capsys.readouterr().err.strip() == refusal(base, name, how, "Refused")
    assert not (tmp_path / "s").exists()


@pytest.fixture(scope="module")
def stopped_settings(one_stopped, tmp_path_factory) -> Path:
    """s360이 보정에서 걸린 판정 설정을 커밋한 저장소."""
    return commit_settings(one_stopped, tmp_path_factory.mktemp("stopped-settings"))


def other_folder(name: str, how: str) -> str:
    """설정의 files와도 등록 값과도 다른 s360의 폴더를 거부한 까닭의 전부."""
    return (
        "error: Refused: s360의 가중치와 tokenizer 파일이(가) 설정에 등록한 것과 다르다; "
        f"등록한 기반 파일과 다르다: s360의 {name}({how})"
    )


@pytest.mark.parametrize("more", [(), ("--bases", "s135")], ids=["whole", "narrowed"])
@pytest.mark.parametrize("how", SPOILED)
def test_the_folder_of_a_stopped_base_is_compared_before_the_judgement(
    how, more, stopped_settings, real, tmp_path, monkeypatch, capsys
):
    """s360은 보정에서 걸려 돌지 않는다. 그래도 받은 폴더가 다르면 돌지 않는다."""
    here(monkeypatch, stopped_settings)
    monkeypatch.setattr(pool, "run", never)
    path, out = stopped_settings / SETTINGS / "settings-judgement.json", tmp_path / "run"
    folders = spoiled(real, tmp_path, "s360", "model.safetensors", how)
    argv = real.argv("judge", out, "--settings", path, *more, folders=folders)
    assert command.main(argv) == 2
    assert capsys.readouterr().err.strip() == other_folder("model.safetensors", how)
    assert not out.exists()
    with pytest.raises(Asked):  # 두 폴더가 모두 맞으면 앞과 같이 돈다
        command.main(real.argv("judge", out, "--settings", path, *more))


def test_the_folder_of_a_base_that_was_left_out_is_compared_too(
    passed, judging, real, tmp_path, capsys
):
    """두 기반이 모두 도는 설정에서 `--bases`로 하나만 도는 판정과 보정."""
    _, call = judging
    folders = spoiled(real, tmp_path, "s360", "model.safetensors", "sha256이 다르다")
    why = other_folder("model.safetensors", "sha256이 다르다")
    code, error = call(capsys, "--bases", "s135", folders=folders)
    assert (code, error.strip()) == (2, why)
    text, _ = plan.base_shards("s135", [CAL])
    out = tmp_path / "calibrate"
    given = "--settings", passed.settings, "--bases", "s135", "--shards", text
    assert command.main(real.argv("calibrate", out, *given, folders=folders)) == 2
    assert capsys.readouterr().err.strip() == why and not out.exists()
    with pytest.raises(Asked):
        command.main(real.argv("calibrate", out, *given))


def with_files(record: dict, base: str, found: dict[str, str]) -> dict:
    """설정이나 보정 결과에 적힌 `base`의 파일을 바꾼다."""
    record["bases" if "phase" in record else "models"][base]["files"] = found
    return record


# 설정에는 tokenizer.json이 있어야 한다. 그것이 없는 것은 설정의 형식이 먼저 거부한다.
OTHER_FILES = [
    ("s135", "model.safetensors", "sha256이 다르다"),
    ("s360", "config.json", "sha256이 다르다"),
    ("s360", "tokenizer.json", "sha256이 다르다"),
    ("s135", "generation_config.json", "없다"),
    ("s360", "model.safetensors", "없다"),
]


@pytest.mark.parametrize("base, name, how", OTHER_FILES)
def test_the_calibration_is_not_run_with_other_base_files(
    base, name, how, passed, elsewhere, tmp_path, monkeypatch, capsys
):
    """설정의 files는 폴더와 같다. 어긋난 것은 등록 값뿐이다."""
    folders = spoiled(elsewhere, tmp_path, base, name, how)
    found = digests(folders[base])
    settings = with_files(json.loads(passed.settings.read_bytes()), base, found)
    path = save(tmp_path / "settings.json", settings)
    argv = elsewhere.argv("calibrate", tmp_path / "run", "--settings", path, folders=folders)
    assert command.main(argv) == 2
    assert capsys.readouterr().err.strip() == refusal(base, name, how)
    assert not (tmp_path / "run").exists()
    # 그 가중치가 등록한 것이면 모든 대조를 지나 자식을 띄우는 데까지 간다.
    if (name, how) == ("model.safetensors", "sha256이 다르다"):
        register(monkeypatch, {other: digests(folder) for other, folder in folders.items()})
        with pytest.raises(Asked):
            command.main(argv)


@pytest.mark.parametrize("base, name, how", OTHER_FILES)
def test_the_judgement_is_not_run_with_other_base_files(
    base, name, how, judging, real, tmp_path, capsys
):
    """설정과 보정 결과의 files도 폴더와 같고, 둘 다 커밋돼 있다."""
    root, call = judging
    folders = spoiled(real, tmp_path, base, name, how)
    found, folder = digests(folders[base]), root / SETTINGS
    measured = with_files(json.loads((folder / "calibration.json").read_bytes()), base, found)
    payload = save(folder / "calibration.json", measured).read_bytes()
    chosen = with_files(json.loads((folder / "settings-judgement.json").read_bytes()), base, found)
    chosen["calibration_sha256"] = hashlib.sha256(payload).hexdigest()
    save(folder / "settings-judgement.json", chosen)
    commit(root)
    code, error = call(capsys, folders=folders)
    assert code == 2 and error.strip() == refusal(base, name, how)
    assert not (tmp_path / "run").exists()


@pytest.mark.parametrize("base, name, how", OTHER_FILES)
def test_the_judgement_settings_are_not_made_from_other_base_files(
    base, name, how, passed, elsewhere, tmp_path, monkeypatch, capsys
):
    """폴더는 읽지 않는다. 보정 설정에 적힌 값이 등록 값과 다르다. 보정 결과는 그 설정과 맞는다."""
    settings = json.loads(passed.settings.read_bytes())
    found = dict(settings["bases"][base]["files"])
    if how == "없다":
        del found[name]
    else:
        found[name] = "9" * 64
    path = save(tmp_path / "settings.json", with_files(settings, base, found))
    measured = with_files(json.loads(passed.file.read_bytes()), base, found)
    measured["settings_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    calibration = save(tmp_path / "calibration.json", measured)
    given = ["--settings", path, "--calibration", calibration]
    assert passed.judgement_settings(tmp_path / "set", *given) == 2
    assert capsys.readouterr().err.strip() == refusal(base, name, how)
    assert not (tmp_path / "set").exists()
    # 그 값이 등록한 것이면 만들어진다.
    if how != "없다":
        files_of = {b: dict(one["files"]) for b, one in settings["bases"].items()}
        register(monkeypatch, files_of)
        assert passed.judgement_settings(tmp_path / "set", *given) == 0


def test_the_files_of_the_tests_are_not_the_registered_ones(
    passed, elsewhere, tmp_path, monkeypatch, capsys
):
    """등록 값을 바꿔치기하지 않으면 세 곳이 모두 거부한다. 두 기반의 파일 이름이 모두 있다."""
    monkeypatch.setattr(ids, "BASES", ORIGINAL_BASES)
    every = [f"{base}의 {name}(sha256이 다르다)" for base in BASES for name in REGISTERED_FILES]
    expected = "; ".join(f"등록한 기반 파일과 다르다: {one}" for one in every)
    out = tmp_path / "out"
    calls = [
        lambda: command.main(elsewhere.argv("settings", out, "--phase", "calibration")),
        lambda: command.main(elsewhere.argv("calibrate", out, "--settings", passed.settings)),
        lambda: passed.judgement_settings(out),
    ]
    for call, kind in zip(calls, ("Refused", "SettingsError", "SettingsError"), strict=True):
        capsys.readouterr()
        assert call() == 2
        assert capsys.readouterr().err.strip() == f"error: {kind}: {expected}" and not out.exists()


def test_a_file_that_is_not_registered_may_be_in_the_folder(elsewhere, tmp_path):
    """폴더에는 등록하지 않은 이름의 파일이 더 있어도 된다. 설정에는 모두 적는다."""
    folder = tmp_path / "s135"
    shutil.copytree(elsewhere.folders["s135"], folder)
    (folder / "README.md").write_text("a card\n")
    folders = {**elsewhere.folders, "s135": folder}
    argv = elsewhere.argv("settings", tmp_path / "s", "--phase", "calibration", folders=folders)
    assert command.main(argv) == 0
    record = json.loads((tmp_path / "s/settings-calibration.json").read_bytes())
    assert record["bases"]["s135"]["files"] == digests(folder)
    assert set(digests(folder)) > {"README.md", *REGISTERED_FILES}


def test_the_weights_are_read_once_before_the_run(passed, elsewhere, tmp_path, monkeypatch):
    read, original = [], stages.sha256_file

    def counted(path):
        read.append(Path(path))
        return original(path)

    monkeypatch.setattr(stages, "sha256_file", counted)
    monkeypatch.setattr(stages.formats, "sha256_file", counted)
    with pytest.raises(Asked):
        command.main(elsewhere.argv("calibrate", tmp_path / "run", "--settings", passed.settings))
    weights = [path for path in read if path.name == "model.safetensors"]
    assert weights == [elsewhere.folders[base] / "model.safetensors" for base in BASES]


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


def test_a_rehearsal_does_not_compare_the_registered_files(tiny, tmp_path, monkeypatch):
    """소형 모델의 파일은 등록한 것과 하나도 같지 않다. 설정을 만들고 자식을 띄우는 데까지 간다."""
    assert ids.BASES is ORIGINAL_BASES
    found, registered = digests(tiny.tiny), ORIGINAL_BASES["s135"].files
    assert not [name for name in registered if found.get(name) == registered[name]]
    monkeypatch.setattr(pool, "run", never)
    assert command.main(tiny.argv("settings", tmp_path / "s", "--phase", "calibration")) == 0
    path = tmp_path / "s/settings-calibration.json"
    with pytest.raises(Asked):
        command.main(tiny.argv("calibrate", tmp_path / "run", "--settings", path))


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

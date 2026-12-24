"""인스턴스의 폴더 배치에서 RUNBOOK의 (b) ~ (g)를 소형 모델로 처음부터 끝까지 돈다.

host 리허설은 언제나 `.git`이 있는 저장소에서 `--out`을 주고 돈다. 인스턴스에서는 코드 폴더에 `.git`이
없고, 명령은 감싸개가 띄우고, 결과는 `FCL_RESULTS_DIR`에 쓰이고, 모델과 앞 run의 결과는 상대 경로다.

- 명령은 RUNBOOK의 글에서 줄마다 읽는다. 바꾼 것은 `EDITS`와 `VALUES`가 전부다.
- 원격 러너(`experiments.p1.remote`)와 원격 도구(`fcl.runtime.remote`)는 진짜다. 원격 도구가 만든
  script를 임시 폴더에서 `sh -c`로 돌리므로, 폴더의 배치, 동기화 기록, `current`, 성공 표지, 감싸개의
  환경 변수와 현재 폴더가 모두 그 script에서 나온다.
- 가짜는 `Instance`에 있는 것뿐이다: 접속, 파일 전송(rsync 대신 복사), uv와 의존 설치, 환경 사실,
  모델 받기.

무작위 초기화 소형 모델과 CPU의 배선 확인이다. 근거가 아니고, 실제 인스턴스에서 돈 것도 아니다.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from huggingface_hub.file_download import repo_folder_name

from experiments.p1.remote import __main__ as remote
from experiments.p1.spk1 import rehearse
from experiments.p1.spk1.common import codehash, shard
from experiments.p1.spk1.judge import settings as formats
from experiments.p1.spk1.runner import stages
from fcl.runtime import manifest
from fcl.runtime.remote import job, models
from tests.p1 import tiny_model
from tests.p1.test_rehearsal import alive, descendants
from tests.p1.test_runbook import sections, text

# --- RUNBOOK의 글에서 바꾼 것 전부 -----------------------------------------------------------

BOTH_BASES = "--base-dir s135=<s135-model> --base-dir s360=<s360-model>"
TINY_BASE = "--rehearsal --base-dir tiny=<s135-model>"
SPEED = "--procs <p> --threads <t>"
# (이 글이 있는 줄에서, 이 글을, 이렇게). 그 줄에 바꿀 글이 꼭 한 번 있어야 한다.
EDITS = (
    # 규모: 판정 세계 하나, k 하나, 누적 판독 없음, 프로세스 하나. 보정의 보조 생성도 여덟씩 묶는다
    ("toy_world generate", "--seeds 2000 2001 2002", "--seeds 2000"),
    ("toy_world generate", "--expect worlds/toy1-main-2002/", "--expect worlds/toy1-main-2000/"),
    ("runner settings --phase judgement", "--world-seeds 2000 2001 2002", "--world-seeds 2000"),
    ("runner calibrate", SPEED, "--procs 1 --threads 2"),
    ("runner judge", SPEED, "--procs 1 --threads 2 --skip-optional 3"),
    # 소형 모델: 두 기반 대신 `tiny` 하나
    ("runner settings --phase calibration", BOTH_BASES, f"{TINY_BASE} --k 1 --aux-batch 8"),
    ("runner calibrate", BOTH_BASES, TINY_BASE),
    ("runner settings --phase judgement", "--phase judgement", "--phase judgement --rehearsal"),
    ("runner judge", BOTH_BASES, TINY_BASE),
    ("judge judge", " --weights s360=<s360-folder>", ""),
    # host의 Python
    (".venv/bin/python", ".venv/bin/python", shlex.quote(sys.executable)),
)
# 자리표시의 값. 결과 폴더, 모델 폴더(`<s135-model>`은 RUNBOOK의 표기에 적힌 값)는 실행 때 더한다.
VALUES = {
    "prepare-id": "prepare-1",
    "world-id": "world",
    "cal-settings-id": "cal-settings",
    "cal-id": "cal",
    "prepare-judge-id": "prepare-2",
    "judge-id": "judge-1",
    "앞 judge-id": "judge-1",
    "general-text-file": "rehearsal.jsonl",
    "1|8": "8",
}

SETTINGS = "experiments/p1/spk1/settings"
PAIR = [f"{SETTINGS}/settings-judgement.json", f"{SETTINGS}/calibration.json"]
OK_RUNS = ("world", "cal-settings", "cal", "judge-2")
CONNECTION = {"HOST": "instance.invalid", "PORT": "22", "USER": "nobody"}
WAIT_SECONDS = 600


def lines(section: str) -> list[str]:
    """절의 명령 상자의 줄."""
    blocks = re.findall(r"```bash\n(.*?)```", section, flags=re.DOTALL)
    return [line for block in blocks for line in block.splitlines() if line.strip()]


def edited(line: str, values: dict[str, str]) -> list[str]:
    """RUNBOOK의 한 줄에 `EDITS`와 자리표시의 값을 넣은 인자 목록."""
    for where, old, new in [one for one in EDITS if one[0] in line]:
        assert line.count(old) == 1, f"RUNBOOK의 「{where}」 줄에 이 글이 한 번 있지 않다: {old}"
        line = line.replace(old, new)
    return shlex.split(re.sub(r"<([^<>]*)>", lambda found: values[found[1]], line))


# --- 인스턴스 ------------------------------------------------------------------------------


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def hashes(folder: Path) -> dict[str, str]:
    return {
        path.relative_to(folder).as_posix(): sha256(path)
        for path in folder.rglob("*") if path.is_file()
    }  # fmt: skip


class Instance:
    """원격 도구가 부르는 ssh와 rsync의 자리. ssh의 script는 이 기계의 `sh`로 임시 폴더에서 돈다."""

    def __init__(self, home: Path, model: Path) -> None:
        self.home, self.model, self.root = home, model, home / "fcl-remote"
        tools = home / "tools"  # 준비 script가 있는지만 본다. 불리면 실패한다.
        tools.mkdir(parents=True)
        for name in ("rsync", "curl", "ssh", "sudo", "apt-get"):
            (tools / name).write_text("#!/bin/sh\nexit 99\n")
            (tools / name).chmod(0o755)
        # 이 기계의 환경 변수(접속값, PYTHONPATH 등)는 넘기지 않는다.
        self.environ = {"PATH": f"{tools}:/usr/bin:/bin", "HOME": str(home)}

    def __call__(self, argv, capture) -> subprocess.CompletedProcess:
        if argv[0] == "rsync":
            self._transfer(argv[3:])
        elif "astral.sh/uv/" in (script := argv[-1]):
            pass
        elif "sync --locked" in script:
            python = self.root / "venv/bin/python"
            python.parent.mkdir(parents=True, exist_ok=True)
            python.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n')
            python.chmod(0o755)
        elif "fcl.runtime.facts" in script:
            (self.root / "env.json").write_text("{}\n")
        elif "fcl.runtime.remote.models " in script:
            for spec in re.findall(r"--model (\S+)", script):
                patterns = list(models.DEFAULT_PATTERNS)
                models.download(spec, patterns, self.root / "models", self._snapshot)
        else:
            return subprocess.run(
                ["sh", "-c", script], cwd=self.home, env=self.environ, capture_output=True,
                text=True, timeout=120,
            )  # fmt: skip
        return subprocess.CompletedProcess(argv, 0, "", "")

    def _snapshot(self, repo_id: str, revision: str, allow_patterns) -> str:
        """Hugging Face cache의 모양: snapshot의 파일은 blob을 가리키는 link다."""
        folder = self.root / "hf/hub" / repo_folder_name(repo_id=repo_id, repo_type="model")
        snapshot, blobs = folder / "snapshots" / revision, folder / "blobs"
        if not snapshot.exists():
            snapshot.mkdir(parents=True)
            blobs.mkdir()
            for path in self.model.iterdir():
                shutil.copyfile(path, blobs / sha256(path))
                (snapshot / path.name).symlink_to(f"../../blobs/{sha256(path)}")
        return str(snapshot)

    def _transfer(self, arguments: list[str]) -> None:
        """원격 도구가 쓰는 rsync의 세 모양: 목록의 파일, 파일과 폴더, `--delete`로 받는 run 폴더."""
        prefix = f"{CONNECTION['USER']}@{CONNECTION['HOST']}:"
        options = [one for one in arguments if one.startswith("-")]
        *sources, target = [
            f"{self.home}/{one.removeprefix(prefix)}" if one.startswith(prefix) else one
            for one in arguments if one not in options
        ]  # fmt: skip
        listed = next((one for one in options if one.startswith("--files-from=")), None)
        if listed:
            names = Path(listed.partition("=")[2]).read_text("utf-8").split("\0")[:-1]
            pairs = [(Path(sources[0], name), Path(target, name)) for name in names]
        else:
            if "--delete" in options:
                shutil.rmtree(target)
            pairs = [
                (Path(one), Path(target) if one.endswith("/") else Path(target, Path(one).name))
                for one in sources
            ]
        for source, place in pairs:
            place.parent.mkdir(parents=True, exist_ok=True)
            if source.is_dir():
                shutil.copytree(source, place, dirs_exist_ok=True)
            else:
                shutil.copy2(source, place, follow_symlinks=False)


# --- 절차 ----------------------------------------------------------------------------------


class Bench:
    """host 쪽(보내는 저장소, 결과 폴더)과 인스턴스. RUNBOOK의 줄을 받아 돈다."""

    def __init__(self, folder: Path) -> None:
        self.model = folder / "model"
        tiny_model.build(self.model)
        self.instance = Instance(folder / "instance", self.model)
        self.results = folder / "results"
        self.repo = folder / "repository"
        self.environ = {"PATH": os.environ["PATH"], "HOME": str(folder / "instance"),
                        "PYTHONDONTWRITEBYTECODE": "1"}  # fmt: skip
        for name in ("AUTHOR", "COMMITTER"):
            self.environ |= {f"GIT_{name}_NAME": "t", f"GIT_{name}_EMAIL": "t@example.invalid"}
        self.connection = {f"FCL_REMOTE_{name}": value for name, value in CONNECTION.items()}
        for name in ("KEY_FILE", "KNOWN_HOSTS"):
            (folder / name).write_text("")
            self.connection[f"FCL_REMOTE_{name}"] = str(folder / name)
        self.values = {**VALUES, "results": str(self.results), "s135-folder": str(self.model)}
        self.values |= re.findall(r"`<(s\d+-model)>` = `([^`]+)`", text())
        self.commits: dict[str, str] = {}  # run id -> 띄울 때 저장소의 HEAD
        self.expected: dict[str, list[str]] = {}  # run id -> `--expect`로 준 파일
        self._make_repository(folder)

    def _make_repository(self, folder: Path) -> None:
        """지금 작업 트리의 파일과 (c)의 일반 글 파일(여기서는 시험용 문장)을 커밋한 저장소."""
        root = codehash.REPO_ROOT
        listed = codehash.git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
        for name in filter(None, listed.decode("utf-8").split("\0")):
            (self.repo / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / name, self.repo / name, follow_symlinks=False)
        path = self.repo / "experiments/p1/spk1/general_text" / VALUES["general-text-file"]
        path.parent.mkdir(exist_ok=True)
        shutil.copyfile(rehearse.make_general_text(folder, self.model), path)
        for arguments in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "the code"]):
            self.host(["git", *arguments])

    @property
    def code(self) -> Path:
        """인스턴스의 지금 코드 폴더."""
        return (self.instance.root / "current").resolve()

    def head(self) -> str:
        return self.host(["git", "rev-parse", "HEAD"]).stdout.strip()

    def run_folder(self, run_id: str) -> Path:
        return self.instance.root / "runs" / run_id

    def host(self, words: list[str], code: int = 0) -> subprocess.CompletedProcess:
        """host의 명령. 저장소의 뿌리에서 부른다."""
        done = subprocess.run(
            words, cwd=self.repo, env=self.environ, capture_output=True, text=True, timeout=300
        )
        assert done.returncode == code, f"{words}\n{done.stdout[-3000:]}{done.stderr[-3000:]}"
        return done

    def remote(self, words: list[str], code: int = 0) -> None:
        """원격 러너의 명령. 명령줄은 그대로이고 ssh와 rsync의 자리만 `Instance`다."""
        assert words[:3] == [sys.executable, "-m", "experiments.p1.remote"], words
        said = io.StringIO()
        with contextlib.chdir(self.repo), contextlib.redirect_stdout(said):
            with contextlib.redirect_stderr(said):
                found = remote.main(words[3:], environ=self.connection, runner=self.instance)
        assert found == code, f"{words}\n{said.getvalue()[-3000:]}"

    def line(self, line: str, *more: str, code: int = 0) -> subprocess.CompletedProcess | None:
        words = [*edited(line, self.values), *more]
        if words[2:3] == ["experiments.p1.remote"]:
            return self.remote(words, code)
        return self.host(words, code)

    def launch(self, line: str, *more: str) -> str:
        """`launch` 줄로 run을 띄운다. run id를 돌려준다."""
        words = [*edited(line, self.values), *more]
        options = remote.parser().parse_args(words[3 : words.index("--")])
        assert options.command == "launch"
        self.commits[options.run_id], self.expected[options.run_id] = self.head(), options.expect
        self.remote(words)
        return options.run_id

    def wait(self, run_id: str) -> dict:
        """감싸개의 DONE을 기다린다."""
        folder, deadline = self.run_folder(run_id), time.monotonic() + WAIT_SECONDS
        while not (folder / "DONE").exists():
            assert job.job_status(folder, 0)["state"] in ("running", "done"), run_id
            assert time.monotonic() < deadline, f"{run_id} did not end"
            time.sleep(0.1)
        return manifest.read_done(folder)

    def finish(self, run_id: str, code: int = 0) -> None:
        """끝나기를 기다려 거둔다. OK가 아닌 run의 사본은 종료 코드 3이다."""
        done = self.wait(run_id)
        log = (self.run_folder(run_id) / "log.txt").read_text("utf-8")
        assert (done["status"] == "OK") == (code == 0), f"{run_id}: {done['reason']}\n{log[-3000:]}"
        (collect,) = [one for one in lines(text()) if "p1.remote collect" in one]
        self.values["run-id"] = run_id
        self.line(collect, code=code)

    def cut(self, run_id: str) -> None:
        """답이 있는 첫 shard가 끝난 뒤에 그 run의 명령을 SIGKILL로 끝낸다. 감싸개는 남는다."""
        folder, deadline = self.run_folder(run_id), time.monotonic() + WAIT_SECONDS
        while '_control", "status": "OK"' not in (folder / "log.txt").read_text("utf-8"):
            assert not (folder / "DONE").exists(), (folder / "log.txt").read_text("utf-8")[-3000:]
            assert time.monotonic() < deadline, f"{run_id}: no shard ended"
            time.sleep(0.05)
        wrapper = (folder / "pid").read_text().split()[0]
        started = descendants(int(wrapper))
        (command,) = Path(f"/proc/{wrapper}/task/{wrapper}/children").read_text().split()
        os.kill(int(command), signal.SIGKILL)
        self.wait(run_id)
        assert not any(map(alive, started))

    def stop(self) -> None:
        """시험이 중간에 실패했을 때 띄워 둔 run을 끝낸다. 자기가 띄운 감싸개에만 신호를 보낸다."""
        for run_id in self.commits:
            found = job.job_status(self.run_folder(run_id), 0)
            if found["state"] == "running":
                os.kill(found["pid"], signal.SIGTERM)
                self.wait(run_id)


@pytest.fixture(scope="module")
def bench(tmp_path_factory) -> Bench:
    """(b)에서 (f)까지. 판정 run(`judge-1`)은 끊고 새 run(`judge-2`)으로 이었다."""
    found, step = Bench(tmp_path_factory.mktemp("bench")), sections()
    try:
        (generate, check), (prepare, settings, calibrate) = lines(step["b"]), lines(step["d"])
        found.line(prepare)
        for launch in (generate, settings, calibrate):
            found.finish(found.launch(launch))
        found.line(check)
        for line in lines(step["e"]):  # 판정 설정을 만들고 커밋하고 다시 준비한다
            found.line(line)

        plan, judge, remaining = lines(step["f"])
        found.line(plan)
        first = found.launch(judge)
        found.cut(first)
        found.finish(first, code=3)
        found.left = found.line(remaining).stdout.split()
        (resume,) = set(re.findall(r"`(--resume-run <앞 judge-id>)`", step["f"]))
        found.values["judge-id"] = "judge-2"
        found.finish(found.launch(judge, *edited(resume, found.values)))
        yield found
    finally:
        found.stop()


def test_the_code_folder_is_what_the_remote_tool_makes(bench):
    code, record = bench.code, json.loads((bench.code / "SYNC.json").read_bytes())
    assert not (code / ".git").exists() and (code / "SYNC.sha256").is_file()
    assert code == bench.instance.root / "code" / bench.head()
    assert record["commit"] == bench.head() and set(PAIR) <= set(record["files"])
    for base in ("s135-model", "s360-model"):
        assert hashes(code / bench.values[base]) == hashes(bench.model)


def test_every_run_is_ok_and_has_its_expected_file(bench):
    session = json.loads((bench.results / "session.json").read_bytes())
    assert set(bench.expected) == {*OK_RUNS, "judge-1"}
    assert bench.commits["world"] == bench.commits["cal"] != bench.commits["judge-2"]
    for run_id in OK_RUNS:
        done = manifest.read_done(bench.run_folder(run_id))
        assert (done["status"], done["exit_code"]) == ("OK", 0), run_id
        (expected,) = bench.expected[run_id]
        assert expected in done["outputs"]
        assert (bench.results / run_id / "results" / expected).is_file()
        assert session["runs"][run_id]["code_commit"] == bench.commits[run_id]
        for folder in rehearse.shard_folders(bench.run_folder(run_id) / "results"):
            if run_id == "judge-2" and folder.name not in bench.left:
                continue  # 앞 run에서 옮겨 왔다
            made = manifest.read_manifest(folder)
            assert made["code"]["commit"] == bench.commits[run_id] and not made["code"]["dirty"]


def test_the_judgement_reads_the_committed_settings_made_from_the_collected_runs(bench):
    for name in PAIR:
        made = bench.results / "settings-judgement" / Path(name).name
        assert (bench.code / name).read_bytes() == made.read_bytes()
    collected = bench.results / "cal/results/calibration.json"
    assert (bench.code / PAIR[1]).read_bytes() == collected.read_bytes()
    out = bench.run_folder("judge-2") / "results"
    assert json.loads((out / "stage.json").read_bytes())["settings_sha256"] == sha256(
        bench.code / PAIR[0]
    )
    result = json.loads((out / "judge/result.json").read_bytes())
    assert result["auxiliary_batch"] == 8 and result["counts_as_evidence"] is False


def test_a_cut_judgement_is_continued_by_a_new_run(bench):
    first, last = (bench.run_folder(name) / "results" for name in ("judge-1", "judge-2"))
    done = manifest.read_done(first.parent)
    assert (done["status"], done["exit_code"]) == ("FAILED", -signal.SIGKILL)
    assert not (first / "judge").exists()

    log = (last.parent / "log.txt").read_text("utf-8").splitlines()
    (copied,) = [json.loads(line)["copied"] for line in log if '"copied"' in line]
    ended = [one.name for one in rehearse.shard_folders(first) if not shard.shard_problems(one)]
    everything = {one.name for one in rehearse.shard_folders(last)}
    assert copied == ended and set(bench.left) == everything - set(ended) != set()
    for name in ended:  # 끝난 시각이 든 DONE까지 같다: 다시 돌지 않았다
        assert hashes(first / name) == hashes(last / name)
    answers = [first / name / "results/answers" / f"{name}.jsonl" for name in ended]
    assert any(path.is_file() for path in answers)

    stage = json.loads((last / "stage.json").read_bytes())
    assert stage["scored"] is True and stage["failed"] == stage["remaining"] == []
    assert (last / "judge/result.json").is_file() and (last / "judge/tables.md").is_file()


def test_the_collected_run_is_scored_and_judged_again(bench):
    score, judge, *compare, wiring = lines(sections()["g"])
    last = "<results>/<judge-id>/results"
    for line in (score, judge, wiring):  # 이은 두 run을 함께 주면 고르지 않는다
        both = line.replace(last, f"<results>/judge-1/results {last}")
        assert line.count(last) == 1 and "finished twice" in bench.line(both, code=2).stderr
    assert not (bench.results / "scores.jsonl").exists()
    assert not (bench.results / "rejudge").exists()

    for line in (score, judge, *compare):
        bench.line(line)
    assert [line.split()[0] for line in compare] == ["cmp", "diff"]
    again = (bench.results / "rejudge/tables.md").read_bytes()
    assert again == (bench.run_folder("judge-2") / "results/judge/tables.md").read_bytes()
    found = json.loads(bench.line(wiring).stdout)
    assert found["misrouted"] == 0 and found["shards_not_checked"] == []
    assert set(found["checked_rows"]) == {"base", "ctx", "write", "wrong"}


# --- 리허설이 아닌 실행의 시작 전 대조: `.git`이 없는 폴더 -----------------------------------------


def change_one_byte(path: Path) -> None:
    payload = bytearray(path.read_bytes())
    payload[-1] ^= 1
    path.write_bytes(payload)


def test_a_changed_file_of_the_synced_folder_is_named(bench, tmp_path):
    assert stages.tree_problems(bench.code) == []  # 여기서 돈 run들도 폴더를 바꾸지 않았다
    code = shutil.copytree(bench.code, tmp_path / "code")
    assert stages.tree_problems(code) == []
    name = "experiments/p1/spk1/criteria.md"
    change_one_byte(code / name)
    (problem,) = stages.tree_problems(code)
    assert f"changed file: '{name}'" in problem


def test_the_settings_are_compared_with_the_synced_commit(bench, tmp_path):
    assert formats.committed_problems(PAIR, bench.code) == []
    code = shutil.copytree(bench.code, tmp_path / "code")
    change_one_byte(code / PAIR[0])
    assert formats.committed_problems(PAIR, code) == [f"{PAIR[0]} differs from the synced commit"]
    other = f"{SETTINGS}/other.json"
    shutil.copyfile(code / PAIR[1], code / other)
    assert formats.committed_problems([other], code) == [f"{other} is not in the synced commit"]
    (code / "SYNC.json").unlink()
    (problem,) = formats.committed_problems(PAIR, code)
    assert problem.startswith("no .git and")

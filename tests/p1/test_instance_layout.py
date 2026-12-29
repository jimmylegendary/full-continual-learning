"""인스턴스의 폴더 배치에서 RUNBOOK의 (b) ~ (j)를 소형 모델로 처음부터 끝까지 돈다.

host 리허설은 언제나 `.git`이 있는 저장소에서 `--out`을 주고 돈다. 인스턴스에서는 코드 폴더에 `.git`이
없고, 명령은 감싸개가 띄우고, 결과는 `FCL_RESULTS_DIR`에 쓰이고, 모델과 앞 run의 결과는 상대 경로다.

- 명령은 RUNBOOK의 글에서 줄마다 읽는다. 바꾼 것은 `EDITS`와 `VALUES`가 전부다. (c)의 일반 글 파일은
  시험용 문장으로 대신하고, 파일의 sha256을 찍기만 하는 (c)와 (h)의 줄은 돌지 않는다.
- 원격 러너(`experiments.p1.remote`)와 원격 도구(`fcl.runtime.remote`)는 진짜다. 원격 도구가 만든
  script를 임시 폴더에서 `sh -c`로 돌리므로, 폴더의 배치, 동기화 기록, `current`, 성공 표지, 감싸개의
  환경 변수와 현재 폴더가 모두 그 script에서 나온다.
- 가짜는 `Instance`에 있는 것뿐이다: 접속, 파일 전송(rsync 대신 복사), uv와 의존 설치, 환경 사실,
  모델 받기.

소형 모델에는 예비 성공이 없다. 그래서 (j)는 성공이 아닌 칸을 되풀이하고, 세계를 줄였으므로 (i)와 (j)의
`judge.stages`는 세계의 까닭으로 멈춘다. 예비 성공 뒤의 되풀이를 모으는 정상 경로는 여기서 돌지 않는다.

무작위 초기화 소형 모델과 CPU의 배선 확인이다. 근거가 아니고, 실제 인스턴스에서 돈 것도 아니다.
"""

from __future__ import annotations

import argparse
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
from experiments.p1.spk1.runner import __main__ as runner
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
# (이 글이 있는 줄에서, 이 글을, 이렇게). 그 줄에 바꿀 글이 꼭 한 번 있어야 한다. 앞의 것은 판정과
# 되풀이의 같은 명령을 가르는 글이다.
EDITS = (
    # 규모: 판정 세계 하나, k 하나, 누적 판독 없음, 프로세스 하나. 보정의 보조 생성도 여덟씩 묶는다
    ("--run-id <world-id>", "--seeds 2000 2001 2002", "--seeds 2000"),
    ("--run-id <world-id>", "--expect worlds/toy1-main-2002/", "--expect worlds/toy1-main-2000/"),
    ("runner settings --phase judgement", "--world-seeds 2000 2001 2002", "--world-seeds 2000"),
    ("runner calibrate", SPEED, "--procs 1 --threads 2"),
    ("runner judge", SPEED, "--procs 1 --threads 2 --skip-optional 3"),
    # 소형 모델: 두 기반 대신 `tiny` 하나
    ("runner settings --phase calibration", BOTH_BASES, f"{TINY_BASE} --k 1 --aux-batch 8"),
    ("runner calibrate", BOTH_BASES, TINY_BASE),
    ("runner settings --phase judgement", "--phase judgement", "--phase judgement --rehearsal"),
    ("runner judge", BOTH_BASES, TINY_BASE),
    ("--out <results>/rejudge", " --weights s360=<s360-folder>", ""),
    # 되풀이의 규모: 세계 2003 하나, 프로세스 하나. 만들지 않은 두 세계의 점검 줄은 2003을 본다
    ("--repeat-worlds", "--seeds 2003 2004 2005", "--seeds 2003"),
    ("worlds/toy1-main-2004", "toy1-main-2004", "toy1-main-2003"),
    ("worlds/toy1-main-2005", "toy1-main-2005", "toy1-main-2003"),
    ("runner settings --phase repeat", "--phase repeat", "--phase repeat --world-seeds 2003"),
    ("runner repeat", SPEED, "--procs 1 --threads 2"),
    # 되풀이의 소형 모델: 기반 `tiny` 하나, 예비 성공이 없어 성공이 아닌 칸을 되풀이한다
    ("runner settings --phase repeat", BOTH_BASES, f"{TINY_BASE} --repeat-without-success"),
    ("runner repeat", BOTH_BASES, TINY_BASE),
    ("--out <results>/repeat-rejudge", " --weights s360=<s360-folder>", ""),
    # host의 Python
    (".venv/bin/python", ".venv/bin/python", shlex.quote(sys.executable)),
)
# 자리표시의 값. 결과 폴더, 모델 폴더(`<s135-model>`은 RUNBOOK의 표기에 적힌 값), (g)에서 같다고 본
# 판정 결과(`<judge-result>`)는 실행 때 더한다.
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
    "s135|s360|undecided": "undecided",
    "yes|no": "no",
    "prepare-copy-id": "prepare-3",
    "repeat-world-id": "repeat-world",
    "repeat-settings-id": "repeat-settings",
    "prepare-repeat-id": "prepare-4",
    "repeat-id": "repeat-1",
    "앞 repeat-id": "repeat-1",
}

SETTINGS = "experiments/p1/spk1/settings"
PAIR = [f"{SETTINGS}/settings-judgement.json", f"{SETTINGS}/calibration.json"]
JUDGED = f"{SETTINGS}/result-judgement.json"
REPEATED = f"{SETTINGS}/settings-repeat.json"
OK_RUNS = ("world", "cal-settings", "cal", "judge-2")
OK_REPEAT_RUNS = ("repeat-world", "repeat-settings", "repeat-2")
CONNECTION = {"HOST": "instance.invalid", "PORT": "22", "USER": "nobody"}
WAIT_SECONDS = 600


def lines(section: str) -> list[str]:
    """절의 명령 상자의 줄."""
    blocks = re.findall(r"```bash\n(.*?)```", section, flags=re.DOTALL)
    return [line for block in blocks for line in block.splitlines() if line.strip()]


def parts(section: str) -> dict[str, list[str]]:
    """절 안의 `### (가)` 꼴의 부분마다 명령 상자의 줄. 명령이 없는 부분은 빠진다."""
    found = re.split(r"^### \((\w)\)", section, flags=re.MULTILINE)
    return {name: listed for name, body in zip(found[1::2], found[2::2]) if (listed := lines(body))}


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
        tools.mkdir(parents=True, exist_ok=True)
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

    def __init__(self, folder: Path, source: Bench | None = None) -> None:
        """`source`를 주면 그것이 끝난 자리에서 시작하는 사본이다. `source`의 폴더와 값은 바뀌지 않는다."""
        self.folder, self.model = folder, folder / "model"
        if source is None:
            tiny_model.build(self.model)
        else:
            shutil.copytree(source.folder, folder, symlinks=True, dirs_exist_ok=True)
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
        self.commands: dict[str, list[str]] = {}  # run id -> 인스턴스에서 돈 명령
        if source is None:
            self._make_repository(folder)
        else:  # `current`는 절대 경로를 가리키는 link다. 사본의 코드 폴더로 다시 건다.
            current = self.instance.root / "current"
            current.unlink()
            current.symlink_to(self.instance.root / "code" / source.code.name)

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
        at = words.index("--")
        options = remote.parser().parse_args(words[3:at])
        assert options.command == "launch"
        self.commits[options.run_id], self.expected[options.run_id] = self.head(), options.expect
        self.commands[options.run_id] = words[at + 1 :]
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


@pytest.fixture(scope="module")
def repeated(bench, tmp_path_factory) -> Bench:
    """(i)와 (j). 되풀이 run(`repeat-1`)은 끊고 새 run(`repeat-2`)으로 이었다. `bench`의 사본에서 돈다."""
    found, step = Bench(tmp_path_factory.mktemp("repeated"), bench), sections()
    found.values |= {
        "judge-id": "judge-2", "judge-result": f"{found.results}/judge-2/results/judge/result.json",
    }  # fmt: skip
    try:
        (next_step,), part = lines(step["i"]), parts(step["j"])
        assert list(part) == list("다라마바사아자차")
        found.after_judgement = found.line(next_step, code=1).stdout

        for line in part["다"]:  # 판정 결과의 사본을 커밋하고 다시 준비한다
            found.line(line)
        generate, *checks = part["라"]
        found.finish(found.launch(generate))
        for line in checks:
            found.line(line)
        settings, *commit = part["마"]
        found.finish(found.launch(settings))
        for line in commit:  # 되풀이 설정을 커밋하고 다시 준비한다
            found.line(line)

        (plan, repeat), (remaining,) = part["바"], part["사"]
        found.planned = json.loads(found.line(plan).stdout)["repeat"]["shards"]
        first = found.launch(repeat)
        found.cut(first)
        found.finish(first, code=3)
        found.left = found.line(remaining).stdout.split()
        (resume,) = set(re.findall(r"`(--resume-run <앞 repeat-id>)`", step["j"]))
        found.values["repeat-id"] = "repeat-2"
        found.finish(found.launch(repeat, *edited(resume, found.values)))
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


# --- (i) 다음에 돌 것, (j) 단계 1의 되풀이 ------------------------------------------------------


def load(path: Path) -> dict:
    return json.loads(path.read_bytes())


def read_from(bench: Bench, run_id: str) -> tuple[Path, argparse.Namespace]:
    """(그 run의 현재 폴더였던 코드 폴더, 그 run의 `runner` 명령의 인자)."""
    words = bench.commands[run_id]
    assert words[:3] == ["python", "-m", "experiments.p1.spk1.runner"]
    code = bench.instance.root / "code" / bench.commits[run_id]
    return code, runner.parser().parse_args(words[3:])


def test_every_run_of_the_repeat_is_ok_and_has_its_expected_file(repeated):
    session = load(repeated.results / "session.json")
    assert set(repeated.expected) == {*OK_REPEAT_RUNS, "repeat-1"}
    assert len({repeated.commits[name] for name in OK_REPEAT_RUNS}) == 2  # 설정을 커밋한 앞과 뒤
    for run_id in OK_REPEAT_RUNS:
        done = manifest.read_done(repeated.run_folder(run_id))
        assert (done["status"], done["exit_code"]) == ("OK", 0), run_id
        (expected,) = repeated.expected[run_id]
        assert expected in done["outputs"]
        assert (repeated.results / run_id / "results" / expected).is_file()
        assert session["runs"][run_id]["code_commit"] == repeated.commits[run_id]


def test_the_repeat_settings_are_made_on_the_instance_from_the_committed_files(repeated):
    code, options = read_from(repeated, "repeat-settings")
    assert [options.settings, options.calibration] == PAIR and options.results == [JUDGED]
    assert (code / JUDGED).read_bytes() == Path(repeated.values["judge-result"]).read_bytes()

    made = repeated.run_folder("repeat-settings") / "results/settings-repeat.json"
    settings = load(made)
    assert settings["phase"] == "repeat" and settings["rehearsal"] is True
    assert settings["calibration_sha256"] == sha256(code / PAIR[1])
    assert settings["repeat"]["judgement_settings_sha256"] == sha256(code / PAIR[0])
    assert settings["repeat"]["judgement_results_sha256"] == [sha256(code / JUDGED)]
    worlds = repeated.run_folder("repeat-world") / "results/worlds"
    assert list(settings["worlds"]) == [path.name for path in worlds.iterdir()] == [
        "toy1-main-2003"
    ]


def test_the_repeat_reads_the_settings_that_were_committed_and_sent_again(repeated):
    code, options = read_from(repeated, "repeat-2")
    assert options.settings == REPEATED and code == repeated.code
    made = repeated.run_folder("repeat-settings") / "results/settings-repeat.json"
    assert (code / REPEATED).read_bytes() == made.read_bytes()
    before = repeated.instance.root / "code" / repeated.commits["repeat-settings"]
    assert not (before / REPEATED).exists()  # 다시 보내기 전의 코드 폴더에는 없다

    out = repeated.run_folder("repeat-2") / "results"
    stage, result = load(out / "stage.json"), load(out / "judge/result.json")
    assert stage["settings_sha256"] == result["settings_sha256"] == sha256(code / REPEATED)
    assert stage["scored"] is True and stage["failed"] == stage["remaining"] == []


def test_the_result_of_the_repeat_has_the_cells_of_the_settings_and_the_mark(repeated):
    cells = load(repeated.code / REPEATED)["repeat"]["cells"]
    # 판정은 소형 모델이 든 자리의 k 하나였다
    assert [(cell["base"], cell["k"]) for cell in cells] == [("s135", 1)]
    result = load(repeated.run_folder("repeat-2") / "results/judge/result.json")
    assert [one["cell"] for one in result["repeats"]] == cells and result["cells"] == []
    assert [set(one["by_world"]) for one in result["repeats"]] == [{"toy1-main-2003"}]
    assert result["counts_as_evidence"] is False and result["mark"] == "리허설(근거 아님)"
    without = "리허설이라 성공이 아닌 칸도 되풀이한다"
    assert result["repeat_run"]["without_success"] == without


def test_a_cut_repeat_is_continued_by_a_new_run(repeated):
    first, last = (repeated.run_folder(name) / "results" for name in ("repeat-1", "repeat-2"))
    done = manifest.read_done(first.parent)
    assert (done["status"], done["exit_code"]) == ("FAILED", -signal.SIGKILL)
    assert not (first / "judge").exists()

    log = (last.parent / "log.txt").read_text("utf-8").splitlines()
    (copied,) = [json.loads(line)["copied"] for line in log if '"copied"' in line]
    ended = [one.name for one in rehearse.shard_folders(first) if not shard.shard_problems(one)]
    everything = {one.name for one in rehearse.shard_folders(last)}
    assert everything == set(repeated.planned)
    assert copied == ended and set(repeated.left) == everything - set(ended) != set()
    for name in ended:  # 끝난 시각이 든 DONE까지 같다: 다시 돌지 않았다
        assert hashes(first / name) == hashes(last / name)
    answers = [first / name / "results/answers" / f"{name}.jsonl" for name in ended]
    assert any(path.is_file() for path in answers)
    assert (last / "judge/result.json").is_file() and (last / "judge/tables.md").is_file()


def test_the_collected_repeat_is_scored_judged_and_joined_again(repeated):
    part = parts(sections()["j"])
    score, judge, *compare, wiring = part["아"]
    for line in (score, judge, *compare):  # `cmp`와 `diff`의 종료 코드 0: 인스턴스의 것과 같은 bytes다
        repeated.line(line)
    assert [line.split()[0] for line in compare] == ["cmp", "diff"]
    on_instance = repeated.run_folder("repeat-2") / "results/judge"
    assert hashes(repeated.results / "repeat-rejudge") == hashes(on_instance)
    assert set(hashes(on_instance)) == {"result.json", "tables.md"}
    found = json.loads(repeated.line(wiring).stdout)
    assert found["misrouted"] == 0 and found["shards_not_checked"] == []
    assert set(found["checked_rows"]) == {"base", "ctx", "write", "wrong"}

    (join,), (listed,) = part["자"], part["차"]
    joined = json.loads(repeated.line(join, code=1).stdout)
    given = [Path(repeated.values["judge-result"]), on_instance / "result.json"]
    assert [one["sha256"] for one in joined["files"]] == list(map(sha256, given))
    before = json.loads(repeated.after_judgement)
    assert [one["sha256"] for one in before["files"]] == [sha256(given[0])]
    # 줄인 규모의 까닭 하나뿐이다: 판정 세계가 2000 하나다(등록한 것은 criteria.md 5.3절의 셋이다)
    why = (
        "결과가 쓴 세계가 ['toy1-main-2000', 'toy1-main-2001', 'toy1-main-2002']이 아니다: "
        "['toy1-main-2000']"
    )
    for shown in (before, joined):
        assert shown["stop"].startswith("판정 세계: ") and shown["stop"].endswith(why)
        assert "; " not in shown["stop"] and "whole" not in shown
    assert len(repeated.line(listed).stdout.splitlines()) == 6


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


def test_the_repeat_settings_are_compared_with_the_synced_commit(repeated, tmp_path):
    """되풀이의 시작 전 대조(`stages.prepare`)가 넘기는 짝: 되풀이 설정과 그 옆의 보정 결과."""
    pair = [REPEATED, PAIR[1]]
    assert not (repeated.code / ".git").exists() and stages.tree_problems(repeated.code) == []
    assert formats.committed_problems([REPEATED], repeated.code) == []
    assert formats.committed_problems([repeated.code / one for one in pair], repeated.code) == []
    code = shutil.copytree(repeated.code, tmp_path / "code")
    change_one_byte(code / REPEATED)
    assert formats.committed_problems(pair, code) == [f"{REPEATED} differs from the synced commit"]
    (problem,) = stages.tree_problems(code)
    assert f"changed file: '{REPEATED}'" in problem

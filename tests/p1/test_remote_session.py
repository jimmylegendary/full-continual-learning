"""원격 러너(`experiments.p1.remote`)를 가짜 원격 명령으로만 돈다.

가짜 실행기(`Instance`)는 받은 ssh·rsync 인자를 모두 적고, 정해 둔 것 밖의 명령이 오면
시험을 실패시킨다. 원격 도구(`fcl.runtime.remote`)는 진짜를 그대로 쓰고, bootstrap이 보내는
코드는 임시 git 저장소다. 실제 ssh와 rsync 실행, 네트워크 연결은 막아 둔다.
접속값은 문서용 주소(192.0.2.0/24)다.
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from experiments.p1.remote import __main__ as command
from experiments.p1.remote import common, steps
from experiments.p1.spk1.common import ids
from experiments.p1.spk1.common.codehash import REPO_ROOT
from fcl.runtime import manifest
from fcl.runtime.remote import cli as remote_cli
from fcl.runtime.remote import models as remote_models
from tests.p1 import tiny_model

HOST = "192.0.2.10"
USER = "fakeuser7"
REMOTE_DIR = "fake-remote-dir"
RUN = "n2-r1"
COMMIT_FIELD = "code_commit"
SECRETS = (HOST, USER, REMOTE_DIR, "secret-key-file", "known-hosts-fake")
INSTANCE_HOSTNAME = "gpu-instance-name-77"
LEAK = (
    f"ssh: connect to host {HOST} port 2222: {USER}@{HOST} /root/{REMOTE_DIR}/runs "
    "identity {key} {known}"
)

PROBE_TEXT = {
    "cat /etc/os-release": 'NAME="Ubuntu"\nPRETTY_NAME="Ubuntu 22.04.4 LTS"\n',
    "uname -r": "5.15.0-97-generic\n",
    "nvidia-smi": "| NVIDIA-SMI 550.54.15  Driver Version: 550.54.15   CUDA Version: 12.4 |\n",
    "python3 --version": "Python 3.10.12\n",
    "nproc": "16\n",
    "free -h": "       total  used\nMem:    62Gi   3Gi\n",
    "df -h": "Filesystem Size Used Avail Use% Mounted on\n/dev/vda1 100G 1G 99G 1% /\n",
}
STATUS_SCRIPT_TAIL = "--tail 0\n"

# prepare 앞의 읽기. 코드가 만든 글이 아니라 여기 적은 글과 견준다.
PRECHECK_SCRIPT = f"""d={REMOTE_DIR}
if [ -d "$d/venv" ]; then echo venv; fi
if [ -n "$(ls -A "$d/code" 2>/dev/null)" ]; then echo code; fi
if [ -e "$d/runs" ] && ! ls "$d/runs" >/dev/null 2>&1; then echo runs-unreadable; fi
for entry in "$d"/runs/*; do
  if [ -e "$entry" ] || [ -L "$entry" ]; then echo "run ${{entry##*/}}"; fi
done
if [ -e "$d/hf/hub/models--HuggingFaceTB--SmolLM2-135M-Instruct" ]; then echo "cache s135"; fi
if [ -e "$d/hf/hub/models--HuggingFaceTB--SmolLM2-360M-Instruct" ]; then echo "cache s360"; fi
echo end
"""


def status_script(run_id: str) -> str:
    return (
        f"set -eu\nroot=$(cd {REMOTE_DIR} && pwd)\n"
        'PYTHONPATH="$root/current" PYTHONDONTWRITEBYTECODE=1 \\\n'
        '  "$root/venv/bin/python" -m fcl.runtime.remote.job status \\\n'
        f'  --run-dir "$root/runs/{run_id}" --tail 0\n'
    )


class Clock:
    def __init__(self):
        self.t = 1000.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.t += seconds

    def now(self) -> str:
        at = datetime(2026, 12, 24, tzinfo=timezone.utc) + timedelta(seconds=int(self.t - 1000))
        return at.strftime("%Y-%m-%dT%H:%M:%SZ")


class Instance:
    """가짜 인스턴스. `kinds`는 받은 명령의 종류, `calls`는 인자 목록 전체다."""

    DURATIONS = {"bs-prepare": 2, "bs-files": 3, "bs-record": 1, "bs-verify": 1, "bs-uv": 4,
                 "bs-sync": 100, "bs-facts": 5, "bs-activate": 2}  # fmt: skip

    def __init__(self, clock: Clock):
        self.clock = clock
        self.calls: list[list[str]] = []
        self.kinds: list[str] = []
        self.unexpected: list[list[str]] = []
        self.venv = False
        self.code = False
        self.cached: set[str] = set()
        self.records: set[str] = set()
        self.lose_model: str | None = None  # 받은 뒤 cache에서 사라지는 기반
        self.runs: dict[str, dict] = {}
        self.probe_text = dict(PROBE_TEXT)
        self.probe_fail: set[str] = set()
        self.probe_partial: set[str] = set()  # 출력을 내고 0이 아닌 코드로 끝나는 읽기
        self.fail: set[str] = set()  # 실패시킬 종류
        self.download_seconds = {"135M": 30, "360M": 70}
        self.leak = ""
        self.commit = None

    # --- run의 상태 ---

    def add_run(self, run_id, states=("done",), status="OK", copy_done=None, corrupt=False):
        self.runs[run_id] = {"states": list(states), "status": status, "copy_done": copy_done,
                             "corrupt": corrupt, "last": None}  # fmt: skip

    # --- runner ---

    def __call__(self, argv, capture):
        argv = list(argv)
        self.calls.append(argv)
        kind, code, out, err = self._answer(argv)
        self.kinds.append(kind)
        self.clock.t += self.DURATIONS.get(kind, 1)
        if kind in ("bs-models-135M", "bs-models-360M"):
            self.clock.t += self.download_seconds[kind.split("-")[-1]] - 1
        if kind in self.fail or (kind.startswith("bs-models") and "bs-models" in self.fail):
            code, out, err = 1, "", "injected failure " + self.leak
        elif self.leak:
            err += self.leak + "\n"
            if not capture:
                out += self.leak + "\n"
        return subprocess.CompletedProcess(argv, code, out, err)

    def _answer(self, argv):
        if argv[0] == "ssh" and argv[-2] == f"{USER}@{HOST}":
            return self._ssh(argv[-1])
        if argv[0] == "rsync":
            return self._rsync(argv[3:])
        self.unexpected.append(argv)
        return "unexpected", 99, "", "unexpected command"

    def _ssh(self, script):
        if script in PROBE_TEXT:
            if script in self.probe_fail:
                return "probe", 127, "", f"sh: 1: {script.split()[0]}: not found"
            if script in self.probe_partial:
                return "probe", 1, self.probe_text[script], "df: /x: Transport endpoint is not connected"
            return "probe", 0, self.probe_text[script], ""
        if script == PRECHECK_SCRIPT:
            lines = ["venv"] * self.venv + ["code"] * self.code
            lines += [f"run {name}" for name in self.runs]
            lines += [f"cache {key}" for key in sorted(self.cached)]
            return "precheck", 0, "\n".join([*lines, "end"]) + "\n", ""
        if script == steps.models_script(self.connection()):
            lines = [
                f"{'present' if k in self.cached and k in self.records else 'missing'} {k}"
                for k in ids.BASES
            ]
            return "models-check", 0, "\n".join([*lines, "end"]) + "\n", ""
        for run_id, run in self.runs.items():
            if script == status_script(run_id):
                state = run["states"].pop(0) if len(run["states"]) > 1 else run["states"][0]
                run["last"] = state
                return "status", 0, json.dumps({"run_id": run_id, "state": state}) + "\n", ""
        if script.startswith("set -eu\nrm -f "):
            self.code = True
            return "bs-prepare", 0, "", ""
        if "sha256sum --quiet -c" in script:
            return "bs-verify", 0, "", ""
        if "astral.sh/uv/" in script:
            return "bs-uv", 0, "", ""
        if "sync --locked --extra cu128" in script:
            self.venv = True
            return "bs-sync", 0, "", ""
        if "fcl.runtime.facts" in script and "--require-cuda" in script:
            return "bs-facts", 0, "", ""
        if "fcl.runtime.remote.models " in script:
            specs = re.findall(r"--model (\S+)", script)
            keys = [k for k, b in ids.BASES.items() if steps.model_spec(b) in specs]
            if len(specs) == 1 and len(keys) == 1:
                if "bs-models" not in self.fail:
                    self.cached.add(keys[0])
                    self.records.add(keys[0])
                    if self.lose_model:
                        self.cached.discard(self.lose_model)
                return f"bs-models-{'135M' if keys[0] == 's135' else '360M'}", 0, "", ""
        if "ln -sfn" in script:
            return "bs-activate", 0, "", ""
        if "fcl.runtime.remote.job run" in script:
            run_id = re.search(r'run="\$root/runs/([^"]+)"', script).group(1)
            if "launch" not in self.fail:
                if run_id in self.runs:
                    return "launch", 1, "", "mkdir: File exists"
                self.add_run(run_id, **getattr(self, "next_run", {}))
            return "launch", 0, "4242 987654\n", ""
        self.unexpected.append(["ssh", script])
        return "unexpected", 99, "", "unexpected command"

    def _rsync(self, arguments):
        joined = " ".join(arguments)
        remote = f"{USER}@{HOST}:{REMOTE_DIR}/"
        if "--files-from=" in joined and remote + "code/" in joined:
            return "bs-files", 0, "", ""
        if "SYNC.json" in joined and "SYNC.sha256" in joined and remote + "code/" in joined:
            return "bs-record", 0, "", ""
        if remote + "env.json" in joined:
            folder = Path(arguments[-1])
            (folder / "env.json").write_text("{}")
            return "bs-copy", 0, "", ""
        found = re.search(rf"{re.escape(remote)}runs/([^/ ]+)/ ", joined)
        if found and found.group(1) in self.runs:
            self._fetch_into(found.group(1), Path(arguments[-1]))
            return "fetch", 0, "", ""
        self.unexpected.append(["rsync", *arguments])
        return "unexpected", 99, "", "unexpected command"

    def _fetch_into(self, run_id, folder):
        run = self.runs[run_id]
        shutil.rmtree(folder, ignore_errors=True)  # rsync --delete처럼 원격을 그대로 옮긴다.
        results = folder / "results"
        results.mkdir(parents=True)
        (results / "n2.json").write_text('{"a": 1}')
        (results / "tables.md").write_text("table")
        manifest.append_event(
            folder, "start", "2026-12-24T00:00:00Z", pid=4242,
            code_commit=self.commit or "c" * 40, code_content_sha256="d" * 64,
        )  # fmt: skip
        done = run["copy_done"]
        if done is None:  # 상태를 묻기 전이면 첫 상태가 지금 상태다.
            done = (run["last"] or run["states"][0]) == "done"
        if done:
            manifest.write_done(
                folder, run_id=run_id, exit_code=0 if run["status"] == "OK" else 1,
                status=run["status"], finished_at="2026-12-24T01:00:00Z",
                reason=None if run["status"] == "OK" else "exit code 1",
                outputs=manifest.hash_outputs(results)[0],
            )  # fmt: skip
        if run["corrupt"]:
            (results / "tables.md").write_text("changed")

    def connection(self):
        return command.resolve_connection(command.SimpleNamespace(), self.environ)


@pytest.fixture(autouse=True)
def no_real_transport(monkeypatch):
    """실제 ssh·rsync 실행과 네트워크 연결을 막는다."""

    class Guarded(subprocess.Popen):
        def __init__(self, args, *rest, **options):
            first = args if isinstance(args, (str, bytes)) else list(args)[0]
            if Path(os.fsdecode(first)).name in ("ssh", "rsync", "scp", "sftp"):
                raise AssertionError(f"a real transport command was started: {first}")
            super().__init__(args, *rest, **options)

    def refuse(*_):
        raise AssertionError("a test tried to open a network connection")

    monkeypatch.setattr(subprocess, "Popen", Guarded)
    monkeypatch.setattr(socket.socket, "connect", refuse)


@pytest.fixture(scope="module")
def repo(tmp_path_factory) -> Path:
    """bootstrap이 보내는 깨끗한 git 저장소."""
    folder = tmp_path_factory.mktemp("repo")
    (folder / "file.txt").write_text("content\n")
    git = ["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
           "-c", "commit.gpgsign=false"]  # fmt: skip
    for arguments in (["init", "-q", "-b", "main"], ["add", "--all"], ["commit", "-q", "-m", "i"]):
        subprocess.run([*git, *arguments], check=True, capture_output=True)
    return folder


class Runner:
    """러너의 명령줄을 가짜 인스턴스에 잇는다."""

    def __init__(self, tmp_path, repo):
        self.clock = Clock()
        self.instance = Instance(self.clock)
        self.repo = repo
        self.results = tmp_path / "results"
        key, known = tmp_path / "secret-key-file", tmp_path / "known-hosts-fake"
        key.write_text("not a key\n")
        known.write_text("")
        self.environ = {
            "FCL_REMOTE_HOST": HOST, "FCL_REMOTE_PORT": "2222", "FCL_REMOTE_USER": USER,
            "FCL_REMOTE_KEY_FILE": str(key), "FCL_REMOTE_KNOWN_HOSTS": str(known),
            "FCL_REMOTE_DIR": REMOTE_DIR,
        }  # fmt: skip
        self.instance.environ = self.environ
        self.instance.leak = ""
        self.leak = LEAK.format(key=key, known=known)
        self.out, self.err = "", ""

    def __call__(self, name, *arguments, run_id=RUN, job=("python", "-m", "x")):
        argv = [name, "--run-id", run_id, "--results-dir", str(self.results), *arguments]
        if name in ("prepare", "all"):
            argv += ["--repo", str(self.repo)]
        if name in ("launch", "all") and job:
            argv += ["--", *job]
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = command.main(
                argv, environ=self.environ, runner=self.instance, clock=self.clock,
                sleep=self.clock.sleep, now=self.clock.now,
            )  # fmt: skip
        self.out += out.getvalue()
        self.err += err.getvalue()
        return code

    def session(self) -> dict:
        return json.loads((self.results / "session.json").read_text(encoding="utf-8"))

    def steps(self) -> list[tuple[str, int]]:
        return [(one["step"], one["exit_code"]) for one in self.session()["steps"]]

    def markers(self) -> list[str]:
        return sorted(p.name for p in self.results.glob(f"{RUN}.*"))


@pytest.fixture
def run(tmp_path, repo):
    found = Runner(tmp_path, repo)
    yield found
    assert found.instance.unexpected == []


ALL_STEPS = ("probe", "prepare", "launch", "watch", "collect")


# --- 차례와 실패 ------------------------------------------------------------------------


def test_all_runs_the_five_steps_in_order(run):
    run.instance.next_run = {"states": ["running", "done"]}
    assert run("all", "--interval-s", "10") == 0
    assert run.steps() == [(name, 0) for name in ALL_STEPS]
    kinds = run.instance.kinds
    assert kinds[:7] == ["probe"] * 7
    assert kinds.index("precheck") < kinds.index("bs-prepare") < kinds.index("launch")
    assert kinds.index("launch") < kinds.index("status") < kinds.index("fetch")
    assert run.markers() == [f"{RUN}.collected"]
    for one in run.session()["steps"]:
        assert one["started_at"] and one["finished_at"] and one["run_id"] == RUN


def test_each_step_runs_on_its_own(run):
    assert run("probe") == 0
    assert set(run.instance.kinds) == {"probe"}
    assert run("prepare") == 0
    run.instance.next_run = {"states": ["done"]}
    assert run("launch") == 0
    assert run("watch") == 0
    assert run("collect") == 0
    assert run.steps() == [(name, 0) for name in ALL_STEPS]


def break_probe(run):
    run.instance.probe_fail = set(PROBE_TEXT)


def break_prepare(run):
    run.instance.fail = {"bs-sync"}


def break_launch(run):
    run.instance.fail = {"launch"}


def break_watch(run):
    run.instance.next_run = {"states": ["running"]}


def break_collect(run):
    run.instance.next_run = {"states": ["done"], "corrupt": True}


@pytest.mark.parametrize(
    "step, breaking, extra, code",
    [
        ("probe", break_probe, [], 1),
        ("prepare", break_prepare, [], 1),
        ("launch", break_launch, [], 1),
        ("watch", break_watch, ["--max-wait-s", "20", "--interval-s", "10"], 4),
        ("collect", break_collect, [], 1),
    ],
)
def test_a_failed_step_stops_the_later_steps(run, step, breaking, extra, code):
    breaking(run)
    assert run("all", *extra) == code
    expected = ALL_STEPS[: ALL_STEPS.index(step) + 1]
    assert [name for name, _ in run.steps()] == list(expected)
    assert run.steps()[-1] == (step, code)
    assert run.markers() == []
    # 원격 작업을 끊는 명령은 어디에도 없다.
    assert not any(re.search(r"\bkill\b|\bshutdown\b", " ".join(c)) for c in run.instance.calls)


@pytest.mark.parametrize(
    "name, arguments, job",
    [
        ("all", [], ()),
        ("launch", [], ()),
        ("probe", [], ("true",)),
        ("launch", ["--expect", "../x"], ("true",)),
        ("watch", ["--interval-s", "0"], ()),
        ("prepare", ["--requested-at", "2026-12-24T00:00:00"], ()),
        ("prepare", ["--requested-at", "2026-12-24T00:01:00Z",
                     "--reachable-at", "2026-12-24T00:00:00Z"], ()),
    ],
)
def test_bad_arguments_stop_before_the_instance(run, name, arguments, job):
    argv = [name, "--run-id", RUN, "--results-dir", str(run.results), *arguments]
    if job:
        argv += ["--", *job]
    err = io.StringIO()
    with redirect_stderr(err):
        try:
            code = command.main(argv, environ=run.environ, runner=run.instance)
        except SystemExit as stop:
            code = stop.code
    assert code == 2 and run.instance.calls == []


def test_a_results_folder_inside_a_work_tree_and_missing_environment_are_refused(run, repo):
    argv = ["probe", "--run-id", RUN, "--results-dir", str(repo / "results")]
    with redirect_stderr(io.StringIO()):
        assert command.main(argv, environ=run.environ, runner=run.instance) == 2
        argv[-1] = str(run.results)
        partial = {k: v for k, v in run.environ.items() if k != "FCL_REMOTE_HOST"}
        assert command.main(argv, environ=partial, runner=run.instance) == 2
    assert run.instance.calls == []


def test_a_used_run_id_is_not_launched_again(run):
    run.instance.next_run = {"states": ["done"]}
    assert run("all") == 0
    calls = len(run.instance.calls)
    assert run("all") == 2
    assert run("launch") == 2
    assert len(run.instance.calls) == calls


# --- probe ------------------------------------------------------------------------------


def test_probe_sends_only_the_seven_reads_of_the_document(run):
    assert run("probe") == 0
    sent = [c[-1] for c in run.instance.calls]
    assert sent == [
        "cat /etc/os-release", "uname -r", "nvidia-smi", "python3 --version", "nproc",
        "free -h", "df -h",
    ]  # fmt: skip
    document = (REPO_ROOT / "experiments/p1/n2_first_measurement.md").read_text(encoding="utf-8")
    section = document[document.index("## 3. M1") : document.index("## 4. M2")]
    method = next(line for line in section.split("\n") if line.startswith("**방법.**"))
    named = re.findall(r"`([^`]+)`", method)
    assert named == ["/etc/os-release", *sent[1:]]
    assert run.session()["probe"]["nproc"] == "16"
    assert run.session()["probe_errors"] == {}


def test_a_missing_command_gives_null_with_a_reason(run):
    run.instance.probe_fail = {"nvidia-smi"}
    run.instance.probe_text["nproc"] = ""
    assert run("probe") == 0
    session = run.session()
    assert session["probe"]["nvidia_smi"] is None and session["probe"]["nproc"] is None
    assert "127" in session["probe_errors"]["nvidia_smi"]
    assert session["probe_errors"]["nproc"]
    assert session["probe"]["python3"] == "Python 3.10.12"
    assert len(run.instance.calls) == 7  # 하나가 실패해도 나머지를 읽는다.


def test_a_read_that_ends_badly_keeps_only_what_df_wrote(run):
    run.instance.probe_partial = {"df -h", "free -h"}
    assert run("probe") == 0
    session = run.session()
    assert session["probe"]["df"] == PROBE_TEXT["df -h"].strip()
    assert session["probe"]["free"] is None
    assert "exit code 1" in session["probe_errors"]["df"]
    assert "exit code 1" in session["probe_errors"]["free"]
    assert "다 읽지 못했다" in run.err


def test_probe_keeps_only_the_kernel_release_of_uname(run):
    run.instance.probe_text["uname -r"] = (
        f"Linux {INSTANCE_HOSTNAME} 5.15.0-97-generic #1 SMP x86_64 {HOST}\n"
    )
    assert run("probe") == 0
    assert run.session()["probe"]["uname"] == "5.15.0-97-generic"
    text = (run.results / "session.json").read_text(encoding="utf-8")
    assert INSTANCE_HOSTNAME not in text and HOST not in text


# --- prepare ----------------------------------------------------------------------------


def registered_revisions() -> list[str]:
    readme = (REPO_ROOT / "experiments/p1/spk1/README.md").read_text(encoding="utf-8")
    row = next(line for line in readme.split("\n") if line.startswith("| 기반 | SmolLM2-135M"))
    return re.findall(r"(SmolLM2-\d+M-Instruct)\(revision `([0-9a-f]{40})`\)", row)


def test_prepare_measures_environment_and_each_download_on_its_own(run):
    at = ["--requested-at", "2026-12-24T00:00:00Z", "--reachable-at", "2026-12-24T00:01:35Z"]
    assert run("prepare", *at) == 0
    # 모델 없음, 135M만, 360M만의 세 번. 손으로 셈한 값:
    # 2+3+1+1+4+100+5+2 = 118, download 30과 70, 요청에서 접속까지 95.
    assert run.session()["timings_s"] == {
        "request_to_reachable": 95.0, "environment": 118.0,
        "download_s135": 30.0, "download_s360": 70.0,
    }  # fmt: skip
    method = run.session()["timings_method"]
    assert "[bootstrap]" in method and "download models" in method and "단조 시계" in method
    downloads = [c[-1] for c in run.instance.calls if "fcl.runtime.remote.models " in c[-1]]
    assert len(downloads) == 2
    registered = registered_revisions()
    assert [name for name, _ in registered] == ["SmolLM2-135M-Instruct", "SmolLM2-360M-Instruct"]
    for script, (name, revision) in zip(downloads, registered):
        assert re.findall(r"--model (\S+)", script) == [f"HuggingFaceTB/{name}@{revision}"]
    syncs = [c[-1] for c in run.instance.calls if "sync --locked" in c[-1]]
    assert len(syncs) == 3 and all("--extra cu128" in s for s in syncs)
    assert run.instance.kinds[-1] == "models-check"
    assert run.instance.kinds.count("bs-copy") == 1
    commit = run.session()["code_commit"]
    assert re.fullmatch(r"[0-9a-f]{40}", commit)
    assert "[bootstrap] download models" in run.out


def test_without_the_times_of_creation_the_request_time_is_null(run):
    assert run("prepare") == 0
    assert run.session()["timings_s"]["request_to_reachable"] is None


def test_a_model_missing_after_the_last_preparation_is_a_failure(run):
    run.instance.lose_model = "s135"
    assert run("prepare") == 1
    assert run.session()["steps"][-1]["models_missing"] == ["s135"]
    assert "s135" in run.err


def test_a_prepared_instance_keeps_the_cold_times(run):
    assert run("prepare") == 0
    first = run.session()["timings_s"]
    run.instance.download_seconds = {"135M": 1, "360M": 2}
    assert run("prepare") == 0
    session = run.session()
    assert session["timings_s"] == first
    warm = session["steps"][-1]["measured"]
    assert warm["environment"]["cold"] is False and warm["download_s135"]["cold"] is False


def test_what_the_instance_already_holds_gives_no_time(run):
    """이미 venv와 135M cache가 있는 곳에서 잰 시간은 처음 받는 시간이 아니다."""
    run.instance.venv = run.instance.code = True
    run.instance.cached = {"s135"}
    assert run("prepare") == 0
    session = run.session()
    assert session["timings_s"]["environment"] is None
    assert session["timings_s"]["download_s135"] is None
    assert session["timings_s"]["download_s360"] == 70.0
    measured = session["steps"][-1]["measured"]
    assert measured["environment"] == {"seconds": 118.0, "cold": False}
    assert measured["download_s135"] == {"seconds": 30.0, "cold": False}


def test_a_new_instance_is_not_mixed_into_an_old_results_folder(run):
    assert run("prepare") == 0
    before = run.session()["timings_s"]
    run.instance.venv = run.instance.code = False
    run.instance.cached.clear()
    calls = len(run.instance.calls)
    assert run("prepare") == 1
    assert run.instance.kinds[calls:] == ["precheck"]
    assert run.session()["timings_s"] == before


def test_the_check_before_a_new_instance_is_the_read_only_script(run):
    assert run("prepare") == 0
    assert run.instance.calls[0][-1] == PRECHECK_SCRIPT
    assert run.instance.kinds[:2] == ["precheck", "bs-prepare"]
    for word in ("rm ", "mv ", "mkdir", "ln ", "cp ", "> \"", "tee "):
        assert word not in PRECHECK_SCRIPT.replace(">/dev/null", "")


def test_a_prepared_instance_whose_runs_all_ended_is_prepared_again(run):
    run.instance.venv = run.instance.code = True
    run.instance.add_run("old-1", ["done"])
    run.instance.add_run("old-2", ["done"], status="FAILED")
    assert run("prepare") == 0
    sent = [c[-1] for c in run.instance.calls]
    assert sent[:3] == [PRECHECK_SCRIPT, status_script("old-1"), status_script("old-2")]
    assert run.instance.kinds[:4] == ["precheck", "status", "status", "bs-prepare"]


@pytest.mark.parametrize("state", ["running", "lost", "invalid", "missing"])
def test_a_run_that_is_not_done_stops_the_preparation(run, state):
    run.instance.venv = run.instance.code = True
    run.instance.add_run("old-1", ["done"])
    run.instance.add_run(RUN, [state])
    assert run("prepare") == 1
    assert run.instance.kinds == ["precheck", "status", "status"]
    assert f"{RUN}={state}" in run.err
    assert run.session()["steps"][-1]["found"]["run_states"] == {"old-1": "done", RUN: state}


def test_a_state_that_cannot_be_read_stops_the_preparation(run):
    run.instance.venv = run.instance.code = True
    run.instance.add_run("old-1", ["done"])
    run.instance.fail = {"status"}
    assert run("prepare") == 1
    assert run.instance.kinds == ["precheck", "status"]
    assert "old-1=알 수 없음" in run.err


def test_runs_of_an_unprepared_folder_stop_the_preparation(run):
    run.instance.add_run("old-1", ["lost"])
    assert run("prepare") == 1
    assert not any(kind.startswith("bs-") for kind in run.instance.kinds)


def test_two_preparations_do_not_run_in_one_results_folder(run):
    run.results.mkdir()
    lock = run.results / "prepare.lock"
    lock.write_text("pid=1\n")
    assert run("prepare") == 1
    assert run.instance.calls == [] and lock.read_text() == "pid=1\n"
    assert "PID" in run.err
    lock.unlink()
    assert run("prepare") == 0
    assert not lock.exists()


def test_the_lock_is_released_when_the_preparation_fails(run):
    run.instance.fail = {"bs-uv"}
    assert run("prepare") == 1
    assert not (run.results / "prepare.lock").exists()


def local_shell(folder: Path, script: str) -> list[str]:
    """원격에 보낼 읽기 script를 이 기계의 sh로 임시 폴더에서 돌린다."""
    done = subprocess.run(["sh", "-c", script], cwd=folder, capture_output=True, text=True,
                          timeout=60)  # fmt: skip
    assert done.returncode == 0 and done.stderr == "", done.stderr
    return done.stdout.splitlines()


def test_the_read_scripts_say_what_the_work_folder_holds(run, tmp_path):
    """두 읽기 script가 실제 shell에서 뜻대로 읽는다(폴더 모양은 bootstrap과 HF cache의 것)."""
    connection = run.instance.connection()
    precheck, models = steps.precheck_script(connection), steps.models_script(connection)
    root = tmp_path / REMOTE_DIR
    assert local_shell(tmp_path, precheck) == ["end"]
    assert local_shell(tmp_path, models) == ["missing s135", "missing s360", "end"]
    root.mkdir()
    (root / "code").mkdir()
    (root / "runs").mkdir()
    assert local_shell(tmp_path, precheck) == ["end"]
    (root / "venv").mkdir()
    (root / "code" / "abc").mkdir()
    (root / "runs" / "r1").mkdir()
    (root / "runs" / "r2").symlink_to("nowhere")
    base = ids.BASES["s135"]
    repo_folder = root / "hf" / "hub" / ("models--" + base.model_id.replace("/", "--"))
    snapshot = repo_folder / "snapshots" / base.revision
    snapshot.mkdir(parents=True)
    assert local_shell(tmp_path, precheck) == ["venv", "code", "run r1", "run r2", "cache s135",
                                               "end"]  # fmt: skip
    (repo_folder / "blobs").mkdir()
    for name in ("config.json", "model.safetensors"):
        (repo_folder / "blobs" / name).write_text("x")
        (snapshot / name).symlink_to(Path("..") / ".." / "blobs" / name)
    assert local_shell(tmp_path, models)[0] == "missing s135"  # 받기 기록이 없다.
    (root / "models").mkdir()
    name = f"{base.model_id.replace('/', '--')}@{base.revision}.json"
    (root / "models" / name).write_text("{}")
    assert local_shell(tmp_path, models) == ["present s135", "missing s360", "end"]
    (repo_folder / "blobs" / "model.safetensors").unlink()
    assert local_shell(tmp_path, models)[0] == "missing s135"


def test_the_record_name_is_the_one_the_download_writes(run, tmp_path):
    """받기 기록의 이름을 원격 도구의 받기 함수가 쓰는 이름과 맞춘다."""
    base = ids.BASES["s135"]
    snapshot = tmp_path / base.revision
    snapshot.mkdir()
    for name in ("config.json", "tokenizer.json", "model.safetensors"):
        (snapshot / name).write_text("{}")
    out = remote_models.download(
        steps.model_spec(base), ["*"], tmp_path, lambda **_: str(snapshot)
    )
    script = steps.models_script(run.instance.connection())
    assert f'"$d/models/{out.name}"' in script


# --- watch ------------------------------------------------------------------------------


def launched(run, **options):
    run.instance.next_run = options
    assert run("launch") == 0
    run.instance.calls.clear()
    run.instance.kinds.clear()


def test_watch_asks_every_thirty_minutes_and_fetches_what_is_there(run):
    launched(run, states=["running", "running", "running", "done"])
    assert run("watch") == 0
    assert run.clock.slept == [1800.0] * 3
    assert run.instance.kinds == ["status", "fetch"] * 3 + ["status"]
    fetches = run.session()["runs"][RUN]["fetches"]
    assert [f["fetch_exit_code"] for f in fetches] == [1, 1, 1]
    for one in fetches:
        assert one["copy_ok"] is False and "no DONE" in one["problem"] and one["final"] is False
    assert "연달아 3번" in run.err
    lines = [line for line in run.out.split("\n") if line.startswith("[watch]")]
    assert len(lines) == 4 and "상태=running" in lines[0]
    assert (run.results / ".partial" / RUN / "results" / "n2.json").is_file()


def test_watch_warns_only_from_the_third_fetch_of_one(run):
    launched(run, states=["running", "running", "done"])
    assert run("watch", "--interval-s", "60") == 0
    assert run.clock.slept == [60.0, 60.0]
    assert "연달아" not in run.err


@pytest.mark.parametrize("status, code", [("OK", 0), ("FAILED", 3)])
def test_a_run_that_ends_between_status_and_fetch_is_final(run, status, code):
    launched(run, states=["running"], status=status, copy_done=True)
    assert run("watch") == 0
    assert run.clock.slept == [] and run.instance.kinds == ["status", "fetch"]
    record = run.session()["runs"][RUN]
    assert record["finished_in_watch"] is True
    assert record["final_fetch"]["fetch_exit_code"] == code
    assert record["fetches"][-1]["final"] is True
    assert (run.results / RUN / "DONE").is_file() and run.markers() == []
    run.instance.kinds.clear()
    assert run("collect") == code
    assert run.instance.kinds == []  # 확정된 사본은 다시 받지 않는다.
    name = f"{RUN}.collected" if code == 0 else f"{RUN}.collected-not-ok"
    assert run.markers() == [name]


def test_watch_stops_at_the_longest_wait_without_ending_the_run(run):
    launched(run, states=["running"])
    assert run("watch", "--interval-s", "100", "--max-wait-s", "250") == 4
    assert run.clock.slept[:2] == [100.0, 100.0]
    assert sum(run.clock.slept) <= 250
    assert "최대 시간" in run.err and "끊지 않았다" in run.err
    assert set(run.instance.kinds) == {"status", "fetch"}


@pytest.mark.parametrize("state", ["lost", "invalid", "missing"])
def test_watch_does_not_start_a_new_run_for_a_run_it_cannot_settle(run, state):
    launched(run, states=[state])
    assert run("watch") == 5
    assert "launch" not in run.instance.kinds
    assert "멈췄다는 뜻이 아니다" in run.err
    assert run.instance.kinds == ["status"] + (["fetch"] if state != "missing" else [])


def test_watch_goes_on_when_the_status_cannot_be_read(run):
    launched(run, states=["done"])
    run.instance.fail = {"status"}
    assert run("watch", "--interval-s", "10", "--max-wait-s", "35") == 4
    assert run.instance.kinds == ["status"] * 5
    assert "연달아 3번" in run.err


def test_launch_passes_the_expected_files_to_the_remote_tool(run):
    run.instance.next_run = {"states": ["done"]}
    assert run("launch", "--expect", "n2.json", "--expect", "tables.md",
               job=("python", "-m", "experiments.p1.n2", "--gpu-class", "24")) == 0  # fmt: skip
    (script,) = [c[-1] for c in run.instance.calls]
    assert "--expect=n2.json" in script and "--expect=tables.md" in script
    assert "python -m experiments.p1.n2 --gpu-class 24" in script
    record = run.session()["runs"][RUN]
    assert record["remote_pid"] == 4242 and record["expect"] == ["n2.json", "tables.md"]


# --- collect ----------------------------------------------------------------------------


def test_collect_marks_a_good_copy_after_checking_it(run):
    launched(run, states=["done"])
    assert run("watch") == 0
    assert run("collect") == 0
    assert run.markers() == [f"{RUN}.collected"]
    marker = (run.results / f"{RUN}.collected").read_text(encoding="utf-8")
    assert marker.startswith("회수 완료\n") and "인스턴스를 끝낸다" in marker
    record = run.session()["runs"][RUN]
    assert record["files"] == 2 and record["copy_ok"] is True and record["run_status"] == "OK"
    assert record["code_commit"] == "c" * 40


def test_collect_marks_a_copy_of_a_run_that_is_not_ok_apart(run):
    launched(run, states=["done"], status="FAILED")
    assert run("watch") == 0
    assert run("collect") == 3
    assert run.markers() == [f"{RUN}.collected-not-ok"]
    marker = (run.results / f"{RUN}.collected-not-ok").read_text(encoding="utf-8")
    assert marker.startswith("회수 완료, run은 OK 아님\n")


@pytest.mark.parametrize(
    "status, code, marker", [("OK", 0, "collected"), ("FAILED", 3, "collected-not-ok")]
)
def test_collect_that_fetches_itself_marks_by_the_exit_code_of_fetch(run, status, code, marker):
    launched(run, states=["done"], status=status)
    assert run("collect") == code
    assert run.instance.kinds == ["fetch"] and run.markers() == [f"{RUN}.{marker}"]
    assert run.session()["runs"][RUN]["fetches"][-1]["fetch_exit_code"] == code


def test_collect_leaves_no_marker_for_an_unfinished_run(run):
    launched(run, states=["running"])
    assert run("collect") == 1
    assert run.markers() == [] and "no DONE" in run.err


def test_collect_leaves_no_marker_for_a_bad_argument_of_the_tool(run, monkeypatch):
    launched(run, states=["done"])
    real = remote_cli.main

    def refusing(argv, **options):
        return 2 if argv[0] == "fetch" else real(argv, **options)

    monkeypatch.setattr(common.remote_cli, "main", refusing)
    assert run("collect") == 2
    assert run.markers() == []


def test_an_existing_copy_that_no_longer_matches_is_not_marked(run):
    launched(run, states=["done"])
    assert run("watch") == 0 and run("collect") == 0
    (run.results / RUN / "results" / "n2.json").write_text("damaged")
    run.instance.kinds.clear()
    assert run("collect") == 1
    assert run.instance.kinds == [] and run.markers() == []
    assert "mismatched" in run.err
    assert run.session()["runs"][RUN]["copy_ok"] is False
    assert [f["by"] for f in run.session()["runs"][RUN]["fetches"]][-2:] == ["collect"] * 2


# --- 접속값 -----------------------------------------------------------------------------


@pytest.mark.parametrize("failing", [set(), {"bs-sync"}, {"launch"}, {"status"}])
def test_connection_values_never_appear(run, failing):
    run.instance.leak = run.leak
    run.instance.fail = failing
    run.instance.probe_text["uname -r"] = f"Linux {HOST} 5.15.0-97-generic\n"
    run.instance.probe_text["df -h"] = PROBE_TEXT["df -h"] + run.leak + "\n"
    run.instance.probe_fail = {"nvidia-smi"}
    run.instance.next_run = {"states": ["running", "done"]}
    run("all", "--interval-s", "10", "--max-wait-s", "30", "--accept-new-host-key")
    text = run.out + run.err
    for path in run.results.rglob("*"):
        if path.name == "session.json" or path.name.startswith(f"{RUN}."):
            text += path.read_text(encoding="utf-8")
    for value in (*SECRETS, run.environ["FCL_REMOTE_KEY_FILE"],
                  run.environ["FCL_REMOTE_KNOWN_HOSTS"]):  # fmt: skip
        assert value not in text, value
    assert "[가림]" in text


# --- 소스와 도움말 ----------------------------------------------------------------------


def test_the_sources_hold_no_command_that_makes_or_ends_an_instance():
    folder = REPO_ROOT / "experiments" / "p1" / "remote"
    sources = sorted(folder.glob("*.py"))
    assert len(sources) >= 4
    clouds = r"\b(runcrate|oci|aws|gcloud|az|vastai|runpodctl|flyctl|nebius|hcloud|doctl)\b"
    calls = r"(?i)\b(create|terminate|destroy)[\w-]*\s*\(|instances?\s+(create|terminate|destroy)"
    for path in sources:
        text = path.read_text(encoding="utf-8")
        assert re.findall(clouds, text) == [], path.name
        assert re.findall(calls, text) == [], path.name


def test_the_help_says_who_ends_the_instance(capsys):
    for arguments in (["--help"], ["collect", "--help"], ["all", "--help"]):
        with pytest.raises(SystemExit) as stopped:
            command.main(arguments)
        assert stopped.value.code == 0
        assert re.search("표지를 본 사람이 인스턴스를 끝낸다", capsys.readouterr().out)


def test_the_help_says_how_to_release_a_dead_lock(capsys):
    with pytest.raises(SystemExit):
        command.main(["--help"])
    text = capsys.readouterr().out
    assert "prepare.lock" in text and "PID" in text and "지운다" in text


# --- session.json과 M07의 tables --------------------------------------------------------


@pytest.fixture(scope="module")
def measured(tmp_path_factory) -> Path:
    """첫 실측의 M1·M2를 소형 모델로 돈 n2.json. 그 값은 증거가 아니다."""
    folder = tmp_path_factory.mktemp("n2")
    tiny_model.build(folder / "model", 0)
    environment = {**os.environ, "OMP_NUM_THREADS": "2", "PYTHONDONTWRITEBYTECODE": "1",
                   "PYTHONPATH": str(REPO_ROOT)}  # fmt: skip
    done = subprocess.run(
        [sys.executable, "-m", "experiments.p1.n2", "--rehearsal", "--items", "m1", "m2",
         "--base-dir", f"tiny={folder / 'model'}", "--out", str(folder / "out")],
        cwd=REPO_ROOT, env=environment, capture_output=True, text=True, timeout=900,
    )  # fmt: skip
    assert done.returncode == 0, done.stdout + done.stderr
    return folder / "out" / "n2.json"


def cells(text: str, name: str) -> list[str]:
    (line,) = [line for line in text.split("\n") if line.startswith(f"| {name} |")]
    return [cell.strip() for cell in line.strip("|").split("|")][1:]


def test_the_session_fills_the_tables_of_the_first_measurement(run, measured, tmp_path):
    at = ["--requested-at", "2026-12-24T00:00:00Z", "--reachable-at", "2026-12-24T00:01:40Z"]
    assert run("probe") == 0 and run("prepare", *at) == 0
    out = tmp_path / "tables.md"
    from experiments.p1.n2 import __main__ as n2

    argv = ["tables", "--result", str(measured), "--session", str(run.results / "session.json")]
    assert n2.main([*argv, "--out", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert cells(text, "OS와 kernel")[0] == "Ubuntu 22.04.4 LTS, kernel 5.15.0-97-generic"
    assert cells(text, "GPU driver, driver가 알리는 CUDA")[0] == "driver 550.54.15, CUDA 12.4"
    assert cells(text, "처음 들어 있던 Python")[0] == "Python 3.10.12"
    assert cells(text, "vCPU 수, RAM, 남은 디스크")[0] == "vCPU 16, RAM 62Gi, 남은 디스크 99G"
    assert cells(text, "만들기 요청 → 접속 가능")[0] == "100 s"
    assert cells(text, "환경 준비(Python과 패키지)")[0] == "118 s"
    assert cells(text, "가중치 받기 135M(bytes, 시간)")[0].endswith("시간 30 s")
    assert cells(text, "가중치 받기 360M(bytes, 시간)")[0].endswith("시간 70 s")
    assert cells(text, "합: 요청 → 첫 forward")[0].endswith(" s")
    assert "시간을 잰 방법(session)" in text


def test_an_existing_session_is_extended_and_not_erased(run):
    run.results.mkdir()
    before = {
        "run_id": "earlier", "steps": [{"step": "probe", "run_id": "earlier"}],
        "timings_s": {"request_to_reachable": 12.0, "environment": None,
                      "download_s135": None, "download_s360": None},
        "probe": {"nproc": "8"}, "note": "kept",
    }  # fmt: skip
    (run.results / "session.json").write_text(json.dumps(before), encoding="utf-8")
    run.instance.probe_fail = {"nproc"}
    assert run("probe") == 0
    at = ["--requested-at", "2026-12-24T00:00:00Z", "--reachable-at", "2026-12-24T00:01:40Z"]
    assert run("prepare", *at) == 0
    session = run.session()
    assert session["note"] == "kept"
    assert session["steps"][0] == before["steps"][0]
    assert [one["step"] for one in session["steps"]] == ["probe", "probe", "prepare"]
    assert session["timings_s"]["request_to_reachable"] == 12.0  # 앞 값이 남고
    assert session["steps"][-1]["measured"]["request_to_reachable"] == {"seconds": 100.0}  # 덧붙는다.
    assert session["probe"]["nproc"] == "8"  # 읽지 못한 값이 앞 값을 지우지 않는다.


def test_an_unreadable_session_stops_before_the_instance(run):
    run.results.mkdir()
    (run.results / "session.json").write_text("{broken", encoding="utf-8")
    assert run("probe") == 1
    assert run.instance.calls == []
    assert (run.results / "session.json").read_text(encoding="utf-8") == "{broken"

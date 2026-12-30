"""P0-1의 종료 gate: 실제 명령으로 UJ0 ①~⑦을 돌고 단계마다 PASS, FAIL, NOT RUN을 적는다.

    python experiments/p0/gate/run_gate.py --base local:<모델 id>[@<revision>] --model-dir <폴더> \\
        --out-dir <새 폴더>

부르는 것은 `fcl`, `fcl-eval`과 세계의 명령(`python -m fcl.bench.data`, `python -m fcl.bench.audit`)의 자식
프로세스뿐이다. 판정은 `gate_judge`가 결과 폴더의 기록으로 한다.

무작위 초기화 모델은 `--rehearsal`로만 돈다. **리허설은 종료 gate가 아니다**: 결과에 `rehearsal: true`와
`counts_as_exit_gate: false`가 찍힌다. 범위는 arm 둘, 칸 셋, 렌더링 둘로 고정이고 `--reduced`는 리허설에서만
받는다.

`--out-dir`에 쓰는 것(생략하면 `FCL_RESULTS_DIR`):

- `gate_result.json`: 단계와 조건의 상태, 근거, 돌지 못한 것
- `plan.json`, `after.json`: 실행의 앞과 뒤에 적은 사실
- `commands/`: 명령마다의 인자, 종료 코드, 출력. 폴더 이름은 `<out>`, `<model>` 같은 표지로 바꾼다
- `world/`, `audit.json`: 세계와 그 감사
- `batch/`, `repeat-1/`, `repeat-2/`: `fcl eval`의 run과 보고서
- `session/`, `without/`: ⑥과 ⑦의 run 둘과, 철회할 조각만 없는 세계

종료 코드: 0 모두 PASS, 1 FAIL이 있다, 2 거부(인자가 틀렸거나 시작 조건이 PASS가 아니다), 4 FAIL은 없지만
NOT RUN이 있다. 끝난 결과 폴더는 `gate_judge.py <결과 폴더>`로 다시 판정한다.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True  # 코드 폴더에 파일이 생기면 원격의 대조가 이 run을 INVALID로 닫는다

import contextlib  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import shutil  # noqa: E402
import signal  # noqa: E402
import stat  # noqa: E402
import subprocess  # noqa: E402
import time  # noqa: E402
import uuid  # noqa: E402
from collections.abc import Callable, Sequence  # noqa: E402
from pathlib import Path  # noqa: E402

import gate_judge as judging  # noqa: E402
import gate_world  # noqa: E402

from fcl.contracts import files, vocab  # noqa: E402
from fcl.contracts.canon import parse_json  # noqa: E402
from fcl.contracts.errors import (  # noqa: E402
    FEED_NOT_CLOSED,
    GROUP_NOT_AVAILABLE,
    REVISION_MISMATCH,
    ContractError,
    FormatError,
)
from fcl.contracts.protocol import DTYPES  # noqa: E402
from fcl.runtime.args import StrictParser  # noqa: E402
from fcl.runtime.code_state import code_root, read_code_state  # noqa: E402
from fcl.runtime.manifest import hash_outputs, sha256_file  # noqa: E402
from fcl.runtime.paths import RESULTS_DIR_ENV, check_under_results, real_path  # noqa: E402

SCHEMA_VERSION = "fcl.gate-result/v1"
GROUP = "transformer"
SPLIT = "dev"
SESSION_ARM = judging.CONTEXT_ARM
_NOT_CODE = {".git", ".venv"}
_STDERR_KEPT = 4000  # 글자. 뒤에서부터


def _parser() -> StrictParser:
    parser = StrictParser(prog="run_gate.py", description="UJ0 ①~⑦을 실제 명령으로 돈다")
    parser.add_argument("--base", required=True, help="local:<모델 id>[@<revision>]")
    parser.add_argument("--model-dir", required=True, type=Path, help="모델 파일이 있는 폴더")
    parser.add_argument("--tokenizer-dir", type=Path, help="tokenizer.json의 폴더. 기본값은 모델 폴더")
    parser.add_argument("--world-dir", type=Path, help="dev 세계 폴더. 없으면 만든다")
    parser.add_argument("--device", default="cpu", help="기본값 cpu")
    parser.add_argument("--dtype", choices=DTYPES, default="float32", help="기본값 float32")
    parser.add_argument("--out-dir", type=Path,
                        help=f"비었거나 없는 폴더. 기본값은 환경 변수 {RESULTS_DIR_ENV}")  # fmt: skip
    parser.add_argument("--rehearsal", action="store_true",
                        help="무작위 초기화 모델의 리허설. 종료 gate가 아니다")  # fmt: skip
    parser.add_argument("--reduced", action="store_true",
                        help="리허설에서만: 관측 렌더링과 in, over2 칸으로 줄인다")  # fmt: skip
    return parser


# --- 폴더의 사실 -----------------------------------------------------------------------------------


def _walk(root: Path, skipped: frozenset | set = frozenset()) -> list[str]:
    """`root` 아래의 모든 이름(폴더 포함). 읽지 못하면 오류다."""

    def stop(error: OSError):
        raise error

    found = []
    for top, folders, names in os.walk(root, onerror=stop):
        if Path(top) == root:
            folders[:] = [name for name in folders if name not in skipped]
            names = [name for name in names if name not in skipped]  # worktree의 .git은 파일이다
        found += [Path(top, name).relative_to(root).as_posix() for name in (*folders, *names)]
    return sorted(found)


def _file_hashes(folder: Path) -> dict[str, str]:
    """폴더의 파일별 sha256. Hugging Face cache의 link는 따라간다."""
    return {name: sha256_file(folder / name) for name in _walk(folder)
            if stat.S_ISREG(os.stat(folder / name).st_mode)}  # fmt: skip


def _marked(mark: str) -> list[int]:
    """환경에 `mark`가 든 프로세스. 이 스크립트가 띄운 것과 그 자손만 걸린다."""
    found = []
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            environ = Path("/proc", name, "environ").read_bytes()
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            continue  # 끝났거나 다른 사용자의 프로세스다
        if mark.encode() in environ:
            found.append(int(name))
    return found


# --- 실행 -----------------------------------------------------------------------------------------


class Gate:
    """결과 폴더 하나에 명령을 차례로 돌고 그 기록을 남긴다."""

    def __init__(self, options, out: Path):
        self.options, self.out = options, out
        self.model = real_path(options.model_dir)
        self.tokenizer = real_path(options.tokenizer_dir or options.model_dir)
        self.code = code_root()
        self.scope = judging.REDUCED if options.reduced else judging.SCOPE
        self.mark = f"fcl-gate-{uuid.uuid4().hex}"
        self.environ = {
            **os.environ,
            RESULTS_DIR_ENV: os.fspath(out),
            "PYTHONDONTWRITEBYTECODE": "1",
            # runtime까지 넘어가는 이름에 표지를 둔다. 남은 프로세스를 이것으로 찾는다
            "PATH": os.pathsep.join((os.environ.get("PATH", os.defpath), f"/nonexistent/{self.mark}")),
        }
        self.place: tuple[str, ...] = ()  # models check가 확인한 장치, dtype, W
        self.plan: dict = {}

    def __truediv__(self, name: str) -> Path:
        return self.out / name

    # 명령

    def masked(self, value):
        """폴더의 경로를 표지로 바꾼 값. 결과를 다른 곳으로 옮겨 읽는다."""
        if isinstance(value, dict):
            return {key: self.masked(inner) for key, inner in value.items()}
        if isinstance(value, list | tuple):
            return [self.masked(inner) for inner in value]
        if isinstance(value, str):
            for path, name in ((self.out, "<out>"), (self.model, "<model>"),
                               (self.tokenizer, "<tokenizer>"), (self.code, "<code>")):  # fmt: skip
                value = value.replace(os.fspath(path), name)
        return value

    def command(self, name: str, *argv: object, **facts) -> dict:
        """실제 명령 하나를 자식 프로세스로 돌고 기록한다. `facts`는 기록에 더할 것이다."""
        program, *arguments = map(str, argv)
        started = time.monotonic()
        ended = subprocess.run(
            [_program(program), *arguments], cwd=self.code, env=self.environ, check=False,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )  # fmt: skip
        seconds = round(time.monotonic() - started, 2)
        left, after_kill = self._end_left()
        record = {
            "name": name,
            "order": len(self._names()) + 1,
            "argv": self.masked([program, *arguments]),
            "exit_code": ended.returncode,
            "seconds": seconds,
            "output": self.masked(_parsed(ended.stdout)),
            "stderr": self.masked(ended.stderr.decode(errors="replace"))[-_STDERR_KEPT:],
            "processes_left": left,
            "processes_after_kill": after_kill,
            **facts,
        }
        self.write(f"{judging.COMMANDS}/{name}.json", record)
        print(f"{name}: exit {ended.returncode} after {record['seconds']} s", flush=True)
        return record

    def _names(self) -> list[str]:
        return os.listdir(self / judging.COMMANDS)

    def _end_left(self) -> tuple[int, int]:
        """(명령이 끝난 뒤에 남은 자손의 수, 그것을 끝낸 뒤에 다시 센 수). 유료 인스턴스에 남지 않게 끝낸다."""
        left = self._wait_for_none()
        for pid in left:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
        return len(left), len(self._wait_for_none()) if left else 0

    def _wait_for_none(self) -> list[int]:
        """남은 자손이 없어지기를 5초까지 기다리고, 그래도 남은 것을 돌려준다."""
        limit = time.monotonic() + 5
        while (left := _marked(self.mark)) and time.monotonic() < limit:
            time.sleep(0.1)
        return left

    def script(self, name: str, lines: Sequence, **facts) -> dict:
        """명령의 줄을 파일로 쓰고 `fcl script`로 돈다."""
        path = self / f"scripts/{name}.jsonl"
        path.parent.mkdir(exist_ok=True)
        path.write_text(
            "".join(json.dumps(_text(line), ensure_ascii=False) + "\n" for line in lines),
            encoding="utf-8",
        )
        return self.command(name, "fcl", "script", "--file", path, **facts)

    def write(self, name: str, record: dict) -> None:
        text = json.dumps(record, ensure_ascii=False, indent=1, allow_nan=False)
        (self / name).write_text(text + "\n", encoding="utf-8")

    # 단계

    def start(self) -> list[dict]:
        """시작 조건. 매긴 결과를 돌려준다."""
        (self / judging.COMMANDS).mkdir(parents=True)
        self.plan = {
            "rehearsal": self.options.rehearsal, "base": self.options.base,
            "scope": {name: list(values) for name, values in self.scope.items()},
            "world_given": self.options.world_dir is not None,
            **self.surroundings(),
        }  # fmt: skip
        self.write(judging.PLAN_FILE, self.plan)
        at = ("--device", self.options.device, "--dtype", self.options.dtype)
        checked = self.command("models-check", "fcl", "models", "check", "--base", self.options.base,
                               "--model-dir", self.model, *at, "--json")  # fmt: skip
        if checked["exit_code"] == 0:
            self.place = (*at, "--served-w", str(checked["output"]["served_w"]))
            is_random = judging.is_random_init(checked["output"]["model"])
            if is_random == self.options.rehearsal and not self.plan["code"]["dirty"]:
                self.world()
        return judging.judge(judging.Facts(self.out), ("start",))

    def surroundings(self) -> dict:
        """실행 전후에 같아야 하는 것."""
        names = _walk(self.code, _NOT_CODE)
        return {
            "code": read_code_state(self.code),
            "code_files": {"count": len(names), "names": names},
            "model_files": {
                "model": _file_hashes(self.model),
                "tokenizer": _file_hashes(self.tokenizer),
            },
        }

    def world(self) -> None:
        """세계를 만들거나 준 세계를 옮겨 오고 감사한다."""
        world = self / judging.WORLD
        if self.options.world_dir is None:
            seeds = self.command("world-seeds", "python", "-m", "fcl.bench.data", "seeds",
                                 "--split", SPLIT, "--count", 1)  # fmt: skip
            if seeds["exit_code"] != 0:  # 그 출력은 seed가 아니다
                return
            made = self.command("world-generate", "python", "-m", "fcl.bench.data", "generate",
                                "--split", SPLIT, "--seed", str(seeds["output"]).strip(),
                                "--tokenizer", self.tokenizer, "--out", world)  # fmt: skip
            if made["exit_code"] != 0:
                return
        else:
            shutil.copytree(self.options.world_dir, world, symlinks=True)
        self.command("world-audit", "python", "-m", "fcl.bench.audit", "world", "--world", world,
                     "--tokenizer", self.tokenizer, "--out", self / judging.AUDIT_FILE)  # fmt: skip

    def later_groups(self) -> None:
        """① hope와 melete의 거부."""
        later = self / "later"
        self.script("later-groups", [
            _refused(GROUP_NOT_AVAILABLE, "session", "start", "--group", group, *self.opening("ctx-full"),
                     "--state", later / "state" / group, "--runs-dir", later / "runs")
            for group in judging.LATER_GROUPS
        ])  # fmt: skip

    def opening(self, arm: str) -> tuple:
        return ("--base", self.options.base, "--model-dir", self.model, *self.place, "--arm", arm)

    def eval(self, name: str, folder: str, arms, renderings, tiers) -> dict:
        return self.command(
            name, "fcl", "eval", "--suite", "tr1b", "--layer", "S", "--worlds", SPLIT,
            "--world-dir", self / judging.WORLD, "--base", self.options.base, "--model-dir", self.model,
            *self.place, "--arms", ",".join(arms), "--rendering", ",".join(renderings),
            "--volume", ",".join(tiers), "--runs-dir", self / folder, "--json",
        )  # fmt: skip

    def batch(self) -> None:
        """②~⑤ 묶음 실행과 장부의 확인."""
        ended = self.eval("eval", judging.BATCH, **self.scope)
        runs = self / judging.BATCH
        if not isinstance(ended["output"], dict):
            return
        head = ended["output"].get("ledger_head")
        if head is not None:
            self.command("ledger-verify", "fcl-eval", "ledger", "verify", "--ledger",
                         runs / "ledger.tsv", "--expected-head", head)  # fmt: skip
        shown = [row["run_id"] for row in ended["output"].get("runs", ())
                 if row["arm"] == SESSION_ARM]  # fmt: skip
        if shown:
            self.command("ledger-show", "fcl", "ledger", "show", "--run", runs / shown[0], "--json")

    def session(self) -> None:
        """⑥ 저장, 중단, 다른 기반의 거부, 재개와 ⑦ 철회, 비교 세션."""
        world = gate_world.World(self / judging.WORLD)
        chosen, reasked = world.choose(), _first_of_each_type(world)
        self.plan["session"] = {"reasked": reasked, "retracted": vars(chosen)}
        self.write(judging.PLAN_FILE, self.plan)

        place = self / judging.SESSION
        state, runs = place / "state" / judging.SESSION_RUN, place / "runs"
        run = runs / judging.SESSION_RUN
        on = ("--state", state)
        questions = ("--set", self / judging.WORLD / files.QUESTION_FILES["gen"])
        stream = files.STREAM_FILES[gate_world.RENDERING]
        first = self.script("session-first", [
            ("session", "start", "--group", GROUP, *self.opening(SESSION_ARM), *on, "--runs-dir", runs,
             "--run-id", judging.SESSION_RUN, "--world-dir", self / judging.WORLD,
             "--rendering", gate_world.RENDERING, "--volume", gate_world.TIER,
             "--on-stop", "suspend"),
            _refused(FEED_NOT_CLOSED, "task", *on, *questions),
            ("experience", "add", *on, "--session-file", self / judging.WORLD / stream),
            ("experience", "close", *on),
            ("task", *on, *questions),
            ("save", *on, "--snapshot", judging.BEFORE_STOP),
            ("session", "stop", *on),
        ])  # fmt: skip
        if first["exit_code"] != 0:
            return

        resume = ("session", "resume", *on, "--run", run, "--model-dir", self.model)
        model_id = self.options.base.partition("@")[0]
        others = [
            _refused(REVISION_MISMATCH, *resume, "--base", base)
            for base in (f"{model_id}-another", f"{model_id}@{'1' * 40}")
        ]
        self.script("other-base", others, session_before=_digest(run=run, state=state))
        self.add("other-base", session_after=_digest(run=run, state=state))

        second = self.script("session-second", [
            (*resume, "--base", self.options.base, "--on-stop", "close"),
            ("experience", "close", *on),
            *(("ask", *on, *questions, "--item", item) for item in reasked),
            ("source", "retract", *on, "--root", chosen.root_id),
            ("experience", "close", *on),
            ("task", *on, *questions),
            ("save", *on, "--snapshot", judging.AFTER_RETRACT),
            ("session", "stop", *on),
        ])  # fmt: skip
        if second["exit_code"] != 0:
            return
        self.command("session-report", "fcl", "report", "--run", run, "--oracle-dir",
                     self / judging.WORLD / "oracle", "--json")  # fmt: skip
        self.command("session-ledger", "fcl", "ledger", "show", "--run", run, "--json")
        self.without(world, chosen.piece_id, stream)

    def without(self, world: gate_world.World, piece_id: str, stream: str) -> None:
        """⑦의 비교: 세계 없는 세션에 그 조각만 뺀 stream을 처음부터 넣고 같은 문항을 묻는다."""
        fewer = self / "without"
        gate_world.write_without(world, piece_id, fewer)
        asked = self / "without-questions.gen.jsonl"
        gate_world.write_questions(world, asked)
        place = self / judging.SESSION
        on = ("--state", place / "state" / judging.COMPARED_RUN)
        self.script("session-without", [
            ("session", "start", "--group", GROUP, *self.opening(SESSION_ARM), *on,
             "--runs-dir", place / "runs", "--run-id", judging.COMPARED_RUN, "--on-stop", "close"),
            ("experience", "add", *on, "--session-file", fewer / stream, "--cell", gate_world.TIER),
            ("experience", "close", *on),
            ("task", *on, "--set", asked),
            ("session", "stop", *on),
        ])  # fmt: skip

    def add(self, name: str, **facts) -> None:
        """명령의 기록에 그 뒤에 안 것을 더한다."""
        path = f"{judging.COMMANDS}/{name}.json"
        self.write(path, {**judging.read_json(self / path), **facts})

    def repeats(self) -> None:
        """같은 설정의 run 둘. 폴더가 달라 run id가 같아도 따로 돈다."""
        for name in judging.REPEATS:
            self.eval(name, name, judging.ARMS, (gate_world.RENDERING,), (gate_world.TIER,))

    def finish(self) -> None:
        self.write(judging.AFTER_FILE, self.surroundings())


STAGES: tuple[Callable[[Gate], None], ...] = (
    Gate.later_groups, Gate.batch, Gate.session, Gate.repeats, Gate.finish,
)  # fmt: skip


def _program(name: str) -> str:
    """이 Python과 같은 환경의 명령."""
    return sys.executable if name == "python" else os.fspath(Path(sys.executable).with_name(name))


def _parsed(data: bytes):
    """명령의 출력: JSON 하나, `fcl script`의 줄들, 그 밖이면 글."""
    text = data.decode(errors="replace")
    with contextlib.suppress(FormatError):
        return parse_json(data)
    with contextlib.suppress(FormatError):
        return [parse_json(line) for line in data.splitlines()]
    return text


def _text(line):
    if isinstance(line, dict):
        return {**line, "argv": [str(word) for word in line["argv"]]}
    return [str(word) for word in line]


def _refused(code: str, *argv: object) -> dict:
    """그 코드로 거부되어야 하는 줄."""
    return {"argv": argv, "expect_error": code}


def _digest(**folders: Path) -> dict:
    """폴더마다의 파일별 sha256과 그 수. 아무것도 hash하지 않은 대조는 수가 0이라 드러난다."""
    found = {}
    for name, folder in folders.items():
        hashes, irregular = hash_outputs(folder)
        found[name] = {"count": len(hashes), "files": hashes, "irregular": irregular}
    return found


def _first_of_each_type(world: gate_world.World) -> list[str]:
    """다시 물을 여섯 문항: 과제 종류(되묻기 포함)마다 첫 문항과, 남은 것 가운데 첫 문항."""
    order = [item.item_id for item in world.items]
    chosen = [
        next(item.item_id for item in world.items if item.type == name) for name in vocab.TASK_TYPES
    ]
    return [*chosen, next(item for item in order if item not in chosen)]


# --- 시작 전에 거부할 것 ------------------------------------------------------------------------------


def _check_folders(options) -> None:
    """모델과 tokenizer의 폴더를 열 수 있는가. 맞는 모델인지는 models check가 본다."""
    for folder in (options.model_dir, options.tokenizer_dir):
        if folder is not None:
            os.scandir(folder).close()


def _out_folder(options) -> Path:
    """쓸 폴더. 비었거나 없어야 하고, 코드와 입력 폴더의 밖이다."""
    if options.out_dir is None and not os.environ.get(RESULTS_DIR_ENV):
        raise FormatError(f"--out-dir or the environment variable {RESULTS_DIR_ENV} is needed")
    out = check_under_results(options.out_dir or os.environ[RESULTS_DIR_ENV], os.environ)
    inputs = [options.model_dir, options.tokenizer_dir, options.world_dir]
    for folder in (code_root(), *(real_path(path) for path in inputs if path is not None)):
        if out.is_relative_to(folder):
            raise FormatError("the output folder is outside the code, model and world folders")
    out.mkdir(parents=True, exist_ok=True)
    if os.listdir(out):
        raise FormatError("the output folder is not empty")
    return out


def _check_world(folder: Path | None) -> None:
    """준 세계가 dev인가. 다른 분할이면 manifest 말고는 열지 않는다."""
    if folder is not None:
        split = files.read_world_manifest(real_path(folder))["split"]
        if split != SPLIT:
            raise FormatError(f"--world-dir is of the split {split}, not {SPLIT}")


# --- 본체 -----------------------------------------------------------------------------------------


def run(options, out: Path, stages: Sequence[Callable[[Gate], None]] = STAGES) -> dict:
    """gate를 돌고 쓴 결과 레코드를 돌려준다. `stages`는 시작 조건 뒤에 돌 것이다."""
    started = time.monotonic()
    gate, errors, values = Gate(options, out), [], {}
    try:
        steps = gate.start()
    except Exception as error:
        errors.append(f"start: {type(error).__name__}: {error}")
        steps = judging.not_run("시작 조건을 확인하지 못했다", ("start",))
    refused = judging.overall(steps) != judging.PASS
    later = tuple(judging.STEPS)[1:]
    if refused:
        steps += judging.not_run("시작 조건에서 멈췄다", later)
    else:
        for stage in stages:
            try:
                stage(gate)
            except Exception as error:  # 뒤 단계는 돈다. 기록이 없는 조건은 PASS가 되지 못한다
                errors.append(f"{stage.__name__}: {type(error).__name__}: {error}")
        facts = judging.Facts(out)
        steps += judging.judge(facts, later)
        try:  # 판정에 들지 않는 값이다. 구하지 못했으면 까닭의 종류를 남긴다
            values = judging.retraction_values(facts)
        except Exception as error:
            values = {"error": type(error).__name__}

    source = gate.plan.get("code", {}).get("source")
    record = {
        "schema_version": SCHEMA_VERSION,
        **judging.conclude(steps, errors, gate.scope, options.rehearsal),
        "base": options.base,
        "place": list(gate.place),
        "scope": gate.plan.get("scope"),
        "code": gate.plan.get("code"),
        "elapsed_s": round(time.monotonic() - started, 1),
        "steps": steps,
        "not_passed": judging.not_passed(steps),
        "values": {"retraction": values},
        "limits": judging.limits(source),
        "errors": gate.masked(errors),
    }
    gate.write(judging.RESULT_FILE, record)
    return record


def _tell(record: dict) -> None:
    for step in record["steps"]:
        print(f"{step['status']:8}{step['step']} {step['title']}")
    judging.tell_steps(record["steps"], record["errors"])
    note = " (리허설, 종료 gate가 아니다)" if record["rehearsal"] else ""
    print(f"gate: {record['status']}, exit {record['exit_code']} after {record['elapsed_s']} s{note}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    options = parser.parse_args(argv)
    if options.reduced and not options.rehearsal:
        parser.error("--reduced goes with --rehearsal only: a real run has one scope")
    try:
        _check_folders(options)
        _check_world(options.world_dir)
        out = _out_folder(options)
    except (ContractError, OSError, ValueError) as error:
        told = error if isinstance(error, ContractError) else type(error).__name__
        print(f"refused: {told}", file=sys.stderr)
        return judging.EXIT_REFUSED
    record = run(options, out)
    _tell(record)
    return record["exit_code"]


if __name__ == "__main__":
    sys.exit(main())

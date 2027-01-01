"""종료 gate의 판정: 결과 폴더의 기록만 읽어 UJ0 ①~⑦과 두 묶음의 조건을 매긴다.

명령을 부르지 않는다. 읽는 것은 `run_gate.py`가 남긴 `plan.json`과 `commands/`, 그리고 제품이 남긴 run
폴더와 보고서다. 그래서 받아 온 결과 폴더에서도 같은 판정을 다시 할 수 있다.

조건 하나는 함수 하나다. 참이 아니거나 기록을 읽지 못하면 FAIL이고, 기댈 명령이 돌지 않았으면 NOT RUN이다.
단계는 조건이 모두 PASS일 때만 PASS다. 조건이 연 명령과 run은 근거에 저절로 적힌다.

    python experiments/p0/gate/gate_judge.py <결과 폴더>

이렇게 부르면 끝난 결과 폴더를 기록에서 다시 판정한다. 저장된 판정은 읽지 않고(`errors`만 잇는다) 아무것도
쓰지 않는다. 종료 코드는 `run_gate.py`의 것과 같다.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True  # 부르는 것만으로 코드 폴더에 파일이 생기지 않는다

import argparse  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
from collections import Counter, defaultdict  # noqa: E402
from collections.abc import Callable, Mapping, Sequence  # noqa: E402
from dataclasses import dataclass  # noqa: E402
from functools import cached_property  # noqa: E402
from pathlib import Path  # noqa: E402

import gate_world  # noqa: E402

from fcl.bench.eval.wording import REHEARSAL  # noqa: E402
from fcl.cli.commands import RANDOM_INIT_REVISION  # noqa: E402
from fcl.contracts import files, ledger, scoring, vocab  # noqa: E402
from fcl.contracts.canon import parse_json, root_id  # noqa: E402
from fcl.contracts.errors import (  # noqa: E402
    ARM_NOT_AVAILABLE,
    FEED_NOT_CLOSED,
    GROUP_NOT_AVAILABLE,
    REVISION_MISMATCH,
    ContractError,
)
from fcl.runtime import manifest as records  # noqa: E402
from fcl.runtime.args import StrictParser  # noqa: E402
from fcl.runtime.paths import real_path  # noqa: E402
from fcl.runtime.recorder import METRICS_NAME  # noqa: E402

PASS, FAIL, NOT_RUN = "PASS", "FAIL", "NOT RUN"
EXIT_PASS, EXIT_FAIL, EXIT_REFUSED, EXIT_NOT_RUN = 0, 1, 2, 4
_EXITS = {PASS: EXIT_PASS, FAIL: EXIT_FAIL, NOT_RUN: EXIT_NOT_RUN}

ARMS = ("base", "ctx-full")
SCOPE = {"arms": ARMS, "tiers": tuple(vocab.TIERS), "renderings": vocab.RENDERINGS}
REDUCED = {"arms": ARMS, "tiers": ("in", "over2"), "renderings": ("obs",)}
CONTEXT_ARM = "ctx-full"
OVER_LIMIT = "over2"  # ctx-full이 답하지 못하는 칸
CODE_SOURCES = ("git", "bootstrap")
LATER_GROUPS = (
    ("hope", "hope", ARM_NOT_AVAILABLE),
    ("melete", "mel-full", GROUP_NOT_AVAILABLE),
)

# 돌기로 한 명령. 세계를 받은 실행은 세계를 만드는 둘을 돌지 않는다
WORLD_MAKERS = ("world-seeds", "world-generate")
PLANNED = (
    "models-check", *WORLD_MAKERS, "world-audit", "later-groups", "eval", "ledger-verify",
    "ledger-show", "session-first", "other-base", "session-second", "session-report",
    "session-ledger", "session-without", "repeat-1", "repeat-2",
)  # fmt: skip

SCORE_META, CARRIED = "score_meta.json", "carried.jsonl"
SCORE_COMPARISONS = "score_comparisons.sha256"
# 닫은 run의 DONE의 목록에 꼭 있어야 하는 것과, DONE 뒤에 생겨 그 목록에 없는 것. 뒤의 것은 채점기의
# 목록과 같다(그 모듈은 arm의 코드를 부르므로 import하지 않고 시험이 견준다)
MUST_BE_LISTED = (
    records.MANIFEST_NAME, records.EVENTS_NAME, METRICS_NAME, scoring.PREDICTIONS_FILE,
)  # fmt: skip
AFTER_DONE = (records.DONE_NAME, CARRIED, scoring.RESULT_FILE, SCORE_META, SCORE_COMPARISONS)

# 세션을 여닫는 이벤트. 중단 없이 돈 run과 한 번 중단하고 이은 run의 차례
MARKS = ("start", "suspend", "resume", "end")
UNBROKEN = ["start", "end"]

# 되풀이한 두 run의 manifest에서 같아야 하는 칸
SAME_SETTINGS = {
    "data": ("world_sha256", "tiers", "rendering"),
    "model": ("id", "revision", "files", "dtype"),
    "execution": ("arm_manifest_sha256", "readout_mode", "device"),
}

# 다른 기반을 거부한 글로 본 단계. runtime 쪽은 fcl/runtime이 REVISION_MISMATCH에 싣는 글이다
AT_COMMAND, AT_RUNTIME, AT_UNKNOWN = "명령의 대조(runtime을 띄우기 전)", "runtime의 적재나 복원", "미확인"
REFUSED_AT = {
    AT_COMMAND: ("the base this run was sealed with",),
    AT_RUNTIME: (
        "the suspended run has another",
        "the backend opened another model",
        "the backend opened another revision",
        "the base weights are not those of the suspended run",
        "the snapshot is of another base model",
        " is not a pinned model",
        " is pinned at ",
        " is a pinned model but the folder is marked as random-init",
        "a random-init model has no revision ",
        ": missing model files ",
        " is not the file of the pinned revision",
    ),
}

# --- 결과 폴더의 자리 ------------------------------------------------------------------------------

RESULT_FILE = "gate_result.json"
PLAN_FILE = "plan.json"
AFTER_FILE = "after.json"
COMMANDS = "commands"
WORLD, AUDIT_FILE = "world", "audit.json"
BATCH = "batch"
REPEATS = ("repeat-1", "repeat-2")
SESSION = "session"  # ⑥과 ⑦의 run 둘. 아래에 runs/와 state/가 있다
SESSION_RUN, COMPARED_RUN = "gate-session", "gate-without"
BEFORE_STOP, AFTER_RETRACT = "before-stop", "after-retract"  # 저장본의 이름

STEPS = {
    "start": "시작 조건: 모델, 코드, 세계",
    "①": "세션 시작",
    "②": "정보를 시간순으로 투입",
    "③": "마지막 과제",
    "④": "채점과 보고",
    "⑤": "arm과 분량을 바꿔 반복",
    "⑥": "저장, 종료, 재시작, 복원",
    "⑦": "정보의 철회 뒤 재평가",
    "determinism": "재현: 같은 설정의 run 둘, 가중치와 모델 파일의 불변",
    "outputs": "산출물의 자리와 남은 프로세스",
}

# 실제 명령으로 닿지 못하는 것. 조건이 아니고 단계의 상태에 들지 않는다
SNAPSHOT_CHECK = {
    "what": "복원이 저장본의 revision과 가중치 hash를 견주어 거부하는 검사(REVISION_MISMATCH, V0-21)",
    "status": "실제 명령으로는 NOT RUN",
    "why": "session resume은 봉인한 manifest의 기반을 열고, 다른 기반을 주면 runtime을 띄우기 전에 거부한다",
    "covered_by": [
        "tests/p0/test_runtime_store.py::test_a_snapshot_of_another_base_or_arm_is_not_restored",
        "tests/p0/test_runtime_resume.py::test_another_base_model_does_not_take_the_state",
    ],
}
KEPT_RUNTIME = {
    "what": "명령 사이에 runtime을 살려 두는 길(FIFO)",
    "status": NOT_RUN,
    "why": "원격 실행에서 쓰지 않는 길이다. 이 스크립트는 fcl script와 fcl eval만 쓴다",
    "covered_by": ["tests/p0/test_cli_journey.py"],
}
REMOTE_WRAPPER = {
    "what": "원격 감싸개(python -m fcl.runtime.remote run)를 지난 실행",
    "status": NOT_RUN,
    "why": "이 실행의 코드는 git 작업 폴더의 것이다. 결과 폴더를 지정하는 조건만 원격과 같다",
    "covered_by": [],
}
UNSEEN_PROCESSES = {
    "what": "표지를 지웠거나 /proc에서 읽히지 않는 프로세스, 끝나지 않는 명령",
    "status": NOT_RUN,
    "why": "표지가 환경에 남아 있고 /proc에서 읽히는 프로세스만 센다. 명령에는 시간 한도를 두지 않는다",
    "covered_by": [],
}


class NotRun(Exception):
    """기댈 명령이 돌지 않았다."""


# --- 기록 읽기 -------------------------------------------------------------------------------------


def read_json(path: Path):
    return parse_json(path.read_bytes())


def read_lines(path: Path) -> list[dict]:
    return [parse_json(line) for line in path.read_bytes().splitlines()]


def is_random_init(model: Mapping) -> bool:
    """`models check`가 보인 모델이 무작위 초기화인가."""
    return model["revision"] == RANDOM_INIT_REVISION


def script_line(record: Mapping, *words: str, nth: int = 0) -> dict:
    """`fcl script`가 낸 줄 가운데 그 이름의 명령의 `nth`째 결과."""
    name = " ".join(words)
    found = [row for row in record["output"] if row["command"] == name]
    if len(found) <= nth:
        raise ValueError(f"the script did not reach {name}")
    return found[nth]


@dataclass
class Run:
    """run 폴더 하나."""

    folder: Path

    @property
    def run_id(self) -> str:
        return self.folder.name

    @cached_property
    def manifest(self) -> dict:
        return records.read_manifest(self.folder)

    @cached_property
    def result(self) -> dict:
        return scoring.read_result(self.folder / scoring.RESULT_FILE)

    @cached_property
    def meta(self) -> dict:
        return read_json(self.folder / SCORE_META)

    @cached_property
    def events(self) -> list[dict]:
        return read_lines(self.folder / "events.jsonl")

    @cached_property
    def rows(self) -> list[dict]:
        return ledger.parse_metrics((self.folder / METRICS_NAME).read_bytes())

    @cached_property
    def predictions(self) -> list[dict]:
        return read_lines(self.folder / scoring.PREDICTIONS_FILE)

    @cached_property
    def reasks(self) -> list[dict]:
        return read_lines(self.folder / "outputs/reasks.jsonl")

    @cached_property
    def carried(self) -> list[dict]:
        path = self.folder / CARRIED
        return read_lines(path) if records.may_exist(path) else []

    @cached_property
    def task_calls(self) -> list[dict[str, list[dict]]]:
        """과제 구간마다 {문항: 호출들}. 호출이 없는 구간은 빠진다.

        `calls.jsonl`에는 구간이 없다. 장부의 생성 호출 행과 같은 차례이므로 줄을 짝지어 구간을 안다.
        """
        calls = read_lines(self.folder / "outputs/calls.jsonl")
        found: dict[tuple, dict] = {}
        for row, call in zip(self.generated, calls, strict=True):
            if any(row[name] != call[name] for name in ("item_or_piece_id", "retry_index")):
                raise ValueError("calls.jsonl and metrics.jsonl are not in the same order")
            # 없는 문항을 물으면 KeyError다: 빈 목록을 주는 사전은 없는 문항을 있는 것으로 만든다
            segment = found.setdefault((row["clock_id"], row["segment_seq"]), {})
            segment.setdefault(row["item_or_piece_id"], []).append(call)
        return list(found.values())

    @property
    def generated(self) -> list[dict]:
        """장부의 생성 호출 행."""
        return [row for row in self.rows
                if row["row_type"] == "call" and row["call_kind"] == "generate"]  # fmt: skip

    @property
    def marks(self) -> list[dict]:
        """세션을 여닫은 이벤트."""
        return [row for row in self.events if row["event"] in MARKS]

    def state_digests(self, event: str) -> list[str]:
        return [row["state_digest"] for row in self.events if row["event"] == event]

    def answered(self) -> dict[str, set[str]]:
        """칸 → 답이 있는 문항(옮긴 것 포함)."""
        found = defaultdict(set)
        for row in (*self.predictions, *self.carried):
            found[row["tier"]].add(row["item_id"])
        return found


class Facts:
    """결과 폴더 하나. 조건이 연 명령과 run을 적어 둔다."""

    def __init__(self, out: Path):
        self.out = out
        self.plan = read_json(out / PLAN_FILE)
        self.rehearsal: bool = self.plan["rehearsal"]
        self.scope: Mapping = self.plan["scope"]
        self.opened: tuple[set, set] = (set(), set())
        self._runs: dict[Path, Run] = {}

    def command(self, name: str) -> dict:
        path = self.out / COMMANDS / f"{name}.json"
        if not records.may_exist(path):
            raise NotRun(f"the command {name} did not run")
        self.opened[0].add(name)
        return read_json(path)

    def done(self, name: str) -> dict:
        """0으로 끝난 명령."""
        record = self.command(name)
        if record["exit_code"] != 0:
            raise ValueError(f"the command {name} ended with {record['exit_code']}")
        return record

    def run(self, *place: str) -> Run:
        folder = self.out.joinpath(*place)
        self.opened[1].add(folder.name)
        return self._runs.setdefault(folder, Run(folder))

    @property
    def model(self) -> dict:
        # 부를 때마다 연다: 값을 간직하면 뒤의 조건의 근거에 이 명령이 빠진다
        return self.done("models-check")["output"]["model"]

    @cached_property
    def cuts(self) -> dict:
        return files.read_cuts(self.out / WORLD / files.CUTS_FILE)

    @cached_property
    def world(self) -> gate_world.World:
        return gate_world.World(self.out / WORLD)

    @cached_property
    def world_hash(self) -> str:
        """결과 폴더의 세계에서 지금 다시 계산한 hash."""
        return files.world_hash(self.out / WORLD)

    def _of(self, command: str, folder: str, count: int) -> dict[tuple[str, str], Run]:
        """명령의 출력이 보인 run `count`개. 출력의 이름표가 run manifest의 것과 다르면 ValueError다."""
        listed = self.command(command)["output"]["runs"]
        found = {(row["arm"], row["rendering"]): self.run(folder, row["run_id"]) for row in listed}
        if not len(listed) == len(found) == len({row["run_id"] for row in listed}) == count:
            raise ValueError(f"{command} does not show {count} different runs")
        for pair, run in found.items():
            if pair != (run.manifest["execution"]["arm"], run.manifest["data"]["rendering"]):
                raise ValueError(f"{command} shows {run.run_id} as {'/'.join(pair)}")
        return found

    @property
    def batch(self) -> dict[tuple[str, str], Run]:
        """묶음 실행의 run. (arm, 렌더링)마다 하나이고 하나라도 없으면 ValueError다."""
        found = self._of("eval", BATCH, len(self.scope["arms"]) * len(self.scope["renderings"]))
        wanted = {(arm, name) for name in self.scope["renderings"] for arm in self.scope["arms"]}
        if missing := wanted - set(found):
            raise ValueError(f"no run of {sorted('/'.join(pair) for pair in missing)}")
        return found

    def repeat(self, name: str) -> dict[tuple[str, str], Run]:
        self.done(name)
        return self._of(name, name, len(self.scope["arms"]))

    @property
    def session(self) -> Run:
        self.command("session-first")
        return self.run(SESSION, "runs", SESSION_RUN)

    @property
    def compared(self) -> Run:
        self.command("session-without")
        return self.run(SESSION, "runs", COMPARED_RUN)

    def snapshot(self, name: str) -> dict:
        return read_json(self.out / SESSION / "state" / SESSION_RUN / "snapshots" / f"{name}.json")


# --- 조건 -----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Condition:
    step: str
    name: str
    text: str
    judge: Callable[[Facts], tuple[bool, dict]]


CONDITIONS: list[Condition] = []


def condition(step: str, name: str):
    """함수는 (참인가, 값)을 돌려준다. docstring이 조건의 글이다."""

    def add(judge):
        CONDITIONS.append(Condition(step, name, " ".join(judge.__doc__.split()), judge))
        return judge

    return add


def _each(runs: Mapping, holds: Callable[[Run], bool]) -> tuple[bool, list[str]]:
    """모든 run이 지키는가와 어긴 run."""
    broken = []
    for run in runs.values():
        try:
            kept = holds(run)
        except Exception as error:  # 읽지 못한 기록은 어긋난 것이다
            broken.append(f"{run.run_id} ({type(error).__name__})")
            continue
        if not kept:
            broken.append(run.run_id)
    return not broken and bool(runs), broken


def _reasons(found: Mapping[str, Sequence[str]]) -> list[str]:
    return [f"{what}: {', '.join(names)}" for what, names in found.items() if names]


def _not_closed(run: Run) -> list[str]:
    """온전히 닫힌 run이 아닌 까닭. 비었으면 `DONE`이 OK이고 폴더의 파일이 그 목록 그대로다."""
    try:
        done = records.read_done(run.folder)
    except (OSError, ValueError, RecursionError) as error:
        return [f"DONE cannot be read ({type(error).__name__})"]
    seen = records.verify_outputs(run.folder, done)
    return _reasons({
        "status": [done["status"]] if done["status"] != "OK" else [],
        "another run_id": [done["run_id"]] if done["run_id"] != run.run_id else [],
        "not listed": sorted(set(MUST_BE_LISTED) - set(done["outputs"])),
        "missing": seen["missing"],
        "mismatched": seen["mismatched"],
        "irregular": [str(entry["path"]) for entry in seen["irregular"]],
        "unexpected": sorted(set(seen["unexpected"]) - set(AFTER_DONE)),
    })  # fmt: skip


def _sha256(path: Path) -> str | None:
    return records.sha256_file(path) if records.may_exist(path) else None


def _not_scored(run: Run) -> list[str]:
    """채점 파일이 지금의 이 run을 채점한 것이 아닌 까닭: 어긋난 칸의 이름."""
    pairs = {
        "run_id": (run.meta["run_id"], run.run_id),
        "result_sha256": (run.meta["result_sha256"], _sha256(run.folder / scoring.RESULT_FILE)),
        "manifest_sha256": (run.meta["manifest_sha256"], _sha256(run.folder / records.MANIFEST_NAME)),
        "done_sha256": (run.meta["done_sha256"], _sha256(run.folder / records.DONE_NAME)),
        "carried_sha256": (run.result.get("carried_sha256"), _sha256(run.folder / CARRIED)),
    }
    return [name for name, (told, found) in pairs.items() if told != found]


def _each_told(runs: Mapping, find: Callable[[Run], list[str]]) -> tuple[bool, dict[str, list[str]]]:
    """모든 run이 지키는가와, 어긴 run마다의 까닭. `find`는 까닭의 목록을 준다."""
    told = {}
    for run in runs.values():
        try:
            found = find(run)
        except Exception as error:  # 읽지 못한 기록은 어긋난 것이다
            found = [type(error).__name__]
        if found:
            told[run.run_id] = found
    return not told and bool(runs), told


def _same_tokenizer(run: Run) -> bool:
    """세계를 자른 tokenizer가 모델의 것인가. 적히지 않았으면 알 수 없고, 그것은 같은 것이 아니다."""
    of_world = run.manifest["data"].get("reference_tokenizer_sha256")
    return of_world is not None and of_world == run.manifest["model"]["tokenizer_sha256"]


def _ended(facts: Facts, names: Sequence[str]) -> tuple[dict[str, int], list[str]]:
    """(0이 아닌 코드로 끝난 명령, 기록이 없는 명령)."""
    wrong, missing = {}, []
    for name in names:
        try:
            code = facts.command(name)["exit_code"]
        except NotRun:
            missing.append(name)
            continue
        if code != 0:
            wrong[name] = code
    return wrong, missing


# 시작 조건. 하나라도 PASS가 아니면 `run_gate`는 여기서 멈춘다


@condition("start", "models-check")
def _models_check(facts):
    """첫 확인: 그 모델 폴더로 fcl models check가 성공한다."""
    record = facts.command("models-check")
    if record["exit_code"] != 0:
        return False, {"exit_code": record["exit_code"], "stderr": record["stderr"]}
    model = facts.model
    return True, {"id": model["id"], "revision": model["revision"], "files": len(model["files"])}


@condition("start", "model-kind")
def _model_kind(facts):
    """기본 실행은 고정 revision의 모델, --rehearsal은 무작위 초기화 모델에서만 돌고, 범위가 정해 둔 둘(전체, 줄인 것) 가운데 하나다."""
    found = is_random_init(facts.model)
    known = is_scope(facts.scope, SCOPE) or is_scope(facts.scope, REDUCED)
    return found == facts.rehearsal and known, {
        "rehearsal": facts.rehearsal, "random_init": found, "scope": facts.scope,
    }  # fmt: skip


@condition("start", "code-clean")
def _code_clean(facts):
    """코드가 커밋된 그대로이고 출처가 git이나 bootstrap이다."""
    code = facts.plan["code"]
    return code["dirty"] is False and code["source"] in CODE_SOURCES, {"code": code}


@condition("start", "world-audit")
def _world_audit(facts):
    """세계를 만들었으면 그 명령들이, 그리고 세계의 감사가 0으로 끝났고, dev 세계이며 그 뒤로 그대로다."""
    if facts.plan.get("world_given") is False:  # 이 칸이 없는 옛 기록은 commands-ended가 FAIL로 만든다
        wrong, missing = _ended(facts, WORLD_MAKERS)
        if wrong:
            return False, {"wrong_exit": wrong, "missing": missing}
        if missing:
            raise NotRun(f"the commands {', '.join(missing)} did not run")
    record = facts.command("world-audit")
    audit = read_json(facts.out / AUDIT_FILE)
    found = facts.world_hash
    about = audit["world"]
    good = (
        record["exit_code"] == audit["exit_code"] == 0
        and about["split"] == "dev"
        and about["world_sha256"] == found
    )
    return good, {"split": about["split"], "seed": about["seed"], "world_sha256": found,
                  "failed": audit["failed"]}  # fmt: skip


# ① 세션 시작


@condition("①", "opened")
def _opened(facts):
    """models check와 session start가 능력, 한도 W, arm 설정의 hash, state digest를 보인다."""
    checked = facts.done("models-check")["output"]
    opened = script_line(facts.command("session-first"), "session", "start")["result"]
    values = {"served_w": checked["served_w"], "abilities": checked["abilities"],
              "arm_manifest_sha256": opened["arm_manifest_sha256"],
              "state_digest": opened["state_digest"]}  # fmt: skip
    return all(values.values()) and opened["model"] == checked["model"], values


@condition("①", "sealed-model")
def _sealed_model(facts):
    """봉인된 manifest의 모델, 가중치의 출처, 코드가 시작 때 확인한 것과 같고, 세션의 세계를 자른 tokenizer가 모델의 것이다."""
    model, code = facts.model, facts.plan["code"]
    origin = "random-init" if facts.rehearsal else "pinned-revision"
    revision = None if facts.rehearsal else model["revision"]

    def holds(run):
        sealed = run.manifest["model"]
        return (
            (sealed["id"], sealed["revision"], sealed["weights_origin"])
            == (model["id"], revision, origin)
            and sealed["files"] == model["files"]
            and all(run.manifest["code"][name] == code[name] for name in ("commit", "dirty"))
        )

    good, broken = _each({**facts.batch, "session": facts.session}, holds)
    tokenizer = _same_tokenizer(facts.session)  # 묶음의 run은 same-path가 본다
    return good and tokenizer, {
        "weights_origin": origin, "commit": code["commit"], "broken": broken,
        "session_tokenizer_matches": tokenizer,
    }  # fmt: skip


@condition("①", "later-groups-refused")
def _later_groups(facts):
    """hope/hope와 melete/mel-full이 각각 올바른 등록표 오류로 거부되고 아무것도 생기지 않는다."""
    lines = facts.done("later-groups")["output"]
    told = {group: line["error"] for (group, _, _), line in zip(LATER_GROUPS, lines, strict=True)}
    good = all(
        line["expected"] is True and line["error"]["code"] == expected
        for (_, _, expected), line in zip(LATER_GROUPS, lines, strict=True)
    )
    left = [name for name in ("runs", "state") if records.may_exist(facts.out / "later" / name)]
    return good and not left, {"errors": told, "created": left}


# ② 투입


@condition("②", "root-ids")
def _root_ids(facts):
    """experience add가 조각마다 보인 root ID가 세계의 글에서 계산한 것과 차례까지 같다."""
    added = script_line(facts.command("session-first"), "experience", "add")["result"]["pieces"]
    shown = [row["root_id"] for row in added]
    return shown == facts.world.roots(), {"pieces": len(shown), "first": shown[:1]}


@condition("②", "source-ledger")
def _source_ledger(facts):
    """source ledger에 조각마다 순서, 시각, root ID가 넣은 차례로 남는다."""
    cells = {name: facts.cuts[name][facts.scope["tiers"][-1]]["pieces"]
             for name in facts.scope["renderings"]}  # fmt: skip
    counts = {}

    def holds(run):
        name = run.manifest["data"]["rendering"]
        lines = read_lines(facts.out / BATCH / f"{run.run_id}.state" / "source_ledger.jsonl")
        pieces = files.read_stream(facts.out / WORLD / files.STREAM_FILES[name])[: cells[name]]
        counts[run.run_id] = len(lines)
        times = [line["at"] for line in lines]
        return (
            [line["root_id"] for line in lines] == [root_id(p.piece_id, p.text) for p in pieces]
            and [line["index"] for line in lines] == list(range(1, len(pieces) + 1))
            and times == sorted(times)
        )

    good, broken = _each(facts.batch, holds)
    return good, {"lines": counts, "broken": broken}


@condition("②", "stream-match")
def _stream_match(facts):
    """장부에 남은 투입이 세계의 조각 열과 같다(채점의 stream_match)."""
    good, broken = _each(facts.batch, lambda run: run.meta["stream_match"] is True)
    return good, {"broken": broken}


# ③ 과제


@condition("③", "task-after-close")
def _task_after_close(facts):
    """투입을 닫기 전의 과제는 거부된다."""
    line = script_line(facts.command("session-first"), "task")
    return line["expected"] is True and line["error"]["code"] == FEED_NOT_CLOSED, {
        "error": line["error"]
    }


@condition("③", "all-items")
def _all_items(facts):
    """run마다 칸마다 유효한 문항 전부에 답이 하나씩 있고(직접 답과 옮긴 답이 겹치지 않는다), 관측 렌더링의 수는 정해진 할당이다."""
    counts = {}

    def holds(run):
        name = run.manifest["data"]["rendering"]
        wanted = {tier: set(facts.cuts[name][tier]["item_ids"]) for tier in facts.scope["tiers"]}
        found = run.answered()
        counts[run.run_id] = {tier: len(found[tier]) for tier in wanted}
        answers = len(run.predictions) + len(run.carried)
        return dict(found) == wanted and answers == sum(map(len, found.values()))

    good, broken = _each(facts.batch, holds)
    quota, total = {}, 0
    for band, tier in enumerate(vocab.TIERS):
        total += sum(vocab.QUOTA[band].values())
        quota[tier] = total
    asked = {tier: len(facts.cuts["obs"][tier]["item_ids"]) for tier in vocab.TIERS}
    return good and asked == quota, {"items": counts, "obs_quota": quota, "broken": broken}


@condition("③", "question-match")
def _question_match(facts):
    """보낸 요청이 세계의 문항에서 다시 만든 것과 같다(채점의 question_match)."""
    good, broken = _each(facts.batch, lambda run: run.meta["question_match"] is True)
    return good, {"broken": broken}


@condition("③", "over-limit")
def _over_limit(facts):
    """context 한도를 넘는 칸에서 ctx-full은 모두 불가이고 호출이 없으며, 그 밖에는 불가가 없고 직접 답한 칸마다 호출이 있다."""
    counts = {}

    def holds(run):
        kinds = defaultdict(set)
        for row in run.predictions:
            kinds[row["tier"]].add(row["response_kind"] == "unavailable")
        # 순번은 시계마다 1부터 센다
        tier_of = {(row["clock_id"], row["segment_seq"]): row["tier"] for row in run.rows
                   if row["row_type"] == "segment" and row["segment"] == "task"}  # fmt: skip
        calls = dict.fromkeys(tier_of.values(), 0)
        for row in run.rows:
            if row["row_type"] == "call":
                calls[tier_of[row["clock_id"], row["segment_seq"]]] += 1
        counts[run.run_id] = dict(calls)
        if run.manifest["execution"]["arm"] == CONTEXT_ARM:
            if kinds.pop(OVER_LIMIT) != {True} or calls.pop(OVER_LIMIT) != 0:
                return False
        answered = all(found == {False} and calls[tier] > 0 for tier, found in kinds.items())
        return answered and "in" in kinds

    good, broken = _each(facts.batch, holds)
    return good and OVER_LIMIT in facts.scope["tiers"], {"calls": counts, "broken": broken}


# ④ 채점과 보고


@condition("④", "batch-ended")
def _batch_ended(facts):
    """fcl eval이 0으로 끝나고 run마다 장부의 줄이 OK다."""
    record = facts.command("eval")
    rows = record["output"]["runs"]
    said = {row["run_id"]: row["ledger"] for row in rows}
    good = record["exit_code"] == 0 and set(said.values()) == {"OK"}
    return good and not record["output"]["start_failures"], {
        "exit_code": record["exit_code"], "ledger": said, "replaced": record["output"]["replaced"],
        "start_failures": record["output"]["start_failures"],
    }  # fmt: skip


@condition("④", "not-judged")
def _not_judged(facts):
    """결과 상태는 NOT RUN, 등급은 0이다. 채점은 판정하지 않는다."""
    good, broken = _each(
        facts.batch, lambda run: (run.result["status"], run.result["grade"]) == ("NOT RUN", 0)
    )
    return good, {"broken": broken}


@condition("④", "ledger-match")
def _ledger_match(facts):
    """장부의 합계가 다시 계산한 것과 같고 INVALID 사유가 없다."""
    good, broken = _each(
        facts.batch,
        lambda run: run.result["ledger_match"] is True and not run.result["invalid_reasons"],
    )
    reasons = {run.run_id: run.result["invalid_reasons"][:5] for run in facts.batch.values()
               if records.may_exist(run.folder / scoring.RESULT_FILE)}  # fmt: skip
    return good, {"broken": broken, "invalid_reasons": reasons}


@condition("④", "run-files")
def _run_files(facts):
    """run마다 DONE이 그 run의 OK이고, 꼭 있어야 하는 기록이 그 목록에 있고, 폴더의 파일이 그 목록의 hash 그대로이며 더 있는 것은 DONE 뒤에 생기는
    파일뿐이다.
    """
    good, broken = _each_told(facts.batch, _not_closed)
    return good, {"broken": broken}


@condition("④", "evidence-eligible")
def _evidence_eligible(facts):
    """채점 파일이 지금의 그 run을 채점한 것이고, 근거 자격이 기본 실행은 참, 리허설은 거짓이며 막은 것이 가중치의 출처뿐이다."""
    blockers = ["weights_origin"] if facts.rehearsal else []
    wanted = {
        "evidence_eligible": not facts.rehearsal, "rehearsal": facts.rehearsal,
        "evidence_blockers": blockers,
    }  # fmt: skip

    def find(run):
        # null이나 "true"도 참이 아닌 것이 아니라 어긋난 것이다: 자료형까지 같아야 한다
        return _not_scored(run) or [
            name for name, value in wanted.items()
            if type(run.meta[name]) is not type(value) or run.meta[name] != value
        ]  # fmt: skip

    good, broken = _each_told(facts.batch, find)
    return good, {"expected": not facts.rehearsal, "blockers": blockers, "broken": broken}


def _marked_rows(text: str) -> dict[str, list[list[str]]]:
    """보고서의 표의 행: run_id → 그 뒤의 칸들(첫 칸이 표시다). 덧붙임의 줄은 표의 행이 아니다."""
    found = defaultdict(list)
    for line in text.splitlines():
        if line.startswith("| ") and line.endswith(" |"):
            run_id, *cells = line[2:-2].split(" | ")
            found[run_id].append(cells)
    return dict(found)


@condition("④", "report")
def _report(facts):
    """보고서의 자료와 글에 모든 run이 칸마다 있고 상태와 등급이 채점의 것이다. 리허설이면 run마다 모든 행에 표시가 있고, 아니면 글 어디에도 없다."""
    runs = {run.run_id: run for run in facts.batch.values()}
    folder = facts.out / BATCH / Path(facts.command("eval")["output"]["out_dir"]).name
    listed = read_json(folder / "report.json")["runs"]
    text = (folder / "report.md").read_text(encoding="utf-8")
    rows = _marked_rows(text)
    tiers = tuple(facts.scope["tiers"])

    def find(row):
        run, shown = runs[row["run_id"]], rows.get(row["run_id"], [])
        judged = (run.result["status"], run.result["grade"], facts.rehearsal)
        absent = [tier for tier in tiers if not any(tier in cells[1:] for cells in shown)]
        return _reasons({
            "report.json": [] if (row["status"], row["grade"], row["rehearsal"]) == judged
            and judged[:2] == ("NOT RUN", 0) and tuple(row["tiers"]) == tiers else ["another value"],
            "report.md": [] if shown else ["no row"],
            "tiers without a row": absent,
            "rows without the mark": [str(number) for number, cells in enumerate(shown, start=1)
                                      if facts.rehearsal and REHEARSAL not in cells[0]],
        })  # fmt: skip

    marks = text.count(REHEARSAL)
    same = Counter(row["run_id"] for row in listed) == Counter(list(runs))
    broken = {row["run_id"]: told for row in listed if same and (told := find(row))}
    return same and not broken and (facts.rehearsal or marks == 0), {
        "marks": marks, "same_runs": same, "broken": broken,
    }  # fmt: skip


@condition("④", "ledger-chain")
def _ledger_chain(facts):
    """장부의 hash 사슬이 묶음 실행이 보인 끝 hash까지 이어지고, 줄마다 arm, 렌더링, 세 파일의 hash가 그 run의 것이다."""
    record, head = facts.command("ledger-verify"), facts.command("eval")["output"]["ledger_head"]
    rows = ledger.verify_ledger(
        (facts.out / BATCH / "ledger.tsv").read_bytes(), expected_head=head
    )  # fmt: skip
    lines = {row["run_id"]: row for row in rows}

    def find(run):
        wanted = {
            "status": "OK",
            "arm": run.manifest["execution"]["arm"],
            "rendering": run.manifest["data"]["rendering"],
            "manifest_sha256": _sha256(run.folder / records.MANIFEST_NAME),
            "metrics_sha256": _sha256(run.folder / METRICS_NAME),
            "result_sha256": _sha256(run.folder / scoring.RESULT_FILE),
        }
        return [name for name, value in wanted.items() if lines[run.run_id][name] != value]

    batch = facts.batch
    good, broken = _each_told(batch, find)
    same = set(lines) == {run.run_id for run in batch.values()}
    return record["exit_code"] == 0 and good and same, {
        "head": head, "lines": {name: row["status"] for name, row in lines.items()}, "broken": broken,
    }  # fmt: skip


def _task_sums(run: Run, shown: Mapping) -> tuple[bool, dict]:
    """(`fcl ledger show`가 보인 과제의 수가 그 run의 장부의 호출 행을 더한 것인가, 더한 것)."""
    (row,) = [r for r in shown["rows"] if (r["cell"], r["segment"]) == ("(run)", "task")]
    calls = [row for row in run.rows if row["row_type"] == "call" and row["segment"] == "task"]
    summed = {"model_ops": len(calls),
              "tokens_in": sum(row["tokens_in_logical"] for row in calls),
              "tokens_out": sum(row["tokens_out"] for row in calls)}  # fmt: skip
    return {name: row[name] for name in summed} == summed, summed


@condition("④", "ledger-show")
def _ledger_show(facts):
    """fcl ledger show가 보인 과제의 호출 수와 token이 장부의 호출 행을 더한 것과 같다."""
    shown = facts.done("ledger-show")["output"]
    (run,) = [run for run in facts.batch.values() if run.run_id == shown["run_id"]]
    return _task_sums(run, shown)


# ⑤ 반복


@condition("⑤", "same-path")
def _same_path(facts):
    """arm과 렌더링마다 run이 하나씩이고, arm마다 설정이 하나이며 서로 다르고, 세계(결과 폴더의 것), 모델, 읽기 방식, 자리가 같고, 세계를 자른 tokenizer가
    모델의 것이다.
    """
    runs = facts.batch
    shared, arms = set(), defaultdict(set)
    for (arm, _), run in runs.items():
        sealed = run.manifest
        execution = sealed["execution"]
        shared.add((
            sealed["data"]["world_sha256"], sealed["model"]["id"], sealed["model"]["dtype"],
            tuple(sealed["data"]["tiers"]), execution["readout_mode"], execution["device"],
            execution["harness"]["served_context_w"],
        ))  # fmt: skip
        arms[arm].add(execution["arm_manifest_sha256"])
    settings = [digest for found in arms.values() for digest in found]
    each_own = all(len(found) == 1 for found in arms.values()) and len(set(settings)) == len(arms)
    tokenizer, broken = _each(runs, _same_tokenizer)
    good = len(shared) == 1 and each_own and tokenizer
    (world,), (tiers,) = {row[0] for row in shared}, {row[3] for row in shared}
    return good and world == facts.world_hash and tiers == tuple(facts.scope["tiers"]), {
        "runs": ["/".join(pair) for pair in runs], "tiers": list(tiers), "world_sha256": world,
        "settings": {arm: sorted(found) for arm, found in arms.items()},
        "another_tokenizer": broken,
    }  # fmt: skip


@condition("⑤", "same-questions")
def _same_questions(facts):
    """같은 렌더링의 두 arm이 같은 조각과 같은 문항을 받았다."""
    by_rendering = defaultdict(set)
    for (_, rendering), run in facts.batch.items():
        fed = [row["root_id"] for row in run.rows if row["row_type"] == "state"]
        items = tuple((tier, tuple(sorted(ids))) for tier, ids in sorted(run.answered().items()))
        by_rendering[rendering].add((tuple(fed), items))
    return all(len(found) == 1 for found in by_rendering.values()), {
        "different": [name for name, found in by_rendering.items() if len(found) != 1]
    }


# ⑥ 저장, 종료, 재시작, 복원


@condition("⑥", "suspended")
def _suspended(facts):
    """저장한 뒤 첫 script가 run을 중단하고 끝났고, 그때 남은 프로세스가 없다."""
    record = facts.done("session-first")
    saved = script_line(record, "save")
    stopped = script_line(record, "session", "stop")["result"]
    return saved["ok"] and stopped["run_state"] == "SUSPENDED" and not record["processes_left"], {
        "run_state": stopped["run_state"], "processes_left": record["processes_left"],
    }  # fmt: skip


def _refused_at(message: str) -> str:
    """거부한 글로 본 단계."""
    return next((stage for stage, texts in REFUSED_AT.items()
                 if any(text in message for text in texts)), AT_UNKNOWN)  # fmt: skip


@condition("⑥", "other-base-refused")
def _other_base(facts):
    """다른 기반과 다른 revision을 준 session resume은 REVISION_MISMATCH로 거부되고 run 폴더와 상태 폴더의 파일이 그대로다."""
    record = facts.done("other-base")
    lines = record["output"]
    good = len(lines) == 2 and all(
        line["expected"] is True and line["error"]["code"] == REVISION_MISMATCH for line in lines
    )
    before, after = record["session_before"], record["session_after"]
    counts = {name: part["count"] for name, part in before.items()}
    return good and before == after and counts.keys() == {"run", "state"} and all(counts.values()), {
        "error": lines[0]["error"], "records_unchanged": before == after, "hashed_files": counts,
        "stage": [_refused_at(line["error"]["message"]) for line in lines],
    }  # fmt: skip


@condition("⑥", "new-process")
def _new_process(facts):
    """run이 시작, 중단, 재개, 끝의 차례로 여닫혔고, 이은 세션의 runtime은 다른 프로세스다."""
    facts.command("session-second")
    marks = facts.session.marks
    pids = [row["pid"] for row in marks if row["event"] in ("start", "resume")]
    order = [row["event"] for row in marks]
    return order == list(MARKS) and pids[0] != pids[1], {"events": order, "pids": pids}


@condition("⑥", "same-answers")
def _same_answers(facts):
    """다시 물은 여섯 문항(과제 네 종류와 되묻기)에 불가가 없고 답과 출력 token id가 처음과 같다."""
    facts.command("session-second")
    run, asked = facts.session, facts.plan["session"]["reasked"]
    again = run.reasks[: len(asked)]
    first = {row["item_id"]: row for row in run.predictions}
    before, after = run.task_calls[0], run.task_calls[1]
    types = {item.item_id: item.type for item in facts.world.items}
    same = {
        item: _answer(row) == _answer(first[item])
        and first[item]["response_kind"] != "unavailable"  # 부르지 않은 답끼리는 늘 같다
        and _tokens(after[item]) == _tokens(before[item])
        and row["state_digest"] == run.state_digests("asked")[0]
        for item, row in zip(asked, again, strict=True)
    }
    good = [row["item_id"] for row in again] == asked == list(after) and len(asked) == 6
    return good and all(same.values()) and {types[i] for i in asked} == set(vocab.TASK_TYPES), {
        "items": {item: [types[item], same[item]] for item in asked}
    }  # fmt: skip


@condition("⑥", "closed-and-scored")
def _closed(facts):
    """둘째 script가 이은 run을 온전히 닫고, 채점이 그 run의 것이고 ledger_match 참이며, fcl ledger show가 보인 수가 장부를 더한 것이다."""
    stopped = script_line(facts.done("session-second"), "session", "stop")["result"]
    scored = facts.done("session-report")["output"]
    shown = facts.done("session-ledger")["output"]
    run = facts.session
    if faults := _not_closed(run) or _not_scored(run):
        return False, {"run_state": stopped["run_state"], "broken": faults}
    same, summed = _task_sums(run, shown)
    result = run.result
    good = stopped["run_state"] == "OK" and scored["interim"] is False
    good = good and same and shown["run_id"] == SESSION_RUN
    return good and result["ledger_match"] is True and not result["invalid_reasons"], {
        "run_state": stopped["run_state"], "ledger_match": result["ledger_match"],
        "invalid_reasons": result["invalid_reasons"], "shown_run": shown["run_id"],
        "shown_as_summed": same, "summed": summed,
        "stream_match_after_retraction": run.meta["stream_match"],
    }  # fmt: skip


def _answer(row: Mapping) -> list:
    """답 하나. 다시 물은 답(`reasks.jsonl`)은 같은 항목을 `answer` 아래에 갖는다."""
    found = row.get("answer", row)
    return [found[name] for name in
            ("response_kind", "raw_text", "retry_texts", "ask_back_struct", "logprobs_by_option")]  # fmt: skip


def _tokens(calls: Sequence[Mapping]) -> list:
    return [call["token_ids"] for call in calls]


def _prompts(calls: Sequence[Mapping]) -> list[str]:
    return [call["prompt_sha256"] for call in calls]


# ⑦ 철회 뒤 재평가. 판정은 셋이고 답이 바뀐 비율은 값이다


@condition("⑦", "same-state")
def _same_state(facts):
    """철회 뒤의 state digest가 그 조각 없이 처음부터 넣은 다른 세션(온전히 닫힌 run)의 것과 같고, 철회 뒤에 모든 문항을 한 번씩 물었다."""
    script, other = facts.done("session-second"), facts.done("session-without")
    retracted = script_line(script, "source", "retract")["result"]
    closed = script_line(script, "experience", "close", nth=1)["result"]["state_digest"]
    compared = script_line(other, "experience", "close")["result"]["state_digest"]
    again = _after_retraction(facts)
    chosen = facts.plan["session"]["retracted"]
    broken = _not_closed(facts.compared)
    good = retracted["retracted_root_id"] == chosen["root_id"] and not broken
    good = good and {row["state_digest"] for row in again} == {closed} and _is_whole(facts, again)
    return good and closed == compared != facts.session.state_digests("asked")[0], {
        "after_retraction": closed, "without_the_piece": compared, "retracted": chosen,
        "asked_after": len(again), "broken": broken,
    }  # fmt: skip


@condition("⑦", "same-prompts")
def _same_prompts(facts):
    """철회 뒤에 물은 모든 문항의 prompt hash가 비교 세션의 것과 같고 철회 앞의 것과 다르다."""
    facts.done("session-second")
    first, _, after = facts.session.task_calls
    (other,) = facts.compared.task_calls
    wrong = {
        name: sorted(facts.world.item_ids ^ set(part))
        for name, part in {"before": first, "after": after, "without": other}.items()
        if set(part) != facts.world.item_ids
    }
    if wrong:  # 한쪽에 없는 문항은 견줄 수 없다
        return False, {"items": len(after), "another_set_of_items": wrong}
    different = [item for item in after if _prompts(after[item]) != _prompts(other[item])]
    kept = [item for item in after if set(_prompts(after[item])) & set(_prompts(first[item]))]
    return not different and not kept, {
        "items": len(after), "different_from_without": different, "same_as_before": kept,
    }  # fmt: skip


@condition("⑦", "roots-kept")
def _roots_kept(facts):
    """규칙으로 고른 조각 하나만 철회했고, 남은 조각의 root ID와 비교 세션에 넣은 것이 차례까지 그대로다."""
    facts.done("session-second")
    added = script_line(facts.done("session-without"), "experience", "add")["result"]["pieces"]
    fed = [row["root_id"] for row in added]
    before = facts.snapshot(BEFORE_STOP)["source_root_ids"]
    after = facts.snapshot(AFTER_RETRACT)["source_root_ids"]
    chosen = facts.world.choose()
    planned = facts.plan["session"]["retracted"] == {**vars(chosen), "grounded": list(chosen.grounded)}
    left = [root for root in before if root != chosen.root_id]
    good = before == facts.world.roots() and after == fed == left and planned
    return good and len(after) == len(before) - 1, {
        "before": len(before), "after": len(after), "without": len(fed), "chosen_by_the_rule": planned,
    }  # fmt: skip


def _after_retraction(facts: Facts) -> list[dict]:
    """철회 뒤에 물은 줄. 다시 물은 여섯 문항의 뒤다."""
    return facts.session.reasks[len(facts.plan["session"]["reasked"]) :]


def _is_whole(facts: Facts, rows: Sequence[Mapping]) -> bool:
    """세계의 in 칸 문항 전부를 한 번씩 물었는가."""
    return Counter(row["item_id"] for row in rows) == Counter(facts.world.item_ids)


def retraction_values(facts: Facts) -> dict:
    """철회한 조각에 기대던 문항의 답 변화율과 나머지 문항의 답 유지율. 판정에 들지 않는다.

    모든 문항을 한 번씩 묻지 않았으면 비율은 null이고 `reason`에 까닭이 있다.
    """
    run, grounded = facts.session, set(facts.plan["session"]["retracted"]["grounded"])
    first = {row["item_id"]: _answer(row) for row in run.predictions}
    again = _after_retraction(facts)
    whole = _is_whole(facts, again)
    changed = {row["item_id"]: _answer(row) != first[row["item_id"]] for row in again}
    near = [changed[item] for item in changed if item in grounded]
    far = [changed[item] for item in changed if item not in grounded]
    return {
        "asked_items": len(again),
        "grounded_items": len(near),
        "grounded_changed_rate": sum(near) / len(near) if near and whole else None,
        "other_items": len(far),
        "other_kept_rate": far.count(False) / len(far) if far and whole else None,
        "reason": None if whole else "the items asked after the retraction are not each item once",
    }


# 재현


@condition("determinism", "two-runs")
def _two_runs(facts):
    """같은 설정의 따로 돈 run 둘(in 칸)이 온전히 닫혔고 모든 문항을 물었으며, 답, 출력 token id, 장부의 호출 수와 token이 같다."""
    one, two = (facts.repeat(name) for name in REPEATS)
    wanted = {(arm, gate_world.RENDERING) for arm in facts.scope["arms"]}
    faults, different = {}, []
    for name, runs in zip(REPEATS, (one, two), strict=True):
        _, told = _each_told(runs, lambda run: _not_closed(run) or _not_asked(facts, run))
        faults |= {f"{name}/{run_id}": found for run_id, found in told.items()}
    for pair in wanted:
        shown, left, right = "/".join(pair), one[pair], two[pair]
        if real_path(left.folder) == real_path(right.folder):
            faults[shown] = ["one folder"]
        elif not {f"{REPEATS[0]}/{left.run_id}", f"{REPEATS[1]}/{right.run_id}"} & faults.keys():
            other = _settings(right)
            if wrong := [name for name, value in _settings(left).items() if other[name] != value]:
                faults[shown] = [f"another {name}" for name in wrong]
            elif _outcome(left) != _outcome(right):
                different.append(shown)
    good = set(one) == set(two) == wanted
    return good and not faults and not different, {"different": different, "broken": faults}


def _not_asked(facts: Facts, run: Run) -> list[str]:
    """관측 in 칸의 문항 전부에 한 번씩 답하고 모델을 부른 run이 아닌 까닭."""
    asked = Counter((row["item_id"], row["tier"]) for row in run.predictions)
    wanted = Counter((item, gate_world.TIER) for item in facts.world.item_ids)
    return _reasons({
        scoring.PREDICTIONS_FILE: [] if asked == wanted else ["another set of items"],
        METRICS_NAME: [] if run.generated else ["no generate call"],
    })  # fmt: skip


def _settings(run: Run) -> dict:
    """되풀이한 두 run이 같아야 하는 manifest의 값."""
    sealed = run.manifest
    found = {f"{part}.{name}": sealed[part][name]
             for part, names in SAME_SETTINGS.items() for name in names}  # fmt: skip
    return {**found, "served_context_w": sealed["execution"]["harness"]["served_context_w"]}


def _outcome(run: Run) -> tuple:
    """시각과 시간을 뺀 run의 결과."""
    names = ("item_or_piece_id", "retry_index", "call_kind", "tokens_in_logical",
             "tokens_in_uncached", "tokens_cache_read", "tokens_cache_write", "tokens_out")  # fmt: skip
    calls = [[row[name] for name in names] for row in run.rows if row["row_type"] == "call"]
    tokens = [{item: _tokens(found) for item, found in part.items()} for part in run.task_calls]
    return run.predictions, calls, tokens


@condition("determinism", "weights-unchanged")
def _weights_unchanged(facts):
    """run마다 시작·재개와 끝·중단의 가중치 hash가 같고 모든 run이 한 값이다(KS-04). 세션의 run 말고는 시작과 끝이 하나씩이다."""
    runs: dict = {**facts.batch, "session": facts.session, "compared": facts.compared}
    for name in REPEATS:
        runs |= {(name, *pair): run for pair, run in facts.repeat(name).items()}
    seen = set()

    def holds(run):
        order = [row["event"] for row in run.marks]
        found = {row["weights_sha256"] for row in run.marks}
        seen.update(found)
        # 세션의 run의 차례는 new-process가 본다. 여기서는 여는 것과 닫는 것의 수가 같은지만 본다
        opened = sum(name in ("start", "resume") for name in order)
        paired = len(order) == 2 * opened > 0 if run is facts.session else order == UNBROKEN
        return len(found) == 1 and None not in found and paired

    good, broken = _each(runs, holds)
    return good and len(seen) == 1, {"weights_sha256": sorted(map(str, seen)), "broken": broken}


@condition("determinism", "model-files")
def _model_files(facts):
    """모델 폴더의 파일별 sha256이 실행 전후에 같고 models check가 읽은 것을 품는다."""
    after = _after(facts)
    before = facts.plan["model_files"]
    known = facts.model["files"]
    good = before == after["model_files"] and known.items() <= before["model"].items()
    return good, {"files": before}


# 산출물


def _after(facts: Facts) -> dict:
    path = facts.out / AFTER_FILE
    if not records.may_exist(path):
        raise NotRun("the run did not reach its end")
    return read_json(path)


@condition("outputs", "commands-ended")
def _commands_ended(facts):
    """돌기로 한 명령이 모두 돌고 0으로 끝났으며, 그 밖의 명령의 기록이 없다."""
    given = facts.plan["world_given"]
    if not isinstance(given, bool):
        raise ValueError("plan.json: world_given is not true or false")
    planned = [name for name in PLANNED if not (given and name in WORLD_MAKERS)]
    extra = sorted(set(os.listdir(facts.out / COMMANDS)) - {f"{name}.json" for name in planned})
    wrong, missing = _ended(facts, planned)
    if missing and not wrong and not extra:
        raise NotRun(f"the commands {', '.join(missing)} did not run")
    return not wrong and not extra, {
        "planned": len(planned), "wrong_exit": wrong, "not_planned": extra, "missing": missing,
    }  # fmt: skip


@condition("outputs", "code-folder")
def _code_folder(facts):
    """코드 폴더의 파일 목록과 코드 상태가 실행 전후에 같다."""
    after = _after(facts)
    same = {name: facts.plan[name] == after[name] for name in ("code", "code_files")}
    return all(same.values()), {"same": same, "files": facts.plan["code_files"]["count"]}


@condition("outputs", "regular-files")
def _regular_files(facts):
    """결과 폴더에 일반 파일과 폴더만 있다(원격의 대조가 셀 수 없는 것이 없다)."""
    _after(facts)
    outputs, irregular = records.hash_outputs(facts.out)
    return not irregular, {"files": len(outputs), "irregular": irregular}


@condition("outputs", "no-process-left")
def _no_process_left(facts):
    """명령마다 끝난 뒤에 그것이 띄운 프로세스가 남지 않았고, 남은 것을 끝낸 뒤에 다시 세어도 없다."""
    _after(facts)
    left = {}
    for path in sorted((facts.out / COMMANDS).iterdir()):
        record = read_json(path)
        found = {name: record[name] for name in ("processes_left", "processes_after_kill")}
        if any(count != 0 for count in found.values()):
            left[path.stem] = found
    return not left, {"left": left}


# --- 판정 -----------------------------------------------------------------------------------------


def _judge_one(facts: Facts, one: Condition) -> dict:
    facts.opened = (set(), set())
    try:
        good, values = one.judge(facts)
        status = PASS if good else FAIL
    except NotRun as error:
        status, values = NOT_RUN, {"reason": str(error)}
    except Exception as error:  # 읽지 못한 기록으로는 아무것도 말할 수 없다
        status, values = FAIL, {"reason": f"{type(error).__name__}: {error}"}
    commands, runs = facts.opened
    return {
        "name": one.name, "status": status, "text": one.text,
        "evidence": {"commands": sorted(commands), "run_ids": sorted(runs), "values": values},
    }  # fmt: skip


def _worst(states: Sequence[str]) -> str:
    """가장 나쁜 상태. 볼 것이 없으면 PASS가 아니라 NOT RUN이다."""
    if not states:
        return NOT_RUN
    return next((state for state in (FAIL, NOT_RUN) if state in states), PASS)


def judge(facts: Facts, steps: Sequence[str] = tuple(STEPS)) -> list[dict]:
    """단계마다의 상태와 조건."""
    found = []
    for step in steps:
        rows = [_judge_one(facts, one) for one in CONDITIONS if one.step == step]
        assert rows, f"the step {step} has no condition"
        status = _worst([row["status"] for row in rows])
        found.append({"step": step, "title": STEPS[step], "status": status, "conditions": rows})
    return found


def not_run(reason: str, steps: Sequence[str]) -> list[dict]:
    """시작 조건에서 멈춰 돌지 않은 단계."""
    return [{"step": step, "title": STEPS[step], "status": NOT_RUN, "reason": reason,
             "conditions": []} for step in steps]  # fmt: skip


def overall(steps: Sequence[Mapping]) -> str:
    return _worst([step["status"] for step in steps])


def not_passed(steps: Sequence[Mapping]) -> list[dict]:
    """PASS가 아닌 조건의 이름. 조건을 매기지 못한 단계는 `condition`이 null인 한 줄이다."""
    found = []
    for step in steps:
        rows = [(row["name"], row["status"]) for row in step["conditions"]] or [(None, step["status"])]
        found += [{"step": step["step"], "condition": name, "status": status}
                  for name, status in rows if status != PASS]  # fmt: skip
    return found


def is_scope(scope: Mapping, wanted: Mapping) -> bool:
    """`plan.json`의 범위가 정해 둔 범위인가."""
    return {name: tuple(values) for name, values in scope.items()} == wanted


def conclude(
    steps: Sequence[Mapping], errors: Sequence[str], scope: Mapping, rehearsal: bool
) -> dict:
    """단계의 상태에서 나오는 전체의 결론. `steps`의 첫째는 시작 조건이다."""
    status = FAIL if errors else overall(steps)
    code = EXIT_REFUSED if steps[0]["status"] != PASS else _EXITS[status]
    full = is_scope(scope, SCOPE)
    return {
        "status": status,
        "exit_code": code,
        "rehearsal": rehearsal,
        "full_scope": full,
        "counts_as_exit_gate": code == EXIT_PASS and full and not rehearsal,
    }


def limits(code_source: str | None) -> list[dict]:
    """이 실행이 보이지 못하는 것."""
    remote = [REMOTE_WRAPPER] if code_source == "git" else []
    return [SNAPSHOT_CHECK, KEPT_RUNTIME, UNSEEN_PROCESSES, *remote]


def tell_steps(steps: Sequence[Mapping], errors: Sequence[str]) -> None:
    """PASS가 아닌 조건의 값과 오류를 stderr에 적는다."""
    for step in steps:
        for row in step["conditions"]:
            if row["status"] != PASS:
                told = json.dumps(row["evidence"]["values"], ensure_ascii=False)[:500]
                print(f"        {row['status']} {row['name']}: {told}", file=sys.stderr)
    for error in errors:
        print(f"        error {error}", file=sys.stderr)


# --- 다시 판정 --------------------------------------------------------------------------------------


def _saved_errors(out: Path) -> tuple[list[str], str]:
    """(저장된 결과의 오류, 저장된 결과가 있는가를 말하는 글). 기록만으로는 도중의 예외를 알 수 없다."""
    path = out / RESULT_FILE
    if not records.may_exist(path):
        return [], f"{RESULT_FILE}이 없다. 기록만으로 판정했고 도중에 난 오류는 알 수 없다"
    try:
        errors = read_json(path)["errors"]
        if not isinstance(errors, list):
            raise ValueError
    except (OSError, ValueError, LookupError, TypeError, ContractError) as error:
        return [f"{RESULT_FILE} cannot be read ({type(error).__name__})"], f"{RESULT_FILE}을 읽지 못했다"
    return errors, f"{RESULT_FILE}에서는 errors만 이었다"


def judge_again(out: Path) -> dict:
    """끝난 결과 폴더의 모든 단계를 기록에서 다시 매긴 것. 아무것도 쓰지 않는다."""
    facts, later = Facts(out), tuple(STEPS)[1:]
    errors, note = _saved_errors(out)
    steps = judge(facts, ("start",))
    if overall(steps) == PASS:
        steps += judge(facts, later)
    else:
        steps += not_run("시작 조건에서 멈췄다", later)
    return {
        **conclude(steps, errors, facts.scope, facts.rehearsal),
        "note": note, "errors": errors, "not_passed": not_passed(steps), "steps": steps,
    }  # fmt: skip


def main(argv: Sequence[str] | None = None) -> int:
    parser = StrictParser(
        prog="gate_judge.py", description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("results", type=Path, help="run_gate.py가 남긴 결과 폴더")
    out = parser.parse_args(argv).results
    try:
        found = judge_again(out)
    except (OSError, ValueError, LookupError, TypeError, AttributeError, ContractError) as error:
        # 판정의 실패는 조건에 남는다. 여기 오는 것은 폴더나 계획을 읽지 못한 것이다
        print(f"refused: {PLAN_FILE} cannot be read ({type(error).__name__})", file=sys.stderr)
        return EXIT_REFUSED
    print(json.dumps(found, ensure_ascii=False, indent=1))
    tell_steps(found["steps"], found["errors"])
    return found["exit_code"]


if __name__ == "__main__":
    sys.exit(main())

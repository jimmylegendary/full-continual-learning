"""종료 gate의 판정: 결과 폴더의 기록만 읽어 UJ0 ①~⑦과 두 묶음의 조건을 매긴다.

명령을 부르지 않는다. 읽는 것은 `run_gate.py`가 남긴 `plan.json`과 `commands/`, 그리고 제품이 남긴 run
폴더와 보고서다. 그래서 받아 온 결과 폴더에서도 같은 판정을 다시 할 수 있다.

조건 하나는 함수 하나다. 참이 아니거나 기록을 읽지 못하면 FAIL이고, 기댈 명령이 돌지 않았으면 NOT RUN이다.
단계는 조건이 모두 PASS일 때만 PASS다. 조건이 연 명령과 run은 근거에 저절로 적힌다.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import gate_world

from fcl.bench.eval.wording import REHEARSAL
from fcl.cli.commands import RANDOM_INIT_REVISION
from fcl.contracts import files, ledger, scoring, vocab
from fcl.contracts.canon import parse_json, root_id
from fcl.contracts.errors import FEED_NOT_CLOSED, GROUP_NOT_AVAILABLE, REVISION_MISMATCH
from fcl.runtime import manifest as records

PASS, FAIL, NOT_RUN = "PASS", "FAIL", "NOT RUN"

ARMS = ("base", "ctx-full")
SCOPE = {"arms": ARMS, "tiers": tuple(vocab.TIERS), "renderings": vocab.RENDERINGS}
REDUCED = {"arms": ARMS, "tiers": ("in", "over2"), "renderings": ("obs",)}
CONTEXT_ARM = "ctx-full"
OVER_LIMIT = "over2"  # ctx-full이 답하지 못하는 칸
CODE_SOURCES = ("git", "bootstrap")
LATER_GROUPS = ("hope", "melete")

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
        return read_json(self.folder / "score_meta.json")

    @cached_property
    def events(self) -> list[dict]:
        return read_lines(self.folder / "events.jsonl")

    @cached_property
    def rows(self) -> list[dict]:
        return ledger.parse_metrics((self.folder / "metrics.jsonl").read_bytes())

    @cached_property
    def predictions(self) -> list[dict]:
        return read_lines(self.folder / scoring.PREDICTIONS_FILE)

    @cached_property
    def reasks(self) -> list[dict]:
        return read_lines(self.folder / "outputs/reasks.jsonl")

    @cached_property
    def carried(self) -> list[dict]:
        path = self.folder / "carried.jsonl"
        return read_lines(path) if records.may_exist(path) else []

    @cached_property
    def task_calls(self) -> list[dict[str, list[dict]]]:
        """과제 구간마다 {문항: 호출들}. 호출이 없는 구간은 빠진다.

        `calls.jsonl`에는 구간이 없다. 장부의 생성 호출 행과 같은 차례이므로 줄을 짝지어 구간을 안다.
        """
        rows = [row for row in self.rows
                if row["row_type"] == "call" and row["call_kind"] == "generate"]  # fmt: skip
        calls = read_lines(self.folder / "outputs/calls.jsonl")
        found: dict[tuple, dict] = {}
        for row, call in zip(rows, calls, strict=True):
            if any(row[name] != call[name] for name in ("item_or_piece_id", "retry_index")):
                raise ValueError("calls.jsonl and metrics.jsonl are not in the same order")
            segment = found.setdefault((row["clock_id"], row["segment_seq"]), defaultdict(list))
            segment[row["item_or_piece_id"]].append(call)
        return list(found.values())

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

    @cached_property
    def model(self) -> dict:
        return self.done("models-check")["output"]["model"]

    @cached_property
    def cuts(self) -> dict:
        return files.read_cuts(self.out / WORLD / files.CUTS_FILE)

    @cached_property
    def world(self) -> gate_world.World:
        return gate_world.World(self.out / WORLD)

    def _of(self, command: str, folder: str) -> dict[tuple[str, str], Run]:
        listed = self.command(command)["output"]["runs"]
        return {(row["arm"], row["rendering"]): self.run(folder, row["run_id"]) for row in listed}

    @property
    def batch(self) -> dict[tuple[str, str], Run]:
        """묶음 실행의 run. (arm, 렌더링)마다 하나이고 하나라도 없으면 ValueError다."""
        found = self._of("eval", BATCH)
        wanted = {(arm, name) for name in self.scope["renderings"] for arm in self.scope["arms"]}
        if missing := wanted - set(found):
            raise ValueError(f"no run of {sorted('/'.join(pair) for pair in missing)}")
        return found

    def repeat(self, name: str) -> dict[tuple[str, str], Run]:
        self.done(name)
        return self._of(name, name)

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
    """기본 실행은 고정 revision의 모델, --rehearsal은 무작위 초기화 모델에서만 돈다."""
    found = is_random_init(facts.model)
    return found == facts.rehearsal, {"rehearsal": facts.rehearsal, "random_init": found}


@condition("start", "code-clean")
def _code_clean(facts):
    """코드가 커밋된 그대로이고 출처가 git이나 bootstrap이다."""
    code = facts.plan["code"]
    return code["dirty"] is False and code["source"] in CODE_SOURCES, {"code": code}


@condition("start", "world-audit")
def _world_audit(facts):
    """dev 세계이고 세계의 감사가 0으로 끝났으며 그 뒤로 세계가 그대로다."""
    record = facts.command("world-audit")
    audit = read_json(facts.out / AUDIT_FILE)
    found = files.world_hash(facts.out / WORLD)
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
    """봉인된 manifest의 모델, 가중치의 출처, 코드가 시작 때 확인한 것과 같다."""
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
    return good, {"weights_origin": origin, "commit": code["commit"], "broken": broken}


@condition("①", "later-groups-refused")
def _later_groups(facts):
    """hope와 melete의 세션은 P1부터라는 오류로 거부되고 아무것도 생기지 않는다."""
    lines = facts.done("later-groups")["output"]
    told = {group: line["error"] for group, line in zip(LATER_GROUPS, lines, strict=True)}
    good = all(
        line["expected"] is True and line["error"]["code"] == GROUP_NOT_AVAILABLE for line in lines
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
    """run마다 칸마다 유효한 문항 전부에 답이 있고, 관측 렌더링의 수는 정해진 할당이다."""
    counts = {}

    def holds(run):
        name = run.manifest["data"]["rendering"]
        wanted = {tier: set(facts.cuts[name][tier]["item_ids"]) for tier in facts.scope["tiers"]}
        found = run.answered()
        counts[run.run_id] = {tier: len(found[tier]) for tier in wanted}
        return dict(found) == wanted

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
    """context 한도를 넘는 칸에서 ctx-full은 모두 불가이고 호출이 없으며, 그 밖에는 불가가 없다."""
    counts = {}

    def holds(run):
        kinds = defaultdict(set)
        for row in run.predictions:
            kinds[row["tier"]].add(row["response_kind"] == "unavailable")
        seqs = {row["segment_seq"]: row["tier"] for row in run.rows
                if row["row_type"] == "segment" and row["segment"] == "task"}  # fmt: skip
        calls = dict.fromkeys(seqs.values(), 0)
        for row in run.rows:
            if row["row_type"] == "call":
                calls[seqs[row["segment_seq"]]] += 1
        counts[run.run_id] = dict(calls)
        if run.manifest["execution"]["arm"] == CONTEXT_ARM:
            if kinds.pop(OVER_LIMIT) != {True} or calls.pop(OVER_LIMIT) != 0:
                return False
        return all(found == {False} for found in kinds.values()) and calls["in"] > 0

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
    """run 폴더의 파일이 DONE에 적힌 hash 그대로다."""

    def holds(run):
        found = records.verify_outputs(run.folder, records.read_done(run.folder))
        return not (found["missing"] or found["mismatched"] or found["irregular"])

    good, broken = _each(facts.batch, holds)
    return good, {"broken": broken}


@condition("④", "evidence-eligible")
def _evidence_eligible(facts):
    """근거 자격: 기본 실행은 참, 리허설은 거짓이고 막은 것이 가중치의 출처뿐이다."""
    blockers = ["weights_origin"] if facts.rehearsal else []

    def holds(run):
        return (
            run.meta["evidence_eligible"] is not facts.rehearsal
            and run.meta["rehearsal"] is facts.rehearsal
            and run.meta["evidence_blockers"] == blockers
        )

    good, broken = _each(facts.batch, holds)
    return good, {"expected": not facts.rehearsal, "blockers": blockers, "broken": broken}


@condition("④", "report")
def _report(facts):
    """보고서에 모든 run이 칸마다 있고, 리허설이면 표시가 있고 아니면 없다."""
    runs = facts.batch
    folder = facts.out / BATCH / Path(facts.command("eval")["output"]["out_dir"]).name
    listed = {row["run_id"]: row for row in read_json(folder / "report.json")["runs"]}
    text = (folder / "report.md").read_text(encoding="utf-8")
    marks = text.count(REHEARSAL)
    good = set(listed) == {run.run_id for run in runs.values()} and all(
        tuple(row["tiers"]) == tuple(facts.scope["tiers"])
        and (row["status"], row["grade"], row["rehearsal"]) == ("NOT RUN", 0, facts.rehearsal)
        for row in listed.values()
    )
    return good and (marks >= len(listed)) is facts.rehearsal, {"marks": marks}


@condition("④", "ledger-chain")
def _ledger_chain(facts):
    """장부의 hash 사슬이 묶음 실행이 보인 끝 hash까지 이어진다."""
    record, head = facts.command("ledger-verify"), facts.command("eval")["output"]["ledger_head"]
    rows = ledger.verify_ledger(
        (facts.out / BATCH / "ledger.tsv").read_bytes(), expected_head=head
    )  # fmt: skip
    lines = {row["run_id"]: row["status"] for row in rows}
    wanted = dict.fromkeys((run.run_id for run in facts.batch.values()), "OK")
    return record["exit_code"] == 0 and lines == wanted, {"head": head, "lines": lines}


@condition("④", "ledger-show")
def _ledger_show(facts):
    """fcl ledger show가 보인 과제의 호출 수와 token이 장부의 호출 행을 더한 것과 같다."""
    shown = facts.done("ledger-show")["output"]
    (run,) = [run for run in facts.batch.values() if run.run_id == shown["run_id"]]
    (row,) = [r for r in shown["rows"] if (r["cell"], r["segment"]) == ("(run)", "task")]
    calls = [row for row in run.rows if row["row_type"] == "call" and row["segment"] == "task"]
    summed = {"model_ops": len(calls),
              "tokens_in": sum(row["tokens_in_logical"] for row in calls),
              "tokens_out": sum(row["tokens_out"] for row in calls)}  # fmt: skip
    return {name: row[name] for name in summed} == summed, summed


# ⑤ 반복


@condition("⑤", "same-path")
def _same_path(facts):
    """arm과 렌더링마다 run이 하나씩이고, arm 설정만 다르고 세계, 모델, 읽기 방식, 자리가 같다."""
    runs = facts.batch
    wanted = len(facts.scope["arms"]) * len(facts.scope["renderings"])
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
    manifests = {digest for found in arms.values() for digest in found}
    good = len(runs) == wanted and len(shared) == 1 and len(manifests) == len(arms)
    (tiers,) = {row[3] for row in shared}
    return good and tiers == tuple(facts.scope["tiers"]), {
        "runs": ["/".join(pair) for pair in runs], "tiers": list(tiers),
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


@condition("⑥", "other-base-refused")
def _other_base(facts):
    """다른 기반과 다른 revision을 준 session resume은 REVISION_MISMATCH로 거부되고 기록이 그대로다."""
    record = facts.done("other-base")
    lines = record["output"]
    good = len(lines) == 2 and all(
        line["expected"] is True and line["error"]["code"] == REVISION_MISMATCH for line in lines
    )
    # CLI가 인자와 봉인한 manifest를 견주는 곳의 글이다. runtime의 거부는 글이 다르다
    at_command = all("the base this run was sealed with" in line["error"]["message"] for line in lines)
    unchanged = record["session_before"] == record["session_after"]
    return good and unchanged, {
        "error": lines[0]["error"], "records_unchanged": unchanged,
        "stage": "명령의 대조(runtime을 띄우기 전)" if at_command else "runtime의 적재나 복원",
    }  # fmt: skip


@condition("⑥", "new-process")
def _new_process(facts):
    """이은 세션의 runtime은 다른 프로세스다."""
    facts.command("session-second")
    pids = [row["pid"] for row in facts.session.events if row["event"] in ("start", "resume")]
    return len(pids) == 2 and pids[0] != pids[1], {"pids": pids}


@condition("⑥", "same-answers")
def _same_answers(facts):
    """다시 물은 여섯 문항(과제 네 종류와 되묻기)의 답과 출력 token id가 처음과 같다."""
    facts.command("session-second")
    run, asked = facts.session, facts.plan["session"]["reasked"]
    again = run.reasks[: len(asked)]
    first = {row["item_id"]: row for row in run.predictions}
    before, after = run.task_calls[0], run.task_calls[1]
    types = {item.item_id: item.type for item in facts.world.items}
    same = {
        item: _answer(row) == _answer(first[item])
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
    """둘째 script가 이은 run을 닫고, 그 run의 채점이 ledger_match 참이다."""
    stopped = script_line(facts.done("session-second"), "session", "stop")["result"]
    scored = facts.done("session-report")["output"]
    result = facts.session.result
    good = stopped["run_state"] == "OK" and scored["interim"] is False
    return good and result["ledger_match"] is True and not result["invalid_reasons"], {
        "run_state": stopped["run_state"], "ledger_match": result["ledger_match"],
        "invalid_reasons": result["invalid_reasons"],
        "stream_match_after_retraction": facts.session.meta["stream_match"],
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
    """철회 뒤의 state digest가 그 조각 없이 처음부터 넣은 다른 세션의 것과 같다."""
    script, other = facts.done("session-second"), facts.done("session-without")
    retracted = script_line(script, "source", "retract")["result"]
    closed = script_line(script, "experience", "close", nth=1)["result"]["state_digest"]
    compared = script_line(other, "experience", "close")["result"]["state_digest"]
    asked = {row["state_digest"] for row in facts.session.reasks[_reasked(facts):]}
    chosen = facts.plan["session"]["retracted"]
    good = retracted["retracted_root_id"] == chosen["root_id"] and asked == {closed}
    return good and closed == compared != facts.session.state_digests("asked")[0], {
        "after_retraction": closed, "without_the_piece": compared, "retracted": chosen,
    }  # fmt: skip


@condition("⑦", "same-prompts")
def _same_prompts(facts):
    """철회 뒤에 물은 모든 문항의 prompt hash가 비교 세션의 것과 같고 철회 앞의 것과 다르다."""
    facts.done("session-second")
    first, _, after = facts.session.task_calls
    (other,) = facts.compared.task_calls
    different = [item for item in after if _prompts(after[item]) != _prompts(other[item])]
    kept = [item for item in after if set(_prompts(after[item])) & set(_prompts(first[item]))]
    good = set(after) == set(other) == set(first) == facts.world.item_ids
    return good and not different and not kept, {
        "items": len(after), "different_from_without": different, "same_as_before": kept,
    }  # fmt: skip


@condition("⑦", "roots-kept")
def _roots_kept(facts):
    """남은 조각의 root ID가 차례까지 그대로다."""
    facts.done("session-second")
    before = facts.snapshot(BEFORE_STOP)["source_root_ids"]
    after = facts.snapshot(AFTER_RETRACT)["source_root_ids"]
    gone = facts.plan["session"]["retracted"]["root_id"]
    good = before == facts.world.roots() and after == [root for root in before if root != gone]
    return good and len(after) == len(before) - 1, {"before": len(before), "after": len(after)}


def _reasked(facts: Facts) -> int:
    return len(facts.plan["session"]["reasked"])


def retraction_values(facts: Facts) -> dict:
    """철회한 조각에 기대던 문항의 답 변화율과 나머지 문항의 답 유지율. 판정에 들지 않는다."""
    run, grounded = facts.session, set(facts.plan["session"]["retracted"]["grounded"])
    first = {row["item_id"]: _answer(row) for row in run.predictions}
    changed = {row["item_id"]: _answer(row) != first[row["item_id"]]
               for row in run.reasks[_reasked(facts):]}  # fmt: skip
    near = [changed[item] for item in changed if item in grounded]
    far = [changed[item] for item in changed if item not in grounded]
    return {
        "grounded_items": len(near),
        "grounded_changed_rate": sum(near) / len(near) if near else None,
        "other_items": len(far),
        "other_kept_rate": far.count(False) / len(far) if far else None,
    }


# 재현


@condition("determinism", "two-runs")
def _two_runs(facts):
    """같은 설정의 run 둘(in 칸)의 답, 출력 token id, 장부의 호출 수와 token이 같다."""
    one, two = (facts.repeat(name) for name in REPEATS)
    different = [
        "/".join(pair) for pair in one
        if _outcome(one[pair]) != _outcome(two[pair]) or one[pair].folder == two[pair].folder
    ]  # fmt: skip
    good = set(one) == set(two) == {(arm, "obs") for arm in facts.scope["arms"]}
    return good and not different, {"different": different}


def _outcome(run: Run) -> tuple:
    """시각과 시간을 뺀 run의 결과."""
    names = ("item_or_piece_id", "retry_index", "call_kind", "tokens_in_logical",
             "tokens_in_uncached", "tokens_cache_read", "tokens_cache_write", "tokens_out")  # fmt: skip
    calls = [[row[name] for name in names] for row in run.rows if row["row_type"] == "call"]
    tokens = [{item: _tokens(found) for item, found in part.items()} for part in run.task_calls]
    return run.predictions, calls, tokens


@condition("determinism", "weights-unchanged")
def _weights_unchanged(facts):
    """run마다 시작·재개와 끝·중단의 가중치 hash가 같고 모든 run이 한 값이다(KS-04)."""
    runs: dict = {**facts.batch, "session": facts.session, "compared": facts.compared}
    for name in REPEATS:
        runs |= {(name, *pair): run for pair, run in facts.repeat(name).items()}
    seen = set()

    def holds(run):
        marks = [row for row in run.events if row["event"] in ("start", "resume", "end", "suspend")]
        opened = sum(row["event"] in ("start", "resume") for row in marks)
        found = {row["weights_sha256"] for row in marks}
        seen.update(found)
        return len(found) == 1 and None not in found and len(marks) == 2 * opened > 0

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
    """명령마다 끝난 뒤에 그것이 띄운 프로세스가 남지 않았다."""
    _after(facts)
    left = {}
    for path in sorted((facts.out / COMMANDS).iterdir()):
        if found := read_json(path)["processes_left"]:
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
    return next((state for state in (FAIL, NOT_RUN) if state in states), PASS)


def judge(facts: Facts, steps: Sequence[str] = tuple(STEPS)) -> list[dict]:
    """단계마다의 상태와 조건."""
    found = []
    for step in steps:
        rows = [_judge_one(facts, one) for one in CONDITIONS if one.step == step]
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
    """PASS가 아닌 조건의 이름."""
    return [
        {"step": step["step"], "condition": row["name"], "status": row["status"]}
        for step in steps for row in step["conditions"] if row["status"] != PASS
    ]  # fmt: skip


def limits(code_source: str | None) -> list[dict]:
    """이 실행이 보이지 못하는 것."""
    return [SNAPSHOT_CHECK, KEPT_RUNTIME, *([REMOTE_WRAPPER] if code_source == "git" else [])]

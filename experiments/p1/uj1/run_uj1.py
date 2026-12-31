"""사용자 여정 UJ1 가운데 ①·②·④·⑪을 실제 명령으로 처음부터 끝까지 돈다(docs/21-p1-melete-mvp.md 8.1절).

    python -m experiments.p1.uj1.run_uj1 --model-dir <폴더> --base local:<모델 id>[@<revision>] \\
        --out <새 폴더> [--tokenizer <폴더>] [--arms base,ctx-full,hope,mel-full] [--device cpu]

arm마다 `fcl script`의 process 둘이다. 첫 process가 세션을 열고(①), 조각을 넣고(②), 질문 하나를 묻고(④),
저장하고 중단한다(⑪). 새 process가 이어받아 복원하고, 같은 질문을 다시 묻고, 그 칸의 과제를 모두 묻고
닫는다(⑪). 모든 arm의 세션이 끝난 뒤에 arm마다 채점하고(`fcl report`) 원장에 줄을 붙인다
(`fcl-eval ledger append`). 시험대의 명령은 자식 process로만 부른다.

세계는 dev-A의 첫 seed 하나이고 렌더링은 obs, 칸은 in이다. ④에서 묻는 것은 그 칸의 첫 문항이다. 그것이 새
개체의 질문인지는 정답 쪽 파일에만 있어, 모든 실행이 끝난 뒤에 읽어 결과에 적는다.

`--out`에 쓰는 것: `uj1_result.json`(결과), `world/`, `scripts/`, `state/`, `runs/`, `ledger.tsv`(이번 실행의
원장. 저장소의 원장에는 쓰지 않는다).

arm의 상태

- PASS: 항목이 모두 맞다. 배선이 맞다는 뜻이고 답이 맞다는 뜻이 아니다.
- PLACEHOLDER: 항목이 모두 맞지만 그 군은 빈 자리다. 쓰지도 배우지도 답하지도 않았다. 군의 결과가 아니다.
- NOT RUN: `session start`가 GROUP_NOT_AVAILABLE 또는 ARM_NOT_AVAILABLE로 거부됐다.
- FAIL: 어긋난 항목이 있다. 앞 단계가 실패해 볼 것이 없는 항목도 FAIL이다.

종료 코드: 0 = 모두 PASS나 PLACEHOLDER, 1 = FAIL이 있다, 2 = 인자나 폴더가 틀렸다(아무것도 만들지 않는다),
4 = FAIL은 없고 NOT RUN이 있다.

무작위 초기화 소형 모델로 돈 결과는 배선의 확인이고 근거가 아니다.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True  # 코드 폴더에 파일이 생기면 그 run은 INVALID다

import argparse  # noqa: E402
import contextlib  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import signal  # noqa: E402
import subprocess  # noqa: E402
import time  # noqa: E402
from collections.abc import Callable, Mapping, Sequence  # noqa: E402
from dataclasses import dataclass  # noqa: E402
from pathlib import Path  # noqa: E402

import fcl  # noqa: E402
from fcl.bench.data.tokens import TokenCounter  # noqa: E402
from fcl.contracts import files, ledger, scoring  # noqa: E402
from fcl.contracts.errors import (  # noqa: E402
    ARM_NOT_AVAILABLE,
    GROUP_NOT_AVAILABLE,
    ContractError,
    FormatError,
)
from fcl.model.data_ext.worlds import MadeWorld, make_world  # noqa: E402
from fcl.model.groups.binding import identify_run, registry_state  # noqa: E402
from fcl.model.groups.placeholder import MARKER_FILE  # noqa: E402

SCHEMA_VERSION = "fcl.model.uj1/v0"
RESULT_FILE = "uj1_result.json"
ROOT = Path(__file__).resolve().parents[3]  # 이 스크립트가 든 저장소(사본이면 사본)

PARTITION, SEED = "dev-A", 1_000_000
RENDERING, TIER = "obs", "in"
SNAPSHOT = "kept"
GROUP_OF_ARM: Mapping[str, str] = {
    "base": "transformer", "ctx-full": "transformer",
    "hope": "hope", "mel-full": "melete",
}  # fmt: skip

PASS, FAIL, NOT_RUN, PLACEHOLDER = "PASS", "FAIL", "NOT RUN", "PLACEHOLDER"
CHECKS = (
    "pid-changed", "state-restored", "answer-kept", "run-ok", "scored", "ledger-verified",
)  # fmt: skip
PLACEHOLDER_CHECK = "placeholder-seen"
# 다시 물은 뒤의 답이 달라도 raw_text는 같다(처음 생성한 글이다). 그래서 다섯을 모두 견준다
ANSWER_FIELDS = ("item_id", "raw_text", "retry_texts", "answer_line", "response_kind")

EXIT_DONE, EXIT_FAILED, EXIT_REFUSED, EXIT_NOT_RUN = 0, 1, 2, 4
LIMIT_S = 3600.0  # 자식 process 하나의 시간 한도
_STDERR_KEPT = 4000  # 글자. 뒤에서부터

NOTE_RANDOM = "근거 아님(무작위 초기화)"
NOTE_UNKNOWN_WEIGHTS = "채점한 run이 없어 가중치의 출처를 적지 못했다"
NOTE_NOT_TRANSFER = "④는 질문 하나의 배선만 보았다. 새 개체의 질문이 아니다"
NOTE_PLACEHOLDER = (
    "PLACEHOLDER는 빈 자리가 세션, 저장과 복원, 채점, 원장을 지났다는 뜻이다. 그 군의 결과가 아니다"
)
NOTE_NOT_RUN = "NOT RUN인 arm은 session start가 거부됐다. 각 항목에 거부 코드를 적었다"

_LOOK = (
    "import json, fcl; print(fcl.__file__, flush=True); "
    "from fcl.runtime.code_state import read_code_state; print(json.dumps(read_code_state()))"
)
_HEAD = re.compile(r"끝 hash: ([0-9a-f]{64})")
_BASE = re.compile(r"local:([^/@\s]+/[^/@\s]+)(?:@[0-9a-f]{40})?")


# --- 판정: 입력을 받아 상태를 준다. 파일을 읽지 않고 명령을 부르지 않는다 ---------------------------


@dataclass(frozen=True)
class Check:
    status: str
    why: str


def _judged(holds: bool, why: str) -> Check:
    return Check(PASS if holds else FAIL, why)


def pid_changed(script: int, start: int | None, resume: int | None) -> Check:
    """세션을 연 process와 이어받은 process가 다르고, 둘 다 이 스크립트가 아닌가."""
    holds = None not in (start, resume) and len({script, start, resume}) == 3
    return _judged(holds, f"start {start}, resume {resume}, script {script}")


def state_restored(saved: str | None, restored: str | None) -> Check:
    """`save`가 알린 state digest와 새 process의 `restore`가 알린 것이 같은가."""
    return _judged(saved is not None and saved == restored, f"save {saved}, restore {restored}")


def answer_kept(first: Mapping | None, again: Mapping | None) -> Check:
    """앞 process의 답과 복원한 뒤의 답이 다섯 칸에서 같은가. 답의 글은 까닭에 싣지 않는다."""
    if first is None or again is None:
        return Check(FAIL, "답이 없다")
    different = [
        name for name in ANSWER_FIELDS
        if name not in first or name not in again or first[name] != again[name]
    ]  # fmt: skip
    return _judged(not different, f"다른 칸: {', '.join(different) or '없음'}")


def run_ok(codes: Sequence[int | None], done: Mapping | None) -> Check:
    """세션의 process 둘이 0으로 끝났고(한도를 넘겨 끝낸 것은 null이다) DONE이 OK인가."""
    if done is None:
        return Check(FAIL, f"DONE이 없다(종료 코드 {list(codes)})")
    return _judged(
        list(codes) == [0, 0] and done.get("status") == "OK",
        f"종료 코드 {list(codes)}, DONE {done.get('status')}: {done.get('reason')}",
    )


def scored(code: int | None, result: Mapping | None) -> Check:
    """채점의 종료 코드가 0이고 INVALID의 사유가 없고 장부가 맞는가."""
    if not isinstance(result, Mapping):
        return Check(FAIL, f"채점 결과가 없거나 형식이 잘못됨(종료 코드 {code})")
    reasons, matched = result.get("invalid_reasons"), result.get("ledger_match")
    if not isinstance(reasons, list) or type(matched) is not bool:
        return Check(FAIL, f"채점 결과의 invalid_reasons 또는 ledger_match 형식이 잘못됨(종료 코드 {code})")
    return _judged(
        code == 0 and reasons == [] and matched is True,
        f"종료 코드 {code}, invalid_reasons {reasons}, ledger_match {matched}",
    )


def ledger_verified(
    appended: int | None, verified: int | None, run_ids: Sequence[str], run_id: str
) -> Check:
    """줄을 붙인 것과 사슬의 확인이 0으로 끝났고 이 run의 줄이 하나 있는가."""
    rows = run_ids.count(run_id)
    return _judged(
        appended == 0 and verified == 0 and rows == 1,
        f"종료 코드 append {appended}, verify {verified}, 이 run의 줄 {rows}개",
    )


def placeholder_seen(
    kind: str | None, result: Mapping | None, done: Mapping | None, asked: int
) -> Check:
    """빈 자리의 run인가: 종류, 채점한 문항 0(물은 것은 `asked`개), 봉인된 표지."""
    valid_score = scored(0, result)
    if valid_score.status != PASS:
        return Check(FAIL, f"채점 결과가 유효하지 않다: {valid_score.why}")
    tiers = result.get("tiers")
    if not isinstance(tiers, Mapping):
        return Check(FAIL, "채점 결과의 tiers 형식이 잘못됨")
    n = given = 0
    for tier in tiers.values():
        if not isinstance(tier, Mapping) or not isinstance(tier.get("by_type"), Mapping):
            return Check(FAIL, "채점 결과의 by_type 형식이 잘못됨")
        for row in tier["by_type"].values():
            if not isinstance(row, Mapping) or "n" not in row or "scored" not in row:
                return Check(FAIL, "채점 결과의 문항 수가 빠짐")
            row_n, row_given = row["n"], row["scored"]
            if type(row_n) is not int or type(row_given) is not int:
                return Check(FAIL, "채점 결과의 문항 수 형식이 잘못됨")
            if not 0 <= row_given <= row_n:
                return Check(FAIL, "채점 결과의 문항 수 범위가 잘못됨")
            n += row_n
            given += row_given
    if not isinstance(done, Mapping) or not isinstance(done.get("outputs"), Mapping):
        return Check(FAIL, "DONE 또는 outputs 형식이 잘못됨")
    marked = MARKER_FILE in done["outputs"]
    return _judged(
        kind == "placeholder" and given == 0 and n == asked > 0 and marked,
        f"kind {kind}, scored {given}, n {n}(물은 문항 {asked}), DONE의 {MARKER_FILE} "
        f"{'있음' if marked else '없음'}",
    )


def refused_start(record: Mapping | None, expected: str) -> Check:
    """`session start`가 예상한 코드로 거부됐으면 NOT RUN이다."""
    error = (record or {}).get("error")
    if error is None:
        return Check(FAIL, f"session start의 {expected} 거부 응답이 없다")
    status = NOT_RUN if error["code"] == expected else FAIL
    return Check(status, f"session start: {error['code']}: {error['message']}")


def names_of(arm: str) -> tuple[str, ...]:
    """그 arm의 항목."""
    return (*CHECKS, PLACEHOLDER_CHECK) if arm == "mel-full" else CHECKS


def status_of(arm: str, checks: Mapping[str, Check]) -> str:
    """항목들에서 arm의 상태. 빈 자리의 arm은 모두 맞아도 PASS가 아니다."""
    found = {check.status for check in checks.values()}
    if FAIL in found or set(checks) != set(names_of(arm)):
        return FAIL
    if NOT_RUN in found:
        return NOT_RUN
    if arm == "hope":
        return FAIL
    return PLACEHOLDER if arm == "mel-full" else PASS


def exit_code(statuses: Sequence[str]) -> int:
    if FAIL in statuses:
        return EXIT_FAILED
    return EXIT_NOT_RUN if NOT_RUN in statuses else EXIT_DONE


# --- 자식 process -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Ended:
    """끝난 명령. 시간 한도를 넘겨 끝낸 것은 `code`가 None이다."""

    code: int | None
    stdout: str
    stderr: str

    def records(self) -> list[dict]:
        """`fcl script`가 낸 줄들. 끊긴 줄은 버린다."""
        found = []
        for line in self.stdout.split("\n"):  # splitlines()는 답 안의 U+2028 같은 문자에서도 끊는다
            with contextlib.suppress(ValueError):
                found.append(json.loads(line))
        return [record for record in found if isinstance(record, dict)]


def spawn(argv: Sequence[str], environ: Mapping[str, str], limit: float = LIMIT_S) -> Ended:
    """명령 하나를 자기 process group으로 돈다. 한도를 넘기면 그 group만 끝낸다."""
    child = subprocess.Popen(
        argv, cwd=ROOT, env=environ, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, start_new_session=True,
    )  # fmt: skip
    code: int | None = None
    try:
        out, err = child.communicate(timeout=limit)
        code = child.returncode
    except BaseException as error:  # 사람이 끊은 때에도 자식을 남기지 않는다
        with contextlib.suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGKILL)
        out, err = child.communicate()
        if not isinstance(error, subprocess.TimeoutExpired):
            raise
    return Ended(code, out.decode(errors="replace"), err.decode(errors="replace"))


def child_environ(out: Path) -> dict[str, str]:
    return {
        **os.environ, "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1",
        "FCL_RESULTS_DIR": str(out),
    }  # fmt: skip


def masker(out: Path, marks: Mapping[str, Path]) -> Callable[[str], str]:
    """글의 절대 경로를 바꾸는 함수: `out` 아래는 그 기준의 상대 경로로, `marks`의 폴더는 표지로.

    그 밖의 절대 경로는 마지막 이름만 남긴다.
    """
    named = [(path, mark) for mark, path in marks.items()] + [(out, "")]
    named.sort(key=lambda pair: len(str(pair[0])), reverse=True)
    rules = [(re.compile(re.escape(str(path)) + r"(?![\w-]|\.\w)"), mark) for path, mark in named]

    def mask(text: str) -> str:
        for path, mark in rules:
            if mark:
                text = path.sub(mark, text)
            else:
                text = re.sub(path.pattern + "/", "", text)
                text = path.sub(".", text)
        return re.sub(r"""(?<![\w.<>/-])/(?:[^\s"'`:,;()\[\]]*/)?([^\s"'`:,;()\[\]/]+)""",
                      r"<outside>/\1", text)  # fmt: skip

    return mask


# --- 실행 ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Plan:
    """검사를 지난 인자. 아직 아무것도 만들지 않았다."""

    arms: tuple[str, ...]
    out: Path
    model: Path
    tokenizer: Path
    base: str
    device: str
    counter: TokenCounter
    code: Mapping
    look: Ended


def _json_file(path: Path) -> dict | None:
    """파일의 JSON 객체. 없거나 읽히지 않으면 None이고, 그것을 보는 항목이 FAIL이 된다."""
    try:
        found = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) else None


class Journey:
    def __init__(self, plan: Plan):
        self.plan, self.out = plan, plan.out
        self.mask = masker(
            plan.out, {"<model>": plan.model, "<tokenizer>": plan.tokenizer, "<code>": ROOT}
        )
        self.commands: list[dict] = []
        self.seen: dict[str, dict] = {arm: {} for arm in plan.arms}  # arm마다 모은 사실
        self.head: str | None = None  # 원장의 끝 hash

    # 자리

    def run_id(self, arm: str) -> str:
        return f"uj1-{arm}"

    def run_dir(self, arm: str) -> Path:
        return self.out / "runs" / self.run_id(arm)

    # 명령

    def note(self, arm: str | None, argv: Sequence, ended: Ended, seconds: float, **more) -> None:
        record = {
            "arm": arm, "argv": [self.mask(str(word)) for word in argv], "exit_code": ended.code,
            "timed_out": ended.code is None, "seconds": round(seconds, 1), **more,
        }  # fmt: skip
        if ended.code != 0:
            record["stderr"] = self.mask(ended.stderr)[-_STDERR_KEPT:]
        self.commands.append(record)

    def command(self, arm: str | None, program: str, *words: object) -> Ended:
        """`program`은 이 Python과 같은 환경의 명령이다."""
        given, started = [str(word) for word in words], time.monotonic()
        path = Path(sys.executable).with_name(program)
        ended = spawn([str(path), *given], child_environ(self.out))
        self.note(arm, [program, *given], ended, time.monotonic() - started)
        return ended

    def script(self, arm: str, name: str, lines: Sequence[Sequence], refused: str | None = None):
        """줄들을 파일로 써 `fcl script`로 돈다. (끝, 줄마다의 레코드나 None)을 준다."""
        path = self.out / "scripts" / f"{arm}-{name}.jsonl"
        path.parent.mkdir(exist_ok=True)
        argvs = [[str(word) for word in line] for line in lines]
        given = [{"argv": a, "expect_error": refused} if refused else a for a in argvs]
        path.write_text(
            "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in given), encoding="utf-8"
        )
        ended = self.command(arm, "fcl", "script", "--file", path)
        by_line = {record.get("line"): record for record in ended.records()}
        found = [by_line.get(number) for number in range(1, len(argvs) + 1)]
        self.commands[-1]["lines"] = [
            {
                "argv": [self.mask(word) for word in argv],
                "exit_code": record and record.get("exit_code"),  # null은 돌지 않은 줄이다
                "error": record and record.get("error") and {
                    name: self.mask(text) for name, text in record["error"].items()
                },
            }
            for argv, record in zip(argvs, found, strict=True)
        ]  # fmt: skip
        return ended, found

    # 세션

    def opening(self, arm: str, world: MadeWorld) -> tuple:
        plan = self.plan
        return (
            "session", "start", "--group", GROUP_OF_ARM[arm], "--arm", arm, "--base", plan.base,
            "--model-dir", plan.model, "--device", plan.device, "--state", self.out / "state" / arm,
            "--runs-dir", self.out / "runs", "--run-id", self.run_id(arm), "--world-dir", world.folder,
            "--rendering", RENDERING, "--volume", TIER, "--on-stop", "suspend",
        )  # fmt: skip

    def sessions(self, arm: str, world: MadeWorld, item: str) -> None:
        """①②④⑪을 process 둘로 돈다. 첫 process가 실패하면 둘째는 돌지 않는다."""
        on = ("--state", self.out / "state" / arm)
        questions = world.folder / files.QUESTION_FILES["gen"]
        ask = ("ask", *on, "--set", questions, "--item", item, "--trace")
        close = ("experience", "close", *on)
        first, rows = self.script(arm, "first", [
            self.opening(arm, world),
            ("experience", "add", *on, "--session-file", world.folder / files.STREAM_FILES[RENDERING]),
            close, ask,
            ("save", *on, "--snapshot", SNAPSHOT),
            ("session", "stop", *on),
        ])  # fmt: skip
        seen = self.seen[arm]
        seen["answer"], seen["saved"] = _answer(rows[3]), _digest(rows[4])
        seen["codes"] = [first.code]
        if first.code != 0:
            return
        second, rows = self.script(arm, "second", [
            ("session", "resume", *on, "--run", self.run_dir(arm), "--model-dir", self.plan.model,
             "--on-stop", "close"),
            ("restore", *on, "--snapshot", SNAPSHOT),
            close, ask,
            ("task", *on, "--set", questions),
            ("session", "stop", *on),
        ])  # fmt: skip
        seen["codes"].append(second.code)
        seen["restored"], seen["again"] = _digest(rows[1]), _answer(rows[3])

    def unavailable(self, arm: str, world: MadeWorld, expected: str) -> Check:
        """실제 명령이 예상한 코드로 거부하는지 본다."""
        _, (record,) = self.script(
            arm, "start", [self.opening(arm, world)], refused=expected
        )
        found = refused_start(record, expected)
        return Check(found.status, self.mask(found.why))

    # 채점과 원장

    def score(self, arm: str, world: MadeWorld) -> None:
        run, seen = self.run_dir(arm), self.seen[arm]
        oracle = ("--oracle-dir", world.folder / "oracle")
        seen["scored_with"] = self.command(arm, "fcl", "report", "--run", run, *oracle, "--json").code
        try:
            seen["result"] = scoring.read_result(run / scoring.RESULT_FILE)
        except (ContractError, OSError):
            return
        added = self.command(
            arm, "fcl-eval", "ledger", "append", "--run-dir", run, *oracle, "--ledger", self.ledger,
        )  # fmt: skip
        seen["appended"] = added.code
        if told := _HEAD.search(added.stdout):
            self.head = told[1]

    @property
    def ledger(self) -> Path:
        return self.out / "ledger.tsv"

    def verify(self) -> tuple[int | None, list[str]]:
        """(사슬의 확인의 종료 코드, 원장의 줄마다의 run id). 끝 줄은 밖에 적어 둔 끝 hash로 본다."""
        if not self.ledger.exists():
            return None, []
        head = () if self.head is None else ("--expected-head", self.head)
        ended = self.command(None, "fcl-eval", "ledger", "verify", "--ledger", self.ledger, *head)
        try:
            return ended.code, [row["run_id"] for row in ledger.verify_ledger(self.ledger.read_bytes())]
        except ContractError:
            return ended.code, []

    # 판정

    def pids(self, arm: str) -> dict[str, int | None]:
        """run의 이벤트에서 세션을 연 process와 이어받은 process. 하나가 아니면 null이다."""
        found: dict[str, list] = {"start": [], "resume": []}
        with contextlib.suppress(OSError, ValueError):
            for line in (self.run_dir(arm) / "events.jsonl").read_bytes().splitlines():
                event = json.loads(line)
                if event["event"] in found:
                    found[event["event"]].append(event.get("pid"))
        return {name: pids[0] if len(pids) == 1 else None for name, pids in found.items()}

    def judge(self, arm: str, verified: tuple[int | None, list[str]], asked: int) -> dict[str, Check]:
        seen, pids = self.seen[arm], self.pids(arm)
        done, result = _json_file(self.run_dir(arm) / "DONE"), seen.get("result")
        found = {
            "pid-changed": pid_changed(os.getpid(), pids["start"], pids["resume"]),
            "state-restored": state_restored(seen.get("saved"), seen.get("restored")),
            "answer-kept": answer_kept(seen.get("answer"), seen.get("again")),
            "run-ok": run_ok(seen["codes"], done),
            "scored": scored(seen.get("scored_with"), result),
            "ledger-verified": ledger_verified(seen.get("appended"), *verified, self.run_id(arm)),
        }
        if PLACEHOLDER_CHECK in names_of(arm):
            try:
                kind = identify_run(self.run_dir(arm)).kind
            except (ContractError, OSError, ValueError):
                kind = None
            found[PLACEHOLDER_CHECK] = placeholder_seen(kind, result, done, asked)
        return {name: Check(check.status, self.mask(check.why)) for name, check in found.items()}

    # 전체

    def run(self) -> dict:
        plan = self.plan
        self.out.mkdir(parents=True)
        self.note(None, ["python", "-c", _LOOK], plan.look, 0.0)
        world = make_world(PARTITION, SEED, plan.counter, self.out / "world")
        cell = files.read_cuts(world.folder / files.CUTS_FILE)[RENDERING][TIER]["item_ids"]

        fixed: dict[str, Check] = {}  # 돌지 않은 arm의 모든 항목
        for arm in plan.arms:
            if GROUP_OF_ARM[arm] != "transformer":
                try:
                    state = registry_state()
                except ContractError as error:  # 반만 열린 등록표
                    fixed[arm] = Check(FAIL, str(error))
                    continue
                if state == "closed":
                    fixed[arm] = self.unavailable(arm, world, GROUP_NOT_AVAILABLE)
                    continue
                if arm == "hope":
                    fixed[arm] = self.unavailable(arm, world, ARM_NOT_AVAILABLE)
                    continue
            self.sessions(arm, world, cell[0])
        ran = [arm for arm in plan.arms if arm not in fixed]
        for arm in ran:
            self.score(arm, world)
        verified = self.verify()

        arms = {}
        for arm in plan.arms:
            if arm in fixed:
                checks, pids = dict.fromkeys(names_of(arm), fixed[arm]), None
            else:
                checks = self.judge(arm, verified, len(cell))
                pids = {"script": os.getpid(), **self.pids(arm)}
            arms[arm] = {
                "group": GROUP_OF_ARM[arm],
                "status": status_of(arm, checks),
                "checks": {name: vars(check) for name, check in checks.items()},
                "pids": pids,
                "run_id": None if arm in fixed else self.run_id(arm),
            }
        asked_type, asked_subtype = _kind_of(world, cell[0])
        rehearsal, model = self.facts(ran)
        record = {
            "schema_version": SCHEMA_VERSION,
            "exit_code": exit_code([found["status"] for found in arms.values()]),
            "rehearsal": rehearsal,
            "code": {name: plan.code.get(name) for name in ("commit", "dirty", "source")},
            "model": model,
            "world": {
                "partition": world.partition, "seed": world.seed, "world_id": world.world_id,
                "world_sha256": world.world_sha256, "rendering": RENDERING, "tier": TIER,
                "questions": len(cell), "asked_item": cell[0], "asked_type": asked_type,
                "asked_subtype": asked_subtype,
            },
            "arms": arms,
            "notes": _notes(rehearsal, model, asked_type, [a["status"] for a in arms.values()]),
            "commands": self.commands,
        }  # fmt: skip
        text = json.dumps(record, ensure_ascii=False, indent=1, allow_nan=False)
        (self.out / RESULT_FILE).write_text(text + "\n", encoding="utf-8")
        return record

    def facts(self, ran: Sequence[str]) -> tuple[bool | None, dict]:
        """(채점이 적은 rehearsal, 봉인된 모델의 이름과 가중치의 출처). 채점한 run이 없으면 null이다."""
        metas = [_json_file(self.run_dir(arm) / "score_meta.json") for arm in ran]
        told = [meta["rehearsal"] for meta in metas if meta is not None]
        model = {"id": _BASE.fullmatch(self.plan.base)[1], "revision": None, "weights_origin": None}
        for manifest in (_json_file(self.run_dir(arm) / "manifest.json") for arm in ran):
            if manifest is not None:
                model = {name: manifest["model"].get(name) for name in model}
                break
        return (any(told) if told else None), model


def _answer(record: Mapping | None) -> dict | None:
    """`ask` 한 줄의 답에서 견줄 칸 가운데 있는 것만 옮긴다."""
    if not isinstance(record, Mapping):
        return None
    result = record.get("result")
    if not isinstance(result, Mapping):
        return None
    answers = result.get("answers")
    if not isinstance(answers, list) or not answers:
        return None
    answer = answers[0]
    if not isinstance(answer, Mapping):
        return None
    return {name: answer[name] for name in ANSWER_FIELDS if name in answer}


def _digest(record: Mapping | None) -> str | None:
    return ((record or {}).get("result") or {}).get("state_digest")


def _kind_of(world: MadeWorld, item_id: str) -> tuple[str, str]:
    """물은 문항의 과제와 하위유형. 정답 쪽 파일을 읽는 곳은 여기뿐이고 모든 실행이 끝난 뒤다."""
    items = files.read_items(world.folder / files.ITEMS_FILE)
    [found] = [item for item in items if item.item_id == item_id]
    return found.type, found.subtype


def _notes(rehearsal: bool | None, model: Mapping, asked: str, statuses: Sequence[str]) -> list[str]:
    notes = []
    if rehearsal or model["weights_origin"] == "random-init":
        notes.append(NOTE_RANDOM)
    elif rehearsal is None:
        notes.append(NOTE_UNKNOWN_WEIGHTS)
    if asked != "transfer":
        notes.append(NOTE_NOT_TRANSFER)
    if PLACEHOLDER in statuses:
        notes.append(NOTE_PLACEHOLDER)
    if NOT_RUN in statuses:
        notes.append(NOTE_NOT_RUN)
    return notes


# --- 명령 ---------------------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m experiments.p1.uj1.run_uj1", allow_abbrev=False,
        description="UJ1의 ①·②·④·⑪을 실제 명령으로 돈다",
    )  # fmt: skip
    parser.add_argument("--model-dir", required=True, type=Path, help="모델 파일이 있는 폴더")
    parser.add_argument("--base", required=True, help="local:<모델 id>[@<revision>]")
    parser.add_argument("--out", required=True, type=Path, help="아직 없는 폴더")
    parser.add_argument("--tokenizer", type=Path, help="tokenizer.json의 폴더. 기본값은 모델 폴더")
    parser.add_argument("--arms", default=",".join(GROUP_OF_ARM), help="쉼표로 이은 arm. 기본값은 넷 전부")
    parser.add_argument("--device", default="cpu", help="기본값 cpu")
    return parser


def _arms(text: str) -> tuple[str, ...]:
    arms = tuple(text.split(","))
    if unknown := [arm for arm in arms if arm not in GROUP_OF_ARM]:
        raise FormatError(f"--arms: unknown arm {unknown[0]!r}")
    if len(set(arms)) != len(arms):
        raise FormatError("--arms: an arm is given twice")
    return arms


def _folder(name: str, path: Path) -> Path:
    if not path.is_dir():
        raise FormatError(f"{name} is not a folder")
    return path.resolve()


def _look_at_code(out: Path) -> tuple[dict, Ended]:
    """맨 처음의 자식 process: 명령이 쓰는 코드가 이 저장소의 것인가, 그 commit은 무엇인가."""
    ended = spawn([sys.executable, "-c", _LOOK], child_environ(out))
    place, _, state = ended.stdout.partition("\n")
    for used in (place, fcl.__file__):
        if not used or not Path(used).resolve().is_relative_to(ROOT):
            raise FormatError("the commands do not use the fcl package of this repository")
    if ended.code != 0:
        raise FormatError("the state of the code cannot be read")
    return json.loads(state), ended


def _plan(options: argparse.Namespace) -> Plan:
    arms = _arms(options.arms)
    if not _BASE.fullmatch(options.base):
        raise FormatError("--base is local:<model id>[@<revision>]")
    if os.path.lexists(options.out):
        raise FormatError("--out is already there")
    out = options.out.resolve()
    model = _folder("--model-dir", options.model_dir)
    tokenizer = model if options.tokenizer is None else _folder("--tokenizer", options.tokenizer)
    if any(out.is_relative_to(folder) for folder in (ROOT, model, tokenizer)):
        raise FormatError("--out is outside the code, model and tokenizer folders")
    counter = TokenCounter(tokenizer)
    code, look = _look_at_code(out)
    return Plan(arms, out, model, tokenizer, options.base, options.device, counter, code, look)


def main(argv: Sequence[str] | None = None) -> int:
    options = _parser().parse_args(argv)
    try:
        plan = _plan(options)
    except (ContractError, OSError, ValueError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return EXIT_REFUSED
    record = Journey(plan).run()
    for note in record["notes"]:
        print(note)
    for arm, found in record["arms"].items():
        print(f"{arm}: {found['status']}")
        for name, check in found["checks"].items():
            if check["status"] != PASS:
                print(f"  {name}: {check['status']}: {check['why']}")
    print(f"exit {record['exit_code']}")
    return record["exit_code"]


if __name__ == "__main__":
    sys.exit(main())

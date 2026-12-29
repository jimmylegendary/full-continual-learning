"""run 폴더의 무결 검사: 장부의 대조 일곱, 그 밖의 INVALID 사유, 세계 내용의 대조 둘(docs/22 C4).

**대조 일곱.** `ledger_match`는 일곱이 모두 맞을 때만 true다.

| 이름 | 보는 것 |
|---|---|
| `run_names` | (a) run_id, 세계 hash, 렌더링이 run manifest, `DONE`, 장부, 예측 파일에서 같다(그 파일에 있는 값끼리) |
| `done_files` | (b) `DONE`의 목록과 지금의 파일이 같고, 필수 파일이 모두 그 목록에 있고, 목록 밖에는 뒤에 생기는 셋뿐이고, 모두 일반 파일이다 |
| `metrics` | (c) 장부가 끝난 run의 것이다(`check_metrics`) |
| `tiers` | (d) 과제 구간이 있는 칸, run manifest의 칸, 채점하는 칸이 같다 |
| `asked_items` | (e) 칸마다 물은 문항이 필수 문항에서 옮긴 것과 불가를 뺀 나머지와 같다 |
| `totals` | (f) `totals.json`이 장부에서 다시 센 값과 같다(`check_report`) |
| `last_segment` | (g) 칸마다 준비가 아닌 마지막 구간이 과제다 |

한 대조가 기대는 것은 `CHECKS`에 있다. 기대는 것이 true가 아니면 그 대조는 보지 못한 것이고 null이다.
검사 하나가 예외를 내도 나머지를 마저 본다.

**세계 내용의 대조**(`compare_stream`, `compare_questions`)는 INVALID 사유가 아니고 근거 자격만 막는다.
runtime은 세계를 모르므로 harness가 세계와 다른 글을 넣거나 물은 것은 여기서만 드러난다.

사유의 글에는 파일의 경로와 거부한 값을 싣지 않는다.
"""

from __future__ import annotations

import os
import stat
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from fcl.bench.arms.carry import CARRIED_FILE, request_parts
from fcl.bench.arms.manifest import arm_settings
from fcl.contracts import files, ledger, scoring, vocab
from fcl.contracts.adapter import arm_manifest_sha256
from fcl.contracts.budget import EXCEEDED, check_budget
from fcl.contracts.canon import parse_json, root_id, sha256_hex
from fcl.contracts.errors import LEDGER_MISMATCH, ContractError, FormatError
from fcl.contracts.files import ItemRecord, Piece, Question
from fcl.runtime import manifest as records
from fcl.runtime.recorder import CALLS_NAME, METRICS_NAME, REASKS_NAME, TOTALS_NAME

SCORE_META_FILE = "score_meta.json"
ARM_GROUP = "transformer"  # arm 설정과 요청을 채점기가 다시 만들 수 있는 군

REQUIRED_OUTPUTS = (
    records.MANIFEST_NAME, records.EVENTS_NAME, METRICS_NAME, TOTALS_NAME,
    scoring.PREDICTIONS_FILE, REASKS_NAME, CALLS_NAME,
)  # fmt: skip
AFTER_DONE = (records.DONE_NAME, CARRIED_FILE, scoring.RESULT_FILE, SCORE_META_FILE)

# 대조 → 기대는 것. `world`(세계 hash가 run의 것이다)와 `carried`(옮긴 기록을 읽었다)는 대조가 아니라
# 앞서 정해진 사실이다.
CHECKS: Mapping[str, tuple[str, ...]] = {
    "run_names": (),
    "done_files": (),
    "metrics": (),
    "tiers": ("metrics", "world"),
    "asked_items": ("metrics", "tiers", "world", "carried"),
    "totals": ("metrics",),
    "last_segment": ("metrics",),
}


def told(error: Exception) -> str:
    """사유에 실을 글. 경로가 든 OSError는 종류만 적는다."""
    if isinstance(error, ContractError):
        return error.message
    return str(error) if isinstance(error, records.ManifestError) else type(error).__name__


# --- 읽기 -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Run:
    """run 폴더와 그 manifest. 채점할 수 있는 것만 만든다(`open_run`)."""

    path: Path
    manifest: Mapping
    manifest_sha256: str

    @property
    def run_id(self) -> str:
        return self.manifest["run_id"]

    @property
    def data(self) -> Mapping:
        return self.manifest["data"]

    @property
    def execution(self) -> Mapping:
        return self.manifest["execution"]

    @property
    def rendering(self) -> str:
        return self.data["rendering"]

    @property
    def tiers(self) -> tuple[str, ...]:
        return tuple(self.data["tiers"])

    @property
    def arm(self) -> str:
        return self.execution["arm"]

    @property
    def in_arm_group(self) -> bool:
        return self.execution["group"] == ARM_GROUP

    @property
    def sealed_mode(self) -> str | None:
        return self.execution.get("readout_mode")

    @property
    def weights_origin(self) -> str | None:
        return self.manifest["model"].get("weights_origin")


def open_run(run_dir: str | os.PathLike) -> Run:
    """run manifest를 읽는다. 결과 레코드를 만들 수 없는 run이면 FormatError다.

    세계 없는 세션, 칸이나 렌더링이 적히지 않은 옛 기록이 그렇다. 봉인한 것과 같은지는 여기서 보지
    않는다(`find_reasons`).
    """
    path = Path(run_dir)
    try:
        manifest = records.read_manifest(path)
        digest = records.sha256_file(path / records.MANIFEST_NAME)
    except (OSError, records.ManifestError) as error:
        raise FormatError(f"the run manifest cannot be read ({told(error)})") from None
    data = manifest["data"]
    if any(data.get(name) is None for name in ("world_sha256", "tiers", "rendering")):
        raise FormatError("the run manifest names no world, tiers or rendering to score")
    return Run(path, manifest, digest)


class World:
    """세계 폴더에서 채점에 쓰는 것. 문항과 이름은 만들 때, learner의 파일은 쓸 때 읽는다."""

    def __init__(self, root: Path, rendering: str) -> None:
        self.root, self.rendering = root, rendering
        self.manifest = files.read_world_manifest(root)
        self.sha256 = files.world_hash(root)
        self.items: list[ItemRecord] = files.read_items(root / files.ITEMS_FILE)
        self.person_names = files.world_names(files.read_world(root / files.WORLD_FILE))["person"]

    def item_ids(self, tier: str) -> tuple[str, ...]:
        """그 칸의 필수 문항."""
        return files.cell_item_ids(self.items, self.rendering, tier)

    @cached_property
    def stream(self) -> list[Piece]:
        return files.read_stream(self.root / files.STREAM_FILES[self.rendering])

    @cached_property
    def cuts(self) -> Mapping:
        return files.read_cuts(self.root / files.CUTS_FILE)[self.rendering]

    def count(self, tier: str) -> int:
        """그 칸까지의 누적 조각 수."""
        return self.cuts[tier]["pieces"]

    def pieces(self, tier: str) -> list[Piece]:
        return self.stream[: self.count(tier)]

    @cached_property
    def _questions(self) -> Mapping[str, Mapping[str, Question]]:
        found = {}
        for kind, name in files.QUESTION_FILES.items():
            questions = files.read_questions(self.root / name, kind)
            found[kind] = {question.item_id: question for question in questions}
        return found

    def question(self, item_id: str, mode: str) -> Question:
        found = self._questions["gen" if mode == "gen" else "choice"].get(item_id)
        if found is None:
            raise FormatError(f"the world has no question {item_id}")
        return found


def read_objects(path: Path) -> tuple[list[Mapping], int]:
    """JSON 줄 파일의 객체들과 읽지 못한 줄의 수. 파일이 없거나 읽히지 않으면 OSError다."""
    found, bad = [], 0
    for line in path.read_bytes().splitlines():
        try:
            record = parse_json(line)
        except FormatError:
            record = None
        if isinstance(record, Mapping):
            found.append(record)
        else:
            bad += 1
    return found, bad


def read_predictions(path: Path) -> tuple[list[tuple[int, scoring.Prediction]], list[str]]:
    """(줄 번호, 예측)들과, 읽지 못한 줄마다의 사유. 읽지 못한 예측은 빠진 문항이 된다."""
    try:
        data = path.read_bytes()
    except OSError as error:
        return [], [f"예측 파일을 읽지 못함 ({told(error)})"]
    found, reasons, seen = [], [], set()
    *lines, rest = data.split(b"\n")
    if rest:
        reasons.append(f"예측 파일의 {len(lines) + 1}번째 줄이 쓰다 만 줄임")
    for number, line in enumerate(lines, start=1):
        try:
            prediction = scoring.Prediction.from_record(parse_json(line))
            key = prediction.item_id, prediction.tier
            if key in seen:
                raise FormatError(f"{key[0]}의 {key[1]} 예측이 앞에 이미 있음")
        except FormatError as error:
            reasons.append(f"예측 파일의 {number}번째 줄이 형식에 맞지 않음: {error.message}")
            continue
        seen.add(key)
        found.append((number, prediction))
    return found, reasons


@dataclass(frozen=True)
class Records:
    """run 폴더의 기록 가운데 읽힌 것. 읽지 못한 것은 `faults`에 사유가 있다."""

    done: Mapping | None
    events: Sequence[Mapping]
    rows: Sequence[Mapping] | None  # 장부. 줄 하나라도 형식에 맞지 않으면 None
    faults: tuple[str, ...]

    def events_of(self, name: str) -> list[Mapping]:
        return [event for event in self.events if event.get("event") == name]

    @property
    def contaminated(self) -> bool | None:
        """host가 붐비던 때가 있었는가(KS-10). 시간의 값을 믿을 수 없다는 표시다. 이벤트가 없으면 모른다."""
        return None if not self.events else any(event.get("contaminated") is True for event in self.events)


def read_records(run: Run, *, ended: bool) -> Records:
    """`ended`는 `DONE`이 있는 run인가다. 도는 중인 run의 쓰다 만 줄은 흠이 아니다."""
    faults: list[str] = []
    done, events, rows = None, [], None
    if ended:
        try:
            done = records.read_done(run.path)
        except (OSError, ValueError, RecursionError) as error:
            faults.append(f"DONE을 읽지 못함 ({told(error)})")
    try:
        events, bad = read_objects(run.path / records.EVENTS_NAME)
        if bad and ended:
            faults.append(f"이벤트 파일에 읽히지 않는 줄이 {bad}개 있음")
    except OSError as error:
        faults.append(f"이벤트 파일을 읽지 못함 ({told(error)})")
    try:
        data = (run.path / METRICS_NAME).read_bytes()
        rows = ledger.parse_metrics(data if ended else data[: data.rfind(b"\n") + 1])
    except (OSError, FormatError) as error:
        if not ended:
            faults.append(f"장부를 읽지 못함 ({told(error)})")
    return Records(done, events, rows, tuple(faults))


def end_mark_sha256(run_dir: Path) -> str | None:
    """`DONE`의 bytes의 sha256. 없거나 일반 파일이 아니거나 읽지 못하면 None이다. 내용은 보지 않는다."""
    path = run_dir / records.DONE_NAME
    try:
        return sha256_hex(path.read_bytes()) if stat.S_ISREG(os.lstat(path).st_mode) else None
    except OSError:
        return None


def read_end_mark(run_dir: Path) -> tuple[dict, str]:
    """(`DONE`의 레코드, 그 bytes의 sha256). 읽지 못하면 LEDGER_MISMATCH다."""
    try:
        done = records.read_done(run_dir)
    except (OSError, ValueError, RecursionError) as error:
        raise ContractError(LEDGER_MISMATCH, f"DONE cannot be read ({told(error)})") from None
    if (digest := end_mark_sha256(run_dir)) is None:
        raise ContractError(LEDGER_MISMATCH, "DONE cannot be read (OSError)")
    return done, digest


# --- 장부의 대조 일곱 ----------------------------------------------------------------------


def other_names(run: Run, lines: Iterable[Mapping]) -> set[str]:
    """기록에 적힌 신원(run_id, 렌더링, 세계 hash) 가운데 run manifest의 것과 다른 key. 없는 key는 안 본다."""
    own = {"run_id": run.run_id, "rendering": run.rendering}
    own |= dict.fromkeys(("world_hash", "world_sha256"), run.data["world_sha256"])
    return {key for line in lines for key in own if key in line and line[key] != own[key]}


def check_done_files(run: Run, done: Mapping | None) -> None:
    """`DONE`의 목록과 지금의 파일이 같은가. 다르면 FormatError다. `done`이 None이면 읽지 못한 것이다.

    목록 밖에는 뒤에 생기는 것(`AFTER_DONE`)만 있고, 필수 파일이 모두 목록에 있고, 모두 일반 파일이어야 한다.
    """
    if done is None:
        raise FormatError("DONE이 읽히지 않아 견줄 목록이 없음")
    compared = records.verify_outputs(run.path, done)
    wrong = {
        "없어진 파일": compared["missing"],
        "바뀐 파일": compared["mismatched"],
        "목록에 없는 파일": sorted(set(compared["unexpected"]) - set(AFTER_DONE)),
        "목록에 빠진 필수 파일": sorted(set(REQUIRED_OUTPUTS) - set(done["outputs"])),
        "일반 파일이 아닌 것": [entry["path"] or "이름 모름" for entry in compared["irregular"]],
    }
    if told_of := [f"{what} {names}" for what, names in wrong.items() if names]:
        raise FormatError("; ".join(told_of))


def run_checks(
    steps: Mapping[str, Callable[[], None]], ready: Mapping[str, bool]
) -> tuple[dict[str, bool | None], list[str]]:
    """`CHECKS`의 차례로 보고 (이름 → true·false·null, 어긋난 까닭)을 돌려준다."""
    results: dict[str, bool | None] = {}
    reasons = []
    for name, needs in CHECKS.items():
        if not all({**ready, **results}[need] for need in needs):
            results[name] = None
            continue
        try:
            steps[name]()
            results[name] = True
        except Exception as error:  # 하나가 어떤 예외를 내도 나머지를 마저 본다
            results[name] = False
            reasons.append(f"장부 대조 {name}: {told(error)}")
    return results, reasons


def ledger_match(results: Mapping[str, bool | None]) -> bool | None:
    """모두 true면 true, 하나라도 false면 false, 그 밖(보지 못한 것이 있음)은 null."""
    if False in results.values():
        return False
    return None if None in results.values() else True


def check_ledger(
    run: Run,
    found: Records,
    world: World,
    predictions: Sequence[scoring.Prediction],
    scored_tiers: Sequence[str],
    carried: Mapping[str, Collection[str]] | None,
) -> tuple[dict[str, bool | None], list[str]]:
    """대조 일곱. `carried`는 칸 → 옮긴 문항이고, 기록을 읽지 못했으면 None이다."""
    rows = found.rows or ()

    def run_names() -> None:
        seen = [] if found.done is None else [(records.DONE_NAME, [found.done])]
        for name in (METRICS_NAME, scoring.PREDICTIONS_FILE):
            try:
                lines, _ = read_objects(run.path / name)
            except FileNotFoundError:  # 없는 파일에는 값이 없다. 없는 것은 done_files가 본다
                continue
            seen.append((name, lines))
        wrong = {f"{name}의 {key}" for name, lines in seen for key in other_names(run, lines)}
        if wrong:
            raise FormatError(f"run manifest와 다름: {', '.join(sorted(wrong))}")

    def done_files() -> None:
        check_done_files(run, found.done)

    def metrics() -> None:
        # 형식까지 다시 본다: 읽지 못한 까닭이 여기서 나온다
        data = (run.path / METRICS_NAME).read_bytes()
        ledger.check_metrics(ledger.parse_metrics(data), complete=True)

    def tiers() -> None:
        asked = [r["tier"] for r in rows if r["row_type"] == "segment" and r["segment"] == "task"]
        asked = list(dict.fromkeys(asked))
        if not asked == list(run.tiers) == list(scored_tiers):
            raise FormatError(
                f"과제 구간은 {asked}, run manifest는 {list(run.tiers)}, 채점은 {list(scored_tiers)}"
            )

    def asked_items() -> None:
        asked = ledger.asked_items(rows)
        for tier in run.tiers:
            unavailable = {
                prediction.item_id for prediction in predictions
                if prediction.tier == tier and prediction.response_kind == "unavailable"
            }  # fmt: skip
            due = set(world.item_ids(tier)) - set((carried or {}).get(tier, ())) - unavailable
            if wrong := sorted(due ^ asked[tier]):
                raise FormatError(f"{tier} 칸에서 물은 문항이 물어야 할 것과 다름: {wrong}")

    def totals() -> None:
        ledger.check_report(rows, parse_json((run.path / TOTALS_NAME).read_bytes()))

    def last_segment() -> None:
        last = {r["tier"]: r["segment"] for r in rows
                if r["row_type"] == "segment" and r["tier"] is not None}  # fmt: skip
        if wrong := [tier for tier, segment in last.items() if segment != "task"]:
            raise FormatError(f"과제 뒤에 다른 구간이 온 칸: {wrong}")

    steps = {
        "run_names": run_names, "done_files": done_files, "metrics": metrics, "tiers": tiers,
        "asked_items": asked_items, "totals": totals, "last_segment": last_segment,
    }  # fmt: skip
    ready = {
        "world": world.sha256 == run.data["world_sha256"],
        "carried": carried is not None,
    }
    return run_checks(steps, ready)


# --- 그 밖의 INVALID 사유 --------------------------------------------------------------------


def world_reasons(run: Run, world: World) -> list[str]:
    """run의 세계와 받은 세계 폴더가 다른 점. 세계 manifest는 세계 hash에 들지 않아 따로 견준다."""
    seal = world.manifest["seal"] or {}
    pairs = (
        ("세계 hash", run.data["world_sha256"], world.sha256),
        ("분할", run.data["split_id"], world.manifest["split"]),
        ("world_seed", run.execution["seeds"]["world_seed"], world.manifest["seed"]),
        ("봉인 hash", run.data["seal_manifest_sha256"], seal.get("manifest_sha256")),
    )
    reasons = [f"run manifest의 {name}이(가) 세계 폴더의 것과 다름"
               for name, own, given in pairs if own != given]  # fmt: skip
    if world.manifest["world_sha256"] != world.sha256:
        reasons.append("세계 manifest에 적힌 세계 hash가 다시 계산한 것과 다름")
    return reasons


def arm_template(run: Run) -> bool | None:
    """run의 arm 설정이 chat template을 쓴 것인가. 지금 코드가 낼 수 있는 설정이 아니면 None이다."""
    sealed = run.execution.get("arm_manifest_sha256")
    for chat_template in (False, True):
        if arm_manifest_sha256(arm_settings(run.arm, chat_template)) == sealed:
            return chat_template
    return None


def find_reasons(run: Run, found: Records) -> list[str]:
    """세계와 장부의 대조 말고 run 자신의 기록에서 나오는 INVALID 사유 전부."""
    reasons = list(found.faults)

    def seal() -> None:
        first = found.events[0] if found.events else {}
        if first.get("event") != "start" or first.get("manifest_sha256") != run.manifest_sha256:
            reasons.append("run manifest가 봉인한 것과 같은지 확인되지 않음")

    def readout() -> None:
        if run.sealed_mode is None:
            reasons.append("run manifest에 읽기 방식이 없음")

    def code() -> None:
        if run.manifest["code"]["dirty"]:
            reasons.append("커밋하지 않은 코드로 돈 run (KS-02)")

    def end() -> None:
        if found.done is not None and found.done["status"] != "OK":
            reasons.append(f"DONE이 {found.done['status']}: {found.done['reason']}")

    def budget() -> None:
        limits = run.execution.get("session_budget")
        try:
            verdict = check_budget(found.rows or (), limits)
        except ContractError:  # 끝난 run의 장부가 아니어도 이미 넘은 것은 넘은 것이다
            verdict = check_budget(found.rows or (), limits, complete=False)
        if verdict.status == EXCEEDED:
            items = ", ".join(f"{e.item} {e.value} > {e.limit}" for e in verdict.exceeded)
            reasons.append(f"예산 초과: {items}")

    def arm() -> None:
        if run.in_arm_group and arm_template(run) is None:
            reasons.append("arm manifest의 hash가 지금 코드가 그 arm에 내는 설정의 것이 아님")

    for name, step in {
        "봉인": seal, "읽기 방식": readout, "코드 상태": code, "DONE": end, "예산": budget, "arm": arm
    }.items():  # fmt: skip
        try:
            step()
        except Exception as error:  # 하나가 어떤 예외를 내도 나머지를 마저 본다
            reasons.append(f"{name}을(를) 확인하지 못함: {told(error)}")
    return reasons


# --- 세계 내용의 대조 ---------------------------------------------------------------------------


def first_difference(left: Sequence, right: Sequence) -> int | None:
    """처음 다른 자리(1부터). 한쪽이 짧으면 그 끝의 다음이다. 같으면 None."""
    for number, (one, other) in enumerate(zip(left, right), start=1):
        if one != other:
            return number
    return None if len(left) == len(right) else min(len(left), len(right)) + 1


def tier_difference(
    fed: Mapping[str, Sequence[str]], expected: Mapping[str, Sequence[str]]
) -> tuple[str, int] | None:
    """칸마다 넣은 조각의 root 목록이 그 칸의 새 조각의 것과 차례까지 같은가.

    둘 다 칸 → root 목록이다. 처음 다른 (칸, 그 칸 안의 순번)을 돌려주고, 모두 같으면 None이다.
    runtime은 세계의 차례를 모르므로 철회한 조각을 다음 칸에서 다시 넣는 것을 막지 않는다.
    """
    for tier in vocab.TIERS:
        place = first_difference(fed.get(tier, ()), expected.get(tier, ()))
        if place is not None:
            return tier, place
    return None


def compare_stream(run: Run, found: Records, world: World) -> dict | None:
    """넣은 조각이 세계의 stream과 같은가. 처음 다른 자리를 돌려주고 같으면 None이다."""
    if rebuilt := found.events_of("rebuild"):
        tier = rebuilt[0].get("tier")  # 기록에서 읽은 값이라 칸의 이름이 아닐 수 있다
        tier = tier if tier in tuple(vocab.TIERS) else None
        return {"kind": "rebuild", "tier": tier, "position": None}
    tier_of = {(r["clock_id"], r["segment_seq"]): r["tier"]
               for r in found.rows if r["row_type"] == "segment"}  # fmt: skip
    fed: dict[str, list[tuple]] = {}
    for row in found.rows:
        if (row["row_type"], row["segment"]) == ("state", "feed") and row["input_index"] is not None:
            tier = tier_of[row["clock_id"], row["segment_seq"]]
            fed.setdefault(tier, []).append((row["piece_id"], row["root_id"]))
    expected, start = {}, 0
    for tier in run.tiers:
        new = world.stream[start : world.count(tier)]
        expected[tier] = [(p.piece_id, root_id(p.piece_id, p.text)) for p in new]
        start = world.count(tier)

    place = first_difference(sum(fed.values(), []), sum(expected.values(), []))
    if place is not None:
        return {"kind": "piece", "tier": None, "position": place}

    def roots(cells: Mapping[str, list[tuple]]) -> dict[str, list[str]]:
        return {tier: [root for _, root in pieces] for tier, pieces in cells.items()}

    if (wrong := tier_difference(roots(fed), roots(expected))) is not None:
        return {"kind": "tier", "tier": wrong[0], "position": wrong[1]}
    return None


def _request_hashes(parts: Mapping) -> list[tuple[str, str | None]]:
    """요청 하나가 남기는 원시 줄마다의 (`prompt_sha256`, `continuation_sha256`)."""
    if "prompt" in parts:
        return [(sha256_hex(parts["prompt"].encode()), None)]
    return [
        (sha256_hex(parts[context].encode()), sha256_hex(text.encode()))
        for context in ("context", "prior_context")
        for text in parts["continuations"]
    ]


def compare_questions(
    run: Run,
    found: Records,
    world: World,
    predictions: Sequence[scoring.Prediction],
    chat_template: bool,
) -> dict | None:
    """(문항, 칸)마다 첫 요청의 글이 세계 파일에서 다시 만든 것과 같은가. 처음 다른 자리나 None.

    `predictions`는 runtime의 예측이다. 원시 줄은 call 행에 `call_index`로 대응하는 것만 본다: 학습이나
    Sleep의 줄에는 글의 hash가 없다.
    """
    lines, _ = read_objects(run.path / CALLS_NAME)
    by_index = {line.get("call_index"): line for line in lines}
    tier_of = {(r["clock_id"], r["segment_seq"]): r["tier"]
               for r in found.rows if r["row_type"] == "segment"}  # fmt: skip
    first: dict[tuple, list[tuple]] = {}
    for row in found.rows:
        if (
            row["row_type"] == "call"
            and row["segment"] == "task"
            and not row["probe"]
            and (row.get("ask_index"), row["retry_index"]) == (1, 0)
        ):
            key = row["item_or_piece_id"], tier_of[row["clock_id"], row["segment_seq"]]
            line = by_index.get(row["call_index"], {})
            sent = line.get("prompt_sha256"), line.get("continuation_sha256")
            first.setdefault(key, []).append(sent)
    failed = {(event.get("item_id"), event.get("tier")) for event in found.events_of("ask-failed")}

    for prediction in predictions:
        item_id, tier = prediction.item_id, prediction.tier
        place = {"item_id": item_id, "tier": tier}
        if (item_id, tier) in failed:  # 다시 물은 답이 예측이 됐다: 첫 요청의 글이 그 답의 글이 아니다
            return {"kind": "ask-failed", **place}
        if prediction.response_kind == "unavailable":  # 부르지 않아 견줄 줄이 없다
            continue
        parts = request_parts(
            run.arm, world.pieces(tier), world.question(item_id, run.sealed_mode),
            run.sealed_mode, chat_template=chat_template,
        )  # fmt: skip
        if first.get((item_id, tier)) != _request_hashes(parts):
            return {"kind": "request", **place}
    return None

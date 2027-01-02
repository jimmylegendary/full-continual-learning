"""run 폴더의 무결 검사: 장부의 대조 여덟, 그 밖의 INVALID 사유, 세계 내용의 대조 둘(docs/22 C4).

**대조 여덟.** `ledger_match`는 여덟이 모두 맞을 때만 true다.

| 이름 | 보는 것 |
|---|---|
| `run_names` | (a) run_id, 세계 hash, 렌더링이 run manifest, `DONE`, 장부, 예측 파일에서 같다(그 파일에 있는 값끼리) |
| `done_files` | (b) `DONE`의 목록과 지금의 파일이 같고, 필수 파일이 모두 그 목록에 있고, 목록 밖에는 뒤에 생기는 셋뿐이고, 모두 일반 파일이다 |
| `metrics` | (c) 장부가 끝난 run의 것이다(`check_metrics`) |
| `tiers` | (d) 과제 구간이 있는 칸, run manifest의 칸, 채점하는 칸이 같다 |
| `asked_items` | (e) 칸마다 물은 문항이 필수 문항에서 옮긴 것과 불가를 뺀 나머지와 같다 |
| `totals` | (f) `totals.json`이 장부에서 다시 센 값과 같다(`check_report`) |
| `last_segment` | (g) 칸마다 준비가 아닌 마지막 구간이 과제이고, 마지막으로 투입이나 Sleep 구간을 연 뒤에 질문이 있다. 복사본에 물은 것은 질문이 아니다 |
| `made_texts` | (h) 만든 글과 그 뿌리가 생성 출력과 투입 장부에 맞고, context의 각 항목이 기록 또는 세계의 조각을 가리킨다 |

한 대조가 기대는 것은 `CHECKS`에 있다. 기대는 것이 true가 아니면 그 대조는 보지 못한 것이고 null이다.
검사 하나가 예외를 내도 나머지를 마저 본다.

**세계 내용의 대조**(`compare_stream`, `compare_questions`)는 INVALID 사유가 아니고 근거 자격만 막는다.
runtime은 세계를 모르므로 harness가 세계와 다른 글을 넣거나 물은 것은 여기서만 드러난다.
입력 글을 다시 만들 수 없는 군의 질문 대조는 모델 입력에 정답이나 다른 정보가 새었는지, 되묻기 틀에
채운 이름과 값이 어디서 나왔는지 확인하지 않는다.

기록된 목록으로 context를 다시 만드는 대조는 원시 출력과 세계 조각이 적힌 순서대로 질문에 쓰였는지 본다.
만든 글에 쓴 지시나 정답 혼입은 확인할 수 없다. 아무 질문도 참조하지 않은 끝의 만든 글을 지우면
번호나 참조에서 빈자리가 생기지 않으므로 이 대조로는 찾을 수 없다. 원래 `DONE`의 파일 hash는 그 삭제를 잡는다.

사유의 글에는 파일의 경로와 거부한 값을 싣지 않는다.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import cached_property
from pathlib import Path
from types import SimpleNamespace

from fcl.bench.arms import ctx_compact as compact_arm, rag as rag_arm
from fcl.bench.arms import np0 as np0_arm
from fcl.bench.arms import np0_lifecycle as np0_lifecycle
from fcl.bench.arms import np0_recognition as np0_recognition
from fcl.bench.arms import np0_records as np0_records
from fcl.bench.arms.carry import CARRIED_FILE, request_parts
from fcl.bench.arms.manifest import MAX_NEW_TOKENS, arm_module, arm_settings
from fcl.contracts import files, ledger, scoring, vocab
from fcl.contracts.adapter import (
    GENERATED_TEXT_TRIMS, GeneratedText, Generation, Score, SourcePiece,
    arm_manifest_sha256, trim_generated_text,
)
from fcl.contracts.askback import render_askback
from fcl.contracts.budget import EXCEEDED, check_budget
from fcl.contracts.canon import (
    check_record, closed_object, compile_schema, json_bytes, parse_json, pattern, root_id, sha256_hex,
)
from fcl.contracts.diagnostic import (
    DIAGNOSTIC_ARMS, DIAGNOSTIC_NAME, DIAGNOSTIC_PART_REF, DiagnosticInput, DiagnosticPart,
)
from fcl.contracts.errors import (
    BAD_REQUEST, BUDGET_EXCEEDED, ERROR_CODES, INTERNAL, LEDGER_MISMATCH, ContractError, FormatError,
)
from fcl.contracts.files import ItemRecord, Piece, Question, question_request_sha256
from fcl.contracts.matching import extract_answer_line, is_hold, needs_retry, normalize
from fcl.contracts.prompt import ANSWER_CUE, render_retry
from fcl.runtime import manifest as records
from fcl.runtime.recorder import (
    CALLS_NAME, COMPACT_CHECKPOINT, COMPACT_RECORD, DERIVED_NAME, METRICS_NAME,
    MODEL_RECORDS_NAME,
    PUBLICATION_PATTERN, REASKS_NAME, TOTALS_NAME,
)

SCORE_META_FILE = "score_meta.json"
SCORE_COMPARISONS_FILE = "score_comparisons.sha256"
ARM_GROUP = "transformer"  # arm 설정과 요청을 채점기가 다시 만들 수 있는 군
_ITEM_ID = re.compile(vocab.ITEM_ID_PATTERN)
_SHA256 = re.compile(vocab.SHA256_PATTERN)
_PRIOR_SHA256 = sha256_hex(ANSWER_CUE.encode())

REQUIRED_OUTPUTS = (
    records.MANIFEST_NAME, records.EVENTS_NAME, METRICS_NAME, TOTALS_NAME,
    scoring.PREDICTIONS_FILE, REASKS_NAME, CALLS_NAME,
)  # fmt: skip
AFTER_DONE = (
    records.DONE_NAME, CARRIED_FILE, scoring.RESULT_FILE, SCORE_META_FILE, SCORE_COMPARISONS_FILE,
)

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
    "made_texts": (),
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
    def is_diagnostic(self) -> bool:
        return self.in_arm_group and self.arm in DIAGNOSTIC_ARMS

    @property
    def sealed_mode(self) -> str | None:
        return self.execution.get("readout_mode")

    @property
    def weights_origin(self) -> str | None:
        return self.manifest["model"].get("weights_origin")

    @cached_property
    def derived(self) -> _Derived:
        return _read_derived(self.path / DERIVED_NAME)


class QuestionComparisonUnavailable(Exception):
    """Question evidence cannot be rebuilt from the retained run and world records."""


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
    def by_root(self) -> dict[str, Piece]:
        return {root_id(piece.piece_id, piece.text): piece for piece in self.stream}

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


_POSITIVE = {"type": "integer", "minimum": 1}
_NONNEGATIVE = {"type": "integer", "minimum": 0}
_ROOT = pattern(vocab.SHA256_PATTERN)
_TIER = {"enum": list(vocab.TIERS)}
_PUBLICATION = pattern(PUBLICATION_PATTERN)
_MADE = compile_schema(closed_object({
    "kind": {"const": "made"}, "index": _POSITIVE, "tier": _TIER, "call_index": _POSITIVE,
    "trim": {"enum": list(GENERATED_TEXT_TRIMS)}, "root_ids": {"type": "array", "items": _ROOT},
    "text": {"type": "string"}, "text_sha256": _ROOT,
}, {"publication": _PUBLICATION}))
_CONTEXT = compile_schema(closed_object({
    "kind": {"const": "context"}, "item_id": pattern(vocab.ITEM_ID_PATTERN),
    "tier": _TIER, "ask_index": _POSITIVE,
    "parts": {"type": "array", "items": {"oneOf": [
        closed_object({"made": _POSITIVE}), closed_object({"piece": _ROOT}), DIAGNOSTIC_PART_REF,
    ]}},
}, {"question_request_sha256": _ROOT, "compact": {"const": True}, "row_stop": _NONNEGATIVE}))
_COMPACT_ATTEMPT = closed_object({
    "kind": {"enum": ["committed", "temporary"]},
    "spans": {"type": "array", "minItems": 1, "items": closed_object({
        "root_id": _ROOT, "start": _NONNEGATIVE, "end": _NONNEGATIVE,
    })},
    "chunk_tokens": {"type": "integer", "minimum": 0, "maximum": compact_arm.CHUNK_TOKENS},
    "revision": _POSITIVE,
    "previous": {"anyOf": [_PUBLICATION, {"type": "null"}]},
    "previous_revision": {"anyOf": [_POSITIVE, {"type": "null"}]},
    "retry_index": {"enum": [0, 1]},
    "prompt_sha256": _ROOT,
    "prompt_tokens": _POSITIVE,
    "outcome": {"enum": ["accepted", "over_limit", "blank", "input_limit", "budget", "interrupted"]},
}, {"raw_tokens": _NONNEGATIVE, "trimmed_tokens": _NONNEGATIVE, "publication": _PUBLICATION})
_COMPACT = compile_schema(closed_object({
    "kind": {"const": COMPACT_RECORD}, "version": {"enum": [1, 2]}, "tier": _TIER,
    "method": {"enum": ["feed_piece", "end_feed", "retract_source", "replace_source"]},
    "row_start": _NONNEGATIVE, "row_stop": _NONNEGATIVE,
    "source": closed_object({}, {"root_id": _ROOT, "replaces": _ROOT, "text": {"type": "string"}}),
    "error": {"enum": [None, *ERROR_CODES]},
    "attempts": {"type": "array", "items": _COMPACT_ATTEMPT},
}))
_COMPACT_CHECKPOINT = compile_schema(closed_object({
    "kind": {"const": COMPACT_CHECKPOINT}, "action": {"enum": ["save", "restore"]},
    "bundle_sha256": _ROOT,
}))


@dataclass(frozen=True)
class _Derived:
    made: Mapping[int, Mapping]
    contexts: Mapping[tuple[str, str, int], Sequence[Mapping]]
    requests: Mapping[tuple[str, str, int], str] = field(default_factory=dict)
    compact: tuple[Mapping, ...] = ()

    def parts_for(
        self, world: World, item_id: str, tier: str
    ) -> list[Piece | GeneratedText] | None:
        given = self.contexts.get((item_id, tier, 1))
        if given is None:
            return None
        parts = []
        for part in given:
            if "made" in part:
                row = self.made[part["made"]]
                parts.append(GeneratedText(row["text"], tuple(row["root_ids"])))
            elif (piece := world.by_root.get(part.get("piece"))) is not None:
                parts.append(piece)
            else:
                return None
        return parts

    def diagnostic_parts(
        self, diagnostic: DiagnosticInput, world: World, item_id: str, tier: str, mode: str,
        ask_index: int = 1,
    ) -> tuple[DiagnosticPart, ...]:
        key = item_id, tier, ask_index
        question = world.question(item_id, mode)
        if self.requests.get(key) != question_request_sha256(question, mode):
            raise FormatError("the diagnostic context is not bound to this question request")
        row = diagnostic.row(tier, item_id)
        if self.contexts.get(key) != [part.reference() for part in row.parts]:
            raise FormatError("the diagnostic context differs from the canonical selection")
        return row.parts


def _read_derived(path: Path) -> _Derived:
    made, contexts, requests = {}, {}, {}
    compact = []
    try:
        if not stat.S_ISDIR(path.parent.lstat().st_mode) or not stat.S_ISREG(path.lstat().st_mode):
            raise FormatError("the derived context is not a regular output file")
    except FileNotFoundError:
        return _Derived(made, contexts)
    lines, bad = read_objects(path)
    if bad:
        raise FormatError("the derived context has unreadable lines")
    for line in lines:
        if line.get("kind") == "made":
            check_record(line, _MADE, "made text")
            index = line["index"]
            if index != len(made) + 1:
                raise FormatError("made text indexes must count from 1 without gaps or repeats")
            made[index] = line
        elif line.get("kind") in (COMPACT_RECORD, COMPACT_CHECKPOINT):
            schema = _COMPACT if line["kind"] == COMPACT_RECORD else _COMPACT_CHECKPOINT
            check_record(line, schema, "summary record")
            compact.append(line)
        else:
            check_record(line, _CONTEXT, "question context")
            key = line["item_id"], line["tier"], line["ask_index"]
            if key in contexts:
                raise FormatError("a question has two context lists for one ask")
            if any("made" in part and part["made"] not in made for part in line["parts"]):
                raise FormatError("the context refers to an unrecorded made text")
            bound = "question_request_sha256" in line
            if line.get("compact"):
                if not bound or "row_stop" not in line or any("made" not in part for part in line["parts"]):
                    raise FormatError("a summary context needs its publication and question binding")
                compact.append(line)
            elif "row_stop" in line or any(("diagnostic" in part) != bound for part in line["parts"]):
                raise FormatError("the diagnostic parts and the question binding must come together")
            if bound:
                requests[key] = line["question_request_sha256"]
            contexts[key] = line["parts"]
    return _Derived(made, contexts, requests, tuple(compact))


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
class EndMark:
    """같은 DONE의 bytes에서 얻은 레코드와 hash. 읽힌 bytes는 형식이 틀려도 hash를 남긴다."""

    record: dict | None
    sha256: str | None
    fault: str | None

    def require_record(self) -> dict:
        if self.record is None:
            raise ContractError(LEDGER_MISMATCH, f"DONE cannot be read ({self.fault})")
        return self.record


def read_end_mark(run_dir: Path) -> EndMark:
    """일반 파일인 DONE을 한 번 열어 내용과 hash를 얻는다."""
    path = run_dir / records.DONE_NAME
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            raise records.ManifestError("DONE: not a regular file")
        data = path.read_bytes()
    except (OSError, ValueError) as error:
        return EndMark(None, None, told(error))
    digest = sha256_hex(data)
    try:
        done = json.loads(data)
        records.validate_done(done)
    except (ValueError, RecursionError) as error:
        return EndMark(None, digest, told(error))
    return EndMark(done, digest, None)


@dataclass(frozen=True)
class Records:
    """run 폴더의 기록 가운데 읽힌 것. 읽지 못한 것은 `faults`에 사유가 있다."""

    done: Mapping | None
    events: Sequence[Mapping]
    rows: Sequence[Mapping] | None  # 장부. 줄 하나라도 형식에 맞지 않으면 None
    faults: tuple[str, ...]
    done_sha256: str | None = None

    def events_of(self, name: str) -> list[Mapping]:
        return [event for event in self.events if event.get("event") == name]

    @property
    def contaminated(self) -> bool | None:
        """host가 붐비던 때가 있었는가(KS-10). 시간의 값을 믿을 수 없다는 표시다. 이벤트가 없으면 모른다."""
        return None if not self.events else any(event.get("contaminated") is True for event in self.events)


def read_records(run: Run, *, ended: bool) -> Records:
    """`ended`는 `DONE`이 있는 run인가다. 도는 중인 run의 쓰다 만 줄은 흠이 아니다."""
    faults: list[str] = []
    done, done_sha256, events, rows = None, None, [], None
    if ended:
        mark = read_end_mark(run.path)
        done, done_sha256 = mark.record, mark.sha256
        if mark.fault is not None:
            faults.append(f"DONE을 읽지 못함 ({mark.fault})")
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
    return Records(done, events, rows, tuple(faults), done_sha256=done_sha256)


# --- 장부의 대조 --------------------------------------------------------------------------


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
    required = set(REQUIRED_OUTPUTS)
    if diagnostic := run.execution.get("diagnostic_input"):
        required.add(DIAGNOSTIC_NAME)
        if done["outputs"].get(DIAGNOSTIC_NAME) != diagnostic["sha256"]:
            raise FormatError("DONE does not bind the sealed diagnostic input")
    wrong = {
        "없어진 파일": compared["missing"],
        "바뀐 파일": compared["mismatched"],
        "목록에 없는 파일": sorted(set(compared["unexpected"]) - set(AFTER_DONE)),
        "목록에 빠진 필수 파일": sorted(required - set(done["outputs"])),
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
    *,
    tokenizer: object | None = None,
) -> tuple[dict[str, bool | None], list[str]]:
    """`carried`는 칸 → 옮긴 문항이고, 기록을 읽지 못했으면 None이다."""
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
        first_calls = None
        if not _is_np0_run(run):
            first_calls = {
                key for key, _ in _first_task_calls(
                    list(_task_calls(rows)), found.events, _read_reasks(run),
                )
            }
        if is_bm25_arm(run.arm):
            events_by_tier = {
                tier: {
                    event.get("item_id") for event in found.events
                    if event.get("event") == "asked" and event.get("tier") == tier
                    and isinstance(event.get("item_id"), str)
                    and _ITEM_ID.fullmatch(event["item_id"])
                }
                for tier in run.tiers
            }
            segment_inputs = {
                tier: sum(
                    row["n_inputs"] for row in rows
                    if row["row_type"] == "segment" and row["segment"] == "task"
                    and row["tier"] == tier
                )
                for tier in run.tiers
            }
            wrong = [
                tier for tier in run.tiers if segment_inputs[tier] != len(events_by_tier[tier])
            ]
            if wrong:
                raise FormatError(f"BM25 question inputs differ from unique asked events in {wrong}")
        for tier in run.tiers:
            unavailable = {
                prediction.item_id for prediction in predictions
                if prediction.tier == tier and prediction.response_kind == "unavailable"
            }  # fmt: skip
            expected = set(world.item_ids(tier)) - set((carried or {}).get(tier, ()))
            due = expected - unavailable
            if _is_np0_run(run):
                wrong = (due - asked[tier]) | (asked[tier] - expected)
            else:
                called_first = {item for item, call_tier in first_calls if call_tier == tier}
                wrong = (due ^ called_first) | (asked[tier] - due - unavailable)
            if wrong := sorted(wrong):
                raise FormatError(f"{tier} 칸에서 물은 문항이 물어야 할 것과 다름: {wrong}")

    def totals() -> None:
        ledger.check_report(rows, parse_json((run.path / TOTALS_NAME).read_bytes()))

    def last_segment() -> None:
        last = {r["tier"]: r["segment"] for r in rows
                if r["row_type"] == "segment" and r["tier"] is not None}  # fmt: skip
        if wrong := [tier for tier, segment in last.items() if segment != "task"]:
            raise FormatError(f"과제 뒤에 다른 구간이 온 칸: {wrong}")
        # 과제 구간은 복사본에만 묻고 닫혔을 수도 있다. 물은 차례는 이벤트에만 있다
        asked: set[str] = set()
        for event in found.events:
            tier = event.get("tier")
            if not isinstance(tier, str):  # 손으로 고친 줄의 값은 key가 되지 못할 수 있다
                continue
            if event.get("event") == "asked":
                asked.add(tier)
            elif event.get("event") == "segment-open" and event.get("segment") in ("feed", "sleep"):
                asked.discard(tier)
        if wrong := [tier for tier in last if tier not in asked]:
            raise FormatError(f"마지막 투입이나 Sleep 뒤에 물은 것이 없는 칸: {wrong}")

    steps = {
        "run_names": run_names, "done_files": done_files, "metrics": metrics, "tiers": tiers,
        "asked_items": asked_items, "totals": totals, "last_segment": last_segment,
        "made_texts": lambda: _check_made_texts(run, found, world, tokenizer=tokenizer),
    }  # fmt: skip
    ready = {
        "world": world.sha256 == run.data["world_sha256"],
        "carried": carried is not None,
    }
    return run_checks(steps, ready)


def _check_made_texts(
    run: Run, found: Records, world: World, *, tokenizer: object | None = None,
) -> None:
    if _is_np0_run(run):
        _check_np0_integrity(run, found, world, tokenizer=tokenizer)
        return
    derived = run.derived
    compact = is_compact_arm(run.arm)
    if compact:
        compact_activity(run, found, world)
    elif derived.compact or any("publication" in entry for entry in derived.made.values()):
        raise FormatError("summary records require the compact arm")
    if not (derived.made or derived.contexts):
        return
    if derived.requests and not (run.is_diagnostic or compact):
        raise FormatError("diagnostic context references require a diagnostic arm")
    known = world.by_root
    used = {root for made in derived.made.values() for root in made["root_ids"]}
    used.update(
        part["piece"] for parts in derived.contexts.values() for part in parts if "piece" in part
    )
    if unknown := used - known.keys():
        replacements = sum(
            event.get("reason") == "source_replace" for event in found.events_of("rebuild")
        )
        fed = {row["root_id"] for row in found.rows or () if row["row_type"] == "state"}
        if unknown & fed or len(unknown) > replacements:
            raise FormatError("a made text or context refers to a piece outside the world")
    if derived.made:
        _check_generations(run.path / CALLS_NAME, found.rows or (), derived.made, known)


def _is_np0_run(run: Run) -> bool:
    return run.in_arm_group and run.arm == np0_arm.NAME


def _positive_exact(value: object) -> bool:
    return type(value) is int and value > 0


def _nonnegative_exact(value: object) -> bool:
    return type(value) is int and value >= 0


def _finite_number(value: object) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _np0_object(value: object, required: Collection[str], what: str) -> Mapping:
    if not isinstance(value, Mapping) or set(value) != set(required):
        raise FormatError(f"np0 {what} must have its defined fields")
    return value


def _np0_ask_failed(events: Sequence[Mapping], event_index: int) -> bool:
    """Whether an `asked` event is immediately followed by its matching failure event."""
    if type(event_index) is not int or not 0 <= event_index < len(events) - 1:
        return False
    asked, failure = events[event_index], events[event_index + 1]
    return (
        asked.get("event") == "asked"
        and failure.get("event") == "ask-failed"
        and failure.get("item_id") == asked.get("item_id")
        and failure.get("tier") == asked.get("tier")
    )


def _np0_validate_raw_call(
    raw: Mapping, row: Mapping, *, completed: bool = False, max_new_tokens: int | None = None,
    output_size: int | None = None,
    check_probability_mass: bool = False,
) -> None:
    """Validate one np0 raw backend record and bind its counts to its meter row."""
    kind = row.get("call_kind")
    common = {
        "call_index", "call_kind", "item_or_piece_id", "prompt_sha256", "input_sha256", "tokens_in",
    }
    if kind == "loglik":
        raw = _np0_object(
            raw, common | {"continuation_sha256", "ll_sum", "n_tokens"}, "loglik raw call",
        )
    elif kind == "generate":
        raw = _np0_object(
            raw, common | {"text", "token_ids", "top_logprobs", "retry_index"}, "generate raw call",
        )
    else:
        raise FormatError("np0 raw call has an unsupported backend kind")

    call_index = row.get("call_index")
    owner = row.get("item_or_piece_id")
    if (
        not _positive_exact(call_index)
        or type(raw["call_index"]) is not int or raw["call_index"] != call_index
        or raw["call_kind"] != kind
        or raw["item_or_piece_id"] != owner
        or (owner is not None and not isinstance(owner, str))
        or any(not isinstance(raw[name], str) or not _SHA256.fullmatch(raw[name])
               for name in ("prompt_sha256", "input_sha256"))
        or not _nonnegative_exact(raw["tokens_in"])
        or not _nonnegative_exact(row.get("tokens_in_logical"))
        or raw["tokens_in"] != row["tokens_in_logical"]
        or not _nonnegative_exact(row.get("tokens_out"))
    ):
        raise FormatError("np0 raw call fields differ from their metric row")

    if kind == "loglik":
        total = raw["ll_sum"]
        if (
            not isinstance(raw["continuation_sha256"], str)
            or not _SHA256.fullmatch(raw["continuation_sha256"])
            or (total is not None and not _finite_number(total))
            or not _nonnegative_exact(raw["n_tokens"])
            or raw["n_tokens"] != row["tokens_out"]
            or row.get("retry_index") != 0
            or not _positive_exact(row.get("n_forward"))
            or row["n_forward"] != 1
            or (completed and not _finite_number(total))
        ):
            raise FormatError("np0 loglik raw fields differ from their metric row")
        return

    token_ids, top_logprobs = raw["token_ids"], raw["top_logprobs"]
    top_count = min(5, output_size) if output_size is not None else None
    if (
        not isinstance(raw["text"], str)
        or not isinstance(token_ids, list)
        or any(not _nonnegative_exact(token) for token in token_ids)
        or (output_size is not None and any(token >= output_size for token in token_ids))
        or not isinstance(top_logprobs, list)
        or len(top_logprobs) != len(token_ids)
        or any(
            not isinstance(top, list) or not 1 <= len(top) <= 5
            or any(
                not isinstance(pair, list) or len(pair) != 2
                or not _nonnegative_exact(pair[0])
                or (output_size is not None and pair[0] >= output_size)
                or (pair[1] is not None and not _finite_number(pair[1]))
                for pair in top
            )
            for top in top_logprobs
        )
        or not _nonnegative_exact(raw["retry_index"])
        or raw["retry_index"] != row.get("retry_index")
        or len(token_ids) != row["tokens_out"]
        or any(token != top[0][0] for token, top in zip(token_ids, top_logprobs, strict=True))
        or (not token_ids and raw["text"])
        or (max_new_tokens is not None and (
            not _positive_exact(max_new_tokens) or len(token_ids) > max_new_tokens
            or not _positive_exact(row.get("n_forward")) or row["n_forward"] > max_new_tokens
        ))
        or (top_count is not None and any(len(top) != top_count for top in top_logprobs))
        or (completed and (
            not token_ids or not _positive_exact(row.get("n_forward"))
            or row["n_forward"] != len(token_ids)
        ))
        or (not completed and (
            not _positive_exact(row.get("n_forward"))
            or row["n_forward"] - len(token_ids) not in (0, 1)
        ))
    ):
        raise FormatError("np0 generate raw fields differ from their metric row")

    for top in top_logprobs:
        # The backend serializes non-finite scores before raising INTERNAL.
        finite_positions = [index for index, pair in enumerate(top) if pair[1] is not None]
        finite_positions_contiguous = (
            not finite_positions
            or finite_positions[-1] - finite_positions[0] + 1 == len(finite_positions)
        )
        finite = [top[index] for index in finite_positions]
        if (
            (completed and len(finite) != len(top))
            or len({pair[0] for pair in top}) != len(top)
            or any(pair[1] > 0.0 for pair in finite)
            or (check_probability_mass and not finite_positions_contiguous)
            or (check_probability_mass and finite_positions and finite_positions[0] != 0)
            or any(
                prior[1] < current[1]
                or (prior[1] == current[1] and prior[0] > current[0])
                for prior, current in zip(finite, finite[1:])
            )
        ):
            raise FormatError("np0 generate raw fields differ from their metric row")
        if check_probability_mass and len(finite) < len(top):
            finite_ids = {pair[0] for pair in finite}
            expected_null_ids = [
                token_id for token_id in range(len(top)) if token_id not in finite_ids
            ][:len(top) - len(finite)]
            if [pair[0] for pair in top[len(finite):]] != expected_null_ids:
                raise FormatError("np0 generate raw fields differ from their metric row")
        if check_probability_mass and finite:
            mass = math.fsum(math.exp(pair[1]) for pair in finite)
            upper = None
            if output_size is not None:
                upper = mass + (output_size - len(finite)) * math.exp(finite[-1][1])
            # With normalized scores, trailing nulls must be -inf and carry zero mass.
            if (
                mass > 1.0 + 1e-4
                or (upper is not None and upper < 1.0 - 1e-4)
                or (len(finite) < len(top) and mass < 1.0 - 1e-4)
            ):
                raise FormatError("np0 generate raw fields differ from their metric row")


def _np0_key(value: object, what: str) -> Mapping:
    key = _np0_object(value, ("schema_id", "version"), what)
    if not isinstance(key["schema_id"], str) or not _SHA256.fullmatch(key["schema_id"]):
        raise FormatError(f"np0 {what} has an invalid schema id")
    if not _positive_exact(key["version"]):
        raise FormatError(f"np0 {what} has an invalid version")
    return key


def _np0_roots(value: object, what: str, *, unique: bool = False) -> list[str]:
    if not isinstance(value, list) or any(
        not isinstance(root, str) or not _SHA256.fullmatch(root) for root in value
    ):
        raise FormatError(f"np0 {what} has invalid roots")
    if unique and len(set(value)) != len(value):
        raise FormatError(f"np0 {what} repeats a root")
    return value


def _validate_np0_step(step: object) -> Mapping:
    fields = (
        "root_id", "candidates", "scores", "selected_head", "action", "controller",
        "reason", "result_version", "source_root_ids", "abstraction",
    )
    row = _np0_object(step, fields, "step")
    if not isinstance(row["root_id"], str) or not _SHA256.fullmatch(row["root_id"]):
        raise FormatError("np0 step has an invalid root")
    if row["selected_head"] is not None:
        _np0_key(row["selected_head"], "selected head")
    if row["result_version"] is not None:
        _np0_key(row["result_version"], "result version")
    if row["action"] not in ("hold", "create", "read", "update", "branch"):
        raise FormatError("np0 step has an invalid action")
    if row["controller"] not in ("hold", "learn", "fast", "deep"):
        raise FormatError("np0 step has an invalid controller")
    reasons = {
        "empty_terms", "recognition_window", "ambiguous", "no_candidate", "below_low",
        "read_fit", "conditions_match", "conditions_split", "abstraction_window",
        "abstraction_blank",
    }
    if row["reason"] not in reasons:
        raise FormatError("np0 step has an invalid reason")
    roots = _np0_roots(row["source_root_ids"], "source roots", unique=True)
    candidates = row["candidates"]
    if not isinstance(candidates, list):
        raise FormatError("np0 candidates must be an array")
    for candidate in candidates:
        entry = _np0_object(candidate, ("schema_key", "overlap", "member_count"), "candidate")
        _np0_key(entry["schema_key"], "candidate key")
        if not _finite_number(entry["overlap"]) or not 0 < entry["overlap"] <= 1:
            raise FormatError("np0 candidate has an invalid overlap")
        if not _positive_exact(entry["member_count"]):
            raise FormatError("np0 candidate has an invalid member count")
    scores = row["scores"]
    if not isinstance(scores, list):
        raise FormatError("np0 scores must be an array")
    for score in scores:
        entry = _np0_object(score, (
            "call_ordinal", "prompt_sha256", "continuation_sha256", "ll_sum", "n_tokens", "adjusted",
        ), "score")
        if not _positive_exact(entry["call_ordinal"]):
            raise FormatError("np0 score has an invalid call ordinal")
        if any(not isinstance(entry[name], str) or not _SHA256.fullmatch(entry[name]) for name in (
            "prompt_sha256", "continuation_sha256",
        )):
            raise FormatError("np0 score has an invalid digest")
        if not _finite_number(entry["ll_sum"]) or not _finite_number(entry["adjusted"]):
            raise FormatError("np0 score has an invalid number")
        if not _positive_exact(entry["n_tokens"]):
            raise FormatError("np0 score has an invalid token count")
    abstraction = row["abstraction"]
    if not isinstance(abstraction, Mapping):
        raise FormatError("np0 abstraction must be an object")
    status = abstraction.get("status")
    if status == "not_needed":
        _np0_object(abstraction, ("status", "planned_action"), "abstraction")
        if abstraction["planned_action"] is not None:
            raise FormatError("np0 abstraction has an invalid planned action")
    elif status == "window":
        _np0_object(abstraction, ("status", "planned_action"), "abstraction")
        if abstraction["planned_action"] not in ("create", "update", "branch"):
            raise FormatError("np0 abstraction has an invalid planned action")
    elif status in ("blank", "accepted"):
        base = {"status", "planned_action", "call_ordinal", "prompt_sha256"}
        extra = {"trim", "text_sha256"} if status == "accepted" else set()
        _np0_object(abstraction, base | extra, "abstraction")
        if abstraction["planned_action"] not in ("create", "update", "branch"):
            raise FormatError("np0 abstraction has an invalid planned action")
        if not _positive_exact(abstraction["call_ordinal"]):
            raise FormatError("np0 abstraction has an invalid call ordinal")
        if not isinstance(abstraction["prompt_sha256"], str) or not _SHA256.fullmatch(
            abstraction["prompt_sha256"]
        ):
            raise FormatError("np0 abstraction has an invalid prompt digest")
        if status == "accepted" and (
            abstraction["trim"] not in GENERATED_TEXT_TRIMS
            or not isinstance(abstraction["text_sha256"], str)
            or not _SHA256.fullmatch(abstraction["text_sha256"])
        ):
            raise FormatError("np0 accepted abstraction has invalid generation fields")
    else:
        raise FormatError("np0 abstraction has an invalid status")
    return row


def _validate_np0_decision(value: object) -> Mapping:
    if not isinstance(value, Mapping):
        raise FormatError("np0 decision must be an object")
    op = value.get("op")
    common = {"kind", "schema_version", "op", "state_before", "state_after", "call_count"}
    op_fields = {
        "feed_piece": {"root_id", "steps"},
        "retract_source": {"old_root_id", "new_root_id", "remaining_root_ids", "steps", "replay_policy"},
        "replace_source": {"old_root_id", "new_root_id", "remaining_root_ids", "steps", "replay_policy"},
        "ask": {
            "item_id", "mode", "question_request_sha256", "selected_versions", "observed_root_ids",
            "generated_refs", "coverage", "route", "reason",
        },
    }
    if op not in op_fields:
        raise FormatError("np0 decision has an invalid operation")
    row = _np0_object(value, common | op_fields[op], "decision")
    if row["kind"] != "np0_decision" or row["schema_version"] != np0_recognition.DECISION_SCHEMA_VERSION:
        raise FormatError("np0 decision has an unsupported kind or schema version")
    if any(not isinstance(row[name], str) or not _SHA256.fullmatch(row[name]) for name in (
        "state_before", "state_after",
    )):
        raise FormatError("np0 decision has an invalid state digest")
    if not _nonnegative_exact(row["call_count"]):
        raise FormatError("np0 decision has an invalid call count")
    if op == "feed_piece":
        if not isinstance(row["root_id"], str) or not _SHA256.fullmatch(row["root_id"]):
            raise FormatError("np0 feed decision has an invalid root")
    elif op in ("retract_source", "replace_source"):
        if any(not isinstance(row[name], str) or not _SHA256.fullmatch(row[name]) for name in ("old_root_id",)):
            raise FormatError("np0 replay decision has an invalid old root")
        if op == "replace_source":
            if not isinstance(row["new_root_id"], str) or not _SHA256.fullmatch(row["new_root_id"]):
                raise FormatError("np0 replacement decision has an invalid new root")
        elif row["new_root_id"] is not None:
            raise FormatError("np0 retract decision has a replacement root")
        if row["replay_policy"] != np0_lifecycle.REPLAY_POLICY:
            raise FormatError("np0 replay policy does not match the sealed policy")
        _np0_roots(row["remaining_root_ids"], "remaining roots", unique=True)
    else:
        if not isinstance(row["item_id"], str) or not _ITEM_ID.fullmatch(row["item_id"]):
            raise FormatError("np0 ask decision has an invalid item")
        if row["mode"] not in np0_arm.SUPPORTED_MODES:
            raise FormatError("np0 ask decision has an invalid mode")
        if not isinstance(row["question_request_sha256"], str) or not _SHA256.fullmatch(
            row["question_request_sha256"]
        ):
            raise FormatError("np0 ask decision has an invalid request digest")
        selected = row["selected_versions"]
        if not isinstance(selected, list):
            raise FormatError("np0 selected versions must be an array")
        for key in selected:
            _np0_key(key, "selected version")
        _np0_roots(row["observed_root_ids"], "observed roots", unique=True)
        refs = row["generated_refs"]
        if not isinstance(refs, list):
            raise FormatError("np0 generated references must be an array")
        for ref in refs:
            entry = _np0_object(ref, ("text_sha256", "root_ids"), "generated reference")
            if not isinstance(entry["text_sha256"], str) or not _SHA256.fullmatch(entry["text_sha256"]):
                raise FormatError("np0 generated reference has an invalid digest")
            _np0_roots(entry["root_ids"], "generated reference roots", unique=True)
        if not _finite_number(row["coverage"]) or not 0 <= row["coverage"] <= 1:
            raise FormatError("np0 ask decision has an invalid coverage")
        route_reason = {
            "answer": "coverage_met", "hold_clean": "no_verified_name",
            "hold_askback": "verified_name", "unavailable": "answer_window",
        }
        if row["route"] not in route_reason or route_reason[row["route"]] != row["reason"]:
            raise FormatError("np0 ask decision has an invalid route")
    if op == "feed_piece":
        steps = row["steps"]
        if not isinstance(steps, list) or len(steps) != 1:
            raise FormatError("np0 feed decision must contain one step")
    elif op in ("retract_source", "replace_source"):
        steps = row["steps"]
        if not isinstance(steps, list):
            raise FormatError("np0 replay steps must be an array")
        if [step.get("root_id") if isinstance(step, Mapping) else None for step in steps] != row[
            "remaining_root_ids"
        ]:
            raise FormatError("np0 replay steps do not match remaining roots")
    else:
        steps = None
    if steps is not None:
        expected_ordinal = 1
        for step in steps:
            entry = _validate_np0_step(step)
            for score in entry["scores"]:
                if score["call_ordinal"] != expected_ordinal:
                    raise FormatError("np0 score call ordinals are not contiguous")
                expected_ordinal += 1
            abstraction = entry["abstraction"]
            if abstraction["status"] in ("blank", "accepted"):
                if abstraction["call_ordinal"] != expected_ordinal:
                    raise FormatError("np0 generation call ordinal is not contiguous")
                expected_ordinal += 1
        if expected_ordinal - 1 != row["call_count"]:
            raise FormatError("np0 decision call count does not match its step ordinals")
    return row


@dataclass(frozen=True)
class _Np0Operation:
    record: Mapping
    calls: tuple[Mapping, ...]
    raws: tuple[Mapping, ...]
    tier: str | None = None
    ask_index: int | None = None
    event: Mapping | None = None
    state_row: Mapping | None = None
    event_index: int | None = None


def _read_np0_jsonl(path: Path, what: str) -> tuple[list[Mapping], int]:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise FormatError(f"np0 {what} is not a regular file")
    data = path.read_bytes()
    if data and not data.endswith(b"\n"):
        raise FormatError(f"np0 {what} does not end with LF")
    if not data:
        return [], 0
    found, bad = [], 0
    for line in data[:-1].split(b"\n"):
        if not line:
            bad += 1
            continue
        try:
            record = parse_json(line)
        except FormatError:
            record = None
        if isinstance(record, Mapping):
            found.append(record)
        else:
            bad += 1
    return found, bad


def _np0_decision_records(run: Run, found: Records) -> list[Mapping]:
    if found.rows is None:
        raise FormatError("np0 verification requires a readable run ledger")
    rows = found.rows
    feed_states = [
        row for row in rows if row["row_type"] == "state" and row["input_index"] is not None
    ]
    required = bool(feed_states or found.events_of("rebuild"))
    for index, event in enumerate(found.events):
        if event.get("event") == "asked" and not _np0_ask_failed(found.events, index):
            required = True
    path = run.path / MODEL_RECORDS_NAME
    try:
        lines, bad = _read_np0_jsonl(path, "decision records")
    except FileNotFoundError:
        if required:
            raise FormatError("np0 completed operations have no decision records") from None
        return []
    except OSError as error:
        raise FormatError(f"np0 decision records cannot be read ({told(error)})") from None
    if bad:
        raise FormatError("np0 decision records contain unreadable lines")
    decisions = []
    for line in lines:
        decisions.append(_validate_np0_decision(line))
    if required and not decisions:
        raise FormatError("np0 completed operations have no decision records")
    if not required and path.exists() and not decisions:
        raise FormatError("np0 decision file is empty without a completed operation")
    return decisions


def _np0_segment_intervals(
    found: Records,
) -> list[tuple[tuple[str, int], Mapping, int, int, Mapping, Mapping]]:
    """Pair each feed/task metrics row with its ordered, non-overlapping event interval."""
    if found.rows is None:
        raise FormatError("np0 event segment requires a readable run ledger")
    rows = [
        row for row in found.rows
        if row["row_type"] == "segment" and row["segment"] in ("feed", "task")
    ]
    opens = [
        (index, event) for index, event in enumerate(found.events)
        if event.get("event") == "segment-open" and event.get("segment") in ("feed", "task")
    ]
    closes = [
        (index, event) for index, event in enumerate(found.events)
        if event.get("event") == "segment-close" and event.get("segment") in ("feed", "task")
    ]
    if len(rows) != len(opens) or len(rows) != len(closes):
        raise FormatError("np0 feed and task boundaries do not match metric segments")
    intervals = []
    previous_close = -1
    for row, (open_index, opened), (close_index, closed) in zip(rows, opens, closes, strict=True):
        if open_index <= previous_close or open_index >= close_index:
            raise FormatError("np0 segment event intervals are overlapping or out of order")
        if (
            row["segment"] != opened.get("segment") or row["tier"] != opened.get("tier")
            or row["segment"] != closed.get("segment") or row["tier"] != closed.get("tier")
            or closed.get("count") != row["n_inputs"]
            or not isinstance(opened.get("state_digest"), str)
            or not isinstance(closed.get("state_digest"), str)
        ):
            raise FormatError("np0 segment event does not match its metrics boundary")
        if row["segment"] == "feed" and not _nonnegative_exact(closed.get("state_bytes")):
            raise FormatError("np0 feed close has no state size")
        key = row["clock_id"], row["segment_seq"]
        intervals.append((key, row, open_index, close_index, opened, closed))
        previous_close = close_index
    return intervals


def _np0_event_segment_map(
    found: Records,
    intervals: Sequence[tuple[tuple[str, int], Mapping, int, int, Mapping, Mapping]],
) -> dict[int, tuple[tuple[str, int], str, str | None]]:
    """Map each event inside a feed/task interval to its unique metrics segment key."""
    result = {}
    for key, row, open_index, close_index, _, _ in intervals:
        for event_index in range(open_index + 1, close_index):
            if event_index in result:
                raise FormatError("np0 event is inside overlapping metrics segments")
            result[event_index] = key, row["segment"], row["tier"]
    return result


def _np0_event_segment_key(
    event_segments: Mapping[int, tuple[tuple[str, int], str, str | None]],
    event_index: int,
    segment: str,
    tier: str,
) -> tuple[str, int]:
    """Return the exact metrics key for an event inside the requested segment and tier."""
    binding = event_segments.get(event_index)
    if binding is None or binding[1:] != (segment, tier):
        raise FormatError("np0 operation event is not inside one matching metrics segment")
    return binding[0]


def _np0_required_feed_close_samples(
    events: Sequence[Mapping], closes_with_input_after_restore: Collection[int],
) -> set[int]:
    """Find feed closes whose later events establish a successful end_feed."""
    required: set[int] = set()
    # Checkpoints can preserve a known unended feed or carry a feed close
    # that must have had a sample if a restored task later proves it ended.
    saves: dict[str, tuple[bool, int | None]] = {}
    feed_unended = True
    feed_open = False
    last_close = None
    restored_close = None
    reusable_bundle = None
    restored_feed_state = None
    saves_after_close = 0
    save_count = 0
    seen_snapshots: set[str] = set()
    for index, event in enumerate(events):
        name, segment = event.get("event"), event.get("segment")
        snapshot = event.get("snapshot")
        if name == "segment-close" and segment == "feed":
            last_close = index
            saves_after_close = 0
            feed_open = False
            close_state = (
                event.get("state_digest"), event.get("state_bytes"), event.get("tier"),
            )
            unchanged_restored_feed = (
                restored_feed_state is not None and event.get("count") == 0
                and close_state == restored_feed_state
            )
            if not unchanged_restored_feed:
                restored_feed_state = None
            # Shutdown can omit a sample while keeping the feed-ended flag of
            # a restored bundle. Only a known unended feed proves otherwise.
            restored_close = index if feed_unended or index in closes_with_input_after_restore else None
            feed_unended = False
            if event.get("count") != 0:
                reusable_bundle = None
        elif name == "segment-open":
            saves_after_close = 0
            feed_open = segment == "feed"
            if segment not in ("feed", "task"):
                continue
            if last_close is not None:
                required.add(last_close)
            if segment == "task" and restored_close is not None:
                required.add(restored_close)
            # A newly opened feed takes any saved flag at its restore event.
            feed_unended = segment == "feed"
            last_close = restored_close = None
            restored_feed_state = None
        elif name == "rebuild":
            feed_unended = True
            reusable_bundle = None
            restored_feed_state = None
        elif name in ("asked", "group-failed", "slept", "stored"):
            # These can advance model records or make the checkpoint cursor stale.
            reusable_bundle = None
            restored_feed_state = None
        elif name == "save":
            bundle = event.get("bundle_sha256")
            if isinstance(bundle, str):
                auto_match = (
                    re.fullmatch(r"auto-([1-9][0-9]*)", snapshot)
                    if isinstance(snapshot, str) else None
                )
                auto_suffix = auto_match.group(1) if auto_match is not None else None
                seen_snapshot = isinstance(snapshot, str) and snapshot in seen_snapshots
                if last_close is not None:
                    saves_after_close += 1
                    # Shutdown reuses an unchanged in-feed checkpoint or writes one under an unused auto name.
                    if (
                        auto_suffix is None
                        or (
                            len(auto_suffix) <= len(str(save_count))
                            and int(auto_suffix) <= save_count
                        )
                        or seen_snapshot or saves_after_close >= 2
                        or (reusable_bundle is not None and restored_feed_state is not None)
                    ):
                        required.add(last_close)
                saves[bundle] = feed_unended, restored_close
                reusable_bundle = bundle
                restored_feed_state = (
                    event.get("state_digest"), event.get("state_bytes"), event.get("tier"),
                ) if feed_open else None
                save_count += 1
        elif name == "restore":
            bundle = event.get("bundle_sha256")
            same_reusable = isinstance(bundle, str) and bundle == reusable_bundle
            feed_unended, saved_close = (
                saves.get(bundle, (False, None)) if isinstance(bundle, str) else (False, None)
            )
            restored_close = saved_close if segment == "prep" else None
            reusable_bundle = bundle if same_reusable else None
            restored_feed_state = (
                event.get("state_digest"), event.get("state_bytes"), event.get("tier"),
            ) if segment == "feed" and same_reusable else None
        elif name in ("suspend", "resume"):
            bundle = event.get("bundle_sha256")
            if name == "resume" and isinstance(bundle, str):
                reusable_bundle = bundle
            feed_unended = True
            feed_open = False
            saves_after_close = 0
            last_close = restored_close = None
            restored_feed_state = None
        elif name == "end" and event.get("status") == "OK" and last_close is not None:
            required.add(last_close)
        if name in ("save", "restore", "suspend", "resume") and isinstance(snapshot, str):
            seen_snapshots.add(snapshot)
    return required


def _np0_boundary_state_rows(
    found: Records,
    event_segments: Mapping[int, tuple[tuple[str, int], str, str | None]],
    segment_intervals: Sequence[tuple[tuple[str, int], Mapping, int, int, Mapping, Mapping]],
) -> dict[int, tuple[int, Mapping]]:
    """Account for every unnumbered state row and bind the marked boundaries."""
    if found.rows is None:
        raise FormatError("np0 state boundaries require a readable run ledger")
    segment_positions = {
        (row["clock_id"], row["segment_seq"]): position
        for position, row in enumerate(found.rows) if row["row_type"] == "segment"
    }
    feed_rows: dict[tuple[str, int], list[tuple[int, Mapping]]] = {}
    last_input: dict[tuple[str, int], int] = {}
    prep_rows = []
    for position, row in enumerate(found.rows):
        if row["row_type"] != "state":
            continue
        key = row["clock_id"], row["segment_seq"]
        if row["input_index"] is not None:
            last_input[key] = position
            continue
        if row["root_id"] is not None or row["piece_id"] is not None:
            raise FormatError("np0 unnumbered state row names an input")
        if row["segment"] == "prep":
            if segment_positions.get(key) != position + 1:
                raise FormatError("np0 prep state row must immediately precede its segment close")
            prep_rows.append((position, row))
        elif row["segment"] == "feed":
            feed_rows.setdefault(key, []).append((position, row))
        else:
            raise FormatError("np0 state row is outside prep or feed")

    events_by_key: dict[tuple[str, int], list[tuple[int, Mapping]]] = {}
    prep_events = []
    for event_index, event in enumerate(found.events):
        name = event.get("event")
        if name not in ("restore", "rebuild"):
            continue
        segment = event.get("segment")
        if segment == "feed":
            key = _np0_event_segment_key(event_segments, event_index, "feed", event.get("tier"))
            events_by_key.setdefault(key, []).append((event_index, event))
        elif name == "restore" and segment == "prep":
            prep_events.append((event_index, event))
        else:
            raise FormatError("np0 restore or rebuild is outside a feed or prep segment")

    sampled_closes: set[int] = set()
    closes_with_input_after_restore: set[int] = set()
    bound: dict[int, tuple[int, Mapping]] = {}
    for key, segment, _, close_index, _, closed in segment_intervals:
        if segment["segment"] != "feed":
            continue
        state_rows = feed_rows.pop(key, [])
        boundary_events = events_by_key.get(key, [])
        # A successful end_feed in an open segment samples state just before
        # closing it. Closing an unfinished feed on shutdown omits that sample.
        if len(state_rows) == len(boundary_events) + 1:
            position, row = state_rows[-1]
            if position != segment_positions[key] - 1 or row["state_bytes"] != closed["state_bytes"]:
                raise FormatError("np0 final feed state row does not match its segment close")
            sampled_closes.add(close_index)
            state_rows = state_rows[:-1]
        if len(state_rows) != len(boundary_events):
            raise FormatError("np0 feed state rows do not match restore and rebuild events")
        last_restore = None
        for (event_index, event), (position, row) in zip(boundary_events, state_rows, strict=True):
            if event.get("state_bytes") != row["state_bytes"]:
                raise FormatError("np0 restore or rebuild state bytes differ from their state row")
            bound[event_index] = position, row
            if event["event"] == "restore":
                last_restore = position
        if last_restore is not None and last_input.get(key, -1) > last_restore:
            closes_with_input_after_restore.add(close_index)
    if feed_rows:
        raise FormatError("np0 feed state row has no closed feed segment")
    required_closes = _np0_required_feed_close_samples(found.events, closes_with_input_after_restore)
    if required_closes - sampled_closes:
        raise FormatError("np0 end_feed has no final feed state row")

    # A fresh run samples empty state once. Resume samples the restored state
    # when restore closes prep; it does not add a second empty-state row.
    if len(prep_rows) != len(prep_events) + 1:
        raise FormatError("np0 prep restores do not have ordered state rows")
    bound[0] = prep_rows[0]
    for (event_index, event), (position, row) in zip(
        prep_events, prep_rows[1:], strict=True,
    ):
        if row["state_bytes"] != event.get("state_bytes"):
            raise FormatError("np0 prep restore state bytes differ from the next prep state row")
        bound[event_index] = position, row
    return bound


def _np0_check_state_row(row: Mapping, state: np0_records.Np0State, what: str) -> None:
    expected = np0_records.state_size(state).to_record()
    if any(row.get(name) != value for name, value in expected.items()):
        raise FormatError(f"np0 {what} state row differs from reconstructed state size")


def _np0_check_feed_close_sizes(
    found: Records,
    segment_intervals: Sequence[tuple[tuple[str, int], Mapping, int, int, Mapping, Mapping]],
    states_by_digest: Mapping[str, Sequence[np0_records.Np0State]],
) -> None:
    """Check each known feed close and its final state row against a reconstructed state size."""
    if found.rows is None:
        raise FormatError("np0 feed close size requires a readable run ledger")
    for key, segment_row, _, _, _, closed in segment_intervals:
        if segment_row["segment"] != "feed":
            continue
        digest, state_bytes = closed.get("state_digest"), closed.get("state_bytes")
        candidates = states_by_digest.get(digest, ()) if isinstance(digest, str) else ()
        if not candidates:
            continue
        sized = [
            candidate for candidate in candidates
            if np0_records.state_size(candidate).state_bytes == state_bytes
        ]
        if not sized:
            raise FormatError("np0 feed close state bytes differ from every reconstructed candidate")
        state_rows = [
            row for row in found.rows
            if row["row_type"] == "state"
            and (row["clock_id"], row["segment_seq"]) == key
        ]
        if state_rows:
            final_row = state_rows[-1]
            if not any(
                all(final_row.get(name) == value for name, value in np0_records.state_size(candidate).to_record().items())
                for candidate in sized
            ):
                raise FormatError("np0 final feed state row differs from its reconstructed close state")


def _np0_task_attempts(
    found: Records,
    event_segments: Mapping[int, tuple[tuple[str, int], str, str | None]],
    segments: Mapping[tuple[str, int], str],
) -> list[dict]:
    """Bind every task call bucket to its exact `asked` attempt, including failed attempts."""
    if found.rows is None:
        raise FormatError("np0 task attempts require a readable run ledger")
    counts: Counter[tuple[str, str]] = Counter()
    attempts: list[dict] = []
    by_key: dict[tuple[tuple[str, int], str, int], dict] = {}
    by_segment: dict[tuple[str, int], list[dict]] = {}
    for event_index, event in enumerate(found.events):
        if event.get("event") != "asked":
            continue
        item, tier = event.get("item_id"), event.get("tier")
        if not isinstance(item, str) or not isinstance(tier, str):
            raise FormatError("np0 asked event has an invalid item or tier")
        segment_key = _np0_event_segment_key(event_segments, event_index, "task", tier)
        counts[item, tier] += 1
        attempt = {
            "item_id": item,
            "tier": tier,
            "ask_index": counts[item, tier],
            "event_index": event_index,
            "segment_key": segment_key,
            "event": event,
            "failed": _np0_ask_failed(found.events, event_index),
            "calls": [],
        }
        key = segment_key, item, attempt["ask_index"]
        if key in by_key:
            raise FormatError("np0 asked attempt key is duplicated")
        by_key[key] = attempt
        by_segment.setdefault(segment_key, []).append(attempt)
        attempts.append(attempt)

    for row in found.rows:
        if row["row_type"] != "call" or row["segment"] != "task":
            continue
        item, ask_index = row["item_or_piece_id"], row.get("ask_index")
        segment_key = row["clock_id"], row["segment_seq"]
        if not isinstance(item, str) or not _positive_exact(ask_index):
            raise FormatError("np0 task call has no exact question attempt key")
        tier = segments.get(segment_key)
        if not isinstance(tier, str):
            raise FormatError("np0 task call has no matching metrics segment")
        attempt = by_key.get((segment_key, item, ask_index))
        if attempt is None or attempt["tier"] != tier:
            raise FormatError("np0 task call has no matching asked attempt")
        attempt["calls"].append(row)

    task_call_rows = [
        row for row in found.rows if row["row_type"] == "call" and row["segment"] == "task"
    ]
    flattened = [row for attempt in attempts for row in attempt["calls"]]
    if [id(row) for row in flattened] != [id(row) for row in task_call_rows]:
        raise FormatError("np0 task calls do not preserve asked attempt order")

    for event_index, event in enumerate(found.events):
        if event.get("event") != "budget-exceeded":
            continue
        binding = event_segments.get(event_index)
        if binding is None or binding[1] != "task":
            continue
        candidates = by_segment.get(binding[0], [])
        if not candidates:
            continue
        after = [attempt for attempt in candidates if attempt["event_index"] > event_index]
        if len(after) > 1:
            raise FormatError("np0 task budget event is followed by multiple asked attempts")
        (after[0] if after else candidates[-1])["failed"] = True

    for attempt in attempts:
        calls = attempt["calls"]
        retries = [row.get("retry_index") for row in calls]
        if calls and (
            len(calls) > 2
            or any(row["call_kind"] != "generate" for row in calls)
            or retries not in ([0], [0, 1])
        ):
            raise FormatError("np0 answer call range is invalid")
    return attempts


def _np0_match_ask_decisions(
    decisions: Sequence[Mapping], attempts: Sequence[Mapping],
    decision_bounds: Mapping[int, tuple[int, int]],
    raw_by_call: Mapping[int, Mapping],
) -> dict[int, Mapping]:
    """Use ordered reachability to bind decisions to successful and optional failed attempts."""
    states: dict[int, tuple[int, object]] = {0: (0, None)}

    def keep(
        target: dict[int, tuple[int, object]], position: int, score: int, path: object,
    ) -> None:
        prior = target.get(position)
        if prior is None or score > prior[0]:
            target[position] = score, path

    def strict_complete(attempt: Mapping) -> bool:
        if not attempt["calls"]:
            return True
        try:
            for row in attempt["calls"]:
                _np0_validate_raw_call(
                    raw_by_call[row["call_index"]], row, completed=True,
                    max_new_tokens=np0_arm.ANSWER_RESERVE_TOKENS,
                )
        except (FormatError, KeyError):
            return False
        return True

    strict_completable = [strict_complete(attempt) for attempt in attempts]

    for attempt_index, attempt in enumerate(attempts):
        next_states: dict[int, tuple[int, object]] = {}
        for decision_index, (score, path) in states.items():
            if attempt["failed"]:
                keep(next_states, decision_index, score, path)
            if decision_index >= len(decisions):
                continue
            decision = decisions[decision_index]
            event = attempt["event"]
            digest = event.get("state_digest")
            lower, upper = decision_bounds[id(decision)]
            compatible = (
                decision["item_id"] == attempt["item_id"]
                and decision["call_count"] == len(attempt["calls"])
                and lower < attempt["interval_index"] < upper
                and (not isinstance(digest, str) or (
                    decision["state_before"] == digest and decision["state_after"] == digest
                ))
            )
            if not compatible:
                continue
            if attempt["failed"] and not strict_completable[attempt_index]:
                continue
            extra = int(
                attempt["failed"]
                and isinstance(event.get("request_sha256"), str)
                and event["request_sha256"] == decision["question_request_sha256"]
            )
            keep(
                next_states,
                decision_index + 1,
                score + extra,
                (decision_index, attempt_index, path),
            )
        states = next_states
        if not states:
            raise FormatError("np0 ask decisions do not match their ordered asked attempts")

    final = states.get(len(decisions))
    if final is None:
        if any(not attempt["failed"] for attempt in attempts):
            raise FormatError("np0 asked event has no completed decision")
        raise FormatError("np0 ask decision has no matching asked event")
    mapping: dict[int, Mapping] = {}
    node = final[1]
    while node is not None:
        decision_index, attempt_index, node = node
        mapping[id(decisions[decision_index])] = attempts[attempt_index]
    return mapping


def _np0_operations(
    run: Run,
    found: Records,
    *,
    segment_intervals: Sequence[tuple[tuple[str, int], Mapping, int, int, Mapping, Mapping]] | None = None,
    event_segments: Mapping[int, tuple[tuple[str, int], str, str | None]] | None = None,
    boundary_state_rows: Mapping[int, tuple[int, Mapping]] | None = None,
    tokenizer: object | None = None,
) -> tuple[list[_Np0Operation], dict[int, Mapping]]:
    """Bind each completed np0 decision to its non-probe metric and raw call range."""
    if found.rows is None:
        raise FormatError("np0 verification requires a readable run ledger")
    if segment_intervals is None:
        segment_intervals = _np0_segment_intervals(found)
    if event_segments is None:
        event_segments = _np0_event_segment_map(found, segment_intervals)
    if boundary_state_rows is None:
        boundary_state_rows = _np0_boundary_state_rows(found, event_segments, segment_intervals)
    rows = found.rows
    decisions = _np0_decision_records(run, found)
    try:
        raw_lines, bad_raw = _read_np0_jsonl(run.path / CALLS_NAME, "raw calls")
    except FileNotFoundError:
        raw_lines, bad_raw = [], 0
    except OSError as error:
        raise FormatError(f"np0 raw calls cannot be read ({told(error)})") from None
    raw_by_call, unpaired, wrong_count = _pair_raw_calls(raw_lines, rows)
    if bad_raw or unpaired or wrong_count:
        raise FormatError("np0 raw calls do not match the metrics call rows")
    if arm_template(run) is False and any(
        raw.get("prompt_sha256") != raw.get("input_sha256") for raw in raw_by_call.values()
    ):
        raise FormatError("np0 plain prompt and model input hashes differ")
    metrics_by_call = {
        row["call_index"]: row for row in rows
        if row["row_type"] == "call"
    }
    if set(raw_by_call) != set(metrics_by_call):
        raise FormatError("np0 raw calls do not match the metrics call rows")
    if any(row["row_type"] == "call" and row["probe"] for row in rows):
        raise FormatError("np0 probe calls are unsupported")
    if found.events_of("probed"):
        raise FormatError("np0 probe calls are unsupported")
    segments = {
        (row["clock_id"], row["segment_seq"]): row["tier"]
        for row in rows if row["row_type"] == "segment"
    }
    row_positions = {id(row): index for index, row in enumerate(rows)}
    prior_state_positions = {}
    prior_state_position = -1
    for position, row in enumerate(rows):
        if row["row_type"] == "state":
            prior_state_positions[position] = prior_state_position
            prior_state_position = position
    call_rows = [row for row in rows if row["row_type"] == "call"]
    if any(row["segment"] not in ("feed", "task") for row in call_rows):
        raise FormatError("np0 call is outside a feed or task segment")
    feed_calls = [row for row in call_rows if row["segment"] == "feed"]
    task_attempts = _np0_task_attempts(found, event_segments, segments)
    ask_decisions = [decision for decision in decisions if decision["op"] == "ask"]
    interval_index_by_key = {
        entry[0]: index for index, entry in enumerate(segment_intervals)
    }
    for attempt in task_attempts:
        interval_index = interval_index_by_key.get(attempt["segment_key"])
        if interval_index is None:
            raise FormatError("np0 asked attempt has no metrics segment interval")
        attempt["interval_index"] = interval_index
    feed_decisions = [decision for decision in decisions if decision["op"] == "feed_piece"]
    feed_states_for_order = [
        row for row in rows if row["row_type"] == "state" and row["input_index"] is not None
    ]
    if len(feed_decisions) != len(feed_states_for_order):
        raise FormatError("np0 feed decisions do not match input state rows")
    replay_decisions_for_order = [
        decision for decision in decisions if decision["op"] in ("retract_source", "replace_source")
    ]
    rebuild_indices_for_order = [
        index for index, event in enumerate(found.events) if event.get("event") == "rebuild"
    ]
    if len(replay_decisions_for_order) != len(rebuild_indices_for_order):
        raise FormatError("np0 replay decisions do not match rebuild events")
    anchor_decisions = []
    decision_positions = {id(decision): index for index, decision in enumerate(decisions)}
    for decision, state_row in zip(feed_decisions, feed_states_for_order, strict=True):
        key = state_row["clock_id"], state_row["segment_seq"]
        interval_index = interval_index_by_key.get(key)
        if interval_index is None:
            raise FormatError("np0 feed input has no metrics segment interval")
        anchor_decisions.append((decision_positions[id(decision)], interval_index))
    for decision, event_index in zip(replay_decisions_for_order, rebuild_indices_for_order, strict=True):
        event = found.events[event_index]
        key = _np0_event_segment_key(event_segments, event_index, "feed", event.get("tier"))
        interval_index = interval_index_by_key.get(key)
        if interval_index is None:
            raise FormatError("np0 replay has no metrics segment interval")
        anchor_decisions.append((decision_positions[id(decision)], interval_index))
    decision_bounds = {}
    for decision in ask_decisions:
        position = decision_positions[id(decision)]
        prior = [index for anchor, index in anchor_decisions if anchor < position]
        following = [index for anchor, index in anchor_decisions if anchor > position]
        decision_bounds[id(decision)] = (
            max(prior, default=-1), min(following, default=len(segment_intervals)),
        )
    attempt_by_decision = _np0_match_ask_decisions(
        ask_decisions, task_attempts, decision_bounds, raw_by_call,
    )
    operations: list[_Np0Operation] = []
    feed_cursor = 0
    partial_call_indices: set[int] = set()
    for decision in decisions:
        count = decision["call_count"]
        op = decision["op"]
        if op == "ask":
            attempt = attempt_by_decision.get(id(decision))
            if attempt is None:
                raise FormatError("np0 ask decision has no matching asked event")
            calls = tuple(attempt["calls"])
        else:
            if feed_cursor + count > len(feed_calls):
                raise FormatError("np0 decision call ranges exceed the metrics calls")
            calls = tuple(feed_calls[feed_cursor:feed_cursor + count])
            feed_cursor += count
        raws = tuple(raw_by_call[row["call_index"]] for row in calls)
        expected_segment = "task" if op == "ask" else "feed"
        for row in calls:
            if row["segment"] != expected_segment:
                raise FormatError("np0 decision call range crosses a segment boundary")
        if op == "ask":
            if any(
                row["item_or_piece_id"] != decision["item_id"]
                or row.get("ask_index") != attempt["ask_index"]
                or (row["clock_id"], row["segment_seq"]) != attempt["segment_key"]
                for row in calls
            ):
                raise FormatError("np0 ask call range names another item")
        elif op == "feed_piece":
            pass
        elif any(row["item_or_piece_id"] is not None for row in calls):
            raise FormatError("np0 replay call range must not name an input piece")
        operations.append(_Np0Operation(
            decision, calls, raws,
            tier=attempt["tier"] if op == "ask" else None,
            ask_index=attempt["ask_index"] if op == "ask" else None,
            event=attempt["event"] if op == "ask" else None,
            event_index=attempt["event_index"] if op == "ask" else None,
        ))

    mapped_attempts = set(id(attempt) for attempt in attempt_by_decision.values())
    for attempt in task_attempts:
        if not attempt["calls"]:
            continue
        if id(attempt) not in mapped_attempts:
            if not attempt["failed"]:
                raise FormatError("np0 asked event has no completed decision")
            partial_call_indices.add(attempt["calls"][-1]["call_index"])

    if feed_cursor != len(feed_calls):
        tail = feed_calls[feed_cursor:]
        if not tail:
            raise FormatError("np0 has a malformed unconsumed call range")
        segment_keys = {(row["clock_id"], row["segment_seq"]) for row in tail}
        if len(segment_keys) != 1:
            raise FormatError("np0 unconsumed calls cross an operation boundary")
        tail_key = next(iter(segment_keys))
        tier = segments.get(tail_key)
        owner = tail[0]["item_or_piece_id"]
        matched_failure = all(
            (row["clock_id"], row["segment_seq"]) == tail_key
            and row["item_or_piece_id"] == owner
            for row in tail
        ) and isinstance(tier, str)
        matching_group_failure = any(
            event.get("event") == "group-failed"
            and event.get("tier") == tier
            and event_segments.get(event_index) == (tail_key, "feed", tier)
            and isinstance(event.get("reason"), str)
            and (
                (isinstance(owner, str) and "feed_piece" in event["reason"])
                or (owner is None and any(
                    name in event["reason"] for name in ("retract_source", "replace_source")
                ))
            )
            for event_index, event in enumerate(found.events)
        )
        matching_budget = any(
            event.get("event") == "budget-exceeded"
            and event_segments.get(event_index) == (tail_key, "feed", tier)
            for event_index, event in enumerate(found.events)
        )
        matched_failure = matched_failure and (matching_group_failure or matching_budget)
        if not matched_failure:
            raise FormatError("np0 has non-probe calls outside a matching failed operation")
        partial_call_indices.add(tail[-1]["call_index"])

    # The production loader seals all four files. Lightweight backends can
    # report fewer candidates and use unnormalized ranking scores.
    model_files = run.manifest["model"]["files"]
    loader_files = {"config.json", "model.safetensors", "tokenizer.json", "tokenizer_config.json"}
    production_model = loader_files <= model_files.keys()
    model_vocab_size = getattr(tokenizer, "model_vocab_size", None) if production_model else None
    output_size = model_vocab_size if _positive_exact(model_vocab_size) else None
    for call_index, raw in raw_by_call.items():
        row = metrics_by_call[call_index]
        completed = call_index not in partial_call_indices
        limit = (
            np0_arm.ANSWER_RESERVE_TOKENS if row["segment"] == "task"
            else np0_lifecycle.ABSTRACTION_MAX_NEW_TOKENS
        ) if row["call_kind"] == "generate" else None
        _np0_validate_raw_call(
            raw, row, completed=completed, max_new_tokens=limit,
            output_size=output_size, check_probability_mass=production_model,
        )
        if tokenizer is not None and limit is not None:
            _np0_check_generation_text(
                run, raw, tokenizer, completed=completed, max_new_tokens=limit,
            )

    feed_ops = [op for op in operations if op.record["op"] == "feed_piece"]
    feed_states = [
        row for row in rows if row["row_type"] == "state" and row["input_index"] is not None
    ]
    if len(feed_ops) != len(feed_states):
        raise FormatError("np0 feed decisions do not match input state rows")
    by_record: dict[int, _Np0Operation] = {}
    for operation, state_row in zip(feed_ops, feed_states, strict=True):
        if operation.record["root_id"] != state_row["root_id"]:
            raise FormatError("np0 feed decision root does not match its input state row")
        tier = segments.get((state_row["clock_id"], state_row["segment_seq"]))
        state_position = row_positions[id(state_row)]
        lower = prior_state_positions[state_position]
        if any(
            row["item_or_piece_id"] != state_row["piece_id"]
            or (row["clock_id"], row["segment_seq"])
            != (state_row["clock_id"], state_row["segment_seq"])
            or not lower < row_positions[id(row)] < state_position
            for row in operation.calls
        ):
            raise FormatError("np0 feed decision calls do not match their input boundary")
        by_record[id(operation.record)] = replace(operation, tier=tier, state_row=state_row)

    replay_ops = [
        op for op in operations if op.record["op"] in ("retract_source", "replace_source")
    ]
    rebuild_events = found.events_of("rebuild")
    if len(replay_ops) != len(rebuild_events):
        raise FormatError("np0 replay decisions do not match rebuild events")
    rebuild_indices = [
        index for index, event in enumerate(found.events) if event.get("event") == "rebuild"
    ]
    for operation, event, event_index in zip(replay_ops, rebuild_events, rebuild_indices, strict=True):
        record = operation.record
        expected_reason = "source_retract" if record["op"] == "retract_source" else "source_replace"
        if (
            event.get("reason") != expected_reason
            or event.get("root_id") != record["old_root_id"]
            or event.get("count") != len(record["remaining_root_ids"])
            or event.get("state_digest") != record["state_after"]
            or record["old_root_id"] in record["remaining_root_ids"]
            or (record["op"] == "replace_source" and record["new_root_id"] not in record["remaining_root_ids"])
        ):
            raise FormatError("np0 replay decision does not match its rebuild event")
        event_segment_key = _np0_event_segment_key(event_segments, event_index, "feed", event.get("tier"))
        state_position, state_row = boundary_state_rows[event_index]
        lower = prior_state_positions[state_position]
        if any(
            (row["clock_id"], row["segment_seq"]) != event_segment_key
            or not (lower < row_positions[id(row)] < state_position)
            for row in operation.calls
        ):
            raise FormatError("np0 replay calls cross a state boundary before their rebuild row")
        by_record[id(record)] = replace(
            operation, tier=event.get("tier"), event=event, event_index=event_index, state_row=state_row,
        )

    ask_ops = [op for op in operations if op.record["op"] == "ask"]
    for operation in ask_ops:
        record = operation.record
        attempt = attempt_by_decision.get(id(record))
        event_index, event = operation.event_index, operation.event
        ask_index, tier = operation.ask_index, operation.tier
        if attempt is None or event is None or event_index is None or ask_index is None or tier is None:
            raise FormatError("np0 ask decision has no matching asked event")
        if not attempt["failed"] and not isinstance(event.get("state_digest"), str):
            raise FormatError("a completed np0 ask has no state digest")
        if event.get("state_digest") is not None and (
            record["state_before"] != event["state_digest"]
            or record["state_after"] != event["state_digest"]
        ):
            raise FormatError("np0 ask state digest does not match its asked event")
        for row in operation.calls:
            call_tier = segments.get((row["clock_id"], row["segment_seq"]))
            if call_tier != tier or row.get("ask_index") != ask_index:
                raise FormatError("np0 ask call range does not match its asked event")
        event_segment_key = _np0_event_segment_key(event_segments, event_index, "task", tier)
        if not all(
            (row["clock_id"], row["segment_seq"]) == event_segment_key
            for row in operation.calls
        ):
            raise FormatError("np0 ask calls do not match their asked event segment")
        by_record[id(record)] = replace(
            operation, tier=tier, ask_index=ask_index, event=event, event_index=event_index,
        )

    interval_by_key = {entry[0]: entry for entry in segment_intervals}
    operation_anchors = []
    for operation in operations:
        bound = by_record.get(id(operation.record), operation)
        if bound.record["op"] in ("feed_piece", "retract_source", "replace_source"):
            if bound.state_row is None:
                raise FormatError("np0 feed decision has no resulting state row")
            key = bound.state_row["clock_id"], bound.state_row["segment_seq"]
            local = row_positions[id(bound.state_row)]
        else:
            if bound.event_index is None:
                raise FormatError("np0 ask decision has no matching asked event")
            key = _np0_event_segment_key(
                event_segments, bound.event_index, "task", bound.tier,
            )
            local = bound.event_index
        interval = interval_by_key.get(key)
        if interval is None:
            raise FormatError("np0 operation has no metrics segment interval")
        operation_anchors.append((interval_by_key[key][2], local))
    if operation_anchors != sorted(operation_anchors):
        raise FormatError("np0 decisions do not preserve operation order")

    return [by_record.get(id(operation.record), operation) for operation in operations], raw_by_call


def np0_activity(run: Run, found: Records, tiers: Sequence[str]) -> dict | None:
    """Aggregate the already verified np0 decisions and calls for the report."""
    if not _is_np0_run(run):
        return None
    operations, _ = _np0_operations(run, found)
    selected = tuple(tiers)
    result = {
        tier: {
            "actions": dict.fromkeys(("hold", "create", "read", "update", "branch"), 0),
            "routes": dict.fromkeys(("answer", "hold_clean", "hold_askback", "unavailable"), 0),
            "reasks": 0,
        }
        for tier in selected
    }
    successful_asks: Counter[tuple[str, str]] = Counter()
    for operation in operations:
        record, tier = operation.record, operation.tier
        if tier not in result:
            continue
        if record["op"] in ("feed_piece", "retract_source", "replace_source"):
            for step in record["steps"]:
                result[tier]["actions"][step["action"]] += 1
        elif record["op"] == "ask" and operation.event_index is not None:
            if _np0_ask_failed(found.events, operation.event_index):
                continue
            key = record["item_id"], tier
            successful_asks[key] += 1
            if successful_asks[key] == 1:
                result[tier]["routes"][record["route"]] += 1
            else:
                result[tier]["reasks"] += 1
    return {"by_tier": result, "replay_policy": np0_lifecycle.REPLAY_POLICY}


@dataclass(frozen=True)
class _Np0Verified:
    operations: tuple[_Np0Operation, ...]
    raw_by_call: Mapping[int, Mapping]
    ask_states: Mapping[tuple[str, str, int], np0_records.Np0State | None]
    derived_lines: tuple[Mapping, ...]
    ask_attempts: tuple[Mapping, ...]
    states_by_digest: Mapping[str, np0_records.Np0State]
    task_open_digests: Mapping[tuple[str, int], str]


def _np0_tokenizer(run: Run, tokenizer: object | None) -> tuple[bool | None, Callable[[str], int], Callable[[str], Sequence]]:
    if tokenizer is None:
        return None, lambda text: 0, lambda text: ()
    model = run.manifest["model"]
    template_sha = model.get("chat_template_sha256")
    chat_template = arm_template(run)
    if (
        chat_template is None
        or getattr(tokenizer, "sha256", None) != model.get("tokenizer_sha256")
        or getattr(tokenizer, "chat_template_sha256", object()) != template_sha
    ):
        raise FormatError("np0 tokenizer does not match the sealed prompt settings")

    def count_prompt(prompt: str) -> int:
        try:
            method = getattr(tokenizer, "count_prompt")
            count = method(prompt, chat_template=chat_template)
        except (AttributeError, FormatError, TypeError, ValueError, RuntimeError) as error:
            raise FormatError(f"np0 prompt token count is unavailable ({type(error).__name__})") from None
        if not _nonnegative_exact(count):
            raise FormatError("np0 prompt token count is not an exact integer")
        return count

    def encode_plain(text: str) -> Sequence:
        try:
            method = getattr(tokenizer, "encode")
            tokens = method(text, template=False)
        except (AttributeError, FormatError, TypeError, ValueError, RuntimeError) as error:
            raise FormatError(f"np0 continuation tokenization is unavailable ({type(error).__name__})") from None
        if isinstance(tokens, (str, bytes, bytearray)) or not isinstance(tokens, Sequence):
            raise FormatError("np0 continuation tokenizer returned invalid ids")
        return tokens

    return chat_template, count_prompt, encode_plain


def _np0_rendered_input_sha256(
    tokenizer: object, prompt: str, chat_template: bool,
) -> str | None:
    render = getattr(tokenizer, "render_prompt", None)
    if not callable(render):
        return None if chat_template else sha256_hex(prompt.encode("utf-8"))
    try:
        rendered = render(prompt)
    except (AttributeError, FormatError, TypeError, ValueError, RuntimeError) as error:
        raise FormatError(f"np0 rendered prompt is unavailable ({type(error).__name__})") from None
    if not isinstance(rendered, str):
        raise FormatError("np0 rendered prompt is not a string")
    return sha256_hex(rendered.encode("utf-8"))


def _np0_check_generation_text(
    run: Run, raw: Mapping, tokenizer: object, *, completed: bool, max_new_tokens: int,
) -> None:
    """Rebuild runtime text from recorded IDs, including the sealed stop-token rule."""
    decode = getattr(tokenizer, "decode", None)
    if not callable(decode):
        return
    token_ids = raw.get("token_ids")
    if not isinstance(token_ids, list) or not isinstance(raw.get("text"), str):
        raise FormatError("np0 generated text has no decoded token sequence")
    decode_settings = run.execution.get("decode", {})
    if not isinstance(decode_settings, Mapping):
        raise FormatError("np0 decode settings are malformed")
    eos_ids = decode_settings.get("stop_token_ids", ())
    if not isinstance(eos_ids, (list, tuple)) or any(not _nonnegative_exact(token) for token in eos_ids):
        raise FormatError("np0 stop token ids are malformed")
    eos = set(eos_ids)
    stop_rule = decode_settings.get("stop_rule", "newline-after-text")
    if stop_rule != "newline-after-text":
        raise FormatError("np0 stop rule is unsupported")
    for index, token in enumerate(token_ids[:-1]):
        if token in eos:
            raise FormatError("np0 generation contains tokens after its EOS stop")
        try:
            prefix = decode(token_ids[:index + 1])
        except (FormatError, OverflowError, TypeError, ValueError, RuntimeError) as error:
            raise FormatError(f"np0 generated text cannot be decoded ({type(error).__name__})") from None
        if not isinstance(prefix, str) or "\n" in prefix.lstrip():
            raise FormatError("np0 generation contains tokens after its newline stop")

    eos_stopped = bool(token_ids and token_ids[-1] in eos)
    text_ids = token_ids[:-1] if eos_stopped else token_ids
    try:
        decoded = decode(text_ids)
    except (FormatError, OverflowError, TypeError, ValueError, RuntimeError) as error:
        raise FormatError(f"np0 generated text cannot be decoded ({type(error).__name__})") from None
    if not isinstance(decoded, str):
        raise FormatError("np0 generated text decoder returned a non-string")
    decoded, newline, _ = decoded.lstrip().partition("\n")
    if raw["text"] != decoded:
        raise FormatError("np0 generated text differs from its decoded token ids")
    if completed and len(token_ids) < max_new_tokens and not (eos_stopped or newline):
        raise FormatError("np0 generation ended before its token limit without a stop")


def _np0_source_map(world: World) -> dict[str, SourcePiece]:
    return {
        root_id(piece.piece_id, piece.text): SourcePiece.from_payload({
            "kind": world.rendering, "text": piece.text, "session": piece.session,
            "seq": piece.seq, "piece_id": piece.piece_id,
        })
        for piece in world.stream
    }


def _np0_call_pair(
    operation: _Np0Operation, cursor: int, kind: str, raw_by_call: Mapping[int, Mapping],
) -> tuple[Mapping, Mapping]:
    if cursor >= len(operation.calls):
        raise FormatError("np0 step is missing a metric call")
    row = operation.calls[cursor]
    raw = raw_by_call[row["call_index"]]
    if (
        row["call_kind"] != kind or raw.get("call_kind") != kind
        or row["probe"] is not False or row["retry_index"] != 0
    ):
        raise FormatError("np0 lifecycle call kind or flags do not match the decision")
    return row, raw


def _np0_check_step_raw(
    operation: _Np0Operation, step: Mapping, cursor: int, raw_by_call: Mapping[int, Mapping],
    *, piece_id: str | None, generation_index: int,
) -> tuple[int, int, list[tuple[int, Mapping]]]:
    """Check the recorded step's call ordinal and raw/metrics links without rebuilding its prompt."""
    made = []
    for score in step["scores"]:
        row, raw = _np0_call_pair(operation, cursor, "loglik", raw_by_call)
        if (
            raw.get("prompt_sha256") != score["prompt_sha256"]
            or raw.get("continuation_sha256") != score["continuation_sha256"]
            or type(raw.get("n_tokens")) is not int or raw["n_tokens"] != score["n_tokens"]
            or type(raw.get("ll_sum")) not in (int, float) or raw["ll_sum"] != score["ll_sum"]
            or row["tokens_out"] != score["n_tokens"]
            or row["item_or_piece_id"] != piece_id
        ):
            raise FormatError("np0 score does not match its raw and metrics call")
        cursor += 1
    abstraction = step["abstraction"]
    if abstraction["status"] in ("blank", "accepted"):
        row, raw = _np0_call_pair(operation, cursor, "generate", raw_by_call)
        text = raw.get("text")
        if (
            raw.get("prompt_sha256") != abstraction["prompt_sha256"]
            or not isinstance(text, str) or row["item_or_piece_id"] != piece_id
            or row["tokens_out"] > np0_lifecycle.ABSTRACTION_MAX_NEW_TOKENS
        ):
            raise FormatError("np0 abstraction does not match its raw and metrics call")
        trimmed = trim_generated_text(text, abstraction.get("trim", "strip"))
        if abstraction["status"] == "accepted":
            if not trimmed or sha256_hex(trimmed.encode("utf-8")) != abstraction["text_sha256"]:
                raise FormatError("np0 accepted abstraction differs from its raw generation")
            made.append((row["call_index"], {
                "text": trimmed, "text_sha256": abstraction["text_sha256"],
                "root_ids": list(step["source_root_ids"]), "trim": abstraction["trim"],
                "tier": operation.tier,
            }))
        elif trimmed:
            raise FormatError("np0 blank abstraction has nonblank generated text")
        cursor += 1
        generation_index += 1
    return cursor, generation_index, made


class _RecordedNp0Backend:
    """Feed validated raw calls to the production lifecycle for deterministic replay."""

    def __init__(
        self, operation: _Np0Operation, raw_by_call: Mapping[int, Mapping], tokenizer: object,
        chat_template: bool, served_w: int, *, piece_id: str | None,
    ) -> None:
        self.operation = operation
        self.raw_by_call = raw_by_call
        self.tokenizer = tokenizer
        self.chat_template = chat_template
        self.spec = SimpleNamespace(served_w=served_w)
        self.piece_id = piece_id
        self.cursor = 0

    def encode(self, text: str, *, template: bool) -> Sequence:
        try:
            return self.tokenizer.encode(text, template=template)
        except (AttributeError, FormatError, TypeError, ValueError, RuntimeError) as error:
            raise FormatError(f"np0 tokenizer encode failed ({type(error).__name__})") from None

    def count_tokens(self, prompt: str) -> int:
        try:
            count = self.tokenizer.count_prompt(prompt, chat_template=self.chat_template)
        except (AttributeError, FormatError, TypeError, ValueError, RuntimeError) as error:
            raise FormatError(f"np0 prompt count failed ({type(error).__name__})") from None
        if not _nonnegative_exact(count):
            raise FormatError("np0 prompt count is not an exact integer")
        return count

    def _next(self, kind: str) -> tuple[Mapping, Mapping]:
        row, raw = _np0_call_pair(self.operation, self.cursor, kind, self.raw_by_call)
        if row["item_or_piece_id"] != self.piece_id:
            raise FormatError("np0 lifecycle call does not match its input owner")
        self.cursor += 1
        return row, raw

    def _check_prompt_hashes(self, raw: Mapping, prompt: str) -> None:
        if raw.get("prompt_sha256") != sha256_hex(prompt.encode("utf-8")):
            raise FormatError("np0 recorded request prompt differs from its reconstructed request")
        input_sha256 = _np0_rendered_input_sha256(self.tokenizer, prompt, self.chat_template)
        if input_sha256 is not None and raw.get("input_sha256") != input_sha256:
            raise FormatError("np0 recorded model input differs from its rendered request")

    def loglik(self, context: str, continuations: Sequence[str]) -> tuple[Score, ...]:
        if len(continuations) != 1:
            raise FormatError("np0 replay needs one continuation per score call")
        row, raw = self._next("loglik")
        continuation = continuations[0]
        continuation_sha = sha256_hex(continuation.encode("utf-8"))
        continuation_tokens = self.encode(continuation, template=False)
        total, count = raw.get("ll_sum"), raw.get("n_tokens")
        self._check_prompt_hashes(raw, context)
        if (
            not _finite_number(total) or not _positive_exact(count)
            or count != len(continuation_tokens)
            or raw.get("continuation_sha256") != continuation_sha
            or row["tokens_in_logical"] != self.count_tokens(context)
            or row["tokens_out"] != count
        ):
            raise FormatError("np0 recognition raw call differs from its reconstructed request")
        return (Score(total, count),)

    def generate(self, prompt: str, *, max_new_tokens: int) -> Generation:
        row, raw = self._next("generate")
        text = raw.get("text")
        if (
            not isinstance(text, str)
            or row["tokens_in_logical"] != self.count_tokens(prompt)
            or row["tokens_out"] > max_new_tokens
        ):
            raise FormatError("np0 abstraction raw call differs from its reconstructed request")
        self._check_prompt_hashes(raw, prompt)
        return Generation(text, (), row["tokens_in_logical"])


def _np0_check_step_raw_only(
    operation: _Np0Operation,
    step: Mapping,
    cursor: int,
    raw_by_call: Mapping[int, Mapping],
    *,
    piece_id: str | None,
    generation_index: int,
) -> tuple[int, int, list[tuple[int, Mapping]]]:
    cursor, generation_index, made = _np0_check_step_raw(
        operation, step, cursor, raw_by_call, piece_id=piece_id,
        generation_index=generation_index,
    )
    return cursor, generation_index, made


def _np0_derived_lines(run: Run) -> tuple[Mapping, ...]:
    path = run.path / DERIVED_NAME
    try:
        lines, bad = _read_np0_jsonl(path, "derived records")
    except FileNotFoundError:
        if run.derived.made or run.derived.contexts:
            raise FormatError("np0 derived records are missing") from None
        return ()
    if bad:
        raise FormatError("np0 derived records contain unreadable lines")
    made_indexes: set[int] = set()
    context_keys: set[tuple[str, str, int]] = set()
    for line in lines:
        kind = line.get("kind")
        if kind == "made":
            check_record(line, _MADE, "np0 made text")
            if set(line) != {
                "kind", "index", "tier", "call_index", "trim", "root_ids", "text", "text_sha256",
            }:
                raise FormatError("np0 made text contains a forbidden publication field")
            index = line["index"]
            if not _positive_exact(index) or index != len(made_indexes) + 1:
                raise FormatError("np0 made indexes must be exact, contiguous, and start at 1")
            made_indexes.add(index)
            continue
        if kind != "context":
            raise FormatError("np0 derived records contain an unsupported record")
        check_record(line, _CONTEXT, "np0 question context")
        if set(line) != {"kind", "item_id", "tier", "ask_index", "parts"}:
            raise FormatError("np0 question context contains a forbidden binding field")
        ask_index = line["ask_index"]
        if not _positive_exact(ask_index):
            raise FormatError("np0 question context has an invalid ask index")
        key = line["item_id"], line["tier"], ask_index
        if key in context_keys:
            raise FormatError("np0 question context is duplicated for one ask")
        context_keys.add(key)
        for part in line["parts"]:
            if set(part) == {"made"}:
                reference = part["made"]
                if not _positive_exact(reference) or reference not in made_indexes:
                    raise FormatError("np0 question context refers to an unpublished made text")
            elif set(part) != {"piece"}:
                raise FormatError("np0 question context has a non-np0 part reference")
    return tuple(lines)


def _np0_expected_made(
    operations: Sequence[_Np0Operation], raw_by_call: Mapping[int, Mapping],
) -> dict[int, Mapping]:
    found: dict[int, Mapping] = {}
    for operation in operations:
        if operation.record["op"] not in ("feed_piece", "retract_source", "replace_source"):
            continue
        for step in operation.record["steps"]:
            abstraction = step["abstraction"]
            if abstraction["status"] != "accepted":
                continue
            ordinal = abstraction["call_ordinal"]
            if not 1 <= ordinal <= len(operation.calls):
                raise FormatError("np0 made text has no operation-local generate call")
            call = operation.calls[ordinal - 1]
            raw = raw_by_call[call["call_index"]]
            text = raw.get("text")
            if not isinstance(text, str):
                raise FormatError("np0 made text has no raw generated text")
            trimmed = trim_generated_text(text, abstraction["trim"])
            if call["call_index"] in found:
                raise FormatError("np0 generated call is published more than once")
            found[call["call_index"]] = {
                "tier": operation.tier,
                "call_index": call["call_index"],
                "trim": abstraction["trim"],
                "root_ids": list(step["source_root_ids"]),
                "text": trimmed,
                "text_sha256": sha256_hex(trimmed.encode("utf-8")),
            }
    return found


def _np0_check_made_links(
    run: Run,
    operations: Sequence[_Np0Operation],
    raw_by_call: Mapping[int, Mapping],
    derived_lines: Sequence[Mapping],
    events: Sequence[Mapping],
) -> None:
    expected = _np0_expected_made(operations, raw_by_call)
    expected_order: list[tuple[str, object]] = []
    made_index = 0
    for operation in operations:
        op = operation.record["op"]
        if op in ("feed_piece", "retract_source", "replace_source"):
            for step in operation.record["steps"]:
                abstraction = step["abstraction"]
                if abstraction["status"] == "accepted":
                    made_index += 1
                    expected_order.append(("made", made_index))
        elif op == "ask":
            if operation.event_index is None or operation.tier is None or operation.ask_index is None:
                raise FormatError("np0 ask operation has no validated event binding")
            if not _np0_ask_failed(events, operation.event_index):
                expected_order.append(("context", (
                    operation.record["item_id"], operation.tier, operation.ask_index,
                )))

    actual_by_call: dict[int, Mapping] = {}
    actual_order = []
    for line in derived_lines:
        if line.get("kind") != "made":
            actual_order.append(("context", (line["item_id"], line["tier"], line["ask_index"])))
            continue
        call_index = line["call_index"]
        if call_index in actual_by_call or "publication" in line:
            raise FormatError("np0 made records need unique non-publication calls")
        actual_by_call[call_index] = line
        actual_order.append(("made", line["index"]))
    if actual_order != expected_order:
        raise FormatError("np0 made and context records do not preserve operation order")
    if set(actual_by_call) != set(expected):
        raise FormatError("np0 accepted generations and made records do not match")
    for made_index, (call_index, wanted) in enumerate(expected.items(), 1):
        actual = actual_by_call[call_index]
        if actual.get("index") != made_index or any(actual.get(name) != wanted[name] for name in (
            "tier", "call_index", "trim", "root_ids", "text", "text_sha256",
        )):
            raise FormatError("np0 made record differs from its accepted generation")
        if len(set(actual["root_ids"])) != len(actual["root_ids"]):
            raise FormatError("np0 made record repeats a source root")


def _check_np0_integrity(
    run: Run,
    found: Records,
    world: World,
    *,
    tokenizer: object | None,
) -> _Np0Verified:
    chat_template, count_prompt, encode_plain = _np0_tokenizer(run, tokenizer)
    segment_intervals = _np0_segment_intervals(found)
    event_segments = _np0_event_segment_map(found, segment_intervals)
    boundary_state_rows = _np0_boundary_state_rows(found, event_segments, segment_intervals)
    segments = {
        (row["clock_id"], row["segment_seq"]): row["tier"]
        for row in found.rows or () if row["row_type"] == "segment"
    }
    ask_attempts = _np0_task_attempts(found, event_segments, segments)
    task_open_digests = {
        key: opened["state_digest"]
        for key, row, _, _, opened, _ in segment_intervals if row["segment"] == "task"
    }
    operations, raw_by_call = _np0_operations(
        run, found, segment_intervals=segment_intervals, event_segments=event_segments,
        boundary_state_rows=boundary_state_rows, tokenizer=tokenizer,
    )
    _np0_check_event_boundaries(
        run, found, operations, segment_intervals=segment_intervals, event_segments=event_segments,
        boundary_state_rows=boundary_state_rows,
    )
    derived_lines = _np0_derived_lines(run)
    source_by_root = _np0_source_map(world)
    can_replay = tokenizer is not None
    if chat_template is None and can_replay:
        raise FormatError("np0 prompt template is unavailable")
    served_w = run.execution["harness"]["served_context_w"]
    state = np0_records.empty_state()
    state_known = can_replay
    last_digest: str | None = np0_records.state_digest(state)
    live_roots: list[str] | None = []
    states_by_digest: dict[str, list[np0_records.Np0State]] = {last_digest: [state]}
    ask_states: dict[tuple[str, str, int], np0_records.Np0State | None] = {}
    row_positions = {id(row): index for index, row in enumerate(found.rows or ())}
    _np0_check_state_row(boundary_state_rows[0][1], state, "initial prep")

    restore_points = [
        (event_index, *boundary_state_rows[event_index], event)
        for event_index, event in enumerate(found.events) if event.get("event") == "restore"
    ]
    restore_cursor = 0
    def remember_state(candidate: np0_records.Np0State) -> None:
        digest = np0_records.state_digest(candidate)
        retained = states_by_digest.setdefault(digest, [])
        if candidate not in retained:
            retained.append(candidate)

    def apply_restore(event: Mapping, state_row: Mapping) -> None:
        nonlocal state, state_known, live_roots, last_digest
        digest = event.get("state_digest")
        known_candidates = states_by_digest.get(digest, []) if isinstance(digest, str) else []
        candidates = list(known_candidates)
        state_bytes = event.get("state_bytes")
        if _nonnegative_exact(state_bytes):
            candidates = [
                candidate for candidate in candidates
                if np0_records.state_size(candidate).state_bytes == state_bytes
            ]
            if known_candidates and not candidates:
                raise FormatError("np0 restore state bytes differ from every reconstructed candidate")
        restored = candidates[0] if candidates else None
        count = event.get("count")
        if restored is not None and (
            not _nonnegative_exact(count) or count != len(restored.pieces)
        ):
            raise FormatError("np0 restore count differs from its reconstructed state")
        state = restored if restored is not None else np0_records.empty_state()
        state_known = restored is not None and can_replay
        live_roots = [piece.root_id for piece in restored.pieces] if restored is not None else None
        last_digest = digest if isinstance(digest, str) else None
        if state_known:
            _np0_check_state_row(state_row, state, "restore")

    def apply_due_restores(*, event_index: int | None = None, row_position: int | None = None) -> None:
        nonlocal restore_cursor
        while restore_cursor < len(restore_points):
            restore_index, restore_position, restore_row, restore_event = restore_points[restore_cursor]
            due = (
                restore_index < event_index if event_index is not None
                else row_position is not None and restore_position < row_position
            )
            if not due:
                break
            apply_restore(restore_event, restore_row)
            restore_cursor += 1

    for operation in operations:
        record = operation.record
        if operation.event_index is not None:
            apply_due_restores(event_index=operation.event_index)
        elif operation.state_row is not None:
            apply_due_restores(row_position=row_positions[id(operation.state_row)])

        if record["op"] == "feed_piece":
            piece = source_by_root.get(record["root_id"])
            owner_id = operation.state_row["piece_id"] if operation.state_row is not None else None
            step = record["steps"][0]
            if live_roots is not None:
                allowed = set(live_roots) | {step["root_id"]}
                if not set(step["source_root_ids"]).issubset(allowed):
                    raise FormatError("np0 feed made roots are outside the live input prefix")
                if step["root_id"] in live_roots:
                    raise FormatError("np0 feed decision repeats a live source root")
            if last_digest is not None and record["state_before"] != last_digest:
                raise FormatError("np0 feed state_before does not follow the prior state")
            if state_known and piece is not None:
                backend = _RecordedNp0Backend(
                    operation, raw_by_call, tokenizer, bool(chat_template), served_w, piece_id=owner_id,
                )
                result = np0_lifecycle.apply_lifecycle_step(state, piece, backend)
                if result.step != step or result.call_count != record["call_count"]:
                    raise FormatError("np0 feed decision differs from lifecycle replay")
                if backend.cursor != len(operation.calls):
                    raise FormatError("np0 feed decision does not own its complete call range")
                if record["state_before"] != np0_records.state_digest(state):
                    raise FormatError("np0 feed state_before differs from reconstructed state")
                if record["state_after"] != np0_records.state_digest(result.state):
                    raise FormatError("np0 feed state_after differs from reconstructed state")
                state = result.state
                _np0_check_state_row(operation.state_row, state, "feed")
                remember_state(state)
            else:
                cursor, generation_index, _ = _np0_check_step_raw_only(
                    operation, step, 0, raw_by_call, piece_id=owner_id, generation_index=1,
                )
                if cursor != len(operation.calls):
                    raise FormatError("np0 feed decision does not own its complete call range")
                state_known = False
            if live_roots is not None:
                live_roots.append(step["root_id"])
            last_digest = record["state_after"]
        elif record["op"] in ("retract_source", "replace_source"):
            if last_digest is not None and record["state_before"] != last_digest:
                raise FormatError("np0 replay state_before does not follow the prior state")
            remaining = record["remaining_root_ids"]
            if live_roots is not None and record["old_root_id"] not in live_roots:
                raise FormatError("np0 replay removes a root that is not live")
            if live_roots is not None:
                expected_remaining = [root for root in live_roots if root != record["old_root_id"]]
                if record["op"] == "replace_source":
                    old_position = live_roots.index(record["old_root_id"])
                    expected_remaining.insert(old_position, record["new_root_id"])
                if remaining != expected_remaining:
                    raise FormatError("np0 replay roots do not preserve the live source order")
                live_roots = []
            replay_known = can_replay
            replay_state = np0_records.empty_state()
            backend = _RecordedNp0Backend(
                operation, raw_by_call, tokenizer, bool(chat_template), served_w, piece_id=None,
            ) if can_replay else None
            cursor, generation_index = 0, 1
            for step in record["steps"]:
                root = step["root_id"]
                piece = source_by_root.get(root)
                if live_roots is not None:
                    allowed = set(live_roots) | {root}
                    if not set(step["source_root_ids"]).issubset(allowed):
                        raise FormatError("np0 replay made roots are outside its remaining source prefix")
                    if root in live_roots:
                        raise FormatError("np0 replay decision repeats a live source root")
                if replay_known and piece is not None and backend is not None:
                    result = np0_lifecycle.apply_lifecycle_step(
                        replay_state, piece, backend,
                        start_call_ordinal=backend.cursor + 1,
                        start_generation_index=generation_index,
                    )
                    if result.step != step:
                        raise FormatError("np0 replay step differs from lifecycle reconstruction")
                    replay_state = result.state
                    generation_index = result.next_generation_index
                else:
                    replay_known = False
                    if backend is not None:
                        cursor = backend.cursor
                        backend = None
                    state_known = False
                    cursor, generation_index, _ = _np0_check_step_raw_only(
                        operation, step, cursor, raw_by_call, piece_id=None,
                        generation_index=generation_index,
                    )
                if live_roots is not None:
                    live_roots.append(root)
            if replay_known and backend is not None:
                if backend.cursor != len(operation.calls):
                    raise FormatError("np0 replay decision does not own its complete call range")
                if record["state_before"] != np0_records.state_digest(state) and state_known:
                    raise FormatError("np0 replay state_before differs from reconstructed state")
                if record["state_after"] != np0_records.state_digest(replay_state):
                    raise FormatError("np0 replay state_after differs from reconstructed state")
                state, state_known = replay_state, True
                remember_state(state)
            else:
                if cursor + (backend.cursor if backend is not None else 0) != len(operation.calls):
                    raise FormatError("np0 replay decision does not own its complete call range")
                state_known = False
                state = replay_state
            if replay_known:
                if operation.state_row is None:
                    raise FormatError("np0 replay decision has no rebuild state row")
                _np0_check_state_row(operation.state_row, state, "rebuild")
            last_digest = record["state_after"]
            live_roots = list(remaining)
        else:
            key = (record["item_id"], operation.tier, operation.ask_index)
            if operation.ask_index is not None:
                if live_roots is not None:
                    ask_roots = set(record["observed_root_ids"])
                    ask_roots.update(root for ref in record["generated_refs"] for root in ref["root_ids"])
                    if not ask_roots.issubset(set(live_roots)):
                        raise FormatError("np0 ask references a source outside the live roots")
                if record["state_before"] != record["state_after"]:
                    raise FormatError("np0 ask decision changes state")
                if last_digest is not None and record["state_before"] != last_digest:
                    raise FormatError("np0 ask state_before does not follow the prior state")
                if state_known and record["state_before"] != np0_records.state_digest(state):
                    raise FormatError("np0 ask state does not match reconstructed state")
                ask_states[key] = state if state_known else None
                last_digest = record["state_after"]
                if state_known:
                    remember_state(state)
            if record["route"] == "unavailable" and operation.calls:
                raise FormatError("np0 unavailable ask has model calls")
            if record["route"] != "unavailable" and not operation.calls:
                raise FormatError("np0 available ask has no model call")
            if len(operation.calls) > 2 or any(row["call_kind"] != "generate" for row in operation.calls):
                raise FormatError("np0 answer call range is invalid")
            if [row["retry_index"] for row in operation.calls] not in ([], [0], [0, 1]):
                raise FormatError("np0 answer retry indexes are out of order")

    apply_due_restores(event_index=len(found.events))
    _np0_check_feed_close_sizes(found, segment_intervals, states_by_digest)
    _np0_check_made_links(run, operations, raw_by_call, derived_lines, found.events)
    _np0_check_suspension_history(
        run, found, operations, derived_lines, ask_attempts, segment_intervals, boundary_state_rows,
    )
    verified = _Np0Verified(
        tuple(operations), raw_by_call, ask_states, derived_lines, tuple(ask_attempts),
        ({digest: candidates[0] for digest, candidates in states_by_digest.items() if candidates}
         if can_replay else {}),
        task_open_digests,
    )
    if tokenizer is not None and chat_template is not None:
        _np0_check_reconstructed_ask_input_hashes(
            run, world, verified, tokenizer, bool(chat_template),
        )
    return verified


def _np0_question_context(
    state: np0_records.Np0State,
    question: Question,
) -> tuple[tuple[np0_records.SchemaRecord, ...], tuple[SourcePiece, ...], tuple[GeneratedText, ...]]:
    terms = set(rag_arm._tokens(question.question))
    heads, observed = np0_arm._select_context(state, terms)
    return heads, observed, tuple(head.abstraction for head in heads)


def _np0_suspension_prefix_counts(
    found: Records,
    operations: Sequence[_Np0Operation],
    derived_lines: Sequence[Mapping],
    ask_attempts: Sequence[Mapping],
    segment_intervals: Sequence[tuple[tuple[str, int], Mapping, int, int, Mapping, Mapping]],
    boundary_state_rows: Mapping[int, tuple[int, Mapping]],
) -> tuple[dict[int, tuple[int, ...]], list[tuple[str, str, int]]]:
    """Count writes at verified boundaries, in suspension-file order."""
    rows = found.rows
    if rows is None:
        raise FormatError("np0 suspension history requires a readable run ledger")
    row_positions = {id(row): index for index, row in enumerate(rows)}
    segment_closes = {key: close for key, _, _, close, _, _ in segment_intervals}
    metric_stops = {
        close: row_positions[id(segment)] + 1 for _, segment, _, close, _, _ in segment_intervals
    }
    # Initial prep and prep restores write a state row immediately followed
    # by their segment row. Use their start or restore event as the anchor.
    metric_stops.update(
        (event_index, position + 2) for event_index, (position, row) in boundary_state_rows.items()
        if row["segment"] == "prep"
    )

    decisions_at: Counter[int] = Counter()
    for operation in operations:
        if operation.event_index is not None:
            decisions_at[operation.event_index] += 1
        else:
            state = operation.state_row
            if state is None:
                raise FormatError("np0 feed decision has no state boundary")
            decisions_at[segment_closes[state["clock_id"], state["segment_seq"]]] += 1

    feed_calls_at = {
        row["call_index"]: segment_closes[row["clock_id"], row["segment_seq"]]
        for row in rows if row["row_type"] == "call" and row["segment"] == "feed"
    }
    asks_at = {
        (attempt["item_id"], attempt["tier"], attempt["ask_index"]): attempt["event_index"]
        for attempt in ask_attempts
    }
    derived_at: Counter[int] = Counter()
    reasks_at: dict[int, tuple[str, str, int]] = {}
    answered: set[tuple[str, str]] = set()
    for line in derived_lines:
        if line["kind"] == "made":
            derived_at[feed_calls_at[line["call_index"]]] += 1
        else:
            item = line["item_id"], line["tier"]
            key = (*item, line["ask_index"])
            anchor = asks_at[key]
            derived_at[anchor] += 1
            # Validated contexts identify successful asks. The first answer
            # for an item and tier goes to predictions, later ones to reasks.
            if item in answered:
                reasks_at[anchor] = key
            answered.add(item)

    counts = {}
    reask_keys = []
    metric_count = call_count = decision_count = derived_count = 0
    for event_index, event in enumerate(found.events):
        stop = metric_stops.get(event_index)
        if stop is not None:
            if stop <= metric_count:
                raise FormatError("np0 suspension metrics boundaries are out of order")
            call_count += sum(row["row_type"] == "call" for row in rows[metric_count:stop])
            metric_count = stop
        decision_count += decisions_at[event_index]
        derived_count += derived_at[event_index]
        if event_index in reasks_at:
            reask_keys.append(reasks_at[event_index])
        if event.get("event") == "suspend":
            counts[event_index] = metric_count, call_count, decision_count, derived_count, len(reask_keys)
    return counts, reask_keys


def _np0_check_suspension_history(
    run: Run,
    found: Records,
    operations: Sequence[_Np0Operation],
    derived_lines: Sequence[Mapping],
    ask_attempts: Sequence[Mapping],
    segment_intervals: Sequence[tuple[tuple[str, int], Mapping, int, int, Mapping, Mapping]],
    boundary_state_rows: Mapping[int, tuple[int, Mapping]],
) -> None:
    """Verify the raw event history and exact append-only file prefixes at each suspend."""
    if not found.events_of("suspend"):
        return
    counts, reask_keys = _np0_suspension_prefix_counts(
        found, operations, derived_lines, ask_attempts, segment_intervals, boundary_state_rows,
    )
    suspensions = []
    prefix = hashlib.sha256()
    try:
        with (run.path / records.EVENTS_NAME).open("rb") as stream:
            for index, line in enumerate(stream):
                if index in counts:
                    event = found.events[index]
                    if (
                        not line.endswith(b"\n") or parse_json(line) != event
                        or event.get("events_sha256") != prefix.hexdigest()
                    ):
                        raise FormatError("np0 suspension event history hash differs")
                    suspensions.append((event, counts[index]))
                prefix.update(line)
        if len(suspensions) != len(counts):
            raise FormatError("np0 suspension event history is incomplete")

        # Prediction snapshots are rewritten. These files only append whole
        # lines, so each file can be scanned once through its exact cutoffs.
        for column, (field, name, optional) in enumerate((
            ("metrics_sha256", METRICS_NAME, False),
            ("calls_sha256", CALLS_NAME, False),
            ("model_records_sha256", MODEL_RECORDS_NAME, True),
            ("derived_sha256", DERIVED_NAME, True),
            ("reasks_sha256", REASKS_NAME, False),
        )):
            hashes = []
            for event, line_counts in suspensions:
                count = line_counts[column]
                if optional and count == 0:
                    if field in event:
                        raise FormatError(f"np0 suspension {field} has no preceding writes")
                    continue
                digest = event.get(field)
                if digest is None:
                    raise FormatError(f"np0 suspension is missing {field}")
                hashes.append((count, digest))
            if not hashes:
                continue
            prefix = hashlib.sha256()
            consumed = 0
            with (run.path / name).open("rb") as stream:
                for count, digest in hashes:
                    while consumed < count:
                        line = stream.readline()
                        if not line.endswith(b"\n"):
                            raise FormatError(f"np0 suspension {field} is missing preceding lines")
                        if name == REASKS_NAME:
                            reask = parse_json(line)
                            if not isinstance(reask, Mapping) or (
                                reask.get("item_id"), reask.get("tier"), reask.get("ask_index")
                            ) != reask_keys[consumed]:
                                raise FormatError("np0 suspension reasks differ from prior answers")
                        prefix.update(line)
                        consumed += 1
                    if prefix.hexdigest() != digest:
                        raise FormatError(f"np0 suspension {field} does not match its boundary prefix")
    except OSError as error:
        raise FormatError(f"np0 suspension history cannot be read ({told(error)})") from None


def _np0_check_event_boundaries(
    run: Run, found: Records, operations: Sequence[_Np0Operation],
    *,
    segment_intervals: Sequence[tuple[tuple[str, int], Mapping, int, int, Mapping, Mapping]] | None = None,
    event_segments: Mapping[int, tuple[tuple[str, int], str, str | None]] | None = None,
    boundary_state_rows: Mapping[int, tuple[int, Mapping]] | None = None,
) -> None:
    if found.rows is None:
        raise FormatError("np0 event boundaries require a readable run ledger")
    if not found.events or found.events[0].get("event") != "start":
        raise FormatError("np0 run has no initial start event")
    if segment_intervals is None:
        segment_intervals = _np0_segment_intervals(found)
    if event_segments is None:
        event_segments = _np0_event_segment_map(found, segment_intervals)
    if boundary_state_rows is None:
        boundary_state_rows = _np0_boundary_state_rows(found, event_segments, segment_intervals)
    initial_digest = np0_records.state_digest(np0_records.empty_state())
    initial_size = np0_records.state_size(np0_records.empty_state()).state_bytes
    start = found.events[0]
    if (
        start.get("manifest_sha256") != run.manifest_sha256
        or start.get("state_digest") != initial_digest
    ):
        raise FormatError("np0 start event does not name the sealed empty state")

    row_positions = {id(row): position for position, row in enumerate(found.rows)}
    feed_inputs: dict[tuple[str, int], list[tuple[int, str, int]]] = {}
    for operation in operations:
        if operation.record["op"] != "feed_piece" or operation.state_row is None:
            continue
        row = operation.state_row
        key = row["clock_id"], row["segment_seq"]
        state_bytes = row.get("state_bytes")
        if not _nonnegative_exact(state_bytes):
            raise FormatError("np0 feed input has an invalid state size")
        feed_inputs.setdefault(key, []).append((
            row_positions[id(row)], operation.record["state_after"], state_bytes,
        ))
    for inputs in feed_inputs.values():
        inputs.sort(key=lambda entry: entry[0])

    feed_anchors: dict[tuple[str, int], list[tuple[int, int]]] = {}
    for event_index, (position, row) in boundary_state_rows.items():
        if found.events[event_index].get("event") not in ("restore", "rebuild"):
            continue
        binding = event_segments.get(event_index)
        if binding is None or binding[1] != "feed":
            continue
        feed_anchors.setdefault(binding[0], []).append((event_index, position))
    for anchors in feed_anchors.values():
        anchors.sort(key=lambda entry: entry[0])

    interval_by_open = {entry[2]: entry for entry in segment_intervals}
    interval_by_close = {close_index: entry for entry in segment_intervals
                         for close_index in (entry[3],)}
    checkpoints: dict[str, tuple[str, str, int, str]] = {}
    bundle_identities: dict[str, tuple[str, str, str, int]] = {}
    pending_suspend: Mapping | None = None
    pending_resume_restore: Mapping | None = None
    current_pair = initial_digest, initial_size
    feed_key: tuple[str, int] | None = None
    feed_epoch_position = -1
    feed_epoch_pair = current_pair
    feed_save_floor = -1
    for event_index, event in enumerate(found.events):
        name = event.get("event")
        if pending_resume_restore is not None and name != "restore":
            raise FormatError("np0 resume is not followed by its initial prep restore")
        if pending_suspend is not None and name != "resume":
            raise FormatError("np0 suspension is not followed by resume")
        if name == "start":
            if event_index != 0:
                raise FormatError("np0 has an unexpected extra start event")
            continue
        if name in ("segment-open", "segment-close", "rebuild", "asked", "save", "restore", "suspend"):
            digest = event.get("state_digest")
            if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
                if name == "asked" and _np0_ask_failed(found.events, event_index):
                    continue
                raise FormatError("np0 boundary event has no valid state digest")
        if name == "segment-open":
            if event["state_digest"] != current_pair[0]:
                raise FormatError("np0 segment open does not match the preceding state boundary")
            if event.get("segment") == "feed":
                interval = interval_by_open.get(event_index)
                if interval is None:
                    raise FormatError("np0 feed open has no metrics segment")
                feed_key = interval[0]
                feed_epoch_position = -1
                feed_epoch_pair = current_pair
                feed_save_floor = feed_epoch_position
            else:
                feed_key = None
        elif name == "rebuild":
            boundary = boundary_state_rows.get(event_index)
            if boundary is None:
                raise FormatError("np0 rebuild has no matching feed state row")
            position, row = boundary
            if not _nonnegative_exact(row.get("state_bytes")):
                raise FormatError("np0 rebuild has an invalid state size")
            current_pair = event["state_digest"], row["state_bytes"]
            binding = event_segments.get(event_index)
            if binding is not None and binding[1] == "feed":
                if feed_key != binding[0] or position < feed_epoch_position:
                    raise FormatError("np0 rebuild state row is outside the active feed order")
                feed_epoch_position = position
                feed_epoch_pair = current_pair
                feed_save_floor = position
        elif name == "asked":
            if event.get("state_digest") is not None and event["state_digest"] != current_pair[0]:
                raise FormatError("np0 asked event does not match the active state boundary")
        elif name == "segment-close":
            interval = interval_by_close.get(event_index)
            if interval is None:
                raise FormatError("np0 close event has no metrics segment")
            segment_id, row, open_index, close_index, opened, closed = interval
            if row["segment"] == "task":
                opening_digest = opened["state_digest"]
                task_asks = [
                    prior for index, prior in enumerate(found.events)
                    if open_index < index < close_index and prior.get("event") == "asked"
                    and prior.get("tier") == row["tier"] and isinstance(prior.get("state_digest"), str)
                ]
                if (
                    any(prior["state_digest"] != opening_digest for prior in task_asks)
                    or closed["state_digest"] != opening_digest
                    or closed["state_digest"] != current_pair[0]
                ):
                    raise FormatError("np0 task ask changed its segment state")
            else:
                if feed_key != segment_id:
                    raise FormatError("np0 feed close does not match its active feed")
                final_pair = feed_epoch_pair
                for position, digest, state_bytes in feed_inputs.get(segment_id, ()):
                    if position > feed_epoch_position:
                        final_pair = digest, state_bytes
                if (closed["state_digest"], closed.get("state_bytes")) != final_pair:
                    raise FormatError("np0 feed close differs from its final reachable state")
                current_pair = final_pair
            feed_key = None
        elif name in ("save", "suspend"):
            snapshot, bundle = event.get("snapshot"), event.get("bundle_sha256")
            digest, tier = event["state_digest"], event.get("tier")
            if (
                not isinstance(snapshot, str) or not snapshot
                or not isinstance(bundle, str) or not _SHA256.fullmatch(bundle)
                or not isinstance(tier, str) or not tier
            ):
                raise FormatError("np0 checkpoint identity is invalid")
            if name == "suspend":
                if event_index in event_segments:
                    raise FormatError("np0 suspension is inside an open segment")
                if digest != current_pair[0]:
                    raise FormatError("np0 suspension differs from the active state boundary")
                if event.get("manifest_sha256") != run.manifest_sha256:
                    raise FormatError("np0 suspension names another run manifest")
                if event.get("weights_sha256") != start.get("weights_sha256"):
                    raise FormatError("np0 suspension names other model weights")
                suspended = bundle, digest, current_pair[1], tier
                if checkpoints.get(snapshot) != suspended:
                    raise FormatError("np0 suspension does not match a prior saved checkpoint")
                pending_suspend = event
                continue
            if not _nonnegative_exact(event.get("state_bytes")):
                raise FormatError("np0 save has an invalid state size")
            bundle_identity = snapshot, tier, digest, event["state_bytes"]
            prior_identity = bundle_identities.get(bundle)
            if prior_identity is not None and prior_identity != bundle_identity:
                raise FormatError("np0 bundle hash names conflicting checkpoint identities")
            bundle_identities[bundle] = bundle_identity
            if feed_key is not None:
                anchor_position = next((
                    position for anchor_index, position in feed_anchors.get(feed_key, ())
                    if anchor_index > event_index
                ), None)
                candidates = [(feed_epoch_position, feed_epoch_pair)]
                candidates.extend(
                    (position, (state_digest, state_bytes))
                    for position, state_digest, state_bytes in feed_inputs.get(feed_key, ())
                    if position > feed_epoch_position
                    and (anchor_position is None or position < anchor_position)
                )
                saved_pair = digest, event["state_bytes"]
                chosen_position = next((
                    position for position, candidate in candidates
                    if position >= feed_save_floor and candidate == saved_pair
                ), None)
                if chosen_position is None:
                    raise FormatError("np0 feed save is outside its ordered reachable state prefix")
                feed_save_floor = chosen_position
                current_pair = saved_pair
            elif digest != current_pair[0] or event.get("state_bytes") != current_pair[1]:
                raise FormatError("np0 checkpoint differs from the active state and size")
            checkpoints[snapshot] = bundle, current_pair[0], current_pair[1], tier
        elif name == "resume":
            if pending_suspend is None:
                raise FormatError("np0 resume has no preceding suspension")
            suspended = pending_suspend
            if (
                event.get("snapshot") != suspended.get("snapshot")
                or event.get("bundle_sha256") != suspended.get("bundle_sha256")
                or event.get("manifest_sha256") != suspended.get("manifest_sha256")
                or event.get("weights_sha256") != suspended.get("weights_sha256")
            ):
                raise FormatError("np0 resume does not match its suspension identity")
            pending_suspend = None
            pending_resume_restore = suspended
        elif name == "restore":
            snapshot, bundle, digest = event.get("snapshot"), event.get("bundle_sha256"), event["state_digest"]
            checkpoint = checkpoints.get(snapshot) if isinstance(snapshot, str) else None
            if checkpoint is None or checkpoint[:2] != (bundle, digest):
                raise FormatError("np0 restore does not match its saved bundle and digest")
            boundary = boundary_state_rows.get(event_index)
            if boundary is None:
                raise FormatError("np0 restore has no matching state row")
            binding = event_segments.get(event_index)
            if event.get("segment") == "prep" and binding is not None:
                raise FormatError("np0 prep restore appears inside a segment")
            if binding is not None and binding[1] == "feed" and feed_key != binding[0]:
                raise FormatError("np0 feed restore has no active matching state row")
            event_state_bytes = event.get("state_bytes")
            if not _nonnegative_exact(event_state_bytes):
                raise FormatError("np0 restore has an invalid state size")
            state_bytes = boundary[1]["state_bytes"]
            if not _nonnegative_exact(state_bytes):
                raise FormatError("np0 restore has an invalid state size")
            if state_bytes != event_state_bytes:
                raise FormatError("np0 restore state bytes differ from its boundary row")
            if state_bytes != checkpoint[2]:
                raise FormatError("np0 restore size differs from its saved checkpoint")
            if event.get("tier") != checkpoint[3]:
                raise FormatError("np0 restore tier differs from its saved checkpoint")
            if pending_resume_restore is not None:
                suspended = pending_resume_restore
                if (
                    event.get("segment") != "prep"
                    or snapshot != suspended.get("snapshot")
                    or event.get("tier") != suspended.get("tier")
                    or bundle != suspended.get("bundle_sha256")
                    or digest != suspended.get("state_digest")
                ):
                    raise FormatError("np0 initial resume restore differs from its suspension")
                pending_resume_restore = None
            current_pair = digest, state_bytes
            if binding is not None and binding[1] == "feed":
                position = boundary[0]
                if position < feed_epoch_position:
                    raise FormatError("np0 restore state row moves backward in the feed")
                feed_epoch_position = position
                feed_epoch_pair = current_pair
                feed_save_floor = position
    if pending_resume_restore is not None:
        raise FormatError("np0 resumed run has no initial prep restore")


def _np0_context_records_match(
    verified: _Np0Verified,
    expected: Mapping[
        tuple[str, str, int],
        tuple[tuple[str, ...], tuple[tuple[str, tuple[str, ...]], ...]] | None,
    ],
) -> dict | None:
    contexts = {
        (line["item_id"], line["tier"], line["ask_index"]): line
        for line in verified.derived_lines if line.get("kind") == "context"
    }
    made_by_call = {
        line["call_index"]: line
        for line in verified.derived_lines if line.get("kind") == "made"
    }
    seen: set[tuple[str, str, int]] = set()
    for key in contexts:
        seen.add(key)
        if key not in expected:
            return {"kind": "context", "item_id": key[0], "tier": key[1]}
    for key in set(expected) ^ seen:
        return {"kind": "context", "item_id": key[0], "tier": key[1]}

    latest: dict[tuple[str, tuple[str, ...]], int] = {}
    for operation in verified.operations:
        op = operation.record["op"]
        if op in ("feed_piece", "retract_source", "replace_source"):
            for step in operation.record["steps"]:
                abstraction = step["abstraction"]
                if abstraction["status"] != "accepted":
                    continue
                ordinal = abstraction["call_ordinal"]
                call_index = operation.calls[ordinal - 1]["call_index"]
                made = made_by_call[call_index]
                latest[(made["text_sha256"], tuple(made["root_ids"]))] = made["index"]
            continue
        if op != "ask" or operation.event_index is None or operation.tier is None:
            continue
        if operation.ask_index is None:
            continue
        key = operation.record["item_id"], operation.tier, operation.ask_index
        line = contexts.get(key)
        if line is None:
            continue
        wanted = expected[key]
        if wanted is None:
            wanted = (
                tuple(operation.record["observed_root_ids"]),
                tuple(
                    (reference["text_sha256"], tuple(reference["root_ids"]))
                    for reference in operation.record["generated_refs"]
                ),
            )
        pieces, generated = wanted
        parts = [{"piece": root} for root in pieces]
        for identity in generated:
            index = latest.get(identity)
            if index is None:
                return {"kind": "context", "item_id": key[0], "tier": key[1]}
            parts.append({"made": index})
        if line["parts"] != parts:
            return {"kind": "context", "item_id": key[0], "tier": key[1]}
    return None


def _np0_unavailable_matches(
    run: Run,
    operation: _Np0Operation,
    prompt: str,
    tokenizer: object,
    chat_template: bool,
    count_prompt: Callable[[str], int],
    found: Records,
) -> bool:
    if operation.tier is None or operation.ask_index is None or operation.calls:
        return False
    item_id, tier = operation.record["item_id"], operation.tier
    proofs = [
        event for event in found.events_of("unavailable")
        if event.get("item_id") == item_id and event.get("tier") == tier
        and type(event.get("ask_index")) is int and event["ask_index"] == operation.ask_index
    ]
    try:
        window = run.execution["harness"]["served_context_w"]
        reserve = arm_settings(run.arm, chat_template)["answer_reserve_tokens"]
        return _unavailable_matches(
            proofs, window, {"prompt": prompt}, reserve, run=run,
            tokenizer=tokenizer, chat_template=chat_template, ask_index=operation.ask_index,
        )
    except (FormatError, TypeError, ValueError):
        return False


def _np0_answer_diff(
    run: Run,
    found: Records,
    operation: _Np0Operation,
    answer: scoring.Prediction | Mapping,
    parts: Mapping,
    tokenizer: object,
    chat_template: bool,
    count_prompt: Callable[[str], int],
    *,
    terms: set[str],
    observed: Sequence[SourcePiece],
) -> dict | None:
    record = operation.record
    place = {"item_id": record["item_id"], "tier": operation.tier}
    prompt = parts["prompt"]
    if not isinstance(answer, scoring.Prediction) and "answer_line" not in answer:
        return {"kind": "answer", **place}

    def value(name: str, default=None):
        return getattr(answer, name, default) if isinstance(answer, scoring.Prediction) else answer.get(name, default)

    raw_text = value("raw_text", "")
    retry_values = value("retry_texts", ())
    if not isinstance(raw_text, str) or not isinstance(retry_values, (list, tuple)):
        return {"kind": "answer", **place}
    retries = tuple(retry_values)
    response_kind = value("response_kind")
    ask_back_struct = value("ask_back_struct")
    answer_line = value("answer_line", None)
    first_pairs = [(row, raw) for row, raw in _np0_answer_raws(operation) if row["retry_index"] == 0]
    first_row, first_raw = first_pairs[0] if first_pairs else (None, None)
    if operation.calls:
        if first_raw is None or not isinstance(first_raw.get("text"), str):
            return {"kind": "answer", **place}
        if first_raw.get("prompt_sha256") != sha256_hex(prompt.encode("utf-8")):
            return {"kind": "request", **place}
    try:
        prompt_tokens = count_prompt(prompt)
    except FormatError:
        raise QuestionComparisonUnavailable("the request prompt cannot be tokenized") from None
    window = run.execution["harness"]["served_context_w"]
    over = prompt_tokens + np0_arm.ANSWER_RESERVE_TOKENS > window
    if over:
        if (
            record["route"] != "unavailable" or operation.calls or response_kind != "unavailable"
            or raw_text != "" or retries or ask_back_struct is not None
            or (not isinstance(answer, scoring.Prediction) and answer_line is not None)
            or not _np0_unavailable_matches(
                run, operation, prompt, tokenizer, chat_template, count_prompt, found,
            )
        ):
            return {"kind": "unavailable", **place}
        return None
    item_proofs = [
        event for event in found.events_of("unavailable")
        if event.get("item_id") == record["item_id"] and event.get("tier") == operation.tier
        and type(event.get("ask_index")) is int and event["ask_index"] == operation.ask_index
    ]
    if item_proofs:
        return {"kind": "unavailable", **place}
    if record["route"] == "unavailable":
        return {"kind": "unavailable", **place}
    observed_terms = {term for piece in observed for term in rag_arm._tokens(piece.text)}
    coverage_met = bool(terms and observed and 2 * len(terms & observed_terms) >= len(terms))
    if (coverage_met and record["route"] != "answer") or (
        not coverage_met and record["route"] == "answer"
    ):
        return {"kind": "answer", **place}
    if not operation.calls or operation.calls[0]["retry_index"] != 0:
        return {"kind": "answer", **place}
    if first_row is None or first_raw is None:
        return {"kind": "answer", **place}
    if first_row["tokens_in_logical"] != prompt_tokens:
        return {"kind": "request", **place}
    first_text = first_raw["text"]

    if record["route"] in ("hold_clean", "hold_askback"):
        candidate = np0_arm._verified_name(first_text, terms, observed)
        expected_route = "hold_askback" if candidate is not None else "hold_clean"
        expected_struct = {"kind": "askback" if candidate else "clean", "nearest_name": candidate, "value": None}
        rendered = render_askback(**expected_struct)
        if (
            record["route"] != expected_route or len(operation.calls) != 1 or retries
            or response_kind != "hold" or raw_text != rendered
            or (not isinstance(answer, scoring.Prediction) and answer_line != rendered)
            or ask_back_struct != expected_struct
        ):
            return {"kind": "answer", **place}
        return None

    if record["route"] != "answer":
        return {"kind": "answer", **place}
    call_pairs = _np0_answer_raws(operation)
    if not _arm_answer(parts, scoring.Prediction(
        record["item_id"], operation.tier, raw_text, retries, response_kind,
        None, ask_back_struct,
    ), call_pairs):
        return {"kind": "answer", **place}
    retry_pairs = [(row, raw) for row, raw in call_pairs if row["retry_index"] > 0]
    if len(retry_pairs) > 1 or ask_back_struct is not None:
        return {"kind": "answer", **place}
    if needs_retry(first_text):
        retry_prompt = render_retry(prompt, first_text)
        retry_pair = retry_pairs[0] if retry_pairs else None
        if retry_pair is not None:
            retry_row, retry_raw = retry_pair
            if retry_raw.get("prompt_sha256") != sha256_hex(retry_prompt.encode("utf-8")):
                return {"kind": "request", **place}
        try:
            retry_tokens = count_prompt(retry_prompt)
        except FormatError:
            raise QuestionComparisonUnavailable("the retry prompt cannot be tokenized") from None
        retry_fits = retry_tokens + np0_arm.ANSWER_RESERVE_TOKENS <= window
        if retry_pair is not None:
            if not retry_fits:
                return {"kind": "answer", **place}
            if retry_row["tokens_in_logical"] != retry_tokens:
                return {"kind": "request", **place}
        elif retry_fits:
            return {"kind": "answer", **place}
    elif retry_pairs:
        return {"kind": "answer", **place}
    final_text = retries[-1] if retries else raw_text
    line = extract_answer_line(final_text)
    expected_kind = "hold" if is_hold(line)[1] else "answer"
    expected_line = line if normalize(line) else None
    if response_kind != expected_kind or (
        not isinstance(answer, scoring.Prediction) and answer_line != expected_line
    ):
        return {"kind": "answer", **place}
    return None


def _np0_answer_raws(operation: _Np0Operation) -> list[tuple[Mapping, Mapping]]:
    return list(zip(operation.calls, operation.raws, strict=True))


def _np0_parts_from_derived(
    run: Run, world: World, key: tuple[str, str, int],
) -> tuple[tuple[SourcePiece | GeneratedText, ...], tuple[SourcePiece, ...]] | None:
    references = run.derived.contexts.get(key)
    if references is None:
        return None
    context: list[SourcePiece | GeneratedText] = []
    observed: list[SourcePiece] = []
    for reference in references:
        if "piece" in reference:
            piece = world.by_root.get(reference["piece"])
            if piece is None:
                return None
            source = SourcePiece.from_payload({
                "kind": world.rendering, "text": piece.text, "session": piece.session,
                "seq": piece.seq, "piece_id": piece.piece_id,
            })
            context.append(source)
            observed.append(source)
        elif "made" in reference:
            made = run.derived.made.get(reference["made"])
            if made is None:
                return None
            context.append(GeneratedText(made["text"], tuple(made["root_ids"])))
        else:
            return None
    return tuple(context), tuple(observed)


def _np0_check_reconstructed_ask_input_hashes(
    run: Run,
    world: World,
    verified: _Np0Verified,
    tokenizer: object,
    chat_template: bool,
) -> None:
    """Bind rendered input hashes when a recorded ask prompt can be reconstructed exactly."""
    operations_by_key = {
        (operation.record["item_id"], operation.tier, operation.ask_index): operation
        for operation in verified.operations
        if operation.record["op"] == "ask" and operation.tier is not None
        and operation.ask_index is not None
    }
    for attempt in verified.ask_attempts:
        calls = attempt["calls"]
        if not calls:
            continue
        key = attempt["item_id"], attempt["tier"], attempt["ask_index"]
        operation = operations_by_key.get(key)
        record = operation.record if operation is not None else None
        mode = record["mode"] if record is not None else run.sealed_mode
        if mode not in np0_arm.SUPPORTED_MODES:
            continue
        event = attempt["event"]
        try:
            question = world.question(attempt["item_id"], mode)
        except FormatError:
            continue
        request_sha256 = question_request_sha256(question, mode)
        if event.get("request_sha256") != request_sha256 or (
            record is not None and record["question_request_sha256"] != request_sha256
        ):
            continue
        state = verified.ask_states.get(key) if operation is not None else None
        if state is None:
            digest = event.get("state_digest")
            if not isinstance(digest, str):
                digest = verified.task_open_digests.get(attempt["segment_key"])
            if isinstance(digest, str):
                state = verified.states_by_digest.get(digest)
        if state is None:
            recovered = _np0_parts_from_derived(run, world, key)
            if recovered is None:
                continue
            context, _ = recovered
        else:
            _, observed, generated = _np0_question_context(state, question)
            context = (*observed, *generated)
        try:
            parts = request_parts(
                run.arm, context, question, mode, chat_template=chat_template,
            )
        except FormatError:
            continue
        prompt = parts.get("prompt")
        if not isinstance(prompt, str):
            continue
        pairs = [
            (row, verified.raw_by_call[row["call_index"]]) for row in calls
        ]
        first = next(((row, raw) for row, raw in pairs if row["retry_index"] == 0), None)
        if first is None:
            continue
        first_raw = first[1]
        if first_raw.get("prompt_sha256") == sha256_hex(prompt.encode("utf-8")):
            expected_input = _np0_rendered_input_sha256(tokenizer, prompt, chat_template)
            if expected_input is not None and first_raw.get("input_sha256") != expected_input:
                raise FormatError("np0 recorded model input differs from its rendered request")
        first_text = first_raw.get("text")
        if not isinstance(first_text, str):
            continue
        retry_prompt = render_retry(prompt, first_text)
        for row, raw in pairs:
            if row["retry_index"] != 1 or raw.get("prompt_sha256") != sha256_hex(
                retry_prompt.encode("utf-8")
            ):
                continue
            expected_input = _np0_rendered_input_sha256(tokenizer, retry_prompt, chat_template)
            if expected_input is not None and raw.get("input_sha256") != expected_input:
                raise FormatError("np0 recorded model input differs from its rendered request")


def _compare_np0_questions(
    run: Run,
    found: Records,
    world: World,
    predictions: Sequence[scoring.Prediction],
    chat_template: bool | None,
    tokenizer: object | None,
) -> dict | None:
    mode = run.sealed_mode
    sealed_template = arm_template(run)
    if mode not in np0_arm.SUPPORTED_MODES or sealed_template is None or tokenizer is None:
        raise QuestionComparisonUnavailable("the sealed np0 prompt settings are unavailable")
    if chat_template is not None and chat_template != sealed_template:
        raise QuestionComparisonUnavailable("the supplied chat template does not match the sealed run")
    verified = _check_np0_integrity(run, found, world, tokenizer=tokenizer)
    _, count_prompt, _ = _np0_tokenizer(run, tokenizer)
    decision_by_key = {
        (op.record["item_id"], op.tier, op.ask_index): op
        for op in verified.operations if op.record["op"] == "ask" and op.ask_index is not None
    }
    try:
        reask_lines, bad_reasks = _read_np0_jsonl(run.path / REASKS_NAME, "reasks")
    except FileNotFoundError:
        reask_lines, bad_reasks = [], 0
    if bad_reasks:
        place = next(iter(decision_by_key), (None, None, None))
        return {"kind": "answer", "item_id": place[0], "tier": place[1]}
    reasks: dict[tuple[str, str, int], Mapping] = {}
    for line in reask_lines:
        item_id, tier, index = line.get("item_id"), line.get("tier"), line.get("ask_index")
        if not isinstance(item_id, str) or not isinstance(tier, str) or type(index) is not int:
            return {"kind": "answer", "item_id": item_id if isinstance(item_id, str) else None,
                    "tier": tier if isinstance(tier, str) else None}
        key = item_id, tier, index
        if key in reasks:
            return {"kind": "answer", "item_id": item_id, "tier": tier}
        reasks[key] = line
    predictions_by_key = {}
    for prediction in predictions:
        key = prediction.item_id, prediction.tier
        if key in predictions_by_key:
            return {"kind": "answer", "item_id": prediction.item_id, "tier": prediction.tier}
        predictions_by_key[key] = prediction

    expected_contexts = {}
    unknown_asks: list[
        tuple[tuple[str, str, int], _Np0Operation, scoring.Prediction | Mapping, Question]
    ] = []
    asked_counts: Counter[tuple[str, str]] = Counter()
    successful_counts: Counter[tuple[str, str]] = Counter()
    expected_prediction_keys: set[tuple[str, str]] = set()
    expected_reask_keys: set[tuple[str, str, int]] = set()
    first_difference: dict | None = None

    def remember(difference: dict | None) -> None:
        nonlocal first_difference
        if first_difference is None and difference is not None:
            first_difference = difference

    for event_index, event in enumerate(found.events):
        if event.get("event") != "asked":
            continue
        item_id, tier = event.get("item_id"), event.get("tier")
        place = {"item_id": item_id, "tier": tier}
        if not isinstance(item_id, str) or not isinstance(tier, str):
            remember({"kind": "asked", **place})
            continue
        asked_counts[item_id, tier] += 1
        ask_index = asked_counts[item_id, tier]
        key = item_id, tier, ask_index
        operation = decision_by_key.get(key)
        if _np0_ask_failed(found.events, event_index):
            remember({"kind": "ask-failed", **place})
            continue
        if operation is None:
            remember({"kind": "asked", **place})
            continue

        # Attempt index binds the decision. Successful index binds prediction versus reask output.
        successful_counts[item_id, tier] += 1
        if successful_counts[item_id, tier] == 1:
            expected_prediction_keys.add((item_id, tier))
            answer = predictions_by_key.get((item_id, tier))
            if answer is None:
                remember({"kind": "answer", **place})
                expected_contexts[key] = None
                continue
        else:
            expected_reask_keys.add(key)
            reask = reasks.get(key)
            if reask is None or not isinstance(reask.get("answer"), Mapping):
                remember({"kind": "answer", **place})
                expected_contexts[key] = None
                continue
            if reask.get("state_digest") != operation.record["state_before"]:
                remember({"kind": "answer", **place})
                expected_contexts[key] = None
                continue
            answer = reask["answer"]

        if operation.record["mode"] != mode:
            remember({"kind": "request", **place})
            expected_contexts[key] = None
            continue
        try:
            question = world.question(item_id, mode)
        except FormatError:
            remember({"kind": "asked", **place})
            expected_contexts[key] = None
            continue
        request_hash = question_request_sha256(question, mode)
        if (
            event.get("request_sha256") != request_hash
            or operation.record["question_request_sha256"] != request_hash
        ):
            remember({"kind": "asked", **place})
            expected_contexts[key] = None
            continue

        state = verified.ask_states.get(key)
        if state is None:
            expected_contexts[key] = None
            unknown_asks.append((key, operation, answer, question))
            continue

        heads, observed, generated = _np0_question_context(state, question)
        terms = set(rag_arm._tokens(question.question))
        observed_terms = {term for piece in observed for term in rag_arm._tokens(piece.text)}
        overlap = len(terms & observed_terms)
        coverage = overlap / len(terms) if terms else 0.0
        expected_versions = [
            {"schema_id": head.schema_id, "version": head.version} for head in heads
        ]
        expected_generated = [
            {"text_sha256": sha256_hex(part.text.encode("utf-8")), "root_ids": list(part.root_ids)}
            for part in generated
        ]
        expected_contexts[key] = (
            tuple(piece.root_id for piece in observed),
            tuple((sha256_hex(part.text.encode("utf-8")), tuple(part.root_ids)) for part in generated),
        )
        if (
            operation.record["selected_versions"] != expected_versions
            or operation.record["observed_root_ids"] != [piece.root_id for piece in observed]
            or operation.record["generated_refs"] != expected_generated
            or operation.record["coverage"] != coverage
        ):
            remember({"kind": "context", **place})
        context = (*observed, *generated)
        parts = request_parts(run.arm, context, question, mode, chat_template=sealed_template)
        if operation.record["route"] == "unavailable" and not _np0_unavailable_matches(
            run, operation, parts["prompt"], tokenizer, sealed_template,
            count_prompt, found,
        ):
            remember({"kind": "unavailable", **place})
        remember(_np0_answer_diff(
            run, found, operation, answer, parts, tokenizer, sealed_template,
            count_prompt, terms=terms, observed=observed,
        ))

    if set(predictions_by_key) != expected_prediction_keys:
        key = min(set(predictions_by_key) ^ expected_prediction_keys)
        remember({"kind": "asked", "item_id": key[0], "tier": key[1]})
    if set(reasks) != expected_reask_keys:
        key = min(set(reasks) ^ expected_reask_keys)
        remember({"kind": "answer", "item_id": key[0], "tier": key[1]})
    remember(_np0_context_records_match(verified, expected_contexts))
    if first_difference is not None:
        return first_difference
    for key, operation, answer, question in unknown_asks:
        recorded = _np0_parts_from_derived(run, world, key)
        if recorded is None:
            continue
        context, observed = recorded
        parts = request_parts(run.arm, context, question, mode, chat_template=sealed_template)
        difference = _np0_answer_diff(
            run, found, operation, answer, parts, tokenizer, sealed_template,
            count_prompt, terms=set(rag_arm._tokens(question.question)), observed=observed,
        )
        if difference is not None:
            return difference
    if unknown_asks:
        raise QuestionComparisonUnavailable("some question states cannot be reconstructed from retained evidence")
    return None


def _check_generations(
    path: Path, rows: Sequence[Mapping], made: Mapping[int, Mapping], known: Collection[str],
) -> None:
    by_call = {entry["call_index"]: entry for entry in made.values()}
    if len(by_call) != len(made):
        raise FormatError("made texts must refer to distinct calls")
    raw, _ = read_objects(path)
    outputs = {}
    for line in raw:
        number = line.get("call_index")
        if type(number) is int and number in by_call:
            if number in outputs:
                raise FormatError("a made text has more than one raw output for its call")
            outputs[number] = line

    tiers, first_state = {}, {}
    for position, row in enumerate(rows):
        if row["row_type"] == "segment":
            tiers[row["clock_id"], row["segment_seq"]] = row["tier"]
        elif row["row_type"] == "state" and row["root_id"] is not None:
            first_state.setdefault(row["root_id"], position)

    # A feed_piece generation precedes the state row for that same piece.
    next_state = {}
    for position in reversed(range(len(rows))):
        row = rows[position]
        segment = row["clock_id"], row["segment_seq"]
        if row["row_type"] == "state":
            next_state[segment] = row
            continue
        if row["row_type"] != "call" or row["call_index"] not in by_call:
            continue
        number = row["call_index"]
        entry = by_call.pop(number)
        if (
            row["call_kind"] != "generate" or row["probe"] or row["segment"] not in ("feed", "sleep")
            or tiers.get(segment) != entry["tier"]
        ):
            raise FormatError("a made text must come from a generation in its feed or sleep")
        output = outputs.get(number, {})
        text = output.get("text")
        if (
            output.get("call_kind") != "generate" or not isinstance(text, str)
            or "item_or_piece_id" not in output
            or output.get("item_or_piece_id") != row["item_or_piece_id"]
            or trim_generated_text(text, entry["trim"]) != entry["text"]
            or sha256_hex(entry["text"].encode()) != entry["text_sha256"]
        ):
            raise FormatError("a made text does not match its raw generation")
        after = next_state.get(segment, {})
        feeding = after.get("root_id") if row["item_or_piece_id"] == after.get("piece_id") else None
        for root in entry["root_ids"]:
            if root in known and root != feeding and first_state.get(root, len(rows)) >= position:
                raise FormatError("a made text refers to a piece not yet received")
    if by_call:
        raise FormatError("a made text refers to a call missing from the ledger")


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
    diagnostic = run.execution.get("diagnostic_input")
    for chat_template in (False, True):
        settings = arm_settings(
            run.arm, chat_template, diagnostic=diagnostic,
            tokenizer_sha256=run.manifest["model"]["tokenizer_sha256"] if diagnostic else None,
        )
        if arm_manifest_sha256(settings) == sealed:
            return chat_template
    return None


def verify_diagnostic_uses(
    run: Run, found: Records, world: World, diagnostic: DiagnosticInput,
    mode: str, predictions: Sequence[scoring.Prediction],
) -> None:
    """Bind every submitted diagnostic context to its request and canonical source ranges."""
    derived = run.derived
    if set(derived.contexts) != set(derived.requests):
        raise FormatError("a diagnostic run has an unbound context list")
    counts: Counter = Counter()
    for event in found.events_of("asked"):
        key = event.get("item_id"), event.get("tier")
        if not all(isinstance(value, str) for value in key):
            raise FormatError("a diagnostic request is missing its question or tier")
        counts[key] += 1
        indexed = (*key, counts[key])
        if indexed not in derived.requests:
            continue
        if derived.requests[indexed] != event.get("request_sha256"):
            raise FormatError("the diagnostic context belongs to another recorded request")
    for item_id, tier, index in derived.requests:
        if index > counts[item_id, tier]:
            raise FormatError("the diagnostic context has no recorded question request")
        derived.diagnostic_parts(diagnostic, world, item_id, tier, mode, index)
    for prediction in predictions:
        if (prediction.item_id, prediction.tier, 1) not in derived.requests:
            raise FormatError("a diagnostic prediction has no verified context")
    for row in _read_reasks(run):
        key = row.get("item_id"), row.get("tier"), row.get("ask_index")
        if type(key[2]) is not int or key not in derived.requests:
            raise FormatError("a diagnostic reask has no verified context")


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


def _task_calls(rows: Sequence[Mapping]) -> Iterable[tuple[tuple[str, str], Mapping]]:
    """(문항, 칸)과 그 과제 구간의 호출."""
    tier_of = {(r["clock_id"], r["segment_seq"]): r["tier"]
               for r in rows if r["row_type"] == "segment"}  # fmt: skip
    for row in rows:
        if row["row_type"] == "call" and row["segment"] == "task":
            yield (row["item_or_piece_id"], tier_of[row["clock_id"], row["segment_seq"]]), row


def _read_reasks(run: Run) -> list[Mapping]:
    try:
        reasks, _ = read_objects(run.path / REASKS_NAME)
    except FileNotFoundError:
        return []
    return reasks


def _first_task_calls(
    task_calls: Sequence[tuple[tuple[str, str], Mapping]],
    events: Sequence[Mapping],
    reasks: Sequence[Mapping],
) -> Iterable[tuple[tuple[str, str], Mapping]]:
    """물은 차례가 적혀 있거나 한 번만 물은 옛 기록의 첫 호출."""
    indexed = any("ask_index" in row and not row["probe"] for _, row in task_calls)
    asked_count = Counter(
        (event.get("item_id"), event.get("tier")) for event in events if event.get("event") == "asked"
    )
    reasked = {(row.get("item_id"), row.get("tier")) for row in reasks}
    reasked.update(
        (event.get("item_id"), event.get("tier"))
        for event in events
        if event.get("event") == "unavailable"
        and type(index := event.get("ask_index")) is int and index >= 2
    )
    for key, row in task_calls:
        if row["probe"]:
            continue
        index = row.get("ask_index")
        if type(index) is int and index == 1:
            yield key, row
        elif index is None and not indexed and asked_count[key] <= 1 and key not in reasked:
            yield key, row


def _request_hashes(parts: Mapping) -> list[tuple[str, str | None]]:
    """요청 하나가 남기는 원시 줄마다의 (`prompt_sha256`, `continuation_sha256`)."""
    if "prompt" in parts:
        return [(sha256_hex(parts["prompt"].encode()), None)]
    return [
        (sha256_hex(parts[context].encode()), sha256_hex(text.encode()))
        for context in ("context", "prior_context")
        for text in parts["continuations"]
    ]


def _loglik_value(line: Mapping) -> tuple[float, int] | None:
    total, count = line.get("ll_sum"), line.get("n_tokens")
    if type(total) in (int, float) and type(count) is int:
        return total, count
    return None


def _arm_answer(
    parts: Mapping,
    prediction: scoring.Prediction,
    calls: Sequence[tuple[Mapping, Mapping]],
) -> bool:
    if "prompt" in parts:
        if any(row["call_kind"] != "generate" for row, _ in calls):
            return False
        first = [line.get("text") for row, line in calls if row["retry_index"] == 0]
        retries = [line for row, line in calls if row["retry_index"] > 0]
        if (
            first != [prediction.raw_text]
            or tuple(r.get("text") for r in retries) != prediction.retry_texts
        ):
            return False
        if not retries:
            return True
        expected = sha256_hex(render_retry(parts["prompt"], prediction.raw_text).encode())
        return all(line.get("prompt_sha256") == expected for line in retries)

    first = [(row, line) for row, line in calls if row["retry_index"] == 0]
    options = sorted(prediction.logprobs_by_option, key=lambda entry: entry["option_index"])
    if len(first) != 2 * len(options) or any(row["call_kind"] != "loglik" for row, _ in first):
        return False
    values = [_loglik_value(line) for _, line in first]
    return values == [
        (option[field], option["n_tokens"])
        for field in ("ll_cond_sum", "ll_prior_sum")
        for option in options
    ]


def _unrebuilt_pmi(
    question: Question,
    prediction: scoring.Prediction,
    calls: Sequence[tuple[Mapping, Mapping]],
) -> bool:
    """조건부 후보 값은 한 문맥에서 가져온다. 사전과 조건부는 같은 후보 글이어야 한다."""
    groups: dict[str, set[tuple[str, float, int]]] = {}
    for row, line in calls:
        if row["call_kind"] != "loglik":
            continue
        prompt, continuation = line.get("prompt_sha256"), line.get("continuation_sha256")
        value = _loglik_value(line)
        if (
            isinstance(prompt, str) and _SHA256.fullmatch(prompt)
            and isinstance(continuation, str) and value is not None
        ):
            groups.setdefault(prompt, set()).add((continuation, *value))
    prior = groups.pop(_PRIOR_SHA256, set())
    # 사전에서 값과 길이가 맞는 후보 글을 먼저 고른다.
    candidates = []
    for score in prediction.logprobs_by_option:
        option = question.options[score["option_index"]]
        n = score["n_tokens"]
        candidates.append([
            (digest, score["ll_cond_sum"], n)
            for text in (option, " " + option)
            if ((digest := sha256_hex(text.encode())), score["ll_prior_sum"], n) in prior
        ])
    return any(
        all(any(value in group for value in option) for option in candidates)
        for group in groups.values()
    )


def _unrebuilt_text(prediction: scoring.Prediction, calls: Sequence[tuple[Mapping, Mapping]]) -> bool:
    texts = {
        line["text"]
        for row, line in calls
        if row["call_kind"] == "generate" and isinstance(line.get("text"), str)
    }
    if prediction.ask_back_struct is not None:
        try:
            texts.add(render_askback(**prediction.ask_back_struct))
        except FormatError:
            pass  # 이 구조는 응답 틀로 만들 수 없으므로 원시 출력만 근거가 된다
    return all(text in texts for text in (prediction.raw_text, *prediction.retry_texts))


def _unavailable_matches(
    proofs: Sequence[Mapping],
    window: int,
    parts: Mapping | None,
    answer_reserve: int,
    *,
    run: Run,
    tokenizer: object | None,
    chat_template: bool | None,
    ask_index: int = 1,
) -> bool:
    """Match a declined ask to its exact request and runtime token measurement."""
    if len(proofs) != 1:
        return False
    proof = proofs[0]
    tokens, reserve, served_w = (proof.get(k) for k in ("tokens_in", "reserve_tokens", "served_w"))
    if (
        type(tokens) is not int or tokens < 0 or type(reserve) is not int or reserve < 0
        or type(served_w) is not int or served_w != window or tokens + reserve <= window
    ):
        return False
    digest = proof.get("text_sha256")
    prompt_bound = is_bm25_arm(run.arm) or run.arm == np0_arm.NAME or run.arm in DIAGNOSTIC_ARMS
    if not prompt_bound:
        if parts is None:
            return (
                reserve <= answer_reserve
                and isinstance(digest, str)
                and bool(_SHA256.fullmatch(digest))
            )
        text = parts["prompt"] if "prompt" in parts else parts["context"]
        return reserve == answer_reserve and digest == sha256_hex(text.encode())
    if parts is None:
        return False
    model = run.manifest["model"]
    sealed_template = model.get("chat_template_sha256")
    expected_template = sealed_template is not None
    if (
        proof.get("ask_index") != ask_index
        or type(chat_template) is not bool or chat_template != expected_template
        or tokenizer is None
        or getattr(tokenizer, "sha256", None) != model.get("tokenizer_sha256")
        or getattr(tokenizer, "chat_template_sha256", object()) != sealed_template
    ):
        return False
    text = parts["prompt"] if "prompt" in parts else parts["context"]
    if reserve != answer_reserve or digest != sha256_hex(text.encode()):
        return False
    try:
        count_prompt = getattr(tokenizer, "count_prompt")
        measured = count_prompt(text, chat_template=chat_template)
    except (AttributeError, FormatError, TypeError, ValueError, RuntimeError):
        return False
    return type(measured) is int and measured >= 0 and tokens == measured


def is_compact_arm(arm: str) -> bool:
    try:
        return arm_module(arm) is compact_arm
    except ContractError:
        return False


COMPACT_COUNTS = (
    "bundles_attempted", "first_attempts", "first_measured", "first_accepted", "retry_attempts",
    "retry_accepted", "accepted_after_retry_policy", "published", "failed_twice", "blank_outputs",
    "input_limit", "budget_interrupted", "other_interruptions", "raw_calls",
)


def _consume_spans(
    pending: tuple[compact_arm.Span, ...], spans: tuple[compact_arm.Span, ...],
) -> tuple[compact_arm.Span, ...]:
    """Consume a contiguous prefix of the pending source, preserving split-piece positions."""
    if len(spans) > len(pending) or spans[:-1] != pending[:len(spans) - 1]:
        raise FormatError("compact chunk skips or reorders source ranges")
    last, expected = spans[-1], pending[len(spans) - 1]
    if (
        last.root_id != expected.root_id or last.start != expected.start or last.end > expected.end
        or last.end < last.start or (last.start == last.end < expected.end)
    ):
        raise FormatError("compact chunk has an invalid source range")
    remaining = pending[len(spans):]
    if last.end < expected.end:
        remaining = (replace(expected, start=last.end), *remaining)
    return remaining


@dataclass
class _CompactReplay:
    run: Run
    found: Records
    world: World
    raw: Mapping[int, Mapping]
    made: dict[str, Mapping]
    count_plain: Callable[[str], int] | None
    count_prompt: Callable[[str], int] | None
    pieces: tuple[SourcePiece, ...] = ()
    state: compact_arm.CompactState = field(default_factory=compact_arm.CompactState)
    closed: bool = False
    last_row: int = 0
    used_calls: set[int] = field(default_factory=set)
    fed_rows: set[int] = field(default_factory=set)
    publications: set[str] = field(default_factory=set)
    counts: Counter = field(default_factory=Counter)

    def _source(self, method: str, source: Mapping) -> tuple[tuple[SourcePiece, ...], list[SourcePiece]]:
        if method == "end_feed" and not source:
            return self.pieces, []
        if method == "feed_piece" and set(source) == {"root_id"}:
            root = source["root_id"]
            piece = self.world.by_root.get(root)
            if piece is None or any(old.root_id == root for old in self.pieces):
                raise FormatError("compact feed needs a new source from the world")
            added = SourcePiece(root, self.run.rendering, piece.text, piece_id=piece.piece_id)
            return (*self.pieces, added), [added]
        if method == "retract_source" and set(source) == {"root_id"}:
            remaining = tuple(piece for piece in self.pieces if piece.root_id != source["root_id"])
            if remaining != self.pieces:
                return remaining, list(remaining)
        if method == "replace_source" and set(source) == {"root_id", "replaces", "text"}:
            for index, piece in enumerate(self.pieces):
                if piece.root_id == source["replaces"]:
                    root = root_id(piece.piece_id, source["text"])
                    if root == source["root_id"] and all(p.root_id != root for p in self.pieces):
                        replacement = replace(piece, root_id=root, text=source["text"])
                        remaining = (*self.pieces[:index], replacement, *self.pieces[index + 1:])
                        return remaining, list(remaining)
        raise FormatError("compact operation has an invalid source update")

    def _attempt(
        self, attempt: Mapping, previous: compact_arm.Summary | None, observations: str,
        calls, error: str | None,
    ) -> tuple[compact_arm.Summary | None, str | None]:
        retry = attempt["retry_index"]
        prior = previous.part if previous else None
        revision = (previous.revision if previous else 0) + 1
        if (attempt["previous"], attempt["previous_revision"], attempt["revision"]) != (
            prior and prior.publication, previous and previous.revision, revision,
        ):
            raise FormatError("compact chunk refers to the wrong previous summary revision")
        prompt = compact_arm.render_summary(prior.text if prior else "", observations, retry)
        prompt_hash = sha256_hex(prompt.encode())
        if attempt["prompt_sha256"] != prompt_hash:
            raise FormatError("compact prompt differs from the previous notes and source ranges")
        if self.count_plain is not None and self.count_plain(observations) != attempt["chunk_tokens"]:
            raise FormatError("compact chunk tokens differ after retokenization")
        tokens_in = attempt["prompt_tokens"]
        if self.count_prompt is not None and self.count_prompt(prompt) != tokens_in:
            raise FormatError("compact prompt tokens differ from the model tokenizer")
        outcome = attempt["outcome"]
        too_long = (
            tokens_in + compact_arm.SUMMARY_MAX_NEW_TOKENS > self.run.execution["harness"]["served_context_w"]
        )
        if too_long != (outcome == "input_limit"):
            raise FormatError("compact input limit differs from the measured prompt and generation reserve")

        measured = outcome in ("accepted", "over_limit", "blank")
        expected_fields = {"raw_tokens", "trimmed_tokens"} if measured else set()
        if outcome == "accepted":
            expected_fields.add("publication")
        if {"raw_tokens", "trimmed_tokens", "publication"} & attempt.keys() != expected_fields:
            raise FormatError("compact attempt has the wrong output fields for its outcome")
        self.counts["bundles_attempted"] += retry == 0
        self.counts["first_measured"] += retry == 0 and measured
        if outcome == "input_limit":
            self.counts["input_limit"] += 1
            return None, BAD_REQUEST
        call = next(calls, None)
        if call is not None:
            index = call["call_index"]
            raw = self.raw[index]
            if (
                raw.get("prompt_sha256") != prompt_hash or raw.get("retry_index", 0) != retry
                or call["retry_index"] != retry or call["tokens_in_logical"] != tokens_in
                or call["tokens_out"] > compact_arm.SUMMARY_MAX_NEW_TOKENS
            ):
                raise FormatError("compact attempt differs from its recorded generation")
            token_ids = raw.get("token_ids")
            if (
                not isinstance(raw.get("text"), str)
                or (token_ids is not None and (
                    not isinstance(token_ids, list) or len(token_ids) != call["tokens_out"]
                ))
            ):
                raise FormatError("compact raw output differs from its recorded generation")
            if outcome == "interrupted":
                raise FormatError("interrupted compact attempt has a completed raw generation")
            self.used_calls.add(index)
            self.counts["raw_calls"] += 1
            self.counts["retry_attempts" if retry else "first_attempts"] += 1
        if not measured:
            self.counts["budget_interrupted" if outcome == "budget" else "other_interruptions"] += 1
            return None, BUDGET_EXCEEDED if outcome == "budget" else (error or INTERNAL)
        if call is None or not isinstance(raw.get("text"), str) or call["tokens_out"] != attempt["raw_tokens"]:
            raise FormatError("compact output is missing its raw generation and token count")
        text, tokens = raw["text"].strip(), attempt["trimmed_tokens"]
        if self.count_plain is not None and self.count_plain(text) != tokens:
            raise FormatError("compact output tokens differ after trimming and retokenization")
        wanted = "blank" if not text else "over_limit" if tokens > compact_arm.SUMMARY_MAX_TOKENS else "accepted"
        if outcome != wanted or (not text and tokens):
            raise FormatError("compact output violates the summary acceptance rule")
        if outcome == "over_limit":
            self.counts["failed_twice"] += retry == 1
            return None, INTERNAL if retry else None
        if outcome == "blank":
            self.counts["blank_outputs"] += 1
            return None, INTERNAL

        publication = attempt["publication"]
        if publication in self.publications:
            raise FormatError("compact summary publication is reused")
        self.publications.add(publication)
        roots = tuple(dict.fromkeys((*(prior.root_ids if prior else ()), *(
            span["root_id"] for span in attempt["spans"]
        ))))
        if error is None:
            made = self.made.pop(publication, {})
            if (
                made.get("call_index") != index or made.get("trim") != "strip"
                or made.get("text") != text or made.get("text_sha256") != sha256_hex(text.encode())
                or made.get("root_ids") != list(roots)
            ):
                raise FormatError("compact summary has no matching derived publication")
            self.counts["published"] += 1
        self.counts["retry_accepted" if retry else "first_accepted"] += 1
        self.counts["accepted_after_retry_policy"] += 1
        return compact_arm.Summary(
            compact_arm.PublishedSummary(text, roots, publication=publication, trim="strip"),
            revision, tokens,
        ), None

    def operation(self, entry: Mapping, tiers: Mapping[tuple, str]) -> None:
        rows = self.found.rows
        start, stop = entry["row_start"], entry["row_stop"]
        if not self.last_row <= start <= stop <= len(rows):
            raise FormatError("compact operation has an invalid ledger range")
        self.last_row = stop
        method, error, tier = (entry[key] for key in ("method", "error", "tier"))
        calls = rows[start:stop]
        for call in calls:
            if (
                call["row_type"] != "call" or call["call_kind"] != "generate" or call["probe"]
                or call["segment"] != "feed" or tiers.get((call["clock_id"], call["segment_seq"])) != tier
            ):
                raise FormatError("compact attempts must be generate calls in their feed segment")
        if method == "feed_piece" and error is None:
            state = rows[stop] if stop < len(rows) else {}
            if (
                state.get("row_type") != "state" or state.get("segment") != "feed"
                or state.get("input_index") is None or state.get("root_id") != entry["source"].get("root_id")
                or tiers.get((state["clock_id"], state["segment_seq"])) != tier or stop in self.fed_rows
            ):
                raise FormatError("compact feed operation lacks its source ledger row")
            self.fed_rows.add(stop)

        pieces, added = self._source(method, entry["source"])
        if method == "feed_piece" and any(call["item_or_piece_id"] != added[0].piece_id for call in calls):
            raise FormatError("compact generation is attributed to another source piece")
        texts = {piece.root_id: piece.text for piece in pieces}
        state = compact_arm.CompactState() if method in ("retract_source", "replace_source") else self.state
        pending = (*state.tail, *(compact_arm.Span.whole(piece) for piece in added))
        if method == "end_feed":
            planned = [state.tail] if state.tail and state.temporary is None else []
        elif self.count_plain is not None:
            planned, tail = [], state.tail
            for piece in added:
                chunks, tail = compact_arm.pack_piece(tail, piece, texts, self.count_plain)
                planned.extend(chunks)
        else:
            planned = None

        attempts = iter(entry["attempts"])
        calls = iter(calls)
        committed, temporary = state.committed, state.temporary if method == "end_feed" else None
        terminal, seen = None, 0
        for first in attempts:
            spans = tuple(compact_arm.Span(**span) for span in first["spans"])
            kind = "temporary" if method == "end_feed" else "committed"
            if terminal or first["retry_index"] or first["kind"] != kind:
                raise FormatError("compact chunk starts with an unexpected attempt")
            if planned is not None and (seen == len(planned) or spans != planned[seen]):
                raise FormatError("compact chunk differs from the planned source ranges")
            seen += 1
            remaining = _consume_spans(pending, spans)
            observations = compact_arm.joined(spans, texts)
            summary, terminal = self._attempt(first, committed, observations, calls, error)
            if first["outcome"] == "over_limit":
                again = next(attempts, None)
                same = ("kind", "spans", "revision", "previous", "previous_revision", "chunk_tokens")
                if again is None or again["retry_index"] != 1 or any(again[key] != first[key] for key in same):
                    raise FormatError("compact chunk needs exactly one retry on the same input ranges")
                summary, terminal = self._attempt(again, committed, observations, calls, error)
            if summary is not None:
                if method == "end_feed":
                    temporary = summary
                else:
                    pending, committed = remaining, summary
        if next(calls, None) is not None:
            raise FormatError("compact operation has an unrecorded generation")
        if error == BUDGET_EXCEEDED and (
            not entry["attempts"] or entry["attempts"][-1]["outcome"] != "budget"
        ):
            raise FormatError("compact budget stop differs from its attempt outcome")
        if terminal != error:
            raise FormatError("compact attempt outcome differs from the operation error")
        if error is None:
            if planned is not None and seen != len(planned):
                raise FormatError("compact operation is missing a summary chunk")
            self.pieces, self.closed = pieces, method == "end_feed"
            self.state = compact_arm.CompactState(committed, pending, temporary)


def _compact_failure_candidate(event: Mapping) -> bool:
    if event.get("event") != "group-failed" or not isinstance(event.get("reason"), str):
        return False
    operation = event["reason"].partition(":")[0]
    return any(
        operation == method or operation.endswith(f" ({method})")
        for method in ("feed_piece", "end_feed", "retract_source", "replace_source")
    )


def _compact_failure_reason(event: Mapping) -> tuple[str, str] | None:
    if event.get("event") != "group-failed" or not isinstance(event.get("reason"), str):
        return None
    reason = event["reason"]
    operation, separator, detail = reason.partition(": ")
    if not separator or len(reason) > 240:
        return None
    method = {
        "experience_add (feed_piece)": "feed_piece",
        "end_feed": "end_feed",
        "source_retract (retract_source)": "retract_source",
        "source_replace (replace_source)": "replace_source",
    }.get(operation)
    normalized_detail = " ".join(detail.split())
    truncated_space = (
        len(reason) == 240 and detail.endswith(" ") and detail[:-1] == normalized_detail
    )
    if method is not None and normalized_detail and (detail == normalized_detail or truncated_space):
        return method, normalized_detail
    return None


def _check_feed_segment_events(
    found: Records, rows: Sequence[Mapping],
) -> None:
    event_pairs = []
    open_tier = None
    for event in found.events:
        kind, segment = event.get("event"), event.get("segment")
        if kind == "segment-open" and segment == "feed":
            tier = event.get("tier")
            if open_tier is not None or not isinstance(tier, str):
                raise FormatError("compact feed segment events do not match the ledger")
            open_tier = tier
        elif kind == "segment-close" and segment == "feed":
            tier, count = event.get("tier"), event.get("count")
            if open_tier is None or tier != open_tier or type(count) is not int:
                raise FormatError("compact feed segment events do not match the ledger")
            event_pairs.append((tier, count))
            open_tier = None
    if open_tier is not None:
        raise FormatError("compact feed segment events do not match the ledger")

    ledger_pairs = []
    for row in rows:
        if row.get("row_type") != "segment" or row.get("segment") != "feed":
            continue
        tier = row.get("tier")
        count = row.get("n_inputs")
        if not isinstance(tier, str) or type(count) is not int:
            raise FormatError("compact feed segment events do not match the ledger")
        ledger_pairs.append((tier, count))
    if event_pairs != ledger_pairs:
        raise FormatError("compact feed segment events do not match the ledger")


def _compact_operation_raw_calls(entry: Mapping, rows: Sequence[Mapping]) -> int | None:
    start, stop = entry["row_start"], entry["row_stop"]
    if not 0 <= start <= stop <= len(rows):
        return None
    return sum(row.get("row_type") == "call" for row in rows[start:stop])


def _compact_stopped_attempt_shape(
    entry: Mapping, outcome: str, raw_calls: int | None,
) -> bool:
    attempts = entry["attempts"]
    if not attempts or attempts[-1]["outcome"] != outcome:
        return False
    if any(attempt["outcome"] not in ("accepted", "over_limit") for attempt in attempts[:-1]):
        return False
    expected_calls = len(attempts) - 1 + (1 if outcome == "budget" else 0)
    return raw_calls == expected_calls


def _active_feed_tiers(events: Sequence[Mapping]) -> list[str | None]:
    active = None
    tiers = []
    for event in events:
        kind = event.get("event")
        if kind == "segment-open":
            active = event.get("tier") if event.get("segment") == "feed" else None
        elif kind in ("segment-close", "start", "resume", "suspend", "end"):
            active = None
        tiers.append(active)
    return tiers


def _compact_stop_reason_matches(
    entry: Mapping, detail: str, *, raw_calls: int | None = None,
) -> bool:
    attempts = entry["attempts"]
    if detail == "compact summary exceeds the served context":
        return bool(attempts) and attempts[-1]["outcome"] == "input_limit"
    if detail == "compact summary is empty":
        return bool(attempts) and attempts[-1]["outcome"] == "blank"
    if detail == "compact summary exceeded the token cap twice":
        return (
            len(attempts) >= 2
            and [attempt["retry_index"] for attempt in attempts[-2:]] == [0, 1]
            and [attempt["outcome"] for attempt in attempts[-2:]] == ["over_limit", "over_limit"]
        )
    if entry["version"] == 2 and detail == "compact generation was interrupted":
        return bool(attempts) and attempts[-1]["outcome"] == "interrupted"
    if entry["version"] == 1:
        return (
            entry["method"] in ("end_feed", "feed_piece")
            and entry["error"] is not None and entry["error"] != BUDGET_EXCEEDED
            and bool(detail)
            and _compact_stopped_attempt_shape(entry, "interrupted", raw_calls)
        )
    return False


def _check_compact_operation_markers(
    found: Records, operations: Sequence[Mapping], end_feed_markers: Mapping[int, Mapping],
) -> dict[int, Mapping]:
    modern = [entry for entry in operations if entry["version"] == 2]
    if [entry["version"] for entry in operations] != sorted(
        entry["version"] for entry in operations
    ):
        raise FormatError("legacy compact records must precede modern records")
    ordinary = [entry for entry in modern if entry["method"] != "end_feed"]
    markers = found.events_of("compact-operation")
    if len(markers) != len(ordinary):
        raise FormatError("compact operation records do not match operation markers")
    paired = {}
    for entry, event in zip(ordinary, markers):
        if (
            event.get("derived_sha256") != sha256_hex(json_bytes(entry))
            or event.get("reason") != entry["method"] or event.get("tier") != entry["tier"]
            or event.get("error_code") != entry["error"]
            or ("error_code" in event) != (entry["error"] is not None)
        ):
            raise FormatError("compact operation marker differs from its record")
        paired[id(entry)] = event
    for entry in modern:
        if entry["method"] != "end_feed":
            continue
        event = end_feed_markers.get(id(entry))
        if event is None or event.get("reason") != entry["method"]:
            raise FormatError("modern compact end_feed has no marked operation")
        if (
            event.get("error_code") != entry["error"]
            or ("error_code" in event) != (entry["error"] is not None)
        ):
            raise FormatError("compact end_feed marker differs from its record")
        paired[id(entry)] = event
    return paired


def _check_compact_end_feeds(
    found: Records, rows: Sequence[Mapping], tiers: Mapping[tuple, str], compact: Sequence[Mapping],
) -> None:
    operations = [entry for entry in compact if entry["kind"] == COMPACT_RECORD]
    _check_feed_segment_events(found, rows)
    end_feeds = [entry for entry in operations if entry["method"] == "end_feed"]
    markers = found.events_of("compact-end-feed")
    marked_start = len(end_feeds)
    marked_state_rows: dict[int, int] = {}
    end_feed_markers: dict[int, Mapping] = {}
    if markers:
        digests = [sha256_hex(json_bytes(entry)) for entry in end_feeds]
        marker_digests = [event.get("derived_sha256") for event in markers]
        marked_start = len(end_feeds) - len(markers)
        if (
            marked_start < 0 or marker_digests != digests[marked_start:]
            or any(
                event.get("tier") != entry["tier"]
                or type(count := event.get("count")) is not int
                or count not in (0, 1)
                or (count == 1 and entry["error"] is not None)
                or (entry["version"] == 2 and event.get("reason") != entry["method"])
                for event, entry in zip(markers, end_feeds[marked_start:])
            )
        ):
            raise FormatError("compact end_feed records do not match operation events")
        marked_state_rows = {
            id(entry): event["count"]
            for entry, event in zip(end_feeds[marked_start:], markers)
        }
        end_feed_markers = {
            id(entry): event for entry, event in zip(end_feeds[marked_start:], markers)
        }
    operation_markers = _check_compact_operation_markers(found, operations, end_feed_markers)
    event_positions = {id(event): position for position, event in enumerate(found.events)}
    active_feed_tiers = _active_feed_tiers(found.events)

    failures = [event for event in found.events if _compact_failure_candidate(event)]
    failed_entries = [
        entry for entry in operations
        if entry["error"] is not None and entry["error"] != BUDGET_EXCEEDED
    ]
    if len(failures) != len(failed_entries):
        raise FormatError("compact failures do not match operation events")
    failure_markers = {}
    for entry, event in zip(failed_entries, failures):
        parsed = _compact_failure_reason(event)
        if parsed is None:
            raise FormatError("compact outcome differs from its stop reason")
        method, detail = parsed
        if (
            entry["method"] != method or entry["tier"] != event.get("tier")
            or active_feed_tiers[event_positions[id(event)]] != entry["tier"]
            or entry["error"] != event.get("error_code")
            or not _compact_stop_reason_matches(
                entry, detail, raw_calls=_compact_operation_raw_calls(entry, rows),
            )
        ):
            raise FormatError("compact outcome differs from its stop reason")
        failure_markers[id(entry)] = event
    if failed_entries and failed_entries != operations[-1:]:
        raise FormatError("compact failed operation is not the final operation")
    if failed_entries:
        entry = failed_entries[-1]
        failure_position = event_positions[id(failure_markers[id(entry)])]
        marker = operation_markers.get(id(entry), end_feed_markers.get(id(entry)))
        for event in found.events[failure_position + 1 :]:
            if event is marker:
                continue
            kind = event.get("event")
            if kind in (
                "start", "resume", "suspend", "segment-open", "save", "restore",
                "asked", "ask-failed", "unavailable", "probed", "slept", "stored", "rebuild",
                "group-failed", "compact-operation", "compact-end-feed",
            ) or (
                event.get("segment") == "feed"
                and kind not in ("segment-close", "end", "state-mutated", "oracle-blocked", "budget-exceeded")
            ):
                raise FormatError("compact failure is followed by session work")
    modern = [entry for entry in operations if entry["version"] == 2]
    modern_positions = [event_positions[id(operation_markers[id(entry)])] for entry in modern]
    if any(left >= right for left, right in zip(modern_positions, modern_positions[1:])):
        raise FormatError("modern compact operation markers are out of order")
    first_modern = modern_positions[0] if modern_positions else len(found.events)
    if any(
        event_positions[id(failure_markers[id(entry)])] >= first_modern
        for entry in failed_entries if entry["version"] == 1
    ):
        raise FormatError("legacy compact failure markers extend past the legacy prefix")
    if any(
        event_positions[id(failure_markers[id(entry)])]
        >= event_positions[id(end_feed_markers[id(entry)])]
        for entry in failed_entries
        if entry["version"] == 1 and entry["method"] == "end_feed"
        and id(entry) in end_feed_markers
    ):
        raise FormatError("legacy compact failure markers follow their closure marker")
    if any(
        event_positions[id(end_feed_markers[id(entry)])] >= first_modern
        for entry in end_feeds
        if entry["version"] == 1 and id(entry) in end_feed_markers
    ):
        raise FormatError("legacy compact closure markers extend past the legacy prefix")
    tagged_budget_events = {
        position for position, event in enumerate(found.events)
        if event.get("event") == "budget-exceeded"
        and ("segment" in event or "count" in event)
    }
    if any(
        found.events[position].get("segment") != "feed"
        or type(found.events[position].get("count")) is not int
        or not isinstance(found.events[position].get("tier"), str)
        for position in tagged_budget_events
    ):
        raise FormatError("a compact budget marker has invalid row coordinates")
    last_budget_event = -1
    for operation_index, entry in enumerate(operations):
        if entry["version"] != 1 or entry["error"] != BUDGET_EXCEEDED:
            continue
        if not _compact_stopped_attempt_shape(
            entry, "budget", _compact_operation_raw_calls(entry, rows),
        ):
            raise FormatError("legacy compact budget stop has an invalid attempt shape")
        lower_bound = last_budget_event
        if entry["method"] == "end_feed" and id(entry) in end_feed_markers:
            boundary = event_positions[id(end_feed_markers[id(entry)])]
            legacy_match = lambda event: (
                event.get("tier") in (None, entry["tier"])
                and active_feed_tiers[event_positions[id(event)]] == entry["tier"]
            )
        elif entry["method"] == "feed_piece":
            if id(entry) != id(operations[-1]):
                raise FormatError("legacy feed_piece budget stop is not the final operation")
            prior_markers = [
                marker for previous in operations[:operation_index]
                for marker in (
                    end_feed_markers.get(id(previous)), failure_markers.get(id(previous)),
                )
                if marker is not None
            ]
            if prior_markers:
                lower_bound = max(
                    lower_bound, *(event_positions[id(marker)] for marker in prior_markers),
                )
            boundary = first_modern
            legacy_match = lambda event: (
                event.get("tier") is None
                and isinstance(event.get("reason"), str) and bool(event["reason"])
                and active_feed_tiers[event_positions[id(event)]] == entry["tier"]
            )
        else:
            raise FormatError("legacy compact budget stop has no operation marker")
        candidates = [
            position for position, event in enumerate(found.events)
            if lower_bound < position < boundary and position < first_modern
            and position not in tagged_budget_events
            and event.get("event") == "budget-exceeded"
            and legacy_match(event)
        ]
        if len(candidates) != 1:
            if entry["method"] == "feed_piece":
                raise FormatError("legacy compact budget stop has no distinct step budget event")
            raise FormatError("compact budget stop has no distinct preceding budget excess")
        last_budget_event = candidates[0]

    previous_modern = -1
    consumed_modern_budget: set[int] = set()
    for entry in modern:
        boundary = event_positions[id(operation_markers[id(entry)])]
        if entry["error"] == BUDGET_EXCEEDED:
            candidates = [
                position for position, event in enumerate(found.events)
                if previous_modern < position < boundary and last_budget_event < position
                and position in tagged_budget_events
                and event.get("event") == "budget-exceeded"
                and event.get("tier") == entry["tier"]
                and event.get("segment") == "feed"
                and event.get("count") == entry["row_stop"]
            ]
            if len(candidates) != 1:
                raise FormatError("compact budget stop has no distinct preceding budget excess")
            last_budget_event = candidates[0]
            consumed_modern_budget.add(candidates[0])
        elif entry["error"] is not None:
            failure_position = event_positions[id(failure_markers[id(entry)])]
            if not previous_modern < failure_position < boundary:
                raise FormatError("compact failure event is outside its operation marker range")
        previous_modern = boundary
    if consumed_modern_budget != tagged_budget_events:
        raise FormatError("compact budget markers do not match modern budget stops")

    budget_entries = [entry for entry in operations if entry["error"] == BUDGET_EXCEEDED]
    if budget_entries:
        if budget_entries != operations[-1:]:
            raise FormatError("compact budget stop is not the final operation")
        entry = budget_entries[-1]
        budget_position = last_budget_event
        if budget_position < 0:
            raise FormatError("compact budget stop has no matched budget event")
        marker = operation_markers.get(id(entry), end_feed_markers.get(id(entry)))
        for event in found.events[budget_position + 1:]:
            if event is marker:
                continue
            kind = event.get("event")
            if (
                (kind == "segment-close" and event.get("segment") == "feed")
                or kind in ("end", "state-mutated", "oracle-blocked")
            ):
                continue
            raise FormatError("compact budget stop is followed by session work")
        trailing_rows = rows[entry["row_stop"]:]
        if len(trailing_rows) > 1 or any(
            row.get("row_type") != "segment" or row.get("segment") != "feed"
            or tiers.get((row["clock_id"], row["segment_seq"])) != entry["tier"]
            for row in trailing_rows
        ):
            raise FormatError("compact budget stop is followed by ledger work")

    state_positions = {
        index: row for index, row in enumerate(rows)
        if row["row_type"] == "state" and row["segment"] == "feed" and row.get("input_index") is None
    }
    matched_positions: set[int] = set()
    for entry in operations:
        method = entry["method"]
        if entry["error"] is not None or method not in ("end_feed", "retract_source", "replace_source"):
            continue
        if method == "end_feed" and marked_state_rows.get(id(entry)) == 0:
            continue
        stop = entry["row_stop"]
        row = state_positions.get(stop)
        same_place = row is not None and tiers.get((row["clock_id"], row["segment_seq"])) == entry["tier"]
        if same_place:
            if stop in matched_positions:
                raise FormatError("compact operations share a feed state row")
            matched_positions.add(stop)
        elif method == "end_feed":
            raise FormatError("compact end_feed has no matching feed closure row")
        elif found.done is None or found.done["status"] != "INVALID" or not any(
            event.get("event") == "state-mutated" and event.get("tier") == entry["tier"]
            for event in found.events
        ):
            raise FormatError("compact source rebuild has no matching feed state row")

    external_rows = Counter(
        event.get("tier")
        for event in found.events
        if event.get("event") == "stored" and event.get("segment") == "feed"
    )
    external_rows.update(
        event.get("tier") for event in found.events
        if event.get("event") == "restore" and event.get("segment") == "feed"
    )
    remaining_rows = Counter()
    for position, row in state_positions.items():
        if position not in matched_positions:
            remaining_rows[tiers.get((row["clock_id"], row["segment_seq"]))] += 1
    if remaining_rows != external_rows:
        raise FormatError("compact feed state rows do not match store and restore events")


def compact_activity(
    run: Run, found: Records, world: World, *, count_plain: Callable[[str], int] | None = None,
    count_prompt: Callable[[str], int] | None = None,
) -> dict:
    """Replay compact publications and failures against the source, ledger, and raw output."""
    if found.rows is None:
        raise FormatError("compact evidence requires the run ledger")
    derived = run.derived
    lines, bad = read_objects(run.path / CALLS_NAME)
    raw, unpaired, wrong_count = _pair_raw_calls(lines, found.rows)
    if bad or unpaired or wrong_count:
        raise FormatError("compact raw calls do not match the ledger")
    made = {row.get("publication"): row for row in derived.made.values()}
    if None in made or len(made) != len(derived.made):
        raise FormatError("compact made texts need distinct publication references")
    replay = _CompactReplay(run, found, world, raw, dict(made), count_plain, count_prompt)
    tiers = {(row["clock_id"], row["segment_seq"]): row["tier"]
             for row in found.rows if row["row_type"] == "segment"}
    _check_compact_end_feeds(found, found.rows, tiers, derived.compact)
    asks, counts = {}, Counter()
    for event in found.events_of("asked"):
        key = event["item_id"], event["tier"]
        counts[key] += 1
        asks[(*key, counts[key])] = event.get("request_sha256")
    task_positions: dict[tuple, list[int]] = {}
    for pos, row in enumerate(found.rows):
        if row["row_type"] == "call" and row["segment"] == "task" and not row["probe"]:
            key = (row["item_or_piece_id"], tiers[row["clock_id"], row["segment_seq"]], row.get("ask_index"))
            task_positions.setdefault(key, []).append(pos)
    checkpoints, seen_checkpoints, contexts, rebuilt, errors = {}, [], [], [], []
    for entry in derived.compact:
        if entry["kind"] == COMPACT_RECORD:
            replay.operation(entry, tiers)
            if entry["error"] is not None:
                errors.append((entry["tier"], entry["error"]))
            elif entry["method"] in ("retract_source", "replace_source"):
                source = entry["source"]
                action = "source_retract" if entry["method"] == "retract_source" else "source_replace"
                rebuilt.append((action, entry["tier"], source.get("replaces", source["root_id"])))
        elif entry["kind"] == COMPACT_CHECKPOINT:
            action, key = entry["action"], entry["bundle_sha256"]
            if action == "save":
                checkpoints[key] = replay.pieces, replay.state, replay.closed
            elif key in checkpoints:
                replay.pieces, replay.state, replay.closed = checkpoints[key]
            else:
                raise FormatError("compact restore has no saved revision")
            seen_checkpoints.append((action, key))
        else:
            key = entry["item_id"], entry["tier"], entry["ask_index"]
            visible = replay.state.visible
            selected = [] if visible is None else [{"made": made[visible.part.publication]["index"]}]
            if not replay.closed or entry["parts"] != selected:
                raise FormatError("compact question does not refer to the current summary revision")
            stop = entry["row_stop"]
            positions = task_positions.get(key)
            if not replay.last_row <= stop < len(found.rows):
                raise FormatError("compact question context is out of order with its task calls")
            next_row = found.rows[stop]
            if (
                next_row["segment"] != "task" or tiers[next_row["clock_id"], next_row["segment_seq"]] != key[1]
                or (positions and (positions[0] < replay.last_row or positions[-1] + 1 != stop))
            ):
                raise FormatError("compact question context is out of order with its task calls")
            replay.last_row = stop
            question = world.question(key[0], run.sealed_mode)
            if asks.get(key) != entry["question_request_sha256"] or asks[key] != question_request_sha256(
                question, run.sealed_mode,
            ):
                raise FormatError("compact context is not bound to its recorded question")
            contexts.append(key)
    seen_contexts = set(contexts)
    if contexts != list(asks) or set(derived.contexts) != seen_contexts:
        # A budget cut or rejected question can leave an asked event without a context.
        failed = {(e.get("item_id"), e.get("tier")) for e in found.events_of("ask-failed")}
        missing = set(asks) - seen_contexts
        if found.events_of("budget-exceeded") and asks:
            last = next(reversed(asks))
            failed.add(last[:2])
        if (
            contexts != [key for key in asks if key in seen_contexts] or set(derived.contexts) != seen_contexts
            or any(key[:2] not in failed for key in missing)
        ):
            raise FormatError("compact question contexts do not match recorded requests")
    if seen_checkpoints != [(e["event"], e["bundle_sha256"]) for e in found.events
                            if e.get("event") in ("save", "restore")]:
        raise FormatError("compact checkpoint history does not match recorded save and restore events")
    if rebuilt != [(e.get("reason"), e.get("tier"), e.get("root_id")) for e in found.events_of("rebuild")]:
        raise FormatError("compact source changes do not match the recorded rebuilds")
    failed_groups = {(event.get("tier"), event.get("error_code")) for event in found.events_of("group-failed")}
    if any(pair not in failed_groups for pair in errors if pair[1] != BUDGET_EXCEEDED):
        raise FormatError("compact failure does not match the recorded group error")
    if any(error == BUDGET_EXCEEDED for _, error in errors) and not found.events_of("budget-exceeded"):
        raise FormatError("compact interruption has no recorded budget excess")
    if errors and (found.done is None or found.done["status"] != "INVALID"):
        raise FormatError("a failed compact operation requires DONE INVALID")
    if replay.fed_rows != {i for i, row in enumerate(found.rows)
                          if row["row_type"] == "state" and row["segment"] == "feed"
                          and row["input_index"] is not None}:
        raise FormatError("compact source replay is missing an operation")
    if replay.made or replay.used_calls != {row["call_index"] for row in found.rows
                                           if row["row_type"] == "call" and row["segment"] == "feed"}:
        raise FormatError("compact source replay is missing a summary chunk or publication")
    return {key: replay.counts[key] for key in COMPACT_COUNTS}


def is_bm25_arm(arm: str) -> bool:
    """Whether the registered implementation for `arm` is the canonical BM25 module."""
    try:
        module = arm_module(arm)
    except ContractError:
        return False
    return module is rag_arm and getattr(module, "CONTEXT_FROM_RECORDS", False) is True


def _rag_source_pieces(world: World, tier: str) -> tuple[SourcePiece, ...]:
    """Convert the learner-visible clean-world stream into adapter source pieces."""
    return tuple(
        SourcePiece.from_payload({
            "kind": world.rendering,
            "text": piece.text,
            "session": piece.session,
            "seq": piece.seq,
            "piece_id": piece.piece_id,
        })
        for piece in world.pieces(tier)
    )


def _rag_search_contexts(
    run: Run, found: Records, world: World, mode: str,
) -> tuple[dict[tuple[str, str, int], tuple[SourcePiece, ...]], dict | None]:
    """Independently replay every BM25 search and match its ordered derived record."""
    expected: dict[tuple[str, str, int], tuple[SourcePiece, ...]] = {}
    counts: Counter[tuple[str, str]] = Counter()
    indexes = {}
    allowed = {tier: set(world.item_ids(tier)) for tier in run.tiers}
    for event in found.events:
        if event.get("event") != "asked":
            continue
        item_id, tier = event.get("item_id"), event.get("tier")
        if (
            not isinstance(item_id, str) or not _ITEM_ID.fullmatch(item_id)
            or not isinstance(tier, str) or tier not in allowed
        ):
            raise FormatError("a recorded BM25 question has an invalid item or tier")
        if item_id not in allowed[tier]:
            return expected, {"kind": "asked", "item_id": item_id, "tier": tier}
        try:
            question = world.question(item_id, mode)
        except FormatError:
            return expected, {"kind": "asked", "item_id": item_id, "tier": tier}
        if event.get("request_sha256") != question_request_sha256(question, mode):
            return expected, {"kind": "asked", "item_id": item_id, "tier": tier}
        counts[item_id, tier] += 1
        ask_index = counts[item_id, tier]
        key = item_id, tier, ask_index
        if tier not in indexes:
            indexes[tier] = rag_arm.BM25Index(pieces=_rag_source_pieces(world, tier))
        selected = indexes[tier].select(question.question)
        references = [{"piece": piece.root_id} for piece in selected]
        if run.derived.contexts.get(key) != references:
            return expected, {"kind": "context", "item_id": item_id, "tier": tier}
        expected[key] = selected

    if run.derived.made or run.derived.requests:
        raise FormatError("a BM25 run contains generated or diagnostic context records")
    if set(run.derived.contexts) != set(expected):
        wrong = sorted(set(run.derived.contexts) ^ set(expected))
        if wrong:
            item_id, tier, _ = wrong[0]
            return expected, {"kind": "context", "item_id": item_id, "tier": tier}
    return expected, None


def question_activity(
    run: Run, found: Records, tiers: Sequence[str],
) -> dict[str, dict[str, int]] | None:
    """Count first logical BM25 questions after their search evidence has been checked.

    Reasks must also have a derived search row, but they do not add to the four first-ask
    counters. PMI's multiple rows and generation retries count as one answer request here;
    the existing model-call totals retain their own retry and row costs.
    """
    if not is_bm25_arm(run.arm):
        return None
    selected = tuple(tiers)
    counts: Counter[tuple[str, str]] = Counter()
    asked: dict[str, set[str]] = {tier: set() for tier in selected}
    for event in found.events:
        if event.get("event") != "asked":
            continue
        item_id, tier = event.get("item_id"), event.get("tier")
        if tier not in asked or not isinstance(item_id, str):
            continue
        counts[item_id, tier] += 1
        asked[tier].add(item_id)
    expected_searches = {
        (item_id, tier, index)
        for (item_id, tier), amount in counts.items()
        if tier in asked
        for index in range(1, amount + 1)
    }
    recorded_searches = {
        key for key in run.derived.contexts if key[1] in asked
    }
    if recorded_searches != expected_searches:
        raise FormatError("BM25 search evidence does not cover each question and reask")

    task_calls = list(_task_calls(found.rows or ()))
    first_calls = {
        key for key, _ in _first_task_calls(task_calls, found.events, _read_reasks(run))
        if key[1] in asked
    }
    unavailable_first = {
        (event.get("item_id"), event.get("tier"))
        for event in found.events
        if event.get("event") == "unavailable" and event.get("ask_index") == 1
        and event.get("tier") in asked
    }
    result = {}
    for tier in selected:
        first_asked = {(item_id, tier) for item_id in asked[tier]}
        first_searched = {
            (item_id, tier) for item_id in asked[tier]
            if (item_id, tier, 1) in recorded_searches
        }
        first_answered = {key for key in first_calls if key[1] == tier}
        first_unavailable = {key for key in unavailable_first if key[1] == tier}
        if (
            first_searched != first_asked
            or first_answered & first_unavailable
            or first_answered | first_unavailable != first_asked
        ):
            raise FormatError("BM25 question activity does not match its search and answer evidence")
        result[tier] = {
            "asked": len(first_asked),
            "searched": len(first_searched),
            "answer_calls": len(first_answered),
            "unavailable": len(first_unavailable),
        }
    return result


def _pair_raw_calls(
    lines: Sequence[Mapping], rows: Sequence[Mapping]
) -> tuple[dict[int, Mapping], set[int], bool]:
    """같은 위치에 같은 번호인 원시 줄, 짝이 어긋난 장부 호출, 개수 불일치."""
    call_rows = [row for row in rows if row["row_type"] == "call"]
    by_index: dict[int, Mapping] = {}
    unpaired = {row["call_index"] for row in call_rows[len(lines):]}
    for line, row in zip(lines, call_rows):
        index = row["call_index"]
        raw_index = line.get("call_index")
        if type(raw_index) is not int or raw_index != index:
            unpaired.add(index)
            continue
        by_index[index] = line
        if (
            line.get("call_kind") != row["call_kind"]
            or "item_or_piece_id" not in line
            or line.get("item_or_piece_id") != row["item_or_piece_id"]
        ):
            unpaired.add(index)
    return by_index, unpaired, len(lines) != len(call_rows)


def _check_context_reasks(
    run: Run,
    world: World,
    mode: str,
    chat_template: bool | None,
    tokenizer: object | None,
    contexts: Mapping[
        tuple[str, str, int], Sequence[SourcePiece | GeneratedText | DiagnosticPart],
    ],
    reasks: Sequence[Mapping],
    task_calls: Sequence[tuple[tuple[str, str], Mapping]],
    by_index: Mapping[int, Mapping],
    unavailable: Mapping[tuple[str, str, int], Sequence[Mapping]],
) -> dict | None:
    """Check repeated requests, including their raw calls or unavailable proofs."""
    expected = {key for key in contexts if key[2] > 1}
    seen: set[tuple[str, str, int]] = set()
    calls: dict[tuple[str, str, int], list[tuple[Mapping, Mapping]]] = {}
    for (item_id, tier), row in task_calls:
        if row.get("probe"):
            continue
        index = row.get("ask_index")
        if type(index) is not int or index < 1:
            return {"kind": "answer", "item_id": item_id, "tier": tier}
        key = item_id, tier, index
        calls.setdefault(key, []).append((row, by_index.get(row["call_index"], {})))
    for row in reasks:
        item_id, tier, index = row.get("item_id"), row.get("tier"), row.get("ask_index")
        key = item_id, tier, index
        if (
            not isinstance(item_id, str) or not isinstance(tier, str)
            or type(index) is not int or key not in expected or key in seen
        ):
            return {"kind": "answer", "item_id": item_id, "tier": tier}
        seen.add(key)
        question = world.question(item_id, mode)
        parts = request_parts(
            run.arm, contexts[key], question, mode, chat_template=chat_template,
        )
        attempt_calls = calls.get(key, ())
        attempt_proofs = unavailable.get(key, ())
        answer = row.get("answer")
        if not isinstance(answer, Mapping):
            return {"kind": "answer", "item_id": item_id, "tier": tier}
        declined = answer.get("response_kind") == "unavailable"
        if declined:
            if attempt_calls or not _unavailable_matches(
                attempt_proofs, run.execution["harness"]["served_context_w"], parts,
                arm_settings(run.arm, chat_template)["answer_reserve_tokens"],
                run=run, tokenizer=tokenizer, chat_template=chat_template, ask_index=index,
            ):
                return {"kind": "unavailable", "item_id": item_id, "tier": tier}
            continue
        if attempt_proofs:
            return {"kind": "unavailable", "item_id": item_id, "tier": tier}
        if not attempt_calls:
            return {"kind": "answer", "item_id": item_id, "tier": tier}
        prediction = scoring.Prediction(
            item_id=item_id,
            tier=tier,
            raw_text=answer.get("raw_text", ""),
            retry_texts=tuple(answer.get("retry_texts", ())),
            response_kind=answer.get("response_kind", "answer"),
            logprobs_by_option=answer.get("logprobs_by_option"),
            ask_back_struct=answer.get("ask_back_struct"),
        )
        expected_hashes = _request_hashes(parts)
        sent = [
            (line.get("prompt_sha256"), line.get("continuation_sha256"))
            for call, line in attempt_calls if call["retry_index"] == 0
        ]
        if sent != expected_hashes:
            return {"kind": "request", "item_id": item_id, "tier": tier}
        if not _arm_answer(parts, prediction, attempt_calls):
            return {"kind": "answer", "item_id": item_id, "tier": tier}
    if seen != expected:
        item_id, tier, _ = min(expected ^ seen)
        return {"kind": "answer", "item_id": item_id, "tier": tier}
    return None


def compare_questions(
    run: Run,
    found: Records,
    world: World,
    predictions: Sequence[scoring.Prediction],
    chat_template: bool | None,
    diagnostic: DiagnosticInput | None = None,
    *,
    tokenizer: object | None = None,
) -> dict | None:
    """첫 물음의 요청, 답과 불가의 근거. 처음 다른 자리나 None."""
    if _is_np0_run(run):
        return _compare_np0_questions(run, found, world, predictions, chat_template, tokenizer)
    mode = run.sealed_mode
    compact = is_compact_arm(run.arm)
    rag_contexts = None
    if is_bm25_arm(run.arm):
        if mode is None:
            return None
        rag_contexts, difference = _rag_search_contexts(run, found, world, mode)
        if difference is not None:
            return difference
    lines, bad_lines = read_objects(run.path / CALLS_NAME)
    by_index, unpaired, wrong_count = _pair_raw_calls(lines, found.rows)
    task_calls = list(_task_calls(found.rows))
    reasks = _read_reasks(run)
    first_calls: dict[tuple[str, str], list[tuple[Mapping, Mapping]]] = {}
    for key, row in _first_task_calls(task_calls, found.events, reasks):
        first_calls.setdefault(key, []).append((row, by_index.get(row["call_index"], {})))
    unpaired_items = {key for key, row in task_calls if row["call_index"] in unpaired}
    unindexed_items: set[tuple[str, str]] = set()
    indexed = False
    max_ask: dict[tuple[str, str], int] = {}

    def see_index(key: tuple[str, str], row: Mapping) -> None:
        if type(index := row.get("ask_index")) is int:
            max_ask[key] = max(max_ask.get(key, 0), index)

    for key, row in task_calls:
        if row["probe"]:
            continue
        see_index(key, row)
        if "ask_index" in row:
            indexed = True
        else:
            unindexed_items.add(key)
    failed: set[tuple[str, str]] = set()
    asked: dict[tuple[str, str], Mapping] = {}
    asked_count: Counter[tuple[str, str]] = Counter()
    unavailable: dict[tuple[str, str, int], list[Mapping]] = {}
    misplaced: set[tuple[str, str]] = set()
    for event in found.events:
        name = event.get("event")
        key = event.get("item_id"), event.get("tier")
        if name == "asked":
            asked_count[key] += 1
            asked.setdefault(key, event)
        elif name == "ask-failed":
            failed.add(key)
        elif name == "unavailable":
            see_index(key, event)
            index = event.get("ask_index")
            if type(index) is not int or index < 1 or asked_count[key] != index:
                misplaced.add(key)
                max_ask.setdefault(key, 0)
            else:
                unavailable.setdefault((*key, index), []).append(event)
    for reask in reasks:
        see_index((reask.get("item_id"), reask.get("tier")), reask)
    uncounted = {key for key, index in max_ask.items() if index > asked_count[key]}

    window = run.execution["harness"]["served_context_w"]
    reserve = MAX_NEW_TOKENS
    listed = None
    if run.in_arm_group:
        reserve = arm_settings(run.arm, chat_template)["answer_reserve_tokens"]
        if getattr(arm_module(run.arm), "CONTEXT_FROM_RECORDS", False) or diagnostic is not None:
            listed = run.derived
    if diagnostic is not None:
        listed = run.derived

    for prediction in predictions:
        item_id, tier = prediction.item_id, prediction.tier
        key = item_id, tier
        place = {"item_id": item_id, "tier": tier}
        if key in failed:  # 첫 요청의 글에서 나온 답인지를 알 수 없다
            return {"kind": "ask-failed", **place}
        question = world.question(item_id, mode)
        declined = prediction.response_kind == "unavailable"
        calls = first_calls.get(key, ())
        parts = None
        if run.in_arm_group:
            if diagnostic is not None:
                context = listed.diagnostic_parts(diagnostic, world, item_id, tier, mode)
            elif rag_contexts is not None:
                context = rag_contexts.get((item_id, tier, 1))
                if context is None:
                    return {"kind": "context", **place}
            else:
                context = world.pieces(tier) if listed is None else listed.parts_for(world, item_id, tier)
            if context is None:
                return {"kind": "context", **place}
            parts = request_parts(
                run.arm, context, question, mode, chat_template=chat_template
            )
            if not declined and (calls or key not in unindexed_items):
                # 짝이 없는 원시 줄은 답 대조에서 거부한다. 요청은 짝이 잡힌 번호의 hash를 본다.
                expected = _request_hashes(parts)
                sent = [
                    (line.get("prompt_sha256"), line.get("continuation_sha256")) if line else None
                    for row, line in calls if row["retry_index"] == 0
                ]
                if len(sent) != len(expected) or any(
                    actual is not None and actual != wanted for actual, wanted in zip(sent, expected)
                ):
                    return {"kind": "request", **place}
        event = asked.get(key, {})
        if key in uncounted or (
            (not run.in_arm_group or "request_sha256" in event)
            and event.get("request_sha256") != question_request_sha256(question, mode)
        ):
            return {"kind": "asked", **place}
        prompt_bound = rag_contexts is not None or compact or _is_np0_run(run) or run.is_diagnostic
        if declined and calls and prompt_bound:
            return {"kind": "unavailable", **place}
        if key in misplaced or (
            declined and not _unavailable_matches(
                unavailable.get((*key, 1), ()), window, parts, reserve,
                run=run, tokenizer=tokenizer, chat_template=chat_template,
            )
        ):
            return {"kind": "unavailable", **place}
        if not declined and unavailable.get((*key, 1)) and prompt_bound:
            return {"kind": "unavailable", **place}
        if key in unpaired_items:
            return {"kind": "answer", **place}
        if declined:
            continue
        if parts is not None:
            matches = _arm_answer(parts, prediction, calls)
        elif mode == "choice-pmi":
            matches = _unrebuilt_pmi(question, prediction, calls)
        else:
            matches = _unrebuilt_text(prediction, calls)
        if not matches:
            return {"kind": "answer", **place}

    contexts = rag_contexts
    if diagnostic is not None:
        contexts = {
            key: listed.diagnostic_parts(
                diagnostic, world, key[0], key[1], mode, ask_index=key[2],
            )
            for key in listed.requests
        }
    elif compact:
        contexts = {
            key: tuple(GeneratedText(listed.made[part["made"]]["text"]) for part in parts)
            for key, parts in listed.contexts.items()
        }
    if contexts is not None:
        if difference := _check_context_reasks(
            run, world, mode, chat_template, tokenizer, contexts, reasks,
            task_calls, by_index, unavailable,
        ):
            return difference

    for item_id, tier in max_ask:
        if not (isinstance(item_id, str) and _ITEM_ID.fullmatch(item_id) and tier in vocab.TIERS):
            continue
        key = item_id, tier
        if key in uncounted:
            return {"kind": "asked", "item_id": item_id, "tier": tier}
        if key in misplaced:
            return {"kind": "unavailable", "item_id": item_id, "tier": tier}
    mixed_indexes = indexed and bool(unindexed_items)
    if mixed_indexes and not (bad_lines or wrong_count or unpaired):
        for (item_id, tier), row in task_calls:
            if (
                "ask_index" not in row and not row["probe"]
                and isinstance(item_id, str) and _ITEM_ID.fullmatch(item_id) and tier in vocab.TIERS
            ):
                return {"kind": "answer", "item_id": item_id, "tier": tier}
    if bad_lines or wrong_count or unpaired or mixed_indexes:
        if predictions:
            first = predictions[0]
            return {"kind": "answer", "item_id": first.item_id, "tier": first.tier}
        for tier in run.tiers:
            if items := world.item_ids(tier):
                return {"kind": "answer", "item_id": items[0], "tier": tier}
    return None

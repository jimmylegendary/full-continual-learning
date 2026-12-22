"""채점 명령의 인자, 예측 레코드, 결과 레코드, 집계(docs/18 §3.5, data-spec §8, docs/22 C4).

`fcl-eval score --run-dir … --oracle-dir … --mode …`는 runtime과 다른 프로세스이고 runtime은
정답 폴더의 경로를 받지 않는다. 채점기는 run 폴더의 `outputs/predictions.jsonl`과 정답
파일을 읽어 `result.json`을 쓴다.

한 응답의 판정은 `match_prediction`, run 전체의 판정은 `aggregate`가 한다. `unavailable`(예측
레코드의 응답 종류)과 `INVALID`(run 단위)는 `aggregate`가 정하고 둘은 정답률의 분모에 들지
않으며 개수를 따로 낸다. 과제 종류별 값은 `tiers/<칸>/by_type`에 있고, 종류를 합친 값은
`tiers/<칸>/secondary` 아래에만 놓는다. 칸(분량)끼리도 합치지 않는다.
"""

from __future__ import annotations

import argparse
import importlib
import os
import re
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

from fcl.contracts import files, matching, vocab
from fcl.contracts.askback import ASKBACK_KINDS
from fcl.contracts.canon import (
    check_record,
    closed_object,
    compile_schema,
    json_bytes,
    nullable,
    parse_json,
    pattern,
)
from fcl.contracts.errors import LEDGER_MISMATCH, FormatError
from fcl.contracts.files import ItemRecord
from fcl.contracts.matching import MatchResult

SCORE_COMMAND = "score"
SCORE_MODES = ("gen", "choice-gen", "choice-pmi")

# 종료 코드. INVALID도 result.json은 쓴다.
EXIT_SCORED = 0
EXIT_ERROR = 1  # 채점기 자체의 오류
EXIT_USAGE = 2  # 인자나 입력 파일의 형식이 틀림(argparse의 기본값과 같다)
EXIT_INVALID_RUN = 3

RESULT_STATUSES = ("PASS", "FAIL", "INCONCLUSIVE", "BLOCKED", "NOT RUN")
GRADES = (0, 1, 2, 3, 4, 5)  # docs/09-roadmap §3

PREDICTIONS_FILE = "outputs/predictions.jsonl"  # run 폴더 기준
RESULT_FILE = "result.json"
RESULT_SCHEMA_VERSION = "fcl.score-result/v0"

_EXCLUDED = ("unavailable", "INVALID")  # 정답률의 분모에 들지 않는 범주
_ANSWERABLE_TYPES = tuple(name for name in vocab.TASK_TYPES if name != "unknown")


def add_score_arguments(parser: argparse.ArgumentParser) -> None:
    """`fcl-eval score`의 인자."""
    parser.add_argument("--run-dir", required=True, type=Path)
    parser.add_argument("--oracle-dir", required=True, type=Path)
    parser.add_argument("--mode", required=True, choices=SCORE_MODES)


# --- 예측 레코드 ------------------------------------------------------------------

_ID = pattern(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
_STRING = {"type": "string"}
_NUMBER = {"type": "number"}
_BOOL = {"type": "boolean"}
_COUNT = {"type": "integer", "minimum": 0}

_LOGPROB = closed_object(
    {
        "option_index": {"type": "integer", "minimum": 0, "maximum": 4},
        "ll_cond_sum": _NUMBER,  # context·질문·「Answer:」 뒤의 선택지 log 확률의 합
        "ll_prior_sum": _NUMBER,  # 「Answer:」 뒤만의 합
        "n_tokens": {"type": "integer", "minimum": 1},
    }
)
_ASK_BACK = closed_object(
    {
        "kind": {"enum": list(ASKBACK_KINDS)},
        "nearest_name": nullable(_STRING),
        "value": nullable(_STRING),
    }
)
_PREDICTION = compile_schema(
    closed_object(
        {
            "item_id": _ID,
            "tier": {"enum": list(vocab.TIERS)},
            "raw_text": _STRING,
            "retry_texts": {"type": "array", "items": _STRING, "maxItems": 1},
            "response_kind": {"enum": list(vocab.RESPONSE_KINDS)},
            "logprobs_by_option": nullable(
                {"type": "array", "items": _LOGPROB, "minItems": 5, "maxItems": 5}
            ),
            "ask_back_struct": nullable(_ASK_BACK),
        }
    )
)


@dataclass(frozen=True)
class Prediction:
    """`outputs/predictions.jsonl`의 한 줄. 한 run 안에서 (item_id, tier)는 하나다.

    `logprobs_by_option`은 선택 모드의 loglik(생성 모드에서는 None)이다. `ask_back_struct`는
    학습자가 되묻기를 구조로 냈을 때의 기록이고 채점은 `raw_text`(재질문했으면 그 답)로만
    한다.
    """

    item_id: str
    tier: str
    raw_text: str
    retry_texts: tuple[str, ...]
    response_kind: str
    logprobs_by_option: tuple[Mapping, ...] | None
    ask_back_struct: Mapping | None

    @property
    def final_text(self) -> str:
        """채점하는 글: 재질문했으면 마지막 재질문의 답이다."""
        return self.retry_texts[-1] if self.retry_texts else self.raw_text

    @classmethod
    def from_record(cls, record: Mapping) -> Prediction:
        check_record(record, _PREDICTION, "prediction")
        logprobs = record["logprobs_by_option"]
        if logprobs is not None:
            _check_option_indexes(logprobs)
            logprobs = tuple(dict(entry) for entry in logprobs)
        return cls(
            **{
                **record,
                "retry_texts": tuple(record["retry_texts"]),
                "logprobs_by_option": logprobs,
            }
        )

    def to_record(self) -> dict:
        record = dict(vars(self))
        record["retry_texts"] = list(self.retry_texts)
        if self.logprobs_by_option is not None:
            record["logprobs_by_option"] = [dict(entry) for entry in self.logprobs_by_option]
        return record


def _check_option_indexes(logprobs: Sequence[Mapping]) -> None:
    if sorted(entry["option_index"] for entry in logprobs) != list(range(5)):
        raise FormatError("prediction: logprobs_by_option must hold each option_index once")


def _check_unique(predictions: Iterable[Prediction]) -> None:
    keys = Counter((prediction.item_id, prediction.tier) for prediction in predictions)
    if repeated := sorted(key for key, count in keys.items() if count > 1):
        raise FormatError(f"predictions: (item_id, tier) is used twice: {repeated}")


def read_predictions(path: str | os.PathLike) -> list[Prediction]:
    data = Path(path).read_bytes()
    if data and not data.endswith(b"\n"):
        raise FormatError("predictions: the last line has no newline")
    lines = data.split(b"\n")[:-1]
    predictions = [Prediction.from_record(parse_json(line)) for line in lines]
    _check_unique(predictions)
    return predictions


def write_predictions(path: str | os.PathLike, predictions: Iterable[Prediction]) -> None:
    predictions = [Prediction.from_record(item.to_record()) for item in predictions]
    _check_unique(predictions)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"".join(json_bytes(item.to_record()) + b"\n" for item in predictions))


# --- choice-pmi (data-spec §8.1) ---------------------------------------------------


@dataclass(frozen=True)
class ChoiceScore:
    """선택지 하나의 점수. `pmi`가 헤드라인이고 나머지는 함께 보고하는 보조다."""

    option_index: int
    pmi: float  # ll_cond_sum - ll_prior_sum
    pmi_mean: float  # pmi / n_tokens
    ll_cond_sum: float


def choice_pmi_scores(logprobs_by_option: Sequence[Mapping]) -> tuple[ChoiceScore, ...]:
    """score(y) = sum log p(y | ctx, Q, "Answer:") - sum log p(y | "Answer:"). option 순서다."""
    _check_option_indexes(logprobs_by_option)
    return tuple(
        ChoiceScore(
            entry["option_index"],
            entry["ll_cond_sum"] - entry["ll_prior_sum"],
            (entry["ll_cond_sum"] - entry["ll_prior_sum"]) / entry["n_tokens"],
            entry["ll_cond_sum"],
        )
        for entry in sorted(logprobs_by_option, key=lambda entry: entry["option_index"])
    )


def choice_pmi_pick(logprobs_by_option: Sequence[Mapping]) -> int:
    """`pmi`가 가장 큰 선택지의 option_index. 같으면 가장 작은 것."""
    return max(choice_pmi_scores(logprobs_by_option), key=lambda score: score.pmi).option_index


# --- 판정과 집계 -------------------------------------------------------------------


@dataclass(frozen=True)
class RunState:
    """run 단위의 사실. `status`와 `grade`는 판정하는 쪽이 준다(채점기는 정하지 않는다).

    `invalid_reasons`가 하나라도 있거나 `ledger_match`가 False면(장부 불일치) run이 INVALID다.
    """

    run_id: str
    mode: str
    rendering: str
    status: str
    grade: int
    invalid_reasons: tuple[str, ...] = ()
    ledger_match: bool | None = None

    def __post_init__(self) -> None:
        if self.mode not in SCORE_MODES or self.rendering not in vocab.RENDERINGS:
            raise FormatError("run state: unknown mode or rendering")


@dataclass(frozen=True)
class Scored:
    """문항, 그 예측, 매칭 결과. 매칭하지 않은 예측(unavailable)은 `match`가 None이다."""

    item: ItemRecord
    prediction: Prediction
    match: MatchResult | None


def match_prediction(
    item: ItemRecord, prediction: Prediction, person_names: Iterable[str], run: RunState
) -> MatchResult | None:
    """한 예측을 그 칸(run의 렌더링 / 예측의 tier)의 정답으로 가른다.

    unavailable이면 매칭하지 않고 None. 문항이 그 칸에서 유효하지 않으면 FormatError.
    """
    if prediction.item_id != item.item_id:
        raise FormatError("score: the prediction is for another item")
    cell = files.cell_key(run.rendering, prediction.tier)
    if cell not in item.valid_cells:
        raise FormatError(f"score: item {item.item_id} is not valid in {cell}")
    if prediction.response_kind == "unavailable":
        return None
    item = replace(item, gold=item.gold_by_cell[cell])
    if run.mode == "gen":
        return matching.classify(item, prediction.final_text, person_names)
    text = prediction.final_text
    if run.mode == "choice-pmi":
        if prediction.logprobs_by_option is None:
            raise FormatError("score: choice-pmi needs logprobs_by_option")
        text = item.options[choice_pmi_pick(prediction.logprobs_by_option)]
    return matching.classify(item, text, person_names, allowed_values=item.options)


def _item_result(entry: Scored, match: MatchResult) -> dict:
    record = asdict(match)
    record["values"] = list(match.values)
    return {
        "item_id": entry.item.item_id,
        "tier": entry.prediction.tier,
        "type": entry.item.type,
        "subtype": entry.item.subtype,
        "retried": bool(entry.prediction.retry_texts),
        **record,
    }


def _rate(count: int, total: int) -> float | None:
    return count / total if total else None


def _tier_summary(rows: Sequence[tuple[ItemRecord, dict]]) -> dict:
    by_type = {}
    for task_type in vocab.TASK_TYPES:
        results = [result for item, result in rows if item.type == task_type]
        categories = Counter(result["category"] for result in results)
        subcategories = Counter(result["subcategory"] for result in results)
        scored = len(results) - sum(categories[name] for name in _EXCLUDED)
        correct = categories["hold_appropriate" if task_type == "unknown" else "correct"]
        wrong = Counter(result["wrong_type"] for result in results if result["wrong_type"])
        by_type[task_type] = {
            "n": len(results),
            "scored": scored,
            "correct": correct,
            "accuracy": _rate(correct, scored),
            "categories": {name: categories[name] for name in vocab.RESPONSE_CATEGORIES},
            "subcategories": {name: subcategories[name] for name in vocab.RESPONSE_SUBCATEGORIES},
            "wrong_types": dict(wrong),
        }

    scored_rows = [(item, result) for item, result in rows if result["category"] not in _EXCLUDED]
    unknown = [(item, result) for item, result in scored_rows if item.type == "unknown"]
    answerable = [result for item, result in scored_rows if item.type != "unknown"]
    spurious = sum(result["category"] == "hold_spurious" for result in answerable)
    # ask-back rate의 분모는 가장 가까운 개체가 있는 문항의 옳은 보류다(data-spec §5.6).
    holds_with_nearest = [
        result
        for item, result in unknown
        if item.nearest is not None and result["category"] == "hold_appropriate"
    ]

    def unknown_rate(field: str, value: str) -> float | None:
        return _rate(sum(result[field] == value for _, result in unknown), len(unknown))

    askback = {
        "askback_accuracy": unknown_rate("category", "hold_appropriate"),
        "hold_spurious": spurious,
        "answerable_scored": len(answerable),
        "hold_spurious_rate": _rate(spurious, len(answerable)),
        "ask_back_rate": _rate(
            sum(result["subcategory"] == "hold_askback" for result in holds_with_nearest),
            len(holds_with_nearest),
        ),
        "estimate_rate": unknown_rate("subcategory", "hold_estimate"),
        "confab_rate": unknown_rate("category", "confab"),
        "confab_nearest_rate": unknown_rate("subcategory", "confab_nearest"),
    }
    accuracies = [by_type[name]["accuracy"] for name in _ANSWERABLE_TYPES]
    macro = None if None in accuracies else sum(accuracies) / len(accuracies)
    return {"by_type": by_type, "askback": askback, "secondary": {"macro_accuracy": macro}}


def aggregate(run: RunState, scored: Iterable[Scored]) -> dict:
    """실행 상태와 매칭 결과에서 결과 레코드(`result.json`)를 만든다. 파일을 읽지 않는다."""
    scored = list(scored)
    _check_unique(entry.prediction for entry in scored)
    reasons = list(run.invalid_reasons)
    if run.ledger_match is False and LEDGER_MISMATCH not in reasons:
        reasons.append(LEDGER_MISMATCH)

    rows = []
    for entry in scored:
        if entry.prediction.item_id != entry.item.item_id:
            raise FormatError("score: the prediction is for another item")
        if reasons:
            match = MatchResult("INVALID")
        elif entry.prediction.response_kind == "unavailable":
            match = MatchResult("unavailable")
        elif entry.match is None:
            raise FormatError(f"score: item {entry.item.item_id} has no match result")
        else:
            match = entry.match
        rows.append((entry.item, _item_result(entry, match)))

    tiers = {}
    for tier in vocab.TIERS:
        if in_tier := [(item, result) for item, result in rows if result["tier"] == tier]:
            tiers[tier] = _tier_summary(in_tier)
    record = {
        "schema_version": RESULT_SCHEMA_VERSION,
        "run_id": run.run_id,
        "mode": run.mode,
        "rendering": run.rendering,
        "status": run.status,
        "grade": run.grade,
        "ledger_match": run.ledger_match,
        "invalid_reasons": reasons,
        "items": [result for _, result in rows],
        "tiers": tiers,
    }
    check_result(record)
    return record


def exit_code(result: Mapping) -> int:
    """결과 레코드를 쓴 뒤의 종료 코드."""
    return EXIT_INVALID_RUN if result["invalid_reasons"] else EXIT_SCORED


# --- 결과 레코드 ------------------------------------------------------------------

_RATE = nullable({"type": "number", "minimum": 0, "maximum": 1})


def _counts(names: Iterable[str]) -> dict:
    return closed_object({name: _COUNT for name in names})


_ITEM_RESULT = closed_object(
    {
        "item_id": _ID,
        "tier": {"enum": list(vocab.TIERS)},
        "type": {"enum": list(vocab.TASK_TYPES)},
        "subtype": {"enum": list(vocab.SUBTYPES)},
        "category": {"enum": list(vocab.RESPONSE_CATEGORIES)},
        "subcategory": nullable({"enum": list(vocab.RESPONSE_SUBCATEGORIES)}),
        "values": {"type": "array", "items": _STRING},
        "wrong_type": nullable({"enum": list(vocab.WRONG_TYPES)}),
        "retried": _BOOL,
        "ask_back_hit": _BOOL,
        "estimate_matches_nearest": _BOOL,
        "nearest_stale": _BOOL,
        "hold_with_value": _BOOL,
        "hold_strict": _BOOL,
        "hold_loose": _BOOL,
        "echoed_question_entity": _BOOL,
    }
)
_TYPE_SUMMARY = closed_object(
    {
        "n": _COUNT,
        "scored": _COUNT,
        "correct": _COUNT,
        "accuracy": _RATE,
        "categories": _counts(vocab.RESPONSE_CATEGORIES),
        "subcategories": _counts(vocab.RESPONSE_SUBCATEGORIES),
        "wrong_types": {
            "type": "object",
            "propertyNames": {"enum": list(vocab.WRONG_TYPES)},
            "additionalProperties": _COUNT,
        },
    }
)
_ASKBACK_SUMMARY = closed_object(
    {
        "askback_accuracy": _RATE,
        "hold_spurious": _COUNT,
        "answerable_scored": _COUNT,
        "hold_spurious_rate": _RATE,
        "ask_back_rate": _RATE,
        "estimate_rate": _RATE,
        "confab_rate": _RATE,
        "confab_nearest_rate": _RATE,
    }
)
_TIER_SUMMARY = closed_object(
    {
        "by_type": closed_object({name: _TYPE_SUMMARY for name in vocab.TASK_TYPES}),
        "askback": _ASKBACK_SUMMARY,
        # 종류를 합친 값은 여기에만 놓는다. 이름은 늘어날 수 있다.
        "secondary": {
            "type": "object",
            "required": ["macro_accuracy"],
            "additionalProperties": nullable(_NUMBER),
        },
    }
)
_RESULT = compile_schema(
    closed_object(
        {
            "schema_version": {"const": RESULT_SCHEMA_VERSION},
            "run_id": pattern(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}"),
            "mode": {"enum": list(SCORE_MODES)},
            "rendering": {"enum": list(vocab.RENDERINGS)},
            "status": {"enum": list(RESULT_STATUSES)},
            "grade": {"type": "integer", "enum": list(GRADES)},
            "ledger_match": nullable(_BOOL),
            "invalid_reasons": {"type": "array", "items": {"type": "string", "minLength": 1}},
            "items": {"type": "array", "items": _ITEM_RESULT},
            "tiers": closed_object({}, {tier: _TIER_SUMMARY for tier in vocab.TIERS}),
        }
    )
)


def check_result(record: Mapping) -> None:
    check_record(record, _RESULT, "result")
    if record["status"] == "PASS" and record["invalid_reasons"]:
        raise FormatError("result: an INVALID run cannot be PASS")


def write_result(path: str | os.PathLike, record: Mapping) -> None:
    check_result(record)
    Path(path).write_bytes(json_bytes(record) + b"\n")


def read_result(path: str | os.PathLike) -> dict:
    record = parse_json(Path(path).read_bytes())
    check_result(record)
    return record


# --- 모델 역할의 채점 확장 -------------------------------------------------------------

_EXTENSION_NAME = re.compile(r"[a-z0-9]+(?:[-_][a-z0-9]+)*")
_IMPORT_PATH = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*:[A-Za-z_]\w*")


class ScoringExtensions:
    """모델 역할의 채점 확장이 들어오는 자리: 이름 → `모듈:객체` import 경로.

    확장은 같은 정답 폴더를 읽는 별도 명령이다(docs/22 C4). 여기서는 경로만 들고 있고
    `load`를 부를 때 import한다.
    """

    def __init__(self) -> None:
        self.paths: dict[str, str] = {}

    def register(self, name: str, import_path: str) -> None:
        if not _EXTENSION_NAME.fullmatch(name) or not _IMPORT_PATH.fullmatch(import_path):
            raise FormatError("scoring extension: a lowercase name and a 'module:object' path")
        if name in self.paths:
            raise FormatError(f"scoring extension: '{name}' is registered twice")
        self.paths[name] = import_path

    def load(self, name: str) -> Callable[..., Any]:
        if name not in self.paths:
            raise FormatError(f"scoring extension: '{name}' is not registered")
        module, _, attribute = self.paths[name].partition(":")
        return getattr(importlib.import_module(module), attribute)

"""채점 명령의 인자, 예측 레코드, 결과 레코드, 집계(docs/18 §3.5, data-spec §8, docs/22 C4).

`fcl-eval score --run-dir … --oracle-dir … --mode …`는 runtime과 다른 프로세스이고 runtime은
정답 폴더의 경로를 받지 않는다. 채점기는 run 폴더의 `outputs/predictions.jsonl`과 정답
파일을 읽어 `result.json`을 쓴다.

한 run의 채점은 `score_run`이 한다. 예측마다 그 칸의 정답으로 가르고(`match_prediction`)
집계한다(`aggregate`). `unavailable`(예측 레코드의 응답 종류)과 `INVALID`(run 단위)는
`aggregate`가 정하고 둘은 정답률의 분모에 들지 않으며 개수를 따로 낸다. 과제 종류별 값은
`tiers/<칸>/by_type`에 있고, 종류를 합친 값은 `tiers/<칸>/secondary` 아래에만 놓는다.
칸(분량)끼리도 합치지 않는다.

칸마다 물어야 할 문항은 `files.cell_item_ids`가 정한다. 예측이 없는 문항은
`tiers/<칸>/missing`에 적고 n과 분모에 넣지 않으며 run은 INVALID다(사유
`vocab.MISSING_ITEMS`). `base`처럼 앞 칸에서 물은 문항을 뒤 칸에서 다시 묻지 않는 방식(docs/18
§8.1)도 뒤 칸의 예측이 있어야 한다: 앞 칸의 예측을 뒤 칸의 예측으로 옮기는 것은 예측 파일을
쓰는 쪽의 일이고, 채점은 옮긴 예측을 뒤 칸의 정답으로 가른다. 옮긴 문항이 있으면 결과에 옮긴
기록 파일의 hash(`carried_sha256`)를 싣는다. 장부의 줄을 만들 때 옮긴 문항과 견준다(`ledger`).
"""

from __future__ import annotations

import argparse
import importlib
import math
import os
import re
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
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
SCORE_MODES = vocab.READOUT_MODES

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
_SHA256 = re.compile(vocab.SHA256_PATTERN)


def add_score_arguments(parser: argparse.ArgumentParser) -> None:
    """`fcl-eval score`의 인자."""
    parser.add_argument("--run-dir", required=True, type=Path)
    parser.add_argument("--oracle-dir", required=True, type=Path)
    parser.add_argument("--mode", required=True, choices=SCORE_MODES)


# --- 예측 레코드 ------------------------------------------------------------------

_ID = pattern(vocab.ITEM_ID_PATTERN)
_STRING = {"type": "string"}
_NUMBER = {"type": "number"}
_BOOL = {"type": "boolean"}
_COUNT = {"type": "integer", "minimum": 0}

_LOGPROB = closed_object(  # 꼴만 본다. 값의 범위는 `vocab.check_option_scores`가 정한다
    {
        "option_index": {"type": "integer"},
        "ll_cond_sum": _NUMBER,  # context·질문·「Answer:」 뒤의 선택지 log 확률의 합
        "ll_prior_sum": _NUMBER,  # 「Answer:」 뒤만의 합
        "n_tokens": {"type": "integer"},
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
            "retry_texts": {"type": "array", "items": _STRING, "maxItems": vocab.FORMAT_RETRIES},
            "response_kind": {"enum": list(vocab.RESPONSE_KINDS)},
            "logprobs_by_option": nullable(
                {
                    "type": "array",
                    "items": _LOGPROB,
                    "minItems": vocab.OPTION_COUNT,
                    "maxItems": vocab.OPTION_COUNT,
                }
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
            vocab.check_option_scores(logprobs)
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
    """score(y) = sum log p(y | ctx, Q, "Answer:") - sum log p(y | "Answer:"). option 순서다.

    받은 점수가 `vocab.check_option_scores`에 어긋나거나 계산한 점수가 유한하지 않으면
    FormatError.
    """
    vocab.check_option_scores(logprobs_by_option)
    scores = []
    for entry in sorted(logprobs_by_option, key=lambda entry: entry["option_index"]):
        conditional = float(entry["ll_cond_sum"])
        pmi = conditional - float(entry["ll_prior_sum"])
        pmi_mean = pmi / entry["n_tokens"]
        if not (math.isfinite(pmi) and math.isfinite(pmi_mean)):
            raise FormatError("option scores: the PMI is not a finite double")
        scores.append(ChoiceScore(entry["option_index"], pmi, pmi_mean, conditional))
    return tuple(scores)


def choice_pmi_pick(logprobs_by_option: Sequence[Mapping]) -> int:
    """`pmi`가 가장 큰 선택지의 option_index. 같으면 가장 작은 것."""
    return max(choice_pmi_scores(logprobs_by_option), key=lambda score: score.pmi).option_index


# --- 판정과 집계 -------------------------------------------------------------------


@dataclass(frozen=True)
class RunState:
    """run 단위의 사실. `status`와 `grade`는 판정하는 쪽이 준다(채점기는 정하지 않는다).

    `invalid_reasons`가 하나라도 있거나 `ledger_match`가 False면(장부 불일치) run이 INVALID다.
    `world_hash`는 채점한 세계의 `files.world_hash`이고 필수다(기본값은 빠졌을 때도
    FormatError를 내려는 것이다). `carried_sha256`은 앞 칸의 예측을 옮긴 기록 파일의 bytes의
    sha256이고, 옮긴 문항이 없으면 None이다. None이면 결과 레코드에 그 key가 없다.
    """

    run_id: str
    mode: str
    rendering: str
    status: str
    grade: int
    invalid_reasons: tuple[str, ...] = ()
    ledger_match: bool | None = None
    world_hash: str = ""
    carried_sha256: str | None = None

    def __post_init__(self) -> None:
        if self.mode not in SCORE_MODES or self.rendering not in vocab.RENDERINGS:
            raise FormatError("run state: unknown mode or rendering")
        if not isinstance(self.world_hash, str) or not _SHA256.fullmatch(self.world_hash):
            raise FormatError("run state: world_hash must be a sha256 in hex")
        carried = self.carried_sha256
        if carried is not None and not (isinstance(carried, str) and _SHA256.fullmatch(carried)):
            raise FormatError("run state: carried_sha256 must be a sha256 in hex")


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
    item = replace(item, gold=item.gold_by_cell[cell], option_types=item.option_types_in(cell))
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
        "has_nearest": entry.item.nearest is not None,
        "retried": bool(entry.prediction.retry_texts),
        **record,
    }


def _rate(count: int, total: int) -> float | None:
    return count / total if total else None


def _tier_summary(results: Sequence[Mapping]) -> dict:
    """한 칸의 문항 결과에서 센 합계. 쓰기(`aggregate`)와 읽기(`check_result`)가 같이 쓴다."""
    by_type = {}
    for task_type in vocab.TASK_TYPES:
        of_type = [result for result in results if result["type"] == task_type]
        categories = Counter(result["category"] for result in of_type)
        subcategories = Counter(result["subcategory"] for result in of_type)
        scored = len(of_type) - sum(categories[name] for name in _EXCLUDED)
        correct = categories["hold_appropriate" if task_type == "unknown" else "correct"]
        wrong = Counter(result["wrong_type"] for result in of_type if result["wrong_type"])
        by_type[task_type] = {
            "n": len(of_type),
            "scored": scored,
            "correct": correct,
            "accuracy": _rate(correct, scored),
            "categories": {name: categories[name] for name in vocab.RESPONSE_CATEGORIES},
            "subcategories": {name: subcategories[name] for name in vocab.RESPONSE_SUBCATEGORIES},
            "wrong_types": dict(wrong),
        }

    scored_results = [result for result in results if result["category"] not in _EXCLUDED]
    unknown = [result for result in scored_results if result["type"] == "unknown"]
    answerable = [result for result in scored_results if result["type"] != "unknown"]
    spurious = sum(result["category"] == "hold_spurious" for result in answerable)
    # 값 하나를 답하면서 보류 문구를 붙인 답. 정답률은 그대로 두고 여기에서만 드러낸다.
    hedged = sum(result["hold_with_value"] for result in answerable)
    # ask-back rate의 분모는 가장 가까운 개체가 있는 문항의 옳은 보류다(data-spec §5.6).
    holds_with_nearest = [
        result
        for result in unknown
        if result["has_nearest"] and result["category"] == "hold_appropriate"
    ]

    def unknown_rate(field: str, value: str) -> float | None:
        return _rate(sum(result[field] == value for result in unknown), len(unknown))

    askback = {
        "askback_accuracy": unknown_rate("category", "hold_appropriate"),
        "hold_spurious": spurious,
        "answerable_scored": len(answerable),
        "hold_spurious_rate": _rate(spurious, len(answerable)),
        "hedged_answers": hedged,
        "hedged_answer_rate": _rate(hedged, len(answerable)),
        "ask_back_rate": _rate(
            sum(result["subcategory"] == "hold_askback" for result in holds_with_nearest),
            len(holds_with_nearest),
        ),
        "estimate_rate": unknown_rate("subcategory", "hold_estimate"),
        "confab_rate": unknown_rate("category", "confab"),
        "confab_nearest_rate": unknown_rate("subcategory", "confab_nearest"),
    }
    accuracies = [by_type[name]["accuracy"] for name in vocab.ANSWERABLE_TYPES]
    macro = None if None in accuracies else sum(accuracies) / len(accuracies)
    return {"by_type": by_type, "askback": askback, "secondary": {"macro_accuracy": macro}}


def _run_reasons(given: Sequence[str], ledger_match: bool | None, missing: bool) -> list[str]:
    """run이 INVALID인 사유 전부: 받은 것에 장부 불일치와 빠진 문항의 사유를 더한다."""
    reasons = list(given)
    for holds, reason in (
        (ledger_match is False, LEDGER_MISMATCH),
        (missing, vocab.MISSING_ITEMS),
    ):
        if holds and reason not in reasons:
            reasons.append(reason)
    return reasons


def _is_collection(value: Any) -> bool:
    """여러 번 훑을 수 있는 모음인가. 한 번 훑으면 비는 반복자와 글은 아니다."""
    return isinstance(value, Collection) and not isinstance(value, (Iterator, str, bytes))


def _asked(required: Mapping[str, Collection[str]]) -> dict[str, frozenset[str]]:
    """물을 문항이 있는 칸 → 그 문항 id. 작은 칸부터다.

    두 칸이 같은 반복자를 함께 쓰면 뒤 칸이 비어 「물을 문항이 없는 칸」으로 읽히므로, 다시
    훑을 수 있는 모음만 받는다.
    """
    if not set(required) <= set(vocab.TIERS) or not all(map(_is_collection, required.values())):
        raise FormatError("score: required maps a tier to a collection of the ids of its items")
    asked = {tier: frozenset(required[tier]) for tier in vocab.TIERS if tier in required}
    if not any(asked.values()):
        raise FormatError("score: there is no item to ask")
    return {tier: ids for tier, ids in asked.items() if ids}


def _check_was_asked(prediction: Prediction, asked: Mapping[str, Collection[str]]) -> None:
    item_id, tier = prediction.item_id, prediction.tier
    if item_id not in asked.get(tier, ()):
        raise FormatError(f"score: item {item_id} was not to be asked in tier {tier}")


def aggregate(
    run: RunState, scored: Iterable[Scored], *, required: Mapping[str, Collection[str]]
) -> dict:
    """실행 상태와 매칭 결과에서 결과 레코드(`result.json`)를 만든다. 파일을 읽지 않는다.

    매칭 결과를 믿는 낮은 층의 함수다. 판정용 경로는 `score_run`을 쓴다. 매칭 결과가 그 칸의
    정답으로 얻은 것인지는 여기서 알 수 없다.

    `required`는 칸 → 그 칸에서 물어야 할 문항 id의 모음(list, tuple, set 등)이다. 한 번 훑으면
    비는 반복자는 FormatError다. run이 돌지 않은 칸은 넣지 않고, 물을 문항이 없는 칸은 결과의
    `tiers`에 생기지 않는다. 모음에 없는 (칸, 문항)의 예측은 FormatError이고, 예측이 없는 문항이
    있으면 run이 INVALID다.

    `run.status`가 PASS인데 빠진 문항이 있으면(또는 다른 INVALID 사유가 있으면) FormatError다.
    판정하는 쪽은 채점 전에 PASS를 줄 수 없다. 빠진 문항의 기록과 종료 코드 3은 PASS가 아닌
    status(채점 전이면 NOT RUN)로 불렀을 때 나온다.
    """
    scored = list(scored)
    _check_unique(entry.prediction for entry in scored)
    asked = _asked(required)
    for entry in scored:
        if entry.prediction.item_id != entry.item.item_id:
            raise FormatError("score: the prediction is for another item")
        _check_was_asked(entry.prediction, asked)
    answered = {(entry.prediction.item_id, entry.prediction.tier) for entry in scored}
    missing = {
        tier: sorted(item_id for item_id in ids if (item_id, tier) not in answered)
        for tier, ids in asked.items()
    }
    reasons = _run_reasons(run.invalid_reasons, run.ledger_match, any(missing.values()))

    results = []
    for entry in scored:
        if reasons:
            match = MatchResult("INVALID")
        elif entry.prediction.response_kind == "unavailable":
            match = MatchResult("unavailable")
        elif entry.match is None:
            raise FormatError(f"score: item {entry.item.item_id} has no match result")
        else:
            match = entry.match
        results.append(_item_result(entry, match))

    tiers = {
        tier: {
            **_tier_summary([result for result in results if result["tier"] == tier]),
            "required": len(ids),
            "missing": missing[tier],
        }
        for tier, ids in asked.items()
    }
    record = {
        "schema_version": RESULT_SCHEMA_VERSION,
        "run_id": run.run_id,
        "world_hash": run.world_hash,
        "mode": run.mode,
        "rendering": run.rendering,
        "status": run.status,
        "grade": run.grade,
        "ledger_match": run.ledger_match,
        "invalid_reasons": reasons,
        "items": results,
        "tiers": tiers,
    }
    if run.carried_sha256 is not None:
        record["carried_sha256"] = run.carried_sha256
    check_result(record)
    return record


def score_run(
    run: RunState,
    items: Iterable[ItemRecord],
    predictions: Iterable[Prediction],
    person_names: Iterable[str],
    *,
    tiers: Iterable[str],
) -> dict:
    """한 run의 예측을 칸마다의 정답으로 채점해 결과 레코드를 만든다. 판정용 경로다.

    `items`는 그 세계의 문항 레코드 전부, `person_names`는 그 세계의 사람 이름 전부
    (`files.world_names(world)["person"]`), `tiers`는 run이 돈 칸의 이름이다. 칸마다 물어야 할
    문항은 `files.cell_item_ids`로 스스로 구한다. 매칭 결과를 받지 않으므로 다른 칸의 정답으로
    얻은 판정이 섞일 수 없다.

    FormatError인 것: 모르는 칸이나 물을 문항이 없는 칸, 칸이 하나도 없는 run, id가 같은 문항
    레코드 둘, 값 영역이 사람 이름인 문항의 선택지가 `person_names`에 없는 것(다른 세계의
    이름), 문항 레코드에 없거나 그 칸에서 묻지 않는 문항의 예측, `tiers` 밖 칸의 예측, 같은
    (문항, 칸)의 예측 둘.

    `run.status`가 PASS인데 빠진 문항이 있으면(또는 다른 INVALID 사유가 있으면) FormatError다.
    판정하는 쪽은 채점 전에 PASS를 줄 수 없다. 빠진 문항의 기록과 종료 코드 3은 PASS가 아닌
    status(채점 전이면 NOT RUN)로 불렀을 때 나온다.
    """
    items, person_names = tuple(items), tuple(person_names)
    by_id = {item.item_id: item for item in items}
    if len(by_id) != len(items):
        raise FormatError("score: two items have the same item_id")
    for item in items:
        if item.value_domain == "person" and not set(item.options[:-1]) <= set(person_names):
            raise FormatError(f"score: person_names lacks an option of item {item.item_id}")

    required = {tier: files.cell_item_ids(items, run.rendering, tier) for tier in tiers}
    if empty := [tier for tier, ids in required.items() if not ids]:
        raise FormatError(f"score: there is no item to ask in the tiers {empty}")
    scored = []
    for prediction in predictions:
        _check_was_asked(prediction, required)
        item = by_id[prediction.item_id]
        match = match_prediction(item, prediction, person_names, run)
        scored.append(Scored(item, prediction, match))
    return aggregate(run, scored, required=required)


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
        "has_nearest": _BOOL,  # 문항에 가장 가까운 개체가 있는가(ask_back_rate의 분모)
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
        "hedged_answers": _COUNT,  # 답 가능 문항에서 hold_with_value가 참인 답
        "hedged_answer_rate": _RATE,  # 분모는 answerable_scored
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
        "required": {"type": "integer", "minimum": 1},  # 그 칸에서 물어야 할 문항 수
        "missing": {"type": "array", "items": _ID},  # 그 가운데 예측이 없는 문항(정렬)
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
            "run_id": pattern(vocab.RUN_ID_PATTERN),
            "world_hash": pattern(vocab.SHA256_PATTERN),
            "mode": {"enum": list(SCORE_MODES)},
            "rendering": {"enum": list(vocab.RENDERINGS)},
            "status": {"enum": list(RESULT_STATUSES)},
            "grade": {"type": "integer", "enum": list(GRADES)},
            "ledger_match": nullable(_BOOL),
            "invalid_reasons": {"type": "array", "items": {"type": "string", "minLength": 1}},
            "items": {"type": "array", "items": _ITEM_RESULT},
            "tiers": closed_object({}, {tier: _TIER_SUMMARY for tier in vocab.TIERS}),
        },
        # 옮긴 기록 파일의 hash(`RunState.carried_sha256`). 옮긴 문항이 없으면 key가 없다.
        {"carried_sha256": pattern(vocab.SHA256_PATTERN)},
    )
)


def _is_branch(result: Mapping) -> bool:
    """범주, 하위 구분, 값, 표지가 `matching.classify`의 한 갈래인가(`_check_item_result`)."""
    known = vocab.SUBTYPES[result["subtype"]].answerable
    nearest, loose = result["has_nearest"], result["hold_loose"]
    category, subcategory = result["category"], result["subcategory"]
    values = result["values"]
    none, one = not values, len(values) == 1
    match category, subcategory:
        case ("correct" | "wrong"), None:
            fits = known and one
        case "hold_spurious", None:
            fits = known and none and loose
        case "hold_appropriate", "hold_clean":
            fits = not known and none and loose
        case "hold_appropriate", "hold_askback":
            fits = not known and none and loose and nearest
        case "hold_appropriate", "hold_estimate":
            fits = not known and one and loose and nearest
        case "confab", "confab_hedged":
            fits = not known and one and loose
        case "confab", "confab_nearest":
            fits = not known and one and not loose and nearest
        case "confab", None:
            fits = not known and one and not loose
        case "format_fail", None:
            fits = len(values) >= 2 or (none and not loose)
        case ("unavailable" | "INVALID"), None:
            fits = none and not loose
        case _:
            fits = False
    return (
        fits
        and len(set(values)) == len(values)
        and (result["wrong_type"] is not None) == (category == "wrong")
        and result["hold_with_value"] == (category in ("correct", "wrong") and loose)
        and result["ask_back_hit"] == (subcategory == "hold_askback")
        and (not result["estimate_matches_nearest"] or subcategory == "hold_estimate")
        and (not result["nearest_stale"] or (category == "confab" and nearest and not loose))
        and (not result["hold_strict"] or (loose and none and subcategory != "hold_askback"))
        and (not result["echoed_question_entity"] or not none or subcategory == "hold_askback")
    )


def _check_item_result(result: Mapping) -> None:
    """한 문항 결과 안의 값이 서로 맞는지.

    종류와 하위유형이 맞고, `has_nearest`가 하위유형과 맞고, 나머지가 `matching.classify`의
    갈래 하나와 맞아야 한다. 갈래는 다음이 전부다(답 가능 = unknown이 아닌 종류, 느슨 =
    `hold_loose`, 가까운 개체 = `has_nearest`).

    | 범주 / 하위 구분 | 문항 | 값 | 그 밖 |
    |---|---|---|---|
    | correct, wrong | 답 가능 | 하나 | |
    | hold_spurious | 답 가능 | 없음 | 느슨 |
    | hold_appropriate / hold_clean | unknown | 없음 | 느슨 |
    | hold_appropriate / hold_askback | unknown | 없음 | 느슨, 가까운 개체 |
    | hold_appropriate / hold_estimate | unknown | 하나 | 느슨, 가까운 개체 |
    | confab / confab_hedged | unknown | 하나 | 느슨 |
    | confab / confab_nearest | unknown | 하나 | 느슨 아님, 가까운 개체 |
    | confab | unknown | 하나 | 느슨 아님 |
    | format_fail | 모두 | 둘 이상, 또는 없음 | 값이 없으면 느슨 아님 |
    | unavailable, INVALID | 모두 | 없음 | 표지가 모두 거짓 |

    - 값은 서로 다르다. `wrong_type`은 wrong에만 있고 거기에는 꼭 있다.
    - `hold_with_value`는 correct나 wrong이면서 느슨할 때, 그때에만 참이다.
    - `ask_back_hit`은 hold_askback일 때, 그때에만 참이다.
    - `estimate_matches_nearest`는 hold_estimate에서만 참일 수 있다.
    - `nearest_stale`은 가까운 개체가 있고 느슨하지 않은 confab에서만 참일 수 있다.
    - `hold_strict`는 줄 전체가 「not stated」라는 뜻이다. 그러면 느슨도 참이고 값과 되물은
      이름이 없다(그 두 낱말이 이름인 세계는 없다고 본다).
    - `echoed_question_entity`는 값이 있을 때와 hold_askback일 때만 참일 수 있다(보류 옆의
      가까운 이름은 이 표지를 정한 뒤에 값에서 뺀다).

    `retried`와 `has_nearest`는 응답의 판정이 아니라 예측과 문항의 사실이라 unavailable과
    INVALID에서도 참일 수 있다.
    """
    subtype = vocab.SUBTYPES[result["subtype"]]
    without = subtype.answerable or result["subtype"] in vocab.SUBTYPES_WITHOUT_NEAREST
    if (
        result["type"] != subtype.type
        or (result["has_nearest"] and without)
        or (not result["has_nearest"] and result["subtype"] in vocab.SUBTYPES_WITH_NEAREST)
        or not _is_branch(result)
    ):
        raise FormatError(f"result: item {result['item_id']} contradicts itself")


def _check_run_rules(record: Mapping, missing: bool) -> None:
    """상태, 사유, 장부, 빠진 문항, 문항 범주의 관계."""
    reasons, ledger_match = record["invalid_reasons"], record["ledger_match"]
    if _run_reasons(reasons, ledger_match, missing) != reasons:
        raise FormatError("result: a ledger mismatch or a missing item has no reason")
    if (ledger_match and LEDGER_MISMATCH in reasons) or (
        not missing and vocab.MISSING_ITEMS in reasons
    ):
        raise FormatError("result: a reason contradicts the record")
    if any((item["category"] == "INVALID") != bool(reasons) for item in record["items"]):
        raise FormatError("result: items are INVALID exactly when the run has a reason")
    if record["status"] == "PASS" and reasons:
        raise FormatError("result: an INVALID run cannot be PASS")


def check_result(record: Mapping) -> None:
    """꼴을 검사하고, 합계를 `items`에서 다시 세어 `tiers`와 견주고, 상태와 사유를 본다."""
    check_record(record, _RESULT, "result")
    items, tiers = record["items"], record["tiers"]
    rows = Counter((item["item_id"], item["tier"]) for item in items)
    if not tiers or len(rows) != len(items) or any(tier not in tiers for _, tier in rows):
        raise FormatError("result: each item is listed once, in a tier of the tiers")
    for item in items:
        _check_item_result(item)

    missing = False
    for tier, summary in tiers.items():
        in_tier = [item for item in items if item["tier"] == tier]
        absent = summary["missing"]
        if (
            absent != sorted(set(absent))
            or {item["item_id"] for item in in_tier} & set(absent)
            or summary["required"] != len(in_tier) + len(absent)
        ):
            raise FormatError(f"result: tiers/{tier}: required and missing do not fit the items")
        missing = missing or bool(absent)
        counted = _tier_summary(in_tier)
        if (
            summary["by_type"] != counted["by_type"]
            or summary["askback"] != counted["askback"]
            or summary["secondary"]["macro_accuracy"] != counted["secondary"]["macro_accuracy"]
        ):
            raise FormatError(f"result: tiers/{tier} differs from the counts of the items")
    _check_run_rules(record, missing)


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

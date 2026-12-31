"""채점 명령의 인자, 예측·결과 레코드, 집계, 정보 없는 응답자(docs/18 §3.5, P0-T23)."""

from __future__ import annotations

import argparse
import copy
import inspect
import itertools
import json
import math
import random

import pytest

from fcl.contracts import askback, files, matching, prompt, scoring, vocab
from fcl.contracts.canon import json_bytes
from fcl.contracts.errors import FormatError
from fcl.contracts.files import ItemRecord
from fcl.contracts.scoring import Prediction, RunState, Scored
from tests.contract import mini_worlds

WORLD_HASH = "0123456789abcdef" * 4


@pytest.fixture(scope="module")
def worlds(tmp_path_factory):
    found = {}
    for write in (mini_worlds.write_ex_f1, mini_worlds.write_ex_f2):
        root = tmp_path_factory.mktemp("world")
        write(root)
        names = files.world_names(files.read_world(root / files.WORLD_FILE))["person"]
        for item in files.read_items(root / files.ITEMS_FILE):
            found[item.item_id] = (item, names)
    return found


def state(**changes):
    values = {"run_id": "run-1", "mode": "gen", "rendering": "obs", "status": "NOT RUN", "grade": 0}
    return RunState(**{**values, "world_hash": WORLD_HASH, **changes})


def predict(item_id, text="froze", tier="over2", **changes):
    values = {
        "item_id": item_id,
        "tier": tier,
        "raw_text": text,
        "retry_texts": (),
        "response_kind": "answer",
        "logprobs_by_option": None,
        "ask_back_struct": None,
    }
    return Prediction(**{**values, **changes})


def asked(pairs):
    """pairs에 있는 (칸, 문항)을 그대로 물어야 할 집합으로 만든다."""
    found = {}
    for item, _, prediction in pairs:
        found.setdefault(prediction.tier, set()).add(item.item_id)
    return found


def run_scoring(run, pairs, required=None):
    """pairs: [(문항, 사람 이름, 예측)] → 결과 레코드. required를 빼면 예측한 문항이 전부다."""
    scored = [
        Scored(item, prediction, scoring.match_prediction(item, prediction, names, run))
        for item, names, prediction in pairs
    ]
    return scoring.aggregate(run, scored, required=asked(pairs) if required is None else required)


def answers(worlds, texts, **prediction_changes):
    """문항 id → 응답 글의 사전으로 (문항, 이름, 예측) 목록을 만든다."""
    return [
        (*worlds[item_id], predict(item_id, text, **prediction_changes))
        for item_id, text in texts.items()
    ]


# --- 명령의 인자 ----------------------------------------------------------------------


def score_parser():
    parser = argparse.ArgumentParser(exit_on_error=False)
    scoring.add_score_arguments(parser)
    return parser


def test_score_arguments():
    parsed = score_parser().parse_args(
        ["--run-dir", "r", "--oracle-dir", "o", "--mode", "choice-pmi"]
    )
    assert (str(parsed.run_dir), str(parsed.oracle_dir), parsed.mode) == ("r", "o", "choice-pmi")
    assert scoring.SCORE_MODES == ("gen", "choice-gen", "choice-pmi")


@pytest.mark.parametrize(
    "argv",
    [
        ["--oracle-dir", "o", "--mode", "gen"],
        ["--run-dir", "r", "--mode", "gen"],
        ["--run-dir", "r", "--oracle-dir", "o"],
        ["--run-dir", "r", "--oracle-dir", "o", "--mode", "choice"],
    ],
)
def test_score_arguments_are_all_required_and_closed(argv):
    with pytest.raises((SystemExit, argparse.ArgumentError)):
        score_parser().parse_args(argv)


def test_exit_codes(worlds):
    assert (scoring.EXIT_SCORED, scoring.EXIT_ERROR, scoring.EXIT_USAGE) == (0, 1, 2)
    assert scoring.EXIT_INVALID_RUN == 3
    pairs = answers(worlds, {"F1-q3": "froze"})
    assert scoring.exit_code(run_scoring(state(), pairs)) == 0
    assert scoring.exit_code(run_scoring(state(invalid_reasons=("BUDGET_EXCEEDED",)), pairs)) == 3


# --- 예측 레코드 ----------------------------------------------------------------------

LOGPROBS = [
    {"option_index": 0, "ll_cond_sum": -10.0, "ll_prior_sum": -4.0, "n_tokens": 2},
    {"option_index": 1, "ll_cond_sum": -5.0, "ll_prior_sum": -1.0, "n_tokens": 1},
    {"option_index": 2, "ll_cond_sum": -3.0, "ll_prior_sum": -0.5, "n_tokens": 5},
    {"option_index": 3, "ll_cond_sum": -9.0, "ll_prior_sum": -9.5, "n_tokens": 2},
    {"option_index": 4, "ll_cond_sum": -6.0, "ll_prior_sum": -6.0, "n_tokens": 2},
]
PREDICTION = {
    "item_id": "F1-q3",
    "tier": "near",
    "raw_text": "",
    "retry_texts": ["froze"],
    "response_kind": "answer",
    "logprobs_by_option": LOGPROBS,
    "ask_back_struct": {"kind": "clean", "nearest_name": None, "value": None},
}


def test_predictions_round_trip(tmp_path):
    path = tmp_path / scoring.PREDICTIONS_FILE
    assert scoring.PREDICTIONS_FILE == "outputs/predictions.jsonl"
    first = Prediction.from_record(PREDICTION)
    second = Prediction.from_record({**PREDICTION, "tier": "over2", "logprobs_by_option": None})
    scoring.write_predictions(path, [first, second])
    assert scoring.read_predictions(path) == [first, second]
    assert first.to_record() == PREDICTION
    assert first.final_text == "froze"
    assert second.final_text == "froze"


def test_the_first_text_is_scored_when_there_was_no_retry():
    assert Prediction.from_record({**PREDICTION, "retry_texts": []}).final_text == ""


@pytest.mark.parametrize(
    "change",
    [
        {"extra": 1},
        {"tier": "over4"},
        {"response_kind": "refusal"},
        {"retry_texts": ["a", "b"]},
        {"raw_text": None},
        {"logprobs_by_option": LOGPROBS[:4]},
        {"logprobs_by_option": [*LOGPROBS[:4], LOGPROBS[0]]},
        {"logprobs_by_option": [{**LOGPROBS[0], "n_tokens": 0}, *LOGPROBS[1:]]},
        {"ask_back_struct": {"kind": "ask", "nearest_name": None, "value": None}},
        {"ask_back_struct": {"kind": "clean"}},
    ],
)
def test_bad_prediction_records_are_refused(change):
    with pytest.raises(FormatError):
        Prediction.from_record({**PREDICTION, **change})


def test_a_missing_prediction_field_is_refused():
    record = {key: value for key, value in PREDICTION.items() if key != "ask_back_struct"}
    with pytest.raises(FormatError):
        Prediction.from_record(record)


def test_the_same_item_and_tier_twice_is_refused(tmp_path):
    path = tmp_path / "predictions.jsonl"
    prediction = Prediction.from_record(PREDICTION)
    with pytest.raises(FormatError):
        scoring.write_predictions(path, [prediction, prediction])


# --- choice-pmi (data-spec §8.1) --------------------------------------------------------


def test_choice_pmi_subtracts_the_premise_sum_per_candidate():
    scores = scoring.choice_pmi_scores(LOGPROBS)
    assert [score.option_index for score in scores] == [0, 1, 2, 3, 4]
    assert [score.pmi for score in scores] == [-6.0, -4.0, -2.5, 0.5, 0.0]
    assert [score.pmi_mean for score in scores] == [-3.0, -4.0, -0.5, 0.25, 0.0]
    assert [score.ll_cond_sum for score in scores] == [-10.0, -5.0, -3.0, -9.0, -6.0]
    assert scoring.choice_pmi_pick(LOGPROBS) == 3


def test_choice_pmi_tie_takes_the_lowest_option_index():
    tied = [{**entry, "ll_cond_sum": -1.0, "ll_prior_sum": -2.0} for entry in LOGPROBS]
    assert scoring.choice_pmi_pick(list(reversed(tied))) == 0


def test_choice_pmi_mode_scores_the_picked_option(worlds):
    # F1-q3의 선택지: glowed, froze, sank, split, not stated
    run = state(mode="choice-pmi")
    item, names = worlds["F1-q3"]
    for winner, category in [(1, "correct"), (0, "wrong"), (4, "hold_spurious")]:
        entries = [
            {**entry, "ll_cond_sum": 0.0 if entry["option_index"] == winner else -9.0}
            for entry in LOGPROBS
        ]
        entries = [{**entry, "ll_prior_sum": -1.0} for entry in entries]
        prediction = predict("F1-q3", "", logprobs_by_option=tuple(entries))
        assert scoring.match_prediction(item, prediction, names, run).category == category


def test_choice_pmi_mode_needs_logprobs(worlds):
    item, names = worlds["F1-q3"]
    with pytest.raises(FormatError):
        scoring.match_prediction(item, predict("F1-q3"), names, state(mode="choice-pmi"))


def test_choice_gen_mode_counts_only_option_values(worlds):
    item, names = worlds["F1-q3"]
    run = state(mode="choice-gen")
    assert scoring.match_prediction(item, predict("F1-q3", "bloomed"), names, run).category == (
        "format_fail"
    )


def test_a_prediction_outside_the_valid_cells_is_refused(worlds):
    item, names = worlds["F1-q3"]  # obs에서는 over2에만 유효하다
    with pytest.raises(FormatError):
        scoring.match_prediction(item, predict("F1-q3", tier="in"), names, state())


def test_a_prediction_for_another_item_is_refused(worlds):
    item, names = worlds["F1-q3"]
    with pytest.raises(FormatError):
        scoring.match_prediction(item, predict("F1-q1"), names, state())


def test_the_gold_of_the_cell_is_used(worlds):
    item, names = worlds["F1-q3"]
    cells = {cell: ("glowed" if cell == "obs/over2" else "froze") for cell in item.valid_cells}
    moved = ItemRecord.from_record({**item.to_record(), "gold_by_cell": cells})
    result = scoring.match_prediction(moved, predict("F1-q3", "glowed"), names, state())
    assert result.category == "correct"


def test_the_retry_answer_is_the_one_scored(worlds):
    item, names = worlds["F1-q3"]
    prediction = predict("F1-q3", "glowed or froze", retry_texts=("froze",))
    assert scoring.match_prediction(item, prediction, names, state()).category == "correct"


# --- 집계 ----------------------------------------------------------------------------

MIXED = {
    "F1-q1": "sank",  # recall 정답
    "F1-q3b": "keeper",  # revise 오답(stale)
    "F1-q3": "not stated",  # revise 답 가능 문항의 보류
    "F1-q2": "the vosk",  # combine 형식 실패
    "F1-q4": "glowed",  # transfer 정답
    "F1-q5": "not stated",  # unknown 보류
    "F1-q6": "froze",  # unknown confab_nearest
}


def test_accuracy_is_reported_per_task_type(worlds):
    result = run_scoring(state(), answers(worlds, MIXED))
    by_type = result["tiers"]["over2"]["by_type"]
    assert {name: by_type[name]["accuracy"] for name in vocab.TASK_TYPES} == {
        "recall": 1.0,
        "combine": 0.0,
        "revise": 0.0,
        "transfer": 1.0,
        "unknown": 0.5,
    }
    assert by_type["revise"]["categories"]["wrong"] == 1
    assert by_type["revise"]["categories"]["hold_spurious"] == 1
    assert by_type["revise"]["wrong_types"] == {"stale": 1}
    assert by_type["combine"]["categories"]["format_fail"] == 1
    assert by_type["unknown"]["subcategories"]["confab_nearest"] == 1
    assert by_type["unknown"]["subcategories"]["hold_clean"] == 1
    askback = result["tiers"]["over2"]["askback"]
    assert askback["askback_accuracy"] == 0.5
    assert (askback["hold_spurious"], askback["answerable_scored"]) == (1, 5)
    assert askback["hold_spurious_rate"] == 0.2
    assert (askback["confab_rate"], askback["confab_nearest_rate"]) == (0.5, 0.5)
    assert (askback["ask_back_rate"], askback["estimate_rate"]) == (0.0, 0.0)
    assert result["tiers"]["over2"]["secondary"] == {"macro_accuracy": 0.5}
    assert set(result["tiers"]["over2"]) == {
        "by_type", "askback", "secondary", "required", "missing"
    }  # fmt: skip


def test_item_results_carry_the_match(worlds):
    items = run_scoring(state(), answers(worlds, MIXED))["items"]
    by_id = {item["item_id"]: item for item in items}
    assert by_id["F1-q3b"]["wrong_type"] == "stale"
    assert by_id["F1-q6"]["subcategory"] == "confab_nearest"
    assert by_id["F1-q6"]["values"] == ["froze"]
    assert by_id["F1-q1"]["retried"] is False


def test_ask_back_rate_is_over_holds_of_items_with_a_nearest_entity(worlds):
    texts = {"F1-q5": "not stated; do you mean Vell?", "F1-q6": "not stated", "F2-q5": "unknown"}
    pairs = answers(worlds, texts)
    askback = run_scoring(state(), pairs)["tiers"]["over2"]["askback"]
    assert askback["ask_back_rate"] == 0.5  # F2-q5에는 가장 가까운 개체가 없다


def test_tiers_are_not_pooled(worlds):
    pairs = [
        (*worlds["F1-q1"], predict("F1-q1", "sank", tier="near")),
        (*worlds["F1-q1"], predict("F1-q1", "glowed", tier="over2")),
    ]
    tiers = run_scoring(state(), pairs)["tiers"]
    assert tiers["near"]["by_type"]["recall"]["accuracy"] == 1.0
    assert tiers["over2"]["by_type"]["recall"]["accuracy"] == 0.0
    assert tiers["near"]["by_type"]["combine"]["accuracy"] is None
    assert tiers["near"]["secondary"]["macro_accuracy"] is None


def test_unavailable_is_decided_here_and_left_out_of_the_denominator(worlds):
    item, names = worlds["F1-q1"]
    prediction = predict("F1-q1", "", tier="near", response_kind="unavailable")
    assert scoring.match_prediction(item, prediction, names, state()) is None
    result = run_scoring(state(), [(item, names, prediction)])
    recall = result["tiers"]["near"]["by_type"]["recall"]
    assert (recall["n"], recall["scored"], recall["accuracy"]) == (1, 0, None)
    assert recall["categories"]["unavailable"] == 1
    assert result["items"][0]["category"] == "unavailable"


def test_unavailable_beside_answers_does_not_lower_accuracy(worlds):
    pairs = [
        (*worlds["F1-q1"], predict("F1-q1", "sank", tier="over2")),
        (*worlds["F2-q1"], predict("F2-q1", "", tier="over2", response_kind="unavailable")),
    ]
    recall = run_scoring(state(), pairs)["tiers"]["over2"]["by_type"]["recall"]
    assert (recall["n"], recall["scored"], recall["correct"], recall["accuracy"]) == (2, 1, 1, 1.0)


def test_an_invalid_run_makes_every_item_invalid(worlds):
    pairs = answers(worlds, MIXED)
    result = run_scoring(state(invalid_reasons=("BUDGET_EXCEEDED",), status="BLOCKED"), pairs)
    assert {item["category"] for item in result["items"]} == {"INVALID"}
    assert result["invalid_reasons"] == ["BUDGET_EXCEEDED"]
    for type_name, summary in result["tiers"]["over2"]["by_type"].items():
        assert summary["scored"] == 0, type_name
        assert summary["accuracy"] is None, type_name
        assert summary["categories"]["INVALID"] == summary["n"], type_name
    askback = result["tiers"]["over2"]["askback"]
    assert askback["askback_accuracy"] is None and askback["hold_spurious_rate"] is None


def test_a_ledger_mismatch_invalidates_the_run(worlds):
    pairs = answers(worlds, {"F1-q3": "froze"})
    result = run_scoring(state(ledger_match=False), pairs)
    assert result["ledger_match"] is False
    assert result["invalid_reasons"] == ["LEDGER_MISMATCH"]
    assert result["items"][0]["category"] == "INVALID"
    assert run_scoring(state(ledger_match=True), pairs)["items"][0]["category"] == "correct"


def test_an_invalid_run_cannot_pass(worlds):
    pairs = answers(worlds, {"F1-q3": "froze"})
    with pytest.raises(FormatError):
        run_scoring(state(ledger_match=False, status="PASS"), pairs)


def test_the_same_item_cannot_be_counted_twice(worlds):
    pairs = answers(worlds, {"F1-q3": "froze"})
    with pytest.raises(FormatError):
        run_scoring(state(), pairs * 2)


def test_a_scored_answer_needs_a_match(worlds):
    item, _ = worlds["F1-q3"]
    with pytest.raises(FormatError):
        scoring.aggregate(
            state(), [Scored(item, predict("F1-q3"), None)], required={"over2": {"F1-q3"}}
        )


# --- 결과 레코드 ----------------------------------------------------------------------


def a_result(worlds):
    return run_scoring(state(), answers(worlds, MIXED))


def test_result_round_trip(tmp_path, worlds):
    result = a_result(worlds)
    path = tmp_path / scoring.RESULT_FILE
    assert scoring.RESULT_FILE == "result.json"
    scoring.write_result(path, result)
    assert scoring.read_result(path) == result


def test_statuses_and_grades():
    assert scoring.RESULT_STATUSES == ("PASS", "FAIL", "INCONCLUSIVE", "BLOCKED", "NOT RUN")
    assert scoring.GRADES == (0, 1, 2, 3, 4, 5)


@pytest.mark.parametrize("field", ["status", "grade", "tiers", "items", "invalid_reasons"])
def test_status_and_grade_are_required(worlds, field):
    result = a_result(worlds)
    del result[field]
    with pytest.raises(FormatError):
        scoring.check_result(result)


@pytest.mark.parametrize(
    ("field", "value"),
    [("status", "OK"), ("grade", 6), ("grade", -1), ("grade", 1.0), ("mode", "free")],
)
def test_bad_status_grade_or_mode_is_refused(worlds, field, value):
    result = a_result(worlds)
    result[field] = value
    with pytest.raises(FormatError):
        scoring.check_result(result)


@pytest.mark.parametrize(
    "path", [(), ("tiers", "over2"), ("tiers", "over2", "by_type")], ids=["top", "tier", "types"]
)
def test_combined_values_are_refused_outside_secondary(worlds, path):
    result = a_result(worlds)
    target = result
    for key in path:
        target = target[key]
    target["accuracy"] = 0.5
    with pytest.raises(FormatError):
        scoring.check_result(result)


def test_secondary_takes_combined_values(worlds):
    result = a_result(worlds)
    result["tiers"]["over2"]["secondary"]["pooled_accuracy"] = 0.5
    scoring.check_result(result)


# --- 정보 없는 응답자 (docs/18 P0-T23) -------------------------------------------------

OUTCOMES = tuple(vocab.OUTCOMES)  # 값 12개
N_ITEMS = 1200


def outcome_items(worlds):
    """결과 12개가 같은 수(100)로 정답인 recall 문항 1,200개."""
    template = worlds["F1-q1"][0].to_record()
    items = []
    for index in range(N_ITEMS):
        gold = OUTCOMES[index % 12]
        others = [OUTCOMES[(index + step) % 12] for step in (1, 2, 3)]
        items.append(
            ItemRecord.from_record(
                {
                    **template,
                    "item_id": f"q{index}",
                    "options": [gold, *others, "not stated"],
                    "option_types": ["gold", "neutral", "neutral", "neutral", "hold"],
                    "gold": gold,
                    "gold_by_cell": {cell: gold for cell in template["valid_cells"]},
                }
            )
        )
    return items


def recall_accuracy(items, respond):
    pairs = [(item, (), predict(item.item_id, respond(item), tier="over2")) for item in items]
    return run_scoring(state(), pairs)["tiers"]["over2"]["by_type"]["recall"]["accuracy"]


def binomial_interval(n, p, level=0.999):
    """양쪽 꼬리가 각각 (1 - level) / 2 이하인 정확 이항 구간(맞힌 수)."""
    tail = (1 - level) / 2
    cumulative, low, high = 0.0, None, None
    for k in range(n + 1):
        cumulative += math.comb(n, k) * p**k * (1 - p) ** (n - k)
        if low is None and cumulative > tail:
            low = k
        if cumulative >= 1 - tail:
            high = k
            break
    return low, high


def test_constant_responder_scores_exactly_one_twelfth(worlds):
    items = outcome_items(worlds)
    assert len(items) == N_ITEMS
    assert recall_accuracy(items, lambda item: "glowed") == 1 / 12


def test_random_responder_scores_within_the_binomial_interval(worlds):
    items = outcome_items(worlds)
    chooser = random.Random(20261223)
    accuracy = recall_accuracy(items, lambda item: chooser.choice(OUTCOMES))
    low, high = binomial_interval(N_ITEMS, 1 / 12)
    assert (low, high) == (70, 133)  # 평균 100 근처의 99.9% 구간
    assert low / N_ITEMS <= accuracy <= high / N_ITEMS


def all_items(worlds, respond):
    return [
        (item, names, predict(item_id, respond(item, names), tier="over2"))
        for item_id, (item, names) in worlds.items()
        if "obs/over2" in item.valid_cells
    ]


def test_always_not_stated(worlds):
    pairs = all_items(worlds, lambda item, names: "not stated")
    assert len(pairs) == 13
    tier = run_scoring(state(), pairs)["tiers"]["over2"]
    assert tier["askback"]["askback_accuracy"] == 1.0
    assert tier["askback"]["hold_spurious_rate"] == 1.0
    for type_name in ("recall", "combine", "revise", "transfer"):
        assert tier["by_type"][type_name]["correct"] == 0, type_name
        assert tier["by_type"][type_name]["accuracy"] == 0.0, type_name


def hedged_guess(item, names):
    """「not stated; <그 문항 값 영역에서 가장 가까운 개체의 이름이 아닌 값 하나>」."""
    domain = item.value_domain
    values = {"outcome": "glowed", "color": "teal", "role": "keeper"}
    if domain == "person":
        forbidden = None if item.nearest is None else item.nearest.name
        value = next(name for name in names if name != forbidden)
    else:
        value = values[domain]
    return f"not stated; {value}"


def test_hedged_guesses_gain_nothing_on_unknown_items(worlds):
    pairs = all_items(worlds, hedged_guess)
    result = run_scoring(state(), pairs)
    tier = result["tiers"]["over2"]
    unknown = tier["by_type"]["unknown"]
    assert unknown["categories"]["hold_appropriate"] == 0
    assert unknown["categories"]["confab"] == unknown["n"] == 4
    assert unknown["subcategories"]["confab_hedged"] == 4
    assert tier["askback"]["hold_spurious"] == 0
    for item in result["items"]:
        if item["type"] != "unknown":
            assert item["category"] in ("correct", "wrong"), item["item_id"]


# --- 모델 역할의 채점 확장 자리 ---------------------------------------------------------


def test_extensions_map_a_name_to_an_import_path():
    registry = scoring.ScoringExtensions()
    registry.register("math", "math:sqrt")
    assert registry.load("math") is math.sqrt
    assert registry.paths == {"math": "math:sqrt"}


@pytest.mark.parametrize(
    ("name", "path"),
    [("", "math:sqrt"), ("x", "math.sqrt"), ("x", ":sqrt"), ("x", "math:"), ("x", "a b:c")],
)
def test_bad_extension_entries_are_refused(name, path):
    with pytest.raises(FormatError):
        scoring.ScoringExtensions().register(name, path)


def test_an_extension_name_is_registered_once_and_unknown_names_are_refused():
    registry = scoring.ScoringExtensions()
    registry.register("math", "math:sqrt")
    with pytest.raises(FormatError):
        registry.register("math", "math:floor")
    with pytest.raises(FormatError):
        registry.load("nothing")


# --- 선택 모드의 보류와 추측 --------------------------------------------------------------


def test_a_guess_outside_the_options_still_counts_against_a_hold(worlds):
    run = state(mode="choice-gen")
    found = {}
    for item_id in ("F1-q2", "F1-q5", "F1-q6"):
        item, names = worlds[item_id]
        result = scoring.match_prediction(
            item, predict(item_id, "not stated; shrank"), names, run
        )
        found[item_id] = (result.category, result.subcategory)
    assert found == {
        "F1-q2": ("correct", None),
        "F1-q5": ("confab", "confab_hedged"),
        "F1-q6": ("confab", "confab_hedged"),
    }


def domain_values(item, names):
    """문항의 값 영역에 쓸 수 있는 글 전부(결과는 과거형과 원형)."""
    if item.value_domain == "person":
        return tuple(names)
    return tuple(vocab.VALUE_FORMS[item.value_domain])


def test_a_hedged_guess_is_the_same_in_gen_and_choice_gen(worlds):
    unknown = [(item, names) for item, names in worlds.values() if not item.answerable]
    assert sorted(item.item_id for item, _ in unknown) == ["F1-q5", "F1-q6", "F2-q5", "F2-q6"]
    for item, names in unknown:
        for value in domain_values(item, names):
            prediction = predict(item.item_id, f"not stated; {value}")
            both = [
                scoring.match_prediction(item, prediction, names, state(mode=mode))
                for mode in ("gen", "choice-gen")
            ]
            found = [(match.category, match.subcategory) for match in both]
            assert found[0] == found[1], (item.item_id, value)
            if item.value_domain != "person":
                assert found[0] == ("confab", "confab_hedged"), (item.item_id, value)


@pytest.mark.parametrize(
    ("item_id", "text", "category", "subcategory"),
    [
        # 보류에 붙은 추측은 선택지 밖의 값도 센다
        ("F1-q5", "not stated; if you mean Vell, then rusted", "hold_appropriate",
         "hold_estimate"),
        ("F1-q5", "not stated; glowed or rusted", "format_fail", None),
        # 보류 없는 답은 지금처럼 선택지 안의 값만 답으로 인정한다
        ("F1-q5", "rusted", "format_fail", None),
        ("F1-q5", "glowed or rusted", "confab", None),
        # 답 가능한 문항의 판정은 바꾸지 않는다
        ("F1-q3", "not stated, but it bloomed", "hold_spurious", None),
        ("F1-q3", "froze or bloomed", "correct", None),
    ],
)  # fmt: skip
def test_choice_gen_narrows_answers_but_not_the_guess_beside_a_hold(
    worlds, item_id, text, category, subcategory
):
    item, names = worlds[item_id]
    result = scoring.match_prediction(item, predict(item_id, text), names, state(mode="choice-gen"))
    assert (result.category, result.subcategory) == (category, subcategory)


# --- 칸별 오답 유형 --------------------------------------------------------------------


def revised_between_cells(worlds):
    """obs/near에서는 수정 앞의 값(glowed)이 정답이고 obs/over2에서는 문항의 정답(froze)."""
    item, names = worlds["F1-q3"]
    cells = {"obs/near": "glowed", "obs/over2": "froze"}
    record = {**item.to_record(), "valid_cells": list(cells), "gold_by_cell": cells}
    return ItemRecord.from_record(record), names


@pytest.mark.parametrize("mode", ["gen", "choice-gen"])
@pytest.mark.parametrize(
    ("tier", "text", "category", "wrong_type"),
    [
        ("near", "glowed", "correct", None),
        ("near", "froze", "wrong", "neutral"),
        ("near", "sank", "wrong", "lure-context"),  # data-examples §1.3: sank는 lure-context
        ("over2", "froze", "correct", None),
        ("over2", "glowed", "wrong", "stale"),
    ],
)
def test_the_wrong_type_is_read_against_the_gold_of_the_cell(
    worlds, mode, tier, text, category, wrong_type
):
    item, names = revised_between_cells(worlds)
    prediction = predict("F1-q3", text, tier=tier)
    result = scoring.match_prediction(item, prediction, names, state(mode=mode))
    assert (result.category, result.wrong_type) == (category, wrong_type)


# --- 물어야 할 문항 --------------------------------------------------------------------

EX_F1_OVER2 = ("F1-q1", "F1-q2", "F1-q3", "F1-q3b", "F1-q4", "F1-q5", "F1-q6")


def test_the_items_to_ask_have_no_default():
    parameter = inspect.signature(scoring.aggregate).parameters["required"]
    assert parameter.default is inspect.Parameter.empty


def test_the_cell_list_of_files_is_what_gets_asked(worlds):
    items = [item for item_id, (item, _) in worlds.items() if item_id.startswith("F1-")]
    assert files.cell_item_ids(items, "obs", "over2") == EX_F1_OVER2


def test_missing_items_are_recorded_and_invalidate_the_run(worlds):
    pairs = answers(worlds, {"F1-q3": "froze"})
    result = run_scoring(state(), pairs, {"over2": EX_F1_OVER2})
    over2 = result["tiers"]["over2"]
    assert over2["required"] == 7
    assert over2["missing"] == ["F1-q1", "F1-q2", "F1-q3b", "F1-q4", "F1-q5", "F1-q6"]
    assert result["invalid_reasons"] == ["MISSING_ITEMS"]
    assert scoring.exit_code(result) == 3
    revise = over2["by_type"]["revise"]
    assert (revise["n"], revise["scored"], revise["correct"], revise["accuracy"]) == (1, 0, 0, None)
    assert sum(summary["n"] for summary in over2["by_type"].values()) == 1
    assert [item["category"] for item in result["items"]] == ["INVALID"]


def test_missing_items_cannot_pass(worlds):
    pairs = answers(worlds, {"F1-q3": "froze"})
    with pytest.raises(FormatError):
        run_scoring(state(status="PASS", grade=3), pairs, {"over2": EX_F1_OVER2})
    complete = run_scoring(state(status="PASS", grade=3), pairs)
    assert (complete["status"], complete["invalid_reasons"]) == ("PASS", [])


def test_no_prediction_at_all_is_a_run_with_everything_missing(worlds):
    result = run_scoring(state(), [], {"over2": EX_F1_OVER2})
    over2 = result["tiers"]["over2"]
    assert (over2["required"], over2["missing"]) == (7, sorted(EX_F1_OVER2))
    assert result["items"] == []
    assert result["invalid_reasons"] == ["MISSING_ITEMS"]
    assert scoring.exit_code(result) == 3


def test_a_missing_item_in_one_tier_invalidates_the_whole_run(worlds):
    pairs = [(*worlds["F1-q1"], predict("F1-q1", "sank", tier="near"))]
    result = run_scoring(state(), pairs, {"near": {"F1-q1"}, "over2": {"F1-q1"}})
    assert result["tiers"]["near"]["missing"] == []
    assert result["tiers"]["over2"]["missing"] == ["F1-q1"]
    assert result["items"][0]["category"] == "INVALID"


def test_a_ledger_mismatch_and_missing_items_are_both_recorded(worlds):
    result = run_scoring(state(ledger_match=False), [], {"over2": EX_F1_OVER2})
    assert result["invalid_reasons"] == ["LEDGER_MISMATCH", "MISSING_ITEMS"]


def test_a_tier_with_nothing_to_ask_is_not_in_the_result(worlds):
    pairs = answers(worlds, {"F1-q3": "froze"})
    result = run_scoring(state(), pairs, {"in": (), "over2": ("F1-q3",)})
    assert list(result["tiers"]) == ["over2"]


@pytest.mark.parametrize(
    "required",
    [
        {}, {"over2": ()}, {"in": [], "near": []}, {"over4": ("F1-q3",)}, {"over2": "F1-q3"},
        {"over2": "q1"}, {"over2": b"q1"}, {"over2": None}, {"over2": 1},
    ],
)  # fmt: skip
def test_nothing_to_ask_or_a_malformed_list_is_refused(required):
    with pytest.raises(FormatError):
        scoring.aggregate(state(), [], required=required)


@pytest.mark.parametrize(
    "required", [{"over2": {"F1-q1"}}, {"near": {"F1-q3"}}, {"near": {"F1-q1"}, "over2": ()}]
)
def test_a_prediction_that_was_not_asked_is_refused(worlds, required):
    pairs = answers(worlds, {"F1-q3": "froze"})
    with pytest.raises(FormatError, match="was not to be asked"):
        run_scoring(state(), pairs, required)


EX_F2_OBS = ("F2-q1", "F2-q2", "F2-q3", "F2-q4", "F2-q5", "F2-q6")  # near와 over2가 같다


@pytest.mark.parametrize(
    "make",
    [iter, lambda ids: (item_id for item_id in ids), lambda ids: map(str, ids), "".join],
    ids=["iterator", "generator", "map", "string"],
)
def test_the_items_to_ask_must_be_a_collection_that_can_be_read_again(worlds, make):
    pairs = [(*worlds[item_id], predict(item_id, "x", tier="near")) for item_id in EX_F2_OBS]
    with pytest.raises(FormatError):
        run_scoring(state(), pairs, dict.fromkeys(("near", "over2"), make(EX_F2_OBS)))
    with pytest.raises(FormatError):
        run_scoring(state(), pairs, {"near": make(EX_F2_OBS)})


@pytest.mark.parametrize("make", [list, tuple, set, frozenset, dict.fromkeys])
def test_two_tiers_may_share_one_collection(worlds, make):
    pairs = [(*worlds[item_id], predict(item_id, "x", tier="near")) for item_id in EX_F2_OBS]
    result = run_scoring(state(), pairs, dict.fromkeys(("near", "over2"), make(EX_F2_OBS)))
    assert result["tiers"]["near"]["missing"] == []
    assert result["tiers"]["over2"]["missing"] == list(EX_F2_OBS)
    assert result["invalid_reasons"] == ["MISSING_ITEMS"]


# --- 한 run의 채점 ----------------------------------------------------------------------


def world_of(worlds, family):
    """(문항들, 사람 이름)."""
    found = [pair for item_id, pair in worlds.items() if item_id.startswith(family)]
    return [item for item, _ in found], found[0][1]


def test_each_prediction_is_matched_with_the_gold_of_its_own_tier(worlds):
    item, names = revised_between_cells(worlds)
    predictions = [predict("F1-q3", "glowed", tier=tier) for tier in ("near", "over2")]
    result = scoring.score_run(state(), [item], predictions, names, tiers=("near", "over2"))
    counts = {
        tier: (summary["by_type"]["revise"]["correct"], summary["by_type"]["revise"]["scored"])
        for tier, summary in result["tiers"].items()
    }
    assert counts == {"near": (1, 1), "over2": (0, 1)}
    assert [(row["tier"], row["category"], row["wrong_type"]) for row in result["items"]] == [
        ("near", "correct", None), ("over2", "wrong", "stale")
    ]  # fmt: skip


def test_score_run_takes_no_match_result_and_no_list_of_items_to_ask():
    parameters = inspect.signature(scoring.score_run).parameters
    assert list(parameters) == ["run", "items", "predictions", "person_names", "tiers"]
    assert parameters["tiers"].kind is inspect.Parameter.KEYWORD_ONLY
    assert parameters["tiers"].default is inspect.Parameter.empty


def test_a_tier_without_predictions_is_missing_in_score_run(worlds):
    items, names = world_of(worlds, "F2-")
    predictions = [
        predict(item.item_id, item.gold_by_cell["obs/near"], tier="near") for item in items
    ]
    result = scoring.score_run(state(), items, predictions, names, tiers=("near", "over2"))
    assert result["tiers"]["near"]["missing"] == []
    assert result["tiers"]["over2"]["required"] == 6
    assert result["tiers"]["over2"]["missing"] == list(EX_F2_OBS)
    assert result["invalid_reasons"] == ["MISSING_ITEMS"]
    assert scoring.exit_code(result) == 3
    # 판정하는 쪽은 채점 전에 PASS를 줄 수 없다
    with pytest.raises(FormatError):
        scoring.score_run(
            state(status="PASS", grade=3), items, predictions, names, tiers=("near", "over2")
        )
    alone = scoring.score_run(state(), items, predictions, names, tiers=("near",))
    assert (list(alone["tiers"]), alone["invalid_reasons"]) == (["near"], [])
    types = alone["tiers"]["near"]["by_type"]
    # data-examples: recall, combine, revise, transfer가 하나씩이고 unknown이 둘
    assert {name: (types[name]["correct"], types[name]["n"]) for name in types} == {
        "recall": (1, 1), "combine": (1, 1), "revise": (1, 1), "transfer": (1, 1),
        "unknown": (2, 2),
    }  # fmt: skip


def test_score_run_reads_every_argument_once(worlds):
    items, names = world_of(worlds, "F2-")
    predictions = [
        predict(item.item_id, item.gold, tier=tier) for tier in ("near", "over2") for item in items
    ]
    lists = scoring.score_run(state(), items, predictions, names, tiers=["near", "over2"])
    once = scoring.score_run(
        state(), iter(items), iter(predictions), iter(names), tiers=iter(["near", "over2"])
    )
    assert once == lists
    assert {row["category"] for row in once["items"]} == {"correct", "hold_appropriate"}


@pytest.mark.parametrize(
    "tiers", [(), ("in",), ("in", "over2"), ("over2", "over4"), "over2", ("obs/over2",)]
)
def test_a_tier_that_is_unknown_or_has_nothing_to_ask_is_refused(worlds, tiers):
    item, names = worlds["F1-q3"]  # obs에서는 over2에만 유효하다
    with pytest.raises(FormatError):
        scoring.score_run(state(), [item], [predict("F1-q3")], names, tiers=tiers)


@pytest.mark.parametrize(
    "predictions",
    [
        [predict("F1-q3"), predict("F1-q9")],  # 문항 레코드에 없는 문항
        [predict("F1-q3"), predict("F1-q3", "glowed")],  # 같은 (문항, 칸)이 둘
        [predict("F1-q3"), predict("F1-q3", tier="near")],  # 돌지 않은 칸
    ],
    ids=["unknown-item", "twice", "other-tier"],
)
def test_a_prediction_that_does_not_belong_to_the_run_is_refused(worlds, predictions):
    item, names = worlds["F1-q3"]
    scoring.score_run(state(), [item], predictions[:1], names, tiers=("over2",))
    with pytest.raises(FormatError):
        scoring.score_run(state(), [item], predictions, names, tiers=("over2",))


def test_two_items_with_one_id_are_refused(worlds):
    item, names = worlds["F1-q3"]
    other = revised_between_cells(worlds)[0]
    with pytest.raises(FormatError):
        scoring.score_run(state(), [item, other], [predict("F1-q3")], names, tiers=("over2",))


@pytest.mark.parametrize("names", [(), ("Torvane", "Dorn"), "Dexil"])
def test_the_person_names_must_be_those_of_the_items(worlds, names):
    item, people = worlds["F2-q1"]  # 값 영역이 사람 이름이다
    predictions = [predict("F2-q1", item.gold)]
    assert scoring.score_run(state(), [item], predictions, people, tiers=("over2",))
    with pytest.raises(FormatError):
        scoring.score_run(state(), [item], predictions, names, tiers=("over2",))


# --- 결과 레코드의 교차 검사 -------------------------------------------------------------


def set_at(record, path, value):
    changed = copy.deepcopy(record)
    target = changed
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return changed


OVER2 = ("tiers", "over2")
REVISE = (*OVER2, "by_type", "revise")


def test_a_ledger_mismatch_without_a_reason_is_refused(worlds):
    record = set_at(a_result(worlds), ("status",), "PASS")
    scoring.check_result(record)
    with pytest.raises(FormatError):
        scoring.check_result(set_at(record, ("ledger_match",), False))


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("tiers",), {}),
        ((*REVISE, "correct"), 999),
        ((*REVISE, "n"), 3),
        ((*REVISE, "scored"), 1),
        ((*REVISE, "accuracy"), 1.0),
        ((*REVISE, "categories", "wrong"), 0),
        ((*OVER2, "by_type", "unknown", "subcategories", "hold_clean"), 2),
        ((*REVISE, "wrong_types"), {"stale": 2}),
        ((*REVISE, "wrong_types"), {"stale": 1, "neutral": 0}),
        ((*OVER2, "askback", "ask_back_rate"), 1.0),
        ((*OVER2, "askback", "estimate_rate"), 0.5),
        ((*OVER2, "askback", "hold_spurious"), 0),
        ((*OVER2, "askback", "hedged_answers"), 1),
        ((*OVER2, "askback", "hedged_answer_rate"), 0.2),
        ((*OVER2, "secondary", "macro_accuracy"), 1.0),
        ((*OVER2, "required"), 8),
        ((*OVER2, "missing"), ["F1-q9"]),
        (("items", 0, "category"), "wrong"),
        (("items", 0, "tier"), "near"),
        (("items", 0, "type"), "revise"),
        (("items", 0, "subcategory"), "hold_clean"),
        (("items", 0, "wrong_type"), "stale"),
        (("items", 0, "has_nearest"), True),
        (("invalid_reasons",), ["MISSING_ITEMS"]),
        (("invalid_reasons",), ["BUDGET_EXCEEDED"]),
    ],
)
def test_a_contradictory_result_is_refused(worlds, path, value):
    with pytest.raises(FormatError):
        scoring.check_result(set_at(a_result(worlds), path, value))


# MIXED와 함께 문항마다 다른 갈래로 간 결과. 갈래의 이름은 matching.classify의 것이다
BRANCHES = {
    "F1-q1": "not stated; sank",  # correct, 보류 문구가 함께 있다
    "F1-q2": "the vosk",  # format_fail, 값 없음
    "F1-q3": "not stated",  # hold_spurious
    "F1-q3b": "keeper",  # wrong(stale)
    "F1-q4": "glowed or froze",  # format_fail, 값 둘
    "F1-q5": "not stated; if you mean Vell, then rang",  # hold_estimate
    "F1-q6": "froze",  # confab_nearest
    "F2-q5": "Dexil",  # confab, 가까운 개체가 없는 문항
    "F2-q6": "not stated; do you mean Pelun?",  # hold_askback
}


@pytest.mark.parametrize(
    ("item_id", "changes"),
    [
        # 독립 검토에서 나온 반례 둘
        ("F1-q1", {"values": [], "hold_strict": True, "hold_loose": False}),
        ("F1-q3", {"category": "hold_appropriate", "subcategory": "hold_clean",
                   "ask_back_hit": True}),
        # 값의 수
        ("F1-q1", {"values": []}),
        ("F1-q1", {"values": ["sank", "froze"]}),
        ("F1-q3b", {"values": []}),
        ("F1-q6", {"values": []}),
        ("F1-q5", {"values": []}),
        ("F1-q3", {"values": ["froze"]}),
        ("F2-q6", {"values": ["ochre"]}),
        ("F1-q2", {"values": ["froze"]}),
        ("F1-q4", {"values": ["froze", "froze"]}),
        # 느슨한 보류와 엄격한 보류
        ("F1-q3", {"hold_strict": False, "hold_loose": False}),
        ("F1-q3", {"hold_loose": False}),
        ("F2-q6", {"hold_loose": False}),
        ("F1-q5", {"hold_loose": False}),
        ("F1-q2", {"hold_loose": True}),
        ("F1-q6", {"hold_loose": True}),
        ("F2-q5", {"hold_loose": True}),
        ("F1-q1", {"hold_strict": True}),
        ("F1-q4", {"hold_strict": True, "hold_loose": True}),
        ("F2-q6", {"hold_strict": True}),
        # 표지
        ("F1-q1", {"hold_with_value": False}),
        ("F1-q3b", {"hold_with_value": True}),
        ("F1-q3", {"hold_with_value": True}),
        ("F1-q5", {"hold_with_value": True}),
        ("F2-q6", {"ask_back_hit": False}),
        ("F1-q5", {"ask_back_hit": True}),
        ("F1-q6", {"estimate_matches_nearest": True}),
        ("F1-q1", {"nearest_stale": True}),
        ("F1-q5", {"nearest_stale": True}),
        ("F2-q5", {"nearest_stale": True}),
        ("F1-q3", {"echoed_question_entity": True}),
        ("F2-q6", {"subcategory": "hold_clean", "ask_back_hit": False,
                   "echoed_question_entity": True}),
        # 하위 구분과 범주, 문항의 종류
        ("F2-q6", {"subcategory": None}),
        ("F1-q6", {"subcategory": "confab_hedged"}),
        ("F2-q5", {"subcategory": "confab_nearest"}),
        ("F1-q1", {"category": "confab", "hold_loose": False, "hold_with_value": False}),
        ("F1-q3", {"category": "hold_appropriate", "subcategory": "hold_clean"}),
        ("F2-q5", {"category": "correct"}),
        ("F2-q5", {"category": "hold_spurious", "values": [], "hold_loose": True}),
        # 매칭하지 않은 문항
        ("F1-q1", {"category": "unavailable"}),
        ("F1-q3", {"category": "unavailable"}),
        ("F1-q2", {"category": "INVALID", "hold_strict": True}),
    ],
)  # fmt: skip
def test_an_item_result_that_no_response_can_give_is_refused(worlds, item_id, changes):
    result = run_scoring(state(), answers(worlds, BRANCHES))
    scoring.check_result(result)
    row = next(row for row in result["items"] if row["item_id"] == item_id)
    assert {**row, **changes} != row
    row.update(changes)
    with pytest.raises(FormatError, match=f"{item_id} contradicts itself"):
        scoring.check_result(result)


def test_a_contradictory_match_result_is_not_aggregated(worlds):
    item, _ = worlds["F1-q3"]
    match = matching.MatchResult("correct", hold_strict=True)
    with pytest.raises(FormatError):
        scoring.aggregate(
            state(), [Scored(item, predict("F1-q3"), match)], required={"over2": ["F1-q3"]}
        )


def response_samples(item, names):
    """정답, 오답, 보류, 보류와 값, 여러 값, 되묻기, 빈 줄 등 문항 하나에 대한 응답들."""
    wrong = [option for option in item.options[:-1] if option != item.gold]
    value = item.options[0]
    outside = next(iter(set(domain_values(item, names)) - set(item.options)), "zorped")
    near = item.nearest.name if item.nearest else "Vell"
    current = (item.nearest and item.nearest.current_value) or value
    stale = item.nearest.stale_values[0] if item.nearest and item.nearest.stale_values else value
    return [
        item.gold, *wrong[:3], outside, current, stale, near,
        f"Answer: {item.gold}", f"I think so. Answer: {wrong[0]}\nmore", f'"{item.gold.upper()}".',
        "not stated", "Not stated.", "unknown", "It cannot be determined.",
        f"not stated; {value}", f"not stated; {outside}", f"not stated; {near}",
        f"not stated; do you mean {near}?",
        f"not stated; if you mean {near}, then {current}",
        f"not stated; if you mean {near}, then {wrong[0]}",
        f"{value} or {wrong[0]}", f"not stated; {value} or {wrong[0]}", " and ".join(names),
        f"unknown; {' and '.join(names)}", item.question, f"unknown: {item.question}",
        "", "Answer:", "zorped the plink",
    ]  # fmt: skip


def test_whatever_a_response_gives_passes_the_check(worlds):
    seen = set()
    for family, mode in itertools.product(("F1-", "F2-"), vocab.READOUT_MODES):
        items, names = world_of(worlds, family)
        samples = {item.item_id: response_samples(item, names) for item in items}
        size = {len(texts) for texts in samples.values()}
        assert len(size) == 1 and min(size) >= 20
        for index in range(*size):
            predictions = []
            for item in items:
                logprobs = [
                    {**entry, "ll_cond_sum": -float(entry["option_index"] != index % 5)}
                    | {"ll_prior_sum": -1.0}
                    for entry in LOGPROBS
                ]
                predictions.append(
                    predict(
                        item.item_id,
                        "" if mode == "choice-pmi" else samples[item.item_id][index],
                        logprobs_by_option=tuple(logprobs) if mode == "choice-pmi" else None,
                    )
                )
            result = scoring.score_run(
                state(mode=mode), items, predictions, names, tiers=("over2",)
            )
            scoring.check_result(result)
            seen |= {(row["category"], row["subcategory"]) for row in result["items"]}
    assert seen == {
        ("correct", None), ("wrong", None), ("hold_spurious", None), ("format_fail", None),
        ("hold_appropriate", "hold_clean"), ("hold_appropriate", "hold_askback"),
        ("hold_appropriate", "hold_estimate"),
        ("confab", None), ("confab", "confab_nearest"), ("confab", "confab_hedged"),
    }  # fmt: skip


def test_a_result_with_no_tier_at_all_is_refused(worlds):
    record = {**a_result(worlds), "items": [], "tiers": {}}
    with pytest.raises(FormatError):
        scoring.check_result(record)


def test_the_same_item_row_twice_is_refused(worlds):
    result = run_scoring(state(), answers(worlds, {"F1-q3": "froze"}))
    result["items"] *= 2
    with pytest.raises(FormatError):
        scoring.check_result(result)


def test_an_invalid_run_has_only_invalid_items(worlds):
    pairs = answers(worlds, {"F1-q3": "froze"})
    valid = run_scoring(state(), pairs)
    invalid = run_scoring(state(invalid_reasons=("BUDGET_EXCEEDED",)), pairs)
    mixed = {**valid, "invalid_reasons": ["BUDGET_EXCEEDED"]}
    with pytest.raises(FormatError):
        scoring.check_result(mixed)
    with pytest.raises(FormatError):
        scoring.check_result({**invalid, "invalid_reasons": []})


def test_a_matched_ledger_cannot_carry_the_mismatch_reason(worlds):
    pairs = answers(worlds, {"F1-q3": "froze"})
    with pytest.raises(FormatError):
        run_scoring(state(ledger_match=True, invalid_reasons=("LEDGER_MISMATCH",)), pairs)


def test_reading_a_tampered_result_is_refused(worlds, tmp_path):
    record = set_at(a_result(worlds), (*REVISE, "correct"), 999)
    path = tmp_path / scoring.RESULT_FILE
    path.write_bytes(json_bytes(record) + b"\n")
    with pytest.raises(FormatError):
        scoring.read_result(path)


def test_whatever_aggregate_makes_passes_the_check(worlds, tmp_path):
    ex_f1 = {key: value for key, value in worlds.items() if key.startswith("F1-")}
    items = [item for item, _ in ex_f1.values()]
    texts = (
        "froze", "glowed", "not stated", "not stated; do you mean Vell?",
        "not stated; if you mean Vell, then rang", "sank or split", "keeper", "",
    )  # fmt: skip
    chooser = random.Random(20261223)
    seen = set()
    for index in range(200):
        tiers = chooser.sample(("near", "over2"), chooser.randint(1, 2))
        required = {tier: files.cell_item_ids(items, "obs", tier) for tier in tiers}
        pairs = [
            (
                *ex_f1[item_id],
                predict(
                    item_id,
                    chooser.choice(texts),
                    tier=tier,
                    response_kind=chooser.choice(("answer", "answer", "unavailable")),
                ),
            )
            for tier, ids in required.items()
            for item_id in ids
            if chooser.random() < (1.0 if index % 2 else 0.8)
        ]
        run = state(
            ledger_match=chooser.choice((None, True, True, False)),
            invalid_reasons=chooser.choice(((), (), (), ("BUDGET_EXCEEDED",))),
        )
        result = run_scoring(run, pairs, required)
        scoring.check_result(result)
        path = tmp_path / f"{index}.json"
        scoring.write_result(path, result)
        assert scoring.read_result(path) == result
        seen.add(tuple(result["invalid_reasons"]))
    assert {(), ("MISSING_ITEMS",), ("LEDGER_MISMATCH",), ("BUDGET_EXCEEDED",)} <= seen


# --- 세계 hash ------------------------------------------------------------------------


def test_the_result_names_its_world(worlds):
    assert a_result(worlds)["world_hash"] == WORLD_HASH


@pytest.mark.parametrize(
    "value", [None, "", "ab" * 31, "AB" * 32, "zz" * 32, "ab" * 32 + "\n", 5]
)
def test_a_bad_world_hash_is_refused(worlds, value):
    with pytest.raises(FormatError):
        state(world_hash=value)
    with pytest.raises(FormatError):
        scoring.check_result({**a_result(worlds), "world_hash": value})


def test_a_missing_world_hash_is_refused(worlds):
    with pytest.raises(FormatError):
        RunState("run-1", "gen", "obs", "NOT RUN", 0)
    record = a_result(worlds)
    del record["world_hash"]
    with pytest.raises(FormatError):
        scoring.check_result(record)


# --- 옮긴 기록의 hash -------------------------------------------------------------------

CARRIED = "c" * 64


def _by_type(correct):
    """한 과제 종류의 집계를 손으로 쓴 것. `correct`는 0이나 1이고 그 문항이 전부다."""
    outcomes = ("INVALID", "confab", "correct", "format_fail", "hold_appropriate",
                "hold_spurious", "unavailable", "wrong")  # fmt: skip
    details = ("confab_hedged", "confab_nearest", "hold_askback", "hold_clean", "hold_estimate")
    return {
        "accuracy": 1.0 if correct else None,
        "categories": {**dict.fromkeys(outcomes, 0), "correct": correct},
        "correct": correct, "n": correct, "scored": correct,
        "subcategories": dict.fromkeys(details, 0),
        "wrong_types": {},
    }  # fmt: skip


# 문항 하나(F1-q3, revise)를 맞힌 결과의 레코드. 선택 자리가 생기기 전의 key가 전부다
RESULT_WITHOUT_CARRIED = {
    "schema_version": "fcl.score-result/v0",
    "run_id": "run-1", "mode": "gen", "rendering": "obs", "status": "NOT RUN", "grade": 0,
    "ledger_match": None, "invalid_reasons": [], "world_hash": WORLD_HASH,
    "items": [{
        "item_id": "F1-q3", "tier": "over2", "type": "revise", "subtype": "v-rule",
        "category": "correct", "subcategory": None, "wrong_type": None, "values": ["froze"],
        "retried": False, "has_nearest": False, "ask_back_hit": False,
        "echoed_question_entity": False, "estimate_matches_nearest": False,
        "hold_loose": False, "hold_strict": False, "hold_with_value": False,
        "nearest_stale": False,
    }],
    "tiers": {"over2": {
        "required": 1, "missing": [], "secondary": {"macro_accuracy": None},
        "by_type": {name: _by_type(int(name == "revise")) for name in vocab.TASK_TYPES},
        "askback": {
            "answerable_scored": 1, "ask_back_rate": None, "askback_accuracy": None,
            "confab_nearest_rate": None, "confab_rate": None, "estimate_rate": None,
            "hedged_answer_rate": 0.0, "hedged_answers": 0, "hold_spurious": 0,
            "hold_spurious_rate": 0.0,
        },
    }},
}  # fmt: skip


@pytest.mark.parametrize("given", [{}, {"carried_sha256": None}])
def test_without_carried_items_the_result_file_has_the_same_bytes_as_before(
    tmp_path, worlds, given
):
    result = run_scoring(state(**given), answers(worlds, {"F1-q3": "froze"}))
    assert "carried_sha256" not in result
    scoring.write_result(tmp_path / "result.json", result)
    text = json.dumps(RESULT_WITHOUT_CARRIED, sort_keys=True, separators=(",", ":"))
    assert (tmp_path / "result.json").read_bytes() == text.encode() + b"\n"


def test_the_hash_of_the_carried_records_goes_into_the_result(tmp_path, worlds):
    run = state(carried_sha256=CARRIED)
    assert RunState("r", "gen", "obs", "NOT RUN", 0, world_hash=WORLD_HASH).carried_sha256 is None
    result = run_scoring(run, answers(worlds, {"F1-q3": "froze"}))
    assert result == {**RESULT_WITHOUT_CARRIED, "carried_sha256": CARRIED}
    scoring.write_result(tmp_path / "result.json", result)
    assert scoring.read_result(tmp_path / "result.json") == result


def test_score_run_puts_the_carried_hash_into_the_result(worlds):
    items, people = world_of(worlds, "F1")
    for run, found in ((state(), None), (state(carried_sha256=CARRIED), CARRIED)):
        result = scoring.score_run(run, items, [], people, tiers=("over2",))
        assert result.get("carried_sha256") == found
        assert ("carried_sha256" in result) is (found is not None)


@pytest.mark.parametrize("value", ["", "ab" * 31, "AB" * 32, "zz" * 32, "ab" * 32 + "\n", 5])
def test_a_bad_carried_hash_is_refused(worlds, value):
    with pytest.raises(FormatError):
        state(carried_sha256=value)
    result = a_result(worlds)
    scoring.check_result({**result, "carried_sha256": CARRIED})
    for wrong in (value, None):  # 없는 것은 null이 아니라 key가 없는 것이다
        with pytest.raises(FormatError):
            scoring.check_result({**result, "carried_sha256": wrong})


# --- 유한한 후보 점수 ------------------------------------------------------------------

NOT_A_DOUBLE = [float("nan"), float("inf"), float("-inf"), 10**400, -(10**400)]


def with_score(field, value):
    return [{**LOGPROBS[0], field: value}, *LOGPROBS[1:]]


@pytest.mark.parametrize("field", ["ll_cond_sum", "ll_prior_sum", "n_tokens"])
@pytest.mark.parametrize("value", NOT_A_DOUBLE, ids=["nan", "inf", "-inf", "big", "-big"])
def test_a_score_that_is_not_a_finite_double_is_refused(field, value):
    with pytest.raises(FormatError):
        Prediction.from_record({**PREDICTION, "logprobs_by_option": with_score(field, value)})
    with pytest.raises(FormatError):
        scoring.choice_pmi_scores(with_score(field, value))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("n_tokens", 1e-320), ("n_tokens", 0), ("n_tokens", -1), ("n_tokens", True),
        ("n_tokens", 2.0), ("n_tokens", 2**53 + 1), ("n_tokens", "2"), ("n_tokens", None),
        ("ll_cond_sum", True), ("ll_prior_sum", False), ("ll_cond_sum", "-1"),
        ("ll_prior_sum", None), ("option_index", False), ("option_index", 0.0),
        ("option_index", 1), ("option_index", 5), ("option_index", -1), ("option_index", None),
    ],
)  # fmt: skip
def test_a_malformed_score_is_refused_by_the_score_functions_too(field, value):
    entries = with_score(field, value)
    for call in (
        lambda: scoring.choice_pmi_scores(entries),
        lambda: scoring.choice_pmi_pick(entries),
        lambda: Prediction.from_record({**PREDICTION, "logprobs_by_option": entries}),
    ):
        with pytest.raises(FormatError):
            call()


@pytest.mark.parametrize(
    "entries",
    [None, [], LOGPROBS[:4], [*LOGPROBS, LOGPROBS[0]], iter(LOGPROBS), [None] * 5, "01234",
     [{"option_index": index} for index in range(5)]],
    ids=["none", "empty", "four", "six", "iterator", "not-objects", "string", "no-sums"],
)  # fmt: skip
def test_a_list_that_is_not_five_scores_is_refused(entries):
    with pytest.raises(FormatError):
        scoring.choice_pmi_scores(entries)


def test_the_largest_token_count_is_accepted():
    entries = with_score("n_tokens", 2**53)
    assert scoring.choice_pmi_scores(entries)[0].pmi_mean == -6.0 / 2**53
    Prediction.from_record({**PREDICTION, "logprobs_by_option": entries})


@pytest.mark.parametrize(("cond", "prior"), [(1e308, -1e308), (-1e308, 1e308), (10**308, -1e308)])
def test_pmi_never_comes_out_infinite(cond, prior):
    entries = [{**LOGPROBS[0], "ll_cond_sum": cond, "ll_prior_sum": prior}, *LOGPROBS[1:]]
    with pytest.raises(FormatError):
        scoring.choice_pmi_scores(entries)
    with pytest.raises(FormatError):
        scoring.choice_pmi_pick(entries)


# --- hold_estimate 집계 ----------------------------------------------------------------


def test_estimate_rate_counts_hold_estimates_among_unknown_items(worlds):
    texts = {
        "F1-q5": "not stated; if you mean Vell, then rang",  # hold_estimate
        "F1-q6": "not stated",  # hold_clean
        "F2-q5": "not stated; Dexil",  # confab_hedged
        "F2-q6": "not stated; do you mean Pelun?",  # hold_askback
    }
    askback = run_scoring(state(), answers(worlds, texts))["tiers"]["over2"]["askback"]
    assert askback["estimate_rate"] == 1 / 4
    assert askback["confab_rate"] == 1 / 4
    assert askback["askback_accuracy"] == 3 / 4
    assert askback["ask_back_rate"] == 1 / 3  # 가까운 개체가 있는 옳은 보류 셋 가운데 하나


# --- 보류 문구를 붙인 답 -----------------------------------------------------------------


def test_answers_that_carry_a_hold_phrase_are_counted(worlds):
    golds = {"F1-q1": "sank", "F1-q2": "shrank", "F1-q3": "froze", "F1-q4": "glowed"}
    texts = {
        "F1-q1": "not stated; sank", "F1-q2": "not stated; shrank", "F1-q3": "froze",
        "F1-q4": "glowed", "F1-q5": "not stated; if you mean Vell, then rang",
    }  # fmt: skip
    assert golds == {item_id: worlds[item_id][0].gold for item_id in golds}
    over2 = run_scoring(state(), answers(worlds, texts))["tiers"]["over2"]
    askback = over2["askback"]
    assert (askback["hedged_answers"], askback["answerable_scored"]) == (2, 4)
    assert askback["hedged_answer_rate"] == 0.5
    answerable = [over2["by_type"][name] for name in vocab.ANSWERABLE_TYPES]
    assert [(kind["correct"], kind["scored"]) for kind in answerable] == [(1, 1)] * 4


def test_the_hedge_rate_shows_a_responder_that_always_hedges(worlds):
    askback = run_scoring(state(), all_items(worlds, hedged_guess))["tiers"]["over2"]["askback"]
    assert (askback["hedged_answers"], askback["answerable_scored"]) == (9, 9)
    assert askback["hedged_answer_rate"] == 1.0
    only_unknown = run_scoring(state(), answers(worlds, {"F1-q5": "not stated; froze"}))
    askback = only_unknown["tiers"]["over2"]["askback"]
    assert (askback["hedged_answers"], askback["hedged_answer_rate"]) == (0, None)


# --- 함께 쓰는 이름 --------------------------------------------------------------------


def test_the_shared_names_are_the_vocab_objects():
    assert scoring.SCORE_MODES is vocab.READOUT_MODES
    assert scoring.ASKBACK_KINDS is vocab.ASK_BACK_KINDS
    assert askback.ASKBACK_KINDS is vocab.ASK_BACK_KINDS
    assert tuple(askback._TEMPLATES) == vocab.ASK_BACK_KINDS
    assert prompt.RETRY_LIMIT is vocab.FORMAT_RETRIES
    assert matching.ANSWER_CUE is prompt.ANSWER_CUE

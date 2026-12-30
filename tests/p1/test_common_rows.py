"""행 형식(toy_world_spec.md 9.4절의 표)."""

from __future__ import annotations

import copy
import json

import pytest

from experiments.p1.spk1.common import rows

C = "toy1-main-2000/c3"
P2 = f"{C}/p2"
FACT = f"{C}/e07/cloak"
QUESTION = f"{FACT}/diff"
BRANCH = f"{C}/s135/down-all-r8/w0123456789ab/k3/i0/solo-p2"
WRONG_BRANCH = "toy1-main-2000/c7/s135/down-all-r8/w0123456789ab/k3/i0/solo-p2"
# toy_world_spec.md 9.4절의 oracle.jsonl 필드. 다른 행에는 하나도 없다.
ORACLE_FIELDS = {
    "answer": "red",
    "vocab": "COLOR",
    "rival": "blue",
    "stale": "green",
    "old_rival": "white",
    "lure-condition": "black",
    "piece-rule": "brown",
    "label_overlap": [],
    "bundle_id": f"{P2}/cloak",
    "template": 1,
    "evidence": ["The cloak that Zelmun wears is red."],
    "diag_same_surface": False,
}


def piece():
    return {
        "piece_id": P2,
        "context_id": C,
        "number": 2,
        "kind": "original",
        "text": "[Day 2] Tormin hall. The cloak that Zelmun wears is red.",
        "token_counts": {"s135": 251, "s360": 251},
    }


def question():
    return {
        "question_id": QUESTION,
        "text": "What color is Zelmun's cloak?",
        "pieces": {"solo": [P2], "v5": [f"{C}/p{n}" for n in range(1, 6)]},
    }


def oracle():
    return {
        "question_id": QUESTION,
        "answer": "red",
        "vocab": "COLOR",
        "rival": "blue",
        "stale": None,
        "old_rival": None,
        "lure-condition": None,
        "piece-rule": None,
        "label_overlap": [],
        "bundle_id": f"{P2}/cloak",
        "template": 1,
        "evidence": ["The cloak that Zelmun wears is red."],
        "diag_same_surface": False,
    }


def logprobs(number=-2.5):
    return {value: {"lower": number, "capital": number} for value in rows.VALUES}


def answer():
    return rows.answer_row(
        question_id=QUESTION,
        reading="solo",
        condition="write",
        branch_id=BRANCH,
        output="red",
        output_token_ids=[5, 2],
        stop_reason="eos",
        first_logits_finite=True,
        value_logprobs=logprobs(),
    )


def general_text():
    return rows.general_text_row(branch_id=None, window=0, nll_sum=900.5, tokens=255)


def recall():
    return rows.recall_row(
        branch_id=BRANCH,
        piece_id=P2,
        phase="before",
        loss=3.5,
        tokens=[{"start": 0, "end": 3, "logprob": -1.0, "top1": False}],
    )


def plan():
    contexts = {
        f"toy1-main-2000/c{c}": [f"toy1-main-2000/c{c}/p{n}" for n in range(1, 6)]
        + [f"toy1-main-2000/c{c}/r1"]
        for c in range(8)
    }
    originals = [pieces[n] for n in range(5) for pieces in contexts.values()]
    return {
        "world_id": "toy1-main-2000",
        "seeds": {
            "world_seed": 2000,
            "order_seed": 12000,
            "harness_seed": 22000,
            "bootstrap_seed": 52000,
            "init_seed": 0,
        },
        "context_pieces": contexts,
        "wrong_context": {
            f"toy1-main-2000/c{c}": f"toy1-main-2000/c{(c + 4) % 8}" for c in range(8)
        },
        "general_text_pieces": [f"toy1-main-2000/c{c}/p{c % 5 + 1}" for c in range(8)],
        "write_orders": {
            "block": [p for pieces in contexts.values() for p in pieces[:5]],
            "interleave": originals,
        },
    }


ROWS = {
    "piece": piece,
    "question": question,
    "oracle": oracle,
    "answer": answer,
    "general_text": general_text,
    "recall": recall,
}


@pytest.mark.parametrize("kind", list(ROWS))
def test_a_row_of_each_kind_is_accepted(kind):
    rows.check_row(kind, ROWS[kind]())


def test_the_plan_is_accepted():
    rows.check_plan(plan())


def test_the_plan_of_the_calibration_world_has_two_contexts():
    contexts = {
        f"toy1-cal-1000/c{c}": [f"toy1-cal-1000/c{c}/p{n}" for n in range(1, 6)]
        + [f"toy1-cal-1000/c{c}/r1"]
        for c in range(2)
    }
    originals = [p for pieces in contexts.values() for p in pieces[:5]]
    built = plan()
    built.update(
        world_id="toy1-cal-1000",
        context_pieces=contexts,
        wrong_context={
            "toy1-cal-1000/c0": "toy1-cal-1000/c1",
            "toy1-cal-1000/c1": "toy1-cal-1000/c0",
        },
        # toy_world_spec.md 9장 앞의 절: ΔPPL을 재는 조각은 c0의 1, 3과 c1의 2, 4다.
        general_text_pieces=[
            f"toy1-cal-1000/c{c}/p{n}" for c, n in ((0, 1), (0, 3), (1, 2), (1, 4))
        ],
        write_orders={"block": originals, "interleave": originals[::-1]},
    )
    built["seeds"].update(world_seed=1000)
    rows.check_plan(built)


def test_the_oracle_row_has_every_oracle_field():
    assert set(ORACLE_FIELDS) | {"question_id"} == set(oracle())


@pytest.mark.parametrize("field", list(ORACLE_FIELDS))
@pytest.mark.parametrize("kind", ["piece", "question", "answer", "general_text", "recall"])
def test_an_oracle_field_in_another_row_is_an_error(kind, field):
    row = ROWS[kind]()
    row[field] = ORACLE_FIELDS[field]
    with pytest.raises(rows.RowError, match=field):
        rows.check_row(kind, row)


@pytest.mark.parametrize("field", list(ORACLE_FIELDS))
def test_an_oracle_field_in_the_plan_is_an_error(field):
    bad = plan()
    bad[field] = ORACLE_FIELDS[field]
    with pytest.raises(rows.RowError, match=field):
        rows.check_plan(bad)


@pytest.mark.parametrize("field", list(ORACLE_FIELDS))
def test_a_missing_oracle_field_is_an_error(field):
    row = oracle()
    del row[field]
    with pytest.raises(rows.RowError, match=field):
        rows.check_row("oracle", row)


@pytest.mark.parametrize(
    "kind, change",
    [
        ("piece", {"context_id": "toy1-main-2000/c4"}),
        ("piece", {"number": 3}),
        ("piece", {"kind": "correction"}),
        ("piece", {"token_counts": {}}),
        ("piece", {"text": ""}),
        ("question", {"pieces": {}}),
        ("question", {"pieces": {"v6": [f"{C}/p1", f"{C}/r1"]}}),
        ("question", {"pieces": {"solo": [f"{C}/p1", P2]}}),
        ("question", {"pieces": {"solo": ["toy1-main-2000/c4/p1"]}}),
        ("question", {"pieces": {"v5": [P2, f"{C}/p1"]}}),
        ("question", {"pieces": {"v5": [f"{C}/p1", f"{C}/r1"]}}),
        ("oracle", {"vocab": "JOB"}),
        ("oracle", {"answer": "baker"}),
        ("oracle", {"rival": None}),
        ("oracle", {"stale": "red"}),
        ("oracle", {"label_overlap": ["rival"]}),
        ("oracle", {"bundle_id": None}),
        ("oracle", {"bundle_id": f"{P2}/lamp"}),
        ("oracle", {"template": 3}),
        ("oracle", {"evidence": []}),
        ("oracle", {"diag_same_surface": True}),
        ("answer", {"branch_id": None}),
        ("answer", {"condition": "base"}),
        ("answer", {"condition": "wrong"}),
        ("answer", {"branch_id": WRONG_BRANCH}),
        ("answer", {"reading": "v6"}),
        ("answer", {"output_token_ids": []}),
        ("answer", {"output_token_ids": list(range(17))}),
        ("answer", {"stop_reason": "stop"}),
        ("answer", {"first_logits_finite": 1}),
        ("answer", {"value_logprobs": {}}),
        ("answer", {"output": None}),
        ("general_text", {"window": -1}),
        ("general_text", {"tokens": 0}),
        ("recall", {"phase": "during"}),
        ("recall", {"tokens": []}),
        ("recall", {"piece_id": "toy1-main-2000/c4/p2"}),
    ],
)
def test_a_wrong_row_is_an_error(kind, change):
    row = ROWS[kind]()
    row.update(change)
    with pytest.raises(rows.RowError):
        rows.check_row(kind, row)


def test_the_wrong_condition_uses_a_branch_of_another_context():
    row = answer()
    row.update(condition="wrong", branch_id=WRONG_BRANCH)
    rows.check_row("answer", row)


@pytest.mark.parametrize(
    "kind_row",
    [
        {
            "question_id": f"{C}/e07/hop2",
            "answer": "warm",
            "vocab": "OUTCOME",
            "rival": "cold",
            "lure-condition": "cold",
            "piece-rule": "soft",
            "label_overlap": ["rival", "lure-condition"],
            "bundle_id": None,
            "evidence": ["a", "b"],
        },
        {
            "question_id": f"{FACT}/revise",
            "stale": "green",
            "bundle_id": None,
            "evidence": ["a", "b"],
        },
        {"question_id": f"{FACT}/keep", "old_rival": "white", "bundle_id": None},
        {"question_id": f"{FACT}/same", "template": None, "diag_same_surface": True},
    ],
)
def test_the_other_question_kinds_are_accepted(kind_row):
    row = oracle()
    row.update(kind_row)
    rows.check_row("oracle", row)


# --- 부호 ---------------------------------------------------------------------


@pytest.mark.parametrize("number, normal", [(-1.0, False), (-1e308, False), (0.0, True), (3.5, True)])
def test_a_sum_of_nll_is_not_negative(number, normal, tmp_path):
    row, path = general_text(), tmp_path / "general_text.jsonl"
    row["nll_sum"] = number
    path.write_text(json.dumps(row) + "\n")
    written = tmp_path / "written.jsonl"
    if normal:
        assert rows.read_rows(path, "general_text") == [row]
        rows.write_rows(written, "general_text", [row])
        return
    with pytest.raises(rows.RowError, match="nll_sum"):
        rows.read_rows(path, "general_text")
    with pytest.raises(rows.RowError, match="nll_sum"):
        rows.write_rows(written, "general_text", [row])
    assert not written.exists()


@pytest.mark.parametrize("form", ["lower", "capital"])
@pytest.mark.parametrize("number, normal", [(1.0, False), (5e-324, False), (0.0, True), (0, True)])
def test_a_log_probability_of_a_value_is_not_positive(number, normal, form, tmp_path):
    row, path = answer(), tmp_path / "answers.jsonl"
    row["value_logprobs"]["red"][form] = number
    path.write_text(json.dumps(row) + "\n")
    written = tmp_path / "written.jsonl"
    if normal:
        assert rows.read_rows(path, "answer") == [row]
        rows.write_rows(written, "answer", [row])
        return
    with pytest.raises(rows.RowError, match=rf"value_logprobs\.red\.{form}"):
        rows.read_rows(path, "answer")
    with pytest.raises(rows.RowError, match=rf"value_logprobs\.red\.{form}"):
        rows.write_rows(written, "answer", [row])
    assert not written.exists()


# --- 유한하지 않은 수 -----------------------------------------------------------

BAD_NUMBERS = [float("nan"), float("inf"), float("-inf")]


def _set_logprob(row, value):
    row["value_logprobs"]["red"]["lower"] = value


def _set_nll(row, value):
    row["nll_sum"] = value


def _set_loss(row, value):
    row["loss"] = value


def _set_token_logprob(row, value):
    row["tokens"][0]["logprob"] = value


# (행의 종류, 수를 넣는 법, 표시를 켜는 법)
FLOAT_FIELDS = {
    "answer.value_logprobs": (
        "answer",
        _set_logprob,
        lambda row: row.update(value_logprobs_nonfinite=True),
    ),
    "general_text.nll_sum": (
        "general_text",
        _set_nll,
        lambda row: row.update(nll_sum_nonfinite=True),
    ),
    "recall.loss": ("recall", _set_loss, lambda row: row.update(loss_nonfinite=True)),
    "recall.tokens.logprob": (
        "recall",
        _set_token_logprob,
        lambda row: row["tokens"][0].update(logprob_nonfinite=True),
    ),
}


@pytest.mark.parametrize("name", list(FLOAT_FIELDS))
def test_a_non_finite_number_is_written_only_as_null_with_its_flag(name, tmp_path):
    kind, put, flag = FLOAT_FIELDS[name]
    for number in BAD_NUMBERS:
        row = ROWS[kind]()
        put(row, number)
        with pytest.raises(rows.RowError, match="non-finite"):
            rows.write_rows(tmp_path / "bad.jsonl", kind, [row])
    assert not (tmp_path / "bad.jsonl").exists()

    row = ROWS[kind]()
    put(row, None)  # 표시 없는 null
    with pytest.raises(rows.RowError):
        rows.check_row(kind, row)
    flag(row)  # null과 표시의 짝
    rows.check_row(kind, row)

    row = ROWS[kind]()
    flag(row)  # 유한한 수에 표시
    with pytest.raises(rows.RowError):
        rows.check_row(kind, row)


@pytest.mark.parametrize("number", BAD_NUMBERS)
def test_the_builders_turn_non_finite_numbers_into_null_and_flag(number):
    built = rows.answer_row(
        question_id=QUESTION,
        reading="solo",
        condition="ctx",
        branch_id=None,
        output="",
        output_token_ids=[2],
        stop_reason="eos",
        first_logits_finite=False,
        value_logprobs=logprobs(number),
    )
    assert built["value_logprobs"]["red"] == {"lower": None, "capital": None}
    assert built["value_logprobs_nonfinite"] is True
    text = rows.general_text_row(branch_id=None, window=1, nll_sum=number, tokens=255)
    assert (text["nll_sum"], text["nll_sum_nonfinite"]) == (None, True)
    measured = rows.recall_row(
        branch_id=BRANCH,
        piece_id=P2,
        phase="after",
        loss=number,
        tokens=[{"start": 0, "end": 1, "logprob": number, "top1": False}],
    )
    assert (measured["loss"], measured["loss_nonfinite"]) == (None, True)
    assert measured["tokens"][0]["logprob"] is None
    assert measured["tokens"][0]["logprob_nonfinite"] is True


def test_non_finite_numbers_in_other_places_are_errors():
    bad = plan()
    bad["seeds"]["world_seed"] = float("nan")
    with pytest.raises(rows.RowError, match="non-finite"):
        rows.check_plan(bad)
    row = piece()
    row["token_counts"]["s135"] = float("inf")
    with pytest.raises(rows.RowError, match="non-finite"):
        rows.check_row("piece", row)


def test_a_skipped_question_keeps_a_row_without_results(tmp_path):
    row = rows.skipped_answer_row(
        question_id=QUESTION, reading="solo", condition="write", branch_id=BRANCH
    )
    assert row["output"] is None and row["not_generated"] == "diverged-write"
    assert all(
        row[name] is None
        for name in ("output_token_ids", "stop_reason", "first_logits_finite", "value_logprobs")
    )
    rows.write_rows(tmp_path / "a.jsonl", "answer", [row])
    assert rows.read_rows(tmp_path / "a.jsonl", "answer") == [row]
    with pytest.raises(rows.RowError):
        rows.check_row("answer", {**row, "output": "red"})
    with pytest.raises(rows.RowError):
        rows.check_row("answer", {**row, "condition": "base", "branch_id": None})


# --- 파일 ------------------------------------------------------------------------


@pytest.mark.parametrize("kind", list(ROWS))
def test_rows_are_written_with_sorted_keys_once(kind, tmp_path):
    path = tmp_path / "rows.jsonl"
    row = ROWS[kind]()
    rows.write_rows(path, kind, [row])
    line = path.read_text(encoding="utf-8")
    assert line.endswith("\n") and line.count("\n") == 1
    assert list(json.loads(line)) == sorted(row)
    assert rows.read_rows(path, kind) == [row]
    with pytest.raises(FileExistsError):
        rows.write_rows(path, kind, [row])
    assert [p.name for p in tmp_path.iterdir()] == ["rows.jsonl"]


def test_the_plan_is_written_once_and_read_back(tmp_path):
    path = tmp_path / "plan.json"
    rows.write_plan(path, plan())
    assert rows.read_plan(path) == plan()
    with pytest.raises(FileExistsError):
        rows.write_plan(path, plan())


def test_non_ascii_text_is_stored_as_it_is(tmp_path):
    row = piece()
    row["text"] = "종 Zelmun"
    rows.write_rows(tmp_path / "p.jsonl", "piece", [row])
    assert "종 Zelmun" in (tmp_path / "p.jsonl").read_text(encoding="utf-8")


def test_the_same_key_twice_is_an_error(tmp_path):
    with pytest.raises(rows.RowError, match="twice"):
        rows.write_rows(tmp_path / "a.jsonl", "answer", [answer(), answer()])


@pytest.mark.parametrize(
    "text, message",
    [
        ('{"a": 1}', "cut off"),
        ('{"a": NaN}\n', "NaN"),
        ('{"a": Infinity}\n', "Infinity"),
        ('{"a": 1, "a": 2}\n', "repeats"),
        ("not json\n", "not JSON"),
    ],
)
def test_a_broken_file_is_an_error(tmp_path, text, message):
    path = tmp_path / "x.jsonl"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(rows.RowError, match=message):
        rows.read_rows(path, "piece")


@pytest.mark.parametrize(
    "change",
    [
        lambda p: p["wrong_context"].update({"toy1-main-2000/c0": "toy1-main-2000/c0"}),
        lambda p: p["wrong_context"].update({"toy1-main-2000/c0": "toy1-main-2000/c1"}),
        lambda p: p["write_orders"]["block"].pop(),
        lambda p: p["write_orders"]["block"].append("toy1-main-2000/c0/r1"),
        lambda p: p["general_text_pieces"].append("toy1-main-2000/c0/p1"),
        lambda p: p["seeds"].update(world_seed=2001),
        lambda p: p["context_pieces"]["toy1-main-2000/c0"].reverse(),
        lambda p: p.update(conditions={}),
        lambda p: p["seeds"].update(sample_seed=1),
    ],
)
def test_a_wrong_plan_is_an_error(change):
    bad = copy.deepcopy(plan())
    change(bad)
    with pytest.raises(rows.RowError):
        rows.check_plan(bad)

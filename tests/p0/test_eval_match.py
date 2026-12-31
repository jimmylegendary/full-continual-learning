"""채점의 무결 검사(`fcl.bench.eval.integrity`): 장부의 대조 일곱, INVALID 사유, 세계 내용의 대조, 근거 자격.

run 폴더는 `test_eval_score.Harness`가 실제 runtime으로 만든다. 장부의 고장은 정상 run의 사본에 하나씩
심고 `DONE`의 목록도 맞춘다(목록 자체의 고장만 빼고). 세계 내용의 고장은 파일을 고치지 않고 세계와 다른
글을 runtime에 넣어 만든다.

근거 자격이 true로 나오는 run도 시험이 만든 기록이다. 실제 가중치를 돌린 것이 아니다.
"""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from fcl.bench.arms.adapter import TransformerAdapter
from fcl.bench.arms.manifest import arm_settings
from fcl.bench.eval import integrity, score
from fcl.contracts import canon
from fcl.contracts.adapter import StateChange, StateSize, arm_manifest_sha256
from fcl.runtime import manifest as records
from tests.p0 import runtime_doubles as doubles
from tests.p0.test_eval_score import (
    DOC_ITEMS,
    GIT,
    Breaking,
    Harness,
    copy_run,
    edit_json,
    edit_lines,
    f1,
    good,
    good_base,
    play,
    relist,
    reseal,
    save,
    scored,
    worlds,
)

__all__ = ["f1", "good", "good_base", "worlds"]  # 함께 쓰는 fixture

CHECKS = ("run_names", "done_files", "metrics", "tiers", "asked_items", "totals", "last_segment")


# --- (3) 장부의 대조 일곱 --------------------------------------------------------------------------


def _of_another_run(run):
    edit_lines(run / "metrics.jsonl", lambda rows: [{**row, "run_id": "r9"} for row in rows])
    relist(run)


def _end_mark_of_another_run(run):
    edit_json(run / "DONE", run_id="r9")


def _more_file(run):
    (run / "notes.txt").write_text("x")


def _changed_file(run):
    with open(run / "outputs/calls.jsonl", "ab") as stream:
        stream.write(b"{}\n")


def _gone_file(run):
    (run / "outputs/reasks.jsonl").unlink()


def _required_file_not_listed(run):
    (run / "outputs/reasks.jsonl").unlink()
    relist(run)


def _link(run):
    path = run / "outputs/reasks.jsonl"
    path.unlink()
    path.symlink_to(run / "outputs/calls.jsonl")


def _unread_end_mark(run):
    (run / "DONE").write_text("{")


def _call_row_dropped(run):
    def change(rows):
        first = next(row for row in rows if row["row_type"] == "call")
        return [row for row in rows if row is not first]

    edit_lines(run / "metrics.jsonl", change)
    relist(run)


def _tier_dropped(run):
    reseal(run, data__tiers=["in", "near"])


def _call_row_of_another_item(run):
    def change(rows):
        calls = [row for row in rows if row["row_type"] == "call"]
        assert calls[1]["item_or_piece_id"] == "F1-q1"  # near의 첫 문항
        calls[1]["item_or_piece_id"] = "F1-q2"
        return rows

    edit_lines(run / "metrics.jsonl", change)
    relist(run)


def _other_total(run):
    edit_json(run / "totals.json", model_ops=13)
    relist(run)


# 심은 원인 → 손으로 적은 (false인 대조, null인 대조). 나머지는 true다
BY_METRICS = {"tiers", "asked_items", "totals", "last_segment"}
FAULTS = {
    "(a) metrics": (_of_another_run, {"run_names"}, set()),
    "(a) DONE": (_end_mark_of_another_run, {"run_names"}, set()),
    "(b) more": (_more_file, {"done_files"}, set()),
    "(b) changed": (_changed_file, {"done_files"}, set()),
    "(b) gone": (_gone_file, {"done_files"}, set()),
    "(b) not listed": (_required_file_not_listed, {"done_files"}, set()),
    "(b) link": (_link, {"done_files"}, set()),
    "(b) unread": (_unread_end_mark, {"done_files"}, set()),
    "(c)": (_call_row_dropped, {"metrics"}, BY_METRICS),
    "(d)": (_tier_dropped, {"tiers"}, {"asked_items"}),
    "(e)": (_call_row_of_another_item, {"asked_items"}, set()),
    "(f)": (_other_total, {"totals"}, set()),
}


def check_table(meta, wrong, unseen):
    expected = {name: None if name in unseen else name not in wrong for name in CHECKS}
    assert meta["ledger_checks"] == expected


def test_a_whole_run_passes_the_seven(tmp_path, f1, good):
    result, meta = scored(copy_run(good, tmp_path), f1)
    check_table(meta, set(), set())
    assert result["ledger_match"] is True and result["invalid_reasons"] == []


@pytest.mark.parametrize(("plant", "wrong", "unseen"), FAULTS.values(), ids=FAULTS)
def test_one_fault_fails_its_own_comparison(tmp_path, f1, good, plant, wrong, unseen):
    run = copy_run(good, tmp_path)
    plant(run)
    result, meta = scored(run, f1, code=3)
    check_table(meta, wrong, unseen)
    assert result["ledger_match"] is False
    assert "LEDGER_MISMATCH" in result["invalid_reasons"]


def test_a_feed_after_the_last_question_fails_the_last_comparison(tmp_path, f1):
    """(g). 과제 뒤에 조각을 철회하고 투입을 닫은 run이다. DONE은 OK다."""
    harness = Harness(tmp_path, f1, arm="base")

    def retract(client):
        piece = harness.stream[-1]
        root = canon.root_id(piece.piece_id, piece.text)
        client.ok("source_retract", {"root_id": root, "reopen": True})
        client.ok("end_feed")

    run = harness.play(after=retract)
    assert records.read_done(run)["status"] == "OK"
    result, meta = scored(run, f1, code=3)
    check_table(meta, {"last_segment"}, set())
    assert result["ledger_match"] is False


def test_one_broken_check_does_not_stop_the_others():
    def broken():
        raise ZeroDivisionError

    steps = {name: broken if name in ("done_files", "totals") else lambda: None for name in CHECKS}
    results, reasons = integrity.run_checks(steps, {"world": True, "carried": True})
    assert results == {name: name not in ("done_files", "totals") for name in CHECKS}
    assert len(reasons) == 2 and all("ZeroDivisionError" in reason for reason in reasons)
    assert integrity.ledger_match(results) is False
    unread, _ = integrity.run_checks({name: lambda: None for name in CHECKS},
                                     {"world": True, "carried": False})  # fmt: skip
    assert unread == {name: None if name == "asked_items" else True for name in CHECKS}
    assert integrity.ledger_match(unread) is None


# --- (5) 그 밖의 INVALID 사유 ------------------------------------------------------------------------


def test_a_run_over_its_budget_is_invalid_although_it_ended_ok(tmp_path, f1):
    run = play(tmp_path, f1, budget={"calls": 11})  # 물을 것은 1 + 4 + 7 = 12건이다
    assert records.read_done(run)["status"] == "OK"
    result, _ = scored(run, f1, code=3)
    assert "예산 초과: calls 12 > 11" in result["invalid_reasons"]
    result, _ = scored(play(tmp_path / "within", f1, budget={"calls": 12}), f1)
    assert result["invalid_reasons"] == []


class Swelling(TransformerAdapter):
    """세 번째 조각까지 넣은 투입의 끝에서만 state가 커진다."""

    def end_feed(self):
        change = super().end_feed()
        return StateChange(StateSize(state_bytes=10**6)) if len(self._pieces) == 3 else change


def test_only_the_size_at_the_end_of_the_feed_is_over(tmp_path, f1):
    harness = Harness(tmp_path, f1, adapter=Swelling, budget={"state_bytes": 10**5})

    def feed(client, tier):
        if tier != "over2":
            return harness.feed(client, tier)
        piece = harness.stream[2]
        record = {"kind": "doc", "text": piece.text, "session": piece.session, "seq": piece.seq,
                  "piece_id": piece.piece_id}  # fmt: skip
        client.ok("experience_add", {"pieces": [record], "reopen": True})
        assert client.refused("end_feed") == "BUDGET_EXCEEDED"

    result, _ = scored(harness.play(feed=feed), f1, code=3)
    assert "예산 초과: state_bytes 1000000 > 100000" in result["invalid_reasons"]


class Mutating(TransformerAdapter):
    """마지막 문항에 답하면서 state를 바꾼다."""

    def ask(self, question, mode):
        if "Perrik blenked" in question.question:  # F1-q6
            self._pieces = self._pieces[1:]
        return super().ask(question, mode)


def test_the_reason_of_the_end_mark_is_carried(tmp_path, f1):
    run = play(tmp_path, f1, adapter=Mutating)
    done = records.read_done(run)
    assert done["status"] == "INVALID" and "STATE_MUTATED" in done["reason"]
    result, meta = scored(run, f1, code=3)
    assert f"DONE이 INVALID: {done['reason']}" in result["invalid_reasons"]
    assert "done_status" in meta["evidence_blockers"]


def test_a_manifest_changed_after_the_seal_is_invalid(tmp_path, f1, good):
    run = copy_run(good, tmp_path)
    edit_json(run / "manifest.json", execution__seeds__harness_seed=6)
    relist(run)
    result, meta = scored(run, f1, code=3)
    assert result["invalid_reasons"] == ["run manifest가 봉인한 것과 같은지 확인되지 않음"]
    assert result["ledger_match"] is True


@pytest.mark.parametrize("origin", ["pinned-revision", "random-init"])
def test_a_dirty_code_state_is_invalid_whatever_the_weights(tmp_path, f1, origin):
    dirty = {**GIT, "dirty": True, "diff_sha256": "e" * 64}
    result, _ = scored(play(tmp_path, f1, code=dirty, origin=origin), f1, code=3)
    assert "커밋하지 않은 코드로 돈 run (KS-02)" in result["invalid_reasons"]


ARM_REASON = "arm manifest의 hash가 지금 코드가 그 arm에 내는 설정의 것이 아님"


def test_the_arm_settings_are_those_of_the_code(tmp_path, f1, good):
    run = copy_run(good, tmp_path)
    other_arm = arm_manifest_sha256(arm_settings("base", False))
    for digest in ("0" * 64, other_arm):
        reseal(run, execution__arm_manifest_sha256=digest)
        result, meta = scored(run, f1, code=3)
        assert result["invalid_reasons"] == [ARM_REASON]
        assert meta["arm_manifest_compared"] is True and meta["question_match"] is None
    reseal(run, execution__arm_manifest_sha256=arm_manifest_sha256(arm_settings("ctx-full", True)))
    result, meta = scored(run, f1)  # chat template을 쓴 설정도 지금 코드의 것이다
    assert result["invalid_reasons"] == [] and meta["question_match"] is True


def test_another_group_is_not_compared_to_the_arm_settings(tmp_path, f1, good):
    run = copy_run(good, tmp_path)
    reseal(run, execution__group="hope", execution__arm="hope")
    result, meta = scored(run, f1)
    assert result["invalid_reasons"] == [] and meta["arm_manifest_compared"] is False
    assert meta["question_match"] is None and meta["evidence_blockers"] == ["question_match"]


def _drop_line(data):
    lines = data.splitlines(keepends=True)
    return b"".join([lines[0], *lines[2:]]), None


def _put(line):
    def change(data):
        lines = data.splitlines(keepends=True)
        return b"".join([lines[0], line, *lines[2:]]), "예측 파일의 2번째 줄"

    return change


def _repeat(data):
    lines = data.splitlines(keepends=True)
    return b"".join([lines[0], lines[0], *lines[2:]]), "예측 파일의 2번째 줄"


def _other_item(data):
    lines = data.splitlines(keepends=True)
    changed = lines[1].replace(b'"F1-q1"', b'"F1-q9"')
    return b"".join([lines[0], changed, *lines[2:]]), "예측 파일의 2번째 줄을 채점할 수 없음"


@pytest.mark.parametrize(
    "change",
    [_drop_line, _put(b"{\n"), _put(b"\xff\n"), _put(b'{"item_id":"F1-q1"}\n'), _repeat, _other_item],
    ids=["dropped", "json", "utf-8", "schema", "twice", "another item"],
)
def test_a_prediction_that_is_not_read_is_a_missing_item(tmp_path, f1, good, change):
    run = copy_run(good, tmp_path)
    data, reason = change((run / "outputs/predictions.jsonl").read_bytes())
    save(run / "outputs/predictions.jsonl", data)
    relist(run)
    result, _ = scored(run, f1, code=3)
    assert result["tiers"]["near"]["missing"] == ["F1-q1"]  # 둘째 줄의 문항
    assert result["invalid_reasons"][-1] == "MISSING_ITEMS"
    assert result["ledger_match"] is True
    if reason is not None:
        assert result["invalid_reasons"][0].startswith(reason)


def test_a_torn_or_absent_prediction_file_still_gets_a_result(tmp_path, f1, good):
    run = copy_run(good, tmp_path)
    path = run / "outputs/predictions.jsonl"
    save(path, path.read_bytes()[:-3])
    relist(run)
    result, _ = scored(run, f1, code=3)
    assert "예측 파일의 12번째 줄이 쓰다 만 줄임" in result["invalid_reasons"]
    assert result["tiers"]["over2"]["missing"] == ["F1-q6"]
    path.unlink()
    result, meta = scored(run, f1, code=3)
    assert "예측 파일을 읽지 못함 (FileNotFoundError)" in result["invalid_reasons"]
    assert [tier["missing"] for tier in result["tiers"].values()] == list(DOC_ITEMS.values())
    assert meta["ledger_checks"]["done_files"] is False


def test_a_tier_closed_without_a_question_is_invalid(tmp_path, f1):
    harness = Harness(tmp_path, f1)
    harness.asked_in = lambda tier: [] if tier == "over2" else DOC_ITEMS[tier]
    result, _ = scored(harness.play(), f1, code=3)
    assert "MISSING_ITEMS" in result["invalid_reasons"]
    assert result["tiers"]["over2"]["missing"] == DOC_ITEMS["over2"]


def test_every_reason_is_written_at_once(tmp_path, f1, good):
    run = copy_run(good, tmp_path)
    reseal(run, code__dirty=True, code__diff_sha256="e" * 64, execution__readout_mode=...,
           execution__arm_manifest_sha256="0" * 64, data__split_id="train")  # fmt: skip
    (run / "outputs/predictions.jsonl").unlink()
    (run / "totals.json").write_text("{")
    result, _ = scored(run, f1, code=3)
    found = "\n".join(result["invalid_reasons"])
    for reason in ("분할", "읽기 방식이 없음", "KS-02", ARM_REASON, "예측 파일을 읽지 못함",
                   "장부 대조 done_files", "장부 대조 totals", "LEDGER_MISMATCH",
                   "MISSING_ITEMS"):  # fmt: skip
        assert reason in found


# --- (7) 세계 내용의 대조 -----------------------------------------------------------------------------


@pytest.mark.parametrize("rendering", ["doc", "obs"])
def test_a_run_of_the_world_itself_matches(tmp_path, f1, rendering):
    run = play(tmp_path, f1, rendering=rendering)
    sizes = [row for row in doubles.lines(run / "metrics.jsonl")
             if row["row_type"] == "state" and row["input_index"] is None]  # fmt: skip
    assert sizes  # 투입 끝의 크기 행은 조각이 아니다
    _, meta = scored(run, f1)
    assert (meta["stream_match"], meta["question_match"]) == (True, True)
    assert (meta["stream_difference"], meta["question_difference"]) == (None, None)


def _feeding(harness, change):
    """`near` 칸의 새 조각을 `change`로 바꿔 넣는 걸음."""

    def feed(client, tier):
        place = harness.tiers.index(tier)
        start = harness.cuts[harness.tiers[place - 1]]["pieces"] if place else 0
        pieces = harness.stream[start : harness.cuts[tier]["pieces"]]
        harness.feed(client, tier, change(pieces) if tier == "near" else pieces)

    return feed


@pytest.mark.parametrize(
    ("change", "position"),
    [
        (lambda pieces: [*pieces[:3], replace(pieces[3], text="[Day 13] A door."), *pieces[4:]], 4),
        (lambda pieces: [pieces[0], pieces[2], pieces[1], *pieces[3:]], 2),
    ],
    ids=["text", "order"],
)
def test_other_pieces_than_those_of_the_world(tmp_path, f1, change, position):
    # base의 요청에는 조각이 없으므로 질문의 대조는 그대로 맞는다
    harness = Harness(tmp_path, f1, arm="base", rendering="obs")  # near에 열 조각, 첫 칸이다
    result, meta = scored(harness.play(feed=_feeding(harness, change)), f1)
    assert result["ledger_match"] is True and result["invalid_reasons"] == []
    assert (meta["stream_match"], meta["question_match"]) == (False, True)
    assert meta["stream_difference"] == {"kind": "piece", "tier": None, "position": position}
    assert meta["evidence_blockers"] == ["stream_match"]


def _asking(harness, **changes):
    """F1-q4를 세계와 다르게 묻는 걸음. `changes`는 (문항) → 새 값이다."""

    def ask(client, item_id):
        question = harness.questions[item_id]
        changed = {k: change(question) for k, change in changes.items()} if item_id == "F1-q4" else {}
        return harness.ask(client, item_id, **changed)

    return ask


def _other_option(question):
    return ("rang", *question.options[1:])


@pytest.mark.parametrize(
    ("mode", "changes"),
    [
        ("gen", {"question": lambda q: q.question.replace("quaf.", "quaf,")}),
        ("choice-gen", {"options": _other_option}),
        ("choice-pmi", {"question": lambda q: q.question.replace("quaf.", "quaf,")}),
        ("choice-pmi", {"options": _other_option}),
    ],
    ids=["gen text", "choice-gen option", "choice-pmi text", "choice-pmi option"],
)
def test_other_questions_than_those_of_the_world(tmp_path, f1, mode, changes):
    harness = Harness(tmp_path, f1, mode=mode)
    result, meta = scored(harness.play(ask=_asking(harness, **changes)), f1, mode)
    assert result["ledger_match"] is True and result["invalid_reasons"] == []
    assert (meta["stream_match"], meta["question_match"]) == (True, False)
    assert meta["question_difference"] == {"kind": "request", "item_id": "F1-q4", "tier": "near"}
    assert meta["evidence_blockers"] == ["question_match"]


def test_a_choice_pmi_run_of_ctx_full_passes_the_question_match(tmp_path, f1):
    run = play(tmp_path, f1, mode="choice-pmi")
    _, meta = scored(run, f1, "choice-pmi")
    assert (meta["question_match"], meta["evidence_eligible"]) == (True, True)

    def turn(lines):
        """첫 문항의 후보 둘을 거꾸로 부른 기록. `call_index`는 부른 차례라 파일의 자리에 남는다."""
        one, two = lines[:2]
        assert one["prompt_sha256"] == two["prompt_sha256"]
        assert one["continuation_sha256"] != two["continuation_sha256"]
        numbers = one["call_index"], two["call_index"]
        assert numbers == (1, 2)
        return [{**two, "call_index": 1}, {**one, "call_index": 2}, *lines[2:]]

    turned = copy_run(run, tmp_path / "turned")
    edit_lines(turned / "outputs/calls.jsonl", turn)
    relist(turned)
    result, meta = scored(turned, f1, "choice-pmi")
    assert result["ledger_match"] is True and meta["question_match"] is False
    assert meta["question_difference"] == {"kind": "request", "item_id": "F1-q2", "tier": "in"}


def test_an_answer_after_a_failed_question_is_not_vouched_for(tmp_path, f1):
    harness = Harness(tmp_path, f1, backend=Breaking)

    def ask(client, item_id):
        if harness.ask(client, item_id).error is not None:
            assert harness.ask(client, item_id).error is None

    run = harness.play(ask=ask)
    assert records.read_done(run)["status"] == "OK"
    result, meta = scored(run, f1)
    assert result["invalid_reasons"] == [] and result["ledger_match"] is True
    assert (meta["stream_match"], meta["question_match"]) == (True, False)
    assert meta["question_difference"] == {"kind": "ask-failed", "item_id": "F1-q4", "tier": "near"}


def test_a_piece_retracted_and_fed_again_in_the_next_tier(tmp_path, f1):
    harness = Harness(tmp_path, f1, arm="base")

    def feed(client, tier):
        if tier == "near":
            first = harness.stream[0]
            root = canon.root_id(first.piece_id, first.text)
            client.ok("source_retract", {"root_id": root, "reopen": True})
            client.ok("end_feed")
            harness.ask(client, "F1-q2")  # 마지막 구간이 과제로 남게 다시 묻는다
            return harness.feed(client, tier, harness.stream[:2])
        return harness.feed(client, tier)

    run = harness.play(feed=feed)
    assert records.read_done(run)["status"] == "OK"
    result, meta = scored(run, f1)
    assert result["ledger_match"] is True
    assert meta["stream_match"] is False and meta["stream_difference"]["kind"] == "rebuild"


def test_the_pieces_of_each_tier_are_compared():
    """`rebuild` 이벤트 없이 칸마다의 root 목록만 견준다."""
    one, two, three = "1" * 64, "2" * 64, "3" * 64
    expected = {"in": [one], "near": [two], "over2": [three]}
    assert integrity.tier_difference(expected, expected) is None
    again = {"in": [one], "near": [one, two], "over2": [three]}
    assert integrity.tier_difference(again, expected) == ("near", 1)
    moved = {"in": [one, two], "over2": [three]}  # 이어 붙인 열은 같다
    assert integrity.tier_difference(moved, expected) == ("in", 2)


def test_the_tier_of_each_piece_counts_when_the_whole_order_is_right(f1, good):
    run, world = integrity.open_run(good), integrity.World(f1, "doc")
    found = integrity.read_records(run, ended=True)
    assert integrity.compare_stream(run, found, world) is None
    world.cuts["in"]["pieces"] = 2  # run은 그 조각을 다음 칸에서 넣었다
    assert integrity.compare_stream(run, found, world) == {
        "kind": "tier", "tier": "in", "position": 2
    }  # fmt: skip


# --- 손으로 고친 줄이 있는 기록 ------------------------------------------------------------------------

# 읽은 값이 dict의 key, set의 원소, 결과 레코드의 값이 될 수 없는 줄 하나를 덧붙인다:
# (파일, 줄) → (stream_match, question_match). null은 견주지 못한 것이다
ODD_LINES = {
    "calls index": ("outputs/calls.jsonl", {"call_index": [1]}, (True, None)),
    "failed item": ("events.jsonl", {"event": "ask-failed", "item_id": [1], "tier": "in"},
                    (True, None)),
    "failed tier": ("events.jsonl", {"event": "ask-failed", "item_id": "F1-q1", "tier": {}},
                    (True, None)),
    "rebuild tier list": ("events.jsonl", {"event": "rebuild", "tier": [1]}, (False, True)),
    "rebuild tier name": ("events.jsonl", {"event": "rebuild", "tier": "far"}, (False, True)),
}  # fmt: skip


@pytest.mark.parametrize(("name", "line", "matches"), ODD_LINES.values(), ids=ODD_LINES)
@pytest.mark.parametrize("listed", [False, True], ids=["changed after DONE", "in DONE"])
def test_an_odd_line_does_not_stop_the_score(tmp_path, f1, good, name, line, matches, listed):
    run = copy_run(good, tmp_path)
    with open(run / name, "ab") as stream:
        stream.write(canon.json_bytes(line) + b"\n")
    if listed:
        relist(run)
    result, meta = scored(run, f1, code=0 if listed else 3)
    check_table(meta, set() if listed else {"done_files"}, set())
    assert result["ledger_match"] is listed
    assert (meta["stream_match"], meta["question_match"]) == matches
    assert meta["evidence_eligible"] is False
    if matches[0] is False:  # 칸이 아닌 값은 싣지 않는다
        assert meta["stream_difference"] == {"kind": "rebuild", "tier": None, "position": None}


@pytest.mark.parametrize("name", ["compare_stream", "compare_questions"])
def test_a_comparison_that_breaks_is_not_seen(tmp_path, f1, good, monkeypatch, name):
    def broken(*given):
        raise RuntimeError("the comparison broke")

    monkeypatch.setattr(integrity, name, broken)
    result, meta = scored(copy_run(good, tmp_path), f1)
    unseen = "stream_match" if name == "compare_stream" else "question_match"
    assert meta[unseen] is None and meta["evidence_blockers"] == [unseen]
    assert result["invalid_reasons"] == []


def test_a_broken_count_of_what_could_be_carried_is_a_reason(tmp_path, f1, good, monkeypatch):
    def broken(*given, **named):
        raise RuntimeError("the plan broke")

    monkeypatch.setattr(score, "plan_carry", broken)
    result, _ = scored(copy_run(good, tmp_path), f1, code=3)
    assert result["invalid_reasons"] == ["옮길 수 있는 문항을 다시 계산하지 못함: RuntimeError"]


# --- (6) 근거 자격 -------------------------------------------------------------------------------------


def test_a_record_that_meets_every_condition_is_eligible(tmp_path, f1, good):
    # 시험이 만든 기록이다. 대역 backend가 가중치의 출처를 pinned-revision이라고 적었을 뿐이다
    result, meta = scored(copy_run(good, tmp_path), f1)
    assert (meta["evidence_eligible"], meta["evidence_blockers"]) == (True, [])
    assert meta["rehearsal"] is False
    assert (result["status"], result["grade"]) == ("NOT RUN", 0)


def test_a_random_init_run_is_a_rehearsal(tmp_path, f1):
    _, meta = scored(play(tmp_path, f1, origin="random-init"), f1)
    assert (meta["evidence_eligible"], meta["rehearsal"]) == (False, True)
    assert meta["evidence_blockers"] == ["weights_origin"]


@pytest.mark.parametrize(
    ("places", "blockers", "code"),
    [
        ({"model__weights_origin": ...}, ["weights_origin"], 0),
        ({"code__source": "test"}, ["code_source"], 0),
        ({"code__source": ...}, ["code_source"], 0),
        ({"code__source": "bootstrap"}, [], 0),
        (
            {"code__dirty": True, "code__diff_sha256": "e" * 64},
            ["invalid_reasons", "code_dirty"],
            3,
        ),
        ({"data__split_id": "train"}, ["invalid_reasons"], 3),
    ],
    ids=["no origin", "test code", "no source", "bootstrap", "dirty", "invalid"],
)
def test_each_condition_blocks_by_its_name(tmp_path, f1, good, places, blockers, code):
    run = copy_run(good, tmp_path)
    reseal(run, **places)
    _, meta = scored(run, f1, code=code)
    assert meta["evidence_blockers"] == blockers
    assert meta["evidence_eligible"] is (not blockers) and meta["rehearsal"] is False


def test_a_busy_host_is_marked(tmp_path, f1, good):
    run = copy_run(good, tmp_path)
    for value in (True, False):

        def change(events, value=value):
            return [{**e, "contaminated": value} if "contaminated" in e else e for e in events]

        edit_lines(run / "events.jsonl", change)
        relist(run)
        assert scored(run, f1)[1]["contaminated"] is value


def test_the_meta_record_is_closed(tmp_path, f1, good):
    _, meta = scored(copy_run(good, tmp_path), f1)
    assert json.loads(canon.json_bytes(meta)) == meta
    with pytest.raises(score.FormatError):
        score.write_meta(tmp_path / "meta.json", {**meta, "note": 1})

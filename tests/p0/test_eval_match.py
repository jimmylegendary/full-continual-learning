"""채점의 무결 검사(`fcl.bench.eval.integrity`): 장부의 대조 여덟, INVALID 사유, 세계 내용의 대조, 근거 자격.

run 폴더는 `test_eval_score.Harness`가 실제 runtime으로 만든다. 장부의 고장은 정상 run의 사본에 하나씩
심고 `DONE`의 목록도 맞춘다(목록 자체의 고장만 빼고). 세계 내용의 고장은 파일을 고치지 않고 세계와 다른
글을 runtime에 넣어 만든다.

근거 자격이 true로 나오는 run도 시험이 만든 기록이다. 실제 가중치를 돌린 것이 아니다.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from dataclasses import replace
from types import SimpleNamespace

import pytest

from fcl.bench.arms.adapter import TransformerAdapter
from fcl.bench.arms.carry import request_parts
from fcl.bench.arms.manifest import arm_settings
from fcl.bench.eval import integrity, score
from fcl.contracts import canon, ledger, registry
from fcl.contracts.adapter import (
    Answer,
    Capabilities,
    GeneratedText,
    StateChange,
    StateSize,
    arm_manifest_sha256,
)
from fcl.contracts.askback import render_askback
from fcl.contracts.prompt import ANSWER_CUE
from fcl.runtime import manifest as records
from tests.p0 import runtime_doubles as doubles
from tests.p0.test_eval_score import (
    DOC_ITEMS,
    GIT,
    Breaking,
    Harness,
    Scripted,
    copy_run,
    edit_json,
    edit_lines,
    f1,
    good,
    good_base,
    interim,
    play,
    relist,
    reseal,
    save,
    scored,
    worlds,
)
from tests.p0.test_runtime_probe import Probing

__all__ = ["f1", "good", "good_base", "worlds"]  # 함께 쓰는 fixture

CHECKS = (
    "run_names", "done_files", "metrics", "tiers", "asked_items", "totals", "last_segment",
    "made_texts",
)


# --- (3) 장부의 대조 여덟 --------------------------------------------------------------------------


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


def test_a_whole_run_passes_the_eight(tmp_path, f1, good):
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


class SilentAgain(Probing):
    """같은 문항을 두 번째로 물으면 불가로 답한다."""

    def __init__(self):
        super().__init__()
        self.seen = set()

    def ask(self, question, mode):
        if question.item_id in self.seen:
            return Answer("", None, "unavailable")
        self.seen.add(question.item_id)
        return super().ask(question, mode)


def probe(harness, client, tier):
    items = [harness.questions[item].to_record() for item in harness.cuts[tier]["item_ids"]]
    client.ok("fork_probe", {"questions": items, "mode": "gen"})


@pytest.mark.parametrize(("adapter", "again", "whole"), [
    (Probing, "probe", False), (Probing, "ask", True), (SilentAgain, "ask", True),
], ids=["probed", "asked", "asked and unavailable"])  # fmt: skip
def test_a_probe_after_a_reopening_is_not_an_ask(tmp_path, f1, adapter, again, whole):
    """다시 연 Sleep 뒤에 복사본에만 물은 칸의 답은 마지막 state의 것이 아니다."""
    harness = Harness(tmp_path, f1, tiers=["in", "near"], adapter=adapter)

    def feed(client, tier):
        if tier == "near":  # in의 질문 뒤다
            client.ok("sleep", {"reopen": True})
            client.ok("end_feed")
            if again == "probe":
                probe(harness, client, "in")
            else:
                assert harness.ask(client, harness.cuts["in"]["item_ids"][0]).error is None
        harness.feed(client, tier)

    run = harness.play(feed=feed)
    assert records.read_done(run)["status"] == "OK"
    rows = [r for r in doubles.metrics(tmp_path) if (r["row_type"], r.get("tier")) == ("segment", "in")]
    assert [(r["segment"], r["n_inputs"]) for r in rows[-2:]] == [("feed", 0), ("task", 0)]
    result, meta = scored(run, f1, code=0 if whole else 3)
    check_table(meta, set() if whole else {"last_segment"}, set())
    if whole:
        assert result["invalid_reasons"] == []
    else:
        assert [reason for reason in result["invalid_reasons"] if "last_segment" in reason]


def test_an_unfinished_tier_that_was_only_probed_is_not_an_asked_one(tmp_path, f1):
    harness = Harness(tmp_path, f1, tiers=["in", "near"], adapter=Probing)
    with doubles.running(**harness.arguments) as client:
        client.ok("session_start", harness.payload)
        harness.feed(client, "in")
        probe(harness, client, "in")
        client.ok("status")
        shutil.copytree(harness.run, tmp_path / "probed/r1")
        harness.ask(client, "F1-q2")
        shutil.copytree(harness.run, tmp_path / "asked/r1")
    interim(tmp_path / "probed/r1", f1, tmp_path / "probed.json", code=2)  # 다 물은 칸이 없다
    result, _ = interim(tmp_path / "asked/r1", f1, tmp_path / "asked.json")
    assert list(result["tiers"]) == ["in"]

    # 옮긴 문항만으로 칸이 찬 때에도 복사본에 물은 것은 물은 것이 아니다
    world = SimpleNamespace(item_ids=lambda tier: ("q1",))
    moved = [SimpleNamespace(item_id="q1", tier="near")]
    told = {"event": "probed", "segment": "task", "tier": "near"}
    opened = {**told, "event": "segment-open"}
    asked = {"event": "asked", "item_id": "q2", "tier": "near"}
    for events, expected in (([opened, told], []), ([opened, asked], ["near"])):
        found = SimpleNamespace(events=events)
        assert score._asked_tiers(world, ["near"], found, moved) == expected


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
    assert meta["question_match"] is True and meta["evidence_blockers"] == []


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
           execution__arm_manifest_sha256="0" * 64)  # fmt: skip
    (run / "outputs/predictions.jsonl").unlink()
    (run / "totals.json").write_text("{")
    result, _ = scored(run, f1, code=3)
    found = "\n".join(result["invalid_reasons"])
    for reason in ("읽기 방식이 없음", "KS-02", ARM_REASON, "예측 파일을 읽지 못함",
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
    "calls index": ("outputs/calls.jsonl", {"call_index": [1]}, (True, False)),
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


def test_a_broken_count_of_what_could_be_carried_is_a_reason(tmp_path, f1, good_base, monkeypatch):
    def broken(*given, **named):
        raise RuntimeError("the plan broke")

    monkeypatch.setattr(score, "plan_carry", broken)
    result, meta = scored(copy_run(good_base, tmp_path), f1, code=3)
    assert set(result["invalid_reasons"]) == {
        "옮길 수 있는 문항을 다시 계산하지 못함: RuntimeError",
        "옮긴 기록의 1번째 줄(F1-q2): 독립적으로 계산한 옮김 계획에 없는 줄임",
        "옮긴 기록의 2번째 줄(F1-q1): 독립적으로 계산한 옮김 계획에 없는 줄임",
        "옮긴 기록의 3번째 줄(F1-q2): 독립적으로 계산한 옮김 계획에 없는 줄임",
        "옮긴 기록의 4번째 줄(F1-q4): 독립적으로 계산한 옮김 계획에 없는 줄임",
        "옮긴 기록의 5번째 줄(F1-q5): 독립적으로 계산한 옮김 계획에 없는 줄임",
        "장부 대조 asked_items: near 칸에서 물은 문항이 물어야 할 것과 다름: ['F1-q2']",
        "LEDGER_MISMATCH",
        "MISSING_ITEMS",
    }
    assert meta["carried_items"] == {}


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
        ({"execution__seeds__world_seed": 7}, ["invalid_reasons"], 3),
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


# --- 답의 기록 ---------------------------------------------------------------------------------


def _question_difference(run, world, mode, item, kind, *, tier="near"):
    result, meta = scored(run, world, mode)
    assert result["invalid_reasons"] == [] and result["ledger_match"] is True
    assert meta["question_match"] is (kind is None)
    assert meta["question_difference"] == (
        None if kind is None else {"kind": kind, "item_id": item, "tier": tier}
    )
    if kind is not None:
        assert meta["evidence_eligible"] is False


def _edit_prediction(run, item, change):
    def edited(lines):
        line = next(line for line in lines if line["item_id"] == item)
        change(line)
        return lines

    edit_lines(run / "outputs/predictions.jsonl", edited)


def _edit_metrics(run, change):
    path = run / "metrics.jsonl"
    edit_lines(path, change)
    totals = ledger.report_totals(ledger.parse_metrics(path.read_bytes()))
    save(run / "totals.json", canon.json_bytes(totals) + b"\n")


def _text_hash(text):
    return canon.sha256_hex(text.encode())


def _arm_text(harness, item, tier):
    parts = request_parts(
        harness.arm, harness.stream[:harness.cuts[tier]["pieces"]], harness.questions[item],
        harness.mode, chat_template=False,
    )  # fmt: skip
    return parts["context" if harness.mode == "choice-pmi" else "prompt"]


@pytest.mark.parametrize(
    ("mode", "case"),
    [
        ("gen", "unchanged"), ("choice-gen", "unchanged"), ("choice-pmi", "unchanged"),
        ("choice-gen", "retry"), ("gen", "retry-skipped"),
        ("gen", "raw-text"), ("choice-gen", "extra-retry"), ("gen", "missing-retry"),
        ("gen", "other-retry"), ("choice-gen", "retry-request"),
        ("choice-pmi", "conditional"), ("choice-pmi", "prior"),
        ("choice-pmi", "swap-options"), ("choice-pmi", "tokens"),
    ],
)
def test_an_answer_that_the_model_did_not_give_is_not_evidence(tmp_path, f1, mode, case):
    harness = Harness(tmp_path, f1, mode=mode, tiers=["near"])
    item, other = harness.asked_in("near")[:2]
    questions = harness.arguments["open_backend"].answers
    text = harness.questions[item].question
    questions[harness.questions[other].question] = "glowed"
    if case in {"retry", "retry-skipped", "missing-retry", "other-retry", "retry-request"}:
        questions[text] = (("?" + " word" * 80) if case == "retry-skipped" else "?", "rang")
    elif mode == "choice-pmi":
        questions[text] = harness.questions[item].options[0]
    if case == "retry-skipped":
        longest = max(len(_arm_text(harness, q, "near").split()) for q in harness.asked_in("near"))
        harness.payload["served_w"] = longest + 40
    run = harness.play()
    predictions = doubles.lines(run / "outputs/predictions.jsonl")
    prediction = next(line for line in predictions if line["item_id"] == item)
    if case == "retry":
        assert (prediction["raw_text"], prediction["retry_texts"]) == ("?", ["rang"])
    if case == "retry-skipped":
        assert prediction["raw_text"].startswith("? word") and prediction["retry_texts"] == []
        assert not any(event["event"] == "unavailable"
                       for event in doubles.lines(run / "events.jsonl"))  # fmt: skip
    if case in {"unchanged", "retry", "retry-skipped"}:
        _question_difference(run, f1, mode, item, None)
        return

    def change(line):
        if case == "raw-text":
            line["raw_text"] += "!"
        elif case == "extra-retry":
            assert line["retry_texts"] == []
            line["retry_texts"] = ["rang"]
        elif case == "missing-retry":
            assert line["retry_texts"] == ["rang"]
            line["retry_texts"] = []
        elif case == "other-retry":
            raw = doubles.lines(run / "outputs/calls.jsonl")
            line["retry_texts"] = [next(r["text"] for r in raw if r["item_or_piece_id"] == other)]
        else:
            one, two, *_ = line["logprobs_by_option"]
            if case == "swap-options":
                assert one["ll_cond_sum"] != two["ll_cond_sum"]
                one["ll_cond_sum"], two["ll_cond_sum"] = two["ll_cond_sum"], one["ll_cond_sum"]
            else:
                field = {"conditional": "ll_cond_sum", "prior": "ll_prior_sum",
                         "tokens": "n_tokens"}[case]  # fmt: skip
                one[field] += 1

    if case == "retry-request":
        def other_hash(lines):
            retry = next(line for line in lines if line["retry_index"] == 1)
            retry["prompt_sha256"] = "0" * 64
            return lines

        edit_lines(run / "outputs/calls.jsonl", other_hash)
    else:
        _edit_prediction(run, item, change)
    relist(run)
    _question_difference(run, f1, mode, item, "answer")


@pytest.mark.parametrize("mode", ["gen", "choice-pmi"])
@pytest.mark.parametrize("wrong_request", [False, True], ids=["answer", "request"])
def test_duplicate_raw_answers_do_not_vouch_for_a_prediction(tmp_path, f1, mode, wrong_request):
    harness = Harness(tmp_path, f1, mode=mode, tiers=["in"])
    (item,) = harness.asked_in("in")
    run = harness.play()
    altered_text, altered_score = "glowed", -42.0

    def duplicate(lines):
        first = lines[0]
        if wrong_request:
            field = "prompt_sha256" if mode == "gen" else "continuation_sha256"
            first[field] = "0" * 64
        forged = dict(first)
        if mode == "gen":
            assert first["text"] != altered_text
            forged["text"] = altered_text
        else:
            assert first["call_kind"] == "loglik" and first["prompt_sha256"] != _text_hash(ANSWER_CUE)
            forged["ll_sum"] = altered_score
        return [*lines, forged]

    def predict(line):
        if mode == "gen":
            line["raw_text"] = altered_text
        else:
            line["logprobs_by_option"][0]["ll_cond_sum"] = altered_score

    edit_lines(run / "outputs/calls.jsonl", duplicate)
    _edit_prediction(run, item, predict)
    relist(run)
    _question_difference(run, f1, mode, item, "request" if wrong_request else "answer", tier="in")


def test_raw_call_kind_must_match_its_ledger_row(tmp_path, f1):
    harness = Harness(tmp_path, f1, tiers=["in"])
    (item,) = harness.asked_in("in")
    run = harness.play()
    edit_lines(run / "outputs/calls.jsonl", lambda lines: [{**lines[0], "call_kind": "train"}])
    relist(run)
    _question_difference(run, f1, "gen", item, "answer", tier="in")


@pytest.mark.parametrize("wrong_request", [False, True], ids=["answer", "request"])
def test_an_extra_raw_call_cannot_vouch_for_a_prediction(tmp_path, f1, wrong_request):
    harness = Harness(tmp_path, f1, tiers=["in"])
    (item,) = harness.asked_in("in")
    run = harness.play()
    forged_text = "glowed"

    def extra(lines):
        (original,) = lines
        assert original["call_index"] == 1 and original["text"] != forged_text
        forged = {**original, "text": forged_text}
        if wrong_request:
            forged["prompt_sha256"] = "0" * 64
        return [forged, {**original, "call_index": 2}]

    edit_lines(run / "outputs/calls.jsonl", extra)
    _edit_prediction(run, item, lambda line: line.update(raw_text=forged_text))
    relist(run)
    _question_difference(run, f1, "gen", item, "request" if wrong_request else "answer", tier="in")


@pytest.mark.parametrize("line", [
    pytest.param(b'{}', id="missing-index"),
    pytest.param(b'{"call_index":"2"}', id="string-index"),
    pytest.param(b'{"call_index":null}', id="null-index"),
    pytest.param(b'{"call_index":[]}', id="list-index"),
    pytest.param(b'{"call_index":{}}', id="object-index"),
    pytest.param(b'{', id="invalid-json"),
    pytest.param(b'[]', id="non-object"),
])
def test_every_raw_call_line_must_pair_with_the_ledger(tmp_path, f1, line):
    harness = Harness(tmp_path, f1, tiers=["in"])
    (item,) = harness.asked_in("in")
    run = harness.play()
    path = run / "outputs/calls.jsonl"
    save(path, path.read_bytes() + line + b"\n")
    relist(run)
    _question_difference(run, f1, "gen", item, "answer", tier="in")


@pytest.mark.parametrize("index", [True, 1.0, None], ids=["bool", "float", "missing-line"])
def test_the_first_raw_call_must_have_its_integer_index(tmp_path, f1, index):
    harness = Harness(tmp_path, f1, tiers=["in"])
    (item,) = harness.asked_in("in")
    run = harness.play()
    path = run / "outputs/calls.jsonl"
    edit_lines(path, lambda lines: [] if index is None else [{**lines[0], "call_index": index}])
    relist(run)
    _question_difference(run, f1, "gen", item, "answer", tier="in")


class FeedSleepCalls(TransformerAdapter):
    def capabilities(self):
        return replace(super().capabilities(), sleep=True)

    def feed_piece(self, piece):
        self._backend.generate(piece.text, max_new_tokens=8)
        return super().feed_piece(piece)

    def sleep(self):
        self._backend.generate("Review what was retained.", max_new_tokens=8)
        return self._change()


@pytest.mark.parametrize("wrong", [None, "feed", "sleep"])
def test_feed_and_sleep_calls_pair_without_request_hashes(tmp_path, f1, wrong):
    harness = Harness(tmp_path, f1, tiers=["in"], adapter=FeedSleepCalls)
    (item,) = harness.asked_in("in")

    def feed(client, tier):
        harness.feed(client, tier)
        client.ok("sleep", {"reopen": True})
        client.ok("end_feed")

    def ask(client, item):
        assert harness.ask(client, item).error is None

    run = harness.play(feed=feed, ask=ask)
    calls = [row for row in doubles.metrics(tmp_path) if row["row_type"] == "call"]
    assert {row["segment"] for row in calls} == {"feed", "sleep", "task"}

    def without_hashes(lines):
        for line, row in zip(lines, calls, strict=True):
            if row["segment"] != "task":
                del line["prompt_sha256"], line["input_sha256"]
            if row["segment"] == wrong:
                assert line["item_or_piece_id"] != "other"
                line["item_or_piece_id"] = "other"
        return lines

    edit_lines(run / "outputs/calls.jsonl", without_hashes)
    relist(run)
    _question_difference(run, f1, "gen", item, "answer" if wrong else None, tier="in")


class NullSourceCalls(TransformerAdapter):
    make_text = False

    def end_feed(self):
        self._backend.generate("Review the training inputs.", max_new_tokens=8)
        return super().end_feed()

    def capabilities(self):
        return replace(super().capabilities(), sleep=True)

    def sleep(self):
        text = self._backend.generate("Review the retained inputs.", max_new_tokens=8).text
        made = (GeneratedText(text, generation_index=1),) if self.make_text else ()
        return replace(self._change(), made=made)


@pytest.mark.parametrize(("segment", "made"), [
    pytest.param("feed", False, id="training"),
    pytest.param("sleep", False, id="sleep"),
    pytest.param("sleep", True, id="sleep-with-made"),
])  # fmt: skip
def test_a_null_raw_item_or_piece_id_must_be_explicit(tmp_path, f1, monkeypatch, segment, made):
    monkeypatch.setattr(NullSourceCalls, "make_text", made)
    harness = Harness(tmp_path, f1, tiers=["in"], adapter=NullSourceCalls)
    (item,) = harness.asked_in("in")

    def feed(client, tier):
        harness.feed(client, tier)
        client.ok("sleep", {"reopen": True})
        client.ok("end_feed")

    run = harness.play(feed=feed)
    target = next(
        row["call_index"] for row in doubles.metrics(tmp_path)
        if row["row_type"] == "call" and row["segment"] == segment and row["item_or_piece_id"] is None
    )
    raw_path = run / "outputs/calls.jsonl"

    def without_hashes(lines):
        (line,) = [entry for entry in lines if entry["call_index"] == target]
        assert "item_or_piece_id" in line and line["item_or_piece_id"] is None
        del line["prompt_sha256"], line["input_sha256"]
        return lines

    edit_lines(raw_path, without_hashes)
    relist(run)
    _question_difference(run, f1, "gen", item, None, tier="in")

    def without_key(lines):
        line = next(entry for entry in lines if entry["call_index"] == target)
        assert line.pop("item_or_piece_id") is None
        return lines

    edit_lines(raw_path, without_key)
    relist(run)
    if made:
        result, meta = scored(run, f1, code=3)
        assert meta["ledger_checks"]["made_texts"] is False and result["ledger_match"] is False
        assert any("does not match its raw generation" in reason for reason in result["invalid_reasons"])
        assert meta["question_match"] is False and meta["evidence_eligible"] is False
    else:
        _question_difference(run, f1, "gen", item, "answer", tier="in")


class NoLength(TransformerAdapter):
    """실제로 센 수 없이 불가인 답을 낸다."""

    decline = None
    counted_before = None

    def ask(self, question, mode):
        if question.item_id == self.decline:
            return self._decline()
        answer = super().ask(question, mode)
        if answer.response_kind == "unavailable":
            self.counted_before = answer.trace["unavailable"]
        return answer

    def _decline(self):
        return Answer("", None, "unavailable")


class InventedLength(NoLength):
    def _decline(self):
        return Answer("", None, "unavailable", trace={"unavailable": {
            "text_sha256": _text_hash("Text the backend never saw."),
            "tokens_in": 5000, "reserve_tokens": 40, "served_w": self._backend.spec.served_w,
        }})  # fmt: skip


class EarlierLength(NoLength):
    def _decline(self):
        assert self.counted_before is not None
        return Answer("", None, "unavailable", trace={"unavailable": self.counted_before})


class InflatedLength(NoLength):
    def ask(self, question, mode):
        if question.item_id != self.decline:
            return super().ask(question, mode)
        text = request_parts(
            self._arm, self._pieces, question, mode, chat_template=self._chat_template
        )["prompt"]
        tokens = self._backend.count_tokens(text)
        assert tokens + 40 <= self._backend.spec.served_w
        return Answer("", None, "unavailable", trace={"unavailable": {
            "text_sha256": _text_hash(text),
            "tokens_in": 5000, "reserve_tokens": 40, "served_w": self._backend.spec.served_w,
        }})  # fmt: skip


def _unavailable_events(run):
    return [e for e in doubles.lines(run / "events.jsonl") if e["event"] == "unavailable"]


@pytest.mark.parametrize(
    ("mode", "case", "adapter"),
    [
        ("gen", "valid", TransformerAdapter), ("choice-pmi", "valid", TransformerAdapter),
        ("gen", "no-count", NoLength), ("gen", "invented-hash", InventedLength),
        ("gen", "earlier-hash", EarlierLength), ("gen", "inflated-count", InflatedLength),
        ("gen", "other-hash", TransformerAdapter), ("gen", "within-limit", TransformerAdapter),
        ("gen", "missing-event", TransformerAdapter), ("gen", "wrong-reserve", TransformerAdapter),
        ("gen", "wrong-window", TransformerAdapter),
    ],
)
def test_an_unavailable_answer_needs_a_counted_length(tmp_path, f1, monkeypatch, mode, case, adapter):
    harness = Harness(tmp_path, f1, mode=mode, tiers=["near"], adapter=adapter)
    first, second = harness.asked_in("near")[:2]
    item = second if case == "earlier-hash" else first
    text = _arm_text(harness, item, "near")
    n = len(text.split())
    if adapter is TransformerAdapter or case == "earlier-hash":
        # 이 칸의 문항은 모두 한도를 넘는다. 둘째가 앞의 계수를 빌려 쓰는 사례만 예외다.
        shortest = min(len(_arm_text(harness, q, "near").split()) for q in harness.asked_in("near"))
        harness.payload["served_w"] = shortest + 39
    if adapter is not TransformerAdapter:
        monkeypatch.setattr(adapter, "decline", item)
    run = harness.play()
    events = _unavailable_events(run)
    window = harness.payload["served_w"]
    if case in {"no-count", "invented-hash", "earlier-hash"}:
        assert not any(e["item_id"] == item for e in events)
        _question_difference(run, f1, mode, item, "unavailable")
        return
    (event,) = [e for e in events if e["item_id"] == item]
    assert {k: v for k, v in event.items() if k != "at"} == {
        "event": "unavailable", "item_id": item, "tier": "near", "ask_index": 1,
        "text_sha256": _text_hash(text), "tokens_in": n, "reserve_tokens": 40, "served_w": window,
    }  # fmt: skip
    if case == "inflated-count":
        _question_difference(run, f1, mode, item, "unavailable")
        return
    assert n + 40 > window
    assert (run / "outputs/calls.jsonl").read_bytes() == b""
    if case == "valid":
        _question_difference(run, f1, mode, item, None)
        return

    def change(lines):
        first = next(e for e in lines if e["event"] == "unavailable")
        if case == "missing-event":
            return [e for e in lines if e is not first]
        fields = {
            "other-hash": {"text_sha256": _text_hash(_arm_text(harness, second, "near"))},
            "within-limit": {"tokens_in": window - 40},
            "wrong-reserve": {"reserve_tokens": 41},
            "wrong-window": {"served_w": window + 1},
        }
        first.update(fields[case])
        return lines

    edit_lines(run / "events.jsonl", change)
    relist(run)
    _question_difference(run, f1, mode, item, "unavailable")


class RefusedFirst(TransformerAdapter):
    refused = False

    def ask(self, question, mode):
        if not self.refused:
            self.refused = True
            return Answer("", None, "unavailable")
        return super().ask(question, mode)


class CalledThenRefused(TransformerAdapter):
    def ask(self, question, mode):
        assert super().ask(question, mode).response_kind == "answer"
        return Answer("", None, "unavailable")


@pytest.mark.parametrize(
    ("first", "second", "suspend"),
    [
        ("counted", "answer", False), ("answer", "counted", False),
        ("counted", "counted", False), ("unsupported", "counted", False),
        ("called", None, False), ("counted", "answer", True),
    ],
    ids=["unavailable-then-answer", "answer-then-unavailable", "both-unavailable",
         "first-lacks-proof", "called-first", "resume"],  # fmt: skip
)
def test_asking_again_does_not_change_the_evidence_of_the_first_answer(
    tmp_path, f1, first, second, suspend,
):
    adapter = {"unsupported": RefusedFirst, "called": CalledThenRefused}.get(first, TransformerAdapter)
    harness = Harness(tmp_path, f1, arm="base", tiers=["in"], adapter=adapter)
    (item,) = harness.asked_in("in")
    text = _arm_text(harness, item, "in")
    harness.payload["served_w"] = len(text.split()) + (39 if first in {"counted", "unsupported"} else 40)
    config = harness.arguments["config"]
    question = harness.questions[item].question
    if second == "answer":
        question = "What?"
    elif first == "answer":
        question += " long question"
    with doubles.running(**{
        **harness.arguments, "config": replace(config, on_shutdown="suspend" if suspend else "close")
    }) as client:
        client.ok("session_start", harness.payload)
        harness.feed(client, "in")
        response = harness.ask(client, item)
        assert response.error is None
        if second is not None and not suspend:
            assert harness.ask(client, item, question=question).error is None
        client.ok("shutdown")
    if suspend:
        assert not (harness.run / "DONE").exists()
        with doubles.running(**harness.arguments) as client:
            client.ok("session_start", harness.payload)
            client.ok("restore")
            client.ok("end_feed")
            assert harness.ask(client, item, question=question).error is None
            client.ok("shutdown")

    (prediction,) = doubles.lines(harness.run / "outputs/predictions.jsonl")
    assert prediction["response_kind"] == ("answer" if first == "answer" else "unavailable")
    assert prediction["raw_text"] == response.data["raw_text"]
    reasks = doubles.lines(harness.run / "outputs/reasks.jsonl")
    assert [row["answer"]["response_kind"] for row in reasks] == (
        [] if second is None else ["answer" if second == "answer" else "unavailable"]
    )
    assert [row["ask_index"] for row in _unavailable_events(harness.run)] == [
        index for index, kind in enumerate((first, second), 1) if kind == "counted"
    ]
    called = first == "called"
    result, meta = scored(harness.run, f1, code=3 if called else 0)
    assert meta["ledger_checks"]["asked_items"] is (not called)
    assert result["ledger_match"] is (not called)
    assert bool(result["invalid_reasons"]) is called
    match = first in {"counted", "answer"}
    assert meta["question_match"] is match
    assert meta["question_difference"] == (
        None if match else {"kind": "unavailable", "item_id": item, "tier": "in"}
    )


def test_a_first_unavailable_proof_must_follow_the_first_ask(tmp_path, f1):
    harness = Harness(tmp_path, f1, arm="base", tiers=["in"])
    (item,) = harness.asked_in("in")
    harness.payload["served_w"] = len(_arm_text(harness, item, "in").split()) + 39

    def ask_twice(client, item):
        first = harness.ask(client, item)
        assert first.error is None and first.data["response_kind"] == "unavailable"
        again = harness.ask(client, item, question="What?")
        assert again.error is None and again.data["response_kind"] == "answer"

    run = harness.play(ask=ask_twice)

    def delayed(events):
        (proof,) = [event for event in events if event["event"] == "unavailable"]
        asked = [event for event in events if event["event"] == "asked"]
        assert proof["ask_index"] == 1
        assert events.index(asked[0]) < events.index(proof) < events.index(asked[1])
        events.remove(proof)
        events.insert(events.index(asked[1]) + 1, proof)
        return events

    edit_lines(run / "events.jsonl", delayed)
    relist(run)
    _question_difference(run, f1, "gen", item, "unavailable", tier="in")


@pytest.mark.parametrize("defect", [None, "early", "missing-index", "float-index", "zero-before-ask"])
def test_each_unavailable_proof_must_follow_its_own_ask(tmp_path, f1, defect):
    harness = Harness(tmp_path, f1, arm="base", tiers=["in"])
    (item,) = harness.asked_in("in")
    harness.payload["served_w"] = len(_arm_text(harness, item, "in").split()) + 39

    def ask_twice(client, item):
        for _ in range(2):
            reply = harness.ask(client, item)
            assert reply.error is None and reply.data["response_kind"] == "unavailable"

    run = harness.play(ask=ask_twice)

    def change(events):
        answered = [e for e in events if e["event"] in ("asked", "unavailable")]
        first_ask, first_proof, next_ask, next_proof = answered
        assert [e["event"] for e in answered] == ["asked", "unavailable", "asked", "unavailable"]
        assert [first_proof["ask_index"], next_proof["ask_index"]] == [1, 2]
        if defect == "early":
            events.remove(next_proof)
            events.insert(events.index(next_ask), next_proof)
        elif defect == "missing-index":
            del next_proof["ask_index"]
        elif defect == "float-index":
            next_proof["ask_index"] = 2.0
        elif defect == "zero-before-ask":
            next_proof["ask_index"] = 0
            events.remove(next_proof)
            events.insert(events.index(first_ask), next_proof)
        return events

    edit_lines(run / "events.jsonl", change)
    relist(run)
    _question_difference(run, f1, "gen", item, "unavailable" if defect else None, tier="in")


@pytest.mark.parametrize("remaining", ["all", "calls", "reasks", "unavailable"])
def test_ask_indices_cannot_outnumber_asked_events(tmp_path, f1, remaining):
    harness = Harness(tmp_path, f1, arm="base", tiers=["in"])
    (item,) = harness.asked_in("in")
    question = harness.questions[item].question
    if remaining in {"reasks", "unavailable"}:
        harness.payload["served_w"] = len(_arm_text(harness, item, "in").split()) + 40
        question += " long question"

    def ask_twice(client, item):
        first = harness.ask(client, item)
        assert first.error is None and first.data["response_kind"] == "answer"
        again = harness.ask(client, item, question=question)
        assert again.error is None
        assert again.data["response_kind"] == (
            "unavailable" if remaining in {"reasks", "unavailable"} else "answer"
        )

    run = harness.play(ask=ask_twice)

    def without_first(events):
        first, second = [event for event in events if event["event"] == "asked"]
        assert first["item_id"] == second["item_id"] == item
        events.remove(first)
        if remaining in {"reasks", "unavailable"}:
            second["request_sha256"] = first["request_sha256"]
        if remaining == "reasks":
            events = [event for event in events if event["event"] != "unavailable"]
        return events

    edit_lines(run / "events.jsonl", without_first)
    calls = [row["ask_index"] for row in doubles.metrics(tmp_path) if row["row_type"] == "call"]
    assert calls == ([1, 2] if remaining in {"all", "calls"} else [1])
    reasks = run / "outputs/reasks.jsonl"
    (later,) = doubles.lines(reasks)
    assert later["ask_index"] == 2
    if remaining in {"calls", "unavailable"}:
        reasks.write_bytes(b"")
    relist(run)
    _question_difference(run, f1, "gen", item, "asked", tier="in")


class UnrebuiltGroup(doubles.AdapterDouble):
    """입력을 채점기에서 다시 만들지 않는 시험의 군."""

    case = "unchanged"
    target = None

    def capabilities(self):
        return Capabilities(reopen_feed=True, fork_probe=True)

    def _generate(self, question):
        prompt = f"Working notes.\nQuestion: {question.question}\nAnswer:"
        return self.backend.generate(prompt, max_new_tokens=40).text

    def _pmi(self, question, case):
        texts = list(question.options) if case == "pmi-bare" else [f" {q}" for q in question.options]
        prompt = f"Working notes.\nQuestion: {question.question}\nAnswer:"
        given = self.backend.loglik(prompt, texts)
        if case == "pmi-many-conditions":
            self.backend.loglik("Different notes.", texts[:1])
        alone = self.backend.loglik(ANSWER_CUE, texts)
        scores = [
            {"option_index": i, "ll_cond_sum": cond.ll_sum, "ll_prior_sum": prior.ll_sum,
             "n_tokens": cond.n_tokens}
            for i, (cond, prior) in enumerate(zip(given, alone, strict=True))
        ]  # fmt: skip
        return Answer("", None, "answer", logprobs_by_option=scores)

    def ask(self, question, mode):
        case = self.case if question.item_id == self.target else "unchanged"
        if case == "unavailable":
            return Answer("", None, "unavailable")
        if case in {"counted", "reserve-too-large"}:
            text = "word " * (self.backend.spec.served_w + 1)
            self.backend.count_tokens(text)
            return Answer("", None, "unavailable", trace={"unavailable": {
                "text_sha256": _text_hash(text),
                "reserve_tokens": 41 if case == "reserve-too-large" else 40,
            }})  # fmt: skip
        if mode == "choice-pmi":
            return self._pmi(question, case)
        if case in {"clean", "askback", "estimate", "template-typo", "template-only"}:
            kind = case if case in {"askback", "estimate"} else "clean"
            structure = {
                "kind": kind,
                "nearest_name": None if kind == "clean" else "Vell",
                "value": "rang" if kind == "estimate" else None,
            }
            if case != "template-only":
                self._generate(question)
            text = render_askback(**structure)
            if case == "template-typo":
                text += "!"
            return Answer(text, text, "hold", ask_back_struct=structure)
        model_text = self._generate(question)
        previous = getattr(self, "previous", None)
        self.previous = model_text
        response = {"invented-text": "A different answer.", "other-item": previous}.get(
            case, model_text
        )
        return Answer(response, response, "answer")

    def fork_probe(self, questions, mode):
        return [
            Answer(text, text, "answer")
            for text in (
                self.backend.generate(question.question, max_new_tokens=40).text
                for question in questions
            )
        ]


class Placeholder(doubles.AdapterDouble):
    def ask(self, question, mode):
        (Path(self.spec.run_dir) / "placeholder.json").write_text("{}\n")
        return Answer("", None, "unavailable", trace={"placeholder": True})


def _unrebuilt_harness(
    tmp_path, f1, monkeypatch, *, mode="gen", adapter=UnrebuiltGroup, tiers=("near",)
):
    monkeypatch.setitem(registry.ARMS["hope"], "hope", None)
    harness = Harness(tmp_path, f1, mode=mode, arm="hope", tiers=list(tiers), adapter=adapter)
    harness.payload["group"] = "hope"
    harness.arguments["groups"] = {"hope": doubles.table(adapter)["transformer"]}
    return harness


@pytest.mark.parametrize("later", ["none", "reask", "unindexed-reask", "probe"])
def test_a_template_answer_still_needs_a_first_task_call(tmp_path, f1, monkeypatch, later):
    harness = _unrebuilt_harness(tmp_path, f1, monkeypatch, tiers=("in",))
    (item,) = harness.asked_in("in")
    monkeypatch.setattr(UnrebuiltGroup, "case", "template-only")
    monkeypatch.setattr(UnrebuiltGroup, "target", item)

    def ask(client, item):
        first = harness.ask(client, item)
        assert first.error is None and first.data["ask_back_struct"]["kind"] == "clean"
        if later in {"reask", "unindexed-reask"}:
            monkeypatch.setattr(UnrebuiltGroup, "case", "unchanged")
            assert harness.ask(client, item).error is None
        elif later == "probe":
            client.ok("fork_probe", {"questions": [doubles.question(item)], "mode": "gen"})

    run = harness.play(ask=ask)
    calls = [row for row in doubles.metrics(tmp_path) if row["row_type"] == "call"]
    assert [(row.get("ask_index"), row["probe"]) for row in calls] == {
        "none": [], "reask": [(2, False)], "unindexed-reask": [(2, False)], "probe": [(None, True)],
    }[later]
    if later == "unindexed-reask":
        def without_index(rows):
            (call,) = [row for row in rows if row["row_type"] == "call"]
            del call["ask_index"]
            return rows

        _edit_metrics(run, without_index)
        relist(run)
    result, meta = scored(run, f1, code=3)
    assert meta["question_match"] is True
    assert meta["ledger_checks"]["asked_items"] is False
    assert result["ledger_match"] is False
    assert meta["evidence_eligible"] is False


@pytest.mark.parametrize("later", ["reask", "probe"])
@pytest.mark.parametrize("first_index", [1, 2], ids=["duplicate-index", "swapped-indices"])
def test_a_later_raw_output_cannot_use_the_first_call_index(
    tmp_path, f1, monkeypatch, later, first_index,
):
    harness = _unrebuilt_harness(tmp_path, f1, monkeypatch, tiers=("in",))
    (item,) = harness.asked_in("in")

    def ask(client, item):
        assert harness.ask(client, item).error is None
        if later == "reask":
            assert harness.ask(client, item, question="Another question?").error is None
        else:
            client.ok("fork_probe", {"questions": [doubles.question(item)], "mode": "gen"})

    run = harness.play(ask=ask)

    def renumber(lines):
        first, second = lines
        assert [first["call_index"], second["call_index"]] == [1, 2]
        assert first["text"] != second["text"]
        _edit_prediction(run, item, lambda line: line.update(raw_text=second["text"]))
        return [{**first, "call_index": first_index}, {**second, "call_index": 1}]

    edit_lines(run / "outputs/calls.jsonl", renumber)
    relist(run)
    _question_difference(run, f1, "gen", item, "answer", tier="in")


def test_raw_outputs_cannot_be_swapped_between_items(tmp_path, f1, monkeypatch):
    harness = _unrebuilt_harness(tmp_path, f1, monkeypatch)
    first, second, *_ = harness.asked_in("near")
    run = harness.play()

    def swap(lines):
        one, two, *others = lines
        assert [line["call_index"] for line in lines] == [1, 2, 3, 4]
        assert [one["item_or_piece_id"], two["item_or_piece_id"]] == [first, second]
        assert one["text"] != two["text"]
        _edit_prediction(run, first, lambda line: line.update(raw_text=two["text"]))
        _edit_prediction(run, second, lambda line: line.update(raw_text=one["text"]))
        return [{**one, "call_index": 2}, {**two, "call_index": 1}, *others]

    edit_lines(run / "outputs/calls.jsonl", swap)
    relist(run)
    _question_difference(run, f1, "gen", first, "answer")


@pytest.mark.parametrize(
    ("case", "kind"),
    [
        ("unchanged", None), ("changed-hash", "asked"), ("missing-hash", "asked"),
        ("option-order", "asked"), ("invented-text", "answer"), ("other-item", "answer"),
        ("second-ask", "answer"), ("probe", "answer"), ("template-typo", "answer"),
        ("clean", None), ("askback", None), ("estimate", None), ("template-only", None),
        ("pmi-padded", None), ("pmi-bare", None), ("pmi-many-conditions", None),
        ("pmi-swapped", "answer"), ("pmi-one-line", "answer"), ("pmi-split-context", "answer"),
        ("unavailable", "unavailable"), ("counted", None), ("reserve-too-large", "unavailable"),
    ],
)
def test_the_match_of_a_group_whose_input_is_not_rebuilt(tmp_path, f1, monkeypatch, case, kind):
    mode = ("choice-pmi" if case.startswith("pmi-") else
            "choice-gen" if case == "option-order" else "gen")
    harness = _unrebuilt_harness(tmp_path, f1, monkeypatch, mode=mode)
    first, second = harness.asked_in("near")[:2]
    target = second if case == "other-item" else first
    monkeypatch.setattr(UnrebuiltGroup, "case", case)
    monkeypatch.setattr(UnrebuiltGroup, "target", target)
    questions = harness.arguments["open_backend"].answers
    questions[harness.questions[first].question] = (
        harness.questions[first].options[0] if mode == "choice-pmi" else "rang"
    )
    questions[harness.questions[second].question] = "froze"

    def ask(client, item):
        if case == "probe" and item == target:
            probe = client.ok("fork_probe", {
                "questions": [{"item_id": item, "question": "What did the copy see?"}], "mode": mode,
            })  # fmt: skip
            assert probe["answers"][0]["raw_text"] == doubles.REPLY
        changes = {}
        if case == "option-order" and item == target:
            a, b, *rest = harness.questions[item].options
            changes["options"] = (b, a, *rest)
        assert harness.ask(client, item, **changes).error is None
        if case == "second-ask" and item == target:
            assert harness.ask(client, item, question="What did the next question see?").error is None

    run = harness.play(ask=ask)
    if case == "probe":
        asked = [e for e in doubles.lines(run / "events.jsonl") if e["event"] == "asked"]
        assert [e["item_id"] for e in asked] == harness.asked_in("near")
        assert all("request_sha256" in e for e in asked)
    if case in {"changed-hash", "missing-hash"}:
        def change(lines):
            event = next(e for e in lines if e["event"] == "asked" and e["item_id"] == target)
            if case == "missing-hash":
                event.pop("request_sha256", None)
            else:
                value = event.get("request_sha256", "0" * 64)
                event["request_sha256"] = ("1" if value[0] == "0" else "0") + value[1:]
            return lines

        edit_lines(run / "events.jsonl", change)
    if case in {"second-ask", "probe"}:
        rows = doubles.lines(run / "metrics.jsonl")
        call = next(row for row in rows if row["row_type"] == "call" and (
            row["probe"] if case == "probe" else row.get("ask_index") == 2
        ))
        raw = next(r for r in doubles.lines(run / "outputs/calls.jsonl")
                   if r["call_index"] == call["call_index"])
        assert raw["text"] == doubles.REPLY
        _edit_prediction(run, target, lambda line: line.update(raw_text=raw["text"]))
    if case in {"pmi-swapped", "pmi-one-line"}:
        def change_pmi(line):
            entry = line["logprobs_by_option"][0]
            cond, prior = entry["ll_cond_sum"], entry["ll_prior_sum"]
            assert cond != prior
            entry["ll_prior_sum"] = cond
            if case == "pmi-swapped":
                entry["ll_cond_sum"] = prior

        _edit_prediction(run, target, change_pmi)
    if case == "pmi-split-context":
        def split(lines):
            first_conditional = next(r for r in lines if r["item_or_piece_id"] == target)
            first_conditional["prompt_sha256"] = _text_hash("Other notes.")
            return lines

        edit_lines(run / "outputs/calls.jsonl", split)
    relist(run)
    if case == "template-only":
        result, meta = scored(run, f1, mode, code=3)
        assert meta["question_match"] is True
        assert result["ledger_match"] is False and result["invalid_reasons"]
    else:
        _question_difference(run, f1, mode, target, kind)


def test_a_placeholder_group_still_runs(tmp_path, f1, monkeypatch):
    harness = _unrebuilt_harness(tmp_path, f1, monkeypatch, adapter=Placeholder)
    run = harness.play()
    assert (run / "placeholder.json").read_bytes() == b"{}\n"
    assert records.read_done(run)["status"] == "OK"
    assert (run / "outputs/calls.jsonl").read_bytes() == b""
    _question_difference(run, f1, "gen", harness.asked_in("near")[0], "unavailable")


@pytest.mark.parametrize("arm", ["base", "ctx-full"])
def test_an_earlier_run_is_scored_with_what_it_has(tmp_path, f1, arm):
    harness = Harness(tmp_path, f1, arm=arm, tiers=["near"], served_w=41 if arm == "ctx-full" else 2048)
    run = harness.play()

    def earlier(events):
        for event in events:
            event.pop("request_sha256", None)
        return [event for event in events if event["event"] != "unavailable"]

    edit_lines(run / "events.jsonl", earlier)
    relist(run)
    kind = None if arm == "base" else "unavailable"
    _question_difference(run, f1, "gen", harness.asked_in("near")[0], kind)


def test_a_transformer_run_compares_its_asked_hash_when_present(tmp_path, f1):
    harness = Harness(tmp_path, f1, arm="base", tiers=["in"])
    run = harness.play()

    def change(events):
        event = next(e for e in events if e["event"] == "asked")
        event["request_sha256"] = "0" * 64
        return events

    edit_lines(run / "events.jsonl", change)
    relist(run)
    _question_difference(run, f1, "gen", harness.asked_in("in")[0], "asked", tier="in")


@pytest.mark.parametrize("keep", ["first-index", "all-evidence", "only-asked", "only-reask"])
def test_an_unindexed_reask_cannot_supply_the_first_answer(tmp_path, f1, keep):
    harness = Harness(tmp_path, f1, tiers=["in"])
    (item,) = harness.asked_in("in")

    def ask_twice(client, item):
        assert harness.ask(client, item).error is None
        reply = harness.ask(client, item, question="Another question?")
        assert reply.error is None and reply.data["response_kind"] == "answer"

    run = harness.play(ask=ask_twice)
    first, second = doubles.lines(run / "outputs/calls.jsonl")
    assert first["text"] != second["text"]
    _edit_prediction(run, item, lambda line: line.update(raw_text=second["text"]))
    indexed = keep == "first-index"

    def without_indices(rows):
        first, second = [row for row in rows if row["row_type"] == "call"]
        assert first["ask_index"] == 1 and second.pop("ask_index") == 2
        if not indexed:
            del first["ask_index"]
        return rows

    _edit_metrics(run, without_indices)
    if keep == "only-asked":
        save(run / "outputs/reasks.jsonl", b"")
    elif keep == "only-reask":
        def without_second_ask(events):
            _, second = [e for e in events if e["event"] == "asked"]
            return [e for e in events if e is not second]

        edit_lines(run / "events.jsonl", without_second_ask)
    relist(run)
    result, meta = scored(run, f1, code=0 if indexed else 3)
    assert meta["ledger_checks"]["asked_items"] is indexed
    assert result["ledger_match"] is indexed
    assert meta["question_match"] is False
    assert meta["question_difference"] == {
        "kind": "asked" if keep == "only-reask" else "answer", "item_id": item, "tier": "in"
    }
    assert meta["evidence_eligible"] is False


@pytest.mark.parametrize("mode", ["gen", "choice-pmi"])
def test_mixed_ask_indexes_disqualify_an_unchanged_first_answer(tmp_path, f1, mode):
    harness = Harness(tmp_path, f1, tiers=["in"], mode=mode)
    (item,) = harness.asked_in("in")

    def twice(client, item):
        assert harness.ask(client, item).error is None
        assert harness.ask(client, item, question="Another question?").error is None

    run = harness.play(ask=twice)
    _question_difference(run, f1, mode, item, None, tier="in")
    path = run / "outputs/predictions.jsonl"
    first_answer = path.read_bytes()

    def drop_later_indexes(rows):
        calls = [row for row in rows if row["row_type"] == "call" and row["segment"] == "task"]
        first = [row for row in calls if row["ask_index"] == 1]
        later = [row for row in calls if row["ask_index"] == 2]
        assert len(first) == len(later) > 0
        if mode == "choice-pmi":
            assert len(first) > 1
        for row in later:
            del row["ask_index"]
        return rows

    _edit_metrics(run, drop_later_indexes)
    relist(run)
    assert path.read_bytes() == first_answer
    _question_difference(run, f1, mode, item, "answer", tier="in")


def test_a_later_unavailable_proof_prevents_a_legacy_first_call(tmp_path, f1):
    harness = Harness(tmp_path, f1, arm="base", tiers=["in"])
    (item,) = harness.asked_in("in")
    harness.payload["served_w"] = len(_arm_text(harness, item, "in").split()) + 40

    def ask_twice(client, item):
        assert harness.ask(client, item).data["response_kind"] == "answer"
        question = harness.questions[item].question + " long question"
        assert harness.ask(client, item, question=question).data["response_kind"] == "unavailable"

    run = harness.play(ask=ask_twice)
    (proof,) = _unavailable_events(run)
    assert proof["ask_index"] == 2

    def unindexed(rows):
        (call,) = [row for row in rows if row["row_type"] == "call"]
        assert call.pop("ask_index") == 1
        return rows

    def without_second_ask(events):
        _, second = [e for e in events if e["event"] == "asked"]
        return [e for e in events if e is not second]

    _edit_metrics(run, unindexed)
    edit_lines(run / "events.jsonl", without_second_ask)
    save(run / "outputs/reasks.jsonl", b"")
    relist(run)
    result, meta = scored(run, f1, code=3)
    assert meta["ledger_checks"]["asked_items"] is False
    assert result["ledger_match"] is False
    assert meta["evidence_eligible"] is False


def test_a_partly_indexed_run_is_not_a_legacy_run(tmp_path, f1):
    harness = Harness(tmp_path, f1, tiers=["near"])
    item, *_ = harness.asked_in("near")
    run = harness.play()

    def without_one_index(rows):
        call = next(row for row in rows
                    if row["row_type"] == "call" and row["item_or_piece_id"] == item)
        assert call.pop("ask_index") == 1
        return rows

    _edit_metrics(run, without_one_index)
    relist(run)
    result, meta = scored(run, f1, code=3)
    assert meta["ledger_checks"]["asked_items"] is False
    assert result["ledger_match"] is False
    assert meta["question_difference"] == {"kind": "answer", "item_id": item, "tier": "near"}
    assert meta["evidence_eligible"] is False


def test_a_legacy_call_without_an_ask_index_still_answers_the_question(tmp_path, f1):
    harness = Harness(tmp_path, f1, tiers=["in"])
    (item,) = harness.asked_in("in")
    run = harness.play()

    def legacy(rows):
        (call,) = [row for row in rows if row["row_type"] == "call"]
        assert call.pop("ask_index") == 1
        return rows

    edit_lines(run / "metrics.jsonl", legacy)
    save(run / "totals.json", canon.json_bytes(ledger.report_totals(doubles.metrics(tmp_path))) + b"\n")
    relist(run)
    _question_difference(run, f1, "gen", item, None, tier="in")

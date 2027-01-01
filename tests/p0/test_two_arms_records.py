"""지금의 두 arm(`base`, `ctx-full`)이 투입에서 채점까지 남기는 기록의 모양.

군이 더 할 수 있는 일(Sleep, store 등)이 늘어도 그 능력이 없는 두 arm의 기록은 그대로여야 한다. 표는 손으로
적은 것이고, 기록에 칸을 더하는 쪽이 뜻을 정해 여기에 더한다. 지우거나 차례를 바꾸지 않는다. 조각과 문항의
수는 세계의 파일에서 센다. backend는 대역이라 통과는 「arm이 돈다」는 증거가 아니다.
"""

from __future__ import annotations

import json

import pytest

from fcl.bench.eval import integrity
from tests.p0 import runtime_doubles as doubles
from tests.p0.test_eval_score import Harness, scored
from tests.p0.test_eval_score import f1, worlds  # noqa: F401  (fixture)

# 이벤트마다의 칸. 모든 줄에 있는 `event`와 `at`은 뺐다
START = {"manifest_sha256", "host", "contaminated", "pid", "state_digest", "weights_sha256"}
OPENED = {"tier", "segment", "state_digest"}
FED = {"tier", "segment", "count", "state_bytes", "state_digest"}
ASKED = {"tier", "item_id", "state_digest", "request_sha256"}
TASK_CLOSED = {"tier", "segment", "count", "state_digest"}
END = {"status", "host", "contaminated", "metrics_sha256", "weights_sha256"}

RECORDS = {
    "manifest.json", "events.jsonl", "metrics.jsonl", "totals.json", "outputs/predictions.jsonl",
    "outputs/reasks.jsonl", "outputs/calls.jsonl", "DONE",
}  # fmt: skip
PREDICTION = {
    "item_id", "tier", "raw_text", "retry_texts", "response_kind", "logprobs_by_option",
    "ask_back_struct",
}  # fmt: skip
# 대역 backend의 원시 줄. 앞의 다섯은 backend가, 뒤의 둘은 계량기가 적는다
RAW = {
    "call_kind", "prompt_sha256", "input_sha256", "text", "retry_index", "call_index",
    "item_or_piece_id",
}  # fmt: skip
RESULT = {
    "schema_version", "run_id", "mode", "rendering", "status", "grade", "invalid_reasons",
    "ledger_match", "world_hash", "tiers", "items",
}  # 옮긴 문항이 있으면 `carried_sha256`도 있다  # fmt: skip
SCORE_META = {
    "schema_version", "run_id", "result_sha256", "manifest_sha256", "done_sha256",
    "tiers_not_run", "sealed_readout_mode", "interim", "weights_origin", "rehearsal",
    "evidence_eligible", "evidence_blockers", "arm_manifest_compared", "code_dirty",
    "code_source", "contaminated", "ledger_checks", "stream_match", "stream_difference",
    "question_match", "question_difference", "invalid_reasons", "carried_items",
    "reasked_tiers", "retried_items", "retry_judgement_differs",
}  # fmt: skip


def counted(cuts, arm):
    """세계의 파일에서 센 칸마다의 (새 조각 수, 물을 문항들)과, 앞 칸의 답을 옮기는 문항이 있는가.

    `base`의 입력에는 조각이 없어 같은 문항의 요청이 칸마다 같다: 처음 나온 칸에서만 묻는다.
    """
    cells, before, known, carried = {}, 0, set(), False
    for tier, cut in cuts.items():
        if not cut["item_ids"]:
            continue
        moved = known & set(cut["item_ids"]) if arm == "base" else set()
        items = [item for item in cut["item_ids"] if item not in moved]
        cells[tier] = (cut["pieces"] - before, items)
        before, carried = cut["pieces"], carried or bool(moved)
        known |= set(items)
    return cells, carried


@pytest.mark.parametrize("arm", ["base", "ctx-full"])
def test_the_two_arms_leave_these_records(tmp_path, f1, arm):  # noqa: F811
    harness = Harness(tmp_path, f1, arm=arm)
    run = harness.play()
    result, meta = scored(run, f1)
    cells, carried = counted(harness.cuts, arm)
    assert all(items for _, items in cells.values())  # 세계의 어느 칸에나 물을 문항이 있다

    expected_events, expected_rows = [("start", START)], [("state", "prep"), ("segment", "prep")]
    for pieces, items in cells.values():
        expected_events += [
            ("segment-open", OPENED), ("segment-close", FED), ("segment-open", OPENED),
            *[("asked", ASKED)] * len(items), ("segment-close", TASK_CLOSED),
        ]  # fmt: skip
        expected_rows += [
            *[("state", "feed")] * (pieces + 1), ("segment", "feed"),  # 하나는 투입의 끝의 것이다
            *[("call", "task", "generate")] * len(items), ("segment", "task"),
        ]  # fmt: skip
    expected_events.append(("end", END))

    found = doubles.lines(run / "events.jsonl")
    assert [(e["event"], set(e) - {"event", "at"}) for e in found] == expected_events
    assert all("at" in event for event in found)
    segments = [e["segment"] for e in found if e["event"].startswith("segment-")]
    assert segments == ["feed", "feed", "task", "task"] * len(cells)

    rows = doubles.metrics(tmp_path)
    names = ("row_type", "segment", "call_kind")
    assert [tuple(row[name] for name in names if name in row) for row in rows] == expected_rows
    assert {json.dumps(row["ext"]) for row in rows if row["row_type"] == "call"} == {"null"}

    after = {"result.json", "score_meta.json", integrity.SCORE_COMPARISONS_FILE}
    if carried:
        after.add("carried.jsonl")
    files = {name for name, body in doubles.tree(run).items() if body is not None}
    assert files == RECORDS | after
    asked = [(item, tier) for tier, (_, items) in cells.items() for item in items]
    predictions = doubles.lines(run / "outputs/predictions.jsonl")
    assert sorted((line["item_id"], line["tier"]) for line in predictions) == sorted(asked)
    raw = doubles.lines(run / "outputs/calls.jsonl")
    assert [line["item_or_piece_id"] for line in raw] == [item for item, _ in asked]
    for lines, keys in ((predictions, PREDICTION), (raw, RAW)):
        assert {frozenset(line) for line in lines} == {frozenset(keys)}
    assert doubles.lines(run / "outputs/reasks.jsonl") == []
    assert set(result) == RESULT | ({"carried_sha256"} if carried else set())
    assert set(meta) == SCORE_META
    assert meta["ledger_checks"]["made_texts"] is True
    assert (meta["evidence_eligible"], meta["invalid_reasons"]) == (True, [])

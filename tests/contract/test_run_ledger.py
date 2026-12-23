"""채점과 장부를 잇는 시험. 손으로 만든 세계 ex-f1을 칸 둘로 돈 run 하나다.

장부의 행은 실제 시계와 기록기가 만들고, 결과 레코드는 실제 채점기(`match_prediction`,
`aggregate`)가 만든다. 모델은 없다: 예측은 정답을 그대로 옮긴 글이다.
"""

from __future__ import annotations

import itertools
import math
from pathlib import Path

import pytest

from fcl.contracts import budget, clock, files, ledger, meter, scoring, vocab
from fcl.contracts.adapter import StateSize
from fcl.contracts.canon import root_id, sha256_hex
from fcl.contracts.errors import BAD_REQUEST, LEDGER_MISMATCH, ContractError
from tests.contract import mini_worlds

HASH = "a" * 64
MODEL = "HuggingFaceTB/SmolLM2-135M-Instruct"


def raises_code(code):
    return pytest.raises(ContractError, match=f"^{code}:")


class World:
    def __init__(self, root: Path):
        self.hash = mini_worlds.write_ex_f1(root)
        self.items = {item.item_id: item for item in files.read_items(root / files.ITEMS_FILE)}
        self.people = files.world_names(files.read_world(root / files.WORLD_FILE))["person"]
        self.cuts = files.read_cuts(root / files.CUTS_FILE)
        self.streams = {
            rendering: files.read_stream(root / files.STREAM_FILES[rendering])
            for rendering in vocab.RENDERINGS
        }

    def asked(self, rendering, tiers):
        items = self.items.values()
        return {tier: files.cell_item_ids(items, rendering, tier) for tier in tiers}


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    return World(tmp_path_factory.mktemp("world"))


def play(world, rendering="doc", tiers=("in", "near"), run_id="r1"):
    """시간선을 한 번 읽으며 칸의 경계마다 묻는다. 조각과 문항마다 모델 호출이 하나씩이다."""
    ticks = itertools.count(0, 1_000_000)  # 시계를 볼 때마다 1 ms
    timer = clock.SegmentClock(
        run_id,
        monotonic_ns=lambda: next(ticks),
        clock_id="clock-a",
        utc_now=lambda: "2026-12-23T01:00:00Z",
    )
    rows = []
    recorder = meter.MeterRecorder(
        timer, rows.append, meter.MeterContext(model_requested=MODEL, context_limit=8192)
    )
    fed = 0
    for tier in tiers:
        timer.open("feed", tier)
        for piece in world.streams[rendering][fed : world.cuts[rendering][tier]["pieces"]]:
            fed += 1
            with recorder.feeding(root_id(piece.piece_id, piece.text), piece.piece_id):
                recorder.call("generate", tokens_in_logical=10, tokens_out=1, wall_ms=1)
                recorder.state(StateSize(state_bytes=fed * 100))
        rows.append(timer.close())
        task = timer.open("task", tier)
        for item_id in world.asked(rendering, [tier])[tier]:
            task.add_inputs()
            with recorder.using(item_or_piece_id=item_id):
                recorder.call("generate", tokens_in_logical=100, tokens_out=2, wall_ms=1)
        rows.append(timer.close())
    return rows


def score(world, rendering="doc", tiers=("in", "near"), answers=None, kinds=None, drop=(), **run):
    """정답을 그대로 낸 예측의 결과 레코드. `answers`와 `kinds`로 문항의 답과 응답 종류를 바꾼다."""
    state = scoring.RunState(
        **{"run_id": "r1", "mode": "gen", "rendering": rendering, "status": "NOT RUN", "grade": 0,
           "world_hash": world.hash, **run}
    )  # fmt: skip
    required = world.asked(rendering, tiers)
    scored = []
    for tier, item_ids in required.items():
        for item_id in item_ids:
            if item_id in drop:
                continue
            item = world.items[item_id]
            gold = item.gold_by_cell[files.cell_key(rendering, tier)]
            text = (answers or {}).get(item_id, gold)
            kind = (kinds or {}).get(item_id, "answer")
            prediction = scoring.Prediction(item_id, tier, text, (), kind, None, None)
            match = scoring.match_prediction(item, prediction, world.people, state)
            scored.append(scoring.Scored(item, prediction, match))
    return scoring.aggregate(state, scored, required=required)


def line(world, rows, result=None, rendering="doc", status="OK", **over):
    fields = {
        "run_id": "r1",
        "phase": "P0-1",
        "layer": "S",
        "group": "transformer",
        "base": f"local:{MODEL}",
        "arm": "ctx-full",
        "world_hash": world.hash,
        "rendering": rendering,
        "status": status,
        "manifest_sha256": HASH,
        "metrics_sha256": sha256_hex(b"".join(ledger.encode_row(row) for row in rows)),
        "result_sha256": HASH if result else None,
        "metrics": rows,
        "result": result,
    }
    return ledger.build_ledger_row(**{**fields, **over})


def counts(achieved):
    return {
        tier: {name: (s["correct"], s["scored"], s["n"]) for name, s in by_type.items()}
        for tier, by_type in achieved.items()
    }


# ex-f1의 칸마다 물을 문항을 손으로 센 것. 정답을 모두 맞히면 셋(correct, scored, n)이 같다.
# doc/in은 q2(combine) 하나, doc/near는 q1(recall), q2(combine), q4(transfer), q5(unknown)다.
DOC_IN = {
    "recall": (0, 0, 0), "combine": (1, 1, 1), "revise": (0, 0, 0), "transfer": (0, 0, 0),
    "unknown": (0, 0, 0),
}  # fmt: skip
DOC_NEAR = {
    "recall": (1, 1, 1), "combine": (1, 1, 1), "revise": (0, 0, 0), "transfer": (1, 1, 1),
    "unknown": (1, 1, 1),
}  # fmt: skip


def test_the_achievement_of_a_run_over_two_tiers(world):
    rows, result = play(world), score(world)
    values = ledger.five_values(rows, result=result)
    assert counts(values["achievement"]) == {"in": DOC_IN, "near": DOC_NEAR}
    assert values["achievement"]["near"]["recall"]["rate"] == 1.0
    # 분모가 0이면 비율이 없다
    assert values["achievement"]["in"]["recall"] == {
        "correct": 0, "scored": 0, "n": 0, "rate": None
    }  # fmt: skip
    row = line(world, rows, result)
    assert row["tiers"] == "in,near"
    assert row["task_score"] == (
        "in:recall=0/0/0,combine=1/1/1,revise=0/0/0,transfer=0/0/0,unknown=0/0/0;"
        "near:recall=1/1/1,combine=1/1/1,revise=0/0/0,transfer=1/1/1,unknown=1/1/1"
    )
    # 줄은 파일을 거쳐도 그대로다
    (read,) = ledger.verify_ledger(ledger.append_ledger(b"", row))
    assert {name: read[name] for name in row} == row


def test_the_observation_stream_over_its_two_tiers_with_items(world):
    """obs/in에는 물을 문항이 없다. 그 칸은 돌지 않고, 앞 다섯 조각은 near로 향하는 투입이다."""
    assert world.asked("obs", ["in"]) == {"in": ()}
    tiers = ("near", "over2")
    rows, result = play(world, "obs", tiers), score(world, "obs", tiers)
    row = line(world, rows, result, rendering="obs")
    assert row["tiers"] == "near,over2"
    # over2는 q1, q2, q3·q3b(revise), q4, q5·q6(unknown)다
    assert row["task_score"] == (
        "near:recall=1/1/1,combine=1/1/1,revise=0/0/0,transfer=1/1/1,unknown=0/0/0;"
        "over2:recall=1/1/1,combine=1/1/1,revise=2/2/2,transfer=1/1/1,unknown=2/2/2"
    )
    feed = {tier: ledger.five_values(rows, tier=tier)["feed"]["n_inputs"] for tier in tiers}
    assert feed == {"near": 10, "over2": 5}


def test_costs_and_achievement_of_each_tier_side_by_side(world):
    found = ledger.tier_values(play(world), result=score(world))
    # 문서 조각은 칸마다 하나씩 는다. 과제의 호출은 칸의 문항 수다
    assert [found[tier]["increment"]["feed"]["model_ops"] for tier in found] == [1, 1]
    assert [found[tier]["cumulative"]["feed"]["model_ops"] for tier in found] == [1, 2]
    assert [found[tier]["increment"]["answer_requests"] for tier in found] == [1, 4]
    achieved = [counts(found[tier]["increment"]["achievement"]) for tier in found]
    assert achieved == [{"in": DOC_IN}, {"near": DOC_NEAR}]


def test_a_run_over_one_tier_has_the_same_shape(world):
    rows, result = play(world, tiers=("near",)), score(world, tiers=("near",))
    assert counts(ledger.five_values(rows, result=result)["achievement"]) == {"near": DOC_NEAR}
    row = line(world, rows, result)
    assert row["tiers"] == "near"
    assert row["feed_calls"] == 2  # 앞 칸이 없으므로 조각 둘이 모두 near의 투입이다


def test_wrong_and_unscored_answers_are_written_as_counted(world):
    """recall은 틀렸고, unknown은 불가라 채점하지 못했다. 칸 in의 combine은 맞았다."""
    result = score(world, answers={"F1-q1": "glowed"}, kinds={"F1-q5": "unavailable"})
    achieved = ledger.achievement(result)
    assert achieved["near"]["recall"] == {"correct": 0, "scored": 1, "n": 1, "rate": 0.0}
    assert achieved["near"]["unknown"] == {"correct": 0, "scored": 0, "n": 1, "rate": None}
    row = line(world, play(world), result)
    assert row["task_score"].endswith(
        ";near:recall=0/1/1,combine=1/1/1,revise=0/0/0,transfer=1/1/1,unknown=0/0/1"
    )


@pytest.mark.parametrize(
    "result",
    [
        {"run_id": "r2"},  # 다른 run의 결과
        {"tiers": ("in",)},  # 장부에는 near의 과제도 있다
        {"tiers": ("in", "near", "over2")},  # 장부에 없는 칸
        {"tiers": ("near", "over2")},
    ],
)
def test_a_result_that_does_not_belong_to_the_ledger_is_a_mismatch(world, result):
    rows, wrong = play(world), score(world, **result)
    with raises_code(LEDGER_MISMATCH):
        ledger.five_values(rows, result=wrong)
    with raises_code(LEDGER_MISMATCH):
        ledger.tier_values(rows, result=wrong)
    with raises_code(LEDGER_MISMATCH):
        line(world, rows, wrong)


def test_a_result_of_another_world_or_rendering_is_a_mismatch(world):
    rows = play(world)
    with raises_code(LEDGER_MISMATCH):
        line(world, rows, score(world, world_hash="f" * 64))
    with raises_code(LEDGER_MISMATCH):
        line(world, rows, score(world), world_hash="f" * 64)
    with raises_code(LEDGER_MISMATCH):
        line(world, rows, score(world), rendering="obs")
    # 다른 run이나 세계의 결과는 끝나지 않은 run의 줄에도 넣을 수 없다
    for status in ("FAILED", "INVALID"):
        with raises_code(LEDGER_MISMATCH):
            line(world, rows, score(world, run_id="r2"), status=status)


def test_a_result_with_changed_counts_is_refused(world):
    result = score(world)
    result["tiers"]["near"]["by_type"]["recall"]["correct"] = 0
    with raises_code(BAD_REQUEST):
        ledger.five_values(play(world), result=result)


def test_an_invalid_result_gives_no_score(world):
    rows, result = play(world), score(world, drop=("F1-q1",))
    assert result["invalid_reasons"] == ["MISSING_ITEMS"]
    with raises_code(BAD_REQUEST):  # INVALID인 결과로 OK인 줄을 만들 수 없다
        line(world, rows, result)
    for status in ("INVALID", "FAILED"):
        row = line(world, rows, result, status=status)
        assert row["task_score"] is None
        assert (row["tiers"], row["task_calls"]) == ("in,near", 5)  # 쓴 비용은 남는다


@pytest.mark.parametrize("status", ["INVALID", "FAILED"])
def test_a_run_cut_short_keeps_its_costs_but_not_a_score_of_other_tiers(world, status):
    """near를 묻기 전에 끊겼다. 결과의 칸과 어긋나도 줄은 남고 점수만 비운다."""
    rows = play(world)
    cut = rows[: next(i for i, r in enumerate(rows) if r.get("segment_seq") == 4)]
    row = line(world, cut, score(world), status=status)
    assert (row["tiers"], row["feed_calls"], row["task_calls"]) == ("in", 2, 1)
    assert row["task_score"] is None
    with raises_code(LEDGER_MISMATCH):
        line(world, cut, score(world, tiers=("in",)))


def test_the_whole_run_passes_its_budget_and_the_file_carries_it(world):
    rows = play(world)
    data = b"".join(ledger.encode_row(row) for row in rows)
    assert ledger.parse_metrics(data) == rows
    # 조각 2, 문항 1 + 4. 입력 2 × 10 + 5 × 100, 출력 2 × 1 + 5 × 2, state는 200 bytes까지 는다
    used = {"calls": 7, "tokens_in": 520, "tokens_out": 12, "state_bytes": 200, "tool_calls": 0}
    verdict = budget.check_budget(rows, used)
    assert verdict.status == "통과"
    assert {name: verdict.values[name] for name in used} == used
    walls = [row["wall_ms"] for row in rows if row["row_type"] == "segment"]
    assert verdict.values["wall_ms"] == math.fsum(walls) == 4  # 구간 넷, 여닫는 사이 1 ms씩
    for name in ("calls", "tokens_in", "tokens_out", "state_bytes"):
        assert budget.check_budget(rows, {name: used[name] - 1}).status == "초과"

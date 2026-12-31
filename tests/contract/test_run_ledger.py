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
CARRIED = "c" * 64  # 옮긴 기록 파일의 hash 자리에 넣는 값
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


def play(world, rendering="doc", tiers=("in", "near"), run_id="r1", ask=None):
    """시간선을 한 번 읽으며 칸의 경계마다 묻는다. 조각과 문항마다 모델 호출이 하나씩이다.

    `ask(recorder, tier, item_id)`를 주면 한 문항을 그것으로 묻는다(문맥의 문항 id는 정해져 있다).
    """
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
                (ask or ask_once)(recorder, tier, item_id)
        rows.append(timer.close())
    return rows


def ask_once(recorder, tier, item_id):
    recorder.call("generate", tokens_in_logical=100, tokens_out=2, wall_ms=1)


def score(world, rendering="doc", tiers=("in", "near"), answers=None, kinds=None, drop=(),
          forget=(), **run):  # fmt: skip
    """정답을 그대로 낸 예측의 결과 레코드. `answers`와 `kinds`로 문항의 답과 응답 종류를 바꾼다.

    `drop`의 문항은 예측이 없다. `forget`의 (칸, 문항)은 예측에서도 필수 문항에서도 빠진다.
    """
    state = scoring.RunState(
        **{"run_id": "r1", "mode": "gen", "rendering": rendering, "status": "NOT RUN", "grade": 0,
           "world_hash": world.hash, **run}
    )  # fmt: skip
    required = {
        tier: [item_id for item_id in item_ids if (tier, item_id) not in forget]
        for tier, item_ids in world.asked(rendering, tiers).items()
    }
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


def moved(world, *args, **run):
    """옮긴 문항이 있는 run의 결과: 옮긴 기록의 hash가 들어 있다."""
    return score(world, *args, carried_sha256=CARRIED, **run)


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


# --- 물은 문항과 채점한 문항의 대조 ----------------------------------------------------------

ASKED = {"in": {"F1-q2"}, "near": {"F1-q1", "F1-q2", "F1-q4", "F1-q5"}}  # DOC_IN, DOC_NEAR


def skipping(*pairs, otherwise=lambda recorder: None):
    """`pairs`의 (칸, 문항)만 묻지 않는(또는 `otherwise`로 대신하는) 방식."""

    def ask(recorder, tier, item_id):
        if (tier, item_id) in pairs:
            otherwise(recorder)
        else:
            ask_once(recorder, tier, item_id)

    return ask


def ledgers_refuse(world, rows, result, **over):
    with raises_code(LEDGER_MISMATCH):
        line(world, rows, result, **over)


def test_the_items_a_run_asked_in_each_tier(world):
    rows = play(world)
    assert ledger.asked_items(rows) == ASKED
    with raises_code(LEDGER_MISMATCH):  # 다른 값의 함수처럼 끝난 run의 장부만 받는다
        ledger.asked_items(rows[:-1])
    without = play(world, ask=skipping(("in", "F1-q2")))
    assert ledger.asked_items(without) == {**ASKED, "in": set()}


def test_a_scored_run_with_the_items_it_asked_is_ok(world):
    by_run = scoring.score_run(
        scoring.RunState("r1", "gen", "doc", "NOT RUN", 0, world_hash=world.hash),
        world.items.values(),
        [
            scoring.Prediction(item_id, tier, "froze", (), "answer", None, None)
            for tier, item_ids in ASKED.items()
            for item_id in sorted(item_ids)
        ],
        world.people,
        tiers=("in", "near"),
    )
    for result in (score(world), by_run):
        for carried in (None, {}, {"near": ()}, {"in": [], "near": set()}):
            assert line(world, play(world), result, carried=carried)["status"] == "OK"


@pytest.mark.parametrize("item_id", sorted(ASKED["near"]))
def test_an_asked_item_that_the_result_forgot_is_a_mismatch(world, item_id):
    """예측과 필수 문항에서 함께 빠지면 채점은 그 문항을 모른다. 장부에는 물은 기록이 있다."""
    result = score(world, forget=[("near", item_id)], status="PASS")
    assert result["tiers"]["near"]["required"] == 3
    ledgers_refuse(world, play(world), result)
    result = moved(world, forget=[("near", item_id)], status="PASS")
    ledgers_refuse(world, play(world), result, carried={"near": [item_id]})


def test_an_item_that_was_never_asked_is_a_mismatch(world):
    rows = play(world, ask=skipping(("near", "F1-q4")))
    ledgers_refuse(world, rows, score(world))
    # 다른 칸에서 옮겼다고 적은 것으로는 메워지지 않는다
    ledgers_refuse(world, rows, moved(world), carried={"in": ["F1-q4"]})
    # 채점 전의 줄에서는 대조할 것이 없다
    assert line(world, rows)["task_score"] == "채점 전"


def test_a_carried_prediction_is_said_and_was_not_asked(world):
    """앞 칸에서 물은 q2의 예측을 near로 옮겼다. near의 과제 구간에는 q2의 호출이 없다."""
    rows = play(world, ask=skipping(("near", "F1-q2")))
    row = line(world, rows, moved(world), carried={"near": {"F1-q2"}})
    assert row["task_score"].endswith("near:recall=1/1/1,combine=1/1/1,revise=0/0/0,"
                                      "transfer=1/1/1,unknown=1/1/1")  # fmt: skip
    assert row["task_calls"] == 4  # in 1 + near 3
    # 옮겼다고 적었는데 물었다
    ledgers_refuse(world, play(world), moved(world), carried={"near": {"F1-q2"}})
    # 옮겼다는 문항이 그 칸의 결과에 없다
    ledgers_refuse(world, rows, moved(world), carried={"near": {"F1-q2", "F1-q3"}})
    ledgers_refuse(world, rows, moved(world), carried={"near": {"F1-q2"}, "over2": {"F1-q2"}})
    forgot = moved(world, forget=[("near", "F1-q2")])
    ledgers_refuse(world, rows, forgot, carried={"near": {"F1-q2"}})


@pytest.mark.parametrize(
    "carried",
    [
        ["near"],
        {"over4": ()},
        {"near": "F1-q2"},
        {"near": iter(["F1-q2"])},
        {"near": [None]},
        {"near": [["F1-q2"]]},
        {"near": None},
    ],
)
def test_carried_maps_a_tier_to_a_collection_of_ids(world, carried):
    rows = play(world, ask=skipping(("near", "F1-q2")))
    for result in (moved(world), None):
        with raises_code(BAD_REQUEST):
            line(world, rows, result, carried=carried)


def test_an_unavailable_item_needs_no_call(world):
    """그 분량에서 성립하지 않는 방식은 모델을 부르지 않고 불가라고 적는다."""
    rows = play(world, ask=skipping(("near", "F1-q5")))
    result = score(world, kinds={"F1-q5": "unavailable"})
    assert line(world, rows, result)["task_score"].endswith("unknown=0/0/1")
    assert line(world, play(world), result)["status"] == "OK"  # 불렀어도 된다
    ledgers_refuse(world, rows, score(world))


def test_a_probe_is_not_an_asked_item(world):
    def probe(recorder):
        with recorder.using(probe=True):
            ask_once(recorder, "near", "F1-q1")

    rows = play(world, ask=skipping(("near", "F1-q1"), otherwise=probe))
    assert ledger.asked_items(rows) == {**ASKED, "near": ASKED["near"] - {"F1-q1"}}
    ledgers_refuse(world, rows, score(world))

    def with_probes(recorder, tier, item_id):
        ask_once(recorder, tier, item_id)
        for other in ("F1-q3", None):  # 그 칸에서 묻지 않는 문항이나 id가 없는 probe
            with recorder.using(probe=True, item_or_piece_id=other):
                ask_once(recorder, tier, other)

    assert line(world, play(world, ask=with_probes), score(world))["status"] == "OK"


def test_asking_again_does_not_change_the_asked_items(world):
    def twice(recorder, tier, item_id):
        ask_once(recorder, tier, item_id)
        recorder.call(
            "generate", tokens_in_logical=100, tokens_out=2, wall_ms=1, retry_index=1
        )

    rows = play(world, ask=twice)
    assert ledger.asked_items(rows) == ASKED
    assert line(world, rows, score(world))["task_calls"] == 10


def test_a_task_call_that_names_no_item_hides_what_was_asked(world):
    """묶음 생성처럼 문항을 말하지 않는 호출이 있으면 물은 문항을 다 알 수 없다."""

    def bundled(recorder, tier, item_id):
        ask_once(recorder, tier, item_id)
        if tier == "near":
            with recorder.using(item_or_piece_id=None):
                ask_once(recorder, tier, None)

    rows = play(world, ask=bundled)
    with raises_code(LEDGER_MISMATCH):
        ledger.asked_items(rows)
    ledgers_refuse(world, rows, score(world))
    assert line(world, rows)["task_score"] == "채점 전"


def test_a_carried_item_was_asked_in_a_smaller_tier(world):
    """near에서 q1을 묻지 않고 옮겼다고 적었다. in은 q2만 물었으므로 옮길 예측이 없다."""
    rows = play(world, ask=skipping(("near", "F1-q1")))
    assert ledger.asked_items(rows)["in"] == {"F1-q2"}
    refusal = "tier near: the items \\['F1-q1'\\] are said to be carried but no smaller tier"
    with pytest.raises(ContractError, match=f"^{LEDGER_MISMATCH}: {refusal}"):
        line(world, rows, moved(world), carried={"near": {"F1-q1"}})
    # 옮긴 것 가운데 하나만 그래도 그 하나를 짚는다
    rows = play(world, ask=skipping(("near", "F1-q1"), ("near", "F1-q2")))
    with pytest.raises(ContractError, match=f"^{LEDGER_MISMATCH}: {refusal}"):
        line(world, rows, moved(world), carried={"near": {"F1-q1", "F1-q2"}})


def test_a_probe_in_the_smaller_tier_is_nothing_to_carry(world):
    """in에서 q1은 그 칸의 문항이 아니고 probe로만 물었다."""

    def with_probe(recorder, tier, item_id):
        if (tier, item_id) != ("near", "F1-q1"):
            ask_once(recorder, tier, item_id)
        if tier == "in":
            with recorder.using(probe=True, item_or_piece_id="F1-q1"):
                ask_once(recorder, tier, "F1-q1")

    rows = play(world, ask=with_probe)
    probes = [row["item_or_piece_id"] for row in rows if row.get("probe")]
    assert probes == ["F1-q1"]
    with pytest.raises(ContractError, match="tier near: .*F1-q1.* no smaller tier asked"):
        line(world, rows, moved(world), carried={"near": {"F1-q1"}})


def test_a_carried_item_that_is_unavailable_needs_no_earlier_call(world):
    rows = play(world, ask=skipping(("near", "F1-q1")))
    result = moved(world, kinds={"F1-q1": "unavailable"})
    row = line(world, rows, result, carried={"near": {"F1-q1"}})
    assert ";near:recall=0/0/1," in row["task_score"]


def test_an_item_can_be_carried_over_more_than_one_tier(world):
    """q2는 in에서만, q1은 near에서만 물었고 둘 다 over2까지 옮겼다."""
    tiers = ("in", "near", "over2")
    rows = play(world, tiers=tiers, ask=skipping(
        ("near", "F1-q2"), ("over2", "F1-q2"), ("over2", "F1-q1")))  # fmt: skip
    result = moved(world, tiers=tiers)
    carried = {"over2": {"F1-q1", "F1-q2"}, "near": {"F1-q2"}}  # 적은 순서는 상관없다
    assert line(world, rows, result, carried=carried)["status"] == "OK"


def test_an_item_asked_only_in_a_larger_tier_cannot_be_carried_back(world):
    """q2를 near에서만 물었다. in의 q2는 뒤 칸에서 옮겨 올 수 없다."""
    rows = play(world, ask=skipping(("in", "F1-q2")))
    ledgers_refuse(world, rows, moved(world), carried={"in": {"F1-q2"}})


def test_a_result_with_carried_items_names_their_records(world):
    """옮긴 문항이 있는데 결과에 옮긴 기록의 hash가 없다. 있으면 그대로 줄이 된다."""
    rows = play(world, ask=skipping(("near", "F1-q2")))
    carried = {"near": {"F1-q2"}}
    assert line(world, rows, moved(world), carried=carried)["status"] == "OK"
    refusal = "items are said to be carried but the result has no carried_sha256"
    with pytest.raises(ContractError, match=f"^{LEDGER_MISMATCH}: {refusal}"):
        line(world, rows, score(world), carried=carried)


@pytest.mark.parametrize("carried", [None, {}, {"near": ()}, {"in": [], "near": set()}])
def test_a_result_without_carried_items_names_no_records(world, carried):
    rows = play(world)
    assert line(world, rows, score(world), carried=carried)["status"] == "OK"
    refusal = "the result has a carried_sha256 but no item is said to be carried"
    with pytest.raises(ContractError, match=f"^{LEDGER_MISMATCH}: {refusal}"):
        line(world, rows, moved(world), carried=carried)


@pytest.mark.parametrize("status", ["FAILED", "INVALID"])
def test_a_line_that_is_not_ok_does_not_look_for_the_carried_records(world, status):
    rows = play(world)
    full = line(world, rows, score(world))["task_score"]
    for row in (
        line(world, rows, moved(world), status=status),
        line(world, rows, score(world), carried={"near": {"F1-q2"}}, status=status),
    ):
        assert (row["status"], row["task_calls"]) == (status, 5)
        assert row["task_score"] == (full if status == "FAILED" else None)


# --- 다시 물은 문항의 요청 수 ---------------------------------------------------------------


def test_the_line_counts_every_time_a_choice_was_asked(world):
    """near의 q1만 두 번 물었다. 후보마다 한 행이므로 행은 6 × 5다."""

    def choices(recorder, tier, item_id):
        for number in (1, 2) if (tier, item_id) == ("near", "F1-q1") else (1,):
            with recorder.using(ask_index=number):
                for _ in range(5):
                    recorder.call("loglik", tokens_in_logical=100, tokens_out=2, wall_ms=1)

    rows = play(world, ask=choices)
    row = line(world, rows, score(world))
    assert (row["task_calls"], row["task_answer_requests"]) == (30, 6)
    found = ledger.tier_values(rows)
    assert [found[tier]["increment"]["answer_requests"] for tier in found] == [1, 5]
    assert ledger.asked_items(rows) == ASKED
    # 물은 차례를 적지 않은 장부에서는 같은 구간의 두 번이 하나로 보인다
    old = [{name: value for name, value in r.items() if name != "ask_index"} for r in rows]
    assert line(world, old, score(world))["task_answer_requests"] == 5


@pytest.mark.parametrize("status", ["OK", "FAILED", "INVALID"])
def test_a_result_comes_with_the_hash_of_its_file(world, status):
    rows, result = play(world), score(world)
    assert line(world, rows, result, status=status)["result_sha256"] == HASH
    with raises_code(BAD_REQUEST):
        line(world, rows, result, status=status, result_sha256=None)


@pytest.mark.parametrize("status", ["OK", "FAILED"])
def test_a_scored_line_without_the_result_hash_is_refused(world, status):
    row = line(world, play(world), score(world), status=status)
    data = ledger.append_ledger(b"", row)
    ledger.verify_ledger(data)
    with raises_code(BAD_REQUEST):  # 붙일 때
        ledger.append_ledger(b"", {**row, "result_sha256": None})
    # 읽을 때: 파일의 글에서 그 칸만 비웠다. 한 줄뿐이라 hash 사슬은 그대로 맞다
    header, text = data[:-1].split(b"\n")
    cells = text.split(b"\t")
    place = ledger.LEDGER_COLUMNS.index("result_sha256")
    assert cells[place] == HASH.encode()
    cells[place] = b""
    with raises_code(LEDGER_MISMATCH):
        ledger.verify_ledger(header + b"\n" + b"\t".join(cells) + b"\n")


def test_lines_of_real_runs_pass_the_check_of_the_line(world):
    runs = [
        line(world, play(world, tiers=("near",)), score(world, tiers=("near",))),
        line(world, play(world), score(world)),
        line(world, play(world)),  # 채점 전
        *(line(world, play(world), score(world), status=s) for s in ("FAILED", "INVALID")),
        *(line(world, play(world), status=s) for s in ("FAILED", "INVALID")),
        *(line(world, play(world)[:-1], score(world), status=s) for s in ("FAILED", "INVALID")),
        *(line(world, play(world)[1:], score(world), status=s) for s in ("FAILED", "INVALID")),
    ]
    data = b""
    for number, row in enumerate(runs, start=1):
        data = ledger.append_ledger(data, {**row, "run_id": f"r{number}"})
    tiers = [row["tiers"] for row in ledger.verify_ledger(data)]
    assert tiers == ["near", *["in,near"] * 6, *[None] * 4]  # 뒤의 넷은 행이 빠진 장부다


def test_the_line_of_a_run_over_three_tiers(world):
    """obs/in에는 물을 문항이 없어 세 칸의 run은 doc에서만 된다."""
    tiers = ("in", "near", "over2")
    row = line(world, play(world, tiers=tiers), score(world, tiers=tiers))
    (read,) = ledger.verify_ledger(ledger.append_ledger(b"", row))
    assert read["tiers"] == "in,near,over2"
    assert [part.split(":")[0] for part in read["task_score"].split(";")] == list(tiers)


@pytest.mark.parametrize("status", ["INVALID", "FAILED"])
def test_a_line_that_is_not_ok_is_not_matched_against_the_asked_items(world, status):
    """끝나지 않은 run의 장부는 물은 문항이 모자란 것이 보통이다. 비용도 점수도 전과 같이 남는다."""
    rows, result = play(world, ask=skipping(("near", "F1-q4"))), score(world)
    row = line(world, rows, result, status=status)
    assert (row["tiers"], row["task_calls"]) == ("in,near", 4)
    # INVALID에는 점수가 없다
    full = line(world, play(world), result)["task_score"]
    assert row["task_score"] == (full if status == "FAILED" else None)

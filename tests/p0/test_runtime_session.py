"""세션의 시험: 상태 전이, 칸과 경계, 구간, state digest, 문항의 문맥, 예산.

모두 시험용 어댑터와 backend(이름에 Double)로 돈다. 모델이 없으므로 통과는 「arm이 돈다」는
증거가 아니다. 기대값은 손으로 센 것이다.
"""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from fcl.contracts.adapter import Answer, Capabilities, GeneratedText
from fcl.contracts.budget import Budget, budget_values, check_budget
from fcl.contracts.canon import root_id
from fcl.contracts.errors import (
    BAD_REQUEST,
    BUDGET_EXCEEDED,
    FEED_CLOSED,
    INTERNAL,
    REVISION_MISMATCH,
    STATE_MUTATED,
    UNSUPPORTED_OP,
    ContractError,
)
from fcl.contracts.ledger import build_ledger_row, check_metrics, five_values
from fcl.contracts.vocab import HOLD_ANSWER
from fcl.runtime.config import RunConfig, Tier, read_config
from tests.p0 import runtime_doubles as doubles
from tests.p0.runtime_doubles import (
    ClockDouble,
    OpenBackendDouble,
    calls,
    done,
    events,
    lines,
    metrics,
    piece,
    question,
    running,
    start_payload,
    world_config,
)


def segments(rows):
    """segment 행의 (구간, 칸, n_inputs)."""
    return [(r["segment"], r["tier"], r["n_inputs"]) for r in rows if r["row_type"] == "segment"]


# --- 칸을 잇는 세션 ------------------------------------------------------------------------


def test_two_tiers_in_one_session(tmp_path):
    with running(config=world_config(2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        added = client.feed(1, 2)
        assert [entry["root_id"] for entry in added["pieces"]] == [
            root_id("p1", "Piece 1."), root_id("p2", "Piece 2.")
        ]  # fmt: skip
        client.ok("end_feed")
        client.ask("i1")
        client.ok("task_batch", {"questions": [question("i2"), question("i3")], "mode": "gen"})
        client.feed(3, reopen=True)
        client.ok("end_feed")
        client.ask("i1")
        assert client.ok("status")["session"]["pieces"] == 3
        client.ok("shutdown")
    assert client.exit_code == 0

    rows = check_metrics(
        metrics(tmp_path), complete=True, required_segments=("prep", "feed", "task")
    )
    assert segments(rows) == [
        ("prep", None, 0), ("feed", "in", 2), ("task", "in", 3), ("feed", "near", 1),
        ("task", "near", 1),
    ]  # fmt: skip
    states = [(r["segment"], r["input_index"], r["piece_id"], r["state_bytes"])
              for r in rows if r["row_type"] == "state"]  # fmt: skip
    # 「Piece 1.」은 8 byte다. 준비 구간과 투입 끝의 행은 넣은 입력이 아니라 순번이 없다.
    assert states == [("prep", None, None, 0), ("feed", 1, "p1", 8), ("feed", 2, "p2", 16),
                      ("feed", None, None, 16), ("feed", 1, "p3", 24),
                      ("feed", None, None, 24)]  # fmt: skip
    assert [r["call_index"] for r in calls(rows)] == [1, 2, 3, 4]
    assert {r["run_id"] for r in rows} == {"r1"}
    assert [p.name for p in tmp_path.rglob("metrics.jsonl")] == ["metrics.jsonl"]
    assert done(tmp_path)["status"] == "OK"


def test_more_than_one_tier_needs_the_capability_to_reopen(tmp_path):
    with running(config=world_config(1, 2), adapter=doubles.NoReopenAdapterDouble) as client:
        response = client.send("session_start", start_payload(tmp_path))
        assert response.error.code == UNSUPPORTED_OP and "reopen_feed" in response.error.message
        assert client.ok("status")["session"] is None
    assert list(tmp_path.rglob("*")) == [tmp_path / "state"]

    with running(config=world_config(1), adapter=doubles.NoReopenAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        assert client.refused("end_feed", {"reopen": True}) == FEED_CLOSED
        client.ok("shutdown")
    assert done(tmp_path)["status"] == "OK"


@pytest.mark.parametrize(
    "changes, code",
    [
        ({"device": "cuda"}, INTERNAL),
        ({"dtype": "float16"}, INTERNAL),
        ({"served_w": 1024}, INTERNAL),
        ({"model_id": "fcl-tests/other"}, REVISION_MISMATCH),
        ({"revision": "e" * 40}, REVISION_MISMATCH),
        ({"record": {"revision": "e" * 40}}, REVISION_MISMATCH),
    ],
)
def test_a_backend_that_opens_something_else_opens_no_session(tmp_path, changes, code):
    base = f"local:{doubles.MODEL}@{doubles.REVISION}"
    with running(config=world_config(1), open_backend=OpenBackendDouble(**changes)) as client:
        assert client.refused("session_start", start_payload(tmp_path, base=base)) == code
        assert client.ok("status")["state"] == "before_session"
    assert not (tmp_path / "runs").exists()


def test_a_revision_that_was_not_pinned_is_the_one_that_was_opened(tmp_path):
    with running(config=world_config(1)) as client:
        data = client.ok("session_start", start_payload(tmp_path))
    assert data["model"]["revision"] == doubles.REVISION


# --- 칸의 경계 ------------------------------------------------------------------------------


@pytest.fixture
def fed(tmp_path):
    """누적 (2, 3)인 두 칸의 세션에서 조각 하나를 넣은 때."""
    with running(config=world_config(2, 3)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        yield client


def test_a_batch_that_goes_over_the_boundary_feeds_nothing(fed, tmp_path):
    before, rows = fed.digest(), metrics(tmp_path)
    assert fed.refused("experience_add", {"pieces": [piece(2), piece(3)]}) == BAD_REQUEST
    assert (fed.digest(), metrics(tmp_path)) == (before, rows)
    fed.feed(2)  # 경계까지는 받는다


def test_the_feed_does_not_end_before_the_boundary(fed, tmp_path):
    before, rows = fed.digest(), metrics(tmp_path)
    assert fed.refused("end_feed") == BAD_REQUEST
    assert (fed.digest(), metrics(tmp_path)) == (before, rows)
    assert fed.ok("status")["state"] == "feed_open"


def test_after_the_last_tier_nothing_is_fed(fed, tmp_path):
    fed.feed(2)
    fed.ok("end_feed")
    fed.ask("i1")
    fed.feed(3, reopen=True)
    fed.ok("end_feed")
    fed.ask("i1")
    before, rows = fed.digest(), metrics(tmp_path)
    more = {"pieces": [piece(4)], "reopen": True}
    assert fed.refused("experience_add", more) == FEED_CLOSED
    assert fed.refused("end_feed", {"reopen": True}) == FEED_CLOSED
    assert (fed.digest(), metrics(tmp_path)) == (before, rows)
    fed.ask("i2")  # 과제는 그대로 이어진다


def test_a_tier_with_new_pieces_is_not_opened_empty(fed, tmp_path):
    fed.feed(2)
    fed.ok("end_feed")
    fed.ask("i1")
    before, rows = fed.digest(), metrics(tmp_path)
    assert fed.refused("end_feed", {"reopen": True}) == BAD_REQUEST
    # 거꾸로, 새 조각이 없는 묶음은 칸을 열지 않는다
    assert fed.refused("experience_add", {"pieces": [piece(1)], "reopen": True}) == BAD_REQUEST
    # 경계를 넘는 묶음은 닫힌 투입도 다시 열지 않는다
    over = {"pieces": [piece(3), piece(4)], "reopen": True}
    assert fed.refused("experience_add", over) == BAD_REQUEST
    assert (fed.digest(), metrics(tmp_path)) == (before, rows)


def test_a_tier_without_new_pieces_is_opened_by_end_feed(tmp_path):
    with running(config=world_config(2, 2)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        client.ok("end_feed")
        client.ask("i1")
        assert client.ok("end_feed", {"reopen": True})["state_size"]["records"] == 2
        client.ask("i1")
        client.ok("shutdown")
    rows = check_metrics(metrics(tmp_path), complete=True)
    assert segments(rows)[1:] == [
        ("feed", "in", 2), ("task", "in", 1), ("feed", "near", 0), ("task", "near", 1)
    ]  # fmt: skip
    assert done(tmp_path)["status"] == "OK"


def test_three_tiers_without_any_piece(tmp_path):
    with running(config=world_config(0, 0, 0)) as client:
        client.ok("session_start", start_payload(tmp_path))
        for number, tier in enumerate(("in", "near", "over2")):
            client.ok("end_feed", {"reopen": True} if number else {})
            client.ask("i1")
        client.ok("shutdown")
    rows = check_metrics(metrics(tmp_path), complete=True)
    assert segments(rows)[1:] == [
        (name, tier, count)
        for tier in ("in", "near", "over2")
        for name, count in (("feed", 0), ("task", 1))
    ]
    assert done(tmp_path)["status"] == "OK"


def test_a_piece_of_the_other_rendering_is_refused(fed):
    assert fed.refused("experience_add", {"pieces": [piece(2, kind="obs")]}) == BAD_REQUEST


# --- 세계 없는 세션 -------------------------------------------------------------------------


def test_a_session_without_a_world_feeds_the_same_tier_again(tmp_path):
    payload = start_payload(tmp_path, seeds={"world_seed": None})
    with running() as client:
        client.ok("session_start", payload)
        client.ok("experience_add", {"pieces": [{"kind": "obs", "text": "A note."}]})
        client.ok("end_feed")
        client.ask("i1")
        assert client.refused("end_feed", {"reopen": True}) == FEED_CLOSED
        client.ok("experience_add", {
            "pieces": [{"kind": "user-answer", "text": "Yes."}, piece(1)], "reopen": True,
        })  # fmt: skip
        client.ok("end_feed")
        client.ask("i2")
        client.ok("shutdown")
    assert segments(metrics(tmp_path)) == [
        ("prep", None, 0), ("feed", "in", 1), ("task", "in", 1), ("feed", "in", 2),
        ("task", "in", 1),
    ]  # fmt: skip
    assert done(tmp_path)["status"] == "OK"
    manifest = json.loads((tmp_path / "runs/r1/manifest.json").read_bytes())
    assert manifest["data"]["no_world"] is True and manifest["data"]["tiers"] == ["in"]


@pytest.mark.parametrize("config, seed", [(None, 1), (world_config(1), None)])
def test_the_world_seed_goes_with_the_world(tmp_path, config, seed):
    with running(config=config) as client:
        payload = start_payload(tmp_path, seeds={"world_seed": seed})
        assert client.refused("session_start", payload) == BAD_REQUEST


# --- 넣은 조각 --------------------------------------------------------------------------------


def test_a_piece_sent_again_adds_nothing(fed, tmp_path):
    source = tmp_path / "state/r1/source_ledger.jsonl"
    before = (source.read_bytes(), metrics(tmp_path), fed.digest())
    answer = fed.feed(1)
    assert answer["pieces"] == [{"root_id": root_id("p1", "Piece 1."), "trace": None}]
    assert (source.read_bytes(), metrics(tmp_path), fed.digest()) == before
    # 한 묶음에 두 번 든 조각도 한 번이다. 앞의 줄은 그대로고 뒤에 붙는다.
    fed.feed(1, 2, 2)
    assert source.read_bytes().startswith(before[0])
    entries = lines(source)
    assert [(e["index"], e["root_id"], e["kind"], e["origin"], e["at"]) for e in entries] == [
        (n, root_id(f"p{n}", f"Piece {n}."), "doc", "observed", doubles.UTC) for n in (1, 2)
    ]
    fed.ok("end_feed")
    assert segments(metrics(tmp_path))[-1] == ("feed", "in", 2)


def test_generated_text_is_not_a_source(tmp_path):
    with running(config=world_config(2), adapter=doubles.SummaryAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        size = client.ok("end_feed")["state_size"]
        assert size["records"] == 3  # 조각 둘과 만든 글 하나
        assert client.ok("status")["session"]["pieces"] == 2
    entries = lines(tmp_path / "state/r1/source_ledger.jsonl")
    assert [entry["origin"] for entry in entries] == ["observed", "observed"]


# --- state digest -----------------------------------------------------------------------------


def test_a_question_that_changes_the_state_ends_the_session(tmp_path):
    with running(config=world_config(1), adapter=doubles.MutatingAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        digest = client.ok("end_feed")["state_digest"]
        client.ask("i1")
        assert client.refused("ask", {**question("i2", "mutate"), "mode": "gen"}) == STATE_MUTATED
        assert client.refused("ask", {**question("i3"), "mode": "gen"}) == STATE_MUTATED
        changed = client.digest()
        client.ok("shutdown")
    assert changed != digest
    asked = [(e["item_id"], e["state_digest"]) for e in events(tmp_path, "asked")]
    assert asked == [("i1", digest), ("i2", changed)]
    (mutated,) = events(tmp_path, "state-mutated")
    assert (mutated["item_id"], mutated["state_digest"]) == ("i2", changed)
    predictions = lines(tmp_path / "runs/r1/outputs/predictions.jsonl")
    assert [line["item_id"] for line in predictions] == ["i1"]
    end = done(tmp_path)
    assert end["status"] == "INVALID" and STATE_MUTATED in end["reason"]


def test_a_state_changed_after_the_last_question_is_seen_at_the_end(tmp_path):
    with running(config=world_config(1), adapter=doubles.LateMutatingAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    task = [e for e in events(tmp_path) if e.get("segment") == "task"]
    assert [e["event"] for e in task] == ["segment-open", "segment-close"]
    assert task[0]["state_digest"] != task[1]["state_digest"]
    assert done(tmp_path)["status"] == "INVALID"


def test_every_digest_of_an_honest_session_is_the_same(tmp_path):
    with running(config=world_config(1)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        digest = client.ok("end_feed")["state_digest"]
        client.ask("i1")
        client.ok("shutdown")
    after = events(tmp_path)[3:-1]
    assert [e["event"] for e in after] == ["segment-open", "asked", "segment-close"]
    assert {e["state_digest"] for e in after} == {digest}


def test_a_broken_feed_ends_the_session_and_a_failed_question_does_not(tmp_path):
    with running(config=world_config(2), adapter=doubles.FailingAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        broken = {"pieces": [piece(2, "break")]}
        assert client.refused("experience_add", broken) == INTERNAL
        assert client.refused("end_feed") == INTERNAL
        assert client.ok("status")["state"] == "feed_open"
        client.ok("shutdown")
    end = done(tmp_path)
    assert end["status"] == "INVALID" and "experience_add failed" in end["reason"]

    with running(config=world_config(0), adapter=doubles.FailingAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path, run_id="r2"))
        client.ok("end_feed")
        assert client.refused("ask", {**question("i1", "break"), "mode": "gen"}) == INTERNAL
        client.ask("i1")
        client.ok("shutdown")
    assert done(tmp_path, "r2")["status"] == "OK"
    # 답을 받은 것은 둘째 요청이지만 물은 문항은 하나다
    assert segments(metrics(tmp_path, "r2"))[-1] == ("task", "in", 1)
    assert len(lines(tmp_path / "runs/r2/outputs/predictions.jsonl")) == 1
    assert lines(tmp_path / "runs/r2/outputs/reasks.jsonl") == []


class LeakingAdapterDouble(doubles.AdapterDouble):
    """첫 질문의 digest를 잰 바로 뒤에 임시 정보가 남고, 다음 질문이 그것을 읽고 지운다.

    질문 뒤의 digest와 구간 앞뒤의 digest는 모두 같다.
    """

    asked = 0
    leaving = False

    def ask(self, asked, mode):
        self.asked += 1
        self.leaving = self.asked == 1
        if isinstance(self.pieces[-1], GeneratedText):
            asked = replace(asked, question=self.pieces.pop().text)
        return super().ask(asked, mode)

    def state_digest(self):
        digest = super().state_digest()
        if self.leaving:
            self.leaving = False
            self.pieces.append(GeneratedText("a note"))
        return digest


def check_the_second_question_was_refused(root, opener, digest, changed):
    """첫 문항 i1만 물었다. i2는 군에 가지 않았고 그 까닭이 이벤트와 DONE에 있다."""
    assert changed != digest
    rows = metrics(root)
    assert opener.backends[0].forwards == 1
    assert [r["item_or_piece_id"] for r in calls(rows)] == ["i1"]
    assert segments(rows)[-1] == ("task", "in", 1)
    assert [(e["item_id"], e["state_digest"]) for e in events(root, "asked")] == [("i1", digest)]
    (mutated,) = events(root, "state-mutated")
    assert (mutated["tier"], mutated["item_id"]) == ("in", "i2")
    assert mutated["state_digest"] == changed
    predictions = lines(root / "runs/r1/outputs/predictions.jsonl")
    assert [line["item_id"] for line in predictions] == ["i1"]
    assert events(root, "ask-failed") == []
    end = done(root)
    assert end["status"] == "INVALID" and STATE_MUTATED in end["reason"]


def test_a_state_changed_between_two_questions_stops_the_second_one(tmp_path):
    opener = OpenBackendDouble()
    with running(
        config=world_config(1), adapter=LeakingAdapterDouble, open_backend=opener
    ) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        digest = client.ok("end_feed")["state_digest"]
        client.ask("i1")
        changed = client.digest()
        assert client.refused("ask", {**question("i2"), "mode": "gen"}) == STATE_MUTATED
        assert client.refused("ask", {**question("i3"), "mode": "gen"}) == STATE_MUTATED
        client.ok("shutdown")
    check_the_second_question_was_refused(tmp_path, opener, digest, changed)


def test_a_state_changed_inside_a_batch_stops_its_next_question(tmp_path):
    opener = OpenBackendDouble()
    with running(
        config=world_config(1), adapter=LeakingAdapterDouble, open_backend=opener
    ) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        digest = client.ok("end_feed")["state_digest"]
        assert client.refused("task_batch", batch("i1", "i2", mode="gen")) == STATE_MUTATED
        changed = client.digest()
        assert client.refused("task_batch", batch("i3", mode="gen")) == STATE_MUTATED
        client.ok("shutdown")
    check_the_second_question_was_refused(tmp_path, opener, digest, changed)


def _break(self):
    raise RuntimeError("the adapter broke")


def _use_the_model(self):
    """창 밖이라 거부된다. 그 코드(BAD_REQUEST)가 요청의 답이 되어서는 안 된다."""
    self.backend.generate("Look back.", max_new_tokens=4)


class UncheckedAdapterDouble(doubles.AdapterDouble):
    """질문에 `lose`가 있으면 20 ms가 걸려 답하고, 바로 뒤의 state_digest 한 번이 `lose`로 끝난다."""

    clock: ClockDouble
    losing = False

    def lose(self):
        raise NotImplementedError

    def ask(self, asked, mode):
        self.losing = "lose" in asked.question
        self.clock.advance(20)
        return super().ask(asked, mode)

    def state_digest(self):
        if self.losing:
            self.losing = False
            self.lose()
        return super().state_digest()


UNCHECKED = "the state could not be checked"


@pytest.mark.parametrize("lose", [_break, _use_the_model])
@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
def test_a_state_that_cannot_be_read_after_a_question_ends_the_session(
    tmp_path, monkeypatch, on_shutdown, lose
):
    clock, opener = ClockDouble(), OpenBackendDouble()
    monkeypatch.setattr(UncheckedAdapterDouble, "clock", clock, raising=False)
    monkeypatch.setattr(UncheckedAdapterDouble, "lose", lose)
    with running(
        config=world_config(1, on_shutdown=on_shutdown), adapter=UncheckedAdapterDouble,
        open_backend=opener, monotonic_ns=clock,
    ) as client:  # fmt: skip
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        digest = client.ok("end_feed")["state_digest"]
        client.ask("i1")
        assert client.refused("ask", {**question("i1", "lose"), "mode": "gen"}) == INTERNAL
        for op, payload in (("ask", {**question("i2"), "mode": "gen"}), ("save", {})):
            assert client.refused(op, payload) == INTERNAL, op
        assert client.digest() == digest  # state는 바뀌지 않았다. 그때 알 수 없었을 뿐이다
        client.ok("shutdown")
    # 군은 두 번 답했다. 둘째 물음도 차례에 들고 그 시간도 구간의 것이다
    asked = [(e["item_id"], e.get("state_digest")) for e in events(tmp_path, "asked")]
    assert asked == [("i1", digest), ("i1", None)]
    rows = metrics(tmp_path)
    assert [(r["item_or_piece_id"], r["ask_index"]) for r in calls(rows)] == [("i1", 1), ("i1", 2)]
    assert opener.backends[0].forwards == 2
    assert [r["wall_ms"] for r in rows if r["row_type"] == "segment"][-1] == 20 + 20
    outputs = tmp_path / "runs/r1/outputs"
    assert len(lines(outputs / "predictions.jsonl")) == 1
    assert lines(outputs / "reasks.jsonl") == []
    for absent in ("ask-failed", "state-mutated", "suspend"):
        assert events(tmp_path, absent) == []
    end = done(tmp_path)
    assert end["status"] == "INVALID" and end["reason"].startswith(UNCHECKED)


@pytest.mark.parametrize("lose", [_break, _use_the_model])
@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
@pytest.mark.parametrize("answered", [0, 1])  # 0이면 과제 구간을 여는 때의 digest다
def test_a_state_that_cannot_be_read_before_a_question_does_not_reach_the_group(
    tmp_path, reach, on_shutdown, lose, answered
):
    opener = OpenBackendDouble()
    with running(
        config=world_config(1, on_shutdown=on_shutdown), adapter=Reaching, open_backend=opener
    ) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        for _ in range(answered):
            client.ask("i1")
        reach("state_digest", lose)
        assert client.refused("ask", {**question("i2"), "mode": "gen"}) == INTERNAL
        reach(None, None)
        assert client.refused("ask", {**question("i2"), "mode": "gen"}) == INTERNAL
        client.ok("shutdown")
    rows = metrics(tmp_path)
    assert opener.backends[0].forwards == len(calls(rows)) == answered
    assert segments(rows)[-1] == ("task", "in", answered)
    assert [e["item_id"] for e in events(tmp_path, "asked")] == ["i1"] * answered
    for absent in ("ask-failed", "state-mutated", "suspend"):
        assert events(tmp_path, absent) == []
    end = done(tmp_path)
    assert end["status"] == "INVALID" and end["reason"].startswith(UNCHECKED)


# --- 실패한 질문의 기록 -----------------------------------------------------------------------------


class UnansweringAdapterDouble(doubles.MutatingAdapterDouble):
    """모델을 부른 뒤, 질문의 글이 말하는 대로 실패한다."""

    def ask(self, asked, mode):
        answer = super().ask(asked, mode)
        if "refuse" in asked.question:
            raise ContractError(UNSUPPORTED_OP, "not this one")
        if "break" in asked.question:
            raise RuntimeError("the adapter broke")
        if "shapeless" in asked.question:
            return Answer("", None, "no such kind")
        return None if "nothing" in asked.question else answer


def failed_questions(root):
    return [(e["tier"], e["item_id"], e["error_code"]) for e in events(root, "ask-failed")]


@pytest.mark.parametrize(
    "text, code",
    [
        ("refuse", UNSUPPORTED_OP), ("break", INTERNAL), ("shapeless", INTERNAL),
        ("nothing", INTERNAL),
    ],
)  # fmt: skip
def test_a_failed_question_says_why_in_the_events(tmp_path, text, code):
    with running(config=world_config(1), adapter=UnansweringAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        digest = client.ok("end_feed")["state_digest"]
        assert client.refused("ask", {**question("i1", text), "mode": "gen"}) == code
        client.ask("i2")  # 그 질문만 실패했다
        client.ok("shutdown")
    assert failed_questions(tmp_path) == [("in", "i1", code)]
    task = [e["event"] for e in events(tmp_path)][3:]
    assert task == ["segment-open", "asked", "ask-failed", "asked", "segment-close", "end"]
    assert {e["state_digest"] for e in events(tmp_path, "asked")} == {digest}
    assert [r["item_or_piece_id"] for r in calls(metrics(tmp_path))] == ["i1", "i2"]
    predictions = lines(tmp_path / "runs/r1/outputs/predictions.jsonl")
    assert [line["item_id"] for line in predictions] == ["i2"]
    assert (done(tmp_path)["status"], done(tmp_path)["reason"]) == ("OK", None)


def test_the_failed_question_of_a_batch_is_the_one_that_is_named(tmp_path):
    with running(config=world_config(1), adapter=UnansweringAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        questions = [question("i1"), question("i2", "break"), question("i3")]
        assert client.refused("task_batch", {"questions": questions, "mode": "gen"}) == INTERNAL
        client.ok("shutdown")
    assert failed_questions(tmp_path) == [("in", "i2", INTERNAL)]
    assert [e["item_id"] for e in events(tmp_path, "asked")] == ["i1", "i2"]
    assert done(tmp_path)["status"] == "OK"


@pytest.mark.parametrize("text", ["mutate", "mutate and break"])
def test_a_question_that_ended_the_session_is_not_a_failed_one(tmp_path, text):
    with running(config=world_config(1), adapter=UnansweringAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        assert client.refused("ask", {**question("i1", text), "mode": "gen"}) == STATE_MUTATED
        client.ok("shutdown")
    assert failed_questions(tmp_path) == [] and len(events(tmp_path, "state-mutated")) == 1
    assert done(tmp_path)["status"] == "INVALID"


class HidingAdapterDouble(doubles.AdapterDouble):
    """예산의 예외를 다른 예외로 바꾼다."""

    def ask(self, asked, mode):
        try:
            return super().ask(asked, mode)
        except ContractError:
            raise RuntimeError("the adapter broke") from None


@pytest.mark.parametrize(
    "adapter, code",
    [
        (doubles.AdapterDouble, BUDGET_EXCEEDED),
        (doubles.StubbornAdapterDouble, BUDGET_EXCEEDED),
        (HidingAdapterDouble, INTERNAL),
    ],
)
def test_a_question_over_the_budget_is_not_a_failed_one(tmp_path, adapter, code):
    with running(config=world_config(1), adapter=adapter) as client:
        client.ok("session_start", start_payload(tmp_path, budget={"calls": 1}))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        assert client.refused("ask", {**question("i2"), "mode": "gen"}) == code
        client.ok("shutdown")
    assert failed_questions(tmp_path) == []
    assert [e["reason"] for e in events(tmp_path, "budget-exceeded")] == ["calls"]
    assert done(tmp_path)["status"] == "OK"  # 넘긴 것은 채점이 장부에서 본다


class ForeignError(Exception):
    """계약의 것이 아닌데 `code`가 있는 예외(HTTP의 오류 등)."""

    code = 404


class ForeignAdapterDouble(doubles.AdapterDouble):
    def feed_piece(self, record):
        raise ForeignError("not found")


def test_a_code_that_is_not_of_the_contract_is_an_internal_error(tmp_path):
    """투입이 도중에 끝난 세션은 그 예외에 `code`가 있어도 더 이어지지 않는다."""
    with running(config=world_config(1), adapter=ForeignAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        assert client.refused("experience_add", {"pieces": [piece(1)]}) == INTERNAL
        assert client.refused("end_feed") == INTERNAL
        client.ok("shutdown")
    end = done(tmp_path)
    assert end["status"] == "INVALID"
    assert end["reason"].startswith("experience_add failed with ForeignError; ")


# --- 문항의 문맥 --------------------------------------------------------------------------------


def test_every_call_of_a_question_carries_its_item(tmp_path):
    with running(config=world_config(1)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.ask("i2", "What happened twice?")
        client.ask("i3")
        client.ok("shutdown")
    rows = metrics(tmp_path)
    assert [(r["item_or_piece_id"], r["retry_index"]) for r in calls(rows)] == [
        ("i1", 0), ("i2", 0), ("i2", 1), ("i3", 0)
    ]  # fmt: skip
    assert segments(rows)[-1] == ("task", "in", 3)
    line = dict(
        run_id="r1", phase="P0", layer="S", group="transformer", base="local:a/b",
        arm="ctx-full", world_hash=doubles.HASH, rendering="doc", status="OK",
        manifest_sha256=doubles.HASH, metrics_sha256=doubles.HASH, result_sha256=None,
    )  # fmt: skip
    assert build_ledger_row(**line, metrics=rows)["task_answer_requests"] == 4


def test_a_question_asked_again_is_not_another_input(tmp_path):
    with running(config=world_config(1)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        for item_id in ("i1", "i1", "i2"):
            client.ask(item_id)
        client.ok("shutdown")
    rows = metrics(tmp_path)
    assert len(calls(rows)) == 3 and segments(rows)[-1] == ("task", "in", 2)


# --- 구간의 시간 ---------------------------------------------------------------------------------


class SlowAdapterDouble(doubles.AdapterDouble):
    """조각마다 10 ms, 투입의 끝에 5 ms, 질문마다 20 ms가 걸린다."""

    clock: ClockDouble

    def feed_piece(self, record):
        self.clock.advance(10)
        return super().feed_piece(record)

    def end_feed(self):
        self.clock.advance(5)
        return super().end_feed()

    def ask(self, asked, mode):
        self.clock.advance(20)
        return super().ask(asked, mode)


def test_the_task_segment_ends_with_the_last_answer(tmp_path):
    clock = SlowAdapterDouble.clock = ClockDouble()
    with running(
        config=world_config(2, 3), adapter=SlowAdapterDouble, monotonic_ns=clock
    ) as client:
        client.ok("session_start", start_payload(tmp_path))
        clock.advance(1000)  # 첫 조각 앞의 기다림은 어느 구간의 것도 아니다
        client.feed(1, 2)
        client.ok("end_feed")
        clock.advance(1000)
        usage = client.send("ask", {**question("i1"), "mode": "gen"}).usage
        clock.advance(7)  # 질문 사이의 기다림은 과제 구간의 것이다
        client.ask("i2")
        clock.advance(1000)  # 마지막 답 뒤의 기다림은 아니다
        client.feed(3, reopen=True)
        client.ok("end_feed")
        client.ask("i1")
        clock.advance(1000)
        client.ok("shutdown")
    assert usage["wall_ms"] == 20 and usage["calls"] == 1 and usage["state_bytes"] == 16
    walls = [r["wall_ms"] for r in metrics(tmp_path) if r["row_type"] == "segment"]
    assert walls == [0, 2 * 10 + 5, 20 + 7 + 20, 10 + 5, 20]


# --- 예산 -----------------------------------------------------------------------------------------


def ready(client, root, budget):
    client.ok("session_start", start_payload(root, budget=budget))
    client.feed(1)
    client.ok("end_feed")


def test_the_budget_stops_the_call_after_the_one_that_went_over(tmp_path):
    opener = OpenBackendDouble()
    with running(config=world_config(1), open_backend=opener) as client:
        ready(client, tmp_path, {"tokens_out": 5})  # 호출 하나가 3 token이다
        client.ask("i1")
        asked = {**question("i2", "twice twice"), "mode": "gen"}
        assert client.refused("ask", asked) == BUDGET_EXCEEDED  # 둘째 호출에서 6이 된다
        assert opener.backends[0].forwards == 2  # 재호출은 forward 앞에서 막혔다
        assert client.refused("ask", {**question("i3"), "mode": "gen"}) == BUDGET_EXCEEDED
        assert client.refused("models_check", {"base": f"local:{doubles.MODEL}"}) == (
            BUDGET_EXCEEDED
        )
        assert client.ok("status")["state"] == "feed_closed"
        client.ok("shutdown")
    assert opener.backends[0].forwards == 2 and len(opener.backends) == 1
    rows = metrics(tmp_path)
    assert [(r["call_index"], r["item_or_piece_id"]) for r in calls(rows)] == [
        (1, "i1"), (2, "i2")
    ]  # fmt: skip
    assert budget_values(rows)["tokens_out"] == 6
    assert [e["reason"] for e in events(tmp_path, "budget-exceeded")] == ["tokens_out"]
    raw = lines(tmp_path / "runs/r1/outputs/calls.jsonl")
    assert [(line["call_index"], line["item_or_piece_id"]) for line in raw] == [
        (1, "i1"), (2, "i2")
    ]  # fmt: skip
    # 장부는 온전하다. 넘긴 run이 INVALID인지는 채점이 장부에서 판정한다.
    assert done(tmp_path)["status"] == "OK"


class FourCandidatesAdapterDouble(doubles.AdapterDouble):
    """질문마다 후보 넷의 log 확률을 한 번에 청한다."""

    def ask(self, asked, mode):
        self.backend.loglik(asked.question, ["glowed", "froze", "sank", "rang"])
        return super().ask(asked, mode)


def test_the_budget_stops_the_candidates_of_one_question(tmp_path):
    opener = OpenBackendDouble()
    with running(
        config=world_config(1), adapter=FourCandidatesAdapterDouble, open_backend=opener
    ) as client:
        ready(client, tmp_path, {"calls": 1})
        assert client.refused("ask", {**question("i1"), "mode": "gen"}) == BUDGET_EXCEEDED
        client.ok("shutdown")
    assert opener.backends[0].forwards == 2
    assert [r["call_kind"] for r in calls(metrics(tmp_path))] == ["loglik", "loglik"]
    assert len(lines(tmp_path / "runs/r1/outputs/calls.jsonl")) == 2


def test_the_wall_limit_itself_is_not_over(tmp_path):
    clock = SlowAdapterDouble.clock = ClockDouble()
    opener = OpenBackendDouble()
    with running(
        config=world_config(1), adapter=SlowAdapterDouble, monotonic_ns=clock, open_backend=opener
    ) as client:
        ready(client, tmp_path, {"wall_ms": 100})  # 투입 15 ms
        client.ask("i1")  # 과제 구간이 열린 지 20 ms
        clock.advance(65)  # 15 + 85 = 100. 상한과 같으므로 요청은 받는다
        # 도는 중에 120이 되어 그 연산의 행에서 넘긴다
        assert client.refused("ask", {**question("i2"), "mode": "gen"}) == BUDGET_EXCEEDED
        client.ok("shutdown")
    assert opener.backends[0].forwards == 2 and len(calls(metrics(tmp_path))) == 2


def test_a_request_that_comes_after_the_wall_limit_is_refused(tmp_path):
    clock = SlowAdapterDouble.clock = ClockDouble()
    opener = OpenBackendDouble()
    with running(
        config=world_config(1), adapter=SlowAdapterDouble, monotonic_ns=clock, open_backend=opener
    ) as client:
        ready(client, tmp_path, {"wall_ms": 100})
        client.ask("i1")
        clock.advance(66)
        # 받을 때는 마지막 답까지의 15 + 20이라 상한 안이다. 답하면서 15 + 20 + 66 + 20이 된다
        assert client.refused("ask", {**question("i2"), "mode": "gen"}) == BUDGET_EXCEEDED
        client.ok("shutdown")
    assert opener.backends[0].forwards == 2
    rows = metrics(tmp_path)
    assert len(calls(rows)) == 2
    # 준비 0, 투입 15, 과제는 넘긴 답까지 106: 장부만 보는 판정도 상한 100을 넘었다고 한다
    assert budget_values(rows)["wall_ms"] == 121
    assert [e["reason"] for e in events(tmp_path, "budget-exceeded")] == ["wall_ms"]


LIMIT_200 = {"wall_ms": 200}


def test_the_rest_after_the_last_answer_is_not_counted(tmp_path):
    """마지막 답 뒤에 쉰 시간은 장부에 없으므로 다시 여는 투입을 막지 않는다."""
    clock = SlowAdapterDouble.clock = ClockDouble()
    with running(
        config=world_config(1, 2), adapter=SlowAdapterDouble, monotonic_ns=clock
    ) as client:
        ready(client, tmp_path, LIMIT_200)  # 투입 15
        client.ask("i1")  # 과제 20
        clock.advance(5000)
        client.feed(2, reopen=True)
        client.ok("end_feed")  # 투입 15
        client.ask("i1")  # 과제 20
        clock.advance(5000)
        client.ok("shutdown")
    rows = check_metrics(metrics(tmp_path), complete=True)
    assert [r["wall_ms"] for r in rows if r["row_type"] == "segment"] == [0, 15, 20, 15, 20]
    assert not check_budget(rows, Budget.from_mapping(LIMIT_200)).exceeded
    assert events(tmp_path, "budget-exceeded") == [] and done(tmp_path)["status"] == "OK"


class RecordingAdapterDouble(doubles.AdapterDouble):
    """받은 조각의 이름을 적는다."""

    fed: list

    def feed_piece(self, record):
        self.fed.append(record.piece_id)
        return super().feed_piece(record)


@pytest.mark.parametrize("rest, accepted", [(200, True), (201, False), (5000, False)])
def test_the_rest_inside_an_open_feed_is_counted(tmp_path, rest, accepted):
    """투입 구간은 지금 닫아도 지금까지가 장부에 남는다. 꼭 상한이면 받고 1 ms 넘으면 거부한다."""
    clock, fed = ClockDouble(), []
    RecordingAdapterDouble.fed = fed
    with running(
        config=world_config(2), adapter=RecordingAdapterDouble, monotonic_ns=clock
    ) as client:
        client.ok("session_start", start_payload(tmp_path, budget=LIMIT_200))
        clock.advance(20)  # 투입 앞의 기다림은 세지 않는다
        client.feed(1)
        clock.advance(rest)
        response = client.send("experience_add", {"pieces": [piece(2)]})
        assert (None if accepted else BUDGET_EXCEEDED) == (
            response.error and response.error.code
        )
        client.ok("shutdown")
    assert fed == (["p1", "p2"] if accepted else ["p1"])  # 거부는 군을 부르기 앞이다


@pytest.mark.parametrize(
    "budget, adapter, item",
    [
        ({"tokens_in": 1}, doubles.AdapterDouble, "tokens_in"),
        ({"tool_calls": 0}, doubles.ToolAdapterDouble, "tool_calls"),
    ],
)
def test_the_other_items_stop_too(tmp_path, budget, adapter, item):
    with running(config=world_config(1), adapter=adapter) as client:
        ready(client, tmp_path, budget)
        assert client.refused("ask", {**question("i1"), "mode": "gen"}) == BUDGET_EXCEEDED
        client.ok("shutdown")
    assert [e["reason"] for e in events(tmp_path, "budget-exceeded")] == [item]
    assert len(calls(metrics(tmp_path))) == 1


@pytest.mark.parametrize(
    "limit, unwritten, code",
    [(1, True, BUDGET_EXCEEDED), (1, False, BUDGET_EXCEEDED), (None, True, INTERNAL)],
)
def test_a_tool_call_fails_in_the_order_of_a_model_operation(tmp_path, limit, unwritten, code):
    """둘째 도구 호출이 상한을 넘기거나, 그 원시 줄 하나를 쓰지 못한다. 겹치면 예산의 것을 올린다."""
    path = tmp_path / "runs/r1/outputs/calls.jsonl"
    with running(config=world_config(1), adapter=doubles.ToolAdapterDouble) as client:
        ready(client, tmp_path, {"tool_calls": limit})
        client.ask("i1")
        path.chmod(0o444 if unwritten else 0o644)
        assert client.refused("ask", {**question("i2"), "mode": "gen"}) == code
        path.chmod(0o644)
        client.ok("shutdown")

    def places(records):
        return [(r["call_index"], r["call_kind"], r["item_or_piece_id"]) for r in records]

    # 행은 늘 남는다. 그 뒤의 생성은 하지 않았다
    whole = [(1, "tool", "i1"), (2, "generate", "i1"), (3, "tool", "i2")]
    assert places(calls(metrics(tmp_path))) == whole
    assert places(lines(path)) == (whole[:2] if unwritten else whole)
    exceeded = [event["reason"] for event in events(tmp_path, "budget-exceeded")]
    assert exceeded == (["tool_calls"] if limit else [])
    end = done(tmp_path)
    if unwritten:
        assert end["status"] == "INVALID"
        assert "a line of outputs/calls.jsonl could not be written" in end["reason"].split("; ")
        # 쓰지 못한 줄은 파일의 내용을 보는 대조에 들지 않는다
        assert "is not the one this run wrote" not in end["reason"]
    else:
        assert (end["status"], end["reason"]) == ("OK", None)


def test_the_state_size_stops_the_next_piece(tmp_path):
    with running(config=world_config(3)) as client:
        client.ok("session_start", start_payload(tmp_path, budget={"state_bytes": 8}))
        pieces = {"pieces": [piece(1), piece(2), piece(3)]}
        assert client.refused("experience_add", pieces) == BUDGET_EXCEEDED
        assert client.ok("status")["session"]["pieces"] == 2
    rows = metrics(tmp_path)
    assert [r["state_bytes"] for r in rows if r["row_type"] == "state"] == [0, 8, 16]


def test_without_limits_nothing_stops(tmp_path):
    with running(config=world_config(1)) as client:
        ready(client, tmp_path, {})
        for number in range(5):
            client.ask(f"i{number}", "twice")
        client.ok("shutdown")
    assert len(calls(metrics(tmp_path))) == 10 and events(tmp_path, "budget-exceeded") == []


def test_an_adapter_that_swallows_the_stop_still_gives_no_answer(tmp_path):
    with running(config=world_config(1), adapter=doubles.StubbornAdapterDouble) as client:
        ready(client, tmp_path, {"calls": 0})
        assert client.refused("ask", {**question("i1"), "mode": "gen"}) == BUDGET_EXCEEDED
        client.ok("shutdown")
    assert lines(tmp_path / "runs/r1/outputs/predictions.jsonl") == []


# --- 투입 끝의 크기 --------------------------------------------------------------------------------

STATE_20 = {"state_bytes": 20}  # 조각 하나가 8 bytes다


def sizes_of(rows):
    """투입 구간의 state 행의 (칸을 연 차례, 순번, 크기)."""
    return [(r["segment_seq"], r["input_index"], r["state_bytes"])
            for r in rows if r["row_type"] == "state" and r["segment"] == "feed"]  # fmt: skip


def over(rows, limits, **how):
    """장부만 보는 판정에서 넘긴 (항목, 값)."""
    found = check_budget(rows, Budget.from_mapping(limits), **how).exceeded
    return [(excess.item, excess.value) for excess in found]


def test_a_state_that_goes_over_at_the_end_of_the_feed_is_in_the_ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(doubles.SummingAdapterDouble, "sizes", [10])
    with running(config=world_config(2), adapter=doubles.SummingAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path, budget=STATE_20))
        client.feed(1, 2)  # 16
        assert client.refused("end_feed") == BUDGET_EXCEEDED  # 26
        assert client.refused("ask", {**question("i1"), "mode": "gen"}) == BUDGET_EXCEEDED
        client.ok("shutdown")
    rows = check_metrics(metrics(tmp_path))
    assert segments(rows) == [("prep", None, 0), ("feed", "in", 2)]
    assert sizes_of(rows) == [(2, 1, 8), (2, 2, 16), (2, None, 26)]
    last = [r for r in rows if r["row_type"] == "state"][-1]
    assert (last["root_id"], last["piece_id"]) == (None, None)
    assert budget_values(rows, complete=False)["state_bytes"] == 26
    assert over(rows, STATE_20, complete=False) == [("state_bytes", 26)]
    assert [e["reason"] for e in events(tmp_path, "budget-exceeded")] == ["state_bytes"]
    end = done(tmp_path)
    assert end["status"] == "INVALID"
    assert end["reason"].startswith("over the budget of state_bytes; ")


def test_the_same_run_without_a_limit_goes_to_the_end(tmp_path, monkeypatch):
    monkeypatch.setattr(doubles.SummingAdapterDouble, "sizes", [10])
    with running(config=world_config(2), adapter=doubles.SummingAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        assert client.ok("end_feed")["state_size"]["state_bytes"] == 26
        client.ask("i1")
        client.ok("shutdown")
    totals = json.loads((tmp_path / "runs/r1/totals.json").read_bytes())
    assert (totals["state_bytes_end"], totals["state_bytes_max"]) == (26, 26)
    assert done(tmp_path)["status"] == "OK"


@pytest.mark.parametrize("given_again", [False, True])
def test_a_feed_reopened_after_the_task_goes_over_at_its_end(tmp_path, monkeypatch, given_again):
    """세계 없는 세션이 과제를 마친 칸에 조각을 더 넣거나, 철회한 조각을 다시 넣는다."""
    monkeypatch.setattr(doubles.SummingAdapterDouble, "sizes", [4, 10])
    payload = start_payload(tmp_path, budget=STATE_20, seeds={"world_seed": None})
    with running(adapter=doubles.SummingAdapterDouble) as client:
        client.ok("session_start", payload)
        client.feed(*((1, 2) if given_again else (1,)))
        client.ok("end_feed")  # 8 + 4 또는 16 + 4: 상한과 같아도 넘긴 것이 아니다
        client.ask("i1")
        if given_again:
            root = root_id("p2", "Piece 2.")
            client.ok("source_retract", {"root_id": root, "reopen": True})  # 8
        client.feed(2, reopen=True)  # 16 또는 8 + 4 + 8 = 20
        assert client.refused("end_feed") == BUDGET_EXCEEDED
        client.ok("shutdown")
    rows = check_metrics(metrics(tmp_path), complete=True)
    assert [name for name, _, _ in segments(rows)] == ["prep", "feed", "task", "feed"]
    most = 26 if given_again else 30
    assert sizes_of(rows)[-1] == (4, None, most)
    assert over(rows, STATE_20) == [("state_bytes", most)]
    assert done(tmp_path)["status"] == "OK"  # 장부는 온전하다. 넘긴 것은 채점이 장부에서 본다


def test_an_empty_feed_has_its_size_too(tmp_path):
    with running(config=world_config(1, 1)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("end_feed", {"reopen": True})
        client.ask("i1")
        client.ok("shutdown")
    rows = check_metrics(metrics(tmp_path), complete=True)
    assert sizes_of(rows) == [(2, 1, 8), (2, None, 8), (4, None, 8)]
    assert done(tmp_path)["status"] == "OK"


# --- 넣은 것 없이 받은 투입 끝 ------------------------------------------------------------------------


@pytest.fixture
def growth(monkeypatch):
    """`SummingAdapterDouble`이 다음 end_feed에서 더할 글의 bytes. 비면 더하지 않는다."""
    sizes: list[int] = []
    monkeypatch.setattr(doubles.SummingAdapterDouble, "sizes", sizes)
    return sizes


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
@pytest.mark.parametrize("budget", [None, STATE_20])
def test_the_end_of_an_empty_tier_keeps_the_state(tmp_path, growth, budget, on_shutdown):
    """누적 조각 수가 (1, 1)이고 둘째 칸의 end_feed에서만 state가 는다."""
    with running(
        config=world_config(1, 1, on_shutdown=on_shutdown), adapter=doubles.SummingAdapterDouble
    ) as client:
        client.ok("session_start", start_payload(tmp_path, budget=budget))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        growth.append(19)
        # 크기 상한을 함께 넘겨도 state가 바뀐 것이 먼저다
        assert client.refused("end_feed", {"reopen": True}) == INTERNAL
        assert client.refused("ask", {**question("i1"), "mode": "gen"}) == INTERNAL
        client.ok("shutdown")
    rows = check_metrics(metrics(tmp_path))
    assert segments(rows)[-1] == ("feed", "near", 0)
    assert sizes_of(rows) == [(2, 1, 8), (2, None, 8), (4, None, 27)]
    closed = [e for e in events(tmp_path, "segment-close") if e["segment"] == "feed"]
    assert [(e["tier"], e["state_bytes"]) for e in closed] == [("in", 8), ("near", 27)]
    exceeded = [e["reason"] for e in events(tmp_path, "budget-exceeded")]
    assert exceeded == (["state_bytes"] if budget else [])
    assert events(tmp_path, "suspend") == []
    end = done(tmp_path)
    assert end["status"] == "INVALID"
    first = "over the budget of state_bytes; " if budget else ""
    assert end["reason"].startswith(f"{first}end_feed changed a state that was fed to the end; ")


def test_a_tier_with_a_new_piece_may_change_the_state_at_its_end(tmp_path, growth):
    with running(config=world_config(1, 2), adapter=doubles.SummingAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.feed(2, reopen=True)
        growth.append(5)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert sizes_of(metrics(tmp_path)) == [(2, 1, 8), (2, None, 8), (4, 1, 16), (4, None, 21)]
    assert done(tmp_path)["status"] == "OK"


def test_a_feed_reopened_by_a_retraction_may_change_the_state_at_its_end(tmp_path, growth):
    with running(config=world_config(2), adapter=doubles.SummingAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("source_retract", {"root_id": root_id("p2", "Piece 2."), "reopen": True})
        growth.append(5)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert sizes_of(metrics(tmp_path))[-2:] == [(4, None, 8), (4, None, 13)]
    assert done(tmp_path)["status"] == "OK"


# --- 열린 투입으로 닫은 run --------------------------------------------------------------------------


def test_a_run_closed_with_its_feed_open_is_invalid(tmp_path):
    with running(config=world_config(2)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("source_retract", {"root_id": root_id("p2", "Piece 2."), "reopen": True})
        client.ok("shutdown")
    check_metrics(metrics(tmp_path), complete=True)  # 장부만 보면 온전하다
    end = done(tmp_path)
    assert (end["status"], end["reason"]) == ("INVALID", "the feed was not ended")


def test_a_session_without_a_world_may_be_closed_with_its_feed_open(tmp_path):
    with running() as client:
        client.ok("session_start", start_payload(tmp_path, seeds={"world_seed": None}))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.feed(2, reopen=True)
        client.ok("shutdown")
    assert segments(metrics(tmp_path))[-1] == ("feed", "in", 1)
    assert (done(tmp_path)["status"], done(tmp_path)["reason"]) == ("OK", None)


# --- 모델 연산을 받는 때 ----------------------------------------------------------------------------

# 군이 모델이나 계량기를 쓰는 다섯 가지
USES = {
    "generate": lambda self: self.backend.generate("Look back.", max_new_tokens=4),
    "loglik": lambda self: self.backend.loglik("Look back.", ["yes", "no"]),
    "tool_call": lambda self: self.meter.tool_call(
        "search", argument_bytes=4, result_bytes=9, wall_ms=1.0
    ),
    "write_step": lambda self: self.meter.write_step("train"),
    "store_move": lambda self: self.meter.store_move(
        source="resident", target="lowered", moved_bytes=4, wall_ms=1.0
    ),
}
Reaching = doubles.ReachingAdapterDouble


@pytest.fixture
def reach(monkeypatch):
    """`ReachingAdapterDouble`이 어디서 무엇을 부를지 정한다."""

    def set_to(where, use, *, quiet=False):
        for name, value in (("where", where), ("reach", use), ("quiet", quiet)):
            monkeypatch.setattr(Reaching, name, value)

    return set_to


def traces_of(root, opener):
    """거부된 연산이 바꾸면 안 되는 것: 실제 forward 수, 장부의 행, 원시 줄, 사용량."""
    rows = metrics(root)
    raw = (root / "runs/r1/outputs/calls.jsonl").read_bytes()
    return opener.backends[0].forwards, rows, raw, budget_values(rows, complete=False)


@pytest.mark.parametrize("use", USES)
@pytest.mark.parametrize("where", ["save", "diff"])
def test_a_group_does_not_work_while_it_is_saved_or_compared(tmp_path, reach, where, use):
    reach(where, USES[use])
    opener = OpenBackendDouble()
    with running(config=world_config(2), adapter=Reaching, open_backend=opener) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        for step in ("feed open", "feed closed", "task open", "asked again"):
            before = traces_of(tmp_path, opener)
            digest = client.digest()
            assert client.refused(where) == BAD_REQUEST, step
            assert traces_of(tmp_path, opener) == before, step
            assert client.digest() == digest
            assert list((tmp_path / "state/r1").glob("snapshots/*")) == []
            assert list((tmp_path / "state/r1").glob("versions/*")) == []
            if step == "feed open":
                client.feed(2)
                client.ok("end_feed")
            else:  # 그 요청만 실패했다. 다음 질문이 답을 받는다
                assert client.ask("i1")["raw_text"] == doubles.REPLY
        reach(None, None)
        client.ok(where)
        client.ok("shutdown")
    assert done(tmp_path)["status"] == "OK"
    assert len(calls(metrics(tmp_path))) == opener.backends[0].forwards == 3


class FailingAskAdapterDouble(Reaching):
    """질문마다 모델을 부른 뒤 실패한다."""

    def ask(self, asked, mode):
        self.backend.generate("What happened?", max_new_tokens=4)
        raise ValueError(asked.item_id)


def test_the_window_closes_when_a_question_fails(tmp_path, reach):
    reach("save", USES["generate"])
    opener = OpenBackendDouble()
    with running(
        config=world_config(1), adapter=FailingAskAdapterDouble, open_backend=opener
    ) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        assert client.refused("ask", {**question("i1"), "mode": "gen"}) == INTERNAL
        before = traces_of(tmp_path, opener)
        assert before[0] == 1
        assert client.refused("save") == BAD_REQUEST
        assert traces_of(tmp_path, opener) == before


class WeightsAtOpeningAdapterDouble(doubles.AdapterDouble):
    """여는 중에 기반 가중치를 바꾼다."""

    def open_session(self, spec, backend, meter):
        super().open_session(spec, backend, meter)
        backend.weights = "1" * 64


def test_the_weights_are_read_before_the_group_opens(tmp_path):
    with running(config=world_config(1), adapter=WeightsAtOpeningAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    first, last = events(tmp_path)[0], events(tmp_path)[-1]
    assert (first["weights_sha256"], last["weights_sha256"]) == (doubles.HASH, "1" * 64)
    end = done(tmp_path)
    assert (end["status"], end["reason"]) == (
        "INVALID", "the base weights changed during the session"
    )  # fmt: skip


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
def test_weights_that_cannot_be_read_at_the_end_make_the_run_invalid(tmp_path, on_shutdown):
    def unreadable():
        raise OSError("the device is gone")

    opener = OpenBackendDouble()
    config = world_config(1, on_shutdown=on_shutdown)
    with running(config=config, open_backend=opener) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        opener.backends[0].weights_sha256 = unreadable
        client.ok("shutdown")
    end = done(tmp_path)
    assert (end["status"], end["reason"]) == (
        "INVALID", "the base weights could not be read (OSError)"
    )  # fmt: skip
    assert events(tmp_path)[-1]["event"] == "end"
    assert "weights_sha256" not in events(tmp_path)[-1]


@pytest.mark.parametrize("use", ["generate", "tool_call"])
def test_a_restore_that_uses_the_model_is_refused(tmp_path, reach, use):
    """한 프로세스 안의 투입 구간. 실패한 복원과 같은 처리다."""
    opener = OpenBackendDouble()
    with running(config=world_config(2), adapter=Reaching, open_backend=opener) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("save", {"snapshot": "s1"})
        client.feed(2)
        before, digest = traces_of(tmp_path, opener), client.digest()
        reach("restore", USES[use])
        assert client.refused("restore", {"snapshot": "s1"}) == BAD_REQUEST
        assert traces_of(tmp_path, opener) == before and client.digest() == digest
        assert client.refused("end_feed") == BAD_REQUEST  # status와 shutdown만 받는다
        assert client.ok("status")["session"]["pieces"] == 2
        client.ok("shutdown")
    end = done(tmp_path)
    assert end["status"] == "INVALID" and "restore failed" in end["reason"]
    assert events(tmp_path, "restore") == []


@pytest.mark.parametrize("use", ["generate", "loglik", "tool_call", "store_move"])
@pytest.mark.parametrize("quiet", [False, True])
@pytest.mark.parametrize("where", ["open_session", "capabilities", "arm_manifest", "state_digest"])
def test_a_group_does_not_work_while_it_opens(tmp_path, reach, where, quiet, use):
    reach(where, USES[use], quiet=quiet)
    opener = OpenBackendDouble()
    with running(config=world_config(1), adapter=Reaching, open_backend=opener) as client:
        assert client.refused("session_start", start_payload(tmp_path)) == INTERNAL
        assert client.ok("status")["state"] == "before_session"
    assert not (tmp_path / "runs").exists() and not (tmp_path / "state/r1").exists()
    assert opener.backends[0].forwards == 0


@pytest.mark.parametrize("where", ["open_session", "capabilities", "arm_manifest", "state_digest"])
def test_a_write_step_while_the_group_opens_is_refused_by_itself(tmp_path, reach, where):
    """봉인하기 전의 행은 어차피 쓸 수 없어 바깥의 결과만으로는 `write_step`이 거부했는지 모른다. 그래서
    군이 받은 오류의 코드를 본다."""
    codes = []

    def step(self):
        try:
            self.meter.write_step("train")
        except ContractError as error:
            codes.append(error.code)
            raise

    reach(where, step)
    with running(config=world_config(1), adapter=Reaching) as client:
        assert client.refused("session_start", start_payload(tmp_path)) == INTERNAL
        assert client.ok("status")["state"] == "before_session"
    assert codes == [BAD_REQUEST]
    assert not (tmp_path / "runs").exists() and not (tmp_path / "state/r1").exists()


def test_a_group_that_hides_the_refusal_behind_another_error_is_found(tmp_path, reach):
    def hide(self):
        try:
            USES["generate"](self)
        except ContractError:
            raise ContractError(REVISION_MISMATCH, "the group does not know why") from None

    reach("open_session", hide)
    with running(config=world_config(1), adapter=Reaching) as client:
        error = client.send("session_start", start_payload(tmp_path)).error
    assert error.code == INTERNAL and "while it was opening" in error.message


def test_a_group_that_fails_to_open_by_itself_keeps_its_code(tmp_path, reach):
    def fail(self):
        raise ContractError(BAD_REQUEST, "this arm needs another budget")

    reach("open_session", fail)
    with running(config=world_config(1), adapter=Reaching) as client:
        error = client.send("session_start", start_payload(tmp_path)).error
    assert (error.code, error.message) == (BAD_REQUEST, "this arm needs another budget")
    assert not (tmp_path / "runs").exists()


class BusyAdapterDouble(doubles.AdapterDouble):
    """받아 주는 다섯 자리에서 모두 모델과 계량기를 쓴다. 자리마다 call 행 둘(생성, 도구)이다."""

    def _work(self):
        for use in ("generate", "tool_call", "write_step", "store_move"):
            USES[use](self)

    def feed_piece(self, record):
        self._work()
        return super().feed_piece(record)

    def end_feed(self):
        self._work()
        return super().end_feed()

    def retract_source(self, root, remaining):
        self._work()
        return super().retract_source(root, remaining)

    def replace_source(self, root, replacement, remaining):
        self._work()
        self.pieces = list(remaining)
        return self._change()

    def ask(self, asked, mode):
        self._work()
        return super().ask(asked, mode)


def test_the_five_methods_may_use_the_model_and_the_meter(tmp_path):
    with running(config=world_config(2), adapter=BusyAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1, 2)
        client.ok("source_replace", {"root_id": root_id("p1", "Piece 1."), "text": "Other."})
        client.ok("source_retract", {"root_id": root_id("p2", "Piece 2.")})
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    rows = check_metrics(metrics(tmp_path), complete=True)
    worked = [("generate", "tool")] * 5  # 조각 둘, 교체, 철회, 투입의 끝
    assert [(r["segment"], r["call_kind"]) for r in calls(rows)] == [
        *[("feed", kind) for pair in worked for kind in pair],
        ("task", "generate"), ("task", "tool"), ("task", "generate"),
    ]  # fmt: skip
    kinds = [r["row_type"] for r in rows]
    assert (kinds.count("write"), kinds.count("store")) == (6, 6)
    assert [r["item_or_piece_id"] for r in calls(rows)] == [
        "p1", "p1", "p2", "p2", *[None] * 6, "i1", "i1", "i1"
    ]  # fmt: skip
    assert done(tmp_path)["status"] == "OK"


# --- diff ----------------------------------------------------------------------------------------


def test_diff_gives_the_list_of_the_group_and_changes_nothing(tmp_path):
    with running(config=world_config(1), adapter=doubles.DiffAdapterDouble) as client:
        assert client.refused("diff") == UNSUPPORTED_OP  # 세션 전에는 켜 둔 능력이 없다
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        for state in ("feed_open", "feed_closed"):
            rows, digest = metrics(tmp_path), client.digest()
            assert client.ok("diff") == {"changes": {"added": ["Piece 1."]}}
            assert metrics(tmp_path) == rows and client.digest() == digest
            assert client.ok("status")["state"] == state
            if state == "feed_open":
                client.ok("end_feed")
        client.ask("i1")
        client.ok("diff")
        client.ask("i2")
        client.ok("shutdown")
    assert done(tmp_path)["status"] == "OK"


def test_diff_needs_the_capability(tmp_path):
    with running(config=world_config(1)) as client:
        client.ok("session_start", start_payload(tmp_path))
        assert client.refused("diff") == UNSUPPORTED_OP
        client.feed(1)
        client.ok("end_feed")
        assert client.refused("diff") == UNSUPPORTED_OP
        client.ask("i1")


@pytest.mark.parametrize("closed", [False, True])
def test_a_diff_that_changes_the_state_ends_the_session(tmp_path, closed):
    with running(config=world_config(1), adapter=doubles.DiffAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("experience_add", {"pieces": [piece(1, "mutate")]})
        if closed:
            client.ok("end_feed")
            client.ask("i1")
        assert client.refused("diff") == STATE_MUTATED
        for op, payload in (("diff", {}), ("ask", {**question("i1"), "mode": "gen"}), ("save", {})):
            assert client.refused(op, payload) == STATE_MUTATED
        client.ok("status")
        client.ok("shutdown")
    (event,) = events(tmp_path, "state-mutated")
    assert event["state_digest"] == events(tmp_path, "segment-close")[-1]["state_digest"]
    end = done(tmp_path)
    assert end["status"] == "INVALID" and "diff failed with STATE_MUTATED" in end["reason"]


def test_a_diff_that_fails_ends_only_that_request(tmp_path, reach):
    def fail(self):
        raise RuntimeError("the adapter broke")

    reach("diff", fail)
    with running(config=world_config(1), adapter=Reaching) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        assert client.refused("diff") == INTERNAL
        client.ask("i1")
        client.ok("shutdown")
    assert done(tmp_path)["status"] == "OK"


# --- 능력 목록 ---------------------------------------------------------------------------------------


class AbleAdapterDouble(doubles.DiffAdapterDouble):
    """다섯 능력을 모두 표시한다. 그 op들이 불리면 state가 바뀐다."""

    def capabilities(self):
        return Capabilities(fork_probe=True, sleep=True, store=True, diff=True, reopen_feed=True)

    def _change_and_break(self, *args):
        self.pieces.append(GeneratedText("a note"))
        raise RuntimeError("the adapter broke")

    fork_probe = sleep = _change_and_break


def test_the_capabilities_are_what_this_runtime_takes(tmp_path):
    ops = [
        ("fork_probe", batch("i1", mode="gen")),
        ("sleep", {}),
        ("store", {"action": "ls"}),
    ]
    with running(config=world_config(1, 2), adapter=AbleAdapterDouble) as client:
        started = client.ok("session_start", start_payload(tmp_path))
        assert started["capabilities"] == ["diff", "reopen_feed"]
        assert client.ok("status")["session"]["capabilities"] == ["diff", "reopen_feed"]
        client.feed(1)
        for state in ("feed_open", "feed_closed"):
            before = client.ok("status")
            assert before["state"] == state
            rows = metrics(tmp_path)
            for op, payload in ops:
                assert client.refused(op, payload) == UNSUPPORTED_OP, (state, op)
            assert client.ok("status") == before and metrics(tmp_path) == rows
            if state == "feed_open":
                client.ok("end_feed")
        assert client.ok("diff") == {"changes": {"added": ["Piece 1."]}}
        client.ask("i1")
        client.feed(2, reopen=True)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert done(tmp_path)["status"] == "OK"
    # 능력은 arm의 설정이 아니다
    with running(config=world_config(1, 2)) as client:
        other = client.ok("session_start", start_payload(tmp_path / "other"))
    assert other["capabilities"] == ["reopen_feed"]
    assert other["arm_manifest_sha256"] == started["arm_manifest_sha256"]
    sealed = [json.loads((root / "runs/r1/manifest.json").read_bytes())
              for root in (tmp_path, tmp_path / "other")]  # fmt: skip
    # arm manifest의 hash와 거기서 온 생성 설정이 여기에 있다
    assert sealed[0]["execution"] == sealed[1]["execution"]
    assert sealed[0]["execution"]["arm_manifest_sha256"] == started["arm_manifest_sha256"]


# --- 묻는 차례 --------------------------------------------------------------------------------------

OPTIONS = ["glowed", "froze", "sank", "rang", HOLD_ANSWER]


def batch(*item_ids, mode):
    extra = {} if mode == "gen" else {"options": OPTIONS}
    return {"questions": [{**question(item_id), **extra} for item_id in item_ids], "mode": mode}


def asked_order(rows):
    """call 행의 (문항, ask_index). 같은 물음의 이어진 행은 하나로 줄인다."""
    found = [(r["item_or_piece_id"], r["ask_index"]) for r in calls(rows)]
    return [pair for place, pair in enumerate(found) if pair != (found[place - 1] if place else 0)]


@pytest.mark.parametrize("mode", ["choice-pmi", "gen"])
def test_the_order_of_asking_is_the_same_over_one_and_two_processes(tmp_path, mode):
    one, two = tmp_path / "one", tmp_path / "two"
    for root in (one, two):
        on_shutdown = "suspend" if root is two else "close"
        with running(config=world_config(1, on_shutdown=on_shutdown)) as c:
            c.ok("session_start", start_payload(root))
            c.feed(1)
            c.ok("end_feed")
            c.ok("task_batch", batch("one", "two", mode=mode))
            if root is one:
                c.ok("task_batch", batch("one", mode=mode))
                c.ok("task_batch", batch("two", "three", mode=mode))
            c.ok("shutdown")
    with running(config=world_config(1)) as client:
        client.ok("session_start", start_payload(two))
        client.ok("restore")
        client.ok("end_feed")
        client.ok("task_batch", batch("one", mode=mode))
        client.ok("task_batch", batch("two", "three", mode=mode))
        client.ok("shutdown")
    whole, split = metrics(one), metrics(two)
    expected = [("one", 1), ("two", 1), ("one", 2), ("two", 2), ("three", 1)]
    assert asked_order(whole) == asked_order(split) == expected
    each = 5 if mode == "choice-pmi" else 1
    for root, rows in ((one, whole), (two, split)):
        assert five_values(rows)["task"]["answer_requests"] == 5
        assert len(calls(rows)) == 5 * each
        again = [(line["item_id"], line["ask_index"])
                 for line in lines(root / "runs/r1/outputs/reasks.jsonl")]  # fmt: skip
        assert again == [("one", 2), ("two", 2)]
        assert done(root)["status"] == "OK"


class ToolSummaryAdapterDouble(doubles.ToolAdapterDouble):
    """투입의 끝에 모델을 부르고, 질문마다 도구와 모델을 부른다."""

    def end_feed(self):
        self.backend.generate("Summarize the pieces.", max_new_tokens=40)
        return super().end_feed()


def test_every_call_of_a_task_says_how_often_the_item_was_asked(tmp_path):
    with running(config=world_config(1, 2), adapter=ToolSummaryAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1", "twice")  # 형식 실패 뒤의 재호출까지 셋
        client.ask("i1")
        client.feed(2, reopen=True)
        client.ok("end_feed")
        client.ask("i1")  # 다음 칸에서는 처음 묻는 것이다
        client.ok("shutdown")
    found = [(r["segment"], r["call_kind"], r.get("ask_index")) for r in calls(metrics(tmp_path))]
    assert found == [
        ("feed", "generate", None),
        ("task", "tool", 1), ("task", "generate", 1), ("task", "generate", 1),
        ("task", "tool", 2), ("task", "generate", 2),
        ("feed", "generate", None),
        ("task", "tool", 1), ("task", "generate", 1),
    ]  # fmt: skip
    assert all("ask_index" not in r for r in calls(metrics(tmp_path)) if r["segment"] == "feed")
    assert done(tmp_path)["status"] == "OK"


def test_a_batch_is_answered_in_the_mode_of_the_request(tmp_path):
    with running(config=world_config(1)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        answers = client.ok("task_batch", batch("one", "two", mode="choice-pmi"))["answers"]
        client.ok("shutdown")
    assert [answer["item_id"] for answer in answers] == ["one", "two"]
    for answer in answers:
        assert [s["option_index"] for s in answer["logprobs_by_option"]] == [0, 1, 2, 3, 4]
    found = [(r["call_kind"], r["item_or_piece_id"]) for r in calls(metrics(tmp_path))]
    assert found == [("loglik", "one")] * 5 + [("loglik", "two")] * 5


# --- 실행 설정 --------------------------------------------------------------------------------------

WORLD = {
    "generator_version": "g1", "world_sha256": doubles.HASH, "split_id": "dev",
    "seal_manifest_sha256": None, "reference_tokenizer_sha256": doubles.HASH,
}  # fmt: skip
TWO = [{"tier": "in", "pieces": 2}, {"tier": "near", "pieces": 2}]


def test_the_config_is_read_from_a_file(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"world": WORLD, "rendering": "obs", "tiers": TWO,
                                "model_dir": "somewhere", "on_shutdown": "close"}))  # fmt: skip
    config = read_config(path)
    assert config.tiers == (Tier("in", 2), Tier("near", 2))
    assert (config.rendering, config.model_dir) == ("obs", "somewhere")
    path.write_text("{}")
    assert read_config(path) == RunConfig()
    assert RunConfig().tiers == (Tier("in", None),)


@pytest.mark.parametrize(
    "record",
    [
        {"oracle_dir": "x"},
        {"on_shutdown": "pause"},
        {"world": WORLD},  # 렌더링과 칸이 없다
        {"rendering": "doc"},
        {"tiers": TWO},
        {"world": {**WORLD, "oracle": "x"}, "rendering": "doc", "tiers": TWO},
        {"world": {**WORLD, "split_id": "sealed"}, "rendering": "doc", "tiers": TWO},
        {"world": WORLD, "rendering": "doc", "tiers": []},
        {"world": WORLD, "rendering": "doc", "tiers": TWO[::-1]},
        {"world": WORLD, "rendering": "doc", "tiers": [TWO[0], TWO[0]]},
        {"world": WORLD, "rendering": "doc", "tiers": [TWO[0], {"tier": "near", "pieces": 1}]},
    ],
)
def test_a_config_outside_the_rules_is_refused(record):
    with pytest.raises(ContractError, match=BAD_REQUEST):
        RunConfig.from_record(record)

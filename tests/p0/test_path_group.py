"""실제로 쓰는 시험의 군(PathGroup)을 진짜 torch backend로 돈다. 모델은 **무작위 초기화 소형 모델**이다.

보이는 것은 쓰기, Sleep, store의 이동이 세션과 장부를 지난다는 것뿐이다. 실제 가중치와 다른 장치는
NOT RUN이고 답에는 뜻이 없다.
"""

from __future__ import annotations

import hashlib

import pytest

from fcl.contracts.canon import root_id
from fcl.contracts.vocab import HOLD_ANSWER
from fcl.runtime.config import RunConfig
from tests.p0 import path_group, tiny_model
from tests.p0.path_group import PathGroup
from tests.p0.runtime_doubles import (
    calls,
    done,
    events,
    metrics,
    piece,
    running,
    start_payload,
)

BASE = f"local:fcl-tests/tiny@{'0' * 40}"
P1, P2 = (root_id(f"p{n}", f"Piece {n}.") for n in (1, 2))


@pytest.fixture(scope="module")
def model_dir(tmp_path_factory):
    root = tmp_path_factory.mktemp("path-group")
    tiny_model.build_tiny_tokenizer(tiny_model.default_corpus()[:400], root / "tokenizer", 700)
    return tiny_model.build_tiny_model(root / "tokenizer", root / "model", 0)


@pytest.fixture
def opened(model_dir, monkeypatch):
    """그 폴더에 run 하나를 여는 함수. 연 군은 `opened.groups`에 차례로 남는다."""
    groups = []
    open_session = PathGroup.open_session

    def remember(self, *args):
        groups.append(self)
        open_session(self, *args)

    monkeypatch.setattr(PathGroup, "open_session", remember)

    def run(on_shutdown="close"):
        config = RunConfig(str(model_dir), on_shutdown)
        return running(config=config, open_backend=None, adapter=PathGroup)

    run.groups = groups
    return run


def start(client, root, init_seed=3, **changes):
    seeds = {"world_seed": None, "init_seed": init_seed}
    payload = start_payload(root, base=BASE, seeds=seeds, **changes)
    return client.ok("session_start", payload)


def fed(opened, root, order=(1, 2), init_seed=3):
    """조각들과 Sleep 하나 뒤의 digest."""
    with opened() as client:
        start(client, root, init_seed)
        client.feed(*order)
        return client.ok("sleep")["state_digest"]


def test_the_path_group_really_writes(tmp_path, opened):
    with opened("suspend") as client:
        start(client, tmp_path)
        group = opened.groups[-1]
        weights = [path_group._bytes(group._b)]
        for number in (1, 2):
            client.feed(number)
            weights.append(path_group._bytes(group._b))
        assert len(set(weights)) == 3  # 조각마다 B가 앞과 다르다
        kept = path_group._bytes(group._items[P1])
        assert kept == weights[1]
        slept = client.ok("sleep")["state_digest"]
        assert path_group._bytes(group._b) not in weights
        client.ok("store", {"action": "offload", "item_id": P1})
        assert group._items[P1] == kept
        client.ok("store", {"action": "load", "item_id": P1})
        assert path_group._bytes(group._items[P1]) == kept
        client.ok("store", {"action": "offload", "item_id": P2})
        client.ok("end_feed")
        answer = client.ask("i1")
        client.ok("shutdown")
    with opened() as client:
        start(client, tmp_path)
        assert client.ok("restore")["state_digest"] == slept
        shown = client.ok("store", {"action": "ls"})["items"]
        assert [(item["item_id"], item["layer"]) for item in shown] == [
            (P1, "resident"), (P2, "lowered")
        ]  # fmt: skip
        client.ok("end_feed")
        assert client.ask("i1") == answer
        client.ok("shutdown")
    assert done(tmp_path)["status"] == "OK"

    rows = metrics(tmp_path)
    assert [r["call_kind"] for r in calls(rows)] == [
        "train", "train", "sleep", "sleep", "generate", "generate"
    ]  # fmt: skip
    assert all(r["n_forward"] == r["n_backward"] == 1 for r in calls(rows)[:4])
    written = [(r["segment"], r["call_kind"], r["steps"])
               for r in rows if r["row_type"] == "write"]  # fmt: skip
    assert written == [("feed", "train", 1), ("feed", "train", 1), ("sleep", "sleep", 2)]
    moved = [(r["source"], r["target"], r["moved_bytes"])
             for r in rows if r["row_type"] == "store"]  # fmt: skip
    # B는 float32 32×2다
    assert moved == [("resident", "lowered", 256), ("lowered", "resident", 256),
                     ("resident", "lowered", 256)]  # fmt: skip
    hashes = {event["weights_sha256"] for event in events(tmp_path) if "weights_sha256" in event}
    assert len(hashes) == 1  # 기반 가중치는 그대로다

    assert fed(opened, tmp_path / "again") == slept
    assert fed(opened, tmp_path / "turned", order=(2, 1)) != slept
    assert fed(opened, tmp_path / "seeded", init_seed=4) != slept


def test_a_retraction_is_the_state_that_never_saw_the_piece(tmp_path, opened):
    with opened() as client:
        start(client, tmp_path)
        client.feed(1, 2)
        client.ok("sleep")
        after = client.ok("source_retract", {"root_id": P2})["state_digest"]
    with opened() as client:
        start(client, tmp_path / "never")
        client.feed(1)
        assert client.digest() == after


@pytest.mark.parametrize("mode", ["choice-gen", "choice-pmi"])
def test_the_answer_moves_with_the_delta_and_the_other_modes_answer(tmp_path, opened, mode):
    options = ["glowed", "froze", "sank", "rang", HOLD_ANSWER]
    asked = {"item_id": "i1", "question": "What happened?", "mode": mode, "options": options}
    answers = []
    with opened() as client:
        start(client, tmp_path)
        client.ok("end_feed")
        for number in (1, 2):
            answers.append(client.ok("ask", asked))
            client.ok("experience_add", {"pieces": [piece(number)], "reopen": True})
            client.ok("end_feed")
        client.ok("ask", asked)
        client.ok("shutdown")
    assert done(tmp_path)["status"] == "OK"
    if mode == "choice-pmi":
        assert answers[0]["logprobs_by_option"] != answers[1]["logprobs_by_option"]


def test_a_probe_asks_a_copy_of_the_delta(tmp_path, opened):
    """진짜 backend에서 복사본의 변화량이 답하고, 원래의 변화량은 그대로 있다."""
    options = ["glowed", "froze", "sank", "rang", HOLD_ANSWER]
    asked = {"item_id": "i1", "question": "What happened?", "options": options}
    probe = {"questions": [asked, {**asked, "item_id": "i2"}], "mode": "choice-pmi"}
    with opened() as client:
        start(client, tmp_path)
        empty = client.ok("fork_probe", probe)["answers"]
        client.feed(1)
        before = client.digest()
        fed_ = client.ok("fork_probe", probe)["answers"]
        assert client.digest() == before
        client.feed(2)
        after = client.digest()
        client.ok("end_feed")
        answer = client.ok("ask", {**asked, "mode": "choice-pmi"})
        last = client.ok("fork_probe", probe)["answers"]
        client.ok("shutdown")
    assert done(tmp_path)["status"] == "OK"
    assert after == fed_digest(opened, tmp_path / "plain")  # 묻기는 뒤의 학습에 닿지 않는다
    values = [one["logprobs_by_option"] for one in (empty[0], fed_[0], answer)]
    assert values[0] != values[1] != values[2]
    assert [one["logprobs_by_option"] for one in last] == [values[2]] * 2
    rows = [row for row in calls(metrics(tmp_path)) if row["probe"]]
    assert {(row["segment"], row["item_or_piece_id"]) for row in rows} == {
        ("feed", "i1"), ("feed", "i2"), ("task", "i1"), ("task", "i2")
    }  # fmt: skip


def fed_digest(opened, root):
    with opened() as client:
        start(client, root)
        client.feed(1, 2)
        return client.digest()


def test_a_checkpoint_is_where_the_delta_starts(tmp_path, opened):
    """seed 3의 A를 파일로 주면 seed가 무엇이든 seed 3의 군과 같은 state가 된다."""
    with opened() as client:
        start(client, tmp_path / "source")
        a = path_group._bytes(opened.groups[-1]._a)
    path = tmp_path / "delta.bin"
    path.write_bytes(a)
    with opened() as client:
        started = start(client, tmp_path / "given", init_seed=4, checkpoint=str(path))
        assert started["checkpoint_sha256"] == hashlib.sha256(a).hexdigest()
        client.feed(1, 2)
        found = client.digest()
        client.ok("sleep")
        slept = client.digest()
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert done(tmp_path / "given")["status"] == "OK"
    assert found == fed_digest(opened, tmp_path / "plain")
    assert slept == fed(opened, tmp_path / "slept")
    assert slept != fed(opened, tmp_path / "other", init_seed=4)

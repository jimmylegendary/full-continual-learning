"""transformer 군의 state: 저장·복원, 철회와 교체, 다른 프로세스, 모델을 부르지 않는 연산.

저장·복원과 두 프로세스 시험은 **무작위 초기화 소형 모델**의 실제 backend로 돈다(답의 뜻은 없고 token
id가 같은지만 본다). 철회된 글이 뒤의 입력에 없는지는 넣는 글을 적는 시험용 backend로 본다. 실제 가중치와
GPU는 NOT RUN이다.

`python -m tests.p0.test_arms_state --config <파일>`은 실제 어댑터와 실제 backend의 runtime 하나다. 실제
`fcl-runtime`과 다른 것은 manifest의 `code`를 시험 값으로 주는 것뿐이다(작업 중인 저장소에서도 run이 끝난다).
"""

from __future__ import annotations

import argparse
import json
import sys
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

import pytest

from fcl.bench.arms.adapter import TransformerAdapter
from fcl.contracts.adapter import BackendSpec, SessionSpec, SourcePiece
from fcl.contracts.canon import root_id
from fcl.contracts.files import Question
from fcl.runtime.backend.loader import open_backend
from fcl.runtime.config import RunConfig, read_config
from fcl.runtime.server import claim_stdout, serve
from tests.p0 import runtime_doubles as doubles
from tests.p0 import tiny_model
from tests.p0.runtime_doubles import (
    calls,
    child,
    done,
    events,
    lines,
    metrics,
    piece,
    running,
    start_payload,
    world_config,
)

TINY = "local:fcl-tests/random-init-tiny"
ARMS = ("base", "ctx-full")
OPTIONS = ["glowed", "froze", "sank", "rang", "not stated"]
QUESTIONS = [("i1", "gen", None), ("i2", "choice-gen", OPTIONS)]


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.p0.test_arms_state")
    parser.add_argument("--config", type=Path, required=True)
    options = parser.parse_args()
    return serve(
        sys.stdin.buffer,
        claim_stdout(),
        config=read_config(options.config),
        code_state=doubles.CODE,
    )


if __name__ == "__main__":
    sys.exit(main())


@pytest.fixture(scope="module")
def tiny_dir(tmp_path_factory):
    """무작위 초기화 소형 모델 폴더."""
    root = tmp_path_factory.mktemp("arms-state-model")
    tiny_model.build_tiny_tokenizer(tiny_model.default_corpus()[:400], root / "tokenizer", 700)
    return tiny_model.build_tiny_model(root / "tokenizer", root / "model", 2)


class Recorder(doubles.BackendDouble):
    """넣은 글(생성의 prompt, loglik의 문맥)을 `texts`에 적는 시험용 backend. 생성은 `reply`를 낸다."""

    def __init__(self, *args, reply="glowed", **kwargs):
        super().__init__(*args, **kwargs)
        self.reply = reply
        self.texts: list[str] = []

    def generate(self, prompt, *, max_new_tokens, retry_index=0):
        self.texts.append(prompt)
        generation = super().generate(
            prompt, max_new_tokens=max_new_tokens, retry_index=retry_index
        )
        return type(generation)(self.reply, generation.token_ids, generation.tokens_in)

    def loglik(self, context, continuations):
        self.texts.append(context)
        return super().loglik(context, continuations)


class Meter:
    """backend가 적는 `call`만 받는다. 어댑터가 도구·저장 단계·보관 이동·state를 적으면 실패한다."""

    def __init__(self):
        self.calls: list[str] = []

    def call(self, kind, **_):
        self.calls.append(kind)

    def _forbidden(self, *args, **kwargs):
        raise AssertionError("a transformer arm does not write this row")

    tool_call = write_step = store_move = state = _forbidden


def spec_of(arm, root, served_w=8192):
    return SessionSpec(
        "transformer", TINY, arm, str(root / "state"), str(root / "run"), "cpu", "float32",
        served_w, {}, {},
    )  # fmt: skip


def source_pieces(*numbers):
    return [
        SourcePiece.from_payload(piece(number), received_at=None, ledger_index=None)
        for number in numbers
    ]


def ask(client, item_id, mode, options=None):
    extra = {} if options is None else {"options": options}
    return client.ok(
        "ask", {"item_id": item_id, "question": "What happened?", "mode": mode, **extra}
    )


def ask_all(client):
    return [ask(client, *found)["raw_text"] for found in QUESTIONS]


def raw_of(root, item_id):
    """그 문항의 원시 줄. 적힌 순서다."""
    found = lines(root / "runs/r1/outputs/calls.jsonl")
    return [line for line in found if line["item_or_piece_id"] == item_id]


def tokens(root, item_id):
    return [(line["prompt_sha256"], line["token_ids"]) for line in raw_of(root, item_id)]


def split_half(found):
    """앞의 절반(저장 앞)과 뒤의 절반(복원 뒤)."""
    assert len(found) % 2 == 0 and found
    return found[: len(found) // 2], found[len(found) // 2 :]


@contextmanager
def tiny_session(root, tiny_dir, arm, config=None, **changes):
    config = config or RunConfig(model_dir=str(tiny_dir))
    with running(adapter=TransformerAdapter, open_backend=None, config=config) as client:
        seeds = {"world_seed": 1 if config.world else None}
        payload = start_payload(
            root, arm=arm, base=TINY, served_w=8192, seeds=seeds, **changes
        )
        client.started = client.ok("session_start", payload)
        yield client


def feed(client, *numbers, reopen=False):
    extra = {"reopen": True} if reopen else {}
    client.ok("experience_add", {"pieces": [piece(n) for n in numbers], **extra})
    return client.ok("end_feed")


# --- 저장과 복원 -------------------------------------------------------------------


@pytest.mark.parametrize("arm", ARMS)
def test_restoring_gives_the_same_state_and_the_same_token_ids(tmp_path, tiny_dir, arm):
    with tiny_session(tmp_path, tiny_dir, arm) as client:
        feed(client, 1, 2, 3)
        ask_all(client)
        saved = client.ok("save", {"snapshot": "kept"})["state_digest"]
        feed(client, 4, reopen=True)
        assert client.digest() != saved
        assert client.ok("restore", {"snapshot": "kept", "reopen": True})["state_digest"] == saved
        # 투입을 끝낸 저장본이라 넣은 것 없이 받은 end_feed는 state를 바꾸지 않는다
        assert client.ok("end_feed")["state_digest"] == saved
        ask_all(client)
        client.ok("shutdown")
    assert done(tmp_path)["status"] == "OK"
    for item_id, *_ in QUESTIONS:
        before, after = split_half(tokens(tmp_path, item_id))
        assert before == after and all(token_ids for _, token_ids in before)


@pytest.mark.parametrize("arm", ARMS)
def test_another_process_restores_the_same_state_and_answers(tmp_path, tiny_dir, arm):
    def config_file(name, on_shutdown):
        path = tmp_path / name
        path.write_text(json.dumps({"on_shutdown": on_shutdown, "model_dir": str(tiny_dir)}))
        return str(path)

    argv = [sys.executable, "-m", "tests.p0.test_arms_state", "--config"]
    payload = start_payload(
        tmp_path, arm=arm, base=TINY, served_w=8192, seeds={"world_seed": None}
    )
    with child([*argv, config_file("first.json", "suspend")], tmp_path) as first:
        first.ok("session_start", payload)
        feed(first, 1, 2, 3)
        answers = ask_all(first)
        digest = first.digest()
        first.ok("shutdown")
    assert first.exit_code == 0, first.stderr
    with child([*argv, config_file("second.json", "close")], tmp_path) as second:
        second.ok("session_start", payload)
        assert second.ok("restore")["state_digest"] == digest
        assert second.ok("end_feed")["state_digest"] == digest
        assert ask_all(second) == answers
        assert second.digest() == digest
        second.ok("shutdown")
    assert second.exit_code == 0, second.stderr
    assert done(tmp_path)["status"] == "OK"
    for item_id, *_ in QUESTIONS:
        before, after = split_half(tokens(tmp_path, item_id))
        assert before == after


# --- 철회와 교체 -------------------------------------------------------------------


def recording_session(root, arm, fed, after=None):
    """조각 `fed`를 넣고 `after`(철회나 교체)를 한 뒤 묻는다. (digest, 넣은 글 목록)."""
    made: list[Recorder] = []

    def opener(spec, meter, *, model_dir=None, raw_sink=None, before_op=None):
        spec = replace(spec, revision=spec.revision or doubles.REVISION)
        made.append(Recorder(spec, meter, raw_sink, before_op))
        return made[-1]

    with running(adapter=TransformerAdapter, open_backend=opener) as client:
        client.ok(
            "session_start", start_payload(root, arm=arm, seeds={"world_seed": None})
        )
        client.ok("experience_add", {"pieces": fed})
        client.ok("end_feed")
        asked = 0
        if after is not None:
            ask_all(client)
            asked = len(made[0].texts)
            client.ok(after[0], {**after[1], "reopen": True})
            client.ok("end_feed")
        digest = client.digest()
        ask_all(client)
        ask(client, "i3", "choice-pmi", OPTIONS)
        client.ok("shutdown")
    assert done(root)["status"] == "OK"
    return digest, made[0].texts[asked:]


@pytest.mark.parametrize("arm", ARMS)
def test_retracting_a_piece_is_never_having_fed_it(tmp_path, arm):
    old = [piece(1), piece(2), piece(3)]
    retract = ("source_retract", {"root_id": root_id("p2", "Piece 2.")})
    digest, texts = recording_session(tmp_path / "retract", arm, old, retract)
    fresh = recording_session(tmp_path / "never", arm, [piece(1), piece(3)])
    assert (digest, texts) == fresh
    assert not any("Piece 2." in text for text in texts)


@pytest.mark.parametrize("arm", ARMS)
def test_replacing_a_piece_is_feeding_the_new_text(tmp_path, arm):
    new = "The mill is quiet."
    old = [piece(1), piece(2), piece(3)]
    replace = ("source_replace", {"root_id": root_id("p2", "Piece 2."), "text": new})
    digest, texts = recording_session(tmp_path / "replace", arm, old, replace)
    fresh = recording_session(tmp_path / "never", arm, [piece(1), piece(2, new), piece(3)])
    assert (digest, texts) == fresh
    assert not any("Piece 2." in text for text in texts)
    if arm == "ctx-full":
        assert all(new in text for text in texts if text != "Answer:")


def test_both_arms_hold_the_same_state(tmp_path):
    digests = {recording_session(tmp_path / arm, arm, [piece(1), piece(2)])[0] for arm in ARMS}
    assert len(digests) == 1


# --- 모델을 부르지 않는 연산 ---------------------------------------------------------


@pytest.mark.parametrize("arm", ARMS)
def test_nothing_but_asking_runs_the_model(tmp_path, tiny_dir, arm):
    """`tool_call`, `write_step`, `store_move`, `state`는 어디서도 적지 않는다(`Meter`)."""
    meter = Meter()
    spec = BackendSpec("fcl-tests/random-init-tiny", None, "cpu", "float32", 8192)
    backend = open_backend(spec, meter, model_dir=str(tiny_dir))
    forwards: list[int] = []
    backend._model.model.layers[0].register_forward_hook(lambda *_: forwards.append(1))
    adapter = TransformerAdapter()
    adapter.open_session(spec_of(arm, tmp_path), backend, meter)
    saved = tmp_path / "saved"
    saved.mkdir()
    adapter.capabilities()
    adapter.arm_manifest()
    for found in source_pieces(1, 2, 3):
        adapter.feed_piece(found)
    adapter.end_feed()
    digest = adapter.state_digest()
    adapter.end_feed()
    assert adapter.state_digest() == digest
    adapter.save(saved)
    adapter.diff()
    adapter.restore(saved)
    assert adapter.state_digest() == digest
    adapter.retract_source(root_id("p2", "Piece 2."), source_pieces(1, 3))
    new = piece(3, "The mill is quiet.")
    replacement = SourcePiece.from_payload(new, received_at=None, ledger_index=None)
    adapter.replace_source(
        root_id("p3", "Piece 3."), replacement, [*source_pieces(1), replacement]
    )
    adapter.restore(saved)
    assert forwards == [] and meter.calls == []

    adapter.ask(Question("i1", "What happened?"), "gen")
    asked = (len(forwards), len(meter.calls))
    assert asked[0] > 0 and asked[1] > 0  # 위의 빈 목록이 눈먼 것이 아니다
    adapter.end_feed()
    adapter.end_feed()
    assert (len(forwards), len(meter.calls)) == asked and adapter.state_digest() == digest


@pytest.mark.parametrize("arm", ARMS)
def test_the_model_text_is_never_stored(tmp_path, arm):
    """V0-24: 답하며 만든 글은 state에 들지 않는다."""
    meter = Meter()
    spec = BackendSpec("fcl-tests/double", doubles.REVISION, "cpu", "float32", 2048)
    backend = Recorder(spec, meter, reply="SENTINEL-REPLY SENTINEL-REPLY")
    adapter = TransformerAdapter()
    adapter.open_session(spec_of(arm, tmp_path, 2048), backend, meter)
    for found in source_pieces(1, 2):
        adapter.feed_piece(found)
    adapter.end_feed()
    digest = adapter.state_digest()
    for mode in ("gen", "choice-gen", "choice-pmi"):
        adapter.ask(Question("i1", "What happened?", None if mode == "gen" else tuple(OPTIONS)), mode)
    assert adapter.state_digest() == digest
    saved = tmp_path / "saved"
    saved.mkdir()
    adapter.save(saved)
    files = [path for path in saved.iterdir()]
    assert files and not any(b"SENTINEL" in path.read_bytes() for path in files)
    assert [(found.text, found.origin) for found in adapter._pieces] == [
        ("Piece 1.", "observed"), ("Piece 2.", "observed"),
    ]  # fmt: skip


# --- 칸을 잇는 투입과 diff ------------------------------------------------------------


@pytest.mark.parametrize("arm", ARMS)
def test_an_end_feed_without_new_pieces_keeps_the_state(tmp_path, tiny_dir, arm):
    """다음 칸의 누적 조각 수가 같으면 넣은 것 없이 end_feed만 온다."""
    config = world_config(2, 2, model_dir=str(tiny_dir))
    with tiny_session(tmp_path, tiny_dir, arm, config) as client:
        feed(client, 1, 2)
        ask(client, "i1", "gen")
        before = client.digest()
        assert client.ok("end_feed", {"reopen": True})["state_digest"] == before
        ask(client, "i1", "gen")
        assert client.digest() == before
        client.ok("shutdown")
    assert done(tmp_path)["status"] == "OK"
    assert events(tmp_path, "state-mutated") == []
    tasks = [row["tier"] for row in metrics(tmp_path) if row.get("segment") == "task"
             and row["row_type"] == "segment"]  # fmt: skip
    assert tasks == ["in", "near"]
    assert len(calls(metrics(tmp_path))) == 2


def test_diff_counts_what_changed_since_the_session_opened(tmp_path, tiny_dir):
    with tiny_session(tmp_path, tiny_dir, "ctx-full") as client:
        feed(client, 1, 2)
        nothing = {"pieces": 0, "bytes": 0}
        # "Piece 1."은 8 bytes다
        assert client.ok("diff")["changes"] == {
            "added": {"pieces": 2, "bytes": 16}, "removed": nothing,
        }  # fmt: skip
        client.ok("save", {"snapshot": "kept"})
        client.ok("source_retract", {"root_id": root_id("p1", "Piece 1."), "reopen": True})
        client.ok("end_feed")
        assert client.ok("diff")["changes"] == {
            "added": {"pieces": 1, "bytes": 8}, "removed": nothing,
        }  # fmt: skip
        client.ok("restore", {"snapshot": "kept", "reopen": True})
        client.ok("end_feed")
        assert client.ok("diff")["changes"] == {"added": nothing, "removed": nothing}
        client.ok("source_retract", {"root_id": root_id("p2", "Piece 2."), "reopen": True})
        client.ok("end_feed")
        assert client.ok("diff")["changes"] == {
            "added": nothing, "removed": {"pieces": 1, "bytes": 8},
        }  # fmt: skip
        ask(client, "i1", "gen")
        client.ok("shutdown")
    assert done(tmp_path)["status"] == "OK"

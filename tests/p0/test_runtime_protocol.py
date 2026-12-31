"""runtime 프로세스의 통신 시험: 자식 프로세스, 오류 응답, 세션 전의 요청, 명령.

세션을 여는 시험은 시험용 어댑터와 backend(이름에 Double)로 돈다. 실제 `fcl-runtime` 명령의 시험은
무작위 초기화 소형 모델을 실제 loader로 연다. 종료 gate의 근거가 아니다.
"""

from __future__ import annotations

import gc
import json
import os
import subprocess
import sys
import weakref
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

import pytest

from fcl.contracts.adapter import Answer, BackendSpec
from fcl.contracts.budget import check_budget
from fcl.contracts.canon import root_id, sha256_hex
from fcl.contracts.errors import (
    BAD_REQUEST,
    BUDGET_EXCEEDED,
    FEED_CLOSED,
    FEED_NOT_CLOSED,
    GROUP_NOT_AVAILABLE,
    INTERNAL,
    REVISION_MISMATCH,
    STATE_LOCKED,
    UNSUPPORTED_OP,
    ContractError,
)
from fcl.runtime.backend.loader import open_backend
from fcl.runtime.config import read_config
from fcl.runtime.main import main
from fcl.runtime.manifest import read_manifest
from tests.p0 import runtime_doubles as doubles
from tests.p0 import tiny_model
from tests.p0.runtime_doubles import (
    DOUBLE_RUNTIME,
    OpenBackendDouble,
    child,
    piece,
    question,
    running,
    start_payload,
    world_config,
    write_config,
)

FCL_RUNTIME = str(Path(sys.executable).parent / "fcl-runtime")
TINY = "fcl-tests/random-init-tiny"


# --- 자식 프로세스 -------------------------------------------------------------------------


def test_a_session_over_standard_input_and_output(tmp_path):
    argv = [*DOUBLE_RUNTIME, "--config", write_config(tmp_path, 1),
            "--adapter", "NoisyAdapterDouble"]  # fmt: skip
    with child(argv, tmp_path) as client:
        assert client.ok("status") == {
            "pid": client.pid, "state": "before_session", "session": None
        }  # fmt: skip
        started = client.ok("session_start", start_payload(tmp_path))
        assert started["pid"] == client.pid and started["run_id"] == "r1"

        def refused(op, payload, code):
            before = client.ok("status")
            assert client.refused(op, payload) == code
            assert client.ok("status") == before

        refused("ask", {**question("i1"), "mode": "gen"}, FEED_NOT_CLOSED)
        client.feed(1)
        refused("ask", {**question("i1"), "mode": "gen"}, FEED_NOT_CLOSED)
        refused("sleep", {}, UNSUPPORTED_OP)
        refused("diff", {}, UNSUPPORTED_OP)
        client.ok("end_feed")
        refused("experience_add", {"pieces": [piece(2)]}, FEED_CLOSED)
        refused("end_feed", {}, FEED_CLOSED)
        refused("session_start", start_payload(tmp_path, run_id="r2"), BAD_REQUEST)

        before = client.ok("status")
        unknown = client.raw(b'{"req_id": "x1", "op": "teleport", "payload": {}}\n')
        assert unknown["error"]["code"] == UNSUPPORTED_OP and unknown["req_id"] == "x1"
        assert client.ok("status") == before

        client.ask("i1")  # 이 어댑터는 표준 출력에 글을 쓴다. 응답 줄에 섞이지 않는다
        client.ok("shutdown")
    assert client.exit_code == 0 and client.rest == b""
    assert "noise from print" in client.stderr and "noise from the descriptor" in client.stderr
    assert (tmp_path / "runs/r1/DONE").exists()


def test_a_line_that_is_not_a_request_is_answered():
    with running() as client:
        for line in (b"not json\n", b"[]\n"):
            answer = client.raw(line)
            assert (answer["req_id"], answer["ok"]) == (None, False)
            assert answer["error"]["code"] == BAD_REQUEST
        half = client.raw(b'{"req_id": "x1", "op": "status"}\n')
        assert (half["req_id"], half["error"]["code"]) == ("x1", BAD_REQUEST)
        assert client.ok("status")["state"] == "before_session"


def test_what_is_not_there_yet_is_refused(tmp_path):
    with running(config=world_config(0)) as client:
        assert client.refused("session_start", start_payload(tmp_path, group="melete")) == (
            GROUP_NOT_AVAILABLE
        )
        assert client.refused("save") == BAD_REQUEST  # 세션이 없다
        assert client.refused("ask", {**question("i1"), "mode": "gen"}) == FEED_NOT_CLOSED
    assert client.exit_code == 0


def test_an_input_that_ends_early_leaves_a_run_without_an_end_mark(tmp_path, capfd):
    with running(config=world_config(1)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
    assert client.exit_code == 1 and "no DONE" in capfd.readouterr().err
    assert (tmp_path / "runs/r1/manifest.json").exists()
    assert not (tmp_path / "runs/r1/DONE").exists()


# --- 세션 전의 요청 ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def tiny(tmp_path_factory):
    """무작위 초기화 소형 모델을 가리키는 설정 파일."""
    root = tmp_path_factory.mktemp("random-init")
    tokenizer = tiny_model.build_tiny_tokenizer(
        tiny_model.default_corpus()[:400], root / "tokenizer", 700
    )
    tiny_model.build_tiny_model(tokenizer, root / "model", 0)
    config = root / "config.json"
    config.write_text(json.dumps({"model_dir": str(root / "model")}))
    return config


def tiny_vocabulary(config) -> dict:
    """소형 모델의 tokenizer 파일에 적힌 special token의 번호."""
    folder = Path(json.loads(config.read_text())["model_dir"])
    added = json.loads((folder / "tokenizer.json").read_text())["added_tokens"]
    return {token["content"]: token["id"] for token in added}


def test_the_command_checks_a_model_without_writing_a_file(tiny, tmp_path):
    def tree():
        return [sorted(folder.rglob("*")) for folder in (tmp_path, tiny.parent, Path.home())]

    before = tree()
    base = f"local:{TINY}@{'0' * 40}"
    with child([FCL_RUNTIME, "--config", str(tiny)], tmp_path) as client:
        data = client.ok("models_check", {"base": base})  # 생략한 자리는 loader의 기본값이다
        assert (data["model"]["id"], data["model"]["revision"]) == (TINY, "0" * 40)
        assert (data["device"], data["dtype"]) == ("cpu", "float32")
        assert data["served_w"] == data["model_max_context"] == tiny_model.MAX_POSITIONS
        assert "generate" in data["abilities"]
        data = client.ok(
            "models_check", {"base": base, "device": "cpu", "dtype": "bfloat16", "served_w": 512}
        )
        assert (data["dtype"], data["served_w"]) == ("bfloat16", 512)
        assert client.refused("models_check", {"base": f"local:{TINY}@{'1' * 40}"}) == (
            REVISION_MISMATCH
        )
        assert client.ok("status")["session"] is None
        client.ok("shutdown")
    assert client.exit_code == 0 and client.rest == b""
    assert tree() == before


@pytest.mark.parametrize(
    "changes, code",
    [
        ({"device": "cuda"}, INTERNAL),
        ({"dtype": "float16"}, INTERNAL),
        ({"served_w": 1024}, INTERNAL),
        ({"model_id": "fcl-tests/other"}, REVISION_MISMATCH),
        ({"revision": "e" * 40}, REVISION_MISMATCH),
    ],
)
def test_models_check_compares_what_was_opened(changes, code):
    asked = {
        "base": f"local:{doubles.MODEL}@{doubles.REVISION}",
        "device": "cpu", "dtype": "float32", "served_w": 2048,
    }  # fmt: skip
    with running(open_backend=OpenBackendDouble(**changes)) as client:
        assert client.refused("models_check", asked) == code
    with running() as client:
        assert client.ok("models_check", asked)["served_w"] == 2048


def test_models_check_lets_the_backend_go(tmp_path):
    opened = []

    def opener(*args, **kwargs):
        backend = OpenBackendDouble()(*args, **kwargs)
        opened.append(weakref.ref(backend))
        return backend

    asked = {"base": f"local:{doubles.MODEL}", "device": "cpu", "dtype": "float32",
             "served_w": 2048}  # fmt: skip
    with running(config=world_config(0), open_backend=opener) as client:
        client.ok("models_check", asked)
        client.ok("status")
        gc.collect()
        assert [reference() for reference in opened] == [None]
        client.ok("session_start", start_payload(tmp_path))  # 세션의 것은 따로 연다
        assert len(opened) == 2 and opened[1]() is not None


def test_models_check_in_a_session_opens_no_other_backend(tmp_path):
    """세션이 연 모델과 배치를 물으면 그 backend의 값으로 답하고, 다른 것이면 거부한다."""
    opener = OpenBackendDouble()
    base = f"local:{doubles.MODEL}"
    placed = {"device": "cpu", "dtype": "float32", "served_w": 2048}
    with running(config=world_config(1), open_backend=opener) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        for asked in ({"base": base}, {"base": f"{base}@{doubles.REVISION}", **placed}):
            data = client.ok("models_check", asked)
            assert data["model"]["revision"] == doubles.REVISION
            assert {name: data[name] for name in placed} == placed
            assert data["model_max_context"] == 4096
        for changes in (
            {"base": "local:fcl-tests/other"},
            {"base": f"{base}@{'e' * 40}"},
            {"device": "cuda:0"},
            {"dtype": "bfloat16"},
            {"served_w": 1024},
        ):
            assert client.refused("models_check", {"base": base, **changes}) == BAD_REQUEST
        assert client.ok("status")["state"] == "feed_open"
        assert len(opener.backends) == 1
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert doubles.done(tmp_path)["status"] == "OK"


def test_a_session_on_the_real_backend_with_the_random_init_model(tiny, tmp_path):
    """시험용 어댑터가 실제 loader와 backend로 무작위 초기화 소형 모델을 부른다. 답의 뜻은 없다."""
    payload = start_payload(
        tmp_path, base=f"local:{TINY}@{'0' * 40}", seeds={"world_seed": None}
    )
    options = ["glowed", "froze", "sank", "rang", "not stated"]
    with running(config=read_config(tiny), open_backend=None) as client:
        client.ok("session_start", payload)
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("ask", {**question("i2"), "options": options, "mode": "choice-pmi"})
        client.ok("shutdown")
    assert doubles.done(tmp_path)["status"] == "OK"
    manifest = read_manifest(tmp_path / "runs/r1")
    model = manifest["model"]
    assert (model["revision"], model["weights_origin"]) == (None, "random-init")
    words = tiny_vocabulary(tiny)
    assert manifest["execution"]["decode"]["stop_token_ids"] == [words["<|im_end|>"]]
    assert manifest["execution"]["device"] == "cpu"
    rows = doubles.calls(doubles.metrics(tmp_path))
    raw = doubles.lines(tmp_path / "runs/r1/outputs/calls.jsonl")
    assert [row["call_kind"] for row in rows] == ["generate"] + ["loglik"] * 5
    assert [line["call_index"] for line in raw] == [row["call_index"] for row in rows]
    assert {line["item_or_piece_id"] for line in raw[1:]} == {"i2"}
    assert all(len(line["input_sha256"]) == 64 for line in raw)
    asked = sha256_hex(b"What happened?")
    assert all(line["prompt_sha256"] == asked != line["input_sha256"] for line in raw)
    # 가중치의 hash는 세션과 따로 연 같은 파일의 모델에서 잰 값과 같다
    spec = BackendSpec(TINY, None, "cpu", "float32", 2048)
    alone = open_backend(spec, object(), model_dir=read_config(tiny).model_dir)
    found = [(e["event"], e["weights_sha256"]) for e in doubles.events(tmp_path)
             if "weights_sha256" in e]  # fmt: skip
    assert found == [("start", alone.weights_sha256()), ("end", alone.weights_sha256())]


class WeightChangingAdapterDouble(doubles.AdapterDouble):
    """답하면서 `autograd`가 내준 모델의 가중치 한 원소를 제자리에서 바꾼다."""

    def ask(self, asked, mode):
        import torch

        with self.backend.autograd() as model, torch.no_grad():
            model.lm_head.weight[0, 0] += 1.0
        return super().ask(asked, mode)


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
def test_a_run_that_changed_the_base_weights_is_invalid(tiny, tmp_path, on_shutdown):
    payload = start_payload(tmp_path, base=f"local:{TINY}", seeds={"world_seed": None})
    config = replace(read_config(tiny), on_shutdown=on_shutdown)
    with running(
        config=config, adapter=WeightChangingAdapterDouble, open_backend=None
    ) as client:
        client.ok("session_start", payload)
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    end = doubles.done(tmp_path)
    assert (end["status"], end["reason"]) == (
        "INVALID", "the base weights changed during the session"
    )  # fmt: skip
    assert doubles.events(tmp_path, "suspend") == []
    first, last = doubles.events(tmp_path)[0], doubles.events(tmp_path)[-1]
    assert (first["event"], last["event"]) == ("start", "end")
    assert first["weights_sha256"] != last["weights_sha256"]


def _one_block(self):
    import torch

    with self.backend.autograd() as model:
        model(input_ids=torch.tensor([[3, 4]]))


FOUR_WAYS = {
    "generate": lambda self: self.backend.generate("Look back.", max_new_tokens=2),
    "loglik": lambda self: self.backend.loglik("Look back.", ["yes"]),
    "activations": lambda self: self.backend.activations("Look back.", hidden=[0]),
    "autograd": _one_block,
}


def test_the_four_ways_to_the_real_model_are_closed_outside_the_window(
    tiny, tmp_path, monkeypatch
):
    """무작위 초기화 소형 모델. 층에 건 hook이 실제로 돈 forward를 센다."""
    ran = []

    def opener(*args, **kwargs):
        backend = open_backend(*args, **kwargs)
        backend._model.model.layers[0].register_forward_hook(lambda *_: ran.append(1))
        return backend

    adapter = doubles.ReachingAdapterDouble
    payload = start_payload(tmp_path, base=f"local:{TINY}", seeds={"world_seed": None})
    with running(config=read_config(tiny), adapter=adapter, open_backend=opener) as client:
        client.ok("session_start", payload)
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        assert ran
        run = tmp_path / "runs/r1"
        before = (len(ran), (run / "metrics.jsonl").read_bytes(),
                  (run / "outputs/calls.jsonl").read_bytes())  # fmt: skip
        for where in ("diff", "save"):
            monkeypatch.setattr(adapter, "where", where)
            for name, way in FOUR_WAYS.items():
                monkeypatch.setattr(adapter, "reach", way)
                assert client.refused(where) == BAD_REQUEST, (where, name)
        assert before == (len(ran), (run / "metrics.jsonl").read_bytes(),
                          (run / "outputs/calls.jsonl").read_bytes())  # fmt: skip
        client.ask("i2")
        client.ok("shutdown")
    assert doubles.done(tmp_path)["status"] == "OK"
    # 여는 중에도 같다
    for name, way in FOUR_WAYS.items():
        ran.clear()
        monkeypatch.setattr(adapter, "where", "open_session")
        monkeypatch.setattr(adapter, "reach", way)
        root = tmp_path / name
        payload = start_payload(root, base=f"local:{TINY}", seeds={"world_seed": None})
        with running(config=read_config(tiny), adapter=adapter, open_backend=opener) as client:
            assert client.refused("session_start", payload) == INTERNAL
        assert ran == [] and not (root / "runs").exists()


class CachedBlockAdapterDouble(doubles.AdapterDouble):
    """질문마다 블록 하나만 돌린다. forward의 길이는 5, 3(두 줄), 5, 3이고, 마지막 것의 KV cache에 2를
    잇는다."""

    def ask(self, asked, mode):
        import torch

        with self.backend.autograd() as model, torch.no_grad():
            for ids in ([[1, 2, 3, 4, 5]], [[1, 2, 3], [4, 5, 6]], [[5, 4, 3, 2, 1]]):
                model(input_ids=torch.tensor(ids))
            cache = model(input_ids=torch.tensor([[1, 2, 3]]), use_cache=True).past_key_values
            model(input_ids=torch.tensor([[4, 5]]), past_key_values=cache)
        return Answer("done", "done", "answer")


@pytest.mark.parametrize(("limit", "within"), [(23, False), (24, True)])
def test_the_tokens_a_cache_covers_count_against_the_budget(tiny, tmp_path, limit, within):
    """무작위 초기화 소형 모델. 논리 입력은 5 + 6 + 5 + 3 + (3 + 2) = 24다."""
    payload = start_payload(
        tmp_path, base=f"local:{TINY}", seeds={"world_seed": None}, budget={"tokens_in": limit}
    )
    adapter = CachedBlockAdapterDouble
    with running(config=read_config(tiny), adapter=adapter, open_backend=None) as client:
        client.ok("session_start", payload)
        client.feed(1)
        client.ok("end_feed")
        response = client.send("ask", ASKED)
        assert (response.error is None) is within
        if not within:
            assert response.error.code == BUDGET_EXCEEDED
        client.ok("shutdown")
    rows = doubles.metrics(tmp_path)
    (row,) = doubles.calls(rows)
    (raw,) = doubles.lines(tmp_path / "runs/r1/outputs/calls.jsonl")
    assert (row["n_forward"], row["tokens_in_logical"], raw["tokens_in"]) == (5, 24, 24)
    assert (row["tokens_cache_read"], row["tokens_in_uncached"]) == (3, 21)
    verdict = check_budget(rows, {"tokens_in": limit})
    assert [(e.item, e.value) for e in verdict.exceeded] == (
        [] if within else [("tokens_in", 24)]
    )


def _call_the_model_in_a_hook(self):
    """생성의 둘째 forward 안에서 층의 hook이 모델을 다시 부르고, 예외를 잡지 않는다."""
    import torch

    model, ran = self.backend._model, []

    def hook(*args):
        ran.append(1)
        if len(ran) == 2:
            model(input_ids=torch.tensor([[3, 4]]))

    handle = model.model.layers[1].register_forward_hook(hook)
    try:
        self.backend.generate("Look back.", max_new_tokens=4, stop_rule="eos-only")
    finally:
        handle.remove()


def test_a_question_whose_hook_calls_the_model_again_fails_alone(tiny, tmp_path, monkeypatch):
    """무작위 초기화 소형 모델. 층 0에 건 hook이 실제로 돈 forward를 센다."""
    ran = []

    def opener(*args, **kwargs):
        backend = open_backend(*args, **kwargs)
        backend._model.model.layers[0].register_forward_hook(lambda *_: ran.append(1))
        return backend

    adapter = doubles.ReachingAdapterDouble
    payload = start_payload(tmp_path, base=f"local:{TINY}", seeds={"world_seed": None})
    with running(config=read_config(tiny), adapter=adapter, open_backend=opener) as client:
        client.ok("session_start", payload)
        client.feed(1)
        client.ok("end_feed")
        first = client.ask("i1")
        monkeypatch.setattr(adapter, "where", "ask")
        monkeypatch.setattr(adapter, "reach", _call_the_model_in_a_hook)
        assert client.refused("ask", ASKED) == BAD_REQUEST
        monkeypatch.setattr(adapter, "where", None)
        assert client.ask("i3")["raw_text"] == first["raw_text"]  # 세션은 이어진다
        client.ok("shutdown")
    (failed,) = doubles.events(tmp_path, "ask-failed")
    assert (failed["item_id"], failed["error_code"]) == ("i2", BAD_REQUEST)
    rows = doubles.calls(doubles.metrics(tmp_path))
    raw = doubles.lines(tmp_path / "runs/r1/outputs/calls.jsonl")
    assert [row["item_or_piece_id"] for row in rows] == ["i1", "i2", "i3"]
    assert (rows[1]["n_forward"], rows[1]["tokens_out"]) == (2, 1)
    assert len(ran) == sum(row["n_forward"] for row in rows)
    assert [line["call_index"] for line in raw] == [row["call_index"] for row in rows]
    assert len(raw[1]["token_ids"]) == 1
    assert (doubles.done(tmp_path)["status"], doubles.done(tmp_path)["reason"]) == ("OK", None)


def test_a_generation_that_breaks_off_over_the_limit_ends_with_the_budget(left_open, tmp_path):
    """무작위 초기화 소형 모델. 끊긴 생성의 행이 호출 수의 상한을 넘긴다."""
    with left_open("ask", budget={"calls": 1}, reach=_call_the_model_in_a_hook) as client:
        assert client.refused("ask", ASKED) == BUDGET_EXCEEDED
        client.ok("shutdown")
    rows = doubles.calls(doubles.metrics(tmp_path))
    assert [(row["item_or_piece_id"], row["n_forward"]) for row in rows][1:] == [("i2", 2)]
    raw = doubles.lines(tmp_path / "runs/r1/outputs/calls.jsonl")
    assert [line["call_index"] for line in raw] == [row["call_index"] for row in rows]


# --- 닫지 않은 autograd 블록 --------------------------------------------------------------------

# 아래는 모두 무작위 초기화 소형 모델의 실제 backend로 돈다. 군이 블록에 손으로 들어가 token 둘과 셋의
# forward를 한 번씩 한다. 그래서 닫힌 블록의 행은 forward 2, token 5다.


class HandEnteringAdapterDouble(doubles.ReachingAdapterDouble):
    """`where`에서 블록에 손으로 들어가 forward를 두 번 하고 닫지 않는다. 그 뒤는 `after`가 정한다.

    세션의 thread는 gradient를 끄고 시작한다: 켜진 것이 torch의 처음이라 켜 두면 되돌렸는지 보이지 않는다.
    `grads`는 state digest를 잴 때마다의 gradient 설정이다. `text`가 있으면 그 글의 질문에서만 들어간다.
    `late`이면 다음 state digest에서 스스로 닫는다.
    """

    after = staticmethod(lambda self: None)
    text = ""
    late = False
    grads: list

    def open_session(self, spec, backend, meter):
        import torch

        torch.set_grad_enabled(False)
        super().open_session(spec, backend, meter)

    def ask(self, asked, mode):
        if self.text in asked.question:
            return super().ask(asked, mode)
        return doubles.AdapterDouble.ask(self, asked, mode)

    def reach(self):
        import torch

        self.block = self.backend.autograd()
        model = self.block.__enter__()
        for ids in ([3, 4], [5, 6, 7]):
            model(input_ids=torch.tensor([ids]))
        self.after(self)

    def state_digest(self):
        import torch

        if self.late and hasattr(self, "block"):
            self.block.__exit__(None, None, None)
        self.grads.append(torch.is_grad_enabled())
        return super().state_digest()


ROOT = root_id("p1", "Piece 1.")
ASKED = {**question("i2"), "mode": "gen"}
OPEN_CALLS = {
    "feed_piece": ("experience_add", {"pieces": [piece(2)], "reopen": True}),
    "end_feed": ("end_feed", {}),
    "retract_source": ("source_retract", {"root_id": ROOT, "reopen": True}),
    "replace_source": (
        "source_replace", {"root_id": ROOT, "text": "Another.", "reopen": True}
    ),
    "ask": ("ask", ASKED),
}  # fmt: skip


@pytest.fixture
def left_open(tiny, tmp_path, monkeypatch):
    """질문 하나를 마친 세계 없는 세션을 연다. `at`은 그 뒤에 블록을 연 채 둘 method다."""
    adapter = HandEnteringAdapterDouble
    monkeypatch.setattr(adapter, "grads", [], raising=False)
    opened = []

    def opener(*args, **kwargs):
        opened.append(open_backend(*args, **kwargs))
        return opened[-1]

    @contextmanager
    def session(at, *, on_shutdown="close", budget=None, **settings):
        payload = start_payload(
            tmp_path, base=f"local:{TINY}", seeds={"world_seed": None}, budget=budget
        )
        config = replace(read_config(tiny), on_shutdown=on_shutdown)
        with running(config=config, adapter=adapter, open_backend=opener) as client:
            client.ok("session_start", payload)
            client.feed(1)
            client.ok("end_feed")
            client.ask("i1")
            if at == "end_feed":
                client.feed(2, reopen=True)
            client.hooks = lambda: sum(len(m._forward_hooks) for m in opened[0]._model.modules())
            for name, value in {"where": at, **settings}.items():
                monkeypatch.setattr(adapter, name, value)
            yield client

    return session


def blocks_of(root):
    """autograd 블록의 행과 원시 줄. 서로 짝이 맞는다."""
    rows = [row for row in doubles.metrics(root) if row.get("call_kind") == "train"]
    raw = [line for line in doubles.lines(root / "runs/r1/outputs/calls.jsonl")
           if line["call_kind"] == "train"]  # fmt: skip
    assert [r["call_index"] for r in rows] == [line["call_index"] for line in raw]
    return rows, raw


def reasons_of(root, method):
    """INVALID로 끝난 run의 까닭들. 넣다 만 조각에는 state 행이 없어 장부의 까닭이 하나 더 붙는다."""
    end = doubles.done(root)
    assert end["status"] == "INVALID"
    *reasons, last = end["reason"].split("; ")
    if method != "feed_piece":
        return [*reasons, last]
    assert last.startswith("metrics: ") and "one state row for each input" in last
    return reasons


def one_open_block(root):
    (row,), (raw,) = blocks_of(root)
    assert (row["n_forward"], row["n_backward"], row["tokens_in_logical"]) == (2, 0, 5)
    assert (raw["n_forward"], raw["n_backward"], raw["tokens_in"]) == (2, 0, 5)
    return row


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
@pytest.mark.parametrize("method", OPEN_CALLS)
def test_a_block_left_open_ends_the_session(left_open, tmp_path, method, on_shutdown):
    """무작위 초기화 소형 모델. 군이 스스로는 끝내 닫지 않는다."""
    op, payload = OPEN_CALLS[method]
    with left_open(method, on_shutdown=on_shutdown) as client:
        hooks = client.hooks()
        assert client.refused(op, payload) == INTERNAL
        one_open_block(tmp_path)  # 응답 앞에 이미 적혔다
        assert client.hooks() == hooks
        client.ok("status")
        assert HandEnteringAdapterDouble.grads[-1] is False
        for other in (op, "save", "end_feed"):
            assert client.refused(other, payload if other == op else {}) == INTERNAL
        client.ok("shutdown")
    row = one_open_block(tmp_path)
    segment = "task" if method == "ask" else "feed"
    assert row["segment"] == segment
    kinds = [(r["row_type"], r.get("segment")) for r in doubles.metrics(tmp_path)]
    place = doubles.metrics(tmp_path).index(row)
    assert ("segment", segment) in kinds[place:]  # 그 구간이 열려 있을 때 적었다
    assert doubles.events(tmp_path, "suspend") == []
    assert reasons_of(tmp_path, method) == [
        f"the group call {method} in {op} ended with an autograd block open"
    ]


def test_a_question_that_leaves_a_block_open_has_no_answer(left_open, tmp_path):
    """무작위 초기화 소형 모델."""
    with left_open("ask") as client:
        assert client.refused("ask", ASKED) == INTERNAL
        client.ok("shutdown")
    row = one_open_block(tmp_path)
    assert (row["item_or_piece_id"], row["ask_index"]) == ("i2", 1)
    first, second = doubles.events(tmp_path, "asked")
    assert (first["item_id"], second["item_id"]) == ("i1", "i2")
    assert "state_digest" in first and "state_digest" not in second
    assert doubles.events(tmp_path, "ask-failed") == []
    predictions = doubles.lines(tmp_path / "runs/r1/outputs/predictions.jsonl")
    assert [line["item_id"] for line in predictions] == ["i1"]


def test_a_block_left_open_inside_a_batch_stops_the_batch(left_open, tmp_path):
    """무작위 초기화 소형 모델. 세 문항 가운데 둘째가 연 채 끝난다."""
    questions = [question("i2"), question("i3", "What was left open?"), question("i4")]
    with left_open("ask", text="left open") as client:
        assert client.refused("task_batch", {"questions": questions, "mode": "gen"}) == INTERNAL
        client.ok("shutdown")
    assert one_open_block(tmp_path)["item_or_piece_id"] == "i3"
    assert [e["item_id"] for e in doubles.events(tmp_path, "asked")] == ["i1", "i2", "i3"]
    assert doubles.events(tmp_path, "ask-failed") == []
    predictions = doubles.lines(tmp_path / "runs/r1/outputs/predictions.jsonl")
    assert [line["item_id"] for line in predictions] == ["i1", "i2"]
    assert doubles.done(tmp_path)["reason"] == (
        "the group call ask in task_batch ended with an autograd block open"
    )


def _fail(self):
    raise RuntimeError("the adapter broke")


def _refuse(self):
    raise ContractError(STATE_LOCKED, "not this time")


@pytest.mark.parametrize("method", OPEN_CALLS)
@pytest.mark.parametrize("after", [_fail, _refuse])
def test_the_open_block_comes_before_the_error_of_the_call(left_open, tmp_path, method, after):
    """무작위 초기화 소형 모델. 블록을 연 채 다른 예외로 끝난다."""
    op, payload = OPEN_CALLS[method]
    with left_open(method, after=staticmethod(after)) as client:
        response = client.send(op, payload)
        assert response.error.code == INTERNAL and "autograd block open" in response.error.message
        client.ok("shutdown")
    one_open_block(tmp_path)
    assert doubles.events(tmp_path, "ask-failed") == []
    assert reasons_of(tmp_path, method) == [
        f"the group call {method} in {op} ended with an autograd block open"
    ]


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
@pytest.mark.parametrize("method", ["feed_piece", "ask"])
@pytest.mark.parametrize("where", ["closing the block", "inside the call"])
def test_an_open_block_over_the_budget_is_still_an_internal_error(
    left_open, tmp_path, method, where, on_shutdown
):
    """무작위 초기화 소형 모델. 블록의 행이 상한을 넘기거나, 블록 안의 생성이 먼저 넘긴다."""
    op, payload = OPEN_CALLS[method]
    settings = {}
    if where == "inside the call":
        settings["after"] = staticmethod(
            lambda self: self.backend.generate("Look back.", max_new_tokens=2)
        )
    with left_open(method, budget={"calls": 1}, on_shutdown=on_shutdown, **settings) as client:
        assert client.refused(op, payload) == INTERNAL
        assert client.refused(op, payload) == INTERNAL
        client.ok("shutdown")
    one_open_block(tmp_path)
    assert [e["reason"] for e in doubles.events(tmp_path, "budget-exceeded")] == ["calls"]
    assert doubles.events(tmp_path, "suspend") == []
    assert reasons_of(tmp_path, method) == [
        "over the budget of calls",
        f"the group call {method} in {op} ended with an autograd block open",
    ]


@pytest.mark.parametrize("method", ["end_feed", "ask"])
def test_a_group_that_closes_its_block_too_late_adds_nothing(
    left_open, tmp_path, monkeypatch, method
):
    """무작위 초기화 소형 모델. 세션이 이미 닫은 블록을 군이 다음 state digest에서 닫는다."""
    op, payload = OPEN_CALLS[method]
    with left_open(method) as client:
        assert client.refused(op, payload) == INTERNAL
        before = blocks_of(tmp_path)
        monkeypatch.setattr(HandEnteringAdapterDouble, "late", True)
        client.ok("status")
        assert blocks_of(tmp_path) == before
        assert HandEnteringAdapterDouble.grads[-1] is False
        client.ok("shutdown")
    one_open_block(tmp_path)


def _raise_inside(self):
    import torch

    with self.backend.autograd() as model:
        model(input_ids=torch.tensor([[3, 4]]))
        raise ContractError(STATE_LOCKED, "not this time")


def _close_properly(self):
    import torch

    with self.backend.autograd() as model:
        model(input_ids=torch.tensor([[3, 4]]))


def test_a_block_that_an_exception_closed_keeps_the_code_of_the_exception(
    left_open, tmp_path, monkeypatch
):
    """무작위 초기화 소형 모델. 보통의 `with`이다. 세션은 이어지고 run은 온전하다."""
    with left_open("ask", reach=_raise_inside) as client:
        assert client.refused("ask", ASKED) == STATE_LOCKED
        monkeypatch.setattr(HandEnteringAdapterDouble, "reach", _close_properly)
        client.ask("i3")
        client.ok("shutdown")
    rows, raw = blocks_of(tmp_path)
    assert [(r["item_or_piece_id"], r["n_forward"]) for r in rows] == [("i2", 1), ("i3", 1)]
    assert [line["n_forward"] for line in raw] == [1, 1]
    (failed,) = doubles.events(tmp_path, "ask-failed")
    assert (failed["item_id"], failed["error_code"]) == ("i2", STATE_LOCKED)
    assert (doubles.done(tmp_path)["status"], doubles.done(tmp_path)["reason"]) == ("OK", None)


def test_a_question_over_the_budget_in_a_closed_block_is_as_before(left_open, tmp_path):
    """무작위 초기화 소형 모델. 군이 닫은 블록의 행이 상한을 넘겼다. 세션을 끝낼 까닭은 아니다."""
    with left_open("ask", budget={"calls": 1}, reach=_close_properly) as client:
        assert client.refused("ask", ASKED) == BUDGET_EXCEEDED
        client.ok("shutdown")
    rows, raw = blocks_of(tmp_path)
    assert (len(rows), len(raw)) == (1, 1)
    assert (doubles.done(tmp_path)["status"], doubles.done(tmp_path)["reason"]) == ("OK", None)


# --- 명령 ---------------------------------------------------------------------------------------


def test_the_help_of_the_command():
    result = subprocess.run(
        [FCL_RUNTIME, "--help"], capture_output=True, text=True, timeout=60, check=False
    )
    assert result.returncode == 0
    assert "--config" in result.stdout and "구현되지 않았다" not in result.stdout + result.stderr


@pytest.mark.parametrize(
    "argv", [["--config", "a", "--config", "b"], ["--conf", "a"], ["--adapter", "x"]]
)
def test_the_command_takes_one_option_in_full(argv, capsys):
    with pytest.raises(SystemExit) as stopped:
        main(argv)
    assert stopped.value.code == 2 and capsys.readouterr().out == ""


def test_the_command_refuses_a_config_it_cannot_read(tmp_path, capsys):
    (tmp_path / "bad.json").write_text('{"oracle_dir": "x"}')
    for name in ("bad.json", "missing.json"):
        with pytest.raises(SystemExit) as stopped:
            main(["--config", os.fspath(tmp_path / name)])
        assert stopped.value.code == 2 and "config" in capsys.readouterr().err

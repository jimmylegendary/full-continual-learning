"""군 어댑터의 자료형, 추상 클래스, backend의 의무, state digest의 규칙.

군이나 backend가 계약을 지키는지는 여기서 보지 않는다. 진짜 arm과 실제 가중치로 하는
시험이 따로 있다. 아래의 장난감 backend는 점검 함수가 위반을 잡는지만 본다.
"""

from __future__ import annotations

import hashlib
import inspect
from dataclasses import fields, replace

import pytest

from fcl.contracts import adapter, vocab
from fcl.contracts.adapter import (
    Answer,
    Backend,
    Capabilities,
    GeneratedText,
    GroupAdapter,
    LowRankDelta,
    Meter,
    Score,
    SessionSpec,
    SourcePiece,
    StateSize,
    check_delta_drops_kv_cache,
    digest_state,
)
from fcl.contracts.errors import ContractError, FormatError
from fcl.contracts.protocol import Request, Response

# --- 자료형 ------------------------------------------------------------------------


def test_capabilities_are_the_shared_names():
    assert tuple(field.name for field in fields(Capabilities)) == vocab.CAPABILITIES
    assert Capabilities().names == ()
    assert Capabilities(diff=True, reopen_feed=True).names == ("diff", "reopen_feed")


START = {
    "group": "transformer",
    "base": "local:HuggingFaceTB/SmolLM2-135M-Instruct",
    "arm": "base",
    "state_dir": "/tmp/state",
    "run_dir": "/tmp/run",
    "device": "cpu",
    "dtype": "float32",
    "served_w": 8192,
    "seeds": {
        "world_seed": 7, "init_seed": None, "order_seed": None, "sample_seed": None,
        "harness_seed": 1,
    },
    "budget": dict.fromkeys(vocab.BUDGET_KEYS),
}  # fmt: skip


def test_session_spec_holds_the_session_start_payload():
    spec = SessionSpec(**Request("r", "session_start", START).payload)
    assert spec.checkpoint is None
    assert spec.backend == adapter.BackendSpec(
        "HuggingFaceTB/SmolLM2-135M-Instruct", None, "cpu", "float32", 8192
    )
    revision = "0123456789abcdef0123456789abcdef01234567"
    pinned = replace(spec, base=f"{START['base']}@{revision}")
    assert pinned.backend.revision == revision
    assert pinned.backend.model_id == "HuggingFaceTB/SmolLM2-135M-Instruct"


def test_source_piece_from_the_feed():
    record = {"kind": "obs", "text": "A.", "session": "s1", "seq": 1, "piece_id": "p1"}
    Request("r", "experience_add", {"pieces": [record]})
    piece = SourcePiece.from_payload(record, received_at="2026-12-23T00:00:00Z", ledger_index=4)
    assert (piece.piece_id, piece.session, piece.seq, piece.ledger_index) == ("p1", "s1", 1, 4)
    assert piece.origin == "observed"
    # 셸의 sha256sum으로 따로 계산한 값: {"piece_id":"p1","text":"A."}
    assert piece.root_id == "a4bd5005f45df9830620b568162f4185cff26e8409daccbea0bc97423c92ae32"
    typed = SourcePiece.from_payload({"kind": "user-answer", "text": "It froze."})
    # {"piece_id":null,"text":"It froze."}
    assert typed.root_id == "c01afff0e5f4de52f89c680b3b4c6d4e648c93c3ffa9c0c3652ac3d8f715fa9b"
    assert typed.piece_id is None


def test_generated_text_cannot_be_called_observed():
    note = GeneratedText("Keepers make things glow.", ("r1",))
    assert note.origin == "generated"
    with pytest.raises(TypeError):
        GeneratedText("x", origin="observed")
    with pytest.raises(TypeError):
        SourcePiece("r1", "obs", "x", origin="generated")


def test_answer_and_state_size_fit_the_protocol():
    bare = Answer("Answer: froze", "froze", "answer").to_record()
    assert bare == {
        "raw_text": "Answer: froze", "answer_line": "froze", "response_kind": "answer",
        "retry_texts": [], "trace": None, "logprobs_by_option": None, "ask_back_struct": None,
    }  # fmt: skip
    scores = tuple(
        {"option_index": i, "ll_cond_sum": -1.0, "ll_prior_sum": -2.0, "n_tokens": 1}
        for i in range(5)
    )
    full = Answer("", "froze", "answer", ("x",), {"k": 1}, scores)
    Response("r", "ask", bare)
    Response("r", "ask", full.to_record())
    for size in (
        StateSize(state_bytes=3),
        StateSize(store_bytes={"resident": 1, "lowered": 0, "archived": 0}),
    ):
        data = {"state_digest": "a" * 64, "state_size": size.to_record(), "trace": None}
        Response("r", "end_feed", data)


# --- 추상 클래스 ---------------------------------------------------------------------

C5_METHODS = {
    "capabilities": "능력 표시",
    "open_session": "세션 열기",
    "feed_piece": "조각 투입",
    "end_feed": "투입 끝",
    "ask": "질문",
    "fork_probe": "복사해서 묻기",
    "diff": "변화 보기",
    "save": "저장",
    "restore": "복원",
    "retract_source": "source 철회",
    "replace_source": "source 교체",
    "sleep": "Sleep",
    "state_digest": "명세가 더한 것",
}


def _subclass(names):
    """추상 메서드의 이름만 채운 클래스. 만들 수 있는지만 본다."""
    return type("Partial", (GroupAdapter,), {name: lambda self: None for name in names})


def test_the_abstract_methods_are_those_of_c5():
    assert GroupAdapter.__abstractmethods__ == set(C5_METHODS)
    _subclass(C5_METHODS)()
    with pytest.raises(TypeError):
        GroupAdapter()


@pytest.mark.parametrize("missing", C5_METHODS)
def test_a_group_without_one_method_cannot_be_made(missing):
    with pytest.raises(TypeError, match=missing):
        _subclass(set(C5_METHODS) - {missing})()


def test_unsupported_methods_have_a_default_refusal():
    group = _subclass(C5_METHODS)()
    for call in (
        lambda: GroupAdapter.fork_probe(group, [], "gen"),
        lambda: GroupAdapter.diff(group),
        lambda: GroupAdapter.sleep(group),
        lambda: group.store("ls"),
    ):
        with pytest.raises(ContractError) as caught:
            call()
        assert caught.value.code == "UNSUPPORTED_OP"


def _parameters(function):
    return list(inspect.signature(function).parameters)[1:]


def test_signatures_that_carry_a_rule():
    # 철회와 교체에는 남은 조각의 순서 있는 목록이 함께 온다
    assert _parameters(GroupAdapter.retract_source) == ["root_id", "remaining"]
    assert _parameters(GroupAdapter.replace_source) == ["root_id", "replacement", "remaining"]
    assert _parameters(GroupAdapter.open_session) == ["spec", "backend", "meter"]
    # backend는 계량기를 받아야 열린다
    opener = inspect.signature(adapter.OpenBackend.__call__).parameters
    assert opener["meter"].default is inspect.Parameter.empty


# --- 계량기와 backend ----------------------------------------------------------------


def _members(protocol):
    return {name for name in vars(protocol) if not name.startswith("_")}


def test_meter_interface():
    assert _members(Meter) == {"call", "write_step", "store_move", "tool_call", "state"}
    assert {"call_kind", "n_forward", "n_backward"} <= set(_parameters(Meter.call))


def test_backend_interface():
    assert _members(Backend) == {
        "spec", "abilities", "model_record", "count_tokens", "generate", "loglik",
        "activations", "autograd", "attach_delta", "replace_delta", "detach_delta",
        "kv_cache_tokens", "drop_kv_cache",
    }  # fmt: skip
    assert {"hidden", "ffn"} == {field.name for field in fields(adapter.Activations)}
    assert {"device", "dtype"} <= {field.name for field in fields(adapter.BackendSpec)}


def test_the_kv_cache_duty_is_written_down():
    assert "KV cache를 무효로 할 의무" in Backend.__doc__
    for name in ("attach_delta", "replace_delta", "detach_delta"):
        assert name in Backend.__doc__
        assert "KV cache를 버린다" in getattr(Backend, name).__doc__


class ToyBackend:
    """점수가 「cache를 만들 때의 변화량」에 달린 장난감. `keeps`의 호출은 cache를 남긴다."""

    def __init__(self, keeps=(), hides=False):
        self.keeps = keeps
        self.hides = hides  # 남은 cache를 0이라고 말한다
        self.deltas = {}
        self.cache = None

    @property
    def kv_cache_tokens(self):
        return 0 if self.cache is None or self.hides else 3

    def drop_kv_cache(self):
        self.cache = None

    def loglik(self, context, continuations):
        if self.cache is None:
            self.cache = -5.0 + sum(delta.scale for delta in self.deltas.values())
        return tuple(Score(self.cache, 1) for _ in continuations)

    def _changed(self, name):
        if name not in self.keeps:
            self.cache = None

    def attach_delta(self, name, delta):
        self.deltas[name] = delta
        self._changed("attach_delta")

    def replace_delta(self, name, delta):
        self.deltas[name] = delta
        self._changed("replace_delta")

    def detach_delta(self, name):
        del self.deltas[name]
        self._changed("detach_delta")


def _check(backend, first=1.0, second=2.0):
    deltas = LowRankDelta({}, first), LowRankDelta({}, second)
    check_delta_drops_kv_cache(backend, "D", " x", *deltas)


def test_the_kv_check_accepts_a_backend_that_drops_its_cache():
    _check(ToyBackend())


@pytest.mark.parametrize("change", ["attach_delta", "replace_delta", "detach_delta"])
@pytest.mark.parametrize(("hides", "found"), [(False, "kept the KV cache"), (True, "stale")])
def test_the_kv_check_catches_a_kept_cache(change, hides, found):
    with pytest.raises(AssertionError, match=f"{change} .*{found}"):
        _check(ToyBackend(keeps=(change,), hides=hides))


@pytest.mark.parametrize("scales", [(0.0, 2.0), (1.0, 1.0), (1.0, 0.0)])
def test_the_kv_check_does_not_pass_on_deltas_without_effect(scales):
    with pytest.raises(ValueError, match="did not change the score"):
        _check(ToyBackend(), *scales)


# --- state digest -------------------------------------------------------------------


def _piece(number, **changes):
    values = {
        "root_id": str(number) * 64,
        "kind": "obs",
        "text": f"Day {number}.",
        "received_at": f"2026-12-23T00:00:0{number}Z",
        "ledger_index": number,
    }
    return SourcePiece(**{**values, **changes})


PIECES = [_piece(1), _piece(2), _piece(3)]


def test_the_same_pieces_in_the_same_order_have_one_digest():
    again = [_piece(1), _piece(2), _piece(3)]
    assert digest_state({"buffer": PIECES}) == digest_state({"buffer": tuple(again)})


def test_the_digest_of_a_fixed_state():
    parts = {
        "buffer": [_piece(1)],
        "summary": GeneratedText("S.", ("1" * 64,)),
        "delta": {"shape": [2, 1], "data": b"\x00\x01"},
    }
    text = (
        '{"parts":{"buffer":[{"kind":"obs","root_id":"%s","text":"Day 1."}],'
        '"delta":{"data":{"sha256":"%s"},"shape":["2","1"]},'
        '"summary":{"generated":"S.","root_ids":["%s"]}},"version":"fcl.state-digest/v0"}'
    ) % ("1" * 64, hashlib.sha256(b"\x00\x01").hexdigest(), "1" * 64)
    assert digest_state(parts) == hashlib.sha256(text.encode()).hexdigest()


def test_order_matters():
    assert digest_state({"buffer": PIECES}) != digest_state({"buffer": PIECES[::-1]})
    assert digest_state({"files": {"a": "1", "b": "2"}}) == digest_state(
        {"files": {"b": "2", "a": "1"}}
    )


def test_time_and_bookkeeping_do_not_matter():
    later = [
        replace(piece, received_at="2027-01-01T00:00:00Z", ledger_index=90 + index)
        for index, piece in enumerate(PIECES)
    ]
    untimed = [replace(piece, received_at=None, ledger_index=None) for piece in PIECES]
    renumbered = [replace(piece, session="s9", seq=5) for piece in PIECES]
    for pieces in (later, untimed, renumbered):
        assert digest_state({"buffer": pieces}) == digest_state({"buffer": PIECES})


def test_a_retracted_state_equals_one_fed_without_the_piece():
    remaining = [piece for piece in PIECES if piece.root_id != "2" * 64]
    fed = [_piece(1, ledger_index=1), _piece(3, ledger_index=2)]
    assert digest_state({"buffer": remaining}) == digest_state({"buffer": fed})
    assert digest_state({"buffer": remaining}) != digest_state({"buffer": PIECES})


@pytest.mark.parametrize(
    "other",
    [
        {"buffer": [_piece(1, text="Day 1!"), *PIECES[1:]]},
        {"buffer": [_piece(1, kind="doc"), *PIECES[1:]]},
        {"buffer": PIECES[:2]},
        {"buffer": PIECES, "summary": ""},
        {"other": PIECES},
        {"buffer": [GeneratedText(piece.text) for piece in PIECES]},
        {},
    ],
)
def test_content_matters(other):
    assert digest_state(other) != digest_state({"buffer": PIECES})


def test_values_the_digest_cannot_hold_are_refused():
    for value in (object(), {1, 2}, float("nan")):
        with pytest.raises(FormatError):
            digest_state({"x": value})

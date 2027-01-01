"""군 어댑터의 자료형, 추상 클래스, backend의 의무, state digest의 규칙.

군이나 backend가 계약을 지키는지는 여기서 보지 않는다. 진짜 arm과 실제 가중치로 하는
시험이 따로 있다. 아래의 장난감 backend는 점검 함수가 위반을 잡는지만 본다.
"""

from __future__ import annotations

import hashlib
import inspect
import math
from dataclasses import fields, replace
from typing import get_args, get_type_hints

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
    arm_manifest_sha256,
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


def test_the_declared_budget_holds_a_fractional_wall_ms():
    budget = {**START["budget"], "calls": 3, "wall_ms": 1000.5}
    spec = SessionSpec(**Request("r", "session_start", {**START, "budget": budget}).payload)
    assert spec.budget == budget
    _, declared = get_args(get_type_hints(SessionSpec)["budget"])
    assert {type(value) for value in budget.values()} <= set(get_args(declared))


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
    "arm_manifest": "arm의 설정",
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
    assert _members(Meter) == {"call", "write_step", "store_move", "tool_call", "state", "tagged"}
    assert {"call_kind", "n_forward", "n_backward"} <= set(_parameters(Meter.call))


# 메서드 → (만드는 행, 그 docstring에 적혀 있어야 하는 이름)
METER_ROWS = {
    "call": (
        "call 행",
        ("tokens_in_uncached", "tokens_in_logical − tokens_cache_read", "probe", "origin",
         "요청한 모델", "응답한 모델", "context 한도", "ask_index"),
    ),
    "tool_call": (
        "call 행",
        ("call_kind는 tool", "token 칸은 0", "ext", "argument_bytes", "result_bytes", "denied",
         "도구 호출 수"),
    ),
    "state": (
        "state 행",
        ("state_bytes", "files", "index_items", "records", "summary_tokens", "store_bytes",
         "input_index", "root_id", "piece_id"),
    ),
    "store_move": ("store 행", ("source", "target", "moved_bytes", "wall_ms")),
    "write_step": ("write 행", ("call_kind", "train", "sleep", "steps")),
}


@pytest.mark.parametrize("method", METER_ROWS)
def test_every_meter_method_says_which_row_it_makes(method):
    row, names = METER_ROWS[method]
    doc = getattr(Meter, method).__doc__
    assert row in doc
    assert [name for name in names if name not in doc] == []


def test_the_store_and_write_rows_are_not_counted_as_model_work():
    for method in ("store_move", "write_step"):
        assert "「모델 연산 전체 수」" in getattr(Meter, method).__doc__
        assert "「답 생성 요청 수」" in getattr(Meter, method).__doc__


def test_the_meter_methods_keep_their_names_and_arguments():
    assert {name: _parameters(getattr(Meter, name)) for name in METER_ROWS} == {
        "call": [
            "call_kind", "tokens_in_logical", "tokens_out", "wall_ms", "tokens_cache_read",
            "n_forward", "n_backward", "tflop_est", "retry_index", "ask_index",
            "forward_context_tokens",
        ],
        "tool_call": ["tool", "argument_bytes", "result_bytes", "wall_ms", "denied"],
        "state": ["size"],
        "store_move": ["source", "target", "moved_bytes", "wall_ms"],
        "write_step": ["call_kind", "steps"],
    }  # fmt: skip


def test_backend_interface():
    assert _members(Backend) == {
        "spec", "abilities", "model_record", "model_max_context", "weights_origin",
        "stop_token_ids", "weights_sha256", "encode",
        "count_tokens", "generate", "loglik", "activations",
        "autograd", "attach_delta", "replace_delta", "detach_delta",
        "kv_cache_tokens", "drop_kv_cache",
    }  # fmt: skip
    assert {"hidden", "ffn"} == {field.name for field in fields(adapter.Activations)}
    assert {"device", "dtype"} <= {field.name for field in fields(adapter.BackendSpec)}
    flag = inspect.signature(Backend.generate).parameters["token_logprobs"]
    assert flag.kind == flag.KEYWORD_ONLY and flag.default is False


def test_the_backend_says_its_longest_input_and_where_its_weights_come_from():
    for name, kind in (("model_max_context", int), ("weights_origin", str)):
        attribute = vars(Backend)[name]
        assert isinstance(attribute, property) and attribute.fset is None  # 읽기 전용
        assert get_type_hints(attribute.fget)["return"] is kind
    assert "served W는 model_max_context보다 크지 않다" in Backend.model_max_context.__doc__
    assert "vocab.WEIGHTS_ORIGINS" in Backend.weights_origin.__doc__
    toy = ToyBackend()
    assert (toy.model_max_context, toy.weights_origin) == (8192, "random-init")
    for name in ("model_max_context", "weights_origin"):
        with pytest.raises(AttributeError):
            setattr(toy, name, None)


def test_the_backend_shows_its_tokens_its_stop_tokens_and_its_weights():
    encode = inspect.signature(Backend.encode).parameters
    assert list(encode)[1:] == ["text", "template"]
    assert encode["template"].kind is inspect.Parameter.KEYWORD_ONLY
    assert encode["template"].default is inspect.Parameter.empty  # 틀을 씌울지 꼭 말한다
    assert get_type_hints(Backend.encode)["return"] == tuple[int, ...]
    stop = vars(Backend)["stop_token_ids"]
    assert isinstance(stop, property) and stop.fset is None
    assert get_type_hints(stop.fget)["return"] == tuple[int, ...]
    assert get_type_hints(Backend.weights_sha256)["return"] is str
    assert "얹은 변화량은 들지 않는다" in Backend.weights_sha256.__doc__


def test_when_a_group_may_use_the_model_is_written_down():
    doc = GroupAdapter.__doc__
    allowed, elsewhere = doc.split("모델을 부를 수 있는 때.")[1].split("그 밖")
    for name in ("generate", "loglik", "activations", "autograd", "tool_call", "write_step",
                 "store_move", "feed_piece", "end_feed", "retract_source", "replace_source",
                 "sleep", "ask"):  # fmt: skip
        assert f"`{name}`" in allowed
    assert "`store`의 이동" in allowed and "`store`의 조회" in elsewhere
    for name in ("open_session", "save", "restore", "state_digest", "capabilities",
                 "arm_manifest", "diff"):  # fmt: skip
        assert f"`{name}`" in elsewhere
    assert "BAD_REQUEST" in elsewhere


def test_what_a_store_does_is_written_down():
    doc = " ".join(GroupAdapter.store.__doc__.split())
    for sentence in (
        "조회(`ls`, `show`)는 state를 바꾸지 않고 모델과 계량기를 쓰지 않는다",
        "모르는 id는 BAD_REQUEST(ContractError)다",
        "이미 그 층에 있는 항목의 이동은 예외가 아니다: 이동 행 없이 같은 state를 돌려준다",
        "층의 자리가 state digest에 드는지는 군이 정한다",
    ):
        assert sentence in doc


def test_which_end_feed_changes_nothing_is_written_down():
    doc = " ".join(GroupAdapter.end_feed.__doc__.split())
    for sentence in (
        "앞선 end_feed 뒤에 넣은 것이 없으면 state를 바꾸지 않는다",
        "새 조각 없이 칸을 넘기는 end_feed(누적 조각 수가 같은 다음 칸의 빈 투입)와, 투입을 끝낸 "
        "저장본을 복원한 뒤 넣거나 철회·교체한 것 없이 받는 end_feed는 state를 바꾸지 않는다. "
        "runtime이 앞뒤의 digest를 견준다.",
    ):
        assert sentence in doc


# --- arm의 설정 -----------------------------------------------------------------------

ARM = {
    "name": "rag",
    "max_new_tokens": 40,
    "search": {"k": 5, "threshold": 0.25, "rerank": False},
    "stop_rule": None,
    "layers": [3, 1],
}
# hash용 정규 JSON을 손으로 쓴 것: key는 정렬하고 빈칸이 없고 수는 십진 문자열이다
ARM_CANONICAL = (
    b'{"layers":["3","1"],"max_new_tokens":"40","name":"rag",'
    b'"search":{"k":"5","rerank":false,"threshold":"0.25"},"stop_rule":null}'
)


def test_the_arm_hash_is_the_sha256_of_the_canonical_settings():
    assert arm_manifest_sha256(ARM) == hashlib.sha256(ARM_CANONICAL).hexdigest()


def test_the_order_of_the_settings_does_not_change_the_arm_hash():
    turned = {name: ARM[name] for name in reversed(ARM)}
    turned["search"] = {name: ARM["search"][name] for name in reversed(ARM["search"])}
    assert list(turned) != list(ARM)
    assert arm_manifest_sha256(turned) == arm_manifest_sha256(ARM)


@pytest.mark.parametrize(
    "change",
    [
        {"max_new_tokens": 41},
        {"name": "rag2"},
        {"stop_rule": "eos-only"},
        {"search": {**ARM["search"], "k": 6}},
        {"search": {**ARM["search"], "rerank": True}},
        {"layers": [1, 3]},
        {"extra": None},
    ],
)
def test_one_changed_setting_changes_the_arm_hash(change):
    assert arm_manifest_sha256({**ARM, **change}) != arm_manifest_sha256(ARM)


def test_a_number_and_its_decimal_text_have_one_arm_hash():
    """hash용 정규 JSON은 수를 십진 문자열로 쓴다. 파일용 JSON의 hash라면 달랐을 것이다."""
    assert arm_manifest_sha256({**ARM, "max_new_tokens": "40"}) == arm_manifest_sha256(ARM)
    assert "40과\n    \"40\"의 hash가 같다" in arm_manifest_sha256.__doc__


@pytest.mark.parametrize(
    "settings",
    [
        None,
        [("name", "rag")],
        "rag",
        {},
        {**ARM, "threshold": math.nan},
        {**ARM, "search": {"threshold": math.nan}},
        {**ARM, "prefix": b"x"},
        {**ARM, "layers": [b"x"]},
        {**ARM, 1: "x"},
        {**ARM, "search": {1: "x"}},
        {**ARM, "layers": [{1: "x"}]},
    ],
)
def test_settings_the_arm_hash_cannot_hold_are_refused(settings):
    with pytest.raises(FormatError):
        arm_manifest_sha256(settings)


def test_what_belongs_to_the_arm_settings_is_written_down():
    doc = " ".join(GroupAdapter.arm_manifest.__doc__.split())
    for words in ("`open_session` 뒤에만", "답에 영향을 주는 설정 전부", "세션 동안 바뀌지 않는다",
                  "시각, 경로, 순번은 넣지 않는다", "canon.hash_obj", "십진 문자열"):  # fmt: skip
        assert words in doc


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
    def model_max_context(self):
        return 8192

    @property
    def weights_origin(self):
        return "random-init"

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


NOT_FINITE = [math.nan, math.inf, -math.inf]


def _checked_with(backend, first=1.0, second=2.0, tolerance=0.0):
    deltas = LowRankDelta({}, first), LowRankDelta({}, second)
    check_delta_drops_kv_cache(backend, "D", " x", *deltas, tolerance=tolerance)


@pytest.mark.parametrize("tolerance", NOT_FINITE)
def test_the_kv_check_does_not_pass_with_a_tolerance_that_is_not_finite(tolerance):
    hidden = ToyBackend(keeps=("attach_delta",), hides=True)
    for backend in (ToyBackend(), hidden):
        with pytest.raises(AssertionError, match="tolerance"):
            _checked_with(backend, tolerance=tolerance)


def test_the_kv_check_refuses_a_negative_tolerance():
    with pytest.raises(ValueError, match="tolerance"):
        _checked_with(ToyBackend(), tolerance=-1.0)


@pytest.mark.parametrize("scale", NOT_FINITE)
@pytest.mark.parametrize("which", ["first", "second"])
def test_the_kv_check_does_not_pass_with_a_delta_that_is_not_finite(scale, which):
    hidden = ToyBackend(keeps=("attach_delta", "replace_delta", "detach_delta"), hides=True)
    for backend in (ToyBackend(), hidden):
        with pytest.raises(AssertionError, match="scale"):
            _checked_with(backend, **{which: scale})


class BrokenScores(ToyBackend):
    """점수만 유한하지 않게 낸다. 변화량은 정상이다."""

    def __init__(self, value, **changes):
        super().__init__(**changes)
        self.value = value

    def loglik(self, context, continuations):
        super().loglik(context, continuations)
        return tuple(Score(self.value, 1) for _ in continuations)


@pytest.mark.parametrize("value", NOT_FINITE)
def test_the_kv_check_does_not_pass_on_scores_that_are_not_finite(value):
    for backend in (
        BrokenScores(value),
        BrokenScores(value, keeps=("attach_delta", "replace_delta", "detach_delta"), hides=True),
    ):
        with pytest.raises(AssertionError, match="score"):
            _checked_with(backend)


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
        '{"parts":{"map":{'
        '"buffer":[{"piece":{"kind":"obs","new_session":true,"root_id":"%s","text":"Day 1."}}],'
        '"delta":{"map":{"data":{"bytes":"%s"},"shape":["2","1"]}},'
        '"summary":{"generated":{"root_ids":["%s"],"text":"S."}}}},'
        '"version":"fcl.state-digest/v0"}'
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


def _in_sessions(*sessions):
    """조각 1, 2, …를 주어진 세션에 담는다."""
    return [_piece(number, session=name) for number, name in enumerate(sessions, start=1)]


def test_a_session_boundary_changes_the_digest():
    one = digest_state({"buffer": _in_sessions("s1", "s1")})
    two = digest_state({"buffer": _in_sessions("s1", "s2")})
    assert one != two
    # 세션의 이름만 바꾸면 같다
    assert digest_state({"buffer": _in_sessions("x", "x")}) == one
    assert digest_state({"buffer": _in_sessions("x", "y")}) == two


def test_a_session_starting_after_the_first_piece_changes_the_digest():
    """세 조각의 경계 모양 넷이 모두 다르다. 순번은 읽지 않으므로 철회로 생긴 빈 번호와 무관하다."""
    shapes = [("s1", "s1", "s1"), ("s1", "s2", "s2"), ("s1", "s1", "s2"), ("s1", "s2", "s3")]
    digests = {digest_state({"buffer": _in_sessions(*shape)}) for shape in shapes}
    assert len(digests) == len(shapes)
    numbered = [replace(piece, seq=number * 3) for number, piece in enumerate(PIECES)]
    assert digest_state({"buffer": numbered}) == digest_state({"buffer": PIECES})


def test_a_piece_without_a_session_does_not_hide_a_boundary():
    """사용자가 바로 넣은 글은 세션이 없다. 그 앞뒤의 세션이 같은지 다른지는 남아야 한다."""

    def around(before, after):
        return digest_state({"buffer": _in_sessions(before, None, after)})

    assert around("s1", "s1") != around("s1", "s2")
    assert around("x", "x") == around("s1", "s1")
    assert around("x", "y") == around("s1", "s2")


def test_the_boundary_is_read_through_nested_lists_and_entries():
    """조각을 묶음이나 항목에 담아도 앞 조각과의 경계는 읽는다."""

    def chunks(*sessions):
        first, second, third = _in_sessions(*sessions)
        return {"chunks": [[first, second], [third]]}

    def entries(*sessions):
        return {"entries": [{"piece": piece, "uses": "0"} for piece in _in_sessions(*sessions)]}

    assert digest_state(chunks("s1", "s1", "s1")) != digest_state(chunks("s1", "s1", "s2"))
    assert digest_state(entries("s1", "s1", "s1")) != digest_state(entries("s1", "s1", "s2"))


def test_the_order_of_a_mapping_does_not_move_a_boundary():
    first, second = _in_sessions("s1", "s2")
    assert digest_state({"a": [first], "b": [second]}) == digest_state(
        {"b": [second], "a": [first]}
    )
    assert digest_state({"e": [{"x": first, "y": second}]}) == digest_state(
        {"e": [{"y": second, "x": first}]}
    )


@pytest.mark.parametrize(
    ("special", "plain"),
    [
        (b"ab", {"sha256": hashlib.sha256(b"ab").hexdigest()}),
        (b"ab", {"bytes": hashlib.sha256(b"ab").hexdigest()}),
        (GeneratedText("S.", ("r1",)), {"generated": "S.", "root_ids": ["r1"]}),
        (GeneratedText("S.", ("r1",)), {"generated": {"text": "S.", "root_ids": ["r1"]}}),
        (
            _piece(1),
            {"root_id": "1" * 64, "kind": "obs", "text": "Day 1."},
        ),
        (
            _piece(1),
            {"piece": {"root_id": "1" * 64, "kind": "obs", "text": "Day 1.", "new_session": True}},
        ),
    ],
)
def test_a_plain_mapping_cannot_pose_as_a_special_value(special, plain):
    assert digest_state({"x": special}) != digest_state({"x": plain})
    assert digest_state({"x": [special]}) != digest_state({"x": [plain]})


def test_values_the_digest_cannot_hold_are_refused():
    for value in (object(), {1, 2}, float("nan")):
        with pytest.raises(FormatError):
            digest_state({"x": value})

"""session 프로토콜: 봉투, op마다의 형식, 상태 전이표. 기대값은 docs/22 C2와 작업 명세의 것이다."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import fields

import pytest

from fcl.contracts import protocol, scoring, vocab
from fcl.contracts.budget import Budget
from fcl.contracts.canon import compile_schema
from fcl.contracts.errors import ContractError, FormatError
from fcl.contracts.files import Piece, Question
from fcl.contracts.protocol import Request, Response, decode_line, encode_line, next_state

H = "a" * 64
# 셸의 sha256sum으로 따로 계산한 root ID: 정규 JSON {"piece_id", "text"}
ROOT_P1 = "9f5d067192f23cc14a09fc685d21bc53fbf79d10abc62f2da7db5b4a013df92b"  # p1의 PIECE
ROOT_TYPED = "c01afff0e5f4de52f89c680b3b4c6d4e648c93c3ffa9c0c3652ac3d8f715fa9b"  # "It froze."
REVISION = "0123456789abcdef0123456789abcdef01234567"
BASE = "local:HuggingFaceTB/SmolLM2-135M-Instruct"
MODEL = {
    "id": "HuggingFaceTB/SmolLM2-135M-Instruct",
    "revision": REVISION,
    "files": {"model.safetensors": H},
    "tokenizer_sha256": H,
    "chat_template_sha256": None,
}
PLACEMENT = {"device": "cpu", "dtype": "float32", "served_w": 8192}
SIZE = {
    "state_bytes": 10, "files": 0, "index_items": 0, "records": 0, "summary_tokens": 0,
    "store_bytes": None,
}  # fmt: skip
CHANGE = {"state_digest": H, "state_size": SIZE, "trace": None}
PIECE = {"kind": "obs", "text": "Dorn is a keeper.", "session": "s1", "seq": 1, "piece_id": "p1"}
OPTIONS = ["glowed", "froze", "sank", "rang", "not stated"]
ANSWER = {
    "raw_text": "Answer: froze",
    "answer_line": "froze",
    "response_kind": "answer",
    "retry_texts": [],
    "trace": {"calls": 1},
    "logprobs_by_option": None,
    "ask_back_struct": None,
}
BATCH = {
    "questions": [{"item_id": "q1", "question": "Which?"}, {"item_id": "q2", "question": "Who?"}],
    "mode": "gen",
}
ANSWERS = {"answers": [{"item_id": "q1", **ANSWER}, {"item_id": "q2", **ANSWER}]}
START = {
    "group": "transformer",
    "base": BASE,
    "arm": "ctx-full",
    "state_dir": "/tmp/state",
    "run_dir": "/tmp/run",
    **PLACEMENT,
    "seeds": {
        "world_seed": 7, "init_seed": None, "order_seed": None, "sample_seed": None,
        "harness_seed": 1,
    },
    "budget": {
        "calls": 100, "tokens_in": None, "tokens_out": None, "state_bytes": None,
        "tool_calls": 0, "wall_ms": 1000.5,
    },
}  # fmt: skip
# op → (payload, data)
EXAMPLES = {
    "models_check": (
        {"base": BASE},
        {"model": MODEL, **PLACEMENT, "model_max_context": 8192, "abilities": ["generate"]},
    ),
    "session_start": (
        START,
        {
            "pid": 12, "run_id": "run-1", "group": "transformer", "arm": "ctx-full",
            "model": MODEL, "checkpoint_sha256": None, **PLACEMENT, "capabilities": [],
            "arm_manifest_sha256": H, "state_digest": H,
        },
    ),
    "experience_add": (
        {"pieces": [PIECE, {"kind": "user-answer", "text": "It froze."}]},
        {
            "pieces": [{"root_id": ROOT_P1, "trace": None}, {"root_id": ROOT_TYPED, "trace": None}],
            "state_size": SIZE,
        },
    ),
    "end_feed": ({}, CHANGE),
    "ask": ({"item_id": "q1", "question": "Which?", "mode": "gen"}, ANSWER),
    "task_batch": (BATCH, ANSWERS),
    "status": (
        {},
        {
            "pid": 12,
            "state": "feed_open",
            "session": {
                "run_id": "run-1", "group": "transformer", "arm": "base", "capabilities": [],
                "pieces": 3, "state_digest": H,
            },
        },
    ),
    "save": ({"snapshot": "end"}, {"snapshot": "end", "state_digest": H, "bundle_sha256": H}),
    "restore": ({}, {"snapshot": "end", "pieces": 3, **CHANGE}),
    "source_retract": ({"root_id": H}, {"retracted_root_id": H, "pieces": 2, **CHANGE}),
    "source_replace": (
        {"root_id": H, "text": "Dorn is a miller."},
        {"retracted_root_id": H, "root_id": "b" * 64, "pieces": 3, **CHANGE},
    ),
    "shutdown": ({}, {}),
    "diff": ({}, {"changes": {"layers": {}}}),
    "fork_probe": (BATCH, ANSWERS),
    "sleep": ({}, CHANGE),
    "store": ({"action": "ls"}, {"items": [{"id": "e1"}], "state_size": SIZE, "trace": None}),
}  # fmt: skip
STATE_OPS = {"experience_add", "source_retract", "source_replace", "sleep", "store", "restore"}
CAPABILITY_OPS = {"diff", "fork_probe", "sleep", "store"}


def _payload(op, **changes):
    return {**EXAMPLES[op][0], **changes}


def _refused(call, code="BAD_REQUEST"):
    with pytest.raises(ContractError) as caught:
        call()
    assert caught.value.code == code


# --- 봉투와 줄 ----------------------------------------------------------------------


def test_the_ops_are_the_agreed_ones():
    required = {
        "models_check", "session_start", "experience_add", "end_feed", "ask", "task_batch",
        "status", "save", "restore", "source_retract", "source_replace", "shutdown",
    }  # fmt: skip
    assert set(protocol.OPS) == required | CAPABILITY_OPS == set(EXAMPLES)
    assert {name for name, op in protocol.OPS.items() if op.capability} == CAPABILITY_OPS
    assert all(protocol.OPS[name].capability == name for name in CAPABILITY_OPS)


@pytest.mark.parametrize("op", EXAMPLES)
def test_a_request_and_its_response_cross_the_wire(op):
    payload, data = EXAMPLES[op]
    line = encode_line(Request("r-1", op, payload))
    assert line.count(b"\n") == 1 and line.endswith(b"\n")
    assert json.loads(line) == {"req_id": "r-1", "op": op, "payload": payload}
    request = Request.from_record(decode_line(line))
    assert request == Request("r-1", op, payload)

    usage = {
        "calls": 1, "tokens_in": 9, "tokens_out": 2, "state_bytes": 0, "tool_calls": 0,
        "wall_ms": 1.5,
    }  # fmt: skip
    line = encode_line(Response("r-1", op, data, usage))
    assert json.loads(line) == {
        "req_id": "r-1", "ok": True, "data": data, "usage": usage, "error": None
    }  # fmt: skip
    assert Response.from_record(decode_line(line), request).data == data


def test_an_error_response():
    request = Request("r-1", "end_feed", {})
    error = ContractError("FEED_CLOSED", "the feed is closed")
    line = encode_line(Response("r-1", "end_feed", error=error))
    assert json.loads(line) == {
        "req_id": "r-1",
        "ok": False,
        "data": None,
        "usage": None,
        "error": {"code": "FEED_CLOSED", "message": "the feed is closed"},
    }
    response = Response.from_record(decode_line(line), request)
    assert not response.ok
    assert (response.error.code, response.error.message) == ("FEED_CLOSED", "the feed is closed")


@pytest.mark.parametrize(
    "record",
    [
        {"req_id": "r", "op": "status"},
        {"req_id": "r", "op": "status", "payload": {}, "extra": 1},
        {"req_id": "", "op": "status", "payload": {}},
        {"req_id": 1, "op": "status", "payload": {}},
        {"req_id": None, "op": "status", "payload": {}},
        {"req_id": "r", "op": "status", "payload": None},
        {"req_id": "r", "op": "status", "payload": []},
        {"req_id": "r", "op": 3, "payload": {}},
        [],
        None,
    ],
)
def test_a_malformed_request_is_refused(record):
    _refused(lambda: Request.from_record(record))


def test_an_unknown_op_is_unsupported():
    _refused(lambda: Request("r", "session_stop", {}), "UNSUPPORTED_OP")


GOOD = {"req_id": "r", "ok": True, "data": {}, "usage": None, "error": None}
ERROR = {"code": "INTERNAL", "message": "x"}


@pytest.mark.parametrize(
    "change",
    [
        {"extra": 1},
        {"ok": False},
        {"data": None},
        {"error": ERROR},
        {"error": ERROR, "ok": False},  # data와 error가 함께 있다
        {"error": ERROR, "data": None},  # ok가 참이다
        {"error": {"code": "NOPE", "message": "x"}, "ok": False, "data": None},
        {"error": {"code": "INTERNAL"}, "ok": False, "data": None},
        {"error": {**ERROR, "path": "x"}, "ok": False, "data": None},
        {"usage": {"calls": 1}},
        {"req_id": None},
        {"req_id": "other"},
        {"data": {"oracle_dir": "x"}},
    ],
)
def test_a_malformed_response_is_refused(change):
    request = Request("r", "shutdown", {})
    Response.from_record(GOOD, request)
    _refused(lambda: Response.from_record({**GOOD, **change}, request))


def test_an_unreadable_request_is_answered_without_an_id():
    request = Request("r", "shutdown", {})
    line = encode_line(Response(None, None, error=FormatError("not valid JSON")))
    assert Response.from_record(decode_line(line), request).error.code == "BAD_REQUEST"


@pytest.mark.parametrize("text", ["two\nlines", "\u2028\u2029\x85\r", "눈이 왔다"])
def test_any_text_stays_on_one_line(text):
    request = Request("r", "experience_add", {"pieces": [{"kind": "obs", "text": text}]})
    line = encode_line(request)
    assert line.index(b"\n") == len(line) - 1
    assert Request.from_record(decode_line(line)) == request


@pytest.mark.parametrize(
    "line",
    [
        b"",
        b"\n",
        b"{}\n{}\n",
        b'{"a":\n1}\n',
        b'{"a": 1, "a": 2}\n',
        b'{"a": NaN}\n',
        b'{"a": 1e999}\n',
        b'{"a": "\\ud800"}\n',
        b'"\xff"\n',
        b"[" * 100_000,
    ],
)
def test_a_line_that_is_not_one_json_value_is_refused(line):
    _refused(lambda: decode_line(line))


def test_the_id_of_a_malformed_request():
    assert protocol.req_id_of({"req_id": "r-1", "op": "nope", "x": 1}) == "r-1"
    for record in ({"req_id": 3}, {"req_id": "a\nb"}, {}, [], None, "r-1"):
        assert protocol.req_id_of(record) is None


# --- payload와 data의 형식 -----------------------------------------------------------


@pytest.mark.parametrize("op", EXAMPLES)
def test_a_payload_takes_only_the_agreed_keys(op):
    for key in ("oracle_dir", "oracle", "gold", "extra"):
        _refused(lambda key=key: Request("r", op, _payload(op, **{key: "x"})))
    for key in protocol.OPS[op].payload["required"]:
        payload = _payload(op)
        del payload[key]
        _refused(lambda payload=payload: Request("r", op, payload))


@pytest.mark.parametrize("op", EXAMPLES)
def test_data_takes_only_the_agreed_keys(op):
    data = EXAMPLES[op][1]
    _refused(lambda: Response("r", op, {**data, "extra": 1}))
    for key in protocol.OPS[op].data["required"]:
        _refused(
            lambda key=key: Response("r", op, {k: v for k, v in data.items() if k != key})
        )


def _schemas(schema):
    """schema 안의 모든 하위 schema."""
    if isinstance(schema, Mapping):
        yield schema
        for value in schema.values():
            yield from _schemas(value)
    elif isinstance(schema, list):
        for value in schema:
            yield from _schemas(value)


def test_no_payload_has_a_place_for_the_oracle():
    word = re.compile(r"oracle|gold|label|evidence|truth|solution|world_dir|eval")
    names = set()
    for op in protocol.OPS.values():
        for schema in _schemas(op.payload):
            if schema.get("type") == "object":
                assert schema["additionalProperties"] is False
                names |= set(schema["properties"])
    assert {"state_dir", "run_dir", "question", "root_id"} <= names  # 훑기가 안쪽까지 간다
    assert [name for name in names if word.search(name)] == []


def test_nested_keys_are_closed_too():
    piece = {**PIECE, "oracle_dir": "x"}
    _refused(lambda: Request("r", "experience_add", {"pieces": [piece]}))
    question = {"item_id": "q1", "question": "Which?", "gold": "froze"}
    _refused(lambda: Request("r", "task_batch", {**BATCH, "questions": [question]}))
    seeds = {**START["seeds"], "oracle_seed": 1}
    _refused(lambda: Request("r", "session_start", {**START, "seeds": seeds}))


def test_only_state_changing_ops_and_end_feed_take_reopen():
    for op in EXAMPLES:
        payload = _payload(op, reopen=True)
        if op in STATE_OPS | {"end_feed"}:
            Request("r", op, payload)
        else:
            _refused(lambda op=op, payload=payload: Request("r", op, payload))


def test_end_feed_takes_reopen_and_nothing_else():
    for payload in ({}, {"reopen": True}, {"reopen": False}):
        line = encode_line(Request("r", "end_feed", payload))
        assert Request.from_record(decode_line(line)).payload == payload
    for payload in (
        {"reopen": None}, {"reopen": 1}, {"reopen": "true"}, {"tier": "near"},
        {"reopen": True, "tier": "near"}, {"reopen": True, "pieces": []},
    ):  # fmt: skip
        _refused(lambda payload=payload: Request("r", "end_feed", payload))


def test_learner_records_fit_the_payloads():
    piece = Piece("s1", 2, "p2", "It rang.").to_record()
    Request("r", "experience_add", {"pieces": [{**piece, "kind": "doc"}]})
    gen = Question("q1", "Which?").to_record()
    choice = Question("q1", "Which?", tuple(OPTIONS)).to_record()
    Request("r", "task_batch", {"questions": [gen], "mode": "gen"})
    Request("r", "task_batch", {"questions": [choice], "mode": "choice-pmi"})


@pytest.mark.parametrize(
    "piece",
    [
        {"kind": "obs", "text": ""},
        {"kind": "generated", "text": "x"},
        {"kind": "obs", "text": "x", "piece_id": "p1"},
        {"kind": "obs", "text": "x", "session": "s1", "seq": 1},
        {**PIECE, "seq": 0},
    ],
)
def test_a_malformed_piece_is_refused(piece):
    _refused(lambda: Request("r", "experience_add", {"pieces": [piece]}))


@pytest.mark.parametrize(
    "change",
    [
        {"group": "Transformer"},
        {"base": "HuggingFaceTB/SmolLM2-135M-Instruct"},
        {"base": "product:claude"},
        {"base": BASE + "@main"},
        {"base": "local:/models/x"},
        {"device": "gpu"},
        {"dtype": "int8"},
        {"served_w": 0},
        {"seeds": {**START["seeds"], "harness_seed": None}},
        {"budget": {**START["budget"], "calls": -1}},
        {"budget": {**START["budget"], "calls": 1.5}},
        {"run_dir": ""},
        {"checkpoint": ""},
    ],
)
def test_a_malformed_session_start_is_refused(change):
    _refused(lambda: Request("r", "session_start", {**START, **change}))


def test_session_start_options():
    for change in (
        {"base": f"{BASE}@{REVISION}"},
        {"checkpoint": None},
        {"checkpoint": "/tmp/outer.safetensors"},
        {"device": "cuda:1", "dtype": "bfloat16"},
        {"group": "no-such-group", "arm": "oracle-ctx+k"},  # 있는 이름인지는 등록표가 본다
    ):
        Request("r", "session_start", {**START, **change})


@pytest.mark.parametrize(
    "base",
    [BASE, f"{BASE}@{REVISION}", BASE + "@main", "local:x", "local:a.b/c", "local:Qwen/Qwen3-1.7B"],
)
def test_the_base_format_is_that_of_the_run_manifest(base):
    from fcl.runtime.manifest import ManifestError, select_flags

    def accepted(call):
        try:
            call()
        except (ContractError, ManifestError):
            return False
        return True

    assert accepted(lambda: Request("r", "models_check", {"base": base})) == accepted(
        lambda: select_flags(["--base", base])
    )


@pytest.mark.parametrize(
    ("mode", "options", "good"),
    [
        ("gen", None, True),
        ("gen", OPTIONS, False),
        ("choice-gen", OPTIONS, True),
        ("choice-pmi", OPTIONS, True),
        ("choice-pmi", None, False),
        ("choice-gen", OPTIONS[:4], False),
        ("choice-gen", OPTIONS[::-1], False),
        ("choice", OPTIONS, False),
    ],
)
def test_options_go_with_the_choice_modes(mode, options, good):
    question = {"item_id": "q1", "question": "Which?"} | ({"options": options} if options else {})
    calls = [
        lambda: Request("r", "ask", {**question, "mode": mode}),
        lambda: Request("r", "task_batch", {"questions": [question], "mode": mode}),
        lambda: Request("r", "fork_probe", {"questions": [question], "mode": mode}),
    ]
    for call in calls:
        call() if good else _refused(call)


def test_an_item_is_asked_once_per_batch():
    questions = [BATCH["questions"][0]] * 2
    _refused(lambda: Request("r", "task_batch", {"questions": questions, "mode": "gen"}))


def test_store_actions():
    for action in ("show", "offload", "load"):
        Request("r", "store", {"action": action, "item_id": "e1"})
        _refused(lambda action=action: Request("r", "store", {"action": action}))
    _refused(lambda: Request("r", "store", {"action": "ls", "item_id": "e1"}))
    _refused(lambda: Request("r", "store", {"action": "delete", "item_id": "e1"}))


# --- 답 ---------------------------------------------------------------------------

SCORES = [
    {"option_index": i, "ll_cond_sum": -3.5, "ll_prior_sum": -7, "n_tokens": 2} for i in range(5)
]
ASK_BACK = {"kind": "estimate", "nearest_name": "Torvane", "value": "ochre"}


def _with(index, **changes):
    return [*SCORES[:index], {**SCORES[index], **changes}, *SCORES[index + 1 :]]


def _answer_calls(**changes):
    """같은 답을 ask, task_batch, fork_probe의 응답에 넣는다."""
    answer = {**ANSWER, **changes}
    yield lambda: Response("r", "ask", answer)
    for op in ("task_batch", "fork_probe"):
        yield lambda op=op: Response("r", op, {"answers": [{"item_id": "q1", **answer}]})


@pytest.mark.parametrize(
    "changes",
    [
        {"logprobs_by_option": SCORES, "raw_text": ""},
        {"logprobs_by_option": _with(0, n_tokens=2**53, ll_cond_sum=-(10**300))},
        {"ask_back_struct": ASK_BACK},
        {"ask_back_struct": {"kind": "clean", "nearest_name": None, "value": None}},
        {"ask_back_struct": {**ASK_BACK, "kind": "askback"}},
        {"retry_texts": ["Answer: froze"], "raw_text": "well"},
        {"response_kind": "unavailable", "raw_text": "", "answer_line": None},
    ],
)
def test_answer_shapes(changes):
    for call in _answer_calls(**changes):
        call()


def test_the_two_optional_fields_can_be_left_out():
    bare = {k: v for k, v in ANSWER.items() if k not in ("logprobs_by_option", "ask_back_struct")}
    Response("r", "ask", bare)
    Response("r", "task_batch", {"answers": [{"item_id": "q1", **bare}]})


@pytest.mark.parametrize(
    "changes",
    [
        {"logprobs_by_option": []},
        {"logprobs_by_option": SCORES[:4]},
        {"logprobs_by_option": [*SCORES, SCORES[0]]},
        {"logprobs_by_option": _with(4, option_index=0)},
        {"logprobs_by_option": _with(4, option_index=5)},
        {"logprobs_by_option": _with(0, option_index="0")},
        {"logprobs_by_option": _with(0, ll_cond_sum=None)},
        {"logprobs_by_option": _with(0, ll_prior_sum="-1")},
        {"logprobs_by_option": _with(0, n_tokens=0)},
        {"logprobs_by_option": _with(0, n_tokens=1.5)},
        {"logprobs_by_option": _with(0, ll_cond_sum=-(10**400))},
        {"logprobs_by_option": _with(0, ll_prior_sum=10**400)},
        {"logprobs_by_option": _with(0, ll_cond_sum=True)},
        {"logprobs_by_option": _with(0, n_tokens=10**400)},
        {"logprobs_by_option": _with(0, n_tokens=2**53 + 1)},
        {"logprobs_by_option": _with(0, n_tokens=True)},
        {"logprobs_by_option": _with(0, option_index=False)},
        {"logprobs_by_option": _with(0, text="froze")},
        {"logprobs_by_option": [{k: v for k, v in s.items() if k != "n_tokens"} for s in SCORES]},
        {"logprobs_by_option": {"0": SCORES[0]}},
        {"ask_back_struct": {**ASK_BACK, "kind": "hold"}},
        {"ask_back_struct": {**ASK_BACK, "kind": None}},
        {"ask_back_struct": {**ASK_BACK, "nearest_name": 3}},
        {"ask_back_struct": {**ASK_BACK, "value": ["ochre"]}},
        {"ask_back_struct": {**ASK_BACK, "question": "Who?"}},
        {"ask_back_struct": {"kind": "clean"}},
        {"ask_back_struct": "clean"},
        {"response_kind": "correct"},
        {"response_kind": "unavailable"},  # 답이 있는데 불가
        {"raw_text": None},
        {"retry_texts": ["a", "b"]},
        {"retry_texts": None},
    ],
)
def test_a_malformed_answer_is_refused(changes):
    for call in _answer_calls(**changes):
        _refused(call)


def test_answers_follow_the_questions():
    request = Request("r", "task_batch", BATCH)
    for answers in (ANSWERS["answers"][::-1], ANSWERS["answers"][:1]):
        record = Response("r", "task_batch", {"answers": answers}).to_record()
        _refused(lambda record=record: Response.from_record(record, request))


def test_option_scores_come_only_in_the_likelihood_mode():
    record = Response("r", "ask", {**ANSWER, "logprobs_by_option": SCORES}).to_record()
    question = {"item_id": "q1", "question": "Which?"}
    gen = Request("r", "ask", {**question, "mode": "gen"})
    choice = Request("r", "ask", {**question, "mode": "choice-gen", "options": OPTIONS})
    pmi = Request("r", "ask", {**question, "mode": "choice-pmi", "options": OPTIONS})
    _refused(lambda: Response.from_record(record, gen))
    _refused(lambda: Response.from_record(record, choice))
    assert Response.from_record(record, pmi).ok


# --- 요청과 응답의 불변 -----------------------------------------------------------------


def test_a_sent_request_does_not_follow_later_changes_of_the_payload():
    ask = {"item_id": "q1", "question": "Which?", "mode": "choice-gen", "options": list(OPTIONS)}
    piece = dict(PIECE)
    feed = {"pieces": [piece]}
    question = {"item_id": "q1", "question": "Which?"}
    batch = {"questions": [question], "mode": "gen"}
    start = {**START, "seeds": dict(START["seeds"]), "budget": dict(START["budget"])}
    requests = [
        Request("r", "ask", ask),
        Request("r", "experience_add", feed),
        Request("r", "task_batch", batch),
        Request("r", "session_start", start),
    ]
    lines = [encode_line(request) for request in requests]
    ask["gold"] = "froze"
    ask["options"].reverse()
    piece["context"] = "c1"
    piece["schema_case"] = "form"
    feed["pieces"].append({"kind": "obs", "text": "extra"})
    question["gold"] = "froze"
    batch["questions"].append({"item_id": "q2", "question": "Who?"})
    start["seeds"]["oracle_seed"] = 1
    start["budget"]["usd"] = 1
    assert [encode_line(request) for request in requests] == lines
    for line in lines:
        assert b"gold" not in line and b"context" not in line and b"schema_case" not in line


def test_a_sent_response_does_not_follow_later_changes():
    trace = {"calls": [1]}
    data = {"pieces": [{"root_id": ROOT_P1, "trace": trace}], "state_size": dict(SIZE)}
    usage = {
        "calls": 1, "tokens_in": 9, "tokens_out": 2, "state_bytes": 0, "tool_calls": 0,
        "wall_ms": 1.5,
    }  # fmt: skip
    response = Response("r", "experience_add", data, usage)
    line = encode_line(response)
    trace["calls"].append(2)
    trace["gold"] = "froze"
    data["pieces"].append({"root_id": H, "trace": None})
    data["state_size"]["state_bytes"] = 99
    usage["calls"] = 7
    assert encode_line(response) == line


@pytest.mark.parametrize(
    ("op", "change"),
    [
        ("ask", lambda payload: payload.update(gold="froze")),
        ("ask", lambda payload: payload["options"].reverse()),
        ("experience_add", lambda payload: payload["pieces"][0].update(context="c1")),
        ("experience_add", lambda payload: payload["pieces"][0].update(schema_case="form")),
        ("experience_add", lambda payload: payload.update(oracle_dir="x")),
        ("task_batch", lambda payload: payload["questions"][1].update(gold="froze")),
        ("session_start", lambda payload: payload["seeds"].update(oracle_seed=1)),
        ("store", lambda payload: payload.update(item_id="e1")),
    ],
)
def test_a_key_put_into_the_request_object_is_refused_at_send(op, change):
    payload = json.loads(json.dumps(EXAMPLES[op][0]))
    if op == "ask":
        payload |= {"mode": "choice-gen", "options": list(OPTIONS)}
    request = Request("r", op, payload)
    encode_line(request)
    change(request.payload)
    _refused(lambda: encode_line(request))


@pytest.mark.parametrize(
    "change",
    [
        lambda response: response.data.update(oracle_dir="x"),
        lambda response: response.data.pop("state_size"),
        lambda response: response.data["pieces"][0].update(gold="froze"),
        lambda response: response.usage.update(usd=1),
    ],
)
def test_a_key_put_into_the_response_object_is_refused_at_send(change):
    usage = {
        "calls": 1, "tokens_in": 9, "tokens_out": 2, "state_bytes": 0, "tool_calls": 0,
        "wall_ms": 1.5,
    }  # fmt: skip
    data = {"pieces": [{"root_id": ROOT_P1, "trace": None}], "state_size": dict(SIZE)}
    response = Response("r", "experience_add", data, usage)
    encode_line(response)
    change(response)
    _refused(lambda: encode_line(response))


def test_a_value_that_cannot_be_sent_is_refused_when_the_message_is_made():
    for trace in ({"when": object()}, {"score": float("nan")}):
        _refused(lambda trace=trace: Response("r", "ask", {**ANSWER, "trace": trace}))


# --- 응답과 요청의 대조 -----------------------------------------------------------------


def _pmi_request(op):
    question = {"item_id": "q1", "question": "Which?", "options": OPTIONS}
    if op == "ask":
        return Request("r", "ask", {**question, "mode": "choice-pmi"})
    return Request("r", op, {"questions": [question], "mode": "choice-pmi"})


def _pmi_response(op, request, **changes):
    answer = {**ANSWER, "logprobs_by_option": SCORES, **changes}
    answer = {key: value for key, value in answer.items() if value is not Ellipsis}
    data = answer if op == "ask" else {"answers": [{"item_id": "q1", **answer}]}
    return Response.from_record(Response("r", op, data).to_record(), request)


@pytest.mark.parametrize("op", ["ask", "task_batch", "fork_probe"])
@pytest.mark.parametrize("kind", ["answer", "hold"])
def test_the_likelihood_mode_needs_option_scores(op, kind):
    request = _pmi_request(op)
    assert _pmi_response(op, request, response_kind=kind).ok
    for missing in (None, Ellipsis):  # null이거나 key가 없거나
        _refused(
            lambda missing=missing: _pmi_response(
                op, request, response_kind=kind, logprobs_by_option=missing
            )
        )


@pytest.mark.parametrize("op", ["ask", "task_batch", "fork_probe"])
def test_an_unavailable_answer_needs_no_option_scores(op):
    request = _pmi_request(op)
    changes = {"response_kind": "unavailable", "raw_text": "", "answer_line": None}
    assert _pmi_response(op, request, logprobs_by_option=None, **changes).ok


@pytest.mark.parametrize("op", ["ask", "task_batch", "fork_probe"])
@pytest.mark.parametrize("change", [{"ll_cond_sum": -(10**400)}, {"n_tokens": 10**400}])
def test_a_score_out_of_range_is_refused_when_the_reply_is_read(op, change):
    request = _pmi_request(op)
    record = Response("r", op, _pmi_response(op, request).data).to_record()
    answer = record["data"] if op == "ask" else record["data"]["answers"][0]
    answer["logprobs_by_option"][0].update(change)
    _refused(lambda: Response.from_record(record, request))


def test_one_function_checks_the_option_scores_everywhere(monkeypatch):
    prediction = {
        "item_id": "q1", "tier": "in", "raw_text": "", "retry_texts": [],
        "response_kind": "answer", "logprobs_by_option": SCORES, "ask_back_struct": None,
    }  # fmt: skip
    calls = [
        *_answer_calls(logprobs_by_option=SCORES),
        lambda: scoring.Prediction.from_record(prediction),
        lambda: scoring.choice_pmi_scores(SCORES),
    ]
    seen = []
    monkeypatch.setattr(vocab, "check_option_scores", seen.append)
    for count, call in enumerate(calls, start=1):
        call()
        assert seen == [SCORES] * count


def _reply(op, payload, **changes):
    """payload의 요청에, EXAMPLES의 data를 바꾼 것으로 답한다."""
    record = Response("r", op, {**EXAMPLES[op][1], **changes}).to_record()
    return Response.from_record(record, Request("r", op, payload))


@pytest.mark.parametrize("op", ["save", "restore"])
def test_the_answer_names_the_snapshot_that_was_asked_for(op):
    assert _reply(op, {"snapshot": "s1"}, snapshot="s1").ok
    _refused(lambda: _reply(op, {"snapshot": "s1"}, snapshot="s2"))
    assert _reply(op, {}, snapshot="s2").ok  # 이름을 runtime이 정한다


def test_the_checked_model_is_the_one_asked_for():
    other = {**MODEL, "revision": "f" * 40}
    pinned = {"base": f"{BASE}@{REVISION}"}
    assert _reply("models_check", pinned, model=MODEL).ok
    _refused(lambda: _reply("models_check", pinned, model=other))
    assert _reply("models_check", {"base": BASE}, model=other).ok  # revision을 고정하지 않았다
    for model_id in ("HuggingFaceTB/SmolLM2-360M-Instruct", "x/SmolLM2-135M-Instruct"):
        model = {**MODEL, "id": model_id}
        _refused(lambda model=model: _reply("models_check", pinned, model=model))
        _refused(lambda model=model: _reply("models_check", {"base": BASE}, model=model))


def test_the_results_of_a_feed_follow_the_pieces():
    request = Request("r", "experience_add", EXAMPLES["experience_add"][0])

    def answer(*roots):
        data = {
            "pieces": [{"root_id": root, "trace": None} for root in roots],
            "state_size": SIZE,
        }
        return Response.from_record(Response("r", "experience_add", data).to_record(), request)

    assert answer(ROOT_P1, ROOT_TYPED).ok
    for roots in ((ROOT_P1,), (ROOT_TYPED, ROOT_P1), (ROOT_P1, ROOT_P1), (ROOT_P1, H)):
        _refused(lambda roots=roots: answer(*roots))
    _refused(lambda: answer(ROOT_P1, ROOT_TYPED, ROOT_TYPED))


@pytest.mark.parametrize("op", ["source_retract", "source_replace"])
def test_the_answer_names_the_root_that_was_asked_for(op):
    payload, data = EXAMPLES[op]
    request = Request("r", op, payload)
    assert Response.from_record(Response("r", op, data).to_record(), request).ok
    other = Response("r", op, {**data, "retracted_root_id": "c" * 64}).to_record()
    _refused(lambda: Response.from_record(other, request))


@pytest.mark.parametrize(
    "change", [{"group": "melete"}, {"arm": "base"}, {"device": "cuda:0"}]
)
def test_the_session_answers_for_the_group_arm_and_device_asked_for(change):
    payload, data = EXAMPLES["session_start"]
    request = Request("r", "session_start", payload)
    assert Response.from_record(Response("r", "session_start", data).to_record(), request).ok
    record = Response("r", "session_start", {**data, **change}).to_record()
    _refused(lambda: Response.from_record(record, request))


OTHER_PLACEMENT = [{"device": "cuda:0"}, {"dtype": "bfloat16"}, {"served_w": 4096}]
OTHER_ID = {**MODEL, "id": "HuggingFaceTB/SmolLM2-360M-Instruct"}
OTHER_REVISION = {**MODEL, "revision": "f" * 40}
PINNED = f"{BASE}@{REVISION}"


@pytest.mark.parametrize(
    "change",
    [
        {"dtype": "bfloat16"},
        {"served_w": 4096},
        {"model": OTHER_ID},
        {"model": OTHER_REVISION},
    ],
)
def test_the_session_answers_for_the_placement_and_the_model_asked_for(change):
    start = {**START, "base": PINNED}
    assert _reply("session_start", start).ok
    _refused(lambda: _reply("session_start", start, **change))


def test_a_session_without_a_pinned_revision_takes_any_revision():
    assert _reply("session_start", START, model=OTHER_REVISION).ok
    _refused(lambda: _reply("session_start", START, model=OTHER_ID))


@pytest.mark.parametrize("change", OTHER_PLACEMENT)
def test_a_checked_model_is_placed_where_it_was_asked_for(change):
    asked = {"base": BASE, **PLACEMENT}
    assert _reply("models_check", asked).ok
    _refused(lambda: _reply("models_check", asked, **change))
    # 하나만 줘도 그 값은 견준다
    ((name, _),) = change.items()
    only = {"base": BASE, name: PLACEMENT[name]}
    assert _reply("models_check", only).ok
    _refused(lambda: _reply("models_check", only, **change))
    # 주지 않은 값은 견주지 않는다
    others = {key: value for key, value in asked.items() if key != name}
    assert _reply("models_check", others, **change).ok


# --- 함께 쓰는 이름 ---------------------------------------------------------------------


def test_the_shared_names_are_the_objects_of_vocab():
    assert protocol.ASK_BACK_KINDS is vocab.ASK_BACK_KINDS
    assert protocol.READOUT_MODES is vocab.READOUT_MODES
    assert protocol.FORMAT_RETRIES is vocab.FORMAT_RETRIES


def test_the_budget_schema_of_a_session_is_public():
    schema = protocol.BUDGET_SCHEMA
    items = ("calls", "tokens_in", "tokens_out", "state_bytes", "tool_calls", "wall_ms")
    assert tuple(schema["properties"]) == tuple(schema["required"]) == items
    assert schema["additionalProperties"] is False
    assert tuple(item.name for item in fields(Budget)) == items
    assert protocol.OPS["session_start"].payload["properties"]["budget"] is schema


@pytest.mark.parametrize("name", vocab.BUDGET_KEYS)
def test_the_budget_schema_and_the_budget_take_the_same_values(name):
    validator = compile_schema(protocol.BUDGET_SCHEMA)
    unlimited = dict.fromkeys(vocab.BUDGET_KEYS)
    cases = [(None, True), (0, True), (7, True), (-1, False), (True, False), ("1", False)]
    cases.append((1.5, name == "wall_ms"))
    for value, accepted in cases:
        record = {**unlimited, name: value}
        assert validator.is_valid(record) is accepted
        if accepted:
            Budget.from_mapping(record)
        else:
            with pytest.raises(FormatError):
                Budget.from_mapping(record)
    assert not validator.is_valid({**unlimited, "usd": 1})
    with pytest.raises(FormatError):
        Budget.from_mapping({**unlimited, "usd": 1})


# --- 상태 전이표 ---------------------------------------------------------------------

ALL = {"fork_probe", "sleep", "store", "diff", "reopen_feed"}
BEFORE, OPEN, CLOSED = STATES = ("before_session", "feed_open", "feed_closed")
# op → 세션 전, 투입 열림, 투입 닫힘. 모든 능력을 표시한 군에 reopen 없이 보냈을 때다. store는
# action이 조회인가 이동인가에 따라 줄이 둘이다.
TABLE = {
    "models_check": (BEFORE, OPEN, CLOSED),
    "session_start": (OPEN, "BAD_REQUEST", "BAD_REQUEST"),
    "status": (BEFORE, OPEN, CLOSED),
    "save": ("BAD_REQUEST", OPEN, CLOSED),
    "shutdown": (BEFORE, BEFORE, BEFORE),
    "experience_add": ("BAD_REQUEST", OPEN, "FEED_CLOSED"),
    "source_retract": ("BAD_REQUEST", OPEN, "FEED_CLOSED"),
    "source_replace": ("BAD_REQUEST", OPEN, "FEED_CLOSED"),
    "sleep": ("BAD_REQUEST", OPEN, "FEED_CLOSED"),
    "store read": ("BAD_REQUEST", OPEN, CLOSED),
    "store move": ("BAD_REQUEST", OPEN, "FEED_CLOSED"),
    "restore": ("BAD_REQUEST", OPEN, "FEED_CLOSED"),
    "end_feed": ("BAD_REQUEST", CLOSED, "FEED_CLOSED"),
    "ask": ("FEED_NOT_CLOSED", "FEED_NOT_CLOSED", CLOSED),
    "task_batch": ("FEED_NOT_CLOSED", "FEED_NOT_CLOSED", CLOSED),
    "fork_probe": ("BAD_REQUEST", OPEN, CLOSED),
    "diff": ("BAD_REQUEST", OPEN, CLOSED),
}
# 투입 닫힘에서 `reopen: true`를 능력 `reopen_feed`와 함께 받았을 때의 다음 상태
REOPENED = {
    "experience_add": OPEN,
    "source_retract": OPEN,
    "source_replace": OPEN,
    "sleep": OPEN,
    "store move": OPEN,
    "restore": OPEN,
    "end_feed": CLOSED,  # 빈 투입을 열고 닫았다
}
CELLS = [(state, row) for row in TABLE for state in STATES]
ACTIONS = {
    "store read": [{"action": "ls"}, {"action": "show", "item_id": "u1"}],
    "store move": [{"action": name, "item_id": "u1"} for name in ("offload", "load")],
}


def _op_of(row):
    return row.split()[0]


def _outcomes(state, row, capabilities, **changes):
    """표의 한 줄에 드는 요청들의 결과. 서로 달라서는 안 된다."""
    op = _op_of(row)
    payloads = [{**given, **changes} for given in ACTIONS.get(row, ())] or [_payload(op, **changes)]
    (outcome,) = {_outcome(state, op, capabilities, payload) for payload in payloads}
    return outcome


def _outcome(state, op, capabilities, payload):
    try:
        return next_state(state, op, capabilities, payload)
    except ContractError as error:
        return error.code


def test_the_table_has_no_hole():
    assert set(protocol.State) == set(STATES)
    assert set(protocol.TRANSITIONS) == {(s, op) for s in STATES for op in protocol.OPS}
    assert {(state, _op_of(row)) for state, row in CELLS} == set(protocol.TRANSITIONS)
    actions = [given["action"] for payloads in ACTIONS.values() for given in payloads]
    assert sorted(actions) == sorted(protocol.STORE_ACTIONS)


@pytest.mark.parametrize(("state", "row"), CELLS)
def test_every_cell(state, row):
    expected = TABLE[row][STATES.index(state)]
    if row != "store read":  # 조회는 `next_state`가 payload를 보고 가른다
        assert protocol.TRANSITIONS[state, _op_of(row)] == expected
    assert _outcomes(state, row, ALL) == expected


@pytest.mark.parametrize(("state", "row"), CELLS)
def test_every_cell_without_capabilities(state, row):
    expected = TABLE[row][STATES.index(state)]
    if _op_of(row) in CAPABILITY_OPS:
        expected = "UNSUPPORTED_OP"
    assert _outcomes(state, row, set()) == expected


@pytest.mark.parametrize(("state", "row"), CELLS)
def test_every_cell_with_reopen(state, row):
    expected = TABLE[row][STATES.index(state)]
    # 능력 표시가 없으면 reopen이 없는 것과 같다
    assert _outcomes(state, row, ALL - {"reopen_feed"}, reopen=True) == expected
    if state == CLOSED:
        expected = REOPENED.get(row, expected)
    assert _outcomes(state, row, ALL, reopen=True) == expected


@pytest.mark.parametrize("state", STATES)
def test_an_unknown_op_in_any_state(state):
    assert _outcome(state, "nope", ALL, {}) == "UNSUPPORTED_OP"


@pytest.mark.parametrize("op", sorted(CAPABILITY_OPS))
def test_another_capability_does_not_open_an_op(op):
    assert _outcome(OPEN, op, ALL - {op}, _payload(op)) == "UNSUPPORTED_OP"


def _walk(capabilities, *steps):
    state = BEFORE
    for op, changes in steps:
        state = next_state(state, op, capabilities, _payload(op, **changes))
    return state


def test_a_reopened_feed_must_be_closed_again():
    steps = [("session_start", {}), ("experience_add", {}), ("end_feed", {}), ("ask", {})]
    assert _walk(set(), *steps) == CLOSED
    reopened = _walk({"reopen_feed"}, *steps, ("experience_add", {"reopen": True}))
    assert reopened == OPEN
    assert _outcome(reopened, "ask", {"reopen_feed"}, _payload("ask")) == "FEED_NOT_CLOSED"
    closed = next_state(reopened, "end_feed", {"reopen_feed"}, {})
    assert next_state(closed, "ask", {"reopen_feed"}, _payload("ask")) == CLOSED


def test_reopen_must_be_true():
    payload = _payload("experience_add", reopen=False)
    assert _outcome(CLOSED, "experience_add", ALL, payload) == "FEED_CLOSED"


# (상태, payload, 능력 reopen_feed가 있는가) → 결과
END_FEED = [
    (BEFORE, {}, True, "BAD_REQUEST"),
    (BEFORE, {"reopen": False}, True, "BAD_REQUEST"),
    (BEFORE, {"reopen": True}, True, "BAD_REQUEST"),
    (BEFORE, {"reopen": True}, False, "BAD_REQUEST"),
    (OPEN, {}, True, CLOSED),
    (OPEN, {}, False, CLOSED),
    (OPEN, {"reopen": False}, True, CLOSED),
    (OPEN, {"reopen": False}, False, CLOSED),
    (OPEN, {"reopen": True}, True, CLOSED),
    (OPEN, {"reopen": True}, False, CLOSED),
    (CLOSED, {}, True, "FEED_CLOSED"),
    (CLOSED, {}, False, "FEED_CLOSED"),
    (CLOSED, {"reopen": False}, True, "FEED_CLOSED"),
    (CLOSED, {"reopen": False}, False, "FEED_CLOSED"),
    (CLOSED, {"reopen": True}, True, CLOSED),
    (CLOSED, {"reopen": True}, False, "FEED_CLOSED"),
]


@pytest.mark.parametrize(("state", "payload", "able", "expected"), END_FEED)
def test_the_end_of_a_feed_and_an_empty_feed(state, payload, able, expected):
    capabilities = {"reopen_feed"} if able else ALL - {"reopen_feed"}
    assert _outcome(state, "end_feed", capabilities, payload) == expected


def test_a_run_passes_a_tier_without_new_pieces():
    """칸 셋: 둘째 칸에는 새 조각이 없어 빈 투입으로 넘기고, 셋째 칸은 조각으로 연다."""
    steps = [
        ("session_start", {}), ("experience_add", {}), ("end_feed", {}), ("task_batch", {}),
        ("end_feed", {"reopen": True}), ("task_batch", {}),
        ("experience_add", {"reopen": True}), ("end_feed", {}), ("task_batch", {}),
    ]  # fmt: skip
    assert _walk({"reopen_feed"}, *steps) == CLOSED
    with pytest.raises(ContractError, match="^FEED_CLOSED:"):
        _walk(set(), *steps[:5])


def test_restore_and_retract_without_reopening():
    """UJ0 ⑥과 ⑦: P0의 군은 새 세션에서 복원하고, 철회하고, 투입을 닫은 뒤 다시 묻는다."""
    steps = ("session_start", "restore", "source_retract", "end_feed", "task_batch")
    assert _walk(set(), *((op, {}) for op in steps)) == CLOSED


def test_op_classes():
    classes = {}
    for name, op in protocol.OPS.items():
        classes.setdefault(op.cls, set()).add(name)
    assert classes == {
        "state": STATE_OPS,
        "answer": {"ask", "task_batch", "fork_probe", "diff"},
        "end-feed": {"end_feed"},
        "admin": {"models_check", "session_start", "status", "save", "shutdown"},
    }

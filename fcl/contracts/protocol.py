"""CLI와 runtime 사이의 session 프로토콜(docs/22 C2): 봉투, op마다의 형식, 상태 전이표.

두 프로세스가 표준 입출력으로 JSON을 한 줄씩 주고받는다. 요청 하나에 응답 하나다.

- 요청 `{"req_id", "op", "payload"}`
- 응답 `{"req_id", "ok", "data", "usage", "error"}`. 성공이면 `data`가 객체이고 `error`가
  null, 실패면 `data`가 null이고 `error`가 `{"code", "message"}`다. 줄을 읽지 못해 요청의
  id를 모르면 `req_id`가 null이다.

줄의 경계는 byte `\\n` 하나다. 본문에 U+2028 같은 글자가 그대로 들어가므로 text 모드나
`str.splitlines`로 나누지 않고 binary 스트림의 `readline`으로 읽는다.

`Request`와 `Response`는 만들 때 형식을 검사하고 payload, data, usage를 독립 사본으로
갖는다. 만든 뒤에 원래 사전을 고쳐도 메시지는 그대로다. 객체가 가진 사전은 그래도 고칠 수
있으므로 `encode_line`이 보낼 bytes를 다시 읽어 봉투와 op별 형식(금지 키 포함)을 검사한다.
그래서 형식이 어긋난 메시지는 보낼 수 없다. runtime이 요청 하나를 받는 순서는 이렇다.

1. `decode_line`과 `Request.from_record`. 실패하면 `req_id_of`로 id를 건져 오류로 답한다.
2. `next_state`로 지금 받을 수 있는 op인지 본다.
3. 일을 끝낸 뒤에만 상태를 바꾼다. 실패한 요청은 상태를 바꾸지 않는다.

어느 payload에도 정답 폴더의 경로나 정답을 넣는 자리가 없다. 채점은 runtime이 아니라
evaluator 프로세스가 한다(docs/22 C4). 경로는 CLI가 절대 경로로 바꿔 보낸다.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from fcl.contracts import errors, vocab
from fcl.contracts.canon import (
    check_record,
    closed_object,
    compile_schema,
    json_bytes,
    nullable,
    parse_json,
    pattern,
    root_id,
)
from fcl.contracts.errors import ContractError, FormatError

# --- 프로토콜만의 어휘 -----------------------------------------------------------

READOUT_MODES = vocab.READOUT_MODES
# 조각의 종류. 사용자의 답은 되묻기 뒤에 들어온다(docs/21 §8.1 ⑨).
PIECE_KINDS = (*vocab.RENDERINGS, "user-answer")
ASK_BACK_KINDS = vocab.ASK_BACK_KINDS
STORE_ACTIONS = ("ls", "show", "offload", "load")  # docs/21 §8.1 ⑧
STORE_READS = ("ls", "show")  # 조회. 나머지는 항목의 층을 옮긴다
STORE_MOVES = tuple(name for name in STORE_ACTIONS if name not in STORE_READS)
STORE_LAYERS = vocab.STORE_LAYERS
SEEDS = ("world_seed", "init_seed", "order_seed", "sample_seed", "harness_seed")
DTYPES = ("float32", "bfloat16", "float16")
# backend가 할 수 있는 일. `tool`은 도구 호출 형식을 지원한다는 뜻이다.
ABILITIES = tuple(kind for kind in vocab.CALL_KINDS if kind != "sleep")
FORMAT_RETRIES = vocab.FORMAT_RETRIES


class State(StrEnum):
    BEFORE_SESSION = "before_session"
    FEED_OPEN = "feed_open"
    FEED_CLOSED = "feed_closed"  # 과제



# --- schema의 부품 --------------------------------------------------------------

_ID = pattern(vocab.ITEM_ID_PATTERN)  # 문항 id의 꼴. req_id와 다른 id도 같은 꼴이다
_RUN_ID = pattern(vocab.RUN_ID_PATTERN)
# 군과 arm의 이름. 있는 이름인지는 registry가 본다(모르는 이름과 아직 없는 이름의 오류가
# 다르다). `oracle-ctx+k`의 `+`도 받는다.
_NAME = {**pattern(r"[a-z][a-z0-9]*(?:[-+][a-z0-9]+)*"), "maxLength": 64}
_SHA256 = pattern(vocab.SHA256_PATTERN)
_REVISION = r"[0-9a-f]{40}"
_TEXT = {"type": "string", "minLength": 1}
_PATH = pattern(r"[^\x00]+")
_COUNT = {"type": "integer", "minimum": 0}
_POSITIVE = {"type": "integer", "minimum": 1}
_NUMBER = {"type": "number"}
_DURATION = {"type": "number", "minimum": 0}
_DEVICE = pattern(r"cpu|cuda(?::[0-9]{1,2})?")
_DTYPE = {"enum": list(DTYPES)}
_TRACE = {"type": ["object", "null"]}  # 안쪽은 군이 정한다
_EMPTY = closed_object({})
_AMOUNTS = {name: _COUNT for name in vocab.BUDGET_KEYS} | {"wall_ms": _DURATION}
# 세션을 여는 요청의 예산 여섯 항목. null은 상한 없음이다. `budget.Budget`이 받는 것과 같다.
BUDGET_SCHEMA = closed_object({name: nullable(schema) for name, schema in _AMOUNTS.items()})

# run manifest의 `--base`가 받는 `local:` 꼴과 같다. 이름의 점은 숫자 사이에만 온다.
_REPO_PART = r"[A-Za-z0-9](?:[A-Za-z0-9_-]|(?<=[0-9])\.(?=[0-9])){0,95}"
_MODEL_ID = rf"{_REPO_PART}/{_REPO_PART}"
_BASE = pattern(rf"local:{_MODEL_ID}(?:@{_REVISION})?")


def _array(items: dict, **limits: Any) -> dict:
    return {"type": "array", "items": items, **limits}


# --- 조각, 문항, 답 --------------------------------------------------------------

# 생성된 stream의 조각은 session, seq, piece_id를 모두 갖고(`files.Piece`의 레코드에 kind를
# 더한 것), 사용자가 바로 넣은 글에는 셋 다 없다.
_PIECE = {
    **closed_object(
        {"kind": {"enum": list(PIECE_KINDS)}, "text": _TEXT},
        {"session": _ID, "seq": _POSITIVE, "piece_id": _ID},
    ),
    "dependentRequired": {
        "session": ["seq", "piece_id"],
        "seq": ["session", "piece_id"],
        "piece_id": ["session", "seq"],
    },
}
_QUESTION = {"item_id": _ID, "question": _TEXT}
_OPTIONS = {
    "options": _array(
        _TEXT, minItems=vocab.OPTION_COUNT, maxItems=vocab.OPTION_COUNT, uniqueItems=True
    )
}
_MODE = {"enum": list(READOUT_MODES)}

# 꼴만 본다. 값의 범위는 `vocab.check_option_scores`가 정한다.
LOGPROBS_BY_OPTION = nullable(
    _array(
        closed_object(
            {
                "option_index": {"type": "integer"},
                # context, 질문, 「Answer:」 뒤에서 선택지 token들의 log 확률의 합
                "ll_cond_sum": _NUMBER,
                # 「Answer:」만 준 뒤의 합
                "ll_prior_sum": _NUMBER,
                "n_tokens": {"type": "integer"},
            }
        ),
        minItems=vocab.OPTION_COUNT,
        maxItems=vocab.OPTION_COUNT,
    )
)
ASK_BACK_STRUCT = nullable(
    closed_object(
        {
            "kind": {"enum": list(ASK_BACK_KINDS)},
            "nearest_name": {"type": ["string", "null"]},
            "value": {"type": ["string", "null"]},
        }
    )
)
_ANSWER_REQUIRED = {
    # 처음 물었을 때의 응답 전체. 생성이 없었으면(불가, choice-pmi) 빈 문자열이다.
    "raw_text": {"type": "string"},
    # 마지막 응답에서 답으로 읽은 줄. 답이 없으면 null이다.
    "answer_line": {"type": ["string", "null"]},
    "response_kind": {"enum": list(vocab.RESPONSE_KINDS)},
    # 형식 실패로 다시 물었을 때의 응답. 있으면 이것을 채점하고, 안 물었으면 빈 목록이다.
    "retry_texts": _array({"type": "string"}, maxItems=FORMAT_RETRIES),
    "trace": _TRACE,
}
_ANSWER_OPTIONAL = {
    "logprobs_by_option": LOGPROBS_BY_OPTION,
    "ask_back_struct": ASK_BACK_STRUCT,
}
_BATCH = closed_object(
    {
        "questions": _array(closed_object(_QUESTION, _OPTIONS), minItems=1),
        "mode": _MODE,
    }
)
_ANSWERS = closed_object(
    {
        "answers": _array(
            closed_object({"item_id": _ID, **_ANSWER_REQUIRED}, _ANSWER_OPTIONAL), minItems=1
        )
    }
)

# --- 세션과 state ----------------------------------------------------------------

_MODEL = closed_object(  # run manifest의 model과 같은 이름
    {
        "id": pattern(_MODEL_ID),
        "revision": pattern(_REVISION),
        "files": {"type": "object", "minProperties": 1, "additionalProperties": _SHA256},
        "tokenizer_sha256": _SHA256,
        "chat_template_sha256": nullable(_SHA256),
    }
)
_PLACEMENT = {"device": _DEVICE, "dtype": _DTYPE, "served_w": _POSITIVE}
_CAPABILITIES = _array({"enum": list(vocab.CAPABILITIES)}, uniqueItems=True)
_STATE_SIZE = closed_object(  # docs/18 §5.2의 저장 증가
    {
        "state_bytes": _COUNT,
        "files": _COUNT,
        "index_items": _COUNT,
        "records": _COUNT,
        "summary_tokens": _COUNT,
        # schema store가 있는 군만. 나머지는 null
        "store_bytes": nullable(closed_object({layer: _COUNT for layer in STORE_LAYERS})),
    }
)
_CHANGE = {"state_size": _STATE_SIZE, "trace": _TRACE}
_CHANGE_WITH_DIGEST = {"state_digest": _SHA256, **_CHANGE}


# --- op마다의 형식 ----------------------------------------------------------------


class OpClass(StrEnum):
    STATE = "state"  # state를 바꾼다
    ANSWER = "answer"  # state를 바꾸지 않고 답을 낸다
    END_FEED = "end-feed"  # 투입의 끝 신호. `reopen: true`이면 빈 투입을 열고 닫는다
    ADMIN = "admin"


@dataclass(frozen=True)
class Op:
    """`capability`가 있으면 군이 그 능력을 표시했을 때만 받는다."""

    cls: OpClass
    payload: Mapping
    data: Mapping
    capability: str | None = None


_REOPEN = {"reopen": {"type": "boolean"}}  # 닫힌 투입을 다시 연다(`next_state`)


def _state_op(
    required: Mapping[str, dict],
    data: Mapping[str, dict],
    *,
    optional: Mapping[str, dict] | None = None,
    capability: str | None = None,
) -> Op:
    """state를 바꾸는 op는 모두 `reopen`을 받는다. 그 밖에는 `end_feed`만 받는다."""
    payload = closed_object(required, {**(optional or {}), **_REOPEN})
    return Op(OpClass.STATE, payload, closed_object(data), capability)


OPS: Mapping[str, Op] = {
    "models_check": Op(
        OpClass.ADMIN,
        closed_object({"base": _BASE}, _PLACEMENT),
        closed_object(
            {
                "model": _MODEL,
                **_PLACEMENT,
                "model_max_context": _POSITIVE,
                "abilities": _array({"enum": list(ABILITIES)}, uniqueItems=True),
            }
        ),
    ),
    "session_start": Op(
        OpClass.ADMIN,
        closed_object(
            {
                "group": _NAME,
                "base": _BASE,  # revision을 생략하면 runtime이 고정한 값을 쓴다
                "arm": _NAME,
                "state_dir": _PATH,
                "run_dir": _PATH,
                **_PLACEMENT,
                # 정해지지 않은 seed는 null이다(greedy의 sample_seed, 세계가 없는 대화)
                "seeds": closed_object(
                    {name: nullable({"type": "integer"}) for name in SEEDS}
                    | {"harness_seed": {"type": "integer"}}
                ),
                "budget": BUDGET_SCHEMA,
            },
            {"checkpoint": nullable(_PATH)},
        ),
        closed_object(
            {
                "pid": _POSITIVE,
                "run_id": _RUN_ID,
                "group": _NAME,
                "arm": _NAME,
                "model": _MODEL,
                "checkpoint_sha256": nullable(_SHA256),
                **_PLACEMENT,
                "capabilities": _CAPABILITIES,
                "arm_manifest_sha256": _SHA256,
                "state_digest": _SHA256,
            }
        ),
    ),
    "experience_add": _state_op(
        {"pieces": _array(_PIECE, minItems=1)},
        {
            "pieces": _array(closed_object({"root_id": _SHA256, "trace": _TRACE}), minItems=1),
            "state_size": _STATE_SIZE,
        },
    ),
    "end_feed": Op(
        OpClass.END_FEED, closed_object({}, _REOPEN), closed_object(_CHANGE_WITH_DIGEST)
    ),
    "ask": Op(
        OpClass.ANSWER,
        closed_object({**_QUESTION, "mode": _MODE}, _OPTIONS),
        closed_object(_ANSWER_REQUIRED, _ANSWER_OPTIONAL),
    ),
    "task_batch": Op(OpClass.ANSWER, _BATCH, _ANSWERS),
    "status": Op(
        OpClass.ADMIN,
        _EMPTY,
        closed_object(
            {
                "pid": _POSITIVE,
                "state": {"enum": list(State)},
                "session": nullable(
                    closed_object(
                        {
                            "run_id": _RUN_ID,
                            "group": _NAME,
                            "arm": _NAME,
                            "capabilities": _CAPABILITIES,
                            "pieces": _COUNT,
                            "state_digest": _SHA256,
                        }
                    )
                ),
            }
        ),
    ),
    # 저장본의 이름을 생략하면 save는 runtime이 짓고 restore는 가장 최근 것을 쓴다
    "save": Op(
        OpClass.ADMIN,
        closed_object({}, {"snapshot": _ID}),
        closed_object({"snapshot": _ID, "state_digest": _SHA256, "bundle_sha256": _SHA256}),
    ),
    "restore": _state_op(
        {},
        {"snapshot": _ID, "pieces": _COUNT, **_CHANGE_WITH_DIGEST},
        optional={"snapshot": _ID},
    ),
    "source_retract": _state_op(
        {"root_id": _SHA256},
        {"retracted_root_id": _SHA256, "pieces": _COUNT, **_CHANGE_WITH_DIGEST},
    ),
    # 본문만 바꾼다. 자리, 종류, piece_id는 그대로이고 root_id가 새로 나온다
    "source_replace": _state_op(
        {"root_id": _SHA256, "text": _TEXT},
        {
            "retracted_root_id": _SHA256,
            "root_id": _SHA256,
            "pieces": _COUNT,
            **_CHANGE_WITH_DIGEST,
        },
    ),
    "shutdown": Op(OpClass.ADMIN, _EMPTY, _EMPTY),
    # 여기부터는 능력 표시가 있을 때만 받는다
    "diff": Op(
        OpClass.ANSWER, _EMPTY, closed_object({"changes": {"type": "object"}}), "diff"
    ),
    "fork_probe": Op(OpClass.ANSWER, _BATCH, _ANSWERS, "fork_probe"),
    "sleep": _state_op({}, _CHANGE_WITH_DIGEST, capability="sleep"),
    "store": _state_op(
        {"action": {"enum": list(STORE_ACTIONS)}},
        {"items": _array({"type": "object"}), **_CHANGE},  # 항목의 안쪽은 군이 정한다
        optional={"item_id": _ID},  # ls에는 없고 나머지에는 있어야 한다
        capability="store",
    ),
}
_PAYLOAD = {name: compile_schema(op.payload) for name, op in OPS.items()}
_DATA = {name: compile_schema(op.data) for name, op in OPS.items()}


def _op(name: str) -> Op:
    if name not in OPS:
        raise ContractError(errors.UNSUPPORTED_OP, "unknown op")
    return OPS[name]


def _check_options(question: Mapping, mode: str) -> None:
    options = question.get("options")
    if (options is None) != (mode == "gen"):
        raise FormatError("question: options go with the choice modes only")
    if options is not None and options[-1] != vocab.HOLD_ANSWER:
        raise FormatError(f"question: the last option must be '{vocab.HOLD_ANSWER}'")


def _check_payload(op: str, payload: Any) -> None:
    _op(op)
    check_record(payload, _PAYLOAD[op], f"{op} payload")
    if op == "ask":
        _check_options(payload, payload["mode"])
    elif op in ("task_batch", "fork_probe"):
        for question in payload["questions"]:
            _check_options(question, payload["mode"])
        item_ids = [question["item_id"] for question in payload["questions"]]
        if len(set(item_ids)) != len(item_ids):
            raise FormatError(f"{op} payload: an item id is used twice")
    elif op == "store" and ("item_id" in payload) != (payload["action"] != "ls"):
        raise FormatError("store payload: item_id goes with every action but ls")


def _check_answer(answer: Mapping) -> None:
    if (scores := answer.get("logprobs_by_option")) is not None:
        vocab.check_option_scores(scores)
    if answer["response_kind"] == "unavailable" and answer["answer_line"] is not None:
        raise FormatError("answer: an unavailable response has no answer line")


def _check_data(op: str, data: Any) -> None:
    _op(op)
    check_record(data, _DATA[op], f"{op} data")
    if op == "ask":
        _check_answer(data)
    elif op in ("task_batch", "fork_probe"):
        for answer in data["answers"]:
            _check_answer(answer)


# --- 봉투 ------------------------------------------------------------------------

_REQ_ID = compile_schema(_ID)
_REQUEST = compile_schema(
    closed_object({"req_id": _ID, "op": {"type": "string"}, "payload": {"type": "object"}})
)
# 이 요청 하나가 쓴 양이다. 이름과 뜻은 장부와 같고, 정본은 장부다. state_bytes만은
# 증가량이 아니라 요청이 끝난 때의 크기다.
_USAGE = nullable(closed_object(_AMOUNTS))
_RESPONSE = compile_schema(
    closed_object(
        {
            "req_id": nullable(_ID),
            "ok": {"type": "boolean"},
            "data": {"type": ["object", "null"]},
            "usage": _USAGE,
            "error": nullable(
                closed_object({"code": {"enum": list(errors.ERROR_CODES)}, "message": _TEXT})
            ),
        }
    )
)


def _own(value: Any) -> Any:
    """선로를 한 번 거친 독립 사본. 보낼 수 없는 값(NaN, JSON이 아닌 객체)은 FormatError."""
    return parse_json(json_bytes(value))


@dataclass(frozen=True)
class Request:
    """만들 때 검사하고 payload의 사본을 갖는다. 모르는 op는 UNSUPPORTED_OP, 나머지 어긋남은
    BAD_REQUEST다."""

    req_id: str
    op: str
    payload: Mapping

    def __post_init__(self) -> None:
        self._check(self.to_record())
        object.__setattr__(self, "payload", _own(self.payload))

    def _check(self, record: Any) -> None:
        check_record(record, _REQUEST, "request")
        _check_payload(record["op"], record["payload"])

    @classmethod
    def from_record(cls, record: Any) -> Request:
        check_record(record, _REQUEST, "request")
        return cls(**record)

    def to_record(self) -> dict:
        return {"req_id": self.req_id, "op": self.op, "payload": self.payload}


@dataclass(frozen=True)
class Response:
    """`error`가 있으면 실패, 없으면 성공이다. 받은 쪽은 `raise response.error`를 쓸 수 있다.

    `op`는 줄에 실리지 않는다. `data`의 형식이 op마다 달라서 갖고 있는 값이고, 요청을
    읽지 못했을 때의 오류 응답에서는 None이다.
    """

    req_id: str | None
    op: str | None
    data: Mapping | None = None
    usage: Mapping | None = None
    error: ContractError | None = None

    def __post_init__(self) -> None:
        self._check(self.to_record())
        object.__setattr__(self, "data", _own(self.data))
        object.__setattr__(self, "usage", _own(self.usage))

    def _check(self, record: Any) -> None:
        check_record(record, _RESPONSE, "response")
        if (record["data"] is None) == (record["error"] is None):
            raise FormatError("response: exactly one of data and error")
        if record["error"] is None:
            if record["req_id"] is None or self.op is None:
                raise FormatError("response: a success answers a known request")
            _check_data(self.op, record["data"])

    @property
    def ok(self) -> bool:
        return self.error is None

    @classmethod
    def from_record(cls, record: Any, request: Request) -> Response:
        """`request`에 대한 응답으로 읽는다. 다른 요청의 응답이면 FormatError.

        `req_id`가 null인 오류 응답은 상대가 요청을 읽지 못했다는 뜻이라 받는다.
        """
        check_record(record, _RESPONSE, "response")
        if record["ok"] != (record["error"] is None):
            raise FormatError("response: ok does not match error")
        error = record["error"] and ContractError(**record["error"])
        response = cls(record["req_id"], request.op, record["data"], record["usage"], error)
        _check_reply(request, response)
        return response

    def to_record(self) -> dict:
        error = self.error and {"code": self.error.code, "message": self.error.message}
        return {
            "req_id": self.req_id,
            "ok": self.ok,
            "data": self.data,
            "usage": self.usage,
            "error": error,
        }


def _check_reply(request: Request, response: Response) -> None:
    """성공 응답이 그 요청의 답인가. 요청의 내용과 맞지 않는 성공은 성공이 아니다."""
    if response.req_id != request.req_id and not (response.req_id is None and response.error):
        raise FormatError("response: it answers another request")
    if response.error is not None:
        return
    payload, data = request.payload, response.data
    match request.op:
        case "ask":
            _check_scores(payload["mode"], [data])
        case "task_batch" | "fork_probe":
            asked = [question["item_id"] for question in payload["questions"]]
            if [answer["item_id"] for answer in data["answers"]] != asked:
                raise FormatError("response: the answers do not follow the questions")
            _check_scores(payload["mode"], data["answers"])
        case "experience_add":
            # 결과는 조각마다 하나이고 조각의 순서다. root ID는 `SourcePiece`의 것과 같다.
            given = [root_id(piece.get("piece_id"), piece["text"]) for piece in payload["pieces"]]
            if [piece["root_id"] for piece in data["pieces"]] != given:
                raise FormatError("response: the results do not follow the pieces")
        case "source_retract" | "source_replace":
            if data["retracted_root_id"] != payload["root_id"]:
                raise FormatError("response: another source was retracted")
        case "session_start" | "models_check":
            # 다른 자리에 올린 모델의 수는 다른 조건의 것이다. models_check는 군과 arm을 받지
            # 않고 자리(장치, dtype, served W)는 줬을 때만 견준다.
            for name in ("group", "arm", *_PLACEMENT):
                if name in payload and data[name] != payload[name]:
                    raise FormatError(f"response: the {name} is not the one asked for")
            # base는 `local:<id>`나 `local:<id>@<revision>`이다. 뒤의 것만 revision을 고정한다.
            model_id, _, revision = payload["base"].removeprefix("local:").partition("@")
            if data["model"]["id"] != model_id:
                raise FormatError("response: it is about another model")
            if revision and data["model"]["revision"] != revision:
                raise FormatError("response: it is about another revision of the model")
        case "save" | "restore":
            # 이름을 생략한 요청에는 runtime이 정한 저장본으로 답한다
            if data["snapshot"] != payload.get("snapshot", data["snapshot"]):
                raise FormatError("response: another snapshot was saved or restored")


def _check_scores(mode: str, answers: Collection[Mapping]) -> None:
    """선택지의 점수는 choice-pmi에만 있고, 그 방식에서는 unavailable이 아닌 답마다 있다."""
    for answer in answers:
        scored = answer.get("logprobs_by_option") is not None
        if scored and mode != "choice-pmi":
            raise FormatError("response: option scores in a generation mode")
        if not scored and mode == "choice-pmi" and answer["response_kind"] != "unavailable":
            raise FormatError("response: no option scores in the likelihood mode")


def encode_line(message: Request | Response) -> bytes:
    """메시지 하나를 줄 끝이 붙은 한 줄로 만든다.

    객체가 가진 사전은 만든 뒤에도 고칠 수 있다. 그래서 보낼 bytes를 다시 읽어 봉투와 op별
    형식을 검사한 뒤에 돌려준다. 어긋나면 FormatError이고 아무것도 나가지 않는다.
    """
    body = json_bytes(message.to_record())
    message._check(parse_json(body))
    return body + b"\n"


def decode_line(line: bytes) -> Any:
    """한 줄을 JSON 값으로 읽는다. 형식은 `from_record`가 검사한다."""
    body = line.removesuffix(b"\n")
    if b"\n" in body:
        raise FormatError("a message is one line")
    record = parse_json(body)
    json_bytes(record)  # 짝 없는 surrogate는 읽히지만 다시 쓸 수 없다(1e999는 읽기가 거부한다)
    return record


def req_id_of(record: Any) -> str | None:
    """형식이 어긋난 요청에 오류로 답할 때 쓸 id. 쓸 만한 id가 없으면 None."""
    req_id = record.get("req_id") if isinstance(record, Mapping) else None
    return req_id if _REQ_ID.is_valid(req_id) else None


# --- 상태 전이표 -------------------------------------------------------------------


_BEFORE, _OPEN, _CLOSED = State
_NO_SESSION = errors.BAD_REQUEST  # 세션이 있어야 하는 op
_IN_SESSION = errors.BAD_REQUEST  # 세션이 이미 있다

# op → (세션 전, 투입 열림, 투입 닫힘)에서의 다음 상태 또는 오류 코드
_ROWS: Mapping[str, tuple[State | str, State | str, State | str]] = {
    # 관리
    "models_check": (_BEFORE, _OPEN, _CLOSED),
    "session_start": (_OPEN, _IN_SESSION, _IN_SESSION),
    "status": (_BEFORE, _OPEN, _CLOSED),
    "save": (_NO_SESSION, _OPEN, _CLOSED),
    "shutdown": (_BEFORE, _BEFORE, _BEFORE),
    # state를 바꾼다
    "experience_add": (_NO_SESSION, _OPEN, errors.FEED_CLOSED),
    "source_retract": (_NO_SESSION, _OPEN, errors.FEED_CLOSED),
    "source_replace": (_NO_SESSION, _OPEN, errors.FEED_CLOSED),
    "sleep": (_NO_SESSION, _OPEN, errors.FEED_CLOSED),
    "store": (_NO_SESSION, _OPEN, errors.FEED_CLOSED),  # 이동. 조회는 diff의 줄이다(next_state)
    "restore": (_NO_SESSION, _OPEN, errors.FEED_CLOSED),
    # 투입의 끝
    "end_feed": (_NO_SESSION, _CLOSED, errors.FEED_CLOSED),
    # state를 바꾸지 않고 답을 낸다
    "ask": (errors.FEED_NOT_CLOSED, errors.FEED_NOT_CLOSED, _CLOSED),
    "task_batch": (errors.FEED_NOT_CLOSED, errors.FEED_NOT_CLOSED, _CLOSED),
    "fork_probe": (_NO_SESSION, _OPEN, _CLOSED),
    "diff": (_NO_SESSION, _OPEN, _CLOSED),
}
TRANSITIONS: Mapping[tuple[State, str], State | str] = {
    (state, op): cell for op, row in _ROWS.items() for state, cell in zip(State, row, strict=True)
}
# `reopen: true`와 능력 표시 `reopen_feed`가 함께 있을 때 투입 닫힘의 칸을 대신한다. state를
# 바꾸는 op는 투입을 다시 열고, end_feed는 새 조각이 없는 다음 칸의 투입을 열고 닫는다.
REOPEN_TRANSITIONS: Mapping[tuple[State, str], State] = {
    (_CLOSED, name): _OPEN for name, op in OPS.items() if op.cls is OpClass.STATE
} | {(_CLOSED, "end_feed"): _CLOSED}


def next_state(
    state: State | str, op: str, capabilities: Collection[str], payload: Mapping
) -> State:
    """op를 받을 수 있으면 끝난 뒤의 상태, 없으면 ContractError.

    `capabilities`는 군이 표시한 능력의 이름들이고 세션 전에는 비어 있다. restore 뒤에는
    저장할 때의 상태와 무관하게 투입 열림이다. 과제로 가려면 end_feed를 다시 보낸다.

    투입이 닫힌 뒤에는 payload의 `reopen: true`와 능력 `reopen_feed`가 함께 있어야 다시 넣는다.
    다음 칸에 새 조각이 있으면 experience_add로 열고 end_feed로 닫는다. 새 조각이 없으면
    `reopen: true`인 end_feed 하나가 빈 투입을 열고 닫으므로 상태는 투입 닫힘 그대로다. 투입이
    열려 있을 때는 `reopen`의 값이 아무것도 바꾸지 않는다.

    store의 조회(`STORE_READS`)는 state를 바꾸지 않아 diff와 같은 줄이고, `reopen`이 아무것도 바꾸지
    않는다. 이동(`STORE_MOVES`)은 state를 바꾸는 op다.
    """
    state = State(state)
    needed = _op(op).capability
    if needed is not None and needed not in capabilities:
        raise ContractError(errors.UNSUPPORTED_OP, f"{op}: this group does not support it")
    row = "diff" if op == "store" and payload.get("action") in STORE_READS else op
    if payload.get("reopen") is True and "reopen_feed" in capabilities:
        cell = REOPEN_TRANSITIONS.get((state, row), TRANSITIONS[state, row])
    else:
        cell = TRANSITIONS[state, row]
    if not isinstance(cell, State):
        raise ContractError(cell, f"{op}: not accepted in the state {state}")
    return cell

"""transformer 군의 `base`와 `ctx-full`: 등록표, prompt, 한도, 재질문, arm 설정, 요청의 재현.

모델이 필요한 시험은 **무작위 초기화 소형 모델**과 시험용 tokenizer로 돈다(답의 뜻은 없다). 그 밖은
글과 점수를 손으로 정한 시험용 backend(`ScriptedBackend`)를 실제 runtime과 실제 어댑터에 끼운다. 기대값은
손으로 센 것이다. 실제 가중치, 실제 tokenizer, GPU는 NOT RUN이다.
"""

from __future__ import annotations

import inspect
from contextlib import contextmanager
from dataclasses import replace

import pytest

from fcl.bench.arms.adapter import TransformerAdapter
from fcl.bench.arms.carry import request_bytes, request_parts
from fcl.bench.arms.manifest import arm_settings
from fcl.contracts import files, registry
from fcl.contracts.adapter import BackendSpec, Generation, Score, arm_manifest_sha256
from fcl.contracts.canon import sha256_hex
from fcl.contracts.errors import (
    ARM_NOT_AVAILABLE,
    BAD_REQUEST,
    GROUP_NOT_AVAILABLE,
    ContractError,
)
from fcl.model.groups.hope import HopeAdapter
from fcl.contracts.ledger import answer_requests
from fcl.contracts.prompt import ANSWER_CUE, PROMPT_TEMPLATE_SHA256
from fcl.runtime.backend.loader import open_backend
from fcl.runtime.backend.torch_backend import TorchBackend
from fcl.runtime.config import RunConfig
from fcl.runtime.manifest import read_manifest
from tests.contract import mini_worlds
from tests.p0 import runtime_doubles as doubles
from tests.p0 import tiny_model
from tests.p0.runtime_doubles import (
    calls,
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
ASK = "What happened?"
# 손으로 적은 prompt. 조각 셋은 "Piece 1.", "Piece 2.", "Piece 3."이다
CONTEXT = "Piece 1.\nPiece 2.\nPiece 3.\n"
BODY = (
    "Question: What happened?\n"
    "If the information does not say, answer exactly: not stated.\n"
)
OPTION_LINE = "Options: glowed | froze | sank | rang | not stated\n"
GEN = {"base": f"{BODY}Answer:", "ctx-full": f"{CONTEXT}{BODY}Answer:"}
CHOICE = {"base": f"{BODY}{OPTION_LINE}Answer:", "ctx-full": f"{CONTEXT}{BODY}{OPTION_LINE}Answer:"}


@pytest.fixture(scope="module")
def tiny_dir(tmp_path_factory):
    """무작위 초기화 소형 모델 폴더."""
    root = tmp_path_factory.mktemp("arms-model")
    tiny_model.build_tiny_tokenizer(tiny_model.default_corpus()[:400], root / "tokenizer", 700)
    return tiny_model.build_tiny_model(root / "tokenizer", root / "model", 1)


@pytest.fixture(scope="module", params=["ex_f1", "ex_f2"])
def world(request, tmp_path_factory):
    """손으로 만든 세계 하나의 폴더."""
    folder = tmp_path_factory.mktemp(request.param)
    getattr(mini_worlds, f"write_{request.param}")(folder)
    return folder


class ScriptedBackend(doubles.BackendDouble):
    """글과 log 확률을 손으로 정하는 시험용 backend. 받은 것을 `asked`에 남긴다.

    `replies`는 생성이 차례대로 낼 글이고 다 쓰면 `glowed`다. `scores`는 (조건부 다섯, 사전 다섯)이며
    문맥이 `Answer:`이면 사전이다. 후보의 token 수와 입력 token 수는 낱말의 수다.
    """

    def __init__(self, *args, replies=(), scores=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.replies = list(replies)
        self.scores = scores or ((-1.0, -2.0, -3.0, -4.0, -5.0), (-0.5, -1.5, -2.5, -3.5, -4.5))
        self.asked: list[tuple] = []

    def generate(self, prompt, *, max_new_tokens, retry_index=0):
        self.asked.append(("generate", prompt, max_new_tokens, retry_index))
        text = self.replies.pop(0) if self.replies else "glowed"
        tokens_in = self.count_tokens(prompt)
        self._report(
            "generate", prompt, {"text": text}, tokens_in_logical=tokens_in, tokens_out=1,
            retry_index=retry_index,
        )  # fmt: skip
        return Generation(text, (0,), tokens_in)

    def loglik(self, context, continuations):
        self.asked.append(("loglik", context, tuple(continuations)))
        values = self.scores[context == ANSWER_CUE]
        scored = []
        for text, value in zip(continuations, values, strict=True):
            tokens_in = self.count_tokens(f"{context} {text}")
            self._report(
                "loglik", context, {"ll_sum": value}, tokens_in_logical=tokens_in, tokens_out=0
            )
            scored.append(Score(value, len(text.split())))
        return tuple(scored)


class Opener:
    """`open_backend` 자리. 만든 `ScriptedBackend`를 `backends`에 둔다."""

    def __init__(self, *, record=None, **behaviour):
        self.record, self.behaviour = record, behaviour
        self.backends: list[ScriptedBackend] = []

    def __call__(self, spec, meter, *, model_dir=None, raw_sink=None, before_op=None):
        spec = replace(spec, revision=spec.revision or doubles.REVISION)
        backend = ScriptedBackend(
            spec, meter, raw_sink, before_op, record=self.record, **self.behaviour
        )
        self.backends.append(backend)
        return backend


@contextmanager
def session(root, arm, opener, **changes):
    """세계 없는 세션 하나. 어댑터는 실제 것, backend는 `opener`다."""
    with running(adapter=TransformerAdapter, open_backend=opener) as client:
        payload = start_payload(root, arm=arm, seeds={"world_seed": None}, **changes)
        client.started = client.ok("session_start", payload)
        yield client


def feed_three(client):
    client.ok("experience_add", {"pieces": [piece(1), piece(2), piece(3)]})
    client.ok("end_feed")


def ask(client, item_id, mode, text=ASK, options=OPTIONS):
    extra = {} if mode == "gen" else {"options": list(options)}
    return client.ok("ask", {"item_id": item_id, "question": text, "mode": mode, **extra})


def refused_ask(client, item_id, mode, text=ASK, options=OPTIONS):
    extra = {} if mode == "gen" else {"options": list(options)}
    return client.refused("ask", {"item_id": item_id, "question": text, "mode": mode, **extra})


def call_rows(root):
    return calls(metrics(root))


# --- (1) 등록표와 능력 -----------------------------------------------------------------


def test_the_table_gives_the_transformer_adapter():
    assert registry.load_group_adapter("transformer") is TransformerAdapter


@pytest.mark.parametrize("arm", ARMS)
def test_the_adapter_of_each_arm_tells_diff_and_reopen_only(tmp_path, arm, monkeypatch):
    """어댑터 자신의 말이다. session_start의 응답은 runtime이 받지 않는 능력을 뺀 뒤의 것이다."""
    told, real = [], TransformerAdapter.capabilities

    def capabilities(self):
        told.append((self._arm, real(self).names))
        return real(self)

    monkeypatch.setattr(TransformerAdapter, "capabilities", capabilities)
    with session(tmp_path, arm, Opener()):
        pass
    assert set(told) == {(arm, ("diff", "reopen_feed"))}


@pytest.mark.parametrize("arm", ARMS)
def test_both_arms_open_with_diff_and_reopen_only(tmp_path, arm):
    with session(tmp_path, arm, Opener()) as client:
        assert client.started["capabilities"] == ["diff", "reopen_feed"]
        assert client.started["arm_manifest_sha256"] == arm_manifest_sha256(
            arm_settings(arm, False)
        )


@pytest.mark.parametrize(
    "arm", ["np0", "agent", "base-agent", "ctx-trunc"]
)  # fmt: skip
def test_closed_arms_are_refused(tmp_path, arm):
    with running(adapter=TransformerAdapter, open_backend=Opener()) as client:
        response = client.send("session_start", start_payload(tmp_path, arm=arm))
    assert response.error.code == ARM_NOT_AVAILABLE and "P0-2부터" in response.error.message
    assert not (tmp_path / "runs").exists()


@pytest.mark.parametrize(
    ("group", "arm", "code"),
    [
        ("hope", "hope", ARM_NOT_AVAILABLE),
        ("melete", "mel-full", GROUP_NOT_AVAILABLE),
    ],
)  # fmt: skip
def test_unavailable_group_and_arm_are_refused(tmp_path, group, arm, code):
    with running(open_backend=Opener(), groups=registry.GROUP_ADAPTERS) as client:
        response = client.send("session_start", start_payload(tmp_path, group=group, arm=arm))
    assert response.error.code == code and "P1부터" in response.error.message
    assert not (tmp_path / "runs").exists()


def test_the_registered_hope_arm_starts_and_can_reopen_feed(tmp_path):
    opener = Opener()
    assert registry.load_group_adapter("hope") is HopeAdapter
    with running(open_backend=opener, groups=registry.GROUP_ADAPTERS) as client:
        payload = start_payload(
            tmp_path,
            group="hope",
            arm="hope-nosleep",
            seeds={"world_seed": None},
        )
        started = client.ok("session_start", payload)
        assert started["capabilities"] == ["reopen_feed"]
        client.ok("shutdown")
    assert len(opener.backends) == 1
    assert client.exit_code == 0


def test_the_two_arms_differ_only_in_the_settings_and_the_context(tmp_path):
    seen = {}
    for arm in ARMS:
        opener = Opener(replies=["glowed froze"])
        with session(tmp_path / arm, arm, opener) as client:
            feed_three(client)
            ask(client, "i1", "gen")
            ask(client, "i2", "choice-pmi")
        (backend,) = opener.backends
        seen[arm] = [(kind, *rest[1:]) for kind, *rest in backend.asked]
    assert seen["base"] == seen["ctx-full"]
    for template in (False, True):
        first, second = (arm_settings(arm, template) for arm in ARMS)
        assert {key for key in first if first[key] != second[key]} == {"arm", "context"}


# --- (2) prompt --------------------------------------------------------------------


@pytest.mark.parametrize("arm", ARMS)
@pytest.mark.parametrize("mode", ["gen", "choice-gen"])
def test_the_generating_modes_make_one_call_with_the_written_prompt(tmp_path, arm, mode):
    opener = Opener()
    with session(tmp_path, arm, opener) as client:
        feed_three(client)
        (backend,) = opener.backends
        assert backend.forwards == 0 and call_rows(tmp_path) == []  # 투입 구간의 호출은 0건
        answer = ask(client, "i1", mode)
        client.ok("shutdown")
    expected = (GEN if mode == "gen" else CHOICE)[arm]
    assert backend.asked == [("generate", expected, 40, 0)]
    assert (answer["raw_text"], answer["retry_texts"], answer["response_kind"]) == (
        "glowed", [], "answer"
    )  # fmt: skip
    assert len(call_rows(tmp_path)) == 1


@pytest.mark.parametrize("arm", ARMS)
@pytest.mark.parametrize(
    ("record", "prefix"), [(None, " "), ({"chat_template_sha256": doubles.HASH}, "")]
)
def test_choice_pmi_scores_each_option_twice(tmp_path, arm, record, prefix):
    opener = Opener(record=record)
    with session(tmp_path, arm, opener) as client:
        feed_three(client)
        answer = ask(client, "i1", "choice-pmi")
        client.ok("shutdown")
    (backend,) = opener.backends
    candidates = tuple(prefix + option for option in OPTIONS)
    assert backend.asked == [("loglik", GEN[arm], candidates), ("loglik", "Answer:", candidates)]
    assert (answer["raw_text"], answer["answer_line"], answer["retry_texts"]) == ("", None, [])
    assert answer["response_kind"] == "answer"
    assert answer["logprobs_by_option"] == [
        {
            "option_index": index,
            "ll_cond_sum": -1.0 - index,
            "ll_prior_sum": -0.5 - index,
            "n_tokens": 2 if option == "not stated" else 1,
        }
        for index, option in enumerate(OPTIONS)
    ]
    rows = metrics(tmp_path)
    assert [(row["call_kind"], row["retry_index"]) for row in calls(rows)] == [("loglik", 0)] * 10
    assert answer_requests(rows) == 1


# --- (3) 한도 ---------------------------------------------------------------------


def files_under(folder):
    """폴더 아래의 파일 전부. 읽지 못하는 폴더는 OSError로 드러난다."""
    for path in folder.iterdir():
        if path.is_dir():
            yield from files_under(path)
        else:
            yield path


def tokens_of(tiny_dir, text: str) -> int:
    spec = BackendSpec("fcl-tests/random-init-tiny", None, "cpu", "float32", 8192)
    return open_backend(spec, object(), model_dir=tiny_dir).count_tokens(text)


@contextmanager
def tiny_session(root, tiny_dir, arm, served_w, *, forwards=None):
    """무작위 초기화 소형 모델의 실제 backend로 도는 세션. `forwards`에는 층 0이 돈 수를 쌓는다."""

    def opener(*args, **kwargs):
        backend = open_backend(*args, **kwargs)
        if forwards is not None:
            backend._model.model.layers[0].register_forward_hook(lambda *_: forwards.append(1))
        return backend

    config = RunConfig(model_dir=str(tiny_dir))
    with running(adapter=TransformerAdapter, open_backend=opener, config=config) as client:
        payload = start_payload(
            root, arm=arm, base=TINY, served_w=served_w, seeds={"world_seed": None}
        )
        client.started = client.ok("session_start", payload)
        yield client


def feed_words(client, count=3):
    client.ok("experience_add", {"pieces": [piece(n) for n in range(1, count + 1)]})
    client.ok("end_feed")


@pytest.mark.parametrize("mode", ["gen", "choice-pmi"])
def test_the_answer_room_fits_exactly_or_nothing_is_called(tmp_path, tiny_dir, mode):
    n = tokens_of(tiny_dir, GEN["ctx-full"])
    forwards: list[int] = []
    with tiny_session(tmp_path / "over", tiny_dir, "ctx-full", n + 39, forwards=forwards) as client:
        feed_words(client)
        answer = ask(client, "i1", mode)
        client.ok("shutdown")
    assert (answer["response_kind"], answer["raw_text"], answer["answer_line"]) == (
        "unavailable", "", None
    )  # fmt: skip
    assert answer.get("logprobs_by_option") is None
    assert answer["trace"] == {
        "unavailable": {
            "reason": "context limit", "tokens_in": n, "reserve_tokens": 40, "served_w": n + 39,
            "text_sha256": sha256_hex(GEN["ctx-full"].encode()),
        }
    }  # fmt: skip
    run = tmp_path / "over/runs/r1"
    assert forwards == [] and call_rows(tmp_path / "over") == []
    assert (run / "outputs/calls.jsonl").read_bytes() == b""
    assert not any(b"Question:" in path.read_bytes() for path in files_under(run))
    (unavailable,) = events(tmp_path / "over", "unavailable")
    assert {k: v for k, v in unavailable.items() if k != "at"} == {
        "event": "unavailable", "tier": "in", "item_id": "i1", "ask_index": 1,
        "text_sha256": sha256_hex(GEN["ctx-full"].encode()), "tokens_in": n,
        "reserve_tokens": 40, "served_w": n + 39,
    }  # fmt: skip

    with tiny_session(tmp_path / "fits", tiny_dir, "ctx-full", n + 40, forwards=forwards) as client:
        feed_words(client)
        answer = ask(client, "i1", mode)
        client.ok("shutdown")
    assert answer["response_kind"] != "unavailable" and forwards
    assert call_rows(tmp_path / "fits")


def test_choice_gen_is_measured_with_its_longer_prompt(tmp_path, tiny_dir):
    n, longer = (tokens_of(tiny_dir, GEN["ctx-full"]), tokens_of(tiny_dir, CHOICE["ctx-full"]))
    assert longer > n
    with tiny_session(tmp_path / "short", tiny_dir, "ctx-full", longer + 39) as client:
        feed_words(client)
        assert ask(client, "i1", "choice-gen")["response_kind"] == "unavailable"
        assert ask(client, "i2", "gen")["response_kind"] != "unavailable"
    with tiny_session(tmp_path / "long", tiny_dir, "ctx-full", longer + 40) as client:
        feed_words(client)
        assert ask(client, "i1", "choice-gen")["response_kind"] != "unavailable"


def test_a_candidate_over_the_window_is_an_error_and_not_unavailable(tmp_path, tiny_dir):
    n = tokens_of(tiny_dir, GEN["ctx-full"])
    long_option = " ".join(["glowed"] * 60)
    assert tokens_of(tiny_dir, long_option) > 40
    options = [long_option, "froze", "sank", "rang", "not stated"]
    with tiny_session(tmp_path, tiny_dir, "ctx-full", n + 40) as client:
        feed_words(client)
        assert refused_ask(client, "i1", "choice-pmi", options=options) == BAD_REQUEST
        assert ask(client, "i2", "gen")["response_kind"] != "unavailable"
    (failed,) = events(tmp_path, "ask-failed")
    assert (failed["item_id"], failed["error_code"]) == ("i1", BAD_REQUEST)
    assert {row["item_or_piece_id"] for row in call_rows(tmp_path)} == {"i2"}


def test_a_retry_that_would_not_fit_is_skipped(tmp_path):
    words = len(GEN["ctx-full"].split())
    opener = Opener(replies=["glowed froze"])  # 형식 실패다
    with session(tmp_path, "ctx-full", opener, served_w=words + 40) as client:
        feed_three(client)
        answer = ask(client, "i1", "gen")
        client.ok("shutdown")
    (backend,) = opener.backends
    assert [call[3] for call in backend.asked] == [0]
    assert (answer["raw_text"], answer["retry_texts"]) == ("glowed froze", [])  # 첫 답이 남는다
    assert (answer["answer_line"], answer["response_kind"]) == ("glowed froze", "answer")
    # 재질문의 글은 「Answer one value only.」와 「Answer:」의 낱말만큼 길다
    skipped = answer["trace"]["retry_skipped"]
    assert skipped["tokens_in"] > words and skipped["served_w"] == words + 40
    assert (skipped["reason"], skipped["reserve_tokens"]) == ("context limit", 40)
    assert [row["retry_index"] for row in call_rows(tmp_path)] == [0]


# --- (4) 재질문 --------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["gen", "choice-gen"])
def test_a_format_failure_is_asked_again_once_and_keeps_the_state(tmp_path, mode):
    opener = Opener(replies=["glowed froze", "glowed"])
    with session(tmp_path, "ctx-full", opener) as client:
        feed_three(client)
        before = client.digest()
        answer = ask(client, "i1", mode)
        assert client.digest() == before
        client.ok("shutdown")
    (backend,) = opener.backends
    prompt = (GEN if mode == "gen" else CHOICE)["ctx-full"]
    again = f"{prompt} glowed froze\nAnswer with one value only.\nAnswer:"
    assert backend.asked == [("generate", prompt, 40, 0), ("generate", again, 40, 1)]
    assert (answer["raw_text"], answer["retry_texts"]) == ("glowed froze", ["glowed"])
    assert (answer["answer_line"], answer["response_kind"]) == ("glowed", "answer")
    assert [row["retry_index"] for row in call_rows(tmp_path)] == [0, 1]
    assert answer_requests(metrics(tmp_path)) == 2  # 재질문도 답 생성 요청이다


@pytest.mark.parametrize(
    ("replies", "count", "kind"),
    [
        (["", ""], 2, "answer"),  # 두 번째도 실패해도 더 묻지 않는다
        (["not stated"], 1, "hold"),
        (["Kade"], 1, "answer"),
        (["The information does not say"], 1, "hold"),
    ],
)
def test_the_retry_happens_only_when_needed(tmp_path, replies, count, kind):
    opener = Opener(replies=list(replies))
    with session(tmp_path, "base", opener) as client:
        feed_three(client)
        answer = ask(client, "i1", "gen")
        client.ok("shutdown")
    (backend,) = opener.backends
    assert len(backend.asked) == count and answer["response_kind"] == kind


def test_choice_pmi_never_asks_again(tmp_path):
    opener = Opener(replies=["glowed froze"])
    with session(tmp_path, "ctx-full", opener) as client:
        feed_three(client)
        ask(client, "i1", "choice-pmi")
        ask(client, "i2", "choice-pmi")
        client.ok("shutdown")
    assert [row["retry_index"] for row in call_rows(tmp_path)] == [0] * 20


def stream_pieces(world, rendering="doc"):
    return files.read_stream(world / files.STREAM_FILES[rendering])


def world_pieces(world, count):
    return [
        {"kind": "doc", "text": p.text, "session": p.session, "seq": p.seq, "piece_id": p.piece_id}
        for p in stream_pieces(world)[:count]
    ]


def questions_of(world, mode):
    form = "gen" if mode == "gen" else "choice"
    return files.read_questions(world / files.QUESTION_FILES[form], form)


@pytest.mark.parametrize("arm", ARMS)
def test_the_order_of_the_questions_does_not_change_an_answer(tmp_path, tiny_dir, world, arm):
    asked = [(q, mode) for mode in ("gen", "choice-gen") for q in questions_of(world, mode)[:4]]
    found = {}
    for name, order in (("forward", asked), ("back", asked[::-1])):
        with tiny_session(tmp_path / name, tiny_dir, arm, 8192) as client:
            client.ok("experience_add", {"pieces": world_pieces(world, 3)})
            client.ok("end_feed")
            found[name] = {
                (q.item_id, mode): ask(client, f"{q.item_id}-{mode}", mode, q.question, q.options)
                for q, mode in order
            }
    assert found["forward"] == found["back"]


# --- (6) arm 설정 ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("arm", "context"), [("base", "none"), ("ctx-full", "all-pieces-newline")]
)
@pytest.mark.parametrize(("template", "prefix"), [(True, ""), (False, " ")])
def test_the_arm_settings_are_these(arm, context, template, prefix):
    assert arm_settings(arm, template) == {
        "arm": arm,
        "context": context,
        "prompt_template_sha256": PROMPT_TEMPLATE_SHA256,
        "chat_template_applied": template,
        "max_new_tokens": 40,
        "stop_rule": "newline-after-text",
        "retry_limit": 1,
        "answer_reserve_tokens": 40,
        "pmi_prior_context": "Answer:",
        "pmi_option_prefix": prefix,
    }


def test_every_setting_changes_the_hash():
    settings = arm_settings("ctx-full", True)
    digest = arm_manifest_sha256(settings)
    changed = {
        "arm": "base", "context": "none", "prompt_template_sha256": "0" * 64,
        "chat_template_applied": False, "max_new_tokens": 41, "stop_rule": "eos-only",
        "retry_limit": 0, "answer_reserve_tokens": 41, "pmi_prior_context": "Reply:",
        "pmi_option_prefix": " ",
    }  # fmt: skip
    assert set(changed) == set(settings)
    for key, value in changed.items():
        assert arm_manifest_sha256({**settings, key: value}) != digest, key


def test_the_stop_rule_is_the_default_of_the_backend():
    default = inspect.signature(TorchBackend.generate).parameters["stop_rule"].default
    assert arm_settings("base", True)["stop_rule"] == default


@pytest.mark.parametrize("template", [1, None, "a" * 64])
def test_the_template_flag_is_a_boolean(template):
    with pytest.raises(ContractError):
        arm_settings("base", template)


@pytest.mark.parametrize("arm", ARMS)
def test_the_sealed_hash_is_the_settings_of_the_opened_backend(tmp_path, tiny_dir, arm):
    with tiny_session(tmp_path, tiny_dir, arm, 2048) as client:
        feed_words(client, 1)
        ask(client, "i1", "gen")
        client.ok("shutdown")
    manifest = read_manifest(tmp_path / "runs/r1")
    assert manifest["model"]["chat_template_sha256"] is not None
    digest = arm_manifest_sha256(arm_settings(arm, True))
    assert manifest["execution"]["arm_manifest_sha256"] == digest
    assert client.started["arm_manifest_sha256"] == digest


# --- (7) 요청의 재현 ---------------------------------------------------------------


@pytest.mark.parametrize("arm", ARMS)
@pytest.mark.parametrize("mode", ["gen", "choice-gen", "choice-pmi"])
@pytest.mark.parametrize("record", [None, {"chat_template_sha256": doubles.HASH}])
def test_the_backend_gets_what_request_parts_builds(tmp_path, arm, mode, record):
    opener = Opener(record=record)
    with session(tmp_path, arm, opener) as client:
        feed_three(client)
        ask(client, "i1", mode)
    pieces = [files.Piece("s1", n, f"p{n}", f"Piece {n}.") for n in (1, 2, 3)]
    question = files.Question("i1", ASK, tuple(OPTIONS))
    parts = request_parts(arm, pieces, question, mode, chat_template=record is not None)
    (backend,) = opener.backends
    if mode == "choice-pmi":
        candidates = tuple(parts["continuations"])
        assert backend.asked == [
            ("loglik", parts["context"], candidates),
            ("loglik", parts["prior_context"], candidates),
        ]
    else:
        assert backend.asked == [("generate", parts["prompt"], parts["max_new_tokens"], 0)]
        assert parts["stop_rule"] == "newline-after-text"


@pytest.mark.parametrize("arm", ARMS)
def test_the_raw_records_carry_the_hash_of_the_rebuilt_request(tmp_path, tiny_dir, world, arm):
    """무작위 초기화 소형 모델. 채점기의 question_match가 기대는 것이다."""
    cuts = files.read_cuts(world / files.CUTS_FILE)["doc"]
    config = world_config(
        *(cuts[tier]["pieces"] for tier in ("in", "near", "over2")), model_dir=str(tiny_dir)
    )
    expected: dict[tuple[str, str], list[str]] = {}
    with running(adapter=TransformerAdapter, open_backend=None, config=config) as client:
        payload = start_payload(tmp_path, arm=arm, base=TINY, served_w=8192)
        client.ok("session_start", payload)
        fed = 0
        for tier, reopen in (("in", False), ("near", True), ("over2", True)):
            count = cuts[tier]["pieces"]
            extra = {"reopen": True} if reopen else {}
            client.ok("experience_add", {"pieces": world_pieces(world, count)[fed:], **extra})
            client.ok("end_feed")
            fed = count
            for mode in ("gen", "choice-gen", "choice-pmi"):
                for question in questions_of(world, mode):
                    if question.item_id not in cuts[tier]["item_ids"]:
                        continue
                    ask_id = f"{question.item_id}-{mode}"
                    ask(client, ask_id, mode, question.question, question.options)
                    parts = request_parts(
                        arm, stream_pieces(world)[:count], question, mode, chat_template=True
                    )
                    text = parts.get("prompt", parts.get("context"))
                    expected[ask_id, tier] = [sha256_hex(text.encode())]
                    if mode == "choice-pmi":
                        prior = sha256_hex(parts["prior_context"].encode())
                        expected[ask_id, tier] = expected[ask_id, tier] * 5 + [prior] * 5
        client.ok("shutdown")
    assert doubles.done(tmp_path)["status"] == "OK"
    rows = {row["call_index"]: row for row in call_rows(tmp_path)}
    tier_of = {
        (r["clock_id"], r["segment_seq"]): r["tier"]
        for r in metrics(tmp_path)
        if r["row_type"] == "segment"
    }
    found: dict[tuple[str, str], list[str]] = {}
    for line in lines(tmp_path / "runs/r1/outputs/calls.jsonl"):
        row = rows[line["call_index"]]
        key = line["item_or_piece_id"], tier_of[row["clock_id"], row["segment_seq"]]
        found.setdefault(key, []).append(line["prompt_sha256"])
    # 재질문의 줄은 첫 요청 뒤에 붙는다
    assert {key: hashes[: len(expected[key])] for key, hashes in found.items()} == expected


def test_a_base_request_is_the_same_in_every_tier(world):
    cuts = files.read_cuts(world / files.CUTS_FILE)["doc"]
    stream = stream_pieces(world)
    question = questions_of(world, "choice-gen")[0]
    counts = [cuts[tier]["pieces"] for tier in ("in", "near", "over2")]
    for mode in ("gen", "choice-gen", "choice-pmi"):
        base = [
            request_bytes("base", stream[:n], question, mode, chat_template=True) for n in counts
        ]
        full = [
            request_bytes("ctx-full", stream[:n], question, mode, chat_template=True)
            for n in counts
        ]
        assert len(set(base)) == 1
        assert len(set(full)) == len(set(counts))


def test_a_choice_mode_needs_the_options():
    question = files.Question("i1", ASK)
    for mode in ("choice-gen", "choice-pmi"):
        with pytest.raises(ContractError):
            request_parts("base", [], question, mode, chat_template=True)
    with pytest.raises(ContractError):
        request_parts("base", [], question, "cloze", chat_template=True)

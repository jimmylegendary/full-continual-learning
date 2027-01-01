"""backend의 호출 시험: 생성, 후보 채점, 은닉 상태, autograd, 계량, 원시 출력, 구조 상수.

모델은 **무작위 초기화 소형 모델**이다. 이 시험이 보이는 것은 호출의 정확성이지 답의 품질이
아니다. 기대값은 backend를 거치지 않고 transformers로 따로 연 같은 파일의 모델에서 계산한다.
블록 안의 token 수와 횟수는 손으로 센 것이다. 멈춤 규칙은 출력 token을 정해 둔 대역
(`ScriptedModelDouble`)으로 본다.
"""

from __future__ import annotations

import gc
import hashlib
import math
from contextlib import nullcontext, suppress
from types import SimpleNamespace

import pytest
import torch
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    DynamicCache,
    LlamaConfig,
    LlamaForCausalLM,
    StaticCache,
)

from fcl.contracts import errors, ledger
from fcl.contracts.adapter import BackendSpec, LowRankDelta
from fcl.contracts.canon import json_bytes
from fcl.contracts.clock import SegmentClock
from fcl.contracts.errors import ContractError
from fcl.contracts.ledger import (
    ModelShape,
    check_row,
    estimate_autograd_tflop,
    estimate_tflop,
)
from fcl.contracts.meter import MeterContext, MeterRecorder
from fcl.runtime.backend import arch, torch_backend
from fcl.runtime.backend.loader import open_backend
from fcl.runtime.backend.torch_backend import GenerationWithLogprobs, TorchBackend
from tests.p0 import tiny_model

TINY = "fcl-tests/random-init-tiny"
PROMPT = "Kade is the clerk at the mill. Who is the clerk?"


@pytest.fixture(scope="module")
def tiny_dir(tmp_path_factory):
    """무작위 초기화 소형 모델 폴더."""
    root = tmp_path_factory.mktemp("tiny-calls")
    tiny_model.build_tiny_tokenizer(tiny_model.default_corpus()[:400], root / "tokenizer", 700)
    return tiny_model.build_tiny_model(root / "tokenizer", root / "model", 3)


@pytest.fixture(scope="module")
def reference(tiny_dir):
    """backend를 거치지 않고 같은 파일에서 연 모델과 tokenizer."""
    model = AutoModelForCausalLM.from_pretrained(tiny_dir, local_files_only=True).eval()
    return model, AutoTokenizer.from_pretrained(tiny_dir, local_files_only=True)


class Rig:
    """backend, 계량기의 행, 원시 출력."""

    def __init__(self, tiny_dir, *, served_w=8192, meter=None, raw=True, raw_sink=None, **given):
        self.rows: list[dict] = []
        self.raws: list[dict] = []
        clock = SegmentClock("r1")
        clock.open("task", "in")
        context = MeterContext(item_or_piece_id="q1", context_limit=served_w)
        self.recorder = MeterRecorder(clock, self.rows.append, context)
        self.backend = open_backend(
            BackendSpec(TINY, None, "cpu", "float32", served_w),
            self.recorder if meter is None else meter(self.recorder),
            model_dir=tiny_dir,
            raw_sink=(raw_sink or self.raws.append) if raw else None,
            **given,
        )
        # 모델 통째와 층의 forward를 모두 센다. 층이 하나라도 돌면 연산을 한 것이다
        self.forwards: list[str] = []
        model = self.backend._model
        for name, module in [("whole", model), *model.model.named_modules()]:
            module.register_forward_hook(lambda *args, name=name: self.forwards.append(name))


@pytest.fixture
def rig(tiny_dir):
    return Rig(tiny_dir)


class RaisingMeter:
    """`fail_at`번째 기록에서 예산 예외를 낸다."""

    def __init__(self, recorder, fail_at):
        self.recorder, self.fail_at, self.count = recorder, fail_at, 0

    def call(self, call_kind, **fields):
        self.count += 1
        if self.count == self.fail_at:
            raise ContractError(errors.BUDGET_EXCEEDED, "calls")
        self.recorder.call(call_kind, **fields)


def ids_of(tokenizer, prompt: str) -> list[int]:
    text = tokenizer.apply_chat_template(
        [{"role": "user", "content": prompt}], tokenize=False, add_generation_prompt=True
    )
    return tokenizer(text, add_special_tokens=False)["input_ids"]


def templated(tokenizer, prompt: str) -> str:
    return tokenizer.apply_chat_template(
        [{"role": "user", "content": prompt}], tokenize=False, add_generation_prompt=True
    )


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def reference_score(model, context_ids, continuation_ids) -> float:
    full = torch.tensor([context_ids + continuation_ids])
    with torch.no_grad():
        logprobs = torch.log_softmax(model(input_ids=full).logits[0].float(), dim=-1)
    start = len(context_ids)
    return float(
        sum(logprobs[start - 1 + i, token] for i, token in enumerate(continuation_ids))
    )


# --- 생성 ----------------------------------------------------------------------------


def test_the_input_count_is_the_templated_length(rig, reference):
    _, tokenizer = reference
    expected = len(ids_of(tokenizer, PROMPT))
    assert rig.backend.count_tokens(PROMPT) == expected
    assert rig.rows == []  # 세는 것은 모델 호출이 아니다
    result = rig.backend.generate(PROMPT, max_new_tokens=4)
    assert result.tokens_in == expected
    assert rig.rows[0]["tokens_in_logical"] == expected
    assert rig.rows[0]["tokens_out"] == len(result.token_ids)
    assert rig.rows[0]["n_forward"] == len(result.token_ids)
    assert rig.rows[0]["call_kind"] == "generate"
    assert "forward_context_tokens" not in rig.rows[0]
    check_row(rig.rows[0])


def test_greedy_generation_repeats_and_matches_the_reference(rig, reference):
    model, tokenizer = reference
    first = rig.backend.generate(PROMPT, max_new_tokens=6)
    second = rig.backend.generate(PROMPT, max_new_tokens=6)
    assert isinstance(first, GenerationWithLogprobs)
    assert first.token_ids == second.token_ids
    assert first.top_logprobs == second.top_logprobs

    ids = ids_of(tokenizer, PROMPT)
    with torch.no_grad():
        for step, token in enumerate(first.token_ids):
            logits = model(input_ids=torch.tensor([ids])).logits[0, -1].float()
            logprobs = torch.log_softmax(logits, dim=-1)
            values, indices = logprobs.topk(5)
            got = first.top_logprobs[step]
            assert [i for i, _ in got] == indices.tolist()
            assert [v for _, v in got] == pytest.approx(values.tolist(), abs=1e-5)
            assert token == indices[0].item()
            ids.append(token)
    assert all(len(top) == 5 for top in first.top_logprobs)


def test_input_plus_output_stops_at_the_served_window(tiny_dir, reference):
    _, tokenizer = reference
    n = len(ids_of(tokenizer, PROMPT))
    rig = Rig(tiny_dir, served_w=n + 4)
    forwards = []
    rig.backend._model.register_forward_hook(lambda *args: forwards.append(1))
    with pytest.raises(ContractError, match="never cut"):
        rig.backend.generate(PROMPT, max_new_tokens=5)
    assert (rig.rows, rig.raws, forwards) == ([], [], [])
    assert rig.backend.generate(PROMPT, max_new_tokens=4).tokens_in == n
    assert len(rig.rows) == 1


@pytest.mark.parametrize(
    "arguments",
    [{"max_new_tokens": 0}, {"max_new_tokens": 2, "retry_index": -1},
     {"max_new_tokens": 2, "stop_rule": "eos"}],
)  # fmt: skip
def test_bad_generation_arguments_call_nothing(rig, arguments):
    with pytest.raises(ContractError):
        rig.backend.generate(PROMPT, **arguments)
    assert rig.rows == []


def test_the_retry_index_reaches_the_row(rig):
    rig.backend.generate(PROMPT, max_new_tokens=2, retry_index=1)
    assert rig.rows[0]["retry_index"] == 1
    assert rig.raws[0]["retry_index"] == 1


@pytest.mark.parametrize(("stop", "kept"), [
    ("eos", 1), ("newline", 1), ("mixed", 2), ("limit", 2),
])  # fmt: skip
def test_the_token_log_probs_are_those_of_the_answer(rig, reference, monkeypatch, stop, kept):
    model, tokenizer = reference
    context = ids_of(tokenizer, PROMPT)
    # 멈춤을 제어하기에 앞서 참조 모델의 실제 greedy token을 구한다.
    selected = []
    with torch.no_grad():
        for _ in range(2):
            logits = model(input_ids=torch.tensor([context + selected]), use_cache=False).logits
            selected.append(logits[0, -1].argmax().item())
        full = model(input_ids=torch.tensor([context + selected]), use_cache=False).logits[0]
        logprobs = torch.log_softmax(full.float(), dim=-1)
    expected = [float(logprobs[len(context) - 1 + i, selected[i]]) for i in range(kept)]
    assert selected[0] != selected[1]
    monkeypatch.setattr(rig.backend, "_eos", frozenset(selected[1:] if stop == "eos" else ()))

    if stop in ("newline", "mixed"):
        decode = rig.backend._decode

        def with_newline(ids):
            if len(ids) == 2:
                # 두 번째 token은 각각 줄바꿈만, 또는 답의 글과 줄바꿈을 함께 담는다.
                return (decode(ids[:1]) if stop == "newline" else decode(ids)) + "\n"
            return decode(ids)

        monkeypatch.setattr(rig.backend, "_decode", with_newline)

    ticks = iter(range(0, 10**9, 1_000_000))
    monkeypatch.setattr(torch_backend, "time", SimpleNamespace(perf_counter_ns=lambda: next(ticks)))
    limit = 2 if stop == "limit" else 3
    answer = rig.backend.generate(PROMPT, max_new_tokens=limit, token_logprobs=True)
    assert answer.token_ids == tuple(selected)
    assert rig.forwards.count("whole") == 2 == rig.rows[0]["n_forward"]
    assert answer.token_logprobs is not None and len(answer.token_logprobs) == kept
    # cache를 잇는 float32 forward와 전체를 한 번에 도는 float32 forward의
    # 이 소형 모델에서 잰 최대 차이는 4.77e-7이다. 두 계산 순서의 반올림 여유를 둔다.
    assert answer.token_logprobs == pytest.approx(expected, abs=1e-5, rel=0)

    observed_raw = json_bytes(rig.raws.pop())
    observed_row = rig.rows.pop()
    observed_forwards = rig.forwards.copy()
    rig.forwards.clear()
    ordinary = rig.backend.generate(PROMPT, max_new_tokens=limit)
    assert ordinary.token_logprobs is None and ordinary.top_logprobs == answer.top_logprobs
    assert json_bytes(rig.raws[0]) == observed_raw
    assert rig.forwards == observed_forwards
    assert json_bytes(rig.rows[0]) == json_bytes({**observed_row, "call_index": 2})
    assert tokenizer(answer.text, add_special_tokens=False)["input_ids"] == selected[:kept]
    (score,) = rig.backend.loglik(PROMPT, [answer.text])
    assert score.n_tokens == kept
    assert sum(answer.token_logprobs) == pytest.approx(score.ll_sum, abs=1e-5 * kept, rel=0)


# --- 멈춤 규칙: 출력 token을 정해 둔 대역 -----------------------------------------------

EOS, NEWLINE, GLOWED, MORE, DOUBLE, MIXED = range(6)


class TableTokenizerDouble:
    """token 번호가 정해진 글인 tokenizer 대역."""

    chat_template = None
    table = ("<eos>", "\n", " glowed", "more", "\n\n", "\n\nglowed\nmore")

    def __call__(self, text, add_special_tokens):
        return {"input_ids": [MORE]}

    def decode(self, ids, skip_special_tokens, clean_up_tokenization_spaces):
        return "".join(self.table[i] for i in ids if not (skip_special_tokens and i == EOS))


class ScriptedModelDouble:
    """부를 때마다 `script`의 다음 token을 가장 높게 내는 대역 모델."""

    def __init__(self, script):
        self.script = script
        self.calls = 0

    def __call__(self, input_ids, past_key_values=None, use_cache=None, logits_to_keep=0):
        logits = torch.zeros(1, 1, len(TableTokenizerDouble.table))
        logits[0, 0, self.script[self.calls]] = 10.0
        self.calls += 1
        return SimpleNamespace(logits=logits, past_key_values="cache")


def scripted(script, eos=(EOS,), raw_sink=None):
    rows = []
    clock = SegmentClock("r1")
    clock.open("task", "in")
    model = ScriptedModelDouble(script)
    backend = TorchBackend(
        model,
        TableTokenizerDouble(),
        spec=BackendSpec("fcl-tests/double", None, "cpu", "float32", 100),
        meter=MeterRecorder(clock, rows.append, MeterContext(item_or_piece_id="q1")),
        model_record={},
        model_max_context=100,
        weights_origin="random-init",
        shape=ModelShape(1, 1, 1.0, 1.0),
        eos_token_ids=eos,
        raw_sink=raw_sink,
    )
    return backend, model, rows


@pytest.mark.parametrize(
    ("script", "tokens", "text"),
    [
        # 앞의 줄바꿈 둘에서 멈추지 않고 glowed 뒤의 줄바꿈에서 멈춘다
        ([NEWLINE, NEWLINE, GLOWED, NEWLINE, MORE], 4, "glowed"),
        ([DOUBLE, GLOWED, NEWLINE, MORE], 3, "glowed"),
        ([MIXED, MORE], 1, "glowed"),  # 줄바꿈과 글자가 한 token에
        ([GLOWED, EOS, MORE], 2, "glowed"),  # 종료 token
        ([EOS, MORE], 1, ""),
    ],
)
def test_newline_after_text(script, tokens, text):
    backend, model, rows = scripted(script)
    result = backend.generate("p", max_new_tokens=len(script))
    assert result.token_ids == tuple(script[:tokens])
    assert result.text == text
    assert model.calls == tokens
    assert rows[0]["tokens_out"] == tokens


def test_newlines_only_run_to_the_output_limit():
    backend, _, _ = scripted([NEWLINE] * 8)
    result = backend.generate("p", max_new_tokens=4)
    assert result.token_ids == (NEWLINE,) * 4
    assert result.text == ""


def test_trimmed_leading_whitespace_still_has_a_log_prob():
    backend, _, _ = scripted([NEWLINE, GLOWED, NEWLINE])
    result = backend.generate("p", max_new_tokens=3, token_logprobs=True)
    assert result.text == "glowed"
    assert result.token_logprobs == tuple(top[0][1] for top in result.top_logprobs[:2])


def test_the_output_limit_ends_text_without_a_newline():
    backend, _, _ = scripted([GLOWED, MORE, NEWLINE])
    assert backend.generate("p", max_new_tokens=2).text == "glowedmore"


def test_eos_only_does_not_stop_at_a_newline():
    backend, _, _ = scripted([NEWLINE, GLOWED, NEWLINE, MORE, EOS, MORE])
    result = backend.generate("p", max_new_tokens=6, stop_rule="eos-only")
    assert result.token_ids == (NEWLINE, GLOWED, NEWLINE, MORE, EOS)
    assert result.text == "glowed\nmore"


# --- 후보 채점 ---------------------------------------------------------------------


def test_candidate_scores_match_the_direct_computation(rig, reference):
    model, tokenizer = reference
    context_ids = ids_of(tokenizer, "Kade reports to")
    continuations = [" Bo", " Threa and Ko", " d"]
    scores = rig.backend.loglik("Kade reports to", continuations)
    assert len(scores) == 3
    for continuation, score in zip(continuations, scores):
        ids = tokenizer(continuation, add_special_tokens=False)["input_ids"]
        assert score.n_tokens == len(ids)
        assert score.ll_sum == pytest.approx(
            reference_score(model, context_ids, ids), abs=1e-5
        )
    rows = rig.rows
    assert [row["call_kind"] for row in rows] == ["loglik"] * 3
    assert [row["tokens_in_logical"] for row in rows] == [len(context_ids)] * 3
    assert [row["tokens_out"] for row in rows] == [s.n_tokens for s in scores]
    assert rows[0]["tokens_in_logical"] == rig.backend.count_tokens("Kade reports to")
    for row in rows:
        check_row(row)


def test_every_candidate_is_recorded_after_its_forward(tiny_dir):
    log: list[str] = []

    class LoggingMeter:
        def __init__(self, recorder):
            self.recorder = recorder

        def call(self, call_kind, **fields):
            log.append("record")
            self.recorder.call(call_kind, **fields)

    rig = Rig(tiny_dir, meter=LoggingMeter)
    rig.backend._model.register_forward_hook(lambda *args: log.append("forward"))
    rig.backend.loglik("Kade reports to", [" Bo", " Ko", " d"])
    assert log == ["forward", "record"] * 3


def test_a_budget_error_of_the_meter_stops_after_the_second_forward(tiny_dir):
    rig = Rig(tiny_dir, meter=lambda recorder: RaisingMeter(recorder, 2))
    forwards = []
    rig.backend._model.register_forward_hook(lambda *args: forwards.append(1))
    with pytest.raises(ContractError) as caught:
        rig.backend.loglik("Kade reports to", [" Bo", " Ko", " d"])
    assert caught.value.code == errors.BUDGET_EXCEEDED
    assert len(forwards) == 2
    assert len(rig.raws) == 2  # 넘긴 연산의 원시 출력도 남는다
    assert len(rig.rows) == 1


def test_a_budget_error_of_the_meter_leaves_generate(tiny_dir):
    rig = Rig(tiny_dir, meter=lambda recorder: RaisingMeter(recorder, 1))
    with pytest.raises(ContractError) as caught:
        rig.backend.generate(PROMPT, max_new_tokens=3)
    assert caught.value.code == errors.BUDGET_EXCEEDED
    assert [raw["call_kind"] for raw in rig.raws] == ["generate"]


def test_a_context_and_candidate_over_the_window_call_nothing(tiny_dir, reference):
    _, tokenizer = reference
    n = len(ids_of(tokenizer, "D"))
    long = " Bo Threa Ko"
    cont = len(tokenizer(long, add_special_tokens=False)["input_ids"])
    rig = Rig(tiny_dir, served_w=n + cont - 1)
    with pytest.raises(ContractError, match="never cut"):
        rig.backend.loglik("D", [" d", long])  # 첫 후보는 들어가지만 둘째가 넘는다
    assert rig.rows == []
    rig = Rig(tiny_dir, served_w=n + cont)
    assert len(rig.backend.loglik("D", [long])) == 1


@pytest.mark.parametrize("continuations", ["abc", [""], [3]])
def test_bad_candidates_are_refused(rig, continuations):
    with pytest.raises(ContractError):
        rig.backend.loglik("D", continuations)
    assert rig.rows == []


# --- token을 보는 자리: 모델을 부르지 않는다 ------------------------------------------------

TEXTS = [PROMPT, "Kade reports to", " Bo", "glowed\n\nfroze", "가나다 — 7.5%", " "]


@pytest.mark.parametrize("text", TEXTS)
def test_encode_gives_the_tokens_the_model_would_get(rig, reference, text):
    _, tokenizer = reference
    forwards = []
    hook = rig.backend._model.register_forward_hook(lambda *args: forwards.append(1))
    framed = rig.backend.encode(text, template=True)
    bare = rig.backend.encode(text, template=False)
    counted = rig.backend.count_tokens(text)
    hook.remove()
    assert (forwards, rig.rows, rig.raws) == ([], [], [])
    assert type(framed) is tuple and type(bare) is tuple
    assert framed == tuple(ids_of(tokenizer, text)) and len(framed) == counted
    assert bare == tuple(tokenizer(text, add_special_tokens=False)["input_ids"])
    (score,) = rig.backend.loglik("Kade reports to", [text])
    assert len(bare) == score.n_tokens
    assert framed != bare


def test_encode_refuses_what_the_calls_refuse(rig):
    for text in ("", 3, None):
        with pytest.raises(ContractError) as caught:
            rig.backend.encode(text, template=False)
        assert caught.value.code == errors.BAD_REQUEST
    with pytest.raises(ContractError):
        rig.backend.encode(3, template=True)
    with pytest.raises(TypeError):
        rig.backend.encode("a")  # 틀을 씌울지 말하지 않았다


def test_the_stop_tokens_are_those_that_stop(rig, reference):
    _, tokenizer = reference
    assert rig.backend.stop_token_ids == (tokenizer.convert_tokens_to_ids("<|im_end|>"),)
    backend, model, _ = scripted([MORE, DOUBLE, GLOWED], eos=(DOUBLE, EOS, DOUBLE))
    assert backend.stop_token_ids == (EOS, DOUBLE)  # 겹치지 않고 오름차순이다
    assert backend.generate("p", max_new_tokens=3).token_ids == (MORE, DOUBLE)
    assert model.calls == 2


def test_no_candidates_make_no_call(rig):
    assert rig.backend.loglik("D", []) == ()
    assert rig.rows == []


# --- 원시 출력 ----------------------------------------------------------------------


def test_the_raw_sink_gets_one_record_of_each_model_operation(rig, reference):
    _, tokenizer = reference
    result = rig.backend.generate(PROMPT, max_new_tokens=3)
    score = rig.backend.loglik("Kade reports to", [" Bo"])[0]
    generated, scored = rig.raws
    assert generated == {
        "call_kind": "generate",
        "prompt_sha256": sha(PROMPT),
        "input_sha256": sha(templated(tokenizer, PROMPT)),
        "tokens_in": result.tokens_in,
        "token_ids": list(result.token_ids),
        "text": result.text,
        "top_logprobs": [[list(pair) for pair in top] for top in result.top_logprobs],
        "retry_index": 0,
    }
    assert scored == {
        "call_kind": "loglik",
        "prompt_sha256": sha("Kade reports to"),
        "input_sha256": sha(templated(tokenizer, "Kade reports to")),
        "tokens_in": len(ids_of(tokenizer, "Kade reports to")),
        "continuation_sha256": sha(" Bo"),
        "ll_sum": score.ll_sum,
        "n_tokens": score.n_tokens,
    }
    for raw in rig.raws:
        json_bytes(raw)


def test_the_raw_records_name_the_text_that_was_given(rig):
    """template을 적용하기 전의 글이다. 적용한 뒤의 글의 hash와 다르다."""
    again = PROMPT + " Answer with one line."
    rig.backend.generate(PROMPT, max_new_tokens=2)
    rig.backend.generate(again, max_new_tokens=2, retry_index=1)
    rig.backend.loglik("Kade reports to", [" Bo", " Ko", " d"])
    given = [(raw["call_kind"], raw["prompt_sha256"]) for raw in rig.raws]
    assert given == [
        ("generate", sha(PROMPT)),
        ("generate", sha(again)),
        *[("loglik", sha("Kade reports to"))] * 3,
    ]
    assert all(raw["prompt_sha256"] != raw["input_sha256"] for raw in rig.raws)


def every_operation(backend) -> dict:
    """모델을 부르는 네 가지 길."""

    def block():
        with backend.autograd() as model:
            model(input_ids=torch.tensor([[3, 4]]))

    return {
        "generate": lambda: backend.generate(PROMPT, max_new_tokens=2),
        "loglik": lambda: backend.loglik("Kade reports to", [" Bo", " Ko"]),
        "hidden": lambda: backend.activations("Kade", hidden=[0]),
        "train": block,
    }


def test_every_operation_is_metered_before_its_raw_record(tiny_dir):
    log: list[tuple[str, str]] = []

    class LoggingMeter:
        def __init__(self, recorder):
            self.recorder = recorder

        def call(self, call_kind, **fields):
            log.append(("row", call_kind))
            self.recorder.call(call_kind, **fields)

    rig = Rig(
        tiny_dir, meter=LoggingMeter, raw_sink=lambda raw: log.append(("raw", raw["call_kind"]))
    )
    for call in every_operation(rig.backend).values():
        call()
    kinds = ["generate", "loglik", "loglik", "hidden", "train"]
    assert log == [(what, kind) for kind in kinds for what in ("row", "raw")]


@pytest.mark.parametrize("kind", ["generate", "loglik", "hidden", "train"])
def test_the_error_of_the_meter_comes_before_that_of_the_raw_sink(tiny_dir, kind):
    seen = []

    def failing(raw):
        seen.append(raw["call_kind"])
        raise OSError("the disk is full")

    rig = Rig(tiny_dir, meter=lambda recorder: RaisingMeter(recorder, 1), raw_sink=failing)
    with pytest.raises(ContractError) as caught:
        every_operation(rig.backend)[kind]()
    assert caught.value.code == errors.BUDGET_EXCEEDED
    assert seen == [kind]  # 원시 기록도 시도했다
    rig = Rig(tiny_dir, raw_sink=failing)
    with pytest.raises(OSError, match="disk"):
        every_operation(rig.backend)[kind]()
    assert [row["call_kind"] for row in rig.rows] == [kind]


# --- 연산을 받는 때 --------------------------------------------------------------------


class Gate:
    """`before_op`의 대역. 닫혀 있으면 센 다음 거부한다."""

    def __init__(self):
        self.open, self.refused, self.asked = True, 0, 0

    def __call__(self):
        self.asked += 1
        if not self.open:
            self.refused += 1
            raise ContractError(errors.BAD_REQUEST, "not now")


@pytest.mark.parametrize("kind", ["generate", "loglik", "hidden", "train"])
def test_an_operation_that_is_not_accepted_runs_nothing(tiny_dir, kind):
    gate = Gate()
    rig = Rig(tiny_dir, before_op=gate)
    gate.open = False
    with pytest.raises(ContractError, match="not now"):
        every_operation(rig.backend)[kind]()
    assert (rig.rows, rig.raws, rig.forwards, gate.refused) == ([], [], [], 1)
    gate.open = True  # 거부가 backend를 망가뜨리지 않는다
    every_operation(rig.backend)[kind]()
    assert rig.rows and rig.forwards


def test_every_forward_of_a_block_is_asked_for(tiny_dir):
    gate = Gate()
    rig = Rig(tiny_dir, before_op=gate)
    with rig.backend.autograd() as model:
        assert gate.asked == 1  # 들어갈 때
        model(input_ids=torch.tensor([[3, 4]]))
        gate.open = False
        with pytest.raises(ContractError, match="not now"):
            model(input_ids=torch.tensor([[3, 4, 5]]))
    (row,) = rig.rows
    assert (row["n_forward"], row["tokens_in_logical"]) == (1, 2)
    assert rig.forwards.count("whole") == 1


def test_what_makes_no_forward_is_not_asked_for(tiny_dir):
    gate = Gate()
    rig = Rig(tiny_dir, before_op=gate)
    gate.open = False
    assert rig.backend.loglik("D", []) == ()
    rig.backend.count_tokens(PROMPT)
    rig.backend.encode(PROMPT, template=True)
    rig.backend.weights_sha256()
    assert gate.asked == 0


def test_without_a_raw_sink_nothing_happens(tiny_dir):
    rig = Rig(tiny_dir, raw=False)
    rig.backend.generate(PROMPT, max_new_tokens=2)
    assert len(rig.rows) == 1


# --- 연산 안에서 다시 부른 모델 -----------------------------------------------------------------


def work_of(rows) -> list[dict]:
    """행에서 시계의 값과 문항을 뺀 것."""
    names = ("call_kind", "tokens_in_logical", "tokens_in_uncached", "tokens_cache_read",
             "tokens_out", "n_forward", "n_backward", "tflop_est", "retry_index")  # fmt: skip
    return [{name: row[name] for name in names} for row in rows]


def plain(result):
    """견줄 수 있는 값으로 바꾼 연산의 결과."""
    if hasattr(result, "hidden"):
        return {layer: state.tolist() for layer, state in result.hidden.items()}
    return result


# 연산과, 그 연산의 forward마다 한 번 불리는 hook을 거는 자리
PLACES = {
    "a layer of generate": ("generate", lambda m: m.model.layers[1].register_forward_hook),
    "a layer of loglik": ("loglik", lambda m: m.model.layers[1].register_forward_hook),
    "a layer of activations": ("hidden", lambda m: m.model.layers[1].register_forward_hook),
    "after the model of generate": ("generate", lambda m: m.register_forward_hook),
    "after the model of loglik": ("loglik", lambda m: m.register_forward_hook),
    "before the model of generate": ("generate", lambda m: m.register_forward_pre_hook),
    "before the model of loglik": ("loglik", lambda m: m.register_forward_pre_hook),
    "after the body of activations": ("hidden", lambda m: m.model.register_forward_hook),
    "before the body of activations": ("hidden", lambda m: m.model.register_forward_pre_hook),
}
AGAIN = torch.tensor([[3, 4, 5]])


def call_again(model, codes, call=lambda model: model(input_ids=AGAIN)):
    """모델을 다시 부르고 예외를 잡는 hook. 다시 부른 것 안에서는 부르지 않는다."""
    inside = []

    def hook(*args):
        if inside:
            return
        inside.append(True)
        try:
            call(model)
            codes.append(None)
        except ContractError as error:
            codes.append(error.code)
        finally:
            inside.clear()

    return hook


@pytest.mark.parametrize(
    "call", [lambda model: model(input_ids=AGAIN), lambda model: model.forward(input_ids=AGAIN)]
)
@pytest.mark.parametrize("place", PLACES)
def test_the_model_is_not_called_again_inside_an_operation(tiny_dir, place, call):
    """무작위 초기화 소형 모델. 층 0에 건 hook이 실제로 돈 몸통을 backend와 따로 센다."""
    kind, register = PLACES[place]
    alone, rig = Rig(tiny_dir), Rig(tiny_dir)
    expected = every_operation(alone.backend)[kind]()
    codes = []
    model = rig.backend._model
    hook = register(model)(call_again(model, codes, call))
    result = every_operation(rig.backend)[kind]()  # hook이 예외를 잡았으므로 그대로 끝난다
    hook.remove()
    ran = rig.forwards.count("layers.0")
    assert codes == [errors.BAD_REQUEST] * ran and ran > 0
    assert ran == sum(row["n_forward"] for row in rig.rows)
    assert plain(result) == plain(expected)
    assert work_of(rig.rows) == work_of(alone.rows) and rig.raws == alone.raws
    assert rig.forwards == alone.forwards


@pytest.mark.parametrize("opened", ["around the operation", "inside the hook"])
def test_a_block_does_not_let_the_model_in_again(rig, opened):
    codes = []
    backend = rig.backend
    around, inside = backend.autograd, nullcontext
    if opened == "inside the hook":
        around, inside = inside, around

    def again(model):
        with inside():
            model(input_ids=AGAIN)

    layer = backend._model.model.layers[1]
    hook = layer.register_forward_hook(call_again(backend._model, codes, again))
    with around():
        backend.loglik("D", [" Bo"])
    hook.remove()
    assert codes == [errors.BAD_REQUEST]
    assert rig.forwards.count("layers.0") == 1
    assert sorted((row["call_kind"], row["n_forward"]) for row in rig.rows) == [
        ("loglik", 1), ("train", 0)
    ]  # fmt: skip


def test_a_model_called_again_inside_a_forward_of_a_block_is_a_forward_of_the_block(rig):
    codes = []
    with rig.backend.autograd() as model:
        hook = model.model.layers[1].register_forward_hook(call_again(model, codes))
        model(input_ids=torch.tensor([[3, 4, 5, 6, 7]]))
        hook.remove()
    assert codes == [None]  # 거부되지 않았다
    (row,) = rig.rows
    assert (row["n_forward"], row["tokens_in_logical"]) == (2, 5 + 3)
    assert rig.forwards.count("layers.0") == 2


def test_an_operation_called_inside_a_hook_has_its_own_row(tiny_dir):
    alone, rig = Rig(tiny_dir), Rig(tiny_dir)
    expected = alone.backend.generate(PROMPT, max_new_tokens=2)
    codes = []
    layer = rig.backend._model.model.layers[1]
    hook = layer.register_forward_hook(
        call_again(rig.backend, codes, lambda backend: backend.loglik("D", [" Bo"]))
    )
    assert rig.backend.generate(PROMPT, max_new_tokens=2) == expected
    hook.remove()
    assert codes == [None, None]
    assert [(row["call_kind"], row["n_forward"]) for row in rig.rows] == [
        ("loglik", 1), ("loglik", 1), ("generate", 2)
    ]  # fmt: skip
    assert rig.forwards.count("layers.0") == 4
    assert work_of(rig.rows[2:]) == work_of(alone.rows)


# --- 예외로 끝난 연산 --------------------------------------------------------------------------


def break_off(rig, at: int, error: BaseException):
    """층 0이 `at`번째로 돈 바로 뒤에 `error`를 내는 hook. 돈 수는 `rig.forwards`가 따로 센다."""
    ran = []

    def hook(*args):
        ran.append(1)
        if len(ran) == at:
            raise error

    return rig.backend._model.model.layers[0].register_forward_hook(hook)


def start_over(rig) -> tuple[list[dict], list[dict]]:
    """지금까지의 행과 원시 줄을 돌려주고 비운다. 돈 수도 0부터 센다."""
    kept = rig.rows[:], rig.raws[:]
    for noted in (rig.rows, rig.raws, rig.forwards):
        noted.clear()
    return kept


@pytest.mark.parametrize("error", [RuntimeError("the hook broke"), KeyboardInterrupt()])
@pytest.mark.parametrize("k", [1, 3])
def test_a_generation_that_breaks_off_leaves_its_row(rig, reference, k, error):
    """무작위 초기화 소형 모델. k번째 forward가 끊기면 나온 token은 k−1개다."""
    _, tokenizer = reference
    whole = rig.backend.generate(PROMPT, max_new_tokens=4, retry_index=1)
    assert len(whole.token_ids) >= 3
    (_,), (full,) = start_over(rig)
    hook = break_off(rig, k, error)
    with pytest.raises(type(error)) as caught:
        rig.backend.generate(PROMPT, max_new_tokens=4, retry_index=1)
    hook.remove()
    assert caught.value is error
    (row,), (raw,) = rig.rows, rig.raws
    check_row(row)
    assert row["n_forward"] == k == rig.forwards.count("layers.0")
    assert (row["tokens_in_logical"], row["tokens_out"]) == (whole.tokens_in, k - 1)
    assert (row["call_kind"], row["retry_index"]) == ("generate", 1) and row["wall_ms"] > 0
    assert row["tflop_est"] == estimate_tflop(rig.backend.shape, whole.tokens_in, k - 1)
    said = tokenizer.decode(whole.token_ids[: k - 1], skip_special_tokens=True)
    assert raw == {
        **full,
        "token_ids": list(whole.token_ids[: k - 1]),
        "text": said.lstrip().split("\n")[0],
        "top_logprobs": full["top_logprobs"][: k - 1],
    }
    json_bytes(raw)
    # 다음 생성은 전과 같다
    assert rig.backend.generate(PROMPT, max_new_tokens=4, retry_index=1) == whole
    assert rig.raws[1:] == [full]


def test_the_text_so_far_is_in_the_raw_record():
    """대역의 글이 다 떨어지면 셋째 forward가 예외로 끝난다."""
    raws = []
    backend, _, rows = scripted([GLOWED, MORE], raw_sink=raws.append)
    with pytest.raises(IndexError):
        backend.generate("p", max_new_tokens=4)
    assert [(row["n_forward"], row["tokens_out"]) for row in rows] == [(3, 2)]
    assert [(raw["token_ids"], raw["text"]) for raw in raws] == [([GLOWED, MORE], "glowedmore")]


def test_a_candidate_that_breaks_off_leaves_its_row(rig):
    given = ("Kade reports to", [" Bo", " Threa and Ko", " d"])
    rig.backend.loglik(*given)
    rows, raws = start_over(rig)
    error = RuntimeError("the hook broke")
    hook = break_off(rig, 2, error)
    with pytest.raises(RuntimeError) as caught:
        rig.backend.loglik(*given)
    hook.remove()
    assert caught.value is error
    assert rig.forwards.count("layers.0") == 2  # 셋째 후보는 채점하지 않았다
    assert work_of(rig.rows) == work_of(rows[:2])
    assert rig.raws == [raws[0], {**raws[1], "ll_sum": None}]
    for row, raw in zip(rig.rows, rig.raws):
        check_row(row)
        json_bytes(raw)


def test_activations_that_break_off_leave_their_row(rig):
    rig.backend.activations("Kade", hidden=[1], ffn=[0])
    rows, raws = start_over(rig)
    error = RuntimeError("the hook broke")
    hook = break_off(rig, 1, error)
    hooks = hooks_on(rig.backend)
    with pytest.raises(RuntimeError) as caught:
        rig.backend.activations("Kade", hidden=[1], ffn=[0])
    assert caught.value is error and hooks_on(rig.backend) == hooks
    hook.remove()
    assert rig.forwards.count("layers.0") == 1
    assert work_of(rig.rows) == work_of(rows) and rig.raws == raws
    check_row(rig.rows[0])


@pytest.mark.parametrize("kind", ["generate", "loglik", "hidden"])
def test_the_error_of_the_meter_comes_before_the_one_that_broke_the_operation_off(
    tiny_dir, kind
):
    rig = Rig(tiny_dir, meter=lambda recorder: RaisingMeter(recorder, 1))
    error = RuntimeError("the hook broke")
    hook = break_off(rig, 1, error)
    with pytest.raises(ContractError) as caught:
        every_operation(rig.backend)[kind]()
    hook.remove()
    assert caught.value.code == errors.BUDGET_EXCEEDED
    assert caught.value.__context__ is error
    assert [raw["call_kind"] for raw in rig.raws] == [kind]


@pytest.mark.parametrize("kind", ["generate", "loglik", "hidden"])
def test_an_operation_that_ends_before_the_model_is_called_has_no_row(rig, monkeypatch, kind):
    def fail(ids):
        raise RuntimeError("the device is gone")

    monkeypatch.setattr(rig.backend, "_tensor", fail)
    with pytest.raises(RuntimeError, match="device"):
        every_operation(rig.backend)[kind]()
    assert (rig.rows, rig.raws, rig.forwards) == ([], [], [])


@pytest.mark.parametrize("kind", ["generate", "loglik", "hidden"])
def test_the_refusal_of_a_model_called_again_ends_the_operation(rig, kind):
    """hook이 그 예외를 잡지 않는다. 끊긴 forward도 행에 있다."""
    hook = rig.backend._model.model.layers[1].register_forward_hook(
        lambda *args: rig.backend._model(input_ids=AGAIN)
    )
    with pytest.raises(ContractError, match="not called again") as caught:
        every_operation(rig.backend)[kind]()
    hook.remove()
    assert caught.value.code == errors.BAD_REQUEST
    assert [(row["call_kind"], row["n_forward"]) for row in rig.rows] == [(kind, 1)]
    assert rig.forwards.count("layers.0") == 1


# --- 은닉 상태 ----------------------------------------------------------------------


def test_activations_read_the_layers_in_the_contract_shape(rig, reference):
    model, tokenizer = reference
    ids = ids_of(tokenizer, "Kade")
    got = rig.backend.activations("Kade", hidden=[0, 1], ffn=[0, 1])
    with torch.no_grad():
        states = model(input_ids=torch.tensor([ids]), output_hidden_states=True).hidden_states
        first = model.model.layers[0]
        embedded = model.model.embed_tokens(torch.tensor([ids]))
        down_inputs = []
        hook = first.mlp.down_proj.register_forward_pre_hook(
            lambda module, args: down_inputs.append(args[0])
        )
        first(embedded, position_embeddings=model.model.rotary_emb(
            embedded, torch.arange(len(ids))[None]))  # fmt: skip
        hook.remove()

    assert set(got.hidden) == set(got.ffn) == {0, 1}
    assert got.hidden[0].shape == got.hidden[1].shape == (len(ids), 32)
    assert got.ffn[0].shape == (len(ids), 64)  # [token, down_proj의 입력 차원]
    # HF의 hidden_states[i+1]은 i번째 층의 출력이다(마지막 층은 norm을 지난 것이라 뺀다)
    assert torch.allclose(got.hidden[0], states[1][0], atol=1e-5)
    assert torch.allclose(got.ffn[0], down_inputs[0][0], atol=1e-5)
    row = rig.rows[0]
    assert (row["call_kind"], row["tokens_in_logical"], row["tokens_out"]) == (
        "hidden",
        len(ids),
        0,
    )
    check_row(row)
    assert rig.raws[0] == {
        "call_kind": "hidden",
        "input_sha256": sha(templated(tokenizer, "Kade")),
        "tokens_in": len(ids),
        "hidden_layers": [0, 1],
        "ffn_layers": [0, 1],
    }


@pytest.mark.parametrize("layers", [[2], [-1]])
def test_a_layer_that_is_not_there_is_refused(rig, layers):
    with pytest.raises(ContractError, match="layer"):
        rig.backend.activations("Kade", hidden=layers)
    assert rig.rows == []


# --- autograd ------------------------------------------------------------------------


def factors(seed: int = 0, requires_grad: bool = True) -> LowRankDelta:
    """층 0의 down_proj(64 → 32)에 얹는 rank 2 변화량."""
    generator = torch.Generator().manual_seed(seed)
    a = torch.randn(2, 64, generator=generator).mul(0.3).requires_grad_(requires_grad)
    b = torch.randn(32, 2, generator=generator).mul(0.3).requires_grad_(requires_grad)
    return LowRankDelta({"model.layers.0.mlp.down_proj": (a, b)})


def loss_of(model, ids):
    logits = model(input_ids=torch.tensor([ids])).logits[0, -1]
    return -torch.log_softmax(logits, dim=-1)[0]


def test_a_training_step_is_one_row_and_leaves_the_base_weights(rig, reference):
    _, tokenizer = reference
    backend = rig.backend
    delta = factors()
    a, b = delta.factors["model.layers.0.mlp.down_proj"]
    ids = ids_of(tokenizer, PROMPT)
    before = backend.weights_sha256()
    scored_before = backend.loglik(PROMPT, [" Bo"])[0].ll_sum
    backend.generate(PROMPT, max_new_tokens=3)
    backend.activations(PROMPT, hidden=[0])
    backend.attach_delta("d", delta)
    optimizer = torch.optim.SGD([a, b], lr=0.5)
    del rig.rows[:], rig.raws[:]

    with backend.autograd() as model:
        loss_of(model, ids).backward()
        optimizer.step()
    assert a.grad is not None and b.grad is not None
    assert all(p.grad is None and not p.requires_grad for p in model.parameters())

    assert len(rig.rows) == 1
    row = rig.rows[0]
    check_row(row)
    assert (row["call_kind"], row["n_forward"], row["n_backward"]) == ("train", 1, 1)
    assert (row["tokens_in_logical"], row["tokens_out"]) == (len(ids), 0)
    # forward 하나와 backward 하나: 계약의 어림에서 backward는 forward의 2배다
    assert row["tflop_est"] == pytest.approx(
        3 * estimate_tflop(backend.shape, len(ids), 0, 1), rel=1e-12
    )
    assert rig.raws == [
        {"call_kind": "train", "input_sha256": None, "tokens_in": len(ids), "n_forward": 1,
         "n_backward": 1, "grad_tokens_in": len(ids), "grad_n_forward": 1}
    ]  # fmt: skip
    json_bytes(rig.raws[0])

    backend.detach_delta("d")
    assert backend.weights_sha256() == before
    assert backend.loglik(PROMPT, [" Bo"])[0].ll_sum == scored_before
    with torch.no_grad():
        model.lm_head.weight[0, 0] += 1.0  # hash가 기반 파라미터를 보는지의 대조
    assert backend.weights_sha256() != before


def test_a_base_parameter_the_block_made_trainable_is_closed_again(rig):
    with rig.backend.autograd() as model:
        model.lm_head.weight.requires_grad_(True)
        loss_of(model, [3, 4]).backward()
        assert model.lm_head.weight.grad is not None
    assert all(p.grad is None and not p.requires_grad for p in model.parameters())


def test_forwards_and_backwards_are_counted(rig):
    backend = rig.backend
    backend.attach_delta("d", factors())
    with backend.autograd("sleep") as model:
        first = loss_of(model, [3, 4])
        second = loss_of(model, [5, 6, 7])
        (first + second).backward()
    with backend.autograd() as model:
        for ids in ([3, 4], [5]):
            loss_of(model, ids).backward()
    with backend.autograd() as model:
        a, b = factors(1).factors["model.layers.0.mlp.down_proj"]
        backend.replace_delta("d", LowRankDelta({"model.layers.0.mlp.down_proj": (a, b)}))
        torch.autograd.grad(loss_of(model, [3, 4]), [a, b])
    with backend.autograd() as model:
        loss_of(model, [3])  # backward 없는 forward
    got = [(r["call_kind"], r["n_forward"], r["n_backward"], r["tokens_in_logical"])
           for r in rig.rows]  # fmt: skip
    assert got == [
        ("sleep", 2, 1, 5),
        ("train", 2, 2, 3),
        ("train", 1, 1, 2),
        ("train", 1, 0, 1),
    ]


def one_step(model):
    loss_of(model, [3, 4, 5]).backward()


def teacher_and_student(model):
    with torch.no_grad():
        model(input_ids=torch.tensor([[3, 4, 5, 6, 7]]))
    loss_of(model, [3, 4]).backward()


def two_backwards(model):
    loss = loss_of(model, [3, 4, 5])
    loss.backward(retain_graph=True)
    loss.backward()


def no_backward(model):
    loss_of(model, [3, 4, 5])


def two_rows_at_once(model):
    model(input_ids=torch.tensor([[3, 4, 5], [6, 7, 8]])).logits.sum().backward()


def gradient_from_a_hook(model):
    """gradient를 끈 forward 안의 hook이 다시 켰다. 어느 forward의 것인지 몰라 전부로 센다."""

    def add(module, args, output):
        with torch.enable_grad():
            return output + torch.zeros(1, requires_grad=True)

    hook = model.lm_head.register_forward_hook(add)
    with torch.no_grad():
        logits = model(input_ids=torch.tensor([[3, 4, 5]])).logits
    hook.remove()
    logits.sum().backward()


def teacher_and_a_hook(model):
    """gradient를 끈 forward 둘. 뒤의 것 안에서만 hook이 켠다."""
    with torch.no_grad():
        model(input_ids=torch.tensor([[3, 4, 5, 6, 7]]))
    gradient_from_a_hook(model)


def student_and_a_hook(model):
    """gradient를 켠 forward와, hook 안에서만 켠 forward. backward는 하나씩이다."""
    loss_of(model, [3, 4]).backward()
    gradient_from_a_hook(model)


@pytest.mark.parametrize(
    ("step", "tokens", "n_forward", "grad_tokens", "grad_n_forward", "n_backward"),
    [
        (one_step, 3, 1, 3, 1, 1),
        (teacher_and_student, 7, 2, 2, 1, 1),
        (two_backwards, 3, 1, 3, 1, 2),
        (no_backward, 3, 1, 3, 1, 0),
        (two_rows_at_once, 6, 1, 6, 1, 1),
        (gradient_from_a_hook, 3, 1, 3, 1, 1),
        (teacher_and_a_hook, 8, 2, 8, 2, 1),  # 어느 forward의 것인지 몰라 teacher까지 든다
        (student_and_a_hook, 5, 2, 2, 1, 2),  # 켠 채 들어간 것만 든다
    ],
)
def test_forwards_with_gradient_are_counted_apart(
    rig, step, tokens, n_forward, grad_tokens, grad_n_forward, n_backward
):
    rig.backend.attach_delta("d", factors())
    with rig.backend.autograd() as model:
        step(model)
    (row,), (raw,) = rig.rows, rig.raws
    check_row(row)
    counted = {"tokens_in": tokens, "n_forward": n_forward, "n_backward": n_backward,
               "grad_tokens_in": grad_tokens, "grad_n_forward": grad_n_forward}  # fmt: skip
    assert raw == {"call_kind": "train", "input_sha256": None, **counted}
    assert (row["tokens_in_logical"], row["n_forward"], row["n_backward"]) == (
        tokens, n_forward, n_backward
    )  # fmt: skip
    assert row["tflop_est"] == estimate_autograd_tflop(rig.backend.shape, **counted)
    if not n_backward:  # backward가 없으면 forward만의 값이다
        assert row["tflop_est"] == estimate_tflop(rig.backend.shape, 3, 0, 1)


def test_the_flops_of_a_block_that_mixes_in_a_hook(rig):
    """손으로 센 token과 횟수에서 바로 낸 값. 앞의 것은 위쪽 어림이고, 뒤의 것에는 hook 안에서만 켠
    forward(token 3)의 backward 몫이 없다."""
    rig.backend.attach_delta("d", factors())
    for step in (teacher_and_a_hook, student_and_a_hook):
        with rig.backend.autograd() as model:
            step(model)
    shape = rig.backend.shape
    first, second = [row["tflop_est"] for row in rig.rows]
    assert first == pytest.approx(3 * estimate_tflop(shape, 8, 0, 2), rel=1e-12)
    assert first == pytest.approx(1.173504e-06, rel=1e-9)
    # backward 둘을 token 2의 forward 하나에 잡는다
    backward = 2 * 2 * estimate_tflop(shape, 2, 0, 1)
    assert second == pytest.approx(estimate_tflop(shape, 5, 0, 2) + backward, rel=1e-12)
    assert second == pytest.approx(7.5584e-07, rel=1e-9)


def test_an_empty_block_is_a_row_without_work(rig):
    with rig.backend.autograd():
        pass
    assert (rig.rows[0]["n_forward"], rig.rows[0]["tflop_est"]) == (0, 0.0)


def test_a_backward_that_starts_inside_a_layer_is_counted(rig):
    backend = rig.backend
    backend.attach_delta("d", factors())
    seen = []
    with backend.autograd() as model:
        hook = model.model.layers[1].mlp.down_proj.register_forward_pre_hook(
            lambda module, args: seen.append(args[0])
        )
        model(input_ids=torch.tensor([[3, 4]]))
        hook.remove()
        seen[0].sum().backward()  # 층 안의 활성에서 시작한 backward
    assert rig.rows[0]["n_backward"] == 1


def test_the_backends_own_calls_inside_a_block_have_their_own_rows(rig):
    backend = rig.backend
    with backend.autograd() as model:
        backend.loglik("D", [" Bo"])
        backend.generate(PROMPT, max_new_tokens=2)
        loss_of(model, [3, 4])
    assert [(r["call_kind"], r["n_forward"]) for r in rig.rows][-1] == ("train", 1)
    assert [r["call_kind"] for r in rig.rows] == ["loglik", "generate", "train"]


def test_a_block_that_raises_is_still_recorded(rig):
    with pytest.raises(RuntimeError, match="boom"), rig.backend.autograd() as model:
        loss_of(model, [3, 4])
        raise RuntimeError("boom")
    assert [r["n_forward"] for r in rig.rows] == [1]


def test_the_model_cannot_be_called_outside_the_backend(rig):
    with rig.backend.autograd() as model:
        pass
    with pytest.raises(ContractError, match="only through the backend"):
        model(input_ids=torch.tensor([[1]]))
    with pytest.raises(ContractError, match="only through the backend"):
        model.model(input_ids=torch.tensor([[1]]))


HIDDEN = torch.zeros(1, 2, 32)  # [줄, token, 은닉 차원]
PARTS = {
    "layer": lambda m: m.model.layers[0](
        HIDDEN, position_embeddings=(torch.ones(1, 2, 8), torch.zeros(1, 2, 8))
    ),
    "mlp": lambda m: m.model.layers[1].mlp(HIDDEN),
    "lm_head": lambda m: m.lm_head(HIDDEN),
    "embedding": lambda m: m.model.embed_tokens(torch.tensor([[1, 2]])),
    "body": lambda m: m.model(input_ids=torch.tensor([[1, 2]])),
    "forward": lambda m: m.model.layers[1].mlp.down_proj.forward(torch.zeros(1, 2, 64)),
}


@pytest.mark.parametrize("part", PARTS)
def test_a_part_of_the_model_is_not_called_by_itself(rig, reference, part):
    PARTS[part](reference[0])  # 이 호출은 감싸지 않은 모델에서는 된다
    with rig.backend.autograd() as model:
        with pytest.raises(ContractError, match="only through the backend") as caught:
            PARTS[part](model)
        assert caught.value.code == errors.BAD_REQUEST
        with torch.no_grad(), pytest.raises(ContractError, match="only through the backend"):
            PARTS[part](model)
        assert rig.forwards == []
        model(input_ids=torch.tensor([[1, 2]]))  # 통째 forward 안에서는 모두 불린다
    with pytest.raises(ContractError, match="only through the backend"):
        PARTS[part](model)
    assert rig.forwards.count("whole") == 1
    assert [row["tokens_in_logical"] for row in rig.rows] == [2]


def test_a_forward_of_a_block_is_as_long_as_the_served_window(tiny_dir):
    rig = Rig(tiny_dir, served_w=5)

    def refused(model, **inputs):
        before = list(rig.forwards)
        with pytest.raises(ContractError, match="never cut") as caught:
            model(**inputs)
        assert caught.value.code == errors.BAD_REQUEST and rig.forwards == before

    with rig.backend.autograd() as model:
        model(input_ids=torch.tensor([[1, 2, 3, 4, 5]]))
        model(input_ids=torch.tensor([[1, 2, 3], [4, 5, 6]]))  # 합은 6이지만 한 줄은 3이다
        model(inputs_embeds=torch.zeros(1, 5, 32))
        cache = model(input_ids=torch.tensor([[1, 2, 3]]), use_cache=True).past_key_values
        refused(model, input_ids=torch.tensor([[1, 2, 3, 4, 5, 6]]))
        refused(model, input_ids=torch.tensor([[1, 2, 3, 4, 5, 6]] * 2))
        refused(model, inputs_embeds=torch.zeros(1, 6, 32))
        # cache 뒤에 잇는 forward의 길이는 지나간 것까지다
        refused(model, input_ids=torch.tensor([[4, 5, 6]]), past_key_values=cache)
        model(input_ids=torch.tensor([[4, 5]]), past_key_values=cache)
    (row,), (raw,) = rig.rows, rig.raws
    check_row(row)
    # 5 + 2 × 3 + 5 + 3 + (cache의 3 + 2). cache의 3은 다시 계산하지 않았다
    assert (row["n_forward"], row["tokens_in_logical"]) == (5, 24)
    assert row["forward_context_tokens"] == [5, 3, 5, 3, 5]
    assert (row["tokens_cache_read"], row["tokens_in_uncached"]) == (3, 21)
    assert (raw["tokens_in"], raw["grad_tokens_in"]) == (24, 24)
    assert row["tflop_est"] == estimate_tflop(rig.backend.shape, 24, 0, 5)


def test_the_tokens_of_a_cache_are_counted_for_every_row_of_the_batch(rig):
    """gradient를 끈 forward(2줄 × 3)의 cache에 켠 forward(2줄 × 2)를 잇는다."""
    rig.backend.attach_delta("d", factors())
    with rig.backend.autograd() as model:
        with torch.no_grad():
            first = model(input_ids=torch.tensor([[1, 2, 3], [4, 5, 6]]), use_cache=True)
        more = torch.tensor([[7, 8], [9, 10]])
        model(input_ids=more, past_key_values=first.past_key_values).logits.sum().backward()
    (row,), (raw,) = rig.rows, rig.raws
    check_row(row)
    assert row["tokens_in_logical"] == raw["tokens_in"] == 6 + 2 * (3 + 2)
    assert row["forward_context_tokens"] == [3, 5]
    assert (row["tokens_cache_read"], row["tokens_in_uncached"]) == (6, 10)
    assert (raw["grad_tokens_in"], raw["grad_n_forward"], raw["n_backward"]) == (10, 1, 1)
    shape = rig.backend.shape
    assert row["tflop_est"] == pytest.approx(
        estimate_tflop(shape, 16, 0, 2) + 2 * estimate_tflop(shape, 10, 0, 1), rel=1e-12
    )


@pytest.mark.parametrize("kind", ["train", "sleep"])
def test_autograd_records_three_forward_lengths_without_changing_raw(rig, kind):
    with rig.backend.autograd(kind) as model, torch.no_grad():
        for _ in range(3):
            model(input_ids=torch.ones((1, 96), dtype=torch.long))
    (row,), (raw,) = rig.rows, rig.raws
    assert row["forward_context_tokens"] == [96, 96, 96]
    assert row["n_forward"] == raw["n_forward"] == 3
    assert row["tokens_in_logical"] == raw["tokens_in"] == 288
    assert "forward_context_tokens" not in raw


@pytest.mark.parametrize(
    "new_cache",
    [
        lambda config: DynamicCache(),
        lambda config: StaticCache(config=config, max_cache_len=8),  # 길이를 tensor로 준다
    ],
)
def test_an_empty_cache_covers_nothing(rig, new_cache):
    with rig.backend.autograd() as model, torch.no_grad():
        cache = new_cache(model.config)
        model(input_ids=torch.tensor([[1, 2, 3]]), past_key_values=cache)
        model(input_ids=torch.tensor([[4, 5]]), past_key_values=cache)
    (row,), (raw,) = rig.rows, rig.raws
    check_row(row)
    assert (row["tokens_in_logical"], row["tokens_cache_read"]) == (3 + 5, 3)
    assert raw["tokens_in"] == 8 and raw["grad_tokens_in"] == 0
    json_bytes(raw)


def test_a_forward_without_a_batch_of_inputs_is_refused(rig):
    with rig.backend.autograd() as model:
        for inputs in ({}, {"input_ids": torch.tensor([1, 2])}):
            with pytest.raises(ContractError, match="batch dimension"):
                model(**inputs)
    assert rig.forwards == []


def test_backward_after_the_block_is_refused(rig):
    rig.backend.attach_delta("d", factors())
    with rig.backend.autograd() as model:
        loss = loss_of(model, [3, 4])
    with pytest.raises(ContractError, match="outside the autograd block"):
        loss.backward()


def test_blocks_do_not_nest_and_take_a_training_kind(rig):
    with pytest.raises(ContractError, match="call_kind"), rig.backend.autograd("generate"):
        pass
    with rig.backend.autograd():
        with pytest.raises(ContractError, match="nest"), rig.backend.autograd():
            pass
    assert [r["call_kind"] for r in rig.rows] == ["train"]


# --- 닫지 않은 autograd 블록 ---------------------------------------------------------------


def hooks_on(backend) -> int:
    """모델과 층에 걸려 있는 forward hook의 수. 시험이 건 것도 든다."""
    return sum(len(module._forward_hooks) for module in backend._model.modules())


@pytest.fixture
def grad_off():
    """gradient를 끈 thread에서 시작한다. 켜 둔 채가 pytest의 처음이라 되돌렸는지 보이지 않는다."""
    with torch.no_grad():
        yield


def test_a_block_left_open_is_closed_once(rig, grad_off):
    backend = rig.backend
    hooks = hooks_on(backend)
    close_open_block = backend.watch_blocks()
    block = backend.autograd()
    model = block.__enter__()
    for ids in ([3, 4], [5, 6, 7]):
        model(input_ids=torch.tensor([ids]))
    model.lm_head.weight.requires_grad_(True)
    loss_of(model, [8]).backward()
    assert (rig.rows, rig.raws) == ([], []) and hooks_on(backend) > hooks

    assert close_open_block() is True
    (row,), (raw,) = rig.rows, rig.raws
    # 손으로 센 것: forward 셋(2 + 3 + 1 token), backward 하나
    check_row(row)
    assert (row["call_kind"], row["n_forward"], row["n_backward"]) == ("train", 3, 1)
    assert (raw["n_forward"], raw["n_backward"], raw["tokens_in"]) == (3, 1, 6)
    assert hooks_on(backend) == hooks and not torch.is_grad_enabled()
    assert all(p.grad is None and not p.requires_grad for p in model.parameters())
    with pytest.raises(ContractError, match="only through the backend"):
        model(input_ids=torch.tensor([[3]]))

    # 뒤에 스스로 닫아도, 다시 물어도 아무 일이 없다
    assert block.__exit__(None, None, None) is None and close_open_block() is False
    assert (len(rig.rows), len(rig.raws)) == (1, 1) and not torch.is_grad_enabled()
    with backend.autograd() as model:  # 다음 블록은 평소대로다
        block.__exit__(None, None, None)  # 옛 블록이 새 블록을 닫지 않는다
        model(input_ids=torch.tensor([[3]]))
    assert [row["n_forward"] for row in rig.rows] == [3, 1]


def test_a_block_closed_by_the_group_leaves_nothing_to_close(rig):
    for failing in (False, True):
        close_open_block = rig.backend.watch_blocks()
        with suppress(RuntimeError), rig.backend.autograd() as model:
            loss_of(model, [3, 4])
            if failing:
                raise RuntimeError("boom")
        assert close_open_block() is False
    assert [row["n_forward"] for row in rig.rows] == [1, 1]


def test_the_gradient_setting_goes_back_to_that_before_the_call(rig):
    """블록에 들어갈 때의 설정이 아니다: 군이 `no_grad` 안에서 들어갔을 수 있다."""
    for before in (True, False):
        with torch.set_grad_enabled(before):
            close_open_block = rig.backend.watch_blocks()
            torch.set_grad_enabled(not before)
            rig.backend.autograd().__enter__()
            assert close_open_block() is True
            assert torch.is_grad_enabled() is before


def test_a_block_nobody_holds_stays_open_until_it_is_closed(rig):
    close_open_block = rig.backend.watch_blocks()
    rig.backend.autograd().__enter__()(input_ids=torch.tensor([[3, 4]]))
    gc.collect()
    assert rig.rows == []
    assert close_open_block() is True
    assert [row["n_forward"] for row in rig.rows] == [1]


def test_what_fails_while_an_open_block_is_closed_is_not_raised(tiny_dir):
    """예산과 쓰기의 실패는 계량기와 기록기가 안다. 닫는 일은 끝까지 한다."""

    def failing(raw):
        raise OSError("the disk is full")

    for given in ({"meter": lambda recorder: RaisingMeter(recorder, 1)}, {"raw_sink": failing}):
        rig = Rig(tiny_dir, **given)
        hooks = hooks_on(rig.backend)
        close_open_block = rig.backend.watch_blocks()
        rig.backend.autograd().__enter__()
        assert close_open_block() is True and close_open_block() is False
        assert hooks_on(rig.backend) == hooks


def test_a_block_is_entered_once(rig):
    block = rig.backend.autograd()
    with block:
        pass
    with pytest.raises(ContractError, match="once"), block:
        pass
    assert len(rig.rows) == 1


def test_the_recorded_flops_follow_the_contract_formula(rig):
    rig.backend.generate(PROMPT, max_new_tokens=3)
    rig.backend.loglik("D", [" Bo"])
    for row in rig.rows:
        assert row["tflop_est"] == estimate_tflop(
            rig.backend.shape, row["tokens_in_logical"], row["tokens_out"]
        )
        assert math.isfinite(row["tflop_est"]) and row["tflop_est"] > 0


# --- 구조 상수 -----------------------------------------------------------------------


def smollm_config(hidden, intermediate, layers, heads, kv_heads) -> LlamaConfig:
    """base-env-compute E1-1의 구조 표."""
    return LlamaConfig(
        vocab_size=49152,
        hidden_size=hidden,
        intermediate_size=intermediate,
        num_hidden_layers=layers,
        num_attention_heads=heads,
        num_key_value_heads=kv_heads,
        head_dim=64,
        max_position_embeddings=8192,
        tie_word_embeddings=True,
    )


@pytest.mark.parametrize(
    ("config", "name", "body", "embedding", "total"),
    [
        (smollm_config(576, 1536, 30, 9, 3), "HuggingFaceTB/SmolLM2-135M-Instruct", 106.2,
         28.3, 134_515_008),
        (smollm_config(960, 2560, 32, 15, 5), "HuggingFaceTB/SmolLM2-360M-Instruct", 314.6,
         47.2, 361_821_120),
    ],
    ids=["135M", "360M"],
)  # fmt: skip
def test_the_counted_constants_of_the_two_bases(config, name, body, embedding, total):
    """가중치 없이(meta 장치) 만든 구조를 센다. 실제 가중치는 열지 않는다."""
    with torch.device("meta"):
        model = LlamaForCausalLM(config)
    shape = arch.model_shape(model)
    assert (shape.layers, shape.hidden) == (config.num_hidden_layers, config.hidden_size)
    assert round(shape.n_body / 1e6, 1) == body
    assert round(shape.n_emb / 1e6, 1) == embedding
    assert shape.n_body + shape.n_emb == total
    table = ledger.MODEL_SHAPES[name]
    assert (table.layers, table.hidden) == (shape.layers, shape.hidden)
    assert (round(shape.n_body / 1e6, 1), round(shape.n_emb / 1e6, 1)) == (
        round(table.n_body / 1e6, 1),
        round(table.n_emb / 1e6, 1),
    )


def test_the_loaded_backend_counts_its_own_shape(rig, reference):
    model, tokenizer = reference
    assert rig.backend.shape == ModelShape(
        layers=2,
        hidden=32,
        n_body=float(sum(p.numel() for p in model.parameters()) - len(tokenizer) * 32),
        n_emb=float(len(tokenizer) * 32),
    )

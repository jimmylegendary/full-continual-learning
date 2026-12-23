"""backend의 호출 시험: 생성, 후보 채점, 은닉 상태, autograd, 계량, 원시 출력, 구조 상수.

모델은 **무작위 초기화 소형 모델**이다. 이 시험이 보이는 것은 호출의 정확성이지 답의 품질이
아니다. 기대값은 backend를 거치지 않고 transformers로 따로 연 같은 파일의 모델에서 계산한다.
멈춤 규칙은 출력 token을 정해 둔 대역(`ScriptedModelDouble`)으로 본다.
"""

from __future__ import annotations

import hashlib
import math
from types import SimpleNamespace

import pytest
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer, LlamaConfig, LlamaForCausalLM

from fcl.contracts import errors, ledger
from fcl.contracts.adapter import BackendSpec, LowRankDelta
from fcl.contracts.canon import json_bytes
from fcl.contracts.clock import SegmentClock
from fcl.contracts.errors import ContractError
from fcl.contracts.ledger import ModelShape, check_row, estimate_tflop
from fcl.contracts.meter import MeterContext, MeterRecorder
from fcl.runtime.backend import arch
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

    def __init__(self, tiny_dir, *, served_w=8192, meter=None, raw=True):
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
            raw_sink=self.raws.append if raw else None,
        )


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


def scripted(script, eos=(EOS,)):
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
        "input_sha256": sha(templated(tokenizer, PROMPT)),
        "tokens_in": result.tokens_in,
        "token_ids": list(result.token_ids),
        "text": result.text,
        "top_logprobs": [[list(pair) for pair in top] for top in result.top_logprobs],
        "retry_index": 0,
    }
    assert scored == {
        "call_kind": "loglik",
        "input_sha256": sha(templated(tokenizer, "Kade reports to")),
        "tokens_in": len(ids_of(tokenizer, "Kade reports to")),
        "continuation_sha256": sha(" Bo"),
        "ll_sum": score.ll_sum,
        "n_tokens": score.n_tokens,
    }
    for raw in rig.raws:
        json_bytes(raw)


def test_without_a_raw_sink_nothing_happens(tiny_dir):
    rig = Rig(tiny_dir, raw=False)
    rig.backend.generate(PROMPT, max_new_tokens=2)
    assert len(rig.rows) == 1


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
    assert row["tflop_est"] == estimate_tflop(backend.shape, len(ids), 0, 1)
    assert rig.raws == [
        {"call_kind": "train", "input_sha256": None, "tokens_in": len(ids), "n_forward": 1,
         "n_backward": 1}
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

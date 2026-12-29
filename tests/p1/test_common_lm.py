"""기반의 적재, 생성, 일반 글 NLL, 계수기. 모델은 무작위 초기화 소형 모델이다
(그 결과는 판정의 근거가 아니다)."""

from __future__ import annotations

import hashlib
import math

import pytest
import torch
from torch.nn import functional

from experiments.p1.spk1.common import ids, lm, rows
from tests.p1 import tiny_model

CONTEXT = "toy1-main-2000/c3"
# 값 token을 따로 내는 질문 16개. 길이가 서로 다르다.
NAMES = ["Zelmun", "Tormin", "Kevan", "Dravin", "Mosa", "Brenu", "Zimta", "Glako"]
QUESTIONS = [
    (
        f"{CONTEXT}/e{index:02d}/cloak/same",
        "Answer with one word.\nWhat color is " + NAMES[index % 8] + "'s cloak?"
        + " The lamp" * (index % 5),
    )
    for index in range(16)
]
SAME = lm.QuestionGroup(reading="solo", condition="base", kind="same")
MAIN = lm.QuestionGroup(reading="solo", condition="base", kind="diff")


@pytest.fixture(scope="module")
def folder(tmp_path_factory):
    path = tmp_path_factory.mktemp("tiny") / "model"
    tiny_model.build(path, seed=0)
    return path


@pytest.fixture(scope="module")
def base(folder):
    return lm.load_base(folder)


@pytest.fixture(scope="module")
def prompts(base):
    built = [(question, lm.user_prompt_ids(base.tokenizer, text)) for question, text in QUESTIONS]
    assert len({len(ids_) for _, ids_ in built}) >= 5
    return built


def one(loaded, question, prompt, *, counters=None, stop=None, group=SAME, value_ids=None):
    return lm.generate_one(
        loaded.model,
        prompt,
        question_id=question,
        group=group,
        stop_ids=loaded.stop_token_ids if stop is None else stop,
        counters=lm.Counters() if counters is None else counters,
        phase="judgement",
        value_ids=value_ids,
    )


def batch(loaded, items, *, size=8, counters=None, stop=None, group=SAME, value_ids=None):
    return lm.generate_batch(
        loaded.model,
        items,
        group=group,
        batch_size=size,
        stop_ids=loaded.stop_token_ids if stop is None else stop,
        pad_id=loaded.pad_token_id,
        counters=lm.Counters() if counters is None else counters,
        phase="judgement",
        value_ids=value_ids,
    )


class Inputs:
    """모델이 받은 input_ids를 모은다."""

    def __init__(self, model):
        self.seen: list[torch.Tensor] = []
        self.masks: list = []
        self.handle = model.register_forward_pre_hook(self._record, with_kwargs=True)

    def _record(self, module, args, kwargs):
        self.seen.append(kwargs["input_ids"].clone())
        mask = kwargs.get("attention_mask")
        self.masks.append(None if mask is None else mask.clone())

    def __enter__(self):
        return self

    def __exit__(self, *exception):
        self.handle.remove()


# --- 적재 --------------------------------------------------------------------


def test_the_loaded_base_records_the_files_and_the_template(folder, base):
    assert set(base.files) == {p.name for p in folder.iterdir()}
    for name, digest in base.files.items():
        assert digest == hashlib.sha256((folder / name).read_bytes()).hexdigest(), name
    assert base.tokenizer_sha256 == base.files["tokenizer.json"]
    assert base.chat_template_sha256 == hashlib.sha256(
        tiny_model.CHAT_TEMPLATE.encode("utf-8")
    ).hexdigest()
    assert base.stop_token_ids == (base.tokenizer.convert_tokens_to_ids("<|im_end|>"),)
    assert base.context_window == 8192
    assert base.dtype == "float32"
    assert not any(parameter.requires_grad for parameter in base.model.parameters())
    assert torch.are_deterministic_algorithms_enabled()


def test_float64_loads_as_float64(folder):
    loaded = lm.load_base(folder, dtype="float64")
    assert next(loaded.model.parameters()).dtype == torch.float64


def test_only_a_local_folder_is_loaded(tmp_path):
    with pytest.raises(ValueError, match="local"):
        lm.load_base("HuggingFaceTB/SmolLM2-135M-Instruct")
    with pytest.raises(ValueError, match="local"):
        lm.load_base(tmp_path / "missing")


def test_the_prompt_uses_the_template_default_without_our_system_message(base):
    prompt = lm.user_prompt_ids(base.tokenizer, "Answer with one word.\nWhat is it?")
    assert base.tokenizer.decode(prompt) == (
        "<|im_start|>system\nYou are a helpful assistant.<|im_end|>\n"
        "<|im_start|>user\nAnswer with one word.\nWhat is it?<|im_end|>\n"
        "<|im_start|>assistant\n"
    )


def test_the_first_token_of_the_24_values(base):
    found = lm.value_token_ids(base.tokenizer)
    assert list(found) == list(rows.VALUES) and len(found) == 24
    for value, forms in found.items():
        lower = base.tokenizer(value, add_special_tokens=False).input_ids[0]
        capital = base.tokenizer(value.capitalize(), add_special_tokens=False).input_ids[0]
        assert forms == {"lower": lower, "capital": capital}


# --- 하나씩 ------------------------------------------------------------------


def _reference(loaded, prompt, stop):
    """transformers의 greedy 생성."""
    output = loaded.model.generate(
        torch.tensor([prompt]),
        do_sample=False,
        max_new_tokens=16,
        eos_token_id=stop,
        pad_token_id=loaded.pad_token_id,
    )
    return output[0, len(prompt) :].tolist()


def test_batch_one_gives_the_token_ids_of_generate(base, prompts):
    for question, prompt in prompts[:4]:
        found = one(base, question, prompt)
        assert list(found.token_ids) == _reference(base, prompt, list(base.stop_token_ids))


def test_it_stops_at_the_end_token_like_generate(base, prompts):
    question, prompt = prompts[1]
    free = one(base, question, prompt, stop=[])
    assert len(free.token_ids) == 16 and free.stop_reason == "length"
    stop = [free.token_ids[2]]
    cut = one(base, question, prompt, stop=stop)
    first = free.token_ids.index(stop[0])
    assert cut.token_ids == free.token_ids[: first + 1]
    assert cut.stop_reason == "eos"
    assert list(cut.token_ids) == _reference(base, prompt, stop)


def test_batch_one_has_no_padding_token_in_the_input(base, prompts):
    question, prompt = prompts[5]
    assert base.pad_token_id not in prompt
    with Inputs(base.model) as inputs:
        found = one(base, question, prompt)
    assert inputs.seen[0].tolist() == [prompt]
    assert len(inputs.seen) == len(found.token_ids)
    for tensor in inputs.seen:
        assert tensor.shape[0] == 1 and base.pad_token_id not in tensor.tolist()[0]
    assert all(mask is None for mask in inputs.masks)


# --- 묶음 --------------------------------------------------------------------


@pytest.mark.parametrize("attention", ["eager", "sdpa"])
def test_a_batch_of_eight_equals_one_by_one_in_float64(folder, prompts, attention):
    loaded = lm.load_base(folder, dtype="float64", attn_implementation=attention)
    alone = {question: one(loaded, question, prompt) for question, prompt in prompts}
    together = batch(loaded, prompts)
    assert set(together) == set(alone)
    for question, found in together.items():
        assert found.first_logits_finite, question
        assert found.token_ids == alone[question].token_ids, question
        assert found.stop_reason == alone[question].stop_reason


def test_batch_boundaries_follow_the_question_id_order(base, prompts):
    ordered = sorted(prompts)
    shuffled = [ordered[i] for i in (5, 14, 0, 9, 3, 15, 1, 12, 7, 2, 11, 4, 13, 8, 10, 6)]
    with Inputs(base.model) as inputs:
        found = batch(base, shuffled, size=5, stop=[])
    first_calls = [tensor for tensor in inputs.seen if tensor.shape[1] > 1]
    assert [tensor.shape[0] for tensor in first_calls] == [5, 5, 5, 1]
    for tensor, start in zip(first_calls, (0, 5, 10, 15)):
        chunk = ordered[start : start + 5]
        width = max(len(prompt) for _, prompt in chunk)
        assert tensor.tolist() == [
            [base.pad_token_id] * (width - len(prompt)) + prompt for _, prompt in chunk
        ]
    assert found == batch(base, ordered, size=5, stop=[])
    assert list(found) == [question for question, _ in ordered]


def test_the_batch_is_left_padded_with_an_attention_mask(base, prompts):
    with Inputs(base.model) as inputs:
        batch(base, prompts[:3], stop=[])
    widths = [len(prompt) for _, prompt in sorted(prompts[:3])]
    longest = max(widths)
    assert len(set(widths)) > 1
    # 첫 forward: (묶음, 1, query, key). 0이 보는 자리다.
    first = inputs.masks[0]
    assert first.shape == (3, 1, longest, longest)
    for row, width in enumerate(widths):
        seen = first[row, 0] == 0
        padding = longest - width
        assert seen[-1].tolist() == [False] * padding + [True] * width
        for position in range(padding):
            assert seen[position].nonzero().flatten().tolist() == [position]
    # 그다음 forward: 2차원. 새 token 하나만큼 길어진다.
    assert inputs.masks[1].sum(-1).tolist() == [width + 1 for width in widths]


def test_the_main_judgement_group_is_never_batched(base):
    items = [(f"{CONTEXT}/e00/cloak/diff", [1, 2, 3])]
    for condition, branch in (
        ("base", None),
        ("ctx", None),
        ("write", f"{CONTEXT}/s135/down-all-r8/w0123456789ab/k3/i0/solo-p1"),
    ):
        group = lm.QuestionGroup("solo", condition, "diff", branch)
        with pytest.raises(ValueError, match="one at a time"):
            batch(base, items, group=group)
    # 누적 판독의 다른 표면 질문은 보조 생성이다.
    cumulative = lm.QuestionGroup("v5", "base", "diff")
    assert not cumulative.is_main and cumulative.category == "aux"
    assert batch(base, items, group=cumulative)


def test_a_main_question_cannot_be_batched_under_another_label(base):
    items = [(f"{CONTEXT}/e00/cloak/diff", [1, 2, 3])]
    with pytest.raises(ValueError, match="not a same question"):
        batch(base, items, group=SAME)
    with pytest.raises(ValueError, match="not a diff question"):
        one(base, f"{CONTEXT}/e00/cloak/same", [1, 2], group=MAIN)


@pytest.mark.parametrize(
    "arguments",
    [
        ("v6", "base", "diff", None),
        ("solo", "write", "diff", None),
        ("solo", "base", "diff", "x"),
        ("solo", "none", "diff", None),
        ("solo", "base", "other", None),
    ],
)
def test_a_group_that_no_reading_has_is_an_error(arguments):
    with pytest.raises(ValueError):
        lm.QuestionGroup(*arguments)


def test_a_repeated_question_is_an_error(base, prompts):
    with pytest.raises(ValueError, match="twice"):
        batch(base, [prompts[0], prompts[0]])
    with pytest.raises(ValueError):
        batch(base, prompts[:2], size=0)


# --- 유한하지 않은 첫 답 자리 -------------------------------------------------


@pytest.fixture
def poisoned(base):
    """marker token이 든 입력의 첫 답 자리 logit 하나를 NaN으로 만든다."""
    marker = base.tokenizer.convert_tokens_to_ids("Ġweaver")
    assert marker < len(base.tokenizer)

    def hook(module, args, kwargs, output):
        tokens = kwargs["input_ids"]
        if tokens.shape[1] > 1:
            for row in range(tokens.shape[0]):
                if marker in tokens[row].tolist():
                    output.logits[row, -1, 0] = float("nan")
        return output

    handle = base.model.register_forward_hook(hook, with_kwargs=True)
    yield marker
    handle.remove()


def test_only_the_poisoned_generation_is_marked_not_finite(base, prompts, poisoned):
    items = list(prompts[:4])
    target, prompt = items[2]
    items[2] = (target, [*prompt, poisoned])
    values = lm.value_token_ids(base.tokenizer)
    alone = one(base, target, items[2][1], value_ids=values)
    assert alone.first_logits_finite is False
    assert all(
        math.isnan(number) for forms in alone.value_logprobs.values() for number in forms.values()
    )
    together = batch(base, items, value_ids=values)
    assert {q: g.first_logits_finite for q, g in together.items()} == {
        question: question != target for question, _ in items
    }
    other = together[items[0][0]].value_logprobs
    assert all(math.isfinite(n) for forms in other.values() for n in forms.values())
    row = rows.answer_row(
        question_id=target,
        reading="solo",
        condition="base",
        branch_id=None,
        output=lm.decode(base.tokenizer, alone.token_ids),
        output_token_ids=alone.token_ids,
        stop_reason=alone.stop_reason,
        first_logits_finite=alone.first_logits_finite,
        value_logprobs=alone.value_logprobs,
    )
    assert row["value_logprobs_nonfinite"] is True


def test_value_logprobs_are_the_log_softmax_at_the_first_position(base, prompts):
    question, prompt = prompts[0]
    values = lm.value_token_ids(base.tokenizer)
    found = one(base, question, prompt, value_ids=values)
    with torch.no_grad():
        logits = base.model(input_ids=torch.tensor([prompt])).logits[0, -1]
    expected = torch.log_softmax(logits.double(), dim=-1)
    for value, forms in values.items():
        for form, token in forms.items():
            assert found.value_logprobs[value][form] == pytest.approx(
                float(expected[token]), rel=1e-6
            )
    assert found.first_logits_finite is True


def test_the_output_text_has_no_special_tokens(base):
    end = base.stop_token_ids[0]
    token = base.tokenizer.convert_tokens_to_ids("Ġweaver")
    assert lm.decode(base.tokenizer, [token, end]) == " weaver"


# --- 일반 글 -----------------------------------------------------------------


def test_window_nll_sums_255_positions_of_a_256_token_window(base):
    generator = torch.Generator().manual_seed(1)
    window = torch.randint(3, len(base.tokenizer), (256,), generator=generator).tolist()
    counters = lm.Counters()
    total, counted = lm.window_nll(base.model, window, counters=counters, phase="judgement")
    assert counted == 255
    with torch.no_grad():
        logits = base.model(input_ids=torch.tensor([window])).logits[0]
    expected = functional.cross_entropy(
        logits[:-1].float(), torch.tensor(window[1:]), reduction="sum"
    )
    assert total == pytest.approx(float(expected), rel=1e-6)
    assert counters.record() == {
        "judgement": {"general-text": {**dict.fromkeys(lm.COUNT_FIELDS, 0), "forward_calls": 1}}
    }


def test_the_first_token_of_a_window_is_only_a_condition(base):
    window = [5, 6, 7, 8]
    total, counted = lm.window_nll(base.model, window, counters=lm.Counters(), phase="judgement")
    assert counted == 3
    with torch.no_grad():
        logits = base.model(input_ids=torch.tensor([window])).logits[0]
    logprobs = torch.log_softmax(logits.double(), dim=-1)
    assert total == pytest.approx(-sum(float(logprobs[i, window[i + 1]]) for i in range(3)))
    with pytest.raises(ValueError):
        lm.window_nll(base.model, [5], counters=lm.Counters(), phase="judgement")


# --- 계수기 ------------------------------------------------------------------


def test_sixteen_questions_in_batches_of_eight_are_two_calls(base, prompts):
    counters = lm.Counters()
    with Inputs(base.model) as inputs:
        found = batch(base, prompts, counters=counters, stop=[])
    counts = counters.record()["judgement"]["aux"]
    assert counts["questions"] == 16 and counts["generate_calls"] == 2
    assert counts["forward_calls"] == len(inputs.seen) == 2 * 16
    assert counts["new_tokens"] == sum(len(g.token_ids) for g in found.values()) == 256
    assert counts["skipped_diverged"] == 0


def test_tokens_after_the_end_token_are_not_counted(base, prompts):
    free = batch(base, prompts, stop=[])
    stop = [free[sorted(free)[0]].token_ids[1]]
    counters = lm.Counters()
    found = batch(base, prompts, counters=counters, stop=stop)
    assert counters.record()["judgement"]["aux"]["new_tokens"] == sum(
        len(g.token_ids) for g in found.values()
    )
    for question, generation in found.items():
        full = free[question].token_ids
        end = full.index(stop[0]) + 1 if stop[0] in full else 16
        assert generation.token_ids == full[:end]


def test_counts_are_kept_apart_by_phase_and_category(base, prompts):
    counters = lm.Counters()
    question, prompt = prompts[0]
    one(base, question, prompt, counters=counters, stop=[])
    lm.generate_one(
        base.model,
        prompt,
        question_id=question.replace("/same", "/diff"),
        group=MAIN,
        stop_ids=[],
        counters=counters,
        phase="calibration",
    )
    counters.add("judgement", "function-check", forward_calls=2)
    counters.add("judgement", "restore-check", forward_calls=2)
    counters.skip_diverged("judgement", "main", 20)
    counters.skip_diverged("judgement", "main")
    record = counters.record()
    assert record["judgement"]["aux"]["questions"] == 1
    assert record["judgement"]["aux"]["forward_calls"] == 16
    assert record["calibration"]["main"]["generate_calls"] == 1
    assert record["judgement"]["main"]["skipped_diverged"] == 21
    assert record["judgement"]["main"]["questions"] == 0
    assert record["judgement"]["function-check"]["forward_calls"] == 2
    assert record["judgement"]["restore-check"]["forward_calls"] == 2
    for bad in (("dev", "main"), ("judgement", "other")):
        with pytest.raises(ValueError):
            counters.add(*bad, forward_calls=1)
    with pytest.raises(ValueError):
        counters.add("judgement", "main", seconds=1)


def test_the_counts_of_a_repeat_are_kept_apart():
    counters = lm.Counters()
    for phase, number in (("calibration", 1), ("judgement", 2), ("repeat", 3)):
        counters.add(phase, "main", questions=number)
    counters.skip_diverged("repeat", "main", 20)
    record = counters.record()
    assert {phase: found["main"]["questions"] for phase, found in record.items()} == {
        "calibration": 1, "judgement": 2, "repeat": 3,
    }  # fmt: skip
    assert record["repeat"]["main"]["skipped_diverged"] == 20
    assert record["judgement"]["main"]["skipped_diverged"] == 0
    for unknown in ("repeats", "dev", ""):
        with pytest.raises(ValueError, match="unknown counter label"):
            counters.add(unknown, "main", questions=1)
    assert set(counters.record()) == {"calibration", "judgement", "repeat"}


def test_the_question_kinds_of_the_group_match_the_identifiers():
    assert lm.QuestionGroup("solo", "base", "hop2").category == "aux"
    assert set(ids.KINDS) == set(rows.KIND_READINGS)

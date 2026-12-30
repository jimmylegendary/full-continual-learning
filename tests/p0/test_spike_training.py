"""기반 선택 실험의 BS-3(학습 메모리).

방법(LoRA, 모듈 stub)과 step은 **무작위 초기화 소형 모델**(층 2, hidden 32)로 CPU에서 본다. 메모리와 시각은
`torch.cuda`와 시계의 대역이 주는 값이다: 그 시험의 통과는 재는 차례와 적는 자리를 보일 뿐이고 CUDA에서 잰
것이 아니다. 실제 가중치, CUDA, 메모리 최댓값은 NOT RUN이다. 기대값은 손으로 센 것이다.
"""

from __future__ import annotations

import json
import re
import sys
from contextlib import contextmanager
from itertools import count
from types import SimpleNamespace

import pytest
import torch

from experiments.p0.spike import child, cli, parent, records, registry, report, training
from fcl.contracts.clock import SegmentClock
from fcl.contracts.meter import MeterRecorder
from fcl.runtime.backend.loader import open_backend, spec_from_base
from tests.p0.test_spike_core import make_run, tiny_models  # noqa: F401

BASE = "local:fcl-tests/random-init-tiny"
IDS = torch.tensor([[5, 6, 7, 8, 9, 10, 11, 12]])
# 층마다 q 32→32, k 32→16, v 32→16, o 32→32, gate 32→64, up 32→64, down 64→32
LORA_PARAMETERS = 16 * (64 + 48 + 48 + 64 + 96 + 96 + 96) * 2
STUB_PARAMETERS = 2 * 32 * 32 * 2
METHODS = ("lora", "stub")
VERDICTS = ("PASS", "FAIL", "추천", "통과", "탈락")


def open_tiny(folder, dtype="float32"):
    clock, rows = SegmentClock("spike-test"), []
    meter = MeterRecorder(clock, rows.append)
    clock.open("task", "in")
    spec = spec_from_base(BASE, device="cpu", dtype=dtype, served_w=8192, model_dir=folder)
    return open_backend(spec, meter, model_dir=folder), rows


class Cuda:
    """`torch.cuda`의 대역. 부른 차례를 `events`에 남기고 부를 때마다 다른 수를 준다."""

    def __init__(self, events):
        self.events = events
        self._numbers = {name: count(start) for name, start in
                         (("allocated", 1001), ("max", 2001), ("reserved", 3001))}  # fmt: skip

    def _next(self, name):
        self.events.append(name)
        return next(self._numbers[name])

    def memory_allocated(self):
        return self._next("allocated")

    def max_memory_allocated(self):
        return self._next("max")

    def max_memory_reserved(self):
        return self._next("reserved")

    def reset_peak_memory_stats(self):
        self.events.append("reset")

    def synchronize(self):
        self.events.append("synchronize")

    def get_device_properties(self):
        self.events.append("total")
        return SimpleNamespace(total_memory=25_757_220_864)


def clock_of(events, *times):
    left = list(times)

    def clock():
        events.append("clock")
        return left.pop(0)

    return clock


# --- 입력과 설정 ------------------------------------------------------------------------


@pytest.mark.parametrize("length", [1024, 2048, 4096, 8192])
def test_the_input_has_exactly_the_length_and_no_special_token(length):
    special = set(range(17)) | {90}
    ids = training.make_input(length, 100, special)
    assert (tuple(ids.shape), ids.dtype) == ((1, length), torch.int64)
    assert set(ids[0].tolist()) == set(range(100)) - special
    assert torch.equal(ids, training.make_input(length, 100, special))


@pytest.mark.parametrize("length", [1024, 8192])
def test_the_step_gets_the_length_of_the_configuration(
    tiny_models, tmp_path, monkeypatch, length  # noqa: F811
):
    """재는 자리에 닿은 입력을 본다. forward는 돌지 않는다."""
    seen = []

    def step(backend, method, ids, found, cuda, clock):
        special = {backend.encode(text, template=False)[0]
                   for text in ("<|endoftext|>", "<|im_start|>", "<|im_end|>")}  # fmt: skip
        seen.append((tuple(ids.shape), special & set(ids[0].tolist()), len(special)))

    monkeypatch.setattr(training, "measure_step", step)
    part = measure_part(tmp_path, tiny_models[0], f"lora.{length}.float32")
    assert part["outcome"] == "ok"
    assert seen == [((1, length), set(), 3)]


def test_every_configuration_is_a_child_of_its_own():
    expected = {
        f"{method}.{length}.{dtype}"
        for method in METHODS
        for length in (1024, 2048, 4096, 8192)
        for dtype in ("float32", "bfloat16")
    }
    found = training.configs("long", False)
    assert len(found) == 16 and set(found) == expected
    assert set(training.configs("long", True)) == {
        "lora.1024.float32", "lora.1024.bfloat16", "stub.1024.float32", "stub.1024.bfloat16",
    }  # fmt: skip
    for small in (False, True):
        assert training.configs("quick", small) == ("lora.1024.float32", "stub.1024.float32")


# --- 방법 ----------------------------------------------------------------------------


def hooks(model) -> dict[str, int]:
    return {name: len(module._forward_hooks) for name, module in model.named_modules()}


def logits(model):
    with torch.no_grad():
        return model(input_ids=IDS, use_cache=False).logits.clone()


@contextmanager
def moved(backend, model, name):
    """학습되는 값이 모두 0이 아닌 방법. LoRA의 B가 0이면 걸어도 떼어도 출력이 같다."""
    with training.METHODS[name](backend, model) as trained:
        with torch.no_grad():
            for value in trained.values:
                value.fill_(0.05)
        yield trained


@pytest.mark.parametrize("name", METHODS)
@pytest.mark.parametrize("dtype", ["float32", "bfloat16"])
def test_a_method_changes_the_output_and_leaves_nothing_behind(
    tiny_models, name, dtype  # noqa: F811
):
    backend, _ = open_tiny(tiny_models[0], dtype)
    with backend.autograd("train") as model:
        before, plain = logits(model), hooks(model)
        with moved(backend, model, name) as trained:
            assert not torch.equal(logits(model), before)
            assert {value.dtype for value in trained.values} == {torch.float32}
            assert not {id(value) for value in trained.values} & set(map(id, model.parameters()))
        assert torch.equal(logits(model), before)
        assert hooks(model) == plain


@pytest.mark.parametrize("name", METHODS)
def test_the_step_takes_off_what_it_put_on(tiny_models, name):  # noqa: F811
    backend, rows = open_tiny(tiny_models[0])
    with backend.autograd("train") as model:
        before = logits(model)
    training.measure_step(
        backend, lambda *given: moved(*given, name), IDS, {}, None, iter(range(9)).__next__
    )
    assert (rows[-1]["call_kind"], rows[-1]["n_forward"], rows[-1]["n_backward"]) == ("train", 1, 1)
    with backend.autograd("train") as model:
        assert torch.equal(logits(model), before)


def test_a_method_is_taken_off_when_the_step_fails(tiny_models):  # noqa: F811
    backend, _ = open_tiny(tiny_models[0])
    with backend.autograd("train") as model:
        plain = hooks(model)
        for name in METHODS:
            with pytest.raises(KeyError), training.METHODS[name](backend, model):
                raise KeyError
            assert hooks(model) == plain


def test_the_low_rank_factors_sit_on_seven_linear_modules_of_every_layer(tiny_models):  # noqa: F811
    backend, _ = open_tiny(tiny_models[0])
    with backend.autograd("train") as model:
        plain = hooks(model)
        with training.lora(backend, model) as trained:
            put = {name for name, number in hooks(model).items() if number != plain[name]}
            assert put == {
                f"model.layers.{layer}.{name}"
                for layer in (0, 1)
                for name in ("self_attn.q_proj", "self_attn.k_proj", "self_attn.v_proj",
                             "self_attn.o_proj", "mlp.gate_proj", "mlp.up_proj", "mlp.down_proj")
            }  # fmt: skip
            assert sum(value.numel() for value in trained.values) == LORA_PARAMETERS == 16384
            assert not any(value.any() for value in trained.moving)  # B는 0에서 시작한다
            others = [v for v in trained.values if not any(v is up for up in trained.moving)]
            assert len(others) == len(trained.moving) == 14
            assert all(down.any() and down.abs().max() < 0.1 for down in others)


def test_the_stub_adds_to_the_mlp_of_every_layer(tiny_models):  # noqa: F811
    backend, _ = open_tiny(tiny_models[0])
    with backend.autograd("train") as model:
        plain = hooks(model)
        with training.stub(backend, model) as trained:
            put = {name for name, number in hooks(model).items() if number != plain[name]}
            assert put == {"model.layers.0.mlp", "model.layers.1.mlp"}
            assert [tuple(value.shape) for value in trained.values] == [(32, 32)] * 4
            assert all(value.any() for value in trained.values)
            assert trained.moving is trained.values  # 두 층 모두의 gradient를 본다
            assert sum(value.numel() for value in trained.values) == STUB_PARAMETERS == 4096


def test_the_trained_values_are_the_same_every_time(tiny_models):  # noqa: F811
    backend, _ = open_tiny(tiny_models[0])
    with backend.autograd("train") as model:
        for name in METHODS:
            drawn = []
            for _ in range(2):
                with training.METHODS[name](backend, model) as trained:
                    drawn.append([value.detach().clone() for value in trained.values])
            assert all(torch.equal(*pair) for pair in zip(*drawn, strict=True))


# --- step 뒤의 확인 --------------------------------------------------------------------


@contextmanager
def touches_the_base(backend, model):
    with training.lora(backend, model) as trained:
        model.model.norm.weight.requires_grad_(True)
        yield trained


@contextmanager
def without_gradients(backend, model):
    with training.lora(backend, model) as trained:
        trained.values[0].requires_grad_(False)
        yield trained


@contextmanager
def starts_at_zero(backend, model):
    with training.stub(backend, model) as trained:
        with torch.no_grad():
            trained.values[1].zero_()
        yield trained


@contextmanager
def overflows(backend, model):
    with training.stub(backend, model) as trained:
        with torch.no_grad():
            trained.values[1].fill_(float("inf"))
        yield trained


@contextmanager
def changes_the_weights(backend, model):
    with training.lora(backend, model) as trained:
        yield trained
        with torch.no_grad():
            model.model.norm.weight[0] += 1


@pytest.mark.parametrize(
    "method, told",
    [
        (touches_the_base, "1 base parameters got a gradient: model.norm.weight"),
        (without_gradients, "1 of 28 trained values have no gradient"),
        (starts_at_zero, "the gradient of 1 trained values is zero"),
        (overflows, "not finite"),
        (changes_the_weights, "the base weights changed"),
    ],
)
def test_a_step_that_did_not_train_what_it_should_is_an_error(
    tiny_models, tmp_path, monkeypatch, method, told  # noqa: F811
):
    monkeypatch.setitem(training.METHODS, "lora", method)
    part = measure_part(tmp_path, tiny_models[0], "lora.1024.float32")
    assert (part["outcome"], part["value"]) == ("error", None)
    assert part["reason"]["name"] == "BadStep" and told in part["reason"]["text"]


# --- 재는 차례와 적는 값(대역) --------------------------------------------------------------


def test_the_order_of_the_measurement():
    events, given = [], {}

    def model(**inputs):
        events.append("forward")
        given.update(inputs)
        return SimpleNamespace(loss=SimpleNamespace(backward=lambda: events.append("backward")))

    found = {}
    training.timed_step(model, IDS, found, Cuda(events), clock_of(events, 5.0, 7.5))
    assert events == [
        "allocated", "reset", "synchronize", "clock", "forward", "backward", "synchronize",
        "clock", "max", "reserved", "total",
    ]  # fmt: skip
    assert given.keys() == {"input_ids", "labels", "use_cache"}
    assert given["use_cache"] is False
    assert given["input_ids"] is IDS and torch.equal(given["labels"], IDS)
    assert found == {
        "allocated_before": 1001, "max_allocated": 2001, "max_reserved": 3001,
        "total_vram": 25_757_220_864, "step_s": 2.5,
    }  # fmt: skip


def measure_part(folder, model_dir, config, stage="long"):
    """자식이 하는 일을 이 프로세스에서 한 번 하고 part를 돌려준다."""
    name = f"{stage}.BS-3.{config}"
    run = make_run({"m0": [name]})
    run["models"][0]["base"] = BASE
    records.write_json(folder / "run.json", run)
    assert child.measure_child(folder, "m0", name, model_dir) == 0
    part = json.loads(records.part_path(folder, "m0", name).read_text(encoding="utf-8"))
    records.check_part(part, "m0", name)
    return part


@pytest.fixture
def doubled(monkeypatch):
    """대역의 `torch.cuda`와 시계를 넣는다. 모델은 CPU에서 돈다."""
    events = []
    tools = Cuda(events), clock_of(events, 5.0, 7.5)
    monkeypatch.setattr(training, "instruments", lambda device: tools)
    return events


def test_the_part_holds_what_the_instruments_gave(tiny_models, tmp_path, doubled):  # noqa: F811
    part = measure_part(tmp_path, tiny_models[0], "stub.1024.bfloat16")
    assert (part["outcome"], part["dtype"]) == ("ok", "bfloat16")
    assert part["calls"]["by_kind"] == {"train": 1} and part["calls"]["tokens_in"] == 1024
    value = part["value"]
    assert re.fullmatch("[0-9a-f]{64}", value.pop("input_sha256"))
    assert value == {
        "allocated_before": 1001, "max_allocated": 2001, "max_reserved": 3001,
        "total_vram": 25_757_220_864, "step_s": 2.5, "trained_parameters": 4096,
    }  # fmt: skip


def test_out_of_memory_keeps_the_largest_value_so_far(
    tiny_models, tmp_path, monkeypatch, doubled  # noqa: F811
):
    @contextmanager
    def too_large(backend, model):
        def fail(*given):
            raise torch.cuda.OutOfMemoryError("CUDA out of memory")

        with training.lora(backend, model) as trained:
            handle = model.model.layers[1].register_forward_pre_hook(fail)
            try:
                yield trained
            finally:
                handle.remove()

    monkeypatch.setitem(training.METHODS, "lora", too_large)
    part = measure_part(tmp_path, tiny_models[0], "lora.1024.float32")
    assert (part["outcome"], part["reason"]["name"]) == ("oom", "OutOfMemoryError")
    value = part["value"]
    del value["input_sha256"]
    assert value == {
        "allocated_before": 1001, "max_allocated": 2001, "max_reserved": 3001,
        "total_vram": 25_757_220_864, "step_s": None, "trained_parameters": 16384,
    }  # fmt: skip


def test_out_of_memory_while_the_model_is_opened_is_a_result_too(
    tiny_models, tmp_path, monkeypatch, doubled  # noqa: F811
):
    def fail(self, dtype):
        raise torch.cuda.OutOfMemoryError("CUDA out of memory")

    monkeypatch.setattr(child.Context, "open", fail)
    part = measure_part(tmp_path, tiny_models[0], "lora.1024.float32")
    assert (part["outcome"], part["weights_origin"]) == ("oom", None)
    assert (part["value"]["max_allocated"], part["value"]["allocated_before"]) == (2001, None)


@pytest.mark.parametrize("config", training.configs("long", True))
def test_without_cuda_the_memory_is_not_measured(tiny_models, tmp_path, config):  # noqa: F811
    part = measure_part(tmp_path, tiny_models[0], config)
    assert (part["outcome"], part["dtype"]) == ("ok", config.split(".")[2])
    value = part["value"]
    assert [value[name] for name in training.READINGS] == [None] * 4
    assert value["step_s"] > 0
    expected = {"lora": 16384, "stub": 4096}[config.split(".")[0]]
    assert value["trained_parameters"] == expected


def test_the_instruments_follow_the_device():
    assert training.instruments("cuda")[0] is torch.cuda
    assert training.instruments("cpu")[0] is None


# --- 표 -----------------------------------------------------------------------------


def table_of(parts, small=True):
    """config → (outcome, 값). 빠진 설정은 돌지 않은 것이다."""
    run = make_run({"m0": []}, small=small)
    found = {
        ("m0", f"long.BS-3.{config}"): {
            "stage": "long", "item": "BS-3", "outcome": outcome, "value": value,
            "weights_origin": None,
            "reason": None if outcome == "ok" else
            {"kind": "exception", "name": "Broken", "text": "why"},
        }
        for config, (outcome, value) in parts.items()
    }  # fmt: skip
    body = report.item_record(report.Results(run, found, {}), "long", "BS-3")
    lines = registry.ITEMS["BS-3"].render(body)
    rows = [[cell.strip() for cell in line.strip("|").split("|")] for line in lines
            if line.startswith("| m0 |")]  # fmt: skip
    return body, lines, {(row[1], row[3]): row for row in rows}


VALUE = {
    "allocated_before": 538_000_000, "max_allocated": 6_123_456_789, "max_reserved": 7_000_000_000,
    "total_vram": 25_757_220_864, "step_s": 0.25, "trained_parameters": 4_884_480,
    "input_sha256": "0" * 64,
}  # fmt: skip


def test_the_table_has_the_values_beside_the_two_references():
    full = {**VALUE, "step_s": None}
    body, lines, rows = table_of(
        {
            "lora.1024.float32": ("ok", VALUE),
            "lora.1024.bfloat16": ("oom", full),
            "stub.1024.float32": ("error", None),
        }
    )
    assert body["reference_12gib"] == 11_596_411_699
    assert rows["LoRA(r = 16)", "float32"] == [
        "m0", "LoRA(r = 16)", "1,024", "float32", "6,123,456,789", "11,596,411,699",
        "23,181,498,777", "7,000,000,000", "538,000,000", "0.250", "4,884,480",
    ]  # fmt: skip
    assert rows["LoRA(r = 16)", "bfloat16"] == [
        "m0", "LoRA(r = 16)", "1,024", "bfloat16", "OOM", "11,596,411,699", "23,181,498,777",
        "OOM", "538,000,000", "OOM", "4,884,480",
    ]  # fmt: skip
    assert rows["모듈 stub", "float32"][4] == "값 없음"
    text = "\n".join(lines)
    assert "oom, Broken: why. 그때까지의 max_memory_allocated 6,123,456,789" in text
    assert "모듈 stub 1,024 float32: error, Broken: why" in text
    assert "모듈 stub 1,024 bfloat16: NOT RUN, 돌지 않음" in text
    assert "실제 기제의 크기가 아니다" in text and "optimizer step은 하지 않는다" in text
    assert "GB" not in text.replace("GiB", "") and "byte" in text
    assert not [word for word in VERDICTS if word in text]


def test_a_run_without_cuda_says_so_in_every_memory_cell():
    value = {**VALUE, **dict.fromkeys(training.READINGS)}
    _, _, rows = table_of({"lora.1024.float32": ("ok", value)})
    row = rows["LoRA(r = 16)", "float32"]
    said = "재지 않음(cuda 아님)"
    assert row[4:] == [said, "11,596,411,699", said, said, said, "0.250", "4,884,480"]


# --- 부모까지: 빠른 단계의 error와 긴 단계의 OOM ----------------------------------------------


# 자식의 재는 함수를 바꿔 넣는다. 빠른 단계의 BS-3은 예외를 내고, 긴 단계의 LoRA float32는 메모리가 모자란다
DRIVER = """
import sys, torch
from dataclasses import replace
from experiments.p0.spike import cli, registry
real = registry.ITEMS["BS-3"]
def measure(context):
    if context.child.stage == "quick":
        raise RuntimeError("deliberate failure")
    if context.child.config == "lora.1024.float32":
        context.so_far = {"allocated_before": 1, "max_allocated": 2, "max_reserved": 3,
                          "total_vram": 4, "step_s": None, "trained_parameters": 5}
        raise torch.cuda.OutOfMemoryError("CUDA out of memory")
    return real.measure(context)
registry.ITEMS["BS-3"] = replace(real, measure=measure)
sys.exit(cli.main())
"""


def test_an_error_in_the_quick_stage_and_an_oom_do_not_stop_the_rest(
    tiny_models, tmp_path, monkeypatch, capsys  # noqa: F811
):
    make = parent._measure_command

    def command(*given):
        real = make(*given)
        return lambda planned: [sys.executable, "-c", DRIVER, *real(planned)[3:]]

    monkeypatch.setattr(parent, "_measure_command", command)
    monkeypatch.delenv("FCL_RESULTS_DIR", raising=False)
    monkeypatch.setenv("OMP_NUM_THREADS", "2")
    out = tmp_path / "out"
    words = ["run", "--rehearsal", "--small", "--device", "cpu", "--only", "quick,BS-3",
             "--model-dir", str(tiny_models[0]), "--out", str(out)]  # fmt: skip
    assert cli.main(words) == 1
    told = capsys.readouterr().out
    outcomes = {line.split()[2]: line.split()[3] for line in told.splitlines() if line[0:1] == "["}
    assert outcomes == {
        "quick.BS-1.first": "ok", "quick.BS-5.first": "ok",
        "quick.BS-3.lora.1024.float32": "error", "quick.BS-3.stub.1024.float32": "error",
        "long.BS-3.lora.1024.float32": "oom", "long.BS-3.lora.1024.bfloat16": "ok",
        "long.BS-3.stub.1024.float32": "ok", "long.BS-3.stub.1024.bfloat16": "ok",
    }  # fmt: skip
    assert "RuntimeError: deliberate failure" in told.split("long.BS-3")[0]
    quick = json.loads((out / "quick.json").read_text(encoding="utf-8"))
    rows = quick["items"]["BS-3"]["models"]["m0"]["rows"]
    assert [row["reason"] for row in rows] == ["RuntimeError: deliberate failure"] * 2
    text = (out / "tables.md").read_text(encoding="utf-8").split("## BS-3")[1]
    (row,) = [line for line in text.splitlines()
              if line.startswith("| m0 | LoRA(r = 16) | 1,024 | float32 |")]  # fmt: skip
    assert row.split("|")[5].strip() == "OOM"
    assert "max_memory_allocated 2," in text

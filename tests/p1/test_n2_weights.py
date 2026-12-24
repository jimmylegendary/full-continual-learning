"""「실제 가중치」 표시와 그 까닭. 등록한 파일의 sha256은 시험이 만든 작은 파일의 것으로 바꿔
치고, 적재는 진짜 함수(소형 모델)나 OOM을 내는 흉내로 한다. 측정이 아니다.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import shutil
import time
import types
from pathlib import Path

import pytest
import torch
import transformers

from experiments.p1.n2 import child, common, parent
from experiments.p1.spk1.common import ids
from tests.p1 import tiny_model

# 등록한 여섯 파일(experiments/p1/spk1/README.md 7절의 표)
NAMES = (
    "config.json",
    "generation_config.json",
    "model.safetensors",
    "special_tokens_map.json",
    "tokenizer.json",
    "tokenizer_config.json",
)


def register(monkeypatch, base: str, folder: Path, **shape) -> None:
    """`folder`의 여섯 파일의 sha256(과 `shape`)을 `base`의 등록 값으로 바꿔치기한다."""
    known = ids.BASES[base]
    assert set(known.files) == set(NAMES)
    files = {name: hashlib.sha256((folder / name).read_bytes()).hexdigest() for name in NAMES}
    monkeypatch.setitem(ids.BASES, base, dataclasses.replace(known, files=files, **shape))


def write_config(folder: Path, base: str, **changed) -> None:
    known = ids.BASES[base]
    shape = {
        "model_type": "llama",
        "num_hidden_layers": known.layers,
        "hidden_size": known.hidden,
        "intermediate_size": known.ffn,
        "num_attention_heads": 9,
        **changed,
    }
    (folder / "config.json").write_text(json.dumps(shape), encoding="utf-8")


def registered_folder(folder: Path, monkeypatch, base: str = "s135") -> Path:
    """등록한 모양의 config.json과 나머지 다섯 파일이 있고, 그 sha256이 등록 값인 폴더."""
    folder.mkdir(parents=True, exist_ok=True)
    write_config(folder, base)
    for name in NAMES[1:]:
        (folder / name).write_bytes(f"{name}의 내용".encode())
    register(monkeypatch, base, folder)
    return folder


def _job(folder: Path, base: str = "s135") -> dict:
    return {
        "base": base,
        "base_dir": str(folder),
        "dtype": "fp32",
        "device": "cpu",
        "threads": torch.get_num_threads(),
    }


def _document(step: str, report: child.Report, status: str) -> dict:
    """그 항목 하나만 있는 GPU 실행의 n2.json."""
    record = {
        **parent.item("m2" if step == "preparation" else "m3", "s135"),
        "status": status,
        "error": None if status == "ok" else "OutOfMemoryError: simulated",
        "rows": report.rows if status == "ok" else [],
        "data": report.data,
        "device": "cuda",
        "discard_reason": None,
        "before": None,
        "after": None,
        "threads": 1,
        "run_id": "r",
    }
    header = {"rehearsal": False, "gpu_class": "24", "run_id": "r", "previous": None}
    return parent.assemble(header, [record], common.FULL)


def _damage(folder: Path, monkeypatch, damage: str) -> None:
    if damage == "byte":
        content = bytearray((folder / "model.safetensors").read_bytes())
        content[0] ^= 1
        (folder / "model.safetensors").write_bytes(bytes(content))
    elif damage == "missing":
        (folder / "tokenizer.json").unlink()
    elif damage == "no_config":
        (folder / "config.json").unlink()
    elif damage == "shape":
        write_config(folder, "s135", intermediate_size=ids.BASES["s135"].ffn + 1)
        register(monkeypatch, "s135", folder)  # 파일은 등록 값과 같고 모양만 다르다
    elif damage == "card":
        (folder / child.TINY_CARD).write_text("{}", encoding="utf-8")


# 까닭에 있어야 하는 글. 같으면 None
REASONS = {
    "same": None,
    "byte": "model.safetensors: sha256이 다르다",
    "missing": "tokenizer.json: 없거나 읽지 못한다",
    "no_config": "config.json: 없거나 읽지 못한다",
    "shape": "모양이 다르다",
    "card": "소형 모델 표지가 있다",
}


@pytest.mark.parametrize("damage", REASONS)
@pytest.mark.parametrize("step", ["load", "preparation"])
def test_an_oom_while_loading_keeps_the_flag_and_the_reason(step, damage, tmp_path, monkeypatch):
    # 폴더 이름에 "mpt"가 있으면 config.json이 없어도 transformers가 config를 짐작한다
    folder = registered_folder(tmp_path / "prompt", monkeypatch)
    _damage(folder, monkeypatch, damage)
    error = torch.cuda.OutOfMemoryError("simulated")

    def no_memory(*args, **kwargs):
        raise error

    monkeypatch.setattr(child.lm, "load_base", no_memory)
    monkeypatch.setattr(transformers.AutoTokenizer, "from_pretrained", no_memory)
    report = child.Report()
    with pytest.raises(torch.cuda.OutOfMemoryError) as raised:
        if step == "load":
            child.load(_job(folder), report)
        else:
            child.preparation(_job(folder), report, None)
    assert raised.value is error
    assert report.data["real_weights"] is (damage == "same")
    reason = report.data.get("real_weights_reason")
    if REASONS[damage] is None:
        assert reason is None
    else:
        assert REASONS[damage] in reason
        assert "/" not in reason and str(tmp_path) not in reason
    document = _document(step, report, "oom")
    (row,) = document["rows"]
    assert row["counts_as_evidence"] is (damage == "same")
    assert document["counts_as_evidence"] is (damage == "same")
    (summary,) = document["items"]
    assert summary.get("real_weights_reason") == reason


@pytest.fixture(scope="module")
def tiny(tmp_path_factory) -> Path:
    folder = tmp_path_factory.mktemp("tiny") / "model"
    tiny_model.build(folder, 0)
    return folder


def _registered_tiny(tiny: Path, tmp_path: Path, monkeypatch) -> Path:
    """소형 모델의 사본에서 표지를 지우고 그 파일들을 s135의 등록 값으로 삼는다."""
    folder = tmp_path / "base"
    shutil.copytree(tiny, folder)
    (folder / child.TINY_CARD).unlink()
    config = json.loads((folder / "config.json").read_text(encoding="utf-8"))
    register(
        monkeypatch,
        "s135",
        folder,
        layers=config["num_hidden_layers"],
        hidden=config["hidden_size"],
        ffn=config["intermediate_size"],
    )
    return folder


def _record_calls(monkeypatch) -> list[str]:
    """sha256을 내는 함수, config를 읽는 함수, 적재 함수를 부른 순서(와 준비의 시계)."""
    events: list[str] = []

    def noted(name, real):
        def call(*args, **kwargs):
            events.append(name if name != "sha256" else f"sha256 {Path(args[0]).name}")
            return real(*args, **kwargs)

        return call

    def clock():
        events.append("clock")
        return time.perf_counter()

    monkeypatch.setattr(child, "sha256_file", noted("sha256", child.sha256_file))
    monkeypatch.setattr(child, "read_config", noted("config", child.read_config))
    monkeypatch.setattr(child.lm, "load_base", noted("load_base", child.lm.load_base))
    for name, owner in (
        ("tokenizer", transformers.AutoTokenizer),
        ("model", transformers.AutoModelForCausalLM),
    ):
        monkeypatch.setattr(owner, "from_pretrained", noted(name, owner.from_pretrained))
    fake = types.SimpleNamespace(perf_counter=clock, monotonic=time.monotonic)
    monkeypatch.setattr(child, "time", fake)
    return events


def _flip_last_byte(path: Path) -> None:
    content = bytearray(path.read_bytes())
    content[-1] ^= 1  # 마지막 tensor의 자료: 모양은 같고 가중치만 다르다
    path.write_bytes(bytes(content))


@pytest.mark.parametrize("changed", [False, True])
def test_preparation_takes_the_flag_from_the_timed_hashes_and_reads_nothing_more(
    changed, tiny, tmp_path, monkeypatch
):
    folder = _registered_tiny(tiny, tmp_path, monkeypatch)
    if changed:
        _flip_last_byte(folder / "model.safetensors")
    events = _record_calls(monkeypatch)
    report = child.Report()
    child.preparation(_job(folder), report, None)
    assert report.data["real_weights"] is not changed
    if changed:
        assert "model.safetensors: sha256이 다르다" in report.data["real_weights_reason"]
    assert [row["measure"] for row in report.rows] == ["m2.load", "m2.hash"]
    hashed = sorted(path.name for path in folder.iterdir())
    # 첫 구간(적재 → 첫 forward)의 앞은 config 읽기뿐이고, 두 구간 사이에는 아무것도 없다
    assert events == [
        "config",
        "clock", "tokenizer", "model", "clock",
        "clock", *[f"sha256 {name}" for name in hashed], "clock",
    ]  # fmt: skip
    document = _document("preparation", report, "ok")
    assert [row["counts_as_evidence"] for row in document["rows"]] == [not changed] * 2


def test_preparation_hashes_after_a_forward_that_failed(tiny, tmp_path, monkeypatch):
    folder = _registered_tiny(tiny, tmp_path, monkeypatch)
    events = _record_calls(monkeypatch)
    error = torch.cuda.OutOfMemoryError("simulated")
    load_model = transformers.AutoModelForCausalLM.from_pretrained

    def broken(*args, **kwargs):
        model = load_model(*args, **kwargs)

        def fail(module, inputs):
            raise error

        model.register_forward_pre_hook(fail)
        return model

    monkeypatch.setattr(transformers.AutoModelForCausalLM, "from_pretrained", broken)
    report = child.Report()
    with pytest.raises(torch.cuda.OutOfMemoryError) as raised:
        child.preparation(_job(folder), report, None)
    assert raised.value is error and report.data["real_weights"] is True
    assert events == ["config", "clock", "tokenizer", "model", *[f"sha256 {n}" for n in NAMES]]


@pytest.mark.parametrize("changed", [False, True])
def test_the_other_items_decide_before_they_load(changed, tiny, tmp_path, monkeypatch):
    folder = _registered_tiny(tiny, tmp_path, monkeypatch)
    if changed:
        _flip_last_byte(folder / "model.safetensors")
    events = _record_calls(monkeypatch)
    report = child.Report()
    child.load(_job(folder), report)
    # 여섯 파일의 sha256이 적재(load_base와 그 안의 tokenizer, 모델)보다 먼저다
    hashed = [f"sha256 {name}" for name in NAMES]
    assert events == ["config", *hashed, "load_base", "tokenizer", "model"]
    assert report.data["real_weights"] is not changed
    assert ("real_weights_reason" in report.data) is changed

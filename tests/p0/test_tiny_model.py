"""`tests/p0/tiny_model.py`의 시험. 모두 무작위 초기화 소형 모델과 시험용 소형 tokenizer로 돈다.

여기서 확인하는 것은 만드는 코드의 동작(구조, 같은 seed의 같은 파일, 긴 입력의 forward,
greedy의 반복)뿐이다. 답의 품질, 실제 이름 규칙의 통과, 종료 gate의 근거가 아니다.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import subprocess
import sys
from pathlib import Path

import pytest
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

from tests.p0 import tiny_model
from tests.p0.test_data_names import build_test_counter

ROOT = Path(__file__).resolve().parents[2]

# 네트워크 연결을 시도하면 그 자리에서 끝나는 자식 프로세스.
_NO_NETWORK = """
import runpy, socket, sys

def refuse(*args, **kwargs):
    raise SystemExit("network access attempted")

socket.socket.connect = refuse
socket.socket.connect_ex = refuse
socket.create_connection = refuse
socket.getaddrinfo = refuse
sys.argv = ["tiny_model", *sys.argv[1:]]
runpy.run_module("tests.p0.tiny_model", run_name="__main__")
"""


def _run(*arguments: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "OMP_NUM_THREADS": "2"}
    return subprocess.run(
        [sys.executable, "-c", _NO_NETWORK, *arguments],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
    )


@pytest.fixture(scope="module")
def world_built(tmp_path_factory) -> Path:
    """`--world-names`로 만든 짝: 합성 세계의 이름을 만들 수 있는 tokenizer와 무작위 초기화 모델."""
    out = tmp_path_factory.mktemp("tiny-world") / "model"
    result = _run("--out", str(out), "--seed", "0", "--world-names")
    assert result.returncode == 0, result.stderr
    assert "무작위 초기화 소형 모델, 종료 gate의 근거 아님" in result.stdout
    return out


def _hashes(folder: Path) -> dict[str, str]:
    return {
        path.relative_to(folder).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> Path:
    """명령으로 seed 0의 모델을 한 번 만든다(네트워크 연결 시도는 실패시킨다)."""
    out = tmp_path_factory.mktemp("tiny") / "model"
    result = _run("--out", str(out), "--seed", "0")
    assert result.returncode == 0, result.stderr
    return out


@pytest.fixture(scope="module")
def loaded(built):
    tokenizer = AutoTokenizer.from_pretrained(built, local_files_only=True)
    model = AutoModelForCausalLM.from_pretrained(built, local_files_only=True)
    model.eval()
    return tokenizer, model


@pytest.fixture(scope="module")
def world_loaded(world_built):
    tokenizer = AutoTokenizer.from_pretrained(world_built, local_files_only=True)
    model = AutoModelForCausalLM.from_pretrained(world_built, local_files_only=True)
    model.eval()
    return tokenizer, model


def test_the_world_pair_fits_together_and_keeps_the_marker(built, world_built, world_loaded):
    """무작위 초기화 소형 모델. 어휘 4,096의 tokenizer와 그 크기의 모델이 한 폴더에 있다."""
    tokenizer, model = world_loaded
    assert len(tokenizer) == model.config.vocab_size == 4096
    marker = json.loads((world_built / "RANDOM_INIT.json").read_text(encoding="utf-8"))
    assert marker == {"seed": 0, "note": "무작위 초기화 소형 모델, 종료 gate의 근거 아님"}
    assert set(_hashes(world_built)) == set(_hashes(built))
    assert _hashes(world_built)["tokenizer.json"] != _hashes(built)["tokenizer.json"]


def test_the_world_pair_has_the_same_bytes_every_time(world_built, tmp_path):
    result = _run("--out", str(tmp_path / "again"), "--seed", "0", "--world-names")
    assert result.returncode == 0, result.stderr
    assert _hashes(tmp_path / "again") == _hashes(world_built)
    # 시험이 이름과 세계를 만들 때 쓰는 tokenizer와 같은 것이다
    counter = build_test_counter(tmp_path / "tokenizer")
    assert counter.sha256 == _hashes(world_built)["tokenizer.json"]


def test_the_corpus_and_the_world_option_exclude_each_other(tmp_path):
    corpus = tmp_path / "corpus.txt"
    corpus.write_text("zebra\n", encoding="utf-8")
    result = _run("--out", str(tmp_path / "m"), "--seed", "0", "--world-names",
                  "--corpus", str(corpus))  # fmt: skip
    assert result.returncode == 2
    assert not (tmp_path / "m").exists()


def test_command_writes_a_random_init_llama_with_tokenizer_and_marker(built, loaded):
    """무작위 초기화 소형 모델."""
    tokenizer, model = loaded
    names = set(_hashes(built))
    assert {
        "RANDOM_INIT.json",
        "config.json",
        "model.safetensors",
        "tokenizer.json",
        "tokenizer_config.json",
        "chat_template.jinja",
    } <= names
    assert not [name for name in names if name.endswith((".bin", ".pt"))]
    config = json.loads((built / "config.json").read_text(encoding="utf-8"))
    assert config["architectures"] == ["LlamaForCausalLM"]
    assert type(model).__name__ == "LlamaForCausalLM"
    assert model.config.max_position_embeddings == 8192
    assert model.config.num_hidden_layers == 2
    assert model.config.hidden_size == 32
    assert model.config.tie_word_embeddings is True
    assert model.lm_head.weight is model.model.embed_tokens.weight
    assert model.config.vocab_size == len(tokenizer)
    assert model.config.eos_token_id == tokenizer.eos_token_id
    marker = json.loads((built / "RANDOM_INIT.json").read_text(encoding="utf-8"))
    assert marker == {"seed": 0, "note": "무작위 초기화 소형 모델, 종료 gate의 근거 아님"}


def test_files_do_not_name_the_folder_they_were_built_in(built):
    for path in built.rglob("*"):
        if path.is_file():
            assert str(built).encode() not in path.read_bytes(), path.name


def test_the_same_seed_gives_the_same_files_and_another_seed_other_weights(built, tmp_path):
    """무작위 초기화 소형 모델."""
    again, other = tmp_path / "again", tmp_path / "other"
    for folder, seed in ((again, "0"), (other, "1")):
        result = _run("--out", str(folder), "--seed", seed)
        assert result.returncode == 0, result.stderr
    assert _hashes(again) == _hashes(built)
    assert _hashes(other)["model.safetensors"] != _hashes(built)["model.safetensors"]
    assert _hashes(other)["tokenizer.json"] == _hashes(built)["tokenizer.json"]


def test_functions_match_the_command(built, tmp_path):
    """무작위 초기화 소형 모델. 두 함수를 따로 부른 결과가 명령의 결과와 같다."""
    words = tmp_path / "tokenizer-only"
    tiny_model.build_tiny_tokenizer(tiny_model.default_corpus(), words, tiny_model.VOCAB_SIZE)
    assert not (words / "model.safetensors").exists()
    out = tiny_model.build_tiny_model(words, tmp_path / "model", seed=0)
    assert _hashes(out) == _hashes(built)


def test_building_does_not_move_the_global_random_state(tmp_path):
    words = tmp_path / "words"
    tiny_model.build_tiny_tokenizer(["ab cd ef"], words, 300)
    torch.manual_seed(123)
    expected = torch.rand(3)
    torch.manual_seed(123)
    tiny_model.build_tiny_model(words, tmp_path / "model", seed=5)
    assert torch.equal(torch.rand(3), expected)


def test_command_takes_a_corpus_file(tmp_path):
    corpus = tmp_path / "corpus.txt"
    corpus.write_text("zebra zebra quokka\n" * 50, encoding="utf-8")
    out = tmp_path / "model"
    result = _run("--out", str(out), "--seed", "0", "--corpus", str(corpus))
    assert result.returncode == 0, result.stderr
    tokenizer = AutoTokenizer.from_pretrained(out, local_files_only=True)
    assert len(tokenizer.tokenize("zebra")) == 1
    assert tokenizer.decode(tokenizer.encode("quokka zebra")) == "quokka zebra"


def test_tokenizer_round_trips_any_text_and_wraps_one_user_turn(loaded):
    tokenizer, _ = loaded
    text = "Dav reports to Mira.\nAnswer: not stated (7) — 한글"
    ids = tokenizer.encode(text, add_special_tokens=False)
    assert tokenizer.decode(ids) == text
    wrapped = tokenizer.apply_chat_template(
        [{"role": "user", "content": "Who is it?"}],
        add_generation_prompt=True,
        tokenize=False,
    )
    assert wrapped == "<|im_start|>user\nWho is it?<|im_end|>\n<|im_start|>assistant\n"


def test_invented_two_syllable_names_are_mostly_two_to_four_tokens(loaded):
    """N03의 이름 검사가 요구하는 범위. 시험용 소형 tokenizer의 값이고 실제 tokenizer의 값이 아니다."""
    tokenizer, _ = loaded
    generator = random.Random(20260101)
    syllables = tiny_model.syllables()
    names = [
        (generator.choice(syllables) + generator.choice(syllables)).capitalize()
        for _ in range(500)
    ]
    for prefix in ("", " "):
        lengths = [len(tokenizer.encode(prefix + n, add_special_tokens=False)) for n in names]
        assert sum(2 <= length <= 4 for length in lengths) >= 0.95 * len(names)


def test_forward_over_8000_tokens_finishes(loaded):
    """무작위 초기화 소형 모델."""
    tokenizer, model = loaded
    generator = torch.Generator().manual_seed(1)
    ids = torch.randint(0, len(tokenizer), (1, 8000), generator=generator)
    with torch.no_grad():
        logits = model(input_ids=ids, use_cache=False).logits
    assert logits.shape == (1, 8000, len(tokenizer))
    assert torch.isfinite(logits).all()


def test_greedy_generation_repeats_the_same_token_ids(loaded):
    """무작위 초기화 소형 모델."""
    tokenizer, model = loaded
    prompt = tokenizer.apply_chat_template(
        [{"role": "user", "content": "Where does Dav work?"}],
        add_generation_prompt=True,
        return_tensors="pt",
    )
    runs = [
        model.generate(
            prompt,
            attention_mask=torch.ones_like(prompt),
            do_sample=False,
            max_new_tokens=24,
            min_new_tokens=24,
            pad_token_id=tokenizer.pad_token_id,
        )[0, prompt.shape[1] :].tolist()
        for _ in range(2)
    ]
    assert len(runs[0]) == 24
    assert runs[0] == runs[1]


@pytest.mark.parametrize("pair", ["loaded", "world_loaded"])
def test_the_answer_depends_on_the_prompt(pair, request):
    """무작위 초기화 소형 모델. 답이 문맥을 타지 않으면 문맥을 잘못 넣는 결함이 시험을 지나간다."""
    tokenizer, model = request.getfixturevalue(pair)
    prompts = list(dict.fromkeys(tiny_model.default_corpus()))[:16]
    assert len(prompts) == 16
    outputs = set()
    for prompt in prompts:
        ids = tokenizer.apply_chat_template(
            [{"role": "user", "content": prompt}], add_generation_prompt=True, return_tensors="pt"
        )
        output = model.generate(
            ids,
            attention_mask=torch.ones_like(ids),
            do_sample=False,
            max_new_tokens=8,
            pad_token_id=tokenizer.pad_token_id,
        )
        outputs.add(tuple(output[0, ids.shape[1] :].tolist()))
    assert len(outputs) >= 12

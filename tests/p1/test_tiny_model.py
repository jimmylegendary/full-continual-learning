"""시험용 소형 모델과 tokenizer. 이름과 조각의 조건은 toy_world_spec.md 3절, 4.1절, 5.1절."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

from experiments.p1.spk1.common import lm, shard
from fcl.model.fast.attach import attach
from fcl.model.fast.write import write_steps
from tests.p1 import tiny_model
from tests.p1.test_common_lm import QUESTIONS, SAME
from tests.p1.test_fast_common import OTHER_PIECE, PIECE

# toy_world_spec.md 3절 2번의 두음, 모음, 받침.
MAIN = ("t", "k", "v", "dr", "m", "br", "z", "gl")
CAL = ("s", "p", "f", "tr", "n", "cl")
VOWELS = "aeiou"
CODAS = ("", "n", "r", "l", "s", "m")
# 쓰기 배선 시험의 step 크기. criteria.md 4절의 첫 격자에 있는 값이다.
WRITE_ETA = 1.0


def _names(onsets):
    syllables = [o + v + c for o in onsets for v in VOWELS for c in CODAS]
    return [first.capitalize() + second for first in syllables for second in syllables]


def _bucket(name: str) -> int:
    """toy_world_spec.md 3절 5번."""
    return int.from_bytes(hashlib.sha256(name.encode("utf-8")).digest()[:8], "big") % 20


def _run_cli(out: Path) -> subprocess.CompletedProcess:
    environment = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "OMP_NUM_THREADS": "2"}
    return subprocess.run(
        [sys.executable, "-m", "tests.p1.tiny_model", "--out", str(out), "--seed", "0"],
        cwd=shard.REPO_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=300,
    )


@pytest.fixture(scope="module")
def folders(tmp_path_factory):
    """명령줄을 두 번(다른 process) 불러 만든 두 폴더."""
    root = tmp_path_factory.mktemp("cli")
    for name in ("a", "b"):
        result = _run_cli(root / name)
        assert result.returncode == 0, result.stderr
    return root / "a", root / "b"


@pytest.fixture(scope="module")
def tokenizer(folders):
    return AutoTokenizer.from_pretrained(folders[0], local_files_only=True)


@pytest.fixture(scope="module")
def base(folders):
    return lm.load_base(folders[0])


def _answers(base, contents):
    """(질문 id, user 메시지)마다 chat template을 씌워 하나씩 낸 greedy 답."""
    return {
        question: lm.generate_one(
            base.model,
            lm.user_prompt_ids(base.tokenizer, content),
            question_id=question,
            group=SAME,
            stop_ids=base.stop_token_ids,
            counters=lm.Counters(),
            phase="judgement",
        ).token_ids
        for question, content in contents
    }


@pytest.fixture(scope="module")
def unwritten(base):
    return _answers(base, QUESTIONS)


def _changed(left, right) -> int:
    assert list(left) == list(right) and len(left) == 16
    return sum(left[question] != right[question] for question in left)


def _hashes(folder: Path) -> dict:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir()}


def test_the_same_seed_gives_the_same_files(folders):
    first, second = map(_hashes, folders)
    assert first == second
    assert {"config.json", "model.safetensors", "tokenizer.json"} <= set(first)


def test_another_seed_gives_other_weights(folders, tmp_path):
    tiny_model.build(tmp_path / "other", seed=1)
    assert _hashes(tmp_path / "other")["model.safetensors"] != _hashes(folders[0])[
        "model.safetensors"
    ]


def test_the_folder_loads_as_a_small_llama(folders, tokenizer):
    model = AutoModelForCausalLM.from_pretrained(folders[0], local_files_only=True)
    config = model.config
    assert config.model_type == "llama" and config.num_hidden_layers == 2
    assert config.hidden_size == 48
    assert config.num_attention_heads != config.num_key_value_heads
    assert config.tie_word_embeddings
    assert model.lm_head.weight is model.model.embed_tokens.weight
    assert config.vocab_size == len(tokenizer)


def test_the_folder_says_that_it_is_not_evidence(folders):
    card = json.loads((folders[0] / "tiny_model.json").read_text(encoding="utf-8"))
    assert card["description"] == "무작위 초기화 소형 모델"
    assert card["name"] == "random-init-tiny" and card["revision"] == "0" * 40
    assert card["counts_as_evidence"] is False


def test_special_tokens_and_the_chat_template(tokenizer):
    assert tokenizer.eos_token == "<|im_end|>" and tokenizer.pad_token == "<|endoftext|>"
    assert tokenizer.bos_token == "<|im_start|>"
    assert set(tokenizer.all_special_tokens) == {"<|im_end|>", "<|endoftext|>", "<|im_start|>"}
    text = tokenizer.apply_chat_template([{"role": "user", "content": "hi"}], tokenize=False)
    assert text.startswith("<|im_start|>system\n") and "<|im_start|>user\nhi<|im_end|>" in text
    own = tokenizer.apply_chat_template(
        [{"role": "system", "content": "mine"}, {"role": "user", "content": "hi"}],
        tokenize=False,
    )
    assert own == "<|im_start|>system\nmine<|im_end|>\n<|im_start|>user\nhi<|im_end|>\n"


def _lengths(tokenizer, names):
    encoded = tokenizer.backend_tokenizer.encode_batch(
        [" " + name for name in names], add_special_tokens=False
    )
    return [len(item.ids) for item in encoded]


def test_enough_two_or_three_token_names_in_every_name_bundle(tokenizer):
    # 문서의 계산 예.
    assert (_bucket("Zelmun"), _bucket("Tormin")) == (16, 18)
    names = _names(MAIN)
    assert len(names) == 57_600
    usable = Counter(
        _bucket(name)
        for name, length in zip(names, _lengths(tokenizer, names))
        if length in (2, 3)
    )
    assert sorted(usable) == list(range(20))
    assert min(usable.values()) >= 500
    assert sum(1 for length in _lengths(tokenizer, _names(CAL)) if length in (2, 3)) >= 1000


def test_names_longer_than_three_tokens_exist_to_be_rejected(tokenizer):
    assert max(_lengths(tokenizer, _names(MAIN))) == 4


def test_a_piece_of_the_judgement_bank_fits_in_320_tokens(tokenizer):
    jobs = ["baker", "barber", "tailor", "potter", "weaver", "farmer", "sailor", "hunter"]
    colors = ["red", "blue", "green", "yellow", "white", "black", "brown", "purple"]
    outcomes = ["silent", "heavy", "warm", "cold", "soft", "dull", "cracked", "crooked"]
    facts = [
        (["{E} earns a living as a {J}.", "By trade, {E} is a {J}."], jobs),
        (["{E} shares a house with a {J}.", "Living under one roof with {E} is a {J}."], jobs),
        (["The cloak that {E} wears is {J}.", "{E} goes about in a cloak of {J}."], colors),
        (["The lamp that {E} carries is {J}.", "{E} lights the way with a lamp of {J}."], colors),
    ]
    rules = [
        "At {E} hall, a bell struck by a {J} goes {O}.",
        "At {E} hall, any bell a {J} strikes comes out {O}.",
    ]

    def count(text):
        return len(tokenizer(text, add_special_tokens=False).input_ids)

    names = _names(MAIN)
    longest = next(n for n, length in zip(names, _lengths(tokenizer, names)) if length == 3)
    sentences = []
    for templates, values in facts:
        options = [t.format(E=longest, J=value) for t in templates for value in values]
        sentences += [max(options, key=count)] * 5
    rule = max(
        (t.format(E=longest, J=j, O=o) for t in rules for j in jobs for o in outcomes),
        key=count,
    )
    piece = f"[Day 5] {longest} hall. " + " ".join(sentences + [rule, rule])
    assert piece.count(".") >= 22
    assert count(piece) <= 320


def test_the_output_folder_is_outside_a_work_tree():
    target = shard.REPO_ROOT / "tests" / "p1" / "built-model"
    result = _run_cli(target)
    assert result.returncode != 0
    assert not target.exists()


def test_a_folder_with_files_is_not_overwritten(folders):
    with pytest.raises(ValueError, match="not empty"):
        tiny_model.build(folders[0], seed=0)



# --- 답이 질문, 문맥, 가지를 따른다 ------------------------------------------------
# 답 token을 견주는 뒤 시험과 리허설이 뜻을 갖기 위한 성질이다. 학습하지 않은 모델의 답이라
# 어느 것도 쓰기의 효과나 판정의 근거가 아니다.


def test_the_answers_differ_from_question_to_question(unwritten):
    assert len(unwritten) == 16
    assert len(set(unwritten.values())) >= 12


def test_the_answers_differ_with_the_context_in_front_of_the_question(base):
    # toy_world_spec.md 6.3절의 `ctx` 꼴.
    first, second = (
        _answers(base, [(q, f"Notes:\n{piece}\n\n{content}") for q, content in QUESTIONS])
        for piece in (PIECE, OTHER_PIECE)
    )
    assert _changed(first, second) >= 8


def test_a_three_step_write_on_the_empty_branch_reaches_an_answer(base):
    """쓰기가 답에 닿는다는 배선만 보인다. 쓰기의 효과를 보이는 증거가 아니다.

    답이 달라졌다는 것만 본다. 맞는 답이 늘었는지, 다른 조각의 쓰기와 다른지는 보지 않는다.
    """
    ids = base.tokenizer(PIECE, add_special_tokens=False).input_ids
    with attach(base.model) as attachment:
        before = _answers(base, QUESTIONS)
        written, record = write_steps(base.model, attachment, attachment.state, ids, 3, WRITE_ETA)
        attachment.use(written)
        after = _answers(base, QUESTIONS)
    assert not record.diverged and len(record.losses) == 3
    assert _changed(before, after) >= 1


def test_the_first_answer_logits_of_the_questions_are_finite(base):
    for _, content in QUESTIONS:
        prompt = torch.tensor([lm.user_prompt_ids(base.tokenizer, content)])
        with torch.no_grad():
            logits = base.model(input_ids=prompt).logits[0, -1]
        assert torch.isfinite(logits).all(), content

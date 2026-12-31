"""시험용 소형 모델과 tokenizer를 만든다. **무작위 초기화 소형 모델, 종료 gate의 근거 아님.**

저장소에는 실제 가중치도 실제 tokenizer도 없다. 모델이 필요한 시험은 여기서 만든 것으로
돈다. 그 결과가 보이는 것은 코드의 동작뿐이고, 답의 품질, 이름 규칙의 실제 통과, phase 종료의
근거가 아니다. 네트워크를 쓰지 않는다.

- tokenizer: 말뭉치로 학습한 BPE(byte 단위라 어떤 글이든 왕복한다). 기본 말뭉치는 짧은
  영어 문장 틀과 두음·모음·받침을 조합한 음절이라, 지어낸 두 음절 이름이 대체로 2~4
  token이 된다. chat template은 turn 하나를 `<|im_start|>role` … `<|im_end|>`로 감싼다.
- 모델: `LlamaForCausalLM`, 층 2, hidden 32, 입력과 출력의 embedding 공유, 위치 한도 8,192.
  층의 2차원 가중치는 초기값의 `LAYER_SCALE`배다. 답은 뜻이 없지만 문맥을 탄다.

같은 seed, 같은 말뭉치, 같은 판의 라이브러리면 파일의 bytes가 같다.

    python -m tests.p0.tiny_model --out <폴더> --seed 0 [--corpus <글 파일> | --world-names]

`--world-names`는 합성 세계를 만들 때 쓰는 짝이다: 말뭉치에 생성기의 세 분할 음절과 값 어휘를
더하고 어휘를 4,096으로 키운다. 기본 어휘로는 세계 하나의 사람 이름이 token 수 검사에 걸려 모자란다. 실제
tokenizer에서 이름이 통과한다는 뜻은 아니다.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import tempfile
from collections.abc import Iterable
from pathlib import Path

import torch
from tokenizers import Tokenizer, decoders, models, pre_tokenizers, trainers
from transformers import (
    AutoTokenizer,
    LlamaConfig,
    LlamaForCausalLM,
    PreTrainedTokenizerFast,
)

from fcl.bench.data.names import INVENTORY
from fcl.contracts import vocab

MARKER_NAME = "RANDOM_INIT.json"
MARKER_NOTE = "무작위 초기화 소형 모델, 종료 gate의 근거 아님"
VOCAB_SIZE = 1536
WORLD_VOCAB_SIZE = 4096  # 합성 세계의 이름을 만드는 tokenizer(`world_corpus`)
MAX_POSITIONS = 8192
# 초기값(표준편차 0.02) 그대로면 층이 더하는 값이 embedding에 견주어 너무 작다. 출력 embedding이
# 입력과 같은 행렬이라 마지막 token이 답을 정하고, 어떤 글을 넣어도 답이 같다. 그러면 문맥을 잘못
# 넣는 결함을 시험이 보지 못한다. 배율 1, 4, 8, 10, 12, 16, 20을 seed 셋과 tokenizer 둘에서 재니
# 서로 다른 글 30개의 답이 모두 다른 가장 작은 배율이 10이었다. embedding과 norm은 그대로 둔다.
LAYER_SCALE = 10

_SPECIAL = ("<|endoftext|>", "<|im_start|>", "<|im_end|>")
_CHAT_TEMPLATE = (
    "{% for message in messages %}"
    "<|im_start|>{{ message['role'] }}\n{{ message['content'] }}<|im_end|>\n"
    "{% endfor %}"
    "{% if add_generation_prompt %}<|im_start|>assistant\n{% endif %}"
)

_ONSETS = (
    "b", "br", "ch", "d", "dr", "f", "g", "gr", "k", "kr", "l", "m", "n", "p", "r", "s", "sh",
    "t", "th", "tr", "v", "z",
)  # fmt: skip
_VOWELS = ("a", "ai", "e", "ea", "i", "o", "ou", "u")
_CODAS = ("", "d", "k", "l", "m", "n", "r", "s", "t", "th")

_TEMPLATES = (
    "{a} is the {role} at the {place}.",
    "{a} reports to {b}.",
    "The badge of {a} is {color}.",
    "When {a} signs the order, {b} moves the crate.",
    "On day {n}, {a} moved to the house of {b}.",
    "At the {place}, the {role} records every note.",
    "Question: Who does {a} report to? Answer: {b}",
    "Question: What is the badge of {a}? Answer: not stated.",
    "Read the notes, then answer with one line.",
)
_ROLES = ("clerk", "porter", "keeper", "warden", "cook", "guard")
_PLACES = ("mill", "harbor", "library", "market", "garden", "station")
_COLORS = ("red", "blue", "green", "amber", "white", "black")


def syllables() -> list[str]:
    """두음·모음·받침을 모두 조합한 음절."""
    return [onset + vowel + coda for onset in _ONSETS for vowel in _VOWELS for coda in _CODAS]


def default_corpus() -> list[str]:
    """고정 seed로 만드는 기본 말뭉치. 부를 때마다 같다."""
    generator = random.Random(0)
    parts = syllables()

    def name() -> str:
        return (generator.choice(parts) + generator.choice(parts)).capitalize()

    return [
        generator.choice(_TEMPLATES).format(
            a=name(),
            b=name(),
            role=generator.choice(_ROLES),
            place=generator.choice(_PLACES),
            color=generator.choice(_COLORS),
            n=generator.randrange(1, 400),
        )
        for _ in range(6000)
    ]


def world_corpus() -> list[str]:
    """기본 말뭉치에 세 분할의 음절과 닫힌 값 어휘(직책, 결과, 색)를 더한 것.

    음절은 두 음절 이름이 2~4 token이 되게 한다. 값 어휘는 실제 tokenizer에서처럼 값들의 token
    수가 서로 비슷하게 한다: 빼면 직책 여섯이 1~5 token으로 갈려, token 수 차가 1 이하인 선택지
    넷이 하나도 없다. 음절을 여덟 번 되풀이하는 것은 값 어휘가 더해져도 음절의 조각이 어휘에 남게
    하려는 것이다: 네 번이면 sealed의 이름이 세계 하나에 약 250명에서 멈춘다.
    """
    generator = random.Random(1)
    every = [
        onset + vowel + coda
        for inventory in INVENTORY.values()
        for onset in inventory.onsets
        for vowel in inventory.vowels
        for coda in ("", *inventory.codas)
    ]
    lines = [
        f"{syllable.capitalize()} met {generator.choice(every)} near the {syllable} mill."
        for _ in range(8)
        for syllable in every
    ]
    values = [*vocab.ROLES, *vocab.OUTCOMES, *vocab.OUTCOMES.values(), *vocab.COLORS]
    lines += [f"The {value} note says {value}." for _ in range(20) for value in values]
    return default_corpus() + lines


def build_tiny_tokenizer(corpus: Iterable[str], out_dir: str | Path, vocab_size: int) -> Path:
    """`corpus`의 글로 BPE를 학습해 `out_dir`에 transformers tokenizer로 저장한다.

    `vocab_size`는 상한이다. 말뭉치가 작으면 실제 어휘는 더 작다.
    """
    backend = Tokenizer(models.BPE())
    backend.pre_tokenizer = pre_tokenizers.ByteLevel(add_prefix_space=False)
    backend.decoder = decoders.ByteLevel()
    trainer = trainers.BpeTrainer(
        vocab_size=vocab_size,
        special_tokens=list(_SPECIAL),
        initial_alphabet=pre_tokenizers.ByteLevel.alphabet(),
        show_progress=False,
    )
    backend.train_from_iterator(corpus, trainer)
    padding, _, end = _SPECIAL
    tokenizer = PreTrainedTokenizerFast(
        tokenizer_object=backend,
        pad_token=padding,
        eos_token=end,
        additional_special_tokens=["<|im_start|>"],
        model_max_length=MAX_POSITIONS,
        clean_up_tokenization_spaces=False,
    )
    tokenizer.chat_template = _CHAT_TEMPLATE
    out_dir = Path(out_dir)
    tokenizer.save_pretrained(out_dir)
    return out_dir


def build_tiny_model(tokenizer_dir: str | Path, out_dir: str | Path, seed: int) -> Path:
    """`tokenizer_dir`의 어휘에 맞는 무작위 초기화 모델, tokenizer, 표지를 `out_dir`에 쓴다."""
    tokenizer = AutoTokenizer.from_pretrained(str(tokenizer_dir), local_files_only=True)
    config = LlamaConfig(
        vocab_size=len(tokenizer),
        hidden_size=32,
        intermediate_size=64,
        num_hidden_layers=2,
        num_attention_heads=4,
        num_key_value_heads=2,
        max_position_embeddings=MAX_POSITIONS,
        tie_word_embeddings=True,
        bos_token_id=tokenizer.pad_token_id,
        eos_token_id=tokenizer.eos_token_id,
        pad_token_id=tokenizer.pad_token_id,
    )
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(seed)
        model = LlamaForCausalLM(config)
    with torch.no_grad():
        for weight in model.model.layers.parameters():
            if weight.ndim == 2:
                weight.mul_(LAYER_SCALE)
    out_dir = Path(out_dir)
    model.save_pretrained(out_dir)
    tokenizer.save_pretrained(out_dir)
    marker = {"seed": seed, "note": MARKER_NOTE}
    (out_dir / MARKER_NAME).write_text(
        json.dumps(marker, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
    )
    return out_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.p0.tiny_model", description=MARKER_NOTE)
    parser.add_argument("--out", required=True)
    parser.add_argument("--seed", required=True, type=int)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--corpus", help="tokenizer를 학습할 글 파일(한 줄에 글 하나)")
    source.add_argument(
        "--world-names", action="store_true", help="합성 세계의 이름을 만들 수 있는 tokenizer"
    )
    options = parser.parse_args(argv)
    vocab_size = VOCAB_SIZE
    if options.world_names:
        corpus, vocab_size = world_corpus(), WORLD_VOCAB_SIZE
    elif options.corpus is None:
        corpus = default_corpus()
    else:
        corpus = Path(options.corpus).read_text(encoding="utf-8").splitlines()
    with tempfile.TemporaryDirectory(prefix="fcl-tiny-tokenizer-") as work:
        build_tiny_tokenizer(corpus, work, vocab_size)
        build_tiny_model(work, options.out, options.seed)
    print(f"{MARKER_NOTE}: seed {options.seed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

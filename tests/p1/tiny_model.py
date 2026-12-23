"""무작위 초기화 소형 모델과 시험용 tokenizer.

`python -m tests.p1.tiny_model --out <폴더> --seed 0`

모델은 config만으로 만든 작은 Llama 구조다. 학습하지 않았다. 그 결과는 쓰기의 효과,
시간, 판정의 근거가 아니다(`counts_as_evidence: false`). tokenizer는 이 파일의 글에서
merge를 만든 작은 BPE이고, chat template은 ChatML 꼴이며 system 메시지가 없으면 기본
문구를 넣는다. 같은 seed면 파일마다의 bytes가 같다. 네트워크와 실제 모델 파일을 읽지
않는다.

초기화의 크기: 층 안의 2차원 가중치에만 초기값에 `LAYER_WEIGHT_GAIN`(6)을 곱한다.
embedding(묶인 lm_head 포함)은 곱하지 않는다. 곱하지 않으면 층의 출력이 residual의
embedding에 묻혀, greedy 답이 질문과 문맥에 관계없이 같은 token의 되풀이이고 답을 견주는
시험이 모두 헛통과한다. seed 0의 질문 16개 가운데 서로 다른 답은 1배에서 1개, 4배에서
13개, 6배에서 16개이고, 두 문맥에 따라 답이 다른 질문은 1배 0개, 4배 6개, 6배 16개다.
12배까지 키우면 답은 갈리지만 쓰기(k=3, η=1.0)가 바꾸는 답이 6배의 7개에서 2개로 준다.
성질은 test_tiny_model.py가 지킨다. 이 수는 학습하지 않은 모델의 배선 확인일 뿐이다.

tokenizer의 모양(시험이 기대는 것):

- 판정 두음과 보정 두음의 음절(받침 `m`은 빼고)과, 아래 글의 낱말은 token 하나다. 그래서
  앞에 공백을 붙인 두 음절 이름은 2 ~ 4 token이다(받침 `m`인 음절마다 하나 더).
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import torch
from tokenizers import Tokenizer, decoders, pre_tokenizers
from tokenizers.models import BPE
from transformers import GenerationConfig, LlamaConfig, LlamaForCausalLM, PreTrainedTokenizerFast

from experiments.p1.spk1.common.ids import TINY_MODEL_ID, TINY_MODEL_REVISION
from experiments.p1.spk1.common.rows import VALUES
from experiments.p1.spk1.common.shard import check_output_root

CARD_NAME = "tiny_model.json"
DESCRIPTION = "무작위 초기화 소형 모델"
LAYER_WEIGHT_GAIN = 6.0  # 층 안의 2차원 가중치의 초기값에 곱한다(위의 「초기화의 크기」)

PAD_TOKEN = "<|endoftext|>"
BOS_TOKEN = "<|im_start|>"
EOS_TOKEN = "<|im_end|>"
SPECIAL_TOKENS = (PAD_TOKEN, BOS_TOKEN, EOS_TOKEN)
DEFAULT_SYSTEM = "You are a helpful assistant."
CHAT_TEMPLATE = (
    "{% for message in messages %}"
    "{% if loop.first and message['role'] != 'system' %}"
    "<|im_start|>system\n" + DEFAULT_SYSTEM + "<|im_end|>\n"
    "{% endif %}"
    "<|im_start|>{{ message['role'] }}\n{{ message['content'] }}<|im_end|>\n"
    "{% endfor %}"
    "{% if add_generation_prompt %}<|im_start|>assistant\n{% endif %}"
)

VOWELS = "aeiou"
CODAS = ("", "n", "r", "l", "s", "m")
MAIN_ONSETS = ("t", "k", "v", "dr", "m", "br", "z", "gl")
CAL_ONSETS = ("s", "p", "f", "tr", "n", "cl")

# 낱말 token의 재료. toy_world_spec.md 5.1, 5.2절의 틀과 6.3절의 지시문이다.
CORPUS = """
[Day 1] [Day 2] [Day 3] [Day 4] [Day 5] [Day 6] hall.
{E} earns a living as a {J}. By trade, {E} is a {J}.
{E} makes ends meet in the job of {J}.
{E} shares a house with a {J}. Living under one roof with {E} is a {J}.
The person who rooms with {E} has this trade: {J}.
The cloak that {E} wears is {C}. {E} goes about in a cloak of {C}.
On windy days {E} puts on a cloak colored {C}.
The lamp that {E} carries is {C}. {E} lights the way with a lamp of {C}.
At night {E} holds up a lamp colored {C}.
At {P} hall, a bell struck by a {J} goes {O}. At {P} hall, any bell a {J} strikes comes out {O}.
In {P} hall, bells that a {J} hits become {O}.
{E} has changed trades and is now a {J}. {E} left that work and took up a new one: {J}.
{E} has moved and now shares a house with a {J}. Someone new rooms with {E}: a {J}.
{E} has a new cloak now, and it is {C}. {E} swapped cloaks; the present one is {C}.
{E} has a new lamp now, and it is {C}. {E} swapped lamps; the present one is {C}.
What is {E}'s job? Which profession does {E} have? Tell me the occupation of {E}.
What job does {E}'s housemate have? What is the profession of the person living with {E}?
Someone lives with {E}. What does that person do for work?
What color is {E}'s cloak? Name the color of {E}'s cloak. The cloak of {E}: which color?
What color is {E}'s lamp? Name the color of {E}'s lamp. The lamp of {E}: which color?
{E} strikes a bell at {P} hall. What is the bell like afterwards?
What happens to a bell in {P} hall after {E} strikes it?
Suppose {E} hits the big bell of {P} hall. Describe the bell after that.
Answer with one word.
Notes:
Complete the sentence:
system user assistant You are a helpful assistant.
"""


def syllables(onsets) -> list[str]:
    return [onset + vowel + coda for onset in onsets for vowel in VOWELS for coda in CODAS]


def _merges(groups) -> list[tuple[str, str]]:
    """각 조각을 왼쪽부터 한 글자씩 붙여 만드는 merge. 앞 group의 것이 앞선다."""
    merges: dict[tuple[str, str], None] = {}
    for pieces in groups:
        for length in range(2, max(map(len, pieces)) + 1):
            for piece in pieces:
                if len(piece) >= length:
                    merges[(piece[: length - 1], piece[length - 1])] = None
    return list(merges)


def build_tokenizer() -> PreTrainedTokenizerFast:
    splitter = pre_tokenizers.ByteLevel(add_prefix_space=False)
    text = re.sub(r"\{[A-Z]\}", " ", CORPUS) + " " + " ".join(VALUES)
    pieces = {piece for piece, _ in splitter.pre_tokenize_str(text)}
    # 앞의 공백은 byte 글자 `Ġ`다. 낱말마다 공백이 있는 꼴과 없는 꼴을 둔다.
    spaced, opening, other = set(), set(), set()
    for piece in pieces:
        core = piece.lstrip("Ġ")
        if core and core[0].isalnum():
            spaced.add("Ġ" + core)
            (opening if core[0].isupper() else other).add(core)
        else:
            other.add(piece)
    stems = [s for s in syllables(MAIN_ONSETS + CAL_ONSETS) if not s.endswith("m")]
    spaced |= {"Ġ" + stem.capitalize() for stem in stems}
    # 앞의 group이 먼저 붙는다: 공백 있는 낱말과 이름의 첫 음절, 줄머리의 대문자 낱말,
    # 이름의 둘째 음절, 나머지.
    merges = _merges([sorted(spaced), sorted(opening), sorted(stems), sorted(other)])

    vocab = {token: index for index, token in enumerate(SPECIAL_TOKENS)}
    for token in sorted(pre_tokenizers.ByteLevel.alphabet()):
        vocab.setdefault(token, len(vocab))
    for left, right in merges:
        vocab.setdefault(left + right, len(vocab))

    tokenizer = Tokenizer(BPE(vocab=vocab, merges=merges))
    tokenizer.pre_tokenizer = splitter
    tokenizer.decoder = decoders.ByteLevel()
    tokenizer.add_special_tokens(list(SPECIAL_TOKENS))
    return PreTrainedTokenizerFast(
        tokenizer_object=tokenizer,
        bos_token=BOS_TOKEN,
        eos_token=EOS_TOKEN,
        pad_token=PAD_TOKEN,
        chat_template=CHAT_TEMPLATE,
        clean_up_tokenization_spaces=False,
        model_max_length=8192,
    )


def build_model(vocab_size: int, seed: int) -> LlamaForCausalLM:
    config = LlamaConfig(
        vocab_size=vocab_size,
        hidden_size=48,
        intermediate_size=128,
        num_hidden_layers=2,
        num_attention_heads=4,
        num_key_value_heads=2,
        max_position_embeddings=8192,
        tie_word_embeddings=True,
        bos_token_id=SPECIAL_TOKENS.index(BOS_TOKEN),
        eos_token_id=SPECIAL_TOKENS.index(EOS_TOKEN),
        pad_token_id=SPECIAL_TOKENS.index(PAD_TOKEN),
    )
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(seed)
        model = LlamaForCausalLM(config)
    with torch.no_grad():
        for parameter in model.model.layers.parameters():
            if parameter.ndim == 2:
                parameter.mul_(LAYER_WEIGHT_GAIN)
    model.generation_config = GenerationConfig(
        bos_token_id=config.bos_token_id,
        eos_token_id=config.eos_token_id,
        pad_token_id=config.pad_token_id,
    )
    return model.eval()


def build(out_dir, seed: int = 0) -> dict:
    """빈 폴더(없으면 만든다)에 모델과 tokenizer를 쓴다. 작업 트리 안에는 쓰지 않는다."""
    folder = check_output_root(out_dir)
    folder.mkdir(parents=True, exist_ok=True)
    if any(folder.iterdir()):
        raise ValueError("the output folder is not empty")
    tokenizer = build_tokenizer()
    model = build_model(len(tokenizer), seed)
    tokenizer.save_pretrained(folder)
    model.save_pretrained(folder, safe_serialization=True)
    card = {
        "name": TINY_MODEL_ID,
        "revision": TINY_MODEL_REVISION,
        "description": DESCRIPTION,
        "seed": seed,
        "counts_as_evidence": False,
    }
    text = json.dumps(card, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    (folder / CARD_NAME).write_text(text, encoding="utf-8")
    return card


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.p1.tiny_model")
    parser.add_argument("--out", required=True)
    parser.add_argument("--seed", type=int, default=0)
    options = parser.parse_args(argv)
    print(json.dumps(build(Path(options.out), options.seed), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

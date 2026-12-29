"""기반 모델의 적재, 생성, 일반 글의 NLL, 호출과 token의 계수.

- 적재는 로컬 폴더만 읽는다(`local_files_only`). 가중치는 고정한다(requires_grad 끔).
- 입력은 모델의 chat template에 user 메시지 하나를 넣은 것이다. system 메시지는 넣지
  않는다(toy_world_spec.md 6.3절).
- 생성은 greedy이고 새 token은 많아야 16개이며 종료 token에서 멈춘다. 종료 token은 생성에
  든다.
- **본 판정 질문**(조각 직후 판독의 다른 표면 질문. 네 조건 모두, 보정 세계 포함)은
  `generate_one`으로만 낸다. `generate_batch`는 질문 군을 인자로 받아 본 판정 군이면
  거부한다. 질문 id의 종류가 군의 종류와 다르면 거부한다.

문서가 비워 둔 것과 여기서 정한 것:

- attention 구현의 기본은 `eager`(수식 그대로의 구현)다. 실측으로 정한 값이 아니다. eager는
  softmax를 float32로 하므로 float64 모델도 그 자리는 float32다.
- `set_deterministic`은 process의 난수와 torch 설정을 바꾼다. `PYTHONHASHSEED`는 process를
  띄우는 쪽이 정한다.
- 계수기의 종류는 문서의 넷(본 판정, 보조, 함수 보존 점검, 복원 검사)에, README.md 8절의
  표가 따로 세는 일반 글 forward와 조각의 재현 forward를 더한 여섯이다.
- 값의 첫 token은 앞에 공백 없이 token으로 나눈 첫 번째다. log-prob은 첫 답 자리의 logit을
  float64로 바꿔 어휘 전체에 대해 낸다.
"""

from __future__ import annotations

import hashlib
import os
import random
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

from experiments.p1.spk1.common import ids
from experiments.p1.spk1.common.rows import KIND_READINGS, MAX_NEW_TOKENS, VALUES
from fcl.runtime.manifest import sha256_file

DTYPES = {
    "float16": torch.float16,
    "bfloat16": torch.bfloat16,
    "float32": torch.float32,
    "float64": torch.float64,
}
PHASES = ("calibration", "judgement", "repeat")
CATEGORIES = (
    "main",
    "aux",
    "function-check",
    "restore-check",
    "general-text",
    "reconstruction",
)
COUNT_FIELDS = (
    "forward_calls",
    "questions",
    "generate_calls",
    "new_tokens",
    "skipped_diverged",
)


# --- loading ---------------------------------------------------------------------


def set_deterministic(seed: int = 0, threads: int | None = None) -> None:
    """docs/21 §7.3의 설정. CUDA를 처음 쓰기 전에 불러야 cuBLAS 설정이 듣는다."""
    os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:8")
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    random.seed(seed)
    numpy.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)
    torch.use_deterministic_algorithms(True)
    torch.backends.cudnn.benchmark = False
    if threads is not None:
        torch.set_num_threads(threads)


@dataclass
class LoadedBase:
    model: torch.nn.Module
    tokenizer: object
    files: dict[str, str]  # 모델 폴더의 파일 이름 -> sha256
    tokenizer_sha256: str
    chat_template_sha256: str
    dtype: str
    device: str
    stop_token_ids: tuple[int, ...]
    pad_token_id: int
    context_window: int


def load_base(
    where: str | os.PathLike,
    dtype: str = "float32",
    device: str = "cpu",
    *,
    attn_implementation: str = "eager",
) -> LoadedBase:
    """로컬 모델 폴더에서 모델과 tokenizer를 올린다. 결정적 실행 설정을 먼저 건다."""
    folder = Path(where)
    if not folder.is_dir():
        raise ValueError("load_base reads a local model folder only")
    if dtype not in DTYPES:
        raise ValueError(f"dtype is one of {tuple(DTYPES)}")
    set_deterministic()
    files = {
        path.name: sha256_file(path)
        for path in sorted(folder.iterdir())
        if path.is_file() and not path.name.startswith(".")
    }
    if "tokenizer.json" not in files:
        raise ValueError("the model folder has no tokenizer.json")
    tokenizer = AutoTokenizer.from_pretrained(
        folder, local_files_only=True, trust_remote_code=False
    )
    if not isinstance(tokenizer.chat_template, str):
        raise ValueError("the tokenizer has no chat template")
    model = AutoModelForCausalLM.from_pretrained(
        folder,
        local_files_only=True,
        trust_remote_code=False,
        dtype=DTYPES[dtype],
        attn_implementation=attn_implementation,
    )
    model.to(device).eval().requires_grad_(False)
    stop = model.generation_config.eos_token_id
    if stop is None:
        stop = tokenizer.eos_token_id
    stop_token_ids = tuple(stop) if isinstance(stop, (list, tuple)) else (stop,)
    pad = tokenizer.pad_token_id
    return LoadedBase(
        model=model,
        tokenizer=tokenizer,
        files=files,
        tokenizer_sha256=files["tokenizer.json"],
        chat_template_sha256=hashlib.sha256(tokenizer.chat_template.encode("utf-8")).hexdigest(),
        dtype=dtype,
        device=device,
        stop_token_ids=stop_token_ids,
        pad_token_id=stop_token_ids[0] if pad is None else pad,
        context_window=model.config.max_position_embeddings,
    )


# --- text --------------------------------------------------------------------------


def user_prompt_ids(tokenizer, content: str) -> list[int]:
    """user 메시지 하나를 template의 기본 동작으로 감싸고 답의 머리까지 붙인 token."""
    return list(
        tokenizer.apply_chat_template(
            [{"role": "user", "content": content}],
            tokenize=True,
            add_generation_prompt=True,
            return_dict=False,
        )
    )


def value_token_ids(tokenizer) -> dict[str, dict[str, int]]:
    """값 24개의 첫 token id(소문자 꼴과 첫 글자 대문자 꼴)."""

    def first(text: str) -> int:
        return tokenizer(text, add_special_tokens=False).input_ids[0]

    return {
        value: {"lower": first(value), "capital": first(value.capitalize())} for value in VALUES
    }


def decode(tokenizer, token_ids: Sequence[int]) -> str:
    """special token을 뗀 출력 글."""
    return tokenizer.decode(
        list(token_ids), skip_special_tokens=True, clean_up_tokenization_spaces=False
    )


# --- counters ------------------------------------------------------------------------


class Counters:
    """단계와 종류의 표지마다 호출 수와 token 수를 따로 모은다."""

    def __init__(self) -> None:
        self._counts: dict[tuple[str, str], dict[str, int]] = {}

    def add(self, phase: str, category: str, **amounts: int) -> None:
        if phase not in PHASES or category not in CATEGORIES:
            raise ValueError(f"unknown counter label: {phase!r}, {category!r}")
        unknown = sorted(set(amounts) - set(COUNT_FIELDS))
        if unknown or any(type(n) is not int or n < 0 for n in amounts.values()):
            raise ValueError(f"counter amounts are counts of {COUNT_FIELDS}")
        counts = self._counts.setdefault((phase, category), dict.fromkeys(COUNT_FIELDS, 0))
        for name, number in amounts.items():
            counts[name] += number

    def skip_diverged(self, phase: str, category: str, number: int = 1) -> None:
        """발산해서 하지 않은 생성(이나 forward)의 수."""
        self.add(phase, category, skipped_diverged=number)

    def record(self) -> dict[str, dict[str, dict[str, int]]]:
        record: dict = {}
        for (phase, category), counts in sorted(self._counts.items()):
            record.setdefault(phase, {})[category] = dict(counts)
        return record


# --- generation ----------------------------------------------------------------------


@dataclass(frozen=True)
class QuestionGroup:
    """(판독, 조건, 질문 종류, 가지). 보조 생성의 묶음은 이 안에서만 만든다."""

    reading: str
    condition: str
    kind: str
    branch_id: str | None = None

    def __post_init__(self) -> None:
        if self.kind not in ids.KINDS or self.reading not in KIND_READINGS[self.kind]:
            raise ValueError(f"a {self.kind} question is not asked in {self.reading}")
        if self.condition not in ids.CONDITIONS:
            raise ValueError(f"unknown condition: {self.condition!r}")
        if (self.branch_id is None) != (self.condition in ("base", "ctx")):
            raise ValueError("write and wrong have a branch, base and ctx do not")

    @property
    def is_main(self) -> bool:
        """본 판정 질문의 군인가."""
        return self.reading == "solo" and self.kind == "diff"

    @property
    def category(self) -> str:
        return "main" if self.is_main else "aux"


@dataclass(frozen=True)
class Generation:
    question_id: str
    token_ids: tuple[int, ...]
    stop_reason: str  # eos, length
    first_logits_finite: bool  # 첫 답 자리의 logit이 모두 유한한가
    value_logprobs: dict[str, dict[str, float]] | None  # value_ids를 줬을 때


def _check_group(group: QuestionGroup, question_ids: Iterable[str]) -> None:
    for question in question_ids:
        if ids.parse_question_id(question).kind != group.kind:
            raise ValueError(f"{question} is not a {group.kind} question")


def _device(model) -> torch.device:
    return next(model.parameters()).device


def _first_answer(logits: torch.Tensor, value_ids) -> tuple[bool, dict | None]:
    finite = bool(torch.isfinite(logits).all())
    if value_ids is None:
        return finite, None
    logprobs = torch.log_softmax(logits.double(), dim=-1)
    return finite, {
        value: {form: float(logprobs[token]) for form, token in forms.items()}
        for value, forms in value_ids.items()
    }


@torch.no_grad()
def generate_one(
    model,
    input_ids: Sequence[int],
    *,
    question_id: str,
    group: QuestionGroup,
    stop_ids: Sequence[int],
    counters: Counters,
    phase: str,
    value_ids: Mapping[str, Mapping[str, int]] | None = None,
) -> Generation:
    """질문 하나를 padding 없이 낸다."""
    _check_group(group, [question_id])
    stop = set(stop_ids)
    device = _device(model)
    prompt = torch.tensor([list(input_ids)], device=device)
    output = model(input_ids=prompt, use_cache=True, logits_to_keep=1)
    forwards = 1
    finite, logprobs = _first_answer(output.logits[0, -1], value_ids)
    tokens: list[int] = []
    while True:
        token = int(torch.argmax(output.logits[0, -1]))
        tokens.append(token)
        if token in stop or len(tokens) == MAX_NEW_TOKENS:
            break
        output = model(
            input_ids=torch.tensor([[token]], device=device),
            past_key_values=output.past_key_values,
            use_cache=True,
            logits_to_keep=1,
        )
        forwards += 1
    counters.add(
        phase,
        group.category,
        forward_calls=forwards,
        questions=1,
        generate_calls=1,
        new_tokens=len(tokens),
    )
    reason = "eos" if tokens[-1] in stop else "length"
    return Generation(question_id, tuple(tokens), reason, finite, logprobs)


def _first_step_mask(mask: torch.Tensor, dtype: torch.dtype) -> torch.Tensor:
    """왼쪽 padding 묶음의 첫 forward에 쓰는 4차원 mask. padding 자리는 자기 자신만 본다.

    transformers의 eager attention은 softmax를 float32로 해서, float64 모델에서 「전부 가린」
    행이 NaN이 되고 그 NaN이 다음 층의 답 자리까지 번진다. 그래서 행마다 하나는 열어 둔다.
    padding이 아닌 자리가 보는 key는 2차원 mask와 같다.
    """
    width = mask.shape[1]
    square = torch.ones((width, width), dtype=torch.bool, device=mask.device)
    allowed = (square.tril() & mask[:, None, :].bool()) | torch.eye(
        width, dtype=torch.bool, device=mask.device
    )
    additive = torch.zeros(allowed.shape, dtype=dtype, device=mask.device)
    return additive.masked_fill_(~allowed, torch.finfo(dtype).min)[:, None]


@torch.no_grad()
def generate_batch(
    model,
    items: Iterable[tuple[str, Sequence[int]]],
    *,
    group: QuestionGroup,
    batch_size: int,
    stop_ids: Sequence[int],
    pad_id: int,
    counters: Counters,
    phase: str,
    value_ids: Mapping[str, Mapping[str, int]] | None = None,
) -> dict[str, Generation]:
    """한 질문 군의 (질문 id, token)을 질문 id 순의 고정된 묶음으로 낸다(왼쪽 padding)."""
    if group.is_main:
        raise ValueError("main judgement questions are generated one at a time (generate_one)")
    if type(batch_size) is not int or batch_size < 1:
        raise ValueError("batch_size is 1 or more")
    ordered = sorted(items, key=lambda item: item[0])
    if len({question for question, _ in ordered}) != len(ordered):
        raise ValueError("a question id appears twice")
    _check_group(group, [question for question, _ in ordered])
    stop = set(stop_ids)
    device = _device(model)
    results: dict[str, Generation] = {}
    for start in range(0, len(ordered), batch_size):
        chunk = ordered[start : start + batch_size]
        width = max(len(prompt) for _, prompt in chunk)
        batch = torch.full((len(chunk), width), pad_id, dtype=torch.long, device=device)
        mask = torch.zeros_like(batch)
        for row, (_, prompt) in enumerate(chunk):
            batch[row, width - len(prompt) :] = torch.tensor(list(prompt), device=device)
            mask[row, width - len(prompt) :] = 1
        output = model(
            input_ids=batch,
            attention_mask=_first_step_mask(mask, next(model.parameters()).dtype),
            position_ids=(mask.cumsum(-1) - 1).clamp(min=0),
            use_cache=True,
            logits_to_keep=1,
        )
        forwards = 1
        firsts = [_first_answer(output.logits[row, -1], value_ids) for row in range(len(chunk))]
        tokens: list[list[int]] = [[] for _ in chunk]
        running = [True] * len(chunk)
        while True:
            chosen = torch.argmax(output.logits[:, -1], dim=-1)
            for row, token in enumerate(chosen.tolist()):
                if running[row]:
                    tokens[row].append(token)
                    running[row] = token not in stop and len(tokens[row]) < MAX_NEW_TOKENS
            if not any(running):
                break
            # 끝난 행에는 padding token을 넣는다. 그 뒤의 출력은 버린다.
            following = torch.where(
                torch.tensor(running, device=device), chosen, torch.full_like(chosen, pad_id)
            )
            mask = torch.cat([mask, mask.new_ones((len(chunk), 1))], dim=1)
            output = model(
                input_ids=following[:, None],
                attention_mask=mask,
                position_ids=mask.sum(-1, keepdim=True) - 1,
                past_key_values=output.past_key_values,
                use_cache=True,
                logits_to_keep=1,
            )
            forwards += 1
        counters.add(
            phase,
            group.category,
            forward_calls=forwards,
            questions=len(chunk),
            generate_calls=1,
            new_tokens=sum(map(len, tokens)),
        )
        for (question, _), row_tokens, (finite, logprobs) in zip(chunk, tokens, firsts):
            reason = "eos" if row_tokens[-1] in stop else "length"
            results[question] = Generation(question, tuple(row_tokens), reason, finite, logprobs)
    return results


@torch.no_grad()
def window_nll(
    model,
    token_ids: Sequence[int],
    *,
    counters: Counters,
    phase: str,
    category: str = "general-text",
) -> tuple[float, int]:
    """(NLL 합, 센 위치의 수). 첫 token은 조건으로만 쓴다(criteria.md 1절 「ΔPPL의 식」).

    special token을 붙이지 않는다. NLL은 float64로 내어 token 순서대로 더한다.
    """
    if len(token_ids) < 2:
        raise ValueError("a window has at least two tokens")
    device = _device(model)
    tokens = torch.tensor([list(token_ids)], device=device)
    logits = model(input_ids=tokens, use_cache=False).logits[0, :-1]
    logprobs = torch.log_softmax(logits.double(), dim=-1)
    losses = -logprobs.gather(1, tokens[0, 1:, None])[:, 0]
    total = 0.0
    for loss in losses.tolist():
        total += loss
    counters.add(phase, category, forward_calls=1)
    return total, len(token_ids) - 1

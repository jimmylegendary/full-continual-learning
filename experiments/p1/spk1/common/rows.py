"""저장하는 행의 형식 검사와 읽기·쓰기(toy_world_spec.md 9.4절).

`write_rows(path, kind, rows)`는 JSONL 파일을 한 번만 만든다. 행의 key는 정렬해 적고
`NaN`·`Infinity`는 적지 않는다. `write_plan`은 `plan.json` 하나를 같은 방식으로 만든다.
행마다 정해진 key만 받는다. 정답에 속한 것(`ORACLE_ONLY_FIELDS`)은 `oracle` 행에만 있다.

문서가 비워 둔 것과 여기서 정한 것:

- 행의 key. 종류(`kind`)는 `piece`, `question`, `oracle`, `answer`, `general_text`,
  `recall`(조각의 재현)이다. 조각의 `kind` 값은 `original`, `correction`이다.
- 질문의 판독별 조각 id 목록은 `pieces`라는 사전이다. 묻지 않는 판독은 key가 없다.
  `solo`는 조각 하나, `v5`는 원래 조각, `v6`는 정정 조각까지를 context의 순서로 적는다.
  종류마다 묻는 판독은 README.md 6.1절의 표를 따른다.
- 정답 행의 `vocab`은 어휘의 이름(`JOB`, `COLOR`, `OUTCOME`)이고, `evidence`는 근거
  문장의 배열(하나나 둘)이다. `label_overlap`은 값이 겹치는 표지의 이름 배열이다
  (겹침이 없으면 빈 배열). `bundle_id`는 `<조각 id>/<관계>`다. 다른 표면 질문에는 반드시
  있고 2-hop 질문에는 없으며 나머지는 null이어도 된다.
- 답 행의 `stop_reason`은 `eos`(종료 token) 또는 `length`(token 상한)다.
  `value_logprobs`는 값 24개마다 `{"lower": .., "capital": ..}`다.
- log-prob은 0 이하이고 일반 글 구간의 NLL 합은 0 이상이다. 조각의 재현의 수에는 이 검사가 없다.
- 유한하지 않을 수 있는 수는 `X`와 `X_nonfinite`의 짝으로 적는다. `X_nonfinite`가 참이면
  `X`는 null이고, 거짓이면 유한한 수다. `value_logprobs`는 사전 전체에 표시 하나를
  두고, 원소 가운데 null이 있을 때만 참이다.
- 발산해 생성하지 않은 질문(`not_generated`: `diverged-write`)은 생성에 관한 key가 모두
  null이다. 생성한 행의 `not_generated`는 null이다.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import tempfile
from collections.abc import Iterable, Mapping
from pathlib import Path

from experiments.p1.spk1.common import ids

VOCABS = {
    "JOB": ("baker", "barber", "tailor", "potter", "weaver", "farmer", "sailor", "hunter"),
    "COLOR": ("red", "blue", "green", "yellow", "white", "black", "brown", "purple"),
    "OUTCOME": ("silent", "heavy", "warm", "cold", "soft", "dull", "cracked", "crooked"),
}
# 첫 답 자리의 log-prob을 남기는 값 24개(첫 글자 대문자 꼴과 함께).
VALUES = VOCABS["JOB"] + VOCABS["COLOR"] + VOCABS["OUTCOME"]
RELATION_VOCAB = {"work": "JOB", "house": "JOB", "cloak": "COLOR", "lamp": "COLOR"}
MAX_NEW_TOKENS = 16  # toy_world_spec.md 6.3절
STOP_REASONS = ("eos", "length")
NOT_GENERATED_DIVERGED = "diverged-write"
# 판정의 표지(6.4절). 겹침의 표시에도 같은 이름을 쓴다.
LABELS = ("correct", "rival", "stale", "old_rival", "lure-condition", "piece-rule")
KIND_READINGS = {
    "diff": ("solo", "v5"),
    "same": ("solo",),
    "hop2": ("solo", "v5"),
    "revise": ("v6",),
    "keep": ("v6",),
}
RECALL_PHASES = ("before", "after")

PIECE_KEYS = ("piece_id", "context_id", "number", "kind", "text", "token_counts")
QUESTION_KEYS = ("question_id", "text", "pieces")
ORACLE_ONLY_FIELDS = (
    "answer",
    "vocab",
    "rival",
    "stale",
    "old_rival",
    "lure-condition",
    "piece-rule",
    "label_overlap",
    "bundle_id",
    "template",
    "evidence",
    "diag_same_surface",
)
ORACLE_KEYS = ("question_id",) + ORACLE_ONLY_FIELDS
ANSWER_KEYS = (
    "question_id",
    "reading",
    "condition",
    "branch_id",
    "output",
    "output_token_ids",
    "stop_reason",
    "first_logits_finite",
    "value_logprobs",
    "value_logprobs_nonfinite",
    "not_generated",
)
GENERAL_TEXT_KEYS = ("branch_id", "window", "nll_sum", "nll_sum_nonfinite", "tokens")
RECALL_KEYS = ("branch_id", "piece_id", "phase", "loss", "loss_nonfinite", "tokens")
RECALL_TOKEN_KEYS = ("start", "end", "logprob", "logprob_nonfinite", "top1")
PLAN_KEYS = (
    "world_id",
    "seeds",
    "context_pieces",
    "wrong_context",
    "general_text_pieces",
    "write_orders",
)
PLAN_SEED_KEYS = ("world_seed", "order_seed", "harness_seed", "bootstrap_seed", "init_seed")
WRITE_ORDER_KEYS = ("block", "interleave")


class RowError(ValueError):
    """형식에 맞지 않는 행이나 파일."""


# --- small checks ------------------------------------------------------------


def _keys(record, expected: Iterable[str], what: str) -> None:
    if not isinstance(record, Mapping):
        raise RowError(f"{what}: not an object")
    expected = set(expected)
    missing = sorted(expected - set(record))
    extra = sorted(set(record) - expected)
    if missing or extra:
        raise RowError(f"{what}: missing {missing}, unexpected {extra}")


def _text(value, what: str, *, empty: bool = False) -> None:
    if not isinstance(value, str) or (not value and not empty):
        raise RowError(f"{what}: a string is required")


def _flag(value, what: str) -> None:
    if type(value) is not bool:
        raise RowError(f"{what}: true or false is required")


def _count(value, what: str, low: int = 0) -> None:
    if type(value) is not int or value < low:
        raise RowError(f"{what}: an integer of at least {low} is required")


def _one_of(value, allowed, what: str) -> None:
    if not isinstance(value, str) or value not in allowed:
        raise RowError(f"{what}: one of {tuple(allowed)}")


def _id(parser, value, what: str):
    try:
        return parser(value)
    except ValueError as error:
        raise RowError(f"{what}: {error}") from None


def _finite_tree(value, where: str) -> None:
    if isinstance(value, float) and not math.isfinite(value):
        raise RowError(f"{where}: a non-finite number is written as null with its flag")
    if isinstance(value, Mapping):
        for key, item in value.items():
            _finite_tree(item, f"{where}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _finite_tree(item, f"{where}[{index}]")


def _marked(value, flag, what: str) -> None:
    """`value`는 flag가 참이면 null, 거짓이면 유한한 수다."""
    _flag(flag, f"{what}_nonfinite")
    if flag:
        if value is not None:
            raise RowError(f"{what}: a number marked non-finite is null")
    elif type(value) not in (int, float) or not math.isfinite(value):
        raise RowError(f"{what}: null needs the nonfinite flag; otherwise a finite number")


def finite_or_marked(value) -> tuple[float | None, bool]:
    """(값, 유한하지 않음). 행을 만드는 쪽이 쓴다."""
    number = float(value)
    return (number, False) if math.isfinite(number) else (None, True)


# --- row checks ----------------------------------------------------------------


def _check_piece(row) -> None:
    _keys(row, PIECE_KEYS, "piece")
    context, number = _id(ids.parse_piece_id, row["piece_id"], "piece_id")
    if row["context_id"] != context:
        raise RowError("piece: context_id is not the context of piece_id")
    _count(row["number"], "number", 1)
    if row["number"] != number:
        raise RowError("piece: number is not the number of piece_id")
    expected_kind = "correction" if number == ids.CORRECTION_NUMBER else "original"
    if row["kind"] != expected_kind:
        raise RowError(f"piece: kind of number {number} is {expected_kind}")
    _text(row["text"], "text")
    counts = row["token_counts"]
    if not isinstance(counts, Mapping) or not counts:
        raise RowError("token_counts: a count for each tokenizer is required")
    for name, count in counts.items():
        _text(name, "token_counts name")
        _count(count, f"token_counts.{name}", 1)


def _context_pieces(pieces, context: str, what: str) -> list[int]:
    """한 context의 조각 id를 번호가 늘어나는 순서로 적은 목록의 번호."""
    if not isinstance(pieces, list) or not pieces:
        raise RowError(f"{what}: a non-empty list of piece ids")
    numbers = []
    for piece in pieces:
        piece_context, number = _id(ids.parse_piece_id, piece, what)
        if piece_context != context:
            raise RowError(f"{what}: a piece of another context")
        numbers.append(number)
    if numbers != sorted(set(numbers)):
        raise RowError(f"{what}: piece ids in the order of the context, each once")
    return numbers


def _check_question(row) -> None:
    _keys(row, QUESTION_KEYS, "question")
    question = _id(ids.parse_question_id, row["question_id"], "question_id")
    _text(row["text"], "text")
    pieces = row["pieces"]
    if not isinstance(pieces, Mapping) or not pieces:
        raise RowError("pieces: at least one reading")
    allowed = KIND_READINGS[question.kind]
    for reading, listed in pieces.items():
        if reading not in allowed:
            raise RowError(f"pieces: a {question.kind} question is asked in {allowed}")
        numbers = _context_pieces(listed, question.context, f"pieces.{reading}")
        if reading == "solo" and len(numbers) != 1:
            raise RowError("pieces.solo: exactly one piece")
        if reading == "v5" and ids.CORRECTION_NUMBER in numbers:
            raise RowError("pieces.v5: the correction comes after v5")
        if reading == "v6" and ids.CORRECTION_NUMBER not in numbers:
            raise RowError("pieces.v6: includes the correction")


def _check_oracle(row) -> None:
    _keys(row, ORACLE_KEYS, "oracle")
    question = _id(ids.parse_question_id, row["question_id"], "question_id")
    kind = question.kind
    vocab = "OUTCOME" if kind == "hop2" else RELATION_VOCAB[question.relation]
    if row["vocab"] != vocab:
        raise RowError(f"oracle: the vocabulary of this question is {vocab}")
    values = VOCABS[vocab]
    _one_of(row["answer"], values, "answer")
    for name in ("rival", "stale", "old_rival", "lure-condition", "piece-rule"):
        if row[name] is not None:
            _one_of(row[name], values, name)
    # 종류마다 있는 값과 없는 값(6.4절의 표).
    present = {
        "diff": ("rival",),
        "same": ("rival",),
        "revise": ("rival", "stale"),
        "keep": ("rival", "old_rival"),
        "hop2": ("rival", "lure-condition"),
    }[kind]
    optional = ("piece-rule",) if kind == "hop2" else ()
    for name in ("rival", "stale", "old_rival", "lure-condition", "piece-rule"):
        if name in present and row[name] is None:
            raise RowError(f"oracle: a {kind} question has {name}")
        if name not in present + optional and row[name] is not None:
            raise RowError(f"oracle: a {kind} question has no {name}")
    overlap = row["label_overlap"]
    if not isinstance(overlap, list):
        raise RowError("label_overlap: a list")
    for label in overlap:
        _one_of(label, LABELS, "label_overlap")
    if len(set(overlap)) != len(overlap) or len(overlap) == 1:
        raise RowError("label_overlap: two or more different labels, or empty")
    if kind == "diff" or row["bundle_id"] is not None:
        _text(row["bundle_id"], "bundle_id")
        piece, _, relation = row["bundle_id"].rpartition("/")
        context, _ = _id(ids.parse_piece_id, piece, "bundle_id")
        if context != question.context or relation != question.relation:
            raise RowError("oracle: bundle_id is <piece id>/<relation> of the question")
    if kind == "same":
        if row["template"] is not None:
            raise RowError("oracle: a same-surface question has no template number")
    elif type(row["template"]) is not int or row["template"] not in (1, 2):
        raise RowError("oracle: template is 1 or 2")
    evidence = row["evidence"]
    if not isinstance(evidence, list) or len(evidence) not in (1, 2):
        raise RowError("evidence: one or two sentences")
    for sentence in evidence:
        _text(sentence, "evidence")
    _flag(row["diag_same_surface"], "diag_same_surface")
    if row["diag_same_surface"] != (kind == "same"):
        raise RowError("oracle: diag_same_surface is true exactly for same-surface questions")


def _check_branch_of(row, question: ids.Question) -> None:
    condition, branch = row["condition"], row["branch_id"]
    if condition in ("base", "ctx"):
        if branch is not None:
            raise RowError(f"answer: {condition} has no branch")
        return
    parsed = _id(ids.parse_branch_id, branch, "branch_id")
    world = ids.parse_context_id(question.context)[0]
    if ids.parse_context_id(parsed.context)[0] != world:
        raise RowError("answer: the branch belongs to another world")
    if (parsed.context == question.context) != (condition == "write"):
        raise RowError("answer: write uses the question's context, wrong uses another")
    reading = "solo" if parsed.reading.startswith("solo-") else parsed.reading
    if reading != row["reading"]:
        raise RowError("answer: the branch was not written for this reading")


def _check_answer(row) -> None:
    _keys(row, ANSWER_KEYS, "answer")
    question = _id(ids.parse_question_id, row["question_id"], "question_id")
    _one_of(row["reading"], KIND_READINGS[question.kind], "reading")
    _one_of(row["condition"], ids.CONDITIONS, "condition")
    _check_branch_of(row, question)
    generated = (
        "output",
        "output_token_ids",
        "stop_reason",
        "first_logits_finite",
        "value_logprobs",
        "value_logprobs_nonfinite",
    )
    if row["not_generated"] is not None:
        _one_of(row["not_generated"], (NOT_GENERATED_DIVERGED,), "not_generated")
        if row["condition"] not in ("write", "wrong"):
            raise RowError("answer: only a written branch can be skipped for divergence")
        if any(row[name] is not None for name in generated):
            raise RowError("answer: a question that was not generated has null results")
        return
    _text(row["output"], "output", empty=True)
    token_ids = row["output_token_ids"]
    if not isinstance(token_ids, list) or not 1 <= len(token_ids) <= MAX_NEW_TOKENS:
        raise RowError(f"output_token_ids: 1 to {MAX_NEW_TOKENS} token ids")
    for token in token_ids:
        _count(token, "output_token_ids")
    _one_of(row["stop_reason"], STOP_REASONS, "stop_reason")
    _flag(row["first_logits_finite"], "first_logits_finite")
    logprobs = row["value_logprobs"]
    _keys(logprobs, VALUES, "value_logprobs")
    nulls = 0
    for value, forms in logprobs.items():
        _keys(forms, ("lower", "capital"), f"value_logprobs.{value}")
        for form, number in forms.items():
            if number is None:
                nulls += 1
            elif type(number) not in (int, float) or not math.isfinite(number):
                raise RowError(f"value_logprobs.{value}.{form}: a finite number or null")
            elif number > 0:
                raise RowError(f"value_logprobs.{value}.{form}: a log-prob is 0 or less")
    _flag(row["value_logprobs_nonfinite"], "value_logprobs_nonfinite")
    if row["value_logprobs_nonfinite"] != bool(nulls):
        raise RowError("value_logprobs: null and the nonfinite flag go together")


def _check_general_text(row) -> None:
    _keys(row, GENERAL_TEXT_KEYS, "general_text")
    if row["branch_id"] is not None:
        _id(ids.parse_branch_id, row["branch_id"], "branch_id")
    _count(row["window"], "window")
    _marked(row["nll_sum"], row["nll_sum_nonfinite"], "nll_sum")
    if not row["nll_sum_nonfinite"] and row["nll_sum"] < 0:
        raise RowError("nll_sum: a sum of NLL is 0 or more")
    _count(row["tokens"], "tokens", 1)


def _check_recall(row) -> None:
    _keys(row, RECALL_KEYS, "recall")
    branch = _id(ids.parse_branch_id, row["branch_id"], "branch_id")
    context, _ = _id(ids.parse_piece_id, row["piece_id"], "piece_id")
    if context != branch.context:
        raise RowError("recall: the piece belongs to another context")
    _one_of(row["phase"], RECALL_PHASES, "phase")
    _marked(row["loss"], row["loss_nonfinite"], "loss")
    if not isinstance(row["tokens"], list) or not row["tokens"]:
        raise RowError("tokens: a non-empty list")
    for token in row["tokens"]:
        _keys(token, RECALL_TOKEN_KEYS, "recall token")
        _count(token["start"], "start")
        _count(token["end"], "end", token["start"])
        _marked(token["logprob"], token["logprob_nonfinite"], "logprob")
        _flag(token["top1"], "top1")


# kind -> (검사, 같은 파일에서 겹치면 안 되는 key)
_ROWS = {
    "piece": (_check_piece, ("piece_id",)),
    "question": (_check_question, ("question_id",)),
    "oracle": (_check_oracle, ("question_id",)),
    "answer": (_check_answer, ("question_id", "reading", "condition")),
    "general_text": (_check_general_text, ("branch_id", "window")),
    "recall": (_check_recall, ("branch_id", "piece_id", "phase")),
}
ROW_KINDS = tuple(_ROWS)


def check_row(kind: str, row) -> None:
    if kind not in _ROWS:
        raise RowError(f"unknown row kind: {kind!r}")
    _finite_tree(row, kind)
    _ROWS[kind][0](row)


def check_rows(kind: str, rows: Iterable[Mapping]) -> list:
    """행마다 검사하고 같은 파일에서 겹치는 key가 있는지 본다."""
    rows = list(rows)
    seen = set()
    for index, row in enumerate(rows):
        try:
            check_row(kind, row)
        except RowError as error:
            raise RowError(f"row {index}: {error}") from None
        key = tuple(row[name] for name in _ROWS[kind][1])
        if key in seen:
            raise RowError(f"row {index}: the same {', '.join(_ROWS[kind][1])} appears twice")
        seen.add(key)
    return rows


def check_plan(plan) -> None:
    _finite_tree(plan, "plan")
    _keys(plan, PLAN_KEYS, "plan")
    world = _id(ids.parse_world_id, plan["world_id"], "world_id")
    seeds = plan["seeds"]
    _keys(seeds, PLAN_SEED_KEYS, "seeds")
    for name, seed in seeds.items():
        _count(seed, f"seeds.{name}")
    if seeds["world_seed"] != world.seed:
        raise RowError("plan: world_seed is not the seed of world_id")

    contexts = plan["context_pieces"]
    if not isinstance(contexts, Mapping) or not contexts:
        raise RowError("context_pieces: a list of pieces for each context")
    originals = []
    listed = set()
    for context, pieces in contexts.items():
        context_world, _ = _id(ids.parse_context_id, context, "context_pieces")
        if context_world != plan["world_id"]:
            raise RowError("context_pieces: a context of another world")
        numbers = _context_pieces(pieces, context, f"context_pieces.{context}")
        listed.update(pieces)
        originals += [
            piece for piece, number in zip(pieces, numbers) if number != ids.CORRECTION_NUMBER
        ]

    wrong = plan["wrong_context"]
    _keys(wrong, contexts, "wrong_context")
    for context, other in wrong.items():
        if other == context or wrong.get(other) != context:
            raise RowError("wrong_context: pairs of two different contexts")

    measured = plan["general_text_pieces"]
    if not isinstance(measured, list) or len(set(measured)) != len(measured):
        raise RowError("general_text_pieces: a list of different pieces")
    if not set(measured) <= listed:
        raise RowError("general_text_pieces: a piece that is not in context_pieces")

    orders = plan["write_orders"]
    _keys(orders, WRITE_ORDER_KEYS, "write_orders")
    for name, order in orders.items():
        if not isinstance(order, list) or sorted(order) != sorted(originals):
            raise RowError(f"write_orders.{name}: every original piece once")


# --- row builders ----------------------------------------------------------------


def answer_row(
    *,
    question_id: str,
    reading: str,
    condition: str,
    branch_id: str | None,
    output: str,
    output_token_ids: Iterable[int],
    stop_reason: str,
    first_logits_finite: bool,
    value_logprobs: Mapping[str, Mapping[str, float]],
) -> dict:
    """생성한 질문의 행. 유한하지 않은 log-prob은 null과 표시로 바꾼다."""
    marked = {
        value: {form: finite_or_marked(number)[0] for form, number in forms.items()}
        for value, forms in value_logprobs.items()
    }
    row = {
        "question_id": question_id,
        "reading": reading,
        "condition": condition,
        "branch_id": branch_id,
        "output": output,
        "output_token_ids": list(output_token_ids),
        "stop_reason": stop_reason,
        "first_logits_finite": first_logits_finite,
        "value_logprobs": marked,
        "value_logprobs_nonfinite": any(
            number is None for forms in marked.values() for number in forms.values()
        ),
        "not_generated": None,
    }
    check_row("answer", row)
    return row


def skipped_answer_row(*, question_id: str, reading: str, condition: str, branch_id: str) -> dict:
    """쓰기 중에 발산해 생성하지 않은 질문의 행."""
    row = {name: None for name in ANSWER_KEYS}
    row.update(
        question_id=question_id,
        reading=reading,
        condition=condition,
        branch_id=branch_id,
        not_generated=NOT_GENERATED_DIVERGED,
    )
    check_row("answer", row)
    return row


def general_text_row(*, branch_id: str | None, window: int, nll_sum: float, tokens: int) -> dict:
    value, nonfinite = finite_or_marked(nll_sum)
    row = {
        "branch_id": branch_id,
        "window": window,
        "nll_sum": value,
        "nll_sum_nonfinite": nonfinite,
        "tokens": tokens,
    }
    check_row("general_text", row)
    return row


def recall_row(
    *, branch_id: str, piece_id: str, phase: str, loss: float, tokens: Iterable[Mapping]
) -> dict:
    """`tokens`는 `start`, `end`, `logprob`(float), `top1`을 가진 사전들이다."""
    value, nonfinite = finite_or_marked(loss)
    built = []
    for token in tokens:
        logprob, token_nonfinite = finite_or_marked(token["logprob"])
        built.append(
            {
                "start": token["start"],
                "end": token["end"],
                "logprob": logprob,
                "logprob_nonfinite": token_nonfinite,
                "top1": token["top1"],
            }
        )
    row = {
        "branch_id": branch_id,
        "piece_id": piece_id,
        "phase": phase,
        "loss": value,
        "loss_nonfinite": nonfinite,
        "tokens": built,
    }
    check_row("recall", row)
    return row


# --- files -------------------------------------------------------------------


def _line(record) -> str:
    return json.dumps(
        record, ensure_ascii=False, separators=(",", ":"), sort_keys=True, allow_nan=False
    ) + "\n"


def create_once(path: str | os.PathLike, payload: bytes) -> None:
    """다 쓰인 파일을 한 번에 만든다. 이미 있으면 FileExistsError."""
    path = Path(path)
    handle, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o644)
        os.link(temporary, path)
    finally:
        with contextlib.suppress(OSError):
            os.unlink(temporary)


def _no_constant(text: str):
    raise RowError(f"the file has {text}")


def _unique(pairs):
    record = dict(pairs)
    if len(record) != len(pairs):
        raise RowError("the file repeats a key")
    return record


def _load(text: str):
    try:
        return json.loads(text, parse_constant=_no_constant, object_pairs_hook=_unique)
    except json.JSONDecodeError as error:
        raise RowError(f"not JSON: {error.msg}") from None


def write_rows(path: str | os.PathLike, kind: str, rows: Iterable[Mapping]) -> None:
    rows = check_rows(kind, rows)
    create_once(path, "".join(map(_line, rows)).encode("utf-8"))


def read_rows(path: str | os.PathLike, kind: str) -> list:
    text = Path(path).read_bytes().decode("utf-8")
    if text and not text.endswith("\n"):
        raise RowError("the last line is cut off")
    return check_rows(kind, [_load(line) for line in text.split("\n")[:-1]])


def write_plan(path: str | os.PathLike, plan: Mapping) -> None:
    check_plan(plan)
    create_once(path, _line(plan).encode("utf-8"))


def read_plan(path: str | os.PathLike) -> dict:
    plan = _load(Path(path).read_bytes().decode("utf-8"))
    check_plan(plan)
    return plan

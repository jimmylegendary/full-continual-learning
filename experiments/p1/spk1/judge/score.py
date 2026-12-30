"""답 행에 표지를 붙인다(toy_world_spec.md 6.4절). 결정론이고 모델이 없다.

`World`는 세계 폴더의 내용(정답 포함)이고 `grade(world, rows)`가 답 행마다 `Grade`를 준다.
여기의 표지는 발산을 보기 전의 것이다. 발산한 가지의 질문을 형식 실패로 바꾸는 것은
`cell.py`가 한다(가지 단위로 정하기 때문이다).

문서가 비워 둔 것과 여기서 정한 것:

- special token은 두 기반의 tokenizer가 가진 이름(`SPECIAL_TOKENS`)을 글자 그대로 지운다. 공백을
  넣지 않으므로 양옆의 글자가 붙는다(6.4절 1번). 저장한 출력은 이미 special token을 뗀 글이라 남은
  것이 있을 때만 듣는다.
- 문장 부호는 Unicode 분류가 P나 S인 글자다. 낱말은 글자까지 같아야 값이다(`bakers`는 아니다).
- `base`의 답 행은 만드는 자리(`BASE_MADE`)에만 있고 본문마다 하나다. 나머지 자리는 본문이 같은
  질문의 답을 쓴다. 아니면 `ValueError`다(`base_answers`).
- `piece-rule`이 든 겹침은 조각 직후에서만 겹침이다. 누적에서는 그것을 뺀 나머지가 둘 이상일
  때만 겹침으로 센다.
- 첫 token 후보 순위는 정답의 log-prob이 나머지 일곱보다 클 때만 맞힌 것이다(같으면 아니다).
  값의 첫 token id는 답 행에 없으므로 shard의 설정에서 받는다.
- 조각의 재현에서 「값 낱말」은 조각 본문에 나온 값 어휘 24개의 낱말 전부다(규칙 문장의 직업과
  결과도 든다). 글자 구간이 하나라도 겹치는 token을 센다.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping
from fractions import Fraction
from typing import NamedTuple

from experiments.p1.spk1.common import ids
from experiments.p1.spk1.common.rows import LABELS, VALUES, VOCABS

CORRECT, RIVAL = "correct", "rival"
OTHER, FORMAT_FAIL = "other", "format_fail"
PIECE_RULE = "piece-rule"

# (판독, 종류) -> 도는 조건(README.md 6.1절). `base`는 다시 쓰는 답을 포함한다.
ASKED = {
    ("solo", "diff"): ("base", "ctx", "write", "wrong"),
    ("solo", "same"): ("base", "ctx", "write"),
    ("solo", "hop2"): ("base", "ctx", "write", "wrong"),
    ("v5", "diff"): ("base", "ctx", "write", "wrong"),
    ("v5", "hop2"): ("base", "ctx", "write", "wrong"),
    ("v6", "revise"): ("base", "ctx", "write"),
    ("v6", "keep"): ("base", "ctx", "write"),
}
MAIN = ("solo", "diff")
# base가 답을 만드는 자리(만드는 차례) -> 그 본문을 앞에서 이미 답하는 자리. 앞의 자리를 묻는 실행에서는
# 새로 만들지 않는다: 조각 직후의 2-hop은 누적 판독을 뺀 실행에서만 만든다(README.md 6.1절, 8절).
BASE_MADE = {
    MAIN: None,
    ("solo", "same"): None,
    ("v5", "hop2"): None,
    ("solo", "hop2"): ("v5", "hop2"),
}

SPECIAL_TOKENS = (
    "<|endoftext|>", "<|im_start|>", "<|im_end|>", "<repo_name>", "<reponame>", "<file_sep>",
    "<filename>", "<gh_stars>", "<issue_start>", "<issue_comment>", "<issue_closed>",
    "<jupyter_start>", "<jupyter_text>", "<jupyter_code>", "<jupyter_output>",
    "<jupyter_script>", "<empty_output>",
)  # fmt: skip
_SPECIAL = re.compile("|".join(map(re.escape, SPECIAL_TOKENS)))
_VALUE_WORD = re.compile(r"\b(?:%s)\b" % "|".join(VALUES))


def words(output: str) -> list[str]:
    """6.4절 1번: special token의 문자열을 지우고, 소문자로 바꾸고, 범주 P와 S의 글자에서 나눈다."""
    text = _SPECIAL.sub("", output).lower()
    return "".join(" " if unicodedata.category(c)[0] in "PS" else c for c in text).split()


def answer_value(output: str, vocab: str) -> str | None:
    """출력에 나온 그 어휘의 값이 꼭 하나면 그 값."""
    found = set(words(output)) & set(VOCABS[vocab])
    return found.pop() if len(found) == 1 else None


def label(oracle: Mapping, value: str | None, reading: str) -> str:
    """답의 표지 하나. 값이 겹치면 우선순위(`rows.LABELS`의 순서)가 앞인 것이다."""
    if value is None:
        return FORMAT_FAIL
    if value == oracle["answer"]:
        return CORRECT
    for name in LABELS[1:]:
        if oracle[name] == value and (name != PIECE_RULE or reading == "solo"):
            return name
    return OTHER


def overlap(oracle: Mapping, reading: str) -> tuple[str, ...]:
    """이 판독에서 값이 겹치는 표지."""
    found = tuple(n for n in oracle["label_overlap"] if n != PIECE_RULE or reading == "solo")
    return found if len(found) > 1 else ()


class Grade(NamedTuple):
    row: Mapping  # 답 행. 다시 쓴 base의 답이면 원래 질문의 행이다
    generated: bool
    finite: bool | None  # 첫 답 자리 logit이 모두 유한한가. 생성하지 않았으면 None
    label: str | None  # 생성하지 않았으면 None
    value: str | None
    # 조각 직후 2-hop에서만 참·거짓이다. 발산을 보기 전의 값이고 반영한 것은
    # `cell.ObservedWorld.hit_piece_rule`이다.
    hit_piece_rule: bool | None


class World:
    """채점이 보는 세계 하나. `records`는 `toy_world.files.read_records`의 결과다."""

    def __init__(self, records: Mapping) -> None:
        self.plan = records["plan.json"]
        self.id = self.plan["world_id"]
        self.seed = self.plan["seeds"]["world_seed"]
        self.oracle = {row["question_id"]: row for row in records["oracle.jsonl"]}
        self.questions = {row["question_id"]: row for row in records["questions.jsonl"]}
        self.texts = {row["piece_id"]: row["text"] for row in records["pieces.jsonl"]}
        if set(self.oracle) != set(self.questions):
            raise ValueError(f"{self.id}: the questions and the oracle do not match")
        self.asked: dict[tuple[str, str], list[str]] = defaultdict(list)
        main = defaultdict(list)
        for question in sorted(self.questions):
            kind = question.rpartition("/")[2]
            for reading, pieces in self.questions[question]["pieces"].items():
                self.asked[reading, kind].append(question)
                if (reading, kind) == MAIN:
                    main[pieces[0]].append(question)
        self.contexts = sorted(self.plan["context_pieces"])
        # 원래 조각 id -> 본 판정 질문(질문 id 순)
        self.main = {
            piece: tuple(main[piece])
            for context in self.contexts
            for piece in self.plan["context_pieces"][context]
            if ids.parse_piece_id(piece)[1] != ids.CORRECTION_NUMBER
        }

    def neighbour(self, piece: str) -> str:
        """「틀린 조각」: 규칙이 다른 이웃 context의 같은 번호 조각."""
        context, number = ids.parse_piece_id(piece)
        return ids.piece_id(self.plan["wrong_context"][context], number)

    @property
    def pairs(self) -> list[tuple[str, str]]:
        """이웃 조각 쌍. (작은 쪽 context 번호, 조각 번호) 순이고 작은 쪽이 앞이다."""

        def place(piece: str) -> tuple[int, int]:
            context, number = ids.parse_piece_id(piece)
            return ids.parse_context_id(context)[1], number

        found = [(piece, self.neighbour(piece)) for piece in self.main]
        return sorted((p for p in found if place(p[0]) < place(p[1])), key=lambda p: place(p[0]))

    def branch_place(self, question: str, reading: str, condition: str) -> tuple[str, str]:
        """`write`나 `wrong`으로 답한 가지의 (context id, 가지의 판독)."""
        piece = self.questions[question]["pieces"][reading][0]
        if condition == "wrong":
            piece = self.neighbour(piece)
        context, number = ids.parse_piece_id(piece)
        return context, f"solo-p{number}" if reading == "solo" else reading


def _grade(world: World, question: str, reading: str, row: Mapping) -> Grade:
    after_piece = reading == "solo" and question.endswith("/hop2")
    if row["not_generated"] is not None:
        return Grade(row, False, None, None, None, False if after_piece else None)
    oracle = world.oracle[question]
    value = answer_value(row["output"], oracle["vocab"])
    piece_rule = None
    if after_piece:
        piece_rule = value is not None and value == oracle[PIECE_RULE]
    return Grade(
        row, True, row["first_logits_finite"], label(oracle, value, reading), value, piece_rule
    )


def base_answers(world: World, rows: Iterable[Mapping]) -> dict[str, Mapping]:
    """질문의 본문 -> `base`의 답 행. `rows`의 다른 조건은 보지 않는다.

    만드는 자리가 아닌 곳의 행이 있거나 본문이 글자까지 같은 질문의 행이 둘이면 `ValueError`다.
    """
    found: dict[str, Mapping] = {}
    for row in rows:
        if row["condition"] != "base":
            continue
        question, reading = row["question_id"], row["reading"]
        if (reading, question.rpartition("/")[2]) not in BASE_MADE:
            raise ValueError(f"base is not asked for {question} in {reading}")
        first = found.setdefault(world.questions[question]["text"], row)
        if first is not row:
            raise ValueError(
                f"two answers for {question}, {reading}, base: the same text as "
                f"{first['question_id']}, {first['reading']}"
            )
    return found


def _reused(world: World, by_text: Mapping[str, Mapping]) -> Iterator[tuple]:
    """base가 도는 (질문, 판독)마다 쓸 행."""
    for (reading, _), questions in world.asked.items():
        for question in questions:
            row = by_text.get(world.questions[question]["text"])
            if row is not None:
                yield question, reading, row


def check_asked(world: World, row: Mapping) -> None:
    """그 세계가 묻는 (질문, 판독)의 답 행이 아니면 `ValueError`다. 행의 가지와 조건은 보지 않는다."""
    question, reading = row["question_id"], row["reading"]
    if question not in world.questions or reading not in world.questions[question]["pieces"]:
        raise ValueError(f"{question} is not asked in {reading} of {world.id}")


def grade(world: World, rows: Iterable[Mapping]) -> dict[tuple[str, str, str], Grade]:
    """(질문 id, 판독, 조건) -> `Grade`. `base`의 답은 본문이 같은 질문마다 자기 정답으로 채점한다."""
    rows = list(rows)
    grades: dict[tuple[str, str, str], Grade] = {}
    for row in rows:
        check_asked(world, row)
        question, reading, condition = row["question_id"], row["reading"], row["condition"]
        if condition == "base":
            continue
        if condition not in ASKED[reading, question.rpartition("/")[2]]:
            raise ValueError(f"{condition} is not asked for {question} in {reading}")
        if (question, reading, condition) in grades:
            raise ValueError(f"two answers for {question}, {reading}, {condition}")
        grades[question, reading, condition] = _grade(world, question, reading, row)
    for question, reading, row in _reused(world, base_answers(world, rows)):
        grades[question, reading, "base"] = _grade(world, question, reading, row)
    return grades


# --- 진단 -----------------------------------------------------------------------


def _form_max(forms: Mapping[str, float | None]) -> float | None:
    """소문자 꼴과 대문자 꼴 가운데 큰 쪽. 하나라도 유한하지 않으면 None."""
    return None if None in forms.values() else max(forms.values())


def answer_logprob(oracle: Mapping, row: Mapping) -> float | None:
    """정답 값의 첫 token이 첫 답 자리에서 받은 log-prob(criteria.md 4절 5번)."""
    return _form_max(row["value_logprobs"][oracle["answer"]])


def distinct_first_tokens(token_ids: Mapping[str, Mapping[str, int]]) -> set[str]:
    """값 여덟의 첫 token(두 꼴)이 서로 다른 어휘의 이름."""
    found = set()
    for vocab, values in VOCABS.items():
        forms = [set(token_ids[value].values()) for value in values]
        if len(set().union(*forms)) == sum(map(len, forms)):
            found.add(vocab)
    return found


def ranked_first(oracle: Mapping, row: Mapping) -> bool:
    """첫 답 자리에서 어휘의 값 여덟 가운데 정답이 홀로 1순위인가."""
    best = {value: _form_max(row["value_logprobs"][value]) for value in VOCABS[oracle["vocab"]]}
    answer = best.pop(oracle["answer"])
    return None not in (answer, *best.values()) and answer > max(best.values())


def recall_top1(text: str, tokens: Iterable[Mapping]) -> tuple[int, int]:
    """(1순위로 예측된 수, 값 낱말에 걸친 token의 수)."""
    spans = [match.span() for match in _VALUE_WORD.finditer(text)]
    hits = [
        token["top1"]
        for token in tokens
        if any(token["start"] < end and start < token["end"] for start, end in spans)
    ]
    return sum(hits), len(hits)


def share(count: int, total: int) -> Fraction | None:
    return Fraction(count, total) if total else None

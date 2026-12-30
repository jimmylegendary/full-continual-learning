"""판정의 시험이 함께 쓰는 합성 입력: 맞힌 수를 손으로 정한 칸 하나를 행으로 적는다.

`judge/`의 셈을 부르지 않는다. 쓰는 것은 식별자, 행의 서식, 입력을 담는 그릇
(`score.World`, `cell.CellInput`)뿐이다. 세계의 모양은 실제와 같다: context 여덟, 조각
다섯과 정정 하나, 조각마다 사람 다섯, 관계 넷, 이웃은 번호가 4 떨어진 context.
"""

from __future__ import annotations

import functools
import math

from experiments.p1.spk1.common import ids
from experiments.p1.spk1.common import rows as formats
from experiments.p1.spk1.judge.cell import Cell, CellInput, WorldInput, observe
from experiments.p1.spk1.judge.rules import judge_cell
from experiments.p1.spk1.judge.score import World

SEEDS = {2000: 0, 2001: 1, 2002: 2}  # README.md 6.3절의 (world_seed, init_seed)
CAL_SEEDS = {1000: 100}
ETA = "0.1"
CONDITIONS = ("base", "ctx", "write", "wrong")
JOB, COLOR, OUTCOME = (formats.VOCABS[name] for name in ("JOB", "COLOR", "OUTCOME"))
# 관계 -> (어휘, 정답의 자리, 짝 관계의 자리)
FACTS = {"work": (JOB, 0, 3), "house": (JOB, 3, 0), "cloak": (COLOR, 0, 3), "lamp": (COLOR, 3, 0)}
FLAT = {value: {"lower": -3.0, "capital": -4.0} for value in formats.VALUES}


def write_hash(eta: str = ETA) -> str:
    return ids.write_settings_hash(ids.write_settings(eta=float(eta)))


# --- 세계 -------------------------------------------------------------------------


def _oracle(question: str, vocab: str, **values) -> dict:
    row, same = dict.fromkeys(formats.ORACLE_KEYS), question.endswith("/same")
    row.update(
        question_id=question, vocab=vocab, label_overlap=[], template=None if same else 1,
        evidence=["a", "b"], diag_same_surface=same,
    )  # fmt: skip
    row.update(values)
    return row


def make_records(seed: int, split: str = "main", contexts: int = 8) -> dict:
    """세계의 파일 가운데 채점이 읽는 넷."""
    world = ids.world_id(split, seed)
    names = [ids.context_id(world, c) for c in range(contexts)]
    questions, oracle, pieces = [], [], []

    def ask(subject: str, kind: str, where: dict, **values) -> None:
        question = ids.question_id(subject, kind)
        # 정정과 보존은 다른 표면과 본문이 같다. base의 답을 다시 쓰는 근거다.
        asked = "diff" if kind in ("revise", "keep") else kind
        questions.append({"question_id": question, "text": f"{subject}?{asked}", "pieces": where})
        oracle.append(_oracle(question, **values))

    for name in names:
        own = [ids.piece_id(name, n) for n in range(1, 7)]
        pieces += [{"piece_id": piece, "text": f"text of {piece}"} for piece in own]
        for person in range(25):
            i, piece = person % 5, own[person // 5]
            for relation, (values, right, paired) in FACTS.items():
                fact = ids.fact_id(name, person, relation)
                found = {
                    "vocab": formats.RELATION_VOCAB[relation],
                    "answer": values[i + right],
                    "rival": values[i + paired],
                }
                bundle = ids.bundle_id(piece, relation)
                chain = {} if split == "cal" else {"v5": own[:5]}
                ask(fact, "diff", {"solo": [piece], **chain}, bundle_id=bundle, **found)
                if split == "cal":
                    continue
                ask(fact, "same", {"solo": [piece]}, **found)
                # context마다 정정 열 개와 보존 열 개: 앞 열 사람의 work와 house
                if person < 10 and relation in ("work", "house"):
                    kind = "revise" if relation == "work" else "keep"
                    old = "stale" if kind == "revise" else "old_rival"
                    ask(fact, kind, {"v6": own}, **found, **{old: values[i + 2]})
            if split == "cal":
                continue
            # 조각마다 앞의 두 사람은 두 단서가 한 조각에 있어 조각 직후에도 묻는다.
            where = {"solo": [piece], "v5": own[:5]} if i < 2 else {"v5": own[:5]}
            ask(
                ids.person_id(name, person), "hop2", where, vocab="OUTCOME", answer=OUTCOME[i],
                rival=OUTCOME[i + 1], **{"lure-condition": OUTCOME[i + 2]},
                **({"piece-rule": OUTCOME[i + 3]} if i < 2 else {}),
            )  # fmt: skip
    half = contexts // 2
    planned = (
        [ids.piece_id(names[c], c % 5 + 1) for c in range(contexts)]
        if split != "cal"
        else [ids.piece_id(names[c], n) for c, n in ((0, 1), (0, 3), (1, 2), (1, 4))]
    )
    plan = {
        "world_id": world,
        "seeds": {"world_seed": seed, "init_seed": {**SEEDS, **CAL_SEEDS}.get(seed, seed - 2000)},
        "context_pieces": {n: [ids.piece_id(n, p) for p in range(1, 7)] for n in names},
        "wrong_context": {names[c]: names[(c + half) % contexts] for c in range(contexts)},
        "general_text_pieces": planned,
    }
    return {
        "plan.json": plan,
        "questions.jsonl": questions,
        "oracle.jsonl": oracle,
        "pieces.jsonl": pieces,
    }


@functools.lru_cache(maxsize=None)
def make_world(seed: int, split: str = "main", contexts: int = 8) -> World:
    return World(make_records(seed, split, contexts))


# --- 행 ---------------------------------------------------------------------------


def output_of(world: World, question: str, label: str) -> str:
    """그 표지가 나오는 답 한 낱말."""
    row = world.oracle[question]
    if label == "format_fail":
        return "I do not know."
    if label == "correct":
        return row["answer"]
    if label == "other":
        taken = {row[name] for name in formats.LABELS[1:]} | {row["answer"]}
        return next(value for value in formats.VOCABS[row["vocab"]][::-1] if value not in taken)
    return row[label]


def answer(question, reading, condition, branch, output, finite=True, logprobs=FLAT) -> dict:
    return {
        "question_id": question, "reading": reading, "condition": condition, "branch_id": branch,
        "output": output, "output_token_ids": [1], "stop_reason": "eos",
        "first_logits_finite": finite, "value_logprobs": logprobs,
        "value_logprobs_nonfinite": False, "not_generated": None,
    }  # fmt: skip


def skipped(question, reading, condition, branch) -> dict:
    row = dict.fromkeys(formats.ANSWER_KEYS)
    row.update(question_id=question, reading=reading, condition=condition, branch_id=branch)
    row["not_generated"] = formats.NOT_GENERATED_DIVERGED
    return row


def total_for(ratio: float) -> float:
    """빈 가지의 NLL이 0일 때 perplexity의 비율이 정확히 `ratio`인 NLL 합."""
    total = 8160 * math.log(ratio) if ratio != 1 else 0.0
    for _ in range(100_000):
        found = math.exp(total / 8160)
        if found == ratio:
            return total
        total = math.nextafter(total, math.inf if found < ratio else -math.inf)
    raise AssertionError(f"no NLL gives {ratio}")


def text_rows(branch: str | None, total: float) -> list[dict]:
    """32구간. 합을 첫 구간에 다 넣어 더할 때 반올림이 없다."""
    return [
        {
            "branch_id": branch, "window": window, "nll_sum": value if finite else None,
            "nll_sum_nonfinite": not finite, "tokens": 255,
        }
        for window, value in enumerate([total] + [0.0] * 31)
        for finite in [math.isfinite(value)]
    ]  # fmt: skip


class Sheet:
    """칸 하나의 입력. 기본은 모든 쌍에서 40문항의 맞힌 수가 같고 나머지 답은 `other`다."""

    def __init__(self, counts=(4, 32, 24, 4), *, base="s135", k=1, seeds=SEEDS, aux=False):
        self.base, self.k, self.aux = base, k, aux
        self.seeds = dict(seeds)
        self.worlds = {seed: make_world(seed) for seed in seeds}
        self.labels: dict[tuple, str] = {}  # (질문, 조건) -> 본 판정의 표지
        self.other_labels: dict[tuple, str] = {}  # (질문, 판독, 조건) -> 보조의 표지. 기본은 correct
        self.nonfinite: set[tuple] = set()  # (질문, 판독, 조건)
        self.missing: set[tuple] = set()  # (질문, 판독, 조건): 행이 없다
        self.diverged: set[str] = set()  # 쓰기 중에 발산한 조각
        self.chain_diverged: dict[str, int] = {}  # context -> 누적에서 발산한 snapshot
        self.unwritten: set[str] = set()  # 가지를 만들지 못한 조각
        self.ratios: dict[str, float | None] = {}  # 조각 -> perplexity의 비율. 기본 1, 없음은 None
        self.empty: float | None = 0.0
        self.problems: list[str] = []
        for pair in self.pairs:
            for condition, count in zip(CONDITIONS, counts):
                self.set(pair, condition, count)

    # 조각 쌍: (seed, 앞 context의 번호, 조각 번호)
    @property
    def pairs(self) -> list[tuple[int, int, int]]:
        return [(seed, c, p) for seed in self.seeds for c in range(4) for p in range(1, 6)]

    def pieces(self, pair) -> tuple[str, str]:
        seed, c, p = pair
        world = ids.world_id("main", seed)
        return tuple(ids.piece_id(ids.context_id(world, n), p) for n in (c, c + 4))

    def questions(self, piece: str, kind: str = "diff") -> list[str]:
        """그 조각의 질문 20개. 사람, 관계 순이다."""
        context, p = ids.parse_piece_id(piece)
        people = range(5 * (p - 1), 5 * p)
        return [ids.question_id(ids.fact_id(context, e, r), kind) for e in people for r in FACTS]

    def set(self, pair, condition: str, count: int, miss: str = "other") -> None:
        """쌍의 40문항(두 조각을 번갈아) 가운데 앞의 `count`개를 맞힌다."""
        a, b = self.pieces(pair)
        mixed = [q for two in zip(self.questions(a), self.questions(b)) for q in two]
        for n, question in enumerate(mixed):
            self.labels[question, condition] = "correct" if n < count else miss

    def set_all(self, condition: str, count: int, miss: str = "other") -> None:
        for pair in self.pairs:
            self.set(pair, condition, count, miss)

    def branch(self, seed: int, context: str, reading: str) -> str:
        init_seed = self.seeds[seed]
        return ids.branch_id(
            context, self.base, ids.SITE_DOWN_ALL_R8, write_hash(), self.k, init_seed, reading
        )

    def branch_of(self, piece: str) -> str:
        context, p = ids.parse_piece_id(piece)
        seed = ids.parse_world_id(ids.parse_context_id(context)[0]).seed
        return self.branch(seed, context, f"solo-p{p}")

    def _row(self, world: World, seed, question, reading, condition, label) -> dict | None:
        if (question, reading, condition) in self.missing:
            return None
        branch = None
        if condition in ("write", "wrong"):
            context, p = ids.parse_piece_id(world.questions[question]["pieces"][reading][0])
            if condition == "wrong":
                name, c = ids.parse_context_id(context)
                context = ids.context_id(name, (c + 4) % 8)
            if reading == "solo":
                piece = ids.piece_id(context, p)
                branch = self.branch(seed, context, f"solo-p{p}")
                if piece in self.unwritten:
                    return None
                if piece in self.diverged:
                    return skipped(question, reading, condition, branch)
            else:
                branch = self.branch(seed, context, reading)
                if self.chain_diverged.get(context, 9) <= int(reading[1]):
                    return skipped(question, reading, condition, branch)
        finite = (question, reading, condition) not in self.nonfinite
        output = output_of(world, question, label)
        return answer(question, reading, condition, branch, output, finite)

    def _aux(self):
        """보조 생성의 (질문, 판독, 조건): README.md 6.1절에서 실제로 도는 것."""
        for seed, world in self.worlds.items():
            for question, row in world.questions.items():
                kind = question.rpartition("/")[2]
                for reading in row["pieces"]:
                    if (kind, reading) == ("diff", "solo"):
                        continue
                    conditions = ["ctx", "write"]
                    if (kind, reading) in (("same", "solo"), ("hop2", "v5")):
                        conditions.append("base")
                    if kind in ("diff", "hop2"):
                        conditions.append("wrong")
                    for condition in conditions:
                        yield seed, question, reading, condition

    def world_input(self, seed: int) -> WorldInput:
        world = self.worlds[seed]
        found = [
            self._row(world, seed, question, "solo", condition, label)
            for (question, condition), label in self.labels.items()
            if question in world.questions
        ]
        if self.aux:
            found += [
                self._row(
                    world, seed, question, reading, condition,
                    self.other_labels.get((question, reading, condition), "correct"),
                )
                for at, question, reading, condition in self._aux()
                if at == seed
            ]  # fmt: skip
        found = [row for row in found if row is not None]
        metas, texts = {}, []
        for context, pieces in world.plan["context_pieces"].items():
            for piece in pieces[:5]:
                if piece not in self.unwritten:
                    branch = self.branch_of(piece)
                    metas[branch] = {"branch_id": branch, "diverged": piece in self.diverged}
            if self.aux:
                last = self.chain_diverged.get(context, 6)
                for n in range(1, last + 1):
                    branch = self.branch(seed, context, f"v{n}")
                    diverged = self.chain_diverged.get(context) == n
                    metas[branch] = {"branch_id": branch, "diverged": diverged}
        for piece in world.plan["general_text_pieces"]:
            ratio = self.ratios.get(piece, 1.0)
            if ratio is None or piece in self.unwritten or piece in self.diverged:
                continue
            total = total_for(ratio) if math.isfinite(ratio) else math.inf
            texts += text_rows(self.branch_of(piece), total)
        return WorldInput(
            world=world,
            init_seed=self.seeds[seed],
            write_hash=write_hash(),
            control=[row for row in found if row["branch_id"] is None],
            answers=[row for row in found if row["branch_id"] is not None],
            metas=metas,
            general_text=texts,
        )

    @property
    def planned(self) -> list[str]:
        return [p for w in self.worlds.values() for p in w.plan["general_text_pieces"]]

    def build(self) -> CellInput:
        return CellInput(
            Cell(self.base, self.k),
            [self.world_input(seed) for seed in self.seeds],
            None if self.empty is None else text_rows(None, self.empty),
            tuple(self.problems),
        )


def value_or_error(call, *arguments, **named):
    """부른 값. 셈하다 넘치면 그 예외의 이름이다(시험이 단언에서 실패하게 한다)."""
    try:
        return call(*arguments, **named)
    except ArithmeticError as error:
        return type(error).__name__


def judge(sheet: Sheet) -> dict:
    return judge_cell(observe(sheet.build()))


def flags(result: dict) -> list[str]:
    return [f["name"] if f["of"] is None else f"{f['name']}({f['of']})" for f in result["flags"]]


# --- 이 도우미 자신의 시험 ---------------------------------------------------------------


def test_the_synthetic_world_has_the_shape_of_a_real_world():
    from tests.p1.test_world_common import world as real

    records, model = make_records(2000), real("toy1-main-2000")
    for kind, name in (("question", "questions.jsonl"), ("oracle", "oracle.jsonl")):
        formats.check_rows(kind, records[name])
        assert len(records[name]) == len(model[name]) == 1960
    mine, theirs = World(records), World(model)
    assert {key: len(asked) for key, asked in mine.asked.items()} == {
        key: len(asked) for key, asked in theirs.asked.items()
    }
    for key in ("wrong_context", "general_text_pieces", "context_pieces"):
        assert records["plan.json"][key] == model["plan.json"][key]


def test_the_synthetic_rows_are_rows_of_the_real_format():
    sheet = Sheet(aux=True)
    a, _ = sheet.pieces((2000, 0, 1))
    sheet.diverged.add(a)
    sheet.chain_diverged[ids.parse_piece_id(a)[0]] = 3
    data = sheet.build()
    for source in data.worlds:
        formats.check_rows("answer", [*source.control, *source.answers])
        formats.check_rows("general_text", source.general_text)
    assert len(data.worlds[1].control) == 800 * 3 + 800 + 80 + 800 + 400 + 160
    assert len(data.worlds[1].answers) == 800 * 3 + 80 * 2 + 1000 * 2 + 160

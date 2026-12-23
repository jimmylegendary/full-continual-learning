"""뽑은 것(`draw`)을 조각, 질문, 정답, 세계 기록으로 옮긴다.

`draw_world`가 seed만으로 세계를 뽑고 `world_records`가 그것을 글로 옮긴다. 그 사전의 key는
파일 이름(`pieces.jsonl`, `questions.jsonl`, `oracle.jsonl`, `world.json`, `plan.json`)이고 앞의
셋은 행의 목록이다.

문서가 비워 둔 것과 여기서 정한 것:

- 2-hop의 근거 문장은 직업 문장과 규칙 문장이다. 그 직업의 규칙 문장이 context에 둘이면
  사람이 든 조각의 것을 쓰고, 거기 없으면 번호가 앞인 조각의 것을 쓴다.
- 정정 질문의 근거 문장은 원래 문장과 정정 문장이고, 보존 질문의 근거 문장은 묻는 사실의
  문장 하나다.
- 묶음 id는 다른 표면 질문에만 적는다. 다른 종류는 null이다.
- `label_overlap`에는 값이 같은 표지를 모두 적는다. 2-hop 질문 하나를 두 판독에서 물으므로
  `piece-rule`이 든 겹침을 조각 직후에서만 세는 것은 읽는 쪽이 한다.
- `world.json`에는 9.4절의 항목 말고 사람마다의 이름과 조각 번호, 이름의 token, 이름 후보를
  거른 수, numpy 판본, tokenizer의 sha256이 있다. 점검이 쓴다.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import numpy

from experiments.p1.spk1.common import ids
from experiments.p1.spk1.common.rows import KIND_READINGS, RELATION_VOCAB
from experiments.p1.spk1.toy_world import bank, names
from experiments.p1.spk1.toy_world.draw import (
    PEOPLE,
    PIECES,
    Design,
    Harness,
    Names,
    Order,
    draw_design,
    draw_harness,
    draw_names,
    draw_order,
    generator,
)

CORRECTION = ids.CORRECTION_NUMBER


@dataclass(frozen=True)
class Parts:
    """뽑은 것 전부."""

    design: Design
    names: Names
    order: Order
    harness: Harness
    name_candidates: dict[str, int]  # 이름 후보를 거른 수


OVERLAP_LABELS = ("rival", "stale", "old_rival", "lure-condition", "piece-rule")


def token_count(encoder, text: str) -> int:
    return len(encoder.encode(text, add_special_tokens=False).ids)


def overlap(values: Mapping[str, str | None]) -> list[str]:
    """값이 서로 같은 표지의 이름(우선순위 순서). 겹침이 없으면 빈 목록."""
    present = [label for label in OVERLAP_LABELS if values.get(label) is not None]
    return [
        label
        for label in present
        if any(values[label] == values[other] for other in present if other != label)
    ]


class _Writer:
    """세계 하나의 글. 문장마다 본문을 한 번만 만든다."""

    def __init__(self, world_id: str, design: Design, given: Names, order: Order) -> None:
        self.world_id = world_id
        self.split = ids.parse_world_id(world_id).split
        self.shape = bank.SHAPES[self.split]
        self.design, self.names, self.order = design, given, order
        self.contexts = [ids.context_id(world_id, c) for c in range(self.shape.contexts)]

    # --- 문장 ---

    def table(self, context: int, *, other: bool = False) -> dict[str, str]:
        condition = self.shape.conditions[context]
        if other:
            condition = {"A": "B", "B": "A"}[condition]
        return self.design.tables[condition]

    def fact_sentence(self, context: int, person: int, relation: str) -> str:
        number = self.order.fact_templates[relation][context][person]
        return bank.fill(
            bank.PIECE_BANK[self.split][relation][number - 1],
            E=self.names.people[context][person],
            **{bank.VALUE_SLOT[relation]: self.design.facts[context][person][relation]},
        )

    def rule_sentence(self, context: int, piece: int, slot: int) -> str:
        job = self.design.rules[context][piece - 1][slot]
        number = self.order.rule_templates[context][piece - 1][slot]
        return bank.fill(
            bank.PIECE_BANK[self.split][bank.RULE][number - 1],
            P=self.names.places[context],
            J=job,
            O=self.table(context)[job],
        )

    def correction_sentence(self, context: int, index: int) -> str:
        fixed = self.design.corrections[context][index]
        return bank.fill(
            bank.CORRECTION_BANK[self.split][fixed.relation],
            E=self.names.people[context][fixed.person],
            **{bank.VALUE_SLOT[fixed.relation]: fixed.new},
        )

    # --- 조각 ---

    def piece_texts(self, context: int) -> dict[int, str]:
        texts = {}
        for piece in range(1, PIECES + 1):
            sentences = [
                self.fact_sentence(context, person, relation)
                for person in self.design.members(context, piece)
                for relation in ids.RELATIONS
            ]
            sentences += [
                self.rule_sentence(context, piece, slot) for slot in range(bank.RULES_PER_PIECE)
            ]
            texts[piece] = self._joined(
                context, piece, sentences, self.order.pieces[context][piece - 1]
            )
        sentences = [
            self.correction_sentence(context, i)
            for i in range(len(self.design.corrections[context]))
        ]
        texts[CORRECTION] = self._joined(
            context, CORRECTION, sentences, self.order.corrections[context]
        )
        return texts

    def _joined(self, context: int, number: int, sentences: list[str], order: list[int]) -> str:
        header = bank.fill(bank.HEADER, d=str(number), P=self.names.places[context])
        return " ".join([header, *(sentences[i] for i in order)])

    def pieces(self, encoders: Mapping) -> list[dict]:
        return [
            {
                "piece_id": ids.piece_id(context_id, number),
                "context_id": context_id,
                "number": number,
                "kind": "correction" if number == CORRECTION else "original",
                "text": text,
                "token_counts": {key: token_count(e, text) for key, e in encoders.items()},
            }
            for context, context_id in enumerate(self.contexts)
            for number, text in self.piece_texts(context).items()
        ]


class _Asker:
    """질문과 정답. 두 목록의 순서는 같다(종류, context, 사람 번호, 관계)."""

    def __init__(self, writer: _Writer, harness: Harness) -> None:
        self.writer, self.harness = writer, harness
        self.design, self.split = writer.design, writer.split
        self.questions: list[dict] = []
        self.oracle: list[dict] = []
        contexts = range(writer.shape.contexts)
        everyone = [(c, e) for c in contexts for e in range(PEOPLE)]
        for context, person in everyone:
            for relation in ids.RELATIONS:
                self._fact(context, person, relation, "diff")
        for context, person in everyone:
            for relation in ids.RELATIONS:
                self._fact(context, person, relation, "same")
        for context, person in everyone:
            self._hop2(context, person)
        for kind in ("revise", "keep"):
            for context in contexts:
                found = enumerate(self.design.corrections[context])
                for index, fixed in sorted(found, key=lambda item: item[1].person):
                    self._corrected(context, index, fixed, kind)

    def _add(self, context: int, piece: int, subject: str, kind: str, text: str, **oracle) -> None:
        question = ids.question_id(subject, kind)
        ids_of = [ids.piece_id(self.writer.contexts[context], n) for n in range(1, CORRECTION + 1)]
        readings = {"solo": [ids_of[piece - 1]], "v5": ids_of[:PIECES], "v6": ids_of}
        # 조각 직후의 2-hop은 그 조각의 규칙 문장이 직업을 다루는 사람에게만 묻는다.
        no_solo = kind == "hop2" and oracle["piece-rule"] is None
        asked = [r for r in KIND_READINGS[kind] if not (no_solo and r == "solo")]
        self.questions.append(
            {"question_id": question, "text": text, "pieces": {r: readings[r] for r in asked}}
        )
        row = {label: None for label in OVERLAP_LABELS}
        row.update(question_id=question, bundle_id=None, template=None)
        row.update(oracle, diag_same_surface=kind == "same")
        row["label_overlap"] = overlap(row)
        self.oracle.append(row)

    def _question(self, context: int, person: int, relation: str) -> tuple[int, str]:
        piece = self.design.pieces[context][person]
        number = self.harness.diff_templates[relation][context][piece - 1]
        name = self.writer.names.people[context][person]
        return number, bank.fill(bank.QUESTION_BANK[self.split][relation][number - 1], E=name)

    def _fact(self, context: int, person: int, relation: str, kind: str) -> None:
        facts = self.design.facts[context][person]
        piece = self.design.pieces[context][person]
        sentence = self.writer.fact_sentence(context, person, relation)
        extra = {}
        if kind == "diff":
            number, text = self._question(context, person, relation)
            piece_id = ids.piece_id(self.writer.contexts[context], piece)
            extra = {"template": number, "bundle_id": ids.bundle_id(piece_id, relation)}
        else:
            text = bank.SAME_SURFACE_PREFIX + sentence.removesuffix(f" {facts[relation]}.")
        self._add(
            context,
            piece,
            ids.fact_id(self.writer.contexts[context], person, relation),
            kind,
            text,
            answer=facts[relation],
            vocab=RELATION_VOCAB[relation],
            rival=facts[bank.PAIRED[relation]],
            evidence=[sentence],
            **extra,
        )

    def _hop2(self, context: int, person: int) -> None:
        facts = self.design.facts[context][person]
        piece = self.design.pieces[context][person]
        rules = self.design.rules[context]
        job = facts["work"]
        table = self.writer.table(context)
        number = self.harness.hop2_templates[context][person]
        # 규칙 문장이 있는 자리. 사람이 든 조각이 먼저다.
        spots = [(p + 1, jobs.index(job)) for p, jobs in enumerate(rules) if job in jobs]
        where = min(spots, key=lambda spot: (spot[0] != piece, spot[0]))
        solo = where[0] == piece
        self._add(
            context,
            piece,
            ids.person_id(self.writer.contexts[context], person),
            "hop2",
            bank.fill(
                bank.QUESTION_BANK[self.split][bank.HOP2][number - 1],
                E=self.writer.names.people[context][person],
                P=self.writer.names.places[context],
            ),
            answer=table[job],
            vocab="OUTCOME",
            template=number,
            rival=table[facts["house"]],
            evidence=[
                self.writer.fact_sentence(context, person, "work"),
                self.writer.rule_sentence(context, *where),
            ],
            **{
                "lure-condition": self.writer.table(context, other=True)[job],
                "piece-rule": table[rules[piece - 1][1 - where[1]]] if solo else None,
            },
        )

    def _corrected(self, context: int, index: int, fixed, kind: str) -> None:
        facts = self.design.facts[context][fixed.person]
        paired = bank.PAIRED[fixed.relation]
        relation = fixed.relation if kind == "revise" else paired
        number, text = self._question(context, fixed.person, relation)
        sentence = self.writer.fact_sentence(context, fixed.person, relation)
        if kind == "revise":
            oracle = {
                "answer": fixed.new,
                "stale": fixed.old,
                "rival": facts[paired],
                "evidence": [sentence, self.writer.correction_sentence(context, index)],
            }
        else:
            oracle = {
                "answer": facts[paired],
                "rival": fixed.new,
                "old_rival": fixed.old,
                "evidence": [sentence],
            }
        self._add(
            context,
            fixed.piece,
            ids.fact_id(self.writer.contexts[context], fixed.person, relation),
            kind,
            text,
            vocab=RELATION_VOCAB[relation],
            template=number,
            **oracle,
        )


def _write_orders(contexts: list[str]) -> dict[str, list[str]]:
    """9.1절의 두 순서."""
    numbers = range(1, PIECES + 1)
    return {
        "block": [ids.piece_id(c, n) for c in contexts for n in numbers],
        "interleave": [ids.piece_id(c, n) for n in numbers for c in contexts],
    }


def _wrong_context(shape: bank.Shape, contexts: list[str]) -> dict[str, str]:
    wrong = {}
    for a, b in shape.different_rules:
        wrong[contexts[a]], wrong[contexts[b]] = contexts[b], contexts[a]
    return wrong


def world_records(
    world_id: str, parts: Parts, encoders: Mapping, tokenizers: Mapping[str, str]
) -> dict:
    """`tokenizers`는 짧은 이름마다의 tokenizer.json sha256이다."""
    world = ids.parse_world_id(world_id)
    design, given = parts.design, parts.names
    writer = _Writer(world_id, design, given, parts.order)
    asker = _Asker(writer, parts.harness)
    contexts, shape = writer.contexts, writer.shape
    seeds = bank.seeds(world.split, world.seed)
    write_orders = _write_orders(contexts)
    everyone = given.places + [name for people in given.people for name in people]

    def pairs(found) -> list[list[str]]:
        return [[contexts[a], contexts[b]] for a, b in found]

    def person(seat) -> str:
        return ids.person_id(contexts[seat[0]], seat[1])

    return {
        "pieces.jsonl": writer.pieces(encoders),
        "questions.jsonl": [asker.questions[i] for i in parts.harness.questions],
        "oracle.jsonl": asker.oracle,
        "plan.json": {
            "world_id": world_id,
            "seeds": seeds,
            "context_pieces": {
                c: [ids.piece_id(c, n) for n in range(1, CORRECTION + 1)] for c in contexts
            },
            "wrong_context": _wrong_context(shape, contexts),
            "general_text_pieces": [ids.piece_id(contexts[c], n) for c, n in shape.general_text],
            "write_orders": write_orders,
        },
        "world.json": {
            "world_id": world_id,
            "seeds": seeds,
            "name_bucket": world.seed - bank.MAIN_FIRST_SEED if world.split == "main" else None,
            "rule_tables": design.tables,
            "contexts": {
                context_id: {
                    "condition": shape.conditions[c],
                    "place": given.places[c],
                    "people": given.people[c],
                    "pieces": design.pieces[c],
                }
                for c, context_id in enumerate(contexts)
            },
            "neighbours": {
                "different_rules": pairs(shape.different_rules),
                "same_rules": pairs(shape.same_rules),
            },
            "similar_names": [[person(one), person(other)] for one, other in design.similar],
            "write_orders": write_orders,
            "corrections": [
                {
                    "fact_id": ids.fact_id(contexts[c], fixed.person, fixed.relation),
                    "piece_id": ids.piece_id(contexts[c], fixed.piece),
                    "old": fixed.old,
                    "new": fixed.new,
                }
                for c in range(shape.contexts)
                for fixed in design.corrections[c]
            ],
            "correction_counts": {
                context_id: bank.correction_counts(c) for c, context_id in enumerate(contexts)
            },
            "name_lists": names.lists()[1],
            "name_candidates": parts.name_candidates,
            "name_tokens": {
                key: {name: names.tokens(encoder, name) for name in everyone}
                for key, encoder in encoders.items()
            },
            "tokenizers": dict(tokenizers),
            "numpy": numpy.__version__,
        },
    }


def question_total(shape: bank.Shape) -> int:
    people = shape.contexts * PEOPLE
    corrections = shape.contexts * PIECES * bank.CORRECTIONS_PER_PIECE
    return people * (2 * len(ids.RELATIONS) + 1) + 2 * corrections


def draw_world(world_id: str, encoders: Mapping) -> Parts:
    """seed만으로 세계 하나를 뽑는다. 다른 세계의 파일을 읽지 않는다."""
    world = ids.parse_world_id(world_id)
    shape, seeds = bank.SHAPES[world.split], bank.seeds(world.split, world.seed)
    rng = generator(seeds["world_seed"])
    design = draw_design(rng, shape)
    order = draw_order(generator(seeds["order_seed"]), world.split, shape.contexts)
    harness = draw_harness(
        generator(seeds["harness_seed"]), world.split, shape.contexts, question_total(shape)
    )
    candidates, counts = names.candidates(world.split, world.seed, encoders)
    given = draw_names(rng, world.split, shape.contexts, design.similar, candidates)
    return Parts(design, given, order, harness, counts)


def build_world(world_id: str, encoders: Mapping, tokenizers: Mapping[str, str]) -> dict:
    return world_records(world_id, draw_world(world_id, encoders), encoders, tokenizers)

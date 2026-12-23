"""세계의 점검(toy_world_spec.md 7절). 저장한 파일의 내용만 읽고 모델과 생성기를 쓰지 않는다.

`run(records, digests, rebuilt)`가 `checks.json`의 내용을 준다. 점검마다 `passed`가 참, 거짓,
null(값만 적고 조건을 걸지 않음)이다. 하나라도 거짓이면 세계의 `passed`가 거짓이다. 조각이 320
token을 넘거나 `passed`가 거짓이면 `runnable`이 거짓이다(실행 불가). `between(...)`은 두 세계
사이의 겹침이고 그 결과는 세계 폴더에 적지 않는다.

비율은 유리수로 셈하고 유리수로 견준다. `exact`가 그 값이고 `value`는 읽기 위한 소수다.

문서가 비워 둔 것과 여기서 정한 것:

- CK-1, CK-2의 다른 표면 질문은 조각 직후(조각 하나)와 누적(다섯 조각) 두 판독에서 모두 본다.
- CK-1b의 「규칙 문장들의 결과 가운데 하나를 고르게」는 문장을 고르게 뽑는 것이다. 두 문장이 같은
  결과를 말하면 그 결과가 두 번 뽑힌다.
- CK-4의 조건은 관계마다의 다른 표면 질문과 2-hop 전체에 건다. 정정과 보존은 관계마다 20개뿐이라
  가장 흔한 값의 비율이 커서 값만 적는다(`recorded_only`).
- CK-5와 CK-10은 틀의 표(bank)와, 그 세계의 글에서 이름과 값을 자리로 바꾼 것을 함께 본다.
- CK-6은 조각의 글을 틀로 되읽어 정답과 그 밖의 표지 값, 겹침, 근거 문장을 다시 계산해 정답
  파일과 견준다. 다른 조건의 규칙표는 규칙이 다른 이웃 context의 글에서 얻는다.
- CK-8에서 세계 하나로 정해지는 것은 이름이 그 분할의 두음과 그 세계의 묶음에 드는가다.
- CK-9는 다시 만든 다섯 파일의 sha256(`rebuilt`)을 지금 파일의 것과 견준다.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from fractions import Fraction
from statistics import median

from experiments.p1.spk1.common import ids
from experiments.p1.spk1.common.rows import KIND_READINGS, RELATION_VOCAB, VALUES, VOCABS
from experiments.p1.spk1.toy_world import bank, names

HALF = Fraction(1, 2)
MAX_PLACE_GUESS = Fraction(1, 5)  # CK-1b, 누적
MAX_COMMON_VALUE = Fraction(1, 4)  # CK-3
MAX_QUESTION_ONLY = Fraction(1, 5)  # CK-4
MAX_FEATURE = Fraction(3, 10)  # CK-12
SHOWN = 5  # 어긋난 예를 적는 수

PIECES = ids.ORIGINAL_PIECES
CORRECTION = ids.CORRECTION_NUMBER
PEOPLE = ids.PEOPLE_PER_CONTEXT
LABELS = ("rival", "stale", "old_rival", "lure-condition", "piece-rule")
SLOT_VOCAB = {"J": "JOB", "C": "COLOR", "O": "OUTCOME"}
_SLOT = re.compile(r"\{([A-Zd])\}")


def ratio(value: Fraction) -> dict:
    return {"exact": f"{value.numerator}/{value.denominator}", "value": float(value)}


def mean(values: Iterable[Fraction]) -> Fraction:
    values = list(values)
    return sum(values, Fraction(0)) / len(values) if values else Fraction(0)


def words(text: str) -> list[str]:
    return re.findall(r"[A-Za-z]+", text)


# --- 틀로 되읽기 ----------------------------------------------------------------


def _reader(template: str) -> re.Pattern:
    pattern = ""
    for index, part in enumerate(_SLOT.split(template)):
        if index % 2 == 0:
            pattern += re.escape(part)
        elif part == "d":
            pattern += r"(?P<d>[0-9]+)"
        elif part in SLOT_VOCAB:
            pattern += "(?P<%s>%s)" % (part, "|".join(VOCABS[SLOT_VOCAB[part]]))
        else:
            pattern += rf"(?P<{part}>[A-Z][a-z]+)"
    return re.compile(pattern)


@dataclass(frozen=True)
class Read:
    """틀 하나에 맞은 문장이나 질문."""

    kind: str  # 관계, `rule`, `hop2`
    template: int  # 1이나 2
    slots: dict[str, str]
    text: str

    @property
    def value(self) -> str | None:
        return self.slots.get("J") or self.slots.get("C")


class Reader:
    def __init__(self, templates: Mapping[str, Iterable[str]]) -> None:
        self.patterns = [
            (kind, number, _reader(template))
            for kind, bank_templates in templates.items()
            for number, template in enumerate(bank_templates, 1)
        ]

    def read(self, text: str) -> Read | None:
        """꼭 한 틀에 맞으면 그 결과."""
        found = [
            Read(kind, number, match.groupdict(), text)
            for kind, number, pattern in self.patterns
            if (match := pattern.fullmatch(text))
        ]
        return found[0] if len(found) == 1 else None


# --- 세계 하나의 글 ----------------------------------------------------------------


@dataclass(frozen=True)
class Fact:
    piece: int
    place: int  # 조각 안에서 몇 번째 문장인가(머리글을 빼고 0부터)
    value: str
    read: Read


class World:
    """파일의 내용과, 조각의 글을 틀로 되읽은 것."""

    def __init__(self, records: Mapping) -> None:
        self.record, self.plan = records["world.json"], records["plan.json"]
        self.id = self.record["world_id"]
        parsed = ids.parse_world_id(self.id)
        self.split, self.seed = parsed.split, parsed.seed
        self.shape = bank.SHAPES[self.split]
        self.contexts = [ids.context_id(self.id, c) for c in range(self.shape.contexts)]
        self.pieces = {row["piece_id"]: row for row in records["pieces.jsonl"]}
        self.questions = {row["question_id"]: row for row in records["questions.jsonl"]}
        self.oracle = {row["question_id"]: row for row in records["oracle.jsonl"]}
        self.asked = {q: ids.parse_question_id(q) for q in self.questions}

        listed = self.record["contexts"]
        self.place = {c: listed[c]["place"] for c in self.contexts}
        self.people = {c: listed[c]["people"] for c in self.contexts}
        self.names = [n for c in self.contexts for n in (self.place[c], *self.people[c])]

        self.sentences: dict[str, list[str]] = {}
        self.words: dict[str, list[list[str]]] = {}
        self.unread: list[str] = []
        self.facts: dict[tuple, list[Fact]] = defaultdict(list)  # (context, 이름, 관계)
        self.changes: dict[tuple, list[Fact]] = defaultdict(list)
        self.rules: dict[str, list[Fact]] = defaultdict(list)  # value는 직업
        originals = Reader(bank.PIECE_BANK[self.split])
        corrections = Reader({r: (t,) for r, t in bank.CORRECTION_BANK[self.split].items()})
        header = _reader(bank.HEADER)
        for piece_id, row in self.pieces.items():
            first, *sentences = re.split(r"(?<=\.) ", row["text"])
            context, number = row["context_id"], row["number"]
            self.sentences[piece_id] = sentences
            self.words[piece_id] = [words(sentence) for sentence in sentences]
            found = header.fullmatch(first)
            if not found or found["d"] != str(number) or found["P"] != self.place.get(context):
                self.unread.append(f"{piece_id}: header")
            reader = corrections if number == CORRECTION else originals
            for place, sentence in enumerate(sentences):
                read = reader.read(sentence)
                if read is None:
                    self.unread.append(f"{piece_id}: sentence {place + 1}")
                    continue
                fact = Fact(number, place, read.value, read)
                if read.kind == bank.RULE:
                    self.rules[context].append(fact)
                else:
                    target = self.changes if number == CORRECTION else self.facts
                    target[(context, read.slots["E"], read.kind)].append(fact)

    def name(self, question: ids.Question) -> str:
        return self.people[question.context][question.person]

    def select(self, kind: str, reading: str | None = None) -> list[str]:
        return [
            q
            for q, asked in self.asked.items()
            if asked.kind == kind and (reading is None or reading in self.questions[q]["pieces"])
        ]

    def near(self, question: str, reading: str, name: str, vocab: str) -> list[list[str]]:
        """그 판독의 글에서 이름이 든 문장마다, 거기 나온 그 어휘의 값(나온 순서)."""
        values = VOCABS[vocab]
        return [
            [word for word in sentence if word in values]
            for piece in self.questions[question]["pieces"][reading]
            for sentence in self.words[piece]
            if name in sentence
        ]

    def table(self, context: str) -> dict[str, set[str]]:
        """그 context의 규칙 문장이 말하는 직업 -> 결과."""
        found = defaultdict(set)
        for rule in self.rules[context]:
            found[rule.value].add(rule.read.slots["O"])
        return found


class Violations:
    def __init__(self, *conditions: str) -> None:
        self.found: dict[str, list[str]] = {name: [] for name in conditions}

    def need(self, condition: str, holds: bool, subject: str) -> None:
        if not holds:
            self.found[condition].append(subject)

    def result(self) -> dict:
        counts = {name: len(found) for name, found in self.found.items()}
        return {
            "passed": not any(counts.values()),
            "violations": counts,
            "examples": {n: found[:SHOWN] for n, found in self.found.items() if found},
        }


# --- CK-1 ~ CK-4: 이름을 읽지 않거나 이름만 읽는 방법 ---------------------------------


def ck1(world: World) -> dict:
    def guess(question: str, reading: str) -> Fraction:
        name = world.name(world.asked[question])
        row = world.oracle[question]
        near = {v for found in world.near(question, reading, name, row["vocab"]) for v in found}
        return Fraction(int(row["answer"] in near), len(near)) if near else Fraction(0)

    scores = {
        (kind, reading): mean(guess(q, reading) for q in world.select(kind, reading))
        for kind in ("diff", "hop2")
        for reading in KIND_READINGS[kind]
    }
    return {
        "passed": all(s == (HALF if kind == "diff" else 0) for (kind, _), s in scores.items()),
        "expected_accuracy": {f"{k}/{r}": ratio(score) for (k, r), score in scores.items()},
    }


def ck1b(world: World) -> dict:
    def guess(question: str, reading: str) -> Fraction:
        place = world.place[world.asked[question].context]
        outcomes = [v for f in world.near(question, reading, place, "OUTCOME") for v in f]
        right = outcomes.count(world.oracle[question]["answer"])
        return Fraction(right, len(outcomes)) if outcomes else Fraction(0)

    solo, v5 = (
        mean(guess(q, reading) for q in world.select("hop2", reading)) for reading in ("solo", "v5")
    )
    return {
        "passed": solo == HALF and v5 <= MAX_PLACE_GUESS,
        "expected_accuracy": {"hop2/solo": ratio(solo), "hop2/v5": ratio(v5)},
    }


def ck2(world: World) -> dict:
    def guess(question: str, reading: str) -> Fraction:
        row = world.oracle[question]
        name = world.name(world.asked[question])
        near = [v for f in world.near(question, reading, name, row["vocab"]) for v in f]
        return Fraction(int(bool(near) and near[-1] == row["answer"]))

    scores = {
        reading: mean(guess(q, reading) for q in world.select("diff", reading))
        for reading in KIND_READINGS["diff"]
    }
    return {
        "passed": all(score == HALF for score in scores.values()),
        "accuracy": {f"diff/{reading}": ratio(score) for reading, score in scores.items()},
    }


def ck3(world: World) -> dict:
    def guess(question: str) -> Fraction:
        row = world.oracle[question]
        (piece,) = world.questions[question]["pieces"]["solo"]
        values = VOCABS[row["vocab"]]
        counts = Counter(w for sentence in world.words[piece] for w in sentence if w in values)
        most = max(counts.values(), default=0)
        common = [value for value, count in counts.items() if count == most]
        return Fraction(int(row["answer"] in common), len(common)) if common else Fraction(0)

    score = mean(guess(q) for q in world.select("diff", "solo"))
    return {"passed": score <= MAX_COMMON_VALUE, "expected_accuracy": {"diff/solo": ratio(score)}}


def ck4(world: World) -> dict:
    groups = defaultdict(Counter)
    for question, asked in world.asked.items():
        if asked.kind != "same":
            name = asked.kind if asked.relation is None else f"{asked.kind}/{asked.relation}"
            groups[name][world.oracle[question]["answer"]] += 1
    shares = {n: Fraction(max(c.values()), sum(c.values())) for n, c in sorted(groups.items())}
    judged = {n: s for n, s in shares.items() if n.startswith("diff/") or n == "hop2"}
    return {
        "passed": all(share <= MAX_QUESTION_ONLY for share in judged.values()),
        "accuracy": {name: ratio(share) for name, share in judged.items()},
        "recorded_only": {n: ratio(s) for n, s in shares.items() if n not in judged},
    }


# --- CK-5, CK-10: 틀 ------------------------------------------------------------------


def four_grams(template: str) -> set[tuple[str, ...]]:
    """5.3절: 소문자로, 문장 부호와 `'s`를 떼어 만든 낱말 4개짜리 연속열."""
    parts = re.findall(r"\{[a-z]\}|'s\b|[a-z0-9]+|[^\sa-z0-9]", template.lower())
    return {tuple(parts[i : i + 4]) for i in range(len(parts) - 3)}


def _shared(ones: Iterable[str], others: Iterable[str]) -> set[tuple[str, ...]]:
    def every(templates):
        return set().union(*map(four_grams, templates))

    return every(ones) & every(others)


def _slotted(world: World, text: str) -> str:
    """이름과 값을 자리로 바꾼 글."""
    places = set(world.place.values())
    people = {name for c in world.contexts for name in world.people[c]}

    def slot(match: re.Match) -> str:
        word = match.group()
        if word in people:
            return "{E}"
        if word in places:
            return "{P}"
        for name, vocab in SLOT_VOCAB.items():
            if word in VOCABS[vocab]:
                return "{%s}" % name
        return word

    return re.sub(r"[A-Za-z]+", slot, text)


def _open_questions(world: World) -> list[str]:
    """같은 표면 질문을 뺀 질문의 본문."""
    return [row["text"] for q, row in world.questions.items() if world.asked[q].kind != "same"]


def _bank_kinds() -> dict[str, dict[str, tuple[str, ...]]]:
    """틀의 종류 -> 분할 -> 틀."""
    kinds: dict[str, dict[str, tuple[str, ...]]] = defaultdict(dict)
    for split in bank.PIECE_BANK:
        for kind, templates in bank.PIECE_BANK[split].items():
            kinds[f"piece/{kind}"][split] = templates
        for kind, template in bank.CORRECTION_BANK[split].items():
            kinds[f"correction/{kind}"][split] = (template,)
        for kind, templates in bank.QUESTION_BANK[split].items():
            kinds[f"question/{kind}"][split] = templates
    return kinds


def ck5(world: World) -> dict:
    kinds = _bank_kinds()
    pieces, questions = set(), set()
    for kind, splits in kinds.items():
        (questions if kind.startswith("question/") else pieces).update(*splits.values())
    pieces.update(_slotted(world, s) for found in world.sentences.values() for s in found)
    questions.update(_slotted(world, text) for text in _open_questions(world))
    crossing = _shared(pieces, questions)
    between = {
        kind: sorted(map(" ".join, shared))
        for kind, splits in kinds.items()
        if (shared := _shared(splits["main"], splits["cal"]))
    }
    return {
        "passed": not crossing and not between,
        "piece_and_question": len(crossing),
        "main_and_cal_same_kind": sum(map(len, between.values())),
        "examples": sorted(map(" ".join, crossing))[:SHOWN] + sorted(between)[:SHOWN],
    }


def ck10(world: World) -> dict:
    templates = [t for s in _bank_kinds().values() for found in s.values() for t in found]
    templates += [bank.HEADER, bank.SAME_SURFACE_PREFIX, bank.INSTRUCTION, bank.NOTES]
    in_bank = [
        word for t in templates for word in words(_SLOT.sub(" ", t).lower()) if word in VALUES
    ]
    given = set(world.names)

    def values_in(sentence: Iterable[str]) -> int:
        return sum(word.lower() in VALUES for word in sentence if word not in given)

    places = set(world.place.values())
    # 규칙 문장에는 직업과 결과, 나머지 문장에는 값 하나, 질문에는 값이 없다.
    in_text = sum(
        abs(values_in(sentence) - (2 if places & set(sentence) else 1))
        for found in world.words.values()
        for sentence in found
    ) + sum(values_in(words(row["text"])) for row in world.questions.values())
    return {
        "passed": not in_bank and not in_text,
        "in_bank": len(in_bank),
        "in_text": in_text,
        "examples": sorted(set(in_bank))[:SHOWN],
    }


# --- CK-6: 정답의 유일성 -----------------------------------------------------------------


def _only(values: Iterable[str]) -> str | None:
    values = set(values)
    return values.pop() if len(values) == 1 else None


def _expected(world: World, question: str) -> dict | None:
    """조각의 글에서 다시 계산한 정답 행. 값이 하나로 정해지지 않으면 None."""
    asked = world.asked[question]
    context, name = asked.context, world.name(asked)

    def fact(relation: str) -> Fact | None:
        found = world.facts.get((context, name, relation), [])
        return found[0] if len(found) == 1 else None

    def change(relation: str) -> Fact | None:
        found = world.changes.get((context, name, relation), [])
        return found[0] if len(found) == 1 else None

    row = {label: None for label in LABELS}
    if asked.kind == "hop2":
        work, house = fact("work"), fact("house")
        if work is None or house is None:
            return None
        table, other = world.table(context), world.table(world.plan["wrong_context"][context])
        rules = [r for r in world.rules[context] if r.value == work.value]
        own = [r for r in world.rules[context] if r.piece == work.piece]
        here = [r for r in own if r.value == work.value]
        rest = [r for r in own if r.value != work.value]
        used = min(rules, key=lambda r: (r.piece != work.piece, r.piece), default=None)
        row.update(
            answer=_only(table[work.value]),
            rival=_only(table[house.value]),
            evidence=[work.read.text, used.read.text] if used else None,
        )
        row["lure-condition"] = _only(other[work.value])
        if here:
            row["piece-rule"] = _only(r.read.slots["O"] for r in rest)
        needed = ["answer", "rival", "lure-condition", "evidence"]
        needed += ["piece-rule"] if here else []
        row["solo_piece"] = work.piece if here else None
        row["vocab"] = "OUTCOME"
    else:
        relation = asked.relation
        stated, pair = fact(relation), fact(bank.PAIRED[relation])
        if stated is None or pair is None:
            return None
        needed = ["answer", "rival"]
        row.update(answer=stated.value, rival=pair.value, evidence=[stated.read.text])
        row["vocab"] = RELATION_VOCAB[relation]
        row["solo_piece"] = stated.piece if asked.kind in ("diff", "same") else None
        if asked.kind == "revise":
            new = change(relation)
            if new is None or change(bank.PAIRED[relation]):
                return None
            row.update(answer=new.value, stale=stated.value)
            row["evidence"] = [stated.read.text, new.read.text]
        elif asked.kind == "keep":
            new = change(bank.PAIRED[relation])
            if new is None or change(relation):
                return None
            row.update(rival=new.value, old_rival=pair.value)
    if any(row[key] is None for key in needed):
        return None
    present = [label for label in LABELS if row[label] is not None]
    row["label_overlap"] = {
        a for a in present if any(row[a] == row[b] for b in present if a != b)
    }
    return row


def ck6(world: World) -> dict:
    found = Violations("text", "answer", "labels", "evidence", "question_text", "readings")
    for subject in world.unread:
        found.need("text", False, subject)
    found.need("answer", world.questions.keys() == world.oracle.keys(), "question ids")
    reader = Reader(bank.QUESTION_BANK[world.split])
    for question, asked in world.asked.items():
        row, text = world.oracle.get(question), world.questions[question]["text"]
        expected = _expected(world, question)
        if row is None or expected is None:
            found.need("answer", False, question)
            continue
        found.need("answer", row["answer"] == expected["answer"], question)
        found.need(
            "labels",
            all(row[label] == expected[label] for label in (*LABELS, "vocab"))
            and set(row["label_overlap"]) == expected["label_overlap"]
            and row["answer"] not in [row[label] for label in LABELS],
            question,
        )
        found.need("evidence", row["evidence"] == expected["evidence"], question)

        # 질문의 글이 그 사람, 그 관계, 그 장소를 묻는가.
        if asked.kind == "same":
            sentence = text.removeprefix(bank.SAME_SURFACE_PREFIX) + f" {row['answer']}."
            holds = text.startswith(bank.SAME_SURFACE_PREFIX) and [sentence] == row["evidence"]
        else:
            read = reader.read(text)
            kind = bank.HOP2 if asked.kind == "hop2" else asked.relation
            holds = (
                read is not None
                and (read.kind, read.template) == (kind, row["template"])
                and read.slots["E"] == world.name(asked)
                and read.slots.get("P", world.place[asked.context]) == world.place[asked.context]
            )
        found.need("question_text", holds, question)

        numbers = range(1, CORRECTION + 1)
        everything = [ids.piece_id(asked.context, n) for n in numbers]
        solo = expected["solo_piece"]
        readings = {"v5": everything[:PIECES], "v6": everything}
        wanted = {r: readings[r] for r in KIND_READINGS[asked.kind] if r != "solo"}
        if solo is not None:
            wanted["solo"] = [everything[solo - 1]]
        found.need("readings", world.questions[question]["pieces"] == wanted, question)
    return {**found.result(), "questions": len(world.questions)}


# --- CK-7: 배치 조건 -----------------------------------------------------------------------


def _check_names(world: World, found: Violations) -> None:
    banned = frozenset().union(*names.lists()[0].values())
    for name in world.names:
        found.need("name_grammar", names.syllables(name, world.split) is not None, name)
        found.need("name_is_no_word", name.lower() not in banned, name)
        found.need("name_is_no_value", name.lower() not in VALUES, name)
        if world.split == "main":
            bucket = world.seed - bank.MAIN_FIRST_SEED
            found.need("name_bucket", names.bucket(name) == bucket, name)
        for key in ids.BASES:
            count = len(world.record["name_tokens"].get(key, {}).get(name, []))
            found.need("name_tokens", count in names.NAME_TOKENS, f"{name} ({key})")
    found.need("name_prefix", len(set(world.names)) == len(world.names), "a name is used twice")
    ordered = sorted(set(world.names))
    for one, other in zip(ordered, ordered[1:]):  # 앞부분이 같은 이름은 정렬하면 바로 뒤에 온다
        found.need("name_prefix", not other.startswith(one), f"{one}, {other}")


def _check_similar(world: World, found: Violations) -> None:
    people = {ids.person_id(c, e): n for c in world.contexts for e, n in enumerate(world.people[c])}
    pairs = world.record["similar_names"]
    wanted = Counter()
    for a, b, count in world.shape.similar_pairs:
        wanted[(world.contexts[a], world.contexts[b])] = count
    got = Counter(tuple(ids.parse_person_id(p)[0] for p in pair) for pair in pairs)
    found.need("similar_places", got == wanted, "the contexts of the pairs")
    everyone = [person for pair in pairs for person in pair]
    found.need("similar_places", len(set(everyone)) == len(everyone), "one person in two pairs")
    declared = set()
    for one, other in pairs:
        a, b = people[one], people[other]
        declared.add(frozenset((a, b)))
        found.need("similar_form", names.similar(a, b, world.split), f"{a}, {b}")
        for relation in ids.RELATIONS:
            values = [
                {f.value for f in world.facts.get((ids.parse_person_id(p)[0], n, relation), [])}
                for p, n in ((one, a), (other, b))
            ]
            found.need("similar_facts", values[0].isdisjoint(values[1]), f"{a}, {b}: {relation}")
    given = set(world.names)
    for name in given:
        if names.syllables(name, world.split) is None:
            continue
        for other in names.similar_names(name, world.split):
            if other in given and name < other:
                pair = frozenset((name, other))
                found.need("similar_only_declared", pair in declared, f"{name}, {other}")


def _check_context(world: World, c: int, found: Violations) -> None:
    context = world.contexts[c]
    place, people = world.place[context], world.people[context]
    listed = world.record["contexts"][context]
    found.need("people", len(people) == PEOPLE and len(listed["pieces"]) == PEOPLE, context)
    found.need("condition", listed["condition"] == world.shape.conditions[c], context)

    values: dict[tuple[int, str], list[str]] = defaultdict(list)  # (조각, 관계)
    for (where, name, relation), facts in world.facts.items():
        if where == context:
            found.need("people", name in people, f"{context}: {name}")
            for fact in facts:
                values[(fact.piece, relation)].append(fact.value)
    for person, (name, piece) in enumerate(zip(people, listed["pieces"])):
        facts = {r: world.facts.get((context, name, r), []) for r in ids.RELATIONS}
        once = all([f.piece for f in found_] == [piece] for found_ in facts.values())
        found.need("people", once, f"{context}/e{person:02d}")
        for relation in ("work", "cloak"):
            pair = {f.value for f in facts[bank.PAIRED[relation]]}
            clash = pair & {f.value for f in facts[relation]}
            found.need("pair_values_differ", not clash, f"{context}/e{person:02d}/{relation}")

    for relation in ids.RELATIONS:
        counts = Counter()
        for piece in range(1, PIECES + 1):
            answers = values[(piece, relation)]
            counts.update(answers)
            distinct = len(answers) == len(set(answers)) == bank.PEOPLE_PER_PIECE
            found.need("piece_values_differ", distinct, f"{context}/p{piece}/{relation}")
        even = all(counts[v] in (3, 4) for v in VOCABS[RELATION_VOCAB[relation]])
        found.need("value_counts", even, f"{context}/{relation}")

    table = world.record["rule_tables"][world.shape.conditions[c]]
    jobs = Counter()
    for piece in range(1, PIECES + 1):
        rules = [rule for rule in world.rules[context] if rule.piece == piece]
        treated = [rule.value for rule in rules]
        jobs.update(treated)
        where = f"{context}/p{piece}"
        two = len(treated) == len(set(treated)) == bank.RULES_PER_PIECE
        found.need("rule_jobs", two, where)
        for rule in rules:
            right = table[rule.value] == rule.read.slots["O"] and rule.read.slots["P"] == place
            found.need("rule_text", right, where)
            holders = values[(piece, "work")].count(rule.value)
            found.need("rule_job_holder", holders == 1, f"{where}: {rule.value}")
    spread = sorted(jobs[job] for job in VOCABS["JOB"])
    found.need("rule_jobs", spread == [1] * 6 + [2] * 2, context)


def _check_corrections(world: World, c: int, found: Violations) -> None:
    context = world.contexts[c]
    counts, pieces, people = Counter(), Counter(), Counter()
    stated = set()
    for (where, name, relation), changes in world.changes.items():
        if where != context:
            continue
        counts[relation] += len(changes)
        people[name] += len(changes)
        old = world.facts.get((context, name, relation), [])
        pair = world.facts.get((context, name, bank.PAIRED[relation]), [])
        for change in changes:
            pieces.update(fact.piece for fact in old)
            known = {fact.value for fact in (*old, *pair)}
            found.need("correction_value", bool(old) and change.value not in known, name)
            if name in world.people[context] and old:
                person = world.people[context].index(name)
                fact_id = ids.fact_id(context, person, relation)
                piece_id = ids.piece_id(context, old[0].piece)
                stated.add((fact_id, piece_id, old[0].value, change.value))
    wanted = bank.correction_counts(c)
    found.need("correction_counts", dict(counts) == wanted, context)
    found.need(
        "correction_counts", world.record["correction_counts"][context] == wanted, f"{context} file"
    )
    two = all(pieces[p] == bank.CORRECTIONS_PER_PIECE for p in range(1, PIECES + 1))
    found.need("correction_pieces", two, context)
    found.need("correction_people", all(n == 1 for n in people.values()), context)
    listed = [
        (x["fact_id"], x["piece_id"], x["old"], x["new"])
        for x in world.record["corrections"]
        if ids.parse_fact_id(x["fact_id"])[0] == context
    ]
    same = len(listed) == len(set(listed)) and set(listed) == stated
    found.need("correction_list", same, context)


def _check_world(world: World, found: Violations) -> None:
    shape, record = world.shape, world.record
    contexts = world.contexts
    tables = record["rule_tables"]
    for name in ("A", "B"):
        one_to_one = set(tables[name]) == set(VOCABS["JOB"]) and set(
            tables[name].values()
        ) == set(VOCABS["OUTCOME"])
        found.need("rule_tables", one_to_one, f"table {name}")
    apart = all(tables["A"].get(job) != tables["B"].get(job) for job in VOCABS["JOB"])
    found.need("rule_tables", apart, "the two tables share a result")

    for relation, templates in bank.PIECE_BANK[world.split].items():
        if len(templates) == 2:
            facts = (
                [f for c in contexts for f in world.rules[c]]
                if relation == bank.RULE
                else [f for key, fs in world.facts.items() if key[2] == relation for f in fs]
            )
            used = Counter(fact.read.template for fact in facts)
            found.need("piece_templates", used[1] == used[2] > 0, relation)

    numbers = [ids.piece_id(c, n) for c in contexts for n in range(1, CORRECTION + 1)]
    found.need("shape", sorted(world.pieces) == sorted(numbers), "pieces")
    people = shape.contexts * PEOPLE
    corrected = shape.contexts * PIECES * bank.CORRECTIONS_PER_PIECE
    totals = {
        ("diff", None): people * len(ids.RELATIONS),
        ("same", None): people * len(ids.RELATIONS),
        ("hop2", None): people,
        ("hop2", "solo"): shape.contexts * PIECES * bank.RULES_PER_PIECE,
        ("revise", None): corrected,
        ("keep", None): corrected,
    }
    for (kind, reading), total in totals.items():
        found.need("shape", len(world.select(kind, reading)) == total, f"{kind} questions")

    seeds = bank.seeds(world.split, world.seed)
    bucket = world.seed - bank.MAIN_FIRST_SEED if world.split == "main" else None
    found.need("record", record["seeds"] == seeds == world.plan["seeds"], "seeds")
    found.need("record", record["name_bucket"] == bucket, "name_bucket")
    found.need("record", list(record["contexts"]) == contexts, "contexts")
    found.need("record", record["name_lists"] == names.lists()[1], "name_lists")
    neighbours = {
        key: [[contexts[a], contexts[b]] for a, b in pairs]
        for key, pairs in (
            ("different_rules", shape.different_rules),
            ("same_rules", shape.same_rules),
        )
    }
    found.need("record", record["neighbours"] == neighbours, "neighbours")
    wrong = {a: b for x, y in neighbours["different_rules"] for a, b in ((x, y), (y, x))}
    found.need("record", world.plan["wrong_context"] == wrong, "wrong_context")
    rounds = range(1, PIECES + 1)
    orders = {
        "block": [ids.piece_id(c, n) for c in contexts for n in rounds],
        "interleave": [ids.piece_id(c, n) for n in rounds for c in contexts],
    }
    found.need("record", record["write_orders"] == orders, "write_orders")
    found.need("record", world.plan["write_orders"] == orders, "write_orders of the plan")
    listed = {c: [ids.piece_id(c, n) for n in range(1, CORRECTION + 1)] for c in contexts}
    found.need("record", world.plan["context_pieces"] == listed, "context_pieces")
    measured = [ids.piece_id(contexts[c], n) for c, n in shape.general_text]
    found.need("record", world.plan["general_text_pieces"] == measured, "general_text_pieces")


def ck7(world: World) -> dict:
    found = Violations(
        *("name_grammar", "name_tokens", "name_is_no_word", "name_is_no_value", "name_prefix"),
        *("name_bucket", "similar_places", "similar_form", "similar_facts"),
        *("similar_only_declared", "people", "condition", "piece_values_differ", "value_counts"),
        *("pair_values_differ", "rule_tables", "rule_jobs", "rule_job_holder", "rule_text"),
        *("piece_templates", "correction_counts", "correction_pieces", "correction_people"),
        *("correction_value", "correction_list", "text", "shape", "record"),
    )
    # 정해진 틀이 아닌 문장이 있으면 배치를 말할 수 없다(종소리의 결과를 직접 말하는 문장도 여기 걸린다).
    for subject in world.unread:
        found.need("text", False, subject)
    _check_names(world, found)
    _check_similar(world, found)
    for c in range(world.shape.contexts):
        _check_context(world, c, found)
        _check_corrections(world, c, found)
    _check_world(world, found)
    return found.result()


# --- CK-8, 9, 11, 12 -----------------------------------------------------------------------


def ck8(world: World) -> dict:
    outside = [n for n in world.names if names.syllables(n, world.split) is None]
    other = None
    if world.split == "main":
        bucket = world.seed - bank.MAIN_FIRST_SEED
        other = sum(names.bucket(name) != bucket for name in world.names)
    return {
        "passed": not outside and not other,
        "names": len(world.names),
        "outside_the_split": len(outside),
        "outside_the_bucket": other,
    }


def ck9(digests: Mapping[str, str], rebuilt: Mapping[str, str]) -> dict:
    names_ = sorted({*digests, *rebuilt})
    different = [name for name in names_ if digests.get(name) != rebuilt.get(name)]
    return {"passed": not different, "different": different, "rebuilt": dict(rebuilt)}


def _bundles(world: World) -> dict[tuple[str, str], list[str]]:
    """(조각, 관계) -> 다른 표면 질문 다섯(사람 번호 순)."""
    found = defaultdict(list)
    for question in world.select("diff", "solo"):
        (piece,) = world.questions[question]["pieces"]["solo"]
        found[(piece, world.asked[question].relation)].append(question)
    return {key: sorted(found[key]) for key in sorted(found)}


def ck11(world: World) -> dict:
    mixed, used = [], {relation: Counter() for relation in ids.RELATIONS}
    reader = Reader(bank.QUESTION_BANK[world.split])
    for (piece, relation), questions in _bundles(world).items():
        texts, numbers = set(), set()
        for question in questions:
            text, name = world.questions[question]["text"], world.name(world.asked[question])
            texts.add(re.sub(rf"\b{re.escape(name)}\b", "{E}", text))
            read = reader.read(text)
            numbers.add(read.template if read else None)
            numbers.add(world.oracle[question]["template"])
        bundle = {world.oracle[q]["bundle_id"] for q in questions}
        alone = len(texts) == len(numbers) == 1 and len(questions) == bank.PEOPLE_PER_PIECE
        if not alone or bundle != {ids.bundle_id(piece, relation)}:
            mixed.append(f"{piece}/{relation}")
        for number in numbers:
            used[relation][str(number)] += 1
    half = world.shape.contexts * PIECES // 2
    even = world.split != "main" or all(dict(c) == {"1": half, "2": half} for c in used.values())
    return {
        "passed": not mixed and even,
        "mixed_bundles": len(mixed),
        "pieces_by_template": {relation: dict(sorted(c.items())) for relation, c in used.items()},
        "examples": mixed[:SHOWN],
    }


def ck12(world: World) -> dict:
    features = ("name_length", "name_order", "sentence_order", "person_number")
    tables = {feature: defaultdict(Counter) for feature in features}
    total = 0
    for (_, relation), questions in _bundles(world).items():
        asked = [world.asked[q] for q in questions]
        given = [world.name(a) for a in asked]
        answers = [world.oracle[q]["answer"] for q in questions]

        def sentence(index: int) -> int:
            facts = world.facts.get((asked[index].context, given[index], relation))
            return facts[0].place if facts else -1

        keys = {
            "name_length": lambda i: (len(given[i]), given[i]),
            "name_order": lambda i: given[i],
            "sentence_order": sentence,
            "person_number": lambda i: asked[i].person,
        }
        for feature, key in keys.items():
            ranked = sorted(range(len(questions)), key=key)
            for rank, index in enumerate(ranked):
                tables[feature][rank][sorted(answers).index(answers[index])] += 1
        total += len(questions)
    scores = {
        feature: Fraction(sum(max(c.values()) for c in table.values()), total or 1)
        for feature, table in tables.items()
    }
    holds = all(score <= MAX_FEATURE for score in scores.values())
    return {
        "passed": holds if world.split == "main" else None,
        "accuracy_of_the_best_rule": {f: ratio(s) for f, s in scores.items()},
        "questions": total,
    }


# --- 함께 적는 것 -----------------------------------------------------------------------------


def piece_tokens(world: World) -> dict:
    """tokenizer마다, 조각의 종류마다 token 수의 최소·중앙·최대와 256을 넘은 조각 수."""
    summary = {}
    for key in sorted({key for row in world.pieces.values() for key in row["token_counts"]}):
        summary[key] = {}
        for kind in ("original", "correction"):
            rows = [row for row in world.pieces.values() if row["kind"] == kind]
            counts = [row["token_counts"][key] for row in rows]
            summary[key][kind] = {
                "pieces": len(counts),
                "min": min(counts),
                "median": median(counts),
                "max": max(counts),
                f"over_{bank.NEAR_PIECE_TOKENS}": sum(n > bank.NEAR_PIECE_TOKENS for n in counts),
                f"over_{bank.MAX_PIECE_TOKENS}": sum(n > bank.MAX_PIECE_TOKENS for n in counts),
            }
    return summary


def label_overlaps(world: World) -> dict:
    """종류와 판독마다 값이 겹친 질문의 수. `piece-rule`이 든 겹침은 조각 직후에서만 센다."""
    summary = {}
    for kind, readings in KIND_READINGS.items():
        summary[kind] = {}
        for reading in readings:
            found = Counter()
            for question in world.select(kind, reading):
                labels = [
                    label
                    for label in LABELS
                    if label in world.oracle[question]["label_overlap"]
                    and (label != "piece-rule" or reading == "solo")
                ]
                if len(labels) > 1:
                    found["+".join(labels)] += 1
            summary[kind][reading] = {"questions": sum(found.values()), "by_labels": dict(found)}
    return summary


def run(records: Mapping, digests: Mapping[str, str], rebuilt: Mapping[str, str]) -> dict:
    world = World(records)
    checks = {
        "CK-1": ck1(world),
        "CK-1b": ck1b(world),
        "CK-2": ck2(world),
        "CK-3": ck3(world),
        "CK-4": ck4(world),
        "CK-5": ck5(world),
        "CK-6": ck6(world),
        "CK-7": ck7(world),
        "CK-8": ck8(world),
        "CK-9": ck9(digests, rebuilt),
        "CK-10": ck10(world),
        "CK-11": ck11(world),
        "CK-12": ck12(world),
    }
    tokens = piece_tokens(world)
    passed = all(check["passed"] is not False for check in checks.values())
    too_long = any(
        kind[f"over_{bank.MAX_PIECE_TOKENS}"]
        for found in tokens.values()
        for kind in found.values()
    )
    return {
        "world_id": world.id,
        "checks": checks,
        "piece_tokens": tokens,
        "label_overlaps": label_overlaps(world),
        "name_candidates": world.record["name_candidates"],
        "passed": passed,
        "runnable": passed and not too_long,
        "not_runnable_because": (["a check failed"] if not passed else [])
        + ([f"a piece is longer than {bank.MAX_PIECE_TOKENS} tokens"] if too_long else []),
    }


def between(one: Mapping, other: Mapping) -> dict:
    """두 세계 사이의 겹침(CK-8). 규칙표의 조건은 판정·보정 세계 사이에만 건다."""
    a, b = World(one), World(other)
    names_ = sorted(set(a.names) & set(b.names))
    tables = [
        [x, y]
        for x, table in sorted(a.record["rule_tables"].items())
        for y, compared in sorted(b.record["rule_tables"].items())
        if table == compared
    ]
    required = all(w.split == "cal" or w.seed in bank.JUDGEMENT_SEEDS for w in (a, b))
    shares = {}
    for key in sorted(set(a.record["name_tokens"]) & set(b.record["name_tokens"])):
        mine, theirs = (
            [tokens[0] for tokens in w.record["name_tokens"][key].values()] for w in (a, b)
        )
        shares[key] = ratio(Fraction(sum(t in set(theirs) for t in mine), len(mine)))
    return {
        "world_id": a.id,
        "against": b.id,
        "shared_names": len(names_),
        "shared_rule_tables": tables,
        "rule_tables_must_differ": required,
        "names_with_a_shared_first_token": shares,  # 기록만 한다(3절 2번)
        "examples": names_[:SHOWN],
        "passed": not names_ and not (required and tables),
    }

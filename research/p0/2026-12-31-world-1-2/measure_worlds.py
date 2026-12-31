"""세계 폴더의 JSON을 바로 읽어, 정보를 읽지 않고 맞히는 알려진 길의 크기를 잰다.

    python measure_worlds.py --worlds <폴더> [--seeds <첫 seed>:<개수>] --out <새 json 파일>

표준 라이브러리만 쓴다. 저장소의 감사와 같은 코드로 재면 같은 잘못을 나눠 가지므로, 규칙의 글(사전
점검의 README와 docs/18 §3.6)에서 따로 짰다. 판정은 하지 않고 수만 낸다. 몫과 차, 점수의 합은
기약분수의 글이다(정수면 정수의 글).

`--worlds` 아래에서 world_manifest.json이 있는 폴더를 모두 쓴다. 분할은 합치지 않는다. 한 분할에
생성기 판이 둘이거나, 같은 분할과 seed가 두 번 있거나, `--seeds`의 seed가 하나라도 없으면 거부한다.

**출력** `splits.<분할>`마다

- `split`, `generator_version`, `world_count`, `worlds`(폴더 이름), `seeds`
- `cells.<칸>`: 그 칸에서 유효한 문항만 센다
  - `question_gold`: transfer 문항 수(`items`)와 정답이 질문에 낱말로 나오는 수(`told`)
  - `hold.<규칙>`: 되묻기(`ask_back`)와 답 가능한 문항(`answerable`)마다 문항 수와 보류한 수, 몫의 차
  - `forms.<꼴>`: 문항 수, 되묻기 수, 그 몫. superior와 queue는 slot이 같아 한 묶음이다
  - `cue`: transfer의 함께 나온 값. 문항 수와 점수의 합(`points`)
- `ask_back`: band와 꼴마다의 되묻기 수. `by_world`에는 세계마다의 (band, 꼴, 하위유형)이 있다
- `recall`: 하위유형의 수. `gold_positions`: 과제 종류마다 정답이 값 선택지의 몇째인가
- `first_color`: 답 가능한 전제 문항에서 「윗사람의 집에서 가장 먼저 나온 색」이 정답인 수
- `templates`: 꼴과 질문 틀(slot의 값을 빈칸으로 바꾼 글)마다 문항 수, 되묻기 수, 정답의 자리
- `beside`: 값 영역마다, 질문의 개체와 한 조각에 나온 값 선택지가 0~4개인 문항 수

종료 코드: 0 성공, 2 거부.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

SCHEMA = "fcl.world-measures/v0"
RENDERINGS = ("obs", "doc")
TIERS = ("in", "near", "over2")
HOLD_RULES = ("queue-words", "new-name", "apart", "known-person-role")
ANY = "any"

# 결과 낱말의 과거형과 원형. 둘은 같은 값이다(docs/18 §3.5의 어휘)
OUTCOME_FORMS = {
    "glowed": "glow", "shrank": "shrink", "froze": "freeze", "split": "split",
    "rang": "ring", "sank": "sink", "bloomed": "bloom", "drifted": "drift",
    "dimmed": "dim", "rusted": "rust", "hummed": "hum", "cracked": "crack",
}  # fmt: skip

# (family, 묻는 값, slot의 이름들) → 꼴의 이름
FORMS = {
    ("F1", "outcome", "person place thing verb"): "happened",
    ("F1", "outcome", "person place role thing verb"): "happened-role",
    ("F1", "outcome", "person thing verb"): "happened-no-place",
    ("F1", "outcome", "place role thing verb"): "rule",
    ("F1", "role", "person place"): "role",
    ("F2", "person", "person"): "superior",
    ("F2", "color", "person"): "badge",
    ("F2", "color", "person superior"): "premise",
    ("F3", "person", "person"): "queue",
}
SAME_SLOTS = {"superior": "superior+queue", "queue": "superior+queue"}
BUNDLES = (
    "happened", "happened-role", "happened-no-place", "rule", "role", "superior+queue", "badge",
    "premise",
)  # fmt: skip
PREMISES = ("t-premise", "t-override")
PREMISE_COLORS = ("superior_color", "own_color")  # 앞 판의 전제에만 있는 slot

_QUEUE = re.compile(r"\b(?:ahead|front|behind|queue|queued|in line)\b", re.IGNORECASE)
_WORD = re.compile(r"[A-Za-z]+")
_PLACE = re.compile(r"([A-Za-z]+)\s+(?:hall|house)\b")
_SENTENCE = re.compile(r"(?<=[.?!])\s+")
# 원자 문장의 slot 가운데 사람, 장소, 사물의 이름이 들어가는 것
_NAME_SLOTS = ("person", "superior", "old_superior", "new_superior", "place", "thing")
# 색을 처음 말할 수 있는 문장 종류 → 그 slot
_COLOR_SLOTS = {"HEAD": "color", "OWN": "color", "DERIVED": "color", "EDGE": "own_color"}


class Refusal(Exception):
    """잴 수 없는 입력. 무엇이 어긋났는지 말한다."""


# --- 읽기 ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Piece:
    words: frozenset[str]  # 글자 그대로의 낱말
    lowered: frozenset[str]
    places: frozenset[str]  # 바로 뒤에 hall이나 house가 온 낱말


@dataclass(frozen=True)
class Cell:
    """한 칸까지의 조각들."""

    pieces: tuple[Piece, ...]
    words: frozenset[str]
    places: frozenset[str]

    @classmethod
    def of(cls, pieces: Sequence[Piece]) -> Cell:
        words = frozenset().union(*(piece.words for piece in pieces))
        places = frozenset().union(*(piece.places for piece in pieces))
        return cls(tuple(pieces), words, places)


@dataclass(frozen=True)
class Item:
    record: Mapping
    slots: Mapping[str, str]
    form: str

    @property
    def values(self) -> list[str]:
        """값 선택지 넷(보류는 뺀다)."""
        return self.record["options"][:-1]

    @property
    def ask_back(self) -> bool:
        return not self.record["answerable"]

    @property
    def question(self) -> str:
        return self.record["question"]


@dataclass(frozen=True)
class World:
    name: str
    split: str
    seed: int
    version: str
    cells: Mapping[str, Cell]
    items: tuple[Item, ...]
    names: frozenset[str]  # 투입의 사람, 장소, 사물(소문자)
    option_words: frozenset[str]  # 모든 문항의 선택지에 나오는 소문자 낱말
    statements: Mapping[str, Mapping]
    order: Mapping[str, tuple[str, ...]]  # 렌더링 → 문장 id(나온 순서)


def _json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _lines(path: Path) -> list:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line]


def read_piece(text: str) -> Piece:
    words = frozenset(_WORD.findall(text))
    return Piece(words, frozenset(word.lower() for word in words), frozenset(_PLACE.findall(text)))


def form_of(record: Mapping, query: Mapping) -> str:
    """문항의 꼴. 어느 꼴에도 들지 않으면 버리지 않고 family, 묻는 값, slot의 이름으로 부른다."""
    slots = set(query["slots"])
    if record["subtype"] in PREMISES:
        slots -= set(PREMISE_COLORS)
    key = record["family"], query["value_domain"], " ".join(sorted(slots))
    return FORMS.get(key, ":".join((key[0], key[1], "+".join(sorted(slots)))))


def read_world(folder: Path, manifest: Mapping) -> World:
    cuts = _json(folder / "learner/cuts.json")
    cells = {}
    for rendering in RENDERINGS:
        stream = _lines(folder / f"learner/stream.{rendering}.jsonl")
        pieces = [read_piece(piece["text"]) for piece in stream]
        for tier in TIERS:
            cells[f"{rendering}/{tier}"] = Cell.of(pieces[: cuts[rendering][tier]["pieces"]])
    records = _lines(folder / "oracle/items.jsonl")
    bases = _lines(folder / "oracle/item_basis.jsonl")
    if [record["item_id"] for record in records] != [basis["item_id"] for basis in bases]:
        raise Refusal(f"{folder.name}: the item basis does not follow the item file")
    items = tuple(
        Item(record, basis["query"]["slots"], form_of(record, basis["query"]))
        for record, basis in zip(records, bases, strict=True)
    )
    world = _json(folder / "oracle/world.json")
    statements = {statement["stmt"]: statement for statement in world["statements"]}
    names = {
        statement["slots"][slot].lower()
        for statement in statements.values()
        for slot in _NAME_SLOTS
        if statement["slots"].get(slot)
    }
    order: dict[str, list[str]] = {rendering: [] for rendering in RENDERINGS}
    for label in _lines(folder / "oracle/pieces.jsonl"):
        order[label["rendering"]] += label["stmts"]
    return World(
        folder.name, manifest["split"], manifest["seed"], manifest["generator_version"],
        cells, items, frozenset(names),
        frozenset(v for item in items for v in item.values if _WORD.fullmatch(v) and v.islower()),
        statements, {rendering: tuple(stmts) for rendering, stmts in order.items()},
    )  # fmt: skip


def find_worlds(root: Path, seeds: range | None) -> dict[str, list[World]]:
    """분할마다의 세계(seed 순서). 섞어 잴 수 없는 입력은 거부한다."""
    found: dict[str, list[tuple[int, Path, Mapping]]] = defaultdict(list)
    for path in sorted(root.rglob("world_manifest.json")):
        manifest = _json(path)
        if seeds is None or manifest["seed"] in seeds:
            found[manifest["split"]].append((manifest["seed"], path.parent, manifest))
    if not found:
        raise Refusal("there is no world to measure")
    if seeds is not None:
        have = {seed for rows in found.values() for seed, *_ in rows}
        if missing := [seed for seed in seeds if seed not in have]:
            raise Refusal(f"these seeds have no world: {missing}")
    for split, rows in found.items():
        versions = sorted({manifest["generator_version"] for *_, manifest in rows})
        if len(versions) > 1:
            raise Refusal(f"the {split} worlds are of {len(versions)} versions: {versions}")
        count = Counter(seed for seed, *_ in rows)
        if twice := sorted(seed for seed, number in count.items() if number > 1):
            raise Refusal(f"the {split} split has two worlds of the seeds {twice}")
    return {
        split: [read_world(folder, m) for _, folder, m in sorted(rows, key=lambda row: row[0])]
        for split, rows in sorted(found.items())
    }


# --- 낱말의 규칙 -----------------------------------------------------------------------


def forms_of(value: str) -> set[str]:
    """값이 글에 나오는 꼴(소문자)."""
    return {value.lower(), OUTCOME_FORMS.get(value, value).lower()}


def lowered(text: str) -> set[str]:
    return {word.lower() for word in _WORD.findall(text)}


def called(question: str, cell: Cell) -> tuple[set[str], set[str]]:
    """질문이 부르는 (사람, 장소): 대문자로 시작하는 낱말. 문장의 첫 낱말은 늘 대문자이므로 조각에
    그 꼴로만 나올 때만 센다.
    """
    names = set()
    for sentence in _SENTENCE.split(question):
        for number, word in enumerate(_WORD.findall(sentence)):
            if not word[0].isupper():
                continue
            only = word in cell.words and word.lower() not in cell.words
            if number > 0 or only:
                names.add(word)
    return names - cell.places, names & cell.places


def held(item: Item, cell: Cell, option_words: frozenset[str]) -> dict[str, bool]:
    """꼴만 보고 보류하는 규칙마다, 이 문항을 보류하는가. 학습자가 받는 글만 본다."""
    people, places = called(item.question, cell)
    new = people - cell.words
    own = set().union(*(forms_of(value) for value in item.values))
    own_named = bool(own & lowered(item.question))
    role = bool((option_words - own) & set(_WORD.findall(item.question)))
    together = any(people & piece.words and places & piece.words for piece in cell.pieces)
    found = {
        "queue-words": _QUEUE.search(item.question) is not None,
        "new-name": len(new) == 1 and not own_named and not role,
        "apart": bool(people and places) and not new and not together,
        "known-person-role": bool(people) and role and not new,
    }
    return {**found, ANY: any(found.values())}


def beside(item: Item, cell: Cell, names: frozenset[str]) -> set[str]:
    """질문이 부르는 사람, 장소, 사물이 하나라도 든 조각들에 나오는 값 선택지."""
    entities = lowered(item.question) & names
    seen: set[str] = set()
    for piece in cell.pieces:
        if entities & piece.lowered:
            seen |= piece.lowered
    return {value for value in item.values if forms_of(value) & seen}


def cue_points(item: Item, cell: Cell, names: frozenset[str]) -> Fraction:
    """함께 나온 값 가운데 하나를 고를 때 맞힐 확률: 1/k, 정답이 없으면 0, 하나도 없으면 1/4."""
    found = beside(item, cell, names)
    if not found:
        return Fraction(1, len(item.values))
    return Fraction(1, len(found)) if item.record["gold"] in found else Fraction(0)


def template_of(item: Item) -> str:
    """질문 글에서 slot의 값을 빈칸으로 바꾼 것. 동사의 어미는 남긴다."""
    text = item.question
    for slot, value in sorted(item.slots.items(), key=lambda pair: -len(pair[1])):
        end = r"(?=(?:ed|s)?\b)" if slot == "verb" else r"\b"
        text = re.sub(rf"\b{re.escape(value)}{end}", f"{{{slot}}}", text)
    return text


def first_colors(world: World, rendering: str) -> dict[str, str]:
    """집(context)마다 그 렌더링에서 가장 먼저 말한 색."""
    found: dict[str, str] = {}
    for stmt in world.order[rendering]:
        statement = world.statements[stmt]
        color = statement["slots"].get(_COLOR_SLOTS.get(statement["kind"], ""))
        if color is not None:
            found.setdefault(statement["context"], color)
    return found


def houses(world: World) -> dict[str, str]:
    """보고선의 사람 → 집(context)."""
    return {
        statement["slots"][slot]: statement["context"]
        for statement in world.statements.values()
        if statement["kind"] in ("HEAD", "EDGE", "OWN")
        for slot in ("person", "superior")
        if statement["slots"].get(slot)
    }


# --- 세기 ----------------------------------------------------------------------------


def _share(part: int, whole: int) -> str | None:
    return None if whole == 0 else str(Fraction(part, whole))


def valid_items(worlds: Sequence[World], cell: str) -> Iterator[tuple[World, Item]]:
    for world in worlds:
        for item in world.items:
            if cell in item.record["valid_cells"]:
                yield world, item


def measure_cell(worlds: Sequence[World], name: str) -> dict:
    told = transfers = 0
    points = Fraction(0)
    number: Counter[bool] = Counter()
    caught: Counter[tuple[str, bool]] = Counter()
    forms: Counter[tuple[str, bool]] = Counter()
    for world, item in valid_items(worlds, name):
        cell = world.cells[name]
        number[item.ask_back] += 1
        forms[SAME_SLOTS.get(item.form, item.form), item.ask_back] += 1
        for rule, hit in held(item, cell, world.option_words).items():
            caught[rule, item.ask_back] += hit
        if item.record["type"] == "transfer":
            transfers += 1
            told += bool(forms_of(item.record["gold"]) & lowered(item.question))
            points += cue_points(item, cell, world.names)
    hold = {}
    for rule in (*HOLD_RULES, ANY):
        both = {
            kind: {"items": number[flag], "held": caught[rule, flag]}
            for kind, flag in (("ask_back", True), ("answerable", False))
        }
        difference = None
        if all(number[flag] for flag in (True, False)):
            difference = str(
                Fraction(caught[rule, True], number[True])
                - Fraction(caught[rule, False], number[False])
            )
        hold[rule] = {**both, "difference": difference}
    others = sorted({form for form, _ in forms} - set(BUNDLES))
    return {
        "question_gold": {"items": transfers, "told": told},
        "hold": hold,
        "forms": {
            form: {
                "items": forms[form, True] + forms[form, False],
                "ask_back": forms[form, True],
                "share": _share(forms[form, True], forms[form, True] + forms[form, False]),
            }
            for form in (*BUNDLES, *others)
        },
        "cue": {"items": transfers, "points": str(points)},
    }


def _places(items: Iterable[Item]) -> list[int]:
    """답 가능한 문항에서 정답이 값 선택지의 몇째인지 센 자리 넷의 수."""
    count = Counter(item.values.index(item.record["gold"]) for item in items if not item.ask_back)
    return [count[place] for place in range(4)]


def _first_color(worlds: Sequence[World]) -> dict:
    found = {}
    for rendering in RENDERINGS:
        items = hits = 0
        for world in worlds:
            first, home = first_colors(world, rendering), houses(world)
            for item in world.items:
                if item.record["subtype"] in PREMISES:
                    items += 1
                    house = home.get(item.slots.get("superior", ""))
                    hits += first.get(house) == item.record["gold"]
        found[rendering] = {"items": items, "hits": hits, "share": _share(hits, items)}
    return found


def _beside_table(worlds: Sequence[World]) -> dict:
    """값 영역(질문에 장소가 있으면 +place)마다, 유효한 칸 어디서든 함께 나온 값 선택지의 수."""
    found: dict[str, dict[str, list[int]]] = {}
    for world in worlds:
        for item in world.items:
            seen: set[str] = set()
            for cell in item.record["valid_cells"]:
                seen |= beside(item, world.cells[cell], world.names)
            key = item.record["value_domain"] + ("+place" if "place" in item.slots else "")
            row = found.setdefault(key, {"answerable": [0] * 5, "ask_back": [0] * 5})
            row["ask_back" if item.ask_back else "answerable"][len(seen)] += 1
    return dict(sorted(found.items()))


def measure_split(worlds: Sequence[World]) -> dict:
    items = [item for world in worlds for item in world.items]
    unknown = [item for item in items if item.ask_back]
    bands: dict[str, Counter[str]] = {}
    for item in unknown:
        bands.setdefault(str(item.record["band"]), Counter())[item.form] += 1
    templates: dict[tuple[str, str], list[Item]] = defaultdict(list)
    for item in items:
        templates[item.form, template_of(item)].append(item)
    recall = Counter(item.record["subtype"] for item in items if item.record["type"] == "recall")
    kinds = sorted({item.record["type"] for item in items if not item.ask_back})
    return {
        "split": worlds[0].split,
        "generator_version": worlds[0].version,
        "world_count": len(worlds),
        "worlds": [world.name for world in worlds],
        "seeds": [world.seed for world in worlds],
        "cells": {
            f"{rendering}/{tier}": measure_cell(worlds, f"{rendering}/{tier}")
            for rendering in RENDERINGS
            for tier in TIERS
        },
        "ask_back": {band: dict(sorted(bands[band].items())) for band in sorted(bands)},
        "by_world": [
            {
                "world": world.name,
                "seed": world.seed,
                "ask_back": sorted(
                    [item.record["band"], item.form, item.record["subtype"]]
                    for item in world.items
                    if item.ask_back
                ),
                "recall": dict(sorted(Counter(
                    item.record["subtype"] for item in world.items
                    if item.record["type"] == "recall"
                ).items())),
            }
            for world in worlds
        ],
        "recall": {
            name: {"items": count, "per_world": str(Fraction(count, len(worlds)))}
            for name, count in sorted(recall.items())
        },
        "gold_positions": {
            kind: _places(item for item in items if item.record["type"] == kind) for kind in kinds
        },
        "first_color": _first_color(worlds),
        "templates": [
            {
                "form": form,
                "template": text,
                "items": len(mine),
                "ask_back": sum(item.ask_back for item in mine),
                "gold_positions": _places(mine),
            }
            for (form, text), mine in sorted(templates.items())
        ],
        "beside": _beside_table(worlds),
    }  # fmt: skip


# --- 글로 보이기 -------------------------------------------------------------------------


def describe(split: Mapping) -> str:
    """사람이 읽는 표. 수는 모두 분자/분모로 적는다."""
    lines = [
        f"{split['split']} {split['generator_version']}: {split['world_count']} worlds "
        f"({split['worlds'][0]} .. {split['worlds'][-1]})"
    ]
    for name, cell in split["cells"].items():
        asked, cue = cell["question_gold"], cell["cue"]
        mean = float(Fraction(cue["points"]) / cue["items"]) if cue["items"] else None
        shown = "-" if mean is None else f"{mean:.4f}"
        lines.append(
            f"{name}: gold in question {asked['told']}/{asked['items']}, "
            f"cue {cue['points']} over {cue['items']} = {shown}"
        )
        for rule, row in cell["hold"].items():
            ask, known = row["ask_back"], row["answerable"]
            gap = "-" if row["difference"] is None else f"{float(Fraction(row['difference'])):+.4f}"
            lines.append(
                f"  {rule}: {ask['held']}/{ask['items']} - {known['held']}/{known['items']} = {gap}"
            )
        for form, row in cell["forms"].items():
            share = "-" if row["share"] is None else f"{float(Fraction(row['share'])):.4f}"
            lines.append(f"  [{form}] {row['ask_back']}/{row['items']} = {share}")
    return "\n".join(lines)


def seed_range(text: str) -> range:
    match = re.fullmatch(r"(\d+):([1-9]\d*)", text)
    if match is None:
        raise argparse.ArgumentTypeError("write <first seed>:<count>")
    first, count = map(int, match.groups())
    return range(first, first + count)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="measure the known shortcuts of made worlds")
    parser.add_argument("--worlds", type=Path, required=True, help="folder with world folders")
    parser.add_argument("--seeds", type=seed_range, help="<first seed>:<count>")
    parser.add_argument("--out", type=Path, required=True, help="a JSON file that does not exist")
    args = parser.parse_args(argv)
    try:
        if args.out.exists():
            raise Refusal("the output file already exists")
        found = find_worlds(args.worlds, args.seeds)
        splits = {split: measure_split(worlds) for split, worlds in found.items()}
        text = json.dumps({"schema": SCHEMA, "splits": splits}, ensure_ascii=False, indent=1)
        with args.out.open("x", encoding="utf-8") as out:
            out.write(text + "\n")
    except (Refusal, OSError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    print("\n\n".join(describe(split) for split in splits.values()))
    return 0


if __name__ == "__main__":
    sys.exit(main())

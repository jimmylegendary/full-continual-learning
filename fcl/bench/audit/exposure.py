"""learner 파일에 정답 쪽의 것이 보이는가: V0-36(docs/18 §3.9, §7.1).

계약의 검사를 지나지 못한 폴더에도 걸 수 있게 learner 파일을 JSON 그대로 읽는다. 보는 것은 다섯이다.

- 파일: 닫힌 목록의 파일 다섯이 다 있고 레코드가 하나라도 있다. 없는 것에서는 아무것도 보지 못했다
- 키: learner 파일의 닫힌 목록에 없는 키. 정답 폴더의 키이면 그렇다고 적는다
- 메타 값(조각 id, 세션, 문항 id): 문장·context·schema의 id나 표지 값이 0건
- 글(본문, 질문, 선택지): 문장·context·schema의 id와, 낱말이 아닌 표지 값(`lure-context`,
  `revise(bind)`, `new_fact` 같은 것)이 0건
- 질문: 그 문항의 정답이 0건. t-premise와 t-override는 전제에 정답 색이 들므로 예외로 두고 센다

본문에 정답 값이 나오는 것과 선택지에 정답이 있는 것은 위반이 아니다. `recall`이나 `form` 같은
흔한 낱말의 표지 값은 글에서 찾지 않는다(본문의 낱말일 수 있다). 메타 값에서는 찾는다.

한계: 메타 값이 id나 표지 값의 조각이거나 괄호만 뺀 것인지는 보지 않는다. 질문에 나온 값이 어느 자리에
쓰였는지도 보지 않는다(전제에 든 정답 색은 수로만 적는다).
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path
from typing import Any

from fcl.bench.audit.report import Check, zero
from fcl.contracts import files, matching, vocab
from fcl.contracts.canon import parse_json

LEARNER_KEYS = {
    **dict.fromkeys(files.STREAM_FILES.values(), {"piece_id", "seq", "session", "text"}),
    files.QUESTION_FILES["gen"]: {"item_id", "question"},
    files.QUESTION_FILES["choice"]: {"item_id", "question", "options"},
    files.CUTS_FILE: {*vocab.RENDERINGS, *vocab.TIERS, "pieces", "item_ids"},
}
_TEXT_KEYS = {"text", "question", "options"}
_PREMISES = ("t-premise", "t-override")  # 전제에 정답 색이 들어 있는 하위유형
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9_()-]*")
_PLAIN = re.compile(r"[a-z]+")

LABEL_VALUES = frozenset(
    {
        *vocab.CASES, *vocab.BOUNDARIES, *vocab.DELTAS, *vocab.SUBTYPES, *vocab.OPTION_TYPES,
        *vocab.FAMILIES, *vocab.TASK_TYPES, *vocab.NEAREST_KINDS, *vocab.GAP_CLASSES,
        *vocab.STATEMENT_KINDS,
    }
)  # fmt: skip


def _read(path: Path) -> list[Any]:
    data = path.read_bytes()
    lines = data.splitlines() if path.suffix == ".jsonl" else [data]
    return [parse_json(line) for line in lines]


def _walk(record: Any, key: str | None = None) -> Iterator[tuple[str | None, Any]]:
    """(키, 값)의 짝. 값이 mapping이면 키만 내고 안으로 들어간다."""
    if isinstance(record, Mapping):
        for name, value in record.items():
            yield name, None
            yield from _walk(value, name)
    elif isinstance(record, list):
        for value in record:
            yield from _walk(value, key)
    else:
        yield key, record


def _keys(record: Any) -> set[str]:
    return {key for key, value in _walk(record) if value is None and key is not None}


def _oracle(root: Path) -> tuple[set[str], set[str], dict[str, dict]]:
    """정답 폴더의 키, 문장·context·schema의 id, {문항 id: 레코드}."""
    world = _read(root / files.WORLD_FILE)[0]
    labels, items = _read(root / files.PIECES_FILE), _read(root / files.ITEMS_FILE)
    keys = _keys(world) | _keys(labels) | _keys(items)
    keys |= {"query", "slots", "needs", "min", "conflict", "gold", "evidence"}
    ids = {statement["stmt"] for statement in world["statements"]}
    ids |= {context[key] for context in world["contexts"] for key in ("context", "schema")}
    return keys, ids, {item["item_id"]: item for item in items}


def _tells_gold(item: Mapping, question: str, people: Iterable[str]) -> bool:
    if item["gold"] == vocab.HOLD_ANSWER:
        return vocab.HOLD_ANSWER in matching.normalize(question)
    domain = item["value_domain"]
    values = matching.find_values(question, people if domain == "person" else domain)
    return item["gold"] in values


def check_exposure(root: str | os.PathLike) -> Check:
    """V0-36의 0건 점검. 파일을 읽지 못하면 그 예외가 나간다."""
    root = Path(root)
    keys, ids, items = _oracle(root)
    people = {
        value for item in items.values() if item["value_domain"] == "person"
        for value in (*item["options"][:-1], item["gold"])
    } - {vocab.HOLD_ANSWER}  # fmt: skip
    found: list[str] = []
    premises: set[str] = set()
    there = sorted(f"learner/{entry}" for entry in os.listdir(root / "learner"))
    found += [f"{name}: the file is missing" for name in LEARNER_KEYS if name not in there]
    for name in there:
        if name not in LEARNER_KEYS:
            found.append(f"{name}: not a learner file")
            continue
        records = _read(root / name)
        if not any(records):
            found.append(f"{name}: no records")
        for number, record in enumerate(records, start=1):
            where = f"{name}:{number}"
            for key, value in _walk(record):
                if value is None and key not in LEARNER_KEYS[name]:
                    kind = "an oracle key" if key in keys else "an unknown key"
                    found.append(f"{where}: {kind} {key!r}")
                elif isinstance(value, str) and key in _TEXT_KEYS:
                    found += [f"{where}: {word!r} in a text" for word in _words(value, ids, keys)]
                elif isinstance(value, str) and _tells(value, ids):
                    found.append(f"{where}: {key} is {value!r}")
            if name in files.QUESTION_FILES.values():
                item = items.get(record.get("item_id"))
                if item is None:
                    found.append(f"{where}: a question without an item")
                elif _tells_gold(item, record["question"], people):
                    if item["subtype"] in _PREMISES:
                        premises.add(item["item_id"])
                    else:
                        found.append(f"{where}: the question says the gold")
    return zero(
        "V0-36",
        "every learner file is there and has records; "
        "0 oracle keys, label values or statement ids in learner files; "
        "0 questions that say their gold (premise questions are counted apart)",
        found,
        {"premise_questions_with_gold": len(premises)},
    )


def _tells(value: str, ids: set[str]) -> bool:
    """메타 값이 표지 값이거나, 문장·context·schema의 id이거나, 그것을 이어 붙여 만든 것인가."""
    if value in LABEL_VALUES or any(name in value and "-" in name for name in ids):
        return True
    return any(part in ids for part in re.split(r"[-_]", value))


def _words(text: str, ids: set[str], keys: set[str]) -> list[str]:
    """글에 있으면 안 되는 낱말."""
    return [
        word for word in dict.fromkeys(_WORD.findall(text))
        if word in ids
        or (not _PLAIN.fullmatch(word) and (word in LABEL_VALUES or word in keys))
    ]  # fmt: skip

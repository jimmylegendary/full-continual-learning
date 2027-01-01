"""한 요청이 backend에 줄 것과, 앞 칸의 예측을 옮기는 규칙(docs/18 §8.1, docs/22 C4). torch를
올리지 않는다.

`base`의 요청은 정보와 무관해 같은 문항이면 칸마다 byte까지 같다. 그런 문항은 앞 칸의 예측을 옮기고
다시 묻지 않는다. 어댑터(`adapter.py`), 채점기, 묶음 실행이 모두 `request_parts`로 요청을 만든다.

`oracle-ctx`는 문항별로 선택한 근거가 두 칸에서 같은 요청을 만들 때 옮긴다.

**옮긴 기록**(`carried.jsonl`, run 폴더)은 줄마다 `{item_id, tier, source_tier}`다. 가져온 칸
(`source_tier`)은 그 문항을 실제로 물은 더 작은 칸이다.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from fcl.bench.arms.manifest import arm_module, arm_settings
from fcl.contracts import vocab
from fcl.contracts.canon import (
    check_record,
    closed_object,
    compile_schema,
    json_bytes,
    parse_json,
    pattern,
)
from fcl.contracts.errors import FormatError
from fcl.contracts.files import Question
from fcl.contracts.prompt import render_prompt

CARRY_ARMS = ("base", "oracle-ctx")
CARRIED_FILE = "carried.jsonl"


def request_parts(
    arm: str, pieces: Sequence, question: Question, mode: str, *, chat_template: bool
) -> dict:
    """그 요청이 backend에 줄 글과 생성 설정.

    `pieces`에는 arm에 넘길 조각과 만든 글(`text`를 가진 것)을 context 순서대로 준다. 생성하는 두 방식은
    {prompt, max_new_tokens, stop_rule}, choice-pmi는 {context, prior_context, continuations}다.
    gen은 문항의 선택지를 보지 않는다. 재질문의 글은 첫 답에 달려 있어 여기에 없다.
    """
    settings = arm_settings(arm, chat_template)
    if mode not in vocab.READOUT_MODES:
        raise FormatError(f"a readout mode is one of {list(vocab.READOUT_MODES)}")
    if mode != "gen" and question.options is None:
        raise FormatError(f"{mode} needs the options of the question")
    context = arm_module(arm).build_context(pieces)
    if mode == "choice-pmi":
        prefix = settings["pmi_option_prefix"]
        return {
            # 선택지를 보이지 않는 생성 틀이다
            "context": render_prompt(context, question.question),
            "prior_context": settings["pmi_prior_context"],
            "continuations": [prefix + option for option in question.options],
        }
    options = question.options if mode == "choice-gen" else None
    return {
        "prompt": render_prompt(context, question.question, options),
        "max_new_tokens": settings["max_new_tokens"],
        "stop_rule": settings["stop_rule"],
    }


def request_bytes(
    arm: str, pieces: Sequence, question: Question, mode: str, *, chat_template: bool
) -> bytes:
    """`request_parts`를 계약의 파일용 JSON으로 쓴 것. 두 요청이 같은지 byte로 견주는 데 쓴다."""
    return json_bytes(request_parts(arm, pieces, question, mode, chat_template=chat_template))


# --- 옮기기 -------------------------------------------------------------------------


@dataclass(frozen=True)
class Cell:
    """칸 하나에서 물을 것. `pieces`는 그 칸까지의 누적 조각, `questions`는 그 칸의 문항이다."""

    tier: str
    pieces: Sequence
    questions: Sequence[Question]
    contexts: Mapping[str, Sequence] | None = None

    def parts_for(self, item_id: str) -> Sequence:
        return self.pieces if self.contexts is None else self.contexts[item_id]


@dataclass(frozen=True)
class Carried:
    item_id: str
    tier: str
    source_tier: str


@dataclass(frozen=True)
class CarryPlan:
    carried: tuple[Carried, ...] = ()
    reasked: tuple[str, ...] = ()  # 모두 옮길 수 있었지만 다시 묻는 칸


def _rank(tier: str) -> int:
    names = list(vocab.TIERS)
    if tier not in names:
        raise FormatError(f"a tier is one of {names}")
    return names.index(tier)


def plan_carry(
    arm: str, cells: Sequence[Cell], mode: str, *, chat_template: bool,
    request: Callable[..., bytes] = request_bytes,
) -> CarryPlan:
    """어느 (문항, 칸)을 어느 칸의 답으로 옮길지 정한다. `cells`는 작은 칸부터다.

    요청이 byte로 같을 때만 옮기고, 가져온 칸은 그 문항을 그 요청으로 실제로 물은 가장 작은 칸이다.
    한 칸의 문항이 모두 옮길 수 있는 것이면 과제 구간이 비지 않게 하나도 옮기지 않고 그 칸을
    `reasked`에 적는다. `CARRY_ARMS` 밖의 arm은 아무것도 옮기지 않는다.
    """
    ranks = [_rank(cell.tier) for cell in cells]
    if ranks != sorted(set(ranks)):
        raise FormatError("cells go from the smallest tier up, each once")
    if arm not in CARRY_ARMS:
        return CarryPlan()
    if arm == "oracle-ctx" and any(cell.contexts is None for cell in cells):
        raise FormatError("oracle evidence carry needs verified per-question contexts")
    asked: dict[str, dict[bytes, str]] = {}  # 문항 → 요청 → 실제로 물은 가장 작은 칸
    carried: list[Carried] = []
    reasked: list[str] = []
    for cell in cells:
        requests = {
            question.item_id: request(
                arm, cell.parts_for(question.item_id), question, mode, chat_template=chat_template
            )
            for question in cell.questions
        }
        if len(requests) != len(cell.questions):
            raise FormatError(f"a question comes twice in the tier {cell.tier}")
        movable = {
            item_id: asked[item_id][data]
            for item_id, data in requests.items()
            if data in asked.get(item_id, {})
        }
        if movable and len(movable) == len(requests):
            movable = {}
            reasked.append(cell.tier)
        for item_id, data in requests.items():
            if item_id not in movable:
                asked.setdefault(item_id, {}).setdefault(data, cell.tier)
        carried += [Carried(item_id, cell.tier, source) for item_id, source in movable.items()]
    return CarryPlan(tuple(carried), tuple(reasked))


# --- 옮긴 기록의 파일 ----------------------------------------------------------------

_CARRIED = compile_schema(
    closed_object(
        {
            "item_id": pattern(vocab.ITEM_ID_PATTERN),
            "tier": {"enum": list(vocab.TIERS)},
            "source_tier": {"enum": list(vocab.TIERS)},
        }
    )
)


def _check_carried(records: Sequence[Carried]) -> None:
    """레코드 전부가 닫힌 형식이고, 겹치거나 옮긴 줄에서 다시 옮긴 것이 없는가."""
    moved: set[tuple[str, str]] = set()
    for record in records:
        check_record(asdict(record), _CARRIED, "carried")
        if _rank(record.source_tier) >= _rank(record.tier):
            raise FormatError("carried: the source tier is not smaller than the tier")
        if (record.item_id, record.tier) in moved:
            raise FormatError(f"carried: {record.item_id} is carried twice into {record.tier}")
        moved.add((record.item_id, record.tier))
    if any((record.item_id, record.source_tier) in moved for record in records):
        raise FormatError("carried: the source was not asked, it was carried itself")


def write_carried(path: str | os.PathLike, records: Iterable[Carried]) -> None:
    records = list(records)
    _check_carried(records)
    Path(path).write_bytes(b"".join(json_bytes(asdict(record)) + b"\n" for record in records))


def read_carried(path: str | os.PathLike) -> list[Carried]:
    """읽지 못하면 OSError가 그대로 올라간다(없으면 FileNotFoundError)."""
    return parse_carried(Path(path).read_bytes())


def parse_carried(data: bytes) -> list[Carried]:
    if data and not data.endswith(b"\n"):
        raise FormatError("carried: the last line has no newline")
    records = []
    for line in data.split(b"\n")[:-1]:
        record = parse_json(line)
        check_record(record, _CARRIED, "carried")
        records.append(Carried(**record))
    _check_carried(records)
    return records

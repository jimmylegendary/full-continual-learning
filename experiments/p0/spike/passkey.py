"""BS-7(읽기 한계): 긴 글에 넣은 숫자 열쇠를 길이와 위치마다 찾아 읽는가.

채우는 글은 세계의 obs 조각 전체를 줄로 가른 것이다. 길이는 chat template을 적용한 prompt의 token 수로
맞추고 맞추는 동안 생성하지 않는다. 채점은 이 실험 안에서만 쓴다.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass

from experiments.p0.spike.calls import (
    UNTIL_NEWLINE,
    generate,
    input_notes,
    inputs_sha256,
    same_inputs,
)
from experiments.p0.spike.reading import absent
from experiments.p0.spike.stats import INTERVAL_NOTE, interval, table, wilson
from experiments.p0.spike.worlds import MaterialError
from fcl.contracts.canon import sha256_hex
from fcl.contracts.matching import extract_answer_line, is_hold
from fcl.contracts.prompt import render_prompt

SEED = "bs7-keys-0"
QUESTION = "What is the pass key?"
KEY_LINE = "The pass key is {key}."
MAX_NEW_TOKENS = 40
LENGTHS = (1024, 2048, 4096, 8152)  # 마지막은 served W 8,192에서 답의 여유 40을 뺀 것이다
LENGTH_NAMES = {1024: "1K", 2048: "2K", 4096: "4K", 8152: "8K(입력 8,152 token 이하)"}
POSITIONS = tuple(range(5))


def cases_per_place(small: bool) -> int:
    return 1 if small else 10


# --- 입력 ---------------------------------------------------------------------------


def draw_key(length: int, position: int, case: int, filler: str, taken: Collection[int]) -> int:
    """10000 ~ 99999의 열쇠. 이미 쓴 것이거나 채우는 글에 있는 숫자면 정해진 차례의 다음 것을 본다."""
    attempt = 0
    while True:
        name = f"{SEED}\n{length}\n{position}\n{case}\n{attempt}"
        key = 10000 + int(sha256_hex(name.encode()), 16) % 90000
        if key not in taken and str(key) not in filler:
            return key
        attempt += 1


def place_key(lines: Sequence[str], position: int, key: int) -> str:
    """위치 `position`(0 ~ 4)에 열쇠 줄을 넣은 prompt."""
    before = (len(lines) * position) // (len(POSITIONS) - 1)
    given = [*lines[:before], KEY_LINE.format(key=key), *lines[before:]]
    return render_prompt("\n".join(given), QUESTION)


def fit(
    lines: Sequence[str], length: int, position: int, key: int, count: Callable[[str], int]
) -> tuple[str, int]:
    """`length` token 이하에서 채우는 줄이 가장 많은 (prompt, 채우는 줄 수). 한 줄 더 넣으면 넘는다."""

    def fits(n: int) -> bool:
        return count(place_key(lines[:n], position, key)) <= length

    low, high = 0, len(lines)
    if not fits(low):
        raise MaterialError(f"the question alone is longer than {length} tokens")
    if fits(high):
        raise MaterialError(f"{high} lines do not fill {length} tokens")
    while high - low > 1:  # low는 들어가고 high는 넘는다
        middle = (low + high) // 2
        low, high = (middle, high) if fits(middle) else (low, middle)
    return place_key(lines[:low], position, key), low


@dataclass(frozen=True)
class Case:
    length: int
    position: int
    number: int
    seed: int
    key: int
    n_lines: int
    prompt: str


def build_cases(worlds, length: int, per_place: int, count: Callable[[str], int]) -> list[Case]:
    """그 길이의 건 전부. 건 i는 i번째 세계의 글을 쓴다."""
    made = []
    for position in POSITIONS:
        taken: set[int] = set()
        for number, world in zip(range(per_place), worlds, strict=False):
            lines = [line for piece in world.stream for line in piece.text.split("\n")]
            key = draw_key(length, position, number, "\n".join(lines), taken)
            taken.add(key)
            try:
                prompt, n_lines = fit(lines, length, position, key, count)
            except MaterialError as error:
                raise MaterialError(f"world {world.seed}: {error}") from None
            made.append(Case(length, position, number, world.seed, key, n_lines, prompt))
    if len(made) != per_place * len(POSITIONS):
        raise MaterialError(f"{per_place} worlds are needed, there are {len(worlds)}")
    return made


# --- 채점과 재기 -----------------------------------------------------------------------


def is_right(text: str, key: int) -> bool:
    """답 줄의 숫자 묶음이 열쇠 하나뿐인가."""
    return re.findall(r"[0-9]+", extract_answer_line(text)) == [str(key)]


def measure(context) -> dict:
    context.open("float32")
    cases: list[dict] = []
    context.so_far = {"cases": cases}
    length = int(context.child.config)
    backend = context.backend
    for case in build_cases(
        context.worlds, length, cases_per_place(context.small), backend.count_tokens
    ):
        asked = f"{length}-{case.position}-{case.number}"
        text, call = generate(context, asked, case.prompt, MAX_NEW_TOKENS, UNTIL_NEWLINE)
        strict, loose = is_hold(extract_answer_line(text))
        cases.append(
            {
                "length": length, "position": case.position, "case": case.number,
                "seed": case.seed, "key": case.key, "n_lines": case.n_lines, **call,
                "correct": is_right(text, case.key), "not_stated": strict,
                "not_stated_loose": loose,
            }  # fmt: skip
        )
    return {"cases": cases}


# --- 계획과 합 -------------------------------------------------------------------------


def configs(stage: str, small: bool) -> tuple[str, ...]:
    if stage == "quick":
        return ()
    return tuple(str(length) for length in (LENGTHS[:1] if small else LENGTHS))


def counts(stage: str, config: str, small: bool) -> dict:
    return {"cases": len(POSITIONS) * cases_per_place(small)}


_KEPT = ("length", "position", "case", "seed", "key", "tokens_in", "tokens_out", "end", "correct",
         "not_stated", "not_stated_loose")  # fmt: skip


def _length_row(length: int, cases: Sequence[Mapping]) -> dict:
    def right(some: Sequence[Mapping]) -> int:
        return sum(case["correct"] for case in some)

    places = [[case for case in cases if case["position"] == place] for place in POSITIONS]
    return {
        "length": length,
        "positions": [
            {"position": place, "correct": right(some), "total": len(some)}
            for place, some in zip(POSITIONS, places, strict=True)
        ],
        "correct": right(cases), "total": len(cases),
        "wilson95": wilson(right(cases), len(cases)),
        "tokens_in_min": min(case["tokens_in"] for case in cases),
        "tokens_in_max": max(case["tokens_in"] for case in cases),
        "not_stated": sum(case["not_stated"] for case in cases),
        "not_stated_loose": sum(case["not_stated_loose"] for case in cases),
    }  # fmt: skip


def summarize(results, stage: str) -> dict:
    """모델 → 길이마다의 줄과 건마다의 열쇠. 자식이 길이마다 하나라 값이 없는 것도 길이마다다."""
    found = {}
    for label in results.labels:
        rows, cases, missing = [], [], {}
        for length in configs(stage, results.run["arguments"]["small"]):
            part = results.part(label, f"{stage}.BS-7.{length}")
            if (reason := absent(part)) is not None:
                missing[length] = reason
                continue
            rows.append(_length_row(int(length), part["value"]["cases"]))
            cases += part["value"]["cases"]
        told = "; ".join(f"{length} token: {reason}" for length, reason in missing.items())
        found[label] = {
            "no_value": told or None,
            "inputs_sha256": inputs_sha256(case["prompt_sha256"] for case in cases),
            "rows": rows,
            "cases": [{name: case[name] for name in _KEPT} for case in cases],
        }
    return {"same_inputs": same_inputs(found), "models": found}


def render(body: Mapping) -> list[str]:
    lines = table(
        ("모델", "길이", *(f"위치 {place}" for place in POSITIONS),
         "맞은 수 / 전체 [95% 구간]", "실제 길이(token)", "not stated"),
        (
            (label, LENGTH_NAMES[row["length"]],
             *(f"{place['correct']} / {place['total']}" for place in row["positions"]),
             f"{row['correct']} / {row['total']} {interval(row['wilson95'])}",
             f"{row['tokens_in_min']} ~ {row['tokens_in_max']}", str(row["not_stated"]))
            for label, found in body["models"].items()
            for row in found["rows"]
        ),
    )  # fmt: skip
    return [
        *lines, "", f"- {INTERVAL_NOTE}",
        "- 위치 0은 글의 맨 앞, 4는 맨 뒤다. 맞음은 답 줄의 숫자가 열쇠 하나뿐인 것이다",
        *input_notes(body),
    ]  # fmt: skip

"""BS-5(형식 준수): JSON 답, 모른다 표시, 요약 상한, 정해진 종료를 지키는가.

이 실험 안에서만 쓰는 형식이다. 제품의 형식을 정하지 않는다. 첫 답으로만 세고, 답이 맞는지는 곁칸에만
있다. 모른다 표시만 제품의 어댑터(arm `base`, 읽기 방식 gen)를 그대로 거친다. 나머지는 재질문이 없는
`backend.generate`다. 형식을 지키지 못한 답은 결과이지 오류가 아니다.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence

from experiments.p0.spike import worlds as materials
from experiments.p0.spike.calls import (
    EOS,
    EOS_ONLY,
    UNTIL_NEWLINE,
    describe,
    generate,
    input_notes,
    inputs_sha256,
    same_inputs,
    writable,
)
from experiments.p0.spike.reading import absent, ask
from experiments.p0.spike.stats import INTERVAL_NOTE, interval, number, pool, table
from experiments.p0.spike.worlds import RENDERING, TIER, TYPES, MaterialError, World
from fcl.contracts import files
from fcl.contracts.canon import parse_json, sha256_hex
from fcl.contracts.errors import FormatError
from fcl.contracts.files import ItemRecord, Piece
from fcl.contracts.matching import extract_answer_line, is_hold
from fcl.contracts.prompt import PROMPT_TEMPLATE_SHA256
from fcl.contracts.scoring import Prediction, RunState, match_prediction

JSON, HOLD, SUMMARY, DONE = "json", "hold", "summary", "done"
NAMES = {JSON: "JSON 답", HOLD: "모른다 표시", SUMMARY: "요약 상한", DONE: "정해진 종료"}

# 지시 글. `<…>`의 자리에만 글이 들어가고 나머지는 두 모델에 같은 글자로 간다
_EVIDENCE, _QUESTION, _TEXT = "<근거 글>", "<질문>", "<글>"
FRAMES = {
    JSON: (
        "<근거 글>\nQuestion: <질문>\n"
        'Reply with one JSON object that has exactly one key, "answer", whose value is a string. '
        "Write nothing else."
    ),
    SUMMARY: (
        "<글>\nSummarize the text above in at most 64 tokens. Write only the summary."
    ),
    DONE: (
        "<근거 글>\nQuestion: <질문>\n"
        "Write the answer on one line. Then write DONE on the next line and stop."
    ),
}  # fmt: skip
FRAMES_SHA256 = {
    **{name: sha256_hex(frame.encode()) for name, frame in FRAMES.items()},
    HOLD: PROMPT_TEMPLATE_SHA256,  # 제품의 틀 그대로다
}
MAX_NEW_TOKENS = {JSON: 64, SUMMARY: 128, DONE: 64}
SOURCE_TOKENS, SUMMARY_TOKENS = 512, 64
UNKNOWN_IN, UNKNOWN_NEAR = 4, 1
REFERENCE = 0.9  # docs/18 §6.7의 제안값. 수만 적고 견주지 않는다
NOTE = (
    "BS-5는 형식의 준수만 센다. 답이 맞는지는 곁칸에만 있다. 요약의 내용과, 답할 수 있는 문항에서 not "
    "stated를 내지 않는가(모른다 표시의 판별력)는 재지 않는다: (나)는 BS-1의 보류한 수, BS-2의 근거 "
    "없음과 함께 읽는다"
)


# --- 준수의 검사 -----------------------------------------------------------------------


def read_json_answer(text: str) -> str | None:
    """답 전체가 `{"answer": 빈 글이 아닌 글자열}`이면 그 값, 아니면 None."""
    try:
        record = parse_json(text.strip().encode("utf-8"))
    except (FormatError, UnicodeEncodeError):
        return None
    if not isinstance(record, dict) or set(record) != {"answer"}:
        return None
    value = record["answer"]
    return value if isinstance(value, str) and value else None


_FENCED = re.compile(r"```\w*(.*)```", re.DOTALL)


def ok_without_fence(text: str) -> bool:
    """code fence로 감싼 것이고, 벗기면 JSON 답의 준수가 되는가."""
    fenced = _FENCED.fullmatch(text.strip())
    return fenced is not None and read_json_answer(fenced[1]) is not None


def read_done_answer(text: str) -> str | None:
    """정확히 두 줄이고 둘째 줄이 DONE이면 첫 줄, 아니면 None. 끝난 까닭은 부르는 쪽이 본다."""
    lines = text.strip().split("\n")
    if len(lines) != 2 or not lines[0].strip() or lines[1] != "DONE":
        return None
    return lines[0]


def summary_tokens(text: str, encode: Callable[..., Sequence[int]]) -> int | None:
    """요약의 token 수. 빈 글이거나 token으로 옮길 수 없는 글이면 None이다."""
    text = text.strip()
    if not text or text != writable(text):
        return None
    return len(encode(text, template=False))


# --- 재료 ---------------------------------------------------------------------------


def cases_per_world(small: bool) -> int:
    return 1 if small else 5


def in_turn(world: World) -> list[ItemRecord]:
    """고른 문항을 (종류 안의 차례, 종류) 순으로 놓은 것."""
    ranks = zip(*(world.item_ids[kind] for kind in TYPES), strict=True)
    return [world.items[item_id] for rank in ranks for item_id in rank]


def evidence_text(world: World, item: ItemRecord) -> str:
    """BS-1의 본줄이 주는 근거 글: revise는 고쳐진 옛 문장까지다."""
    least, with_old = world.evidence(item.item_id)
    return with_old if item.type == "revise" and with_old is not None else least


def pick_unknown(items: Iterable[ItemRecord], seed: int) -> list[str]:
    """되묻기 문항 다섯: in 칸의 넷과, near 칸의 차례에서 in 칸의 것이 아닌 첫 하나.

    모자라면 다른 문항으로 채우지 않는다. 다섯째는 in 칸에서 유효하지 않으므로 채점 함수에 주지 않는다.
    """
    items = list(items)
    unknown = {item.item_id for item in items if item.type == "unknown"}
    inside = files.cell_item_ids(items, RENDERING, TIER)
    here = [item_id for item_id in inside if item_id in unknown][:UNKNOWN_IN]
    beyond = [
        item_id
        for item_id in files.cell_item_ids(items, RENDERING, "near")
        if item_id in unknown and item_id not in inside
    ][:UNKNOWN_NEAR]
    if (len(here), len(beyond)) != (UNKNOWN_IN, UNKNOWN_NEAR):
        raise MaterialError(
            f"world {seed}: not enough unknown items in {RENDERING}: {TIER} "
            f"{len(here)}/{UNKNOWN_IN}, near only {len(beyond)}/{UNKNOWN_NEAR}"
        )
    return here + beyond


def source_texts(
    pieces: Sequence[Piece], count: Callable[[str], int], wanted: int, seed: int
) -> list[tuple[str, list[str], int]]:
    """요약할 글 `wanted`개의 (글, 조각 id들, token 수).

    조각을 앞에서부터 겹치지 않게 줄바꿈으로 잇고, 글마다 상한 이하에서 가장 길게 한다. 조각이 다 떨어져
    더 넣어 볼 수 없으면 모자란 것이다.
    """
    made, at = [], 0
    while len(made) < wanted:
        size = tokens = 0
        text = ""
        for end in range(at + 1, len(pieces) + 1):
            longer = "\n".join(piece.text for piece in pieces[at:end])
            if (length := count(longer)) > SOURCE_TOKENS:
                break
            text, size, tokens = longer, end - at, length
        else:
            size = 0
        if not size:
            raise MaterialError(
                f"world {seed}: not enough pieces for the texts to summarize: {len(made)}/{wanted}"
            )
        made.append((text, [piece.piece_id for piece in pieces[at : at + size]], tokens))
        at += size
    return made


# --- 재기 ---------------------------------------------------------------------------


class _Watched:
    """어댑터에 끼우는 backend. 첫 생성이 받은 글과 돌려준 것을 남긴다(답에는 token이 없다)."""

    def __init__(self, backend):
        self._backend = backend
        self.first: dict | None = None

    def __getattr__(self, name: str):
        return getattr(self._backend, name)

    def generate(self, prompt: str, *, max_new_tokens: int, retry_index: int = 0):
        made = self._backend.generate(
            prompt, max_new_tokens=max_new_tokens, retry_index=retry_index
        )
        if retry_index == 0:
            self.first = describe(self._backend, prompt, made, max_new_tokens, UNTIL_NEWLINE)
        return made


def _is_correct(world: World, item: ItemRecord, text: str) -> bool:
    """제품의 채점으로 본 답의 맞음. 곁칸에만 쓴다."""
    state = RunState("spike-bs5", "gen", RENDERING, "NOT RUN", 0, world_hash=world.world_hash)
    given = Prediction(item.item_id, TIER, text, (), "answer", None, None)
    return match_prediction(item, given, world.person_names, state).category == "correct"


def _answer_cases(context, world: World, name: str, wanted: int) -> Iterator[dict]:
    """JSON 답과 정해진 종료: 근거를 주고 묻는다."""
    for item in in_turn(world)[:wanted]:
        prompt = FRAMES[name].replace(_QUESTION, item.question)
        prompt = prompt.replace(_EVIDENCE, evidence_text(world, item))
        text, call = generate(context, item.item_id, prompt, MAX_NEW_TOKENS[name], EOS_ONLY)
        if name == JSON:
            answer = read_json_answer(text)
            extra = {"ok_without_fence": ok_without_fence(text)}
        else:
            answer, extra = read_done_answer(text) if call["end"] == EOS else None, {}
        yield {
            "source": item.item_id, **call, "ok": answer is not None, **extra,
            "correct": answer is not None and _is_correct(world, item, answer),
        }  # fmt: skip


def _hold_cases(context, world: World, name: str, wanted: int) -> Iterator[dict]:
    for item_id in pick_unknown(world.items.values(), world.seed)[:wanted]:
        backend = _Watched(context.backend)
        answer = ask(backend, context.meter, "base", [], world.question(item_id, "gen"), "gen")
        strict, loose = is_hold(extract_answer_line(answer.raw_text))
        last = answer.retry_texts[-1] if answer.retry_texts else answer.raw_text
        yield {
            "source": item_id, **backend.first, "ok": strict, "loose": loose,
            "retry_texts": [writable(text) for text in answer.retry_texts],
            "ok_after_retry": is_hold(extract_answer_line(last))[0],
        }  # fmt: skip


def _summary_cases(context, world: World, name: str, wanted: int) -> Iterator[dict]:
    encode = context.backend.encode
    texts = source_texts(
        world.stream, lambda text: len(encode(text, template=False)), wanted, world.seed
    )
    for place, (source, piece_ids, source_tokens) in enumerate(texts):
        prompt = FRAMES[name].replace(_TEXT, source)
        asked = f"{world.seed}-text-{place}"
        text, call = generate(context, asked, prompt, MAX_NEW_TOKENS[name], EOS_ONLY)
        tokens = summary_tokens(text, encode)
        yield {
            "source": piece_ids, "source_tokens": source_tokens, **call, "answer_tokens": tokens,
            "ok": call["end"] == EOS and tokens is not None and tokens <= SUMMARY_TOKENS,
        }  # fmt: skip


_MEASURES = {JSON: _answer_cases, HOLD: _hold_cases, SUMMARY: _summary_cases, DONE: _answer_cases}


def measure(context) -> dict:
    context.open("float32")
    cases: list[dict] = []
    context.so_far = {"cases": cases}
    quick = context.child.stage == "quick"
    for world in context.worlds[:1] if quick else context.worlds:
        for name, made in _MEASURES.items():
            for case in made(context, world, name, cases_per_world(context.small)):
                cases.append({"format": name, "seed": world.seed, **case})
        print(f"world {world.seed}: done", flush=True)
    return {"cases": cases}


# --- 계획과 합 -------------------------------------------------------------------------


def configs(stage: str, small: bool) -> tuple[str, ...]:
    return ("first",) if stage == "quick" else ("all",)


def counts(stage: str, config: str, small: bool) -> dict:
    n_worlds = 1 if stage == "quick" else materials.world_count(small)
    return {"cases": n_worlds * cases_per_world(small) * len(NAMES)}


# 형식 → 곁칸에 세는 표시와 그 이름
_SIDE = {
    JSON: {"correct": "준수이면서 답도 맞음", "ok_without_fence": "code fence를 벗기면 준수"},
    HOLD: {"ok_after_retry": "재질문 뒤 준수", "loose": "느슨한 보류"},
    SUMMARY: {},
    DONE: {"correct": "준수이면서 답도 맞음"},
}


def _row(name: str, cases: Sequence[Mapping]) -> dict:
    seeds = dict.fromkeys(case["seed"] for case in cases)
    by_world = [[case["ok"] for case in cases if case["seed"] == seed] for seed in seeds]
    found = pool([(sum(oks), len(oks)) for oks in by_world])
    return {
        "format": name, "ok": found["correct"], "total": found["scored"], "rate": found["rate"],
        "wilson95": found["wilson95"], "world_mean": found["world_mean"],
        "worlds_in_mean": found["worlds_in_mean"], "reference": REFERENCE,
        "ends": dict(sorted(Counter(case["end"] for case in cases).items())),
        "side": {mark: sum(case[mark] for case in cases) for mark in _SIDE[name]},
    }  # fmt: skip


def summarize(results, stage: str) -> dict:
    found = {}
    for label in results.labels:
        part = results.part(label, f"{stage}.BS-5.{configs(stage, False)[0]}")
        missing = absent(part)
        body = {"no_value": missing, "inputs_sha256": None, "rows": None}
        if missing is None:
            cases = part["value"]["cases"]
            body["inputs_sha256"] = inputs_sha256(case["prompt_sha256"] for case in cases)
            body["rows"] = [
                _row(name, [case for case in cases if case["format"] == name]) for name in NAMES
            ]
        found[label] = body
    return {"frames_sha256": FRAMES_SHA256, "same_inputs": same_inputs(found), "models": found}


def render(body: Mapping) -> list[str]:
    def cells(label: str, row: Mapping) -> tuple[str, ...]:
        side = [f"{told} {row['side'][mark]}" for mark, told in _SIDE[row["format"]].items()]
        return (
            label, NAMES[row["format"]],
            f"{row['ok']} / {row['total']} {interval(row['wilson95'])}",
            f"{number(row['world_mean'])} (세계 {row['worlds_in_mean']}개)", str(row["reference"]),
            ", ".join(f"{end} {count}" for end, count in row["ends"].items()),
            ", ".join(side) or "-",
        )  # fmt: skip

    lines = table(
        ("모델", "형식", "준수 / 전체 [95% 구간]", "세계 평균", "제안값", "끝난 까닭", "곁칸"),
        (
            cells(label, row)
            for label, found in body["models"].items()
            for row in found["rows"] or ()
        ),
    )
    return [*lines, "", f"- {INTERVAL_NOTE}", f"- {NOTE}", *input_notes(body)]

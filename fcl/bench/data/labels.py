"""조각의 정답 표지(docs/18 §3.9, data-spec §6.2). evaluator만 갖는다.

표지는 두 단위다.

- **schema 단위**(`schema_case`): data-spec §6.2의 의사코드를 문장마다 적용한다. 새 정보가 그
  context의 앞 `form_window`개 조각 안에 있고, F1이면 규칙표가 앞에 나온 context의 것과 다르고
  F2이면 상속 규칙이 아직 드러나지 않았을 때 form이다.
- **context 단위**(`context_case`): 새 context의 첫 조각은 form이다. 그 context의 앞 조각들과
  그 안에서 드러난 규칙으로 이미 정해지는 것뿐이면 assimilate, 값이 없으면 none, 그 밖은
  accommodate다. 다른 context에서 드러난 규칙은 세지 않는다.

문서는 문단마다 계산하고 조각의 값은 가장 높은 것이다. 창(`FORM_WINDOWS`)은 관측 3조각, 문서 한
건이다. §6.2의 3은 하루치 관측 조각의 수이고, 문서 한 건은 그런 조각 셋보다 많은 것(명단과
규칙 전부)을 담는다. 문서에도 3을 쓰면 한 context의 문서가 거의 모두 form이 된다. 손으로 유도한
계약의 예시(ex-f1의 d3은 accommodate)도 이 읽기와 맞는다.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence

from fcl.bench.data.replay import WorldState
from fcl.contracts import files, vocab

FORM_WINDOWS: Mapping[str, int] = {"obs": 3, "doc": 1}

Part = tuple[str, Sequence[str]]  # 문단 하나: (context id, 문장 id들). 관측 조각은 하나뿐이다

_REVISIONS = {
    "REV-BIND": "revise(bind)",
    "REV-CELL": "revise(cell)",
    "REV-EDGE": "revise(edge)",
    "REV-OWN": "revise(own)",
}
# 이미 정해진 것이어도 종류로 부르는 문장
_BY_KIND = {"DERIVED": "derived", "ANTI": "anti", "ALIAS": "alias", "NEUTRAL": "neutral"}


def statement_delta(statement: Mapping, state: WorldState) -> str:
    """문장이 더하는 것(vocab.DELTAS). `state`는 이 문장 바로 앞의 상태다."""
    kind, slots = statement["kind"], statement["slots"]
    if kind in _BY_KIND:
        return _BY_KIND[kind]
    if state.entails(statement):
        return "restate"
    if kind in _REVISIONS:
        return _REVISIONS[kind]
    if kind in ("CELL", "INST"):
        known = state.fact("cell", slots["place"], slots["role"], slots["verb"]) is not None
        return "new_fact" if known else "new_cell"  # 칸은 알지만 그 사람의 직책이 새것
    return "new_fact"


def proper_nouns(text: str, names: Iterable[str]) -> list[str]:
    """글에 나오는 이름(`names`는 장소, 사람, 사물). 처음 나온 순서다."""
    known = set(names)
    return [word for word in dict.fromkeys(re.findall(r"[A-Za-z]+", text)) if word in known]


def label_pieces(
    world: Mapping,
    rendering: str,
    pieces: Sequence[files.Piece],
    parts: Sequence[Sequence[Part]],
    *,
    form_window: int | None = None,
) -> list[dict]:
    """한 렌더링의 조각 열의 표지(`oracle/pieces.jsonl`의 레코드).

    `world`는 계약의 world.json 레코드, `parts`는 조각마다의 문단이다. 조각은 투입 순서다.
    `form_window`를 주지 않으면 `FORM_WINDOWS`의 값이다(2와 4의 민감도를 낼 때만 준다).
    """
    window = FORM_WINDOWS[rendering] if form_window is None else form_window
    contexts = {context["context"]: context for context in world["contexts"]}
    statements = {statement["stmt"]: statement for statement in world["statements"]}
    names = files.world_names(world)
    known_names = {name for kind in ("place", "person", "thing") for name in names[kind]}

    everything = WorldState()  # schema 단위
    inside = {context: WorldState() for context in contexts}  # context 단위
    seen: Counter[str] = Counter()  # context → 지금까지의 문단 수
    copied: dict[str, bool] = {}  # context → 규칙표가 앞에 나온 context의 것과 같은가
    previous: str | None = None

    def label_part(context_id: str, stmts: Sequence[str]) -> dict:
        nonlocal previous
        context = contexts[context_id]
        if previous is None:
            boundary = "open"
        elif context_id == previous:
            boundary = "none"
        else:
            boundary = "return" if seen[context_id] else "switch"
        if not seen[context_id]:
            copied[context_id] = any(
                contexts[other]["schema"] == context["schema"] for other in seen
            )
        previous = context_id
        seen[context_id] += 1

        own = inside[context_id]
        schema_cases, context_cases, deltas = ["none"], ["none"], {}
        for stmt in stmts:
            statement = statements[stmt]
            deltas[statement_delta(statement, everything)] = None
            if statement["kind"] != "NEUTRAL":
                if everything.entails(statement):
                    schema_cases.append("assimilate")
                else:
                    ready = (
                        copied[context_id]
                        if context["family"] == "F1"
                        else everything.rule_revealed
                    )
                    forming = not ready and seen[context_id] <= window
                    schema_cases.append("form" if forming else "accommodate")
                context_cases.append("assimilate" if own.entails(statement) else "accommodate")
            everything.apply(statement)
            own.apply(statement)
        if seen[context_id] == 1:
            context_cases = ["form"]
        return {
            "context": context_id,
            "schema": context["schema"],
            "family": context["family"],
            "stmts": list(stmts),
            "schema_case": vocab.highest_case(schema_cases),
            "context_case": vocab.highest_case(context_cases),
            "delta": list(deltas),
            "boundary": boundary,
        }

    labels = []
    for piece, piece_parts in zip(pieces, parts, strict=True):
        paragraphs = [label_part(context, stmts) for context, stmts in piece_parts]
        if rendering == "obs":
            (label,) = paragraphs
        else:
            label = {**_merge(paragraphs), "paragraphs": paragraphs}
        record = {
            "piece_id": piece.piece_id,
            "rendering": rendering,
            **label,
            "session_aligned": label["boundary"] != "none" and piece.seq == 1,
            "proper_nouns": proper_nouns(piece.text, known_names),
            "cue_hard": False,  # 이름 단서를 지운 조각은 P0에 없다
        }
        labels.append(files.normalize_piece_label(record))
    return labels


def _merge(paragraphs: Sequence[Mapping]) -> dict:
    """문단들에서 문서 조각의 값을 낸다(`files.normalize_piece_label`의 규칙)."""

    def same(field: str) -> str | None:
        values = {part[field] for part in paragraphs}
        return values.pop() if len(values) == 1 else None

    return {
        **{field: same(field) for field in ("context", "schema", "family")},
        "stmts": [stmt for part in paragraphs for stmt in part["stmts"]],
        **{
            case: vocab.highest_case(part[case] for part in paragraphs)
            for case in ("schema_case", "context_case")
        },
        "delta": list(dict.fromkeys(delta for part in paragraphs for delta in part["delta"])),
        "boundary": next(
            (part["boundary"] for part in paragraphs if part["boundary"] != "none"), "none"
        ),
    }

"""이름과 선택지의 검사 둘, 투입의 끝, 세계의 글의 L4, 판정하지 않는 값들.

보고용 baseline 둘(docs/18 §3.9)은 학습자가 볼 수 있는 것만으로 표지를 얼마나 맞히는가다.

- `new-name-rule`: 처음 나온 장소 이름이 있는 조각이면 form, 아니면 accommodate라고 맞힌 정확도.
  0.8 이상이면 표지가 이름만으로 읽힌다는 경고다
- `session-start-as-switch`: 세션의 첫 조각을 전환(switch, return)이라고 본 정밀도와 재현율
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping
from itertools import combinations
from statistics import mean, median

from fcl.bench.audit import split_text
from fcl.bench.audit.grounds import Finder, NoGround
from fcl.bench.audit.load import AuditWorld
from fcl.bench.audit.report import REPORT, Check, not_run, report, zero
from fcl.bench.data.names import NEAR_DISTANCE, check_near_pair, check_options, edit_distance
from fcl.bench.data.replay import question_forms
from fcl.contracts import vocab

NEW_NAME_WARNING = 0.8  # docs/18 §3.9의 경고선([자리표시자])
_WORDS = re.compile(r"[A-Za-z]+")


# --- 0건이어야 하는 것 -----------------------------------------------------------------


def check_near_names(world: AuditWorld, counter) -> Check:
    """검사 5: 철자가 가까운 두 사람은 서로 다른 context에 있고 쌍의 조건을 지킨다.

    가까운 쌍이 하나도 없으면 견준 것이 없다. 생성기는 세계마다 가까운 이름을 넣으므로 생성한 세계에서는
    어긋남이고, 손으로 만든 예시 세계는 원래 없을 수 있어 돌지 않은 것이다.
    """
    criterion = (
        "0 near name pairs in one context or outside the pair rule (check 5); at least one pair"
    )
    homes: dict[str, set[str]] = {}
    for statement in world.world["statements"]:
        kinds = vocab.STATEMENT_KINDS[statement["kind"]].slots
        for slot, spec in kinds.items():
            if spec.type == "person" and statement["slots"][slot] is not None:
                homes.setdefault(statement["slots"][slot], set()).add(statement["context"])
    found, pairs = [], 0
    for first, second in combinations(sorted(homes), 2):
        if abs(len(first) - len(second)) > NEAR_DISTANCE[1]:
            continue
        if edit_distance(first, second) > NEAR_DISTANCE[1]:
            continue
        pairs += 1
        if shared := homes[first] & homes[second]:
            found.append(f"{first} and {second} are both in {sorted(map(str, shared))}")
        elif not check_near_pair(first, second, counter):
            found.append(f"{first} and {second} do not keep the rule of a near pair")
    if not pairs:
        reason = "the world has no pair of near names"
        if world.example:
            return not_run("near-names", reason, criterion)
        found.append(reason)
    return zero("near-names", criterion, found, {"pairs": pairs})


def check_option_lengths(world: AuditWorld, counter) -> Check:
    """L11(검사 6): 값 선택지 넷의 글자 수 차 2 이하, token 수 차 1 이하."""
    found = [
        f"{item.item_id}: {list(item.options[:-1])}"
        for item in world.items if not check_options(item.options[:-1], counter)
    ]  # fmt: skip
    kept = 1 - len(found) / len(world.items) if world.items else None
    return zero(
        "L11", "0 items whose four value options differ by over 2 characters or 1 token (check 6)",
        found, {"kept": kept},
    )  # fmt: skip


def check_cuts(world: AuditWorld, counter) -> Check:
    """칸이 목표 token을 넘지 않는 가장 큰 조각 수인가. 다른 tokenizer로는 재지 못한다.

    재지 못한 것은 종료 코드에 드러난다. 손으로 만든 예시 세계는 tokenizer로 나눈 칸이 아니라 원래 잴
    수 없다.
    """
    criterion = "0 cells that are not the longest prefix within their tokens"
    recorded = world.manifest["tokenizer"]
    if recorded is None and not world.example:
        return zero("cuts", criterion, ["the manifest does not name the tokenizer of the cells"])
    if recorded is None or recorded["sha256"] != counter.sha256:
        reason = "the world was not cut with this tokenizer"
        return not_run("cuts", reason, criterion, required=not world.example)
    found = []
    for rendering, stream in world.streams.items():
        for tier, count in stream.counts.items():
            target = vocab.TIER_TOKENS[tier]
            tokens = counter.count(stream_text(world, rendering, count))
            if tokens > target:
                found.append(f"{rendering}/{tier}: {tokens} tokens, over {target}")
            elif count < len(stream.pieces):
                more = counter.count(stream_text(world, rendering, count + 1))
                if more <= target:
                    found.append(f"{rendering}/{tier}: one more piece still fits")
    return zero("cuts", criterion, found)


def stream_text(world: AuditWorld, rendering: str, count: int) -> str:
    return "\n".join(piece.text for piece in world.streams[rendering].pieces[:count])


def _slotted(texts: Iterable[str], words: Mapping[str, None]) -> list[str]:
    """글에서 이름과 값을 slot으로 바꾼 문장들."""
    found = {}
    for text in texts:
        for sentence in re.split(r"(?<=[.?!])\s+|\n", text):
            found[
                _WORDS.sub(lambda m: "{slot}" if m[0].lower() in words else m[0], sentence)
            ] = None
    return list(found)


def check_world_templates(world: AuditWorld) -> Check:
    """L4를 세계의 글에서: 질문과 투입 문장이 이름과 값을 빼고 같이 갖는 4-gram.

    손으로 만든 예시 세계는 질문 틀이 투입 틀에서 나왔으므로 값만 낸다.
    """
    slots = {form for forms in vocab.VALUE_FORMS.values() for form in forms} | set(vocab.SITES)
    slots |= {name.lower() for kind in ("person", "place", "thing") for name in world.names[kind]}
    slots |= {stem + end for stem in world.names["verb"] for end in ("", "ed", "s")}
    for basis in (world.basis or {}).values():
        slots |= {value.lower() for value in basis.slots.values()}
    words = dict.fromkeys(slots)
    questions = _slotted((item.question for item in world.items), words)
    texts = (piece.text for stream in world.streams.values() for piece in stream.pieces)
    shared = split_text.shared_ngrams(questions, _slotted(texts, words))
    found = [f"{' '.join(gram.gram)}: {gram.question}" for gram in shared]
    check = zero("L4", "0 4-grams shared by the questions and the stream of the world", found)
    if not world.example:
        return check
    return Check(
        check.name, check.value, "reported for a hand-made example, not judged", REPORT,
        findings=check.findings,
    )  # fmt: skip


# --- 보고용 값 ------------------------------------------------------------------------



def new_name_rule(world: AuditWorld) -> dict:
    """처음 나온 장소 이름만 보고 맞힌 표지의 정확도(렌더링과 표지의 단위마다)."""
    places, found = frozenset(world.names["place"]), {}
    for rendering, stream in world.streams.items():
        seen: set[str] = set()
        hits: Counter[str] = Counter()
        for piece, label in zip(stream.pieces, stream.labels, strict=True):
            here = places.intersection(_WORDS.findall(piece.text))
            guess = "form" if here - seen else "accommodate"
            seen |= here
            hits.update(unit for unit in ("schema_case", "context_case") if label[unit] == guess)
        rates = {
            unit: round(hits[unit] / len(stream.pieces), 4)
            for unit in ("schema_case", "context_case")
        }
        found[rendering] = {**rates, "warning": max(rates.values()) >= NEW_NAME_WARNING}
    return found


def session_starts(world: AuditWorld) -> dict:
    """세션의 첫 조각(맨 앞 조각은 뺀다)을 전환이라고 본 정밀도와 재현율."""
    found = {}
    for rendering, stream in world.streams.items():
        rows = [
            (piece.seq == 1, label["boundary"] in ("switch", "return"))
            for piece, label in zip(stream.pieces, stream.labels, strict=True)
        ][1:]
        hits = sum(start and switch for start, switch in rows)
        starts, switches = (sum(row[i] for row in rows) for i in (0, 1))
        found[rendering] = {
            "starts": starts, "switches": switches,
            "precision": round(hits / starts, 4) if starts else None,
            "recall": round(hits / switches, 4) if switches else None,
        }  # fmt: skip
    return found


def label_distribution(world: AuditWorld) -> dict:
    """조각 표지의 비율."""
    return {
        rendering: {
            unit: {
                case: round(sum(label[unit] == case for label in stream.labels)
                            / len(stream.labels), 4)
                for case in vocab.CASES
            }
            for unit in ("schema_case", "context_case")
        }
        for rendering, stream in world.streams.items()
    }  # fmt: skip


def piece_lengths(world: AuditWorld, counter) -> dict:
    """조각의 token 수와 문장 수."""
    found = {}
    for rendering, stream in world.streams.items():
        tokens = [counter.count(piece.text) for piece in stream.pieces]
        inside = [len(label["stmts"]) for label in stream.labels]
        found[rendering] = {
            "pieces": len(tokens),
            "tokens": {"min": min(tokens), "median": median(tokens),
                       "mean": round(mean(tokens), 2), "max": max(tokens)},
            "statements": {"min": min(inside), "median": median(inside),
                           "mean": round(mean(inside), 2), "max": max(inside)},
        }  # fmt: skip
    return found


def evidence_density(world: AuditWorld) -> dict:
    """칸마다: 유효 문항이 필요로 하는 서로 다른 문장이 그 칸의 문장 가운데 차지하는 비율."""
    finder = Finder(world)
    found = {}
    for rendering, stream in world.streams.items():
        needed = {}
        for item in world.items:
            try:
                ground = finder.find(rendering, item, world.basis[item.item_id])
            except NoGround:  # needs 점검이 이미 어긋남으로 센다
                continue
            needed[item.item_id] = set(ground.needs)
        for tier, count in stream.counts.items():
            shown = {stmt for stmts in stream.inside[:count] for stmt in stmts}
            asked = [stmts for stmts in needed.values() if stmts and stmts <= shown]
            used = set().union(*asked)
            found[f"{rendering}/{tier}"] = {
                "statements": len(shown), "needed": len(used),
                "density": round(len(used) / len(shown), 4),
            }  # fmt: skip
    return found


def reported_values(world: AuditWorld, counter) -> list[Check]:
    checks = [
        report(
            "new-name-rule", new_name_rule(world),
            f"reported: {NEW_NAME_WARNING} or more is a warning, not a failure",
        ),
        report("session-start-as-switch", session_starts(world)),
        report("label-distribution", label_distribution(world)),
        report("piece-lengths", piece_lengths(world, counter)),
    ]  # fmt: skip
    if world.basis is not None:
        checks.append(report("evidence-density", evidence_density(world)))
    return checks


def new_names(world: AuditWorld) -> set[str]:
    """질문에만 나오는 이름."""
    known = {name for names in world.names.values() for name in names}
    found = set()
    for basis in (world.basis or {}).values():
        kinds = question_forms(**basis.query)[0].slots
        found |= {
            name for slot, name in basis.slots.items()
            if kinds[slot] in ("person", "place", "thing", "verb")
        }  # fmt: skip
    return found - known

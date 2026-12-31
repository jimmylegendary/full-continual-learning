"""세계를 폴더로 쓴다: learner, oracle, token 수, 감사 기록, manifest.

`generate`는 세계를 메모리에서 다 만든 뒤에만 폴더를 만든다. 있는 폴더는 덮어쓰지 않는다.
`oracle/`은 소유자만 읽는 폴더(0700)다. manifest는 맨 뒤에 쓰므로 manifest가 없는 폴더는 쓰다가
멈춘 것이다. 다 쓴 뒤 계약의 `validate_world_dir`로 확인한다.

`audit`는 생성기의 자체 검사 결과다: 할당과 실제 개수(문서 렌더링의 것도), 문항의 분포, 칸의
길이, 시간선, 표지의 분포, 버린 것의 수와 이유. 누수 점검 전체는 다른 단위의 일이다.
"""

from __future__ import annotations

import dataclasses
import os
from collections import Counter
from collections.abc import Iterable, Mapping
from pathlib import Path

from fcl.bench.data import labels, replay
from fcl.bench.data.assemble import World, build_world
from fcl.bench.data.basis import write_item_basis
from fcl.bench.data.family_f1 import hole_of
from fcl.bench.data.hooks import WorldHook, check_extra_path
from fcl.bench.data.planner import WorldParams
from fcl.bench.data.splits import SplitMaterials, check_seed
from fcl.bench.data.timeline import aligned_share, boundaries
from fcl.bench.data.tokens import TokenCounter
from fcl.contracts import files, vocab
from fcl.contracts.files import Question

GENERATOR_VERSION = "fcl-world-1.2"
# schema 단위 표지의 목표 범위(docs/18 §3.9, 조각 기준)
LABEL_TARGETS: Mapping[str, tuple[float, float]] = {
    "form": (0.10, 0.20),
    "accommodate": (0.50, 0.65),
    "assimilate": (0.12, 0.25),
    "none": (0.05, 0.10),
}


class WorldFolderError(RuntimeError):
    """세계의 출력 조건이나 파일 계약이 맞지 않는다."""


def check_new_folder(out: str | os.PathLike) -> Path:
    """아직 없는 경로여야 한다. 읽을 수 없는 경로는 없는 것으로 보지 않는다(OSError)."""
    out = Path(out)
    try:
        out.lstat()
    except FileNotFoundError:
        return out
    raise WorldFolderError("the output folder already exists")


def generate(
    materials: SplitMaterials,
    seed: int,
    counter: TokenCounter,
    out: str | os.PathLike,
    *,
    params: WorldParams | None = None,
    hook: WorldHook | None = None,
    seal_index: int | None = None,
) -> str:
    """세계 하나를 만들어 `out`에 쓰고 세계 hash를 돌려준다. sealed면 `seal_index`를 준다."""
    out = check_new_folder(out)
    world = build_world(materials, seed, counter, params=params, hook=hook)
    return write_world(world, counter, out, seal_index=seal_index)


def write_world(
    world: World,
    counter: TokenCounter,
    out: str | os.PathLike,
    *,
    seal_index: int | None = None,
) -> str:
    """만든 세계를 새 폴더 `out`에 쓴다. 훅이 더하는 파일은 세계를 만든 훅(`world.hook`)의 것이다."""
    out = check_new_folder(out)
    tokenizer = counter.record()
    if tokenizer != world.tokenizer:
        raise WorldFolderError(f"world tokenizer {world.tokenizer!r} differs from writer tokenizer {tokenizer!r}")
    extra = {}
    if type(world.hook) is not WorldHook:
        extra = {
            check_extra_path(name): data
            for name, data in world.hook.extra_files(world._for_hook()).items()
        }

    out.mkdir(parents=True)
    (out / "learner").mkdir()
    (out / "oracle").mkdir()
    (out / "oracle").chmod(0o700)
    records = [item.record for item in world.items]
    for rendering, name in files.STREAM_FILES.items():
        files.write_stream(out / name, [piece.piece for piece in world.pieces[rendering]])
    questions = [Question(record.item_id, record.question, record.options) for record in records]
    for mode, name in files.QUESTION_FILES.items():
        files.write_questions(out / name, questions, mode)
    files.write_cuts(
        out / files.CUTS_FILE,
        {
            rendering: {
                tier: {
                    "pieces": cut.pieces,
                    "item_ids": list(files.cell_item_ids(records, rendering, tier)),
                }
                for tier, cut in cuts.items()
            }
            for rendering, cuts in world.cuts.items()
        },
    )
    files.write_world(out / files.WORLD_FILE, world.record)
    files.write_piece_labels(
        out / files.PIECES_FILE,
        [piece.label for rendering in vocab.RENDERINGS for piece in world.pieces[rendering]],
    )
    files.write_items(out / files.ITEMS_FILE, records)
    write_item_basis(out, [item.basis for item in world.items])
    for item in world.items:
        files.write_oracle_ctx(out, item.oracle_ctx)
    files.write_audit(out / files.AUDIT_FILE, audit(world))
    for name, data in extra.items():
        path = out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    files.write_token_counts(
        out, tokenizer_id=tokenizer["id"], tokenizer_sha256=tokenizer["sha256"],
        pieces={
            piece.piece.piece_id: counter.count(piece.text)
            for pieces in world.pieces.values()
            for piece in pieces
        },
    )  # fmt: skip
    seal = None
    if world.split == "sealed":
        seal = {"manifest_sha256": world.materials.seal_sha256, "index": seal_index}
    digest = files.write_world_manifest(
        out, world_id=world.world_id, generator_version=GENERATOR_VERSION, seed=world.seed,
        split=world.split, parameters=parameters(world), tokenizer=tokenizer, seal=seal,
    )  # fmt: skip
    if violations := files.validate_world_dir(out):
        raise WorldFolderError(f"the written world breaks its contract: {violations[:5]}")
    return digest


def parameters(world: World) -> dict:
    """world_manifest의 parameters. `seed_range`는 seed가 든 대역의 이름이다(sealed는 null)."""
    return {
        "seed_range": None if world.split == "sealed" else check_seed(world.split, world.seed),
        "layout": world.layout,
        "form_window": dict(labels.FORM_WINDOWS),
        "alias_rate": 0,
        "rule_visibility": {"obs": "induced", "doc": "stated"},
        "cut_pieces": {
            rendering: {tier: cut.pieces for tier, cut in cuts.items()}
            for rendering, cuts in world.cuts.items()
        },
        "world": dataclasses.asdict(world.params),
    }


# --- 감사 기록 -------------------------------------------------------------------------


def _count(values: Iterable) -> dict[str, int]:
    """{값: 수}. JSON의 key는 글자라서 글자로 바꾼다."""
    count = Counter(str(value) for value in values)
    return {key: count[key] for key in sorted(count)}


def _nested(pairs: Iterable[tuple[object, object]]) -> dict[str, dict[str, int]]:
    """(바깥 key, 안쪽 key)의 열을 {바깥: {안쪽: 수}}로 센다."""
    groups: dict[str, list] = {}
    for outer, inner in pairs:
        groups.setdefault(str(outer), []).append(inner)
    return {outer: _count(groups[outer]) for outer in sorted(groups)}


def _shares(count: Mapping[str, int]) -> dict[str, float]:
    total = sum(count.values())
    return {key: round(value / total, 4) for key, value in count.items()}


def audit(world: World) -> dict:
    """생성기의 자체 검사 결과(oracle/audit.json)."""
    return {
        "generator_version": GENERATOR_VERSION,
        "quota": _audit_quota(world),
        "plan": _audit_plan(world),
        "items": _audit_items(world),
        "rule_examples": _audit_rule(world),
        "cuts": {
            rendering: {
                tier: {
                    "pieces": cut.pieces,
                    "tokens": cut.tokens,
                    "tokens_with_next_piece": cut.next_tokens,
                    "target": vocab.TIER_TOKENS[tier],
                }
                for tier, cut in cuts.items()
            }
            for rendering, cuts in world.cuts.items()
        },
        "lengths": _audit_lengths(world),
        "timeline": _audit_timeline(world),
        "labels": {rendering: _audit_labels(world, rendering) for rendering in vocab.RENDERINGS},
        "names": _audit_names(world),
        "dropped": {
            "worlds": list(world.trace["failures"]),
            "houses": dict(sorted(world.trace["redrawn"].items())),
            "questions": {
                subtype: {
                    reason: number
                    for (name, reason), number in sorted(world.trace["dropped"].items())
                    if name == subtype
                }
                for subtype in sorted({name for name, _ in world.trace["dropped"]})
            },
        },
    }


def _audit_quota(world: World) -> dict:
    """칸마다의 문항 수와, band마다 유형과 family의 수. 문서의 band는 문서의 칸에서 다시 센다."""
    records = [item.record for item in world.items]
    found = {}
    for rendering in vocab.RENDERINGS:
        bands = {}
        for band, tier in enumerate(vocab.TIERS):
            mine = [
                item.record for item in world.items if item.checked.tiers[rendering][0] == tier
            ]
            bands[str(band)] = _nested((record.type, record.family) for record in mine)
        found[rendering] = {
            "cells": {
                tier: len(files.cell_item_ids(records, rendering, tier)) for tier in vocab.TIERS
            },
            "bands": bands,
        }
    return found


def _audit_plan(world: World) -> dict:
    """정해 둔 것 넷의 실제 분포."""
    plans, records = world.trace["plans"], [item.record for item in world.items]
    used = {context["context"] for context in world.record["contexts"]}
    halls = [plan for plan in plans if plan.latent.family == "F1" and plan.context in used]
    holes = [plan for plan in halls if hole_of(plan.latent)]
    kinds = Counter(s["kind"] for s in world.record["statements"])
    revisions = {kind: number for kind, number in sorted(kinds.items()) if kind[:4] == "REV-"}
    modes = _count(
        s["slots"]["mode"] for s in world.record["statements"] if s["kind"] == "REV-BIND"
    )
    return {
        "transfer": _nested((r.band, r.subtype) for r in records if r.type == "transfer"),
        "unknown": _nested((r.band, r.subtype) for r in records if r.type == "unknown"),
        "core_case_q": _count(
            f"{r.case_q}/{'answerable' if r.answerable else 'unanswerable'}"
            for r in records
            if r.band == 0
        ),
        "holes": {
            "assigned": sum(isinstance(p.recipe.hole, bool) and p.recipe.hole for p in holes),
            "drawn": sum(p.recipe.hole is None for p in holes),
            "contexts_left_to_chance": sum(p.recipe.hole is None for p in halls),
        },
        "revisions": {
            "statements": revisions,
            "shares": _shares(revisions),
            "bind_modes": modes,
            "bind_mode_shares": _shares(modes),
            "anti_statements": kinds["ANTI"],
        },
        "contexts": _count(context["family"] for context in world.record["contexts"]),
    }


def _audit_items(world: World) -> dict:
    records = [item.record for item in world.items]
    revise = [record for record in records if record.type == "revise"]
    recalled = sum(bool(record.anti_stmts) for record in revise)
    evidence = Counter(stmt for item in world.items for stmt in item.checked.own)
    twice = [
        item.record.item_id
        for item in world.items
        if len(world.trace["reader"].asked_revisions(item.checked)) > 1
    ]
    density = {}
    for rendering, cuts in world.cuts.items():
        for tier, cut in cuts.items():
            cell = files.cell_key(rendering, tier)
            inside = [
                s["stmt"]
                for piece in world.pieces[rendering][: cut.pieces]
                for s in piece.draft.statements
            ]
            needed = {
                stmt
                for item in world.items
                if cell in item.record.valid_cells
                for stmt in item.checked.evidence[rendering]
            }
            density[cell] = round(len(needed) / len(set(inside)), 4)
    return {
        "subtypes": _nested((r.band, r.subtype) for r in records),
        "positions": _nested((r.band, r.position_bin) for r in records if r.position_bin),
        "gaps": _nested((r.type, r.gap_class) for r in records if r.gap_class),
        "hops": _nested((r.type, r.hops) for r in records if r.answerable),
        "n_sim": _count(r.n_sim for r in records if r.n_sim is not None),
        "revise_with_anti": recalled,
        "revise_with_anti_share": round(recalled / len(revise), 4),
        "revised_twice": sorted(twice),
        "option_types": _count(
            kind for record in records for kind in record.option_types if kind != "hold"
        ),
        "neutral_absent": _count(r.subtype for r in records if r.neutral_absent),
        "evidence_density": density,
        "evidence_used_twice_share": round(
            sum(number > 1 for number in evidence.values()) / len(evidence), 4
        ),
    }


def _audit_rule(world: World) -> dict:
    """상속 규칙의 증거: 자기 badge가 없는 구성원의 파생 값."""
    axis = world.trace["reader"].obs
    state, inheriting, first = replay.WorldState(), set(), None
    for index, stmt in enumerate(axis.order):
        statement = axis.statements[stmt]
        if statement["kind"] == "DERIVED":
            person = statement["slots"]["person"]
            if state.value("own", person) is None:
                inheriting.add(person)
        state.apply(statement)
        if first is None and state.rule_revealed:
            first = index
    return {
        "members_shown_inheriting": len(inheriting),
        "needed": replay.RULE_EXAMPLES,
        # 확률로 뽑은 파생 값이 모자라 채운 수. 규칙을 드러내는 첫 집만 채우므로 뒤의 집은 0이다
        "filled": {
            "first_house": world.trace["plans"][0].filled,
            "later_houses": sum(plan.filled for plan in world.trace["plans"][1:]),
        },
        "revealed_at_statement": first,
        "revealed_in_piece": None if first is None else axis.first[axis.order[first]],
        "items_using_the_first_evidence": sum(
            set(state.rule_source()) <= set(item.checked.evidence["obs"]) for item in world.items
        ),
    }


def _audit_lengths(world: World) -> dict:
    found = {}
    for rendering, pieces in world.pieces.items():
        sentences = [len(piece.draft.statements) for piece in pieces]
        tokens = list(world.cuts[rendering].values())[-1].tokens
        found[rendering] = {
            "pieces": len(pieces),
            "tokens": tokens,
            "tokens_per_piece": round(tokens / len(pieces), 2),
            "sentences_per_piece": round(sum(sentences) / len(pieces), 3),
            "sentences": _count(sentences),
        }
    mixed = sum(len(piece.draft.contexts) > 1 for piece in world.pieces["doc"])
    found["doc"]["mixed_share"] = round(mixed / len(world.pieces["doc"]), 4)
    return found


def _audit_timeline(world: World) -> dict:
    count = len(world.pieces["obs"])
    visits = [
        {**visit, "last": min(visit["last"], count - 1)}
        for visit in world.trace["visits"]
        if visit["first"] < count
    ]
    ended: dict[str, int] = {}
    gaps = []
    for visit in visits:
        if visit["context"] in ended:
            gaps.append(visit["first"] - ended[visit["context"]] - 1)
        ended[visit["context"]] = visit["last"]
    sessions = {}
    for rendering, found in world.trace["sessions"].items():
        turns = boundaries([piece.draft.contexts for piece in world.pieces[rendering]])
        sessions[rendering] = {
            "count": len(found["sizes"]),
            "sizes": _count(found["sizes"]),
            "last_size": found["sizes"][-1],
            "redraws": found["redraws"],
            "context_changes": sum(turns),
            "aligned_share": round(aligned_share(found["sizes"], turns), 4),
        }
    return {
        "layout": world.layout,
        "visits": visits,
        "returning_contexts": len(gaps),
        "returning_share": round(len(gaps) / len(ended), 4),
        "return_gaps": sorted(gaps),
        "sessions": sessions,
        "last_day": {key: pieces[-1].draft.day for key, pieces in world.pieces.items()},
    }


def _audit_labels(world: World, rendering: str) -> dict:
    pieces = world.pieces[rendering]
    schema = _count(piece.label["schema_case"] for piece in pieces)
    shares = {case: round(schema.get(case, 0) / len(pieces), 4) for case in vocab.CASES}
    halls = {c["context"] for c in world.record["contexts"] if c["family"] == "F1"}
    iso = {plan.context for plan in world.trace["plans"] if plan.latent.iso_of}
    window = labels.FORM_WINDOWS[rendering]
    causes = {
        "form": f"{len(halls)} F1 contexts open ({len(halls & iso)} copy an earlier table), and "
        f"up to {window} pieces of each form a schema",
        "accommodate": "pieces with a new fact or a revision outside the forming window",
        "assimilate": "pieces that only repeat a case, show a badge that is already settled, or "
        "recall an old value",
        "none": "pieces of neutral sentences only",
    }
    if rendering == "doc":
        causes = {
            case: f"{cause}; one document holds up to {world.params.doc_events} events and takes "
            "the highest label of its sentences"
            for case, cause in causes.items()
        }
    outside = {
        case: {"share": shares[case], "target": list(target), "cause": causes[case]}
        for case, target in LABEL_TARGETS.items()
        if not target[0] <= shares[case] <= target[1]
    }
    return {
        "schema": {"count": schema, "shares": shares, "outside_target": outside},
        "context": {
            "count": (context := _count(piece.label["context_case"] for piece in pieces)),
            "shares": _shares(context),
        },
        "boundaries": _count(piece.label["boundary"] for piece in pieces),
        "cue_hard": sum(piece.label["cue_hard"] for piece in pieces),
    }


def _audit_names(world: World) -> dict:
    used = files.world_names(world.record)
    pairs = [
        pair
        for plan in world.trace["plans"]
        for pair in plan.latent.near
        if set(pair) <= set(used["person"])
    ]
    return {
        "made": {kind: len(names) for kind, names in world.names.items()},
        "in_stream": {kind: len(names) for kind, names in used.items()},
        "near_pairs": len(pairs),
        "near_share": round(2 * len(pairs) / len(used["person"]), 4),
        "rejected": {
            f"{kind}/{reason}": number
            for (kind, reason), number in sorted(world.trace["rejected_names"].items())
        },
    }

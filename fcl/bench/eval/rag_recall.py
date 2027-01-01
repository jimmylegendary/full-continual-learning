"""Measure lexical retrieval coverage from independently replayed evidence."""

from __future__ import annotations

import argparse
import json
from collections.abc import Mapping, Sequence
from pathlib import Path

from fcl.bench.arms.rag import BM25Index, K
from fcl.bench.audit.load import AuditWorld, load_world
from fcl.bench.data.basis import ItemBasis, read_item_basis
from fcl.bench.data.identify import evidence_pieces
from fcl.bench.data.replay import ReplayError, resolve
from fcl.bench.eval import oracle_input
from fcl.contracts import files, vocab
from fcl.contracts.adapter import SourcePiece
from fcl.contracts.errors import FormatError


def _rate(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def _metric(numerator: int, denominator: int) -> dict:
    return {
        "numerator": numerator,
        "denominator": denominator,
        "recall_at_8": _rate(numerator, denominator),
    }


def _source_pieces(rendering: str, pieces: Sequence[files.Piece]) -> tuple[SourcePiece, ...]:
    return tuple(
        SourcePiece.from_payload(
            {
                "kind": rendering,
                "text": piece.text,
                "session": piece.session,
                "seq": piece.seq,
                "piece_id": piece.piece_id,
            }
        )
        for piece in pieces
    )


def _basis_for(items: Sequence[ItemBasis], world: AuditWorld) -> dict[str, ItemBasis]:
    result = {row.item_id: row for row in items}
    if len(result) != len(items) or set(result) != {item.item_id for item in world.items}:
        raise FormatError("the question basis and world item sets differ")
    for item in world.items:
        query = result[item.item_id]
        if (query.subtype, query.value_domain) != (item.subtype, item.value_domain):
            raise FormatError("the question basis differs from the world item")
        if any(value not in item.question for value in query.slots.values()):
            raise FormatError("the question does not name its basis")
    return result


def _replayed_piece_ids(
    inside: Sequence[tuple[str, Sequence[str]]], statements: Sequence[str]
) -> tuple[str, ...]:
    try:
        return evidence_pieces(statements, inside)
    except ValueError:
        raise FormatError("replayed evidence is outside its rendering and tier") from None


def _covered(evidence_ids: Sequence[str], selected_ids: set[str]) -> bool:
    return bool(evidence_ids) and set(evidence_ids) <= selected_ids


def _with_superseded_covered(
    current_ids: Sequence[str], superseded_ids: Sequence[str], selected_ids: set[str]
) -> bool:
    return _covered((*current_ids, *superseded_ids), selected_ids)


def evaluate(
    root: Path,
    manifest: Mapping,
    *,
    renderings: Sequence[str] = vocab.RENDERINGS,
    tiers: Sequence[str] = vocab.TIERS,
) -> dict:
    """Replay each requested cell and report all-piece recall for answerable items."""
    if (
        not renderings
        or len(renderings) != len(set(renderings))
        or set(renderings) - set(vocab.RENDERINGS)
    ):
        raise FormatError("renderings must be distinct known values")
    if not tiers or len(tiers) != len(set(tiers)) or set(tiers) - set(vocab.TIERS):
        raise FormatError("tiers must be distinct known values")

    basis_rows = read_item_basis(root)
    try:
        world = load_world(root, {row.item_id: row for row in basis_rows})
    except ReplayError:
        raise FormatError("the world cannot be replayed") from None
    basis = _basis_for(basis_rows, world)
    if world.manifest != manifest:
        raise FormatError("the world changed after its manifest was checked")

    questions = {
        row.item_id: row
        for row in files.read_questions(root / files.QUESTION_FILES["gen"], "gen")
    }
    item_by_id = {item.item_id: item for item in world.items}
    cells = []
    for rendering in renderings:
        stream = world.streams[rendering]
        for tier in tiers:
            cut = world.cuts[rendering][tier]
            applicable = files.cell_item_ids(world.items, rendering, tier)
            if tuple(sorted(cut["item_ids"])) != applicable:
                raise FormatError("learner and evaluator cell question sets differ")
            prefix = _source_pieces(rendering, stream.pieces[: cut["pieces"]])
            inside = [
                (piece.piece_id, labels)
                for piece, labels in zip(
                    stream.pieces[: cut["pieces"]],
                    stream.inside[: cut["pieces"]],
                    strict=True,
                )
            ]
            index = BM25Index(pieces=prefix)
            totals = {
                task: {
                    "current_numerator": 0,
                    "current_denominator": 0,
                    "with_superseded_numerator": 0,
                    "with_superseded_denominator": 0,
                }
                for task in vocab.TASK_TYPES
            }
            excluded_ask_back = 0
            excluded_empty_evidence = 0
            for item_id in applicable:
                item = item_by_id[item_id]
                if not item.answerable:
                    excluded_ask_back += 1
                    continue
                if item.type not in vocab.ANSWERABLE_TYPES:
                    raise FormatError("an answerable item has a non-answerable task type")
                query = basis[item_id]
                question = questions.get(item_id)
                if question is None:
                    raise FormatError("the learner question is missing")
                state = stream.states[tier]
                try:
                    answer = resolve(state=state, **query.query)
                except ReplayError:
                    raise FormatError("the question cannot be replayed in its cell") from None
                cell = files.cell_key(rendering, tier)
                if answer.value != item.gold_by_cell[cell]:
                    raise FormatError("the tier replay does not match its answerable item")
                if not answer.evidence:
                    excluded_empty_evidence += 1
                    continue
                current_ids = _replayed_piece_ids(inside, answer.evidence)
                selected_ids = {piece.piece_id for piece in index.select(question.question)}
                if not set(selected_ids) <= {piece.piece_id for piece in prefix}:
                    raise FormatError("retrieval returned a piece outside the learner cell")
                row = totals[item.type]
                row["current_denominator"] += 1
                row["current_numerator"] += int(_covered(current_ids, selected_ids))
                if item.type == "revise":
                    if not answer.superseded:
                        raise FormatError("a revision has no superseded evidence at its valid cell")
                    superseded_ids = _replayed_piece_ids(inside, answer.superseded)
                    row["with_superseded_denominator"] += 1
                    row["with_superseded_numerator"] += int(
                        _with_superseded_covered(current_ids, superseded_ids, selected_ids)
                    )

            task_rows = []
            for task in vocab.TASK_TYPES:
                row = totals[task]
                task_rows.append(
                    {
                        "task": task,
                        "current": _metric(row["current_numerator"], row["current_denominator"]),
                        "with_superseded": _metric(
                            row["with_superseded_numerator"], row["with_superseded_denominator"]
                        ),
                    }
                )
            current_numerator = sum(row["current_numerator"] for row in totals.values())
            current_denominator = sum(row["current_denominator"] for row in totals.values())
            superseded_numerator = sum(row["with_superseded_numerator"] for row in totals.values())
            superseded_denominator = sum(
                row["with_superseded_denominator"] for row in totals.values()
            )
            cells.append(
                {
                    "rendering": rendering,
                    "tier": tier,
                    "current": _metric(current_numerator, current_denominator),
                    "with_superseded": _metric(superseded_numerator, superseded_denominator),
                    "excluded_ask_back": excluded_ask_back,
                    "excluded_empty_evidence": excluded_empty_evidence,
                    "tasks": task_rows,
                }
            )
    return {
        "schema_version": "fcl.rag-recall/v1",
        "split": manifest["split"],
        "world_sha256": manifest["world_sha256"],
        "k": K,
        "cells": cells,
    }


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--oracle-dir", required=True, type=Path)
    parser.add_argument("--split", required=True, choices=("train", "dev", "sealed"))
    parser.add_argument("--expected-world", required=True, metavar="SHA256")
    parser.add_argument("--seal-file", type=Path)
    parser.add_argument("--expected-seal", metavar="SHA256")
    parser.add_argument("--rendering", action="append", choices=vocab.RENDERINGS)
    parser.add_argument("--volume", default=",".join(vocab.TIERS))


def command(options: argparse.Namespace, environ: Mapping[str, str]) -> int:
    root, manifest = oracle_input.open_oracle(
        options.oracle_dir,
        split=options.split,
        expected_world=options.expected_world,
        seal_file=options.seal_file,
        expected_seal=options.expected_seal,
    )
    requested = options.volume.split(",")
    if not requested or set(requested) - set(vocab.TIERS) or len(requested) != len(set(requested)):
        raise FormatError("--volume must contain distinct known tiers")
    requested_renderings = tuple(options.rendering or vocab.RENDERINGS)
    if len(requested_renderings) != len(set(requested_renderings)):
        raise FormatError("--rendering values must be distinct")
    renderings = tuple(
        rendering for rendering in vocab.RENDERINGS if rendering in requested_renderings
    )
    selected_tiers = tuple(tier for tier in vocab.TIERS if tier in requested)
    result = evaluate(root, manifest, renderings=renderings, tiers=selected_tiers)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0

"""Project evaluator-only evidence onto a closed, learner-safe diagnostic file."""

from __future__ import annotations

import argparse
import os
import stat
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path

from fcl.bench.arms.oracle_ctx import build_context
from fcl.bench.audit.load import AuditWorld, Stream, load_world
from fcl.bench.audit.oracle_min import Excerpts
from fcl.bench.data.basis import ItemBasis, read_item_basis
from fcl.bench.data.identify import evidence_pieces
from fcl.bench.data.replay import resolve
from fcl.bench.data.tokens import TOKENIZER_FILE, TokenCounter
from fcl.bench.eval import places
from fcl.contracts import files, vocab
from fcl.contracts.canon import json_bytes, root_id, sha256_hex
from fcl.contracts.diagnostic import (
    DIAGNOSTIC_ARMS,
    FILL_VALUES,
    K_VALUES,
    MAX_INPUT_BYTES,
    SELECTOR_VERSION,
    DiagnosticInput,
    DiagnosticPart,
    check_selection,
    checked_path,
    decode_input,
    diagnostic_bytes,
    read_input,
)
from fcl.contracts.errors import FormatError, SealError
from fcl.contracts.seal import check_world_seal, verify_seal
from fcl.runtime.source_ledger import SOURCE_LEDGER_NAME


def checked_world_manifest(
    root: Path, *, split: str, expected_world: str | None,
    seal_file: Path | None, expected_seal: str | None, sealed_hash: str | None = None,
) -> dict:
    """Require the requested identity before enumerating or reading the world."""
    try:
        path = root / files.WORLD_MANIFEST_NAME
        if not stat.S_ISREG(path.lstat().st_mode):
            raise FormatError("the top-level world manifest is not a regular file")
        manifest = files.read_world_manifest(root)
    except OSError as error:
        raise FormatError(f"the world manifest cannot be read ({type(error).__name__})") from None
    if manifest["split"] != split:
        raise FormatError("the world manifest has another split than requested")
    if expected_world is not None and manifest["world_sha256"] != expected_world:
        raise FormatError("the world manifest has another world hash than requested")
    if (seal_file is None) != (expected_seal is None):
        raise SealError("the seal file and its expected hash come together")
    if seal_file is not None:
        verified = verify_seal(checked_path(seal_file), expected_seal)
        check_world_seal(manifest, verified)
        if sealed_hash is not None and sealed_hash != verified.manifest_sha256:
            raise SealError("the run names another seal manifest hash")
    elif "sealed" in (manifest["split"], split):
        raise SealError("a sealed world is opened with its seal file and the expected hash")
    return manifest


def open_oracle(
    oracle_dir: str | os.PathLike, *, split: str, expected_world: str,
    seal_file: Path | None = None, expected_seal: str | None = None,
    sealed_hash: str | None = None,
) -> tuple[Path, dict]:
    oracle = Path(oracle_dir).absolute()
    if oracle.name != "oracle":
        raise FormatError("--oracle-dir is a folder named oracle in a world folder")
    manifest = checked_world_manifest(
        oracle.parent, split=split, expected_world=expected_world, seal_file=seal_file,
        expected_seal=expected_seal, sealed_hash=sealed_hash,
    )
    try:
        if not stat.S_ISDIR(oracle.lstat().st_mode):
            raise FormatError("--oracle-dir is not a plain directory")
        os.listdir(oracle)
        if found := files.validate_world_dir(oracle.parent):
            first = f"{found[0].code} {found[0].path}"
            raise FormatError(f"the world folder breaks the contract: {first}")
    except OSError as error:
        raise FormatError(f"the world folder cannot be read ({type(error).__name__})") from None
    return oracle.parent, manifest


def load_tokenizer(path: str | os.PathLike | None, expected: str | None) -> TokenCounter:
    if path is None or expected is None:
        raise FormatError("diagnostic input: the tokenizer and its expected SHA-256 are required")
    path = Path(path)
    if path.name == TOKENIZER_FILE:
        checked_path(path)
        path = path.parent
    else:
        checked_path(path / TOKENIZER_FILE)
    tokenizer = TokenCounter(path)
    if tokenizer.sha256 != expected:
        raise FormatError("diagnostic input: tokenizer SHA-256 differs")
    return tokenizer


def _ranges(source: str, excerpt: str) -> tuple[tuple[int, int], ...]:
    """Locate each retained line in its source section and return UTF-8 byte ranges."""
    ranges: list[tuple[int, int]] = []
    unmatched = iter(excerpt.split("\n\n"))
    offset = 0
    wanted = next(unmatched, None)
    for block in source.split("\n\n"):
        size = len(block.encode())
        if wanted is None:
            break
        lines = block.split("\n")
        keep = wanted.split("\n")
        if lines[0] == keep[0]:
            matches, cursor, index = [], offset, 0
            for line in lines:
                length = len(line.encode())
                if line == keep[index]:
                    separator = 1 if index else (2 if ranges else 0)
                    matches.append((cursor - separator, cursor + length))
                    index += 1
                    if index == len(keep):
                        break
                cursor += length + 1
            if index == len(keep):
                for start, end in matches:
                    if ranges and start == ranges[-1][1]:
                        ranges[-1] = (ranges[-1][0], end)
                    else:
                        ranges.append((start, end))
                wanted = next(unmatched, None)
        offset += size + 2
    if wanted is not None:
        raise FormatError("canonical oracle context: excerpt has no source range")
    return tuple(ranges)


def _part(piece: files.Piece, spans: tuple[tuple[int, int], ...] | None = None) -> DiagnosticPart:
    root = root_id(piece.piece_id, piece.text)
    return DiagnosticPart.slice(root, piece.text, spans or ((0, len(piece.text.encode())),))


def _evidence(
    stream: Stream, excerpts: Excerpts, current: Sequence[str], former: Sequence[str],
) -> dict[int, DiagnosticPart]:
    inside = [(piece.piece_id, stmts) for piece, stmts in zip(stream.pieces, stream.inside, strict=True)]
    homes = [(set(evidence_pieces(stmts, inside)), set(stmts)) for stmts in (current, former)]
    parts = {}
    for index, (piece, (_, stmts)) in enumerate(zip(stream.pieces, inside, strict=True)):
        kept = set(stmts) & {stmt for roots, group in homes if piece.piece_id in roots for stmt in group}
        if not kept:
            continue
        if stream.rendering == "doc":
            excerpt = excerpts._cut(piece.text, stmts, frozenset(kept))
            selected = _part(piece, _ranges(piece.text, excerpt))
            if selected.text != excerpt:
                raise FormatError("canonical oracle context: excerpt and source ranges differ")
        else:
            selected = _part(piece)
        parts[index] = selected
    return parts


def _item_context(
    world: AuditWorld, excerpts: Excerpts, item: files.ItemRecord, basis: ItemBasis, rendering: str,
) -> tuple[dict[int, DiagnosticPart], set[str]]:
    """Verify both oracle strings against statements and learner pieces in both renderings."""
    given = files.read_oracle_ctx(world.root / files.oracle_ctx_file(item.item_id))
    current, former = set(), set()
    for where, stream in world.streams.items():
        resolved = resolve(state=stream.final, **basis.query) if item.answerable else None
        now, old = (resolved.evidence, resolved.superseded) if resolved else ((), ())
        if resolved is not None and resolved.value != item.gold:
            raise FormatError("canonical oracle context: replayed item answer differs")
        if item.type == "revise" and not old:
            raise FormatError("canonical oracle context: a revision has no superseded evidence")
        minimum = _evidence(stream, excerpts, now, ())
        conflict = _evidence(stream, excerpts, now, old) if old else None
        if given[where]["min"] != build_context(tuple(minimum.values())):
            raise FormatError(f"canonical oracle context: {where} min differs")
        if given[where]["conflict"] != (None if conflict is None else build_context(tuple(conflict.values()))):
            raise FormatError(f"canonical oracle context: {where} conflict differs")
        current.update(now)
        former.update(old)
        if where == rendering:
            chosen = conflict if item.type == "revise" else minimum
            blocked = set(now) | set(old)
    if current != set(item.evidence_stmts) or former != set(item.superseded_stmts):
        raise FormatError("canonical oracle context: the evidence statements differ from replay")
    return chosen, blocked


def _candidates(
    stream: Stream, count: int, blocked: set[str], world_hash: str, harness_seed: int,
    item: files.ItemRecord, *, same_family: bool,
) -> list[tuple[int, DiagnosticPart]]:
    candidates = []
    seen = set()
    for index, (piece, label) in enumerate(zip(stream.pieces[:count], stream.labels[:count], strict=True)):
        if blocked.intersection(label["stmts"]) or (same_family and label["family"] != item.family):
            continue
        part = _part(piece)
        if part.root_id in seen:
            continue
        seen.add(part.root_id)
        rank = sha256_hex(json_bytes([world_hash, harness_seed, item.item_id, part.root_id]))
        candidates.append((rank, index, part))
    candidates.sort(key=lambda row: (row[0], row[1], row[2].root_id))
    return [(index, part) for _, index, part in candidates]


def _count(parts: Mapping[int, DiagnosticPart], tokenizer: TokenCounter) -> int:
    return tokenizer.count(build_context(tuple(parts[index] for index in sorted(parts))))


def _fill(
    parts: dict[int, DiagnosticPart], candidates: Sequence[tuple[int, DiagnosticPart]],
    target: int, tokenizer: TokenCounter,
) -> tuple[int, str | None]:
    size = _count(parts, tokenizer)
    if size > target:
        return size, "evidence-over-target"
    if size == target:
        return size, None
    for index, whole in candidates:
        parts[index] = whole
        size = _count(parts, tokenizer)
        if size == target:
            return size, None
        if size < target:
            continue
        # First search around the token boundary, then check other UTF-8 boundaries. A
        # tokenizer need not give monotonic counts for prefixes.
        low, high = 1, len(whole.text) - 1
        tried = set()

        def measure(end: int) -> int:
            tried.add(end)
            span = ((0, len(whole.text[:end].encode())),)
            parts[index] = DiagnosticPart.slice(whole.root_id, whole.text, span)
            return _count(parts, tokenizer)

        while low <= high:
            middle = (low + high) // 2
            tokens = measure(middle)
            if tokens == target:
                return tokens, None
            if tokens < target:
                low = middle + 1
            else:
                high = middle - 1
        for end in range(1, len(whole.text)):
            if end not in tried and measure(end) == target:
                return target, None
        del parts[index]
        break
    return _count(parts, tokenizer), "exact-length-unavailable"


def build_input(
    root: Path, manifest: Mapping, *, rendering: str, tiers: Sequence[str],
    arm: str, harness_seed: int, tokenizer: TokenCounter,
    k: int | None = None, fill_tokens: int | None = None,
) -> DiagnosticInput:
    """Build the same bytes for export and for independent scoring of a verified world."""
    check_selection(arm, k, fill_tokens)
    basis = {row.item_id: row for row in read_item_basis(root)}
    world = load_world(root, basis)
    if world.manifest != manifest:
        raise FormatError("the world changed after the manifest was verified")
    stream = world.streams[rendering]
    excerpts = Excerpts(world)
    applicable = {tier: files.cell_item_ids(world.items, rendering, tier) for tier in tiers}
    canonical = {}
    for item in world.items:
        query = basis[item.item_id]
        if (query.subtype, query.value_domain) != (item.subtype, item.value_domain):
            raise FormatError("canonical oracle context: item basis differs")
        if any(value not in item.question for value in query.slots.values()):
            raise FormatError("canonical oracle context: the question does not name its basis")
        try:
            canonical[item.item_id] = item, *_item_context(world, excerpts, item, query, rendering)
        except ValueError:
            raise FormatError(f"canonical oracle context: cannot reconstruct {item.item_id}") from None
    cells = []
    for tier, ids in applicable.items():
        cut = world.cuts[rendering][tier]
        if not ids or tuple(sorted(cut["item_ids"])) != ids:
            raise FormatError("diagnostic input: learner and oracle tier question sets differ or are empty")
        rows = []
        for item_id in ids:
            item, selected, blocked = canonical[item_id]
            if any(index >= cut["pieces"] for index in selected):
                raise FormatError("canonical oracle context: evidence is outside its learner cut")
            parts, reason = dict(selected), None
            if k is not None or fill_tokens is not None:
                others = _candidates(
                    stream, cut["pieces"], blocked, manifest["world_sha256"], harness_seed, item,
                    same_family=fill_tokens is not None,
                )
            if k is not None:
                if len(others) < k:
                    reason = "too-few-distractors"
                else:
                    parts.update(others[:k])
            if fill_tokens is not None:
                size, reason = _fill(parts, others, fill_tokens, tokenizer)
            else:
                size = _count(parts, tokenizer)
            rows.append({
                "item_id": item_id, "context_tokens": size, "reason": reason,
                "parts": [parts[index].to_record() for index in sorted(parts)],
            })
        cells.append({
            "tier": tier, "pieces": cut["pieces"], "rows": rows,
            "status": "NOT RUN" if any(row["reason"] for row in rows) else "ready",
        })
    data = diagnostic_bytes({
        "schema_version": "fcl.diagnostic-input/v1", "selector_version": SELECTOR_VERSION,
        "world_sha256": manifest["world_sha256"], "split_id": manifest["split"],
        "seal_manifest_sha256": (manifest["seal"] or {}).get("manifest_sha256"),
        "world_seed": manifest["seed"], "rendering": rendering, "arm": arm,
        "harness_seed": harness_seed, "tokenizer_sha256": tokenizer.sha256,
        "k": k, "fill_tokens": fill_tokens, "cells": cells,
    })
    if len(data) > MAX_INPUT_BYTES:
        raise FormatError("diagnostic input: the export exceeds the file size limit")
    return decode_input(data, sha256_hex(data))


def publish(path: Path, projection: DiagnosticInput) -> None:
    """Publish complete bytes once. Concurrent identical exports can share the file."""
    path = places.output_file(checked_path(path), "diagnostic output", {})
    for parent in path.parents:
        if os.path.lexists(parent / SOURCE_LEDGER_NAME):
            raise FormatError("diagnostic output: the file must be outside session state")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent) as stream:
        stream.write(projection.data)
        stream.flush()
        os.fsync(stream.fileno())
        try:
            os.link(stream.name, path)
        except FileExistsError:
            if read_input(path, projection.sha256).data != projection.data:
                raise FormatError("diagnostic output: the existing file differs")


def add_tokenizer_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--tokenizer", type=Path, help="tokenizer.json or its directory")


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--oracle-dir", required=True, type=Path)
    parser.add_argument("--split", required=True, choices=("train", "dev", "sealed"))
    parser.add_argument("--expected-world", required=True, metavar="SHA256")
    parser.add_argument("--seal-file", type=Path)
    parser.add_argument("--expected-seal", metavar="SHA256")
    parser.add_argument("--rendering", required=True, choices=vocab.RENDERINGS)
    parser.add_argument("--volume", default=",".join(vocab.TIERS))
    parser.add_argument("--arm", required=True, choices=DIAGNOSTIC_ARMS)
    parser.add_argument("--harness-seed", type=int, default=0)
    parser.add_argument("--k", type=int, choices=K_VALUES)
    parser.add_argument("--fill-tokens", type=int, choices=FILL_VALUES)
    add_tokenizer_argument(parser)
    parser.add_argument("--expected-tokenizer", required=True, metavar="SHA256")
    parser.add_argument("--out", required=True, type=Path)


def command(options: argparse.Namespace, environ: Mapping[str, str]) -> int:
    root, manifest = open_oracle(
        options.oracle_dir, split=options.split, expected_world=options.expected_world,
        seal_file=options.seal_file, expected_seal=options.expected_seal,
    )
    out = places.output_file(checked_path(options.out), "--out", environ, worlds=[root])
    requested = options.volume.split(",")
    if set(requested) - set(vocab.TIERS) or len(requested) != len(set(requested)):
        raise FormatError("--volume: give distinct tiers")
    cuts = files.read_cuts(root / files.CUTS_FILE)[options.rendering]
    tiers = [tier for tier in vocab.TIERS if tier in requested and cuts[tier]["item_ids"]]
    projection = build_input(
        root, manifest, rendering=options.rendering, tiers=tiers, arm=options.arm,
        harness_seed=options.harness_seed, k=options.k, fill_tokens=options.fill_tokens,
        tokenizer=load_tokenizer(options.tokenizer, options.expected_tokenizer),
    )
    publish(out, projection)
    print(projection.sha256)
    for cell in projection.cells.values():
        if cell.status == "NOT RUN":
            parameter = projection.k if projection.k is not None else projection.fill_tokens
            print(f"{projection.rendering}/{cell.tier} {projection.arm} ({parameter}): NOT RUN")
            for row in cell.rows.values():
                if row.reason is not None:
                    print(f"  {row.item_id}: {row.reason}")
    return 0

"""Audit fixed cuts and record separate cue erasure evaluation populations."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence, Set
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fcl.bench.audit import split_text
from fcl.bench.audit.report import FAIL, NOT_RUN, PASS, REPORT, Check
from fcl.bench.audit.shortcuts import SHORTCUTS
from fcl.bench.audit.worlds import audit_world
from fcl.bench.data import render, replay
from fcl.bench.data.banks import TemplateBank, bank
from fcl.bench.data.tokens import TokenCounter
from fcl.contracts import canon, files, vocab
from fcl.contracts.errors import LEDGER_MISMATCH, ContractError, FormatError
from fcl.model.data_ext import worlds
from fcl.model.data_ext import report as data_report
from fcl.model.data_ext.extension import BaseRef, _CUE_MARKER, _plain_path, make_question_id

if TYPE_CHECKING:
    from fcl.bench.data.assemble import World
    from fcl.model.data_ext.cue_hard import CueSelection

ITEMS = "oracle/cue_hard_items.jsonl"
ROUTES = "oracle/cue_hard_routes.jsonl"
_CUT_FINDINGS = frozenset(f"obs/{tier}: one more piece still fits" for tier in vocab.TIERS)
_WORD = re.compile(r"[A-Za-z]+")
_REPORTED_CHECKS = frozenset({
    "L3", "L3-whole-domain", "settled-before-first-valid-cell",
    *data_report._REPORTED_CHECKS, *(set(SHORTCUTS) - {"question-color"}),
})


@dataclass(frozen=True)
class CueAudit:
    checks: tuple[Check, ...]


def _validate_audit_checks(checks: Sequence[Check]) -> None:
    """Require the complete, uniquely named audit with its one allowed cut failure."""
    by_name: dict[str, Check] = {}
    for check in checks:
        if not isinstance(check, Check) or type(check.name) is not str or not check.name:
            raise FormatError("cue world audit rejected: a check has an invalid record or name")
        if check.name in by_name:
            raise FormatError(f"cue world audit rejected: duplicate check {check.name}")
        by_name[check.name] = check

    expected = set(data_report._world_audit_requirements(checks)) | set(SHORTCUTS)
    missing = sorted(expected - by_name.keys())
    if missing:
        raise FormatError(f"cue world audit rejected: missing required checks {missing}")

    for name in expected - {"cuts"}:
        check = by_name[name]
        status = REPORT if name in _REPORTED_CHECKS else PASS
        if check.status != status:
            raise FormatError(
                f"cue world audit rejected: {name} has status {check.status!r}, expected {status}"
            )


def audit_cue_world(base_ref: BaseRef, cue_dir, selection: CueSelection, counter: TokenCounter) -> CueAudit:
    """Require the fixed-cut exception and retain every underlying audit check."""
    if not selection.pieces:
        raise FormatError("a cue audit requires selected observations")
    root = _plain_path(cue_dir)
    _plain_path(root / files.WORLD_MANIFEST_NAME)
    worlds._refuse_sealed(root)
    audit = audit_world(root, counter)
    _validate_audit_checks(audit.checks)
    failed = [check for check in audit.checks if check.status == FAIL]
    required = [check.name for check in audit.checks if check.status == NOT_RUN and check.required]
    cut_only = (
        len(failed) == 1 and failed[0].name == "cuts"
        and bool(failed[0].findings) and failed[0].value == len(failed[0].findings)
        and all(finding in _CUT_FINDINGS for finding in failed[0].findings)
    )
    if not cut_only or required:
        issues = [(check.name, check.findings) for check in failed]
        raise FormatError(f"cue world audit rejected the checks: failures={issues}, required NOT RUN={required}")

    record = audit.manifest
    if record is None or record["split"] != "dev" or (
        record["world_id"], record["seed"], record["parameters"]["seed_range"],
        record["generator_version"], record["tokenizer"],
    ) != (base_ref.world_id, base_ref.seed, base_ref.seed_range, base_ref.generator_version, base_ref.tokenizer):
        raise ContractError(LEDGER_MISMATCH, "the audited cue world differs from base provenance")
    marker = canon.parse_json(_plain_path(root / _CUE_MARKER).read_bytes())
    if (record["world_sha256"] == base_ref.world_sha256
            or not isinstance(marker, dict) or marker.get("base_world_sha256") != base_ref.world_sha256
            or marker.get("share") != selection.share or marker.get("pieces") != list(selection.piece_ids)):
        raise ContractError(LEDGER_MISMATCH, "the audited cue marker differs from the selection or base")
    return CueAudit(audit.checks)


def check_erased_templates(erased: Sequence[str], dev: TemplateBank) -> None:
    """Check the new text against the two public question and statement banks."""
    train = bank("train")
    for templates in (train, dev):
        if split_text.shared_ngrams(templates.question_templates(), erased):
            raise FormatError("a cue template shares a 4-gram with a public question template")
        if split_text.shared_template_hashes({"cue": erased, templates.split: templates.statement_templates()}):
            raise FormatError("a cue template matches a public statement template")


def cue_items(world: World, selection: CueSelection, *, thing: str) -> tuple[list[dict], list[str]]:
    """Register base evidence items and v-rule rows scored at their revision boundary."""
    chosen = set(selection.piece_ids)
    if not chosen:
        return [], []
    templates = bank("dev")
    state = replay.WorldState()
    evidence = set()
    anchors = []
    for piece in world.pieces["obs"]:
        statements = piece.draft.statements
        for statement in statements:
            state.apply(statement)
        piece_id = piece.piece.piece_id
        if piece_id not in chosen:
            continue
        evidence.update(statement["stmt"] for statement in statements)
        for statement in statements:
            if statement["kind"] != "REV-CELL":
                continue
            slots = {slot: statement["slots"][slot] for slot in ("place", "role", "verb")}
            slots["thing"] = thing
            result = replay.resolve("v-rule", slots, state, "outcome")
            revision = statement["stmt"]
            if result.value != statement["slots"]["new_outcome"] or revision not in result.evidence:
                raise FormatError("a cue revision does not support the answer at its observation boundary")
            text = render.render_question("v-rule", "outcome", slots, templates, 0).text
            anchors.append((slots, text, {
                "kind": "v-rule", "question_id": make_question_id(world.world_id, text),
                "gold": result.value, "subtype": "v-rule", "revision_stmt": revision,
                "piece_id": piece_id, "eval_after_piece_id": piece_id,
            }))

    rows = [{"kind": "base", "item_id": item.record.item_id} for item in world.items
            if item.record.answerable and evidence.intersection(item.checked.evidence["obs"])]
    texts = []
    for slots, text, row in anchors:
        final = replay.resolve("v-rule", slots, state, "outcome")
        row["final_valid"] = final.value == row["gold"] and row["revision_stmt"] in final.evidence
        rows.append(row)
        texts.append(text)
    return rows, texts


def _route(found: Set[str], items: Mapping[str, Set[str]], recent: Mapping[str, int]) -> str | None:
    if not recent:
        return None
    if not found:
        return max(recent, key=recent.__getitem__)
    overlap, _, context = max((len(found & words), recent[key], key) for key, words in items.items())
    return context if overlap else None


def cue_routes(world: World, selection: CueSelection) -> list[dict]:
    """Approximate lexical routing with prior observations assigned to their true contexts.

    The extractor treats generated names and verb stems and inflections as outside the
    dictionary. A second score also treats role words as outside the dictionary.
    """
    chosen = set(selection.piece_ids)
    if not chosen:
        return []
    outside = {name for names in world.names.values() for name in names}
    verbs = {verb for stmt in world.record["statements"] if (verb := stmt["slots"].get("verb")) is not None}
    outside.update(verb + suffix for verb in verbs for suffix in ("", "ed", "s"))
    roles = {role + suffix for role in vocab.ROLES for suffix in ("", "s")}
    items: dict[str, set[str]] = {}
    items_roles: dict[str, set[str]] = {}
    recent: dict[str, int] = {}
    rows = []
    for index, piece in enumerate(world.pieces["obs"]):
        (context,) = piece.draft.contexts
        words = set(_WORD.findall(piece.text))
        extracted = words & outside
        with_roles = extracted | (words & roles)
        piece_id = piece.piece.piece_id
        if piece_id in chosen:
            rows.append({
                "piece_id": piece_id, "boundary": piece.label["boundary"],
                "route_hit": _route(extracted, items, recent) == context,
                "route_roles_out_hit": _route(with_roles, items_roles, recent) == context,
                "recent_hit": _route(set(), items, recent) == context,
                "extracted_count": len(extracted),
            })
        items.setdefault(context, set()).update(extracted)
        items_roles.setdefault(context, set()).update(with_roles)
        recent[context] = index
    return rows

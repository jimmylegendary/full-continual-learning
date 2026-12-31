"""재료의 보고: 손으로 센 식별 비율, 두 dev의 겹침, 누수 0건의 규칙, 명령과 종료 코드.

시험용 소형 tokenizer로 만든 적은 세계다. 만든 세계에서 센 수를 기대값으로 적지 않는다.
"""

from __future__ import annotations

import dataclasses
import json
import os
import shutil
import subprocess
import sys
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

import pytest

from fcl.bench.audit.report import Check
from fcl.bench.audit.validity import BASIS_CHECKS
from fcl.bench.audit.worlds import audit_world
from fcl.bench.data.assemble import opaque_id
from fcl.bench.data import writer
from fcl.bench.data.tokens import TokenCounter
from fcl.contracts import files
from fcl.contracts.errors import BAD_REQUEST, LEDGER_MISMATCH, SEAL_INVALID
from fcl.model.data_ext import __main__ as command
from fcl.model.data_ext import report, worlds
from fcl.model.data_ext.report import (
    Cell,
    Scoped,
    between_bands,
    build,
    exit_code,
    identifiable,
    leaks_zero,
    merged_surface,
    render,
    replayed,
    summary,
)
from fcl.model.data_ext.worlds import MadeWorld, make_world
from tests.contract import mini_worlds
from tests.p0 import tiny_model
from tests.p1.contract.test_clocks import refused

ROOT = Path(__file__).resolve().parents[3]
TOP = {
    "schema_version", "tokenizer", "generator_version", "partitions", "replay", "identifiable",
    "structure_overlap", "audit", "known_limits", "notes",
}  # fmt: skip
SUCCESSFUL_WORLD_CHECKS = (
    "contract", "replay", "item-basis-file", *BASIS_CHECKS, "near-names", "L11", "cuts",
    "V0-36", "L4", "L3", "L3-whole-domain", "new-name-rule", "session-start-as-switch",
    "label-distribution", "piece-lengths", "evidence-density",
)  # fmt: skip


@pytest.fixture(scope="module")
def hand(tmp_path_factory):
    root = tmp_path_factory.mktemp("hand")
    mini_worlds.write_ex_f1(root / "ex-f1")
    mini_worlds.write_ex_f2(root / "ex-f2")
    return root


@pytest.fixture(scope="module")
def three(made, counter):
    """분할마다 세계 하나의 보고."""
    return build(list(made.values()), counter)


@pytest.fixture(scope="module")
def successful_world_audit(made, counter):
    """정상 세계의 audit_world 출력."""
    return audit_world(made["dev-A"].folder.resolve(), counter)


@pytest.fixture(scope="module")
def broken(made, counter, tmp_path_factory):
    """dev-A의 두 세계 가운데 하나를 조각 파일 한 줄을 고친 사본으로 바꾼 보고."""
    root = tmp_path_factory.mktemp("broken")
    folder = root / "world"
    shutil.copytree(made["dev-A"].folder, folder)
    path = folder / "learner/stream.obs.jsonl"
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    piece = json.loads(lines[3])
    lines[3] = json.dumps({**piece, "text": piece["text"] + " Again."}) + "\n"
    path.write_text("".join(lines), encoding="utf-8")
    changed = dataclasses.replace(made["dev-A"], folder=folder)
    whole = make_world("dev-A", 1000001, counter, root / "whole")
    return build([made["train"], changed, whole, made["dev-B"]], counter)


def _as_dev_world(folder, partition, seed, counter):
    manifest = files.read_world_manifest(folder)
    world_id = f"w-{opaque_id(seed, 'world')}"
    world = files.read_world(folder / files.WORLD_FILE)
    files.write_world(folder / files.WORLD_FILE, {**world, "world_id": world_id})
    items = files.read_items(folder / files.ITEMS_FILE)
    files.write_items(folder / files.ITEMS_FILE, [dataclasses.replace(item, world_id=world_id) for item in items])
    digest = files.write_world_manifest(
        folder, world_id=world_id, generator_version=writer.GENERATOR_VERSION, seed=seed,
        split="dev", parameters={**manifest["parameters"], "seed_range": partition},
        tokenizer=counter.record(),
    )
    return MadeWorld(partition, seed, world_id, digest, folder)


def _copy_at_seed(world, folder, seed, *, partition=None):
    """seed만 바꾼 복사본. manifest 세계 id는 그대로라 재현용이다."""
    partition = world.partition if partition is None else partition
    folder = Path(shutil.copytree(world.folder, folder))
    manifest = files.read_world_manifest(folder)
    parameters = {**manifest["parameters"], "seed_range": partition}
    digest = files.write_world_manifest(
        folder, world_id=manifest["world_id"], generator_version=manifest["generator_version"],
        seed=seed, split=manifest["split"], parameters=parameters, tokenizer=manifest["tokenizer"],
    )
    return MadeWorld(partition, seed, manifest["world_id"], digest, folder)


@pytest.fixture(scope="module")
def small_report(hand, made, counter, tmp_path_factory):
    root = tmp_path_factory.mktemp("small-report")
    first = Path(shutil.copytree(hand / "ex-f1", root / "first"))
    second = Path(shutil.copytree(hand / "ex-f2", root / "second"))
    third = Path(shutil.copytree(second, root / "third"))
    # dev-A에는 F1 둘과 F2 둘, dev-B에는 그중 F1 하나와 F2 둘이 있다.
    shared = files.read_world(first / files.WORLD_FILE)["contexts"][0]
    other = files.read_world(third / files.WORLD_FILE)
    other["contexts"].append({**shared, "context": "c3"})
    files.write_world(third / files.WORLD_FILE, other)
    return build([
        made["train"],
        _as_dev_world(first, "dev-A", 1000000, counter),
        _as_dev_world(second, "dev-A", 1000001, counter),
        _as_dev_world(third, "dev-B", 2000000, counter),
    ], counter)


def _contexts(world):
    return files.read_world(world.folder / "oracle/world.json")["contexts"]


def _checks(record, name, scope):
    return [
        check for check in record["audit"]["checks"]
        if (check["name"], check["scope"]) == (name, scope)
    ]  # fmt: skip


# --- 식별 가능 질의 비율 ------------------------------------------------------------------

F1 = [
    ("obs", "in", 5, 0, 5), ("obs", "near", 10, 3, 5), ("obs", "over2", 15, 5, 5),
    ("doc", "in", 1, 1, 5), ("doc", "near", 2, 3, 5), ("doc", "over2", 3, 5, 5),
]  # fmt: skip
F2 = [
    # q1, q2, q4는 관측 조각 6개와 문서 조각 2개, q3은 각각 8개와 3개가 필요하다.
    ("obs", "in", 4, 0, 4), ("obs", "near", 8, 4, 4), ("obs", "over2", 11, 4, 4),
    ("doc", "in", 1, 0, 4), ("doc", "near", 2, 3, 4), ("doc", "over2", 3, 4, 4),
]  # fmt: skip


@pytest.mark.parametrize(("name", "cells"), [("ex-f1", F1), ("ex-f2", F2)])
def test_the_cells_of_a_hand_made_world(hand, name, cells):
    assert [dataclasses.astuple(cell) for cell in identifiable(hand / name)] == cells


@pytest.mark.parametrize("mark", [{"split": "sealed"}, {"seal": {}}])
def test_identifiable_refuses_a_sealed_world_before_reading_oracle(hand, tmp_path, monkeypatch, mark):
    folder = Path(shutil.copytree(hand / "ex-f1", tmp_path / "copy"))
    path = folder / files.WORLD_MANIFEST_NAME
    path.write_text(json.dumps({**files.read_world_manifest(folder), **mark}), encoding="utf-8")

    def unexpected_read(_):
        pytest.fail("the world was read before its seal was checked")

    monkeypatch.setattr(files, "read_items", unexpected_read)
    monkeypatch.setattr(files, "file_hashes", unexpected_read)
    with refused(SEAL_INVALID, "sealed"):
        identifiable(folder)


def test_the_summary_of_the_two_hand_made_worlds(hand):
    rows = [("dev-A", identifiable(hand / name)) for name in ("ex-f1", "ex-f2")]
    found = {(one.rendering, one.tier): one for one in summary(rows)}
    assert {key: one.ratio for key, one in found.items()} == {
        ("obs", "in"): (0, 0, 0),
        ("obs", "near"): (Fraction(3, 5), Fraction(4, 5), 1),
        ("obs", "over2"): (1, 1, 1),
        ("doc", "in"): (0, Fraction(1, 10), Fraction(1, 5)),
        ("doc", "near"): (Fraction(3, 5), Fraction(27, 40), Fraction(3, 4)),
        ("doc", "over2"): (1, 1, 1),
    }
    assert all(isinstance(value, Fraction) for one in found.values() for value in one.ratio)
    assert [found["obs", tier].pieces for tier in ("in", "near", "over2")] == [
        (4, 4.5, 5), (8, 9, 10), (11, 13, 15),
    ]  # fmt: skip
    assert {(one.partition, one.worlds) for one in found.values()} == {("dev-A", 2)}


def test_three_worlds_use_the_median():
    rows = [
        ("dev-A", [Cell("obs", "in", pieces, found, 5)])
        for pieces, found in ((30, 5), (3, 0), (5, 1))
    ]
    (spread,) = summary(rows)
    assert spread.worlds == 3
    assert spread.pieces == (3, 5, 30)
    assert spread.ratio == (Fraction(0), Fraction(1, 5), Fraction(1))


def test_partitions_are_not_merged():
    cell = Cell("obs", "in", 5, 1, 4)
    found = summary([("dev-A", [cell]), ("dev-B", [dataclasses.replace(cell, identifiable=2)])])
    assert [(one.partition, one.worlds, one.ratio[1]) for one in found] == [
        ("dev-A", 1, Fraction(1, 4)), ("dev-B", 1, Fraction(1, 2)),
    ]  # fmt: skip


@pytest.mark.parametrize("name", ["dev-A", "dev-B"])
def test_a_larger_cell_never_answers_less(made, name):
    cells = identifiable(made[name].folder)
    assert [(cell.rendering, cell.tier) for cell in cells] == [
        ("obs", "in"), ("obs", "near"), ("obs", "over2"),
        ("doc", "in"), ("doc", "near"), ("doc", "over2"),
    ]  # fmt: skip
    for part in (cells[:3], cells[3:]):
        assert len({cell.answerable for cell in part}) == 1
        assert part[0].ratio <= part[1].ratio <= part[2].ratio == 1
        assert part[0].pieces < part[1].pieces < part[2].pieces


def test_the_ratios_are_in_the_report_as_numbers(small_report):
    record = json.loads(json.dumps(small_report))["identifiable"]
    by_scope = {world["scope"]: world["cells"] for world in record["worlds"]}
    for scope, cells in (("dev-A/1000000", F1), ("dev-A/1000001", F2)):
        for told, (rendering, tier, pieces, numerator, denominator) in zip(
            by_scope[scope], cells, strict=True,
        ):
            assert (told["rendering"], told["tier"], told["pieces"]) == (rendering, tier, pieces)
            assert told["ratio"] == {
                "numerator": numerator, "denominator": denominator, "value": numerator / denominator,
            }
            assert type(told["ratio"]["value"]) is float
    (combined,) = [
        row for row in record["summary"]
        if (row["partition"], row["rendering"], row["tier"]) == ("dev-A", "obs", "in")
    ]
    assert combined["worlds"] == 2
    assert combined["pieces"] == {"min": 4, "median": 4.5, "max": 5}
    assert combined["ratio"] == {
        "min": {"numerator": 0, "denominator": 1, "value": 0.0},
        "median": {"numerator": 0, "denominator": 1, "value": 0.0},
        "max": {"numerator": 0, "denominator": 1, "value": 0.0},
    }
    assert all(type(value["value"]) is float for value in combined["ratio"].values())
    assert len(record["summary"]) == 18  # 분할 셋, 칸 여섯
    assert record["not_summarized"] == []


# --- 두 dev의 겹침 -----------------------------------------------------------------------


def test_the_same_world_in_both_bands_fails(made):
    contexts = [_contexts(made["dev-A"])]
    found = {check.name: check for check in between_bands(contexts, contexts)}
    assert found["L10"].status == "FAIL"
    assert found["L10"].value == {"violations": 1, "worlds": {"dev-A": 1, "dev-B": 1}}


def test_different_worlds_pass(made):
    found = {
        check.name: check
        for check in between_bands([_contexts(made["dev-A"])], [_contexts(made["dev-B"])])
    }
    assert (found["L10"].status, found["L10-context-overlap"].status) == ("PASS", "REPORT")


def test_a_missing_band_is_not_a_pass(made):
    contexts = [_contexts(made["dev-A"])]
    for pair in ((contexts, []), ([], contexts)):
        (check,) = between_bands(*pair)
        assert (check.name, check.status, check.required) == ("L10", "NOT RUN", True)


def test_the_overlap_is_in_the_report(small_report):
    # 양쪽에 있는 세 모양을 dev-A의 넷, dev-B의 셋으로 각각 나눈다.
    rates = {"dev-A in dev-B": 0.75, "dev-B in dev-A": 1.0}
    assert small_report["structure_overlap"] == {
        "checks": [
            {
                "name": "L10", "status": "PASS", "criterion": "0 world structures shared by two splits",
                "value": {"violations": 0, "worlds": {"dev-A": 2, "dev-B": 1}},
            },
            {
                "name": "L10-context-overlap", "status": "REPORT", "value": rates,
                "criterion": "reported: single contexts have few shapes",
            },
        ],
        "same_worlds": [],
    }
    # 시험대의 분할 사이 감사의 L10과 두 dev 사이의 L10이 함께 있다
    assert [check["value"]["worlds"] for check in _checks(small_report, "L10", "between")] == [
        {"train": 1, "dev": 3}, {"dev-A": 2, "dev-B": 1},
    ]  # fmt: skip
    text = render(small_report)
    assert "세계 단위의 겹침 0(" in text
    assert "context 단위는 겹친다(" in text
    for pair, rate in rates.items():
        assert f"    {pair}: {rate}\n" in text
    assert "    L10 [between]: PASS (dev-A, dev-B)\n" in text


def test_the_report_names_the_two_worlds_of_one_structure(made, counter, tmp_path):
    folder = Path(shutil.copytree(made["dev-A"].folder, tmp_path / "twin"))
    twin = _as_dev_world(folder, "dev-B", 2000000, counter)
    record = build([made["train"], made["dev-A"], twin], counter)
    assert record["structure_overlap"]["same_worlds"] == [{"dev-A": 1000000, "dev-B": 2000000}]
    assert _checks(record, "L10", "between")[-1]["status"] == "FAIL"
    assert exit_code(record) == 1
    text = render(record)
    assert "세계 단위의 겹침 1(" in text
    assert "구조가 같은 두 세계: dev-A 1000000, dev-B 2000000" in text


# --- 누수 0건의 규칙 ----------------------------------------------------------------------


def _one(scope, name, status, required=False):
    return Scoped(scope, Check(name, 0, "-", status, required=required))


A, B = _one("dev-A", "L3", "PASS"), _one("dev-B", "L3", "PASS")
SEALED = _one("between", "sealed-materials", "NOT RUN", required=True)
WORLD = _one("dev-B/2000000", "L3", "REPORT")
L4 = _one("between", "L4", "PASS")


@pytest.mark.parametrize(
    ("scoped", "zero"),
    [
        pytest.param([L4, A, B, SEALED], True, id="all-pass"),
        pytest.param([L4, A, B, SEALED, _one("dev-A/1000000", "L1", "NOT RUN")], True,
                     id="other-not-run"),
        pytest.param([L4, A, SEALED], False, id="no-dev-B"),
        pytest.param([L4, A, WORLD, SEALED], False, id="one-world-for-dev-B"),
        pytest.param([L4, A, dataclasses.replace(WORLD, scope="dev-B"), SEALED], False,
                     id="reported-only"),
        pytest.param([L4, A, A, B, SEALED], False, id="dev-A-twice"),
        pytest.param([L4, A, B, SEALED, _one("train/0", "L12", "FAIL")], False, id="a-fail"),
        pytest.param([L4, A, B, SEALED, _one("between", "L5", "NOT RUN", required=True)], False,
                     id="required-not-run"),
        pytest.param([L4, A, B], False, id="no-sealed-materials"),
        pytest.param([L4, A, B, dataclasses.replace(SEALED, scope="dev-A/1000000")], False,
                     id="sealed-materials-in-a-world"),
    ],
)  # fmt: skip
def test_what_zero_leaks_means(scoped, zero):
    assert leaks_zero(scoped, ["dev-A", "dev-B"]) is zero


def test_what_did_not_run_is_named(three):
    named = {one["name"]: one for one in three["audit"]["not_run"]}
    assert named["L1"]["required"] is False
    assert named["L1"]["scopes"] == ["dev-A/1000000", "dev-B/2000000", "train/0"]
    assert named["sealed-materials"]["required"] is True
    assert "    L1, 이 감사가 돌리지 않는 것: " in render(three)


def test_not_run_keeps_reasons_and_requirements_separate():
    scoped = [
        Scoped("dev-A/1000000", report.bench.not_run("L3", "world unreadable")),
        Scoped("dev-B/2000000", report.bench.not_run("L3", "world unreadable")),
        Scoped("between", report.bench.not_run("L3", "world unreadable", required=True)),
        Scoped("dev-A/1000001", report.bench.not_run("L3", "no comparison")),
    ]
    assert report._not_run(scoped) == [
        {"name": "L3", "reason": "world unreadable", "required": False,
         "scopes": ["dev-A/1000000", "dev-B/2000000"]},
        {"name": "L3", "reason": "world unreadable", "required": True, "scopes": ["between"]},
        {"name": "L3", "reason": "no comparison", "required": False, "scopes": ["dev-A/1000001"]},
    ]


# --- 보고 입구 -----------------------------------------------------------------------


def _unexpected_audit(*_):
    pytest.fail("a world was audited before the report inputs were checked")


def test_build_refuses_swapped_dev_folders(made, counter, monkeypatch):
    first, second = made["dev-A"], made["dev-B"]
    swapped = [
        made["train"], dataclasses.replace(first, folder=second.folder),
        dataclasses.replace(second, folder=first.folder),
    ]
    monkeypatch.setattr(report, "audit_world", _unexpected_audit)
    with refused(LEDGER_MISMATCH, "seed"):
        build(swapped, counter)


def test_build_refuses_a_duplicate_partition_and_seed(made, counter, monkeypatch):
    monkeypatch.setattr(report, "audit_world", _unexpected_audit)
    world = made["dev-A"]
    with refused(LEDGER_MISMATCH, "duplicate", "dev-A/1000000"):
        build([world, world], counter)


@pytest.mark.parametrize(
    ("identity", "second_changes"),
    [
        ("world_id", {"world_sha256": "1" * 64}),
        ("world_sha256", {"world_id": "distinct-world-id"}),
    ],
    ids=["duplicate-world-id", "duplicate-world-hash"],
)
def test_build_refuses_duplicate_identity_globally_before_audit(
    made, counter, monkeypatch, identity, second_changes,
):
    first, original_second = made["dev-A"], made["dev-B"]
    second = dataclasses.replace(original_second, **{identity: getattr(first, identity)}, **second_changes)
    monkeypatch.setattr(report, "audit_world", _unexpected_audit)
    with refused(LEDGER_MISMATCH, "duplicate", identity):
        build([first, second], counter)


def test_build_refuses_the_exact_reused_world_reproduction_before_audit(made, counter, tmp_path, monkeypatch):
    worlds = [made["train"], made["dev-A"], made["dev-B"]]
    for world in (made["dev-A"], made["dev-B"]):
        worlds.extend(
            _copy_at_seed(world, tmp_path / f"{world.partition}-{world.seed + offset}", world.seed + offset)
            for offset in range(1, 5)
        )
    assert len(worlds) == 11
    assert len({world.world_sha256 for world in worlds}) == 3
    monkeypatch.setattr(report, "audit_world", _unexpected_audit)
    with refused(LEDGER_MISMATCH, "duplicate"):
        build(worlds, counter)


def test_build_refuses_a_copied_dev_a_as_a_lone_dev_b(made, counter, tmp_path, monkeypatch):
    copied = _copy_at_seed(made["dev-A"], tmp_path / "lone-dev-b", 2000000, partition="dev-B")
    monkeypatch.setattr(report, "audit_world", _unexpected_audit)
    with refused(LEDGER_MISMATCH, "world_id"):
        build([copied], counter)


def test_build_refuses_a_seed_outside_the_partition(made, counter, tmp_path, monkeypatch):
    folder = Path(shutil.copytree(made["dev-A"].folder, tmp_path / "copy"))
    outside = _as_dev_world(folder, "dev-A", 1000010, counter)
    monkeypatch.setattr(report, "audit_world", _unexpected_audit)
    with refused(BAD_REQUEST, "1000010", "P1 partition"):
        build([outside], counter)


@pytest.mark.parametrize("shape", ["none", "string", "iterator", "bad-item"], ids=["none", "string", "iterator", "bad-item"])
def test_build_refuses_invalid_world_sequences(made, counter, monkeypatch, shape):
    values = {
        "none": None,
        "string": "not a worlds sequence",
        "iterator": iter((made["dev-A"],)),
        "bad-item": [None],
    }
    monkeypatch.setattr(report, "audit_world", _unexpected_audit)
    with refused(BAD_REQUEST, "world"):
        build(values[shape], counter)


@pytest.mark.parametrize(
    "bad_counter",
    [
        pytest.param(None, id="none"),
        pytest.param(object(), id="missing-methods"),
        pytest.param(SimpleNamespace(count=1, record=lambda: {}), id="count-is-not-callable"),
        pytest.param(SimpleNamespace(count=lambda _: 1, record={}), id="record-is-not-callable"),
    ],
)
def test_build_refuses_a_counter_without_callable_methods(made, monkeypatch, bad_counter):
    monkeypatch.setattr(report, "audit_world", _unexpected_audit)
    with refused(BAD_REQUEST, "counter"):
        build([made["dev-A"]], bad_counter)


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("world_id", "another-world", "world_id"),
        ("world_sha256", "0" * 64, "world_sha256"),
        ("generator_version", "fcl-world-0.9", "generator_version"),
        ("split", "train", "split"),
        ("parameters", {"seed_range": "dev-B"}, "seed_range"),
        ("tokenizer", {"id": "other-tokenizer", "sha256": "0" * 64}, "tokenizer"),
    ],
)
def test_build_refuses_inconsistent_manifest_fields(
    made, counter, tmp_path, monkeypatch, field, value, reason,
):
    world = made["dev-A"]
    folder = Path(shutil.copytree(world.folder, tmp_path / "copy"))
    path = folder / files.WORLD_MANIFEST_NAME
    path.write_text(json.dumps({**files.read_world_manifest(folder), field: value}), encoding="utf-8")
    monkeypatch.setattr(report, "audit_world", _unexpected_audit)
    with refused(LEDGER_MISMATCH, reason):
        build([dataclasses.replace(world, folder=folder)], counter)


# --- 감사를 정말로 부르는가 ------------------------------------------------------------------


def test_the_checks_are_those_of_the_test_bed(three, made, counter):
    audit = audit_world(made["dev-A"].folder.resolve(), counter)
    found = [c for c in three["audit"]["checks"] if c["scope"] == "dev-A/1000000"]
    assert found == [
        {**check.to_record(), "scope": "dev-A/1000000", "required": check.required}
        for check in audit.checks
    ]
    assert three["known_limits"][0] == {"scope": "dev-A/1000000", **audit.about()}
    assert three["audit"]["failed"] == 0


def test_build_refuses_an_incomplete_world_audit(made, counter, monkeypatch):
    def without_contract(*args):
        audit = audit_world(*args)
        return dataclasses.replace(audit, checks=tuple(c for c in audit.checks if c.name != "contract"))

    monkeypatch.setattr(report, "audit_world", without_contract)
    with refused(LEDGER_MISMATCH, "dev-A/1000000", "contract"):
        build(list(made.values()), counter)


def test_a_successful_native_audit_has_its_full_fixed_check_list(successful_world_audit):
    assert successful_world_audit.world is not None
    assert {check.name for check in successful_world_audit.checks} >= set(SUCCESSFUL_WORLD_CHECKS)


def test_build_refuses_the_four_omitted_checks_from_a_successful_world_audit(
    made, counter, successful_world_audit, monkeypatch,
):
    missing = {"replay", "item-basis-file", "L11", "near-names"}
    checks = tuple(check for check in successful_world_audit.checks if check.name not in missing)
    incomplete = dataclasses.replace(successful_world_audit, checks=checks)
    monkeypatch.setattr(report, "audit_world", lambda *_: incomplete)
    with refused(LEDGER_MISMATCH, "dev-A/1000000", "item-basis-file", "L11", "near-names", "replay"):
        build([made["dev-A"]], counter)


@pytest.mark.parametrize("fallback", ["validity", "reported", "L3"], ids=["validity", "reported", "L3"])
def test_build_accepts_explicit_check_exception_failures(
    made, counter, successful_world_audit, monkeypatch, fallback,
):
    if fallback == "validity":
        checks = tuple(check for check in successful_world_audit.checks if check.name not in BASIS_CHECKS)
        checks += (Check("validity", None, "the check can be run", "FAIL", "stopped at ValueError"),)
    elif fallback == "reported":
        measurements = {
            "new-name-rule", "session-start-as-switch", "label-distribution", "piece-lengths",
            "evidence-density",
        }
        checks = tuple(check for check in successful_world_audit.checks if check.name not in measurements)
        checks += (Check("reported", None, "the check can be run", "FAIL", "stopped at ValueError"),)
    else:
        checks = tuple(
            dataclasses.replace(check, status="FAIL", reason="stopped at ValueError")
            if check.name == fallback else check
            for check in successful_world_audit.checks
        )
    exceptional = dataclasses.replace(successful_world_audit, checks=checks)
    monkeypatch.setattr(report, "audit_world", lambda *_: exceptional)

    record = build([made["dev-A"]], counter)
    assert record["audit"]["failed"] >= 1
    assert any(check["name"] == fallback and check["status"] == "FAIL" for check in record["audit"]["checks"])


def test_build_accepts_the_documented_replay_failure_fallback(made, counter, monkeypatch):
    import fcl.bench.audit.worlds as bench_worlds

    def cannot_replay(*_):
        raise ValueError("replay stopped")

    with monkeypatch.context() as patcher:
        patcher.setattr(bench_worlds, "load_world", cannot_replay)
        failed = audit_world(made["dev-A"].folder.resolve(), counter)
    assert failed.world is None
    assert next(check for check in failed.checks if check.name == "replay").status == "FAIL"
    monkeypatch.setattr(report, "audit_world", lambda *_: failed)

    record = build([made["dev-A"]], counter)
    assert _checks(record, "replay", "dev-A/1000000")[0]["status"] == "FAIL"


def test_build_accepts_the_documented_contract_failure_fallback(made, counter, successful_world_audit, monkeypatch):
    not_run = report.bench.NOT_RUN
    checks = []
    for check in successful_world_audit.checks:
        if check.name == "contract":
            checks.append(Check("contract", {"violations": 1}, check.criterion, "FAIL", "bad world"))
        elif check.name in {"replay", "item-basis-file", "validity", "reported"} or check.name in BASIS_CHECKS:
            continue
        else:
            checks.append(Check(check.name, None, check.criterion, not_run, "the contract check failed"))
    failed = dataclasses.replace(successful_world_audit, checks=tuple(checks), world=None)
    monkeypatch.setattr(report, "audit_world", lambda *_: failed)

    record = build([made["dev-A"]], counter)
    assert _checks(record, "contract", "dev-A/1000000")[0]["status"] == "FAIL"


@pytest.mark.parametrize(
    ("call", "name", "scope"),
    [
        ("merged_surface", "L3", "dev-A"),
        ("audit_splits", "L10", "between"),
        ("between_bands", "L10-context-overlap", "between"),
    ],
)
def test_build_refuses_an_incomplete_group_audit(made, counter, monkeypatch, call, name, scope):
    original = getattr(report, call)

    def without_check(*args):
        return [check for check in original(*args) if check.name != name]

    monkeypatch.setattr(report, call, without_check)
    with refused(LEDGER_MISMATCH, scope, name):
        build(list(made.values()), counter)


def test_a_changed_piece_is_a_fail(broken):
    assert broken["audit"]["failed"] >= 1
    assert broken["audit"]["leaks_zero"] is False
    assert _checks(broken, "contract", "dev-A/1000000")[0]["status"] == "FAIL"
    assert exit_code(broken) == 1


def test_a_partition_with_a_broken_world_is_not_judged_or_merged(broken):
    (surface,) = _checks(broken, "L3", "dev-A")
    assert (surface["status"], surface["required"]) == ("NOT RUN", True)
    assert _checks(broken, "L10", "between")[-1]["status"] == "NOT RUN"
    assert broken["identifiable"]["not_summarized"] == ["dev-A"]
    assert {one["partition"] for one in broken["identifiable"]["summary"]} == {"train", "dev-B"}
    text = render(broken)
    assert "dev-A: 읽지 못한 세계가 있어 합치지 않았다" in text
    assert "    contract [dev-A/1000000]" in text
    assert "세계 단위의 겹침" not in text


def test_five_worlds_are_judged_and_four_are_not(made, counter, tmp_path):
    audit = audit_world(made["dev-A"].folder.resolve(), counter)
    judged = {check.name: check for check in merged_surface([audit] * 5)}
    assert judged["L3"].status in ("PASS", "FAIL")
    assert judged["L3"].value["worlds"] == 5
    assert "L3-limits" not in judged

    few = {check.name: check for check in merged_surface([audit] * 4)}
    assert few["L3"].status == "REPORT"
    assert (few["L3-limits"].status, few["L3-limits"].required) == ("NOT RUN", True)

    copy = tmp_path / "copy"
    shutil.copytree(made["dev-A"].folder, copy)
    (copy / "learner/cuts.json").unlink()
    lost = audit_world(copy.resolve(), counter)
    assert lost.world is None
    (check,) = merged_surface([audit] * 5 + [lost])
    assert (check.name, check.status, check.required) == ("L3", "NOT RUN", True)


# --- 재생과 종료 코드 ----------------------------------------------------------------------


def test_a_world_made_again_is_the_same(made, counter, tmp_path):
    world = made["dev-A"]
    assert replayed(world, counter, tmp_path / "same") == {
        "partition": "dev-A", "seed": 1000000, "world_sha256": world.world_sha256, "same": True,
    }  # fmt: skip


def test_a_replay_that_differs_is_told(made, counter, tokenizer_folder, tmp_path, monkeypatch):
    world = made["dev-A"]
    other = dataclasses.replace(world, world_sha256="0" * 64)
    found = replayed(other, counter, tmp_path / "hash")
    assert found["same"] is False and world.world_sha256 in found["reason"]

    drifted = TokenCounter(tokenizer_folder, tokenizer_id=f"{counter.id}-drift")

    def make_with_drift(name, seed, counter, folder):
        return make_world(name, seed, drifted if folder.name == "second" else counter, folder)

    monkeypatch.setattr(worlds, "make_world", make_with_drift)
    output = tmp_path / "drift"
    found = replayed(world, counter, output)
    assert found["same"] is False and "tokenizer" in found["reason"]
    assert "the two world folders" in found["reason"]
    first = files.read_world_manifest(output / "first")
    second = files.read_world_manifest(output / "second")
    assert first["world_sha256"] == world.world_sha256
    assert first["tokenizer"] == counter.record()
    assert second["tokenizer"] == drifted.record()


@pytest.mark.parametrize("leaf", ["first", "second"], ids=["first", "second"])
def test_replay_of_a_missing_original_is_refused_before_any_world_is_made(
    made, counter, tmp_path, monkeypatch, leaf,
):
    output = tmp_path / "out"
    missing = dataclasses.replace(made["dev-A"], folder=output / leaf)
    calls = []
    monkeypatch.setattr(report.world_folders, "make_world", lambda *args, **kwargs: calls.append(args))

    found = replayed(missing, counter, output)
    assert found["same"] is False
    assert calls == []
    assert not output.exists()


@pytest.mark.parametrize(
    "overlap",
    [
        "equal",
        "original-ancestor",
        "original-is-first",
        "original-is-second",
        "first-ancestor",
        "second-ancestor",
        "resolved-alias",
    ],
)
def test_replay_refuses_resolved_path_overlaps_before_any_world_is_made(
    made, counter, tmp_path, monkeypatch, overlap,
):
    output = tmp_path / "out"
    source = tmp_path / "source"
    if overlap == "equal":
        output = Path(shutil.copytree(made["dev-A"].folder, tmp_path / "same"))
        source = output
    elif overlap == "original-ancestor":
        source = Path(shutil.copytree(made["dev-A"].folder, tmp_path / "original"))
        output = source / "replay"
    elif overlap in ("original-is-first", "original-is-second"):
        output.mkdir()
        leaf = "first" if overlap == "original-is-first" else "second"
        source = Path(shutil.copytree(made["dev-A"].folder, output / leaf))
    elif overlap == "resolved-alias":
        source = made["dev-A"].folder.resolve()
        alias = tmp_path / "alias"
        alias.symlink_to(source, target_is_directory=True)
        world = dataclasses.replace(made["dev-A"], folder=source)
        output = alias / "replay"
    else:
        output.mkdir()
        leaf = "first" if overlap == "first-ancestor" else "second"
        source = Path(shutil.copytree(made["dev-A"].folder, output / leaf / "nested"))
    if overlap != "resolved-alias":
        world = dataclasses.replace(made["dev-A"], folder=source)
    calls = []
    monkeypatch.setattr(report.world_folders, "make_world", lambda *args, **kwargs: calls.append(args))

    with refused(BAD_REQUEST, "overlaps"):
        replayed(world, counter, output)
    assert calls == []


@pytest.mark.parametrize("change", ["deleted", "cuts", "token-counts"])
def test_replay_detects_changes_to_the_original(made, counter, tmp_path, change):
    folder = Path(shutil.copytree(made["dev-A"].folder, tmp_path / "original"))
    world = dataclasses.replace(made["dev-A"], folder=folder)
    if change == "deleted":
        shutil.rmtree(folder)
        changed_file = files.WORLD_MANIFEST_NAME
    else:
        changed_file = files.CUTS_FILE if change == "cuts" else files.token_counts_file(counter.id)
        path = folder / changed_file
        path.write_bytes(path.read_bytes() + b"\n")
    found = replayed(world, counter, tmp_path / "replay")
    assert found["same"] is False
    assert changed_file in found["reason"]


def test_a_replay_of_a_wrong_pair_is_refused(made, counter, tmp_path):
    with refused(BAD_REQUEST, "1000000"):
        replayed(dataclasses.replace(made["dev-A"], partition="dev-B"), counter, tmp_path / "w")


def test_the_exit_code(three):
    same = {"partition": "dev-A", "seed": 1000000, "world_sha256": "0" * 64, "same": True}
    differs = {**same, "same": False, "reason": "another hash"}
    assert exit_code({**three, "replay": [same]}) == 4
    assert exit_code({**three, "replay": [same, differs]}) == 1
    assert "dev-A/1000000: 어긋났다: another hash" in render({**three, "replay": [differs]})
    assert "종료 코드: 4\n" in render({**three, "replay": [same]})


# --- 명령 ---------------------------------------------------------------------------


def _run(*arguments):
    return subprocess.run(
        [sys.executable, "-m", "fcl.model.data_ext", *map(str, arguments)],
        cwd=ROOT, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True, text=True,
    )  # fmt: skip


@pytest.fixture(scope="module")
def ran(tokenizer_folder, counter, tmp_path_factory):
    out = tmp_path_factory.mktemp("command") / "out"
    done = _run("--tokenizer", tokenizer_folder, "--out", out, "--train", 1, "--dev", 1)
    return done, out


def test_the_command_writes_the_report(ran, made):
    done, out = ran
    assert done.returncode == 4, done.stderr
    record = json.loads((out / "report.json").read_bytes())
    assert set(record) == TOP
    assert record["schema_version"] == "fcl.model.data-report/v0"
    assert {
        name: [(one["seed"], one["world_sha256"]) for one in worlds]
        for name, worlds in record["partitions"].items()
    } == {name: [(world.seed, world.world_sha256)] for name, world in made.items()}
    assert [(one["partition"], one["seed"], one["same"]) for one in record["replay"]] == [
        ("train", 0, True), ("dev-A", 1000000, True), ("dev-B", 2000000, True),
    ]  # fmt: skip
    assert sorted(path.name for path in (out / "worlds").iterdir()) == [
        "dev-A-1000000", "dev-B-2000000", "train-0",
    ]  # fmt: skip
    assert (out / "report.txt").read_text(encoding="utf-8") == render(record)


def test_the_command_copies_the_test_only_tokenizer_marker(ran, tokenizer_folder, counter, tmp_path):
    unmarked = json.loads((ran[1] / "report.json").read_bytes())
    assert unmarked["tokenizer"] == {**counter.record(), "random_init_marker": False}

    marked = tmp_path / "tokenizer"
    marked.mkdir()
    shutil.copyfile(tokenizer_folder / "tokenizer.json", marked / "tokenizer.json")
    (marked / tiny_model.MARKER_NAME).write_text('{"seed": 0}', encoding="utf-8")
    out = tmp_path / "out"
    done = _run("--tokenizer", marked, "--out", out, "--train", 1, "--dev", 1)
    assert done.returncode == 4, done.stderr
    record = json.loads((out / "report.json").read_bytes())
    assert record["tokenizer"] == {**counter.record(), "random_init_marker": True}
    assert "시험용 소형 tokenizer다" in (out / "report.txt").read_text(encoding="utf-8")


def test_a_small_report_does_not_say_zero_leaks(ran):
    record = json.loads((ran[1] / "report.json").read_bytes())
    assert (record["audit"]["failed"], record["audit"]["leaks_zero"]) == (0, False)
    for band in ("dev-A", "dev-B"):
        (check,) = _checks(record, "L3-limits", band)
        assert (check["status"], check["required"]) == ("NOT RUN", True)
        assert "5 dev worlds" in check["reason"]
    assert all({"scope", "required"} <= set(check) for check in record["audit"]["checks"])
    assert [one["scope"] for one in record["known_limits"]] == [
        "train/0", "dev-A/1000000", "dev-B/2000000",
    ]  # fmt: skip
    assert all(one["known_limits"]["cells"] for one in record["known_limits"])


def test_both_files_say_what_did_not_run(ran, counter):
    record = json.loads((ran[1] / "report.json").read_bytes())
    text = (ran[1] / "report.txt").read_text(encoding="utf-8")
    assert "sealed와의 대조는 NOT RUN" in record["notes"]
    assert "sealed와의 대조는 NOT RUN\n" in text
    assert "관측 0/1/3/10의 칸은 생성기에 없어 NOT RUN" in text
    assert "누수 0건: 거짓\n" in text
    assert counter.id in text
    assert text.endswith("\n") and not text.endswith("\n\n")
    assert not any(mark in text for mark in ("|", "<br", "**", "$"))


@pytest.mark.parametrize(
    "note",
    [
        "같은 case의 학습곡선인 것처럼 보고하지 않는다(docs/08-evaluation.md).",
        "식별 가능 질의 비율은 재료의 성질이고 모델의 점수가 아니다.",
        "이 생성기의 세계에서 transfer와 unknown의 점수는 근거로 쓰지 않는다.",
    ],
)
def test_both_files_keep_the_evaluation_rules(ran, note):
    out = ran[1]
    record = json.loads((out / "report.json").read_bytes())
    assert any(note in line for line in record["notes"])
    assert note in (out / "report.txt").read_text(encoding="utf-8")


def test_the_head_says_whose_tokenizer_it_is(three):
    assert command.RANDOM_INIT_MARKER == tiny_model.MARKER_NAME
    tokenizer = three["tokenizer"]
    marked = render({**three, "tokenizer": {**tokenizer, "random_init_marker": True}})
    assert "시험용 소형 tokenizer다" in marked.split("기댄 가정")[0]
    bare = render({**three, "tokenizer": {**tokenizer, "random_init_marker": False}})
    assert "이 명령이 확인하지 않았다" in bare.split("기댄 가정")[0]


def test_the_head_separates_generation_and_audit_and_shows_failures(broken):
    head = render(broken).split("기댄 가정")[0]
    assert f"세계 생성 출처 fcl.bench.data.writer ({broken['generator_version']})" in head
    assert f"감사 tokenizer {broken['tokenizer']['id']}" in head
    assert "개별 세계 확인 실패 dev-A/1000000" in head
    assert "생략한 점검 수치와 전체 known_limits는 report.json에 있다" in head


@pytest.mark.parametrize("wrong", [("--dev", 11), ("--dev", 0), ("--train", 0)])
def test_a_wrong_number_of_worlds_makes_nothing(tokenizer_folder, tmp_path, capsys, wrong):
    out = tmp_path / "out"
    given = ["--tokenizer", str(tokenizer_folder), "--out", str(out), *map(str, wrong)]
    assert command.main(given) == 2
    assert "count must be an integer" in capsys.readouterr().err
    assert not out.exists()


def test_a_wrong_folder_makes_nothing(tokenizer_folder, tmp_path, capsys):
    there = tmp_path / "there"
    there.mkdir()
    assert command.main(["--tokenizer", str(tokenizer_folder), "--out", str(there)]) == 2
    assert "already exists" in capsys.readouterr().err
    out = tmp_path / "out"
    assert command.main(["--tokenizer", str(tmp_path / "none"), "--out", str(out)]) == 2
    assert "tokenizer.json" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == [there] and list(there.iterdir()) == []


def test_the_command_refuses_before_it_makes_anything(tokenizer_folder, tmp_path):
    done = _run("--tokenizer", tokenizer_folder, "--out", tmp_path / "out", "--dev", 11)
    assert (done.returncode, list(tmp_path.iterdir())) == (2, [])


def test_importing_the_report_does_not_load_heavy_modules():
    program = (
        "import sys, fcl.model.data_ext.report; "
        "print([n for n in ('torch', 'transformers', 'numpy') if n in sys.modules])"
    )
    done = subprocess.run(
        [sys.executable, "-c", program], cwd=ROOT, capture_output=True, text=True, check=True
    )
    assert done.stdout == "[]\n"

"""앞 칸의 예측을 옮기는 규칙(`carry.plan_carry`)과 그 기록 `carried.jsonl`, 그리고 import의 경계.

기대값은 손으로 정한 것이다. `base`의 요청은 조각을 보지 않아 같은 문항이면 칸마다 같고, 그래서 칸마다
문항 목록과 선택지만 바꾸면 어느 것이 옮겨지는지 손으로 셀 수 있다. 모델을 부르지 않는다.
"""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

import fcl
from fcl.bench.arms import carry
from fcl.bench.arms.carry import (
    CARRIED_FILE,
    CARRY_ARMS,
    Carried,
    CarryPlan,
    Cell,
    plan_carry,
    read_carried,
    write_carried,
)
from fcl.contracts.errors import FormatError
from fcl.contracts.files import Piece, Question

OPTIONS = ("glowed", "froze", "sank", "rang", "not stated")
OTHER = ("glowed", "froze", "sank", "hummed", "not stated")


def q(number: int, options=OPTIONS) -> Question:
    return Question(f"q{number}", f"What happened at place {number}?", options)


def pieces(count: int) -> list[Piece]:
    return [Piece("s1", n, f"p{n}", f"Piece {n}.") for n in range(1, count + 1)]


def cells(*questions: list[Question]) -> list[Cell]:
    """작은 칸부터. 조각 수는 1, 2, 3으로 늘어난다(`base`는 보지 않는다)."""
    tiers = ("in", "near", "over2")
    return [
        Cell(tier, pieces(number), found)
        for number, (tier, found) in enumerate(zip(tiers, questions, strict=False), start=1)
    ]


def plan(*questions, arm="base", mode="gen", template=True) -> CarryPlan:
    return plan_carry(arm, cells(*questions), mode, chat_template=template)


def moved(found: CarryPlan) -> list[tuple[str, str, str]]:
    return [(c.item_id, c.tier, c.source_tier) for c in found.carried]


def test_only_base_and_oracle_evidence_carry():
    assert CARRY_ARMS == ("base", "oracle-ctx")


@pytest.mark.parametrize("mode", ["gen", "choice-gen", "choice-pmi"])
@pytest.mark.parametrize("template", [False, True])
def test_the_third_tier_takes_a_question_from_where_it_was_asked(mode, template):
    found = plan(
        [q(1)], [q(1), q(2)], [q(1), q(2), q(3)], mode=mode, template=template
    )
    assert moved(found) == [
        ("q1", "near", "in"), ("q1", "over2", "in"), ("q2", "over2", "near"),
    ]  # fmt: skip
    assert found.reasked == ()


def test_a_tier_of_only_movable_questions_is_asked_again():
    found = plan([q(1), q(2)], [q(1), q(2)])
    assert found == CarryPlan(carried=(), reasked=("near",))


def test_the_source_stays_the_smallest_tier_after_a_reasked_tier():
    found = plan([q(1), q(2)], [q(1), q(2)], [q(1), q(2), q(3)])
    assert moved(found) == [("q1", "over2", "in"), ("q2", "over2", "in")]
    assert found.reasked == ("near",)


def test_the_first_question_of_a_tier_alone_is_not_flagged():
    assert plan([q(1)], [q(2)], [q(3)]) == CarryPlan()
    assert plan([q(1)], [], [q(1), q(2)]) == CarryPlan(
        carried=(Carried("q1", "over2", "in"),), reasked=()
    )


@pytest.mark.parametrize(("mode", "carried"), [("gen", True), ("choice-gen", False),
                                              ("choice-pmi", False)])  # fmt: skip
def test_a_question_with_other_options_is_another_request(mode, carried):
    found = plan([q(1)], [q(1, OTHER), q(2)], mode=mode)
    assert moved(found) == ([("q1", "near", "in")] if carried else [])


@pytest.mark.parametrize("mode", ["choice-gen", "choice-pmi"])
def test_the_source_is_the_tier_that_asked_the_same_request(mode):
    found = plan([q(1)], [q(1, OTHER)], [q(1, OTHER), q(2)], mode=mode)
    assert moved(found) == [("q1", "over2", "near")]


@pytest.mark.parametrize("arm", ["ctx-full", "rag", "oracle-ctx+k", "oracle-ctx-fill"])
def test_an_arm_outside_carry_arms_moves_nothing(arm):
    assert plan([q(1)], [q(1)], [q(1), q(2)], arm=arm) == CarryPlan()


@pytest.mark.parametrize(
    "tiers",
    [("near", "in"), ("in", "in"), ("in", "nowhere")],
)
def test_the_tiers_go_up_once_each(tiers):
    given = [Cell(tier, [], [q(1)]) for tier in tiers]
    for arm in ("base", "ctx-full"):
        with pytest.raises(FormatError):
            plan_carry(arm, given, "gen", chat_template=True)


def test_a_question_comes_once_in_a_tier():
    with pytest.raises(FormatError):
        plan([q(1), q(1, OTHER)])


# --- carried.jsonl -----------------------------------------------------------------


def test_the_records_are_written_and_read_back(tmp_path):
    path = tmp_path / CARRIED_FILE
    records = [Carried("q1", "near", "in"), Carried("q2", "over2", "near")]
    write_carried(path, records)
    assert path.read_bytes() == (
        b'{"item_id":"q1","source_tier":"in","tier":"near"}\n'
        b'{"item_id":"q2","source_tier":"near","tier":"over2"}\n'
    )
    assert read_carried(path) == records
    write_carried(path, [])
    assert path.read_bytes() == b"" and read_carried(path) == []


BAD_RECORDS = {
    "carried twice": [Carried("q1", "over2", "in"), Carried("q1", "over2", "near")],
    "same tier": [Carried("q1", "near", "near")],
    "bigger source": [Carried("q1", "near", "over2")],
    "carried source": [Carried("q1", "near", "in"), Carried("q1", "over2", "near")],
    "unknown tier": [Carried("q1", "later", "in")],
    "bad id": [Carried("q 1", "near", "in")],
}


@pytest.mark.parametrize("records", BAD_RECORDS.values(), ids=BAD_RECORDS)
def test_a_wrong_record_is_neither_written_nor_read(tmp_path, records):
    path = tmp_path / CARRIED_FILE
    with pytest.raises(FormatError):
        write_carried(path, records)
    assert not path.exists()
    path.write_bytes(
        b"".join(
            f'{{"item_id":"{r.item_id}","source_tier":"{r.source_tier}",'
            f'"tier":"{r.tier}"}}\n'.encode()
            for r in records
        )
    )
    with pytest.raises(FormatError):
        read_carried(path)


@pytest.mark.parametrize(
    "data",
    [
        b'{"item_id":"q1","source_tier":"in","tier":"near","answer":"x"}\n',
        b'{"item_id":"q1","tier":"near"}\n',
        b'{"item_id":"q1","source_tier":"in","tier":"near"}',
        b'["q1","near","in"]\n',
        b"\n",
    ],
    ids=["unknown key", "missing key", "no newline", "not an object", "empty line"],
)
def test_a_file_outside_the_closed_form_is_refused(tmp_path, data):
    path = tmp_path / CARRIED_FILE
    path.write_bytes(data)
    with pytest.raises(FormatError):
        read_carried(path)


def test_an_unreadable_file_is_not_an_empty_one(tmp_path):
    with pytest.raises(FileNotFoundError):
        read_carried(tmp_path / CARRIED_FILE)
    with pytest.raises(IsADirectoryError):
        read_carried(tmp_path)


# --- import의 경계 ------------------------------------------------------------------


def test_importing_the_pure_modules_loads_no_torch():
    """채점기와 묶음 실행이 쓴다. 조립기가 쓰는 것도 올리지 않는다."""
    code = (
        "import sys\n"
        "import fcl.bench.arms.carry, fcl.bench.arms.manifest, fcl.bench.arms.adapter\n"
        "bad = ('torch', 'transformers', 'fcl.bench.data', 'fcl.bench.eval', 'fcl.model')\n"
        "found = [n for n in sys.modules if n in bad or n.startswith(tuple(b + '.' for b in bad))]\n"
        "print(found)\n"
    )
    root = str(Path(fcl.__file__).resolve().parents[1])
    environ = {**os.environ, "PYTHONPATH": root, "PYTHONDONTWRITEBYTECODE": "1"}
    done = subprocess.run(
        [sys.executable, "-c", code], env=environ, capture_output=True, text=True, timeout=60
    )
    assert (done.returncode, done.stdout) == (0, "[]\n"), done.stderr


def test_the_arm_package_imports_no_data_eval_or_model_code():
    folder = Path(carry.__file__).parent
    sources = sorted(path for path in folder.iterdir() if path.suffix == ".py")
    assert {path.name for path in sources} >= {"adapter.py", "base.py", "carry.py", "ctx_full.py"}
    forbidden = ("fcl.bench.data", "fcl.bench.eval", "fcl.model", "torch", "transformers")
    for path in sources:
        for node in ast.walk(ast.parse(path.read_bytes())):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                names = [base, *(f"{base}.{alias.name}" for alias in node.names)]
            else:
                continue
            for name in names:
                assert not any(name == b or name.startswith(f"{b}.") for b in forbidden), (
                    path.name,
                    name,
                )

"""받은 근거의 목록과 원인마다의 움직임(docs/07-state-and-storage.md 1절과 2절).

root의 기대값은 정규 JSON의 글자를 손으로 적어 hashlib로 낸다. 원인의 목록도 여기 다시 적는다.
"""

from __future__ import annotations

import dataclasses
import hashlib
import subprocess
import sys
from collections import UserList
from pathlib import Path

import pytest

from fcl.contracts.adapter import GeneratedText, SourcePiece
from fcl.contracts.clock import Mark
from fcl.contracts.errors import BAD_REQUEST, CLOCK_MISMATCH, LEDGER_MISMATCH, ContractError
from fcl.model.contracts.clocks import (
    Clocks,
    Experience,
    OptimizerStep,
    RecursionIndex,
    SleepIndex,
    TokenPosition,
    check_transition,
)
from fcl.model.contracts.source import Evidence, check_evidence, check_used_roots
from tests.p1.contract.confusion import confusion
from tests.p1.contract.test_clocks import BODY, MISPLACED, refused


def sha(canonical):
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


P1_BLUE = sha('{"piece_id":"p1","text":"The lamp is blue."}')
P1_RED = sha('{"piece_id":"p1","text":"The lamp is red."}')
P2_BLUE = sha('{"piece_id":"p2","text":"The lamp is blue."}')
NO_ID_BLUE = sha('{"piece_id":null,"text":"The lamp is blue."}')
NO_ID_KOREAN = sha('{"piece_id":null,"text":"등불은 파랗다."}')
A, B, C, D = "a1" * 32, "b2" * 32, "c3" * 32, "d4" * 32


def piece(text, piece_id="p1", **rest):
    record = {"kind": "obs", "text": text, **rest}
    if piece_id is not None:
        record["piece_id"] = piece_id
    return SourcePiece.from_payload(record)


def received(*pieces, evidence=None):
    """차례로 받은 결과. 맞는 관측이 거부되면 단언의 실패다."""
    evidence = evidence or Evidence()
    for one in pieces:
        try:
            evidence = evidence.receive(one)
        except ContractError as error:
            raise AssertionError(f"an observation was refused: {error}") from error
    return evidence


# --- 같은 입력과 다른 입력 -----------------------------------------------------------------


@confusion("resend-not-root")
def test_a_resent_piece_is_the_same_root():
    blue, other = piece("The lamp is blue."), piece("The lamp is blue.", "p2")
    evidence = received(blue, blue)
    assert (evidence.roots, evidence.experience) == ((P1_BLUE,), Experience(1))
    evidence = received(blue, other, blue, piece("The lamp is red."), blue)
    assert evidence.roots == (P1_BLUE, P2_BLUE, P1_RED)
    assert evidence.experience == Experience(3)


@confusion("resend-not-root")
def test_only_the_id_and_the_text_make_the_root():
    evidence = received(
        piece("The lamp is blue.", session="day-1", seq=1),
        piece("The lamp is blue.", session="day-2", seq=9),
        piece("The lamp is blue.", kind="doc"),
    )
    assert (evidence.roots, evidence.experience) == ((P1_BLUE,), Experience(1))


@confusion("resend-not-root")
def test_the_same_text_without_an_id_is_one_root():
    evidence = received(piece("The lamp is blue.", None), piece("The lamp is blue.", None))
    assert (evidence.roots, evidence.experience) == ((NO_ID_BLUE,), Experience(1))


@confusion("resend-not-root")
@pytest.mark.parametrize("piece_id", ["p1", None])
def test_a_resend_gives_back_the_very_same_list(piece_id):
    evidence = received(piece("The lamp is blue.", piece_id))
    again = received(piece("The lamp is blue.", piece_id), evidence=evidence)
    assert again is evidence


@confusion("same-id-not-same-root")
def test_another_text_or_another_id_is_another_root():
    evidence = Evidence()
    for count, (one, root) in enumerate(
        [
            (piece("The lamp is blue."), P1_BLUE),
            (piece("The lamp is red."), P1_RED),
            (piece("The lamp is blue.", "p2"), P2_BLUE),
            (piece("The lamp is blue.", None), NO_ID_BLUE),
            (piece("등불은 파랗다.", None), NO_ID_KOREAN),
        ],
        start=1,
    ):
        evidence = received(one, evidence=evidence)
        assert evidence.roots[-1] == root
        assert (len(evidence.roots), evidence.experience) == (count, Experience(count))


@confusion("same-id-not-same-root")
def test_a_changed_text_does_not_pass_as_a_resend():
    first = piece("The lamp is blue.")
    changed = dataclasses.replace(first, text="The lamp is red.")
    assert changed.root_id == P1_BLUE
    for evidence in (received(first), Evidence()):
        before = evidence.roots
        with refused(LEDGER_MISMATCH, "root_id"):
            evidence.receive(changed)
        assert evidence.roots == before


# --- 관측이 아닌 것 ----------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class Interpretation(SourcePiece):
    origin: str = dataclasses.field(default="generated", init=False)


@dataclasses.dataclass(frozen=True)
class IndexEntry(SourcePiece):
    origin: str = dataclasses.field(default="derived", init=False)


@confusion("generated-not-observed")
@pytest.mark.parametrize(
    "value",
    [
        GeneratedText("The lamp is blue.", (P1_RED,)),
        Interpretation(P1_BLUE, "obs", "The lamp is blue.", "p1"),
        IndexEntry(P1_BLUE, "obs", "The lamp is blue.", "p1"),
    ],
    ids=["GeneratedText", "generated-subclass", "derived-subclass"],
)
def test_what_the_model_made_is_not_an_observation(value):
    for evidence in (received(piece("The lamp is red.")), received(piece("The lamp is blue."))):
        before = evidence.roots
        with refused(BAD_REQUEST, type(value).__name__):
            evidence.receive(value)
        assert evidence.roots == before


@pytest.mark.parametrize(
    "value", ["The lamp is blue.", {"piece_id": "p1", "text": "The lamp is blue."}, None]
)
def test_only_a_source_piece_is_received(value):
    evidence = received(piece("The lamp is red."))
    with refused(BAD_REQUEST, type(value).__name__):
        evidence.receive(value)
    assert evidence.roots == (P1_RED,)


@pytest.mark.parametrize("root", [P1_RED, A, "", None])
def test_a_wrong_root_id_is_refused_without_showing_the_text(root):
    with pytest.raises(ContractError, match=f"^{LEDGER_MISMATCH}:.*root_id") as caught:
        Evidence().receive(SourcePiece(root, "obs", "The lamp is blue.", "p1"))
    assert "lamp" not in str(caught.value)


@pytest.mark.parametrize(
    "field, canonical, text, piece_id",
    [
        ("text", '{"piece_id":"p1","text":"1"}', 1, "p1"),
        ("text", '{"piece_id":"p1","text":""}', "", "p1"),
        ("text", '{"piece_id":"p1","text":null}', None, "p1"),
        ("piece_id", '{"piece_id":"7","text":"The lamp is blue."}', "The lamp is blue.", 7),
        ("piece_id", '{"piece_id":"","text":"The lamp is blue."}', "The lamp is blue.", ""),
        ("piece_id", '{"piece_id":"p1\\n","text":"The lamp"}', "The lamp", "p1\n"),
        ("piece_id", '{"piece_id":"p 1","text":"The lamp is blue."}', "The lamp is blue.", "p 1"),
    ],
)  # fmt: skip
def test_the_form_of_a_piece_is_checked_before_its_root(field, canonical, text, piece_id):
    # root_id는 그 값의 정규 JSON과 맞다. 그래서 꼴의 검사만이 이것을 막는다.
    with refused(BAD_REQUEST, field):
        Evidence().receive(SourcePiece(sha(canonical), "obs", text, piece_id))


@pytest.mark.parametrize(
    "field, text, piece_id",
    [
        ("text", 1, "p1"),
        ("text", "", "p1"),
        ("text", None, "p1"),
        ("piece_id", "The lamp is blue.", 7),
        ("piece_id", "The lamp is blue.", ""),
        ("piece_id", "The lamp is blue.", "p 1"),
        ("piece_id", "The lamp is blue.", "p1\n"),
    ],
)
def test_a_wrong_form_is_reported_before_a_wrong_root(field, text, piece_id):
    # 꼴과 root_id가 함께 틀렸다. 먼저 보는 것은 꼴이다.
    with refused(BAD_REQUEST, field):
        Evidence().receive(SourcePiece("0" * 64, "obs", text, piece_id))


def test_a_number_and_its_text_would_share_a_root():
    assert piece("1").root_id == piece(1).root_id == sha('{"piece_id":"p1","text":"1"}')
    assert received(piece("1")).experience == Experience(1)


# --- 목록을 직접 만들기 -------------------------------------------------------------------


@pytest.mark.parametrize(
    "roots",
    [
        (A, A),
        (A, B, A),
        ("A1" * 32,),
        (A[:-1],),
        (A + "a",),
        (A + "\n",),
        ("g" * 64,),
        (A, ""),
        (A, None),
        (7,),
        [A],
        {A},
        A,
        None,
    ],
)
def test_the_list_holds_distinct_hashes_in_a_tuple(roots):
    with refused(BAD_REQUEST, "roots"):
        Evidence(roots)


def test_a_right_list_is_accepted_and_frozen():
    assert (Evidence().roots, Evidence().experience) == ((), Experience(0))
    evidence = Evidence((B, A))
    assert (evidence.roots, evidence.experience) == ((B, A), Experience(2))
    with pytest.raises(dataclasses.FrozenInstanceError):
        evidence.roots = (A,)


# --- 원인마다의 움직임 --------------------------------------------------------------------

NOT_OBSERVE = ("resend", "read", "replay", "loop", "update", "sleep", "resume")


def test_an_observation_adds_one_root_at_the_end():
    assert check_evidence(Evidence((A, B)), Evidence((A, B, C)), "observe") is None
    assert check_evidence(Evidence(), Evidence((A,)), "observe") is None
    for before, after in (
        ((), ()),
        ((), (A, B)),
        ((A, B), (A, B)),
        ((A, B), (A, B, C, D)),
        ((A, B), (B, A, C)),
        ((A, B), (C, A, B)),
        ((A, B), (A, D, C)),
        ((A, B), (A, C)),
        ((A, B), (A,)),
    ):
        with refused(LEDGER_MISMATCH, "observe"):
            check_evidence(Evidence(before), Evidence(after), "observe")


@confusion("internal-not-evidence")
@pytest.mark.parametrize("cause", NOT_OBSERVE)
def test_no_other_cause_adds_a_root(cause):
    for after in ((A, B, C), (A, B, C, D)):
        with refused(LEDGER_MISMATCH, cause):
            check_evidence(Evidence((A, B)), Evidence(after), cause)


@pytest.mark.parametrize("cause", NOT_OBSERVE)
def test_every_other_cause_keeps_the_roots(cause):
    assert check_evidence(Evidence((A, B)), Evidence((A, B)), cause) is None
    assert check_evidence(Evidence(), Evidence(), cause) is None
    for after in ((A,), (B,), (), (A, C), (C, B), (B, A)):
        with refused(LEDGER_MISMATCH, cause):
            check_evidence(Evidence((A, B)), Evidence(after), cause)


@pytest.mark.parametrize("cause", ["", "forward", "Observe", None, 3, ["observe"]])
def test_an_unknown_cause_is_a_bad_request(cause):
    for after in ((A,), (A, B)):
        with refused(BAD_REQUEST, "cause"):
            check_evidence(Evidence((A,)), Evidence(after), cause)


@MISPLACED
def test_a_wrong_cause_is_refused_without_showing_it(cause, shown):
    with refused(BAD_REQUEST) as caught:
        check_evidence(Evidence((A,)), Evidence((A,)), cause)
    assert BODY not in str(caught.value)
    assert BODY not in caught.value.message
    assert shown in caught.value.message


def test_an_unknown_cause_is_told_the_eight_names():
    # 다른 인자도 틀렸지만 원인을 먼저 본다.
    with refused(BAD_REQUEST, "unknown cause", "observe", *NOT_OBSERVE) as caught:
        check_evidence(None, None, "wake")
    assert "wake" not in str(caught.value)


def test_a_move_is_between_two_lists():
    for before, after in (((A,), Evidence((A,))), (Evidence((A,)), (A,)), (None, None)):
        with refused(BAD_REQUEST, "resend"):
            check_evidence(before, after, "resend")


# --- 계보 -----------------------------------------------------------------------------


def test_received_roots_may_be_used_again_and_again():
    evidence = Evidence((A, B, C))
    for used in ((), (B,), (C, A), (A, A, B, A), [B, B]):
        assert check_used_roots(used, evidence) is None
    assert check_used_roots(GeneratedText("A summary.", (A, C)).root_ids, evidence) is None
    assert check_used_roots(GeneratedText("A summary.").root_ids, Evidence()) is None


@confusion("internal-not-evidence")
def test_a_root_that_was_never_received_is_refused():
    evidence = Evidence((A, B))
    for used in ((C,), (A, B, C), (C, A), [A, D, B], ("",), (None,)):
        with refused(LEDGER_MISMATCH, "root_ids"):
            check_used_roots(used, evidence)
    with refused(LEDGER_MISMATCH, "root_ids"):
        check_used_roots((A,), Evidence())
    with refused(LEDGER_MISMATCH, "root_ids"):
        check_used_roots(GeneratedText("A summary.", (A, C)).root_ids, evidence)


def test_the_used_roots_are_a_tuple_or_a_list():
    for used in ("", A, None, iter((A,)), GeneratedText("A summary.", (A,))):
        with refused(BAD_REQUEST, "root_ids"):
            check_used_roots(used, Evidence((A,)))
    with refused(BAD_REQUEST, "Evidence"):
        check_used_roots((A,), (A,))


@pytest.mark.parametrize(
    "used, kind",
    [
        (UserList([A]), "UserList"),
        (UserList(), "UserList"),
        (A, "str"),
        ({A}, "set"),
        ((root for root in (A,)), "generator"),
        (range(0), "range"),
    ],
    ids=["UserList", "empty-UserList", "str", "set", "generator", "range"],
)
def test_no_other_collection_is_a_list_of_used_roots(used, kind):
    # 받은 root만 담았거나 비었어도 거부한다.
    with refused(BAD_REQUEST, "root_ids", f"not {kind}"):
        check_used_roots(used, Evidence((A,)))


# --- Sleep 한 번 ------------------------------------------------------------------------


def at(ns, experience, sequence_id, token, optimizer, sleep):
    return Clocks(
        experience=Experience(experience),
        token=TokenPosition(sequence_id, token),
        recursion=RecursionIndex(0),
        optimizer=OptimizerStep(optimizer),
        sleep=SleepIndex(sleep),
        wall=Mark("clock-a", ns),
    )


# 원인, 그 뒤의 시계, 그 뒤의 root. 첫 줄은 시작이다.
ONE_SLEEP = (
    (None, at(100, 0, "feed", 0, 0, 0), ()),
    ("observe", at(110, 1, "feed", 0, 0, 0), (P1_BLUE,)),
    ("observe", at(120, 2, "feed", 0, 0, 0), (P1_BLUE, P1_RED)),
    ("replay", at(130, 2, "replay-1", 30, 0, 0), (P1_BLUE, P1_RED)),
    ("replay", at(140, 2, "replay-2", 25, 0, 0), (P1_BLUE, P1_RED)),
    ("update", at(150, 2, "replay-2", 25, 1, 0), (P1_BLUE, P1_RED)),
    ("update", at(160, 2, "replay-2", 25, 2, 0), (P1_BLUE, P1_RED)),
    ("update", at(170, 2, "replay-2", 25, 3, 0), (P1_BLUE, P1_RED)),
    ("sleep", at(180, 2, "replay-2", 25, 3, 1), (P1_BLUE, P1_RED)),
)


def test_one_sleep_moves_its_clocks_and_adds_no_evidence():
    pieces = iter([piece("The lamp is blue."), piece("The lamp is red.")])
    clocks, evidence = ONE_SLEEP[0][1], Evidence()
    for cause, clocks_after, roots in ONE_SLEEP[1:]:
        after = received(next(pieces), evidence=evidence) if cause == "observe" else evidence
        assert after.roots == roots
        assert check_transition(clocks, clocks_after, cause) is None
        assert check_evidence(evidence, after, cause) is None
        assert after.experience == clocks_after.experience
        clocks, evidence = clocks_after, after
    check_used_roots((P1_RED, P1_BLUE), evidence)
    assert evidence.experience == clocks.experience == Experience(2)
    assert (clocks.optimizer, clocks.sleep) == (OptimizerStep(3), SleepIndex(1))


@confusion("internal-not-evidence")
@confusion("replay-not-experience")
@pytest.mark.parametrize("step", [3, 4])
def test_a_replay_inside_a_sleep_is_not_a_third_experience(step):
    _, clocks, roots = ONE_SLEEP[step - 1]
    cause, clocks_after, roots_after = ONE_SLEEP[step]
    assert cause == "replay"
    with refused(CLOCK_MISMATCH, "replay", "experience"):
        third = dataclasses.replace(clocks_after, experience=Experience(3))
        check_transition(clocks, third, cause)
    with refused(LEDGER_MISMATCH, "replay"):
        check_evidence(Evidence(roots), Evidence((*roots_after, P2_BLUE)), cause)


# --- import ---------------------------------------------------------------------------


def test_importing_the_source_rules_does_not_load_torch():
    program = "import sys, fcl.model.contracts.source; print(int('torch' in sys.modules))"
    done = subprocess.run(
        [sys.executable, "-c", program],
        cwd=Path(__file__).resolve().parents[3],
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout.strip() == "0"

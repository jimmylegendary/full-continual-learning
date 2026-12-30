"""판정 결과 파일에서 낸 전체 판정: 되풀이의 동일성, 출처, 모순(criteria.md 3·5.2·5.3·5.5절).

결과는 손으로 적은 순서표의 조건이고 모델 출력이 아니다. 단계 2 ~ 4와 되풀이의 실제 결과는 아직 없다.
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from fractions import Fraction as F

import pytest

from experiments.p1.spk1.common import codehash
from experiments.p1.spk1.judge import overall, runs, stages, tables
from experiments.p1.spk1.judge.cell import Cell
from experiments.p1.spk1.judge.overall import REQUIRED_CELLS
from tests.p1.test_overall_common import (
    BASE_CTX, BASES, CALIBRATION, CRITERIA_NAME, INVALID, JUDGED_WITH, NONE, PASSED, R,
    REPEATED_WITH, S, SPEC_NAME, U, command, command_of_states, every, file_of, files_of,
    first_stage, identity, later, ol1, plan_of, rank_site, records, repeat_file, result,
    second_stage, stage, states, worlds,
)  # fmt: skip

ONE, THREE = Cell("s135", 1), Cell("s135", 3)
MARK = "리허설(근거 아님)"
NOT_YET = ("--base", "s135", "--ol1-measured", "no")
NEITHER = ("whole", "hand_over", "dev_repeats")
NINE = "판정 불가(원능력 측정 없음)"


def refused(code: int, found: dict, *words: str) -> None:
    """전체 판정도 넘기는 칸도 없고 까닭이 있다."""
    assert code == 1 and not set(NEITHER) & set(found)
    for word in words:
        assert word in found["stop"], found["stop"]


def confirmed(cell: Cell = ONE) -> tuple[dict, dict]:
    """단계 1에 확인된 성공 하나가 있고 OL-1의 칸까지 돈 (판정, 되풀이)."""
    orders = {cell.base: tuple(10 if k == cell.k else 8 for k in (1, 3, 10))}
    trained = {c: r for c, r in second_stage().items() if c.write_method != "untrained"}
    return {**first_stage(**orders), **trained}, {cell: result(10)}


# --- 되풀이의 동일성 -------------------------------------------------------------------------------


def test_one_result_is_not_used_as_the_judgement_and_the_repeat(tmp_path, capsys):
    results, repeats = confirmed()
    same = {ONE: {**result(10), "by_world": worlds(2000, 2001, 2002)}}
    found = plan_of(results, same, measured=True)
    assert found.action == "멈추고 보고" and "세계" in found.stop and not found.finished
    code, shown, _ = command(tmp_path, capsys, files_of(results, same))
    refused(code, shown, "되풀이", "toy1-main-2003")
    # 같은 결과를 그 단계의 되풀이 세계로 돌았으면 받는다.
    assert plan_of(results, repeats, measured=True).finished
    assert command(tmp_path, capsys, files_of(results, repeats))[0] == 0


OTHER_SETUP = {
    "eta": ("0.3", "η"),
    "code_sha256": ("9" * 64, "코드 경로의 내용 hash"),
    "documents": (
        {CRITERIA_NAME: "d" * 64, SPEC_NAME: "9" * 64}, "등록 문서의 sha256",
    ),
    "general_text_sha256": ("9" * 64, "일반 글의 sha256"),
    "base_revision": ("another", "기반의 revision"),
    "base_files": ({"model.safetensors": "9" * 64, "tokenizer.json": "2" * 64}, "기반의 파일"),
    "write_settings": (
        {**identity(ONE)["write_settings"], "norm_clip": 2.0}, "쓰기 설정",
    ),
    "calibration_sha256": ("9" * 64, "보정 결과의 sha256"),
}  # fmt: skip


def test_the_compared_values_are_all_of_the_identity():
    assert set(OTHER_SETUP) == set(runs.IDENTITY) == set(identity(ONE))


@pytest.mark.parametrize("key", OTHER_SETUP)
def test_a_repeat_with_another_setup_is_not_joined(key, tmp_path, capsys):
    results, _ = confirmed()
    value, name = OTHER_SETUP[key]
    repeats = {ONE: {**result(10), "identity": identity(ONE, **{key: value})}}
    stop = plan_of(results, repeats, measured=True).stop
    assert "되풀이의 설정이 판정과 다르다" in stop and stop.endswith(f": {name}")
    refused(*command(tmp_path, capsys, files_of(results, repeats))[:2], name)


@pytest.mark.parametrize("key", OTHER_SETUP)
@pytest.mark.parametrize("repeat", [False, True])
def test_a_value_that_is_missing_cannot_be_compared(key, repeat):
    results, repeats = confirmed()
    for value in (None, "없음"):
        own = identity(ONE, **{key: None})
        if value is not None:
            del own[key]
        changed = {ONE: {**result(10), "identity": own}}
        given = (results, changed) if repeat else ({**results, **changed}, repeats)
        assert "견줄 값이 없다" in plan_of(*given, measured=True).stop
    changed = {ONE: {**result(10), "identity": None}}
    given = (results, changed) if repeat else ({**results, **changed}, repeats)
    assert "identity" in plan_of(*given, measured=True).stop


@pytest.mark.parametrize(
    "seeds",
    [(2006, 2007, 2008), (2003, 2004), (2003, 2004, 2005, 2006), (2002, 2003, 2004), ()],
)
def test_the_worlds_of_a_repeat_are_those_of_its_stage(seeds):
    results, _ = confirmed()
    repeats = {ONE: {**result(10), "by_world": worlds(*seeds)}}
    assert "결과가 쓴 세계가" in plan_of(results, repeats, measured=True).stop
    repeats[ONE]["by_world"] = None
    assert "결과가 쓴 세계가" in plan_of(results, repeats, measured=True).stop


@pytest.mark.parametrize("seeds", [(2003, 2004, 2005), (2000, 2001), (2000, 2001, 2002, 2003)])
def test_the_worlds_of_a_judgement_are_the_three_registered(seeds):
    results, repeats = confirmed()
    results[THREE] = {**results[THREE], "by_world": worlds(*seeds)}
    assert "결과가 쓴 세계가" in plan_of(results, repeats, measured=True).stop


def test_a_result_belongs_to_the_cell_that_it_is_given_for():
    results, repeats = confirmed()
    results[THREE] = {**results[THREE], "cell": vars(Cell("s360", 3))}
    assert "그 칸이 아니다" in plan_of(results, repeats, measured=True).stop


def test_a_repeat_with_the_other_derivative_is_not_the_same_cell(tmp_path, capsys):
    """단계 3의 필수 칸은 미분 방식을 가르지 않지만 되풀이는 판정과 같은 방식이어야 한다."""
    first, second = later(1, method="ol1-first"), later(1, method="ol1-second")
    third = {c: result(8) for c in every() if c.augmentation == "b"}
    results = {**first_stage(), **second_stage(), **third, first: result(10)}
    assert plan_of(results, {first: result(10)}, measured=True).finished
    found = plan_of(results, {second: result(10)}, measured=True)
    assert "되풀이가 다른 칸의 것이다" in found.stop and "2차 미분" in found.stop
    refused(*command(tmp_path, capsys, files_of(results, {second: result(10)}))[:2], "다른 칸")


def test_the_step_sizes_of_ol1_are_compared_by_their_checkpoint():
    results, _ = confirmed()
    results[ol1(1)] = result(10, rho=F(1))
    results = {**results, **{c: result(8) for c in REQUIRED_CELLS if c == THREE}}
    good = {ONE: result(10), ol1(1): result(10)}
    assert plan_of(results, good, measured=True).finished
    write = {**identity(ol1(1))["write_settings"], "ol1_checkpoint_sha256": "8" * 64}
    again = {**result(10), "identity": identity(ol1(1), write_settings=write)}
    stop = plan_of(results, {**good, ol1(1): again}, measured=True).stop
    assert "되풀이의 설정이 판정과 다르다" in stop
    for wrong, why in (
        ({**write, "ol1_checkpoint_sha256": None}, "checkpoint"),
        ({**write, "write_method": "ol1-second"}, "그 칸의 쓰기 방식"),
        ({**write, "augmentation": "b"}, "그 칸의 쓰기 방식"),
        ("ol1", "그 칸의 쓰기 방식"),
    ):
        again = {**result(10), "identity": identity(ol1(1), write_settings=wrong)}
        assert why in plan_of(results, {**good, ol1(1): again}, measured=True).stop


def test_the_environment_is_written_and_not_compared(tmp_path, capsys):
    results, repeats = confirmed()
    first = {"settings_sha256": JUDGED_WITH, "gpu": "one", "auxiliary_batch": 1}
    again = {"settings_sha256": REPEATED_WITH[1], "gpu": "two", "auxiliary_batch": 8}
    results[ONE] = {**results[ONE], "environment": first}
    repeats[ONE] = {**repeats[ONE], "environment": again}
    code, found, _ = command(tmp_path, capsys, files_of(results, repeats))
    assert code == 0 and found["environments"] == [
        {"cell": overall.name(ONE), "judged": first, "repeated": again}
    ]


# --- 칸들 사이의 동일성 -----------------------------------------------------------------------------

BIG = Cell("s360", 1)
ACROSS = {  # 값 -> (다른 값, 까닭에 적히는 이름)
    "documents": (OTHER_SETUP["documents"][0], f"등록 문서의 sha256({SPEC_NAME})"),
    "general_text_sha256": ("9" * 64, "일반 글의 sha256"),
    "base_revision": ("another", "기반의 revision"),
    "base_files": (OTHER_SETUP["base_files"][0], "기반의 파일(model.safetensors)"),
}


def by_base(results) -> list[bytes]:
    """기반마다의 결과 파일 하나."""
    return [file_of({c: r for c, r in results.items() if c.base == base}) for base in PASSED]


def with_identity(results, cells, **changes) -> dict:
    """`cells`의 식별 값만 바꾼 결과."""
    changed = {c: {**results[c], "identity": identity(c, **changes)} for c in cells}
    return {**results, **changed}


@pytest.mark.parametrize("key", ACROSS)
def test_the_cells_of_one_judgement_share_their_setup(key, tmp_path, capsys):
    """기반 하나에 결과 파일 하나다. 360M의 칸 하나만 다르다."""
    results = first_stage()
    assert command(tmp_path, capsys, by_base(results), *NOT_YET)[0] == 0
    value, name = ACROSS[key]
    files = by_base(with_identity(results, [BIG], **{key: value}))
    code, found, _ = command(tmp_path, capsys, files, *NOT_YET)
    refused(code, found, f"{name}이(가) 서로 다르다", overall.name(BIG), overall.name(Cell("s360", 3)))
    assert "codes" not in found and "steps" not in found
    # 등록 문서와 일반 글은 모든 칸, 기반의 것은 그 기반의 칸끼리만 견준다.
    whole = key in ("documents", "general_text_sha256")
    assert (overall.name(ONE) in found["stop"]) is whole


@pytest.mark.parametrize("key", ["documents", "general_text_sha256"])
def test_two_bases_judged_with_two_setups_are_not_one_judgement(key, tmp_path, capsys):
    results = first_stage()
    mine = [c for c in results if c.base == "s360"]
    value, name = ACROSS[key]
    files = by_base(with_identity(results, mine, **{key: value}))
    refused(*command(tmp_path, capsys, files, *NOT_YET)[:2], name, *map(overall.name, results))


def test_the_two_bases_have_their_own_revision_and_files(tmp_path, capsys):
    results = first_stage()
    mine = [c for c in results if c.base == "s360"]
    changes = {key: ACROSS[key][0] for key in ("base_revision", "base_files")}
    files = by_base(with_identity(results, mine, **changes))
    assert command(tmp_path, capsys, files, *NOT_YET)[0] == 0


def test_a_document_that_only_some_cells_have_is_a_difference(tmp_path, capsys):
    documents = {**identity(BIG)["documents"], "another.md": "9" * 64}
    results = with_identity(first_stage(), [BIG], documents=documents)
    code, found, _ = command(tmp_path, capsys, by_base(results), *NOT_YET)
    refused(code, found, "등록 문서의 sha256(another.md)", overall.name(BIG))
    results = with_identity(first_stage(), [BIG], documents="9" * 64)
    refused(*command(tmp_path, capsys, by_base(results), *NOT_YET)[:2], overall.name(BIG))


def test_the_values_that_may_differ_between_cells(tmp_path, capsys):
    """코드, 보정 결과, η, 쓰기 설정은 칸마다 달라도 된다. 코드는 hash마다 칸을 적는다."""
    results = first_stage()
    same = command(tmp_path, capsys, by_base(results), *NOT_YET)[1]
    assert same["codes"] == [
        {"code_sha256": "c" * 64, "judged": list(map(overall.name, results)), "repeated": []}
    ]
    mine = [c for c in results if c.base == "s360"]
    changes = {
        key: OTHER_SETUP[key][0]
        for key in ("code_sha256", "calibration_sha256", "eta", "write_settings")
    }
    files = by_base(with_identity(results, mine, **changes))
    code, found, _ = command(tmp_path, capsys, files, *NOT_YET)
    assert code == 0 and found["stop"] is None and found["whole"] == same["whole"]
    assert found["codes"] == [
        {
            "code_sha256": digest,
            "judged": [overall.name(c) for c in results if c.base == base],
            "repeated": [],
        }
        for base, digest in (("s135", "c" * 64), ("s360", "9" * 64))
    ]


def test_an_optional_cell_is_compared_too(tmp_path, capsys):
    ten = ol1(10)
    for key, (value, name) in ACROSS.items():
        extra = with_identity({ten: result(10, rho=F(1))}, [ten], **{key: value})
        files = [*files_of(every()), file_of(extra)]
        refused(*command(tmp_path, capsys, files)[:2], name, overall.name(ten))
    extra = with_identity({ten: result(10, rho=F(1))}, [ten], code_sha256="9" * 64)
    code, found, _ = command(tmp_path, capsys, [*files_of(every()), file_of(extra)])
    assert code == 0 and found["codes"][1] == {
        "code_sha256": "9" * 64, "judged": [overall.name(ten)], "repeated": [],
    }  # fmt: skip


def test_the_repeats_are_compared_after_their_own_judgement(tmp_path, capsys):
    """되풀이만 다르면 「같은 설정」의 까닭이 먼저다. 판정과 되풀이가 함께 다르면 칸들 사이의 까닭이다."""
    results, repeats = confirmed()
    code, found, _ = command(tmp_path, capsys, files_of(results, repeats))
    names = list(map(overall.name, results))
    assert code == 0
    assert sorted(found["codes"][0]["judged"]) == sorted(names)
    assert found["codes"][0]["repeated"] == [overall.name(ONE)] and len(found["codes"]) == 1
    for key, (value, name) in ACROSS.items():
        again = with_identity(repeats, [ONE], **{key: value})
        code, found, _ = command(tmp_path, capsys, files_of(results, again))
        refused(code, found, "되풀이의 설정이 판정과 다르다")
        assert "서로 다르다" not in found["stop"]
        first = with_identity(results, [ONE], **{key: value})
        code, found, _ = command(tmp_path, capsys, files_of(first, again))
        refused(code, found, name, f"{overall.name(ONE)}, {overall.name(ONE)}(되풀이)")


def test_the_cells_that_no_world_judged_are_not_compared(tmp_path, capsys):
    """돌리지 않은 칸과 돌리지 않고 적은 판정 불가에는 견줄 값이 없어도 된다."""
    stopped = {
        Cell("s135", k): {
            "judgement": CALIBRATION, "calibration": ["바닥이 높다"], "flags": [],
            "identity": identity(Cell("s135", k), documents={"criteria.md": "9" * 64}),
        }
        for k in (1, 3, 10)
    }  # fmt: skip
    results = {c: r for c, r in first_stage().items() if c.base == "s360"} | stopped
    ten = Cell("s360", 10)
    other = identity(ten, general_text_sha256="9" * 64)
    unrun = {"judgement": NONE, "flags": [], "identity": other}
    code, found, _ = command(tmp_path, capsys, files_of({**results, ten: unrun}), *NOT_YET)
    assert code == 0
    assert found["codes"] == [
        {
            "code_sha256": "c" * 64,
            "judged": [overall.name(Cell("s360", k)) for k in (1, 3)],
            "repeated": [],
        }
    ]
    code, found, _ = command(tmp_path, capsys, files_of({ten: unrun}), *NOT_YET)
    assert code == 0 and found["codes"] == []


@pytest.mark.parametrize("value", [None, "없음", [], {}])
def test_a_result_without_its_identity_stops_as_before(value, tmp_path, capsys):
    """칸들 사이의 대조가 이런 입력에서 예외(종료 코드 2)로 끝나지 않는다."""
    for cell in (BIG, ol1(10)):
        payload = json.loads(file_of({**every(), ol1(10): result(8, rho=F(0))}))
        for one in payload["cells"]:
            if one["cell"] == vars(cell):
                one["identity"] = value
        code, found, _ = command(tmp_path, capsys, [change(payload)])
        refused(code, found, "견줄 값", overall.name(cell))
        assert "서로 다르다" not in found["stop"]


# --- 출처 -----------------------------------------------------------------------------------------


def test_the_58_cells_of_the_files_give_the_whole_that_is_counted_by_hand(tmp_path, capsys):
    results = every()
    files = files_of(results)
    assert len(results) == 58 and len(files) == 4
    code, found, _ = command(tmp_path, capsys, files)
    by_hand = overall.whole(
        [overall.Found(cell, R) for cell in results], measured=True
    )
    assert code == 0 and found["whole"] == json.loads(json.dumps(by_hand))
    assert found["whole"]["text"] == "반증(장난감 세계)" and found["finished"]
    assert found["whole"]["states_by_base"]["s135"]["반증"] == 29
    assert (found["mark"], found["counts_as_evidence"]) == (None, True)
    assert found["given"] == {"note": "사람이 준 값", "base": "s135", "ol1_measured": True}
    assert [one["counts_as_evidence"] for one in found["files"]] == [True] * 4


def test_a_success_in_the_files_is_handed_over(tmp_path, capsys):
    results, repeats = confirmed(THREE)
    code, found, _ = command(tmp_path, capsys, files_of(results, repeats))
    given = {cell: R for cell in results} | {THREE: (S, S)}
    by_hand = overall.whole(records(given, NONE), measured=True)
    assert code == 0 and found["whole"] == json.loads(json.dumps(by_hand))
    assert found["whole"]["row"] == 1
    assert found["hand_over"]["cell"] == overall.name(THREE)
    assert found["dev_repeats"]["cells"] == [overall.name(THREE)]
    assert found["steps"][overall.name(THREE)] == {"action": "끝남", "why": "확인된 성공"}


@pytest.mark.parametrize("at", range(5))
def test_one_rehearsal_among_the_files_makes_the_output_a_rehearsal(at, tmp_path, capsys):
    results, repeats = confirmed()
    trained = {c: r for c, r in results.items() if stage(c) == 2}
    first = {c: r for c, r in results.items() if stage(c) == 1}
    parts = [
        ({c: r for c, r in first.items() if c.base == "s135"}, None),
        ({c: r for c, r in first.items() if c.base == "s360"}, None),
        ({c: r for c, r in trained.items() if c.base == "s135"}, None),
        ({c: r for c, r in trained.items() if c.base == "s360"}, None),
    ]
    files = [file_of(*part, rehearsal=n == at) for n, part in enumerate(parts)]
    files.append(repeat_file(repeats, files, rehearsal=at == 4))
    code, found, _ = command(tmp_path, capsys, files)
    assert code == 0 and found["whole"]["row"] == 1
    assert (found["mark"], found["counts_as_evidence"]) == (MARK, False)
    assert [one["mark"] for one in found["files"]] == [MARK if n == at else None for n in range(5)]


def test_the_two_marks_of_a_file_must_both_say_evidence(tmp_path, capsys):
    record = json.loads(file_of(first_stage()))
    for change in ({"mark": MARK}, {"counts_as_evidence": False}):
        payload = json.dumps({**record, **change}).encode()
        _, found, _ = command(tmp_path, capsys, [payload])
        assert (found["mark"], found["counts_as_evidence"]) == (MARK, False)


def test_a_file_of_states_is_never_evidence(tmp_path, capsys):
    given = states(counts_as_evidence=True)
    code, found, _ = command_of_states(tmp_path, capsys, given)
    assert code == 0 and found["whole"]["row"] == 3
    assert (found["mark"], found["counts_as_evidence"]) == (MARK, False)
    given = states({ONE: (S, S)}, counts_as_evidence=True)  # 단계 3, 4에 판정이 있어 모순이다
    code, found, _ = command_of_states(tmp_path, capsys, given)
    refused(code, found, "시작 조건")
    assert (found["mark"], found["counts_as_evidence"]) == (MARK, False)


def test_the_files_give_the_plan_of_the_results_in_memory():
    """되읽은 결과의 유리수, 판정(표에는 「예비」가 붙는다), 표시까지 같다."""
    results, repeats = confirmed()
    results[ol1(1, method="ol1-second")] = {
        **result(11, rho=F(1, 3)), "flags": [{"name": "경계", "of": "ρ_판정 0.25"}],
    }  # fmt: skip
    third = {**first_stage(), **second_stage()}
    third[ol1(3, method="ol1-second")] = result(11, rho=F(3, 8))
    cases = [
        (results, repeats, True), (results, {}, False), (third, {}, True), (every(), {}, True),
        (first_stage(s135=(5, 6, (2, (3,)))), {}, False), ({ONE: results[ONE]}, {}, False),
    ]  # fmt: skip
    for judged, again, measured in cases:
        read = stages.read_files(files_of(judged, again))
        found, extra = stages.plan_files(read, measured=measured)
        gates = {base: [] if any(c.base == base for c in judged) else None for base in PASSED}
        expected = plan_of(judged, again, gates, measured)
        assert found == expected and expected.stop is None and extra == []
    assert plan_of(third, measured=True).ol1["best"]["ol1-second"] == F(3, 8)


def test_a_base_stopped_at_the_gate_is_read_from_its_cells(tmp_path, capsys):
    stopped = {
        Cell("s135", k): {"judgement": CALIBRATION, "calibration": ["바닥이 높다"], "flags": []}
        for k in (1, 3, 10)
    }
    results = {c: r for c, r in every().items() if c.base == "s360"} | stopped
    code, found, _ = command(tmp_path, capsys, files_of(results))
    assert code == 0 and found["whole"]["states_by_base"]["s135"]["판정 불가"] == 29
    assert "바닥이 높다" in found["steps"][overall.name(ONE)]["why"]
    unknown = {**results, THREE: {**stopped[THREE], "calibration": None}}
    refused(*command(tmp_path, capsys, files_of(unknown))[:2], "관문에서 걸린 조건")
    # 셋 가운데 하나만 돌리지 않았다고 적혀 있어도 모순이다.
    partly = {**results, THREE: {"judgement": NONE, "flags": []}}
    refused(*command(tmp_path, capsys, files_of(partly))[:2], "3개 가운데 2개만")


def test_an_optional_cell_is_written_and_changes_nothing(tmp_path, capsys):
    results = every()
    plain = command(tmp_path, capsys, files_of(results))[1]
    extra = {ol1(10): result(10, rho=F(1))}
    files = [*files_of(results), file_of(extra)]
    files.append(repeat_file({ol1(10): result(10)}, files))
    code, found, _ = command(tmp_path, capsys, files)
    (one,) = found["whole"].pop("optional")
    assert code == 0 and (one["cell"], one["judged"]) == (vars(ol1(10)), S)
    assert found["whole"] == {k: v for k, v in plain["whole"].items() if k != "optional"}
    files[-2:] = [file_of({ol1(10): {**result(10), "orders": {}}})]
    refused(*command(tmp_path, capsys, files)[:2], "선택 칸", "순서 1 ~ 10")


def test_two_results_of_one_cell_are_not_chosen_from(tmp_path, capsys):
    results, repeats = confirmed()
    files = files_of(results, repeats)
    code, found, _ = command(tmp_path, capsys, [*files, file_of({ONE: result(8)})])
    refused(code, found, "한 칸의 결과가 둘이다")
    assert found["counts_as_evidence"] is False
    code, found, _ = command(tmp_path, capsys, [*files, file_of(repeats=repeats)])
    refused(code, found, "한 칸의 결과가 둘이다")


def test_a_repeat_that_did_not_run_is_no_repeat(tmp_path, capsys):
    unrun = {THREE: {"judgement": NONE, "flags": []}, Cell("s360", 10): {"judgement": NONE}}
    results = {cell: one for cell, one in every().items() if cell != Cell("s360", 10)}
    results = {cell: one for cell, one in results.items() if stage(overall.slot(cell)) == 1}
    again = repeat_file(unrun, [file_of(results)])
    code, found, _ = command(tmp_path, capsys, [file_of(results), again])
    assert code == 0 and found["steps"][overall.name(Cell("s360", 10))]["action"] == "돈다"


def change(record: dict, **changes) -> bytes:
    return json.dumps({**record, **changes}, ensure_ascii=False).encode("utf-8")


def test_a_file_that_is_not_a_result_gives_exit_code_2(tmp_path, capsys):
    record = json.loads(file_of(first_stage()))
    cell = record["cells"][0]
    broken = [
        b"[]", b"{", change(record, format="spk1-states-1"), change(record, cells=None),
        change(record, counts_as_evidence="yes"), change(record, repeats={}),
        change(record, cells=[1]), change(record, cells=[{**cell, "cell": {"base": "s135"}}]),
        change(record, cells=[{**cell, "cell": {**cell["cell"], "k": True}}]),
        change(record, cells=[{**cell, "judgement": "예비 성공"}]),  # order_table은 반증이다
        change(record, cells=[{**cell, "x": {"numerator": 1, "denominator": 0, "value": 1.0}}]),
        change(record, cells=[{**cell, "x": {"numerator": 1, "denominator": 2, "value": 0.6}}]),
    ]  # fmt: skip
    for payload in broken:
        code, found, error = command(tmp_path, capsys, [payload])
        assert (code, found) == (2, None) and error


def test_a_cell_without_its_judgement_stops(tmp_path, capsys):
    record = json.loads(file_of(first_stage()))
    del record["cells"][0]["order_table"]
    refused(*command(tmp_path, capsys, [change(record)])[:2], "판정이 없다")


@pytest.mark.parametrize(
    "arguments",
    [
        [], ["states.json", "--results", "a.json", "--base", "s135", "--ol1-measured", "yes"],
        ["--results", "a.json", "--base", "s135"], ["--results", "a.json", "--ol1-measured", "no"],
        ["--results", "a.json", "--base", "s1700", "--ol1-measured", "no"],
        ["states.json", "--base", "s135"],
    ],
)  # fmt: skip
def test_the_values_given_by_a_person_are_required(arguments, capsys):
    with pytest.raises(SystemExit) as stopped:
        stages.main(arguments)
    assert stopped.value.code == 2 and capsys.readouterr().out == ""


def test_without_the_base_nothing_is_handed_over(tmp_path, capsys):
    files = files_of(*confirmed())
    code, found, _ = command(tmp_path, capsys, files, "--base", "undecided", "--ol1-measured", "no")
    assert code == 0 and found["hand_over"]["result"] == "기반 확정을 기다림"
    assert found["given"]["base"] is None and found["whole"]["in_progress"]


def test_what_is_written_is_read_back():
    values = {
        "a": F(1, 3), "b": [math.inf, None, 0.5, "글"], "c": {"d": F(-7, 2)}, "e": True, "k": 3,
    }  # fmt: skip
    assert tables.read_back(json.loads(json.dumps(tables.plain(values)))) == values


# --- 모순 -----------------------------------------------------------------------------------------


def both(tmp_path, capsys, results, repeats, given, *, default=NONE, flags=None, measured=True):
    """같은 상태를 결과 파일의 길과 상태 파일의 길에 넣은 (종료 코드, 출력) 둘."""
    extra = ("--base", "s135", "--ol1-measured", "yes" if measured else "no")
    yield command(tmp_path, capsys, files_of(results, repeats), *extra)[:2]
    record = states(given, default, flags, ol1_measured=measured)
    yield command_of_states(tmp_path, capsys, record)[:2]


def test_a_base_is_not_stopped_at_the_gate_in_one_cell_only(tmp_path, capsys):
    results, repeats = confirmed(THREE)
    results[ONE] = {"judgement": CALIBRATION, "calibration": ["바닥이 높다"], "flags": []}
    given = {cell: R for cell in results} | {ONE: CALIBRATION, THREE: (S, S)}
    for code, found in both(tmp_path, capsys, results, repeats, given):
        refused(code, found, "135M", CALIBRATION)


@pytest.mark.parametrize("flag", ["발산", "발산 미확인", "원능력 조건 미충족", "이름 일치 수준"])
def test_a_success_does_not_have_the_flags_of_a_failed_condition(flag, tmp_path, capsys):
    results, repeats = confirmed()
    results[ONE] = {**results[ONE], "flags": [{"name": flag, "of": None}]}
    given = {cell: R for cell in results} | {ONE: (S, S)}
    for code, found in both(tmp_path, capsys, results, repeats, given, flags={ONE: [flag]}):
        refused(code, found, f"「{flag}」")
    results, repeats = confirmed()
    repeats[ONE] = {**repeats[ONE], "flags": [{"name": flag, "of": None}]}
    refused(*command(tmp_path, capsys, files_of(results, repeats))[:2], f"「{flag}」")


@pytest.mark.parametrize("flag", ["경계", "분모 불안정"])
def test_a_success_may_have_the_flags_that_are_not_conditions(flag, tmp_path, capsys):
    results, repeats = confirmed()
    results[ONE] = {**results[ONE], "flags": [{"name": flag, "of": None}]}
    given = {cell: R for cell in results} | {ONE: (S, S)}
    for code, found in both(tmp_path, capsys, results, repeats, given, flags={ONE: [flag]}):
        assert code == 0 and found["whole"]["row"] == 1
        assert found["hand_over"]["result"] == "넘긴다"


def test_a_diverged_cell_that_is_refuted_or_in_the_middle_is_no_conflict(tmp_path, capsys):
    results = every()
    results[ONE] = {**results[ONE], "flags": [{"name": "발산", "of": None}]}
    given = {}
    for code, found in both(tmp_path, capsys, results, None, given, default=R, flags={ONE: ["발산"]}):
        assert code == 0 and found["whole"]["flagged"]["발산"] == 1


@pytest.mark.parametrize(
    ("changed", "repeated", "given", "text"),
    [
        ({}, NONE, {}, "판정 불가, 진행 중"),
        ({THREE: result(11)}, NONE, {THREE: "중간"}, "중간, 진행 중"),
        ({}, NINE, {}, "판정 불가, 진행 중"),
    ],
)
def test_the_last_cell_to_be_measured_again_keeps_the_whole_in_progress(
    changed, repeated, given, text, tmp_path, capsys
):
    """단계 4의 칸 하나의 판정이나 그 되풀이의 판정이 순서 9다. 두 길이 같은 글을 낸다."""
    last = later(10, augmentation="c")
    again = {last: result(9)} if repeated == NINE else None
    results = {**every(), **changed, last: result(10 if again else 9)}
    given = {**given, last: (S, NINE) if again else NINE}
    found = [one for one in both(tmp_path, capsys, results, again, given, default=R)]
    assert [code for code, _ in found] == [0, 0]
    assert [one["whole"]["text"] for _, one in found] == [text] * 2
    # 칸의 이름만 다르다(단계 3·4의 OL-1 칸의 미분 방식은 결과 파일에만 있다).
    for name in found[0][1]["whole"].keys() - {"states"}:
        assert found[0][1]["whole"][name] == found[1][1]["whole"][name], name
    assert found[0][1]["finished"] is False
    assert found[0][1]["steps"][overall.name(last)]["action"] == "다시 측정"
    state = "판정 불가(되풀이: 원능력 측정 없음)" if again else NINE
    assert found[0][1]["whole"]["states"][overall.name(last)] == state
    assert found[0][1]["hand_over"]["result"] == found[1][1]["hand_over"]["result"]


def test_a_stage_that_could_not_start_has_no_judgement(tmp_path, capsys):
    cell = later(1)
    given = {cell: (S, S)}
    for code, found in both(tmp_path, capsys, {cell: result(10)}, {cell: result(10)}, given):
        refused(code, found, "단계 3", "시작 조건이 차지 않은")
    # 단계 2에 확인된 성공이 있으면 단계 3은 시작하지 않는다.
    results = {**every(), rank_site(1): result(10)}
    given = {rank_site(1): (S, S)}
    for code, found in both(
        tmp_path, capsys, results, {rank_site(1): result(10)}, given, default=R
    ):
        refused(code, found, "확인된 성공이 있다")
    # 측정이 끝나지 않았으면 단계 3을 시작하지 못한다.
    for code, found in both(tmp_path, capsys, every(), None, {}, default=R, measured=False):
        refused(code, found, "측정이 끝나지 않았다")


# 단계 1의 칸에 적을 수 없는 판정, 모르는 관문의 결과


def run(*arguments: str) -> tuple[int, str, str]:
    """명령을 새 프로세스로 부른 (종료 코드, 표준 출력, 표준 오류)."""
    done = subprocess.run(
        [sys.executable, "-m", "experiments.p1.spk1.judge.stages", *arguments],
        cwd=codehash.REPO_ROOT, capture_output=True, text=True,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )  # fmt: skip
    return done.returncode, done.stdout, done.stderr


@pytest.mark.parametrize("cells", [(ONE,), (ONE, THREE, Cell("s135", 10))])
@pytest.mark.parametrize("shape", ["orders가 없음", "orders가 있음", "상태 파일"])
def test_a_cell_of_stage_1_is_not_undecided_by_base_and_ctx(shape, cells, tmp_path):
    ruled, path = "판정 불가(base·ctx)", tmp_path / "given.json"
    if shape == "상태 파일":
        mine = {c for c in REQUIRED_CELLS if c.base == "s135" and stage(c) > 1}
        given = dict.fromkeys(cells, ruled) | {c: ruled for c in mine if len(cells) == 3}
        path.write_text(json.dumps(states(given, NONE, ol1_measured=False)), encoding="utf-8")
        arguments = [str(path)]
    else:
        one = {**result(5), "judgement": ruled}
        if shape == "orders가 없음":
            one = {"judgement": ruled, "flags": []}
        path.write_bytes(file_of({**first_stage(), **dict.fromkeys(cells, one)}))
        arguments = ["--results", str(path), *NOT_YET]
    code, out, error = run(*arguments)
    assert code == 1 and "Traceback" not in error and out
    found = json.loads(out)
    refused(code, found)
    for cell in cells:
        why = f"{overall.name(cell)}: {ruled}: 단계 1의 칸에는 적을 수 없는 판정이다"
        assert why in found["stop"]


def test_the_two_rulings_that_are_not_run_keep_their_places(tmp_path, capsys):
    """대조: 단계 1의 「판정 불가(보정 단계)」와 뒤 단계의 「판정 불가(base·ctx)」는 받는다."""
    first = {Cell("s135", k): CALIBRATION for k in (1, 3, 10)}
    given = {c: CALIBRATION for c in REQUIRED_CELLS if c.base == "s135"}
    code, found, _ = command_of_states(tmp_path, capsys, states(given, NONE, ol1_measured=False))
    assert code == 0 and found["whole"]["states_by_base"]["s135"]["판정 불가"] == 29
    stopped = {"judgement": CALIBRATION, "calibration": ["바닥이 높다"], "flags": []}
    files = [file_of(dict.fromkeys(first, stopped))]
    code, found, _ = command(tmp_path, capsys, files, *NOT_YET)
    assert code == 0 and found["whole"]["states_by_base"]["s135"]["판정 불가"] == 29
    ruled = {c: "판정 불가(base·ctx)" for c in REQUIRED_CELLS if c.base == "s135" and stage(c) > 1}
    given = {**dict.fromkeys(first, "판정 불가(천장이 낮다)"), **ruled}
    code, found, _ = command_of_states(tmp_path, capsys, states(given, NONE, ol1_measured=False))
    assert code == 0 and found["whole"]["states_by_base"]["s135"]["판정 불가"] == 29


@pytest.mark.parametrize(
    ("hits", "why"),
    [
        (1, "모르는 관문의 결과다: 1"), (True, "모르는 관문의 결과다: True"),
        ([{}], "모르는 관문의 결과다: [{}]"), ("바닥이 높다", "모르는 관문의 결과다: '바닥이 높다'"),
        ({"바닥이 높다": 1}, "모르는 관문의 결과다: {'바닥이 높다': 1}"),
        (["모르는 조건"], "모르는 관문의 결과다: ['모르는 조건']"),
        ([], "관문에서 걸린 조건이 없거나 칸마다 다르다"),
    ],
)  # fmt: skip
def test_the_conditions_of_the_gate_are_a_list_of_known_names(hits, why, tmp_path, capsys):
    stopped = {"judgement": CALIBRATION, "calibration": hits, "flags": []}
    files = [file_of({Cell("s135", k): stopped for k in (1, 3, 10)})]
    code, found, _ = command(tmp_path, capsys, files, *NOT_YET)
    refused(code, found, why)


def conflicts(given, default=NONE, measured=True):
    found = overall.table(records(given, default))
    return stages.conflicts(found, measured=measured)


def test_the_rulings_of_a_state_file_are_those_of_all_the_cells_of_the_base():
    ruled = "판정 불가(base·ctx)"
    later_cells = [c for c in REQUIRED_CELLS if c.base == "s135" and stage(c) > 1]
    first = {Cell("s135", k): "판정 불가(천장이 낮다)" for k in (1, 3, 10)}
    good = {**{c: R for c in REQUIRED_CELLS}, **first, **{c: ruled for c in later_cells}}
    assert conflicts(good) == []
    assert "26개 가운데 25개만" in conflicts({**good, later_cells[3]: NONE})[0]
    assert "단계 1의 판정이" in conflicts({**good, ONE: R})[0]
    assert "돌리지 않는 뒤 단계" in conflicts({**{c: R for c in REQUIRED_CELLS}, **first})[0]
    stopped = dict.fromkeys(REQUIRED_CELLS, CALIBRATION)
    assert conflicts(stopped, measured=False) == []
    assert "통과한 기반이 없는데" in conflicts(stopped)[0]


def test_a_repeat_of_a_cell_that_did_not_succeed_is_a_conflict():
    given = {**{c: R for c in REQUIRED_CELLS}, later(10, augmentation="c"): (R, S)}
    assert "되풀이의 판정이 있다" in conflicts(given)[0]


# 되풀이의 판정과, 그 단계의 끝나지 않은 칸

TEN = Cell("s135", 10)
SPLIT = "판정 불가(읽기 갈림)"
AGAIN_THREE = (
    "단계 1, 135M, 전 층 r8, 학습 없는 쓰기, 증강 없음, k = 3: 단계 1의 판정이 끝나지 않았는데 되풀이의 "
    "판정이 있다: "
)
OPEN = [(cell, state) for cell in (TEN, BIG) for state in (NONE, INVALID, NINE)]
SHOWN = {
    TEN: "단계 1, 135M, 전 층 r8, 학습 없는 쓰기, 증강 없음, k = 10",
    BIG: "단계 1, 360M, 전 층 r8, 학습 없는 쓰기, 증강 없음, k = 1",
}
FIRST_CELLS = [Cell(base, k) for base in BASES for k in (1, 3, 10)]


def first_judged(changed=()) -> dict:
    """135M의 k = 3이 성공이고 나머지가 반증인 단계 1. `changed`는 칸 -> 판정이다."""
    results = first_stage(s135=(8, 10, 8))
    for cell, state in dict(changed).items():
        if state == NONE:
            del results[cell]
        else:
            results[cell] = result({INVALID: 1, NINE: 9}[state])
    return results


@pytest.mark.parametrize(("cell", "state"), OPEN)
@pytest.mark.parametrize("own", [(S, S), (S, R), (S, INVALID), (SPLIT, S)])
def test_a_repeat_before_its_stage_was_judged_stops_by_hand(own, cell, state, tmp_path, capsys):
    given = {**dict.fromkeys(FIRST_CELLS, R), THREE: own, cell: state}
    record = states(given, NONE, ol1_measured=False)
    code, found, _ = command_of_states(tmp_path, capsys, record)
    refused(code, found)
    assert found["stop"] == f"{AGAIN_THREE}{SHOWN[cell]} {state}"


@pytest.mark.parametrize(("cell", "state"), OPEN)
def test_a_repeat_before_its_stage_was_judged_stops_in_the_files(cell, state, tmp_path, capsys):
    """판정 파일만 고친 것은 sha256의 대조가 함께 멈춘다. 고친 파일의 sha256을 적은 것은 이 대조만 멈춘다."""
    why, repeats = f"{AGAIN_THREE}{SHOWN[cell]} {state}", {THREE: result(10)}
    changed = first_judged({cell: state})
    _, again = files_of(first_judged(), repeats)
    code, found, _ = command(tmp_path, capsys, [file_of(changed), again], *NOT_YET)
    refused(code, found, "적힌 판정 결과 파일을 함께 받지 않았다", why)
    code, found, _ = command(tmp_path, capsys, files_of(changed, repeats), *NOT_YET)
    refused(code, found)
    assert found["stop"] == why


def test_a_repeat_after_its_stage_was_judged_is_taken_in_both_ways(tmp_path, capsys):
    given = {**dict.fromkeys(FIRST_CELLS, R), THREE: (S, S)}
    results, repeats = first_judged(), {THREE: result(10)}
    for code, found in both(tmp_path, capsys, results, repeats, given, measured=False):
        assert code == 0 and found["whole"]["states"][overall.name(THREE)] == "확인된 성공"
        assert found["hand_over"]["result"] == "넘긴다"


def test_the_repeats_of_a_rehearsal_stop_only_because_nothing_succeeded(tmp_path, capsys):
    """표본이 모자란 135M의 세 칸을 되풀이했고 360M은 돌지 않았다. 되풀이를 기다렸는지는 함께 적지 않는다."""
    mine = [Cell("s135", k) for k in (1, 3, 10)]
    names = [f"단계 1, 135M, 전 층 r8, 학습 없는 쓰기, 증강 없음, k = {k}" for k in (1, 3, 10)]
    record = states(dict.fromkeys(mine, (U, U)), NONE, ol1_measured=False)
    code, found, _ = command_of_states(tmp_path, capsys, record)
    refused(code, found)
    assert found["stop"] == "; ".join(
        f"{name}: 판정이 판정 불가(표본)인데 되풀이의 판정이 있다" for name in names
    )
    low = {cell: result(2) for cell in mine}
    code, found, _ = command(tmp_path, capsys, files_of(low, low), *NOT_YET)
    refused(code, found)
    assert found["stop"] == (
        f"{names[0]}: 판정 세계의 판정이 판정 불가(표본)인데 되풀이의 판정이 판정 불가(표본)이다"
    )


# 관문의 사실과 선택 칸의 판정

EXTRA = ol1(10)
EXTRA_NAME = "단계 2, 135M, 전 층 r8, OL-1 소규모의 1차 근사, 증강 없음, k = 10"
EXTRA_360 = "단계 2, 360M, 전 층 r8, OL-1 소규모의 1차 근사, 증강 없음, k = 10"
EARLY = "시작 조건이 차지 않은 칸에 판정이 있다"
NOT_AFTER = "base와 ctx로 정해지는 판정 불가라 돌리지 않는 뒤 단계의 칸에 판정이 있다"
GATED = {"judgement": CALIBRATION, "calibration": ["천장이 낮다"], "flags": []}
GATED_360 = {Cell("s360", k): GATED for k in (1, 3, 10)}


def with_first(*orders: int) -> dict:
    """135M의 단계 1의 칸들과, 관문에 걸린 360M."""
    cells = [Cell("s135", k) for k in (1, 3, 10)]
    return {**GATED_360, **{cell: result(n) for cell, n in zip(cells, orders, strict=False)}}


def with_optional(tmp_path, capsys, results, extra=None, *, measured="no"):
    files = [file_of(results)] + ([] if extra is None else [file_of(extra)])
    given = ("--base", "s135", "--ol1-measured", measured)
    return command(tmp_path, capsys, files, *given)[:2]


def test_an_optional_cell_alone_does_not_say_that_the_gate_was_passed(tmp_path, capsys):
    unrun = {EXTRA: {"judgement": NONE, "flags": []}}
    for extra in (unrun, None):
        code, found = with_optional(tmp_path, capsys, GATED_360, extra)
        assert code == 0 and found["whole"]["states_by_base"]["s360"]["판정 불가"] == 29
        assert [found["steps"][overall.name(Cell("s135", k))] for k in (1, 3, 10)] == [
            {"action": "기다림", "why": "보정 단계의 관문을 보지 않았다"}
        ] * 3
        assert found["measurement"]["action"] == "기다림"
        code, found = with_optional(tmp_path, capsys, GATED_360, extra, measured="yes")
        refused(code, found)
        assert found["stop"] == "관문을 통과한 기반이 없는데 OL-1의 측정이 있다"


OPTIONAL_STOPS = {
    "관문을 보지 않은 기반": (
        GATED_360, {EXTRA: result(10, rho=F(1))},
        f"{EXTRA_NAME}: {EARLY}(보정 단계의 관문을 보지 않았다)",
    ),
    "관문을 보지 않은 기반의 보정 단계": (
        GATED_360, {EXTRA: GATED}, f"{EXTRA_NAME}: {EARLY}(보정 단계의 관문을 보지 않았다)",
    ),
    "관문에 걸린 기반": (
        with_first(8, 8, 8), {ol1(10, "s360"): result(8, rho=F(0))},
        f"{EXTRA_360}: {EARLY}(보정 단계의 관문에 걸렸다: 천장이 낮다)",
    ),
    "단계 1이 끝나지 않은 기반": (
        with_first(8, 8), {EXTRA: result(10, rho=F(1))},
        f"{EXTRA_NAME}: {EARLY}(그 기반의 단계 1의 판정 세계가 끝나지 않았다: {SHOWN[TEN]} NOT RUN)",
    ),
    "뒤 단계를 돌리지 않는 기반": (
        with_first(5, 5, 5), {EXTRA: result(10, rho=F(1))}, f"{EXTRA_NAME}: {NOT_AFTER}",
    ),
    "걸리지 않은 기반의 보정 단계": (
        with_first(8, 8, 8), {EXTRA: GATED},
        f"{EXTRA_NAME}: 판정 불가(보정 단계)라고 적혀 있지만 그 조건이 아니다",
    ),
    "INVALID인 선택 칸": (
        with_first(5, 5, 5), {EXTRA: result(1)}, f"{EXTRA_NAME}: {NOT_AFTER}",
    ),
}  # fmt: skip


@pytest.mark.parametrize("case", OPTIONAL_STOPS)
def test_an_optional_cell_waits_as_its_required_pair_does(case, tmp_path, capsys):
    results, extra, why = OPTIONAL_STOPS[case]
    code, found = with_optional(tmp_path, capsys, results, extra)
    refused(code, found)
    assert found["stop"] == why


def test_an_optional_cell_of_a_later_stage_waits_for_that_stage(tmp_path, capsys):
    """단계 1만 돈 때의 단계 3의 k = 10. 단계 2까지 모두 돌았으면 받는다."""
    third = later(10, method="ol1-first")
    code, found = with_optional(tmp_path, capsys, first_stage(), {third: result(8)})
    refused(code, found, "단계 3, 135M", f"{EARLY}(단계 2까지의 판정 세계가 끝나지 않았다: ")
    results = {**first_stage(), **second_stage()}
    assert with_optional(tmp_path, capsys, results, {third: result(8)}, measured="yes")[0] == 0


@pytest.mark.parametrize(
    ("orders", "one", "shown"),
    [
        ((8, 8, 8), result(10, rho=F(1)), S),
        ((5, 5, 5), {"judgement": BASE_CTX, "flags": []}, BASE_CTX),
    ],
)
def test_an_optional_cell_that_could_run_or_was_ruled_is_taken(
    orders, one, shown, tmp_path, capsys
):
    code, found = with_optional(tmp_path, capsys, with_first(*orders), {EXTRA: one})
    assert code == 0 and found["whole"]["optional"] == [{"cell": vars(EXTRA), "judged": shown}]


def test_an_optional_cell_of_a_base_stopped_at_the_gate_is_ruled_too(tmp_path, capsys):
    extra = {ol1(10, "s360"): GATED}
    code, found = with_optional(tmp_path, capsys, with_first(8, 8, 8), extra)
    assert code == 0 and found["whole"]["optional"][0]["judged"] == CALIBRATION


# base와 ctx로 정해지는 판정 불가를 적지 않은 상태

RULED_FIRST = {
    ONE: "판정 불가(바닥이 높다)", THREE: "판정 불가(분모 없음)", TEN: "판정 불가(천장이 낮다)",
}  # fmt: skip
NOT_WRITTEN = (
    "135M: 단계 1의 세 칸이 모두 순서 3, 5, 6의 판정인데 뒤 단계의 칸 26개가 판정 불가(base·ctx)로 적혀 "
    "있지 않다"
)
MINE_360 = [cell for cell in REQUIRED_CELLS if cell.base == "s360"]


@pytest.mark.parametrize(
    "others",
    [
        dict.fromkeys(MINE_360, CALIBRATION),
        {cell: R if stage(cell) < 3 else NONE for cell in MINE_360},
    ],
    ids=["360M은 관문에 걸림", "360M은 단계 2까지 반증"],
)
def test_the_later_cells_of_a_ruled_base_are_written_so(others, tmp_path, capsys):
    record = states({**RULED_FIRST, **others}, NONE)
    code, found, _ = command_of_states(tmp_path, capsys, record)
    refused(code, found)
    assert found["stop"] == NOT_WRITTEN


def test_the_ruled_base_beside_a_base_that_went_on_stops_too(tmp_path, capsys):
    given = {**RULED_FIRST, **dict.fromkeys(MINE_360, R)}
    refused(*command_of_states(tmp_path, capsys, states(given, NONE))[:2], NOT_WRITTEN)
    # 뒤 단계의 칸에 판정이 있으면 다른 글이다.
    given = {**RULED_FIRST, **dict.fromkeys(MINE_360, CALIBRATION), ol1(1): R}
    code, found, _ = command_of_states(tmp_path, capsys, states(given, NONE))
    refused(code, found, f"135M: {NOT_AFTER}")
    assert "적혀 있지 않다" not in found["stop"]


def test_the_files_write_the_later_cells_of_a_ruled_base(tmp_path, capsys):
    code, found = with_optional(tmp_path, capsys, with_first(3, 5, 6), measured="yes")
    assert code == 0 and found["whole"]["text"] == "판정 불가"
    assert found["whole"]["states_by_base"]["s135"]["판정 불가"] == 29
    assert found["hand_over"]["result"] == "넘길 칸 없음"


# 손으로 적은 상태의 OL-1 미분 방식

ONE_OF_TWO = "ol1-one"
FIRST_WAY, SECOND_WAY = "ol1-first", "ol1-second"
WAYS = {
    ONE_OF_TWO: "OL-1 소규모(미분 방식 하나)(ol1-one)",
    FIRST_WAY: "OL-1 소규모의 1차 근사(ol1-first)",
    SECOND_WAY: "OL-1 소규모의 2차 미분(ol1-second)",
}


def with_methods(method, default=R) -> dict:
    """단계 3·4의 OL-1 칸 여덟에 `method(칸)`을 적은 상태 파일."""
    record, count = states(default=default), 0
    for one in record["cells"]:
        if one["cell"]["write_method"] == ONE_OF_TWO:
            one["cell"] = {**one["cell"], "write_method": method(Cell(**one["cell"]))}
            count += 1
    assert count == 8
    return record


MIXED = {
    "기반마다": (lambda c: FIRST_WAY if c.base == "s135" else SECOND_WAY, (FIRST_WAY, SECOND_WAY)),
    "단계마다": (
        lambda c: FIRST_WAY if c.augmentation == "b" else SECOND_WAY, (FIRST_WAY, SECOND_WAY),
    ),
    "하나만 적음": (
        lambda c: FIRST_WAY if (c.base, c.k, c.augmentation) == ("s360", 3, "c") else ONE_OF_TWO,
        (FIRST_WAY, ONE_OF_TWO),
    ),
}  # fmt: skip


@pytest.mark.parametrize("case", MIXED)
def test_the_later_ol1_cells_written_by_hand_have_one_method(case, tmp_path, capsys):
    method, mixed = MIXED[case]
    code, found, _ = command_of_states(tmp_path, capsys, with_methods(method))
    refused(code, found)
    assert found["stop"] == (
        f"단계 3·4의 OL-1 칸들의 미분 방식이 섞여 있다: {', '.join(WAYS[one] for one in mixed)}"
    )


@pytest.mark.parametrize("method", WAYS)
def test_one_method_for_all_the_later_cells_is_taken(method, tmp_path, capsys):
    code, found, _ = command_of_states(tmp_path, capsys, with_methods(lambda _: method))
    assert code == 0 and found["whole"]["text"] == "반증(장난감 세계)"

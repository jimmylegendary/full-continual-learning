"""판정 결과 파일에서 낸 전체 판정: 되풀이의 동일성, 출처, 모순(criteria.md 3·5.2·5.3·5.5절).

결과는 손으로 적은 순서표의 조건이고 모델 출력이 아니다. 단계 2 ~ 4와 되풀이의 실제 결과는 아직 없다.
"""

from __future__ import annotations

import json
import math
from fractions import Fraction as F

import pytest

from experiments.p1.spk1.judge import overall, runs, stages, tables
from experiments.p1.spk1.judge.cell import Cell
from experiments.p1.spk1.judge.overall import REQUIRED_CELLS
from tests.p1.test_overall_common import (
    CALIBRATION, NONE, PASSED, R, S, command, command_of_states, every, file_of, files_of,
    first_stage, identity, later, ol1, plan_of, rank_site, records, result, second_stage, stage,
    states, worlds,
)  # fmt: skip

ONE, THREE = Cell("s135", 1), Cell("s135", 3)
MARK = "리허설(근거 아님)"
NEITHER = ("whole", "hand_over", "dev_repeats")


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
        {"criteria.md": "d" * 64, "toy_world_spec.md": "9" * 64}, "등록 문서의 sha256",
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
    results[ONE] = {**results[ONE], "environment": {"gpu": "one", "auxiliary_batch": 1}}
    repeats[ONE] = {**repeats[ONE], "environment": {"gpu": "two", "auxiliary_batch": 8}}
    code, found, _ = command(tmp_path, capsys, files_of(results, repeats))
    assert code == 0 and found["environments"] == [
        {
            "cell": overall.name(ONE),
            "judged": {"gpu": "one", "auxiliary_batch": 1},
            "repeated": {"gpu": "two", "auxiliary_batch": 8},
        }
    ]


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
        (None, repeats),
    ]
    files = [file_of(*part, rehearsal=n == at) for n, part in enumerate(parts)]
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
    files = [*files_of(results), file_of(extra, {ol1(10): result(10)})]
    code, found, _ = command(tmp_path, capsys, files)
    (one,) = found["whole"].pop("optional")
    assert code == 0 and (one["cell"], one["judged"]) == (vars(ol1(10)), S)
    assert found["whole"] == {k: v for k, v in plain["whole"].items() if k != "optional"}
    files[-1] = file_of({ol1(10): {**result(10), "orders": {}}})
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
    code, found, _ = command(tmp_path, capsys, [file_of(results), file_of(repeats=unrun)])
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

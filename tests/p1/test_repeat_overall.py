"""판정 명령이 쓴 판정의 결과 파일과 되풀이의 결과 파일을 모은 전체 판정(criteria.md 5.3절).

두 파일은 손으로 정한 맞힌 수의 shard에서 `judge judge`가 쓴 것이다. 모델은 없고 SPK-1의 결과가 아니다.
한 단계의 되풀이의 설정과 진단 실행의 표시는 손으로 적은 결과로도 본다.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from fractions import Fraction as F
from pathlib import Path

import pytest

from experiments.p1.spk1.common import codehash, shard
from experiments.p1.spk1.judge import __main__ as judging
from experiments.p1.spk1.judge import overall, stages
from experiments.p1.spk1.judge.cell import Cell
from experiments.p1.spk1.toy_world import files as world_files
from tests.p1.test_judge_files import (
    FACTS, GOOD, MAIN, Maker, make_settings, register_invented, save, write_worlds,
)  # fmt: skip
from tests.p1.test_judge_settings import REPEATED, _calibrated, calibration_file, repeating
from tests.p1.test_overall_common import (
    BASES, CRITERIA_NAME, DIAGNOSTIC, JUDGED_WITH, REPEATED_WITH, command, file_of, files_of,
    first_stage, later, ol1, repeat_file, result, second_stage,
)  # fmt: skip

STEPS = (1, 3, 10)
ONE, THREE = Cell("s135", 1), Cell("s135", 3)
LOW, HALFWAY = (4, 32, 8, 4), (4, 32, 16, 4)  # ρ_판정 = 0, (16 - 8)/(32 - 8) = 1/3
NOT_YET = ("--base", "s135", "--ol1-measured", "no")
NEITHER = ("whole", "hand_over", "dev_repeats", "steps", "diagnostic_run")
EASY = "세계가 쉬운지는 보지 않았다"


def refused(found: tuple, *words: str) -> str:
    """종료 코드 1이고 전체 판정이 없다. 까닭을 준다."""
    code, shown, _ = found
    assert code == 1 and not set(NEITHER) & set(shown)
    for word in words:
        assert word in shown["stop"], shown["stop"]
    return shown["stop"]


# --- 판정 명령이 쓴 파일 --------------------------------------------------------------------------


class Written:
    """단계 1의 여섯 칸의 판정(135M의 k = 3만 성공, 나머지는 반증)과, 그 칸의 되풀이 여섯 가지."""

    def __init__(self, root: Path) -> None:
        self.root, self.text = root, root / "general_text.jsonl"
        self.text.write_text("a general text\n")
        self.folders = {base: root / "models" / base for base in BASES}
        for base, folder in self.folders.items():
            folder.mkdir(parents=True)
            (folder / "model.safetensors").write_text(f"{base} weights")
            (folder / "tokenizer.json").write_text("tokenizer")
        worlds = write_worlds(root / "judgement", MAIN)
        record = make_settings(worlds, self.text)
        chosen = {base: _calibrated(dict.fromkeys(STEPS, "0.1")) for base in BASES}
        self.calibration = save(root / "calibration.json", calibration_file(record, chosen))
        record["calibration_sha256"] = self.sha256(self.calibration)
        settings = save(root / "settings-judgement.json", record)
        maker = Maker(settings)
        for base in BASES:
            maker.shard(root / "judged", base, None)
            for world in MAIN:
                maker.shard(root / "judged", base, world)
                for k in STEPS:
                    counts = GOOD if Cell(base, k) == THREE else LOW
                    maker.shard(root / "judged", base, world, k=k, counts=counts)
        self.judged = self.judge("judgement", settings, "judged")
        # 쓰기를 시작한 칸이 없는 판정: 다른 일반 글과, INVALID로 끝난 360M의 control
        maker.shard(root / "failed", "s360", MAIN[0], invalid="it failed")
        (root / "another.jsonl").write_text("another text\n")
        self.unjudged = self.judge("judgement", settings, "failed", text=root / "another.jsonl")

        self.cells = stages.cells_to_repeat([self.judged], 1, measured=False)
        worlds = write_worlds(root / "repeat", REPEATED)
        again = repeating(
            record,
            *map(vars, self.cells),
            judgement_settings_sha256=self.sha256(settings),
            judgement_results_sha256=[hashlib.sha256(self.judged).hexdigest()],
        )
        again["worlds"] = {name: world_files.world_sha256(worlds / name) for name in REPEATED}
        settings = save(root / "settings-repeat.json", again)
        self.settings_sha256 = self.sha256(settings)
        maker = Maker(settings)
        maker.shard(root / "text", "s135", None)
        for world in REPEATED:
            maker.shard(root / "control", "s135", world)
            for name, counts in (("good", GOOD), ("low", LOW), ("halfway", HALFWAY)):
                maker.shard(root / f"{name}-{world}", "s135", world, k=3, counts=counts)
        maker.shard(root / "broken", "s135", REPEATED[2], k=3, function=False)
        good, low, halfway = (
            [f"{name}-{world}" for world in REPEATED] for name in ("good", "low", "halfway")
        )
        self.repeats = {
            name: self.judge("repeat", settings, "control", *runs)
            for name, runs in {
                "성공": ["text", *good],
                "반증": ["text", *low],
                "중간": ["text", *halfway],
                "판정 불가(표본)": ["text", *good[:2]],  # 쌍이 40개다
                "판정 불가(원능력 측정 없음)": good,  # 빈 가지의 일반 글이 없다
                "INVALID": ["text", *good[:2], "broken"],
            }.items()
        }

    @staticmethod
    def sha256(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def judge(self, phase: str, settings: Path, *runs: str, text: Path | None = None) -> bytes:
        out = self.root / "out" / "-".join(runs)
        assert judging.main([
            "judge", "--settings", str(settings), "--worlds-dir", str(self.root / phase),
            "--general-text", str(text or self.text), "--calibration", str(self.calibration),
            *(f"--weights={base}={folder}" for base, folder in self.folders.items()),
            "--out", str(out), *(str(self.root / run) for run in runs),
        ]) == 0  # fmt: skip
        return (out / "result.json").read_bytes()


@pytest.fixture(scope="module")
def made(tmp_path_factory) -> Written:
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(shard, "_facts", lambda: FACTS)
        register_invented(patch)
        return Written(tmp_path_factory.mktemp("made"))


# criteria.md 5.3절의 두 표에서 손으로 낸 것. 단계 2 ~ 4를 돌지 않아 어느 행이든 「진행 중」이다.
# 되풀이의 판정 -> (최종 상태, 행, 전체 판정, 다음 일, 되풀이한 칸, 다시 성공한 칸)
PENDING = ("판정 불가(되풀이 대기)", 5, "판정 불가", "되풀이한다", 0, 0)
NOT_AGAIN = ("중간(되풀이에서 성공하지 못함)", 4, "중간", "끝남", 1, 0)
PATHS = {
    "성공": ("확인된 성공", 1, "성공(장난감 세계, 일차 확인)", "끝남", 1, 1),
    "반증": NOT_AGAIN,
    "중간": NOT_AGAIN,
    "판정 불가(표본)": ("판정 불가(되풀이: 표본)", 5, "판정 불가", "끝남", 1, 0),
    "판정 불가(원능력 측정 없음)": (
        "판정 불가(되풀이: 원능력 측정 없음)", 5, "판정 불가", "다시 측정", 1, 0,
    ),
    "INVALID": PENDING,
    None: PENDING,
}  # fmt: skip


@pytest.mark.parametrize("repeated", PATHS)
def test_the_judgement_and_its_repeat_give_the_state_of_the_cell(repeated, made, tmp_path, capsys):
    files = [made.judged]
    if repeated is not None:
        (cell,) = json.loads(made.repeats[repeated])["repeats"]
        assert (cell["cell"], cell["judgement"]) == (vars(THREE), repeated)
        files.append(made.repeats[repeated])
    code, found, _ = command(tmp_path, capsys, files, *NOT_YET)
    state, row, text, action, count, succeeded = PATHS[repeated]
    whole = found["whole"]
    assert code == 0 and found["stop"] is None and found["counts_as_evidence"] is True
    assert whole["states"][overall.name(THREE)] == state
    assert (whole["row"], whole["text"]) == (row, f"{text}, 진행 중")
    assert found["steps"][overall.name(THREE)]["action"] == action
    assert found["finished"] is False
    assert whole["repeats"]["1"] == {"repeated": count, "succeeded": succeeded}
    others = [Cell(base, k) for base in BASES for k in STEPS if Cell(base, k) != THREE]
    assert {whole["states"][overall.name(cell)] for cell in others} == {"반증"}


def test_the_cells_of_the_repeat_are_those_of_the_plan(made):
    assert made.cells == [THREE]


def test_the_hand_written_repeat_has_the_shape_of_the_command(made):
    real = json.loads(made.repeats["성공"])
    given = json.loads(repeat_file({THREE: result(10)}))
    assert set(real) == set(given) and set(real["repeat_run"]) == set(given["repeat_run"])
    assert real["cells"] == given["cells"] == [] and real["groups"] == given["groups"] == {}
    (one,), (other,) = real["repeats"], given["repeats"]
    assert set(other) <= set(one) and set(other["identity"]) == set(one["identity"])
    assert one["environment"]["settings_sha256"] == real["settings_sha256"] == made.settings_sha256
    assert other["environment"]["settings_sha256"] == given["settings_sha256"]


# 멈춤


def changed(payload: bytes, change, part: str = "repeats", cell: Cell = THREE) -> bytes:
    """칸 하나의 기록을 `change`로 고친 결과 파일."""
    record = json.loads(payload)
    (one,) = (one for one in record[part] if one["cell"] == vars(cell))
    change(one)
    return json.dumps(record, ensure_ascii=False).encode()


def identified(payload: bytes, part: str = "repeats", **changes) -> bytes:
    """식별 값을 바꾼다. η는 칸에 따로 적힌 것도 함께 바꾼다."""

    def change(one):
        one["identity"].update(changes)
        one["eta"] = one["identity"]["eta"]

    return changed(payload, change, part)


def bound(payload: bytes, *judged: bytes, **more) -> bytes:
    """되풀이의 결과 파일이 적은 판정 결과 파일의 sha256을 `judged`의 것으로 바꾼다."""
    record = json.loads(payload)
    listed = sorted(hashlib.sha256(one).hexdigest() for one in judged)
    record["repeat_run"] |= {"judgement_results_sha256": listed, **more}
    return json.dumps(record, ensure_ascii=False).encode()


@pytest.mark.parametrize("judged", ["반증", "NOT RUN"])
def test_a_repeat_of_a_cell_that_did_not_succeed_stops(judged, made, tmp_path, capsys):
    """성공이 아닌 칸의 되풀이와, 판정이 없는 칸의 되풀이."""
    again, first = made.repeats["성공"], made.judged
    if judged == "반증":
        again = changed(again, lambda one: one["cell"].update(k=1))
        name = overall.name(ONE)
    else:
        record = json.loads(first)
        record["cells"] = [one for one in record["cells"] if one["cell"] != vars(THREE)]
        first, name = json.dumps(record, ensure_ascii=False).encode(), overall.name(THREE)
        again = bound(again, first)
    found = command(tmp_path, capsys, [first, again], *NOT_YET)
    refused(found, f"{name}: 판정 세계의 판정이 {judged}인데 되풀이의 판정이 성공이다")


NINES = "9" * 64
OTHER = {  # 식별 값 -> (다른 값을 주는 함수, 까닭에 적히는 이름)
    "eta": (lambda _: "0.3", "η"),
    "code_sha256": (lambda _: NINES, "코드 경로의 내용 hash"),
    "documents": (lambda old: {**old, next(iter(old)): NINES}, "등록 문서의 sha256"),
    "general_text_sha256": (lambda _: NINES, "일반 글의 sha256"),
    "base_revision": (lambda _: "9" * 40, "기반의 revision"),
    "base_files": (lambda old: {**old, "model.safetensors": NINES}, "기반의 파일"),
    "write_settings": (lambda old: {**old, "norm_clip": 2.0}, "쓰기 설정"),
    "calibration_sha256": (lambda _: NINES, "보정 결과의 sha256"),
}


@pytest.mark.parametrize("key", OTHER)
def test_a_repeat_with_another_value_of_the_setup_stops(key, made, tmp_path, capsys):
    (one,) = json.loads(made.repeats["성공"])["repeats"]
    assert set(one["identity"]) == set(OTHER)
    change, name = OTHER[key]
    again = identified(made.repeats["성공"], **{key: change(one["identity"][key])})
    found = command(tmp_path, capsys, [made.judged, again], *NOT_YET)
    stop = refused(found, overall.name(THREE))
    assert stop.endswith(f"되풀이의 설정이 판정과 다르다: {name}")


@pytest.mark.parametrize("seeds", [(2000, 2001, 2002), (2006, 2007, 2008)])
def test_a_repeat_in_the_worlds_of_something_else_stops(seeds, made, tmp_path, capsys):
    """판정 세계와, 단계 2의 되풀이 세계."""

    def moved(one):
        worlds = one["by_world"].values()
        one["by_world"] = {f"toy1-main-{n}": w for n, w in zip(seeds, worlds, strict=True)}

    files = [made.judged, changed(made.repeats["성공"], moved)]
    refused(command(tmp_path, capsys, files, *NOT_YET), "결과가 쓴 세계가", f"toy1-main-{seeds[0]}")


def test_two_repeats_of_one_cell_stop(made, tmp_path, capsys):
    files = [made.judged, made.repeats["INVALID"], made.repeats["성공"]]
    refused(command(tmp_path, capsys, files, *NOT_YET), "repeats: 한 칸의 결과가 둘이다")


# 되풀이를 만든 판정의 결과 파일


def short(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()[:12]


def later_judgement(payload: bytes) -> bytes:
    """같은 칸을 다른 때에 판정한 파일. 칸의 값은 같고 실행마다 달라지는 것만 다르다."""
    record = json.loads(payload)
    next(iter(record["runs"].values()))["run_folder"] = "another-run"
    return json.dumps(record, ensure_ascii=False).encode()


def with_one_more_success(payload: bytes) -> bytes:
    """135M의 k = 1도 예비 성공인 판정."""
    record = json.loads(payload)
    (first,), (third,) = (
        [n for n, one in enumerate(record["cells"]) if one["cell"] == vars(cell)]
        for cell in (ONE, THREE)
    )
    record["cells"][first] = {**record["cells"][third], "cell": vars(ONE)}
    return json.dumps(record, ensure_ascii=False).encode()


def test_a_repeat_is_joined_with_the_judgement_that_it_was_made_from(made, tmp_path, capsys):
    a, r = made.judged, made.repeats["성공"]
    for files in ([a, r], [r, a]):
        code, found, _ = command(tmp_path, capsys, files, *NOT_YET)
        assert code == 0 and found["whole"]["states"][overall.name(THREE)] == "확인된 성공"
        assert found["hand_over"]["result"] == "넘긴다"


@pytest.mark.parametrize("change", [later_judgement, with_one_more_success])
def test_a_repeat_with_another_judgement_stops(change, made, tmp_path, capsys):
    a, r = made.judged, made.repeats["성공"]
    b = change(a)
    head = f"되풀이의 결과 파일 {short(r)}"
    stop = refused(command(tmp_path, capsys, [b, r], *NOT_YET))
    assert stop == (
        f"{head}: 적힌 판정 결과 파일을 함께 받지 않았다: {short(a)}; "
        f"{head}: 함께 받은 판정 결과 파일이 적혀 있지 않다: {short(b)}"
    )
    # 되풀이를 만든 판정과 다시 낸 판정을 함께 주어도 어느 것이 틀렸는지 적는다.
    refused(
        command(tmp_path, capsys, [a, b, r], *NOT_YET),
        "cells: 한 칸의 결과가 둘이다",
        f"{head}: 함께 받은 판정 결과 파일이 적혀 있지 않다: {short(b)}",
    )


def test_a_repeat_without_its_judgement_stops(made, tmp_path, capsys):
    a, r = made.judged, made.repeats["성공"]
    why = f"되풀이의 결과 파일 {short(r)}: 적힌 판정 결과 파일을 함께 받지 않았다: {short(a)}"
    refused(command(tmp_path, capsys, [r], *NOT_YET), why)


def test_a_judgement_in_two_files_is_bound_as_a_whole(tmp_path, capsys):
    """기반마다의 결과 파일 둘. 하나만 적혀 있거나 하나만 받았으면 멈춘다."""
    small, big = (
        file_of({c: one for c, one in TWO.items() if c.base == base}) for base in BASES
    )
    # 360M의 파일이 없으면 그 기반의 단계 1을 기다리지 않은 되풀이이기도 하다.
    names = [f"단계 1, 360M, 전 층 r8, 학습 없는 쓰기, 증강 없음, k = {k} NOT RUN" for k in STEPS]
    waited = (
        "단계 1, 135M, 전 층 r8, 학습 없는 쓰기, 증강 없음, k = 3: 단계 1의 판정이 끝나지 않았는데 되풀이의 "
        f"판정이 있다: {', '.join(names)}"
    )
    for listed, given, why in (
        ([small, big], [small, big], None),
        ([small], [small, big], f"함께 받은 판정 결과 파일이 적혀 있지 않다: {short(big)}"),
        (
            [small, big], [small],
            f"적힌 판정 결과 파일을 함께 받지 않았다: {short(big)}; {waited}",
        ),
    ):  # fmt: skip
        again = repeat_file({THREE: AGAIN[THREE]}, listed)
        found = command(tmp_path, capsys, [*given, again], *NOT_YET)
        if why is None:
            assert found[0] == 0
        else:
            assert refused(found) == f"되풀이의 결과 파일 {short(again)}: {why}"


def test_a_judgement_of_another_stage_need_not_be_known_to_the_repeat(tmp_path, capsys):
    """단계 1의 되풀이를 만든 뒤에 돈 단계 2의 판정이다."""
    trained = {c: r for c, r in second_stage().items() if c.write_method != "untrained"}
    first, second = file_of(TWO), file_of(trained)
    again = repeat_file(AGAIN, [first])
    assert command(tmp_path, capsys, [first, second, again])[0] == 0


def test_the_repeat_of_an_optional_cell_is_bound_too(tmp_path, capsys):
    required, optional = ol1(1), ol1(10)
    judged = files_of({**first_stage(), **second_stage(), required: result(8, rho=F(0))})
    judged.append(file_of({optional: result(10, rho=F(1))}))
    for listed, code in ((judged, 0), (judged[:1] + judged[2:], 1)):
        again = repeat_file({optional: result(10)}, listed)
        found = command(tmp_path, capsys, [*judged, again])
        assert found[0] == code
    assert refused(found) == (
        f"되풀이의 결과 파일 {short(again)}: 함께 받은 판정 결과 파일이 적혀 있지 않다: "
        f"{short(judged[1])}"
    )


@pytest.mark.parametrize("listed", ["없음", None, [], ["6" * 63], [None], "6" * 64, {}])
def test_a_repeat_names_the_files_of_its_judgement(listed, made, tmp_path, capsys):
    record = json.loads(made.repeats["성공"])
    record["repeat_run"]["judgement_results_sha256"] = listed
    if listed == "없음":
        del record["repeat_run"]["judgement_results_sha256"]
    payload = json.dumps(record, ensure_ascii=False).encode()
    stop = refused(command(tmp_path, capsys, [made.judged, payload], *NOT_YET))
    why = "판정 결과 파일의 sha256의 목록이 없다: "
    assert stop.startswith(f"되풀이의 결과 파일 {short(payload)}: {why}") and ";" not in stop


@pytest.mark.parametrize("digest", ["없음", None, "", "9" * 63, 9, NINES])
def test_a_repeat_names_the_settings_of_its_judgement(digest, made, tmp_path, capsys):
    record = json.loads(made.repeats["성공"])
    record["repeat_run"]["judgement_settings_sha256"] = digest
    if digest == "없음":
        del record["repeat_run"]["judgement_settings_sha256"]
    payload = json.dumps(record, ensure_ascii=False).encode()
    stop = refused(command(tmp_path, capsys, [made.judged, payload], *NOT_YET))
    why = "판정 설정의 sha256이 없다: "
    if digest == NINES:
        why = (
            "적힌 판정 설정의 sha256 999999999999이 판정 결과 파일의 것과 다르다: "
            f"{short(made.judged)}"
        )
    assert stop.startswith(f"되풀이의 결과 파일 {short(payload)}: {why}") and ";" not in stop


# 같은 설정인지 견주는 값의 꼴


def of_both(made, change) -> list[bytes]:
    """판정과 되풀이의 같은 칸을 같게 고친 두 파일."""
    first = changed(made.judged, change, "cells")
    return [first, bound(changed(made.repeats["성공"], change), first)]


def clipped(value):
    """쓰기 설정의 norm_clip을 바꾸거나(「없음」이면) 뺀다."""

    def change(one):
        if value == "없음":
            del one["identity"]["write_settings"]["norm_clip"]
        else:
            one["identity"]["write_settings"]["norm_clip"] = value

    return change


def test_the_step_size_of_the_cell_is_that_of_its_setup(made, tmp_path, capsys):
    """칸에 따로 적힌 η만 다르다. 없어도 다른 것이다."""
    a, r = made.judged, made.repeats["성공"]
    first = changed(a, lambda one: one.update(eta="0.3"), "cells")
    other = [first, bound(r, first)]
    for files, part, shown in (
        ([a, changed(r, lambda one: one.update(eta="0.3"))], "되풀이", "'0.3'"),
        ([a, changed(r, lambda one: one.pop("eta"))], "되풀이", "None"),
        (other, "판정 세계", "'0.3'"),
    ):
        stop = refused(command(tmp_path, capsys, files, *NOT_YET))
        name = overall.name(THREE)
        assert stop == f"{part}: {name}: 칸에 적힌 η {shown}가 견줄 값의 η '0.1'와 다르다"


def test_a_norm_clip_of_another_kind_or_without_a_value_stops(made, tmp_path, capsys):
    a, r = made.judged, made.repeats["성공"]
    name = overall.name(THREE)
    missing = "쓰기 설정(write settings: missing ['norm_clip'], unexpected [])"
    true = "쓰기 설정(norm_clip must be a finite positive number: True)"
    for files, words in (
        ([a, changed(r, clipped(True))], [f"되풀이: {name}: ", true]),
        ([a, changed(r, clipped("없음"))], [f"되풀이: {name}: ", missing]),
        (of_both(made, clipped("없음")), [f"판정 세계: {name}: ", missing]),
        (of_both(made, clipped(True)), [f"판정 세계: {name}: ", true]),
    ):
        refused(command(tmp_path, capsys, files, *NOT_YET), "견줄 값의 꼴이 틀리다", *words)
    # 꼴은 맞고 글자가 다르다: 1.0과 1
    found = command(tmp_path, capsys, [a, changed(r, clipped(1))], *NOT_YET)
    assert refused(found) == f"{name}: 되풀이의 설정이 판정과 다르다: 쓰기 설정"
    assert command(tmp_path, capsys, of_both(made, clipped(1)), *NOT_YET)[0] == 0


WRONG_SHAPES = [  # (식별 값, 옛 값 -> 꼴이 틀린 값, 까닭의 글)
    *(
        ("eta", lambda _, text=text: text, f"견줄 값의 꼴이 틀리다: η {text!r}")
        for text in ("0.10", "1e-1", "0", "-0.1", "NaN", "십분의 일", 0.1)
    ),
    ("code_sha256", lambda _: "9" * 63, "견줄 값의 꼴이 틀리다: 코드 경로의 내용 hash '999"),
    ("code_sha256", lambda _: "G" * 64, "견줄 값의 꼴이 틀리다: 코드 경로의 내용 hash 'GGG"),
    ("general_text_sha256", lambda _: "글", "견줄 값의 꼴이 틀리다: 일반 글의 sha256 '글'"),
    ("calibration_sha256", lambda _: 4, "견줄 값의 꼴이 틀리다: 보정 결과의 sha256 4"),
    (
        "documents",
        lambda old: {name: sha for name, sha in old.items() if name != CRITERIA_NAME},
        f"견줄 값의 꼴이 틀리다: 등록 문서의 sha256({CRITERIA_NAME})",
    ),
    (
        "documents",
        lambda old: {**old, CRITERIA_NAME: "d"},
        f"견줄 값의 꼴이 틀리다: 등록 문서의 sha256({CRITERIA_NAME})",
    ),
    (
        "documents",
        lambda old: {**old, "another.md": NINES},
        "견줄 값의 꼴이 틀리다: 등록 문서의 sha256(another.md)",
    ),
    ("documents", lambda _: "9" * 64, "견줄 값의 꼴이 틀리다: 등록 문서의 sha256 '999"),
    ("base_revision", lambda _: "", "견줄 값이 없다: 기반의 revision"),
    ("base_revision", lambda _: " ", "견줄 값의 꼴이 틀리다: 기반의 revision ' '"),
    ("base_revision", lambda _: 7, "견줄 값의 꼴이 틀리다: 기반의 revision 7"),
    ("base_files", lambda _: {}, "견줄 값이 없다: 기반의 파일"),
    ("base_files", lambda _: ["model.safetensors"], "견줄 값의 꼴이 틀리다: 기반의 파일 ['model"),
    (
        "base_files",
        lambda old: {**old, "model.safetensors": None},
        "견줄 값의 꼴이 틀리다: 기반의 파일(model.safetensors)",
    ),
    ("write_settings", lambda old: {**old, "eta": 0.1}, "견줄 값의 꼴이 틀리다: 쓰기 설정("),
    ("write_settings", lambda old: {**old, "dtype": ""}, "견줄 값의 꼴이 틀리다: 쓰기 설정("),
]


@pytest.mark.parametrize("case", range(len(WRONG_SHAPES)))
def test_a_value_of_the_wrong_shape_in_both_is_not_the_same_setup(case, made, tmp_path, capsys):
    """판정과 되풀이에 같은 틀린 값이 있다."""
    key, change, why = WRONG_SHAPES[case]

    def both(one):
        one["identity"][key] = change(one["identity"][key])
        one["eta"] = one["identity"]["eta"]

    stop = refused(command(tmp_path, capsys, of_both(made, both), *NOT_YET))
    assert stop.startswith(f"판정 세계: {overall.name(THREE)}: {why}")


def test_every_compared_value_has_a_wrong_shape():
    assert {key for key, _, _ in WRONG_SHAPES} == set(OTHER)


# 순서


@pytest.mark.parametrize("order", [1, 11, None, "10", True, 10.0])
@pytest.mark.parametrize("part", ["cells", "repeats"])
def test_the_order_of_a_cell_is_the_first_row_of_its_conditions(
    part, order, made, tmp_path, capsys
):
    a, r = made.judged, made.repeats["성공"]
    if part == "cells":
        a = changed(a, lambda one: one.update(order=order), "cells")
        files = [a, bound(r, a)]
    else:
        files = [a, changed(r, lambda one: one.update(order=order))]
    where = {"cells": "판정 세계", "repeats": "되풀이"}[part]
    assert refused(command(tmp_path, capsys, files, *NOT_YET)) == (
        f"{where}: {overall.name(THREE)}: 걸린 순서가 {order!r}인데 순서표의 조건에서 처음 걸린 행은 "
        "10이다"
    )


def test_an_overwritten_cell_keeps_the_order_before_it(made, tmp_path, capsys):
    """읽기 갈림으로 덮어쓴 칸의 순서는 덮어쓰기 전의 것이다."""
    split = "판정 불가(읽기 갈림)"

    def overwrite(one, order=10):
        one.update(judgement=split, order_table=split, order_table_judgement="성공", order=order)

    first = changed(made.judged, overwrite, "cells")
    code, found, _ = command(tmp_path, capsys, [first], *NOT_YET)
    assert code == 0 and found["whole"]["states"][overall.name(THREE)] == split
    first = changed(made.judged, lambda one: overwrite(one, 2), "cells")
    refused(command(tmp_path, capsys, [first], *NOT_YET), "걸린 순서가 2인데", "10이다")


# 결과 파일의 맨 위에 적힌 것


def test_the_problems_of_a_file_are_shown_and_do_not_stop(made, tmp_path, capsys):
    before = command(tmp_path, capsys, [made.judged], *NOT_YET)[1]
    assert [(one.get("problems"), one.get("unfinished")) for one in before["files"]] == [([], [])]
    why, shard_id = "일반 글이(가) 설정에 등록한 것과 다르다", "spk1_s360_toy1-main-2000_control"
    for change, problems, unfinished in (
        ({"problems": [why]}, [why], []),
        ({"unfinished": {shard_id: "it failed"}}, [], {shard_id: "it failed"}),
    ):
        payload = json.dumps(json.loads(made.judged) | change, ensure_ascii=False).encode()
        files = [payload, bound(made.repeats["성공"], payload)]
        code, found, _ = command(tmp_path, capsys, files, *NOT_YET)
        first, second = found["files"]
        assert code == 0 and (first.get("problems"), first.get("unfinished")) == (problems, unfinished)
        assert first["sha256"] == hashlib.sha256(payload).hexdigest()
        assert (second.get("problems"), second.get("unfinished")) == ([], [])
        assert found["whole"]["states"][overall.name(THREE)] == "확인된 성공"
        assert command(tmp_path, capsys, [payload], *NOT_YET)[1]["whole"] == before["whole"]


def test_the_problems_that_the_command_wrote_are_shown(made, tmp_path, capsys):
    """일반 글이 다르고 360M의 control이 INVALID로 끝난 판정. 쓰기를 시작한 칸은 없다."""
    code, found, _ = command(tmp_path, capsys, [made.unjudged], *NOT_YET)
    (one,) = found["files"]
    assert code == 0 and found["whole"]["text"] == "판정 불가, 진행 중"
    assert one.get("problems") == ["일반 글이(가) 설정에 등록한 것과 다르다"]
    assert list(one.get("unfinished")) == ["spk1_s360_toy1-main-2000_control"]
    assert "it failed" in json.dumps(one.get("unfinished"), ensure_ascii=False)


# 칸들 사이


@pytest.mark.parametrize("key", ["documents", "general_text_sha256", "base_revision", "base_files"])
def test_a_repeat_and_its_judgement_with_the_setup_of_no_other_cell_stop(
    key, made, tmp_path, capsys
):
    """한 칸의 판정과 되풀이는 서로 같고 나머지 칸과 다르다."""
    (one,) = json.loads(made.repeats["성공"])["repeats"]
    change, name = OTHER[key]
    value = {key: change(one["identity"][key])}
    first = identified(made.judged, "cells", **value)
    files = [first, bound(identified(made.repeats["성공"], **value), first)]
    mine = overall.name(THREE)
    stop = refused(command(tmp_path, capsys, files, *NOT_YET), f"{mine}, {mine}(되풀이)")
    assert f"칸들의 {name}" in stop and "이(가) 서로 다르다" in stop


def test_the_repeat_is_listed_under_the_code_of_its_judgement(made, tmp_path, capsys):
    """판정의 칸들 사이에서는 코드 hash가 달라도 된다."""
    first = identified(made.judged, "cells", code_sha256=NINES)
    files = [first, bound(identified(made.repeats["성공"], code_sha256=NINES), first)]
    code, found, _ = command(tmp_path, capsys, files, *NOT_YET)
    assert code == 0
    listed = {one["code_sha256"]: (one["judged"], one["repeated"]) for one in found["codes"]}
    name = overall.name(THREE)
    assert len(listed) == 2 and listed.pop(NINES) == ([name], [name])
    ((judged, repeated),) = listed.values()
    assert len(judged) == 5 and name not in judged and repeated == []


# --- 한 단계의 되풀이는 설정 하나 ----------------------------------------------------------------------

BIG = Cell("s360", 1)
TWO = first_stage(s135=(8, 10, 8), s360=(10, 8, 8))
AGAIN = {THREE: result(10), BIG: result(8)}
ANOTHER = "a" * 64


def of(*cells: Cell, **options) -> bytes:
    return repeat_file({cell: AGAIN[cell] for cell in cells}, files_of(TWO), **options)


def test_the_repeats_of_a_stage_come_from_one_file_of_settings(tmp_path, capsys):
    """칸을 나눠 서로 다른 설정으로 되풀이하면 멈춘다. 같은 설정이면 파일이 둘이어도 받는다."""
    files = [*files_of(TWO), of(THREE), of(BIG, digest=ANOTHER)]
    listed = f"{REPEATED_WITH[1]}: {overall.name(THREE)} / {ANOTHER}: {overall.name(BIG)}"
    refused(
        command(tmp_path, capsys, files, *NOT_YET),
        f"단계 1의 되풀이 칸들이 서로 다른 실행 설정에서 나왔다: {listed}",
    )
    for repeats in ([of(THREE), of(BIG)], [of(THREE, BIG)]):
        assert command(tmp_path, capsys, [*files_of(TWO), *repeats], *NOT_YET)[0] == 0


def test_an_invalid_repeat_is_of_the_same_settings_too(tmp_path, capsys):
    """INVALID로 끝난 칸도 세계를 돌려 낸 판정이다. 돌지 않은 칸(NOT RUN)은 보지 않는다."""
    invalid = repeat_file({BIG: result(1)}, files_of(TWO), digest=ANOTHER)
    files = [*files_of(TWO), of(THREE), invalid]
    refused(command(tmp_path, capsys, files, *NOT_YET), "서로 다른 실행 설정", overall.name(BIG))
    unrun = {BIG: {"judgement": "NOT RUN", "flags": []}}
    unrun = repeat_file(unrun, files_of(TWO), digest=ANOTHER)
    assert command(tmp_path, capsys, [*files_of(TWO), of(THREE), unrun], *NOT_YET)[0] == 0


@pytest.mark.parametrize("value", [None, "없음", "", "4", 4, "환경 없음"])
def test_a_repeat_without_the_sha256_of_its_settings_stops(value, made, tmp_path, capsys):
    def change(one):
        if value == "환경 없음":
            one["environment"] = None
        elif value == "없음":
            del one["environment"]["settings_sha256"]
        else:
            one["environment"]["settings_sha256"] = value

    files = [made.judged, changed(made.repeats["성공"], change)]
    found = command(tmp_path, capsys, files, *NOT_YET)
    refused(found, f"{overall.name(THREE)}: 되풀이의 실행 설정의 sha256이 없다")


@pytest.mark.parametrize("part", ["cells", "repeats"])
def test_an_environment_that_cannot_be_written_stops(part, made, tmp_path, capsys):
    """유리수의 꼴인 값은 유리수로 읽혀 출력에 쓸 수 없다. 예외로 끝나지 않는다."""
    half = {"numerator": 1, "denominator": 2, "value": 0.5}
    files = {"cells": made.judged, "repeats": made.repeats["성공"]}
    files[part] = changed(files[part], lambda one: one["environment"].update(gpu=half), part)
    files["repeats"] = bound(files["repeats"], files["cells"])
    path = [tmp_path / f"{name}.json" for name in files]
    for one, payload in zip(path, files.values(), strict=True):
        one.write_bytes(payload)
    done = subprocess.run(
        [
            sys.executable, "-m", "experiments.p1.spk1.judge.stages", "--results",
            *map(str, path), *NOT_YET,
        ],
        cwd=codehash.REPO_ROOT, capture_output=True, text=True,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )  # fmt: skip
    assert done.returncode == 1 and "Traceback" not in done.stderr and done.stdout
    refused((1, json.loads(done.stdout), ""), f"{overall.name(THREE)}: 실행의 환경(environment)에")


def test_a_repeat_has_the_settings_of_the_file_that_it_is_in(tmp_path, capsys):
    """두 파일의 설정은 서로 다른데 칸에 적힌 값은 같다. 파일에 그 값이 없어도 멈춘다."""
    second = json.loads(of(BIG))
    for top in (ANOTHER, None):
        payload = json.dumps({**second, "settings_sha256": top}, ensure_ascii=False).encode()
        found = command(tmp_path, capsys, [*files_of(TWO), of(THREE), payload], *NOT_YET)
        why = f"{overall.name(BIG)}: 되풀이의 실행 설정의 sha256 {REPEATED_WITH[1]}이 그 결과 파일의"
        stop = refused(found, f"{why} {top}과 다르다")
        assert overall.name(THREE) not in stop


def test_an_optional_cell_is_repeated_with_the_settings_of_its_stage(tmp_path, capsys):
    required, optional = ol1(1), ol1(10)
    results = {**first_stage(), **second_stage(), required: result(10, rho=F(1))}
    judged = [*files_of(results), file_of({optional: result(10, rho=F(1))})]
    first = repeat_file({required: result(10)}, judged)
    for digest, code in ((REPEATED_WITH[2], 0), (ANOTHER, 1)):
        files = [*judged, first, repeat_file({optional: result(10)}, judged, digest=digest)]
        found = command(tmp_path, capsys, files)
        assert found[0] == code
    refused(found, "단계 2의 되풀이 칸들", overall.name(required), overall.name(optional))


def test_the_settings_may_differ_between_stages_and_between_judgements(tmp_path, capsys):
    """단계마다 되풀이 설정이 따로 있다. 판정의 칸들의 설정은 견주지 않는다."""
    third, results = later(1), {**first_stage(s135=(8, 10, 8)), **second_stage()}
    repeats = {THREE: result(8), third: result(8)}
    more = {later(k, base): result(8) for base in BASES for k in STEPS} | {third: result(10)}
    more |= {later(k, base, method="ol1-first"): result(8) for base in BASES for k in (1, 3)}
    files = files_of({**results, **more}, repeats)
    assert len({json.loads(one)["settings_sha256"] for one in files}) == 3
    code, found, _ = command(tmp_path, capsys, files)
    assert code == 0 and found["whole"]["repeats"]["3"] == {"repeated": 1, "succeeded": 0}
    first, *others = files
    first = changed(
        first, lambda one: one["environment"].update(settings_sha256=ANOTHER), "cells", ONE
    )
    assert json.loads(others[0])["settings_sha256"] == JUDGED_WITH
    *judged, again, third_again = [first, *others]
    files = [*judged, bound(again, first), bound(third_again, *judged)]
    assert command(tmp_path, capsys, files)[0] == 0


# --- 다시 성공한 칸의 수와 남은 일 --------------------------------------------------------------------


def test_two_repeated_cells_and_one_that_succeeded_again(tmp_path, capsys):
    code, found, _ = command(tmp_path, capsys, files_of(TWO, AGAIN), *NOT_YET)
    nothing = {"repeated": 0, "succeeded": 0}
    assert code == 0 and found["whole"]["repeats"] == {
        "1": {"repeated": 2, "succeeded": 1}, "2": nothing, "3": nothing, "4": nothing,
    }  # fmt: skip


def test_the_file_of_the_repeat_and_the_whole_count_the_same_cells(tmp_path, capsys):
    """성공, INVALID, NOT RUN인 되풀이 칸 셋. 판정을 읽기 갈림으로 덮어쓴 칸의 되풀이도 두 곳이 같이 센다."""
    results = {**TWO, ONE: result(10)}
    split = {**result(10), "judgement": "판정 불가(읽기 갈림)", "order_table_judgement": "성공"}
    again = {ONE: result(1), THREE: result(10), BIG: {"judgement": "NOT RUN", "flags": []}}
    for judged in (results, {**results, THREE: split}):
        *first, last = files_of(judged, again)
        record = json.loads(last)["repeat_run"]
        names = ("planned_cells", "repeated_cells", "invalid_cells", "succeeded_again")
        assert [record.get(name) for name in names] == [3, 1, 1, 1]
        code, found, _ = command(tmp_path, capsys, [*first, last], *NOT_YET)
        assert code == 0 and found["whole"]["repeats"]["1"] == {"repeated": 1, "succeeded": 1}


def test_only_the_repeat_to_be_measured_again_keeps_the_work_open(tmp_path, capsys):
    """다른 칸에 확인된 성공이 있고 OL-1의 칸과 측정까지 끝났다. 남은 것은 순서 9인 되풀이뿐이다."""
    trained = {c: r for c, r in second_stage().items() if c.write_method != "untrained"}
    results, success = {**TWO, **trained}, "성공(장난감 세계, 일차 확인)"
    for order, text, action, finished in (
        (9, f"{success}, 진행 중", "다시 측정", False), (8, success, "끝남", True),
    ):  # fmt: skip
        files = files_of(results, {THREE: result(10), BIG: result(order)})
        code, found, _ = command(tmp_path, capsys, files)
        assert code == 0 and found["whole"]["text"] == text
        assert found["steps"][overall.name(BIG)]["action"] == action
        assert found["finished"] is finished


# --- 진단 실행의 표시 ------------------------------------------------------------------------------


@pytest.mark.parametrize("repeated", ["성공", "반증", "판정 불가(원능력 측정 없음)", None])
def test_the_diagnostic_run_is_shown_as_it_was_written(repeated, made, tmp_path, capsys):
    again = [] if repeated is None else [made.repeats[repeated]]
    _, found, _ = command(tmp_path, capsys, [made.judged, *again], *NOT_YET)
    assert found["diagnostic_run"] == {
        "records": [
            {"file_sha256": hashlib.sha256(one).hexdigest(), "text": DIAGNOSTIC} for one in again
        ],
        "note": EASY if repeated == "성공" else None,
    }
    assert (EASY in json.dumps(found, ensure_ascii=False)) is (repeated == "성공")


@pytest.mark.parametrize("shape", ["없음", None, {}, {"diagnostic_run": None}])
def test_a_repeat_without_the_record_of_the_diagnostic_run(shape, made, tmp_path, capsys):
    """진단 실행의 글만 없으면 전체 판정은 그대로다. 나머지 기록까지 통째로 없으면 멈춘다."""
    record = json.loads(made.repeats["성공"])
    if shape == "없음":
        del record["repeat_run"]
    elif shape is None:
        record["repeat_run"] = None
    elif shape == {}:
        del record["repeat_run"]["diagnostic_run"]
    else:
        record["repeat_run"] |= shape
    before = command(tmp_path, capsys, [made.judged, made.repeats["성공"]], *NOT_YET)[1]
    payload = json.dumps(record, ensure_ascii=False).encode()
    found = command(tmp_path, capsys, [made.judged, payload], *NOT_YET)
    if shape is None or shape == "없음":
        short = hashlib.sha256(payload).hexdigest()[:12]
        stop = refused(found)
        assert stop == f"되풀이의 결과 파일 {short}: 어느 판정에서 만들었는지의 기록(repeat_run)이 없다"
        return
    code, found, _ = found
    assert code == 0 and found["whole"] == before["whole"]
    assert [one["text"] for one in found["diagnostic_run"]["records"]] == ["기록 없음"]
    assert found["diagnostic_run"]["note"] == EASY


def test_every_file_of_a_repeat_has_its_record(tmp_path, capsys):
    files = [*files_of(TWO), of(THREE), of(BIG)]
    _, found, _ = command(tmp_path, capsys, files, *NOT_YET)
    listed = found["diagnostic_run"]["records"]
    assert [one["text"] for one in listed] == [DIAGNOSTIC] * 2
    assert [one["file_sha256"] for one in listed] == [one["sha256"] for one in found["files"][-2:]]

"""되풀이 설정의 shard 목록과 호출 수가 README.md 8절의 되풀이 행과 같은가.

기대하는 수는 그 행의 식에 손으로 넣어 적었다. 기반 하나에서 칸 c개일 때 쓰기는 칸마다 120k step, 생성은
4,800 + 4,800c, 일반 글 forward는 768c + 32다. 모델은 없다.
"""

from __future__ import annotations

import json

import pytest

from experiments.p1.spk1.common import shard
from experiments.p1.spk1.runner import __main__ as command
from experiments.p1.spk1.runner import plan
from tests.p1.test_judge_files import FACTS, Maker, save
from tests.p1.test_judge_settings import REPEATED, one_cell, record, registered, repeating
from tests.p1.test_runner_plan import README, measurement, show, triple
from tests.p1.test_world_common import table

__all__ = ["record", "registered"]  # 빌려 온 fixture


@pytest.fixture
def settings_of(record, tmp_path):
    """(기반, k)들 -> 되풀이 설정 파일."""

    def made(*cells):
        found = repeating(record, *(one_cell(base, k) for base, k in cells))
        return save(tmp_path / "settings-repeat.json", found)

    return made


# 기반 하나의 k들 -> (쓰기 step, 생성, 일반 글 forward)
ONE_BASE = {
    (1,): (120, 9600, 800),
    (3,): (360, 9600, 800),
    (10,): (1200, 9600, 800),
    (1, 3): (480, 14400, 1568),
    (1, 10): (1320, 14400, 1568),
    (3, 10): (1560, 14400, 1568),
    (1, 3, 10): (1680, 19200, 2336),
}


@pytest.mark.parametrize("base", ["s135", "s360"])
@pytest.mark.parametrize("steps", ONE_BASE)
def test_the_counts_of_one_base(steps, base, settings_of, capsys):
    found = show(capsys, "--settings", settings_of(*((base, k) for k in steps)))
    assert set(found) == {"repeat"}
    found, cells = found["repeat"], len(steps)
    assert triple(found) == ONE_BASE[steps]
    # 일반 글 하나, 세계 셋의 대조, 칸마다 세계 셋의 쓰기
    assert found["shard_count"] == len(found["shards"]) == 4 + 3 * cells
    # 저장하는 가지는 write shard마다 8개이고, 복원 검사는 그 가지마다 forward 2번이다.
    assert found["stored_branches"] == {base: 24 * cells}
    assert found["outside"] == {
        "function_check": 2 * (4 + 3 * cells), "restore_check": 48 * cells,
        "reconstruction": 120 * cells,
    }  # fmt: skip
    assert found["not_run"] == []


def test_two_bases_are_added_and_the_shards_are_listed(settings_of, capsys):
    path = settings_of(("s135", 3), ("s360", 1), ("s360", 10))
    found = show(capsys, "--settings", path)["repeat"]
    assert triple(found) == (360 + 1320, 9600 + 14400, 800 + 1568)
    assert found["stored_branches"] == {"s135": 24, "s360": 48}
    assert found["shards"] == [
        "spk1_s135_empty_general-text",
        "spk1_s135_toy1-main-2003_control",
        "spk1_s135_toy1-main-2004_control",
        "spk1_s135_toy1-main-2005_control",
        "spk1_s135_toy1-main-2003_write_k3",
        "spk1_s135_toy1-main-2004_write_k3",
        "spk1_s135_toy1-main-2005_write_k3",
        "spk1_s360_empty_general-text",
        "spk1_s360_toy1-main-2003_control",
        "spk1_s360_toy1-main-2004_control",
        "spk1_s360_toy1-main-2005_control",
        "spk1_s360_toy1-main-2003_write_k1",
        "spk1_s360_toy1-main-2003_write_k10",
        "spk1_s360_toy1-main-2004_write_k1",
        "spk1_s360_toy1-main-2004_write_k10",
        "spk1_s360_toy1-main-2005_write_k1",
        "spk1_s360_toy1-main-2005_write_k10",
    ]


def test_the_rows_of_the_readme_are_those_formulas():
    rows = {row[0]: row[2] for row in table(README[README.index("표에 넣지 않은 호출") :], "항목")}
    name = "되풀이(기반 하나에서 칸 c개): "
    assert rows[f"{name}쓰기"] == "칸마다 120k step"
    assert rows[f"{name}생성"] == "4,800 + 4,800c"
    assert rows[f"{name}일반 글 forward"] == "768c + 32"


def test_only_the_main_questions_are_asked():
    asked = [
        (place, condition)
        for place in plan.PER_CONTEXT
        for condition in ("base", "ctx", "write", "wrong")
        if plan.asks("repeat", place, condition)
    ]
    main = ("solo", "diff")
    assert asked == [(main, "base"), (main, "ctx"), (main, "write"), (main, "wrong")]


def test_a_part_of_the_repeat(settings_of, capsys):
    path = settings_of(("s135", 1), ("s135", 3), ("s360", 3))
    chosen = ["--bases", "s135", "--world-seeds", 2004, "--k", 3]
    found = show(capsys, "--settings", path, *chosen)["repeat"]
    assert found["shards"] == [
        "spk1_s135_empty_general-text", "spk1_s135_toy1-main-2004_control",
        "spk1_s135_toy1-main-2004_write_k3",
    ]  # fmt: skip
    assert triple(found) == (120, 3200, 32 + 256)


@pytest.mark.parametrize(
    "more, why",
    [
        (("--skip-optional", 1), "--skip-optional"),
        (("--world-seeds", 2006), "뒤 라운드"),
        (("--world-seeds", 2000), "is not a world of the repeat phase"),
    ],
)
def test_what_a_repeat_does_not_have_is_refused(more, why, settings_of, capsys):
    path = settings_of(("s135", 1))
    assert command.main(["plan", "--settings", str(path), *map(str, more)]) == 2
    out, error = capsys.readouterr()
    assert out == "" and why in error


def test_the_shards_that_are_left(settings_of, tmp_path, monkeypatch, capsys):
    """끝난 shard 둘을 뺀 나머지. 다른 설정으로 돈 shard가 있으면 내지 않는다."""
    monkeypatch.setattr(shard, "_facts", lambda: FACTS)
    path = settings_of(("s135", 3))
    maker, run = Maker(path), tmp_path / "run"
    maker.shard(run, "s135", REPEATED[0])
    maker.shard(run, "s135", REPEATED[1], k=3)
    argv = ["plan", "--settings", str(path), "--remaining-from", str(run)]
    capsys.readouterr()
    assert command.main(argv) == 0
    assert capsys.readouterr().out.split() == [
        "spk1_s135_empty_general-text",
        "spk1_s135_toy1-main-2004_control",
        "spk1_s135_toy1-main-2005_control",
        "spk1_s135_toy1-main-2003_write_k3",
        "spk1_s135_toy1-main-2005_write_k3",
    ]
    settings_of(("s135", 3), ("s360", 3))  # 같은 자리의 다른 설정
    assert command.main(argv) == 2
    assert "was run with other settings" in capsys.readouterr().err


def test_the_time_of_a_repeat_is_an_estimate_for_the_bases_with_a_cell(
    settings_of, tmp_path, capsys
):
    path = save(tmp_path / "measured.json", measurement())
    given = ["--settings", settings_of(("s360", 3)), "--measurement", path]
    found = show(capsys, *given)["repeat"]["time"]
    # 쓰기 0.5초, 생성 0.25초, 일반 글 0.125초
    assert found["어림"] == {"s360": 360 * 0.5 + 9600 * 0.25 + 800 * 0.125}
    assert json.loads(path.read_bytes())["counts_as_evidence"] is True

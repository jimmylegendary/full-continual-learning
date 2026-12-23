"""임계 상수는 criteria.md 2절의 표와 같고 바꾸는 자리가 없다."""

from __future__ import annotations

import ast
import re
from fractions import Fraction as F
from pathlib import Path

import pytest

from experiments.p1.spk1.common.codehash import REPO_ROOT
from experiments.p1.spk1.judge import __main__ as command
from experiments.p1.spk1.judge import limits

CRITERIA = REPO_ROOT / "experiments/p1/spk1/criteria.md"
JUDGE = REPO_ROOT / "experiments/p1/spk1/judge"


def section(title: str) -> str:
    text = CRITERIA.read_text(encoding="utf-8")
    start = text.index(f"\n## {title}") + 1
    return text[start : text.index("\n## ", start)]


def registered() -> dict[str, str]:
    """2절의 표: 이름 -> 값의 칸."""
    lines = [line for line in section("2. 임계값").splitlines() if line.startswith("|")]
    return {cells[1].strip(): cells[2].strip() for cells in (l.split("|") for l in lines[2:])}


# 표의 이름 -> (값의 칸에서 수를 읽는 꼴, 그 수와 같아야 하는 상수)
CONSTANTS = {
    "성공 ρ": (r"ρ_판정 ≥ ([\d.]+)", [limits.SUCCESS_RHO]),
    "반증 ρ": (r"ρ_판정 < ([\d.]+)", [limits.REFUTE_RHO]),
    "일반 글 perplexity": (r"ΔPPL ≤ \+(\d+)%", [F(str(limits.MAX_PPL_RATIO)) * 100 - 100]),
    "분모의 유효 하한": (r"D의 95% 구간 하한 ≥ ([\d.]+)", [limits.MIN_D_LOWER]),
    "이름 없는 바닥": (r"([\d.]+)", [limits.NAMELESS_FLOOR]),
    "이름 없는 바닥 위의 천장의 하한": (
        r"D_이름의 95% 구간 하한 ≥ ([\d.]+)", [limits.MIN_D_NAME_LOWER],
    ),
    "바닥의 상한": (r"acc_base ≤ ([\d.]+)\(찍을 확률 1/8 \+ 0\.10\)", [limits.MAX_BASE]),
    "틀린 조각 대조의 상한": (
        r"acc_틀림 ≤ ([\d.]+)\(찍을 확률 1/8 \+ 0\.10\)", [limits.MAX_WRONG],
    ),
    "이름과 관계의 구별": (r"R_관계의 95% 구간 하한 > ([\d.]+)", [limits.RELATION_LOWER]),
    "문맥 조건의 형식 실패": (r"([\d.]+) 이하", [limits.MAX_CTX_FORMAT_FAIL]),
    "발산한 가지의 상한": (
        r".*가지 (\d+)개 가운데 (\d+)개\(5%\) 이하", [limits.BRANCHES, limits.MAX_LOST_BRANCHES],
    ),
    "표본": (
        r".*계획 (\d+)쌍의 80%\((\d+)쌍\) 이상, 세계마다 (\d+)쌍 이상",
        [limits.PAIRS, limits.MIN_PAIRS, limits.MIN_PAIRS_PER_WORLD],
    ),
}  # fmt: skip
WRITTEN = {
    "성공 ρ": ["0.5"], "반증 ρ": ["0.25"], "일반 글 perplexity": ["1"],
    "분모의 유효 하한": ["0.20"], "이름 없는 바닥": ["0.20"],
    "이름 없는 바닥 위의 천장의 하한": ["0.15"], "바닥의 상한": ["0.225"],
    "틀린 조각 대조의 상한": ["0.225"], "이름과 관계의 구별": ["0.5"],
    "문맥 조건의 형식 실패": ["0.20"], "발산한 가지의 상한": ["120", "6"],
    "표본": ["60", "48", "14"],
}  # fmt: skip


def test_the_table_has_no_other_threshold():
    assert set(registered()) == set(CONSTANTS) == set(WRITTEN)


@pytest.mark.parametrize("name", CONSTANTS)
def test_a_constant_is_the_number_in_the_registered_table(name):
    pattern, constants = CONSTANTS[name]
    found = re.fullmatch(pattern, registered()[name])
    assert found is not None, registered()[name]
    assert list(found.groups()) == WRITTEN[name]
    assert [F(text) for text in found.groups()] == constants


def test_the_thresholds_of_counts_are_exact_fractions():
    names = (
        "SUCCESS_RHO", "REFUTE_RHO", "MIN_D_LOWER", "NAMELESS_FLOOR", "MIN_D_NAME_LOWER",
        "MAX_BASE", "MAX_WRONG", "RELATION_LOWER", "MAX_CTX_FORMAT_FAIL",
    )  # fmt: skip
    assert all(type(getattr(limits, name)) is F for name in names)
    assert type(limits.MAX_PPL_RATIO) is float and limits.MAX_PPL_RATIO == 1.01


def test_the_numbers_of_section_1():
    text = section("1. 무엇에 견주나")
    assert "integers(0, n_w, size=(10000, n_w))" in text and limits.RESAMPLES == 10000
    assert "PCG64(world_seed + 50000)" in text and limits.BOOTSTRAP_SEED_OFFSET == 50000
    assert "⌈0.025 × m⌉번째" in text and limits.LOWER_SHARE == F(25, 1000)
    assert "⌈0.975 × m⌉번째" in text and limits.UPPER_SHARE == F(975, 1000)
    assert "뺀 비율이 1%" in text and limits.MAX_EXCLUDED_SHARE == F(1, 100)
    assert "32 × 255 = 8,160개" in text and limits.COUNTED_TOKENS == 8160
    assert "1e-9" in text and limits.PPL_BOUNDARY == 1e-9


# --- 바꾸는 자리가 없다 -------------------------------------------------------------------


def flags_of(name: str) -> set[str]:
    """부속 명령의 모든 flag. argparse가 실제로 받는 것을 읽는다."""
    import argparse

    found = {}
    original = argparse.ArgumentParser.parse_args

    def capture(parser, argv=None, namespace=None):
        for action in parser._subparsers._group_actions:
            found.update(action.choices)
        raise SystemExit(0)

    argparse.ArgumentParser.parse_args = capture
    try:
        with pytest.raises(SystemExit):
            command.main([name])
    finally:
        argparse.ArgumentParser.parse_args = original
    return {flag for action in found[name]._actions for flag in action.option_strings}


def test_the_command_line_has_no_threshold():
    common = {"-h", "--help", "--worlds-dir", "--out"}
    assert flags_of("score") == common
    assert flags_of("eta") == common | {"--settings", "--general-text"}
    judge = {"--settings", "--general-text", "--calibration", "--weights"}
    assert flags_of("judge") == common | judge


@pytest.mark.parametrize("flag", ["--success-rho", "--set", "--max-ppl", "--threshold"])
def test_an_unknown_or_shortened_flag_is_an_error(flag, capsys):
    argv = ["judge", "--settings", "s", "--worlds-dir", "w", "--general-text", "g", "--out", "o"]
    with pytest.raises(SystemExit) as stopped:
        command.main([*argv, flag, "0.1", "run"])
    assert stopped.value.code == 2


def test_the_judge_reads_no_environment_variable():
    for path in sorted(JUDGE.glob("*.py")):
        names = {
            node.attr if isinstance(node, ast.Attribute) else node.id
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, (ast.Attribute, ast.Name))
        }
        assert not names & {"environ", "getenv", "environb"}, path.name


def test_the_thresholds_are_written_in_one_place():
    """다른 모듈은 임계의 수를 글자로 적지 않는다."""
    numbers = {0.5, 0.25, 0.225, 0.15, 0.2, 1.01, 48, 14}
    for path in sorted(JUDGE.glob("*.py")):
        if path.name == "limits.py":
            continue
        for node in ast.walk(ast.parse(Path(path).read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and type(node.value) in (int, float):
                assert node.value not in numbers, f"{path.name}:{node.lineno}"

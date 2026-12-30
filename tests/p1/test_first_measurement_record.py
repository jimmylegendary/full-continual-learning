"""첫 실측의 공개 기록과, 그 값을 옮긴 문서.

기록의 표를 매번 다시 내어 견주고, 문서의 표와 셈이 그 기록에서 나오는가를 본다. 새로 재지 않는다.
"""

from __future__ import annotations

import hashlib
import json
import re

import pytest

from experiments.p1.n2 import __main__ as command
from experiments.p1.spk1.common.codehash import REPO_ROOT

RECORD = REPO_ROOT / "research/p1/2026-12-29-first-measurement"
DOCUMENT = (REPO_ROOT / "experiments/p1/n2_first_measurement.md").read_text(encoding="utf-8")
README = (REPO_ROOT / "experiments/p1/spk1/README.md").read_text(encoding="utf-8")
PLAN = (REPO_ROOT / "docs/21-p1-melete-mvp.md").read_text(encoding="utf-8")
BUDGET = README.split("\n## 8. ")[1].split("\n## 9. ")[0]
UNFILLED = "실측 뒤 채운다"
# 호출의 수(기반 둘의 합): 쓰기 step, 생성, 일반 글 forward
JUDGED, NARROW, WIDE = (7392, 112800, 9280), (1960, 9200, 5376), (2520, 11600, 6912)
STAGES = {
    # 줄 -> (센 호출, 시간의 상한, 금액의 상한). 단계 2 ~ 4는 OL-1의 쓰기를 뺐다
    "단계 1(보정 포함)": ((9912, 124400, 16192), "4.37 h", "2.53"),
    "단계 2": ((23520, 196800, 52224), "7.04 h", "4.08"),
    "단계 3": ((5880, 58800, 14592), "2.09 h", "1.21"),
    "단계 4": ((5880, 58800, 14592), "2.09 h", "1.21"),
    "되풀이(단계마다)": ((3360, 38400, 4672), "1.35 h", "0.78"),
}


def read(name: str) -> str:
    return (RECORD / name).read_text(encoding="utf-8")


def table_lines(text: str) -> list[str]:
    return [line for line in text.split("\n") if line.startswith("|")]


def seconds(item: str) -> float:
    """두 기반의 호출 하나의 시간의 합."""
    rows = [row for row in json.loads(read("n2.json"))["rows"] if row["item"] == item]
    assert [row["base"] for row in rows] == ["s135", "s360"]
    assert {(row["dtype"], row["batch"], row["device"]) for row in rows} == {("fp32", 1, "cuda")}
    return sum(row["seconds"] for row in rows)


def hours(calls) -> list[float]:
    """호출의 종류마다, 프로세스 하나로 이어 돌 때의 시간. 기반마다의 수는 합의 절반이다."""
    items = ("write_step", "generation", "general_text")
    return [n / 2 * seconds(item) / 3600 for n, item in zip(calls, items, strict=True)]


# --- 공개 기록 ------------------------------------------------------------------------------


def test_the_tables_of_the_record_are_made_again(tmp_path):
    """앞 형식의 결과 파일이다(기계의 크기가 없다)."""
    assert "machine" not in json.loads(read("n2.json"))
    out = tmp_path / "tables.md"
    argv = ["tables", "--result", str(RECORD / "n2.json"), "--session",
            str(RECORD / "session.json"), "--out", str(out)]  # fmt: skip
    assert command.main(argv) == 0
    assert out.read_bytes() == (RECORD / "tables.md").read_bytes()


def test_the_record_names_its_files_and_hashes():
    assert {path.name for path in RECORD.iterdir()} == {
        "README.md", "n2.json", "session.json", "tables.md",
    }  # fmt: skip
    text = read("README.md")
    for name in ("n2.json", "session.json", "tables.md"):
        assert hashlib.sha256((RECORD / name).read_bytes()).hexdigest() in text
    assert "n2-24g-01" in text and "python -m experiments.p1.n2 tables --result" in text


@pytest.mark.parametrize("name", ["n2.json", "session.json", "tables.md", "README.md"])
def test_the_record_has_no_address_or_identifier(name):
    text = read(name)
    assert not re.findall(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])", text)
    assert not re.findall(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", text)


def test_both_texts_say_how_the_values_are_read():
    seventh = DOCUMENT.split("\n## 7. ")[1].split("\n## 8. ")[0]
    for text in (read("README.md"), seventh):
        for phrase in (
            "보이는 값은 48 core와 251 GiB였고 cgroup의 한도는 11 core와 56 GiB였다",
            "한도의 두 수는 결과 파일에 없고 따로 읽은 값이다",
            "135M의 p = 12 값은 CPU 한도에 걸린 값이다",
            "M3, M4, M6의 값은 그대로 쓴다",
            "방법을 바꿔 다시 재지 않았다",
        ):
            assert text.count(phrase) == 1
    assert "작은 쪽으로 정하고 그보다 큰 p를 재지 않는다" in seventh


# --- 실측 문서 ------------------------------------------------------------------------------


def test_the_document_has_the_rows_of_the_record():
    measured = DOCUMENT[DOCUMENT.index("\n## 3. ") : DOCUMENT.index("\n## 9. ")]
    made = read("tables.md")
    made = made[made.index("\n## 3. ") : made.index("\n## 9. ")]
    assert len(table_lines(made)) == 61  # 표 8개의 머리와 줄 16, 값의 행 45
    assert table_lines(measured) == table_lines(made)


def test_every_measured_cell_is_filled_and_m7_is_postponed():
    second, ninth = DOCUMENT.index("\n## 2. "), DOCUMENT.index("\n## 9. ")
    assert UNFILLED not in DOCUMENT[second:ninth]
    postponed = [line for line in table_lines(DOCUMENT[ninth:]) if line.endswith("| 미룸 |")]
    assert len(postponed) == 2
    (gpu,) = [line for line in table_lines(DOCUMENT) if line.startswith("| 24GB 급 | NVIDIA")]
    assert gpu.split(" | ")[1:4] == ["NVIDIA GeForce RTX 4090", "23.5", "M1 ~ M6"]
    (environment,) = json.loads(read("n2.json"))["environment"]["gpus"]
    assert environment["name"] == "NVIDIA GeForce RTX 4090"
    assert f"{environment['memory_bytes'] / 2**30:.1f}" == "23.5"


# --- 예상 계산량 ----------------------------------------------------------------------------


def test_the_times_and_costs_follow_from_the_record():
    judged, calibration = hours(JUDGED), hours(NARROW)
    shown = [f"{a:.2f} h / {b:.2f} h" for a, b in zip(judged, calibration, strict=True)]
    assert shown == ["0.24 h / 0.06 h", "16.04 h / 1.31 h", "0.11 h / 0.06 h"]
    cost = [f"{a * 0.58:.2f} / {b * 0.58:.2f}" for a, b in zip(judged, calibration, strict=True)]
    assert cost == ["0.14 / 0.04", "9.30 / 0.76", "0.06 / 0.04"]
    assert BUDGET.count(f"| 시간 | {' | '.join(shown)} |") == 1
    assert BUDGET.count(f"| 금액(USD) | {' | '.join(cost)} |") == 1
    assert UNFILLED not in BUDGET


@pytest.mark.parametrize("name", STAGES)
def test_the_limits_follow_from_the_calls_and_the_record(name):
    calls, time, cost = STAGES[name]
    limit = sum(hours(calls)) / 6.25 * 1.5
    assert (f"{limit:.2f} h", f"{limit * 0.58:.2f}") == (time, cost)
    assert BUDGET.count(f"| {name} | {time} | {cost} |") == 1
    assert ", ".join(f"{n:,}" for n in calls) in BUDGET


def test_the_calls_of_the_first_stage_are_the_judgement_and_the_wide_calibration():
    assert STAGES["단계 1(보정 포함)"][0] == tuple(a + b for a, b in zip(JUDGED, WIDE, strict=True))


def test_the_divisor_and_the_price_are_those_of_the_sources():
    ratios = [
        line.split(" | ")[3]
        for line in table_lines(read("tables.md"))
        if re.match(r"\| (135M|360M) \| 8 \| ", line)
    ]
    assert ratios == ["6.25", "6.603"]
    plan = (REPO_ROOT / "docs/15-compute-plan.md").read_text(encoding="utf-8")
    prices = plan.split("\n### 4.3 ")[1].split("\n### 4.4 ")[0]  # 같은 이름의 행이 뒤에도 있다
    (row,) = [line for line in table_lines(prices) if line.startswith("| RTX 4090 | ")]
    assert row.split(" | ")[2] == "0.58"
    assert BUDGET.count("시간당 USD 0.58이다") == 1


# --- 계획 문서 ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "line",
    [
        "| t_l | 34.37 / 36.06 ms | M3(batch 1) |",
        "| t_tok | 0.002043 / 0.01039 ms | M3(batch 1) |",
        "| t_w | 73.56 / 78.35 ms | M4(쓰기 step 1번 − 같은 길이의 forward) |",
        "| OL-1 처리량, 2차 미분 | 325.1 / 304.8 token/s | M6(조각 3개 에피소드, eager) |",
        "| OL-1 처리량, 1차 근사 | 756.3 / 715.6 token/s | M6(조각 3개 에피소드, sdpa) |",
    ],
)
def test_the_plan_has_the_measured_parameters(line):
    assert PLAN.count(line) == 1
    made = read("tables.md")
    for number in re.findall(r"\d+\.\d+", line.split(" | ")[1]):
        assert f" {number} |" in made


def test_the_plan_has_the_measured_memory():
    assert PLAN.count("135M 10.20 / 10.70 GiB, 360M 16.80 / 17.59 GiB이고 둘 다 들어간다") == 1
    assert PLAN.count("peak 예약이 135M 10.70 GiB, 360M 17.59 GiB이고") == 1
    (chosen,) = [line for line in table_lines(PLAN) if line.startswith("| 동시 process p | 12 / 8 |")]
    assert "CPU 한도에 걸린 값" in chosen
    assert json.loads(read("n2.json"))["m5_choice"] == {"s135": 12, "s360": 8}


def test_the_general_text_is_not_announced_as_future_work():
    (item,) = [line for line in PLAN.split("\n") if line.startswith("- 일반 글(보존 KL과 probe)")]
    assert "구현 때" not in item and "`RULES.md`" in item

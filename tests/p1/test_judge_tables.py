"""결과 표: README.md 9절의 머리와 글자까지 같은가, 표기, 되풀이 세계의 표 D.

문서의 [고친 곳]의 시험도 여기 있다(표의 칸 수, 규칙의 문구).
"""

from __future__ import annotations

import ast
import json
import math
import re

import pytest

from experiments.p1.spk1.common import codehash
from experiments.p1.spk1.judge import readings, rules, tables
from experiments.p1.spk1.judge.cell import Cell, observe
from experiments.p1.spk1.judge.runs import CellOutcome, Runs
from experiments.p1.spk1.judge.settings import Settings
from tests.p1.test_judge_common import Sheet
from tests.p1.test_judge_score import token_ids

SPK1 = codehash.REPO_ROOT / "experiments/p1/spk1"
README = (SPK1 / "README.md").read_text(encoding="utf-8")
CRITERIA = (SPK1 / "criteria.md").read_text(encoding="utf-8")
SPEC = (SPK1 / "toy_world_spec.md").read_text(encoding="utf-8")
GOOD = (4, 32, 24, 4)
REPEATS = {2003: 3, 2004: 4, 2005: 5}


def cells_of(line: str) -> list[str]:
    """표의 한 줄 -> 칸. 코드 안의 세로줄과 `\\|`는 나누지 않는다."""
    line = re.sub(r"`[^`]*`", lambda m: m.group().replace("|", "\0"), line.strip())
    return [
        cell.strip().replace("\0", "|") for cell in re.split(r"(?<!\\)\|", line.strip("|"))
    ]


def blocks(text: str) -> list[list[str]]:
    """문서의 표마다의 줄."""
    found, current = [], []
    for line in [*text.splitlines(), ""]:
        if line.startswith("|"):
            current.append(line)
        elif current:
            found.append(current)
            current = []
    return found


def registered(name: str) -> tuple[str, list[str]]:
    """README.md 9절의 (표 제목, 머리)."""
    section = README.split("\n## 9. ")[1].split("\n## 10. ")[0]
    (title,) = re.findall(rf"^\*\*(표 {name}\. .*)\*\*$", section, re.M)
    header = next(line for line in section.split(title)[1].splitlines() if line.startswith("|"))
    return title, cells_of(header)


def settings_record(batch: int = 1, rehearsal: bool = False) -> Settings:
    record = {
        "rehearsal": rehearsal, "bases": {"s135": {}, "s360": {}},
        "documents": {"criteria.md": "1"}, "code_sha256": "2", "calibration_sha256": "3",
        "generation": {
            "auxiliary_batch": batch,
            "auxiliary_equivalence": "직렬" if batch == 1 else "직렬과의 동등성 미확인",
        },
    }  # fmt: skip
    return Settings(record, "4")


def outcome(sheet: Sheet, run: str = "run-1") -> CellOutcome:
    observed = observe(sheet.build())
    cell = Cell(sheet.base, sheet.k)
    return CellOutcome(
        cell, "0.1", rules.judge_cell(observed), readings.readings(observed), [run]
    )


def rows(outcomes, batch=1, rehearsal=False, **options) -> tuple[dict, dict]:
    """(result.json의 내용, 표 이름 -> 머리로 찾는 행들)."""
    record = tables.result(settings_record(batch, rehearsal), outcomes, Runs({}, {}, {}), **options)
    assert json.loads(json.dumps(record, allow_nan=False)) == record
    found = tables.table_rows(record)
    return record, {
        name: [dict(zip(tables.HEADERS[name], row, strict=True)) for row in found[name]]
        for name in found
    }


# --- 머리 -------------------------------------------------------------------------------


@pytest.mark.parametrize("name", "ABCDE")
def test_the_titles_and_columns_are_those_of_the_procedure(name):
    title, header = registered(name)
    assert tables.TITLES[name] == title
    assert list(tables.HEADERS[name]) == header


def test_the_written_file_has_the_same_headers():
    record, _ = rows([outcome(Sheet(GOOD))])
    text = tables.markdown(record)
    assert text.split("\n")[0] == "# SPK-1 첫 부분의 결과 표"
    assert (record["calibration_sha256"], record["compared_calibration_sha256"]) == (
        "3", "보정 대조 없음",
    )  # fmt: skip
    for name in "ABCDE":
        title, header = registered(name)
        part = text.split(f"**{title}**")[1]
        line = next(line for line in part.splitlines() if line.startswith("|"))
        assert cells_of(line) == header
    for block in blocks(text):
        assert len({len(cells_of(line)) for line in block}) == 1


def test_the_reading_guide_is_that_of_the_procedure():
    guide = [cells_of(line) for line in blocks(README.split("### 6.2")[1].split("### 6.3")[0])[-1]]
    assert [guide[0], *guide[2:]] == [list(row) for row in tables.READING_GUIDE]


@pytest.mark.parametrize("k, cms", [(1, "CMS 2"), (3, "CMS 1(반복 적용)"), (10, "CMS 1(반복 적용)")])
def test_the_level_of_the_reproduction(k, cms):
    _, found = rows([outcome(Sheet(GOOD, k=k))])
    assert found["A"][0]["재현 수준"] == f"NMM 0, 자기 수정 0, Sleep 0, {cms}"


# --- 표기 -------------------------------------------------------------------------------


def test_the_auxiliary_values_are_in_the_table_of_diagnoses():
    sheet = Sheet(GOOD, aux=True)
    record, found = rows([outcome(sheet)])
    row = found["C"][0]
    assert row["같은 표면 acc(ρ)"] == "1.000 (정의되지 않음)"
    # base의 답은 본문이 같은 질문에 다시 쓰므로 조각 직후에도 값이 있다.
    assert row["2-hop acc: base / ctx / 틀림 / 쓰기"] == (
        "누적 1.000 / 1.000 / 1.000 / 1.000; 조각 직후 1.000 / 1.000 / 1.000 / 1.000"
    )
    assert row["조각 직후 2-hop 보조 비율"] == "1.000(겹친 질문을 빼면 1.000)"
    assert row["정정: 새 값 / 옛 값 / 보존"] == "1.000 / 0.000 / 1.000"
    assert row["형식 실패율: base / ctx / 틀림 / 쓰기"] == "0.000 / 0.000 / 0.000 / 0.000"
    assert row["발산한 누적 가지"] == "0" and row["run id"] == "run-1"
    assert found["A"][0]["보조 생성의 비유한 수(생성 / 가지)"] == "0 / 0"
    assert record["cells"][0]["readings"]["hop2_solo"]["accuracy"]["write"]["numerator"] == 1


def test_measurements_that_were_left_out_are_not_run():
    _, found = rows([outcome(Sheet(GOOD))])
    row = found["C"][0]
    assert row["같은 표면 acc(ρ)"] == row["조각 직후 2-hop 보조 비율"] == "NOT RUN"
    assert row["정정: 새 값 / 옛 값 / 보존"] == "NOT RUN / NOT RUN / NOT RUN"
    assert row["누적 다른 표면 acc(ρ_판정)"] == row["조각 손실 전 → 후"] == "NOT RUN"
    assert found["A"][0]["보조 생성의 비유한 수(생성 / 가지)"] == "NOT RUN"
    # 재지 않은 보조 값은 판정에 닿지 않는다.
    assert found["A"][0]["예비 판정과 표시"] == "예비 성공"


def test_a_reading_without_a_question_that_all_answered_is_undefined():
    """누적 정정의 반은 `ctx`만, 나머지 반은 `write`만 답했다."""
    sheet = Sheet(GOOD, aux=True)
    for world in sheet.worlds.values():
        for kind in ("revise", "keep"):
            asked = world.asked["v6", kind]
            for n, question in enumerate(asked):
                sheet.missing.add((question, "v6", "ctx" if n < len(asked) // 2 else "write"))
    record, found = rows([outcome(sheet)])
    column = "정정: 새 값 / 옛 값 / 보존"
    assert found["C"][0][column] == "정의되지 않음 / 정의되지 않음 / 정의되지 않음"
    corrections = record["cells"][0]["readings"]["corrections"]
    assert corrections["revise"]["answered"] == {"base": 240, "ctx": 120, "write": 120, "wrong": 0}
    # `write`의 답이 하나도 없으면 재지 않은 것이다.
    for world in sheet.worlds.values():
        for kind in ("revise", "keep"):
            sheet.missing |= {(question, "v6", "write") for question in world.asked["v6", kind]}
    _, found = rows([outcome(sheet)])
    assert found["C"][0][column] == "NOT RUN / NOT RUN / NOT RUN"


def test_a_first_token_without_a_vocabulary_to_rank_is_undefined():
    """본 판정 질문의 어휘 둘에 모두 첫 token이 같은 값이 있다. 답은 네 조건에 다 있다."""
    data = Sheet(GOOD).build()
    found = {}
    for name, same in (
        ("both", {"red": "blue", "baker": "barber"}), ("one", {"red": "blue"}), ("ids", None),
    ):  # fmt: skip
        data.value_token_ids = None if same is None else token_ids(**same)
        observed = observe(data)
        one = CellOutcome(
            Cell("s135", 1), "0.1", rules.judge_cell(observed), readings.readings(observed), ["r"]
        )
        found[name] = rows([one])[1]["C"][0]["첫 token 후보 순위"]
    assert found == {
        "both": "정의되지 않음 / 정의되지 않음 / 정의되지 않음 / 정의되지 않음",
        "one": "0.000 / 0.000 / 0.000 / 0.000",
        "ids": "NOT RUN",  # 값의 첫 token id를 모른다
    }


def test_a_column_with_rho_says_only_that_it_is_undefined():
    """같은 표면과 누적의 다른 표면의 반은 `ctx`만, 나머지 반은 `write`만 답했다."""
    sheet = Sheet(GOOD, aux=True)
    for world in sheet.worlds.values():
        for reading, kind in (("solo", "same"), ("v5", "diff")):
            asked = world.asked[reading, kind]
            for n, question in enumerate(asked):
                condition = "ctx" if n < len(asked) // 2 else "write"
                sheet.missing.add((question, reading, condition))
    row = rows([outcome(sheet)])[1]["C"][0]
    assert row["같은 표면 acc(ρ)"] == row["누적 다른 표면 acc(ρ_판정)"] == "정의되지 않음"


def test_only_values_of_batched_auxiliary_generations_carry_the_mark():
    mark = "[직렬과의 동등성 미확인]"
    sheet = Sheet(GOOD, aux=True)
    _, serial = rows([outcome(sheet)])
    record, batched = rows([outcome(sheet)], batch=8)
    marked = {column for column, text in batched["C"][0].items() if mark in text}
    assert marked == {
        "같은 표면 acc(ρ)", "2-hop acc: base / ctx / 틀림 / 쓰기", "조각 직후 2-hop 보조 비율",
        "정정: 새 값 / 옛 값 / 보존", "누적 다른 표면 acc(ρ_판정)",
    }  # fmt: skip
    for name in "ABDE":
        assert batched[name] == serial[name] and mark not in str(batched[name])
    assert mark not in str(serial)
    assert "8개씩" in tables.markdown(record)
    # 재지 않은 칸에는 붙지 않는다.
    _, unrun = rows([outcome(Sheet(GOOD))], batch=8)
    assert mark not in str(unrun)


def test_the_second_wrong_accuracy_is_shown_only_with_a_diverged_branch():
    sheet = Sheet(GOOD)
    _, found = rows([outcome(sheet)])
    assert found["A"][0]["acc_틀림(발산한 가지를 뺀 값)"] == ""
    sheet.diverged = {sheet.pieces(pair)[0] for pair in sheet.pairs[:7]}
    record, found = rows([outcome(sheet)])
    row = found["A"][0]
    wrong = record["cells"][0]["accuracy_wrong_without_diverged"]
    assert wrong["questions"] == 2400 - 7 * 20
    assert row["acc_틀림(발산한 가지를 뺀 값)"] == f"{wrong['ratio']['value']:.3f}"
    assert row["발산한 가지"] == "7" and row["예비 판정과 표시"] == "예비 중간; 발산"


def test_infinite_and_undefined_values_have_a_text():
    sheet = Sheet((4, 8, 8, 4))
    sheet.ratios[sheet.planned[0]] = math.inf
    record, found = rows([outcome(sheet)])
    row = found["A"][0]
    assert row["ΔPPL 평균(최대)"] == "+∞ (+∞)"
    assert row["ρ"] == "정의되지 않음" and row["ρ_판정 [95% 구간]"] == "정의되지 않음 [정의되지 않음]"
    assert row["예비 판정과 표시"].startswith("판정 불가(분모 없음)")
    assert record["cells"][0]["ppl"]["mean_ratio"] == "+∞"


def test_an_unmeasured_general_text_is_not_run_in_the_table():
    sheet = Sheet(GOOD)
    sheet.ratios[sheet.planned[3]] = None
    _, found = rows([outcome(sheet)])
    row = found["A"][0]
    assert (row["ΔPPL 평균(최대)"], row["걸린 순서"]) == ("NOT RUN", "9")
    assert row["예비 판정과 표시"] == "판정 불가(원능력 측정 없음)"
    assert row["ρ_판정 [95% 구간]"] == "0.667 [0.667, 0.667]"


def test_a_judgement_by_rho_that_differs_is_written_next_to_it():
    _, found = rows([outcome(Sheet((4, 16, 11, 4)))])  # ρ 7/12, ρ_이름 3/8
    assert found["A"][0]["예비 판정과 표시"] == "예비 중간; ρ로 낸 판정은 예비 성공"
    _, found = rows([outcome(Sheet(GOOD))])
    assert "ρ로 낸 판정" not in found["A"][0]["예비 판정과 표시"]


def test_every_judged_row_has_its_flags_and_the_rehearsal_mark():
    sheet = Sheet(GOOD)
    sheet.ratios = dict.fromkeys(sheet.planned, 1.02)
    _, found = rows([outcome(sheet)], rehearsal=True)
    assert found["A"][0]["예비 판정과 표시"] == "예비 중간; 원능력 조건 미충족; 리허설(근거 아님)"
    assert found["E"][0]["결과"].endswith("; 리허설(근거 아님)")
    assert found["E"][-1]["결과"] == "NOT RUN"


def test_a_split_reading_shows_both_readings():
    one = outcome(Sheet(GOOD))
    first = rules.Reading("상한을 넣어 읽기", "성공")
    second = rules.Reading("상한을 빼고 읽기", "중간")
    one.result = rules.split_reading(one.result, first, second)
    record, found = rows([one])
    text = found["A"][0]["예비 판정과 표시"]
    assert text.startswith("판정 불가(읽기 갈림); ") and first.text in text and second.text in text
    assert record["cells"][0]["split_readings"] == [vars(first), vars(second)]
    assert record["cells"][0]["readings"]["same_surface"] is not None


@pytest.mark.parametrize(
    "other, shown",
    [
        ("중간", "예비 중간"),
        ("반증", "예비 반증"),
        ("판정 불가(정밀도)", "판정 불가(정밀도)"),
        ("INVALID", "INVALID"),
    ],
)
def test_the_two_readings_of_a_first_part_cell_are_preliminary(other, shown):
    """읽기 갈림의 두 대안 판정에도 「예비」가 붙는다(criteria.md 5.1절). 판정 불가와 INVALID는 그대로다.

    되풀이의 표 D에는 붙지 않고, result.json의 split_readings는 원래 판정 그대로다.
    """
    one = outcome(Sheet(GOOD))
    first = rules.Reading("상한을 넣어 읽기", "성공")
    second = rules.Reading("상한을 빼고 읽기", other)
    one.result = rules.split_reading(one.result, first, second)
    record, found = rows([one], repeats=[one])
    text = found["A"][0]["예비 판정과 표시"]
    assert "「상한을 넣어 읽기」로 읽으면 예비 성공; " in text
    assert text.endswith(f"「상한을 빼고 읽기」로 읽으면 {shown}")
    repeated = found["D"][0]["되풀이의 판정과 표시"]
    assert "「상한을 넣어 읽기」로 읽으면 성공; " in repeated
    assert repeated.endswith(f"「상한을 빼고 읽기」로 읽으면 {other}") and "예비" not in repeated
    for key in ("cells", "repeats"):
        assert record[key][0]["split_readings"] == [vars(first), vars(second)]


# --- 표 D와 표 E ---------------------------------------------------------------------------


def test_the_repeated_worlds_have_their_own_table():
    first = outcome(Sheet(GOOD, k=3), "run-main")
    again = outcome(Sheet((4, 32, 8, 4), k=3, seeds=REPEATS), "run-repeat")
    alone, found = rows([first])
    assert found["D"] == [dict.fromkeys(tables.HEADERS["D"], "NOT RUN")]
    record, found = rows([first], repeats=[again])
    (row,) = found["D"]
    assert (row["되풀이의 판정과 표시"], row["걸린 순서"], row["run id"]) == ("반증", "8", "run-repeat")
    assert (row["유효 조각 쌍"], row["acc_쓰기"], row["ρ_판정 [95% 구간]"]) == (
        "60", "0.200", "0.000 [0.000, 0.000]",
    )  # fmt: skip
    assert list(record["repeats"][0]["by_world"]) == [f"toy1-main-{seed}" for seed in REPEATS]
    # 판정 세계의 칸과 묶음은 되풀이가 있어도 같다.
    for key in ("cells", "groups", "whole"):
        assert record[key] == alone[key]
    assert "run-repeat" not in str([found[name] for name in "ABCE"])


@pytest.mark.parametrize("counts", [GOOD, (4, 32, 8, 4)])
def test_the_whole_is_never_judged(counts):
    cells = [(base, k) for base in ("s135", "s360") for k in (1, 3, 10)]
    outcomes = [outcome(Sheet(counts, base=base, k=k)) for base, k in cells]
    record, found = rows(outcomes, repeats=outcomes)
    assert record["whole"]["result"] == "NOT RUN"
    assert found["E"][-1] == {
        "대상": "SPK-1 전체", "결과": "NOT RUN",
        "criteria.md의 근거": "첫 부분만으로 채우지 않는다", "다음": "",
    }  # fmt: skip


def test_the_words_that_are_not_used():
    section = CRITERIA.split("\n## 7. ")[1]
    words = re.findall(r"「([^」]+)」", section)
    assert words == ["유의하다", "schema가 형성됐다", "HOPE를 재현했다", "지속학습이 된다"]
    for path in sorted((SPK1 / "judge").glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert not [w for w in words if w in node.value], f"{path.name}:{node.lineno}"
    record, _ = rows([outcome(Sheet(GOOD, aux=True))])
    text = tables.markdown(record) + json.dumps(record, ensure_ascii=False)
    assert not [w for w in [*words, "유의"] if w in text]


# --- 등록 문서 ----------------------------------------------------------------------------


@pytest.mark.parametrize("text", [README, CRITERIA], ids=["README.md", "criteria.md"])
def test_every_row_of_a_table_has_as_many_cells_as_its_header(text):
    found = blocks(text)
    assert len(found) > 3
    for block in found:
        assert len({len(cells_of(line)) for line in block}) == 1, block[0]


def test_the_columns_of_tables_a_and_d_differ_in_one_place():
    (_, a), (_, d) = registered("A"), registered("D")
    assert [(x, y) for x, y in zip(a, d, strict=True) if x != y] == [
        ("예비 판정과 표시", "되풀이의 판정과 표시")
    ]
    at = a.index("acc_틀림")
    assert a[at + 1] == "acc_틀림(발산한 가지를 뺀 값)" and a[at + 2] == "acc_쓰기"
    assert "보조 생성의 비유한 수(생성 / 가지)" in a and "batch 대조에서 달랐던 수" not in README


RULES = {
    "본 판정 생성이 없어도 40개": CRITERIA,
    "그 가지를 `wrong`으로 쓰는 짝 조각은 유효하다": CRITERIA,
    "그래도 만들지 못한 정해 둔 가지는 보지 못한 가지(3절)다": CRITERIA,
    "만들지 못한 가지도 보지 못한 가지이므로": CRITERIA,
    "`base`나 `ctx`의 본 판정 생성에서 첫 답 자리 logit이 유한하지 않은 것이 하나라도 있다": CRITERIA,
    "있고, 발산하지 않았고, 발산 여부를 보았는데 perplexity를 재지 않은 것이 있다": CRITERIA,
    "그 칸 자신의 본 판정 질문으로 (b)를 적용한다": CRITERIA,
    "유한하지 않은 보조 생성의 총수와 그런 생성이 하나라도 있는 가지의 수": CRITERIA,
    "그 가지의 `wrong` 질문을 뺀 acc_틀림도 함께 적고 판정에는 쓰지 않는다": CRITERIA,
    "그런 생성의 총수와 그런 생성이 하나라도 있는 가지의 수를 둘 다 적는다": README,
    "그 판독의 그 조건은 값을 내지 않고 「일부 세계만 잼」과 행이 있는 세계를 적는다": README,
    "그 판독의 다른 조건은 그 조건을 빼고 세 세계의 문항으로 셈한다": README,
    "유한하지 않은 logit이 나오면 INVALID다(criteria.md 3절의 순서 1)": SPEC,
    "그 밖의 생성은 보조 생성(같은 표면, 2-hop, 누적 판독)이다": SPEC,
    "가지 하나의 NLL 합은 저장한 구간의 합 32개를 구간 번호(일반 글 파일의 순서)대로 float64에 더한 것이다": CRITERIA,
    "평균에 드는 가지를 모두 재지 않은 것으로 보고 순서 9를 적용한다": CRITERIA,
    "끝난 빈 가지 실행 단위에 빈 가지의 행이 없으면 순서 1이다": CRITERIA,
    "유효한 쌍이 하나도 없는 세계(n_w = 0)는 뽑지 않고": CRITERIA,
    "구간이 임계를 걸친다는 것은 하한 < 임계 ≤ 상한이라는 뜻이다": CRITERIA,
    "ρ_판정의 「경계」는 순서 8, 10, 11로 판정한 칸에만 붙인다": CRITERIA,
    "마지막 step 뒤의 검사에서 걸린 발산의 step은 k로 적는다": CRITERIA,
    "총수에는 그 칸이 쓰는 `base`와 `ctx`의 보조 생성도 들고": CRITERIA,
    "라이브러리 판본이나 GPU가 실행 설정과 다른 것": CRITERIA,
    "INVALID로 끝나고 다시 돌아 끝난 것이 없는 실행 단위를 쓰는 칸": CRITERIA,
    "어느 세계에서도 시작한 적이 없으면 그 칸은 NOT RUN이다": CRITERIA,
    "묻지 않은 질문의 답이 있으면 판정을 내지 않고 멈춘다": CRITERIA,
    "순서 9인 칸은 저장한 가지로 perplexity만 재고 순서표를 다시 적용한다": CRITERIA,
    "두 꼴 가운데 하나라도 유한하지 않으면 그 질문의 값은 유한하지 않다": CRITERIA,
    "본 판정 생성(3절의 (b))으로 발산한 가지가 하나라도 있는 η도 그 평균을 −∞로 본다": CRITERIA,
    "하나라도 다르거나 보정 결과에 없으면 판정 설정을 만들지 않고 판정하지 않는다": CRITERIA,
    "보정 결과 파일이나 모델 폴더가 없으면 판정을 내지 않는다": CRITERIA,
    "밝힌 쌍 말고는 한 세계의 어느 두 이름도, 장소 이름을 포함해, 모음 하나나 받침 하나만 다르지 않다": SPEC,
    "다른 표면 질문에서 관계마다, 그리고 2-hop(누적의 질문 전체)에서 가장 흔한 정답을 고른다": SPEC,
    "| 다른 표면의 관계마다, 그리고 2-hop에서 0.20 이하 |": SPEC,
    "고르는 순서가 앞선 전 층 칸 가운데 돌아야 하는데 NOT RUN인 칸": SPEC,
    "「자리와 rank」의 글자는 `down-all-r8`, `down-all-r4`, `down-all-r16`, `down-every5-r16`, "
    "`all7-r8`이다": SPEC,
}


@pytest.mark.parametrize("phrase", RULES)
def test_the_registered_documents_say_what_the_code_does(phrase):
    assert RULES[phrase].count(phrase) == 1


def test_the_replaced_sentences_are_gone():
    assert "순서 9의 판정 불가가 남는다" not in CRITERIA
    assert "재야 하는 정해 둔 가지" not in CRITERIA
    assert "가지마다 그런 생성의 수를" not in CRITERIA
    assert "선택 칸, 진단 실행)" not in CRITERIA + README
    assert "NLL 합은 일반 글 파일의 문서 순서" not in CRITERIA
    assert "관계별로(2-hop은 누적의 질문 전체에서) 가장 흔한 정답" not in SPEC

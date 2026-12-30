"""판정의 산출물: result.json과 README.md 9절의 표 A ~ E.

`result(...)`는 칸마다의 모든 값을 JSON으로 옮길 수 있는 사전으로, `markdown(result)`는 그 사전
하나에서 표를 만든다. `read_cell`은 result.json의 칸 하나를 `rules`의 결과의 꼴로 되읽는다. 셈은
하지 않는다.

- 유리수는 {numerator, denominator, value}다. `value`는 읽기 위한 소수이고 비교에 쓰지 않는다.
- 유한하지 않은 float는 글자 `+∞`다.
- 실행마다 달라지는 것(run 폴더의 이름, manifest의 sha256)은 `runs` 아래에만 있다.
- 재지 않은 칸은 NOT RUN, 재었지만 정의되지 않는 값은 「정의되지 않음」이다. 보조 판독에서 일부 세계에만
  행이 있는 조건의 값은 「일부 세계만 잼」이고 그 세계는 result.json의 `partial_worlds`에 있다.
- 되풀이 설정의 결과에만 key `repeat_run`(`repeat_record`)이 더 있다. 칸은 `repeats`에 있고 `cells`와 `groups`는
  비어 있으며 표 A ~ C는 NOT RUN이다.
- 「SPK-1 전체」는 언제나 NOT RUN이다. 다른 값을 넣는 인자가 없다(criteria.md 5.1절).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from fractions import Fraction
from pathlib import Path

from experiments.p1.spk1.common import ids
from experiments.p1.spk1.judge import rules
from experiments.p1.spk1.judge import settings as formats
from experiments.p1.spk1.judge.runs import REHEARSAL, CellOutcome, Runs, evidence_mark
from experiments.p1.spk1.judge.settings import Settings

RESULT_FORMAT = "spk1-result-1"
NOT_RUN = rules.NOT_RUN
UNDEFINED = "정의되지 않음"
PARTIAL = "일부 세계만 잼"
NO_CALIBRATION = "보정 대조 없음"
WHOLE_WHY = "첫 부분만으로 채우지 않는다"
DIAGNOSTIC_NOT_RUN = "진단 실행: NOT RUN(증강 (나)의 절차가 등록되지 않음)"
REPEAT_FILE = "되풀이의 결과 파일이라 이 표는 NOT RUN이다. 판정 세계의 칸은 판정의 결과 파일에 있다."
BASE_NAMES = {"s135": "135M", "s360": "360M"}

_VALUES = (
    "유효 조각 쌍", "acc_base", "acc_ctx", "acc_틀림", "acc_틀림(발산한 가지를 뺀 값)", "acc_쓰기",
    "acc_바닥", "D [95% 구간]", "D_이름 [95% 구간]", "ρ", "ρ_내용", "ρ_이름", "ρ_판정 [95% 구간]",
    "ΔPPL 평균(최대)", "R_관계 [95% 구간]", "발산한 가지", "보지 못한 가지의 수",
    "보조 생성의 비유한 수(생성 / 가지)",
)  # fmt: skip
HEADERS = {
    "A": (
        "기반", "k", "η", *_VALUES, "걸린 순서", "예비 판정과 표시", "재현 수준", "run id",
    ),
    "B": ("기반", "k", "ρ_판정 2000", "ρ_판정 2001", "ρ_판정 2002", "run id"),
    "C": (
        "기반", "k", "조각 손실 전 → 후", "값 token 1순위 비율", "같은 표면 acc(ρ)",
        "2-hop acc: base / ctx / 틀림 / 쓰기", "조각 직후 2-hop 보조 비율",
        "정정: 새 값 / 옛 값 / 보존", "묶음별 맞힌 수의 분포: base / ctx / 틀림 / 쓰기",
        "누적 다른 표면 acc(ρ_판정)", "첫 token 후보 순위", "형식 실패율: base / ctx / 틀림 / 쓰기",
        "발산한 누적 가지", "run id",
    ),
    "D": (
        "기반", "k", "η", *_VALUES, "걸린 순서", "되풀이의 판정과 표시", "재현 수준", "run id",
    ),
    "E": ("대상", "결과", "criteria.md의 근거", "다음"),
}  # fmt: skip
TITLES = {
    "A": "표 A. 주 판정(조각 직후, 다른 표면)",
    "B": "표 B. 세계별 값",
    "C": "표 C. 진단과 보조 판독",
    "D": "표 D. 되풀이(단계 1의 되풀이 세계 2003 ~ 2005. 조각 직후, 다른 표면)",
    "E": "표 E. 묶은 결과",
}
# 표 C에서 보조 생성에서 나온 칸. 나머지는 본 판정 생성이나 forward에서 나온다.
AUXILIARY = (
    "같은 표면 acc(ρ)", "2-hop acc: base / ctx / 틀림 / 쓰기", "조각 직후 2-hop 보조 비율",
    "정정: 새 값 / 옛 값 / 보존", "누적 다른 표면 acc(ρ_판정)",
)  # fmt: skip
SHOWN = ("base", "ctx", "wrong", "write")  # 표의 「base / ctx / 틀림 / 쓰기」

# README.md 6.2절의 「읽는 법」. 설명으로만 싣는다.
READING_GUIDE = (
    ("조각의 재현", "같은 표면", "다른 표면", "읽기"),
    ("낮다", "낮다", "낮다", "쓰기가 들어가지 않았다. step 크기나 step 수의 문제다"),
    ("높다", "높다", "낮다", "외우기만 했다. RSK-1이 말한 모양이다"),
    ("높다", "낮다", "낮다", "이어 쓰기로는 나오지만 질문을 받으면 나오지 않는다"),
    ("높다", "높다", "높다", "가설의 방향이다"),
)


def reproduction_level(k: int) -> str:
    """README.md 6.4절."""
    cms = "CMS 2" if k == 1 else "CMS 1(반복 적용)"
    return f"NMM 0, 자기 수정 0, Sleep 0, {cms}"


# --- result.json -----------------------------------------------------------------------


def plain(value):
    """JSON으로 옮길 수 있는 꼴."""
    if isinstance(value, Fraction):
        return {
            "numerator": value.numerator,
            "denominator": value.denominator,
            "value": float(value),
        }
    if isinstance(value, float) and not math.isfinite(value):
        return "+∞"
    if isinstance(value, Mapping):
        return {str(key): plain(one) for key, one in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(one) for one in value]
    return value


def _judgement(result: Mapping, *, first_part: bool) -> str:
    text = result["judgement"]
    return rules.preliminary(text) if first_part else text


def cell_record(outcome: CellOutcome, *, first_part: bool) -> dict:
    """칸 하나. `judgement`는 표에 적는 글자이고 `order_table`은 3절의 판정 그대로다."""
    result = outcome.result
    record = {
        **result,
        "judgement": _judgement(result, first_part=first_part),
        "order_table": result["judgement"],
        "eta": outcome.eta,
        "reproduction_level": reproduction_level(outcome.cell.k),
        "readings": outcome.readings,
        "run_ids": list(outcome.run_ids),
    }
    return plain(record)


def read_back(value):
    """`plain`의 역. 유리수의 꼴은 `Fraction`으로, 글자 `+∞`는 float로 되읽는다."""
    if isinstance(value, Mapping):
        if set(value) != {"numerator", "denominator", "value"}:
            return {key: read_back(one) for key, one in value.items()}
        parts = value["numerator"], value["denominator"]
        if any(type(one) is not int for one in parts) or parts[1] < 1:
            raise ValueError(f"not a fraction: {dict(value)}")
        found = Fraction(*parts)
        if plain(found) != value:
            raise ValueError(f"the fraction and its value differ: {dict(value)}")
        return found
    if isinstance(value, list):
        return [read_back(one) for one in value]
    return math.inf if value == "+∞" else value


def read_cell(record: Mapping, *, first_part: bool) -> dict:
    """`cell_record`가 적은 칸을 `rules`의 결과의 꼴로 되읽는다.

    판정은 `order_table`에 적힌 것이다. 표에 적는 글자(`judgement`)가 그것과 다르면 ValueError다.
    `order_table`이 없으면 판정이 None이다.
    """
    judged = record.get("order_table")
    if isinstance(judged, str):
        shown = _judgement({"judgement": judged}, first_part=first_part)
        if record.get("judgement") != shown:
            raise ValueError(f"the cell shows {record.get('judgement')!r}, not {shown!r}")
    return {**read_back(record), "judgement": judged}


def groups(outcomes: Sequence[CellOutcome]) -> dict:
    """기반마다의 묶음(criteria.md 5.1절)."""
    found: dict[str, dict] = {}
    for outcome in outcomes:
        found.setdefault(outcome.cell.base, {})[outcome.cell.k] = outcome.result
    return {
        base: {
            **rules.group_base(steps),
            "judgements": {str(k): _judgement(r, first_part=True) for k, r in steps.items()},
        }
        for base, steps in found.items()
    }


def repeat_record(settings: Settings, repeats: Sequence[CellOutcome]) -> dict:
    """되풀이의 결과에만 적는 것.

    `planned_cells`는 설정의 칸, `repeated_cells`는 되풀이의 판정이 난 칸(NOT RUN도 INVALID도 아닌 것),
    `invalid_cells`는 INVALID인 칸의 수다. 나머지가 NOT RUN인 칸이다.
    """
    repeat = settings.record["repeat"]
    judged = [rules.kind_of(one.result["judgement"]) for one in repeats]
    return {
        "stage": repeat["stage"],
        "judgement_settings_sha256": repeat["judgement_settings_sha256"],
        "judgement_results_sha256": list(repeat["judgement_results_sha256"]),
        "planned_cells": len(judged),
        "repeated_cells": sum(one not in (rules.INVALID, NOT_RUN) for one in judged),
        "invalid_cells": judged.count(rules.INVALID),
        "succeeded_again": judged.count(rules.SUCCESS),
        "diagnostic_run": DIAGNOSTIC_NOT_RUN,
        "without_success": repeat["without_success"]["note"],
    }


def _run_records(runs: Iterable[Runs]) -> dict:
    """실행마다 달라지는 것."""
    return {
        record.shard_id: {
            "run_folder": record.path.parent.name,
            "manifest_sha256": _sealed(record.path),
        }
        for one in runs
        for record in one.finished.values()
    }


def _sealed(folder: Path) -> str:
    return (folder / "results" / "manifest.sha256").read_text(encoding="utf-8").strip()


def result(
    settings: Settings,
    outcomes: Sequence[CellOutcome],
    runs: Runs,
    *,
    problems: Iterable[str] = (),
    repeats: Sequence[CellOutcome] = (),
    weights: Iterable[str] = (),
    calibration: str | None = None,
) -> dict:
    """`repeats`는 되풀이 세계로 낸 칸이다. 판정 세계의 칸이나 묶음과 합치지 않는다.

    `weights`는 모델 폴더의 실제 파일을 견준 기반이다. 나머지는 shard의 기록만 견주었다.
    `calibration`은 읽어서 설정과 견준 보정 결과 파일의 sha256이다. `calibration_sha256`은 설정에
    적힌 값이고, 견준 파일의 것은 `compared_calibration_sha256`이다.
    """
    record = settings.record
    rehearsal, repeats = record["rehearsal"], list(repeats)
    repeating = record.get("phase") == formats.REPEAT
    return {
        "format": RESULT_FORMAT,
        **evidence_mark(rehearsal),
        "settings_sha256": settings.sha256,
        "documents": dict(record["documents"]),
        "code_sha256": record["code_sha256"],
        "calibration_sha256": record["calibration_sha256"],
        "compared_calibration_sha256": calibration or NO_CALIBRATION,
        "auxiliary_batch": record["generation"]["auxiliary_batch"],
        "auxiliary_equivalence": record["generation"]["auxiliary_equivalence"],
        "problems": list(problems),
        "weights_compared": {
            base: "모델 폴더의 파일과 shard의 기록" if base in weights else "shard의 기록"
            for base in record["bases"]
        },
        "cells": [cell_record(outcome, first_part=True) for outcome in outcomes],
        "groups": plain(groups(outcomes)),
        "whole": {"result": NOT_RUN, "why": WHOLE_WHY},
        "repeats": [cell_record(outcome, first_part=False) for outcome in repeats],
        "unfinished": {
            _name(key): why for key, why in {**runs.unfinished, **runs.invalid}.items()
        },
        "runs": _run_records([runs]),
        **({"repeat_run": repeat_record(settings, repeats)} if repeating else {}),
    }


def _name(key) -> str:
    return ids.shard_id(key.base, key.world, kind=key.kind, k=key.k, eta=key.eta)


# --- 숫자의 표기 -----------------------------------------------------------------------


def number(value, digits: int = 3) -> str:
    if value is None:
        return UNDEFINED
    if isinstance(value, str):
        return value
    if isinstance(value, Mapping):
        value = value["value"]
    return f"{value:.{digits}f}"


def _percent(value) -> str:
    if value is None or isinstance(value, str):
        return UNDEFINED if value is None else value
    return f"{100 * value:+.3f}%"


def _span(point, interval: Mapping) -> str:
    text = number(point)
    if interval["lower"] is None:
        return f"{text} [{UNDEFINED}]"
    return f"{text} [{number(interval['lower'])}, {number(interval['upper'])}]"


def _measured(reading: Mapping, condition: str, values: Mapping | None = None) -> str:
    """보조 판독의 조건 하나의 값(기본은 정답률). 값이 없을 때 답 행이 없으면 NOT RUN, 있으면 함께 답한
    문항이 없어 「정의되지 않음」이다."""
    if condition in reading["partial_worlds"]:
        return PARTIAL
    value = (reading["accuracy"] if values is None else values)[condition]
    return NOT_RUN if value is None and not reading["answered"][condition] else number(value)


def _four(reading: Mapping) -> str:
    return " / ".join(_measured(reading, condition) for condition in SHOWN)


# --- 표 --------------------------------------------------------------------------------


def _first(cell: Mapping) -> list[str]:
    return [BASE_NAMES[cell["cell"]["base"]], str(cell["cell"]["k"])]


def _runs(cell: Mapping) -> str:
    return "<br>".join(cell["run_ids"]) or "없음"


def _ppl(cell: Mapping) -> str:
    ppl = cell["ppl"]
    if ppl["unmeasured"]:
        return NOT_RUN
    return f"{_percent(ppl['delta'])} ({_percent(ppl['max_delta'])})"


def _aux_count(cell: Mapping) -> str:
    found = cell["nonfinite_aux"]
    return f"{found['generations']} / {found['branches']}" if found["asked"] else NOT_RUN


def _values(cell: Mapping) -> list[str]:
    """표 A와 D가 함께 쓰는 열."""
    if cell["order"] is None:
        return [NOT_RUN] * len(_VALUES)
    accuracy, estimates, intervals = cell["accuracy"], cell["estimates"], cell["intervals"]
    apart = cell["accuracy_wrong_without_diverged"]
    return [
        str(cell["pairs"]),
        *(number(accuracy[c]["ratio"]) for c in ("base", "ctx", "wrong")),
        "" if apart is None else number(apart["ratio"]),
        number(accuracy["write"]["ratio"]),
        number(estimates["floor"]),
        _span(estimates["d"], intervals["d"]),
        _span(estimates["d_name"], intervals["d_name"]),
        *(number(estimates[name]) for name in ("rho", "rho_content", "rho_name")),
        _span(estimates["rho_judged"], intervals["rho_judged"]),
        _ppl(cell),
        _span(estimates["relation"], intervals["relation"]),
        str(cell["branches"]["diverged"]),
        str(cell["branches"]["unseen"]),
        _aux_count(cell),
    ]


def _verdict(cell: Mapping, mark: str | None, *, first_part: bool) -> str:
    parts = [cell["judgement"]]
    if cell.get("calibration"):
        parts.append("걸린 조건: " + ", ".join(cell["calibration"]))
    parts += [rules.flag_text(found) for found in cell["flags"]]
    by_rho = cell.get("by_rho")
    if by_rho is not None and not by_rho["same"]:
        other = _judgement(by_rho, first_part=first_part)
        parts.append(f"ρ로 낸 판정은 {other}")
    parts += [
        f"「{one['text']}」로 읽으면 {_judgement(one, first_part=first_part)}"
        for one in cell.get("split_readings", ())
    ]
    if mark:
        parts.append(mark)
    return "; ".join(parts)


def _order(cell: Mapping) -> str:
    if cell["order"] is None:
        return NOT_RUN if cell["judgement"] == NOT_RUN else "보정 단계(4절)"
    return str(cell["order"])


def _judged_rows(cells: Iterable[Mapping], mark: str | None, *, first_part: bool) -> list[list]:
    return [
        [
            *_first(cell),
            cell["eta"] or "없음",
            *_values(cell),
            _order(cell),
            _verdict(cell, mark, first_part=first_part),
            cell["reproduction_level"],
            _runs(cell),
        ]
        for cell in cells
    ]


def _world_rows(cells: Iterable[Mapping]) -> list[list[str]]:
    rows = []
    for cell in cells:
        by_seed = {}
        for world, found in cell.get("by_world", {}).items():
            by_seed[ids.parse_world_id(world).seed] = found["estimates"]["rho_judged"]
        values = [
            number(by_seed[seed]) if seed in by_seed else NOT_RUN for seed in (2000, 2001, 2002)
        ]
        rows.append([*_first(cell), *values, _runs(cell)])
    return rows


def _pair(reading: Mapping, rho) -> str:
    """`쓰기`의 정답률과 ρ. ρ는 그 판독의 조건이 모두 있어야 나온다."""
    write, partial = _measured(reading, "write"), reading["partial_worlds"]
    if write in (NOT_RUN, PARTIAL, UNDEFINED):
        return write
    return f"{write} ({PARTIAL if partial else number(rho)})"


def _piece_rule(solo: Mapping) -> str:
    """조각 직후 2-hop의 보조 비율(쓰기)."""
    if "write" in solo["partial_worlds"]:
        return PARTIAL
    if (ratio := solo["piece_rule_ratio"].get("write")) is None:
        return NOT_RUN
    apart = solo["piece_rule_ratio_without_overlap"]["write"]
    return f"{number(ratio['ratio'])}(겹친 질문을 빼면 {number(apart['ratio'])})"


def _diagnosis(cell: Mapping, equivalence: str) -> list[str]:
    read, columns = cell["readings"], HEADERS["C"][2:-1]
    if read is None:
        return [NOT_RUN] * len(columns)
    recall, same, solo = read["recall"], read["same_surface"], read["hop2_solo"]
    corrections, chain, first = read["corrections"], read["cumulative"], read["first_token"]
    snapshots = read["diverged_snapshots"]
    failed = {c: found["ratio"] for c, found in cell["format_fail"].items()}
    found = {
        "조각 손실 전 → 후": NOT_RUN
        if recall is None
        else " → ".join(number(recall["loss"][phase]) for phase in ("before", "after")),
        "값 token 1순위 비율": NOT_RUN
        if recall is None
        else " → ".join(number(recall["top1"][phase]) for phase in ("before", "after")),
        "같은 표면 acc(ρ)": _pair(same, same["rho"]),
        "2-hop acc: base / ctx / 틀림 / 쓰기": "누적 "
        + _four(read["hop2_cumulative"])
        + "; 조각 직후 "
        + _four(solo),
        "조각 직후 2-hop 보조 비율": _piece_rule(solo),
        "정정: 새 값 / 옛 값 / 보존": " / ".join(
            _measured(corrections[kind], "write", corrections[name])
            for kind, name in (("revise", "new"), ("revise", "old"), ("keep", "kept"))
        ),
        "묶음별 맞힌 수의 분포: base / ctx / 틀림 / 쓰기": " / ".join(
            "-".join(map(str, cell["bundles"][condition])) for condition in SHOWN
        ),
        "누적 다른 표면 acc(ρ_판정)": _pair(chain, chain["estimates"]["rho_judged"]),
        "첫 token 후보 순위": NOT_RUN if first is None else _four(first),
        "형식 실패율: base / ctx / 틀림 / 쓰기": " / ".join(number(failed[c]) for c in SHOWN),
        "발산한 누적 가지": NOT_RUN if snapshots is None else str(snapshots["diverged"]),
    }
    if equivalence == formats.UNCHECKED_BATCH:
        for column in AUXILIARY:
            if any(character.isdigit() for character in found[column]):
                found[column] += f" [{equivalence}]"
    return [found[column] for column in columns]


def _group_rows(record: Mapping) -> list[list[str]]:
    rows = []
    for base, name in BASE_NAMES.items():
        group = record["groups"].get(base)
        if group is None:
            rows.append([f"{name} 첫 부분", NOT_RUN, "", ""])
            continue
        why = ", ".join(f"k = {k}: {text}" for k, text in group["judgements"].items())
        text = group["result"]
        if group["k"] is not None:
            text += f"(가장 작은 k = {group['k']})"
        if group["not_run"]:
            text += f"; 재지 않은 k: {', '.join(map(str, group['not_run']))}"
        if record["mark"]:
            text += f"; {record['mark']}"
        following = "" if group["result"] == NOT_RUN else "criteria.md 6절을 따른다"
        rows.append([f"{name} 첫 부분", text, f"5.1절. {why}", following])
    return [*rows, ["SPK-1 전체", record["whole"]["result"], record["whole"]["why"], ""]]


def table_rows(record: Mapping) -> dict[str, list[list[str]]]:
    """표 이름 -> 행. 열은 `HEADERS`다."""
    mark, cells, repeats = record["mark"], record["cells"], record["repeats"]
    equivalence = record["auxiliary_equivalence"]
    found = {
        "A": _judged_rows(cells, mark, first_part=True),
        "B": _world_rows(cells),
        "C": [[*_first(c), *_diagnosis(c, equivalence), _runs(c)] for c in cells],
        "D": _judged_rows(repeats, mark, first_part=False),
        "E": _group_rows(record),
    }
    for name in "ABCD" if "repeat_run" in record else "D":
        found[name] = found[name] or [[NOT_RUN] * len(HEADERS[name])]
    return found


def _repeat_lines(found: Mapping) -> list[str]:
    """tables.md의 머리에 적는 되풀이의 사실."""
    lines = [
        f"- 되풀이: 단계 {found['stage']}. 계획한 칸 {found['planned_cells']}개, 판정이 난 칸 "
        f"{found['repeated_cells']}개, INVALID인 칸 {found['invalid_cells']}개, 다시 성공한 칸 "
        f"{found['succeeded_again']}개",
        f"- 판정 설정 sha256: `{found['judgement_settings_sha256']}`",
        *(f"- 판정 결과 sha256: `{sha}`" for sha in found["judgement_results_sha256"]),
        f"- {found['diagnostic_run']}",
    ]
    return lines + ([f"- {found['without_success']}"] if found["without_success"] else [])


def _table(header: Sequence[str], rows: Iterable[Sequence[str]]) -> list[str]:
    lines = [header, ["---"] * len(header), *rows]
    return ["| " + " | ".join(line) + " |" for line in lines]


def markdown(record: Mapping) -> str:
    """result.json의 내용에서 만든 tables.md."""
    repeating = record.get("repeat_run")
    title = f"단계 {repeating['stage']}의 되풀이 결과 표" if repeating else "첫 부분의 결과 표"
    lines = [f"# SPK-1 {title}", ""]
    if record["mark"]:
        lines += [f"**{record['mark']}.** 무작위 초기화 소형 모델의 출력이다.", ""]
    lines += [
        "판정의 기준은 criteria.md, 절차와 표의 뜻은 README.md가 정본이다. 숫자는 읽기 위해 반올림한 "
        "것이고 분자와 분모는 result.json에 있다.",
        "",
        f"- 실행 설정 sha256: `{record['settings_sha256']}`",
        f"- 코드 경로의 내용 hash: `{record['code_sha256']}`",
        *(f"- {Path(name).name} sha256: `{sha}`" for name, sha in record["documents"].items()),
        f"- 견준 보정 결과 파일 sha256: `{record['compared_calibration_sha256']}`",
    ]
    if repeating:
        lines += _repeat_lines(repeating)
    # 까닭은 칸이 있는 표의 아래에 적는다.
    judged, place = (record["repeats"], "D") if repeating else (record["cells"], "A")
    invalid = [(cell, one) for cell in judged for one in cell.get("problems", ())]
    for name, rows in table_rows(record).items():
        lines += ["", f"**{TITLES[name]}**", ""]
        if name == "C" and record["auxiliary_equivalence"] == formats.UNCHECKED_BATCH:
            lines += [
                f"보조 생성을 {record['auxiliary_batch']}개씩 묶었다. 그 생성에서 나온 칸에 "
                f"「{formats.UNCHECKED_BATCH}」을 붙였다. 본 판정 생성은 언제나 하나씩이라 해당하지 "
                "않는다.",
                "",
            ]
        if repeating and name in "ABC":
            lines += [REPEAT_FILE, ""]
        lines += _table(HEADERS[name], rows)
        if name == place and invalid:
            lines += ["", "INVALID인 칸의 까닭:", ""]
            lines += [
                f"- {BASE_NAMES[cell['cell']['base']]}, k = {cell['cell']['k']}: {one}"
                for cell, one in invalid
            ]
    lines += [
        "",
        "**읽는 법(README.md 6.2절. 설명일 뿐 판정이 아니다)**",
        "",
        *_table(READING_GUIDE[0], READING_GUIDE[1:]),
        "",
    ]
    return "\n".join(lines)

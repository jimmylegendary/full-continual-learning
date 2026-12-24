"""보조 판독의 조건이 세 세계 가운데 일부에만 있는 입력을 명령줄로 판정한다.

모델은 없다. 답은 아래 표의 맞힌 수에서 나오고 기대값은 그 표에서 손으로 냈다. 여기서 나온 판정은 판정
코드의 시험이고 SPK-1의 결과가 아니다.

뺀 묶음은 실행기와 같은 규칙(`plan.asks`)으로 shard마다 정한다. 앞 실행에서 옮겨 온 shard와 남은 shard를
다른 `--skip-optional`로 돌면 나오는 모양이다.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from experiments.p1.spk1.common import ids, shard
from experiments.p1.spk1.common import rows as formats
from experiments.p1.spk1.judge import __main__ as command
from experiments.p1.spk1.judge import tables
from experiments.p1.spk1.runner import plan
from tests.p1.test_judge_cli import table
from tests.p1.test_judge_files import (
    FACTS,
    FLAT,
    MAIN,
    Maker,
    make_settings,
    save,
    write_worlds,
)

CONTROL, WRITE = ("base", "ctx"), ("write", "wrong")
PARTIAL, NOT_RUN = "일부 세계만 잼", "NOT RUN"

# 본 판정: 쌍 하나(40문항)에서 맞힌 수(base, ctx, write, wrong). 세계마다 다르다.
SOLO = ((4, 32, 24, 4), (6, 32, 24, 4), (8, 32, 24, 4))
# (판독, 종류) -> 조건 -> 세계마다 맞힌 수. 세계 하나의 문항은 v5 diff와 same 800, v5 hop2 200, 나머지 80이다.
# 여기에 없는 base는 앞의 답을 다시 쓴다(v5 diff의 base는 본 판정의 80, 120, 160이다).
RIGHT = {
    ("solo", "same"): {"base": (80, 80, 80), "ctx": (640, 560, 480), "write": (400, 320, 240)},
    ("v5", "diff"): {"ctx": (700, 600, 500), "write": (400, 300, 200), "wrong": (80, 80, 80)},
    ("v5", "hop2"): {
        "base": (0, 0, 0), "ctx": (100, 80, 60), "write": (50, 40, 30), "wrong": (10, 10, 10),
    },
    ("solo", "hop2"): {"ctx": (40, 40, 40), "write": (20, 20, 20), "wrong": (8, 8, 8)},
    ("v6", "revise"): {"ctx": (80, 80, 80), "write": (40, 30, 20)},
    ("v6", "keep"): {"ctx": (80, 80, 80), "write": (60, 50, 40)},
}  # fmt: skip


@pytest.fixture(autouse=True)
def fixed_facts(monkeypatch):
    monkeypatch.setattr(shard, "_facts", lambda: FACTS)


class Auxiliary(Maker):
    """본 판정의 행에 보조 판독의 행을 더한다. 누적 가지의 meta.json도 있다."""

    def _body(self, results: Path, base, world, k, eta, skip=0, **options) -> None:
        if world is not None:
            options["rewrite"] = lambda rows: rows + self.auxiliary(world, k, eta, skip)
        super()._body(results, base, world, k, eta, **options)
        if k is None:
            return
        for context in self.world(world)["plan.json"]["context_pieces"]:
            for number in range(1, 7):
                branch = self.branch(base, k, eta, context, f"v{number}")
                folder = results / "branches" / branch
                folder.mkdir(parents=True)
                save(folder / "meta.json", self.meta(base, branch, eta))

    def auxiliary(self, world: str, k, eta, skip: int) -> list[dict]:
        records, place = self.world(world), MAIN.index(world)
        answer = {row["question_id"]: row["answer"] for row in records["oracle.jsonl"]}
        questions = sorted(records["questions.jsonl"], key=lambda row: row["question_id"])
        rows = []
        for (reading, kind), conditions in RIGHT.items():
            asked = [
                row for row in questions
                if row["question_id"].endswith(f"/{kind}") and reading in row["pieces"]
            ]  # fmt: skip
            for condition, right in conditions.items():
                if condition not in (CONTROL if k is None else WRITE):
                    continue
                if not plan.asks("judgement", (reading, kind), condition, skip):
                    continue
                for n, row in enumerate(asked):
                    question = row["question_id"]
                    branch = None
                    if k is not None:
                        context, number = ids.parse_piece_id(row["pieces"][reading][0])
                        if condition == "wrong":
                            context = records["plan.json"]["wrong_context"][context]
                        written = f"solo-p{number}" if reading == "solo" else reading
                        branch = self.branch("s135", k, eta, context, written)
                    rows.append(
                        formats.answer_row(
                            question_id=question, reading=reading, condition=condition,
                            branch_id=branch, output_token_ids=[1], stop_reason="eos",
                            output=answer[question] if n < right[place] else "nothing to say",
                            first_logits_finite=True, value_logprobs=FLAT,
                        )
                    )  # fmt: skip
        return rows


class Judged:
    """shard를 (세계, 뺀 묶음의 수)마다 한 번 만들고, 고른 것으로 판정한다."""

    def __init__(self, root: Path) -> None:
        self.root, self.cells = root, {}
        self.worlds = write_worlds(root / "worlds", MAIN)
        self.text = root / "general_text.jsonl"
        self.text.write_text("a general text\n")
        record = make_settings(self.worlds, self.text, rehearsal=True, bases=["s135"], k=[1])
        self.settings = save(root / "settings.json", record)
        self.maker = Auxiliary(self.settings)
        self.maker.shard(root / "text", "s135", None)

    def folder(self, world: str, skip: int, k=None) -> Path:
        place = MAIN.index(world)
        folder = self.root / f"{place}-{'control' if k is None else 'write'}-{skip}"
        if not folder.exists():
            done = self.maker.shard(folder, "s135", world, k=k, counts=SOLO[place], skip=skip)
            assert done.status == "OK", done.reason
        return folder

    def __call__(self, write, control=(0, 0, 0)) -> tuple[dict, dict]:
        """세계마다의 뺀 묶음의 수(None이면 그 shard가 없다) -> (칸, 표 C의 열 -> 글자)."""
        if (write, control) not in self.cells:
            folders = [self.root / "text"]
            folders += [self.folder(w, s) for w, s in zip(MAIN, control, strict=True)]
            folders += [
                self.folder(w, s, k=1) for w, s in zip(MAIN, write, strict=True) if s is not None
            ]
            out = self.root / f"judged-{len(self.cells)}"
            argv = ["judge", "--settings", self.settings, "--worlds-dir", self.worlds,
                    "--general-text", self.text, "--out", out, *folders]  # fmt: skip
            assert command.main(list(map(str, argv))) == 0
            (cell,) = json.loads((out / "result.json").read_bytes())["cells"]
            (row,) = table((out / "tables.md").read_text(encoding="utf-8"), "C")
            assert cell["problems"] == []
            self.cells[write, control] = cell, dict(zip(tables.HEADERS["C"], row, strict=True))
        return self.cells[write, control]


@pytest.fixture(scope="module")
def judged(tmp_path_factory) -> Judged:
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(shard, "_facts", lambda: FACTS)
        return Judged(tmp_path_factory.mktemp("worlds"))


EVERYWHERE = (0, 0, 0)
WRONG_IN_ONE = (0, 1, 1)  # 누적 판독의 틀린 조각이 2000에만 있다
SAME_IN_TWO = (0, 0, 2)  # 같은 표면의 쓰기가 2000과 2001에만 있다(누적의 틀린 조각도 그렇다)
WRONG_NOWHERE = (1, 1, 1)
SNAPSHOTS_IN_TWO = (0, 0, 3)  # 누적 판독의 쓰기가 2000과 2001에만 있다


def value(found) -> tuple[int, int] | None:
    return None if found is None else (found["numerator"], found["denominator"])


def accuracy(reading: dict) -> dict:
    return {condition: value(found) for condition, found in reading["accuracy"].items()}


# 360, 1800, 900, 240 / 2400
CUMULATIVE = {"base": (3, 20), "ctx": (3, 4), "write": (3, 8), "wrong": (1, 10)}
# 240, 1680, 960 / 2400. 같은 표면은 틀린 조각에 묻지 않는다.
SAME = {"base": (1, 10), "ctx": (7, 10), "write": (2, 5), "wrong": None}
UNKNOWN = dict.fromkeys(
    ("floor", "d", "d_name", "rho", "rho_content", "rho_name", "rho_judged", "relation")
)
SOLO_HOP2 = "조각 직후 0.000 / 0.500 / 0.100 / 0.250"


def test_a_condition_of_every_world_has_the_values_of_all_the_questions(judged):
    cell, row = judged(EVERYWHERE)
    found = cell["readings"]
    chain, same = found["cumulative"], found["same_surface"]
    assert (chain["planned"], chain["questions"]) == (2400, 2400)
    assert accuracy(chain) == CUMULATIVE
    assert chain["labels"]["write"] == {"correct": 900, "format_fail": 1500}
    # ρ = (0.375 − 0.15)/0.6, ρ_내용 = (0.375 − 0.1)/0.6, ρ_이름 = (0.375 − 0.2)/(0.75 − 0.2)
    estimates = {name: value(one) for name, one in chain["estimates"].items()}
    assert estimates["rho"] == (3, 8) and estimates["rho_content"] == (11, 24)
    assert estimates["rho_judged"] == estimates["rho_name"] == (7, 22)
    assert accuracy(same) == SAME and value(same["rho"]) == (1, 2)
    for name in ("cumulative", "same_surface", "hop2_cumulative", "hop2_solo", "first_token"):
        assert found[name]["partial_worlds"] == {}, name
    assert row["같은 표면 acc(ρ)"] == "0.400 (0.500)"
    assert row["누적 다른 표면 acc(ρ_판정)"] == "0.375 (0.318)"
    assert row["2-hop acc: base / ctx / 틀림 / 쓰기"] == (
        f"누적 0.000 / 0.400 / 0.050 / 0.200; {SOLO_HOP2}"
    )
    assert row["정정: 새 값 / 옛 값 / 보존"] == "0.375 / 0.000 / 0.625"
    assert PARTIAL not in str(row)


def test_wrong_rows_in_one_world_do_not_shrink_the_other_conditions(judged):
    cell, row = judged(WRONG_IN_ONE)
    chain, hop2 = cell["readings"]["cumulative"], cell["readings"]["hop2_cumulative"]
    assert (chain["planned"], chain["questions"]) == (2400, 2400)
    assert accuracy(chain) == {**CUMULATIVE, "wrong": None}
    assert chain["labels"]["ctx"]["correct"] == 1800 and chain["labels"]["wrong"] is None
    assert chain["partial_worlds"] == hop2["partial_worlds"] == {"wrong": ["toy1-main-2000"]}
    assert chain["estimates"] == UNKNOWN
    assert hop2["questions"] == 600 and hop2["without_overlap"]["labels"]["wrong"] is None
    assert accuracy(hop2) == {"base": (0, 1), "ctx": (2, 5), "write": (1, 5), "wrong": None}
    assert row["누적 다른 표면 acc(ρ_판정)"] == f"0.375 ({PARTIAL})"
    assert row["2-hop acc: base / ctx / 틀림 / 쓰기"] == (
        f"누적 0.000 / 0.400 / {PARTIAL} / 0.200; {SOLO_HOP2}"
    )
    # 다른 판독은 그대로다.
    whole, before = judged(EVERYWHERE)
    for name in ("same_surface", "hop2_solo", "corrections", "first_token"):
        assert cell["readings"][name] == whole["readings"][name], name
    assert row["같은 표면 acc(ρ)"] == before["같은 표면 acc(ρ)"]


def test_same_surface_writes_in_two_worlds_have_no_value(judged):
    cell, row = judged(SAME_IN_TWO)
    same = cell["readings"]["same_surface"]
    assert (same["planned"], same["questions"]) == (2400, 2400)
    assert accuracy(same) == {**SAME, "write": None} and same["rho"] is None
    assert same["labels"]["write"] is None and same["labels"]["ctx"]["correct"] == 1680
    assert same["partial_worlds"] == {"write": ["toy1-main-2000", "toy1-main-2001"]}
    assert row["같은 표면 acc(ρ)"] == PARTIAL
    assert accuracy(cell["readings"]["cumulative"]) == {**CUMULATIVE, "wrong": None}


def test_a_condition_of_no_world_is_still_not_run(judged):
    cell, row = judged(WRONG_NOWHERE)
    chain = cell["readings"]["cumulative"]
    assert accuracy(chain) == {**CUMULATIVE, "wrong": None} and chain["questions"] == 2400
    assert chain["partial_worlds"] == {} and chain["estimates"] == UNKNOWN
    assert row["누적 다른 표면 acc(ρ_판정)"] == "0.375 (정의되지 않음)"
    assert row["2-hop acc: base / ctx / 틀림 / 쓰기"] == (
        f"누적 0.000 / 0.400 / {NOT_RUN} / 0.200; {SOLO_HOP2}"
    )
    assert PARTIAL not in str(row)


def test_every_place_of_a_partial_write_says_so(judged):
    """누적 판독의 쓰기 생성이 한 세계에서 빠졌다. 정정의 세 자리도 쓰기의 값이다."""
    cell, row = judged(SNAPSHOTS_IN_TWO)
    found, two = cell["readings"], ["toy1-main-2000", "toy1-main-2001"]
    assert found["cumulative"]["partial_worlds"] == {"write": two, "wrong": two}
    assert accuracy(found["cumulative"]) == {**CUMULATIVE, "write": None, "wrong": None}
    for name in ("revise", "keep"):
        assert found["corrections"][name]["partial_worlds"] == {"write": two}
        assert found["corrections"][name]["questions"] == 240
    assert [found["corrections"][name]["write"] for name in ("new", "old", "kept")] == [None] * 3
    assert value(found["corrections"]["new"]["ctx"]) == (1, 1)
    assert row["누적 다른 표면 acc(ρ_판정)"] == PARTIAL
    assert row["정정: 새 값 / 옛 값 / 보존"] == " / ".join([PARTIAL] * 3)
    assert row["2-hop acc: base / ctx / 틀림 / 쓰기"] == (
        f"누적 0.000 / 0.400 / {PARTIAL} / {PARTIAL}; {SOLO_HOP2}"
    )


def test_a_world_without_its_write_shard_makes_every_written_condition_partial(judged):
    """첫 token 후보 순위와 조각 직후 2-hop도 같은 규칙이다."""
    cell, row = judged((0, 0, None))
    found, two = cell["readings"], ["toy1-main-2000", "toy1-main-2001"]
    both = {"write": two, "wrong": two}
    first, hop2 = found["first_token"], found["hop2_solo"]
    assert first["partial_worlds"] == hop2["partial_worlds"] == both
    assert first["questions"] == 2400
    assert accuracy(first) == {"base": (0, 1), "ctx": (0, 1), "write": None, "wrong": None}
    assert hop2["piece_rule_ratio"].keys() == {"base", "ctx"} and hop2["questions"] == 240
    assert row["첫 token 후보 순위"] == f"0.000 / 0.000 / {PARTIAL} / {PARTIAL}"
    assert row["조각 직후 2-hop 보조 비율"] == PARTIAL


def test_a_partial_context_leaves_the_accuracy_of_the_write_without_its_ratio(judged):
    """`ctx`가 한 세계에 없으면 쓰기의 정답률은 나오고 ρ의 자리에 「일부 세계만 잼」이 있다."""
    cell, row = judged(EVERYWHERE, control=(0, 0, 3))
    found = cell["readings"]["same_surface"]
    assert found["partial_worlds"].keys() == {"base", "ctx"}
    assert accuracy(found) == {**SAME, "base": None, "ctx": None} and found["rho"] is None
    assert row["같은 표면 acc(ρ)"] == f"0.400 ({PARTIAL})"
    assert row["누적 다른 표면 acc(ρ_판정)"] == f"0.375 ({PARTIAL})"


@pytest.mark.parametrize("write", [WRONG_IN_ONE, SAME_IN_TWO, WRONG_NOWHERE, SNAPSHOTS_IN_TWO])
def test_the_judgement_does_not_look_at_the_auxiliary_rows(write, judged):
    whole, cell = judged(EVERYWHERE)[0], judged(write)[0]
    assert (whole["order"], whole["judgement"], whole["pairs"]) == (10, "예비 성공", 60)
    changed = {name for name in whole if cell[name] != whole[name]}
    # 보조 생성의 비유한 수는 물은 생성의 수를 함께 적는다. 비유한인 것은 어느 입력에도 없다.
    assert changed == {"readings", "nonfinite_aux"}
    assert (cell["nonfinite_aux"]["generations"], cell["nonfinite_aux"]["branches"]) == (0, 0)

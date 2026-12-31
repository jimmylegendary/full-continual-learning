"""정상으로 보이는 틀린 입력을 shard와 세계를 읽을 때 잡는가. 파일을 고쳐 명령줄로 판정한다.

모델은 없다. 정상인 shard를 한 벌 만들고, 시험마다 하나를 고친 사본으로 바꿔 넣는다. 고치지 않은 칸은
쌍 60개에 (4, 32, 24, 4)/40이고 일반 글의 비율이 1이라 순서 10이다. 여기서 나온 판정은 판정 코드의
시험이고 SPK-1의 결과가 아니다.
"""

from __future__ import annotations

import copy
import json
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

from experiments.p1.spk1.common import ids, shard
from experiments.p1.spk1.common import rows as formats
from experiments.p1.spk1.judge import __main__ as command
from experiments.p1.spk1.judge import eta, runs, score, tables
from experiments.p1.spk1.judge.cell import Cell, WorldInput, observe_world
from experiments.p1.spk1.toy_world import files
from tests.p1.test_judge_common import text_rows, total_for, value_or_error
from tests.p1.test_judge_files import (
    CAL,
    FACTS,
    FLAT,
    MAIN,
    PASSED,
    SKIPPED,
    Maker,
    make_settings,
    register_invented,
    save,
)
from tests.p1.test_judge_cli import Measured, table
from tests.p1.test_judge_settings import REPEATED
from tests.p1.test_world_common import world as real_world

TEXT = "spk1_s135_empty_general-text"
W = MAIN[0]
CONTROL, WRITE = f"spk1_s135_{W}_control", f"spk1_s135_{W}_write_k1"
CAL_CONTROL, CAL_WRITE = f"spk1_s135_{CAL}_control", f"spk1_s135_{CAL}_write_k1_eta0p1"
ANSWERS, GENERAL = "answers/all.jsonl", "general_text.jsonl"
SEALED = shutil.ignore_patterns("config.json", "manifest*")  # `run_shard`가 적는다
HEAVY = f"{W}/c2/p3"  # 비율을 1.48로 하는 조각. 가지 24개의 평균이 1.02가 된다


@pytest.fixture(autouse=True)
def fixed_facts(monkeypatch):
    monkeypatch.setattr(shard, "_facts", lambda: FACTS)


# --- 파일 한 벌 --------------------------------------------------------------------------


class Files:
    """세계, 설정, 정상인 shard 한 벌. shard마다 run 폴더가 따로다.

    `change(세계의 기록)`은 만들기 전에 세계를 고친다. 답은 고친 세계의 질문에만 있다.
    """

    def __init__(self, root: Path, names=MAIN, change: Callable = lambda records: None, **write):
        self.root, self.calibrating = root, names == (CAL,)
        self.records = {name: real_world(name) for name in names}
        for records in self.records.values():
            change(records)
        self.worlds = root / "worlds"
        for name, records in self.records.items():
            (self.worlds / name).mkdir(parents=True)
            files.write_records(self.worlds / name, records)
            files.write_checks(self.worlds / name, {"passed": True, "runnable": True})
        self.text = root / "general_text.jsonl"
        self.text.write_text("a general text\n")
        phase = "calibration" if self.calibrating else "judgement"
        given = {"rehearsal": True, "bases": ["s135"], "k": [1], "phase": phase}
        self.settings = save(
            root / "settings.json", make_settings(self.worlds, self.text, **given)
        )
        self.maker = Maker(self.settings, world=lambda name: copy.deepcopy(self.records[name]))
        self.good: dict[str, Path] = {}
        self._make(None)
        for name in names:
            self._make(name)
            self._make(name, k=1, eta="0.1" if self.calibrating else None, **write)

    def _make(self, world, **options) -> None:
        folder = self.root / "good" / str(len(self.good))
        self.good[self.maker.shard(folder, "s135", world, **options).shard_id] = folder

    def edited(self, folder: Path, changes: dict[str, Callable]) -> list[Path]:
        """`changes`(shard id -> 결과 폴더를 고치는 함수)를 넣은 run 폴더들."""
        found = [good for name, good in self.good.items() if name not in changes]
        for name, change in changes.items():
            one = ids.parse_shard_id(name)
            source = self.good[name] / name / "results"
            eta = None if one.kind != "write" else "0.1"

            def body(results: Path) -> None:
                shutil.copytree(source, results, dirs_exist_ok=True, ignore=SEALED)
                change(results)

            config = self.maker.config("s135", one.world, eta)
            done = shard.run_shard(folder, name, config, body)
            assert done.status == "OK", done.reason
        return [folder, *found] if changes else found

    def argv(self, name: str, found, *more) -> list[str]:
        return [name, "--settings", str(self.settings), "--worlds-dir", str(self.worlds),
                "--general-text", str(self.text), *map(str, more), *map(str, found)]  # fmt: skip

    def judge(self, folder: Path, **changes) -> dict:
        """판정한 칸 하나. 이름은 `text`, `control`, `write`."""
        names = {"text": TEXT, "control": CONTROL, "write": WRITE}
        found = self.edited(folder / "run", {names[k]: v for k, v in changes.items()})
        assert command.main(self.argv("judge", found, "--out", folder / "out")) == 0
        (cell,) = json.loads((folder / "out/result.json").read_bytes())["cells"]
        return cell

    def refused(self, folder: Path, capsys) -> str:
        """판정하지 않고 끝난 명령의 표준 오류."""
        capsys.readouterr()
        argv = self.argv("judge", self.good.values(), "--out", folder / "out")
        assert command.main(argv) != 0
        assert not (folder / "out").exists()
        return capsys.readouterr().err

    def eta(self, folder: Path, capsys, **changes) -> tuple[int, dict]:
        names = {"text": TEXT, "control": CAL_CONTROL, "write": CAL_WRITE}
        found = self.edited(folder / "run", {names[k]: v for k, v in changes.items()})
        capsys.readouterr()
        code = command.main(self.argv("eta", found))
        shown = capsys.readouterr().out
        return code, json.loads(shown) if shown else {}

    def branch(self, place: str, reading: str | None = None, k: int = 1) -> str:
        """조각 id(조각 직후)나, context id와 snapshot(누적)의 가지."""
        if reading is None:
            place, number = ids.parse_piece_id(place)
            reading = f"solo-p{number}"
        return self.maker.branch("s135", k, "0.1", place, reading)


@pytest.fixture(scope="module")
def main(tmp_path_factory) -> Files:
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(shard, "_facts", lambda: FACTS)
        return Files(tmp_path_factory.mktemp("main"))


@pytest.fixture(scope="module")
def heavy(tmp_path_factory) -> Files:
    """가지 하나의 일반 글 비율만 1.48이다. 평균 1.02라 순서 11이다."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(shard, "_facts", lambda: FACTS)
        ratio = {"ratio": lambda piece: 1.48 if piece == HEAVY else 1.0}
        return Files(tmp_path_factory.mktemp("heavy"), **ratio)


@pytest.fixture(scope="module")
def cal(tmp_path_factory) -> Files:
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(shard, "_facts", lambda: FACTS)
        return Files(tmp_path_factory.mktemp("cal"), (CAL,))


def edit(name: str, change: Callable[[list[dict]], list[dict]]) -> Callable[[Path], None]:
    """행 파일 하나를 고치는 함수. 쓰는 쪽의 검사를 거치지 않는다."""

    def apply(results: Path) -> None:
        path = results / name
        found = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        lines = [json.dumps(row, ensure_ascii=False) + "\n" for row in change(found)]
        path.write_text("".join(lines), encoding="utf-8")

    return apply


def metas(change: Callable[[dict], object]) -> Callable[[Path], None]:
    """meta.json마다 `change(meta)`를 부른다. False를 주면 그 가지의 기록을 지운다."""

    def apply(results: Path) -> None:
        for path in sorted((results / "branches").rglob("meta.json")):
            meta = json.loads(path.read_bytes())
            if change(meta) is False:
                path.unlink()
            else:
                save(path, meta)

    return apply


def both(*changes) -> Callable[[Path], None]:
    return lambda results: [change(results) for change in changes] and None


def invalid(cell: dict, *words: str) -> None:
    assert (cell["order"], cell["judgement"]) == (1, "INVALID")
    assert cell["problems"]
    for word in words:
        assert any(word in problem for problem in cell["problems"]), (word, cell["problems"])


def valid(cell: dict, order: int = 10) -> None:
    assert (cell["order"], cell["problems"], cell["pairs"]) == (order, [], 60)


def stopped(found: Files, folder: Path, capsys, name: str, **changes) -> str:
    """고친 shard로 부른 명령(`judge`, `score`, `eta`)이 종료 코드 2이고 산출물이 없다. 표준 오류를 준다."""
    write, control = (CAL_WRITE, CAL_CONTROL) if found.calibrating else (WRITE, CONTROL)
    names = {"text": TEXT, "control": control, "write": write}
    runs_of = found.edited(folder / "run", {names[k]: v for k, v in changes.items()})
    out = folder / "out"
    argv = found.argv(name, runs_of, "--out", out)
    if name == "score":
        argv = ["score", "--worlds-dir", str(found.worlds), "--out", str(out), *map(str, runs_of)]
    capsys.readouterr()
    assert command.main(argv) == 2 and not out.exists()
    shown = capsys.readouterr()
    assert shown.out == ""
    return shown.err


def test_the_unchanged_runs_are_normal(main, heavy, cal, tmp_path, capsys):
    valid(main.judge(tmp_path / "main"))
    cell = heavy.judge(tmp_path / "heavy")
    valid(cell, 11)
    assert cell["ppl"]["mean_ratio"] == pytest.approx(1.02) and cell["ppl"]["averaged"] == 24
    code, shown = cal.eta(tmp_path / "cal", capsys)
    assert code == 3 and shown["bases"]["s135"]["to_run"] == {"1": ["0.01", "1", "10", "100"]}


# --- 일반 글 행의 소속과 수 ------------------------------------------------------------------


@pytest.fixture(scope="module")
def raised(tmp_path_factory) -> Files:
    """쓴 가지 24개의 비율이 모두 1.02다. 빈 가지의 NLL은 0이고 순서 11이다."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(shard, "_facts", lambda: FACTS)
        return Files(tmp_path_factory.mktemp("raised"), ratio=1.02)


@pytest.mark.parametrize("empty", [0.0, float("nan")])
def test_rows_of_a_written_branch_in_the_empty_file(empty, raised, tmp_path):
    """빈 가지의 파일에 쓴 가지의 32행을 더한다. 앞이든 뒤든 같은 까닭으로 INVALID다."""
    valid(raised.judge(tmp_path / "before"), 11)
    more = text_rows(raised.branch(f"{W}/c0/p1"), total_for(1.02))
    own = text_rows(None, empty)
    after = raised.judge(tmp_path / "after", text=edit(GENERAL, lambda rows: own + more))
    first = raised.judge(tmp_path / "first", text=edit(GENERAL, lambda rows: more + own))
    invalid(after, f"{TEXT}: 일반 글: 이 shard의 것이 아닌 {raised.branch(f'{W}/c0/p1')}의 행이 32개")
    assert after["problems"] == first["problems"] and first["order"] == 1
    assert len(after["problems"]) == (1 if empty == 0.0 else 2)


@pytest.mark.parametrize(
    "change, word",
    [
        (lambda rows: rows[:-1], "빈 가지에 32구간이"),
        (lambda rows: [*rows, {**rows[-1], "window": 32}], "빈 가지에 32구간이"),
        (lambda rows: [*rows, rows[5]], "일반 글 행을 읽을 수 없다"),
        (lambda rows: [], "빈 가지의 행이 없다"),
    ],
)
def test_the_empty_branch_has_every_window_once(change, word, main, tmp_path):
    invalid(main.judge(tmp_path, text=edit(GENERAL, change)), word)


def test_a_finished_shard_without_the_file_of_the_empty_branch(main, tmp_path):
    cell = main.judge(tmp_path, text=lambda results: (results / GENERAL).unlink())
    invalid(cell, "빈 가지의 행이 없다")


def written_rows(main: Files, name: str) -> tuple[Callable, str]:
    branch = main.branch(f"{W}/c0/p1")
    foreign = main.branch(f"{W}/c0/p1", k=3)
    return {
        "31 windows": (
            lambda rows: [r for r in rows if (r["branch_id"], r["window"]) != (branch, 31)],
            f"{branch}에 32구간이",
        ),
        "a window twice": (lambda rows: [*rows, rows[0]], "일반 글 행을 읽을 수 없다"),
        "a branch of another k": (
            lambda rows: [*rows, *text_rows(foreign, 0.0)], f"이 shard의 것이 아닌 {foreign}",
        ),
        "the empty branch": (
            lambda rows: [*rows, *text_rows(None, 0.0)], "이 shard의 것이 아닌 빈 가지",
        ),
    }[name]  # fmt: skip


@pytest.mark.parametrize(
    "name", ["31 windows", "a window twice", "a branch of another k", "the empty branch"]
)
def test_the_rows_of_the_written_branches(name, main, tmp_path):
    change, word = written_rows(main, name)
    invalid(main.judge(tmp_path, write=edit(GENERAL, change)), f"{WRITE}: ", word)


def test_a_written_branch_without_any_row_is_not_measured(main, tmp_path):
    branch = main.branch(f"{W}/c0/p1")
    change = edit(GENERAL, lambda rows: [r for r in rows if r["branch_id"] != branch])
    cell = main.judge(tmp_path, write=change)
    valid(cell, 9)
    assert cell["ppl"]["unmeasured"] == [branch]


def test_the_order_of_the_rows_does_not_matter(heavy, tmp_path):
    turned = edit(GENERAL, lambda rows: rows[::-2] + rows[-2::-2])
    cell = heavy.judge(tmp_path / "turned", text=turned, write=turned)
    assert cell == heavy.judge(tmp_path / "same") and cell["order"] == 11


def snapshot(main: Files, context: str, reading: str, **changes) -> Callable[[Path], None]:
    """누적 가지의 meta.json을 더한다."""

    def apply(results: Path) -> None:
        branch = main.branch(context, reading)
        folder = results / "branches" / branch
        folder.mkdir(parents=True)
        save(folder / "meta.json", main.maker.meta("s135", branch, "0.1", **changes))

    return apply


@pytest.mark.parametrize("count, word", [(32, None), (31, "32구간이")])
def test_the_rows_of_a_cumulative_branch(count, word, main, tmp_path):
    more = text_rows(main.branch(f"{W}/c3", "v5"), total_for(1.5))[:count]
    change = both(
        snapshot(main, f"{W}/c3", "v5"), edit(GENERAL, lambda rows: [*rows, *more])
    )  # fmt: skip
    cell = main.judge(tmp_path, write=change)
    if word is None:
        valid(cell)
        assert cell["readings"]["cumulative_text"] == {"branches": 1, "mean_ratio": 1.5}
    else:
        invalid(cell, word)


def test_the_text_of_a_foreign_branch_in_a_write_shard(main, tmp_path):
    foreign = main.branch(f"{W}/c0/p1", k=3)
    change = edit(GENERAL, lambda rows: [*rows, *text_rows(foreign, 0.0)])
    cell = main.judge(tmp_path, write=change)
    assert (cell["order"], cell["problems"]) == (
        1, [f"{WRITE}: 일반 글: 이 shard의 것이 아닌 {foreign}의 행이 32개다"],
    )  # fmt: skip


# --- 그 종류의 shard가 쓰지 않는 기록 -------------------------------------------------------------


def added(name: str, kind: str, found: list[dict]) -> Callable[[Path], None]:
    """그 shard에 없던 기록 파일을 더한다."""

    def apply(results: Path) -> None:
        (results / name).parent.mkdir(exist_ok=True)
        formats.write_rows(results / name, kind, found)

    return apply


def recalled(found: Files, piece: str) -> list[dict]:
    """조각의 재현 두 행(쓰기 전과 뒤)."""
    token = {"start": 0, "end": 3, "logprob": -1.0, "top1": True}
    return [
        formats.recall_row(
            branch_id=found.branch(piece), piece_id=piece, phase=phase, loss=1.0, tokens=[token]
        )
        for phase in ("before", "after")
    ]


def test_an_answer_that_was_moved_to_the_shard_of_the_empty_branch(main, tmp_path):
    """본 판정 답 한 행을 옮기면 쌍 하나가 빠질 뿐 아무 일이 없었다."""
    path = main.good[WRITE] / WRITE / "results" / ANSWERS
    row = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    cell = main.judge(
        tmp_path, write=edit(ANSWERS, lambda rows: rows[1:]), text=added(ANSWERS, "answer", [row])
    )
    assert (cell["order"], cell["problems"]) == (
        1, [f"{TEXT}: 이 종류의 실행 단위가 쓰지 않는 답 행이 1개다"],
    )  # fmt: skip


@pytest.mark.parametrize(
    "part, record, why",
    [
        ("text", "recall", f"{TEXT}: 이 종류의 실행 단위가 쓰지 않는 재현 행이 2개다"),
        ("control", "recall", f"{CONTROL}: 이 종류의 실행 단위가 쓰지 않는 재현 행이 2개다"),
        ("control", "text", f"{CONTROL}: 이 종류의 실행 단위가 쓰지 않는 일반 글 행이 32개다"),
    ],
)
def test_a_record_that_this_kind_of_shard_does_not_write(part, record, why, main, tmp_path):
    piece = f"{W}/c0/p1"
    change = {
        "recall": added("recall.jsonl", "recall", recalled(main, piece)),
        "text": added(GENERAL, "general_text", text_rows(main.branch(piece), 0.0)),
    }[record]
    cell = main.judge(tmp_path, **{part: change})
    assert (cell["order"], cell["problems"]) == (1, [why])


def test_the_recall_of_a_write_shard_is_normal(main, tmp_path):
    valid(main.judge(tmp_path, write=added("recall.jsonl", "recall", recalled(main, HEAVY))))


def test_the_calibration_stops_at_an_answer_in_the_shard_of_the_empty_branch(cal, tmp_path, capsys):
    path = cal.good[CAL_WRITE] / CAL_WRITE / "results" / ANSWERS
    found = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()][:3]
    code, shown = cal.eta(tmp_path, capsys, text=added(ANSWERS, "answer", found))
    assert (code, shown["state"]) == (1, "stopped")
    assert shown["problems"] == [f"{TEXT}: 이 종류의 실행 단위가 쓰지 않는 답 행이 3개다"]


@pytest.mark.parametrize("part", ["text", "write"])
def test_the_calibration_stops_at_rows_of_another_branch(part, cal, tmp_path, capsys):
    foreign = cal.branch(f"{CAL}/c0/p1", k=3)
    change = edit(GENERAL, lambda rows: [*rows, *text_rows(foreign, 0.0)])
    code, shown = cal.eta(tmp_path, capsys, **{part: change})
    assert code == 1 and shown["state"] == "stopped"
    assert f"이 shard의 것이 아닌 {foreign}" in shown["problems"][0]


def test_the_calibration_stops_at_a_window_that_is_missing(cal, tmp_path, capsys):
    code, shown = cal.eta(tmp_path, capsys, write=edit(GENERAL, lambda rows: rows[:-1]))
    assert code == 1 and "32구간이" in shown["problems"][0]


# --- 답 행의 소속 -------------------------------------------------------------------------


def renamed(rows: list[dict], where: Callable[[dict], str | None]) -> list[dict]:
    """`where(row)`가 가지 id를 주는 행의 가지를 바꾼다."""
    return [{**row, "branch_id": where(row) or row["branch_id"]} for row in rows]


def piece_of(row: dict, world: dict = {}) -> str:
    """질문의 조각 id."""
    if not world:
        questions = real_world(W)["questions.jsonl"]
        world.update({q["question_id"]: q["pieces"]["solo"][0] for q in questions
                      if "solo" in q["pieces"]})  # fmt: skip
    return world[row["question_id"]]


def test_answers_of_another_k_in_the_control_shard(main, tmp_path):
    """k = 1의 write와 wrong을 비우고, 같은 답을 k = 3의 가지로 적어 대조 shard에 넣는다."""
    path = main.good[WRITE] / WRITE / "results" / ANSWERS
    moved = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    for row in moved:
        row["branch_id"] = row["branch_id"].replace("/k1/", "/k3/")
    cell = main.judge(
        tmp_path,
        write=edit(ANSWERS, lambda rows: []),
        control=edit(ANSWERS, lambda rows: [*rows, *moved]),
    )
    invalid(cell, f"{CONTROL}: 이 shard의 조건이 아닌 write 답: 800행", "wrong 답: 800행")


@pytest.mark.parametrize("condition", ["base", "ctx"])
def test_an_answer_of_the_control_in_a_write_shard(condition, main, tmp_path):
    path = main.good[CONTROL] / CONTROL / "results" / ANSWERS
    found = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    row = next(row for row in found if row["condition"] == condition)
    cell = main.judge(tmp_path, write=edit(ANSWERS, lambda rows: [*rows, row]))
    invalid(cell, f"{WRITE}: 이 shard의 조건이 아닌 {condition} 답: 1행")


def swapped(main: Files, name: str) -> tuple[Callable, int]:
    """(행마다 바꿀 가지, 행의 수)."""
    first, neighbour = f"{W}/c0/p1", f"{W}/c4/p1"
    return {
        # 조각 c0/p1의 write 20행에 같은 context의 다른 조각의 가지를 적는다
        "write, another piece": (
            lambda r: main.branch(f"{W}/c0/p2")
            if (piece_of(r), r["condition"]) == (first, "write") else None, 20,
        ),
        "write, another k": (
            lambda r: main.branch(first, k=3)
            if (piece_of(r), r["condition"]) == (first, "write") else None, 20,
        ),
        # c0/p1의 틀린 조각은 이웃 c4/p1이다. c1은 이웃이 아니다
        "wrong, not the neighbour": (
            lambda r: main.branch(f"{W}/c1/p1")
            if (piece_of(r), r["condition"]) == (first, "wrong") else None, 20,
        ),
        "wrong, another piece of the neighbour": (
            lambda r: main.branch(f"{W}/c4/p2")
            if (piece_of(r), r["condition"]) == (first, "wrong") else None, 20,
        ),
        # 이웃의 이웃끼리 틀린 가지를 맞바꾼다: c0은 c5의 것, c1은 c4의 것
        "wrong, two contexts swapped": (
            lambda r: {first: main.branch(f"{W}/c5/p1"), f"{W}/c1/p1": main.branch(neighbour)}.get(
                piece_of(r)) if r["condition"] == "wrong" else None, 40,
        ),
    }[name]  # fmt: skip


@pytest.mark.parametrize(
    "name",
    [
        "write, another piece",
        "write, another k",
        "wrong, not the neighbour",
        "wrong, another piece of the neighbour",
        "wrong, two contexts swapped",
    ],
)
def test_the_branch_of_an_answer_is_the_one_of_its_question(name, main, tmp_path, capsys):
    where, count = swapped(main, name)
    change = edit(ANSWERS, lambda rows: renamed(rows, where))
    cell = main.judge(tmp_path, write=change)
    invalid(cell, f"{WRITE}: ", "답인데 가지가")
    assert sum(int(p.rpartition(": ")[2][:-1]) for p in cell["problems"]) == count

    # 표지를 적는 명령도 같은 것을 보고, 어긋나면 적지 않는다.
    out = tmp_path / "scores.jsonl"
    argv = ["score", "--worlds-dir", main.worlds, "--out", out, tmp_path / "run"]
    capsys.readouterr()
    assert command.main(list(map(str, argv))) == 2
    assert "답인데 가지가" in capsys.readouterr().err and not out.exists()


def cumulative(main: Files, branches: dict[str, str], *, skipped=False) -> list[dict]:
    """c0의 누적 v5 질문 하나를 `branches`(조건 -> 가지)로 답한 행."""
    question = next(q["question_id"] for q in real_world(W)["questions.jsonl"]
                    if q["question_id"].startswith(f"{W}/c0/") and "v5" in q["pieces"])  # fmt: skip
    found = []
    for condition, branch in branches.items():
        given = {"question_id": question, "reading": "v5", "condition": condition,
                 "branch_id": branch}  # fmt: skip
        found.append(
            formats.skipped_answer_row(**given) if skipped
            else formats.answer_row(
                **given, output="nothing", output_token_ids=[1], stop_reason="eos",
                first_logits_finite=True, value_logprobs=FLAT,
            )
        )  # fmt: skip
    return found


@pytest.mark.parametrize("skipped", [False, True])
@pytest.mark.parametrize(
    "condition, context, k, normal",
    [
        ("write", 0, 1, True),
        ("write", 0, 3, False),
        ("wrong", 4, 1, True),
        ("wrong", 1, 1, False),  # 이웃이 아닌 context의 v5
    ],
)
def test_the_branch_of_a_cumulative_answer(condition, context, k, normal, skipped, main, tmp_path):
    """생성하지 않았다고 적은 행도 견준다."""
    branch = main.branch(f"{W}/c{context}", "v5", k=k)
    more = cumulative(main, {condition: branch}, skipped=skipped)
    snapshots = [snapshot(main, f"{W}/c{c}", "v5", diverged=skipped,
                          restore_check=SKIPPED if skipped else PASSED)
                 for c in (0, 1, 4)]  # fmt: skip
    cell = main.judge(
        tmp_path, write=both(*snapshots, edit(ANSWERS, lambda rows: [*rows, *more]))
    )  # fmt: skip
    if normal:
        valid(cell)
    else:
        invalid(cell, f"의 {condition} 답인데 가지가 {branch}인 것: 1행")
        assert len(cell["problems"]) == 1


def test_the_calibration_stops_at_an_answer_of_another_branch(cal, tmp_path, capsys):
    branch = cal.branch(f"{CAL}/c0/p2")
    change = edit(
        ANSWERS,
        lambda rows: [
            {**row, "branch_id": branch} if row["branch_id"] == cal.branch(f"{CAL}/c0/p1") else row
            for row in rows
        ],
    )
    code, shown = cal.eta(tmp_path, capsys, write=change)
    assert code == 1 and "답인데 가지가" in shown["problems"][0]


# --- 그 세계가 묻지 않는 답 -------------------------------------------------------------------


def foreign_row(found: Files, world: str, condition: str = "write") -> dict:
    """`world`의 c0/p1의 첫 본 판정 질문에, 그 세계의 가지로 답한 행. 행 안에서는 서로 맞는다."""
    question = f"{world}/c0/e00/cloak/diff"
    piece = {"write": f"{world}/c0/p1", "wrong": f"{world}/c4/p1"}.get(condition)
    return plain_row(found, question, "solo", condition, piece, "nothing to say")


def later_hop2(world: str) -> str:
    """c0의 2-hop 질문 가운데 조각 직후에는 묻지 않는 첫 질문(조각마다 두 사람만 조각 직후에도 묻는다)."""
    return next(
        row["question_id"] for row in real_world(world)["questions.jsonl"]
        if row["question_id"].startswith(f"{world}/c0/") and row["question_id"].endswith("/hop2")
        and "solo" not in row["pieces"]
    )  # fmt: skip


@pytest.mark.parametrize("name", ["judge", "score"])
@pytest.mark.parametrize("part, condition", [
    ("write", "write"), ("write", "wrong"), ("write", "ctx"), ("control", "ctx"),
    ("control", "base"), ("control", "write"),
])  # fmt: skip
def test_an_answer_of_another_world_is_not_judged(part, condition, name, main, tmp_path, capsys):
    """다른 판정 세계의 질문이다. 행의 가지와 조건이 무엇이든 같은 길로 멈춘다."""
    row = foreign_row(main, MAIN[1], condition)
    error = stopped(main, tmp_path, capsys, name, **{part: appended(row)})
    where = {"write": WRITE, "control": CONTROL}[part]
    assert error == (
        f"RunError: {where}: {MAIN[1]}/c0/e00/cloak/diff is not asked in solo of {W}\n"
    )


@pytest.mark.parametrize("name", ["judge", "score"])
@pytest.mark.parametrize("k", [1, 3])
def test_a_question_in_a_reading_that_is_not_asked(k, name, main, tmp_path, capsys):
    """k가 1이면 자기 가지로 적은 행이고, 3이면 이 칸에 없는 가지로 적은 행이다."""
    question = later_hop2(W)
    row = plain_row(main, question, "solo", "write", f"{W}/c0/p1", "nothing to say")
    row["branch_id"] = main.branch(f"{W}/c0/p1", k=k)
    error = stopped(main, tmp_path, capsys, name, write=appended(row))
    assert f"{question} is not asked in solo of {W}" in error


@pytest.fixture(scope="module")
def chosen(tmp_path_factory) -> Files:
    """η를 다 돈 보정. 0.1이 가장 많이 맞혀 고르기가 끝난다."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(shard, "_facts", lambda: FACTS)
        found = Files(tmp_path_factory.mktemp("chosen"), (CAL,))
        for eta in ("0.01", "1", "10", "100", "0.03", "0.3"):
            found._make(CAL, k=1, eta=eta, counts=(4, 32, 20, 4))
        return found


def test_the_whole_calibration_chooses(chosen, tmp_path, capsys):
    out = tmp_path / "calibration.json"
    capsys.readouterr()
    assert command.main(chosen.argv("eta", chosen.good.values(), "--out", out)) == 0
    assert json.loads(capsys.readouterr().out)["bases"]["s135"]["eta"] == {"1": "0.1"}
    assert out.is_file()


@pytest.mark.parametrize("own", [True, False])
def test_the_calibration_stops_at_an_answer_that_is_not_asked(own, chosen, tmp_path, capsys):
    """판정 세계의 질문에 그 세계의 가지로 답한 행과, 조각 직후에 묻지 않는 질문에 자기 가지로 답한 행."""
    row = foreign_row(chosen, W)
    if own:
        row = plain_row(chosen, later_hop2(CAL), "solo", "write", f"{CAL}/c0/p1", "nothing to say")
    error = stopped(chosen, tmp_path, capsys, "eta", write=appended(row))
    assert f"{row['question_id']} is not asked in solo of {CAL}" in error


def test_a_wrong_answer_in_the_calibration(chosen, tmp_path, capsys):
    """보정에서는 `wrong`을 돌리지 않는다. 질문의 조각은 c0/p3이고, 이웃의 같은 번호 조각 c1/p3의
    가지로 답한 행이라 소속은 맞다."""
    question = f"{CAL}/c0/e00/cloak/diff"
    row = plain_row(chosen, question, "solo", "wrong", f"{CAL}/c1/p3", "nothing to say")
    found = chosen.edited(tmp_path / "run", {CAL_WRITE: appended(row)})
    out = tmp_path / "calibration.json"
    capsys.readouterr()
    assert command.main(chosen.argv("eta", found, "--out", out)) == 1 and not out.exists()
    shown = json.loads(capsys.readouterr().out)
    assert shown["state"] == "stopped"
    assert shown["problems"] == [f"{CAL_WRITE}: 이 shard의 조건이 아닌 wrong 답: 1행"]


# --- 가지의 기록 --------------------------------------------------------------------------


NO_HASH = {"eta": 0.1}  # 여덟 키가 아니라 hash를 낼 수 없다
PIECES, BODY = "가지가 쓴 조각이 가지의 id와 다르다", "가지의 쓰기 설정의 본문이 그 hash와 다르다"


@pytest.mark.parametrize(
    "change, why",
    [
        (lambda meta: meta.update(source_root_ids=[f"{W}/c0/p2"]), PIECES),
        (lambda meta: meta.update(source_root_ids=[]), PIECES),
        (lambda meta: meta.pop("source_root_ids") and None, PIECES),
        (lambda meta: meta["write_settings"].update(norm_clip=2.0), BODY),
        (lambda meta: meta.update(write_settings=NO_HASH), BODY),
        (lambda meta: meta.update(write_settings=None), BODY),
        (lambda meta: meta.pop("write_settings") and None, BODY),
    ],
)
def test_what_was_written_into_a_solo_branch(change, why, main, tmp_path):
    branch = main.branch(f"{W}/c0/p1")

    def one(meta):
        if meta["branch_id"] == branch:
            change(meta)

    cell = main.judge(tmp_path, write=metas(one))
    assert (cell["order"], cell["problems"]) == (1, [f"{WRITE}: {branch}: {why}"])


@pytest.mark.parametrize(
    "reading, written, normal",
    [
        ("v3", ["p1", "p2", "p3"], True),
        ("v3", ["p1", "p2"], False),
        ("v3", ["p2", "p1", "p3"], False),  # 차례가 다르다
        ("v6", ["p1", "p2", "p3", "p4", "p5", "r1"], True),
        ("v6", ["p1", "p2", "p3", "p4", "p5"], False),
    ],
)
def test_what_was_written_into_a_snapshot(reading, written, normal, main, tmp_path):
    pieces = [f"{W}/c0/{name}" for name in written]
    cell = main.judge(tmp_path, write=snapshot(main, f"{W}/c0", reading, source_root_ids=pieces))
    if normal:
        valid(cell)
    else:
        why = f"{WRITE}: {main.branch(f'{W}/c0', reading)}: {PIECES}"
        assert (cell["order"], cell["problems"]) == (1, [why])


def test_the_record_of_a_branch_of_another_world(main, tmp_path):
    """이 세계의 plan.json에는 그 가지가 쓸 조각이 없다. 빈 목록이 적혀 있어도 맞는 것이 아니다."""
    change = snapshot(main, f"{MAIN[1]}/c0", "v1", source_root_ids=[])
    cell = main.judge(tmp_path, write=change)
    why = f"{WRITE}: {main.branch(f'{MAIN[1]}/c0', 'v1')}: {PIECES}"
    assert (cell["order"], cell["problems"]) == (1, [why])


def test_the_calibration_stops_at_a_branch_of_another_piece(cal, tmp_path, capsys):
    branch = cal.branch(f"{CAL}/c0/p1")

    def one(meta):
        if meta["branch_id"] == branch:
            meta["source_root_ids"] = [f"{CAL}/c0/p2"]

    code, shown = cal.eta(tmp_path, capsys, write=metas(one))
    assert (code, shown["problems"]) == (1, [f"{CAL_WRITE}: {branch}: {PIECES}"])


@pytest.mark.parametrize("value", [None, "false", "true", 0, 1, "missing"])
@pytest.mark.parametrize("every", [True, False])
def test_the_divergence_of_a_branch_is_true_or_false(value, every, heavy, tmp_path):
    """적은 값이 참도 거짓도 아니면 발산이 없는 것으로도, 있는 것으로도 읽지 않는다."""
    target = heavy.branch(HEAVY)

    def change(meta):
        if every or meta["branch_id"] == target:
            meta["diverged"] = value
            if value == "missing":
                del meta["diverged"]

    cell = heavy.judge(tmp_path, write=metas(change))
    invalid(cell, f"{WRITE}: {target}: meta.json의 diverged가")
    assert len(cell["problems"]) == (40 if every else 1)


def without(branch: str) -> Callable[[Path], None]:
    return metas(lambda meta: meta["branch_id"] != branch)


def rows_without(name: str, *branches: str) -> Callable[[Path], None]:
    return edit(name, lambda rows: [r for r in rows if r["branch_id"] not in branches])


def test_a_branch_with_answers_and_no_record(heavy, tmp_path):
    """비율이 1.48인 가지의 기록만 지우면 「보지 못한 가지」가 되어 평균에서 빠졌다."""
    branch = heavy.branch(HEAVY)
    for name, change in (
        ("all", without(branch)),
        ("text", both(without(branch), rows_without(ANSWERS, branch))),
        ("answers", both(without(branch), rows_without(GENERAL, branch))),
    ):
        cell = heavy.judge(tmp_path / name, write=change)
        invalid(cell, f"{WRITE}: {branch}: 답이나 일반 글 행이 있는데 meta.json이 없다")
        assert len(cell["problems"]) == 1


def test_a_branch_with_nothing_is_not_seen(main, tmp_path):
    branch = main.branch(f"{W}/c0/p1")
    change = both(without(branch), rows_without(ANSWERS, branch), rows_without(GENERAL, branch))
    cell = main.judge(tmp_path, write=change)
    assert cell["problems"] == [] and cell["order"] == 10 and cell["pairs"] == 59
    # c0/p1의 가지는 없고, c4/p1은 그 가지로 답해야 하는 틀린 조각의 답이 없어 유효하지 않다.
    assert branch in cell["branches"]["unseen_ids"] and cell["branches"]["diverged"] == 0


def dead_solo(main: Files, branch: str) -> Callable[[Path], None]:
    """조각 직후 가지 하나의 답을 모두 「생성하지 않음」으로, 일반 글은 없는 것으로 바꾼다."""

    def change(rows):
        return [
            formats.skipped_answer_row(
                **{name: r[name] for name in ("question_id", "reading", "condition", "branch_id")}
            ) if r["branch_id"] == branch else r
            for r in rows
        ]  # fmt: skip

    return both(edit(ANSWERS, change), rows_without(GENERAL, branch))


def test_a_solo_branch_that_diverged_has_its_record(main, tmp_path):
    branch = main.branch(f"{W}/c0/p1")

    def diverged(meta):
        if meta["branch_id"] == branch:
            meta |= {"diverged": True, "restore_check": SKIPPED}

    cell = main.judge(tmp_path / "with", write=both(dead_solo(main, branch), metas(diverged)))
    assert cell["problems"] == [] and cell["branches"]["diverged_ids"] == [branch]
    assert cell["ppl"]["left_out"]["diverged"] == [branch] and cell["pairs"] == 60
    cell = main.judge(tmp_path / "without", write=both(dead_solo(main, branch), without(branch)))
    invalid(cell, f"{branch}: 답이나 일반 글 행이 있는데 meta.json이 없다")


@pytest.mark.parametrize(
    "third, skipped, normal",
    [
        ({"diverged": True, "restore_check": SKIPPED}, True, True),
        ({"diverged": False}, True, False),  # 앞 snapshot 가운데 발산한 것이 없다
        ({"diverged": True, "restore_check": SKIPPED}, False, False),  # 만들지 않은 가지의 답
        ({"diverged": True, "restore_check": PASSED, "context": 1}, True, False),
    ],
)
def test_the_snapshots_after_a_diverged_one_have_no_record(third, skipped, normal, main, tmp_path):
    """c0의 누적이 v3에서 발산하면 v4 ~ v6은 만들지 않고 질문은 「생성하지 않음」으로 적는다."""
    third = dict(third)
    diverged_in = f"{W}/c{third.pop('context', 0)}"
    more = cumulative(main, {"write": main.branch(f"{W}/c0", "v5")}, skipped=skipped)
    change = both(
        *(snapshot(main, f"{W}/c{c}", f"v{n}") for c in (0, 1) for n in (1, 2)),
        snapshot(main, diverged_in, "v3", **third),
        edit(ANSWERS, lambda rows: [*rows, *more]),
    )
    cell = main.judge(tmp_path, write=change)
    if normal:
        valid(cell)
    else:
        invalid(cell, f"{main.branch(f'{W}/c0', 'v5')}: 답이나 일반 글 행이 있는데 meta.json이")
        assert len(cell["problems"]) == 1


def disagreeing(found: Files, world: str, case: str) -> tuple[Callable, str, str]:
    """c0/p1의 가지의 `diverged`와 행을 하나만 어긋나게 고치는 함수. (함수, 가지 id, 문제의 글)."""
    piece = f"{world}/c0/p1"
    branch = found.branch(piece)
    dead = both(dead_solo(found, branch), diverged_at(branch))

    def one(condition: str, generated: bool) -> Callable[[Path], None]:
        """그 가지로 답한 행 가운데 첫 행 하나를 생성한 것이나 생성하지 않은 것으로 바꾼다."""

        def change(rows):
            at = next(
                n for n, r in enumerate(rows)
                if (r["branch_id"], r["condition"]) == (branch, condition)
            )  # fmt: skip
            question = rows[at]["question_id"]
            rows[at] = (
                plain_row(found, question, "solo", condition, piece, "nothing to say")
                if generated
                else formats.skipped_answer_row(
                    question_id=question, reading="solo", condition=condition, branch_id=branch
                )
            )
            return rows

        return edit(ANSWERS, change)

    def another_question(rows):
        """그 가지가 읽을 것이 아닌 질문의 행. 소속의 대조에서 빠져도 이 대조는 본다."""
        question = next(r["question_id"] for r in rows if r["branch_id"] != branch)
        kept = [r for r in rows if (r["question_id"], r["condition"]) != (question, "write")]
        return [*kept, plain_row(found, question, "solo", "write", piece, "nothing to say")]

    text = edit(GENERAL, lambda rows: [*rows, *text_rows(branch, total_for(1.0))])
    generated = f"{branch}: meta.json은 발산했다고 적었는데 그 가지로 생성한 행이 있다"
    skipped = f"{branch}: meta.json은 발산하지 않았다고 적었는데 「생성하지 않음」 답이 있다"
    change, what = {
        "a write": (both(dead, one("write", True)), f"{generated}(답 1개, 일반 글 0개)"),
        "a wrong": (both(dead, one("wrong", True)), f"{generated}(답 1개, 일반 글 0개)"),
        "another question": (
            both(dead, edit(ANSWERS, another_question)), f"{generated}(답 1개, 일반 글 0개)",
        ),
        "the text": (both(dead, text), f"{generated}(답 0개, 일반 글 32개)"),
        "a skipped write": (one("write", False), f"{skipped}(1개)"),
        "a skipped wrong": (one("wrong", False), f"{skipped}(1개)"),
    }[case]  # fmt: skip
    return change, branch, what


@pytest.mark.parametrize(
    "case",
    ["a write", "a wrong", "another question", "the text", "a skipped write", "a skipped wrong"],
)
def test_the_rows_of_a_branch_agree_with_its_record(case, main, tmp_path):
    """발산한 가지로는 묻지도 재지도 않고, 발산하지 않은 가지의 질문은 모두 생성한다(3절의 순서 1)."""
    change, branch, what = disagreeing(main, W, case)
    cell = main.judge(tmp_path, write=change)
    invalid(cell, what)
    assert f"{WRITE}: {what}" in cell["problems"]
    assert len(cell["problems"]) == (2 if case == "another question" else 1)
    assert branch in what


@pytest.mark.parametrize("case", ["a write", "the text", "a skipped write"])
def test_the_calibration_stops_at_rows_that_do_not_agree_with_the_record(
    case, cal, tmp_path, capsys
):
    change, _, what = disagreeing(cal, CAL, case)
    code, shown = cal.eta(tmp_path / "wrong", capsys, write=change)
    assert (code, shown["state"]) == (1, "stopped") and "bases" not in shown
    assert shown["problems"] == [f"{CAL_WRITE}: {what}"]
    # 발산한 가지가 있어도 행이 기록과 맞으면 멈추지 않는다.
    branch = cal.branch(f"{CAL}/c0/p1")
    agreed = both(dead_solo(cal, branch), diverged_at(branch))
    assert cal.eta(tmp_path / "agreed", capsys, write=agreed)[0] == 3


@pytest.mark.parametrize("missing", [False, True])
@pytest.mark.parametrize("n, stored", [(c, True) for c in range(8)] + [(8, False)])
def test_a_stored_branch_has_its_restore_check(n, stored, missing, main, tmp_path):
    """조각 직후에서 저장하는 것은 c0/p1, c1/p2, c2/p3, c3/p4, c4/p5, c5/p1, c6/p2, c7/p3이다.

    저장하지 않는 가지는 null이다. key 자체가 없는 것은 어느 가지에서도 정상이 아니다.
    """
    solo = ["c0/p1", "c1/p2", "c2/p3", "c3/p4", "c4/p5", "c5/p1", "c6/p2", "c7/p3", "c7/p4"]
    branch = main.branch(f"{W}/{solo[n]}")

    def change(meta):
        if meta["branch_id"] == branch:
            meta["restore_check"] = None
            if missing:
                del meta["restore_check"]

    cell = main.judge(tmp_path, write=metas(change))
    if stored or missing:
        invalid(cell, f"{branch}: 복원 검사의 기록이 없다")
        assert len(cell["problems"]) == 1
    else:
        valid(cell)


@pytest.mark.parametrize("reading", ["v1", "v2", "v3", "v4", "v5", "v6"])
def test_every_snapshot_is_stored(reading, main, tmp_path):
    cell = main.judge(
        tmp_path, write=snapshot(main, f"{W}/c0", reading, restore_check=None)
    )  # fmt: skip
    invalid(cell, f"{main.branch(f'{W}/c0', reading)}: 복원 검사의 기록이 없다")


def test_the_branches_of_the_calibration_are_not_stored(cal, tmp_path, capsys):
    def check(meta):
        assert meta["restore_check"] is None

    assert cal.eta(tmp_path / "null", capsys, write=metas(check))[0] == 3
    change = metas(lambda meta: meta.update(diverged=None))
    code, shown = cal.eta(tmp_path / "diverged", capsys, write=change)
    assert code == 1 and "diverged가 참도 거짓도 아니다" in shown["problems"][0]


# --- 세계의 구성 --------------------------------------------------------------------------


def drop_questions(records: dict, gone: Callable[[str], bool]) -> None:
    for name in ("questions.jsonl", "oracle.jsonl"):
        records[name] = [row for row in records[name] if not gone(row["question_id"])]


def drop_main(pieces: Callable[[str], bool]) -> Callable[[dict], None]:
    """고른 조각의 본 판정 질문을 정답과 함께 지운다."""

    def change(records: dict) -> None:
        gone = {
            row["question_id"] for row in records["questions.jsonl"]
            if row["question_id"].endswith("/diff") and pieces(row["pieces"]["solo"][0])
        }  # fmt: skip
        drop_questions(records, gone.__contains__)

    return change


def test_a_world_without_the_main_questions_of_seven_pieces_is_not_judged(tmp_path, capsys):
    """남은 2,260문항으로 쌍 60개를 채운 것으로 보였다."""
    seven = {f"{W}/c0/p{n}" for n in range(1, 6)} | {f"{W}/c1/p1", f"{W}/c1/p2"}
    found = Files(tmp_path / "files", change=drop_main(seven.__contains__))
    error = found.refused(tmp_path, capsys)
    assert f"세계 {W}: " in error and "solo의 diff 질문이 660개다. 등록한 수는 800개다" in error
    assert f"{W}/c1/p2 0개" in error and f"{W}/c1/p3" not in error


def test_worlds_without_any_main_question_are_not_judged(tmp_path, capsys):
    error = Files(tmp_path / "files", change=drop_main(lambda piece: True)).refused(
        tmp_path, capsys
    )
    assert f"세계 {W}: " in error and "solo의 diff 질문이 0개다. 등록한 수는 800개다" in error


@pytest.mark.parametrize("pieces", [lambda piece: True, lambda piece: piece.endswith("/c0/p1")])
def test_a_calibration_world_without_main_questions_gives_no_candidate(pieces, tmp_path, capsys):
    found = Files(tmp_path / "files", (CAL,), change=drop_main(pieces))
    out = tmp_path / "calibration.json"
    capsys.readouterr()
    assert command.main(found.argv("eta", found.good.values(), "--out", out)) == 2
    shown = capsys.readouterr()
    assert shown.out == "" and not out.exists()
    assert f"세계 {CAL}: " in shown.err and "등록한 수는 200개다" in shown.err


def loaded(records: dict, folder: Path) -> dict:
    """세계를 적고 판정하는 쪽의 길로 읽는다."""
    name = records["plan.json"]["world_id"]
    (folder / name).mkdir()
    files.write_records(folder / name, records)
    return runs.load_worlds([name], folder)


# 손으로 적은 수(toy_world_spec.md 4, 6, 8절): 판독과 종류 -> (판정 세계, 보정 세계)
NUMBERS = {
    ("solo", "diff"): (800, 200), ("v5", "diff"): (800, 200), ("solo", "same"): (800, 200),
    ("v5", "hop2"): (200, 50), ("solo", "hop2"): (80, 20),
    ("v6", "revise"): (80, 20), ("v6", "keep"): (80, 20),
}  # fmt: skip


@pytest.mark.parametrize("name, place", [*((name, 0) for name in (*MAIN, *REPEATED)), (CAL, 1)])
def test_the_generated_worlds_have_the_registered_composition(name, place, tmp_path):
    world = loaded(real_world(name), tmp_path)[name]
    assert {key: len(found) for key, found in world.asked.items()} == {
        key: numbers[place] for key, numbers in NUMBERS.items()
    }
    assert len(world.contexts) == (8, 2)[place] and len(world.main) == (40, 10)[place]
    assert len(world.texts) == (48, 12)[place]


@pytest.mark.parametrize("name", [W, CAL])
@pytest.mark.parametrize("kind", ["diff", "same", "hop2", "revise", "keep"])
def test_one_missing_question_is_enough(kind, name, tmp_path):
    records = real_world(name)
    gone = next(r["question_id"] for r in records["questions.jsonl"]
                if r["question_id"].endswith(kind) and "solo" not in r["pieces"]
                or kind in ("diff", "same") and r["question_id"].endswith(kind))  # fmt: skip
    drop_questions(records, gone.__eq__)
    with pytest.raises(runs.RunError, match=f"세계 {name}: .*{kind} 질문이"):
        loaded(records, tmp_path)


def test_a_moved_question_is_seen_though_the_total_is_the_same(tmp_path):
    """조각 직후의 2-hop 질문 하나를 같은 context의 다른 조각에 묻는다. 모두 80개인 것은 같다."""
    records = real_world(W)
    row = next(r for r in records["questions.jsonl"]
               if r["question_id"].endswith("hop2")
               and r["pieces"].get("solo") == [f"{W}/c0/p1"])  # fmt: skip
    row["pieces"]["solo"] = [f"{W}/c0/p2"]
    with pytest.raises(runs.RunError, match="solo의 hop2 질문이 80개다. .*c0/p1 1개.*c0/p2 3개"):
        loaded(records, tmp_path)


def corrected(records: dict) -> None:
    """c0에서 누적으로만 묻는 2-hop 두 문항을 정정 조각의 직후에도 묻는다."""
    if records["plan.json"]["world_id"] != W:
        return
    apart = [
        row for row in records["questions.jsonl"]
        if row["question_id"].startswith(f"{W}/c0/") and row["question_id"].endswith("/hop2")
        and set(row["pieces"]) == {"v5"}
    ]  # fmt: skip
    oracle = {row["question_id"]: row for row in records["oracle.jsonl"]}
    for row in apart[:2]:
        row["pieces"]["solo"] = [f"{W}/c0/r1"]
        oracle[row["question_id"]].setdefault("piece-rule", None)


def test_questions_in_a_place_that_is_not_registered_are_not_judged(tmp_path, capsys):
    """그 자리의 질문도 다른 자리처럼 두 개라, 등록한 자리의 수만 보면 걸리지 않았다."""
    error = Files(tmp_path / "files", change=corrected).refused(tmp_path, capsys)
    assert error == (
        f"RunError: 세계 {W}: solo의 hop2 질문이 82개다. 등록한 수는 80개다"
        f"(등록하지 않은 자리: {W}/c0/r1 2개)\n"
    )


def test_one_question_more_in_a_registered_place_is_not_judged(tmp_path):
    """누적으로만 묻는 2-hop 하나를 조각 1의 직후에도 묻는다. 자리의 집합은 등록한 것과 같다."""
    records = real_world(W)
    row = next(
        row for row in records["questions.jsonl"]
        if row["question_id"].startswith(f"{W}/c0/") and row["question_id"].endswith("/hop2")
        and set(row["pieces"]) == {"v5"}
    )  # fmt: skip
    row["pieces"]["solo"] = [f"{W}/c0/p1"]
    oracle = {row["question_id"]: row for row in records["oracle.jsonl"]}
    oracle[row["question_id"]].setdefault("piece-rule", None)
    with pytest.raises(runs.RunError) as error:
        loaded(records, tmp_path)
    assert str(error.value) == (
        f"세계 {W}: solo의 hop2 질문이 81개다. 등록한 수는 80개다"
        f"(한 곳에 2개가 아닌 것: {W}/c0/p1 3개)"
    )


def test_a_bundle_of_four(tmp_path):
    """두 조각의 관계가 다른 질문 하나씩을 맞바꾼다. 조각마다 20개인 것은 같다."""
    records = real_world(W)
    one, two = f"{W}/c0/p1", f"{W}/c0/p2"
    oracle = {row["question_id"]: row for row in records["oracle.jsonl"]}

    def first(piece, relation):
        return next(r for r in records["questions.jsonl"]
                    if r["pieces"].get("solo") == [piece]
                    and r["question_id"].endswith(f"/{relation}/diff"))  # fmt: skip

    moved = [(first(one, "work"), two, "work"), (first(two, "lamp"), one, "lamp")]
    for row, piece, relation in moved:
        row["pieces"]["solo"] = [piece]
        oracle[row["question_id"]]["bundle_id"] = f"{piece}/{relation}"
    with pytest.raises(runs.RunError) as error:
        loaded(records, tmp_path)
    assert f"묶음 {one}/work의 질문이 4개다. 등록한 수는 5개다" in str(error.value)
    assert f"묶음 {two}/work의 질문이 6개다" in str(error.value)
    assert "질문이 800개다" not in str(error.value)


def test_a_question_without_its_answer_is_refused(tmp_path):
    records = real_world(W)
    records["oracle.jsonl"].pop()
    with pytest.raises(ValueError, match=f"{W}: the questions and the oracle do not match"):
        loaded(records, tmp_path)


@pytest.mark.parametrize(
    "change, numbers",
    [
        ("a piece without its text", (47, 48)),
        ("a piece that is not in the plan", (48, 47)),
        ("two contexts", (12, 12)),
    ],
)
def test_a_world_without_all_its_pieces_is_refused(change, numbers, tmp_path):
    if change == "two contexts":
        from tests.p1.test_runner_files import reduce

        records = reduce(W, (0, 4))
    else:
        records = real_world(W)
        if change == "a piece without its text":
            records["pieces.jsonl"].pop()
        else:
            assert records["plan.json"]["context_pieces"][f"{W}/c0"].pop() == f"{W}/c0/r1"
    why = "세계 {}: 조각이 pieces.jsonl에 {}개, plan.json에 {}개다. .*모두 48개다"
    with pytest.raises(runs.RunError, match=why.format(W, *numbers)):
        loaded(records, tmp_path)


def test_a_piece_without_questions_is_not_valid():
    records = real_world(W)
    drop_main(lambda piece: piece == f"{W}/c0/p1")(records)
    seen = observe_world(Cell("s135", 1), WorldInput(score.World(records), 0, "0" * 64))
    assert seen.pieces[f"{W}/c0/p1"].valid is False and seen.valid_pairs == []


# --- 일반 글을 잴 조각 ----------------------------------------------------------------------

# 손으로 적은 등록: 판정 세계는 context c의 조각 (c mod 5) + 1, 보정 세계는 c0의 1과 3, c1의 2와 4
MEASURED = {
    W: ["c0/p1", "c1/p2", "c2/p3", "c3/p4", "c4/p5", "c5/p1", "c6/p2", "c7/p3"],
    CAL: ["c0/p1", "c0/p3", "c1/p2", "c1/p4"],
}


@pytest.mark.parametrize("name", [*MAIN, CAL])
def test_the_registered_pieces_are_those_of_the_generator(name):
    listed = {f"{name}/{piece}" for piece in MEASURED[CAL if name == CAL else W]}
    split = ids.parse_world_id(name).split
    assert {f"{name}/c{c}/p{n}" for c, n in eta.TEXT_PIECES[split]} == listed
    assert set(real_world(name)["plan.json"]["general_text_pieces"]) == listed


def planned(name: str, change: Callable[[list[str]], None]) -> Callable[[dict], None]:
    def apply(records: dict) -> None:
        if records["plan.json"]["world_id"] == name:
            change(records["plan.json"]["general_text_pieces"])

    return apply


def listed(world: str, missing: list[str], extra: list[str]) -> str:
    return (
        f"세계 {world}: plan.json의 일반 글을 잴 조각이 등록한 것과 다르다"
        f"(빠진 것 {missing}, 더 있는 것 {extra})"
    )


def _renumber(pieces: list[str]) -> None:
    pieces[pieces.index(HEAVY)] = f"{W}/c2/p4"


@pytest.mark.parametrize(
    "change, missing, extra",
    [
        (lambda pieces: pieces.remove(HEAVY), [HEAVY], []),
        (lambda pieces: pieces.append(f"{W}/c0/p2"), [], [f"{W}/c0/p2"]),
        (_renumber, [HEAVY], [f"{W}/c2/p4"]),
        (lambda pieces: pieces.append(f"{W}/c0/r1"), [], [f"{W}/c0/r1"]),  # 직후 가지가 없는 조각
    ],
)
def test_the_plan_measures_the_registered_pieces(change, missing, extra, tmp_path):
    """비율이 1.48인 조각을 계획에서 빼면 평균이 1.02에서 1.0이 되어 순서 11이 10이 됐다."""
    found = Files(
        tmp_path / "files", change=planned(W, change),
        ratio=lambda piece: 1.48 if piece == HEAVY else 1.0,
    )  # fmt: skip
    cell = found.judge(tmp_path / "judged")
    assert cell["order"] == 1
    assert cell["problems"] == [listed(W, missing, extra)]


@pytest.fixture(scope="module")
def unlisted(tmp_path_factory) -> Files:
    """세계 하나의 계획에서만 조각 하나를 뺐다."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(shard, "_facts", lambda: FACTS)
        change = planned(W, lambda pieces: pieces.remove(HEAVY))
        return Files(tmp_path_factory.mktemp("unlisted"), change=change)


@pytest.mark.parametrize(
    "unfinished, pairs", [((CONTROL, WRITE), 40), ((WRITE,), 40), ((CONTROL,), 40), ((), 60)]
)
def test_the_plan_is_compared_whether_the_shards_finished_or_not(
    unfinished, pairs, unlisted, tmp_path
):
    run = tmp_path / "run"
    for name, folder in unlisted.good.items():
        shutil.copytree(folder / name, run / name)
    for name in unfinished:
        (run / name / "DONE").unlink()
    out = tmp_path / "out"
    assert command.main(unlisted.argv("judge", [run], "--out", out)) == 0
    record = json.loads((out / "result.json").read_bytes())
    (cell,) = record["cells"]
    assert (cell["order"], cell["pairs"]) == (1, pairs)
    assert cell["problems"] == record["problems"] == [listed(W, [HEAVY], [])]


def test_the_plan_of_a_world_of_cells_that_did_not_start(unlisted, tmp_path):
    """쓰기를 시작한 칸이 없으면 NOT RUN이고, 어긋남은 결과의 맨 위에 남는다."""
    out, found = tmp_path / "out", [unlisted.good[TEXT], unlisted.good[CONTROL]]
    assert command.main(unlisted.argv("judge", found, "--out", out)) == 0
    record = json.loads((out / "result.json").read_bytes())
    assert [cell["judgement"] for cell in record["cells"]] == ["NOT RUN"]
    assert record["problems"] == [listed(W, [HEAVY], [])]


@pytest.mark.parametrize(
    "change, missing, extra",
    [
        (lambda pieces: pieces.remove(f"{CAL}/c0/p1"), ["c0/p1"], []),
        (lambda pieces: pieces.clear(), ["c0/p1", "c0/p3", "c1/p2", "c1/p4"], []),
        (lambda pieces: pieces.append(f"{CAL}/c0/p2"), [], ["c0/p2"]),
        (lambda pieces: pieces.append(f"{CAL}/c0/r1"), [], ["c0/r1"]),
    ],
)
def test_the_calibration_refuses_another_list_of_pieces(change, missing, extra, tmp_path, capsys):
    """조각 하나의 비율만 1.48이다. 그 조각을 빼면 평균이 1.12에서 1.0이 됐다."""
    found = Files(
        tmp_path / "files", (CAL,), change=planned(CAL, change),
        ratio=lambda piece: 1.48 if piece == f"{CAL}/c0/p1" else 1.0,
    )  # fmt: skip
    why = listed(CAL, [f"{CAL}/{one}" for one in missing], [f"{CAL}/{one}" for one in extra])
    code, shown = found.eta(tmp_path / "judged", capsys)
    assert code == 1 and shown["state"] == "stopped" and shown["problems"] == [why]
    # 끝난 shard가 일반 글의 것뿐이어도 그렇다. 결과 파일은 없다.
    out = tmp_path / "calibration.json"
    assert command.main(found.argv("eta", [found.good[TEXT]], "--out", out)) == 1
    assert json.loads(capsys.readouterr().out)["problems"] == [why] and not out.exists()


# --- 발산한 질문의 표지와 판독 ------------------------------------------------------------------


def appended(*found: dict) -> Callable[[Path], None]:
    """답 행 파일의 끝에 행을 더한다."""
    return edit(ANSWERS, lambda rows: [*rows, *found])


def plain_row(main: Files, question: str, reading: str, condition: str, piece: str | None,
              output: str, finite: bool = True) -> dict:  # fmt: skip
    """생성한 답 행. `piece`는 답한 가지의 조각(조각 직후)이나 context(누적)이고 대조는 None이다."""
    branch = None if piece is None else main.branch(piece, None if reading == "solo" else reading)
    return formats.answer_row(
        question_id=question, reading=reading, condition=condition, branch_id=branch,
        output=output, output_token_ids=[1], stop_reason="eos", first_logits_finite=finite,
        value_logprobs=FLAT,
    )  # fmt: skip


def neighbour_of(piece: str) -> str:
    context, number = ids.parse_piece_id(piece)
    return ids.piece_id(real_world(W)["plan.json"]["wrong_context"][context], number)


def diverged_at(*branches: str) -> Callable[[Path], None]:
    """쓰기가 발산했다고 적는다. 텐서를 저장하는 가지면 복원 검사의 logit은 건너뛴 것이다."""

    def change(meta: dict) -> None:
        if meta["branch_id"] in branches:
            meta["diverged"] = True
            meta["restore_check"] = meta["restore_check"] and SKIPPED

    return metas(change)


def test_a_format_failure_is_not_a_hit_of_the_other_rule(tmp_path):
    """조각 직후 2-hop에서 최종 표지가 format_fail이면 `hit_piece_rule`은 거짓이다(6.4절).

    조각 A는 그대로, B는 값이 없는 답, C는 발산한 가지로 낸 답(쓰기는 끝났고 본 판정 질문 하나의 첫 답
    자리 logit이 유한하지 않다), D는 쓰기가 발산해 생성하지 않은 행, E는 첫 답 자리 logit이 유한하지
    않은 답이다. 답의 글은 모두 그 질문의 다른 규칙 문장의 결과다(B만 아니다).
    세계는 하나다. 세 세계 가운데 하나에만 행이 있으면 판정은 값을 내지 않는다.
    """
    main = Files(tmp_path / "files", (W,))
    a, b, c, d, e = (f"{W}/c{n}/p{p}" for n, p in ((0, 1), (0, 2), (1, 1), (1, 2), (2, 1)))
    other = neighbour_of(c)  # 그 `wrong` 질문은 발산한 가지 C로 답한다
    world = real_world(W)
    oracle = {row["question_id"]: row for row in world["oracle.jsonl"]}
    asked = {
        piece: sorted(
            row["question_id"] for row in world["questions.jsonl"]
            if row["question_id"].endswith("/hop2") and row["pieces"].get("solo") == [piece]
        )
        for piece in (a, b, c, d, e, other)
    }  # fmt: skip
    assert [len(found) for found in asked.values()] == [2] * 6
    control, write = [], []
    for piece, questions in asked.items():
        for question in questions:
            value = oracle[question]["piece-rule"]
            control.append(plain_row(main, question, "solo", "base", None, value))
            control.append(plain_row(main, question, "solo", "ctx", None, value, piece != e))
            text = "nothing to say" if piece == b else value
            write.append(
                formats.skipped_answer_row(
                    question_id=question, reading="solo", condition="write",
                    branch_id=main.branch(piece),
                )
                if piece == d
                else plain_row(main, question, "solo", "write", piece, text, piece != e)
            )  # fmt: skip
            write.append(plain_row(main, question, "solo", "wrong", neighbour_of(piece), value))

    def broken(rows):
        """C의 본 판정 질문 하나."""
        row = next(
            r for r in rows if (r["branch_id"], r["condition"]) == (main.branch(c), "write")
        )
        row["first_logits_finite"] = False
        return rows

    dead = both(dead_solo(main, main.branch(d)), diverged_at(main.branch(d)))
    changes = {
        "control": appended(*control),
        "write": both(dead, edit(ANSWERS, broken), appended(*write)),
    }

    out = tmp_path / "scores.jsonl"
    names = {"control": CONTROL, "write": WRITE}
    found = main.edited(tmp_path / "scored", {names[k]: v for k, v in changes.items()})
    argv = ["score", "--worlds-dir", main.worlds, "--out", out, *found]
    assert command.main(list(map(str, argv))) == 0
    lines = [json.loads(line) for line in out.read_bytes().splitlines()]
    hits = {
        (row["question_id"], row["condition"]): row["hit_piece_rule"]
        for row in lines
        if row["reading"] == "solo" and row["question_id"].endswith("/hop2")
    }
    others = {
        row["hit_piece_rule"] for row in lines
        if row["reading"] != "solo" or not row["question_id"].endswith("/hop2")
    }  # fmt: skip
    assert others == {None}
    false = {
        (b, "write"), (c, "write"), (d, "write"), (e, "write"), (e, "ctx"), (other, "wrong"),
    }  # fmt: skip
    expected = {
        (question, condition): (piece, condition) not in false
        for piece, questions in asked.items()
        for question in questions
        for condition in ("base", "ctx", "write", "wrong")
    }
    assert hits == expected

    # 보조 비율(toy_world_spec.md 6.1절)의 P는 최종 format_fail을 세지 않는다.
    # `write`에서 결과를 맞힌 질문은 없고 P는 A와 `other`의 넷이다.
    ratio = main.judge(tmp_path / "judged", **changes)["readings"]["hop2_solo"]["piece_rule_ratio"]
    assert ratio["write"]["correct"] == 0 and ratio["write"]["piece_rule"] == 4
    assert ratio["wrong"]["piece_rule"] == 10  # `other`의 둘은 format_fail이다
    assert ratio["base"]["piece_rule"] == 12 and ratio["ctx"]["piece_rule"] == 10


@pytest.mark.parametrize("wrong_rows", [True, False])
def test_snapshots_that_all_diverged_give_zero_of_800_and_not_not_run(wrong_rows, tmp_path):
    """한 세계의 context 여덟이 모두 v3에서 발산했다. v5 질문은 생성하지 않은 행이다.

    write의 값은 NOT RUN이 아니라 800문항 가운데 0이다(criteria.md 3절 「발산한 누적 가지」). `wrong`의
    행이 하나도 없으면 `wrong`만 NOT RUN이다.
    """
    found = Files(tmp_path / "files", (W,))
    records = found.records[W]
    contexts = sorted(records["plan.json"]["context_pieces"])
    wrong_of = records["plan.json"]["wrong_context"]
    questions = sorted(
        (row["question_id"], ids.parse_piece_id(row["pieces"]["v5"][0])[0])
        for row in records["questions.jsonl"]
        if row["question_id"].endswith("/diff") and "v5" in row["pieces"]
    )
    assert len(questions) == 800

    def skipped(question: str, condition: str, context: str) -> dict:
        return formats.skipped_answer_row(
            question_id=question, reading="v5", condition=condition,
            branch_id=found.branch(context, "v5"),
        )  # fmt: skip

    write = [skipped(q, "write", context) for q, context in questions]
    if wrong_rows:
        write += [skipped(q, "wrong", wrong_of[context]) for q, context in questions]
    control = [plain_row(found, q, "v5", "ctx", None, "nothing") for q, _ in questions]

    def snapshots(results: Path) -> None:
        for context in contexts:
            for n in (1, 2, 3):  # v4와 v5는 만들지 않았다
                branch = found.branch(context, f"v{n}")
                folder = results / "branches" / branch
                folder.mkdir(parents=True)
                meta = found.maker.meta("s135", branch, "0.1", diverged=n == 3)
                save(folder / "meta.json", meta)

    cell = found.judge(
        tmp_path / "judged", control=appended(*control), write=both(appended(*write), snapshots)
    )
    chain = cell["readings"]["cumulative"]
    assert (chain["planned"], chain["questions"]) == (800, 800)
    assert chain["labels"]["write"] == {"format_fail": 800}
    assert chain["accuracy"]["write"] == {"numerator": 0, "denominator": 1, "value": 0.0}
    if wrong_rows:
        assert chain["labels"]["wrong"] == {"format_fail": 800}
        assert chain["accuracy"]["wrong"]["numerator"] == 0
    else:
        assert chain["labels"]["wrong"] is None and chain["accuracy"]["wrong"] is None
    assert cell["readings"]["diverged_snapshots"]["diverged"] == 8
    text = (tmp_path / "judged/out/tables.md").read_text(encoding="utf-8")
    (row,) = table(text, "C")
    column = list(tables.HEADERS["C"]).index("누적 다른 표면 acc(ρ_판정)")
    assert row[column].startswith("0.000 (")


# --- base의 답을 만드는 자리(README.md 6.1절) -----------------------------------------------------


def asked_at(world: str, reading: str, kind: str) -> list[str]:
    """이 자리에서 묻는 질문 id(차례대로)."""
    return sorted(
        row["question_id"] for row in real_world(world)["questions.jsonl"]
        if row["question_id"].endswith(f"/{kind}") and reading in row["pieces"]
    )  # fmt: skip


def of_base(found: Files, *places: tuple[str, str]) -> list[dict]:
    """W의 이 자리들의 질문마다 `base`의 답 하나. 답에는 값이 없다."""
    return [
        plain_row(found, question, reading, "base", None, "nothing to say")
        for reading, kind in places
        for question in asked_at(W, reading, kind)
    ]


def base_lines(found: Files, folder: Path, change: Callable[[Path], None]) -> list[dict]:
    """`score`가 고친 control 하나에서 적은 `base`의 줄."""
    out = folder / "scores.jsonl"
    runs_of = found.edited(folder / "scored", {CONTROL: change})
    argv = ["score", "--worlds-dir", found.worlds, "--out", out, *runs_of]
    assert command.main(list(map(str, argv))) == 0
    lines = [json.loads(line) for line in out.read_bytes().splitlines()]
    return [row for row in lines if row["shard_id"] == CONTROL and row["condition"] == "base"]


@pytest.mark.parametrize("name", ["judge", "score"])
@pytest.mark.parametrize(
    "reading, kind, number", [("v5", "diff", 800), ("v6", "revise", 80), ("v6", "keep", 80)]
)
def test_base_answers_where_they_are_used_again_are_not_judged(
    reading, kind, number, name, main, tmp_path, capsys
):
    """`v5`는 조각 직후의 `base` 행 800개의 판독을 모두 바꾼 것이고, `v6`은 질문마다 행을 더한 것이다."""
    if reading == "v5":
        moved = {"base": {"reading": "v5"}}
        change = edit(
            ANSWERS, lambda rows: [{**row, **moved.get(row["condition"], {})} for row in rows]
        )
    else:
        more = of_base(main, (reading, kind))
        assert len(more) == number
        change = appended(*more)
    error = stopped(main, tmp_path, capsys, name, control=change)
    assert error.startswith(f"RunError: {CONTROL}: base is not asked for {W}/")
    assert error.endswith(f"/{kind} in {reading}\n")


def test_the_calibration_stops_at_a_base_answer_where_it_is_not_made(cal, tmp_path, capsys):
    question = asked_at(CAL, "v5", "diff")[0]
    row = plain_row(cal, question, "v5", "base", None, "nothing to say")
    error = stopped(cal, tmp_path, capsys, "eta", control=appended(row))
    assert error == f"RunError: {CAL_CONTROL}: base is not asked for {question} in v5\n"


def test_the_base_answers_of_the_runner_are_judged_as_before(main, tmp_path):
    """실행기가 만드는 1,800행(800 + 800 + 200)이면 본 판정의 값이 800행일 때와 같다."""
    more = of_base(main, ("solo", "same"), ("v5", "hop2"))
    assert len(more) == 800 + 200
    before, after = main.judge(tmp_path / "before"), main.judge(tmp_path, control=appended(*more))
    valid(after)
    assert set(after) == set(before)
    assert {n for n in after if after[n] != before[n]} == {"readings", "nonfinite_aux"}
    assert after["nonfinite_aux"]["asked"] == 1000 and after["nonfinite_aux"]["generations"] == 0
    assert after["readings"]["same_surface"]["answered"]["base"] == 800
    lines = base_lines(main, tmp_path, appended(*more))
    # 1,800행과, 다시 쓴 누적 다른 표면 800, 정정 80, 보존 80, 조각 직후 2-hop 80
    assert len(lines) == 1800 + 1040
    assert sum(row["label"] == "correct" for row in lines if row["reading"] == "solo") == 80


def test_the_two_hops_of_the_piece_are_accepted_without_the_cumulative_readings(main, tmp_path):
    more = of_base(main, ("solo", "hop2"))
    assert len(more) == 80
    cell = main.judge(tmp_path, control=appended(*more))
    valid(cell)
    assert cell["readings"]["hop2_solo"]["answered"]["base"] == 80
    # 다른 표면 800과, 다시 쓴 누적 다른 표면 800, 정정 80, 보존 80, 누적 2-hop 가운데 본문이 같은 80
    assert len(base_lines(main, tmp_path, appended(*more))) == 800 + 80 + 1040


@pytest.mark.parametrize("name", ["judge", "score"])
@pytest.mark.parametrize("first, second", [("solo", "v5"), ("v5", "solo")])
def test_two_base_answers_of_one_text_are_not_judged(first, second, name, main, tmp_path, capsys):
    """조각 직후 2-hop과 누적 2-hop은 만드는 자리지만, 본문이 같은 질문에는 하나만 있어야 한다."""
    question = asked_at(W, "solo", "hop2")[0]
    more = [
        plain_row(main, question, reading, "base", None, "nothing to say")
        for reading in (first, second)
    ]
    error = stopped(main, tmp_path, capsys, name, control=appended(*more))
    assert error == (
        f"RunError: {CONTROL}: two answers for {question}, {second}, base: "
        f"the same text as {question}, {first}\n"
    )


def test_a_second_base_answer_in_the_cumulative_reading_is_not_judged(main, tmp_path, capsys):
    question = f"{W}/c0/e00/cloak/diff"
    row = plain_row(main, question, "v5", "base", None, "nothing to say")
    error = stopped(main, tmp_path, capsys, "judge", control=appended(row))
    assert error == f"RunError: {CONTROL}: base is not asked for {question} in v5\n"


# --- 있을 수 없는 수 -----------------------------------------------------------------------


def at_windows(branch: str | None, values: dict[int, dict]) -> Callable[[Path], None]:
    """한 가지의 일반 글 행 가운데 이 구간들을 고친다."""
    return edit(
        GENERAL,
        lambda rows: [
            {**row, **values.get(row["window"], {})} if row["branch_id"] == branch else row
            for row in rows
        ],
    )


@pytest.mark.parametrize("numbers", [(-1e308, -1e308), (-1.0,)], ids=["two", "one"])
@pytest.mark.parametrize("part", ["text", "write"])
def test_a_negative_sum_of_nll_cannot_be_read(part, numbers, main, tmp_path):
    branch = {"text": None, "write": main.branch(f"{W}/c0/p1")}[part]
    change = at_windows(branch, {n: {"nll_sum": value} for n, value in enumerate(numbers)})
    where = {"text": TEXT, "write": WRITE}[part]
    invalid(main.judge(tmp_path, **{part: change}), f"{where}: 일반 글 행을 읽을 수 없다")


@pytest.mark.parametrize("part", ["text", "write"])
def test_a_sum_of_nll_of_zero_is_read(part, main, tmp_path):
    branch = {"text": None, "write": main.branch(f"{W}/c0/p1")}[part]
    change = at_windows(branch, {n: {"nll_sum": 0.0} for n in range(32)})
    valid(main.judge(tmp_path, **{part: change}))


def with_logprob(number: float) -> Callable[[Path], None]:
    """첫 답의 값 하나의 log-prob을 바꾼다."""

    def change(rows: list[dict]) -> list[dict]:
        rows[0]["value_logprobs"]["red"]["lower"] = number
        return rows

    return edit(ANSWERS, change)


def test_the_calibration_stops_at_a_log_probability_above_zero(cal, tmp_path, capsys):
    error = stopped(cal, tmp_path / "bad", capsys, "eta", write=with_logprob(1.0))
    assert "value_logprobs.red.lower" in error
    code, shown = cal.eta(tmp_path / "good", capsys, write=with_logprob(0.0))
    assert code == 3 and shown["bases"]["s135"]["to_run"] == {"1": ["0.01", "1", "10", "100"]}


@pytest.mark.parametrize("part", ["control", "write"])
def test_a_log_probability_above_zero_is_not_judged(part, main, tmp_path, capsys):
    error = stopped(main, tmp_path / "bad", capsys, "judge", **{part: with_logprob(1.0)})
    assert "value_logprobs.red.lower" in error
    valid(main.judge(tmp_path / "good", **{part: with_logprob(0.0)}))


NOT_FINITE = {"nll_sum": None, "nll_sum_nonfinite": True}


@pytest.mark.parametrize(
    "part, values, number",
    [
        ("text", {3: {"tokens": 254}}, 1),
        ("text", {3: {"tokens": 254}, 7: NOT_FINITE}, 1),
        ("write", {3: {"tokens": 254}}, 1),
        ("write", {3: {"tokens": 254}, 7: NOT_FINITE}, 1),
        ("write", {3: {"tokens": 254}, 31: {"tokens": 256}}, 2),
    ],
)
def test_every_window_has_255_counted_tokens(part, values, number, main, tmp_path):
    branch = {"text": None, "write": main.branch(f"{W}/c0/p1")}[part]
    cell = main.judge(tmp_path, **{part: at_windows(branch, values)})
    assert (cell["order"], cell["judgement"]) == (1, "INVALID")
    where, name = {"text": (TEXT, "빈 가지"), "write": (WRITE, branch)}[part]
    why = f"{where}: {name}: 일반 글 구간의 센 token 수가 255가 아니다({number}구간)"
    assert why in cell["problems"]


@pytest.mark.parametrize("part", ["text", "write"])
def test_the_calibration_chooses_nothing_with_another_number_of_tokens(
    part, chosen, tmp_path, capsys
):
    """고칠 것이 없으면 η를 고르는 보정이다."""
    branch = {"text": None, "write": chosen.branch(f"{CAL}/c0/p1")}[part]
    where, name = {"text": (TEXT, "빈 가지"), "write": (CAL_WRITE, branch)}[part]
    out = tmp_path / "calibration.json"
    found = chosen.edited(tmp_path / "run", {where: at_windows(branch, {3: {"tokens": 254}})})
    capsys.readouterr()
    assert command.main(chosen.argv("eta", found, "--out", out)) == 1 and not out.exists()
    shown = json.loads(capsys.readouterr().out)
    assert shown["state"] == "stopped"
    assert shown["problems"] == [
        f"{where}: {name}: 일반 글 구간의 센 token 수가 255가 아니다(1구간)"
    ]


# --- 비율의 합과 묶음과 표 C -------------------------------------------------------------------


@pytest.fixture(scope="module")
def low(tmp_path_factory) -> Files:
    """쌍마다 `write`가 40문항 가운데 8개를 맞힌다. ρ_판정이 0이라 순서 8이다."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(shard, "_facts", lambda: FACTS)
        return Files(tmp_path_factory.mktemp("low"), counts=(4, 32, 8, 4))


@pytest.mark.parametrize(
    "name, order, judgement", [("main", 11, "예비 중간"), ("low", 8, "예비 반증")]
)
def test_the_mean_of_ratios_beyond_float64_is_infinite(
    name, order, judgement, request, tmp_path
):
    """두 가지의 NLL 합이 8,160 × 709.5다. 비율은 저마다 유한하고(약 1.36e308) 합이 float64를 넘는다."""
    found = request.getfixturevalue(name)
    large = {0: {"nll_sum": 8160 * 709.5}}
    branches = [found.branch(f"{W}/{piece}") for piece in ("c0/p1", "c2/p3")]
    change = both(*(at_windows(one, large) for one in branches))
    cell = value_or_error(found.judge, tmp_path, write=change)
    assert isinstance(cell, dict), cell
    assert (cell["order"], cell["judgement"], cell["problems"]) == (order, judgement, [])
    assert cell["ppl"]["mean_ratio"] == cell["ppl"]["delta"] == "+∞"
    assert cell["ppl"]["nonfinite_branches"] == 0 and cell["ppl"]["averaged"] == 24


@pytest.mark.parametrize(
    "name, group, shown",
    [
        ("low", ("NOT RUN", None), "NOT RUN; 재지 않은 k: 3, 10; 리허설(근거 아님)"),
        (
            "main", ("예비 성공", 1),
            "예비 성공(가장 작은 k = 1); 재지 않은 k: 3, 10; 리허설(근거 아님)",
        ),
    ],
)  # fmt: skip
def test_the_steps_that_the_settings_left_out_were_not_run(name, group, shown, request, tmp_path):
    """k가 1뿐인 리허설 설정이다(criteria.md 5.1절)."""
    cell = request.getfixturevalue(name).judge(tmp_path)
    assert cell["order"] == {"low": 8, "main": 10}[name]
    record = json.loads((tmp_path / "out/result.json").read_bytes())
    found = record["groups"]["s135"]
    assert (found["result"], found["k"], found["not_run"]) == (*group, [3, 10])
    text = (tmp_path / "out/tables.md").read_text(encoding="utf-8")
    assert table(text, "E")[0][1] == shown


@pytest.mark.parametrize("written", [True, False])
def test_a_cumulative_reading_without_a_common_question(written, main, tmp_path):
    """세계마다 800문항 가운데 `ctx`는 앞의 400에만, `write`는 뒤의 400에만 답했다."""
    changes = {}
    for world in MAIN:
        asked = asked_at(world, "v5", "diff")
        assert len(asked) == 800
        ctx = [plain_row(main, q, "v5", "ctx", None, "nothing to say") for q in asked[:400]]
        changes[f"spk1_s135_{world}_control"] = appended(*ctx)
        if written:
            write = [
                plain_row(main, q, "v5", "write", ids.parse_question_id(q).context,
                          "nothing to say")
                for q in asked[400:]
            ]  # fmt: skip
            made = [snapshot(main, f"{world}/c{c}", "v5") for c in range(8)]
            changes[f"spk1_s135_{world}_write_k1"] = both(*made, appended(*write))
    runs_of = main.edited(tmp_path / "run", changes)
    assert command.main(main.argv("judge", runs_of, "--out", tmp_path / "out")) == 0
    (cell,) = json.loads((tmp_path / "out/result.json").read_bytes())["cells"]
    valid(cell)
    chain = cell["readings"]["cumulative"]
    assert chain["answered"] == {
        "base": 2400, "ctx": 1200, "write": 1200 if written else 0, "wrong": 0,
    }  # fmt: skip
    assert chain["accuracy"]["write"] is None and chain["questions"] == (0 if written else 1200)
    (row,) = table((tmp_path / "out/tables.md").read_text(encoding="utf-8"), "C")
    column = list(tables.HEADERS["C"]).index("누적 다른 표면 acc(ρ_판정)")
    assert row[column] == ("정의되지 않음" if written else "NOT RUN")


# --- 보정의 INVALID로 끝난 shard ---------------------------------------------------------------


def test_an_invalid_write_of_a_base_that_stopped_at_the_gate_is_not_read(
    tmp_path, monkeypatch, capsys
):
    """criteria.md 4절 7번의 한계: 관문에 걸린 기반에서 손으로 돌려 INVALID로 끝난 쓰기는 보지 않는다.

    두 기반이 모두 관문에 걸린다. 보정은 멈추지 않고 360M의 η는 고르지 않는다.
    """
    register_invented(monkeypatch)
    measured = Measured(tmp_path, registered=True)
    for base in ("s135", "s360"):
        measured.controls(base)
        measured.general_text(base)
    given = {"world_sha256": measured.world, "general_text_sha256": measured.text}
    done = measured.maker.shard(
        measured.runs, "s360", CAL, k=1, eta="0.1", invalid="it failed", config=given
    )
    assert done.status == "INVALID"
    code, shown = measured.call(capsys)
    assert (code, shown["state"]) == (0, "chosen") and measured.out.is_file()
    assert shown["bases"]["s360"]["gate"]["conditions"] == ["바닥이 높다"]
    assert json.loads(measured.out.read_bytes())["bases"]["s360"]["k"] == {}


@pytest.mark.parametrize("kind", ["control", "general-text"])
def test_an_invalid_control_or_text_shard_stops_the_calibration(kind, tmp_path, monkeypatch, capsys):
    """control이나 빈 가지의 일반 글 shard가 INVALID로 끝났으면 관문과 상관없이 멈춘다(종료 코드 1)."""
    register_invented(monkeypatch)
    measured = Measured(tmp_path, registered=True)
    measured.controls("s135")
    measured.general_text("s135")
    if kind == "control":
        measured.general_text("s360")
        config = {"world_sha256": measured.world}
        done = measured.maker.shard(measured.runs, "s360", CAL, invalid="it failed", config=config)
    else:
        measured.controls("s360")  # 360M은 관문에 걸린다
        config = {"world_sha256": measured.text}
        done = measured.maker.shard(measured.runs, "s360", None, invalid="it failed", config=config)
    assert done.status == "INVALID"
    assert done.shard_id == {
        "control": f"spk1_s360_{CAL}_control", "general-text": "spk1_s360_empty_general-text",
    }[kind]  # fmt: skip
    code, shown = measured.call(capsys)
    assert (code, shown["state"]) == (1, "stopped") and not measured.out.exists()
    (problem,) = shown["problems"]
    assert problem.startswith(f"{done.shard_id}: ")

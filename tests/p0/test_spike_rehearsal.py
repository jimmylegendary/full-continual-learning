"""기반 선택 실험의 전체: 줄이지 않은 계획의 수, 절차서, 처음부터 끝까지의 리허설.

리허설은 **무작위 초기화 소형 모델** 둘로 여섯 항목을 모두 도는 것이고 코드의 길만 보인다. 절차서
(experiments/p0/spike/README.md)에 적힌 명령을 글자 그대로, 폴더 자리만 채워 코드 상태가 깨끗한 사본에서
한 번 부르고 여러 시험이 그 결과를 읽는다. 기대하는 수는 손으로 적은 것이다. 실제 가중치, 실제 tokenizer,
CUDA, 메모리 최댓값, 원격 실행은 NOT RUN이다: 원격 명령은 도구의 인자 해석까지만 본다.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

from experiments.p0.spike import cli
from fcl.runtime.args import command_words
from fcl.runtime.backend.loader import PINNED_MODELS
from fcl.runtime.remote.cli import build_parser
from tests.p0 import clean_tree
from tests.p0.test_cli_journey import marked, with_mark
from tests.p0.test_spike_core import read, tree

README = clean_tree.SOURCE / "experiments/p0/spike/README.md"
ITEMS = ("BS-1", "BS-2", "BS-3", "BS-5", "BS-6", "BS-7")
MADE = {"spike.json", "tables.md", "quick.json", *(f"{item}.json" for item in ITEMS)}
QUICK = {
    "quick.BS-1.first", "quick.BS-5.first", "quick.BS-3.lora.1024.float32",
    "quick.BS-3.stub.1024.float32",
}  # fmt: skip
SMALL = QUICK | {
    "long.BS-1.obs", "long.BS-1.doc", "long.BS-2.no-evidence", "long.BS-2.unrelated", "long.BS-5.all",
    "long.BS-6.all", "long.BS-7.1024", "long.BS-3.lora.1024.float32",
    "long.BS-3.lora.1024.bfloat16", "long.BS-3.stub.1024.float32", "long.BS-3.stub.1024.bfloat16",
}  # fmt: skip


# --- 줄이지 않은 계획 --------------------------------------------------------------------


def plan_of(capsys, *extra) -> dict:
    assert cli.main(["run", "--plan", "--device", "cuda", *extra]) == 0
    return json.loads(capsys.readouterr().out)


def by_item(record: dict, label: str, stage: str) -> dict[str, list[int]]:
    """항목 → 자식마다의 건수."""
    found: dict[str, list[int]] = {}
    for row in record["children"]:
        if (row["model"], row["stage"]) == (label, stage):
            (number,) = row["counts"].values()
            found.setdefault(row["item"], []).append(number)
    return found


@pytest.mark.parametrize(
    "extra, total, quick, long",
    [
        (
            (), 60, {"BS-1": [40], "BS-5": [20], "BS-3": [1, 1]},
            {"BS-1": [250, 200], "BS-2": [200, 200], "BS-5": [200], "BS-6": [50], "BS-7": [50] * 4,
             "BS-3": [1] * 16},
        ),
        (
            ("--small",), 30, {"BS-1": [8], "BS-5": [4], "BS-3": [1, 1]},
            {"BS-1": [10, 8], "BS-2": [8, 8], "BS-5": [8], "BS-6": [5], "BS-7": [5], "BS-3": [1] * 4},
        ),
    ],
)  # fmt: skip
def test_the_whole_plan(capsys, extra, total, quick, long):
    record = plan_of(capsys, *extra)
    labels = [model["label"] for model in record["models"]]
    assert labels == ["SmolLM2-135M-Instruct", "SmolLM2-360M-Instruct"]
    assert record["n_children"] == len(record["children"]) == total
    for label in labels:
        assert by_item(record, label, "quick") == quick
        found = by_item(record, label, "long")
        assert found == long
        assert list(found) == ["BS-1", "BS-2", "BS-5", "BS-6", "BS-7", "BS-3"]  # 도는 차례
    assert len({(row["model"], row["name"]) for row in record["children"]}) == total


def test_only_the_chosen_items_are_planned(capsys):
    record = plan_of(capsys, "--only", "BS-3,BS-7")
    assert {(row["stage"], row["item"]) for row in record["children"]} == {
        ("long", "BS-3"), ("long", "BS-7"),
    }  # fmt: skip
    assert record["n_children"] == 2 * (16 + 4)


# --- 절차서 ---------------------------------------------------------------------------


def blocks() -> list[str]:
    """절차서의 bash 묶음."""
    return re.findall(r"^ *```bash\n(.*?)^ *```$", README.read_text("utf-8"), re.S | re.M)


def commands() -> list[list[str]]:
    """낱말로 가른 명령. 채울 자리는 폴더 하나로 채운다."""
    joined = re.sub("<[^>]+>", "/folder", "\n".join(blocks()).replace("\\\n", " "))
    return [shlex.split(line) for line in joined.splitlines() if line.strip()]


def remote_commands() -> list:
    """원격 명령을 원격 도구의 parser로 읽은 것."""
    parser, found = build_parser(), []
    for words in commands():
        if words[:3] == [".venv/bin/python", "-m", "fcl.runtime.remote"]:
            options = parser.parse_args(words[3:])
            if options.command == "run":
                options.words = command_words(parser, options.job)
            found.append(options)
    return found


def test_the_remote_commands_of_the_runbook_are_accepted_by_the_tool():
    found = remote_commands()
    assert [options.command for options in found] == [
        "bootstrap", "run", "status", "fetch", "run", "status", "fetch", "run",
    ]  # fmt: skip
    boot, small, _, _, full, status, fetch, again = found
    assert boot.variant == "cu128"
    assert boot.model == [f"{name}@{pinned.revision}" for name, pinned in PINNED_MODELS.items()]
    prefix = ["python", "-m", "experiments.p0.spike"]
    assert small.words == [*prefix, "run", "--device", "cuda", "--small"]
    assert full.words == [*prefix, "run", "--device", "cuda"]
    assert again.words == [*prefix, "run", "--device", "cuda", "--only", "BS-7"]
    for options in (small, full):
        assert set(options.expect) == MADE and len(options.expect) == len(MADE)
    assert set(again.expect) == {"spike.json", "tables.md", "BS-7.json"}
    assert full.run_id == status.run_id == fetch.run_id
    assert len({small.run_id, full.run_id, again.run_id}) == 3


def _bs2_counts(text: str) -> tuple[int, int]:
    clauses = re.findall(r"\d[\d,]*\s*문항\s*×\s*[+-]?\d[\d,]*", text)
    assert len(clauses) == 1, f"expected one BS-2 count in {text!r}"
    match = re.fullmatch(r"(\d+)문항 × (\d+)(?: \([^()]*\))?", text)
    assert match, f"invalid BS-2 count in {text!r}"
    items, configs = match.groups()
    assert items.isdecimal() and configs.isdecimal(), f"invalid BS-2 count in {text!r}"
    return int(items), int(configs)


@pytest.mark.parametrize(
    "text", [
        "1,200문항 × 2", "200문항 × 2,000", "200문항 × 2 (200문항 × 2)",
        "1,200문항 × 2. 200문항 × 2", "300문항 × 2와 200문항 × 2",
        "200문항 × 2 (기존 300문항 × 2개)",
        "200문항 × 2!", "200문항 × 2와", "200문항 × 2개",
        "200문항 × 2 (기존 300 문항 × 2개)",
        "200문항 × 2 (기존 300문항 × +2개)",
    ],
)
def test_bs2_count_rejects_grouped_or_repeated_counts(text):
    with pytest.raises(AssertionError):
        _bs2_counts(text)


def test_the_runbook_says_what_it_must_and_holds_nothing_private(capsys):
    text = README.read_text(encoding="utf-8")
    for said in (
        "리허설은 근거가 아니다", "줄인 실행도 근거가 아니다", "기반을 고르는 판정을 하지 않는다",
        "BS-4(CPU 시간)는 재지 않는다", "이어 돌기는 없다", "part가 모자란 폴더에서는 `report`가 표를 내지 않는다",
        "실제 가중치의 실행은 NOT RUN",
        "/home/jimmy/repos/full-continual-learning/research/p0/2026-12-29-base-spike/README.md",
        "잰 값이 아니다",
    ):  # fmt: skip
        assert said in text
    assert "$" not in text  # 원격 도구는 명령을 shell 없이 부른다. 금액도 없다
    links = "/home/jimmy/repos/full-continual-learning/"
    assert not re.search(r"/(?:home|mnt)/", text.replace(links, ""))
    assert not re.search(r"\b\d{1,3}(\.\d{1,3}){3}\b", text)
    assert "USD" not in text and "달러" not in text
    assert not re.search(r"\]\((?!/home/jimmy/repos/full-continual-learning/|https?://)", text)
    # spike 코드와 README에 판정의 말(추천, 통과, 탈락)이 없다
    spike_dir = README.parent
    for path in sorted(spike_dir.glob("*.py")) + [README]:
        body = path.read_text(encoding="utf-8")
        for word in ("추천", "통과", "탈락"):
            assert word not in body, f"{path.name}: forbidden word {word}"
    # README의 자식 수와 1절 건수가 run --plan --device cuda와 일치한다
    planned = plan_of(capsys)
    label = planned["models"][0]["label"]
    long_counts = by_item(planned, label, "long")
    sec5 = text.split("## 5.")[1].split("## 6.")[0]
    m_children = re.search(r"자식\s+(\d+)개", sec5)
    assert m_children and int(m_children.group(1)) == planned["n_children"]
    sec1 = text.split("## 1.")[1].split("## 2.")[0]
    rows = {
        cells[0]: cells[2]
        for line in sec1.splitlines()
        if line.startswith("| BS-")
        for cells in [[c.strip() for c in line.strip("|").split("|")]]
    }

    def row_number(item: str, pattern: str) -> int:
        matches = re.findall(pattern, rows[item])
        assert len(matches) == 1
        return int(matches[0])

    assert row_number("BS-1", r"\bobs\s+(\d+)(?![\w.])") == long_counts["BS-1"][0]
    assert row_number("BS-1", r"\bdoc\s+(\d+)(?![\w.])") == long_counts["BS-1"][1]
    assert _bs2_counts(rows["BS-2"]) == (
        long_counts["BS-2"][0], len(long_counts["BS-2"]),
    )
    assert row_number("BS-5", r"\A(\d+)\Z") == sum(long_counts["BS-5"])
    assert row_number("BS-6", r"\b과제\s+(\d+)(?![\w.])") == sum(long_counts["BS-6"])
    assert row_number("BS-7", r"\A(\d+)\Z") == sum(long_counts["BS-7"])
    assert row_number("BS-3", r"\bstep\s+(\d+)(?![\w.])") == sum(long_counts["BS-3"])


# --- 처음부터 끝까지 --------------------------------------------------------------------


@dataclass(frozen=True)
class Ran:
    done: subprocess.CompletedProcess
    out: Path
    code: Path
    again: str  # 마지막 명령
    environ: dict
    before: dict
    after: dict
    left: list[int]


@pytest.fixture(scope="module")
def ran(tmp_path_factory) -> Ran:
    """절차서의 리허설 묶음을 그대로 부른다. CPU 둘로 묶어 띄운다."""
    folder = tmp_path_factory.mktemp("spike-rehearsal")
    code, out, mark = clean_tree.make(folder / "code"), folder / "out", folder.name + "-mark"
    # 절차서의 명령은 저장소의 .venv를 부른다. 저장소처럼 git이 세지 않게 둔다
    (code / ".git/info/exclude").write_text(".venv\n")
    (code / ".venv").symlink_to(clean_tree.VENV_BIN.parent)
    (block,) = [text for text in blocks() if "--rehearsal" in text]
    for place, path in (("모델 폴더 0", "m0"), ("모델 폴더 1", "m1"), ("결과 폴더", "out")):
        assert f"<{place}>" in block
        block = block.replace(f"<{place}>", str(folder / path))
    assert "<" not in block
    environ = with_mark(clean_tree.environ(code), mark)
    environ.pop("FCL_RESULTS_DIR", None)
    cpus, before = sorted(os.sched_getaffinity(0))[:2], tree(code)
    done = subprocess.run(
        ["bash", "-ec", block], cwd=code, env=environ, capture_output=True, text=True,
        timeout=2400, preexec_fn=lambda: os.sched_setaffinity(0, cpus),
    )  # fmt: skip
    again = "PYTHONDONTWRITEBYTECODE=1" + block.rpartition("PYTHONDONTWRITEBYTECODE=1")[2]
    return Ran(done, out, code, again, environ, before, tree(code), marked(mark))


def test_the_rehearsal_makes_every_file_and_none_is_evidence(ran):
    assert ran.done.returncode == 0, ran.done.stdout + ran.done.stderr
    assert {path.name for path in ran.out.iterdir()} == MADE | {
        "run.json", "worlds.json", "endings.json", "worlds", "parts", "raw", "logs",
    }  # fmt: skip
    for name in MADE - {"tables.md"}:
        record = read(ran.out / name)
        assert (record["rehearsal"], record["evidence"]) == (True, False), name
    text = (ran.out / "tables.md").read_text(encoding="utf-8")
    assert text.split("\n")[0] == "무작위 초기화 소형 모델, 근거 아님"
    assert not [word for word in ("PASS", "FAIL", "추천", "통과", "탈락") if word in text]
    assert not read(ran.out / "run.json")["code"]["dirty"]


def part(ran, label, name):
    return read(ran.out / f"parts/{label}/{name}.json")


def test_every_planned_child_ended_well_and_has_its_part(ran):
    planned = read(ran.out / "run.json")["children"]
    assert set(planned) == {"m0", "m1"}
    total = 0
    for label, names in planned.items():
        files = [path.name for path in (ran.out / "parts" / label).iterdir()]
        assert sorted(files) == sorted(f"{name}.json" for name in names)
        assert set(names) == SMALL and len(names) == 15
        assert {part(ran, label, name)["outcome"] for name in names} == {"ok"}
        total += len(files)
    assert total == 30


def asked(value: dict, mode: str) -> int:
    calls = [call for call in value["scored_calls"] if call["line"] != "prior-only"]
    return sum(len(call["predictions"]) for call in calls if call["mode"] == mode)


@pytest.mark.parametrize("label", ["m0", "m1"])
def test_every_item_measured_its_cases(ran, label):
    def value(name):
        return part(ran, label, name)["value"]

    for mode in ("gen", "choice-gen", "choice-pmi"):
        assert asked(value("quick.BS-1.first"), mode) == 8
        assert asked(value("long.BS-1.obs"), mode) == 10  # 여덟 문항과 revise의 곁줄 둘
        assert asked(value("long.BS-1.doc"), mode) == 8   # 문서 근거 줄만
        assert asked(value("long.BS-2.no-evidence"), mode) == 8
        assert asked(value("long.BS-2.unrelated"), mode) == 8
    assert value("quick.BS-1.first")["pairs"] == 8
    assert value("long.BS-1.obs")["pairs"] == 10
    assert value("long.BS-1.doc")["pairs"] == 8
    assert len(value("quick.BS-5.first")["cases"]) == 4
    assert len(value("long.BS-5.all")["cases"]) == 8
    assert len(value("long.BS-6.all")["tasks"]) == 5
    assert len(value("long.BS-7.1024")["cases"]) == 5
    steps = [part(ran, label, name) for name in SMALL if name.startswith("long.BS-3.")]
    assert len(steps) == 4
    assert sorted(step["dtype"] for step in steps) == ["bfloat16"] * 2 + ["float32"] * 2
    for step in steps:
        assert step["calls"]["by_kind"] == {"train": 1} and step["calls"]["tokens_in"] == 1024
        assert step["value"]["step_s"] > 0 and step["value"]["trained_parameters"] > 0


@pytest.mark.parametrize("label", ["m0", "m1"])
def test_every_child_left_its_raw_calls(ran, label):
    for name in SMALL:
        lines = (ran.out / f"raw/{label}/{name}.jsonl").read_text("utf-8").splitlines()
        kinds = {json.loads(line)["call_kind"] for line in lines}
        expected = {"train"} if ".BS-3." in name else {"generate"}
        assert expected <= kinds, name


def test_the_quick_and_the_long_step_of_one_configuration_are_two_parts(ran):
    for method in ("lora", "stub"):
        name = f"BS-3.{method}.1024.float32"
        stages = [part(ran, "m0", f"{stage}.{name}") for stage in ("quick", "long")]
        assert [found["stage"] for found in stages] == ["quick", "long"]
        assert len({found["value"]["input_sha256"] for found in stages}) == 1
    quick = read(ran.out / "quick.json")["items"]
    assert set(quick) == {"BS-1", "BS-5", "BS-3"}
    before = ran.done.stdout.split("long.BS-1.obs")[0]
    assert "## 빠른 단계 BS-3" in before


def test_the_memory_cells_of_a_cpu_run_say_that_nothing_was_measured(ran):
    section = (ran.out / "tables.md").read_text(encoding="utf-8").split("\n## BS-3")[1]
    rows = [line for line in section.splitlines() if line.startswith(("| m0 |", "| m1 |"))]
    assert len(rows) == 8
    for row in rows:
        assert row.count("재지 않음(cuda 아님)") == 4 and "11,596,411,699" in row


def test_the_rehearsal_leaves_nothing_outside_its_folder(ran):
    assert ran.before == ran.after
    assert ran.left == []
    made = tree(ran.out)
    assert {kind for kind in made.values() if len(kind) != 64} == {"d"}  # 보통 파일과 폴더뿐이다
    assert not [name for name in made if ".tmp" in name]


def test_the_same_folder_is_not_used_twice(ran):
    before = tree(ran.out)
    done = subprocess.run(
        ["bash", "-ec", ran.again], cwd=ran.code, env=ran.environ, capture_output=True, text=True,
        timeout=300,
    )  # fmt: skip
    assert done.returncode == 2 and "not empty" in done.stderr
    assert tree(ran.out) == before

"""기반 선택 실험의 뼈대: 명령과 종료 코드, 결과 폴더, 부모와 자식, 근거 표시, 한도, 합치기와 표.

끝까지 도는 시험(`rehearsal`)은 **무작위 초기화 소형 모델** 둘과 시험용 tokenizer로 코드 상태가 깨끗한 사본에서
실제 명령을 한 번 부른 것이고, 여러 시험이 그 결과를 읽기만 한다. 그 밖은 자식의 자리에 손으로 적은 짧은
명령을 넣는다. 기대값은 손으로 센 것이다. 실제 가중치, CUDA, 메모리 최댓값, 원격 실행은 NOT RUN이다.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import stat
import subprocess
import sys
from contextlib import ExitStack
from copy import deepcopy
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

import pytest
import torch

from experiments.p0.spike import (
    child,
    cli,
    machine,
    parent,
    plan,
    reading,
    records,
    registry,
    report,
    worlds,
)
from fcl.runtime.code_state import code_root
from tests.p0 import clean_tree, tiny_model
from tests.p0.test_cli_journey import marked, with_mark

NAMES = [
    "quick.BS-1.first", "long.BS-1.obs", "long.BS-1.doc",
    "long.BS-2.no-evidence", "long.BS-2.unrelated",
]  # fmt: skip
MADE = (*(f"{item}.json" for item in registry.ITEMS), "spike.json", "tables.md")


def tree(folder: Path) -> dict[str, str]:
    """폴더 아래의 모든 것 → 파일이면 내용의 hash, 아니면 종류."""
    found = {}
    for root, folders, names in os.walk(folder, onerror=_raise):
        for name in folders + names:
            path = Path(root) / name
            mode = path.lstat().st_mode
            is_file = stat.S_ISREG(mode)
            kind = sha256(path.read_bytes()).hexdigest() if is_file else stat.filemode(mode)[0]
            found[str(path.relative_to(folder))] = kind
    return found


def _raise(error):
    raise error


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def call(*argv) -> int:
    """이 프로세스에서 명령을 부르고 종료 코드를 돌려준다."""
    try:
        return cli.main([str(word) for word in argv])
    except SystemExit as error:  # argparse의 오류
        return error.code


@pytest.fixture(autouse=True)
def place(tmp_path, monkeypatch):
    """시험마다 비어 있는 작업 폴더에서, FCL_RESULTS_DIR 없이 시작한다."""
    monkeypatch.delenv("FCL_RESULTS_DIR", raising=False)
    folder = tmp_path / "cwd"
    folder.mkdir()
    monkeypatch.chdir(folder)
    yield folder
    assert not (folder / "$FCL_RESULTS_DIR").exists()


# --- 끝까지 도는 것 -------------------------------------------------------------------


@dataclass(frozen=True)
class Ran:
    done: subprocess.CompletedProcess
    out: Path
    code: Path
    before: dict
    after: dict
    left: list[int]
    affinity: int


def marked_spike_env(code: Path) -> tuple[str, dict]:
    mark = uuid4().hex
    return mark, with_mark(clean_tree.environ(code), mark)


def test_spike_process_marks_are_unique_for_equal_directory_names(tmp_path):
    marks, children = [], []
    with ExitStack() as stack:
        for variant in ("one", "two"):
            code = tmp_path / variant / "same" / "code"
            code.mkdir(parents=True)
            mark, environ = marked_spike_env(code)
            child = stack.enter_context(subprocess.Popen(
                [sys.executable, "-B", "-c", "import sys; sys.stdin.buffer.read()"],
                cwd=code, env=environ, stdin=subprocess.PIPE,
            ))
            stack.callback(child.stdin.close)
            marks.append(mark)
            children.append(child.pid)
        first, second = (set(marked(mark)) for mark in marks)
        assert first.isdisjoint(second)
        assert (first, second) == ({children[0]}, {children[1]})
        assert all(UUID(mark).version == 4 for mark in marks)
    assert all(marked(mark) == [] for mark in marks)


@pytest.fixture(scope="session")
def tiny_models(tmp_path_factory):
    """tokenizer가 같고 가중치가 다른 무작위 초기화 소형 모델 둘."""
    root = tmp_path_factory.mktemp("spike-models")
    tiny_model.build_tiny_tokenizer(
        tiny_model.world_corpus(), root / "tokenizer", tiny_model.WORLD_VOCAB_SIZE
    )
    return [
        Path(tiny_model.build_tiny_model(root / "tokenizer", root / f"m{seed}", seed))
        for seed in (0, 1)
    ]


@pytest.fixture(scope="session")
def rehearsal(tiny_models, tmp_path_factory) -> Ran:
    """`run --rehearsal --small`을 깨끗한 사본에서 실제로 부른다. CPU 둘로 묶어 띄운다."""
    folder = tmp_path_factory.mktemp("spike-run")
    code, out = clean_tree.make(folder / "code"), folder / "out"
    cpus = sorted(os.sched_getaffinity(0))[:2]
    before = tree(code)
    mark, environ = marked_spike_env(code)
    environ.pop("FCL_RESULTS_DIR", None)
    words = ["run", "--rehearsal", "--small", "--device", "cpu", "--out", out]
    for model in tiny_models:
        words += ["--model-dir", model]
    done = clean_tree.run(
        code, "python", "-m", "experiments.p0.spike", *words, env=environ, timeout=1500,
        preexec_fn=lambda: os.sched_setaffinity(0, cpus),
    )  # fmt: skip
    return Ran(done, out, code, before, tree(code), marked(mark), len(cpus))


def test_the_command_runs_every_child_to_the_end(rehearsal):
    assert rehearsal.done.returncode == 0, rehearsal.done.stdout + rehearsal.done.stderr
    top = {path.name for path in rehearsal.out.iterdir()}
    assert top == {
        "run.json", "worlds.json", "quick.json", "endings.json", *MADE, "worlds", "parts", "raw",
        "logs",
    }  # fmt: skip
    run = read(rehearsal.out / "run.json")
    every = run["children"]["m0"]  # 뒤에 더한 항목의 자식도 있다
    assert run["children"] == {"m0": every, "m1": every}
    assert [name for name in every if name in NAMES] == NAMES
    for kind, suffix in (("parts", ".json"), ("raw", ".jsonl"), ("logs", ".log")):
        assert sorted(tree(rehearsal.out / kind)) == sorted(
            ["m0", "m1", *(f"{label}/{name}{suffix}" for label in ("m0", "m1") for name in every)]
        )
    parts = [read(rehearsal.out / f"parts/m1/{name}.json") for name in NAMES]
    assert {(p["outcome"], p["weights_origin"], p["dtype"]) for p in parts} == {
        ("ok", "random-init", "float32")
    }
    made = read(rehearsal.out / "worlds.json")["worlds"]
    hashes = {str(world["seed"]): world["world_hash"] for world in made}
    assert all(part["world_hashes"] == hashes for part in parts)
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=rehearsal.code, capture_output=True, text=True
    ).stdout.strip()
    assert {part["code"]["commit"] for part in parts} == {commit}


def test_a_line_is_printed_for_every_child_and_the_quick_table_before_the_long_stage(rehearsal):
    lines = rehearsal.done.stdout.splitlines()
    told = [line.split()[1:4] for line in lines if line.startswith("[")]
    told = [row for row in told if row[1] in NAMES]
    quick, obs, doc, nothing, unrelated = NAMES
    assert told == [
        ["m0", quick, "ok"], ["m1", quick, "ok"],
        ["m0", obs, "ok"], ["m0", doc, "ok"], ["m1", obs, "ok"], ["m1", doc, "ok"],
        ["m0", nothing, "ok"], ["m0", unrelated, "ok"],
        ["m1", nothing, "ok"], ["m1", unrelated, "ok"],
    ]  # fmt: skip
    table = next(at for at, line in enumerate(lines) if line.startswith("## 빠른 단계 BS-1"))
    at = {line.split()[2]: n for n, line in enumerate(lines) if line.startswith("[")}
    assert at["quick.BS-1.first"] < table < at["long.BS-1.obs"]


def test_a_rehearsal_is_never_evidence(rehearsal):
    for name in ("quick.json", "BS-1.json", "BS-2.json", "spike.json"):
        record = read(rehearsal.out / name)
        assert (record["rehearsal"], record["small"], record["evidence"]) == (True, True, False)
    assert not read(rehearsal.out / "run.json")["code"]["dirty"]
    first = (rehearsal.out / "tables.md").read_text(encoding="utf-8").split("\n")[0]
    assert first == "무작위 초기화 소형 모델, 근거 아님"


def test_the_children_get_the_threads_of_this_machine(rehearsal):
    found = read(rehearsal.out / "run.json")["machine"]
    assert found["affinity"] == rehearsal.affinity
    limit = found["cgroup"]["cpu_cores"]
    expected = min(limit, rehearsal.affinity) if isinstance(limit, int) else rehearsal.affinity
    assert found["threads"] == expected
    for name in NAMES:
        part = read(rehearsal.out / f"parts/m0/{name}.json")
        assert part["omp_num_threads"] == str(expected)
    facts = found["facts"]
    assert facts["schema_version"] == "fcl.env-facts/v0"
    assert facts["libraries"]["torch"] == torch.__version__
    assert {"cpu_cores", "memory_bytes", "unread"} == set(found["cgroup"])


def test_the_two_models_answer_the_same_items_of_the_same_worlds(rehearsal):
    for config in ("obs", "doc"):
        asked = []
        for label in ("m0", "m1"):
            calls = read(rehearsal.out / f"parts/{label}/long.BS-1.{config}.json")["value"][
                "scored_calls"
            ]
            asked.append(
                [(c["seed"], c["line"], [p["item_id"] for p in c["predictions"]]) for c in calls]
            )
        assert asked[0] == asked[1]
        chosen = read(rehearsal.out / "worlds.json")["worlds"][0]["item_ids"]
        assert set(asked[0][0][2]) == {ids[0] for ids in chosen.values()}


def test_the_prompts_in_the_raw_records_hold_the_evidence_only(rehearsal):
    """실제 backend가 받은 글의 hash를 세계의 근거 파일에서 만든 글의 hash와 견준다."""
    from fcl.contracts import files
    from fcl.contracts.prompt import render_prompt

    expected = set()
    for row in read(rehearsal.out / "worlds.json")["worlds"]:
        folder = rehearsal.out / "worlds" / str(row["seed"])
        items = {item.item_id: item for item in files.read_items(folder / files.ITEMS_FILE)}
        for kind, (item_id,) in row["item_ids"].items():
            given = files.read_oracle_ctx(folder / files.oracle_ctx_file(item_id))["obs"]
            text = given["conflict"] if kind == "revise" else given["min"]
            prompt = render_prompt(text, items[item_id].question)
            choice_prompt = render_prompt(text, items[item_id].question, items[item_id].options)
            expected.add((item_id, sha256(prompt.encode()).hexdigest()))
            expected.add((item_id, sha256(choice_prompt.encode()).hexdigest()))
    assert len(expected) == 16
    lines = (rehearsal.out / "raw/m0/quick.BS-1.first.jsonl").read_text("utf-8").splitlines()
    found = {
        (row["item_or_piece_id"], row["prompt_sha256"])
        for row in map(json.loads, lines)
        if row["call_kind"] == "generate" and row["retry_index"] == 0
    }
    assert found == expected


def test_the_quick_and_long_answers_are_compared(rehearsal):
    for found in read(rehearsal.out / "BS-1.json")["models"].values():
        assert found["quick_and_long_reason"] is None
        assert {mode: pair["compared"] for mode, pair in found["quick_and_long"].items()} == {
            "gen": 8, "choice-gen": 8, "choice-pmi": 8,
        }  # fmt: skip


def test_the_tables_hold_values_and_no_verdict(rehearsal):
    text = (rehearsal.out / "tables.md").read_text(encoding="utf-8")
    for word in ("PASS", "FAIL", "추천", "통과", "탈락"):
        assert word not in text
    facts = read(rehearsal.out / "run.json")["machine"]["facts"]
    assert facts["collected_at"][:10] not in text
    assert "이 실험의 집계" in text and "세계 평균" in text
    bs1_section = text.split("\n## BS-1")[1].split("\n## BS-2")[0]
    bs2_section = text.split("\n## BS-2")[1].split("\n## BS-5")[0]
    note = "구간은 문항이 서로 독립이라고 본 값이다. 같은 세계의 문항은 묶여 있다"
    assert bs1_section.count(note) == 1
    assert bs2_section.count(note) == 1
    assert (bs1_section + bs2_section).count(note) == 2
    assert "| obs |" in bs1_section and "| doc |" in bs1_section
    assert "| choice-gen |" in bs1_section and "| choice-gen |" in bs2_section
    assert "깊이(hops)" in bs1_section
    bs1_main = bs1_section.split("\n### ")[0]
    main_rows = [line for line in bs1_main.splitlines() if line.startswith(("| m0 |", "| m1 |"))]
    # BS-1 본표: 모델마다 obs (5줄 + 곁줄 1) × 3방식 = 18 + doc (5줄) × 3방식 = 15 → 33줄
    assert len(main_rows) == 2 * 33
    bs2_rows = [line for line in bs2_section.splitlines() if line.startswith(("| m0 |", "| m1 |"))]
    # BS-2: 모델마다 5줄 × (근거없음 3 + prior 1 + 무관 3 = 7) → 35줄
    assert len(bs2_rows) == 2 * 35
    for row in main_rows + bs2_rows:
        has_choice = (" choice-gen " in row) or (" choice-pmi " in row)
        assert (" gen " in row) != has_choice
        assert ("1/5" in row) == has_choice
    assert "| BS-1 | RAN | 4 | 0 | 0 | 0 |" in text
    assert "| BS-2 | RAN | 4 | 0 | 0 | 0 |" in text
    assert "| 빠른 단계 | RAN |" in text


def test_result_schema_versions_are_bumped_only_where_meaning_changed(rehearsal):
    assert read(rehearsal.out / "run.json")["schema_version"] == "fcl.spike-run/v1"
    assert read(rehearsal.out / "quick.json")["schema_version"] == "fcl.spike/v1"
    assert read(rehearsal.out / "BS-1.json")["schema_version"] == "fcl.spike-item/v1"
    assert read(rehearsal.out / "BS-2.json")["schema_version"] == "fcl.spike-item/v1"
    assert read(rehearsal.out / "spike.json")["schema_version"] == "fcl.spike/v0"
    for item in ("BS-3", "BS-5", "BS-6", "BS-7"):
        assert read(rehearsal.out / f"{item}.json")["schema_version"] == "fcl.spike-item/v0"


def test_the_run_leaves_nothing_behind(rehearsal):
    assert rehearsal.before == rehearsal.after
    assert rehearsal.left == []
    kinds = {kind for kind in tree(rehearsal.out).values() if len(kind) != 64}
    assert kinds == {"d"}  # 보통 파일과 폴더뿐이다
    assert not [name for name in tree(rehearsal.out) if ".tmp" in name]


def test_report_makes_the_same_bytes_and_only_reads(rehearsal, tmp_path):
    before = tree(rehearsal.out)
    new = tmp_path / "new"
    assert call("report", "--from", rehearsal.out, "--out", new) == 0
    assert sorted(path.name for path in new.iterdir()) == sorted(MADE)
    for name in MADE:
        assert (new / name).read_bytes() == (rehearsal.out / name).read_bytes()
    assert tree(rehearsal.out) == before


@pytest.fixture(scope="module")
def scored_source(tmp_path_factory):
    """실제 채점 함수로 만든 작은 part 둘. 모델 subprocess는 띄우지 않는다."""
    from tests.p0.test_spike_reading import knowing, measure

    root = tmp_path_factory.mktemp("spike-scored-parts")
    tokenizer = root / "tokenizer"
    source = root / "source"
    tiny_model.build_tiny_tokenizer(
        tiny_model.world_corpus(), tokenizer, tiny_model.WORLD_VOCAB_SIZE
    )
    assert worlds.prepare(tokenizer, source, small=True)
    selected = worlds.read_worlds(source)
    names = [
        "long.BS-1.obs", "long.BS-1.doc", "long.BS-2.no-evidence", "long.BS-2.unrelated",
    ]  # fmt: skip
    run = make_run({"m0": names})
    records.write_json(source / records.RUN_FILE, run)
    hashes = {str(world.seed): world.world_hash for world in selected}
    for name in names:
        value = measure(selected, name, knowing(selected))[0]
        records.write_json(
            records.part_path(source, "m0", name),
            records.make_part(
                run, "m0", name, outcome="ok", elapsed_s=1.0, weights_origin="random-init",
                dtype="float32", world_hashes=hashes, value=value,
            ),
        )
    return source


@pytest.fixture(scope="module")
def full_scored_source(tmp_path_factory):
    """실제 채점 함수로 만든 줄이지 않은 BS-2 part. 모델 subprocess는 띄우지 않는다."""
    from tests.p0.test_spike_reading import knowing, measure

    root = tmp_path_factory.mktemp("spike-full-scored-part")
    tokenizer = root / "tokenizer"
    source = root / "source"
    tiny_model.build_tiny_tokenizer(
        tiny_model.world_corpus(), tokenizer, tiny_model.WORLD_VOCAB_SIZE
    )
    assert worlds.prepare(tokenizer, source, small=False)
    selected = worlds.read_worlds(source)
    name = "long.BS-2.unrelated"
    run = make_run({"m0": [name]}, rehearsal=False, small=False)
    records.write_json(source / records.RUN_FILE, run)
    hashes = {str(world.seed): world.world_hash for world in selected}
    value = measure(selected, name, knowing(selected))[0]
    records.write_json(
        records.part_path(source, "m0", name),
        records.make_part(
            run, "m0", name, outcome="ok", elapsed_s=1.0, weights_origin="pinned-revision",
            dtype="float32", world_hashes=hashes, value=value,
        ),
    )
    return source


def test_report_accepts_valid_scored_values(scored_source, tmp_path):
    out = tmp_path / "report-output"
    assert call("report", "--from", scored_source, "--out", out) == 0
    assert (out / "BS-1.json").is_file() and (out / "BS-2.json").is_file()
    text = (out / "tables.md").read_text(encoding="utf-8")
    bs1_section = text.split("\n## BS-1")[1].split("\n## BS-2")[0]
    bs2_section = text.split("\n## BS-2")[1].split("\n## BS-5")[0]
    note = "구간은 문항이 서로 독립이라고 본 값이다. 같은 세계의 문항은 묶여 있다"
    assert bs1_section.count(note) == 1
    assert bs2_section.count(note) == 1
    assert (bs1_section + bs2_section).count(note) == 2


def _finish_rejects(source, out, capsys):
    assert parent.finish(source, out) == 1
    error = capsys.readouterr().err
    assert "no tables:" in error
    assert not out.exists()
    return error


def _write_part(path, part):
    path.unlink()
    records.write_json(path, part)


def _copied_scored_part(scored_source, tmp_path, name):
    source = tmp_path / "source"
    shutil.copytree(scored_source, source)
    path = source / f"parts/m0/{name}.json"
    return source, path, read(path)


def _empty_saved_call(call_row):
    call_row.update(
        asked=0, note=reading.NOTHING_ASKED, result=None, hops={}, predictions=[],
    )  # fmt: skip


def _empty_scored_result(call_row, world_hash, item):
    state = reading.scoring.RunState(
        run_id=(
            f"{call_row['seed']}-{call_row['rendering']}-{call_row['line']}-{call_row['mode']}"
        ),
        mode=call_row["mode"], rendering=call_row["rendering"], status="NOT RUN", grade=0,
        world_hash=world_hash,
    )  # fmt: skip
    return reading.scoring.aggregate(
        state, [], required={item["tier"]: [item["item_id"]]},
    )


def _change_first_result_id(call_row):
    items = call_row["result"]["items"]
    old = items[0]["item_id"]
    new = "different-item-id"
    assert new not in {item["item_id"] for item in items}
    items[0]["item_id"] = new
    call_row["hops"][new] = call_row["hops"].pop(old)
    prediction = next(row for row in call_row["predictions"] if row["item_id"] == old)
    prediction["item_id"] = new


@pytest.mark.parametrize(
    "change, expected",
    [
        ("missing-hop", "missing IDs="),
        ("extra-hop", "extra IDs="),
        ("bs2-extra-hop", "extra IDs="),
        ("bool-depth", "invalid depth"),
        ("zero-depth", "invalid depth"),
        ("non-integer-depth", "invalid depth"),
        ("correct-count", "tiers/"),
        ("scored-count", "tiers/"),
        ("type-asked-count", "tiers/"),
        ("asked-count", "asked mismatch"),
    ],
)
def test_report_rejects_inconsistent_scored_calls(scored_source, tmp_path, capsys, change, expected):
    source = tmp_path / "source"
    shutil.copytree(scored_source, source)
    name = "long.BS-2.no-evidence" if change == "bs2-extra-hop" else "long.BS-1.obs"
    part_path = source / f"parts/m0/{name}.json"
    part = read(part_path)
    call_row = next(
        call
        for call in part["value"]["scored_calls"]
        if call["result"] is not None and call["result"]["items"]
    )
    first = call_row["result"]["items"][0]
    item_id = first["item_id"]
    if change == "missing-hop":
        del call_row["hops"][item_id]
    elif change == "extra-hop":
        call_row["hops"]["extra-item-id"] = 1
    elif change == "bs2-extra-hop":
        call_row["hops"]["extra-item-id"] = 1
    elif change == "bool-depth":
        call_row["hops"][item_id] = True
    elif change == "zero-depth":
        call_row["hops"][item_id] = 0
    elif change == "non-integer-depth":
        call_row["hops"][item_id] = 1.5
    elif change in ("correct-count", "scored-count"):
        count = "correct" if change == "correct-count" else "scored"
        call_row["result"]["tiers"][first["tier"]]["by_type"][first["type"]][count] += 1
    elif change == "type-asked-count":
        call_row["result"]["tiers"][first["tier"]]["by_type"][first["type"]]["n"] += 1
    elif change == "asked-count":
        call_row["asked"] += 1

    part_path.write_text(json.dumps(part, ensure_ascii=False) + "\n", encoding="utf-8")
    out = tmp_path / "report-output"
    assert call("report", "--from", source, "--out", out) == 1
    error = capsys.readouterr().err
    assert expected in error
    if change == "missing-hop":
        assert item_id in error
    assert f"parts/m0/{name}.json" in error
    line = "no-evidence" if name.startswith("long.BS-2") else "evidence"
    assert "seed=" in error and f"line='{line}'" in error and "mode='gen'" in error
    assert "no tables:" in error
    assert not out.exists()


@pytest.mark.parametrize("outcome", ["ok", "oom"])
@pytest.mark.parametrize(
    ("change", "expected"),
    [("duplicate", "duplicate scored call"), ("outer-mode", "result.mode"),
     ("line-typo", "unexpected line/mode"), ("line-mode", "unexpected line/mode"),
     ("outer-rendering", "result.rendering"), ("outer-seed", "result.run_id"),
     ("wrong-inner-line", "result.run_id")],
)
def test_report_rejects_invalid_call_identity(
    scored_source, tmp_path, capsys, outcome, change, expected
):
    source = tmp_path / "source"
    shutil.copytree(scored_source, source)
    name = "long.BS-2.no-evidence" if change == "line-mode" else "long.BS-1.obs"
    path = source / f"parts/m0/{name}.json"
    part = read(path)
    calls = part["value"]["scored_calls"]
    first, second = worlds.world_seeds(True)
    call_row = next(c for c in calls if c["seed"] == second and c["mode"] == "gen")
    if outcome == "oom":
        part.update(outcome="oom", reason={"kind": "exception", "name": "X", "text": "full"})
        calls[:] = [call_row]
    if change == "duplicate":
        calls.append(call_row)
    elif change == "outer-mode":
        call_row["mode"] = "choice-gen"
    elif change == "line-typo":
        call_row["line"] = "evidene"
    elif change == "line-mode":
        call_row["line"] = "prior-only"
        call_row["result"]["run_id"] = f"{second}-obs-prior-only-gen"
    elif change == "outer-rendering":
        call_row["rendering"] = "doc"
    elif change == "outer-seed":
        call_row["seed"] = first
    elif change == "wrong-inner-line":
        call_row["result"]["run_id"] = f"{second}-obs-evidence-min-gen"
    path.write_text(json.dumps(part, ensure_ascii=False) + "\n", encoding="utf-8")

    out = tmp_path / "report-output"
    assert call("report", "--from", source, "--out", out) == 1
    error = capsys.readouterr().err
    assert "no tables:" in error and f"parts/m0/{name}.json" in error and expected in error
    assert not out.exists()


@pytest.mark.parametrize("change", ["empty", "missing-call", "missing-world"])
def test_report_rejects_incomplete_ok_parts(scored_source, tmp_path, capsys, change):
    source = tmp_path / "source"
    shutil.copytree(scored_source, source)
    name = "long.BS-1.obs"
    path = source / f"parts/m0/{name}.json"
    part = read(path)
    calls = part["value"]["scored_calls"]
    if change == "empty":
        calls.clear()
    elif change == "missing-call":
        calls.pop()
    else:
        seed = calls[-1]["seed"]
        calls[:] = [c for c in calls if c["seed"] != seed]
        del part["world_hashes"][str(seed)]
    path.write_text(json.dumps(part, ensure_ascii=False) + "\n", encoding="utf-8")

    out = tmp_path / "report-output"
    assert call("report", "--from", source, "--out", out) == 1
    error = capsys.readouterr().err
    assert f"parts/m0/{name}.json" in error and "missing scored calls" in error
    assert not out.exists()


@pytest.mark.parametrize("which", ["all", "one-mode"])
def test_report_rejects_empty_successful_bs1_calls(scored_source, tmp_path, capsys, which):
    name = "long.BS-1.obs"
    source, path, part = _copied_scored_part(scored_source, tmp_path, name)
    calls = part["value"]["scored_calls"]
    for call_row in calls if which == "all" else calls[:1]:
        _empty_saved_call(call_row)
    _write_part(path, part)

    error = _finish_rejects(source, tmp_path / "report-output", capsys)
    assert f"parts/m0/{name}.json" in error


def test_report_rejects_an_empty_bs1_line_with_matching_pairs(scored_source, tmp_path, capsys):
    name = "long.BS-1.obs"
    source, path, part = _copied_scored_part(scored_source, tmp_path, name)
    calls = part["value"]["scored_calls"]
    for call_row in calls:
        if call_row["line"] == "evidence-min":
            _empty_saved_call(call_row)
    part["value"]["pairs"] = sum(
        call_row["asked"]
        for call_row in calls
        if call_row["line"] == "evidence" and call_row["mode"] == "gen"
    )
    _write_part(path, part)

    error = _finish_rejects(source, tmp_path / "report-output", capsys)
    assert f"parts/m0/{name}.json" in error


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("pairs", True), ("pairs", 0), ("pairs", -1), ("pairs", 1.5),
        ("revise_without_old_text", True), ("revise_without_old_text", -1),
        ("revise_without_old_text", 1.5),
        ("revise_same_text", True), ("revise_same_text", -1), ("revise_same_text", 1.5),
    ],  # fmt: skip
)
def test_report_rejects_invalid_successful_bs1_totals(scored_source, tmp_path, capsys, field, bad):
    name = "long.BS-1.obs"
    source, path, part = _copied_scored_part(scored_source, tmp_path, name)
    part["value"][field] = bad
    _write_part(path, part)

    error = _finish_rejects(source, tmp_path / "report-output", capsys)
    assert f"parts/m0/{name}.json" in error


def test_report_rejects_missing_bs1_pairs(scored_source, tmp_path, capsys):
    name = "long.BS-1.obs"
    source, path, part = _copied_scored_part(scored_source, tmp_path, name)
    del part["value"]["pairs"]
    _write_part(path, part)

    error = _finish_rejects(source, tmp_path / "report-output", capsys)
    assert f"parts/m0/{name}.json" in error


def test_report_rejects_bs1_pairs_that_do_not_match_asked_calls(scored_source, tmp_path, capsys):
    name = "long.BS-1.obs"
    source, path, part = _copied_scored_part(scored_source, tmp_path, name)
    part["value"]["pairs"] += 1
    _write_part(path, part)

    error = _finish_rejects(source, tmp_path / "report-output", capsys)
    assert f"parts/m0/{name}.json" in error


def test_report_rejects_swapped_evidence_lines_with_matching_run_ids(scored_source, tmp_path, capsys):
    name = "long.BS-1.obs"
    source, path, part = _copied_scored_part(scored_source, tmp_path, name)
    seed = worlds.world_seeds(True)[1]
    swapped = {reading.EVIDENCE: reading.EVIDENCE_MIN, reading.EVIDENCE_MIN: reading.EVIDENCE}
    for row in part["value"]["scored_calls"]:
        if row["seed"] == seed:
            row["line"] = swapped[row["line"]]
            row["result"]["run_id"] = f"{seed}-obs-{row['line']}-{row['mode']}"
    _write_part(path, part)

    error = _finish_rejects(source, tmp_path / "report-output", capsys)
    assert f"parts/m0/{name}.json: seed={seed}" in error
    assert "evidence-min must ask exactly the evidence revise items" in error


@pytest.mark.parametrize("change", ["reversed", "over-count"])
def test_report_rejects_inconsistent_revise_totals(scored_source, tmp_path, capsys, change):
    name = "long.BS-1.obs"
    source, path, part = _copied_scored_part(scored_source, tmp_path, name)
    value = part["value"]
    revise_count = sum(
        item["type"] == "revise"
        for row in value["scored_calls"] if row["line"] == "evidence" and row["mode"] == "gen"
        for item in row["result"]["items"]
    )
    if change == "reversed":
        value.update(revise_without_old_text=2, revise_same_text=1)
    else:
        value.update(revise_without_old_text=0, revise_same_text=revise_count + 1)
    _write_part(path, part)

    error = _finish_rejects(source, tmp_path / "report-output", capsys)
    assert f"parts/m0/{name}.json" in error
    assert f"revise_same_text <= evidence revise count ({revise_count})" in error


@pytest.mark.parametrize("outcome", ["ok", "oom"])
def test_report_rejects_bs1_modes_with_different_same_sized_item_sets(
    scored_source, tmp_path, capsys, outcome
):
    name = "long.BS-1.obs"
    source, path, part = _copied_scored_part(scored_source, tmp_path, name)
    seed = worlds.world_seeds(True)[0]
    call_row = next(
        c for c in part["value"]["scored_calls"]
        if c["seed"] == seed and c["line"] == "evidence" and c["mode"] == "choice-gen"
    )
    _change_first_result_id(call_row)
    if outcome == "oom":
        part["outcome"] = "oom"
        part["reason"] = {"kind": "exception", "name": "X", "text": "full"}
        part["value"]["scored_calls"] = [
            c for c in part["value"]["scored_calls"]
            if c["seed"] == seed and c["line"] == "evidence"
        ]
    _write_part(path, part)

    error = _finish_rejects(source, tmp_path / "report-output", capsys)
    assert f"parts/m0/{name}.json" in error


@pytest.mark.parametrize("outcome", ["ok", "oom"])
def test_report_rejects_non_mapping_world_hashes_for_scored_values(
    scored_source, tmp_path, capsys, outcome
):
    name = "long.BS-1.obs"
    source, path, part = _copied_scored_part(scored_source, tmp_path, name)
    if outcome == "oom":
        part["outcome"] = "oom"
        part["reason"] = {"kind": "exception", "name": "X", "text": "full"}
        part["value"]["scored_calls"] = part["value"]["scored_calls"][:3]
    part["world_hashes"] = []
    _write_part(path, part)

    error = _finish_rejects(source, tmp_path / "report-output", capsys)
    assert f"parts/m0/{name}.json" in error


@pytest.mark.parametrize("outcome", ["ok", "oom"])
@pytest.mark.parametrize("change", ["copy-world", "result-hash"])
def test_report_rejects_scored_results_with_the_wrong_world_hash(
    scored_source, tmp_path, capsys, outcome, change
):
    name = "long.BS-1.obs"
    source, path, part = _copied_scored_part(scored_source, tmp_path, name)
    calls = part["value"]["scored_calls"]
    first, second = worlds.world_seeds(True)
    source_call = next(c for c in calls if c["seed"] == first and c["mode"] == "gen")
    target_call = next(c for c in calls if c["seed"] == second and c["mode"] == "gen")
    if change == "copy-world":
        for field in ("asked", "hops", "predictions", "result"):
            target_call[field] = deepcopy(source_call[field])
        target_call["result"]["run_id"] = f"{second}-obs-evidence-gen"
    else:
        target_call["result"]["world_hash"] = "0" * 64
    if outcome == "oom":
        part["outcome"] = "oom"
        part["reason"] = {"kind": "exception", "name": "X", "text": "full"}
        part["value"]["scored_calls"] = [target_call]
    _write_part(path, part)

    error = _finish_rejects(source, tmp_path / "report-output", capsys)
    assert f"parts/m0/{name}.json" in error


@pytest.mark.parametrize("outcome", ["ok", "oom"])
def test_report_rejects_missing_hash_for_a_scored_seed(scored_source, tmp_path, capsys, outcome):
    name = "long.BS-1.obs"
    source, path, part = _copied_scored_part(scored_source, tmp_path, name)
    second = worlds.world_seeds(True)[1]
    del part["world_hashes"][str(second)]
    if outcome == "oom":
        part["outcome"] = "oom"
        part["reason"] = {"kind": "exception", "name": "X", "text": "full"}
        part["value"]["scored_calls"] = [
            c for c in part["value"]["scored_calls"] if c["seed"] == second and c["mode"] == "gen"
        ]
    _write_part(path, part)

    error = _finish_rejects(source, tmp_path / "report-output", capsys)
    assert f"parts/m0/{name}.json" in error


@pytest.mark.parametrize("outcome", ["ok", "oom"])
def test_report_rejects_empty_world_hash_for_a_scored_seed(scored_source, tmp_path, capsys, outcome):
    name = "long.BS-1.obs"
    source, path, part = _copied_scored_part(scored_source, tmp_path, name)
    seed = worlds.world_seeds(True)[1]
    part["world_hashes"][str(seed)] = ""
    if outcome == "oom":
        part["outcome"] = "oom"
        part["reason"] = {"kind": "exception", "name": "X", "text": "full"}
        part["value"]["scored_calls"] = [
            c for c in part["value"]["scored_calls"] if c["seed"] == seed and c["mode"] == "gen"
        ]
    _write_part(path, part)

    error = _finish_rejects(source, tmp_path / "report-output", capsys)
    assert f"parts/m0/{name}.json" in error


def test_report_rejects_missing_hash_for_an_empty_unrelated_seed(scored_source, tmp_path, capsys):
    name = "long.BS-2.unrelated"
    source, path, part = _copied_scored_part(scored_source, tmp_path, name)
    seed = worlds.world_seeds(True)[0]
    for call_row in part["value"]["scored_calls"]:
        if call_row["seed"] == seed:
            _empty_saved_call(call_row)
    del part["world_hashes"][str(seed)]
    _write_part(path, part)

    error = _finish_rejects(source, tmp_path / "report-output", capsys)
    assert f"parts/m0/{name}.json" in error


def test_report_rejects_empty_successful_no_evidence_calls(scored_source, tmp_path, capsys):
    name = "long.BS-2.no-evidence"
    source, path, part = _copied_scored_part(scored_source, tmp_path, name)
    for call_row in part["value"]["scored_calls"]:
        _empty_saved_call(call_row)
    _write_part(path, part)

    error = _finish_rejects(source, tmp_path / "report-output", capsys)
    assert f"parts/m0/{name}.json" in error


@pytest.mark.parametrize(
    ("outcome", "line", "mode"),
    [("ok", "no-evidence", "choice-gen"), ("oom", "no-evidence", "choice-gen"),
     ("ok", "prior-only", "choice-pmi")],
)
def test_report_rejects_bs2_modes_with_different_same_sized_item_sets(
    scored_source, tmp_path, capsys, outcome, line, mode
):
    name = "long.BS-2.no-evidence"
    source, path, part = _copied_scored_part(scored_source, tmp_path, name)
    seed = worlds.world_seeds(True)[0]
    calls = part["value"]["scored_calls"]
    target = next(c for c in calls if c["seed"] == seed and c["line"] == line and c["mode"] == mode)
    _change_first_result_id(target)
    if outcome == "oom":
        part["outcome"] = "oom"
        part["reason"] = {"kind": "exception", "name": "X", "text": "full"}
        part["value"]["scored_calls"] = [c for c in calls if c["seed"] == seed]
    _write_part(path, part)

    error = _finish_rejects(source, tmp_path / "report-output", capsys)
    assert f"parts/m0/{name}.json" in error


@pytest.mark.parametrize("outcome", ["ok", "oom"])
def test_report_rejects_mixed_empty_unrelated_modes(scored_source, tmp_path, capsys, outcome):
    name = "long.BS-2.unrelated"
    source, path, part = _copied_scored_part(scored_source, tmp_path, name)
    calls = part["value"]["scored_calls"]
    seed = next(
        seed for seed in worlds.world_seeds(True)
        if any(c["seed"] == seed and c["result"] is not None for c in calls)
    )
    target = next(c for c in calls if c["seed"] == seed and c["mode"] == "gen")
    _empty_saved_call(target)
    if outcome == "oom":
        part["outcome"] = "oom"
        part["reason"] = {"kind": "exception", "name": "X", "text": "full"}
        part["value"]["scored_calls"] = [c for c in calls if c["seed"] == seed]
    _write_part(path, part)

    error = _finish_rejects(source, tmp_path / "report-output", capsys)
    assert f"parts/m0/{name}.json" in error


@pytest.mark.parametrize("outcome", ["ok", "oom"])
def test_report_rejects_empty_calls_for_successful_unrelated_picks(scored_source, tmp_path, capsys, outcome):
    name = "long.BS-2.unrelated"
    source, path, part = _copied_scored_part(scored_source, tmp_path, name)
    seed = worlds.world_seeds(True)[1]
    value = part["value"]
    assert any(pick["seed"] == seed and pick["piece_ids"] for pick in value["picks"])
    for row in value["scored_calls"]:
        if row["seed"] == seed:
            _empty_saved_call(row)
    if outcome == "oom":
        part.update(outcome="oom", reason={"kind": "exception", "name": "OutOfMemoryError", "text": "full"})
        value["scored_calls"] = [row for row in value["scored_calls"] if row["seed"] == seed]
    _write_part(path, part)

    error = _finish_rejects(source, tmp_path / "report-output", capsys)
    assert f"parts/m0/{name}.json: seed={seed}" in error
    assert "unrelated calls must match successful picks" in error


@pytest.mark.parametrize(
    ("change", "expected"),
    [("omitted", "picks is not an array"), ("null", "picks is not an array"), ("duplicate", "duplicate pick")],
)
def test_report_rejects_malformed_unrelated_picks(scored_source, tmp_path, capsys, change, expected):
    name = "long.BS-2.unrelated"
    source, path, part = _copied_scored_part(scored_source, tmp_path, name)
    value = part["value"]
    if change == "omitted":
        del value["picks"]
    elif change == "null":
        value["picks"] = None
    else:
        value["picks"].append(value["picks"][0])
    _write_part(path, part)

    error = _finish_rejects(source, tmp_path / "report-output", capsys)
    assert f"parts/m0/{name}.json" in error and expected in error


def test_report_uses_the_prepared_world_sample_when_selection_and_picks_change(
    scored_source, tmp_path, capsys,
):
    name = "long.BS-2.unrelated"
    source, path, part = _copied_scored_part(scored_source, tmp_path, name)
    seed = worlds.world_seeds(True)[0]
    value = part["value"]
    selected = value["selected_items_by_seed"][str(seed)]
    item_id = selected[0]
    outside = "F1-q999"
    assert outside not in selected
    selected[0] = outside
    pick = next(row for row in value["picks"] if row["seed"] == seed and row["item_id"] == item_id)
    pick.update(
        item_id=outside, piece_ids=None, discarded=999, note=reading.NOT_PICKED
    )
    _write_part(path, part)

    error = _finish_rejects(source, tmp_path / "report-output", capsys)
    assert "unrelated picks differ from the selected item set" in error
    assert outside in error


@pytest.mark.parametrize("damage", ["discarded", "missing-piece"])
def test_report_rejects_unrelated_picks_that_disagree_with_prepared_world(
    scored_source, tmp_path, damage,
):
    name = "long.BS-2.unrelated"
    source, path, part = _copied_scored_part(scored_source, tmp_path, name)
    pick = next(row for row in part["value"]["picks"] if row["piece_ids"] is not None)
    if damage == "discarded":
        pick["discarded"] = 999
    else:
        pick["piece_ids"][0] = f"not-in-world-{pick['seed']}"
    _write_part(path, part)

    with pytest.raises(report.Mismatch) as caught:
        report.build_files(report.read_results(source))
    assert f"parts/m0/{name}.json" in str(caught.value)


def test_report_handles_missing_prepared_worlds_as_a_mismatch(scored_source, tmp_path, capsys):
    source = tmp_path / "source"
    shutil.copytree(scored_source, source)
    (source / records.WORLDS_FILE).unlink()

    error = _finish_rejects(source, tmp_path / "report-output", capsys)
    assert f"{records.WORLDS_FILE}: cannot verify selected items (FileNotFoundError)" in error


def test_report_rejects_an_invalid_empty_unrelated_note(scored_source, tmp_path, capsys):
    name = "long.BS-2.unrelated"
    source, path, part = _copied_scored_part(scored_source, tmp_path, name)
    seed = worlds.world_seeds(True)[0]
    for call_row in part["value"]["scored_calls"]:
        if call_row["seed"] == seed:
            _empty_saved_call(call_row)
    target = next(c for c in part["value"]["scored_calls"] if c["seed"] == seed)
    target["note"] = None
    _write_part(path, part)

    error = _finish_rejects(source, tmp_path / "report-output", capsys)
    assert f"parts/m0/{name}.json" in error


def test_report_rejects_zero_item_result_in_an_empty_unrelated_call(scored_source, tmp_path, capsys):
    name = "long.BS-2.unrelated"
    source, path, part = _copied_scored_part(scored_source, tmp_path, name)
    calls = part["value"]["scored_calls"]
    seed = next(
        seed for seed in worlds.world_seeds(True)
        if any(c["seed"] == seed and c["result"] is not None for c in calls)
    )
    target = next(c for c in calls if c["seed"] == seed and c["mode"] == "gen")
    item = target["result"]["items"][0]
    world_hash = part["world_hashes"][str(seed)]
    for call_row in calls:
        if call_row["seed"] == seed:
            _empty_saved_call(call_row)
    target["result"] = _empty_scored_result(target, world_hash, item)
    _write_part(path, part)

    error = _finish_rejects(source, tmp_path / "report-output", capsys)
    assert f"parts/m0/{name}.json" in error


def test_report_accepts_empty_calls_and_error_parts(scored_source, tmp_path, monkeypatch):
    source, part_path, part = _copied_scored_part(
        scored_source, tmp_path, "long.BS-2.unrelated"
    )
    seed = worlds.world_seeds(True)[0]
    world_by_seed = {world.seed: world for world in worlds.read_worlds(source)}
    real_answer = worlds.World.answer_from

    def settled_for_first_world(world, item_id, stmts):
        if world.seed == seed:
            return "settled"
        return real_answer(world, item_id, stmts)

    monkeypatch.setattr(worlds.World, "answer_from", settled_for_first_world)
    held_by_seed = {
        world.seed: [(piece.piece_id, world.stmts[piece.piece_id]) for piece in world.pieces]
        for world in world_by_seed.values()
    }
    for pick in part["value"]["picks"]:
        world = world_by_seed[pick["seed"]]
        found = reading.pick_unrelated(
            world.items[pick["item_id"]],
            held_by_seed[pick["seed"]],
            lambda stmts, world=world, item_id=pick["item_id"]: world.answer_from(item_id, stmts),
        )
        pick.update(
            piece_ids=None if found.piece_ids is None else list(found.piece_ids),
            discarded=found.discarded,
            note=reading.NOT_PICKED if found.piece_ids is None else None,
        )  # fmt: skip
    for call_row in part["value"]["scored_calls"]:
        if call_row["seed"] == seed:
            _empty_saved_call(call_row)
    _write_part(part_path, part)
    failed_path = source / "parts/m0/long.BS-2.no-evidence.json"
    failed = read(failed_path)
    failed["outcome"] = "error"
    failed["reason"] = {"kind": "exception", "name": "RuntimeError", "text": "unavailable"}
    failed["value"] = None
    failed_path.write_text(json.dumps(failed, ensure_ascii=False) + "\n", encoding="utf-8")
    out = tmp_path / "report-output"
    assert call("report", "--from", source, "--out", out) == 1
    assert (out / "tables.md").is_file()


@pytest.mark.parametrize("completed", [0, 3])
def test_report_accepts_partial_scoring_value_from_oom(scored_source, tmp_path, completed):
    source = tmp_path / "source"
    shutil.copytree(scored_source, source)
    part_path = source / "parts/m0/long.BS-1.obs.json"
    part = read(part_path)
    part["outcome"] = "oom"
    part["value"]["scored_calls"] = part["value"]["scored_calls"][:completed]
    part["reason"] = {"kind": "exception", "name": "OutOfMemoryError", "text": "full"}
    part_path.write_text(json.dumps(part, ensure_ascii=False) + "\n", encoding="utf-8")
    out = tmp_path / "report-output"
    assert call("report", "--from", source, "--out", out) == 0
    assert (out / "BS-1.json").is_file()


def _remove(folder):
    (folder / "parts/m1/long.BS-1.obs.json").unlink()
    return "m1/long.BS-1.obs"


def _add(folder):
    source = folder / "parts/m0/long.BS-1.obs.json"
    shutil.copyfile(source, folder / "parts/m0/long.BS-9.all.json")
    return "m0/long.BS-9.all"


def _break(folder):
    (folder / "parts/m0/long.BS-2.unrelated.json").write_text('{"outcome": "ok"', "utf-8")
    return "m0/long.BS-2.unrelated"


@pytest.mark.parametrize("change", [_remove, _add, _break])
def test_a_folder_that_does_not_match_its_plan_makes_no_table(
    rehearsal, tmp_path, capsys, change
):
    copy = tmp_path / "copy"
    shutil.copytree(rehearsal.out, copy)
    name = change(copy)
    assert call("report", "--from", copy, "--out", tmp_path / "new") == 1
    assert name in capsys.readouterr().err
    assert not (tmp_path / "new").exists()


@pytest.mark.parametrize(
    "change, expected_words",
    [
        (lambda r: r.__setitem__("schema_version", "fcl.spike-run/v0"), ("fcl.spike-run/v0", "fcl.spike-run/v1")),
        (lambda r: r.pop("schema_version", None), ("missing", "fcl.spike-run/v1")),
    ],
)
def test_report_refuses_old_or_missing_run_schema(
    rehearsal, tmp_path, capsys, change, expected_words
):
    copy = tmp_path / "copy"
    shutil.copytree(rehearsal.out, copy)
    run = read(copy / "run.json")
    change(run)
    (copy / "run.json").write_text(json.dumps(run), encoding="utf-8")
    assert call("report", "--from", copy, "--out", tmp_path / "new") == 1
    err = capsys.readouterr().err
    for word in expected_words:
        assert word in err
    assert not (tmp_path / "new").exists()


def test_a_temporary_file_is_not_a_part(rehearsal, tmp_path):
    copy = tmp_path / "copy"
    shutil.copytree(rehearsal.out, copy)
    (copy / "parts/m0/.long.BS-1.obs.json.7.tmp").write_text("{")
    assert call("report", "--from", copy, "--out", tmp_path / "new") == 0


# --- 시작 전의 확인 --------------------------------------------------------------------


@pytest.fixture
def folders(tmp_path):
    """모델 폴더의 겉모습만: 표지와 tokenizer.json. 시작 전의 확인은 이것만 본다."""
    made = {}
    for name, tokenizer, marker in (
        ("a", "{}", True), ("b", "{}", True), ("other", '{"x": 1}', True), ("bare", "{}", False),
    ):  # fmt: skip
        made[name] = tmp_path / "models" / name
        made[name].mkdir(parents=True)
        (made[name] / "tokenizer.json").write_text(tokenizer)
        if marker:
            (made[name] / "RANDOM_INIT.json").write_text("{}")
    empty = made["empty"] = tmp_path / "models" / "empty"
    empty.mkdir()
    (empty / "RANDOM_INIT.json").write_text("{}")
    return made


def _rehearse(*models, out=None, extra=()):
    words = ["run", "--device", "cpu", "--rehearsal", "--small", *extra]
    for model in models:
        words += ["--model-dir", model]
    return words + ([] if out is None else ["--out", out])


@pytest.mark.parametrize(
    "words",
    [
        lambda f: ["run", "--device", "cpu", "--model-dir", f["a"]],
        lambda f: ["run", "--device", "cpu", "--rehearsal"],
        lambda f: _rehearse(f["bare"]),
        lambda f: _rehearse(f["a"], f["other"]),
        lambda f: _rehearse(f["empty"]),
        lambda f: _rehearse(f["a"], extra=("--only", "BS-1,BS-9")),
        lambda f: _rehearse(f["a"], extra=("--only", "BS-1,BS-1")),
        lambda f: _rehearse(f["a"], extra=("--child-timeout", "0")),
        lambda f: ["run", "--rehearsal", "--model-dir", f["a"]],  # 장치가 없다
        lambda f: ["run", "--device", "cpu"],  # 고정 모델이 로컬 cache에 없다
    ],
)
def test_a_wrong_start_makes_nothing(words, folders, tmp_path, place):
    out = tmp_path / "out"
    assert call(*words(folders), "--out", out) == 2
    assert not out.exists()
    assert list(place.iterdir()) == []


def test_without_a_place_for_the_results_nothing_starts(folders, place, capsys):
    assert call(*_rehearse(folders["a"], folders["b"])) == 2
    assert "FCL_RESULTS_DIR" in capsys.readouterr().err
    assert list(place.iterdir()) == []


@pytest.mark.parametrize("by_environ", [False, True])
def test_a_folder_that_holds_something_is_not_touched(folders, tmp_path, monkeypatch, by_environ):
    out = tmp_path / "out"
    out.mkdir()
    (out / "note.txt").write_text("mine")
    before = tree(out)
    if by_environ:
        monkeypatch.setenv("FCL_RESULTS_DIR", str(out))
    assert call(*_rehearse(folders["a"], out=None if by_environ else out)) == 2
    assert tree(out) == before


def test_results_do_not_leave_the_results_folder(folders, tmp_path, monkeypatch):
    results = tmp_path / "results"
    results.mkdir()
    monkeypatch.setenv("FCL_RESULTS_DIR", str(results))
    outside = tmp_path / "outside"
    assert call(*_rehearse(folders["a"], out=outside)) == 2
    assert not outside.exists() and list(results.iterdir()) == []
    link = results / "link"
    link.symlink_to(tmp_path)  # link를 푼 자리로 견준다
    assert call(*_rehearse(folders["a"], out=link / "outside")) == 2
    assert not outside.exists()


def test_results_do_not_go_into_the_code_folder(folders):
    inside = code_root() / "experiments/p0/spike/not-made"
    assert call(*_rehearse(folders["a"], out=inside)) == 2
    assert not inside.exists()
    assert call("report", "--from", folders["a"], "--out", inside) == 2
    assert not inside.exists()


def test_report_writes_to_a_new_folder_outside_the_source(folders, tmp_path):
    source, there = folders["a"], tmp_path / "there"
    there.mkdir()
    before = tree(source)
    assert call("report", "--from", source, "--out", source / "new") == 2
    assert call("report", "--from", source, "--out", there) == 2
    assert call("report", "--from", tmp_path / "missing", "--out", tmp_path / "new") == 2
    assert tree(source) == before
    assert list(there.iterdir()) == [] and not (tmp_path / "new").exists()


def test_the_empty_results_folder_itself_is_accepted(tmp_path):
    results = tmp_path / "results"
    results.mkdir()
    environ = {"FCL_RESULTS_DIR": str(results)}
    assert parent.results_folder(None, environ) == results
    assert parent.results_folder(str(results), environ) == results
    assert parent.results_folder(str(results / "new"), environ) == results / "new"
    assert parent.results_folder(str(tmp_path / "new"), {}) == tmp_path / "new"
    assert list(results.iterdir()) == []


# --- 근거 표시 ------------------------------------------------------------------------

PINNED = {"outcome": "ok", "weights_origin": "pinned-revision"}
RANDOM = {"outcome": "ok", "weights_origin": "random-init"}
UNKNOWN = {"outcome": "ok", "weights_origin": None}
FULL_OOM = {"outcome": "oom", "weights_origin": "pinned-revision"}
DIED = {"outcome": "error", "weights_origin": None}
LATE = {"outcome": "timeout", "weights_origin": None}


@pytest.mark.parametrize(
    "parts, expected",
    [
        ([], False),
        ([DIED, LATE], False),
        ([PINNED], True),
        ([FULL_OOM], True),
        ([DIED, PINNED], True),
        ([PINNED, RANDOM], False),
        ([UNKNOWN], False),
    ],
)
def test_what_counts_as_evidence(parts, expected):
    assert records.is_evidence(parts, clean=True, rehearsal=False, small=False) is expected


@pytest.mark.parametrize(
    "clean, rehearsal, small", [(False, False, False), (True, True, False), (True, False, True)]
)
def test_one_wrong_condition_is_enough(clean, rehearsal, small):
    assert records.is_evidence([PINNED], clean, rehearsal, small) is False


@pytest.mark.parametrize(
    "parts, clean, rehearsal, small, line",
    [
        ([PINNED], True, True, False, "무작위 초기화 소형 모델, 근거 아님"),
        ([PINNED], True, False, True, "줄인 실행, 근거 아님"),
        ([PINNED], False, False, False, "근거 아님: 코드 상태가 깨끗하지 않음"),
        ([RANDOM], True, False, False, "근거 아님: 가중치의 출처가 고정 revision이 아님"),
        ([DIED], True, False, False, "근거 아님: 값을 낸 part가 없음"),
        ([PINNED], True, False, False, "고정 revision의 가중치, 깨끗한 코드, 줄이지 않은 실행"),
    ],
)
def test_the_first_line_of_the_tables(parts, clean, rehearsal, small, line):
    assert records.headline(parts, clean, rehearsal, small) == line


# --- 환경과 한도 -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "text, cores",
    [("1100000 100000", 11), ("max 100000", "max"), ("50000 100000", 1), (None, None)],
)
def test_the_cpu_limit(tmp_path, text, cores):
    if text is not None:
        (tmp_path / "cpu.max").write_text(text + "\n")
    found = machine.read_limits(tmp_path)
    assert (found["cpu_cores"], found["unread"]) == (cores, {})


def test_a_limit_is_rounded_up(tmp_path):
    (tmp_path / "cpu.max").write_text("150000 100000\n")
    assert machine.read_limits(tmp_path)["cpu_cores"] == 2


@pytest.mark.parametrize("text, limit", [("1073741824", 1073741824), ("max", "max"), (None, None)])
def test_the_memory_limit(tmp_path, text, limit):
    if text is not None:
        (tmp_path / "memory.max").write_text(text + "\n")
    assert machine.read_limits(tmp_path)["memory_bytes"] == limit


def test_a_limit_that_cannot_be_read_is_told_apart_from_a_missing_one(tmp_path):
    (tmp_path / "cpu.max").mkdir()
    (tmp_path / "memory.max").write_text("what\n")
    assert machine.read_limits(tmp_path) == {
        "cpu_cores": None, "memory_bytes": None,
        "unread": {"cpu.max": "IsADirectoryError", "memory.max": "ValueError"},
    }  # fmt: skip


@pytest.mark.parametrize(
    "limit, affinity, threads", [(11, 48, 11), (48, 4, 4), ("max", 6, 6), (None, 6, 6)]
)
def test_the_threads_are_the_smaller_of_the_two(limit, affinity, threads):
    assert machine.thread_count(limit, affinity) == threads


def test_the_count_of_all_cpus_is_not_used(tmp_path, monkeypatch):
    (tmp_path / "cpu.max").write_text("1100000 100000\n")
    monkeypatch.setattr(machine.os, "sched_getaffinity", lambda pid: set(range(48)))
    monkeypatch.setattr(machine.os, "cpu_count", lambda: 2)
    found = machine.read_machine(parent.child_environ(os.environ), tmp_path)
    assert (found["cgroup"]["cpu_cores"], found["affinity"], found["threads"]) == (11, 48, 11)


# --- 가르기 ---------------------------------------------------------------------------


def _raising(error):
    def measure():
        raise error

    return measure


def test_only_the_cuda_error_is_out_of_memory():
    error = torch.cuda.OutOfMemoryError("CUDA out of memory")
    outcome, value, reason = child.judge(_raising(error), lambda: {"done": 3})
    assert (outcome, value, reason["name"]) == ("oom", {"done": 3}, "OutOfMemoryError")


@pytest.mark.parametrize(
    "error", [ValueError("out of memory"), RuntimeError("out of memory"), RuntimeError("broken")]
)
def test_other_errors_are_errors(error):
    outcome, value, reason = child.judge(_raising(error), lambda: {"done": 3})
    assert (outcome, value) == ("error", None)
    assert (reason["name"], reason["text"]) == (type(error).__name__, str(error))


def test_a_value_that_cannot_be_written_is_an_error():
    assert child.judge(lambda: {"rate": float("nan")})[0] == "error"
    assert child.judge(lambda: {"rate": 0.5}) == ("ok", {"rate": 0.5}, None)


def make_run(children, **changes):
    arguments = {"device": "cpu", "rehearsal": True, "small": True, **changes}
    return {
        "schema_version": parent.RUN_SCHEMA,
        "arguments": arguments,
        "fixed": {"world seeds": list(worlds.world_seeds(arguments["small"]))},
        "code": {"commit": "c" * 40, "dirty": False},
        "machine": {"facts": {"gpus": []}, "threads": 2},
        "models": [
            {"label": label, "id": "test/model", "revision": "0" * 40, "base": "local:test/model"}
            for label in children
        ],
        "children": children,
    }


@pytest.mark.parametrize(
    "error, outcome", [(torch.cuda.OutOfMemoryError("full"), "oom"), (KeyError("x"), "error")]
)
def test_a_child_that_fails_writes_its_own_part(tmp_path, monkeypatch, error, outcome):
    run = make_run({"m0": ["long.BS-1.obs"]})
    records.write_json(tmp_path / "run.json", run)

    def measure(context):
        context.so_far = {"done": 1}
        raise error

    item = replace(registry.ITEMS["BS-1"], measure=measure)
    monkeypatch.setitem(registry.ITEMS, "BS-1", item)
    assert child.measure_child(tmp_path, "m0", "long.BS-1.obs", None) == 0
    part = read(tmp_path / "parts/m0/long.BS-1.obs.json")
    records.check_part(part, "m0", "long.BS-1.obs")
    assert (part["outcome"], part["weights_origin"]) == (outcome, None)  # 모델을 열기 전이다
    assert part["value"] == ({"done": 1} if outcome == "oom" else None)
    assert part["reason"]["name"] == type(error).__name__


# --- 부모: 띄우고 기다리기 -----------------------------------------------------------------


def _gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def test_a_child_over_its_time_is_ended(tmp_path):
    ending = parent.launch(["sleep", "300"], 2, log=tmp_path / "log", environ=os.environ)
    assert ending.timed_out and 2 <= ending.elapsed_s < 30
    assert _gone(ending.pid)


def test_a_parent_that_is_ended_does_not_leave_its_child(tmp_path, monkeypatch):
    started, real = [], subprocess.Popen

    def popen(*args, **kwargs):
        started.append(real(*args, **kwargs))
        return started[-1]

    def stop(number, frame):
        raise SystemExit(128 + number)

    monkeypatch.setattr(parent.subprocess, "Popen", popen)
    before = signal.signal(signal.SIGALRM, stop)
    signal.setitimer(signal.ITIMER_REAL, 0.5)
    try:
        with pytest.raises(SystemExit):
            parent.launch(["sleep", "300"], 60, log=tmp_path / "log", environ=os.environ)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)
    assert len(started) == 1 and _gone(started[0].pid)


def test_a_child_stays_in_the_process_group_of_the_parent(tmp_path):
    words = [sys.executable, "-c", "import os; print(os.getpgid(0), os.getsid(0))"]
    parent.launch(words, 60, log=tmp_path / "log", environ=os.environ)
    assert (tmp_path / "log").read_text().split() == [str(os.getpgid(0)), str(os.getsid(0))]


def writes(
    out, run, label, name, outcome="ok", then="", *, value=None, world_hashes=None,
    worlds_source=None,
) -> list[str]:
    """part를 하나 쓰고 `then`을 하는 명령."""
    if outcome == "ok" and value is None:
        raise AssertionError("a successful fixture needs an actual saved value")
    if world_hashes is None:
        if worlds_source is not None:
            world_hashes = {
                str(world.seed): world.world_hash for world in worlds.read_worlds(worlds_source)
            }
        else:
            world_hashes = {
                str(seed): sha256(f"fixture-world-{seed}".encode()).hexdigest()
                for seed in run["fixed"]["world seeds"]
            }
    part = records.make_part(
        run, label, name, outcome=outcome, elapsed_s=1.0, weights_origin="pinned-revision",
        value=value if outcome == "ok" else None, world_hashes=world_hashes,
        reason=None if outcome == "ok" else {"kind": "exception", "name": "X", "text": "full"},
    )  # fmt: skip
    path = records.part_path(out, label, name)
    payload = out.parent / f".{label}-{name.replace('.', '-')}.payload.json"
    payload.write_text(json.dumps(part), encoding="utf-8")
    script = (
        "import os, sys; from pathlib import Path; p = Path(sys.argv[1]); payload = Path(sys.argv[2]); "
        "p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(payload.read_bytes()); payload.unlink(); "
        + then
    )
    return [sys.executable, "-c", script, str(path), str(payload)]


def run_all(out, run, commands, timeout_s=60, *, worlds_source=None):
    """부모가 하는 것처럼 자식을 모두 돌리고 합친다. 종료 코드를 돌려준다."""
    out.mkdir()
    records.write_json(out / "run.json", run)
    if worlds_source is not None:
        shutil.copyfile(worlds_source / records.WORLDS_FILE, out / records.WORLDS_FILE)
        shutil.copytree(worlds_source / records.WORLDS_DIR, out / records.WORLDS_DIR)
    children = [
        plan.Child.from_name(label, name)
        for label, names in run["children"].items()
        for name in names
    ]
    endings = parent.run_children(
        out, run, children, lambda c: commands[c.name], timeout_s, os.environ
    )
    records.write_json(out / "endings.json", endings)
    return parent.finish(out, out)


@pytest.mark.parametrize(
    "small, source_fixture", [(True, "scored_source"), (False, "full_scored_source")],
    ids=["small", "full"],
)
def test_every_child_has_one_part_and_a_failure_does_not_stop_the_next(
    tmp_path, capsys, request, small, source_fixture,
):
    source = request.getfixturevalue(source_fixture)
    out, names = tmp_path / "out", ["quick.BS-1.first", "long.BS-1.obs", "long.BS-2.no-evidence", "long.BS-2.unrelated"]
    saved_unrelated = read(source / "parts/m0/long.BS-2.unrelated.json")
    run = make_run({"m0": names}, rehearsal=False, small=small)
    run["fixed"]["world seeds"] = worlds.world_seeds(small)
    commands = {
        "quick.BS-1.first": ["sleep", "300"],
        "long.BS-1.obs": ["sh", "-c", "kill -9 $$"],
        "long.BS-2.no-evidence": ["sh", "-c", "exit 3"],
        "long.BS-2.unrelated": writes(
            out, run, "m0", "long.BS-2.unrelated", then="sys.stdout.flush(); os._exit(5)",
            value=saved_unrelated["value"], world_hashes=saved_unrelated["world_hashes"],
            worlds_source=source,
        ),
    }
    assert run_all(out, run, commands, timeout_s=3, worlds_source=source) == 1
    assert sorted(tree(out / "parts")) == sorted(["m0", *(f"m0/{name}.json" for name in names)])
    parts = {name: read(out / f"parts/m0/{name}.json") for name in names}
    told = {name: (p["outcome"], p["weights_origin"], p["value"]) for name, p in parts.items()}
    assert told == {
        "quick.BS-1.first": ("timeout", None, None),
        "long.BS-1.obs": ("error", None, None),
        "long.BS-2.no-evidence": ("error", None, None),
        "long.BS-2.unrelated": (
            "ok", "pinned-revision", saved_unrelated["value"],
        ),
    }
    assert parts["long.BS-1.obs"]["reason"] == {"kind": "signal", "signal": 9}
    assert parts["long.BS-2.no-evidence"]["reason"] == {"kind": "exit", "exit_code": 3}

    spike = read(out / "spike.json")
    rows = {row["name"]: row for row in spike["children"]}
    assert rows["long.BS-2.unrelated"]["outcome"] == "ok"
    assert rows["long.BS-2.unrelated"]["parent_saw"]["exit_code"] == 5
    assert rows["quick.BS-1.first"]["parent_saw"]["timed_out"] is True
    assert spike["items"]["BS-2"]["children"] == {"ok": 1, "oom": 0, "error": 1, "timeout": 0}
    assert spike["items"]["quick"]["children"] == {"ok": 0, "oom": 0, "error": 0, "timeout": 1}
    if small:
        assert spike["evidence"] is False  # 줄인 실행은 고정 revision이어도 근거로 치지 않는다
    else:
        assert spike["evidence"] is True
    text = (out / "tables.md").read_text(encoding="utf-8")
    assert "신호 9" in text and "종료 코드 3" in text and "종료 코드 5" in text
    assert "시간 한도 3초" in text
    lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith("[")]
    assert [line.split()[3] for line in lines] == ["timeout", "error", "error", "ok"]
    # BS-1의 자식은 모두 값 없이 끝났다: 그 파일은 근거가 아니다
    assert read(out / "BS-1.json")["evidence"] is False


def test_out_of_memory_is_a_result(tmp_path, scored_source):
    out, names = tmp_path / "out", ["long.BS-1.obs", "long.BS-2.unrelated"]
    saved_unrelated = read(scored_source / "parts/m0/long.BS-2.unrelated.json")
    run = make_run({"m0": names})
    commands = {
        names[0]: writes(out, run, "m0", names[0], outcome="oom"),
        names[1]: writes(
            out, run, "m0", names[1], value=saved_unrelated["value"],
            world_hashes=saved_unrelated["world_hashes"], worlds_source=scored_source,
        ),
    }
    assert run_all(out, run, commands, worlds_source=scored_source) == 0
    assert read(out / "spike.json")["items"]["BS-1"]["children"]["oom"] == 1
    assert "oom, X: full" in (out / "tables.md").read_text(encoding="utf-8")


def test_a_command_that_cannot_start_is_an_error_of_that_child(tmp_path):
    out, name = tmp_path / "out", "long.BS-1.obs"
    run = make_run({"m0": [name]})
    assert run_all(out, run, {name: ["/nonexistent/python"]}) == 1
    part = read(out / f"parts/m0/{name}.json")
    assert (part["outcome"], part["reason"]["name"]) == ("error", "FileNotFoundError")
    assert (out / "spike.json").exists() and (out / "tables.md").exists()


def test_a_broken_part_stops_the_tables(tmp_path, capsys):
    out, name = tmp_path / "out", "long.BS-1.obs"
    run = make_run({"m0": [name]})
    path = records.part_path(out, "m0", name)
    words = ["sh", "-c", f"mkdir -p '{path.parent}' && printf '{{' > '{path}'"]
    assert run_all(out, run, {name: words}) == 1
    assert f"m0/{name}" in capsys.readouterr().err
    assert not (out / "spike.json").exists() and not (out / "tables.md").exists()


def test_a_file_is_not_written_over(tmp_path):
    records.write_once(tmp_path / "a", b"first")
    with pytest.raises(FileExistsError):
        records.write_once(tmp_path / "a", b"second")
    assert (tmp_path / "a").read_bytes() == b"first"


# --- 부모: 처음부터 끝까지(자식만 대역) ------------------------------------------------------


@pytest.fixture
def quick_children(scored_source, monkeypatch):
    """자식은 실제 채점값을 넣은 part만 쓰는 짧은 명령으로 바꾼다."""

    def command(out, options, labels):
        def words(planned):
            run = read(out / "run.json")
            if planned.name.startswith(("quick.BS-1.", "long.BS-1.")):
                saved = read(scored_source / f"parts/m0/{planned.name}.json")
                return writes(
                    out, run, planned.model, planned.name, value=saved["value"],
                    world_hashes=saved["world_hashes"],
                )
            return writes(out, run, planned.model, planned.name)

        return words

    monkeypatch.setattr(worlds, "prepare", lambda tokenizer, out, small: True)
    monkeypatch.setattr(parent, "_measure_command", command)


def test_an_item_that_was_not_chosen_is_not_run(
    quick_children, folders, tmp_path, place, monkeypatch
):
    results = tmp_path / "results"
    results.mkdir()
    monkeypatch.setenv("FCL_RESULTS_DIR", str(results))  # --out 없이
    assert call(*_rehearse(folders["a"], folders["b"], extra=("--only", "BS-1"))) == 0
    assert list(place.iterdir()) == []
    assert read(results / "run.json")["children"] == {
        "m0": ["long.BS-1.obs", "long.BS-1.doc"], "m1": ["long.BS-1.obs", "long.BS-1.doc"],
    }  # fmt: skip
    assert not (results / "BS-2.json").exists() and not (results / "quick.json").exists()
    spike = read(results / "spike.json")
    status = {name: found["status"] for name, found in spike["items"].items()}
    assert status == {**dict.fromkeys(status, "NOT RUN"), "BS-1": "RAN"}
    assert {"quick", "BS-2"} <= set(status)
    text = (results / "tables.md").read_text(encoding="utf-8")
    assert "| BS-2 | NOT RUN | 0 | 0 | 0 | 0 |" in text
    assert "\nNOT RUN\n" in text.split("## BS-2")[1]
    ceiling = read(results / "BS-1.json")["models"]["m0"]
    assert ceiling["quick_and_long"] == {"gen": None, "choice-gen": None, "choice-pmi": None}
    assert "돌지 않음" in ceiling["quick_and_long_reason"]


def test_without_worlds_no_model_is_opened(folders, tmp_path, monkeypatch, capsys):
    def broken(*args):
        raise ValueError("no names left")

    monkeypatch.setattr(worlds, "TokenCounter", broken)
    monkeypatch.setattr(parent, "run_children", _raising(AssertionError("a child was started")))
    out = tmp_path / "out"
    assert call(*_rehearse(folders["a"], out=out)) == 1
    assert sorted(path.name for path in out.iterdir()) == ["run.json", "worlds.json"]
    assert "no names left" in read(out / "worlds.json")["reason"]["text"]
    assert "no names left" in capsys.readouterr().err


# --- 계획 -----------------------------------------------------------------------------


def _planned(capsys, *extra):
    assert call("run", "--plan", "--device", "cuda", *extra) == 0
    record = json.loads(capsys.readouterr().out)
    return record, {(c["model"], c["name"]): c["counts"] for c in record["children"]}


@pytest.mark.parametrize(
    "extra, quick, obs_pairs, doc_pairs, items",
    [((), 40, 250, 200, 200), (("--small",), 8, 10, 8, 8)],
)
def test_the_plan_reads_and_makes_nothing(capsys, place, extra, quick, obs_pairs, doc_pairs, items):
    record, counts = _planned(capsys, *extra)
    labels = [model["label"] for model in record["models"]]
    assert labels == ["SmolLM2-135M-Instruct", "SmolLM2-360M-Instruct"]
    assert all(len(model["revision"]) == 40 for model in record["models"])
    for label in labels:
        assert counts[label, "quick.BS-1.first"] == {"pairs": quick}
        assert counts[label, "long.BS-1.obs"] == {"pairs": obs_pairs}
        assert counts[label, "long.BS-1.doc"] == {"pairs": doc_pairs}
        assert counts[label, "long.BS-2.no-evidence"] == {"items": items}
        assert counts[label, "long.BS-2.unrelated"] == {"items": items}
        mine = [name for model, name in counts if model == label]
        assert len([name for name in mine if name.startswith("long.BS-1.")]) == 2
        assert len([name for name in mine if name.startswith("long.BS-2.")]) == 2
    assert list(place.iterdir()) == []


def test_only_picks_a_stage_or_an_item(capsys):
    _, counts = _planned(capsys, "--only", "BS-2")
    assert {name for _, name in counts} == {"long.BS-2.no-evidence", "long.BS-2.unrelated"}
    _, counts = _planned(capsys, "--only", "quick")
    assert {name.split(".")[0] for _, name in counts} == {"quick"}


def test_a_name_that_cannot_be_a_file_name_is_refused(monkeypatch):
    item = replace(registry.ITEMS["BS-2"], configs=lambda stage, small: ("a/b",))
    monkeypatch.setitem(registry.ITEMS, "BS-2", item)
    with pytest.raises(ValueError, match="a/b"):
        plan.plan_children(["m0"], True, None)


def test_the_long_stage_goes_item_by_item(capsys):
    record, _ = _planned(capsys, "--only", "BS-1,BS-2")
    assert [c["name"] for c in record["children"]] == [
        "long.BS-1.obs", "long.BS-1.doc", "long.BS-1.obs", "long.BS-1.doc",
        "long.BS-2.no-evidence", "long.BS-2.unrelated",
        "long.BS-2.no-evidence", "long.BS-2.unrelated",
    ]  # fmt: skip
    assert report.NOT_RUN == "NOT RUN"

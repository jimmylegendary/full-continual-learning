"""천장·바닥 보고: 표의 손 셈, 실제 run의 표, 거부, 절차서.

run은 코드가 깨끗한 사본에서 **무작위 초기화 소형 모델**(CPU)로 실제 명령이 만든다. 보이는 것은 수가 채점의 것과
같다는 것뿐이고 근거가 아니다. 등록표는 사본에서만 연다.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from experiments.p1.uj1 import ceiling_floor as cf
from fcl.bench.data.tokens import TokenCounter
from fcl.bench.eval import integrity, score
from fcl.contracts import files
from fcl.contracts.errors import ContractError, LEDGER_MISMATCH, SealError
from fcl.contracts.seal import derive_sealed_seed
from fcl.model.data_ext.worlds import make_world
from fcl.model.groups.binding import check_not_placeholder
from tests.p0 import clean_tree
from tests.p1.uj1 import test_run_uj1 as uj1

README = clean_tree.SOURCE / "experiments/p1/uj1/README.md"
CANONICAL = "/home/jimmy/repos/full-continual-learning"  # 문서의 링크가 쓰는 접두
TASKS = ["recall", "combine", "revise", "transfer", "unknown"]
RANDOM = "근거 아님(무작위 초기화)"


# --- 표: 손으로 적은 수 --------------------------------------------------------------------------


def given(arm: str, world: str, recall: tuple[int, int, int], *, rendering="obs", mode="gen",
          tiers=("in",)) -> cf.Scored:  # fmt: skip
    """과제 recall만 수가 있는 run."""
    counts = {tier: {task: recall if task == "recall" else (0, 0, 0) for task in TASKS}
              for tier in tiers}  # fmt: skip
    return cf.Scored(f"{arm}-{world}-{rendering}", arm, world, f"hash of {world}", rendering, mode,
                     counts)  # fmt: skip


TWO_WORLDS = [
    given("base", "w-1", (1, 4, 4)), given("base", "w-2", (2, 6, 6)),
    given("ctx-full", "w-1", (3, 4, 4)), given("ctx-full", "w-2", (5, 6, 6)),
]  # fmt: skip


def numbers(side: dict) -> tuple:
    return side["correct"], side["scored"], side["n"], side["accuracy"]


def test_the_sums_of_two_worlds():
    rows, not_run = cf.table(TWO_WORLDS)
    assert not_run == []
    assert [(row["rendering"], row["tier"], row["type"]) for row in rows] == [
        ("obs", "in", task) for task in TASKS
    ]
    recall = rows[0]
    assert numbers(recall["floor"]) == (3, 10, 10, 0.3)
    assert numbers(recall["ctx_full"]) == (8, 10, 10, 0.8)
    assert [(one["world_id"], *numbers(one)) for one in recall["floor"]["worlds"]] == [
        ("w-1", 1, 4, 4, 0.25), ("w-2", 2, 6, 6, 2 / 6),
    ]  # fmt: skip
    assert [(one["world_id"], one["run_id"]) for one in recall["ctx_full"]["worlds"]] == [
        ("w-1", "ctx-full-w-1-obs"), ("w-2", "ctx-full-w-2-obs"),
    ]  # fmt: skip


def test_the_text_prints_hand_calculated_rates():
    rows, not_run = cf.table(TWO_WORLDS)
    text = cf.render({
        "schema_version": cf.SCHEMA_VERSION, "rehearsal": False, "notes": [],
        "model": {
            "id": "a/b", "revision": None, "weights_origin": "pinned-revision",
            "dtype": "float32", "served_context_w": 8192, "files": {},
        },
        "worlds": [], "rows": rows, "not_run": not_run,
    })  # fmt: skip
    for line in (
        "  바닥 base: 합 3/10/10, 비율 0.300",
        "    w-2: 2/6/6, 비율 0.333 (run base-w-2-obs)",
        "  ctx-full: 합 8/10/10, 비율 0.800",
        "    w-2: 5/6/6, 비율 0.833 (run ctx-full-w-2-obs)",
    ):
        assert line in text.splitlines()


def test_the_order_of_the_runs_does_not_matter():
    assert cf.table(TWO_WORLDS[::-1]) == cf.table(TWO_WORLDS)


def test_a_cell_without_a_scored_answer_has_no_rate():
    rows, _ = cf.table([given("base", "w-1", (0, 4, 4)), given("ctx-full", "w-1", (0, 0, 4))])
    assert numbers(rows[0]["floor"]) == (0, 4, 4, 0.0)  # 틀린 것과 채점하지 않은 것은 다르다
    assert numbers(rows[0]["ctx_full"]) == (0, 0, 4, None)
    assert rows[0]["ctx_full"]["worlds"][0]["accuracy"] is None


def test_a_condition_with_one_arm_is_not_in_the_sum():
    rows, not_run = cf.table([*TWO_WORLDS, given("base", "w-3", (4, 4, 4))])
    assert rows == cf.table(TWO_WORLDS)[0]
    [one] = not_run
    assert (one["status"], one["arm"], one["world_id"]) == ("NOT RUN", "ctx-full", "w-3")
    assert (one["world_sha256"], one["rendering"], one["mode"], one["tier"]) == (
        "hash of w-3", "obs", "gen", "in",
    )  # fmt: skip
    assert "base-w-3-obs" in one["reason"]


@pytest.mark.parametrize("other", [
    {"rendering": "doc"}, {"mode": "choice-gen"}, {"world_sha256": "hash of another"},
], ids=["rendering", "mode", "world"])  # fmt: skip
def test_two_runs_of_different_conditions_are_not_a_pair(other):
    rows, not_run = cf.table(
        [given("base", "w-1", (1, 4, 4)), replace(given("ctx-full", "w-1", (3, 4, 4)), **other)]
    )
    assert rows == []
    assert sorted((one["status"], one["arm"]) for one in not_run) == [
        ("NOT RUN", "base"), ("NOT RUN", "ctx-full"),
    ]  # fmt: skip


def test_a_tier_that_one_arm_did_not_run_is_not_in_the_sum():
    rows, not_run = cf.table(
        [given("base", "w-1", (1, 4, 4), tiers=("in", "near")), given("ctx-full", "w-1", (3, 4, 4))]
    )
    assert {row["tier"] for row in rows} == {"in"}
    assert [(one["arm"], one["tier"]) for one in not_run] == [("ctx-full", "near")]


def test_the_same_arm_twice_in_one_condition_is_refused():
    again = replace(TWO_WORLDS[0], run_id="again")
    with pytest.raises(cf.FormatError, match="two runs of the arm 'base'"):
        cf.table([*TWO_WORLDS, again])
    cf.table([*TWO_WORLDS, given("base", "w-1", (1, 4, 4), rendering="doc")])  # 다른 조건이다


# --- 실제 run --------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def code(tmp_path_factory):
    return uj1.make_code(tmp_path_factory.mktemp("cf-code") / "code")


@pytest.fixture(scope="module")
def model(code, tmp_path_factory):
    return uj1.make_model(code, tmp_path_factory.mktemp("cf-model") / "model")


@pytest.fixture(scope="module")
def worlds(model, tmp_path_factory):
    """이름 → 세계 폴더."""
    root, counter = tmp_path_factory.mktemp("cf-worlds"), TokenCounter(model)
    made = {"a0": ("dev-A", 1_000_000), "a1": ("dev-A", 1_000_001), "b0": ("dev-B", 2_000_000),
            "t0": ("train", 0)}  # fmt: skip
    return {name: make_world(*what, counter, root / name).folder for name, what in made.items()}


def command(code: Path, *words: object, expected: int = 0) -> str:
    done = clean_tree.run(code, *words, timeout=900)
    assert done.returncode == expected, done.stdout[-3000:] + done.stderr[-3000:]
    return done.stdout


def session(code: Path, model: Path, world: Path, root: Path, arm: str, rendering: str,
            volume: str) -> Path:  # fmt: skip
    """세션 하나를 실제 명령으로 돌고 채점한 run 폴더."""
    on = ["--state", root / "state"]
    tiers = volume.split(",")
    lines = [["session", "start", "--group", "transformer", "--arm", arm, "--base", uj1.TINY,
              "--model-dir", model, *on, "--runs-dir", root / "runs", "--run-id", "one",
              "--world-dir", world, "--rendering", rendering, "--volume", volume,
              "--on-stop", "close"]]  # fmt: skip
    for _ in tiers:
        lines += [
            ["experience", "add", *on, "--session-file", world / files.STREAM_FILES[rendering]],
            ["experience", "close", *on],
            ["task", *on, "--set", world / files.QUESTION_FILES["gen"]],
        ]
    lines.append(["session", "stop", *on])
    root.mkdir(parents=True)
    script = root / "script.jsonl"
    script.write_text("".join(json.dumps([str(word) for word in line]) + "\n" for line in lines))
    command(code, "fcl", "script", "--file", script)
    run = root / "runs/one"
    command(code, "fcl", "report", "--run", run, "--oracle-dir", world / "oracle", "--json")
    return run


def batch(code: Path, model: Path, world: Path, runs: Path, *more: str) -> dict[tuple, Path]:
    """`fcl eval`의 (arm, 렌더링) → 채점한 run 폴더."""
    told = command(
        code, "fcl", "eval", "--suite", "tr1b", "--layer", "S", "--worlds", "dev", "--world-dir",
        world, "--base", uj1.TINY, "--model-dir", model, "--runs-dir", runs, "--json", *more,
    )  # fmt: skip
    return {(row["arm"], row["rendering"]): runs / row["run_id"] for row in json.loads(told)["runs"]}


@pytest.fixture(scope="module")
def first(code, model, worlds, tmp_path_factory):
    """dev-A의 첫 세계의 run 넷: 두 arm의 obs(세 칸)와 doc(in 칸)."""
    root = tmp_path_factory.mktemp("cf-a0")
    given = code, model, worlds["a0"]
    return {
        **batch(*given, root / "obs", "--arms", "base,ctx-full", "--rendering", "obs"),
        **batch(*given, root / "doc", "--arms", "base,ctx-full", "--rendering", "doc", "--volume", "in"),
    }


@pytest.fixture(scope="module")
def second(code, model, worlds, tmp_path_factory):
    """둘째 세계의 run 둘: 두 arm, obs, in."""
    return batch(code, model, worlds["a1"], tmp_path_factory.mktemp("cf-a1") / "runs",
                 "--arms", "base,ctx-full", "--rendering", "obs", "--volume", "in")  # fmt: skip


@pytest.fixture(scope="module")
def outside(code, model, worlds, tmp_path_factory):
    """dev-A 밖의 세계의 base run."""
    root = tmp_path_factory.mktemp("cf-outside")
    return {name: session(code, model, worlds[name], root / name, "base", "obs", "in")
            for name in ("b0", "t0")}  # fmt: skip


@pytest.fixture(scope="module")
def another_model(code, worlds, tmp_path_factory):
    """tokenizer는 같고 가중치가 다른 모델의 ctx-full run."""
    root = tmp_path_factory.mktemp("cf-model-1")
    command(code, "python", "-m", "tests.p0.tiny_model", "--out", root / "model", "--seed", 1,
            "--world-names")  # fmt: skip
    return session(code, root / "model", worlds["a0"], root / "session", "ctx-full", "obs", "in")


@pytest.fixture(scope="module")
def melete_placeholder(code, model, tmp_path_factory):
    """두 군을 연 사본의 mel-full 빈 자리 run과 그 세계."""
    root = tmp_path_factory.mktemp("cf-open")
    shutil.copytree(code, root / "code")
    uj1.open_registry(root / "code", uj1.MELETE_OPEN)
    found = uj1.run_script(root / "code", model, root / "out", "--arms", "mel-full")
    assert found.exit_code == 0, found.stderr
    return found.run("mel-full"), found.out / "world"


def argv(out: Path, runs, world_dirs) -> list[str]:
    words = [word for run in runs for word in ("--run", run)]
    words += [word for world in world_dirs for word in ("--world-dir", world)]
    return [str(word) for word in (*words, "--out", out)]


@pytest.fixture(scope="module")
def written(code, first, second, worlds, tmp_path_factory):
    """두 세계의 run 여섯으로 부른 실제 명령의 (끝, 출력 폴더). 맞는지는 시험이 본다."""
    out = tmp_path_factory.mktemp("cf-out") / "report"
    given = argv(out, [*second.values(), *first.values()], [worlds["a1"], worlds["a0"]])
    return clean_tree.run(code, "python", "-m", "experiments.p1.uj1.ceiling_floor", *given), out


def reported(written) -> tuple[dict, str]:
    """(JSON, 평문)."""
    done, out = written
    assert done.returncode == 0, done.stderr
    return (json.loads((out / "ceiling_floor.json").read_bytes()),
            (out / "ceiling_floor.txt").read_text(encoding="utf-8"))  # fmt: skip


def test_the_command_writes_two_files(written):
    done, out = written
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith(RANDOM) and "천장 NOT RUN, exit 0" in done.stdout
    assert sorted(path.name for path in out.iterdir()) == ["ceiling_floor.json", "ceiling_floor.txt"]


def counted(run: Path, tier: str, task: str) -> tuple[int, int, int]:
    """채점의 문항마다의 결과에서 다시 센 (정답, 채점, 문항)."""
    items = json.loads((run / "result.json").read_bytes())["items"]
    found = [item["category"] for item in items if (item["tier"], item["type"]) == (tier, task)]
    right = "hold_appropriate" if task == "unknown" else "correct"
    return found.count(right), len(found) - found.count("unavailable"), len(found)


def test_the_table_of_real_runs(written, first, second):
    record, _ = reported(written)
    assert list(record) == ["schema_version", "rehearsal", "model", "worlds", "rows", "not_run", "notes"]
    assert record["schema_version"] == "fcl.model.ceiling-floor/v0" and record["not_run"] == []
    cells = [(row["rendering"], row["tier"], row["type"]) for row in record["rows"]]
    places = [("obs", "in"), ("obs", "near"), ("obs", "over2"), ("doc", "in")]
    assert cells == [(*place, task) for place in places for task in TASKS]
    for row, (rendering, tier, task) in zip(record["rows"], cells, strict=True):
        runs = [first] + [second] * ((rendering, tier) == ("obs", "in"))
        for side, arm in (("floor", "base"), ("ctx_full", "ctx-full")):
            found = row[side]
            each = [counted(one[arm, rendering], tier, task) for one in runs]
            told = [(one["correct"], one["scored"], one["n"]) for one in found["worlds"]]
            assert found["arm"] == arm and sorted(told) == sorted(each)
            correct, scored, n = map(sum, zip(*each, strict=True))
            assert numbers(found) == (correct, scored, n, correct / scored if scored else None)
        ceiling = row["ceiling"]
        assert (ceiling["arm"], ceiling["status"]) == ("oracle-ctx", "NOT RUN") and ceiling["reason"]
    # 한도를 넘는 칸에서 ctx-full은 답하지 않는다: 0점이 아니라 비율이 없다
    over = [row["ctx_full"] for row in record["rows"] if row["tier"] == "over2"]
    assert over and all(side["scored"] == 0 and side["accuracy"] is None for side in over)
    assert sum(row["floor"]["scored"] for row in record["rows"]) > 0


def test_the_model_and_the_worlds_are_named(written, first, worlds):
    record, _ = reported(written)
    sealed = json.loads((first["base", "obs"] / "manifest.json").read_bytes())
    assert record["model"]["id"] == "fcl-tests/random-init-tiny"
    assert (record["model"]["revision"], record["model"]["weights_origin"]) == (None, "random-init")
    assert record["model"]["files"] == sealed["model"]["files"]
    assert [(one["seed"], one["world_sha256"]) for one in record["worlds"]] == [
        (1_000_000, files.world_hash(worlds["a0"])), (1_000_001, files.world_hash(worlds["a1"])),
    ]  # fmt: skip


def test_a_random_model_is_said_first(written):
    record, text = reported(written)
    assert record["rehearsal"] is True and record["notes"][0] == RANDOM
    assert text.splitlines()[0] == RANDOM
    # 실제 가중치의 레코드라면 그 말이 없다
    other = {**record, "rehearsal": False, "notes": record["notes"][1:]}
    assert RANDOM not in cf.render(other)


def test_the_runs_that_are_not_evidence_are_named(written, first):
    [note] = [note for note in reported(written)[0]["notes"] if note.startswith("근거 자격이 없는 run")]
    for run in first.values():
        assert f"{run.name}(weights_origin)" in note


def test_the_text_has_what_the_json_has(written):
    record, text = reported(written)
    lines = text.splitlines()
    for row in record["rows"]:
        place = lines.index(f"{row['rendering']}, {row['tier']}, {row['type']}({row['mode']})")
        block = lines[place + 1 : lines.index("", place)]
        assert len(block) == 3 + 2 * len(row["floor"]["worlds"])
        for name, side in (("바닥 base", row["floor"]), ("ctx-full", row["ctx_full"])):
            whole = f"  {name}: 합 {side['correct']}/{side['scored']}/{side['n']}, "
            [line] = [line for line in block if line.startswith(whole)]
            assert ("비율 없음" in line) == (side["accuracy"] is None)
            for one in side["worlds"]:
                start = f"    {one['world_id']}: {one['correct']}/{one['scored']}/{one['n']}, "
                assert any(x.startswith(start) and one["run_id"] in x for x in block)
        assert block[-1].startswith("  천장 oracle-ctx: NOT RUN. ")
    for note in record["notes"]:
        assert note in text
    for world in record["worlds"]:
        assert world["world_id"] in text and world["world_sha256"] in text


def test_ctx_full_is_never_called_the_ceiling(written):
    record, text = reported(written)
    for line in [*text.splitlines(), *record["notes"]]:
        assert not ("ctx-full" in line and re.search("천장|ceiling", line)), line
    for row in record["rows"]:
        assert "ctx-full" not in json.dumps(row["ceiling"], ensure_ascii=False)


def test_nothing_is_judged(written):
    record, text = reported(written)
    for told in (json.dumps(record, ensure_ascii=False), text):
        assert not re.search("PASS|FAIL|INCONCLUSIVE|통과|미달", told)
        assert "임계는 자리표시라 판정하지 않는다" in told
        assert "칸 사이를 학습곡선으로 잇지 않는다" in told
    [line] = [line for line in record["notes"] if "임계" in line]
    assert not re.search(r"\d", line)


def test_the_output_has_no_path(written, first, worlds):
    record, text = reported(written)
    for told in (json.dumps(record), text):
        for folder in (first["base", "obs"].parent, worlds["a0"].parent, clean_tree.SOURCE):
            assert str(folder) not in told


# --- 실제 run: 짝 ---------------------------------------------------------------------------------


def test_obs_and_doc_of_one_world_are_other_rows(first, worlds, tmp_path, capsys):
    """base의 obs와 ctx-full의 doc은 짝이 아니다. 거부하지 않고 둘 다 NOT RUN이다."""
    out = tmp_path / "out"
    runs = [first["base", "obs"], first["ctx-full", "doc"]]
    assert cf.main(argv(out, runs, [worlds["a0"]])) == 4
    record = json.loads((out / "ceiling_floor.json").read_bytes())
    assert record["rows"] == []
    world = files.read_world_manifest(worlds["a0"])["world_id"]
    assert sorted((one["arm"], one["world_id"], one["rendering"], one["tier"])
                  for one in record["not_run"]) == sorted(
        [("ctx-full", world, "obs", tier) for tier in ("in", "near", "over2")]
        + [("base", world, "doc", "in")]
    )  # fmt: skip
    text = (out / "ceiling_floor.txt").read_text(encoding="utf-8")
    assert f"  NOT RUN: ctx-full, 세계 {world}, obs, near(gen)" in text
    assert "exit 4" in capsys.readouterr().out


def test_real_runs_of_different_readout_modes_do_not_pair(code, model, first, worlds, tmp_path):
    world = worlds["a0"]
    full = batch(
        code, model, world, tmp_path / "runs", "--arms", "ctx-full", "--rendering", "doc",
        "--volume", "in", "--mode", "choice-gen",
    )["ctx-full", "doc"]
    out = tmp_path / "out"
    assert cf.main(argv(out, [first["base", "doc"], full], [world])) == 4
    record = json.loads((out / "ceiling_floor.json").read_bytes())
    assert record["rows"] == []
    assert sorted(
        (one["status"], one["arm"], one["rendering"], one["tier"], one["mode"])
        for one in record["not_run"]
    ) == [
        ("NOT RUN", "base", "doc", "in", "choice-gen"),
        ("NOT RUN", "ctx-full", "doc", "in", "gen"),
    ]


# --- 거부 --------------------------------------------------------------------------------------------


def editable(folder: Path, target: Path) -> Path:
    """고칠 수 있는 사본. run 폴더의 파일은 읽기 전용이다."""
    shutil.copytree(folder, target)
    for path in [target, *target.rglob("*")]:
        path.chmod(0o700 if path.is_dir() else 0o600)
    return target


def edit_json(path: Path, change) -> None:
    record = json.loads(path.read_bytes())
    change(record)
    path.write_text(json.dumps(record, ensure_ascii=False, sort_keys=True,
                               separators=(",", ":")) + "\n", encoding="utf-8")  # fmt: skip


def refuse(capsys, out: Path, runs, world_dirs) -> str:
    """종료 코드 2이고 아무것도 생기지 않았다. 오류의 글을 준다."""
    assert cf.main(argv(out, runs, world_dirs)) == 2
    assert not os.path.lexists(out)
    told = capsys.readouterr()
    assert told.out == "" and str(out.parent) not in told.err
    return told.err


@pytest.fixture
def pair(first, worlds):
    return [first["base", "obs"], first["ctx-full", "obs"]], [worlds["a0"]]


def test_a_placeholder_is_refused(melete_placeholder, first, worlds, tmp_path, capsys):
    out = tmp_path / "out"
    run, world = melete_placeholder
    # 두 폴더의 세계는 같은 것이다
    assert files.world_hash(world) == files.world_hash(worlds["a0"])
    told = refuse(capsys, out, [first["base", "obs"], run], [worlds["a0"]])
    assert "GROUP_NOT_AVAILABLE" in told and "placeholder" in told


@pytest.mark.parametrize("missing", [["result.json", "score_meta.json"], ["result.json"],
                                     ["score_meta.json"]], ids=str)  # fmt: skip
def test_a_run_that_is_not_scored_is_refused(pair, tmp_path, capsys, missing):
    (base, full), given = pair
    copy = editable(base, tmp_path / "copy")
    for name in missing:
        (copy / name).unlink()
    assert "BAD_REQUEST" in refuse(capsys, tmp_path / "out", [copy, full], given)


def append(name: str, data: bytes = b"\n"):
    def change(run: Path) -> None:
        with (run / name).open("ab") as stream:
            stream.write(data)

    return change


def in_json(name: str, *keys: str, value):
    def change(run: Path) -> None:
        def put(record):
            for key in keys[:-1]:
                record = record[key]
            assert record[keys[-1]] != value
            record[keys[-1]] = value

        edit_json(run / name, put)

    return change


CHANGED = {
    "the run manifest is broken": lambda run: (run / "manifest.json").write_bytes(b"{"),
    "DONE": append("DONE"),
    "DONE is gone": lambda run: (run / "DONE").unlink(),
    "a file of the list": append("events.jsonl"),
    "the predictions": append("outputs/predictions.jsonl"),
    "a file is gone": lambda run: (run / "totals.json").unlink(),
    "a file that is not in the list": lambda run: (run / "more.txt").write_text("x"),
    "the result": in_json("result.json", "mode", value="choice-gen"),
    "the counts of the result": in_json(
        "result.json", "tiers", "in", "by_type", "recall", "correct", value=99
    ),
    "the result is broken": lambda run: (run / "result.json").write_bytes(b"{"),
    "the carried items": append("carried.jsonl"),
    "the carried items are gone": lambda run: (run / "carried.jsonl").unlink(),
    "the hash in the scoring facts": in_json("score_meta.json", "result_sha256", value="0" * 64),
}


@pytest.mark.parametrize("what", CHANGED)
def test_a_run_that_changed_after_the_scoring_is_refused(pair, tmp_path, capsys, what):
    (base, full), given = pair
    copy = editable(base, tmp_path / "copy")
    assert cf.main(argv(tmp_path / "same", [copy, full], given)) == 0  # 사본인 것은 까닭이 아니다
    capsys.readouterr()
    CHANGED[what](copy)
    assert "LEDGER_MISMATCH" in refuse(capsys, tmp_path / "out", [copy, full], given)


def test_an_edited_sealed_run_can_be_identified_but_cannot_be_reported(pair, tmp_path, capsys):
    (base, full), given = pair
    copy = editable(base, tmp_path / "copy")
    in_json("manifest.json", "execution", "seeds", "harness_seed", value=7)(copy)
    assert check_not_placeholder(copy) == check_not_placeholder(base)
    told = refuse(capsys, tmp_path / "out", [copy, full], given)
    assert "LEDGER_MISMATCH" in told and "scoring files are of another run" in told


@pytest.mark.parametrize("field", ["stream_match", "question_match"])
@pytest.mark.parametrize("value", [False, None])
def test_scoring_requires_both_comparisons_to_match(pair, tmp_path, field, value):
    (base, _), _ = pair
    copy = editable(base, tmp_path / "copy")
    meta_path = copy / integrity.SCORE_META_FILE
    meta = score.read_meta(meta_path)
    assert meta[field] is True
    differences = {
        "stream_match": {"kind": "piece", "tier": None, "position": 1},
        "question_match": {"kind": "answer", "item_id": "example", "tier": "in"},
    }
    meta[field] = value
    meta[field.replace("_match", "_difference")] = differences[field] if value is False else None
    blockers = set(meta["evidence_blockers"])
    blockers.add(field)
    meta["evidence_blockers"] = [name for name in score.BLOCKERS if name in blockers]
    meta["evidence_eligible"] = not meta["evidence_blockers"]
    score.write_meta(meta_path, meta)
    run = integrity.open_run(copy)
    score.write_comparison_proof(copy / integrity.SCORE_COMPARISONS_FILE, run, meta)
    _, checked = score.check_scored(run)
    assert checked[field] is value

    with pytest.raises(ContractError) as error:
        cf.read_scoring(copy)
    assert error.value.code == LEDGER_MISMATCH and field in error.value.message


def test_scoring_rejects_an_isolated_comparison_edit(pair, tmp_path):
    (base, _), _ = pair
    copy = editable(base, tmp_path / "copy")
    in_json(integrity.SCORE_META_FILE, "stream_match", value=False)(copy)
    run = integrity.open_run(copy)

    with pytest.raises(ContractError) as error:
        score.check_scored(run)
    assert error.value.code == LEDGER_MISMATCH
    assert "score metadata does not match the verified score" in error.value.message


def test_all_scores_are_checked_before_any_world_is_read(pair, tmp_path, capsys):
    (base, full), _ = pair
    copy = editable(full, tmp_path / "copy")
    append("events.jsonl")(copy)
    told = refuse(capsys, tmp_path / "out", [base, copy], [tmp_path / "missing-world"])
    assert "LEDGER_MISMATCH" in told and "changed after it was scored" in told


def test_an_invalid_run_is_refused(code, pair, worlds, tmp_path, capsys):
    """예측 한 줄을 지우고 다시 채점한 것: 채점은 지금의 그 run의 것이지만 INVALID다."""
    (base, full), given = pair
    copy = editable(base, tmp_path / "copy")
    path = copy / "outputs/predictions.jsonl"
    path.write_bytes(b"".join(path.read_bytes().splitlines(keepends=True)[1:]))
    command(code, "fcl-eval", "score", "--run-dir", copy, "--oracle-dir", worlds["a0"] / "oracle",
            "--mode", "gen", expected=3)  # fmt: skip
    told = refuse(capsys, tmp_path / "out", [copy, full], given)
    assert "LEDGER_MISMATCH" in told and "INVALID" in told


@pytest.mark.parametrize("changes", [
    {"rehearsal": False}, {"weights_origin": "pinned-revision"},
    {"rehearsal": False, "weights_origin": "pinned-revision"},
], ids=["rehearsal", "weights_origin", "both"])  # fmt: skip
def test_an_origin_that_is_not_that_of_the_run_is_refused(pair, tmp_path, capsys, changes):
    (base, full), given = pair
    copy = editable(base, tmp_path / "copy")
    edit_json(copy / "score_meta.json", lambda record: record.update(changes))
    told = refuse(capsys, tmp_path / "out", [copy, full], given)
    assert "LEDGER_MISMATCH" in told and "score metadata does not match the verified score" in told


def rehashed(world: Path) -> None:
    """질문 파일을 고치고 manifest의 hash를 그것에 맞춘 세계: seed, 판, tokenizer가 모두 그대로다."""
    path = world / files.QUESTION_FILES["gen"]
    path.write_bytes(path.read_bytes() + b"\n")
    name = files.QUESTION_FILES["gen"]
    hashes = files.file_hashes(world)

    def put(record):
        record["world_sha256"] = files.world_hash(world)
        if name in record["files"]:
            record["files"][name] = hashes[name]

    edit_json(world / "world_manifest.json", put)


def test_a_world_that_is_not_that_of_the_run_is_refused(pair, worlds, tmp_path, capsys):
    runs, _ = pair
    told = refuse(capsys, tmp_path / "out", runs, [worlds["a1"]])
    assert "LEDGER_MISMATCH" in told and "not among the given" in told
    copy = editable(worlds["a0"], tmp_path / "world")
    rehashed(copy)
    assert files.read_world_manifest(copy)["world_sha256"] == files.world_hash(copy)
    told = refuse(capsys, tmp_path / "out", runs, [copy])
    assert "LEDGER_MISMATCH" in told and "not among the given" in told


WORLD_EDITS = {
    "a file": lambda world: (world / files.QUESTION_FILES["gen"]).open("ab").write(b"\n"),
    "the seed": lambda world: edit_json(
        world / "world_manifest.json", lambda record: record.update(seed=1_000_001)
    ),
    "the generator": lambda world: edit_json(
        world / "world_manifest.json", lambda record: record.update(generator_version="hand-0.1")
    ),
    "the tokenizer": lambda world: edit_json(
        world / "world_manifest.json", lambda record: record["tokenizer"].update(sha256="0" * 64)
    ),
}


@pytest.mark.parametrize("what", WORLD_EDITS)
def test_a_world_folder_that_was_edited_is_refused(pair, worlds, tmp_path, capsys, what):
    copy = editable(worlds["a0"], tmp_path / "world")
    WORLD_EDITS[what](copy)
    assert "LEDGER_MISMATCH" in refuse(capsys, tmp_path / "out", pair[0], [copy])


def test_a_changed_world_id_is_refused_even_with_the_same_world_hash(pair, tmp_path, capsys):
    runs, (world,) = pair
    copy = editable(world, tmp_path / "world")
    in_json("world_manifest.json", "world_id", value="another-world")(copy)
    assert files.world_hash(copy) == files.world_hash(world)
    told = refuse(capsys, tmp_path / "out", runs, [copy])
    assert "LEDGER_MISMATCH" in told and "world_id" in told


def test_runs_of_two_models_are_refused(first, another_model, worlds, tmp_path, capsys):
    told = refuse(capsys, tmp_path / "out", [first["base", "obs"], another_model], [worlds["a0"]])
    assert "LEDGER_MISMATCH" in told and "models differ in files" in told


def test_runs_with_only_a_different_served_context_are_refused(
    code, model, first, worlds, tmp_path, capsys,
):
    world = worlds["a0"]
    base = first["base", "doc"]
    full = batch(
        code, model, world, tmp_path / "runs", "--arms", "ctx-full", "--rendering", "doc",
        "--volume", "in", "--served-w", "8191",
    )["ctx-full", "doc"]
    left, right = [json.loads((run / "manifest.json").read_bytes()) for run in (base, full)]
    assert left["model"] == right["model"]
    assert [run["execution"]["harness"]["served_context_w"] for run in (left, right)] == [8192, 8191]
    told = refuse(capsys, tmp_path / "out", [base, full], [world])
    assert "LEDGER_MISMATCH" in told and "models differ in served_context_w" in told


def test_the_same_arm_twice_is_refused(pair, tmp_path, capsys):
    (base, full), given = pair
    told = refuse(capsys, tmp_path / "out", [base, full, base], given)
    assert "BAD_REQUEST" in told and "two runs of the arm 'base'" in told


@pytest.mark.parametrize("name", ["b0", "t0"])
def test_a_run_of_another_partition_is_refused(outside, worlds, tmp_path, capsys, name):
    """manifest의 분할만 dev-A처럼 고친 사본도 세계 ID와 대조해 거부한다."""
    copy = editable(worlds[name], tmp_path / "world")

    def disguise(record):
        record.update(split="dev", seed=1_000_000)
        record["parameters"]["seed_range"] = "dev-A"

    edit_json(copy / "world_manifest.json", disguise)
    assert files.world_hash(copy) == files.world_hash(worlds[name])
    with pytest.raises(cf.ContractError) as mismatch:
        cf.check_world(copy, "dev-A", 1_000_000)
    assert mismatch.value.code == cf.LEDGER_MISMATCH and "world_id" in mismatch.value.message
    for folder in (worlds[name], copy):
        told = refuse(capsys, tmp_path / "out", [outside[name]], [folder])
        assert "BAD_REQUEST" in told and "is not in dev-A" in told


def test_world_folders_that_are_left_over_are_refused(pair, worlds, tmp_path, capsys):
    runs, given = pair
    assert "none of the runs" in refuse(capsys, tmp_path / "out", runs, [*given, worlds["a1"]])
    assert "given twice" in refuse(capsys, tmp_path / "out", runs, [*given, *given])


def test_a_sealed_world_folder_is_refused_even_when_no_run_uses_it(pair, worlds, tmp_path, capsys):
    runs, given = pair
    copy = editable(worlds["a1"], tmp_path / "world")
    digest, index = "ab" * 32, 0
    edit_json(copy / "world_manifest.json", lambda record: record.update(
        split="sealed", seal={"manifest_sha256": digest, "index": index},
        seed=derive_sealed_seed(digest, index),
    ))  # fmt: skip
    assert files.read_world_manifest(copy)["split"] == "sealed"
    told = refuse(capsys, tmp_path / "out", runs, [*given, copy])
    assert "SEAL_INVALID" in told and "sealed" in told


@pytest.mark.parametrize("change", [
    pytest.param({"split": "sealed"}, id="split-sentinel"),
    pytest.param({"seal": {"manifest_sha256": "ab" * 32, "index": 0}}, id="seal-sentinel"),
])
def test_read_worlds_rejects_raw_seal_sentinels_before_manifest_validation(worlds, tmp_path, change):
    copy = editable(worlds["a0"], tmp_path / "world")
    manifest = files.read_world_manifest(copy)
    (copy / files.WORLD_MANIFEST_NAME).write_text(
        json.dumps(manifest | change), encoding="utf-8"
    )

    with pytest.raises(SealError, match="sealed"):
        cf.read_worlds([copy])
    with pytest.raises(SealError, match="sealed"):
        cf.check_world(copy, "dev-A", 1_000_000)


def test_the_place_of_the_output(pair, tmp_path, capsys):
    runs, given = pair
    for folder in (runs[0], given[0]):
        before = sorted(folder.iterdir())
        assert cf.main(argv(folder / "out", runs, given)) == 2
        assert sorted(folder.iterdir()) == before
    there = tmp_path / "there"
    there.mkdir()
    assert cf.main(argv(there, runs, given)) == 2 and list(there.iterdir()) == []
    assert "--out" in capsys.readouterr().err


def test_folders_that_are_not_there_are_refused(pair, tmp_path, capsys):
    runs, given = pair
    refuse(capsys, tmp_path / "out", [tmp_path / "none"], given)
    refuse(capsys, tmp_path / "out", runs, [tmp_path / "none"])


@pytest.mark.parametrize("words", [[], ["--run", "a", "--out", "b"], ["--world-dir", "a", "--out", "b"],
                                   ["--run", "a", "--world-dir", "b", "--out", "c", "--threshold", "1"]])
def test_other_arguments_are_refused(words, capsys):
    with pytest.raises(SystemExit) as stop:
        cf.main(words)
    assert stop.value.code == 2 and "usage" in capsys.readouterr().err


# --- 절차서 ------------------------------------------------------------------------------------------


def procedure(values: dict[str, str]) -> list[tuple[int, list[str]]]:
    """절차서의 명령마다 (적힌 종료 코드, `values`를 넣은 인자의 목록)."""
    [block] = re.findall(r"```bash\n(.*?)```", README.read_text(encoding="utf-8"), re.DOTALL)
    names, found, code = [], [], None
    for line in block.replace("\\\n", " ").splitlines():
        if not line.strip():
            continue
        if line.startswith("#"):
            [code] = re.findall(r"예상 종료 코드: (\d+)", line)
        elif assigned := re.fullmatch(r"(?:export )?([A-Z_]+)=(.*)", line):
            assert not found, "the values come before the commands"
            names.append(assigned[1])
        else:
            for name, value in values.items():
                line = line.replace(f"${name}", value)
            found.append((int(code), shlex.split(line)))
            code = None  # 명령마다 적는다
    assert names == [*values, "PYTHONDONTWRITEBYTECODE"]
    return found


VALUES = {"MODEL": "/x/model", "BASE": "local:a/b@" + "0" * 40, "OUT": "/x/out"}


def test_every_command_of_the_procedure_can_be_read():
    commands = procedure(VALUES)
    assert [code for code, _ in commands] == [0, 0, 4, 4, 0, 0, 0, 0]
    modules = [words[2] for _, words in commands if words[0].endswith("/python")]
    assert modules == ["fcl.model.groups.binding", "fcl.model.data_ext", "experiments.p1.uj1.run_uj1",
                       "experiments.p1.uj1.ceiling_floor"]  # fmt: skip
    [e2e] = [words for _, words in commands if words[:3] == [
        ".venv/bin/python", "-m", "experiments.p1.uj1.run_uj1",
    ]]
    place = e2e.index("--arms")
    assert e2e[place + 1] == "base,ctx-full,hope,mel-full"
    for _, words in commands:
        assert not [word for word in words if "$" in word or "<" in word], words


def test_the_options_of_the_procedure_are_those_of_the_commands():
    environ = {**clean_tree.environ(clean_tree.SOURCE), "COLUMNS": "200"}
    for _, words in procedure(VALUES):
        program = clean_tree.VENV_BIN / Path(words[0]).name
        assert words[0] == f".venv/bin/{program.name}"
        size = 3 if program.name == "python" else next(
            place for place, word in enumerate(words) if word.startswith("--")
        )
        asked = subprocess.run([program, *words[1:size], "--help"], cwd=clean_tree.SOURCE, env=environ,
                               capture_output=True, text=True, timeout=120)  # fmt: skip
        assert asked.returncode == 0, asked.stderr
        options = [word for word in words[size:] if word.startswith("--")]
        assert options or words[2].endswith("binding")
        for option in options:
            assert re.search(rf"(?<![\w-]){option}(?![\w-])", asked.stdout), (words, option)


def test_the_procedure_says_what_it_must():
    text = README.read_text(encoding="utf-8")
    heads = ["준비", "명령의 차례", "HOPE 무작위 초기화 CPU rehearsal", "확인할 칸",
             "저장소에 넣는 것과 넣지 않는 것", "말할 수 있는 것과 없는 것"]
    assert re.findall(r"^## (.*)$", text, re.MULTILINE) == heads
    for said in (
        "실제 가중치에서는 `--model-dir`과 `--base`를 함께 바꾼다",
        "빈 자리(`mel-full`)의 원장 줄을 저장소의 원장에 붙이지 않는다",
        "기본 등록표는 hope-only다",
        "`hope`는 `ARM_NOT_AVAILABLE`, `mel-full`은 `GROUP_NOT_AVAILABLE`로 NOT RUN이다",
        "both-open 표에서는 `mel-full`이 PLACEHOLDER다",
        "E2E. 예상 종료 코드: 4 (hope와 mel-full은 NOT RUN)",
        "이 절차에 적힌 종료 코드로 끝난 실행의 폴더만 보고에 쓴다.",
        "`evidence_blockers`", "`random-init`이면 근거가 아니다", "걸리는 시간은 정하지 않았다",
        "`model_records.jsonl`", "`check_against_ledger`",
    ):  # fmt: skip
        assert said in text, said


def test_the_hope_rehearsal_text_lists_both_runs():
    text = README.read_text(encoding="utf-8")
    [block] = re.findall(r"```text\n(.*?)```", text, re.DOTALL)
    assert "tests.p0.tiny_model --out \"$MODEL\" --seed 0 --world-names" in block
    assert "--out \"$OUT_SINGLE\" --arms hope-nosleep" in block
    assert "--out \"$OUT_DEFAULT\"" in block
    assert "hope-nosleep만 실행. 예상 종료 코드: 0" in block
    assert "기본 5-arm. 예상 종료 코드: 4" in block


def test_the_procedure_can_be_public():
    text = README.read_text(encoding="utf-8")
    links = re.findall(r"\[([^\]]*)\]\(([^)]*)\)", text)
    assert links
    for name, target in links:
        path = target.removeprefix(f"{CANONICAL}/")
        assert path != target and Path(path).name == name
        assert (clean_tree.SOURCE / path).is_file(), target
    rest = text.replace(f"]({CANONICAL}/", "](")
    assert not re.search(r"/home/|/mnt/|/root/|/tmp/|~/|\bUSD\b|\d+\.\d+\.\d+\.\d+|https?://", rest)
    cells = [line for line in text.splitlines() if line.startswith("|")]
    assert cells and not [line for line in cells if "$" in line or re.search(r"</?\w", line)]

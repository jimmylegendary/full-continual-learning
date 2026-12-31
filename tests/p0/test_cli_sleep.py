"""Sleep과 store의 시험: 낱 명령, `fcl script`, 묶음 실행, 그리고 시험의 군이 명령에서 채점까지 가는 길.

- 군은 시험의 것이고(`path_group`) 제품의 등록표에는 없다. 실제 `.venv/bin/fcl`로는 이 군을 열 수 없어 이 파일의
  시험은 모두 `main`을 **같은 프로세스에서** 부른다. 등록표는 시험 하나 동안만 넓히고 끝에 앞과 같은지 본다.
- runtime은 다른 프로세스이고(`path_group_runtime`) backend는 진짜 torch, 모델은 **무작위 초기화 소형 모델**이다.
  채점(`fcl-eval`)도 제품처럼 다른 프로세스다. 보이는 것은 명령과 기록의 동작뿐이고, 답이 나아진다는 것도 phase
  종료의 근거도 아니다. 실제 가중치와 GPU에서는 돌지 않았다.
"""

from __future__ import annotations

import copy
import dataclasses
import json
import shutil
from array import array
from pathlib import Path

import pytest

from fcl.cli import commands, transport
from fcl.contracts import errors, files, registry
from fcl.contracts.canon import root_id
from fcl.runtime import manifest as records
from tests.p0 import (
    path_group, path_group_runtime as path_runtime, runtime_doubles as doubles, tiny_model,
)  # fmt: skip
from tests.p0.test_cli_eval import asking, read
from tests.p0.test_cli_journey import (  # fixture도 함께 가져온다
    PLACE, TINY, Cli, f1, lines, marked, nothing_left, questions, rewrite_manifest, sent,
    starting, stream, worlds,
)  # fmt: skip
from tests.p0.test_cli_script import Script

__all__ = ["f1", "lines", "worlds"]

GROUP, ARM = path_runtime.GROUP, path_runtime.ARM
REOPENED = "투입이 다시 열렸다"


class PathCli(Cli):
    """이 프로세스에서 부르는 `fcl`과, 시험의 군을 여는 runtime 프로세스."""

    def __init__(self, root: Path, model: Path, *, adapter="PathGroup", link=transport.FifoLink):
        super().__init__(root)
        self.link = link(command=(*path_runtime.RUNTIME, "--adapter", adapter))
        (root / "model").rmdir()
        (root / "model").symlink_to(model)
        self.temporary = root / "tmp"  # runtime과 채점 프로세스의 임시 폴더가 생기는 자리
        self.temporary.mkdir()
        self.environ["TMPDIR"] = str(self.temporary)

    def start(self, *extra, code=0, group=GROUP, arm=ARM, **names) -> dict:
        given = starting(self, *PLACE, *extra, group=group, arm=arm, base=TINY, **names)
        return self.run(*given, code=code)

    def add(self, text="The mill opened in spring.") -> str:
        """세계 없는 세션에 조각 하나를 넣고 그 root ID를 돌려준다."""
        path = self.root / "piece.txt"
        path.write_text(text)
        return self.on("experience", "add", "--file", path, "--kind", "obs")["pieces"][0]["root_id"]

    def ask(self) -> dict:
        return self.on("ask", "--question", "When did the mill open?")

    def store(self, action: str, *item, code=0) -> dict:
        return self.on("store", action, *item, code=code)

    def eval(self, world: Path, *extra, arm=ARM, runs="runs", code=0) -> tuple[dict, Path]:
        """문서 렌더링으로 도는 `fcl eval`의 결과 한 줄과 그 run 폴더."""
        runs, group = self.root / runs, GROUP if arm == ARM else "transformer"
        data = self.run(*asking(world, self.root / "model", "--runs-dir", runs, "--group",
                                group, "--arms", arm, "--rendering", "doc", *extra), code=code)  # fmt: skip
        (row,) = data["runs"]
        return row, runs / row["run_id"]

    def score(self, run: Path, world: Path) -> tuple[int, dict]:
        """`fcl-eval score`를 다른 프로세스로 부른 종료 코드와, 결과와 채점 기록을 합친 것."""
        code = commands._evaluate(
            ("score", "--run-dir", run, "--oracle-dir", world / "oracle", "--mode", "gen"),
            commands.Context(self.link, self.environ, ()),
        )
        return code, scored(run)


@pytest.fixture(scope="module")
def model(tmp_path_factory) -> Path:
    folder = tmp_path_factory.mktemp("path-model") / "model"
    tiny_model.main(["--out", str(folder), "--seed", "0"])
    return folder


@pytest.fixture
def opened():
    """시험 하나 동안 이 프로세스의 등록표를 넓힌다. 끝나면 앞과 같다."""
    tables = (registry.GROUP_ADAPTERS, registry.ARMS)
    before = copy.deepcopy(tables)
    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(registry.GROUP_ADAPTERS, GROUP, path_runtime.adapter_path("PathGroup"))
        patch.setitem(registry.ARMS[GROUP], ARM, None)
        yield
    assert tables == before
    assert GROUP not in registry.GROUP_ADAPTERS and registry.ARMS[GROUP][ARM] == "P1"


@pytest.fixture
def path_cli(tmp_path, model, opened):
    """`PathCli`를 만든다. 끝나면 띄운 프로세스도 임시 폴더의 파일도 남지 않는다."""
    made = []

    def make(folder="", **options) -> PathCli:
        root = tmp_path / folder
        root.mkdir(exist_ok=True)
        made.append(PathCli(root, model, **options))
        return made[-1]

    yield make
    left = [(marked(found.mark), doubles.tree(found.temporary)) for found in made]
    for found in made:
        found.close()
    assert left == [([], {})] * len(made)


@pytest.fixture(scope="module")
def uneven(f1, tmp_path_factory) -> Path:
    """칸마다 조각과 문항의 수가 다른 작은 세계. ex-f1에서 문서 렌더링의 칸만 다시 자른다.

    손으로 센 것: in은 조각 1과 문항 1. near는 조각 1(새 조각 0)과 문항 2. over2는 남은 조각 전부(새 조각이
    하나 이상)와 문항 3. 문항은 over2에서 묻던 것의 앞 셋이고, 칸의 정답은 over2의 것이다.
    """
    folder = Path(shutil.copytree(f1, tmp_path_factory.mktemp("uneven") / "world"))
    items = files.read_items(folder / files.ITEMS_FILE)
    whole = len(doubles.lines(stream(folder)))
    assert whole > 1
    last = files.cell_key("doc", "over2")
    asked = files.cell_item_ids(items, "doc", "over2")[:3]
    counts = {"in": (1, 1), "near": (1, 2), "over2": (whole, 3)}
    cuts = files.read_cuts(folder / files.CUTS_FILE)
    cuts["doc"] = {tier: {"pieces": pieces, "item_ids": list(asked[:number])}
                   for tier, (pieces, number) in counts.items()}  # fmt: skip
    files.write_cuts(folder / files.CUTS_FILE, cuts)
    changed = []
    for item in items:
        own = {files.cell_key("doc", tier) for tier in counts
               if item.item_id in cuts["doc"][tier]["item_ids"]}  # fmt: skip
        gold = {
            cell: item.gold_by_cell[last if cell in own else cell] for cell in files.CELLS
            if cell in own or (cell in item.valid_cells and not cell.startswith("doc"))
        }  # fmt: skip
        changed.append(dataclasses.replace(item, valid_cells=tuple(gold), gold_by_cell=gold))
    files.write_items(folder / files.ITEMS_FILE, changed)
    rewrite_manifest(folder)
    return folder


def segments(run: Path) -> list[tuple[str, str | None]]:
    """장부의 구간과 그 칸을 난 차례로. 세션의 준비에는 칸이 없다."""
    rows = [row for row in doubles.lines(run / "metrics.jsonl") if row["row_type"] == "segment"]
    return [(row["segment"], None if row["segment"] == "prep" else row["tier"]) for row in rows]


def scored(run: Path) -> dict:
    return {**read(run / "score_meta.json"), **read(run / "result.json")}


def done(run: Path) -> str:
    return records.read_done(run)["status"]


# --- 낱 명령 ------------------------------------------------------------------------------------------


def test_the_sleep_and_store_commands(path_cli, lines):
    found = path_cli()
    found.start()
    root = found.add()
    # 투입이 열려 있을 때
    slept = found.on("sleep")
    assert slept["state_size"]["records"] == 1 and len(slept["state_digest"]) == 64
    assert not any(REOPENED in note for note in slept["notes"])
    assert found.store("ls")["items"] == [{"item_id": root, "layer": "resident"}]
    assert found.store("show", root)["items"] == [{"item_id": root, "layer": "resident"}]
    moved = found.store("offload", root)
    assert moved["items"] == [{"item_id": root, "layer": "lowered"}]
    assert found.on("session", "status")["state_digest"] == slept["state_digest"]  # 층은 답에 닿지 않는다
    assert moved["state_size"]["store_bytes"]["lowered"] > 0
    assert found.store("ls")["items"] == [{"item_id": root, "layer": "lowered"}]
    found.store("load", root)
    assert found.store("ls")["items"] == [{"item_id": root, "layer": "resident"}]
    assert not [payload for _, payload in sent(lines) if "reopen" in payload]

    # 과제 뒤의 조회는 투입을 열지 않아 곧바로 다시 묻는다
    found.on("experience", "close")
    found.ask()
    lines.clear()
    for argv in (("ls",), ("show", root)):
        shown = found.store(*argv)
        assert not any(REOPENED in note for note in shown.get("notes", ()))
        found.ask()
    reads = [payload for op, payload in sent(lines) if op == "store"]
    assert reads == [{"action": "ls"}, {"action": "show", "item_id": root}]

    # 과제 뒤의 Sleep과 이동은 투입을 다시 연다
    for op, payload, argv in (
        ("sleep", {}, ("sleep",)),
        ("store", {"action": "offload", "item_id": root}, ("store", "offload", root)),
        ("store", {"action": "load", "item_id": root}, ("store", "load", root)),
    ):
        lines.clear()
        first = found.on(*argv)["notes"][0]
        assert REOPENED in first and "experience close" in first and "과제" in first
        assert sent(lines) == [(op, {**payload, "reopen": True})]
        error = found.on("ask", "--question", "When?", code=2)["error"]
        assert error["code"] == errors.FEED_NOT_CLOSED
        found.on("experience", "close")
        found.ask()
    # 사람이 읽는 출력도 같은 값을 보인다
    code, out, _ = found.call("store", "ls", "--state", found.state())
    assert code == 0 and root in out and "resident" in out
    found.on("session", "stop")
    assert nothing_left(found)


def test_a_group_without_the_ability_refuses_the_commands(path_cli):
    found = path_cli()
    found.start(group="transformer", arm="base")
    root = found.add()
    asked = (("sleep",), ("store", "ls"), ("store", "show", root), ("store", "offload", root),
             ("store", "load", root))  # fmt: skip
    for closed in (False, True):  # 닫힌 뒤에도 FEED_CLOSED가 아니다
        for argv in asked:
            assert found.on(*argv, code=2)["error"]["code"] == errors.UNSUPPORTED_OP, (closed, argv)
        if not closed:
            found.on("experience", "close")
        found.ask()
    found.on("session", "stop")
    assert nothing_left(found)


def test_ask_with_probe_says_it_is_not_scored(path_cli, lines):
    found = path_cli()
    assert "fork_probe" in found.start()["capabilities"]
    found.add()
    asked = ("ask", "--question", "When did the mill open?")
    before = found.on("session", "status")["state_digest"]
    lines.clear()
    told = found.on(*asked, "--probe")  # 투입을 닫기 앞이다
    ((op, payload),) = [one for one in sent(lines) if one[0] != "status"]
    assert op == "fork_probe" and set(payload) == {"questions", "mode"}
    (answer,) = told["answers"]
    assert answer["item_id"] == payload["questions"][0]["item_id"] and "raw_text" in answer
    assert len(told["notes"]) == 1
    note = told["notes"][0]
    for part in ("복사본", "예측 파일", "채점", "들지 않는다", "원시 출력", "비용", "남는다"):
        assert part in note
    assert found.on("session", "status")["state_digest"] == before
    assert found.on(*asked, code=2)["error"]["code"] == errors.FEED_NOT_CLOSED

    found.on("experience", "close")
    plain = found.on(*asked)
    assert set(plain) == {"cell", "readout_mode", "answers"}  # 앞과 같다
    again = found.on(*asked, "--probe")
    assert set(again) == {*plain, "notes"} and again["cell"] == plain["cell"]
    shown = [{**one["answers"][0], "usage": None} for one in (plain, again)]
    assert shown[0]["raw_text"] == shown[1]["raw_text"]
    code, out, _ = found.call(*asked, "--probe", "--state", found.state())
    assert code == 0 and note in out
    found.on("session", "stop")
    outputs = found.run_dir() / "outputs"
    assert len(doubles.lines(outputs / "predictions.jsonl")) == 1
    assert doubles.lines(outputs / "reasks.jsonl") == []
    assert nothing_left(found)


def test_a_group_without_the_ability_refuses_a_probe(path_cli):
    found = path_cli()
    found.start(group="transformer", arm="base")
    error = found.on("ask", "--question", "When?", "--probe", code=2)["error"]
    assert error["code"] == errors.UNSUPPORTED_OP
    found.on("session", "stop")


# --- checkpoint ---------------------------------------------------------------------------------------


def learned(root: Path, name: str, value: float) -> Path:
    """시험의 군이 읽는 checkpoint. 학습한 것이 아니라 한 값으로 채운 A다."""
    path = root / "a-place-of-the-test" / name
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(array("f", [value] * (path_group.RANK * path_group.INPUTS)).tobytes())
    return path


def test_a_session_goes_on_with_the_bytes_of_its_checkpoint(path_cli, tmp_path, monkeypatch):
    found = path_cli()
    path = learned(tmp_path, "outer-weights-of-the-test.bin", 0.1)
    other = learned(tmp_path, "another-of-the-test.bin", 0.2)
    digest = records.sha256_file(path)
    monkeypatch.chdir(path.parent)
    started = found.start("--checkpoint", path.name)  # 상대 경로는 이 명령의 자리에서 푼다
    assert started["checkpoint_sha256"] == digest
    found.add()
    found.on("session", "stop")
    before = doubles.tree(found.run_dir())

    def resume(*extra, code=0):
        return found.run("session", "resume", "--state", found.state(), "--run", found.run_dir(),
                         "--model-dir", found.root / "model", *extra, code=code)  # fmt: skip

    left_out = resume(code=2)["error"]
    assert left_out["code"] == errors.BAD_REQUEST and "--checkpoint" in left_out["message"]
    assert resume("--checkpoint", other, code=2)["error"]["code"] == errors.REVISION_MISMATCH
    assert doubles.tree(found.run_dir()) == before
    renamed = path.rename(path.with_name("renamed-of-the-test.bin"))
    opened = resume("--checkpoint", renamed, "--on-stop", "close")
    assert opened["checkpoint_sha256"] == digest
    found.on("experience", "close")
    found.ask()
    found.on("session", "stop")
    assert done(found.run_dir()) == "OK"
    kept = [data for folder in (found.run_dir(), found.state()) for data in
            doubles.tree(folder).values() if data is not None]  # fmt: skip
    assert not [data for data in kept if b"of-the-test" in data]
    assert nothing_left(found)


def test_a_session_without_a_checkpoint_does_not_go_on_with_one(path_cli, tmp_path):
    found = path_cli()
    assert found.start()["checkpoint_sha256"] is None
    found.add()
    found.on("session", "stop")
    given = learned(tmp_path, "one.bin", 0.1)
    error = found.run("session", "resume", "--state", found.state(), "--run", found.run_dir(),
                      "--model-dir", found.root / "model", "--checkpoint", given, code=2)  # fmt: skip
    assert error["error"]["code"] == errors.REVISION_MISMATCH


def test_the_batch_compares_a_checkpoint_by_its_hash(path_cli, f1, tmp_path):
    found = path_cli(link=transport.PipeLink)
    path = learned(tmp_path, "one.bin", 0.1)
    cell = ("--volume", "in")
    row, run = found.eval(f1, *cell, "--checkpoint", path)
    digest = records.sha256_file(path)
    sealed = {"id": f"sha256-{digest[:16]}", "sha256": digest}
    assert read(run / "manifest.json")["execution"]["checkpoint"] == sealed
    assert (row["did"], row["ledger"], done(run)) == ("ran", "OK", "OK")
    assert row["question_match"] is True
    again, _ = found.eval(f1, *cell, "--checkpoint", path.rename(tmp_path / "other"))
    assert (again["did"], again["run_id"]) == ("skipped", row["run_id"])
    assert again["question_match"] is True
    # 봉인된 run의 checkpoint가 요청의 것과 다르다
    manifest = read(run / "manifest.json")
    manifest["execution"]["checkpoint"] = {"id": "sha256-" + "0" * 16, "sha256": "0" * 64}
    (run / "manifest.json").chmod(0o644)  # 봉인한 파일은 읽기만 된다
    (run / "manifest.json").write_text(json.dumps(manifest))
    changed, _ = found.eval(f1, *cell, "--checkpoint", tmp_path / "other", code=3)
    assert changed["did"] == "refused" and "another checkpoint" in changed["reason"]


# --- 스크립트 -----------------------------------------------------------------------------------------


@pytest.fixture
def scripted(path_cli) -> Script:
    return Script(lambda: path_cli(link=transport.PipeLink))


def path_start(s: Script, *extra) -> list[str]:
    return s.start(*extra, "--on-stop", "close", group=GROUP, arm=ARM, base=TINY)


def test_a_script_sleeps_and_moves(scripted, f1):
    s = scripted
    piece = files.read_stream(stream(f1))[0]
    root = root_id(piece.piece_id, piece.text)
    found = s.run(
        path_start(s, "--world-dir", f1, "--rendering", "doc", "--volume", "in"),
        s.on("experience", "add", "--session-file", stream(f1)),
        s.on("sleep"),
        s.on("store", "ls"),
        s.on("store", "show", root),
        s.on("store", "offload", root),
        s.on("store", "load", root),
        s.on("experience", "close"),
        s.on("ask", "--set", questions(f1), "--item", "F1-q2"),
        s.on("session", "stop"),
    )
    assert [record["command"] for record in found] == [
        "session start", "experience add", "sleep", "store ls", "store show", "store offload",
        "store load", "experience close", "ask", "session stop",
    ]  # fmt: skip
    assert all(record["ok"] for record in found)
    layers = [record["result"]["items"][0]["layer"] for record in found[3:7]]
    assert layers == ["resident", "resident", "lowered", "resident"]
    assert found[-1]["result"]["done"] == {"status": "OK", "reason": None}


def test_a_state_slept_after_the_last_task_of_a_cell_is_invalid(scripted, f1):
    """대조군. 과제 뒤에 다시 잔 state로 같은 칸에서 묻지 않으면 그 칸의 답은 마지막 state의 것이 아니다."""
    s = scripted
    task = s.on("task", "--set", questions(f1))
    add = s.on("experience", "add", "--session-file", stream(f1))
    close = s.on("experience", "close")
    found = s.run(
        path_start(s, "--world-dir", f1, "--rendering", "doc", "--volume", "in,near"),
        add, close, task, s.on("sleep"), close, add, close, task, s.on("session", "stop"),
    )  # fmt: skip
    assert found[-1]["result"]["done"] == {"status": "OK", "reason": None}
    code, result = s.cli.score(s.cli.run_dir(), f1)
    assert code == 3
    assert [reason for reason in result["invalid_reasons"] if "last_segment" in reason]


# --- 묶음 ---------------------------------------------------------------------------------------------


def requests(lines) -> list[tuple]:
    """보낸 요청의 op와 `reopen`이 붙었는가. 묶음 하나의 것이다."""
    return [(op, payload.get("reopen", False)) for op, payload in sent(lines)]


# `uneven`에서 손으로 센 차례. 새 조각은 in과 over2에만 있고 문항은 칸마다 1, 2, 3이다
SLEEPING = [
    ("session_start", False),
    ("experience_add", False), ("sleep", False), ("end_feed", False), ("ask", False),
    ("end_feed", True), ("ask", False), ("ask", False),
    ("experience_add", True), ("sleep", False), ("end_feed", False),
    ("ask", False), ("ask", False), ("ask", False),
    ("shutdown", False),
]  # fmt: skip
SLEEPLESS = [
    ("session_start", False),
    ("experience_add", False), ("end_feed", False), ("ask", False),
    ("end_feed", True), ("ask", False), ("ask", False),
    ("experience_add", True), ("end_feed", False), ("ask", False), ("ask", False), ("ask", False),
    ("shutdown", False),
]  # fmt: skip
# base의 요청은 칸과 무관해 앞 칸에서 물은 문항을 옮긴다. 칸마다 처음 묻는 문항 하나씩만 남는다
CARRYING = [
    ("session_start", False),
    ("experience_add", False), ("end_feed", False), ("ask", False),
    ("end_feed", True), ("ask", False),
    ("experience_add", True), ("end_feed", False), ("ask", False),
    ("shutdown", False),
]  # fmt: skip


@pytest.mark.parametrize(("adapter", "arm", "code", "expected"), [
    ("PathGroup", ARM, 0, SLEEPING),
    ("SleeplessPathGroup", ARM, 0, SLEEPLESS),  # 군도 arm도 이름은 위와 같고 능력만 다르다
    ("PathGroup", "ctx-full", 0, SLEEPLESS),
    ("PathGroup", "base", 0, CARRYING),
])  # fmt: skip
def test_the_batch_sleeps_once_in_each_tier_with_new_pieces(
    path_cli, uneven, lines, adapter, arm, code, expected
):
    found = path_cli(adapter=adapter, link=transport.PipeLink)
    row, run = found.eval(uneven, arm=arm, code=code)
    assert requests(lines) == expected  # 복사본에 묻는 능력이 있는 군에도 fork_probe는 없다
    assert (row["ledger"], done(run)) == ("OK", "OK")
    slept = [tier for name, tier in segments(run) if name == "sleep"]
    assert slept == (["in", "over2"] if expected is SLEEPING else [])


def test_the_run_id_does_not_depend_on_what_the_group_can_do(path_cli, f1):
    """대조군. 능력은 세션을 연 응답에서 알므로 요청에서 정해지는 이름에 들지 않는다."""
    found = {}
    for adapter in ("PathGroup", "SleeplessPathGroup"):
        cli = path_cli(adapter, adapter=adapter, link=transport.PipeLink)
        row, run = cli.eval(f1, "--volume", "in", runs=f"runs-{adapter}")
        found[adapter] = row["run_id"]
        assert done(run) == "OK"
    assert len(set(found.values())) == 1


@pytest.mark.parametrize(("arm", "code", "expected"), [
    (ARM, 0, ["feed", "sleep", "feed", "task"]),
    ("ctx-full", 0, ["feed", "task"]),
    ("base", 0, ["feed", "task"]),
])  # fmt: skip
def test_a_run_of_one_tier_sleeps_on_that_state(path_cli, f1, arm, code, expected):
    """칸 하나만 도는 run은 그 칸까지의 조각을 다 넣고 한 번 잔 state로 답한다. 아래 둘은 대조군이다."""
    found = path_cli(link=transport.PipeLink)
    row, run = found.eval(f1, "--volume", "near", arm=arm, code=code)
    assert segments(run) == [("prep", None), *((name, "near") for name in expected)]
    assert done(run) == "OK"
    assert row["stream_match"] is True


# --- 명령에서 채점까지 -----------------------------------------------------------------------------------


def test_the_path_group_goes_from_the_cli_to_the_score(path_cli, f1):
    found = path_cli()
    world = ("--world-dir", f1, "--rendering", "doc", "--volume", "in")
    ask = ("ask", "--set", questions(f1), "--item", "F1-q2")  # in 칸의 문항은 이것 하나다
    found.start(*world, "--on-stop", "close")
    added = found.on("experience", "add", "--session-file", stream(f1))
    (piece,) = added["pieces"]
    found.on("sleep")
    assert found.store("offload", piece["root_id"])["items"][0]["layer"] == "lowered"
    assert found.store("load", piece["root_id"])["items"][0]["layer"] == "resident"
    found.on("experience", "close")
    assert len(found.on("task", "--set", questions(f1))["answers"]) == 1
    found.on("save")
    found.on("source", "retract", "--root", piece["root_id"])
    found.on("experience", "close")
    found.on(*ask)
    found.on("restore")
    found.on("experience", "close")
    found.on(*ask)
    assert found.on("session", "stop")["done"] == {"status": "OK", "reason": None}
    assert nothing_left(found)
    run = found.run_dir()
    recorded = doubles.lines(run / "model_records.jsonl")
    # 시작, 조각 하나, Sleep, 이동 둘, 세 번의 투입 끝과 세 질문.
    assert [row["kind"] for row in recorded] == [
        "arm", "piece", "sleep", "store", "store", "feed-end", "question",
        "feed-end", "question", "feed-end", "question",
    ]
    trained = [row for row in doubles.lines(run / "metrics.jsonl") if row.get("call_kind") == "train"]
    assert [row["ext"] for row in trained if row["row_type"] == "call"] == [
        {"case": "accommodate", "depth": 1}
    ]
    assert read(run / "totals.json")["column_sums"]["call.ext.depth"] == 1
    code, result = found.score(found.run_dir(), f1)
    assert code == 0
    assert result["invalid_reasons"] == [] and result["ledger_match"] is True
    assert result["question_match"] is True
    assert result["stream_match"] is False  # 철회한 run의 조각 열은 세계의 것과 다르다

    # 묶음에서는 세계의 조각 열을 그대로 넣으므로 두 대조가 모두 맞는다.
    batch = path_cli("batch", link=transport.PipeLink)
    row, run = batch.eval(f1, "--volume", "in")
    assert (row["did"], row["ledger"], done(run)) == ("ran", "OK", "OK")
    cell = files.read_cuts(f1 / files.CUTS_FILE)["doc"]["in"]
    piece_count = cell["pieces"]
    # 시작과 투입 끝은 한 줄씩, Sleep은 새 조각이 있을 때만 한 줄이다.
    expected = 2 + piece_count + int(piece_count > 0) + len(cell["item_ids"])
    assert len(doubles.lines(run / "model_records.jsonl")) == expected
    result = scored(run)
    assert result["invalid_reasons"] == [] and result["ledger_match"] is True
    assert result["stream_match"] is True and result["question_match"] is True
    assert result["evidence_eligible"] is False and result["rehearsal"] is True

"""UJ1의 E2E 스크립트: 두 번의 실제 실행, 판정 함수, 거부.

실제 실행은 코드가 깨끗한 사본에서 **무작위 초기화 소형 모델**(CPU)로 돈다. 보이는 것은 배선뿐이고 답의 품질과
군의 동작의 근거가 아니다. 등록표를 여는 것은 사본의 파일을 고쳐 커밋하는 것뿐이고, 저장소의 등록표는 닫힌
그대로다.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import signal
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

from experiments.p1.uj1 import run_uj1 as uj1
from fcl.contracts import files, ledger
from fcl.model.groups.binding import ADAPTER_PATHS, identify_run, registry_state
from tests.p0 import clean_tree

SCRIPT = "experiments/p1/uj1"
REGISTRY = "fcl/contracts/registry.py"
TINY = "local:fcl-tests/random-init-tiny"
BENCH = ("base", "ctx-full")
SIX = [
    "pid-changed", "state-restored", "answer-kept", "run-ok", "scored", "ledger-verified",
]  # fmt: skip
SEVEN = [*SIX, "placeholder-seen"]
FIVE = ["item_id", "raw_text", "retry_texts", "answer_line", "response_kind"]


# --- 사본과 실행 ------------------------------------------------------------------------------


def git(root: Path, *arguments: str) -> str:
    return subprocess.run(
        ["git", *arguments], cwd=root, env=clean_tree.environ(root), check=True,
        capture_output=True, text=True, timeout=120,
    ).stdout  # fmt: skip


def commit(root: Path, message: str) -> None:
    git(root, "add", "--all")
    git(root, "-c", "user.name=fcl tests", "-c", "user.email=tests@example.invalid", "commit",
        "--quiet", "--message", message)  # fmt: skip


def make_code(root: Path) -> Path:
    """이 스크립트가 든 깨끗한 사본."""
    root = clean_tree.make(root)
    shutil.copytree(
        clean_tree.SOURCE / SCRIPT, root / SCRIPT, ignore=shutil.ignore_patterns("__pycache__")
    )
    commit(root, "the script")
    return root


def make_model(code: Path, folder: Path) -> Path:
    """세계의 이름을 만들 수 있는 tokenizer가 든 무작위 초기화 소형 모델."""
    made = clean_tree.run(code, "python", "-m", "tests.p0.tiny_model", "--out", folder, "--seed", 0,
                          "--world-names")  # fmt: skip
    assert made.returncode == 0, made.stderr
    return folder


HOPE_OPEN = {
    '    "transformer": "fcl.bench.arms.adapter:TransformerAdapter",\n': (
        '    "transformer": "fcl.bench.arms.adapter:TransformerAdapter",\n'
        f'    "hope": "{ADAPTER_PATHS["hope"]}",\n'
    ),
    '{"hope": "P1", "melete": "P1"}': '{"melete": "P1"}',
    '        "hope-nosleep": "P1",\n': '        "hope-nosleep": None,\n',
}
MELETE_OPEN = {
    f'    "hope": "{ADAPTER_PATHS["hope"]}",\n': (
        f'    "hope": "{ADAPTER_PATHS["hope"]}",\n    "melete": "{ADAPTER_PATHS["melete"]}",\n'
    ),
    '{"melete": "P1"}': "{}",
    '        "mel-full": "P1",\n': '        "mel-full": None,\n',
}


def open_registry(root: Path, changes: dict[str, str]) -> str:
    """사본의 등록표를 고쳐 커밋하고 그 diff를 준다."""
    path = root / REGISTRY
    text = path.read_text(encoding="utf-8")
    for old, new in changes.items():
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    path.write_text(text, encoding="utf-8")
    commit(root, "open the registry")
    return git(root, "diff", "HEAD~1", "HEAD")


@dataclass(frozen=True)
class Ran:
    code: Path
    out: Path
    pid: int
    exit_code: int
    stdout: str
    stderr: str

    @property
    def record(self) -> dict:
        return json.loads((self.out / "uj1_result.json").read_bytes())

    def run(self, arm: str) -> Path:
        return self.out / "runs" / self.record["arms"][arm]["run_id"]


def run_script(code: Path, model: Path, out: Path, *more: object, **environ: str) -> Ran:
    """실제 명령 하나. 한도를 넘기면 이 시험이 띄운 process group만 끝낸다."""
    argv = [clean_tree.VENV_BIN / "python", "-m", "experiments.p1.uj1.run_uj1", "--model-dir", model,
            "--base", TINY, "--out", out, *more]  # fmt: skip
    child = subprocess.Popen(
        list(map(str, argv)), cwd=code, env={**clean_tree.environ(code), **environ},
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
    )  # fmt: skip
    try:
        told = child.communicate(timeout=900)
    except subprocess.TimeoutExpired:
        os.killpg(child.pid, signal.SIGKILL)
        child.communicate()
        raise
    return Ran(code, out, child.pid, child.returncode, *told)


@pytest.fixture(scope="session")
def code(tmp_path_factory):
    return make_code(tmp_path_factory.mktemp("uj1-code") / "code")


@pytest.fixture(scope="session")
def model(code, tmp_path_factory):
    return make_model(code, tmp_path_factory.mktemp("uj1-model") / "model")


@pytest.fixture(scope="session")
def closed(code, model, tmp_path_factory):
    """닫힌 등록표에서 네 arm을 한 번에."""
    return run_script(code, model, tmp_path_factory.mktemp("uj1-closed") / "out")


@pytest.fixture(scope="session")
def half_open(code, tmp_path_factory):
    """hope만 연 사본."""
    root = tmp_path_factory.mktemp("uj1-half") / "code"
    shutil.copytree(code, root)
    open_registry(root, HOPE_OPEN)
    return root


@pytest.fixture(scope="session")
def opened(half_open, model, tmp_path_factory):
    """두 군을 연 사본에서 네 arm을 한 번에."""
    root = tmp_path_factory.mktemp("uj1-open") / "code"
    shutil.copytree(half_open, root)
    open_registry(root, MELETE_OPEN)
    return run_script(root, model, tmp_path_factory.mktemp("uj1-opened") / "out")


@pytest.fixture(params=["closed", "opened"])
def ran(request) -> Ran:
    return request.getfixturevalue(request.param)


def statuses(record: dict, arm: str) -> dict[str, str]:
    return {name: check["status"] for name, check in record["arms"][arm]["checks"].items()}


def lines(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def arms_that_ran(found: Ran) -> list[str]:
    return [arm for arm, one in found.record["arms"].items() if one["run_id"] is not None]


# --- 닫힌 등록표와 열린 등록표 -------------------------------------------------------------------


def assert_refused_start(ran, arm, group, code, checks):
    record = ran.record
    found = record["arms"][arm]
    assert found["status"] == "NOT RUN" and statuses(record, arm) == dict.fromkeys(checks, "NOT RUN")
    for check in found["checks"].values():
        assert code in check["why"]
        if code == "GROUP_NOT_AVAILABLE":
            assert f"'{group}'" in check["why"]
    assert found["run_id"] is None and found["pids"] is None
    [asked] = [one for one in record["commands"] if one["arm"] == arm]
    [opening] = asked["lines"]
    assert opening["argv"][:4] == ["session", "start", "--group", group]
    assert opening["error"]["code"] == code
    assert not (ran.out / "runs" / f"uj1-{arm}").exists()


def test_the_run_with_the_closed_registry(closed):
    assert closed.exit_code == 4, closed.stderr
    record = closed.record
    assert (record["schema_version"], record["exit_code"]) == ("fcl.model.uj1/v0", 4)
    assert record["rehearsal"] is True and record["notes"][0] == "근거 아님(무작위 초기화)"
    assert list(record["arms"]) == ["base", "ctx-full", "hope", "mel-full"]
    for arm in BENCH:
        assert statuses(record, arm) == dict.fromkeys(SIX, "PASS"), record["arms"][arm]
        assert record["arms"][arm]["status"] == "PASS"
    assert_refused_start(closed, "hope", "hope", "GROUP_NOT_AVAILABLE", SIX)
    assert_refused_start(closed, "mel-full", "melete", "GROUP_NOT_AVAILABLE", SEVEN)


def test_the_run_with_the_open_registry(opened):
    assert opened.exit_code == 4, opened.stderr
    record = opened.record
    assert record["exit_code"] == 4
    for arm in BENCH:
        assert (record["arms"][arm]["status"], statuses(record, arm)) == (
            "PASS", dict.fromkeys(SIX, "PASS"),
        )  # fmt: skip
    assert_refused_start(opened, "hope", "hope", "ARM_NOT_AVAILABLE", SIX)
    assert (record["arms"]["mel-full"]["status"], statuses(record, "mel-full")) == (
        "PLACEHOLDER", dict.fromkeys(SEVEN, "PASS"),
    )  # fmt: skip
    assert any("그 군의 결과가 아니다" in note for note in record["notes"])


def test_melete_of_the_open_registry_is_a_placeholder(opened):
    asked = files.read_cuts(opened.out / "world/learner/cuts.json")["obs"]["in"]["item_ids"]
    run = opened.run("mel-full")
    assert identify_run(run).kind == "placeholder"
    result = json.loads((run / "result.json").read_bytes())
    rows = [row for tier in result["tiers"].values() for row in tier["by_type"].values()]
    assert {row["scored"] for row in rows} == {0}
    assert sum(row["n"] for row in rows) == len(asked) > 0
    assert "placeholder.json" in json.loads((run / "DONE").read_bytes())["outputs"]


def test_a_registry_that_is_half_open_is_a_fail(half_open, model, tmp_path):
    found = run_script(half_open, model, tmp_path / "out", "--arms", "hope")
    assert found.exit_code == 1, found.stderr
    [arm] = found.record["arms"].values()
    assert arm["status"] == "FAIL" and "open together" in arm["checks"]["run-ok"]["why"]
    assert not (found.out / "runs").exists()


def test_the_registry_of_the_repository_stays_closed(closed, opened):
    assert registry_state() == "closed"
    assert (clean_tree.SOURCE / REGISTRY).read_bytes() == (closed.code / REGISTRY).read_bytes()
    changed = git(opened.code, "diff", "--name-only", "HEAD~2", "HEAD").split()
    assert changed == [REGISTRY]


# --- 재시작 -----------------------------------------------------------------------------------


def test_the_session_goes_on_in_another_process(ran):
    for arm in arms_that_ran(ran):
        run, found = ran.run(arm), ran.record["arms"][arm]
        pids = {one["event"]: one["pid"] for one in lines(run / "events.jsonl")
                if one["event"] in ("start", "resume")}  # fmt: skip
        assert found["pids"] == {"script": ran.pid, **pids}
        assert len({ran.pid, pids["start"], pids["resume"]}) == 3
        assert json.loads((run / "DONE").read_bytes())["status"] == "OK"


def test_the_state_and_the_answer_come_back(ran):
    """판정과 따로, run 폴더의 기록에서 본다: 처음의 답은 예측이고 다시 물은 답은 reasks에 있다."""
    item = ran.record["world"]["asked_item"]
    for arm in arms_that_ran(ran):
        why = ran.record["arms"][arm]["checks"]["state-restored"]["why"]
        saved, restored = re.fullmatch("save ([0-9a-f]{64}), restore ([0-9a-f]{64})", why).groups()
        assert saved == restored
        first = lines(ran.run(arm) / "outputs/predictions.jsonl")[0]
        again = lines(ran.run(arm) / "outputs/reasks.jsonl")[0]
        assert first["item_id"] == again["item_id"] == item
        assert again["state_digest"] == saved
        for name in ("raw_text", "retry_texts", "response_kind"):
            assert again["answer"][name] == first[name]


# --- 원장 -------------------------------------------------------------------------------------


def test_the_ledger_has_a_line_for_each_arm_that_ran(ran):
    arms = arms_that_ran(ran)
    rows = ledger.verify_ledger((ran.out / "ledger.tsv").read_bytes())
    expected = ["uj1-base", "uj1-ctx-full"]
    if ran.record["arms"]["mel-full"]["status"] == "PLACEHOLDER":
        expected.append("uj1-mel-full")
    assert [row["run_id"] for row in rows] == expected
    assert [ran.record["arms"][arm]["run_id"] for arm in arms] == expected
    done = clean_tree.run(ran.code, "fcl-eval", "ledger", "verify", "--ledger", ran.out / "ledger.tsv")
    assert done.returncode == 0, done.stderr


def test_nothing_is_written_in_the_code_folder(ran):
    """저장소의 원장도 그 폴더에 있다. `.gitignore`가 거르는 것도 본다."""
    assert git(ran.code, "status", "--porcelain", "--ignored") == ""


# --- 세계와 결과 파일 ---------------------------------------------------------------------------


def test_the_world_and_what_it_was_run_with(ran):
    record, folder = ran.record, ran.out / "world"
    world = record["world"]
    asked = files.read_cuts(folder / "learner/cuts.json")["obs"]["in"]["item_ids"]
    assert (world["partition"], world["seed"]) == ("dev-A", 1000000)
    assert files.read_world_manifest(folder)["seed"] == 1000000
    assert world["world_sha256"] == files.world_hash(folder)
    assert (world["rendering"], world["tier"], world["questions"]) == ("obs", "in", len(asked))
    assert world["asked_item"] == asked[0]
    [item] = [one for one in files.read_items(folder / "oracle/items.jsonl") if one.item_id == asked[0]]
    assert (world["asked_type"], world["asked_subtype"]) == (item.type, item.subtype)
    note = "④는 질문 하나의 배선만 보았다. 새 개체의 질문이 아니다"
    assert (note in record["notes"]) == (item.type != "transfer")
    head = git(ran.code, "rev-parse", "HEAD").strip()
    assert record["code"] == {"commit": head, "dirty": False, "source": "git"}
    assert record["model"] == {
        "id": "fcl-tests/random-init-tiny", "revision": None, "weights_origin": "random-init",
    }  # fmt: skip
    for arm in arms_that_ran(ran):
        sealed = json.loads((ran.run(arm) / "manifest.json").read_bytes())
        assert sealed["data"]["world_sha256"] == world["world_sha256"]
        assert (sealed["code"]["commit"], sealed["execution"]["arm"]) == (head, arm)


def test_the_commands_are_in_the_result(ran):
    commands = ran.record["commands"]
    kinds = [" ".join(one["argv"][:3 if one["argv"][0] == "fcl-eval" else 2]) for one in commands]
    arms = arms_that_ran(ran)
    sessions = ["fcl script"] * (2 * len(arms) + 4 - len(arms))
    scoring = ["fcl report", "fcl-eval ledger append"] * len(arms)
    # 세션이 모두 끝난 뒤에 정답 폴더를 읽는 명령이 돈다
    assert kinds == ["python -c", *sessions, *scoring, "fcl-eval ledger verify"]
    for one in commands:
        assert (one["exit_code"], one["timed_out"]) == (0, False)
        for line in one.get("lines", ()):
            assert line["argv"] and line["exit_code"] in (0, 2)
    assert not any("oracle" in word for one in commands if "lines" in one
                   for line in one["lines"] for word in line["argv"])  # fmt: skip


def test_the_result_has_no_path_of_the_machine(ran, model):
    text = (ran.out / "uj1_result.json").read_text(encoding="utf-8")
    for folder in (ran.out, ran.code, model, clean_tree.SOURCE, Path(sys.prefix), Path.home()):
        assert str(folder) not in text
    assert "<model>" in text and '"runs/uj1-base"' in text


def test_an_arm_that_cannot_start_is_a_fail(code, model, tmp_path):
    """가중치가 없는 폴더다. 까닭이 결과에 남고 절대 경로는 남지 않는다."""
    empty = tmp_path / "empty"
    empty.mkdir()
    found = run_script(code, empty, tmp_path / "out", "--tokenizer", model, "--arms", "base")
    assert found.exit_code == 1, found.stderr
    record = found.record
    assert statuses(record, "base") == dict.fromkeys(SIX, "FAIL")
    assert record["arms"]["base"]["status"] == "FAIL" and record["rehearsal"] is None
    failed = [one for one in record["commands"] if one["exit_code"] != 0]
    assert failed and all(one["stderr"] for one in failed)
    assert str(tmp_path) not in json.dumps(record, ensure_ascii=False)
    assert "근거 아님(무작위 초기화)" not in record["notes"]


# --- 판정 함수 ---------------------------------------------------------------------------------

DIGEST, OTHER = "a" * 64, "b" * 64
ANSWER = {
    "item_id": "q1", "raw_text": "I think it is Vell.", "retry_texts": ["Vell"], "answer_line": "Vell",
    "response_kind": "answered",
}  # fmt: skip
MARKED = {"status": "OK", "reason": None, "outputs": {"placeholder.json": DIGEST}}
CLEAN = {"invalid_reasons": [], "ledger_match": True}


def scores(*rows: tuple[int, int]) -> dict:
    """과제마다 (n, scored)인 채점 결과."""
    by_type = {f"t{number}": {"n": n, "scored": given} for number, (n, given) in enumerate(rows)}
    return {**CLEAN, "tiers": {"in": {"by_type": by_type}}}


GOOD = {
    "pid-changed": uj1.pid_changed(1, 2, 3),
    "state-restored": uj1.state_restored(DIGEST, DIGEST),
    "answer-kept": uj1.answer_kept(ANSWER, dict(ANSWER)),
    "run-ok": uj1.run_ok([0, 0], MARKED),
    "scored": uj1.scored(0, CLEAN),
    "ledger-verified": uj1.ledger_verified(0, 0, ["other", "r1"], "r1"),
    "placeholder-seen": uj1.placeholder_seen("placeholder", scores((3, 0), (2, 0)), MARKED, 5),
}


def test_the_checks_pass_on_what_is_right():
    assert {name: check.status for name, check in GOOD.items()} == dict.fromkeys(SEVEN, "PASS")
    six = {name: GOOD[name] for name in SIX}
    assert uj1.status_of("base", six) == uj1.status_of("ctx-full", six) == "PASS"


@pytest.mark.parametrize("result", [
    pytest.param({"invalid_reasons": []}, id="missing-ledger-match"),
    pytest.param({"ledger_match": True}, id="missing-invalid-reasons"),
    pytest.param([1], id="result-not-a-mapping"),
])
def test_scored_returns_fail_for_malformed_results(result):
    found = uj1.scored(0, result)
    assert found.status == "FAIL" and found.why


@pytest.mark.parametrize("result", [
    pytest.param({"ledger_match": True}, id="missing-tiers"),
    pytest.param([1], id="result-not-a-mapping"),
    pytest.param({"invalid_reasons": [], "ledger_match": True, "tiers": []},
                 id="tiers-not-a-mapping"),
    pytest.param({"invalid_reasons": [], "ledger_match": True, "tiers": {"in": None}},
                 id="tier-not-a-mapping"),
    pytest.param({"invalid_reasons": [], "ledger_match": True, "tiers": {"in": {}}},
                 id="missing-by-type"),
    pytest.param({"invalid_reasons": [], "ledger_match": True,
                  "tiers": {"in": {"by_type": []}}}, id="by-type-not-a-mapping"),
    pytest.param({"invalid_reasons": [], "ledger_match": True,
                  "tiers": {"in": {"by_type": {"q": {"scored": 0}}}}}, id="missing-n"),
    pytest.param({"invalid_reasons": [], "ledger_match": True,
                  "tiers": {"in": {"by_type": {"q": {"n": 1}}}}}, id="missing-scored"),
    pytest.param({"invalid_reasons": [], "ledger_match": True,
                  "tiers": {"in": {"by_type": {"q": {"n": "1", "scored": 0}}}}},
                 id="n-wrong-type"),
    pytest.param({"invalid_reasons": [], "ledger_match": True,
                  "tiers": {"in": {"by_type": {"q": {"n": 1, "scored": "0"}}}}},
                 id="scored-wrong-type"),
    pytest.param({"invalid_reasons": [], "ledger_match": True,
                  "tiers": {"in": {"by_type": {"q": {"n": True, "scored": False}}}}},
                 id="boolean-counts"),
    pytest.param({"invalid_reasons": [],
                  "tiers": {"in": {"by_type": {"q": {"n": 1, "scored": 0}}}}},
                 id="one-row-missing-ledger-match"),
    pytest.param({"invalid_reasons": [], "ledger_match": 1,
                  "tiers": {"in": {"by_type": {"q": {"n": 1, "scored": 0}}}}},
                 id="one-row-invalid-ledger-match"),
    pytest.param({"ledger_match": True,
                  "tiers": {"in": {"by_type": {"q": {"n": 1, "scored": 0}}}}},
                 id="one-row-missing-invalid-reasons"),
    pytest.param({"invalid_reasons": None, "ledger_match": True,
                  "tiers": {"in": {"by_type": {"q": {"n": 1, "scored": 0}}}}},
                 id="one-row-invalid-reasons-wrong-type"),
    pytest.param({"invalid_reasons": [], "ledger_match": True,
                  "tiers": {"in": {"by_type": {
                      "scored": {"n": 2, "scored": 2}, "negative": {"n": -1, "scored": -2},
                  }}}}, id="negative-counts-cannot-cancel"),
])
def test_placeholder_seen_returns_fail_for_malformed_results(result):
    found = uj1.placeholder_seen("placeholder", result, MARKED, 1)
    assert found.status == "FAIL" and found.why


@pytest.mark.parametrize("record", [
    pytest.param({"result": {"answers": {"item_id": "q"}}}, id="answers-not-a-list"),
    pytest.param({"result": {"answers": [42]}}, id="first-answer-not-a-mapping"),
    pytest.param({"result": True}, id="result-not-a-mapping"),
    pytest.param([42], id="payload-not-a-mapping"),
])
def test_malformed_script_answers_are_missing(record):
    first, again = uj1._answer(record), uj1._answer(record)
    assert first is None and again is None
    assert uj1.answer_kept(first, again) == uj1.Check("FAIL", "답이 없다")


# 항목 → 어긋난 입력마다의 판정
BAD = {
    "pid-changed": {
        "the same process": lambda: uj1.pid_changed(1, 2, 2),
        "the script itself": lambda: uj1.pid_changed(1, 1, 3),
        "the script resumed": lambda: uj1.pid_changed(1, 2, 1),
        "no resume": lambda: uj1.pid_changed(1, 2, None),
    },
    "state-restored": {
        "another state": lambda: uj1.state_restored(DIGEST, OTHER),
        "neither": lambda: uj1.state_restored(None, None),
    },
    "answer-kept": {
        "only the retry": lambda: uj1.answer_kept(
            ANSWER, {**ANSWER, "retry_texts": ["Tarn"], "answer_line": "Tarn"}
        ),
        **{f"another {name}": lambda name=name: uj1.answer_kept(ANSWER, {**ANSWER, name: "x"})
           for name in FIVE},
        "a field is missing": lambda: uj1.answer_kept({}, {}),
        "no answer": lambda: uj1.answer_kept(None, None),
    },
    "run-ok": {
        "INVALID": lambda: uj1.run_ok([0, 0], {"status": "INVALID", "reason": "dirty code"}),
        "FAILED": lambda: uj1.run_ok([0, 0], {"status": "FAILED", "reason": "x"}),
        "no DONE": lambda: uj1.run_ok([0, 0], None),
        "over the limit": lambda: uj1.run_ok([0, None], MARKED),
        "the second did not run": lambda: uj1.run_ok([1], MARKED),
    },
    "scored": {
        "a reason": lambda: uj1.scored(0, {"invalid_reasons": ["missing items"], "ledger_match": True}),
        "the ledger": lambda: uj1.scored(0, {"invalid_reasons": [], "ledger_match": False}),
        "the exit code": lambda: uj1.scored(3, CLEAN),
        "no result": lambda: uj1.scored(0, None),
    },
    "ledger-verified": {
        "the exit code": lambda: uj1.ledger_verified(0, 3, ["r1"], "r1"),
        "over the limit": lambda: uj1.ledger_verified(0, None, ["r1"], "r1"),
        "not appended": lambda: uj1.ledger_verified(3, 0, ["r1"], "r1"),
        "no line": lambda: uj1.ledger_verified(0, 0, ["other"], "r1"),
        "two lines": lambda: uj1.ledger_verified(0, 0, ["r1", "r1"], "r1"),
    },
    "placeholder-seen": {
        "something was scored": lambda: uj1.placeholder_seen(
            "placeholder", scores((3, 0), (2, 1)), MARKED, 5
        ),
        "of the bench": lambda: uj1.placeholder_seen("bench", scores((5, 0)), MARKED, 5),
        "a question is missing": lambda: uj1.placeholder_seen("placeholder", scores((4, 0)), MARKED, 5),
        "nothing was asked": lambda: uj1.placeholder_seen("placeholder", scores(), MARKED, 0),
        "no marker": lambda: uj1.placeholder_seen(
            "placeholder", scores((5, 0)), {**MARKED, "outputs": {}}, 5
        ),
        "no result": lambda: uj1.placeholder_seen("placeholder", None, MARKED, 5),
    },
}  # fmt: skip


@pytest.mark.parametrize(("name", "case"), [(name, case) for name in BAD for case in BAD[name]])
def test_what_does_not_agree_is_a_fail(name, case):
    found = BAD[name][case]()
    assert found.status == "FAIL" and found.why
    arm = "mel-full"
    status = uj1.status_of(arm, {**GOOD, name: found})
    assert status == "FAIL" and uj1.exit_code(["PASS", "NOT RUN", status]) == 1


def test_the_scores_of_base_are_not_those_of_a_placeholder(closed):
    run = closed.run("base")
    result = json.loads((run / "result.json").read_bytes())
    asked = closed.record["world"]["questions"]
    found = uj1.placeholder_seen("placeholder", result, MARKED, asked)
    assert found.status == "FAIL" and "scored 0" not in found.why


def test_the_why_of_an_answer_names_the_fields_only():
    found = uj1.answer_kept(ANSWER, {**ANSWER, "answer_line": "Tarn"})
    assert "answer_line" in found.why and "Tarn" not in found.why and "Vell" not in found.why


def test_a_missing_field_in_a_script_answer_is_reported():
    partial = {name: ANSWER[name] for name in FIVE if name != "answer_line"}
    first = uj1._answer({"result": {"answers": [ANSWER]}})
    again = uj1._answer({"result": {"answers": [{**partial, "trace": {}}]}})
    assert again == partial
    assert uj1.answer_kept(first, again) == uj1.Check("FAIL", "다른 칸: answer_line")


@pytest.mark.parametrize("code", ["GROUP_NOT_AVAILABLE", "ARM_NOT_AVAILABLE"])
def test_only_the_expected_refusal_is_not_run(code):
    allowed = {"error": {"code": code, "message": "unavailable"}}
    found = uj1.refused_start(allowed, code)
    assert found.status == "NOT RUN" and code in found.why
    for other in (None, {"result": {}}, {"error": {"code": "BAD_REQUEST", "message": "x"}}):
        assert uj1.refused_start(other, code).status == "FAIL"


def test_the_status_of_an_arm():
    six = {name: GOOD[name] for name in SIX}
    waiting = uj1.Check("NOT RUN", "closed")
    assert uj1.status_of("mel-full", GOOD) == "PLACEHOLDER"
    assert uj1.status_of("mel-full", dict.fromkeys(SEVEN, waiting)) == "NOT RUN"
    assert uj1.status_of("mel-full", six) == "FAIL"  # 빈 자리인지 보지 않은 군이다
    assert uj1.status_of("hope", six) == "FAIL"
    assert uj1.status_of("hope", dict.fromkeys(SIX, waiting)) == "NOT RUN"
    assert uj1.status_of("base", {name: GOOD[name] for name in SIX[1:]}) == "FAIL"
    assert uj1.status_of("base", {}) == "FAIL"


@pytest.mark.parametrize(("given", "expected"), [
    (["PASS", "PASS"], 0), (["PASS", "PLACEHOLDER"], 0), (["PASS", "NOT RUN"], 4),
    (["NOT RUN"], 4), (["NOT RUN", "FAIL"], 1), (["PLACEHOLDER", "FAIL"], 1),
])  # fmt: skip
def test_the_exit_code(given, expected):
    assert uj1.exit_code(given) == expected


# --- 자식 process와 글 ----------------------------------------------------------------------------


def test_a_child_over_its_limit_is_ended_with_its_own_children():
    """손자가 stdout을 쥐고 있어, 손자까지 끝나야 돌아온다."""
    wait = "import signal; signal.pause()"
    program = f"import subprocess, sys; subprocess.Popen([sys.executable, '-c', '{wait}']); {wait}"
    ended = uj1.spawn([sys.executable, "-c", program], dict(os.environ), limit=3.0)
    assert ended.code is None


def test_a_child_within_its_limit_keeps_its_code_and_text():
    program = "import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"
    ended = uj1.spawn([sys.executable, "-c", program], dict(os.environ), limit=60.0)
    assert (ended.code, ended.stdout, ended.stderr) == (3, "out\n", "err\n")


def test_the_lines_of_a_script_are_read_whole():
    """답에는 어떤 문자든 온다. 끊긴 줄은 버린다."""
    text = '{"line": 1, "result": "a\u2028b\u0085c"}\n{"line": 2}\n{"line": 3, "res'
    found = uj1.Ended(None, text, "").records()
    assert found == [{"line": 1, "result": "a\u2028b\u0085c"}, {"line": 2}]


def test_the_paths_in_a_text_are_changed():
    mask = uj1.masker(Path("/x/out"), {"<model>": Path("/x/model"), "<code>": Path("/y")})
    assert mask("/x/out/runs/r1") == "runs/r1"
    assert mask("cannot open '/x/out'") == "cannot open '.'"
    assert mask("/x/model/a.json, /y/fcl/b.py") == "<model>/a.json, <code>/fcl/b.py"
    assert mask('File "/opt/lib/python/c.py", line 3') == 'File "<outside>/c.py", line 3'
    assert mask("/x/out2/a") == "<outside>/a" and mask("a/b and 1/2") == "a/b and 1/2"


# --- 거부 --------------------------------------------------------------------------------------


@pytest.fixture
def given(model, tmp_path):
    return {"--model-dir": model, "--base": TINY, "--out": tmp_path / "out"}


def refuse(given: dict, capsys) -> str:
    """종료 코드 2이고 `--out`이 생기지 않았다. 오류의 글을 준다."""
    there = os.path.lexists(given["--out"])
    argv = [str(word) for pair in given.items() for word in pair]
    try:
        code = uj1.main(argv)
    except SystemExit as stop:  # parser의 거부
        code = stop.code
    assert code == 2 and os.path.lexists(given["--out"]) == there
    out, err = capsys.readouterr()
    assert out == ""
    return err


@pytest.mark.parametrize(
    "arms", ["", "base,", "base,other", "rag", "hope-nosleep", "base,ctx-full,base", "base, hope"],
)
def test_arms_that_are_not_known_or_come_twice_are_refused(given, capsys, arms):
    assert "--arms" in refuse({**given, "--arms": arms}, capsys)


def test_an_out_folder_that_is_there_is_refused(given, capsys):
    out = given["--out"]
    out.mkdir()
    assert "--out" in refuse(given, capsys) and list(out.iterdir()) == []
    out.rmdir()
    out.symlink_to(out.with_name("nowhere"))
    assert "--out" in refuse(given, capsys) and not out.with_name("nowhere").exists()


def test_an_out_folder_in_the_code_or_the_model_is_refused(given, model, capsys):
    for folder in (uj1.ROOT, model):
        assert "--out" in refuse({**given, "--out": folder / "uj1-out"}, capsys)


def test_a_model_folder_that_is_missing_is_refused(given, tmp_path, capsys):
    assert "--model-dir" in refuse({**given, "--model-dir": tmp_path / "none"}, capsys)


def test_a_folder_without_a_tokenizer_is_refused(given, tmp_path, capsys):
    bare = tmp_path / "bare"
    bare.mkdir()
    assert "--tokenizer" in refuse({**given, "--tokenizer": tmp_path / "none"}, capsys)
    assert "tokenizer" in refuse({**given, "--tokenizer": bare}, capsys)


@pytest.mark.parametrize("base", ["product:example", "fcl-tests/tiny", "local:tiny", "local:a/b@main"])
def test_a_base_of_another_form_is_refused(given, capsys, base):
    assert "--base" in refuse({**given, "--base": base}, capsys)


def test_shortened_and_unknown_options_are_refused(given, capsys):
    assert "--registry" in refuse({**given, "--registry": "open"}, capsys)
    assert "--arm" in refuse({**given, "--arm": "base"}, capsys)
    del given["--base"]
    assert "--base" in refuse(given, capsys)


def test_the_code_of_another_folder_is_refused(model, tmp_path):
    """스크립트만 있는 폴더: 명령이 쓰는 `fcl`이 그 폴더의 것이 아니다."""
    lone = tmp_path / "lone"
    shutil.copytree(
        clean_tree.SOURCE / SCRIPT, lone / SCRIPT, ignore=shutil.ignore_patterns("__pycache__")
    )
    found = run_script(lone, model, tmp_path / "out", PYTHONPATH=str(clean_tree.SOURCE))
    assert found.exit_code == 2 and "fcl package" in found.stderr, found.stderr
    assert not found.out.exists()


# --- 소스 --------------------------------------------------------------------------------------


def sources() -> list[Path]:
    root = Path(__file__).resolve().parents[3]
    found = [path for name in (SCRIPT, "tests/p1/uj1") for path in sorted((root / name).glob("*.py"))]
    assert len(found) == 6
    return found


def imported(tree: ast.AST) -> set[str]:
    """import 문에 나온 모듈과, `from`으로 가져온 이름까지 이은 것."""
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            found |= {node.module, *(f"{node.module}.{alias.name}" for alias in node.names)}
    return found


def test_the_script_does_not_import_the_runtime_the_scorer_or_the_cli():
    names = imported(ast.parse(Path(uj1.__file__).read_bytes()))
    assert "fcl.contracts.files" in names
    for package in ("fcl.runtime", "fcl.bench.eval", "fcl.cli", "tests"):
        assert not [name for name in names if f"{name}.".startswith(f"{package}.")], package


def test_nothing_here_is_a_mock():
    for path in sources():
        tree = ast.parse(path.read_bytes())
        assert not [name for name in imported(tree) if "mock" in name], path.name
        taken = {arg.arg for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
                 for arg in node.args.args}  # fmt: skip
        assert not taken & {"monkeypatch", "mocker"}, path.name


def test_the_gold_files_are_read_in_one_place_after_the_runs():
    tree = ast.parse(Path(uj1.__file__).read_bytes())
    functions = {node.name: node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}

    def attributes(node) -> list[str]:
        return [found.attr for found in ast.walk(node) if isinstance(found, ast.Attribute)]

    for name in ("read_items", "ITEMS_FILE"):
        assert attributes(tree).count(name) == attributes(functions["_kind_of"]).count(name) == 1
    others = {"read_world", "read_piece_labels", "read_oracle_ctx", "WORLD_FILE", "PIECES_FILE"}
    assert not others & set(attributes(tree))
    steps = {
        getattr(node.func, "attr", getattr(node.func, "id", None)): node.lineno
        for node in ast.walk(functions["run"]) if isinstance(node, ast.Call)
    }  # fmt: skip
    assert steps["sessions"] < steps["score"] < steps["verify"] < steps["_kind_of"]


def test_the_script_has_no_way_to_the_registry():
    text = Path(uj1.__file__).read_text(encoding="utf-8")
    for name in ("GROUP_ADAPTERS", "PLANNED_GROUPS", "ARMS[", "setattr", "contracts.registry"):
        assert name not in text

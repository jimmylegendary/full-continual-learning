"""UJ1의 E2E 스크립트: 두 번의 실제 실행, 판정 함수, 거부.

실제 실행은 코드가 깨끗한 사본에서 **무작위 초기화 소형 모델**(CPU)로 돈다. 보이는 것은 배선뿐이고 답의 품질과
군의 동작의 근거가 아니다. 등록표를 바꾸는 것은 사본의 파일을 고쳐 커밋하는 것뿐이다.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest

from experiments.p1.uj1 import run_uj1 as uj1
from fcl.contracts import files, ledger
from fcl.contracts.canon import root_id
from fcl.model.groups.binding import ADAPTER_PATHS, identify_run, registry_state
from fcl.model.contracts.records import RECORDS_FILE, encode_record, parse_records
from tests.p0 import clean_tree

SCRIPT = "experiments/p1/uj1"
REGISTRY = "fcl/contracts/registry.py"
TINY = "local:fcl-tests/random-init-tiny"
BENCH = ("base", "ctx-full")
SIX = [
    "pid-changed", "state-restored", "answer-kept", "run-ok", "scored", "ledger-verified",
]  # fmt: skip
SEVEN = [*SIX, "placeholder-seen"]
HOPE_CHECKS = [*SIX, "source-rebuilt", "model-records-matched"]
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
    made = clean_tree.run(code, "python", "-B", "-m", "tests.p0.tiny_model", "--out", folder, "--seed", 0,
                          "--world-names")  # fmt: skip
    assert made.returncode == 0, made.stderr
    return folder


HOPE_CLOSED = {
    f'    "hope": "{ADAPTER_PATHS["hope"]}",\n': "",
    '{"melete": "P1"}': '{"hope": "P1", "melete": "P1"}',
    '        "hope-nosleep": None,\n': '        "hope-nosleep": "P1",\n',
}
MELETE_OPEN = {
    f'    "hope": "{ADAPTER_PATHS["hope"]}",\n': (
        f'    "hope": "{ADAPTER_PATHS["hope"]}",\n    "melete": "{ADAPTER_PATHS["melete"]}",\n'
    ),
    '{"melete": "P1"}': "{}",
    '        "mel-full": "P1",\n': '        "mel-full": None,\n',
}
HOPE_ARM_UNAVAILABLE = {'        "hope-nosleep": None,\n': '        "hope-nosleep": "P1",\n'}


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
    argv = [clean_tree.VENV_BIN / "python", "-B", "-m", "experiments.p1.uj1.run_uj1", "--model-dir", model,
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
    """닫힌 등록표에서 다섯 arm을 한 번에."""
    root = tmp_path_factory.mktemp("uj1-closed-code") / "code"
    shutil.copytree(code, root)
    open_registry(root, HOPE_CLOSED)
    return run_script(root, model, tmp_path_factory.mktemp("uj1-closed") / "out")


@pytest.fixture(scope="session")
def hope_only(code, model, tmp_path_factory):
    """HOPE만 열린 등록표에서 다섯 arm을 한 번에."""
    return run_script(code, model, tmp_path_factory.mktemp("uj1-hope-only") / "out")


@pytest.fixture(scope="session")
def single(code, model, tmp_path_factory):
    """hope-nosleep 하나만 고른 실행."""
    return run_script(code, model, tmp_path_factory.mktemp("uj1-single") / "out", "--arms",
                      "hope-nosleep")


@pytest.fixture(scope="session")
def half_open(code, tmp_path_factory):
    """어댑터만 있고 쓸 수 있는 arm은 없는 잘못된 등록표."""
    root = tmp_path_factory.mktemp("uj1-half") / "code"
    shutil.copytree(code, root)
    open_registry(root, HOPE_ARM_UNAVAILABLE)
    return root


@pytest.fixture(scope="session")
def opened(code, model, tmp_path_factory):
    """두 군을 연 사본에서 다섯 arm을 한 번에."""
    root = tmp_path_factory.mktemp("uj1-open") / "code"
    shutil.copytree(code, root)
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
    assert opening["expected"] is True and asked["exit_code"] == 0 and asked["timed_out"] is False
    assert not (ran.out / "runs" / f"uj1-{arm}").exists()


def test_the_run_with_the_closed_registry(closed):
    assert closed.exit_code == 4, closed.stderr
    record = closed.record
    assert (record["schema_version"], record["exit_code"]) == ("fcl.model.uj1/v0", 4)
    assert record["rehearsal"] is True and record["notes"][0] == "근거 아님(무작위 초기화)"
    assert list(record["arms"]) == ["base", "ctx-full", "hope", "hope-nosleep", "mel-full"]
    for arm in BENCH:
        assert statuses(record, arm) == dict.fromkeys(SIX, "PASS"), record["arms"][arm]
        assert record["arms"][arm]["status"] == "PASS"
    assert_refused_start(closed, "hope", "hope", "GROUP_NOT_AVAILABLE", SIX)
    assert_refused_start(closed, "hope-nosleep", "hope", "GROUP_NOT_AVAILABLE", HOPE_CHECKS)
    assert_refused_start(closed, "mel-full", "melete", "GROUP_NOT_AVAILABLE", SEVEN)


def test_the_run_with_the_hope_only_registry(hope_only):
    assert hope_only.exit_code == 4, hope_only.stderr
    record = hope_only.record
    assert list(record["arms"]) == ["base", "ctx-full", "hope", "hope-nosleep", "mel-full"]
    for arm in (*BENCH, "hope-nosleep"):
        expected = HOPE_CHECKS if arm == "hope-nosleep" else SIX
        assert statuses(record, arm) == dict.fromkeys(expected, "PASS"), record["arms"][arm]
        assert record["arms"][arm]["status"] == "PASS"
    assert_refused_start(hope_only, "hope", "hope", "ARM_NOT_AVAILABLE", SIX)
    assert_refused_start(hope_only, "mel-full", "melete", "GROUP_NOT_AVAILABLE", SEVEN)


def test_a_single_hope_nosleep_arm_finishes_with_zero(single):
    assert single.exit_code == 0, single.stderr
    assert list(single.record["arms"]) == ["hope-nosleep"]
    [arm] = single.record["arms"].values()
    assert arm["status"] == "PASS"
    assert statuses(single.record, "hope-nosleep") == dict.fromkeys(HOPE_CHECKS, "PASS")
    assert len(ledger.verify_ledger((single.out / "ledger.tsv").read_bytes())) == 1


def test_hope_scoring_is_real_and_in_order(single):
    run = single.run("hope-nosleep")
    result = json.loads((run / "result.json").read_bytes())
    assert (result["status"], result["grade"], result["invalid_reasons"], result["ledger_match"]) == (
        "NOT RUN", 0, [], True,
    )
    meta = json.loads((run / "score_meta.json").read_bytes())
    assert (meta["code_dirty"], meta["weights_origin"], meta["rehearsal"], meta["interim"]) == (
        False, "random-init", True, False,
    )
    assert meta["question_match"] is True and meta["stream_match"] is False
    assert meta["stream_difference"]["kind"] == "rebuild"
    assert meta["stream_difference"]["tier"] == "in"
    assert {"weights_origin", "stream_match"} <= set(meta["evidence_blockers"])
    assert meta["evidence_eligible"] is False

    ledger_path = single.out / "ledger.tsv"
    [row] = ledger.verify_ledger(ledger_path.read_bytes())
    assert (row["run_id"], row["phase"], row["status"], row["arm"]) == (
        "uj1-hope-nosleep", "P0", "OK", "hope-nosleep",
    )
    for key, name in (
        ("manifest_sha256", "manifest.json"), ("metrics_sha256", "metrics.jsonl"),
        ("result_sha256", "result.json"),
    ):
        assert row[key] == hashlib.sha256((run / name).read_bytes()).hexdigest()

    kinds = []
    for command in single.record["commands"]:
        argv = command["argv"]
        if argv[0] == "fcl-eval" and argv[1] == "ledger":
            kinds.append(" ".join(argv[:3]))
        else:
            kinds.append(" ".join(argv[:2]))
    assert kinds == [
        "python -c", "fcl script", "fcl script", "fcl-eval score", "fcl-eval ledger append",
        "fcl-eval ledger verify",
    ]
    [verify] = [one for one in single.record["commands"] if one["argv"][:3] == [
        "fcl-eval", "ledger", "verify",
    ]]
    expected_head = ledger.ledger_head(ledger_path.read_bytes())
    place = verify["argv"].index("--expected-head")
    assert verify["argv"][place + 1] == expected_head
    assert verify["exit_code"] == 0
    checked = clean_tree.run(
        single.code, "fcl-eval", "ledger", "verify", "--ledger", ledger_path,
        "--expected-head", expected_head,
    )
    assert checked.returncode == 0, checked.stdout + checked.stderr


def test_resigned_model_record_tflop_mismatch_fails(single, tmp_path):
    original = single.run("hope-nosleep")
    source = (original / RECORDS_FILE).read_bytes()
    records = parse_records(source)
    target = next(i for i, row in enumerate(records) if row["record_type"] == "rebuild")
    row = records[target]
    records[target] = {**row, "tflop": (row["tflop"] or 0) + 1.0}
    changed = b"".join(encode_record(one) for one in records)

    copied_out = tmp_path / "out"
    copied = copied_out / "runs/uj1-hope-nosleep"
    copied.parent.mkdir(parents=True)
    shutil.copytree(original, copied)
    (copied / RECORDS_FILE).write_bytes(changed)
    done_path = copied / "DONE"
    done = json.loads(done_path.read_bytes())
    done["outputs"][RECORDS_FILE] = hashlib.sha256(changed).hexdigest()
    done_path.write_text(json.dumps(done, ensure_ascii=False) + "\n", encoding="utf-8")
    assert done["outputs"][RECORDS_FILE] == hashlib.sha256((copied / RECORDS_FILE).read_bytes()).hexdigest()

    check = uj1._model_records_matched(copied)
    assert check.status == "FAIL" and "LEDGER_MISMATCH" in check.why

    plan = uj1.Plan(
        arms=("hope-nosleep",), out=copied_out, model=tmp_path / "model",
        tokenizer=tmp_path / "model", base=TINY, device="cpu", counter=None,
        code={}, look=uj1.Ended(0, "", ""),
    )
    journey = uj1.Journey(plan)
    item_ids = files.read_cuts(single.out / "world/learner/cuts.json")["obs"]["in"]["item_ids"]
    journey.seen["hope-nosleep"].update(
        item_ids=item_ids, result=json.loads((copied / "result.json").read_bytes()),
    )
    checked = journey.judge("hope-nosleep", (None, []), len(item_ids))
    assert checked["model-records-matched"].status == "FAIL"
    assert "LEDGER_MISMATCH" in checked["model-records-matched"].why


def test_the_run_with_the_open_registry(opened):
    assert opened.exit_code == 4, opened.stderr
    record = opened.record
    assert record["exit_code"] == 4
    for arm in BENCH:
        assert (record["arms"][arm]["status"], statuses(record, arm)) == (
            "PASS", dict.fromkeys(SIX, "PASS"),
        )  # fmt: skip
    assert statuses(record, "hope-nosleep") == dict.fromkeys(HOPE_CHECKS, "PASS")
    assert record["arms"]["hope-nosleep"]["status"] == "PASS"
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
    assert arm["status"] == "FAIL" and "LEDGER_MISMATCH" in arm["checks"]["run-ok"]["why"]
    assert not (found.out / "runs").exists()


def test_the_registry_of_the_repository_stays_hope_only(closed, opened, hope_only, half_open):
    assert registry_state() == "hope-only"
    baseline = (clean_tree.SOURCE / REGISTRY).read_bytes()
    assert baseline == (hope_only.code / REGISTRY).read_bytes()
    assert (clean_tree.SOURCE / REGISTRY).read_bytes() != (closed.code / REGISTRY).read_bytes()
    changed = git(opened.code, "diff", "--name-only", "HEAD~1", "HEAD").split()
    assert changed == [REGISTRY]
    for root in (closed.code, half_open):
        assert git(root, "diff", "--name-only", "HEAD~1", "HEAD").split() == [REGISTRY]


# --- 재시작 -----------------------------------------------------------------------------------


def test_the_session_goes_on_in_another_process(ran):
    for arm in arms_that_ran(ran):
        run, found = ran.run(arm), ran.record["arms"][arm]
        pids = {one["event"]: one["pid"] for one in lines(run / "events.jsonl")
                if one["event"] in ("start", "resume")}  # fmt: skip
        assert found["pids"] == {"script": ran.pid, **pids}
        assert len({ran.pid, pids["start"], pids["resume"]}) == 3
        assert json.loads((run / "DONE").read_bytes())["status"] == "OK"


def test_hope_sessions_are_distinct_and_close_the_resumed_feed(hope_only):
    run = hope_only.run("hope-nosleep")
    scripts = [
        one for one in hope_only.record["commands"]
        if one["arm"] == "hope-nosleep" and one["argv"][:2] == ["fcl", "script"]
    ]
    assert [Path(one["argv"][3]).name for one in scripts] == [
        "hope-nosleep-first.jsonl", "hope-nosleep-second.jsonl",
    ]
    prefixes = [
        [line["argv"][:2] for line in one["lines"]]
        for one in scripts
    ]
    assert prefixes == [
        [["session", "start"], ["experience", "add"], ["experience", "close"],
         ["ask", "--state"], ["save", "--state"], ["session", "stop"]],
        [["session", "resume"], ["restore", "--state"], ["experience", "close"],
         ["ask", "--state"], ["task", "--state"], ["source", "retract"],
         ["source", "replace"], ["experience", "close"], ["task", "--state"],
         ["session", "stop"]],
    ]
    assert all(line["exit_code"] == 0 for one in scripts for line in one["lines"])

    records = parse_records((run / RECORDS_FILE).read_bytes())
    questions = [one["item_id"] for one in records if one["record_type"] == "question"]
    events = lines(run / "events.jsonl")
    asked = [one["item_id"] for one in events if one["event"] == "asked"]
    qids = files.read_cuts(hope_only.out / "world/learner/cuts.json")["obs"]["in"]["item_ids"]
    item = hope_only.record["world"]["asked_item"]
    assert asked == [item, item, *qids, *qids]
    assert questions == asked
    feed_ends = [i for i, one in enumerate(records) if one["record_type"] == "feed-end"]
    assert len(feed_ends) == 2
    assert [one["item_id"] for one in records[feed_ends[-1] + 1:] if one["record_type"] == "question"] == qids
    predictions = lines(run / "outputs/predictions.jsonl")
    reasks = lines(run / "outputs/reasks.jsonl")
    assert [one["item_id"] for one in predictions] == qids
    assert len(reasks) == len(qids) + 2


def test_hope_rebuilds_keep_only_live_roots_and_finish_the_feed(hope_only):
    run = hope_only.run("hope-nosleep")
    state = hope_only.out / "state/hope-nosleep"
    source = lines(state / "source_ledger.jsonl")
    adds = [one for one in source if one["action"] == "add"]
    [retract] = [one for one in source if one["action"] == "retract"]
    [replacement] = [one for one in source if one["action"] == "replace"]
    n = len(adds)
    assert n >= 2
    assert [one["action"] for one in source] == ["add"] * n + ["retract", "replace"]
    root_a, root_b = adds[0]["root_id"], adds[1]["root_id"]
    root_c = root_id(replacement["piece_id"], replacement["text"])
    assert (retract["root_id"], replacement["replaces"], replacement["root_id"]) == (
        root_a, root_b, root_c,
    )
    assert replacement["text"] == "A red cube rests on the wooden table."

    records = parse_records((run / RECORDS_FILE).read_bytes())
    arm = next(one for one in records if one["record_type"] == "arm")
    k_w = arm["manifest"]["k_w"]
    assert k_w == 3
    checked = uj1._source_rebuilt(
        state, run, piece_ids=[one["piece_id"] for one in adds], root_a=root_a,
        root_b=root_b, root_c=root_c, k_w=k_w,
    )
    assert checked.status == "PASS", checked.why
    wrong = uj1._source_rebuilt(
        state, run, piece_ids=[one["piece_id"] for one in adds], root_a=root_a,
        root_b=root_b, root_c="f" * 64, k_w=k_w,
    )
    assert wrong.status == "FAIL" and wrong.why

    rebuilds = [one for one in records if one["record_type"] == "rebuild"]
    assert [(one["root_id"], one["replacement_root_id"]) for one in rebuilds] == [
        (root_a, None), (root_b, root_c),
    ]
    live_sets = [
        [root for root in (one["root_id"] for one in adds) if root != root_a],
        [root_c if one["root_id"] == root_b else one["root_id"]
         for one in adds if one["root_id"] != root_a],
    ]
    for rebuild, roots, exp in zip(rebuilds, live_sets, (n, n + 1), strict=True):
        assert rebuild["clocks"]["experience"] == exp
        assert rebuild["clocks"]["sleep"] == 0
        assert sum(write["steps"] for write in rebuild["writes"]) == k_w * (n - 1)
        assert all(write["source_root_ids"] == roots for write in rebuild["writes"])
    rebuild_events = [one for one in lines(run / "events.jsonl") if one["event"] == "rebuild"]
    assert [(one["reason"], one["root_id"], one["count"]) for one in rebuild_events] == [
        ("source_retract", root_a, n - 1), ("source_replace", root_b, n - 1),
    ]


def test_the_state_and_the_answer_come_back(ran):
    """판정과 따로, run 폴더의 기록에서 본다: 처음의 답은 예측이고 다시 물은 답은 reasks에 있다."""
    item = ran.record["world"]["asked_item"]
    for arm in arms_that_ran(ran):
        assert ran.record["arms"][arm]["checks"]["state-restored"]["status"] == "PASS"
        events = lines(ran.run(arm) / "events.jsonl")
        [suspended] = [one for one in events if one["event"] == "suspend"]
        restored = [one for one in events if one["event"] == "restore"]
        assert re.fullmatch(r"[0-9a-f]{64}", suspended["state_digest"])
        assert len(restored) == 2
        for one in restored:
            assert (one["snapshot"], one["bundle_sha256"], one["state_digest"]) == (
                suspended["snapshot"], suspended["bundle_sha256"], suspended["state_digest"],
            )
        first = lines(ran.run(arm) / "outputs/predictions.jsonl")[0]
        again = lines(ran.run(arm) / "outputs/reasks.jsonl")[0]
        assert first["item_id"] == again["item_id"] == item
        assert again["state_digest"] == suspended["state_digest"]
        for name in ("raw_text", "retry_texts", "response_kind"):
            assert again["answer"][name] == first[name]
        assert ran.record["arms"][arm]["checks"]["answer-kept"]["status"] == "PASS"


# --- 원장 -------------------------------------------------------------------------------------


@pytest.mark.parametrize("fixture_name", ["closed", "hope_only", "opened"])
def test_the_ledger_has_a_line_for_each_arm_that_ran(request, fixture_name):
    ran = request.getfixturevalue(fixture_name)
    arms = arms_that_ran(ran)
    rows = ledger.verify_ledger((ran.out / "ledger.tsv").read_bytes())
    expected = ["uj1-base", "uj1-ctx-full"]
    if fixture_name in ("hope_only", "opened"):
        expected.append("uj1-hope-nosleep")
    if fixture_name == "opened":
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
    def kind(one):
        argv = one["argv"]
        if argv[0] == "fcl-eval" and argv[1] == "ledger":
            return " ".join(argv[:3])
        return " ".join(argv[:2])

    kinds = [kind(one) for one in commands]
    sessions, scoring = [], []
    for arm, found in ran.record["arms"].items():
        if found["run_id"] is None:
            sessions.append("fcl script")
        else:
            sessions.extend(["fcl script", "fcl script"])
            scoring.extend([
                "fcl-eval score" if arm == "hope-nosleep" else "fcl report",
                "fcl-eval ledger append",
            ])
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



# --- CLI와 기록의 반례 ---------------------------------------------------------------------------


class HopeReplay(uj1.Journey):
    """실제 CLI 응답과 실행 기록 한 벌을 얻고, 각 반례에서 지정한 부분만 바꾼다."""

    def __init__(self, code, model, out, *, arms=("hope-nosleep",), original=None):
        super().__init__(uj1.Plan(
            arms=arms, out=out, model=model, tokenizer=model, base=TINY, device="cpu",
            counter=uj1.TokenCounter(model), code={}, look=uj1.Ended(0, "", ""),
        ))
        self.code = code
        self.original = original
        self.replies = {}
        self.suspend_events = None
        self.edit_reply = None
        self.edit_stdout = None
        self.edit_refusal_stdout = None
        self.refusal_stdout = {}
        self.edit_run = None
        self.add_refused_row = False

    def command(self, arm, program, *words):
        script = program == "fcl" and words[0] == "script"
        if script and arm == "hope-nosleep":
            phase = Path(words[-1]).stem.removeprefix("hope-nosleep-")
            ended = self.hope_script_reply(arm, phase, program, words)
        else:
            ended = self.call_cli(program, words)
            if script and arm in {"hope", "mel-full"} and self.edit_refusal_stdout is not None:
                ended = self.edit_refusal_stdout(arm, ended)
            if script and arm in {"hope", "mel-full"}:
                self.refusal_stdout[arm] = ended.stdout
        if script and arm == "hope" and self.add_refused_row:
            [row] = self.original.ledger_rows
            unexpected = {**row, "run_id": "uj1-hope", "arm": "hope"}
            del unexpected["prev_row_sha256"]
            ledger.append_ledger_file(self.ledger, unexpected)
        self.note(arm, [program, *words], ended, 0.0)
        return ended

    def call_cli(self, program, words):
        completed = clean_tree.run(self.code, program, *words)
        return uj1.Ended(completed.returncode, completed.stdout, completed.stderr)

    def hope_script_reply(self, arm, phase, program, words):
        run = self.run_dir(arm)
        if self.original is None:
            ended = self.call_cli(program, words)
            assert ended.code == 0, ended.stderr
            self.replies[phase] = ended
            if phase == "first":
                self.suspend_events = (run / "events.jsonl").read_bytes()
            return ended
        ended = self.original.replies[phase]
        if phase == "first":
            run.mkdir(parents=True)
            (run / "events.jsonl").write_bytes(self.original.suspend_events)
        else:
            shutil.copytree(
                self.original.run_dir(arm), run, dirs_exist_ok=True,
                ignore=shutil.ignore_patterns("result.json", "score_meta.json", "comparison.json"),
            )
            state = self.out / "state" / arm
            state.mkdir(parents=True)
            shutil.copyfile(self.original.out / "state" / arm / "source_ledger.jsonl",
                            state / "source_ledger.jsonl")
            if self.edit_run is not None:
                self.edit_run(run, state)
        if self.edit_reply is None and self.edit_stdout is None:
            return ended
        stdout = ended.stdout
        if self.edit_reply is not None:
            rows = ended.records()
            self.edit_reply(phase, rows)
            stdout = "".join(json.dumps(row) + "\n" for row in rows)
        if self.edit_stdout is not None:
            stdout = self.edit_stdout(phase, stdout)
        return uj1.Ended(ended.code, stdout, ended.stderr)


@pytest.fixture(scope="session")
def recorded_hope(code, model, tmp_path_factory):
    recorded = HopeReplay(code, model, tmp_path_factory.mktemp("recorded-hope") / "out")
    result = recorded.run()
    assert result["exit_code"] == 0, result["arms"]
    return recorded


@pytest.fixture
def hope_replay(recorded_hope, tmp_path):
    def replay(arms=("hope-nosleep",)):
        return HopeReplay(
            recorded_hope.code, recorded_hope.plan.model, tmp_path / "out",
            arms=arms, original=recorded_hope,
        )
    return replay


def check_hope_failure(result, name):
    check = result["arms"]["hope-nosleep"]["checks"][name]
    assert check["status"] == "FAIL", check
    assert result["exit_code"] == 1
    return check


def rewrite_output(run, relative, data):
    (run / relative).write_bytes(data)
    done_path = run / "DONE"
    done = json.loads(done_path.read_bytes())
    done["outputs"][relative] = hashlib.sha256(data).hexdigest()
    done_path.write_text(json.dumps(done, ensure_ascii=False) + "\n", encoding="utf-8")


def replay_hope_checks(journey):
    arm = "hope-nosleep"
    seen = journey.original.seen[arm]
    world = SimpleNamespace(folder=journey.original.out / "world", world_sha256=seen["world_hash"])
    journey.out.mkdir()
    journey.sessions(arm, world, seen["item_ids"][0])
    return journey.judge(arm, (None, []), len(seen["item_ids"]))


@pytest.mark.parametrize("index", [0, 1, 2, 3])
@pytest.mark.parametrize("remove", [False, True], ids=["changed", "missing"])
def test_every_reask_requires_its_cli_answer_line(hope_replay, index, remove):
    def edit(run, _state):
        relative = "outputs/reasks.jsonl"
        rows = lines(run / relative)
        answer = rows[index]["answer"]
        if remove:
            del answer["answer_line"]
        else:
            line = answer["answer_line"]
            answer["answer_line"] = "changed" if line is None else line + " changed"
        rewrite_output(run, relative, b"".join((json.dumps(row) + "\n").encode() for row in rows))

    journey = hope_replay()
    journey.edit_run = edit
    checks = replay_hope_checks(journey)
    assert checks["run-ok"].status == "PASS", checks
    assert checks["model-records-matched"].status == "FAIL", checks


@pytest.mark.parametrize("field", ["raw_text", "retry_texts", "response_kind", "trace", "state_digest"])
def test_task_reask_fields_match_its_reply_and_event(hope_replay, field):
    def edit(run, _state):
        relative = "outputs/reasks.jsonl"
        rows = lines(run / relative)
        if field == "state_digest":
            rows[2][field] = "0" * 64
        else:
            del rows[2]["answer"][field]
        rewrite_output(run, relative, b"".join((json.dumps(row) + "\n").encode() for row in rows))

    journey = hope_replay()
    journey.edit_run = edit
    checks = replay_hope_checks(journey)
    assert checks["model-records-matched"].status == "FAIL", checks


def test_reasks_allow_a_changed_answer_after_rebuild(hope_replay):
    journey = hope_replay()
    before_task = journey.original.replies["second"].records()[4]["result"]["answers"]
    line = before_task[0]["answer_line"]
    changed = "changed" if line is None else line + " changed after rebuild"

    def edit_reply(phase, rows):
        if phase == "second":
            rows[8]["result"]["answers"][0]["answer_line"] = changed

    def edit_run(run, _state):
        relative = "outputs/reasks.jsonl"
        rows = lines(run / relative)
        rows[2]["answer"]["answer_line"] = changed
        rewrite_output(run, relative, b"".join((json.dumps(row) + "\n").encode() for row in rows))

    journey.edit_reply = edit_reply
    journey.edit_run = edit_run
    checks = replay_hope_checks(journey)
    assert checks["run-ok"].status == "PASS", checks
    assert checks["model-records-matched"].status == "PASS", checks


@pytest.mark.parametrize(("index", "recorded_line", "cli_line", "expected"), [
    pytest.param(0, {"answer_line": None}, {"answer_line": None}, "PASS", id="first-null"),
    pytest.param(-1, {"answer_line": None}, {"answer_line": None}, "PASS", id="last-null"),
    pytest.param(-1, {}, {}, "FAIL", id="missing-both"),
    pytest.param(-1, {}, {"answer_line": None}, "FAIL", id="missing-recorded"),
    pytest.param(-1, {"answer_line": None}, {}, "FAIL", id="missing-cli"),
    pytest.param(-1, {"answer_line": None}, {"answer_line": ""}, "FAIL", id="null-vs-empty"),
    pytest.param(-1, {"answer_line": "x"}, {"answer_line": None}, "FAIL", id="text-vs-null"),
    pytest.param(-1, {"answer_line": 123}, {"answer_line": 123}, "FAIL", id="integer"),
    pytest.param(-1, {"answer_line": True}, {"answer_line": True}, "FAIL", id="boolean"),
])
def test_reasks_require_matching_nullable_answer_lines(
    recorded_hope, tmp_path, index, recorded_line, cli_line, expected,
):
    arm = "hope-nosleep"
    seen = recorded_hope.seen[arm]
    run = tmp_path / "run"
    shutil.copytree(recorded_hope.run_dir(arm), run)
    again = dict(seen["again"])
    after_answers = [dict(answer) for answer in seen["after_answers"]]
    reply = again if index == 0 else after_answers[-1]
    relative = "outputs/reasks.jsonl"
    rows = lines(run / relative)
    for answer, fields in ((rows[index]["answer"], recorded_line), (reply, cli_line)):
        del answer["answer_line"]
        answer.update(fields)
    rewrite_output(run, relative, b"".join((json.dumps(row) + "\n").encode() for row in rows))

    check = uj1._model_records_matched(
        run, seen["item_ids"], seen["answer"], again=again, piece_count=seen["piece_count"],
        final_task_ids=seen["final_task_ids"], before_answers=seen["before_answers"],
        after_answers=after_answers,
    )
    assert check.status == expected, check


@pytest.mark.parametrize("line", [5, 9])
def test_hope_task_rejects_an_unknown_response_kind(hope_replay, line):
    def edit(phase, rows):
        if phase == "second":
            rows[line - 1]["result"]["answers"][0]["response_kind"] = "INVALID_TEST_KIND"

    journey = hope_replay()
    journey.edit_reply = edit
    assert replay_hope_checks(journey)["run-ok"].status == "FAIL"


@pytest.mark.parametrize(("field", "value"), [
    ("exit_code", float("nan")),
    ("expected", float("nan")),
    ("exit_code", float("inf")),
    ("expected", float("-inf")),
])
def test_nonfinite_script_fields_still_produce_a_failure_report(hope_replay, field, value):
    def edit(phase, rows):
        if phase == "first":
            rows[0][field] = value

    journey = hope_replay()
    journey.edit_reply = edit
    check_hope_failure(journey.run(), "run-ok")
    report = json.loads((journey.out / uj1.RESULT_FILE).read_bytes())
    assert report["exit_code"] == 1
    assert report["arms"]["hope-nosleep"]["status"] == "FAIL"


class TransformerReplies(uj1.Journey):
    """Replay the script output while running the journey's session checks."""

    def __init__(self, tmp_path, arm):
        super().__init__(uj1.Plan(
            arms=(arm,), out=tmp_path / "out", model=tmp_path, tokenizer=tmp_path,
            base=TINY, device="cpu", counter=None, code={}, look=uj1.Ended(0, "", ""),
        ))
        self.out.mkdir()
        self.replies = {}

    def command(self, arm, program, *words):
        assert (program, *words[:2]) == ("fcl", "script", "--file")
        rows = self.replies[words[-1].stem]
        ended = uj1.Ended(0, "".join(json.dumps(row) + "\n" for row in rows), "")
        self.note(arm, [program, *words], ended, 0.0)
        return ended


def transformer_script_results(arm, run_id, item_ids):
    digest = "a" * 64
    start = dict(run_id=run_id, arm=arm, group="transformer", served_w=256, state_digest="b" * 64)
    pieces = [dict(piece_id=f"p{n}", root_id="c" * 64) for n in range(1, 3)]
    close = dict(cell="in", state_digest=digest)
    answers = [
        dict(item_id=item_id, response_kind="answer", raw_text="yes", retry_texts=[], answer_line="yes")
        for item_id in item_ids
    ]
    save = dict(snapshot=uj1.SNAPSHOT, bundle_sha256="d" * 64, state_digest=digest)
    restored = dict(snapshot=uj1.SNAPSHOT, state_digest=digest, pieces=len(pieces))

    def task(found):
        return dict(cell="in", readout_mode="gen", answers=[dict(answer) for answer in found])

    stages = {
        "first": [
            ("session start", dict(start)),
            ("experience add", dict(cell="in", added=len(pieces), pieces=pieces)),
            ("experience close", dict(close)),
            ("ask", task(answers[:1])),
            ("save", save),
            ("session stop", dict(run_id=run_id, run_state="SUSPENDED")),
        ],
        "second": [
            ("session resume", dict(start, cell="in", restored=dict(restored))),
            ("restore", dict(restored, cell="in")),
            ("experience close", dict(close)),
            ("ask", task(answers[:1])),
            ("task", task(answers)),
            ("session stop", dict(run_id=run_id, run_state="OK", done={"status": "OK"})),
        ],
    }
    return {
        f"{arm}-{phase}": [
            dict(line=line, command=command, ok=True, exit_code=0, result=result)
            for line, (command, result) in enumerate(stages[phase], start=1)
        ]
        for phase in stages
    }


@pytest.mark.parametrize("arm", BENCH)
@pytest.mark.parametrize(("phases", "line", "path", "value"), [
    pytest.param((), 0, (), None, id="valid"),
    pytest.param(("first",), 1, ("result",), {}, id="empty-start"),
    pytest.param(("first",), 2, ("result",), {}, id="empty-add"),
    pytest.param(("first",), 3, ("result",), {}, id="empty-first-close"),
    pytest.param(("first",), 5, ("result", "state_digest"), "bad", id="bad-save-digest"),
    pytest.param(("first",), 6, ("result",), {}, id="empty-suspend"),
    pytest.param(("second",), 1, ("result",), {}, id="empty-resume"),
    pytest.param(("second",), 2, ("result", "state_digest"), "bad", id="bad-restore-digest"),
    pytest.param(("second",), 3, ("result",), {}, id="empty-second-close"),
    pytest.param(("second",), 3, ("result", "state_digest"), None, id="missing-close-digest"),
    pytest.param(("first", "second"), 4, ("result", "answers", 0, "item_id"), "not-requested",
                 id="same-wrong-item"),
    pytest.param(("second",), 5, ("result",), {}, id="empty-task"),
    pytest.param(("second",), 5, ("result", "cell"), "near", id="wrong-task-cell"),
    pytest.param(("second",), 5, ("result", "readout_mode"), "choice-gen", id="wrong-task-mode"),
    pytest.param(("second",), 5, ("result", "answers", 1, "item_id"), "q1", id="wrong-task-item-order"),
    pytest.param(("second",), 5, ("result", "answers", 0, "response_kind"), "INVALID_TEST_KIND",
                 id="unknown-task-kind"),
    pytest.param(("second",), 5, ("result", "answers", 0, "answer_line"), 123,
                 id="invalid-task-answer-line"),
    pytest.param(("second",), 6, ("result",), {}, id="empty-final-stop"),
])
def test_transformer_checks_each_script_result(tmp_path, arm, phases, line, path, value):
    journey = TransformerReplies(tmp_path, arm)
    world = SimpleNamespace(folder=tmp_path / "world", world_sha256="e" * 64)
    item_ids = ["q1", "q2"]
    files.write_cuts(world.folder / files.CUTS_FILE, {
        rendering: {tier: {"pieces": 2, "item_ids": item_ids} for tier in ("in", "near", "over2")}
        for rendering in ("obs", "doc")
    })
    journey.replies = transformer_script_results(arm, journey.run_id(arm), item_ids)
    for phase in phases:
        target = journey.replies[f"{arm}-{phase}"][line - 1]
        for part in path[:-1]:
            target = target[part]
        if value is None:
            del target[path[-1]]
        else:
            target[path[-1]] = value

    journey.sessions(arm, world, item_ids[0])
    seen = journey.seen[arm]
    check = uj1.run_ok(
        seen["codes"], {"status": "OK"}, line_codes=seen["line_codes"], flow_ok=seen["flow_ok"],
    )
    assert check.status == ("FAIL" if phases else "PASS"), check


@pytest.mark.parametrize(("script", "line", "field", "value"), [
    pytest.param("second", 8, "result", None, id="final-close-no-result"),
    pytest.param("second", 8, "state_digest", None, id="final-close-no-digest"),
    pytest.param("second", 8, "state_digest", "0" * 64, id="final-close-wrong-digest"),
    pytest.param("first", 3, "result", None, id="first-close-no-result"),
    pytest.param("first", 4, "result", None, id="first-ask-no-result"),
    pytest.param("first", 3, "command", "experience add", id="first-close-wrong-command"),
])
def test_incomplete_hope_script_reply_fails(hope_replay, script, line, field, value):
    def edit(phase, rows):
        if phase == script:
            row = rows[line - 1]
            fields = row if field in {"command", "result"} else row["result"]
            if value is None:
                del fields[field]
            else:
                fields[field] = value

    journey = hope_replay()
    journey.edit_reply = edit
    result = journey.run()
    checked = check_hope_failure(result, "run-ok")
    assert "script/result sequence matches" not in checked["why"]
    scripts = [Path(cmd["argv"][-1]).name for cmd in result["commands"]
               if cmd["argv"][:2] == ["fcl", "script"]]
    expected = ["hope-nosleep-first.jsonl"]
    if script == "second":
        expected.append("hope-nosleep-second.jsonl")
    assert scripts == expected


@pytest.mark.parametrize(("script", "mutation"), [
    pytest.param("first", "extra-seven", id="first-extra-seven"),
    pytest.param("second", "error-extra-eleven", id="second-error-extra-eleven"),
    pytest.param("second", "auto-close-null-line", id="second-auto-close-null-line"),
    pytest.param("first", "broken-json", id="first-broken-json"),
    pytest.param("second", "non-object", id="second-non-object"),
    pytest.param("second", "duplicate-line", id="second-duplicate-line"),
    pytest.param("second", "out-of-order", id="second-out-of-order"),
    pytest.param("second", "missing-line", id="second-missing-line"),
])
def test_script_stdout_has_exact_ordered_line_coverage(hope_replay, script, mutation):
    def edit(phase, rows):
        if phase != script:
            return
        if mutation == "extra-seven":
            rows.append({**rows[-1], "line": 7})
        elif mutation == "error-extra-eleven":
            rows.append({
                **rows[-1], "line": 11, "ok": False, "exit_code": 2,
                "error": {"code": "UNEXPECTED", "message": "unexpected result"},
            })
        elif mutation == "auto-close-null-line":
            rows.append({
                "line": None, "command": "session stop", "ok": True, "exit_code": 0,
                "error": None, "result": {},
            })
        elif mutation == "duplicate-line":
            rows.insert(8, dict(rows[7]))
        elif mutation == "out-of-order":
            rows[7], rows[8] = rows[8], rows[7]
        elif mutation == "missing-line":
            rows.pop(7)

    journey = hope_replay()
    if mutation in {"broken-json", "non-object"}:
        suffix = "{broken\n" if mutation == "broken-json" else "[]\n"
        journey.edit_stdout = lambda phase, stdout: stdout + suffix if phase == script else stdout
    else:
        journey.edit_reply = edit
    check_hope_failure(journey.run(), "run-ok")


@pytest.mark.parametrize("value", [
    pytest.param(False, id="false-boolean"),
    pytest.param(1, id="integer-one"),
    pytest.param("false", id="false-text"),
])
def test_second_script_line_eight_requires_success_boolean(hope_replay, value):
    def edit(phase, rows):
        if phase == "second":
            rows[7]["ok"] = value

    journey = hope_replay()
    journey.edit_reply = edit
    check_hope_failure(journey.run(), "run-ok")


def test_both_asks_must_answer_the_requested_item(hope_replay):
    def edit(_phase, rows):
        rows[3]["result"]["answers"][0]["item_id"] = "not-requested"

    journey = hope_replay()
    journey.edit_reply = edit
    check_hope_failure(journey.run(), "answer-kept")


def test_reask_answer_line_must_match_the_cli_reply(hope_replay):
    def edit(run, _state):
        relative = "outputs/reasks.jsonl"
        rows = lines(run / relative)
        rows[0]["answer"]["answer_line"] = "changed-answer"
        rewrite_output(run, relative, b"".join((json.dumps(row) + "\n").encode() for row in rows))

    journey = hope_replay()
    journey.edit_run = edit
    check_hope_failure(journey.run(), "model-records-matched")


def test_predictions_keep_the_requested_order(hope_replay):
    def edit(run, _state):
        relative = "outputs/predictions.jsonl"
        rows = lines(run / relative)
        assert len(rows) > 1
        rows.reverse()
        rewrite_output(run, relative, b"".join((json.dumps(row) + "\n").encode() for row in rows))

    journey = hope_replay()
    journey.edit_run = edit
    check_hope_failure(journey.run(), "model-records-matched")


def test_reasks_keep_the_requested_order(hope_replay):
    def edit(run, _state):
        relative = "outputs/reasks.jsonl"
        rows = lines(run / relative)
        assert len(rows) > 2
        rows[1:] = reversed(rows[1:])
        rewrite_output(run, relative, b"".join((json.dumps(row) + "\n").encode() for row in rows))

    journey = hope_replay()
    journey.edit_run = edit
    check_hope_failure(journey.run(), "model-records-matched")


def test_reasks_require_the_matching_ask_index(hope_replay):
    def edit(run, _state):
        relative = "outputs/reasks.jsonl"
        rows = lines(run / relative)
        rows[-1]["ask_index"] = 999
        rewrite_output(run, relative, b"".join((json.dumps(row) + "\n").encode() for row in rows))

    journey = hope_replay()
    journey.edit_run = edit
    check_hope_failure(journey.run(), "model-records-matched")


def test_model_questions_must_follow_the_final_feed_end(hope_replay):
    def edit(run, _state):
        rows = parse_records((run / RECORDS_FILE).read_bytes())
        final_close = max(index for index, row in enumerate(rows) if row["record_type"] == "feed-end")
        assert rows[final_close + 1:] and rows[-1]["record_type"] == "question"
        rows.append(rows.pop(final_close))
        changed = b"".join(encode_record({**row, "seq": index}) for index, row in enumerate(rows, 1))
        rewrite_output(run, RECORDS_FILE, changed)

    journey = hope_replay()
    journey.edit_run = edit
    check_hope_failure(journey.run(), "model-records-matched")


@pytest.mark.parametrize("arms", [
    pytest.param(("hope", "hope-nosleep", "mel-full"), id="with-a-run"),
    pytest.param(("hope", "mel-full"), id="refusals-only"),
])
def test_the_ledger_rejects_rows_for_refused_arms(hope_replay, arms):
    journey = hope_replay(arms)
    journey.add_refused_row = True
    result = journey.run()
    data = journey.ledger.read_bytes()
    rows = ledger.verify_ledger(data, expected_head=ledger.ledger_head(data))
    expected = [("uj1-hope", "hope")]
    if "hope-nosleep" in arms:
        expected.append(("uj1-hope-nosleep", "hope-nosleep"))
    assert [(row["run_id"], row["arm"]) for row in rows] == expected
    assert result["arms"]["hope"]["checks"]["ledger-verified"]["status"] == "FAIL"
    assert result["exit_code"] == 1


@pytest.mark.parametrize("mutation", [
    pytest.param("malformed", id="malformed-stdout"),
    pytest.param("extra", id="extra-output-line"),
])
@pytest.mark.parametrize("arm", ["hope", "mel-full"], ids=["first-refusal-arm", "second-refusal-arm"])
def test_refused_arms_require_exactly_one_json_line(hope_replay, arm, mutation):
    def edit(found_arm, ended):
        if found_arm != arm:
            return ended
        if mutation == "malformed":
            return uj1.Ended(ended.code, ended.stdout + "{broken\n", ended.stderr)
        row = json.loads(ended.stdout.splitlines()[0])
        return uj1.Ended(
            ended.code, ended.stdout + json.dumps({**row, "line": 2}) + "\n", ended.stderr,
        )

    journey = hope_replay((arm,))
    journey.edit_refusal_stdout = edit
    result = journey.run()
    assert result["arms"][arm]["status"] == "FAIL"
    assert result["exit_code"] == 1


@pytest.mark.parametrize("value", [
    pytest.param(True, id="true-boolean"),
    pytest.param(0, id="integer-zero"),
])
@pytest.mark.parametrize("arm", ["hope", "mel-full"], ids=["first-refusal-arm", "second-refusal-arm"])
def test_refusal_stdout_requires_false_boolean_ok(hope_replay, arm, value):
    def edit(found_arm, ended):
        if found_arm != arm:
            return ended
        row = json.loads(ended.stdout.splitlines()[0])
        row["ok"] = value
        return uj1.Ended(ended.code, json.dumps(row) + "\n", ended.stderr)

    journey = hope_replay((arm,))
    journey.edit_refusal_stdout = edit
    result = journey.run()
    assert result["arms"][arm]["status"] == "FAIL"
    assert result["exit_code"] == 1


@pytest.mark.parametrize(("arm", "error_code"), [
    pytest.param("hope", "ARM_NOT_AVAILABLE", id="first-refusal-arm"),
    pytest.param("mel-full", "GROUP_NOT_AVAILABLE", id="second-refusal-arm"),
])
def test_refusal_stdout_is_one_expected_failure_line(hope_replay, arm, error_code):
    journey = hope_replay((arm,))
    result = journey.run()
    raw = journey.refusal_stdout[arm]
    assert len(raw.splitlines()) == 1
    [row] = [json.loads(raw.splitlines()[0])]
    assert type(row.get("line")) is int and row["line"] == 1
    assert type(row.get("ok")) is bool and row["ok"] is False
    assert row.get("expected") is True
    assert isinstance(row.get("error"), dict) and row["error"].get("code") == error_code
    assert result["arms"][arm]["status"] == "NOT RUN"


@pytest.mark.parametrize("leftover", [
    pytest.param("blank", id="blank-ledger"),
    pytest.param("header-only", id="header-only-ledger"),
    pytest.param("recorded", id="recorded-ledger-row"),
])
def test_refusal_only_execution_rejects_a_leftover_ledger(hope_replay, leftover):
    journey = hope_replay(("hope", "mel-full"))
    verify = journey.verify
    data = {
        "blank": b"",
        "header-only": ledger.LEDGER_HEADER,
        "recorded": journey.original.ledger.read_bytes(),
    }[leftover]

    def verify_with_leftover():
        journey.ledger.write_bytes(data)
        return verify()

    journey.verify = verify_with_leftover
    result = journey.run()
    assert journey.ledger.read_bytes() == data
    if leftover == "header-only":
        [checked] = [
            command for command in result["commands"]
            if command["argv"][:3] == ["fcl-eval", "ledger", "verify"]
        ]
        assert checked["exit_code"] == 0
    assert result["exit_code"] == 1
    assert all(arm["status"] == "FAIL" for arm in result["arms"].values())
    assert all(
        arm["checks"]["ledger-verified"]["status"] == "FAIL"
        for arm in result["arms"].values()
    )


def test_a_missing_final_ledger_head_fails_all_arms(hope_replay):
    journey = hope_replay(("hope", "hope-nosleep"))
    verify = journey.verify

    def verify_without_head():
        journey.head = None
        return verify()

    journey.verify = verify_without_head
    result = journey.run()
    assert result["arms"]["hope-nosleep"]["checks"]["ledger-verified"]["status"] == "FAIL"
    assert result["exit_code"] == 1
    assert all(
        arm["checks"]["ledger-verified"]["status"] == "FAIL"
        for arm in result["arms"].values()
    )


@pytest.mark.parametrize("status", ["PLACEHOLDER", "UNKNOWN"])
def test_source_rebuilt_requires_pass_for_completion(status):
    checks = {name: uj1.Check("PASS", "ok") for name in HOPE_CHECKS}
    checks["source-rebuilt"] = uj1.Check(status, "unexpected status")
    observed = uj1.status_of("hope-nosleep", checks)
    assert observed == "FAIL" and uj1.exit_code([observed]) == 1


def test_replacement_origin_must_be_observed(hope_replay):
    def edit(_run, state):
        path = state / "source_ledger.jsonl"
        rows = lines(path)
        [replacement] = [row for row in rows if row["action"] == "replace"]
        replacement["origin"] = "other"
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

    journey = hope_replay()
    journey.edit_run = edit
    check_hope_failure(journey.run(), "source-rebuilt")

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


@pytest.mark.parametrize("field", FIVE)
def test_answer_kept_rejects_each_changed_field(field):
    changed = ["Tarn"] if field == "retry_texts" else "Tarn"
    found = uj1.answer_kept(ANSWER, {**ANSWER, field: changed})
    assert found.status == "FAIL" and field in found.why
    assert "Tarn" not in found.why and "Vell" not in found.why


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


@pytest.mark.parametrize("code", ["GROUP_NOT_AVAILABLE", "ARM_NOT_AVAILABLE"])
@pytest.mark.parametrize(("field", "value", "status"), [
    pytest.param(None, None, "NOT RUN", id="valid"),
    pytest.param("command", None, "FAIL", id="missing-command"),
    pytest.param("command", "ask", "FAIL", id="wrong-command"),
    pytest.param("exit_code", None, "FAIL", id="missing-line-exit"),
    pytest.param("exit_code", 0, "FAIL", id="success-line-exit"),
    pytest.param("exit_code", False, "FAIL", id="boolean-line-exit"),
    pytest.param("exit_code", 2.0, "FAIL", id="float-line-exit"),
    pytest.param("message", None, "FAIL", id="missing-message"),
    pytest.param("message", "", "FAIL", id="empty-message"),
    pytest.param("message", " \t", "FAIL", id="blank-message"),
    pytest.param("message", 42, "FAIL", id="nonstring-message"),
])
def test_refused_script_start_requires_a_session_start_error(code, field, value, status):
    row = dict(line=1, command="session start", ok=False, expected=True, exit_code=2,
               error={"code": code, "message": "arm is unavailable"})
    if field is not None:
        target = row["error"] if field == "message" else row
        if value is None:
            del target[field]
        else:
            target[field] = value

    assert uj1.refused_start(row, code, script_exit=0).status == status


def test_the_status_of_an_arm():
    six = {name: GOOD[name] for name in SIX}
    hope = {
        **six,
        "source-rebuilt": uj1.Check("PASS", "ok"),
        "model-records-matched": uj1.Check("PASS", "ok"),
    }
    waiting = uj1.Check("NOT RUN", "closed")
    assert uj1.status_of("mel-full", GOOD) == "PLACEHOLDER"
    assert uj1.status_of("mel-full", dict.fromkeys(SEVEN, waiting)) == "NOT RUN"
    assert uj1.status_of("mel-full", six) == "FAIL"  # 빈 자리인지 보지 않은 군이다
    assert uj1.status_of("hope", six) == "FAIL"
    assert uj1.status_of("hope", dict.fromkeys(SIX, waiting)) == "NOT RUN"
    assert uj1.status_of("hope-nosleep", hope) == "PASS"
    assert uj1.status_of("hope-nosleep", {name: waiting for name in HOPE_CHECKS}) == "NOT RUN"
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
    program = f"import subprocess, sys; subprocess.Popen([sys.executable, '-B', '-c', '{wait}']); {wait}"
    ended = uj1.spawn([sys.executable, "-B", "-c", program], dict(os.environ), limit=3.0)
    assert ended.code is None


def test_a_child_within_its_limit_keeps_its_code_and_text():
    program = "import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"
    ended = uj1.spawn([sys.executable, "-B", "-c", program], dict(os.environ), limit=60.0)
    assert (ended.code, ended.stdout, ended.stderr) == (3, "out\n", "err\n")


def test_the_lines_of_a_script_are_read_whole():
    """답에는 어떤 문자든 온다. 끊긴 줄은 버린다."""
    text = '{"line": 1, "result": "a\u2028b\u0085c"}\n{"line": 2}\n{"line": 3, "res'
    found = uj1.Ended(None, text, "").records()
    assert found == [{"line": 1, "result": "a\u2028b\u0085c"}, {"line": 2}]


@pytest.mark.parametrize("stdout", [
    pytest.param('{"line":1}\n\n', id="extra-lf"),
    pytest.param('{"line":1}\n \t\n', id="whitespace-line"),
    pytest.param('{"line":1}\n \r\t\n', id="whitespace-with-cr"),
    pytest.param('{"line":1}\n\n{"line":2}\n', id="middle-empty-line"),
    pytest.param('{"line":1,"ok":false,"ok":true}\n', id="duplicate-ok"),
    pytest.param('{"line":99,"line":1}\n', id="duplicate-line"),
    pytest.param('{"line":1,"result":{"ok":false,"ok":true}}\n', id="nested-duplicate"),
    pytest.param('{"line":1,"exit_code":NaN}\n', id="nan"),
    pytest.param('{"line":1,"exit_code":Infinity}\n', id="infinity"),
    pytest.param('{"line":1,"exit_code":-Infinity}\n', id="negative-infinity"),
    pytest.param('{"line":1,"exit_code":1e1000}\n', id="overflowing-number"),
])
def test_strict_script_stdout_rejects_non_json_rows(stdout):
    with pytest.raises(ValueError):
        uj1.Ended(0, stdout, "").records(strict=True)


def test_strict_script_stdout_uses_lf_boundaries():
    assert uj1.Ended(0, "", "").records(strict=True) == []
    row = {"line": 1, "result": "a\u2028b\u2029c"}
    text = json.dumps(row, ensure_ascii=False)
    for stdout in (text, text + "\n"):
        assert uj1.Ended(0, stdout, "").records(strict=True) == [row]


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
    "arms", ["", "base,", "base,other", "rag", "hope-nosleep,hope-nosleep", "base,ctx-full,base", "base, hope"],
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

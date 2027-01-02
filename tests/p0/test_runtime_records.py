"""run 기록의 시험: 봉인의 차례, manifest, `DONE`의 목록, 원시 출력과 답, 자기 점검, 자리, 장부의 줄, 잠금.

모두 시험용 어댑터와 backend(이름에 Double)로 돈다. 모델이 없으므로 통과는 「arm이 돈다」는
증거가 아니다. 코드 상태는 넘겨주거나 임시 git 저장소에서 읽는다: 지금 작업 폴더가 깨끗한지에
기대지 않는다.
"""

from __future__ import annotations

import errno
import fcntl
import json
import os
import shutil
import subprocess
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

import pytest

from fcl.contracts import ledger as run_ledger
from fcl.contracts.adapter import Answer, arm_manifest_sha256
from fcl.contracts.budget import budget_values
from fcl.contracts.canon import hash_obj, json_bytes, parse_json, root_id, sha256_hex
from fcl.contracts.errors import (
    ARM_NOT_AVAILABLE,
    BAD_REQUEST,
    BUDGET_EXCEEDED,
    INTERNAL,
    LEDGER_MISMATCH,
    STATE_LOCKED,
    ContractError,
)
from fcl.contracts.ledger import UNSCORED, check_report, parse_metrics, verify_ledger
from fcl.contracts.protocol import SEEDS
from fcl.contracts.scoring import read_predictions
from fcl.contracts.vocab import BUDGET_KEYS
from fcl.runtime import code_state, recorder
from fcl.runtime import manifest as records
from fcl.runtime.code_state import code_root, read_code_state
from fcl.runtime.paths import RESULTS_DIR_ENV
from fcl.runtime.recorder import append_run_line, contaminated, self_check
from fcl.runtime.remote.codecheck import SYNC_JSON, content_sha256
from fcl.runtime.session import Session
from fcl.runtime.state_store import StateStore
from tests.contract.test_run_ledger import World, score
from tests.p0 import runtime_doubles as doubles
from tests.p0.runtime_doubles import (
    CODE,
    DOUBLE_RUNTIME,
    HASH,
    OpenBackendDouble,
    calls,
    child,
    done,
    events,
    lines,
    metrics,
    piece,
    question,
    running,
    start_payload,
    world_config,
    write_config,
)


def play(root, *item_ids, **arguments):
    """칸 하나의 세션: 조각 하나, 문항들, shutdown. run 폴더를 돌려준다."""
    with running(**{"config": world_config(1), **arguments}) as client:
        client.ok("session_start", start_payload(root))
        client.feed(1)
        client.ok("end_feed")
        for item_id in item_ids or ("i1",):
            client.ask(item_id)
        client.ok("shutdown")
    return root / "runs/r1"


# --- 봉인 -----------------------------------------------------------------------------------


def test_the_manifest_is_the_first_file_and_is_sealed_once(tmp_path, monkeypatch):
    before = []
    write = records.write_manifest

    def observed(run_dir, manifest):
        before.append([path.name for path in Path(run_dir).iterdir()])
        return write(run_dir, manifest)

    monkeypatch.setattr(records, "write_manifest", observed)
    run = play(tmp_path)
    assert before == [[]]
    found = events(tmp_path)
    assert found[0]["event"] == "start" and found[-1]["event"] == "end"
    assert found[0]["manifest_sha256"] == sha256_hex((run / "manifest.json").read_bytes())
    # 봉인하기 전에 잰 것과 끝낼 때 잰 것
    for event in (found[0], found[-1]):
        assert event["contaminated"] is contaminated(event["host"])


@pytest.mark.parametrize(
    "adapter", [doubles.EagerAdapterDouble, doubles.QuietEagerAdapterDouble]
)
def test_a_group_that_uses_the_model_while_opening_opens_no_session(tmp_path, adapter):
    with running(config=world_config(1), adapter=adapter) as client:
        assert client.refused("session_start", start_payload(tmp_path)) == INTERNAL
        assert client.ok("status")["state"] == "before_session"
    assert not (tmp_path / "runs").exists() and not (tmp_path / "state/r1").exists()


class NamelessArmAdapterDouble(doubles.AdapterDouble):
    def arm_manifest(self):
        return {"name": "double"}  # 최대 출력 길이가 없다


@pytest.mark.parametrize(
    "arguments, changes, code",
    [
        ({"adapter": NamelessArmAdapterDouble}, {}, INTERNAL),
        ({"code_state": {**CODE, "dirty": True}}, {}, BAD_REQUEST),  # diff의 hash가 없다
        ({}, {"arm": "agent"}, ARM_NOT_AVAILABLE),
        ({}, {"checkpoint": "somewhere"}, BAD_REQUEST),
    ],
)
def test_a_start_that_fails_a_check_leaves_no_run_folder(tmp_path, arguments, changes, code):
    payload = start_payload(tmp_path)
    with running(config=world_config(1), **arguments) as client:
        assert client.refused("session_start", {**payload, **changes}) == code
        assert not (tmp_path / "runs").exists()
    with running(config=world_config(1)) as client:
        client.ok("session_start", payload)  # 같은 자리에서 다시 시작할 수 있다


def test_a_used_folder_is_not_used_again(tmp_path):
    run = play(tmp_path)
    before = records.hash_outputs(run)
    with running(config=world_config(1)) as client:
        payload = start_payload(tmp_path)
        assert client.refused("session_start", payload) == BAD_REQUEST
        payload["run_dir"] = str(tmp_path / "runs/r2")
        assert client.refused("session_start", payload) == BAD_REQUEST  # 상태 폴더가 쓰였다
        payload["state_dir"] = str(tmp_path / "runs/r2/state")
        assert client.refused("session_start", payload) == BAD_REQUEST  # run 폴더 안이다
    assert records.hash_outputs(run) == before and not (tmp_path / "runs/r2").exists()


def test_what_the_manifest_says(tmp_path):
    limits = {"calls": 50, "wall_ms": 60_000_000}
    with running(config=world_config(1, 2)) as client:
        started = client.ok("session_start", start_payload(tmp_path, budget=limits))
    manifest = records.read_manifest(tmp_path / "runs/r1")
    assert manifest["run_id"] == "r1" and manifest["code"] == CODE
    assert manifest["data"] == {
        "generator_version": "g1", "world_sha256": HASH, "split_id": "dev",
        "seal_manifest_sha256": None, "reference_tokenizer_sha256": HASH,
        "question_subset_id": None, "tiers": ["in", "near"], "rendering": "doc",
    }  # fmt: skip
    execution = manifest["execution"]
    assert (execution["group"], execution["arm"]) == ("transformer", "ctx-full")
    assert execution["session_budget"] == {**dict.fromkeys(BUDGET_KEYS), **limits}
    assert execution["seeds"] == {**dict.fromkeys(SEEDS), "world_seed": 1, "harness_seed": 5}
    arm = hash_obj({"name": "double", "max_new_tokens": 40})
    assert execution["arm_manifest_sha256"] == started["arm_manifest_sha256"] == arm
    assert execution["decode"]["max_new_tokens"] == 40
    assert execution["decode"]["stop_token_ids"] == [2]  # 대역의 backend가 멈추는 token
    assert execution["device"] == "cpu" and "readout_mode" not in execution
    assert execution["harness"]["served_context_w"] == 2048
    model = manifest["model"]
    assert (model["id"], model["revision"]) == (doubles.MODEL, doubles.REVISION)
    assert (model["dtype"], model["weights_origin"]) == ("float32", "pinned-revision")
    environment = manifest["environment"]
    assert environment["lock_sha256"] == sha256_hex((code_root() / "uv.lock").read_bytes())
    assert environment["env"] == records.select_env(os.environ)
    assert environment["threads"] >= 1


class ArmAdapterDouble(doubles.AdapterDouble):
    settings = {"name": "double", "max_new_tokens": 40, "search": {"k": 5}}

    def arm_manifest(self):
        return self.settings


class OtherArmAdapterDouble(ArmAdapterDouble):
    settings = {"name": "double", "max_new_tokens": 40, "search": {"k": 6}}


def test_the_arm_settings_are_hashed_with_the_function_of_the_contract(tmp_path):
    """군이 준 설정의 hash가 `session_start`의 응답과 run manifest에 있다. 설정이 다르면 다르다."""
    found = []
    for number, adapter in enumerate((ArmAdapterDouble, OtherArmAdapterDouble)):
        root = tmp_path / str(number)
        root.mkdir()
        with running(config=world_config(1), adapter=adapter) as client:
            started = client.ok("session_start", start_payload(root))
        execution = records.read_manifest(root / "runs/r1")["execution"]
        expected = arm_manifest_sha256(adapter().arm_manifest())
        assert started["arm_manifest_sha256"] == execution["arm_manifest_sha256"] == expected
        found.append(expected)
    # hash용 정규 JSON을 손으로 쓴 것
    by_hand = b'{"max_new_tokens":"40","name":"double","search":{"k":"5"}}'
    assert found[0] == sha256_hex(by_hand) and found[0] != found[1]


def test_random_weights_have_no_revision_in_the_manifest(tmp_path):
    base = f"local:{doubles.MODEL}@{'0' * 40}"
    opener = OpenBackendDouble(weights_origin="random-init")
    with running(config=world_config(1), open_backend=opener) as client:
        client.ok("session_start", start_payload(tmp_path, base=base))
    model = records.read_manifest(tmp_path / "runs/r1")["model"]
    assert (model["revision"], model["weights_origin"]) == (None, "random-init")


@pytest.mark.parametrize(
    "cpu, memory, available, expected",
    [
        (0.1, 0.1, 8 * 10**9, False),
        (0.11, 0.0, 8 * 10**9, True),
        (0.0, 0.11, 8 * 10**9, True),
        (0.0, 0.0, 8 * 10**9 - 1, True),
        (None, None, None, False),
    ],
)
def test_when_the_host_is_contaminated(cpu, memory, available, expected):
    pressure = {"cpu": cpu, "memory": memory, "io": 90.0}
    host = {"psi_some_avg10": pressure, "mem_available_bytes": available}
    assert contaminated(host) is expected


# --- 끝 표지 ----------------------------------------------------------------------------------


def test_the_end_mark_lists_every_file(tmp_path):
    run = play(tmp_path)
    end = done(tmp_path)
    counted = {
        path.relative_to(run).as_posix(): sha256_hex(path.read_bytes())
        for path in run.rglob("*")
        if path.is_file() and path.name != "DONE"
    }
    assert end["outputs"] == counted
    assert sorted(counted) == [
        "events.jsonl", "manifest.json", "metrics.jsonl", "outputs/calls.jsonl",
        "outputs/predictions.jsonl", "outputs/reasks.jsonl", "totals.json",
    ]  # fmt: skip
    assert (end["status"], end["exit_code"], end["reason"]) == ("OK", 0, None)
    last = events(tmp_path)[-1]
    assert (last["event"], last["metrics_sha256"]) == ("end", counted["metrics.jsonl"])

    (run / "result.json").write_text("{}")  # 채점이 나중에 더하는 파일
    compared = records.verify_outputs(run, end)
    assert (compared["missing"], compared["mismatched"]) == ([], [])


LISTED = [
    "events.jsonl", "manifest.json", "metrics.jsonl", "outputs/calls.jsonl",
    "outputs/predictions.jsonl", "outputs/reasks.jsonl", "totals.json",
]  # fmt: skip


def test_the_list_does_not_depend_on_the_kind_the_folder_gives(tmp_path, monkeypatch):
    """`os.scandir`이 준 `outputs` 항목은 폴더인지를 말하지 못한다. 목록은 그것을 묻지 않는다."""
    with asked(tmp_path, "close") as run:
        fault = doubles.fault_on_kind(monkeypatch, run / "outputs", None)
    seen = fault.met
    with pytest.raises(OSError):  # 물었으면 실패했다
        [entry.is_dir() for entry in os.scandir(run)]
    monkeypatch.undo()
    end = done(tmp_path)
    assert (end["status"], list(end["outputs"]), seen) == ("OK", LISTED, 0)
    doubles.ended_ok(tmp_path)


def test_no_run_is_ok_without_a_folder_that_could_not_be_asked_about(tmp_path, monkeypatch):
    """shutdown이 `outputs`를 묻는 k번째만 실패한다. OK면 목록이 온전하다. `DONE`이 없을 수도 있다."""

    def story(number):
        root = tmp_path / str(number)
        with running(config=world_config(1)) as client:
            client.ok("session_start", start_payload(root))
            client.feed(1)
            client.ok("end_feed")
            client.ask("i1")
            with monkeypatch.context() as patch:
                fault = doubles.fault_on_lstat(patch, root / "runs/r1/outputs", number)
                error = client.send("shutdown").error
        assert fault.failed == (number > 0)
        if "DONE" not in doubles.tree(root / "runs/r1"):
            assert error is not None and number > 0
            return fault.met
        end = done(root)
        assert end["status"] == "INVALID" or list(end["outputs"]) == LISTED, number
        assert number > 0 or end["status"] == "OK"
        return fault.met

    doubles.every_time(story)


@pytest.fixture
def nested(tmp_path):
    """폴더가 두 겹인 나무. 셀 수 없는 것과 빈 폴더도 있다."""
    root = tmp_path / "results"
    (root / "sub/deep/empty").mkdir(parents=True)
    (root / "back\\slash").mkdir()
    for name in ("z.txt", "sub/b.txt", "sub/deep/c.txt", "back\\slash/d.txt"):
        (root / name).write_text(name[-5])
    (root / "sub/a-link").symlink_to("deep", target_is_directory=True)
    (root / "sub/no-target").symlink_to("nowhere")
    os.mkfifo(root / "pipe")
    return root


HASHES = {
    "sub/b.txt": sha256_hex(b"b"), "sub/deep/c.txt": sha256_hex(b"c"), "z.txt": sha256_hex(b"z")
}  # fmt: skip
UNCOUNTED = [
    {"path": "pipe", "kind": "special"},
    {"path": "sub/a-link", "kind": "link"},
    {"path": "sub/no-target", "kind": "link"},
    {"path": None, "kind": "bad-name"},
]


def test_what_the_list_of_a_folder_has(nested, monkeypatch):
    for given in (nested, str(nested)):
        outputs, irregular = records.hash_outputs(given)
        assert list(outputs.items()) == list(HASHES.items()) and irregular == UNCOUNTED
    monkeypatch.chdir(nested)
    assert records.hash_outputs(".") == (HASHES, UNCOUNTED)


@pytest.mark.parametrize("broken", [doubles.fault_on_lstat, doubles.fault_on_open])
@pytest.mark.parametrize("name", ["sub", "sub/deep"])
def test_a_folder_that_cannot_be_counted_is_in_the_list(nested, monkeypatch, broken, name):
    """묻지 못했거나 열지 못했다. 그 아래의 것은 목록에 없고, 그 폴더가 셀 수 없는 항목이다."""
    fault, told = broken(monkeypatch, nested / name, None), []
    outputs, irregular = records.hash_outputs(nested, lambda *what: told.append(what))
    assert fault.failed > 0
    under = [e for e in UNCOUNTED if not (name == "sub" and (e["path"] or "").startswith("sub/"))]
    assert irregular == sorted(
        [*under, {"path": name, "kind": "unreadable"}], key=lambda e: (e["path"] is None, e["path"])
    )
    assert outputs == {k: v for k, v in HASHES.items() if not k.startswith(f"{name}/")}
    assert [(path, error.errno) for path, error in told] == [(name, errno.EIO)]


# --- 코드 상태 ----------------------------------------------------------------------------------


def git(root, *arguments):
    environ = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    environ |= {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
    identity = ["-c", "user.name=test", "-c", "user.email=test@example.com"]
    command = ["git", *identity, "-C", str(root), *arguments]
    return subprocess.run(command, check=True, capture_output=True, text=True, env=environ).stdout


@pytest.fixture
def repository(tmp_path):
    root = tmp_path / "code"
    root.mkdir()
    (root / "a.py").write_text("x = 1\n")
    (root / ".gitignore").write_text("*.log\n")
    git(root, "init", "-q")
    git(root, "add", "a.py", ".gitignore")
    git(root, "commit", "-q", "-m", "first")
    return root


def test_the_state_of_a_git_folder(repository, monkeypatch):
    monkeypatch.setenv("GIT_DIR", str(repository.parent / "elsewhere"))
    clean = read_code_state(repository)
    assert clean == {
        "commit": git(repository, "rev-parse", "HEAD").strip(),
        "dirty": False, "diff_sha256": None, "source": "git",
    }  # fmt: skip
    (repository / "run.log").write_text("ignored\n")
    index = (repository / ".git/index").read_bytes()
    assert read_code_state(repository) == clean
    hashes = set()
    for name, text in (("a.py", "x = 2\n"), ("b.py", "y = 1\n"), ("b.py", "y = 2\n")):
        (repository / name).write_text(text)
        found = read_code_state(repository)
        assert (found["commit"], found["dirty"]) == (clean["commit"], True)
        hashes.add(found["diff_sha256"])
    assert len(hashes) == 3
    assert (repository / ".git/index").read_bytes() == index  # 읽기만 한다


def test_a_folder_git_cannot_open_leaves_the_state_unknown(repository):
    """추적하지 않는 폴더다. git은 경고만 하고 0으로 끝난다."""
    folder = repository / "fcl/new"
    folder.mkdir(parents=True)
    (folder / "b.py").write_text("y = 1\n")
    assert read_code_state(repository)["dirty"] is True
    folder.chmod(0)
    try:
        assert not os.access(folder, os.R_OK)
        with pytest.raises(ContractError) as caught:
            read_code_state(repository)
    finally:
        folder.chmod(0o755)
    assert caught.value.code == INTERNAL
    assert caught.value.message == "git status failed; the code state is unknown"


@pytest.mark.parametrize("command", ["rev-parse", "status", "diff", "ls-files"])
def test_a_warning_of_git_leaves_the_state_unknown(repository, monkeypatch, command):
    """그 명령만 할 일을 다 하고, 0으로 끝나면서 표준 오류에 한 byte를 쓴다."""
    run = subprocess.run

    def warned(given, **kwargs):
        found = run(given, **kwargs)
        assert (found.returncode, found.stderr) == (0, b"")
        return replace_error(found) if command in given else found

    def replace_error(found):
        return subprocess.CompletedProcess(found.args, 0, found.stdout, b"?")

    (repository / "b.py").write_text("y = 1\n")
    monkeypatch.setattr(code_state.subprocess, "run", warned)
    with pytest.raises(ContractError) as caught:
        read_code_state(repository)
    assert caught.value.code == INTERNAL
    assert caught.value.message == f"git {command} failed; the code state is unknown"


def test_a_code_folder_that_cannot_be_resolved(tmp_path, monkeypatch):
    package = Path(code_state.fcl.__file__)
    fault = doubles.fault_on_lstat(monkeypatch, package.parent, None)
    with pytest.raises(ContractError) as caught:
        code_root()
    assert caught.value.code == INTERNAL and str(package.parent) not in caught.value.message
    with running(config=world_config(1)) as client:
        assert client.refused("session_start", start_payload(tmp_path)) == INTERNAL
    assert fault.failed >= 2 and doubles.tree(tmp_path) == {}
    monkeypatch.undo()
    assert os.path.samefile(code_root() / "fcl/__init__.py", package)


def test_the_state_of_a_synchronized_folder(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    files = {"a.py": sha256_hex(b"x = 1\n")}
    content = content_sha256(files, {})
    record = {"commit": "b" * 40, "content_sha256": content, "files": files, "links": {}}
    (tmp_path / SYNC_JSON).write_text(json.dumps(record))
    assert read_code_state(tmp_path) == {
        "commit": "b" * 40, "dirty": False, "diff_sha256": None, "content_sha256": content,
        "source": "bootstrap",
    }  # fmt: skip
    (tmp_path / "b.py").write_text("")
    found = read_code_state(tmp_path)
    assert found["dirty"] and len(found["diff_sha256"]) == 64

    (tmp_path / SYNC_JSON).unlink()
    with pytest.raises(ContractError, match=INTERNAL):
        read_code_state(tmp_path)


def test_a_file_that_is_not_tracked_makes_the_code_dirty(repository):
    """추적하는 파일은 그대로다. 보탠 파일 하나만으로 dirty이고, 그 내용이 바뀌면 hash가 바뀐다."""
    assert read_code_state(repository)["dirty"] is False
    hashes = set()
    for text in ("y = 1\n", "y = 2\n"):
        (repository / "extra.py").write_text(text)
        found = read_code_state(repository)
        assert found["dirty"] is True and len(found["diff_sha256"]) == 64
        hashes.add(found["diff_sha256"])
    assert len(hashes) == 2


def test_a_run_of_changed_code_is_invalid(tmp_path, repository):
    (repository / "a.py").write_text("x = 2\n")
    code = read_code_state(repository)
    play(tmp_path, code_state=code)
    assert records.read_manifest(tmp_path / "runs/r1")["code"] == code
    end = done(tmp_path)
    assert end["status"] == "INVALID" and "dirty" in end["reason"]


def test_git_keeps_the_environment_that_writes_no_bytecode(repository, monkeypatch):
    given = []
    run = subprocess.run

    def observed(*args, env, **kwargs):
        given.append(env)
        return run(*args, env=env, **kwargs)

    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")
    monkeypatch.setattr(code_state.subprocess, "run", observed)
    read_code_state(repository)
    assert given and all(environ["PYTHONDONTWRITEBYTECODE"] == "1" for environ in given)


# --- 원시 출력과 답 -------------------------------------------------------------------------------


def test_every_call_has_its_raw_output(tmp_path):
    with running(config=world_config(1), adapter=doubles.ToolAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.ask("i2", "What happened twice?")
        options = ["glowed", "froze", "sank", "rang", "not stated"]
        client.ok("ask", {**question("i3"), "options": options, "mode": "choice-pmi"})
        client.ok("shutdown")
    raw = lines(tmp_path / "runs/r1/outputs/calls.jsonl")
    found = [(line["call_index"], line["item_or_piece_id"], line["call_kind"]) for line in raw]
    assert found == [
        (1, "i1", "tool"), (2, "i1", "generate"),
        (3, "i2", "tool"), (4, "i2", "generate"), (5, "i2", "generate"),
        (6, "i3", "tool"), *((number, "i3", "loglik") for number in range(7, 12)),
    ]  # fmt: skip
    rows = calls(metrics(tmp_path))
    assert found == [(r["call_index"], r["item_or_piece_id"], r["call_kind"]) for r in rows]
    assert (raw[1]["text"], raw[6]["ll_sum"]) == (doubles.REPLY, -1.5)


class RetryingAdapterDouble(doubles.AdapterDouble):
    """형식 실패로 보고 다른 글로 한 번 다시 묻는다."""

    def ask(self, asked, mode):
        if mode == "choice-pmi":
            return super().ask(asked, mode)
        self.backend.generate(asked.question, max_new_tokens=40)
        again = self.backend.generate(
            asked.question + " One line.", max_new_tokens=40, retry_index=1
        ).text
        return Answer("", again, "answer", retry_texts=(again,))


def test_every_raw_output_names_the_text_that_was_given(tmp_path):
    options = ["glowed", "froze", "sank", "rang", "not stated"]
    with running(config=world_config(1), adapter=RetryingAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1", "Who rang?")
        client.ok("ask", {**question("i2", "What sank?"), "options": options,
                          "mode": "choice-pmi"})  # fmt: skip
        client.ok("shutdown")
    raw = lines(tmp_path / "runs/r1/outputs/calls.jsonl")
    given = ["Who rang?", "Who rang? One line.", *["What sank?"] * 5]
    assert [line["prompt_sha256"] for line in raw] == [sha256_hex(t.encode()) for t in given]


class CountingAdapterDouble(doubles.AdapterDouble):
    """몇 번째 질문의 답인지 적는다."""

    asks = 0

    def ask(self, asked, mode):
        self.asks += 1
        return replace(super().ask(asked, mode), raw_text=f"answer {self.asks}")


def test_the_first_answer_is_the_prediction(tmp_path):
    run = play(tmp_path, "i1", "i1", adapter=CountingAdapterDouble)
    (prediction,) = read_predictions(run / "outputs/predictions.jsonl")
    assert (prediction.item_id, prediction.tier) == ("i1", "in")
    assert prediction.raw_text == "answer 1"
    (again,) = lines(run / "outputs/reasks.jsonl")
    assert again["answer"]["raw_text"] == "answer 2"
    digest = events(tmp_path, "asked")[0]["state_digest"]
    assert (again["item_id"], again["tier"], again["ask_index"], again["state_digest"]) == (
        "i1", "in", 2, digest
    )  # fmt: skip
    # 다시 물은 호출도 장부와 예산에 든다
    rows = metrics(tmp_path)
    assert len(calls(rows)) == budget_values(rows)["calls"] == 2


def test_the_same_item_in_the_next_tier_is_another_prediction(tmp_path):
    path = tmp_path / "runs/r1/outputs/predictions.jsonl"
    with running(config=world_config(1, 2), adapter=CountingAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.feed(2, reopen=True)
        assert [found.raw_text for found in read_predictions(path)] == ["answer 1"]
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert [(found.tier, found.raw_text) for found in read_predictions(path)] == [
        ("in", "answer 1"), ("near", "answer 2")
    ]  # fmt: skip
    assert lines(tmp_path / "runs/r1/outputs/reasks.jsonl") == []


# --- 자기 점검 ----------------------------------------------------------------------------------


def test_a_whole_run_passes_its_own_check(tmp_path):
    run = play(tmp_path)
    assert done(tmp_path)["status"] == "OK"
    rows = parse_metrics((run / "metrics.jsonl").read_bytes())
    totals = parse_json((run / "totals.json").read_bytes())
    check_report(rows, totals)
    # 계량기의 누적이 파일과 다르면 그것만 어긋난다
    used = {**budget_values(rows), "calls": 9}
    (reason,) = self_check(run, rows=rows, used=used, tiers=["in"])
    assert reason.startswith("budget: ") and "calls" in reason


def only_reason(root, rows, tiers):
    """장부의 파일과 메모리가 같을 때 자기 점검이 말하는 단 하나의 까닭."""
    (reason,) = self_check(
        root / "runs/r1", rows=rows, used=budget_values(rows, complete=False), tiers=tiers
    )
    return reason


def test_a_fed_tier_without_a_question_is_not_a_finished_ledger(tmp_path):
    """칸 목록, 예산, 합계, 행의 대조가 모두 지나가는 입력이다. 남는 것은 완전성 검사뿐이다."""
    with running(config=world_config(1, 2)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.feed(2, reopen=True)
        client.ok("end_feed")
        client.ok("shutdown")
    assert only_reason(tmp_path, metrics(tmp_path), ["in"]).startswith("metrics: ")


def test_an_input_without_its_state_row_is_not_a_finished_ledger(tmp_path):
    run = play(tmp_path)
    kept = [
        line for line in (run / "metrics.jsonl").read_bytes().splitlines(keepends=True)
        if json.loads(line).get("piece_id") != "p1"
    ]  # fmt: skip
    (run / "metrics.jsonl").write_bytes(b"".join(kept))
    rows = metrics(tmp_path)
    assert len(rows) == 7 - 1  # 준비 둘, 투입 셋, 과제 둘에서 조각의 state 행을 뺐다
    assert only_reason(tmp_path, rows, ["in"]).startswith("metrics: ")


def change_the_item(run):
    data = (run / "metrics.jsonl").read_bytes().splitlines(keepends=True)
    items = [json.loads(line).get("item_or_piece_id") for line in data]
    (place,) = [n for n, item in enumerate(items) if item == "i2"]
    data[place] = data[place].replace(b'"item_or_piece_id":"i2"', b'"item_or_piece_id":"i1"')
    (run / "metrics.jsonl").write_bytes(b"".join(data))


def swap_two_calls(run):
    data = (run / "metrics.jsonl").read_bytes().splitlines(keepends=True)
    one, two = [n for n, line in enumerate(data) if json.loads(line)["row_type"] == "call"]
    data[one], data[two] = data[two], data[one]
    (run / "metrics.jsonl").write_bytes(b"".join(data))


def drop_a_raw_line(run):
    data = (run / "outputs/calls.jsonl").read_bytes().splitlines(keepends=True)
    assert len(data) == 2
    (run / "outputs/calls.jsonl").write_bytes(data[0])


def swap_the_raw_lines(run):
    data = (run / "outputs/calls.jsonl").read_bytes().splitlines(keepends=True)
    (run / "outputs/calls.jsonl").write_bytes(data[1] + data[0])


def change_the_item_of_a_raw_line(run):
    data = (run / "outputs/calls.jsonl").read_bytes()
    assert data.count(b'"item_or_piece_id":"i2"') == 1
    data = data.replace(b'"item_or_piece_id":"i2"', b'"item_or_piece_id":"i1"')
    (run / "outputs/calls.jsonl").write_bytes(data)


def change_the_kind_of_a_raw_line(run):
    data = (run / "outputs/calls.jsonl").read_bytes()
    assert data.count(b'"call_kind":"generate"') == 2
    data = data.replace(b'"call_kind":"generate"', b'"call_kind":"loglik"', 1)
    (run / "outputs/calls.jsonl").write_bytes(data)


def break_a_raw_line(run):
    data = (run / "outputs/calls.jsonl").read_bytes().splitlines(keepends=True)
    (run / "outputs/calls.jsonl").write_bytes(data[0] + b"[]\n")


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
@pytest.mark.parametrize(
    "damage, name",
    [
        (change_the_item, "metrics.jsonl"),
        (swap_two_calls, "metrics.jsonl"),
        (drop_a_raw_line, "outputs/calls.jsonl"),
        (swap_the_raw_lines, "outputs/calls.jsonl"),
        (change_the_item_of_a_raw_line, "outputs/calls.jsonl"),
        (change_the_kind_of_a_raw_line, "outputs/calls.jsonl"),
        (break_a_raw_line, "outputs/calls.jsonl"),
    ],
)
def test_the_rows_and_the_raw_lines_are_compared_one_by_one(tmp_path, damage, name, on_shutdown):
    """파일의 내용을 보는 대조가 앞이고, 줄을 하나씩 보는 자기 점검의 까닭이 뒤에 남는다."""
    with running(config=world_config(1, on_shutdown=on_shutdown)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.ask("i2")
        damage(tmp_path / "runs/r1")
        client.ok("shutdown")
    changed, *more = reasons_of(tmp_path)
    assert changed == f"{name} is not the one this run wrote"
    assert any(reason.startswith(f"{name}: ") for reason in more)


class ReadingAdapterDouble(doubles.AdapterDouble):
    """조각을 넣을 때마다 모델을 한 번 부른다."""

    def feed_piece(self, record):
        self.backend.generate(record.text, max_new_tokens=4)
        return super().feed_piece(record)


def test_a_run_cut_by_the_budget_says_so_first(tmp_path):
    with running(config=world_config(2), adapter=ReadingAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path, budget={"calls": 1}))
        pieces = {"pieces": [piece(1), piece(2)]}
        assert client.refused("experience_add", pieces) == BUDGET_EXCEEDED
        client.ok("shutdown")
    source = tmp_path / "state/r1/source_ledger.jsonl"
    assert [row["piece_id"] for row in lines(source)] == ["p1"]
    assert [row["item_or_piece_id"] for row in calls(metrics(tmp_path))] == ["p1", "p2"]
    end = done(tmp_path)
    assert end["status"] == "INVALID"
    # 군의 호출이 예산에 끊긴 run은 그 호출이 예산 바로 뒤에 있다
    assert end["reason"].startswith(
        "over the budget of calls; "
        "the group call feed_piece in experience_add was cut by the budget; "
        "the feed was not ended; metrics: "
    )


P1 = root_id("p1", "Piece 1.")


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
@pytest.mark.parametrize("asked", [False, True])  # 참이면 과제 뒤에 투입을 다시 연다
@pytest.mark.parametrize(
    "method, op, payload",
    [
        ("feed_piece", "experience_add", {"pieces": [piece(3)]}),
        ("end_feed", "end_feed", {}),
        ("retract_source", "source_retract", {"root_id": P1}),
        ("replace_source", "source_replace", {"root_id": P1, "text": "Another."}),
    ],
)
def test_a_change_cut_by_the_budget_is_not_suspended(
    tmp_path, monkeypatch, method, op, payload, asked, on_shutdown
):
    """군이 state를 바꾸기 앞에 모델을 세 번 부르고, 그 도중에 calls 상한 2를 넘는다."""

    def think(self):
        for _ in range(3):
            self.backend.generate("Look back.", max_new_tokens=4)

    adapter, opener = doubles.ReachingAdapterDouble, OpenBackendDouble()
    # 과제 뒤의 end_feed는 빈 다음 칸이고, 과제 앞의 것은 그 칸의 조각을 다 넣은 뒤다
    counts = (2, 2 if op == "end_feed" else 3) if asked else (2 if op == "end_feed" else 3,)
    config = world_config(*counts, on_shutdown=on_shutdown)
    source = tmp_path / "state/r1/source_ledger.jsonl"
    with running(config=config, adapter=adapter, open_backend=opener) as client:
        client.ok("session_start", start_payload(tmp_path, budget={"calls": 2}))
        client.feed(1, 2)
        if asked:
            client.ok("end_feed")
            client.ask("i1")
        before = source.read_bytes()
        monkeypatch.setattr(adapter, "where", method)
        monkeypatch.setattr(adapter, "reach", think)
        assert client.refused(op, {**payload, "reopen": True}) == BUDGET_EXCEEDED
        assert source.read_bytes() == before and len(lines(source)) == 2
        assert client.refused("save") == BUDGET_EXCEEDED
        client.ok("status")
        client.ok("shutdown")
    assert opener.backends[0].forwards == 3  # 넘긴 연산에서 끊겼다
    assert len(lines(tmp_path / "runs/r1/outputs/calls.jsonl")) == 3
    assert not (tmp_path / "state/r1/snapshots").exists()
    assert events(tmp_path, "save") == events(tmp_path, "state-mutated") == []
    assert reasons_of(tmp_path)[:3] == [
        "over the budget of calls",
        f"the group call {method} in {op} was cut by the budget",
        "the feed was not ended",
    ]
    with running(config=config, adapter=adapter) as client:  # 이을 수 있는 run이 아니다
        payload = start_payload(tmp_path, budget={"calls": 2})
        assert client.refused("session_start", payload) == BAD_REQUEST


def test_a_link_in_the_run_folder_makes_the_run_invalid(tmp_path):
    with running(config=world_config(1)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        (tmp_path / "runs/r1/shortcut").symlink_to(tmp_path)
        client.ok("shutdown")
    end = done(tmp_path)
    assert end["status"] == "INVALID"
    assert end["reason"] == "the run folder has entries that are not plain files"
    assert end["irregular"] == [{"path": "shortcut", "kind": "link"}]


def test_a_shutdown_that_writes_no_end_mark_is_an_error(tmp_path):
    with running(config=world_config(1)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        (tmp_path / "runs/r1/DONE").mkdir()  # 여기에는 표지를 쓸 수 없다
        assert client.refused("shutdown") == INTERNAL
    assert client.exit_code == 1
    assert (tmp_path / "runs/r1/DONE").is_dir()


def test_a_tier_without_a_question_makes_the_run_invalid(tmp_path):
    with running(config=world_config(1, 2)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.feed(2, reopen=True)  # 칸 in에서 묻지 않았다
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    end = done(tmp_path)
    assert end["status"] == "INVALID" and "tiers: " in end["reason"]


def test_a_run_that_stops_before_its_last_tier_is_invalid(tmp_path):
    play(tmp_path, config=world_config(1, 2))
    end = done(tmp_path)
    assert end["status"] == "INVALID" and "tiers: " in end["reason"]


def is_first_state(row):
    return row["row_type"] == "state" and row["segment"] == "prep"


def is_last_call(row):
    return row["row_type"] == "call" and row["item_or_piece_id"] == "i2"


def is_empty_feed(row):
    return row["row_type"] == "segment" and (row["segment"], row["tier"]) == ("feed", "near")


@pytest.mark.parametrize("missing", [is_first_state, is_last_call, is_empty_feed])
def test_a_row_that_is_missing_from_the_file_makes_the_run_invalid(tmp_path, missing):
    path = tmp_path / "runs/r1/metrics.jsonl"
    with running(config=world_config(1, 1)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("end_feed", {"reopen": True})  # 호출도 조각도 없는 투입 구간
        client.ask("i2")
        kept = [
            line for line in path.read_bytes().splitlines(keepends=True)
            if not missing(json.loads(line))
        ]  # fmt: skip
        assert len(kept) == len(path.read_bytes().splitlines()) - 1
        path.write_bytes(b"".join(kept))
        client.ok("shutdown")
    end = done(tmp_path)
    assert end["status"] == "INVALID" and "totals: " in end["reason"]


def test_a_record_that_cannot_be_written_makes_the_run_invalid(tmp_path):
    path = tmp_path / "runs/r1/outputs/reasks.jsonl"
    with running(config=world_config(1)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        path.unlink()
        path.mkdir()  # 여기에는 줄을 덧붙일 수 없다
        assert client.refused("ask", {**question("i1"), "mode": "gen"}) == INTERNAL
        client.ok("shutdown")
    end = done(tmp_path)
    assert end["status"] == "INVALID" and "reasks.jsonl" in end["reason"]


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
def test_an_event_that_cannot_be_written_makes_the_run_invalid(
    tmp_path, monkeypatch, on_shutdown
):
    """같은 이름의 두 번째 저장에서 `save` 이벤트의 줄 하나만 쓰지 못한다. 뒤의 줄은 쓴다."""
    append, saves = records.append_event, []

    def append_event(run_dir, event, at, **fields):
        if event == "save":
            saves.append(event)
            if len(saves) == 2:
                raise OSError("no space left")
        append(run_dir, event, at, **fields)

    monkeypatch.setattr(records, "append_event", append_event)
    with running(config=world_config(2, on_shutdown=on_shutdown)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("save", {"snapshot": "s1"})
        client.feed(2)
        client.ok("end_feed")
        client.ask("i1")
        assert client.refused("save", {"snapshot": "s1"}) == INTERNAL
        client.ask("i2")  # 그 요청만 실패했다
        client.ok("shutdown")
    names = [event["event"] for event in events(tmp_path)]
    assert names.count("save") == 1 and "suspend" not in names and names[-1] == "end"
    end = done(tmp_path)
    assert end["status"] == "INVALID"
    assert end["reason"] == "a line of events.jsonl could not be written"
    # 저장본은 되돌리지 않는다. 저장은 됐고 그 기록만 없다
    snapshot = json.loads((tmp_path / "state/r1/snapshots/s1.json").read_bytes())
    assert (snapshot["version"], snapshot["received_pieces"]) == (2, 2)


# --- 닫을 때 다시 보는 파일 --------------------------------------------------------------------------

RECORDS = [
    "events.jsonl", "metrics.jsonl", "outputs/calls.jsonl", "outputs/predictions.jsonl",
    "outputs/reasks.jsonl",
]  # fmt: skip


@contextmanager
def asked(root, on_shutdown):
    """과제 구간이 열린 세션. 나갈 때 shutdown을 보낸다."""
    with running(config=world_config(1, on_shutdown=on_shutdown)) as client:
        client.ok("session_start", start_payload(root))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        yield root / "runs/r1"
        client.ok("shutdown")


def reasons_of(root):
    """중단하지 않고 INVALID로 끝난 run의 까닭들."""
    assert events(root, "suspend") == [] and events(root)[-1]["event"] == "end"
    end = done(root)
    assert end["status"] == "INVALID"
    return end["reason"].split("; ")


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
@pytest.mark.parametrize("name", RECORDS)
def test_a_record_that_is_gone_at_the_end_makes_the_run_invalid(tmp_path, name, on_shutdown):
    """닫으면서 쓰는 것이 그 파일을 다시 만들어도 없어졌던 것은 남는다."""
    with asked(tmp_path, on_shutdown) as run:
        (run / name).unlink()
    assert reasons_of(tmp_path)[0] == f"{name} is missing or not a plain file"


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
@pytest.mark.parametrize("how", ["missing", "of another run", "a link to the same bytes"])
def test_another_manifest_at_the_end_makes_the_run_invalid(tmp_path, how, on_shutdown):
    with running(config=world_config(1)) as client:
        client.ok("session_start", start_payload(tmp_path, run_id="r2"))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert done(tmp_path, "r2")["status"] == "OK"
    other = tmp_path / "runs/r2/manifest.json"
    with asked(tmp_path, on_shutdown) as run:
        path = run / "manifest.json"
        sealed = path.read_bytes()
        assert other.read_bytes() != sealed
        path.unlink()
        if how == "of another run":
            path.write_bytes(other.read_bytes())
        if how == "a link to the same bytes":
            (tmp_path / "kept.json").write_bytes(sealed)
            path.symlink_to(tmp_path / "kept.json")
    assert reasons_of(tmp_path)[0] == "manifest.json is not the one that was sealed"


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
@pytest.mark.parametrize("name", RECORDS)
def test_a_link_in_the_place_of_a_record_is_a_missing_record(tmp_path, name, on_shutdown):
    """link가 가리키는 파일의 내용은 그대로다. 그래도 run 폴더의 기록이 아니다."""
    with asked(tmp_path, on_shutdown) as run:
        kept = tmp_path / "kept.jsonl"
        (run / name).rename(kept)
        (run / name).symlink_to(kept)
    assert reasons_of(tmp_path)[0] == f"{name} is missing or not a plain file"
    assert {"path": name, "kind": "link"} in done(tmp_path)["irregular"]


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
@pytest.mark.parametrize("name", RECORDS[1:])
def test_a_folder_in_the_place_of_a_record_is_a_missing_record(tmp_path, name, on_shutdown):
    with asked(tmp_path, on_shutdown) as run:
        (run / name).unlink()
        (run / name).mkdir()
    assert reasons_of(tmp_path)[0] == f"{name} is missing or not a plain file"


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
def test_a_run_whose_last_event_cannot_be_written_has_no_end_mark(tmp_path, on_shutdown):
    """이벤트의 자리가 폴더다. 끝났다는 줄을 쓸 수 없으므로 표지도 없다."""
    with running(config=world_config(1, on_shutdown=on_shutdown)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        path = tmp_path / "runs/r1/events.jsonl"
        path.unlink()
        path.mkdir()
        assert client.refused("shutdown") == INTERNAL
    assert client.exit_code == 1 and not (tmp_path / "runs/r1/DONE").exists()


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
def test_a_run_that_was_not_touched_ends_as_before(tmp_path, on_shutdown):
    with asked(tmp_path, on_shutdown):
        pass
    if on_shutdown == "suspend":
        assert events(tmp_path)[-1]["event"] == "suspend"
        assert not (tmp_path / "runs/r1/DONE").exists()
    else:
        assert (done(tmp_path)["status"], done(tmp_path)["reason"]) == ("OK", None)


# --- 중단 앞의 점검이 찾은 것 --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name, reason",
    [
        ("metrics.jsonl", "metrics.jsonl: cannot be read"),
        ("outputs/calls.jsonl", "outputs/calls.jsonl: OSError"),
    ],
)
def test_what_the_check_before_a_suspension_found_is_not_lost(
    tmp_path, monkeypatch, name, reason
):
    """과제가 다 끝난 run이다. 중단 앞의 자기 점검이 그 파일을 읽는 한 번만 실패한다.

    그 파일은 shutdown에서 세 번 읽힌다: 쓴 줄 그대로인지 보는 대조, 중단 앞의 점검, 닫는 점검.
    """
    path, reads = tmp_path / "runs/r1" / name, []
    read_bytes, sha256_file = Path.read_bytes, recorder.sha256_file

    def compared(target):
        digest = sha256_file(target)
        if target == path:
            reads.append("the comparison")
        return digest

    def read(target):
        if target == path and len(reads) == 1:
            reads.append("a check that failed")
            raise OSError(errno.EIO, "the disk broke")
        data = read_bytes(target)
        if target == path:
            reads.append("a check")
        return data

    with asked(tmp_path, "suspend"):
        monkeypatch.setattr(recorder, "sha256_file", compared)
        monkeypatch.setattr(Path, "read_bytes", read)
    monkeypatch.undo()
    assert reads == ["the comparison", "a check that failed", "a check"]
    found = reasons_of(tmp_path)  # 중단하지 않았고 INVALID다
    assert reason in found and len(set(found)) == len(found)


def test_an_entry_seen_only_before_the_suspension_is_not_lost(tmp_path, monkeypatch):
    """run 폴더의 link가 중단 앞에 본 바로 뒤에 없어진다. 닫는 점검은 그것을 보지 못한다."""
    hash_outputs, seen = records.hash_outputs, []

    def look(folder, *args):
        found = hash_outputs(folder, *args)
        seen.append(found[1])
        (tmp_path / "runs/r1/shortcut").unlink(missing_ok=True)
        return found

    with asked(tmp_path, "suspend") as run:
        (run / "shortcut").symlink_to(tmp_path / "elsewhere")
        monkeypatch.setattr(records, "hash_outputs", look)
    assert seen[0] == [{"path": "shortcut", "kind": "link"}] and seen[1:] == [[], []]
    assert reasons_of(tmp_path) == ["the run folder has entries that are not plain files"]
    assert done(tmp_path)["irregular"] == []


def test_what_both_checks_find_is_one_reason(tmp_path, monkeypatch):
    """두 점검이 모두 읽지 못한다. 까닭은 중단하지 않는 설정의 것과 같고 겹치지 않는다."""
    read_bytes, found = Path.read_bytes, []
    for on_shutdown in ("close", "suspend"):
        with monkeypatch.context() as patch:
            with asked(tmp_path / on_shutdown, on_shutdown) as run:

                def read(target, path=run / "metrics.jsonl"):
                    if target == path:
                        raise OSError(errno.EIO, "the disk broke")
                    return read_bytes(target)

                patch.setattr(Path, "read_bytes", read)
        found.append(reasons_of(tmp_path / on_shutdown))
    assert found[0] == found[1] and len(set(found[0])) == len(found[0])
    assert found[0][0] == "metrics.jsonl: cannot be read"


# --- 덧붙이는 기록 파일의 내용 ------------------------------------------------------------------------

TEXTS = ("Who rang?", "Who sank?", "Who froze?")


def ask_three(client, texts=TEXTS):
    """i1을 두 번(둘째는 재질문이다), i2를 한 번 묻는다."""
    for item_id, text in zip(("i1", "i1", "i2"), texts, strict=True):
        client.ask(item_id, text)


@contextmanager
def recorded(root, on_shutdown, *, resumed=False, texts=TEXTS):
    """세 번 물은 세션. 나갈 때 shutdown을 보낸다. `resumed`면 중단했다가 이어받은 세션이다."""
    if resumed:
        with running(config=world_config(1, on_shutdown="suspend")) as client:
            client.ok("session_start", start_payload(root))
            client.feed(1)
            client.ok("end_feed")
            ask_three(client, texts)
            client.ok("shutdown")
        assert events(root)[-1]["event"] == "suspend"
    with running(config=world_config(1, on_shutdown=on_shutdown)) as client:
        client.ok("session_start", start_payload(root))
        if resumed:
            client.ok("restore")
        else:
            client.feed(1)
        client.ok("end_feed")
        if not resumed:
            ask_three(client, texts)
        client.run = root / "runs/r1"
        yield client
        client.ok("shutdown")


@pytest.fixture(scope="module")
def other_calls(tmp_path_factory):
    """같은 차례와 종류와 문항의 호출을 다른 글로 한 run의 calls.jsonl."""
    root = tmp_path_factory.mktemp("other")
    with recorded(root, "close", texts=("Who hid?", "Who ran?", "Who fell?")):
        pass
    assert done(root)["status"] == "OK"
    return (root / "runs/r1/outputs/calls.jsonl").read_bytes()


def change_once(path, old, new):
    data = path.read_bytes()
    assert data.count(old) >= 1 and old != new
    path.write_bytes(data.replace(old, new, 1))


def lose_the_events(client, other):
    """지운 파일을 다음 이벤트가 다시 만든다."""
    (client.run / "events.jsonl").unlink()
    client.ask("i3")
    assert "asked" in [line["event"] for line in lines(client.run / "events.jsonl")]


def change_the_first_time(client, other):
    first = lines(client.run / "events.jsonl")[0]
    assert (first["event"], first["at"]) == ("start", doubles.UTC)
    change_once(client.run / "events.jsonl", b"T01:00:00Z", b"T02:00:00Z")


def change_a_reask(client, other):
    change_once(client.run / "outputs/reasks.jsonl", b'"glowed"', b'"froze"')


def take_the_calls_of_another_run(client, other):
    path = client.run / "outputs/calls.jsonl"
    mine, theirs = lines(path), [json.loads(line) for line in other.splitlines()]
    places = [
        [(line["call_index"], line["call_kind"], line["item_or_piece_id"]) for line in found]
        for found in (mine, theirs)
    ]
    assert places[0] == places[1] and mine != theirs
    path.write_bytes(other)


def drop_the_last_newline(client, other):
    path = client.run / "outputs/calls.jsonl"
    data = path.read_bytes()
    assert data.endswith(b"}\n")
    path.write_bytes(data[:-1])


def turn_the_first_index_into_true(client, other):
    change_once(client.run / "outputs/calls.jsonl", b'"call_index":1,', b'"call_index":true,')


def reorder_the_keys_of_a_row(client, other):
    path = client.run / "metrics.jsonl"
    first, *rest = path.read_bytes().splitlines(keepends=True)
    row = json.loads(first)
    turned = json.dumps(dict(reversed(row.items())), separators=(",", ":")).encode() + b"\n"
    assert turned != first and json.loads(turned) == row
    path.write_bytes(turned + b"".join(rest))


@pytest.mark.parametrize("resumed", [False, True], ids=["one process", "resumed"])
@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
@pytest.mark.parametrize(
    "damage, name",
    [
        (lose_the_events, "events.jsonl"),
        (change_the_first_time, "events.jsonl"),
        (change_a_reask, "outputs/reasks.jsonl"),
        (take_the_calls_of_another_run, "outputs/calls.jsonl"),
        (drop_the_last_newline, "outputs/calls.jsonl"),
        (turn_the_first_index_into_true, "outputs/calls.jsonl"),
        (reorder_the_keys_of_a_row, "metrics.jsonl"),
    ],
)
def test_a_record_with_other_contents_makes_the_run_invalid(
    tmp_path, other_calls, damage, name, on_shutdown, resumed
):
    """다시 읽는 자기 점검이 지나치는 것들이다. 이은 run은 앞 프로세스가 쓴 것까지 본다."""
    with recorded(tmp_path, on_shutdown, resumed=resumed) as client:
        suspensions = len(events(tmp_path, "suspend"))
        assert suspensions == resumed
        damage(client, other_calls)
    left = 0 if damage is lose_the_events else suspensions
    assert len(events(tmp_path, "suspend")) == left  # 이 세션은 중단하지 않았다
    assert events(tmp_path)[-1]["event"] == "end"
    end = done(tmp_path)
    assert (end["status"], end["reason"]) == (
        "INVALID", f"{name} is not the one this run wrote"
    )  # fmt: skip


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
def test_a_record_changed_after_the_restore_is_seen_with_the_new_lines(tmp_path, on_shutdown):
    """이은 세션이 스스로 쓴 줄이 바뀐다. 앞 프로세스의 것은 그대로다."""
    with recorded(tmp_path, on_shutdown, resumed=True) as client:
        client.ask("i1", "Who called?")
        path = client.run / "outputs/reasks.jsonl"
        kept, mine = path.read_bytes().splitlines(keepends=True)
        assert json.loads(mine)["ask_index"] == 3
        path.write_bytes(kept + mine.replace(b'"glowed"', b'"froze"'))
        assert path.read_bytes() != kept + mine
    assert done(tmp_path)["reason"] == "outputs/reasks.jsonl is not the one this run wrote"


def test_a_run_of_two_tiers_with_reasks_goes_through_three_processes(tmp_path):
    """손대지 않은 run은 칸 둘, 재질문, 두 번의 중단을 거쳐도 OK다."""
    for number, on_shutdown in enumerate(["suspend", "suspend", "close"]):
        with running(config=world_config(1, 2, on_shutdown=on_shutdown)) as client:
            client.ok("session_start", start_payload(tmp_path))
            if number == 0:
                client.feed(1)
            else:
                client.ok("restore")
            client.ok("end_feed")
            if number == 2:
                client.feed(2, reopen=True)
                client.ok("end_feed")
            ask_three(client)
            client.ok("shutdown")
    assert (done(tmp_path)["status"], done(tmp_path)["reason"]) == ("OK", None)
    assert [event["event"] for event in events(tmp_path)].count("suspend") == 2
    # 칸 in에서 i1을 네 번, i2를 두 번, 칸 near에서 i1을 두 번 물었다
    asked_again = [
        (line["item_id"], line["tier"], line["ask_index"])
        for line in lines(tmp_path / "runs/r1/outputs/reasks.jsonl")
    ]
    assert asked_again == [
        ("i1", "in", 2), ("i1", "in", 3), ("i1", "in", 4), ("i2", "in", 2), ("i1", "near", 2)
    ]  # fmt: skip


# --- 자리 -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["run_dir", "state_dir"])
def test_nothing_is_written_outside_the_results_folder(tmp_path, monkeypatch, name):
    results, outside = tmp_path / "results", tmp_path / "outside"
    monkeypatch.setenv(RESULTS_DIR_ENV, str(results))
    with running(config=world_config(1)) as client:
        payload = start_payload(results)
        # 결과 폴더 자체도 run 하나의 폴더가 아니다
        for wrong in ({name: str(outside / "r1")}, {"run_dir": str(results)}):
            error = client.send("session_start", {**payload, **wrong}).error
            assert error.code == BAD_REQUEST and RESULTS_DIR_ENV in error.message
        assert list(tmp_path.iterdir()) == []
        client.ok("session_start", payload)
    assert [path.name for path in tmp_path.iterdir()] == ["results"]


@pytest.fixture
def linked(tmp_path, monkeypatch):
    """결과 폴더. 그 안의 `out`은 밖의 폴더를, `in`은 안의 폴더 `real`을 가리키는 link다."""
    results = tmp_path / "results"
    for folder in (results / "real", tmp_path / "outside"):
        folder.mkdir(parents=True)
    (results / "out").symlink_to(tmp_path / "outside", target_is_directory=True)
    (results / "in").symlink_to("real", target_is_directory=True)
    monkeypatch.setenv(RESULTS_DIR_ENV, str(results))
    return results


@pytest.mark.parametrize("number", [0, 1, None], ids=["no failure", "once", "always"])
@pytest.mark.parametrize("name", ["run_dir", "state_dir"])
def test_a_link_out_of_the_results_folder_is_never_taken(linked, monkeypatch, name, number):
    """그 link를 묻는 일이 실패해도 결과 폴더 안의 폴더로 읽지 않는다."""
    root = linked.parent
    before = doubles.tree(root)
    fault = doubles.fault_on_lstat(monkeypatch, linked / "out", number)
    payload = {**start_payload(linked), name: str(linked / "out/r1")}
    with running(config=world_config(1)) as client:
        error = client.send("session_start", payload).error
        assert (error and error.code) == BAD_REQUEST
        assert client.ok("status")["state"] == "before_session"
    assert fault.met > 0 and fault.failed == (0 if number == 0 else 1)
    assert doubles.tree(root) == before and before["outside"] is None


def test_a_link_inside_the_results_folder_is_resolved_or_refused(tmp_path, monkeypatch, linked):
    """두 폴더가 모두 `in`을 지난다. 그것을 묻는 k번째만 실패한다."""
    before = doubles.tree(tmp_path)
    payload = {
        **start_payload(linked),
        "run_dir": str(linked / "in/runs/r1"), "state_dir": str(linked / "in/state/r1"),
    }  # fmt: skip

    def story(number):
        with running(config=world_config(1)) as client:
            with monkeypatch.context() as patch:
                fault = doubles.fault_on_lstat(patch, linked / "in", number)
                error = client.send("session_start", payload).error
            assert fault.failed == (number > 0)
            if number:
                assert (error and error.code) == BAD_REQUEST, number
                assert doubles.tree(tmp_path) == before
                return fault.met
            client.feed(1)
            client.ok("end_feed")
            client.ask("i1")
            client.ok("shutdown")
        doubles.ended_ok(linked / "real")
        assert (linked / "real/state/r1/source_ledger.jsonl").is_file()
        assert list((tmp_path / "outside").iterdir()) == []
        for name in ("runs", "state"):  # 다음 이야기가 같은 자리에서 시작한다
            shutil.rmtree(linked / "real" / name)
        (linked / "real/ledger.tsv").unlink()
        assert doubles.tree(tmp_path) == before
        return fault.met

    doubles.every_time(story)


def test_a_session_adds_no_file_to_the_code_folder(tmp_path):
    def tree():
        found = []
        for folder, folders, files in os.walk(code_root()):
            folders[:] = [name for name in folders if name not in (".git", ".venv")]
            found += [os.path.join(folder, name) for name in files]
        return sorted(found)

    before = tree()
    with child([*DOUBLE_RUNTIME, "--config", write_config(tmp_path, 1)], tmp_path) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert client.exit_code == 0 and tree() == before


# --- ledger.tsv의 줄 ------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    return World(tmp_path_factory.mktemp("world"))


def config_of(world):
    """손으로 만든 세계 ex-f1의 doc/in. 조각은 하나이고 물을 문항은 F1-q2 하나다."""
    given = dict(world_config(1).world)
    return world_config(1, world={**given, "world_sha256": world.hash})


def test_the_line_of_a_run_in_the_ledger(tmp_path, world):
    run = play(tmp_path, "F1-q2", config=config_of(world))
    append_run_line(tmp_path / "before.tsv", run, phase="P0-1")
    (run / "result.json").write_text(json.dumps(score(world, tiers=("in",))))
    append_run_line(tmp_path / "after.tsv", run, phase="P0-1", result_file=run / "result.json")

    (before,) = verify_ledger((tmp_path / "before.tsv").read_bytes())
    (after,) = verify_ledger((tmp_path / "after.tsv").read_bytes())
    assert (before["run_id"], before["status"], before["task_score"]) == ("r1", "OK", UNSCORED)
    assert before["base"] == f"local:{doubles.MODEL}@{doubles.REVISION}"
    for name in ("manifest", "metrics"):
        (path,) = run.glob(f"{name}.json*")
        assert before[f"{name}_sha256"] == sha256_hex(path.read_bytes())
    assert "combine=1/1/1" in after["task_score"]
    assert after["result_sha256"] == sha256_hex((run / "result.json").read_bytes())


def test_an_invalid_run_keeps_its_line(tmp_path):
    run = play(tmp_path, config=world_config(1, 2))
    row = append_run_line(tmp_path / "ledger.tsv", run, phase="P0-1")
    assert (row["status"], row["tiers"]) == ("INVALID", "in")


def ended(root, run_id="r1", **changes):
    """끝까지 돈 칸 하나의 run. 폴더를 돌려준다."""
    with running(config=world_config(1)) as client:
        client.ok("session_start", start_payload(root, run_id=run_id, **changes))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert done(root, run_id)["status"] == "OK"
    return root / "runs" / run_id


def has_no_line(ledger, run):
    """줄을 만들지 못한다: LEDGER_MISMATCH이고 `ledger`는 bytes까지 그대로다. 오류의 글을 준다."""
    before = ledger.read_bytes() if ledger.exists() else None
    with pytest.raises(ContractError) as refused:
        append_run_line(ledger, run, phase="P0-1")
    assert refused.value.code == LEDGER_MISMATCH
    assert (ledger.read_bytes() if ledger.exists() else None) == before
    return refused.value.message


@pytest.mark.parametrize("failed", [False, True])
def test_a_run_folder_that_cannot_be_asked_about_has_no_line(tmp_path, monkeypatch, failed):
    """run 폴더를 묻는 k번째만 실패한다. `failed`는 `DONE`을 남기지 못한 run이다."""
    run = ended(tmp_path)
    if failed:
        (run / "DONE").unlink()

    def story(number):
        ledger = tmp_path / f"{number}.tsv"
        with monkeypatch.context() as patch:
            fault = doubles.fault_on_lstat(patch, run, number)
            if number:
                with pytest.raises(ContractError) as refused:
                    append_run_line(ledger, run, phase="P0-1", failed=failed)
                assert (refused.value.code, fault.failed) == (LEDGER_MISMATCH, 1)
                assert str(tmp_path) not in refused.value.message
            else:
                row = append_run_line(ledger, run, phase="P0-1", failed=failed)
                assert row["status"] == ("FAILED" if failed else "OK")
        assert ledger.exists() == (number == 0)
        return fault.met

    doubles.every_time(story)


def test_the_run_folder_goes_by_its_own_name(tmp_path, monkeypatch):
    """작업 폴더로 부르면 그 폴더의 이름이고, 다른 이름의 link로 부르면 그 run의 폴더가 아니다."""
    ledger, run = tmp_path / "ledger.tsv", ended(tmp_path)
    (run.parent / "r2").symlink_to(run, target_is_directory=True)
    has_no_line(ledger, run.parent / "r2")
    assert not ledger.exists()
    monkeypatch.chdir(run)
    row = append_run_line(ledger, ".", phase="P0-1")
    assert (row["run_id"], row["status"]) == ("r1", "OK")


def sealed_sha256(run):
    """첫 이벤트에 적힌 봉인한 manifest의 sha256."""
    first = lines(run / "events.jsonl")[0]
    assert first["event"] == "start"
    return first["manifest_sha256"]


def take_the_manifest(run, other):
    (run / "manifest.json").unlink()
    shutil.copy(other / "manifest.json", run)


@pytest.mark.parametrize("on_shutdown", ["close", "suspend"])
def test_a_run_with_the_manifest_of_another_run_has_no_line(tmp_path, on_shutdown):
    """r1의 manifest가 닫기 전에 r2의 것으로 바뀌었다. r2의 줄은 r2만 만든다."""
    ledger = tmp_path / "ledger.tsv"
    other = ended(tmp_path, "r2")
    with asked(tmp_path, on_shutdown) as run:
        take_the_manifest(run, other)
    assert reasons_of(tmp_path)[0] == "manifest.json is not the one that was sealed"
    # 바뀐 뒤에 센 목록이라 `DONE`과는 맞는다
    assert records.verify_outputs(run, done(tmp_path))["mismatched"] == []
    has_no_line(ledger, run)
    assert not ledger.exists()
    append_run_line(ledger, other, phase="P0-1")
    has_no_line(ledger, run)
    assert [row["run_id"] for row in verify_ledger(ledger.read_bytes())] == ["r2"]


def test_a_run_with_the_manifest_of_its_namesake_has_no_line(tmp_path):
    """이름이 같은 다른 실행의 manifest다. 이름은 모두 r1이고 봉인한 sha256만 다르다."""
    other = ended(tmp_path / "other", seeds={"harness_seed": 6})
    with asked(tmp_path, "close") as run:
        take_the_manifest(run, other)
    manifest = json.loads((run / "manifest.json").read_bytes())
    assert run.name == done(tmp_path)["run_id"] == manifest["run_id"] == "r1"
    assert "sealed" in has_no_line(tmp_path / "ledger.tsv", run)
    row = append_run_line(tmp_path / "ledger.tsv", other, phase="P0-1")
    assert (row["run_id"], row["status"]) == ("r1", "OK")


@pytest.mark.parametrize("other", ["folder", "DONE", "manifest"])
def test_a_line_needs_one_name_in_the_folder_the_end_mark_and_the_manifest(tmp_path, other):
    """셋 가운데 하나만 다른 이름이다. manifest는 봉인한 것이고 `DONE`의 목록도 맞는다."""
    run = ended(tmp_path, "r2" if other == "manifest" else "r1")
    if other != "DONE":
        run = shutil.copytree(run, run.with_name("r1" if other == "manifest" else "r2"))
    if other != "folder":
        end = json.loads((run / "DONE").read_bytes())
        end["run_id"] = "r1" if other == "manifest" else "r2"
        (run / "DONE").write_bytes(json_bytes(end) + b"\n")
    names = {
        "folder": run.name,
        "DONE": records.read_done(run)["run_id"],
        "manifest": json.loads((run / "manifest.json").read_bytes())["run_id"],
    }
    assert names == {**dict.fromkeys(names, "r1"), other: "r2"}
    assert sealed_sha256(run) == records.sha256_file(run / "manifest.json")
    assert "name other runs" in has_no_line(tmp_path / "ledger.tsv", run)
    assert not (tmp_path / "ledger.tsv").exists()


def _lose_the_start(client):
    """지운 파일을 다음 질문의 이벤트가 다시 만든다."""
    (client.run / "events.jsonl").unlink()
    client.ask("i2")


def _drop_the_start(client):
    path = client.run / "events.jsonl"
    path.write_bytes(b"".join(path.read_bytes().splitlines(keepends=True)[1:]))


def _rename_the_start(client):
    change_once(client.run / "events.jsonl", b'"event":"start"', b'"event":"resume"')


def _forget_the_seal(client):
    data = f'"manifest_sha256":"{sealed_sha256(client.run)}",'.encode()
    change_once(client.run / "events.jsonl", data, b"")


def _break_the_start(client):
    change_once(client.run / "events.jsonl", b"{", b"")


@pytest.mark.parametrize(
    "damage",
    [_lose_the_start, _drop_the_start, _rename_the_start, _forget_the_seal, _break_the_start],
)
def test_a_run_whose_seal_cannot_be_read_has_no_line(tmp_path, damage):
    """manifest는 봉인한 그대로이고, 봉인한 값을 적은 첫 이벤트만 읽을 수 없다."""
    with recorded(tmp_path, "close") as client:
        manifest = (client.run / "manifest.json").read_bytes()
        damage(client)
    assert (client.run / "manifest.json").read_bytes() == manifest
    end = done(tmp_path)
    assert (end["status"], end["reason"]) == (
        "INVALID", "events.jsonl is not the one this run wrote"
    )  # fmt: skip
    assert "sealed" in has_no_line(tmp_path / "ledger.tsv", client.run)
    assert not (tmp_path / "ledger.tsv").exists()


def test_a_run_without_its_manifest_or_its_end_mark_has_no_line(tmp_path):
    with asked(tmp_path, "close") as run:
        (run / "manifest.json").unlink()
    with pytest.raises(FileNotFoundError):
        append_run_line(tmp_path / "ledger.tsv", run, phase="P0-1")
    with asked(tmp_path / "two", "suspend") as run:
        pass
    with pytest.raises(FileNotFoundError):
        append_run_line(tmp_path / "ledger.tsv", run, phase="P0-1")
    assert not (tmp_path / "ledger.tsv").exists()


@pytest.mark.parametrize("damage, status", [(None, "OK"), (change_a_reask, "INVALID")])
@pytest.mark.parametrize("resumed", [False, True], ids=["one process", "resumed"])
def test_a_run_with_its_sealed_manifest_keeps_its_line(tmp_path, resumed, damage, status):
    """손대지 않은 run과, 다른 기록만 바뀐 run. 이은 run의 첫 이벤트도 처음의 `start`다."""
    with recorded(tmp_path, "close", resumed=resumed) as client:
        if damage:
            damage(client, None)
    row = append_run_line(tmp_path / "ledger.tsv", client.run, phase="P0-1")
    assert (row["run_id"], row["status"]) == ("r1", status)
    assert row["manifest_sha256"] == sealed_sha256(client.run)
    assert row["manifest_sha256"] == sha256_hex((client.run / "manifest.json").read_bytes())
    assert len(verify_ledger((tmp_path / "ledger.tsv").read_bytes())) == 1


def test_a_run_that_does_not_fit_has_no_line(tmp_path, world):
    ledger = tmp_path / "ledger.tsv"
    run = play(tmp_path, "F1-q2", config=config_of(world))
    other = tmp_path / "other.json"
    other.write_text(json.dumps(score(world, tiers=("in",), run_id="r2")))
    with pytest.raises(ContractError, match=LEDGER_MISMATCH):
        append_run_line(ledger, run, phase="P0-1", result_file=other)
    with open(run / "outputs/predictions.jsonl", "ab") as stream:
        stream.write(b"\n")
    with pytest.raises(ContractError, match=LEDGER_MISMATCH):
        append_run_line(ledger, run, phase="P0-1")

    with running() as client:
        payload = start_payload(tmp_path, run_id="r2", seeds={"world_seed": None})
        client.ok("session_start", payload)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    with pytest.raises(ContractError, match=BAD_REQUEST):  # 세계 없는 세션
        append_run_line(ledger, tmp_path / "runs/r2", phase="P0-1")
    assert not ledger.exists()


# --- 도는 run의 잠금과 FAILED 줄 ------------------------------------------------------------------


@contextmanager
def holding(folder):
    """다른 쪽이 그 run 폴더의 잠금을 쥔 동안. 이미 쥔 쪽이 있으면 BlockingIOError다."""
    descriptor = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(descriptor)


def is_locked(folder) -> bool:
    try:
        with holding(folder):
            return False
    except BlockingIOError:
        return True


def fail(ledger, run):
    return append_run_line(ledger, run, phase="P0-1", failed=True)


def not_failed(ledger, run, code, says) -> None:
    """FAILED 줄을 붙이지 않는다. 장부는 bytes까지 그대로이고 없던 파일은 생기지 않는다."""
    before = ledger.read_bytes() if ledger.exists() else None
    with pytest.raises(ContractError, match=says) as refused:
        fail(ledger, run)
    assert refused.value.code == code
    assert (ledger.read_bytes() if ledger.exists() else None) == before


GOING_ON = "still running"


def dead(root, run_id="r1", *, asked=True):
    """투입을 끝내고(질문 하나에 답한 뒤) shutdown 없이 입력이 끊긴 run. 폴더를 돌려준다."""
    with running(config=world_config(1)) as client:
        client.ok("session_start", start_payload(root, run_id=run_id))
        client.feed(1)
        client.ok("end_feed")
        if asked:
            client.ask("i1")
    assert client.exit_code == 1
    return root / "runs" / run_id


def test_a_run_that_is_going_on_has_no_failed_line(tmp_path):
    ledger, run = tmp_path / "ledger.tsv", tmp_path / "runs/r1"
    with running(config=world_config(1)) as client:
        client.ok("session_start", start_payload(tmp_path))
        not_failed(ledger, run, BAD_REQUEST, GOING_ON)
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        not_failed(ledger, run, BAD_REQUEST, GOING_ON)
        assert sorted(os.listdir(run)) == [
            "events.jsonl", "manifest.json", "metrics.jsonl", "outputs"
        ]  # fmt: skip
        client.ok("shutdown")
    assert append_run_line(ledger, run, phase="P0-1")["status"] == "OK"
    # 잠금은 파일을 만들지 않는다: 폴더와 `DONE`의 목록이 잠금 없는 때와 같다
    assert sorted(os.listdir(run)) == [
        "DONE", "events.jsonl", "manifest.json", "metrics.jsonl", "outputs", "totals.json"
    ]  # fmt: skip
    assert sorted(done(tmp_path)["outputs"]) == LISTED


def test_a_run_whose_input_was_cut_gets_a_failed_line(tmp_path):
    """그 세션을 돌린 프로세스는 아직 살아 있다. 잠금은 세션이 끝날 때 풀린다."""
    run = dead(tmp_path)
    assert not is_locked(run)
    assert fail(tmp_path / "ledger.tsv", run)["status"] == "FAILED"


def test_a_run_whose_process_was_killed_gets_a_failed_line(tmp_path):
    ledger, run = tmp_path / "ledger.tsv", tmp_path / "runs/r1"
    argv = [*DOUBLE_RUNTIME, "--config", write_config(tmp_path, 1)]
    with child(argv, tmp_path) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        not_failed(ledger, run, BAD_REQUEST, GOING_ON)
        doubles.kill(client)
        assert fail(ledger, run)["status"] == "FAILED"


def test_the_lock_is_held_from_before_the_manifest_to_the_end(tmp_path, monkeypatch):
    seen, run, ledger = [], tmp_path / "runs/r1", tmp_path / "ledger.tsv"
    write_manifest, release = records.write_manifest, Session.release

    def written(folder, manifest):
        seen.append(("manifest", is_locked(run), sorted(os.listdir(run))))
        return write_manifest(folder, manifest)

    def released(session):
        """`DONE`을 쓴 뒤이고 잠금을 놓기 앞이다. 채점한 쪽의 줄은 이때도 붙는다."""
        seen.append(("DONE", is_locked(run), (run / "DONE").exists()))
        assert append_run_line(ledger, run, phase="P0-1")["status"] == "OK"
        release(session)
        seen.append(("released", is_locked(run)))

    monkeypatch.setattr(records, "write_manifest", written)
    monkeypatch.setattr(Session, "release", released)
    play(tmp_path)
    assert seen == [("manifest", True, []), ("DONE", True, True), ("released", False)]


@pytest.mark.parametrize("there", [False, True], ids=["new folder", "empty folder"])
def test_a_start_that_fails_after_the_seal_lets_the_run_folder_go(tmp_path, monkeypatch, there):
    """만든 것을 지운 다음에 잠금을 놓는다. 같은 두 폴더로 다시 시작할 수 있다."""
    run, left = tmp_path / "runs/r1", []
    if there:
        run.mkdir(parents=True)
    withdraw = recorder.RunRecorder.withdraw

    def withdrawn(self):
        withdraw(self)
        left.append((run.exists(), run.exists() and is_locked(run)))

    with running(config=world_config(1)) as client:
        with monkeypatch.context() as patch:
            doubles.unwritable(patch, "start")
            patch.setattr(recorder.RunRecorder, "withdraw", withdrawn)
            assert client.refused("session_start", start_payload(tmp_path)) == INTERNAL
        assert left == [(there, there)]
        assert run.exists() == there and not (there and (is_locked(run) or os.listdir(run)))
        client.ok("session_start", start_payload(tmp_path))
        assert is_locked(run)
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert done(tmp_path)["status"] == "OK"


@pytest.mark.parametrize("started", [True, False], ids=["ended", "failed start"])
def test_the_run_folder_is_let_go_before_the_state_folder(tmp_path, monkeypatch, started):
    """상태 폴더의 잠금이 풀린 것을 보고 온 쪽이 run 폴더의 잠금에 걸리지 않는다."""
    run, seen = tmp_path / "runs/r1", []
    run.mkdir(parents=True)

    def watched(let_go):
        def called(store):
            seen.append(is_locked(run))
            let_go(store)

        return called

    for name in ("release", "abandon"):
        monkeypatch.setattr(StateStore, name, watched(getattr(StateStore, name)))
    with running(config=world_config(1)) as client:
        if started:
            client.ok("session_start", start_payload(tmp_path))
            assert is_locked(run) and seen == []
        else:
            doubles.unwritable(monkeypatch, "start")
            assert client.refused("session_start", start_payload(tmp_path)) == INTERNAL
    assert seen and not any(seen)


def test_a_new_start_on_a_folder_that_is_held_writes_nothing(tmp_path):
    """다른 시작이 폴더를 만들고 아직 봉인하지 않았다. 그 폴더는 비어 있어도 지우지 않는다."""
    run = tmp_path / "runs/r1"
    run.mkdir(parents=True)
    with running(config=world_config(1)) as client:
        with holding(run):
            assert client.refused("session_start", start_payload(tmp_path)) == STATE_LOCKED
            assert run.is_dir() and os.listdir(run) == []
        client.ok("session_start", start_payload(tmp_path))


@pytest.mark.parametrize(("failure", "existed", "left", "code"), [
    pytest.param("lock", False, True, INTERNAL, id="new-before-lock"),
    pytest.param("lock", True, True, INTERNAL, id="existing-before-lock"),
    pytest.param("manifest", False, False, INTERNAL, id="new-after-lock"),
    pytest.param("manifest", True, True, INTERNAL, id="existing-after-lock"),
    pytest.param("held", True, True, STATE_LOCKED, id="another-lock"),
])  # fmt: skip
def test_a_folder_that_was_not_locked_is_not_removed(tmp_path, monkeypatch, failure, existed, left, code):
    run, seen = tmp_path / "runs/r1", []
    if existed:
        run.mkdir(parents=True)

    opened = os.open

    def opening(path, flags, *args, **kwargs):
        if path == run and flags & os.O_DIRECTORY:
            seen.append("lock")
            raise OSError(errno.EIO, "the run folder could not be opened")
        return opened(path, flags, *args, **kwargs)

    def write_manifest(folder, manifest):
        assert is_locked(folder)
        seen.append("manifest")
        raise OSError(errno.EIO, "the manifest could not be written")

    with running(config=world_config(1)) as client:
        if failure == "held":
            with holding(run):
                assert client.refused("session_start", start_payload(tmp_path)) == code
                assert run.is_dir() and is_locked(run)
        else:
            with monkeypatch.context() as patch:
                if failure == "lock":
                    patch.setattr(os, "open", opening)
                else:
                    patch.setattr(records, "write_manifest", write_manifest)
                assert client.refused("session_start", start_payload(tmp_path)) == code
            assert seen == [failure]
    assert run.is_dir() == left
    if left:
        assert not list(run.iterdir()) and not is_locked(run)


def test_a_failed_line_is_written_under_the_lock(tmp_path, monkeypatch):
    """`DONE`이 있는지 보는 때부터 장부에 붙이는 때까지다."""
    run, ledger, seen = dead(tmp_path), tmp_path / "ledger.tsv", []
    may_exist, append = records.may_exist, run_ledger.append_ledger_file

    def asked_for(path):
        seen.append((Path(path).name, is_locked(run)))
        return may_exist(path)

    def appended(path, row):
        seen.append(("line", is_locked(run)))
        append(path, row)

    monkeypatch.setattr(records, "may_exist", asked_for)
    monkeypatch.setattr(run_ledger, "append_ledger_file", appended)
    fail(ledger, run)
    assert seen == [("DONE", True), ("line", True)]
    assert not is_locked(run) and len(verify_ledger(ledger.read_bytes())) == 1


# 줄에서 `metrics.jsonl`로 계산하는 열
COMPUTED = (
    "tiers",
    *(f"{segment}_{name}" for segment in ("prep", "feed", "sleep", "task") for name in (
        "calls", "embed_calls", "tool_calls", "context_max", "tokens_in", "tokens_out",
        "embed_tokens_in", "wall_ms")),
    "task_answer_requests", "state_bytes_end", "state_bytes_max", "tflop_total",
)  # fmt: skip


def test_the_failed_line_of_a_run_that_died(tmp_path):
    run = dead(tmp_path, asked=False)
    fail(tmp_path / "ledger.tsv", run)
    (row,) = verify_ledger((tmp_path / "ledger.tsv").read_bytes())
    assert (row["run_id"], row["status"]) == ("r1", "FAILED")
    assert (row["task_score"], row["result_sha256"]) == (None, None)
    assert row["metrics_sha256"] == sha256_hex((run / "metrics.jsonl").read_bytes())
    # 끝난 구간의 비용은 있다. 묻는 도중에 죽었으면 장부에 그 구간의 행이 없어 계산 열이 모두 빈다
    assert row["feed_calls"] == 0 and row["tiers"] is None


def test_a_dead_run_with_a_whole_task_has_no_scores(tmp_path, monkeypatch):
    def no_end_mark(*args, **kwargs):
        raise OSError(errno.EIO, "the end mark could not be written")

    monkeypatch.setattr(records, "write_done", no_end_mark)
    with running(config=world_config(1)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        assert client.refused("shutdown") == INTERNAL
    assert client.exit_code == 1
    run, ledger = tmp_path / "runs/r1", tmp_path / "ledger.tsv"
    assert not (run / "DONE").exists()
    fail(ledger, run)
    (row,) = verify_ledger(ledger.read_bytes())
    assert (row["run_id"], row["status"]) == ("r1", "FAILED")
    assert (row["tiers"], row["task_answer_requests"]) == ("in", 1)
    assert (row["task_score"], row["result_sha256"]) == (None, None)


@pytest.mark.parametrize("damage", ["gone", "torn"])
def test_the_failed_line_of_a_run_without_a_whole_ledger(tmp_path, damage):
    run = dead(tmp_path)
    path = run / "metrics.jsonl"
    torn = path.read_bytes()[:-9]
    path.unlink()
    if damage == "torn":
        path.write_bytes(torn)
    fail(tmp_path / "ledger.tsv", run)
    (row,) = verify_ledger((tmp_path / "ledger.tsv").read_bytes())
    assert (row["run_id"], row["status"]) == ("r1", "FAILED")
    assert {name: row[name] for name in COMPUTED} == dict.fromkeys(COMPUTED)
    assert (row["task_score"], row["result_sha256"]) == (None, None)
    assert row["metrics_sha256"] == (sha256_hex(torn) if damage == "torn" else None)


def test_a_suspended_run_has_no_failed_line(tmp_path):
    with asked(tmp_path, "suspend") as run:
        pass
    assert events(tmp_path)[-1]["event"] == "suspend" and not is_locked(run)
    not_failed(tmp_path / "ledger.tsv", run, BAD_REQUEST, "suspended")


def test_a_run_has_one_failed_line(tmp_path):
    ledger, run = tmp_path / "ledger.tsv", dead(tmp_path)
    fail(ledger, run)
    not_failed(ledger, run, LEDGER_MISMATCH, "already in the ledger")


# --- run 폴더 자체 --------------------------------------------------------------------------------


def test_a_dead_run_under_the_name_of_a_link_has_no_line(tmp_path):
    """link로 부르면 그 run의 폴더가 아니다. 제 이름으로 부르면 줄이 붙는다."""
    ledger, run = tmp_path / "ledger.tsv", dead(tmp_path)
    for name in ("r2", "elsewhere/r1"):  # 이름이 같은 link도 그 폴더가 아니다
        link = run.parent / name
        link.parent.mkdir(exist_ok=True)
        link.symlink_to(run, target_is_directory=True)
        not_failed(ledger, link, LEDGER_MISMATCH, "not a folder")
    assert not ledger.exists()
    assert fail(ledger, run)["status"] == "FAILED"


@pytest.mark.parametrize("failed", [False, True])
@pytest.mark.parametrize("kind", ["loop", "file", "under a loop", "under a file"])
def test_what_is_not_a_run_folder_has_no_line(tmp_path, kind, failed):
    ledger, loop, plain = tmp_path / "ledger.tsv", tmp_path / "loop", tmp_path / "file"
    loop.symlink_to(loop)
    plain.write_bytes(b"")
    place = {"loop": loop, "file": plain, "under a loop": loop / "r1", "under a file": plain / "r1"}
    with pytest.raises(ContractError) as refused:
        append_run_line(ledger, place[kind], phase="P0-1", failed=failed)
    assert refused.value.code == LEDGER_MISMATCH and not ledger.exists()
    assert str(tmp_path) not in refused.value.message
    with pytest.raises(FileNotFoundError):  # 없는 폴더는 다른 오류다
        append_run_line(ledger, tmp_path / "none", phase="P0-1", failed=failed)


@pytest.mark.parametrize("failed", [False, True])
def test_the_folder_that_was_looked_at_is_the_one_that_is_read(tmp_path, monkeypatch, failed):
    """위쪽 폴더의 link는 푼다. 그 뒤로 읽는 것은 모두 푼 자리의 것이다."""
    run, seen = (dead if failed else ended)(tmp_path), []
    (tmp_path / "alias").symlink_to(run.parent, target_is_directory=True)
    read_manifest = records.read_manifest

    def read(folder, *sha256):
        seen.append(folder)
        return read_manifest(folder, *sha256)

    monkeypatch.setattr(records, "read_manifest", read)
    row = append_run_line(tmp_path / "ledger.tsv", tmp_path / "alias/r1", phase="P0-1", failed=failed)
    assert row["status"] == ("FAILED" if failed else "OK")
    assert seen and set(seen) == {run.resolve()}


def test_a_dead_run_goes_by_its_own_name_in_the_working_folder(tmp_path, monkeypatch):
    run = dead(tmp_path)
    monkeypatch.chdir(run)
    assert fail(tmp_path / "ledger.tsv", ".")["run_id"] == "r1"

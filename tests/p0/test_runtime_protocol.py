"""runtime 프로세스의 통신 시험: 자식 프로세스, 오류 응답, 세션 전의 요청, 명령.

세션을 여는 시험은 시험용 어댑터와 backend(이름에 Double)로 돈다. 실제 `fcl-runtime` 명령의 시험은
무작위 초기화 소형 모델을 실제 loader로 연다. 종료 gate의 근거가 아니다.
"""

from __future__ import annotations

import gc
import json
import os
import subprocess
import sys
import weakref
from pathlib import Path

import pytest

from fcl.contracts.errors import (
    BAD_REQUEST,
    FEED_CLOSED,
    FEED_NOT_CLOSED,
    GROUP_NOT_AVAILABLE,
    INTERNAL,
    REVISION_MISMATCH,
    UNSUPPORTED_OP,
)
from fcl.runtime.config import read_config
from fcl.runtime.main import main
from fcl.runtime.manifest import read_manifest
from tests.p0 import runtime_doubles as doubles
from tests.p0 import tiny_model
from tests.p0.runtime_doubles import (
    DOUBLE_RUNTIME,
    OpenBackendDouble,
    child,
    piece,
    question,
    running,
    start_payload,
    world_config,
    write_config,
)

FCL_RUNTIME = str(Path(sys.executable).parent / "fcl-runtime")
TINY = "fcl-tests/random-init-tiny"


# --- 자식 프로세스 -------------------------------------------------------------------------


def test_a_session_over_standard_input_and_output(tmp_path):
    argv = [*DOUBLE_RUNTIME, "--config", write_config(tmp_path, 1),
            "--adapter", "NoisyAdapterDouble"]  # fmt: skip
    with child(argv, tmp_path) as client:
        assert client.ok("status") == {
            "pid": client.pid, "state": "before_session", "session": None
        }  # fmt: skip
        started = client.ok("session_start", start_payload(tmp_path))
        assert started["pid"] == client.pid and started["run_id"] == "r1"

        def refused(op, payload, code):
            before = client.ok("status")
            assert client.refused(op, payload) == code
            assert client.ok("status") == before

        refused("ask", {**question("i1"), "mode": "gen"}, FEED_NOT_CLOSED)
        client.feed(1)
        refused("ask", {**question("i1"), "mode": "gen"}, FEED_NOT_CLOSED)
        refused("sleep", {}, UNSUPPORTED_OP)
        refused("diff", {}, UNSUPPORTED_OP)
        client.ok("end_feed")
        refused("experience_add", {"pieces": [piece(2)]}, FEED_CLOSED)
        refused("end_feed", {}, FEED_CLOSED)
        refused("session_start", start_payload(tmp_path, run_id="r2"), BAD_REQUEST)

        before = client.ok("status")
        unknown = client.raw(b'{"req_id": "x1", "op": "teleport", "payload": {}}\n')
        assert unknown["error"]["code"] == UNSUPPORTED_OP and unknown["req_id"] == "x1"
        assert client.ok("status") == before

        client.ask("i1")  # 이 어댑터는 표준 출력에 글을 쓴다. 응답 줄에 섞이지 않는다
        client.ok("shutdown")
    assert client.exit_code == 0 and client.rest == b""
    assert "noise from print" in client.stderr and "noise from the descriptor" in client.stderr
    assert (tmp_path / "runs/r1/DONE").exists()


def test_a_line_that_is_not_a_request_is_answered():
    with running() as client:
        for line in (b"not json\n", b"[]\n"):
            answer = client.raw(line)
            assert (answer["req_id"], answer["ok"]) == (None, False)
            assert answer["error"]["code"] == BAD_REQUEST
        half = client.raw(b'{"req_id": "x1", "op": "status"}\n')
        assert (half["req_id"], half["error"]["code"]) == ("x1", BAD_REQUEST)
        assert client.ok("status")["state"] == "before_session"


def test_what_is_not_there_yet_is_refused(tmp_path):
    with running(config=world_config(0)) as client:
        assert client.refused("session_start", start_payload(tmp_path, group="melete")) == (
            GROUP_NOT_AVAILABLE
        )
        assert client.refused("save") == BAD_REQUEST  # 세션이 없다
        assert client.refused("ask", {**question("i1"), "mode": "gen"}) == FEED_NOT_CLOSED
    assert client.exit_code == 0


def test_an_input_that_ends_early_leaves_a_run_without_an_end_mark(tmp_path, capfd):
    with running(config=world_config(1)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
    assert client.exit_code == 1 and "no DONE" in capfd.readouterr().err
    assert (tmp_path / "runs/r1/manifest.json").exists()
    assert not (tmp_path / "runs/r1/DONE").exists()


# --- 세션 전의 요청 ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def tiny(tmp_path_factory):
    """무작위 초기화 소형 모델을 가리키는 설정 파일."""
    root = tmp_path_factory.mktemp("random-init")
    tokenizer = tiny_model.build_tiny_tokenizer(
        tiny_model.default_corpus()[:400], root / "tokenizer", 700
    )
    tiny_model.build_tiny_model(tokenizer, root / "model", 0)
    config = root / "config.json"
    config.write_text(json.dumps({"model_dir": str(root / "model")}))
    return config


def test_the_command_checks_a_model_without_writing_a_file(tiny, tmp_path):
    def tree():
        return [sorted(folder.rglob("*")) for folder in (tmp_path, tiny.parent, Path.home())]

    before = tree()
    base = f"local:{TINY}@{'0' * 40}"
    with child([FCL_RUNTIME, "--config", str(tiny)], tmp_path) as client:
        data = client.ok("models_check", {"base": base})  # 생략한 자리는 loader의 기본값이다
        assert (data["model"]["id"], data["model"]["revision"]) == (TINY, "0" * 40)
        assert (data["device"], data["dtype"]) == ("cpu", "float32")
        assert data["served_w"] == data["model_max_context"] == tiny_model.MAX_POSITIONS
        assert "generate" in data["abilities"]
        data = client.ok(
            "models_check", {"base": base, "device": "cpu", "dtype": "bfloat16", "served_w": 512}
        )
        assert (data["dtype"], data["served_w"]) == ("bfloat16", 512)
        assert client.refused("models_check", {"base": f"local:{TINY}@{'1' * 40}"}) == (
            REVISION_MISMATCH
        )
        assert client.ok("status")["session"] is None
        client.ok("shutdown")
    assert client.exit_code == 0 and client.rest == b""
    assert tree() == before


@pytest.mark.parametrize(
    "changes, code",
    [
        ({"device": "cuda"}, INTERNAL),
        ({"dtype": "float16"}, INTERNAL),
        ({"served_w": 1024}, INTERNAL),
        ({"model_id": "fcl-tests/other"}, REVISION_MISMATCH),
        ({"revision": "e" * 40}, REVISION_MISMATCH),
    ],
)
def test_models_check_compares_what_was_opened(changes, code):
    asked = {
        "base": f"local:{doubles.MODEL}@{doubles.REVISION}",
        "device": "cpu", "dtype": "float32", "served_w": 2048,
    }  # fmt: skip
    with running(open_backend=OpenBackendDouble(**changes)) as client:
        assert client.refused("models_check", asked) == code
    with running() as client:
        assert client.ok("models_check", asked)["served_w"] == 2048


def test_models_check_lets_the_backend_go(tmp_path):
    opened = []

    def open_backend(*args, **kwargs):
        backend = OpenBackendDouble()(*args, **kwargs)
        opened.append(weakref.ref(backend))
        return backend

    asked = {"base": f"local:{doubles.MODEL}", "device": "cpu", "dtype": "float32",
             "served_w": 2048}  # fmt: skip
    with running(config=world_config(0), open_backend=open_backend) as client:
        client.ok("models_check", asked)
        client.ok("status")
        gc.collect()
        assert [reference() for reference in opened] == [None]
        client.ok("session_start", start_payload(tmp_path))  # 세션의 것은 따로 연다
        assert len(opened) == 2 and opened[1]() is not None


def test_a_session_on_the_real_backend_with_the_random_init_model(tiny, tmp_path):
    """시험용 어댑터가 실제 loader와 backend로 무작위 초기화 소형 모델을 부른다. 답의 뜻은 없다."""
    payload = start_payload(
        tmp_path, base=f"local:{TINY}@{'0' * 40}", seeds={"world_seed": None}
    )
    options = ["glowed", "froze", "sank", "rang", "not stated"]
    with running(config=read_config(tiny), open_backend=None) as client:
        client.ok("session_start", payload)
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("ask", {**question("i2"), "options": options, "mode": "choice-pmi"})
        client.ok("shutdown")
    assert doubles.done(tmp_path)["status"] == "OK"
    model = read_manifest(tmp_path / "runs/r1")["model"]
    assert (model["revision"], model["weights_origin"]) == (None, "random-init")
    rows = doubles.calls(doubles.metrics(tmp_path))
    raw = doubles.lines(tmp_path / "runs/r1/outputs/calls.jsonl")
    assert [row["call_kind"] for row in rows] == ["generate"] + ["loglik"] * 5
    assert [line["call_index"] for line in raw] == [row["call_index"] for row in rows]
    assert {line["item_or_piece_id"] for line in raw[1:]} == {"i2"}
    assert all(len(line["input_sha256"]) == 64 for line in raw)


# --- 명령 ---------------------------------------------------------------------------------------


def test_the_help_of_the_command():
    result = subprocess.run(
        [FCL_RUNTIME, "--help"], capture_output=True, text=True, timeout=60, check=False
    )
    assert result.returncode == 0
    assert "--config" in result.stdout and "구현되지 않았다" not in result.stdout + result.stderr


@pytest.mark.parametrize(
    "argv", [["--config", "a", "--config", "b"], ["--conf", "a"], ["--adapter", "x"]]
)
def test_the_command_takes_one_option_in_full(argv, capsys):
    with pytest.raises(SystemExit) as stopped:
        main(argv)
    assert stopped.value.code == 2 and capsys.readouterr().out == ""


def test_the_command_refuses_a_config_it_cannot_read(tmp_path, capsys):
    (tmp_path / "bad.json").write_text('{"oracle_dir": "x"}')
    for name in ("bad.json", "missing.json"):
        with pytest.raises(SystemExit) as stopped:
            main(["--config", os.fspath(tmp_path / name)])
        assert stopped.value.code == 2 and "config" in capsys.readouterr().err

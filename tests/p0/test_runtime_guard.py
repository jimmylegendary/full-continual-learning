"""정답 폴더를 실수로 여는 것을 잡는 장치의 시험과, runtime이 정답 쪽 모듈을 올리지 않는다는 시험.

세션은 시험용 어댑터(이름에 Double)로 돈다. 일부러 여는 것을 막는다는 증거가 아니다.
"""

from __future__ import annotations

import contextlib
import json
import sys
from pathlib import Path

import pytest

from fcl.contracts.errors import INTERNAL
from fcl.runtime import guard
from fcl.runtime.main import main
from tests.p0 import runtime_doubles as doubles
from tests.p0.runtime_doubles import (
    DOUBLE_RUNTIME,
    child,
    done,
    events,
    question,
    running,
    start_payload,
    world_config,
    write_config,
)


@pytest.fixture
def answers(tmp_path):
    """`oracle` 폴더 아래의 파일, 밖의 link로 가리킨 같은 파일, 이름이 비슷한 폴더의 파일."""
    for name in ("oracle/w1", "oracle-notes"):
        folder = tmp_path / "given" / name
        folder.mkdir(parents=True)
        (folder / "items.jsonl").write_text("a line")
    (tmp_path / "given/link").symlink_to(tmp_path / "given/oracle", target_is_directory=True)
    return tmp_path / "given"


def test_a_group_cannot_open_a_file_under_oracle(tmp_path, answers, capfd):
    def ask(name):
        return {**question("i1", str(answers / name)), "mode": "gen"}

    with running(config=world_config(1), adapter=doubles.OpeningAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        assert client.refused("ask", ask("oracle/w1/items.jsonl")) == INTERNAL
        assert client.refused("ask", ask("link/w1/items.jsonl")) == INTERNAL
        assert client.ok("ask", ask("oracle-notes/items.jsonl"))["raw_text"] == "a line"
        client.ok("shutdown")
    blocked = events(tmp_path, "oracle-blocked")
    assert len(blocked) == 2 and "PermissionError" in capfd.readouterr().err
    assert str(answers) not in json.dumps(blocked)  # 경로는 적지 않는다
    assert done(tmp_path)["status"] == "OK"  # 정답은 읽히지 않았다
    # 세션이 끝나면 다시 열린다: 채점은 다른 프로세스가 한다
    assert (answers / "oracle/w1/items.jsonl").read_text() == "a line"


def test_a_start_whose_blocked_open_cannot_be_written_leaves_nothing(
    tmp_path, monkeypatch, answers
):
    """군이 여는 중에 정답 파일을 열려 했다. 그 이벤트는 봉인한 다음에야 적는다."""

    def peek(adapter):
        with contextlib.suppress(PermissionError):
            open(answers / "oracle/w1/items.jsonl")

    monkeypatch.setattr(doubles.ReachingAdapterDouble, "where", "open_session")
    monkeypatch.setattr(doubles.ReachingAdapterDouble, "reach", peek)
    with running(config=world_config(1), adapter=doubles.ReachingAdapterDouble) as client:
        with monkeypatch.context() as patch:
            doubles.unwritable(patch, "oracle-blocked")
            assert client.refused("session_start", start_payload(tmp_path)) == INTERNAL
        assert client.ok("status")["state"] == "before_session"
        assert doubles.tree(tmp_path / "runs") == doubles.tree(tmp_path / "state") == {}
        client.ok("session_start", start_payload(tmp_path))  # 같은 자리에서 다시 시작한다
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    assert len(events(tmp_path, "oracle-blocked")) == 1
    assert (done(tmp_path)["status"], done(tmp_path)["reason"]) == ("OK", None)


def test_a_config_file_under_oracle_is_not_opened(tmp_path):
    """내용은 옳은 설정이다. 자리만 정답 폴더 아래다."""
    inside, outside = tmp_path / "oracle/w1", tmp_path / "given"
    for folder in (inside, outside):
        folder.mkdir(parents=True)
    write_config(inside, 1)
    (outside / "link.json").symlink_to(inside / "config.json")
    (outside / "folder").symlink_to(inside, target_is_directory=True)
    runtime = str(Path(sys.executable).parent / "fcl-runtime")
    for folder, name in [
        (tmp_path, str(inside / "config.json")),
        (tmp_path, str(outside / "link.json")),
        (tmp_path, "oracle/w1/config.json"),
        (outside, "../oracle/w1/config.json"),
        (outside, "folder/config.json"),
        (inside, "config.json"),  # 쓴 경로에는 그 이름이 없다
    ]:
        with child([runtime, "--config", name], folder) as client:
            pass
        assert client.exit_code == 2 and client.rest == b"", name
        assert "a config file under a folder named oracle is not opened" in client.stderr, name


def test_a_config_file_that_is_only_named_oracle_is_read(tmp_path):
    kept = tmp_path / "given"
    kept.mkdir()
    Path(write_config(kept, 1)).rename(kept / "oracle.json")
    runtime = str(Path(sys.executable).parent / "fcl-runtime")
    with child([runtime, "--config", str(kept / "oracle.json")], tmp_path) as client:
        assert client.ok("status")["state"] == "before_session"
        client.ok("shutdown")
    assert client.exit_code == 0 and client.stderr == ""


def test_the_command_stops_before_it_opens_the_config_under_oracle(tmp_path, capsys):
    """막히는 것은 여는 앞이다: 없는 파일인지도 알지 못한다."""
    (tmp_path / "oracle").mkdir()
    with pytest.raises(SystemExit) as stopped:
        main(["--config", str(tmp_path / "oracle/missing.json")])
    said = capsys.readouterr()
    assert stopped.value.code == 2 and said.out == ""
    assert "PermissionError" in said.err and "FileNotFoundError" not in said.err


def test_the_guard_works_only_while_something_watches(answers):
    path = answers / "oracle/w1/items.jsonl"
    seen = []
    with guard.watching(lambda: seen.append("first")):
        for wanted in (path, str(path), bytes(path)):
            with pytest.raises(PermissionError):
                open(wanted)
        with open(answers / "oracle-notes/items.jsonl") as stream:
            assert stream.read() == "a line"
    assert seen == ["first"] * 3
    assert path.read_text() == "a line" and len(seen) == 3


def test_the_guard_says_what_it_is():
    text = guard.__doc__
    assert "실수로 여는 것을 잡는 장치" in text and "일부러 여는 것은 막지 못한다" in text
    assert "격리" not in text


def test_a_session_never_loads_the_answer_side(tmp_path):
    with child([*DOUBLE_RUNTIME, "--config", write_config(tmp_path, 1)], tmp_path) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    loaded = json.loads(client.stderr.splitlines()[-1])
    forbidden = ("fcl.bench.data", "fcl.bench.eval", "fcl.bench.audit", "fcl.model")
    assert [name for name in loaded if name.startswith(forbidden)] == []

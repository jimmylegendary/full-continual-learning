"""정답 폴더를 실수로 여는 것을 잡는 장치의 시험과, runtime이 정답 쪽 모듈을 올리지 않는다는 시험.

세션은 시험용 어댑터(이름에 Double)로 돈다. 일부러 여는 것을 막는다는 증거가 아니다.
"""

from __future__ import annotations

import json

import pytest

from fcl.contracts.errors import INTERNAL
from fcl.runtime import guard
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

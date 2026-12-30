"""정답 폴더를 실수로 여는 것을 잡는 장치의 시험과, runtime이 정답 쪽 모듈을 올리지 않는다는 시험.

세션은 시험용 어댑터(이름에 Double)로 돈다. 일부러 여는 것을 막는다는 증거가 아니다.
"""

from __future__ import annotations

import contextlib
import errno
import json
import os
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


def ask_for(client, root, path) -> str:
    """군이 그 경로를 읽어 답하려다 실패한다. 답도, run 폴더의 어느 파일도 정답을 싣지 않는다."""
    response = client.send("ask", {**question("i1", str(path)), "mode": "gen"})
    assert response.data is None, response.data
    client.ok("shutdown")
    kept = [data for data in doubles.tree(root / "runs/r1").values() if data is not None]
    assert len(kept) == 8 and not any(b"a line" in data for data in kept)  # 기록 일곱과 DONE
    return response.error.code


def test_a_link_that_cannot_be_asked_about_is_not_opened(tmp_path, monkeypatch, answers):
    """`notes.txt`는 정답 파일을 가리키는 link다. 그 link를 묻는 k번째만 실패한다."""
    link = answers / "notes.txt"
    link.symlink_to(answers / "oracle/w1/items.jsonl")

    def story(number):
        root = tmp_path / str(number)
        root.mkdir()
        with running(config=world_config(1), adapter=doubles.OpeningAdapterDouble) as client:
            client.ok("session_start", start_payload(root))
            client.feed(1)
            client.ok("end_feed")
            fault = doubles.fault_on_lstat(monkeypatch, link, number)
            assert ask_for(client, root, link) == INTERNAL
            monkeypatch.undo()
        assert fault.failed == (number > 0)
        # 정답 폴더의 파일인 것을 안 때만 적는다
        assert len(events(root, "oracle-blocked")) == (number == 0)
        return fault.met

    doubles.every_time(story)


def test_a_group_cannot_go_up_from_a_link_into_oracle(tmp_path, answers):
    """적힌 글에도, `..`를 글자로 지운 경로에도 정답 폴더의 이름이 없다."""
    (answers / "l").symlink_to(answers / "oracle/w1", target_is_directory=True)
    (answers / "oracle/items.jsonl").write_text("a line")
    with running(config=world_config(1), adapter=doubles.OpeningAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        assert ask_for(client, tmp_path, answers / "l/../items.jsonl") == INTERNAL
    assert len(events(tmp_path, "oracle-blocked")) == 1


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


@pytest.fixture
def around(answers):
    """정답 폴더 둘레의 자리들."""
    (answers / "oracle/items.jsonl").write_text("a line")
    (answers / "plain/deep").mkdir(parents=True)
    (answers / "plain/file.txt").write_text("plain")
    (answers / "l").symlink_to(answers / "oracle/w1", target_is_directory=True)
    (answers / "elsewhere").mkdir()
    (answers / "elsewhere/oracle").symlink_to(answers / "plain", target_is_directory=True)
    return answers


@pytest.mark.parametrize(
    "folder, name, mode",
    [
        (".", "l/../items.jsonl", "r"),
        ("oracle/w1", "items.jsonl", "r"),  # 쓴 글에는 그 이름이 없다
        (".", "oracle/w1/new.txt", "w"),
        (".", "link/w1/new.txt", "w"),
        (".", "elsewhere/oracle/file.txt", "r"),  # 그 이름은 link이고 대상은 밖이다
    ],
)
def test_what_the_guard_blocks(monkeypatch, around, folder, name, mode):
    monkeypatch.chdir(around / folder)
    seen, before = [], doubles.tree(around)
    for given in (name, f"{around}/{folder}/{name}"):
        with guard.watching(lambda: seen.append("blocked")):
            with pytest.raises(PermissionError):
                open(given, mode)
    assert seen == ["blocked"] * 2 and doubles.tree(around) == before


def test_what_the_guard_does_not_block(around):
    """커널이 여는 파일이 정답 폴더의 것이 아니다. 없는 파일은 없다는 오류 그대로다."""
    (around / "up").symlink_to(around / "plain/deep", target_is_directory=True)
    (around / "file.txt").symlink_to(around / "oracle/items.jsonl")
    seen = []
    with guard.watching(lambda: seen.append("blocked")):
        # 뒤의 것은 `..`를 글자로 지우면 정답 파일을 가리키는 link다
        for name in ("oracle/../plain/file.txt", "up/../file.txt"):
            with open(f"{around}/{name}") as stream:
                assert stream.read() == "plain", name
        for name in ("none/file.txt", "none/../plain/file.txt"):
            with pytest.raises(FileNotFoundError) as caught:
                open(f"{around}/{name}")
            assert caught.value.filename == f"{around}/{name}"  # 커널의 오류다
    assert seen == []


@pytest.mark.parametrize("name", ["plain", "plain/file.txt"])
def test_a_path_that_cannot_be_resolved_is_not_opened(monkeypatch, around, name):
    """정답 폴더와 무관한 파일이다. 알리지 않는다: 정답 폴더의 것인지 모른다."""
    seen = []
    with guard.watching(lambda: seen.append("blocked")):
        fault = doubles.fault_on_lstat(monkeypatch, around / name, 1)
        with pytest.raises(OSError) as caught:
            open(around / "plain/file.txt")
        assert (caught.value.errno, fault.failed) == (errno.EIO, 1)
        with open(around / "plain/file.txt") as stream:  # 다음에는 열린다
            assert stream.read() == "plain"
    assert seen == []


LISTINGS = {
    "listdir": lambda path: sorted(os.listdir(path)),
    "scandir": lambda path: sorted(entry.name for entry in os.scandir(path)),
    "iterdir": lambda path: sorted(entry.name for entry in Path(path).iterdir()),
}


@pytest.mark.parametrize("listing", LISTINGS.values(), ids=LISTINGS)
def test_a_folder_of_answers_is_not_listed(around, listing):
    """정답 폴더, 그 아래 폴더, 이름이 다른 link로 가리킨 두 폴더, link에서 올라간 정답 폴더."""
    seen = []
    for number, name in enumerate(("oracle", "oracle/w1", "link", "l", "l/.."), 1):
        with guard.watching(lambda: seen.append("blocked")):
            with pytest.raises(PermissionError):
                listing(f"{around}/{name}")
        assert len(seen) == number, name
    assert listing(around / "oracle") == ["items.jsonl", "w1"]  # 지켜보는 쪽이 없으면 그대로다
    assert listing(around / "link/w1") == ["items.jsonl"] and len(seen) == 5


@pytest.mark.parametrize("listing", LISTINGS.values(), ids=LISTINGS)
def test_other_folders_are_listed(around, listing):
    """이름이 비슷한 폴더, 정답 폴더가 든 폴더, 없는 폴더(그 오류 그대로다)."""
    seen = []
    with guard.watching(lambda: seen.append("blocked")):
        assert listing(around / "oracle-notes") == ["items.jsonl"]
        assert listing(f"{around}/oracle/../plain") == ["deep", "file.txt"]
        assert "oracle" in listing(around)
        with pytest.raises(FileNotFoundError):
            listing(around / "none")
    assert seen == []


def test_the_current_folder_and_a_descriptor_are_listed(monkeypatch, around):
    """경로를 주지 않았거나 file descriptor를 준 목록 보기는 막지 않는다."""
    monkeypatch.chdir(around / "plain")
    descriptor = os.open(around / "plain", os.O_RDONLY)
    seen = []
    try:
        with guard.watching(lambda: seen.append("blocked")):
            for given in ((), (None,), (descriptor,)):
                assert sorted(os.listdir(*given)) == ["deep", "file.txt"]
                with os.scandir(*given) as entries:
                    assert sorted(entry.name for entry in entries) == ["deep", "file.txt"]
    finally:
        os.close(descriptor)
    assert seen == []


@pytest.mark.parametrize("listing", LISTINGS.values(), ids=LISTINGS)
def test_a_folder_that_cannot_be_resolved_is_not_listed(monkeypatch, around, listing):
    seen = []
    with guard.watching(lambda: seen.append("blocked")):
        fault = doubles.fault_on_lstat(monkeypatch, around / "plain", 1)
        with pytest.raises(OSError) as caught:
            listing(around / "plain")
        assert (caught.value.errno, fault.failed) == (errno.EIO, 1)
        assert listing(around / "plain") == ["deep", "file.txt"]
    assert seen == []


def test_a_listing_in_a_session_is_blocked_and_recorded(tmp_path, monkeypatch, answers):
    """군이 세션 안에서 정답 폴더의 목록을 보려 한 것도 run의 이벤트로 남는다. 경로는 적지 않는다."""
    caught = []

    def peek(adapter):
        for listing in LISTINGS.values():
            try:
                listing(answers / "oracle")
            except PermissionError as error:
                caught.append(str(error))

    monkeypatch.setattr(doubles.ReachingAdapterDouble, "where", "open_session")
    monkeypatch.setattr(doubles.ReachingAdapterDouble, "reach", peek)
    with running(config=world_config(1), adapter=doubles.ReachingAdapterDouble) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ask("i1")
        client.ok("shutdown")
    blocked = events(tmp_path, "oracle-blocked")
    assert len(caught) == len(blocked) == 3
    assert str(answers) not in json.dumps(blocked) + "".join(caught)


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

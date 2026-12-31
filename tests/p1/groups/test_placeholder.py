"""Melete 군의 빈 자리: 답하지 않고, 설정과 run 폴더에 빈 자리라고 적고, 없는 능력을 거부한다.

session이 필요한 것은 실제 runtime과 실제 backend, 무작위 초기화 소형 모델(CPU)로 돈다. 기대값의 이름과
글자는 손으로 적었다. 정의의 hash만 정의의 표(`DEFINITION_SHA256`)에서 가리킨다.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from fcl.bench.arms.adapter import TransformerAdapter
from fcl.bench.arms.manifest import arm_settings
from fcl.contracts import registry
from fcl.contracts.adapter import (
    BackendSpec,
    Capabilities,
    SessionSpec,
    SourcePiece,
    arm_manifest_sha256,
)
from fcl.contracts.canon import root_id
from fcl.contracts.errors import (
    BAD_REQUEST,
    INTERNAL,
    LEDGER_MISMATCH,
    UNSUPPORTED_OP,
    ContractError,
)
from fcl.contracts.files import Question
from fcl.model.contracts.arms import DEFINITION_SHA256, check_manifest
from fcl.model.groups.melete import MeleteAdapter
from fcl.model.groups.placeholder import (
    MARKER_FILE,
    MARKER_SCHEMA,
    NOTE,
    PlaceholderAdapter,
    marker_bytes,
    placeholder_manifest,
    read_marker,
)
from fcl.runtime.backend.loader import open_backend
from fcl.runtime.config import RunConfig
from fcl.runtime.manifest import MANIFEST_NAME
from tests.contract.conformance import OPTIONS, QUESTION, Harness, Subject, ask, pieces
from tests.contract.test_adapter_conformance import TINY, tiny_dir  # noqa: F401
from tests.p0.runtime_doubles import calls, done, events, lines, metrics, piece, tree
from tests.p0.test_arms_state import Meter
from tests.p1.contract.test_clocks import refused

ROOT = Path(__file__).resolve().parents[3]
MODES = ("gen", "choice-gen", "choice-pmi")
GROUP, ARM = "melete", "mel-full"
WORDS = "빈 자리다. 이 run은 이 군의 결과가 아니다"


# --- 여는 길 둘: runtime으로, 어댑터를 바로 -----------------------------------------------


@pytest.fixture
def opened_table(monkeypatch):
    """시험 동안 등록표에서 mel-full을 쓸 수 있게 한다."""
    monkeypatch.setitem(registry.ARMS["melete"], "mel-full", None)


def harness_of(model_dir, root, on_shutdown="close") -> Harness:
    config = RunConfig(model_dir=str(model_dir), on_shutdown=on_shutdown)
    return Harness(Subject(MeleteAdapter, ARM, str(model_dir), TINY, group=GROUP), root, config)


@pytest.fixture(scope="module")
def backend(tiny_dir):  # noqa: F811
    """실제 backend 하나. 어댑터를 바로 여는 시험이 함께 쓴다."""
    spec = BackendSpec("fcl-tests/random-init-tiny", None, "cpu", "float32", 2048)
    return open_backend(spec, Meter(), model_dir=str(tiny_dir))


def spec_of(group, arm, root) -> SessionSpec:
    return SessionSpec(
        group, TINY, arm, str(root / "state"), str(root / "run"), "cpu", "float32", 2048, {}, {}
    )


def direct(root, backend):
    """run 폴더가 이미 있는 채로 바로 연 어댑터와 그 폴더."""
    run = root / "run"
    run.mkdir(parents=True)
    adapter = MeleteAdapter()
    adapter.open_session(spec_of(GROUP, ARM, root), backend, Meter())
    return adapter, run


def source(number, text=None) -> SourcePiece:
    return SourcePiece.from_payload(piece(number, text))


# --- 답하지 않는다 ------------------------------------------------------------------------


def test_a_question_gets_no_answer_in_any_readout_mode(tiny_dir, tmp_path, opened_table):  # noqa: F811
    harness = harness_of(tiny_dir, tmp_path)
    with harness.session() as client:
        client.ok("experience_add", pieces(1, 2))
        client.ok("end_feed")
        answers = [ask(client, f"a-{mode}", mode) for mode in MODES]
        client.ok("shutdown")
    for answer in answers:
        assert (answer["raw_text"], answer["answer_line"]) == ("", None)
        assert answer["response_kind"] == "unavailable"
        assert answer["retry_texts"] == []
        assert answer.get("logprobs_by_option") is None
        assert answer["trace"] == {
            "placeholder": {
                "group": GROUP,
                "arm": ARM,
                "planned_definition_sha256": DEFINITION_SHA256[ARM],
            }
        }
        assert '"base"' not in json.dumps(answer)
    assert harness.forwards == []
    assert calls(metrics(tmp_path)) == []
    assert lines(tmp_path / "runs/r1/outputs/calls.jsonl") == []
    assert done(tmp_path)["status"] == "OK"


# --- 능력 --------------------------------------------------------------------------------


def test_the_only_capability_is_to_open_the_feed_again():
    adapter = MeleteAdapter()
    assert adapter.capabilities() == Capabilities(reopen_feed=True)
    assert adapter.capabilities().names == ("reopen_feed",)


def test_what_is_not_there_is_refused(tmp_path, backend):
    adapter, _ = direct(tmp_path, backend)
    adapter.feed_piece(source(1))
    asked = [Question.from_record({"item_id": "i1", "question": QUESTION}, "gen")]
    with refused(UNSUPPORTED_OP):
        adapter.sleep()
    with refused(UNSUPPORTED_OP):
        adapter.store("ls")
    with refused(UNSUPPORTED_OP):
        adapter.fork_probe(asked, "gen")
    with refused(UNSUPPORTED_OP):
        adapter.diff()


# --- 설정 --------------------------------------------------------------------------------


def test_the_manifest_has_nine_settings():
    manifest = MeleteAdapter().arm_manifest()
    expected = {
        "arm": ARM,
        "group": GROUP,
        "placeholder": True,
        "answers": "none",
        "writes": "none",
        "sleep": "none",
        "store": False,
        "planned_definition_sha256": DEFINITION_SHA256[ARM],
        "max_new_tokens": 40,
    }
    assert manifest == expected == placeholder_manifest(GROUP, ARM)
    assert manifest["placeholder"] is True and manifest["store"] is False  # 1과 0이 아니다
    assert '"base"' not in json.dumps(manifest)


def test_the_manifest_is_not_that_of_another_arm():
    own = arm_manifest_sha256(placeholder_manifest(GROUP, ARM))
    bench = [
        arm_manifest_sha256(arm_settings(arm, chat_template))
        for arm in ("base", "ctx-full") for chat_template in (True, False)
    ]  # fmt: skip
    assert len({own, *bench}) == 5


def test_the_manifest_is_not_read_as_a_defined_arm():
    with refused(BAD_REQUEST):
        check_manifest(placeholder_manifest(GROUP, ARM))


@pytest.mark.parametrize(
    ("group", "arm"), [("hope", "mel-full"), ("melete", "hope"), ("melete", "base")]
)
def test_a_group_and_an_arm_that_do_not_go_together_have_no_manifest(group, arm):
    with refused(BAD_REQUEST, arm, group):
        placeholder_manifest(group, arm)


# --- 표지의 글자 ---------------------------------------------------------------------------


def expected_marker() -> dict:
    return {
        "schema_version": "fcl.model.placeholder/v0",
        "group": GROUP,
        "arm": ARM,
        "planned_definition_sha256": DEFINITION_SHA256[ARM],
        "arm_manifest_sha256": arm_manifest_sha256(MeleteAdapter().arm_manifest()),
        "note": WORDS,
    }


def test_the_marker_is_one_line_with_six_fields():
    data = marker_bytes(GROUP, ARM)
    text = json.dumps(
        expected_marker(), sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    assert data == text.encode() + b"\n"
    assert (MARKER_FILE, MARKER_SCHEMA, NOTE) == (
        "placeholder.json", "fcl.model.placeholder/v0", WORDS,
    )  # fmt: skip


def test_a_marker_is_read_back(tmp_path):
    assert read_marker(tmp_path) is None
    (tmp_path / "placeholder.json").write_bytes(marker_bytes(GROUP, ARM))
    assert read_marker(tmp_path) == expected_marker()


def _line(**changes) -> bytes:
    record = {**expected_marker(), **changes}
    record = {name: value for name, value in record.items() if value is not None}
    text = json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return text.encode() + b"\n"


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"not json\n",
        _line()[:-1],
        _line() + b"\n",
        json.dumps(expected_marker(), ensure_ascii=False).encode() + b"\n",
        b"[]\n",
        _line(note=None),
        _line(more=1),
        _line(schema_version="fcl.model.placeholder/v1"),
        _line(note="ok"),
        _line(group=1),
        _line(arm=""),
        _line(planned_definition_sha256="0" * 63),
        _line(arm_manifest_sha256="G" * 64),
    ],
    ids=[
        "empty", "no-json", "no-newline", "two-lines", "not-canonical", "no-object", "missing",
        "unknown", "schema", "note", "group", "arm", "definition", "manifest",
    ],
)  # fmt: skip
def test_a_wrong_marker_is_refused(data, tmp_path):
    (tmp_path / "placeholder.json").write_bytes(data)
    with refused(BAD_REQUEST):
        read_marker(tmp_path)


# --- 표지를 쓰는 때 -------------------------------------------------------------------------


def test_opening_leaves_no_file(tmp_path, backend):
    """session이 봉인 앞에 부르는 넷이다. 시작이 실패해도 빈 자리가 남긴 파일이 없다."""
    adapter, run = direct(tmp_path, backend)
    adapter.capabilities()
    adapter.arm_manifest()
    adapter.state_digest()
    assert list(run.iterdir()) == []


FIRST_CALLS = {
    "feed_piece": lambda adapter, folder: adapter.feed_piece(source(1)),
    "end_feed": lambda adapter, folder: adapter.end_feed(),
    "retract_source": lambda adapter, folder: adapter.retract_source(
        root_id("p1", "Piece 1."), [source(2)]
    ),
    "replace_source": lambda adapter, folder: adapter.replace_source(
        root_id("p1", "Piece 1."), source(1, "New."), [source(1, "New."), source(2)]
    ),
    "save": lambda adapter, folder: adapter.save(folder),
    "restore": lambda adapter, folder: adapter.restore(folder),
}


@pytest.mark.parametrize("name", [*FIRST_CALLS, "ask"])
def test_the_first_call_after_the_seal_writes_the_marker(name, tmp_path, backend):
    adapter, run = direct(tmp_path, backend)
    (tmp_path / "pieces.jsonl").write_bytes(b"")  # restore가 읽을 빈 저장본
    if name == "ask":
        question = Question.from_record({"item_id": "i1", "question": QUESTION}, "gen")
        adapter.ask(question, "gen")
    else:
        FIRST_CALLS[name](adapter, tmp_path)
    assert [path.name for path in run.iterdir()] == ["placeholder.json"]
    assert read_marker(run) == expected_marker()


@pytest.mark.parametrize("name", FIRST_CALLS)
def test_the_state_is_that_of_the_piece_buffer(name, tmp_path, backend):
    """표지를 본 뒤에는 상속한 것을 그대로 부른다: 시험대의 조각 버퍼와 같은 값, 같은 파일이다."""
    ours, _ = direct(tmp_path / "ours", backend)
    bench = TransformerAdapter()
    bench.open_session(spec_of("transformer", "base", tmp_path), backend, Meter())
    results = []
    for adapter, folder in ((ours, tmp_path / "a"), (bench, tmp_path / "b")):
        folder.mkdir()
        adapter.feed_piece(source(1))
        adapter.feed_piece(source(2))
        adapter.save(folder)
        adapter.feed_piece(source(3))
        change = FIRST_CALLS[name](adapter, folder)
        results.append((change, adapter.state_digest(), tree(folder)))
    assert results[0] == results[1]


def test_what_is_replaced_and_what_is_wrapped():
    for name in ("ask", "arm_manifest", "capabilities", "diff", "open_session", "state_digest"):
        assert getattr(PlaceholderAdapter, name) is not getattr(TransformerAdapter, name), name
        assert getattr(MeleteAdapter, name) is getattr(PlaceholderAdapter, name), name


def test_a_marker_write_failure_keeps_its_first_error_and_latches(tmp_path, backend):
    adapter, run = direct(tmp_path, backend)
    run.rmdir()
    with pytest.raises(FileNotFoundError):
        adapter.feed_piece(source(1))
    run.mkdir()
    with refused(LEDGER_MISMATCH, MARKER_FILE):
        adapter.feed_piece(source(1))
    assert adapter._pieces == []


def test_a_new_run_does_not_write_over_a_marker(tmp_path, backend):
    adapter, run = direct(tmp_path, backend)
    (run / "placeholder.json").write_bytes(b"other\n")
    with pytest.raises(FileExistsError):
        adapter.feed_piece(source(1))
    assert (run / "placeholder.json").read_bytes() == b"other\n"
    with refused(LEDGER_MISMATCH, MARKER_FILE):
        adapter.state_digest()


def _damage_marker(marker: Path, damage: str) -> bytes:
    original = marker.read_bytes()
    if damage == "removed":
        marker.unlink()
    else:
        changed = original.replace(b"placeholder/v0", b"placeholder/v1")
        assert changed != original
        marker.write_bytes(changed)
    return original


@pytest.mark.parametrize("damage", ["removed", "one letter"])
def test_the_marker_is_checked_again_in_the_same_session(damage, tmp_path, backend):
    adapter, run = direct(tmp_path, backend)
    adapter.feed_piece(source(1))
    before = adapter.state_digest()
    marker = run / MARKER_FILE
    _damage_marker(marker, damage)
    with refused(LEDGER_MISMATCH, MARKER_FILE):
        adapter.feed_piece(source(2))
    with refused(LEDGER_MISMATCH, MARKER_FILE):
        adapter.state_digest()
    assert TransformerAdapter.state_digest(adapter) == before


@pytest.mark.parametrize("opened", ["marked", "resumed"])
@pytest.mark.parametrize("damage", ["removed", "one letter"])
def test_state_digest_latches_a_broken_marker_even_after_restoration(
    opened, damage, tmp_path, backend
):
    if opened == "marked":
        adapter, run = direct(tmp_path, backend)
        assert adapter.state_digest()
        adapter.feed_piece(source(1))
    else:
        run = tmp_path / "run"
        run.mkdir(parents=True)
        (run / MANIFEST_NAME).write_bytes(b"resumed\n")
        (run / MARKER_FILE).write_bytes(marker_bytes(GROUP, ARM))
        adapter = MeleteAdapter()
        adapter.open_session(spec_of(GROUP, ARM, tmp_path), backend, Meter())
        assert adapter.state_digest()

    marker = run / MARKER_FILE
    original = _damage_marker(marker, damage)
    buffered = tuple(adapter._pieces)

    with refused(LEDGER_MISMATCH, MARKER_FILE):
        adapter.state_digest()
    assert tuple(adapter._pieces) == buffered

    marker.write_bytes(original)
    with refused(LEDGER_MISMATCH, MARKER_FILE):
        adapter.state_digest()
    assert tuple(adapter._pieces) == buffered


@pytest.mark.parametrize("damage", ["removed", "one letter"])
def test_a_marker_damaged_after_a_question_invalidates_close(
    damage, tiny_dir, tmp_path, opened_table
):
    harness = harness_of(tiny_dir, tmp_path)
    with harness.session() as client:
        client.ok("experience_add", pieces(1, 2))
        client.ok("end_feed")
        ask(client, "a", "gen")
        marker = tmp_path / "runs/r1" / MARKER_FILE
        _damage_marker(marker, damage)
        client.ok("shutdown")

    ended = done(tmp_path)
    assert ended["status"] == "INVALID", ended
    assert "LEDGER_MISMATCH" in ended["reason"]


@pytest.mark.parametrize("damage", ["removed", "one letter"])
def test_a_marker_damaged_before_suspend_prevents_suspension(
    damage, tiny_dir, tmp_path, opened_table
):
    harness = harness_of(tiny_dir, tmp_path, on_shutdown="suspend")
    with harness.session() as client:
        client.ok("experience_add", pieces(1, 2))
        client.ok("end_feed")
        client.ok("save", {"snapshot": "saved"})
        marker = tmp_path / "runs/r1" / MARKER_FILE
        _damage_marker(marker, damage)
        client.ok("shutdown")

    terminal = events(tmp_path)[-1]["event"]
    done_path = tmp_path / "runs/r1" / "DONE"
    ended = done(tmp_path) if done_path.exists() else None
    actual = (terminal, None if ended is None else ended["status"])
    assert terminal == "end", actual
    assert ended is not None and ended["status"] == "INVALID", actual
    assert "LEDGER_MISMATCH" in ended["reason"], ended


def test_a_broken_marker_rejects_ask_as_internal_and_invalidates_close(
    tiny_dir, tmp_path, opened_table
):
    harness = harness_of(tiny_dir, tmp_path)
    with harness.session() as client:
        client.ok("experience_add", pieces(1, 2))
        client.ok("end_feed")
        marker = tmp_path / "runs/r1" / MARKER_FILE
        marker.unlink()

        response = client.send(
            "ask", {"item_id": "a", "question": QUESTION, "mode": "gen"}
        )
        ask_code = None if response.error is None else response.error.code

        adapter = harness.adapters[0]
        close_digest_calls = []
        state_digest = adapter.state_digest

        def trace_state_digest():
            close_digest_calls.append("state_digest")
            return state_digest()

        adapter.state_digest = trace_state_digest
        client.ok("shutdown")
        close_calls = tuple(close_digest_calls)

    ended = done(tmp_path)
    try:
        adapter.state_digest()
    except ContractError as error:
        direct_code = error.code
    else:
        direct_code = None
    actual = (ask_code, close_calls, direct_code, ended["status"], ended["reason"])
    assert ask_code == INTERNAL, actual
    assert close_calls == ("state_digest",), actual
    assert direct_code == LEDGER_MISMATCH, actual
    assert ended["status"] == "INVALID", actual
    assert "LEDGER_MISMATCH" in ended["reason"], actual


# --- 중단하고 잇는 run ------------------------------------------------------------------------


def _suspended(model_dir, root, *numbers) -> Path:
    """조각을 넣고 중단한 run의 폴더."""
    with harness_of(model_dir, root, "suspend").session() as client:
        run = root / "runs/r1"
        assert (run / "manifest.json").exists() and not (run / "placeholder.json").exists()
        if numbers:
            client.ok("experience_add", pieces(*numbers))
            assert (run / "placeholder.json").read_bytes() == marker_bytes(GROUP, ARM)
        client.ok("shutdown")
    assert events(root)[-1]["event"] == "suspend"
    return run


def test_the_marker_stays_the_same_until_the_run_is_closed(tiny_dir, tmp_path, opened_table):  # noqa: F811
    run = _suspended(tiny_dir, tmp_path, 1, 2)
    first = (run / "placeholder.json").read_bytes()
    assert read_marker(run) == expected_marker()
    with harness_of(tiny_dir, tmp_path).session() as client:
        client.ok("restore")
        client.ok("end_feed")
        assert ask(client, "a", "gen")["response_kind"] == "unavailable"
        client.ok("shutdown")
    assert (run / "placeholder.json").read_bytes() == first
    end = done(tmp_path)
    assert end["status"] == "OK", end
    assert "placeholder.json" in end["outputs"]
    assert not (run / "model_records.jsonl").exists()


def test_a_run_suspended_without_a_piece_has_the_marker(tiny_dir, tmp_path, opened_table):  # noqa: F811
    run = _suspended(tiny_dir, tmp_path)
    assert read_marker(run) == expected_marker()
    assert not (run / "model_records.jsonl").exists()


@pytest.mark.parametrize("damage", ["removed", "one letter"])
def test_a_resumed_run_needs_the_marker_it_had(damage, tiny_dir, tmp_path, opened_table):  # noqa: F811
    run = _suspended(tiny_dir, tmp_path, 1)
    marker = run / "placeholder.json"
    if damage == "removed":
        marker.unlink()
    else:
        data = marker.read_bytes()
        marker.write_bytes(data.replace(b"placeholder/v0", b"placeholder/v1"))
        assert marker.read_bytes() != data
    before = tree(run)
    with pytest.raises(AssertionError, match=LEDGER_MISMATCH):
        with harness_of(tiny_dir, tmp_path).session():
            pass
    assert tree(run) == before
    assert "model_records.jsonl" not in before


# --- 잘못 열기 -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "wrong", [("hope", "hope"), ("transformer", "base"), ("melete", "mel-nosleep")],
)
def test_another_group_or_arm_is_not_opened(wrong, tmp_path, backend):
    adapter = MeleteAdapter()
    with refused(BAD_REQUEST, "placeholder"):
        adapter.open_session(spec_of(*wrong, tmp_path), backend, Meter())


# --- import ------------------------------------------------------------------------------


def test_the_melete_module_does_not_load_a_heavy_library():
    program = (
        "import sys, fcl.model.groups.melete\n"
        "print([name for name in ('torch', 'transformers', 'numpy') if name in sys.modules])"
    )
    result = subprocess.run(
        [sys.executable, "-c", program], cwd=ROOT, capture_output=True, text=True, timeout=120,
        check=True,
    )  # fmt: skip
    assert result.stdout.strip() == "[]"

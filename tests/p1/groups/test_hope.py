"""hope-nosleep의 쓰기와 읽기를 무작위 초기화 소형 CPU 모델에서 견준다."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
import torch

from fcl.bench.arms.adapter import TransformerAdapter
from fcl.contracts import registry
from fcl.contracts.adapter import BackendSpec, Capabilities, LowRankDelta, SessionSpec, SourcePiece
from fcl.contracts.canon import sha256_hex
from fcl.contracts.errors import (
    ARM_NOT_AVAILABLE,
    BAD_REQUEST,
    FormatError,
    INTERNAL,
    LEDGER_MISMATCH,
    UNSUPPORTED_OP,
)
from fcl.contracts.files import Question
from fcl.model.contracts.arms import check_manifest
from fcl.model.fast.attach import attach
from fcl.model.fast.write import write_steps
from fcl.model.groups.fast import PROVISIONAL
from fcl.model.groups.hope import HopeAdapter
from fcl.runtime.backend.loader import open_backend
from fcl.runtime.config import RunConfig
from fcl.runtime.manifest import read_manifest
from tests.contract.conformance import (
    OPTIONS, QUESTION, Harness, Subject, _register, ask, assert_ended_ok,
)
from tests.contract.test_adapter_conformance import TINY, tiny_dir  # noqa: F401
from tests.p0.runtime_doubles import done, events, lines, metrics, piece, running
from tests.p1.contract.test_clocks import refused
from tests.p1.groups.test_fast import _state_report

MODES = ("gen", "choice-gen", "choice-pmi")
TEXTS = (
    "Mina left a blue lamp on the shelf.",
    "Ivo moved the crate into the hall.",
    "Ada counted four white shells by the pier.",
    "Oren placed a note under the gate.",
)
PIECES = tuple(piece(index, text) for index, text in enumerate(TEXTS, 1))
RULE = replace(PROVISIONAL, a0_seed=37, eta=3.0)
ANSWER_FIELDS = ("raw_text", "retry_texts", "answer_line", "logprobs_by_option")


class Meter:
    """실제 backend와 어댑터가 보낸 계량 행을 모은다."""

    def __init__(self):
        self.calls = []
        self.writes = []

    def call(self, kind, **values):
        self.calls.append((kind, values))

    def write_step(self, kind, *, steps):
        self.writes.append((kind, steps))


def backend_for(model_dir):
    meter = Meter()
    spec = BackendSpec(TINY.removeprefix("local:"), None, "cpu", "float32", 2048)
    return open_backend(spec, meter, model_dir=model_dir), meter


def spec_for(root, group="hope", arm="hope-nosleep", checkpoint=None):
    return SessionSpec(
        group, TINY, arm, str(root / "state"), str(root / "run"), "cpu", "float32", 2048, {}, {},
        checkpoint=checkpoint,
    )  # fmt: skip


def hope_run(model_dir, root, *, rule=RULE, on_shutdown="close"):
    subject = Subject(lambda: HopeAdapter(rule), "hope-nosleep", str(model_dir), TINY, group="hope")
    return Harness(subject, root, RunConfig(model_dir=str(model_dir), on_shutdown=on_shutdown))


@pytest.fixture
def opened_hope(monkeypatch):
    monkeypatch.setitem(registry.ARMS["hope"], "hope-nosleep", None)


@pytest.mark.parametrize(
    ("group", "arm", "checkpoint", "code", "words"),
    [
        ("hope", "hope", None, ARM_NOT_AVAILABLE, "hope"),
        ("melete", "mel-full", None, BAD_REQUEST, "group"),
        ("transformer", "base", None, BAD_REQUEST, "group"),
        ("hope", "unknown", None, BAD_REQUEST, "arm"),
        ("hope", "hope-nosleep", "checkpoint", BAD_REQUEST, "checkpoint"),
    ],
    ids=["sleep-arm", "melete", "transformer", "unknown-arm", "checkpoint"],
)
def test_open_rejects_other_groups_arms_and_checkpoints(
    tiny_dir, tmp_path, group, arm, checkpoint, code, words  # noqa: F811
):
    backend, meter = backend_for(tiny_dir)
    with refused(code, words):
        HopeAdapter().open_session(spec_for(tmp_path, group, arm, checkpoint), backend, meter)
    assert meter.calls == meter.writes == []
    assert list(tmp_path.iterdir()) == []


def test_the_sleep_arm_is_refused_even_if_registered(tiny_dir, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setitem(registry.ARMS["hope"], "hope", None)
    harness = hope_run(tiny_dir, tmp_path)
    groups = {"hope": "fcl.model.groups.hope:HopeAdapter"}
    with running(groups=groups, config=harness.config, open_backend=open_backend) as client:
        assert client.refused("session_start", {**harness.payload(), "arm": "hope"}) == (
            ARM_NOT_AVAILABLE
        )
    assert not (tmp_path / "runs/r1/manifest.json").exists()


@pytest.mark.parametrize(
    ("field", "invalid"),
    [("a0_rule", 1), ("a0_seed", -1), ("eta", True)],
)
@pytest.mark.parametrize("missing", [False, True], ids=["invalid", "unset"])
def test_open_checks_incomplete_and_invalid_start_fields(
    tiny_dir, tmp_path, field, invalid, missing  # noqa: F811
):
    backend, meter = backend_for(tiny_dir)
    rule = replace(RULE)
    # WriteRule 생성의 검사와 별개로, 세션이 봉인할 설정의 검사도 거친다.
    object.__setattr__(rule, field, None if missing else invalid)
    with refused(BAD_REQUEST, field):
        HopeAdapter(rule).open_session(spec_for(tmp_path), backend, meter)
    assert meter.calls == meter.writes == []


@pytest.mark.parametrize(
    ("field", "invalid"),
    [
        ("a0_rule", "not-an-algorithm"),
        ("eta", 0),
        ("eta", -1.0),
        ("k_w", 6),
        ("write_clip", 0),
        ("augment_stage", "bad"),
    ],
    ids=["a0-rule", "eta-zero", "eta-negative", "k-w-high", "clip-zero", "augment-stage"],
)
def test_direct_open_and_harness_reject_constructor_bypassed_write_rule(
    tiny_dir, tmp_path, opened_hope, field, invalid  # noqa: F811
):
    backend, meter = backend_for(tiny_dir)
    forwards = []
    backend._model.model.layers[0].register_forward_hook(lambda *_: forwards.append(1))
    rule = replace(RULE)
    object.__setattr__(rule, field, invalid)

    with pytest.raises(FormatError, match=f"^{BAD_REQUEST}:") as caught:
        HopeAdapter(rule).open_session(spec_for(tmp_path), backend, meter)
    assert field in caught.value.message

    assert forwards == []
    assert meter.calls == meter.writes == []
    assert list(tmp_path.iterdir()) == []

    run = hope_run(tiny_dir, tmp_path, rule=rule)
    groups = {"hope": _register(run._make)}

    with running(groups=groups, config=run.config, open_backend=run._open) as client:
        assert client.refused("session_start", run.payload()) == BAD_REQUEST

    assert run.forwards == []
    assert not (tmp_path / "runs/r1/manifest.json").exists()
    assert not (tmp_path / "runs/r1/DONE").exists()


def test_direct_open_rejects_non_write_rule_after_constructor_bypass(tiny_dir, tmp_path):
    backend, meter = backend_for(tiny_dir)
    forwards = []
    backend._model.model.layers[0].register_forward_hook(lambda *_: forwards.append(1))
    adapter = HopeAdapter()
    object.__setattr__(adapter, "_rule", object())

    with pytest.raises(FormatError, match=f"^{BAD_REQUEST}:") as caught:
        adapter.open_session(spec_for(tmp_path), backend, meter)
    assert "WriteRule" in caught.value.message
    assert forwards == []
    assert meter.calls == meter.writes == []
    assert list(tmp_path.iterdir()) == []


def test_only_reopening_the_feed_is_supported():
    adapter = HopeAdapter()
    assert adapter.capabilities() == Capabilities(reopen_feed=True)
    methods = (adapter.sleep, lambda: adapter.store("ls"),
               lambda: adapter.fork_probe([Question("q1", QUESTION)], "gen"), adapter.diff)
    for method in methods:
        with refused(UNSUPPORTED_OP):
            method()


# --- 설정 --------------------------------------------------------------------------------

COMMON = {
    "prompt_template_sha256", "chat_template_applied", "max_new_tokens", "stop_rule", "retry_limit",
    "answer_reserve_tokens", "pmi_prior_context", "pmi_option_prefix",
}
DEFINITION = {
    "name", "group", "fast_branch", "fast_rank", "writes", "judge", "rollback", "verify_candidates",
    "store", "sleep", "ask_back", "steps", "definition_sha256",
}
WRITING = {
    "a0_rule", "a0_seed", "eta", "k_w", "write_clip", "augment_stage", "repro_tag",
    "ol1_checkpoint_id", "ol1_checkpoint_sha256",
}


def _base_reader(root, backend, meter):
    base = TransformerAdapter()
    base.open_session(spec_for(root, "transformer", "base"), backend, meter)
    return base


def test_manifest_matches_base_in_the_common_settings(tiny_dir, tmp_path):  # noqa: F811
    backend, meter = backend_for(tiny_dir)
    base = _base_reader(tmp_path, backend, meter).arm_manifest()
    adapter = HopeAdapter(RULE)
    adapter.open_session(spec_for(tmp_path), backend, meter)
    manifest = adapter.arm_manifest()
    assert manifest.keys() == COMMON | DEFINITION | WRITING
    assert len(manifest) == 30
    assert check_manifest(manifest) == ()
    assert base.keys() - {"arm", "context"} == COMMON
    for field in COMMON:
        assert manifest[field] == base[field], field
    assert manifest["ol1_checkpoint_id"] is manifest["ol1_checkpoint_sha256"] is None
    assert manifest["a0_rule"] == "normal-std-inv-sqrt-in" and manifest["augment_stage"] == "none"
    assert manifest["a0_seed"] == 37 and manifest["eta"] == 3.0
    assert manifest["k_w"] == 3 and manifest["write_clip"] == 1.0
    assert meter.calls == meter.writes == []


def test_write_settings_change_the_sealed_manifest_hash(tiny_dir, tmp_path, opened_hope):  # noqa: F811
    variants = {
        "seed": RULE,
        "a0_seed": replace(RULE, a0_seed=91),
        "eta": replace(RULE, eta=0.5),
        "k_w": replace(RULE, k_w=1),
        "write_clip": replace(RULE, write_clip=0.5),
    }
    hashes = {}
    for name, rule in variants.items():
        root = tmp_path / name
        run = hope_run(tiny_dir, root, rule=rule)
        with run.session() as client:
            manifest = run.adapters[0].arm_manifest()
            sealed = read_manifest(root / "runs/r1")["execution"]["arm_manifest_sha256"]
            assert sealed == client.started["arm_manifest_sha256"]
            hashes[name] = sealed
            cms = "2" if name == "k_w" else "1(반복 적용)"
            assert manifest["repro_tag"] == (
                f"Hope-Attention형{{NMM:0, CMS:{cms}, SM:0}} + Sleep[없음]{{KS:0, DR:0}} "
                f"/ base=fcl-tests/random-init-tiny@{'0' * 40} "
                "/ fn=exact / grad=없음 / code=own / scale=0"
            )
            client.ok("end_feed")
            ask(client, "gen1", "gen")
            client.ok("shutdown")
        assert_ended_ok(root)
    assert len(set(hashes.values())) == 5, hashes


def test_equivalent_large_write_clip_numbers_keep_the_same_first_write(
    tiny_dir, tmp_path, opened_hope  # noqa: F811
):
    results = {}
    for name, write_clip in (("int", 10**20), ("float", 1e20)):
        root = tmp_path / name
        rule = replace(PROVISIONAL, write_clip=write_clip)
        run = hope_run(tiny_dir, root, rule=rule)
        with run.session() as client:
            manifest_value = run.adapters[0].arm_manifest()["write_clip"]
            assert manifest_value == write_clip
            assert type(manifest_value) is type(write_clip)
            sealed = read_manifest(root / "runs/r1")["execution"]["arm_manifest_sha256"]
            assert sealed == client.started["arm_manifest_sha256"]
            assert client.ok("experience_add", {"pieces": [PIECES[0]]})["pieces"]
            first_write_digest = client.digest()
            feed_forwards = run.forwards.copy()
            client.ok("end_feed")
            ask(client, "q1", "gen")
            client.ok("shutdown")

        assert_ended_ok(root)
        [call, write] = _trained_rows(root)
        assert call["row_type"] == "call" and write["row_type"] == "write"
        assert call["n_forward"] == call["n_backward"] == write["steps"] == 3
        assert feed_forwards == [1, 1, 1]
        results[name] = (
            sealed, first_write_digest, feed_forwards, call["n_forward"], call["n_backward"],
            write["steps"],
        )

    assert results["int"] == results["float"]


def test_open_copies_a_valid_write_rule_for_later_writes(tiny_dir, tmp_path):  # noqa: F811
    original = replace(RULE)
    backend, meter = backend_for(tiny_dir)
    changed = HopeAdapter(original)
    changed.open_session(spec_for(tmp_path / "changed"), backend, meter)
    object.__setattr__(original, "eta", 0.5)
    changed.feed_piece(SourcePiece.from_payload(PIECES[0]))

    reference_backend, reference_meter = backend_for(tiny_dir)
    reference = HopeAdapter(replace(RULE))
    reference.open_session(spec_for(tmp_path / "reference"), reference_backend, reference_meter)
    reference.feed_piece(SourcePiece.from_payload(PIECES[0]))

    assert changed.state_digest() == reference.state_digest()


# --- 조각을 쓰고 질문에 답한다 --------------------------------------------------------------


def _answer_bits(record):
    fields = {name: record.get(name) for name in ANSWER_FIELDS}
    return json.dumps(fields, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8")


def _question(mode):
    return Question("q1", QUESTION, None if mode == "gen" else tuple(OPTIONS))


def _direct_answers(model_dir, root, mode):
    """따로 연 backend에 확인 실험의 쓰기를 직접 적용한다."""
    backend, meter = backend_for(model_dir)
    base = _base_reader(root, backend, meter)
    question = _question(mode)
    answers = {0: _answer_bits(base.ask(question, mode).to_record())}
    state, counts = None, []
    for index, text in enumerate(TEXTS, 1):
        ids = backend.encode(text, template=False)
        counts.append(len(ids))
        with backend.autograd("train") as model, attach(model, init_seed=37) as attached:
            start = attached.state if state is None else state
            state, record = write_steps(model, attached, start, ids, 3, 3.0, clip_norm=1.0)
        assert not record.diverged
        if index >= 3:
            backend.attach_delta("direct", LowRankDelta(state))
            try:
                answers[index] = _answer_bits(base.ask(question, mode).to_record())
            finally:
                backend.detach_delta("direct")
    return answers, counts


def _trained_rows(root):
    return [row for row in metrics(root) if row.get("call_kind") == "train"]


@pytest.mark.parametrize("mode", MODES)
def test_answers_use_the_current_written_branch(tiny_dir, tmp_path, opened_hope, mode):  # noqa: F811
    direct, counts = _direct_answers(tiny_dir, tmp_path, mode)
    assert len(set(direct.values())) == 3, "the three direct answers must be distinguishable"
    with hope_run(tiny_dir, tmp_path).session() as client:
        first = client.ok("experience_add", {"pieces": list(PIECES[:3])})
        assert first["state_size"]["state_bytes"] == 6144
        client.ok("end_feed")
        wrote_three = _answer_bits(ask(client, "q1", mode)) == direct[3]
        assert wrote_three, "the answer with three pieces must match the direct branch"

        last = client.ok("experience_add", {"pieces": [PIECES[3]], "reopen": True})
        client.ok("end_feed")
        wrote_four = _answer_bits(ask(client, "q2", mode)) == direct[4]
        assert wrote_four, "the answer after reopening must use the updated branch"

        for index, source in enumerate([*first["pieces"], *last["pieces"]]):
            request = {"root_id": source["root_id"], "reopen": True}
            result = client.ok("source_retract", request)
            assert result["pieces"] == 3 - index
        assert result["state_size"]["state_bytes"] == 0
        client.ok("end_feed")
        empty = _answer_bits(ask(client, "q3", mode)) == direct[0]
        assert empty, "after retracting all pieces the answer must match base"
        client.ok("shutdown")
    assert_ended_ok(tmp_path)

    rows = _trained_rows(tmp_path)
    assert len(rows) == 2 * (4 + 3 + 2 + 1)
    for index, count in enumerate(counts):
        call, write = rows[2 * index:2 * index + 2]
        assert call["row_type"] == "call" and write["row_type"] == "write"
        assert call["n_forward"] == call["n_backward"] == write["steps"] == 3
        assert call["tokens_in_logical"] == 3 * count and call["tokens_out"] == 0
        assert call["tflop_est"] > 0


@pytest.mark.parametrize("mode", MODES)
def test_the_first_request_uses_the_base_prompt(tiny_dir, tmp_path, opened_hope, mode):  # noqa: F811
    roots = {arm: tmp_path / arm for arm in ("base", "ctx-full", "hope-nosleep")}
    subjects = {
        arm: Harness(Subject(TransformerAdapter, arm, str(tiny_dir), TINY), roots[arm])
        for arm in ("base", "ctx-full")
    }
    subjects["hope-nosleep"] = hope_run(tiny_dir, roots["hope-nosleep"])
    first = {}
    for arm, run in subjects.items():
        with run.session() as client:
            client.ok("experience_add", {"pieces": list(PIECES[:3])})
            client.ok("end_feed")
            ask(client, "q1", mode)
            client.ok("shutdown")
        assert_ended_ok(roots[arm])
        output = roots[arm] / "runs/r1/outputs/calls.jsonl"
        first[arm] = next(row["prompt_sha256"] for row in lines(output)
                          if row["item_or_piece_id"] == "q1")
    assert first["hope-nosleep"] == first["base"] != first["ctx-full"]
    run_dir = roots["hope-nosleep"] / "runs/r1"
    for path in (run_dir / "events.jsonl", *(run_dir / "outputs").iterdir()):
        data = path.read_bytes()
        for index, text in enumerate(TEXTS[:3], 1):
            assert text.encode() not in data, (path.name, index)


def test_a_failed_question_detaches_the_branch(tiny_dir, tmp_path):  # noqa: F811
    backend, meter = backend_for(tiny_dir)
    adapter = HopeAdapter(RULE)
    adapter.open_session(spec_for(tmp_path), backend, meter)
    adapter.feed_piece(SourcePiece.from_payload(PIECES[0]))
    adapter.end_feed()
    question = _question("choice-pmi")
    before = _answer_bits(adapter.ask(question, "choice-pmi").to_record())
    with refused(BAD_REQUEST, "readout mode"):
        adapter.ask(question, "unknown")
    with refused(BAD_REQUEST, "no delta", "fast"):
        backend.detach_delta("fast")
    same_answer = _answer_bits(adapter.ask(question, "choice-pmi").to_record()) == before
    assert same_answer


def test_divergence_breaks_the_run_and_keeps_only_the_completed_work(
    tiny_dir, tmp_path, opened_hope  # noqa: F811
):
    run = hope_run(tiny_dir, tmp_path, rule=replace(RULE, eta=10**39))
    with run.session() as client:
        response = client.send("experience_add", {"pieces": [PIECES[0]]})
        assert response.error is not None
        assert response.error.code == INTERNAL and "diverged at step 1" in response.error.message
        assert TEXTS[0] not in response.error.message
        assert client.refused("ask", {"item_id": "q1", "question": QUESTION, "mode": "gen"}) == INTERNAL
        assert run.adapters[0]._state.branch is None
        client.ok("shutdown")
    assert done(tmp_path)["status"] == "INVALID"
    call, write = _trained_rows(tmp_path)
    assert call["row_type"] == "call" and call["n_forward"] == call["n_backward"] == 1
    assert write["row_type"] == "write" and write["steps"] == 1
    assert [row["segment"] for row in metrics(tmp_path) if row["row_type"] == "state"] == ["prep"]


# --- 중단하고 새 프로세스에서 잇는다 ---------------------------------------------------------


def _suspend(model_dir, root):
    run = hope_run(model_dir, root, on_shutdown="suspend")
    with run.session() as client:
        client.ok("experience_add", {"pieces": list(PIECES[:2])})
        state = _state_report(run.adapters[0]._state)
        client.ok("shutdown")
    suspended = events(root)[-1]
    assert suspended["event"] == "suspend"
    assert not (root / "runs/r1/DONE").exists()
    return suspended["state_digest"], state


def _finish(run, *, resume):
    with run.session() as client:
        adapter = run.adapters[0]
        restored = None
        if resume:
            digest = client.ok("restore")["state_digest"]
            restored = {"digest": digest, "state": _state_report(adapter._state)}
        client.ok("experience_add", {"pieces": list(PIECES[2:] if resume else PIECES)})
        digest = client.ok("end_feed")["state_digest"]
        answers = {mode: sha256_hex(_answer_bits(ask(client, f"q-{mode}", mode))) for mode in MODES}
        state = _state_report(adapter._state)
        client.ok("shutdown")
    assert_ended_ok(run.root)
    return {"restored": restored, "digest": digest, "state": state, "answers": answers}


def test_resuming_in_a_new_process_preserves_the_branch_counts_and_answers(
    tiny_dir, tmp_path, opened_hope  # noqa: F811
):
    root = tmp_path / "resumed"
    digest, state = _suspend(tiny_dir, root)
    uninterrupted = _finish(hope_run(tiny_dir, tmp_path / "uninterrupted"), resume=False)
    command = [sys.executable, "-m", "tests.p1.groups.test_hope", str(tiny_dir), str(root),
               str(torch.get_num_threads())]
    child = subprocess.run(command, capture_output=True, text=True, timeout=120, check=True)
    resumed = json.loads(child.stdout)
    pid = resumed.pop("pid")
    assert pid != os.getpid() and events(root, "resume")[0]["pid"] == pid
    assert events(root, "start")[0]["pid"] == os.getpid()
    feed_clocks = {row["clock_id"] for row in metrics(root) if row["segment"] == "feed"}
    assert len(feed_clocks) == 2
    assert resumed.pop("restored") == {"digest": digest, "state": state}
    assert uninterrupted.pop("restored") is None
    assert resumed == uninterrupted
    assert resumed["state"]["updates"] == 12 and resumed["state"]["fed"] is True


@pytest.mark.parametrize("name", ["fast_state.json", "branch.safetensors"])
def test_a_byte_changed_in_a_suspended_snapshot_is_refused(tiny_dir, tmp_path, opened_hope, name):  # noqa: F811
    _suspend(tiny_dir, tmp_path)
    (path,) = (tmp_path / "state").rglob(name)
    path.chmod(path.stat().st_mode | 0o200)
    data = path.read_bytes()
    path.write_bytes(bytes([data[0] ^ 1]) + data[1:])
    run = hope_run(tiny_dir, tmp_path)
    with running(config=run.config, open_backend=open_backend,
                 groups={"hope": "fcl.model.groups.hope:HopeAdapter"}) as client:
        assert client.refused("session_start", run.payload()) == LEDGER_MISMATCH
    assert events(tmp_path)[-1]["event"] == "suspend"
    assert not (tmp_path / "runs/r1/DONE").exists()


if __name__ == "__main__":
    model_dir, root, threads = sys.argv[1:]
    torch.set_num_threads(int(threads))
    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(registry.ARMS["hope"], "hope-nosleep", None)
        report = _finish(hope_run(Path(model_dir), Path(root)), resume=True)
    print(json.dumps({"pid": os.getpid(), **report}))

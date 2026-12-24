"""run의 읽기 방식을 봉인한다: 설정, manifest, 다른 방식의 거부, 이어하기.

모두 시험용 어댑터와 backend(이름에 Double)로 돈다. 모델이 없으므로 통과는 「arm이 돈다」는
증거가 아니다.
"""

from __future__ import annotations

import hashlib
import json

import pytest

from fcl.contracts.errors import BAD_REQUEST, FEED_NOT_CLOSED, ContractError
from fcl.contracts.vocab import HOLD_ANSWER, READOUT_MODES
from fcl.runtime.config import RunConfig, read_config
from fcl.runtime.manifest import read_manifest
from tests.p0.runtime_doubles import (
    OpenBackendDouble,
    done,
    events,
    metrics,
    question,
    running,
    start_payload,
    world_config,
)

OPTIONS = ["glowed", "froze", "sank", "rang", HOLD_ANSWER]


def asked(item_id, mode):
    """그 방식의 `ask`."""
    return {**question(item_id), "mode": mode, **({} if mode == "gen" else {"options": OPTIONS})}


def in_batch(item_id, mode):
    return {
        "questions": [{n: v for n, v in asked(item_id, mode).items() if n != "mode"}],
        "mode": mode,
    }


def contents(folder):
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def test_the_config_takes_one_of_the_three_modes(tmp_path):
    assert RunConfig().readout_mode is None
    for mode in READOUT_MODES:
        path = tmp_path / "config.json"
        path.write_text(json.dumps({"readout_mode": mode}))
        assert read_config(path).readout_mode == mode
    for wrong in ("choice", "GEN", "", None, ["gen"]):
        with pytest.raises(ContractError, match=BAD_REQUEST):
            RunConfig.from_record({"readout_mode": wrong})


@pytest.mark.parametrize("mode", READOUT_MODES)
def test_the_mode_is_in_the_sealed_manifest(tmp_path, mode):
    with running(config=world_config(1, readout_mode=mode)) as client:
        client.ok("session_start", start_payload(tmp_path))
    path = tmp_path / "runs/r1/manifest.json"
    assert read_manifest(path.parent)["execution"]["readout_mode"] == mode
    (start,) = events(tmp_path, "start")
    assert hashlib.sha256(path.read_bytes()).hexdigest() == start["manifest_sha256"]


def test_a_run_without_a_sealed_mode_takes_every_mode(tmp_path):
    with running(config=world_config(1)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        for number, mode in enumerate(READOUT_MODES):
            client.ok("ask", asked(f"i{number}", mode))
            client.ok("task_batch", in_batch(f"j{number}", mode))
        client.ok("shutdown")
    assert "readout_mode" not in read_manifest(tmp_path / "runs/r1")["execution"]
    assert done(tmp_path)["status"] == "OK"


@pytest.mark.parametrize("sealed, other", [
    (sealed, other) for sealed in READOUT_MODES for other in READOUT_MODES if sealed != other
])  # fmt: skip
def test_another_mode_is_refused_and_changes_nothing(tmp_path, sealed, other):
    opener = OpenBackendDouble()
    with running(config=world_config(1, readout_mode=sealed), open_backend=opener) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        assert client.refused("ask", asked("i1", other)) == FEED_NOT_CLOSED
        client.ok("end_feed")

        def seen():
            run = tmp_path / "runs/r1"
            return (
                client.digest(),
                len(metrics(tmp_path)),
                (run / "outputs/predictions.jsonl").read_bytes(),
                (run / "events.jsonl").read_bytes(),
                opener.backends[0].forwards,
            )

        for _ in ("before the first question", "after it"):
            before = seen()
            assert client.refused("ask", asked("i1", other)) == BAD_REQUEST
            assert client.refused("task_batch", in_batch("i1", other)) == BAD_REQUEST
            assert seen() == before
            client.ok("ask", asked("i1", sealed))
        client.ok("task_batch", in_batch("i2", sealed))
        client.ok("shutdown")
    assert done(tmp_path)["status"] == "OK"


@pytest.mark.parametrize(
    "sealed, now",
    [("gen", "choice-pmi"), ("choice-gen", "choice-pmi"), ("gen", None), (None, "gen")],
)
def test_a_run_goes_on_only_in_its_own_mode(tmp_path, sealed, now):
    def config(mode, **changes):
        return world_config(1, **({} if mode is None else {"readout_mode": mode}), **changes)

    own = sealed or "gen"
    with running(config=config(sealed, on_shutdown="suspend")) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.feed(1)
        client.ok("end_feed")
        client.ok("ask", asked("i1", own))
        client.ok("shutdown")
    before = contents(tmp_path)
    with running(config=config(now)) as client:
        error = client.send("session_start", start_payload(tmp_path)).error
    assert error.code == BAD_REQUEST and "execution.readout_mode" in error.message
    assert contents(tmp_path) == before
    with running(config=config(sealed)) as client:
        client.ok("session_start", start_payload(tmp_path))
        client.ok("restore")
        client.ok("end_feed")
        if sealed is not None:
            other = next(mode for mode in READOUT_MODES if mode != sealed)
            assert client.refused("ask", asked("i2", other)) == BAD_REQUEST
        client.ok("ask", asked("i2", own))
        client.ok("shutdown")
    assert done(tmp_path)["status"] == "OK"

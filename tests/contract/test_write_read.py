"""쓰는 함수와 읽는 함수가 같은 수를 받는다. 거부할 수는 파일에 손대기 전에 거부한다."""

from __future__ import annotations

from pathlib import Path

import pytest

import fcl.contracts
from fcl.contracts import canon, files, ledger, scoring
from fcl.contracts.errors import FormatError
from tests.contract import mini_worlds

LONG = 10**23  # 정수로는 쓸 수 있고 실수 1e23으로는 쓸 수 없다
MANIFEST_FIELDS = ("world_id", "generator_version", "seed", "split", "tokenizer", "seal")


def _state(path: Path) -> bytes | None:
    return path.read_bytes() if path.exists() else None


def _refused_without_touching(path: Path, write) -> None:
    before = _state(path)
    with pytest.raises(FormatError):
        write()
    assert _state(path) == before


@pytest.mark.parametrize("existing", [True, False], ids=["existing", "new"])
def test_the_world_manifest_parameters(tmp_path, existing):
    mini_worlds.write_ex_f1(tmp_path)
    path = tmp_path / files.WORLD_MANIFEST_NAME
    manifest = files.read_world_manifest(tmp_path)
    fields = {name: manifest[name] for name in MANIFEST_FIELDS}
    if not existing:
        path.unlink()

    def write(value):
        return files.write_world_manifest(tmp_path, parameters={"p": [value]}, **fields)

    for value in (1e23, -1e23, 1e30, float(2**60)):
        _refused_without_touching(path, lambda value=value: write(value))
    write(LONG)
    assert files.read_world_manifest(tmp_path)["parameters"] == {"p": [LONG]}
    assert files.validate_world_dir(tmp_path) == []


def _prediction(score) -> scoring.Prediction:
    logprobs = tuple(
        {"option_index": index, "ll_cond_sum": score, "ll_prior_sum": -1.5, "n_tokens": 1}
        for index in range(5)
    )
    return scoring.Prediction("q1", "in", "froze", (), "answer", logprobs, None)


@pytest.mark.parametrize("existing", [True, False], ids=["existing", "new"])
def test_the_candidate_scores_of_predictions(tmp_path, existing):
    path = tmp_path / "predictions.jsonl"
    if existing:
        scoring.write_predictions(path, [_prediction(-2.0)])
    for value in (-1e23, -1e30, -float(2**60)):
        _refused_without_touching(
            path, lambda value=value: scoring.write_predictions(path, [_prediction(value)])
        )
    scoring.write_predictions(path, [_prediction(-LONG)])
    assert scoring.read_predictions(path) == [_prediction(-LONG)]


def _store_row(**changes) -> dict:
    return {
        "row_type": "store", "run_id": "r1", "segment": "feed", "segment_seq": 1,
        "clock_id": "c1", "source": "resident", "target": "lowered", "moved_bytes": 1,
        "wall_ms": 0.5, **changes,
    }  # fmt: skip


@pytest.mark.parametrize("column", ["wall_ms", "moved_bytes"])
def test_the_numbers_of_a_metrics_row(column):
    for value in (1e23, float(2**60)):
        with pytest.raises(FormatError):
            ledger.encode_row(_store_row(**{column: value}))
    row = _store_row(**{column: LONG})
    assert ledger.parse_metrics(ledger.encode_row(row)) == [row]


def _ledger_row(**changes) -> dict:
    row = dict.fromkeys(name for name in ledger.LEDGER_COLUMNS if name != "prev_row_sha256")
    row.update(
        run_id="r1", phase="p0", layer=ledger.LAYERS[0], group="melete", base="m", arm="base",
        world_hash="0" * 64, rendering="obs", status="FAILED",  # 빈 열은 OK인 줄에 둘 수 없다
        manifest_sha256="0" * 64,
    )  # fmt: skip
    return {**row, **changes}


@pytest.mark.parametrize("existing", [True, False], ids=["existing", "new"])
def test_a_ledger_row_with_a_refused_number(tmp_path, existing):
    path = tmp_path / "ledger.tsv"
    if existing:
        ledger.append_ledger_file(path, _ledger_row())
    for value in (1e23, 1e30, float(2**60), -1e23):
        row = _ledger_row(run_id="r2", tflop_total=value)
        _refused_without_touching(path, lambda row=row: ledger.append_ledger_file(path, row))
    ledger.append_ledger_file(path, _ledger_row(run_id="r2", state_bytes_end=LONG))
    rows = ledger.verify_ledger(path.read_bytes())
    assert [row["run_id"] for row in rows] == (["r1", "r2"] if existing else ["r2"])
    assert rows[-1]["state_bytes_end"] == LONG


@pytest.mark.parametrize("existing", [True, False], ids=["existing", "new"])
def test_a_free_form_file_of_a_world(tmp_path, existing):
    path = tmp_path / files.AUDIT_FILE
    if existing:
        files.write_audit(path, {"dropped_items": 0})
    _refused_without_touching(path, lambda: files.write_audit(path, {"n": [float(2**60)]}))
    files.write_audit(path, {"n": [LONG, 10**5000]})
    assert files.read_audit(path) == {"n": [LONG, 10**5000]}


def test_every_contract_file_is_written_through_json_bytes():
    folder = Path(fcl.contracts.__file__).parent
    users = [
        path.name
        for path in sorted(folder.glob("*.py"))
        if "json.dumps" in path.read_text(encoding="utf-8")
        or "json.dump(" in path.read_text(encoding="utf-8")
    ]
    assert users == [Path(canon.__file__).name]

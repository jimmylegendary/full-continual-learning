"""`python -m experiments.p1.spk1.toy_world`: 산출물, 결정론, 세계 hash, 종료 코드."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys

import numpy
import pytest

from experiments.p1.spk1.common import ids, rows
from experiments.p1.spk1.common.codehash import REPO_ROOT
from experiments.p1.spk1.toy_world import __main__ as cli
from experiments.p1.spk1.toy_world import files
from tests.p1 import tiny_model
from tests.p1.test_world_common import CAL, MAIN, WORLDS, encoders, save_tokenizer, world

SIX = ["checks.json", "oracle.jsonl", "pieces.jsonl", "plan.json", "questions.jsonl", "world.json"]
M2001 = "toy1-main-2001"


def tokenizer_arguments(folder) -> list[str]:
    return [part for key in ids.BASES for part in ("--tokenizer", f"{key}={folder}")]


def program(*arguments, hash_seed: str = "0"):
    return subprocess.run(
        [sys.executable, "-m", "experiments.p1.spk1.toy_world", *map(str, arguments)],
        cwd=REPO_ROOT,
        env={**os.environ, "PYTHONHASHSEED": hash_seed, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """세계 셋과 보정 세계를 만든 폴더, 2001만 따로 만든 폴더."""
    base = tmp_path_factory.mktemp("worlds")
    tokenizer = save_tokenizer(base / "tokenizer")
    together, alone = base / "together", base / "alone"
    given = tokenizer_arguments(tokenizer)
    lines = []
    neighbour = alone / "worlds" / MAIN  # 옆에 있는 다른 세계의 깨진 파일은 읽히지 않는다
    neighbour.mkdir(parents=True)
    (neighbour / "world.json").write_text("not json")
    for out, split, seeds, hash_seed in (
        (together, "main", (2000, 2001, 2002), "1"),
        (together, "cal", (1000,), "2"),
        (alone, "main", (2001,), "3"),
    ):
        result = program(
            "generate", "--split", split, "--seeds", *seeds, *given, "--out", out,
            hash_seed=hash_seed,
        )  # fmt: skip
        assert result.returncode == 0, result.stderr
        lines += [json.loads(line) for line in result.stdout.splitlines()]
    return {"base": base, "tokenizer": tokenizer, "together": together, "alone": alone,
            "lines": lines}  # fmt: skip


def test_the_folder_of_a_world(made):
    for world_id, line in zip(WORLDS, made["lines"]):
        folder = made["together"] / "worlds" / world_id
        assert sorted(p.name for p in folder.iterdir()) == SIX
        assert line["world_id"] == world_id and line["runnable"] and line["failed"] == []
        assert line["files"] == {
            name: hashlib.sha256((folder / name).read_bytes()).hexdigest() for name in SIX
        }
        pairs = [[name, line["files"][name]] for name in SIX]
        text = json.dumps(pairs, separators=(",", ":"))
        assert line["world_sha256"] == hashlib.sha256(text.encode()).hexdigest()
        rows.read_plan(folder / "plan.json")
        for name, kind in files.ROW_FILES.items():
            assert rows.read_rows(folder / name, kind)
        recorded = json.loads((folder / "checks.json").read_text())
        assert recorded["passed"] and recorded["checks"]["CK-9"]["passed"]
        assert set(recorded["checks"]["CK-9"]["rebuilt"]) == set(files.RECORD_FILES)


def test_two_processes_make_the_same_files(made):
    one, other = (made[name] / "worlds" / M2001 for name in ("together", "alone"))
    assert [p.name for p in sorted(one.iterdir())] == [p.name for p in sorted(other.iterdir())]
    for name in SIX:
        assert (one / name).read_bytes() == (other / name).read_bytes(), name
    assert files.world_sha256(one) == files.world_sha256(other) == made["lines"][-1]["world_sha256"]
    # 시험 프로세스가 함수로 만든 것과도 같다(tokenizer의 sha256만 시험이 지어낸 값이다).
    records = files.read_records(one)
    assert records["pieces.jsonl"] == world(M2001)["pieces.jsonl"]
    assert records["questions.jsonl"] == world(M2001)["questions.jsonl"]


def test_world_json_names_the_seeds_and_the_versions(made):
    record = json.loads((made["together"] / "worlds" / M2001 / "world.json").read_text())
    assert record["seeds"] == {
        "world_seed": 2001, "order_seed": 12001, "harness_seed": 22001,
        "bootstrap_seed": 52001, "init_seed": 1,
    }  # fmt: skip
    assert record["numpy"] == numpy.__version__
    digest = hashlib.sha256((made["tokenizer"] / "tokenizer.json").read_bytes()).hexdigest()
    assert record["tokenizers"] == {"s135": digest, "s360": digest}
    assert record["name_lists"]["words.txt"]["source_package"] == "wamerican"
    assert str(made["base"]) not in json.dumps(record)


def test_token_counts_are_summarised(made):
    folder = made["together"] / "worlds" / CAL
    summary = json.loads((folder / "checks.json").read_text())["piece_tokens"]
    counts = {
        kind: sorted(
            len(encoders()["s135"].encode(row["text"]).ids)
            for row in rows.read_rows(folder / "pieces.jsonl", "piece")
            if row["kind"] == kind
        )
        for kind in ("original", "correction")
    }
    for key in ("s135", "s360"):
        for kind, found in counts.items():
            half = len(found) // 2
            assert summary[key][kind] == {
                "pieces": len(found), "min": found[0], "max": found[-1],
                "median": (found[half - 1] + found[half]) / 2,
                "over_256": sum(n > 256 for n in found), "over_320": 0,
            }  # fmt: skip
    assert summary["s135"]["original"]["over_256"] > 0


def test_check_reads_the_world_again_and_compares_it_with_others(made, tmp_path, capsys):
    folders = {w: made["together"] / "worlds" / w for w in WORLDS}
    before = files.world_sha256(folders[MAIN])
    report = tmp_path / "report.json"
    others = [part for w in WORLDS[1:] for part in ("--against", str(folders[w]))]
    code = cli.main(["check", "--world", str(folders[MAIN]), *others, "--report", str(report)])
    shown = json.loads(capsys.readouterr().out)
    assert code == 0 and json.loads(report.read_text()) == shown
    assert shown["same_as_recorded"] and shown["world_sha256"] == before
    assert [found["against"] for found in shown["against"]] == list(WORLDS[1:])
    assert all(found["shared_names"] == 0 for found in shown["against"])
    assert all(found["shared_rule_tables"] == [] for found in shown["against"])
    assert files.world_sha256(folders[MAIN]) == before
    assert "against" not in (folders[MAIN] / "checks.json").read_text()

    # 같은 세계와 견주면 이름이 모두 겹친다.
    same = str(made["alone"] / "worlds" / M2001)
    assert cli.main(["check", "--world", str(folders[M2001]), "--against", same]) == 1
    # 세계 폴더 안에는 보고를 쓰지 않는다.
    inside = ["--report", str(folders[MAIN] / "report.json")]
    assert cli.main(["check", "--world", str(folders[MAIN]), *inside]) == 2
    assert sorted(p.name for p in folders[MAIN].iterdir()) == SIX


def copy_world(source, target) -> None:
    target.mkdir()
    for path in source.iterdir():
        (target / path.name).write_bytes(path.read_bytes())


def test_check_fails_on_a_changed_world(made, tmp_path, capsys):
    folder = tmp_path / "copy"
    copy_world(made["together"] / "worlds" / CAL, folder)
    assert cli.main(["check", "--world", str(folder)]) == 0
    path = folder / "oracle.jsonl"
    lines = path.read_text().splitlines()
    row = json.loads(lines[0])
    row["answer"], row["rival"] = row["rival"], row["answer"]
    lines[0] = json.dumps(row, separators=(",", ":"), sort_keys=True)
    path.write_text("\n".join(lines) + "\n")
    capsys.readouterr()
    assert cli.main(["check", "--world", str(folder)]) == 1
    shown = json.loads(capsys.readouterr().out)
    failed = {name for name, found in shown["checks"].items() if found["passed"] is False}
    assert {"CK-6", "CK-9"} <= failed and not shown["same_as_recorded"]


def test_check_fails_when_only_the_recorded_result_was_changed(made, tmp_path, capsys):
    folder = tmp_path / "copy"
    copy_world(made["together"] / "worlds" / CAL, folder)
    path = folder / "checks.json"
    path.write_text(path.read_text().replace('"questions": 200', '"questions": 201'))
    assert cli.main(["check", "--world", str(folder)]) == 1
    shown = json.loads(capsys.readouterr().out)
    assert shown["passed"] and not shown["same_as_recorded"]


def generate(*arguments) -> int:
    return cli.main(["generate", *map(str, arguments)])


def test_a_world_with_too_long_pieces_is_kept_but_not_runnable(tmp_path, monkeypatch, capsys):
    """낱말을 token 하나로 묶지 않는 tokenizer. 이름은 그대로 2 ~ 3 token이다."""
    monkeypatch.setattr(tiny_model, "CORPUS", "Day hall.")
    given = tokenizer_arguments(save_tokenizer(tmp_path / "tokenizer"))
    out = tmp_path / "out"
    assert generate("--split", "cal", "--seeds", 1000, *given, "--out", out) == 1
    folder = out / "worlds" / CAL
    assert sorted(p.name for p in folder.iterdir()) == SIX
    recorded = json.loads((folder / "checks.json").read_text())
    assert recorded["passed"] and recorded["runnable"] is False
    assert recorded["not_runnable_because"] == ["a piece is longer than 320 tokens"]
    assert recorded["piece_tokens"]["s135"]["original"]["over_320"] == 10
    assert json.loads(capsys.readouterr().out)["runnable"] is False
    assert cli.main(["check", "--world", str(folder)]) == 1


def test_a_failed_check_is_written_and_sets_the_exit_code(made, tmp_path, monkeypatch, capsys):
    real = cli.build.build_world

    def broken(*arguments):
        records = real(*arguments)
        row = records["oracle.jsonl"][0]
        row["answer"], row["rival"] = row["rival"], row["answer"]
        return records

    monkeypatch.setattr(cli.build, "build_world", broken)
    given = tokenizer_arguments(made["tokenizer"])
    assert generate("--split", "cal", "--seeds", 1000, *given, "--out", tmp_path / "out") == 1
    assert "CK-6" in json.loads(capsys.readouterr().out)["failed"]
    recorded = json.loads((tmp_path / "out" / "worlds" / CAL / "checks.json").read_text())
    assert recorded["passed"] is False and recorded["runnable"] is False


def test_a_build_that_differs_the_second_time_fails_ck9(made, tmp_path, monkeypatch, capsys):
    real, calls = cli.build.build_world, []

    def unstable(*arguments):
        records = real(*arguments)
        calls.append(1)
        records["world.json"]["numpy"] = str(len(calls))
        return records

    monkeypatch.setattr(cli.build, "build_world", unstable)
    given = tokenizer_arguments(made["tokenizer"])
    assert generate("--split", "cal", "--seeds", 1000, *given, "--out", tmp_path / "out") == 1
    assert json.loads(capsys.readouterr().out)["failed"] == ["CK-9"]


@pytest.mark.parametrize("split,seed", [("main", 2020), ("main", 9000), ("train", 3000)])
def test_later_worlds_are_not_made(split, seed, tmp_path):
    with pytest.raises(NotImplementedError, match="뒤 라운드"):
        given = tokenizer_arguments("x")
        generate("--split", split, "--seeds", seed, *given, "--out", tmp_path / "o")
    assert not (tmp_path / "o").exists()


@pytest.mark.parametrize(
    "split,seeds,flags,allowed",
    [
        ("main", [2000, 2002], {}, True),
        ("main", [2003], {}, False),
        ("main", [2014], {"reserve": True}, False),
        ("main", [2003, 2014], {"repeat": True}, True),
        ("main", [2015], {"repeat": True}, False),
        ("main", [2015, 2019], {"reserve": True}, True),
        ("main", [1999], {"repeat": True, "reserve": True}, False),
        ("main", [2000, 2000], {}, False),
        ("cal", [1000], {}, True),
        ("cal", [1001], {}, False),
    ],
)
def test_repeat_and_reserve_worlds_need_their_own_flag(split, seeds, flags, allowed):
    flags = {"repeat": False, "reserve": False, **flags}
    if allowed:
        cli.check_seeds(split, seeds, **flags)
    else:
        with pytest.raises(ValueError):
            cli.check_seeds(split, seeds, **flags)


def test_wrong_arguments_write_nothing(made, tmp_path, capsys):
    given = tokenizer_arguments(made["tokenizer"])
    out = tmp_path / "out"
    base = ["--split", "main", "--seeds", 2000]
    assert generate("--split", "main", "--seeds", 2003, *given, "--out", out) == 2
    assert generate(*base, *given[:2], "--out", out) == 2
    assert generate(*base, *given, *given[:2], "--out", out) == 2
    assert generate(*base, *tokenizer_arguments(tmp_path), "--out", out) == 2
    assert generate(*base, *given, "--out", REPO_ROOT / "experiments" / "p1" / "runs") == 2
    assert not out.exists() and not (REPO_ROOT / "experiments" / "p1" / "runs").exists()
    # 이미 있는 세계에는 쓰지 않는다.
    assert generate(*base, *given, "--out", made["together"]) == 2
    assert "already there" in capsys.readouterr().err


def test_too_few_names_is_an_error_and_not_a_world(tmp_path, monkeypatch, capsys):
    """두음 하나의 음절만 token으로 묶는 tokenizer: 남는 이름이 모자라다."""
    monkeypatch.setattr(tiny_model, "MAIN_ONSETS", ("t",))
    monkeypatch.setattr(tiny_model, "CAL_ONSETS", ("s",))
    given = tokenizer_arguments(save_tokenizer(tmp_path / "tokenizer"))
    out = tmp_path / "out"
    assert generate("--split", "main", "--seeds", 2000, *given, "--out", out) == 1
    assert "not enough names" in capsys.readouterr().err
    assert not out.exists()

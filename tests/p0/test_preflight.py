"""전수 검사(experiments/p0/preflight): 두 분할의 다섯 세계씩을 실제로 만들어 돌린 한 번과, 종료 코드.

form-hold와 form-share를 판정하는 스무 세계는 여기서 만들지 않는다. 몇 세계부터 판정하는가는 합치는
함수에 같은 수를 여러 번 주어 본다. 문턱의 시험은 test_audit_shortcuts.py에 있다.

시험용 tokenizer로 돌린다. 여기서 통과한다고 실제 tokenizer에서 통과한다는 뜻이 아니다.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from fcl.bench.audit import heuristics, limits, report, splits
from fcl.bench.data.basis import ITEM_BASIS_FILE
from fcl.bench.data.planner import PlanError
from fcl.bench.data.splits import SEED_RANGES, first_seeds
from fcl.contracts import files
from tests.p0.test_audit_checks import rehash
from tests.p0.test_data_splits import _seal
from tests.p0.test_world_generate import _SHARED, counter, tokenizer  # noqa: F401  (fixture)

_ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = _ROOT / "experiments" / "p0" / "preflight" / "run_preflight.py"


@pytest.fixture(scope="module")
def preflight():
    spec = importlib.util.spec_from_file_location("run_preflight", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _summary(out: Path) -> dict:
    return json.loads((out / "summary.json").read_text("utf-8"))


@pytest.fixture(scope="module")
def whole(counter, tmp_path_factory):  # noqa: F811
    """봉인을 주고 명령을 한 번 돌린 것. (끝난 프로세스, 결과 폴더, 봉인 인자)"""
    root = tmp_path_factory.mktemp("preflight")
    path, digest = _seal(root)
    seal = ["--seal-file", str(path), "--expected-seal", digest]
    out = root / "out"
    done = subprocess.run(
        [sys.executable, str(_SCRIPT), "--tokenizer", _SHARED["tokenizer"], "--dev", "5",
         "--train", "5", "--out", str(out), *seal],
        capture_output=True, text=True, cwd=_ROOT, check=False,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": str(_ROOT)},
    )  # fmt: skip
    return done, out, seal


def test_five_worlds_of_two_splits_pass(whole):
    """세계마다의 점검과 분할 사이의 점검은 모두 지난다. 남는 것은 dev가 스물보다 적다는 것 하나다."""
    done, out, _ = whole
    assert done.returncode == report.EXIT_INCOMPLETE
    assert done.stderr.splitlines() == [
        "NOT RUN shortcut-limits dev: the limits are for 20 or more dev worlds merged, not 5",
    ]
    summary = _summary(out)
    # 이 key들은 앞 판의 명령이 내던 것이다
    assert {
        "schema_version", "generator_version", "tokenizer", "seeds", "worlds", "splits", "merged",
        "elapsed_s", "exit_code",
    } <= set(summary)  # fmt: skip
    assert summary["seeds"] == {
        "train": [0, 1, 2, 3, 4],
        "dev": [1000000, 1000001, 1000002, 1000003, 1000004],
    }
    assert [row["exit_code"] for row in summary["worlds"]] == [0] * 10
    assert {path.name for path in (out / "worlds").iterdir()} == {
        row["world"] for row in summary["worlds"]
    }
    assert summary["splits"] == {"exit_code": 0, "failed": [], "not_run": []}
    assert summary["exit_code"] == report.EXIT_INCOMPLETE and summary["elapsed_s"] > 0
    for row in summary["worlds"]:
        assert files.world_hash(out / "worlds" / row["world"]) == row["world_sha256"]
        audit = json.loads((out / "audit" / f"{row['world']}.json").read_text("utf-8"))
        assert audit["world"]["world_sha256"] == row["world_sha256"]
        assert {c["name"] for c in audit["checks"] if c["status"] == "PASS"} >= {
            "untouched", "asked-for", "oracle-min", "question-color",
        }  # fmt: skip
        assert set(audit["known_limits"]["cells"]) == set(files.CELLS)
    between = json.loads((out / "audit" / "splits.json").read_text("utf-8"))
    assert between["known_limits"]["splits"] == ["train", "dev", "sealed"]


def test_the_surface_rules_stay_under_their_limits(whole):
    """dev 다섯을 합친 모집단(렌더링 둘, 칸 셋, 답 가능 유형 넷)마다 기준 안이다. 기준은 손으로 적는다."""
    (merged, wide, *_) = _summary(whole[1])["merged"]["dev"]
    assert (merged["name"], merged["status"]) == ("L3", "PASS")
    assert (wide["name"], wide["status"]) == ("L3-whole-domain", "REPORT")
    assert merged["value"]["worlds"] == 5
    scores = merged["value"]["scores"]
    assert set(scores) == set(files.CELLS)
    for tasks in scores.values():
        assert set(tasks) == {"recall", "combine", "transfer", "revise", "unknown"}
        for task, row in tasks.items():
            if task != "unknown":
                assert row["freq-D"] <= 0.35 and row["random"] == 0.25
            if task in ("combine", "transfer", "revise"):
                assert row["cue-co-occurrence"] <= 0.40
        assert tasks["revise"]["last-mention"] <= 0.60


def _status(checks: list[dict]) -> dict[str, str]:
    found = {check["name"]: check["status"] for check in checks}
    assert len(found) == len(checks)
    return found


def test_the_train_worlds_are_judged_by_their_questions_only(whole):
    """train에서 판정하는 것은 정답이 질문에 있는가와 판뿐이다. 돌지 않은 것도 없다."""
    assert _status(_summary(whole[1])["merged"]["train"]) == {
        "L3": "REPORT", "L3-whole-domain": "REPORT", "generator-version": "PASS",
        "question-color": "PASS", "form-hold": "REPORT", "form-share": "REPORT",
        "piece-hold-cues": "REPORT", "color-option-balance": "REPORT",
    }  # fmt: skip


def test_five_dev_worlds_are_too_few_for_the_shortcuts(whole):
    summary = _summary(whole[1])
    assert _status(summary["merged"]["dev"]) == {
        "L3": "PASS", "L3-whole-domain": "REPORT", "generator-version": "PASS",
        "question-color": "PASS", "form-hold": "REPORT", "form-share": "REPORT",
        "piece-hold-cues": "REPORT", "color-option-balance": "REPORT",
        "shortcut-limits": "NOT RUN",
    }  # fmt: skip
    checks = {check["name"]: check for check in summary["merged"]["dev"]}
    # 칸 하나의 수는 세계마다의 감사에 적힌 수의 합이다
    known = [
        json.loads((whole[1] / "audit" / f"dev-{seed}.json").read_text("utf-8"))["known_limits"]
        for seed in summary["seeds"]["dev"]
    ]
    for cell in files.CELLS:
        shown = checks["form-share"]["value"]["cells"][cell]["badge"]
        for key in ("items", "ask_back"):
            assert shown[key] == sum(w["cells"][cell]["form_share"]["badge"][key] for w in known)
    assert set(checks["L3"]["value"]["transfer_cue"]) == set(files.CELLS)


@pytest.fixture
def quick(preflight, whole, monkeypatch, tokenizer, tmp_path):  # noqa: F811
    """만드는 대신 이미 만든 세계를 옮겨 온다. `spoil`은 옮긴 세계를 고칠 함수다."""

    def run(*args, seeds=1, spoil=lambda root: None):
        def generate(materials, seed, counter, out):
            shutil.copytree(whole[1] / "worlds" / f"{materials.split}-{seed}", out)
            spoil(out)
            return files.world_hash(out)

        monkeypatch.setattr(preflight.writer, "generate", generate)
        out = tmp_path / "out"
        code = preflight.main(
            ["--tokenizer", tokenizer, "--dev", str(seeds), "--train", str(seeds),
             "--out", str(out), *args]
        )
        return code, _summary(out)

    return run


@pytest.fixture
def lenient(preflight, monkeypatch):
    """세계 하나로도 판정이 돌게 하되, 하나의 치우친 수로 떨어지지는 않게 한다."""
    monkeypatch.setattr(preflight, "JUDGED_WORLDS", 1)
    monkeypatch.setattr(preflight, "SHORTCUT_WORLDS", 1)
    monkeypatch.setattr(heuristics, "LIMITS", ())
    monkeypatch.setattr("fcl.bench.audit.shortcuts.HOLD_MAX", 1)
    monkeypatch.setattr("fcl.bench.audit.shortcuts.SHARE_CELLS", ())
    monkeypatch.setattr("fcl.bench.audit.shortcuts.PIECE_HOLD_MAX", 2)
    monkeypatch.setattr("fcl.bench.audit.shortcuts.COLOR_MIN_OFFERED", 0)
    monkeypatch.setattr("fcl.bench.audit.shortcuts.COLOR_SHARE_MIN", 0)
    monkeypatch.setattr("fcl.bench.audit.shortcuts.COLOR_SHARE_MAX", 1)


def test_with_a_seal_and_enough_worlds_nothing_is_left(quick, whole, lenient):
    code, summary = quick(*whole[2])
    assert code == summary["exit_code"] == report.EXIT_OK
    status = _status(summary["merged"]["dev"])
    assert {
        status[name] for name in (
            "question-color", "form-hold", "form-share", "piece-hold-cues", "color-option-balance",
        )
    } == {"PASS"}
    assert "NOT RUN" not in status.values()


def test_without_a_seal_the_exit_code_tells_it(quick, lenient, capsys):
    code, summary = quick()
    assert code == summary["exit_code"] == report.EXIT_INCOMPLETE == 4
    assert summary["splits"]["not_run"] == ["sealed-materials"]
    assert "NOT RUN sealed-materials" in capsys.readouterr().err


def test_fewer_dev_worlds_are_not_judged(quick, whole):
    code, summary = quick(*whole[2])
    assert code == report.EXIT_INCOMPLETE
    assert summary["splits"]["exit_code"] == 0
    assert _status(summary["merged"]["dev"]) == {
        "L3": "REPORT", "L3-whole-domain": "REPORT", "generator-version": "PASS",
        "question-color": "PASS", "form-hold": "REPORT", "form-share": "REPORT",
        "piece-hold-cues": "REPORT", "color-option-balance": "REPORT",
        "L3-limits": "NOT RUN", "shortcut-limits": "NOT RUN",
    }  # fmt: skip


@pytest.fixture
def merge(preflight, monkeypatch, whole):
    """첫 dev 세계의 수를 `count`번 합친다. L3의 셈은 여기서 볼 것이 아니라 뺀다."""
    first = f"dev-{first_seeds('dev', 1)[0]}"
    audit = json.loads((whole[1] / "audit" / f"{first}.json").read_text("utf-8"))
    monkeypatch.setattr(preflight, "check_heuristics", lambda worlds, judged: [])

    def merged(count: int, split: str = "dev", version: str | None = None) -> dict:
        manifest = files.read_world_manifest(whole[1] / "worlds" / first)
        audits = [
            SimpleNamespace(world=SimpleNamespace(manifest=manifest),
                            known_limits=audit["known_limits"])
            for _ in range(count)
        ]  # fmt: skip
        if version is not None:
            audits[-1].world.manifest = {**manifest, "generator_version": version}
        return {check.name: check for check in preflight._surface(audits, split)}

    return merged


def test_the_shortcuts_are_judged_from_twenty_dev_worlds(merge):
    few, enough = merge(19), merge(20)
    for name in ("form-hold", "form-share", "piece-hold-cues", "color-option-balance"):
        assert few[name].status == report.REPORT
        assert enough[name].status in (report.PASS, report.FAIL)
    assert few["shortcut-limits"].status == report.NOT_RUN and few["shortcut-limits"].required
    assert "shortcut-limits" not in enough
    assert few["question-color"].status == enough["question-color"].status == report.PASS
    train = merge(20, "train")
    assert {
        train[name].status
        for name in ("form-hold", "form-share", "piece-hold-cues", "color-option-balance")
    } == {report.REPORT}
    assert report.NOT_RUN not in {check.status for check in train.values()}


def test_worlds_of_another_version_are_not_merged(merge):
    for split in ("dev", "train"):
        checks = merge(20, split, version="fcl-world-1.1")
        assert checks["generator-version"].status == report.FAIL
        assert any("fcl-world-1.1" in told for told in checks["generator-version"].findings)
        assert {check.status for name, check in checks.items() if name != "generator-version"} == {
            report.NOT_RUN
        }


def test_a_gold_in_a_question_fails_however_few_the_worlds(quick, whole, monkeypatch, capsys):
    """합친 dev와 합친 train이 저마다 판정한다. 세계의 감사도 같은 수로 떨어진다."""
    count = limits.of_world

    def said(world):
        found = count(world)
        found["cells"]["obs/near"]["gold_in_question"]["found"] = 1
        return found

    monkeypatch.setattr(limits, "of_world", said)
    code, summary = quick(*whole[2])
    assert code == report.EXIT_FAIL
    for split in ("dev", "train"):
        assert _status(summary["merged"][split])["question-color"] == "FAIL"
    assert [row["failed"] for row in summary["worlds"]] == [["question-color"]] * 2
    assert "FAIL question-color train: obs/near: 1/" in capsys.readouterr().err


def test_the_templates_are_read_once(quick, preflight, whole, monkeypatch):
    calls, load = [], splits.load_banks

    def once(*args):
        calls.append(args)
        return load(*args)

    monkeypatch.setattr(splits, "load_banks", once)
    monkeypatch.setattr(preflight, "load_banks", once)
    quick(*whole[2])
    assert len(calls) == 1


def test_a_score_over_a_limit_fails(quick, preflight, whole, monkeypatch, capsys):
    """무작위의 점수 0.25보다 낮은 기준을 걸면 넘는다."""
    monkeypatch.setattr(preflight, "JUDGED_WORLDS", 1)
    monkeypatch.setattr(heuristics, "LIMITS", (("random", ("revise",), 0.2),))
    code, summary = quick(*whole[2])
    assert code == report.EXIT_FAIL
    assert summary["merged"]["dev"][0]["value"]["over"] == len(files.CELLS)
    assert "FAIL L3 dev: obs/in revise: random 0.2500 > 0.20" in capsys.readouterr().err


def test_a_broken_world_fails(quick, whole):
    def spoil(root):
        if root.name.startswith("train"):
            (root / ITEM_BASIS_FILE).unlink()
            rehash(root)

    code, summary = quick(*whole[2], spoil=spoil)
    assert code == report.EXIT_FAIL
    failed = {row["world"]: row["failed"] for row in summary["worlds"]}
    assert failed == {"train-0": ["item-basis-file"], "dev-1000000": []}


def test_a_world_that_is_not_the_one_asked_for_fails(quick, preflight, whole, monkeypatch):
    """dev 자리에 train 세계를, train 자리에 dev 세계를 두었다. 폴더의 이름은 맞다."""
    monkeypatch.setattr(preflight, "JUDGED_WORLDS", 1)
    other = {"dev-1000000": "train-0", "train-0": "dev-1000000"}

    def swap(root):
        shutil.rmtree(root)
        shutil.copytree(whole[1] / "worlds" / other[root.name], root)

    code, summary = quick(*whole[2], spoil=swap)
    assert code == summary["exit_code"] == report.EXIT_FAIL
    assert [row["failed"] for row in summary["worlds"]] == [["asked-for"]] * 2
    for checks in summary["merged"].values():  # 합칠 세계가 없다
        assert _status(checks) == {"L3": "NOT RUN", "question-color": "NOT RUN"}
    assert summary["splits"]["failed"] == []  # 분할 감사는 manifest가 말하는 분할로 견준다


@pytest.mark.parametrize(
    ("changed", "told"),
    [
        ({"split": "train"}, "split is 'train', not 'dev'"),
        ({"seed": 1000001}, "seed is 1000001, not 1000000"),
        ({"generator_version": "fcl-world-0.1"}, "generator_version is 'fcl-world-0.1', not"),
    ],
)
def test_each_part_of_what_was_asked_for_is_compared(
    quick, preflight, whole, monkeypatch, tmp_path, changed, told
):
    monkeypatch.setattr(preflight, "JUDGED_WORLDS", 1)

    def spoil(root):
        if root.name.startswith("dev"):
            rehash(root, **changed)

    code, summary = quick(*whole[2], spoil=spoil)
    assert code == report.EXIT_FAIL
    # 분할이 다르면 그 분할의 틀에서 나올 수 없는 줄이라 최소 근거 글도 다시 만들지 못한다
    others = ["oracle-min"] if "split" in changed else []
    assert {row["world"]: row["failed"] for row in summary["worlds"]} == {
        "train-0": [], "dev-1000000": [*others, "asked-for"],
    }  # fmt: skip
    audit = json.loads((tmp_path / "out" / "audit" / "dev-1000000.json").read_text("utf-8"))
    (check,) = [c for c in audit["checks"] if c["name"] == "asked-for"]
    assert len(check["findings"]) == 1 and check["findings"][0].startswith(told)
    assert set(_status(summary["merged"]["dev"]).values()) == {"NOT RUN"}
    train = _status(summary["merged"]["train"])
    assert {name for name, status in train.items() if status != "REPORT"} == {
        "generator-version", "question-color",
    }  # fmt: skip
    versions = ["generator-version"] if "generator_version" in changed else []
    assert [name for name in summary["splits"]["failed"] if "version" in name] == versions


def test_a_basis_file_that_cannot_be_read_still_gives_a_summary(
    quick, whole, tmp_path, capsys
):
    def spoil(root):
        if root.name.startswith("dev"):
            path = root / ITEM_BASIS_FILE
            path.write_bytes(path.read_bytes()[:-1])
            rehash(root)

    code, summary = quick(*whole[2], spoil=spoil)
    assert code == summary["exit_code"] == report.EXIT_FAIL
    assert {row["world"]: row["failed"] for row in summary["worlds"]} == {
        "train-0": [], "dev-1000000": ["item-basis-file"],
    }  # fmt: skip
    assert summary["splits"]["failed"] == ["read:dev-1000000"]
    between = json.loads((tmp_path / "out" / "audit" / "splits.json").read_text("utf-8"))
    status = {check["name"]: check["status"] for check in between["checks"]}
    assert status.pop("read:dev-1000000") == "FAIL"
    assert set(status) == {
        "generator-version", "seeds", "F3-in-train", "L4", "L5", "L10", "sealed-materials",
    }  # fmt: skip
    assert set(status.values()) == {"NOT RUN"}
    assert "FAIL read:dev-1000000" in capsys.readouterr().err


def test_a_world_that_cannot_be_made_fails(
    preflight, whole, tokenizer, tmp_path, monkeypatch  # noqa: F811
):
    def generate(*_args, **_kwargs):
        raise PlanError("no plan fits")

    monkeypatch.setattr(preflight.writer, "generate", generate)
    out = tmp_path / "out"
    args = ["--tokenizer", tokenizer, "--dev", "1", "--train", "1",
            "--out", str(out), *whole[2]]  # fmt: skip
    assert preflight.main(args) == report.EXIT_FAIL
    rows = _summary(out)["worlds"]
    assert [row["failed"] for row in rows] == [["generate"]] * 2
    assert "no plan fits" in rows[0]["reason"]


def test_wrong_arguments_write_nothing(preflight, whole, tokenizer, tmp_path, capsys):  # noqa: F811
    out = tmp_path / "out"
    base = ["--tokenizer", tokenizer, "--out", str(out)]
    span = SEED_RANGES["dev"][0]
    for wrong in (
        ["--seeds", "5"], ["--dev", "0"], ["--train", "0"], ["--dev", "5", *whole[2][:2]],
        ["--dev-from", str(span.first - 1)], ["--dev-from", str(span.last + 1), "--dev", "1"],
        ["--dev-from", str(span.last - 3), "--dev", "5"],
        ["--dev", str(span.last - span.first + 2)],
    ):  # fmt: skip
        with pytest.raises(SystemExit) as stopped:
            preflight.main([*base, *wrong])
        assert stopped.value.code == report.EXIT_REFUSED
    seal = [*whole[2][:3], "0" * 64]
    assert preflight.main([*base, *seal]) == report.EXIT_REFUSED
    assert preflight.main(["--tokenizer", str(tmp_path), "--out", str(out)]) == report.EXIT_REFUSED
    assert not out.exists()
    out.mkdir()
    assert preflight.main(base) == report.EXIT_REFUSED
    assert list(out.iterdir()) == []
    capsys.readouterr()


def test_the_worlds_that_are_made_by_default(
    preflight, tokenizer, tmp_path, monkeypatch  # noqa: F811
):
    """dev는 `--dev-from`부터 이어진 seed다. 범위의 끝까지 만들 수 있다."""
    span, asked = SEED_RANGES["dev"][0], []

    def run(folder, wanted, *_):
        asked.append(wanted)
        return {"merged": {}, "splits": {"failed": [], "not_run": []}, "exit_code": 0,
                "elapsed_s": 0}  # fmt: skip

    monkeypatch.setattr(preflight, "run", run)
    base = ["--tokenizer", tokenizer, "--out", str(tmp_path / "out")]
    for args in ([], ["--dev-from", str(span.last - 1), "--dev", "2", "--train", "1"]):
        assert preflight.main([*base, *args]) == 0
    assert asked == [
        {"train": first_seeds("train", 5), "dev": first_seeds("dev", 20)},
        {"train": first_seeds("train", 1), "dev": (span.last - 1, span.last)},
    ]


def _commands(path: Path) -> list[list[str]]:
    """문서의 명령 칸에 적힌 이 스크립트의 인자들. `<…>`는 채울 자리다."""
    found = []
    for block in re.findall(r"```(?:bash)?\n(.*?)```", path.read_text("utf-8"), re.DOTALL):
        for line in block.replace("\\\n", " ").splitlines():
            if match := re.search(r"run_preflight\.py ([^']*)", line):
                found.append(shlex.split(re.sub(r"<[^>]*>", "filled", match[1])))
    return found


@pytest.mark.parametrize("folder", ["preflight", "gate"])
def test_the_command_of_the_readme_is_accepted(preflight, folder):
    path = _ROOT / "experiments" / "p0" / folder / "README.md"
    (args,) = _commands(path)
    parsed = preflight._parser().parse_args(args)
    assert (parsed.dev, parsed.train) == (20, 5)
    assert "--seeds" not in path.read_text("utf-8")
    assert "dev 스물" in path.read_text("utf-8")

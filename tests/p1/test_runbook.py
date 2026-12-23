"""RUNBOOK의 명령이 실제 명령줄에 있는가, 실행 설정의 틀이 README.md 7절의 항목을 갖고 거부되는가."""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import sys
from functools import cache
from pathlib import Path

import pytest

from experiments.p1.remote import steps
from experiments.p1.spk1 import rehearse
from experiments.p1.spk1.common import codehash, ids
from experiments.p1.spk1.judge import settings as formats
from experiments.p1.spk1.runner import __main__ as runner_command
from experiments.p1.spk1.runner import pool
from experiments.p1.spk1.toy_world import names
from tests.p1.test_judge_settings import record, registered

ROOT = Path(codehash.REPO_ROOT)
RUNBOOK = ROOT / "experiments/p1/RUNBOOK.md"
TEMPLATE = ROOT / "experiments/p1/spk1/settings.template.json"
README = ROOT / "experiments/p1/spk1/README.md"
LINK_ROOT = "/home/jimmy/repos/full-continual-learning/"
MODULES_WITH_COMMANDS = {
    "experiments.p1.remote",
    "experiments.p1.spk1.runner",
    "experiments.p1.spk1.judge",
    "experiments.p1.spk1.toy_world",
}
OPTIONAL_COMMANDS = {"experiments.p1.n2": ("tables",)}
OTHER_COMMANDS = {"mkdir", "cp", "git", "sha256sum", "cmp", "diff"}
__all__ = ["record", "registered"]  # 빌려 온 fixture


def text() -> str:
    return RUNBOOK.read_text(encoding="utf-8")


def substituted(token: str) -> str:
    """`<…>` 자리표시를 인자 검사에 통할 값으로 바꾼다."""

    def value(found: re.Match) -> str:
        inside = found.group(1)
        if "|" in inside:
            return inside.split("|")[0]
        return "1" if inside in ("p", "t") else inside

    return re.sub(r"<([^<>]*)>", value, token)


def split_commands(words: list[str]) -> list[list[str]]:
    """`&&`, 원격 명령의 `--`, `bash -c '…'`를 풀어 명령 하나씩으로."""
    found, current = [], []
    for word in words:
        # `--`는 원격 러너에서만 다음 명령의 시작이다(`git commit -- 경로`는 그대로 둔다).
        if word == "&&" or (word == "--" and "experiments.p1.remote" in current):
            found.append(current)
            current = []
        else:
            current.append(word)
    found.append(current)
    result = []
    for one in filter(None, found):
        if one[:2] == ["bash", "-c"]:
            result += split_commands(shlex.split(one[2]))
        else:
            result.append(one)
    return result


def commands() -> list[list[str]]:
    blocks = re.findall(r"```bash\n(.*?)```", text(), flags=re.DOTALL)
    assert blocks
    lines = [line for block in blocks for line in block.splitlines() if line.strip()]
    return [one for line in lines for one in split_commands(shlex.split(line))]


def module_calls() -> list[tuple[str, str | None, list[str]]]:
    """(모듈, 하위 명령, 나머지 인자)."""
    found = []
    for one in commands():
        if one[0] not in (".venv/bin/python", "python"):
            assert one[0] in OTHER_COMMANDS, one
            continue
        assert one[1] == "-m", one
        module, rest, sub = one[2], one[3:], None
        if module in MODULES_WITH_COMMANDS or (
            rest[:1] and rest[0] in OPTIONAL_COMMANDS.get(module, ())
        ):
            sub, rest = rest[0], rest[1:]
        found.append((module, sub, rest))
    return found


@cache
def shown_help(module: str, sub: str | None) -> str:
    argv = [sys.executable, "-m", module, *([sub] if sub else []), "--help"]
    done = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, f"{argv}: {done.stderr}"
    return done.stdout


def required_flags(help_text: str) -> set[str]:
    """usage에서 대괄호 밖에 있는 `--` 인자."""
    usage = help_text.split("\n\n")[0]
    while (shorter := re.sub(r"\[[^\[\]]*\]", " ", usage)) != usage:
        usage = shorter
    return set(re.findall(r"--[a-z0-9-]+", usage))


@pytest.mark.parametrize(
    "module, sub, arguments",
    [pytest.param(*call, id=f"{number}-{call[0]}-{call[1]}")
     for number, call in enumerate(module_calls())],
)  # fmt: skip
def test_every_command_of_the_runbook_is_in_the_help(module, sub, arguments):
    help_text = shown_help(module, sub)
    given = {word for word in arguments if word.startswith("--")}
    known = set(re.findall(r"--[a-z0-9-]+", help_text))
    assert given <= known, f"{module} {sub}: {sorted(given - known)}"
    missing = required_flags(help_text) - given
    assert not missing, f"{module} {sub}: {sorted(missing)} is required"


def test_the_commands_of_the_runner_are_accepted_by_its_parser():
    calls = [(sub, args) for module, sub, args in module_calls()
             if module == "experiments.p1.spk1.runner"]  # fmt: skip
    assert {sub for sub, _ in calls} == {"plan", "settings", "calibrate", "judge"}
    for sub, arguments in calls:
        options = runner_command.parser().parse_args([sub, *map(substituted, arguments)])
        if sub in ("calibrate", "judge"):
            assert options.settings and options.base_dir and options.general_text
    for module, _, arguments in module_calls():
        if module == "experiments.p1.spk1.rehearse":
            rehearse.parser().parse_args([substituted(one) for one in arguments])


def test_the_registered_runs_are_judged_with_the_weights_of_every_base():
    calls = [args for module, sub, args in module_calls()
             if (module, sub) == ("experiments.p1.spk1.judge", "judge")]  # fmt: skip
    assert calls
    for arguments in calls:
        given = [arguments[n + 1] for n, word in enumerate(arguments) if word == "--weights"]
        assert sorted(one.partition("=")[0] for one in given) == sorted(ids.BASES)
    for module, sub, arguments in module_calls():
        if (module, sub) == ("experiments.p1.spk1.runner", "judge"):
            given = [arguments[n + 1] for n, word in enumerate(arguments) if word == "--base-dir"]
            assert sorted(one.partition("=")[0] for one in given) == sorted(ids.BASES)


def test_the_steps_come_in_order():
    found = re.findall(r"^## \((\w)\)", text(), flags=re.MULTILINE)
    assert found == list("abcdefgh")
    steps_part = text()[text().index("## (a)") :]  # 리허설 절은 순서에 넣지 않는다
    marks = [
        "n2 --gpu-class", "toy_world generate", "sha256sum experiments/p1/spk1/general_text",
        "runner calibrate", "settings --phase judgement", "runner judge --settings",
        "judge score",
    ]  # fmt: skip
    positions = [steps_part.index(mark) for mark in marks]
    assert positions == sorted(positions)


def sections() -> dict[str, str]:
    """단계 글자 -> `## (x)` 절의 본문."""
    found = {}
    for part in re.split(r"^## ", text(), flags=re.MULTILINE)[1:]:
        if head := re.match(r"\((\w)\)", part):
            found[head.group(1)] = part
    return found


# 단계마다 있어야 하는 항목의 줄. 해당이 없으면 「없다」를 적는다.
STEP_ITEMS = {
    "입력": r"- 입력",
    "출력": r"- 출력",
    "호출 수": r"- (?:모델 )?호출(?: 수)?",
    "끊겼을 때": r"- 끊겼을 때",
}


@pytest.mark.parametrize("item", STEP_ITEMS)
@pytest.mark.parametrize("step", "abcdefgh")
def test_every_step_has_its_items(step, item):
    line = rf"^{STEP_ITEMS[item]}(?:\([^)\n]*\))?:[ \t]*\S"
    assert re.search(line, sections()[step], flags=re.MULTILINE), f"({step}): no '{item}' line"


def test_every_step_divides_the_work_between_a_person_and_the_tools():
    table = text()[text().index("## 사람이 하는 일과 도구가 하는 일") :]
    rows_of = {
        found[1]: (found[2].strip(), found[3].strip())
        for found in re.finditer(r"^\| \((\w)\) \|([^|\n]*)\|([^|\n]*)\|$", table, re.MULTILINE)
    }
    assert set(rows_of) == set("abcdefgh")
    assert all(person and tool for person, tool in rows_of.values())


def test_the_scoring_step_says_which_run_folders_to_give():
    """같은 인스턴스에서 이어 돈 run을 모두 주면 `finished twice`로 멈춘다."""
    step = sections()["g"]
    assert "마지막 run" in step and "`--resume-run`" in step
    assert "finished twice" in step and "다른 인스턴스에서 돈 run" in step


def test_the_model_folders_are_those_the_preparation_downloads():
    for base in ids.BASES.values():
        assert f"../../hf/hub/{steps._cache_name(base)}/snapshots/{base.revision}" in text()


def test_the_runbook_has_no_host_value_and_no_money():
    body = text().replace(LINK_ROOT, "")
    assert not re.search(r"\b\d{1,3}(\.\d{1,3}){3}\b", body)
    assert "/home/" not in body and "/mnt/" not in body and "~/" not in body
    assert not re.search(r"\$\s?\d|USD|달러", body)
    assert "첫 실측 뒤 채운다" in body and "SPK-1 전체를 말하지 않는다" in body
    for link in re.findall(r"\]\(([^)]*)\)", text()):
        assert link.startswith(LINK_ROOT) and (ROOT / link.removeprefix(LINK_ROOT)).is_file()
    for label, target in re.findall(r"\[([^\]]+)\]\(([^)]*)\)", text()):
        assert label == Path(target).name  # 링크 글자는 파일 이름이다


# --- 실행 설정의 틀 -----------------------------------------------------------------------

# README.md 7절의 표의 줄 순서 -> 틀의 자리
TABLE_ITEMS = (
    ("documents",),
    ("general_text",),
    ("bases",),
    ("word_lists",),
    ("eta", "calibration_sha256", "write_settings.ol1_checkpoint_sha256"),
    ("generation.auxiliary_batch",),
    ("code_sha256", "libraries", "gpu"),
    ("recorded_elsewhere.stages.md",),
    ("recorded_elsewhere.dev_repeat.md",),
    ("recorded_elsewhere.budget_stage1_time", "recorded_elsewhere.budget_stage1_money"),
)


def template() -> dict:
    return json.loads(TEMPLATE.read_text(encoding="utf-8"))


def at(found: dict, path: str):
    head, _, rest = path.partition(".")
    if not rest:
        return found[head]
    # 파일 이름의 `.md`는 자리의 구분이 아니다.
    return found[head][rest] if rest in found[head] else at(found[head], rest)


def test_the_template_has_every_item_of_the_table_of_the_readme():
    section = README.read_text(encoding="utf-8").split("## 7. ")[1].split("**일반 글.**")[0]
    listed = [line for line in section.splitlines() if line.startswith("| ")]
    assert len(listed) == len(TABLE_ITEMS) + 1  # 표의 머리
    for items in TABLE_ITEMS:
        for item in items:
            at(template(), item)


def test_the_undetermined_values_are_null_and_the_fixed_ones_are_those_of_the_code():
    found = template()
    lists = names.lists()[1]
    assert found["word_lists"] == {n: lists[n]["sha256"] for n in (names.WORDS, names.GIVEN_NAMES)}
    assert found["general_text"]["sources"] == formats.GENERAL_TEXT_SOURCES
    assert found["write_settings"] == {**ids.write_settings(eta=1.0), "eta": None}
    assert found["decode"] == formats.DECODE and found["k"] == formats.STEPS
    for base, one in found["bases"].items():
        registered_base = ids.BASES[base]
        assert (one["model_id"], one["revision"]) == (
            registered_base.model_id, registered_base.revision,
        )  # fmt: skip
        assert one["files"] is None and one["chat_template_sha256"] is None
    nulls = [
        "eta", "calibration_sha256", "code_sha256", "gpu", "general_text.sha256",
        "generation.auxiliary_batch", "generation.auxiliary_equivalence",
    ]  # fmt: skip
    nulls += [f"worlds.{name}" for name in formats.JUDGEMENT_WORLDS]
    nulls += [f"libraries.{name}" for name in found["libraries"]]
    nulls += [f"recorded_elsewhere.{name}" for name in found["recorded_elsewhere"]]
    for path in nulls:
        assert at(found, path) is None, path
    assert set(found["documents"].values()) == {None}


def keys(found, prefix: str = "") -> set[str]:
    if not isinstance(found, dict):
        return set()
    return {
        name for key, value in found.items()
        for name in {prefix + key, *keys(value, prefix + key + ".")}
    }  # fmt: skip


def test_the_template_has_the_keys_of_the_settings_and_no_threshold(record):
    """설정의 key만 있다. 임계의 자리는 설정의 형식에 없다(test_judge_settings가 거부를 본다)."""
    found = template()
    assert set(found) == {*formats.KEYS, "recorded_elsewhere"}
    found.pop("recorded_elsewhere")
    # 값이 null인 자리(files, eta) 아래의 key는 틀에 없다. 그 밖에는 등록 설정과 같다.
    unfilled = ("bases.s135.files.", "bases.s360.files.", "eta.")
    assert keys(found) == {k for k in keys(record) if not k.startswith(unfilled)}


@pytest.mark.parametrize("extra", [True, False], ids=["as it is", "without the other records"])
def test_the_judgement_stage_refuses_the_template(extra, tmp_path, monkeypatch, capsys):
    found = template()
    if not extra:
        found.pop("recorded_elsewhere")
    path = tmp_path / "settings-judgement.json"
    path.write_text(json.dumps(found), encoding="utf-8")
    with pytest.raises(formats.SettingsError):
        formats.load(path)

    def never(*_, **__):
        raise AssertionError("a model process was started")

    monkeypatch.setattr(pool, "run", never)
    argv = [
        "judge", "--settings", str(path), "--worlds-dir", str(tmp_path),
        "--general-text", str(tmp_path / "text.jsonl"), "--out", str(tmp_path / "out"),
    ]  # fmt: skip
    assert runner_command.main(argv) == 2
    assert "SettingsError" in capsys.readouterr().err
    assert not list(tmp_path.glob("out/spk1_*"))

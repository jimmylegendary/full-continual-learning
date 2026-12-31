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

from experiments.p1.n2 import __main__ as n2_command
from experiments.p1.remote import __main__ as remote_command
from experiments.p1.remote import steps
from experiments.p1.spk1 import rehearse
from experiments.p1.spk1.common import codehash, ids
from experiments.p1.spk1.judge import __main__ as judge_command
from experiments.p1.spk1.judge import settings as formats
from experiments.p1.spk1.judge import stages as next_steps
from experiments.p1.spk1.runner import __main__ as runner_command
from experiments.p1.spk1.runner import plan, pool
from experiments.p1.spk1.runner import stages as runner_stages
from experiments.p1.spk1.toy_world import __main__ as world_command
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
        if inside in ("requested-at", "reachable-at"):
            return "2000-01-01T00:00:00Z"  # 절차서가 적은 꼴(시간대가 있는 ISO 8601)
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


def code_lines(part: str) -> list[str]:
    """글의 명령 상자에 있는 줄."""
    blocks = re.findall(r"```bash\n(.*?)```", part, flags=re.DOTALL)
    assert blocks
    return [line for block in blocks for line in block.splitlines() if line.strip()]


def commands(part: str | None = None) -> list[list[str]]:
    lines = code_lines(text() if part is None else part)
    return [one for line in lines for one in split_commands(shlex.split(line))]


def module_calls(part: str | None = None) -> list[tuple[str, str | None, list[str]]]:
    """(모듈, 하위 명령, 나머지 인자). `part`가 없으면 절차서 전체다."""
    found = []
    for one in commands(part):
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
    assert {sub for sub, _ in calls} == {"plan", "settings", "calibrate", "judge", "repeat"}
    for sub, arguments in calls:
        options = runner_command.parser().parse_args([sub, *map(substituted, arguments)])
        if sub in ("calibrate", "judge", "repeat"):
            assert options.settings and options.base_dir and options.general_text


def accept(module: str, sub: str | None, arguments: list[str], folder: Path, patch) -> None:
    """명령 하나를 실제 명령줄 해석기에 넣는다.

    해석기를 `main` 안에서 만드는 모듈은 일을 하는 함수만 바꿔 끼우고 `main`을 부른다. 인자가 틀리면
    해석기가 SystemExit를 낸다.
    """
    words = [substituted(one) for one in ([sub] if sub else []) + arguments]
    if module == "experiments.p1.remote":
        remote_command.parser().parse_args(words)
    elif module == "experiments.p1.spk1.runner":
        options = runner_command.parser().parse_args(words)
        if sub in ("calibrate", "judge", "repeat"):
            assert options.settings
    elif module == "experiments.p1.spk1.rehearse":
        rehearse.parser().parse_args(words)
    elif module == "experiments.p1.n2":
        if sub == "tables":
            n2_command.tables_parser().parse_args(words[1:])
        else:
            n2_command.parser().parse_args(words)
    elif module == "experiments.p1.spk1.judge":
        for name in ("score", "judge"):
            patch.setattr(judge_command, name, lambda options: 0)
        assert judge_command.main(words) == 0
    elif module == "experiments.p1.spk1.toy_world":
        for name in ("generate", "check"):
            patch.setattr(world_command, name, lambda options: 0)
        assert world_command.main(words) == 0
    else:
        assert module == "experiments.p1.spk1.judge.stages", module
        at = words.index("--results") + 1
        while at < len(words) and not words[at].startswith("--"):
            path = folder / f"result-{at}.json"
            path.write_bytes(b"{}")
            words[at], at = str(path), at + 1
        patch.setattr(next_steps, "report_files", lambda *_, **__: {"stop": None})
        assert next_steps.main(words) == 0


@pytest.mark.parametrize(
    "module, sub, arguments",
    [pytest.param(*call, id=f"{number}-{call[0]}-{call[1]}")
     for number, call in enumerate(module_calls())],
)  # fmt: skip
def test_every_command_of_the_runbook_is_accepted_by_its_parser(
    module, sub, arguments, tmp_path, monkeypatch
):
    accept(module, sub, arguments, tmp_path, monkeypatch)


def test_the_registered_runs_are_judged_with_the_weights_of_every_base():
    calls = [args for module, sub, args in module_calls()
             if (module, sub) == ("experiments.p1.spk1.judge", "judge")]  # fmt: skip
    assert calls
    for arguments in calls:
        given = [arguments[n + 1] for n, word in enumerate(arguments) if word == "--weights"]
        assert sorted(one.partition("=")[0] for one in given) == sorted(ids.BASES)
    runs = [(sub, args) for module, sub, args in module_calls()
            if module == "experiments.p1.spk1.runner" and sub in ("judge", "repeat")]  # fmt: skip
    assert {sub for sub, _ in runs} == {"judge", "repeat"}
    for _, arguments in runs:
        given = [arguments[n + 1] for n, word in enumerate(arguments) if word == "--base-dir"]
        assert sorted(one.partition("=")[0] for one in given) == sorted(ids.BASES)


def test_the_steps_come_in_order():
    found = re.findall(r"^## \((\w)\)", text(), flags=re.MULTILINE)
    assert found == list("abcdefghij")
    steps_part = text()[text().index("## (a)") :]  # 리허설 절은 순서에 넣지 않는다
    marks = [
        "n2 --gpu-class", "toy_world generate", "sha256sum experiments/p1/spk1/general_text",
        "runner calibrate", "settings --phase judgement", "runner judge --settings",
        "judge score", "judge.stages --results", "settings --phase repeat",
        "runner repeat --settings",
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
@pytest.mark.parametrize("step", "abcdefghij")
def test_every_step_has_its_items(step, item):
    line = rf"^{STEP_ITEMS[item]}(?:\([^)\n]*\))?:[ \t]*\S"
    assert re.search(line, sections()[step], flags=re.MULTILINE), f"({step}): no '{item}' line"


def test_every_step_divides_the_work_between_a_person_and_the_tools():
    table = text()[text().index("## 사람이 하는 일과 도구가 하는 일") :]
    rows_of = {
        found[1]: (found[2].strip(), found[3].strip())
        for found in re.finditer(r"^\| \((\w)\) \|([^|\n]*)\|([^|\n]*)\|$", table, re.MULTILINE)
    }
    assert set(rows_of) == set("abcdefghij")
    assert all(person and tool for person, tool in rows_of.values())


@pytest.mark.parametrize("step", "ij")
def test_the_new_steps_say_what_a_person_does(step):
    assert re.search(r"^- 사람이 하는 일:[ \t]*\S", sections()[step], flags=re.MULTILINE)


def test_the_scoring_step_says_which_run_folders_to_give():
    """같은 인스턴스에서 이어 돈 run을 모두 주면 `finished twice`로 멈춘다."""
    step = sections()["g"]
    assert "마지막 run" in step and "`--resume-run`" in step
    assert "finished twice" in step and "다른 인스턴스에서 돈 run" in step


def paragraphs(title: str) -> list[str]:
    """`## <title>…` 절의 문단들. 빈 줄이나 다음 목록 항목에서 나뉜다. 명령 상자는 뺀다."""
    parts = [one for one in re.split(r"^## ", text(), flags=re.MULTILINE) if one.startswith(title)]
    assert len(parts) == 1, title
    body = re.sub(r"```bash\n.*?```", "", parts[0], flags=re.DOTALL)
    return re.split(r"\n\s*\n|\n(?=\s*- )", body)


# 운영의 사실 -> (절, 한 문단에 함께 있어야 하는 말). 사실의 줄마다 하나다. 그 줄이 없으면 실패한다.
SCOPE, REMOTE, REHEARSAL = "범위", "원격 run 하나를 다루는 법", "시작 전: host 리허설"
FACTS = {
    "worlds and text come first": (
        SCOPE, ["세계 만들기 (b)", "커밋된 일반 글 파일의 확인 (c)", "감독 세션의 일",
                "(d)의 보정보다 먼저", "(f)", "판정 코드와 같은 commit에 이미 있다"],
    ),
    "one gpu and image": (
        SCOPE, ["보정, 판정, 이어 돌기", "같은 GPU 상품과 같은 이미지", "settings-calibration.json",
                "`libraries`", "`gpu`", "묻기 전에 거부"],
    ),
    "the libraries that are compared": (
        SCOPE, ["설정과 견주는 라이브러리는 python, torch, transformers, safetensors의 넷이다.",
                "그 밖의 package의 판본은 uv.lock으로 고정된다. 실행 단위의 manifest에는 그 판본들이 아니라 "
                "uv.lock의 sha256이 적힌다. uv.lock은 코드 경로의 내용 hash에 들어 있어 설정을 만든 때와 다르면 "
                "실행 준비가 거부한다. 네 라이브러리 밖의 설치된 판본은 견주지 않는다(한계)."],
    ),
    "one command at a time": (
        REMOTE, ["결과 폴더(`<results>`) 하나에", "한 번에 하나만", "`watch`가 도는 동안",
                 "`collect`를 따로 부르지 않는다"],
    ),
    "the commit of the run": (
        REMOTE, ["<results>/session.json", "`code_commit`", "`git rev-parse HEAD`",
                 "근거로 쓰지 않는다", "마지막 `prepare`가 보낸 코드로"],
    ),
    "a launch that failed": (
        REMOTE, ["`launch`", "`all`의 launch 단계", "0이 아닌 코드", "이미 떴을 수 있다",
                 "다른 run id로 다시 띄우지 말고 같은 run id로 `watch`"],
    ),
    "the commit of the rehearsal": (
        REHEARSAL, ["유료 실행에 쓸 커밋에서", "(c)는 코드 경로의 내용 hash를 바꾸지 않으므로",
                    "(c) 때문에 다시 돌릴 일은 없다", "`experiments/p1/spk1/`", "`.py`",
                    "다시 돌린다", "`rehearsal.json`의 `code_sha256`", "`settings-calibration.json`",
                    "본 것이 아니다"],
    ),
    "a run that ended without OK": (
        REMOTE, ["상태가 done인데 run이 OK가 아니다", "`watch`는 종료 코드 0", "`collect`가 종료 코드 3",
                 "`<run id>.collected-not-ok`", "같은 인스턴스에서 새 run id",
                 "`--resume-run <앞 run id>`"],
    ),
    "a run that cannot be settled": (
        REMOTE, ["상태가 lost나 invalid다", "`prepare`도 새 `launch`도 할 수 없다",
                 "풀어 주는 명령이 없다"],
    ),
    "what is kept of such a run": (
        REMOTE, ["`collect`로 거둔다", "`<run id>.collected` 표지가 생기지 않을 수 있다",
                 "`<results>/.partial/<run id>/`", "끝난 shard만 센다"],
    ),
    "who ends such an instance": (
        REMOTE, ["감독 세션", "회수 기록을 확인한 뒤 인스턴스를 끝낸다"],
    ),
    "how to go on after it": (
        REMOTE, ["새 인스턴스", "`plan --remaining-from <results>/.partial/<run id>/results`",
                 "`--shards`", "보정은 처음부터"],
    ),
    "no run folder is moved by hand": (
        REMOTE, ["run 폴더를 손으로 옮기거나 지워", "`--resume-run`이 끝난 shard를 찾지 못한다"],
    ),
    "lost is not stopped": (
        REMOTE, ["lost는 원격 명령이 멈췄다는 뜻이 아니다", "명령은 돌고 있을 수 있다",
                 "끝내기 전에는", "근거로 쓰지 않는다"],
    ),
    "the exception of the marker": (
        "표기", ["lost나 invalid", "`<run id>.collected` 표지가 생기지 않을 수 있다", "감독 세션",
               "확인한 뒤에 끝낸다"],
    ),
    "the copy of the judgement result in the repository": (
        "(h)", ["저장소에는 sha256 목록과 요약 표만",
                "`experiments/p1/spk1/settings/result-judgement.json`"],
    ),
    "the exit codes of the next step": (
        "(i)", ["종료 코드 0", "1은 멈추고 보고", "2는 인자나 파일이 틀렸다"],
    ),
    "the values given by a person": (
        "(i)", ["`--base`", "`--ol1-measured`", "사람이 준 값", "결과를 보기 전에 정한다",
                "다시 부르지 않는다"],
    ),
    "nothing is next after a stop": (
        "(i)", ["`stop`", "다음 일을 하지 않는다"],
    ),
    "the machine of the repeat": (
        "(j)", ["같은 GPU 상품, 같은 이미지", "묻기 전에 거부", "새 결과 폴더"],
    ),
    "one settings file for a repeat": (
        "(j)", ["`--shards <id> <id> ...`", "되풀이 설정을 다시 만들지 않는다", "설정의 `worlds`",
                "`--expect judge/result.json`을 주지 않는다"],
    ),
    "an invalid shard of a repeat": (
        "(j)", ["실행 단위가 OK로 끝나지 않은 것(끊김, 실패)은 같은 설정으로 남은 실행 단위만 다시 돈다.",
                "남은 실행 단위(shard)는 `plan --settings <되풀이 설정> --remaining-from …`이 낸다.",
                "그 shard만 다시 돌고", "`result.json` 하나만"],
    ),
    "an invalid cell of finished shards": (
        "(j)", ["순서 1", "그 shard만 바꿔 돌 수 없다", "`--remaining-from`에 나오지 않고",
                "「finished twice」", "멈추고 보고"],
    ),
    "the two times": (
        "(a)", ["`--requested-at`은 인스턴스 만들기를 청한 때", "`--reachable-at`은 접속이 된 때",
                "시간대가 있는", "「만들기 요청 → 접속 가능」이 빈다"],
    ),
    "the key of the host": (
        "(a)", ["`--accept-new-host-key`", "known_hosts에 그 host의 key가 없을 때", "첫 접속에만"],
    ),
    "the 48GB class": (
        "(a)", ["`--gpu-class 48`", "24GB 급의 결과 파일", "`--previous <24GB 급의 n2.json>`",
                "모델을 올리기 전에 거부"],
    ),
    "a prepare that was cut": (
        "(a)", ["끊긴 `prepare` 뒤에는 `probe`로 접속을 확인", "다시 부른다",
                "인스턴스 쪽 단계", "더 돌 수 있다"],
    ),
    "the general text is compared with the registration": (
        "(c)", ["README.md 7절의 값과 같은지", "다르면 멈추고 보고한다",
                "`<general-text-file>`은 `general_text.jsonl`이다"],
    ),
    "making the general text again is optional": (
        "(c)", ["골라서 하는 확인", "RULES.md", "`cmp`", "하지 않아도 (d)로 갈 수 있다"],
    ),
    "the check of the general text changes no code": (
        "(c)", ["(d)보다 먼저", "commit을 만들지 않고", "코드 경로의 내용 hash를 바꾸지 않는다"],
    ),
    "the commit of the calibration": (
        "(d)", ["인스턴스를 유료 실행에 쓸 커밋", "리허설을 돌린 커밋", "다시 맞춘 뒤 보정 설정을"],
    ),
    "a calibration stays on its instance": (
        "(d)", ["보정은 인스턴스를 바꿔 이을 수 없다", "`plan --remaining-from`은 판정과 되풀이의 shard만",
                "`settings --phase calibration`", "부터 다시 한다"],
    ),
    "the wiring check": (
        "(g)", ["`rehearse --wiring`", "채점에 준 run 폴더", "종료 코드가 0이 아니면",
                "결과를 쓰지 않는다", "`shards_not_checked`"],
    ),
    "what the wiring check does not see": (
        "(g)", ["배선 검사가 보지 않는 것은 실행 단위의 기반, 세계, 종류, k와 답 행의 대조, 그리고 control의 "
                "행이다.", "그것은 `judge`가 읽을 때 종료 코드 2나 INVALID로 본다.",
                "누적 가지의 쓴 조각이 그 판독의 목록과 차례까지 같은지는 배선 검사가 본다."],
    ),
    "a finished shard that is INVALID when it is read": (
        "(j)", ["실행 단위는 OK로 끝났는데 읽을 때 3절의 순서 1이 된 것은 그 실행 단위만 바꿔 도는 길을 두지 않는다: "
                "멈추고 까닭을 보고한다.",
                "되풀이뿐 아니라 보정(종료 코드 1)과 판정(순서 1)에서도 도구로 그 shard만 바꿔 돌 수 없다.",
                "INVALID로 닫힌 shard를 같은 설정으로 다시 돌아도 같은 값이면 멈추고 보고한다."],
    ),
    "a repeat is collected with its own judgement": (
        "(j)", ["되풀이의 결과 파일이 적은 판정 결과 파일의 sha256과 판정 설정의 sha256이 함께 모으는 판정 결과 파일의 "
                "것과 다르거나 그 기록이 없으면 단계 계획의 명령이 멈춰 보고한다.",
                "되풀이 설정을 만들 때 준 판정 결과 파일을 그대로 준다."],
    ),
    "a stop without its reason": (
        "(j)", ["단계 계획의 명령이 종료 코드 1인데 표준 출력에 멈춤의 까닭이 없으면 도구의 오류다: 표준 오류의 글과 "
                "함께 보고한다."],
    ),
    "the settings of a repeat are given its own runs": (
        "(j)", ["되풀이 설정에는 되풀이의 run 폴더를 준다.",
                "표 D의 칸이 모두 NOT RUN이면 폴더를 잘못 주었거나 그 폴더에 시작한 쓰기 실행 단위가 하나도 "
                "없는 것이다: 준 폴더와 그 run의 `stage.json`을 본다."],
    ),
    "a repeat on another instance": (
        "(j)", ["새 인스턴스에서 같은 커밋으로 `prepare`를 먼저 부르고", "`--remaining-from`에 주는 폴더는 (f)와 "
                "(g)의 「주는 run 폴더」대로 고른다.", "`<results>/.partial/<repeat-id>/results`"],
    ),
    "where the settings are made": (
        "(d)", ["보정 설정과 되풀이 설정은 그 설정으로 돌 인스턴스에서 만든다.",
                "라이브러리 판본과 GPU가 설정에 들어가고, 다르면 실행 준비가 거부한다.",
                "거부의 글이 다른 값을 적는다."],
    ),
    "where the times are": (
        SCOPE, ["시간과 금액: README.md 8절에 있다. 이 문서에는 적지 않는다."],
    ),
    "what the first measurement decides": (
        "(a)", ["`--procs`와 `--threads`를 정한다", "시간과 금액의 상한은 README.md 8절에 있다."],
    ),
    "the wiring in the report": (
        "(h)", ["`rehearse --wiring`", "본 행의 수(`checked_rows`)", "어긋난 행의 수(`misrouted`)"],
    ),
}  # fmt: skip


@pytest.mark.parametrize("fact", FACTS)
def test_the_runbook_states_the_fact_in_one_paragraph(fact):
    title, words = FACTS[fact]
    found = [one for one in paragraphs(title) if all(word in one for word in words)]
    assert len(found) == 1, f"{title}: {words}"


def test_the_replaced_sentences_of_the_runbook_are_gone():
    assert "그 밖의 판본은 uv.lock으로 고정되고 실행 단위의 manifest에 적히지만 설정과 견주지 않는다." not in text()
    assert "표 D의 칸이 모두 NOT RUN이면 폴더를 잘못 준 것이다." not in text()


def test_the_two_cases_of_an_invalid_repeat_have_the_words_of_the_criteria():
    criteria = (ROOT / "experiments/p1/spk1/criteria.md").read_text(encoding="utf-8")
    for said in (
        "실행 단위가 OK로 끝나지 않은 것(끊김, 실패)은 같은 설정으로 남은 실행 단위만 다시 돈다. ",
        "실행 단위는 OK로 끝났는데 읽을 때 3절의 순서 1이 된 것은 그 실행 단위만 바꿔 도는 길을 두지 않는다: 멈추고 "
        "까닭을 보고한다.",
    ):
        assert (text().count(said), criteria.count(said)) == (1, 1)
    assert (
        "되풀이 칸이 INVALID면 두 경우를 가른다(criteria.md 5.3절의 「한 번에」와 같다. 아래의 3절은 "
        "criteria.md의 것이다)."
    ) in sections()["j"]
    assert "다시 돌지 않고 까닭을 적어 멈추고 보고한다" not in text()


def test_the_table_of_the_steps_does_not_ask_a_person_for_the_budget():
    assert "`--procs`와 `--threads` 정하기 |" in text() and "예산 정하기" not in text()


def test_the_general_text_step_checks_the_committed_file():
    """(c)는 저장소에 있는 파일의 sha256만 본다. 뒤의 절은 자리표시를 그대로 쓴다."""
    (line,) = code_lines(sections()["c"])
    assert line == "sha256sum experiments/p1/spk1/general_text/general_text.jsonl"
    assert (ROOT / line.split()[1]).is_file()
    assert "만드는 스크립트는 저장소에 아직 없다" not in text()
    others = [one for one in code_lines(text()) if "spk1/general_text/" in one and one != line]
    assert len(others) == 8
    assert all("experiments/p1/spk1/general_text/<general-text-file>" in one for one in others)


def test_the_first_measurement_is_given_the_two_times():
    (arguments,) = [args for module, sub, args in module_calls()
                    if (module, sub) == ("experiments.p1.remote", "all")]  # fmt: skip
    for name in ("--requested-at", "--reachable-at"):
        value = arguments[arguments.index(name) + 1]
        assert value == f"<{name.removeprefix('--')}>"


@pytest.mark.parametrize("step", "gj")
def test_the_wiring_check_follows_the_scoring_and_is_given_its_folders(step):
    part = sections()[step]
    (arguments,) = [args for module, _, args in module_calls(part)
                    if module == "experiments.p1.spk1.rehearse" and "--wiring" in args]  # fmt: skip
    options = rehearse.parser().parse_args(arguments)
    assert part.index("judge judge") < part.index("rehearse --wiring <results>")
    (scored,) = [args for module, sub, args in module_calls(part)
                 if (module, sub) == ("experiments.p1.spk1.judge", "score")]  # fmt: skip
    assert options.wiring == [scored[-1]]
    assert options.worlds_dir == scored[scored.index("--worlds-dir") + 1]


@pytest.mark.parametrize("step", "abdf")
def test_a_cut_step_keeps_to_the_rule_of_the_remote_run(step):
    """같은 인스턴스에서 다시 띄우는 것은 done인 run뿐이다. lost와 invalid는 새 인스턴스다."""
    (bullet,) = [one for one in paragraphs(f"({step})") if re.match(r"\s*- 끊겼을 때", one)]
    assert "done인데 OK가 아" in bullet and "lost나 invalid면" in bullet


# --- (i) 다음에 돌 것 -----------------------------------------------------------------------


def test_the_next_step_section_tells_the_seven_actions():
    part = sections()["i"]
    actions = (
        next_steps.RUN, next_steps.REPEAT, next_steps.WAIT, next_steps.DONE, next_steps.MEASURE,
        next_steps.NEED_NOT, next_steps.SKIP,
    )  # fmt: skip
    assert re.findall(r"^  - ([^:\n]+):", part, flags=re.MULTILINE) == list(actions)
    assert next_steps.STOP in part


def test_the_next_step_is_called_after_the_first_part_and_after_the_repeat():
    def called(step: str) -> tuple[list[str], list[str]]:
        (arguments,) = [args for module, _, args in module_calls(sections()[step])
                        if module == "experiments.p1.spk1.judge.stages"]  # fmt: skip
        first, end = arguments.index("--results") + 1, arguments.index("--base")
        return arguments[first:end], arguments[end:]

    (first, given), (both, again) = called("i"), called("j")
    assert first == ["<results>/<judge-id>/results/judge/result.json"]
    assert both == ["<judge-result>", "<results>/<repeat-id>/results/judge/result.json"]
    assert given == again


# --- (j) 단계 1의 되풀이 ---------------------------------------------------------------------


def test_the_parts_of_the_repeat_come_in_order():
    part = sections()["j"]
    assert re.findall(r"^### \((\w)\)", part, flags=re.MULTILINE) == list("가나다라마바사아자차")
    lines = "\n".join(code_lines(part))
    marks = [
        "result-judgement.json", "toy_world generate", "settings --phase repeat",
        "runner plan --settings", "runner repeat --settings", "--remaining-from", "judge score",
        "judge judge", "rehearse --wiring", "judge.stages --results", "sha256sum",
    ]  # fmt: skip
    positions = [lines.index(mark) for mark in marks]
    assert positions == sorted(positions)


def test_the_commands_of_the_repeat_are_those_of_a_registered_repeat():
    """리허설 전용 인자가 없고, 되풀이 세계는 단계 1의 것이며, 설정은 커밋한 파일에서 만든다."""
    calls = module_calls(sections()["j"])
    for _, _, arguments in calls:
        assert not {"--rehearsal", "--repeat-without-success"} & set(arguments)
    (made,) = [args for module, sub, args in calls if sub == "generate"]
    seeds = made[made.index("--seeds") + 1 : made.index("--repeat-worlds")]
    assert seeds == ["2003", "2004", "2005"]  # criteria.md 5.3절의 「세계」 표
    (arguments,) = [args for module, sub, args in calls
                    if (module, sub) == ("experiments.p1.spk1.runner", "settings")]  # fmt: skip
    options = runner_command.parser().parse_args(["settings", *map(substituted, arguments)])
    assert (options.phase, options.stage) == (formats.REPEAT, formats.REPEAT_STAGE)
    assert options.settings == "experiments/p1/spk1/settings/settings-judgement.json"
    assert options.calibration == "experiments/p1/spk1/settings/calibration.json"
    assert options.results == ["experiments/p1/spk1/settings/result-judgement.json"]
    assert options.ol1_measured and options.worlds_dir and options.general_text
    assert not any(getattr(options, name) for name in runner_stages.NOT_IN_REPEAT)


def test_the_example_of_the_repeat_is_what_the_plan_counts():
    part = sections()["j"]
    assert all(one in part for one in ("120k step", "4,800 + 4,800c", "768c + 32"))
    found = re.search(
        r"보기: 기반 하나, 칸 하나\(c = 1\), k 3이면 쓰기 ([\d,]+) step, 생성 ([\d,]+), "
        r"일반 글 forward ([\d,]+)",
        part,
    )
    shown = dict(zip(plan.COUNTED, (int(one.replace(",", "")) for one in found.groups())))
    # README.md 8절의 되풀이 행에 c = 1, k = 3을 넣은 값
    assert shown == {
        "write_steps": 120 * 3, "generations": 4800 + 4800 * 1, "general_text": 768 * 1 + 32,
    }  # fmt: skip
    cell = {"base": "s135", "k": 3}
    worlds = runner_stages.worlds_of(formats.REPEAT, None)
    assert plan.repeat_plan([cell], worlds)["counts"] == shown


def test_the_model_folders_are_those_the_preparation_downloads():
    for base in ids.BASES.values():
        assert f"../../hf/hub/{steps._cache_name(base)}/snapshots/{base.revision}" in text()


def test_the_runbook_has_no_host_value_and_no_money():
    body = text().replace(LINK_ROOT, "")
    assert not re.search(r"\b\d{1,3}(\.\d{1,3}){3}\b", body)
    assert "/home/" not in body and "/mnt/" not in body and "~/" not in body
    assert not re.search(r"\$\s?\d|USD|달러", body)
    assert "첫 실측 뒤 채운다" not in body and "SPK-1 전체를 말하지 않는다" in body
    assert "시간과 금액: README.md 8절에 있다. 이 문서에는 적지 않는다." in body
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
    assert found["phase"] == "judgement"
    # 보정과 판정의 설정의 key다. 되풀이의 설정은 도구가 만들므로 그것만의 key는 없다.
    assert set(found) == {*formats.KEYS, "recorded_elsewhere"}
    names = {part for path in keys(found) for part in path.split(".")}
    assert not names & {formats.REPEAT, *formats.REPEAT_KEYS}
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

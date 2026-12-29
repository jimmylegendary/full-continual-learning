"""BS-6(도구 loop): 읽기, 쓰기, 검색으로 짧은 과제를 정해진 생성 수 안에 끝내는가.

제품에는 도구 loop가 없다. 여기의 도구, 호출의 꼴, 과제는 이 실험 안에서만 쓴다. 과제의 파일은 이름 → 글의
표(메모리)이고 실제 파일 시스템에 닿지 않는다. 형식을 지키지 못한 호출은 결과이지 오류가 아니다: step
하나를 쓰고 오류 글을 돌려받는다.
"""

from __future__ import annotations

import json
import random
import re
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass

from experiments.p0.spike.calls import (
    UNTIL_NEWLINE,
    generate,
    input_notes,
    inputs_sha256,
    same_inputs,
    writable,
)
from experiments.p0.spike.reading import absent
from experiments.p0.spike.stats import INTERVAL_NOTE, interval, table, wilson
from fcl.contracts.canon import json_bytes, parse_json, sha256_hex
from fcl.contracts.errors import FormatError

SEED = "bs6-tasks-0"
MAX_STEPS, MAX_NEW_TOKENS = 6, 96
TEXT_LIMIT = 2000  # 돌려주는 글과 쓰는 글의 글자 수
MATCH_LIMIT = 5
REFERENCE = 0.8  # docs/18 §6.7의 제안값. 수만 적고 견주지 않는다

# 도구 → `tool` 말고 있어야 하는 key
TOOLS = {"read": ("path",), "write": ("path", "text"), "search": ("query",), "finish": ("answer",)}
TOOLS_TEXT = (
    "You work on a small set of text files with four tools. Reply with one tool call: one JSON "
    "object on one line, and nothing else. You can make at most 6 calls, and finish is one of "
    "them.\n"
    'read has the keys "tool" and "path". It returns the text of the file.\n'
    'write has the keys "tool", "path" and "text". It makes the file or replaces its text.\n'
    'search has the keys "tool" and "query". It returns up to 5 lines that contain the query, each '
    "as file name:line number: line.\n"
    'finish has the keys "tool" and "answer". It ends the task.\n'
    'Example of a call: {"tool": "read", "path": "example.txt"}\n'
)
TOOLS_SHA256 = sha256_hex(TOOLS_TEXT.encode())

BAD_FORMAT, UNKNOWN_TOOL, BAD_ARGUMENT, DENIED = ERRORS = (
    "bad_format", "unknown_tool", "bad_argument", "denied",
)  # fmt: skip
OVER_CONTEXT, NO_VALID_CALL, STEP_LIMIT, NO_TOOL_USE, WRONG_RESULT = FAILURES = (
    "over_context", "no_valid_call", "step_limit", "no_tool_use", "wrong_result",
)  # fmt: skip
_ERROR_TEXTS = {
    BAD_FORMAT: "error: reply with one JSON object that has the key tool",
    UNKNOWN_TOOL: "error: the tools are read, write, search and finish",
    BAD_ARGUMENT: "error: the keys or the values do not fit the tool",
    DENIED: "error: a file name has 1 to 64 of the characters a-z 0-9 _ . -",
}
_FILE_NAME = re.compile(r"[a-z0-9_.-]{1,64}")


# --- 도구 ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Step:
    """호출 하나의 결과.

    `error`가 None이면 올바른 호출이다(없는 파일의 read도 그렇다). `worked`는 오류가 아닌 도구 결과를
    돌려준 것이고 finish에는 없다. `answer`는 꼴이 맞는 finish에만 있다.
    """

    tool: str | None
    error: str | None
    worked: bool
    result: str | None
    answer: str | None = None


def read_call(text: str) -> tuple[dict | None, str | None]:
    """생성한 글 → (호출, 오류의 종류). 둘 가운데 하나만 있다."""
    try:
        call = parse_json(text.strip().encode("utf-8"))
    except (FormatError, UnicodeEncodeError):
        return None, BAD_FORMAT
    if not isinstance(call, dict) or "tool" not in call:
        return None, BAD_FORMAT
    if not isinstance(call["tool"], str) or call["tool"] not in TOOLS:
        return None, UNKNOWN_TOOL
    keys = TOOLS[call["tool"]]
    if set(call) != {"tool", *keys} or not all(isinstance(call[key], str) for key in keys):
        return None, BAD_ARGUMENT
    if call["tool"] == "search" and not call["query"]:
        return None, BAD_ARGUMENT
    if "path" in call and not _FILE_NAME.fullmatch(call["path"]):
        return None, DENIED
    return call, None


def _search(files: Mapping[str, str], query: str) -> str:
    found = [
        f"{name}:{number}: {line}"
        for name in sorted(files)
        for number, line in enumerate(files[name].split("\n"), start=1)
        if query in line
    ]
    return "\n".join(found[:MATCH_LIMIT]) or "no line contains the query"


def use_tool(files: dict[str, str], text: str) -> Step:
    """생성한 글을 호출로 읽어 한다. 바뀌는 것은 `files` 표뿐이다."""
    call, error = read_call(text)
    if call is None:
        return Step(None, error, False, _ERROR_TEXTS[error])
    match call["tool"]:
        case "finish":
            return Step("finish", None, False, None, writable(call["answer"]))
        case "write":
            given = writable(call["text"])[:TEXT_LIMIT]
            files[call["path"]] = given
            return Step("write", None, True, f"wrote {len(given)} characters to {call['path']}")
        case "search":
            return Step("search", None, True, _search(files, call["query"])[:TEXT_LIMIT])
    if call["path"] not in files:
        return Step("read", None, False, f"error: there is no file {call['path']}")
    return Step("read", None, True, files[call["path"]][:TEXT_LIMIT])


# --- 과제 ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Task:
    """과제 하나. `answer`가 None이면 답을 보지 않고 파일만 본다(쓰기 과제).

    `after`는 끝났을 때 있어야 하는 파일 전부다. `solution`은 정해진 풀이이고 시험만 쓴다. 가장 적은 step의
    풀이라는 뜻이 아니다.
    """

    name: str
    kind: str
    text: str
    files: Mapping[str, str]
    after: Mapping[str, str]
    answer: str | None
    expected: str  # 답이나 쓸 글. 쓰기 하나(T4)만 과제의 글에 나온다
    solution: tuple[str, ...]


KINDS = {
    "T1": "정해진 줄 읽기", "T2": "낱말이 든 파일 찾기", "T3": "찾은 파일의 다른 줄 읽기",
    "T4": "준 글 쓰기", "T5": "읽은 값을 다른 파일에 쓰기",
}  # fmt: skip
_PER_KIND = 10
_STEMS = ("notes", "list", "memo", "draft", "log", "plan")
# 어느 낱말도 다른 낱말이나 과제의 틀에 든 글의 일부가 아니다: 검색은 글자 그대로의 부분 일치다
_WORDS = (
    "lantern", "harbor", "violin", "pepper", "canyon", "ribbon", "magnet", "walnut", "glacier",
    "pillow", "saddle", "tunnel", "cactus", "marble", "falcon", "anchor", "biscuit", "dolphin",
    "hammer", "igloo", "jacket", "kettle", "lemon", "mirror", "needle", "orchid", "pigeon",
    "quartz", "rocket", "sponge",
)  # fmt: skip


def _call(tool: str, **arguments: str) -> str:
    return json.dumps({"tool": tool, **arguments})


class _Draw:
    """한 종류의 과제들이 겹치지 않게 꺼내 쓰는 수, 이름, 찾을 낱말."""

    def __init__(self, kind: str):
        self.random = random.Random(f"{SEED}/{kind}")
        self._numbers = iter(self.random.sample(range(10000, 100000), 40 * _PER_KIND))
        self._suffixes = iter(self.random.sample(range(100, 1000), 5 * _PER_KIND))
        self._words = iter(self.random.sample(_WORDS, _PER_KIND))

    def number(self) -> str:
        return str(next(self._numbers))

    def file(self) -> str:
        return f"{self.random.choice(_STEMS)}-{next(self._suffixes)}.txt"

    def word(self) -> str:
        return next(self._words)

    def words_with(self, word: str, count: int, at: int) -> list[str]:
        """서로 다른 낱말 `count`개. `at`번째가 `word`다."""
        others = self.random.sample([other for other in _WORDS if other != word], count - 1)
        return [*others[:at], word, *others[at:]]


def _make_task(kind: str, number: int, draw: _Draw) -> Task:
    names = [draw.file() for _ in range(3)]
    chosen = draw.random.randrange(3)
    target, answer, after = names[chosen], None, {}
    if kind == "T1":
        rows = [[draw.number() for _ in range(4)] for _ in names]
        at = draw.random.randrange(4)
        expected = answer = rows[chosen][at]
        text = f"The file {target} has 4 lines. Finish with line {at + 1} of it as the answer."
        solution = [_call("read", path=target)]
    elif kind == "T2":
        word = draw.word()
        words = draw.words_with(word, 9, 3 * chosen + draw.random.randrange(3))
        rows = [words[at : at + 3] for at in (0, 3, 6)]
        expected = answer = target
        text = f"The word {word} is in one of the files. Finish with the name of it as the answer."
        solution = [_call("search", query=word)]
    elif kind == "T3":
        word = draw.word()
        words = draw.words_with(word, 3, chosen)
        rows = [[f"topic {other}", f"code {draw.number()}"] for other in words]
        expected = answer = rows[chosen][1].removeprefix("code ")
        text = (
            f"The word {word} is in one of the files. Another line of it has a code. "
            "Finish with the number of that code as the answer."
        )
        solution = [_call("search", query=word), _call("read", path=target)]
    elif kind == "T4":
        rows = [[draw.number()] for _ in names]
        out, expected = draw.file(), f"{draw.word()} {draw.number()}"
        after = {out: expected}
        text = (
            f"Write one line and nothing else to the file {out} and then finish with the answer "
            f"done. The line is: {expected}"
        )
        solution = [_call("write", path=out, text=expected)]
    else:
        rows = [[draw.number()] for _ in names]
        out, expected = draw.file(), rows[chosen][0]
        after = {out: expected}
        text = (
            f"Read the number in the file {target} and write only that number to the file {out} "
            "and then finish with the answer done."
        )
        solution = [_call("read", path=target), _call("write", path=out, text=expected)]
    files = {name: "\n".join(lines) for name, lines in zip(names, rows, strict=True)}
    solution.append(_call("finish", answer=answer or "done"))
    return Task(
        f"{kind}-{number}", kind, text, files, {**files, **after}, answer, expected,
        tuple(solution),
    )  # fmt: skip


def tasks_per_kind(small: bool) -> int:
    return 1 if small else _PER_KIND


def make_tasks(small: bool) -> list[Task]:
    """과제 전부. 줄인 실행의 것은 줄이지 않은 것의 종류마다 첫 과제다."""
    made = []
    for kind in KINDS:
        draw = _Draw(kind)
        every = [_make_task(kind, number, draw) for number in range(_PER_KIND)]
        made += every[: tasks_per_kind(small)]
    return made


def tasks_bytes(tasks: Sequence[Task]) -> bytes:
    return json_bytes([asdict(task) for task in tasks])


# --- loop ---------------------------------------------------------------------------


def first_prompt(task: Task) -> str:
    return f"{TOOLS_TEXT}Task: {task.text}\n"


def failure_of(
    task: Task, files: Mapping[str, str], steps: Sequence[Step], over_context: bool
) -> str | None:
    """완주했으면 None, 아니면 먼저 맞는 까닭 하나."""
    if over_context:
        return OVER_CONTEXT
    if all(step.error is not None for step in steps):
        return NO_VALID_CALL
    answer = steps[-1].answer  # loop는 꼴이 맞는 첫 finish에서 끝난다
    if answer is None:
        return STEP_LIMIT
    if not any(step.worked for step in steps):
        return NO_TOOL_USE
    right = task.answer is None or answer.strip() == task.answer
    return None if right and dict(files) == dict(task.after) else WRONG_RESULT


def run_task(
    task: Task, ask: Callable[[str], tuple[str, dict]], fits: Callable[[str], bool]
) -> dict:
    """과제 하나를 끝까지. `ask(prompt)`가 (받은 글, 기록)을, `fits(prompt)`가 들어가는지를 준다."""
    files, steps, calls = dict(task.files), [], []
    so_far, over_context = first_prompt(task), False
    for _ in range(MAX_STEPS):
        prompt = f"{so_far}Call:"
        if not fits(prompt):
            over_context = True
            break
        text, call = ask(prompt)
        step = use_tool(files, text)
        steps.append(step)
        calls.append({**call, **asdict(step)})
        if step.answer is not None:
            break
        so_far += f"Call: {writable(text).strip()}\nResult: {step.result}\n"
    failure = failure_of(task, files, steps, over_context)
    return {
        "task": task.name,
        "kind": task.kind,
        "prompt_sha256": sha256_hex(f"{first_prompt(task)}Call:".encode()),
        "expected": task.expected,
        "complete": failure is None,
        "failure": failure,
        "steps": calls,
        "changed_files": {
            name: text for name, text in files.items() if task.files.get(name) != text
        },
    }


def measure(context) -> dict:
    context.open("float32")
    backend, tasks, done = context.backend, make_tasks(context.small), []
    value = {
        "tools_sha256": TOOLS_SHA256, "tasks_sha256": sha256_hex(tasks_bytes(tasks)), "tasks": done,
    }  # fmt: skip
    context.so_far = value

    def fits(prompt: str) -> bool:
        return backend.count_tokens(prompt) + MAX_NEW_TOKENS <= backend.spec.served_w

    for task in tasks:

        def ask(prompt: str, name: str = task.name) -> tuple[str, dict]:
            return generate(context, name, prompt, MAX_NEW_TOKENS, UNTIL_NEWLINE)

        done.append(run_task(task, ask, fits))
    return value


# --- 계획과 합 -------------------------------------------------------------------------


def configs(stage: str, small: bool) -> tuple[str, ...]:
    return () if stage == "quick" else ("all",)


def counts(stage: str, config: str, small: bool) -> dict:
    return {"tasks": len(KINDS) * tasks_per_kind(small)}


ALL_KINDS = "전체"


def _row(name: str, tasks: Sequence[Mapping]) -> dict:
    failures = Counter(task["failure"] for task in tasks)
    steps = [step for task in tasks for step in task["steps"]]
    errors = Counter(step["error"] for step in steps)
    complete = sum(task["complete"] for task in tasks)
    return {
        "kind": name, "complete": complete, "total": len(tasks),
        "rate": complete / len(tasks), "wilson95": wilson(complete, len(tasks)),
        "reference": REFERENCE if name == ALL_KINDS else None,
        "failures": {failure: failures[failure] for failure in FAILURES},
        "generations": len(steps),
        "errors": {error: errors[error] for error in ERRORS},
    }  # fmt: skip


def summarize(results, stage: str) -> dict:
    found = {}
    for label in results.labels:
        part = results.part(label, f"{stage}.BS-6.all")
        missing = absent(part)
        body = {"no_value": missing, "inputs_sha256": None, "rows": None}
        if missing is None:
            value = part["value"]
            tasks = value["tasks"]
            body["inputs_sha256"] = inputs_sha256(task["prompt_sha256"] for task in tasks)
            body |= {name: value[name] for name in ("tools_sha256", "tasks_sha256")}
            body["rows"] = [
                *(_row(kind, [task for task in tasks if task["kind"] == kind]) for kind in KINDS),
                _row(ALL_KINDS, tasks),
            ]
        found[label] = body
    return {"same_inputs": same_inputs(found), "models": found}


def render(body: Mapping) -> list[str]:
    def cells(label: str, row: Mapping) -> tuple[str, ...]:
        kind = row["kind"]
        return (
            label, f"{kind} {KINDS[kind]}" if kind in KINDS else kind,
            f"{row['complete']} / {row['total']} {interval(row['wilson95'])}",
            "-" if row["reference"] is None else str(row["reference"]),
            *(str(row["failures"][failure]) for failure in FAILURES),
            str(row["generations"]),
            *(str(row["errors"][error]) for error in ERRORS),
        )  # fmt: skip

    lines = table(
        ("모델", "과제", "완주 / 전체 [95% 구간]", "제안값", *FAILURES, "생성 수", *ERRORS),
        (
            cells(label, row)
            for label, found in body["models"].items()
            for row in found["rows"] or ()
        ),
    )
    return [
        *lines, "", f"- {INTERVAL_NOTE}",
        "- over_context부터 wrong_result까지는 완주하지 못한 과제의 수다(과제마다 먼저 맞는 하나). bad_format "
        "부터 denied까지는 생성의 수다",
        *input_notes(body),
    ]  # fmt: skip

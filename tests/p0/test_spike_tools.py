"""기반 선택 실험의 BS-6(도구 loop): 도구, 호출의 읽기, 과제, 완주와 실패의 까닭.

모델 자리에는 정한 글을 내는 대역을 끼운다. 실제 모델이 loop를 도는지는 여기서 보이지 않는다.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import replace

import pytest

from experiments.p0.spike import tools
from fcl.contracts.canon import json_bytes
from tests.p0.test_spike_formats import SURROGATE, Speaking, measure, results_of, saying

STEPS = {"T1": 2, "T2": 2, "T3": 3, "T4": 2, "T5": 3}
KINDS = tuple(STEPS)


def call(tool, **arguments):
    return json.dumps({"tool": tool, **arguments})


def by_kind(kind):
    return next(task for task in tools.make_tasks(True) if task.kind == kind)


def run(task, *texts, limit=None):
    """과제 하나를 정한 글로 돈다. (결과, 받은 prompt들)을 돌려준다."""
    left, prompts = list(texts), []

    def ask(prompt):
        prompts.append(prompt)
        return left.pop(0), {"text": "", "end": "newline"}

    return tools.run_task(task, ask, lambda prompt: limit is None or len(prompts) < limit), prompts


def solver(tasks):
    """과제마다 정해진 풀이를 차례로 내는 대역의 답."""
    left = {task.text: list(task.solution) for task in tasks}

    def say(prompt):
        (text,) = [text for text in left if f"Task: {text}\n" in prompt]
        return left[text].pop(0), "eos"

    return say


# --- 도구 -----------------------------------------------------------------------------


def test_the_tools_work_on_the_table_only():
    files = {"b.txt": "one\ntwo", "a.txt": "two\nthree"}
    assert tools.use_tool(files, call("read", path="b.txt")).result == "one\ntwo"
    found = tools.use_tool(files, call("search", query="two"))
    assert (found.result, found.worked) == ("a.txt:1: two\nb.txt:2: two", True)
    wrote = tools.use_tool(files, call("write", path="c.txt", text="new"))
    assert (wrote.worked, files["c.txt"]) == (True, "new")
    tools.use_tool(files, call("write", path="b.txt", text="x"))
    assert files == {"a.txt": "two\nthree", "b.txt": "x", "c.txt": "new"}


def test_a_missing_file_is_a_right_call_without_a_result():
    step = tools.use_tool({}, call("read", path="a.txt"))
    assert (step.error, step.worked, step.tool) == (None, False, "read")
    assert step.result.startswith("error:")


def test_search_gives_at_most_five_lines_and_nothing_found_is_a_result():
    files = {"a.txt": "\n".join(f"row {n}" for n in range(9))}
    step = tools.use_tool(files, call("search", query="row"))
    assert step.result.split("\n") == [f"a.txt:{n}: row {n - 1}" for n in range(1, 6)]
    nothing = tools.use_tool(files, call("search", query="Row"))
    assert (nothing.error, nothing.worked) == (None, True)
    empty = tools.use_tool(files, call("search", query=""))
    assert (empty.error, empty.worked) == ("bad_argument", False)
    assert "row" not in empty.result


def test_texts_have_a_limit():
    files = {"a.txt": "y" * 3000}
    assert tools.use_tool(files, call("read", path="a.txt")).result == "y" * 2000
    assert len(tools.use_tool(files, call("search", query="y")).result) == 2000
    tools.use_tool(files, call("write", path="b.txt", text="z" * 2001))
    assert files["b.txt"] == "z" * 2000


@pytest.mark.parametrize("name", ["Notes.txt", "a/b.txt", "a" * 65, "", "a.txt\n", "../a"])
@pytest.mark.parametrize("tool", ["read", "write"])
def test_a_name_outside_the_rule_is_denied(name, tool):
    files, extra = {"a.txt": "x"}, {"text": "y"} if tool == "write" else {}
    step = tools.use_tool(files, call(tool, path=name, **extra))
    assert (step.error, step.worked, files) == ("denied", False, {"a.txt": "x"})


def test_the_longest_name_is_accepted():
    files = {}
    assert tools.use_tool(files, call("write", path="a" * 64, text="")).worked
    assert files == {"a" * 64: ""}


@pytest.mark.parametrize(
    "text, error",
    [
        ("", "bad_format"),
        ("read a.txt", "bad_format"),
        ('{"tool": "read", "path": "a.txt"', "bad_format"),
        ('{"tool": "read", "path": "a.txt"} ok', "bad_format"),
        ('{"tool": "read", "path": "a.txt", "path": "b.txt"}', "bad_format"),
        ('{"tool": "finish", "answer": "' + SURROGATE + '"}', "bad_format"),
        ('["read", "a.txt"]', "bad_format"),
        ('{"path": "a.txt"}', "bad_format"),
        ('{"tool": "list"}', "unknown_tool"),
        ('{"tool": ["read"], "path": "a.txt"}', "unknown_tool"),
        ('{"tool": "read"}', "bad_argument"),
        ('{"tool": "read", "path": "a.txt", "line": "1"}', "bad_argument"),
        ('{"tool": "read", "path": 1}', "bad_argument"),
        ('{"tool": "finish"}', "bad_argument"),
        ('{"tool": "finish", "answer": 48213}', "bad_argument"),
        (' {"tool": "read", "path": "a.txt"}\n', None),
        ('{"tool": "finish", "answer": ""}', None),
    ],
)
def test_how_a_call_is_read(text, error):
    step = tools.use_tool({"a.txt": "x"}, text)
    assert step.error == error
    assert error is None or step.result.startswith("error:")


def test_an_escaped_surrogate_stays_writable():
    """JSON의 `\\ud800`은 읽히지만 UTF-8로 옮길 수 없다. 뒤의 prompt와 part에 그대로 들면 안 된다."""
    task = by_kind("T4")
    (out,) = task.after.keys() - task.files.keys()
    texts = [call("write", path=out, text=SURROGATE), call("read", path=out),
             call("finish", answer=SURROGATE)]  # fmt: skip
    assert texts[0].isascii()  # json.dumps가 `\\ud800`으로 적는다
    result, prompts = run(task, *texts)
    json_bytes(result)
    assert [prompt.encode() for prompt in prompts]
    assert result["failure"] == "wrong_result"


# --- 과제 -----------------------------------------------------------------------------


def test_the_tasks_are_the_same_every_time():
    tasks = tools.make_tasks(False)
    assert Counter(task.kind for task in tasks) == dict.fromkeys(KINDS, 10)
    assert tools.tasks_bytes(tasks) == tools.tasks_bytes(tools.make_tasks(False))
    assert tools.make_tasks(True) == [task for task in tasks if task.name.endswith("-0")]


def test_the_expected_values_differ_and_are_not_in_the_first_prompt():
    tasks = tools.make_tasks(False)
    for kind in KINDS:
        mine = [task for task in tasks if task.kind == kind]
        assert len({task.expected for task in mine}) == 10
        assert len({task.text for task in mine}) == 10  # 같은 물음에 답이 둘인 과제가 없다
        for task in mine:
            assert (task.expected in tools.first_prompt(task)) == (kind == "T4")


def test_the_example_does_not_name_a_file_of_a_task():
    names = {name for task in tools.make_tasks(False) for name in (*task.files, *task.after)}
    assert "example.txt" in tools.TOOLS_TEXT
    assert not [name for name in names if name in tools.TOOLS_TEXT]
    assert all(tools._FILE_NAME.fullmatch(name) for name in names)


def test_a_word_is_in_one_line_only():
    for task in tools.make_tasks(False):
        for text in task.solution:
            wanted = json.loads(text)
            if wanted["tool"] == "search":
                found = tools.use_tool(dict(task.files), text).result.split("\n")
                assert len(found) == 1 and wanted["query"] in found[0]


def test_the_agreed_solution_completes_every_task(tmp_path, monkeypatch):
    """파일 시스템에 닿지 않는다: 빈 작업 폴더와 임시 폴더가 빈 채로 남는다."""
    places = [tmp_path / "cwd", tmp_path / "temporary"]
    for place in places:
        place.mkdir()
    monkeypatch.chdir(places[0])
    monkeypatch.setenv("TMPDIR", str(places[1]))
    monkeypatch.setattr("tempfile.tempdir", None)
    value, context = measure([], "long.BS-6.all", solver(tools.make_tasks(False)))
    assert [(task["complete"], task["failure"]) for task in value["tasks"]] == [(True, None)] * 50
    for task in value["tasks"]:
        assert len(task["steps"]) == STEPS[task["kind"]]
    assert {(limit, rule) for _, limit, rule in context.backend.asked} == {
        (96, "newline-after-text")
    }
    assert len(context.backend.asked) == 10 * (2 + 2 + 3 + 2 + 3)
    assert [list(place.iterdir()) for place in places] == [[], []]
    json_bytes(value)


# --- loop와 완주 ------------------------------------------------------------------------


def test_the_prompt_holds_the_calls_and_the_results_so_far():
    task = by_kind("T5")
    read, write, finish = task.solution
    _, prompts = run(task, read, write, finish)
    start = f"{tools.TOOLS_TEXT}Task: {task.text}\n"
    (out,) = task.after.keys() - task.files.keys()
    after_read = f"{start}Call: {read}\nResult: {task.expected}\n"
    assert prompts == [
        f"{start}Call:", f"{after_read}Call:",
        f"{after_read}Call: {write}\nResult: wrote 5 characters to {out}\nCall:",
    ]  # fmt: skip


def test_the_sixth_generation_can_finish_and_there_is_no_seventh():
    task = by_kind("T1")
    read, finish = task.solution
    result, prompts = run(task, "what", read, "", read, "{", finish)
    assert (result["complete"], len(prompts)) == (True, 6)
    assert [step["error"] for step in result["steps"]] == [
        "bad_format", None, "bad_format", None, "bad_format", None,
    ]  # fmt: skip
    result, prompts = run(task, *[read] * 6, finish)
    assert (result["complete"], result["failure"], len(prompts)) == (False, "step_limit", 6)


def test_the_loop_ends_at_the_first_right_finish():
    task = by_kind("T1")
    read, finish = task.solution
    wrong = call("finish", answer="no")
    result, prompts = run(task, read, wrong, finish)
    assert (result["failure"], len(prompts)) == ("wrong_result", 2)


def test_the_answer_is_compared_without_the_spaces_around_it():
    task = by_kind("T1")
    result, _ = run(task, task.solution[0], call("finish", answer=f" {task.expected}\n"))
    assert result["complete"]
    result, _ = run(task, task.solution[0], call("finish", answer=f"It is {task.expected}"))
    assert result["failure"] == "wrong_result"


def test_what_is_not_complete():
    t1, t4 = by_kind("T1"), by_kind("T4")
    write, finish = t4.solution
    other = next(iter(t4.files))

    result, _ = run(t4, finish)
    assert (result["complete"], result["failure"]) == (False, "no_tool_use")
    # 읽기만 하고 쓰지 않았다
    result, _ = run(t4, call("read", path=other), finish)
    assert result["failure"] == "wrong_result"
    # 맞는 글을 쓰고 다른 파일도 바꿨다
    result, _ = run(t4, write, call("write", path=other, text="x"), finish)
    assert result["failure"] == "wrong_result"
    assert set(result["changed_files"]) == {other, json.loads(write)["path"]}
    # 맞는 글을 쓰고 과제에 없는 파일을 만들었다
    result, _ = run(t4, write, call("write", path="extra.txt", text=""), finish)
    assert result["failure"] == "wrong_result"
    # 맞게 썼지만 finish가 없다
    result, _ = run(t4, *[write] * 6)
    assert result["failure"] == "step_limit"
    # 도구 없이 기대값을 맞힌 finish
    result, _ = run(t1, t1.solution[-1])
    assert result["failure"] == "no_tool_use"
    # 없는 파일만 읽었다: 올바른 호출이지만 오류가 아닌 결과는 없다
    result, _ = run(t1, call("read", path="none.txt"), t1.solution[-1])
    assert result["failure"] == "no_tool_use"
    # 읽기 과제에서 답은 맞지만 파일을 바꿨다
    result, _ = run(t1, call("write", path="extra.txt", text="x"), t1.solution[-1])
    assert result["failure"] == "wrong_result"
    # answer가 숫자인 finish만 여섯 번
    result, prompts = run(t1, *['{"tool": "finish", "answer": 48213}'] * 6)
    assert (result["failure"], len(prompts)) == ("no_valid_call", 6)
    assert [step["error"] for step in result["steps"]] == ["bad_argument"] * 6


def test_a_prompt_that_does_not_fit_is_not_sent():
    task = by_kind("T1")
    result, prompts = run(task, task.solution[0], limit=1)
    assert (result["failure"], len(prompts), len(result["steps"])) == ("over_context", 1, 1)


def test_the_room_for_the_answer_is_part_of_the_limit():
    """대역의 token 수는 낱말의 수다. 첫 prompt와 96의 합이 한도와 같으면 들고 하나 넘으면 들지 않는다."""
    task = by_kind("T1")
    words = len(f"{tools.first_prompt(task)}Call:".split())
    for served_w, sent in ((words + 96, True), (words + 95, False)):

        class Narrow(Speaking):
            window = served_w

            def __init__(self, spec, *args, **kwargs):
                super().__init__(replace(spec, served_w=self.window), *args, **kwargs)

        value, _ = measure([], "long.BS-6.all", lambda p: ("", "eos"), is_small=True, make=Narrow)
        first = value["tasks"][0]
        assert (first["task"], bool(first["steps"])) == ("T1-0", sent)
        assert first["failure"] == "over_context"  # 들었어도 다음 prompt는 넘는다


# --- 실패의 까닭과 합 ---------------------------------------------------------------------


def _outcome(say):
    value, _ = measure([], "long.BS-6.all", say)
    body = tools.summarize(results_of({("m0", "long.BS-6.all"): value}), "long")
    return body, body["models"]["m0"]["rows"][-1]


def test_a_model_that_cannot_call_a_tool_is_a_result():
    body, total = _outcome(lambda prompt: ("I will read the file.", "short"))
    assert (total["kind"], total["complete"], total["total"]) == ("전체", 0, 50)
    assert total["failures"] == {
        "over_context": 0, "no_valid_call": 50, "step_limit": 0, "no_tool_use": 0,
        "wrong_result": 0,
    }  # fmt: skip
    assert (total["generations"], total["errors"]["bad_format"]) == (300, 300)


def test_the_failures_and_the_completed_tasks_add_up():
    """종류마다 다르게 답한다: T1은 읽고 나서 아무 글, T2는 도구 없이 틀린 답, T3은 도구를 쓰고 틀린 답,
    T4와 T5는 정해진 풀이다.
    """
    tasks = tools.make_tasks(False)
    solve = solver(tasks)
    files = {task.text: next(iter(task.files)) for task in tasks}
    kinds = {task.text: task.kind for task in tasks}
    wrong = call("finish", answer="no")

    def say(prompt):
        (text,) = [text for text in kinds if f"Task: {text}\n" in prompt]
        first = "Result:" not in prompt
        read = call("read", path=files[text])
        match kinds[text]:
            case "T1":
                return (read if first else "well"), "eos"
            case "T2":
                return wrong, "eos"
            case "T3":
                return (read if first else wrong), "eos"
        return solve(prompt)

    body, total = _outcome(say)
    rows = {row["kind"]: row for row in body["models"]["m0"]["rows"]}
    told = {
        kind: (row["complete"], [name for name, count in row["failures"].items() if count])
        for kind, row in rows.items()
    }
    assert told == {
        "T1": (0, ["step_limit"]), "T2": (0, ["no_tool_use"]), "T3": (0, ["wrong_result"]),
        "T4": (10, []), "T5": (10, []), "전체": (20, ["step_limit", "no_tool_use", "wrong_result"]),
    }  # fmt: skip
    for row in rows.values():
        assert row["complete"] + sum(row["failures"].values()) == row["total"]
    line = next(line for line in tools.render(body) if line.startswith("| m0 | 전체 |"))
    # T1 60, T2 10, T3 20, T4 20, T5 30
    assert line == (
        "| m0 | 전체 | 20 / 50 [0.276, 0.538] | 0.8 | 0 | 0 | 10 | 10 | 10 | 140 | 50 | 0 | 0 | 0 |"
    )


def test_the_part_keeps_what_was_said():
    value, _ = measure([], "long.BS-6.all", lambda p: ("nonsense", "short"), is_small=True)
    assert len(value["tasks"]) == 5
    step = value["tasks"][0]["steps"][0]
    assert (step["text"], step["end"], step["tokens_out"]) == ("nonsense", "newline", 2)
    assert step["prompt_sha256"] == value["tasks"][0]["prompt_sha256"]
    assert value["tools_sha256"] == tools.TOOLS_SHA256


def test_saying_runs_out():
    """대역이 정한 답보다 많이 불리면 조용히 지나가지 않는다."""
    with pytest.raises(IndexError):
        saying()("prompt")

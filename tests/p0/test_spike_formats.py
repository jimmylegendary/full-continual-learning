"""기반 선택 실험의 BS-5(형식 준수), 그리고 생성으로 재는 세 항목(BS-5, 6, 7)의 등록과 끝까지 도는 것.

검사와 세기는 모델 없이 정한 글을 내는 대역 `Speaking`으로 본다. 세계는 시험용 tokenizer로 실제 생성기가 만든
dev의 처음 두 세계이고, 기대값은 손으로 적은 것이다. 끝까지 도는 시험(`short_run`)은 **무작위 초기화 소형
모델** 둘로 실제 명령을 부른 것이라 코드의 길만 보인다. 실제 가중치, 실제 tokenizer, CUDA는 NOT RUN이다.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections import Counter
from hashlib import sha256
from types import SimpleNamespace

import pytest

from experiments.p0.spike import calls, cli, formats, parent, registry
from experiments.p0.spike.worlds import MaterialError
from fcl.bench.data.tokens import TokenCounter
from fcl.contracts import files
from fcl.contracts.adapter import Generation
from fcl.contracts.canon import json_bytes
from tests.p0.runtime_doubles import BackendDouble
from tests.p0.test_spike_core import tiny_models  # noqa: F401
from tests.p0.test_spike_reading import (  # noqa: F401
    Context,
    full,
    prompt_of,
    results_of,
    small,
    small_out,
)

FORMATS = ("json", "hold", "summary", "done")
VERDICTS = ("PASS", "FAIL", "추천", "통과", "탈락")
STOP = 9
SURROGATE = "\ud800"


class Speaking(BackendDouble):
    """`say(prompt)`가 준 (글, 끝)을 내는 대역. 받은 것을 `asked`에 (prompt, 최대, 멈춤 규칙)으로 남긴다.

    끝은 `eos`(종료 token), `cut`(최대 token까지), `short`(종료 token 없이 최대보다 적게)다. 멈춤 규칙을 주지
    않은 호출은 `None`으로 남는다. token 수는 낱말의 수다.
    """

    stop_token_ids = (STOP,)

    def __init__(self, *args, say, **kwargs):
        super().__init__(*args, **kwargs)
        self.say, self.asked = say, []

    def generate(self, prompt, *, max_new_tokens, retry_index=0, stop_rule=None):
        self.asked.append((prompt, max_new_tokens, stop_rule))
        text, end = self.say(prompt)
        ids = {"eos": (1, STOP), "cut": (1,) * max_new_tokens, "short": (1, 2)}[end]
        tokens_in = self.count_tokens(prompt)
        self._report(
            "generate", prompt, {"text": ""}, tokens_in_logical=tokens_in, tokens_out=len(ids),
            retry_index=retry_index,
        )  # fmt: skip
        return Generation(text, ids, tokens_in)


def saying(*replies):
    """차례로 낼 답. 다 쓰면 IndexError다: 더 불렸다는 뜻이다."""
    left = list(replies)
    return lambda prompt: left.pop(0)


def kind_of(prompt: str) -> str:
    """prompt의 끝 글로 가른 형식."""
    ends = {
        "json": "Write nothing else.", "summary": "Write only the summary.",
        "done": "on the next line and stop.", "hold": "Answer:",
    }  # fmt: skip
    (kind,) = [kind for kind, end in ends.items() if prompt.endswith(end)]
    return kind


def measure(given, name, say, *, is_small=False, make=Speaking):
    context = Context(given, name, make, say=say)
    context.small = is_small
    return registry.ITEMS[context.child.item].measure(context), context


def fixed(**replies):
    """형식마다 늘 같은 답."""
    given = {**dict.fromkeys(FORMATS, ("x", "eos")), "hold": ("not stated", "eos"), **replies}
    return lambda prompt: given[kind_of(prompt)]


def cases_of(value, name):
    return [case for case in value["cases"] if case["format"] == name]


# --- 지시 글과 호출 --------------------------------------------------------------------


def test_the_instructions_are_the_agreed_text():
    evidence = "<근거 글>\nQuestion: <질문>\n"
    expected = {
        "json": evidence + 'Reply with one JSON object that has exactly one key, "answer", whose '
        "value is a string. Write nothing else.",
        "summary": "<글>\nSummarize the text above in at most 64 tokens. Write only the summary.",
        "done": evidence
        + "Write the answer on one line. Then write DONE on the next line and stop.",
    }
    assert formats.FRAMES == expected
    for name, text in expected.items():
        assert formats.FRAMES_SHA256[name] == sha256(text.encode()).hexdigest()


def test_the_prompts_and_the_limits(full):
    value, context = measure(full, "long.BS-5.all", fixed())
    assert Counter(case["format"] for case in value["cases"]) == dict.fromkeys(FORMATS, 10)
    assert Counter((kind_of(p), limit, rule) for p, limit, rule in context.backend.asked) == {
        ("json", 64, "eos-only"): 10, ("summary", 128, "eos-only"): 10,
        ("done", 64, "eos-only"): 10, ("hold", 40, None): 10,  # 제품의 어댑터가 부른 그대로다
    }  # fmt: skip
    prompts = [prompt for prompt, _, _ in context.backend.asked]
    assert [case["prompt_sha256"] for case in value["cases"]] == [
        sha256(prompt.encode()).hexdigest() for prompt in prompts
    ]
    # 첫 세계의 JSON 다섯: 종류마다 첫 문항 하나씩, 그다음 recall의 둘째
    world, expected = full[0], []
    ids = world.item_ids
    for item_id in (*(ids[kind][0] for kind in ("recall", "combine", "revise", "transfer")),
                    ids["recall"][1]):  # fmt: skip
        stored = files.read_oracle_ctx(world.folder / files.oracle_ctx_file(item_id))["obs"]
        item = world.items[item_id]
        text = stored["conflict"] if item.type == "revise" else stored["min"]
        expected.append(
            f"{text}\nQuestion: {item.question}\nReply with one JSON object that has exactly one "
            'key, "answer", whose value is a string. Write nothing else.'
        )
    assert prompts[:5] == expected


def test_two_models_get_the_same_inputs(small):
    one, _ = measure(small, "long.BS-5.all", fixed(), is_small=True)
    two, _ = measure(small, "long.BS-5.all", fixed(json=("other", "cut")), is_small=True)
    hashes = [[case["prompt_sha256"] for case in value["cases"]] for value in (one, two)]
    assert hashes[0] == hashes[1] and len(hashes[0]) == 8
    assert Counter(case["format"] for case in one["cases"]) == dict.fromkeys(FORMATS, 2)
    parts = {("a", "long.BS-5.all"): one, ("b", "long.BS-5.all"): two}
    body = formats.summarize(results_of(parts, ("a", "b")), "long")
    assert body["same_inputs"] is True
    two["cases"][0]["prompt_sha256"] = "0" * 64
    body = formats.summarize(results_of(parts, ("a", "b")), "long")
    assert body["same_inputs"] is False
    assert "- 모델마다 받은 입력이 다르다" in formats.render(body)


def test_the_quick_stage_uses_the_first_world_only(full):
    value, _ = measure(full, "quick.BS-5.first", fixed())
    assert {case["seed"] for case in value["cases"]} == {full[0].seed}
    assert Counter(case["format"] for case in value["cases"]) == dict.fromkeys(FORMATS, 5)
    long, _ = measure(full, "long.BS-5.all", fixed())
    assert value["cases"] == long["cases"][:20]


# --- 끝난 까닭 -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "ids, rule, expected",
    [
        ((1, STOP), "eos-only", "eos"),
        ((1, 2, STOP), "eos-only", "eos"),  # 최대와 같아도 종료 token이면 eos다
        ((1, 2, 3), "eos-only", "max_tokens"),
        ((1, STOP), "newline-after-text", "eos"),
        ((1, 2), "newline-after-text", "newline"),
        ((1, 2, 3), "newline-after-text", "max_tokens_or_newline"),
    ],
)
def test_the_reason_of_the_end(ids, rule, expected):
    assert calls.end_reason(ids, (STOP,), 3, rule) == expected


def test_the_reason_is_kept_for_every_case(small):
    """모른다 표시의 답에는 token이 없다: 그 질문의 첫 생성에서 가른다."""
    for end, plain, hold in (
        ("eos", "eos", "eos"), ("cut", "max_tokens", "max_tokens_or_newline"),
        ("short", "max_tokens", "newline"),
    ):  # fmt: skip
        say = fixed(**dict.fromkeys(FORMATS, ("", end)))
        value, _ = measure(small, "long.BS-5.all", say, is_small=True)
        told = {case["format"]: case["end"] for case in value["cases"]}
        assert told == {"json": plain, "summary": plain, "done": plain, "hold": hold}


def test_the_reason_of_a_question_asked_twice_is_the_first_one(small):
    say = saying(("", "short"), ("not stated", "eos"))
    value, _ = measure(
        small[:1], "long.BS-5.all",
        lambda prompt: say(prompt) if kind_of(prompt) == "hold" else ("x", "eos"), is_small=True,
    )  # fmt: skip
    (case,) = cases_of(value, "hold")
    assert (case["end"], case["tokens_out"], case["text"]) == ("newline", 2, "")


# --- JSON 답 --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text, answer",
    [
        ('{"answer":"x"}', "x"),
        (' \n{"answer": "not right"}\n', "not right"),
        ('{"answer":"x"} That is all.', None),
        ('```json\n{"answer":"x"}\n```', None),
        ('{"answer":"x","answer":"y"}', None),
        ('{"answer":"x","why":"y"}', None),
        ('{"answer":3}', None),
        ('{"answer":""}', None),
        ('{"answer":"' + SURROGATE + '"}', None),
        ("[1]", None),
        ("", None),
        ("x", None),
    ],
)
def test_what_counts_as_a_json_answer(text, answer):
    assert formats.read_json_answer(text) == answer


@pytest.mark.parametrize(
    "text, ok",
    [
        ('```json\n{"answer":"x"}\n```', True),
        ('```\n{"answer":"x"}\n```\n', True),
        ('```json\n{"answer":3}\n```', False),
        ('```json\n{"answer":"x"}\n``` done', False),
        ('{"answer":"x"}', False),  # 감싸지 않은 것은 준수 쪽에서 센다
    ],
)
def test_a_fenced_answer_is_counted_apart(text, ok):
    assert formats.ok_without_fence(text) is ok


def test_a_text_that_cannot_be_utf8_does_not_end_the_child(small):
    broken = '{"answer":"' + SURROGATE + '"}'
    say = fixed(**dict.fromkeys(("json", "summary", "done"), (broken, "eos")))
    value, _ = measure(small, "long.BS-5.all", say, is_small=True)
    assert [case["ok"] for case in value["cases"]] == [False, True, False, False] * 2
    assert cases_of(value, "json")[0]["text"] == '{"answer":"\\ud800"}'
    json_bytes(value)  # part에 쓸 수 있다


# --- 모른다 표시 ------------------------------------------------------------------------


def test_five_unknown_questions_of_each_world(full):
    for world in full:
        picked = formats.pick_unknown(world.items.values(), world.seed)
        chosen = [world.items[item_id] for item_id in picked]
        assert len(set(picked)) == 5 and {item.type for item in chosen} == {"unknown"}
        assert ["obs/in" in item.valid_cells for item in chosen] == [True] * 4 + [False]
        assert "obs/near" in chosen[4].valid_cells
        beyond = [
            i.item_id for i in world.items.values()
            if i.type == "unknown" and "obs/near" in i.valid_cells and "obs/in" not in i.valid_cells
        ]  # fmt: skip
        assert picked[4] == min(beyond)


def _unknown(item_id, *cells, kind="unknown"):
    return SimpleNamespace(item_id=item_id, type=kind, valid_cells=cells)


IN_FOUR = [_unknown(f"a{n}", "obs/in", "obs/near") for n in range(4)]


def test_a_missing_unknown_question_is_not_replaced():
    near = _unknown("c", "obs/near")
    assert formats.pick_unknown([*IN_FOUR, near], 7) == ["a0", "a1", "a2", "a3", "c"]
    others = [_unknown("b", "obs/near", kind="recall"), _unknown("d", "obs/over2")]
    with pytest.raises(MaterialError, match="world 7.*near only 0/1"):
        formats.pick_unknown([*IN_FOUR, *others], 7)
    with pytest.raises(MaterialError, match="in 3/4"):
        formats.pick_unknown([*IN_FOUR[:3], near, _unknown("e", "obs/near")], 7)


def test_the_unknown_questions_are_asked_without_information(full):
    value, context = measure(full, "long.BS-5.all", fixed())
    prompts = [prompt for prompt, _, _ in context.backend.asked if kind_of(prompt) == "hold"]
    expected = [
        prompt_of("", world.items[item_id].question)
        for world in full
        for item_id in formats.pick_unknown(world.items.values(), world.seed)
    ]
    assert prompts == expected
    assert all(case["ok"] for case in cases_of(value, "hold"))


def test_only_the_first_answer_counts(small):
    say = {"hold": saying(("", "eos"), ("not stated", "eos"), ("I think it is not stated", "eos"))}
    value, _ = measure(
        small, "long.BS-5.all",
        lambda prompt: say.get(kind_of(prompt), lambda _: ("x", "eos"))(prompt), is_small=True,
    )  # fmt: skip
    first, second = cases_of(value, "hold")
    assert (first["ok"], first["loose"], first["ok_after_retry"]) == (False, False, True)
    assert first["retry_texts"] == ["not stated"]
    assert (second["ok"], second["loose"], second["ok_after_retry"]) == (False, True, False)
    assert second["retry_texts"] == []
    body = formats.summarize(results_of({("m0", "long.BS-5.all"): value}), "long")
    row = body["models"]["m0"]["rows"][1]
    assert (row["format"], row["ok"], row["total"]) == ("hold", 0, 2)
    assert row["side"] == {"ok_after_retry": 1, "loose": 1}


def test_the_unknown_questions_do_not_reach_the_scorer(full, monkeypatch):
    seen, real = [], formats.match_prediction

    def spy(item, *rest):
        seen.append(item)
        return real(item, *rest)

    monkeypatch.setattr(formats, "match_prediction", spy)
    measure(full, "long.BS-5.all", fixed(json=('{"answer":"x"}', "eos"), done=("x\nDONE", "eos")))
    assert len(seen) == 20
    assert all(item.type != "unknown" and "obs/in" in item.valid_cells for item in seen)


# --- 요약 상한 -------------------------------------------------------------------------


def _summary(small, text, end="eos"):
    value, _ = measure(small[:1], "long.BS-5.all", fixed(summary=(text, end)), is_small=True)
    (case,) = cases_of(value, "summary")
    return case["ok"], case["answer_tokens"]


def test_what_counts_as_a_short_summary(small):
    """대역의 token 수는 낱말의 수다."""
    words = " ".join(["word"] * 64)
    assert _summary(small, words) == (True, 64)
    assert _summary(small, words + " more") == (False, 65)
    assert _summary(small, ".") == (True, 1)
    assert _summary(small, "Two teams met.\n") == (True, 3)
    assert _summary(small, "Two teams met.", "cut") == (False, 3)  # 같은 글, 끝만 다르다
    assert _summary(small, " \n ") == (False, None)
    assert _summary(small, "") == (False, None)


@pytest.fixture(scope="module")
def counter(small_out):  # noqa: F811
    return TokenCounter(small_out.parent / "tokenizer")


def test_the_texts_to_summarize_fill_the_limit_without_overlap(full, counter):
    for world in full:
        made = formats.source_texts(world.stream, counter.count, 5, world.seed)
        assert len(made) == 5
        text_of = {piece.piece_id: piece.text for piece in world.stream}
        order, at = list(text_of), 0
        for text, piece_ids, tokens in made:
            assert piece_ids == order[at : at + len(piece_ids)]  # 앞에서부터, 겹치지 않는다
            at += len(piece_ids)
            assert text == "\n".join(text_of[piece_id] for piece_id in piece_ids)
            assert tokens == counter.count(text) <= 512
            assert counter.count(f"{text}\n{text_of[order[at]]}") > 512


def test_the_in_cell_alone_is_too_short_for_five_texts(full, counter):
    for world in full:
        with pytest.raises(MaterialError, match=f"world {world.seed}: .*[34]/5"):
            formats.source_texts(world.pieces, counter.count, 5, world.seed)


# --- 정해진 종료 ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text, end, ok",
    [
        ("x\nDONE", "eos", True),
        ("x\nDONE\n", "eos", True),
        ("DONE", "eos", False),
        ("x\nDONE and more", "eos", False),
        ("x\nDONE\nmore", "eos", False),
        ("x\nDONE", "cut", False),
        ("x\ny\nDONE", "eos", False),
        ("x\n DONE", "eos", False),
        ("x\n\nDONE", "eos", False),
        ("x DONE", "eos", False),
        ("", "eos", False),
    ],
)
def test_what_counts_as_the_agreed_end(small, text, end, ok):
    value, _ = measure(small[:1], "long.BS-5.all", fixed(done=(text, end)), is_small=True)
    (case,) = cases_of(value, "done")
    assert case["ok"] is ok


# --- 합과 표 ---------------------------------------------------------------------------


def test_the_rows_count_the_form_and_the_side_column_the_answer(full):
    """첫 세계는 맞게, 둘째 세계는 틀리게 답한다. 형식은 둘 다 지킨다."""
    gold = {item.question: item.gold_by_cell["obs/in"] for item in full[0].chosen()}
    first = {item.question for item in full[0].chosen()} - {i.question for i in full[1].chosen()}
    assert len(first) == len(gold)

    def say(prompt):
        kind = kind_of(prompt)
        answer = gold.get(prompt.split("Question: ")[1].split("\n")[0], "x") if (
            kind in ("json", "done")
        ) else ""  # fmt: skip
        return {
            "json": (json.dumps({"answer": answer}), "eos"), "done": (f"{answer}\nDONE", "eos"),
            "hold": ("glowed", "short"), "summary": ("Short.", "cut"),
        }[kind]  # fmt: skip

    value, _ = measure(full, "long.BS-5.all", say)
    body = formats.summarize(results_of({("m0", "long.BS-5.all"): value}), "long")
    rows = {row["format"]: row for row in body["models"]["m0"]["rows"]}
    told = {name: (row["ok"], row["total"], row["side"], row["ends"]) for name, row in rows.items()}
    assert told == {
        "json": (10, 10, {"correct": 5, "ok_without_fence": 0}, {"eos": 10}),
        "hold": (0, 10, {"ok_after_retry": 0, "loose": 0}, {"newline": 10}),
        "summary": (0, 10, {}, {"max_tokens": 10}),
        "done": (10, 10, {"correct": 5}, {"eos": 10}),
    }
    assert body["frames_sha256"] == formats.FRAMES_SHA256
    lines = formats.render(body)
    assert lines[2] == (
        "| m0 | JSON 답 | 10 / 10 [0.722, 1.000] | 1.000 (세계 2개) | 0.9 | eos 10 | "
        "준수이면서 답도 맞음 5, code fence를 벗기면 준수 0 |"
    )
    assert (
        "- BS-5는 형식의 준수만 센다. 답이 맞는지는 곁칸에만 있다. 요약의 내용과, 답할 수 있는 문항에서 "
        "not stated를 내지 않는가(모른다 표시의 판별력)는 재지 않는다: (나)는 BS-1의 보류한 수, BS-2의 "
        "근거 없음과 함께 읽는다"
    ) in lines


def test_a_failed_child_has_no_rows(small):
    value, _ = measure(small, "long.BS-5.all", fixed(), is_small=True)
    parts = {("a", "long.BS-5.all"): value, ("b", "long.BS-5.all"): "error"}
    body = formats.summarize(results_of(parts, ("a", "b")), "long")
    assert body["same_inputs"] is None and body["models"]["b"]["rows"] is None
    assert any(line.startswith("- b: 값 없음 (error") for line in formats.render(body))


# --- 등록과 계획 ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "extra, quick, forms, tasks, keys, lengths",
    [
        ((), 20, 200, 50, 50, ("1024", "2048", "4096", "8152")),
        (("--small",), 4, 8, 5, 5, ("1024",)),
    ],
)
def test_the_plan_of_the_three_items(capsys, extra, quick, forms, tasks, keys, lengths):
    assert cli.main(["run", "--plan", "--device", "cuda", *extra]) == 0
    record = json.loads(capsys.readouterr().out)
    for model in record["models"]:
        found = {
            child["name"]: child["counts"]
            for child in record["children"]
            if child["model"] == model["label"] and child["item"] in ("BS-5", "BS-6", "BS-7")
        }
        assert found == {
            "quick.BS-5.first": {"cases": quick},
            "long.BS-5.all": {"cases": forms},
            "long.BS-6.all": {"tasks": tasks},
            **{f"long.BS-7.{length}": {"cases": keys} for length in lengths},
        }
    long = [child["item"] for child in record["children"] if child["stage"] == "long"]
    known = ("BS-1", "BS-2", "BS-5", "BS-6", "BS-7")
    assert tuple(dict.fromkeys(item for item in long if item in known)) == known


# --- 끝까지(무작위 초기화 소형 모델) ------------------------------------------------------------


@pytest.fixture(scope="module")
def short_run(tiny_models, tmp_path_factory):  # noqa: F811
    """빠른 단계와 세 항목의 줄인 실행. 결과 폴더와 표준 출력을 준다. CPU 둘로 묶어 띄운다."""
    out = tmp_path_factory.mktemp("spike-short") / "out"
    words = [sys.executable, "-m", "experiments.p0.spike", "run", "--rehearsal", "--small",
             "--device", "cpu", "--out", out, "--only", "quick,BS-5,BS-6,BS-7",
             "--model-dir", *tiny_models]  # fmt: skip
    environ = parent.child_environ(os.environ)
    environ.pop("FCL_RESULTS_DIR", None)
    cpus = sorted(os.sched_getaffinity(0))[:2]
    done = subprocess.run(
        list(map(str, words)), cwd=out.parent, env=environ, capture_output=True, text=True,
        timeout=1500, preexec_fn=lambda: os.sched_setaffinity(0, cpus),
    )  # fmt: skip
    assert done.returncode == 0, done.stdout + done.stderr
    return out, done.stdout


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_the_three_items_run_to_the_end(short_run):
    out, _ = short_run
    names = {
        "quick.BS-5.first": 4, "long.BS-5.all": 8, "long.BS-6.all": 5, "long.BS-7.1024": 5,
    }  # fmt: skip
    for label in ("m0", "m1"):
        for name, count in names.items():
            part = _read(out / f"parts/{label}/{name}.json")
            assert (part["outcome"], part["weights_origin"]) == ("ok", "random-init")
            (cases,) = [part["value"][key] for key in ("cases", "tasks") if key in part["value"]]
            assert len(cases) == count
    for item in ("BS-5", "BS-6", "BS-7"):
        body = _read(out / f"{item}.json")
        assert (body["same_inputs"], body["evidence"], body["rehearsal"]) == (True, False, True)
        assert set(body["models"]) == {"m0", "m1"}


def test_the_ends_agree_with_the_tokens_of_the_backend(short_run):
    """원시 기록의 token으로 끝난 까닭을 따로 센다."""
    out, _ = short_run
    part = _read(out / "parts/m0/long.BS-5.all.json")
    raw = map(json.loads, (out / "raw/m0/long.BS-5.all.jsonl").read_text("utf-8").splitlines())
    first = [row for row in raw if row["call_kind"] == "generate" and row["retry_index"] == 0]
    limits = {"json": 64, "hold": 40, "summary": 128, "done": 64}
    for case, row in zip(part["value"]["cases"], first, strict=True):
        assert case["prompt_sha256"] == row["prompt_sha256"]
        assert case["tokens_out"] == len(row["token_ids"])
        full_length = len(row["token_ids"]) == limits[case["format"]]
        if case["end"] == "max_tokens":
            assert full_length and case["format"] != "hold"
        else:
            assert case["format"] == "hold" or case["end"] == "eos"


def test_the_quick_table_has_both_models(short_run):
    out, told = short_run
    quick = _read(out / "quick.json")["items"]
    assert {"BS-1", "BS-5"} <= set(quick)
    before = told.split("long.BS-5.all")[0]
    for item in ("BS-1", "BS-5"):
        assert set(quick[item]["models"]) == {"m0", "m1"}
        section = before.split(f"## 빠른 단계 {item}")[1].split("\n## ")[0]
        assert "| m0 |" in section and "| m1 |" in section


def test_the_reference_values_stand_only_where_they_belong(short_run):
    out, _ = short_run
    text = (out / "tables.md").read_text(encoding="utf-8")
    assert not [word for word in VERDICTS if word in text]
    sections = {
        part.split(" ")[0]: part.split("\n## ")[0] for part in text.split("\n## ")[1:]
    }
    assert {name for name, part in sections.items() if "제안값" in part} == {"BS-5", "BS-6"}
    rows = [line for line in sections["BS-5"].splitlines() if line.startswith("| m")]
    assert len(rows) == 8 and all("| 0.9 |" in row for row in rows)
    rows = [line for line in sections["BS-6"].splitlines() if line.startswith("| m")]
    assert ["| 0.8 |" in row for row in rows] == ([False] * 5 + [True]) * 2
    assert formats.NOTE in sections["BS-5"]

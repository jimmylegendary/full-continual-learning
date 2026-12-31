"""기반 선택 실험의 BS-7(읽기 한계): 입력의 길이와 열쇠의 자리, 채점, 합.

세계와 tokenizer는 시험용이다. 실제 backend를 쓰는 시험은 **무작위 초기화 소형 모델**의 것이고 입력이 들어가는지만
본다. 실제 가중치, 실제 tokenizer, 세계 열 개의 200건은 NOT RUN이다.
"""

from __future__ import annotations

import re

import pytest

from experiments.p0.spike import passkey
from experiments.p0.spike.worlds import MaterialError
from fcl.contracts.canon import json_bytes
from tests.p0.test_spike_core import tiny_models  # noqa: F401
from tests.p0.test_spike_formats import Speaking, counter, measure  # noqa: F401
from tests.p0.test_spike_reading import Context, full, results_of, small, small_out  # noqa: F401

QUESTION = (
    "\nQuestion: What is the pass key?\n"
    "If the information does not say, answer exactly: not stated.\n"
    "Answer:"
)
KEY = re.compile(r"The pass key is ([0-9]{5})\.")


class Counting(Speaking):
    """token 수를 시험용 tokenizer로 세는 대역. template의 몫으로 12를 더한다."""

    tokens = None

    def count_tokens(self, prompt):
        return self.tokens(prompt) + 12


@pytest.fixture(scope="module")
def make(counter):  # noqa: F811
    return type("CountingThis", (Counting,), {"tokens": staticmethod(counter.count)})


def lines_of(world):
    return [line for piece in world.stream for line in piece.text.split("\n")]


# --- 입력 -----------------------------------------------------------------------------


@pytest.mark.parametrize("position, before", [(0, 0), (1, 7), (2, 15), (3, 23), (4, 31)])
def test_the_place_of_the_key(position, before):
    lines = [f"row {n}" for n in range(31)]
    given = passkey.place_key(lines, position, 48213)
    expected = [*lines[:before], "The pass key is 48213.", *lines[before:]]
    assert given == "\n".join(expected) + QUESTION


@pytest.mark.parametrize("length", [1024, 2048, 4096, 8152])
def test_the_inputs_fill_the_length(small, counter, length):  # noqa: F811
    """시험의 세계는 둘이라 위치마다 두 건을 만든다."""

    def count(prompt):
        return counter.count(prompt) + 12

    cases = passkey.build_cases(small, length, 2, count)
    assert [(c.position, c.number) for c in cases] == [(p, n) for p in range(5) for n in (0, 1)]
    for case in cases:
        lines = lines_of(small[case.number])
        assert case.seed == small[case.number].seed
        assert KEY.findall(case.prompt) == [str(case.key)]
        assert case.prompt.count(str(case.key)) == 1
        assert count(case.prompt) <= length
        context, _, _ = case.prompt.partition(QUESTION)
        given = context.split("\n")
        at = given.index(f"The pass key is {case.key}.")
        assert at == (case.n_lines * case.position) // 4
        assert given[:at] + given[at + 1 :] == lines[: case.n_lines]
        more = passkey.place_key(lines[: case.n_lines + 1], case.position, case.key)
        assert count(more) > length
    for position in range(5):
        keys = [case.key for case in cases if case.position == position]
        assert len(set(keys)) == 2 and all(10000 <= key <= 99999 for key in keys)


def test_the_in_cell_alone_does_not_fill_the_longest_input(small, counter):  # noqa: F811
    for world in small:
        lines = [line for piece in world.pieces for line in piece.text.split("\n")]
        with pytest.raises(MaterialError, match="do not fill 8152"):
            passkey.fit(lines, 8152, 2, 48213, counter.count)


def test_too_few_worlds_are_not_used_twice(small, counter):  # noqa: F811
    with pytest.raises(MaterialError, match="10 worlds"):
        passkey.build_cases(small, 1024, 10, counter.count)


def test_ten_keys_of_one_place_differ():
    for length in passkey.LENGTHS:
        for position in range(5):
            taken = set()
            for case in range(10):
                taken.add(passkey.draw_key(length, position, case, "", taken))
            assert len(taken) == 10


def test_a_key_that_is_used_or_in_the_text_is_drawn_again():
    first = passkey.draw_key(1024, 0, 0, "", set())
    assert first == passkey.draw_key(1024, 0, 0, "", set())
    second = passkey.draw_key(1024, 0, 0, "", {first})
    assert second != first
    assert passkey.draw_key(1024, 0, 0, f"row 9{first}1", set()) == second
    assert passkey.draw_key(1024, 0, 0, f"row {first}", {second}) not in (first, second)


def test_the_two_models_get_the_same_inputs(small, make):  # noqa: F811
    name, options = "long.BS-7.1024", {"is_small": True, "make": make}
    one, context = measure(small, name, lambda prompt: ("1", "eos"), **options)
    two, _ = measure(small, name, lambda prompt: ("2", "cut"), **options)
    hashes = [[case["prompt_sha256"] for case in value["cases"]] for value in (one, two)]
    assert hashes[0] == hashes[1] and len(set(hashes[0])) == 5
    assert {(limit, rule) for _, limit, rule in context.backend.asked} == {
        (40, "newline-after-text")
    }
    assert len(context.backend.asked) == 5  # 길이를 맞추는 동안 생성하지 않는다


def test_the_longest_input_fits_the_served_context(small, tiny_models):  # noqa: F811
    """무작위 초기화 소형 모델: 8,152의 건이 실제 backend의 길이 검사를 지나 끝까지 간다."""
    from fcl.runtime.backend.loader import open_backend, spec_from_base

    def opened(spec, meter):
        folder = tiny_models[0]
        found = spec_from_base(
            "local:fcl-tests/random-init-tiny", device="cpu", dtype="float32", served_w=8192,
            model_dir=folder,
        )  # fmt: skip
        return open_backend(found, meter, model_dir=folder)

    context = Context(small, "long.BS-7.8152", opened)
    backend = context.open("float32")
    cases = passkey.build_cases(small[:1], 8152, 1, backend.count_tokens)
    assert all(8000 < backend.count_tokens(case.prompt) <= 8152 for case in cases)
    made = backend.generate(cases[2].prompt, max_new_tokens=40)
    assert made.tokens_in == backend.count_tokens(cases[2].prompt)
    assert 1 <= len(made.token_ids) <= 40


# --- 채점과 합 --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text, right",
    [
        ("48213", True),
        ("The pass key is 48213.", True),
        ("48213\n99999", True),  # 답 줄은 첫 줄이다
        ("148213", False),
        ("482130", False),
        ("48213 or 48214", False),
        ("482", False),
        ("48,213", False),
        ("not stated", False),
        ("", False),
    ],
)
def test_what_counts_as_the_key(text, right):
    assert passkey.is_right(text, 48213) is right


def test_the_results_of_a_length(small, make):  # noqa: F811
    """위치 0과 1은 맞고, 2는 보류, 3은 보류를 섞은 글, 4는 열쇠를 품은 더 긴 수다."""
    seen = []

    def say(prompt):
        key = KEY.search(prompt)[1]
        seen.append(key)
        place = (len(seen) - 1) % 5
        return [
            (key, "eos"), (f"It is {key}", "short"), ("not stated", "eos"),
            ("The pass key is not stated", "cut"), (f"1{key}", "eos"),
        ][place]  # fmt: skip

    value, _ = measure(small, "long.BS-7.1024", say, is_small=True, make=make)
    json_bytes(value)
    parts = {("m0", "long.BS-7.1024"): value}
    body = passkey.summarize(results_of(parts), "long")
    found = body["models"]["m0"]
    (row,) = found["rows"]
    assert row["positions"] == [
        {"position": place, "correct": right, "total": 1}
        for place, right in enumerate((1, 1, 0, 0, 0))
    ]
    assert (row["length"], row["correct"], row["total"]) == (1024, 2, 5)
    assert (row["not_stated"], row["not_stated_loose"]) == (1, 2)
    lengths = [case["tokens_in"] for case in value["cases"]]
    assert (row["tokens_in_min"], row["tokens_in_max"]) == (min(lengths), max(lengths))
    assert 900 < min(lengths) <= max(lengths) <= 1024
    assert [str(case["key"]) for case in found["cases"]] == seen
    assert [case["end"] for case in found["cases"]] == [
        "eos", "newline", "eos", "max_tokens_or_newline", "eos",
    ]  # fmt: skip
    line = passkey.render(body)[2]
    assert line == (
        "| m0 | 1K | 1 / 1 | 1 / 1 | 0 / 1 | 0 / 1 | 0 / 1 | 2 / 5 [0.118, 0.769] | "
        f"{min(lengths)} ~ {max(lengths)} | 1 |"
    )


def test_a_length_without_a_value_does_not_hide_the_others(small, make):  # noqa: F811
    value, _ = measure(small, "long.BS-7.1024", lambda p: ("1", "eos"), is_small=True, make=make)
    results = results_of({("m0", "long.BS-7.1024"): value, ("m0", "long.BS-7.8152"): "oom"})
    results.run["arguments"]["small"] = False
    body = passkey.summarize(results, "long")
    found = body["models"]["m0"]
    assert [row["length"] for row in found["rows"]] == [1024]
    assert "8152 token: oom" in found["no_value"] and "2048 token: 돌지 않음" in found["no_value"]
    assert any(line.startswith("- m0: 값 없음 (2048 token") for line in passkey.render(body))


def test_the_longest_length_is_named_with_its_limit():
    assert passkey.LENGTHS == (1024, 2048, 4096, 8152)
    assert passkey.LENGTH_NAMES[8152] == "8K(입력 8,152 token 이하)"

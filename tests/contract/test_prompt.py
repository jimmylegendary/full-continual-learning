"""프롬프트 틀이 data-examples §0의 틀과 글자 그대로 같은지 본다.

기대 문자열은 문서의 틀에 예시 조각과 문항을 손으로 채운 것이다.
"""

from __future__ import annotations

import hashlib
import json

import pytest

from fcl.contracts import prompt
from fcl.contracts.errors import FormatError

CONTEXT = "[Day 2] Vell hall. Torvane is a keeper. Kelmira is a courier.\n" + (
    "[Day 3] Vell hall. Wenlo is a keeper."
)
QUESTION = "At Vell hall, a keeper blenks a drell. What happens to the drell?"
OPTIONS = ("glowed", "froze", "sank", "split", "not stated")


def test_generation_prompt_is_the_documented_frame():
    assert prompt.render_prompt(CONTEXT, QUESTION) == (
        "[Day 2] Vell hall. Torvane is a keeper. Kelmira is a courier.\n"
        "[Day 3] Vell hall. Wenlo is a keeper.\n"
        "Question: At Vell hall, a keeper blenks a drell. What happens to the drell?\n"
        "If the information does not say, answer exactly: not stated.\n"
        "Answer:"
    )


def test_choice_prompt_adds_the_options_line():
    assert prompt.render_prompt(CONTEXT, QUESTION, OPTIONS) == (
        "[Day 2] Vell hall. Torvane is a keeper. Kelmira is a courier.\n"
        "[Day 3] Vell hall. Wenlo is a keeper.\n"
        "Question: At Vell hall, a keeper blenks a drell. What happens to the drell?\n"
        "If the information does not say, answer exactly: not stated.\n"
        "Options: glowed | froze | sank | split | not stated\n"
        "Answer:"
    )


def test_empty_context_starts_with_the_question_line():
    assert prompt.render_prompt("", "Who does Fenn answer to?") == (
        "Question: Who does Fenn answer to?\n"
        "If the information does not say, answer exactly: not stated.\n"
        "Answer:"
    )


def test_braces_in_text_are_kept_as_they_are():
    rendered = prompt.render_prompt("{context}", "What is {question}?")
    assert rendered.startswith("{context}\nQuestion: What is {question}?\n")


@pytest.mark.parametrize(
    "options",
    [
        ("glowed", "froze", "sank", "not stated"),
        ("glowed", "froze", "sank", "split", "rang"),
        ("not stated", "glowed", "froze", "sank", "split"),
    ],
)
def test_options_must_be_five_and_end_with_not_stated(options):
    with pytest.raises(FormatError):
        prompt.render_prompt(CONTEXT, QUESTION, options)


def test_retry_keeps_the_prompt_and_asks_for_one_value():
    first = prompt.render_prompt("", "Who does Fenn answer to?")
    assert prompt.render_retry(first, " Hobrek or Dexil \n") == (
        "Question: Who does Fenn answer to?\n"
        "If the information does not say, answer exactly: not stated.\n"
        "Answer: Hobrek or Dexil\n"
        "Answer with one value only.\n"
        "Answer:"
    )


def test_retry_after_an_empty_answer_has_no_trailing_space():
    first = prompt.render_prompt("", "Who does Fenn answer to?")
    assert prompt.render_retry(first, "  \n").endswith(
        "Answer:\nAnswer with one value only.\nAnswer:"
    )


def test_retry_wording_and_limit():
    assert prompt.RETRY_INSTRUCTION == "Answer with one value only."
    assert prompt.RETRY_LIMIT == 1


def test_template_hash_is_the_sha256_of_the_whole_frame():
    frame = {
        "context": "{context}\n{body}",
        "gen": "Question: {question}\n"
        "If the information does not say, answer exactly: not stated.\n"
        "Answer:",
        "choice": "Question: {question}\n"
        "If the information does not say, answer exactly: not stated.\n"
        "Options: {options}\n"
        "Answer:",
        "option_separator": " | ",
        "retry": "{prompt}{first_answer}\nAnswer with one value only.\nAnswer:",
    }
    encoded = json.dumps(frame, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    assert prompt.PROMPT_TEMPLATE_SHA256 == hashlib.sha256(encoded.encode("utf-8")).hexdigest()

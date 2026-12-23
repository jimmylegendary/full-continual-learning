"""프롬프트 틀(docs/18 §3.5, data-examples §0). 모든 군과 arm이 이 함수를 쓴다.

arm마다 다른 것은 context 자리의 글뿐이다. context는 받은 그대로 넣고 그 뒤에 줄바꿈 하나를
둔다. context가 비면 Question 줄로 시작한다. `PROMPT_TEMPLATE_SHA256`은 틀 전문의 hash이고
arm manifest에 들어간다. 렌더링은 `PROMPT_TEMPLATE`의 글만 쓴다.
"""

from __future__ import annotations

from collections.abc import Sequence

from fcl.contracts import vocab
from fcl.contracts.canon import hash_obj
from fcl.contracts.errors import FormatError

ANSWER_CUE = "Answer:"
RETRY_INSTRUCTION = "Answer with one value only."
RETRY_LIMIT = vocab.FORMAT_RETRIES

_HOLD_LINE = f"If the information does not say, answer exactly: {vocab.HOLD_ANSWER}."
_HEAD = f"Question: {{question}}\n{_HOLD_LINE}\n"

PROMPT_TEMPLATE = {
    "context": "{context}\n{body}",
    "gen": f"{_HEAD}{ANSWER_CUE}",
    "choice": f"{_HEAD}Options: {{options}}\n{ANSWER_CUE}",
    "option_separator": " | ",
    # {first_answer}는 앞 공백 하나를 붙인 첫 답이다. 첫 답이 비면 아무것도 없다.
    "retry": f"{{prompt}}{{first_answer}}\n{RETRY_INSTRUCTION}\n{ANSWER_CUE}",
}
PROMPT_TEMPLATE_SHA256 = hash_obj(PROMPT_TEMPLATE)


def render_prompt(context: str, question: str, options: Sequence[str] | None = None) -> str:
    """`options`가 None이면 생성 모드, 아니면 선택 모드다.

    선택지는 문항 파일의 것 그대로다: `vocab.OPTION_COUNT`개이고 마지막이 `not stated`다.
    """
    if options is None:
        body = PROMPT_TEMPLATE["gen"].format(question=question)
    else:
        if len(options) != vocab.OPTION_COUNT or options[-1] != vocab.HOLD_ANSWER:
            raise FormatError(
                f"options: {vocab.OPTION_COUNT} options ending with '{vocab.HOLD_ANSWER}'"
            )
        joined = PROMPT_TEMPLATE["option_separator"].join(options)
        body = PROMPT_TEMPLATE["choice"].format(question=question, options=joined)
    return PROMPT_TEMPLATE["context"].format(context=context, body=body) if context else body


def render_retry(prompt: str, first_answer: str) -> str:
    """형식 실패 뒤의 재질문. 앞 prompt와 첫 답(앞뒤 공백 제거)을 이어 다시 묻는다."""
    answer = first_answer.strip()
    return PROMPT_TEMPLATE["retry"].format(prompt=prompt, first_answer=answer and f" {answer}")

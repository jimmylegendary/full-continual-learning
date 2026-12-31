"""생성으로 재는 세 항목(BS-5, BS-6, BS-7)이 함께 쓰는 것: 호출 하나와 그 기록, 끝난 까닭."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence

from fcl.contracts.canon import hash_obj, sha256_hex
from fcl.runtime.manifest import STOP_RULES

UNTIL_NEWLINE, EOS_ONLY = STOP_RULES
EOS, MAX_TOKENS, NEWLINE = "eos", "max_tokens", "newline"
MAX_TOKENS_OR_NEWLINE = "max_tokens_or_newline"


def writable(text: str) -> str:
    """파일과 prompt에 쓸 수 있는 글. UTF-8로 옮길 수 없는 글자만 `\\udxxx`의 꼴로 바뀐다."""
    return text.encode("utf-8", "backslashreplace").decode("utf-8")


def end_reason(token_ids: Sequence[int], stops: Collection[int], limit: int, rule: str) -> str:
    """생성이 끝난 까닭. `token_ids`에는 멈추게 한 token도 들어 있다.

    줄바꿈에서 멈추는 규칙에서 token 수가 최대와 같으면, 마지막 token의 줄바꿈에서 멈춘 것인지 상한에 닿은
    것인지 가를 수 없다.
    """
    if token_ids[-1] in stops:
        return EOS
    if rule == EOS_ONLY:
        return MAX_TOKENS
    return NEWLINE if len(token_ids) < limit else MAX_TOKENS_OR_NEWLINE


def describe(backend, prompt: str, made, limit: int, rule: str) -> dict:
    """호출 하나에서 part에 남기는 것. 뒤에 다른 규칙으로 다시 셀 수 있게 글을 그대로 둔다."""
    return {
        "prompt_sha256": sha256_hex(prompt.encode()),
        "tokens_in": made.tokens_in,
        "tokens_out": len(made.token_ids),
        "end": end_reason(made.token_ids, backend.stop_token_ids, limit, rule),
        "text": writable(made.text),
    }


def generate(context, asked: str, prompt: str, limit: int, rule: str) -> tuple[str, dict]:
    """한 번 생성하고 (받은 글, 기록)을 돌려준다. `asked`는 원시 기록에 붙는 이름이다."""
    with context.meter.using(item_or_piece_id=asked):
        made = context.backend.generate(prompt, max_new_tokens=limit, stop_rule=rule)
    return made.text, describe(context.backend, prompt, made, limit, rule)


def inputs_sha256(prompt_hashes: Iterable[str]) -> str:
    """입력의 hash 목록 하나의 hash. 두 모델이 같은 입력을 같은 차례로 받았으면 같다."""
    return hash_obj(list(prompt_hashes))


def same_inputs(models: Mapping[str, Mapping]) -> bool | None:
    """값을 낸 모델들의 입력이 모두 같은가. 견줄 것이 둘이 안 되면 None이다."""
    hashes = [found["inputs_sha256"] for found in models.values() if found["no_value"] is None]
    return len(set(hashes)) == 1 if len(hashes) > 1 else None


def input_notes(body: Mapping) -> list[str]:
    """표 아래의 줄: 값을 내지 못한 모델과, 입력이 모델마다 다르다는 것."""
    lines = [
        f"- {label}: 값 없음 ({found['no_value']})"
        for label, found in body["models"].items()
        if found["no_value"] is not None
    ]
    if body["same_inputs"] is False:
        lines.append("- 모델마다 받은 입력이 다르다")
    return lines

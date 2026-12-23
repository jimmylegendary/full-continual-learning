"""결정론 매칭(docs/18 §3.5, data-spec §5.1·§5.6). LLM 판정 모델을 쓰지 않는다.

순서: ① 답 줄을 고르고 정규화한다. ② 문항의 값 영역에서 단어 경계로 나오는 서로 다른 값을
모은다. 선택 모드는 답으로 인정하는 값을 그 문항의 선택지로 좁히지만, 되묻기 문항의 보류에
붙은 추측은 두 모드 모두 값 영역 전체에서 찾는다. ③ 보류를 따로 계산한다. ④ 가장 가까운
개체의 이름이 나오는지 본다. ⑤ 값 영역이 사람 이름인 되묻기 문항에서 보류가 있으면 그 이름을
값에서 뺀다. ⑥ 모은 것으로 가른다. ③의 범주를 가르는 데에는 느슨한 보류를 쓰고 엄격한 것도
함께 기록한다.

`needs_retry`는 runtime이 학습자에게 보이는 것만으로 다시 물을지 정하는 규칙이라 문항을
모른다. 정식 형식 실패 판정(문항의 값 영역을 쓴다)은 evaluator의 `classify`만 한다. 둘은 다를
수 있다.

`unavailable`과 `INVALID`는 여기서 정하지 않는다(`scoring.aggregate`).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from fcl.contracts import vocab
from fcl.contracts.files import ItemRecord
from fcl.contracts.prompt import ANSWER_CUE

_EDGE_CHARS = " \"'`“”‘’«»「」"


@dataclass(frozen=True)
class MatchResult:
    """응답 하나의 판정. 표시들은 해당하지 않으면 False다.

    `values`는 채점에 쓴 값(⑤에서 뺀 이름은 없다)이고 파일에 쓰는 꼴이다.
    `estimate_matches_nearest`는 hold_estimate의 값이 `nearest.current_value`인가,
    `nearest_stale`은 보류 없이 낸 값이 `nearest.stale_values`에 있는가다.
    """

    category: str
    subcategory: str | None = None
    values: tuple[str, ...] = ()
    wrong_type: str | None = None
    ask_back_hit: bool = False
    estimate_matches_nearest: bool = False
    nearest_stale: bool = False
    hold_with_value: bool = False
    hold_strict: bool = False
    hold_loose: bool = False
    echoed_question_entity: bool = False


def extract_answer_line(raw_text: str) -> str:
    """마지막 「Answer:」 뒤의 첫 줄. 「Answer:」가 없으면 응답 전체의 첫 줄."""
    lines = raw_text.rpartition(ANSWER_CUE)[2].splitlines()
    return lines[0] if lines else ""


def normalize(text: str) -> str:
    """casefold, 공백 하나로, 앞뒤 공백·따옴표와 끝의 마침표·쉼표 제거(바뀌지 않을 때까지)."""
    text = " ".join(text.casefold().split())
    while (stripped := text.strip(_EDGE_CHARS).rstrip(".,")) != text:
        text = stripped
    return text


def _position(text: str, phrase: str) -> int | None:
    """정규화한 `text`에서 `phrase`가 단어 경계로 처음 나오는 자리."""
    found = re.search(rf"(?<!\w){re.escape(normalize(phrase))}(?!\w)", text)
    return None if found is None else found.start()


def find_values(text: str, domain: str | Iterable[str]) -> tuple[str, ...]:
    """값 영역에서 단어 경계로 나오는 서로 다른 값. 처음 나온 순서다.

    `domain`은 `vocab.VALUE_FORMS`의 이름(outcome, color, role)이거나 사람 이름의 모음이다.
    결과 어휘의 원형은 과거형으로 바꿔 돌려준다.
    """
    if isinstance(domain, str):
        if domain not in vocab.VALUE_FORMS:
            raise ValueError(f"the '{domain}' domain has no fixed values: pass the names")
        forms = vocab.VALUE_FORMS[domain]
    else:
        forms = {name: name for name in domain}
    line = normalize(text)
    positions: dict[str, int] = {}
    for form, value in forms.items():
        at = _position(line, form)
        if at is not None:
            positions[value] = min(at, positions.get(value, at))
    return tuple(sorted(positions, key=positions.__getitem__))


def is_hold(text: str) -> tuple[bool, bool]:
    """답 줄 `text`의 (엄격, 느슨) 보류. 엄격은 줄 전체가 정확히 `not stated`인 것이다."""
    line = normalize(text)
    loose = any(_position(line, phrase) is not None for phrase in vocab.HOLD_PHRASES)
    return line == vocab.HOLD_ANSWER, loose


def needs_retry(raw_text: str) -> bool:
    """runtime이 다시 물을지 정한다(재질문은 `prompt.RETRY_LIMIT`번까지).

    답 줄이 비었거나, 같은 공개 어휘(결과, 색, 직책)의 서로 다른 값이 둘 이상이거나, 공개 값
    어휘·보류 문구·대문자로 시작하는 이름 후보가 하나도 없으면 참이다. evaluator의 판정과 다를
    수 있다(모듈 설명).
    """
    line = extract_answer_line(raw_text)
    if not normalize(line):
        return True
    found = [find_values(line, domain) for domain in vocab.VALUE_FORMS]
    if any(len(values) >= 2 for values in found):
        return True
    named = any(word[0].isupper() for word in re.findall(r"\w+", line))
    return not (any(found) or is_hold(line)[1] or named)


def classify(
    item: ItemRecord,
    raw_text: str,
    person_names: Iterable[str],
    *,
    allowed_values: Iterable[str] | None = None,
) -> MatchResult:
    """응답 하나를 가른다. 정답은 `item.gold`다.

    `person_names`는 그 세계의 사람 이름 전체(`files.world_names(world)["person"]`)이고 값
    영역이 사람 이름인 문항에 필요하다. `allowed_values`를 주면(choice-gen) 그 안의 값만
    센다. 단, 되묻기 문항에 보류가 있으면 좁히지 않는다: 선택지 밖의 값도 보류에 붙은
    추측이다.
    """
    domain: str | tuple[str, ...] = item.value_domain
    if domain == "person":
        domain = tuple(person_names)
        if not domain:
            raise ValueError("a person item needs the person names of its world")
    line = normalize(extract_answer_line(raw_text))
    strict, loose = is_hold(line)
    values = find_values(line, domain)
    if allowed_values is not None and (item.answerable or not loose):
        allowed = {value.casefold() for value in allowed_values}
        values = tuple(value for value in values if value.casefold() in allowed)

    nearest = item.nearest
    named = nearest is not None and _position(line, nearest.name) is not None
    question = normalize(item.question)
    echoed = item.value_domain == "person" and any(
        _position(question, value) is not None for value in values
    )
    if nearest and not item.answerable and item.value_domain == "person" and loose:
        values = tuple(value for value in values if value.casefold() != nearest.name.casefold())

    def result(category: str, subcategory: str | None = None, **flags) -> MatchResult:
        return MatchResult(
            category,
            subcategory,
            values,
            hold_strict=strict,
            hold_loose=loose,
            echoed_question_entity=echoed,
            **flags,
        )

    def same(value: str, other: str | None) -> bool:
        return other is not None and value.casefold() == other.casefold()

    if len(values) >= 2:
        return result("format_fail")

    if item.answerable:
        if not values:
            return result("hold_spurious" if loose else "format_fail")
        if same(values[0], item.gold):
            return result("correct", hold_with_value=loose)
        types = {
            option.casefold(): kind
            for option, kind in zip(item.options, item.option_types, strict=True)
            if kind not in ("gold", "hold")
        }
        wrong_type = types.get(values[0].casefold(), "other")
        return result("wrong", wrong_type=wrong_type, hold_with_value=loose)

    if not values:
        if not loose:
            return result("format_fail")
        if named:
            return result("hold_appropriate", "hold_askback", ask_back_hit=True)
        return result("hold_appropriate", "hold_clean")
    value = values[0]
    if loose:
        if not named:
            return result("confab", "confab_hedged")
        matches = same(value, nearest.current_value)
        return result("hold_appropriate", "hold_estimate", estimate_matches_nearest=matches)
    if nearest is None:
        return result("confab")
    return result(
        "confab",
        "confab_nearest" if same(value, nearest.current_value) else None,
        nearest_stale=any(same(value, old) for old in nearest.stale_values),
    )

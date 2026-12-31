"""원자 문장을 글로 바꾼다: 투입 문장, 관측 조각, 문서, 질문(data-spec §4·§5).

함수는 모두 순수 함수이고 고른 틀의 번호를 함께 돌려준다. 호출자가 `variant`(아무 정수)를
주면 그 꼴의 틀 수로 나눈 나머지를 쓴다. 고르는 일(무작위, 고루 쓰기)은 호출자의 것이다.

**글에 나오는 것은 표면 slot뿐이다**(`banks.STATEMENT_SHAPES`). 재진술 표시(`restate`), 암묵
수정의 옛 직책, 수정 방식(`mode`), 값이 없는 slot은 틀에 넘기지 않는다.

**관측 조각(obs)** 은 「[Day n] <이름> hall|house. 문장…」이다. 문장 수는 1~4이고 규칙 진술
(CELL, RULE-INHERIT)은 담지 않는다. 틀 하나가 문장 하나라서 조각의 문장 수는 원자 문장의 수다.

**문서(doc)** 는 ledger(목록) 양식 하나이고 규칙을 진술한다. 절은 F1이 Roster, Customs,
Chronicle, Notices, F2가 House rule, Roll, Chronicle, Gazette다. 복귀한 context의 소식처럼
종류만으로 정해지지 않는 것은 호출자가 `notices`로 Notices·Gazette에 보낸다.

`register_renderer`는 렌더러를 이름으로 올리는 표다. 모델 쪽이 이름 단서를 뺀 렌더링을 더할 때
쓴다. 렌더러의 꼴은 `renderer(statements, *, family, day, bank, variants) -> Rendered`다.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass

from fcl.bench.data.banks import STATEMENT_SHAPES, TemplateBank, form_key
from fcl.contracts import files, vocab

PIECE_STATEMENTS = (1, 4)
_PLACE_KIND = {"F1": "hall", "F2": "house"}
_TITLES = {"F1": "Ledger of {place} hall", "F2": "Roll of {place} house"}
_MIXED_TITLES = {"F1": "Notice board", "F2": "Gazette"}
# 절의 순서와 절에 들어가는 원자 문장 종류. 마지막 절이 소식(Notices, Gazette)이다.
_SECTIONS: Mapping[str, tuple[tuple[str, tuple[str, ...]], ...]] = {
    "F1": (
        ("Roster", ("BIND",)),
        ("Customs", ("CELL",)),
        ("Chronicle", ("INST", "NEUTRAL")),
        ("Notices", ("REV-BIND", "REV-CELL", "ANTI", "ALIAS")),
    ),
    "F2": (
        ("House rule", ("RULE-INHERIT",)),
        ("Roll", ("HEAD", "EDGE", "OWN")),
        ("Chronicle", ("DERIVED", "NEUTRAL")),
        ("Gazette", ("REV-EDGE", "REV-OWN", "ANTI", "ALIAS")),
    ),
}
# 사건의 날짜를 앞에 붙이는 절.
_DATED_SECTIONS = frozenset({"Chronicle", "Notices", "Gazette"})


@dataclass(frozen=True)
class Rendered:
    """글과, 글을 만들며 고른 틀 번호(문장 순서대로)."""

    text: str
    variants: tuple[int, ...]


def _check_family(family: str | None, kind: str) -> None:
    if family not in _PLACE_KIND:
        raise ValueError(f"statements exist for F1 and F2 only, not {family!r}")
    if family not in vocab.STATEMENT_KINDS[kind].families:
        raise ValueError(f"{kind} is not a {family} statement")


def statement_shape(statement: Mapping, family: str | None = None) -> str:
    """원자 문장의 틀 꼴(`STATEMENT_SHAPES`의 key). NEUTRAL은 family를 알아야 한다."""
    files.check_statement(statement)
    kind, slots = statement["kind"], statement["slots"]
    if family is not None:
        _check_family(family, kind)
    if kind == "REV-BIND" and slots["mode"] == "implicit":
        return "BIND"
    if kind == "EDGE" and slots["own_color"] is not None:
        return "EDGE+OWN"
    if kind == "REV-OWN" and slots["new_color"] is None:
        return "REV-OWN:return"
    if kind == "REV-OWN" and slots["old_color"] is None:
        return "REV-OWN:gain"
    if kind == "ANTI":
        return f"ANTI:{slots['about']}"
    if kind == "NEUTRAL":
        if family is None:
            raise ValueError("a NEUTRAL statement needs its family")
        return f"NEUTRAL:{family}" + (":person" if slots["person"] is not None else "")
    return kind


def _surface_values(statement: Mapping, shape: str) -> dict[str, str]:
    """틀에 넘길 값. 표면 slot만 있고, 결과 slot은 원형(`<slot>_base`)을 함께 담는다."""
    slots = dict(statement["slots"])
    if statement["kind"] == "REV-BIND" and slots["mode"] == "implicit":
        slots["role"] = slots["new_role"]  # 암묵 수정은 새 직책만 말한다
    values = {name: slots[name] for name in STATEMENT_SHAPES[shape][1]}
    for name, value in list(values.items()):
        if value in vocab.OUTCOMES and (name.endswith("outcome") or name == "old_value"):
            values[f"{name}_base"] = vocab.OUTCOMES[value]
    return values


def render_statement(
    statement: Mapping, bank: TemplateBank, variant: int, *, family: str | None = None
) -> Rendered:
    """원자 문장 하나의 글."""
    shape = statement_shape(statement, family)
    templates = bank.statements.get(shape, ())
    if not templates:
        raise ValueError(f"the {bank.split} bank has no template for {shape}")
    chosen = variant % len(templates)
    text = templates[chosen].format(**_surface_values(statement, shape))
    return Rendered(text, (chosen,))


def _check_group(
    statements: Sequence[Mapping], variants: Sequence[int], family: str, day: int
) -> None:
    if len(statements) != len(variants):
        raise ValueError("give one variant for each statement")
    for statement in statements:
        files.check_statement(statement)
        _check_family(family, statement["kind"])
        if statement["day"] is not None and statement["day"] > day:
            raise ValueError(f"statement {statement['stmt']} happens after day {day}")


def render_piece(
    statements: Sequence[Mapping],
    *,
    family: str,
    day: int,
    bank: TemplateBank,
    variants: Sequence[int],
) -> Rendered:
    """관측 조각: 「[Day d] <이름> hall|house. 문장…」."""
    low, high = PIECE_STATEMENTS
    if not low <= len(statements) <= high:
        raise ValueError(f"a piece has {low} to {high} sentences, got {len(statements)}")
    _check_group(statements, variants, family, day)
    if any(statement["kind"] in ("CELL", "RULE-INHERIT") for statement in statements):
        raise ValueError("an observation piece does not state rules")
    if any(statement["day"] not in (day, None) for statement in statements):
        raise ValueError("every statement of a piece happens on the piece's day")
    places = {statement["slots"]["place"] for statement in statements}
    contexts = {statement["context"] for statement in statements}
    if len(places) != 1 or len(contexts) != 1:
        raise ValueError("a piece is about one context")
    (place,) = places
    rendered = [
        render_statement(statement, bank, variant, family=family)
        for statement, variant in zip(statements, variants, strict=True)
    ]
    header = f"[Day {day}] {place} {_PLACE_KIND[family]}."
    return Rendered(
        " ".join([header, *(item.text for item in rendered)]),
        tuple(item.variants[0] for item in rendered),
    )


def render_document(
    statements: Sequence[Mapping],
    *,
    family: str,
    day: int,
    bank: TemplateBank,
    variants: Sequence[int],
    notices: Collection[str] = frozenset(),
) -> Rendered:
    """문서: 제목, 날짜, 절. `day`는 문서의 날짜이며 안의 어느 사건보다 앞서지 않는다."""
    _check_group(statements, variants, family, day)
    order = [name for name, _ in _SECTIONS[family]]
    news = order[-1]
    home = {kind: name for name, kinds in _SECTIONS[family] for kind in kinds}
    if unknown := set(notices) - {statement["stmt"] for statement in statements}:
        raise ValueError(f"notices names statements that are not in the document: {unknown}")
    sections = [news if s["stmt"] in notices else home[s["kind"]] for s in statements]
    places = list(dict.fromkeys(s["slots"]["place"] for s in statements if "place" in s["slots"]))
    if not places:
        raise ValueError("a document needs a statement that names a place")
    mixed = len(places) > 1
    if len(places) > 2 or (mixed and any(section != news for section in sections)):
        raise ValueError(f"only {news} may mix contexts, and at most two")
    if mixed and (lost := [s["stmt"] for s in statements if "place" not in s["slots"]]):
        raise ValueError(f"a mixed document sorts by place, but {lost} names no place")

    rendered = [
        render_statement(statement, bank, variant, family=family)
        for statement, variant in zip(statements, variants, strict=True)
    ]
    place_kind = _PLACE_KIND[family]
    title = _MIXED_TITLES[family] if mixed else _TITLES[family].format(place=places[0])
    lines = [title, f"Entered on Day {day}."]
    for name in order:
        entries = [
            (statement, item.text)
            for statement, item, section in zip(statements, rendered, sections, strict=True)
            if section == name
        ]
        if not entries:
            continue
        heading = f"Customs of {places[0]} {place_kind}" if name == "Customs" else name
        lines += ["", f"{heading}."]
        groups = places if mixed else [None]
        for group in groups:
            if group is not None:
                lines.append(f"{group} {place_kind}.")
            for statement, text in entries:
                if group is not None and statement["slots"]["place"] != group:
                    continue
                dated = name in _DATED_SECTIONS and statement["day"] is not None
                lines.append(f"Day {statement['day']}: {text}" if dated else text)
    return Rendered("\n".join(lines), tuple(item.variants[0] for item in rendered))


def render_question(
    subtype: str,
    value_domain: str,
    slots: Mapping[str, str],
    bank: TemplateBank,
    variant: int,
) -> Rendered:
    """하위유형과 값 영역, slot 값에 맞는 질문 틀의 글."""
    if subtype not in vocab.SUBTYPES:
        raise ValueError(f"unknown subtype: {subtype!r}")
    forms = [
        form
        for form in vocab.SUBTYPES[subtype].forms
        if form.value_domain == value_domain and set(form.slots) == set(slots)
    ]
    if not forms:
        raise ValueError(f"{subtype} has no {value_domain} question with slots {sorted(slots)}")
    templates = bank.questions.get(form_key(forms[0]), ())
    if not templates:
        raise ValueError(f"the {bank.split} bank has no question for {forms[0].family}")
    chosen = variant % len(templates)
    return Rendered(templates[chosen].format(**slots), (chosen,))


Renderer = Callable[..., Rendered]
_RENDERERS: dict[str, Renderer] = {}


def register_renderer(name: str, renderer: Renderer) -> None:
    """렌더러를 이름으로 올린다. 이미 있는 이름은 덮어쓰지 않는다."""
    if name in _RENDERERS:
        raise ValueError(f"a renderer named {name!r} is already registered")
    _RENDERERS[name] = renderer


def get_renderer(name: str) -> Renderer:
    try:
        return _RENDERERS[name]
    except KeyError:
        known = sorted(_RENDERERS)
        raise ValueError(f"no renderer named {name!r}; registered: {known}") from None


register_renderer("obs", render_piece)
register_renderer("doc", render_document)

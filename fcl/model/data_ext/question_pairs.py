"""Three question surfaces grounded in the same observation sentence."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass

from fcl.bench.audit.measures import _slotted
from fcl.bench.audit.split_text import shared_ngrams
from fcl.bench.data import render, replay
from fcl.bench.data.assemble import World
from fcl.bench.data.banks import bank, form_key
from fcl.bench.data.latent import seeded_random
from fcl.bench.data.tokens import TokenCounter
from fcl.contracts import vocab
from fcl.contracts.errors import FormatError
from fcl.model.data_ext.extension import make_question_id

RULE = "qpair-1"
_SAME_PREFIX = "Complete the sentence: "
_SUBTYPES = {"other": "r-inst", "structure": "t-new-entities"}
_WORD = re.compile(r"[^\W\d_]+")


@dataclass(frozen=True)
class QuestionPair:
    piece_id: str
    stmt: str
    context: str
    gold: str
    valid_when: str
    same: str
    other: str
    structure: str
    new_person: str
    new_thing: str

    @property
    def texts(self) -> tuple[str, str, str]:
        return self.same, self.other, self.structure

    def record(self, world_id: str) -> dict:
        return {
            "piece_id": self.piece_id, "stmt": self.stmt, "context": self.context,
            "gold": self.gold, "valid_when": self.valid_when,
            "layers": {
                "same": {
                    "question_id": make_question_id(world_id, self.same), "diag_same_surface": True,
                },
                "other": {
                    "question_id": make_question_id(world_id, self.other), "subtype": _SUBTYPES["other"],
                },
                "structure": {
                    "question_id": make_question_id(world_id, self.structure), "subtype": _SUBTYPES["structure"],
                },
            },
        }


def _fresh_name(draw: Callable[[], str], used: set[str]) -> str:
    while (name := draw()).casefold() in used:
        pass  # The name provider bounds its own search.
    used.add(name.casefold())
    return name


def _fresh_entities(world: World, counter: TokenCounter) -> tuple[str, str]:
    used = {name.casefold() for names in world.names.values() for name in names}
    for plan in world.trace["plans"]:
        latent = plan.latent
        used.update(name.casefold() for name in (latent.place, *latent.persons, *latent.things))
    for item in world.items:
        used.update(str(value).casefold() for value in item.basis.slots.values())
    for stream in world.pieces.values():
        for piece in stream:
            used.update(word.casefold() for word in _WORD.findall(piece.text))
    provider = world.materials.name_provider(world.seed, counter)
    return _fresh_name(provider.person, used), _fresh_name(provider.thing, used)


def _same(sentence: str, gold: str) -> str:
    for value in (gold, vocab.OUTCOMES[gold]):
        suffix = f" {value}."
        if sentence.endswith(suffix):
            return _SAME_PREFIX + sentence.removesuffix(suffix)
    raise FormatError("an INST sentence does not end with its outcome")


def _value(subtype: str, slots: dict[str, str], state: replay.WorldState) -> str | None:
    try:
        return replay.resolve(subtype, slots, state, "outcome").value
    except replay.AmbiguousAnswer:
        return None


def question_leaks(world: World, pairs: Iterable[QuestionPair]) -> dict[str, dict[str, int]]:
    """Count template and slot-normalized surface 4-gram overlaps for each main layer."""
    pairs = tuple(pairs)
    templates = bank("dev")
    slot_words = {name.casefold() for names in world.names.values() for name in names}
    slot_words.update(form for forms in vocab.VALUE_FORMS.values() for form in forms)
    slot_words.update(vocab.SITES)
    slot_words.update(verb + ending for verb in world.names.get("verb", ()) for ending in ("ed", "s"))
    slot_words.update(name.casefold() for pair in pairs for name in (pair.new_person, pair.new_thing))
    for item in world.items:
        slot_words.update(str(value).casefold() for value in item.basis.slots.values())
    words = dict.fromkeys(slot_words)
    inputs = {side: _slotted((piece.text for piece in world.pieces[side]), words) for side in ("obs", "doc")}
    result = {}
    for layer, subtype in _SUBTYPES.items():
        (form,) = vocab.SUBTYPES[subtype].forms
        rendered = _slotted((getattr(pair, layer) for pair in pairs), words)
        result[layer] = {
            "templates": len(shared_ngrams(templates.questions[form_key(form)], templates.statement_templates())),
            **{side: len(shared_ngrams(rendered, texts)) for side, texts in inputs.items()},
        }
    return result


def question_pairs(world: World, counter: TokenCounter) -> Iterator[QuestionPair]:
    if world.split != "dev":
        raise FormatError("observation question pairs require a dev world")
    observations = world.pieces["obs"]
    templates = bank("dev")
    final = replay.WorldState.replay(s for piece in observations for s in piece.draft.statements)
    new_person, new_thing = _fresh_entities(world, counter)
    rng = seeded_random(world.seed, RULE)
    pairs = []
    for piece in observations:
        statements = piece.draft.statements
        if not any(statement["kind"] == "INST" for statement in statements):
            continue
        alone = replay.WorldState.replay(statements, partial=True)
        for statement, variant in zip(statements, piece.variants, strict=True):
            if statement["kind"] != "INST":
                continue
            source = statement["slots"]
            gold = source["outcome"]
            queries = {
                "other": {key: source[key] for key in ("person", "place", "thing", "verb")},
                "structure": {
                    "place": source["place"], "role": source["role"], "verb": source["verb"],
                    "person": new_person, "thing": new_thing,
                },
            }
            if any(_value(_SUBTYPES[key], query, alone) != gold for key, query in queries.items()):
                continue
            full = all(_value(_SUBTYPES[key], query, final) == gold for key, query in queries.items())
            sentence = render.render_statement(statement, templates, variant, family=piece.draft.family).text
            if sentence not in piece.text:
                raise FormatError("the INST sentence is absent from its observation")
            questions = {
                key: render.render_question(_SUBTYPES[key], "outcome", query, templates, rng.randrange(65536)).text
                for key, query in queries.items()
            }
            pairs.append(QuestionPair(
                piece.piece.piece_id, statement["stmt"], statement["context"], gold,
                "world" if full else "piece-alone", _same(sentence, gold), questions["other"],
                questions["structure"], new_person, new_thing,
            ))
    leaks = question_leaks(world, pairs)
    if any(count for layer in leaks.values() for count in layer.values()):
        raise FormatError("an other or structure question shares a 4-gram with input")
    yield from pairs

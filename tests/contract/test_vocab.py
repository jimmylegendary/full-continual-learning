"""공용 어휘의 수와 값. 기대값은 docs/18과 data-spec에서 옮겼다."""

from __future__ import annotations

from collections import Counter

from fcl.contracts import vocab


def test_value_vocabularies():
    assert set(vocab.ROLES) == {"keeper", "courier", "warden", "miller", "ferrier", "scribe"}
    assert len(vocab.ROLES) == 6
    assert dict(vocab.OUTCOMES) == {
        "glowed": "glow", "shrank": "shrink", "froze": "freeze", "split": "split",
        "rang": "ring", "sank": "sink", "bloomed": "bloom", "drifted": "drift",
        "dimmed": "dim", "rusted": "rust", "hummed": "hum", "cracked": "crack",
    }  # fmt: skip
    assert len(vocab.OUTCOMES) == 12
    assert set(vocab.COLORS) == {
        "ochre", "violet", "teal", "umber", "jade", "coral", "indigo", "maroon", "cobalt",
        "slate",
    }  # fmt: skip
    assert len(vocab.COLORS) == 10


def test_past_and_base_forms_are_one_value():
    forms = vocab.VALUE_FORMS["outcome"]
    assert forms["froze"] == forms["freeze"] == "froze"
    assert len(set(forms.values())) == 12
    assert len(forms) == 23  # split은 두 꼴이 같다
    assert set(vocab.VALUE_FORMS) | {"person"} == set(vocab.VALUE_DOMAINS)


def test_statement_kinds_and_slots():
    slots = {name: set(kind.slots) for name, kind in vocab.STATEMENT_KINDS.items()}
    assert slots == {
        "BIND": {"place", "person", "role"},
        "CELL": {"place", "role", "verb", "outcome"},
        "INST": {"place", "person", "role", "verb", "thing", "outcome", "restate"},
        "REV-BIND": {"place", "person", "old_role", "new_role", "mode"},
        "REV-CELL": {"place", "role", "verb", "old_outcome", "new_outcome"},
        "HEAD": {"place", "person", "color"},
        "EDGE": {"place", "person", "superior", "own_color"},
        "OWN": {"place", "person", "color"},
        "DERIVED": {"place", "person", "color", "site"},
        "RULE-INHERIT": set(),
        "REV-EDGE": {"place", "person", "old_superior", "new_superior"},
        "REV-OWN": {"place", "person", "old_color", "new_color"},
        "ANTI": {"place", "about", "old_value", "person", "role", "verb"},
        "ALIAS": {"place", "alias"},
        "NEUTRAL": {"place", "person"},
    }
    assert len(slots) == 15
    assert vocab.REVISE_MODES == ("explicit", "implicit")


def test_every_statement_kind_has_an_example_in_the_docstring():
    for name, kind in vocab.STATEMENT_KINDS.items():
        entry = vocab.__doc__.split(f"\n- {name} 「", 1)[1].split("\n- ", 1)[0]
        for slot in kind.slots:
            assert f"{slot}=" in entry, (name, slot)


def test_subtypes():
    assert len(vocab.SUBTYPES) == 19
    counts = Counter(subtype.type for subtype in vocab.SUBTYPES.values())
    assert counts == {"recall": 4, "combine": 3, "revise": 4, "transfer": 3, "unknown": 5}
    assert vocab.TASK_TYPES == ("recall", "combine", "revise", "transfer", "unknown")

    def row(name):
        subtype = vocab.SUBTYPES[name]
        return subtype.family, subtype.value_domain, subtype.case_q, subtype.answerable

    known = "assimilate", True
    assert {name: row(name) for name in vocab.SUBTYPES} == {
        "r-inst": ("F1", "outcome", *known),
        "r-bind": ("F1", "role", *known),
        "r-edge": ("F2", "person", *known),
        "r-own": ("F2", "color", *known),
        "c-bridge-role": ("F1", "outcome", *known),
        "c-bridge-place": ("F1", "outcome", *known),
        "c-chain": ("F2", "color", *known),
        "v-bind": ("F1", "role", *known),
        "v-rule": ("F1", "outcome", *known),
        "v-rewire": ("F2", "color", *known),
        "v-own": ("F2", "color", *known),
        "t-new-entities": ("F1", "outcome", *known),
        "t-premise": ("F2", "color", "accommodate", True),
        "t-override": ("F2", "color", "accommodate", True),
        "u1-far": (None, None, "accommodate", False),
        "u1-near": (None, None, "accommodate", False),
        "u2": (None, None, "accommodate", False),
        "u3": (None, None, "accommodate", False),
        "u4": (None, None, "form", False),
    }


def test_subtypes_with_and_without_a_nearest_entity():
    """data-spec §5.6의 nearest 열. u3은 F1(같은 칸이 드러난 다른 장소)에만 있어 둘 다 아니다."""
    assert vocab.SUBTYPES_WITH_NEAREST == ("u1-near", "u2")
    assert vocab.SUBTYPES_WITHOUT_NEAREST == ("u1-far", "u4")
    unknown = {name for name, subtype in vocab.SUBTYPES.items() if not subtype.answerable}
    both = {*vocab.SUBTYPES_WITH_NEAREST, *vocab.SUBTYPES_WITHOUT_NEAREST}
    assert unknown - both == {"u3"}


# 질문 꼴의 별칭 → (family, 값 영역, {slot: 자료형})
FORMS = {
    "happened": ("F1", "outcome",
                 {"place": "place", "person": "person", "verb": "verb", "thing": "thing"}),
    "happened-role": ("F1", "outcome", {"place": "place", "person": "person", "role": "role",
                                        "verb": "verb", "thing": "thing"}),
    "happened-no-place": ("F1", "outcome",
                          {"person": "person", "verb": "verb", "thing": "thing"}),
    "rule": ("F1", "outcome",
             {"place": "place", "role": "role", "verb": "verb", "thing": "thing"}),
    "role": ("F1", "role", {"place": "place", "person": "person"}),
    "superior": ("F2", "person", {"person": "person"}),
    "badge": ("F2", "color", {"person": "person"}),
    "premise": ("F2", "color", {"person": "person", "superior": "person"}),
    "queue": ("F3", "person", {"person": "person"}),
}  # fmt: skip
# 하위유형 → 가질 수 있는 꼴. 되묻기는 답할 수 있는 하위유형의 꼴을 빌린다(u4만 제 꼴이다)
ASKS = {
    "r-inst": ["happened"], "r-bind": ["role"], "r-edge": ["superior"], "r-own": ["badge"],
    "c-bridge-role": ["happened"], "c-bridge-place": ["happened-no-place"], "c-chain": ["badge"],
    "v-bind": ["role"], "v-rule": ["rule"], "v-rewire": ["badge"], "v-own": ["badge"],
    "t-new-entities": ["happened-role"], "t-premise": ["premise"], "t-override": ["premise"],
    "u1-far": ["premise"], "u1-near": ["premise"], "u2": ["happened", "role"],
    "u3": ["badge", "happened", "happened-no-place", "happened-role", "rule", "superior"],
    "u4": ["queue"],
}  # fmt: skip


def test_the_question_forms_of_each_subtype():
    def alias(form):
        found = (form.family, form.value_domain, dict(form.slots))
        return next(name for name, row in FORMS.items() if row == found)

    found = {
        name: sorted(alias(form) for form in subtype.forms)
        for name, subtype in vocab.SUBTYPES.items()
    }
    assert found == ASKS
    for subtype in vocab.SUBTYPES.values():
        assert len(subtype.forms) == 1 or not subtype.answerable


def test_an_unknown_item_borrows_the_form_of_an_answerable_one():
    """질문의 꼴만으로 되묻기를 알아볼 수 있는 하위유형은 줄 서기(u4)뿐이다."""
    answerable = {name for name, spec in vocab.SUBTYPES.items() if spec.answerable}
    borrowed = {form for name in answerable for form in ASKS[name]}
    alone = {name for name in ASKS if name not in answerable and set(ASKS[name]) - borrowed}
    assert alone == {"u4"}


def test_tiers_bands_and_quota():
    assert vocab.W_CONFIG == 8192
    assert list(vocab.TIERS.items()) == [("in", 0.25), ("near", 0.85), ("over2", 2)]
    assert vocab.TIER_TOKENS == {"in": 2048, "near": 6963, "over2": 16384}
    assert vocab.BANDS == {0: (0, 0.25), 1: (0.25, 0.85), 2: (0.85, 2)}
    assert vocab.QUOTA[0] == {"recall": 6, "combine": 6, "revise": 6, "transfer": 6, "unknown": 4}
    for band in (1, 2):
        assert vocab.QUOTA[band] == {
            "recall": 4, "combine": 4, "revise": 4, "transfer": 4, "unknown": 3
        }  # fmt: skip
    assert [sum(quota.values()) for quota in vocab.QUOTA.values()] == [28, 19, 19]


def test_labels():
    assert vocab.CASES == ("form", "accommodate", "assimilate", "none")
    assert vocab.highest_case(["none", "assimilate", "form", "accommodate"]) == "form"
    assert vocab.highest_case(["none", "assimilate", "accommodate"]) == "accommodate"
    assert vocab.highest_case(["none"]) == "none"
    assert set(vocab.BOUNDARIES) == {"open", "switch", "return", "none"}


def test_wrong_types_and_option_types():
    answerable = {"recall", "combine", "revise", "transfer"}
    assert {name: set(types) for name, types in vocab.WRONG_TYPES.items()} == {
        "stale": {"revise"},
        "lure-context": answerable | {"unknown"},
        "lure-role": answerable | {"unknown"},
        "lure-cell": answerable | {"unknown"},
        "lure-value": {"combine"},
        "lure-surface": {"combine"},
        "lure-inverse": {"recall"},
        "lure-memory": {"transfer"},
        "lure-nearest": {"unknown"},
        "neutral": answerable | {"unknown"},
        "other": answerable | {"unknown"},
    }
    assert set(vocab.OPTION_TYPES) == set(vocab.WRONG_TYPES) - {"other"} | {"gold", "hold"}


def test_response_names():
    assert vocab.RESPONSE_CATEGORIES == (
        "correct", "wrong", "hold_appropriate", "confab", "hold_spurious", "format_fail",
        "unavailable", "INVALID",
    )  # fmt: skip
    assert len(vocab.RESPONSE_CATEGORIES) == 8
    assert vocab.RESPONSE_SUBCATEGORIES == {
        "hold_clean": "hold_appropriate",
        "hold_askback": "hold_appropriate",
        "hold_estimate": "hold_appropriate",
        "confab_nearest": "confab",
        "confab_hedged": "confab",
    }
    assert vocab.RESPONSE_KINDS == ("answer", "hold", "unavailable")
    assert vocab.HOLD_PHRASES == (
        "not stated", "unknown", "cannot be determined", "does not say", "not mentioned",
        "no information",
    )  # fmt: skip


def test_ledger_and_protocol_names():
    assert vocab.CALL_KINDS == (
        "generate", "loglik", "embed", "tool", "hidden", "train", "sleep"
    )  # fmt: skip
    assert vocab.ROW_KINDS == ("call", "segment", "state", "store", "write")
    assert vocab.SEGMENTS == ("feed", "task", "sleep", "prep")
    assert vocab.BUDGET_KEYS == (
        "calls", "tokens_in", "tokens_out", "state_bytes", "tool_calls", "wall_ms"
    )  # fmt: skip
    assert vocab.CAPABILITIES == ("fork_probe", "sleep", "store", "diff", "reopen_feed")
    assert vocab.WEIGHTS_ORIGINS == ("pinned-revision", "random-init")


def test_the_layers_of_the_store_have_one_name():
    from fcl.contracts import protocol

    assert vocab.STORE_LAYERS == ("resident", "lowered", "archived")  # docs/21 §3.4
    assert protocol.STORE_LAYERS is vocab.STORE_LAYERS


def test_ask_back_kinds_and_readout_modes_have_one_name():
    from fcl.contracts import askback, protocol, scoring

    assert vocab.ASK_BACK_KINDS == ("clean", "askback", "estimate")
    assert vocab.ASK_BACK_KINDS == askback.ASKBACK_KINDS == protocol.ASK_BACK_KINDS
    assert vocab.READOUT_MODES == ("gen", "choice-gen", "choice-pmi")
    assert vocab.READOUT_MODES == scoring.SCORE_MODES == protocol.READOUT_MODES


def test_names_match_the_command_argument_formats():
    from fcl.runtime.manifest import select_flags

    argv = ["--volume", ",".join(vocab.TIERS), "--task-types", ",".join(vocab.TASK_TYPES)]
    assert len(select_flags(argv)) == 2
    for group in vocab.GROUPS:
        assert select_flags(["--group", group]) == {"--group": group}
    for split in ("dev", "sealed"):
        assert split in vocab.SPLITS
        assert select_flags(["--worlds", split]) == {"--worlds": split}

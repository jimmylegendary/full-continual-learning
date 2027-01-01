"""arm의 정의와 설정의 검사, 예산의 축(docs/21-p1-melete-mvp.md 3.2절, 4.6절, 6.4절, 8.3절).

정의의 표, 설정의 이름, hash의 글자, 장부의 합은 모두 손으로 적었다. 허용오차와 임계의 값은
문서에 아직 없다: 여기의 0.29 같은 수는 셈을 보려는 합성 값이고 정해진 값이 아니다.
"""

from __future__ import annotations

import hashlib
import math
import subprocess
import sys
from pathlib import Path

import pytest

from fcl.bench.arms.manifest import arm_settings
from fcl.contracts import adapter, canon, clock, files, prompt, registry, scoring
from fcl.contracts.adapter import StateSize
from fcl.contracts.errors import ARM_NOT_AVAILABLE, BAD_REQUEST, LEDGER_MISMATCH
from fcl.contracts.meter import MeterContext, MeterRecorder
from fcl.model.contracts import arms, ask_reply
from fcl.model.contracts.arms import (
    AXES,
    DEFINITION_SHA256,
    DEFINITIONS,
    NOT_DEFINED,
    arm_manifest,
    check_axis,
    check_manifest,
    compute_tflop,
    definition,
    render,
    write_steps,
)
from tests.contract import mini_worlds
from tests.p1.contract.test_clocks import refused
from tests.p1.contract.test_judging import accepted

ROOT = Path(__file__).resolve().parents[3]

COMMON = ["prompt_template_sha256", "chat_template_applied", "max_new_tokens", "stop_rule",
          "retry_limit", "answer_reserve_tokens", "pmi_prior_context",
          "pmi_option_prefix"]  # fmt: skip
# 두 시작: 학습된 checkpoint의 것과 규칙으로 뽑은 것
CHECKPOINT = ["ol1_checkpoint_id", "ol1_checkpoint_sha256"]
RULE = ["a0_rule", "a0_seed", "eta"]
WRITING = ["ol1_checkpoint_id", "ol1_checkpoint_sha256", "repro_tag", "a0_rule", "a0_seed",
           "eta", "k_w", "write_clip", "augment_stage"]  # fmt: skip
SLEEPING = ["sleep_ep", "distill_ratio", "r_s", "sleep_rule"]
SHARED = WRITING + SLEEPING
MELETE = ["n_f", "m", "write_scale", "rollback_rule", "n_min", "tau_f", "tau_g", "tau_z",
          "tau_f_q", "tau_a", "tau_cap", "tau_f2", "thresholds_version", "k_res", "archive_rule",
          "ask_reply_sha256"]  # fmt: skip
SETTING_NAMES = {
    "hope": COMMON + SHARED,
    "hope-nosleep": COMMON + WRITING,
    "mel-full": COMMON + SHARED + MELETE,
}
LEARNING = list(SETTING_NAMES)

COLUMNS = ["name", "group", "fast_branch", "fast_rank", "writes", "judge", "rollback",
           "verify_candidates", "store", "sleep", "ask_back", "steps", "settings"]  # fmt: skip
TABLE = [
    ["base", "transformer", False, None, "none", False, False, None, False, "none", False,
     [1, 2, 4, 6, 7, 11, 13], None],
    ["ctx-full", "transformer", False, None, "none", False, False, None, False, "none", False,
     [1, 2, 4, 6, 7, 11, 13], None],
    ["hope", "hope", True, 8, "every-piece", False, False, None, False, "distill-and-empty", False,
     [1, 2, 3, 4, 5, 6, 7, 10, 11, 12, 13], SETTING_NAMES["hope"]],
    ["hope-nosleep", "hope", True, 8, "every-piece", False, False, None, False, "none", False,
     [1, 2, 3, 4, 5, 6, 7, 11, 12, 13], SETTING_NAMES["hope-nosleep"]],
    ["mel-full", "melete", True, 8, "judged", True, True, 3, True, "distill-and-keep", True,
     [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13], SETTING_NAMES["mel-full"]],
]  # fmt: skip

LATER = [
    "mel-nostore", "mel-nostore-cap", "mel-noswitch", "mel-alwayswrite",
    "mel-fixdepth", "mel-nosleep", "mel-untrained", "mel-noask", "mel-oracle", "mel-randjudge",
    "mel-randdelta", "mel-lexroute", "mel-revalloc", "mel-randalloc", "replay-only",
    "ctx-full-adapt", "rag-adapt", "ft-full", "ft-lora", "ft-replay", "ft-full-adapt",
    "ft-lora-adapt", "ft-replay-adapt",
]  # fmt: skip

HASHES = {
    "base": "3b00940d14a964eb6c65d5a454d2ca925c20b2bc026fe6efcdd8fa3d4ed24b7b",
    "ctx-full": "2bbb207e2a26a7795fe503cb8b0ee1b34a5ad4dc5d6f2d0426d1a75b4a1146c5",
    "hope": "2a73ecdcd3d77d202993b3df23289ccd51a98035d8d2924f2402927c62708795",
    "hope-nosleep": "a6e8e677a9e8e006b8f690b6f966f637632833eefd9134a616118d03598b6c89",
    "mel-full": "60e3bbeac6827e973f2acd578a06e8eb3339a6a9b651ba7181f27298e0e00fd4",
}
BASE_JSON = (
    '{"ask_back":false,"fast_branch":false,"fast_rank":null,"group":"transformer","judge":false,'
    '"name":"base","rollback":false,"settings":null,"sleep":"none",'
    '"steps":["1","2","4","6","7","11","13"],"store":false,"verify_candidates":null,'
    '"writes":"none"}'
)


def exactly(left, right):
    """값과 타입이 같은가. 1과 True, 8과 8.0을 가른다."""
    if type(left) is not type(right):
        return False
    if isinstance(left, list):
        return len(left) == len(right) and all(map(exactly, left, right))
    return left == right


def settings(name, **changes):
    """공통 여덟 칸만 채우고 나머지는(두 시작의 다섯도) 정하지 않은 설정."""
    given = dict.fromkeys(SETTING_NAMES[name]) | {
        "prompt_template_sha256": prompt.PROMPT_TEMPLATE_SHA256,
        "chat_template_applied": True,
        "max_new_tokens": 40,
        "stop_rule": "newline-after-text",
        "retry_limit": prompt.RETRY_LIMIT,
        "answer_reserve_tokens": 40,
        "pmi_prior_context": "Answer:",
        "pmi_option_prefix": " ",
    }
    assert set(changes) <= set(given)
    return given | changes


def manifest(name, **changes):
    """맞는 설정으로 만든 dict에서 칸을 바꾼 것."""
    return accepted(arm_manifest, name, settings(name)) | changes


# --- 정의 ---------------------------------------------------------------------------


def test_the_five_definitions():
    assert [arm.name for arm in DEFINITIONS] == [
        "base", "ctx-full", "hope", "hope-nosleep", "mel-full",
    ]  # fmt: skip
    for arm, row in zip(DEFINITIONS, TABLE, strict=True):
        record = arm.to_record()
        assert list(record) == COLUMNS
        for column, value in zip(COLUMNS, row, strict=True):
            assert exactly(record[column], value), (arm.name, column)
        assert definition(arm.name) is arm


def test_hope_without_sleep_differs_from_hope_only_by_sleep():
    hope, nosleep = definition("hope").to_record(), definition("hope-nosleep").to_record()
    assert [column for column in COLUMNS if hope[column] != nosleep[column]] == [
        "name", "sleep", "steps", "settings",
    ]  # fmt: skip
    assert [step for step in hope["steps"] if step not in nosleep["steps"]] == [10]
    assert [name for name in hope["settings"] if name not in nosleep["settings"]] == SLEEPING


def test_the_number_of_settings():
    assert [arm.settings and len(arm.settings) for arm in DEFINITIONS] == [None, None, 21, 17, 37]


@pytest.mark.parametrize("chat_template", [True, False])
def test_the_common_settings_are_those_of_the_bench(chat_template):
    """시험대가 base에 적는 이름에서 arm과 context를 뺀 것이 공통 여덟이다."""
    bench = accepted(arm_settings, "base", chat_template)
    assert [name for name in bench if name not in ("arm", "context")] == COMMON
    assert [item.name for item in arms.SETTINGS][: len(COMMON)] == COMMON
    # 시험대의 값을 그대로 옮긴 설정을 받는다(빈 글인 후보 앞의 글도)
    given = {name: bench[name] for name in COMMON}
    for name in LEARNING:
        made = accepted(arm_manifest, name, settings(name, **given))
        assert {key: made[key] for key in COMMON} == given


def test_every_setting_has_a_kind_a_meaning_and_a_source():
    assert [item.name for item in arms.SETTINGS] == SETTING_NAMES["mel-full"]
    kinds = {
        "text": {"stop_rule", "pmi_prior_context", "ol1_checkpoint_id", "repro_tag", "a0_rule",
                 "augment_stage", "sleep_rule", "write_scale", "rollback_rule",
                 "thresholds_version", "archive_rule"},
        "string": {"pmi_option_prefix"},
        "count": {"max_new_tokens", "retry_limit", "answer_reserve_tokens", "k_w", "r_s", "n_f",
                  "m", "n_min", "k_res"},
        "index": {"a0_seed"},
        "real": {"eta", "write_clip", "sleep_ep", "distill_ratio", "tau_f", "tau_g", "tau_z",
                 "tau_f_q", "tau_a", "tau_cap", "tau_f2"},
        "flag": {"chat_template_applied"},
        "sha256": {"prompt_template_sha256", "ol1_checkpoint_sha256", "ask_reply_sha256"},
    }  # fmt: skip
    for kind, names in kinds.items():
        assert {item.name for item in arms.SETTINGS if item.kind == kind} == names
    for item in arms.SETTINGS:
        assert item.meaning and item.source.startswith("docs/") and "절" in item.source
    assert {item.name for item in arms.SETTINGS if item.required} == set(COMMON)


# 새 칸 여섯: 이름 → (평문의 종류, 뜻, 출처)
NEW = {
    "answer_reserve_tokens": ("수", "답의 여유. 입력과의 합이 한도를 넘으면 부르지 않는다",
                              "docs/22-p0-p1-contract.md 3절 C5"),
    "pmi_prior_context": ("글", "choice-pmi의 사전 문맥", "docs/22-p0-p1-contract.md 3절 C5"),
    "pmi_option_prefix": ("빈 글도 되는 글", "choice-pmi의 후보 앞의 글",
                          "docs/22-p0-p1-contract.md 3절 C5"),
    "a0_rule": ("글", "checkpoint가 없을 때 A0를 뽑는 규칙",
                "docs/21-p1-melete-mvp.md 3.10절, 6.4절"),
    "a0_seed": ("0부터의 정수", "그 규칙의 seed", "docs/21-p1-melete-mvp.md 3.10절, 6.4절"),
    "eta": ("실수", "checkpoint가 없을 때 모든 층에 같은 쓰기 step 크기",
            "docs/21-p1-melete-mvp.md 4.2절"),
}  # fmt: skip


def test_the_six_new_settings():
    found = {item.name: item for item in arms.SETTINGS if item.name in NEW}
    assert list(found) == list(NEW)
    for name, (_, meaning, source) in NEW.items():
        assert (found[name].meaning, found[name].source) == (meaning, source)


def test_the_names_that_are_not_defined_yet():
    assert list(NOT_DEFINED) == LATER
    assert len(LATER) == len(set(LATER)) == 23
    assert not set(LATER) & {"base", "ctx-full", "hope", "hope-nosleep", "mel-full"}


def test_the_names_agree_with_the_registry():
    planned = [name for table in registry.ARMS.values() for name in table if table[name] == "P1"]
    assert len(planned) == 25
    assert set(planned) == {"hope", "mel-full"} | set(LATER)
    assert registry.ARMS["hope"]["hope-nosleep"] is None
    assert registry.ARMS["melete"]["replay-only"] == "P1"
    for name, group, *_ in TABLE:
        assert name in registry.ARMS[group]


# --- hash ---------------------------------------------------------------------------


def test_the_hashes_of_the_definitions():
    assert dict(DEFINITION_SHA256) == HASHES
    for name, expected in HASHES.items():
        assert canon.hash_obj(definition(name).to_record()) == expected
    assert hashlib.sha256(BASE_JSON.encode("utf-8")).hexdigest() == HASHES["base"]


def test_the_hashes_are_written_in_the_code():
    source = Path(arms.__file__).read_text(encoding="utf-8")
    assert all(source.count(f'"{expected}"') == 1 for expected in HASHES.values())


# --- 이름 ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", LATER)
def test_an_arm_that_is_not_defined_yet(name):
    with refused(ARM_NOT_AVAILABLE, name, "not defined yet"):
        definition(name)
    with refused(ARM_NOT_AVAILABLE, name, "not defined yet"):
        arm_manifest(name, {})


@pytest.mark.parametrize("name", ["rag", "Hope", "", None, 1, ["hope"]])
def test_an_unknown_arm(name):
    with refused(BAD_REQUEST, "name"):
        definition(name)


# --- 설정 ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name, size, unset",
    [
        ("hope", 34, SHARED),
        ("hope-nosleep", 30, WRITING),
        ("mel-full", 50, SHARED + [n for n in MELETE if n not in ("tau_cap", "tau_f2")]),
    ],
)
def test_a_manifest_with_only_the_common_settings(name, size, unset):
    made = manifest(name)
    assert len(unset) == {"hope": 13, "hope-nosleep": 9, "mel-full": 27}[name]
    assert accepted(check_manifest, made) == tuple(unset)
    assert list(made) == COLUMNS[:-1] + ["definition_sha256"] + SETTING_NAMES[name]
    assert len(made) == size
    row = next(row for row in TABLE if row[0] == name)
    assert all(exactly(made[c], v) for c, v in zip(COLUMNS[:-1], row, strict=False))
    assert made["definition_sha256"] == HASHES[name]
    assert {key: made[key] for key in SETTING_NAMES[name]} == settings(name)
    # 파일에 쓰고 다시 읽은 것도 같은 결과다
    assert accepted(check_manifest, canon.parse_json(canon.json_bytes(made))) == tuple(unset)


# 셈을 보려는 합성 값이다. 정해진 값이 아니다. 학습된 checkpoint의 시작이라 규칙의 셋이 없다.
FILLED = {
    "ol1_checkpoint_id": "ckpt", "ol1_checkpoint_sha256": "a" * 64, "repro_tag": "tag",
    "a0_rule": None, "a0_seed": None, "eta": None, "k_w": 1,
    "write_clip": 0.5, "augment_stage": "stage", "sleep_ep": 2, "distill_ratio": 0.25, "r_s": 1,
    "sleep_rule": "rule", "n_f": 1, "m": 1, "write_scale": "rule", "rollback_rule": "rule",
    "n_min": 1, "tau_f": 0.5, "tau_g": -0.5, "tau_z": 0, "tau_f_q": 0.5, "tau_a": -1.5,
    "tau_cap": 0.5, "tau_f2": 0.5, "thresholds_version": "v", "k_res": 1, "archive_rule": "rule",
    "ask_reply_sha256": ask_reply.REPLY_SHA256,
}  # fmt: skip


# 규칙으로 뽑은 시작: checkpoint의 둘이 없다
BY_RULE = FILLED | dict.fromkeys(CHECKPOINT) | {
    "a0_rule": "rule", "a0_seed": 7, "eta": 0.5,
}  # fmt: skip


def filled(name, start):
    """시작 하나만 채우고 나머지 칸을 모두 채운 dict."""
    given = {key: value for key, value in start.items() if key in SETTING_NAMES[name]}
    return accepted(arm_manifest, name, settings(name, **given))


@pytest.mark.parametrize("name", LEARNING)
@pytest.mark.parametrize("start", [FILLED, BY_RULE])
def test_every_setting_can_be_filled(name, start):
    made = filled(name, start)
    assert accepted(check_manifest, made) == ()
    # 하나를 비우면 그 이름만 돌아온다
    assert accepted(check_manifest, made | {"k_w": None}) == ("k_w",)


@pytest.mark.parametrize("name", LEARNING)
def test_one_start_is_enough(name):
    by_checkpoint, by_rule = filled(name, FILLED), filled(name, BY_RULE)
    assert [by_checkpoint[key] for key in RULE] == [None, None, None]
    assert [by_rule[key] for key in CHECKPOINT] == [None, None]
    # 값이 있는 쪽에서 빠진 null만 센다
    for key in CHECKPOINT:
        assert accepted(check_manifest, by_checkpoint | {key: None}) == (key,)
    for key in RULE:
        assert accepted(check_manifest, by_rule | {key: None}) == (key,)
    assert accepted(check_manifest, by_rule | {"a0_rule": None, "eta": None}) == (
        "a0_rule", "eta",
    )  # fmt: skip
    # seed 0도 값이다
    assert accepted(check_manifest, by_rule | {"a0_seed": 0}) == ()
    only_seed = by_rule | {"a0_rule": None, "eta": None, "a0_seed": 0}
    assert accepted(check_manifest, only_seed) == ("a0_rule", "eta")


@pytest.mark.parametrize("name", LEARNING)
def test_without_a_start_the_five_are_unset(name):
    made = filled(name, FILLED) | dict.fromkeys(CHECKPOINT)
    assert accepted(check_manifest, made) == (
        "ol1_checkpoint_id", "ol1_checkpoint_sha256", "a0_rule", "a0_seed", "eta",
    )  # fmt: skip


@pytest.mark.parametrize("name", LEARNING)
@pytest.mark.parametrize("trained", CHECKPOINT)
@pytest.mark.parametrize("drawn", RULE)
def test_the_two_starts_do_not_come_together(name, trained, drawn):
    pair = {trained: FILLED[trained], drawn: BY_RULE[drawn]}
    made = filled(name, FILLED) | dict.fromkeys(CHECKPOINT + RULE) | pair
    with refused(BAD_REQUEST, trained, drawn):
        check_manifest(made)
    with refused(BAD_REQUEST, trained, drawn):
        arm_manifest(name, settings(name, **pair))
    # seed 0도 값이다
    with refused(BAD_REQUEST, trained, "a0_seed"):
        arm_manifest(name, settings(name, **{trained: FILLED[trained], "a0_seed": 0}))


def test_the_bench_hashes_the_manifest_and_sees_a_change():
    first = adapter.arm_manifest_sha256(manifest("hope"))
    assert first == adapter.arm_manifest_sha256(manifest("hope"))
    second = adapter.arm_manifest_sha256(accepted(arm_manifest, "hope", settings("hope", k_w=2)))
    assert len({first, second, adapter.arm_manifest_sha256(manifest("mel-full"))}) == 3


WITHOUT_10 = [1, 2, 3, 4, 5, 6, 7, 11, 12, 13]


@pytest.mark.parametrize(
    "column, value",
    [
        ("sleep", "distill-and-empty"),
        ("steps", [1, 2, 3, 4, 5, 6, 7, 10, 11, 12, 13]),
        ("definition_sha256", HASHES["hope"]),
    ],
)
def test_a_manifest_of_hope_without_sleep_that_is_that_of_hope(column, value):
    with refused(BAD_REQUEST, column):
        check_manifest(manifest("hope-nosleep", **{column: value}))


@pytest.mark.parametrize("column", SLEEPING)
def test_hope_without_sleep_has_no_settings_of_sleep(column):
    with refused(BAD_REQUEST, column):
        check_manifest(manifest("hope-nosleep") | {column: None})
    with refused(BAD_REQUEST, column):
        arm_manifest("hope-nosleep", settings("hope-nosleep") | {column: None})


@pytest.mark.parametrize(
    "column, value",
    [
        ("store", True),
        ("judge", True),
        ("rollback", True),
        ("ask_back", True),
        ("verify_candidates", 3),
        ("fast_branch", False),
        ("fast_branch", 1),
        ("fast_rank", 16),
        ("fast_rank", 8.0),
        ("fast_rank", "8"),
        ("writes", "judged"),
        ("sleep", "distill-and-keep"),
        ("group", "melete"),
        ("steps", WITHOUT_10),
        ("steps", [True, *range(2, 8), 10, 11, 12, 13]),
        ("definition_sha256", HASHES["mel-full"]),
        ("definition_sha256", None),
    ],
)
def test_a_manifest_that_differs_from_the_definition(column, value):
    with refused(BAD_REQUEST, column):
        check_manifest(manifest("hope", **{column: value}))


@pytest.mark.parametrize("value", [2, 3.0, None])
def test_the_number_of_verified_candidates_of_mel_full(value):
    with refused(BAD_REQUEST, "verify_candidates"):
        check_manifest(manifest("mel-full", verify_candidates=value))


def test_the_columns_are_closed():
    made = manifest("hope")
    for column in ("k_w", "store", "definition_sha256", "stop_rule"):
        with refused(BAD_REQUEST, column):
            check_manifest({key: value for key, value in made.items() if key != column})
    for extra in ("tau_f", "settings", "anything"):
        with refused(BAD_REQUEST, extra):
            check_manifest(made | {extra: None})


def test_the_given_settings_are_exactly_the_settings_of_the_arm():
    given = settings("hope")
    with refused(BAD_REQUEST, "k_w"):
        arm_manifest("hope", {key: value for key, value in given.items() if key != "k_w"})
    # 정의의 칸을 설정으로 넘겨 덮을 수 없다. 값이 정의와 같아도 받지 않는다
    for extra, value in (("tau_f", None), ("store", False), ("name", "hope")):
        with refused(BAD_REQUEST, extra):
            arm_manifest("hope", given | {extra: value})


@pytest.mark.parametrize("wrong", [None, [], "hope", {}, {"name": None}, {"name": "rag"}])
def test_what_is_not_a_manifest(wrong):
    with refused(BAD_REQUEST):
        check_manifest(wrong)


def test_settings_are_a_mapping():
    for wrong in (None, list(settings("hope")), "k_w"):
        with refused(BAD_REQUEST, "settings"):
            arm_manifest("hope", wrong)


@pytest.mark.parametrize(
    "column, value",
    [
        ("k_w", 0),
        ("k_w", True),
        ("k_w", 2.5),
        ("k_w", "3"),
        ("write_clip", math.nan),
        ("write_clip", math.inf),
        ("write_clip", 1e23),
        ("write_clip", True),
        ("write_clip", "1"),
        ("repro_tag", ""),
        ("repro_tag", 1),
        ("ol1_checkpoint_sha256", "a" * 63),
        ("ol1_checkpoint_sha256", "a" * 64 + "\n"),
        ("a0_seed", -1),
        ("a0_seed", True),
        ("a0_seed", 1.0),
        ("a0_seed", "0"),
        ("a0_rule", ""),
        ("eta", math.nan),
        ("eta", -1e23),
        ("eta", True),
        ("eta", "1"),
        # 공통 칸
        *((column, None) for column in COMMON),
        ("pmi_option_prefix", 0),
        ("pmi_prior_context", ""),
        ("answer_reserve_tokens", 0),
        ("answer_reserve_tokens", True),
        ("prompt_template_sha256", "0" * 64),
        ("chat_template_applied", 1),
        ("stop_rule", ""),
        ("max_new_tokens", 0),
        ("max_new_tokens", 40.0),
        ("retry_limit", 0),
        ("retry_limit", 2),
        ("retry_limit", True),
    ],
)
def test_a_setting_with_a_wrong_value(column, value):
    with refused(BAD_REQUEST, column):
        arm_manifest("hope", settings("hope", **{column: value}))
    with refused(BAD_REQUEST, column):
        check_manifest(manifest("hope", **{column: value}))


def test_a_large_integer_setting_can_be_written_as_json():
    made = arm_manifest("hope", settings("hope", write_clip=10**23))
    assert canon.parse_json(canon.json_bytes(made))["write_clip"] == 10**23


@pytest.mark.parametrize(
    "column, value", [("a0_seed", 0), ("a0_seed", 2001), ("pmi_option_prefix", ""),
                      ("pmi_option_prefix", " ")],
)  # fmt: skip
@pytest.mark.parametrize("name", LEARNING)
def test_a_setting_with_a_right_value(name, column, value):
    made = accepted(arm_manifest, name, settings(name, **{column: value}))
    assert exactly(made[column], value)
    assert column not in accepted(check_manifest, made)


def test_a_refused_value_is_not_in_the_error():
    with refused(BAD_REQUEST, "ol1_checkpoint_sha256") as caught:
        check_manifest(manifest("hope", ol1_checkpoint_sha256="some private words"))
    assert "private" not in caught.value.message


@pytest.mark.parametrize("given, absent", [("tau_cap", "tau_f2"), ("tau_f2", "tau_cap")])
def test_the_optional_thresholds_come_together(given, absent):
    with refused(BAD_REQUEST, "tau_cap", "tau_f2"):
        check_manifest(manifest("mel-full", **{given: 0.5, absent: None}))
    both = accepted(check_manifest, manifest("mel-full", tau_cap=0.5, tau_f2=0.5))
    assert both == accepted(check_manifest, manifest("mel-full"))


def test_the_hash_of_the_ask_reply_is_the_present_one():
    with refused(BAD_REQUEST, "ask_reply_sha256"):
        check_manifest(manifest("mel-full", ask_reply_sha256="0" * 64))
    unset = accepted(check_manifest, manifest("mel-full", ask_reply_sha256=ask_reply.REPLY_SHA256))
    assert "ask_reply_sha256" not in unset and len(unset) == 26


@pytest.mark.parametrize("name", ["base", "ctx-full"])
def test_the_bench_decides_the_settings_of_the_transformer_arms(name):
    record = dict(zip(COLUMNS[:-1], next(row for row in TABLE if row[0] == name), strict=False))
    for given in ({}, {"max_new_tokens": 40}, None):
        with refused(BAD_REQUEST, name, "settings"):
            arm_manifest(name, given)
    with refused(BAD_REQUEST, name, "settings"):
        check_manifest(record | {"definition_sha256": HASHES[name]})


# --- 축의 값 ------------------------------------------------------------------------

SIZE = StateSize()


class Book:
    """`meter.MeterRecorder`로 만드는 합성 장부."""

    def __init__(self):
        now = iter(range(0, 10**12, 1_000_000))
        self.clock = clock.SegmentClock(
            "r1",
            monotonic_ns=lambda: next(now),
            clock_id="clock-a",
            utc_now=lambda: "2026-12-23T01:00:00Z",
        )
        self.rows = []
        self.meter = MeterRecorder(self.clock, self.rows.append, MeterContext(probe=True))

    def call(self, kind, tflop, **named):
        self.meter.call(
            kind, tokens_in_logical=1, tokens_out=0, wall_ms=1, tflop_est=tflop, **named
        )

    def close(self):
        self.rows.append(self.clock.close())


def example(prep=False, first=1.0, task=False):
    """조각 셋, 투입 끝, Sleep 한 번. 쓰기 0 + 2 + 0 + 5 + 11, 계산 1.0 + 4.5 + 2.0 + 5.0 + 7.0."""
    book = Book()
    if prep:
        book.clock.open("prep")
        book.call("train", 1000.0, n_backward=1)
        book.meter.write_step("train", steps=100)
        book.close()
    book.clock.open("feed", "in")
    with book.meter.feeding("a" * 64, "o01"):
        book.call("loglik", first)
        book.meter.state(SIZE)
    with book.meter.feeding("b" * 64, "o04"):
        book.call("loglik", 1.0)
        book.call("loglik", 1.0)
        book.meter.store_move(source="lowered", target="resident", moved_bytes=1000, wall_ms=3)
        book.call("train", 2.5, n_backward=1)
        book.meter.write_step("train", steps=2)
        book.meter.state(SIZE)
    with book.meter.feeding("c" * 64, "o12"):
        book.call("loglik", 1.0)
        book.call("loglik", 1.0)
        book.meter.state(SIZE)
    book.call("train", 5.0, n_backward=1)
    book.meter.write_step("train", steps=5)
    book.meter.state(SIZE)
    book.close()
    book.clock.open("sleep", "in")
    book.call("sleep", 7.0, n_backward=1)
    book.meter.write_step("sleep", steps=11)
    book.close()
    if task:
        book.clock.open("task", "in")
        book.call("loglik", 300.0)
        book.close()
    return book.rows


def test_the_four_axes():
    assert [(axis.name, axis.role, axis.unit) for axis in AXES] == [
        ("accept_tflop", "matched", "TFLOP"),
        ("trained_parameters", "matched", "개"),
        ("write_steps", "checked", "step"),
        ("compute_tflop", "checked", "TFLOP"),
    ]
    assert [axis.label for axis in AXES] == [
        "전방 등가 FLOPs",
        "학습되는 파라미터 수",
        "쓰기 수(허용오차 [τ_B])",
        "계산량(FLOPs, 허용오차 [τ_C])",
    ]
    assert {axis.source for axis in AXES} == {"docs/21-p1-melete-mvp.md 4.6절"}


@pytest.mark.parametrize("prep", [False, True])
def test_the_two_checked_values_of_a_ledger(prep):
    assert accepted(write_steps, example(prep), complete=False) == 18
    assert accepted(compute_tflop, example(prep), complete=False) == 19.5


def test_a_finished_ledger_does_not_count_the_task():
    rows = example(prep=True, task=True)
    assert (accepted(write_steps, iter(rows)), accepted(compute_tflop, iter(rows))) == (18, 19.5)


def test_an_unknown_amount_makes_the_sum_unknown():
    rows = example(first=None)
    assert accepted(compute_tflop, rows, complete=False) is None
    assert accepted(write_steps, rows, complete=False) == 18


def test_a_tool_call_is_not_a_model_operation():
    book = Book()
    book.clock.open("feed", "in")
    book.call("loglik", 1.5)
    book.meter.tool_call("read_file", argument_bytes=1, result_bytes=1, wall_ms=1)
    book.close()
    assert accepted(compute_tflop, book.rows, complete=False) == 1.5


def test_a_feed_without_operations_and_writes():
    book = Book()
    book.clock.open("feed", "in")
    with book.meter.feeding("a" * 64, "o01"):
        book.meter.state(SIZE)
    book.close()
    assert exactly(accepted(write_steps, book.rows, complete=False), 0)
    assert exactly(accepted(compute_tflop, book.rows, complete=False), 0.0)


@pytest.mark.parametrize("read", [write_steps, compute_tflop])
def test_an_unfinished_ledger_is_refused_by_default(read):
    with refused(LEDGER_MISMATCH):
        read(example())


# --- 축의 견줌 ----------------------------------------------------------------------


@pytest.mark.parametrize("axis", ["write_steps", "compute_tflop"])
@pytest.mark.parametrize(
    "value, reference, tolerance, status",
    [
        (100, 100, 0, "PASS"),
        (129, 100, 0.29, "PASS"),
        (130, 100, 0.29, "FAIL"),
        (71, 100, 0.29, "PASS"),
        (70, 100, 0.29, "FAIL"),
        (0, 0, 0.1, "PASS"),
        (1, 0, 0.1, "FAIL"),
        (129.0, 100.0, 0.29, "PASS"),
        (129.00001, 100, 0.29, "FAIL"),
    ],
)
def test_the_comparison_of_a_checked_axis(axis, value, reference, tolerance, status):
    found = accepted(check_axis, axis, value, reference, tolerance)
    assert (found.axis, found.status) == (axis, status)
    assert found.status in scoring.RESULT_STATUSES
    if status == "PASS":
        assert found.reason is None
    else:
        assert all(str(part) in found.reason for part in (axis, value, reference, tolerance))
        assert found.reason.isascii() and "\n" not in found.reason


@pytest.mark.parametrize("numbers", [(None, 100, 0.29), (129, None, 0.29), (129, 100, None)])
def test_a_missing_number_is_not_a_pass(numbers):
    found = accepted(check_axis, "write_steps", *numbers)
    assert (found.status, found.reason) == ("NOT RUN", None)


@pytest.mark.parametrize("name", ["accept_tflop", "trained_parameters", "tokens", "", None, []])
def test_only_a_checked_axis_is_compared(name):
    with refused(BAD_REQUEST, "axis"):
        check_axis(name, 1, 1, 0.1)


@pytest.mark.parametrize("wrong", [-1, -0.5, math.nan, math.inf, True, "1"])
@pytest.mark.parametrize("place", [0, 1, 2])
def test_the_numbers_of_the_comparison(wrong, place):
    for rest in (1, None):
        numbers = [rest, rest, rest]
        numbers[place] = wrong
        with refused(BAD_REQUEST, ("value", "reference", "tolerance")[place]):
            check_axis("write_steps", *numbers)


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    folder = tmp_path_factory.mktemp("world")
    mini_worlds.write_ex_f1(folder)
    names = files.world_names(files.read_world(folder / files.WORLD_FILE))["person"]
    return files.read_items(folder / files.ITEMS_FILE), names


def test_a_failed_axis_makes_the_run_invalid_in_the_bench(world):
    items, names = world
    answers = [
        scoring.Prediction(
            item.item_id, "over2", item.gold_by_cell["obs/over2"], (), "answer", None, None
        )
        for item in items
        if "obs/over2" in item.gold_by_cell
    ]
    assert len(answers) == 7

    def score(reasons):
        run = scoring.RunState(
            run_id="r1", mode="gen", rendering="obs", status="NOT RUN", grade=0,
            invalid_reasons=reasons, world_hash="0" * 64,
        )  # fmt: skip
        result = scoring.score_run(run, items, answers, names, tiers=("over2",))
        return result, {item["category"] for item in result["items"]}

    reason = accepted(check_axis, "write_steps", 130, 100, 0.29).reason
    result, categories = score((reason,))
    assert scoring.exit_code(result) == 3
    assert (categories, result["invalid_reasons"]) == ({"INVALID"}, [reason])
    result, categories = score(())
    assert scoring.exit_code(result) == 0
    assert "INVALID" not in categories


# --- 평문 ---------------------------------------------------------------------------


def block(text, head):
    """`head`로 시작하는 줄부터 다음 빈 줄까지."""
    return text[text.index(f"\n{head}") + 1 :].split("\n\n")[0].splitlines()


def test_the_plain_text_has_the_cells_of_the_arms():
    text = render()
    for number, (name, *rest) in enumerate(TABLE, 1):
        lines = block(text, f"{number}. {name}")
        assert f"   정의의 hash: {HASHES[name]}" in lines
        for column, value in zip(COLUMNS[1:-1], rest, strict=False):
            shown = {True: "true", False: "false", None: "null"}.get(
                value if isinstance(value, (bool, type(None))) else "", None
            )
            if shown is None:
                shown = ", ".join(map(str, value)) if isinstance(value, list) else str(value)
            assert f"   {column}: {shown}" in lines
        names = rest[-1]
        shown = "null" if names is None else f"{len(names)}개. {', '.join(names)}"
        assert f"   settings: {shown}" in lines


def test_the_plain_text_describes_the_attachment_site_outside_the_hash():
    lines = render().splitlines()
    site = "전 층의 FFN down-projection"
    assert f"- fast_branch: 빠른 가지({site}에 붙인 low-rank 변화량)가 있는가" in lines
    assert f"- 정의의 hash는 붙이는 자리를 덮지 않는다. 빠른 가지의 자리는 {site}이다." in lines


def test_the_plain_text_has_the_rest():
    text = render()
    lines = text.splitlines()
    for item in arms.SETTINGS:
        found = [line for line in lines if line.startswith(f"- {item.name} (")]
        assert len(found) == 1 and item.meaning in found[0] and item.source in found[0]
    assert "아직 정의하지 않은 arm 23개" in text
    assert ", ".join(LATER) in lines
    assert "arm 5개(" in text
    for name, (kind, meaning, source) in NEW.items():
        [found] = [line for line in lines if line.startswith(f"- {name} (")]
        assert found.startswith(f"- {name} ({kind}; ") and meaning in found and source in found
    [rule] = [line for line in lines if "두 시작" in line and line.startswith("- ")]
    for words in ("ol1_checkpoint_id, ol1_checkpoint_sha256", "a0_rule, a0_seed, eta",
                  "함께", "거부", "정하지 않은 칸"):  # fmt: skip
        assert words in rule
    for words in ("네 arm", "arm이 넷", "넷만 정의한다", "공통 칸 다섯", "arm 4개"):
        assert words not in text
    for axis in AXES:
        assert any(axis.name in line and axis.label in line for line in lines)
    for words in ("D-51", "D-57", "D-77", "D-85", "이 계약이 정한 것", "문서의 차이", "[τ_B]",
                  "P1-T08", "hope-nosleep도", "한계"):  # fmt: skip
        assert words in text
    assert text.endswith("\n") and not text.endswith("\n\n")
    assert "|" not in text and "<" not in text


def test_the_command_prints_the_same_text_without_heavy_libraries():
    heavy = "print([n for n in ('torch', 'transformers', 'numpy') if n in sys.modules])"
    program = (
        "import runpy, sys; "
        f"runpy.run_module('fcl.model.contracts.arms', run_name='__main__'); {heavy}"
    )
    done = [
        subprocess.run([sys.executable, *args], cwd=ROOT, capture_output=True, check=True).stdout
        for args in (
            ["-m", "fcl.model.contracts.arms"],
            ["-c", program],
            ["-c", f"import sys, fcl.model.contracts.arms; {heavy}"],
        )
    ]
    assert done[0].decode("utf-8") == render()
    assert done[1].decode("utf-8") == render() + "[]\n"
    assert done[2] == b"[]\n"

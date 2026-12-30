"""기반 표, 식별자, 쓰기 설정 hash, shard id.

정본: toy_world_spec.md 9.3절(식별자와 쓰기 설정 hash), README.md 4.2절(기반의
revision)과 7절(「등록한 기반 파일」). 식별자를 만드는 함수는 되읽는 함수(`parse_*`)와 짝이고, 되읽기는 만드는
함수가 낼 수 있는 글자만 받는다.

문서가 비워 둔 것과 여기서 정한 것:

- 자리와 rank의 글자는 `down-all-r8`처럼 소문자·숫자를 `-`로 이은 낱말이다. 어느 자리를
  돌릴 수 있는가는 실행기가 정한다.
- 조각의 번호는 context 안의 순서(1 ~ 5)이고 정정 조각은 6이다(4.1절의 `[Day 6]`).
  id에서는 6이 `r1`이다.
- 묶음 id(criteria.md 1절의 「묶음」. 조각 × 관계)는 `<조각 id>/<관계>`다.
- shard id(9.3절에 없다)는 `_`로 잇는다. 세계 id에는 `_`가 없고, 점과 `/`를 쓰지 않아
  runtime의 run id 규칙을 통과한다.

      spk1_<기반>_<세계 id>_write_k<k>                 판정 세계와 되풀이 세계의 쓰기
      spk1_<기반>_<세계 id>_write_k<k>_eta<η>          보정 세계의 쓰기
      spk1_<기반>_<세계 id>_control                    base와 ctx의 답(빈 가지)
      spk1_<기반>_empty_general-text                   빈 가지의 일반 글

  η는 `repr(float)`의 십진 표기를 지수 없이 풀어 쓰고 점을 `p`로 바꾼다(0.1 → `0p1`,
  1.0 → `1`, 0.00003 → `0p00003`).
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Base:
    """기반 후보 하나. 층 수·hidden·FFN 폭은 가지의 파라미터 수가 README 4.2절과 맞는다."""

    key: str
    model_id: str
    revision: str
    layers: int
    hidden: int
    ffn: int
    files: Mapping[str, str]  # 등록한 파일의 이름 -> sha256(README.md 7절의 표)


# 기반마다 등록한 여섯 파일(README.md 7절의 표를 글자 그대로 옮겼다). 끄거나 바꾸는 인자는 없다.
_FILES_135M = {
    "config.json": "8eb740e8bbe4cff95ea7b4588d17a2432deb16e8075bc5828ff7ba9be94d982a",
    "generation_config.json": "87b916edaaab66b3899b9d0dd0752727dff6666686da0504d89ae0a6e055a013",
    "model.safetensors": "5af571cbf074e6d21a03528d2330792e532ca608f24ac70a143f6b369968ab8c",
    "special_tokens_map.json": "2b7379f3ae813529281a5c602bc5a11c1d4e0a99107aaa597fe936c1e813ca52",
    "tokenizer.json": "9ca9acddb6525a194ec8ac7a87f24fbba7232a9a15ffa1af0c1224fcd888e47c",
    "tokenizer_config.json": "4ec77d44f62efeb38d7e044a1db318f6a939438425312dfa333b8382dbad98df",
}
_FILES_360M = {
    "config.json": "224f72354f10d617a359cc82ad15a3c96e866b9b2ffadb81997eeea9e88e22ee",
    "generation_config.json": "87b916edaaab66b3899b9d0dd0752727dff6666686da0504d89ae0a6e055a013",
    "model.safetensors": "e6bffe7435d7ddc10fd3b9a9efd429dafbacb1cb17015fb5562664e7532bf86e",
    "special_tokens_map.json": "2b7379f3ae813529281a5c602bc5a11c1d4e0a99107aaa597fe936c1e813ca52",
    "tokenizer.json": "9ca9acddb6525a194ec8ac7a87f24fbba7232a9a15ffa1af0c1224fcd888e47c",
    "tokenizer_config.json": "4ec77d44f62efeb38d7e044a1db318f6a939438425312dfa333b8382dbad98df",
}

BASES = {
    "s135": Base(
        key="s135",
        model_id="HuggingFaceTB/SmolLM2-135M-Instruct",
        revision="12fd25f77366fa6b3b4b768ec3050bf629380bac",
        layers=30,
        hidden=576,
        ffn=1536,
        files=_FILES_135M,
    ),
    "s360": Base(
        key="s360",
        model_id="HuggingFaceTB/SmolLM2-360M-Instruct",
        revision="a10cc1512eabd3dde888204e902eca88bddb4951",
        layers=32,
        hidden=960,
        ffn=2560,
        files=_FILES_360M,
    ),
}

# 무작위 초기화 소형 모델(시험과 리허설)의 표지. 그 결과는 증거가 아니다.
TINY_MODEL_ID = "random-init-tiny"
TINY_MODEL_REVISION = "0" * 40

SPLITS = ("main", "cal", "train")
RELATIONS = ("work", "house", "cloak", "lamp")
KINDS = ("diff", "same", "hop2", "revise", "keep")
# 2-hop 질문만 사람에게 묻는다. 나머지는 사실에 묻는다.
PERSON_KINDS = ("hop2",)
READINGS = ("solo", "v5", "v6")
CONDITIONS = ("base", "ctx", "write", "wrong")

CONTEXTS = 8
PEOPLE_PER_CONTEXT = 25
ORIGINAL_PIECES = 5
CORRECTION_NUMBER = 6

SITE_DOWN_ALL_R8 = "down-all-r8"

# 쓰기 설정의 두 문자열. 학습 없는 쓰기의 A0 규칙과 손실이다(README.md 5절).
A0_RULE = "normal-std-inv-sqrt-in"
LOSS = "next-token-ce-mean"

AUGMENTATIONS = ("none", "b", "c")
WRITE_METHODS = ("untrained", "ol1-first", "ol1-second")
WRITE_SETTING_KEYS = (
    "a0_rule",
    "augmentation",
    "dtype",
    "eta",
    "loss",
    "norm_clip",
    "ol1_checkpoint_sha256",
    "write_method",
)
HASH_PREFIX = 12

_NUMBER = r"(?:0|[1-9][0-9]*)"
_POSITIVE = r"[1-9][0-9]*"
_SITE = r"[a-z0-9]+(?:-[a-z0-9]+)*"
_WORLD = rf"toy1-(?:{'|'.join(SPLITS)})-{_NUMBER}"
_CONTEXT = rf"{_WORLD}/c[0-{CONTEXTS - 1}]"
_PIECE = rf"{_CONTEXT}/(?:p[1-{ORIGINAL_PIECES}]|r1)"
_PERSON = rf"{_CONTEXT}/e(?:[01][0-9]|2[0-4])"
_BRANCH_READING = rf"v[1-6]|solo-p[1-{ORIGINAL_PIECES}]"


def base_for(key: str) -> Base:
    try:
        return BASES[key]
    except KeyError:
        raise ValueError(f"unknown base: {key!r}") from None


def _match(pattern: str, text: str, what: str) -> re.Match:
    found = re.fullmatch(pattern, text) if isinstance(text, str) else None
    if found is None:
        raise ValueError(f"not a {what}: {text!r}")
    return found


def _integer(value, what: str, low: int, high: int | None = None) -> int:
    if type(value) is not int or value < low or (high is not None and value > high):
        raise ValueError(f"{what} is out of range: {value!r}")
    return value


# --- world, context, piece, fact, question ---------------------------------


@dataclass(frozen=True)
class World:
    split: str
    seed: int

    @property
    def id(self) -> str:
        return world_id(self.split, self.seed)


def world_id(split: str, world_seed: int) -> str:
    if split not in SPLITS:
        raise ValueError(f"unknown split: {split!r}")
    return f"toy1-{split}-{_integer(world_seed, 'world_seed', 0)}"


def parse_world_id(text: str) -> World:
    _match(_WORLD, text, "world id")
    _, split, seed = text.split("-")
    return World(split=split, seed=int(seed))


def context_id(world: str, context: int) -> str:
    parse_world_id(world)
    return f"{world}/c{_integer(context, 'context', 0, CONTEXTS - 1)}"


def parse_context_id(text: str) -> tuple[str, int]:
    """(세계 id, context 번호)."""
    _match(_CONTEXT, text, "context id")
    world, context = text.rsplit("/", 1)
    return world, int(context[1:])


def piece_id(context: str, number: int) -> str:
    parse_context_id(context)
    _integer(number, "piece number", 1, CORRECTION_NUMBER)
    return f"{context}/r1" if number == CORRECTION_NUMBER else f"{context}/p{number}"


def parse_piece_id(text: str) -> tuple[str, int]:
    """(context id, 번호). 정정 조각의 번호는 6이다."""
    _match(_PIECE, text, "piece id")
    context, piece = text.rsplit("/", 1)
    return context, CORRECTION_NUMBER if piece == "r1" else int(piece[1:])


def person_id(context: str, person: int) -> str:
    parse_context_id(context)
    return f"{context}/e{_integer(person, 'person', 0, PEOPLE_PER_CONTEXT - 1):02d}"


def parse_person_id(text: str) -> tuple[str, int]:
    _match(_PERSON, text, "person id")
    context, person = text.rsplit("/", 1)
    return context, int(person[1:])


def fact_id(context: str, person: int, relation: str) -> str:
    if relation not in RELATIONS:
        raise ValueError(f"unknown relation: {relation!r}")
    return f"{person_id(context, person)}/{relation}"


def parse_fact_id(text: str) -> tuple[str, int, str]:
    """(context id, 사람 번호, 관계)."""
    _match(rf"{_PERSON}/(?:{'|'.join(RELATIONS)})", text, "fact id")
    person_text, relation = text.rsplit("/", 1)
    context, person = parse_person_id(person_text)
    return context, person, relation


@dataclass(frozen=True)
class Question:
    context: str
    person: int
    relation: str | None  # 2-hop 질문은 None
    kind: str


def question_id(subject: str, kind: str) -> str:
    """`subject`는 2-hop이면 사람 id, 나머지 종류면 사실 id다."""
    if kind not in KINDS:
        raise ValueError(f"unknown question kind: {kind!r}")
    if kind in PERSON_KINDS:
        parse_person_id(subject)
    else:
        parse_fact_id(subject)
    return f"{subject}/{kind}"


def parse_question_id(text: str) -> Question:
    _match(r".+/(?:%s)" % "|".join(KINDS), text, "question id")
    subject, kind = text.rsplit("/", 1)
    if kind in PERSON_KINDS:
        context, person = parse_person_id(subject)
        return Question(context=context, person=person, relation=None, kind=kind)
    context, person, relation = parse_fact_id(subject)
    return Question(context=context, person=person, relation=relation, kind=kind)


def bundle_id(piece: str, relation: str) -> str:
    parse_piece_id(piece)
    if relation not in RELATIONS:
        raise ValueError(f"unknown relation: {relation!r}")
    return f"{piece}/{relation}"


# --- write settings and branch ---------------------------------------------


def _positive_float(value, what: str) -> float:
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        raise ValueError(f"{what} must be a finite positive number: {value!r}")
    return float(value)


def check_write_settings(settings) -> dict:
    """여덟 키를 가진 사전을 검사하고 `eta`와 `norm_clip`을 float로 바꾼 사본을 준다."""
    if set(settings) != set(WRITE_SETTING_KEYS):
        missing = sorted(set(WRITE_SETTING_KEYS) - set(settings))
        extra = sorted(set(settings) - set(WRITE_SETTING_KEYS))
        raise ValueError(f"write settings: missing {missing}, unexpected {extra}")
    checked = dict(settings)
    for key in ("a0_rule", "dtype", "loss"):
        if not isinstance(checked[key], str) or not checked[key]:
            raise ValueError(f"write settings: {key} must be a non-empty string")
    if checked["augmentation"] not in AUGMENTATIONS:
        raise ValueError(f"write settings: augmentation is one of {AUGMENTATIONS}")
    if checked["write_method"] not in WRITE_METHODS:
        raise ValueError(f"write settings: write_method is one of {WRITE_METHODS}")
    checked["norm_clip"] = _positive_float(checked["norm_clip"], "norm_clip")
    checkpoint = checked["ol1_checkpoint_sha256"]
    if checked["write_method"] == "untrained":
        checked["eta"] = _positive_float(checked["eta"], "eta")
        if checkpoint is not None:
            raise ValueError("write settings: untrained writing has no OL-1 checkpoint")
    else:
        if checked["eta"] is not None:
            raise ValueError("write settings: OL-1 takes its step sizes from the checkpoint")
        _match(r"[0-9a-f]{64}", checkpoint, "OL-1 checkpoint sha256")
    return checked


def write_settings(
    *,
    eta,
    augmentation: str = "none",
    dtype: str = "fp32",
    norm_clip=1.0,
    write_method: str = "untrained",
    ol1_checkpoint_sha256: str | None = None,
    a0_rule: str = A0_RULE,
    loss: str = LOSS,
) -> dict:
    return check_write_settings(
        {
            "a0_rule": a0_rule,
            "augmentation": augmentation,
            "dtype": dtype,
            "eta": eta,
            "loss": loss,
            "norm_clip": norm_clip,
            "ol1_checkpoint_sha256": ol1_checkpoint_sha256,
            "write_method": write_method,
        }
    )


def write_settings_bytes(settings) -> bytes:
    text = json.dumps(
        check_write_settings(settings),
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    return text.encode("utf-8")


def write_settings_hash(settings) -> str:
    return hashlib.sha256(write_settings_bytes(settings)).hexdigest()


@dataclass(frozen=True)
class Branch:
    context: str
    base: str
    site: str
    write_hash: str  # 앞 12자
    k: int
    init_seed: int
    reading: str  # v1 ~ v6, solo-p1 ~ solo-p5


def branch_id(
    context: str,
    base: str,
    site: str,
    write_hash: str,
    k: int,
    init_seed: int,
    reading: str,
) -> str:
    """`write_hash`는 쓰기 설정 hash 64자(앞 12자를 쓴다)이거나 그 앞 12자다."""
    parse_context_id(context)
    base_for(base)
    _match(_SITE, site, "site")
    _match(r"[0-9a-f]{12}(?:[0-9a-f]{52})?", write_hash, "write settings hash")
    _integer(k, "k", 1)
    _integer(init_seed, "init_seed", 0)
    _match(_BRANCH_READING, reading, "branch reading")
    return f"{context}/{base}/{site}/w{write_hash[:HASH_PREFIX]}/k{k}/i{init_seed}/{reading}"


def parse_branch_id(text: str) -> Branch:
    found = _match(
        rf"({_CONTEXT})/({'|'.join(BASES)})/({_SITE})/w([0-9a-f]{{{HASH_PREFIX}}})"
        rf"/k({_POSITIVE})/i({_NUMBER})/({_BRANCH_READING})",
        text,
        "branch id",
    )
    context, base, site, write_hash, k, init_seed, reading = found.groups()
    return Branch(context, base, site, write_hash, int(k), int(init_seed), reading)


# --- shard id ----------------------------------------------------------------

SHARD_KINDS = ("write", "control", "general-text")
_EMPTY = "empty"


@dataclass(frozen=True)
class Shard:
    base: str
    world: str | None  # 일반 글 shard는 None
    kind: str
    k: int | None = None
    eta: float | None = None


def format_eta(eta) -> str:
    return format(Decimal(repr(_positive_float(eta, "eta"))).normalize(), "f").replace(".", "p")


def _shard_text(shard: Shard) -> str:
    base_for(shard.base)
    if shard.kind == "general-text":
        if shard.world is not None or shard.k is not None or shard.eta is not None:
            raise ValueError("the general text shard has no world, k or eta")
        return f"spk1_{shard.base}_{_EMPTY}_general-text"
    world = parse_world_id(shard.world)
    if world.split not in ("main", "cal"):
        raise ValueError("a shard belongs to a main or a cal world")
    head = f"spk1_{shard.base}_{shard.world}"
    if shard.kind == "control":
        if shard.k is not None or shard.eta is not None:
            raise ValueError("a control shard has no k or eta")
        return f"{head}_control"
    if shard.kind != "write":
        raise ValueError(f"unknown shard kind: {shard.kind!r}")
    text = f"{head}_write_k{_integer(shard.k, 'k', 1)}"
    if world.split == "cal":
        if shard.eta is None:
            raise ValueError("a calibration write shard names its eta")
        return f"{text}_eta{format_eta(shard.eta)}"
    if shard.eta is not None:
        raise ValueError("a main world write shard does not name eta")
    return text


def shard_id(
    base: str,
    world: str | None = None,
    *,
    kind: str,
    k: int | None = None,
    eta: float | None = None,
) -> str:
    text = _shard_text(Shard(base=base, world=world, kind=kind, k=k, eta=eta))
    if len(text) > 128:
        raise ValueError("shard id is longer than a run id may be")
    return text


def parse_shard_id(text: str) -> Shard:
    found = _match(
        rf"spk1_({'|'.join(BASES)})_(?:({_EMPTY})_general-text|({_WORLD})_(?:control|"
        rf"write_k({_POSITIVE})(?:_eta([0-9]+(?:p[0-9]+)?))?))",
        text,
        "shard id",
    )
    base, empty, world, k, eta = found.groups()
    if empty:
        shard = Shard(base=base, world=None, kind="general-text")
    elif k is None:
        shard = Shard(base=base, world=world, kind="control")
    else:
        value = None if eta is None else float(eta.replace("p", "."))
        shard = Shard(base=base, world=world, kind="write", k=int(k), eta=value)
    # 같은 값의 다른 표기(`eta0p10`)는 shard id가 아니다.
    if _shard_text(shard) != text:
        raise ValueError(f"not a shard id: {text!r}")
    return shard

"""P1a의 arm과 hope-nosleep의 정의, 설정의 칸, 예산의 축(docs/21-p1-melete-mvp.md 3.2절, 4.6절, 6.4절,
8.3절).

- 정의(`DEFINITIONS`)는 그 arm에 어느 기제가 있는지다. hash(`DEFINITION_SHA256`)를 글자로 고정한다.
  `hope-nosleep`은 hope에서 Sleep을 뺀 것이다(같은 문서 6.4절).
- 설정은 정의가 정하지 않는 값(쓰기 step 수, 임계 같은 것)이다. 값은 실행의 설정이 준다. 문서에
  출발값이 있는 칸도 여기에 값을 적지 않는다. 빠른 가지는 학습된 checkpoint와 규칙 가운데 하나로
  시작한다. `check_manifest`는 이 시작에 쓰이지 않는 칸을 빼고 null인 설정의 이름을 돌려준다.
- `arm_manifest`는 군의 어댑터가 시험대에 낼 dict(`GroupAdapter.arm_manifest`)를 만든다. base와
  ctx-full의 설정은 시험대의 어댑터가 정하므로 여기서 만들지도 검사하지도 않는다.
- 검사하는 축의 견줌은 상태와 까닭을 낼 뿐이다. 까닭을 `scoring.RunState.invalid_reasons`에 넣으면
  시험대의 채점이 그 실행을 INVALID로 만든다.

    python -m fcl.model.contracts.arms

은 같은 자료를 평문으로 낸다. 문서에 없어 이 계약이 정한 것, 기댄 가정, 문서의 차이, 한계가 거기
있다(`_DECIDED`, `_ASSUMPTIONS`, `_DIFFERENCES`, `_LIMITS`).

가정: schema는 context별 low-rank 변화량이다(D-51의 추천안). 되묻고 나서 답이나 조각 몇 개가
모이면 새 schema를 만든다(D-57의 추천안 (a)). P1을 P1a와 P1b로 나눈다(D-77의 추천안 (c)).
hope는 논문의 재구성이고, 빠른 가지와 증류 Sleep만으로 된 기본 구성이다(D-85의 추천안 (a)).
"""

from __future__ import annotations

import dataclasses
import math
import re
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from fcl.contracts import ledger
from fcl.contracts.canon import json_bytes
from fcl.contracts.errors import ARM_NOT_AVAILABLE, ContractError, FormatError
from fcl.contracts.prompt import PROMPT_TEMPLATE_SHA256, RETRY_LIMIT
from fcl.contracts.vocab import SHA256_PATTERN
from fcl.model.contracts.ask_reply import REPLY_SHA256

_D21 = "docs/21-p1-melete-mvp.md"
_D22 = "docs/22-p0-p1-contract.md"


def _is_int(value: Any) -> bool:
    return type(value) is int  # bool은 int의 하위 class라 isinstance로는 갈리지 않는다


def _is_real(value: Any) -> bool:
    return _is_int(value) or (type(value) is float and math.isfinite(value))


def _check_json_number(where: str, value: Any) -> None:
    """정규 JSON에 쓸 수 있는 정수와 실수만 받는다."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise FormatError(f"{where} is not a finite number")
    try:
        json_bytes(value)
    except FormatError as error:
        raise FormatError(f"{where}: {error.message}") from None


# --- 설정의 칸 -----------------------------------------------------------------------

# 값의 종류 → (평문의 이름, 오류의 글, 검사)
_KINDS: Mapping[str, tuple[str, str, Callable[[Any], bool]]] = {
    "text": ("글", "a non-empty string", lambda v: isinstance(v, str) and v != ""),
    "string": ("빈 글도 되는 글", "a string", lambda v: isinstance(v, str)),
    "count": ("수", "an integer of at least 1", lambda v: _is_int(v) and v >= 1),
    "index": ("0부터의 정수", "an integer of at least 0", lambda v: _is_int(v) and v >= 0),
    "real": ("실수", "a finite number", _is_real),
    "flag": ("참거짓", "true or false", lambda v: isinstance(v, bool)),
    "sha256": (
        "sha256",
        "a sha256 in hex",
        lambda v: isinstance(v, str) and re.fullmatch(SHA256_PATTERN, v) is not None,
    ),
}


@dataclass(frozen=True)
class Setting:
    """설정의 칸 하나. `required`이면 null을 받지 않는다."""

    name: str
    kind: str  # `_KINDS`의 이름
    meaning: str
    source: str  # 저장소 기준 경로와 절
    required: bool = False


# 시험대의 Transformer arm과 이름이 같은 칸
_COMMON = (
    Setting("prompt_template_sha256", "sha256", "문답 틀의 hash. 시험대의 상수와 같아야 한다",
            f"{_D22} 3절 C5", True),
    Setting("chat_template_applied", "flag", "backend가 chat template을 적용하는가",
            f"{_D22} 3절 C5", True),
    Setting("max_new_tokens", "count", "최대 출력 token", f"{_D22} 3절 C5", True),
    Setting("stop_rule", "text", "backend의 멈춤 규칙의 이름", f"{_D22} 3절 C5", True),
    Setting("retry_limit", "count", "재질문 상한. 시험대의 상수와 같아야 한다",
            f"{_D22} 3절 C5", True),
    Setting("answer_reserve_tokens", "count",
            "답의 여유. 입력과의 합이 한도를 넘으면 부르지 않는다", f"{_D22} 3절 C5", True),
    Setting("pmi_prior_context", "text", "choice-pmi의 사전 문맥", f"{_D22} 3절 C5", True),
    Setting("pmi_option_prefix", "string", "choice-pmi의 후보 앞의 글", f"{_D22} 3절 C5", True),
)  # fmt: skip
# 빠른 가지에 쓰는 arm이 함께 갖는 칸
_WRITING = (
    Setting("ol1_checkpoint_id", "text", "바깥 loop가 배운 쓰는 법의 checkpoint",
            f"{_D21} 6.5절, 7.5절"),
    Setting("ol1_checkpoint_sha256", "sha256", "그 checkpoint의 hash", f"{_D21} 6.5절, 7.5절"),
    Setting("repro_tag", "text", "재현 수준 태그", f"{_D21} 6.5절, 7.5절"),
    Setting("a0_rule", "text", "checkpoint가 없을 때 A0를 뽑는 규칙", f"{_D21} 3.10절, 6.4절"),
    Setting("a0_seed", "index", "그 규칙의 seed", f"{_D21} 3.10절, 6.4절"),
    Setting("eta", "real", "checkpoint가 없을 때 모든 층에 같은 쓰기 step 크기", f"{_D21} 4.2절"),
    Setting("k_w", "count", "조각의 쓰기 step", f"{_D21} 4.2절, 6.5절"),
    Setting("write_clip", "real", "쓰기의 norm clip", f"{_D21} 4.2절, 6.5절"),
    Setting("augment_stage", "text", "쓰기 증강의 단계(D-83)", f"{_D21} 4.8절, 6.5절, 7.5절"),
)  # fmt: skip
# Sleep이 있는 arm이 더 갖는 칸
_SLEEPING = (
    Setting("sleep_ep", "real", "Sleep 예산. replay token에 대한 epoch 수",
            f"{_D21} 3.7절, 6.5절, 7.5절"),
    Setting("distill_ratio", "real", "증류 자료의 비율", f"{_D21} 3.7절, 6.5절, 7.5절"),
    Setting("r_s", "count", "Sleep이 더하는 expert의 rank", f"{_D21} 3.7절, 4.2절, 7.5절"),
    Setting("sleep_rule", "text", "증류의 lr, batch, step 수, alpha", f"{_D21} 4.2절, 4.4절"),
)  # fmt: skip
# hope와 mel-full이 함께 갖는 칸
_LEARNED = _WRITING + _SLEEPING
# mel-full만 더 갖는 칸
_MELETE = (
    Setting("n_f", "count", "형성의 쓰기 step", f"{_D21} 4.2절, 6.5절"),
    Setting("m", "count", "새 항목을 만드는 버퍼의 크기", f"{_D21} 3.5절, 4.2절, 6.5절"),
    Setting("write_scale", "text", "쓰기 배수 λ의 규칙", f"{_D21} 3.5절, 4.2절, 6.5절"),
    Setting("rollback_rule", "text", "쓴 뒤 검사의 probe 수와 길이, 되돌리는 기준",
            f"{_D21} 3.5절, 4.2절"),
    Setting("n_min", "count", "항목의 통계를 쓰기 시작하는 조각의 수", f"{_D21} 3.4절, 4.2절"),
    Setting("tau_f", "real", "조각의 판정 임계: 정합", f"{_D21} 3.5절, 6.5절"),
    Setting("tau_g", "real", "조각의 판정 임계: 설명 이득", f"{_D21} 3.5절, 6.5절"),
    Setting("tau_z", "real", "조각의 판정 임계: 잔여 놀람", f"{_D21} 3.5절, 6.5절"),
    Setting("tau_f_q", "real", "질문 경로의 임계: 질문 정합", f"{_D21} 3.5절, 6.5절"),
    Setting("tau_a", "real", "질문 경로의 임계: 답 신뢰", f"{_D21} 3.5절, 6.5절"),
    Setting("tau_cap", "real", "선택인 놀람 상한: 놀람", f"{_D21} 3.5절, 6.5절"),
    Setting("tau_f2", "real", "선택인 놀람 상한: 정합", f"{_D21} 3.5절"),
    Setting("thresholds_version", "text", "임계 버전", f"{_D21} 3.5절, 7.5절"),
    Setting("k_res", "count", "상주 용량", f"{_D21} 3.4절, 6.5절, 7.5절"),
    Setting("archive_rule", "text", "보관 이동 규칙", f"{_D21} 3.4절, 7.5절"),
    Setting("ask_reply_sha256", "sha256", "되묻기 틀의 hash. 지금의 틀의 것과 같아야 한다",
            f"{_D21} 3.5절"),
)  # fmt: skip
SETTINGS = _COMMON + _LEARNED + _MELETE
_SETTING_BY_NAME = {item.name: item for item in SETTINGS}

# 값이 있으면 이것과 같아야 하는 칸
_FIXED = {
    "prompt_template_sha256": PROMPT_TEMPLATE_SHA256,
    "retry_limit": RETRY_LIMIT,
    "ask_reply_sha256": REPLY_SHA256,
}
# 둘 다 null이면 「쓰지 않는다」는 뜻이다. 하나만 있을 수 없다.
_SURPRISE_CAP = ("tau_cap", "tau_f2")
# 빠른 가지의 두 시작: 학습된 checkpoint의 것과 규칙으로 뽑은 것. 함께 있을 수 없다.
# checkpoint에는 층별 step 크기가 들어 있어 eta는 규칙 쪽에만 있다.
_CHECKPOINT_START = ("ol1_checkpoint_id", "ol1_checkpoint_sha256")
_RULE_START = ("a0_rule", "a0_seed", "eta")


# --- 정의 ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ArmDefinition:
    """arm 하나의 정의. 칸의 뜻은 `_COLUMNS`에 있다."""

    name: str
    group: str
    fast_branch: bool
    fast_rank: int | None
    writes: str
    judge: bool
    rollback: bool
    verify_candidates: int | None
    store: bool
    sleep: str
    ask_back: bool
    steps: tuple[int, ...]
    settings: tuple[str, ...] | None

    def to_record(self) -> dict:
        """칸 13개의 JSON 값. 정의의 hash는 이것의 `canon.hash_obj`다."""
        return {
            name: list(value) if isinstance(value, tuple) else value
            for name, value in vars(self).items()
        }


_COLUMNS = {
    "name": "arm의 이름",
    "group": "군",
    "fast_branch": "빠른 가지(전 층의 FFN down-projection에 붙인 low-rank 변화량)가 있는가",
    "fast_rank": "빠른 가지의 rank",
    "writes": "쓰기. none은 없음, every-piece는 모든 조각, judged는 판정이 거른 조각만",
    "judge": "조각마다의 판정(동화, 조절, 형성)이 있는가",
    "rollback": "조절 뒤의 검사와 되돌림이 있는가",
    "verify_candidates": "손실로 검증하는 후보의 수의 상한",
    "store": "schema store가 있는가",
    "sleep": "Sleep. none은 없음, distill-and-empty는 증류하고 빠른 상태를 비운다, "
    "distill-and-keep은 항목마다 증류하고 항목을 남긴다",
    "ask_back": "되묻기가 있는가",
    "steps": f"도는 사용자 여정(UJ1)의 단계 번호. {_D21} 8.1절과 8.3절 표 (가)",
    "settings": "설정의 칸. null이면 시험대의 어댑터가 정한다",
}

_BASE = ArmDefinition(
    name="base",
    group="transformer",
    fast_branch=False,
    fast_rank=None,
    writes="none",
    judge=False,
    rollback=False,
    verify_candidates=None,
    store=False,
    sleep="none",
    ask_back=False,
    steps=(1, 2, 4, 6, 7, 11, 13),
    settings=None,
)
_HOPE = ArmDefinition(
    name="hope",
    group="hope",
    fast_branch=True,
    fast_rank=8,
    writes="every-piece",
    judge=False,
    rollback=False,
    verify_candidates=None,
    store=False,
    sleep="distill-and-empty",
    ask_back=False,
    steps=(1, 2, 3, 4, 5, 6, 7, 10, 11, 12, 13),
    settings=tuple(item.name for item in _COMMON + _LEARNED),
)
DEFINITIONS = (
    _BASE,
    dataclasses.replace(_BASE, name="ctx-full"),
    _HOPE,
    # hope에서 Sleep을 뺀 것(docs/21-p1-melete-mvp.md 6.4절). 단계 10이 Sleep이다.
    dataclasses.replace(
        _HOPE,
        name="hope-nosleep",
        sleep="none",
        steps=(1, 2, 3, 4, 5, 6, 7, 11, 12, 13),
        settings=tuple(item.name for item in _COMMON + _WRITING),
    ),
    ArmDefinition(
        name="mel-full",
        group="melete",
        fast_branch=True,
        fast_rank=8,
        writes="judged",
        judge=True,
        rollback=True,
        verify_candidates=3,
        store=True,
        sleep="distill-and-keep",
        ask_back=True,
        steps=tuple(range(1, 14)),
        settings=tuple(item.name for item in SETTINGS),
    ),
)
_BY_NAME = {arm.name: arm for arm in DEFINITIONS}

# `to_record()`의 `canon.hash_obj`. 정의를 바꾸면 시험이 실패한다.
DEFINITION_SHA256: Mapping[str, str] = {
    "base": "3b00940d14a964eb6c65d5a454d2ca925c20b2bc026fe6efcdd8fa3d4ed24b7b",
    "ctx-full": "2bbb207e2a26a7795fe503cb8b0ee1b34a5ad4dc5d6f2d0426d1a75b4a1146c5",
    "hope": "2a73ecdcd3d77d202993b3df23289ccd51a98035d8d2924f2402927c62708795",
    "hope-nosleep": "a6e8e677a9e8e006b8f690b6f966f637632833eefd9134a616118d03598b6c89",
    "mel-full": "60e3bbeac6827e973f2acd578a06e8eb3339a6a9b651ba7181f27298e0e00fd4",
}

# 이름만 있고 정의는 P1b에서 하는 arm
NOT_DEFINED = (
    "mel-nostore", "mel-nostore-cap", "mel-noswitch", "mel-alwayswrite",
    "mel-fixdepth", "mel-nosleep", "mel-untrained", "mel-noask", "mel-oracle", "mel-randjudge",
    "mel-randdelta", "mel-lexroute", "mel-revalloc", "mel-randalloc", "replay-only",
    "ctx-full-adapt", "rag-adapt", "ft-full", "ft-lora", "ft-replay", "ft-full-adapt",
    "ft-lora-adapt", "ft-replay-adapt",
)  # fmt: skip


def definition(name: str) -> ArmDefinition:
    """이름의 정의. 아직 정의하지 않은 arm은 ARM_NOT_AVAILABLE, 모르는 이름은 BAD_REQUEST."""
    if isinstance(name, str):
        if name in _BY_NAME:
            return _BY_NAME[name]
        if name in NOT_DEFINED:
            raise ContractError(ARM_NOT_AVAILABLE, f"arm '{name}' is not defined yet")
    raise FormatError("arm: name is not the name of an arm this contract knows")


# --- arm의 설정 ----------------------------------------------------------------------


def _with_settings(name: str) -> ArmDefinition:
    arm = definition(name)
    if arm.settings is None:
        raise FormatError(f"arm '{arm.name}': the bench's adapter decides its settings")
    return arm


def _check_keys(where: str, given: Collection, expected: Collection[str]) -> None:
    if absent := [name for name in expected if name not in given]:
        raise FormatError(f"{where}: missing {', '.join(absent)}")
    if unknown := [str(name) for name in given if name not in expected]:
        raise FormatError(f"{where}: unknown {', '.join(unknown)}")


def _same(given: Any, expected: Any) -> bool:
    """값과 타입이 같은가. `==`는 1과 True, 8과 8.0을 가르지 않고 hash는 8과 "8"을 가르지 않는다."""
    if type(given) is not type(expected):
        return False
    if isinstance(expected, list):
        return len(given) == len(expected) and all(map(_same, given, expected))
    return given == expected


def _fixed_part(arm: ArmDefinition) -> dict:
    """arm의 dict에서 설정이 아닌 부분: 정의의 칸 12개와 정의의 hash."""
    record = arm.to_record()
    del record["settings"]
    return record | {"definition_sha256": DEFINITION_SHA256[arm.name]}


def arm_manifest(name: str, settings: Mapping) -> dict:
    """정의와 설정을 한 층으로 합친 dict. 시험대의 `GroupAdapter.arm_manifest`가 줄 것이다.

    `settings`에는 그 arm의 설정 칸이 모두 있고 다른 칸은 없다. 정하지 않은 것은 None으로 적는다.
    """
    arm = _with_settings(name)
    where = f"settings of the arm '{arm.name}'"
    if not isinstance(settings, Mapping):
        raise FormatError(f"{where}: a mapping, not {type(settings).__name__}")
    _check_keys(where, settings, arm.settings)
    manifest = _fixed_part(arm) | {key: settings[key] for key in arm.settings}
    check_manifest(manifest)
    return manifest


def check_manifest(manifest: Mapping) -> tuple[str, ...]:
    """정의와 같고 설정의 꼴이 맞는지 본다. 돌려주는 것은 정하지 않은 설정의 이름이다."""
    if not isinstance(manifest, Mapping):
        raise FormatError(f"arm manifest: a mapping, not {type(manifest).__name__}")
    arm = _with_settings(manifest.get("name"))
    where = f"manifest of the arm '{arm.name}'"
    fixed = _fixed_part(arm)
    _check_keys(where, manifest, (*fixed, *arm.settings))
    for name, expected in fixed.items():
        if not _same(manifest[name], expected):
            raise FormatError(f"{where}: {name} is not {expected!r} of the definition")
    unset = []
    for name in arm.settings:
        value, setting = manifest[name], _SETTING_BY_NAME[name]
        if value is None and not setting.required:
            unset.append(name)
            continue
        _, words, is_right = _KINDS[setting.kind]
        if not is_right(value):
            raise FormatError(f"{where}: {name} is not {words}")
        if setting.kind == "real":
            _check_json_number(f"{where}: {name}", value)
        if name in _FIXED and value != _FIXED[name]:
            raise FormatError(f"{where}: {name} is not the value the contract fixes")
    without_cap = [name for name in _SURPRISE_CAP if name in unset]
    if len(without_cap) == 1:
        raise FormatError(f"{where}: {' and '.join(_SURPRISE_CAP)} come together or not at all")
    checkpoint = [name for name in _CHECKPOINT_START if manifest.get(name) is not None]
    rule = [name for name in _RULE_START if manifest.get(name) is not None]
    if checkpoint and rule:
        raise FormatError(
            f"{where}: {', '.join(checkpoint)} and {', '.join(rule)} cannot be set together"
        )
    # 한쪽의 값이 있으면 다른 시작의 칸은 세지 않는다. 양쪽이 비면 다섯을 센다.
    unused: tuple[str, ...] = ()
    if checkpoint:
        unused = _RULE_START
    elif rule:
        unused = _CHECKPOINT_START
    return tuple(name for name in unset if name not in without_cap and name not in unused)


# --- 예산의 축 -----------------------------------------------------------------------


@dataclass(frozen=True)
class Axis:
    """예산의 축 하나.

    `role`이 matched면 실행 앞에 설정을 고를 때 맞추고 값은 보고만 한다. checked면 실행 뒤에
    견주고 벗어난 실행은 INVALID다.
    """

    name: str
    role: str
    label: str
    unit: str
    source: str


AXES = (
    Axis("accept_tflop", "matched", "전방 등가 FLOPs", "TFLOP", f"{_D21} 4.6절"),
    Axis("trained_parameters", "matched", "학습되는 파라미터 수", "개", f"{_D21} 4.6절"),
    Axis("write_steps", "checked", "쓰기 수(허용오차 [τ_B])", "step", f"{_D21} 4.6절"),
    Axis("compute_tflop", "checked", "계산량(FLOPs, 허용오차 [τ_C])", "TFLOP", f"{_D21} 4.6절"),
)
_CHECKED = tuple(axis.name for axis in AXES if axis.role == "checked")


def write_steps(rows: Iterable[Mapping], *, complete: bool = True) -> int:
    """write_steps 축의 값: 투입과 Sleep 구간의 쓰기 step의 합. `rows`는 metrics.jsonl의 행이다."""
    return ledger.write_and_store_totals(rows, complete=complete)["feed"]["write_steps"]


def compute_tflop(rows: Iterable[Mapping], *, complete: bool = True) -> float | None:
    """compute_tflop 축의 값: 투입과 Sleep 구간의 모델 연산의 어림의 합. 모르는 것이 있으면 None."""
    amounts = [
        row["tflop_est"]
        for row in ledger.check_metrics(rows, complete=complete)
        if row["row_type"] == "call"
        and row["segment"] in ledger.REPORT_SEGMENTS["feed"]
        and row["call_kind"] in ledger.MODEL_OP_KINDS
    ]
    return None if None in amounts else math.fsum(amounts)


@dataclass(frozen=True)
class AxisCheck:
    """축 하나의 견줌. `status`는 `scoring.RESULT_STATUSES`의 이름이고 `reason`은 FAIL에만 있다."""

    axis: str
    status: str
    reason: str | None


def check_axis(
    name: str,
    value: int | float | None,
    reference: int | float | None,
    tolerance: int | float | None,
) -> AxisCheck:
    """|값 − 기준| ≤ 허용오차 × 기준이면 PASS, 아니면 FAIL, 셋의 하나라도 없으면 NOT RUN.

    `reference`는 같은 세계와 seed의 mel-full의 값이다. 허용오차의 값은 여기서 정하지 않는다.
    """
    if name not in _CHECKED:
        raise FormatError(f"axis: only {' and '.join(_CHECKED)} are checked after a run")
    numbers = {"value": value, "reference": reference, "tolerance": tolerance}
    for what, number in numbers.items():
        if number is not None and not (_is_real(number) and number >= 0):
            raise FormatError(f"axis {name}: {what} is not a finite number of at least 0")
    if None in numbers.values():
        return AxisCheck(name, "NOT RUN", None)
    # 실수로 곱하면 경계가 어긋난다: 0.29 * 100은 28.999999999999996이다.
    exact = {what: ledger.exact(number) for what, number in numbers.items()}
    if abs(exact["value"] - exact["reference"]) <= exact["tolerance"] * exact["reference"]:
        return AxisCheck(name, "PASS", None)
    shown = ", ".join(f"{what} {number!r}" for what, number in numbers.items())
    return AxisCheck(name, "FAIL", f"{name} is out of the relative tolerance: {shown}")


# --- 평문 ---------------------------------------------------------------------------

_ASSUMPTIONS = (
    "schema는 context별 low-rank 변화량이다(D-51의 추천안). mel-full의 store와 Sleep이 여기에 기댄다.",
    "찾지 못했을 때 되묻고, 사용자의 답이나 조각 몇 개가 모이면 새 schema를 만든다(D-57의 추천안 "
    "(a)). mel-full의 ask_back과 설정 m이 여기에 기댄다.",
    "P1을 MVP 구간 P1a와 증명 구간 P1b로 나눈다(D-77의 추천안 (c)). 여기서 정의하는 다섯 arm은 문서 "
    "8.3절의 P1a arm에 hope-nosleep을 더한 것이다.",
    "hope는 논문의 재구성이고 기본 구성이다: 빠른 가지 하나와 증류 Sleep이고 신경 기억 모듈과 중간 수준 "
    "가지가 없다(D-85의 추천안 (a)). hope-nosleep은 같은 구성에서 Sleep만 뺀 것이다. 재현 수준은 설정 "
    "repro_tag가 밝힌다.",
)
_DECIDED = (
    "정의의 칸 13개와 그 값의 이름, 정의의 hash를 내는 법",
    "설정의 칸의 이름과 값의 종류. 수는 정규 JSON에 쓸 수 있어야 한다",
    "정의의 칸은 값과 타입이 모두 같아야 한다(8과 8.0을 가른다)",
    "공통 칸 여덟은 null을 받지 않는다. 시험대가 base의 설정 기록에 적는 칸에서 arm과 context를 "
    "뺀 것과 이름과 차례가 같다. 나머지는 null이면 아직 정하지 않은 것이다",
    "새 칸 여섯: 시험대가 base에 적는 답을 바꾸는 값 셋(answer_reserve_tokens, pmi_prior_context, "
    "pmi_option_prefix)과 학습하지 않은 시작의 셋(a0_rule, a0_seed, eta). 칸이 없으면 다른 값으로 돈 "
    "두 run의 설정 기록이 같아진다",
    "빠른 가지의 두 시작: 학습된 checkpoint의 것(ol1_checkpoint_id, ol1_checkpoint_sha256)과 규칙으로 "
    "뽑은 것(a0_rule, a0_seed, eta). 두 쪽에 함께 값이 있으면 거부한다. 한쪽에 값이 하나라도 있으면 다른 "
    "쪽의 null은 정하지 않은 칸으로 세지 않고 그쪽에서 빠진 null은 센다. 양쪽이 다 null이면 다섯 모두 "
    "정하지 않은 칸이다. 학습된 checkpoint에는 층별 step 크기가 들어 있어 eta가 없다. seed 0도 값이다",
    "빠른 가지에 쓰는 arm의 칸과 Sleep의 칸(sleep_ep, distill_ratio, r_s, sleep_rule)을 가른다. Sleep이 없는 "
    "arm은 Sleep의 칸을 갖지 않는다",
    f"hope-nosleep의 정의는 hope의 정의에서 name, sleep(none), steps(Sleep의 단계 10을 뺀다), settings만 "
    f"다르다. {_D21} 6.4절의 「hope에서 Sleep을 뺀다」에서 왔다",
    "tau_cap과 tau_f2는 둘 다 있거나 둘 다 null이다. 둘 다 null이면 쓰지 않는다는 뜻이고 정하지 "
    "않은 칸으로 세지 않는다",
    "base와 ctx-full의 설정은 시험대의 어댑터가 정하고 여기서 검사하지 않는다",
    "compute_tflop의 값은 투입과 Sleep 구간의 모델 연산의 tflop_est의 합이다. 하나라도 null이면 null, "
    "연산이 없으면 0이다",
    "검사하는 축의 식: 값과 기준의 차의 크기가 허용오차 × 기준보다 크지 않으면 PASS, 크면 FAIL이다. "
    "경계는 PASS이고, 셋을 십진 값의 분수로 바꿔 견준다",
    "값, 기준, 허용오차의 하나라도 없으면 NOT RUN이다. PASS로 세지 않는다",
)
_DIFFERENCES = (
    f"[τ_B]가 두 가지로 쓰인다. {_D21} 4.6절의 「같은 쓰기 예산의 절제」에서는 쓰기 수의 허용오차이고, "
    "같은 절의 「같은 노출」에서는 학습 파라미터 수의 차이를 견주는 허용오차다. 여기서는 쓰기 수의 "
    "것으로만 쓴다.",
    f"{_D21} 8.3절은 P1a의 arm을 넷으로 적고 그 표 (가)에 hope-nosleep의 행이 없다. 같은 문서 9.1절의 작업 "
    "표는 P1a의 작업 P1-T08이 hope-nosleep도 함께 만든다고 적는다. 여기서는 hope-nosleep도 정의했다. steps는 "
    "표 (가)의 hope의 행에서 Sleep의 단계 10을 뺀 것이다.",
)
_LIMITS = (
    "정의의 hash는 붙이는 자리를 덮지 않는다. 빠른 가지의 자리는 전 층의 FFN down-projection이다.",
    "허용오차와 임계의 값은 문서에 아직 없다. 여기에도 없다.",
    "여기서 정의한 arm에는 축의 검사의 대상이 없다. 대상인 절제 arm은 P1b에 있고, hope와 hope-nosleep은 "
    "정의대로 모든 조각에 써서 쓰기 수가 다르다.",
    "맞추는 축 둘은 이름과 단위만 있다. 값을 내는 함수가 없다.",
    "P1b의 절제 arm을 정의할 때 칸이 더 필요하면(예: 단계식 멈춤이 없는 arm) 칸을 더하고 hash를 다시 "
    "낸다. 봉인 앞이라 할 수 있다.",
    "정의와 검사만 있다. 어댑터와 실행기는 아직 이것을 쓰지 않는다. hope, hope-nosleep, mel-full은 시험대의 "
    "등록표에서 아직 닫혀 있다.",
    "멈춤 규칙의 이름이 backend가 아는 것인지는 보지 않는다.",
    "시작의 규칙 이름(a0_rule)이 어댑터가 아는 것인지와 eta의 범위는 보지 않는다. 여기서는 꼴만 본다.",
)


def _shown(value: Any) -> str:
    """정의의 칸의 값. 글은 따옴표 없이, 목록은 쉼표로 잇는다."""
    if isinstance(value, list):
        return ", ".join(map(_shown, value))
    return value if isinstance(value, str) else json_bytes(value).decode("utf-8")


def render() -> str:
    """arm의 정의, 설정의 칸, 정의하지 않은 arm, 축의 평문. 같은 자료면 늘 같은 글이다."""
    lines = [
        "P1a의 arm과 hope-nosleep의 정의, 설정의 칸, 예산의 축",
        "",
        "사용자의 확정 전인 가정에 기댄다.",
        *(f"- {item}" for item in _ASSUMPTIONS),
        "",
        "이 계약이 정한 것(문서에 없다).",
        *(f"- {item}" for item in _DECIDED),
        "",
        "문서의 차이",
        *(f"- {item}" for item in _DIFFERENCES),
        "",
        "한계",
        *(f"- {item}" for item in _LIMITS),
        "",
        f"정의의 칸 {len(_COLUMNS)}개",
        *(f"- {name}: {meaning}" for name, meaning in _COLUMNS.items()),
        "",
        f"arm {len(DEFINITIONS)}개(근거: {_D21} 3.2절, 6.4절, 8.3절; docs/09-roadmap.md 5절 P1의 정의표)",
    ]
    for number, arm in enumerate(DEFINITIONS, 1):
        record = arm.to_record()
        names = record.pop("settings")
        lines += [
            "",
            f"{number}. {record.pop('name')}",
            *(f"   {column}: {_shown(value)}" for column, value in record.items()),
            f"   settings: {'null' if names is None else f'{len(names)}개. {_shown(names)}'}",
            f"   정의의 hash: {DEFINITION_SHA256[arm.name]}",
        ]
    lines += ["", f"설정의 칸 {len(SETTINGS)}개. 값은 정하지 않았다."]
    for item in SETTINGS:
        users = [arm.name for arm in DEFINITIONS if item.name in (arm.settings or ())]
        facts = [_KINDS[item.kind][0], *users, *(["null을 받지 않는다"] if item.required else [])]
        lines.append(f"- {item.name} ({'; '.join(facts)}): {item.meaning}. 근거: {item.source}")
    lines += [
        "",
        f"아직 정의하지 않은 arm {len(NOT_DEFINED)}개. 이름만 있고 정의는 P1b에서 한다.",
        ", ".join(NOT_DEFINED),
        "",
        f"예산의 축 {len(AXES)}개. matched는 실행 앞에 맞추고 보고만 한다. checked는 실행 뒤에 견준다.",
    ]
    lines += [
        f"- {axis.name} ({axis.role}; 단위 {axis.unit}): {axis.label}. 근거: {axis.source}"
        for axis in AXES
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    print(render(), end="")

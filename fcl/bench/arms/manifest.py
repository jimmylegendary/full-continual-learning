"""transformer 군의 arm 설정(docs/22 C5). torch를 올리지 않는다.

어댑터의 `arm_manifest()`는 `arm_settings`의 값을 그대로 돌려주고, 채점기도 arm 이름과 chat template을
썼는지(run manifest의 `model.chat_template_sha256`이 null이 아닌가)만으로 같은 설정을 만든다. hash는
계약의 `arm_manifest_sha256`으로만 낸다.

`base`와 `ctx-full`의 설정은 `arm`과 `context` 말고 모두 같다. 다른 arm은 검색,
요약 또는 진단 선택에 필요한 고정 설정을 arm manifest에 더한다.

최대 출력 40 token, 멈춤 규칙, 재질문 1회, choice-pmi의 사전 문맥과 후보 앞의 구분 글자는 정해 둔
기본값이고 기반 선택 실험 뒤에 확정한다.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import ModuleType

from fcl.bench.arms import base, ctx_compact, ctx_full, np0, oracle_ctx, rag
from fcl.contracts import registry
from fcl.contracts.diagnostic import DIAGNOSTIC_ARMS, SELECTOR_VERSION, check_selection
from fcl.contracts.errors import FormatError
from fcl.contracts.prompt import ANSWER_CUE, PROMPT_TEMPLATE_SHA256, RETRY_LIMIT
from fcl.runtime.manifest import STOP_RULES

ARM_MODULES = {base.NAME: base, ctx_full.NAME: ctx_full}
ARM_MODULES.update(dict.fromkeys(DIAGNOSTIC_ARMS, oracle_ctx))
ARM_MODULES[rag.NAME] = rag
ARM_MODULES[ctx_compact.NAME] = ctx_compact
ARM_MODULES[np0.NAME] = np0
MAX_NEW_TOKENS = 40


def arm_module(arm: str) -> ModuleType:
    """arm의 context를 만드는 모듈. 등록표에 없는 이름은 BAD_REQUEST, 뒤 phase의 것은
    ARM_NOT_AVAILABLE이다.

    `CONTEXT_FROM_RECORDS = True`인 모듈은 질문에 기록한 parts를 `build_context`에 받는다.
    나머지 모듈은 칸까지의 조각 전부를 받는다.
    """
    registry.check_arm("transformer", arm)
    module = ARM_MODULES.get(arm)
    if module is None:
        raise FormatError(f"arm '{arm}': no implementation")
    return module


def arm_settings(
    arm: str, chat_template: bool, *,
    diagnostic: Mapping | None = None, tokenizer_sha256: str | None = None,
) -> dict:
    """답에 영향을 주는 설정 전부. `chat_template`은 backend가 chat template을 적용하는가다."""
    if type(chat_template) is not bool:
        raise FormatError("arm settings: chat_template is a boolean")
    module = arm_module(arm)
    settings = {
        "arm": arm,
        "context": module.CONTEXT_SCHEME,
        "prompt_template_sha256": PROMPT_TEMPLATE_SHA256,
        "chat_template_applied": chat_template,
        "max_new_tokens": MAX_NEW_TOKENS,
        # backend의 `generate`는 멈춤 규칙을 받지 않아 그 기본값이 곧 이것이다
        "stop_rule": STOP_RULES[0],
        "retry_limit": RETRY_LIMIT,
        # 읽기 방식 셋이 같은 답의 여유. 입력과 이것의 합이 served W를 넘으면 부르지 않는다
        "answer_reserve_tokens": MAX_NEW_TOKENS,
        "pmi_prior_context": ANSWER_CUE,
        "pmi_option_prefix": "" if chat_template else " ",
    }
    if module is rag:
        settings.update(rag.ARM_SETTINGS)
    if module is ctx_compact:
        settings.update(ctx_compact.ARM_SETTINGS)
    if module is np0:
        settings.update(np0.ARM_SETTINGS)
    if diagnostic is not None:
        check_selection(arm, diagnostic["k"], diagnostic["fill_tokens"])
        if tokenizer_sha256 is None:
            raise FormatError("arm settings: a diagnostic tokenizer hash is required")
        settings.update(
            selector_version=SELECTOR_VERSION,
            seed_policy="world-harness-item-root",
            token_unit="context-without-special-tokens",
            diagnostic=dict(diagnostic),
            tokenizer_sha256=tokenizer_sha256,
        )
    return settings

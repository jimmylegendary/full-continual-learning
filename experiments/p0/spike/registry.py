"""재는 항목의 등록표. 적힌 차례가 도는 차례다.

항목을 더하려면 `ITEMS`에 한 줄을 넣는다. 계획, 자식, 합치기, 표, `--only`가 모두 이 표만 본다.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from experiments.p0.spike import formats, passkey, reading, tools, training

STAGES = ("quick", "long")


@dataclass(frozen=True)
class Item:
    """항목 하나.

    - `title`: 표의 제목
    - `configs(단계, small)`: 자식마다의 설정 이름. 그 단계에 할 것이 없으면 비어 있다
    - `counts(단계, 설정, small)`: 그 자식이 재는 건수(`run --plan`)
    - `measure(context)`: 자식 안에서 재고 값(JSON)을 돌려준다. `context`는 `child.Context`다
    - `summarize(results, 단계)`: part들에서 결과 파일의 몸을 만든다. `results`는 `report.Results`다
    - `render(몸)`: 몸을 표의 줄로 바꾼다
    """

    title: str
    configs: Callable[[str, bool], tuple[str, ...]]
    counts: Callable[[str, str, bool], dict]
    measure: Callable[..., dict]
    summarize: Callable[..., dict]
    render: Callable[[Mapping], list[str]]


ITEMS: dict[str, Item] = {
    "BS-1": Item(
        "천장: 근거 조각을 주면 푸는가", reading.bs1_configs, reading.bs1_counts,
        reading.measure_evidence, reading.summarize_bs1, reading.render_bs1,
    ),
    "BS-2": Item(
        "바닥: 정보 없이 못 푸는가", reading.bs2_configs, reading.bs2_counts,
        reading.measure_floor, reading.summarize_bs2, reading.render_bs2,
    ),
    "BS-5": Item(
        "형식 준수: 지시한 형식을 지키는가", formats.configs, formats.counts,
        formats.measure, formats.summarize, formats.render,
    ),
    "BS-6": Item(
        "도구 loop: 짧은 과제를 생성 6번 안에 끝내는가", tools.configs, tools.counts,
        tools.measure, tools.summarize, tools.render,
    ),
    "BS-7": Item(
        "읽기 한계: 긴 글에 넣은 열쇠를 읽는가", passkey.configs, passkey.counts,
        passkey.measure, passkey.summarize, passkey.render,
    ),
    "BS-3": Item(
        "학습 메모리: 학습 step 하나에 얼마가 드는가", training.configs, training.counts,
        training.measure, training.summarize, training.render,
    ),
}  # fmt: skip

# 결과를 정하는 고정 상수. run.json에 그대로 적는다. 항목을 더하는 쪽은 자기 seed를 여기에 넣는다.
FIXED: dict[str, object] = {
    "BS-2 unrelated order": "sha256(item id, newline, piece id), ascending",
    "BS-3 input seed": training.INPUT_SEED,
    "BS-3 trained values seed": training.VALUE_SEED,
    "BS-5 frames sha256": formats.FRAMES_SHA256,
    "BS-6 seed": tools.SEED,
    "BS-6 tools sha256": tools.TOOLS_SHA256,
    "BS-7 seed": passkey.SEED,
}

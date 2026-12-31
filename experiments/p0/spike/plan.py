"""띄울 자식의 목록. 모델도 세계도 읽지 않는다."""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass

from experiments.p0.spike.records import split_name
from experiments.p0.spike.registry import ITEMS, STAGES

QUICK = "quick"
PLAN_SCHEMA = "fcl.spike-plan/v0"
_NAME = re.compile(r"[A-Za-z0-9.-]+")


@dataclass(frozen=True)
class Child:
    model: str  # 모델 표지
    stage: str
    item: str
    config: str

    @property
    def name(self) -> str:
        return f"{self.stage}.{self.item}.{self.config}"

    @classmethod
    def from_name(cls, model: str, name: str) -> Child:
        return cls(model, *split_name(name))


def selectable() -> tuple[str, ...]:
    """`--only`가 받는 이름."""
    return (QUICK, *ITEMS)


def plan_children(labels: Sequence[str], small: bool, only: Collection[str] | None) -> list[Child]:
    """도는 차례의 자식 전부: 빠른 단계, 긴 단계. 단계 안에서는 항목이 바깥이고 모델이 안이다.

    `only`의 `quick`은 빠른 단계 전부를, 항목 이름은 그 항목의 긴 단계를 고른다. None이면 전부다.
    """
    children = [
        Child(label, stage, item, config)
        for stage in STAGES
        for item in ITEMS
        if only is None or (QUICK if stage == "quick" else item) in only
        for label in labels
        for config in ITEMS[item].configs(stage, small)
    ]
    if wrong := [child.name for child in children if not _NAME.fullmatch(child.name)]:
        raise ValueError(f"these names cannot be file names: {wrong}")
    return children


def plan_record(
    models: Sequence[dict], small: bool, only: Collection[str] | None, rehearsal: bool, device: str
) -> dict:
    """`run --plan`이 내는 JSON."""
    children = plan_children([model["label"] for model in models], small, only)
    return {
        "schema_version": PLAN_SCHEMA,
        "device": device,
        "rehearsal": rehearsal,
        "small": small,
        "models": [dict(model) for model in models],
        "n_children": len(children),
        "children": [
            {
                "model": child.model, "name": child.name, "stage": child.stage,
                "item": child.item, "config": child.config,
                "counts": ITEMS[child.item].counts(child.stage, child.config, small),
            }
            for child in children
        ],
    }  # fmt: skip

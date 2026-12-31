"""P1의 분할 셋(train, dev-A, dev-B)의 seed와 쓰임(docs/21-p1-melete-mvp.md 5.2절과 5.9절).

시험대의 생성기는 seed의 대역만 안다(`fcl.bench.data.splits.SEED_RANGES`). 그 가운데 P1이 어느
seed를 어디에 쓰는지는 이 모듈의 자료 한 곳에 있다. 세계도 파일도 만들지 않는다.

    python -m fcl.model.data_ext.partitions

은 같은 자료를 평문으로 낸다. 문서에 없어 이 코드가 정한 것은 `_DECIDED`에 있다.

가정: 정보 D는 같은 생성기의 합성 세계와 지어낸 세계 문서다(D-56의 추천안). 그래서 학습의 재료와
시험의 재료를 seed로 가른다.

한계: 여기서 보는 겹침은 seed뿐이다. 이름 어휘, 문장 틀, 구조(규칙표와 그래프의 모양)의 겹침은
세계를 만들어야 알 수 있어 여기서 보지 않는다.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from fcl.bench.data import splits
from fcl.bench.data.splits import SEED_RANGES, SeedRange
from fcl.contracts.errors import LEDGER_MISMATCH, ContractError, FormatError, SealError


@dataclass(frozen=True)
class Partition:
    """P1의 분할 하나. seed는 `first`부터 차례로 `count`개다.

    `count`가 None이면 몇 개를 쓸지 부르는 쪽이 적는다는 뜻이고, 그 분할의 구간은 대역 전체다.
    """

    name: str
    split: str  # 시험대의 분할
    band: str  # 그 분할의 대역
    first: int
    count: int | None
    uses: str


PARTITIONS: Mapping[str, Partition] = MappingProxyType(
    {
        part.name: part
        for part in (
            Partition(
                "train", "train", "train", 0, None,
                "OL-1과 적응 arm의 에피소드, 일반 증강의 학습",
            ),
            Partition(
                "dev-A", "dev", "dev-A", 1_000_000, 10,
                "임계 보정, lr·checkpoint 선택, 천장 gate, 바닥 점검",
            ),
            Partition(
                "dev-B", "dev", "dev-B", 2_000_000, 10,
                "최종 후보 비교, 세계 수와 seed 수를 정하는 분산, "
                "「같은 노출을 받은 가장 강한 Transformer arm」의 고정",
            ),
        )
    }
)  # fmt: skip

# 시험대가 이미 쓰는 dev seed: (무엇, 첫 seed, 끝 seed). 그 코드에서 손으로 옮겼다.
_ALREADY_USED = (
    ("사전 점검 experiments/p0/preflight(기본값인 다섯 세계)", 1_000_000, 1_000_004),
    ("종료 gate experiments/p0/gate", 1_000_000, 1_000_000),
    ("기반 모델을 고르는 실측 experiments/p0/spike", 1_000_000, 1_000_009),
)

_DECIDED = (
    "dev-A와 dev-B는 저마다 자기 대역의 앞 열 seed다. 문서는 대역마다 열이라는 수만 적는다.",
    "대역 안이라도 그 열 밖의 dev seed는 거부한다. 쓴 세계가 몰래 늘면 문서의 세계 수와 어긋난다.",
    "train은 대역의 처음부터 차례로 쓰고, 몇 개를 쓰는지는 부르는 쪽이 적는다.",
)


def _is_int(value: Any) -> bool:
    return type(value) is int  # bool은 int의 하위 class라 isinstance로는 갈리지 않는다


def _shown(value: Any) -> str:
    """오류 문구에 넣을 값. 아주 큰 정수도 예외를 내지 않게 줄인다."""
    if type(value) is int and value.bit_length() > 128:
        sign = "negative" if value < 0 else "positive"
        return f"<{sign} integer, {value.bit_length()} bits>"
    try:
        return repr(value)
    except Exception:
        return f"<{type(value).__name__}>"


def _band(part: Partition, ranges: Mapping[str, Iterable[SeedRange]]) -> SeedRange | None:
    return next((span for span in ranges.get(part.split, ()) if span.name == part.band), None)


def _last(part: Partition, ranges: Mapping[str, Iterable[SeedRange]] = SEED_RANGES) -> int:
    """그 분할의 끝 seed. 수를 정하지 않은 분할은 시험대의 대역의 끝이다."""
    if part.count is None:
        return _band(part, ranges).last
    return part.first + part.count - 1


def partition(name: str) -> Partition:
    """이름의 분할. sealed는 SEAL_INVALID, 모르는 이름은 BAD_REQUEST."""
    if name == "sealed":
        raise SealError("sealed is not a P1 partition: it has no seeds here")
    if not isinstance(name, str) or name not in PARTITIONS:
        raise FormatError(f"unknown partition {_shown(name)}; P1 has {list(PARTITIONS)}")
    return PARTITIONS[name]


def seeds(name: str, count: int | None = None) -> tuple[int, ...]:
    """분할의 앞에서부터 seed `count`개. dev는 주지 않으면 열이고, train은 꼭 적어야 한다."""
    part = partition(name)
    size = _last(part) - part.first + 1
    if count is None:
        if part.count is None:
            raise FormatError(f"{name}: count is missing; the caller says how many seeds it uses")
        count = part.count
    elif not _is_int(count) or not 1 <= count <= size:
        raise FormatError(f"{name}: count must be an integer from 1 to {size}, not {_shown(count)}")
    return tuple(range(part.first, part.first + count))


def partition_of(seed: int) -> str:
    """seed가 드는 분할의 이름. dev 대역이라도 P1의 열 밖이면 BAD_REQUEST."""
    if not _is_int(seed):
        raise FormatError(f"a seed is an integer, not {_shown(seed)}")
    for part in PARTITIONS.values():
        if part.first <= seed <= _last(part):
            return part.name
    for spans in SEED_RANGES.values():
        for span in spans:
            if span.first <= seed <= span.last:
                raise FormatError(
                    f"seed {_shown(seed)} is in the {span.name} band of the test bed "
                    "but not in a P1 partition"
                )
    raise FormatError(f"seed {_shown(seed)} is in no band of the test bed")


def check_disjoint(
    partitions: Mapping[str, Partition] = PARTITIONS,
    ranges: Mapping[str, Iterable[SeedRange]] = SEED_RANGES,
) -> None:
    """분할의 표가 시험대의 대역과 맞고 서로 겹치지 않는지 본다. 아니면 LEDGER_MISMATCH.

    세계를 만들지 않으므로 이름, 문장 틀, 구조의 겹침은 보지 않는다.
    """
    if not isinstance(partitions, Mapping):
        raise FormatError("partitions must be a mapping")
    if not isinstance(ranges, Mapping):
        raise FormatError("ranges must be a mapping")
    try:
        normalized_ranges = {split: tuple(spans) for split, spans in ranges.items()}
    except (TypeError, ValueError) as error:
        raise FormatError("ranges must map split names to seed ranges") from error
    for split, spans in normalized_ranges.items():
        if type(split) is not str:
            raise FormatError("range split names must be strings")
        for span in spans:
            if not isinstance(span, SeedRange):
                raise FormatError(f"{split}: each range must be a SeedRange")
            if (
                type(span.name) is not str or not span.name or not _is_int(span.first) or not _is_int(span.last)
                or span.first > span.last
            ):
                raise FormatError(f"{split}: each SeedRange needs a name and exact integer endpoints")
    ranges = normalized_ranges
    taken = []
    for name, part in partitions.items():
        if type(name) is not str or not name:
            raise FormatError(f"partition key {_shown(name)} must be a non-empty string")
        if not isinstance(part, Partition):
            raise FormatError(f"{name}: value is not a valid partition record")
        if type(part.name) is not str or part.name != name:
            raise FormatError(f"{name}: partition name must match its mapping key")
        if type(part.split) is not str or type(part.band) is not str:
            raise FormatError(f"{name}: split and band must be strings")
        if not _is_int(part.first):
            raise FormatError(f"{name}: first must be an exact integer")
        if part.count is not None and not _is_int(part.count):
            raise FormatError(f"{name}: count must be an exact integer or None")
        if part.count is None and name != "train":
            raise FormatError(f"{name}: count may be None only for train")
        span = _band(part, ranges)
        if span is None:
            raise ContractError(
                LEDGER_MISMATCH,
                f"{name}: the test bed has no band {part.band!r} in split {part.split!r}",
            )
        if part.first != span.first:
            raise ContractError(
                LEDGER_MISMATCH,
                f"{name}: first is {_shown(part.first)} but the band {span.name} starts at {_shown(span.first)}",
            )
        last = _last(part, ranges)
        if not span.first <= last <= span.last:
            raise ContractError(
                LEDGER_MISMATCH,
                f"{name}: the last seed {_shown(last)} is outside the band {span.name} "
                f"({_shown(span.first)} to {_shown(span.last)})",
            )
        taken.append((name, part.first, last))
    sealed = [(f"the sealed band {s.name}", s.first, s.last) for s in ranges.get("sealed", ())]
    for place, (name, first, last) in enumerate(taken):
        for other, other_first, other_last in taken[place + 1 :] + sealed:
            if first <= other_last and other_first <= last:
                raise ContractError(LEDGER_MISMATCH, f"{name} and {other} overlap in seeds")
    for name, first, last in taken:
        part = partitions[name]
        # 시험대는 순서대로 보아 seed가 처음 들어맞는 대역을 쓴다.
        for span in ranges[part.split]:
            if span.name == part.band:
                break
            if first <= span.last and span.first <= last:
                seed = max(first, span.first)
                raise ContractError(
                    LEDGER_MISMATCH, f"{name}: seed {_shown(seed)} is shadowed by the {span.name} band",
                )
        for seed in range(first, last + 1):
            try:
                band = splits.check_seed(part.split, seed)
            except (KeyError, ValueError) as error:
                raise ContractError(
                    LEDGER_MISMATCH,
                    f"{name}: seed {_shown(seed)} is outside the test bed's {part.split} split",
                ) from error
            if band != part.band:
                raise ContractError(
                    LEDGER_MISMATCH,
                    f"{name}: the test bed puts seed {_shown(seed)} in the {band} band",
                )


def render() -> str:
    """분할 셋의 값과 쓰임의 평문. 같은 자료면 늘 같은 글이다."""
    lines = [
        "P1의 분할과 seed(docs/21-p1-melete-mvp.md 5.2절과 5.9절)",
        "",
        "기댄 가정: 정보 D는 같은 생성기의 합성 세계와 지어낸 세계 문서다(D-56의 추천안).",
        "",
        "문서에 없어 이 코드가 정한 것",
        *(f"  {number}. {item}" for number, item in enumerate(_DECIDED, 1)),
        "",
        f"분할 {len(PARTITIONS)}개",
    ]
    for number, part in enumerate(PARTITIONS.values(), 1):
        count = "부르는 쪽이 적는다(아래는 대역 전체)" if part.count is None else f"{part.count}개"
        lines += [
            f"  {number}. {part.name}",
            f"     시험대의 분할 {part.split}, 대역 {part.band}",
            f"     수: {count}",
            f"     첫 seed {part.first}, 끝 seed {_last(part)}",
            f"     쓰임: {part.uses}",
        ]
    lines += [
        "",
        "sealed는 여기에 없다. 이름으로 청하면 거부한다.",
        "",
        "시험대가 이미 쓰는 dev seed는 모두 dev-A 쪽이다",
        *(
            f"  {number}. {what}: {first} ~ {last}"
            for number, (what, first, last) in enumerate(_ALREADY_USED, 1)
        ),
        "  시험대에서 dev-B의 세계를 만드는 것은 manifest의 칸만 보는 시험 하나",
        "  (tests/p0/test_world_generate.py)뿐이고, 그 세계를 모델에 묻거나 고르는 데 쓰지 않는다.",
        "",
        "분할 사이에 같은 것과 다른 것",
        "  1. seed는 세 분할이 서로 겹치지 않는다(`check_disjoint`).",
        "  2. 이름 어휘와 문장 틀은 dev-A와 dev-B가 같은 묶음을 쓴다. train은 다른 묶음이다.",
        "  3. 이름, 문장 틀, 구조가 실제로 겹치는지는 세계를 만들어야 안다. 여기서 보지 않는다.",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    print(render(), end="")

"""분할의 seed 범위와, 분할마다의 이름·틀 짝(docs/18 §3.6, data-spec §7.1).

train과 dev만 고정 seed 범위를 갖는다. dev의 두 대역(dev-A, dev-B)은 seed만 다르고 이름
음절과 틀은 같다. sealed는 고정 범위가 없다: seed가 봉인 파일의 manifest hash와 순번에서
파생되고(`fcl.contracts.seal.derive_sealed_seed`), 봉인 파일이 기대한 hash와 맞지 않으면
재료를 내주지 않는다. 파생 seed가 train·dev의 범위에 들면 그 세계는 거부한다. 이 단계에서는
sealed 세계를 만들지 않는다.

F3(순서 추론)은 dev와 sealed에만 있다.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass

from fcl.bench.data import names as name_rules
from fcl.bench.data.banks import TemplateBank, bank
from fcl.bench.data.names import NameProvider, Syllables
from fcl.bench.data.tokens import TokenCounter
from fcl.contracts import files, seal, vocab
from fcl.contracts.errors import FormatError, SealError


@dataclass(frozen=True)
class SeedRange:
    """양 끝을 모두 포함하는 seed 범위."""

    name: str
    first: int
    last: int


SEED_RANGES: Mapping[str, tuple[SeedRange, ...]] = {
    "train": (SeedRange("train", 0, 999_999),),
    "dev": (SeedRange("dev-A", 1_000_000, 1_999_999), SeedRange("dev-B", 2_000_000, 2_999_999)),
    "sealed": (),
}
_DEFAULT_FAMILIES = {"train": ("F1", "F2"), "dev": vocab.FAMILIES, "sealed": vocab.FAMILIES}


def split_of_seed(
    seed: int, ranges: Mapping[str, Iterable[SeedRange]] = SEED_RANGES
) -> str | None:
    """seed가 든 고정 범위의 분할. 어느 범위에도 없으면 None."""
    for split, spans in ranges.items():
        if any(span.first <= seed <= span.last for span in spans):
            return split
    return None


def check_seed(split: str, seed: int) -> str:
    """seed가 그 분할의 범위에 있으면 대역 이름을 돌려준다. sealed에는 고정 범위가 없다."""
    if type(seed) is not int:  # bool도 int이므로 형까지 본다
        raise ValueError(f"a seed is an integer, not {seed!r}")
    for span in SEED_RANGES[split]:
        if span.first <= seed <= span.last:
            return span.name
    raise ValueError(f"seed {seed} is not in a {split} seed range")


def first_seeds(split: str, count: int, band: str | None = None) -> tuple[int, ...]:
    """분할의 대역에서 작은 것부터 seed `count`개. `band`가 없으면 그 분할의 첫 대역이다."""
    spans = {span.name: span for span in SEED_RANGES[split]}
    if not spans:
        raise ValueError(f"the {split} split has no seed range")
    if (span := spans.get(band or next(iter(spans)))) is None:
        raise ValueError(f"the {split} split has no band {band!r}; it has {list(spans)}")
    if not 1 <= count <= span.last - span.first + 1:
        raise ValueError(f"count must be between 1 and {span.last - span.first + 1}")
    return tuple(range(span.first, span.first + count))


def sealed_seed(
    seal_path,
    expected_hash: str,
    index: int,
    *,
    ranges: Mapping[str, Iterable[SeedRange]] = SEED_RANGES,
) -> int:
    """봉인을 확인한 뒤 `index`번째 sealed 세계의 seed. train·dev 범위에 들면 거부한다."""
    verified = seal.verify_seal(seal_path, expected_hash)
    seed = seal.derive_sealed_seed(verified.manifest_sha256, index)
    if (split := split_of_seed(seed, ranges)) is not None:
        raise FormatError(f"sealed world {index}: the derived seed falls in the {split} range")
    return seed


@dataclass(frozen=True)
class SplitMaterials:
    """한 분할이 세계를 만들 때 쓰는 것. 이름과 틀은 두 대역이 함께 쓴다."""

    split: str
    families: tuple[str, ...]
    bank: TemplateBank
    syllables: Syllables
    seed_ranges: tuple[SeedRange, ...]
    seal_sha256: str | None

    def name_provider(self, seed: int, counter: TokenCounter) -> NameProvider:
        """그 분할의 음절로 이름을 만드는 객체. train·dev의 seed는 그 범위 안이어야 한다."""
        if self.split == "sealed":
            if (other := split_of_seed(seed)) is not None:
                raise ValueError(f"seed {seed} belongs to the {other} range")
        else:
            check_seed(self.split, seed)
        return NameProvider(self.split, seed, counter)

    def record(
        self,
        names: Mapping[str, Iterable[str]],
        structure_hashes: Mapping[str, Iterable[str]],
    ) -> dict:
        """계약의 split materials 기록(`files.write_split_materials`로 쓴다)."""
        return {
            "schema_version": files.SPLIT_MATERIALS_SCHEMA_VERSION,
            "split": self.split,
            "families": list(self.families),
            "names": {kind: list(names[kind]) for kind in name_rules.KINDS},
            "statement_bank_sha256": self.bank.statement_bank_sha256(),
            "question_bank_sha256": self.bank.question_bank_sha256(),
            "seed_ranges": [
                {"name": span.name, "first": span.first, "last": span.last}
                for span in self.seed_ranges
            ],
            "structure_hashes": {
                key: list(structure_hashes[key]) for key in ("world", "context")
            },
        }


def load_split(
    split: str,
    *,
    families: Collection[str] | None = None,
    seal_path=None,
    expected_hash: str | None = None,
) -> SplitMaterials:
    """분할의 재료. sealed는 기대한 hash와 맞는 봉인 파일이 있어야 한다."""
    if split not in vocab.SPLITS:
        raise ValueError(f"unknown split: {split!r}")
    chosen = tuple(families) if families is not None else _DEFAULT_FAMILIES[split]
    if not chosen or len(set(chosen)) != len(chosen) or set(chosen) - set(vocab.FAMILIES):
        raise ValueError(f"families must be a set of {vocab.FAMILIES}")
    if split == "train" and "F3" in chosen:
        raise FormatError("F3 is never in the train split")
    seal_sha256 = None
    if split == "sealed":
        if seal_path is None or expected_hash is None:
            raise SealError("sealed materials need a seal file and its expected hash")
        seal_sha256 = seal.verify_seal(seal_path, expected_hash).manifest_sha256
    elif seal_path is not None or expected_hash is not None:
        raise ValueError(f"the {split} split has no seal")
    return SplitMaterials(
        split=split,
        families=chosen,
        bank=bank(split),
        syllables=name_rules.INVENTORY[split],
        seed_ranges=SEED_RANGES[split],
        seal_sha256=seal_sha256,
    )

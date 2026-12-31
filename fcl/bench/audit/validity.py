"""유효한 칸, 정답, 가장 가까운 것, 식별 가능성(data-spec §5.6~§5.8, docs/18 §3.6 L12).

문항마다 `grounds`가 정한 바탕에서 다시 계산해 문항 레코드와 `oracle/item_basis.jsonl`에 적힌 값과
견준다. 한 문항이 여러 렌더링에서 어긋나면 렌더링마다 하나씩 센다. 최소 근거 글(`oracle-min`)은
`oracle_min`이 다시 만든 글과 글자로 견준다.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator, Mapping

from fcl.bench.audit.grounds import Finder, Grounds, NoGround
from fcl.bench.audit.load import AuditWorld
from fcl.bench.audit.oracle_min import Excerpts
from fcl.bench.audit.report import Check, report, zero
from fcl.bench.data.basis import ItemBasis
from fcl.bench.data.identify import identify
from fcl.bench.data.replay import (
    ReplayError,
    WorldState,
    answer,
    nearest,
    question_forms,
)
from fcl.contracts import files, vocab
from fcl.contracts.errors import ContractError
from fcl.contracts.files import ItemRecord

BASIS_CHECKS = (
    "item-basis", "needs", "valid-cells", "gold-by-cell", "gold-from-needs", "nearest", "band",
    "unanchored-ask-back", "L12", "oracle-min", "settled-before-first-valid-cell",
)  # fmt: skip


def _bad_basis(world: AuditWorld, item: ItemRecord, basis: ItemBasis) -> Iterator[str]:
    """질의가 문항 레코드의 것인가."""
    (form, *_) = question_forms(**basis.query)
    if (basis.subtype, basis.value_domain, form.family) != (
        item.subtype, item.value_domain, item.family,
    ):  # fmt: skip
        yield f"{item.item_id}: the query is not of this item"
    if lost := [s for s, name in basis.slots.items() if name not in item.question]:
        yield f"{item.item_id}: the question does not say {lost}"


def _answer(basis: ItemBasis, state: WorldState) -> str | None:
    """상태에서 낸 답. 답이 둘 이상이거나 문장이 모순되면 None."""
    try:
        return answer(state=state, **basis.query)
    except ReplayError:
        return None


def check_validity(world: AuditWorld) -> list[Check]:
    """바탕 파일에 기대는 점검 전부. `world.basis`가 있어야 한다."""
    faults: dict[str, list[str]] = {name: [] for name in BASIS_CHECKS}
    finder, excerpts = Finder(world), Excerpts(world)
    early = {key: Counter() for key in vocab.RENDERINGS}
    for item in world.items:
        basis = world.basis[item.item_id]
        faults["item-basis"] += _bad_basis(world, item, basis)
        found: dict[str, Grounds] = {}
        for rendering, stream in world.streams.items():
            where = f"{item.item_id} {rendering}"
            try:
                found[rendering] = ground = finder.find(rendering, item, basis)
            except NoGround as error:
                faults["needs"].append(f"{where}: {error}")
                if item.answerable:
                    faults["L12"].append(f"{where}: {error}")
                continue
            if ground.needs != basis.needs[rendering]:
                faults["needs"].append(
                    f"{where}: found {list(ground.needs)}, written {list(basis.needs[rendering])}"
                )
            _check_cells(item, basis, rendering, stream, ground, faults, early[rendering])
        _check_item(item, found, faults)
        faults["oracle-min"] += _bad_minimal(world, item, found, excerpts)
    return [
        zero("item-basis", "0 lines whose query is not of their item", faults["item-basis"]),
        zero("needs", "0 items whose needed statements differ from the audit's", faults["needs"]),
        zero("valid-cells", "0 items valid in other cells than recomputed", faults["valid-cells"]),
        zero("gold-by-cell", "0 valid cells whose replay gives another gold",
             faults["gold-by-cell"]),
        zero("gold-from-needs", "0 items whose needed statements alone give another gold",
             faults["gold-from-needs"]),
        zero("nearest", "0 ask-back items whose nearest is not the nearest", faults["nearest"]),
        zero("band", "0 items whose band or evidence is not the recomputed one", faults["band"]),
        zero("unanchored-ask-back", "0 ask-back items without an anchor outside band 0",
             faults["unanchored-ask-back"]),
        zero("L12", "0 items that their evidence does not identify", faults["L12"]),
        zero("oracle-min", "0 minimal contexts that differ from the ones made from the evidence",
             faults["oracle-min"]),
        report(
            "settled-before-first-valid-cell",
            {key: _by_type(counter) for key, counter in early.items()},
            "reported: items whose gold already follows in a cell before their first valid one, "
            "by task type and by the band of that first cell",
        ),
    ]  # fmt: skip


def _bad_minimal(
    world: AuditWorld, item: ItemRecord, found: Mapping[str, Grounds], excerpts: Excerpts
) -> Iterator[str]:
    """적힌 최소 근거 글이 다시 만든 것과 다른 렌더링. 만들지 못한 것도 다른 것이다.

    되묻기 문항의 글은 비어 있어야 하지만, 그렇다고 보는 근거가 `NoGround`로 사라졌으면 견준 것이 아니다.
    """
    try:
        written = files.read_oracle_ctx(world.root / files.oracle_ctx_file(item.item_id))
    except (OSError, ContractError) as error:
        yield f"{item.item_id}: cannot be read ({type(error).__name__})"
        return
    for rendering, stream in world.streams.items():
        where = f"{item.item_id} {rendering}"
        if rendering not in found:
            yield f"{where}: the evidence is not known"
            continue
        evidence = found[rendering].evidence if item.answerable else ()
        try:
            made = excerpts.minimal(stream, evidence)
        except (ContractError, ValueError, LookupError) as error:
            yield f"{where}: cannot be made ({error})"
            continue
        if made != written[rendering]["min"]:
            yield f"{where}: the minimal context is not the one of its evidence"


def _by_type(counter: Counter) -> dict:
    return {
        task: {str(band): counter[task, band] for band in vocab.BANDS} for task in vocab.TASK_TYPES
    }


def _check_cells(item, basis, rendering, stream, ground: Grounds, faults, early: Counter) -> None:
    where = f"{item.item_id} {rendering}"
    tiers = stream.tiers_holding(ground.needs)
    written = tuple(
        tier for tier in stream.counts if files.cell_key(rendering, tier) in item.valid_cells
    )
    if tiers != written:
        faults["valid-cells"].append(f"{where}: found {list(tiers)}, written {list(written)}")
    golds = {tier: item.gold_by_cell[files.cell_key(rendering, tier)] for tier in written}
    for tier, gold in golds.items():
        if (given := _answer(basis, stream.states[tier])) != gold:
            faults["gold-by-cell"].append(f"{where}/{tier}: replay gives {given}, not {gold}")
        _check_nearest(item, basis, f"{where}/{tier}", stream.states[tier], ground, faults)
    try:
        only = WorldState.replay(
            (stream.statements[stmt] for stmt in ground.needs), partial=True
        )
        alone = _answer(basis, only)
    except ReplayError:
        alone = None
    if alone != ground.value or set(golds.values()) - {alone}:
        faults["gold-from-needs"].append(f"{where}: the needed statements give {alone}")
    if item.answerable:
        verdict = identify(
            basis.subtype, basis.slots, list(stream.statements.values()), ground.evidence,
            gold=item.gold, state=stream.final,
        )  # fmt: skip
        if not verdict.ok:
            faults["L12"].append(f"{where}: {verdict.reason}")
    if tiers:
        order = list(stream.counts)
        first = order.index(tiers[0])
        if any(_answer(basis, stream.states[tier]) == item.gold for tier in order[:first]):
            early[item.type, first] += 1


def _check_nearest(item, basis, where: str, state: WorldState, ground: Grounds, faults) -> None:
    """적힌 것이 재생이 찾은 것과 같고, 감사가 따로 찾은 이름과 값과도 같은가."""
    if item.answerable:
        return
    try:
        near = nearest(state=state, **basis.query)
    except ReplayError:
        near = None
    if near != item.nearest:
        faults["nearest"].append(f"{where}: replay finds {near}, written {item.nearest}")
        return
    mine = ground.near and (ground.near.kind, ground.near.name, ground.near.ground.value)
    written = item.nearest and (
        item.nearest.kind, item.nearest.name, item.nearest.current_value
    )  # fmt: skip
    if mine != written:
        faults["nearest"].append(f"{where}: found {mine}, written {written}")


def _check_item(item: ItemRecord, found: dict[str, Grounds], faults) -> None:
    cells = [cell for cell in item.valid_cells if cell.startswith("obs/")]
    tiers = list(vocab.TIERS)
    first = tiers.index(cells[0].split("/")[1]) if cells else None
    if item.band != first:
        faults["band"].append(f"{item.item_id}: band {item.band}, first observed cell {first}")
    if len(found) == len(vocab.RENDERINGS):
        evidence = {stmt for ground in found.values() for stmt in ground.evidence}
        if evidence != set(item.evidence_stmts):
            faults["band"].append(f"{item.item_id}: the evidence is not the recomputed one")
    if not item.answerable and item.band != 0:
        faults["unanchored-ask-back"] += [
            f"{item.item_id} {rendering}: band {item.band} without an anchor"
            for rendering, ground in found.items() if not ground.needs
        ]  # fmt: skip

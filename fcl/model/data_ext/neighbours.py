"""Pair observed F1 contexts by their initial tables and entities."""

from __future__ import annotations

from collections.abc import Iterator
from itertools import combinations

from fcl.bench.data.assemble import World
from fcl.bench.data.family_f1 import table_of

RULE = "neighbour-1"


def neighbours(world: World) -> Iterator[dict]:
    plans = {plan.context: plan.latent for plan in world.trace["plans"] if plan.latent.family == "F1"}
    first = {}
    for piece in world.pieces["obs"]:
        for context in piece.draft.contexts:
            if context in plans:
                first.setdefault(context, piece.piece.piece_id)

    tables = {context: table_of(plans[context]) for context in first}
    axes = {
        context: ({role for role, _ in table}, {verb for _, verb in table})
        for context, table in tables.items()
    }
    names = {
        context: {latent.place, *latent.persons, *latent.things}
        for context, latent in plans.items()
    }
    for earlier, later in combinations(first, 2):
        left, right = tables[earlier], tables[later]
        shared = left.keys() & right.keys()
        different = sum(left[cell] != right[cell] for cell in shared)
        kinds = []
        if axes[earlier] == axes[later] and left != right:
            kinds.append("structure")
        if different:
            kinds.append("structure-shared-cell")
        if left == right and names[earlier].isdisjoint(names[later]):
            kinds.append("entity")
        for kind in kinds:
            yield {
                "kind": kind, "contexts": [earlier, later], "later_first_piece": first[later],
                "shared_cells": len(shared), "different_cells": different, "table_at": "initial",
            }

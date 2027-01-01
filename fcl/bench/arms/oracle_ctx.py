"""Context assembled from the verified evidence projection."""

from __future__ import annotations

from collections.abc import Sequence

from fcl.contracts.diagnostic import SCHEME, DiagnosticPart

NAME = "oracle-ctx"
CONTEXT_SCHEME = SCHEME
CONTEXT_FROM_RECORDS = True


def build_context(pieces: Sequence[DiagnosticPart]) -> str:
    return "\n".join(part.text for part in pieces)

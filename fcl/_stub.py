"""아직 구현되지 않은 console script 자리의 공통 동작."""

from __future__ import annotations

import sys

EXIT_NOT_IMPLEMENTED = 2


def not_implemented(command: str) -> int:
    print(f"{command}: 아직 구현되지 않았다 (not implemented yet).", file=sys.stderr)
    return EXIT_NOT_IMPLEMENTED

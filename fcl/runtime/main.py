"""`fcl-runtime` console script의 진입점. 아직 구현되지 않았다."""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    print("fcl-runtime: 아직 구현되지 않았다 (not implemented yet).", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())

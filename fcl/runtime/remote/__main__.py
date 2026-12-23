"""`python -m fcl.runtime.remote <bootstrap|run|status|fetch>`."""

from __future__ import annotations

import sys

from fcl.runtime.remote.cli import main

sys.exit(main())

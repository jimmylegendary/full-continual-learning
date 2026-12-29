"""환경 사실, cgroup의 한도, 자식에게 줄 thread 수.

인스턴스에서 보이는 CPU 수(`os.cpu_count()`)는 받은 몫이 아닐 수 있다. thread 수는 cgroup의 한도와 이
프로세스가 쓸 수 있는 CPU 수 가운데 작은 쪽이다.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Mapping
from fractions import Fraction
from math import ceil
from pathlib import Path

CGROUP_ROOT = Path("/sys/fs/cgroup")
NO_LIMIT = "max"
_FACTS = (
    "import json; from fcl.runtime.facts import collect_facts; print(json.dumps(collect_facts()))"
)


def _cpu_cores(text: str) -> int | str:
    quota, period = text.split()
    return NO_LIMIT if quota == NO_LIMIT else max(1, ceil(Fraction(int(quota), int(period))))


def _memory_bytes(text: str) -> int | str:
    value = text.strip()
    return NO_LIMIT if value == NO_LIMIT else int(value)


def read_limits(root: Path = CGROUP_ROOT) -> dict:
    """{cpu_cores, memory_bytes, unread}. 값은 수, 한도 없음이면 `max`, 모르면 null이다.

    파일이 없으면(cgroup v1 등) null뿐이고, 있는데 읽지 못했으면 `unread`에 파일마다의 까닭이 있다.
    """
    found: dict = {"unread": {}}
    for key, name, read in (
        ("cpu_cores", "cpu.max", _cpu_cores),
        ("memory_bytes", "memory.max", _memory_bytes),
    ):
        found[key] = None
        try:
            found[key] = read((root / name).read_text(encoding="utf-8"))
        except FileNotFoundError:
            pass
        except (OSError, ValueError, ZeroDivisionError) as error:
            found["unread"][name] = type(error).__name__
    return found


def thread_count(cpu_cores: int | str | None, affinity: int) -> int:
    """`cpu_cores`는 `read_limits`의 값이다. 한도가 없거나 모르면 affinity의 수다."""
    return min(cpu_cores, affinity) if isinstance(cpu_cores, int) else affinity


def read_machine(environ: Mapping[str, str], root: Path = CGROUP_ROOT) -> dict:
    """run.json의 `machine`.

    사실은 잠깐 사는 자식이 모은다: 그 함수가 GPU의 이름을 물으며 CUDA를 여는데, 부모가 열면 실행 내내
    GPU 메모리를 차지한다.
    """
    done = subprocess.run(
        [sys.executable, "-c", _FACTS],
        capture_output=True, text=True, timeout=300, check=True, env=dict(environ),
    )  # fmt: skip
    limits, affinity = read_limits(root), len(os.sched_getaffinity(0))
    return {
        "facts": json.loads(done.stdout),
        "cgroup": limits,
        "affinity": affinity,
        "threads": thread_count(limits["cpu_cores"], affinity),
    }

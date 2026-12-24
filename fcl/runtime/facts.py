"""환경 사실: OS, Python, CUDA·driver, GPU, torch, CPU 수 (JSON).

host 이름, 주소, 사용자, 경로는 모으지 않는다.
`python -m fcl.runtime.facts --out <파일> [--require-cuda]`
"""

from __future__ import annotations

import importlib.metadata
import json
import os
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from fcl.runtime.args import StrictParser

FACTS_SCHEMA_VERSION = "fcl.env-facts/v0"


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _proc_value(path: str, key: str) -> str | None:
    try:
        with open(path, encoding="utf-8") as stream:
            for line in stream:
                name, separator, value = line.partition(":")
                if separator and name.strip() == key:
                    return value.strip()
    except OSError:
        pass
    return None


def _version(distribution: str) -> str | None:
    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return None


def _gpu_driver() -> str | None:
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=driver_version", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=30, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    lines = result.stdout.split()
    return lines[0] if result.returncode == 0 and lines else None


def collect_facts() -> dict:
    try:
        pretty_name = platform.freedesktop_os_release().get("PRETTY_NAME")
    except OSError:
        pretty_name = None
    memory_kib = _proc_value("/proc/meminfo", "MemTotal")
    facts = {
        "schema_version": FACTS_SCHEMA_VERSION,
        "collected_at": utc_now(),
        "os": {
            "system": platform.system(),
            "release": platform.release(),
            "pretty_name": pretty_name,
        },
        "cpu_model": _proc_value("/proc/cpuinfo", "model name") or platform.machine(),
        "cpu_count": os.cpu_count(),
        "cpu_count_affinity": len(os.sched_getaffinity(0)),
        "memory_total_bytes": int(memory_kib.split()[0]) * 1024 if memory_kib else None,
        "libraries": {
            "python": platform.python_version(),
            "torch": _version("torch"),
            "transformers": _version("transformers"),
            "safetensors": _version("safetensors"),
            "tokenizers": _version("tokenizers"),
        },
        "torch": {"cuda_build": None, "cuda_available": False},
        "gpus": [],
        "gpu_driver": _gpu_driver(),
    }
    if facts["libraries"]["torch"] is not None:
        import torch

        facts["torch"] = {
            "cuda_build": torch.version.cuda,
            "cuda_available": torch.cuda.is_available(),
        }
        if torch.cuda.is_available():
            for index in range(torch.cuda.device_count()):
                properties = torch.cuda.get_device_properties(index)
                facts["gpus"].append(
                    {
                        "name": properties.name,
                        "memory_bytes": properties.total_memory,
                        "compute_capability": f"{properties.major}.{properties.minor}",
                    }
                )
    return facts


def host_state() -> dict:
    """KS-10: 실행 전후에 남기는 host 상태."""
    pressure = {}
    for resource in ("cpu", "memory", "io"):
        try:
            first = Path(f"/proc/pressure/{resource}").read_text().splitlines()[0]
            fields = dict(part.split("=") for part in first.split()[1:])
            pressure[resource] = float(fields["avg10"])
        except (OSError, IndexError, KeyError, ValueError):
            pressure[resource] = None
    available = _proc_value("/proc/meminfo", "MemAvailable")
    return {
        "load_average": list(os.getloadavg()),
        "psi_some_avg10": pressure,
        "mem_available_bytes": int(available.split()[0]) * 1024 if available else None,
    }


def main(argv: list[str] | None = None) -> int:
    parser = StrictParser(prog="python -m fcl.runtime.facts")
    parser.add_argument("--out", required=True)
    parser.add_argument("--require-cuda", action="store_true")
    options = parser.parse_args(argv)
    facts = collect_facts()
    text = json.dumps(facts, indent=2, sort_keys=True) + "\n"
    Path(options.out).write_text(text, encoding="utf-8")
    print(text, end="")
    if options.require_cuda and not facts["torch"]["cuda_available"]:
        print("CUDA is required but torch does not see a CUDA device", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

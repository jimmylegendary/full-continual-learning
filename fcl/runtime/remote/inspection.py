"""설치하기 전의 인스턴스 점검: OS, CPU, 메모리, 디스크 여유, GPU, 준비에 필요한 명령의 유무.

원격에 이미 있는 명령(`uname`, `grep`, `df`, `nvidia-smi`)만 부르고 Python을 쓰지 않는다. 아무것도
만들지 않으며 원격 작업 폴더가 없어도 된다. 원격의 답은 이쪽에서 읽어 정해진 값만 내므로, `df`가
적는 경로 같은 나머지는 보고에 실리지 않는다. 명령이 없거나 답을 읽지 못한 값은 null이다.
"""

from __future__ import annotations

import re
import shlex

from fcl.runtime.remote.connection import Connection, RemoteError, Runner, run_step

INSPECTION_SCHEMA_VERSION = "fcl.instance-inspection/v0"
TOOLS = ("rsync", "curl")  # 없으면 준비가 설치하는 명령(bootstrap의 첫 단계)

# 답의 묶음마다 `@이름` 줄을 앞에 둔다. nvidia-smi는 실패의 이유를 stdout에 적으므로 성공했을 때만
# 답을 옮긴다. 실패한 명령은 빈 답이고, script는 끝까지 간다.
_SCRIPT = f"""\
echo @kernel
uname -srm
echo @os
grep '^PRETTY_NAME=' /etc/os-release
echo @cpu
grep -E '^(processor|model name)[[:space:]]*:' /proc/cpuinfo
echo @memory
grep '^MemTotal:' /proc/meminfo
echo @disk
df -Pk "${{HOME:-.}}"
echo @gpu
if gpus=$(nvidia-smi --query-gpu=name,memory.total,driver_version \\
    --format=csv,noheader,nounits); then
  printf 'answered\\n%s\\n' "$gpus"
fi
echo @tools
for tool in {" ".join(TOOLS)}; do
  if command -v "$tool" >/dev/null; then echo "$tool"; fi
done
echo @end
"""
# `df -P`의 자료 줄: 전체, 쓴 것, 남은 것(KiB), 비율
_DF_LINE = re.compile(r"\s\d+\s+\d+\s+(\d+)\s+(?:\d+%|-)\s")
_MEMORY = re.compile(r"MemTotal:\s*(\d+) kB")


def _sections(output: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    lines: list[str] = []  # 첫 묶음 앞의 글(로그인 인사말)은 버린다
    for line in output.splitlines():
        if line.startswith("@"):
            lines = sections.setdefault(line[1:].strip(), [])
        elif line.strip():
            lines.append(line.strip())
    return sections


def _first(pattern: re.Pattern, lines: list[str]) -> int | None:
    """`pattern`에 맞는 첫 줄의 KiB 수를 byte로."""
    for line in lines:
        match = pattern.search(line)
        if match:
            return int(match.group(1)) * 1024
    return None


def _pretty_name(lines: list[str]) -> str | None:
    try:
        (assignment,) = shlex.split(lines[0]) if lines else ()
    except ValueError:  # 줄이 없거나 따옴표가 맞지 않는다
        return None
    return assignment.partition("=")[2] or None


def _gpus(lines: list[str]) -> tuple[list[dict] | None, str | None]:
    """GPU 목록과 driver. nvidia-smi가 답하지 않았으면 목록은 null이다(GPU가 없다는 뜻이 아니다)."""
    if lines[:1] != ["answered"]:
        return None, None
    gpus, driver = [], None
    for line in lines[1:]:
        name, *rest = (field.strip() for field in line.rsplit(",", 2))
        if len(rest) == 2:
            memory, driver = rest
            size = int(memory) * 1024 * 1024 if memory.isdigit() else None
            gpus.append({"name": name, "memory_bytes": size})
    return gpus, driver


def parse_report(output: str) -> dict:
    """점검 script의 출력에서 보고할 값만 뽑는다. script가 끝까지 돌지 않았으면 RemoteError."""
    sections = _sections(output)
    if "end" not in sections:
        raise RemoteError("inspect: the instance did not answer the inspection script")
    kernel = sections["kernel"][0].split() if sections["kernel"] else []
    system, release, machine = kernel if len(kernel) == 3 else (None, None, None)
    cpu = [line.partition(":") for line in sections["cpu"]]
    models = [value.strip() for key, _, value in cpu if key.strip() == "model name"]
    gpus, driver = _gpus(sections["gpu"])
    return {
        "schema_version": INSPECTION_SCHEMA_VERSION,
        "os": {
            "system": system, "release": release, "pretty_name": _pretty_name(sections["os"]),
        },
        "machine": machine,
        "cpu_model": models[0] if models else None,
        "cpu_count": sum(key.strip() == "processor" for key, _, _ in cpu) or None,
        "memory_total_bytes": _first(_MEMORY, sections["memory"]),
        "home_disk_free_bytes": _first(_DF_LINE, sections["disk"]),
        "gpus": gpus,
        "gpu_driver": driver,
        "tools": {tool: tool in sections["tools"] for tool in TOOLS},
    }


def inspect(connection: Connection, runner: Runner) -> dict:
    return parse_report(run_step(runner, connection.ssh(_SCRIPT), "inspect", capture=True).stdout)

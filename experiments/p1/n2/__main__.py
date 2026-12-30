"""첫 실측(P1a-N2)의 명령줄.

    python -m experiments.p1.n2 [--bases s135 s360] [--items m1 m2 m3 m4 m5 m6]
        --gpu-class 24|48 [--out <폴더>] [--base-dir <기반>=<폴더>...] [--previous <n2.json>]
    python -m experiments.p1.n2 --rehearsal --base-dir tiny=<폴더> --out <폴더>
    python -m experiments.p1.n2 tables --result <n2.json> [--session <session.json>] [--out <파일>]

`--out`이 없으면 `FCL_RESULTS_DIR`에 쓴다. `--base-dir`이 없는 기반은 Hugging Face cache에서
등록한 revision을 네트워크 없이 찾는다. 48GB 급은 24GB 급의 n2.json(`--previous`)에서 OOM인
M6 행만 다시 잰다. run id는 원격 러너의 run 폴더 이름(`FCL_RUN_DIR`)이다.

종료 코드: 0은 모든 항목에 결과가 있다(OOM도 결과다). 1은 오류인 항목이 있다. 2는 모델에
묻기 전에 거부했다. SIGTERM을 받으면 자식을 끝내고 143이다.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
from pathlib import Path

from experiments.p1.n2 import parent, tables
from experiments.p1.n2.common import (
    CGROUP,
    FULL,
    GPU_CLASSES,
    ITEMS,
    REHEARSAL,
    SCHEMA_VERSION,
    machine,
)
from experiments.p1.spk1.common import ids
from experiments.p1.spk1.common.shard import ShardError

TINY = "tiny"
ERRORS = (OSError, ValueError, KeyError, ShardError)


def _pair(text: str) -> tuple[str, str]:
    key, separator, folder = text.partition("=")
    if not separator or not folder:
        raise argparse.ArgumentTypeError("write it as <name>=<folder>")
    return key, folder


def parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser(prog="python -m experiments.p1.n2", allow_abbrev=False)
    found.add_argument("--bases", nargs="+", choices=[*ids.BASES, TINY])
    found.add_argument("--items", nargs="+", choices=ITEMS, default=list(ITEMS))
    found.add_argument("--gpu-class", choices=GPU_CLASSES)
    found.add_argument("--out", help="출력 폴더. 없으면 FCL_RESULTS_DIR")
    found.add_argument("--base-dir", action="append", type=_pair, default=[], metavar="기반=폴더")
    found.add_argument("--previous", help="48GB 급의 재측정: 24GB 급의 n2.json")
    found.add_argument("--rehearsal", action="store_true", help="소형 모델, CPU, 줄인 반복")
    return found


def tables_parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser(prog="python -m experiments.p1.n2 tables", allow_abbrev=False)
    found.add_argument("--result", required=True, help="n2.json")
    found.add_argument("--session", help="원격 러너의 session.json")
    found.add_argument("--out", help="표를 쓸 파일. 없으면 표준 출력")
    return found


def read_result(path: str) -> dict:
    found = json.loads(Path(path).read_bytes())
    if not isinstance(found, dict) or found.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"not an n2.json of {SCHEMA_VERSION}")
    return found


def model_folder(base: str) -> str:
    """등록한 revision의 cache 폴더. 네트워크를 쓰지 않는다."""
    from huggingface_hub import snapshot_download

    known = ids.BASES[base]
    return snapshot_download(known.model_id, revision=known.revision, local_files_only=True)


def cuda_available() -> bool:
    import torch

    return torch.cuda.is_available()


def prepare(options, cgroup: Path = CGROUP) -> tuple[parent.Context, dict, list[dict]]:
    rehearsal = options.rehearsal
    bases = options.bases or ([TINY] if rehearsal else list(ids.BASES))
    if rehearsal and bases != [TINY]:
        raise ValueError("a rehearsal runs the tiny model only")
    if not rehearsal and TINY in bases:
        raise ValueError("the tiny model is for a rehearsal")
    gpu_class = options.gpu_class or ("24" if rehearsal else None)
    if gpu_class is None:
        raise ValueError("--gpu-class is 24 or 48")
    repeats = REHEARSAL if rehearsal else FULL
    previous = None
    if gpu_class == "48":
        if options.previous is None:
            raise ValueError("a 48GB run needs the 24GB result (--previous)")
        previous = read_result(options.previous)
        if previous["gpu_class"] != "24" or previous["rehearsal"] != rehearsal:
            raise ValueError("--previous is a 24GB result of the same kind of run")
        previous = {**previous, "previous": None}
    elif options.previous is not None:
        raise ValueError("--previous belongs to a 48GB run")
    memory_bytes = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    found = machine(len(os.sched_getaffinity(0)), memory_bytes, cgroup)
    vcpu = found["vcpu"]["used"]
    items = parent.plan_items(bases, options.items, repeats, previous, vcpu)

    device = "cpu" if rehearsal else "cuda"
    needed = sorted({one["base"] for one in items if one["base"]})
    base_dirs = dict(options.base_dir)
    if not rehearsal:
        if items and not cuda_available():
            raise ValueError("a measurement needs CUDA (use --rehearsal on a host)")
        for base in needed:
            base_dirs.setdefault(base, model_folder(base))
    if missing := [base for base in needed if base not in base_dirs]:
        raise ValueError(f"no model folder for {missing} (--base-dir)")
    for base in needed:
        if not Path(base_dirs[base]).is_dir():
            raise ValueError(f"the model folder of {base} does not exist")

    out = options.out or os.environ.get("FCL_RESULTS_DIR")
    if not out:
        raise ValueError("--out or FCL_RESULTS_DIR")
    run_dir = os.environ.get("FCL_RUN_DIR")
    run_id = Path(run_dir).name if run_dir else None
    header = {
        "rehearsal": rehearsal,
        "gpu_class": gpu_class,
        "run_id": run_id,
        "previous": previous,
        "machine": found,
    }
    context = parent.Context(
        out=parent.open_out(out, header),
        device=device,
        rehearsal=rehearsal,
        repeats=repeats,
        base_dirs=base_dirs,
        vcpu=vcpu,
        run_id=run_id,
    )
    return context, header, items


def show_tables(argv: list[str]) -> int:
    options = tables_parser().parse_args(argv)
    try:
        document = read_result(options.result)
        session = None
        if options.session is not None:
            session = json.loads(Path(options.session).read_bytes())
            if not isinstance(session, dict):
                raise ValueError("session.json is an object")
    except ERRORS as error:
        print(f"표를 만들지 않았다: {error}", file=sys.stderr)
        return 2
    text = tables.render(document, session)
    if options.out:
        parent.write_atomic(Path(options.out), text)
    else:
        print(text, end="")
    return 0


def _terminated(signum, frame) -> None:
    raise SystemExit(128 + signum)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["tables"]:
        return show_tables(argv[1:])
    options = parser().parse_args(argv)
    try:
        context, header, items = prepare(options)
    except ERRORS as error:
        print(f"시작하지 않았다: {error}", file=sys.stderr)
        return 2
    if not items:
        print("돌릴 항목이 없다(다시 잴 OOM인 M6 행이 없다)")
    previous_handler = signal.signal(signal.SIGTERM, _terminated)
    try:
        return parent.run(context, header, items)
    finally:
        signal.signal(signal.SIGTERM, previous_handler)


if __name__ == "__main__":
    sys.exit(main())

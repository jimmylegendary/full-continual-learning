"""부모: 시작 전의 확인, 세계, 자식을 하나씩 띄우고 기다리기, 합치기.

부모는 모델을 올리지 않는다. 자식 하나의 실패는 다음 자식을 막지 않는다. 자식은 부모의 session과 프로세스
묶음에 그대로 둔다: 원격 도구는 새 session으로 빠져나간 자손을 잡지 못한다.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from experiments.p0.spike import machine, records, report, worlds
from experiments.p0.spike.plan import QUICK, Child, plan_children
from experiments.p0.spike.records import RUN_SCHEMA
from experiments.p0.spike.registry import FIXED
from fcl.contracts.canon import sha256_file
from fcl.contracts.errors import ContractError
from fcl.runtime.code_state import code_root, read_code_state
from fcl.runtime.paths import RESULTS_DIR_ENV, check_under_results

TOKENIZER_FILE = "tokenizer.json"
REHEARSAL_ID = "fcl-tests/random-init-tiny"
EXIT_OK, EXIT_ERROR, EXIT_REFUSED = 0, 1, 2
SPIKE_ROOT = Path(__file__).resolve().parents[3]  # `experiments`가 든 폴더


class Refused(Exception):
    """시작 전의 확인에 걸렸다. 아직 아무것도 만들지 않았다."""


# --- 모델 --------------------------------------------------------------------------


def list_models(n_rehearsal: int) -> list[dict]:
    """{label, id, revision, base}. `n_rehearsal`이 0이면 고정 모델 전부다. 파일을 읽지 않는다."""
    from fcl.runtime.backend.loader import PINNED_MODELS, RANDOM_INIT_REVISION

    if n_rehearsal:
        return [
            {
                "label": f"m{number}", "id": REHEARSAL_ID, "revision": RANDOM_INIT_REVISION,
                "base": f"local:{REHEARSAL_ID}",
            }
            for number in range(n_rehearsal)
        ]  # fmt: skip
    return [
        {
            "label": model_id.rpartition("/")[2], "id": model_id, "revision": pinned.revision,
            "base": f"local:{model_id}@{pinned.revision}",
        }
        for model_id, pinned in PINNED_MODELS.items()
    ]  # fmt: skip


def _tokenizer_file(model: Mapping, model_dir: Path | None) -> Path:
    from fcl.runtime.backend.loader import RANDOM_INIT_MARKER

    if model_dir is None:
        from huggingface_hub import try_to_load_from_cache

        cached = try_to_load_from_cache(model["id"], TOKENIZER_FILE, revision=model["revision"])
        if not isinstance(cached, str):
            raise Refused(f"{model['id']}@{model['revision']} is not in the local cache")
        return Path(cached)
    try:
        os.lstat(model_dir / RANDOM_INIT_MARKER)
    except OSError as error:
        raise Refused(
            f"{model['label']}: --model-dir needs a folder with {RANDOM_INIT_MARKER} "
            f"({type(error).__name__})"
        ) from None
    return model_dir / TOKENIZER_FILE


def find_models(model_dirs: Sequence[Path]) -> tuple[list[dict], Path]:
    """모델마다의 기록과, 세계를 만들 tokenizer의 폴더."""
    models, folder = list_models(len(model_dirs)), None
    for model, model_dir in zip(models, model_dirs or [None] * len(models), strict=True):
        path = _tokenizer_file(model, model_dir)
        try:
            model["tokenizer_sha256"] = sha256_file(path)
        except OSError as error:
            raise Refused(
                f"{model['label']}: cannot read {TOKENIZER_FILE} ({type(error).__name__})"
            ) from None
        folder = folder or path.parent
    if len({model["tokenizer_sha256"] for model in models}) != 1:
        raise Refused(f"the models do not share one {TOKENIZER_FILE}: one set of worlds is used")
    return models, folder


# --- 결과 폴더의 자리 -----------------------------------------------------------------


def outside_code(path: Path) -> Path:
    """link를 푼 `path`가 코드 폴더이거나 그 안이면 거부한다."""
    if path.is_relative_to(code_root()) or path.is_relative_to(SPIKE_ROOT):
        raise Refused("the results do not go into the code folder")
    return path


def results_folder(given: str | None, environ: Mapping[str, str]) -> Path:
    """결과 폴더. 없거나 비어 있어야 한다. 만들지 않는다."""
    if given is None:
        if RESULTS_DIR_ENV not in environ:
            raise Refused(f"give --out or set {RESULTS_DIR_ENV}")
        given = environ[RESULTS_DIR_ENV]
    try:
        out = outside_code(check_under_results(given, environ))
    except ContractError as error:
        raise Refused(f"the results folder: {error.message}") from None
    try:
        if os.listdir(out):
            raise Refused("the results folder is not empty")
    except FileNotFoundError:
        pass
    except OSError as error:
        raise Refused(f"the results folder cannot be used ({type(error).__name__})") from None
    return out


# --- 띄우고 기다리기 -------------------------------------------------------------------


@dataclass(frozen=True)
class Ending:
    """부모가 본 자식의 끝. 신호로 끝났으면 `exit_code`가 null이다."""

    pid: int
    exit_code: int | None
    signal: int | None
    timed_out: bool
    elapsed_s: float

    def to_record(self) -> dict:
        return {
            "exit_code": self.exit_code, "signal": self.signal, "timed_out": self.timed_out,
            "elapsed_s": self.elapsed_s,
        }  # fmt: skip


def launch(
    command: Sequence[str], timeout_s: float, *, log: Path, environ: Mapping[str, str]
) -> Ending:
    """명령을 띄우고 끝까지 기다린다. 시간 한도를 넘으면 그 PID를 끝낸다. 출력은 `log`로 간다."""
    log.parent.mkdir(parents=True, exist_ok=True)
    started, timed_out = time.monotonic(), False
    with open(log, "xb") as stream:
        process = subprocess.Popen(
            list(command), stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT,
            env=dict(environ),
        )  # fmt: skip
        try:
            code = process.wait(timeout_s)
        except subprocess.TimeoutExpired:
            timed_out = True
            process.kill()
            code = process.wait()
        except BaseException:  # 부모가 끝나는 중이다. 자식을 남기지 않는다
            process.kill()
            process.wait()
            raise
    return Ending(
        process.pid, None if code < 0 else code, -code if code < 0 else None, timed_out,
        round(time.monotonic() - started, 3),
    )  # fmt: skip


def _reason(ending: Ending, timeout_s: float) -> tuple[str, dict]:
    """part 없이 끝난 자식의 outcome과 까닭."""
    if ending.timed_out:
        return "timeout", {"kind": "timeout", "limit_s": timeout_s}
    if ending.signal is not None:
        return "error", {"kind": "signal", "signal": ending.signal}
    return "error", {"kind": "exit", "exit_code": ending.exit_code}


def run_child(
    out: Path, run: Mapping, child: Child, command: Sequence[str], timeout_s: float,
    environ: Mapping[str, str],
) -> tuple[str, Ending | None]:  # fmt: skip
    """자식 하나를 끝까지 돌리고 (outcome, 부모가 본 끝)을 돌려준다. part가 없으면 부모가 쓴다."""
    path = records.part_path(out, child.model, child.name)
    log = out / records.LOGS / child.model / f"{child.name}.log"
    try:
        ending = launch(command, timeout_s, log=log, environ=environ)
    except OSError as error:  # 띄우지도 못했다
        ending, outcome = None, "error"
        reason = {"kind": "exception", "name": type(error).__name__, "text": str(error)}
    else:
        outcome, reason = _reason(ending, timeout_s)
    try:
        found = records.read_json(path)
        records.check_part(found, child.model, child.name)
        return found["outcome"], ending
    except FileNotFoundError:
        part = records.make_part(
            run, child.model, child.name, outcome=outcome, reason=reason,
            elapsed_s=0.0 if ending is None else ending.elapsed_s,
        )  # fmt: skip
        records.write_json(path, part)
        return outcome, ending
    except (OSError, ValueError, ContractError):
        return "unreadable part", ending  # 합치기가 그 이름을 대고 멈춘다


Command = Callable[[Child], Sequence[str]]


def run_children(
    out: Path, run: Mapping, children: Sequence[Child], command: Command, timeout_s: float,
    environ: Mapping[str, str],
) -> dict[str, dict]:  # fmt: skip
    """차례대로 하나씩 돌린다. 모델 표지 → 자식의 이름 → 부모가 본 끝을 돌려준다."""
    endings: dict[str, dict] = {}
    for number, child in enumerate(children, start=1):
        outcome, ending = run_child(out, run, child, command(child), timeout_s, environ)
        seconds = "-" if ending is None else f"{ending.elapsed_s:.1f}"
        print(f"[{number}/{len(children)}] {child.model} {child.name} {outcome} {seconds} s",
              flush=True)  # fmt: skip
        if ending is not None:
            endings.setdefault(child.model, {})[child.name] = ending.to_record()
    return endings


# --- 전체 ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Options:
    device: str
    out: str | None = None
    model_dirs: tuple[Path, ...] = ()  # 있으면 리허설이다
    small: bool = False
    only: tuple[str, ...] | None = None
    child_timeout_s: float = 1800
    quick_timeout_s: float = 600


def child_environ(environ: Mapping[str, str], threads: int | None = None) -> dict[str, str]:
    """자식의 환경: 같은 코드를 쓰고, 코드 폴더에 바이트코드를 남기지 않는다."""
    paths = [str(SPIKE_ROOT), *filter(None, [environ.get("PYTHONPATH")])]
    made = {**environ, "PYTHONPATH": os.pathsep.join(paths), "PYTHONDONTWRITEBYTECODE": "1"}
    return made if threads is None else {**made, "OMP_NUM_THREADS": str(threads)}


def _measure_command(out: Path, options: Options, labels: Sequence[str]) -> Command:
    folders = dict(zip(labels, options.model_dirs, strict=False))

    def command(child: Child) -> list[str]:
        words = [sys.executable, "-m", "experiments.p0.spike", "measure", "--results", str(out),
                 "--model", child.model, "--child", child.name]  # fmt: skip
        if child.model in folders:
            words += ["--model-dir", str(folders[child.model])]
        return words

    return command


def _tell_quick(out: Path, run: Mapping, children: Sequence[Child]) -> bool:
    """quick.json을 쓰고 짧은 표를 찍는다. 여기서 실패해도 긴 단계는 돈다."""
    try:
        parts = report.read_parts(out, [(child.model, child.name) for child in children])
        record = report.quick_record(report.Results(run, parts, {}))
        records.write_json(out / records.QUICK_FILE, record)
        print(report.quick_text(record), flush=True)
    except Exception as error:
        print(f"no {records.QUICK_FILE}: {type(error).__name__}: {error}", file=sys.stderr)
        return False
    return True


def run_spike(options: Options, environ: Mapping[str, str] = os.environ) -> int:
    """시작 전의 확인에 걸리면 Refused다. 그 앞에는 아무것도 만들지 않는다."""
    out = results_folder(options.out, environ)
    if code_root() != SPIKE_ROOT:
        raise Refused("fcl and this script come from two code folders")
    models, tokenizer_dir = find_models(options.model_dirs)
    labels = [model["label"] for model in models]
    children = plan_children(labels, options.small, options.only)
    try:
        code = read_code_state()
        about = machine.read_machine(child_environ(environ))
    except (ContractError, OSError, ValueError, subprocess.SubprocessError) as error:
        raise Refused(f"the facts of this run cannot be read ({type(error).__name__})") from None

    run = {
        "schema_version": RUN_SCHEMA,
        "arguments": {
            "device": options.device,
            "rehearsal": bool(options.model_dirs),
            "small": options.small,
            "only": None if options.only is None else list(options.only),
            "child_timeout_s": options.child_timeout_s,
            "quick_timeout_s": options.quick_timeout_s,
        },
        "code": code,
        "machine": about,
        "models": models,
        "fixed": {"world seeds": list(worlds.world_seeds(options.small)), **FIXED},
        "children": {
            label: [child.name for child in children if child.model == label] for label in labels
        },
    }
    existed = out.exists()
    records.write_json(out / records.RUN_FILE, run)
    print(f"{len(children)} children; making the worlds", flush=True)
    try:
        prepared = worlds.prepare(tokenizer_dir, out, options.small)
    except worlds.DocMismatch as error:
        if existed:
            for name in (records.RUN_FILE, records.WORLDS_FILE):
                (out / name).unlink(missing_ok=True)
            shutil.rmtree(out / records.WORLDS_DIR, ignore_errors=True)
        else:
            shutil.rmtree(out, ignore_errors=True)
        raise Refused(str(error)) from None
    if not prepared:
        reason = records.read_json(out / records.WORLDS_FILE)["reason"]
        print(f"no worlds: {records.reason_text(reason)}", file=sys.stderr)
        return EXIT_ERROR

    command = _measure_command(out, options, labels)
    given = child_environ(environ, about["threads"])
    quick = [child for child in children if child.stage == QUICK]
    long = [child for child in children if child.stage != QUICK]
    endings = run_children(out, run, quick, command, options.quick_timeout_s, given)
    told = _tell_quick(out, run, quick) if quick else True
    for label, found in run_children(
        out, run, long, command, options.child_timeout_s, given
    ).items():
        endings.setdefault(label, {}).update(found)
    records.write_json(out / records.ENDINGS_FILE, endings)
    code = finish(out, out)
    return code if told else EXIT_ERROR


def finish(source: Path, out: Path) -> int:
    """`source`의 결과를 합쳐 `out`에 쓴다. 부모와 `report` 명령이 함께 쓴다."""
    try:
        results = report.read_results(source)
    except report.Mismatch as error:
        print(f"no tables: {error}", file=sys.stderr)
        return EXIT_ERROR
    report.write_files(results, out)
    return EXIT_ERROR if results.failed else EXIT_OK

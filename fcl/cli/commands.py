"""하위 명령의 구현. 낱 명령(FIFO의 길)과 `fcl script`(pipe의 길)가 같은 함수를 부른다.

함수마다 `(인자, Context) → 결과 레코드`다. 길의 차이는 `Context.link`에만 있다. 거부는 ContractError이고,
일의 일부가 이뤄진 뒤의 실패는 그때까지의 레코드를 실은 `CommandError`다. 출력과 종료 코드는 `main`과
`script`가 정한다.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import re
import secrets
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from fcl.bench.eval import places
from fcl.cli import world as worlds
from fcl.cli.run import SUSPENDED, UNFINISHED, Run, Settings, read_settings
from fcl.cli.transport import (
    Channel,
    Launch,
    Link,
    NoAnswerYet,
    NoSession,
    RuntimeGone,
    comm_dir,
    is_alive,
    is_held,
    one_shot,
    read_pids,
    runtime_environ,
)
from fcl.contracts import files, ledger, registry, scoring, vocab
from fcl.contracts.budget import Budget
from fcl.contracts.canon import parse_json, root_id, sha256_hex
from fcl.contracts.diagnostic import (
    DIAGNOSTIC_ARMS,
    DIAGNOSTIC_NAME,
    MAX_INPUT_BYTES,
    DiagnosticInput,
    check_selection,
    checked_path,
    decode_input,
    read_input,
)
from fcl.contracts.errors import (
    BAD_REQUEST,
    BUDGET_EXCEEDED,
    ERROR_CODES,
    FEED_NOT_CLOSED,
    INTERNAL,
    LEDGER_MISMATCH,
    REVISION_MISMATCH,
    STATE_MUTATED,
    UNSUPPORTED_OP,
    ContractError,
    FormatError,
)
from fcl.contracts.files import Question
from fcl.contracts.protocol import State
from fcl.runtime import manifest as records
from fcl.runtime.guard import ORACLE_DIR
from fcl.runtime.manifest import ManifestError
from fcl.runtime.paths import RESULTS_DIR_ENV, check_under_results, runs_dir
from fcl.runtime.recorder import METRICS_NAME
from fcl.runtime.source_ledger import SOURCE_LEDGER_NAME, SourceLedger

EVAL = (sys.executable, "-P", "-m", "fcl.bench.eval.main")
IDLE_TIMEOUT = 1800  # 초
RANDOM_INIT_REVISION = "0" * 40  # 프로토콜의 표지. 무작위 초기화 모델에는 revision이 없다
RANDOM_INIT_NOTE = "무작위 초기화 모델이다. 답과 점수는 근거가 아니다"
_STATUS_LIMIT = 5.0  # `session status`가 바쁜 runtime을 기다리는 시간(초)
_ENDING = (FEED_NOT_CLOSED, BUDGET_EXCEEDED, STATE_MUTATED)  # 뒤 문항도 같은 까닭으로 거부된다


class CommandError(ContractError):
    """일의 일부가 이뤄진 뒤의 실패. `data`는 그때까지의 결과다."""

    def __init__(self, code: str, message: str, data: dict):
        super().__init__(code, message)
        self.data = data


@dataclass(frozen=True)
class Context:
    link: Link
    environ: Mapping[str, str]
    argv: Sequence[str]  # 이 명령의 인자. 허용 목록에 있는 것이 run manifest에 남는다


# --- 공통 ----------------------------------------------------------------------------------------


def _state(options: argparse.Namespace, context: Context) -> Path:
    """상태 폴더. 결과 폴더가 정해져 있으면 곁의 통신 폴더도 그 아래여야 한다."""
    state = check_under_results(options.state, context.environ)
    if RESULTS_DIR_ENV in context.environ:
        check_under_results(comm_dir(state), context.environ)
    return state


@contextlib.contextmanager
def _live(state: Path, context: Context) -> Iterator[Channel]:
    """떠 있는 runtime. 없으면 그 run이 어떻게 끝났는지를 붙인 오류다."""
    with contextlib.ExitStack() as opened:
        try:
            channel = opened.enter_context(context.link.attach(state))
        except (NoSession, RuntimeGone) as error:
            if isinstance(error, NoSession) and is_held(comm_dir(state)):
                raise ContractError(BAD_REQUEST, _HELD) from None
            raise ContractError(error.code, error.message + _how_it_ended(state)) from None
        yield channel


@contextlib.contextmanager
def _attached(
    options: argparse.Namespace, context: Context
) -> Iterator[tuple[Channel, Settings, Path]]:
    """떠 있는 세션과 그것을 연 설정."""
    state = _state(options, context)
    with _live(state, context) as channel:
        settings = _settings_of(channel.call("status")["session"], state)
        if settings is None:
            raise ContractError(BAD_REQUEST, _CUT_OFF)
        yield channel, settings, state


_HELD = (
    "another process holds this state folder: a fcl script that runs its session, or a command that "
    "is opening one"
)
_CUT_OFF = (
    "the command that was opening this session was cut off before it finished; end the session with "
    "session stop and open it again"
)


def _settings_of(session: Mapping | None, state: Path) -> Settings | None:
    """status가 준 세션을 연 설정. 적힌 것이 없거나 다른 run의 것이면 None이다.

    설정은 세션이 열린 뒤에 적으므로, 그 앞에 강제로 끝난 `session start`는 runtime만 남긴다.
    """
    try:
        kept = read_settings(state)
    except FormatError:
        return None
    return kept if session is not None and session["run_id"] == kept.run_dir.name else None


def _how_it_ended(state: Path) -> str:
    try:
        run = read_settings(state).run
        found, reason = run.state()
    except ContractError:
        return ""
    more = {
        SUSPENDED: "suspended; session resume goes on with it",
        UNFINISHED: "unfinished: its runtime ended without closing it, and it cannot go on",
    }
    closed = f"closed as {found}" + (f": {reason}" if reason else "")
    return f" (the run {run.path.name} is {more.get(found, closed)})"


def _abandon(link: Link, state: Path, channel: Channel, *, wait: bool = True) -> None:
    """열지 못한 세션의 runtime을 끝낸다. 기다리지 않으면 보낸 shutdown이 하던 일 뒤에 처리된다."""
    with contextlib.suppress(ContractError):
        channel.call("shutdown", limit=None if wait else 1.0)
    if wait:
        link.end(state)


@contextlib.contextmanager
def _opening(link: Link, state: Path, launch: Launch) -> Iterator[Channel]:
    """새 runtime. 안에서 실패하면 끝낸다."""
    with link.launch(state, launch) as channel:
        try:
            yield channel
        except BaseException as error:
            _abandon(link, state, channel, wait=isinstance(error, Exception))
            raise


def _check_group(group: str, base: str, arm: str) -> None:
    """runtime을 띄우지 않고 거부할 수 있는 것."""
    registry.group_adapter_path(group)
    registry.check_arm(group, arm)
    _check_base(base)


def _check_base(base: str) -> None:
    if base.startswith("product:"):
        raise ContractError(UNSUPPORTED_OP, "a product base: P0-3부터")


def _flags(argv: Sequence[str]) -> dict:
    try:
        return records.select_flags(argv)
    except ManifestError as error:
        raise FormatError(str(error)) from None


def _model_dir(options: argparse.Namespace) -> str:
    found = os.path.abspath(options.model_dir)
    try:
        os.scandir(found).close()  # 파일을 여는 것은 runtime이다. 여기서는 폴더인지만 본다
    except OSError as error:
        raise FormatError(f"--model-dir cannot be opened ({type(error).__name__})") from None
    return found


def _check_places(*paths: str | os.PathLike) -> None:
    """runtime은 정답 폴더의 이름을 가진 폴더 아래의 파일을 열지 않는다. 띄우기 전에 알린다."""
    if any(ORACLE_DIR in (*Path(path).parts, *worlds.resolved(path).parts) for path in paths):
        raise FormatError(
            f"--state, the run folder and --model-dir cannot be under a folder named {ORACLE_DIR}: "
            "the runtime opens no file there"
        )


def _checkpoint(options: argparse.Namespace) -> dict:
    """요청에 더할 checkpoint의 경로. `..`와 link는 풀지 않는다: 받을 파일인지는 runtime이 본다."""
    if options.checkpoint is None:
        return {}
    return {"checkpoint": os.fspath(Path.cwd() / options.checkpoint)}


def _placement(options: argparse.Namespace) -> dict:
    found = {"device": options.device, "dtype": options.dtype, "served_w": options.served_w}
    return {name: value for name, value in found.items() if value is not None}


def _model_notes(model: Mapping) -> list[str]:
    random_init = model["revision"] in (None, RANDOM_INIT_REVISION)
    return [RANDOM_INIT_NOTE] if random_init else []


def _read_text(path: Path) -> str:
    try:
        text = worlds.refuse_sealed(path).read_bytes().decode("utf-8")
    except OSError as error:
        raise FormatError(f"{path.name} cannot be read ({type(error).__name__})") from None
    except UnicodeDecodeError:
        raise FormatError(f"{path.name} is not UTF-8") from None
    if not text.strip():
        raise FormatError(f"{path.name} is empty")
    return text


def _diagnostic_path(path: Path, run_dir: Path, state: Path) -> Path:
    """진단 전송은 일반 파일이며 run, state, world 폴더 밖에 둔다."""
    found = checked_path(path, outside=(run_dir, state))
    for parent in found.parents:
        if any(
            os.path.lexists(parent / marker)
            for marker in (files.WORLD_MANIFEST_NAME, SOURCE_LEDGER_NAME)
        ):
            raise FormatError("diagnostic input: the transport must be outside world and state folders")
    return found


def _read_diagnostic_input(
    path: Path, *, expected_sha256: str | None = None
) -> tuple[Path, DiagnosticInput]:
    """Symbolic link를 따르지 않고 일반 파일의 정확한 bytes를 검사한다."""
    found = checked_path(path)
    if expected_sha256 is not None:
        return found, read_input(found, expected_sha256)
    try:
        descriptor = os.open(found, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_INPUT_BYTES:
                raise FormatError("diagnostic input: invalid file type or size")
            data = stream.read(MAX_INPUT_BYTES + 1)
    except OSError as error:
        raise FormatError(f"diagnostic input cannot be read ({type(error).__name__})") from None
    digest = sha256_hex(data)
    if len(data) > MAX_INPUT_BYTES:
        raise FormatError("diagnostic input: invalid file type or size")
    return found, decode_input(data, digest)


def _check_diagnostic_binding(
    diagnostic: DiagnosticInput,
    *,
    arm: str,
    world_sha256: str | None,
    split_id: str | None,
    seal_manifest_sha256: str | None,
    world_seed: int | None,
    harness_seed: int,
    rendering: str | None,
    tiers: Sequence[tuple[str, int]],
) -> None:
    """Bind the validated projection to the exact world, request partition, and variant."""
    check_selection(arm, diagnostic.k, diagnostic.fill_tokens)
    asked = {
        "world_sha256": world_sha256,
        "split_id": split_id,
        "seal_manifest_sha256": seal_manifest_sha256,
        "world_seed": world_seed,
        "harness_seed": harness_seed,
        "rendering": rendering,
        "arm": arm,
    }
    if any(getattr(diagnostic, name) != value for name, value in asked.items()):
        raise FormatError("diagnostic input: the selection does not match the session")
    if tuple((cell.tier, cell.pieces) for cell in diagnostic.cells.values()) != tuple(tiers):
        raise FormatError("diagnostic input: the tiers do not match the session")
    if unready := [cell.tier for cell in diagnostic.cells.values() if cell.status != "ready"]:
        raise FormatError(f"diagnostic input: NOT RUN for {', '.join(unready)}")


def _diagnostic_flags(
    flags: Mapping[str, str | bool],
    arm: str,
    diagnostic: DiagnosticInput | None,
    *,
    add_missing: bool = True,
) -> dict:
    """Validate selector flags against the input and synthesize them for new runs."""
    found = dict(flags)
    if (arm in DIAGNOSTIC_ARMS) != (diagnostic is not None):
        raise FormatError("a diagnostic arm needs --diagnostic-input, and other arms do not take it")
    expected = {
        "--oracle-k": None if diagnostic is None or diagnostic.k is None else str(diagnostic.k),
        "--oracle-fill-tokens": (
            None if diagnostic is None or diagnostic.fill_tokens is None else str(diagnostic.fill_tokens)
        ),
    }
    for name, value in expected.items():
        requested = found.get(name)
        if value is None and requested is not None:
            raise FormatError(f"{name} does not match the diagnostic input")
        if value is not None and requested not in (None, value):
            raise FormatError(f"{name} does not match the diagnostic input")
        if value is not None and add_missing:
            found[name] = value
    return found


def _resume_diagnostic_transport(
    options: argparse.Namespace,
    *,
    manifest: Mapping,
    run_dir: Path,
    state: Path,
    stack: contextlib.ExitStack,
) -> tuple[Path | None, DiagnosticInput | None]:
    """Use an explicit matching file or stage the sealed run copy outside protected folders."""
    seal = manifest["execution"].get("diagnostic_input")
    given = getattr(options, "diagnostic_input", None)
    if seal is None:
        if given is not None:
            raise FormatError("this run has no diagnostic input")
        return None, None
    if given is not None:
        path = _diagnostic_path(given, run_dir, state)
        path, diagnostic = _read_diagnostic_input(path, expected_sha256=seal["sha256"])
    else:
        source = run_dir / DIAGNOSTIC_NAME
        _, diagnostic = _read_diagnostic_input(source, expected_sha256=seal["sha256"])
        temporary = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="fcl-diagnostic-")))
        path = temporary / "input.json"
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(diagnostic.data)
        path = _diagnostic_path(path, run_dir, state)
    return path, diagnostic


# --- models -------------------------------------------------------------------------------------


def models_check(options: argparse.Namespace, context: Context) -> dict:
    _check_base(options.base)
    _flags(context.argv)  # 형식이 틀린 값은 여기서 거부한다
    launch = Launch({"model_dir": _model_dir(options)}, runtime_environ(context.environ))
    with one_shot(launch) as channel:
        found = channel.call("models_check", {"base": options.base, **_placement(options)})
    return {**found, "notes": _model_notes(found["model"])}


# --- session ------------------------------------------------------------------------------------


def new_run_id(arm: str) -> str:
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    return f"{re.sub(r'[^a-z0-9-]', '-', arm)}-{stamp}-{secrets.token_hex(3)}"


def _budget(path: Path | None) -> dict:
    record = {} if path is None else parse_json(_read_text(path).encode())
    if not isinstance(record, dict):
        raise FormatError("--budget-file is one JSON object")
    return asdict(Budget.from_mapping(record))


def _world_plan(options: argparse.Namespace) -> tuple[worlds.World | None, tuple[worlds.Cell, ...]]:
    if options.world_dir is None:
        for name in ("rendering", "volume"):
            if getattr(options, name) is not None:
                raise FormatError(f"--{name} goes with --world-dir")
        return None, ()
    if options.rendering is None:
        raise FormatError("--world-dir needs --rendering")
    world = worlds.World(options.world_dir)
    return world, world.cells(options.rendering, options.volume)


def session_start(options: argparse.Namespace, context: Context) -> dict:
    link, environ = context.link, context.environ
    link.check(environ)
    _check_group(options.group, options.base, options.arm)
    if options.arm == "np0" and options.mode == "choice-pmi":
        raise ContractError(BAD_REQUEST, "np0 does not support choice-pmi")
    state = _state(options, context)
    runs = runs_dir(options.runs_dir, environ)
    run_id = new_run_id(options.arm) if options.run_id is None else options.run_id
    if not records.is_run_id(run_id):
        raise FormatError("--run-id has another form than a run id")
    run_dir = runs / run_id
    if records.may_exist(run_dir):
        raise FormatError(f"a run folder named {run_id} is already there")
    world, cells = _world_plan(options)
    # 세계 폴더의 적힌 자리와 푼 자리. runtime의 환경에서도 뺀다
    hidden = () if world is None else (world.path, worlds.resolved(world.path))
    if any(path.is_relative_to(folder) for path in (state, run_dir) for folder in hidden):
        raise FormatError("--state and the run folder are outside the world folder")
    diagnostic_path = getattr(options, "diagnostic_input", None)
    diagnostic = None
    if options.arm in DIAGNOSTIC_ARMS:
        if world is None or diagnostic_path is None:
            raise FormatError("a diagnostic arm needs --world-dir and --diagnostic-input")
        diagnostic_path = _diagnostic_path(diagnostic_path, run_dir, state)
        diagnostic_path, diagnostic = _read_diagnostic_input(diagnostic_path)
        _check_diagnostic_binding(
            diagnostic,
            arm=options.arm,
            world_sha256=world.sha256,
            split_id=world.manifest["split"],
            seal_manifest_sha256=(world.manifest["seal"] or {}).get("manifest_sha256"),
            world_seed=world.seed,
            harness_seed=options.harness_seed,
            rendering=options.rendering,
            tiers=tuple((cell.tier, cell.pieces) for cell in cells),
        )
    elif diagnostic_path is not None:
        raise FormatError("--diagnostic-input goes with an oracle arm")
    flags = _diagnostic_flags(_flags(context.argv), options.arm, diagnostic)
    config = {
        "model_dir": _model_dir(options),
        "on_shutdown": options.on_stop,
        "readout_mode": options.mode,
        "flags": flags,
        **(world.config(options.rendering, cells) if world else {}),
    }
    if diagnostic is not None:
        config["diagnostic_input"] = os.fspath(diagnostic_path)
        config["diagnostic_input_sha256"] = diagnostic.sha256
    _check_places(state, run_dir, config["model_dir"])
    payload = {
        "group": options.group,
        "base": options.base,
        "arm": options.arm,
        "state_dir": os.fspath(state),
        "run_dir": os.fspath(run_dir),
        "seeds": {
            **dict.fromkeys(("init_seed", "order_seed", "sample_seed")),
            "world_seed": world and world.seed,
            "harness_seed": options.harness_seed,
        },
        "budget": _budget(options.budget_file),
        **_checkpoint(options),
        **_placement(options),
    }
    settings = Settings(run_dir, config, options.idle_timeout)
    launch = Launch(config, runtime_environ(environ, hidden), options.idle_timeout)
    with _opening(link, state, launch) as channel:
        if len(_placement(options)) < 3:  # 생략한 자리는 runtime의 기본값이다
            asked = {"base": options.base, **_placement(options)}
            found = channel.call("models_check", asked)
            payload |= {name: found[name] for name in ("device", "dtype", "served_w")}
        opened = channel.call("session_start", payload)
        _check_sealed(Run(run_dir).manifest(), payload, config, opened["checkpoint_sha256"])
        settings.write(state)
    return {
        "run_id": opened["run_id"],
        "run_dir": os.fspath(run_dir),
        "state_dir": os.fspath(state),
        **{name: value for name, value in opened.items() if name != "run_id"},
        **_plan_record(settings, cells),
        "notes": [*_model_notes(opened["model"]), _STOP_NOTES[options.on_stop]],
    }


_STOP_NOTES = {
    "suspend": "session stop은 이 run을 중단한다: 저장하고 멈추며 DONE이 없고 session resume으로 "
    "잇는다. 판정용 채점에 쓸 run은 --on-stop close로 열거나 이어서 닫는다",
    "close": "session stop은 이 run을 닫는다: DONE을 쓰고, 닫은 run은 잇지 못한다",
}


def _plan_record(settings: Settings, cells: Sequence[worlds.Cell] = ()) -> dict:
    counts = {cell.tier: len(cell.item_ids) for cell in cells}
    return {
        "readout_mode": settings.config.get("readout_mode"),
        "rendering": settings.config.get("rendering"),
        "cells": [
            {"cell": tier, "pieces": pieces, **({"questions": counts[tier]} if counts else {})}
            for tier, pieces in settings.pieces.items()
        ],
        "on_stop": settings.config["on_shutdown"],
        "idle_timeout_s": settings.idle_timeout,
    }


def _check_sealed(
    manifest: Mapping, payload: Mapping, config: Mapping, checkpoint_sha256: str | None
) -> None:
    """run manifest에 봉인된 것이 명령이 요청한 것인가. checkpoint는 경로가 아니라 hash로 견준다."""
    model_id, _, revision = payload["base"].removeprefix("local:").partition("@")
    execution, data, model = manifest["execution"], manifest["data"], manifest["model"]
    asked_and_sealed = {
        "group": (payload["group"], execution["group"]),
        "arm": (payload["arm"], execution["arm"]),
        "base": (model_id, model["id"]),
        "revision": (_revision(revision or model["revision"]), _revision(model["revision"])),
        "rendering": (config.get("rendering"), data.get("rendering")),
        "cells": ([row["tier"] for row in config.get("tiers", [{"tier": "in"}])], data["tiers"]),
        "world": (config.get("world", {}).get("world_sha256"), data["world_sha256"]),
        "mode": (config["readout_mode"], execution.get("readout_mode")),
        "flags": (config["flags"], manifest["environment"]["flags"]),
        "checkpoint": (checkpoint_sha256, _sealed_checkpoint(manifest)),
        "diagnostic input": (
            config.get("diagnostic_input_sha256"),
            (execution.get("diagnostic_input") or {}).get("sha256"),
        ),
    }
    different = [name for name, (asked, sealed) in asked_and_sealed.items() if asked != sealed]
    if different:
        raise ContractError(
            LEDGER_MISMATCH, f"the run manifest has another {', '.join(different)} than asked for"
        )


def _sealed_checkpoint(manifest: Mapping) -> str | None:
    """봉인된 checkpoint의 sha256. 없으면 None이다."""
    return (manifest["execution"].get("checkpoint") or {}).get("sha256")


def _revision(text: str | None) -> str | None:
    """무작위 초기화의 표지 값은 manifest에서 null이다."""
    return None if text == RANDOM_INIT_REVISION else text


def session_resume(options: argparse.Namespace, context: Context) -> dict:
    link, environ = context.link, context.environ
    link.check(environ)
    state = _state(options, context)
    run_dir = check_under_results(options.run, environ)
    run = Run(run_dir)
    manifest = run.manifest()
    if options.base is not None:
        _check_same_base(options.base, manifest["model"])
    found, _ = run.state()
    if found == UNFINISHED:
        raise FormatError(
            f"the run {run_dir.name} is unfinished: its runtime is still up or ended without "
            "closing it, and it cannot go on"
        )
    if found != SUSPENDED:
        raise FormatError(f"the run {run_dir.name} is closed ({found}) and cannot go on")
    if options.checkpoint is None and _sealed_checkpoint(manifest) is not None:
        raise FormatError(
            f"the run {run_dir.name} was opened with a checkpoint, and no record says where it is: "
            "give the same bytes with --checkpoint"
        )
    kept = read_settings(state)
    if kept.run_dir.name != run_dir.name:
        raise FormatError(f"the session of this state folder is another run ({kept.run_dir.name})")
    config = {**kept.config, "model_dir": _model_dir(options)}
    config.pop("diagnostic_input", None)
    config.pop("diagnostic_input_sha256", None)
    _check_places(state, run_dir, config["model_dir"])
    if options.on_stop is not None:
        config["on_shutdown"] = options.on_stop
    timeout = kept.idle_timeout if options.idle_timeout is None else options.idle_timeout
    with contextlib.ExitStack() as stack:
        diagnostic_path, diagnostic = _resume_diagnostic_transport(
            options, manifest=manifest, run_dir=run_dir, state=state, stack=stack
        )
        if diagnostic is not None:
            config["diagnostic_input"] = os.fspath(diagnostic_path)
            config["diagnostic_input_sha256"] = diagnostic.sha256
        arm = manifest["execution"]["arm"]
        config["flags"] = _diagnostic_flags(
            config.get("flags", {}), arm, diagnostic, add_missing=False
        )
        payload = {**_payload_of(manifest, state, run_dir), **_checkpoint(options)}
        _check_sealed(manifest, payload, config, _sealed_checkpoint(manifest))
        settings = Settings(run_dir, config, timeout)
        with _opening(link, state, Launch(config, runtime_environ(environ), timeout)) as channel:
            opened = channel.call("session_start", payload)
            restored, failure = None, None
            try:
                restored = channel.call("restore")
            except ContractError as error:
                if error.code != BUDGET_EXCEEDED:
                    raise
                failure = error  # 복원은 됐다. 열어 두어 session stop으로 닫게 한다
            settings.write(state)
    data = {
        "run_id": opened["run_id"],
        "run_dir": os.fspath(run_dir),
        "state_dir": os.fspath(state),
        **{name: value for name, value in opened.items() if name != "run_id"},
        "restored": restored,
        "cell": run.tier(),
        **_plan_record(settings),
        "notes": [*_model_notes(opened["model"]), _STOP_NOTES[config["on_shutdown"]]],
    }
    if failure is not None:
        raise CommandError(
            BUDGET_EXCEEDED,
            f"{failure.message}. The run went over its budget before it was suspended: only session "
            "status and session stop work now (resume with --on-stop close to write DONE)",
            data,
        )
    data["notes"].insert(0, _REOPENED)
    return data


_REOPENED = (
    "복원은 투입을 다시 연다. 과제를 하던 run이면 experience close를 부른 뒤에 과제로 간다"
)


def _check_same_base(base: str, model: Mapping) -> None:
    _check_base(base)
    model_id, _, revision = base.removeprefix("local:").partition("@")
    same = model_id == model["id"] and (
        not revision or _revision(revision) == _revision(model["revision"])
    )
    if not base.startswith("local:") or not same:
        raise ContractError(REVISION_MISMATCH, "--base is not the base this run was sealed with")


def _payload_of(manifest: Mapping, state: Path, run_dir: Path) -> dict:
    """봉인한 manifest에서 다시 만든 session_start의 요청. checkpoint의 경로는 기록에 없어 들지 않는다."""
    execution, model = manifest["execution"], manifest["model"]
    revision = f"@{model['revision']}" if model["revision"] else ""
    return {
        "group": execution["group"],
        "base": f"local:{model['id']}{revision}",
        "arm": execution["arm"],
        "state_dir": os.fspath(state),
        "run_dir": os.fspath(run_dir),
        "device": execution["device"],
        "dtype": model["dtype"],
        "served_w": execution["harness"]["served_context_w"],
        "seeds": execution["seeds"],
        "budget": execution["session_budget"],
    }


def session_stop(options: argparse.Namespace, context: Context) -> dict:
    state, settings, failure = _state(options, context), None, None
    with _live(state, context) as channel:
        try:
            settings = _settings_of(channel.call("status")["session"], state)
        except RuntimeGone:
            settings = read_settings(state)
        try:
            channel.call("shutdown")
        except ContractError as error:  # 답은 오류여도 runtime은 끝난다
            failure = error
        context.link.end(state)
    if settings is None:
        raise ContractError(
            INTERNAL, "the session is ended. The command that opened it was cut off before it wrote "
            "where the run folder is, so how the run ended is not known here"
        )  # fmt: skip
    run = settings.run
    found, reason = run.state()
    data = {"run_id": run.path.name, "run_dir": os.fspath(run.path), "run_state": found}
    if found == SUSPENDED:
        data["notes"] = ["중단했다. DONE이 없고 session resume으로 잇는다. 판정용 채점은 "
                         "--on-stop close로 이어서 닫은 뒤에 한다"]  # fmt: skip
        return data
    data["done"] = {"status": found, "reason": reason} if found != UNFINISHED else None
    if found == "OK":
        data["notes"] = ["닫았다. DONE이 OK다"]
        return data
    if found == UNFINISHED:
        told = failure.message if failure else "no DONE and no suspend event"
        raise CommandError(INTERNAL, f"the run is unfinished ({told})", data)
    raise CommandError(LEDGER_MISMATCH, f"the run is closed as {found}: {reason}", data)


def session_status(options: argparse.Namespace, context: Context) -> dict:
    """바쁜 runtime을 오래 기다리지 않는다. 살아 있는 세션이 없어도 run의 상태를 알린다."""
    state = _state(options, context)
    answer, busy = None, False
    try:
        with context.link.attach(state, limit=_STATUS_LIMIT) as channel:
            answer = channel.call("status", limit=_STATUS_LIMIT)
    except NoAnswerYet:
        busy = True
    except NoSession:
        busy = is_held(comm_dir(state))
    except RuntimeGone:
        pass
    if answer is not None and _settings_of(answer["session"], state) is None:
        raise ContractError(BAD_REQUEST, _CUT_OFF)
    settings = read_settings(state)
    run = settings.run
    found, reason = run.state()
    pids = read_pids(comm_dir(state)) or {}
    data = {
        "run_id": run.path.name,
        "run_dir": os.fspath(run.path),
        "run_state": found,
        "reason": reason,
        "live": busy or answer is not None,
        "keeper_pid": pids["keeper"]["pid"] if is_alive(pids.get("keeper")) else None,
        "pid": pids["runtime"]["pid"] if is_alive(pids.get("runtime")) else None,
        "busy": busy,
        "cell": run.tier() if records.may_exist(run.path / records.MANIFEST_NAME) else None,
        **_plan_record(settings),
    }
    if answer is None:
        return data
    return {
        **data,
        "pid": answer["pid"],
        "session_state": answer["state"],
        **{name: answer["session"][name] for name in ("group", "arm", "pieces", "state_digest")},
    }


# --- experience ---------------------------------------------------------------------------------


def _session_state(channel: Channel) -> State:
    return State(channel.call("status")["state"])


def _is_closed(channel: Channel) -> bool:
    return _session_state(channel) is State.FEED_CLOSED


def _reopen(channel: Channel) -> dict:
    """투입이 닫혔으면 state를 바꾸는 요청에 붙이는 것."""
    return {"reopen": True} if _is_closed(channel) else {}


def _check_world(world: worlds.World, manifest: Mapping) -> None:
    if world.sha256 != manifest["data"]["world_sha256"]:
        raise FormatError("the file is of another world than the session")


def _next_cell(run: Run, tiers: Sequence[str], closed: bool) -> str:
    """투입이 갈 칸: 열려 있으면 지금 칸, 닫혔으면 다음 칸."""
    place = tiers.index(run.tier()) + closed
    if place == len(tiers):
        raise FormatError(f"the feed of the last cell {tiers[-1]} is closed")
    return tiers[place]


def experience_add(options: argparse.Namespace, context: Context) -> dict:
    if (options.file is None) == (options.session_file is None):
        raise FormatError("give one of --file and --session-file")
    if (options.file is not None) != (options.kind is not None):
        raise FormatError("--file and --kind come together")
    if options.cell is not None and options.session_file is None:
        raise FormatError("--cell goes with --session-file")
    with _attached(options, context) as (channel, settings, state):
        manifest = settings.run.manifest()
        has_world = "rendering" in manifest["data"]
        closed = _is_closed(channel)
        cell = None
        if options.file is not None:
            if has_world:
                raise FormatError(
                    "a session with a world takes the pieces of its stream only (--session-file)"
                )
            pieces = [{"kind": options.kind, "text": _read_text(options.file)}]
        else:
            cell, pieces = _stream_pieces(options, settings, manifest, state, closed)
        if not pieces:
            note = f"새 조각이 없다. experience close가 칸 {cell}의 투입을 닫는다"
            return {"cell": cell, "added": 0, "pieces": [], "notes": [note]}
        op, payload = worlds.feed_requests(pieces, reopen=closed)[0]
        found = channel.call(op, payload)
    rows = [
        {"piece_id": given.get("piece_id"), "root_id": row["root_id"], "trace": row["trace"]}
        for given, row in zip(pieces, found["pieces"], strict=True)
    ]
    return {
        "cell": cell,
        "added": len(rows),
        "pieces": rows,
        "state_size": found["state_size"],
        "notes": [_STILL_OPEN],
    }


_STILL_OPEN = "투입을 닫으려면 experience close를 부른다. 그 앞에는 과제가 거부된다"


def _stream_pieces(
    options: argparse.Namespace, settings: Settings, manifest: Mapping, state: Path, closed: bool
) -> tuple[str, list[dict]]:
    """stream 파일에서 이 칸까지의 새 조각."""
    place = worlds.world_of(options.session_file)
    rendering = place and worlds.rendering_of(place[1])
    if rendering is None:
        raise FormatError("--session-file is a stream file in the learner folder of a world")
    world, sealed = place[0], manifest["data"]
    if "rendering" in sealed:
        _check_world(world, manifest)
        if rendering != sealed["rendering"]:
            raise FormatError(f"this session is fed with the {sealed['rendering']} stream")
        cell = _next_cell(settings.run, sealed["tiers"], closed)
        if options.cell not in (None, cell):
            raise FormatError(
                f"the feed is at the cell {cell}, not {options.cell}: experience close moves on"
            )
        count = settings.pieces[cell]
    else:
        cell = options.cell or next(iter(vocab.TIERS))
        count = files.read_cuts(world.path / files.CUTS_FILE)[rendering][cell]["pieces"]
    received = SourceLedger(state, utc_now=str)  # 읽기만 한다
    fresh = [
        worlds.piece_record(piece, rendering)
        for piece in world.stream(rendering)[:count]
        if not received.is_known(root_id(piece.piece_id, piece.text))
    ]
    return cell, fresh


def experience_close(options: argparse.Namespace, context: Context) -> dict:
    with _attached(options, context) as (channel, settings, _):
        ((op, payload),) = worlds.feed_requests((), reopen=_is_closed(channel))
        found = channel.call(op, payload)
        return {"cell": settings.run.tier(), **found}


# --- 과제 ----------------------------------------------------------------------------------------


def _ask(channel: Channel, requests: Sequence[worlds.Request]) -> tuple[list, list]:
    """질문마다 요청 하나. 한 문항의 실패는 그 문항에 남고 다음 문항을 묻는다."""
    answers, failed = [], []
    for op, payload in requests:
        try:
            answers.append({"item_id": payload["item_id"], **channel.call(op, payload)})
        except RuntimeGone:
            raise
        except ContractError as error:
            failed.append(
                {"item_id": payload["item_id"], "code": error.code, "message": error.message}
            )
            if error.code in _ENDING:
                break
    return answers, failed


def _answered(data: dict, asked: int, failed: Sequence[Mapping]) -> dict:
    if not failed:
        return data
    first = failed[0]
    data["failed"] = list(failed)
    raise CommandError(
        first["code"],
        f"{len(failed)} of {asked} questions got no answer, {asked - len(data['answers']) - len(failed)}"
        f" were not asked: {first['item_id']}: {first['message']}",
        data,
    )


def _mode(manifest: Mapping) -> str:
    return manifest["execution"].get("readout_mode") or "gen"


def _read_questions(path: Path, mode: str) -> list[Question]:
    kind = worlds.question_kind(mode)
    try:
        place = worlds.refuse_sealed(path)
        try:
            return files.read_questions(place, kind)
        except FormatError as error:
            raise FormatError(
                f"--set is not a {kind} question file, which the mode {mode} of this session reads: "
                f"{error.message}"
            ) from None
    except OSError as error:
        raise FormatError(f"--set cannot be read ({type(error).__name__})") from None


def _questions(options: argparse.Namespace, run: Run, manifest: Mapping) -> tuple[str, list]:
    """물을 칸과 문항. 세계가 있으면 그 세계의 문항 파일에서 지금 칸의 것만이다."""
    questions, cell = _read_questions(options.set, _mode(manifest)), run.tier()
    if "rendering" not in manifest["data"]:
        if getattr(options, "cell", None) is not None:
            raise FormatError("--cell goes with a session that has a world")
        return cell, questions
    if getattr(options, "cell", None) not in (None, cell):
        raise FormatError(f"the session is at the cell {cell}, not {options.cell}")
    place = worlds.world_of(options.set)
    if place is None:
        raise FormatError("a session with a world asks the questions of its world only")
    _check_world(place[0], manifest)
    cuts = files.read_cuts(place[0].path / files.CUTS_FILE)
    asked = cuts[manifest["data"]["rendering"]][cell]["item_ids"]
    return cell, [question for question in questions if question.item_id in asked]


def task(options: argparse.Namespace, context: Context) -> dict:
    with _attached(options, context) as (channel, settings, _):
        manifest = settings.run.manifest()
        cell, questions = _questions(options, settings.run, manifest)
        if _session_state(channel) is State.FEED_OPEN:
            raise ContractError(FEED_NOT_CLOSED, "the task opens after experience close")
        mode = _mode(manifest)
        answers, failed = _ask(channel, worlds.ask_requests(questions, mode))
    data = {"cell": cell, "readout_mode": mode, "answers": answers}
    return _answered(data, len(questions), failed)


def ask(options: argparse.Namespace, context: Context) -> dict:
    if (options.question is None) == (options.set is None):
        raise FormatError("give one of --question and --set")
    if (options.set is None) != (options.item is None):
        raise FormatError("--set and --item come together")
    with _attached(options, context) as (channel, settings, _):
        manifest = settings.run.manifest()
        mode = _mode(manifest)
        if options.set is not None:
            if options.option:
                raise FormatError("--option goes with --question")
            cell, questions = _questions(options, settings.run, manifest)
            chosen = [found for found in questions if found.item_id == options.item]
            if not chosen:
                raise FormatError(f"--item is not a question of the cell {cell} in that file")
        else:
            if "rendering" in manifest["data"]:
                raise FormatError(
                    "a session with a world asks the questions of its world only (--set, --item)"
                )
            cell, chosen = settings.run.tier(), [_free_question(options, mode)]
        if options.probe:
            asked = {"questions": [question.to_record() for question in chosen], "mode": mode}
            answers = channel.call("fork_probe", asked)["answers"]
            return {"cell": cell, "readout_mode": mode, "answers": answers, "notes": [_PROBED]}
        answers, failed = _ask(channel, worlds.ask_requests(chosen, mode))
    if failed:  # 질문 하나다. 그 오류가 이 명령의 오류다
        raise ContractError(failed[0]["code"], failed[0]["message"])
    return {"cell": cell, "readout_mode": mode, "answers": answers}


_PROBED = (
    "state의 복사본에 물었다. 이 답은 예측 파일과 채점에 들지 않는다. 원시 출력과 비용의 기록은 run 폴더에 남는다"
)


def _free_question(options: argparse.Namespace, mode: str) -> Question:
    """글로 준 질문. 같은 질문은 같은 문항 id를 얻어 다시 물은 것으로 기록된다."""
    given = tuple(options.option or ())
    if mode == "gen" and given:
        raise FormatError("--option goes with the choice modes")
    if mode != "gen":
        hold = vocab.HOLD_ANSWER
        if len(given) != vocab.OPTION_COUNT - 1 or hold in given:
            raise FormatError(
                f"the mode {mode} needs {vocab.OPTION_COUNT - 1} options; '{hold}' is added as the "
                "last one"
            )
        given = (*given, hold)
    seen = "\n".join((options.question, *given))
    return Question(f"q-{sha256_hex(seen.encode())[:16]}", options.question, given or None)


# --- state --------------------------------------------------------------------------------------


def diff(options: argparse.Namespace, context: Context) -> dict:
    with _attached(options, context) as (channel, _, _):
        return channel.call("diff")


def _snapshot(options: argparse.Namespace) -> dict:
    return {} if options.snapshot is None else {"snapshot": options.snapshot}


def save(options: argparse.Namespace, context: Context) -> dict:
    with _attached(options, context) as (channel, _, _):
        return channel.call("save", _snapshot(options))


def restore(options: argparse.Namespace, context: Context) -> dict:
    with _attached(options, context) as (channel, settings, _):
        found = channel.call("restore", {**_snapshot(options), **_reopen(channel)})
        return {
            "cell": settings.run.tier(),
            **found,
            "notes": [_REOPENED, "저장한 뒤의 철회와 교체도 되돌아갔다"],
        }


_REBUILT = "투입이 다시 열렸다. 과제로 가려면 experience close를 부른다"


def source_retract(options: argparse.Namespace, context: Context) -> dict:
    with _attached(options, context) as (channel, _, _):
        payload = {"root_id": options.root, **_reopen(channel)}
        return {**channel.call("source_retract", payload), "notes": [_REBUILT]}


def source_replace(options: argparse.Namespace, context: Context) -> dict:
    text = _read_text(options.file)
    with _attached(options, context) as (channel, _, _):
        payload = {"root_id": options.root, "text": text, **_reopen(channel)}
        return {**channel.call("source_replace", payload), "notes": [_REBUILT]}


# --- Sleep과 store ---------------------------------------------------------------------------------


def _change(options: argparse.Namespace, context: Context, op: str, **payload) -> dict:
    """state를 바꾸는 요청 하나. 닫힌 투입을 다시 열었으면 그 말이 `notes`의 맨 앞에 온다."""
    with _attached(options, context) as (channel, _, _):
        again = _reopen(channel)
        found = channel.call(op, {**payload, **again})
        return {**found, "notes": [_REBUILT if again else _STILL_OPEN]}


def _look(options: argparse.Namespace, context: Context, **payload) -> dict:
    """store의 조회. state를 바꾸지 않으므로 투입을 다시 열지 않고, 그 뒤에 바로 과제를 물을 수 있다."""
    with _attached(options, context) as (channel, _, _):
        return channel.call("store", payload)


def sleep(options: argparse.Namespace, context: Context) -> dict:
    return _change(options, context, "sleep")


def store_ls(options: argparse.Namespace, context: Context) -> dict:
    return _look(options, context, action="ls")


def store_show(options: argparse.Namespace, context: Context) -> dict:
    return _look(options, context, action="show", item_id=options.item_id)


def store_offload(options: argparse.Namespace, context: Context) -> dict:
    return _change(options, context, "store", action="offload", item_id=options.item_id)


def store_load(options: argparse.Namespace, context: Context) -> dict:
    return _change(options, context, "store", action="load", item_id=options.item_id)


# --- 장부와 보고 -----------------------------------------------------------------------------------


@contextlib.contextmanager
def _still_run(options: argparse.Namespace, context: Context) -> Iterator[Run]:
    """기록을 읽는 동안 늘지 않는 run. 떠 있는 세션이면 잠금을 쥔다."""
    if options.run is not None:
        yield Run(check_under_results(options.run, context.environ))
        return
    state = _state(options, context)
    run = read_settings(state).run
    with contextlib.ExitStack() as held:
        with contextlib.suppress(NoSession, RuntimeGone):
            held.enter_context(context.link.attach(state))
        yield run


_COSTS = (
    "model_ops", "answer_requests", "tokens_in", "tokens_out", "context_max",
    "context_limit_ratio_max", "wall_ms",
)  # fmt: skip


def ledger_show(options: argparse.Namespace, context: Context) -> dict:
    with _still_run(options, context) as run:
        try:
            rows = ledger.parse_metrics((run.path / METRICS_NAME).read_bytes())
        except OSError as error:
            raise FormatError(f"{METRICS_NAME} cannot be read ({type(error).__name__})") from None
        found, _ = run.state()
        complete = run.done() is not None
    if not rows:
        return {"run_id": run.path.name, "run_state": found, "rows": [], "notes": ["장부가 비었다"]}
    names = vocab.SEGMENTS if options.segment is None else (options.segment,)
    rows, opened = (rows, []) if complete else _split_open(rows)
    whole = ledger.five_values(rows, complete=complete)
    cells = ledger.tier_values(rows, complete=complete)
    table = [
        {"cell": cell, "segment": name, **_costs(values["increment"][name])}
        for cell, values in cells.items()
        for name in names
        if values["increment"][name] is not None
    ]
    table += [
        {"cell": "(run)", "segment": name, **_costs(whole[name])}
        for name in names
        if whole[name] is not None
    ]
    table += [_open_costs(opened, name) for name in names if any(
        row["segment"] == name for row in opened
    )]  # fmt: skip
    return {
        "run_id": run.path.name,
        "run_state": found,
        "rows": table,
        "notes": ["칸의 줄은 그 칸에서 는 것이고 (run)은 닫힌 구간 전부다. (open)은 아직 열린 구간의 "
                  "지금까지이고 시간이 없다"],
    }  # fmt: skip


def _split_open(rows: Sequence[Mapping]) -> tuple[list, list]:
    """끝나지 않은 run의 장부를 닫힌 구간의 행과 열린 구간의 행으로 나눈다."""
    rows = ledger.check_metrics(rows, open_segments=True)
    closed = {
        (row["clock_id"], row["segment_seq"]) for row in rows if row["row_type"] == "segment"
    }
    parts: tuple[list, list] = ([], [])
    for row in rows:
        parts[(row["clock_id"], row["segment_seq"]) not in closed].append(row)
    return parts


def _open_costs(rows: Sequence[Mapping], name: str) -> dict:
    calls = [
        row for row in rows
        if row["segment"] == name and row["row_type"] == "call"
        and row["call_kind"] in ledger.MODEL_OP_KINDS
    ]  # fmt: skip
    return {
        "cell": "(open)",
        "segment": name,
        **dict.fromkeys(_COSTS),
        "model_ops": len(calls),
        "tokens_in": sum(row["tokens_in_logical"] for row in calls),
        "tokens_out": sum(row["tokens_out"] for row in calls),
        "context_max": max(
            (length for row in calls for length in ledger.call_context_lengths(row)),
            default=None,
        ),
    }


def _costs(values: Mapping) -> dict:
    return {name: values[name] for name in _COSTS}


_EVAL_ERROR = re.compile(r"^fcl-eval: ([A-Z_]+): (.*)$", re.MULTILINE)


def _evaluate(arguments: Sequence, context: Context) -> int:
    """`fcl-eval`을 다른 프로세스로 부른다. 정답 폴더를 여는 것은 그 프로세스뿐이다."""
    done = subprocess.run(
        [*EVAL, *map(os.fspath, arguments)], env=dict(context.environ), capture_output=True,
        text=True, stdin=subprocess.DEVNULL,
    )  # fmt: skip
    told = _EVAL_ERROR.findall(done.stderr)
    if not told and done.returncode in (scoring.EXIT_SCORED, scoring.EXIT_INVALID_RUN):
        return done.returncode  # INVALID의 까닭은 결과 파일에 있다
    lines = done.stderr.strip().splitlines()
    code, message = told[-1] if told else (INTERNAL, lines[-1] if lines else "no message")
    if code not in ERROR_CODES:
        code = INTERNAL
    raise ContractError(code, f"fcl-eval {arguments[0]}: {message}")


def report(options: argparse.Namespace, context: Context) -> dict:
    with _still_run(options, context) as run:
        manifest, run_dir = run.manifest(), run.path
        out = options.out_dir or run_dir.with_name(f"{run_dir.name}.report")
        out = places.output_dir(out, "--out-dir", context.environ, runs=[run_dir])
        if "rendering" not in manifest["data"]:
            raise FormatError("a run without a world has no gold answers to score with")
        found, _ = run.state()
        interim = run.done() is None
        if not interim:
            places.check_report_files(out)  # 채점 파일을 쓰기 앞에 본다. 폴더는 쓰는 쪽이 만든다
        own = ("--run-dir", run_dir, "--oracle-dir", os.path.abspath(options.oracle_dir))
        diagnostic = manifest["execution"]["arm"] in DIAGNOSTIC_ARMS
        compact = manifest["execution"]["arm"] == "ctx-compact"
        np0 = manifest["execution"]["arm"] == "np0"
        needs_tokenizer = diagnostic or compact or np0
        tokenizer = getattr(options, "tokenizer", None)
        if needs_tokenizer and tokenizer is None:
            tokenizer = context.environ.get("FCL_EVAL_TOKENIZER")
        if needs_tokenizer and tokenizer is None:
            raise FormatError("this run needs --tokenizer or FCL_EVAL_TOKENIZER")
        proof = () if tokenizer is None else ("--tokenizer", tokenizer)
        if (seal_file := getattr(options, "seal_file", None)) is not None:
            proof += ("--seal-file", seal_file)
        if (expected_seal := getattr(options, "expected_seal", None)) is not None:
            proof += ("--expected-seal", expected_seal)
        mode = manifest["execution"].get("readout_mode")
        if mode is None:
            raise FormatError("the run manifest has no readout mode")
        result = out / "interim.json" if interim else run_dir / scoring.RESULT_FILE
        more = ("--interim", "--out", result) if interim else ()
        code = _evaluate(("score", *own, "--mode", mode, *proof, *more), context)
        if not interim:
            diagnostics = (
                ("--oracle-dir", os.path.abspath(options.oracle_dir), *proof)
                if needs_tokenizer else ()
            )
            code = max(
                code, _evaluate(("report", "--run-dir", run_dir, "--out-dir", out, *diagnostics), context)
            )
    scored = scoring.read_result(result)
    data = {
        "run_id": run_dir.name,
        "run_state": found,
        "interim": interim,
        "status": scored["status"],
        "grade": scored["grade"],
        "ledger_match": scored["ledger_match"],
        "invalid_reasons": scored["invalid_reasons"],
        "scores": [
            {"cell": cell, "type": name, **{k: values[k] for k in ("n", "scored", "correct")}}
            for cell, summary in scored["tiers"].items()
            for name, values in summary["by_type"].items()
            if values["n"]
        ],
        "out_dir": os.fspath(out),
        "notes": [
            *_model_notes(manifest["model"]),
            "판정 전이다. 이 숫자만으로 결과를 주장하지 않는다",
            *(["닫지 않은 run의 중간 보고다. 문항을 모두 물은 칸만 있고 장부는 대조하지 않았다"]
              if interim else []),
        ],
    }  # fmt: skip
    if code == scoring.EXIT_INVALID_RUN:
        reasons = "; ".join(scored["invalid_reasons"]) or "the ledger does not match"
        raise CommandError(LEDGER_MISMATCH, f"the run is INVALID: {reasons}", data)
    return data

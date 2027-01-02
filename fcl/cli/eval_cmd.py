"""`fcl eval`: 세계 하나와 arm 여럿의 묶음 실행(docs/18 §2.1 ②~⑤).

(세계, arm, 렌더링)마다 run 하나다. 한 run이 채점되어 장부에 붙은 뒤에 다음 run을 시작한다. runtime은 이
프로세스의 자식이고 pipe로만 말하며 늘 닫는다(on_shutdown close). 채점, 장부, 보고서는 `fcl-eval`을 다른
프로세스로 부른다. 정답 폴더와 봉인 파일은 그 프로세스에만 넘긴다.

**차례.** 거부할 것을 모두 본다(인자, 봉인, 세계, 장부의 사슬) → run마다 세션, 칸마다의 투입과 과제, `DONE`,
옮긴 기록(`carried.jsonl`), 채점, 장부의 줄 → 보고서 하나. 세션을 연 응답의 능력에 `sleep`이 있으면 새 조각이 있는
칸마다 투입을 닫기 앞에 한 번 잔다. arm의 이름은 보지 않는다. run id는 세션을 열기 앞에 정해지므로 능력이 들지 않는다.

**자리.** run 폴더들의 폴더에 `ledger.tsv`, `<run id>/`, `<run id>.state`(상태 폴더)와 그 통신 폴더,
`eval-<hash>.report/`가 생긴다. run id에는 점이 없어 곁의 폴더와 섞이지 않는다. `--out-dir`은 어느 세계 폴더나
run 폴더의 안도, 이 요청이 만들 run 폴더의 이름 안도 아니어야 한다.

**run id**는 요청(`_request`의 항목 전부)에서 정해진다. 세계의 것은 내용의 hash, 분할, 봉인의 hash, 생성기의
판, 기준 tokenizer의 hash, seed가 모두 든다: 내용이 같아도 하나라도 다르면 다른 run이다. 코드의 commit과 모델
파일의 hash는 들지 않는다. checkpoint를 주면 경로가 아니라 그 bytes의 sha256이 들고, 주지 않으면 그 자리가 없어
이름이 앞과 같다. 코드를 고친 뒤에 새로 재려면 다른 `--runs-dir`을 준다. 세계의 항목이 내용의 hash와
seed뿐이던 때의 폴더에서 다시 부르면 이름이 모두 달라 처음부터 돈다. 앞의 run 폴더와 줄은 그대로 남는다.

**다시 부르기.** 이미 있는 run 폴더는 다음 가운데 하나다(`_Batch.one`).

| 있는 것 | 하는 일 |
|---|---|
| `DONE`, 결과, 장부의 줄 | 셋과 run 폴더의 기록이 서로 맞으면 건너뛴다. 어긋나면 거부한다 |
| `DONE`만, 또는 줄 없는 결과 | 다시 돌리지 않고 채점해 줄을 붙인다. 옮긴 기록이 없으면 먼저 쓴다 |
| 다른 프로세스가 돌고 있는 run, 중단된 run | 「시작 실패」에 적고 건드리지 않는다 |
| `DONE`은 없는데 장부에 채점한 줄(OK, INVALID)이 있다 | 「시작 실패」에 적고 다시 돌리지 않는다 |
| 봉인을 확인할 수 없는 manifest | 「시작 실패」에 적고 번호를 붙인 새 run id로 돈다 |
| 봉인된 manifest만(runtime이 죽었다) | FAILED 줄을 한 번 붙이고 번호를 붙인 새 run id로 돈다 |
| manifest가 없다 | 그 run id로 시작한다 |

`DONE`이 없는 run은 위의 차례로 가른다. manifest가 이 요청의 것이 아닌 run은 `DONE`이 있든 없든 거부하고
(LEDGER_MISMATCH) 줄도 붙이지 않고 그 요청을 다시 돌지 않는다: 이름이 같은 다른 run의 자리다. 도는 run인지는
통신 폴더, 상태 폴더, run 폴더의 잠금으로 안다(`_is_going_on`). run 폴더의 것은 다른 상태 폴더로 도는 run도
알려 준다. 잠금은 같은 host의 프로세스 사이에서만 뜻이 있다.

**오류로 끝난 요청.** 이어 묻지 않는다. 예산을 넘긴 run은 닫는다: 장부가 온전하므로 채점이 INVALID로 적는다.
다른 오류면 닫지 않고 runtime을 끝내며, 그 run은 FAILED다.

**끝의 종료 코드.** 0인 것은 이 요청의 run이 모두 온전하고 보고서가 나왔을 때뿐이다. INVALID인 run이나 어긋난
기록이 하나라도 있으면 3, 그렇지 않고 끝까지 돌지 못했거나 시작하지 못한 run이나 나오지 못한 보고서가 있으면
1이다. 2는 아무것도 돌리기 앞의 거부다. 새 run이 대신한 앞의 FAILED run은 `replaced`에 보이고 종료 코드에는
들지 않는다.
"""

from __future__ import annotations

import argparse
import os
import re
import tempfile
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from fcl.bench.arms import ctx_compact
from fcl.bench.arms.carry import CARRIED_FILE, CarryPlan, Cell, plan_carry, write_carried
from fcl.bench.eval import places
from fcl.bench.eval.integrity import is_bm25_arm, open_run
from fcl.bench.eval.score import (
    SCORE_META_FILE,
    MissingDoneHash,
    ScoringFilesFormatError,
    _load_tokenizer,
    check_ledger_inputs,
    check_ledger_line,
    check_scored_with_done,
    read_meta,
)
from fcl.cli import commands, output, parser
from fcl.cli import world as worlds
from fcl.cli.commands import CommandError, Context
from fcl.cli.run import Run
from fcl.cli.transport import Channel, Launch, PipeLink, comm_dir, is_held, one_shot, runtime_environ
from fcl.contracts import ledger, registry, scoring, vocab
from fcl.contracts.canon import hash_obj, sha256_file
from fcl.contracts.diagnostic import (
    DIAGNOSTIC_ARMS, FILL_VALUES, K_VALUES, DiagnosticInput, read_input,
)
from fcl.contracts.errors import (
    BAD_REQUEST,
    BUDGET_EXCEEDED,
    INTERNAL,
    LEDGER_MISMATCH,
    UNSUPPORTED_OP,
    ContractError,
    FormatError,
    SealError,
)
from fcl.contracts.seal import verify_seal
from fcl.runtime import manifest as records
from fcl.runtime.args import StrictParser
from fcl.runtime.paths import DEFAULT_RUNS_DIR, RESULTS_DIR_ENV, check_under_results, runs_dir
from fcl.runtime.recorder import is_running

NAME = "eval"
HELP = "묶음 실행: (세계, arm, 렌더링)마다 run 하나를 돌고 채점해 장부와 한 보고서로 묶는다"
STATE_SUFFIX = ".state"
SUSPENDED_RUN = "중단된 run"
UNSEALED_RUN = "봉인을 확인할 수 없는 run"
LIVE_RUN = "다른 프로세스가 돌고 있는 run"
UNMARKED_RUN = "채점된 run의 DONE이 없다"
# 이 run을 띄운 명령이 죽으면 runtime은 하던 연산을 마치고 스스로 끝난다. 그때까지 기다리는 시간(초)
_ORPHAN_LIMIT = 30.0
LEDGER_FILE = "ledger.tsv"


def __getattr__(name: str):
    """Preserve the legacy oracle_input attribute without importing it on CLI startup."""
    if name == "oracle_input":
        from fcl.bench.eval import oracle_input

        return oracle_input
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def add_arguments(own: argparse.ArgumentParser) -> None:
    own.add_argument("--suite", required=True, choices=("tr1b",), help="묶음의 이름")
    own.add_argument("--layer", required=True, choices=("S", "R"), help="지금은 S. R은 P0-3부터")
    own.add_argument("--phase", default=ledger.DEFAULT_PHASE, help="원장 분류. 기본값 P0")
    own.add_argument("--worlds", required=True, choices=("dev", "sealed"),
                     help="세계의 분할. --world-dir의 것과 같아야 한다")  # fmt: skip
    own.add_argument("--world-dir", required=True, type=Path, help="세계 폴더")
    own.add_argument("--seal-file", type=Path, help="sealed 세계의 봉인 파일")
    own.add_argument("--expected-seal", metavar="SHA256", help="봉인 파일의 기대 hash")
    own.add_argument("--group", default="transformer", help="군. 기본값은 transformer이고 가용성은 등록표에서 정한다")
    own.add_argument("--arms", required=True, help="arm을 쉼표로 이은 것")
    own.add_argument("--oracle-k", help="oracle-ctx+k의 k 값. 쉼표로 이을 수 있다")
    own.add_argument("--oracle-fill-tokens", help="oracle-ctx-fill의 목표 길이. 쉼표로 이을 수 있다")
    own.add_argument("--rendering", help="렌더링을 쉼표로 이은 것(obs,doc). 생략하면 둘 다")
    own.add_argument("--volume",
                     help="돌 칸을 쉼표로 이은 것(in,near,over2). 생략하면 셋 전부. 문항이 없는 칸은 뺀다")  # fmt: skip
    own.add_argument("--task-types",
                     help=f"다섯을 모두 적은 것만 받는다: {','.join(vocab.TASK_TYPES)}")  # fmt: skip
    own.add_argument("--mode", choices=vocab.READOUT_MODES, default="gen", help="읽기 방식. 기본값 gen")
    parser._model(own)
    parser._checkpoint(own, "생략하면 없이 돈다")
    own.add_argument("--runs-dir", type=Path,
                     help=f"run 폴더들과 {LEDGER_FILE}을 둘 폴더. 기본값은 {DEFAULT_RUNS_DIR}이고 "
                     f"{RESULTS_DIR_ENV}이 있으면 그 아래의 runs다")  # fmt: skip
    own.add_argument("--out-dir", type=Path, help="보고서를 쓸 폴더. 기본값은 run 폴더들 곁의 eval-<hash>.report")
    own.add_argument(
        "--tokenizer", type=Path,
        help="oracle, RAG 질문 대조와 보고서 검증에 쓸 model-dir tokenizer.json",
    )
    own.add_argument("--budget-file", type=Path,
                     help=f"run마다의 상한 {', '.join(vocab.BUDGET_KEYS)}의 JSON. 없는 항목은 상한이 없다")  # fmt: skip
    own.add_argument("--harness-seed", type=int, default=0, help="기본값 0")
    own.add_argument("--json", action="store_true", help="결과를 JSON 한 덩어리로 낸다")


# --- 계획: 무엇을 만들기 전에 거부할 것 -----------------------------------------------------------------


@dataclass(frozen=True)
class Job:
    """(세계, arm, 렌더링) 하나의 요청."""

    name: str  # 번호 없는 run id
    arm: str
    rendering: str
    cells: tuple[worlds.Cell, ...]
    revision: str | None  # 요청의 revision. 생략한 것은 고정 표의 것이고 무작위 초기화면 null이다
    config: Mapping  # 실행 설정
    payload: Mapping  # session_start의 요청에서 두 폴더를 뺀 것
    checkpoint_sha256: str | None = None
    diagnostic: DiagnosticInput | None = None
    variant: tuple[str, str] | None = None


@dataclass(frozen=True)
class Attempt:
    """그 요청의 run 하나. 둘째부터 이름에 번호가 붙는다."""

    job: Job
    runs: Path
    number: int = 1

    @property
    def run_id(self) -> str:
        return self.job.name + (f"-{self.number}" if self.number > 1 else "")

    @property
    def folder(self) -> Path:
        return self.runs / self.run_id

    @property
    def state(self) -> Path:
        return self.runs / (self.run_id + STATE_SUFFIX)

    @property
    def payload(self) -> dict:
        return {
            **self.job.payload,
            "state_dir": os.fspath(self.state),
            "run_dir": os.fspath(self.folder),
        }


@dataclass(frozen=True)
class Plan:
    world: worlds.World
    seal: tuple  # fcl-eval에 넘길 봉인 인자
    mode: str
    phase: str
    runs: Path
    out: Path
    jobs: tuple[Job, ...]
    environ: Mapping[str, str]  # runtime의 환경
    tokenizer: Path | None = None

    @property
    def ledger(self) -> Path:
        return self.runs / LEDGER_FILE

    @cached_property
    def streams(self) -> dict[str, list]:
        return {name: self.world.stream(name) for name in {job.rendering for job in self.jobs}}


def _names(text: str | None, known: Sequence[str], option: str) -> tuple[str, ...]:
    """쉼표로 이은 이름. 생략하면 전부다."""
    if text is None:
        return tuple(known)
    names = text.split(",")
    if len(set(names)) != len(names) or not set(names) <= set(known):
        raise FormatError(f"{option}: each of {', '.join(known)} at most once")
    return tuple(names)


def _variant_values(text: str | None, known: Sequence[int], option: str) -> tuple[str, ...] | None:
    """쉼표로 이은 변형값. 각 값은 정본 표기 그대로 기록한다."""
    if text is None:
        return None
    values = text.split(",")
    allowed = {str(value) for value in known}
    if len(set(values)) != len(values) or any(value not in allowed for value in values):
        raise FormatError(f"{option}: each of {', '.join(sorted(allowed, key=int))} at most once")
    return tuple(values)


def _batch_flags(argv: Sequence[str]) -> dict:
    """여러 변형을 받는 batch 옵션을 빼고 나머지 설정 flag만 정본화한다."""
    filtered, index = [], 0
    variant_options = ("--oracle-k", "--oracle-fill-tokens")
    while index < len(argv):
        token = argv[index]
        matched = next((name for name in variant_options if token == name or token.startswith(name + "=")), None)
        if matched is not None:
            index += 1 if "=" in token else 2
            continue
        filtered.append(token)
        index += 1
    return commands._flags(filtered)


def _export_diagnostic(
    world: worlds.World, seal: tuple, rendering: str, tiers: Sequence[str], arm: str,
    variant: tuple[str, str] | None, tokenizer: Path, tokenizer_sha256: str,
    harness_seed: int, context: Context,
) -> DiagnosticInput:
    """정답 프로세스가 내보낸 bytes를 임시 자리에서 읽고 검증한다."""
    with tempfile.TemporaryDirectory(prefix="fcl-export-") as temporary:
        out = Path(temporary) / "diagnostic.json"
        arguments = [
            "oracle-export", "--oracle-dir", world.path / "oracle", "--split", world.manifest["split"],
            "--expected-world", world.sha256, "--tokenizer", tokenizer,
            "--expected-tokenizer", tokenizer_sha256, "--rendering", rendering,
            "--volume", ",".join(tiers), "--arm", arm, "--harness-seed", str(harness_seed),
            "--out", out, *seal,
        ]
        if variant is not None:
            name, value = variant
            arguments.extend(("--k" if name == "--oracle-k" else "--fill-tokens", value))
        environ = dict(context.environ)
        environ.pop(RESULTS_DIR_ENV, None)
        export_context = Context(context.link, environ, context.argv)
        commands._evaluate(arguments, export_context)
        return read_input(out, sha256_file(out))


def _open_world(options: argparse.Namespace) -> tuple[worlds.World, tuple]:
    """세계와, 채점에 넘길 봉인 인자. 봉인을 확인하기 전에는 세계 폴더의 파일을 하나도 열지 않는다."""
    seal, passed = None, ()
    if options.worlds == "sealed":
        if options.seal_file is None or options.expected_seal is None:
            raise SealError("--worlds sealed needs --seal-file and --expected-seal")
        place = worlds.resolved(options.seal_file)
        seal = verify_seal(place, options.expected_seal)
        passed = ("--seal-file", place, "--expected-seal", options.expected_seal)
    elif options.seal_file is not None or options.expected_seal is not None:
        raise FormatError("--seal-file and --expected-seal go with --worlds sealed")
    root = worlds.resolved(options.world_dir)
    manifest = worlds._openable_manifest(root, seal)
    if (split := manifest["split"]) != options.worlds:
        raise FormatError(f"--world-dir is of the split {split}, not {options.worlds}")
    world = worlds.World(root, seal=seal)
    return world, passed


def _revision(base: str) -> str | None:
    """기반의 revision: 준 것, 생략했으면 고정한 것. 무작위 초기화 모델에는 없다(null)."""
    model_id, _, given = base.removeprefix("local:").partition("@")
    if not given:
        from fcl.runtime.backend.loader import PINNED_MODELS  # torch를 올린다

        pinned = PINNED_MODELS.get(model_id)
        given = pinned and pinned.revision
    return commands._revision(given or None)


def _request(
    job: Mapping, config: Mapping, revision: str | None, checkpoint_sha256: str | None = None
) -> dict:
    """run id가 되는 것. 하나라도 다르면 다른 run이다. checkpoint의 key는 주었을 때만 있다."""
    learned = {} if checkpoint_sha256 is None else {"checkpoint_sha256": checkpoint_sha256}
    if diagnostic := config.get("diagnostic_input_sha256"):
        learned["diagnostic_input_sha256"] = diagnostic
    variant = {
        name: config.get("flags", {})[name]
        for name in ("--oracle-k", "--oracle-fill-tokens")
        if name in config.get("flags", {})
    }
    if variant:
        learned["oracle_variant"] = variant
    return {
        **learned,
        "world": config["world"],
        "group": job["group"],
        "arm": job["arm"],
        "rendering": config["rendering"],
        "model": job["base"].removeprefix("local:").partition("@")[0],
        "revision": revision,
        "tiers": [row["tier"] for row in config["tiers"]],
        "readout_mode": config["readout_mode"],
        **{name: job[name] for name in ("seeds", "budget", "device", "dtype", "served_w")},
    }


def _refuse_new_runs(path: Path, runs: Path, jobs: Sequence[Job]) -> None:
    """이 요청이 만들 run 폴더의 이름(번호가 붙은 것도)이거나 그 안이면 거부한다. 아직 없어 표지가 없다."""
    names = re.compile(f"(?:{'|'.join(re.escape(job.name) for job in jobs)})(?:-[1-9][0-9]*)?")
    for folder in places.and_above(path):
        if names.fullmatch(folder.name) and places.resolved(folder.parent) == runs:
            raise FormatError("--out-dir is outside the run folders this request makes")


def _refuse_report_overlap(path: Path, diagnostic_paths: Sequence[Path]) -> None:
    """보고서 파일이 진단 입력 cache의 자리를 차지하지 않게 한다."""
    for diagnostic in diagnostic_paths:
        report_files = tuple(
            place / name
            for place in (Path(os.path.abspath(path)), places.resolved(path))
            for name in places.REPORT_FILES
        )
        diagnostic_places = (Path(os.path.abspath(diagnostic)), places.resolved(diagnostic))
        if any(
            report.is_relative_to(source) or source.is_relative_to(report)
            for report in report_files for source in diagnostic_places
        ):
            raise FormatError("--out-dir overlaps a diagnostic input")


def _plan(options: argparse.Namespace, context: Context) -> Plan:
    ledger.check_phase(options.phase)
    registry.group_adapter_path(options.group)
    commands._check_base(options.base)
    if options.layer != "S":
        raise ContractError(UNSUPPORTED_OP, f"--layer {options.layer}: P0-3부터")
    arms = options.arms.split(",")
    for arm in arms:
        commands._check_group(options.group, options.base, arm)
    if len(set(arms)) != len(arms):
        raise FormatError("--arms: each arm at most once")
    if "np0" in arms and options.mode == "choice-pmi":
        raise ContractError(BAD_REQUEST, "np0 does not support choice-pmi")
    k_values = _variant_values(options.oracle_k, K_VALUES, "--oracle-k")
    fill_values = _variant_values(options.oracle_fill_tokens, FILL_VALUES, "--oracle-fill-tokens")
    has_k, has_fill = "oracle-ctx+k" in arms, "oracle-ctx-fill" in arms
    if has_k != (k_values is not None):
        raise FormatError("--oracle-k is required only with oracle-ctx+k")
    if has_fill != (fill_values is not None):
        raise FormatError("--oracle-fill-tokens is required only with oracle-ctx-fill")
    flags = _batch_flags(context.argv)
    if set(_names(options.task_types, tuple(vocab.TASK_TYPES), "--task-types")) != set(vocab.TASK_TYPES):
        raise FormatError(f"--task-types names all of {', '.join(vocab.TASK_TYPES)}, or is left out")
    renderings = _names(options.rendering, tuple(vocab.RENDERINGS), "--rendering")
    runs = runs_dir(options.runs_dir, context.environ)
    model_dir, budget = commands._model_dir(options), commands._budget(options.budget_file)

    world, seal = _open_world(options)
    cells = {rendering: world.cells(rendering, options.volume) for rendering in renderings}
    # 적힌 자리와 푼 자리 모두 runtime의 환경에서 뺀다
    hidden = (Path(os.path.abspath(options.world_dir)), world.path)
    # 다 돌고 난 뒤에 `fcl-eval report`가 거부할 자리는 여기서 거부한다
    out = None if options.out_dir is None else places.report_dir(options.out_dir, context.environ)
    for path in (runs, worlds.resolved(model_dir), *([out] if out else [])):
        if path.is_relative_to(world.path):
            raise FormatError("--runs-dir, --out-dir and --model-dir are outside the world folder")
    commands._check_places(runs, model_dir)
    environ = runtime_environ(context.environ, hidden)
    if records.may_exist(runs / LEDGER_FILE):
        ledger.verify_ledger((runs / LEDGER_FILE).read_bytes())

    needs_tokenizer = bool(set(arms).intersection((*DIAGNOSTIC_ARMS, ctx_compact.NAME, "np0"))) or any(
        is_bm25_arm(arm) for arm in arms
    )
    if options.tokenizer is not None and not needs_tokenizer:
        raise FormatError("--tokenizer requires an oracle, RAG, ctx-compact or np0 arm")
    tokenizer_path, tokenizer_sha256 = None, None
    if needs_tokenizer:
        from fcl.bench.data.tokens import TOKENIZER_FILE

        model_tokenizer = Path(model_dir) / TOKENIZER_FILE
        tokenizer_path = Path(getattr(options, "tokenizer", None) or model_tokenizer)
        tokenizer_sha256 = sha256_file(model_tokenizer)
        _load_tokenizer(tokenizer_path, tokenizer_sha256)

    checkpoint, digest = commands._checkpoint(options), None
    if checkpoint:
        _, digest = records.checkpoint_file(checkpoint["checkpoint"])
    placement = commands._placement(options)
    asked = {"group": options.group, "base": options.base, **placement}
    schema = {"base": options.base, **placement}
    if len(placement) < 3:  # 생략한 자리는 runtime의 기본값이다
        with one_shot(Launch({"model_dir": model_dir}, environ)) as channel:
            found = channel.call("models_check", schema)
        asked |= {name: found[name] for name in ("device", "dtype", "served_w")}
    revision = _revision(options.base)
    jobs = []
    for arm in arms:
        if arm == "oracle-ctx+k":
            variants: tuple[tuple[str, str] | None, ...] = tuple(
                ("--oracle-k", value) for value in k_values or ()
            )
        elif arm == "oracle-ctx-fill":
            variants = tuple(("--oracle-fill-tokens", value) for value in fill_values or ())
        else:
            variants = (None,)
        for rendering in renderings:
            for variant in variants:
                job_flags = dict(flags)
                if variant is not None:
                    job_flags[variant[0]] = variant[1]
                config = {
                    "model_dir": model_dir,
                    "on_shutdown": "close",
                    "readout_mode": options.mode,
                    "flags": job_flags,
                    **world.config(rendering, cells[rendering]),
                }
                payload = {
                    **asked,
                    **checkpoint,
                    "arm": arm,
                    "seeds": {
                        **dict.fromkeys(("init_seed", "order_seed", "sample_seed")),
                        "world_seed": world.seed,
                        "harness_seed": options.harness_seed,
                    },
                    "budget": budget,
                }
                diagnostic = None
                if arm in DIAGNOSTIC_ARMS:
                    if tokenizer_path is None or tokenizer_sha256 is None:
                        raise FormatError("diagnostic input needs the model tokenizer")
                    if arm != "oracle-ctx" and variant is None:
                        raise FormatError(f"{arm} needs a parameter value")
                    diagnostic = _export_diagnostic(
                        world, seal, rendering, [cell.tier for cell in cells[rendering]], arm,
                        variant, tokenizer_path, tokenizer_sha256, options.harness_seed, context,
                    )
                    path = runs / "diagnostic-inputs" / world.sha256 / f"{diagnostic.sha256}.json"
                    config.update(diagnostic_input=os.fspath(path), diagnostic_input_sha256=diagnostic.sha256)
                request = hash_obj(_request(payload, config, revision, digest))[:16]
                name = f"{re.sub(r'[^a-z0-9-]', '-', arm)}-{rendering}-{request}"
                jobs.append(
                    Job(
                        name, arm, rendering, cells[rendering], revision, config, payload,
                        digest, diagnostic, variant,
                    )
                )
    if out is None:
        name = f"eval-{hash_obj([job.name for job in jobs])[:16]}.report"
        report_path = runs / name
        _refuse_new_runs(report_path, runs, jobs)
        out = places.report_dir(report_path, context.environ)
    else:
        report_path = options.out_dir
        _refuse_new_runs(report_path, runs, jobs)
    diagnostic_paths = [
        Path(job.config["diagnostic_input"]) for job in jobs if "diagnostic_input" in job.config
    ]
    _refuse_report_overlap(out, diagnostic_paths)
    return Plan(world, seal, options.mode, options.phase, runs, out, tuple(jobs), environ, tokenizer_path)


# --- run ----------------------------------------------------------------------------------------


@dataclass
class _Batch:
    plan: Plan
    link: PipeLink
    context: Context
    runs: list[dict] = field(default_factory=list)  # 요청마다 지금의 run
    replaced: list[dict] = field(default_factory=list)  # 새 run이 대신한 FAILED run
    start_failures: list[dict] = field(default_factory=list)
    reported: list[Path] = field(default_factory=list)

    # 기록 읽기

    def _line(self, run_id: str) -> dict | None:
        return self._lines().get(run_id)

    def _lines(self) -> dict[str, dict]:
        try:
            data = self.plan.ledger.read_bytes()
        except FileNotFoundError:
            return {}
        return {row["run_id"]: row for row in ledger.verify_ledger(data)}

    def _attempts(self, job: Job) -> tuple[list[Attempt], Attempt]:
        """manifest가 있는 run들(작은 번호부터)과, 다음에 쓸 run.

        폴더를 치운 run의 번호도 장부에 줄이 있으면 다시 쓰지 않는다.
        """
        try:
            with os.scandir(self.plan.runs) as entries:
                present = [entry.name for entry in entries]
        except FileNotFoundError:
            present = []

        pattern = re.compile(re.escape(job.name) + r"(?:-([1-9][0-9]*))?")

        def attempt(number: int) -> Attempt:
            return Attempt(job, self.plan.runs, number)

        numbers = {
            int(match[1] or 1) for name in present if (match := pattern.fullmatch(name))
        }
        sealed = {
            number for number in numbers if records.may_exist(attempt(number).folder / records.MANIFEST_NAME)
        }
        used = set(sealed)
        for run_id, line in self._lines().items():
            if match := pattern.fullmatch(run_id):
                number = int(match[1] or 1)
                if number not in sealed:
                    ledger.check_ledger_phase(line, self.plan.phase)
                used.add(number)
        return [attempt(number) for number in sorted(sealed)], attempt(max(used, default=0) + 1)

    # 적기

    def _note(self, attempt: Attempt, did: str, *, line=None, reason=None, meta=None, result=None):
        meta, result = meta or {}, result or {}
        self.runs.append(
            {
                "run_id": attempt.run_id,
                "arm": attempt.job.arm,
                "rendering": attempt.job.rendering,
                "did": did,
                "ledger": line and line["status"],
                "status": result.get("status"),
                "grade": result.get("grade"),
                **{name: meta.get(name) for name in (
                    "evidence_eligible", "rehearsal", "stream_match", "question_match")},
                "reason": reason,
            }
        )  # fmt: skip

    def _not_started(self, attempt: Attempt, reason: str, code: str) -> None:
        self.start_failures.append({"run_id": attempt.run_id, "code": code, "reason": reason})

    # 요청 하나

    def one(self, job: Job) -> None:
        """요청 하나를 끝까지. 여기서 난 실패는 그 run에 적고 다음 요청으로 간다."""
        attempt = Attempt(job, self.plan.runs)
        try:
            if job.diagnostic is not None:
                unready = [cell for cell in job.diagnostic.cells.values() if cell.status != "ready"]
                if unready:
                    failure = {
                        "run_id": attempt.run_id,
                        "code": BAD_REQUEST,
                        "reason": "NOT RUN",
                        "arm": job.arm,
                        "tiers": [
                            {
                                "tier": cell.tier,
                                "reasons": sorted({row.reason for row in cell.rows.values() if row.reason}),
                            }
                            for cell in unready
                        ],
                    }
                    if job.variant is not None:
                        failure["variant"] = {"flag": job.variant[0], "value": job.variant[1]}
                    self.start_failures.append(failure)
                    return None
            made, fresh = self._attempts(job)
            for attempt in made:
                if records.may_exist(attempt.folder / records.DONE_NAME):
                    return self._settle(attempt)
                if not self._bury(attempt, "the runtime ended without closing the run"):
                    return None
            attempt = fresh
            return self._start(attempt)
        except (ContractError, OSError) as error:
            self._note(attempt, "refused", line=self._line(attempt.run_id), reason=_told(error))

    def _bury(self, attempt: Attempt, reason: str, *, own: bool = False) -> bool:
        """`DONE` 없는 run을 정리한다. 새 run id로 다시 돌아도 되면 참이다.

        `own`은 방금 이 명령이 돌린 run인가다.
        """
        line = self._line(attempt.run_id)
        if line is not None:
            ledger.check_ledger_phase(line, self.plan.phase)
        run = Run(attempt.folder)
        if _is_going_on(attempt):
            self._not_started(attempt, LIVE_RUN, BAD_REQUEST)
            return False
        events = run.events()
        if events and events[-1].get("event") == "suspend":
            self._not_started(attempt, SUSPENDED_RUN, BAD_REQUEST)
            return False
        if line is not None and line["status"] != "FAILED":
            self._not_started(attempt, UNMARKED_RUN, LEDGER_MISMATCH)
            return False
        first = events[0] if events else {}
        sealed = first.get("manifest_sha256") if first.get("event") == "start" else None
        if sealed != sha256_file(attempt.folder / records.MANIFEST_NAME):
            # 봉인한 값이 없으면 첫 이벤트를 쓰기 앞에 죽은 것이고, 있는데 다르면 어긋난 기록이다
            self._not_started(attempt, UNSEALED_RUN, INTERNAL if sealed is None else LEDGER_MISMATCH)
            return True
        if not own:
            self._check(attempt, run.manifest())
        if line is None:
            self._evaluate("ledger", "append", "--run-dir", attempt.folder, "--ledger", self.plan.ledger,
                           "--phase", self.plan.phase, "--failed", reason)  # fmt: skip
            line = self._line(attempt.run_id)
            if line is not None:
                ledger.check_ledger_phase(line, self.plan.phase)
        if own:
            self._note(attempt, "ran", line=line, reason=reason)
        else:
            self.replaced.append({"run_id": attempt.run_id, "ledger": line["status"]})
        return True

    def _start(self, attempt: Attempt) -> None:
        if attempt.job.diagnostic is not None:
            from fcl.bench.eval import oracle_input

            oracle_input.publish(Path(attempt.job.config["diagnostic_input"]), attempt.job.diagnostic)
        failure, accepted = self._session(attempt)
        if records.may_exist(attempt.folder / records.DONE_NAME):
            return self._settle(attempt, ran=True)
        failure = failure or ContractError(INTERNAL, "the runtime ended without DONE")
        if records.may_exist(attempt.folder / records.MANIFEST_NAME):
            if not accepted:
                self._check(attempt, Run(attempt.folder).manifest())
            self._bury(attempt, _told(failure), own=True)
        else:
            code = getattr(failure, "code", INTERNAL)
            self._not_started(attempt, _told(failure).removeprefix(f"{code}: "), code)
        return None

    def _session(self, attempt: Attempt) -> tuple[Exception | None, bool]:
        """세션 하나를 처음부터 끝까지. 도중의 오류와 시작 요청이 받아들여졌는지를 돌려준다.

        run이 어떻게 끝났는지는 이 값이 아니라 `DONE`으로 본다.
        """
        accepted = False
        try:
            with self.link.launch(attempt.state, Launch(attempt.job.config, self.plan.environ)) as channel:
                try:
                    opened = channel.call("session_start", attempt.payload)
                    accepted = True
                    manifest = Run(attempt.folder).manifest()
                    self._check(attempt, manifest)
                    self._feed_and_ask(
                        channel, attempt.job, self._carry(attempt.job, manifest),
                        sleep="sleep" in opened["capabilities"],
                    )  # fmt: skip
                    channel.call("shutdown")
                except (ContractError, OSError) as error:
                    compact_failed = (
                        isinstance(error, ContractError)
                        and accepted
                        and attempt.job.arm == ctx_compact.NAME
                        and error.code in (BAD_REQUEST, INTERNAL)
                    )
                    budget_failed = isinstance(error, ContractError) and error.code == BUDGET_EXCEEDED
                    should_close = budget_failed or compact_failed or (
                        accepted and attempt.job.arm == "np0"
                    )
                    if should_close:
                        # Preserve the ended run, including any raw attempts that failed in feed.
                        try:
                            channel.call("shutdown")
                        except Exception as cleanup_error:
                            raise error from cleanup_error
                    raise
                finally:
                    self.link.end(attempt.state)
        except (ContractError, OSError) as error:
            return error, accepted
        return None, accepted

    def _feed_and_ask(self, channel: Channel, job: Job, plan: CarryPlan, *, sleep: bool) -> None:
        moved = {(line.item_id, line.tier) for line in plan.carried}
        stream, start = self.plan.streams[job.rendering], 0
        for place, cell in enumerate(job.cells):
            pieces = [worlds.piece_record(p, job.rendering) for p in stream[start : cell.pieces]]
            questions = [
                question for question in self.plan.world.questions(cell, self.plan.mode)
                if (question.item_id, cell.tier) not in moved
            ]  # fmt: skip
            for op, payload in worlds.cell_requests(
                pieces, questions, self.plan.mode, reopen=place > 0, sleep=sleep
            ):
                channel.call(op, payload)
            start = cell.pieces

    def _carry(self, job: Job, manifest: Mapping) -> CarryPlan:
        """옮길 문항. chat template을 쓰는가는 run manifest가 안다."""
        if job.arm == "np0":
            return CarryPlan()
        stream = self.plan.streams[job.rendering]
        cells = [
            Cell(
                cell.tier, stream[: cell.pieces], self.plan.world.questions(cell, self.plan.mode),
                None if job.diagnostic is None else {
                    item_id: job.diagnostic.row(cell.tier, item_id).parts for item_id in cell.item_ids
                },
            )
            for cell in job.cells
        ]
        chat_template = manifest["model"]["chat_template_sha256"] is not None
        return plan_carry(job.arm, cells, self.plan.mode, chat_template=chat_template)

    def _check(self, attempt: Attempt, manifest: Mapping) -> None:
        """run manifest에 봉인된 것이 이 요청인가. 다르면 LEDGER_MISMATCH.

        허용 목록의 인자(flags)는 여기서 견주지 않는다: `--arms`처럼 run id를 바꾸지 않는 것이 앞의 부름과
        다를 수 있다.
        """
        payload, data = attempt.payload, manifest["data"]
        config = {**attempt.job.config, "flags": manifest["environment"]["flags"]}
        commands._check_sealed(manifest, payload, config, attempt.job.checkpoint_sha256)
        sealed = commands._payload_of(manifest, attempt.state, attempt.folder)
        compared = [name for name in payload if name not in ("base", "checkpoint")]
        different = [name for name in compared if sealed[name] != payload[name]]
        different += [name for name, value in config["world"].items() if data.get(name) != value]
        if commands._revision(manifest["model"]["revision"]) != attempt.job.revision:
            different.append("revision")  # 위의 대조는 요청이 revision을 생략하면 보지 않는다
        if different:
            raise ContractError(
                LEDGER_MISMATCH, f"the run manifest has another {', '.join(different)} than asked for"
            )

    # DONE이 있는 run

    def _evaluate(self, *arguments) -> int:
        return commands._evaluate(arguments, self.context)

    def _settle(self, attempt: Attempt, *, ran: bool = False) -> None:
        """채점하고 장부에 한 번 붙인다. 이미 다 된 것은 건너뛴다.

        채점 파일의 형식이나 DONE hash를 고쳐야 할 때에는 장부의 원천 파일 둘이 맞으면 다시 채점한다.
        어느 길로 왔든 장부의 줄을 지금의 파일과 견준다. 어긋나면 LEDGER_MISMATCH가 올라가고 보고서에
        들지 않는다.
        """
        folder, line = attempt.folder, self._line(attempt.run_id)
        if line is not None:
            ledger.check_ledger_phase(line, self.plan.phase)
            if line["status"] == "FAILED":
                raise ContractError(LEDGER_MISMATCH, "the ledger line is FAILED but the run has DONE")
        manifest = Run(folder).manifest()
        self._check(attempt, manifest)
        result = folder / scoring.RESULT_FILE
        scored = all(records.may_exist(folder / name) for name in (scoring.RESULT_FILE, SCORE_META_FILE))
        did, refusal = "ran" if ran else "scored", None
        run = open_run(folder)
        reuse = line is not None and scored
        scoring_proof = {
            "oracle_dir": self.plan.world.path / "oracle",
            "tokenizer": self.plan.tokenizer,
            "seal_file": self.plan.seal[1] if self.plan.seal else None,
            "expected_seal": self.plan.seal[3] if self.plan.seal else None,
        }
        prior_result = prior_meta = None
        if reuse:
            try:
                prior_result, prior_meta, _ = check_scored_with_done(run, **scoring_proof)
            except (ScoringFilesFormatError, MissingDoneHash):
                check_ledger_inputs(run, line)
                did = "scored"
            else:
                incomplete_rag = is_bm25_arm(run.arm) and (
                    prior_meta["question_match"] is not True
                    or prior_meta.get("question_activity") is None
                )
                if incomplete_rag:
                    check_ledger_inputs(run, line)
                if not run.is_diagnostic and not incomplete_rag:
                    did = "skipped"
        if did != "skipped":
            if not reuse and not records.may_exist(folder / CARRIED_FILE):
                self._write_carried(attempt, self._carry(attempt.job, manifest))
            own = ("--run-dir", folder, "--oracle-dir", self.plan.world.path / "oracle", *self.plan.seal)
            if run.is_diagnostic or run.arm in (ctx_compact.NAME, "np0") or is_bm25_arm(run.arm):
                own += ("--tokenizer", self.plan.tokenizer)
            self._evaluate("score", *own, "--mode", self.plan.mode)
            if line is None:
                try:
                    self._evaluate("ledger", "append", *own,
                                   "--ledger", self.plan.ledger, "--phase", self.plan.phase)  # fmt: skip
                except ContractError as error:
                    refusal = _told(error)
                line = self._line(attempt.run_id)
        if line is not None:
            check_ledger_line(run, line, phase=self.plan.phase)
        if did == "skipped":
            record, meta = prior_result, prior_meta
        else:
            record, meta = scoring.read_result(result), read_meta(folder / SCORE_META_FILE)
        if line is not None and refusal is None:
            self.reported.append(folder)
        reason = refusal or "; ".join(record["invalid_reasons"]) or None
        self._note(attempt, did, line=line, reason=reason, meta=meta, result=record)

    def _write_carried(self, attempt: Attempt, plan: CarryPlan) -> None:
        """옮길 문항이 있을 때만 쓴다. 쓰다 죽어도 run 폴더에 반쪽 파일이 남지 않는다.

        run 폴더가 결과 폴더 밖을 가리키는 link이면 아무것도 쓰기 앞에 거부하고, 확인한 그 자리로 옮긴다.
        """
        if plan.carried:
            folder = check_under_results(attempt.folder, self.context.environ)
            made = self.plan.runs / f"{attempt.run_id}.{CARRIED_FILE}"
            write_carried(made, plan.carried)
            os.replace(made, folder / CARRIED_FILE)


def _is_going_on(attempt: Attempt) -> bool:
    """그 run의 runtime이 아직 있는가.

    띄운 명령은 통신 폴더의, runtime은 상태 폴더와 run 폴더의 잠금을 쥔다. 죽는 프로세스의 잠금은 차례로
    풀리므로, 상태 폴더의 것이 풀리기를 기다렸으면 run 폴더의 것도 같은 시한까지 기다린다. 기다린 적이 없으면
    한 번만 본다: 그때 쥐고 있는 것은 다른 상태 폴더로 도는 세션이다.
    """
    if is_held(comm_dir(attempt.state)):
        return True
    until, waited = time.monotonic() + _ORPHAN_LIMIT, False
    while is_held(attempt.state):
        if time.monotonic() >= until:
            return True
        waited = True
        time.sleep(0.1)
    while is_running(attempt.folder):
        if not waited or time.monotonic() >= until:
            return True
        time.sleep(0.1)
    return False


def _told(error: Exception) -> str:
    """OSError의 글에는 경로가 있어 종류만 적는다."""
    return str(error) if isinstance(error, ContractError) else type(error).__name__


# --- 명령 -----------------------------------------------------------------------------------------


def _is_whole(row: Mapping) -> bool:
    """그 run을 온전하다고 할 수 있는가. 견주지 못한 대조(null)도, 줄은 OK인데 걸린 것이 있어도 아니다."""
    matched = row["stream_match"] is row["question_match"] is True
    return row["ledger"] == "OK" and matched and row["reason"] is None


def _row_code(row: Mapping) -> int:
    """run 하나의 종료 코드. 끝까지 돌지 못한 것(FAILED 줄)은 오류이고, 온전하지 않은 나머지는 어긋난 기록이다."""
    if _is_whole(row):
        return output.EXIT_DONE
    mismatched = row["did"] == "refused" and row["reason"].startswith(LEDGER_MISMATCH)
    return output.EXIT_ERROR if row["ledger"] == "FAILED" and not mismatched else output.EXIT_INVALID


def _failure_code(code: str) -> int:
    """시작하지 못한 run이나 나오지 못한 보고서의 종료 코드. 요청의 거부여도 이미 돈 것이 있어 오류다."""
    return output.EXIT_INVALID if code == LEDGER_MISMATCH else output.EXIT_ERROR


def evaluate(options: argparse.Namespace, context: Context) -> dict:
    """결과 레코드. 온전하지 않은 run이 하나라도 있으면 그 레코드를 실은 CommandError다."""
    plan = _plan(options, context)
    plan.runs.mkdir(parents=True, exist_ok=True)
    batch = _Batch(plan, context.link, context)
    for job in plan.jobs:
        batch.one(job)

    trouble = None
    if batch.reported:
        folders = [word for folder in batch.reported for word in ("--run-dir", folder)]
        proof = ("--oracle-dir", plan.world.path / "oracle", *plan.seal)
        if plan.tokenizer is not None:
            proof += ("--tokenizer", plan.tokenizer)
        try:
            batch._evaluate("report", *folders, "--out-dir", plan.out, *proof)
        except ContractError as error:
            trouble = error
        except OSError as error:
            trouble = ContractError(INTERNAL, _told(error))
    data = {
        "suite": options.suite,
        "layer": options.layer,
        "world_sha256": plan.world.sha256,
        "readout_mode": plan.mode,
        "runs_dir": os.fspath(plan.runs),
        "out_dir": os.fspath(plan.out) if batch.reported and trouble is None else None,
        "runs": batch.runs,
        "replaced": batch.replaced,
        "start_failures": batch.start_failures,
        "ledger_head": (
            ledger.ledger_head(plan.ledger.read_bytes()) if records.may_exist(plan.ledger) else None
        ),
        "notes": [
            *([commands.RANDOM_INIT_NOTE] if any(row["rehearsal"] for row in batch.runs) else []),
            "판정 전이다. 이 숫자만으로 결과를 주장하지 않는다",
            "ledger_head를 장부 밖에 적어 둔다: 끝 줄을 고치거나 잘라 낸 것은 그 값으로만 드러난다",
        ],
    }
    code = output.worst_exit_code([
        *map(_row_code, batch.runs),
        *(_failure_code(failure["code"]) for failure in batch.start_failures),
        *([_failure_code(trouble.code)] if trouble else []),
    ])  # fmt: skip
    if code != output.EXIT_DONE:
        broken, told = [row for row in batch.runs if not _is_whole(row)], []
        if broken or batch.start_failures:
            named = [row["run_id"] for row in (*broken, *batch.start_failures)]
            told.append(
                f"{len(broken)} of the runs are not whole, {len(batch.start_failures)} did not start: "
                f"{', '.join(dict.fromkeys(named))}"
            )
        if trouble:
            told.append(f"no report: {trouble}")
        raise CommandError(
            LEDGER_MISMATCH if code == output.EXIT_INVALID else INTERNAL, "; ".join(told), data
        )
    return data


def main(argv: Sequence[str], *, environ: Mapping[str, str], link: PipeLink | None = None) -> int:
    own = StrictParser(prog=f"{parser.PROGRAM} {NAME}", description=HELP)
    add_arguments(own)
    options = own.parse_args(argv)
    failure = None
    try:
        data = evaluate(options, Context(PipeLink() if link is None else link, environ, argv))
    except CommandError as error:
        data, failure = error.data, error
    print(output.as_json(data) if options.json else output.as_text(data), flush=True)
    if failure is not None:
        raise failure
    return output.EXIT_DONE

"""실행 전의 대조와 명령: 보정(`calibrate`), 실행 설정(`build_settings`), 판정(`judge`), 되풀이(`repeat`).

**모델에 묻기 전에** 모든 대조를 마친다(`prepare`). 하나라도 어긋나면 `Refused`이고 자식을 띄우지 않는다.

- 설정의 형식과 단계, 등록 문서·코드·낱말 목록·세계·일반 글·가중치의 sha256
- 실제 기반: 모델 폴더의 파일이 등록한 값(README.md 7절 「등록한 기반 파일」, `ids.BASES`)과 같은가. 실행
  설정을 만들 때에도 견준다
- 이 기계의 라이브러리 판본(등록한 넷)과 GPU(다르면 채점이 그 shard를 모두 INVALID로 본다)
- 세계를 같은 seed로 다시 만들어 낸 hash, 세계의 점검 결과, 일반 글 구간의 길이
- 실제 기반: 추적 파일이 바뀌지 않은 작업 트리. 판정과 되풀이에서는 설정과 보정 결과가 커밋된 파일인가
- 판정과 되풀이: 설정의 η가 보정 결과에서 다시 셈한 것과 같은가

출력 폴더(`out`)의 모양:

    <shard id>/...            shard(common/shard.py)
    calibration.json          보정 단계의 결과. 커밋할 파일이다
    judge/result.json, judge/tables.md    판정이나 되풀이의 결과
    stage.json                이 실행의 요약: 한 것과 하지 않은 것의 수, 건너뛴 확인, NOT RUN

`--out`을 주지 않으면 `FCL_RESULTS_DIR`(`<결과 폴더>/<run id>/results`)이다. 재개(`resume_run`)는 같은
결과 폴더 안의 앞 run에서 끝난 shard를 복사한다. 인스턴스가 바뀌었으면 복사하지 않고
`plan --remaining-from`이 낸 shard만 `--shards`로 돈 뒤, host에서 채점 명령에 run 폴더를 모두 준다.

문서가 비워 둔 것과 여기서 정한 것:

- 계획한 shard가 모두 OK일 때만 채점한다. 일부만 돌았으면 남은 shard를 적고 끝낸다.
- 채점에는 설정의 모든 기반의 모델 폴더가 있어야 한다. 보정 단계에서 걸려 돌지 않는 기반도 그렇다.
  폴더를 받지 않은 기반이 있으면 shard만 돌고 채점하지 않은 까닭을 stage.json에 적는다. 두 폴더가
  있는 곳에서 채점 명령을 따로 돌린다.
- 리허설(무작위 초기화 소형 모델)은 두 기반 가운데 `TINY_SLOT` 하나의 자리에서 돈다. 실행의 이름이
  기반 둘의 이름만 받기 때문이다. 산출물에는 `random-init-tiny`와 `counts_as_evidence: false`가 적힌다.
- 보정한 코드와 지금 코드의 내용 hash가 다르면 판정 설정을 만들지 않는다. 일반 글, 기반의 revision과
  파일, 쓰기 설정이 보정 때와 다를 때도 그렇다(`judge/settings.py`의 `calibration_problems`).
- 되풀이의 설정(`_repeat_settings`)은 판정 설정의 값을 그대로 옮기고, 만들 때 지금의 코드, 등록 문서, 낱말
  목록, 일반 글, 모델 폴더가 그 값과 같은지 견준다. 칸은 판정 결과의 계획에서 나온다. 라이브러리 판본과
  GPU는 만드는 기계의 것을 적고 판정의 것과 견주지 않는다.
- 되풀이(`repeat`)는 판정과 같은 길(`_judge`)로 돈다. 도는 shard는 설정의 칸에서 나온다. 칸이나 세계를
  줄이는 `--k`와 `--world-seeds`는 받지 않는다. stage.json에는 진단 실행을 돌지 않았다고 적는다
  (`diagnostic_run`).
- 받은 모델 폴더(`--base-dir`)는 이 실행에서 돌지 않는 기반의 것도 모델에 묻기 전에 견준다. 보정에서
  걸렸거나, `--bases`로 뺐거나, 되풀이할 칸이 없는 기반이 그렇다.
- 등록하지 않은 이름의 파일이 모델 폴더에 더 있는 것은 등록 값의 대조에 걸리지 않는다. 설정의 files에는
  폴더의 파일을 모두 적고, 그 뒤의 대조는 모두 그 files와 통째로 한다.
- 보정의 stage.json은 이번 명령에서 돈 shard와 `--resume-run`이 옮겨 온 shard를 함께 센다. 판정과
  되풀이는 계획한 shard를 모두 본다.
- stage.json의 `not_run`은 끝난 shard 모두가 뺀 묶음이고, 일부만 뺀 묶음은 `not_run_in_some_shards`에
  뺀 shard의 이름과 함께 적는다. 옮겨 온 shard는 이번 명령과 다른 `--skip-optional`로 돌았을 수 있다.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from experiments.p1.spk1.common import codehash, ids, shard
from experiments.p1.spk1.common.rows import create_once
from experiments.p1.spk1.judge import limits
from experiments.p1.spk1.judge import settings as formats
from experiments.p1.spk1.judge import stages as judged
from experiments.p1.spk1.judge import tables
from experiments.p1.spk1.runner import general_text, plan, pool
from experiments.p1.spk1.toy_world import bank, files, names
from experiments.p1.spk1.toy_world.__main__ import make_world
from experiments.p1.spk1.toy_world.files import json_bytes
from fcl.runtime.manifest import sha256_file
from fcl.runtime.remote.codecheck import differences, read_record

ROOT = codehash.REPO_ROOT
TINY = "tiny"
TINY_SLOT = "s135"
PAST_THE_GATE = "리허설이라 관문 뒤의 경로도 돈다"
NOT_SCORED = "모델 폴더(--base-dir)를 받지 않은 기반이 있어 채점하지 않았다"
# 설정과 보정 결과가 커밋된 파일인가를 어떻게 했나
COMMIT_CHECKED = "커밋된 파일과 같다"
COMMIT_SKIPPED = "리허설이라 건너뛰었다"
COMMIT_NOT_ASKED = "보정 단계라 보지 않는다"
CALIBRATION_NAME = "calibration.json"
MACHINE = {"libraries": "라이브러리 판본", "gpu": "GPU"}


class Refused(ValueError):
    """모델에 묻기 전에 멈춘다."""


# --- 인자 ----------------------------------------------------------------------------


def base_folders(given: Mapping[str, str], rehearsal: bool, bases: Iterable[str]) -> dict:
    """기반 -> 모델 폴더의 절대 경로. 리허설은 `tiny`만, 실제 실행은 두 기반의 이름만 받는다."""
    named = {*given, *bases}
    if rehearsal:
        if named != {TINY} or TINY not in given:
            raise Refused("--rehearsal runs --base-dir tiny=<folder> only, not s135 or s360")
        return {TINY_SLOT: str(Path(given[TINY]).resolve())}
    if not named <= set(ids.BASES):
        raise Refused(f"a base is one of {sorted(ids.BASES)} (tiny needs --rehearsal)")
    return {base: str(Path(folder).resolve()) for base, folder in given.items()}


def worlds_of(phase: str, seeds: Iterable[int] | None) -> list[str]:
    """세계 번호 -> 세계 id. 이 단계의 세계가 아니면 거부한다."""
    registered = {
        formats.CALIBRATION: [bank.CAL_SEED],
        formats.JUDGEMENT: list(bank.JUDGEMENT_SEEDS),
        formats.REPEAT: list(judged.REPEAT_SEEDS[formats.REPEAT_STAGE]),
    }[phase]
    chosen = registered if seeds is None else list(dict.fromkeys(seeds))
    for seed in chosen:
        if seed in registered:
            continue
        if phase != formats.CALIBRATION and seed > registered[-1]:
            raise NotImplementedError(f"{formats.LATER}: world_seed {seed}")
        raise Refused(f"world_seed {seed} is not a world of the {phase} phase: {registered}")
    split = "cal" if phase == formats.CALIBRATION else "main"
    return [ids.world_id(split, seed) for seed in chosen]


def output_folder(given: str | None) -> tuple[Path, Path, str, str]:
    """(출력 폴더, 결과 폴더, run 이름, run 폴더 안의 자리)."""
    if given is not None:
        out = shard.check_output_root(given)
        return out, out.parent, out.name, ""
    if not (value := os.environ.get("FCL_RESULTS_DIR")):
        raise Refused("give --out, or run it as a remote job (FCL_RESULTS_DIR)")
    out = shard.check_output_root(value)
    return out, out.parent.parent, out.parent.name, out.name


# --- 실행 전의 대조 ---------------------------------------------------------------------


def folder_files(folder: str | os.PathLike) -> dict[str, str]:
    """모델 폴더의 파일 이름 -> sha256. 점으로 시작하는 이름은 뺀다(`formats.weight_problems`와 같다)."""
    return {
        path.name: sha256_file(path)
        for path in sorted(Path(folder).iterdir())
        if path.is_file() and not path.name.startswith(".")
    }


def registered_problems(base: str, found: Mapping[str, str]) -> list[str]:
    """등록한 파일(`ids.BASES`)이 `found`(이름 -> sha256)에 모두 있고 값이 같은가."""
    return [
        f"등록한 기반 파일과 다르다: {base}의 {name}({'sha256이 다르다' if name in found else '없다'})"
        for name, registered in ids.BASES[base].files.items()
        if found.get(name) != registered
    ]


def folder_problems(record: Mapping, base: str, folder: str) -> list[str]:
    """모델 폴더의 파일이 설정에 적힌 것과, 실제 기반이면 등록한 것과도 같은가."""
    found = folder_files(folder)
    registered = dict(record["bases"][base]["files"])
    problems = formats.differs(f"{base}의 가중치와 tokenizer 파일", registered, found)
    return problems if record["rehearsal"] else problems + registered_problems(base, found)


def tree_problems(root: Path) -> list[str]:
    """추적 파일이 바뀌었는가."""
    if os.path.lexists(root / ".git"):
        changed = codehash.git(root, "status", "--porcelain", "--untracked-files=no")
        found = changed.decode("utf-8", "replace").splitlines()
    else:
        found = differences(root, read_record(root))
    return [f"추적 파일이 바뀐 작업 트리다: {found[:5]}"] if found else []


def _machine() -> dict:
    """이 기계의 라이브러리 판본(등록한 이름만)과 GPU. shard의 manifest와 같은 곳에서 읽는다."""
    from fcl.runtime.facts import collect_facts

    facts = collect_facts()
    gpus = facts["gpus"]
    libraries = formats.registered_libraries(facts["libraries"])
    return {"libraries": libraries, "gpu": gpus[0]["name"] if gpus else None}


def _library_differences(registered: Mapping, found: Mapping) -> list[str]:
    """판본이 다른 라이브러리의 이름과 두 값. 값이 None인 것은 없는 것이다."""
    different = []
    for name in dict.fromkeys((*registered, *found)):
        ours, here = registered.get(name), found.get(name)
        if ours == here:
            continue
        if ours is None:
            different.append(f"{name}: 설정에 없음")
        elif here is None:
            different.append(f"{name}: 이 기계에 없음")
        else:
            different.append(f"{name}: 설정 {ours}, 이 기계 {here}")
    return different


def machine_problems(record: Mapping, found: Mapping) -> list[str]:
    """이 기계(`_machine`)가 설정에 적힌 기계와 다른 것. 까닭에 두 값을 적는다."""
    values = {
        "libraries": ", ".join(_library_differences(record["libraries"], found["libraries"])),
        "gpu": f"설정 {record['gpu'] or '없음'}, 이 기계 {found['gpu'] or '없음'}",
    }
    return [
        f"{one}({values[name]})"
        for name, what in MACHINE.items()
        for one in formats.differs(what, record[name], found[name])
    ]


def tokenizer_folders(record: Mapping, folders: Mapping[str, str]) -> dict[str, str]:
    """세계를 만드는 데 쓰는 두 기반의 tokenizer 폴더.

    폴더를 받지 않은 기반은 등록한 `tokenizer.json`의 sha256이 같은 폴더로 대신한다. 리허설에서는
    소형 모델의 것이 두 자리에 든다.
    """
    found = dict(folders)
    for base in ids.BASES:
        if base in found:
            continue
        registered = record["bases"].get(base, {}).get("files", {}).get("tokenizer.json")
        for folder in folders.values():
            if record["rehearsal"] or sha256_file(Path(folder) / "tokenizer.json") == registered:
                found[base] = folder
                break
        else:
            raise Refused(f"the tokenizer of {base} is needed to make the worlds again")
    return found


def world_problems(record: Mapping, worlds: Iterable[str], worlds_dir, folders, out) -> list[str]:
    """세계의 점검이 통과했고, 같은 seed로 다시 만든 세계의 hash가 설정과 같은가."""
    problems = []
    encoders, digests = files.load_tokenizers(tokenizer_folders(record, folders))
    with tempfile.TemporaryDirectory(prefix=".worlds-", dir=out) as again:
        for world in worlds:
            checks = files.read_checks(Path(worlds_dir) / world)
            if not (checks["passed"] and checks["runnable"]):
                problems.append(f"세계 {world}의 점검이 통과하지 않았다")
            rebuilt = make_world(Path(again), world, encoders, digests)["world_sha256"]
            problems += formats.differs(
                f"다시 만든 세계 {world}", record["worlds"][world], rebuilt
            )
    return problems


@dataclass
class Prepared:
    settings: formats.Settings
    out: Path
    folders: dict[str, str]
    worlds: list[str]
    steps: list[int]
    job: dict
    committed: str
    options: object
    taken: list[str]  # `--resume-run`으로 이어받은, 끝난 shard의 이름

    @property
    def record(self) -> dict:
        return self.settings.record

    def run(self, shards: list[str]) -> list[dict]:
        self.options.started = True  # 이 뒤의 오류는 「모델에 묻기 전의 거부」가 아니다
        return pool.run(
            self.job, shards, procs=self.options.procs, threads=self.options.threads
        )


def _narrow(name: str, given, registered: list) -> list:
    if given is None:
        return registered
    if unknown := [one for one in given if one not in registered]:
        raise Refused(f"{name}: {unknown} is not in the settings {registered}")
    return [one for one in registered if one in given]


def _runnable(record: Mapping) -> list[str]:
    """이 설정에서 돌 것이 있는 기반. 관문에 걸린 기반과, 되풀이할 칸이 없는 기반은 빠진다."""
    if record["phase"] == formats.CALIBRATION:
        return list(record["bases"])
    found = formats.runnable_bases(record)
    if record["phase"] == formats.REPEAT:
        repeated = {cell["base"] for cell in record["repeat"]["cells"]}
        found = [base for base in found if base in repeated]
    return found


def _planned_shards(record: Mapping, bases, worlds, steps) -> list[str]:
    """판정과 되풀이에서 이 부분의 shard. 되풀이의 k는 설정의 칸이 정한다."""
    if record["phase"] == formats.REPEAT:
        cells = [cell for cell in record["repeat"]["cells"] if cell["base"] in bases]
        return plan.repeat_shards(cells, worlds)
    return plan.judgement_shards(bases, worlds, steps)


def _known_shards(record: Mapping, bases, worlds, steps) -> list[str]:
    """이 부분에서 돌 수 있는 shard. 보정은 규칙이 돌리라고 할 수 있는 η까지다."""
    if record["phase"] != formats.CALIBRATION:
        return _planned_shards(record, bases, worlds, steps)
    (world,) = worlds
    etas = dict.fromkeys(steps, list(map(str, plan.reachable_etas())))
    return [
        name
        for base in bases
        for name in (
            *plan.base_shards(base, [world]), *plan.calibration_shards(base, world, etas)
        )
    ]  # fmt: skip


def prepare(options, phase: str) -> Prepared:
    """모든 대조. 통과하지 못하면 `Refused`(까닭을 모두 적는다)다."""
    repeating = phase == formats.REPEAT
    if repeating and (given := [_flag(name) for name in WHOLE_IN_REPEAT if getattr(options, name)]):
        raise Refused(f"the repeat runs every cell and world, it does not take {', '.join(given)}")
    out, results_dir, run, subdir = output_folder(options.out)
    seeds = worlds_of(phase, options.world_seeds)
    folders = base_folders(options.base_dir, options.rehearsal, options.bases or ())
    chosen = formats.load(options.settings)
    record = chosen.record
    if record["phase"] != phase:
        raise Refused(f"the settings are of the {record['phase']} phase, not {phase}")
    if record["rehearsal"] != options.rehearsal:
        raise Refused("--rehearsal and the settings do not agree")
    batch = record["generation"]["auxiliary_batch"]
    if options.aux_batch not in (None, batch):
        raise Refused(f"--aux-batch: the settings have {batch}")
    judging = phase != formats.CALIBRATION

    named = None if options.rehearsal else options.bases
    if judging:
        for base in named or ():
            formats.require_base(record, base)
    bases = _narrow("--bases", named, _runnable(record))
    if options.rehearsal:
        folders = dict.fromkeys(bases, folders[TINY_SLOT])
    if missing := [base for base in bases if base not in folders]:
        raise Refused(f"--base-dir is missing for {missing}")
    worlds = _narrow(
        "--world-seeds", None if options.world_seeds is None else seeds, list(record["worlds"])
    )
    steps = _narrow("--k", options.k, record["k"])
    if not judging and None in (record["general_text"]["sha256"], *record["worlds"].values()):
        raise Refused("the settings do not have the hashes of the world and the general text")

    known = _known_shards(record, bases, worlds, steps)
    if unknown := sorted(set(options.shards or ()) - set(known)):
        raise Refused(f"--shards: {unknown} is not in the plan")

    problems, committed = [], COMMIT_SKIPPED
    if not options.rehearsal:
        committed = COMMIT_NOT_ASKED
        problems += tree_problems(ROOT)
    if judging:
        payload = Path(options.calibration).read_bytes()
        problems += formats.calibration_problems(record, payload)
        if not options.rehearsal:
            pair = [Path(options.settings).resolve(), Path(options.calibration).resolve()]
            problems += formats.committed_problems(pair, ROOT)
            committed = COMMIT_CHECKED
    problems += formats.source_problems(record, options.worlds_dir, options.general_text, ROOT)
    for base, folder in folders.items():  # 받은 것을 모두 본다. 돌지 않는 기반의 것도 그렇다
        problems += folder_problems(record, base, folder)
    problems += machine_problems(record, _machine())
    if problems:
        raise Refused("; ".join(problems))
    windows = general_text.read(options.general_text, rehearsal=options.rehearsal)
    for encoder in files.load_tokenizers(folders)[0].values():
        general_text.token_windows(
            windows, lambda text: encoder.encode(text, add_special_tokens=False).ids
        )
    out.mkdir(parents=True, exist_ok=True)
    if problems := world_problems(record, worlds, options.worlds_dir, folders, out):
        raise Refused("; ".join(problems))
    taken = []
    if options.resume_run is not None:
        report = shard.copy_finished(results_dir, options.resume_run, run, subdir=subdir)
        print(json.dumps(vars(report)), flush=True)
        taken = [*report.copied, *report.present]

    job = {
        "settings": str(Path(options.settings).resolve()),
        "out": str(out),
        "worlds_dir": str(Path(options.worlds_dir).resolve()),
        "general_text": str(Path(options.general_text).resolve()),
        "base_dirs": folders,
        "skip": getattr(options, "skip_optional", 0),
    }
    return Prepared(chosen, out, {b: folders[b] for b in bases}, worlds, steps, job, committed,
                    options, taken)  # fmt: skip


# --- 요약 ----------------------------------------------------------------------------


def _failed(outcomes: Iterable[Mapping]) -> list[str]:
    return [f"{one['shard_id']}: {one['reason']}" for one in outcomes if one["status"] != "OK"]


def summary(prepared: Prepared, shards: Iterable[str], **more) -> dict:
    """`stage.json`을 쓴다. 수와 뺀 묶음은 이 폴더에서 끝난 shard의 `counts.json`에서 낸다."""
    totals = {name: Counter() for name in ("planned", "done", "not_done")}
    finished = [one for one in shards if not shard.shard_problems(prepared.out / one)]
    left_out = {}
    for one in finished:
        path = prepared.out / one / shard.RESULTS_NAME / "counts.json"
        counts = json.loads(path.read_bytes())
        for name, total in totals.items():
            total.update(counts[name])
        left_out[one] = counts["not_run"]
    # 뺀 묶음의 목록은 `SKIP_ORDER`의 앞부분이라 가장 짧은 것이 모두가 뺀 것이다.
    everywhere = min(left_out.values(), key=len, default=plan.SKIP_ORDER[: prepared.job["skip"]])
    in_some = {
        name: [one for one, names in left_out.items() if name in names]
        for name in plan.SKIP_ORDER
        if name not in everywhere
    }
    rehearsal = prepared.record["rehearsal"]
    record = {
        "counts_as_evidence": not rehearsal,
        "phase": prepared.record["phase"],
        "settings_sha256": prepared.settings.sha256,
        "committed_settings": prepared.committed,
        "not_run": list(everywhere),
        "not_run_in_some_shards": {name: found for name, found in in_some.items() if found},
        "finished_shards": len(finished),
        **{name: dict(total) for name, total in totals.items()},
        **more,
    }
    temporary = prepared.out / ".stage.json"
    temporary.write_bytes(json_bytes(record, indent=1))
    os.replace(temporary, prepared.out / "stage.json")
    print(json.dumps(record, ensure_ascii=False), flush=True)
    return record


# --- 보정 ----------------------------------------------------------------------------


def _scores(prepared: Prepared, *more: str) -> tuple[int, dict]:
    """채점 프로세스에서 관문과 η의 상태를 받는다."""
    code, text = pool.judge(
        "eta", "--settings", prepared.job["settings"], "--worlds-dir", prepared.job["worlds_dir"],
        "--general-text", prepared.job["general_text"], *more, str(prepared.out),
    )  # fmt: skip
    if code not in (0, 1, 3):
        raise RuntimeError(f"the scoring process ended with exit code {code}")
    return code, json.loads(text)


def _next(prepared: Prepared, state: Mapping) -> list[str]:
    """규칙이 다음에 돌리라고 한 η의 shard. 관문에 걸린 기반에는 없다."""
    (world,) = prepared.worlds
    return [
        name
        for base in prepared.folders
        for to_run in [state["bases"][base].get("to_run", {})]
        for name in plan.calibration_shards(
            base,
            world,
            {k: to_run[str(k)] for k in prepared.steps if str(k) in to_run},
        )
    ]


def calibrate(options) -> int:
    prepared = prepare(options, formats.CALIBRATION)
    result = prepared.out / CALIBRATION_NAME
    if result.exists():
        raise Refused(f"{CALIBRATION_NAME} is already in the output folder")
    ran: list[str] = []

    def summarize(**more) -> None:
        """이 보정이 이 폴더에 쓴 shard를 센다: 이어받은 것과 이번에 돈 것. 이름마다 한 번이다."""
        summary(prepared, dict.fromkeys((*prepared.taken, *ran)), **more)

    if options.shards:
        ran += options.shards
        failed = _failed(prepared.run(list(dict.fromkeys(ran))))
        summarize(failed=failed)
        return 1 if failed else 0
    if set(prepared.folders) != set(prepared.record["bases"]) or (
        prepared.steps != prepared.record["k"]
    ):
        raise Refused("the calibration runs every base and k of its settings (or give --shards)")

    (world,) = prepared.worlds
    state = {}
    shards = [name for base in prepared.folders for name in plan.base_shards(base, [world])]
    while shards:
        ran += shards
        if failed := _failed(prepared.run(shards)):
            summarize(failed=failed, bases=state.get("bases"))
            return 1
        code, state = _scores(prepared)
        if code == 1:
            summarize(failed=state["problems"])
            return 1
        shards = _next(prepared, state)
    code, state = _scores(prepared, "--out", str(result))
    if code != 0:
        raise RuntimeError(f"the calibration did not end: {state}")
    stopped = [b for b, found in state["bases"].items() if found["gate"]["conditions"]]
    note = PAST_THE_GATE if stopped and options.rehearsal else None
    summarize(failed=[], bases=state["bases"], stopped_at_gate=stopped, note=note)
    return 0


# --- 실행 설정 -------------------------------------------------------------------------


def _require_registered(files_of: Mapping[str, Mapping[str, str]]) -> None:
    """기반 -> 파일의 sha256. 등록한 값과 다른 것이 있으면 실행 설정을 만들지 않는다."""
    problems = [one for base, found in files_of.items() for one in registered_problems(base, found)]
    if problems:
        raise Refused("; ".join(problems))


def _chat_template_sha256(folder: str) -> str:
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(
        folder, local_files_only=True, trust_remote_code=False
    )
    return hashlib.sha256(tokenizer.chat_template.encode("utf-8")).hexdigest()


def _bases(folders: Mapping[str, str], rehearsal: bool) -> dict:
    hashed = {base: folder_files(folder) for base, folder in folders.items()}
    if not rehearsal:
        _require_registered(hashed)
    found = {}
    for base, folder in folders.items():
        registered = ids.BASES[base]
        found[base] = {
            "model_id": ids.TINY_MODEL_ID if rehearsal else registered.model_id,
            "revision": ids.TINY_MODEL_REVISION if rehearsal else registered.revision,
            "files": hashed[base],
            "chat_template_sha256": _chat_template_sha256(folder),
        }
    return found


def _sources(options, worlds: Iterable[str]) -> dict:
    """세계, 일반 글, 문서, 코드의 지금 hash."""
    documents = codehash.registered_documents(ROOT)
    windows = general_text.read(options.general_text, rehearsal=options.rehearsal)
    lists = names.lists()[1]
    return {
        "worlds": {
            world: files.world_sha256(Path(options.worlds_dir) / world) for world in worlds
        },
        "word_lists": {name: lists[name]["sha256"] for name in (names.WORDS, names.GIVEN_NAMES)},
        "general_text": {
            "sources": general_text.sources(windows),
            "sha256": sha256_file(Path(options.general_text)),
            "windows": limits.WINDOWS,
            "window_tokens": limits.WINDOW_TOKENS,
        },
        "documents": {name: documents[name] for name in formats.DOCUMENTS},
        "code_sha256": codehash.code_sha256(ROOT),
    }


def _calibration_settings(options) -> tuple[dict, bytes | None]:
    folders = base_folders(options.base_dir, options.rehearsal, options.bases or ())
    if not options.rehearsal and set(folders) != set(ids.BASES):
        raise Refused(f"--base-dir is given once for each of {sorted(ids.BASES)}")
    worlds = worlds_of(formats.CALIBRATION, options.world_seeds)
    batch = options.aux_batch or 1
    return {
        "format": formats.SETTINGS_FORMAT,
        "phase": formats.CALIBRATION,
        "rehearsal": options.rehearsal,
        "bases": _bases(folders, options.rehearsal),
        **_sources(options, worlds),
        "branch": {"site": ids.SITE_DOWN_ALL_R8},
        "write_settings": {**ids.write_settings(eta=1.0), "eta": None},
        "k": options.k or formats.STEPS,
        "eta": None,
        "calibration_sha256": None,
        "generation": {
            "main_batch": 1,
            "auxiliary_batch": batch,
            "auxiliary_equivalence": formats.equivalence(batch),
        },
        "decode": formats.DECODE,
        **_machine(),
    }, None


def _judgement_settings(options) -> tuple[dict, bytes | None]:
    """보정 단계의 설정과 보정 결과에서 만든다. 가중치와 GPU, 라이브러리는 보정 때의 것이다."""
    if options.settings is None or options.calibration is None:
        raise Refused("the judgement settings are made from --settings and --calibration")
    before = formats.load(options.settings)
    payload = Path(options.calibration).read_bytes()
    found = formats.read_calibration(payload)
    if before.record["phase"] != formats.CALIBRATION or (
        before.record["rehearsal"] != options.rehearsal
    ):
        raise Refused("--settings are those of the calibration phase of this kind of run")
    if not options.rehearsal:
        _require_registered({b: one["files"] for b, one in before.record["bases"].items()})
    if found.get("settings_sha256") != before.sha256:
        raise Refused("the calibration was not run with these settings")
    now = _sources(options, worlds_of(formats.JUDGEMENT, options.world_seeds))
    if now["general_text"] != before.record["general_text"]:
        raise Refused("the general text is not the one of the calibration")
    steps = options.k or before.record["k"]
    etas = {
        base: formats.chosen_steps(found, base, steps, rehearsal=options.rehearsal)
        for base in found["bases"]
    }
    batch = options.aux_batch or before.record["generation"]["auxiliary_batch"]
    return {
        **before.record,
        **now,
        "phase": formats.JUDGEMENT,
        "k": steps,
        "eta": etas,
        "calibration_sha256": hashlib.sha256(payload).hexdigest(),
        "generation": {
            "main_batch": 1,
            "auxiliary_batch": batch,
            "auxiliary_equivalence": formats.equivalence(batch),
        },
    }, payload


def _source_problems(options, record: Mapping) -> list[str]:
    """지금의 코드, 등록 문서, 낱말 목록, 일반 글, 모델 폴더가 판정 설정에 적힌 것과 같은가.

    판정 세계는 되풀이에 쓰지 않으므로 견주지 않는다.
    """
    folders = base_folders(options.base_dir, options.rehearsal, ())
    if options.rehearsal:
        folders = dict.fromkeys(record["bases"], folders[TINY_SLOT])
    if missing := [base for base in record["bases"] if base not in folders]:
        raise Refused(f"--base-dir is missing for {missing}")
    problems = formats.source_problems(
        {**record, "worlds": {}}, options.worlds_dir, options.general_text, ROOT
    )
    windows = general_text.read(options.general_text, rehearsal=options.rehearsal)
    books = record["general_text"]["sources"]
    problems += formats.differs("일반 글의 출처", books, general_text.sources(windows))
    for base, one in record["bases"].items():
        if other := folder_problems(record, base, folders[base]):
            problems += other
            continue
        template = _chat_template_sha256(folders[base])
        problems += formats.differs(f"{base}의 chat template", one["chat_template_sha256"], template)
    return problems


def _result_problems(path: str, chosen: formats.Settings) -> list[str]:
    """판정 결과 파일 하나가 이 판정 설정으로 낸 것인가."""
    try:
        found = judged.read_files([Path(path).read_bytes()])
    except ValueError as error:
        return [f"{path}: {error}"]
    problems = formats.differs(
        f"{path}의 실행 설정 sha256", chosen.sha256, found.files[0]["settings_sha256"]
    )
    if found.rehearsal is not chosen.record["rehearsal"]:
        problems.append(f"{path}: 판정 설정과 리허설인지가 다르다")
    return problems


def _repeat_settings(options) -> tuple[dict, None]:
    """커밋된 판정 설정과 그 판정 결과에서 만든다. 어긋난 것이 있으면 까닭을 모두 적고 만들지 않는다."""
    needed = ("settings", "calibration", "results", "stage", "ol1_measured")
    if missing := [_flag(name) for name in needed if getattr(options, name) is None]:
        raise Refused(f"the repeat settings need {', '.join(missing)}")
    if options.repeat_without_success and not options.rehearsal:
        raise Refused("--repeat-without-success is only for a --rehearsal")
    if options.stage != formats.REPEAT_STAGE:
        raise NotImplementedError(f"{formats.LATER}: the repeat of stage {options.stage}")
    worlds = worlds_of(formats.REPEAT, options.world_seeds)
    chosen = formats.load(options.settings)
    record = chosen.record
    if record["phase"] != formats.JUDGEMENT or record["rehearsal"] != options.rehearsal:
        raise Refused("--settings are those of the judgement phase of this kind of run")

    problems = formats.calibration_problems(record, Path(options.calibration).read_bytes())
    if not options.rehearsal:
        pair = [Path(options.settings).resolve(), Path(options.calibration).resolve()]
        problems += formats.committed_problems(pair, ROOT)
    problems += _source_problems(options, record)
    for path in options.results:
        problems += _result_problems(path, chosen)
    payloads = [Path(path).read_bytes() for path in options.results]
    measured, unsuccessful = options.ol1_measured == "yes", options.repeat_without_success
    try:
        cells = judged.cells_to_repeat(
            payloads, options.stage, measured=measured, without_success=unsuccessful
        )
    except ValueError as error:
        problems.append(str(error))
    if problems:
        raise Refused("; ".join(problems))
    return {
        **record,
        **_machine(),
        "phase": formats.REPEAT,
        "worlds": {
            world: files.world_sha256(Path(options.worlds_dir) / world) for world in worlds
        },
        formats.REPEAT: {
            "stage": options.stage,
            "cells": [dict(vars(cell)) for cell in cells],
            "judgement_settings_sha256": chosen.sha256,
            "judgement_results_sha256": sorted(hashlib.sha256(one).hexdigest() for one in payloads),
            "ol1_measured": formats.ol1_measured(measured),
            "without_success": formats.without_success(unsuccessful),
        },
    }, None


MAKERS = {
    formats.CALIBRATION: _calibration_settings,
    formats.JUDGEMENT: _judgement_settings,
    formats.REPEAT: _repeat_settings,
}
# 되풀이의 설정을 만들 때만 받는 인자와, 그때는 받지 않는 인자(칸과 값은 판정에서 나온다)
ONLY_REPEAT = ("results", "stage", "ol1_measured", "repeat_without_success")
NOT_IN_REPEAT = ("bases", "k", "aux_batch")
# 되풀이를 돌 때 받지 않는 인자: 설정의 칸과 세계를 줄인다
WHOLE_IN_REPEAT = ("k", "world_seeds")


def _flag(name: str) -> str:
    return "--" + name.replace("_", "-")


def build_settings(options) -> int:
    """실행 설정 파일을 만든다. 저장소에 옮겨 커밋하는 것은 사람이 한다."""
    names = NOT_IN_REPEAT if options.phase == formats.REPEAT else ONLY_REPEAT
    if given := [_flag(name) for name in names if getattr(options, name)]:
        raise Refused(f"the {options.phase} settings do not take {', '.join(given)}")
    out = output_folder(options.out)[0]
    record, calibration = MAKERS[options.phase](options)
    formats.check(record)
    if calibration is not None:
        if problems := formats.calibration_problems(record, calibration):
            raise Refused("; ".join(problems))
    out.mkdir(parents=True, exist_ok=True)
    payload = json_bytes(record, indent=1)
    create_once(out / f"settings-{options.phase}.json", payload)
    if calibration is not None:
        create_once(out / CALIBRATION_NAME, calibration)
    print(json.dumps({"settings_sha256": hashlib.sha256(payload).hexdigest()}), flush=True)
    return 0


# --- 판정과 되풀이 ----------------------------------------------------------------------


def _judge(options, phase: str, **more) -> int:
    """shard를 돌고, 모두 끝났으면 채점한다. `more`는 stage.json에 더 적는 것이다."""
    if options.calibration is None:
        options.calibration = str(Path(options.settings).parent / CALIBRATION_NAME)
    prepared = prepare(options, phase)
    if (prepared.out / "judge").exists():
        raise Refused("the result is already in the output folder")
    record = prepared.record
    whole = _planned_shards(record, _runnable(record), record["worlds"], record["k"])
    shards = _planned_shards(record, prepared.folders, prepared.worlds, prepared.steps)
    if options.shards:
        shards = [one for one in shards if one in options.shards]
    failed = _failed(prepared.run(shards))
    left = plan.remaining(whole, [prepared.out], prepared.settings.sha256)
    if failed or left:
        summary(prepared, whole, failed=failed, remaining=left, scored=False, **more)
        return 1 if failed else 0
    weights = prepared.job["base_dirs"]
    if missing := [base for base in record["bases"] if base not in weights]:
        note = f"{NOT_SCORED}: {', '.join(missing)}"
        summary(prepared, whole, failed=[], remaining=[], scored=False, note=note, **more)
        return 0
    code, _ = pool.judge(
        "judge", "--settings", prepared.job["settings"],
        "--worlds-dir", prepared.job["worlds_dir"],
        "--general-text", prepared.job["general_text"],
        "--calibration", str(Path(options.calibration).resolve()),
        *(f"--weights={base}={folder}" for base, folder in weights.items()),
        "--out", str(prepared.out / "judge"), str(prepared.out),
    )  # fmt: skip
    summary(prepared, whole, failed=failed, remaining=[], scored=code == 0, **more)
    return 0 if code == 0 else 1


def judge(options) -> int:
    return _judge(options, formats.JUDGEMENT)


def repeat(options) -> int:
    return _judge(options, formats.REPEAT, diagnostic_run=tables.DIAGNOSTIC_NOT_RUN)

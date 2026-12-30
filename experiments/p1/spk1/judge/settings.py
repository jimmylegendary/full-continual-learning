"""실행 설정 JSON의 형식과 검사(README.md 7절 「실행 전에 고정할 것」).

파일 하나가 단계 하나(보정 `calibration`, 판정 `judgement`, 되풀이 `repeat`)의 설정이다. 모든 key가
있어야 하고 모르는 key는 거부한다. 그래서 임계값을 적는 자리가 없다(임계는 `limits.py`에만 있다).

    format             SETTINGS_FORMAT
    phase              calibration | judgement | repeat
    rehearsal          무작위 초기화 소형 모델의 리허설인가. 두 기반의 id가 소형 모델일 때만 참이다
    bases              기반 -> {model_id, revision, files{이름: sha256}, chat_template_sha256}
    worlds             세계 id -> 세계 hash
    word_lists         이름을 거르는 낱말 목록의 파일 -> sha256
    general_text       {sources[{title, repository, commit}], sha256, windows 32, window_tokens 256}
    branch             {site}. 자리와 rank의 글자(`down-all-r8`)
    write_settings     toy_world_spec.md 9.3절의 여덟 키. eta는 칸마다 다르므로 null이다
    k                  [1, 3, 10]
    eta                기반 -> {k의 글자: 십진 글자} 또는 「보정 단계에서 걸림」
    calibration_sha256 보정 결과 파일의 sha256
    generation         {main_batch 1, auxiliary_batch, auxiliary_equivalence}
    decode             {strategy greedy, temperature 0, max_new_tokens 16}
    documents          criteria.md와 toy_world_spec.md의 sha256
    code_sha256        코드 경로의 내용 hash
    libraries          python, torch, transformers, safetensors의 판본
    gpu                GPU의 이름

보정 단계에서는 `eta`와 `calibration_sha256`이 null이어야 하고, 세계 hash와 일반 글의 sha256은
null일 수 있다. 판정과 되풀이 단계에서는 어느 것도 null일 수 없다.

되풀이의 설정에는 위의 key에 `repeat` 하나가 더 있다. 사람이 적지 않고 `runner settings --phase repeat`가
판정 설정과 판정 결과에서 만든다. `worlds`는 그 단계의 되풀이 세계 셋이다(리허설은 그 일부여도 된다).

    repeat.stage                      단계 번호. 1만 받는다(2 ~ 4는 뒤 라운드)
    repeat.cells                      되풀이할 칸 [{base, k, site, augmentation, write_method}, ...].
                                      기반, k의 순서이고 겹치지 않는다
    repeat.judgement_settings_sha256  판정 설정 파일의 sha256
    repeat.judgement_results_sha256   칸을 낸 판정 결과 파일들의 sha256. 글자의 순서다
    repeat.ol1_measured               {note: 「사람이 준 값」, value: OL-1의 측정이 끝났는가}
    repeat.without_success            {note, value}. value가 참이면 성공이 아닌 칸도 되풀이한다. 리허설에서만
                                      참일 수 있고 그때 note는 `WITHOUT_SUCCESS`, 아니면 null이다

`auxiliary_equivalence`는 묶음 크기에서 따라 나오는 글자다. 다른 값을 적으면 거부한다.

보정 결과 파일의 형식(쓰는 쪽은 `runs.calibration_file`):

    format, rehearsal, settings_sha256, code_sha256     보정한 설정과 코드
    world, world_sha256, general_text_sha256            shard의 config.json에서 읽은 것
    models             기반 -> {revision, files{이름: sha256}}. 관문에 걸린 기반도 있다
    write_settings     쓰기 설정에서 eta를 뺀 일곱 키
    bases              기반 -> {gate, k}. 값의 검사는 `eta.py`에 있다

판정 설정과 코드, 일반 글, 기반의 revision과 files, 쓰기 설정이 같은 보정 결과만 쓴다. `world`는 등록한
보정 세계(`CAL_WORLDS`)이고 `world_sha256`과 `settings_sha256`은 sha256의 꼴이어야 한다. 그 두 값이 실제
세계와 설정의 것인지는 보정 결과를 만들 때 견주고 여기서는 다시 견주지 않는다. 두 파일 모두 NaN,
Infinity와 float64에서 넘치는 수를 거부한다.

문서가 비워 둔 것과 여기서 정한 것:

- 실제 설정의 기반마다의 files에는 등록한 여섯 파일(`ids.BASES`)이 그 이름과 sha256으로 모두 있어야 한다.
  모델 폴더에 함께 있는 다른 파일이 더 적혀 있어도 되고, 그 값은 등록한 것과 견주지 않는다.
- shard가 적은 `counts_as_evidence`가 설정의 것(리허설이 아니면 참)과 다르면 설정이 등록한 것과 다른
  것이다(순서 1). 적지 않은 shard는 견주지 않는다.
- 판정 단계의 실제 설정은 두 기반, 세 판정 세계, k 셋을 모두 적는다. 리허설은 그 일부여도 된다.
- 설정의 라이브러리 판본이나 GPU가 shard의 manifest와 다르면 설정이 등록한 것과 다른 것이다(순서 1).
  견주는 라이브러리는 등록한 넷뿐이다(`registered_libraries`). 그 밖의 이름이 더 적힌 것은 문제가 아니다.
- 일반 글의 출처는 README.md 7절의 두 권만 받는다. 리허설에서는 다른 글이어도 된다.
- 리허설에서는 관문에 걸린 기반에도 η를 적는다(`eta.chosen_etas`의 까닭과 같다).
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from experiments.p1.spk1.common import codehash, ids, rows
from experiments.p1.spk1.judge import eta as eta_rules
from experiments.p1.spk1.judge import limits
from experiments.p1.spk1.judge.cell import Cell
from experiments.p1.spk1.toy_world import bank, files, names
from fcl.runtime.manifest import LIBRARY_ALLOWLIST, sha256_file
from fcl.runtime.remote.codecheck import CodeCheckError, read_record

SETTINGS_FORMAT = "spk1-settings-1"
CALIBRATION_FORMAT = "spk1-calibration-1"
CALIBRATION, JUDGEMENT, REPEAT = "calibration", "judgement", "repeat"
LATER = "뒤 라운드"

CRITERIA = codehash.CRITERIA_DOCUMENT
SPEC = "experiments/p1/spk1/toy_world_spec.md"
DOCUMENTS = (CRITERIA, SPEC)

STEPS = [1, 3, 10]
CAL_WORLDS = (ids.world_id("cal", bank.CAL_SEED),)
JUDGEMENT_WORLDS = tuple(ids.world_id("main", seed) for seed in bank.JUDGEMENT_SEEDS)
# 단계 1의 되풀이 세계: 되풀이 세계 가운데 앞의 셋(criteria.md 5.3절)
REPEAT_WORLDS = tuple(ids.world_id("main", seed) for seed in bank.REPEAT_SEEDS[:3])
DECODE = {"strategy": "greedy", "temperature": 0, "max_new_tokens": rows.MAX_NEW_TOKENS}
# README.md 7절 「일반 글」
GENERAL_TEXT_SOURCES = [
    {
        "title": "Pride and Prejudice",
        "repository": "standardebooks/jane-austen_pride-and-prejudice",
        "commit": "91ffbebc833e7e4d06730afbb81a6024dc92e7cc",
    },
    {
        "title": "The Origin of Species",
        "repository": "standardebooks/charles-darwin_the-origin-of-species",
        "commit": "89ee3f1a6fb4eaa9c67fc80444ec69d12e0b4716",
    },
]
# 쓰기 설정의 수치의 이름 -> 모델을 올릴 때의 이름
MODEL_DTYPES = {"fp32": "float32"}
SERIAL = "직렬"
UNCHECKED_BATCH = "직렬과의 동등성 미확인"

KEYS = (
    "format", "phase", "rehearsal", "bases", "worlds", "word_lists", "general_text", "branch",
    "write_settings", "k", "eta", "calibration_sha256", "generation", "decode", "documents",
    "code_sha256", "libraries", "gpu",
)  # fmt: skip
# 되풀이 설정에만 있는 key `repeat`(단계의 이름과 같은 글자) 아래의 key
REPEAT_KEYS = (
    "stage", "cells", "judgement_settings_sha256", "judgement_results_sha256", "ol1_measured",
    "without_success",
)  # fmt: skip
REPEAT_STAGE = 1  # 되풀이를 도는 단계. 나머지는 뒤 라운드다
GIVEN = "사람이 준 값"
WITHOUT_SUCCESS = "리허설이라 성공이 아닌 칸도 되풀이한다"
_SHA256 = re.compile(r"[0-9a-f]{64}")
_COMMIT = re.compile(r"[0-9a-f]{40}")


class SettingsError(ValueError):
    """설정이 형식에 맞지 않거나 이 단계에서 쓸 수 없다."""


# --- 형식 ----------------------------------------------------------------------------


def _keys(record, expected: Iterable[str], what: str) -> None:
    if not isinstance(record, Mapping) or set(record) != set(expected):
        found = sorted(record) if isinstance(record, Mapping) else type(record).__name__
        raise SettingsError(f"{what}: exactly the keys {sorted(expected)}, not {found}")


def is_sha256(value) -> bool:
    return isinstance(value, str) and _SHA256.fullmatch(value) is not None


def _sha(value, what: str) -> None:
    if not is_sha256(value):
        raise SettingsError(f"{what}: a sha256 is required")


def _text(value, what: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise SettingsError(f"{what}: a non-empty string is required")


def _shas(record, what: str) -> None:
    if not isinstance(record, Mapping) or not record:
        raise SettingsError(f"{what}: names and their sha256")
    for name, value in record.items():
        _sha(value, f"{what}.{name}")


def _file_problems(bases: Mapping) -> list[str]:
    """등록한 파일이 기반마다 모두 있고 값이 같은가. 등록하지 않은 이름이 더 있는 것은 보지 않는다."""
    return [
        f"등록한 기반 파일과 다르다: {key}의 {name}({'sha256이 다르다' if name in found else '없다'})"
        for key, base in bases.items()
        for found in [base["files"]]
        for name, registered in ids.BASES[key].files.items()
        if found.get(name) != registered
    ]


def _check_bases(settings: Mapping) -> None:
    bases, rehearsal = settings["bases"], settings["rehearsal"]
    if type(rehearsal) is not bool:
        raise SettingsError("rehearsal: true or false")
    if not isinstance(bases, Mapping) or not bases or not set(bases) <= set(ids.BASES):
        raise SettingsError(f"bases: {sorted(ids.BASES)}")
    if not rehearsal and set(bases) != set(ids.BASES):
        raise SettingsError(f"bases: both of {sorted(ids.BASES)} are registered")
    for key, base in bases.items():
        _keys(base, ("model_id", "revision", "files", "chat_template_sha256"), f"bases.{key}")
        expected = (ids.TINY_MODEL_ID, ids.TINY_MODEL_REVISION)
        if not rehearsal:
            expected = (ids.BASES[key].model_id, ids.BASES[key].revision)
        if (base["model_id"], base["revision"]) != expected:
            raise SettingsError(f"bases.{key}: the model of this run is {expected}")
        _shas(base["files"], f"bases.{key}.files")
        if "tokenizer.json" not in base["files"]:
            raise SettingsError(f"bases.{key}.files: tokenizer.json is missing")
        _sha(base["chat_template_sha256"], f"bases.{key}.chat_template_sha256")
    if not rehearsal and (problems := _file_problems(bases)):
        raise SettingsError("; ".join(problems))


def ol1_measured(value: bool) -> dict:
    return {"note": GIVEN, "value": value}


def without_success(value: bool) -> dict:
    return {"note": WITHOUT_SUCCESS if value else None, "value": value}


def _flagged(given, made: Callable[[bool], dict], what: str) -> bool:
    """참·거짓과, 거기서 따라 나오는 글자. `made`가 그 둘을 적는 꼴이다."""
    _keys(given, ("note", "value"), what)
    value = given["value"]
    if type(value) is not bool:
        raise SettingsError(f"{what}.value: true or false")
    if given != made(value):
        raise SettingsError(f"{what}: write {made(value)}")
    return value


def _check_repeat(settings: Mapping) -> None:
    """`repeat`에서 칸의 목록을 뺀 것."""
    repeat = settings["repeat"]
    _keys(repeat, REPEAT_KEYS, "repeat")
    stage = repeat["stage"]
    if type(stage) is not int or stage not in range(1, 5):
        raise SettingsError(f"repeat.stage: {REPEAT_STAGE}")
    if stage != REPEAT_STAGE:
        raise NotImplementedError(f"{LATER}: the repeat of stage {stage}")
    _sha(repeat["judgement_settings_sha256"], "repeat.judgement_settings_sha256")
    results = repeat["judgement_results_sha256"]
    if not isinstance(results, list) or not results:
        raise SettingsError("repeat.judgement_results_sha256: the sha256 of every result file")
    for value in results:
        _sha(value, "repeat.judgement_results_sha256")
    if results != sorted(set(results)):
        raise SettingsError("repeat.judgement_results_sha256: sorted, each file once")
    _flagged(repeat["ol1_measured"], ol1_measured, "repeat.ol1_measured")
    unsuccessful = _flagged(repeat["without_success"], without_success, "repeat.without_success")
    if unsuccessful and not settings["rehearsal"]:
        raise SettingsError("repeat.without_success: only a rehearsal repeats without a success")


def _check_repeat_cells(settings: Mapping) -> None:
    """되풀이할 칸: 단계 1의 칸이고, 그 기반과 k가 이 설정에서 판정한 것이다."""
    listed = settings["repeat"]["cells"]
    if not isinstance(listed, list) or not listed:
        raise SettingsError("repeat.cells: a list of the cells to run again")
    found = []
    for one in listed:
        _keys(one, Cell.__dataclass_fields__, "repeat.cells")
        if any(type(value) is not (int if name == "k" else str) for name, value in one.items()):
            raise SettingsError(f"repeat.cells: not a cell: {dict(one)}")
        cell = Cell(**one)
        if cell != Cell(cell.base, cell.k):  # 자리, 증강, 쓰기 방식의 기본값이 단계 1의 것이다
            raise NotImplementedError(f"{LATER}: the repeat of {dict(one)}")
        if cell.base not in runnable_bases(settings):
            raise SettingsError(f"repeat.cells: {cell.base} has no step size in the settings")
        if cell.k not in settings["k"]:
            raise SettingsError(f"repeat.cells: k = {cell.k} is not in the settings")
        found.append(cell)
    if found != [Cell(b, k) for b in ids.BASES for k in STEPS if Cell(b, k) in found]:
        raise SettingsError("repeat.cells: each cell once, in the order of the base and k")


def _check_worlds(settings: Mapping) -> None:
    worlds = settings["worlds"]
    if not isinstance(worlds, Mapping) or not worlds:
        raise SettingsError("worlds: world ids and their hashes")
    registered = {
        CALIBRATION: CAL_WORLDS, JUDGEMENT: JUDGEMENT_WORLDS, REPEAT: REPEAT_WORLDS,
    }[settings["phase"]]  # fmt: skip
    for name in worlds:
        try:
            world = ids.parse_world_id(name)
        except ValueError as error:
            raise SettingsError(f"worlds: {error}") from None
        if name not in registered:
            if (world.split == "main" and world.seed not in bank.JUDGEMENT_SEEDS) or (
                world.split == "train"
            ):
                raise NotImplementedError(f"{LATER}: {name}")
            raise SettingsError(f"worlds: {name} is not a world of the {settings['phase']} phase")
    if not settings["rehearsal"] and set(worlds) != set(registered):
        raise SettingsError(f"worlds: all of {registered}")


def _check_general_text(settings: Mapping) -> None:
    text = settings["general_text"]
    _keys(text, ("sources", "sha256", "windows", "window_tokens"), "general_text")
    if not isinstance(text["sources"], list) or not text["sources"]:
        raise SettingsError("general_text.sources: a list of books")
    for source in text["sources"]:
        _keys(source, ("title", "repository", "commit"), "general_text.sources")
        _text(source["title"], "general_text.sources.title")
        _text(source["repository"], "general_text.sources.repository")
        if not isinstance(source["commit"], str) or not _COMMIT.fullmatch(source["commit"]):
            raise SettingsError("general_text.sources.commit: 40 hexadecimal digits")
    if not settings["rehearsal"] and text["sources"] != GENERAL_TEXT_SOURCES:
        raise SettingsError("general_text.sources: the two registered books and their commits")
    if (text["windows"], text["window_tokens"]) != (limits.WINDOWS, limits.WINDOW_TOKENS):
        raise SettingsError(
            f"general_text: {limits.WINDOWS} windows of {limits.WINDOW_TOKENS} tokens"
        )


def _check_branch(settings: Mapping) -> None:
    _keys(settings["branch"], ("site",), "branch")
    if settings["branch"]["site"] != ids.SITE_DOWN_ALL_R8:
        raise NotImplementedError(f"{LATER}: the branch {settings['branch']['site']!r}")
    write = settings["write_settings"]
    _keys(write, ids.WRITE_SETTING_KEYS, "write_settings")
    if write["augmentation"] != "none" or write["write_method"] != "untrained":
        raise NotImplementedError(f"{LATER}: augmentation and OL-1")
    if write["eta"] is not None:
        raise SettingsError("write_settings.eta: null, the step size is in `eta` for each cell")
    try:
        checked = ids.check_write_settings({**write, "eta": 1.0})
    except ValueError as error:
        raise SettingsError(str(error)) from None
    if checked != (registered := ids.write_settings(eta=1.0)):
        raise SettingsError(f"write_settings: the registered values are {registered}")
    steps = settings["k"]
    if settings["rehearsal"]:
        valid = isinstance(steps, list) and steps and steps == [k for k in STEPS if k in steps]
    else:
        valid = steps == STEPS
    if not valid or any(type(k) is not int for k in steps):
        raise SettingsError(f"k: {STEPS}")


def eta_problem(text) -> str | None:
    """설정에 적는 η의 글자가 아니면 그 까닭. 값이 보정이 고른 것인지는 보지 않는다."""
    if (value := eta_rules.read_eta(text)) is None:
        return "a decimal string is required"
    written = eta_rules.decimal_text(value)
    return None if text == written else f"write {written}"


def _check_eta(settings: Mapping) -> None:
    chosen = settings["eta"]
    _keys(chosen, settings["bases"], "eta")
    for base, steps in chosen.items():
        if steps == eta_rules.STOPPED_AT_GATE:
            continue
        _keys(steps, map(str, settings["k"]), f"eta.{base}")
        for k, text in steps.items():
            if problem := eta_problem(text):
                raise SettingsError(f"eta.{base}.{k}: {problem}")
    if not runnable_bases(settings):
        raise SettingsError("eta: every base was stopped at the gate, there is nothing to judge")


def _check_generation(settings: Mapping) -> None:
    generation = settings["generation"]
    _keys(generation, ("main_batch", "auxiliary_batch", "auxiliary_equivalence"), "generation")
    batch = generation["auxiliary_batch"]
    if type(generation["main_batch"]) is not int or generation["main_batch"] != 1:
        raise SettingsError("generation.main_batch: the main questions are always asked one by one")
    if type(batch) is not int or batch < 1:
        raise SettingsError("generation.auxiliary_batch: a positive integer")
    if generation["auxiliary_equivalence"] != equivalence(batch):
        raise SettingsError(f"generation.auxiliary_equivalence: write {equivalence(batch)!r}")
    if settings["decode"] != DECODE:
        raise SettingsError(f"decode: {DECODE}")


def equivalence(auxiliary_batch: int) -> str:
    return SERIAL if auxiliary_batch == 1 else UNCHECKED_BATCH


def check(settings: Mapping) -> None:
    """형식을 검사한다. 이 라운드가 돌리지 않는 것을 고르면 NotImplementedError다."""
    repeating = isinstance(settings, Mapping) and settings.get("phase") == REPEAT
    _keys(settings, (*KEYS, REPEAT) if repeating else KEYS, "settings")
    if settings["format"] != SETTINGS_FORMAT:
        raise SettingsError(f"format: {SETTINGS_FORMAT}")
    if settings["phase"] not in (CALIBRATION, JUDGEMENT, REPEAT):
        raise SettingsError(f"phase: {CALIBRATION}, {JUDGEMENT} or {REPEAT}")
    _check_bases(settings)
    if repeating:
        _check_repeat(settings)
    _check_worlds(settings)
    _shas(settings["word_lists"], "word_lists")
    _check_general_text(settings)
    _check_branch(settings)
    _check_generation(settings)
    _keys(settings["documents"], DOCUMENTS, "documents")
    _shas(settings["documents"], "documents")
    _sha(settings["code_sha256"], "code_sha256")
    _keys(settings["libraries"], LIBRARY_ALLOWLIST, "libraries")
    for name, version in settings["libraries"].items():
        _text(version, f"libraries.{name}")
    if settings["gpu"] is not None or not settings["rehearsal"]:
        _text(settings["gpu"], "gpu")

    hashes = {f"worlds.{name}": value for name, value in settings["worlds"].items()}
    hashes["general_text.sha256"] = settings["general_text"]["sha256"]
    if settings["phase"] == CALIBRATION:
        if settings["eta"] is not None or settings["calibration_sha256"] is not None:
            raise SettingsError("eta and calibration_sha256: null before the calibration")
        hashes = {name: value for name, value in hashes.items() if value is not None}
    else:
        if settings["eta"] is None:
            raise SettingsError(f"eta: the {settings['phase']} phase needs the chosen step sizes")
        _check_eta(settings)
        if repeating:
            _check_repeat_cells(settings)
        hashes["calibration_sha256"] = settings["calibration_sha256"]
    for name, value in hashes.items():
        _sha(value, name)


def runnable_bases(settings: Mapping) -> list[str]:
    """판정과 되풀이 단계에서 돌 수 있는 기반. 관문에 걸린 기반은 빠진다."""
    return [b for b, steps in settings["eta"].items() if steps != eta_rules.STOPPED_AT_GATE]


def require_base(settings: Mapping, base: str) -> None:
    """이 기반의 실행을 시작해도 되는가. 관문에 걸린 기반이면 거부한다."""
    if base not in settings["bases"]:
        raise SettingsError(f"{base} is not in the settings")
    if settings["phase"] != CALIBRATION and base not in runnable_bases(settings):
        raise SettingsError(f"{base}: {eta_rules.STOPPED_AT_GATE}. 판정 세계를 돌리지 않는다")


# --- 파일 ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Settings:
    record: dict
    sha256: str  # 파일의 bytes 그대로에서 낸다


def _unique(pairs):
    record = dict(pairs)
    if len(record) != len(pairs):
        raise SettingsError("a key is repeated")
    return record


def _constant(text: str):
    raise SettingsError(f"the file has {text}")


def _finite(kind: type) -> Callable[[str], int | float]:
    """`1e309`처럼 float64에서 무한이 되는 글자를 거부하고 읽는다."""

    def read(text: str) -> int | float:
        if not math.isfinite(float(text)):
            raise SettingsError(f"the file has {text[:20]}, which is not finite in float64")
        return kind(text)

    return read


def parse(payload: bytes) -> dict:
    hooks = {"parse_constant": _constant, "parse_float": _finite(float), "parse_int": _finite(int)}
    try:
        return json.loads(payload, object_pairs_hook=_unique, **hooks)
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise SettingsError(f"not JSON: {error}") from None


def load(path: str | os.PathLike) -> Settings:
    payload = Path(path).read_bytes()
    record = parse(payload)
    check(record)
    return Settings(record, hashlib.sha256(payload).hexdigest())


# --- (가) 동기화된 커밋의 파일인가 ----------------------------------------------------------------


def committed_problems(
    paths: Iterable[str | os.PathLike], root: str | os.PathLike = codehash.REPO_ROOT
) -> list[str]:
    """설정 파일과 보정 결과 파일이 `root`의 커밋에 있는 것과 같은가. 같으면 빈 목록이다.

    `.git`이 있으면 추적 중이고 HEAD의 내용과 같아야 한다. 없으면 `SYNC.json`의 files에 있고
    sha256이 같아야 한다.
    """
    root = Path(root).resolve()
    has_git = os.path.lexists(root / ".git")
    if has_git:
        tracked = set(codehash.git(root, "ls-files", "-z").decode("utf-8").split("\0"))
    else:
        try:
            synced = read_record(root).get("files")
        except CodeCheckError as error:
            return [f"no .git and {error}"]
        if not isinstance(synced, dict):
            return ["no .git and the synced commit has no file list"]
    problems = []
    for given in paths:
        path = (root / given).resolve()
        try:
            name = path.relative_to(root).as_posix()
        except ValueError:
            problems.append(f"{path.name} is outside the code folder")
            continue
        if not path.is_file():
            problems.append(f"{name} is not a file")
        elif has_git:
            if name not in tracked:
                problems.append(f"{name} is not tracked")
                continue
            try:
                committed = codehash.git(root, "cat-file", "blob", f"HEAD:{name}")
            except codehash.CodeHashError:
                problems.append(f"{name} is not in HEAD")
                continue
            if committed != path.read_bytes():
                problems.append(f"{name} differs from HEAD")
        elif name not in synced:
            problems.append(f"{name} is not in the synced commit")
        elif synced[name] != sha256_file(path):
            problems.append(f"{name} differs from the synced commit")
    return problems


# --- (나) 보정 결과와 η ------------------------------------------------------------------


def without_eta(write_settings: Mapping) -> dict:
    """쓰기 설정에서 칸마다 다른 eta를 뺀 일곱 키."""
    return {name: value for name, value in write_settings.items() if name != "eta"}


def read_calibration(payload: bytes) -> dict:
    record = parse(payload)
    if (
        not isinstance(record, Mapping)
        or record.get("format") != CALIBRATION_FORMAT
        or not isinstance(record.get("bases"), Mapping)
    ):
        raise SettingsError(f"the calibration file is not in the format {CALIBRATION_FORMAT}")
    return record


def chosen_steps(record: Mapping, base: str, ks: Iterable[int], *, rehearsal: bool) -> dict | str:
    """보정 결과에서 다시 셈한 한 기반의 η. 설정의 `eta`에 적는 꼴이다.

    값이 말이 되지 않거나 발산 목록에 그 기반, k, η의 것이 아닌 가지가 있거나 돌지 않은 η가 있으면
    SettingsError다.
    """
    try:
        found = eta_rules.chosen_etas(record["bases"][base], ks, rehearsal=rehearsal)
        eta_rules.check_branches(record["bases"][base], base, record.get("write_settings"))
    except (eta_rules.Incomplete, eta_rules.RecordError) as error:
        raise SettingsError(f"{base}: {error}") from None
    return found if isinstance(found, str) else {str(k): text for k, text in found.items()}


def _origin_problems(settings: Mapping, record: Mapping) -> list[str]:
    """보정이 판정 설정과 같은 코드, 일반 글, 기반, 쓰기 설정으로 돈 것인가. 빠진 것도 다른 것이다."""
    models = record.get("models")
    pairs = [
        ("코드 경로의 내용 hash", settings["code_sha256"], record.get("code_sha256")),
        ("일반 글", settings["general_text"]["sha256"], record.get("general_text_sha256")),
        ("쓰기 설정", without_eta(settings["write_settings"]), record.get("write_settings")),
    ]
    for base, registered in settings["bases"].items():
        found = models.get(base) if isinstance(models, Mapping) else None
        found = found if isinstance(found, Mapping) else {}
        pairs += [
            (f"{base}의 revision", registered["revision"], found.get("revision")),
            (f"{base}의 파일", dict(registered["files"]), found.get("files")),
        ]
    return [text for what, *pair in pairs for text in differs(f"보정 결과의 {what}", *pair)]


def _measured_problems(record: Mapping) -> list[str]:
    """보정 결과에 적힌 세계가 등록한 것이고 세계와 설정의 sha256이 sha256의 꼴인가."""
    problems = []
    if record.get("world") not in CAL_WORLDS:
        problems.append(f"보정 결과의 세계가 등록한 보정 세계가 아니다: {record.get('world')!r}")
    for name, what in (("world_sha256", "세계"), ("settings_sha256", "설정")):
        if not is_sha256(record.get(name)):
            problems.append(f"보정 결과의 {what}의 sha256이 sha256의 꼴이 아니다: {record.get(name)!r}")
    return problems


def calibration_problems(settings: Mapping, payload: bytes) -> list[str]:
    """보정 결과 파일의 bytes가 설정의 sha256과 같고, 그 보정이 등록한 보정 세계에서 이 설정과 같은
    조건으로 돈 것이며, 거기서 다시 셈한 η가 설정의 η와 같은가."""
    digest = hashlib.sha256(payload).hexdigest()
    if digest != settings["calibration_sha256"]:
        return ["the calibration file is not the one in the settings"]
    try:
        record = read_calibration(payload)
    except SettingsError as error:
        return [str(error)]
    if record.get("rehearsal") is not settings["rehearsal"]:
        return ["a rehearsal and a registered run do not share a calibration"]
    problems = [*_measured_problems(record), *_origin_problems(settings, record)]
    for base, written in settings["eta"].items():
        if base not in record["bases"]:
            problems.append(f"{base}: no calibration")
            continue
        try:
            found = chosen_steps(record, base, settings["k"], rehearsal=settings["rehearsal"])
        except SettingsError as error:
            problems.append(str(error))
            continue
        if found != written:
            problems.append(f"{base}: the calibration gives {found}, the settings have {written}")
    return problems


# --- 실제 파일과의 대조(순서 1) --------------------------------------------------------------


def differs(what: str, registered, found) -> list[str]:
    return [] if registered == found else [f"{what}이(가) 설정에 등록한 것과 다르다"]


def registered_libraries(found: Mapping[str, str | None]) -> dict[str, str | None]:
    """설정과 견주는 라이브러리의 판본. 등록한 이름만 그 차례로 적고, 없으면 None이다."""
    return {name: found.get(name) for name in LIBRARY_ALLOWLIST}


def source_problems(
    settings: Mapping,
    worlds_dir: str | os.PathLike,
    general_text: str | os.PathLike,
    root: str | os.PathLike = codehash.REPO_ROOT,
) -> list[str]:
    """등록 문서, 코드 경로, 낱말 목록, 세계, 일반 글의 실제 sha256이 설정과 같은가.

    `worlds_dir`은 세계 폴더들이 바로 아래에 있는 폴더다. null로 남긴 값(보정 단계)은 견주지 않는다.
    """
    root = Path(root)
    problems = []
    for name, registered in settings["documents"].items():
        problems += differs(Path(name).name, registered, sha256_file(root / name))
    problems += differs(
        "코드 경로의 내용 hash", settings["code_sha256"], codehash.code_sha256(root)
    )
    record = names.lists()[1]
    actual = {name: record[name]["sha256"] for name in (names.WORDS, names.GIVEN_NAMES)}
    problems += differs("낱말 목록", dict(settings["word_lists"]), actual)
    for name, registered in settings["worlds"].items():
        if registered is not None:
            found = files.world_sha256(Path(worlds_dir) / name)
            problems += differs(f"세계 {name}", registered, found)
    if (registered := settings["general_text"]["sha256"]) is not None:
        problems += differs("일반 글", registered, sha256_file(general_text))
    return problems


def weight_problems(settings: Mapping, base: str, folder: str | os.PathLike) -> list[str]:
    """모델 폴더의 실제 파일이 설정에 적힌 것과 같은가. 가중치를 올리지 않는다."""
    registered = settings["bases"][base]["files"]
    folder = Path(folder)
    found = {
        path.name: sha256_file(path)
        for path in folder.iterdir()
        if path.is_file() and not path.name.startswith(".")
    }
    return differs(f"{base}의 가중치와 tokenizer 파일", dict(registered), found)


def shard_problems(settings: Settings, base: str, config: Mapping, manifest: Mapping) -> list[str]:
    """shard가 config.json과 manifest.json에 기록한 것이 설정과 같은가.

    세계 hash는 세계가 있는 shard에서, 일반 글의 sha256은 적은 shard에서 견준다(`runs.py`).
    """
    record = settings.record
    registered, model = record["bases"][base], config["model"]
    environment = manifest["environment"]
    pairs = [
        ("설정", settings.sha256, config["settings_sha256"]),
        ("코드 경로의 내용 hash", record["code_sha256"], config["code_sha256"]),
        ("criteria.md", record["documents"][CRITERIA], config.get("criteria_sha256")),
        ("toy_world_spec.md", record["documents"][SPEC], config.get("toy_world_spec_sha256")),
        ("모델 id", registered["model_id"], model["id"]),
        ("모델 revision", registered["revision"], model["revision"]),
        ("가중치와 tokenizer 파일", dict(registered["files"]), model["files"]),
        ("chat template", registered["chat_template_sha256"], model["chat_template_sha256"]),
        ("수치의 종류", MODEL_DTYPES[record["write_settings"]["dtype"]], model["dtype"]),
        (
            "보조 생성의 묶음 크기",
            record["generation"]["auxiliary_batch"],
            config.get("question_batch", 1),
        ),
        (
            "라이브러리 판본",
            dict(record["libraries"]),
            registered_libraries(environment["libraries"]),
        ),
        ("GPU", record["gpu"], environment["gpu_model"]),
    ]
    evidence = not record["rehearsal"]
    same = config.get("counts_as_evidence", evidence) is evidence
    pairs.append(("근거 여부(counts_as_evidence)", True, same))
    return [text for pair in pairs for text in differs(*pair)]

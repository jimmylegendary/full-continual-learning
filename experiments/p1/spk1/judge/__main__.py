"""저장된 출력을 채점하고 칸마다 판정한다. 모델을 올리지 않는다.

    python -m experiments.p1.spk1.judge score --worlds-dir <폴더> --out <파일> <run 폴더>...
    python -m experiments.p1.spk1.judge judge --settings <파일> --worlds-dir <폴더>
        --general-text <파일> --calibration <파일> --weights <기반>=<모델 폴더>...
        --out <폴더> <run 폴더>...
    python -m experiments.p1.spk1.judge eta --settings <파일> --worlds-dir <폴더>
        --general-text <파일> [--out <파일>] <run 폴더>...

- `score`: 답마다의 표지를 한 줄씩 적는다. 답 행이 그 shard의 것이 아니면 적지 않고 끝낸다. 줄마다
  `mark`(리허설 shard면 「리허설(근거 아님)」, 아니면 null)와 `counts_as_evidence`가 있다.
- `judge`: 판정이나 되풀이의 shard를 모아 result.json과 tables.md를 만든다. 인스턴스가 바뀌었으면 run
  폴더를 모두 준다. `--calibration`의 보정 결과가 설정과 맞는지 보고, 관문에 걸린 조건과 그 파일의
  sha256을 결과에 적는다. 없으면 판정하지 않는다. 리허설에서는 주지 않아도 되고, 그때는 결과에
  「보정 대조 없음」을 적는다. `--weights`는 그 폴더의 파일의 sha256을 설정과 견준다(올리지 않는다).
  설정의 기반마다 한 번씩 주어야 하고, 보정 단계에서 걸린 기반도 마찬가지다. 하나라도 없으면 판정하지
  않는다. 리허설에서는 주지 않아도 된다. 그때는 shard가 적재할 때 기록한 sha256만 견주고, 기반마다
  어느 쪽이었는지를 result.json에 적는다.
  되풀이 설정(`phase`가 `repeat`)을 주면 설정에 적힌 칸만 설정의 세계로 판정해 `repeats`와 표 D에 적는다.
  판정 세계의 칸과 묶음은 비운다. 칸이 없는 기반의 `--weights`도 있어야 하고, 그 폴더가 설정과 다르면 적을
  칸이 없으므로 판정하지 않는다.
- `eta`: 보정 단계의 shard에서 다음에 돌릴 η나 고른 값을 표준 출력에 JSON으로 쓴다. 준 세계 폴더와
  일반 글 파일이 shard가 쓴 것이 아니면 고르지 않고 멈춘다(설정의 값이 null이어도 본다). 다 돌았으면
  커밋할 보정 결과를 `--out`에 쓴다. 규칙이 돌리라고 하지 않은 η의 실행 단위가 있으면 고르는 데 쓰지 않고
  그 기반의 `unplanned`에 k마다 적는다. 표준 출력의 JSON에는 설정이 리허설인지에 따른 `mark`와
  `counts_as_evidence`가 언제나 있다.

종료 코드: `score`와 `judge`는 산출물을 냈으면 0이다(판정이 무엇인지와 상관없다). `eta`는 고르기가
끝났으면 0, 더 돌릴 것이 있으면 3, 재는 쪽의 오류나 설정과의 어긋남으로 멈췄으면 1이다. 어느 것이나
인자가 틀렸거나 파일을 읽을 수 없거나 형식에 맞지 않거나, 세계 폴더의 조각, 질문이 놓인 자리, 질문의 수가
등록한 것과 다르면 2다. 산출물은 git 작업 트리 밖에만 쓰고 이미 있는 파일에는 쓰지 않는다.

임계값을 바꾸는 인자는 없다. 「SPK-1 전체」는 언제나 NOT RUN이다(criteria.md 5.1절).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from experiments.p1.spk1.common import rows
from experiments.p1.spk1.common.codehash import CodeHashError
from experiments.p1.spk1.common.shard import ShardError, check_output_root
from experiments.p1.spk1.judge import eta, runs, settings, tables
from experiments.p1.spk1.toy_world.files import json_bytes
from fcl.runtime.manifest import ManifestError


ERRORS = (
    OSError, ValueError, KeyError, NotImplementedError, ShardError, CodeHashError, ManifestError
)  # fmt: skip


def _output(path: str) -> Path:
    path = Path(path)
    check_output_root(path.parent)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def score(options) -> int:
    found = runs.collect(options.run)
    names = sorted({key.world for key in found.finished if key.world is not None})
    worlds = runs.load_worlds(names, options.worlds_dir)
    lines = map(json_bytes, runs.score_rows(worlds, found))
    rows.create_once(_output(options.out), b"".join(lines))
    return 0


def _weights(chosen: settings.Settings, given: list[str]) -> dict[str, list[str]]:
    """`<기반>=<모델 폴더>`들 -> 기반마다의 어긋난 것."""
    found = {}
    for one in given:
        base, _, folder = one.partition("=")
        if base not in chosen.record["bases"] or not folder or base in found:
            raise settings.SettingsError(f"--weights: <base>=<folder> once a base, not {base!r}")
        found[base] = settings.weight_problems(chosen.record, base, folder)
    missing = sorted(set(chosen.record["bases"]) - set(found))
    if missing and not chosen.record["rehearsal"]:
        raise settings.SettingsError(f"--weights is missing for {missing}: nothing is judged")
    return found


def judge(options) -> int:
    out = check_output_root(options.out)
    chosen = settings.load(options.settings)
    repeating = chosen.record["phase"] == settings.REPEAT
    if chosen.record["phase"] != settings.JUDGEMENT and not repeating:
        raise settings.SettingsError("the settings are not of the judgement phase or of a repeat")
    calibration = compared = None
    if options.calibration is not None:
        payload = Path(options.calibration).read_bytes()
        if problems := settings.calibration_problems(chosen.record, payload):
            raise settings.SettingsError("; ".join(problems))
        calibration = settings.read_calibration(payload)
        compared = hashlib.sha256(payload).hexdigest()
    elif not chosen.record["rehearsal"]:
        raise settings.SettingsError("--calibration is missing: nothing is judged")
    problems = settings.source_problems(chosen.record, options.worlds_dir, options.general_text)
    found = runs.collect(options.run)
    worlds = runs.load_worlds(chosen.record["worlds"], options.worlds_dir)
    problems += runs.plan_problems(worlds)
    weights = _weights(chosen, options.weights)
    if repeating:
        repeated = {cell.base for cell in runs.planned_cells(chosen.record)}
        apart = [one for base, listed in weights.items() if base not in repeated for one in listed]
        if apart:
            raise settings.SettingsError("; ".join(apart))
    outcomes = runs.judge(chosen, worlds, found, problems, calibration, weights)
    record = tables.result(
        chosen,
        [] if repeating else outcomes,
        found,
        problems=problems,
        repeats=outcomes if repeating else (),
        weights=weights,
        calibration=compared,
    )
    out.mkdir(parents=True, exist_ok=True)
    rows.create_once(out / "result.json", json_bytes(record, indent=1))
    rows.create_once(out / "tables.md", tables.markdown(record).encode("utf-8"))
    return 0


def _eta_state(bases: dict) -> tuple[dict, bool]:
    """(표준 출력에 쓸 기반마다의 상태, 다 돌았는가)."""
    shown, complete = {}, True
    for base, found in bases.items():
        if found is None:
            shown[base], complete = {"to_run": "base와 ctx"}, False
            continue
        shown[base] = {"gate": found["gate"]}
        if found["gate"]["conditions"]:
            shown[base]["state"] = eta.STOPPED_AT_GATE
        if found["k"]:
            to_run = {k: step["to_run"] for k, step in found["k"].items()}
            shown[base]["to_run"] = to_run
            shown[base]["eta"] = {k: step["chosen"] for k, step in found["k"].items()}
            unplanned = {k: step["unplanned"] for k, step in found["k"].items()}
            if any(unplanned.values()):
                shown[base]["unplanned"] = {k: etas for k, etas in unplanned.items() if etas}
            complete = complete and not any(to_run.values())
    return shown, complete


def choose_eta(options) -> int:
    chosen = settings.load(options.settings)
    if chosen.record["phase"] != settings.CALIBRATION:
        raise settings.SettingsError("the settings are not of the calibration phase")
    problems = settings.source_problems(chosen.record, options.worlds_dir, options.general_text)
    found = runs.collect(options.run)
    worlds = runs.load_worlds(chosen.record["worlds"], options.worlds_dir)
    problems += runs.plan_problems(worlds)
    (world,) = worlds.values()
    marks = runs.evidence_mark(chosen.record["rehearsal"])
    if not problems:
        given = runs.given_sources(world, options.worlds_dir, options.general_text)
        try:
            bases = runs.calibrate(chosen, world, found, given)
            shown, complete = _eta_state(bases)
            if complete:
                record = runs.calibration_file(chosen, world, found, bases, given)
        except eta.MeasurementError as error:
            problems = [str(error)]
    if problems:
        print(json.dumps({"state": "stopped", "problems": problems, **marks}, ensure_ascii=False))
        return 1
    if complete and options.out is not None:
        rows.create_once(_output(options.out), json_bytes(record, indent=1))
    state = {"state": "chosen" if complete else "more", "bases": shown, **marks}
    print(json.dumps(state, ensure_ascii=False, sort_keys=True))
    return 0 if complete else 3


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m experiments.p1.spk1.judge",
        description=__doc__.splitlines()[0],
        allow_abbrev=False,
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for name, run in (("score", score), ("judge", judge), ("eta", choose_eta)):
        command = commands.add_parser(name, allow_abbrev=False)
        command.set_defaults(run_command=run)
        command.add_argument("run", nargs="+", help="run 폴더")
        command.add_argument("--worlds-dir", required=True, help="세계 폴더들이 있는 폴더")
        command.add_argument("--out", required=name != "eta")
        if name != "score":
            command.add_argument("--settings", required=True)
            command.add_argument("--general-text", required=True)
        if name == "judge":
            command.add_argument("--calibration")
            command.add_argument("--weights", action="append", default=[], help="<기반>=<모델 폴더>")
    options = parser.parse_args(argv)
    try:
        return options.run_command(options)
    except ERRORS as error:
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

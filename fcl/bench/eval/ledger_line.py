"""`fcl-eval ledger`: `ledger.tsv`에 채점한 run의 줄을 붙이고, 사슬을 확인하고, 줄을 보인다(docs/22 C3).

**append.** 붙이기 전에 다시 채점해 run 폴더의 `result.json`, `score_meta.json`과 bytes가 같은지 본다.
줄은 `recorder.append_run_line`이 만들고, 봉인한 manifest와 폴더의 이름과 `DONE`의 목록이 맞아야 붙는다.
걸리거나 `DONE`이 읽히지 않으면 LEDGER_MISMATCH이고(종료 코드 3) 장부는 그대로다. INVALID인 run도 줄은 남고
점수 칸은 빈다. 진단 arm은 질문 대조까지 맞아야 줄을 붙인다.

`--failed <이유>`는 `DONE`을 남기지 못하고 죽은 run의 FAILED 줄이다. 채점하지 않는다. 장부에는 이유를 적는
열이 없어서 이유는 출력에만 나온다. 중단된 run은 붙이지 않는다.

**끝 hash.** 가운데 줄을 고친 것은 사슬이 잡지만 끝 줄을 고치거나 잘라 낸 것은 사슬만으로 알 수 없다.
append와 show가 내는 끝 hash를 장부 밖에 적어 두고 `verify --expected-head`에 준다.

**장부의 자리.** 붙이는 run의 폴더 안에는 두지 않는다. 다른 run의 폴더 안을 가리키는 `--ledger`는 막지 않는다
(한계): 그 run의 다음 채점이 목록 밖의 파일이나 바뀐 기록으로 잡는다.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Mapping
from pathlib import Path

from fcl.bench.eval import integrity, oracle_input, places, score
from fcl.contracts import ledger, scoring
from fcl.contracts.errors import LEDGER_MISMATCH, ContractError, FormatError
from fcl.runtime import manifest as records
from fcl.runtime.paths import check_under_results, runs_dir
from fcl.runtime.recorder import append_run_line

LEDGER_FILE = "ledger.tsv"  # run 폴더들이 있는 폴더 아래


def add_arguments(parser: argparse.ArgumentParser) -> None:
    commands = parser.add_subparsers(dest="ledger_command", required=True, metavar="<명령>")
    append = commands.add_parser("append", help="채점한 run의 줄을 붙인다")
    append.add_argument("--run-dir", required=True, type=Path)
    append.add_argument("--oracle-dir", type=Path, help="채점할 때와 같은 폴더")
    append.add_argument("--ledger", type=Path, help="없으면 run 폴더 옆의 ledger.tsv")
    append.add_argument("--phase", default=ledger.DEFAULT_PHASE, help="원장 분류. 기본값 P0")
    append.add_argument("--failed", metavar="이유", help="DONE 없이 죽은 run의 FAILED 줄")
    score.add_seal_arguments(append)
    oracle_input.add_tokenizer_argument(append)
    verify = commands.add_parser("verify", help="hash 사슬을 확인한다")
    verify.add_argument("--expected-head", metavar="SHA256", help="밖에 적어 둔 끝 hash")
    show = commands.add_parser("show", help="줄과 끝 hash를 보인다")
    for command in (verify, show):
        command.add_argument("--ledger", type=Path, help="없으면 run 폴더들 아래의 ledger.tsv")


def command(options: argparse.Namespace, environ: Mapping[str, str]) -> int:
    if options.ledger_command == "append":
        return _append(options, environ)
    path = options.ledger or runs_dir(None, environ) / LEDGER_FILE
    data = path.read_bytes()
    if options.ledger_command == "verify":
        rows = ledger.verify_ledger(data, expected_head=options.expected_head)
        print(f"줄 {len(rows)}개의 사슬이 맞다")
        if options.expected_head is None:
            print("끝 줄은 --expected-head 없이는 확인되지 않는다")
        return scoring.EXIT_SCORED
    for row in ledger.verify_ledger(data):
        print(json.dumps(row, ensure_ascii=False, sort_keys=True))
    _print_head(data)
    return scoring.EXIT_SCORED


def _print_head(data: bytes) -> None:
    print(f"끝 hash: {ledger.ledger_head(data)}")


def _append(options: argparse.Namespace, environ: Mapping[str, str]) -> int:
    ledger.check_phase(options.phase)
    run_dir = options.run_dir
    records.read_manifest(run_dir)  # 읽히지 않으면 줄을 만들 수 없다(종료 코드 2)
    path = options.ledger or places.resolved(run_dir).parent / LEDGER_FILE
    path = check_under_results(path, environ)
    if path.is_relative_to(places.resolved(run_dir)):
        raise FormatError("--ledger is outside the run folder")
    try:
        existing = path.read_bytes()
    except FileNotFoundError:
        existing = b""
    if existing:
        for row in ledger.verify_ledger(existing):
            if row["run_id"] == run_dir.name:
                ledger.check_ledger_phase(row, options.phase)
    given: dict = {}
    if options.failed is not None:
        if not options.failed.strip():
            raise FormatError("--failed needs a reason")
        if options.oracle_dir is not None:
            raise FormatError("a failed run is not scored: --oracle-dir is not used")
        given["failed"] = True
    else:
        if options.oracle_dir is None:
            raise FormatError("--oracle-dir is needed to score the run again")
        given["carried"] = _score_again(options)
        given["result_file"] = run_dir / scoring.RESULT_FILE
        integrity.read_end_mark(run_dir).require_record()  # 줄을 쓰기 앞에 DONE을 다시 확인한다
    row = append_run_line(path, run_dir, phase=options.phase, **given)
    why = "" if options.failed is None else f" ({options.failed})"
    print(f"{row['run_id']}: {row['status']} 줄을 붙였다{why}")
    _print_head(path.read_bytes())
    return scoring.EXIT_SCORED


def _score_again(options: argparse.Namespace) -> Mapping[str, list[str]]:
    """다시 채점한 것이 run 폴더의 두 파일과 같으면 옮긴 문항을 돌려준다."""
    present = {}
    for name in (scoring.RESULT_FILE, score.SCORE_META_FILE):
        try:
            present[name] = (options.run_dir / name).read_bytes()
        except FileNotFoundError:
            raise FormatError(f"the run has no {name}: score it first") from None
    mode = integrity.open_run(options.run_dir).sealed_mode
    if mode is None:  # 봉인된 읽기 방식이 없는 run은 채점할 때 받은 인자가 결과에 있다
        mode = scoring.read_result(options.run_dir / scoring.RESULT_FILE)["mode"]
    outcome = score.evaluate(
        options.run_dir, options.oracle_dir, mode,
        seal_file=options.seal_file, expected_seal=options.expected_seal,
        tokenizer=options.tokenizer,
    )  # fmt: skip
    if changed := [name for name, data in outcome.files.items() if present[name] != data]:
        raise ContractError(
            LEDGER_MISMATCH, f"scoring the run again gives another {' and '.join(changed)}"
        )
    if outcome.run.is_diagnostic and outcome.meta["question_match"] is not True:
        raise FormatError("diagnostic question evidence does not match")
    return outcome.carried

"""`fcl`의 인자. 모든 parser가 `StrictParser`다: 줄여 쓴 인자와 되풀이한 인자는 오류(종료 코드 2)다.

새 인자의 이름은 run manifest의 허용 목록(`manifest.select_flags`)에 있는 이름의 앞부분이 아니어야 한다.
그 함수가 줄여 쓴 것으로 보고 거부한다. 그래서 세계 폴더의 인자는 `--world`가 아니라 `--world-dir`이다.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from fcl.cli import commands
from fcl.contracts import vocab
from fcl.contracts.diagnostic import FILL_VALUES, K_VALUES
from fcl.contracts.protocol import DTYPES, PIECE_KINDS
from fcl.runtime.args import StrictParser
from fcl.runtime.config import ON_SHUTDOWN
from fcl.runtime.paths import DEFAULT_RUNS_DIR, RESULTS_DIR_ENV

PROGRAM = "fcl"


def positive(text: str) -> int:
    if not text.isascii() or not text.isdigit() or int(text) < 1:
        raise argparse.ArgumentTypeError("a whole number from 1 up")
    return int(text)


# --- 인자 묶음 ------------------------------------------------------------------------------------


def _model(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--base", required=True, help="기반. local:<모델 id>[@<revision>]")
    parser.add_argument("--model-dir", required=True, type=Path,
                        help="모델 파일이 있는 폴더. 이 경로는 기록에 남지 않는다")  # fmt: skip
    parser.add_argument("--device", help="cpu, cuda, cuda:<번호>. 생략하면 runtime의 기본값(cpu)")
    parser.add_argument("--dtype", choices=DTYPES, help="생략하면 runtime의 기본값(float32)")
    parser.add_argument("--served-w", type=positive,
                        help="served context 한도 W(token). 생략하면 모델의 최대 context다")  # fmt: skip


def _checkpoint(parser: argparse.ArgumentParser, text: str) -> None:
    parser.add_argument("--checkpoint", type=Path, metavar="<파일>",
                        help="학습된 것을 담은 일반 파일 하나. 기록에는 sha256만 남는다. transformer 군은 "
                        f"받지 않는다. {text}")  # fmt: skip


def _state(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--state", required=True, type=Path, help="세션의 상태 폴더")


def _state_or_run(parser: argparse.ArgumentParser) -> None:
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--state", type=Path, help="세션의 상태 폴더")
    which.add_argument("--run", type=Path, help="run 폴더")


_ON_STOP = (
    "session stop과 유휴 상한이 하는 일. suspend는 저장하고 중단한다: DONE이 없고 session resume으로 "
    "잇는다. close는 run을 닫고 DONE을 쓴다: 판정용 채점은 이렇게 닫은 run에 한다. "
)
_IDLE = "마지막 명령 뒤 이 시간(초)이 지나면 session stop과 같은 일을 한다. 1 이상의 정수. "


def _start(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--group", required=True, help="군. 가용성은 등록표에서 정한다")
    _model(parser)
    parser.add_argument(
        "--arm", required=True,
        help="arm. transformer 군은 base, ctx-full, rag, ctx-compact, np0, oracle-ctx와 그 변형",
    )
    _checkpoint(parser, "생략하면 없이 연다")
    _state(parser)
    parser.add_argument("--world-dir", type=Path,
                        help="세계 폴더. 없으면 세계 없는 세션이다. sealed 세계는 열지 않는다")  # fmt: skip
    parser.add_argument("--rendering", choices=vocab.RENDERINGS,
                        help="조각의 렌더링. 세계를 줄 때 함께 준다")  # fmt: skip
    parser.add_argument("--volume",
                        help="돌 칸을 쉼표로 이은 것(in,near,over2). 생략하면 셋 전부. 문항이 없는 칸은 뺀다")  # fmt: skip
    parser.add_argument("--runs-dir", type=Path,
                        help=f"run 폴더를 만들 폴더. 기본값은 {DEFAULT_RUNS_DIR}이고 "
                        f"{RESULTS_DIR_ENV}이 있으면 그 아래의 runs다")  # fmt: skip
    parser.add_argument("--run-id", help="run 폴더의 이름. 생략하면 짓는다")
    parser.add_argument(
        "--diagnostic-input", type=Path,
        help="oracle arm의 정답 분리 진단 입력. bytes hash를 봉인하고 run 안에 복사한다",
    )
    parser.add_argument(
        "--oracle-k", choices=tuple(str(value) for value in K_VALUES),
        help="oracle-ctx+k 진단 입력의 k. 생략하면 입력에서 읽는다",
    )
    parser.add_argument(
        "--oracle-fill-tokens", choices=tuple(str(value) for value in FILL_VALUES),
        help="oracle-ctx-fill 진단 입력의 context 길이. 생략하면 입력에서 읽는다",
    )
    parser.add_argument("--budget-file", type=Path,
                        help=f"상한 {', '.join(vocab.BUDGET_KEYS)}의 JSON. 없는 항목은 상한이 없다")  # fmt: skip
    parser.add_argument("--harness-seed", type=int, default=0, help="기본값 0")
    parser.add_argument("--mode", choices=vocab.READOUT_MODES, default="gen",
                        help="읽기 방식. run manifest에 봉인되고 task와 ask가 따른다. 기본값 gen")  # fmt: skip
    parser.add_argument("--on-stop", choices=ON_SHUTDOWN, default="suspend",
                        help=_ON_STOP + "기본값 suspend")  # fmt: skip
    parser.add_argument("--idle-timeout", type=positive, default=commands.IDLE_TIMEOUT,
                        help=f"{_IDLE}기본값 {commands.IDLE_TIMEOUT}. fcl script에서는 쓰이지 않는다")  # fmt: skip


def _resume(parser: argparse.ArgumentParser) -> None:
    _state(parser)
    parser.add_argument("--run", required=True, type=Path, help="이을 run 폴더")
    parser.add_argument("--model-dir", required=True, type=Path,
                        help="모델 파일이 있는 폴더. 기록에 없으므로 다시 준다")  # fmt: skip
    _checkpoint(parser, "이을 run이 받은 것이면 같은 내용의 파일을 다시 준다")
    parser.add_argument("--base", help="주면 이을 run의 기반과 견주고 다르면 거부한다")
    parser.add_argument(
        "--diagnostic-input", type=Path,
        help="같은 bytes의 진단 입력. 생략하면 run의 봉인 복사본으로 잇는다",
    )
    parser.add_argument("--on-stop", choices=ON_SHUTDOWN, help=_ON_STOP + "생략하면 앞과 같다")
    parser.add_argument("--idle-timeout", type=positive, help=_IDLE + "생략하면 앞과 같다")


def _trace(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--trace", action="store_true", help="호출의 trace도 보인다")


def _cell(parser: argparse.ArgumentParser, text: str) -> None:
    parser.add_argument("--cell", choices=tuple(vocab.TIERS), help=text)


def _add(parser: argparse.ArgumentParser) -> None:
    _state(parser)
    parser.add_argument("--file", type=Path, help="조각 하나의 글(UTF-8). --kind와 함께 준다")
    parser.add_argument("--kind", choices=PIECE_KINDS, help="그 조각의 종류")
    parser.add_argument("--session-file", type=Path,
                        help="세계의 stream 파일. 그 칸까지의 새 조각을 차례로 넣는다")  # fmt: skip
    _cell(parser, "넣을 칸. 생략하면 지금 투입할 칸이다")
    _trace(parser)


def _task(parser: argparse.ArgumentParser) -> None:
    _state(parser)
    parser.add_argument("--set", required=True, type=Path,
                        help="문항 파일. 세계가 있으면 그 세계의 것이고 지금 칸의 문항만 묻는다")  # fmt: skip
    _cell(parser, "지금 칸과 다르면 거부한다")
    _trace(parser)


def _ask(parser: argparse.ArgumentParser) -> None:
    _state(parser)
    parser.add_argument("--question", help="질문의 글. 세계 없는 세션에서만 쓴다")
    parser.add_argument("--option", action="append",
                        help="선택지. 읽기 방식이 choice일 때 네 번 준다. 다섯째는 보류로 정해져 있다")  # fmt: skip
    parser.add_argument("--set", type=Path, help="문항 파일. --item과 함께 준다")
    parser.add_argument("--item", help="그 파일의 문항 id 하나")
    parser.add_argument("--probe", action="store_true",
                        help="state의 복사본에 묻는다. 투입을 닫기 앞에도 된다. 답은 채점에 들지 않고 비용은 "
                        "기록된다")  # fmt: skip
    _trace(parser)


def _root(parser: argparse.ArgumentParser) -> None:
    _state(parser)
    parser.add_argument("--root", required=True, help="조각의 root ID(experience add가 보인 것)")


def _replace(parser: argparse.ArgumentParser) -> None:
    _root(parser)
    parser.add_argument("--file", required=True, type=Path, help="바꿀 글(UTF-8)")


def _item(parser: argparse.ArgumentParser) -> None:
    _state(parser)
    parser.add_argument("item_id", metavar="<id>", help="항목의 id(store ls가 보인 것)")


def _snapshot(text: str) -> Callable[[argparse.ArgumentParser], None]:
    def add(parser: argparse.ArgumentParser) -> None:
        _state(parser)
        parser.add_argument("--snapshot", help=text)

    return add


def _ledger(parser: argparse.ArgumentParser) -> None:
    _state_or_run(parser)
    parser.add_argument("--segment", choices=vocab.SEGMENTS, help="그 구간만 보인다")


def _report(parser: argparse.ArgumentParser) -> None:
    _state_or_run(parser)
    parser.add_argument("--oracle-dir", required=True, type=Path,
                        help="세계의 정답 폴더. 별도 프로세스인 fcl-eval에만 넘긴다")  # fmt: skip
    parser.add_argument("--out-dir", type=Path,
                        help="보고서를 쓸 폴더(run 폴더 밖). 기본값은 run 폴더 곁의 <run id>.report")  # fmt: skip
    parser.add_argument(
        "--tokenizer", type=Path,
        help="diagnostic, ctx-compact 또는 np0 점수용 tokenizer.json이나 폴더. 생략하면 FCL_EVAL_TOKENIZER",
    )


# --- 명령의 표 ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Entry:
    run: Callable[[argparse.Namespace, commands.Context], dict]
    add_arguments: Callable[[argparse.ArgumentParser], None]
    help: str


ENTRIES: Mapping[str, Entry] = {
    "models check": Entry(
        commands.models_check, _model, "모델의 revision, 가중치 hash, 능력, W를 확인한다"
    ),
    "session start": Entry(
        commands.session_start, _start, "세션을 연다. runtime은 명령이 끝나도 살아 있다"
    ),
    "session resume": Entry(
        commands.session_resume, _resume,
        "중단한 run을 새 runtime으로 잇는다. 투입이 다시 열리므로 과제 앞에 experience close를 부른다",
    ),
    "session stop": Entry(
        commands.session_stop, _state,
        "세션을 끝낸다. --on-stop에 따라 중단하거나 닫고, run의 상태를 알린다",
    ),
    "session status": Entry(commands.session_status, _state, "세션과 run의 상태를 보인다"),
    "experience add": Entry(
        commands.experience_add, _add, "조각을 넣고 조각마다의 root ID를 보인다"
    ),
    "experience close": Entry(
        commands.experience_close, _state,
        "지금 칸의 투입을 닫는다. 그 뒤에 과제가 열린다. 닫힌 뒤에 부르면 새 조각 없는 다음 칸으로 간다",
    ),
    "task": Entry(
        commands.task, _task,
        "지금 칸의 문항을 하나씩 묻는다. 이미 답한 문항을 다시 물은 답은 채점하지 않고 따로 적는다",
    ),
    "ask": Entry(commands.ask, _ask, "질문 하나를 한다"),
    "ledger show": Entry(commands.ledger_show, _ledger, "장부의 비용을 칸과 구간별로 보인다"),
    "report": Entry(
        commands.report, _report,
        "채점하고 보고서를 쓴다. 닫지 않은 run이면 중간 보고다",
    ),
    "diff": Entry(
        commands.diff, _state,
        "세션을 열거나 복원한 뒤로 state가 달라진 것을 보인다. 관찰이고 schema 형성의 증거가 아니다",
    ),
    "save": Entry(
        commands.save, _snapshot("저장본의 이름. 생략하면 runtime이 짓는다"), "state를 저장한다"
    ),
    "restore": Entry(
        commands.restore, _snapshot("저장본의 이름. 생략하면 가장 최근 것이다"),
        "저장본으로 되돌린다. 투입이 다시 열리고, 저장 뒤의 철회와 교체도 되돌아간다",
    ),
    "source retract": Entry(
        commands.source_retract, _root, "조각을 철회하고 남은 조각으로 state를 다시 만든다"
    ),
    "source replace": Entry(
        commands.source_replace, _replace, "조각의 글을 바꾸고 state를 다시 만든다"
    ),
    "sleep": Entry(
        commands.sleep, _state,
        "Sleep을 한 번 돌린다. 과제 뒤에 부르면 투입이 다시 열린다. Sleep이 없는 군은 거부한다",
    ),
    "store ls": Entry(commands.store_ls, _state, "store의 항목과 항목이 있는 층을 보인다"),
    "store show": Entry(commands.store_show, _item, "store의 항목 하나를 보인다"),
    "store offload": Entry(
        commands.store_offload, _item, "항목을 내린다. 과제 뒤에 부르면 투입이 다시 열린다"
    ),
    "store load": Entry(
        commands.store_load, _item, "내린 항목을 올린다. 과제 뒤에 부르면 투입이 다시 열린다"
    ),
}  # fmt: skip
_GROUPS = {
    "models": "모델의 점검", "session": "세션을 열고 잇고 닫는다", "experience": "조각의 투입",
    "ledger": "장부", "source": "조각의 철회와 교체",
    "store": "store의 항목을 보고 옮긴다",
}  # fmt: skip


def build(outside: Mapping[str, str]) -> StrictParser:
    """`outside`는 여기서 인자를 읽지 않는 명령의 이름과 도움말이다."""
    listed = {**{name: entry.help for name, entry in ENTRIES.items()}, **outside}
    width = max(map(len, listed))
    parser = StrictParser(
        prog=PROGRAM,
        description="정보를 넣고, 투입을 닫고, 과제를 묻고, 채점하는 명령",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="명령:\n" + "\n".join(f"  {name.ljust(width)}  {text}" for name, text in listed.items())
        + "\n\n종료 코드: 0 끝남, 1 runtime이나 CLI의 오류, 2 거부된 인자나 요청, 3 INVALID인 run이나 "
        "어긋난 기록",
    )  # fmt: skip
    top = parser.add_subparsers(metavar="<명령>", required=True, dest="word")
    inner = {
        name: top.add_parser(name, help=text, description=text).add_subparsers(
            metavar="<명령>", required=True, dest="more"
        )
        for name, text in _GROUPS.items()
    }
    for name, entry in ENTRIES.items():
        group, _, last = name.partition(" ")
        place = inner[group] if last else top
        own = place.add_parser(last or group, help=entry.help, description=entry.help)
        entry.add_arguments(own)
        own.add_argument("--json", action="store_true", help="결과를 JSON 한 덩어리로 낸다")
        own.set_defaults(name=name)
    for name, text in outside.items():
        top.add_parser(name, help=text, add_help=False)
    return parser

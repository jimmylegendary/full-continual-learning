"""채점과 보고의 산출물을 쓸 자리의 검사.

세계 폴더나 run 폴더 안에 파일이 하나라도 생기면 그 세계는 계약을 깨고 그 run은 다음 채점에서 INVALID가 된다.
그래서 쓰는 명령(`fcl-eval score --interim`, `fcl-eval report`, `fcl report`, `fcl eval`)은 채점하거나 폴더를
만들기 앞에, 적힌 자리(`..`를 글자로 지운 것)와 실제 자리의 자신과 위쪽 폴더를 모두 본다.

- 세계 폴더: `world_manifest.json`이 바로 아래에 있다.
- run 폴더: `manifest.json`과 `events.jsonl`이 바로 아래에 함께 있다. 하나만 있는 것은 아니다: 원격 작업의
  폴더에는 `events.jsonl`과 `DONE`이 있다.

없다는 답이 아닌 실패로 묻지 못한 폴더는 「아니다」가 아니라 거부다. 마지막 이름이 link인 출력 파일도 거부한다:
가리키는 남의 파일을 덮는다. 쓰는 쪽은 돌려받은 자리에 쓴다. 검사한 뒤에 누가 폴더를 바꾸는 것은 막지 않는다
(한계). 거부는 `FormatError`이고 오류 글에 경로를 싣지 않는다.
"""

from __future__ import annotations

import os
import stat
from collections.abc import Iterable, Mapping
from pathlib import Path

from fcl.contracts.errors import FormatError
from fcl.contracts.files import WORLD_MANIFEST_NAME
from fcl.runtime.manifest import EVENTS_NAME, MANIFEST_NAME
from fcl.runtime.paths import check_under_results, real_path

REPORT_FILES = ("report.json", "report.md")  # 보고서의 폴더에 쓰는 것


def resolved(path: str | os.PathLike) -> Path:
    """`real_path`의 값. 풀 수 없으면 FormatError다: 모르는 자리로 「그 안이 아니다」라고 하지 않는다."""
    try:
        return real_path(path)
    except (OSError, ValueError):
        raise FormatError("a path cannot be resolved") from None


def and_above(path: str | os.PathLike) -> list[Path]:
    """`path`의 적힌 자리와 실제 자리, 그리고 그 위쪽 폴더 전부."""
    places = Path(os.path.abspath(path)), resolved(path)
    return list(dict.fromkeys(folder for place in places for folder in (place, *place.parents)))


def _holds(folder: Path, name: str) -> bool:
    try:
        os.lstat(folder / name)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError as error:
        raise FormatError(
            f"a folder above the output cannot be looked at ({type(error).__name__})"
        ) from None
    return True


def _check_outside(
    given: Path, out: Path, option: str, runs: Iterable[Path], worlds: Iterable[Path]
) -> None:
    """`given`이 적힌 자리이고 `out`이 실제 자리다. `runs`와 `worlds`는 표지를 잃었어도 그런 폴더인 것이다."""
    outside_runs = FormatError(f"{option} is outside the run folders")
    outside_worlds = FormatError(f"{option} is outside the world folders")
    if any(out.is_relative_to(resolved(folder)) for folder in runs):
        raise outside_runs
    if any(out.is_relative_to(resolved(folder)) for folder in worlds):
        raise outside_worlds
    for folder in and_above(given):
        if _holds(folder, WORLD_MANIFEST_NAME):
            raise outside_worlds
        if _holds(folder, MANIFEST_NAME) and _holds(folder, EVENTS_NAME):
            raise outside_runs


def check_regular(path: Path) -> None:
    """쓸 자리가 비었거나 일반 파일인가. link를 따라가 다른 파일을 고치지 않는다."""
    try:
        is_free = stat.S_ISREG(os.lstat(path).st_mode)
    except FileNotFoundError:
        is_free = True
    except OSError as error:
        raise FormatError(f"{path.name} cannot be looked at ({type(error).__name__})") from None
    if not is_free:
        raise FormatError(f"{path.name} is there and is not a regular file")


def output_file(
    path: Path, option: str, environ: Mapping[str, str], *,
    runs: Iterable[Path] = (), worlds: Iterable[Path] = (),
) -> Path:  # fmt: skip
    """결과 파일의 실제 자리. 마지막 이름은 풀기 앞에 본다: 푼 자리는 link가 아니다."""
    check_regular(path)
    return output_dir(path, option, environ, runs=runs, worlds=worlds)


def output_dir(
    path: Path, option: str, environ: Mapping[str, str], *,
    runs: Iterable[Path] = (), worlds: Iterable[Path] = (),
) -> Path:  # fmt: skip
    """결과 폴더의 실제 자리. 폴더 자신은 다른 폴더를 가리키는 link여도 된다."""
    out = check_under_results(path, environ)
    _check_outside(path, out, option, runs, worlds)
    return out


def report_dir(path: Path, environ: Mapping[str, str], *, runs: Iterable[Path] = ()) -> Path:
    """`--out-dir`의 실제 자리. 그 안에 쓸 두 보고서 파일의 자리도 본다."""
    out = output_dir(path, "--out-dir", environ, runs=runs)
    check_report_files(out)
    return out


def check_report_files(out: Path) -> None:
    for name in REPORT_FILES:
        check_regular(out / name)

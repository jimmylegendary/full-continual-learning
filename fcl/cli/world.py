"""세계 폴더에서 runtime에 줄 실행 설정과 요청의 차례를 만든다.

세계 폴더를 읽는 것은 CLI다. runtime에는 세계의 hash, 분할, 칸 이름과 칸마다의 누적 조각 수만 넘기고,
세계 폴더와 정답 폴더의 경로는 넘기지 않는다.

**여는 조건.** 계약의 검사(`files.validate_world_dir`)에 위반이 하나도 없어야 한다. 세계 hash는 manifest에
적힌 것이 아니라 계약의 함수로 다시 계산한 값이다. 분할이 sealed인 세계는 확인된 봉인(`verify_seal`이
돌려준 것)을 줄 때만 열고, 낱 명령에는 봉인을 받는 인자가 없다(그것을 받는 명령은 `fcl eval`과
`fcl-eval`뿐이다). 그래서 낱 명령은 사람이 준 파일을 읽기 앞에 그것이 sealed 세계 폴더의 것인지
보고, 본 그 자리를 연다(`refuse_sealed`). 세계 폴더 밖에 옮겨 적은 사본은 알아보지 못한다(한계).

**칸.** 물을 문항은 `files.cell_item_ids`가 정하고, `learner/cuts.json`이 적은 것과 다르면 세계를 열지
않는다. 문항이 없는 칸은 목록에서 빠진다. 뺀 칸의 조각은 다음 칸의 누적 조각 수에 든다.

**요청의 차례**(`cell_requests`)는 arm을 보지 않는다. 칸마다 새 조각이 있으면 `experience_add` 하나와
`end_feed`, 없으면 `end_feed` 하나, 그 뒤에 문항마다 `ask` 하나다. 둘째 칸부터는 첫 요청에
`reopen: true`가 붙는다. 부르는 쪽이 `sleep`을 켜면 새 조각이 있는 칸의 `end_feed` 앞에 `sleep` 하나가
든다. 새 조각이 없는 칸에는 들지 않는다.
"""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from fcl.contracts import files, vocab
from fcl.contracts.canon import hash_obj
from fcl.contracts.errors import FormatError, SealError
from fcl.contracts.files import Piece, Question
from fcl.contracts.seal import Seal, check_world_seal
from fcl.runtime.paths import real_path

Request = tuple[str, dict]  # op와 payload

_STREAMS = {Path(name).name: rendering for rendering, name in files.STREAM_FILES.items()}
_QUESTIONS = {Path(name).name: kind for kind, name in files.QUESTION_FILES.items()}
# 세계의 manifest에 tokenizer가 없으면(손으로 만든 시험용 세계) 적는 값. runtime의 설정과 run manifest는
# 이 자리에 null을 받지 않는다. 어느 tokenizer 파일의 hash도 아니다: JSON `null`의 hash다
NO_TOKENIZER_SHA256 = hash_obj(None)
_SHOWN_VIOLATIONS = 5


# --- 세계 ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Cell:
    """칸 하나. `pieces`는 그 칸까지의 누적 조각 수다."""

    tier: str
    pieces: int
    item_ids: tuple[str, ...]


class World:
    """검사를 지난 세계 폴더."""

    def __init__(self, path: str | os.PathLike, *, seal: Seal | None = None):
        self.path = Path(os.path.abspath(path))
        manifest = _openable_manifest(self.path, seal)
        if found := files.validate_world_dir(self.path):
            shown = "; ".join(f"{v.code} {v.path}: {v.detail}" for v in found[:_SHOWN_VIOLATIONS])
            more = f" and {len(found) - _SHOWN_VIOLATIONS} more" * (len(found) > _SHOWN_VIOLATIONS)
            raise FormatError(f"the world folder breaks the contract: {shown}{more}")
        self.manifest = manifest
        self.sha256 = files.world_hash(self.path)
        self._cuts = files.read_cuts(self.path / files.CUTS_FILE)
        self._items = files.read_items(self.path / files.ITEMS_FILE)

    @property
    def seed(self) -> int:
        return self.manifest["seed"]

    def cells(self, rendering: str, volume: str | None = None) -> tuple[Cell, ...]:
        """고른 칸 가운데 물을 문항이 있는 것. 작은 것부터다. 하나도 없으면 FormatError."""
        chosen, found = parse_volume(volume), []
        for tier in vocab.TIERS:
            cut = self._cuts[rendering][tier]
            item_ids = files.cell_item_ids(self._items, rendering, tier)
            if tuple(sorted(cut["item_ids"])) != item_ids:
                raise FormatError(
                    f"{files.CUTS_FILE} and the items differ in the cell {rendering}/{tier}"
                )
            if tier in chosen and item_ids:
                found.append(Cell(tier, cut["pieces"], item_ids))
        if not found:
            raise FormatError(f"no question is in the chosen cells of the rendering {rendering}")
        return tuple(found)

    def config(self, rendering: str, cells: Sequence[Cell]) -> dict:
        """실행 설정(`fcl.runtime.config`)에서 세계가 정하는 부분."""
        manifest = self.manifest
        return {
            "rendering": rendering,
            "tiers": [{"tier": cell.tier, "pieces": cell.pieces} for cell in cells],
            "world": {
                "generator_version": manifest["generator_version"],
                "world_sha256": self.sha256,
                "split_id": manifest["split"],
                "seal_manifest_sha256": (manifest["seal"] or {}).get("manifest_sha256"),
                "reference_tokenizer_sha256": (manifest["tokenizer"] or {}).get(
                    "sha256", NO_TOKENIZER_SHA256
                ),
            },
        }

    def stream(self, rendering: str) -> list[Piece]:
        return files.read_stream(self.path / files.STREAM_FILES[rendering])

    def questions(self, cell: Cell, mode: str) -> list[Question]:
        """그 칸의 문항. 문항 파일의 차례다."""
        kind = question_kind(mode)
        found = files.read_questions(self.path / files.QUESTION_FILES[kind], kind)
        return [question for question in found if question.item_id in cell.item_ids]


def _openable_manifest(folder: Path, seal: Seal | None) -> dict:
    """세계 폴더의 manifest. 여는 조건 가운데 봉인을 본다."""
    try:
        manifest = files.read_world_manifest(folder)
    except OSError as error:
        raise FormatError(
            f"the world folder has no readable {files.WORLD_MANIFEST_NAME} "
            f"({type(error).__name__})"
        ) from None
    if seal is not None:
        check_world_seal(manifest, seal)
    elif manifest["split"] == "sealed":
        raise SealError("a sealed world is opened with its seal, by fcl eval and fcl-eval only")
    return manifest


def resolved(path: str | os.PathLike) -> Path:
    """`real_path`의 값. 풀 수 없으면 FormatError다: 모르는 자리로 「그 안이 아니다」라고 하지 않는다."""
    try:
        return real_path(path)
    except (OSError, ValueError):
        raise FormatError("a path cannot be resolved") from None


def refuse_sealed(path: str | os.PathLike) -> Path:
    """`path`의 실제 자리. sealed 세계 폴더 안이면 SealError다. 읽는 쪽은 받은 경로가 아니라 이 값을 연다.

    적힌 자리(`..`를 글자로 지운 것)와 실제 자리를 모두 보고, 위쪽 폴더의 `world_manifest.json`으로 세계
    폴더를 안다. 없는 이름 뒤에 `..`가 있는 경로는 커널도 열지 못한다: 적힌 자리만 보고
    FileNotFoundError를 올린다. 실제 자리를 알 수 없으면 FormatError다.
    """
    given, missing = Path(os.path.abspath(path)), None
    try:
        places = (given, real_path(path))
    except FileNotFoundError as error:
        places, missing = (given,), error
    except (OSError, ValueError) as error:
        raise FormatError(f"{given.name} cannot be read ({type(error).__name__})") from None
    for folder in dict.fromkeys(parent for place in places for parent in place.parents):
        try:
            os.lstat(folder / files.WORLD_MANIFEST_NAME)
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError as error:
            raise FormatError(f"{given.name} cannot be read ({type(error).__name__})") from None
        _openable_manifest(folder, None)
    if missing is not None:
        raise missing
    return places[-1]


def parse_volume(volume: str | None) -> tuple[str, ...]:
    """`--volume`의 값(쉼표로 이은 칸 이름). 생략하면 셋 전부다. 차례는 뜻이 없다."""
    if volume is None:
        return tuple(vocab.TIERS)
    names = volume.split(",")
    if unknown := sorted(set(names) - set(vocab.TIERS)):
        raise FormatError(f"--volume: unknown cell {unknown[0]!r}; one of {', '.join(vocab.TIERS)}")
    if len(set(names)) != len(names):
        raise FormatError("--volume: a cell is given twice")
    return tuple(names)


def question_kind(mode: str) -> str:
    """읽기 방식이 읽는 문항 파일의 종류."""
    return "gen" if mode == "gen" else "choice"


def world_of(path: str | os.PathLike) -> tuple[World, str] | None:
    """learner 폴더의 stream이나 문항 파일이면 그 세계와 파일의 이름. 세계 밖의 파일이면 None.

    세계는 파일의 실제 자리에서 찾는다. sealed 세계의 것은 `refuse_sealed`처럼 거부한다.
    """
    try:
        found = refuse_sealed(path)
    except FileNotFoundError:
        return None
    folder = found.parent
    try:
        os.lstat(folder.parent / files.WORLD_MANIFEST_NAME)
    except (FileNotFoundError, NotADirectoryError):
        return None
    if folder.name != "learner" or found.name not in {*_STREAMS, *_QUESTIONS}:
        raise FormatError("not a stream or a question file of that world")
    return World(folder.parent), found.name


def rendering_of(name: str) -> str | None:
    """stream 파일의 이름이면 그 렌더링."""
    return _STREAMS.get(name)


def kind_of(name: str) -> str | None:
    """문항 파일의 이름이면 그 종류(`gen`, `choice`)."""
    return _QUESTIONS.get(name)


# --- 요청의 차례 ------------------------------------------------------------------------------------


def piece_record(piece: Piece, rendering: str) -> dict:
    return {"kind": rendering, **piece.to_record()}


def feed_requests(
    pieces: Sequence[Mapping], *, reopen: bool, sleep: bool = False
) -> list[Request]:
    """칸 하나의 투입. `pieces`는 새 조각의 레코드이고, `reopen`은 앞 칸의 투입이 닫혀 있다는 뜻이다.

    `sleep`이면 새 조각을 넣은 뒤 투입을 닫기 앞에 한 번 잔다.
    """
    again = {"reopen": True} if reopen else {}
    if not pieces:
        return [("end_feed", again)]
    slept = [("sleep", {})] if sleep else []
    return [("experience_add", {"pieces": list(pieces), **again}), *slept, ("end_feed", {})]


def ask_requests(questions: Sequence[Question], mode: str) -> list[Request]:
    """문항마다 요청 하나. 묶으면 뒤 문항의 실패가 앞 문항의 답까지 돌려주지 않는다."""
    return [("ask", {**question.to_record(), "mode": mode}) for question in questions]


def cell_requests(
    pieces: Sequence[Mapping],
    questions: Sequence[Question],
    mode: str,
    *,
    reopen: bool,
    sleep: bool = False,
) -> list[Request]:
    """칸 하나의 요청 전부를 보낼 차례로."""
    return feed_requests(pieces, reopen=reopen, sleep=sleep) + ask_requests(questions, mode)

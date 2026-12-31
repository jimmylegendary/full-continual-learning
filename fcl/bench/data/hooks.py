"""생성기를 고치지 않고 세계에 더하는 자리.

`WorldHook`을 물려받아 필요한 메서드만 바꾸고 `assemble.build_world(..., hook=...)`,
`materials.train_worlds(..., hook=...)`, `writer.generate(..., hook=...)`에 Python 객체로 넘긴다.
명령줄에는 이 옵션이 없다.

| 자리 | 불리는 때 | 받는 사본 | 하는 일 |
|---|---|---|---|
| `renderer(piece)` | 조각을 글로 만들기 전 | 조각 초안 | `render.register_renderer`로 올린 이름을 돌려주면 그 렌더러를 쓴다 |
| `cue_hard(piece)` | 조각의 표지를 만들 때 | 조각 초안 | 참이면 그 조각의 표지에 `cue_hard`를 켠다 |
| `visit_world(world)` | 세계가 다 만들어진 뒤 | 방문용 세계 | 세계를 읽는다 |
| `visit_piece(world, piece)` | 그 다음, 조각마다 | 같은 세계와 그 안의 조각 | 조각을 읽는다 |
| `visit_item(world, item)` | 그 다음, 문항마다 | 같은 세계와 그 안의 문항 | 문항을 읽는다 |
| `extra_files(world)` | 파일을 쓸 때 | 쓰기 직전의 별도 세계 | {상대 경로: bytes}. `oracle/` 아래나 최상위에만 쓴다 |

받은 객체를 깊이 고쳐도 변화는 사본 안에 머문다. 세 방문 메서드는 세계 사본 하나를 공유하며,
조각과 문항은 그 사본 안의 객체다. 세계 사본의 `hook`은 기본 `WorldHook`이다. 훅을 생략하면
사본을 만드는 비용 없이 세계를 만들고 쓴다.

`renderer`는 같은 조각에 여러 번 불리므로 같은 답을 내야 한다. 렌더러를 바꾼 조각의 token 수도
칸과 시간선에 그대로 반영된다. 아무것도 바꾸지 않은 훅을 준 세계는 훅을 주지 않은 세계와 hash가
같다. 더한 파일은 세계 hash에 든다.

**docs/21 §5.5의 재료가 들어올 자리**(여기서 만들지 않는다)

- 이름 단서를 지운 조각: `renderer`가 F1 context의 첫 조각이 아닌 조각(`piece.first`가 거짓)의
  일부에 단서를 지우는 렌더러의 이름을 주고, 같은 조각에 `cue_hard`가 참을 준다. 어느 조각인지는
  `piece.seed`와 `piece.ordinal`에서 정한다.
- 이웃 쌍(neighbor pairs): `visit_piece`나 `extra_files`에서 `world.pieces["obs"]`의 이어진
  조각과 그 표지(`boundary`)를 읽어 `oracle/` 아래의 파일로 쓴다.
- 짝지은 세계(한 곳만 다른 두 세계): 같은 seed에 훅이나 매개변수만 다르게 `build_world`를 두 번
  부른다. 어느 것이 짝인지는 `extra_files`로 최상위나 `oracle/`에 적는다.
- 형성 대본(forming script): `visit_world`나 `extra_files`에서 `world.record`의 원자 문장과
  조각 표지를 읽어 `oracle/` 아래의 파일로 쓴다.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from fcl.bench.data.basis import ITEM_BASIS_FILE
from fcl.contracts import files

if TYPE_CHECKING:
    from fcl.bench.data.assemble import BuiltItem, BuiltPiece, World


@dataclass(frozen=True)
class PieceDraft:
    """글이 되기 전의 조각. `first`는 그 context의 첫 조각, `returning`은 돌아온 방문의 조각이다.

    문서 조각은 context를 둘까지 담을 수 있다. 그때 `first`는 어느 하나라도 첫 조각이면 참이다.
    """

    seed: int
    rendering: str
    ordinal: int  # 렌더링 안에서 0부터의 순번
    contexts: tuple[str, ...]
    family: str
    day: int
    statements: tuple[Mapping, ...]
    first: bool
    returning: bool


class WorldHook:
    """아무 일도 하지 않는 훅."""

    def renderer(self, piece: PieceDraft) -> str | None:
        return None

    def cue_hard(self, piece: PieceDraft) -> bool:
        return False

    def visit_world(self, world: World) -> None:
        pass

    def visit_piece(self, world: World, piece: BuiltPiece) -> None:
        pass

    def visit_item(self, world: World, item: BuiltItem) -> None:
        pass

    def extra_files(self, world: World) -> Mapping[str, bytes]:
        return {}


def check_extra_path(relative: str) -> str:
    """훅이 더하려는 파일의 경로. 계약의 파일 이름과 `learner/`, 폴더 밖은 거부한다."""
    path = PurePosixPath(relative)
    parts = path.parts
    if path.is_absolute() or not parts or ".." in parts or path.as_posix() != relative:
        raise ValueError(f"an extra file needs a plain relative path, not {relative!r}")
    if len(parts) > 1 and parts[0] != "oracle":
        raise ValueError(f"an extra file goes to oracle/ or the top folder, not {relative!r}")
    taken = (
        relative in (files.WORLD_FILE, files.PIECES_FILE, files.ITEMS_FILE, files.AUDIT_FILE)
        or relative in (ITEM_BASIS_FILE, files.WORLD_MANIFEST_NAME, "learner", "oracle")
        or relative.startswith("token_counts.")
        or path.is_relative_to(files.ORACLE_CTX_DIR)
    )
    if taken:
        raise ValueError(f"{relative!r} is a name that the generator uses")
    return relative

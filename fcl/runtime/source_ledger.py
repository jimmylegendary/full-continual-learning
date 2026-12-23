"""source ledger: 받은 조각의 덧붙이기만 하는 기록과, 지금 유효한 조각의 순서 있는 목록.

세션의 상태 폴더에 `source_ledger.jsonl` 하나를 둔다. 일 하나가 한 줄이고 있던 줄은 고치지
않는다. 줄은 `index`(1부터의 순서), `at`(그때의 시각), `action`과 아래의 값이다.

| `action` | 나머지 값 | 뜻 |
|---|---|---|
| `add` | `root_id`, `origin`, 조각의 내용(`kind`, `text`, 있으면 `session`, `seq`, `piece_id`) | 조각을 받았다 |
| `retract` | `root_id` | 그 root의 조각을 철회했다 |
| `replace` | `replaces`(옛 root)와 `add`의 값(바뀐 조각의 것) | 옛 조각의 자리에 바뀐 조각을 놓았다 |
| `restore` | `lines` | 저장본을 복원했다. 유효한 조각은 앞의 `lines`줄까지의 것이다 |

지금 유효한 목록은 줄을 차례로 적용한 결과다. `received`는 받은 서로 다른 조각의 수다: 처음 보는
root의 `add`만 하나 늘리고 철회와 교체는 바꾸지 않는다. 칸의 경계는 이 수로 본다.

기록되는 것은 사용자가 넣은 관측뿐이고 `origin`은 늘 `observed`다. 모델이 만든 글
(`GeneratedText`)은 여기에 들어오지 않으므로 근거 root로 세지 않는다(docs/18 V0-24).
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from pathlib import Path

from fcl.contracts.adapter import SourcePiece
from fcl.contracts.canon import json_bytes, parse_json, root_id
from fcl.contracts.errors import BAD_REQUEST, ContractError, FormatError

SOURCE_LEDGER_NAME = "source_ledger.jsonl"
_CONTENT = ("kind", "text", "session", "seq", "piece_id")


class SourceLedger:
    """기록 하나. 파일이 있으면 이어 쓴다. 한 폴더에 쓰는 세션은 하나다(`state_store`의 잠금)."""

    def __init__(self, state_dir: str | os.PathLike, *, utc_now: Callable[[], str]):
        self.path = Path(state_dir) / SOURCE_LEDGER_NAME
        self._utc_now = utc_now
        self._records: list[Mapping] = []
        self._live: dict[str, SourcePiece] = {}  # root_id → 조각. 논리적 순서다
        self._known: set[str] = set()  # 한 번이라도 유효했던 root
        self.received = 0
        self.path.open("ab").close()
        for line in self.path.read_bytes().splitlines():
            record = parse_json(line)
            self._records.append(record)
            self._apply(record)

    def __contains__(self, root: str) -> bool:
        return root in self._live

    def __len__(self) -> int:
        """유효한 조각(서로 다른 root)의 수."""
        return len(self._live)

    @property
    def lines(self) -> int:
        return len(self._records)

    @property
    def pieces(self) -> tuple[SourcePiece, ...]:
        """지금 유효한 조각. 받은 순서이고, 바뀐 조각은 옛 조각의 자리에 있다."""
        return tuple(self._live.values())

    def is_known(self, root: str) -> bool:
        """받은 적이 있는 root인가. 철회한 것도 그렇다."""
        return root in self._known

    # --- 덧붙이기 ---------------------------------------------------------------------

    def add(self, record: Mapping) -> SourcePiece:
        """새 조각의 줄을 덧붙인다. 이미 유효한 root면 거부한다: 먼저 `in`으로 본다."""
        root = root_id(record.get("piece_id"), record["text"])
        if root in self._live:
            raise ContractError(BAD_REQUEST, "the piece is already in the source ledger")
        self._append("add", root_id=root, origin="observed", **record)
        return self._live[root]

    def check_live(self, root: str) -> None:
        if root not in self._live:
            raise FormatError("no piece in the source ledger has that root id")

    def retract(self, root: str) -> None:
        self.check_live(root)
        self._append("retract", root_id=root)

    def replacement(self, root: str, text: str) -> dict:
        """`root`의 조각에서 글만 바꾼 레코드. 바꿀 수 없으면 거부한다."""
        self.check_live(root)
        old = self._live[root]
        content = {name: getattr(old, name) for name in _CONTENT}
        record = {name: value for name, value in content.items() if value is not None}
        record["text"] = text
        if root_id(old.piece_id, text) in self._live:
            raise FormatError("the replacement is already in the source ledger")
        return record

    def replace(self, root: str, text: str) -> SourcePiece:
        """`root`의 조각을 글이 `text`인 조각으로 바꾼다. 자리는 그대로다."""
        record = self.replacement(root, text)
        new = root_id(record.get("piece_id"), text)
        self._append("replace", replaces=root, root_id=new, origin="observed", **record)
        return self._live[new]

    def rewind(self, lines: int) -> None:
        """유효한 조각을 앞의 `lines`줄까지의 것으로 되돌린다. 줄은 지우지 않고 하나 덧붙인다."""
        if lines != self.lines:
            self._append("restore", lines=lines)

    def sync(self) -> None:
        """여기까지의 줄을 디스크에 내린다. 저장본이 줄 수로 이 파일을 가리키기 때문이다."""
        with open(self.path, "rb") as stream:
            os.fsync(stream.fileno())

    # ----------------------------------------------------------------------------------

    def _append(self, action: str, **values) -> None:
        line = {"index": self.lines + 1, "at": self._utc_now(), "action": action, **values}
        with open(self.path, "ab") as stream:
            stream.write(json_bytes(line) + b"\n")
        self._records.append(line)
        self._apply(line)

    def _apply(self, line: Mapping) -> None:
        action = line["action"]
        if action == "retract":
            del self._live[line["root_id"]]
        elif action == "restore":
            self._live, self._known, self.received = {}, set(), 0
            for earlier in self._records[: line["lines"]]:
                self._apply(earlier)
        else:
            piece = SourcePiece.from_payload(
                {name: line[name] for name in _CONTENT if name in line},
                received_at=line["at"], ledger_index=line["index"],
            )  # fmt: skip
            if action == "add":
                self._live[piece.root_id] = piece
                self.received += piece.root_id not in self._known
            else:
                old = line["replaces"]
                self._live = {
                    (piece.root_id if root == old else root): (piece if root == old else held)
                    for root, held in self._live.items()
                }
            self._known.add(piece.root_id)

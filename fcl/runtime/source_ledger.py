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

**파일과의 대조.** 저장본은 줄 수로 이 기록의 한 지점을 가리킨다. `replay`는 그 줄까지 적용한
결과를 파일을 건드리지 않고 내어, 복원하기 앞에 저장본이 적은 것과 견주게 한다. 지금 줄 수를 넘는
지점은 `replay`도 `rewind`도 받지 않는다(LEDGER_MISMATCH). `is_intact`는 파일을 다시 읽은 것이 이
객체가 가진 줄과 같은지 답한다. 세션이 이것을 보는 때는 넷이다: 닫을 때, 중단의 앞, 저장의 앞,
복원의 앞.

기록되는 것은 사용자가 넣은 관측뿐이고 `origin`은 늘 `observed`다. 모델이 만든 글
(`GeneratedText`)은 여기에 들어오지 않으므로 근거 root로 세지 않는다(docs/18 V0-24).
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from fcl.contracts.adapter import SourcePiece
from fcl.contracts.canon import json_bytes, parse_json, root_id
from fcl.contracts.errors import BAD_REQUEST, LEDGER_MISMATCH, ContractError, FormatError

SOURCE_LEDGER_NAME = "source_ledger.jsonl"
_CONTENT = ("kind", "text", "session", "seq", "piece_id")


@dataclass
class _Applied:
    """줄을 차례로 적용한 결과."""

    live: dict[str, SourcePiece] = field(default_factory=dict)  # root_id → 조각. 논리적 순서다
    known: set[str] = field(default_factory=set)  # 한 번이라도 유효했던 root
    received: int = 0


@dataclass(frozen=True)
class SourceUpdate:
    """A validated ledger row and the pieces the adapter will see."""

    line: Mapping
    data: bytes
    piece: SourcePiece | None = None
    rebuilt: _Applied | None = None

    @property
    def remaining(self) -> tuple[SourcePiece, ...]:
        assert self.rebuilt is not None
        return tuple(self.rebuilt.live.values())


class SourceLedger:
    """기록 하나. 파일이 있으면 이어 쓴다. 한 폴더에 쓰는 세션은 하나다(`state_store`의 잠금)."""

    def __init__(self, state_dir: str | os.PathLike, *, utc_now: Callable[[], str]):
        self.path = Path(state_dir) / SOURCE_LEDGER_NAME
        self._utc_now = utc_now
        self.path.open("ab").close()
        self._records: list[Mapping] = [
            parse_json(line) for line in self.path.read_bytes().splitlines()
        ]
        self._now = self._applied(self.lines)

    def __contains__(self, root: str) -> bool:
        return root in self._now.live

    def __len__(self) -> int:
        """유효한 조각(서로 다른 root)의 수."""
        return len(self._now.live)

    @property
    def received(self) -> int:
        return self._now.received

    @property
    def lines(self) -> int:
        return len(self._records)

    @property
    def pieces(self) -> tuple[SourcePiece, ...]:
        """지금 유효한 조각. 받은 순서이고, 바뀐 조각은 옛 조각의 자리에 있다."""
        return tuple(self._now.live.values())

    def is_known(self, root: str) -> bool:
        """받은 적이 있는 root인가. 철회한 것도 그렇다."""
        return root in self._now.known

    # --- 대조 -------------------------------------------------------------------------

    def replay(self, lines: int) -> tuple[list[str], int]:
        """앞의 `lines`줄까지 적용한 유효한 root의 목록(순서가 있다)과 받은 수. 바꾸는 것이 없다."""
        self._check_lines(lines)
        applied = self._applied(lines)
        return list(applied.live), applied.received

    def is_intact(self) -> bool:
        """파일을 다시 읽은 것이 여기의 줄과 같은가: 수, 차례, 내용."""
        try:
            return self.path.read_bytes() == b"".join(map(_line, self._records))
        except OSError:
            return False

    def _check_lines(self, lines: int) -> None:
        if lines > self.lines:
            raise ContractError(LEDGER_MISMATCH, "the source ledger does not have that many lines")

    # --- 덧붙이기 ---------------------------------------------------------------------

    def add(self, record: Mapping) -> SourcePiece:
        """새 조각의 줄을 덧붙인다. 이미 유효한 root면 거부한다: 먼저 `in`으로 본다."""
        update = self.prepare_add(record)
        self.publish(update)
        return self._now.live[update.line["root_id"]]

    def prepare_add(self, record: Mapping) -> SourceUpdate:
        root = root_id(record.get("piece_id"), record["text"])
        if root in self:
            raise ContractError(BAD_REQUEST, "the piece is already in the source ledger")
        return self._prepare("add", root_id=root, origin="observed", **record)

    def check_live(self, root: str) -> None:
        if root not in self:
            raise FormatError("no piece in the source ledger has that root id")

    def retract(self, root: str) -> None:
        self.publish(self.prepare_retract(root))

    def prepare_retract(self, root: str) -> SourceUpdate:
        self.check_live(root)
        return self._prepare("retract", root_id=root)

    def replacement(self, root: str, text: str) -> dict:
        """`root`의 조각에서 글만 바꾼 레코드. 바꿀 수 없으면 거부한다."""
        self.check_live(root)
        old = self._now.live[root]
        content = {name: getattr(old, name) for name in _CONTENT}
        record = {name: value for name, value in content.items() if value is not None}
        record["text"] = text
        if root_id(old.piece_id, text) in self:
            raise FormatError("the replacement is already in the source ledger")
        return record

    def replace(self, root: str, text: str) -> SourcePiece:
        """`root`의 조각을 글이 `text`인 조각으로 바꾼다. 자리는 그대로다."""
        update = self.prepare_replace(root, text)
        self.publish(update)
        return self._now.live[update.line["root_id"]]

    def prepare_replace(self, root: str, text: str) -> SourceUpdate:
        record = self.replacement(root, text)
        new = root_id(record.get("piece_id"), text)
        return self._prepare("replace", replaces=root, root_id=new, origin="observed", **record)

    def rewind(self, lines: int) -> None:
        """유효한 조각을 앞의 `lines`줄까지의 것으로 되돌린다. 줄은 지우지 않고 하나 덧붙인다."""
        self._check_lines(lines)
        if lines != self.lines:
            self.publish(self._prepare("restore", lines=lines))

    def sync(self) -> None:
        """여기까지의 줄을 디스크에 내린다. 저장본이 줄 수로 이 파일을 가리키기 때문이다."""
        with open(self.path, "rb") as stream:
            os.fsync(stream.fileno())

    # ----------------------------------------------------------------------------------

    def _prepare(self, action: str, **values) -> SourceUpdate:
        line = {"index": self.lines + 1, "at": self._utc_now(), "action": action, **values}
        piece = self._piece_at(line) if action in ("add", "replace") else None
        rebuilt = None
        if action in ("retract", "replace"):
            rebuilt = _Applied(self._now.live.copy(), self._now.known.copy(), self._now.received)
            self._apply(rebuilt, line, piece)
        return SourceUpdate(line, _line(line), piece, rebuilt)

    def publish(self, update: SourceUpdate) -> None:
        if update.line["index"] != self.lines + 1:
            raise ContractError(LEDGER_MISMATCH, "the source update is no longer at the ledger tip")
        with open(self.path, "ab") as stream:
            stream.write(update.data)
        self._records.append(update.line)
        if update.rebuilt is None:
            self._apply(self._now, update.line, update.piece)
        else:
            self._now = update.rebuilt

    def _applied(self, lines: int) -> _Applied:
        applied = _Applied()
        for line in self._records[:lines]:
            self._apply(applied, line)
        return applied

    @staticmethod
    def _piece_at(line: Mapping) -> SourcePiece:
        return SourcePiece.from_payload(
            {name: line[name] for name in _CONTENT if name in line},
            received_at=line["at"], ledger_index=line["index"],
        )  # fmt: skip

    def _apply(self, to: _Applied, line: Mapping, piece: SourcePiece | None = None) -> None:
        """줄 하나의 뜻. 이어 쓸 때도, 다시 읽을 때도, 재생할 때도 이 규칙이다."""
        action = line["action"]
        if action == "retract":
            del to.live[line["root_id"]]
        elif action == "restore":
            earlier = self._applied(line["lines"])
            to.live, to.known, to.received = earlier.live, earlier.known, earlier.received
        else:
            if piece is None:
                piece = self._piece_at(line)
            if action == "add":
                to.live[piece.root_id] = piece
                to.received += piece.root_id not in to.known
            else:
                old = line["replaces"]
                to.live = {
                    (piece.root_id if root == old else root): (piece if root == old else held)
                    for root, held in to.live.items()
                }
            to.known.add(piece.root_id)


def _line(record: Mapping) -> bytes:
    return json_bytes(record) + b"\n"

"""source ledger: 받은 조각의 덧붙이기만 하는 기록과, 지금 유효한 조각의 순서 있는 목록.

세션의 상태 폴더에 `source_ledger.jsonl` 하나를 둔다. 조각 하나가 한 줄이고 있던 줄은 고치지
않는다. 줄은 `index`(1부터의 순서), `at`(받은 시각), `action`, `root_id`, `origin`과 조각의
내용(`kind`, `text`, 있으면 `session`, `seq`, `piece_id`)이다. 지금의 `action`은 `add` 하나다.

기록되는 것은 사용자가 넣은 관측뿐이고 `origin`은 늘 `observed`다. 모델이 만든 글
(`GeneratedText`)은 여기에 들어오지 않으므로 근거 root로 세지 않는다(docs/18 V0-24).
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from pathlib import Path

from fcl.contracts.adapter import SourcePiece
from fcl.contracts.canon import json_bytes
from fcl.contracts.errors import BAD_REQUEST, ContractError

SOURCE_LEDGER_NAME = "source_ledger.jsonl"


class SourceLedger:
    """새 기록 하나. 파일이 이미 있으면 거부한다(한 상태 폴더에 쓰는 세션은 하나다)."""

    def __init__(self, state_dir: str | os.PathLike, *, utc_now: Callable[[], str]):
        self.path = Path(state_dir) / SOURCE_LEDGER_NAME
        self._utc_now = utc_now
        self._live: dict[str, SourcePiece] = {}  # root_id → 조각. 넣은 순서다
        self._lines = 0
        try:
            self.path.open("xb").close()
        except FileExistsError:
            raise ContractError(
                BAD_REQUEST, "the state folder already has a source ledger"
            ) from None

    def __contains__(self, root_id: str) -> bool:
        return root_id in self._live

    def __len__(self) -> int:
        """유효한 조각(서로 다른 root)의 수."""
        return len(self._live)

    @property
    def pieces(self) -> tuple[SourcePiece, ...]:
        """지금 유효한 조각. 받은 순서다."""
        return tuple(self._live.values())

    def add(self, record: Mapping) -> SourcePiece:
        """새 조각의 줄을 덧붙인다. 이미 유효한 root면 거부한다: 먼저 `in`으로 본다."""
        at = self._utc_now()
        piece = SourcePiece.from_payload(record, received_at=at, ledger_index=self._lines + 1)
        if piece.root_id in self._live:
            raise ContractError(BAD_REQUEST, "the piece is already in the source ledger")
        line = {
            "index": piece.ledger_index,
            "at": at,
            "action": "add",
            "root_id": piece.root_id,
            "origin": piece.origin,
            **record,
        }
        with open(self.path, "ab") as stream:
            stream.write(json_bytes(line) + b"\n")
        self._lines += 1
        self._live[piece.root_id] = piece
        return piece

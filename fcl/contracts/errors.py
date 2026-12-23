"""계약 전체가 쓰는 예외와 문자열 오류 코드."""

from __future__ import annotations

UNSUPPORTED_OP = "UNSUPPORTED_OP"
GROUP_NOT_AVAILABLE = "GROUP_NOT_AVAILABLE"
ARM_NOT_AVAILABLE = "ARM_NOT_AVAILABLE"
FEED_NOT_CLOSED = "FEED_NOT_CLOSED"
FEED_CLOSED = "FEED_CLOSED"
REVISION_MISMATCH = "REVISION_MISMATCH"
STATE_MUTATED = "STATE_MUTATED"
STATE_LOCKED = "STATE_LOCKED"
BUDGET_EXCEEDED = "BUDGET_EXCEEDED"
LEDGER_MISMATCH = "LEDGER_MISMATCH"
CLOCK_MISMATCH = "CLOCK_MISMATCH"
SEAL_INVALID = "SEAL_INVALID"
BAD_REQUEST = "BAD_REQUEST"
INTERNAL = "INTERNAL"

ERROR_CODES = (
    UNSUPPORTED_OP,
    GROUP_NOT_AVAILABLE,
    ARM_NOT_AVAILABLE,
    FEED_NOT_CLOSED,
    FEED_CLOSED,
    REVISION_MISMATCH,
    STATE_MUTATED,
    STATE_LOCKED,
    BUDGET_EXCEEDED,
    LEDGER_MISMATCH,
    CLOCK_MISMATCH,
    SEAL_INVALID,
    BAD_REQUEST,
    INTERNAL,
)


class ContractError(Exception):
    """계약 위반. `code`는 `ERROR_CODES` 가운데 하나다."""

    def __init__(self, code: str, message: str):
        if code not in ERROR_CODES:
            raise ValueError(f"unknown error code: {code!r}")
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


class FormatError(ContractError):
    """파일이나 레코드의 형식이 계약과 다르다."""

    def __init__(self, message: str):
        super().__init__(BAD_REQUEST, message)


class SealError(ContractError):
    """봉인이 없거나 맞지 않는다. sealed 분할을 쓰면 안 된다."""

    def __init__(self, message: str):
        super().__init__(SEAL_INVALID, message)

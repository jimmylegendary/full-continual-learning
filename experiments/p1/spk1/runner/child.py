"""모델을 올려 shard를 도는 프로세스. `pool.py`가 띄운다. 손으로 부르지 않는다.

표준 입력의 첫 줄은 일감 전체의 설정(JSON)이고, 그다음 줄마다 shard id 하나(JSON 문자열)다. 하나를
끝낼 때마다 결과를 한 줄로 낸다. 입력이 닫히면 끝난다.

- 정답이 있는 파일(`ORACLE_FILES`)을 열려고 하면 막고 그 shard를 INVALID로 끝낸다. 열기를 감싼 코드가
  예외를 삼켜도 이름이 남는다. Python을 거치지 않고 여는 확장 모듈은 보지 못한다.
- 부모가 죽으면 kernel이 이 프로세스를 끝낸다(부모가 강제로 죽어도 남지 않는다).
"""

from __future__ import annotations

import ctypes
import json
import os
import signal
import sys

from experiments.p1.spk1.common.shard import ShardInvalid

ORACLE_FILES = ("oracle.jsonl", "world.json", "checks.json")
_PR_SET_PDEATHSIG = 1


class Guard:
    """정답이 있는 파일을 여는 것을 막는 audit hook."""

    def __init__(self) -> None:
        self.opened: str | None = None

    def __call__(self, event: str, arguments: tuple) -> None:
        if event != "open" or not isinstance(arguments[0], (str, bytes, os.PathLike)):
            return
        path = os.fsdecode(arguments[0])
        for name in (os.path.basename(path), os.path.basename(os.path.realpath(path))):
            if name in ORACLE_FILES:
                self.opened = name
                raise ShardInvalid(f"모델을 돌리는 프로세스가 {name}을(를) 열려고 했다")

    def take(self) -> str | None:
        found, self.opened = self.opened, None
        return found


def _die_with(parent: int) -> None:
    ctypes.CDLL(None).prctl(_PR_SET_PDEATHSIG, signal.SIGKILL)
    if os.getppid() != parent:  # 위를 부르기 전에 이미 죽었다
        os._exit(1)


def main() -> int:
    job = json.loads(sys.stdin.readline())
    _die_with(job.pop("parent"))
    guard = Guard()
    sys.addaudithook(guard)
    # 표준 출력은 결과를 주고받는 길이다. 다른 코드가 쓰는 글은 표준 오류로 보낸다.
    answers = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)

    import torch

    from experiments.p1.spk1.runner.shards import Runner

    torch.set_num_threads(job.pop("threads"))
    runner = Runner(**job, opened=guard.take)
    for line in sys.stdin:
        outcome = runner.run(json.loads(line))
        record = {
            "shard_id": outcome.shard_id,
            "status": outcome.status,
            "reason": outcome.reason,
            "skipped": outcome.skipped,
        }
        print(json.dumps(record, ensure_ascii=False), file=answers, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

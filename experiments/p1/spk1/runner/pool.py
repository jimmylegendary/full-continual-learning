"""자식 프로세스 여럿에 shard를 나눠 주고 정리한다. 이 프로세스는 모델을 올리지 않는다.

- 쉬는 자식이 다음 shard를 하나씩 가져간다. 올려 둔 기반의 shard를 먼저 가져간다.
- 자식 하나가 0이 아닌 종료 코드로 끝나면 나머지를 끝내고 `ChildDied`를 낸다. SIGTERM이나 오류로
  빠져나갈 때도 자식을 모두 끝낸다. 자기가 띄운 프로세스만 pid로 끝낸다.
- 새 세션이나 새 프로세스 그룹을 만들지 않는다(원격 실행의 감싸개가 남은 프로세스를 찾는다).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Mapping, Sequence

from experiments.p1.spk1.common import codehash, ids

CHILD = [sys.executable, "-m", "experiments.p1.spk1.runner.child"]
JUDGE = [sys.executable, "-m", "experiments.p1.spk1.judge"]
STOP_SECONDS = 5.0  # 원격 실행의 감싸개는 SIGTERM 뒤 10초를 기다린다


class ChildDied(RuntimeError):
    """자식 하나가 일을 마치지 못하고 끝났다."""


def environment(threads: int) -> dict[str, str]:
    """docs/21 §7.2의 환경 변수."""
    return {
        **os.environ,
        "PYTHONHASHSEED": "0",
        "CUBLAS_WORKSPACE_CONFIG": ":4096:8",
        "OMP_NUM_THREADS": str(threads),
        "MKL_NUM_THREADS": str(threads),
        "TOKENIZERS_PARALLELISM": "false",
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def _stop(children: Sequence[subprocess.Popen]) -> None:
    for child in children:
        if child.poll() is None:
            child.terminate()
    deadline = time.monotonic() + STOP_SECONDS
    for child in children:
        try:
            child.wait(max(0.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def run(job: Mapping, shards: Sequence[str], *, procs: int, threads: int) -> list[dict]:
    """shard마다의 결과(`child.py`가 낸 것). 준 순서로 늘어놓는다."""
    waiting, lock, outcomes = list(shards), threading.Lock(), {}

    def take(base: str | None) -> str | None:
        with lock:
            same = [one for one in waiting if ids.parse_shard_id(one).base == base]
            chosen = next(iter(same or waiting), None)
            if chosen is not None:
                waiting.remove(chosen)
            return chosen

    def serve(child: subprocess.Popen) -> None:
        base = None
        try:
            while (chosen := take(base)) is not None:
                child.stdin.write(json.dumps(chosen) + "\n")
                child.stdin.flush()
                line = child.stdout.readline()
                if not line:
                    return
                outcomes[chosen] = json.loads(line)
                print(line, end="", flush=True)
                base = ids.parse_shard_id(chosen).base
        except OSError:
            pass  # 자식이 죽었다. 종료 코드는 아래에서 본다.
        finally:
            try:
                child.stdin.close()
            except OSError:
                pass

    children: list[subprocess.Popen] = []
    servers: list[threading.Thread] = []
    first = json.dumps({**job, "threads": threads, "parent": os.getpid()}) + "\n"
    try:
        for _ in range(min(procs, len(shards))):
            child = subprocess.Popen(
                CHILD,
                cwd=codehash.REPO_ROOT,
                env=environment(threads),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
                encoding="utf-8",
            )
            children.append(child)
            child.stdin.write(first)
            child.stdin.flush()
            servers.append(threading.Thread(target=serve, args=(child,), daemon=True))
            servers[-1].start()
        while True:
            codes = [child.poll() for child in children]
            if any(codes):
                raise ChildDied(f"a model process ended with exit code {next(filter(None, codes))}")
            if None not in codes:
                break
            time.sleep(0.05)
    except BrokenPipeError:
        raise ChildDied("a model process ended before it was given its work") from None
    finally:
        _stop(children)
        for server in servers:
            server.join()
        for child in children:
            child.stdout.close()
    if missing := [one for one in shards if one not in outcomes]:
        raise ChildDied(f"no outcome for {missing}")
    return [outcomes[one] for one in shards]


def judge(*arguments: str, threads: int = 1) -> tuple[int, str]:
    """채점 프로세스(모델을 올리지 않는다)를 돌린다. (종료 코드, 표준 출력)."""
    done = subprocess.run(
        [*JUDGE, *arguments],
        cwd=codehash.REPO_ROOT,
        env=environment(threads),
        stdout=subprocess.PIPE,
        encoding="utf-8",
    )
    return done.returncode, done.stdout

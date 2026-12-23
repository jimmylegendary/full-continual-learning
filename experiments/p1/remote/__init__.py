"""원격 실행을 감싸는 얇은 러너(P1a).

    python -m experiments.p1.remote probe|prepare|launch|watch|collect|all \\
        --run-id <id> --results-dir <폴더> [-- <인스턴스에서 돌 명령>]

이미 있는 인스턴스에서 준비, 실행, 회수를 차례로 한다. 인스턴스를 만들거나 없애는 일은
하지 않는다(감독 세션의 일이다). 원격 일은 시험대 역할의 `fcl.runtime.remote`를 감싸고,
접속 정보는 그 도구와 같은 `FCL_REMOTE_*` 환경 변수로만 받는다.

`common.py`는 가림, 원격 도구 부르기, `session.json`, `steps.py`는 다섯 단계다.
"""

"""첫 실측(P1a-N2). 재는 것과 방법의 정본은 ../n2_first_measurement.md다.

    python -m experiments.p1.n2 --bases s135 s360 --items m1 m2 m3 m4 m5 m6 --gpu-class 24|48 --out <폴더>
    python -m experiments.p1.n2 tables --result <n2.json> --session <session.json>

부모(`parent.py`)는 모델을 올리지 않고 항목마다 새 프로세스(`child.py`)를 띄운다. 끝난 항목은
다시 돌 때 건너뛴다. `--rehearsal --base-dir tiny=<폴더>`는 무작위 초기화 소형 모델을 CPU에서
줄인 반복으로 돈다. 그 시간과 메모리는 어떤 어림의 근거도 아니다(`counts_as_evidence: false`).

M7(CPU 서버)은 미뤘고 여기에 없다.
"""

"""SPK-1의 첫 부분과 단계 1의 되풀이를 도는 실행기.

    python -m experiments.p1.spk1.runner plan|calibrate|settings|judge|repeat

- `plan.py`: shard 목록과 호출 수(README.md 8절). 모델도 torch도 올리지 않는다.
- `general_text.py`: 일반 글 파일의 형식과 검사.
- `world.py`: 모델을 돌리는 쪽이 읽는 세계(정답이 없다).
- `shards.py`: shard 하나의 일. `child.py`: 모델을 올려 shard를 도는 프로세스.
- `pool.py`: 자식 프로세스를 띄우고 정리한다.
- `stages.py`: 실행 전의 대조와 명령(보정, 실행 설정, 판정, 되풀이).
"""

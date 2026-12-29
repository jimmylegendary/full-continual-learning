"""기반 선택 실험(docs/18 §6.7)의 실측표를 명령 하나로 잰다.

    python -m experiments.p0.spike run --device cuda [--out <폴더>]

판정하지 않는다: 값과 구간만 적고, 표를 읽고 기반을 고르는 것은 사람의 일이다. BS-4(CPU 시간)는 재지
않는다. 여기의 정의는 이 실험 안에서만 쓰고 제품의 형식을 정하지 않는다.

- `cli`: 명령과 인자, 종료 코드
- `registry`: 재는 항목의 등록표. 항목을 더하는 자리는 여기 하나다
- `plan`: 띄울 자식의 목록
- `parent`, `child`: 부모(차례, 띄우고 기다리기)와 자식(재고 outcome 가르기)
- `worlds`: 세계와 문항
- `reading`: BS-1과 BS-2. `formats`: BS-5. `tools`: BS-6. `passkey`: BS-7. `training`: BS-3
- `records`, `report`, `stats`: part의 꼴과 근거 표시, 합치기와 표, 비율의 합과 구간
- `machine`: 환경 사실과 한도
"""

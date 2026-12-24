"""SPK-1의 채점과 판정(criteria.md 1 ~ 6절). 모델을 부르지 않는다.

저장된 출력, 정답 파일, 가지의 meta.json만 읽는다. torch를 import하지 않는다.

- `limits`: criteria.md 2절의 임계값. 여기 한 곳에만 있고 바꾸는 길이 없다
- `score`: 답과 정답 파일에서 질문마다의 표지를 낸다
- `divergence`: 가지마다 발산, 보지 못함, 유한 가운데 하나
- `cell`: 칸 하나의 행을 조각, 이웃 쌍, 가지로 모은다
- `stats`: 유리수 통계, bootstrap 구간, ΔPPL
- `rules`: 3절의 순서표와 표시, 5.1절의 기반 묶음, 5.4절의 읽기 갈림
- `readings`: 보고만 하는 보조 판독과 진단
- `eta`: 4절의 η 고르기와 보정 관문
- `settings`: 실행 설정 JSON의 형식과 검사
- `runs`: 끝난 shard들을 모아 위의 함수에 넣는다. shard의 결과 폴더의 모양이 여기 있다
- `tables`: result.json과 README.md 9절의 표
- `overall`: 필수 칸 58개의 최종 상태, SPK-1 전체의 판정, 뒤 실험에 넘기는 칸(5.2·5.3·6절)
- `stages`: 단계의 시작 조건과 다음에 돌 것, 상태의 모순, dev 되풀이(5.2·5.3·5.5절). 칸마다의
  result.json에서 SPK-1 전체의 판정을 내는 명령줄이 있다
- `__main__`: `score`, `judge`, `eta`. 첫 부분의 명령이라 「SPK-1 전체」를 언제나 NOT RUN으로 낸다
"""

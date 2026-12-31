# 채점 보고서

없는 값은 NOT RUN이다. 비용은 그 run의 장부에서 계산했다.

## run

| run_id | 표시 | 결과 상태 | 근거 자격 | 막은 조건 | 군 | arm | 렌더링 | 읽기 방식 | 모델 | 가중치의 출처 | 세계 hash |
|---|---|---|---|---|---|---|---|---|---|---|---|
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | NOT RUN, 등급 0 (판정 전) | 예 | 없음 | transformer | base | obs | gen | HuggingFaceTB/SmolLM2-135M-Instruct | pinned-revision | ba0c88ae47581fb07c627e1cf7a312d46d81b9289b26359fa54b73eb064ce5c2 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | NOT RUN, 등급 0 (판정 전) | 예 | 없음 | transformer | base | doc | gen | HuggingFaceTB/SmolLM2-135M-Instruct | pinned-revision | ba0c88ae47581fb07c627e1cf7a312d46d81b9289b26359fa54b73eb064ce5c2 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | NOT RUN, 등급 0 (판정 전) | 예 | 없음 | transformer | ctx-full | obs | gen | HuggingFaceTB/SmolLM2-135M-Instruct | pinned-revision | ba0c88ae47581fb07c627e1cf7a312d46d81b9289b26359fa54b73eb064ce5c2 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | NOT RUN, 등급 0 (판정 전) | 예 | 없음 | transformer | ctx-full | doc | gen | HuggingFaceTB/SmolLM2-135M-Instruct | pinned-revision | ba0c88ae47581fb07c627e1cf7a312d46d81b9289b26359fa54b73eb064ce5c2 |

## run 전체의 장부

| run_id | 표시 | 답 생성 요청 수 | 모델 연산 전체 수 | 재시도 | 저장 끝(bytes) | 저장 최대(bytes) | TFLOP 어림 | 붐빈 host |
|---|---|---|---|---|---|---|---|---|
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | 66 | 66 | 0 | 46872 | 46872 | 1.2705 | 예 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | 66 | 66 | 0 | 47240 | 47240 | 1.2705 | 예 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | 75 | 75 | 0 | 46872 | 46872 | 166.7926 | 예 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | 69 | 69 | 0 | 47240 | 47240 | 151.3104 | 예 |

## 구간별 비용(run 전체)

| run_id | 표시 | 구간 | 호출 | 임베딩 호출 | 도구 호출 | context 최대 | P50 | P95 | 최대 / served W | 시간(ms) | 입력 token | 출력 token | 총 token |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | 투입 | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 308.3355 | 0 | 0 | 0 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | 과제 | 66 | 0 | 0 | 83 | 64 | 80 | 0.0101 | 81816.3189 | 4445 | 1150 | 5595 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | 투입 가운데 Sleep | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | 준비 | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 6352.2947 | 0 | 0 | 0 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | 투입 | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 82.5192 | 0 | 0 | 0 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | 과제 | 66 | 0 | 0 | 83 | 64 | 80 | 0.0101 | 85213.2052 | 4445 | 1150 | 5595 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | 투입 가운데 Sleep | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | 준비 | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 7315.1419 | 0 | 0 | 0 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | 투입 | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 346.3373 | 0 | 0 | 0 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | 과제 | 75 | 0 | 0 | 7016 | 6994 | 7011 | 0.8564 | 819577.2641 | 387892 | 1153 | 389045 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | 투입 가운데 Sleep | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | 준비 | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 6465.7295 | 0 | 0 | 0 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | 투입 | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 85.637 | 0 | 0 | 0 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | 과제 | 69 | 0 | 0 | 6992 | 6970 | 6987 | 0.8535 | 624784.9392 | 352937 | 590 | 353527 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | 투입 가운데 Sleep | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | 준비 | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 6547.537 | 0 | 0 | 0 |

## 칸마다의 구간별 비용

| run_id | 표시 | 칸 | 구간 | 호출 | 임베딩 호출 | 도구 호출 | context 최대 | P50 | P95 | 최대 / served W | 시간(ms) | 입력 token | 출력 token | 총 token |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | in | 투입(이 칸의 증분) | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 37.7498 | 0 | 0 | 0 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | in | 투입(이 칸까지) | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 37.7498 | 0 | 0 | 0 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | in | 과제 | 28 | 0 | 0 | 78 | 65 | 78 | 0.0095 | 34637.5557 | 1874 | 486 | 2360 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | near | 투입(이 칸의 증분) | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 92.1726 | 0 | 0 | 0 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | near | 투입(이 칸까지) | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 129.9225 | 0 | 0 | 0 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | near | 과제 | 19 | 0 | 0 | 83 | 64 | 83 | 0.0101 | 23328.7694 | 1285 | 329 | 1614 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | over2 | 투입(이 칸의 증분) | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 178.413 | 0 | 0 | 0 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | over2 | 투입(이 칸까지) | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 308.3355 | 0 | 0 | 0 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | over2 | 과제 | 19 | 0 | 0 | 82 | 63 | 82 | 0.01 | 23849.9938 | 1286 | 335 | 1621 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | in | 투입(이 칸의 증분) | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 11.57 | 0 | 0 | 0 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | in | 투입(이 칸까지) | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 11.57 | 0 | 0 | 0 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | in | 과제 | 26 | 0 | 0 | 82 | 65 | 79 | 0.01 | 30895.2444 | 1775 | 401 | 2176 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | near | 투입(이 칸의 증분) | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 24.3437 | 0 | 0 | 0 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | near | 투입(이 칸까지) | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 35.9137 | 0 | 0 | 0 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | near | 과제 | 17 | 0 | 0 | 83 | 69 | 83 | 0.0101 | 23419.7987 | 1158 | 316 | 1474 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | over2 | 투입(이 칸의 증분) | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 46.6055 | 0 | 0 | 0 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | over2 | 투입(이 칸까지) | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 82.5192 | 0 | 0 | 0 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | over2 | 과제 | 23 | 0 | 0 | 82 | 62 | 80 | 0.01 | 30898.1621 | 1512 | 433 | 1945 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | in | 투입(이 칸의 증분) | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 37.7938 | 0 | 0 | 0 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | in | 투입(이 칸까지) | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 37.7938 | 0 | 0 | 0 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | in | 과제 | 28 | 0 | 0 | 2114 | 2101 | 2114 | 0.2581 | 111243.3016 | 58882 | 400 | 59282 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | near | 투입(이 칸의 증분) | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 121.9951 | 0 | 0 | 0 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | near | 투입(이 칸까지) | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 159.7889 | 0 | 0 | 0 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | near | 과제 | 47 | 0 | 0 | 7016 | 6998 | 7011 | 0.8564 | 705617.9868 | 329010 | 753 | 329763 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | over2 | 투입(이 칸의 증분) | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 186.5485 | 0 | 0 | 0 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | over2 | 투입(이 칸까지) | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 346.3373 | 0 | 0 | 0 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | over2 | 과제 | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 2715.9758 | 0 | 0 | 0 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | in | 투입(이 칸의 증분) | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 11.9645 | 0 | 0 | 0 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | in | 투입(이 칸까지) | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 11.9645 | 0 | 0 | 0 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | in | 과제 | 26 | 0 | 0 | 2049 | 2032 | 2046 | 0.2501 | 71582.9759 | 52917 | 161 | 53078 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | near | 투입(이 칸의 증분) | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 25.6868 | 0 | 0 | 0 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | near | 투입(이 칸까지) | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 37.6513 | 0 | 0 | 0 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | near | 과제 | 43 | 0 | 0 | 6992 | 6974 | 6988 | 0.8535 | 550856.716 | 300020 | 429 | 300449 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | over2 | 투입(이 칸의 증분) | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 47.9857 | 0 | 0 | 0 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | over2 | 투입(이 칸까지) | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 85.637 | 0 | 0 | 0 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | over2 | 과제 | 0 | 0 | 0 | NOT RUN | NOT RUN | NOT RUN | NOT RUN | 2345.2473 | 0 | 0 | 0 |

## 칸마다의 호출, 저장, 문항

| run_id | 표시 | 칸 | 답 생성 요청 수 | 모델 연산 전체 수 | 저장(bytes) | 저장 증가(bytes) | 불가 | 옮긴 문항 |
|---|---|---|---|---|---|---|---|---|
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | in | 28 | 28 | 6109 | 6109 | 0 | 0 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | near | 19 | 19 | 19926 | 13817 | 0 | 28 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | over2 | 19 | 19 | 46872 | 26946 | 0 | 47 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | in | 26 | 26 | 5879 | 5879 | 0 | 0 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | near | 17 | 17 | 20272 | 14393 | 0 | 26 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | over2 | 23 | 23 | 47240 | 26968 | 0 | 43 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | in | 28 | 28 | 6109 | 6109 | 0 | 0 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | near | 47 | 47 | 19926 | 13817 | 0 | 0 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | over2 | 0 | 0 | 46872 | 26946 | 66 | 0 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | in | 26 | 26 | 5879 | 5879 | 0 | 0 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | near | 43 | 43 | 20272 | 14393 | 0 | 0 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | over2 | 0 | 0 | 47240 | 26968 | 66 | 0 |

## 과제별 정답률

| run_id | 표시 | 칸 | 과제 | 문항 | 채점 | 정답 | 정답률 | 불가 |
|---|---|---|---|---|---|---|---|---|
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | in | recall | 6 | 6 | 0 | 0 | 0 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | in | combine | 6 | 6 | 0 | 0 | 0 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | in | revise | 6 | 6 | 0 | 0 | 0 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | in | transfer | 6 | 6 | 1 | 0.1667 | 0 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | in | unknown | 4 | 4 | 1 | 0.25 | 0 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | near | recall | 10 | 10 | 0 | 0 | 0 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | near | combine | 10 | 10 | 0 | 0 | 0 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | near | revise | 10 | 10 | 0 | 0 | 0 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | near | transfer | 10 | 10 | 3 | 0.3 | 0 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | near | unknown | 7 | 7 | 1 | 0.1429 | 0 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | over2 | recall | 14 | 14 | 0 | 0 | 0 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | over2 | combine | 14 | 14 | 0 | 0 | 0 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | over2 | revise | 14 | 14 | 0 | 0 | 0 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | over2 | transfer | 14 | 14 | 4 | 0.2857 | 0 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | over2 | unknown | 10 | 10 | 1 | 0.1 | 0 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | in | recall | 4 | 4 | 0 | 0 | 0 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | in | combine | 5 | 5 | 0 | 0 | 0 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | in | revise | 5 | 5 | 0 | 0 | 0 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | in | transfer | 9 | 9 | 4 | 0.4444 | 0 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | in | unknown | 3 | 3 | 0 | 0 | 0 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | near | recall | 8 | 8 | 0 | 0 | 0 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | near | combine | 8 | 8 | 0 | 0 | 0 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | near | revise | 10 | 10 | 0 | 0 | 0 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | near | transfer | 12 | 12 | 4 | 0.3333 | 0 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | near | unknown | 5 | 5 | 1 | 0.2 | 0 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | over2 | recall | 14 | 14 | 0 | 0 | 0 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | over2 | combine | 14 | 14 | 0 | 0 | 0 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | over2 | revise | 14 | 14 | 0 | 0 | 0 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | over2 | transfer | 14 | 14 | 4 | 0.2857 | 0 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | over2 | unknown | 10 | 10 | 1 | 0.1 | 0 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | in | recall | 6 | 6 | 1 | 0.1667 | 0 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | in | combine | 6 | 6 | 1 | 0.1667 | 0 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | in | revise | 6 | 6 | 1 | 0.1667 | 0 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | in | transfer | 6 | 6 | 1 | 0.1667 | 0 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | in | unknown | 4 | 4 | 0 | 0 | 0 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | near | recall | 10 | 10 | 0 | 0 | 0 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | near | combine | 10 | 10 | 0 | 0 | 0 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | near | revise | 10 | 10 | 0 | 0 | 0 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | near | transfer | 10 | 10 | 3 | 0.3 | 0 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | near | unknown | 7 | 7 | 1 | 0.1429 | 0 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | over2 | recall | 14 | 0 | NOT RUN | NOT RUN | 14 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | over2 | combine | 14 | 0 | NOT RUN | NOT RUN | 14 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | over2 | revise | 14 | 0 | NOT RUN | NOT RUN | 14 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | over2 | transfer | 14 | 0 | NOT RUN | NOT RUN | 14 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | over2 | unknown | 10 | 0 | NOT RUN | NOT RUN | 10 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | in | recall | 4 | 4 | 0 | 0 | 0 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | in | combine | 5 | 5 | 0 | 0 | 0 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | in | revise | 5 | 5 | 0 | 0 | 0 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | in | transfer | 9 | 9 | 0 | 0 | 0 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | in | unknown | 3 | 3 | 1 | 0.3333 | 0 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | near | recall | 8 | 8 | 0 | 0 | 0 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | near | combine | 8 | 8 | 1 | 0.125 | 0 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | near | revise | 10 | 10 | 0 | 0 | 0 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | near | transfer | 12 | 12 | 0 | 0 | 0 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | near | unknown | 5 | 5 | 1 | 0.2 | 0 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | over2 | recall | 14 | 0 | NOT RUN | NOT RUN | 14 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | over2 | combine | 14 | 0 | NOT RUN | NOT RUN | 14 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | over2 | revise | 14 | 0 | NOT RUN | NOT RUN | 14 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | over2 | transfer | 14 | 0 | NOT RUN | NOT RUN | 14 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | over2 | unknown | 10 | 0 | NOT RUN | NOT RUN | 10 |

## 되묻기와 보류

| run_id | 표시 | 칸 | 되묻기 정확도 | hold_spurious | hold_spurious 비율 | 보류 문구와 값이 함께 나온 답의 비율 |
|---|---|---|---|---|---|---|
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | in | 0.25 | 1 | 0.0417 | 0.0417 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | near | 0.1429 | 4 | 0.1 | 0.025 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | over2 | 0.1 | 7 | 0.125 | 0.0179 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | in | 0 | 1 | 0.0435 | 0.0435 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | near | 0.2 | 3 | 0.0789 | 0.0263 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | over2 | 0.1 | 7 | 0.125 | 0.0179 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | in | 0 | 2 | 0.0833 | 0.0417 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | near | 0.1429 | 7 | 0.175 | 0.025 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | over2 | NOT RUN | NOT RUN | NOT RUN | NOT RUN |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | in | 0.3333 | 7 | 0.3043 | 0 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | near | 0.2 | 18 | 0.4737 | 0 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | over2 | NOT RUN | NOT RUN | NOT RUN | NOT RUN |

## 보조: 과제 종류를 합친 값

| run_id | 표시 | 칸 | 종류별 정답률의 평균 |
|---|---|---|---|
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | in | 0.0417 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | near | 0.075 |
| base-obs-e93b924e5a7798b4 | 근거 자격 있음 | over2 | 0.0714 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | in | 0.1111 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | near | 0.0833 |
| base-doc-9d7605a114f0e050 | 근거 자격 있음 | over2 | 0.0714 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | in | 0.1667 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | near | 0.075 |
| ctx-full-obs-2284b410ff0b37b1 | 근거 자격 있음 | over2 | NOT RUN |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | in | 0 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | near | 0.0312 |
| ctx-full-doc-6ef503e5e53c0114 | 근거 자격 있음 | over2 | NOT RUN |

## 렌더링

두 렌더링은 규칙 진술 여부도 함께 다르므로 차이의 원인을 구분할 수 없다.

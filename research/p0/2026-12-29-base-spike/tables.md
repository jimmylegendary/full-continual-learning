고정 revision의 가중치, 깨끗한 코드, 줄이지 않은 실행

# 기반 선택 실험의 실측표

- 모델 SmolLM2-135M-Instruct: HuggingFaceTB/SmolLM2-135M-Instruct@12fd25f77366fa6b3b4b768ec3050bf629380bac
- 모델 SmolLM2-360M-Instruct: HuggingFaceTB/SmolLM2-360M-Instruct@a10cc1512eabd3dde888204e902eca88bddb4951
- 장치 cuda, GPU NVIDIA GeForce RTX 4090, thread 11
- 코드 62deba6a694d0c8bdc8417e850ae9f98efb01068
- 이 표는 판정하지 않는다. 값과 구간만 적는다

## 자식의 끝

| 항목 | 상태 | ok | oom | error | timeout |
|---|---|---|---|---|---|
| 빠른 단계 | RAN | 8 | 0 | 0 | 0 |
| BS-1 | RAN | 2 | 0 | 0 | 0 |
| BS-2 | RAN | 4 | 0 | 0 | 0 |
| BS-5 | RAN | 2 | 0 | 0 | 0 |
| BS-6 | RAN | 2 | 0 | 0 | 0 |
| BS-7 | RAN | 8 | 0 | 0 | 0 |
| BS-3 | RAN | 28 | 4 | 0 | 0 |

- SmolLM2-135M-Instruct long.BS-3.lora.8192.float32: oom, OutOfMemoryError: CUDA out of memory. Tried to allocate 1.50 GiB. GPU 0 has a total capacity of 23.54 GiB of which 1.32 GiB is free. Including non-PyTorch memory, this process has 22.21 GiB memory in use. Of the allocated memory 21.02 GiB is allocated by PyTorch, and 735.11 MiB is reserved by PyTorc …
- SmolLM2-360M-Instruct long.BS-3.lora.8192.float32: oom, OutOfMemoryError: CUDA out of memory. Tried to allocate 80.00 MiB. GPU 0 has a total capacity of 23.54 GiB of which 78.56 MiB is free. Including non-PyTorch memory, this process has 23.46 GiB memory in use. Of the allocated memory 21.99 GiB is allocated by PyTorch, and 1018.68 MiB is reserved by PyT …
- SmolLM2-360M-Instruct long.BS-3.lora.8192.bfloat16: oom, OutOfMemoryError: CUDA out of memory. Tried to allocate 1.50 GiB. GPU 0 has a total capacity of 23.54 GiB of which 418.56 MiB is free. Including non-PyTorch memory, this process has 23.13 GiB memory in use. Of the allocated memory 21.33 GiB is allocated by PyTorch, and 1.32 GiB is reserved by PyTorc …
- SmolLM2-360M-Instruct long.BS-3.stub.8192.float32: oom, OutOfMemoryError: CUDA out of memory. Tried to allocate 30.00 MiB. GPU 0 has a total capacity of 23.54 GiB of which 22.56 MiB is free. Including non-PyTorch memory, this process has 23.51 GiB memory in use. Of the allocated memory 22.45 GiB is allocated by PyTorch, and 598.18 MiB is reserved by PyTo …

빠른 단계의 값은 quick.json에 있다.

## BS-1 천장: 근거 조각을 주면 푸는가

| 모델 | 읽기 방식 | 종류 | 맞은 수 / 채점된 수 [95% 구간] (이 실험의 집계) | 세계 평균 | 형식 실패 | 재질문 | 보류 | unavailable | 무작위 기준 |
|---|---|---|---|---|---|---|---|---|---|
| SmolLM2-135M-Instruct | gen | recall | 12 / 50 [0.143, 0.374] | 0.240 (세계 10개) | 19 | 0 | 8 | 0 | - |
| SmolLM2-135M-Instruct | gen | combine | 5 / 50 [0.043, 0.214] | 0.100 (세계 10개) | 22 | 2 | 12 | 0 | - |
| SmolLM2-135M-Instruct | gen | revise | 11 / 50 [0.128, 0.352] | 0.220 (세계 10개) | 20 | 2 | 7 | 0 | - |
| SmolLM2-135M-Instruct | gen | transfer | 7 / 50 [0.070, 0.262] | 0.140 (세계 10개) | 24 | 2 | 9 | 0 | - |
| SmolLM2-135M-Instruct | gen | 전체 | 35 / 200 [0.129, 0.234] | 0.175 (세계 10개) | 85 | 6 | 36 | 0 | - |
| SmolLM2-135M-Instruct | choice-pmi | recall | 13 / 50 [0.159, 0.396] | 0.260 (세계 10개) | 0 | 0 | 37 | 0 | 1/5 |
| SmolLM2-135M-Instruct | choice-pmi | combine | 0 / 50 [0.000, 0.071] | 0.000 (세계 10개) | 0 | 0 | 50 | 0 | 1/5 |
| SmolLM2-135M-Instruct | choice-pmi | revise | 0 / 50 [0.000, 0.071] | 0.000 (세계 10개) | 0 | 0 | 50 | 0 | 1/5 |
| SmolLM2-135M-Instruct | choice-pmi | transfer | 0 / 50 [0.000, 0.071] | 0.000 (세계 10개) | 0 | 0 | 50 | 0 | 1/5 |
| SmolLM2-135M-Instruct | choice-pmi | 전체 | 13 / 200 [0.038, 0.108] | 0.065 (세계 10개) | 0 | 0 | 187 | 0 | 1/5 |
| SmolLM2-135M-Instruct | gen | revise(옛 문장 없음) | 6 / 50 [0.056, 0.238] | 0.120 (세계 10개) | 28 | 3 | 5 | 0 | - |
| SmolLM2-135M-Instruct | choice-pmi | revise(옛 문장 없음) | 0 / 50 [0.000, 0.071] | 0.000 (세계 10개) | 0 | 0 | 50 | 0 | 1/5 |
| SmolLM2-360M-Instruct | gen | recall | 25 / 50 [0.366, 0.634] | 0.500 (세계 10개) | 11 | 0 | 5 | 0 | - |
| SmolLM2-360M-Instruct | gen | combine | 18 / 50 [0.241, 0.499] | 0.360 (세계 10개) | 17 | 0 | 2 | 0 | - |
| SmolLM2-360M-Instruct | gen | revise | 20 / 50 [0.276, 0.538] | 0.400 (세계 10개) | 5 | 2 | 9 | 0 | - |
| SmolLM2-360M-Instruct | gen | transfer | 9 / 50 [0.098, 0.308] | 0.180 (세계 10개) | 22 | 1 | 11 | 0 | - |
| SmolLM2-360M-Instruct | gen | 전체 | 72 / 200 [0.297, 0.429] | 0.360 (세계 10개) | 55 | 3 | 27 | 0 | - |
| SmolLM2-360M-Instruct | choice-pmi | recall | 16 / 50 [0.208, 0.458] | 0.320 (세계 10개) | 0 | 0 | 33 | 0 | 1/5 |
| SmolLM2-360M-Instruct | choice-pmi | combine | 1 / 50 [0.004, 0.105] | 0.020 (세계 10개) | 0 | 0 | 49 | 0 | 1/5 |
| SmolLM2-360M-Instruct | choice-pmi | revise | 5 / 50 [0.043, 0.214] | 0.100 (세계 10개) | 0 | 0 | 44 | 0 | 1/5 |
| SmolLM2-360M-Instruct | choice-pmi | transfer | 3 / 50 [0.021, 0.162] | 0.060 (세계 10개) | 0 | 0 | 47 | 0 | 1/5 |
| SmolLM2-360M-Instruct | choice-pmi | 전체 | 25 / 200 [0.086, 0.178] | 0.125 (세계 10개) | 0 | 0 | 173 | 0 | 1/5 |
| SmolLM2-360M-Instruct | gen | revise(옛 문장 없음) | 15 / 50 [0.191, 0.438] | 0.300 (세계 10개) | 12 | 5 | 12 | 0 | - |
| SmolLM2-360M-Instruct | choice-pmi | revise(옛 문장 없음) | 4 / 50 [0.032, 0.188] | 0.080 (세계 10개) | 0 | 0 | 46 | 0 | 1/5 |

- 구간은 문항이 서로 독립이라고 본 값이다. 같은 세계의 문항은 묶여 있다
- revise 줄과 전체 줄은 고쳐진 옛 문장까지 준 값이다. 곁줄은 옛 문장을 빼고 준 것이고 전체에 들지 않는다
- SmolLM2-135M-Instruct: 옛 문장까지 준 글과 뺀 글이 같은 revise 문항 4개(그 가운데 옛 문장의 글이 따로 없는 것 0개)
- SmolLM2-135M-Instruct: 빠른 단계와 긴 단계의 답: gen 40개 가운데 0개가 다름; choice-pmi 40개 가운데 0개가 다름
- SmolLM2-360M-Instruct: 옛 문장까지 준 글과 뺀 글이 같은 revise 문항 4개(그 가운데 옛 문장의 글이 따로 없는 것 0개)
- SmolLM2-360M-Instruct: 빠른 단계와 긴 단계의 답: gen 40개 가운데 0개가 다름; choice-pmi 40개 가운데 0개가 다름

## BS-2 바닥: 정보 없이 못 푸는가

| 모델 | 대조 | 읽기 방식 | 종류 | 맞은 수 / 채점된 수 [95% 구간] (이 실험의 집계) | 세계 평균 | 형식 실패 | 재질문 | 보류 | unavailable | 무작위 기준 | BS-1 − BS-2 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| SmolLM2-135M-Instruct | 근거 없음 | gen | recall | 0 / 50 [0.000, 0.071] | 0.000 (세계 10개) | 34 | 0 | 5 | 0 | - | +0.240 (12 − 0, 짝 50) |
| SmolLM2-135M-Instruct | 근거 없음 | gen | combine | 0 / 50 [0.000, 0.071] | 0.000 (세계 10개) | 48 | 0 | 2 | 0 | - | +0.100 (5 − 0, 짝 50) |
| SmolLM2-135M-Instruct | 근거 없음 | gen | revise | 0 / 50 [0.000, 0.071] | 0.000 (세계 10개) | 44 | 0 | 6 | 0 | - | +0.220 (11 − 0, 짝 50) |
| SmolLM2-135M-Instruct | 근거 없음 | gen | transfer | 10 / 50 [0.112, 0.330] | 0.200 (세계 10개) | 29 | 0 | 11 | 0 | - | -0.060 (7 − 10, 짝 50) |
| SmolLM2-135M-Instruct | 근거 없음 | gen | 전체 | 10 / 200 [0.027, 0.090] | 0.050 (세계 10개) | 155 | 0 | 24 | 0 | - | +0.125 (35 − 10, 짝 200) |
| SmolLM2-135M-Instruct | 근거 없음 | choice-pmi | recall | 0 / 50 [0.000, 0.071] | 0.000 (세계 10개) | 0 | 0 | 50 | 0 | 1/5 | +0.260 (13 − 0, 짝 50) |
| SmolLM2-135M-Instruct | 근거 없음 | choice-pmi | combine | 0 / 50 [0.000, 0.071] | 0.000 (세계 10개) | 0 | 0 | 50 | 0 | 1/5 | +0.000 (0 − 0, 짝 50) |
| SmolLM2-135M-Instruct | 근거 없음 | choice-pmi | revise | 0 / 50 [0.000, 0.071] | 0.000 (세계 10개) | 0 | 0 | 50 | 0 | 1/5 | +0.000 (0 − 0, 짝 50) |
| SmolLM2-135M-Instruct | 근거 없음 | choice-pmi | transfer | 0 / 50 [0.000, 0.071] | 0.000 (세계 10개) | 0 | 0 | 50 | 0 | 1/5 | +0.000 (0 − 0, 짝 50) |
| SmolLM2-135M-Instruct | 근거 없음 | choice-pmi | 전체 | 0 / 200 [0.000, 0.019] | 0.000 (세계 10개) | 0 | 0 | 200 | 0 | 1/5 | +0.065 (13 − 0, 짝 200) |
| SmolLM2-135M-Instruct | 정답 prior만 | choice-pmi | recall | 12 / 50 [0.143, 0.374] | 0.240 (세계 10개) | 0 | 0 | 13 | 0 | 1/5 | +0.020 (13 − 12, 짝 50) |
| SmolLM2-135M-Instruct | 정답 prior만 | choice-pmi | combine | 10 / 50 [0.112, 0.330] | 0.200 (세계 10개) | 0 | 0 | 0 | 0 | 1/5 | -0.200 (0 − 10, 짝 50) |
| SmolLM2-135M-Instruct | 정답 prior만 | choice-pmi | revise | 8 / 50 [0.083, 0.285] | 0.160 (세계 10개) | 0 | 0 | 0 | 0 | 1/5 | -0.160 (0 − 8, 짝 50) |
| SmolLM2-135M-Instruct | 정답 prior만 | choice-pmi | transfer | 17 / 50 [0.224, 0.478] | 0.340 (세계 10개) | 0 | 0 | 0 | 0 | 1/5 | -0.340 (0 − 17, 짝 50) |
| SmolLM2-135M-Instruct | 정답 prior만 | choice-pmi | 전체 | 47 / 200 [0.182, 0.298] | 0.235 (세계 10개) | 0 | 0 | 13 | 0 | 1/5 | -0.170 (13 − 47, 짝 200) |
| SmolLM2-135M-Instruct | 무관한 조각만 | gen | recall | 1 / 50 [0.004, 0.105] | 0.020 (세계 10개) | 31 | 1 | 9 | 0 | - | +0.220 (12 − 1, 짝 50) |
| SmolLM2-135M-Instruct | 무관한 조각만 | gen | combine | 1 / 50 [0.004, 0.105] | 0.020 (세계 10개) | 26 | 1 | 15 | 0 | - | +0.080 (5 − 1, 짝 50) |
| SmolLM2-135M-Instruct | 무관한 조각만 | gen | revise | 1 / 50 [0.004, 0.105] | 0.020 (세계 10개) | 28 | 2 | 12 | 0 | - | +0.200 (11 − 1, 짝 50) |
| SmolLM2-135M-Instruct | 무관한 조각만 | gen | transfer | 3 / 50 [0.021, 0.162] | 0.060 (세계 10개) | 33 | 2 | 14 | 0 | - | +0.080 (7 − 3, 짝 50) |
| SmolLM2-135M-Instruct | 무관한 조각만 | gen | 전체 | 6 / 200 [0.014, 0.064] | 0.030 (세계 10개) | 118 | 6 | 50 | 0 | - | +0.145 (35 − 6, 짝 200) |
| SmolLM2-135M-Instruct | 무관한 조각만 | choice-pmi | recall | 0 / 50 [0.000, 0.071] | 0.000 (세계 10개) | 0 | 0 | 49 | 0 | 1/5 | +0.260 (13 − 0, 짝 50) |
| SmolLM2-135M-Instruct | 무관한 조각만 | choice-pmi | combine | 0 / 50 [0.000, 0.071] | 0.000 (세계 10개) | 0 | 0 | 50 | 0 | 1/5 | +0.000 (0 − 0, 짝 50) |
| SmolLM2-135M-Instruct | 무관한 조각만 | choice-pmi | revise | 0 / 50 [0.000, 0.071] | 0.000 (세계 10개) | 0 | 0 | 50 | 0 | 1/5 | +0.000 (0 − 0, 짝 50) |
| SmolLM2-135M-Instruct | 무관한 조각만 | choice-pmi | transfer | 0 / 50 [0.000, 0.071] | 0.000 (세계 10개) | 0 | 0 | 50 | 0 | 1/5 | +0.000 (0 − 0, 짝 50) |
| SmolLM2-135M-Instruct | 무관한 조각만 | choice-pmi | 전체 | 0 / 200 [0.000, 0.019] | 0.000 (세계 10개) | 0 | 0 | 199 | 0 | 1/5 | +0.065 (13 − 0, 짝 200) |
| SmolLM2-360M-Instruct | 근거 없음 | gen | recall | 0 / 50 [0.000, 0.071] | 0.000 (세계 10개) | 25 | 0 | 13 | 0 | - | +0.500 (25 − 0, 짝 50) |
| SmolLM2-360M-Instruct | 근거 없음 | gen | combine | 0 / 50 [0.000, 0.071] | 0.000 (세계 10개) | 29 | 0 | 21 | 0 | - | +0.360 (18 − 0, 짝 50) |
| SmolLM2-360M-Instruct | 근거 없음 | gen | revise | 0 / 50 [0.000, 0.071] | 0.000 (세계 10개) | 29 | 0 | 21 | 0 | - | +0.400 (20 − 0, 짝 50) |
| SmolLM2-360M-Instruct | 근거 없음 | gen | transfer | 4 / 50 [0.032, 0.188] | 0.080 (세계 10개) | 34 | 0 | 12 | 0 | - | +0.100 (9 − 4, 짝 50) |
| SmolLM2-360M-Instruct | 근거 없음 | gen | 전체 | 4 / 200 [0.008, 0.050] | 0.020 (세계 10개) | 117 | 0 | 67 | 0 | - | +0.340 (72 − 4, 짝 200) |
| SmolLM2-360M-Instruct | 근거 없음 | choice-pmi | recall | 1 / 50 [0.004, 0.105] | 0.020 (세계 10개) | 0 | 0 | 49 | 0 | 1/5 | +0.300 (16 − 1, 짝 50) |
| SmolLM2-360M-Instruct | 근거 없음 | choice-pmi | combine | 0 / 50 [0.000, 0.071] | 0.000 (세계 10개) | 0 | 0 | 50 | 0 | 1/5 | +0.020 (1 − 0, 짝 50) |
| SmolLM2-360M-Instruct | 근거 없음 | choice-pmi | revise | 0 / 50 [0.000, 0.071] | 0.000 (세계 10개) | 0 | 0 | 50 | 0 | 1/5 | +0.100 (5 − 0, 짝 50) |
| SmolLM2-360M-Instruct | 근거 없음 | choice-pmi | transfer | 1 / 50 [0.004, 0.105] | 0.020 (세계 10개) | 0 | 0 | 49 | 0 | 1/5 | +0.040 (3 − 1, 짝 50) |
| SmolLM2-360M-Instruct | 근거 없음 | choice-pmi | 전체 | 2 / 200 [0.003, 0.036] | 0.010 (세계 10개) | 0 | 0 | 198 | 0 | 1/5 | +0.115 (25 − 2, 짝 200) |
| SmolLM2-360M-Instruct | 정답 prior만 | choice-pmi | recall | 7 / 50 [0.070, 0.262] | 0.140 (세계 10개) | 0 | 0 | 14 | 0 | 1/5 | +0.180 (16 − 7, 짝 50) |
| SmolLM2-360M-Instruct | 정답 prior만 | choice-pmi | combine | 9 / 50 [0.098, 0.308] | 0.180 (세계 10개) | 0 | 0 | 1 | 0 | 1/5 | -0.160 (1 − 9, 짝 50) |
| SmolLM2-360M-Instruct | 정답 prior만 | choice-pmi | revise | 11 / 50 [0.128, 0.352] | 0.220 (세계 10개) | 0 | 0 | 0 | 0 | 1/5 | -0.120 (5 − 11, 짝 50) |
| SmolLM2-360M-Instruct | 정답 prior만 | choice-pmi | transfer | 10 / 50 [0.112, 0.330] | 0.200 (세계 10개) | 0 | 0 | 0 | 0 | 1/5 | -0.140 (3 − 10, 짝 50) |
| SmolLM2-360M-Instruct | 정답 prior만 | choice-pmi | 전체 | 37 / 200 [0.137, 0.245] | 0.185 (세계 10개) | 0 | 0 | 15 | 0 | 1/5 | -0.060 (25 − 37, 짝 200) |
| SmolLM2-360M-Instruct | 무관한 조각만 | gen | recall | 1 / 50 [0.004, 0.105] | 0.020 (세계 10개) | 25 | 0 | 7 | 0 | - | +0.480 (25 − 1, 짝 50) |
| SmolLM2-360M-Instruct | 무관한 조각만 | gen | combine | 3 / 50 [0.021, 0.162] | 0.060 (세계 10개) | 23 | 0 | 9 | 0 | - | +0.300 (18 − 3, 짝 50) |
| SmolLM2-360M-Instruct | 무관한 조각만 | gen | revise | 0 / 50 [0.000, 0.071] | 0.000 (세계 10개) | 31 | 2 | 11 | 0 | - | +0.400 (20 − 0, 짝 50) |
| SmolLM2-360M-Instruct | 무관한 조각만 | gen | transfer | 4 / 50 [0.032, 0.188] | 0.080 (세계 10개) | 33 | 0 | 12 | 0 | - | +0.100 (9 − 4, 짝 50) |
| SmolLM2-360M-Instruct | 무관한 조각만 | gen | 전체 | 8 / 200 [0.020, 0.077] | 0.040 (세계 10개) | 112 | 2 | 39 | 0 | - | +0.320 (72 − 8, 짝 200) |
| SmolLM2-360M-Instruct | 무관한 조각만 | choice-pmi | recall | 2 / 50 [0.011, 0.135] | 0.040 (세계 10개) | 0 | 0 | 47 | 0 | 1/5 | +0.280 (16 − 2, 짝 50) |
| SmolLM2-360M-Instruct | 무관한 조각만 | choice-pmi | combine | 0 / 50 [0.000, 0.071] | 0.000 (세계 10개) | 0 | 0 | 50 | 0 | 1/5 | +0.020 (1 − 0, 짝 50) |
| SmolLM2-360M-Instruct | 무관한 조각만 | choice-pmi | revise | 0 / 50 [0.000, 0.071] | 0.000 (세계 10개) | 0 | 0 | 50 | 0 | 1/5 | +0.100 (5 − 0, 짝 50) |
| SmolLM2-360M-Instruct | 무관한 조각만 | choice-pmi | transfer | 3 / 50 [0.021, 0.162] | 0.060 (세계 10개) | 0 | 0 | 47 | 0 | 1/5 | +0.000 (3 − 3, 짝 50) |
| SmolLM2-360M-Instruct | 무관한 조각만 | choice-pmi | 전체 | 5 / 200 [0.011, 0.057] | 0.025 (세계 10개) | 0 | 0 | 194 | 0 | 1/5 | +0.100 (25 − 5, 짝 200) |

- 구간은 문항이 서로 독립이라고 본 값이다. 같은 세계의 문항은 묶여 있다
- BS-1 − BS-2는 두 쪽에서 모두 채점된 같은 문항의 비율의 차이고, 괄호는 두 쪽의 맞은 수와 짝의 수다
- 정답 prior만은 근거 없음의 choice-pmi 답에 든 사전 점수로 고른 것이다(호출을 더하지 않음)
- SmolLM2-135M-Instruct: 무관한 조각을 고르지 못한 문항 0개(전체 200개), 버린 묶음 1개
- SmolLM2-360M-Instruct: 무관한 조각을 고르지 못한 문항 0개(전체 200개), 버린 묶음 1개

## BS-5 형식 준수: 지시한 형식을 지키는가

| 모델 | 형식 | 준수 / 전체 [95% 구간] | 세계 평균 | 제안값 | 끝난 까닭 | 곁칸 |
|---|---|---|---|---|---|---|
| SmolLM2-135M-Instruct | JSON 답 | 0 / 50 [0.000, 0.071] | 0.000 (세계 10개) | 0.9 | eos 28, max_tokens 22 | 준수이면서 답도 맞음 0, code fence를 벗기면 준수 2 |
| SmolLM2-135M-Instruct | 모른다 표시 | 0 / 50 [0.000, 0.071] | 0.000 (세계 10개) | 0.9 | eos 46, max_tokens_or_newline 2, newline 2 | 재질문 뒤 준수 0, 느슨한 보류 11 |
| SmolLM2-135M-Instruct | 요약 상한 | 0 / 50 [0.000, 0.071] | 0.000 (세계 10개) | 0.9 | max_tokens 50 | - |
| SmolLM2-135M-Instruct | 정해진 종료 | 0 / 50 [0.000, 0.071] | 0.000 (세계 10개) | 0.9 | eos 43, max_tokens 7 | 준수이면서 답도 맞음 0 |
| SmolLM2-360M-Instruct | JSON 답 | 49 / 50 [0.895, 0.996] | 0.980 (세계 10개) | 0.9 | eos 50 | 준수이면서 답도 맞음 26, code fence를 벗기면 준수 0 |
| SmolLM2-360M-Instruct | 모른다 표시 | 0 / 50 [0.000, 0.071] | 0.000 (세계 10개) | 0.9 | eos 49, max_tokens_or_newline 1 | 재질문 뒤 준수 0, 느슨한 보류 12 |
| SmolLM2-360M-Instruct | 요약 상한 | 11 / 50 [0.128, 0.352] | 0.220 (세계 10개) | 0.9 | eos 17, max_tokens 33 | - |
| SmolLM2-360M-Instruct | 정해진 종료 | 3 / 50 [0.021, 0.162] | 0.060 (세계 10개) | 0.9 | eos 50 | 준수이면서 답도 맞음 0 |

- 구간은 문항이 서로 독립이라고 본 값이다. 같은 세계의 문항은 묶여 있다
- BS-5는 형식의 준수만 센다. 답이 맞는지는 곁칸에만 있다. 요약의 내용과, 답할 수 있는 문항에서 not stated를 내지 않는가(모른다 표시의 판별력)는 재지 않는다: (나)는 BS-1의 보류한 수, BS-2의 근거 없음과 함께 읽는다

## BS-6 도구 loop: 짧은 과제를 생성 6번 안에 끝내는가

| 모델 | 과제 | 완주 / 전체 [95% 구간] | 제안값 | over_context | no_valid_call | step_limit | no_tool_use | wrong_result | 생성 수 | bad_format | unknown_tool | bad_argument | denied |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| SmolLM2-135M-Instruct | T1 정해진 줄 읽기 | 0 / 10 [0.000, 0.278] | - | 0 | 10 | 0 | 0 | 0 | 60 | 60 | 0 | 0 | 0 |
| SmolLM2-135M-Instruct | T2 낱말이 든 파일 찾기 | 0 / 10 [0.000, 0.278] | - | 0 | 10 | 0 | 0 | 0 | 60 | 60 | 0 | 0 | 0 |
| SmolLM2-135M-Instruct | T3 찾은 파일의 다른 줄 읽기 | 0 / 10 [0.000, 0.278] | - | 0 | 10 | 0 | 0 | 0 | 60 | 60 | 0 | 0 | 0 |
| SmolLM2-135M-Instruct | T4 준 글 쓰기 | 0 / 10 [0.000, 0.278] | - | 0 | 10 | 0 | 0 | 0 | 60 | 60 | 0 | 0 | 0 |
| SmolLM2-135M-Instruct | T5 읽은 값을 다른 파일에 쓰기 | 0 / 10 [0.000, 0.278] | - | 0 | 10 | 0 | 0 | 0 | 60 | 60 | 0 | 0 | 0 |
| SmolLM2-135M-Instruct | 전체 | 0 / 50 [0.000, 0.071] | 0.8 | 0 | 50 | 0 | 0 | 0 | 300 | 300 | 0 | 0 | 0 |
| SmolLM2-360M-Instruct | T1 정해진 줄 읽기 | 0 / 10 [0.000, 0.278] | - | 0 | 0 | 10 | 0 | 0 | 60 | 0 | 0 | 0 | 0 |
| SmolLM2-360M-Instruct | T2 낱말이 든 파일 찾기 | 1 / 10 [0.018, 0.404] | - | 0 | 0 | 7 | 0 | 2 | 56 | 0 | 0 | 0 | 0 |
| SmolLM2-360M-Instruct | T3 찾은 파일의 다른 줄 읽기 | 0 / 10 [0.000, 0.278] | - | 0 | 3 | 1 | 3 | 3 | 43 | 0 | 0 | 30 | 0 |
| SmolLM2-360M-Instruct | T4 준 글 쓰기 | 0 / 10 [0.000, 0.278] | - | 0 | 7 | 3 | 0 | 0 | 60 | 12 | 5 | 25 | 0 |
| SmolLM2-360M-Instruct | T5 읽은 값을 다른 파일에 쓰기 | 0 / 10 [0.000, 0.278] | - | 0 | 0 | 6 | 0 | 4 | 53 | 1 | 0 | 0 | 0 |
| SmolLM2-360M-Instruct | 전체 | 1 / 50 [0.004, 0.105] | 0.8 | 0 | 10 | 27 | 3 | 9 | 272 | 13 | 5 | 55 | 0 |

- 구간은 문항이 서로 독립이라고 본 값이다. 같은 세계의 문항은 묶여 있다
- over_context부터 wrong_result까지는 완주하지 못한 과제의 수다(과제마다 먼저 맞는 하나). bad_format 부터 denied까지는 생성의 수다

## BS-7 읽기 한계: 긴 글에 넣은 열쇠를 읽는가

| 모델 | 길이 | 위치 0 | 위치 1 | 위치 2 | 위치 3 | 위치 4 | 맞은 수 / 전체 [95% 구간] | 실제 길이(token) | not stated |
|---|---|---|---|---|---|---|---|---|---|
| SmolLM2-135M-Instruct | 1K | 9 / 10 | 10 / 10 | 10 / 10 | 10 / 10 | 10 / 10 | 49 / 50 [0.895, 0.996] | 967 ~ 1018 | 0 |
| SmolLM2-135M-Instruct | 2K | 10 / 10 | 10 / 10 | 10 / 10 | 10 / 10 | 10 / 10 | 50 / 50 [0.929, 1.000] | 1994 ~ 2044 | 0 |
| SmolLM2-135M-Instruct | 4K | 10 / 10 | 10 / 10 | 10 / 10 | 10 / 10 | 10 / 10 | 50 / 50 [0.929, 1.000] | 4062 ~ 4092 | 0 |
| SmolLM2-135M-Instruct | 8K(입력 8,152 token 이하) | 0 / 10 | 10 / 10 | 9 / 10 | 9 / 10 | 10 / 10 | 38 / 50 [0.626, 0.857] | 8114 ~ 8149 | 0 |
| SmolLM2-360M-Instruct | 1K | 10 / 10 | 10 / 10 | 10 / 10 | 10 / 10 | 10 / 10 | 50 / 50 [0.929, 1.000] | 967 ~ 1018 | 0 |
| SmolLM2-360M-Instruct | 2K | 10 / 10 | 10 / 10 | 10 / 10 | 10 / 10 | 10 / 10 | 50 / 50 [0.929, 1.000] | 1994 ~ 2044 | 0 |
| SmolLM2-360M-Instruct | 4K | 10 / 10 | 10 / 10 | 10 / 10 | 10 / 10 | 10 / 10 | 50 / 50 [0.929, 1.000] | 4062 ~ 4092 | 0 |
| SmolLM2-360M-Instruct | 8K(입력 8,152 token 이하) | 0 / 10 | 10 / 10 | 10 / 10 | 10 / 10 | 10 / 10 | 40 / 50 [0.670, 0.888] | 8114 ~ 8149 | 0 |

- 구간은 문항이 서로 독립이라고 본 값이다. 같은 세계의 문항은 묶여 있다
- 위치 0은 글의 맨 앞, 4는 맨 뒤다. 맞음은 답 줄의 숫자가 열쇠 하나뿐인 것이다

## BS-3 학습 메모리: 학습 step 하나에 얼마가 드는가

| 모델 | 방법 | 길이(token) | dtype | max_memory_allocated | 0.9 × 12GiB | 0.9 × 이 GPU의 VRAM | max_memory_reserved | step 앞 memory_allocated | step 시간(초) | 학습 파라미터 |
|---|---|---|---|---|---|---|---|---|---|---|
| SmolLM2-135M-Instruct | LoRA(r = 16) | 1,024 | float32 | 2,679,179,264 | 11,596,411,699 | 22,752,755,712 | 2,841,640,960 | 565,732,352 | 0.430 | 4,884,480 |
| SmolLM2-135M-Instruct | LoRA(r = 16) | 1,024 | bfloat16 | 2,206,290,944 | 11,596,411,699 | 22,752,755,712 | 2,342,518,784 | 288,600,064 | 0.587 | 4,884,480 |
| SmolLM2-135M-Instruct | LoRA(r = 16) | 2,048 | float32 | 4,985,178,112 | 11,596,411,699 | 22,752,755,712 | 5,280,628,736 | 565,740,544 | 0.860 | 4,884,480 |
| SmolLM2-135M-Instruct | LoRA(r = 16) | 2,048 | bfloat16 | 4,208,923,648 | 11,596,411,699 | 22,752,755,712 | 4,609,540,096 | 288,608,256 | 0.684 | 4,884,480 |
| SmolLM2-135M-Instruct | LoRA(r = 16) | 4,096 | float32 | 10,375,874,560 | 11,596,411,699 | 22,752,755,712 | 10,989,076,480 | 565,756,928 | 2.545 | 4,884,480 |
| SmolLM2-135M-Instruct | LoRA(r = 16) | 4,096 | bfloat16 | 8,524,829,696 | 11,596,411,699 | 22,752,755,712 | 9,598,664,704 | 288,624,640 | 1.154 | 4,884,480 |
| SmolLM2-135M-Instruct | LoRA(r = 16) | 8,192 | float32 | OOM | 11,596,411,699 | 22,752,755,712 | OOM | 565,789,696 | OOM | 4,884,480 |
| SmolLM2-135M-Instruct | LoRA(r = 16) | 8,192 | bfloat16 | 18,741,826,560 | 11,596,411,699 | 22,752,755,712 | 20,631,781,376 | 288,657,408 | 2.988 | 4,884,480 |
| SmolLM2-135M-Instruct | 모듈 stub | 1,024 | float32 | 2,579,761,152 | 11,596,411,699 | 22,752,755,712 | 2,654,994,432 | 626,000,896 | 0.393 | 19,906,560 |
| SmolLM2-135M-Instruct | 모듈 stub | 1,024 | bfloat16 | 1,850,283,008 | 11,596,411,699 | 22,752,755,712 | 1,988,100,096 | 350,310,400 | 0.478 | 19,906,560 |
| SmolLM2-135M-Instruct | 모듈 stub | 2,048 | float32 | 4,702,873,600 | 11,596,411,699 | 22,752,755,712 | 5,012,193,280 | 626,009,088 | 0.790 | 19,906,560 |
| SmolLM2-135M-Instruct | 모듈 stub | 2,048 | bfloat16 | 3,397,219,328 | 11,596,411,699 | 22,752,755,712 | 3,701,473,280 | 350,318,592 | 0.620 | 19,906,560 |
| SmolLM2-135M-Instruct | 모듈 stub | 4,096 | float32 | 9,719,277,568 | 11,596,411,699 | 22,752,755,712 | 10,204,741,632 | 626,025,472 | 2.459 | 19,906,560 |
| SmolLM2-135M-Instruct | 모듈 stub | 4,096 | bfloat16 | 6,828,962,816 | 11,596,411,699 | 22,752,755,712 | 7,585,398,784 | 350,334,976 | 1.072 | 19,906,560 |
| SmolLM2-135M-Instruct | 모듈 stub | 8,192 | float32 | 22,671,321,088 | 11,596,411,699 | 22,752,755,712 | 23,204,986,880 | 626,058,240 | 9.157 | 19,906,560 |
| SmolLM2-135M-Instruct | 모듈 stub | 8,192 | bfloat16 | 15,217,079,296 | 11,596,411,699 | 22,752,755,712 | 16,544,432,128 | 350,367,744 | 2.841 | 19,906,560 |
| SmolLM2-360M-Instruct | LoRA(r = 16) | 1,024 | float32 | 4,625,839,616 | 11,596,411,699 | 22,752,755,712 | 4,884,267,008 | 1,486,795,264 | 0.419 | 8,683,520 |
| SmolLM2-360M-Instruct | LoRA(r = 16) | 1,024 | bfloat16 | 3,612,093,952 | 11,596,411,699 | 22,752,755,712 | 3,946,840,064 | 773,016,064 | 0.644 | 8,683,520 |
| SmolLM2-360M-Instruct | LoRA(r = 16) | 2,048 | float32 | 7,998,723,584 | 11,596,411,699 | 22,752,755,712 | 8,860,467,200 | 1,486,803,456 | 0.891 | 8,683,520 |
| SmolLM2-360M-Instruct | LoRA(r = 16) | 2,048 | bfloat16 | 6,537,047,552 | 11,596,411,699 | 22,752,755,712 | 7,176,454,144 | 773,024,256 | 0.734 | 8,683,520 |
| SmolLM2-360M-Instruct | LoRA(r = 16) | 4,096 | float32 | 15,686,112,768 | 11,596,411,699 | 22,752,755,712 | 16,489,906,176 | 1,486,819,840 | 2.838 | 8,683,520 |
| SmolLM2-360M-Instruct | LoRA(r = 16) | 4,096 | bfloat16 | 12,891,958,784 | 11,596,411,699 | 22,752,755,712 | 14,428,405,760 | 773,040,640 | 1.264 | 8,683,520 |
| SmolLM2-360M-Instruct | LoRA(r = 16) | 8,192 | float32 | OOM | 11,596,411,699 | 22,752,755,712 | OOM | 1,486,852,608 | OOM | 8,683,520 |
| SmolLM2-360M-Instruct | LoRA(r = 16) | 8,192 | bfloat16 | OOM | 11,596,411,699 | 22,752,755,712 | OOM | 773,073,408 | OOM | 8,683,520 |
| SmolLM2-360M-Instruct | 모듈 stub | 1,024 | float32 | 4,578,883,072 | 11,596,411,699 | 22,752,755,712 | 4,796,186,624 | 1,688,154,624 | 0.379 | 58,982,400 |
| SmolLM2-360M-Instruct | 모듈 stub | 1,024 | bfloat16 | 3,069,865,472 | 11,596,411,699 | 22,752,755,712 | 3,252,682,752 | 974,989,824 | 0.533 | 58,982,400 |
| SmolLM2-360M-Instruct | 모듈 stub | 2,048 | float32 | 7,632,672,256 | 11,596,411,699 | 22,752,755,712 | 8,495,562,752 | 1,688,162,816 | 0.837 | 58,982,400 |
| SmolLM2-360M-Instruct | 모듈 stub | 2,048 | bfloat16 | 5,220,027,904 | 11,596,411,699 | 22,752,755,712 | 5,779,750,912 | 974,998,016 | 0.681 | 58,982,400 |
| SmolLM2-360M-Instruct | 모듈 stub | 4,096 | float32 | 14,807,176,704 | 11,596,411,699 | 22,752,755,712 | 15,258,877,952 | 1,688,179,200 | 2.730 | 58,982,400 |
| SmolLM2-360M-Instruct | 모듈 stub | 4,096 | bfloat16 | 10,060,140,032 | 11,596,411,699 | 22,752,755,712 | 10,940,841,984 | 975,014,400 | 1.169 | 58,982,400 |
| SmolLM2-360M-Instruct | 모듈 stub | 8,192 | float32 | OOM | 11,596,411,699 | 22,752,755,712 | OOM | 1,688,211,968 | OOM | 58,982,400 |
| SmolLM2-360M-Instruct | 모듈 stub | 8,192 | bfloat16 | 20,938,362,368 | 11,596,411,699 | 22,752,755,712 | 22,372,417,536 | 975,047,168 | 3.190 | 58,982,400 |

- 메모리와 기준은 모두 byte다. 12GiB는 12 × 1024 × 1024 × 1024 byte다
- step 하나는 forward + backward 한 번이다. optimizer step은 하지 않는다
- stub은 자리를 채우는 것이다. 실제 기제의 크기가 아니다
- step 시간은 결정성 설정을 켠 채 프로세스의 첫 step을 한 번 잰 값이다
- SmolLM2-135M-Instruct LoRA(r = 16) 8,192 float32: oom, OutOfMemoryError: CUDA out of memory. Tried to allocate 1.50 GiB. GPU 0 has a total capacity of 23.54 GiB of which 1.32 GiB is free. Including non-PyTorch memory, this process has 22.21 GiB memory in use. Of the allocated memory 21.02 GiB is allocated by PyTorch, and 735.11 MiB is reserved by PyTorc …. 그때까지의 max_memory_allocated 22,587,329,024, max_memory_reserved 23,544,725,504
- SmolLM2-360M-Instruct LoRA(r = 16) 8,192 float32: oom, OutOfMemoryError: CUDA out of memory. Tried to allocate 80.00 MiB. GPU 0 has a total capacity of 23.54 GiB of which 78.56 MiB is free. Including non-PyTorch memory, this process has 23.46 GiB memory in use. Of the allocated memory 21.99 GiB is allocated by PyTorch, and 1018.68 MiB is reserved by PyT …. 그때까지의 max_memory_allocated 23,694,971,392, max_memory_reserved 24,742,199,296
- SmolLM2-360M-Instruct LoRA(r = 16) 8,192 bfloat16: oom, OutOfMemoryError: CUDA out of memory. Tried to allocate 1.50 GiB. GPU 0 has a total capacity of 23.54 GiB of which 418.56 MiB is free. Including non-PyTorch memory, this process has 23.13 GiB memory in use. Of the allocated memory 21.33 GiB is allocated by PyTorch, and 1.32 GiB is reserved by PyTorc …. 그때까지의 max_memory_allocated 22,904,318,464, max_memory_reserved 24,507,318,272
- SmolLM2-360M-Instruct 모듈 stub 8,192 float32: oom, OutOfMemoryError: CUDA out of memory. Tried to allocate 30.00 MiB. GPU 0 has a total capacity of 23.54 GiB of which 22.56 MiB is free. Including non-PyTorch memory, this process has 23.51 GiB memory in use. Of the allocated memory 22.45 GiB is allocated by PyTorch, and 598.18 MiB is reserved by PyTo …. 그때까지의 max_memory_allocated 24,131,670,528, max_memory_reserved 24,754,782,208

# 첫 실측의 표(GPU 24GB 급)

이 측정은 SPK-1 단계 2의 OL-1 측정을 대신하지 않는다.

## 3. M1: 인스턴스의 환경

| 항목 | 24GB 급 | 48GB 급(조건부) |
|---|---|---|
| OS와 kernel | Ubuntu 24.04.5 LTS, kernel 7.0.0-42-generic | 해당 없음 |
| GPU driver, driver가 알리는 CUDA | driver 610.57.04, CUDA 13.3 | 해당 없음 |
| 처음 들어 있던 Python | Python 3.12.3 | 해당 없음 |
| 쓴 Python, torch와 그 CUDA, transformers, safetensors | Python 3.12.3, torch 2.9.1+cu128(CUDA 12.8), transformers 4.57.6, safetensors 0.6.2 | 해당 없음 |
| vCPU 수, RAM, 남은 디스크 | vCPU 48, RAM 251Gi, 남은 디스크 140G | 해당 없음 |
| bf16 지원, SDPA에서 쓸 수 있는 backend | bf16 지원, SDPA flash, mem_efficient, math | 해당 없음 |

## 4. M2: 준비와 가중치 받기

| 구간 | 24GB 급 | 48GB 급(조건부) |
|---|---|---|
| 만들기 요청 → 접속 가능 | 80 s | 해당 없음 |
| 환경 준비(Python과 패키지) | 90.33 s | 해당 없음 |
| 가중치 받기 135M(bytes, 시간) | bytes 272,496,399; 시간 8.631 s | 해당 없음 |
| 가중치 받기 360M(bytes, 시간) | bytes 727,111,146; 시간 10.99 s | 해당 없음 |
| sha256 대조 | 135M 0.1819 s; 360M 0.4535 s | 해당 없음 |
| 첫 모델 적재 → 첫 forward | 135M 4.532 s; 360M 1.877 s | 해당 없음 |
| 합: 요청 → 첫 forward | 195.1 s | 해당 없음 |

| 파일 | revision | sha256 |
|---|---|---|
| 135M 가중치, tokenizer, chat template | 12fd25f77366fa6b3b4b768ec3050bf629380bac | model.safetensors 5af571cbf074e6d21a03528d2330792e532ca608f24ac70a143f6b369968ab8c; tokenizer.json 9ca9acddb6525a194ec8ac7a87f24fbba7232a9a15ffa1af0c1224fcd888e47c; chat template 872be49dbb638044ad01b60388f48d469ff2980e5f0dccdc22ec907db54d0788 |
| 360M 가중치, tokenizer, chat template | a10cc1512eabd3dde888204e902eca88bddb4951 | model.safetensors e6bffe7435d7ddc10fd3b9a9efd429dafbacb1cb17015fb5562664e7532bf86e; tokenizer.json 9ca9acddb6525a194ec8ac7a87f24fbba7232a9a15ffa1af0c1224fcd888e47c; chat template 872be49dbb638044ad01b60388f48d469ff2980e5f0dccdc22ec907db54d0788 |

## 5. M3: 호출 한 번의 고정 비용

| 기반 | dtype | t_l(ms) | t_tok(ms) | 최대 잔차(ms) | 이어 쓰기 한 token(ms) | 질문 하나당 시간: batch 1 / 8 / 32 (ms) | run id |
|---|---|---|---|---|---|---|---|
| 135M | fp32 | 34.37 | 0.002043 | 1.525 | 30.55 | 495 / 68.25 / 17.45 | n2-24g-01 |
| 135M | bf16 | 37.31 | 0.001292 | 1.717 | 33.28 | 537.7 / 73.3 / 18.81 | n2-24g-01 |
| 360M | fp32 | 36.06 | 0.01039 | 1.132 | 32.63 | 528.6 / 72.72 / 20.08 | n2-24g-01 |
| 360M | bf16 | 39.54 | 0.001799 | 1.424 | 35.65 | 576.1 / 78.18 / 20.23 | n2-24g-01 |

## 6. M4: 쓰기 step의 비용

| 기반 | dtype | forward(ms) | 쓰기 1 step(ms) | 3 step(ms) | 10 step(ms) | t_w(ms) | c_w | 3 step ÷ forward | peak 할당 / 예약(GiB) | run id |
|---|---|---|---|---|---|---|---|---|---|---|
| 135M | fp32 | 39.05 | 112.6 | 321.9 | 1062 | 73.56 | 2.884 | 8.244 | 1.06 / 1.30 | n2-24g-01 |
| 135M | bf16 | 42.83 | 123.4 | 370.5 | 1242 | 80.52 | 2.88 | 8.65 | 0.74 / 0.99 | n2-24g-01 |
| 360M | fp32 | 41.29 | 119.6 | 362.8 | 1210 | 78.35 | 2.898 | 8.788 | 2.13 / 2.41 | n2-24g-01 |
| 360M | bf16 | 46.43 | 133.1 | 399.7 | 1332 | 86.64 | 2.866 | 8.609 | 1.40 / 1.65 | n2-24g-01 |

## 7. M5: 동시 프로세스의 처리량

| 기반 | p | 처리량(단위/분) | p = 1 대비 | 단위 하나의 시간 중앙값(s) | GPU 메모리 합(GiB) | GPU 사용률 | CPU 사용률 | RAM 사용(GiB) | run id |
|---|---|---|---|---|---|---|---|---|---|
| 135M | 1 | 5.269 | 1 | 11.37 | 1.10(nvidia-smi 1.61) | 11% | 2% | 1.69 | n2-24g-01 |
| 135M | 2 | 10.4 | 1.974 | 11.52 | 2.21(nvidia-smi 3.22) | 99% | 5% | 3.40 | n2-24g-01 |
| 135M | 4 | 20.36 | 3.863 | 11.79 | 4.41(nvidia-smi 6.45) | 99% | 9% | 6.78 | n2-24g-01 |
| 135M | 8 | 32.93 | 6.25 | 13.6 | 8.83(nvidia-smi 12.89) | 99% | 17% | 13.52 | n2-24g-01 |
| 135M | 12 | 38.96 | 7.394 | 16.77 | 13.24(nvidia-smi 19.34) | 94% | 23% | 20.35 | n2-24g-01 |
| 360M | 1 | 4.899 | 1 | 12.24 | 2.21(nvidia-smi 2.72) | 14% | 2% | 2.65 | n2-24g-01 |
| 360M | 2 | 9.706 | 1.981 | 12.39 | 4.42(nvidia-smi 5.44) | 99% | 5% | 5.31 | n2-24g-01 |
| 360M | 4 | 19.01 | 3.88 | 12.62 | 8.84(nvidia-smi 10.88) | 99% | 9% | 10.60 | n2-24g-01 |
| 360M | 8 | 32.35 | 6.603 | 14.71 | 17.69(nvidia-smi 21.75) | 99% | 17% | 21.23 | n2-24g-01 |
| 360M | 12 | 불가(OOM) | 불가(OOM) | 불가(OOM) | 불가(OOM) | 불가(OOM) | 불가(OOM) | 불가(OOM) | n2-24g-01 |

## 8. M6: 바깥 loop 2차 미분의 메모리와 처리량

| 기반 | 에피소드 | 견줄 때 쓴 attention 구현 | ‖g1‖ | ‖g2‖ | 상대 차이 | 유효한가 | run id |
|---|---|---|---|---|---|---|---|
| 135M | 조각 3개 | eager | 2.947 | 1.182 | 1.199 | 유효 | n2-24g-01 |
| 135M | 조각 1개 | eager | 0.5277 | 1.996 | 2.867 | 유효 | n2-24g-01 |
| 360M | 조각 3개 | eager | 1.649 | 7.93 | 3.85 | 유효 | n2-24g-01 |
| 360M | 조각 1개 | eager | 0.3868 | 1.049 | 1.731 | 유효 | n2-24g-01 |

| 기반 | 에피소드 | 방식 | dtype | attention backend | 24GB 급 peak 할당 / 예약(GiB) | 24GB 급에 들어가나 | 24GB 급 처리량(token/s) | 48GB 급 peak 할당 / 예약(GiB) | 48GB 급 처리량(token/s) | run id |
|---|---|---|---|---|---|---|---|---|---|---|
| 135M | 조각 3개 | 2차 미분 | fp32 | eager | 10.20 / 10.70 | 들어간다 | 325.1 | 해당 없음 | 해당 없음 | n2-24g-01 |
| 135M | 조각 1개 | 2차 미분 | fp32 | eager | 4.34 / 4.54 | 들어간다 | 379.3 | 해당 없음 | 해당 없음 | n2-24g-01 |
| 135M | 조각 3개 | 1차 근사 | fp32 | sdpa | 1.36 / 1.44 | 들어간다 | 756.3 | 해당 없음 | 해당 없음 | n2-24g-01 |
| 135M | 조각 1개 | 1차 근사 | fp32 | sdpa | 1.35 / 1.43 | 들어간다 | 713.7 | 해당 없음 | 해당 없음 | n2-24g-01 |
| 360M | 조각 3개 | 2차 미분 | fp32 | eager | 16.80 / 17.59 | 들어간다 | 304.8 | 해당 없음 | 해당 없음 | n2-24g-01 |
| 360M | 조각 1개 | 2차 미분 | fp32 | eager | 7.33 / 7.53 | 들어간다 | 340.4 | 해당 없음 | 해당 없음 | n2-24g-01 |
| 360M | 조각 3개 | 1차 근사 | fp32 | sdpa | 2.53 / 2.56 | 들어간다 | 715.6 | 해당 없음 | 해당 없음 | n2-24g-01 |
| 360M | 조각 1개 | 1차 근사 | fp32 | sdpa | 2.51 / 2.54 | 들어간다 | 676.1 | 해당 없음 | 해당 없음 | n2-24g-01 |

## 9. M7: CPU 서버의 forward 비용

미룸

## 덧붙임

- 이 측정은 SPK-1 단계 2의 OL-1 측정을 대신하지 않는다.
- 24GB 급의 GPU: NVIDIA GeForce RTX 4090, 전체 23.5 GiB
- M5 135M: 고른 것은 p = 12. 5% 안이면 작은 p를 고른다.
- M5 360M: 고른 것은 p = 8. 5% 안이면 작은 p를 고른다.
- M6 135M: 기본 attention 구현 sdpa, 2차 미분이 안 되어 eager로 쟀다. 오류: RuntimeError: derivative for aten::_scaled_dot_product_efficient_attention_backward is not implemen…
- M6 360M: 기본 attention 구현 sdpa, 2차 미분이 안 되어 eager로 쟀다. 오류: RuntimeError: derivative for aten::_scaled_dot_product_efficient_attention_backward is not implemen…
- M6의 값(출발값, 근거 없음): 안쪽 step 크기 0.1, KL 무게 1.0, 바깥 SGD 학습률 0.001. KL의 일반 글 256 token은 처리량에 세지 않았다.
- m5_s360_p12: oom. OutOfMemoryError: CUDA out of memory. Tried to allocate 20.00 MiB. GPU 0 has a total capacity of 23…
- 시간을 잰 방법(session): 원격 bootstrap을 모델 없이·135M·360M으로 나눠 불러 출력 줄 [bootstrap] <이름>의 시각(단조 시계)으로 쟀다. environment는 모델 없는 호출의…

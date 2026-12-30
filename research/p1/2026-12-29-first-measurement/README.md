# 첫 실측의 공개 기록 (2026-12-29, 24GB 급)

run id `n2-24g-01`. 24GB 급 GPU(NVIDIA GeForce RTX 4090) 한 대에서 실제 가중치로 쟀다. 무엇을 어떻게 재는지는 [n2_first_measurement.md](/home/jimmy/repos/full-continual-learning/experiments/p1/n2_first_measurement.md)에 있다. 이 폴더는 그 실행이 낸 결과 파일과 거기서 만든 표를 남긴다. 값을 새로 재지 않았다. 속도와 메모리만 쟀고 정답률은 재지 않았으므로 이 값으로 쓰기의 효과를 말하지 않는다. 48GB 급과 M7은 재지 않았다.

| 파일 | 내용 | sha256 |
|---|---|---|
| `n2.json` | 실행이 낸 결과 파일. bytes를 바꾸지 않았다 | `ea90ac1a82340e1de14b732b115b571bbded59df7f7587b7d930f5f44d4cc44a` |
| `session.json` | 원격 러너가 쓴 준비 시간과 환경의 값. bytes를 바꾸지 않았다 | `ac791027a6a8a81847b330768916cd96ec88484c215d3610e5b9e3a2c83cba79` |
| `tables.md` | 위 두 파일에서 표 도구가 낸 3 ~ 9절의 표와 덧붙임 | `c38f19ef733b92c97124367ef13dd4d5c842b6837dbe1b2fa76a2314cab9c88e` |

표를 다시 내는 명령이다. 저장소 루트에서 돌린다. 가중치와 network를 쓰지 않는다.

```
python -m experiments.p1.n2 tables --result research/p1/2026-12-29-first-measurement/n2.json --session research/p1/2026-12-29-first-measurement/session.json --out <파일>
```

실행 때 낸 표와 `tables.md`가 다른 줄은 「GPU driver, driver가 알리는 CUDA」 한 줄이다. 그때의 표 도구는 새 driver의 `nvidia-smi` 머리줄을 읽지 못했다.

## 읽을 때의 단서

이 인스턴스에서 보이는 값은 48 core와 251 GiB였고 cgroup의 한도는 11 core와 56 GiB였다. 한도의 두 수는 결과 파일에 없고 따로 읽은 값이다. 첫 실측은 vCPU 수와 스레드 수를 보이는 값으로 정했다. 그래서 135M의 p = 12 값은 CPU 한도에 걸린 값이다. M3, M4, M6의 값은 그대로 쓴다. 방법을 바꿔 다시 재지 않았다.

# 기반 선택 실험의 실측표 (BS-1, BS-2, BS-3, BS-5, BS-6, BS-7)

**상태:** 관측 렌더링(obs)의 gen과 choice-pmi 기준선은 2026-12-29에 실제 가중치와 CUDA로 한 번 쟀다([README.md](/home/jimmy/repos/full-continual-learning/research/p0/2026-12-29-base-spike/README.md)). 그 뒤에 넓힌 문서 렌더링(doc), 선택지를 보여 주는 읽기(choice-gen), 추론 깊이별 줄은 무작위 초기화 소형 모델의 리허설까지 했고, 실제 가중치의 실행은 NOT RUN이다.

기반 모델 후보 둘(SmolLM2-135M-Instruct, SmolLM2-360M-Instruct)을 명령 하나로 잰다. 항목의 정의는 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §6.7에 있고, 거기서 정하지 않은 세부는 코드의 정의이며 이 실험 안에서만 쓴다.

## 1. 재는 것과 재지 않는 것

| 항목 | 재는 것 | 줄이지 않은 건수(모델마다) |
|---|---|---|
| BS-1 | 천장: 근거만 주었을 때의 정답률(obs·doc, 읽기 방식 셋, 추론 깊이별) | 문항·근거 쌍 obs 250, doc 200 (읽기 방식 셋) |
| BS-2 | 바닥: 근거 없음, 무관한 조각만, 정답 prior만(obs) | 200문항 × 2 (읽기 방식 셋; 정답 prior는 choice-pmi의 답으로 센다) |
| BS-5 | 형식 준수 네 가지 | 200 |
| BS-6 | 도구 loop의 완주 | 과제 50 |
| BS-7 | 읽기 한계: 길이 넷 × 위치 다섯 | 200 |
| BS-3 | 학습 step 하나의 메모리와 시간: 방법 둘 × 길이 넷 × dtype 둘 | step 16 |

- 기반을 고르는 판정을 하지 않는다. 값과 구간만 적고, 표를 읽고 고르는 것은 사람의 일이다.
- BS-4(CPU 시간)는 재지 않는다.
- docs/18 §6.7의 표는 BS-2의 자리를 CPU 인스턴스로 적었다. 여기서는 BS-1과 같은 실행에서 잰다.

## 2. 리허설

코드의 길만 본다. 무작위 초기화 소형 모델을 쓰므로 **리허설은 근거가 아니다.** `<…>`는 채울 자리이고 결과 폴더는 없거나 비어 있어야 하며 저장소 밖에 둔다.

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m tests.p0.tiny_model --out <모델 폴더 0> --seed 0 --world-names
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m tests.p0.tiny_model --out <모델 폴더 1> --seed 1 --world-names
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m experiments.p0.spike run --rehearsal --small --device cpu \
  --model-dir <모델 폴더 0> --model-dir <모델 폴더 1> --out <결과 폴더>
```

종료 코드가 0이고 `tables.md`의 첫 줄이 「무작위 초기화 소형 모델, 근거 아님」이어야 한다. 띄울 자식과 건수만 보려면 `run --plan --device cuda`를 부른다. 아무것도 만들지 않는다.

## 3. 원격 준비

인스턴스를 만들고 끝내는 일은 이 절차에 없다. 접속 정보는 환경 변수 `FCL_REMOTE_HOST`, `FCL_REMOTE_PORT`, `FCL_REMOTE_USER`, `FCL_REMOTE_KEY_FILE`, `FCL_REMOTE_KNOWN_HOSTS`로 준다(`python -m fcl.runtime.remote --help`). 깨끗한 commit에서 부른다. 그 commit이 원격의 코드가 된다.

```bash
.venv/bin/python -m fcl.runtime.remote bootstrap --variant cu128 \
  --model HuggingFaceTB/SmolLM2-135M-Instruct@12fd25f77366fa6b3b4b768ec3050bf629380bac \
  --model HuggingFaceTB/SmolLM2-360M-Instruct@a10cc1512eabd3dde888204e902eca88bddb4951
```

## 4. 줄인 실행으로 먼저 확인

실제 가중치와 CUDA로 모든 항목을 적은 건수로 한 번씩 돈다. **줄인 실행도 근거가 아니다.** `--out`을 주지 않는다: 결과 폴더는 원격의 감싸개가 정한다.

```bash
.venv/bin/python -m fcl.runtime.remote run --run-id spike-small \
  --expect spike.json --expect tables.md --expect quick.json \
  --expect BS-1.json --expect BS-2.json --expect BS-3.json \
  --expect BS-5.json --expect BS-6.json --expect BS-7.json -- \
  python -m experiments.p0.spike run --device cuda --small
.venv/bin/python -m fcl.runtime.remote status --run-id spike-small --tail 60
.venv/bin/python -m fcl.runtime.remote fetch --run-id spike-small --results-dir <받을 폴더>
```

다음으로 가기 전에 `tables.md`의 「자식의 끝」에서 error와 timeout이 0인지, BS-3의 메모리 칸에 수가 있는지 본다. 「재지 않음(cuda 아님)」이면 GPU를 쓰지 않은 것이다.

## 5. 본 실행

```bash
.venv/bin/python -m fcl.runtime.remote run --run-id spike-full \
  --expect spike.json --expect tables.md --expect quick.json \
  --expect BS-1.json --expect BS-2.json --expect BS-3.json \
  --expect BS-5.json --expect BS-6.json --expect BS-7.json -- \
  python -m experiments.p0.spike run --device cuda
```

자식 60개가 하나씩 차례로 돈다. 빠른 단계(모델마다 넷)가 먼저이고, 긴 단계는 BS-1(모델마다 obs와 doc 둘), BS-2, BS-5, BS-6, BS-7, BS-3의 차례다. 자식 하나의 시간 한도는 긴 단계 1,800초, 빠른 단계 600초이고 `--child-timeout`과 `--quick-timeout`으로 바꾼다. 앞 실행의 실측(53분 15초, 3,195초. 자식 58개, [README.md](/home/jimmy/repos/full-continual-learning/research/p0/2026-12-29-base-spike/README.md))에 BS-1의 doc 자식 둘과 BS-1·BS-2의 choice-gen 호출을 더해 전체를 65 ~ 95분으로 어림했다. 잰 값이 아니다.

## 6. 빠른 단계의 표 보기

```bash
.venv/bin/python -m fcl.runtime.remote status --run-id spike-full --tail 120
```

자식이 끝날 때마다 한 줄(차례, 모델, 이름, outcome, 초)이 보인다. 빠른 단계가 끝나면 `## 빠른 단계 …`로 시작하는 짧은 표가 찍힌다. 빠른 단계의 값은 일부 문항의 값이다. 빠른 단계의 자식이 error로 끝나도 긴 단계는 돈다.

## 7. 받기와 결과 파일

```bash
.venv/bin/python -m fcl.runtime.remote fetch --run-id spike-full --results-dir <받을 폴더>
```

`fetch`는 끝난 run만 가져온다. 종료 코드 0은 받은 것이 온전하고 run도 OK라는 뜻이고, 3은 받은 것은 온전하지만 run이 OK가 아니라는 뜻이다. 결과는 `<받을 폴더>/<run id>/results/`에 있다.

| 파일 | 뜻 |
|---|---|
| `tables.md` | 사람이 읽는 표. 첫 줄이 근거인지를 말한다. 본 실행이면 「고정 revision의 가중치, 깨끗한 코드, 줄이지 않은 실행」이어야 한다 |
| `spike.json` | 항목마다의 outcome별 자식 수, 자식마다의 끝, `evidence`와 아닌 까닭(`evidence_gaps`) |
| `BS-<번호>.json` | 항목 하나의 합과 구간. 돈 항목만 있다 |
| `quick.json` | 빠른 단계의 값 |
| `run.json` | 인자, commit, 환경 사실, 모델의 revision, 고정 seed, 계획한 자식의 이름 |
| `worlds.json`, `worlds/` | 세계의 seed와 hash, 고른 문항, 세계 자체 |
| `parts/<모델>/<자식>.json` | 자식 하나의 결과. 건마다의 값과 판정이 있다. 표는 여기서만 나온다 |
| `raw/`, `logs/`, `endings.json` | 모델 호출의 원시 기록, 자식의 출력, 부모가 본 자식의 끝 |

| outcome | 뜻 |
|---|---|
| ok | 끝까지 쟀다 |
| oom | GPU 메모리가 모자랐다. 이것도 결과다. BS-3은 그때까지의 최댓값을 남긴다 |
| error | 그 밖의 예외나 신호로 끝났다. 까닭이 `reason`에 있다 |
| timeout | 시간 한도를 넘어 부모가 끝냈다 |

| 종료 코드 | 뜻 |
|---|---|
| 0 | 고른 항목의 자식이 모두 ok나 oom으로 끝났다 |
| 1 | error나 timeout이 있거나, 세계를 마련하지 못했거나, `parts/`가 계획과 어긋난다 |
| 2 | 인자가 틀렸거나 시작 전의 확인에 걸렸다. 아무것도 만들지 않았다 |

## 8. 도중에 실패했을 때

이어 돌기는 없다. 있는 결과 폴더에 덧붙이지 않고, 같은 run id도 다시 쓰지 못한다.

- **몇 자식만 error나 timeout이다.** 나머지의 표는 이미 있다. 까닭을 `logs/`에서 보고, 새 run id에서 그 항목만 다시 잰다. 돌지 않은 항목의 파일은 생기지 않으므로 `--expect`에도 고른 것만 적는다.

  ```bash
  .venv/bin/python -m fcl.runtime.remote run --run-id spike-bs7 \
    --expect spike.json --expect tables.md --expect BS-7.json -- \
    python -m experiments.p0.spike run --device cuda --only BS-7
  ```

  BS-2의 천장과의 차는 같은 실행의 BS-1에서 나온다. BS-2를 다시 잴 때는 `--only BS-1,BS-2`로 함께 잰다.
- **표만 다시 만든다.** 받은 폴더의 `parts/`에서 같은 표를 만든다. 받은 폴더는 고치지 않는다.

  ```bash
  PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m experiments.p0.spike report \
    --from <받을 폴더>/spike-full/results --out <새 폴더>
  ```

- **부모까지 도중에 끝났다.** 계획한 자식의 part가 모자란 폴더에서는 `report`가 표를 내지 않는다. 종료 코드 1과 없는 part의 이름만 낸다. 있는 part는 `parts/`에서 그대로 읽을 수 있다. 표가 필요하면 새 run id에서 다시 잰다.

## 9. 알려진 한계

- **NOT RUN:** 앞 실행([README.md](/home/jimmy/repos/full-continual-learning/research/p0/2026-12-29-base-spike/README.md)) 뒤에 넓힌 문서 렌더링(doc), 선택지를 보여 주는 읽기(choice-gen), 추론 깊이별 줄의 실제 가중치의 실행은 NOT RUN이다. 자동 시험은 무작위 초기화 소형 모델과 대역으로 돌고, `torch.cuda`를 대역으로 바꾼 시험은 CUDA에서 잰 것이 아니다.
- **구간:** Wilson 95% 구간은 문항이 서로 독립이라고 본 값이다. 같은 세계의 문항은 묶여 있어 실제 불확실성은 더 클 수 있다.
- **BS-3의 stub:** 층마다 mlp의 입력을 받아 출력에 더하는 두 층 망(d → d → d, 사이에 SiLU)이다. 자리를 채우는 것이고 실제 기제의 크기가 아니다.
- **BS-3의 step:** forward + backward 한 번이고 optimizer step은 하지 않는다. optimizer가 쓰는 메모리는 들지 않는다. 시간은 프로세스의 첫 step을 한 번 잰 값이다.
- **BS-3의 메모리:** PyTorch의 할당기가 센 값이다. CUDA context와 드라이버가 쓰는 몫은 들지 않는다.
- **결정성 설정:** backend가 결정적 알고리즘만 쓰게 한다. CUDA의 backward가 이 설정에서 거부되면 그 자식은 error로 남는다. 설정을 끄고 다시 재지 않는다.
- **BS-7의 가장 긴 길이:** 입력이 8,152 token 이하다. 8,192에서 답의 여유 40을 뺐다. BS-3의 가장 긴 길이는 정확히 8,192다.

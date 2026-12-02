# 18. P0(시험대): 추론 시점 시험(TR-1B)의 시험대와 Transformer 방식 대조군

**상태 라벨:** 이 문서 전체는 **PROPOSAL**이고 모든 실험은 **NOT RUN**이다. 규모와 시간은 **ESTIMATE**(low / base / high)이며 사용자가 승인한 값이 아니다. 사용자가 명시한 것(**USER**)은 §1.1에 원문 그대로 따로 적었다. 아직 정해지지 않은 결정에 기대는 문장에는 「가정(D-nn 추천안)」을 붙였다. 결정 번호는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §10의 번호다. 구현, 학습, GPU 실행, 비용 지출은 0회다. 2026-12-02 개정(이전 판 2026-11-18).

## 무엇을, 왜 바꿨나 (2026-12-02)

**왜.** 사용자가 2026-12-02에 Melete의 「변할 수 없는 핵심」을 밝히고([20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §2), 무학습 단계의 역할을 정했다. **USER (D-49):** 무학습 단계 P0는 추론 시점 비교(TR-1B)의 시험대와 Transformer 방식 대조군(다 쓰기, compaction, agent)을 완성하는 단계다. 비모수 schema 기억을 그 대조군의 가장 강한 형태로 넣는 것은 D-49 (a) 선택지의 문구에만 있었고 사용자에게 물은 문구에는 없었으므로 **PROPOSAL**이다(§1.1). **USER (D-54):** 로드맵을 핵심에 맞춰 다시 쓰고 계산 계획과 논문 계획을 함께 고친다. 원문은 [2026-12-02-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-02-discussion.md)에 있다. 이 문서의 phase 이름, arm 이름, CLI 이름, 시험 배정은 마스터의 재편안(MD-1202)을 따른 **PROPOSAL**이다.

**무엇이 바뀌었나.** 2026-11-18판은 P0(NP)를 「frozen LLM과 비모수 schema 기억으로 전체 flow(입력부터 Sleep과 발견까지)를 도는 대역(stand-in)」으로 설계했다. 이번 판은 P0를 **P0(시험대)** 로 다시 정의한다. 비모수 schema 기억은 이제 제품의 대역이 아니라 Transformer 방식 대조군의 가장 강한 형태다(MD-1202-I). 이전 판의 Sleep-NP, 발견 run(ET-0), ET-3p run, suite S-B·S-C·S-D는 P0 범위에서 빠지고 §11에 요약해 이월한다. 번호는 잇는다. 새 검증은 V0-18부터, 새 작업은 P0-T22부터, 새 실행 행은 P0-R17부터다. 이전 판의 번호(V0-1 ~ V0-17, P0-T01 ~ T21, P0-R01 ~ R16)에 다른 뜻을 주지 않는다.

**이전 판.** 2026-11-18판 전체는 고정 주소 [18-poc-nonparametric.md (d8f5ccd)](https://github.com/jimmylegendary/full-continual-learning/blob/d8f5ccd26804f7bdebb8077f531d19a3c36cc21b/docs/18-poc-nonparametric.md)에 있다. 이 문서에서 「이전 판 §n」은 그 판의 절 번호다. 이전 판의 문장을 본문에 겹쳐 남기지 않았다.

**이름 주의.** 「P0(시험대)」는 이번 판의 phase 이름이다. 2026-11-18판의 「P0(NP)」, 2026-11-03 계획의 P0, 옛 로드맵의 「P0 연구 계약」, `experiments/phase0`의 「Phase-0」(합성 Bayesian 선형 prediction 실험, ARCHIVE), 2026-11-09 추적 우선순위의 「P0–P2」와 다르다. 정리는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §9가 소유한다.

**절 대응표 (이전 판 → 이번 판).**

| 이전 판 (2026-11-18) | 이번 판 (2026-12-02) | 처리 |
|---|---|---|
| 한눈에 보기, §1 USER 원문과 범위 | 한눈에 보기, §1 지위와 범위 | 다시 씀. 「대역이고 최종형이 아니다」를 「무학습 대조군이며 Melete에 관한 주장은 없다」로 바꿈 |
| §2 제품 정의(UJ0 ① ~ ⑭, 구조, 저장, CLI, NP 단) | §2 제품 정의·UJ0·CLI | UJ0을 ① ~ ⑦로 새로 번호를 붙임. NP 단 정의는 §4.3으로 줄이고 상세는 §11 |
| §3 BF feature와 비모수 대역의 대응, §3.1 문헌 | §11.6 | 대역 원칙을 없앴으므로(MD-1202-I) 요약만 남김 |
| §4 검증 목록 V0-1 ~ V0-17 | §7 검증 목록 V0-18 ~ V0-30 | 대응표는 §7.3 |
| §5 suite S-A ~ S-D | §3 시험 재료(suite S-A 생성기를 정보 원천으로), §11 이월(S-B, S-C, S-D) | |
| §6 ET-3p run 설계 | §11.4 | 이월 |
| §7 대조군과 예산 일치, §8 base 일치 | §4 arm 정의, §5 장부, §6 모델 두 층, §10 P1 접점 | arm 이름은 MD-1202-C. 대응표는 §4.4 |
| §9 지표와 통계 | §5, §7.2 | |
| §10 실행 행렬(P0-R01 ~ R16), §10.5 host 시간 | §8 실행 행렬(P0-R17 ~ R901), §8.4 host 시간 | 대응표는 §8.5 |
| §11 실험 환경 | §6 | |
| §12 작업 표(P0-T01 ~ T21), 종료 gate, 절삭 | §9 작업 표(P0-T22 ~ T39), 종료 gate, 절삭 | 대응표는 §9.5 |
| §13 Melete 자산 재사용 후보 | §11.6 | 목록은 이전 판을 가리킴 |
| §14 위협, 분기, 결정 후보 | §12 | D-56의 선택지, 가정의 표, 새 결정 후보(D-63 ~ D-67)를 더함 |

**변경 기록.**

| 날짜 | 판 | 바꾼 것 | 근거 |
|---|---|---|---|
| 2026-11-18 | 첫 판 | P0(NP) 비모수 POC 설계(V0-1 ~ V0-17, P0-T01 ~ T21, P0-R01 ~ R16) | USER 2026-11-18 요청, MD-1118 |
| 2026-12-02 | 주석 | 머리에 2026-12-02 보충(추론 시점 비교와의 대응)을 더함. 본문은 그대로 | USER 2026-12-02 핵심 재진술 |
| 2026-12-02 | 개정 | P0(시험대)로 다시 씀. 범위를 TR-1B 시험대와 Transformer 방식 대조군으로 좁히고, 빠진 설계를 §11로 이월. V0-18 ~ V0-30, P0-T22 ~ T39, P0-R17 ~ R901과 [p0-exec-matrix.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/p0-exec-matrix.tsv)를 새로 씀 | USER D-49·D-54, MD-1202-A ~ Q |

## 한눈에 보기

**정의.** P0(시험대)는 학습이 없는 phase다. 사용자가 `fcl` CLI에서 arm을 골라 정보 D를 시간순으로 넣고 마지막에 과제 Q를 주면, 실제 frozen 공개 가중치 LLM이 답하고 호출·token·시간·저장의 장부가 쌓이는 **실제 기억 시스템**이다. `agent`와 `np0` arm이 그 제품이고, 채점과 보고는 그것을 재는 도구다(MD-1202-E). 이 시스템으로 사용자의 쉬운 시험 2, 곧 추론 시점 비교 TR-1B([20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §5.2)의 시험대와 Transformer 방식 대조군의 기준선 곡선을 만든다.

- **Melete에 관한 주장은 없다.** P0의 주장은 Transformer 방식 대조군 사이의 비교다. HOPE(Sleep) 군과 Melete 군은 P1부터 같은 시험대에 들어온다(§10).
- **그래도 완결 제품이다.** mock이나 조사 단계가 아니라 실제 LLM, 실제 파일과 색인, 실제 runtime 재시작, 실제 CLI로 처음부터 끝까지 돌고, 사용자가 host에서 재현한다(UJ0, §2.1).
- **재는 값(USER).** LLM 호출 수, 호출마다의 context 길이, e2e 시간, 총 사용 token, 과제 달성 정도. 사용자가 이 다섯을 든 것은 Transformer 쪽이고 Melete에 대해서는 과제 달성 정도와 e2e time을 들었다. 모든 arm과 군에 다섯을 적는 것은 장부의 확장이다(PROPOSAL). e2e 시간은 정보 투입 구간과 과제 구간을 따로 잰다. 가정(D-53 추천안). 저장 증가, 색인 비용, 도구 호출도 장부에 적는다(§5).
- **축.** 분량 3단계(context 한도 안, 한도 근처, 한도 초과) × 과제 4종(단순 회수, 여러 조각의 결합, 나중 정보가 앞 정보를 고친 경우, 구조가 같은 새 사례) × 모델 두 층((i) 8B급 강한 frozen LLM, (ii) P1의 기반과 같은 모델: 135M급과 1.7B급을 나란히)(§3, §6).
- **arm.** `base`, `ctx-full`, `ctx-compact`, `rag`, `agent`, `np0`. 선택 arm은 `np1`, `np2`, `insight`, `concept`, `ctx-trunc`(§4).
- **상한.** 시험대의 계약은 등급 1, 기준선 곡선은 등급 2. 주장 단위로 등급 3 조건을 채우면 3을 시도한다([09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §3). 「schema가 형성됐다」는 쓰지 않는다.

| 이 문서가 정하는 것 | 위치 | 규모 |
|---|---|---|
| 지위, 범위, 보이는 것과 보이지 않는 것 | §1 | |
| 사용자 여정 UJ0, 구조, 프로세스 경계, CLI | §2 | UJ0 7단계 |
| 시험 재료: 정보 D의 선택 기준과 후보, 분량 3단계, 과제 4종, 채점, 분할, 누수 점검 | §3 | D-56 결정 대기 |
| arm 정의와 2026-11-18판 대응 | §4 | 핵심 6, 선택 5 |
| 재는 값 다섯과 추가 장부, 2026-11-22 기록 §3 계약과의 대응 | §5 | |
| 모델 두 층과 frozen LLM 후보 | §6 | 층 (i) 1종, 층 (ii) 2종 |
| 검증 목록 V0-18 ~ V0-30과 이전 V0의 대응 | §7 | 계약 7, 기준선 5, Product 1 |
| 실행 행렬과 host 시간 추정 | §8, [p0-exec-matrix.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/p0-exec-matrix.tsv) | P0-R17 ~ R901 (885행) |
| 작업 표, 종료 gate의 상세, 절삭 순서 | §9 | P0-T22 ~ T39, 약 286시간 |
| P1 접점: 모델 군이 따라야 하는 계약 | §10 | |
| 이월 설계: suite S-B·S-C·S-D, ET-3p run, Sleep-NP | §11 | |
| 위협, 한계, D-56, 가정의 표, 새 결정 후보 | §12 | D-63 ~ D-67 |

**다른 문서와의 경계.** phase 정의, 회귀 gate, 결과 등급, 결정 표, `hope-`·`mel-` arm은 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md)가 소유한다. 핵심 항목과 TR-1·TR-2의 초안은 [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md), ET의 정의는 [17-einstein-test.md](/home/jimmy/repos/full-continual-learning/docs/17-einstein-test.md), feature 정의는 [16-ideal-blueprint.md](/home/jimmy/repos/full-continual-learning/docs/16-ideal-blueprint.md), 논문 주장은 [19-paper-plan.md](/home/jimmy/repos/full-continual-learning/docs/19-paper-plan.md), token·GPU-시간·비용은 [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md)가 소유한다. 이 문서는 P0의 작업 단위, 실행 행렬, V0를 소유하고 다른 문서의 값을 복제하지 않는다. 금액과 GPU-시간은 쓰지 않는다. 읽는 순서는 §2.1(여정), §4(arm), §5(장부), §8(행렬), §9(작업과 gate)다.

## 1. 지위와 범위

### 1.1 USER 원문

**USER (2026-12-02, 쉬운 시험 2).** 아래는 핵심 재진술 가운데 추론 시점 시험의 줄을 글자 그대로 옮긴 것이다. 전문은 [2026-12-02-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-02-discussion.md)의 「사용자 원문: Melete의 핵심」 블록에 있다.

```text
      2. inference time에 transformer는 주어진 정보를 a. 그대로 다 쓰기, b. compaction으로 쓰기, c. agent를 활용해 file, rag등으로 효율적으로 나눠서 쓰기로 분화해서 테스트하고 이때 몇번의 llm 호출, 매 호출 시 context length와 e2e time, total used token과 과제달성 정도를 측정하고 melete의 경우 주어진 정보를 시간축으로 그냥 계속 넣고 마지막 과제 정보를 요청시 과제달성 정도와 e2e time을 비교해서 측정함
    - 위와 같이 측정하는게 model 학습 자체의 한계를 확장가능한지 테스트 하는것이고 이게 더 쉽고 직관적인 테스트로 보임. 이거 이후에 inductive bias를 평가 가능한 einstein test나 그와 유사한 다른 테스트를 찾거나 만들어서 테스트하는 2 track이 필요함
```

**USER (2026-12-02, 결정).** assistant가 다섯 가지를 물었고 사용자는 「1,2,3 추천대로 동의」라고 답했다. 둘째 질문(D-49)의 추천은 「추론 시점 비교의 시험대와 Transformer 방식 대조군(다 쓰기, compaction, agent)을 완성하는 단계로 다시 정의」였다. 질문과 답의 표는 같은 기록의 「사용자 원문: 결정」 블록에 있다.

**USER (2026-11-18).** 무학습 단계의 출발이 된 요청의 줄이다. 전문과 경계는 [2026-11-18-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-11-18-discussion.md)에 있다.

```text
그리고 이걸 달성하기 위한 POC로 검증은 어떤것들 진행할지(모델 학습없이 non parameter 기반의 무언가로 POC검증을 먼저 해보자), 그뒤 단계별 구현(근데 모든 단계는 각 단계가 완전하게 종료되어 독립적으로도 의미를 가지고 돌릴 수 있는 상태여야함)계획과 각 단계별(최초 poc포함)논문을 쓴다면 어떤 주장을 할것이고 논문 제목, 초록을 어떻게 할지 그것도 써서 준비해둬
```

**PROPOSAL (읽는 방식).** 이 문서는 원문을 다음처럼 읽는다. 사용자가 정한 것은 D-49의 방향이고, 아래의 세부 읽기는 작성자의 제안이다.

| 원문의 말 | 이 문서의 읽기 |
|---|---|
| a. 그대로 다 쓰기 | `ctx-full`. D 전체와 과제를 context에 넣는다. 한도를 넘으면 「불가」로 기록한다([20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §5.2) |
| b. compaction으로 쓰기 | `ctx-compact`. D를 순서대로 읽으며 요약을 갱신하고 마지막에 요약과 과제를 준다 |
| c. agent를 활용해 file, rag등으로 효율적으로 나눠서 쓰기 | `agent`(도구 loop), 그 부분인 `rag`(agent 없는 검색), 그리고 가장 강한 형태로 `np0`(비모수 schema 기억). `np0`를 이 계열에 넣는 것은 D-49 (a) 선택지의 문구([20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §8)에 있던 것이고 사용자에게 물은 문구에는 없었다(PROPOSAL) |
| 몇번의 llm 호출, 매 호출 시 context length와 e2e time, total used token과 과제달성 정도 | §5.1의 다섯 값 |
| melete의 경우 주어진 정보를 시간축으로 그냥 계속 넣고 마지막 과제 정보를 요청 | 모든 arm이 같은 형식을 따른다. 정보 D를 시간순으로 넣고 마지막에 과제 Q를 준다. Melete 군은 P1부터 같은 형식으로 들어온다(§10) |
| model 학습 자체의 한계를 확장가능한지 | TR-1(학습 한계의 확장). P0는 그중 추론 시점 비교 TR-1B의 시험대와 Transformer 쪽 기준선이다 |
| 모델 학습없이 non parameter 기반의 무언가로 | P0에는 가중치 갱신이 없다. 비모수 schema 기억은 `np0` arm으로 남되 제품의 대역이 아니라 대조군이다(MD-1202-I) |
| 모든 단계는 … 독립적으로도 의미를 가지고 돌릴 수 있는 상태 | P0도 실제 인터페이스와 실제 의존성으로 끝까지 도는 전체 제품으로 끝난다(§1.4) |

### 1.2 지위와 근거 표기

이 문서 전체는 **PROPOSAL**이고 모든 실험은 **NOT RUN**이다. 규모와 시간은 **ESTIMATE**(low / base / high)다. 문헌은 **LITERATURE**로 표시하고 확인 수준을 적는다. 과거 Melete 기록은 **ARCHIVE**이며 이 저장소에서 새로 실행하지 않았다. 미결정은 **OPEN**과 결정 번호로 표시한다. 아직 사용자가 정하지 않은 D-48, D-51, D-52, D-53, D-57의 추천안을 가정으로 두고 쓰며(MD-1202-J), 그 가정에 기대는 주요 자리에 「가정(D-nn 추천안)」을 붙였다(모든 문장에 붙인 것은 아니다). 가정이 바뀌면 달라지는 곳은 §12.4의 표에 모았다. 결과 숫자, 임계값, 최소 효과, seed 수는 쓰지 않는다. 판정 규칙은 형식과 확정 시점만 쓰고 값은 [자리표시자]로 둔다.

### 1.3 이 단계가 보이는 것과 보이지 않는 것

| 주장 | P0(시험대)에서 | 이유와 상한 |
|---|---|---|
| TR-1B의 시험대(정보 투입, 과제, 채점, 장부, 저장·복원, 수정·삭제)가 실제 CLI에서 모든 arm에 같은 경로로 돈다 | 보인다(Contract, Product) | V0-18 ~ V0-24, V0-30. 등급 1 |
| 분량이 늘 때 어느 Transformer 방식이 언제 무너지는가, 방식마다 비용 구조가 어떻게 다른가, 과제 종류별로 어떻게 다른가 | 보인다(기준선) | V0-25 ~ V0-27. 이 정보 원천, 이 모델, 이 분량 단계의 범위에서 등급 2. 조건을 채운 주장은 3 시도 |
| 비모수 schema 기억(`np0`)이 같은 frozen LLM·같은 예산 상한의 `agent`, `rag`, `ctx-compact`보다 나은가 | 보인다(대조군 사이의 비교) | V0-28. 결과가 어느 쪽이든 Melete의 주장이 아니다 |
| P1의 기반과 같은 작은 모델에서 어느 방식이 성립하고 어느 칸이 달라지는가 | 보인다 | V0-29. 「해당 없음」은 이유와 함께 기록한다 |
| Melete나 HOPE(Sleep)가 Transformer 방식보다 낫다 | **보이지 않는다** | P0에는 두 군이 없다. P1부터(§10) |
| schema가 형성됐다, 가중치 수준의 간섭 해소, 내부 depth 효율 | **보이지 않는다** | 가중치가 바뀌지 않는다. 「형성」은 경로의 이름으로만 쓴다(MD-1202-F) |
| 배포 전 학습 비교(TR-1A) | **보이지 않는다** | 학습이 없다. P1부터. 가정(D-52 추천안) |
| inductive bias 시험(TR-2, ET 사다리) | **보이지 않는다** | P0에는 ET가 없다. ET-0 도구 준비는 P1 ~ P2부터. 가정(D-48 추천안). 이전 판의 ET 설계는 §11 |
| 자연어 일반, 다른 모델 계열, 실제 consumer | **보이지 않는다** | 정보 원천이 정해지지 않았고(D-56) 모델 층이 제한된다. 확대는 P5 |

### 1.4 무학습 대조군이고, 그래도 완결 제품이다

P0(시험대)의 시스템은 외부 frozen LLM을 쓴다. 헌장 U05와 [05-integrated-architecture.md](/home/jimmy/repos/full-continual-learning/docs/05-integrated-architecture.md) §3, [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §1.3이 말하는 대로 이 구성은 사용자의 최종 목표인 통합 모델이 아니며, 대조군이다. 이번 판은 이전 판의 「대역(stand-in)」이라는 자리를 없앴다. 뒤 phase는 P0의 모듈을 학습 모듈로 바꾸는 것이 아니라, 같은 시험대 위에 HOPE(Sleep) 군과 Melete 군을 더해 같은 대조군과 비교한다(MD-1202-I).

동시에 P0는 **mock이나 조사 단계가 아니다**(MD-1202-E). 종료 때 사용자는 host 터미널에서 실제 `fcl` CLI로 arm을 고르고, 실제 frozen 공개 가중치 LLM에 실제 정보를 시간순으로 넣고, 마지막 과제를 주고, 장부와 채점 보고를 받는다. `agent`는 실제 파일을 쓰고 읽으며, `np0`는 실제 schema record를 쓰고, runtime은 실제로 종료·재기동된다. mock과 fake는 진단용이며 종료 gate의 증거가 아니다.

「P1은 MVP」라는 사용자 전역 규칙과의 관계는 이렇게 읽는다. P0(시험대)는 학습이 없는 시험대·대조군 단계이고 Melete의 MVP는 P1이다(MD-1202-E). D-15(무학습 단계를 먼저 두는 구성과 「P1은 MVP」의 관계)를 이렇게 읽는 것은 D-49에서 나온 작성자의 제안(PROPOSAL)이고 사용자 확인 대기다. 그 상태는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §10이 소유한다.

## 2. 제품 정의: UJ0, 구조, 프로세스 경계, CLI

**PROPOSAL.** 이름(`fcl`, 명령어, 옵션, 디렉터리)은 가칭이다. 모델 군은 `--group transformer|hope|melete`, 기반 checkpoint는 `--base <모델 id>`, Transformer 군 안의 정보 사용 방식은 `--arm`으로 고른다(MD-1202-B). P0에서 실제로 도는 군은 `transformer` 하나다. 2026-11-18판의 `--model <모델 id>`는 `--base`로 읽는다.

### 2.1 사용자 여정 UJ0

UJ0은 P0(시험대)의 여정이다. 단계 번호는 ①부터 새로 붙였다. 2026-11-18판의 UJ0(① ~ ⑭)과는 번호의 뜻이 다르다. 뒤 phase는 UJ0을 회귀 gate로 다시 돌리고, P1부터는 HOPE(Sleep) 군과 Melete 군도 §10의 계약을 따라 같은 UJ0을 돈다(회귀 gate의 누적표는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §6이 소유한다).

| 단계 | 사용자가 CLI에서 하는 일 | 실제로 일어나는 일 | 남는 기록 | 관련 V0 |
|---|---|---|---|---|
| ① 세션 시작 | `fcl models check --base <id>`, 이어서 `fcl session start --group transformer --base <id> --arm <arm>` | 모델 revision과 가중치 hash, backend 능력(생성, 로그우도, 임베딩, 도구 호출 형식), context 한도 W, arm manifest hash, state 버전이 표시된다. `--group hope`와 `--group melete`는 「P1부터」라는 오류로 거부된다 | 증거 원장 run ID, session manifest | V0-23 |
| ② 정보 D를 시간순으로 투입 | `fcl experience add`(조각 하나) 또는 `fcl eval`의 투입 단계(묶음) | 조각마다 root ID(내용 hash), 순서, 시각이 source ledger에 남는다. arm별 투입 처리가 실제로 돈다: `ctx-full`은 버퍼에 쌓고, `ctx-compact`는 요약을 갱신하고, `rag`는 색인하고, `agent`는 도구로 파일을 쓰고, `np0`는 schema record를 판정하고 쓴다 | 투입 구간의 호출·token·시간, 저장 증가 | V0-20, V0-24 |
| ③ 마지막 과제 Q | `fcl task --set <Q 묶음>` 또는 `fcl ask` | 투입이 끝난 뒤에만 과제가 열린다. arm이 자기 state로 답한다. 응답마다 응답 범주(답, 보류, 불가)와 호출 trace가 남는다 | 과제 구간의 호출·token·시간, 호출마다의 context 길이 | V0-20 |
| ④ 채점과 보고 | `fcl ledger show`, `fcl report` | evaluator가 별도 프로세스에서 채점한다. 보고서에 다섯 값(§5.1)과 추가 장부, 과제 종류별 점수, 결과 상태와 등급 필드가 필수로 찍히고, 등급에 맞지 않는 문구는 검사기가 막는다 | 등급 보고서 | V0-19, V0-25 ~ V0-27 |
| ⑤ arm과 분량을 바꿔 반복 | `--arm`만 바꿔 같은 D와 같은 Q로 다시 돈다. 배치는 `fcl eval --arms ... --volume in,near,over` | 모든 arm이 같은 CLI, 같은 session 프로토콜, 같은 runtime 경로, 같은 evaluator를 쓴다. 분량 단계별 곡선이 한 보고서에 나란히 놓인다 | arm별 보고서, 분량–품질·분량–비용 곡선 | V0-23, V0-25 ~ V0-29 |
| ⑥ 저장, 종료, 재시작, 복원 | `fcl save`, runtime 종료, 재시작, `fcl restore`, 같은 Q | 원자적 commit, runtime 프로세스의 실제 종료와 재기동, 모델 revision 불일치 거부, 같은 장치에서 같은 답(결정적 decoding, 장치별 허용오차) | 재시작 전후 프로세스 ID, 응답 동등 검사 | V0-18, V0-21 |
| ⑦ 정보의 수정·삭제 뒤 재평가 | `fcl source retract --root <id>` 또는 `fcl source replace`, 이어서 같은 Q | 철회한 조각을 빼고 남은 조각을 같은 순서로 다시 투입해 arm의 state(요약, 색인, 파일, schema record)를 재구성한다. 그 조각에 기대던 과제의 답이 바뀌거나 보류로 가고, 무관한 과제의 답과 쓰기 집합 밖 state는 그대로인지 본다 | 삭제 동등 검사, 재평가 보고 | V0-22 |

과제 종류 「나중 정보가 앞 정보를 고친 경우」는 ②의 정보 안에 수정 사건이 들어 있는 경우이고, ⑦은 사용자가 source를 철회하거나 바꾸는 경우다. 둘은 다른 시험이다.

### 2.2 구조

```mermaid
flowchart TB
  user["사용자 터미널"]
  cli["fcl CLI"]
  proto["session 프로토콜 stdio JSON-lines"]
  subgraph rt["fcl-runtime 프로세스, CLI와 별도"]
    grp["모델 군 어댑터 transformer, P0에서 도는 유일한 군"]
    slot["hope 군과 melete 군 어댑터 자리, P1부터"]
    arms["arm 모듈 base ctx-full ctx-compact rag agent np0"]
    tools["agent 도구 sandbox, 실행 디렉터리 안의 파일 읽기 쓰기 검색 RAG"]
    llm["frozen LLM backend, 가중치 불변, revision pin"]
    weng["write engine, committed snapshot과 commit"]
    meter["시계, 예산 상한, 호출 원장"]
  end
  store["state store, bundle manifest, source ledger, arm state"]
  subgraph ev["evaluator 별도 프로세스 별도 권한"]
    gen["정보 원천 생성기, 정답과 oracle은 여기에만"]
    score["채점, 다섯 값 집계, 결과 상태와 등급, 봉인 검사"]
  end
  evid["증거 원장 run ID, hash, 환경, 실제 호출 수와 비용"]
  user --> cli
  cli --> proto
  proto --> grp
  grp --> arms
  slot -.-> arms
  arms --> tools
  arms --> llm
  arms --> weng
  tools --> weng
  weng --> store
  llm --> meter
  tools --> meter
  gen --> score
  score --> proto
  meter --> evid
  score --> evid
```

- **바뀌지 않는 뼈대.** 프로세스 경계, session 프로토콜, state store, 분리된 evaluator, 증거 원장은 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §2의 뼈대 그대로다. P0는 그 안에 Transformer 군 어댑터와 arm 모듈을 채운다.
- **P1이 들어오는 자리.** `hope 군과 melete 군 어댑터 자리`다. P1의 두 군은 이 자리에 들어와 같은 프로토콜, 같은 장부, 같은 evaluator를 쓴다(§10). 학습 계산과 Sleep, schema store의 층별 크기는 같은 원장에 더해진다.
- **P0에서 새로 생기는 것.** agent 도구 sandbox와 도구 호출 원장, 호출마다의 context 길이 기록, 두 구간으로 나눈 시계다. sandbox는 그 run의 실행 디렉터리 밖을 읽거나 쓰지 못하고 네트워크와 shell이 없다.

### 2.3 프로세스 경계와 저장

| 경계 | P0에서 실제로 있는 것 | 뒤 phase에서 커지는 것 |
|---|---|---|
| CLI와 runtime | 별도 프로세스, stdio JSON-lines session 프로토콜. 「재시작」은 runtime 프로세스를 실제로 종료·재기동해 검증한다 | P1의 `--group hope`·`melete`, P5의 외부 consumer가 같은 프로토콜을 쓴다 |
| frozen LLM backend | 가중치 불변(세션 전후 가중치 hash가 같다), revision pin, backend 능력 표시, served context 한도 W 기록 | P1부터 같은 기반에 HOPE의 기제를 얹은 모델 |
| agent 도구 sandbox | 실행 디렉터리 한정 파일 쓰기·읽기·목록·어휘 검색·자기 노트에 대한 RAG. 도구 호출마다 종류, 인자 크기, 결과 크기, 시간이 원장에 남는다 | 도구 종류의 확대는 P5 |
| state store | bundle manifest v0, 원자적 commit(임시 파일에 쓰고 manifest를 마지막에 교체), source ledger(append-only), arm state(아래 표) | P1부터 schema store의 상주·내린 것·보관 층, P4 외부화 |
| evaluator | 별도 프로세스·별도 권한. 정보 원천 생성기, 과제 정답, 잠재 구조 라벨은 여기에만 있고 runtime은 읽지 못한다 | 확증 반복, 후보 계보 |
| 증거 원장 | run ID, config·code·data hash, 환경(backend 버전, 장치, served W), 모델 호출 수와 token, 도구 호출, 실제 비용(실패·취소 포함) | 학습 계산, Sleep, store 적재 지연 |

| arm state 단위 (가칭) | 쓰는 arm | 내용 | origin 표시 | 재구축 |
|---|---|---|---|---|
| source ledger | 모두 | 정보 조각: root ID(내용 hash), 순서, 시각, 종류, 철회 표시 | observed | 아니오(원본) |
| 정보 버퍼 | `ctx-full`, `ctx-trunc` | source ledger의 순서대로 이은 본문 | observed | 예 |
| 요약 | `ctx-compact` | 누적 요약 본문과 version, 요약에 반영된 root 목록 | generated | 예(같은 순서로 재투입, 비결정적일 수 있다) |
| 검색 색인 | `rag`, `agent`, `np0`, `insight`, `concept` | key 종류(`lexical` / `embed` / `hidden`)별 색인과 항목 포인터 | derived | 예 |
| agent 작업 디렉터리 | `agent` | agent가 쓴 파일, 디렉터리 구조, 도구 호출 기록 | generated(파일 본문), derived(구조) | 예(재투입, 비결정적일 수 있다) |
| 사례·schema record | `np0` | 사례 record, schema record(조건, 관계, 예외, 증거 root 목록, version, 부모 version), 결정 trace | 사례는 derived, 추상화 문장은 generated | 예(비결정적일 수 있다) |

생성물(요약, agent 노트, 추상화 문장)은 관측으로 승격하지 않고 독립 근거로 세지 않는다(V0-24). 저장 단위의 정의와 manifest 서식은 [07-state-and-storage.md](/home/jimmy/repos/full-continual-learning/docs/07-state-and-storage.md) §5가 소유한다.

### 2.4 CLI 명령 (가칭)

| 명령 | 하는 일 | UJ0 단계 | 비고 |
|---|---|---|---|
| `fcl models check --base <id>` | 모델 revision, 가중치 hash, backend 능력, served context 한도 W, 도구 호출 형식 지원을 점검한다 | ① | 2026-11-18판의 `--model`은 `--base`로 읽는다 |
| `fcl session start` · `resume` · `stop` | `--group`, `--base`, `--arm`, `--state`로 세션을 열고 닫는다 | ① | P0에서 `--group`은 `transformer`만 받는다. revision 불일치면 복원을 거부한다 |
| `fcl experience add` | 정보 조각 하나를 시간순으로 넣는다. `--file`, `--kind` | ② | 2026-11-18판과 같은 이름. 조각 서식은 §3 |
| `fcl task` · `fcl ask` | 과제 묶음을 주거나 질문 하나를 한다. 투입이 끝났다고 표시한 뒤에만 연다 | ③ | `--trace`로 호출과 도구 trace를 본다 |
| `fcl ledger show` | 다섯 값과 추가 장부를 구간별로 보인다. `--segment feed` 또는 `task` | ④ | 원장의 합계와 보고서의 합계가 다르면 INVALID |
| `fcl report` | 결과 상태와 등급이 찍힌 보고서를 낸다 | ④ | 금지 문구 검사기 포함 |
| `fcl eval` | evaluator가 `--suite tr1b`, `--worlds dev` 또는 `sealed`, `--arms`, `--volume`, `--task-types`로 ② ~ ⑤를 배치로 돈다 | ② ~ ⑤ | sealed는 봉인 manifest hash가 맞을 때만 |
| `fcl diff` | 투입 전후 arm state의 변화(요약 version, 색인 항목 수, 파일 수, record 수, bytes)를 보인다 | ② ⑦ | 관찰이지 schema 형성의 증거가 아니다 |
| `fcl save` · `fcl restore` | state를 저장하고 복원한다. 사이에 runtime을 실제로 종료·재기동한다 | ⑥ | |
| `fcl source retract` · `replace` | source 철회(삭제)와 수정(삭제 뒤 같은 위치에 재삽입), 그 뒤 arm state 재구성 | ⑦ | 기능적 망각(Delete/Retain)과 다른 개념이다 |

## 3. 시험 재료: 정보 D와 과제 Q

**PROPOSAL.** TR-1B의 재료는 정해진 분량의 정보 D(시간순 조각 d_1 … d_T), D를 알아야 풀리는 마지막 과제 묶음 Q, 채점기다([20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §5.2). 「정해진 분량의 정보」로 무엇을 쓸지는 정해지지 않았다(D-56, §12.3). 이 절은 선택 기준, 기존 문서에서 나오는 후보, 분량 단계, 과제 4종, 채점, 분할, 누수 점검을 정한다. 학습이 없으므로 「학습 data」는 없고, 기억에 넣는 정보 D와 과제 Q를 나눈다.

### 3.1 정보 D의 선택 기준표

| 기준 | 왜 필요한가 | 판정 방법 |
|---|---|---|
| 사전 지식과 무관 | frozen LLM이 D 없이도 풀면 기억 방식의 차이가 아니라 모델의 사전 지식을 잰다 | 정보 없음 arm `base`가 모든 과제 종류에서 바닥 근처인지 dev에서 확인한다(V0-19). 기준값은 [자리표시자] |
| 분량을 조절할 수 있음 | 분량 3단계, 특히 context 한도 초과를 만들려면 같은 성격의 정보를 크게 늘릴 수 있어야 한다 | 생성기 매개변수나 자료 묶음의 크기로 각 모델의 한도 W의 배수까지 만들 수 있는가 |
| 과제 4종을 만들 수 있음 | 단순 회수, 결합, 수정, 구조가 같은 새 사례를 한 원천에서 만들어야 과제 종류 간 비교가 된다 | 원천 안에 개체 사실, 여러 조각에 걸친 관계, 시간 뒤의 수정 사건, 같은 규칙을 따르는 새 개체가 있는가 |
| 정답을 객관적으로 채점할 수 있음 | 사람 채점은 대량 readout에서 비싸고 흔들린다 | 정답이 정해진 형식(값, 개체, 규칙 결과)으로 있고 프로그램이 채점하는가 |
| 시간 순서가 의미를 가짐 | 「나중 정보가 앞 정보를 고친 경우」와 시간순 투입의 뜻이 살려면 순서가 내용에 들어 있어야 한다 | 조각마다 시점이 있고, 순서를 바꾸면 정답이 바뀌는 과제가 있는가 |
| 식별 가능성 | 정보로 답이 정해지지 않는 과제는 실패의 원인을 가리지 못한다 | 생성기가 과제마다 D 안의 근거 조각 목록을 가지고, 근거가 없는 과제는 모호 사례로 따로 둔다 |
| 결정론 재생 | 봉인과 재현을 위해 같은 seed에서 같은 D와 Q가 나와야 한다 | seed에서 같은 hash로 재생되는가 |
| 공개와 라이선스 | 공개 저장소에 재료와 생성기를 둔다 | 외부 자료는 라이선스와 재배포 조건을 확인한다 |
| 누수 경로 | 현대 모델이 만든 글이나 공개 benchmark는 모델의 학습 자료에 들어 있을 수 있다 | 출처와 생성 경로를 기록하고 오염 probe를 붙인다(§3.6) |

### 3.2 후보 (기존 문서에서 나오는 것)

| 후보 | 출처 | 장점 | 약점 |
|---|---|---|---|
| (a) 합성 조건부 판단 세계 | 이전 판 suite S-A의 생성기(P1-T06 설계, [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §5 P1의 「역할–결과 규칙 세계」) | nonce 어휘로 사전 지식과 무관. 객관 채점. 결정론 재생. 같은 생성기를 P1이 그대로 쓴다 | world 하나가 정보 항목 24개 수준이라 한도 초과 분량을 만들려면 크게 키워야 한다(§3.7). 짧은 관측 문장이라 자연어 문서와 멀다 |
| (b) 생성기로 지어낸 세계의 문서 | (a)의 같은 잠재 구조를 백과 항목, 기록, 보고서 같은 문서 형식으로 렌더링한다(이번 판의 제안) | 조각이 길고 문서다워 compaction과 agent의 노트 쓰기가 실제로 일을 한다. 정답과 근거 조각은 생성기가 안다 | renderer가 문장을 만들 때 현대 모델을 쓰면 누수 경로가 된다. 템플릿 renderer는 문체가 단조롭다 |
| (c) 외부 공개 자료 | 모델의 지식 마감 뒤의 공개 글 묶음, 공개된 지어낸 세계의 문서 등 | 자연어, 실제 분포 | 분량·라이선스·누수·과제 생성 가능성을 후보마다 확인해야 한다. 외부 후보 14개의 조사는 [materials.md](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/materials.md) §4에 있다 |

이 문서는 (a)와 (b)를 같은 생성기의 두 renderer로 두는 안을 추천한다(§12.3, D-56). 구조 family는 (a)의 「역할–결과 규칙 세계」를 family 1로, 이전 판이 기본안으로 둔 순서 추론(D-03의 선택지 (b))을 family 2 후보로 둔다. family 2를 P0로 당기는 것은 D-03과 연결된 OPEN이다.

### 3.3 분량 단계

분량은 그 run에서 모델이 받는 context 한도 W(served context 한도)에 대한 비율로 정한다. 한도는 모델마다 다르므로 같은 단계라도 모델 층마다 token 수가 다르다. 층 사이의 그림을 그릴 때는 비율 축과 절대 token 축을 함께 낸다(D-67).

| 단계 | D의 크기 (계획값, ESTIMATE) | 뜻 | `ctx-full`에게 |
|---|---|---|---|
| `in` (한도 안) | 약 0.25W | D 전체와 과제와 답이 여유 있게 context에 들어간다 | 가능 |
| `near` (한도 근처) | 약 0.85W | D 전체와 과제가 겨우 들어간다. 긴 context의 성능 저하가 드러나는 구간 | 가능 |
| `over` (한도 초과) | 약 2W / 4W / 8W (low / base / high) | D 전체를 한 번에 넣을 수 없다 | 불가로 기록한다 |

계획값은 [p0-exec-matrix.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/p0-exec-matrix.tsv)의 입력이며 봉인 값이 아니다. 단계의 정확한 경계는 dev에서 정해 봉인한다. 무너지는 분량은 결과이지 실험 종료 기준이 아니다(2026-11-22 기록 A3, [2026-11-22-ali-abc-evaluation.md](/home/jimmy/repos/full-continual-learning/research/2026-11-22-ali-abc-evaluation.md) §4).

### 3.4 과제 Q의 네 종류와 만드는 법

과제는 D를 모두 넣은 뒤에만 준다. 한 점수로 섞지 않고 종류별로 보고한다([20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §5.2).

| 종류 (TSV `task_type`) | 뜻 | 생성기에서 만드는 법 | 무엇이 어려운가 |
|---|---|---|---|
| `recall` 단순 회수 | 한 조각에 있는 사실을 묻는다 | 근거 조각 1개를 골라 그 사실을 다른 paraphrase template으로 묻는다. 근거 조각의 위치(앞, 가운데, 끝)를 층화한다 | 분량이 커질 때 찾기와 위치 효과 |
| `combine` 여러 조각의 결합 | 둘 이상의 조각을 이어야 풀린다 | 생성기의 관계 그래프에서 길이 2 ~ 3의 경로를 골라 경로의 끝을 묻는다. 근거 조각들의 간격을 층화한다 | 검색이 한 조각만 가져올 때의 실패, 요약이 연결 고리를 버릴 때의 실패 |
| `revise` 나중 정보가 앞 정보를 고침 | D 안에 앞의 사실을 바꾸는 수정 사건이 있고, 마지막 상태를 묻는다 | 사실 하나를 시점 t1에 진술하고 t2 > t1에 바꾼다. 정답은 바뀐 값이다. 낡은 값으로 답한 비율(stale 비율)을 따로 잰다 | 검색이 낡은 조각을 가져오는 실패, 요약이 수정을 놓치는 실패 |
| `transfer` 구조가 같은 새 사례 | D에 없던 개체에 같은 규칙을 적용한다 | 같은 잠재 규칙을 따르는 새 개체와 새 표면을 만든다. 표면은 같고 구조가 다른 lure를 섞는다 | 사례를 외운 것과 규칙을 쓴 것을 가르는 과제 |

`transfer`는 이전 판 suite S-A의 질문 유형(같은 구조·새 표면, 표면 같고 구조 다른 lure)을 이어받는다. 이 과제에서 나는 차이는 schema가 원인이라는 증거가 아니다. 원인을 가르는 시험은 B Schema(2026-11-22 기록 §5)이며 P1부터다.

네 과제 종류와 평가 family 번호의 대응은 [08-evaluation.md](/home/jimmy/repos/full-continual-learning/docs/08-evaluation.md) §11의 표가 정한다. 단순 회수에 맞는 family는 아직 없다(D-68).

### 3.5 채점

| 항목 | 규칙 |
|---|---|
| 답의 형식 | 과제마다 정해진 필드 형식(값, 개체 이름, 규칙 결과)으로 받는다. 자유 서술은 같이 받되 자동 채점은 필드만 본다 |
| 정답 판정 | 프로그램 oracle의 정확 일치와 정규화 일치. 판정 규칙은 dev에서 정해 봉인한다 |
| 응답 범주 | 정답, 오답, 형식 실패(재시도 [r_max] 뒤), 보류(모른다고 답함), 불가(방식이 그 분량에서 성립하지 않음), INVALID(예산·장부 위반). 범주별 비율을 보고하고 보류와 불가를 오답과 섞지 않는다 |
| 점수 | 과제 종류별 정답률과 그 world 단위 구간. 종류를 합친 한 점수는 보조로만 쓴다 |
| `revise` 보조 지표 | stale 비율(낡은 값으로 답한 비율) |
| `transfer` 보조 지표 | lure 오답 비율 |
| 바닥과 천장 | `base`(바닥), 근거 조각만 준 oracle 조건(천장), 다수결과 마지막 값 복사 같은 trivial baseline을 같은 split에서 먼저 보고한다. 바닥이나 천장에 붙은 지표는 판정에 쓰지 않는다 |

### 3.6 분할과 누수 점검

| 규칙 | 내용 |
|---|---|
| 두 겹의 분할 | (1) 정보 원천 분할: dev와 sealed는 생성기 seed와 구조 매개변수를 분리한다. sealed cohort는 봉인 hash의 시각 뒤에 만든다. (2) D와 Q의 분할: Q는 D와 다른 paraphrase template과 다른 표면 어휘를 쓴다 |
| learner view와 oracle | 정답, 근거 조각 목록, 잠재 구조 라벨은 evaluator에만 있다. runtime과 agent 도구는 읽지 못한다. agent sandbox에서 실행 디렉터리 밖 경로 접근은 거부되고 원장에 남는다 |
| 바닥 확인 | `base`가 바닥 근처가 아니면(사전 지식으로 풀림) dev에서만 원천을 조정하고, 통과 전에는 봉인하지 않는다 |
| 오염 probe | 합성 원천은 nonce 어휘를 쓴다. 문서형 renderer나 외부 자료를 쓰면 정보 없이 근거 문장의 일부를 주고 나머지를 완성하게 하는 probe를 붙인다 |
| 시험 순서와 시도 수 | dev 반복 횟수, arm별 조정 횟수, 시도한 가설 수를 원장에 남긴다. sealed 점수를 반복 조회해 고치지 않는다 |

### 3.7 합성 세계 생성기를 분량 축에 맞게 키우는 법과 한계

이전 판 suite S-A의 world는 정보 항목 24개(조건 A 관측 10, 정정 2, 조건 B 관측 10, 무관 입력 2) 수준이다(이전 판 §5.1). 항목당 약 50 token으로 치면 1.2K token 안팎이라 8B급 모델의 한도(Qwen3-8B 모델 카드의 문맥 길이 32,768)를 넘으려면 수십 배로 키워야 한다.

| 방법 | 내용 | 지키는 것 |
|---|---|---|
| 개체와 조건의 곱으로 넓히기 | 한 정보 묶음 안에 개체 수, 조건 수, 규칙 수를 늘려 서로 다른 사실을 많이 만든다 | 과제마다 근거 조각이 정해진다(식별 가능성) |
| 관계 그래프 넣기 | 개체 사이의 관계를 그래프로 두고 조각에 나눠 진술한다 | `combine` 과제의 경로 길이와 근거 간격을 층화할 수 있다 |
| 수정 사건 넣기 | 일정 비율의 사실을 나중 시점에 바꾼다 | `revise` 과제와 stale 비율 |
| 비슷한 방해 조각 넣기 | 표면이 비슷하지만 과제와 무관한 조각을 넣는다. 무작위 filler는 쓰지 않는다 | 어휘 검색만으로 풀리는 것을 막는다 |
| 문서형 renderer | 같은 잠재 구조를 문서 형식으로 렌더링해 조각을 길게 만든다 | 분량을 token 단위로 맞추기 쉽다 |

**한계.** (1) 합성 원천의 분포는 자연어와 멀어 결과를 자연어 일반으로 넓히지 못한다(P5). (2) 같은 규칙을 반복하면 compaction이 정당하게 압축할 수 있다. 이것은 방식의 장점이므로 막지 않고, 원천의 반복도(고유 사실 수 대비 조각 수)를 함께 보고한다. (3) 방해 조각이 너무 쉬우면 `rag`가 과하게 유리하고, 너무 어려우면 모든 arm이 바닥에 붙는다. 난이도는 dev에서만 조정한다. (4) nonce 어휘는 tokenizer에서 길게 쪼개져 같은 글자 수에서 token이 많아진다. 분량은 token으로 센다. (5) 생성기의 크기 매개변수가 정해지기 전에는 행렬의 token 수가 바뀐다(§8).

## 4. arm 정의

**PROPOSAL.** arm 이름은 MD-1202-C를 따른다. 모든 arm은 `--group transformer`이고 같은 frozen LLM, 같은 revision, 같은 backend, 같은 예산 상한을 쓴다. 다른 것은 `--arm`과 arm manifest(설정 hash)뿐이다. `hope`, `hope-nosleep`, `mel-full`과 `mel-` 접두의 절제 arm은 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md)가 정의한다.

### 4.1 정의표

「사용자 원문」 칸은 §1.1의 a / b / c다. 호출의 구조는 [p0-exec-matrix.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/p0-exec-matrix.tsv)의 계획값(ESTIMATE, §8.3)과 같다.

| arm | 사용자 원문 | 투입 구간의 절차 | 과제 구간의 절차 | 쓰는 도구 | 호출의 구조 | 실패로 치는 조건 |
|---|---|---|---|---|---|---|
| `base` | (바닥) | 아무것도 하지 않는다 | 과제만 준다 | 없음 | 질문당 1호출 | 형식 실패 |
| `ctx-full` | a. 그대로 다 쓰기 | 조각을 정보 버퍼에 쌓는다(호출 없음) | D 전체와 과제를 한 context에 넣는다 | 없음 | 질문당 1호출, 호출마다 context는 D 전체 | D와 과제와 답의 여유가 W를 넘으면 호출하지 않고 **불가**로 기록한다. 잘라서 진행하지 않는다 |
| `ctx-compact` | b. compaction | D를 조각 묶음(계획값 0.25W)으로 읽으며 누적 요약(상한 계획값 0.05W)을 다시 쓴다 | 요약과 과제를 준다 | 없음 | 투입: 묶음당 1호출. 과제: 질문당 1호출 | 요약이 상한을 넘으면 1회 재요약, 그래도 넘으면 실패. 형식 실패 |
| `rag` | c의 일부(agent 없는 검색) | 조각마다 임베딩해 색인한다(LLM 호출 없음) | 과제로 상위 k개(계획값 8)를 찾아 과제와 함께 준다 | 검색 1종(고정 절차) | 투입: 임베딩만. 과제: 임베딩 1회와 1호출 | 검색 결과와 과제가 W를 넘으면 실패. 색인 실패 |
| `agent` | c. agent로 file, RAG 등에 나눠 쓰기 | 조각 묶음마다 agent가 도구로 노트 파일을 쓰고 색인을 갱신한다. 무엇을 어디에 쓸지는 agent가 정한다 | agent가 도구로 자기 노트를 찾고 읽은 뒤 답한다 | 실행 디렉터리 안의 파일 쓰기·읽기·목록·어휘 검색, 자기 노트에 대한 RAG | 투입: 묶음당 계획값 2호출. 과제: 질문당 step 상한 안의 loop(계획값 6 step) | step 상한 [m_max] 초과, 도구 형식 오류의 연속 [r_max]회, loop 안 context 초과, sandbox 밖 접근 시도 |
| `np0` | c 계열의 가장 강한 형태(비모수 schema 기억) | 조각마다 인식(후보 schema의 정합 점수), 생명주기 판정, 사례·schema record 쓰기 | 맞는 schema를 찾아 prompt에 넣고 답한다. 규칙형 경로 선택 | 내부 검색 색인(고정 절차) | 투입: 조각당 계획값 3.5호출. 과제: 질문당 평균 계획값 3.1호출 | 판정 형식 실패는 [r_max]회 재시도 뒤 보류 경로. context 초과 |
| `np1` (선택) | c 계열, 잠재 기억 | 조각마다 activation에서 vector와 kNN key–value를 뽑아 저장 | 조건 key로 vector를 골라 주입하고 kNN 결합으로 답한다 | hook(HF backend) | 투입: 조각당 2 forward. 과제: 질문당 2 forward | hook이 안 되는 backend에서는 해당 없음 |
| `np2` (선택, D-16) | c 계열, 닫힌 꼴 선형 expert | 고정 특징 위 선형 읽기의 닫힌 꼴 갱신 | expert 읽기로 후보 답 점수를 보정 | hook | 투입: 조각당 1 forward. 과제: 질문당 1 forward | 같음 |
| `insight` (선택) | c 계열 변형 | 조각마다 교훈 문장을 써서 저장하고 색인 | 교훈을 검색해 과제와 함께 준다 | 검색 1종 | 투입: 조각당 1호출. 과제: 질문당 1호출 | 형식 실패, context 초과 |
| `concept` (선택) | c 계열 변형 | 조각에서 이름 붙은 개념 항목을 추출해 저장하고 색인 | 개념 항목을 검색해 과제와 함께 준다 | 검색 1종 | 같음 | 같음 |
| `ctx-trunc` (선택 진단) | a의 진단 변형 | 버퍼에 쌓는다 | 가장 최근 0.85W token만 남기고 자른 D와 과제를 준다 | 없음 | 질문당 1호출 | 형식 실패 |

**`insight`, `concept`의 자리.** 두 arm은 `agent` 계열의 변형으로 두고 선택 arm으로 내린다(MD-1202-C가 이 문서에 맡긴 판단). 이유는 둘이다. (1) 둘 다 외부 기억에 생성물을 써 두고 검색해 쓰는 방식이라 원문의 c에 든다. (2) 도구를 고르는 loop가 없는 고정 절차라 `agent`의 대체가 아니라 「무엇을 적어 두는가」의 변형이다. 절삭 순서에서 먼저 뺀다(§9.4).

**사라진 arm.** 이전 판의 `ctx-deep`(호출 수를 맞춘 `ctx`)은 없앴다. TR-1B는 호출 수와 token을 맞추지 않고 다섯 값을 나란히 보고하며, 같은 품질에서의 비용 비교는 V0-26의 형식 D가 맡는다. 생명주기·controller·admission·eviction·Sleep·인과 개입의 대조 arm은 P1 이후로 이동했다(§4.4, §11.6).

### 4.2 공통 규칙

| 항목 | 규칙 |
|---|---|
| 모델 | 한 비교 안에서 같은 frozen LLM, revision, backend, 장치, served W. 모델 층이 다르면 다른 비교다 |
| 입력 | 같은 D, 같은 조각 순서, 같은 Q 묶음과 renderer. 과제는 투입이 끝난 뒤에만 |
| decoding | 판정과 답변은 greedy. 생성 단계(요약, 노트, 추상화)의 sampling 설정은 dev에서 정해 봉인하고 arm 사이에 같게 둔다 |
| 예산 상한 | 호출 수, 입력·출력 token, 저장 bytes, 도구 호출 수, wall에 같은 상한 벡터를 건다. 상한은 dev 사용량으로 사전 지정해 봉인하고 허용오차 [τ_B]는 결과를 보기 전에 정한다. 상한을 넘은 실행은 evaluator가 INVALID로 거부한다. 상한보다 적게 쓰는 arm에 예산을 억지로 채우지 않는다 |
| 같은 단위 | 모든 arm의 호출, token, 도구 호출, 임베딩을 같은 원장 필드로 센다(§5.1). 원장 합계와 보고서 합계가 다르면 INVALID |
| 생성물의 비용 | 요약, 노트, 추상화를 만드는 호출은 모두 투입 구간의 비용이다. 「미리 해 둔 일이라 공짜」로 두지 않는다 |
| dev 튜닝 공정성 | arm마다 같은 dev 조정 횟수 상한. arm별 prompt·설정 조정 횟수를 원장에 남긴다. `np0`만 조정하고 대조는 기본값으로 두는 비대칭을 막는다 |
| 간이판 표기 | `agent`, `ctx-compact`, `insight`, `concept`은 계열의 핵심 연산만 구현한 간이판이다. 특정 논문이나 제품의 재현이라고 부르지 않고 설계 차이를 기록한다([09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §3의 문구 규칙). 공개 구현을 쓸지는 D-22와 D-66 |

### 4.3 `np0`의 정의 (축약)

`np0`는 이전 판 NP-0(텍스트 artifact schema)에서 Sleep, 긴장 원장, 재조합, 발견 경로를 뺀 것이다. 상세는 이전 판 §2.5, §3, §7.1을 가리킨다.

| 구성 | 내용 | CORE-5의 세 경우와의 대응 (무학습 대응일 뿐이다) |
|---|---|---|
| 저장 | 사례 record와 schema record(조건, 관계, 예외, 증거 root 목록, version, 부모 version). 추상화 문장은 frozen LLM의 생성물이다 | |
| 인식 | 검색 key로 후보 schema를 찾고, 후보마다 「조각이 그 schema 아래에서 나올 로그우도」를 계산한다(후보 1개당 1호출). 판정을 생성이 아니라 로그우도 비교로 한정하는 안은 D-22의 추천이다 | |
| 생명주기 | CRP식 사전과 정합도 우도로 read / update / branch / create / hold를 판정한다. 임계값은 dev에서 정해 봉인한다 | read = 동화, update = 조절(찾은 schema의 갱신), branch·create = 형성 경로, hold = 판단 보류 |
| 경로 선택 | 규칙형 controller가 신호의 두 임계 규칙으로 fast / learn / deep / hold를 고른다 | |
| 과제 응답 | 고른 schema 문장을 prompt에 넣어 답한다. hold 경로에서는 보류 응답(모름 표시, 가장 비슷한 schema에 근거한 추정)을 낸다 | 되묻기의 무학습 대응. 채점 규칙은 D-65 |

`np0`의 판정과 record는 schema가 형성됐다는 증거가 아니다. 「형성」은 경로의 이름으로만 쓴다(MD-1202-F).

### 4.4 2026-11-18판 arm과의 대응

| 2026-11-18판 | 이번 판 | 처리 |
|---|---|---|
| `base` | `base` | 유지 |
| `ctx` | `ctx-full` | 이름 변경. 한도 초과 때 「불가」로 기록하는 규칙을 더함 |
| `summ` | `ctx-compact` | 이름 변경 |
| `rag` | `rag` | 유지 |
| (없음) | `agent` | 새로 둠 |
| `np0` | `np0` | 유지. Sleep, 긴장 원장, 재조합을 뺌 |
| `np1`, `np2` | `np1`, `np2` | 선택으로 유지 |
| `insight`, `concept` | `insight`, `concept` | `agent` 계열 변형, 선택으로 내림 |
| `ctx-trunc` | `ctx-trunc` | 선택 진단으로 유지. 이전 판은 긴 stream(S-C, ET-3p)에서 썼다 |
| `ctx-deep` | (없음) | 없앰(§4.1) |
| `lexical-rag` | (§11.4) | P1 이후로 이동(ET-3p의 시간캡슐 모드) |
| `flat`, `flat-judge`, `always` | (없음) | P1 이후로 이동. 구조 대조의 뜻은 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md)의 `mel-` 절제와 B Schema가 잇는다 |
| `noctl-fast`, `noctl-deep`, `random-path`, `np0-nohold` | (없음) | P1 이후로 이동(system 1/2의 대조, P2). `np0-nohold`가 주려던 D-21의 입력은 CORE-5로 방향이 정해졌다는 것이 [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §8의 읽기다 |
| `create-by-miss`, `create-by-novelty`, `nocreate`, `always-create`, `random-create`, `oracle-create` | (없음) | P1 이후로 이동(context switch와 형성, P3. N-4, D-57) |
| `evict-fun`, `evict-lru`, `evict-lfu`, `evict-rand`, `noevict` | (없음) | P1 이후로 이동(schema store, P4) |
| `noadmit`, `admit-random`, `oracle-admit` | (없음) | P1 이후로 이동(선택적 조절, P3) |
| `sleep`, `nosleep`, `replay-only` | (§11.5) | P1 이후로 이동(Sleep-NP 이월) |
| `swap`, `swap-null`, lesion, `sel-random`, `sel-key`, `sel-oracle` | (없음) | P1 이후로 이동(B Schema의 인과 개입) |
| 접미 `-shuf`, `-unrel`, `-keyrm`, 절제 `np0-notension`, `np0-norecomb`, `np0-promote`, 진단 `oracle` | (§11) | P1 이후로 이동(ET 사다리). `oracle`의 천장 역할은 §3.5의 근거 조각 조건이 맡는다 |
| `np1-vec`, `np1-knn`, `vec-random`, `vec-swap` | (§11.6) | P1 이후로 이동(잠재 artifact 시험) |

## 5. 재는 값과 장부

**PROPOSAL.** 다섯 값은 USER가 Transformer 쪽에 대해 든 측정 항목이다(§1.1). Melete에 대해 든 것은 과제 달성 정도와 e2e time이고, 모든 arm과 군에 다섯을 적는 것은 장부의 확장이다. 아래의 정확한 정의(무엇을 한 번으로 세는가, 어디서 재는가)는 작성자의 제안이다. 모든 값은 runtime의 원장에서 계산하고, 보고서는 원장 합계만 쓴다.

### 5.1 USER의 다섯 값

| 값 (USER) | 정의 (PROPOSAL) | 재는 곳 | 보고 |
|---|---|---|---|
| LLM 호출 수 | frozen LLM backend에 보낸 요청 1건을 1호출로 센다. 생성 요청 1건, 로그우도 점수 요청은 후보 1개당 1건(한 요청에 묶어도 후보 수로 센다), hidden-state 추출이나 주입 forward 1건이 각각 1호출이다. agent loop의 step마다 1호출이다. 임베딩 모델 호출은 따로 센다(`embed_calls`). 도구 실행(파일 읽기, 검색)은 LLM 호출이 아니며 도구 호출 장부에 센다. 형식 실패로 다시 보낸 요청도 센다 | runtime의 backend 경계(allowlist 가드 뒤) | 구간별 합계, 질문당 평균과 분포 |
| 호출마다의 context 길이 | 그 호출에 실제로 들어간 입력 token 수. 모델의 tokenizer로 chat template, system prompt, 도구 설명, 도구 결과, 이전 step을 모두 적용한 뒤 backend가 받은 길이다. 출력 token 수와 「입력 + 출력」도 함께 남긴다. served 한도 W도 같이 적는다 | 같은 경계 | 구간별 최대, P50, P95, W 대비 비율. 호출별 원본은 원장 |
| e2e 시간 | 두 구간을 따로 잰다. 가정(D-53 추천안). **투입 구간**은 첫 조각을 받은 시각부터 마지막 조각의 처리가 commit된 시각까지, **과제 구간**은 과제를 받은 시각부터 마지막 답을 돌려준 시각까지다. runtime의 단조 시계로 재고 evaluator의 채점 시간은 넣지 않는다. 도구 실행, 색인, 재시도, 대기는 넣는다. 둘 다 보고하고 합도 보인다 | runtime | 구간별 wall, 질문당 지연의 P50과 P95. 장치·동시성·batch·캐시 상태를 함께 |
| 총 사용 token | 모든 LLM 호출의 입력 token과 출력 token의 합. 논리 token으로 센다. prompt prefix 캐시가 재사용한 token은 따로 적고 빼지 않는다. 임베딩 모델의 입력 token은 따로 적는다 | 원장 | 입력·출력, 구간별 합계 |
| 과제 달성 정도 | evaluator가 채점한 과제 종류별 정답률과 응답 범주 비율(§3.5). 종류를 합친 한 점수는 보조로만 쓴다 | evaluator | 종류별 점수와 world 단위 구간 |

### 5.2 추가 장부

| 장부 | 기록할 것 | 왜 |
|---|---|---|
| 저장 증가 | 조각을 넣을 때마다의 arm state 크기(bytes, 파일 수, 색인 항목 수, record 수, 요약 길이), 구간 끝의 합계 | 방식마다 저장 구조가 다르다. P1의 schema store 증가와 같은 축으로 비교한다 |
| 색인 비용 | 임베딩 호출 수와 token, 색인 구축 시간, 색인 크기 | `rag`, `agent`, `np0`의 숨은 비용 |
| 도구 호출 | 종류별 수(쓰기, 읽기, 목록, 검색, RAG), 읽은 bytes, 쓴 bytes, 도구 실행 시간, sandbox 거부 수 | `agent`의 비용 구조 |
| 재읽기 | 조각마다 다시 읽힌 횟수(요약 갱신, 파일 읽기, 검색 결과로 다시 들어온 횟수) | 2026-11-22 기록 §3의 「학습 노출량」에 대응하는 추론 시점의 값 |
| 실패와 재시도 | 형식 실패, 재시도, 불가, INVALID의 수와 원인 | 비용이 실패에서 나왔는지 가른다 |
| 자원 | peak RAM(또는 GPU 메모리), KV cache 크기 추정, 장치와 backend | host 재현 가능성 |

### 5.3 2026-11-22 기록 §3 계약과의 대응

2026-11-22 기록 §3([2026-11-22-ali-abc-evaluation.md](/home/jimmy/repos/full-continual-learning/research/2026-11-22-ali-abc-evaluation.md))은 같은 정보·계산·저장의 장부를 정했다. P0의 장부는 그 계약의 추론 시점 판이다. P1부터 학습하는 군이 같은 장부에 학습 쪽 칸을 채운다(§10).

| 2026-11-22 기록 §3의 장부 | P0에서 | 비고 |
|---|---|---|
| 외부 고유 경험 N | D의 조각 수와 root ID 목록, 순서, 공개 시점. 같은 조각의 재읽기는 N을 늘리지 않는다 | 모든 arm에 같다 |
| 외부 자료 크기 | D의 bytes와 공통 tokenizer token 수. 모델 층마다 그 모델의 tokenizer token 수도 적는다 | 분량 단계의 기준 |
| 학습 노출량 | 0(가중치 갱신 없음). 대신 재읽기(§5.2)를 적는다 | P1부터 replay, optimizer step |
| 추가 감독 | 없음. 정답, 설명, teacher 출력은 주지 않는다. 도구 결과는 자기 노트와 D에서 나온 것만 허용한다 | 외부 검색·네트워크 도구는 두지 않는다 |
| 내부 생성 | 요약, agent 노트, `np0` 추상화, `insight`·`concept`의 기록. 수와 호출·token 비용 | 생성물은 관측으로 승격하지 않는다(V0-24) |
| 계산 C | LLM 호출, token, 임베딩, 도구 실행, 색인, wall. 장치 사용 시간과 wall을 구분한다 | FLOPs 추정은 계산 계획 쪽이 쓴다 |
| 저장 S | arm state, 색인, 파일, KV cache 추정, peak 메모리 | 활성·상주·peak와 증가율을 구분한다 |

2026-11-22 기록은 같은 N에서의 품질 비교와 같은 총 C에서의 품질 비교를 모두 두라고 했다. P0에서는 같은 D(같은 N)에서 arm을 비교하고(V0-25, V0-27, V0-28), 같은 품질에서의 비용을 따로 비교한다(V0-26의 형식 D). 두 축을 한 값으로 강제하지 않고 분량별 품질–비용 곡선을 낸다.

## 6. 모델 두 층과 frozen LLM 후보

**PROPOSAL / ESTIMATE.** 모델 선택과 가중치 확보는 사용자 결정이다(D-19, D-55). 결정 전에는 가중치 다운로드, 인스턴스 생성, 유료 API, GPU 사용을 하지 않는다. 아래 표의 사실은 2026-11-18판이 모델 카드로 확인한 범위를 옮긴 것이며 이번 작업에서 다시 확인하지 않았다. 「미확인」은 P0-T25(spike)에서 확인할 항목이다.

### 6.1 두 층

| 층 | 뜻 | 쓰는 곳 | 비교의 성격 |
|---|---|---|---|
| (i) 강한 frozen LLM (8B급) | 제품 기준선. Transformer 방식이 가장 잘 도는 현실적 크기 | 기준선 곡선의 헤드라인, V0-25 ~ V0-28 | P1의 Melete와는 기반이 다르다. 참고선으로만 쓴다(MD-1202-I) |
| (ii) P1의 기반과 같은 모델 | 같은 기반 기준선. P1의 HOPE(Sleep) 군과 Melete 군이 비교할 Transformer 방식 대조군 | V0-29, P1의 같은 기반 비교(§10) | P1의 기반이 정해지지 않았다(D-01, D-20, D-55). 135M급과 지시를 따르는 1.7B급을 하나로 임의로 고르지 않고 둘 다 쓰며, 어느 칸이 달라지는지 밝힌다(MD-1202-G) |

### 6.2 후보 표

칸의 뜻: (a) host(CPU 16코어, RAM 27GB, GPU 없음, 메모리 압박이 잦다)에서 종료 gate를 돌릴 수 있는가. (b) 지식 마감. (c) 지시를 따르는가. (d) 도구 호출 형식이 되는가. (e) context 한도. 크기는 bf16 약 2 byte × 파라미터 수, 4-bit 약 0.5 ~ 0.6 byte × 파라미터 수로 어림했다(ESTIMATE).

| 층 | 후보 | (a) host gate | (b) 지식 마감 | (c) 지시 | (d) 도구 호출 | (e) context 한도 | 메모 |
|---|---|---|---|---|---|---|---|
| (i) | Qwen3-8B (instruction, 8.2B) | GGUF 4-bit 사본(약 5GB)으로 CPU 실행. bf16 HF(약 16GB)는 host RAM에 부담이라 host gate는 GGUF만 쓴다. readout은 runcrate 48GB급 1장의 HF bf16 | 모델 카드에 명시 없음(2026-11-18 직접 확인) | instruction 모델 | 미확인. P0-T25에서 도구 호출 형식 준수율을 잰다 | 모델 카드 32,768 | D-19의 추천. Apache-2.0(모델 카드). host GGUF 사본이 있다는 것은 2026-11-18 기록 |
| (ii) | SmolLM2-135M-Instruct | bf16 약 0.27GB. CPU에서 쉽게 실행. torch와 transformers의 CPU 빌드를 설치해야 한다(2026-11-18 기록) | 모델 카드에 명시 없음(2026-11-18 직접 확인) | instruction 판 | 미확인. 이 크기에서는 성립하지 않을 가능성이 크다고 가정하고 `agent` 행을 해당 없음으로 둔다(가정, 아래) | 미확인(행렬의 계획값은 8,192로 두었다) | D-01의 추천. Apache-2.0, 사전학습 2T token(모델 카드) |
| (ii) | 1.7B급 instruction, 후보 둘 | bf16 약 3.4GB. CPU 실행 가능하나 긴 context에서 느리다(§8.4) | 미확인 | instruction 판 | 미확인 | 미확인(행렬의 계획값은 8,192) | 후보는 SmolLM2-1.7B-Instruct(135M과 같은 계열이라 크기만 다른 비교)와 Qwen3-1.7B(층 (i)과 같은 계열). 어느 쪽인지는 D-63. 두 모델 카드는 이 작업에서 읽지 않았다 |

**`agent`의 「해당 없음」 가정.** 층 (ii)의 135M급에서 `agent`는 해당 없음으로 둔다. 이유는 다단계 도구 호출이 정해진 형식을 지켜야 하는데 그 크기에서 형식 준수가 확인된 바 없기 때문이다. 이것은 가정이며 결과가 아니다. P0-T25에서 도구 호출 형식 준수율을 재고 사전 기준 [자리표시자] 이상이면 행을 연다. 같은 규칙을 `np0`(정합 판정과 추상화 형식)와 `ctx-compact`(요약 형식)에도 적용하되, 이 둘은 행을 열어 두고 성립 여부를 보고한다.

### 6.3 층 (ii)에서 달라질 수 있는 칸

| 칸 | 135M급 | 1.7B급 | 확인하는 곳 |
|---|---|---|---|
| `agent` | 해당 없음(가정) | 시도. 형식 준수율을 함께 보고 | V0-29, P0-T34 |
| `np0` | 시도. 정합 판정과 추상화가 성립하지 않으면 그 사실을 보고하고 대조군에서 뺀다 | 시도 | V0-29 |
| `ctx-compact` | 시도. 요약 형식 준수율을 함께 보고 | 시도 | V0-29 |
| `ctx-full`, `rag`, `base` | 시도 | 시도 | V0-25 |
| 분량 단계의 token 수 | 그 모델의 W에 대한 비율이므로 층 (i)보다 작다 | 같음 | §3.3 |

층 (ii)에서 어떤 arm이 해당 없음이면 P1의 같은 기반 비교에서 그 arm은 빠진다. 그 사실은 P1의 보고서에 남고 D-55(같은 기반 agent 비교를 P1에서 할지 P5에서 할지)의 입력이 된다.

### 6.4 고정, seed, 원장, 실행 위치

| 항목 | 규칙 |
|---|---|
| 모델 revision | HF commit hash, 가중치 파일 hash, tokenizer revision, GGUF 사본의 파일 hash와 양자화 종류를 session manifest에 기록한다. 불일치하면 복원을 거부한다 |
| 가중치 불변 | 세션 전후 가중치 hash가 같아야 한다(Contract) |
| served W | backend에 설정한 context 한도를 기록한다. host gate는 층 (i)을 W 8,192로 돌린다(§8.4, D-64). readout은 모델 카드의 한도로 돈다. 두 결과를 한 비교에 섞지 않는다 |
| seed | 정보 원천 seed, 시스템 sampling seed, bootstrap seed를 나누고 원장에 남긴다. dev와 sealed의 원천 seed는 분리한다. seed 수 [n_seed]는 P0-T36에서 정한다 |
| 수치 허용오차 | 같은 장치·같은 batch 형태의 재실행으로 잡음 바닥 ν를 재고 허용오차는 ν보다 작게 약속하지 않는다. 장치를 바꾸는 복원에서는 ν > 0을 예상한다 |
| 실행 위치 1 | UJ0 종료 gate는 사용자가 host에서 재현한다. 클라우드에서만 되는 것은 gate로 인정하지 않는다([15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md) §5.1) |
| 실행 위치 2 | runcrate는 대량 readout 전용이다. 사용자의 비용 승인 전에는 인스턴스 생성, 유료 API, GPU 사용, 가중치 다운로드를 하지 않는다 |
| 실행 위치 3 | 한 비교 안의 arm은 같은 장치, 같은 backend, 같은 dtype에서 돈다. runcrate에서는 GPU 상품, driver, torch, TF32와 deterministic 설정을 고정해 기록한다([15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md) §7.4) |
| 실행 위치 4 | host의 GGUF 결과와 runcrate의 HF 결과를 한 비교에 섞지 않는다. e2e 시간은 장치에 따라 다르므로 장치가 다른 시간을 한 곡선에 올리지 않는다 |
| 실행 위치 5 | 노트북은 135M급 readout과 개발에 쓴다. 연결이 간헐적이므로 checkpoint 저장과 재개가 필수다 |

## 7. 검증 목록 V0

**PROPOSAL.** P0(시험대)의 검증은 V0-18부터 새로 쓴다. 모든 항목은 NOT RUN이다. 두 묶음으로 나눈다. 시험대의 계약(V0-18 ~ V0-24, V0-30)과 대조군 기준선의 질문(V0-25 ~ V0-29)이다. 등급은 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §3의 정의를 따르고 주장 단위로 준다. P0에는 가중치 갱신이 없으므로 등급 2의 필요 증거 「실제 갱신」은 「실제 LLM 호출과 실제 외부 기억 쓰기」로 읽는다(D-17의 새 읽기, 사용자 확인 대기. MD-1202-F). 이 읽기가 거부되면 V0-25 ~ V0-29의 상한은 1이 된다.

### 7.1 V0 정의표

| ID | 검증하는 것 | 지표 | 판정 규칙의 형식 (§7.2) | 등급 상한 |
|---|---|---|---|---|
| V0-18 | 결정성과 재현: 같은 D, Q, arm, 모델, 장치, seed에서 같은 답과 같은 장부가 나온다 | 답의 일치율, 장부 필드(호출 수, token, 도구 호출)의 일치, 수치 차이와 잡음 바닥 ν | C | 1 |
| V0-19 | 누수와 바닥: 정답과 근거 목록이 runtime과 agent 도구에 닿지 않고, D 없이는 풀리지 않는다 | oracle 접근 audit 건수(0이어야 한다), sandbox 밖 접근 거부 건수, `base`의 과제 종류별 점수와 바닥 기준, 오염 probe 결과 | C (바닥 보고는 E) | 1 |
| V0-20 | 예산과 장부의 무결: 모든 LLM 호출, 임베딩, 도구 호출, 저장 변화가 원장에 남고, 보고서의 다섯 값이 원장에서만 계산되며, 두 구간이 겹치지 않는다 | 원장 합계와 보고서 합계의 차(0이어야 한다), 기록 누락 시험(주입한 누락을 잡는가), 상한을 넘은 실행의 INVALID 처리 | C | 1 |
| V0-21 | 저장과 복원: 모든 arm의 state(버퍼, 요약, 색인, 파일, record)가 save, runtime 종료, 재시작, restore 뒤 같은 답을 낸다 | 재시작 전후 프로세스 ID, 답의 일치(허용오차 ν), revision 불일치 거부, 원자적 commit의 중단 시험 | C | 1 |
| V0-22 | 정보의 수정·삭제 뒤 재평가: 철회한 조각 없이 재구성한 state가 「그 조각 없이 처음부터 넣은 state」와 같고, 그 조각에 기대던 답만 바뀐다 | state 동등(생성물이 있는 arm은 재생성의 비결정성을 따로 표시), 근거 과제의 답 변화율, 무관 과제의 답 유지율, 쓰기 집합 밖 state의 hash 동일 | C (무관 과제 유지는 B) | 1 |
| V0-23 | arm 동등 경로: 모든 arm이 같은 CLI, 같은 session 프로토콜, 같은 runtime 경로, 같은 evaluator를 쓰고 `--arm`과 manifest만 다르다. `--group hope`·`melete`는 P0에서 거부된다 | arm manifest hash, 경로 trace 비교, dev 조정 횟수 원장 | C | 1 |
| V0-24 | 생성물과 관측의 분리: 요약, agent 노트, 추상화 문장이 관측(D의 조각)으로 승격되지 않고 근거 root로 세어지지 않는다 | 근거 root 목록에 들어간 생성물 건수(0이어야 한다), origin 태그 누락 건수 | C | 1 |
| V0-25 | 분량이 늘 때 어느 방식이 언제 무너지는가 | arm × 과제 종류별로 분량 3단계의 정답률 곡선, 응답 범주 비율(불가 포함), 「무너짐」 지점(사전에 정한 규칙: 정답률이 [q]보다 낮아지는 첫 단계, 또는 불가) | E(곡선 기술), arm 쌍의 주장은 A | 2. 주장 단위로 조건을 채우면 3 시도 |
| V0-26 | 방식마다 비용 구조가 어떻게 다른가 | arm × 분량별 호출 수, 호출마다의 context 길이 분포(최대, P50, P95), 총 token, 두 구간의 e2e 시간, 저장 증가, 도구 호출. 같은 품질 [q*]에 이르는 비용 | E(기술), 같은 품질의 비용 비교는 D | 2. D 형식의 주장은 3 시도 |
| V0-27 | 과제 종류별 차이 | 과제 종류별 arm 순위와 차이, `revise`의 stale 비율, `transfer`의 lure 오답 비율 | A + B | 2. 3 시도 |
| V0-28 | 가장 강한 대조군: 같은 예산 상한에서 `np0`가 `agent`, `rag`, `ctx-compact`보다 나은가, 아니면 단순한 방식으로 충분한가 | 과제 종류별 정답률의 arm 쌍 차이, 보호 지표(다른 과제 종류가 나빠지지 않는가), 같은 품질의 비용 | A + B (비용은 D) | 2. 3 시도. 어느 결과도 Melete의 주장이 아니다 |
| V0-29 | 모델 층의 차이: 층 (ii)의 135M급과 1.7B급에서 어느 arm이 성립하고 어느 칸이 층 (i)과 달라지는가 | arm별 성립 여부(형식 준수율, 도구 호출 형식 준수율, 해당 없음의 이유), 같은 단계 비율에서의 곡선 비교 | E | 2 |
| V0-30 | host 재현(Product): UJ0 ① ~ ⑦이 host에서 핵심 6 arm × 분량 3단계 × 과제 4종 × 모델 세 종(층 (i)은 served W 8,192)으로 처음부터 끝까지 돈다 | 자동 E2E 스크립트의 완주 기록, 실측 소요 시간, 새 디렉터리에서 재현 절차를 따른 기록 | C | 1 (Product 확인) |

**H-SAMPLE·H-COMPUTE와의 관계.** P0는 헌장 [01-intent-and-charter.md](/home/jimmy/repos/full-continual-learning/docs/01-intent-and-charter.md) §4의 두 명제를 시험하지 않는다. 두 명제는 학습하는 모델의 성질이고, P0의 비용 곡선(V0-26)은 그 명제를 시험할 때 쓰는 Transformer 쪽 기준선이다.

### 7.2 판정 규칙의 형식과 확정 시점

판정 규칙은 형식만 이 문서에 둔다. 대괄호 값(최소 효과 [δ], 한도 [ε], 품질 수준 [q], [q*], seed 수 [n_seed], 다중 비교 방법, bootstrap 반복 수 [B_boot], 허용오차, 「무너짐」의 기준)은 P0-T36에서 dev pilot의 분산으로 처음 정해 봉인 manifest에 쓰고 사용자가 승인한다. 봉인 hash의 시각이 sealed cohort 생성 기록보다 앞서야 하고, 결과를 본 뒤 값을 고치지 않는다. 고치면 새 gate_id를 만들고 이전 gate는 FAIL이나 INCONCLUSIVE로 남긴다.

| 형식 | 쓰는 곳 | 규칙 |
|---|---|---|
| A 대조 우위형 | arm 하나가 다른 arm보다 낫다는 주장 | 정보 원천 world 단위 paired bootstrap 95% 구간의 하한이 0을 넘고 평균 차이가 [δ]를 넘으면 PASS |
| B 보호형 | 함께 지켜야 하는 지표(다른 과제 종류, 무관 과제의 유지) | 같은 방식의 구간의 하한이 −[ε]보다 크면 통과. 하나라도 어기면 평균 향상으로 상쇄하지 않고 FAIL |
| C 계약형 | 상태, 장부, 누수, 경로, 분리의 계약 | 사전에 나열한 검사 항목이 전부 PASS(통계 없음. 효용 판정이 아니다) |
| D 비용–품질형 | 같은 품질에서의 비용 비교 | 사전 지정 품질 [q*]에서 비용(호출, token, 과제 구간 시간 가운데 manifest가 고른 것) 차이의 구간 하한이 0을 넘고 품질은 대조 대비 −[ε] 이내. 과제 종류별로도 방향이 같아야 한다 |
| E 기술형 | 기준선 곡선, 층 비교, 바닥 보고 | 판정을 내리지 않고 효과 크기, 구간, 실패 사례를 보고한다. 문구는 「관찰했다」까지 |

- **통계 단위.** 정보 원천 world(하나의 D와 그 Q 묶음)가 독립 표본 단위다. 한 world 안의 질문 반복은 독립 표본으로 세지 않는다. 구조 family와 과제 종류별 층화를 유지한다. 필요한 world 수는 dev pilot의 world 단위 차이의 표준편차로 가늠하고 값은 봉인 전에 정한다(D-05).
- **결과 상태.** PASS / FAIL / INCONCLUSIVE / BLOCKED / NOT RUN([08-evaluation.md](/home/jimmy/repos/full-continual-learning/docs/08-evaluation.md) §8). 통계적으로 유의하지 않음은 동등성이 아니다.
- **등급 3을 시도하려면** 그 주장이 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §3의 조건을 모두 채워야 한다: 봉인 manifest, fresh locked cohort, 같은 예산 상한의 대조(§4.2), 구조 family 2종 이상(lure 포함, §3.2), 사전 명세 충분 seed, 독립 검토. 하나라도 못 채우면 그 주장은 등급 2다. sealed readout을 P0 종료 gate에 넣을지는 D-18이다.
- **문구.** 「이 정보 원천, 이 모델, 이 분량 단계, 이 seed 집합에서」라는 범위 태그를 붙인다. 「schema가 형성됐다」, 「schema 이득」, 「Melete가 낫다」, 「학습 한계를 넓혔다」는 P0의 어떤 결과에도 쓰지 않는다.

### 7.3 2026-11-18판 V0-1 ~ V0-17의 대응

이전 판의 번호는 같은 번호로 다른 뜻을 주지 않는다. 「유지」는 이번 판에 새 번호로 이어진다는 뜻이다.

| 이전 번호 | 이전 판에서 검증하던 것 | 처리 | 지금의 자리 |
|---|---|---|---|
| V0-1 | schema 형태 기억 대 사례·검색 기억(2×2 표면/구조) | P1 이후로 이동 | B Schema(2026-11-22 기록 §5)와 P1의 같은 기반 비교. P0의 `transfer` 과제(V0-27)는 원인을 가르지 않는다 |
| V0-2 | 분해 기억 대 단일 기억(ABA) | P1 이후로 이동 | TR-1의 장기 유지(2026-11-22 기록 A3), P3 |
| V0-3 | context gating과 wrong-schema swap | P1 이후로 이동 | B Schema의 인과 개입, context switch(P1 v0, P3) |
| V0-4 | 생명주기 판정(update 대 create) | P1 이후로 이동 | context switch와 형성(P3), N-4, D-57 |
| V0-5 | version 계보와 되돌리기 | P1 이후로 이동 | schema store의 version 계약(P1, P4). P0에서는 `np0` state의 저장·복원이 V0-21에 들어 있다 |
| V0-6 | 보존 예산 아래 eviction | P1 이후로 이동 | schema store(P4) |
| V0-7 | source 삭제 계약 | 유지(넓힘) | V0-22. NP state 한정에서 모든 arm의 state로 넓혔다 |
| V0-8 | 익숙함 기반 경로 선택(H-COMPUTE의 NP판) | P1 이후로 이동 | system 1/2의 계산 배분(P2) |
| V0-9 | 적은 사례의 성급한 일반화와 수정(H-SAMPLE의 NP판) | P1 이후로 이동 | TR-1 A1(목표 성능까지의 정보), P1 ~ P2 |
| V0-10 | 관심·수준 admission | P1 이후로 이동 | 선택적 조절(P3) |
| V0-11 | Sleep-NP | P1 이후로 이동 | §11.5 |
| V0-12 | 발견(ET-0) | P1 이후로 이동 | §11.1. ET-0 도구 준비는 P1 ~ P2. 가정(D-48 추천안) |
| V0-13 | 잠재 artifact(NP-1) | P1 이후로 이동 | §11.6. `np1`은 선택 arm으로 남지만 저장·재적재·합성 시험은 이월 |
| V0-14 | (선택) frozen LLM 내부 schema 중첩 관찰 | P1 이후로 이동(선택) | §11.3 |
| V0-15 | ET-3p 절차 완주 | P1 이후로 이동 | §11.4, P4 |
| V0-16 | P1 base급(135M급)에서 NP-1 성립 | 유지(넓힘) | V0-29. NP-1 하나에서 모든 arm의 성립 여부로, 135M급 하나에서 135M급과 1.7B급으로 넓혔다 |
| V0-17 | 생성물과 관측의 분리 | 계약 부분은 유지, 효용 부분은 P1 이후로 이동 | 계약은 V0-24. 고착과 drift(효용)는 B Schema와 P3 |

## 8. 실행 행렬

**ESTIMATE / NOT RUN.** 이 절의 수는 실행한 결과가 아니라 계획용 규모다. world 수와 seed 수는 봉인 manifest의 값이 아니다. 봉인 값은 dev pilot의 분산으로 P0-T36에서 처음 정하고 사용자가 승인한다. 금액과 GPU-시간은 쓰지 않는다. 비용은 [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md)가 이 행렬의 호출 수와 token을 받아 계산한다(P10 / P50 / P90). 행 단위의 표는 [p0-exec-matrix.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/p0-exec-matrix.tsv)이고, 아래 §8.2는 그 표를 단계 × 모델 층의 묶음으로 합친 것이다.

### 8.1 읽는 법과 TSV 열의 뜻

TSV의 열은 2026-11-18판 [exec-matrix.tsv](/home/jimmy/repos/full-continual-learning/research/2026-11-18-blueprint-et-design/exec-matrix.tsv)의 23열을 그대로 쓰고 `arm`, `volume_tier`, `task_type`, `model_layer`의 4열을 더했다(27열). **한 줄은 단계(gate / dev / sealed) 안에서 arm × 분량 × 과제 × 모델 층의 한 조합이다.** 과제 종류가 `na`인 줄은 그 조합의 투입 구간이다. 투입은 네 과제 종류가 함께 쓰므로 한 줄로 따로 적었다. 생성 스크립트는 같은 폴더에 두지 않았고 아래 가정(§8.3)으로 다시 만들 수 있다.

| 열 | P0(시험대)에서의 뜻 |
|---|---|
| `run_id` | `P0-R17`부터 `P0-R901`까지. 이전 판의 `P0-R01` ~ `R16`과 겹치지 않는다 |
| `suite_or_run` | 단계. `TR-1B 종료 gate (host, UJ0)`, `TR-1B dev pilot`, `TR-1B sealed readout (D-18)` |
| `model_class` | 모델 급과 후보, 형식(GGUF 4-bit 또는 HF) |
| `where` | `host`, `노트북`, `runcrate` |
| `worlds_low` / `base` / `high` | 정보 원천 world(하나의 D와 그 Q 묶음)의 수 |
| `arms` | 언제나 1(한 줄은 arm 하나) |
| `checkpoints` | 과제 줄은 1(마지막 과제 한 번), 투입 줄은 0 |
| `probes_per_checkpoint` | 과제 줄은 과제 종류 하나의 질문 수(gate 3, dev와 sealed 6), 투입 줄은 0 |
| `llm_calls_*`, `tokens_in_*`, `tokens_out_*` | 그 줄의 구간에서 쓰는 LLM 호출과 token의 합(world 수를 곱한 값). low / base / high는 world 수와 호출당 token 불확실성(×0.8 / ×1.0 / ×1.4)을 함께 바꾼 계획 범위다. 통계적 분위수가 아니다 |
| `note` | 구간, served W, arm의 호출 구조, 불가·해당 없음의 이유, 초과 분량의 배수 |
| `exp_items_per_world_base` | base 규모에서 D의 조각 수 |
| `queries_per_world_base` | 과제 줄의 질문 수, 투입 줄은 0 |
| `embed_calls_base` | base 규모의 임베딩 호출 수(LLM 호출과 따로) |
| `arm` | §4의 arm 이름 |
| `volume_tier` | `in`, `near`, `over`(§3.3) |
| `task_type` | `na`(투입 구간), `recall`, `combine`, `revise`, `transfer`(§3.4) |
| `model_layer` | `i-8b`, `ii-135m`, `ii-1.7b`(§6) |

해당 없는 칸은 0이다. `ctx-full`의 `over` 줄은 불가라서 호출이 0이고, `ii-135m`의 `agent` 줄은 해당 없음(가정, §6.2)이라서 호출이 0이다. 둘 다 `note`에 이유가 있다.

### 8.2 묶음 요약 (base 규모)

| 행 | 단계 | 모델 층 | 위치 | 행 수 | arm 수 | worlds low / base / high | D의 조각 수 in / near / over (base) | 호출 low / base / high | 입력 token (base) | 출력 token (base) | 임베딩 (base) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| P0-R17 ~ R106 | 종료 gate | i-8b (served W 8,192) | host | 90 | 6 | 1 / 1 / 2 | 21 / 70 / 164 | 1,388 / 1,388 / 2,787 | 1,267,262 | 66,752 | 291 |
| P0-R107 ~ R196 | 종료 gate | ii-135m | host | 90 | 6 | 1 / 1 / 2 | 21 / 70 / 164 | 1,146 / 1,146 / 2,303 | 582,138 | 35,865 | 291 |
| P0-R197 ~ R286 | 종료 gate | ii-1.7b | host | 90 | 6 | 1 / 1 / 2 | 21 / 70 / 164 | 1,388 / 1,388 / 2,787 | 1,267,262 | 66,752 | 291 |
| P0-R287 ~ R451 | dev pilot | i-8b | runcrate | 165 | 11 | 10 / 20 / 40 | 82 / 279 / 1,311 | 100,347 / 312,524 / 1,072,708 | 198,698,656 | 17,699,120 | 104,640 |
| P0-R452 ~ R541 | dev pilot | ii-135m | 노트북 | 90 | 6 | 10 / 20 / 40 | 21 / 70 / 328 | 13,927 / 39,494 / 125,548 | 20,761,892 | 1,248,032 | 9,820 |
| P0-R542 ~ R631 | dev pilot | ii-1.7b | runcrate | 90 | 6 | 10 / 20 / 40 | 21 / 70 / 328 | 18,507 / 48,974 / 145,788 | 47,632,052 | 2,412,080 | 9,820 |
| P0-R632 ~ R721 | sealed readout | i-8b | runcrate | 90 | 6 | 40 / 80 / 160 | 82 / 279 / 1,311 | 180,708 / 546,736 / 1,835,312 | 396,015,232 | 22,828,480 | 139,520 |
| P0-R722 ~ R811 | sealed readout | ii-135m | 노트북 | 90 | 6 | 40 / 80 / 160 | 21 / 70 / 328 | 55,708 / 157,976 / 502,192 | 83,047,568 | 4,992,128 | 39,280 |
| P0-R812 ~ R901 | sealed readout | ii-1.7b | runcrate | 90 | 6 | 40 / 80 / 160 | 21 / 70 / 328 | 74,028 / 195,896 / 583,152 | 190,528,208 | 9,648,320 | 39,280 |

- 합계(base): 호출 약 1.31M, 입력 token 약 0.94B, 출력 token 약 59M. 범위(low / high): 호출 약 0.45M / 4.27M.
- dev pilot의 층 (i) 묶음만 선택 arm 5개(`np1`, `np2`, `insight`, `concept`, `ctx-trunc`)를 포함한다. sealed readout은 핵심 6 arm만 돈다.
- 층 (ii)의 두 모델 가운데 P1이 쓰지 않는 쪽은 D-55가 정해진 뒤 sealed readout에서 뺄 수 있다(§9.4).
- `over`의 배수는 gate에서 2W로 고정하고, dev와 sealed에서 low / base / high를 2W / 4W / 8W로 둔다. 그래서 `over` 줄의 low와 high는 조각 수도 다르다.

### 8.3 호출·token 가정 (ESTIMATE)

조각 1개의 평균 길이는 100 token, 질문 1개의 system prompt와 질문은 200 token, 답은 40 token으로 두었다. W는 그 run의 served 한도다.

| arm | 투입 구간 (world당) | 과제 구간 (질문당) | 근거 |
|---|---|---|---|
| `base` | 없음 | 1호출, 입력 200, 출력 40 | |
| `ctx-full` | 없음(버퍼) | 1호출, 입력 D + 200, 출력 40. `over`는 불가 | prompt prefix 캐시를 쓰면 질문 사이에 D의 처리가 재사용되지만 넣지 않았다(보수적) |
| `ctx-compact` | 묶음(0.25W)마다 1호출, 입력 300 + 요약 상한(0.05W) + 묶음, 출력 요약 상한 | 1호출, 입력 200 + 요약 상한, 출력 40 | |
| `rag` | 조각마다 임베딩 1회 | 임베딩 1회와 1호출, 입력 200 + 8 × 100, 출력 40 | |
| `agent` | 묶음마다 2호출. 입력 (1,500 + 묶음) + 1,800, 출력 0.3 × 묶음 + 100 | 6 step, step당 입력 평균 2,850(도구 설명, 질문, 누적 도구 결과), 출력 100 | step 상한과 노트 비율은 dev에서 정한다 |
| `np0` | 조각마다 3.5호출, 입력 합 1,235, 출력 합 80 | 3.1호출, 입력 합 1,480, 출력 합 135 | 이전 판 §10.4의 suite S-A 가정에서 Sleep을 뺐고 조각이 길어진 만큼 입력을 늘렸다 |
| `np1` (선택) | 조각마다 2 forward, 입력 700 | 2 forward, 입력 800, 출력 40 | 이전 판 §10.4 |
| `np2` (선택) | 조각마다 1 forward, 입력 300 | 1 forward, 입력 300, 출력 40 | 이전 판 §10.4 |
| `insight` (선택) | 조각마다 1호출, 입력 500, 출력 200, 임베딩 1 | 1호출, 입력 700, 출력 40, 임베딩 1 | 이전 판 §10.4의 계열 대조 |
| `concept` (선택) | 조각마다 1호출, 입력 450, 출력 150, 임베딩 1 | 1호출, 입력 650, 출력 40, 임베딩 1 | 같음 |
| `ctx-trunc` (선택) | 없음 | 1호출, 입력 min(D, 0.85W) + 200, 출력 40 | |

### 8.4 host에서 긴 context 호출이 걸리는 시간 (ESTIMATE, NOT RUN)

처리량은 가정이다. 8B 4-bit GGUF의 CPU 실행은 입력 100 / 60 / 30 token/s, 출력 8 / 5 / 3 token/s(낙관 / 중간 / 비관)로 2026-11-18판의 가정을 그대로 썼다. 1.7B급 HF의 CPU 실행은 입력 300 / 150 / 60, 출력 5 / 3 / 1.5(같은 출처), 135M급 HF의 CPU 실행은 입력 3,000 / 1,500 / 600, 출력 40 / 25 / 10으로 새로 두었다(근거 없는 어림, 실측 대상). 긴 context에서 token당 attention 비용이 늘어 처리량이 떨어지는 효과와 prompt prefix 캐시 효과는 넣지 않았다. 실측은 P0-T25에서 한다.

**호출 하나: `ctx-full`의 `near` 질문 1개(입력 0.85W).**

| 모델과 served W | 입력 token | 입력 처리 낙관 / 중간 / 비관 | 메모 |
|---|---|---|---|
| 8B GGUF, W 32,768 (readout과 같은 한도) | 약 27,900 | 약 4.6 / 7.7 / 15.5분 | KV cache는 모델 구성(층 수, KV head 수, head 차원)으로 어림하면 수 GB급이다. 구성 값은 이 작업에서 확인하지 않았다. host의 메모리 압박 때문에 gate는 이 한도로 돌리지 않는다 |
| 8B GGUF, W 8,192 (host gate) | 약 7,000 | 약 1.2 / 1.9 / 3.9분 | D-64 |
| 1.7B HF CPU, W 8,192 | 약 7,000 | 약 0.4 / 0.8 / 1.9분 | |
| 135M HF CPU, W 8,192 | 약 7,000 | 약 0.04 / 0.08 / 0.19분 | |

질문마다 출력 40 token이 더해진다(8B에서 약 5 ~ 13초). 질문을 같은 D 위에서 연달아 던질 때 prefix 캐시가 맞으면 D의 처리는 world당 한 번으로 줄 수 있다. 이 효과는 P0-T25에서 잰다.

**host 종료 gate 전체(P0-R17 ~ R286을 직렬로).** 아래는 TSV의 token 합을 위 처리량으로 나눈 값이다.

| 규모 | 낙관 | 중간 | 비관 |
|---|---|---|---|
| low (world 1, token ×0.8) | 약 8.8시간 | 약 14.9시간 | 약 29.9시간 |
| base (world 1) | 약 11.0시간 | 약 18.6시간 | 약 37.4시간 |
| high (world 2, token ×1.4) | 약 30.9시간 | 약 52.1시간 | 약 104.7시간 |

base·중간의 층별 내역은 층 (i) 약 9.6시간, 층 (ii) 135M급 약 0.5시간, 1.7B급 약 8.5시간이다. arm별로는 `agent`(층 (i) 약 4.9시간)와 `np0`(약 3.1시간)가 대부분이다. 종료 gate는 효용 판정이 아니라 전체 여정이 실제로 끝까지 도는지의 확인이다. [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md) §6.4는 같은 token 합에 호출마다의 고정 지연과 가정의 분포를 더해 gate 1회의 벽시계를 17.2 / 28.6 / 54.4시간(P10 / P50 / P90, ESTIMATE)으로 추정하며, 일정에는 그 값을 쓴다. P0-T25의 실측으로 base 규모가 하룻밤을 크게 넘으면 gate의 world 크기(조각 수)와 질문 수를 줄인다. 이때 줄이는 것은 규모이며 단계(① ~ ⑦), 핵심 arm, 분량 단계, 과제 종류는 줄이지 않는다.

### 8.5 2026-11-18판 P0-R01 ~ R16의 대응

| 이전 행 | 이전 판에서 | 처리 | 지금의 자리 |
|---|---|---|---|
| P0-R01 | UJ0 종료 gate, NP-0 경로(suite S-A 소형 + Sleep) | 유지(새 행으로) | P0-R17 ~ R106. Sleep 부분은 §11.5로 이월 |
| P0-R02 | UJ0 종료 gate, NP-1 경로(소형 HF) | 없앰(gate에서) | `np1`은 선택 arm으로 dev pilot의 층 (i) 묶음(P0-R287 ~ R451) 안에만 있다 |
| P0-R03 | UJ0 종료 gate, 발견 run 소형(suite S-B) | P1 이후로 이동 | §11.1 |
| P0-R04 | UJ0 종료 gate, ET-3p 소형 | P1 이후로 이동 | §11.4 |
| P0-R05 | suite S-A dev pilot, 핵심 arm | 유지(새 행으로) | P0-R287 ~ R631 |
| P0-R06 | suite S-A dev pilot, 절제·개입 arm | P1 이후로 이동 | §4.4의 이동한 arm |
| P0-R07 | suite S-B dev pilot | P1 이후로 이동 | §11.1 |
| P0-R08 | suite S-A sealed readout, 핵심 arm | 유지(새 행으로) | P0-R632 ~ R901 |
| P0-R09 | suite S-A sealed readout, 절제·개입 arm | P1 이후로 이동 | §4.4 |
| P0-R10 | suite S-B sealed readout | P1 이후로 이동 | §11.1 |
| P0-R11 | suite S-C | P1 이후로 이동 | §11.2 |
| P0-R12 | suite S-D (선택) | P1 이후로 이동(선택) | §11.3 |
| P0-R13 | 135M급 base 일치 확인(NP-1) | 유지(넓혀서 새 행으로) | 층 (ii) 135M급의 세 묶음(P0-R107 ~ R196, R452 ~ R541, R722 ~ R811) |
| P0-R14 | NP-1 artifact 저장·재적재·합성 | P1 이후로 이동 | §11.6 |
| P0-R15 | ET-3p 정식 | P1 이후로 이동 | §11.4 |
| P0-R16 | 복제 모델 소규모 재현(선택) | P1 이후로 이동 | 다른 계열 모델의 복제는 P5 |

### 8.6 이 표가 말하지 않는 것

- runcrate와 노트북의 처리량, GPU 종류, 동시성, 비용은 이 문서가 정하지 않는다([15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md)). runcrate 행에도 prefix 캐시 효과를 넣지 않았다. `ctx-full`과 `agent`의 입력 token은 같은 내용을 호출마다 다시 넣는 것으로 셌으므로 캐시를 쓰면 실제 계산은 크게 줄 수 있고, 이 표는 그 점에서 보수적이다. 단 다섯 값의 「총 사용 token」은 논리 token이므로 캐시와 무관하게 이 표의 방식으로 센다(§5.1).
- dev pilot의 반복 실행(난이도 조정, prompt 조정)은 dev 묶음의 반복이며 횟수는 §9.1 작업 표의 계획 실행 횟수에 있다.
- 층 (ii)의 W와 1.7B급 모델이 정해지기 전에는 층 (ii) 행의 token 수가 바뀐다. 정보 원천(D-56)과 조각 길이가 정해지기 전에는 모든 행의 token 수가 바뀐다.

## 9. 작업 표, 종료 gate의 상세, 절삭 순서

**PROPOSAL / ESTIMATE.** P0는 작업 단위까지 쓴다. 소요 시간(h)은 그 작업의 작업 시간 추정이며 사용자 승인 대기와 run 대기를 뺀 값이다. 합계 약 286시간은 작업 시간의 합이지 벽시계가 아니다. 계획 실행 횟수는 그 작업에서 run을 반복하는 횟수의 계획치다. 호스트 메모리 압박 때문에 무거운 실행(T25, T34, T39의 gate 실행)은 한 번에 하나씩 직렬로 돌린다. 「재사용: P1-Txx 설계」는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §5 P1의 같은 번호 작업의 설계를 그대로 쓰고 P0가 더하는 것만 적는다는 뜻이다(P1-T01·T02·T03·T06·T07·T10·T12는 P0가 먼저 구현하고 P1이 다시 쓴다. MD-1202-H).

### 9.1 작업 표

| 작업 | 제목과 내용 | 완료 판정 | 시간 (h) | 위치 | 계획 실행 횟수 | 담당 |
|---|---|---|---|---|---|---|
| P0-T22 | 계약: 용어·시계·source 경계·장부 필드. 재사용: P1-T01 설계. P0 추가: 두 구간의 시계, 호출마다의 context 길이 필드, 도구 호출 원장 필드, origin 태그(observed / generated / derived) | 시계 혼동 금지와 구간 경계마다 실패하는 테스트가 있고, 용어 표(동화·조절·형성 포함, MD-1202-Q)가 문서에 있다 | 6 | host | 1 | 워커 |
| P0-T23 | 계약: 평가. 재사용: P1-T02 설계. P0 추가: D와 Q의 분할, 과제 4종의 서식, 응답 범주, 바닥과 천장 조건, 오염 probe 규격 | 무정보 learner(상수·무작위)가 evaluator에서 chance 수준이고 oracle 누수 audit이 0건이다 | 8 | host | 1 | 워커 |
| P0-T24 | 계약: 예산·장부·arm manifest. 재사용: P1-T03 설계. P0 단위는 호출, token, 임베딩, 도구 호출, 저장 bytes, 두 구간의 wall. arm 정의표(§4)와 예산 허용오차 | arm 정의표와 허용오차가 hash로 고정되고, 상한을 넘거나 장부가 어긋난 실행을 evaluator가 INVALID로 거부하는 테스트가 있다 | 8 | host | 1 | 워커 |
| P0-T25 | spike: 모델·backend·host 처리량. 층 (i) GGUF와 층 (ii) 두 모델의 CPU 처리량(짧은 context와 0.85W context), prefix 캐시 효과, 결정성 잡음 ν, 각 모델의 served W, 도구 호출 형식 준수율과 요약·판정 형식 준수율, host에 torch·transformers CPU 빌드 설치 | 실측 표가 기록되고 §8.4의 가정이 실측으로 바뀌며, `ii-135m`의 `agent` 행을 열지 닫을지의 근거가 있고, D-19·D-55·D-63이 사용자 결정 요청으로 올라가 있다. 결정 전에는 이미 있는 가중치와 설정 확인만 한다. runcrate 실측은 사용자 비용 승인 뒤에만 | 12 | host, 노트북 (승인 시 runcrate) | host 4, 노트북 1, runcrate 0 ~ 2 | 워커, 사용자(승인) |
| P0-T26 | 정보 원천 생성기 확대. 재사용: P1-T06 설계. P0 추가: 분량 3단계까지 키우는 법(§3.7), 관계 그래프, 수정 사건, 방해 조각, 문서형 renderer, 과제 4종 생성과 근거 조각 목록, 구조 family 2 후보 | seed에서 같은 hash로 결정론 재생, 과제마다 근거 조각 목록, 분량 단계별 식별 가능 과제 비율 보고, 누수 audit 0건, `base`의 바닥 확인 | 28 | host | 5 | 워커 |
| P0-T27 | 뼈대 E2E(walking skeleton). 재사용: P1-T07 설계. 실제 frozen LLM으로 `base`와 `ctx-full`이 UJ0 ① ~ ④와 ⑥을 한 줄기로 돈다 | mock 없이 실제 가중치로 돈 E2E 스크립트의 원장 기록, 재시작 전후 프로세스 ID 변경, 다섯 값이 원장에서 계산된 보고서, `ctx-full`의 `over` 불가 기록 | 14 | host | 3 | 워커 |
| P0-T28 | `ctx-compact`와 `rag` arm | 같은 CLI에서 `--arm`만 바꿔 돌고, 요약 version과 색인이 state에 남으며, arm이 T24 정의와 일치함을 검사하는 테스트가 PASS한다 | 16 | host | 3 | 워커 |
| P0-T29 | `agent` arm과 도구 sandbox. 실행 디렉터리 한정 파일 쓰기·읽기·목록·어휘 검색·자기 노트 RAG, step 상한, 도구 형식 오류 처리, 도구 호출 원장 | 층 (i)에서 UJ0 ② ~ ④가 돌고, sandbox 밖 접근 시험이 거부되며, 도구 호출과 LLM 호출이 원장에 따로 남는다. 간이판의 설계 차이가 기록돼 있다 | 28 | host, 노트북 | 5 | 워커 |
| P0-T30 | `np0` arm. 이전 판 NP-0에서 Sleep, 긴장 원장, 재조합을 뺀 사례·schema record, 인식, 생명주기, 규칙형 경로 선택, 보류 응답 | 같은 CLI에서 돌고 결정 trace가 남으며, 추상화 문장이 generated로 표시되고, arm이 T24 정의와 일치한다 | 32 | host, 노트북 | 5 | 워커 |
| P0-T31 | 상태 계약. 재사용: P1-T10 설계. 모든 arm의 state(버퍼, 요약, 색인, 파일, record)의 bundle manifest v0, 원자적 commit, 복원, revision mismatch 거부, 최소 상태 회귀 | save, runtime 종료, restore 뒤 같은 Q의 답이 장치별 허용오차 안에서 같고 회귀가 자동 테스트로 PASS한다(V0-21) | 12 | host | 3 | 워커 |
| P0-T32 | 정보의 수정·삭제 뒤 재평가(UJ0 ⑦). 철회 뒤 남은 조각을 같은 순서로 다시 넣어 arm state를 재구성한다(P1-T13의 원리와 같다) | V0-22의 검사가 PASS하고 UJ0 ⑦이 자동으로 돈다. 생성물이 있는 arm의 재생성 비결정성이 표시된다 | 10 | host | 3 | 워커 |
| P0-T33 | 평가 harness와 보고서. 재사용: P1-T12 설계. P0 추가: 다섯 값과 추가 장부 집계, 분량–품질·분량–비용 곡선, 과제 종류별 표, 응답 범주, 등급 문구 검사기 | 모든 arm이 같은 형식의 보고서를 내고 등급 필드가 찍히며, 금지 문구 검사기가 시험 문서에서 작동하고, dev 결과로 바닥과 천장 판정이 보고서에 있다 | 24 | host, runcrate(승인 시) | dev 3 ~ 5 | 워커 |
| P0-T34 | 모델 층 (ii). 135M급과 1.7B급에서 핵심 arm의 성립 여부와 곡선(V0-29). 이전 판 P0-T20을 넓힌 것 | 층 (ii) 두 모델의 arm별 성립 표(해당 없음의 이유 포함)와 gate 규모 곡선이 있고, D-55의 입력 자료가 정리돼 있다 | 12 | host, 노트북 | 2 ~ 3 | 워커 |
| P0-T35 | 선택 arm: `np1`, `np2`(D-16), `insight`, `concept`, `ctx-trunc` | 구현한 선택 arm이 T24 정의와 일치하고 dev pilot에서 돈다. 하지 않은 arm은 「없음」으로 보고한다 | 20 | host(소형 HF), 노트북 | 3 | 워커 |
| P0-T36 | 사전 명세와 봉인(D-05의 P0판). dev pilot(P0-R287 ~ R631)의 분산으로 primary 지표, 통계 방법, 다중 비교, [δ], [ε], [q], [q*], [n_seed], world 수, 허용오차, 「무너짐」 기준, 예산 상한을 manifest에 쓰고 구현자와 다른 reviewer의 검토와 사용자 승인 뒤 hash로 봉인한다 | 봉인 hash 시각이 sealed cohort 생성 기록보다 앞서고, 평가 코드가 hash 불일치 시 실행을 거부한다. 선행 조건: T27 ~ T33의 바닥·천장 통과 | 16 | runcrate·노트북(dev pilot), host | dev pilot 3 ~ 5 | 마스터(조정), 워커, 사용자(승인) |
| P0-T37 | sealed readout(D-18). 봉인 manifest대로 P0-R632 ~ R901을 한 번 실행하고 결과 상태, 등급 문구, 실제 비용(실패·취소 포함)을 기록한다 | 보고서가 manifest의 모든 지표를 상태와 함께 담고, 사후에 기준·subset을 바꾼 흔적이 없음을 원장이 보인다 | 12 | runcrate, 노트북 | 1 | 워커, 사용자(비용 승인) |
| P0-T38 | P1 접점(§10). 모델 군 어댑터 계약을 코드의 interface와 계약 테스트로 고정한다. 계약 테스트는 Transformer 군 arm으로 실제로 돌린다. `--group hope`·`melete`는 「P1부터」 오류를 낸다 | 계약 테스트 묶음이 모든 핵심 arm에서 PASS하고, P1이 같은 묶음을 그대로 쓸 수 있다는 문서가 있다. 가짜 군(mock)을 만들어 통과시키지 않는다 | 12 | host | 2 | 워커 |
| P0-T39 | 종료. UJ0을 host에서 핵심 6 arm × 분량 3단계 × 과제 4종 × 모델 세 종으로 끝까지 자동 실행(P0-R17 ~ R286), 재현 절차 문서(설치, 가중치 확보, 실행)를 새 디렉터리에서 그대로 따라 UJ0이 돌게 하고, 계약 테스트를 일괄 실행하고, self-feedback과 roadmap 재검토를 기록한다 | §9.3의 종료 gate 전 항목이 기록되거나, FAIL 항목이 §12.2의 분기에 올라가 있다 | 16 | host | 3 | 마스터(종료 선언), 워커, 사용자(승인) |

### 9.2 순서

T22 ~ T24 → T25 → (T26, T27) → (T28, T29, T30) → (T31, T32, T33, T38) → T34 → (T35, 선택) → T36(봉인) → T37 → T39. 가장 불확실한 작업은 셋이다. T29(agent loop가 작은 모델과 긴 분량에서 안정적으로 도는지), T26(한도 초과 분량까지 키우면서 식별 가능성과 바닥을 지키는지), T25(host의 긴 context 처리량이 gate를 하룻밤 안에 끝낼 수준인지).

### 9.3 종료 gate의 상세

다섯 항목의 틀은 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §5가 정의한다. 아래는 P0(시험대)의 상세다. 종료는 (1) ~ (5)가 모두 기록된 뒤에 선언한다.

1. **실제 인터페이스·실제 의존성 E2E.** host에서 실제 `fcl` CLI, 실제 frozen 공개 가중치 LLM, 실제 파일·색인·record 쓰기, 실제 디스크 저장, 실제 runtime 프로세스 재시작으로 UJ0 ① ~ ⑦을 끝까지 돈다. 범위는 P0-R17 ~ R286이다: 핵심 6 arm × 분량 3단계 × 과제 4종 × 모델 세 종(층 (i)은 served W 8,192. 층 (ii) 135M급의 `agent`는 P0-T25가 행을 열지 않으면 해당 없음과 그 이유를 기록). 자동 E2E 스크립트와 증거 원장 기록이 있어야 한다. mock만으로 돈 결과나 분리된 module 시험만 통과한 상태는 완료가 아니다(V0-30).
2. **앞 phase 회귀.** 없다(P0가 첫 phase). 이 UJ0이 뒤 모든 phase의 회귀 gate가 된다. P1부터는 HOPE(Sleep) 군과 Melete 군도 §10의 계약을 따라 UJ0을 통과해야 한다.
3. **자동 테스트(Contract).** 시계와 두 구간의 분리, 같은 조각 재전송 idempotency, 원자적 commit, 재시작 동등, 모델 revision mismatch 거부, 삭제 동등, 누수 audit(oracle 비노출, sandbox 밖 접근 거부), 예산 상한(어긋난 실행은 INVALID), 원장 합계와 보고서 합계의 일치, 생성물이 관측으로 승격되지 않음, 가중치 hash 불변, arm 동등 경로, P1 접점 계약 테스트(T38), manifest 봉인 검사, 등급 문구 검사기가 전부 PASS한다(V0-18 ~ V0-24).
4. **효용 readout 상태.** dev pilot(P0-R287 ~ R631)의 V0-25 ~ V0-29 각각의 결과 상태와 주장별 등급이 보고서에 있다. sealed readout(P0-R632 ~ R901)을 종료 gate에 넣을지는 D-18이다. 넣지 않으면 등급 2까지만 기록한다. 기준선 곡선은 무엇이 이기든 결과다. 다만 계약 항목이 FAIL이거나 바닥·천장 조건이 깨지면 P1 진입 대신 §12.2의 분기와 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §7을 따르고 사용자에게 보고해 결정을 받는다.
5. **self-feedback.** 의도한 방향인가 / 의도대로 구현됐는가 / 단계 기준을 충족하는가의 세 질문(B07)과 capability 표 재검토, roadmap 재검토를 기록한다.

종료 gate는 host에서 재현할 수 있어야 한다. runcrate는 대량 readout(dev pilot과 sealed의 일부) 전용이며 runcrate에서만 돈 결과는 gate 항목 (1)의 증거가 아니다.

### 9.4 범위 절삭 순서

일정이나 계산이 넘치면 아래 순서로 줄인다. 줄여도 등급은 오르지 않는다.

1. 선택 arm을 뺀다: `np2`, `np1`, `concept`, `insight`, `ctx-trunc`의 순서.
2. D-55가 정해지면 층 (ii)에서 P1이 쓰지 않는 모델의 sealed readout을 뺀다(gate와 dev는 남긴다).
3. `over`의 high 배수(8W)를 빼고 2W와 4W만 둔다.
4. sealed readout의 world 수와 seed 수를 줄인다. 이 경우 등급 3 시도를 포기하고 등급 2로 보고한다.
5. gate의 world 크기와 과제 종류당 질문 수를 줄인다(단계와 arm은 줄이지 않는다).

**절삭하지 않는 것:** 실제 CLI E2E, 핵심 6 arm(`base`, `ctx-full`, `ctx-compact`, `rag`, `agent`, `np0`), 분량 3단계, 과제 4종, 두 구간의 시간, 다섯 값, 층 (i)과 층 (ii)의 적어도 하나, 저장·복원, 수정·삭제 뒤 재평가, host 재현. 이것들은 UJ0과 TR-1B 시험대의 일부라서 빼면 P0가 전체 제품이 아니게 된다.

### 9.5 2026-11-18판 P0-T01 ~ T21의 대응

| 이전 작업 | 이전 판에서 | 처리 | 지금의 자리 |
|---|---|---|---|
| P0-T01 | 계약: 용어·시계·source 경계 | 유지 | P0-T22 |
| P0-T02 | 계약: 평가 | 유지 | P0-T23 |
| P0-T03 | 계약: budget·대조군 | 유지 | P0-T24 |
| P0-T04 | spike: frozen LLM, backend, 자원 | 유지(넓힘) | P0-T25. 도구 호출 형식과 긴 context 처리량을 더함 |
| P0-T05 | spike: NP-1 최소 hook | P1 이후로 이동 | `np1`이 선택 arm이 되어 P0-T35 안에서 필요할 때만. 잠재 artifact 시험은 §11.6 |
| P0-T06 | 세계 생성기(S-A, S-B, S-C) | 유지(S-A 부분), P1 이후로 이동(S-B, S-C) | P0-T26, §11.1, §11.2 |
| P0-T07 | 뼈대 E2E | 유지 | P0-T27 |
| P0-T08 | NP runtime과 arm | 유지(줄임) | P0-T30(`np0`), P0-T28(대조 arm) |
| P0-T09 | NP-1과 NP-2 구현 | P1 이후로 이동(선택으로 축소) | P0-T35 |
| P0-T10 | Sleep-NP | P1 이후로 이동 | §11.5 |
| P0-T11 | 상태 계약 | 유지(넓힘) | P0-T31. 모든 arm의 state |
| P0-T12 | 관찰과 인과 개입 | P1 이후로 이동 | B Schema의 인과 개입. `fcl diff`의 관찰은 P0-T33에 남음 |
| P0-T13 | 평가 harness와 보고서 | 유지 | P0-T33 |
| P0-T14 | source 철회·수정 | 유지(넓힘) | P0-T32 |
| P0-T15 | 발견 run(ET-0) | P1 이후로 이동 | §11.1 |
| P0-T16 | 사전 명세와 봉인 | 유지 | P0-T36 |
| P0-T17 | sealed readout | 유지 | P0-T37 |
| P0-T18 | ET-3p 구현과 실행 | P1 이후로 이동 | §11.4, P4 |
| P0-T19 | 탐색 suite(S-C, S-D) | P1 이후로 이동 | §11.2, §11.3 |
| P0-T20 | 135M급 base 일치 확인 | 유지(넓힘) | P0-T34 |
| P0-T21 | 종료 | 유지 | P0-T39 |
| (없음) | | 새로 둠 | P0-T29(`agent`와 sandbox), P0-T38(P1 접점) |

## 10. P1 접점: 모델 군이 따라야 하는 계약

**PROPOSAL.** P1부터 HOPE(Sleep) 군과 Melete 군이 같은 시험대에 들어온다(MD-1202-A, H). 그 두 군의 구성, `hope`·`hope-nosleep`·`mel-full`과 `mel-` 절제 arm, 재현 수준은 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md)가 정의한다. 이 절은 어떤 군이든 TR-1B 시험대에 들어오려면 지켜야 하는 계약만 정한다. P0는 이 계약을 Transformer 군으로 실제로 구현하고 계약 테스트로 고정한다(P0-T38). P1은 같은 계약 테스트를 자기 군으로 통과해야 한다.

### 10.1 계약 표

| 계약 | 내용 | P0에서의 구현 | P1의 군이 더하는 것 |
|---|---|---|---|
| 군과 기반의 선택 | `fcl session start --group <군> --base <모델 id> --arm <arm>`. session manifest에 군, 기반 revision, arm, 설정 hash를 남긴다 | `--group transformer`만 받는다 | 군의 재현 수준(공식 구현이 없을 때 논문에서 어디까지 옮겼는가), 얹은 기제의 목록과 설정 |
| 정보 투입 | `fcl experience add`로 조각을 시간순으로 넣는다. 조각 서식은 root ID(내용 hash), 순서, 시각, 종류, 본문 | 모든 arm이 같은 서식 | 투입 동안의 online 학습(빠른 level 갱신, schema store 쓰기, context switch 판정). 투입이 끝났다는 표시 전에 Sleep을 돌리면 그 비용은 투입 구간에 들어간다 |
| 과제 | 투입이 끝난 뒤 `fcl task`로 같은 Q 묶음을 준다. 답은 필드 형식과 응답 범주(답, 보류, 되묻기, 불가)로 돌려준다 | 응답 범주 가운데 되묻기는 P0에 없다(`np0`의 보류가 가장 가까운 무학습 대응) | 되묻기 응답(모름 표시, 가장 비슷한 schema에 근거한 추정, 확인 질문, CORE-5). 되묻기의 채점 규칙은 D-65. 되묻기 뒤에 사용자의 답을 받아 새 schema를 만드는 순서는 가정(D-57 추천안)이며 TR-1B의 기본 절차에는 넣지 않는다 |
| 장부 | §5의 다섯 값과 추가 장부를 같은 필드로 남긴다. 「LLM 호출」은 모델에 보낸 요청 1건이다 | Transformer 군의 호출 | 학습 쪽 칸(2026-11-22 기록 §3): optimizer step, forward·backward와 FLOPs 추정, 요청 하나 안의 loop 수와 depth(CORE-6), Sleep의 호출·시간·장치 사용 시간, schema store의 층별 크기(상주·내린 것·보관)와 내리기·올리기의 횟수와 지연, 되묻기 수 |
| e2e 시간 | 투입 구간과 과제 구간을 따로 잰다. 가정(D-53 추천안) | runtime의 단조 시계 | 투입 구간 안의 학습 시간과 Sleep 시간을 하위 항목으로 따로 보인다 |
| 상태 저장·복원 | `fcl save`, runtime 종료, 재시작, `fcl restore` 뒤 같은 Q에 같은 답(장치별 허용오차). revision 불일치면 거부 | arm state의 bundle manifest | 가중치 변화량, 빠른 state, optimizer moment, schema store의 세 층을 manifest에 넣는다 |
| 정보의 수정·삭제 | `fcl source retract`·`replace` 뒤 재평가 | 남은 조각을 다시 넣어 재구성 | 가중치에 통합된 뒤의 삭제는 재투입 재구성이 비싸거나 불완전할 수 있다. 무엇을 보장하는지 범위를 보고서에 적는다(P1의 상한은 docs/09) |
| 결정성과 원장 | 같은 입력, 같은 seed, 같은 장치에서 같은 답과 같은 장부. 증거 원장에 run ID, hash, 환경, 실제 비용 | V0-18, V0-20 | 학습 seed와 데이터 순서 |
| evaluator 분리 | 정답과 근거 목록은 evaluator에만 있다 | V0-19 | 학습 자료에도 sealed 정답이 들어가지 않았다는 audit |

### 10.2 비교의 규칙 (MD-1202-I)

- Melete의 이득은 (i) 같은 기반의 HOPE(Sleep), (ii) 같은 기반의 Transformer 방식(그 기반에서 되는 arm)과 비교해 주장한다. (iii) P0 층 (i)의 강한 frozen LLM 기준선은 참고선이다. 다른 기반끼리의 비교를 통제된 architecture 비교라고 쓰지 않는다(2026-11-22 기록 §2).
- 그래서 P1의 같은 기반 비교는 P1의 기반과 같은 층 (ii) 모델에서 이 문서의 Transformer arm을 다시 돌린 결과를 쓴다. 층 (ii)에서 해당 없음인 arm(예: 135M급의 `agent`, 가정)은 비교에서 빠지고, 그 사실을 보고서에 적는다.
- 비모수 schema 기억(`np0`)은 제품의 대역이 아니라 대조군이다. 「모든 phase에 모든 feature가 NP 대역 또는 학습 모듈로 있다」는 이전 판의 원칙은 없앴다.
- 같은 정보, 같은 계산·저장 예산의 장부는 2026-11-22 기록 §3의 계약을 따른다(§5.3). 학습하는 군의 투입 구간 비용을 「학습이라 따로」로 빼지 않는다.

### 10.3 P1이 다시 쓰는 것

| P0가 먼저 만든 것 | P1이 이어받아 더하는 것 |
|---|---|
| P0-T22(재사용: P1-T01 설계) 용어·시계·장부 필드 | 학습 시계(optimizer step, CMS level, Sleep)와 store 층별 크기 필드 |
| P0-T23(P1-T02) 평가 계약 | 같은 기반 비교의 split, TR-1A(배포 전 학습 비교)의 학습 자료와 평가 자료의 분할. 가정(D-52 추천안) |
| P0-T24(P1-T03) 예산·arm manifest | `hope-`·`mel-` arm의 정의와 같은 상한 |
| P0-T26(P1-T06) 정보 원천 생성기 | 같은 생성기를 그대로 쓴다. B Schema의 environment·knowledge 쌍 과제를 더한다 |
| P0-T27(P1-T07) 뼈대 E2E | 같은 경로에 두 군의 어댑터 |
| P0-T31(P1-T10) 상태 계약 | 가중치 변화량, 빠른 state, schema store 세 층 |
| P0-T33(P1-T12) 평가 harness | 세 군을 한 보고서에 나란히, 같은 기반 비교와 참고선을 구분해 표시 |
| P0-T38 P1 접점 계약 테스트 | 두 군이 같은 묶음을 통과 |

## 11. 이월 설계

**PROPOSAL / NOT RUN.** 아래는 2026-11-18판에서 P0 범위였으나 이번 재편으로 빠진 설계의 요약이다(MD-1202-G). 한 단락씩 줄였고 상세는 이전 판 [18-poc-nonparametric.md (d8f5ccd)](https://github.com/jimmylegendary/full-continual-learning/blob/d8f5ccd26804f7bdebb8077f531d19a3c36cc21b/docs/18-poc-nonparametric.md)의 해당 절에 있다. 어느 phase에서 쓰는지는 마스터 재편안의 ET 사다리 대응(MD-1202-K)이며 가정(D-48 추천안)이다. phase 정의는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md), ET의 정의, 누수 통제, 판정 형식, rubric은 [17-einstein-test.md](/home/jimmy/repos/full-continual-learning/docs/17-einstein-test.md)가 소유한다. 아래 설계에 남은 「NP arm」, 「P0」 같은 말은 이전 판의 뜻이며, 다시 쓸 때는 그 phase의 대조군 정의(§10.2)로 읽는다.

| 이월 설계 | 이전 판의 위치 | 다시 쓰는 곳 (가정, D-48 추천안) |
|---|---|---|
| suite S-B 미시 발견 세계 (ET-0) | 이전 판 §5.2, §5.5(F25, F30), V0-12, P0-R03·R07·R10, P0-T15 | ET-0: P1 ~ P2의 도구 준비와 탐색 |
| suite S-C 재분장한 역사 사례 (ET-1) | 이전 판 §5.3, P0-R11, P0-T19 | ET-1: P3 ~ P4의 탐색 |
| suite S-D frozen LLM 내부 schema 중첩 관찰 (선택) | 이전 판 §5.4, V0-14, P0-R12 | phase 배정 없음(OPEN). B Schema와 TR-2의 관찰 후보 |
| ET-3p run | 이전 판 §6, V0-15, P0-R04·R15, P0-T18 | ET-3p(절차 계약): P4 |
| Sleep-NP | 이전 판 §2.1 ⑪, §3 BF-E3, V0-11, P0-T10 | Sleep 비교의 무학습 대조 후보: P1 이후 |
| 그 밖(NP-1·NP-2, 구조·생명주기·controller 대조, BF 대응표, 문헌, Melete 자산) | 이전 판 §2.5, §3, §3.1, §7.1, §13 | §11.6 |

### 11.1 suite S-B: 미시 발견 세계 (ET-0)

누수 0, 객관 채점, 대량이라는 ET-0의 조건에서 시스템이 원리를 발견하는지 보는 합성 세계다. 생성기는 세계마다 evaluator 전용으로 숨은 구조의 ground truth, 긴장(기존 설명이 안 맞는 관측)의 라벨, 핵심 입력 목록, 새 예측 과제, 정량 진술의 검사 형식을 가진다. 원형은 네 가지다: (a) 숨은 변수·새 개념 도입, (b) 먼 영역에서의 유추 전이, (c) 두 이론의 충돌을 공통 가정의 수정으로 통합, (d) 분류 체계의 빈칸 예측. 발견 수준 L1 ~ L4는 프로그램으로 채점하고 L5는 채점하지 않는다. stream은 docs/17의 구간(형성기, 연구기, 동료 결과)으로 나누며 계획 규모는 world당 항목 약 150, checkpoint 9, checkpoint당 probe 4였다(ESTIMATE). 대조 stream 4종(순서 섞기, 핵심 입력 제거, 무관 world, 다른 결론에 이르는 stream)과 입력 내재 수준 채점으로 특이성을 본다. 새 평가 family 후보 F25(지연 해소 불일치)와 F30(원리 도출과 귀결 예측)을 제안했으나 docs/08에 등록하지 않았다. 다시 쓸 때는 P0(시험대)의 정보 원천 생성기(P0-T26)와 같은 결정론·분할 규칙을 쓰고, 대조군은 §10.2의 규칙으로 정한다. docs/17 §3.1의 ET-0 행은 이 절을 가리킨다.

### 11.2 suite S-C: 재분장한 역사 사례 (ET-1)

실제 발견의 관계 구조, 긴장의 모양, 해소 구조, 단서의 순서, 정량 관계를 보존하고 이름, 상수와 단위, 도메인 어휘, 서사 틀을 바꾼 탐색 suite다. 원형마다 표면 거리가 다른 재분장 3종을 둔다. 기억 없는 모델에게 재분장한 입력이 실제의 어떤 사례인지 묻는 인식 probe와 결론 완성 probe를 던지고, 인식률이 사전 기준 [τ_c]를 넘으면 오염 의심으로 분리 보고한다. 원형을 dev와 sealed로 나누고 sealed는 최종 readout에서 한 번만 연다. 계획 규모는 case당 항목 약 210, checkpoint 14, probe 6이었다(ESTIMATE). 결과는 등급 2 이하, 문구는 「이 재분장 사례에서 같은 모델 안의 arm 사이에 관찰했다」까지다. docs/17 §3.1의 ET-1 행은 이 절을 가리킨다.

### 11.3 suite S-D (선택): frozen LLM 내부 schema 중첩 관찰

[13-schema-decomposition-and-interference.md](/home/jimmy/repos/full-continual-learning/docs/13-schema-decomposition-and-interference.md) §10 실험 B의 무학습 관찰판이다. 같은 계열·같은 크기의 Base와 post-training 변형 쌍에서 과제마다 뽑은 vector의 과제 분리도, 주입의 인과 충분성, 교차 주입 간섭, 부분공간 겹침을 재고 무작위 방향과 과제 label 섞기를 대조로 둔다. LLM이 엉킨 schema를 가진다는 가설(USER-HYPOTHESIS)과 post-training이 선택·분리를 만든다는 경쟁 가설을 가중치 갱신 없이 관찰하는 것이며, 분리도나 겹침의 수치는 「분리됨」, 「엉킴」의 증명이 아니다. 등급은 2 이하이고 하지 않으면 「없음」으로 보고한다. 어느 phase에 둘지는 정하지 않았다(OPEN).

### 11.4 ET-3p run

공개 시간캡슐 모델 위에서 ET 절차를 처음부터 끝까지 한 번 도는 실행이다. 목적은 절차, 채점, 누수 감사가 실제로 도는지의 확인이며 발견 여부는 주장하지 않는다. 시스템 쪽 규칙은 여섯이었다: 시스템 안의 모든 생성·판정·검색은 allowlist의 시간캡슐 모델 1종만 쓴다(밖의 호출 0건을 호출 원장으로 확인), 현대 임베딩 모델 금지(검색 key는 `lexical` 또는 그 모델의 `hidden`), 현대 모델은 시스템 밖의 채점 보조와 stream 구성 보조에만, 번역·요약 같은 전처리도 누수 경로로 취급, 항목 날짜 ≤ t의 필터, 시간캡슐 모델 자체의 누수 점검. instruction 판이 없는 base 모델에서는 문서 완성 형식, 후보 로그우도 비교의 정합 판정, 문법 제약 생성으로 돌리는 방법과 한계를 적었다. 계획 규모는 stream 항목 330 / 900 / 2,400, checkpoint 7 / 14 / 28, checkpoint당 probe 6이었다(ESTIMATE, docs/17의 추정). 완주 판정은 docs/17 §10.3의 계약 gate(EC-1 ~ EC-7)에 allowlist 밖 호출 0건과 대조 stream 1개 이상 실행을 더한 것이다. 이번 재편에서 ET-3p의 시스템은 「무학습 NP 시스템」 대신 **P0(시험대)의 `np0` arm**으로 읽는다(MD-1202-K). 대조 arm은 이전 판처럼 어휘 검색의 `lexical-rag`, `base`, `ctx-trunc`다(시간캡슐 모드는 현대 임베딩을 금지하므로 `rag` 대신 `lexical-rag`). 단은 P4(절차 계약)에 둔다. 가정(D-48 추천안).

### 11.5 Sleep-NP

같은 frozen LLM으로 오프라인 정리를 하는 무학습 Sleep이다. 저장된 사례와 schema record를 군집·병합·추상화하고, schema 쌍의 재조합 후보를 생성하고, 저장된 근거에 비춘 자가 검사로 반증된 후보를 버리고, 정리한다. 경험만 한 상태(SE)와 경험 뒤 Sleep을 한 상태(SES)를 비교하고, 같은 호출 예산으로 원문을 다시 읽는 `replay-only`를 대조로 둔다. 오프라인 호출도 예산에 넣는다. 계획값은 1회당 30호출(추상화 10, 재조합 후보 10, 자가 검사 10)이었다(ESTIMATE). 재조합 후보와 추상화는 생성물이며 관측 근거가 아니다. 다시 쓸 때는 HOPE(Sleep)의 Sleep(단기 기억을 장기 parameter로 옮기는 단계)과 비교하는 무학습 대조 후보가 된다. P1의 Sleep 한 번과 P4의 Sleep에 의한 정리에서 쓸지는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md)가 정한다.

### 11.6 그 밖에 이월한 것

- **NP-1과 NP-2.** NP-1은 frozen LLM의 activation에서 뽑은 function / task vector와 hidden-state kNN key–value를 저장·주입하는 잠재 기억이고, NP-2는 고정 특징 위의 닫힌 꼴 선형 expert(파라미터가 있어 「비모수」에 넣을지는 D-16)다. 이번 판에서는 선택 arm `np1`, `np2`로만 남았다. 잠재 artifact의 저장·재시작 재적재·합성 시험(이전 판 V0-13, F31)과 그 대조(`np1-vec`, `np1-knn`, `vec-random`, `vec-swap`)는 이월했다. 근거 문헌(S26, S69, S112, S113, S70, S71, S160)의 확인 수준은 초록 수준이며 이전 판 §3.1에 있다.
- **구조·생명주기·controller·admission·eviction의 대조.** `flat`, `flat-judge`, `always`, `noctl-*`, `random-path`, `create-*`, `evict-*`, `admit-*`, 인과 개입 `swap`, `sel-*`의 정의와 측정은 이전 판 §4.2, §7.1에 있다. 뜻은 `mel-` 절제와 B Schema가 잇는다(§4.4).
- **BF feature와 비모수 대역의 대응.** 이전 판 §3은 BF-A1 ~ BF-H4 32개마다 NP-0 / NP-1 / NP-2의 대역을 적었다. 대역 원칙을 없앴으므로(MD-1202-I) 이 표는 이월하며, feature의 정의는 [16-ideal-blueprint.md](/home/jimmy/repos/full-continual-learning/docs/16-ideal-blueprint.md)가 소유한다.
- **Melete 자산 재사용 후보.** 이전 판 §13은 비공개 Melete 저장소의 고정 커밋에서 가져올 만한 파일 20개 안팎(append-only journal, replay, source 삭제 폐쇄 계산, 결정론 세계 생성기와 식별성 audit, learner view와 oracle 분리, paired world bootstrap, 봉인 프로토콜 등)을 경로와 한 줄 기능만 적었다. P0-T22 ~ T24, T26, T31 ~ T33, T36이 참고한다. 이관 방식은 D-23이다. Melete의 교훈(단순 대조군인 사례 기억이 강했고 학습된 구조의 추가 이득은 입증되지 않았다, ARCHIVE)은 이번 판에서도 유효하다: `rag`와 `ctx-full`이 강할 수 있다고 미리 가정하고 §12.2의 분기를 둔다.

## 12. 위협, 한계, 결정 후보

### 12.1 위협과 한계

| 위협 | 왜 문제인가 | 설계 속의 대응 | 남는 한계 |
|---|---|---|---|
| frozen LLM의 사전 지식 | D 없이도 풀리면 방식의 차이가 아니라 사전 지식을 잰다 | nonce 어휘, `base`의 바닥 확인, 오염 probe(§3.6) | 문서형 renderer와 외부 자료에서는 완전히 막지 못한다 |
| 대조군의 약화 | `agent`나 `ctx-compact`가 약하게 구현되면 `np0`가 이겨 보이고, 뒤 phase의 Melete도 약한 대조를 이긴 것이 된다 | 같은 dev 조정 횟수(§4.2), 간이판 표기와 설계 차이 기록, 공개 구현 사용 여부의 결정(D-22, D-66) | 간이판과 실제 agent 제품의 차이는 남는다 |
| 호출 수와 비용의 교란 | 더 많은 호출을 쓴 방식이 더 잘하는 것은 당연할 수 있다 | 같은 예산 상한, 다섯 값을 나란히 보고, 같은 품질에서의 비용 비교(V0-26 형식 D) | 상한 값의 선택이 결과를 바꿀 수 있다. 상한은 dev에서 봉인한다 |
| 긴 context의 host 시간 | CPU에서 0.85W 입력은 호출 하나에 수 분이 걸리고 gate가 길어진다 | gate는 served W 8,192(D-64), 규모만 줄이는 절삭(§8.4) | gate의 `near`는 readout의 `near`와 token 수가 다르다. 둘을 한 비교에 섞지 않는다 |
| 작은 모델에서의 형식 실패 | 135M급에서 도구 호출, 요약, 판정 형식이 깨지면 arm이 성립하지 않는다 | 형식 준수율을 재고 해당 없음을 이유와 함께 기록(§6.2, V0-29) | 같은 기반 비교에서 빠지는 arm이 생긴다(D-55의 입력) |
| 생성기의 인공성 | 반복이 많으면 compaction이 쉽고, 방해 조각이 쉬우면 검색이 과하게 유리하다 | 반복도 보고, 표면이 비슷한 방해 조각, 난이도는 dev에서만 조정(§3.7) | 합성 원천의 결과를 자연어 일반으로 넓히지 못한다 |
| 「무너짐」의 사후 정의 | 곡선을 본 뒤 무너짐의 기준을 정하면 원하는 결론을 만들 수 있다 | 기준을 봉인 manifest에 쓴다(§7.2) | dev에서 본 곡선이 기준 선택에 영향을 준다. 시도 수를 원장에 남긴다 |
| 생성물 오염 | 요약, 노트, 추상화가 틀리면 이후 답을 오염시킨다 | origin 태그, 근거 root 분리(V0-24) | 생성물의 품질 자체는 보장하지 않는다 |
| 장치·수치 비결정성 | GPU의 부동소수점과 batch 구성으로 같은 입력의 출력이 달라질 수 있다 | 한 비교 안에서 같은 장치, 잡음 바닥 ν, 장치를 섞으면 등급 상한 문구 | e2e 시간은 장치마다 다르므로 장치 간 시간 비교는 하지 않는다 |
| 개발자 자유도 | dev 반복과 arm 조정이 사실상 sealed에 대한 조정이 될 수 있다 | 시도 수 원장, candidate 상한(D-05), 독립 검토, sealed 반복 조회 금지 | 사람의 암묵적 선택은 기록되지 않는다 |
| 「실제 갱신」의 읽기 | 등급 2의 「실제 갱신」을 P0에서 「실제 LLM 호출과 실제 외부 기억 쓰기」로 읽는 것은 새 읽기다 | D-17로 사용자 확인을 올린다 | 거부되면 V0-25 ~ V0-29의 상한은 1이다 |
| 문헌 확인 수준 | TR-1B의 선행 평가와 agent 기억 방법의 근거를 이 문서는 확인하지 않았다 | 선행 사례는 [materials.md](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/materials.md) §3이 초록과 공개 페이지 수준에서 정리했다 | 대조군의 대표성을 문헌으로 받치기 전에는 「표준 agent 방식」이라고 쓰지 않는다 |

### 12.2 기준선이 기대와 다를 때의 해석과 다음 행동

P0의 결과는 대조군 사이의 비교다. 어느 arm이 이기든 그것은 기준선이며 P0의 실패가 아니다. 결과 상태를 소급해 바꾸지 않는다. 분기의 전체 규칙은 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §7이 소유한다.

| 상황 | 해석 | 다음 행동 | 금지 |
|---|---|---|---|
| `np0`가 `agent`, `rag`, `ctx-compact`와 같거나 못하다 (V0-28) | 이 원천과 이 모델에서 schema 형태의 외부 기억은 단순한 방식보다 낫지 않았다. Melete의 교훈과 같은 방향이다(ARCHIVE) | 그대로 보고한다. 뒤 phase의 Melete는 가장 강한 대조군(이긴 arm)과 비교한다. 병목(검색 key, 추상화 품질, 판정 임계)을 분리해 보고한다 | `np0`만 다시 조정해 이기게 만들기 |
| `ctx-full`이 `near`까지 가장 강하다 | 한도 안에서는 그대로 다 쓰기로 충분하다는 기준선이다 | 그대로 보고한다. 비교의 무게는 `over`와 비용 곡선으로 옮긴다 | 한도 안의 결과를 숨기기 |
| 모든 arm이 `over`에서 바닥에 붙는다 | 원천이 너무 어렵거나 과제가 식별되지 않는다 | dev에서만 난이도를 조정한다. 봉인 뒤라면 INCONCLUSIVE로 남기고 새 manifest와 새 cohort | 봉인 뒤 기준 변경 |
| `base`가 바닥이 아니다 | 사전 지식이나 누수로 풀린다 | 원천과 renderer를 고치고 오염 probe를 강화한다. 통과 전에는 봉인하지 않는다 | 그대로 봉인 |
| 층 (ii)에서 `agent`나 `np0`가 성립하지 않는다 | 그 크기에서 그 방식은 해당 없음이다 | 이유와 함께 기록하고 D-55의 입력으로 올린다 | 성립하는 것처럼 문구 유지 |
| Contract와 Product는 PASS인데 readout이 INCONCLUSIVE | 표본, 식별성, 검정력 가운데 무엇이 부족한지 구분한다 | 사용자에게 보고하고 결정을 받는다 | 자동 진행, 같은 cohort 재사용 |
| BLOCKED(권한, 인프라, 비용 승인 없음) | 실험 질문을 보존한 실행을 못 한 것이다 | 멈추고 구체적으로 보고한다 | 다른 모델·장비·권한으로 바꿔치기 |

### 12.3 D-56: 「정해진 분량의 정보」의 선택

D-56은 이번 재편에서 새로 만든 결정이다(MD-1202-G). 결정 표의 행은 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §10이 소유하고, 여기서는 이 문서의 선택지와 추천을 적는다(PROPOSAL).

| 선택지 | 내용 | 장점 | 약점 |
|---|---|---|---|
| (a) 합성 세계 | 이전 판 suite S-A 생성기를 분량 축에 맞게 키운다(§3.7). 짧은 관측 조각 | 사전 지식과 무관, 객관 채점, 결정론, P1이 같은 생성기를 쓴다 | 자연어와 멀고 compaction과 agent가 할 일이 적다 |
| (b) 지어낸 세계의 문서 | (a)의 같은 잠재 구조를 문서 형식으로 렌더링한다 | 문서다운 조각이라 compaction과 agent가 실제로 일한다. 정답과 근거는 생성기가 안다 | 템플릿 문체가 단조롭다. 문장 생성에 현대 모델을 쓰면 누수 경로다 |
| (c) 외부 공개 자료 | 모델의 지식 마감 뒤의 글 묶음, 공개된 지어낸 세계의 문서 등 | 실제 분포의 자연어 | 분량, 라이선스, 누수, 과제 생성 가능성을 후보마다 확인해야 한다. 후보 14개가 [materials.md](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/materials.md) §4에 있다 |
| (d) 섞기 | (a)와 (b)를 주 판정, (c)를 복제·보조로 | 통제와 현실성을 함께 | 일이 가장 많다 |

**추천:** (d)의 한 형태다. (a)와 (b)를 같은 생성기의 두 renderer로 두고 P0의 주 판정 원천으로 쓴다. 템플릿 renderer만 쓰고 현대 모델로 문장을 다듬지 않는다. (c)는 조사 결과를 본 뒤 P5의 자연어 확대나 복제 원천으로 다시 본다. 이 추천은 사용자 결정 전까지 가정이 아니라 제안이며, 행렬(§8)의 조각 길이 100 token은 (a)와 (b)를 섞은 계획값이다.

### 12.4 가정의 표: 가정이 바뀌면 이 문서에서 달라지는 곳

| 가정 (MD-1202-J) | 내용 | 이 문서에서 기대는 곳 | 바뀌면 |
|---|---|---|---|
| D-48 (a) | TR-1이 각 phase의 주 판정이고 ET는 그 뒤에 판정 대상이 된다 | §1.3(P0에 ET 없음), §7.3(V0-12·V0-15의 이동), §11(이월한 ET 설계의 phase 배정) | (b)면 ET-0이 P0의 판정 대상으로 돌아온다. §11.1의 suite S-B와 V0-12를 P0로 되돌리고 행렬과 작업 표에 이전 판 P0-R03·R07·R10, P0-T15 상당을 더한다 |
| D-51 (i) | schema는 context별 low-rank 변화량이다 | §10.1의 장부(store의 층별 크기, 내리기·올리기) | 직접 영향은 없다. 장부 필드의 단위(변화량의 rank와 bytes)가 바뀐다 |
| D-52 (a) | TR-1A는 공통 checkpoint 위의 추가 학습 비교부터 한다 | §1.3(TR-1A는 P1부터), §10.3(분할) | (b)면 처음부터 학습하는 비교의 자료 분할이 P0-T23의 평가 계약에 더해진다 |
| D-53 (a) | e2e 시간은 정보 투입 구간과 과제 구간을 따로 잰다 | §5.1, §10.1, V0-20, V0-26, 행렬의 `task_type` `na` 줄 | (b)면 투입 구간의 시간은 보조 장부로 내리고 V0-26의 e2e는 과제 구간만 본다. 투입 구간의 호출과 token은 그래도 센다 |
| D-57 (되묻기 뒤 create) | 찾지 못했을 때 되묻기 뒤 사용자의 답이나 추가 경험이 오면 새 schema를 만든다 | §10.1의 과제 계약(되묻기는 응답 범주이며 TR-1B 기본 절차에 사용자 답 단계를 넣지 않는다), D-65 | 다른 순서가 정해지면 P1의 과제 계약에 「되묻기 뒤 답을 주는 단계」를 넣을지 다시 정한다 |

### 12.5 새 결정 후보 (D-63 ~ D-67)

| ID | 결정 | 선택지 | 추천 | 비용 발생 | 결정자 |
|---|---|---|---|---|---|
| D-63 | 층 (ii)의 1.7B급 모델 | (a) SmolLM2-1.7B-Instruct(135M과 같은 계열) (b) Qwen3-1.7B(층 (i)과 같은 계열) (c) 둘 다 | P1의 기반 계열을 따른다(D-55, D-01과 함께). 그 전에는 (a). 크기만 다른 비교가 되기 때문이다. 두 모델 카드는 이 작업에서 읽지 않았다 | 가중치 다운로드(작음), readout 계산(docs/15) | 사용자 |
| D-64 | host 종료 gate에서 층 (i)의 served context 한도 | (a) 8,192로 줄여 gate를 돌리고 모델 카드 한도는 readout에서만 (b) 모델 카드 한도로 gate를 돈다 | (a). gate는 효용 판정이 아니라 전체 여정의 확인이며, (b)는 host 시간과 메모리가 크게 는다(§8.4). P0-T25 실측 뒤 다시 본다 | 없음 | 사용자 |
| D-65 | 보류·되묻기 응답의 채점 | (a) 추정 답만 채점 (b) 보류·되묻기를 별도 범주로 세고 정답률과 따로 보고하며, 추정 답이 있으면 그것도 채점 (c) 되묻기 뒤 사용자 답을 주고 다시 채점 | (b). 오답과 보류를 섞지 않고 TR-1B의 기본 절차(마지막에 과제)를 유지한다. (c)는 D-57과 함께 P1 이후에 본다 | 없음 | 사용자 |
| D-66 | `agent` arm의 충실도 | (a) 고정 도구 묶음의 자체 간이 loop와 설계 차이 기록 (b) 공개 agent 구현 하나를 그대로 사용 (c) 둘 다 | (a)부터. 공개 구현은 조사 기록과 라이선스를 본 뒤 D-22와 함께 다시 본다 | (b)는 구현·계산 비용 | 사용자 |
| D-67 | 분량 단계의 기준 | (a) 모델마다의 served 한도 W에 대한 비율 (b) 모든 층에 같은 절대 token 수 | (a)를 주 축으로 하고 층 비교 그림에는 절대 token 축을 함께 낸다. 「그대로 다 쓰기」가 되는지가 모델마다의 한도에 달려 있기 때문이다(작성자의 읽기. 원문이 말한 것은 「매 호출 시 context length」를 재는 것이다) | 없음 | 사용자 |

### 12.6 이 문서가 기대는 기존 결정

결정의 정의와 상태는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §10이 소유한다. 이 표는 이 문서에서 어디에 쓰이는지만 적는다.

| 결정 | 이 문서에서 |
|---|---|
| D-01, D-20, D-55 | 층 (ii)의 모델(§6.1). D-55는 같은 기반 `agent` 비교를 P1에서 할지 P5에서 할지도 묻는다 |
| D-05 | 통계 계획과 candidate 상한(§7.2, P0-T36) |
| D-16 | `np2`를 「비모수」 주장에 넣을지. 이번 판에서 `np2`는 선택 arm이다 |
| D-17 | 등급 2의 「실제 갱신」을 P0에서 「실제 LLM 호출과 실제 외부 기억 쓰기」로 읽는 새 읽기(§7, 사용자 확인 대기) |
| D-18 | sealed readout을 P0 종료 gate에 넣을지(§9.3) |
| D-19 | 층 (i)의 모델과 backend, 가중치 확보(§6.2) |
| D-21 | hold 경로. CORE-5로 방향이 정해졌다는 읽기가 있다([20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §8). P0의 `np0`는 보류 경로를 가진다 |
| D-22 | 간이판 대조의 충실도와 `np0`의 판정 분리(§4.2, §4.3) |
| D-23 | 구현 위치와 Melete 파일 이관(§11.6) |
| D-56 | 정보 원천(§12.3) |
| D-57 | 되묻기 뒤 create의 순서(§10.1, §12.4) |

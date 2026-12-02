# 19. 단계별 논문 계획: phase마다 낼 논문의 주장·제목·초록·실험 설계

**상태 라벨:** 이 문서는 **PROPOSAL**이다(2026-12-03 개정). 논문의 주장·제목·초록·실험 설계는 모두 계획이고 실행한 것이 없다(**NOT RUN**). 초록의 결과 자리는 전부 [자리표시자]이며 이 문서에는 결과 수치·모델 성능·효과 크기가 없다. 판정 규칙은 형식과 확정 시점만 적었고 임계값·최소 효과·seed 수는 dev pilot의 분산으로 봉인 전에 정해 사용자가 승인한다(D-05). 사용자가 정한 것(**USER**)은 원문이 있는 문장에만 붙였다. 「가정(D-nn 추천안)」이라고 표시한 문장은 사용자가 아직 정하지 않은 결정의 추천안을 가정으로 두고 쓴 것이다(§13-1의 가정 표). 금액과 GPU-시간은 이 문서에 쓰지 않는다. 계산 규모와 비용은 [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md)의 「PAPER-k 묶음표」가 ESTIMATE로 가진다. 사용자가 승인한 논문 전략이나 투고 결정이 아니며 결정 후보는 §13이다. 외부 발송·연락은 하지 않았고 [14-schema-lifecycle-crud-and-joint-paper.md](/home/jimmy/repos/full-continual-learning/docs/14-schema-lifecycle-crud-and-joint-paper.md)의 공동논문 제안문은 미발송 그대로다. 작성: 2026-11-18. 마지막 개정: 2026-12-03.

## 무엇을, 왜 바꿨나 (2026-12-03)

- **왜.** 사용자가 2026-12-03에 「일단 P0, P1까지 해서 메커니즘의 증명을 해야할듯해」라고 했고, P0의 비용을 물으며 agent 제품(codex, claude, agy)을 써서 해보면 되지 않느냐고 물었고(물음의 형태), P0와 P1의 상세 계획을 요청했다(**USER**, 원문은 [2026-12-03-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-03-discussion.md)). 그 결과 P0의 상세 계획([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md))과 P1의 상세 계획([21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md))이 생겼고, 이 문서의 PAPER-0과 PAPER-1이 가리키는 시험대와 대조군이 달라졌다. 사용자가 2026-12-03에 정한 것은 없다. agent 제품을 쓰는 것은 결정 후보 D-78이고 「메커니즘의 증명」이 무엇을 통과하면 성립하는지는 제안이다.
- **무엇을.** (1) PAPER-0(§3)의 실험 설계를 맞췄다. 대조군을 같은 기반 층 S(소형 공개 모델, host와 노트북), 참고 층 R(구독 agent 제품), 선택 층 O(8B 공개 모델을 빌린 GPU)로 다시 나눴고 시험 재료, 재는 값의 추출, 환경 통제, 규모를 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md)에 맞췄다. 층 R의 값은 날짜와 버전이 붙은 참고선이라는 문구 규칙([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §7.4)을 주장, 초록, 위협에 반영했다. (2) PAPER-1(§5)에 「메커니즘의 증명」의 세 수준(L0 동작, L1 인과, L2 효용의 첫 판독, 탐색 L3)과 주장 C1-8 ~ C1-17의 대응표를 더했고, HOPE(Sleep) 군이 재구성이라는 것과 원문·원 논문과 다른 점([21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md) §1.5)을 한계와 위협에 반영했다. (3) §13-2에 결정 후보 D-78, D-79, D-83, D-84, D-85의 논문 쪽 읽기를 더했다. 정의는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §10이 소유한다.
- **검토 반영.** P1 상세 계획([21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md))이 독립 기술 검토를 반영해 고쳐져서 PAPER-1을 다시 맞췄다. Transformer 쪽 주 비교는 학습한 군과 같은 노출을 받은 적응 arm이고, 이득은 바닥 위의 값이며, 찾기는 문자열 라우터, 떼어 저장은 총 용량 대조, system 1/2는 거꾸로 배정 대조를 넘을 때만 주장한다. 정보량은 세 지점의 거친 판독이라 우열을 판정하지 않는다.
- **바꾸지 않은 것.** 논문의 제목, 주장 번호(C0-15 ~ C0-21, C1-8 ~ C1-17)와 그 뜻, 초록의 규칙, 판정 규칙의 형식, PAPER-0b와 PAPER-2 이후(PAPER-2의 test data 한 칸의 참고선 표기만 맞췄다). 이 문서는 금액·GPU-시간 수치를 복제하지 않는다. 계산 규모와 비용은 [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md)가 가진다.
- **하지 않은 것.** 구현, 학습, 실험, 비용 지출은 이번 개정에도 0회다(**NOT RUN**).

| 이번 개정에서 | 무엇 |
|---|---|
| 그대로 옮겨 온 것 | 주장 번호와 뜻, 제목, 초록의 규칙과 결과 자리표시자, 판정 규칙의 형식, 등급과 문구 규칙, negative-result판, 투고 후보, PAPER-0b와 PAPER-2 ~ PAPER-6(PAPER-2의 test data 한 칸만 참고선 표기를 맞췄다) |
| 문장을 맞춘 것 | PAPER-0의 논지, 주장 C0-16·C0-17·C0-20·C0-21, 초록 둘, 실험 설계 표의 다섯 칸, 위협 표, 쓸 수 있는 문구 / PAPER-1의 소개, 논지, 주장 C1-9·C1-14의 칸, 초록 둘, 실험 설계 표, 선행 연구, 위협 표, §5-9의 의존 |
| 더한 것 | PAPER-0의 층 R 문구 규칙, 위협 셋(제품 참고선의 오독, 구독 한도와 약관, 천장 gate의 한정) / PAPER-1의 「메커니즘의 증명」과 주장 번호의 대응표, 위협 둘(쓰기가 질문으로 이어지는가, Sleep의 효과) / §13-2의 결정 다섯 |
| 가리킨 것 | 층의 정의, arm, 재는 값, 환경 통제의 점검표는 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md), 증명의 정의와 주장 MP-L0 ~ MP-L3, 모델 구조, 학습 레시피, data, 실험표는 [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md). 값은 복제하지 않았다 |

## 무엇을, 왜 바꿨나 (2026-12-02)

- **왜.** 사용자가 2026-12-02에 Melete의 「변할 수 없는 핵심」을 밝혔고(CORE-1~6, 정리는 [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §2, 원문은 [2026-12-02-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-02-discussion.md)), 같은 날 로드맵을 핵심에 맞춰 다시 쓰고 계산 계획과 논문 계획을 함께 고치기로 정했다(D-54). 무학습 단계 P0는 추론 시점 비교(TR-1B)의 시험대와 Transformer 방식 대조군을 완성하는 단계가 됐고(D-49), 「HOPE에서 시작」은 pretrained 소형 모델에 HOPE의 기제와 Sleep을 얹는 것을 주 경로로 한다(D-50). 이전 판의 논문 계획은 이 셋과 어긋났다. PAPER-0이 「비모수 대역」의 보고였고, 모든 phase의 논문이 「같은 예산의 NP arm보다 나은가」를 기본 질문으로 삼았으며, Sleep과 schema store가 P4의 논문(PAPER-4)에 있었고, 사용자가 2026-11-22에 Ali의 지적으로 전한 두 질문에 직접 답하는 논문이 없었다.
- **무엇을.** (1) 논문의 질문을 바꿨다. PAPER-0은 Transformer 방식 대조군의 기준선 곡선과 같은 장부의 시험대를 보고한다. PAPER-1은 같은 기반의 Transformer·HOPE(Sleep)·Melete 세 군 비교이며 Ali의 두 질문(Transformer보다 무엇이 더 나은가, 그 성능에 이르려면 얼마나 많은 정보를 학습해야 하는가)에 직접 답하는 구조로 썼다. 사용자가 전한 원문 두 줄과 그림·표의 대응은 §5-5에 있다. PAPER-2~4는 기제 하나씩의 해상도(system 1/2, context switch, schema store)를 올리는 논문이다. (2) 주 판정 시험을 TR-1로 바꿨다. ET는 TR-1의 판정이 선 뒤에 판정 대상이 되므로 ET-0~ET-2를 쓰는 주장은 탐색(등급 2 이하)으로 내렸다. 가정(D-48 추천안). (3) 「대역 교체 원칙」(이전 판의 MD-1118-O)을 없앴다. 비모수 schema 기억은 대조군이다(MD-1202-I). (4) 용어를 맞췄다. 동화는 찾은 schema를 그대로 쓰는 것, 조절은 찾은 schema의 online update, 형성은 찾지 못했을 때의 경로다. 「accommodation」을 분기·create의 뜻으로 쓰지 않는다. (5) 주장 번호는 이어 붙였다. 2026-11-18판의 번호(C0-1 ~ C6-4)는 같은 번호로 다른 뜻을 주지 않으며 대응은 §15에 있다. (6) 초록에는 숫자 결과가 없고 금액과 GPU-시간은 이 문서에 없다.
- **이전 판.** 2026-11-18판 전체는 고정 주소 [19-paper-plan.md (d8f5ccd)](https://github.com/jimmylegendary/full-continual-learning/blob/d8f5ccd26804f7bdebb8077f531d19a3c36cc21b/docs/19-paper-plan.md)에 있다. 이 문서에서 「이전 판 §n」은 그 판의 절 번호다. 이전 판의 문장을 본문에 겹쳐 남기지 않았다. 대신 이전 판과의 대응표(아래 절 대응표와 §15의 주장 번호 대응표), 변경 기록, 이전 판의 고정 주소를 둔다.

| 이번 개정에서 | 무엇 |
|---|---|
| 그대로 옮겨 온 것 | 논문 구성(논문마다 작업 제목, 한 문장 논지, 주장, 초록, 실험 설계 표 다섯 줄, 선행 연구, 위협, negative-result판, 앞 논문에 대한 의존), 초록의 규칙(영어 180~250단어, 결과는 자리표시자), 판정 규칙의 형식과 확정 시점, 등급과 문구 규칙, 가설 H-SAMPLE·H-COMPUTE·H-DISCOVER, PAPER-0b의 주장 C0b-1 ~ C0b-7과 PAPER-6의 주장 C6-1 ~ C6-4(뜻 유지), docs/14 §7·§8과의 대응(§11), 사용자 가설의 논문별 증거 수준(§12) |
| 뜻을 바꾼 것 | PAPER-0(비모수 대역의 보고 → 시험대와 대조군 기준선의 보고), PAPER-1(소형 retrofit 모델 → 세 군 비교), PAPER-2~5의 주제와 주장, PAPER-0b의 시점과 필요 등급, 주장 번호(이어 붙임), 비교의 규칙(MD-1202-I), 논문과 ET 단의 관계(D-48 가정) |
| 없앤 것 | PAPER-0의 주장이던 Sleep-NP·발견 run(ET-0)·잠재 artifact·ET-3p run·생명주기와 controller의 비모수 대조(C0-1 ~ C0-14의 대부분. 설계는 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §11로 이월했고 대응은 §15), 모든 논문의 「NP arm 대비」 기본 대조(`np0`는 Transformer 방식 대조군의 하나가 됐다) |

**절 대응표 (이전 판 → 이번 판).**

| 이전 판 (2026-11-18) | 이번 판 (2026-12-02) | 처리 |
|---|---|---|
| 한눈에 보기, §1 지위와 규칙, §2 전체 표 | 한눈에 보기, §1, §2 | 다시 씀. §1에 번호 규칙과 「형성」의 문구 규칙을 더하고 §2에 「시험」 열을 더함 |
| §3 PAPER-0 (P0(NP): System ONE-NP) 자세히 | §3 PAPER-0 (P0(시험대)) 자세히 | 다시 씀. 주장 C0-15 ~ C0-21 |
| §4 PAPER-0b 자세히 | §4 PAPER-0b 뼈대 | 뼈대로 줄임. 시점과 필요 등급이 바뀜(D-69) |
| §5 PAPER-1 (소형 retrofit) 자세히 | §5 PAPER-1 (세 군 비교) 자세히 | 다시 씀. §5-5(Ali의 두 질문에 답하는 그림과 표)를 새로 둠 |
| §6 PAPER-2, §7 PAPER-3 중간 | §6, §7 | 주제를 바꿔 다시 씀 |
| §8 ~ §10 PAPER-4 ~ 6 뼈대 | §8 ~ §10 | PAPER-4·5는 다시 씀. PAPER-6은 대조 arm 이름과 시스템 이름만 바꿈 |
| §11, §12 | §11, §12 | 새 주장 번호와 새 구성에 맞춰 고침 |
| §13 결정 후보, §14 위험과 한계 | §13, §14 | 가정의 표(§13-1)와 새 결정 후보(D-69 ~ D-72)를 더함 |
| (없음) | §15 이전 판과의 대응 | 주장 번호 대응표(이전 판 주장 50개) |

**변경 기록.**

| 날짜 | 판 | 바꾼 것 | 근거 |
|---|---|---|---|
| 2026-11-18 | 첫 판 | PAPER-0 ~ 6과 0b의 주장 50개(C0-1 ~ C6-4), 초록 초안, 논문별 실험 설계, docs/14 §7과의 대응 | USER 2026-11-18 요청, MD-1118 |
| 2026-12-02 | 주석 | 머리에 개정 주석을 더하고 「accommodation」(분기·create의 뜻)을 「schema formation」으로 바꿈. 주장 번호와 실험 설계는 그대로 | USER 2026-12-02 핵심 재진술 |
| 2026-12-02 | 개정 | 이 문서. 7개 phase(P0(시험대) ~ P6(ET))에 맞춰 다시 씀. 주장 번호를 이어 붙임(§15). PAPER-0b를 뼈대로 줄이고 PAPER-1을 세 군 비교로 바꿈 | USER D-49·D-50·D-54, MD-1202-A ~ Q |
| 2026-12-03 | 정합 | PAPER-0의 실험 설계(대조군의 층 S·층 R·선택 층 O, 시험 재료, 환경 통제, 규모)와 PAPER-1의 실험 설계(재구성인 HOPE(Sleep) 군, 증명의 세 수준)를 두 상세 계획([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md), [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md))에 맞췄다. 층 R의 문구 규칙, 위협, 결정 D-78 ~ D-85의 논문 쪽 읽기를 더했다. 주장 번호와 뜻, 제목은 그대로다 | USER 2026-12-03(U-T19)의 요청 |
| 2026-12-03 | 검토 반영 | 독립 기술 검토를 반영한 [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md)의 개정에 맞춰 PAPER-1의 대응표, 주장(C1-10, C1-11, C1-12, C1-14, C1-17), 초록, 실험 설계 표, 위협 표(넷 추가), §5-7, D-79·D-84 행을 고쳤다. 주장 번호와 제목은 그대로다 | [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md)의 개정 |
| 2026-12-03 | 검토 둘 반영 | 원문 충실도 검토와 문서 간 정합 검토의 지적을 반영했다. PAPER-1의 대조에 Sleep의 대조 `replay-only`를 더했고, 검증 번호의 범위(V0-18 ~ V0-41)와 시간·한도를 가리키는 곳, 질문 경로의 임계 표기를 고쳤다 | [2026-12-03-p0-p1-plan.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan.md) §10 |

## 한눈에 보기

**무엇인가.** 사용자 요청의 한 부분에 대한 계획이다(**USER**, 위치는 [2026-11-18-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-11-18-discussion.md)의 「사용자 원문」 블록): 「각 단계별(최초 poc포함)논문을 쓴다면 어떤 주장을 할것이고 논문 제목, 초록을 어떻게 할지」. phase 하나가 끝날 때마다 그 phase의 전체 제품(실제 `fcl` CLI에서 끝까지 도는 제품)을 보고하는 논문을 한 편씩 쓴다. P0(시험대)부터 P6(ET)까지 PAPER-0~6이고, ET의 절차·benchmark를 따로 내는 선택 논문 PAPER-0b가 있다. 2026-12-02의 개정으로 질문의 중심이 바뀌었다. PAPER-0은 학습 없는 시험대와 Transformer 방식의 기준선 곡선을, PAPER-1은 같은 기반의 세 군(Transformer, HOPE(Sleep), Melete) 비교를 보고한다. 모든 논문은 같은 제품의 해상도가 올라가는 보고이며 한 계층만 보이는 논문, mock만 쓰는 논문, 조사만 하는 논문은 없다.

**읽는 법 세 가지.**

- 초록은 「필요한 결과 등급을 채워 PASS한 경우」의 문장이다. 등급에 못 미치면 그 주장은 pilot 문구로 바꾸고, FAIL이면 negative-result판(논문마다 제목과 주장을 준비했다)으로 낸다. 문구 규칙은 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §3과 [17-einstein-test.md](/home/jimmy/repos/full-continual-learning/docs/17-einstein-test.md) §3.2의 단별 문구 표를 따른다. 「schema가 형성됐다」는 B Schema의 조작적 증거와 인과 개입이 사전 명세 판정을 통과한 논문에서만 조건부로 쓴다(§1).
- 주장 Ck-n은 반증 가능하게 쓰고 대응 실험·지표·대조·판정 규칙의 형식·필요 등급을 붙였다. PAPER-0의 주장은 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md)의 V0-n(V0-18부터)을 가리킨다. 번호는 이어 붙였다(§1, 대응은 §15).
- 상세도는 PAPER-0과 PAPER-1이 실험 설계까지, PAPER-2·3이 중간, PAPER-4·5·6과 PAPER-0b가 제목·논지·주장의 형식·초록과 목표·gate·선택지·결정 대기다. 먼 phase의 모델 이름·규모·수치는 쓰지 않았다.

| 논문 | phase | 작업 제목(영어) | 주장 | 필요 등급 대 phase 상한 | 상세도 |
|---|---|---|---|---|---|
| PAPER-0 | P0(시험대) | Reading, Compacting, Retrieving, or Delegating: A Shared-Ledger Test Bench and Baseline Curves for Inference-Time Information Use in Frozen Language Models | C0-15 ~ C0-21 | 계약·Product 1, 기준선 2. 주장 단위로 조건을 채우면 3 시도(D-18). D-17의 새 읽기가 거부되면 기준선도 1 | 자세히 |
| PAPER-0b (선택) | P4 직후(가정, D-69) | The Experience-Conditioned Discovery Test: An Operational Protocol and Benchmark for Einstein-Style Discovery | C0b-1 ~ C0b-7 | 절차 1, ET-0·ET-1 탐색 2(가정(D-48 추천안). 이전 판은 3 시도), ET-3p 1. 두 안(§4) | 뼈대 |
| PAPER-1 | P1 | Better Than a Transformer, and at What Information Cost? Comparing Transformer Methods, HOPE with Sleep, and a Schema-Based Model on the Same Small Base | C1-8 ~ C1-17 | 우위·필요한 정보의 감소·기제의 기여 문구는 3이 필요한데 상한 2. 두 안(§5-7) | 자세히 |
| PAPER-2 | P2 | Does Familiarity Buy Shallower Computation? Quality–Compute Curves over Loops and Depth for Assimilation, Accommodation, and Schema Formation | C2-6 ~ C2-11 | 3 대 3. ET-0 주장은 탐색 2 | 중간 |
| PAPER-3 | P3 | Learning the Context Switch: Learned Judgments among Assimilation, Selective Accommodation, and Schema Formation with Clarifying Questions | C3-6 ~ C3-11 | 3 대 3. ET-1 주장은 탐색 2 | 중간 |
| PAPER-4 | P4 | Schemas That Grow: Scale, DRAM Offloading, Sleep-Based Consolidation, and Externalization of a Schema Store | C4-5 ~ C4-9 | 3 대 3(삭제 보장 없음). ET 주장은 2 이하, ET-3p는 1 | 뼈대 |
| PAPER-5 | P5 | Scaling the Comparison: Same-Base Agent Controls, Time-Capsule Bases, and a Real Consumer for a Schema-Based Model | C5-5 ~ C5-8 | 4(운용 5) 대 4(운용 5). ET-3 주장은 2 | 뼈대 |
| PAPER-6 | P6(ET) | Experience-Conditioned Discovery on Sealed Historical Targets | C6-1 ~ C6-4 | 3 대 P6 상한 제안 3(4는 OPEN) | 뼈대 |

## 1. 지위와 규칙

| 항목 | 내용 |
|---|---|
| 지위 | 논문 계획은 설계 문서의 한 부분이다. 실행하기 전에는 어떤 주장도 결과가 아니다. 논문을 쓰겠다는 약속이나 투고 일정의 승인도 아니다 |
| 증거 표기 | USER(원문이 있는 문장만) / USER-HYPOTHESIS / PROPOSAL / LITERATURE / ARCHIVE / OPEN / NOT RUN / ESTIMATE. 선행 연구는 LITERATURE이고 확인 수준(초록만 / 공개 페이지 / 본문 일부 / 2차 출처 / 미확인)을 적는다. 2026-11-18의 선행 연구 표는 [related-work.md](/home/jimmy/repos/full-continual-learning/research/2026-11-18-blueprint-et-design/related-work.md)를 따르고, 이번 재편의 조사(TR-1B·TR-1A의 선행 사례, HOPE·Sleep의 재현 재료, 정보 D의 외부 후보. 기록은 [materials.md](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/materials.md))에서 [catalog.tsv](/home/jimmy/repos/full-continual-learning/references/catalog.tsv)에 더해진 항목(A76 ~ A88, S171 ~ S209)을 ID로 인용한다. 읽은 범위는 대부분 초록과 공개 페이지이며 저자 보고의 수치는 이 문서에 옮기지 않는다 |
| 초록 | 영어 180~250단어와 한국어 요약. 결과 자리는 모두 [자리표시자]이고 수치·성능·효과 크기를 쓰지 않는다. 필요 등급을 채워 PASS한 경우의 문장으로 쓰고, 등급에 못 미치면 pilot 문구로, FAIL이면 negative-result판으로 바꾼다 |
| 주장 Ck-n | 반증 가능한 문장 하나에 대응 실험·지표·대조·판정 규칙의 형식·필요 결과 등급을 붙인다. PAPER-0b의 주장은 C0b-n이다. phase별 가설 번호는 만들지 않는다(Melete 시기의 H1~H5와 겹친다) |
| 번호 규칙 | 이번 판의 주장 번호는 2026-11-18판의 번호 뒤를 잇는다([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md)의 V0-18과 같은 규칙). 2026-11-18판의 번호는 같은 번호로 다른 뜻을 주지 않는다. 뜻이 그대로인 주장만 번호를 유지한다(PAPER-0b의 C0b-1 ~ C0b-7, PAPER-6의 C6-1 ~ C6-4). docs/19 밖에서 쓰이는 번호는 C6-1 ~ C6-4(docs/09 §5 P6의 종료 gate가 가리킨다)이고 뜻을 유지한다. 대응표는 §15 |
| 판정 규칙 | 형식과 확정 시점만 쓴다. 형식 A ~ E는 docs/18 §7.2가 정의한다(A 대조 우위형, B 보호형, C 계약형, D 비용–품질형, E 기술형). 예: A는 정보 원천 world 단위 paired bootstrap의 95% 구간의 하한이 0을 넘고 평균 차이가 최소 효과 [δ]를 넘으면 PASS. [δ]·seed 수·임계값은 dev pilot의 분산으로 봉인 전에 정하고 사용자가 승인한다. 결과를 본 뒤 고치지 않는다 |
| 결과 상태 | PASS·FAIL·INCONCLUSIVE·BLOCKED·NOT RUN. 통계적으로 유의하지 않음은 동등성이 아니다 |
| 등급과 문구 | 등급은 phase가 아니라 주장 단위로 부여한다(docs/09 §3). ET 단별 상한과 쓸 수 있는 문구는 docs/17 §3.2의 표 하나가 기준이고 여기서 값을 다시 쓰지 않는다. ET-0·ET-1·ET-2는 같은 frozen LLM 안의 arm 사이의 상대 효과이며 가정(D-48 추천안)에서는 탐색(등급 2 이하)이다. 「발견했다」는 시간캡슐 기반의 봉인 단(ET-4)에서만 쓴다 |
| 「형성」의 문구 | 「형성」은 경로(동작)의 이름이다. 「schema가 형성됐다」는 B Schema의 조작적 증거와 인과 개입(표현 제거·교체)이 사전 명세 판정을 통과한 주장에만, 범위 태그와 함께 조건부로 쓴다(docs/09 §3 문구 규칙 6). PAPER-0·0b·1에서는 쓰지 않는다. PAPER-2는 조작적 증거까지만 쓰고(「재사용과 변화량 감소가 관찰됐다」) 조건부 사용은 PAPER-3 이후다. PROPOSAL |
| 이름 | 새 phase 이름은 P0(시험대)·P6(ET)로 쓰고 2026-11-18판의 P0(NP)와 구분한다. 2026-11-03 계획의 P0는 「옛(11-03) P0」다. experiments/phase0의 「Phase-0」, 추적 우선순위 「P0~P2」와 무관하다. 모델은 세 군(Transformer 군, HOPE(Sleep) 군, Melete 군)이다. 이 문서에서 Melete는 [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md)와 같이 비교 대상인 통합 모델의 이름으로 읽는다(N-1, 확인 필요). arm 이름은 docs/18 §4(Transformer 군)와 docs/09 §5 P1(`hope`·`mel-`·`ft-`)의 것을 쓴다. suite는 「suite S-A」~「suite S-D」로 쓴다 |
| 소유 경계 | feature·flow는 docs/16, ET의 정의·지표·상한·rubric은 docs/17, V0·정보 원천·Transformer 방식 arm·실행 행렬은 docs/18, phase 정의·종료 gate·`hope-`·`mel-` arm·결정 표는 docs/09, 계산은 docs/15가 소유한다. 이 문서는 이름으로 가리키고 값을 복제하지 않는다. 「PAPER-k 묶음」은 phase k의 실행 행렬과 종료 gate의 readout에 드는 계산이다(MD-1202-M). 계산은 「PAPER-k 묶음표」라는 이름으로만 가리킨다 |
| 논문과 phase | 논문은 phase 종료 제품의 보고다. Melete의 이득은 (i) 같은 기반의 HOPE(Sleep) (ii) 같은 기반의 Transformer 방식(그 기반에서 되는 arm)과 비교해 주장하고, P0(시험대)의 강한 frozen LLM 기준선은 참고선이다. 다른 기반끼리의 비교를 통제된 architecture 비교라고 쓰지 않는다(MD-1202-I, [2026-11-22-ali-abc-evaluation.md](/home/jimmy/repos/full-continual-learning/research/2026-11-22-ali-abc-evaluation.md) §2). 비모수 schema 기억(`np0`)은 대역이 아니라 대조군이다. 뒤 논문은 그 기반에서 되는 Transformer 방식 arm을 다시 돌린 결과와 비교하고, 되지 않는 arm은 「해당 없음」과 이유를 적는다 |
| 같은 정보·계산·저장 | 모든 비교는 2026-11-22 기록 §3의 장부(외부 고유 경험 N, 외부 자료 크기, 학습 노출량, 추가 감독, 내부 생성, 계산 C, 저장 S)를 따르고 같은 N의 비교와 같은 총 C의 비교를 모두 둔다. 공통 checkpoint 위의 비교는 그 기반 위의 추가 경험 효율을 주장하며 전체 사전학습 효율과 다르다 |

**가설 문장.** 헌장([01-intent-and-charter.md](/home/jimmy/repos/full-continual-learning/docs/01-intent-and-charter.md) §4)의 두 중심 명제와 이 계획이 쓰는 세 번째 명제 후보다.

- **H-SAMPLE:** 관련 경험에서 배운 구조가 새로운 대상·표현을 가진 과제에 대한 목표 성능까지의 관측 수를 줄인다.
- **H-COMPUTE:** 경험과 통합 이후 새로운 구조 공유 사례에서 같은 정확도를 얻는 데 필요한 총 계산이 줄어든다.
- **H-DISCOVER (PROPOSAL):** 「T0까지의 세계 지식을 가진 기반 위에서, 한 인물의 경험 stream을 schema로 쌓고 미해결 불일치를 보존했다가 재조합·재구조화하는 시스템은, 같은 기반에 같은 자료를 기억 없이 또는 평면 기억으로 준 경우보다 (i) 더 적은 입력에서 (ii) 더 높은 발견 수준에 이르고, (iii) 그 차이는 stream의 내용에 특이적이다(대조 stream에서는 나오지 않는다).」 이 문장은 헌장의 두 중심 명제에 없는 세 번째 명제이므로 헌장 개정이 아니라 PROPOSAL·OPEN으로 표기한다. 판정은 TR-2의 ET-4(PAPER-6)이고 그 전 단은 탐색이다. 가정(D-48 추천안).

P0(시험대)는 학습하지 않으므로 H-SAMPLE과 H-COMPUTE를 시험하지 않는다. 두 명제는 학습하는 모델의 성질이고, PAPER-0의 비용 곡선은 PAPER-1 이후가 쓰는 Transformer 쪽 기준선이다([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §7.1).

## 2. 전체 표: phase × 논문 × 핵심 주장 × 시험 × 가설 × ET 단 × 계산

「계산」 칸은 값을 쓰지 않고 [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md)의 「PAPER-k 묶음표」(논문마다 실행 수·자원 tier·시간·비용)를 이름으로 가리킨다. 「시험」 칸은 [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §5의 TR-1B(추론 시점 비교)·TR-1A(배포 전 학습 비교)·TR-2(ET 사다리)와 2026-11-22 기록 §5의 B Schema다. ET 단 칸의 「판정」은 그 phase에서 판정 대상인 단이고 「탐색」은 등급 2 이하로만 보고하는 단이다. 이 배정은 가정(D-48 추천안)이다([09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §1.4).

| phase | 논문 | 핵심 주장(요약) | 시험 | 가설 | ET 단 | 계산 |
|---|---|---|---|---|---|---|
| P0(시험대) | PAPER-0 | 같은 장부의 시험대가 모든 arm에 돌고, 다 쓰기·compaction·검색·agent·비모수 schema 기억의 기준선 곡선이 분량·과제 종류·모델 층에 따라 어디서 갈리고 무너지는가(C0-15 ~ C0-21) | TR-1B의 시험대와 기준선 | 시험하지 않음(학습 없음) | 없음(이월 설계, docs/18 §11) | 「PAPER-0 묶음표」 |
| P4 직후(가정) | PAPER-0b | ET의 운영 절차와 ET-0·ET-1 benchmark가 끝까지 돌고 기준 시스템을 가르며 대조 stream과 누수를 잡는다. ET-3p는 절차 완주만(C0b-1 ~ C0b-7) | TR-2의 도구 | H-DISCOVER(절차) | ET-0·ET-1 탐색, ET-3p 절차 계약 | 「PAPER-0b 묶음표」 |
| P1 | PAPER-1 | 같은 기반의 세 군 비교: Transformer보다 무엇이 낫고 그 성능에 필요한 정보와 비용은 얼마인가(C1-8 ~ C1-17) | TR-1B 세 군(주 판정), TR-1A 얇게, B Schema B1·B2(탐색) | H-SAMPLE(H-COMPUTE는 측정만) | ET-0 도구 준비(탐색) | 「PAPER-1 묶음표」 |
| P2 | PAPER-2 | 경우별(동화·조절·형성) loop·depth 배분이 같은 총 계산의 고정·무작위 배분보다 낫고 깊이의 효용이 schema 가용성과 상호작용하는가(C2-6 ~ C2-11) | TR-1과 quality–compute 곡선, B1·B2·B4 | H-COMPUTE(경험·경우 효과), H-SAMPLE | ET-0 탐색 | 「PAPER-2 묶음표」 |
| P3 | PAPER-3 | 학습된 context switch와 선택적 조절, 형성과 되묻기가 규칙형 v0보다 같은 예산에서 낫고 장기 유지가 대조보다 나은가(C3-6 ~ C3-11) | TR-1의 장기 유지(A3), B3·B5, 형성의 평가 | H-COMPUTE, H-SAMPLE | ET-1 탐색 | 「PAPER-3 묶음표」 |
| P4 | PAPER-4 | schema store의 규모·DRAM offload·Sleep 정리·세션 간·외부화가 긴 horizon에서 감당되고 이득과 호환을 보이는가(C4-5 ~ C4-9) | TR-1의 긴 horizon | H-COMPUTE(SE 대 SES), H-SAMPLE | ET-1·ET-2 탐색, ET-3p 절차 계약 | 「PAPER-4 묶음표」 |
| P5 | PAPER-5 | 더 큰 기반·두 번째 기반·시간캡슐 기반·실제 consumer에서 같은 기반 agent 대조를 포함해 우위가 유지되는가(C5-5 ~ C5-8) | TR-1의 복제(같은 기반 agent 대조 포함) | H-SAMPLE·H-COMPUTE(복제) | ET-3 판정(pilot 대상, 상한 2) | 「PAPER-5 묶음표」 |
| P6(ET) | PAPER-6 | 봉인 주력 대상에서 stream 특이적 발견 곡선이 사전 명세 판정을 통과하는가(C6-1 ~ C6-4) | TR-2의 ET-4 | H-DISCOVER | ET-4 판정 | 「PAPER-6 묶음표」 |

## 3. PAPER-0 (P0(시험대): TR-1B의 시험대와 Transformer 방식 대조군) — 자세히

P0(시험대)는 무학습 단계다. 출발이 된 요청은 「모델 학습없이 non parameter 기반의 무언가로 POC검증을 먼저 해보자」(**USER** 2026-11-18, 위치는 [2026-11-18-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-11-18-discussion.md))이고, 역할은 2026-12-02에 정해졌다. **USER (2026-12-02):** 「추천대로 동의」(원문은 [2026-12-02-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-02-discussion.md)의 「사용자 원문: 결정」 블록). 동의한 대상은 assistant가 D-49로 제시한 추천이다. 물은 문구는 「추론 시점 비교의 시험대와 Transformer 방식 대조군(다 쓰기, compaction, agent)을 완성하는 단계로 다시 정의」였다. docs/20 §8의 D-49 (a) 선택지에는 「그리고 가장 강한 형태로 비모수 schema 기억」이 더 있고, 그것을 대조군에 넣는 것은 **PROPOSAL**이다. 이 논문은 Melete나 HOPE(Sleep)에 관한 주장을 하지 않는다. 대조군의 기준선을 만든다. 그래도 실제 LLM·실제 저장·실제 CLI로 끝까지 도는 완결 제품이며 mock이나 조사 단계가 아니다([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §1.4). 이 외부 frozen LLM 구성은 사용자의 최종 목표인 통합 모델이 아니다([05-integrated-architecture.md](/home/jimmy/repos/full-continual-learning/docs/05-integrated-architecture.md) §3, [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §1.3). 논문은 그 한계를 제목·초록·한계 절에서 밝힌다.

### 3-1. 제목과 논지

| 구분 | 내용 |
|---|---|
| 영어 제목 | Reading, Compacting, Retrieving, or Delegating: A Shared-Ledger Test Bench and Baseline Curves for Inference-Time Information Use in Frozen Language Models |
| 한국어 제목 | 다 읽기, 압축, 검색, 위임: frozen 언어모델의 추론 시점 정보 사용을 같은 장부로 재는 시험대와 기준선 곡선 |
| 한 문장 논지 | 정해진 분량의 정보를 시간순으로 넣고 마지막에 과제를 주는 하나의 시험대(같은 CLI, 같은 장부)에서, frozen 언어모델이 정보를 쓰는 방식(그대로 다 쓰기, compaction, 검색, agent, 그리고 가장 강한 형태로 비모수 schema 기억)의 과제 달성과 비용(호출 수, 호출마다의 context 길이, 투입 구간과 과제 구간의 e2e 시간(가정(D-53 추천안)), 총 token)이 정보 분량(한도 안, 한도 근처, 한도 초과)과 과제 종류에 따라 어떻게 달라지고 어디서 무너지는지를 같은 기반의 소형 모델 층(층 S)에서는 통제된 기준선 곡선으로, 구독 agent 제품 층(층 R)에서는 날짜와 버전이 붙은 참고선으로 보고하며, Melete에 관한 주장은 하지 않고 이 곡선은 이후 모든 논문의 대조군 기준선이 된다 |

### 3-2. 주장

PAPER-0의 주장은 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md)의 V0-n(V0-18 ~ V0-41)을 가리킨다. arm의 정의는 docs/18 §4, 판정 규칙의 형식 A ~ E와 확정 시점은 docs/18 §7.2가 소유하고 여기서는 이름과 번호만 쓴다. 통제된 비교는 층 S에서만 한다. 층 S의 모든 비교는 같은 frozen LLM·같은 revision·같은 backend·같은 장치에서 돈다. 층 R(구독 agent 제품)의 값은 날짜와 버전이 붙은 참고선이고 층 S와 같은 곡선에 겹치지 않는다(docs/18 §7.4). P0에는 가중치 갱신이 없으므로 등급 2의 필요 증거 「실제 갱신」은 「실제 LLM 호출과 실제 외부 기억 쓰기」로 읽는다(D-17의 새 읽기, 사용자 확인 대기). 필요 등급 「3 시도」는 docs/09 §3의 등급 3 조건(봉인 manifest, fresh locked cohort, 같은 예산의 대조, 구조 family 2종 이상(lure 포함), 사전 명세 충분 seed, 독립 검토)을 모두 채울 때만 3이고 하나라도 못 채우면 2다.

| Ck-n | 주장(반증 가능) | 대응 | 지표·대조 | 판정 규칙 형식 | 필요 등급 |
|---|---|---|---|---|---|
| C0-15 | 모든 arm이 같은 CLI·같은 session 프로토콜·같은 runtime 경로로 정보 D의 시간순 투입, 마지막 과제 Q, 채점, 저장과 runtime 재시작 뒤 복원, 정보의 수정·삭제 뒤 재평가를 끝까지 수행한다. 같은 입력·seed·장치에서 같은 답과 같은 장부가 나오고(결정성), 정답과 근거 목록은 runtime과 agent 도구에 닿지 않으며(누수 audit 0건), 원장 합계와 보고서 합계가 일치하고(어긋나면 INVALID), 요약·노트·추상화 문장은 관측 근거로 세어지지 않는다 | UJ0 ① ~ ⑦, V0-18 ~ V0-24 | 결정성·누수·장부 무결·저장 복원 동등·수정 삭제 동등·arm 동등 경로·생성물 격리의 검사 항목 전부 | C(계약형, 통계 없음) | 1 |
| C0-16 | 사용자는 host에서 새 디렉터리의 재현 절차를 그대로 따라 UJ0 ① ~ ⑦을 층 S에서 핵심 arm(`agent`는 도구 loop가 성립하는 기반에서만) × 분량 3칸 × 과제 4종과 되묻기 × 렌더링 둘 × 모델 둘(SmolLM2-135M과 360M, served W 8,192)로 처음부터 끝까지 돌릴 수 있고, 층 R의 gate 묶음(세계 1 × arm 5 × 칸 1 × 제품 2)이 실제 구독 제품으로 ① ~ ⑤를 끝까지 돈다 | V0-30, P0-T39 | 자동 E2E 스크립트의 완주 기록, 실측 소요 시간, 새 디렉터리 재현 기록 | C | 1(Product 확인) |
| C0-17 | 방식의 순위는 분량과 과제 종류에 따라 달라진다. 분량 3칸(`in` 0.25W, `near` 0.85W, `over2` 2W. W는 층 S의 served 한도 8,192) × 과제 4종(`recall`·`combine`·`revise`·`transfer`)의 칸 가운데 한 Transformer 방식 arm이 모든 칸에서 가장 높은 과제 달성을 내지 않는다. 방식마다 「무너지는 지점」이 과제 종류별로 기록된다(층 S의 `ctx-full`은 `over2`에서 불가. 층 R에게는 모든 칸이 제품 한도 안이다) | V0-25 | arm × 과제 종류 × 분량의 정답률 곡선과 응답 범주 비율(불가 포함), 무너짐 지점(사전에 정한 규칙: 정답률이 [q]보다 낮아지는 첫 단계 또는 불가). 헤드라인은 천장 gate(V0-34)를 통과한 칸이고 전체 칸도 함께 낸다. 층 R은 별도 패널의 참고선 | E(곡선 기술), arm 쌍의 주장은 A | 2(조건을 채운 주장은 3 시도) |
| C0-18 | 방식마다 비용 구조가 다르다. 투입 구간과 과제 구간을 따로 잰(가정(D-53 추천안)) 호출 수·호출마다의 context 길이·e2e 시간·총 token에서, 한 구간만 본 순위와 두 구간을 합한 순위가 다른 arm 쌍이 있고, 총 token의 순위와 과제 구간 e2e 시간의 순위가 다른 arm 쌍도 있다. 같은 품질 [q*]에 이르는 비용은 arm과 분량에 따라 다르다 | V0-26 | arm × 분량별 다섯 값과 추가 장부(저장 증가·색인 비용·도구 호출), 구간별 합과 P50·P95 | E(기술), 같은 품질의 비용 비교는 D | 2(D 형식의 주장은 3 시도). 시간은 같은 장치 안에서만 비교 |
| C0-19 | 나중 정보가 앞 정보를 고친 경우(`revise`)에서 요약·검색에 의존하는 arm(`ctx-compact`·`rag`)의 낡은 값 응답 비율(stale 비율)은 `in`·`near` 단계의 `ctx-full`보다 높다. 구조가 같은 새 사례(`transfer`)에서 표면은 같고 구조가 다른 lure에 속은 비율(lure 오답 비율)은 arm에 따라 다르다. 이 차이는 schema가 원인이라는 증거가 아니다 | V0-27 | `revise`의 stale 비율, `transfer`의 정답률과 lure 오답 비율, 과제 종류별 arm 순위 | A + B(다른 과제 종류가 나빠지지 않는가) | 2(3 시도) |
| C0-20 | 같은 예산 상한에서 층 S의 `np0`는 `transfer`·`combine`의 정답률이 `agent`·`rag`·`ctx-compact`보다 높고 `recall`·`revise`의 정답률은 −[ε] 안에서 유지한다. 그렇지 않으면 이 정보 원천과 이 모델에서 schema 형태의 외부 기억은 단순한 방식보다 낫지 않았다는 기준선이 된다. 어느 결과도 Melete의 주장이 아니다 | V0-28 | 과제 종류별 정답률의 arm 쌍 차이, 보호 지표, 같은 품질의 비용 | A + B(비용은 D) | 2(3 시도) |
| C0-21 | 모델 층에 따라 arm의 성립 여부와 순위가 달라진다. 층 S의 기반 후보(135M급과 360M급)에서 `agent`는 도구 호출 형식 준수율이 사전 기준 [자리표시자]에 못 미치면 해당 없음이고(docs/18 §6.2의 가정이며 결과가 아니다) 같은 분량 칸에서의 곡선도 모델마다 다르다. 층 R의 구독 agent 제품은 참고선으로 나란히 보고한다. 해당 없음은 이유와 함께 기록한다 | V0-29 | arm별 성립 여부(형식 준수율, 도구 호출 형식 준수율), 층별 곡선 비교 | E | 2 |

**논문 본문에서 앞세우는 주장.** C0-17 ~ C0-20이다. C0-15·C0-16은 계약 표(부록 성격), C0-21은 모델 층과 한계 절에 둔다. 사전 가설의 방향은 선행 보고와 같다(§3-5): 한도 안에서는 그대로 다 쓰기가 강하고, 압축은 수정 사건을 놓치기 쉽다. 가설과 달라도 그대로 보고한다.

**쓸 수 있는 문구와 없는 문구.** P0(시험대)의 결과는 모두 대조군 사이의 비교다. 쓸 수 있는 말은 「이 정보 원천·이 모델·이 분량 단계·이 seed 집합에서 [arm]의 [과제 종류] 정답률은 …였다(구간)」까지이고, 조건을 채운 주장은 「같은 예산 상한의 대조 대비 …(PASS)」(등급 3)까지다. 「schema가 형성됐다」, 「schema 이득」, 「Melete가 낫다」, 「학습 한계를 넓혔다」, 「통합 모델이 필요하다」, 「다른 기반 사이의 architecture 비교」는 P0의 어떤 결과에도 쓰지 않는다(docs/18 §7.2). 어느 arm이 이기든 그것은 기준선이며 실패가 아니다. 계약 항목이 FAIL이거나 바닥·천장 조건이 깨지면 docs/18 §12.2의 분기를 따른다.

**층 R(구독 agent 제품)의 값에 쓰는 문구(2026-12-03, docs/18 §7.4).** 층 R의 값은 「제품·버전·모델·effort·날짜가 붙은 참고선」이다. 표 머리와 그림 범례에 그 다섯을 적고 같은 쪽에 「서로 다른 모델 크기·학습·내장 지시를 가진 제품」이라는 한 문장을 둔다. 쓸 수 있는 말은 「제품 agent가 같은 D와 Q에서 낸 값(참고)」, 「이 날짜와 이 버전에서 관찰했다」, 「층 S의 같은 기반 값과 나란히 보고한다」다. 「Melete가 Claude Code나 Codex CLI보다 낫다(못하다)」, 「같은 조건에서」, 「공정한 비교」, 「통제된 비교」는 쓰지 않고, 세계 4개에서는 가설 검정을 하지 않으므로 제품 사이의 우열도 쓰지 않는다. 층 S와 층 R의 e2e 시간이나 token을 같은 곡선에 겹치지 않는다. 구독 로그인으로 수정하지 않은 바이너리를 사용자 본인의 실행기에서 실행했다는 것과, 구독으로 무인 실행하는 것의 약관상 위치(명시적 금지도 허용도 찾지 못했다, D-78)를 한계 절에 적는다(PROPOSAL).

**필요 등급과 phase 상한(D-17, D-18).** P0의 상한은 계약 1, 기준선 2이고 주장 단위로 조건을 채우면 3을 시도한다([09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §3). 이 논문의 기준선 주장(C0-17 ~ C0-21)이 어느 등급으로 나가는지는 두 결정에 달렸다.

| 경우 | PAPER-0의 주장 등급 | 문구 |
|---|---|---|
| D-18 (a): sealed readout을 P0 종료 gate에 넣고 등급 3 조건을 채운 주장 | 해당 주장만 3 시도 | 「이 정보 원천·이 모델·이 seed 집합에서 같은 예산 상한의 대조 대비 …(PASS)」. 범위 태그 필수 |
| D-18 (b) 또는 조건 일부 미충족 | 2 | 「이 pilot 범위에서 관측했다 / 사전 명세 대조를 통과(미달)했다」와 구간 병기 |
| D-17의 새 읽기(「실제 갱신」 = 실제 LLM 호출과 실제 외부 기억 쓰기)가 거부됨 | C0-17 ~ C0-21의 상한이 1 | 계약 통과와 기술만. 효과 문구 없음 |

### 3-3. 초록

초록은 필요 등급(주장별로 위 표)을 채워 PASS한 경우의 문장이다. 등급에 못 미치는 주장은 「이 pilot 범위에서 관측했다」로, FAIL이면 §3-8의 문장으로 바꾼다.

**English abstract.** Language models are given information in a few ways: all of it in the context, a running summary, retrieved passages, or an agent that writes and reads files. Reports compare them pairwise on different tasks, models, and cost definitions, and rankings disagree. We build a test bench in which information is fed in time order, the task comes only afterward, and every method runs through the same command-line interface and ledger. The ledger records the number of model calls, the context length of each call, end-to-end time for the feeding and task segments separately, total tokens, and task attainment, plus storage and tool costs. We compare no information, full context, compaction, retrieval, an agent with file and retrieval tools, and, as the strongest form of the family, a non-parametric schema memory, on frozen small models that match the base of later stages. Subscription agent products run on the same tasks are reported as dated reference lines, not controlled comparisons. Volume ranges from within the context limit to beyond it; tasks range from simple recall to combining pieces, later corrections, and new cases that share structure. No weight is updated. [Result placeholder: the volume at which each method breaks, by task type.] [Result placeholder: cost structure in the feeding and task segments.] [Result placeholder: where the strongest non-parametric method beats simpler ones, and where it does not.] Methods inapplicable at the small base are reported as such. These curves are baselines, not claims about any learned model.

**한국어 초록.** 언어모델에 정보를 주는 방식은 통째로 context에 넣기, 누적 요약, 검색, 파일을 읽고 쓰는 agent로 갈리는데, 지금까지의 비교는 한 번에 두 방식을 서로 다른 과제·모델·비용 정의에서 견주었고 순위도 엇갈린다. 이 논문은 하나의 정보 묶음을 시간순으로 넣고 마지막에만 과제를 주며 모든 방식이 같은 CLI와 같은 장부를 지나는 시험대를 만든다. 장부는 LLM 호출 수, 호출마다의 context 길이, 정보 투입 구간과 과제 구간을 따로 잰 e2e 시간, 총 token, 과제 달성 정도를 적고 저장 증가·색인 비용·도구 호출을 더한다. 정보 없음, 그대로 다 쓰기, compaction, 검색, 파일과 검색 도구를 가진 agent, 그리고 이 계열의 가장 강한 형태로 비모수 schema 기억을 뒤 단계의 기반과 같은 작은 모델에서 통제해 비교한다. 구독으로 쓰는 agent 제품은 같은 과제에서 낸 값을 제품·버전·날짜가 붙은 참고선으로 따로 보고하며 통제된 비교로 쓰지 않는다. 정보 분량은 context 한도 안에서 한도 초과까지, 과제는 단순 회수·여러 조각의 결합·나중 정보가 앞 정보를 고친 경우·구조가 같은 새 사례다. 가중치는 한 번도 바꾸지 않는다. [결과 자리표시자: 과제 종류별로 방식이 무너지는 분량.] [결과 자리표시자: 투입 구간과 과제 구간의 비용 구조.] [결과 자리표시자: 가장 강한 비모수 방식이 단순한 방식보다 나은 범위와 그렇지 않은 범위.] 작은 모델에서 성립하지 않는 방식은 해당 없음으로 밝힌다. 이 곡선은 어떤 학습 모델에 대한 주장이 아니라 이후 모든 단계가 비교되어야 할 기준선이다.

### 3-4. 실험 설계

| 항목 | 계획(PROPOSAL) |
|---|---|
| 실험 환경 (HW / SW / 모델 고정) | HW: 기본 계획의 클라우드 비용은 0이다. 사용자가 재현하는 종료 gate(층 S)는 host(CPU 8코어 16스레드, RAM 27GB, GPU 없음)에서 돌고, 층 S의 dev·sealed 대량 readout은 노트북 GPU(12GB)에서 돈다. 층 R의 구독 agent 제품은 host에서 호출한다. 한 비교 안의 arm은 같은 장치·같은 backend·같은 dtype을 쓰고 층 S와 층 R의 시간과 곡선을 한 비교에 섞지 않는다. 시간과 한도는 docs/18 §8, §14와 docs/15 §6.4의 2026-12-03 소절이 가진다(「PAPER-0 묶음표」의 값은 클라우드로 돌릴 때의 2026-12-02 추정이다). SW: 실제 `fcl` CLI(`--group transformer --base --arm`), session 프로토콜(stdio JSON-lines), 별도 프로세스 runtime, agent 도구 sandbox(실행 디렉터리 안의 파일 쓰기·읽기·목록·어휘 검색·자기 노트 RAG), state store, 분리된 evaluator(정답과 근거 목록은 여기에만), 증거 원장(run ID·hash·환경·실제 호출 수와 비용). 모델 고정: 층 S는 P1의 기반과 같은 소형 공개 모델(SmolLM2-135M-Instruct와 SmolLM2-360M-Instruct, served 한도 W 8,192. 후보는 기반 선택 spike(P0-T25)가 가르고 D-55·D-63이 정한다). 층 R은 구독 agent 제품 Claude Code와 Codex CLI(모델·effort·제품 버전을 날짜와 함께 고정, D-78. Antigravity는 D-80). 선택 층 O는 8B 공개 모델을 빌린 GPU에서 돌리는 이전 판의 층이고 기본 계획에 없다(D-19, D-46, D-04). 층 S는 revision·tokenizer hash·seed를 고정한다. **환경 통제**는 docs/18 §13을 따른다. 층 R은 사용자 설정·메모리·hook·MCP 차단, API 키 제거, 작업 디렉터리 격리, 모델·effort·버전 고정, 직렬 실행, 순서 무작위화, 원시 출력 보존이다. 층 S는 환경 lock, 결정성 설정, seed, revision hash, greedy다. 후보 표는 docs/18 §6 |
| 학습 data | 학습 없음(gradient 0회, 세션 전후 가중치 hash 동일). 대신 기억에 넣는 정보 D: 정보 원천은 D-56 대기이고 가정(D-56 추천안)으로 같은 생성기가 만든 지어낸 세계를 쓴다. 구조 family는 F1(역할–결과 규칙표)과 F2(보고선 상속), 낯선 구조 전용 F3이고, 렌더링은 둘(관측 조각 약 38 token, 문서 약 185 token의 식 어림)이며 문장은 템플릿으로만 만든다. 외부 공개 자료(c)는 기본 계획에서 쓰지 않는 복제·참조선 후보다(후보 14개의 분량·라이선스·누수·과제 생성 가능성은 [materials.md](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/materials.md) §4). 분할 단위는 문장이 아니라 정보 원천 world이고 dev world와 sealed world는 seed·구조 매개변수를 분리한다. D와 Q는 renderer와 paraphrase를 분리한다(docs/18 §3) |
| test data | 과제 Q 4종(`recall`·`combine`·`revise`·`transfer`)과 되묻기 문항(`unknown`), 분량 3칸(`in` 0.25W, `near` 0.85W, `over2` 2W. 같은 세계의 앞부분을 잘라 만들고 W는 층 S의 served 한도 8,192이며 층 R에게는 모든 칸이 제품 한도 안이다. docs/18 §3.3). 규모 「작게」는 dev 세계 10, sealed 세계 40이고 층 R readout은 sealed 세계의 앞 4개다. sealed cohort는 봉인 manifest hash의 시각 뒤에 만든 fresh world다. 정답은 선택지 없는 생성의 결정론 매칭(LLM 판정 모델 없음)으로 채점하고 응답 범주(정답·오답·형식 실패·보류·불가·INVALID)를 따로 센다. **천장 gate(V0-34):** 근거 조각만 준 천장(`oracle-ctx`)의 Wilson 95% 구간 하한이 사전 기준 [θ_ceil] 이상(제안값 0.60)인 칸만 그 기반의 헤드라인에 쓰고 나머지는 진단으로 보고한다. 칸 단위로만 거르고 문항을 모델 출력으로 고르지 않는다. 누수 통제: nonce 어휘, 정보 없음 arm `base`의 바닥 확인(바닥이 아니면 dev에서만 원천 조정), 근거 조각만 준 천장 조건, 다수결·마지막 값 복사 같은 trivial baseline, 식별 가능성 audit(식별 불가 질의는 삭제하지 않고 모호 사례로 보존), 문서형 renderer에는 오염 probe |
| 비교 대조 | 층 S의 arm: `base`(바닥), `ctx-full`(그대로 다 쓰기), `ctx-compact`(compaction), `rag`(agent 없는 검색), `agent`(file 읽기·쓰기·검색과 RAG 도구를 가진 loop. 도구 loop가 성립하는 기반에서만이고 아니면 해당 없음), `np0`(비모수 schema 기억, agent 계열의 가장 강한 형태. 층 S 전용), 진단 `oracle-ctx`. 층 R의 arm: `np0`를 뺀 다섯과 진단 `base-agent`(제품에 비모수 schema 기억을 꽂을 곳이 없다). 선택(dev, 층 S): `np1`, `np2`, `insight`, `concept`, 진단 `ctx-trunc`. 층 S의 모든 arm은 같은 frozen LLM과 같은 예산 상한 벡터(호출 수·token·저장 bytes·도구 호출·wall)를 쓰고 상한을 넘은 실행은 INVALID다. 층 R은 같은 제품·모델·effort를 쓰고 지시문과 도구만 arm마다 고정하며 예산 상한 대신 한도 보호값과 wall·step 상한을 manifest에 둔다. dev 조정 횟수는 arm마다 같은 상한이며 원장에 남긴다. 층 R의 구독 agent 제품은 모델 크기·학습·내장 지시·도구가 P1의 기반과 다르므로 참고선이다. 선택 층 O(8B 공개 모델)도 참고선이다 |
| 객관 증명 | 사전 명세(primary 지표·통계·multiplicity·최소 효과·seed 수·world 수·예산 상한·무너짐 기준을 dev pilot의 분산으로 봉인 전에 정하고 사용자가 승인, D-05, P0-T36) → manifest hash 봉인 → fresh cohort 생성 → sealed readout 한 번(같은 cohort 재사용 금지, 종료 gate에 넣을지는 D-18). 통계는 world 단위 paired bootstrap과 다중 비교 보정이고 한 world 안의 질문 반복을 독립 표본으로 세지 않는다. 구현자와 다른 독립 검토. 층 R은 반복 잡음과 canary를 재고(P0-T51), 닫힌 제품이라 통제할 수 없는 항목은 제품·버전·날짜를 붙여 보고한다. 결과 상태와 등급을 필수로 찍는 보고와 금지 문구 검사기. 재현 절차를 새 디렉터리에서 그대로 따라 UJ0이 도는지 확인. 세계 생성기·평가 harness·manifest·원장 요약·재현 절차를 공개한다(공개 범위 D-44) |

### 3-5. 선행 연구와 차별점

선행 연구의 확인 수준은 대부분 초록과 공개 페이지이고 일부(S171, S172, S197)만 본문 일부를 요약기 경유로 읽었다. 저자 보고의 수치는 이 문서에 옮기지 않았으며 제출 전에 재조회한다(D-40).

- **가장 가까운 것은 두 방식씩 비교한 평가다.** 사실 기반 기억과 long-context를 비용–성능으로 비교하며 쓰기 비용과 읽기 비용을 나눈 분석(S171), 기억 시스템 8종과 색인 없이 grep·read로 원문을 뒤지는 agent harness와 「기억 없음」 long-context 기준선을 정확도·질문당 token(구축과 질의 분리)·구축 wall-clock·질문당 LLM 호출 수로 비교한 평가(S172), RAG 계열 대 파일을 뒤지는 coding agent를 지연과 함께 비교한 LongMemEval-V2(S173), 이력 길이별 full-context 대 기억 시스템(ConvoMem, S177), 능력별 평가(LongMemEval S29, MemoryAgentBench S30), 장문맥 벤치마크(RULER S184, HELMET S182, BEAM S183, BABILong S190)가 있다. 파일을 도구로 뒤지는 agent의 선례는 Letta의 file 도구(S189, 업체 글)다.
- **방식의 순위는 평가마다 엇갈린다.** long-context가 낫다는 보고(S171, S172, S177, S180, S181), 파일을 도구로 뒤지는 agent가 낫다는 보고(S172, S173, S189), 기억 시스템이 낫다는 보고(S74, BEAM의 LIGHT)가 같이 있다. 모델·이력 길이·과제 종류·채점기가 달라서라고 읽는다(작성자 해석). 분량 축과 과제 종류 축을 따로 두는 이 시험대의 설계는 그 불일치를 드러내는 방향과 맞는다.
- **비용 축의 정의가 평가마다 다르다.** token(S171), token과 호출 수와 wall-clock(S172), 전경 지연과 prefix cache 재사용(CompactionBench S187), 비동기 처리(S188)가 각각 다르다. S172는 작은 호출을 길게 이어 KV cache가 빗나가면 token이 적어도 wall-clock이 는다고 보고했다. 호출 수·호출마다의 context 길이·e2e 시간·총 token을 따로 재는 사용자의 측정 항목(**USER**: 「몇번의 llm 호출, 매 호출 시 context length와 e2e time, total used token과 과제달성 정도를 측정」)은 이 선례와 맞는다.
- **compaction과 수정 사건.** compaction이 제약을 조용히 잃는다는 보고(S174, S175)는 C0-19의 사전 가설의 근거다. 「나중 정보가 앞 정보를 고친 경우」의 선례는 LongMemEval의 knowledge updates(S29), MemoryAgentBench의 Conflict_Resolution 분할(S30), 현재 상태와 폐기된 상태로 답함을 따로 채점한 StateMemBench(S178), 갱신된 사실 대신 옛 사실을 계속 선호한다는 KUP(S197)다.
- **`np0`의 선행.** 비모수 군집 기억(Bayesian Cheatsheet S52)과 갱신·대체·맥락 분기·새 schema 생성 판정에 version·provenance를 더한 기억(MINDSET S53)이 가장 가깝다. 생명주기 판정과 version 자체가 새롭다고 쓰지 않는다. 통찰·전략·개념 기억(ExpeL S62, Dynamic Cheatsheet S63, ReasoningBank S64, ArcMemo S66)은 선택 arm `insight`·`concept`의 선행이고, 저장된 추상이 오류를 재생산한다는 보고(S67)는 C0-15의 생성물 격리 계약의 근거다.
- **읽은 범위에서 찾지 못한 것(전수 조사가 아니므로 「없다」가 아니다).** (a) 그대로 다 쓰기·compaction·검색·agent를 같은 과제·같은 모델·같은 장부에서 비교한 평가, (b) 호출 수·호출마다의 context 길이·e2e 시간·총 token·과제 달성을 모두 보고한 평가, (c) 정보 투입 구간과 과제 구간의 시간을 나눠 보고한 평가, (d) 작은 모델(1.7B급 이하)과 큰 모델을 같은 기반 층으로 비교한 평가. 이 논문이 다르게 주장하는 것은 방식의 우열이 아니라 같은 장부와 두 구간의 시간, 분량·과제 종류·모델 층에 걸친 지도, 그리고 이후 모든 phase가 같은 CLI로 다시 쓰는 시험대다.
- **정보 D의 외부 후보**(FictionalQA S192, continual-internalization/benchmark S195, MemoryAgentBench S30, LongMemEval S29 등)는 분량·라이선스·누수·과제 생성 가능성이 후보마다 다르다. 네 과제 종류 가운데 「구조가 같은 새 사례」를 갖춘 공개 자료는 찾지 못했으므로 합성 생성기가 필수 재료다. 선택은 D-56이다.

### 3-6. 그림·표 계획

| 번호 | 내용 | 대응 주장 |
|---|---|---|
| Fig 1 | 시험대의 구조(프로세스 경계, session 프로토콜, evaluator 분리, 장부)와 UJ0의 일곱 단계 | C0-15, C0-16 |
| Fig 2 | 분량–정답률 곡선(층 S의 arm별, 과제 종류별 네 패널, 불가 표시. 층 R은 제품·버전·모델·effort·날짜를 머리에 붙인 별도 패널의 참고선) [자리표시자] | C0-17 |
| Fig 3 | 분량–비용 곡선: 호출 수, 호출마다의 context 길이 분포, 투입 구간과 과제 구간을 나눠 쌓은 e2e 시간, 총 token(층 S와 층 R을 같은 곡선에 겹치지 않는다) [자리표시자] | C0-18 |
| Fig 4 | 같은 품질 [q*]에서의 비용(구간별)과 한 구간만 본 순위 대 합의 순위 [자리표시자] | C0-18 |
| Fig 5 | `revise`의 stale 비율과 `transfer`의 lure 오답 비율 [자리표시자] | C0-19 |
| Fig 6 | `np0` 대 `agent`·`rag`·`ctx-compact`의 과제 종류별 차이 [자리표시자] | C0-20 |
| Tab 1 | arm 정의표와 예산 상한 벡터 | 전체 |
| Tab 2 | 장부의 정의(다섯 값과 추가 장부)와 2026-11-22 기록 §3 계약과의 대응 | C0-18 |
| Tab 3 | 모델 층별 arm 성립표(해당 없음과 이유) | C0-21 |
| Tab 4 | 주장별 결과 상태·등급·문구, 계약 gate 결과(V0-18 ~ V0-24, V0-30) | 전체 |

### 3-7. 타당성 위협

| 위협 | 내용 | 대응 |
|---|---|---|
| frozen LLM의 사전 지식 | 정보 D 없이도 풀리면 방식의 차이가 아니라 사전 지식을 잰다 | nonce 어휘, `base`의 바닥 확인, 오염 probe. 문서형 renderer와 외부 자료에서는 완전히 막지 못한다 |
| 대조군의 약화 | `agent`나 `ctx-compact`가 약하게 구현되면 `np0`가 이겨 보이고 뒤 phase의 Melete도 약한 대조를 이긴 것이 된다 | arm마다 같은 dev 조정 횟수, 간이판 표기와 설계 차이 기록, 공개 구현 사용 여부(D-22, D-66). 「표준 agent 방식」이라고 쓰지 않는다 |
| 호출 수와 비용의 교란 | 더 많은 호출을 쓴 방식이 더 잘하는 것은 당연할 수 있다 | 같은 예산 상한, 다섯 값을 나란히 보고, 같은 품질에서의 비용 비교(형식 D) |
| 긴 context의 host 시간과 served W | 층 S는 모든 후보의 served W를 8,192로 고정하고 층 R에게는 모든 칸이 제품 한도 안이라, 비율 축은 층 S에만 있다 | 비율 축과 절대 token 축을 함께 낸다(D-67). 층 R의 곡선은 비용 곡선으로만 쓴다 |
| 작은 모델의 형식 실패 | 135M급에서 도구 호출·요약·판정 형식이 깨지면 arm이 성립하지 않는다 | 형식 준수율을 재고 해당 없음을 이유와 함께 기록한다. 같은 기반 비교에서 빠지는 arm은 D-55의 입력이다 |
| 제품 참고선의 오독 | 층 R의 값을 같은 조건의 통제된 비교로 읽을 위험. 제품은 모델 크기, 학습, 내장 지시, 도구가 P1의 기반과 다르고 서버 쪽에서 날마다 바뀐다 | 제품·버전·모델·effort·날짜를 표 머리에 붙이고 층 S와 곡선을 겹치지 않으며 세계 4개에서는 제품 사이의 가설 검정을 하지 않는다(docs/18 §7.4) |
| 구독 한도와 약관 | 구독으로 무인 실행하는 것의 약관상 위치는 명시적 금지도 허용도 찾지 못했고(Antigravity는 수정하지 않은 CLI의 headless 실행을 명시적으로 허용한다), 한도 소비가 사용자의 다른 작업을 막을 수 있다 | D-78 승인 뒤에만 실행한다. 소량·직렬·한도 보호 규칙(하루 상한은 D-81)을 지키고, 한도에 닿으면 다른 계정·모델·API 키로 넘어가지 않고 기다려 같은 run을 재개한다 |
| 천장 gate의 한정 | 소형 기반이 근거만 줘도 못 푸는 칸이 헤드라인에서 빠져 결과가 단순한 칸에 한정될 수 있다 | 게이트 통과 문항과 전체 문항을 둘 다 내고, 한정은 결과가 아니라 설계의 상한으로 적는다(docs/18 §3.5) |
| 생성기의 인공성 | 반복이 많으면 compaction이 쉽고 방해 조각이 쉬우면 검색이 과하게 유리하다 | 원천의 반복도 보고, 표면이 비슷한 방해 조각, 난이도는 dev에서만 조정. 결과를 자연어 일반으로 넓히지 않는다(P5) |
| 「무너짐」의 사후 정의 | 곡선을 본 뒤 기준을 정하면 원하는 결론을 만들 수 있다 | 기준을 봉인 manifest에 쓰고 시도 수를 원장에 남긴다 |
| 생성물 오염 | 요약·노트·추상화가 틀리면 이후 답을 오염시킨다 | origin 태그와 근거 root 분리(C0-15). 생성물의 품질 자체는 보장하지 않는다 |
| 장치·수치 비결정성 | 장치와 batch 구성으로 같은 입력의 출력과 시간이 달라질 수 있다 | 같은 장치, 잡음 바닥 ν, 장치가 다른 시간을 한 곡선에 올리지 않는다 |
| 정보 원천 미결정 | D-56이 정해지지 않았다 | 선택 기준표와 후보를 docs/18 §3에 두고 결정 전에는 합성 원천을 기본으로 계획한다 |
| 문헌 확인 수준 | 선행 평가와 agent 기억 방법의 확인 수준이 초록·공개 페이지다 | 제출 4주 전 재조회 gate(D-40) |

### 3-8. negative-result판

PAPER-0의 주장은 대조군 사이의 비교이므로 어느 결과도 기준선이며 FAIL이 아니다. negative-result판은 C0-20에서 비모수 schema 기억이 단순한 방식보다 낫지 않았을 때(Melete 시기의 교훈과 같은 방향, ARCHIVE) 또는 계약 항목이 끝내 성립하지 않았을 때 쓴다.

| 구분 | 내용 |
|---|---|
| 영어 제목 | When Simple Methods Are Enough: A Negative Result for a Non-Parametric Schema Memory against Context, Compaction, Retrieval, and Agent Baselines |
| 한국어 제목 | 단순한 방식으로 충분할 때: 다 쓰기·compaction·검색·agent 기준선을 넘지 못한 비모수 schema 기억의 음성 결과 |
| 주장 | 이 정보 원천과 이 모델에서 `np0`의 이득은 같은 예산 상한의 `agent`·`rag`·`ctx-compact` 대비 확인되지 않았다. 병목을 과제 난이도, 검색 key 품질, 추상화 품질, 판정 임계, 예산 중 어디에 두는지 분리해 보고하고 그 범위에서 복잡한 구조의 필요성을 주장하지 않는다. 뒤 phase의 Melete는 가장 강한 대조군(이긴 arm)과 비교한다 |
| 근거 | docs/18 §12.2의 분기표. FAIL을 소급 PASS로 바꾸지 않고 `np0`만 다시 조정하지 않는다 |

### 3-9. 투고 후보와 앞 논문에 대한 의존

- **투고 후보(미확정, 일정은 사용자 결정).** 상시 접수 TMLR는 기술적 정확성 중심이라 시험대와 기준선 보고에 친화적일 수 있다. 평가를 연구 대상으로 삼는 평가·데이터 성격 트랙(NeurIPS의 Evaluations and Datasets 트랙은 2026년 회차 기준이며 2027 공지는 확인하지 못함)도 후보다. 연 1회 ML 학회는 다음 회차의 공지를 확인해야 한다. 마감과 성격은 [related-work.md](/home/jimmy/repos/full-continual-learning/research/2026-11-18-blueprint-et-design/related-work.md) §6의 투고처 표(2026-11-18 열람)를 따르며 제출 계획 시점에 다시 확인한다(D-40).
- **앞 논문에 대한 의존.** 없음(첫 논문). 이 논문의 UJ0·arm·세계 생성기·평가 harness가 이후 모든 논문의 회귀 gate와 대조군이 된다. PAPER-0b의 ET-3p는 이 논문의 `np0` arm을 시스템으로 쓰지만 결과에는 의존하지 않는다.

## 4. PAPER-0b (선택: ET 절차·benchmark 논문) — 뼈대

선택 동반 논문이다. 낼지와 시점은 사용자 결정이다(D-38, D-69). 사용자 원문의 「최종적으로는 아인슈타인 테스트 통과를 목표로 함」(**USER**)에서 출발한 경험 조건부 발견 시험(ET)의 운영 정의가 이 논문의 중심이다. ET의 정의·stream 설계·rubric·누수 통제·통과 기준은 [17-einstein-test.md](/home/jimmy/repos/full-continual-learning/docs/17-einstein-test.md)가 소유하고 이 논문은 그것을 절차·benchmark로 보고한다. 「아인슈타인 테스트 통과」라는 문구는 쓰지 않는다(공개된 실행 절차가 없는 시험을 운영 정의로 바꿔 시험하는 것이므로, D-34).

이전 판은 이 논문을 P0 직후로 계획했다. 이번 재편에서 ET-0·ET-1·ET-3p의 run은 P0(시험대)의 범위에서 빠졌고(docs/18 §11), ET-0는 P1~P2의 도구 준비와 탐색, ET-1은 P3~P4의 탐색, ET-2는 P4의 탐색, ET-3p(절차 계약)는 P4다(MD-1202-K, 가정(D-48 추천안)). 그래서 세 단이 모두 갖춰지는 가장 이른 시점은 P4이고, 이 논문의 시점을 P4 직후로 가정한다. ET-3p의 시스템은 이전 판의 「무학습 NP 시스템」에서 P0(시험대)의 `np0` arm으로 읽는다.

### 4-1. 제목과 논지

| 구분 | 내용 |
|---|---|
| 영어 제목 | The Experience-Conditioned Discovery Test: An Operational Protocol and Benchmark for Einstein-Style Discovery |
| 한국어 제목 | 경험 조건부 발견 시험(ET): 아인슈타인식 발견의 운영 절차와 benchmark |
| 한 문장 논지 | 「T0까지의 세계 지식을 가진 기반 위에 한 인물의 경험 stream을 시간순으로 넣고 checkpoint마다 중립 probe로 발견 수준을 채점한다」는 시험을 입력 tier·대조 stream·입력 내재 수준·누수 감사를 갖춘 실행 가능한 절차로 정의하고, 합성(ET-0)·재분장(ET-1) benchmark에서 그 절차가 강도를 아는 기준 시스템을 가르고 대조 stream과 누수를 잡는지 탐색하며, 공개 시간캡슐 모델 위 ET-3p에서 절차가 끝까지 도는지만 확인한다 |

### 4-2. 주장

번호는 이전 판과 같고 뜻도 같다(유지). 바뀐 것은 시점, 시스템 이름(ET-3p의 시스템은 `np0` arm), 기준 시스템의 arm 이름, 필요 등급이다. 판정 규칙의 형식은 docs/18 §7.2의 A ~ E를 쓴다. ET-0·ET-1·ET-2의 결과는 가정(D-48 추천안)에서 탐색이므로 등급 2 이하다(§4-5의 두 안).

| Ck-n | 주장(반증 가능) | 대응 실험 | 지표·대조 | 판정 규칙 형식 | 필요 등급 |
|---|---|---|---|---|---|
| C0b-1 | ET 절차(기반 모델 지정 → stream 투입 → checkpoint probe → 발견 곡선 보고 → 누수 감사)가 실제 `fcl` CLI에서 ET-0·ET-1·ET-3p 모두 끝까지 돈다 | docs/17 §10.3의 계약 gate EC-1 ~ EC-7과 docs/18 §11.4가 더하는 두 항목 | 감사·시간 필터·모델 사용 규칙·상태 해시·채점·보고·원장의 체크리스트 | C(계약형, 통계 없음) | 1 |
| C0b-2 | (민감도) ET-0 benchmark의 발견 수준 곡선은 강도를 아는 기준 시스템(진단 상한 `oracle`, 하한 `base`, Transformer 방식 arm, 그 시점에 있으면 `hope`·`mel-full`)을 순서대로 가르고 `base`는 floor에, `oracle`은 ceiling에 붙지 않는다 | suite S-B(docs/18 §11.1) | 발견 수준 곡선(최초 발견 시점·최고 수준·곡선 아래 면적), ceiling·floor | A + B | 2(탐색). D-48 (b)이면 3 시도 |
| C0b-3 | (stream 특이성 검출력) 같은 구성자·같은 규칙으로 만든 대조 stream(없음·순서 섞기·결론이 다른 stream·무관 stream·핵심 입력 제거)에서 시스템 곡선이 대상 stream보다 낮고, 그 차이는 입력 내재 수준을 통제해도 남는다. 대조에서도 같은 곡선이 나오면 benchmark는 stream 특이성을 재지 못하는 것이다 | ET-0 세계의 대조 stream | 특이성 지표(구성요소·seed 짝의 차), 입력 내재 대비 초과, 오발견율 | A | 2(탐색). D-48 (b)이면 3 시도 |
| C0b-4 | (채점 신뢰도) 입력 stream 자체를 같은 rubric으로 채점한 입력 내재 수준을 쓰면 요약 arm(`ctx-compact`)의 출력이 입력을 옮겨 적은 것으로 판정되어 되풀이와 초월이 구분되고, 맹검 채점자 간 일치도는 [κ_min] 이상이다 | docs/17 §7.5·§9.6 | 채점자 간 일치도, 입력 내재 수준 대 출력 수준 | A(일치도 하한) | 2 |
| C0b-5 | (누수·오염 감사 민감도) 의도적으로 주입한 누설 항목과 오염 사례를 항목·stream·기반 모델·인프라 네 층의 감사가 사전 정한 비율 이상 검출한다 | 누수 주입 시험 | 주입 대비 검출률, 누설도 채점의 일치 | A(검출률 하한) | 2 |
| C0b-6 | (재분장 보존성) ET-1 재분장 사례는 원 사례의 구조 구성요소를 보존하면서(평가자 대조), 모델이 원 사례를 알아보는 오염 probe 정확도는 [임계] 이하다 | suite S-C(docs/18 §11.2) | 구성요소 보존 점검, 오염 probe 정확도 | B | 2(탐색) |
| C0b-7 | 공개 시간캡슐 모델 위 pilot 대상 하나에서 `np0` arm이 절차를 완주하고 감사·채점·원장 기록이 계약을 통과한다. 발견 곡선은 기술 보고로만 싣고 발견 여부를 주장하지 않는다 | ET-3p run(docs/18 §11.4) | 계약 체크리스트, 누설도 채점 결과, 입력 내재 수준 | C | 1(탐색, 결과 주장 없음) |

**문구.** ET-0 결과는 「이 합성 family·이 frozen LLM·이 seed 집합에서 arm 사이의 상대 차이를 관측했다」까지, ET-1은 「오염 probe 수치([값])와 함께 arm 사이 상대 차이를 관측했다」까지, ET-3p는 「절차가 끝까지 돌았고 감사·채점·원장 기록이 계약을 통과했다」까지다. 「발견했다」·「재현했다」·「확증」·「성공」은 쓰지 않는다([17-einstein-test.md](/home/jimmy/repos/full-continual-learning/docs/17-einstein-test.md) §3.2).

### 4-3. 초록 뼈대

초록은 필요 등급(위 주장 표)을 채워 PASS한 경우의 문장이다. 등급에 못 미치는 주장은 「이 pilot 범위에서 관측했다」로, FAIL이면 §4-6의 negative-result판 문장으로 바꾼다.

**English abstract.** A widely discussed proposal asks whether an AI system that knows the world only up to a historical date can reach a later breakthrough, but proposals so far outline the idea without an executable protocol, controls, or leakage audits. We define an experience-conditioned discovery test as such a protocol. A person's experience stream, composed of reading, observation, notes, questions, discussion, and trials, is fed in time order to a system built on a base model, and neutral probes at pre-registered checkpoints score the level of discovery on a shared scale from no discovery to paper-level systematization. The protocol specifies input tiers that separate dated primary sources from retrospective reconstruction and plausible synthesis, control streams that remove, shuffle, replace, or ablate the stream, an input-inherent level that separates repetition of the input from going beyond it, per-item date and leakage scoring, and contamination probes. We release a benchmark ladder of synthetic micro-discovery worlds and re-skinned historical archetypes and explore whether the resulting curves separate systems of known strength, detect planted leakage, and distinguish a stream's content from its volume. [Result placeholder: separation of reference systems on synthetic worlds.] [Result placeholder: detection rate of planted leakage.] [Result placeholder: specificity against control streams.] Finally, we run the whole procedure once on a public time-capsule model with a non-parametric memory baseline as the system, and report audit and scoring outcomes without claiming that any discovery occurred.

**한국어 초록 뼈대.** 특정 시점까지의 지식만 가진 AI가 이후의 돌파구에 이를 수 있는가라는 제안은 널리 논의되지만, 실행 가능한 절차·대조·누수 감사는 비어 있다. 이 논문은 경험 조건부 발견 시험(ET)을 그런 절차로 정의한다. 한 인물의 경험 stream(읽기·관찰·메모·질문·토론·시도)을 기반 모델 위 시스템에 시간순으로 넣고, 사전 등록한 checkpoint마다 중립 probe로 발견 수준을 같은 척도(발견 없음에서 논문 수준 체계화까지)로 채점한다. 절차는 날짜 있는 일차 사료·회고 재구성·그럴듯한 합성을 가르는 입력 tier, stream을 없애거나 섞거나 바꾸거나 핵심 입력을 제거하는 대조 stream, 입력을 되풀이한 것과 넘어선 것을 가르는 입력 내재 수준, 항목별 날짜·누설도 채점, 오염 probe를 정한다. 합성 미시 발견 세계와 재분장한 역사 원형의 benchmark를 공개하고, 곡선이 강도를 아는 기준 시스템을 가르는지, 주입한 누수를 잡는지, stream의 내용과 양을 구분하는지 탐색한다. [결과 자리표시자: 합성 세계에서 기준 시스템의 분리.] [결과 자리표시자: 주입한 누수의 검출률.] [결과 자리표시자: 대조 stream 대비 특이성.] 마지막으로 공개 시간캡슐 모델 위에서 비모수 기억 기준선을 시스템으로 전 절차를 한 번 돌려 감사·채점 결과를 발견 주장 없이 보고한다.

### 4-4. 실험 설계: 목표·gate·선택지·결정 대기

| 항목 | 내용 |
|---|---|
| 실험 환경 | 목표: 사용자가 CLI에서 기반 지정 → stream 시간순 투입 → checkpoint probe → 곡선 보고 → 누수 감사를 ET-0·ET-1·ET-3p에서 끝까지 돌린다(ET 명령은 가칭, docs/17 §11). gate: docs/17 §10.3의 EC-1 ~ EC-7과 docs/18 §11.4가 더하는 두 항목(allowlist 밖 호출 0건, 대조 stream 1개 이상 실행). ET-3p의 시스템은 P0(시험대)의 `np0` arm이고 시스템 안의 모든 생성·판정·검색은 시간캡슐 모델만 쓴다. 선택지: 시점 (a) P2 직후에 ET-0만 (b) P4 직후에 ET-0·ET-1·ET-3p [기본] (c) PAPER-6과 합본 (d) 내지 않음. 결정 대기: D-38, D-40, D-45, D-48(가정), D-69, 「PAPER-0b 묶음표」 |
| 학습 data | 학습 없음. 기억에 넣는 경험 data: ET-0은 세계 생성기(suite S-B의 설계, docs/18 §11.1)가 만든 stream, ET-1은 구성자가 사료 제약 아래 만든 재분장 stream(suite S-C), ET-3p는 pilot 대상의 stream(입력 tier A·B·C, 항목마다 날짜·출처·누설도). 구성자와 시스템 개발자의 역할을 분리한다. 사료 원문은 재배포하지 않는다 |
| test data | ET-0·ET-1의 sealed cohort(봉인 뒤 생성). ET-3p의 pilot 대상은 개발에 노출되므로 봉인하지 않고 노출 사실을 기록한다. 객관 하위 과제(수식 동치·수치 예측)와 사전 작성한 중립 probe 은행. 누수 통제: 시간 필터(날짜 없는 항목 거부), 누수 감사 네 층, 누설 제거 변형, 오염 probe |
| 비교 대조 | arm: `base`, `ctx-full`, `rag`, `ctx-compact`, `np0`, 그 시점에 있으면 `hope`·`mel-full`, 진단 `oracle`. 대조 stream: 없음·순서 섞기·결론이 다른 stream(ET-0)과 같은 시기 비발견자·무관 인물·핵심 입력 제거(ET-3p·이후). 입력 tier A·A+B·A+B+C와 누설 변형별 곡선. 인과 개입: 핵심 입력 제거와 주입 누수 |
| 객관 증명 | stream·probe 은행·rubric·누설 어휘 사전·분석 계획·핵심 입력 집합의 해시 봉인, 맹검 채점 2인 이상과 일치도, 구현자와 다른 독립 검토, 통계 단위는 대상·구성요소(ET-0은 world), 재현 seed·원장·생성기·rubric·probe 작성 규칙·감사 보고 공개(사료 원문 제외, D-44) |

### 4-5. 필요 등급과 ET 단 상한이 어긋나는 경우: 두 안

이전 판은 C0b-2·C0b-3을 ET-0의 「3 시도」로 썼다. ET-0를 판정 대상으로 두는 시점이 TR-1의 판정 뒤로 바뀌면(가정(D-48 추천안)) 이 두 주장의 필요 등급(3)이 ET-0의 탐색 상한(2)보다 높아진다. MD-1202-L에 따라 두 안을 나란히 쓰고 사용자 결정 후보로 올린다(D-38, D-48).

| 구분 | (a) D-48 (b)를 택해 ET-0를 판정 대상으로 둔다 | (b) 탐색 문구의 논문으로 낸다 |
|---|---|---|
| 내용 | C0b-2·C0b-3을 docs/09 §3의 등급 3 조건(봉인 manifest, fresh locked cohort, 같은 예산의 대조, 구조 family 2종 이상, 사전 명세 충분 seed, 독립 검토)을 채워 3 시도한다. docs/09 §1.4·§4·§6의 ET 배정과 docs/17의 단 대응을 바꿔야 하고 ET-0의 판정이 TR-1의 판정보다 앞설 수 있다 | ET-0·ET-1 결과를 등급 2 이하의 탐색으로 보고한다 |
| 쓸 수 있는 문구 | 「이 합성 family·이 frozen LLM·이 seed 집합에서 같은 예산의 대조 대비 발견 수준의 우위(PASS)」 | 「이 합성 pilot 범위에서 arm 사이의 상대 차이를 관측했다」(구간 병기) |
| 쓸 수 없는 문구 | 「발견했다」·「원리를 발견하는 능력」·「일반화」 | 위에 더해 「확증」·「우위(PASS)」 |
| 일정·비용 영향 | ET-0 확증 작업이 앞 phase로 당겨진다. 이 논문의 시점도 P2 직후로 앞당길 수 있다 | 변화 없음. 이 논문은 P4 직후에 세 단을 한꺼번에 낸다 |
| 추천(PROPOSAL) | 원문의 순서(쉬운 시험 다음에 inductive bias 시험)와 어긋나므로 사용자가 ET의 우선순위를 올리려 할 때만 | **기본.** 가정(D-48 추천안)과 일관된다 |

### 4-6. 선행 연구, 위협, negative-result판, 투고·의존

- **선행 연구와 차별점.** [related-work.md](/home/jimmy/repos/full-continual-learning/research/2026-11-18-blueprint-et-design/related-work.md) §1-2(2026-11-18 조사, 초록 수준, 제출 전 재조회)를 따른다. 반사실 법칙 이동과 변환·합성으로 암기를 막는 법칙 발견 benchmark(NewtonBench S76, LLM-SRBench S77), 원형·반사실 쌍과 prior-only 프로토콜(SciGame S78), 단계적 정보 공개(ProjectionBench S56)와 출판 이전 서지 복원(Reconstruction S57)이 가장 가깝다. 확인한 범위에서 인물 경험 stream의 시간순 투입·checkpoint 곡선·대조 stream 특이성·입력 내재 수준·항목별 사후 편향 감사를 한 절차로 묶은 것은 보지 못했다(「없다」의 주장이 아니다). 누수 통제는 시간 정합 모델(S58)과 오염 감사(S59, S60)와 같은 방향이다. 공통 관측 trajectory와 능동 실험을 같은 정보 비교로 합치지 않는다는 규칙은 [2026-11-22-ali-abc-evaluation.md](/home/jimmy/repos/full-continual-learning/research/2026-11-22-ali-abc-evaluation.md) §6을 따른다.
- **그림·표 계획(뼈대).** Fig 1 ET 절차 flow와 역할 분리, Fig 2 ET 사다리와 단별 등급 상한·문구, Fig 3 기준 시스템의 곡선 분리와 ceiling·floor [자리표시자], Fig 4 대조 stream별 곡선과 입력 내재 곡선 [자리표시자], Fig 5 주입 누수의 검출률(층별) [자리표시자], Tab 1 입력 tier·대조 stream·누설도 정의, Tab 2 발견 수준 척도 L0~L5와 객관 하위 과제, Tab 3 ET-3p 계약 gate 결과.
- **타당성 위협.** rubric 주관성(맹검 2인 이상·일치도·객관 하위 과제), 구성자의 사후 지식(역할 분리·누설도 채점), 합성 world의 대표성(ET-1과 ET-3p로 단계 확장, 단별 문구 상한), 재분장의 구조 훼손(C0b-6), ET-3p 단일 run(결과 주장 없음), 시간캡슐 모델의 능력 하한(모델 교체는 사용자 결정), 사료 권리(공개 범위를 목록과 해시로 제한, D-44).
- **negative-result판.** 영어 제목 What an Experience-Conditioned Discovery Test Cannot Distinguish: Failure Modes of an Operational Protocol / 한국어 제목 경험 조건부 발견 시험이 가르지 못하는 것: 운영 절차의 실패 양상. 주장: 곡선이 기준 시스템을 가르지 못하거나(ceiling·floor 포화), 대조 stream에서도 같은 곡선이 나오거나, 감사가 주입 누수를 잡지 못하면 그 설계 요소는 이 형태로 쓸 수 없다. 어느 요소가 어느 조건에서 실패했는지와 수정안을 보고한다. 발견 주장은 포함하지 않는다.
- **투고 후보(미확정).** 평가를 연구 대상으로 삼는 평가·데이터 성격 트랙(NeurIPS의 Evaluations and Datasets 트랙은 2026년 회차 기준이며 2027 공지는 확인하지 못함), 상시 접수 TMLR, NLP 계열(ACL Rolling Review) 중에서 고른다. 성격과 마감은 related-work.md §6의 투고처 표를 따르고 선택은 D-38과 D-40이다.
- **앞 논문에 대한 의존.** PAPER-0의 `np0` arm(ET-3p의 시스템)·정보 원천 생성기의 결정론·분할 규칙·평가 harness를 재사용하지만 결과에는 의존하지 않는다. P1~P4의 ET 도구와 탐색 결과(PAPER-1의 ET-0 도구, PAPER-2·3·4의 탐색 주장)를 인용한다. 이 논문의 절차는 PAPER-6의 ET-4 판정이 그대로 쓴다.

## 5. PAPER-1 (P1: Melete MVP, 같은 기반의 세 군 비교) — 자세히

P1의 제품은 소형 pretrained 모델 하나를 같은 기반으로 삼아 세 군(Transformer 군, HOPE(Sleep) 군, Melete 군)이 같은 `fcl` CLI와 같은 시험대에서 도는 하나의 제품이다. HOPE(Sleep) 군은 원 논문의 재현이 아니라 재구성이다. 기반의 FFN을 가장 느린 수준으로 두고 전 층 FFN down-projection의 low-rank 가지(rank 8)를 빠른 수준으로 두며, Sleep(단기 기억을 장기 parameter로 옮기는 단계)은 Knowledge Seeding의 증류만 넣는다. 자기 수정 기억과 Dreaming은 없고 신경 기억 모듈(NMM)은 확인 실험 뒤 D-85로 정한다([21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md) §3.3). Melete 군은 그 위에 세 기제 v0(schema store, context switch, system 1/2 통합 추론)를 얹은 것이다. 사용자 여정 UJ1의 13단계를 처음부터 끝까지 돈다([09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §5 P1). 「P1은 MVP」라는 사용자 전역 규칙의 읽기는 이렇다. P0(시험대)는 학습이 없는 시험대·대조군 단계이고 Melete의 MVP는 P1이다(D-15의 정리, 사용자 확인 대기). 이 논문의 중심 질문은 2026-11-22에 사용자가 전한 Ali의 두 지적이다(§5-5).

### 5-1. 제목과 논지

| 구분 | 내용 |
|---|---|
| 영어 제목 | Better Than a Transformer, and at What Information Cost? Comparing Transformer Methods, HOPE with Sleep, and a Schema-Based Model on the Same Small Base |
| 한국어 제목 | Transformer보다 무엇이 낫고 정보는 얼마나 필요한가: 같은 소형 기반에서 Transformer 방식, HOPE(Sleep), schema 기반 모델(Melete) 비교 |
| 한 문장 논지 | 소형 pretrained 모델 하나를 같은 기반으로 삼아 Transformer 군(정보를 쓰는 방식들), HOPE(Sleep) 군(재구성: 빠른 low-rank 가지와 Sleep의 증류), Melete 군(HOPE(Sleep) + schema store·context switch·system 1/2 v0)을 같은 CLI와 같은 장부에서 돌리고, 정보를 시간순으로 넣고 마지막에 과제를 줄 때의 과제 달성, 목표 품질까지 필요한 정보와 계산, 투입·과제 구간의 비용, 현재·유효한 과거·전이 품질, 기제를 하나씩 제거했을 때의 변화를 같은 기반의 대조(HOPE(Sleep), Transformer 방식)와 비교해 보고한다(H-SAMPLE. H-COMPUTE는 측정만 한다) |

### 5-2. 주장

arm 이름은 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §5 P1의 정의표(`mel-full`, `mel-nostore`, `mel-noswitch`, `mel-alwayswrite`, `mel-fixdepth`, `mel-nosleep`, `mel-untrained`, 선택 `mel-noask`, 진단 `mel-oracle`, `hope`, `hope-nosleep`, TR-1A의 `ft-full`·`ft-lora`·`ft-replay`), 독립 기술 검토를 반영해 docs/21이 더한 arm(같은 노출을 받은 적응 arm `ctx-full-adapt`·`rag-adapt`·`ft-full-adapt`·`ft-lora-adapt`·`ft-replay-adapt`, 대조 `mel-lexroute`·`mel-nostore-cap`·`mel-revalloc`·`mel-randalloc`·`mel-randjudge`·`mel-randdelta`·`replay-only`. docs/21 §6.4)과 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §4(Transformer 군 `base`·`ctx-full`·`ctx-compact`·`rag`·`agent`·`np0`)를 따른다. 「같은 기반의 Transformer 방식 arm」은 그 기반에서 되는 arm이며, 되지 않는 arm은 「해당 없음」과 이유를 적고 비교에서 뺀다. 번호는 이전 판 C1-1 ~ C1-7 뒤를 잇는다(대응은 §15).

| Ck-n | 주장(반증 가능) | 대응 실험 | 지표·대조 | 판정 규칙 형식 | 필요 등급 |
|---|---|---|---|---|---|
| C1-8 | UJ1의 13단계(세션 시작, 경험 입력, 상태 변화 관찰, 새 개체 질문, 반례·정정, 최초 과제 재평가, 이전 조건 재방문, schema 내리기·올리기, 찾지 못한 문맥에서 되묻기, Sleep 한 번, 저장·재시작·복원, source 삭제, 군·arm을 바꿔 반복)가 세 군의 모든 arm에서 실제 CLI·실제 가중치·실제 test-time 쓰기·실제 store 이동·실제 Sleep·디스크 저장·runtime 재시작으로 끝까지 돈다. 내린 schema를 다시 올리면 내리기 전과 허용오차 안에서 같고, 조절은 올린 그 schema만 바꾸며, 형성 응답은 세 요소(잘 모른다는 표시, 가장 비슷한 schema에 근거한 추정, 확인 질문)를 갖고, 판정은 관측 state에만 근거하며, 예산이 어긋난 실행은 INVALID이고, 모든 결과에 재현 수준 태그가 있다 | P1 종료 gate (1)(3), UJ1 ① ~ ⑬ | 자동 E2E와 계약 테스트(docs/09 §5 P1의 보장 (1) ~ (11)) | C | 1(Contract·Product) |
| C1-9 | HOPE 기제를 얹은 직후의 출력이 기반과 허용오차 안에서 같고(함수 보존), outer-loop 학습 뒤 원능력 probe가 기반 대비 한도 [ε] 안에 있으며, 빠른 가지, 선택 구성요소(NMM, 중간 수준), Knowledge Seeding, Dreaming의 각 구성요소가 어디까지 옮겨졌는지(구조만 / 갱신 규칙까지 / 학습 절차까지 / 없음)가 모든 결과의 태그로 남는다. 원문·원 논문과 다른 점은 docs/21 §1.5의 표를 따른다. 일부가 재현되지 않으면 그 부분은 「없음」으로 남기고 「HOPE(Sleep) 군」이라는 이름의 사용 여부는 D-58을 따른다 | P1-T05·T09·T17·T18 | 초기 출력 차이, 원능력 probe(일반 텍스트 perplexity·비세계 질문), 재현 수준 표 | B(보호) + C | 2 |
| C1-10 | (Ali의 질문 1, 같은 정보에서의 성능) 같은 기반·같은 정보 D·같은 N에서 `mel-full`의 과제 종류별 정답률은 `hope`와, 같은 노출을 받은 가장 강한 Transformer 적응 arm(`ctx-full-adapt`, `rag-adapt` 가운데 dev-B에서 정해 봉인)보다 높다. 적응 arm은 학습한 군과 같은 학습 세계, 같은 token 예산으로 학습한 주 비교이고, 학습하지 않은 같은 기반의 arm(`base`·`ctx-full`·`ctx-compact`·`rag`·`np0`, 되면 `agent`)과의 차이는 참고로 낸다. 학습한 군의 이득은 바닥(D 없이 묻거나 같은 family의 다른 세계의 D로 묻는 점수) 위의 값으로 센다. 세 쌍으로 나눠 보고한다: `mel-full` 대 `hope`(세 기제의 기여), `hope` 대 적응 arm(HOPE(Sleep)의 기여), `mel-full` 대 적응 arm. 같은 N의 비교와 같은 총 C의 비교를 모두 둔다 | UJ1 ② ④ ⑬, TR-1B 같은 기반 세 군(P1-T23, P1-T30), MP-L2-1 ~ MP-L2-3, 바닥 MP-L2-10 | 과제 종류별 정답률과 Q(N) 곡선(관측 0/1/3/10과 분량 단계), 응답 범주, 같은 N·같은 총 C, 바닥 위의 이득 | A + B | 우위 문구는 3. P1 상한 2(§5-7) |
| C1-11 | (Ali의 질문 2, 필요한 정보의 양) 사전 지정한 목표 품질 q까지 필요한 고유 경험 수 N*(q)와 누적 계산 C*(q)를 `mel-full`, `hope`, 같은 노출을 받은 Transformer 적응 arm에서 견주어 보고한다. 판독은 세 지점(`in` 0.25W, `near` 0.85W, `over2` 2W)에서 q에 처음 이른 칸을 읽는 거친 값이고 우열을 판정하지 않는다(MP-L2-12). 목표에 이르지 못한 경우는 최대 budget 값을 성공값처럼 넣지 않고 미도달로 기록한다. 사전 경험으로 schema 기제를 만든 비용(retrofit·outer-loop 학습)은 새 과제에 필요한 추가 경험과 따로 보이고, 공통 checkpoint 위의 추가 경험 효율만 주장한다 | UJ1 ② ④, P1-T23, MP-L2-12 | N*(q), C*(q)(세 지점의 거친 값), 미도달 표기, 변환 직후 품질 Q(0), 학습 예산 | E(기술) | 2. 우위 문구는 쓰지 않는다 |
| C1-12 | (Ali의 질문 1, 비용) 세 군과 Transformer 방식의 비용 구조(호출 수, 호출마다의 context 길이, 투입 구간·과제 구간의 e2e 시간(가정(D-53 추천안)), 총 token, 투입 중 계산, Sleep 비용, store 증가, 내리기·올리기 지연)를 같은 장부로 보고하고, 같은 품질 [q*]에서 `mel-full`의 총 비용(setup·투입·Sleep·과제 구간 포함)과 대조의 누적 비용 곡선이 교차하는 조각 수(손익 교차, 준비 비용을 넣은 것과 뺀 것 둘 다)를 파생값으로 보고한다. stream 안에서 교차하지 않으면 「교차 없음」이다(MP-L2-9). 경우별(동화·조절·형성) 계산량은 측정만 하며(배정된 계산량과 독립 난이도의 상관은 기술 지표다, MP-L2-11) 계산 절감은 약속하지 않는다 | P1-T12·T21·T23, UJ1 ④ ⑩, MP-L2-9, MP-L2-11 | 다섯 값과 추가 장부, turn별 지연의 P50·P95, 누적 online·Sleep 계산, 손익 교차 | E(기술) + D | 기술은 2. 「계산 절감」 문구는 쓰지 않는다. D 형식의 주장은 3이 필요하나 P1 상한 2 |
| C1-13 | (Ali의 결과 4, 보존) 현재 경험에 대한 품질, 여전히 유효한 이전 지식의 품질, 새 구조 공유 사례에 대한 전이 품질을 따로 보고하고, 정정 뒤 최초 과제 재평가와 이전 조건 재방문(ABA), 원능력 probe에서 `mel-full`의 퇴행은 `hope`와 `mel-nostore`보다 작다. 낡은 규칙을 계속 내는 것은 유지로 세지 않는다. 기준선이 무너지는 지점까지의 장기 유지 곡선은 PAPER-3이 다룬다 | UJ1 ⑤ ⑥ ⑦ | 최초 과제 재평가, ABA, 새 조건 학습과 기존 보존의 쌍, 원능력 probe, both-correct condition pairs | B(보호) + A | 2 |
| C1-14 | (Ali의 결과 5, 기제 제거) `mel-nostore`·`mel-noswitch`·`mel-fixdepth`·`mel-nosleep`·`mel-untrained`·`mel-alwayswrite`와 대조 arm(`mel-nostore-cap`, `mel-lexroute`, `mel-randjudge`, `mel-randdelta`, `mel-revalloc`, `mel-randalloc`, Sleep의 대조 `replay-only`) 가운데 제거하거나 바꿔 끼우면 `mel-full`의 이득이 줄거나 비용이 달라지는 기제가 있는지 본다. 어느 기제가 이득에 기여하고 어느 기제가 비용만 더했는지를 가른다. 기제마다 성립 조건이 따로 있다. 떼어 저장은 `mel-nostore`와 총 용량을 맞춘 `mel-nostore-cap`을 모두 넘을 때만, context switch의 찾기는 이름 단서를 지운 「단서가 어려운 칸」에서 문자열 라우터 `mel-lexroute`를 넘을 때만, system 1/2는 같은 평균 계산에서 거꾸로 배정한 `mel-revalloc`을 넘을 때만 성립한다. system 1/2가 넘지 못하면 「구성 확인만」이고 「세 기제의 증명」이라고 쓰지 않는다. 제거해도 달라지지 않으면 그 기제의 독자 기여를 주장하지 않는다. `hope` 대 `hope-nosleep`은 HOPE 안에서 Sleep의 기여를 가른다 | UJ1 ⑬, P1-T22, MP-L1-1 ~ MP-L1-5, MP-L1-8, MP-L1-9, MP-L2-6, MP-L2-11 | 절제 arm별 과제 달성·비용·보존의 차이. `mel-oracle`은 상한 진단으로만 | A + B | 기여 문구는 3. P1 상한 2(D-79 (b)이면 MP-L1-1·3·4에 대응하는 부분만 3 시도, 아래 증명 표) |
| C1-15 | 찾지 못한 문맥(형성 경우)에서 `mel-full`의 되묻기 응답은 같은 문맥을 되묻기 없이 바로 답하는 `mel-noask`보다 낯선 문맥의 오답을 줄이고, 되묻기 비율은 사전 명세 상한 [자리표시자] 안이며 동화로 충분한 문맥에서는 낮다. 사용자의 답이나 추가 경험이 오면 새 schema가 store에 더해지고(가정(D-57 추천안)) 같은 문맥을 다시 물었을 때 정답률이 오른다. 사용자의 답은 사전에 쓴 대본이므로 실제 사용자 부담은 재지 못한다(D-60) | UJ1 ⑨, P1-T20 | 되묻기 비율, 낯선 문맥의 오답률, 되묻기 뒤 재질의 정답률, 세 요소 형식 검사 | A + B | 2(형성의 평가는 PAPER-3) |
| C1-16 | (탐색, B Schema) 같은 (E, K)를 경험시킨 뒤 B1(같은 E, K 설명 제거의 인출)과 B2(새 개체·표현의 E′, 같은 관계 구조)에서 관련 이력 대 무관 이력의 차이 G가 `mel-full`에서 `hope`와 Transformer 방식보다 크다. wrong-schema swap(store 단위 교체)은 같은 크기의 무관 schema swap보다 전이를 더 지운다. state 변화가 관찰된다는 것이지 schema 형성의 증거가 아니다 | P1-T11·T25, `fcl diff` | G, swap 뒤 정확도 하락량과 swap-null 대조, teaching 조건과 induction 조건을 따로 | A | 2 이하(탐색). 「schema가 형성됐다」를 쓰지 않는다 |
| C1-17 | (TR-1A 얇게) 같은 공통 checkpoint에서 정보 D를 배포 전에 학습시킨 Transformer 조건(같은 노출을 받은 적응 arm의 가중치에서 시작하는 `ft-full-adapt`·`ft-lora-adapt`·`ft-replay-adapt`가 주 비교이고 기반에서 시작하는 `ft-full`·`ft-lora`·`ft-replay`는 참고)은 D에 대한 과제 달성에서 `hope`·`mel-full`(시간순 경험)과 다르고, 기존 능력의 변화(간섭)와 학습 노출량·계산도 다르다. 공통 checkpoint 위의 추가 학습 효율만 주장한다. 가정(D-52 추천안) | P1-T24 | D에 대한 과제 달성, 기존 능력 변화, 노출량·계산 | A + B | 2 |

**「메커니즘의 증명」의 세 수준과 주장 번호(2026-12-03, PROPOSAL).** [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md) §2가 「증명」을 정의한다. L0 동작의 주장 전부와 L1 인과의 사전 명세 주장이 PASS인 상태가 「증명」이다. 학습한 군의 이득은 바닥(정보 없이, 또는 다른 세계의 정보로 얻는 점수) 위의 값으로 센다. L2 효용의 첫 판독은 결과 상태만 보고하고 L3 탐색은 기술 보고다. 「증명」은 기제가 정의대로 돌고 인과 개입에 예측한 방향으로 반응한다는 뜻이고 효용(이득)의 확증이 아니다. 아래 대응은 이 문서의 읽기이며 docs/21은 C번호를 가리키지 않는다.

| 수준(docs/21 §2.1) | 주장(§2.2) | 대응하는 C번호 | 지위와 상한 |
|---|---|---|---|
| L0 동작 | MP-L0-1 ~ MP-L0-9 | C1-8(UJ1 완주와 계약 테스트. MP-L0-2 ~ MP-L0-5, MP-L0-7 ~ MP-L0-9), C1-9(함수 보존과 재현 수준 태그. MP-L0-1, MP-L0-9). MP-L0-6(계산량 순서)은 구성 확인이라 증명의 근거로 세지 않고 C1-12의 측정으로만 쓴다 | 실제 시스템의 결정론 시험, 등급 1(계약). 전부 PASS가 「증명」의 한 조건이다. 구성상 참인 항목은 「구성 확인」으로 따로 표시한다 |
| L1 인과 | MP-L1-1 ~ MP-L1-9 | C1-14(기제 제거와 대조. MP-L1-1 ~ MP-L1-5, MP-L1-8, MP-L1-9), C1-13(수정·보존. MP-L1-3, MP-L1-5, MP-L1-6), C1-15(형성. MP-L1-7). C1-16의 wrong-schema swap은 MP-L1-1의 틀린 항목 끼우기와 같은 개입이지만 이 논문에서는 탐색 지위다 | 봉인 세계의 사전 명세 판정. 등급 2이고 D-79 (b)이면 핵심 주장(MP-L1-1, 3, 4)에만 주장 단위로 3을 시도한다. 떼어 저장은 두 무구조 대조를 모두 넘을 때, context switch의 찾기는 단서가 어려운 칸에서 문자열 라우터를 넘을 때, system 1/2는 거꾸로 배정을 넘을 때만 성립하고 넘지 못하면 system 1/2는 「구성 확인만」이다. 전부 사전 명세 PASS가 「증명」의 다른 조건이다 |
| L2 효용의 첫 판독 | MP-L2-1 ~ MP-L2-12 | C1-10(MP-L2-1 ~ 3, 바닥 MP-L2-10), C1-11(MP-L2-12. 세 지점의 거친 판독이고 우열 판정 없음), C1-12(MP-L2-9의 손익 교차 포함, MP-L2-11 계산 배정의 기술 지표), C1-13(MP-L2-4), C1-14(MP-L2-6의 `mel-untrained`), C1-15(MP-L2-7, MP-L2-8), C1-17(MP-L2-5) | 봉인 세계, 결과 상태(PASS, FAIL, INCONCLUSIVE)를 보고한다. 등급 2. 「증명」의 조건이 아니다. Transformer 쪽 주 비교는 같은 노출을 받은 적응 arm이고 학습하지 않은 arm과의 차이는 참고다. 이득은 바닥 위의 값이다 |
| L3 탐색 | MP-L3-1 ~ MP-L3-6 | C1-16(MP-L3-1, MP-L3-2: B1, B2). MP-L3-3(store 용량), MP-L3-4(정합 임계 스윕), MP-L3-5(낯선 구조 F3), MP-L3-6(구조가 같은 context에서의 추정)은 대응하는 C번호가 없는 탐색 기록이다 | dev와 봉인 세계의 일부, 기술 보고, 등급 2 이하. 「schema가 형성됐다」, 「구조가 같은 context를 알아본다」를 쓰지 않는다 |

**증명이 성립해도 쓸 수 없는 말.** 「schema가 형성됐다」, 「일반화」, 「빠른 판단」, 「계산 절감」, 「자연어 일반」, 「다른 모델에서도」, 「HOPE·Sleep을 재현했다」, 「구조가 같은 context를 알아본다」(v0의 store 단위가 context라서다. docs/21 §1.5, §2.1). system 1/2가 거꾸로 배정을 넘지 못하면 「세 기제의 증명」이라 쓰지 않고 「store, context switch, Sleep의 증명과 system 1/2의 구성 확인」으로 쓴다. 일부 기제만 통과하면 기제별로 따로 보고하고 「세 기제와 Sleep의 증명」이라 쓰지 않는다(docs/21 §2.1).

**쓸 수 있는 문구와 없는 문구.** 상한 2에서 쓸 수 있는 말은 「이 pilot 범위에서 사전 명세 대조를 통과(미달)했다」와 구간 병기까지다. 「schema 이득」·「개선했다」·「일반화」·「빠른 판단 성립」·「계산 절감」·「Melete가 낫다」는 쓰지 않는다. HOPE(Sleep) 군을 원본 HOPE·Sleep의 재현이라고 부르지 않고 구성요소별 재현 수준과 설계 차이, 생략된 학습을 적는다([09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §3의 문구 규칙 2). P0(시험대) 층 R(구독 agent 제품)의 값과의 비교는 날짜와 버전이 붙은 참고선이며 통제된 비교가 아니다. Sleep 한 번의 결과로 「공고화 효과」를 주장하지 않는다(SE 대 SES의 판정은 PAPER-2·4).

### 5-3. 초록

초록은 (b)안(pilot 문구)의 기본 문장이다. (a)안을 택하면 마지막 문장의 등급 표현을 「한정 확증」과 범위 태그로 바꾼다.

**English abstract.** What does a schema-based model do better than a simple Transformer, and how much information must be learned to reach that performance? We build the first complete version of such a model on a small pretrained base and compare three groups on that same base under one command-line interface and one ledger. The first group is the base with the preceding stage's information-use methods, plus adapters trained on the same exposure as the learned groups. The second reconstructs a published design rather than reproducing it: a fast low-rank branch beside the frozen feed-forward layers and a sleep step that distills the fast state into slow parameters, with reproduction level reported per component. The third adds a schema store whose units move between device memory, host memory, and disk, a rule-based context switch that assimilates, accommodates, or asks a clarifying question, and extra computation for harder cases, without reducing depth. Information arrives in time order and the task comes last. We report quality against unique experience, a coarse reading of the information needed, latency and cumulative cost, current, still-valid past, and transfer quality, and each mechanism against a matched control: a string router, a total-capacity match, a reversed compute allocation. [Result placeholder: quality and information needed, against same-base Transformer methods and the second group.] [Result placeholder: cost by segment.] [Result placeholder: effects against matched controls.] All claims are pilot-level and scoped to this base, information source, and reproduction level; no claim is made that a schema formed.

**한국어 초록.** 단순한 Transformer는 다음 token을 예측하며 정보를 여러 방식으로 줄 수 있다. 그렇다면 schema 기반 모델이 단순한 Transformer보다 무엇을 더 잘하는가, 그 성능에 이르려면 얼마나 많은 정보를 학습해야 하는가라는 두 질문이 남는다. 소형 pretrained 기반 위에 그런 모델의 첫 완결판을 만들고, 같은 기반에서 세 군을 같은 CLI와 정보·계산·저장의 같은 장부로 비교한다. 첫째 군은 앞 단계의 정보 사용 방식을 쓰는 기반이고, 학습한 군과 같은 노출로 학습한 적응 arm을 더한다. 둘째 군은 기반의 FFN 곁에 빠른 low-rank 가지를 두고 그 빠른 상태를 느린 parameter로 옮기는 Sleep의 증류를 더한 재구성이며, 공식 구현이 없어 원 논문의 재현이 아니고 구성요소마다 재현 수준을 밝힌다. 셋째 군은 그 위에 장치 메모리·host 메모리·디스크 사이를 오가는 schema store, 동화·조절·되묻기를 가르는 규칙형 context switch, 깊이를 줄이지 않고 어려운 경우에 계산을 더하는 설정을 더한 것이다. 정보는 시간순으로 들어가고 과제는 마지막에 온다. 고유 경험 수에 대한 품질, 필요한 정보의 거친 판독, turn별 지연과 누적 비용, 현재·유효한 과거·전이 품질, 각 기제를 같은 조건의 대조(문자열 라우터, 총 용량을 맞춘 한 덩어리, 거꾸로 배정한 계산)와 견준 결과를 보고하고 배포 전 학습의 얇은 비교를 더한다. [결과 자리표시자: 같은 기반의 Transformer 방식과 둘째 군 대비 품질과 필요한 정보.] [결과 자리표시자: 구간별 비용.] [결과 자리표시자: 같은 조건의 대조 대비 효과.] 모든 주장은 pilot 수준이며 이 기반·정보 원천·재현 수준의 범위에 한정하고, schema가 형성됐다는 주장은 하지 않는다.

### 5-4. 실험 설계

| 항목 | 계획(PROPOSAL) |
|---|---|
| 실험 환경 (HW / SW / 모델 고정) | HW: 기본 계획은 노트북 GPU 12GB와 host CPU만 쓰고 클라우드 비용이 0이다. 종료 gate와 재현은 host(CPU 8코어 16스레드, RAM 27GB, GPU 없음)이고, 학습(바깥 loop, Sleep의 증류, TR-1A)과 평가는 노트북이다. 한 비교 안의 arm은 같은 장치를 쓰고 장치가 다르면 허용오차를 장치별로 선언한다(docs/21 §7). 시간은 docs/21 §10과 docs/15 §6.5의 2026-12-03 소절이 가진다(「PAPER-1 묶음표」의 값은 클라우드로 돌릴 때의 2026-12-02 추정이다). 상주(GPU)·내린 것(host DRAM)·보관(디스크)의 세 층을 host gate에서 어떻게 실현할지는 D-59. SW: 실제 `fcl` CLI(`--group transformer/hope/melete --base --arm`), 별도 프로세스 runtime, write engine(committed snapshot → request-local working state → commit), schema store v0(단위는 context별 low-rank 변화량, 가정(D-51 추천안)), context switch v0, system 1/2 v0, Sleep v0(`fcl sleep`), state store(bundle v0, 원자적 commit), 분리된 evaluator, 증거 원장, 재현 수준 태그. 모델: 소형 pretrained 기반(SmolLM2-135M-Instruct가 기본이고 다음 후보는 360M이다. P0의 기반 선택 spike(P0-T25)의 기준을 통과한 가장 작은 모델을 쓴다. 가정(D-55 추천안). 기반 가중치는 고정하고 TR-1A의 미세조정 arm만 예외다)의 revision·tokenizer hash·seed 고정. 같은 기반 agent 비교는 도구 loop가 성립하는 기반에서만 한다(D-55). HOPE(Sleep) 군은 공식 구현이 없고 두 논문이 초매개변수를 거의 밝히지 않아 재현이 아니라 재구성이며, 원문·원 논문과 다른 점은 docs/21 §1.5의 표에 있다. 커뮤니티 재현은 읽기 참조로만 쓴다(D-02와 같은 원칙) |
| 학습 data | (1) 바깥 loop(OL-1, P1-T09): 평가 세계와 분리된 train world(구조 family F1·F2. 낯선 구조 F3는 train에 넣지 않는다)의 에피소드로 「쓰는 법」(빠른 가지 A의 초기값과 층별 step 크기)만 학습한다. 기반 가중치, 판정, key, 응답 틀은 학습하지 않는다. seed마다 checkpoint 하나를 모든 학습 arm이 함께 쓴다(`mel-untrained`는 학습하지 않는다). 쓰기 증강은 증강 없이부터 단계식으로 시험한다(D-83). Transformer 적응 arm은 같은 train 세계로 같은 token 예산만큼 학습한다(P1-T30, docs/21 §4.10). (2) Sleep v0(P1-T18): Knowledge Seeding의 증류만 넣고 Dreaming(RL)은 넣지 않는다. Sleep 논문에서 지식 주입 효과의 대부분은 Dreaming에서 나오므로(본문 전체, hope-sleep-sources.md B4-5) 결과를 「Sleep[KS 증류만]」으로 표기하고 원 논문의 Sleep 효과로 쓰지 않는다. (3) 경험 입력은 test-time에 들어오는 정보 D와 관계 구조 세계의 관측이다. (4) TR-1A: 공통 checkpoint에서 정보 D를 배포 전에 학습(`ft-full`·`ft-lora`·`ft-replay`. 가정(D-52 추천안)). 분할은 train·dev-A·dev-B·sealed world이고(docs/21 §5.2) renderer는 경험용과 평가용 paraphrase를 분리한다 |
| test data | P0(시험대)의 시험 재료(정보 D와 과제 Q, 구조 family F1·F2와 낯선 구조 F3, 렌더링 둘, 선택지 없는 생성의 결정론 매칭, 천장 gate. D-56, D-03)를 그대로 쓰고, P1이 cue span 표지, 이웃 context 쌍, 같은·다른 표면 질문 쌍, 형성 대본을 더해 조절·되묻기·재방문과 쓰기의 일반화를 시험한다(docs/21 §5.5). context switch의 찾기 주장은 이름 단서를 지운 「단서가 어려운 칸」(F1, 식별 audit을 통과한 조각)에서만 하고 단서가 쉬운 칸은 형식 E다. 바닥 조건 둘(D 없음, 같은 family의 다른 세계의 D)을 같은 문항으로 잰다. sealed world(manifest 봉인 뒤 생성, fresh cohort), 2×2 표면/구조, 관측 0/1/3/10, 반례·정정 질의, 최초 과제 재평가, 이전 조건 재방문, 원능력 probe, store에 없는 구조의 문맥(되묻기 시나리오, 사용자의 답은 사전에 쓴 대본, D-60), B1·B2(teaching 조건과 induction 조건 분리). 누수: oracle은 evaluator 전용, 식별 가능성 audit, ceiling·floor 검사(통과 전에는 봉인하지 않음) |
| 비교 대조 | Transformer 군: 주 비교는 같은 노출을 받은 적응 arm `ctx-full-adapt`·`rag-adapt`(같은 학습 세계, 같은 token 예산, rank 6 LoRA. docs/21 §4.10)이고 dev-B에서 강한 쪽을 봉인한다. 학습하지 않은 같은 기반의 arm(`base`·`ctx-full`·`ctx-compact`·`rag`·`np0`, 되면 `agent`)은 참고다. 학습한 군의 이득은 바닥(D 없이, 같은 family의 다른 세계의 D로 묻는 점수) 위의 값으로 센다. HOPE(Sleep) 군: `hope`, `hope-nosleep`. Melete 군: `mel-full`과 절제 `mel-nostore`·`mel-noswitch`·`mel-alwayswrite`·`mel-fixdepth`·`mel-nosleep`·`mel-untrained`, 선택 `mel-noask`, 진단 `mel-oracle`. 대조 arm: `mel-nostore-cap`(총 용량을 맞춘 한 덩어리), `mel-lexroute`(문자열 라우터), `mel-randjudge`·`mel-randdelta`(고정), `mel-revalloc`·`mel-randalloc`(같은 평균 계산의 배정), `replay-only`(Sleep 대신 같은 예산의 단순 replay). 등급 3의 세 대조(D-79 (b))는 고정 = `mel-randdelta`·`mel-randjudge`, 무구조 = `mel-nostore-cap`·`mel-nostore`, 항상-갱신 = `mel-alwayswrite`이고 `base`는 「갱신 없음」의 참고다(docs/21 §2.4). TR-1A: 주 비교는 `ft-full-adapt`·`ft-lora-adapt`·`ft-replay-adapt`이고 `ft-full`·`ft-lora`·`ft-replay`는 참고. 참고선: P0 층 R의 구독 agent 제품이 같은 세계에서 낸 값(제품·버전·모델·effort·날짜를 붙인 참고선이고 다른 기반이므로 통제된 비교가 아니다. P1은 제품을 다시 돌리지 않고 P0에서 제품이 돈 세계에서 세 군을 돌려 나란히 놓는다. docs/21 §12.1). arm의 전체 표는 docs/21 §6.4다. 인과 개입: 기제를 빼거나 바꿔 끼운다(MP-L1, 위 대응표). wrong-schema swap(store 단위 교체)과 swap-null, `fcl diff`로 바뀌어야 한다/바뀌면 안 된다고 정의한 state 집합의 관찰. 같은 N의 비교와 같은 총 C의 비교를 모두 둔다. 어느 대조가 주 baseline인지는 dev에서 정하고 sealed 결과를 본 뒤 바꾸지 않는다 |
| 객관 증명 | P1-T14 사전 명세(primary 지표·통계·multiplicity·최소 효과·seed 수·예산 허용오차·보호 지표 임계·context switch v0의 임계값(정합, 설명 이득, 잔여 놀람과 질문 경로의 정합 임계·답 신뢰 임계. docs/21 §3.5)·system 1/2 v0의 규칙·되묻기 비율 상한·목표 품질 q와 유지창을 dev pilot의 분산으로 정하고 구현자와 다른 reviewer 검토 뒤 hash 봉인, D-05) → sealed readout 한 번(T15, D-07). 증명의 판정(L0, L1)과 효용의 첫 판독(L2)은 따로 사전 명세한다(docs/21 §2). 통계는 seed × world 단위(질문 반복은 독립 표본이 아님). 결과 상태와 「등급 2」를 필수로 찍는 보고, 금지 문구 검사기, 재현 절차 문서를 새 디렉터리에서 그대로 따라 UJ1이 도는지 확인, 원장·manifest·harness 공개(D-44) |

### 5-5. Ali의 두 질문에 답하는 그림과 표

**USER (2026-11-22, Ali의 지적을 사용자가 전한 것).** 아래는 원문의 두 줄이다. Ali 발언의 독립 녹취가 아니다. 위치는 [2026-11-22-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-11-22-discussion.md)다.

```text
- transformer보다 뭐가 더 나은데? Transformer는 심플하지. 다음토큰 예측. 근데 melete는?
- 그럼 그 성능을 달성하기위해 얼마나 많은 정보를 학습해야함?
```

2026-11-22 기록 §8([2026-11-22-ali-abc-evaluation.md](/home/jimmy/repos/full-continual-learning/research/2026-11-22-ali-abc-evaluation.md))은 Ali에게 보여줄 핵심 결과를 다섯으로 정했다. 이 논문의 그림과 표는 그 다섯에 하나씩 대응하고, 두 질문에 아래처럼 답한다. 이 논문이 내는 것은 설계가 아니라 측정값이며, P1의 상한은 2다.

| 질문 | 2026-11-22 기록 §8의 결과 | 그림·표 | 주장 | 낼 수 있는 것과 상한 |
|---|---|---|---|---|
| 질문 1: transformer보다 뭐가 더 나은데 | (1) 품질–고유 경험 수 | Fig 2: 세 군과 같은 노출을 받은 Transformer 적응 arm의 Q(N) 곡선(학습하지 않은 arm은 참고, 과제 종류별 패널, 같은 N) | C1-10 | 적응 arm이 주 비교이고 이득은 바닥 위의 값이다. 우위 문구는 3이 필요하고 P1 상한은 2 |
| 질문 1 | (3) turn별 지연·누적 비용·저장 | Fig 4(투입·과제·Sleep 구간별 e2e 시간과 호출 수·context 길이), Fig 5(turn별 지연 P50·P95, 누적 비용, 손익 교차), Tab 2(장부) | C1-12 | 기술은 2. 「계산 절감」을 쓰지 않는다 |
| 질문 1 | (4) 현재·유효한 과거·전이 품질 | Fig 6: 세 품질을 따로 그린 재평가·ABA·원능력 | C1-13 | 2. 기준선이 무너지는 지점까지의 장기 유지는 PAPER-3 |
| 질문 1과 질문 2 | (5) schema 기제 제거 효과 | Tab 4: 절제 arm × (과제 달성, 비용, 보존) | C1-14 | 기여 문구는 3이 필요하고 P1 상한은 2 |
| 질문 2: 그 성능을 달성하기 위해 얼마나 많은 정보를 학습해야 하나 | (2) 목표 품질까지 N*·C* | Fig 3(세 지점에서 목표 품질 q에 처음 이른 칸과 C*, 미도달 표시. 우열 판정 없음), Tab 2(retrofit·outer-loop·Sleep 비용과 새 과제의 추가 경험을 따로 적은 장부) | C1-11 | 공통 checkpoint 위의 추가 경험 효율만. 전체 사전학습 효율 주장은 없다. 세 지점의 거친 판독이라 우열 문구를 쓰지 않는다 |

**이 표가 하지 않는 약속.**

- 「Melete에만 meta-training을 더한 뒤 online으로 받은 새 경험 수만 비교한 결과를 전체 정보 효율이라고 부르지 않는다」(2026-11-22 기록 §3의 규칙). 사전 경험으로 schema 기제를 만든 비용과 새 과제에 필요한 추가 경험을 따로 보인다.
- 「Transformer보다 낫다」는 같은 노출을 받은 Transformer 적응 arm에 대한 문장이다(학습하지 않은 같은 기반의 arm과의 차이는 참고이고 이득은 바닥 위의 값이다). P0(시험대) 층 R(구독 agent 제품)의 값은 날짜와 버전이 붙은 참고선이며 통제된 비교가 아니다. 같은 기반에서 되지 않는 arm(예: 135M급의 `agent`)은 해당 없음이므로 agent 방식 대비 주장은 같은 기반 비교가 가능한 phase(D-55)까지 미룬다.
- 같은 N의 비교와 같은 총 C의 비교를 모두 낸다. 한 값으로 합치지 않고 여러 사전 지정 예산에서 곡선으로 낸다. 목표 품질 q·유지창·퇴행 허용폭은 dev pilot 뒤 sealed readout 전에 고정한다.
- 기준선이 무너지는 turn까지 같은 horizon으로 가는 장기 유지(2026-11-22 기록 A3)는 이 논문의 범위가 아니다(PAPER-3의 C3-9).

### 5-6. 선행 연구, 그림·표, 타당성 위협

**선행 연구와 차별점.** 이번 재편의 조사(확인 수준은 초록·공개 페이지·본문 일부, 요약기 경유)와 [related-work.md](/home/jimmy/repos/full-continual-learning/research/2026-11-18-blueprint-et-design/related-work.md) §1-3(2026-11-18 조사)을 따른다. 저자 보고의 수치는 옮기지 않았고 제출 전에 재조회한다(D-40).

- **HOPE와 pretrained 위의 경로.** 가장 가까운 것은 기억 모듈 retrofit 계열(Titans A01, Titan-Llama A04: Titans식 기억을 pretrained LLM에 retrofit)과 HOPE 자체(Nested Learning A02)다. HOPE 논문이 pretrained 모델(Llama 계열 3B·8B)에 쓴 것은 attention을 유지하고 MLP 블록을 다주기 기억 수준(CMS)의 사슬로 바꾼 형태(Hope-Attention)뿐이고, 자기 수정 Titans는 처음부터 학습한 실험에만 있다(본문 전체, [hope-sleep-sources.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/hope-sleep-sources.md) B3-1). 사슬의 MLP를 pretrained MLP로 초기화했다고 쓰나 그 정체와 함수 보존 여부는 명시 없음이다(B3-2). 언어 모델링과 long-context 실험은 처음부터 학습한다. 대청크 test-time 학습과 기억 최적화(ATLAS A39, LaCT A40)가 인접하다. 공식 코드와 가중치는 찾지 못했다(검색 요약 수준). 커뮤니티 재현은 저장소 9건(A79 ~ A85, A88 등)이 있으나 README 수준만 확인했다. 가장 정리된 것은 Apache-2.0의 kmccleary3301/nested_learning(A79)으로 스스로 mechanism-level 재현이며 paper-scale 결과 재현은 목표가 아니라고 밝힌다. 이 저장소는 코드를 복사하지 않고 읽기 참조로만 쓴다. 한 저장소(A81, 라이선스 파일 없음)는 작은 예산의 처음부터 학습에서 multi-frequency tier가 망각을 막지 못했다는 저자 보고를 남겼다. 처음부터 학습한 것이어서 pretrained retrofit의 직접 근거는 아니지만 P1에서도 같은 결과가 나올 수 있다는 경고로 읽는다(작성자 해석). pretrained 모델에 HOPE의 기제나 Sleep을 얹은 공개 구현은 찾지 못했다.
- **Sleep.** Language Models Need Sleep(A03, Behrouz 등, v1 2026-06, v2 2026-07)은 공고화(low-rank expert를 더해 증류로 옮김)와 Dreaming(RL 기반) 두 단계이고 여러 크기의 Llama·Qwen backbone을 쓴다. 표에 Transformer에 Sleep을 적용한 조건이 있어 Sleep은 HOPE 전용이 아니다(2026-11-22 기록 §2). backbone을 multi-level block으로 바꾸는 절차는 본문 전체를 읽고도 명시 없음이다(B9-16). 지식 주입 실험에서 효과의 대부분은 Dreaming에서 나온다(Dreaming을 빼면 n = 1에서 12.4 point, n = 200에서 8.1 point 낮다, B4-5). 이 계획의 Sleep은 증류만이다. 제목이 비슷한 다른 논문 Do Language Models Need Sleep?(A76, Lee 등)은 하이브리드 모델의 offline recurrence를 다루는 다른 접근이며 서로의 증거로 쓰지 않는다.
- **같은 기반에서 비교하는 평가.** Transformer 방식 쪽의 선행(다 쓰기·compaction·검색·agent의 비교 평가, S171 ~ S178 등)은 §3-5를 따른다. 읽은 범위에서 HOPE·Titans류 test-time 기억을 LoRA·replay와 같은 평가에서 비교한 외부 선례는 찾지 못했다(가장 가까운 것은 A44 test-time training, A45 SEAL, A42 sparse memory finetuning).
- **slot과 low-rank 갱신, 라우팅.** 「메모리 slot 갱신 대 low-rank 갱신」은 slot 기반 지속학습(Sparse Memory Finetuning A42, Memory Layers at Scale A41)과 표현 drift 비교(A43)가 가장 가깝다. 비모수 라우팅과 모수 adapter(CaLLM A48, Factorized Skill Memory A50)와 비교해 context 선택을 한 모델 안의 context switch로 구현한다는 점이 다르다.
- **TR-1A의 선행.** 지식 주입 비교에서 검색이 미세조정보다 낫다는 보고가 반복되고(S207, S196), 계속 사전학습이 간접(추론) probe에서 약하다는 보고(S197), 순차 편집이 건수가 늘면 급격히 실패한다는 보고(S209), 순차 SFT에서 단일 기제의 유지가 약하다는 보고(S206)가 있다. 그래서 Transformer의 추가 학습 기준선을 약하게 잡았다는 비판을 피하려면 같은 정보 D를 가진 TR-1B의 방식을 같은 장부로 옆에 두어야 한다(C1-10, C1-17).
- **차별점.** 장문맥 LM 성능이 아니라, 같은 기반 위에서 세 군을 같은 정보·같은 장부로 비교해 Ali의 두 질문에 직접 답하는 구조와, 기제를 하나씩 제거한 효과를 한 제품에서 끝까지 보이는 것이다.

**그림·표 계획.**

| 번호 | 내용 | 대응 주장 |
|---|---|---|
| Fig 1 | 세 군의 구조: 같은 CLI·session 프로토콜·장부, 프로세스 경계, schema store의 세 층 | C1-8 |
| Fig 2 | 품질–고유 경험 수 Q(N) 곡선(세 군과 같은 노출을 받은 Transformer 적응 arm, 학습하지 않은 arm은 참고, 과제 종류별) [자리표시자] | C1-10 |
| Fig 3 | 세 지점(0.25W, 0.85W, 2W)에서 목표 품질별로 처음 이른 칸과 C*, 미도달 표시. 우열 판정 없음 [자리표시자] | C1-11 |
| Fig 4 | 투입·과제·Sleep 구간별 e2e 시간, 호출 수와 호출마다의 context 길이 [자리표시자] | C1-12 |
| Fig 5 | turn별 지연 P50·P95와 누적 비용, 손익 교차(준비 비용을 넣은 것과 뺀 것) [자리표시자] | C1-12 |
| Fig 6 | 현재·유효한 과거·전이 품질(재평가·ABA·원능력) [자리표시자] | C1-13 |
| Fig 7 | 되묻기 비율과 낯선 문맥의 오답률, `mel-noask` 대조 [자리표시자] | C1-15 |
| Fig 8 | B Schema의 관련 대 무관 이력 차이 G와 wrong-schema swap, swap-null [자리표시자] | C1-16 |
| Tab 1 | arm 정의표(세 군)와 예산 일치 | 전체 |
| Tab 2 | 장부: retrofit·outer-loop·Sleep의 비용과 새 과제의 추가 경험을 따로 | C1-11, C1-12 |
| Tab 3 | UJ1 13단계의 arm별 통과와 계약 테스트 | C1-8 |
| Tab 4 | 기제 제거: 절제 arm × (과제 달성, 비용, 보존) | C1-14 |
| Tab 5 | HOPE(Sleep) 재현 수준(구성요소별) | C1-9 |
| Tab 6 | TR-1A: 공통 checkpoint 위의 추가 학습 비교 | C1-17 |
| Tab 7 | 주장별 결과 상태·등급·문구 | 전체 |

**타당성 위협.**

| 위협 | 내용 | 대응 |
|---|---|---|
| 외적 타당성 | 지어낸 템플릿 세계의 구조 family 둘(F1, F2)과 낯선 구조 하나(F3), 소형 기반 1~2종, 제한 seed. 가지는 전 층 FFN down-projection에 붙지만 attention은 그대로다. 결과를 자연어나 다른 모델로 확대하지 않는다 | 범위 태그, 등급 2 문구 |
| 재현 수준 | 공식 구현이 없고 두 논문이 초매개변수를 거의 밝히지 않아 이 계획의 HOPE(Sleep) 군은 재현이 아니라 재구성이다. 엄격한 이름 규칙(hope-sleep-sources.md B7-4)으로는 「Hope-Attention형 + Sleep[KS 증류만]」이다. 이름만 같은 간이 구현을 원본의 재현이라 부를 위험 | 구성요소별 재현 수준 태그를 모든 결과에 붙이고 원문·원 논문과 다른 점(docs/21 §1.5)과 생략된 학습을 기록. 이름 사용 기준은 D-58 |
| 학습한 쪽만 과제 family에 노출되는 비교의 오염 | 학습한 군은 바깥 loop에서 같은 생성기의 train 세계로 질문-답 감독을 받는다. F2의 규칙은 모든 세계에서 같고 값 어휘는 분할 사이에 공유되므로(data-spec.md 3.3, 7.1) 학습한 쪽이 family 수준의 지식을 배울 수 있고, 학습하지 않은 Transformer arm에는 이런 노출이 없다(docs/21 RSK-14) | 같은 노출을 받은 적응 arm을 주 비교로 두고 이득을 바닥(D 없음, 같은 family의 다른 세계의 D) 위의 값으로 보고한다. 바닥이 높은 칸은 봉인 전에 헤드라인에서 뺀다. 설계로 막지 못하고 남는 한계는 F2의 공통 규칙과 공유된 답 어휘이고 결과에 적는다 |
| store의 단위가 context | v0의 store 단위는 context라 구조가 같은 context를 한 schema로 묶지 못한다. 정답 표지도 context 단위다(docs/21 §1.5, RSK-15). 「구조를 공유하는 경험의 단위」로 읽는 schema와 다르다 | 「schema가 형성됐다」, 「구조가 같은 context를 알아본다」를 쓰지 않는다. 구조가 같은 context에서의 추정은 탐색(MP-L3-6)으로만 보고한다 |
| 찾기 주장의 범위 | 이름 문자열이 보이는 칸에서는 문자열 라우터로도 같은 항목을 찾을 수 있다 | 찾기(context switch) 주장은 단서가 어려운 칸에서 `mel-lexroute`를 넘을 때만 한다(MP-L1-4). 단서가 쉬운 칸은 형식 E다. 그 칸의 식별 가능한 조각이 모자라면 INCONCLUSIVE로 보고한다(RSK-17) |
| 계산 배정의 증명이 약하다 | system 1/2 v0는 깊이를 줄이지 않고 계산량의 순서(동화 < 조절 < 형성)가 구성에서 저절로 성립한다(MP-L0-6, 구성 확인) | 같은 평균 계산에서 거꾸로 배정한 대조(`mel-revalloc`)를 넘을 때만 증명으로 세고(MP-L1-9) 넘지 못하면 「구성 확인만」이다. 「세 기제의 증명」, 「빠른 판단」을 쓰지 않는다(docs/21 §2.1) |
| 쓰기가 질문으로 이어지는가 | 몇 step의 쓰기가 표면이 다른 질문으로 이어지지 않을 수 있다. 과제 때 D는 context에 없으므로(docs/21 LD-4) 가중치만이 통로다. 신경 기억 모듈이 먼 정보의 유일한 통로일 때 회수가 매우 낮다는 보고가 있다(Titan-Llama 부록 C.1 Table 4의 single needle 최대 4.7%, 본문 전체, hope-sleep-sources.md B5-7). 그 보고의 높은 값은 뒤 층이 full attention을 유지한 설정에서 나왔다 | 기제 spike SPK-1·SPK-6이 P1의 앞쪽에서 먼저 잰다. 반증되면 docs/21 §6.2의 전환을 따른다. 「쓰기가 일반화된다」를 가정으로 쓰지 않는다(docs/21 §11의 RSK-1, RSK-7) |
| Sleep의 효과를 원 논문 수준으로 읽음 | Sleep 논문에서 지식 주입 효과의 대부분은 Dreaming에서 나온다(본문 전체, B4-5). 이 계획의 Sleep은 Knowledge Seeding의 증류만이다 | 결과를 「Sleep[KS 증류만]」으로 표기하고 원 논문의 Sleep 효과로 쓰지 않으며 Sleep 한 번의 결과로 「공고화 효과」를 주장하지 않는다(docs/21 §1.5, RSK-8) |
| 천장·바닥 | `base`나 `mel-untrained`가 floor이거나 `ctx-full`이 ceiling이면 비교가 무의미하다 | dev에서만 난이도 조정, 통과 전 봉인 금지 |
| 학습·경험 예산 일치 | arm 사이 retrofit·outer-loop 학습, Sleep, 쓰기 예산이 어긋나면 비교가 무효다. Melete에만 meta-training을 더한 뒤 새 경험 수만 비교하면 정보 효율을 과장한다 | budget meter(어긋나면 INVALID), 사전 경험 비용과 새 과제의 추가 경험을 따로 보고 |
| 같은 기반에서 되지 않는 대조 | 135M급에서 `agent` 등이 성립하지 않으면 가장 강한 Transformer 방식과의 비교가 빠진다 | 해당 없음과 이유를 적고, 그 arm에 대한 우위 주장은 같은 기반 비교가 가능한 phase(D-55)까지 미룬다 |
| 되묻기 대본 | 사용자의 답이 사전에 쓴 대본이라 실제 사용자 부담과 되묻기 뒤 학습의 현실성을 재지 못한다 | 형성의 평가는 대본의 범위에서만 주장하고 PAPER-3이 확장 |
| 허용오차 | 장치·batch 구성이 바뀌면 출력이 달라진다. store의 층 이동은 장치를 바꾼다 | noise floor [ν]를 재고 그보다 작은 허용오차를 약속하지 않음 |
| 다른 기반 비교의 오독 | P0(시험대) 층 R(구독 agent 제품)이나 층 O의 값과의 비교를 같은 기반 비교처럼 읽을 위험 | 참고선 표기, 그림에서 색과 선 모양을 분리 |

### 5-7. 필요 등급과 phase 상한이 어긋나는 경우: 두 안

PAPER-1이 앞세울 주장은 「같은 기반의 대조보다 낫다」(C1-10), 「그 성능에 필요한 정보가 적다」(C1-11), 「기제가 기여한다」(C1-14)다. 이 문구들은 등급 3부터 쓸 수 있는데 P1의 최대 등급은 2다([09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §3). MD-1202-L에 따라 두 안을 나란히 쓰고 사용자 결정 후보로 올린다(D-38).

| 구분 | (a) P1에 등급 3 조건을 채우는 작업을 더한다 | (b) pilot 문구의 논문으로 낸다 |
|---|---|---|
| 내용 | docs/09 §3의 등급 3 조건 가운데 P1이 아직 채우지 않는 것을 P1에 더한다: 구조 family 2종 이상(lure 포함. 정보 원천의 family 2 후보, D-03·docs/18 §3.2), 사전 명세 충분 seed, 독립 검토. 봉인 manifest(P1-T14), fresh locked cohort(T15), 같은 예산의 세 대조(고정 = `mel-randdelta`·`mel-randjudge`, 무구조 = `mel-nostore-cap`·`mel-nostore`, 항상-갱신 = `mel-alwayswrite`. docs/21 §2.4)는 이미 P1 안에 있다 | P1의 상한 2를 유지한다. 구조 family 둘(F1, F2)·소형 기반 1~2종·재구성인 HOPE(Sleep)·제한 seed라는 한계를 문구와 한계 절에 쓴다 |
| 쓸 수 있는 문구 | 「이 합성 family 둘·이 기반·이 seed 집합에서 같은 기반의 대조 대비 우위(PASS)」(범위 태그 필수) | 「이 pilot 범위에서 사전 명세 대조를 통과(미달)했다」와 구간 병기 |
| 쓸 수 없는 문구 | 「자연어 일반」·「다른 모델에서도」·「제품 효용」 | 「schema 이득」·「개선했다」·「일반화」·「빠른 판단 성립」·「계산 절감」 |
| 일정·비용 영향 | P2의 첫 확증 작업 일부(구조 family 확대·봉인·fresh cohort)를 P1로 당긴다. P1 범위와 계산이 늘고 docs/09 §3의 P1 행과 §5 P1을 바꿔야 하며 범위 절삭 순서와 충돌할 수 있다. 계산은 「PAPER-1 묶음표」에서 다시 산출한다 | 변화 없음. 첫 확증은 PAPER-2의 C2-6이 맡는다 |
| 추천(PROPOSAL) | 사용자가 P1 논문에서 확증 문구를 원할 때 선택 | **기본.** 점진적 해상도(앞 phase의 시나리오를 회귀 gate로 두고 해상도를 올린다)와 현재 상한에 맞고 비용이 늘지 않는다 |

**2026-12-03: D-79와의 관계.** 위 두 안은 D-38의 선택지다. [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md)는 「증명」을 L0와 L1로 정의하고 L1을 어느 등급으로 판정할지를 D-79로 올렸다(§13-2). D-79의 (a)(L1을 등급 2 안의 인과 판정으로)는 이 절의 (b)(pilot 문구)에, D-79의 (b)(핵심 주장에 주장 단위로 등급 3 시도)는 이 절의 (a)(등급 3 조건을 채우는 작업)가 채우는 부분에 해당한다. 두 목록의 (a)와 (b)가 서로 뒤집혀 있으니 번호로 읽지 않는다. D-79 (b)를 택해도 등급 3은 MP-L1-1, 3, 4에 대응하는 주장에만 시도하므로 C1-10, C1-11 등의 상한은 2 그대로다.

### 5-8. negative-result판

| 구분 | 내용 |
|---|---|
| 영어 제목 | No Gain Over Same-Base Baselines: A Negative Pilot Result for a Schema Store, a Context Switch, and Depth Control Added to HOPE with Sleep |
| 한국어 제목 | 같은 기반의 대조를 넘지 못했다: HOPE(Sleep)에 얹은 schema store·context switch·깊이 제어의 음성 pilot 결과 |
| 주장 | 이 pilot에서 `mel-full`은 같은 기반의 `hope`나 Transformer 방식(되는 arm)과, 또는 `mel-nostore`·`mel-untrained`·`mel-alwayswrite` 같은 단순 절제와 구분되지 않았다. 병목을 단위 정의(D-51), 판정 임계, 학습 예산, retrofit 범위, 재현 수준, 세계 난이도(ceiling·floor) 중 어디에 두는지 분리해 보고하고, 두 상태(제품 효용 / 세 기제의 독자 기여)를 따로 쓴다. 같은 recipe의 확대 전에 사용자 결정을 받는다([09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §7) |

### 5-9. 투고 후보와 앞 논문에 대한 의존

- **투고 후보(미확정).** 연 1회 ML 학회의 다음 회차(ICML 2027은 전체 논문 마감이 2027-01-22로 2026-11-18에 열람한 일정이며 P1 종료 전이라 맞추기 어렵다)와 상시 접수 TMLR, 평생 학습 계열(CoLLAs는 2027 공지 미확인) 중에서 고른다. 성격과 마감은 related-work.md §6을 따르고 제출 계획 시점에 다시 확인한다.
- **앞 논문에 대한 의존.** PAPER-0의 시험대(정보 D·과제 Q·채점기·장부)와 Transformer 방식 arm, 평가 harness, 상태 계약(P1-T01·T02·T03·T06·T07·T10·T12를 P0(시험대)가 먼저 구현하고 P1이 다시 쓴다). PAPER-0이 층 S에서 어느 arm이 성립한다고 보고했는지가 같은 기반 비교의 범위를 정한다. 같은 결과를 두 논문에 나눠 쓰지 않는다.

## 6. PAPER-2 (P2: system 1/2의 해상도, loop·depth와 경우별 계산 배분) — 중간

P2의 제품은 같은 CLI에서 구조 family를 3종으로 넓히고 loop × depth 격자(`--loops`·`--depth`)를 더해, 경우(동화·조절·형성)별 계산 배분의 quality–compute 곡선(경험 전 S0, 경험 후 SE, 경험과 Sleep 후 SES)을 처음 재고, TR-1과 B Schema의 B1·B2·B4에 대한 첫 한정 확증(등급 3)을 시도하는 제품이다(UJ2, [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §5 P2). 앞 phase의 UJ0·UJ1은 회귀 gate로 그대로 통과한다. 세 기제와 Sleep은 P1에서 이미 가장 얇게 들어와 있고 P2는 system 1/2 하나의 해상도를 올린다.

### 6-1. 제목과 논지

| 구분 | 내용 |
|---|---|
| 영어 제목 | Does Familiarity Buy Shallower Computation? Quality–Compute Curves over Loops and Depth for Assimilation, Accommodation, and Schema Formation |
| 한국어 제목 | 익숙하면 더 얕게 계산하는가: 동화·조절·형성에 따른 loop·depth 배분의 품질–계산 곡선 |
| 한 문장 논지 | 경험을 거친 뒤 구조를 공유하는 새 사례는 같은 정확도에 더 얕은 loop·depth와 더 적은 총 계산으로 이르는가, 동화·조절·형성의 세 경우에 계산을 달리 배분하는 것이 같은 총 계산의 고정·무작위 배분보다 나은가, 깊이의 이득은 학습된 schema의 유무와 상호작용하는가를 구조 family 3종의 봉인 확증으로 시험한다(H-COMPUTE의 경험·경우 효과. Sleep 이후의 계산 절감, 곧 SE 대 SES의 판정은 PAPER-4가 맡는다) |

### 6-2. 주장

번호는 이전 판 C2-1 ~ C2-5 뒤를 잇는다(대응은 §15). 대조 arm은 P1의 정의표(`hope`, `mel-nostore`, `mel-noswitch`, `mel-alwayswrite`, `mel-fixdepth`, `mel-untrained`)와 같은 기반의 Transformer 방식 arm이다. 「고정 loop·depth」는 판정을 우회한 격자 측정이다([09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §2).

| Ck-n | 주장(반증 가능) | 대응 실험 | 지표·대조 | 판정 규칙 형식 | 필요 등급 |
|---|---|---|---|---|---|
| C2-6 | 구조 family 3종(lure 포함)의 fresh sealed cohort에서 P1의 핵심 대조 결과(`mel-full` 대 `hope`·`mel-nostore`·`mel-alwayswrite`·`mel-untrained`와 같은 기반의 Transformer 방식)가 유지된다(첫 한정 확증) | UJ2 `fcl eval`, TR-1B 같은 기반 세 군 | C1-10·C1-13에 대응하는 과제 달성·보존 지표, 같은 N·같은 총 C | A + B | 3 |
| C2-7 | 경험 전(S0)보다 경험 후(SE)에서 같은 정확도에 필요한 loop·depth와 총 계산(encoder·core loops·write·backward·판정 비용 포함)이 줄어든다. Sleep 후(SES)는 같은 곡선에 함께 그리고 SE 대 SES의 판정은 PAPER-4가 맡는다 | UJ2의 arm × loop × depth, quality–compute 곡선 | 사전 지정 품질 [q*]에서 계산량 차이, 곡선 이동 | D | 3(봉인 확증을 거친 것만, 아니면 2) |
| C2-8 | 경우별 계산 배분(동화 < 조절 < 형성의 loop·depth)은 같은 총 계산의 고정 loop·depth(`mel-fixdepth`와 판정을 우회한 격자)와 무작위 배분보다 같은 품질에서 계산이 적거나 같은 계산에서 품질이 높다. 쉬운 사례만 조기 종료한 평균과 구분한다(난이도 층화). 판정이 규칙형 v0이므로 「적응 계산」·「학습된 판정」은 주장하지 않는다 | `mel-fixdepth`, 무작위 배분, 같은 총 계산의 고정 격자 | cost-to-quality 곡선(난이도 층별), 경우별 경로 분포, 판정 비용 포함 총 계산 | D | 3(아니면 2) |
| C2-9 | 깊이 증가의 이득은 schema가 있는 조건(SE)과 없는 조건(S0)에서 다르다(깊이 × schema 상호작용). 같은 입력의 단순 재호출이나 무의미한 loop 증가는 개선으로 세지 않는다 | loop × depth 격자, 같은 FLOPs의 고정 깊이 대조, 재호출 대조 | 상호작용 항의 구간, loop·depth별 FLOPs·p50/p95·TTFT·메모리 | A | 3 |
| C2-10 | 새 구조 사례에서 조작적 증거 2종(같은 구조 과제 사이의 활성화 subspace 재사용, 새 사례당 변화량 감소)이 관찰되고 표면은 비슷하나 구조가 다른 경우의 감지(B4)가 대조보다 낫다. 봉인 확증을 거치지 않으면 관찰로만 쓰고 「schema가 형성됐다」는 쓰지 않는다(인과 개입은 PAPER-3) | B Schema B1·B2·B4, P2 조작적 증거 작업 | subspace 겹침, 새 사례당 state 변화량, 부적합 감지의 정확도와 오적용률 | A | 3(아니면 2) |
| C2-11 | (탐색) ET-0의 발견 수준 깊이 곡선에서 `mel-full`은 같은 기반의 `hope`와 Transformer 방식보다 높다. 가정(D-48 추천안)에서 ET-0는 탐색이다 | suite S-B(docs/18 §11.1)의 깊이 곡선 | 발견 수준 곡선, 누수·오염 점검 | A + B | 2(탐색) |

**문구.** 등급 3에서 쓸 수 있는 말은 「이 합성 family 셋·이 기반·이 seed 집합에서 대조군 대비 우위(PASS)」다. 판정이 규칙형 v0이므로 「적응 계산」은 약속하지 않는다. loop·depth 곡선이 봉인 확증을 거치지 않으면 등급 2다. 「schema가 형성됐다」는 쓰지 않는다.

### 6-3. 초록

초록은 필요 등급(위 주장 표)을 채워 PASS한 경우의 문장이다. 등급에 못 미치는 주장은 「이 pilot 범위에서 관측했다」로, FAIL이면 §6-5의 negative-result판 문장으로 바꾼다.

**English abstract.** Deeper computation is usually studied on a fixed model; whether the computation a problem needs depends on what the model already knows is a different question. We extend a small pretrained model that carries a self-modifying memory, memory levels, a sleep step, and a schema store to a grid of loop counts and depths over three families of relational structure. A context switch sorts each input into assimilation, accommodation, or schema formation, and their fast-to-slow ordering sets how much computation each receives. We measure quality-compute curves before experience, after experience, and after sleep, counting every compute cost, including switching and sleep, in one ledger. Three questions follow. Does the earlier same-base comparison survive on a fresh cohort with more structure families? Does case-dependent allocation reach the same quality at lower total cost than fixed loops and depths, random allocation, and repeated invocation of the same input, with difficulty stratified so that easy cases cannot lower the average? Does the benefit of depth depend on the availability of a learned schema? Two operational indicators, reuse of an activation subspace and shrinking change per new case, count as evidence only if they survive a sealed confirmation. [Result placeholder: shift of the quality-compute curve after experience and after sleep.] [Result placeholder: allocation against fixed and random baselines at equal total cost.] [Result placeholder: depth-by-schema interaction and operational indicators.] Switching rules are hand-set; adaptive computation is not claimed.

**한국어 초록.** 깊은 계산은 보통 고정된 모델에서 연구되지만, 문제에 필요한 계산량이 모델이 이미 아는 것에 달려 있는가는 다른 질문이다. 자기 수정 기억, 기억 level, Sleep, schema store를 가진 소형 pretrained 모델을 관계 구조 family 세 가지와 loop·depth 격자로 넓힌다. context switch가 입력을 동화·조절·형성으로 나누고 이 세 경우의 빠르기 순서가 경우마다의 계산 배분을 정한다. 경험 전·경험 후·Sleep 후의 품질–계산 곡선을 encoder, 재귀 core, write, backward, 판정, Sleep 비용을 한 원장에 넣어 잰다. 세 가지를 묻는다. 앞 단계의 같은 기반 비교가 더 많은 구조 family의 새 cohort에서도 유지되는가. 경우별 배분이 같은 총 계산의 고정 loop·depth, 무작위 배분, 같은 입력의 반복 호출보다 같은 품질에서 더 적게 드는가(쉬운 사례가 평균을 낮추지 못하게 난이도를 층화한다). 깊이의 이득이 학습된 schema의 가용성에 달려 있는가. 활성화 subspace 재사용과 새 사례당 변화량 감소의 두 조작적 지표는 봉인 확증을 거친 경우에만 증거로 보고한다. [결과 자리표시자: 경험 뒤와 Sleep 뒤 품질–계산 곡선의 이동.] [결과 자리표시자: 같은 총 계산에서 경우별 배분 대 고정·무작위 배분.] [결과 자리표시자: 깊이와 schema의 상호작용, 조작적 지표.] 경우를 고르는 규칙은 손으로 정한 것이므로 적응 계산은 주장하지 않는다.

### 6-4. 실험 설계

| 항목 | 계획(PROPOSAL) |
|---|---|
| 실험 환경 (HW / SW / 모델 고정) | HW: 종료 gate는 host·노트북, 학습·배치 readout은 runcrate의 같은 장치 묶음(「PAPER-2 묶음표」). SW: P1의 CLI·runtime에 `--loops`·`--depth`, loop·depth 시계(recursion index는 token 위치·경험 수를 늘리지 않음), causal mask와 stale cache 검사, 경우별 경로 trace, 배치 평가(`fcl eval`). 모델: P1과 같은 기반(소형 1종. HOPE 기제의 layer·level 확대는 전환마다 원능력·state·성능 회귀 검사). recurrence retrofit 가능성 spike가 실패하면 그 능력은 P3로 이월하고 이 논문의 C2-7 ~ C2-9는 쓰지 않는다([09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §7) |
| 학습 data | train world: 구조 family 3종(앞 family는 회귀용으로 유지). loop·depth별 adapter와 중간 depth loss를 포함한 recurrence retrofit 학습(같은 학습 예산 안), Sleep v0는 P1과 같은 recipe. 경험 입력은 test-time write |
| test data | fresh sealed cohort(봉인 뒤 생성), family별 lure 확대, F05·F06(예외·ABA) 확대, 보호 영역 대조(slow 동결 대 fast만 쓰기), S0·SE·SES 상태의 분기. P0(시험대) 층 R(구독 agent 제품)의 값은 참고선이며 등급을 매기지 않는다. ET-0 탐색은 합성 미시 발견 세계 |
| 비교 대조 | baseline: P1의 대조 arm과 같은 기반의 Transformer 방식 arm × loop·depth 격자, 같은 FLOPs의 고정 loop·depth, 무작위 배분, 동일 입력 재호출. ablation: HOPE 기제의 layer·level 범위, write 예산 격자. 인과 개입: wrong-schema swap을 loop·depth별로 반복. 조작적 증거 2종은 별도 readout |
| 객관 증명 | 사전 명세와 봉인 → fresh cohort → 독립 evaluator 프로세스(후보가 evaluator·oracle·split을 수정하지 못하는 권한 분리). 시도 수·multiplicity 기록, seed × world 단위 통계, 계산량은 loop·depth별 FLOPs·p50/p95·TTFT·메모리를 같은 단위로 원장에 기록. 후보 readout(F-CI)은 측정만이고 등급 판정에 넣지 않는다 |

### 6-5. 선행 연구, 위협, negative-result판, 투고·의존

- **선행 연구와 차별점.** [related-work.md](/home/jimmy/repos/full-continual-learning/research/2026-11-18-blueprint-et-design/related-work.md) §1-4(2026-11-18 조사, 초록 수준)를 따른다. looped·recurrent depth(A06·A07·A09·A13·A17), 소형 재귀 모델(Hierarchical Reasoning Model A53, Tiny Recursive Model A54), 잠재 looping 사전학습(Ouro A52), 프롬프트별 계산 최적 배분(A55), 연속 잠재 추론(Coconut A56), Mixture-of-Depths(A08)가 가장 가깝다. 이 논문이 다르게 주장하는 것은 깊이의 효용이 학습된 schema에 조건부라는 상호작용이며, 배분 신호가 난이도가 아니라 context switch의 세 경우(익숙함·갱신 필요·낯섦)라는 점이다. 대조: 난이도 기반 배분 대 경우 기반 배분(같은 총 계산).
- **그림·표 계획.** Fig 1 loop·depth 격자 구조와 시계, Fig 2 S0·SE·SES의 quality–compute 곡선 [자리표시자], Fig 3 경우별 배분 대 고정·무작위 배분(난이도 층별) [자리표시자], Fig 4 깊이 × schema 상호작용 [자리표시자], Fig 5 조작적 증거 2종 [자리표시자], Fig 6 ET-0 깊이 곡선(탐색) [자리표시자], Tab 1 family별 lure·보호 지표, Tab 2 loop·depth별 비용 원장.
- **타당성 위협.** (i) 깊이 이득이 schema 유무와 무관하게 나오면 상호작용은 서지 못하고 일반 깊이 이득 논문이 된다. (ii) 쉬운 사례만 조기 종료한 평균을 계산 효율 개선으로 쓰지 않는다(난이도 층화). (iii) loop 수만 줄이고 gradient·검색·decoder·판정 비용을 늘린 결과는 계산 개선이 아니다. (iv) 합성 family 3종·소형 기반 1종의 범위. (v) 시계 혼동(recursion·token·experience·optimizer·CMS·sleep). (vi) 판정이 규칙형이므로 「학습된 판정」·「적응 계산」을 주장하지 않는다.
- **negative-result판.** 영어 제목 Depth Without Schema: No Case-Dependent Compute Benefit at Equal Total Cost / 한국어 제목 schema 없는 깊이: 같은 총 계산에서 경우별 배분의 이득이 없었다. 주장: 경우별 배분이 같은 총 계산의 고정 loop·depth나 무작위 배분과 구분되지 않았거나, 깊이 이득이 S0와 SE에서 같았다. 그 범위에서 「경험이 계산을 줄인다」를 주장하지 않는다.
- **투고 후보(미확정).** ML 학회의 다음 회차와 TMLR(related-work.md §6). 모델 구조·계산 효율 성격이라 표현학습·구조 계열 트랙이 맞는지는 공지 후 확인한다.
- **앞 논문에 대한 의존.** PAPER-1의 세 군 모델·UJ1 회귀·같은 기반 대조·평가 harness, PAPER-0의 Transformer 방식 arm과 시험대. PAPER-0b의 ET 도구(suite S-B)를 ET-0 깊이 곡선 탐색에 재사용한다.

## 7. PAPER-3 (P3: context switch의 해상도, 학습된 판정·선택적 조절·형성과 되묻기) — 중간

P3의 제품은 P1의 규칙형 context switch v0를 학습된 판정으로 바꾸는 제품이다. 문맥 수준(어느 schema를 올려 적용·전환·조합·수정할지)과 실행 수준(어느 token·block, write 횟수·강도, 종료)의 판정, 정합도·친숙도와 결합한 선택적 조절, 형성 경로(되묻기의 정확도와 빈도, 새 schema와 branch)의 평가를 넣고, TR-1의 장기 유지와 B Schema의 B3·B5를 주 판정으로 본다(UJ3, [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §5 P3). 사용자 정의에서 조절(accommodation)은 찾은 schema의 online update이고 찾지 못했을 때의 경로가 형성(schema formation)이다. 이 논문의 제목과 주장은 그 용어를 따른다.

### 7-1. 제목과 논지

| 구분 | 내용 |
|---|---|
| 영어 제목 | Learning the Context Switch: Learned Judgments among Assimilation, Selective Accommodation, and Schema Formation with Clarifying Questions |
| 한국어 제목 | context switch 학습하기: 동화·선택적 조절·형성의 학습된 판정과 되묻기 |
| 한 문장 논지 | 한 모델 안에서 학습된 context switch가 어느 schema를 쓸지와 읽기·쓰기·깊이를 함께 정할 때, 규칙형 v0·novelty-only·surprise-only·learned early exit·무작위 gate보다 같은 품질·같은 예산(판정 비용 포함)에서 세 경우의 판정과 선택적 조절을 더 잘하는가, 찾지 못한 문맥에서 되묻고 새 schema를 만드는 형성 경로가 보존과 새 구조 학습을 함께 높이는가, 기준선이 무너진 뒤에도 현재·유효한 과거·전이 품질이 유지되는가를 시험한다 |

### 7-2. 주장

번호는 이전 판 C3-1 ~ C3-5 뒤를 잇는다(대응은 §15). 이전 판이 「accommodation」(분기·create)이라 쓴 곳은 이 판의 「형성」이다. 형성의 평가는 되묻기 대본의 범위 안에서만 주장한다.

| Ck-n | 주장(반증 가능) | 대응 실험 | 지표·대조 | 판정 규칙 형식 | 필요 등급 |
|---|---|---|---|---|---|
| C3-6 | 학습된 context switch는 같은 기반의 규칙형 v0(P1의 `mel-full`), novelty-only 판정, learned early exit, 무작위 판정보다 같은 품질에서 세 경우(동화·조절·형성)의 판정이 정확하고 판정 비용을 포함한 총 호출·계산이 적다. 쉬운 사례만 골라 평균 depth를 줄인 결과는 인정하지 않는다(난이도 층화). 같거나 못하면 학습된 판정의 필요성을 주장하지 않는다 | UJ3의 판정 trace와 예산, 난이도 층화, 판정 oracle(진단 상한) | 판정 혼동행렬, cost-to-quality 곡선(층별), 결정 trace | A + D | 3 |
| C3-7 | 정합도·친숙도와 결합한 선택적 조절(쓰기를 무엇·어디·얼마나·언제로 분해한 정책)은 항상-쓰기(`mel-alwayswrite`)·surprise-only보다 같은 쓰기 예산에서 새 학습과 기존 보존의 쌍을 더 높인다. 분해한 ablation이 각 요소의 기여를 가른다 | 쓰기 정책 접점의 ablation | 새 학습 곡선과 기존 보존의 쌍, 쓰기 수 | A + B | 3 |
| C3-8 | 구조가 어긋난 사례와 낯선 문맥에서 형성 경로(되묻기, 되묻기 뒤 새 schema 생성. 가정(D-57 추천안))는 덮어쓰기·보류·되묻기 없이 바로 답하기(`mel-noask`)보다 기존 조건 보존과 새 구조 학습을 함께 높이고 되묻기 비율이 사전 명세 상한 안이다. branch(가장 비슷한 schema에서 가르기, D-25)와 create 트리거의 두 해석(검색 실패 대 구조적 새로움, N-4)은 기본 해석을 정하지 않고 둘 다 보고한다 | 새 구조·불확실성 family(F04·F09), 되묻기 대본 | 판정 혼동행렬, 보존·학습의 쌍, 되묻기 비율, 되묻기 뒤 재질의 정답률, 해석별 과잉 create율 | A + B | 3(되묻기 대본의 범위 안) |
| C3-9 | 같은 최대 horizon T_max까지 세 군을 실행했을 때 기준선(`hope`와 같은 기반의 Transformer 방식)이 무너진 뒤에도 현재·유효한 과거·전이 품질이 유지되고(획득하지 못한 cohort는 NOT_ACQUIRED로 두며 망각으로 세지 않는다), 복귀(B5)와 조합 전이(B3)가 대조보다 낫다. 붕괴 원인(context 이탈, weight forgetting, 잘못된 retrieval, schema 간섭, 저장 한도 초과)을 분류한다. 유한한 고정 저장으로 임의의 새 사실을 무제한 보존한다고 쓰지 않는다 | TR-1의 장기 유지(2026-11-22 기록 A3), B Schema B3·B5 | 지속 실패 시점 τ_q, age별 유지 곡선, 조합 전이·복귀 정확도, 붕괴 원인 분류 | A + B | 3(T_max까지 실행한 주장만) |
| C3-10 | schema 단위의 제거·교체(표현 제거·교체)와 관계 결속 교란은 같은 크기의 무관 상태 교란보다 구조 전이를 선택적으로 더 줄인다. 재학습한 ablation과 같은 checkpoint의 lesion을 구분한다. 이 주장이 PASS이고 C2-10의 조작적 증거가 확증을 통과한 경우에만 「이 범위에서 schema 형성과 일치하는 인과 증거」라는 한정 문구를 쓴다 | B Schema B3·B5, `fcl diff`, wrong-schema swap, lesion | 선택적 소실의 크기, 무관 교란 대조, 재학습 대 lesion | A | 3 |
| C3-11 | (탐색) 재분장 사례(ET-1)에서 학습된 판정과 형성 경로는 같은 기반의 `hope`·Transformer 방식보다 발견 수준이 높다(오염 probe 수치 병기). ET-2(컷오프 이후 실제 사례)는 소수 사례의 탐색이다. 가정(D-48 추천안)에서 두 단은 탐색이다 | suite S-C(docs/18 §11.2), ET-2 소수 사례 | 발견 수준 곡선, 오염 probe | A + B | 2(탐색) |

**문구.** 판정은 구성 요소이며 정답 oracle이 아니다. 단순 stage ID와 같은 효과이면 새 원리라고 부르지 않는다. 보호 family가 퇴행하면 자동으로 멈춘다. 위상(phase) 조율은 이 논문에서 다루지 않고 event/readiness를 기준선으로 확보한 뒤 비교한다(D-13). 「schema가 형성됐다」는 C3-10이 조건을 채운 경우에만 한정 문구로 쓴다.

### 7-3. 초록

초록은 필요 등급(위 주장 표)을 채워 PASS한 경우의 문장이다. 등급에 못 미치는 주장은 「이 pilot 범위에서 관측했다」로, FAIL이면 §7-5의 negative-result판 문장으로 바꾼다.

**English abstract.** Memory systems for language models usually decide what to store and retrieve with fixed rules and leave the deciding component's cost out of the accounting. In the model studied here, a context switch looks up a stored schema for each context and chooses among assimilating it as it is, accommodating it by online update, or, when none fits, saying the context is unfamiliar, answering from the closest schema, and asking a clarifying question. An earlier stage used two hand-set thresholds. We replace them with a learned switch at two levels: the context level decides which schema to apply, switch to, combine, or hold, and the execution level decides which positions to use, how strongly and how often to write, and when to stop. We compare it with the rule-based switch, novelty-only and surprise-only writing, a learned early exit, a random gate, and the same base used as a Transformer method, at equal quality and equal total budget including the cost of the switch, with difficulty stratified. We follow the same stream to the point where baselines collapse and report current, still-valid past, and transfer quality separately. [Result placeholder: judgment accuracy and total cost at equal quality.] [Result placeholder: selective accommodation at equal write budget.] [Result placeholder: formation with clarifying questions in scripted dialogues.] Only if operational and causal checks both pass do we describe the stored units as consistent with schema formation, within this scope.

**한국어 초록.** 언어모델의 기억 시스템은 대개 무엇을 저장하고 언제 꺼낼지를 고정 규칙으로 정하며, 그 판정을 하는 구성요소의 비용은 계산에서 빠지는 경우가 많다. 여기서 다루는 모델에서는 context switch가 문맥마다 저장된 schema를 찾아 세 경우를 가른다. 맞는 schema를 그대로 쓰는 동화, 그 schema를 online으로 고치는 조절, 맞는 것이 없을 때 낯선 문맥이라고 밝히고 가장 비슷한 schema로 답하며 확인 질문을 하는 형성이다. 앞 단계는 이 판정을 손으로 정한 두 임계값으로 했다. 이를 학습된 판정으로 바꾼다. 문맥 수준은 어떤 schema를 적용·전환·조합·보류할지를, 실행 수준은 어느 위치를 쓰고 어떤 강도로 몇 번 쓰며 언제 멈출지를 정한다. 규칙형 판정, novelty만 보는 쓰기와 surprise만 보는 쓰기, 학습된 early exit, 무작위 gate, 같은 기반의 Transformer 방식을 판정 비용을 포함한 같은 총 예산과 같은 품질에서 비교하고, 쉬운 사례가 평균을 낮추지 못하게 난이도를 층화한다. 보존된 동작이 퇴행하면 보호 family가 학습을 멈춘다. 기준선이 무너지는 지점까지 같은 stream을 따라가며 현재·유효한 과거·전이 품질을 따로 보고한다. [결과 자리표시자: 같은 품질에서 판정 정확도와 총 비용.] [결과 자리표시자: 같은 쓰기 예산에서 선택적 조절.] [결과 자리표시자: 대본 대화에서 형성과 되묻기.] 조작적 증거와 인과 개입이 모두 통과할 때에만 저장된 단위를 이 범위 안에서 schema 형성과 일치한다고 서술한다.

### 7-4. 실험 설계

| 항목 | 계획(PROPOSAL) |
|---|---|
| 실험 환경 (HW / SW / 모델 고정) | HW: P1·P2와 같은 규칙(종료 gate는 host·노트북, 학습·readout은 runcrate의 같은 장치 묶음, 「PAPER-3 묶음표」). SW: 결정이 관측 가능한 state에만 근거하는 판정(아직 생성되지 않은 token을 참조하지 않음), 판정 비용을 계산량에 포함하는 원장, 보호 family 자동 중단, 되묻기 응답 서식과 대본 harness, bundle에 판정 상태 포함. 모델: P1·P2와 같은 기반 한 종 |
| 학습 data | 판정·선택적 조절·형성을 학습하는 train world(구조 family 3종, 새 구조·불확실성·지연 피드백 일부: F04·F09·F08, 되묻기 대본과 사용자 답의 변형). 평가 세계와 분리 |
| test data | fresh sealed cohort, 난이도 층화(쉬운 사례 층 분리), lure 확대, 사용자 답의 변형(정답·모호·오답)을 넣은 되묻기 대본, 공통 T_max의 장기 stream, ET-1 재분장(오염 probe 병기)과 ET-2 소수 사례(탐색) |
| 비교 대조 | baseline: 규칙형 v0, 고정 loop·depth, novelty-only, surprise-only, learned early exit, 무작위 gate, 항상-쓰기(`mel-alwayswrite`), 되묻기 없이 바로 답하기(`mel-noask`), 판정 oracle(진단 상한), 같은 기반의 `hope`와 Transformer 방식. CMS 조율 계열 대조(고정 주기·frequency-adaptive·event/readiness. 위상 조율은 다루지 않음). ablation: 쓰기 정책을 무엇·어디·얼마나·언제로 분해, halting. 인과 개입: wrong-schema swap, 표현 제거·교체, 같은 크기의 무관 교란, 재학습 ablation 대 lesion |
| 객관 증명 | 사전 명세·봉인·fresh cohort·독립 evaluator, 같은 품질에서의 사전 명세 비교(난이도 층별로도 방향 일치), 시도 수 기록, 판정 비용 포함 total cost, 결정 trace 재현(저장·복원 뒤 같은 판정), 원장·manifest·harness 공개 |

### 7-5. 선행 연구, 위협, negative-result판, 투고·의존

- **선행 연구와 차별점.** [related-work.md](/home/jimmy/repos/full-continual-learning/research/2026-11-18-blueprint-et-design/related-work.md) §1-5(2026-11-18 조사, 초록 수준)를 따른다. 외부 텍스트 기억의 갱신 판정(Janus A57, Memory-R1 S87, MINDSET S53)과 사용 방식 router(OMCE S88, Self-RAG S89, MemRL S90)가 가장 가깝다. 이 논문이 다르게 주장하는 것은 모델 내부 state의 읽기·쓰기·깊이를 같은 모델이 학습한다는 점(U05)과 판정이 세 경우(동화·조절·형성)에 대한 것이라는 점이다. 비모수 Bayesian expert 증설(CN-DPM A58)과 편집·codebook 계열(GRACE A59, WISE A30, EM-LLM A60)은 형성 경로의 비교 대상이다. 유효성을 판단하는 read(SciValidityBench S91)는 선택 오류와 연결된다.
- **그림·표 계획.** Fig 1 학습된 context switch의 두 수준과 신호·출력, Fig 2 판정 혼동행렬과 cost-to-quality 곡선(층별) [자리표시자], Fig 3 쓰기 정책 분해 ablation [자리표시자], Fig 4 형성 경로: 되묻기 비율과 되묻기 뒤 재질의 정답률 [자리표시자], Fig 5 장기 유지 곡선과 붕괴 원인 분류 [자리표시자], Fig 6 표현 제거·교체의 선택적 소실 [자리표시자], Fig 7 ET-1 곡선(탐색) [자리표시자], Tab 1 판정 입력·출력과 비용 원장, Tab 2 보호 family와 자동 중단 기록.
- **타당성 위협.** (i) 학습된 판정이 규칙형 v0를 같은 예산에서 이기지 못할 수 있다(그러면 학습된 판정의 필요성을 주장하지 않는다). (ii) 쉬운 사례 선택과 평균 depth 감소의 혼동(난이도 층화로 통제). (iii) 판정 자체의 비용 누락. (iv) 형성이 단순 stage ID와 같은 효과일 수 있다. (v) 되묻기 대본이 실제 사용자 부담과 다를 수 있다. (vi) 모델 1종·합성 family.
- **negative-result판.** 영어 제목 A Learned Context Switch Does Not Beat a Rule at Equal Budget: Negative Results for Selective Accommodation and Schema Formation / 한국어 제목 같은 예산에서 학습된 context switch가 규칙을 이기지 못했다: 선택적 조절과 형성의 음성 결과. 주장: C3-6 ~ C3-8에서 학습된 판정이 규칙형 v0와 구분되지 않았고, 따라서 학습된 판정은 이 범위에서 필요하다고 주장하지 않는다.
- **투고 후보(미확정).** ML 학회의 다음 회차, TMLR, 평생 학습 계열(related-work.md §6, 2027 공지 미확인). Ali 공동논문([14-schema-lifecycle-crud-and-joint-paper.md](/home/jimmy/repos/full-continual-learning/docs/14-schema-lifecycle-crud-and-joint-paper.md))과의 관계는 §11과 N-6.
- **앞 논문에 대한 의존.** PAPER-1·PAPER-2의 세 군 모델·loop·depth 격자·평가 harness, PAPER-0의 시험대, PAPER-0b의 ET 도구(ET-1 탐색).

## 8. PAPER-4 (P4: schema store의 해상도, 규모·DRAM offload·Sleep 정리·세션 간·외부화) — 뼈대

먼 phase이므로 제목·논지·주장의 형식·초록 뼈대를 쓰고 실험 설계는 목표·gate·선택지·결정 대기로 쓴다. 모델 이름·규모·수치는 쓰지 않는다. P4의 제품은 schema가 시간에 따라 늘어나는 상황을 감당하는 제품이다(UJ4, [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §5 P4): store 규모 확대와 상주 용량 대비 DRAM offload의 실측, Sleep에 의한 store의 정리·병합, 세션 간 유지, 외부화 v0(bundle export/import·offload/reload·version lineage). Sleep 자체는 P1에서 한 번 들어와 있고 P4는 그 해상도를 올린다.

### 8-1. 제목과 논지

| 구분 | 내용 |
|---|---|
| 영어 제목 | Schemas That Grow: Scale, DRAM Offloading, Sleep-Based Consolidation, and Externalization of a Schema Store |
| 한국어 제목 | 늘어나는 schema: schema store의 규모, DRAM offload, Sleep에 의한 정리, 외부화 |
| 한 문장 논지 | schema가 시간에 따라 단조 증가해도 상주 용량 대비 store 크기·적재 지연·잘못 올린 비율이 사전 명세 상한 안에서 유지되는가, Sleep으로 정리·병합한 상태(SES)가 정리하지 않은 상태(SE)보다 세션 2의 구조 공유 새 사례를 더 적은 관측·더 적은 총 계산으로 푸는가(같은 데이터·총 계산량의 replay-only·teacher 대조와 비교), 외부화한 versioned schema가 reload 뒤에도 판단과 후속 학습의 일관성을 지키는가를 시험한다 |

### 8-2. 주장의 형식

번호는 이전 판 C4-1 ~ C4-4 뒤를 잇는다(대응은 §15). store는 지우지 않고 내린다(CORE-4의 「단조 증가」를 지우지 않는다는 뜻으로 읽는다, [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §6.3).

| Ck-n | 주장(형식) | 대응 | 판정 규칙 형식 | 필요 등급 |
|---|---|---|---|---|
| C4-5 | schema 수가 늘어나는 긴 horizon에서 store의 상주 용량 대비 크기, 내리기·올리기 지연, 잘못 올린 비율이 사전 명세 상한 안에서 유지되고, 총 저장 고정과 외부 archive 증가 허용의 두 자원 조건을 분리해 보고했을 때 TR-1B 품질이 같은 기반의 `hope`·Transformer 방식보다 낫다. 저장 증가를 장부에서 빼지 않는다 | UJ4, TR-1의 긴 horizon(2026-11-22 기록 A3) | A + D | 3 |
| C4-6 | Sleep으로 store를 정리·병합한 상태(SES)는 정리하지 않은 상태(SE)보다 세션 2의 새 구조 사례에서 필요한 관측 수와 amortized total 계산(Sleep·offload·warmup 비용 포함)이 적고, 같은 데이터·총 계산량의 replay-only·teacher distillation 대조를 이긴다. H-SAMPLE과 H-COMPUTE를 따로 판정한다 | UJ4, SE 대 SES | A + D | 3 |
| C4-7 | bundle export/import·offload/reload 뒤 판단과 후속 학습이 허용오차 안에서 일관되고 모델 revision 불일치·migration은 거부된다. stale index와 계보 보존은 측정한다 | F12, 외부화 계약 테스트 | C(계약) + A | 계약 1, 효용 3 |
| C4-8 | Sleep 뒤 savings·세션 간 ABA·zero-shot 재평가에서 보존이 대조보다 낫다(보호 지표) | 세션 간 ABA | B + A | 3 |
| C4-9 | (탐색) ET-1 재분장에서 Sleep 전후 발견 수준의 잠복 효과(미해결 불일치가 Sleep 뒤 재구조화로 이어지는가)가 Sleep 없는 상태보다 크다. ET-2(컷오프 이후 실제 사례)는 소수 사례의 탐색, ET-3p(`np0` arm으로 도는 절차 계약)는 절차 완주만 본다. 가정(D-48 추천안) | suite S-C, ET-2, ET-3p | A + B(ET-3p는 C) | 2 이하(탐색), ET-3p는 1 |

**상한 문구.** 통합된 weights에서 개별 source 삭제가 완전하다고 약속하지 않는다(삭제 의존성은 측정해서 보고한다). 저장·재구성 성공을 판단 효용으로 해석하지 않는다. tensor shape·hash만 확인한 외부화는 통과로 보지 않는다. 유한한 고정 저장으로 임의의 새 사실을 무제한 정확히 보존한다고 쓰지 않는다.

### 8-3. 초록 뼈대

초록은 필요 등급(위 주장 표)을 채워 PASS한 경우의 문장이다. 등급에 못 미치는 주장은 「이 pilot 범위에서 관측했다」로, FAIL이면 §8-5의 negative-result판 문장으로 바꾼다.

**English abstract.** A model that keeps learning accumulates schemas over time, and a store that grows without bound cannot stay on the device. We study a schema store at larger scale. Units learned in context are kept in three tiers, device memory, host memory, and disk, and are moved between them as contexts change, while a sleep step consolidates and merges units. The store can be exported, imported, versioned, and reloaded in a new process, with refusal of incompatible model revisions. We ask three questions over long horizons and across sessions. As schemas accumulate, do load latency, the share of wrongly loaded units, and quality stay within pre-specified bounds, both under a fixed total storage budget and with a growing external archive allowed? Does a consolidated state need fewer observations and less amortized total computation, including sleep, offloading, and warm-up, on new cases that share structure, than the same state without consolidation and than replay-only and teacher-distillation controls given the same data and total compute? Do judgments and later learning remain consistent after reload and across sessions, including revisits of earlier conditions? [Result placeholder: store growth, load latency, and quality across horizons.] [Result placeholder: effect of consolidation on later learning and amortized cost.] [Result placeholder: reload consistency and cross-session preservation.] We do not guarantee that deleting one source removes its influence from consolidated weights; the dependence is measured and reported.

**한국어 초록 뼈대.** 계속 학습하는 모델은 시간에 따라 schema를 쌓고, 한없이 늘어나는 store는 장치에 머물 수 없다. 이 논문은 더 큰 규모의 schema store를 다룬다. context에서 배운 단위는 장치 메모리·host 메모리·디스크의 세 층에 두고 문맥이 바뀔 때 오르내리며, Sleep 단계가 단위를 정리하고 병합한다. store는 내보내고 불러오고 version을 매기고 새 프로세스에서 다시 불러올 수 있으며 맞지 않는 모델 revision은 거부한다. 긴 horizon과 세션을 넘어 세 가지를 묻는다. schema가 쌓일 때 적재 지연, 잘못 올린 단위의 비율, 품질이 사전 명세 상한 안에 머무는가(총 저장 고정과 외부 archive 증가 허용을 둘 다). 정리·병합한 상태가 정리하지 않은 상태와, 같은 데이터·같은 총 계산량의 replay-only·teacher distillation 대조보다, 구조를 공유하는 새 사례에서 더 적은 관측과 Sleep·offload·warmup을 포함한 더 적은 amortized 총 계산을 쓰는가. reload 뒤와 세션을 넘어, 이전 조건의 재방문을 포함해 판단과 후속 학습이 일관되는가. [결과 자리표시자: horizon별 store 증가·적재 지연·품질.] [결과 자리표시자: 정리·병합이 이후 학습과 amortized 비용에 준 효과.] [결과 자리표시자: reload 일관성과 세션 간 보존.] 통합된 weights에서 개별 source 삭제가 그 영향을 지운다고 보장하지 않으며 삭제 의존성은 측정해 보고한다.

### 8-4. 실험 설계: 목표·gate·선택지·결정 대기

| 항목 | 내용 |
|---|---|
| 실험 환경 | 목표: 실제 Sleep·실제 store 이동(내리기·올리기)·실제 offload/reload·실제 프로세스 재시작의 UJ4. gate: UJ4 E2E와 UJ0 ~ UJ3 회귀. 선택지: Sleep과 store의 실행 장치(host 대 runcrate, 「PAPER-4 묶음표」), 외부화 형식과 위치. 결정 대기: 계산 결정 D-04, 외부화 형식, P5를 둘로 나눌지(P4 종료 재검토) |
| 학습 data | 목표: 다세션 이력과 같은 경험의 replay·teacher–student 학습. 선택지: replay 후보 선별(novelty × familiarity 대 고정), 공고화 시점(event/readiness 대 고정 주기), deep-to-shallow distillation 포함 여부. 결정 대기: replay 예산의 단위(호출·token·optimizer step) |
| test data | 목표: 세션 2의 fresh sealed 구조 사례, 세션 간 ABA, zero-shot 재평가, 긴 horizon의 stream, ET-1 잠복 사례, ET-2 소수 사례. 선택지: ET-2 사례 선정(공개 모델의 지식 마감이 확인된 것). 결정 대기: ET-2가 fresh locked cohort 조건을 채우는지(OPEN) |
| 비교 대조 | 같은 데이터·총 계산량의 replay-only와 teacher distillation, Sleep 없음(SE), offload-only 대 eviction(내리기 대 지우기), 같은 기반의 `hope`와 Transformer 방식. 선택: 무학습 Sleep 대조(docs/18 §11.5의 이월 설계) |
| 객관 증명 | 사전 명세·봉인·독립 evaluator, bundle manifest·hash·revision mismatch·rollback·migration 거부·세션 간 state 격리의 자동 테스트, SE 대 SES의 H-SAMPLE·H-COMPUTE 분리 판정, 두 자원 조건의 분리. 결정 대기: 삭제 보장 범위(보장 없음 유지), Delete/Retain 정책의 첫 phase(N-3) |

### 8-5. 선행 연구, 위협, negative-result판, 투고·의존

- **선행 연구와 차별점.** [related-work.md](/home/jimmy/repos/full-continual-learning/research/2026-11-18-blueprint-et-design/related-work.md) §1-6(2026-11-18 조사, 초록 수준)을 따른다. Sleep·공고화(Language Models Need Sleep A03, SoMem S36, 사전 계산 A61), 텍스트 기억의 야간 통합(DCPM S92, Hippo S93, Use and Disuse S94), 생성적 재생(A62, A63)이 가장 가깝고, 외부화는 adapter·KV 아티팩트 계열(S-LoRA A32, LoraHub A64, Text-to-LoRA A65, Cartridges A66, KV-Skill S95)이다. 이 논문이 다르게 주장하는 것은 schema 수준 Sleep의 이후 효과와 store의 세 층 이동, version·호환성 계약, 삭제 의존성이다. 공식 구현이 없는 Sleep을 얼마나 옮겼는지(재현 수준)는 PAPER-1의 표를 이어 쓴다.
- **그림·표 계획(뼈대).** Fig 1 UJ4 여정과 store의 세 층·Sleep·외부화 구조, Fig 2 schema 수에 따른 상주 크기·적재 지연·잘못 올린 비율 [자리표시자], Fig 3 SE 대 SES 곡선과 amortized 비용 [자리표시자], Fig 4 reload 일관성과 stale index [자리표시자], Fig 5 세션 간 ABA·savings [자리표시자], Tab 1 대조(replay-only·teacher)와 예산 일치, Tab 2 외부화 계약 테스트.
- **위협.** 저장된 생성물의 오류 고정(S67)이 Sleep 이득을 상쇄할 수 있다. 같은 데이터·총 계산량이 아닌 비교는 무효다. 삭제 완전성은 약속하지 않는다. 총 저장 고정과 외부 archive 증가 허용을 섞어 읽으면 저장 효율을 과장한다.
- **negative-result판.** 영어 제목 Sleep Does Not Beat Replay at Equal Compute: Negative Results for Schema Consolidation and Externalization / 한국어 제목 같은 계산에서 Sleep이 재생을 이기지 못했다: schema 통합과 외부화의 음성 결과. 주장: C4-6에서 SES가 replay-only·teacher 대조와 구분되지 않았다면 Sleep 이득 문구를 쓰지 않고 학습 Sleep의 기준선이 높아졌다는 사실을 보고한다. store의 증가가 감당되지 않으면(C4-5) 측정값과 원인을 분리해 보고한다([09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §7).
- **투고 후보(미확정).** ML 학회의 다음 회차, TMLR, 평생 학습 계열(related-work.md §6). Ali 공동논문의 Delete/Retain·Read/Activate 정책과 관련해 §11과 N-6.
- **앞 논문에 대한 의존.** PAPER-1 ~ 3의 세 군 모델·판정, PAPER-0의 시험대와 Transformer 방식 arm, PAPER-0b의 ET 도구(ET-1 잠복).

## 9. PAPER-5 (P5: 규모, 같은 기반 agent 대조·시간캡슐 기반·실제 consumer) — 뼈대

P5의 제품은 검증된 범위를 넓히고 실제 consumer에 연결하는 제품이다(UJ5, [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §5 P5): agent 방식과 같은 기반으로 비교할 수 있는 크기의 기반, 두 번째 기반, 자연어 혼합 도메인, 시간캡슐 기반 retrofit 위의 ET-3, 실제 agent의 session 접점 연결, 제한 운용. 모델 이름·크기·수치는 선택지와 결정 대기로만 쓴다. P5는 해상도가 낮으며 P4 종료 재검토에서 둘로 나눌지(범위 확대 / 연결·운용) 정한다. 나누면 이 논문도 둘이 된다.

### 9-1. 제목과 논지

| 구분 | 내용 |
|---|---|
| 영어 제목 | Scaling the Comparison: Same-Base Agent Controls, Time-Capsule Bases, and a Real Consumer for a Schema-Based Model |
| 한국어 제목 | 비교를 키우기: 같은 기반의 agent 대조, 시간캡슐 기반, 실제 consumer 연결 |
| 한 문장 논지 | Melete 군과 HOPE(Sleep) 군이 같은 기반의 Transformer 방식 대조(그 기반에서 되는 arm, 크기를 키워 agent 방식까지)를 이긴다는 판정이 두 번째 기반·자연어 혼합 도메인·실제 consumer로 넓힌 범위에서도 새 fresh cohort에서 유지되는지 확인하고, 시간캡슐 기반 retrofit의 pilot 발견 곡선은 개발 pilot 등급으로만 보고한다 |

### 9-2. 주장의 형식

번호는 이전 판 C5-1 ~ C5-4 뒤를 잇는다(대응은 §15). 이전 판의 「학습 모듈은 같은 예산의 NP arm보다 나을 때만 필요하다」는 같은 기반의 Transformer 방식 대조(`agent` 포함)에 대한 같은 취지의 문장으로 바뀌었다(MD-1202-I).

| Ck-n | 주장(형식) | 대응 | 판정 규칙 형식 | 필요 등급 |
|---|---|---|---|---|
| C5-5 | 두 번째 기반(크기 또는 계열이 다름)과 자연어 혼합 도메인의 새 fresh cohort에서 앞 논문의 핵심 우위(TR-1B·TR-1A)가 유지된다 | UJ5 회귀와 복제 | A + B | 4 |
| C5-6 | agent 방식이 되는 크기의 기반에서 Melete 군과 HOPE(Sleep) 군은 같은 기반의 `agent`·`ctx-compact`·`rag`보다 같은 N·같은 총 C에서 낫다. 같거나 못하면 그 범위에서 Melete의 필요성을 주장하지 않는다 | 같은 기반 agent 대조(D-55) | A | 4 |
| C5-7 | 실제 consumer(agent)가 같은 session 접점으로 경험·질문·정정·재시작 복원을 이어가며, 관측한 호출 coverage와 검증한 삭제 의존성 안에서 latency 분포·residency·offload warmup이 보고된다 | UJ5 | C + 측정 | 5(관측한 coverage 안) |
| C5-8 | 시간캡슐 기반에 retrofit한 시스템의 pilot 대상 발견 곡선을 대조 arm·대조 stream 대비 보고한다. pilot 대상은 개발에 노출되므로 상한 2이고 「발견했다」는 쓰지 않는다 | ET-3 | A + B(탐색) | 2 |

### 9-3. 초록 뼈대

초록은 필요 등급(위 주장 표)을 채워 PASS한 경우의 문장이다. 등급에 못 미치는 주장은 「이 pilot 범위에서 관측했다」로, FAIL이면 §9-5의 negative-result판 문장으로 바꾼다.

**English abstract.** Claims about a continual-learning model are only as strong as the bases, domains, and consumers on which they were tested. We extend the comparison along three axes. First, we use a base large enough for an agent with file and retrieval tools to run on it, so the model meets the strongest Transformer method under the same information and total compute. Second, we add a second base that differs in size or family, and a natural-language mixed domain. Third, we connect a real consumer, an agent that uses the system through the same session interface as the command line. The central question is whether the model and its HOPE-with-sleep base keep beating same-base Transformer methods, including the agent, since added complexity is justified only then. We replicate the earlier confirmations on a new fresh cohort, report latency percentiles, residency, offload warm-up, and deletion dependency within the call coverage we observed, and run a pilot discovery experiment on a time-capsule base to which the model has been retrofitted. [Result placeholder: replication on a second base and a mixed domain.] [Result placeholder: comparison with the same-base agent and other Transformer methods.] [Result placeholder: operational measures within observed coverage.] The pilot discovery readout is a development pilot because its target is exposed to development; no discovery is claimed. We do not extend results from partially retrofitted layers to all layers or to call paths we did not observe.

**한국어 초록 뼈대.** 지속학습 모델에 대한 주장은 시험한 기반·도메인·consumer만큼만 강하다. 비교를 세 축으로 넓힌다. 첫째, 파일과 검색 도구를 가진 agent가 같은 기반에서 돌 수 있는 크기의 기반을 써서 가장 강한 Transformer 방식과 같은 정보·같은 총 계산에서 비교한다. 둘째, 크기 또는 계열이 다른 두 번째 기반과 자연어 혼합 도메인을 더한다. 셋째, CLI와 같은 session 접점으로 시스템을 쓰는 실제 consumer(agent)를 연결한다. 중심 질문은 모델과 그 기반인 HOPE(Sleep) 군이 agent를 포함한 같은 기반의 Transformer 방식을 계속 이기는가이며 이기는 경우에만 복잡성이 정당하다. 앞 논문의 확증을 새 fresh cohort에서 복제하고, 관측한 호출 coverage 안에서 latency 분포·residency·offload warmup·삭제 의존성을 보고하며, 시스템을 retrofit한 시간캡슐 기반에서 pilot 발견 실험을 한다. [결과 자리표시자: 두 번째 기반과 혼합 도메인에서 확증된 효과의 복제.] [결과 자리표시자: 같은 기반의 agent와 다른 Transformer 방식과의 비교.] [결과 자리표시자: 관측한 coverage 안의 운영 지표.] pilot 발견 readout은 대상이 개발에 노출되므로 개발 pilot 등급으로 한정하며 발견을 주장하지 않는다. 일부 layer만 retrofit한 결과를 전 층으로, 관측하지 않은 호출 경로로 확대하지 않는다.

### 9-4. 실험 설계: 목표·gate·선택지·결정 대기

| 항목 | 내용 |
|---|---|
| 실험 환경 | 목표: 실제 agent·실제 가중치·실제 write·저장·재시작·외부 consumer의 UJ5, 같은 기반 agent 대조가 되는 기반에서의 세 군 TR-1B. gate: UJ5 E2E와 UJ0 ~ UJ4 회귀, 모델 revision·tokenizer 계약, multi-user 격리, 삭제 의존성. 선택지: 두 번째 기반의 크기·계열, agent 방식과 같은 기반 비교가 되는 크기(D-55·D-12), 시간캡슐 기반 확보 방식(공개 모델 사용[기본] / 소형 자체 사전학습 / 중형 자체 사전학습)과 구현 위치. 결정 대기: D-12, D-11(consumer 접점), D-29, 「PAPER-5 묶음표」 |
| 학습 data | 목표: 두 번째 기반과 시간캡슐 기반에 대한 retrofit 학습과 자연어 혼합 도메인 경험. 선택지: 혼합 도메인의 구성, 시간캡슐 기반 retrofit의 학습 규모. 결정 대기: 자연어 도메인 data의 출처·라이선스 |
| test data | 목표: 새 fresh cohort(두 번째 기반·혼합 도메인), 실제 consumer 과제, ET-3 pilot 대상. 선택지: consumer 과제 구성, 정보 D의 외부 후보(조사 기록의 후보 표)를 복제 원천으로 쓸지(D-56). 결정 대기: pilot 대상([17-einstein-test.md](/home/jimmy/repos/full-continual-learning/docs/17-einstein-test.md)의 추천 묶음에서 사용자가 결정) |
| 비교 대조 | 각 기반의 같은 기반 `hope`와 Transformer 방식(`agent` 포함), 외부 frozen LLM + RAG(consumer 접점의 대조군), 앞 논문의 대조 arm, ET-3의 대조 arm·대조 stream |
| 객관 증명 | 등급 4 readout(두 기반·자연어 혼합 도메인·새 fresh cohort의 사전 명세·봉인), 운용 coverage 보고, 독립 검토. 선택지: P5를 범위 확대와 연결·운용으로 나눌지(P4 종료 재검토). 결정 대기: 실험 B(Base와 post-training, [13-schema-decomposition-and-interference.md](/home/jimmy/repos/full-continual-learning/docs/13-schema-decomposition-and-interference.md) §10 B)를 P5에 둘지(N-5) |

### 9-5. 선행 연구, 위협, negative-result판, 투고·의존

- **선행 연구와 차별점.** [related-work.md](/home/jimmy/repos/full-continual-learning/research/2026-11-18-blueprint-et-design/related-work.md) §1-7(2026-11-18 조사, 초록 수준)을 따른다. 기억·재귀·선형 RNN을 기존 LLM에 이식·증류하는 retrofit 계열(Titan-Llama A04, Retrofitted Recurrence A13, Mamba in the Llama A67)과 배포 지향 기억 표현(Cartridges A66, Sparse Memory Finetuning A42), 실서비스형 agent 기억(Mem0 S74, A-MEM S73, MemGPT S75)이 가장 가깝다. agent 기억의 비교 평가(S172, S173, S189)는 §3-5를 따른다. 시간캡슐 모델은 [17-einstein-test.md](/home/jimmy/repos/full-continual-learning/docs/17-einstein-test.md)와 2026-11-18 조사 기록이 소유한다.
- **그림·표 계획(뼈대).** Fig 1 확대 축(같은 기반 agent 대조·두 번째 기반·혼합 도메인·consumer), Fig 2 복제 결과와 같은 기반 agent 대비 [자리표시자], Fig 3 운영 지표 분포(latency·residency·warmup) [자리표시자], Fig 4 ET-3 pilot 곡선(개발 pilot 등급) [자리표시자], Tab 1 관측한 호출 coverage와 삭제 의존성.
- **위협.** 부분 layer 결과를 전 층으로, 관측하지 않은 agent·model-call 경로를 포괄한다고 확대하는 오류. 개인 DB·native 권한 자동 활성화 금지. 같은 기반 agent 대조가 되는 크기의 기반이 P1의 기반과 다르면 앞 논문의 결과와 이어 읽을 수 없다.
- **negative-result판.** 영어 제목 When a Schema-Based Model Fails to Beat the Same-Base Agent at Scale / 한국어 제목 규모를 키워도 schema 기반 모델이 같은 기반의 agent를 이기지 못할 때. 주장: C5-6에서 Melete 군이 같은 기반의 Transformer 방식과 구분되지 않았으면 그 범위에서 Melete의 필요성을 주장하지 않는다.
- **투고 후보(미확정).** ML 학회의 다음 회차, 시스템·agent 계열. 성격과 마감은 related-work.md §6.
- **앞 논문에 대한 의존.** PAPER-1 ~ 4 전부, PAPER-0의 시험대와 Transformer 방식 arm, PAPER-0b의 ET 절차.

## 10. PAPER-6 (P6(ET): 역사 ET 최종) — 뼈대

P6(ET)의 제품은 사용자가 CLI에서 기반 모델을 지정하고 인물 stream을 시간순으로 투입하며 checkpoint마다 발견 곡선을 보고 봉인 대상 판정 보고를 받는 제품이다(UJ6). 평가만 하는 phase가 아니라 입력 경로(READ·OBSERVE·NOTE·QUESTION·DISCUSS·TRY), 시간 필터·누수 감사, T0 이후 세계 지식의 지속학습 입력, 곡선 보고기를 갖춘 제품의 해상도 상승이다. 제품 정의는 2026-11-18판을 유지하고 「System ONE」을 「Melete」로 읽는다(N-1). 시간캡슐 기반 위에 Melete 군(HOPE(Sleep)와 세 기제)을 얹은 시스템이다. 대상 묶음과 시간캡슐 기반의 선택은 [17-einstein-test.md](/home/jimmy/repos/full-continual-learning/docs/17-einstein-test.md)의 대상 묶음 절과 사용자 결정이 소유하고 여기서 이름을 고르지 않는다. 가정(D-48 추천안)에서 ET-4가 TR-2의 판정 대상이고 그 앞 단(ET-0 ~ ET-2)은 탐색이다. 이 논문의 목표 문장은 CORE-2(그 주관이 인과를 가지고 형성된 schema를 시험이 요구한다)를 우리 운영 정의로 시험하는 것이다.

### 10-1. 제목과 논지

| 구분 | 내용 |
|---|---|
| 영어 제목 | Experience-Conditioned Discovery on Sealed Historical Targets |
| 한국어 제목 | 봉인된 역사 대상에서의 경험 조건부 발견 |
| 한 문장 논지 | 「T0까지의 세계 지식을 가진 기반 위에서, 한 인물의 경험 stream을 schema로 쌓고 미해결 불일치를 보존했다가 재조합·재구조화하는 시스템은, 같은 기반에 같은 자료를 기억 없이 또는 평면 기억으로 준 경우보다 (i) 더 적은 입력에서 (ii) 더 높은 발견 수준에 이르고, (iii) 그 차이는 stream의 내용에 특이적이다(대조 stream에서는 나오지 않는다).」 이 문장을 봉인 주력 대상 묶음에서 사전 명세 판정으로 시험한다. 「탐색」은 등급 2 이하로만 보고하고 「발견했다」는 이 범위 태그와 함께만 쓴다 |

### 10-2. 주장의 형식

번호와 뜻은 이전 판 그대로다(유지). C6-1과 C6-4는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §5 P6의 종료 gate가 가리키므로 뜻을 바꾸지 않는다. C6-3은 대조 arm의 이름만 새 이름으로 바꿨다(`np0`는 대역이 아니라 Transformer 방식 대조군이다).

| Ck-n | 주장(형식) | 대응 | 판정 규칙 형식 | 필요 등급 |
|---|---|---|---|---|
| C6-1 | 봉인 주력 대상 묶음·시간캡슐 기반·입력 tier에서 사전 명세 판정 PC-1 ~ PC-10([17-einstein-test.md](/home/jimmy/repos/full-continual-learning/docs/17-einstein-test.md) §10.1)을 통과한다. 통과 문구는 범위 태그가 붙은 문장뿐이다 | UJ6 ET-4 | docs/17 §10.1의 형식(값은 봉인 전 확정) | 3(4는 OPEN) |
| C6-2 | 대조 stream(없음·순서 섞기·같은 시기 비발견자·무관 인물·핵심 입력 제거)에서는 같은 곡선이 나오지 않는다(H-DISCOVER의 stream 특이성) | 대조 stream 곡선 | A | 3 |
| C6-3 | 최초 발견 시점이 같은 기반의 기억 없음(`base`)·HOPE(Sleep) 군(`hope`)·Transformer 방식 arm(`ctx-full`·`rag`·`agent`·`np0`)·store 없는 절제(`mel-nostore`)보다 이르고 최고 수준·곡선 아래 면적이 높으며 입력 내재 수준을 넘는다 | 발견 곡선 지표 | A + B | 3 |
| C6-4 | 누설 제거 변형에서도 C6-1 ~ C6-3이 성립하고 오발견율과 새로움 검사(기반의 지식 W에서 검색되지 않음)를 통과한다 | 누수 감사, 새로움 검사 | B | 3 |

**문구 규칙.** 「아인슈타인 테스트를 통과했다」는 쓰지 않는다(공개된 실행 절차가 없는 시험을 운영 정의로 바꿔 시험하는 것이므로). 쓸 수 있는 말은 「이 대상 묶음·이 시간캡슐 기반·이 입력 tier에서 사전 명세 ET-4 판정을 통과했다(대조 stream 대비 특이적, 입력 내재 수준 초과)」까지다. 대상이 한두 개이고 구성요소가 중도 절단되면 INCONCLUSIVE가 정직한 결과일 수 있다. 사용자 확인 후보는 D-34와 D-45다.

### 10-3. 초록 뼈대

초록은 필요 등급(위 주장 표)을 채워 PASS한 경우의 문장이다. 등급에 못 미치는 주장은 「이 pilot 범위에서 관측했다」로, FAIL이면 §10-5의 negative-result판 문장으로 바꾼다.

**English abstract.** We ask whether a system that knows the world up to a historical date and then receives one person's experience stream in time order reaches a later discovery earlier and at a higher level than the same base given the same material without memory, through Transformer methods, or with HOPE and sleep alone, and whether this difference is specific to the content of the stream. The system adds a schema store, a context switch, and case-dependent depth to HOPE with sleep on a time-capsule base, and the world after the cutoff enters as continual-learning input rather than through retraining. We evaluate on a sealed bundle of historical targets chosen by pre-registered criteria, using input tiers that separate dated primary sources from reconstruction and plausible synthesis, control streams that remove, shuffle, replace, or ablate the stream, an input-inherent level that separates repetition from going beyond the input, per-item leakage scoring, and a leakage-removed variant. Blind raters score neutral probes at pre-registered checkpoints on a shared scale. [Result placeholder: verdict of the pre-specified decision rule on the sealed targets.] [Result placeholder: discovery curves against control streams.] [Result placeholder: first-discovery point and highest level against the comparison arms.] [Result placeholder: robustness under leakage removal.] A positive verdict is reported only with the scope tags of target bundle, base model, and input tier, and it is not described as passing a general test.

**한국어 초록 뼈대.** 어떤 역사적 시점까지의 세계 지식을 가진 시스템이 이후 한 인물의 경험 stream을 시간순으로 받을 때, 같은 자료를 기억 없이, Transformer 방식으로, 또는 HOPE와 Sleep만으로 받은 같은 기반보다 더 일찍 더 높은 수준의 발견에 이르는지, 그 차이가 stream의 내용에 특이적인지를 묻는다. 시스템은 시간캡슐 기반 위의 HOPE(Sleep)에 schema store, context switch, 경우별 깊이를 더한 것이고, 컷오프 이후의 세계는 재학습이 아니라 지속학습 입력으로 들어간다. 사전 등록한 기준으로 고른 봉인 역사 대상 묶음에서 평가하며, 날짜 있는 일차 사료·재구성·그럴듯한 합성을 가르는 입력 tier, stream을 없애거나 섞거나 바꾸거나 핵심 입력을 제거하는 대조 stream, 되풀이와 초월을 가르는 입력 내재 수준, 항목별 누설도 채점, 누설 제거 변형을 쓴다. 맹검 채점자가 사전 등록한 checkpoint의 중립 probe를 같은 척도로 채점한다. [결과 자리표시자: 봉인 대상에서 사전 명세 판정 규칙의 결과.] [결과 자리표시자: 대조 stream 대비 발견 곡선.] [결과 자리표시자: 비교 arm 대비 최초 발견 시점과 최고 수준.] [결과 자리표시자: 누설 제거 아래의 강건성.] 긍정 판정은 대상 묶음·기반 모델·입력 tier의 범위 태그와 함께만 보고하며 일반적인 시험의 통과로 서술하지 않는다.

### 10-4. 실험 설계: 목표·gate·선택지·결정 대기

| 항목 | 내용 |
|---|---|
| 실험 환경 | 목표: 사용자가 CLI에서 기반 지정 → 인물 stream 시간순 투입 → checkpoint 곡선 → 봉인 대상 판정 보고를 끝까지 돌리는 UJ6, UJ0 ~ UJ5 회귀. 선택지: 시간캡슐 기반 확보 방식(공개 모델 사용[기본] / 소형 자체 사전학습 / 중형 자체 사전학습), host 재현 가능 크기 여부. 결정 대기: 확보 방식·구현 위치(D-29), 「PAPER-6 묶음표」 |
| 학습 data | 목표: retrofit 학습은 P5까지의 가중치를 쓰고 대상 stream은 test-time 경험 입력이다. T0 이후의 세계 지식 W(T0..t)는 기반을 재학습하지 않고 지속학습 입력으로 넣는 안을 기본으로 검토한다. 선택지: W(T0..t)의 출처와 입력 tier. 결정 대기: 사료 접근·라이선스, 구성자와 개발자의 역할 분리 |
| test data | 목표: 봉인 주력 대상 묶음과 봉인 stream·probe 은행·rubric·누설 어휘 사전. 선택지: 대상 묶음(추천 묶음과 대안은 docs/17). 결정 대기: 대상 선정과 T0·T1(사용자 결정), 봉인 범위(docs/17 §11.4) |
| 비교 대조 | 같은 기반의 `base`(기억 없음)·`hope`·Transformer 방식 arm(`ctx-full`·`rag`·`agent`·`np0`)·`mel-nostore`, 대조 stream, 입력 tier 셋, 누설 변형, 핵심 입력 제거 |
| 객관 증명 | 사전 명세 PC-1 ~ PC-10, 맹검 2인 이상과 일치도, 구현자와 다른 독립 검토, 새로움 검사, 통계 단위는 대상·구성요소, 봉인 해시. 선택지: 4를 목표로 두 번째 시간캡슐 기반과 두 번째 봉인 묶음을 더할지(D-34). 결정 대기: 공개물의 범위(stream 원문 재배포 금지) |

### 10-5. 선행 연구, 위협, negative-result판, 투고·의존

- **선행 연구와 차별점.** [related-work.md](/home/jimmy/repos/full-continual-learning/research/2026-11-18-blueprint-et-design/related-work.md) §1-8(2026-11-18 조사, 초록 수준)을 따른다. Einstein test 제안·시간캡슐 모델은 [17-einstein-test.md](/home/jimmy/repos/full-continual-learning/docs/17-einstein-test.md)와 그 조사 기록이 소유한다. 제한 지식 모델의 개념 발견(S96), 학습 데이터와 발견 능력의 관계(S97), 개념 재편의 기하 신호(S98), 표현 구성의 병목(S99), 경쟁 설명 집합(S100), AI 과학자 시스템의 발견 주장(Kosmos E07, Co-Scientist E08)이 가깝다. aha 자기보고 신호가 통찰의 증거가 아니라는 분석(S61)에 따라 rubric과 객관 하위 과제로 채점한다. 공통 관측 trajectory와 능동 실험을 같은 정보 비교로 합치지 않는다([2026-11-22-ali-abc-evaluation.md](/home/jimmy/repos/full-continual-learning/research/2026-11-22-ali-abc-evaluation.md) §6).
- **그림·표 계획(뼈대).** Fig 1 UJ6 절차와 봉인 범위, Fig 2 대상별·구성요소별 발견 곡선과 대조 stream·입력 내재 곡선 [자리표시자], Fig 3 입력 tier별 곡선 [자리표시자], Fig 4 핵심 입력 제거와 누설 제거 변형 [자리표시자], Tab 1 판정 PC-1 ~ PC-10의 결과, Tab 2 새로움 검사.
- **위협.** 대상이 적다(통계 단위가 대상·구성요소), 단일 기반, stream 재구성의 불확실성, 사후 편향의 잔존, 인물 사료의 편중, 시간캡슐 모델 자체의 누수. 사료 공백과 저작권.
- **negative-result판.** 영어 제목 No Content-Specific Discovery: A Negative Result for Experience-Conditioned Discovery on Sealed Historical Targets / 한국어 제목 stream 내용에 특이적인 발견은 없었다: 봉인 역사 대상에서의 경험 조건부 발견의 음성 결과. 주장: 대조 stream에서도 같은 곡선이 나오거나 입력 내재 수준을 넘지 못했다면 H-DISCOVER의 (iii) 또는 (ii)를 기각한 것이고 시스템의 이득이 아니라 풍토나 입력 양의 효과로 읽는다.
- **투고 후보(미확정).** ML 학회, 상시 접수 TMLR, 학술지(성격·분량은 확인하지 못한 것이 있어 related-work.md §6의 미확인 항목을 따른다). 제목에 「Einstein」을 쓸지는 D-45.
- **앞 논문에 대한 의존.** PAPER-0b의 절차와 benchmark, PAPER-5의 시간캡슐 기반 retrofit(ET-3 pilot 곡선), PAPER-0 ~ 4의 시험대·Transformer 방식 대조군·세 군 모델.

## 11. docs/14 §7 Ali 공동논문 초안과의 대응표

[14-schema-lifecycle-crud-and-joint-paper.md](/home/jimmy/repos/full-continual-learning/docs/14-schema-lifecycle-crud-and-joint-paper.md) §7은 Ali 공동논문 제안의 흐름 6항목이고 §8은 결정적 실험이다. 그 제안문 초안은 **미발송**이며 이 계획은 그것을 바꾸지도 보내지도 않았다. 아래 대응은 이 계획의 논문이 그 항목을 어디서 다루는지만 보인다. 대응된다고 해서 공동논문 상한이 올라가는 것은 아니다. docs/14의 2026-11-17 OPEN 점검(공통 단위는 가설, 정책 공동학습은 로드맵 밖, retention 추정기는 미검증, MIRAS는 관점 연결 가설로만, 전체 저장 자원 일치는 budget meter에 없음)을 그대로 따른다. 2026-11-22에 사용자가 전한 Ali의 두 질문에 직접 답하는 논문은 PAPER-1이다(§5-5).

| docs/14 §7 항목 | 내용 | 이 계획의 대응(논문·주장) | 해상도와 상한 |
|---|---|---|---|
| 1. 문제 | 간섭·보존 비용·접근 비용을 동시에 해결해야 하는 장기 경험 학습 | PAPER-1의 C1-13(간섭·보존)·C1-12(접근·비용), PAPER-3의 C3-7·C3-9, PAPER-4의 C4-5·C4-8. 무학습 대조의 비용 구조는 PAPER-0의 C0-18 | 등급 3 이하. 이 세 비용의 분리는 설계 후보 |
| 2. 공통 단위 | task별 adapter가 아니라 여러 과제에 재사용할 low-rank schema expert | 단위의 형태는 P1의 schema store v0(context별 low-rank 변화량, 가정(D-51 추천안))로 시작한다(PAPER-1의 C1-14 `mel-nostore`). 재사용·변화량 감소의 조작적 증거는 PAPER-2의 C2-10, 새 용량 할당은 형성 경로(PAPER-3의 C3-8), version 단위는 외부화(PAPER-4의 C4-7)에서 만난다 | docs/14의 점검에 따라 「가설(low-rank expert, schema 후보)」이며 재사용·기능적 역할·학습 효용이 확인되기 전에는 schema라 부르지 않는다 |
| 3a. 선택적 쓰기·용량 할당 | 정책 1 | PAPER-3의 C3-7(선택적 조절)·C3-8(형성), PAPER-1의 C1-15(되묻기 뒤 새 schema, 가정(D-57 추천안)) | 등급 3 이하 |
| 3b. 기능 손실 기반 retention | 정책 2 | PAPER-4의 C4-5·C4-6·C4-8(store의 정리·병합, 내리기 대 지우기), PAPER-1의 C1-13(측정) | 추정기가 미검증이므로 설계 후보. 폐기·삭제 보장 없음. 압축·폐기 정책은 P5 이후 |
| 3c. 문맥 기반 addressing/activation | 정책 3 | PAPER-1의 C1-16(wrong-schema swap), PAPER-3의 C3-6 | 등급 3 이하 |
| 4. 선행연구 접점 | Nested Learning의 다중 학습 수준과 MIRAS의 retention 관점 | PAPER-1의 선행 연구 절(A02, A31) | MIRAS의 retention은 순환 memory 갱신의 gate이며 schema·artifact 단위의 보존 예산이 아니다. 「관점을 연결한다」는 가설로만 쓴다 |
| 5. 공동 연구 질문 | 기존 expert의 수정 가능 조건, 기능 거리와 분화·압축 기준, 정책 공동학습 | 탐색 후보(일정 없음): PAPER-3·PAPER-4의 후속 질문. 정책 공동학습은 로드맵 밖의 장기 질문 | 이 계획에 주장을 두지 않는다 |
| 6. 검증 | task ID 없는 구조 전이·재방문·새 관계, 동일 활성/전체 자원 비교 | PAPER-1의 C1-10·C1-13·C1-16, PAPER-2의 C2-6. 자원 일치는 같은 N·같은 총 C 비교(PAPER-1의 C1-10 ~ C1-12)와 PAPER-3의 판정 비용 포함 total cost | 전체 저장 자원의 일치는 budget meter에 없어 범위를 적는다. 결과는 합성 family·소형 모델 범위 |

docs/14 §8의 결정적 실험은 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §6-1이 이미 기존 phase의 판독으로 배치했다. 이 계획의 논문에서는 다음 자리에 놓인다.

| docs/14 §8 | 이 계획의 자리 | 비고 |
|---|---|---|
| CU(같은 구조·새 개체, 같은 개체·새 구조, 잡음, 독립 정정, ABA) | PAPER-1의 C1-10·C1-13·C1-15(조절·정정·ABA·되묻기 뒤 create), PAPER-2의 C2-6, PAPER-3의 C3-8 | 새 학습과 무관한 조건의 회귀를 함께 잰다 |
| D(같은 저장 예산의 보존 정책 비교) | PAPER-4의 C4-5·C4-6(offload-only 대 eviction), PAPER-3의 C3-9(장기 유지) | 「삭제」는 기능적 망각/보존이며 source 삭제(C0-15의 계약, C1-8의 UJ1 ⑫)와 다르다. 보존 정책 family F22는 제안이며 사용자 결정 전이다 |
| R(oracle 선택·learned gate·random gate·stale index) | PAPER-1의 C1-16(wrong-schema swap과 `mel-oracle`), PAPER-3의 C3-6, PAPER-4의 C4-7의 stale index | 선택 오류 지표(F23)는 승인 전 보조 |
| Joint(전체 파라미터·optimizer·버전·index·replay·학습·통합 계산 합산) | PAPER-2의 C2-7·C2-8(판정·Sleep 비용 포함 총 계산), PAPER-3의 C3-6, PAPER-4의 C4-6(amortized) | docs/13 실험 C와 합침 |
| System ONE(controller 우회 depth × update 품질 곡선, 이후 learned routing) | PAPER-2의 C2-7 ~ C2-9, PAPER-3의 C3-6 | docs/13 실험 E와 같은 실험. docs/14의 「System ONE」은 이 문서에서 Melete 군의 system 1/2 통합 추론이다 |
| 추가 Read 대조군(schema-only 대 원본 근거 확인 가능한 Read) | PAPER-0의 `rag`·`agent`(원본 근거를 찾아 읽는 방식)와 PAPER-1의 C1-10 비교 | PROPOSAL. 외부 agent memory의 검증을 neural schema 학습의 증거로 취급하지 않는다 |

Ali가 관심 있다고 전해진 loop transformer·MoD·MoR·depth attention 축(U-T09)은 docs/14의 제안문 초안에 없다. 이 계획에서는 PAPER-2의 loop·depth 축과 겹치지만 공동논문에 넣을지는 사용자 판단이다(**OPEN**, N-6).

## 12. 「schema로 LLM과 Melete를 함께 설명한다」는 사용자 가설의 논문별 증거 수준

**가설의 원문과 지위.** 사용자의 해법 개념과 가설은 [2026-11-schema-user-verbatim.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-11-schema-user-verbatim.md)의 USER 원문에 있다. 핵심 구절은 「schema라는것을 통해 llm과 우리의 solution 모두 설명하려는 것임. 즉, llm은 여러개의 schema가 간섭된/중첩된 상태이고 우리는 분리된 상태로 학습하는 것임」과 「schema가 분리된, decompostion된 형태로 continual learning을 하게되면 catastropic forgetting 없이 또는 최대한 뒤로 늦추면서 학습이 가능하다」이며 **USER-HYPOTHESIS**다. 과학적 입증이 아니라 사용자의 검증 대상 가설이다. 이 절의 제목은 그 구절의 요약이고, 원문의 「solution」은 이 문서에서 Melete로 읽는다(N-1, 확인 필요). [13-schema-decomposition-and-interference.md](/home/jimmy/repos/full-continual-learning/docs/13-schema-decomposition-and-interference.md) §1의 검토는 핵심을 중첩 제거에서 유해한 변경 간섭의 제어로 고쳤고 post-training 전체를 schema 분리 하나로 설명하는 것은 확정 결론이 아니라 경쟁 가설이라고 적었다. feature와의 연결(BF-B3·B4·E1·G4)은 [16-ideal-blueprint.md](/home/jimmy/repos/full-continual-learning/docs/16-ideal-blueprint.md) §7.2에 있다. 망각은 없앤다고 약속하지 않고 늦추는 데까지만 쓴다.

| 논문 | 다루는 부분 | 증거의 종류 | 최대 증거 수준 | 쓸 수 있는 문구 | 다루지 못하는 것 |
|---|---|---|---|---|---|
| PAPER-0 | 해당 없음(무학습 대조군의 기준선이다. `np0`와 단순한 방식의 차이는 Transformer 방식 사이의 비교이며 이 가설의 시험이 아니다) | — | — | — | — |
| PAPER-0b | 해당 없음(ET 절차는 schema 가설의 시험이 아니다) | — | — | — | — |
| PAPER-1 | 분리 상태와 단일 상태의 얇은 비교(`mel-nostore`·`mel-nostore-cap`·`hope` 대 `mel-full`), 간섭 판독(최초 과제 재평가·ABA·원능력 probe, C1-13), TR-1A의 기존 능력 변화(C1-17), store 단위의 wrong-schema swap(C1-16) | 합성 world의 상대 효과와 store 단위 인과 개입(탐색) | 2(두 안 (a)면 3) | 「이 pilot 범위에서 관측했다」 | docs/13 실험 A·C의 핵심 비교. 공유 파라미터를 순차 갱신하는 arm(`ftall`. TR-1A의 `ft-full`과 같은 연산)과 task별 oracle adapter(`adapters`)는 P1의 arm 표에 없고 P2 추가 제안이다([09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §6-1) |
| PAPER-2 | 중첩·관계 충돌·공유 파라미터 변경의 독립 조작(docs/13 실험 A), 계산 효율(실험 E), 조작적 증거 2종(C2-10) | 인과 분리 실험(공유 표현·선택적 update·분리 표현·oracle gate·학습 gate·무작위 분할) | 3 | 「이 합성 family·이 기반에서 공유 표현·선택적 변경이 보호한다(또는 단순 격리와 같다)」, 「재사용과 변화량 감소가 관찰됐다」 | LLM 사전학습 단계의 중첩, post-training의 효과, 「schema가 형성됐다」 |
| PAPER-3 | 선택·변경 경계를 경험에서 학습한다는 최종 명제(docs/13 §11)의 학습된 판정판, 복귀·조합 전이(B5·B3), 표현 제거·교체 개입(C3-10) | 학습된 판정과 형성의 같은 예산 비교, 선택적 소실 개입 | 3 | 「학습된 경계가 규칙형보다 나았다(또는 아니었다)」. C3-10이 조건을 채우면 「이 범위에서 schema 형성과 일치하는 인과 증거」 | 경계 학습이 LLM의 중첩과 같은 현상이라는 해석 |
| PAPER-4 | artifact 재사용·기능 보존·offload/reload(docs/13 실험 D), 용량·지속학습 일부(실험 C), store의 정리·병합 | 외부화 계약과 세션 간 보존, 긴 horizon의 두 자원 조건 | 3 | 「reload 뒤 판단이 일관되었다」 | 망각을 없앤다는 주장(유한 용량의 한계, docs/13 §7.5), 개별 source 삭제 보장 |
| PAPER-5 | Base와 post-training의 비교(docs/13 실험 B)는 P5 이후이며 docs/09 §6-1의 주의와 충돌해 사용자 결정(N-5). 두 번째 기반과 같은 기반 agent 대조에서 앞 결과의 복제 | 두 기반 복제 | 4 | 「확장한 범위에서도 유지」 | post-training이 schema를 분화했다는 가설(실험 B 없이는 시험하지 않음) |
| PAPER-6 | 해당 없음(ET-4는 H-DISCOVER를 시험하며 schema 가설의 시험이 아니다) | — | — | — | — |

**증거의 사다리.** (1) 무학습 대조군의 기준선(PAPER-0, 이 가설을 시험하지 않음) → (2) 같은 기반의 세 군에서 분리 상태 대 단일 상태의 얇은 비교(PAPER-1, 2 이하) → (3) 소형 기반 안의 인과 분리와 조작적 증거(PAPER-2, 3) → (4) 선택적 소실을 보는 인과 개입(PAPER-3, 3) → (5) 모델 사이의 base 대 post-training(PAPER-5의 실험 B, 결정 대기, 4). 「schema로 LLM과 Melete를 함께 설명한다」는 설명 틀로서의 가설이며 어느 논문에서도 입증으로 쓰지 않는다.

## 13. 가정과 사용자 결정 후보 (번호는 docs/09 §10의 결정 번호)

결정의 정의와 상태는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §10이 소유한다. 아래 표는 이 문서에서 그 결정이 논문에 주는 영향과 선택지의 논문 쪽 읽기만 적고 같은 번호를 다르게 정의하지 않는다. 같은 번호가 두 행에 나오면 같은 결정의 서로 다른 측면이다. 새 결정 후보 D-69 ~ D-72의 행은 docs/09 §10-5에도 있다. D-78 ~ D-85는 docs/09 §10이 정의를 소유하고, 아래에는 논문에 영향이 있는 D-78, D-79, D-83, D-84, D-85의 논문 쪽 읽기만 적었다(2026-12-03). 비용 칸은 새로 생기는 비용의 유무만 쓴다(금액은 「PAPER-k 묶음표」).

### 13-1. 가정의 표 (MD-1202-J)

이 문서는 아직 사용자가 정하지 않은 다섯 결정의 추천안을 가정으로 두고 썼고, 가정에 기대는 주요 자리에 「가정(D-nn 추천안)」을 표시했다(모든 문장에 붙인 것은 아니므로 오른쪽 열에 드는 내용은 표시가 없어도 가정으로 읽는다). 가정이 바뀌면 오른쪽 열의 곳을 다시 쓴다.

| 가정 | 내용 | 이 문서에서 기대는 곳 | 바뀌면 |
|---|---|---|---|
| D-48 (a) | TR-1이 각 phase의 주 판정이고 ET는 TR-1의 판정이 선 뒤에 판정 대상이 된다. 그 전에는 도구 준비와 탐색이다 | §1의 등급·문구 행, §2의 ET 단 열, PAPER-0b의 시점과 필요 등급(§4), C2-11·C3-11·C4-9의 탐색 등급, 한눈에 보기의 표 | (b)이면 ET-0가 판정 대상으로 돌아온다: C0b-2·C0b-3의 필요 등급이 3 시도로 돌아가고 PAPER-0b를 P2 직후로 앞당길 수 있으며 C2-11·C3-11의 필요 등급이 오른다. 이전 판의 PAPER-0 ET-0 주장(C0-10)을 되살릴지는 별도 결정 |
| D-51 (i) | schema는 context별 low-rank 변화량이다 | §5-4의 schema store v0, C1-14의 `mel-nostore`, C4-5의 크기 지표, §11의 2번 행 | (ii)·(iii)이면 단위 정의가 바뀌어 `mel-nostore`의 뜻과 C4-5의 크기 지표(rank와 bytes)가 바뀐다. 주장의 형식은 그대로다 |
| D-52 (a) | TR-1A는 공통 checkpoint 위의 추가 학습 비교부터 한다 | C1-17, §5-4의 학습 data, D-71 | (b)이면 처음부터 학습하는 비교가 PAPER-1에 더해지거나 별도 TR-1A 논문이 된다(D-71) |
| D-53 (a) | e2e 시간은 정보 투입 구간과 과제 구간을 따로 잰다 | C0-18, C1-12, §3-5의 차별점, §5-5 | (b)이면 투입 구간은 보조 장부가 되고 C0-18의 「구간별 순위 대 합 순위」 부분이 서지 않는다. 투입 구간의 호출과 token은 그대로 센다 |
| D-57 (되묻기 뒤 create) | 찾지 못했을 때 되묻기 뒤 사용자의 답이나 추가 경험이 오면 새 schema를 만든다 | C1-15, C3-8, §7-1 | 다른 순서가 정해지면 C1-15의 「되묻기 뒤 재질의 정답률」과 C3-8의 형성 평가가 바뀐다 |

### 13-2. 결정 후보

| ID | 결정 | 선택지 | 추천 | 비용 발생 | 결정자 |
|---|---|---|---|---|---|
| D-38 | 선택 논문 PAPER-0b를 낼지(docs/09 §10 D-38의 앞부분) | (a) P4 직후 별도 논문(시점은 D-69) (b) 내지 않고 PAPER-6에 흡수(이전 판의 「PAPER-0에 흡수」는 ET run이 P0(시험대)에서 빠졌으므로 PAPER-6으로 읽는다) (c) 나중에 결정 | (c)로 두고 P2 종료 재검토에서 ET-0 도구의 상태를 보고 정한다. 계획만 유지한다 | 추가 계산은 「PAPER-0b 묶음표」, 구성자 작업 시간 | 사용자 |
| D-38 | 필요 등급이 phase 또는 ET 단 상한보다 높을 때의 처리(docs/09 §10 D-38의 뒷부분). PAPER-1(§5-7)과 PAPER-0b(§4-5)가 해당한다 | (a) 그 phase에 등급 3 조건을 채우는 작업을 더한다(PAPER-0b는 D-48 (b)) (b) pilot·탐색 문구의 논문으로 낸다 | 둘 다 (b). 점진적 해상도와 현재 상한에 맞고 비용이 늘지 않는다 | (a)는 해당 phase의 공수·계산 증가(「PAPER-1 묶음표」) | 사용자 |
| D-42 | 논문 단위 정책: phase마다 1편을 고정할지 | (a) 고정 (b) 인접 phase를 합본(예: PAPER-1과 PAPER-2) (c) 일부 phase는 기술 보고로 대체 | (a)로 시작하고 phase 종료 재검토에서 조정 | 없음 | 사용자 |
| D-42 | PAPER-0의 범위(docs/09 §10 D-42의 뒷부분). 주장이 7개로 줄어 전제가 약해졌다 | (a) 한 편 (b) 둘로 분리(시험대·계약 / 기준선 곡선과 `np0` 비교) | (a). 계약(C0-15·C0-16)은 부록 성격이고 V0 결과를 본 뒤 분리를 결정 | 없음 | 사용자 |
| D-17 | 등급 2의 「실제 갱신」을 P0에서 「실제 LLM 호출과 실제 외부 기억 쓰기」로 읽을지의 논문 쪽 영향 | (a) 그렇게 읽는다 (b) 거부한다 | docs/09 §10의 추천 (a). (b)이면 PAPER-0의 기준선 주장 C0-17 ~ C0-21의 상한이 1이다(§3-2) | 없음 | 사용자 |
| D-18 | P0 종료 gate에 sealed readout을 넣을지의 논문 쪽 영향 | (a) 넣으면 조건을 채운 기준선 주장이 3 시도 (b) 넣지 않으면 2 | docs/09 §10의 추천 (a) | 노트북의 대량 readout(층 S의 sealed). 기본 계획의 클라우드 비용은 0(「PAPER-0 묶음표」) | 사용자 |
| D-55 | P1의 기반 크기와 같은 기반 agent 비교의 시점의 논문 쪽 영향 | (a) 135M급으로 P1을 돌리면 PAPER-1에는 agent 대비 같은 기반 비교가 없고 C5-6이 그 비교를 맡는다 (b)·(c) 1.7B급 이상이면 PAPER-1의 C1-10에 `agent`가 들어온다 | docs/09 §10의 추천 (a). PAPER-0의 층 S 결과와 기반 선택 spike를 본 뒤 정한다 | (b)·(c)는 PAPER-1의 학습·평가 계산 증가 | 사용자 |
| D-56 | 「정해진 분량의 정보」의 선택이 PAPER-0·PAPER-1의 학습·test data에 미치는 영향 | docs/09 §10의 (a) ~ (d) | docs/18 §12.3의 추천: (a)와 (b)를 같은 생성기의 두 renderer로 두고 주 판정 원천으로, 외부 공개 자료는 복제·참조선 후보 | 외부 자료는 확보·라이선스 확인 공수 | 사용자 |
| D-41 | 사전 등록(manifest hash)의 공개 시점 | (a) 봉인 때 hash만 공개 (b) 제출 때 공개 (c) 결과 공개 후 | (a). 내용은 제출 때. 외부 공개 행위이므로 승인 필요 | 없음 | 사용자 |
| D-41 | preprint 공개 시점(외부 게시) | (a) 투고와 동시 (b) 결과 확정 뒤 (c) 하지 않음 | 사용자 결정. 어느 쪽이든 승인 전에는 게시하지 않는다 | 없음 | 사용자 |
| D-43 | 핵심 주장이 FAIL일 때 negative-result판을 낼지 | (a) 항상 낸다 (b) 핵심 주장 FAIL만 낸다 (c) 내부 기록만 | (b). 투고처는 별도 결정. PAPER-0은 기준선이므로 C0-20의 「단순한 방식으로 충분」 결과도 이 판으로 낼 수 있다 | 작성 시간 | 사용자 |
| D-44 | 논문 공개물의 범위 | (a) 세계 생성기·평가 harness·manifest·원장 요약·stream 목록과 해시 (b) (a)에 retrofit 가중치를 더함 (c) 공개하지 않음 | (a). 사료 원문·비공개 경로 제외. 가중치는 별도 결정. HOPE(Sleep) 재구현 코드는 D-71 | 없음 | 사용자 |
| D-45 | 논문 제목에 「Einstein」을 쓸지와 「통과」 문구 정책 | (a) 쓰지 않는다 (b) 「Einstein-style」 수식어만 (c) 제한 없이 | (b)는 PAPER-0b에만, PAPER-6 제목은 (a). 「통과했다」는 쓰지 않는다 | 없음 | 사용자 |
| D-40 | 투고 준비 정책: 제출 4주 전 선행 연구 재조회 gate | (i) 둔다 (ii) 두지 않는다 | (i) 둔다. 이번 재편의 선행 연구가 대부분 초록·공개 페이지 수준이고 HOPE·Sleep 논문의 판본이 바뀔 수 있다 | 없음 | 사용자 |
| N-6 | Ali 공동논문(docs/14)과 PAPER-3·PAPER-4의 관계: 공저·역할·시점 | (a) PAPER-3·4를 공동논문 후보로 두고 제안문 수정안을 승인한 뒤 사용자가 발송을 판단 (b) 독립 진행 (c) 보류 | (c) 보류. 발송은 사용자 결정이며 이 계획은 발송하지 않았다. loop·MoD·MoR 축(U-T09)을 넣을지도 함께 | 없음 | 사용자 |
| N-5 | 실험 B(Base와 post-training)를 P5와 PAPER-5에 둘지 | (a) P5에 둔다 (b) P5 이후로 미룬다 | (b). 현재 로드맵을 유지. docs/13의 OPEN과 같은 쟁점 | (a)는 post-training 분기·RL의 시도 횟수가 비용이라 견적하지 않음 | 사용자 |
| D-69 | PAPER-0b의 시점과 범위. ET-0·ET-1·ET-3p run이 P0(시험대)에서 빠져 이전 판의 「P0 직후」는 추가 실행 없이는 성립하지 않는다 | (a) P2 직후에 ET-0 benchmark와 절차만 (b) P4 직후에 ET-0·ET-1·ET-3p 전부 (c) PAPER-6과 합본 (d) 내지 않음 (e) 이월 설계의 run(suite S-B·S-C, ET-3p 대상 1개)을 P0 직후에 따로 돌려 먼저 낸다 | (b). 세 단이 모두 갖춰지는 가장 이른 시점이고 가정(D-48 추천안)과 일관된다. (e)는 P0(시험대)의 「Melete에 관한 주장 없음」 범위와 가정에서 벗어난다. D-38과 함께 정한다 | 「PAPER-0b 묶음표」((b)는 추가 계산 없음, (e)는 별도 실행분) | 사용자 |
| D-70 | 논문 제목·초록에서 모델 이름을 Melete로 쓸지 | (a) 일반 서술(schema-based model)을 기본으로 하고 본문 첫머리에서만 프로젝트 이름을 밝힌다 (b) 제목에 Melete를 쓴다 | (a). 「melete」가 통합 모델의 이름인지(N-1)가 확인 대기이고 투고 전에 이름을 정해도 늦지 않다 | 없음 | 사용자 |
| D-71 | HOPE(Sleep) 재구현(공식 구현이 없다)의 공개 단위와 보고 | (a) PAPER-1의 부록에 재현 수준 표만 싣는다 (b) 재구현 코드와 재현 수준 표를 별도 기술 보고로 공개한다 (c) 공개하지 않는다 | (a). 공개는 D-44의 범위와 라이선스 확인 뒤에 정한다. 커뮤니티 재현의 코드는 가져오지 않는다 | (b)는 정리·검토 공수 | 사용자 |
| D-72 | TR-1A(배포 전 학습 비교)의 보고 단위 | (a) PAPER-1의 한 절(C1-17)로 얇게 보고 (b) D-52 (b)를 택해 처음부터 학습하는 비교를 더하면 별도 TR-1A 논문으로 낸다 | (a). 가정(D-52 추천안)과 일관된다 | (b)는 학습 계산 증가(「PAPER-1 묶음표」) | 사용자 |
| D-78 | P0의 참고 층을 구독 agent 제품(층 R)으로 두고 8B 임대 층을 선택으로 내릴지의 논문 쪽 영향. 약관상 위치를 받아들일지 | (a) 구독 로그인으로 소량·직렬·한도 보호 아래 무인 실행: 층 R의 값이 PAPER-0의 참고선(제품·버전·날짜 표지)으로 들어간다 (b) API 키로 실행: 같은 참고선이고 금전 비용이 든다 (c) 층 R을 두지 않는다: PAPER-0은 층 S만 보고하고 제품 참고선 문구와 Fig·Tab의 층 R 항목이 빠진다 | docs/09 §10의 추천 (a). 약관상 위치(명시적 금지도 허용도 찾지 못함)와 참고선의 한계를 한계 절에 그대로 적는다 | (a) 구독 한도, 금전 비용 없음. (b) 금전 비용(미추정) | 사용자 |
| D-79 | P1의 증명 수준(L1을 어느 등급으로 판정할지)의 논문 쪽 영향 | (a) L1을 등급 2 안의 인과 판정으로 (b) 핵심 주장(MP-L1-1, 3, 4)에 주장 단위로 등급 3을 시도 | docs/21 §12.1의 추천 (b). (b)이면 C1-14 가운데 MP-L1-1·3·4에 대응하는 부분만 「한정 확증」 문구를 시도하고 나머지 주장은 상한 2 그대로다(§5-2의 대응표, §5-7). 세 대조는 docs/21 §2.4의 대응을 따른다: 고정 = `mel-randdelta`(내용)·`mel-randjudge`(판정), 무구조 = `mel-nostore-cap`·`mel-nostore`, 항상-갱신 = `mel-alwayswrite`이고 `base`는 「갱신 없음」의 참고다 | (b)는 독립 검토의 사람 시간과 세계·seed가 늘 때의 평가 시간(「PAPER-1 묶음표」) | 사용자 |
| D-83 | 쓰기 증강의 방침의 논문 쪽 영향 | (a) 증강 없이부터 단계식 (b) 규칙 증강을 기본 (c) 증강 없이만 | docs/21 §12.1의 추천 (a). 규칙 증강은 학습자가 생성기의 템플릿 지식을 빌리는 것이라 마지막 단계에서만 넘으면 결과 문구에 상한을 단다. 논문은 어느 증강 단계에서 쓰기가 일반화됐는지를 함께 보고한다 | 없음(spike 안의 계산). (c)는 기반 상향 때 클라우드 | 사용자 |
| D-84 | system 1/2에서 깊이를 줄이는 시점의 논문 쪽 영향 | (a) v0는 어려울수록 계산을 더 쓰는 순서만 보이고 깊이 줄이기는 P2 (b) P1에 얕은 출구 adapter를 학습해 깊이를 실제로 줄이는 시도를 더한다 | docs/21 §12.1의 추천 (a). C1-12는 경우별 계산량을 측정만 하고 「빠른 판단」, 「적응 계산」, 「계산 절감」을 쓰지 않는다. 깊이 줄이기의 주장은 PAPER-2가 맡는다. 어느 쪽이든 P1은 같은 평균 계산의 거꾸로·무작위 배정 대조(`mel-revalloc`·`mel-randalloc`, MP-L1-9)로 배정의 기여를 시험하고, 넘지 못하면 system 1/2를 「구성 확인만」으로 보고한다 | (b)는 출구 학습과 평가의 계산(미추정) | 사용자 |
| D-85 | HOPE(Sleep) 군의 구성의 논문 쪽 영향 | (a) 기본 구성(빠른 low-rank 가지와 Sleep의 증류. NMM과 중간 수준은 선택) (b) NMM을 처음부터 포함 (c) Dreaming까지 | docs/21 §12.1의 추천 (a). 이 구성은 「Hope-Attention형 + Sleep[KS 증류만]」이고 원 논문 HOPE·Sleep의 재현이 아니다(C1-9, §5-6). (b)(c)이면 재현 수준 표와 C1-9의 문장이 달라진다 | (b)는 NMM 학습과 긴 sequence의 메모리, (c)는 SEAL식 RL(미추정) | 사용자 |

## 14. 위험과 한계

| 위험 | 내용 | 대응 |
|---|---|---|
| 계획과 실행의 격차 | 모든 논문의 실험은 NOT RUN이다. 주장은 반증 가능하게 썼지만 실행하면 달라질 수 있다 | 판정 규칙의 확정 시점을 봉인 전으로 고정하고 결과를 본 뒤 고치지 않는다 |
| PAPER-0의 등급 | 기준선 주장의 등급 3 시도는 P0 종료 gate가 sealed readout을 포함하는 결정(D-18)에, 등급 2 자체는 새 읽기(D-17)에 의존한다. 거부되면 PAPER-0의 주장은 2 또는 1로 내려간다 | 결정 전에는 PAPER-0을 pilot 문구로 준비하고 결정 뒤 등급을 확정한다(§3-2) |
| 등급 상한 초과 문구 | 논문 문구가 phase·ET 단 상한을 넘을 수 있다. PAPER-1의 우위·정보 절감·기제 기여 문구가 대표적이다 | 문구 규칙과 보고 생성기의 금지 문구 검사기(P1-T12), 단별 표(docs/17), 두 안(§5-7) |
| HOPE(Sleep)의 재현 수준 | 공식 구현이 없어 이름만 같은 간이 구현을 원본의 재현이라고 부를 위험. 논문 판본(Sleep은 v1·v2와 OpenReview 선공개. HOPE도 NeurIPS 본문판과 arXiv v1이 식 번호와 결과 수치가 다르다, hope-sleep-sources.md B9-1)과 제목이 비슷한 다른 논문(A76)이 혼동을 부른다 | 구성요소별 재현 수준 태그를 모든 결과에 붙이고 설계 차이와 생략된 학습을 적는다. 인용은 저자와 arXiv 번호로 구분한다 |
| 같은 기반에서 되지 않는 Transformer 방식 | 소형 기반에서 `agent` 등이 성립하지 않으면 가장 강한 Transformer 방식과의 같은 기반 비교가 빠진다. 다른 기반의 결과를 같은 기반 대조처럼 읽을 위험 | 해당 없음과 이유를 적고 참고선과 구분한다. agent 방식 대비 주장은 같은 기반 비교가 가능한 phase(D-55)까지 미룬다 |
| 선행 연구의 변동과 확인 수준 | 2026-06 이후 심사 전 preprint가 많고 이번 재편의 조사는 대부분 초록·공개 페이지 수준이다 | 제출 4주 전 재조회 gate(D-40). 「없다」가 아니라 「읽은 범위에서 찾지 못했다」로만 쓴다 |
| 앞 논문 결과에 대한 의존 | PAPER-1 이후는 P0(시험대)의 Transformer 방식 arm이 그 기반에서 되는지에 의존한다 | 성립하지 않은 arm은 「해당 없음」으로 기록하고 성립한 arm만 같은 기반 대조로 쓴다 |
| negative 결과가 많을 수 있음 | 이전 연구에서 단순 대조가 강했다(ARCHIVE). 기준선 곡선에서 `np0`가 단순한 방식과 같을 수 있다 | 각 논문에 negative-result판을 준비했고 FAIL을 소급 PASS로 바꾸지 않는다. 뒤 phase는 이긴 arm과 비교한다 |
| 논문 수와 비용 | 논문이 여덟 편(PAPER-0b 포함)이다. PAPER-1은 학습·평가가 가장 크다 | 「PAPER-k 묶음표」에서 논문별 비용을 보고 PAPER-0b·PAPER-5·PAPER-6은 결정 후 단계적으로 진행 |
| 산출물 재사용의 중복 | 정보 원천·arm·harness를 여러 논문이 공유한다. PAPER-1이 PAPER-0의 같은 기반 기준선을 다시 돌려 싣는다 | 공유 산출물을 인용하고 새 결과만 주장한다. 같은 결과를 두 논문에 나눠 쓰지 않는다 |
| 번호 규칙의 혼동 | 주장 번호가 이전 판 번호 뒤를 이어 C1-8처럼 시작하고, 번호를 유지한 주장(C0b-1 ~ C0b-7, C6-1 ~ C6-4)이 섞여 있다 | §1의 번호 규칙과 §15의 대응표. docs/19 밖에서는 C6-1 ~ C6-4만 쓰인다 |
| 공개 안전성 | stream 원문·비공개 경로·계정 정보가 논문 공개물에 섞일 수 있다 | D-44의 공개 범위, 사료 원문 재배포 금지 |

## 15. 이전 판과의 대응: 2026-11-18판 주장 50개의 행방

이전 판의 주장 50개(C0-1 ~ C6-4)가 이번 판의 어디로 갔는지 적는다. 처리는 다섯이다. **유지**(번호와 뜻이 그대로이거나 번호만 이어 붙임), **뜻이 바뀜**(대조·시스템·phase가 바뀜), **P1 이후로 이동**(P0(시험대)의 범위에서 빠져 뒤 phase의 주장이 됨), **이월**(설계가 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §11로 갔고 이번 판에는 주장이 없음), **합침**. 같은 번호로 다른 뜻을 주지 않으므로 이전 판의 C0-1 ~ C0-14와 C1-1 ~ C5-4의 번호는 이번 판에 없다. 뜻이 같은 PAPER-0b(C0b-1 ~ C0b-7)와 PAPER-6(C6-1 ~ C6-4)의 번호만 그대로 쓴다. 이전 판 본문은 [19-paper-plan.md (d8f5ccd)](https://github.com/jimmylegendary/full-continual-learning/blob/d8f5ccd26804f7bdebb8077f531d19a3c36cc21b/docs/19-paper-plan.md)에 있다.

**이번 판의 번호 범위.** PAPER-0 C0-15 ~ C0-21, PAPER-0b C0b-1 ~ C0b-7(유지), PAPER-1 C1-8 ~ C1-17, PAPER-2 C2-6 ~ C2-11, PAPER-3 C3-6 ~ C3-11, PAPER-4 C4-5 ~ C4-9, PAPER-5 C5-5 ~ C5-8, PAPER-6 C6-1 ~ C6-4(유지). 모두 49개다.

| 이전 번호 | 이전 판의 주장(한 줄) | 처리 | 이번 판의 자리 |
|---|---|---|---|
| C0-1 | 구조는 같고 표면이 다른 새 사례에서 NP schema arm이 사례·검색 기억보다 높고 lure의 negative transfer가 낮다 | P1 이후로 이동(뜻이 바뀜) | C1-10(과제 달성), C1-16(B Schema). P0(시험대)의 `transfer` 과제는 C0-19에서 기술만 한다 |
| C0-2 | 분해된 기억이 충돌 조건 B 뒤 조건 A 질의를 평면 기억보다 덜 잃는다(ABA) | P1 이후로 이동 | C1-13, C3-9 |
| C0-3 | context gating과 wrong-schema swap의 인과 개입 | P1 이후로 이동 | C1-16, C3-6, C3-10 |
| C0-4 | 생명주기 판정(update·branch·create·hold)이 create 없음·항상 create보다 낫다 | P1 이후로 이동 | C3-8(형성, N-4) |
| C0-5 | version 되돌리기와 source 삭제 계약, 보존 예산 아래 eviction | 계약은 유지(넓힘), eviction은 P1 이후로 이동 | 삭제 계약은 C0-15(V0-22), eviction은 C4-5 |
| C0-6 | 익숙함 기반 경로 선택으로 같은 품질의 호출·token이 줄어든다(H-COMPUTE의 NP판) | P1 이후로 이동 | C2-8 |
| C0-7 | 적은 사례의 성급한 일반화와 수정(H-SAMPLE의 NP판) | P1 이후로 이동 | C1-11(목표 품질까지의 정보) |
| C0-8 | 관심·수준 admission이 정확도 저하와 저장 증가를 줄인다 | P1 이후로 이동 | C3-7(선택적 조절) |
| C0-9 | Sleep-NP를 한 상태가 경험만 한 상태보다 낫다 | 이월(docs/18 §11.5) | C1-14의 `hope-nosleep`·`mel-nosleep` 절제, C4-6 |
| C0-10 | 긴장 원장과 재조합이 ET-0 발견 수준을 높인다 | 이월(docs/18 §11.1) | C0b-2·C0b-3, C2-11(탐색) |
| C0-11 | function·task vector를 schema artifact로 저장·재적재·합성한다(NP-1) | 이월(docs/18 §11.6). 새 주장 없음 | 선택 arm `np1`만 남음 |
| C0-12 | 생성물 격리 계약과 틀린 추상화의 고착·회복 | 계약은 유지, 효용은 P1 이후로 이동 | 계약은 C0-15(V0-24). 고착·drift는 PAPER-3의 위협(§7-5)과 B Schema |
| C0-13 | (선택) frozen LLM 내부 schema 중첩의 무학습 관찰(suite S-D) | 이월(docs/18 §11.3, phase 배정은 OPEN). 새 주장 없음 | — |
| C0-14 | 공개 시간캡슐 모델 위 ET-3p의 절차 완주 | 이월(docs/18 §11.4) | C0b-7, C4-9 |
| C0b-1 | ET 절차가 ET-0·ET-1·ET-3p에서 끝까지 돈다 | 유지. ET-3p의 시스템은 `np0` arm | C0b-1 |
| C0b-2 | (민감도) 곡선이 강도를 아는 기준 시스템을 가른다 | 유지. 기준 시스템의 arm 이름이 바뀌었고 필요 등급이 3 시도에서 2(탐색)로 내려갔다 | C0b-2 |
| C0b-3 | (stream 특이성 검출력) 대조 stream에서 시스템 곡선이 낮다 | 유지. 필요 등급이 3 시도에서 2(탐색)로 내려갔다 | C0b-3 |
| C0b-4 | (채점 신뢰도) 입력 내재 수준으로 되풀이와 초월을 가르고 채점자 일치도가 하한 이상 | 유지(`summ`가 `ctx-compact`로) | C0b-4 |
| C0b-5 | (누수·오염 감사 민감도) 주입한 누설을 네 층의 감사가 검출 | 유지 | C0b-5 |
| C0b-6 | (재분장 보존성) 구조 구성요소를 보존하고 오염 probe가 임계 이하 | 유지 | C0b-6 |
| C0b-7 | ET-3p 단일 run이 계약을 통과(발견 주장 없음) | 유지. 시스템이 `np0` arm | C0b-7 |
| C1-1 | `full`이 fixed·flat·always·base보다 새 개체·표면 전이가 높다 | 뜻이 바뀜(대조가 같은 기반의 세 군과 Transformer 방식으로) | C1-10, C1-14 |
| C1-2 | 반례·정정 뒤 최초 과제 재평가와 ABA 손실이 작다 | 유지(arm 이름이 바뀜) | C1-13 |
| C1-3 | `full`이 P0의 NP arm보다 낫다(이전 판의 MD-1118-D) | 뜻이 바뀜. 비모수 기억은 Transformer 방식 대조군의 `np0`이고 비교 대상은 같은 기반의 Transformer 방식 전체와 `hope`다 | C1-10 |
| C1-4 | wrong-schema state swap이 같은 크기의 무관 swap보다 전이를 더 지운다 | 유지(store 단위 교체가 됨) | C1-16 |
| C1-5 | UJ1의 10단계가 `full`과 대조 6 arm 모두에서 끝까지 돈다 | 뜻이 바뀜(UJ1의 13단계, 세 군) | C1-8 |
| C1-6 | retrofit이 함수를 보존한다 | 유지(대상이 HOPE 기제와 Sleep) | C1-9 |
| C1-7 | (탐색) 규칙형 controller v0의 경로 분포와 계산량 | 뜻이 바뀜(controller v0가 context switch v0와 system 1/2 v0로 나뉨) | C1-12(경우별 계산량 측정), C1-15(되묻기) |
| C2-1 | P1의 핵심 대조 우위가 구조 family 3종의 fresh cohort에서 유지(첫 한정 확증) | 유지(대조 arm 이름이 바뀜) | C2-6 |
| C2-2 | 경험 전후에 같은 정확도에 필요한 depth와 총 계산이 줄어든다 | 유지(Sleep 후 곡선을 더함) | C2-7 |
| C2-3 | 깊이 × schema 상호작용 | 유지 | C2-9 |
| C2-4 | 조작적 증거 2종(subspace 재사용, 변화량 감소) | 유지(B4 부적합 감지를 더함) | C2-10 |
| C2-5 | ET-0 깊이 곡선과 ET-1 재분장 | 뜻이 바뀜(ET-0는 탐색 2. ET-1은 PAPER-3으로) | C2-11, C3-11 |
| C3-1 | 학습된 controller가 고정 depth·novelty-only·learned early exit·random gate보다 같은 품질에서 총 호출·계산이 적다 | 뜻이 바뀜(controller가 학습된 context switch로) | C3-6 |
| C3-2 | fit·친숙도와 결합한 선택적 write gate가 항상-쓰기·surprise-only보다 낫다 | 유지(「선택적 조절」로 이름이 바뀜) | C3-7 |
| C3-3 | schema formation(분기·create)이 덮어쓰기·보류보다 보존과 새 구조 학습을 높인다 | 뜻이 바뀜(형성 경로는 되묻기 뒤 새 schema, D-57) | C3-8 |
| C3-4 | 학습된 controller가 P1의 규칙형 v0와 P0의 NP controller보다 낫다 | 합침 | C3-6 |
| C3-5 | 재분장 사례(ET-1)와 ET-2에서 학습 controller + schema formation이 낫다 | 뜻이 바뀜(탐색 2) | C3-11 |
| C4-1 | SES가 SE보다 적은 관측·계산이고 replay-only·teacher 대조를 이긴다 | 유지(store 정리·병합을 더함) | C4-6 |
| C4-2 | 외부화의 계약(일관성·revision 거부)과 효용 | 유지 | C4-7 |
| C4-3 | Sleep 뒤 세션 간 보존(savings·ABA·zero-shot) | 유지 | C4-8 |
| C4-4 | ET-1 잠복 효과, ET-2, ET-3 pilot 대상 탐색 | 뜻이 바뀜(탐색 2 이하, ET-3p는 1) | C4-9 |
| C5-1 | 두 번째 base와 자연어 혼합 도메인에서 핵심 우위가 유지 | 유지 | C5-5 |
| C5-2 | 각 base에서 학습 모듈이 같은 base·예산의 NP arm보다 낫다 | 뜻이 바뀜(같은 기반의 Transformer 방식, `agent` 포함) | C5-6 |
| C5-3 | 실제 consumer·제한 운용(관측한 coverage 안) | 유지 | C5-7 |
| C5-4 | 시간캡슐 기반 retrofit의 ET-3 pilot 곡선(상한 2) | 유지 | C5-8 |
| C6-1 | 봉인 주력 대상에서 사전 명세 판정 PC-1 ~ PC-10을 통과 | 유지(번호·뜻) | C6-1 |
| C6-2 | 대조 stream에서는 같은 곡선이 나오지 않는다 | 유지 | C6-2 |
| C6-3 | 최초 발견 시점이 대조 arm보다 이르고 최고 수준·곡선 아래 면적이 높으며 입력 내재 수준을 넘는다 | 유지(대조 arm 이름만 새 이름으로) | C6-3 |
| C6-4 | 누설 제거 변형에서도 성립하고 오발견율과 새로움 검사를 통과 | 유지(번호·뜻) | C6-4 |

**이전 판에 대응이 없는 새 주장.** C0-16(host 재현, Product), C0-17 ~ C0-21(분량·비용 구조·과제 종류·`np0` 대 단순한 방식·모델 층의 기준선. 이전 판의 V0가 아니라 docs/18의 V0-25 ~ V0-29에서 왔다), C1-11(목표 품질까지 필요한 정보 N*·C*), C1-12(비용 구조와 손익 교차), C1-15(되묻기), C1-17(TR-1A 얇게), C2-8(경우별 계산 배분), C3-9와 C3-10(장기 유지와 인과 개입), C4-5(긴 horizon의 store 증가와 적재 지연).

**2026-11-18판 번호를 가리키는 다른 문서.** docs/19 밖에서 이전 판의 번호를 쓰는 곳은 docs/09 §5 P6의 종료 gate(C6-1 ~ C6-4)뿐이며 뜻이 그대로다. 이전 판 연구 기록(research/2026-11-18-blueprint-et-design.md 등)의 「C0-1 ~ C6-4」는 그 판의 번호다.

---

**조사 기록:** 이전 판(2026-11-18)의 색인(정의 위치와 초안의 가칭), 새 참고문헌, 조사 출처는 [doc19-appendices.md](/home/jimmy/repos/full-continual-learning/research/2026-11-18-blueprint-et-design/doc19-appendices.md)에 있고 그 판의 작업 방법, 설계 결정, 사용자 결정 대기, NOT RUN 선언은 [2026-11-18-blueprint-et-design.md](/home/jimmy/repos/full-continual-learning/research/2026-11-18-blueprint-et-design.md)에 있다. 이번 개정의 조사(TR-1B·TR-1A의 선행 사례, HOPE·Sleep의 재현 재료, 정보 D의 외부 후보)는 [materials.md](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/materials.md)와 [catalog.tsv](/home/jimmy/repos/full-continual-learning/references/catalog.tsv)의 A76 ~ A88, S171 ~ S209에 있다.

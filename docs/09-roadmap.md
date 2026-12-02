# 09. 단계별 MVP: 처음부터 전체 여정을 돌리고 해상도를 높이는 로드맵

**상태 라벨:** 이 로드맵 전체는 **PROPOSAL**이다(2026-12-02 개정). 사용자가 정한 것(**USER**)은 §1.1의 제약과 §10의 결정 D-49·D-50·D-54에 날짜와 함께 따로 적었다. 「가정(D-nn 추천안)」이라고 표시한 문장은 아직 사용자가 정하지 않은 결정의 추천안을 가정으로 두고 쓴 것이다(§10-2의 가정 표). phase 경계, 작업 단위, arm 이름, seed 수, 예산, 기반 모델, 통계 방법은 사용자가 승인한 값이 아니다. 구현·학습·실험은 **NOT RUN**이다. 문헌 주장(**LITERATURE**)과 과거 기록(**ARCHIVE**)은 이번 개정에서 새로 실행하거나 재검증한 것이 아니다. 금액과 GPU-시간은 이 문서가 따로 추정하지 않는다. §10에 있는 값은 [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md)에서 옮긴 요약이다. 마지막 개정: 2026-12-02.

## 무엇을, 왜 바꿨나 (2026-12-02)

- **왜.** 사용자가 2026-12-02에 Melete의 「변할 수 없는 핵심」을 밝혔고(CORE-1~6, 정리는 [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §2, 원문은 [2026-12-02-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-02-discussion.md)), 같은 날 세 가지를 정했다. 로드맵을 핵심에 맞춰 다시 쓴다(D-54). 무학습 단계 P0는 추론 시점 비교(TR-1B)의 시험대와 Transformer 방식 대조군을 완성하는 단계다(D-49). 「HOPE에서 시작」은 pretrained 소형 모델에 HOPE의 기제와 Sleep을 얹는 것을 주 경로로 한다(D-50). 이전 판은 이 셋과 어긋났다. 무학습 단계가 「모든 feature의 비모수 대역」이었고, 첫 학습 단계(P1)에 Sleep과 schema store가 없었으며(Sleep·외부화는 P4), 주 판정 시험이 합성 조건부 판단 세계(suite S-A)와 ET-0를 나란히 둔 것이었다.
- **무엇을.** (1) 모델을 세 군의 사다리로 둔다: Transformer → HOPE(Sleep) → Melete. 각 군은 다음 군의 대조군이다(§1.4). (2) P0를 **P0(시험대)**로 다시 정의했다. 학습이 없고, 실제 frozen LLM으로 TR-1B를 실제 CLI에서 끝까지 돌며, Transformer 방식 대조군(그대로 다 쓰기, compaction, 검색, agent, 비모수 schema 기억)의 기준선 곡선을 만든다(§5 P0(시험대)). (3) P1을 **Melete MVP**로 다시 정의했다. 소형 pretrained 모델에 HOPE의 기제와 Sleep을 얹은 HOPE(Sleep) 군과, 그 위에 세 기제(schema store, context switch, system 1/2 통합 추론) v0를 얹은 Melete 군이 같은 CLI와 같은 시험대에서 돈다(§5 P1). (4) P2~P4는 기제 하나씩의 해상도를 올린다(P2 system 1/2, P3 context switch, P4 schema store). 어느 phase도 기제 하나만 가진 제품이 아니다. (5) 각 phase의 주 판정 시험은 TR-1(정해진 분량의 정보로 학습 한계의 확장을 잰다)이고, B Schema(2026-11-22 기록 §5)는 이득의 원인이 schema인지 가르며, TR-2(ET 사다리)는 TR-1의 판정이 선 뒤에 판정 대상이 된다. 가정(D-48 추천안). (6) 비교의 규칙을 바꿨다(§1.3). 비모수 schema 기억은 제품의 대역이 아니라 대조군이고, 「모든 phase에 모든 feature가 NP 대역 또는 학습 모듈로 있다」는 2026-11-18의 원칙(MD-1118-O)은 없앴다. (7) 용어: 동화(assimilation)는 찾은 schema를 그대로 쓰는 것, 조절(accommodation)은 찾은 schema의 online update, 형성(schema formation)은 찾지 못했을 때의 경로다. 「accommodation」을 분기·create의 뜻으로 쓰지 않는다. (8) §10의 결정 표에 상태 열을 더하고 D-55·D-56·D-57을 만들었다. (9) 금액은 달러 기호 대신 「USD」로 쓴다(달러 기호 한 쌍 사이의 글을 수식으로 그리는 markdown 뷰어에서 문장과 표가 깨지기 때문이다. MD-1202-N).
- **경위 (이전 머리 상자들의 요약).** 2026-11-12 본문은 점진적 해상도 규칙(B17)에 맞춰 옛 P0–P6를 다섯 phase(P1–P5)로 재구성했고 옛 P0(연구 계약)를 P1 앞쪽 작업(P1-T01~T03)으로 흡수했다. 2026-11-18 보충은 사용자 요청(「모델 학습없이 non parameter 기반의 무언가로 POC검증을 먼저 해보자」)에 따라 앞에 P0(NP)(무학습 비모수 POC, System ONE-NP)와 뒤에 P6(ET)(역사 아인슈타인 테스트 최종)를 더해 7개 phase로 만들었고, 기존 본문 위에 「2026-11-18 개정」 주석과 보충 표를 겹쳐 썼다. 2026-12-02 주석은 핵심 재진술의 용어(조절과 형성)와 시험의 순서를 읽는 법을 적고 결정 D-48~D-54를 더했다. 이번 개정은 세 층을 하나의 본문으로 다시 썼다. 이전 판(커밋 d8f5ccd의 고정 주소): [09-roadmap.md](https://github.com/jimmylegendary/full-continual-learning/blob/d8f5ccd26804f7bdebb8077f531d19a3c36cc21b/docs/09-roadmap.md).
- **이전 판의 문장을 겹쳐 남기지 않았다.** 대신 이전 판과의 대응은 §9의 「2026-11-18판 → 2026-12-02판」 표, §5 P1의 arm 대응표와 작업 번호표, §4의 행 이름 대응표, 변경 기록(§11)에 있다.

| 이번 개정에서 | 무엇 |
|---|---|
| 그대로 옮겨 온 것 | 점진적 해상도 원칙(§1.4의 여섯 가지), 뼈대의 경계(프로세스 경계, session 프로토콜, state store, 분리된 evaluator, 증거 원장, §2), 등급의 정의와 문구 규칙(§3), 진입 규칙과 분기표(§7), 지속 자산(§8), 옛 계획 대응표(§9), 결정 행 D-01~D-54(§10), 재검토 규칙(§11), P1 작업 번호 T01~T16 |
| 뜻을 바꾼 것 | P0(NP) → P0(시험대), P1의 구성(HOPE(Sleep)과 세 기제 v0), P2~P4의 주제(기제별 해상도), 규칙형 controller v0 → context switch v0와 system 1/2 v0, `--model` → `--base`, 대조 arm의 이름(§5 P1의 대응표), UJ0과 UJ1의 단계 |
| 없앤 것 | 「모든 feature의 NP 대역」과 대역 교체 원칙(MD-1118-O), P0(NP)의 범위에 있던 Sleep-NP·발견 run(ET-0)·ET-3p run·suite S-B·S-C·S-D(설계는 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §11의 이월 설계로 옮겨 간다), 「P1은 MVP」를 P0(NP)로 옮겨 읽던 해석 |

## 한눈에 보기

**세 군 (PROPOSAL, MD-1202-A).** Transformer(기반) → HOPE(Sleep)(기반에 자기 수정 기억, 갱신 빈도가 다른 CMS level, Sleep을 얹은 것) → Melete(그 위에 schema store, context switch, system 1/2 통합 추론을 얹은 것). 각 군은 다음 군의 대조군이다. CLI에서는 `--group transformer|hope|melete`로 군을, `--base <모델 id>`로 기반 checkpoint를, `--arm`으로 군 안의 방식이나 절제를 고른다(이름은 가칭).

**시험 (PROPOSAL).** TR-1(쉬운 시험, CORE-3a)이 각 phase의 주 판정이다. TR-1B는 추론 시점 비교(정해진 정보 D를 시간순으로 주고 마지막에 과제 Q), TR-1A는 배포 전 학습 비교다. B Schema(B0~B5)는 TR-1의 이득이 schema에서 왔는지 가른다. TR-2(inductive bias 시험, 설계는 [17-einstein-test.md](/home/jimmy/repos/full-continual-learning/docs/17-einstein-test.md)의 ET 사다리)는 TR-1의 판정이 선 뒤에 판정 대상이 된다. 가정(D-48 추천안).

| phase | 한 줄 | 최대 등급 |
|---|---|---|
| P0(시험대) | 무학습 시험대와 Transformer 방식 대조군(TR-1B의 기준선 곡선). 실제 frozen LLM, 실제 CLI | 계약 1, 기준선 2 (조건을 채운 주장만 3 시도) |
| P1 | Melete MVP: HOPE(Sleep) 군과 Melete 군(세 기제 v0)이 같은 CLI·같은 시험대에서 돈다 | 2 |
| P2 | system 1/2의 해상도(loop·depth, 경우별 계산 배분) | 3 |
| P3 | context switch의 해상도(학습된 판정, 선택적 조절, 형성과 되묻기) | 3 |
| P4 | schema store의 해상도(규모, DRAM offload, Sleep 정리, 세션 간, 외부화) | 3 |
| P5 | 규모(같은 기반 agent 대조가 되는 기반, 시간캡슐 기반, 실제 consumer) | 4 (운용 5) |
| P6(ET) | 시간캡슐 기반 위 Melete의 역사 아인슈타인 테스트(ET-4) | 3 (4는 OPEN) |

주 판정 시험과 탐색의 배정은 §1.4의 phase 표에 있다. phase별 시험 배정과 이름은 PROPOSAL이다(MD-1202-E). 「P0(시험대)」, 「P6(ET)」는 2026-11-18판의 「P0(NP)」와 구분하려는 이름이다. 2026-11-12판의 주제 순서(P2 깊이, P3 controller, P4 Sleep·외부화, P5 확대)는 유지했다. 달라진 것은 세 기제와 Sleep이 모두 P1에 가장 얇게 들어가고, 뒤 phase가 기제 하나씩의 해상도를 올린다는 점이다.

**읽는 순서.** 먼저 위 표, §1.4, §4(Capability × phase 표), §5의 P1을 본다. 가정과 결정은 §10-2와 §10-3에 있다. 나머지 절은 근거와 규칙이다.

## 1. 원칙과 FCL 적용

### 1.1 사용자 제약과 이 로드맵의 반영

**USER:** 아래 왼쪽 두 열은 사용자가 한 말에서 로드맵에 직접 영향을 주는 제약이다. 오른쪽 열은 **PROPOSAL**, 곧 우리가 그 제약을 반영한 방식이다. B-번호는 Melete 시기 사용자 피드백(2026-09-27~10-21)과 설계 감사 요청(2026-11-11~12)의 항목 ID이고, U-T 번호는 [user-statements.md](/home/jimmy/repos/full-continual-learning/sources/user-statements.md)의 ID다. CORE-n은 [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §2의 항목 번호다(번호는 정리자가 붙였고 내용은 USER).

| ID (날짜) | 사용자가 정한 것 | 이 로드맵의 반영 위치 |
|---|---|---|
| U-T02 | objectives, 숫자로 환산되는 verification(benchmark 포함), negative feedback과 evolution, operation policy를 확정하고, 가장 간단히 시작해 점점 고도화한다 | P0(시험대)가 대조군의 기준선을, P1이 Melete의 가장 얇은 전체 여정을 만든다(§5). 사전 명세 manifest와 등급(§3), negative feedback 분기(§7), operation = 증거 원장·권한 분리(§2) |
| U-T06 | phase를 나눠 단계별 MVP 계획·구현을 하고 self-evolving 작업 방식을 그대로 적용한다 | §5 phase별 MVP, §4 self-evolution 행(P1 수동 → P2 v1 → P3 이후는 승인된 범위만) |
| U-T07 | 기존 모델의 seq layer는 Titan-Llama로, FFN은 CMS로 점진 교체하고, 이후 schema를 외부로 offload·versioning·retrieval하며, 입력 문맥의 schema 판단 구조를 넣는다 | §4의 HOPE 기제 행(P1 일부 layer → P5 확대), schema store 행(P1 store v0의 내리기·올리기 → P4 규모·외부화 → P5 retrieval), context switch 행(P1 규칙형 세 경우 판정 → P3 학습된 판정). 「이 과정에서 입력 문맥에 대한 schema판단 mlp나 구조를 넣어서」는 P1의 context switch v0로 반영(D-14) |
| B02 (10-05) | 제한 없는 이상적 청사진의 메커니즘을 정하고, 가장 빨리 검증할 핵심 가치를 찾고, 단계별로 가치를 더하는 phase로 만든다 | P1이 핵심 가치(같은 정보에서 세 군의 차이, TR-1B)부터 재고 뒤 phase는 같은 제품에 깊이·넓이를 더한다 |
| B05 (10-06) | 구성요소와 구현 방법을 phase로 묶되, 완성된 형태로 test 가능한 것끼리 묶는다 | phase = 여정 전체 × 해상도. 세 기제와 Sleep이 P1에 모두 얇게 있고 뒤 phase가 하나씩 깊어진다. 계층·부품 단위 phase 금지(§1.4) |
| B07 (10-07) | 매 단계 self feedback: 의도한 방향인지, 의도대로 구현됐는지, 단계 기준을 충족하는지. pass면 다음, fail이면 개선, 권한·필수 인프라 문제로 막히면 멈추고 보고 | §11 |
| B11 (10-11) | 학습 방법 검증이 가장 중요하다. 조합들이 검증됐는가, 수준은? | §3의 등급이 곧 「검증 수준」이고 §4의 셀마다 도달 가능한 등급을 적었다. HOPE(Sleep)의 재현 수준을 결과마다 밝힌다(P1-T17) |
| B12 (10-11) | 가설·검증 workflow로 진행하고, 실제 쓰는 codex·prime agent에 연동해 continual learning을 의도대로 쓰는 단계까지 간다 | 매 phase의 봉인 manifest = 가설·검증 계약(§2), 외부 agent 연결은 P5 |
| B13 (10-11) | 「벌써 agent에 연결해?」 — 이른 agent 연결에 대한 비판 | 연결은 P5이며 진입 조건은 TR-1 핵심 대조의 등급 3 PASS(§7). P1~P4에서는 모델 자체가 실제 LLM이다(§1.3). P0(시험대)의 `agent` arm은 연결이 아니라 Transformer 방식의 대조군이다 |
| B14 (10-12) | agent 연결 구조·interface에 치우쳤다, neural이 가장 중요하다, 학습 방법 조합을 검토할 dataset·testcase가 필요하다, H1–H5는 틀렸다고 확인되기 전까지 유지하는 basis다 | dataset·testcase = P0(시험대)의 정보 D와 과제 Q(D-56)와 P1-T06 세계 생성기(dev/sealed 분리). H1–H5는 통합 모델의 메커니즘으로 재정의돼 계승된다: familiarity 기반 빠른 처리는 P1 동화 경로(context switch v0)부터, hit 경로 강화는 P3(학습된 판정), turn별 surprise → 학습 → 최초 query 재구성 → 재개는 P1(조절·되묻기·재평가·복원)과 P3 |
| B16 (10-13) | 진짜 목표는 Experience → Latent Conditional Judgment → Revisable Decision이며 결과 예측이 아니다. 조건부 판단 benchmark부터 | P1의 질의는 「조건이 주어졌을 때의 판단」과 「정정 뒤의 재선택」이다(P1-T02·T06). TR-1B의 과제 Q에 「나중 정보가 앞 정보를 고친 경우」가 있다 |
| B17 (10-21) | 점진적 해상도(전역 규칙): 매 phase 종료 = 실제로 쓸 수 있는 전체 제품, P1 = MVP(walking skeleton), 정직한 상한 | 이 문서 전체. P0(시험대)와 P6(ET)도 실제 CLI·실제 의존성으로 끝까지 도는 제품이다(§1.4, §11의 자체 점검표) |
| B19 (11-11) | 논문 원문 검토를 생각의 시작점으로 삼는다 | [2026-11-11-sbl-fulltext-review.md](/home/jimmy/repos/full-continual-learning/research/2026-11-11-sbl-fulltext-review.md) §4.1(같은 예산의 고정·무구조·항상-갱신 대조)·§4.4(망각·표면/구조·계산량 미측정)·§5(DQ1–DQ8, 고정 깊이 곡선이 먼저)가 P1의 절제 arm·평가와 P2의 순서가 됐다 |
| B20 (11-12) | 설계에 집중하고, 준 피드백이 반영됐는지 확인하고, 시각화 백서를 만든다 | 이 표 |
| U-T12 (11-16 기록; 발화일 미확인) | 지속학습의 목적을 「무한한 시간동안 경험하는것을 재앙적 망각 없이 학습」으로 두고, 생각할 점을 CRUD에 빗대 간섭 없는 새 지식 학습(Update), 무한히 증가하는 지식에서 망각의 비용(Delete), 현재 문맥에 쓸 지식 가져오기(Read)로 나눈다. 해법은 「Schemal based learning의 조절」로 「기존 지식(low rank expert)에 대한 in place update」를 하고 「적합한 schema를 못찾으면 create」로 새 low rank expert를 만드는 것이며, 목적은 Ali에게 joint paper 상세를 제안하는 것이다([2026-11-16-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-11-16-discussion.md)의 사용자 원문) | §4-1 CRUD 대응: Read = 동화(P1), Update = 조절(P1), Create = 형성(P1은 되묻기 뒤 create, 가정(D-57 추천안). P3에서 학습된 판정), Delete/Retain은 측정이 P1부터이고 정책은 P4부터. 공동논문은 로드맵 밖이며 주장 상한은 §3 등급을 따른다 |
| U-T14 (11-17) | 오늘 날짜 기준으로 다시 검토하고 저장소에 반영하며, host의 runcrate 사용환경에서 melete를 만들고 학습할 때 「너무 과도한 사양이 아닌, 그렇다고 minimum으로 품질이나 효율을 떨어트리지 않으면서」 쓰는 방법을 계획한다 | [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md)(횡단 문서, 별도 phase 아님)와 §10-1의 자원 표. 「계획해봐」는 비용 승인이 아니다 |
| U-T15 (11-18) | 이상 청사진, 「모델 학습없이 non parameter 기반의 무언가로 POC검증을 먼저 해보자 … 그뒤 단계별 구현」, 단계별 구현과 논문, runcrate 실험 계획, 아인슈타인 테스트 설계([2026-11-18-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-11-18-discussion.md)) | 무학습 단계를 phase로 둔다(P0. 역할은 D-49로 P0(시험대)가 됐다). 최종 phase P6(ET). phase마다 논문 1편([19-paper-plan.md](/home/jimmy/repos/full-continual-learning/docs/19-paper-plan.md)), 이상 청사진([16-ideal-blueprint.md](/home/jimmy/repos/full-continual-learning/docs/16-ideal-blueprint.md)), ET 설계([17-einstein-test.md](/home/jimmy/repos/full-continual-learning/docs/17-einstein-test.md)) |
| U-T16 (11-22) | Ali의 지적과 A/B/C 비교 실험. Transformer / HOPE(Sleep) / Melete의 세 군 비교([2026-11-22-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-11-22-discussion.md), 정리는 [2026-11-22-ali-abc-evaluation.md](/home/jimmy/repos/full-continual-learning/research/2026-11-22-ali-abc-evaluation.md)) | 세 군의 사다리(§1.4), 비교의 규칙(§1.3), §4의 시험 행(TR-1 = A Basic, B Schema, TR-2 = C Bias), 같은 정보·계산·저장의 장부(그 기록 §3의 계약, §2의 budget meter) |
| CORE-1 (U-T17, 12-02) | schema based learning. assimilation(동화)과 accommodation(조절)의 방식으로 schema를 쓰고 update한다 | 용어(§3 문구 규칙, §4-1). Melete 군의 context switch v0가 동화·조절·형성을 판정한다(P1-T20) |
| CORE-2 (U-T17, 12-02) | inductive bias를 극대화해 평균 추론 함수로는 도달할 수 없는 극단의 방향과 경험을 학습한다. 목표는 Einstein test 같은 시험의 통과다 | TR-2(ET 사다리)가 이 목표를 잰다. 판정 대상이 되는 시점은 TR-1의 판정 뒤다. 가정(D-48 추천안). 최종 판정은 P6(ET)의 ET-4 |
| CORE-3 (U-T17, 12-02) | 쉬운 시험을 먼저 하고 그 뒤에 inductive bias 시험을 한다. 쉬운 시험은 정해진 분량의 정보로 모델 학습 자체의 한계를 넓힐 수 있는지를 본다: (1) 배포 전 학습에서 Transformer와 Melete의 차이 (2) 추론 시점에서 Transformer의 세 방식(그대로 다 쓰기, compaction, agent로 file·RAG 등에 나눠 쓰기)과 Melete(시간축으로 계속 넣고 마지막에 과제)의 비교. Transformer 쪽에서 재는 값은 LLM 호출 수, 호출마다의 context 길이, e2e 시간, 총 사용 token, 과제 달성 정도이고 Melete 쪽은 과제 달성 정도와 e2e 시간이다 | TR-1이 각 phase의 주 판정이다(가정(D-48 추천안), §1.4). TR-1B(추론 시점)의 시험대와 Transformer 방식 대조군은 P0(시험대), 세 군의 같은 기반 비교는 P1부터. TR-1A(배포 전)는 P1에서 얇게, 범위는 가정(D-52 추천안) |
| CORE-4 (U-T17, 12-02) | schema store: 추론 때 활성화되는 weight를 어떤 방식으로 모아 schema로 정의하고, 시간에 따라 단조 증가하는 schema를 외부 DRAM으로 offload하고 가져다 쓴다 | P1 store v0(context별 low-rank 변화량, 가정(D-51 추천안); 상주·내린 것·보관의 세 층과 내리기·올리기의 실제 수행) → P4 규모·Sleep 정리·외부화 |
| CORE-5 (U-T17, 12-02) | context switch: context에 맞는 schema를 찾는다. 찾았고 더할 정보가 없으면 동화로 추론, 더할 정보가 있으면 조절로 online update, 찾지 못하면 잘 모른다고 밝히고 가장 비슷한 schema로 추론해 되묻고 학습 기회를 요구한다 | P1 context switch v0(규칙형 세 경우와 되묻기) → P3 학습된 판정·선택적 조절·형성. 되묻기 뒤 새 schema를 만드는 순서는 가정(D-57 추천안) |
| CORE-6 (U-T17, 12-02) | system 1/2 통합 추론: 빠른 판단과 깊은 판단을 한 모델에. looped transformer(mixture of recursion)와 mixture of depth의 개념을 구현하는 것으로 출발할 수 있어 보인다고 했다. 동화가 가장 빠르고(loop·depth 적음) 조절이 그다음, 형성이 가장 느리다. 형성 때 어떻게 판단하고 forward pass를 어떻게 할지는 「해보면서 결정」해야 하고 schema 형성에 관한 뇌과학 이론을 참고할 수 있다고 했다 | P1 system 1/2 v0(경우별 loop 수·depth 규칙) → P2 구조 family × loop·depth와 경우별 계산 배분 → P3 학습된 halting. 형성 경우의 판단과 forward pass는 정해진 설계가 아니라 P1~P3에서 해 보며 정하는 항목이다(OPEN) |
| 출발점 (U-T17, 12-02) | HOPE(「model needs sleep」 포함)를 시작으로, HOPE에 위 기제를 적용하는 방식으로 시작해 볼 수 있을 것 같다고 했다(주 경로는 D-50으로 정해졌다) | P1에서 HOPE(Sleep) 군을 먼저 세우고 그 위에 세 기제 v0를 얹는다. 공식 구현이 없어 재현 수준을 밝힌다(P1-T17) |
| U-T18 (12-02 결정) | D-54 (a) 로드맵을 다시 쓴다, D-49 (a) 무학습 단계는 TR-1B의 시험대와 Transformer 방식 대조군을 완성하는 단계, D-50 (a) pretrained 소형 모델에 HOPE의 기제와 Sleep을 얹는 것이 주 경로이고 처음부터 학습하는 방식은 배포 전 비교에 필요한 범위만, CORE-2의 읽기는 「그 주관이 인과를 가지고 형성된 schema를 시험이 요구한다」, 로컬 링크는 절대 경로 유지 | 이 개정 전체(D-54), §5 P0(시험대)(D-49), §5 P1(D-50), §10-3의 결정 기록 |

**ARCHIVE:** Melete에서는 구현 PASS와 효용 PASS를 문서로는 구분했지만 다음 단계 진입 gate로 집행하지 못했다([2026-10-15-neural-judgment-roadmap.md](https://github.com/jimmylegendary/melete/blob/1d95136c3a64580ec25bc588c96c191eecb85b41/docs/superpowers/plans/2026-10-15-neural-judgment-roadmap.md)). N1(학습된 graph 메커니즘 실험)에서 학습된 graph의 추가 이득은 0.48%(대략 95% 구간 −3.07~4.04%)로 독립 기여가 입증되지 않았는데 N2·N3 구성요소 연구가 이어졌다. J1 seed7 개발 pilot에서는 학습된 graph(Trained-G)가 matched 대조보다 낮았고(고정 graph 대비 −5.08pp, graph 없음 대비 −3.52pp. 같은 roadmap의 「J1 실행 현황」), 이후 pair objective 후보(G-pair)도 대조 대비 +1.95/+2.73pp로 +5pp gate에 못 미쳐 같은 recipe의 확대를 중단했다. N1·J1의 요약은 [12-melete-lineage.md](/home/jimmy/repos/full-continual-learning/docs/12-melete-lineage.md) §2–§3에도 있다. 위 숫자는 과거 기록이며 이 저장소에서 새로 실행한 값이 아니다. 이 로드맵은 그 교훈을 §3의 등급, §2의 봉인·문구 검사, §7의 진입 규칙으로 집행한다. Melete의 교훈 가운데 「단순 대조군인 사례 기억이 강했다」([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md)의 Melete 자산 절)는 P0(시험대)가 Transformer 방식 대조군을 가장 강한 형태로 먼저 세우는 이유다.

### 1.2 헌장 목표 U01–U12의 해상도 경로

**PROPOSAL:** [01-intent-and-charter.md](/home/jimmy/repos/full-continual-learning/docs/01-intent-and-charter.md)의 명시적 목표가 어느 phase에서 어떤 해상도로 올라가는지 한 줄로 적는다. 아직 약속하지 않는 구간은 그렇게 적는다. P0(시험대)는 학습이 없으므로 아래 경로의 시작점이 아니라 비교의 바닥(대조군의 기준선)이다.

| 목표 | 해상도 경로 |
|---|---|
| U01 schema 형성·활용 | P0 없음(대조군의 비모수 기억은 Melete의 schema가 아니다) → P1 store 단위의 상태 변화 관찰과 B Schema B1·B2 탐색(「형성됐다」는 선언 안 함) → P2 B1·B2·B4의 조작적 증거 → P3 B3·B5와 형성 경로의 평가, 표현 제거·교체 개입 → P4 Sleep 뒤 store의 정리와 재측정 |
| U02 SBL 이론의 폭넓은 적용·검증 | F01–F21을 phase마다 추가(§4 benchmark 행). 인지 현상 재현과 뇌 알고리즘 입증은 구별 |
| U03 rapid learning | P1 조절(찾은 schema의 online update)의 관측 0/1/3/10 곡선 → P2 구조 family 3종 → P3 선택적 조절(무엇·어디·얼마나·언제의 분해) |
| U04 익숙하면 빠르게, 필요하면 깊게 | P1 system 1/2 v0(동화 < 조절 < 형성의 loop·depth 규칙, 측정만) → P2 loop × depth 격자와 경우별 계산 배분 곡선 → P3 학습된 판정과 halting → P4 Sleep 뒤 같은 품질의 depth 감소(deep-to-shallow) |
| U05 System 1+2를 하나의 모델에 | P1부터 세 군 모두 한 모델이다. P0(시험대)의 frozen LLM과 외부 기억(`agent`, `np0`)은 Transformer 방식 대조군이며 최종형이 아니다 |
| U06 sequence layer를 Titan-Llama 계열로 retrofit | P1 HOPE 기제의 자기 수정 기억(Titans식 neural memory)을 일부 layer에 → P2 확대 → P5 범위·모델 확대(전 층은 근거가 있을 때만) |
| U07 FFN을 CMS로 점진 전환, Sleep으로 통합 | P1 CMS level(함수 보존 초기화)과 Sleep v0를 함께 얇게 → P2 level 확대 → P4 Sleep으로 store의 정리·병합 → P5 범위 확대 |
| U08 looped·MoD/MoR·depth attention 검토 | P1 경우별 loop 수 규칙(r ∈ {1,2}) → P2 loop × depth 격자(MoR·MoD 후보, retrofitted recurrence) → P3 학습된 halting·depth read 후보. 동시 채택을 전제하지 않음 |
| U09 문맥별 schema 판단 구조 | P1 규칙형 context switch v0(정합도·오차 신호로 세 경우 판정. 학습된 판단이 아님) → P3 학습된 판정(문맥 head, 전환·조합·보류) |
| U10 schema offload·versioning·retrieval | P1 store v0(상주·내린 것·보관, 내리기·올리기 실제 수행, bundle v0) → P4 규모·세션 간·외부화 v0 → P5 retrieval·migration |
| U11 뇌파에서 상태 의존적 조율 탐구 | P3에서 고정 주기·frequency-adaptive·event/readiness 조율(A·B·C)을 대조. 위상(phase) 조율(D)은 C를 기준선으로 확보한 뒤 D 대 C로 비교([04-rhythms-and-orchestration.md](/home/jimmy/repos/full-continual-learning/docs/04-rhythms-and-orchestration.md) §6)하며 배치는 OPEN(D-13) |
| U12 이론·수식·PoC·단계별 MVP·self-evolution | 이 문서 전체와 §4 self-evolution 행 |

P6(ET)는 헌장의 통찰([01-intent-and-charter.md](/home/jimmy/repos/full-continual-learning/docs/01-intent-and-charter.md) §6: 새 표현·관계·적용 조건의 형성과 이후 전이)과 목표 문장(§2-1, CORE-2)을 시간캡슐 기반 모델 위의 역사 발견 시험(ET-4)으로 끝에서 시험한다.

### 1.3 FCL은 모델 제품이다 — "agent 제품은 CLI에서 실제 LLM으로 실제 일을" 규칙의 적용

**USER (B17):** agent 제품이면 claude·codex·prime agent처럼 CLI(TUI)로 실행해 실제 LLM을 연결하고 실제 일을 끝까지 시킬 수 있어야 한다. 실제 사용자 인터페이스와 실제 의존성으로 처음부터 끝까지 돌아야 하고 mock-only는 증거가 아니다.

**PROPOSAL:** FCL은 agent가 아니라 모델 제품이다. 별도 판단기와 외부 LLM의 조합이 최종 제품이라는 해석은 사용자 정정(U-T07)으로 대체됐다([AGENTS.md](/home/jimmy/repos/full-continual-learning/AGENTS.md), [01-intent-and-charter.md](/home/jimmy/repos/full-continual-learning/docs/01-intent-and-charter.md) §5). 그래서 규칙의 정신을 이렇게 옮긴다.

- **실제 LLM:** P1부터는 세 군의 모델 자체다(같은 기반 checkpoint, HOPE(Sleep) 군, Melete 군). P0(시험대)의 실제 LLM은 frozen 공개 가중치 LLM이고, 그 위에서 정보를 쓰는 방식(그대로 다 쓰기, compaction, 검색, agent, 비모수 schema 기억)이 그 phase의 제품이다. 외부 frozen LLM에 정보를 붙인 경로는 최종 제품이 아니라 Transformer 방식 대조군이다.
- **실제 인터페이스:** `fcl` CLI 세션이다. 평가 harness도 같은 CLI와 같은 session 프로토콜을 통해 모델을 호출한다.
- **실제 일:** 정해진 정보를 시간순으로 받아 쌓고, 마지막에 그 정보가 있어야 풀리는 과제를 푸는 일이다(TR-1B). P1부터는 반례를 받아 고치고(조절), 모르는 것을 되묻고(형성), 재시작 뒤에도 유지하는 여정이 더해진다. 연구용 합성 세계는 이 일의 재료이고, 실제 외부 consumer와 역할이 다르다.
- **외부 agent(codex·prime agent) 연결:** 모델 제품의 소비자(consumer)를 넓히는 **넓이 확장**이며 P5에 둔다. B12의 목표이고, B13·B14의 비판(효용 근거 없이 연결 구조부터 만들지 않는다)을 진입 조건으로 반영한다(§7). P0(시험대)의 `agent` arm은 외부 consumer 연결이 아니라 Transformer 군 안의 정보 사용 방식이다.

**비교의 규칙 (PROPOSAL, MD-1202-I. 2026-11-18의 「대역 교체 원칙」 MD-1118-O를 대신한다).**

| 규칙 | 내용 |
|---|---|
| Melete의 이득은 무엇과 비교해 주장하나 | (i) 같은 기반의 HOPE(Sleep) (ii) 같은 기반의 Transformer 방식(그 기반에서 되는 arm). (iii) P0(시험대)의 강한 frozen LLM 기준선은 참고선이다 |
| 다른 기반끼리의 비교 | 시스템 비교다. 통제된 architecture 비교라고 쓰지 않는다([2026-11-22-ali-abc-evaluation.md](/home/jimmy/repos/full-continual-learning/research/2026-11-22-ali-abc-evaluation.md) §2) |
| 공통 checkpoint 위의 비교 | 그 기반 위에서의 추가 경험 효율을 주장한다. 전체 사전학습 효율과는 다른 주장이다(같은 기록 §2). 변환 직후 품질 Q(0)와 retrofit의 경험·계산을 함께 보인다 |
| 비모수 schema 기억(`np0`) | 제품의 대역이 아니라 Transformer 방식 대조군(agent 계열의 가장 강한 형태)이다. 「모든 phase에 모든 feature가 NP 대역 또는 학습 모듈로 있다」는 원칙은 없다 |
| 같은 정보, 같은 계산·저장 | 같은 기록 §3의 계약을 따른다: 외부 고유 경험 N, 외부 자료 크기, 학습 노출량, 추가 감독, 내부 생성, 계산 C, 저장 S를 따로 적고, 같은 N의 비교와 같은 총 C의 비교를 모두 둔다 |
| HOPE(Sleep)의 이름 | 공식 구현이 없으므로 논문을 보고 다시 만든 것이다. 결과마다 재현 수준을 밝히고 원본 재현이라고 부르지 않는다(§3 문구 규칙 2, P1-T17) |

**P0(시험대)의 지위.** P0(시험대)는 학습이 없고 Melete에 관한 주장을 하지 않는다. 대조군의 기준선을 만든다. 그래도 실제 `fcl` CLI, 실제 frozen 공개 가중치 LLM, 실제 외부 기억 쓰기와 저장, 실제 runtime 재시작으로 처음부터 끝까지 도는 완결 제품이다(§1.4 원칙 1·2). 상세 설계는 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md)가 소유한다.

### 1.4 phase의 정의와 한눈에 보기

**PROPOSAL (B17의 요약):** phase는 (전체 여정 UJ0…UJ6) × (해상도)이며 아래 여섯 가지를 지킨다.

1. 종료 = 전체 여정이 실제 CLI·실제 의존성·실제 상태 쓰기·실제 저장·실제 프로세스 재시작으로 돈다. 상태 쓰기는 P0(시험대)에서 실제 LLM 호출과 실제 외부 기억 쓰기이고, P1부터 실제 pretrained 가중치 위의 test-time 쓰기다. mock-only 결과는 E2E 증거가 아니다.
2. 한 계층만 만드는 phase, fake만 도는 phase, 조사만 하는 phase는 없다. spike와 kernel 연구는 phase 앞쪽 작업이며 효용 gate 통과로 혼동하지 않는다. P0(시험대)와 P6(ET)도 예외가 아니다.
3. P1은 Melete의 MVP(walking skeleton)다. 세 기제와 Sleep을 모두 가장 얇게 가진 채 핵심 여정 전체를 관통한다. §2의 뼈대(프로세스 경계, session 프로토콜, state store, 분리된 evaluator, 증거 원장)는 P0(시험대)부터 실제로 있고 P1은 그 위에 세 군의 runtime을 얹는다. 뒤 phase는 뼈대를 갈아엎지 않는다.
4. 매 phase는 넓이와 깊이를 함께 올린다(§4). 앞 phase의 데모 시나리오는 회귀 gate로 계속 통과한다(§6).
5. 아직 강제하지 못하는 보장은 그 phase에서 약속하지 않는다. 결과에는 등급과 상한을 건다(§3).
6. 계획 상세도도 점진적이다. P0(시험대)는 이 문서에 요약을 쓰고 작업 단위는 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §9가 쓴다. P1은 작업 묶음까지, P2~P6(ET)는 목표와 종료 gate 중심으로 쓴다(§11).

**phase 표 (PROPOSAL, MD-1202-E).**

| phase | 제품 한 줄 | 주 판정 (가정: D-48 추천안) | 탐색 | 최대 등급 |
|---|---|---|---|---|
| P0(시험대) | 무학습. 사용자가 CLI에서 arm을 골라 정보를 시간순으로 넣고 과제를 주면 실제 frozen LLM이 답하고 장부가 쌓이는 실제 기억 시스템. `agent`와 `np0` arm이 그 제품이고 채점과 보고는 그것을 재는 도구다 | 시험대의 계약, Transformer 방식 대조군의 기준선 곡선(TR-1B) | 없음 | 계약 1, 기준선 2 (주장 단위로 조건을 채우면 3 시도) |
| P1 | Melete MVP. 소형 pretrained 모델에 HOPE의 기제와 Sleep을 얹어 HOPE(Sleep) 군을 만들고, 그 위에 세 기제 v0를 얹어 Melete 군을 만든다. 세 군이 같은 CLI와 같은 시험대에서 돈다 | TR-1B의 같은 기반 세 군 비교(소규모), TR-1A 얇게 | B Schema의 B1·B2, ET-0 도구 | 2 |
| P2 | system 1/2의 해상도: 구조 family × loop·depth, 경우(동화·조절·형성)별 계산 배분 | TR-1과 quality–compute 곡선, B Schema의 B1·B2·B4 | ET-0 | 3 |
| P3 | context switch의 해상도: 학습된 판정, 선택적 조절, 형성과 되묻기 | TR-1의 장기 유지(2026-11-22 기록 A3), B Schema의 B3·B5, 형성의 평가 | ET-1 | 3 |
| P4 | schema store의 해상도: 규모, DRAM offload, Sleep에 의한 정리, 세션 간, 외부화 | TR-1의 긴 horizon(저장 증가, 적재 지연) | ET-1·ET-2, ET-3p(절차 계약) | 3 |
| P5 | 규모: agent 방식과 같은 기반으로 비교할 수 있는 크기의 기반, 시간캡슐 기반, 실제 consumer | TR-1의 복제(같은 기반의 agent 대조 포함), ET-3 | 없음 | 4 (운용 5) |
| P6(ET) | 시간캡슐 기반 모델에 Melete를 얹고 봉인된 인물 stream을 시간순으로 넣어 checkpoint마다 발견 곡선과 보고를 받는 제품(2026-11-18판의 제품 정의를 유지) | ET-4 | 없음 | 3 (4는 OPEN) |

- 「주 판정」은 그 phase의 종료 gate에서 결과 상태(PASS·FAIL·INCONCLUSIVE·BLOCKED·NOT RUN)와 등급을 기록하는 시험이다. 「탐색」은 등급 2 이하로만 보고하고 진입 판정에 쓰지 않는다. ET 단을 판정 대상으로 두는 시점은 가정(D-48 추천안)이다. ET의 정의와 단별 상한은 [17-einstein-test.md](/home/jimmy/repos/full-continual-learning/docs/17-einstein-test.md) §3이 소유한다.
- 논문은 phase마다 1편(PAPER-0~6)과 선택 PAPER-0b다. 제목·주장·초록은 [19-paper-plan.md](/home/jimmy/repos/full-continual-learning/docs/19-paper-plan.md)가 소유한다.

**phase별 기제의 해상도 (PROPOSAL).** 어느 phase도 기제 하나만 가진 제품이 아니다. 아래 표의 「v0」은 가장 얇은 형태, 「깊어짐」은 그 phase의 주제다.

| phase | schema store | context switch | system 1/2 | HOPE 기제(NMM·CMS) | Sleep |
|---|---|---|---|---|---|
| P0(시험대) | 없음(Transformer 방식 대조군의 외부 기억만) | 없음(`np0`의 비모수 판정은 대조군) | 없음 | 없음 | 없음 |
| P1 | v0: context별 low-rank 변화량 단위, 세 층, 내리기·올리기 | v0: 규칙형 세 경우와 되묻기 | v0: 경우별 loop·depth 규칙 | 일부 layer, CMS level 1~2개 | v0: 한 번의 Sleep(재현 수준 표시) |
| P2 | 유지 | 유지 | **깊어짐**: loop × depth 격자, 경우별 계산 배분 | layer·level 확대 | 유지(SE 대 SES 곡선의 축) |
| P3 | 유지 | **깊어짐**: 학습된 판정, 선택적 조절, 형성 | 학습된 halting | 유지 | 유지 |
| P4 | **깊어짐**: 규모, DRAM offload 실측, 세션 간, 외부화 | 유지 | deep-to-shallow | 유지 | **깊어짐**: store 정리·병합 |
| P5 | 규모 확대, retrieval·migration | 다른 기반에서 재검증 | 다른 기반에서 재검증 | 범위·모델 확대 | 다른 기반에서 재검증 |
| P6(ET) | 긴 인물 stream에서의 증가와 정리 | 긴 stream에서의 형성 | 유지 | 시간캡슐 기반 위 | 발견용 재조합 후보(OPEN) |

**「P1은 MVP」와 P0(시험대)의 관계 (PROPOSAL, D-15의 정리).** 사용자 전역 규칙은 P1이 MVP다. P0(시험대)는 학습이 없는 시험대·대조군 단계이고 Melete에 관한 주장을 하지 않으므로 Melete의 MVP가 아니다. P1이 Melete의 MVP다. 그래도 P0(시험대)는 자기 범위(Transformer 방식으로 정보를 쓰는 기억 시스템)에서 실제로 쓸 수 있는 완결 제품이고, P1은 P0의 시험대·뼈대를 갈아엎지 않고 그 위에 세 군을 얹는다. D-49(USER 2026-12-02)로 P0의 역할이 바뀌었으므로, 이 문서는 2026-11-18판의 해석(「P0(NP)가 뼈대와 전체 여정을 먼저 세우고 P1이 첫 학습 해상도」)을 위와 같이 고쳐 읽는다. 「P1은 MVP」와 무학습 단계의 관계는 사용자가 따로 답한 것이 아니어서 확인 대기다(§10-3의 D-15 행).

## 2. 아키텍처 뼈대 — P0(시험대)부터 있는 것과 P1부터 있는 것

**PROPOSAL.** 근거: [07-state-and-storage.md](/home/jimmy/repos/full-continual-learning/docs/07-state-and-storage.md), [08-evaluation.md](/home/jimmy/repos/full-continual-learning/docs/08-evaluation.md), [10-evolution-policy.md](/home/jimmy/repos/full-continual-learning/docs/10-evolution-policy.md), [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §6, [2026-11-22-ali-abc-evaluation.md](/home/jimmy/repos/full-continual-learning/research/2026-11-22-ali-abc-evaluation.md) §3. 뒤 phase는 아래 경계를 바꾸지 않고 안쪽을 키운다. 아래 이름(`fcl`, 명령어, 옵션)은 가칭이다. 2026-11-18판의 `--model <모델 id>`는 `--base`로 읽는다.

```text
사용자(터미널)
   │  fcl CLI : session · 정보 투입 · 과제 · 질문 · 정정 · 되묻기 응답 · diff · store · sleep · 재평가 · 재방문 · 저장/복원 · 삭제 · eval · report
   ▼
session 프로토콜 (stdio JSON-lines)        ← P5에서 외부 consumer가 같은 프로토콜을 쓴다
   ▼
fcl-runtime 프로세스 (모델 runtime, CLI와 별도 프로세스)
   ├─ 선택 : --group transformer / hope / melete , --base <모델 id> (revision pin) , --arm <방식 또는 절제>
   ├─ transformer 군 : 기반 checkpoint + 정보 사용 방식 (base · ctx-full · ctx-compact · rag · agent · np0)      ← P0부터
   ├─ hope 군 : 기반 + 자기 수정 기억(Titans식 NMM, 선택 layer) + CMS level(함수 보존 초기화) + Sleep 단계        ← P1부터
   ├─ melete 군 : hope 군 + 아래 세 기제                                                                        ← P1부터
   │    ├─ schema store : 상주(GPU) · 내린 것(host DRAM) · 보관(디스크), 색인 key, 내리기 · 올리기
   │    ├─ context switch : 정합도 · 오차 신호 → 동화 / 조절 / 형성(되묻기), 결정 trace
   │    └─ loop·depth 제어 : 경우별 loop 수와 depth
   ├─ write engine : committed snapshot → request-local working state → commit   (쓰기 정책은 교체 가능한 접점)
   ├─ clocks : experience/root · token · recursion · optimizer step · level · sleep · wall
   └─ budget meter : LLM 호출 · 호출별 context 길이 · token · 도구 호출 · write 수 · optimizer step · forward/backward · FLOPs 추정 · 저장 bytes · 적재 지연 · wall(투입 구간 / 과제 구간)
   ▼
state store (디스크) : bundle manifest + weights · fast state · store 항목 · optimizer moments · counters + 외부 기억(transformer 군의 file · 색인) + source ledger(append-only)

evaluator (별도 프로세스·별도 권한) : 정보 D · 과제 Q 생성기(oracle은 여기에만) · split · arm 실행 · 채점 · 결과 상태 · 등급 · manifest 봉인 검사
증거 원장 : run ID · config · code · data hash · 환경 · 재현 수준 태그 · 실제 비용(실패·취소 포함)
```

| 뼈대 요소 | P0(시험대)에서 실제로 있는 것 | P1부터 있는 것 | 뒤 phase에서 커지는 것 |
|---|---|---|---|
| CLI와 runtime의 프로세스 경계 | CLI와 runtime이 별도 프로세스이고 session 프로토콜이 stdio JSON-lines로 정의된다. 「재시작」은 runtime 프로세스를 실제로 종료·재기동해 검증한다 | `--group hope`·`--group melete`가 같은 프로토콜에 들어온다. 결정 trace 필드(경우, 신호값, loop·depth), `fcl store`, `fcl sleep`, 되묻기 응답 | P2 loop·depth 격자의 배치 평가, P3 학습된 판정의 trace, P4 `export`/`import`와 세션 간, P5 외부 consumer가 같은 프로토콜 사용 |
| 모델 runtime | frozen 공개 가중치 LLM(revision pin)과 정보 사용 방식 arm. 가중치 hash가 run 전후로 같다 | 실제 pretrained 가중치(revision pin) + HOPE 기제 + Sleep + 세 기제 v0 + write engine + 시계 + budget meter | layer·level 수, loop·depth 범위, 학습된 판정, store 규모, 모델 종류 |
| 상태·시계·저장([07-state-and-storage.md](/home/jimmy/repos/full-continual-learning/docs/07-state-and-storage.md)) | 외부 기억(file·색인·비모수 기억)의 bundle manifest v0, 원자적 commit, 복원, source ledger, 모델 revision mismatch 거부, 최소 상태 회귀 | 같은 계약에 fast state·CMS level·store 항목(세 층의 위치 포함)·Sleep 전후 version을 더한다 | 다세션, 학습된 판정의 상태, 외부화, retrieval, migration, multi-user 격리 |
| 평가·대조 경로 | evaluator 분리(oracle 비노출), 정보 D 투입 → 과제 Q → 채점의 시험대, `--arm`으로 Transformer 방식 대조군을 같은 경로에서 실행, 장부 일치 검사, 봉인 manifest | `--group`과 `--arm`으로 세 군과 절제 arm을 같은 시험대에서 실행. TR-1A의 학습 조건 | 구조 family, 장기 horizon, B Schema 확대, ET 단, 확증 반복 |
| 증거 원장 | run ID·hash·환경·실제 비용·실패 기록, append-only | 재현 수준 태그(HOPE·Sleep의 어느 부분을 옮겼는지) | 후보 계보, self-evolution 루프 |
| 결과 보고 | 결과 상태와 등급 필드가 필수이고 등급에 맞지 않는 문구는 검사기가 막는다 | 세 군을 한 보고서에 나란히(같은 기반 비교와 참고선을 구분해 표기) | 등급 상향 조건 검사 |

- **대조군도 같은 경로로 돈다 (PROPOSAL):** 모든 군과 arm은 같은 CLI, 같은 session 프로토콜, 같은 runtime 코드 경로, 같은 평가 harness를 쓰고 `--group`·`--base`·`--arm`과 arm manifest(설정 hash)만 다르다. 학습이 필요한 arm은 자기 checkpoint를 가리키지만 선택 방식은 같다. `ctx-full`처럼 정보를 prompt로 넣는 방식은 계산 예산이 다르므로 「같은 예산 대조」가 아니라 장부를 나란히 적는 대조로 표기한다. 같은 N 비교와 같은 총 C 비교를 모두 둔다(§1.3 비교의 규칙).
- **장부 (PROPOSAL):** TR-1B의 재는 값(USER: LLM 호출 수, 호출마다의 context 길이, e2e 시간, 총 사용 token, 과제 달성 정도)을 모든 군이 같은 단위로 적는다. 사용자가 다섯 값을 든 것은 Transformer 쪽이고 Melete에 대해서는 과제 달성 정도와 e2e 시간을 들었다. HOPE(Sleep) 군과 Melete 군에도 다섯을 모두 적는 것은 장부의 확장이다(PROPOSAL). e2e 시간은 정보 투입 구간과 과제 구간을 따로 재고 둘 다 보고한다. 가정(D-53 추천안). 저장 증가, 색인 비용, 도구 호출, 학습 노출량, Sleep 비용, store의 증가량, 내리기·올리기 지연도 장부에 적는다(2026-11-22 기록 §3, [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §5.2). 재는 값의 정확한 정의는 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §5가 소유한다.
- **쓰기 정책 접점, context switch v0, system 1/2 v0 (PROPOSAL, U-T07·CORE-5·CORE-6):** write engine은 「무엇·어디·얼마나·언제 쓰는가」를 정책 접점으로 받는다. P1의 Melete 군은 이 접점 앞에 규칙형 context switch v0를 둔다. 입력마다 store에서 가장 가까운 schema를 찾아 정합도(익숙함)와 올린 뒤의 예측 오차라는 두 신호의 임계값으로 세 경우를 판정한다: 동화(schema를 올려 쓰기 없이 답한다), 조절(올린 그 schema만 online update한 뒤 답한다), 형성(가장 가까운 schema를 임시로 올려 추론하고 「잘 모른다는 표시, 가장 비슷한 schema에 근거한 추정, 확인 질문」으로 답한다. 사용자의 답이나 추가 경험이 오면 새 schema를 만들어 store에 더한다. 가정(D-57 추천안)). system 1/2 v0는 경우에 따라 loop 수와 depth를 규칙으로 달리한다(동화가 가장 적고 형성이 가장 많다). 경우·신호값·loop·depth·예산을 결정 trace로 남긴다. 임계값은 dev에서 정해 봉인하며 학습된 판단이 아니다. 고정 깊이 측정(P2 이후)은 system 1/2 v0를 우회한다. P3의 학습된 판정은 같은 접점과 같은 trace 필드를 쓴다(D-14).
- **봉인과 집행 (PROPOSAL, B07·B12·Melete 교훈):** 가설·primary 지표·통계·multiplicity·최소 효과·seed 수·예산 허용오차·보호 지표 임계를 manifest에 쓰고 hash로 봉인한 뒤에만 sealed cohort를 만든다. 평가 코드는 manifest hash가 맞지 않으면 실행을 거부한다. 임계값은 이 문서에 없고 dev pilot의 분산으로 처음 정한다(P0는 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §9, P1은 P1-T14).
- **P0(시험대)와 P1에서 일부러 얇게 둔 것:** 단일 사용자·단일 writer(동시 write는 거부), 네트워크 서버·인증 없음, bundle manifest는 [07-state-and-storage.md](/home/jimmy/repos/full-continual-learning/docs/07-state-and-storage.md) §5의 부분집합. 원 Titan 코드의 `generate()`·`reset_memory=True` 같은 state reset 경로를 session 경계로 오인하지 않는다. session 지속성은 별도 계약이다([05-integrated-architecture.md](/home/jimmy/repos/full-continual-learning/docs/05-integrated-architecture.md) §6). 상주(GPU) 층은 GPU가 있는 장치에서만 실제로 있고, host gate에서 세 층을 어떻게 실현할지는 D-59다.

## 3. 결과 등급과 상한

**PROPOSAL.** 근거: [08-evaluation.md](/home/jimmy/repos/full-continual-learning/docs/08-evaluation.md) §1(Contract·Efficacy·Product 분리)·§8(결과 상태)·§9(수치 보고), B11, 위 Melete 교훈. 세 축을 섞지 않는다. 아래 등급의 정의와 문구 규칙 1–5는 이전 판 그대로이고, 이번 개정은 보충 둘(MD-1202-F)과 phase 상한표만 바꿨다.

- **gate 종류:** Contract(인과 입력·state·재생·누수·budget·출처), Efficacy(새 사례의 판단·학습·보존·비용), Product(실제 입력→추론→학습→재개→재시작→삭제 여정). Contract PASS나 테스트 개수는 Efficacy나 Product 완료를 대신하지 않는다.
- **결과 상태:** PASS·FAIL·INCONCLUSIVE·BLOCKED·NOT RUN. 방향을 말한다. FAIL을 소급 PASS로 바꾸지 않는다.
- **등급:** 증거의 범위를 말한다. 등급은 phase가 아니라 **주장 단위**로 부여한다. 등급 3 FAIL은 「이 범위에서 확인된 음성 결과」이므로 높은 등급의 음성 결과도 정당한 증거다.

| 등급 | 이름 | 필요한 증거 | 쓸 수 있는 문구 | 쓰면 안 되는 문구 |
|---|---|---|---|---|
| 0 | 설계·미실행 | 설계와 코드만 존재 | "설계됨", "NOT RUN" | 성능·효과 |
| 1 | 계약 통과 | Contract gate PASS(재생·누수·budget·출처·상태 계약) | "계약 통과" | "개선", "효과", "schema 형성" |
| 2 | 개발 pilot | 실제 pretrained 가중치·실제 갱신·budget 일치 검사 통과. 합성·단일 구조 family·소형 모델 1종·제한 seed. dev 결과 또는 사전 명세 readout | "이 pilot 범위에서 관측했다 / 사전 명세 대조를 통과(미달)했다", 구간 병기 | "schema 이득", "개선했다", "일반화", "빠른 판단 성립", "계산 절감" |
| 3 | 한정 확증 | 봉인 manifest + fresh locked cohort + 같은 계산·쓰기 예산의 고정·무구조·항상-갱신 대조 + 2종 이상 구조 family(lure 포함) + 사전 명세 충분 seed + 독립 검토. 상태 PASS | "이 합성 family·이 모델·이 seed 집합에서 대조군 대비 우위(PASS)". **schema 이득이라는 문구는 여기서부터**, 범위 태그 필수 | "자연어 일반", "다른 모델에서도", "제품 효용" |
| 4 | 확장 확증 | 등급 3 + 2종 이상 base model(크기 또는 계열이 다름) + 자연어 혼합 도메인 + 새 fresh cohort에서 반복 | "확장한 범위에서도 유지" | "모든 모델·도메인", "운용 안정" |
| 5 | 제한 운용 | 실제 consumer·다세션 이력·외부화를 포함한 실제 E2E + 관측한 coverage 안의 latency·memory·삭제 의존성 | "관측한 범위에서 동작" | "모든 agent·model-call 포괄", "삭제 완전 보장" |

**보충 (PROPOSAL, MD-1202-F).**

1. **P0(시험대)의 「실제 갱신」.** P0(시험대)에는 가중치 갱신이 없다. 등급 2의 필요한 증거 가운데 「실제 갱신」은 P0에서 「실제 LLM 호출과 실제 외부 기억 쓰기」로 읽는다. P0의 주장은 대조군 사이의 비교다(D-17의 새 읽기, 사용자 확인 대기). P0의 결과는 P1 이후의 등급과 같은 표에 섞지 않고 「무학습 대조군」 태그를 단다.
2. **「형성」이라는 말.** 「형성」은 경로(동작)의 이름으로 쓴다. 「schema가 형성됐다」는 주장은 조작적·인과 증거(B Schema)가 생기기 전에는 쓰지 않는다(아래 문구 규칙 6).

| phase | 최대 등급 | 등급을 막는 것(그 phase의 상한 이유) |
|---|---|---|
| P0(시험대) | 계약 1, 기준선 2. 개별 기준선 주장이 위 등급 3 조건(봉인 manifest, fresh locked cohort, 같은 예산의 대조, 구조 family 2종 이상, 사전 명세 충분 seed, 독립 검토)을 모두 채울 때만 그 주장에 3을 시도한다. 조건을 무학습 단계에서 어떻게 채우는지는 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §7 | 학습 없음(Melete에 관한 주장 없음), frozen LLM 소수, 통제된 정보 원천(합성이거나 지어낸 세계), 모델 두 층의 크기 차이. 주장은 같은 frozen LLM 안의 Transformer 방식 사이 비교다 |
| P1 | 2 | 소규모 세 군, 소형 기반 1~2종(D-55), HOPE(Sleep)의 부분 재현, 규칙형 v0(context switch·system 1/2), Sleep 한 번, 단일 구조 family, 제한 seed, 부분 layer |
| P2 | 3 | 합성·소형 기반. 확증은 구조 family 3종·사전 명세 seed에서만. loop·depth·조작적 증거 주장은 확증을 거친 것만 3 |
| P3 | 3 | 판정 주장은 쉬운 사례 층화와 같은 품질 비교를 통과한 것만. 형성의 평가는 되묻기 대본의 범위 안에서만. 모델·도메인 1종 |
| P4 | 3 | store·Sleep·외부화 주장은 같은 데이터·총 계산량의 replay·teacher 대조와 저장 조건 분리(총 저장 고정 / 외부 archive 증가 허용)를 통과한 것만. 삭제 보장 없음 |
| P5 | 4, 운용은 5 | 두 번째 기반과 자연어 혼합 도메인에서 복제된 것만 4. 같은 기반 agent 대조를 통과한 것만 agent 방식 대비 주장. 운용은 관측한 호출 coverage 안에서만 5 |
| P6(ET) | 3 한정 확증(제안). 4는 같은 절차를 두 번째 시간캡슐 기반과 두 번째 봉인 대상 묶음에서 새 fresh cohort로 복제한 경우에 한해 시도한다(OPEN) | 대상 수가 적다(통계 단위는 대상과 구성요소), 단일 시간캡슐 기반, stream 재구성의 불확실성(입력 tier), 사후 편향의 잔존. 「발견했다」는 ET-4 등급 3에서만 범위 태그와 함께 쓰고 「아인슈타인 테스트를 통과했다」·「모든 발견」·AGI 문구는 쓰지 않는다 |

표의 최대 등급은 phase의 상한일 뿐이고, 각 주장은 그 주장의 증거가 채운 등급만 받는다. 예를 들어 P2의 loop·depth 곡선이 봉인 확증을 거치지 않았다면 등급 2다. ET 단별 상한과 쓸 수 있는 문구·없는 문구는 [17-einstein-test.md](/home/jimmy/repos/full-continual-learning/docs/17-einstein-test.md) §3.2의 표 하나가 기준이고 여기서 값을 되풀이하지 않는다. phase의 상한이 그 단의 주장 등급을 올리지 않는다.

**문구 규칙 (PROPOSAL):**
1. 등급 필드가 없는 결과는 보고하지 않는다. 결과 보고 생성기가 결과 상태와 등급을 필수로 찍고, 등급에 허용되지 않은 문구는 검사기가 막는다(P1-T12).
2. 이름만 같은 간이 구현을 원본 HOPE·Titan-Llama 재현이라고 부르지 않고 설계 차이와 생략된 학습을 기록한다([05-integrated-architecture.md](/home/jimmy/repos/full-continual-learning/docs/05-integrated-architecture.md) §5(CMS 식은 원본 HOPE의 정확한 구조식이 아닌 프로젝트 proposal), 옛 §3).
3. 과거(ARCHIVE) 숫자와 이번 실행값을 한 표에 섞지 않는다. 이번 실행은 새 run ID·config·code/data hash·환경·실제 비용과 함께 쓴다([08-evaluation.md](/home/jimmy/repos/full-continual-learning/docs/08-evaluation.md) §9).
4. 임계·margin·subset은 결과를 보기 전에 봉인하고, 본 뒤에 고쳐서 PASS로 만들지 않는다.
5. "schema 형성"이라는 말은 조작적 증거(P2~P3)가 생기기 전에는 쓰지 않는다. P1의 state diff는 "상태가 바뀌었다"는 관찰이다.
6. (2026-12-02 보충) 「형성」은 경로(동작)의 이름으로 쓰고, 「schema가 형성됐다」는 주장은 조작적·인과 증거(B Schema)가 생기기 전에는 쓰지 않는다.

## 4. Capability × phase 해상도 표

**PROPOSAL.** 행은 능력, 열은 phase다. 시험 행의 「주 판정」과 「탐색」의 배정은 가정(D-48 추천안)에, 「되묻기 뒤 새 schema」는 가정(D-57 추천안)에, 「low-rank 변화량 단위」는 가정(D-51 추천안)에 기댄다. 셀은 그 phase 종료 시점에 도달하는 해상도이며 앞 열의 내용을 포함한다. 「유지」는 바뀌지 않는다는 뜻이고, 「없음(미약속)」은 그 phase에서 약속하지 않는 능력이다. 한 phase에서 모든 행이 한꺼번에 오르지는 않는다. P0(시험대) 열은 Transformer 방식 대조군과 시험대에 있는 것이고 Melete의 해상도가 아니다. P1부터의 열은 HOPE(Sleep) 군에 있는 것과 Melete 군이 더하는 것을 함께 적는다. feature 단위의 같은 표는 [16-ideal-blueprint.md](/home/jimmy/repos/full-continual-learning/docs/16-ideal-blueprint.md) §4가 소유하며 어긋나면 이 문서가 기준이다. ET 단의 배정은 가정(D-48 추천안)이다.

| Capability | P0(시험대) | P1 Melete MVP | P2 system 1/2 | P3 context switch | P4 schema store | P5 규모 | P6(ET) |
|---|---|---|---|---|---|---|---|
| 모델 군과 기반 | Transformer 군만. frozen 공개 가중치 LLM의 두 층: (i) 강한 frozen LLM(8B급, 제품 기준선) (ii) P1의 기반과 같은 모델(135M급과 지시를 따르는 1.7B급 이상의 두 후보, D-55) | 세 군(`--group transformer/hope/melete`)이 같은 기반 checkpoint 위에서 돈다. 기반은 소형 pretrained 1~2종(D-55) | 유지(소형 기반 1종으로 확증) | 유지 | 유지 | 두 번째 기반(크기 또는 계열), agent 방식과 같은 기반 비교가 되는 크기, 시간캡슐 기반 retrofit(D-12·D-29) | 시간캡슐 기반 + Melete |
| HOPE 기제: 자기 수정 기억(NMM)과 CMS level | 없음 | HOPE(Sleep) 군: 1–2개 layer에 Titans식 NMM 경로, 1–2개 FFN에 CMS level(함수 보존 초기화), 갱신 빈도가 다른 level 1~2개. 재현 수준 표시(P1-T17). spike 실패 시 해당 부분은 「없음」 | layer·level 확대, 전환 1회마다 원능력·state·성능 회귀 | 유지 + 판정이 읽는 신호(정합도·잔차) 노출 | 유지 + fast → slow 공고화 경로와 store의 연결 | layer 범위·모델 확대(전 층은 근거가 있을 때만) | 유지(시간캡슐 기반 위) |
| schema store: 단위와 정의 | 없음(`np0`의 텍스트 schema는 비모수 대조군이며 Melete의 schema가 아니다) | v0: context마다 빠른 level이 바뀐 양을 low-rank 변화량으로 떼어 schema로 저장. 색인 key. 가정(D-51 추천안 (i)) | 유지 + 단위 크기(rank)와 품질·저장의 관계 측정 | 유지 + 선택적 조절이 바꾸는 범위(그 schema만) 검사 | 정의 후보 비교((i)·(ii)·(iii), [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §6.3)는 D-51의 결과에 따라. 규모 증가 아래 분리도·조합 가능성 | 다른 기반에서 재측정 | 긴 인물 stream에서의 증가 |
| schema store: 세 층과 내리기·올리기 | 없음(외부 기억의 file·색인은 대조군 쪽 저장) | 상주(GPU)·내린 것(host DRAM)·보관(디스크)을 구분하고 내리기·올리기를 실제로 한다. 적재 지연과 잘못 올린 비율을 장부에 적는다. host gate의 실현 방식은 D-59 | 유지 | 유지 + context switch 빈도와 적재 지연의 관계 | **깊어짐**: 규모 확대, DRAM offload 실측(상주 용량 대비 store 크기), 세션 간 유지, 외부화 v0(export/import·version lineage·migration 거부) | retrieval·migration·multi-user 격리 | 유지 |
| context switch: 동화·조절·형성 판정 | 없음(`np0`의 생명주기 판정은 대조군) | v0: 규칙형. 정합도·오차 두 신호의 임계값으로 세 경우를 판정, 결정 trace. 임계값은 dev에서 봉인 | 유지(고정 깊이 측정 때는 판정 결과만 기록) | **깊어짐**: 학습된 판정(문맥 head, 전환·조합·보류), 선택적 조절(무엇·어디·얼마나·언제), 쉬운 사례 층화 | 유지 + 세션을 넘는 판정의 일관성 | 다른 기반에서 재검증 | 긴 stream에서의 판정 |
| context switch: 되묻기와 형성(새 schema) | 없음 | 되묻기 응답(잘 모른다는 표시, 가장 비슷한 schema에 근거한 추정, 확인 질문). 사용자의 답이나 추가 경험이 오면 새 schema를 만든다. 가정(D-57 추천안) | 유지 | **깊어짐**: 형성 경로의 평가(되묻기의 정확도와 빈도, 새 schema가 이후 전이에 쓰이는가), branch(가장 비슷한 schema에서 가르기, D-25), create 트리거 해석 비교(N-4) | Sleep 뒤 형성된 schema의 안정성 | 자연어 반례·지연 피드백 | 긴 인물 stream에서의 형성 |
| system 1/2: loop·depth 배분 | 없음(대조군의 호출 수·생성 token은 장부에만) | v0: 경우별 loop 수·depth 규칙(동화 < 조절 < 형성, r ∈ {1,2}). 경우별 계산량은 측정만, 품질 이득은 약속하지 않음 | **깊어짐**: 구조 family × loop × depth 격자(retrofitted recurrence, MoR·MoD 후보), 경우별 계산 배분의 quality–compute 곡선, 경험 전·후·Sleep 후 | 학습된 halting·적응 깊이, 쉬운 사례만 조기 종료한 평균과 구분 | deep-to-shallow distillation으로 같은 품질의 depth 감소 | 확대된 기반에서 재검증(비용 포함) | 유지 |
| Sleep·공고화 | 없음(Sleep-NP는 이월 설계, [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §11) | v0: 단기 기억을 장기 parameter로 옮기는 단계 한 번(`fcl sleep`). 재현 수준 표시. 같은 호출·계산 예산의 `replay-only` 대조 | 유지(SE 대 SES 곡선의 축) | 유지 | **깊어짐**: store의 정리·병합, replay 예산 대조(novelty × familiarity 대 고정), 공고화 시점 | 다세션·외부화와 결합한 Sleep 확대 | 발견용 재조합 단계와의 연결(OPEN) |
| schema 상태 관찰과 인과 개입 | 외부 기억의 `fcl diff`(항목·bytes·version). 「바뀌었다」는 관찰이다 | `fcl diff`(level·module별 변화량, store 항목, 시계, write 수) + probe 응답 전/후 + wrong-schema swap(store 단위 교체). 「형성」은 선언하지 않음 | 조작적 증거 2종(B1·B2·B4: 같은 구조 과제 간 재사용, 변화량 감소) | 표현 제거·교체 시 구조 전이만 선택적으로 사라지는가(B3·B5) + 판정 trace | Sleep 전후 store 변화, prototype 수축·lure 침입 진단 | 자연어 도메인·다른 기반에서 재측정 | 시간캡슐 기반에서의 관찰 |
| 시험 TR-1B (추론 시점) | 시험대 완성: 정보 D 시간순 투입 → 과제 Q → 채점, 분량 축(한도 안·근처·초과), 과제 네 종류, 다섯 값의 장부. Transformer 방식 arm의 기준선 곡선(두 모델 층) | 같은 기반 세 군 비교(소규모, 주 판정). Transformer 군은 그 기반에서 되는 arm만, 되지 않는 arm은 「해당 없음」과 이유 | 구조 family 3종, quality–compute 곡선과 함께(주 판정) | 장기 유지(2026-11-22 기록 A3: 같은 T_max까지, NOT_ACQUIRED 구분, 붕괴 원인 분류) | 긴 horizon(저장 증가, 적재 지연, 총 저장 고정 대 외부 archive 증가 허용) | 복제(두 번째 기반, 자연어 혼합, 같은 기반의 agent 대조 포함) | 유지(회귀) |
| 시험 TR-1A (배포 전) | 없음(학습 없음) | 얇게: 공통 checkpoint 위의 추가 학습 비교(Transformer의 전체 미세조정, low-rank 적응, replay 대 HOPE(Sleep) 대 Melete). 가정(D-52 추천안 (a)) | 구조 family 확대 | 유지 | 분량 증가 곡선 | 두 번째 기반. 작은 규모의 처음부터 학습 비교는 D-52 (b)를 택할 때만 | 없음(미약속) |
| 시험 B Schema (B0~B5) | 없음 | 탐색: B1(인출)·B2(구조 전이). teaching과 induction 조건 구분 | 주 판정: B1·B2·B4(부적합 감지) | 주 판정: B3(조합 전이)·B5(A→B→A 복귀) | 저장 규모 아래 재측정 | 자연어·두 번째 기반 | 없음(미약속) |
| 시험 TR-2 (ET 사다리) | 없음(이월 설계) | 탐색: ET-0 도구 준비(합성 미시 발견 세계의 생성기·채점기) | 탐색: ET-0 | 탐색: ET-1(재분장 사례, 오염 probe) | 탐색: ET-1·ET-2, ET-3p(절차 계약) | 판정: ET-3(pilot 대상, 상한은 docs/17 §3.2) | 판정: ET-4 |
| 대조군 | Transformer 방식 arm(정의는 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §4): `base`, `ctx-full`, `ctx-compact`, `rag`, `agent`, `np0`(가장 강한 형태), 선택 `np1`·`np2` | + 같은 기반의 HOPE(Sleep) 군(`hope`, `hope-nosleep`)과 Melete 절제(`mel-` arm, §5 P1), TR-1A의 Transformer 학습 조건 | + 고정 loop·depth, random 배분 | + novelty-only 판정, learned early exit, 항상 조절, 판정 oracle(진단 상한) | + replay-only, 같은 계산의 teacher distillation, offload-only | + 같은 기반 agent 대조, 외부 frozen LLM + RAG | + 대조 stream 5종(없음·순서 섞기·같은 시기 비발견자·무관한 인물·핵심 입력 제거) |
| 망각·보존 평가 | 정보 수정·삭제 뒤 재평가(외부 기억) | 최초 과제 재평가, 이전 조건 재방문(ABA), 원능력 probe. 내렸다가 올린 schema의 보존 | + savings(재학습 관측 수), family별 negative transfer | + 보호 family 퇴행 시 자동 중단, 장기 유지 곡선 | + 세션·Sleep 전후 보존, zero-shot 재평가 | + 자연어·긴 이력·모델 간 보존 | 긴 stream에서의 용량·망각 관찰 |
| 표면/구조 평가 | 과제 종류 「구조가 같은 새 사례」 | 2×2: 같은 구조·새 표면 대 새 구조·같은 표면 | 구조 family 3종·lure 확대, both-correct condition pairs | lure에서 판정의 선택 오류·과적용 진단 | Sleep 후 prototype 수축·lure 침입 | 자연어 paraphrase·표면 변이 | ET-1·ET-2의 오염·표면 의존 probe |
| 계산량·장부 측정 | LLM 호출 수, 호출별 context 길이, e2e 시간(투입 구간·과제 구간, 가정(D-53 추천안)), 총 token, 과제 달성 정도, 저장·색인·도구 호출 | + 학습 노출량, write 수, optimizer step, forward/backward, FLOPs 추정, Sleep 비용, store 증가, 내리기·올리기 지연, 경우별 계산량 | loop·depth별 FLOPs·p50/p95·TTFT·메모리 | 판정 비용 포함 total cost, online과 amortized 분리 | Sleep·offload·warmup 비용 포함 amortized total, break-even turn | 운영 지연·residency·(가능하면) 에너지 | ET run의 전 비용 |
| 상태 저장·재시작·삭제 | bundle v0(외부 기억), 원자적 commit, 재시작 복원, 정보 수정·삭제(외부 기억 한정) | + fast state·CMS level·store 항목(세 층 위치)·Sleep 전후 version. source 삭제는 Sleep 이전 state 한정, Sleep 이후는 측정만(D-62) | 다중 session·branch rollback 확대 | 판정 상태도 bundle에 포함 | 외부화 v0: export/import·offload/reload·version lineage·migration 거부. 통합 후 삭제는 「측정만」 | retrieval·migration·multi-user 격리. 삭제 의존성은 검증한 범위만 | 유지(version 이력을 발견 보고의 근거 계보로) |
| 사용자 인터페이스(CLI) | `fcl` CLI: session(`--group transformer --base --arm`), 정보 투입, 과제, 채점·보고, 저장·복원, 정보 수정·삭제, eval. 명령은 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §2 | + `--group hope/melete`, 결정 trace(경우·신호값·loop·depth·예산), `fcl store`(층 보기·내리기·올리기), 되묻기 응답, `fcl sleep`, 정정·재평가·재방문·diff | `--loops`·`--depth` 격자, 배치 `fcl eval`·compare | 학습된 판정 trace·선택적 조절 분해 | `export`/`import`, 세션 간 store | 같은 CLI + 외부 consumer가 쓰는 같은 session 프로토콜 | 기반 지정·stream 투입·checkpoint probe·발견 곡선·판정(가칭 `fcl et`, [17-einstein-test.md](/home/jimmy/repos/full-continual-learning/docs/17-einstein-test.md) §11) |
| 외부 consumer·agent 연결 | 없음(미약속. `agent` arm은 대조군의 정보 사용 방식이다) | 없음(미약속) | 없음(미약속) | 없음(미약속) | 없음(미약속. 방식·진입 조건은 P4 종료 재검토에서 결정, D-11) | codex·prime agent 실제 연결(진입 조건 §7) | P5에서 연결한 것 유지 |
| self-evolution 루프 | 수동: 후보 manifest 서식·실험 원장·evaluator 권한 분리(arm 설정도 arm manifest hash로 고정) | 수동 유지(세 군 arm manifest) | v1: 봉인 manifest + 독립 evaluator 프로세스 + 후보 archive, 후보 제안·승인은 사람 | v2: 승인된 예산·search space 안에서 후보 생성 자동화(D-10), 같은 예산의 random·sweep 대조 | search space에 Sleep recipe 포함(승인 시) | 운영 승격 gate와 연결, 루프의 추가 가치 재검증 | 봉인 뒤에는 후보·기준·대조를 바꾸지 않는다 |
| benchmark family ([08-evaluation.md](/home/jimmy/repos/full-continual-learning/docs/08-evaluation.md) F01–F21) | TR-1B의 과제 종류(단순 회수, 여러 조각의 결합, 나중 정보의 수정, 구조가 같은 새 사례). family 번호와의 대응은 [08-evaluation.md](/home/jimmy/repos/full-continual-learning/docs/08-evaluation.md) §11의 표가 정한다(단순 회수에 맞는 family는 아직 없다. D-68) | F01·F02·F03·F05·F06 | + F11(고정 depth), F07 최소(동일 root 재전송·틀린 generated 해석) | + F04·F09, F08 일부, F13·F18·F19·F20 | + F10·F12 | + 자연어 표면 변이, F08 전체 | ET 지표(발견 곡선·특이성·입력 내재 대비 초과) |
| 결과 등급 상한 | 계약 1, 기준선 2(조건을 채운 주장만 3 시도) | 2 개발 pilot | 3 한정 확증 | 3 | 3 | 4 (운용은 관측한 coverage 안에서 5) | 3 (4는 OPEN) |
| 논문 | PAPER-0 | PAPER-1 | PAPER-2 | PAPER-3 | PAPER-4 (그 직후에 선택 논문 PAPER-0b. 가정: D-69 (b)) | PAPER-5 | PAPER-6 |

**행 이름의 이전 판 대응 (PROPOSAL).** [16-ideal-blueprint.md](/home/jimmy/repos/full-continual-learning/docs/16-ideal-blueprint.md) §8.3처럼 이 표의 행을 이름으로 가리키는 문서를 위해 2026-11-18판의 행 이름이 어디로 갔는지 적는다.

| 2026-11-18판의 행 | 2026-12-02판의 행 |
|---|---|
| retrofit 범위: sequence memory | HOPE 기제: 자기 수정 기억(NMM)과 CMS level |
| retrofit 범위: FFN→CMS | HOPE 기제: 자기 수정 기억(NMM)과 CMS level |
| schema/binding 상태와 관찰 | schema 상태 관찰과 인과 개입 |
| 빠른 쓰기 gate (무엇·어디·얼마나·언제) | context switch: 동화·조절·형성 판정(선택적 조절은 P3) |
| 정정·accommodation | context switch: 동화·조절·형성 판정(정정 = 조절), context switch: 되묻기와 형성(새 schema)(새 구조 = 형성) |
| 깊이·recursion·controller | system 1/2: loop·depth 배분, context switch: 동화·조절·형성 판정 |
| Sleep·공고화 | Sleep·공고화 |
| 대조군 | 대조군 |
| 망각·보존 평가 | 망각·보존 평가 |
| 표면/구조 평가 | 표면/구조 평가 |
| 계산량 측정 | 계산량·장부 측정 |
| 상태 저장·재시작·외부화 | 상태 저장·재시작·삭제, schema store: 세 층과 내리기·올리기 |
| 사용자 인터페이스(CLI) | 사용자 인터페이스(CLI) |
| 외부 consumer·agent 연결 | 외부 consumer·agent 연결 |
| self-evolution 루프 | self-evolution 루프 |
| benchmark family | benchmark family |
| 결과 등급 상한 | 결과 등급 상한 |
| (새 행) 발견·통찰 | 시험 TR-2 (ET 사다리). 발견 feature의 학습 모듈 배치는 D-27 |
| (새 행) ET 단 | 시험 TR-2 (ET 사다리) |
| (새 행) NP 대역(NP-0·NP-1·NP-2) | 대조군(`np0`, 선택 `np1`·`np2`). 「대역」이라는 지위는 없앴다 |
| (새 행) 논문 | 논문 |

### 4-1. CRUD 관점 대응

**PROPOSAL.** 사용자가 지속학습의 점검 축으로 든 Update·Delete·Read(Create는 해법 안에서 등장, §1.1 U-T12)를 2026-12-02의 용어(CORE-1·CORE-5)와 위 표의 phase에 대응시킨다. Read는 동화, Update는 조절, Create는 형성에 해당한다. 「accommodation」을 분기·create의 뜻으로 쓰지 않는다(이전 판의 「P3 accommodation」은 이 표의 「형성」이다). 새 arm과 F22·F23은 사용자 결정 전의 후보이며 §6-1·§10에 올렸다.

먼저 P1 Melete 군의 context switch v0가 덮는 CRUD를 적는다. 동화(schema를 올려 쓰기 없이 답한다)는 Read, 조절(올린 schema만 online update)은 Read + Update, 형성(되묻기 뒤 새 schema. 가정(D-57 추천안))은 Read(가장 비슷한 schema) + Create다. system 1/2 v0는 이 셋에 계산량(loop·depth)을 배분하며 CRUD 연산이 아니다. Delete는 덮지 않는다. store는 지우지 않고 내린다(CORE-4의 「단조 증가」를 지우지 않는다는 뜻으로 읽는다. [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §6.3). P4의 Sleep에 의한 정리·병합과 P5의 압축·통합·폐기가 이 읽기와 어떻게 맞는지는 정해지지 않았다(OPEN, docs/20 §9).

| CRUD 연산 | 2026-12-02 용어 | 처음 들어가는 phase와 해상도 | 메커니즘 | 대조 arm | 평가 family와 시험 | 등급 상한 |
|---|---|---|---|---|---|---|
| Read/Activate | 동화 | P1: store 조회(색인 key) → 올리기 → 쓰기 없는 추론(규칙형 판정). P2: 진단용 선택(oracle·random·key). P3: 학습된 문맥 head(전환·조합·보류). P4: 큰 store의 offload/reload. P5: retrieval·migration | store 색인 → 올리기 → 빠른 level 적용 | `hope`(store 없음), `mel-nostore`, `mel-noswitch`; P0의 `rag`·`agent`·`np0`(다른 방식의 Read); P2 random 선택; P3 novelty-only·learned early exit; 판정 oracle(진단 상한) | F01·F02·F03, F04·F09·F15·F19, F12, 제안 F23. TR-1B, B1 | P1 2 → P3 3 → P5 4 |
| Update(in-place) | 조절 | P1: 올린 그 schema만 online update, 정정은 국소 갱신. P2: 쓰기 예산 격자, 「어디」(layer·level), 보호 영역 대조. P3: 선택적 조절(무엇·어디·얼마나·언제의 분해). P4: 「언제」 = Sleep 공고화 | Titans식 surprise write, 선택적 쓰기 gate, fast → slow replay | `mel-alwayswrite`, `mel-noswitch`, `mel-untrained`, `mel-nostore`; P2 slow 동결 대 fast만 쓰기·random gate; P3 surprise-only gate; P4 replay-only. TR-1A의 Transformer 학습 조건 | F01·F02·F03·F05·F06, F07, F09, F10. TR-1B·TR-1A, B2 | 2 → 3 |
| Create(새 schema 할당·분화) | 형성 | P1: 되묻기 뒤 사용자의 답이나 추가 경험으로 새 schema를 store에 더한다. 가정(D-57 추천안). P3: 학습된 형성 판정, branch(가장 비슷한 schema에서 가르기, D-25), 트리거 해석 비교(검색 실패 대 구조적 새로움, N-4) | 새 low-rank 단위의 할당, 가장 비슷한 schema에서 시작하는 분기 | `mel-noask`(되묻기 없이 바로 답·create), `nocreate`(조절만), `always-create`, `random-create`, `oracle-create`(진단 상한) | F04·F18·F19. B3·B4, 형성의 평가 | P1 2, P3 3. 「분화 성립」 선언 금지 |
| Delete/Retain(기능적 망각/보존) | (해당 없음) | 측정: P1 최초 과제 재평가·ABA·원능력 probe, P2 savings·용량 제한 망각 곡선. 정책: P4 offload/reload·Sleep 정리·병합, P5 압축·통합·폐기 | offload → 정리·병합 → (P5) 압축·폐기, 기능 손실 추정 | replay-only, offload-only, 최근성·빈도 eviction, P5 압축·폐기 | F05·F06(측정), F10·F12, 제안 F22. TR-1B의 긴 horizon | P1–P3 측정만, P4 3, P5 4. 「삭제 완전 보장」·「무제한 무망각」은 쓰지 않는다 |
| (구분) source 삭제 | (해당 없음) | P0 외부 기억 한정 → P1-T13(Sleep 이전 state 한정) → P4 측정만 → P5 검증한 범위 | source 원장 철회 + 남은 source replay 재구성 | 삭제 동등성(자기 비교) | Contract·Product | Sleep 이전 state 한정 |

context switch 사다리와의 대응: [05-integrated-architecture.md](/home/jimmy/repos/full-continual-learning/docs/05-integrated-architecture.md) §4의 문맥 head(q^-)는 Read(동화의 schema 선택), 쓰기 gate와 level별 쓰기 허용 u는 Update(조절), 조합·분화 head는 Create(형성)에 해당한다. Delete/Retain에는 대응 head가 없고 Sleep·offload 일정이 맡는다. 두 가지 「삭제」의 구분은 [07-state-and-storage.md](/home/jimmy/repos/full-continual-learning/docs/07-state-and-storage.md) §7을 따른다. 배치가 정해지지 않은 항목(Delete/Retain 정책의 첫 phase 등)은 §10의 결정에 있다(N-3).

## 5. Phase별 계획

**PROPOSAL.** 모든 phase를 같은 라벨 줄로 쓰고 가까운 phase일수록 상세하다. P0(시험대)는 요약을 쓰고 작업 단위와 gate 상세는 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §9가 쓴다. P1은 작업 묶음까지, P2~P6(ET)는 목표와 종료 gate 중심으로 짧게 쓴다. UJ0~UJ6(User Journey)은 phase별 데모 시나리오, 곧 전체 여정의 이름이며 뒤 phase의 회귀 gate가 된다(§6). 모든 phase의 종료 gate는 다섯 항목이다: (1) 실제 인터페이스·실제 의존성 E2E, (2) 앞 phase 데모 시나리오 전부의 회귀, (3) 자동 테스트(Contract), (4) 효용 readout의 결과 상태와 등급, (5) self-feedback(B07 세 질문과 capability 표 재검토, §11). 종료 선언은 다섯 항목이 모두 기록된 뒤에 한다.

**UJ 번호 (2026-12-02).** UJ0은 P0(시험대)의 여정으로 다시 정의했다(단계 번호는 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §2가 ①부터 새로 붙인다). 2026-11-18판의 UJ0(UJ1 ①–⑩의 NP arm 실행에 ⑪ Sleep, ⑫ 발견 run, ⑬ ET-3p run, ⑭ 보고서를 더한 것)은 더 이상 쓰지 않는다. UJ1은 2026-11-12판의 ①–⑩에 「schema 내리기·올리기」, 「찾지 못한 문맥에서 되묻기」, 「Sleep 한 번」을 더해 다시 번호를 붙였다(아래 P1 절의 대응). UJ2~UJ5는 새 phase 주제로 다시 썼고 UJ6은 2026-11-18판의 정의를 유지한다.

### P0(시험대) — 추론 시점 시험(TR-1B)의 시험대와 Transformer 방식 대조군

**이름 주의:** P0(시험대)는 2026-11-18판의 P0(NP)(무학습 비모수 POC, System ONE-NP)를 D-49(USER 2026-12-02)로 다시 정의한 것이다. experiments/phase0의 「Synthetic Phase-0」(ARCHIVE, 통합 모델 PoC가 아님), research/2026-11-09의 추적 우선순위 「P0–P2」, 옛 로드맵(11-09 커밋)의 P0(연구 계약), 옛(11-03) P0와 **무관**하다(§9). 이 절은 phase 정의·종료 gate의 틀·상한만 쓴다. 제품 정의와 UJ0의 단계, 시험 재료, arm 정의, 재는 값, 모델 두 층, 검증 목록 V0, 실행 행렬, 작업 표와 gate 상세, P1 접점은 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md)가 소유한다(§2~§10).

- **목표**: 학습 없이(gradient 0회) frozen 공개 가중치 LLM으로 TR-1B를 실제 `fcl` CLI에서 끝까지 돈다. 정해진 분량의 정보 D를 시간순으로 넣고, 마지막에 과제 Q를 주고, 채점한다. Transformer 방식 대조군(정보 없음 `base`, 그대로 다 쓰기 `ctx-full`, compaction `ctx-compact`, agent 없는 검색 `rag`, 도구를 가진 loop `agent`, 그리고 가장 강한 형태로 비모수 schema 기억 `np0`)을 완성하고, 분량과 과제 종류에 따른 기준선 곡선을 만든다. 이 시험대와 대조군을 P1 이후의 모든 phase가 같은 CLI로 다시 쓴다. §2의 뼈대(프로세스 경계, session 프로토콜, state store, 분리된 evaluator, 증거 원장)가 여기서 처음 실제로 선다.
- **근거**: **USER:** CORE-3c의 추론 시점 비교(재는 값: LLM 호출 수, 호출마다의 context 길이, e2e 시간, 총 사용 token, 과제 달성 정도), D-49 (a)(2026-12-02), 2026-11-18의 「모델 학습없이 non parameter 기반의 무언가로 POC검증을 먼저 해보자」. **PROPOSAL:** 2026-11-22 기록 A1·A2(같은 정보에서의 성능과 turn 비용)와 §3의 장부 계약을 TR-1B에 쓴다. **ARCHIVE:** Melete의 교훈(단순 대조군인 사례 기억이 강했다) 때문에 대조군을 가장 강한 형태로 먼저 세운다.
- **데모 시나리오**: **UJ0** (실제 `fcl` CLI, 실제 frozen 공개 가중치). 세션 시작(`--group transformer --base <모델 id> --arm <방식>`) → 정보 D를 시간순으로 투입 → 마지막 과제 Q → 채점과 보고(다섯 값의 장부, 결과 상태와 등급 필드) → arm을 바꿔 반복하고 한 보고서에 나란히 → 저장, runtime 종료, 재시작, 복원 → 정보의 수정·삭제 뒤 재평가. 단계 번호와 명령은 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §2.
- **넓이 변화**: (기준선) Transformer 군의 정보 사용 방식 arm 전부, 정보 분량 축(context 한도 안·한도 근처·한도 초과), 과제 종류 넷(단순 회수, 여러 조각의 결합, 나중 정보가 앞 정보를 고친 경우, 구조가 같은 새 사례), 모델 두 층((i) 강한 frozen LLM 8B급 = 제품 기준선 (ii) P1의 기반과 같은 모델 = 같은 기반 기준선. (ii)는 135M급과 지시를 따르는 1.7B급 이상의 두 후보를 하나로 고르지 않고 둘 다 쓰되 어느 칸이 달라지는지 밝힌다. 그 크기에서 되지 않는 방식은 「해당 없음」과 이유를 적는다. D-55). 인터페이스는 CLI뿐, 단일 사용자·단일 writer.
- **깊이 변화**: (기준선) 시험대의 계약(결정성, 누수, 예산·장부, 저장·복원), 다섯 값과 추가 장부(저장 증가, 색인 비용, 도구 호출)의 정의, e2e 시간의 두 구간(가정(D-53 추천안)), 정보 원천의 dev/봉인 분할과 누수 점검, 사전 명세·봉인.
- **성립하는 보장**: Contract·Product 범위만. 시계 분리, 재전송 idempotency, 원자적 commit, 재시작 동등, 모델 revision mismatch 거부, 정보 삭제 동등, 누수 audit(oracle 비노출), 장부 일치(어긋난 실행은 INVALID), 가중치 hash 불변, context 한도 초과의 기록(「불가」로 적고 조용히 자르지 않는다). 사용자는 host에서 UJ0 전체를 끝까지 재현할 수 있다. Efficacy는 V0의 결과 상태를 기록하는 데까지이며 PASS를 보장하지 않는다.
- **상한**: 계약 1, 기준선 2(주장 단위로 §3의 등급 3 조건을 채우면 3 시도). §3 보충 1에 따라 「실제 갱신」은 「실제 LLM 호출과 실제 외부 기억 쓰기」로 읽는다(D-17의 새 읽기, 사용자 확인 대기). 쓸 수 없는 말: Melete·HOPE에 관한 어떤 효과, 「schema가 형성됐다」, 「통합 모델이 필요하다」, 다른 기반 사이의 architecture 비교.
- **종료 gate**: (1) **실제 인터페이스·실제 의존성 E2E:** 실제 `fcl` CLI, 실제 frozen 공개 가중치 LLM, 실제 외부 기억 쓰기, 실제 디스크 저장, 실제 runtime 재시작으로 UJ0 전체를 host에서 `agent`·`np0`와 나머지 대조 arm으로 끝까지 실행한다(자동 E2E 스크립트, 증거 원장에 기록). host에서 재현할 수 있어야 하고 runcrate는 대량 readout 전용이다. mock만으로 돈 결과나 분리된 module 시험만 통과한 상태는 완료가 아니다. (2) **앞 phase 회귀:** 없다(첫 phase). 이 UJ0이 뒤 모든 phase의 회귀 gate가 된다. (3) **자동 테스트:** 위 「성립하는 보장」 전부, manifest 봉인 검사, 등급 문구 검사기. (4) **효용 readout 상태:** 판정 대상 주장은 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §7의 V0(V0-18부터)를 가리키며 여기서 다시 쓰지 않는다. 결과 상태와 주장별 등급이 보고서에 있어야 한다. 봉인된 sealed readout을 포함할지는 D-18이다. PASS가 아니면 §7의 분기를 따르고 사용자에게 보고해 결정을 받는다. (5) **self-feedback.** 어떤 E2E, 어떤 계약 테스트, 어떤 readout인지의 상세는 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §9다.
- **미루는 것**: 모든 gradient 학습, HOPE 기제와 Sleep(P1), 세 기제(P1), 2026-11-18판 P0(NP)의 범위였던 Sleep-NP·발견 run(ET-0)·ET-3p run·suite S-B·S-C·S-D(이월 설계, [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §11. ET-0 도구는 P1~P2, ET-1은 P3~P4, ET-3p는 P4. 가정(D-48 추천안)), 외부 agent 연결(P5), 다중 사용자·동시 writer.
- **작업 단위와 P1 작업의 재사용**: P0의 작업 표(P0-T22부터), 실행 행렬(R17부터), 절삭 순서는 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §8·§9가 소유한다. 아래 P1의 작업 가운데 T01(용어·시계·source 경계)·T02(평가)·T03(장부·대조군)·T06(정보 원천과 세계 생성기)·T07(뼈대 E2E)·T10(상태 계약)·T12(평가 harness)는 P0(시험대)가 먼저 구현하고 P1이 다시 쓴다(2026-11-18판과 같은 구성. P1은 세 군에 필요한 추가분만 더한다). 정보 D의 선택은 D-56이다. 호스트 메모리 압박 때문에 무거운 실행은 한 번에 하나씩 직렬로 돌린다.

### P1 — Melete MVP: HOPE(Sleep) 군과 Melete 군이 같은 시험대에서

- **목표**: 소형 pretrained 모델(D-55)에 HOPE의 기제(Titans식 자기 수정 기억과 갱신 빈도가 다른 CMS level)와 Sleep을 얹어 HOPE(Sleep) 군을 만들고, 그 위에 세 기제 v0를 얹어 Melete 군을 만든다. schema store v0는 context마다 빠른 level이 바뀐 양을 low-rank 변화량으로 떼어 저장하고(가정(D-51 추천안 (i))) 상주·내린 것·보관의 세 층 사이에서 실제로 내리고 올린다. context switch v0는 규칙형으로 동화·조절·형성을 판정하고, 찾지 못하면 되묻는다. system 1/2 v0는 경우에 따라 loop 수와 depth를 규칙으로 달리한다. 세 군(Transformer, HOPE(Sleep), Melete)이 같은 CLI, 같은 기반, 같은 시험대(P0)에서 돌고, 같은 기반의 TR-1B 비교가 주 판정이다(가정(D-48 추천안)). TR-1A는 공통 checkpoint 위의 추가 학습 비교로 얇게 한다(가정(D-52 추천안)). 효용(Efficacy)은 사전 명세 readout의 상태를 기록하는 데까지가 P1이다.
- **근거**: **USER:** CORE-1~6과 출발점(2026-12-02), D-50 (a), 세 군의 비교(U-T16, 2026-11-22), B02·B05·B11·B14·B16·B17(§1.1). **LITERATURE:** HOPE(Nested Learning, catalog A02)와 Sleep(「Language Models Need Sleep: Learning to Self-Modify and Consolidate Memories」, catalog A03). 2026-12-02의 검색 요약 수준 조회에서 둘 다 공식 코드와 가중치를 찾지 못했다([20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §6.1). 2026-11-22 기록 §2는 Sleep 논문의 표에 Transformer에 Sleep을 적용한 조건도 있다고 정리했다(Sleep은 HOPE 전용이 아니다). Mixture-of-Recursions(A09), Mixture-of-Depths(A08), looped Transformer(A06). [2026-11-11-sbl-fulltext-review.md](/home/jimmy/repos/full-continual-learning/research/2026-11-11-sbl-fulltext-review.md) §4.1(같은 예산의 고정·무구조 대조), §4.4(망각·표면/구조·계산량), §5 DQ3·DQ6·DQ7. **ARCHIVE:** SmolLM2-135M-Instruct는 Melete E5에서 host CPU로 실행한 이력이 있다([2026-10-07-e5-self-feedback.md](https://github.com/jimmylegendary/melete/blob/1d95136c3a64580ec25bc588c96c191eecb85b41/docs/implementation/records/2026-10-07-e5-self-feedback.md)). Melete의 제품 P1도 실제 CLI·실제 LLM의 E2E를 종료 gate로 삼았다([2026-10-15-neural-judgment-roadmap.md](https://github.com/jimmylegendary/melete/blob/1d95136c3a64580ec25bc588c96c191eecb85b41/docs/superpowers/plans/2026-10-15-neural-judgment-roadmap.md)). **PROPOSAL:** 아래 전부.
- **P1의 실제 일**: **PROPOSAL (정보 원천은 OPEN, D-56·D-03).** P0(시험대)의 정보 D와 과제 Q를 그대로 쓰고, 같은 원천에서 작은 관계 구조 세계의 경험을 자연어로 렌더링해 조절·되묻기·재방문을 시험한다. 기본 후보는 2026-11-12판과 같은 「역할–결과 규칙 세계」(조건 A·B에 따라 같은 동사 표면이 다른 결과 규칙을 갖는 세계)다. 규칙 문장은 주지 않고 경험(관측 사례)만 준다(induction 조건. 2026-11-22 기록 §5의 teaching 조건은 B1의 보조로만). 개체 이름은 nonce로 바꾸고 표면 template은 학습용과 평가용 paraphrase를 분리한다. 질의는 「이 조건에서 어떤 결과·판단이 맞는가」이며(B16) 미래 결과 예측 정확도가 아니다.
- **데모 시나리오**: **UJ1** (실제 `fcl` CLI, 실제 가중치, `--group melete`를 중심으로 같은 시나리오를 세 군에서). ① 세션 시작: 군·기반 revision·arm·state 버전·재현 수준 태그가 표시된다 → ② 경험 입력: 정보 D와 관계 구조 세계의 관측 k개(k = 1/3/10)를 시간순으로 넣는다. 입력마다 context switch v0가 경우를 판정하고 쓰기가 실제로 일어난다 → ③ 상태 변화 관찰: `fcl diff`가 level·module별 변화량, store 항목, 시계, write 수를 보이고 같은 probe 질문의 응답이 전/후로 비교된다 → ④ 새 개체 질문: 응답마다 결정 trace(경우, 신호값, 올린 schema, loop·depth, 예산)가 보인다 → ⑤ 반례·정정: 규칙에 맞지 않는 사례를 주면 찾은 schema가 online update된다(조절) → ⑥ 최초 과제 재평가: 정정 전에 처음 평가한 질의 묶음을 다시 던져 망각을 잰다 → ⑦ 이전 조건 재방문: 조건 A→B→A에서 A의 질의를 수정 없이 다시 던진다(ABA) → ⑧ schema 내리기·올리기: `fcl store`로 B 동안 A의 schema가 host DRAM이나 디스크로 내려간 것을 보고, A로 돌아올 때 올라오는 것과 적재 지연을 본다 → ⑨ 찾지 못한 문맥에서 되묻기: store에 맞는 schema가 없는 문맥을 주면 「잘 모른다는 표시, 가장 비슷한 schema에 근거한 추정, 확인 질문」으로 답하고, 사용자가 답하거나 경험을 더 주면 새 schema가 store에 더해진다(가정(D-57 추천안)) → ⑩ Sleep 한 번: `fcl sleep` 뒤 같은 probe를 다시 던진다(경험 후 대 경험 + Sleep 후) → ⑪ 저장 → runtime 프로세스 종료 → 재시작 → 복원(store의 세 층 포함) → 같은 질문에 같은 응답 → ⑫ source 삭제: 특정 경험 source를 철회·재구성하고 그 효과가 사라졌는지 본다(Sleep 이전 state 한정) → ⑬ 같은 시나리오를 `--group`·`--arm`만 바꿔 HOPE(Sleep) 군, Melete 절제 arm, 같은 기반의 Transformer 방식 arm으로 반복하고 TR-1B의 다섯 값과 함께 한 보고서에 나란히 놓는다(등급 2 표기).
  - **2026-11-12판 UJ1과의 대응:** ①–⑦은 같은 뜻이다(②와 ④에 경우 판정과 trace가 더해졌다). 옛 ⑧(저장·재시작·복원)은 ⑪, 옛 ⑨(source 삭제)는 ⑫, 옛 ⑩(arm 바꿔 반복)은 ⑬이다. ⑧·⑨·⑩이 새 단계다.
- **넓이 변화**: 세 군의 E2E(같은 기반), HOPE 기제(일부 layer의 NMM, CMS level 1~2개), Sleep 한 번, 세 기제 v0, 구조 family 1종과 표면 lure, 소형 기반 1~2종(D-55), loop·depth는 경우별 r ∈ {1,2}, 단일 사용자·단일 writer, CLI뿐. arm은 아래 정의표.
- **깊이 변화**: (P1이 첫 학습 해상도) 쓰기는 Titans식 surprise write 하나와 쓰기 gate, 판정은 두 임계값의 규칙, 되묻기는 정해진 응답 형식, store는 low-rank 단위의 내리기·올리기, Sleep은 논문 절차를 옮긴 범위(재현 수준 표시), 평가는 TR-1B 다섯 값 + 2×2 표면/구조 + 최초 과제 재평가·ABA의 망각 측정 + 원능력 probe + 사전 명세 readout, TR-1A는 공통 checkpoint 위의 추가 학습 비교, 저장은 bundle v0·원자적 commit·replay 삭제, 계산은 경우별 측정만.
- **성립하는 보장**: Contract·Product 범위만. (1) 같은 입력 재전송은 같은 root로 한 번만 반영된다. (2) 시계(경험·token·recursion·optimizer·sleep·wall)가 분리 기록되고 내부 loop·replay·Sleep은 새 evidence로 세지 않는다. (3) commit은 원자적이고 재시작 전후 같은 snapshot에서 응답이 허용오차 안에서 같다(store의 세 층 위치 포함). (4) 모델 revision이 다르면 복원을 거부한다. (5) 삭제 뒤 state는 그 source 없이 같은 순서로 재생한 state와 허용오차 안에서 같다(Sleep 이전 state 한정). (6) 모든 군과 arm이 같은 CLI·같은 실제 경로·같은 단위의 장부로 돌고 예산이 어긋난 실행은 INVALID다. (7) evaluator 전용 oracle은 learner에 노출되지 않는다. (8) 내린 schema를 다시 올리면 내리기 전과 허용오차 안에서 같다. (9) 조절은 올린 그 schema만 바꾸고 다른 schema의 bytes는 그대로다. (10) 판정이 형성일 때 응답은 세 요소(잘 모른다는 표시, 가장 비슷한 schema에 근거한 추정, 확인 질문)를 갖는다(형식 검사). (11) Sleep 전후의 state version 계보가 남는다. 사용자는 CLI에서 UJ1 전체를 끝까지 수행할 수 있다. Efficacy는 「사전 명세 readout의 상태를 기록한다」까지만 보장하며 PASS를 보장하지 않는다.
- **상한**: 등급 2(개발 pilot: 합성·단일 구조 family·소형 기반·제한 seed·부분 retrofit·부분 재현). 사전 명세 readout이 PASS여도 「schema 이득」·「개선」·「일반화」·「빠른 판단」·「계산 절감」이라 쓰지 않는다(등급 3부터). 「schema가 형성됐다」는 쓰지 않는다(B Schema의 인과 증거 전, §3 문구 규칙 6). HOPE(Sleep) 군을 원본 HOPE·Sleep의 재현이라고 부르지 않고 재현 수준 태그를 단다. context switch v0와 system 1/2 v0는 dev에서 정한 임계값 규칙이므로 「학습된 schema 판단」·「적응 계산」이라 쓰지 않는다. Sleep 한 번의 결과로 「공고화 효과」를 주장하지 않는다(SE 대 SES의 판정은 P2·P4). 같은 기반에서 되지 않는 Transformer 방식(예: 소형 기반의 `agent`)과의 비교는 P0 층 (i)의 참고선이며 통제된 비교가 아니다(§1.3). 부분 layer 결과를 all-layer 성공으로 확대하지 않는다. P1-T05·T17·T18에서 HOPE 기제나 Sleep의 일부가 재현되지 않으면 그 부분을 「없음」으로 남기고 문구에 밝힌다. 형성 경로의 v0(가장 비슷한 schema에 근거해 추론하고 되묻는 규칙, r = 2)는 탐색의 출발점이며, 형성 때의 판단과 forward pass가 정해졌다고 쓰지 않는다(CORE-6이 「해보면서 결정」으로 열어 둔 항목이다). host의 종료 gate에는 GPU가 없으므로 거기서 보이는 내리기·올리기는 runtime 프로세스 안의 활성 영역, 별도의 host 메모리 저장소, 디스크 사이의 실제 이동이다(가정(D-59 추천안 (a))). GPU 메모리에서 host DRAM으로 내리는 것의 수행과 지연은 GPU가 있는 장치의 run에서만 재고, host gate의 결과로 「GPU 상주 schema의 DRAM offload」를 주장하지 않는다.
- **종료 gate**: (1) **실제 인터페이스·실제 의존성 E2E:** 실제 `fcl` CLI에서 실제 pretrained 가중치·실제 test-time 쓰기·실제 store 내리기·올리기·실제 Sleep 한 번·실제 디스크 저장·실제 runtime 프로세스 재시작으로 UJ1 전체를 `mel-full`, `hope`, `hope-nosleep`, Melete 절제 arm, 같은 기반에서 되는 Transformer 방식 arm으로 끝까지 실행한다(자동 E2E 스크립트, 증거 원장에 기록). ⑨의 사용자 답은 사전에 쓴 대본 입력으로 공급할 수 있다(가정(D-60 추천안 (a)). 사용자가 (b)를 고르면 사람이 직접 답한 실행만 E2E 증거로 센다). host에서의 「store 내리기·올리기」가 무엇을 뜻하는지는 위 상한에 적었다(가정(D-59 추천안 (a))). mock-only 결과와 분리된 module 테스트만 통과한 상태는 완료가 아니다. (2) **앞 phase 회귀:** UJ0 전부를 최신 코드로 다시 돈다(Transformer 방식 arm, 같은 CLI). (3) **자동 테스트:** 위 「성립하는 보장」 (1)–(11), 함수 보존(HOPE 기제를 얹은 직후 출력이 기반과 허용오차 안에서 같다), manifest 봉인 검사, 판정이 관측 state에만 근거한다는 검사, 재현 수준 태그가 모든 결과에 있다는 검사가 전부 PASS한다(Contract). (4) **효용 readout 상태:** P1-T15의 결과 상태와 등급 2 보고서(TR-1B 같은 기반 세 군 비교, TR-1A 얇게). B Schema의 B1·B2와 ET-0 도구는 탐색 기록이다. PASS가 아니면 P2 진입 대신 §7 분기를 따른다. (5) **self-feedback:** B07 세 질문과 capability 표 재검토(§11).
- **미루는 것**: r > 2의 loop·depth 격자와 경우별 계산 배분 곡선(P2), 학습된 판정·halting·선택적 조절의 분해(P3), store 규모·세션 간·외부화와 Sleep에 의한 정리(P4), 외부 agent 연결(P5), 두 번째 기반·자연어 혼합 도메인과 같은 기반의 agent 대조(P5. P1에서 1.7B급 기반을 병행할지는 D-55), 자동 self-evolution 루프, 다중 사용자·동시 writer, ET의 판정(가정(D-48 추천안)), TR-1A의 작은 규모 처음부터 학습(D-52 (b)를 택할 때만).

**P1의 arm 정의표 (PROPOSAL. 이름은 가칭, MD-1202-C).** `hope-`·`mel-` arm은 이 문서가, P0의 Transformer 방식 arm은 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §4가 정의한다. 모든 arm은 같은 기반 checkpoint, 같은 정보 D, 같은 장부 단위를 쓴다. 정확한 정의와 예산 일치 규칙은 P1-T03에서 결과를 보기 전에 봉인한다.

| 군 | arm | 정의 | 무엇을 가르나 |
|---|---|---|---|
| Melete | `mel-full` | HOPE(Sleep) + schema store v0 + context switch v0(되묻기 포함) + system 1/2 v0 | 대상 |
| Melete 절제 | `mel-nostore` | store 없음: 빠른 level 하나를 계속 갱신한다. 단위 분리·내리기·올리기가 없고, 판정과 loop 규칙은 그 하나의 state에 대해 돈다 | schema 단위로 나눠 저장하는 것의 기여 |
| Melete 절제 | `mel-noswitch` | 판정 없음: 모든 입력을 조절 경로(가장 가까운 schema를 올려 update)와 그 경로의 loop·depth로 처리한다. 되묻기·형성이 없다 | 세 경우 판정의 기여 |
| Melete 절제 | `mel-alwayswrite` | 판정은 하되 쓰기 gate를 끄고 모든 경우에 예산이 허용하는 만큼 쓴다(동화에서도 쓴다) | 동화에서 쓰지 않는 것의 기여 |
| Melete 절제 | `mel-fixdepth` | 경우와 무관하게 같은 loop·depth(조절 경로의 값)를 쓴다 | system 1/2 v0의 계산 배분의 기여 |
| Melete 절제 | `mel-nosleep` | Sleep을 하지 않는다 | Melete 안에서 Sleep의 기여 |
| Melete 절제 | `mel-untrained` | 같은 모듈·같은 쓰기 예산이지만 retrofit 모듈의 outer loop 학습을 하지 않는다(초기화 그대로) | 학습된 구조 parameter의 기여 |
| Melete 절제(선택) | `mel-noask` | 형성 경우에 되묻지 않고 가장 비슷한 schema로 바로 답하며 새 schema를 곧바로 만든다 | 되묻기의 비용과 이득(§7의 「되묻기가 과도할 때」). `mel-full`이 되묻기 뒤에 새 schema를 만드는 순서는 가정(D-57 추천안)이다 |
| 진단 | `mel-oracle` | evaluator가 맞는 schema를 알려 준다. 승패 비교에서 제외한다 | 판정의 상한 |
| HOPE(Sleep) | `hope` | 기반 + 자기 수정 기억(NMM) + CMS level + Sleep. store·판정·경우별 loop가 없고 depth는 r = 1 | Melete 세 기제의 기여(같은 기반의 중간 대조군) |
| HOPE(Sleep) | `hope-nosleep` | `hope`에서 Sleep을 뺀 것 | HOPE 안에서 Sleep의 기여 |
| Transformer (TR-1B) | `base`, `ctx-full`, `ctx-compact`, `rag`, `agent`, `np0` (선택 `np1`·`np2`) | 같은 기반에서 P0(시험대)의 정의대로 돈다. 그 기반에서 되지 않으면 「해당 없음」과 이유를 적는다 | Transformer 방식 대비 |
| Transformer (TR-1A, 가칭) | `ft-full`, `ft-lora`, `ft-replay` | 같은 공통 checkpoint에서 정보 D로 전체 미세조정, low-rank 적응, replay를 섞은 미세조정. 가정(D-52 추천안 (a)) | 배포 전 학습의 비교 |

**2026-11-12판 P1 arm과의 대응 (PROPOSAL).** 2026-11-12판 P1은 `full`과 대조 6개(`fixed`, `flat`, `always`, `noctl`, `ctx`, `base`)를 두었고, 2026-11-18판은 NP arm(`np0`·`np1`)을 대조로 더했다.

| 2026-11-12·11-18판 arm | 이전 정의 | 2026-12-02판 arm | 비고 |
|---|---|---|---|
| `full` | 대상 retrofit 모델 + 규칙형 controller v0 | `mel-full` | HOPE(Sleep)와 세 기제 v0가 더해졌다 |
| `fixed` | 같은 모듈·같은 write 예산, 구조 파라미터를 학습하지 않음 | `mel-untrained` | 이름이 겹치지 않게 바꿨다(`mel-fixdepth`는 다른 뜻이다) |
| `flat` | 같은 용량·같은 write 예산의 단일 평면 fast memory, 레벨·역할/조건 분리 없음 | `mel-nostore` | CMS level의 분리는 `hope`와의 비교가 가른다 |
| `always` | write gate를 끄고 예산이 허용하는 만큼 항상 씀 | `mel-alwayswrite` | 같은 뜻 |
| `noctl` | controller v0 없이 모든 질문을 learn 경로·r = 1로 처리 | `mel-noswitch` | 옛 learn 경로 = 조절 경로. 깊이를 고정하는 부분만 따로 가르려면 `mel-fixdepth` |
| `ctx` | 경험을 prompt에 넣은 같은 base | `ctx-full`(Transformer 군) | 같은 기반에서 돈다 |
| `base` | 경험 없이 직접 응답 | `base`(Transformer 군) | 같은 뜻 |
| `np0`·`np1` (2026-11-18판) | NP arm을 P1의 base로 다시 돌린 영구 대조군 | `np0`(선택 `np1`)(Transformer 군) | 「대역」이 아니라 Transformer 방식 대조군이다. 소형 기반에서 성립하지 않으면 「해당 없음」 |
| (없음) | | `hope`, `hope-nosleep`, `mel-fixdepth`, `mel-nosleep`, `mel-noask`, `mel-oracle`, `ft-full`, `ft-lora`, `ft-replay` | 새 arm |

**P1 작업 묶음 (PROPOSAL).** 앞쪽은 spike와 계약이고, 그 다음 뼈대 위에 세 군의 runtime을 연결한 뒤 해상도를 올리고 판정으로 닫는다. 번호 T01~T16은 2026-11-12판의 번호를 유지하고 새 일은 T17부터다. 「P0 먼저」는 P0(시험대)가 먼저 구현하고 P1이 다시 쓰는 작업이다([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §9·§10). 호스트 메모리 압박 때문에 무거운 실행(T04·T09·T15·T24)은 한 번에 하나씩 직렬로 돌린다. 소요 시간과 비용은 [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md)가 가진다.

| 작업 | 제목 | 상태 (2026-12-02) | P0 먼저 | 바뀐 점 |
|---|---|---|---|---|
| P1-T01 | 계약: 용어·시계·source 경계 | 유지 | 예 | sleep 시계와 store 층 위치 필드를 더한다 |
| P1-T02 | 계약: 평가 | 유지(넓어짐) | 예 | TR-1B 형식(정보 D → 과제 Q)과 B Schema B1·B2의 조건을 더한다 |
| P1-T03 | 계약: 장부·대조군 | 뜻이 바뀜 | 예 | arm 정의표가 세 군의 arm(위 정의표)으로 바뀌고 장부가 2026-11-22 기록 §3의 계약을 따른다 |
| P1-T04 | spike: 기반 모델·자원 | 뜻이 바뀜 | 아니오 | 기반 후보 둘(135M급, 1.7B급)을 실측해 D-55의 자료를 만든다 |
| P1-T05 | spike: 최소 retrofit | 유지 | 아니오 | 대상이 HOPE 기제(NMM·CMS level)다 |
| P1-T06 | 정보 원천과 세계 생성기 | 유지(넓어짐) | 예 | P0의 정보 원천(D-56)을 다시 쓰고 관계 구조 세계(D-03)를 더한다 |
| P1-T07 | 뼈대 E2E | 유지 | 예 | `--group hope`·`--group melete`가 같은 뼈대에 들어온다 |
| P1-T08 | HOPE(Sleep) 군 runtime과 `--group` | 뜻이 바뀜 | 아니오 | 2026-11-12판의 규칙형 controller v0는 T20·T21로 갔다. T08은 HOPE 기제와 write engine, 군 전환이다 |
| P1-T09 | retrofit 학습(outer loop) | 유지 | 아니오 | arm별 checkpoint가 세 군 arm을 따른다. deep 경로의 r = 2 적응 학습은 T21로 갔다 |
| P1-T10 | 상태 계약 구현 | 유지(넓어짐) | 예 | bundle에 store 항목(세 층 위치)과 Sleep 전후 version을 더한다 |
| P1-T11 | 관찰과 인과 개입 | 유지 | 아니오 | wrong-schema swap이 store 단위 교체가 된다 |
| P1-T12 | 평가 harness와 보고서 | 유지(넓어짐) | 예 | 세 군 보고서, TR-1B 다섯 값, 같은 기반과 참고선의 구분 표기 |
| P1-T13 | source 수정·삭제(얇게) | 유지(범위 바뀜) | 아니오 | 「fast state 한정」 → 「Sleep 이전 state 한정」(D-62) |
| P1-T14 | 사전 명세와 봉인 | 유지 | 아니오 | controller v0의 두 임계값 → context switch v0의 두 임계값과 system 1/2 v0의 규칙 |
| P1-T15 | sealed readout | 유지 | 아니오 | 대상이 TR-1B 세 군 비교와 TR-1A다(D-07) |
| P1-T16 | 종료 | 유지 | 아니오 | UJ1(새 단계)과 UJ0 회귀 |
| P1-T17 | spike: HOPE(Sleep) 재현 수준 정하기 | 새 작업 | 아니오 | |
| P1-T18 | Sleep v0 | 새 작업 | 아니오 | |
| P1-T19 | schema store v0 | 새 작업 | 아니오 | |
| P1-T20 | context switch v0와 되묻기 | 새 작업 | 아니오 | |
| P1-T21 | system 1/2 v0 | 새 작업 | 아니오 | |
| P1-T22 | Melete 군 통합과 절제 arm | 새 작업 | 아니오 | |
| P1-T23 | TR-1B 연결: 세 군을 시험대 위에서 | 새 작업 | 아니오(P0의 시험대를 씀) | |
| P1-T24 | TR-1A 얇게 | 새 작업 | 아니오 | |
| P1-T25 | B Schema B1·B2 탐색 | 새 작업 | 아니오 | |
| P1-T26 | ET-0 도구 준비(탐색) | 새 작업 | 아니오 | |

없어진 작업은 없다. 2026-11-12판에서 한 작업에 있던 일 가운데 옮겨 간 것은 둘이다: T08의 규칙형 controller v0(→ T20·T21), T09의 deep 경로 r = 2 적응 학습(→ T21).

- **P1-T01 계약: 용어·시계·source 경계.** [07-state-and-storage.md](/home/jimmy/repos/full-continual-learning/docs/07-state-and-storage.md) §1의 시계 필드와 source/root 규칙(같은 입력 재전송 = 같은 root, generated 해석은 observed로 승격하지 않음, 내부 loop·replay·Sleep은 새 evidence가 아님)을 타입과 실패부터 쓰는 테스트 목록으로 고정한다. P0가 먼저 구현한 것에 sleep 시계와 store 층 위치 필드를 더한다. **완료 판정:** 시계 혼동 금지 항목마다 실패하는 테스트가 존재하고 용어 표(동화·조절·형성 포함)가 문서에 있다.
- **P1-T02 계약: 평가.** 세계·history·질의 단위 split([08-evaluation.md](/home/jimmy/repos/full-continual-learning/docs/08-evaluation.md) §7), learner view와 evaluator 전용 oracle 분리, TR-1B 형식(정보 D 투입 → 과제 Q), 조건부 판단 질의, 2×2 표면/구조 설계, 보존 probe(최초 과제 재평가·ABA·원능력), B1·B2 조건(teaching과 induction의 구분), 결과 상태·등급 어휘, manifest 서식을 정한다. query 반복을 독립 표본으로 늘리지 않는다. **완료 판정:** 무정보 learner(상수·무작위 응답)가 evaluator에서 chance 수준이고 oracle 누수 audit이 0건이다.
- **P1-T03 계약: 장부·대조군.** 2026-11-22 기록 §3의 장부(외부 고유 경험 N, 외부 자료 크기, 학습 노출량, 추가 감독, 내부 생성, 계산 C, 저장 S)와 TR-1B의 다섯 값의 단위, 위 arm 정의표, 예산 일치 허용오차를 결과를 보기 전에 정한다. 같은 N 비교와 같은 총 C 비교를 모두 둔다. **완료 판정:** arm 정의표와 허용오차가 hash로 고정되고, 예산이 어긋난 실행을 evaluator가 INVALID로 거부하는 테스트가 있다.
- **P1-T04 spike: 기반 모델·자원.** 기반 후보 둘(135M급, 지시를 따르는 1.7B급 이상. §10-1)로 host CPU와 노트북 GPU에서 forward/backward·test-time write의 메모리·step 시간을 소배치로 실측하고, P0(시험대) 층 (ii)의 결과(어느 Transformer 방식 arm이 그 크기에서 되는가)와 함께 D-55의 판단 자료로 정리한다. Titan-Llama pin(`c60b4efa…`)의 코드를 읽어 라이선스를 확인하며 식에서 재구현하는 경로와 비교한다(D-02). 클라우드 실측은 사용자 비용 승인 뒤에만 하고, 규모와 금액은 [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md)가 가진다. **완료 판정:** 실측 표와 선택 근거가 기록되고 D-01·D-02·D-55가 사용자 결정 요청으로 올라가 있다(결정 전에는 읽기·인용과 재구현 경로로만 진행한다).
- **P1-T05 spike: 최소 retrofit.** 1–2개 layer에 NMM 경로, 1–2개 FFN에 CMS level(함수 보존 초기화 B_j = 0)을 붙여 (i) 초기 출력이 기반과 허용오차 안에서 같은지(함수 보존), (ii) 새 모듈이 freeze되지 않는지(trainable-name 규칙, [05-integrated-architecture.md](/home/jimmy/repos/full-continual-learning/docs/05-integrated-architecture.md) §6), (iii) test-time write가 실제 state를 바꾸는지 확인한다. **완료 판정:** 세 검사가 자동 테스트로 PASS하거나, 실패 원인과 축소 범위(예: NMM 제외, CMS level만)가 사용자에게 보고되고 P1 상한 문구와 재현 수준 태그에 반영돼 있다.
- **P1-T06 정보 원천과 세계 생성기 (D-56·D-03).** P0(시험대)가 구현한 정보 원천과 과제 생성기를 그대로 쓰고, 관계 구조 세계(구조 family 1종 × 개체 이름 pool × 표면 template, 학습용 renderer와 평가용 paraphrase renderer 분리, 규칙 문장 없이 경험만 렌더링)를 더한다. train/dev/sealed의 seed를 분리한다(sealed cohort는 T14 봉인 뒤에 만든다). 찾지 못한 문맥(⑨)을 만들 수 있게 store에 없는 구조의 문맥을 생성기에 둔다. **완료 판정:** seed → 같은 hash로 결정론 재생, 관측 0/1/3/10별 식별 가능 질의 비율 보고, 누수 audit 0건.
- **P1-T07 뼈대 E2E (walking skeleton).** P0(시험대)의 뼈대(별도 프로세스의 CLI와 runtime, session 프로토콜, 저장·재시작)를 그대로 쓰고 실제 pretrained 가중치를 로드해 `--group transformer`의 `base`·`ctx-full`로 정보 투입 → 질문 → 응답 → 저장 → runtime 종료 → 새 프로세스 복원을 한 줄기로 잇는다. `--group hope`·`--group melete`가 같은 경로로 들어올 자리를 연다. **완료 판정:** mock 없이 실제 가중치로 돈 E2E 스크립트의 증거 원장 기록과 재시작 전후 프로세스 ID 변경이 있다. 같은 경로로 `base`·`ctx-full`의 dev 세계 ceiling/floor와 copy baseline을 보고한다(ceiling이나 floor에 붙어 있으면 dev에서만 난이도를 조정하고, 통과 전에는 T14 봉인으로 가지 않는다).
- **P1-T08 HOPE(Sleep) 군 runtime과 `--group`.** T05의 모듈을 runtime에 통합하고 committed snapshot → request-local working state → commit write engine(쓰기 정책 접점 포함: Titans식 surprise 정책), 갱신 빈도가 다른 CMS level의 시계, budget meter, `--group`·`--arm` 전환(`hope`, `hope-nosleep`)을 구현한다. **완료 판정:** 같은 CLI·같은 session 프로토콜에서 `--group`·`--arm`만 바꿔 Transformer 군과 HOPE(Sleep) 군이 돌고, 원장에 arm별 write 수·step·FLOPs 추정이 같은 단위로 남으며, 각 arm이 T03 정의와 일치함을 검사하는 테스트가 PASS한다.
- **P1-T09 retrofit 학습 (outer loop).** 평가 세계와 분리된 train world로 NMM·CMS 모듈을 학습해 test-time write가 query loss를 줄이게 하고, arm별 checkpoint를 만든다(`mel-untrained`는 학습하지 않고 나머지는 같은 학습 예산). 계산 장소·예산은 D-04. **완료 판정:** arm별 학습 예산·곡선이 원장에 있고, 학습 뒤 원능력 probe(일반 텍스트 perplexity·비세계 질문)가 기반 대비 값으로 기록돼 있다(임계 판정은 T14 봉인 뒤이며 효용 판정이 아니다).
- **P1-T10 상태 계약 구현.** P0(시험대)가 구현한 bundle manifest v0([07-state-and-storage.md](/home/jimmy/repos/full-continual-learning/docs/07-state-and-storage.md) §5의 부분집합), 원자적 commit, 복원, 모델 revision mismatch 거부, 최소 상태 회귀(재전송·같은 ID 다른 payload·중단된 update·restart·rollback·삭제·mismatch·동시 write 거부)에 fast state·CMS level·store 항목(세 층 위치)·Sleep 전후 version을 더한다. **완료 판정:** 저장 → runtime 종료 → 복원 뒤 같은 질문의 응답과 log-prob이 허용오차 안에서 같고, 내린 schema가 올린 뒤 같으며, 위 회귀가 자동 테스트로 PASS한다(Contract 한정).
  - **OPEN (2026-11-17 검토; [13-schema-decomposition-and-interference.md](/home/jimmy/repos/full-continual-learning/docs/13-schema-decomposition-and-interference.md) §7.3):** 위 「허용오차」(보장 (3)·(5)·(8), T05의 함수 보존, T13의 삭제 동등 포함)의 값은 bit 동일성이 아니다. GPU의 부동소수점 비결합성·kernel 선택·batch 구성(batch invariance 부재)으로 같은 입력의 출력이 batch마다 다를 수 있기 때문이다. T14 봉인 전에 변경 없는 checkpoint를 batch 구성·순서·장치만 바꿔 재실행해 noise floor $\nu$를 재고, 허용오차는 $\nu$보다 작게 약속하지 않는다. 같은 장치·같은 batch 형태·결정적 모드에서는 $\nu$가 0에 가까울 수 있으나 측정 전에는 가정하지 않으며, 장치를 바꾸는 복원(예: D-04의 CPU와 GPU, store의 층 이동)에서는 $\nu>0$이 예상된다. 쓰기 집합 밖 state가 byte 동일한지의 해시 검사는 수치 비결정성과 무관하게 정확히 할 수 있다. 이 측정을 어느 작업 단위(예: T04 spike)에 넣을지는 정해지지 않았다.
- **P1-T11 관찰과 인과 개입.** `fcl diff`(level·module별 변화량, store 항목, clock, write 수), probe 질문의 전/후 응답 분포, wrong-schema swap(다른 context의 schema를 store 단위로 바꿔 올리고 같은 질문을 던짐)을 구현한다. **완료 판정:** arm 정의표가 「바뀌어야 한다/바뀌면 안 된다」고 한 state 집합의 diff가 그대로 관측된다는 테스트가 PASS한다(관찰 가능성 검사이며 schema 형성의 증거가 아니다).
  - **OPEN (2026-11-17 검토; [13-schema-decomposition-and-interference.md](/home/jimmy/repos/full-continual-learning/docs/13-schema-decomposition-and-interference.md) §9.1):** 「바뀌면 안 된다」 state 집합에 optimizer momentum·update counter·감쇠가 닿는 state·공유 통계(norm 통계 등)를 포함하는 검사를 후보로 둔다. [06-mathematical-framework.md](/home/jimmy/repos/full-continual-learning/docs/06-mathematical-framework.md) §3의 빠른 업데이트 식은 감쇠·momentum이 $\gamma$로 gate되지 않아 선택되지 않은 상태도 바꾼다. 이 검사는 쓰기 격리를 주장하는 arm(보장 (9)의 「조절은 올린 schema만 바꾼다」)에 필요하다.
- **P1-T12 평가 harness와 보고서.** P0(시험대)의 harness를 다시 써서 dev world에서 UJ1 전체를 모든 군·arm으로 자동 실행(`fcl eval`)하고 지표를 낸다: TR-1B 다섯 값과 추가 장부, 새 개체 전이(관측 0/1/3/10), 표면 함정 negative transfer(2×2), 반례 뒤 국소 수정과 최초 과제 재평가(망각), 이전 조건 재방문(ABA), 원능력 보존, both-correct condition pairs, 경우별 계산량. 보고 생성기는 결과 상태·등급·재현 수준 태그를 필수로 찍고, 같은 기반 비교와 참고선(다른 기반)을 구분해 표기하며, 등급에 맞지 않는 문구를 검사기로 막는다. **완료 판정:** 모든 arm이 같은 형식의 보고서를 내고 등급 필드가 「등급 2」로 찍히며, 금지 문구 검사기가 시험 문서에서 작동하고, dev 결과로 모든 arm의 ceiling/floor 판정이 보고서에 있다.
- **P1-T13 source 수정·삭제 (얇게).** 삭제 = source 원장에서 철회한 뒤 committed snapshot에서 남은 source를 같은 순서로 재생해 재구성한다. 수정 = 삭제 + 같은 위치에 다시 삽입. Sleep으로 장기 parameter에 옮겨진 뒤의 삭제는 약속하지 않고 측정만 한다(D-62). **완료 판정:** Sleep 이전 state에서 삭제 뒤 state가 「그 source 없이 처음부터 재생한 state」와 허용오차 안에서 같고, 삭제 전후 해당 질문의 응답 변화(또는 변화 없음의 사유)가 기록되며, 이 단계가 harness의 UJ1 ⑫로 자동 실행된다.
  - **용어 주의 (2026-11-17 검토, PROPOSAL):** 이 작업의 「삭제」는 source 삭제(철회·재구성)다. [14-schema-lifecycle-crud-and-joint-paper.md](/home/jimmy/repos/full-continual-learning/docs/14-schema-lifecycle-crud-and-joint-paper.md) §4의 Delete/Retain(예산 아래 압축·통합·폐기로 기능 손실을 치르는 기능적 망각/보존)과 다른 개념이며 P1은 후자의 정책을 약속하지 않는다. 구분표는 [07-state-and-storage.md](/home/jimmy/repos/full-continual-learning/docs/07-state-and-storage.md) §7, CRUD 대응은 §4-1을 본다.
- **P1-T14 사전 명세와 봉인.** dev pilot의 분산·식별 가능 질의 수로 primary 지표·통계 방법·multiplicity·최소 효과·seed 수·candidate 수 상한·예산 허용오차·보호 지표(재평가·ABA·원능력) 임계와 context switch v0의 두 임계값, system 1/2 v0의 규칙, 되묻기 비율의 상한을 manifest에 쓰고, 구현자와 다른 reviewer의 검토를 받은 뒤 hash로 봉인하고, 그 뒤에 sealed cohort를 만든다. 수치는 이 문서에 없고 여기서 처음 정해진다(D-05). **완료 판정:** 봉인 hash 시각이 sealed cohort 생성 기록보다 앞서고, 평가 코드가 manifest hash 불일치 시 실행을 거부한다. 봉인의 선행 조건은 T07·T12의 ceiling/floor 통과와 `mel-untrained`가 floor가 아님의 확인이다.
- **P1-T15 sealed readout.** 봉인된 manifest대로 모든 군·arm을 seed × world 단위로 한 번 실행하고 결과 상태(PASS/FAIL/INCONCLUSIVE), 등급 2 문구, 실제 비용(실패·취소 포함)을 기록한다. 같은 sealed cohort를 다른 candidate에 재사용하지 않는다. **완료 판정:** 보고서가 manifest의 모든 지표를 상태와 함께 담고, 사후에 임계·subset을 바꾼 흔적이 없음을 원장이 보인다.
- **P1-T16 종료.** UJ1을 모든 군·arm으로 실제 CLI·가중치·write·store 이동·Sleep·저장·재시작 경로에서 끝까지 자동 실행하고, UJ0을 최신 코드로 회귀하고, 계약 테스트를 일괄 실행하고, 재현 절차 문서(설치·가중치 확보·실행)를 새 디렉터리에서 그대로 따라 UJ1이 돌게 하고, B07 세 질문과 capability 표 재검토를 기록한다. **완료 판정:** 위 종료 gate 전 항목이 PASS로 기록되거나, FAIL 항목이 §7 분기에 올라가 있다.
- **P1-T17 spike: HOPE(Sleep) 재현 수준 정하기 (새 작업).** HOPE(catalog A02)와 Sleep(catalog A03)의 논문이 말하는 구성요소(자기 수정 sequence model, 갱신 빈도가 다른 CMS level, Sleep의 단계와 자료·주기·예산)를 항목으로 나누고, 이번 구현이 각 항목을 어디까지 옮기는지(구조만 / 갱신 규칙까지 / 학습 절차까지 / 없음)를 표로 정한다. 공식 구현이 없으므로 커뮤니티 재현은 읽고 대조하는 데만 쓴다(조사 결과는 이번 개정의 조사 기록, `research/2026-12-02-roadmap-restructure/`). 「HOPE(Sleep) 군」이라는 이름을 쓸 최소 기준은 D-58이다. **완료 판정:** 재현 수준 표와 결과 문구에 붙일 태그가 문서에 있고, 원장이 모든 run에 그 태그를 남긴다.
- **P1-T18 Sleep v0 (새 작업).** 단기 기억(빠른 level·NMM state)을 장기 parameter(느린 level)로 옮기는 단계를 T17이 정한 재현 수준으로 구현하고 `fcl sleep`을 연결한다. 같은 호출·계산 예산의 `replay-only` 대조를 둔다. Sleep은 비동기로 돌아도 총 장치 사용 비용을 장부에 적는다(2026-11-22 기록 A2). **완료 판정:** Sleep 전후 diff와 version 계보가 남고, Sleep 직전·직후의 품질과 시점이 보고서에 표시되며, 원능력 probe가 Sleep 뒤에도 기록된다.
- **P1-T19 schema store v0 (새 작업).** context마다 빠른 level이 바뀐 양을 low-rank 변화량으로 떼어 schema 단위로 저장하고 색인 key를 붙인다(가정(D-51 추천안 (i))). 상주(GPU)·내린 것(host DRAM)·보관(디스크)을 구분하고 내리기·올리기를 실제로 한다(host gate의 실현은 D-59). store는 지우지 않고 내린다. **완료 판정:** 내린 schema를 올린 뒤 같다는 테스트, 조절이 올린 schema만 바꾼다는 테스트(T11의 OPEN 검사 포함)가 PASS하고, 적재 지연·store 크기·상주 용량이 장부에 남는다.
- **P1-T20 context switch v0와 되묻기 (새 작업).** 정합도(context 서명과 store key의 정합)와 올린 뒤의 예측 오차라는 두 신호의 임계값으로 동화·조절·형성을 판정한다. 형성이면 가장 가까운 schema를 임시로 올려 추론하고 「잘 모른다는 표시, 가장 비슷한 schema에 근거한 추정, 확인 질문」의 응답을 낸다. 사용자의 답이나 추가 경험이 오면 새 schema를 만들어 store에 더한다(가정(D-57 추천안)). 경우·신호값·올린 schema를 결정 trace로 남긴다. 2026-11-12판 T08의 규칙형 controller v0를 대신한다(D-14). 세 요소는 원문의 「AI가 주어진 문맥에 익숙해지고 학습할 기회를 user에게 요구하는 상황」을 만들기 위한 것이고, 「학습할 기회의 요구」를 응답의 별도 요소로 검사할지는 정하지 않았다(OPEN). **완료 판정:** 세 경우 각각의 대본 시나리오가 CLI에서 재현되고, 판정이 관측 state에만 근거한다는 테스트와 형성 응답의 세 요소 형식 검사가 PASS한다.
- **P1-T21 system 1/2 v0 (새 작업).** 경우에 따라 loop 수와 depth를 규칙으로 달리한다(동화가 가장 적고 형성이 가장 많다. r ∈ {1,2}와 깊이 선택). 깊은 경로의 r = 2 적용에 대한 짧은 적응 학습(retrofitted recurrence의 최소형, 2026-11-12판 T09에서 옮김)을 같은 학습 예산 안에 포함한다. 경우별 계산량을 장부에 적는다. 형성 경우에 어떻게 판단하고 forward pass를 어떻게 할지는 사용자가 「해보면서 결정」하자고 열어 둔 항목이다(CORE-6, OPEN). 이 v0의 규칙은 그 탐색의 출발점이며 정해진 설계가 아니다. **완료 판정:** 경우별 loop·depth가 trace와 장부에 일치해 남고, `mel-fixdepth`와 같은 경로로 비교되는 테스트가 PASS한다(품질 이득은 약속하지 않는다).
- **P1-T22 Melete 군 통합과 절제 arm (새 작업).** T18~T21을 HOPE(Sleep) 군 위에 얹어 `--group melete`로 묶고, 위 정의표의 `mel-` arm을 같은 경로로 구현한다. **완료 판정:** 모든 `mel-` arm이 같은 CLI·같은 session 프로토콜에서 `--arm`만 바꿔 돌고, 각 arm이 T03 정의와 일치함을 검사하는 테스트가 PASS한다.
- **P1-T23 TR-1B 연결: 세 군을 시험대 위에서 (새 작업).** P0(시험대)의 정보 D·과제 Q·채점기·장부를 그대로 쓰고, HOPE(Sleep) 군과 Melete 군은 정보를 시간순으로 그대로 넣고 마지막에 과제만 받는다. Transformer 군은 같은 기반에서 되는 arm으로 돈다(되지 않는 arm은 「해당 없음」과 이유). 모든 군의 다섯 값과 Melete 쪽 장부(투입 중 계산, Sleep 비용, store 증가, 내리기·올리기 지연)를 같은 보고서에 적는다. 이것이 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §10의 P1 접점을 따르는 첫 사용이다. **완료 판정:** dev에서 세 군이 같은 정보 D로 끝까지 돌고, 분량 단계별로 어느 군이 「불가」인지까지 장부가 채워진다.
- **P1-T24 TR-1A 얇게 (새 작업).** 같은 공통 checkpoint에서 정보 D를 배포 전에 학습시키는 비교: `ft-full`, `ft-lora`, `ft-replay` 대 `hope` 대 `mel-full`(자기 방식의 시간순 경험). D에 대한 과제 달성, 기존 능력의 변화(간섭), 노출량과 계산을 잰다. 공통 checkpoint 위의 추가 학습 효율만 주장한다(2026-11-22 기록 §2). 가정(D-52 추천안 (a)). **완료 판정:** dev pilot 결과와 장부가 있고, 결과 문구에 「공통 checkpoint 위의 추가 학습」 태그가 붙어 있다.
- **P1-T25 B Schema B1·B2 탐색 (새 작업).** 같은 (E, K)를 경험시킨 뒤 B1(같은 E, K 설명 제거)과 B2(새 개체·표현의 E′, 같은 관계 구조)를 세 군에서 잰다(2026-11-22 기록 §5). 관련 이력 대 무관 이력의 차이 G를 기록한다. **완료 판정:** 탐색 보고(등급 2 이하)가 있고 「schema가 형성됐다」는 문구가 없다.
- **P1-T26 ET-0 도구 준비 (새 작업, 탐색).** 2026-11-18판 suite S-B의 설계([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §11의 이월 설계)로 합성 미시 발견 세계의 생성기와 프로그램 채점기를 만들고 세 군으로 한 번 돌려 본다. 판정 대상이 아니다. 가정(D-48 추천안). **완료 판정:** 생성기·채점기의 결정론 재생과 누수 audit 0건, 한 번의 run 기록. 판정 문구가 없다.

**순서.** T04·T05·T17(spike) → T01~T03(계약) → T06·T07(뼈대) → T08·T18(HOPE(Sleep) 군) → T09(학습) → T19·T20·T21·T22(Melete 군) → T10·T11·T12·T13(상태·관찰·harness·삭제) → T23·T24(TR-1B·TR-1A dev) → T25·T26(탐색) → T14(봉인) → T15(readout) → T16(종료). 가장 불확실한 작업은 T17(재현 수준이 「HOPE(Sleep)」라는 이름을 쓸 만한가), T19(low-rank 변화량 단위가 소형 기반에서 의미 있는 크기로 분리되는가), T20(규칙형 판정이 dev에서 세 경우를 가르는가)이다.

**P1 안의 순서: 가장 얇은 경로를 먼저 (PROPOSAL).** 사용자 규칙의 「P1은 MVP: 핵심 사용자 여정 전체를 가장 얇게 관통한다」에 해당하는 것은 아래 「절삭하지 않는 것」이다. P1은 그것만으로 UJ1을 한 번 끝까지 통과시키는 것을 첫 중간 점검으로 두고, 그 뒤에 나머지(T13 source 삭제, T24 TR-1A, T25 B Schema 탐색, T26 ET-0 도구, 선택·진단 arm, `mel-untrained`·`mel-alwayswrite`)를 더한다. 나머지를 P1의 기본 범위에 둘지, 처음부터 P2로 옮겨 P1을 최소로 줄일지는 사용자가 정한다(D-77).

**범위 절삭 순서 (PROPOSAL).** P1의 범위는 크다. 일정·계산이 넘치면 아래 순서로 줄인다. 줄여도 등급은 오르지 않는다.

1. T26 ET-0 도구 준비를 P2로 옮긴다.
2. 선택·진단 arm(`mel-noask`, `mel-oracle`, `np1`·`np2`)을 뺀다.
3. T25 B Schema 탐색을 B1만으로 줄인다.
4. T24 TR-1A를 한 Transformer 조건(`ft-lora`)과 `hope`·`mel-full`로 줄이고, 그래도 넘치면 P2로 옮긴다.
5. Melete 절제 arm 가운데 `mel-untrained`, `mel-alwayswrite`를 P2로 옮긴다.
6. T13 source 삭제를 P2로 옮긴다(D-06).
7. 두 번째 기반을 병행하기로 했다면(D-55) 그것을 P5로 옮긴다.
8. readout의 seed 수를 줄인다(등급은 2로 유지).

**절삭하지 않는 것 (MD-1202-H):** 세 군의 E2E, 세 기제 각각의 가장 얇은 형태(store v0, context switch v0, system 1/2 v0), 내리기·올리기의 실제 수행, 되묻기, Sleep 한 번, 같은 기반 TR-1B 비교. 여기에 실제 CLI E2E, `hope`·`hope-nosleep`·`mel-nostore`·`mel-noswitch`·`mel-fixdepth`·`mel-nosleep`(세 기제와 Sleep 각각의 기여를 가르는 최소 절제), 망각·표면/구조 평가를 더한다. 이것들을 빼면 P1이 Melete의 전체 여정이 아니게 된다. T05·T17·T18에서 HOPE 기제나 Sleep이 어떤 형태로도 성립하지 않으면 우회하지 않고 사용자에게 보고해 결정을 받는다(§7).

### P2 — system 1/2의 해상도: loop·depth와 경우별 계산 배분

- **목표**: 같은 제품·같은 CLI에서 구조 family를 3종으로 넓히고 loop × depth 격자를 더해, 경우(동화·조절·형성)별 계산 배분의 quality–compute 곡선(경험 전 S0, 경험 후 SE, 경험 + Sleep 후 SES)을 처음 측정하며, TR-1과 B Schema B1·B2·B4에 대한 첫 한정 확증(등급 3)을 시도한다.
- **근거**: **USER:** CORE-6(동화가 가장 빠르고 조절, 형성 순), B02·B11·B17. **LITERATURE:** review §5 DQ1·DQ5(고정 깊이의 품질–계산 곡선이 먼저)·DQ6, [05-integrated-architecture.md](/home/jimmy/repos/full-continual-learning/docs/05-integrated-architecture.md) §7(Retrofitted Recurrence [A13], ETD [A14], Relaxed Recursive Transformers [A15]), MoR [A09], MoD [A08], 2026-11-22 기록 §5(S0/SE/SES의 고정 depth/update grid를 먼저 비교).
- **데모 시나리오**: **UJ2** (CLI): 구조 family 3종 중 둘의 세계를 번갈아 경험하고(A→B→A 포함) 같은 질문을 `--loops`·`--depth` 격자로 던져 정확도와 계산량을 나란히 본다. 경우별로 system 1/2가 고른 계산과 고정 격자의 곡선이 겹쳐 보인다. `fcl eval`이 모든 arm × 격자를 배치로 돌려 한 보고서를 낸다. UJ0·UJ1 전체를 그대로 다시 돌려도 통과한다.
- **넓이·깊이 변화**: 넓이 — 구조 family 1 → 3종(lure 확대), HOPE 기제의 layer·level 확대(전환마다 회귀), loop·depth 축, 배치 평가, ET-0 탐색. 깊이 — 첫 확증(봉인 → fresh cohort → 독립 evaluator 프로세스), B1·B2·B4의 조작적 증거, 계산량 정밀화(loop·depth별 FLOPs·p50/p95·TTFT·메모리), self-evolution v1.
- **성립하는 보장**: UJ0·UJ1 회귀 유지. recursion 시계 분리(recursion index가 token position·경험 수를 늘리지 않음), autoregressive mask가 미래 token·depth 상태를 노출하지 않음, 가중치 갱신 뒤 stale cache 정합성 검사([07-state-and-storage.md](/home/jimmy/repos/full-continual-learning/docs/07-state-and-storage.md) §3), 확증 통계는 사전 명세, 후보가 evaluator·oracle·split을 수정하지 못하는 권한 분리.
- **상한**: 등급 3 한정(합성 family 3종·소형 기반 1종·사전 명세 seed). loop·depth 곡선과 조작적 증거는 봉인 확증을 거친 것만 3이고 아니면 2다. 판정이 규칙형 v0뿐이므로 「학습된 적응 계산」을 약속하지 않는다. 동일 입력 재호출이나 무의미한 loop 증가를 개선으로 세지 않는다.
- **후보 readout (OPEN, 2026-11-17 검토; 종료 gate·등급 판정에 넣지 않음)**: 격자 평가에서 같은 셀의 현재 질의 정확도와 연속 갱신 뒤의 같은 질의 정확도를 함께 기록하는 F-CI([08-evaluation.md](/home/jimmy/repos/full-continual-learning/docs/08-evaluation.md))를 측정만 시도한다. recursion 시계 축과 token(경험) 시계 축을 섞지 않는다. 근거는 조건부 이론 결과의 인접 선행(arXiv:2611.13760)이며 설계 제약이 아니다.
- **종료 gate**: (1) **UJ2 E2E:** 실제 CLI·가중치·write·store 이동·Sleep·저장·재시작으로 arm × 격자를 끝까지 실행(mock 불인정). (2) **앞 phase 회귀:** UJ0·UJ1 전부. (3) **자동 테스트:** recursion 시계·mask·stale cache·layer 확대 회귀(원능력)·manifest 봉인·권한 분리. (4) **효용 readout:** TR-1과 quality–compute 곡선, B1·B2·B4의 등급 3 readout 결과 상태(PASS가 아니면 §7). (5) B07 세 질문과 capability 표 재검토.
- **미루는 것**: 학습된 판정·halting·선택적 조절의 분해(P3), store 규모·외부화(P4), 외부 agent 연결, 두 번째 기반·자연어 도메인.

### P3 — context switch의 해상도: 학습된 판정, 선택적 조절, 형성과 되묻기

- **목표**: P1의 규칙형 context switch v0를 학습된 판정으로 바꾼다. 문맥 수준(어느 schema를 올려 적용·전환·조합·수정할지)과 실행 수준(어느 token·block, write 횟수·강도, 종료)의 판정, 정합도·친숙도와 결합한 선택적 조절(쓰기 정책 접점에 꽂는다), 형성 경로(되묻기의 정확도와 빈도, 새 schema와 branch. 되묻기 뒤에 새 schema를 만드는 순서는 가정(D-57 추천안))의 평가를 넣는다. TR-1의 장기 유지(2026-11-22 기록 A3)와 B Schema의 B3·B5가 주 판정이다(가정(D-48 추천안)).
- **근거**: **USER:** CORE-5, U04·U09(§1.2), H2·H3의 familiarity 기반 빠른 처리와 hit 경로 강화(B14), U-T12의 「적합한 schema를 못찾으면 create」. **LITERATURE:** review §4.2·§4.3·§5 DQ2·DQ3·DQ5(SWAMI23의 선택적 갱신 마스크, MICONI25의 학습된 neuromodulator, SPENS24의 「예외만 따로 저장」), [04-rhythms-and-orchestration.md](/home/jimmy/repos/full-continual-learning/docs/04-rhythms-and-orchestration.md) §6, [05-integrated-architecture.md](/home/jimmy/repos/full-continual-learning/docs/05-integrated-architecture.md) §4.
- **데모 시나리오**: **UJ3** (CLI): 같은 세션에서 익숙한 문맥은 동화로 얕게 답하고, 더할 정보가 있는 문맥은 그 schema만 조절한 뒤 답하고, 낯선 문맥은 되묻고 답을 받아 새 schema를 만드는(가정(D-57 추천안)) 모습이 학습된 판정의 trace와 예산으로 보인다. 긴 stream에서 같은 T_max까지 유지 곡선을 본다. UJ0~UJ2를 그대로 돌려도 통과한다.
- **넓이·깊이 변화**: 넓이 — 판정의 입력 신호(구조 적합성·prediction residual·observed/generated 구분·불확실성)와 출력(적용·전환·보류·되묻기), 새 구조(F04)·불확실성(F09)·지연 피드백 일부(F08), CMS 조율 계열 대조(고정 주기·frequency-adaptive·event/readiness), ET-1 탐색. 깊이 — 쓰기 gate를 무엇·어디·얼마나·언제로 분해한 ablation, 학습된 halting, branch와 create의 트리거 비교(N-4·D-25), 표현 제거·교체 개입, 판정 비용 포함 total cost.
- **성립하는 보장**: 판정이 관측 가능한 state에만 근거한다(아직 생성되지 않은 token을 참조하지 않음). 판정 비용이 계산량에 포함된다. 보호 family가 퇴행하면 자동으로 멈춘다. 되묻기 비율이 사전 명세 상한을 넘으면 보고서에 표시된다.
- **상한**: 등급 3. 쉬운 사례만 골라 평균 depth를 줄인 결과를 계산 효율 개선으로 쓰지 않는다(난이도 층화 필수). 판정은 구성 요소이며 정답 oracle이 아니다. 위상(phase) 조율(D)은 event/readiness(C)를 기준선으로 확보한 뒤에 D 대 C로 비교하며 P3에서는 C까지만 다룬다(D-13). 형성의 평가는 되묻기 대본의 범위 안에서만 주장한다.
- **종료 gate**: (1) **UJ3 E2E:** 실제 CLI·가중치·write·store 이동·저장·재시작에서 학습된 판정의 trace가 나오고 저장·복원 뒤에도 같은 판정이 재현된다. (2) **앞 phase 회귀:** UJ0~UJ2 전부. (3) **자동 테스트:** 판정의 인과성, 판정 정책 변경이 관측 state에 근거함, bundle에 판정 상태 포함, 보호 family 자동 중단. (4) **효용 readout:** TR-1 장기 유지와 B3·B5, 형성의 평가를 등급 3 readout으로(학습된 판정 대 규칙형 v0·novelty-only·learned early exit·random을 같은 품질·같은 예산에서 사전 명세로). (5) B07 세 질문과 capability 표 재검토.
- **미루는 것**: store 규모·세션 간·외부화와 Sleep 정리(P4), 외부 agent 연결, 두 번째 기반·자연어 도메인, 위상 조율(D) 실험(D-13).

### P4 — schema store의 해상도: 규모, DRAM offload, Sleep 정리, 세션 간, 외부화

- **목표**: schema가 시간에 따라 늘어나는 상황에서 store를 감당하게 한다. store 규모 확대와 상주 용량 대비 DRAM offload의 실측, Sleep에 의한 store의 정리·병합, 세션 간 유지, 외부화 v0(bundle export/import·offload/reload·version lineage)를 넣고, TR-1의 긴 horizon(저장 증가, 적재 지연)을 주 판정으로 본다(가정(D-48 추천안)). Sleep에 의한 정리·병합이 CORE-4의 「단조 증가」와 어떻게 맞는지는 이 phase의 상세 계획을 쓸 때 먼저 정한다(OPEN). ET-3p(P0(시험대)의 `np0` arm을 공개 시간캡슐 모델에 얹은 절차 계약)를 여기서 한 번 돈다.
- **근거**: **USER:** CORE-4(단조 증가하는 schema를 외부 DRAM에 내렸다가 가져다 쓴다), U07·U10. **LITERATURE:** review §5 DQ4(SPENS24의 teacher–student replay, HWU20의 novelty × familiarity replay 예산), [05-integrated-architecture.md](/home/jimmy/repos/full-continual-learning/docs/05-integrated-architecture.md) §11, [07-state-and-storage.md](/home/jimmy/repos/full-continual-learning/docs/07-state-and-storage.md) §5–§7, Sleep [A03], 2026-11-22 기록 A3(총 저장 고정 대 외부 archive 증가 허용의 두 자원 조건).
- **데모 시나리오**: **UJ4** (CLI): 세션 1에서 여러 context의 경험 → store가 늘고 일부가 DRAM·디스크로 내려간다 → `fcl sleep`이 store를 정리·병합한다 → 프로세스 종료 → 세션 2에서 같은 구조의 새 개체를 더 적은 관측·더 얕은 depth로 푼다. bundle을 내보내 다른 디렉터리·새 프로세스에서 불러와도 같은 판단이 나온다. 삭제 요청의 영향은 측정해서 보고한다(보장하지 않음). UJ0~UJ3 회귀.
- **넓이·깊이 변화**: 넓이 — 다세션 이력, bundle export/import, version lineage, 모델 revision 변경 시 migration 거부 규칙, replay 후보 선별, ET-1·ET-2 탐색과 ET-3p. 깊이 — Sleep의 store 정리·병합과 replay 예산 대조, deep-to-shallow distillation, 보존 평가(savings·세션 간 ABA·zero-shot 재평가), 공고화 시점을 event/readiness 대 고정 주기로 대조, Sleep·offload·warmup 비용을 amortized total에 포함.
- **성립하는 보장**: Sleep 전후 state 버전 계보와 재현 가능한 replay recipe, 같은 데이터·총 계산량의 replay-only·teacher distillation과의 비교, offload/reload 뒤 판단·후속 학습의 일관성 측정(F12).
- **후보 readout (OPEN, 2026-11-17 검토; 측정만)**: F12의 후속 학습 일관성 측정에 (i) reload·갱신 뒤 색인을 다시 만든 경우의 stale index 검사, (ii) 원본 관측 → 파생 해석 → version → 색인 계보의 보존, (iii) 갱신 뒤 읽기 보존(F-CI)을 추가로 기록한다. 상세: [2026-11-16-sleep-time-melete-integration.md](/home/jimmy/repos/full-continual-learning/research/2026-11-16-sleep-time-melete-integration.md), [2026-11-17-sleep-time-melete-selected-addendum.md](/home/jimmy/repos/full-continual-learning/research/2026-11-17-sleep-time-melete-selected-addendum.md).
- **상한**: 등급 3. 저장·재구성 성공을 판단 효용으로 해석하지 않는다. tensor shape/hash만 확인한 외부화는 통과로 보지 않는다. 통합된 weights에서 개별 source 삭제가 완전하다고 약속하지 않는다. Sleep을 코드·아키텍처 자체를 고치는 development evolution과 동일시하지 않는다. 유한한 고정 저장으로 임의의 새 사실을 무제한 정확히 보존한다고 쓰지 않는다(2026-11-22 기록 A3). ET-3p는 절차 계약(등급 1)이며 발견 여부를 주장하지 않는다.
- **종료 gate**: (1) **UJ4 E2E:** 실제 Sleep·실제 저장/offload/reload·실제 프로세스 재시작. (2) **앞 phase 회귀:** UJ0~UJ3 전부. (3) **자동 테스트:** bundle manifest·hash·revision mismatch·rollback·migration 거부·세션 간 state 격리·replay 재현. (4) **효용 readout:** TR-1 긴 horizon(두 자원 조건 분리), SE 대 SES의 H-SAMPLE과 H-COMPUTE를 따로 판정하고 replay-only·teacher 대조를 포함. 탐색 기록으로 ET-3p의 절차 계약 결과([17-einstein-test.md](/home/jimmy/repos/full-continual-learning/docs/17-einstein-test.md) §10.3의 EC-1~EC-7). (5) B07 세 질문과 capability 표 재검토, P5를 둘로 나눌지 결정.
- **미루는 것**: 대규모 retrieval·multi-user, 외부 agent 연결, 두 번째 기반·자연어 도메인, 운영 자동화.

### P5 — 규모: 같은 기반 agent 대조, 시간캡슐 기반, 실제 consumer

- **목표**: 검증된 범위를 넓히고 실제 consumer에 연결한다. agent 방식과 같은 기반으로 비교할 수 있는 크기의 기반(D-55·D-12), 두 번째 기반, 자연어 혼합 도메인에서 TR-1을 복제(등급 4)하고, 시간캡슐 기반 retrofit 위에서 ET-3(pilot 대상)을 돌며, 실제 codex·prime agent가 같은 session 접점으로 쓰게 하고, retrieval·migration·multi-user 격리·운영 지표를 갖춘 제한 운용(관측한 범위 안에서 등급 5)에 이른다. 진입 조건은 §7의 B13 조건이다. P5는 해상도가 낮으며 P4 종료 재검토에서 둘로 나눌지(범위 확대 / 연결·운용) 결정한다.
- **근거**: **USER:** B12·B13·B14·U10(§1.1). **LITERATURE:** [05-integrated-architecture.md](/home/jimmy/repos/full-continual-learning/docs/05-integrated-architecture.md) §10, [07-state-and-storage.md](/home/jimmy/repos/full-continual-learning/docs/07-state-and-storage.md) §7, [10-evolution-policy.md](/home/jimmy/repos/full-continual-learning/docs/10-evolution-policy.md) §6. 시간캡슐 기반의 후보와 확인 수준은 [17-einstein-test.md](/home/jimmy/repos/full-continual-learning/docs/17-einstein-test.md) §4·§5. **ARCHIVE:** Melete의 제품 P4(제한된 native continual 제품).
- **데모 시나리오**: **UJ5**: 실제 codex 또는 prime agent 세션이 FCL session 접점(tool 또는 endpoint, D-11)으로 경험을 주고, 질문하고, 정정하고, 재시작 뒤 복원된 상태로 이어서 일한다. 같은 CLI에서 더 큰 기반의 세 군이 TR-1B를 돌고, 같은 기반의 `agent` arm과 나란히 놓인다. 시간캡슐 기반 위에서 ET-3 pilot run을 한 번 끝까지 돈다. UJ0~UJ4도 그대로 돈다.
- **넓이·깊이 변화**: 넓이 — 기반 크기·계열(D-12·D-55), 시간캡슐 기반(D-29), 자연어 혼합 도메인, 외부 consumer, 다수 schema retrieval, multi-user. 깊이 — 확증 반복(복제), 운영 지표(latency p50/p95·residency·offload warmup), 삭제 의존성 검증 범위, self-evolution의 운영 승격 gate.
- **성립하는 보장**: 관측한 호출 coverage와 검증한 삭제 의존성 안에서만. 외부 consumer 경로에서도 session·저장·검증 경로는 P1과 같다.
- **상한**: 등급 4(효용), 5(운용, 관측한 coverage 안). ET-3의 등급 상한(pilot 대상이라 2)은 [17-einstein-test.md](/home/jimmy/repos/full-continual-learning/docs/17-einstein-test.md) §3.2가 기준이고 P5의 상한이 그 단의 주장 등급을 올리지 않는다. 관측하지 않은 agent·model-call 경로를 포괄한다고 확대하지 않는다. 개인 DB·native 권한을 자동 활성화하지 않는다([07-state-and-storage.md](/home/jimmy/repos/full-continual-learning/docs/07-state-and-storage.md) §7).
- **종료 gate**: (1) **UJ5 E2E:** 실제 agent·실제 가중치·실제 write·저장·재시작·외부 consumer, 시간캡슐 기반 위 ET-3 run. (2) **앞 phase 회귀:** UJ0~UJ4 전부. (3) **자동 테스트:** 모델 revision·tokenizer 계약, 시간캡슐 기반 가중치의 revision 계약, multi-user 격리, 삭제 의존성, session 프로토콜 호환. (4) **효용 readout:** 등급 4 readout(두 기반·자연어 혼합 도메인·새 fresh cohort, 같은 기반 agent 대조 포함), ET-3의 결과 상태(상한 2), 운용 coverage 보고. (5) B07 세 질문과 capability 표 재검토.
- **미루는 것**: pretraining·alignment의 분화 가설([11-research-agenda.md](/home/jimmy/repos/full-continual-learning/docs/11-research-agenda.md) §1), 원논문 규모 재현, 상용 규모의 다수 사용자 운영, vec2text, oscillator·위상 조율.

### P6(ET) — 역사 아인슈타인 테스트 최종

**이름 주의:** 「P6」은 옛 로드맵(11-09 커밋)의 P6(schema 외부화)와 무관하다(§9). ET의 정의와 단별 상한은 [17-einstein-test.md](/home/jimmy/repos/full-continual-learning/docs/17-einstein-test.md), 논문 주장은 [19-paper-plan.md](/home/jimmy/repos/full-continual-learning/docs/19-paper-plan.md)가 소유한다. 제품 정의는 2026-11-18판을 유지하고 「System ONE」을 「Melete」로 읽는다(N-1, [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md)).

- **목표**: 같은 `fcl` 제품에서, 시간캡슐 기반 모델에 Melete를 얹고 사용자가 한 인물의 경험 stream을 시간순으로 넣어 checkpoint마다 발견 곡선을 보고 봉인된 주력 대상 묶음에 대한 사전 명세 판정(ET-4)을 받는다. CORE-2의 목표(그 주관이 인과를 가지고 형성된 schema를 시험이 요구한다)를 우리 운영 정의(경험 조건부 발견 시험)로 처음부터 끝까지 돈다. 평가만 하는 phase가 아니다. P5까지의 기제(store, context switch, system 1/2, Sleep)가 시간캡슐 기반 위에서 긴 인물 stream을 schema로 쌓고, 형성하고, 정리하는 제품의 넓이와 깊이가 올라간 것이다.
- **근거**: **USER:** 2026-11-18 요청의 최종 목표 문장(원문과 위치: [2026-11-18-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-11-18-discussion.md)), CORE-2(2026-12-02). **LITERATURE (2차 출처 요약):** [2026-11-18-blueprint-et-design.md](/home/jimmy/repos/full-continual-learning/research/2026-11-18-blueprint-et-design.md)와 docs/17 §4·§5.
- **데모 시나리오**: **UJ6** (실제 `fcl` CLI, 실제 시간캡슐 기반 가중치). ① 기반 모델 지정: 시간캡슐 모델의 revision과 실효 마감, 봉인 manifest 해시를 확인한다 → ② 감사: 누수 감사 4층(항목·stream·기반 모델·인프라) → ③ 인물 stream을 시간순으로 투입: 형성기, T0, 연구기와 T0 이후 세계 지식을 입력 tier A·B·C로 → ④ checkpoint마다 읽기 전용 중립 probe로 발견 곡선(자발·중립·주제·과제 채널) → ⑤ 같은 stream을 대조 stream(없음·순서 섞기·같은 시기 비발견자·무관한 인물·핵심 입력 제거)과 대조 arm(`hope`, Transformer 방식 arm 등)으로 반복해 한 보고서에 → ⑥ 맹검 채점·일치도·입력 내재 대비 초과·특이성 → ⑦ 봉인 대상을 열어 판정 보고(결과 상태, 등급 3 이하, 범위 태그). UJ0~UJ5가 모두 회귀로 다시 돈다.
- **넓이·깊이 변화**: 넓이 — ET 대상이 pilot에서 봉인 주력 묶음으로(대상 수는 OPEN, D-28), 입력 tier 세 곡선, 대조 stream 5종과 대조 arm, 인물 stream 길이(항목 수 천 단위). 깊이 — 봉인과 사전 명세와 독립 검토, 맹검 2인 이상의 채점과 일치도, 누설 변형 3종(LV0·LV1·LV2), 새로움 검사, 핵심 입력 제거, 용량–반응 곡선과 특이성 판정. 판정의 형식은 docs/17 §10의 조건 PC-1~PC-10(값은 dev pilot의 분산으로 봉인 전에 정하고 사용자가 승인).
- **성립하는 보장**: Contract·Product 범위(시간 필터, 읽기 전용 probe의 상태 해시, 시스템 안 모델 사용 규칙의 호출 로그 감사, 봉인 해시 불일치 거부, evaluator 전용 권한)와 봉인 대상에서의 사전 명세 판정 상태. FAIL과 INCONCLUSIVE도 같은 틀로 보고하며 소급해서 바꾸지 않는다.
- **상한**: 등급 3 한정 확증(제안; 근거와 4의 조건은 docs/17 §3.2). 「발견했다」는 ET-4 등급 3에서만 범위 태그(대상 묶음·시간캡슐 기반·입력 tier)와 함께 쓴다. 「아인슈타인 테스트를 통과했다」·「모든 발견·인물·분야」·AGI 문구는 쓰지 않는다(D-34). 입력 tier C 단독 결과를 발견으로 읽지 않는다.
- **종료 gate**: (1) **UJ6 E2E:** 실제 CLI·실제 시간캡슐 기반 가중치·실제 write·저장·재시작으로, 봉인된 주력 대상의 stream을 시간순으로 투입해 checkpoint별 곡선과 판정 보고까지 끝까지 실행한다(mock·조사만의 결과는 불인정). (2) **앞 phase 회귀:** UJ0~UJ5 전부. (3) **자동 테스트:** 시간 필터(날짜 없는 항목·미래 항목 거부)·읽기 전용 probe의 상태 해시·모델 사용 규칙(호출 로그에 현대 모델 없음)·봉인 manifest 해시 불일치 거부·권한 분리(기준 해답·핵심 입력 집합·봉인 stream은 evaluator에만)·누설도 3 항목 거부. (4) **효용 판정 기록:** 판정 대상 주장은 [19-paper-plan.md](/home/jimmy/repos/full-continual-learning/docs/19-paper-plan.md)의 PAPER-6 주장(C6-1~C6-4)을 가리키며 여기서 다시 쓰지 않는다. PASS가 아니면 §7의 분기. (5) **self-feedback.**
- **미루는 것**: closed-loop(모의 인물이 시스템 출력에 반응하는 설정, D-32), 두 번째 봉인 대상 묶음과 두 번째 시간캡슐 기반(등급 4 시도), 직접 사전학습한 시간캡슐 모델(D-29), 다른 분야·언어의 대상, ET를 외부에 공개하는 benchmark로 만드는 일.

## 6. 회귀 gate 누적표

**PROPOSAL.** 앞 phase의 사용자 시나리오는 뒤 phase의 종료 gate에서 가장 최신 코드로 다시 돌려 통과해야 한다. 앞 phase의 PASS 기록을 재사용해 회귀를 대신하지 않는다. 회귀 실패는 새 기능 개발보다 먼저 고친다. 앞 시나리오의 등급은 새 phase의 결과로 저절로 오르지 않으며 다시 측정해야 한다. UJ0(P0(시험대)의 시험대와 Transformer 방식 arm)은 모든 phase에서 회귀로 다시 돌고, 그 phase의 기반에서 되는 arm은 같은 기반 대조로 보고서에 들어간다(§1.3 비교의 규칙).

| phase 종료 | 회귀로 다시 통과할 앞 시나리오 | 새 시나리오 | 새로 추가되는 자동 테스트(Contract) | 효용 판정 기록 |
|---|---|---|---|---|
| P0(시험대) | 없음(첫 phase) | UJ0 시험대와 Transformer 방식 대조군 | 시계 분리·재전송 idempotency·원자적 commit·재시작 동등·revision mismatch 거부·정보 삭제 동등·누수 audit·장부 일치·가중치 hash 불변·context 한도 초과의 기록·manifest 봉인·등급 문구 검사기(상세는 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §9) | V0(V0-18부터)의 결과 상태. 계약 1, 기준선 2(조건을 채운 주장만 3 시도) |
| P1 | UJ0 | UJ1 Melete MVP(세 군) | 함수 보존·store 내리기·올리기 왕복 동등·조절이 올린 schema만 바꿈·형성 응답의 세 요소·판정이 관측 state에 근거·Sleep 전후 version 계보·삭제 동등(Sleep 이전)·재현 수준 태그 필수 | 등급 2 readout 상태(TR-1B 같은 기반 세 군, TR-1A 얇게). 탐색: B1·B2, ET-0 도구 |
| P2 | UJ0, UJ1 | UJ2 loop·depth와 경우별 계산 배분 | recursion 시계·causal mask·stale cache·layer 확대 회귀(원능력)·후보와 evaluator의 권한 분리 | 등급 3 readout 상태(TR-1과 quality–compute 곡선, B1·B2·B4). 탐색: ET-0 |
| P3 | UJ0, UJ1, UJ2 | UJ3 학습된 context switch | 판정의 인과성·판정 정책이 관측 state에 근거·bundle에 판정 상태 포함·보호 family 자동 중단·되묻기 비율 표시 | 등급 3 readout 상태(TR-1 장기 유지, B3·B5, 형성의 평가). 탐색: ET-1 |
| P4 | UJ0, UJ1, UJ2, UJ3 | UJ4 store 규모·Sleep 정리·세션 간 | bundle manifest·hash·migration 거부·세션 간 state 격리·replay 재현 | 등급 3 readout 상태(TR-1 긴 horizon, SE 대 SES). 탐색: ET-1·ET-2, ET-3p 절차 계약 |
| P5 | UJ0, UJ1, UJ2, UJ3, UJ4 | UJ5 규모와 실제 consumer | 모델·tokenizer 계약·시간캡슐 기반 가중치의 revision 계약·multi-user 격리·삭제 의존성·session 프로토콜 호환 | 등급 4 readout 상태(같은 기반 agent 대조 포함) + 운용 coverage. ET-3(상한 2) |
| P6(ET) | UJ0, UJ1, UJ2, UJ3, UJ4, UJ5 | UJ6 역사 ET 최종 | 시간 필터(날짜 없는 항목·미래 항목 거부)·읽기 전용 probe의 상태 해시·모델 사용 규칙(호출 로그)·봉인 manifest 해시 불일치 거부·권한 분리(기준 해답·핵심 입력 집합·봉인 stream은 evaluator에만)·누설도 3 항목 거부 | 등급 3 이하 readout 상태(ET-4 판정). 주장은 [19-paper-plan.md](/home/jimmy/repos/full-continual-learning/docs/19-paper-plan.md)의 PAPER-6 주장을 가리킴 |

**2026-11-18판과 달라진 점.** 2026-11-18판의 UJ0은 UJ1(①–⑩)의 상위 집합이었고 Sleep·발견 run·ET-3p run을 포함했다. 지금 UJ0은 TR-1B의 시험대 여정이고 UJ1의 부분집합이 아니다. 그래서 P1 이후의 회귀는 UJ0과 UJ1을 따로 돈다. 2026-11-18판이 UJ0에 넣었던 ET-0 run은 P1~P2의 탐색으로, ET-3p run은 P4의 탐색으로 옮겼다. 가정(D-48 추천안).

### 6-1. 간섭·CRUD 실험의 배치 (2026-11-17 검토 추가, 2026-12-02 개정, PROPOSAL / NOT RUN)

[13-schema-decomposition-and-interference.md](/home/jimmy/repos/full-continual-learning/docs/13-schema-decomposition-and-interference.md) §10의 실험 A–E와 [14-schema-lifecycle-crud-and-joint-paper.md](/home/jimmy/repos/full-continual-learning/docs/14-schema-lifecycle-crud-and-joint-paper.md) §8의 CU·D·R·Joint·System ONE을 기존 phase의 UJ 안의 판독으로 배치한다. 실험 전용 phase나 새 UJ를 만들지 않는다. 앞 phase에는 가장 얇은 형태(계측·측정·Contract 테스트 1개)를 넣고, 새 arm은 그 arm이 의미를 갖는 phase에서 처음 넣는다. 2026-12-02 개정은 세 기제와 Sleep이 P1에 들어온 것에 맞춰 칸을 옮기고, 각 실험이 TR-1A·B Schema·TR-1B의 어느 시험과 같은 질문인지의 열을 더했다. §3의 등급 상한과 §5의 데모 시나리오·종료 gate는 바꾸지 않는다. seed 수(D-05)가 정해지기 전에는 계산 규모 수치를 이 문서에 쓰지 않는다.

| 실험 | P1(등급 2) | P2(3) | P3(3) | P4(3) | P5(4) | 새 arm | 대응 시험(2026-11-22 기록) |
|---|---|---|---|---|---|---|---|
| A 간섭 분리 | `fcl diff`·재평가·ABA·원능력으로 간섭 판독 + 조절이 올린 schema만 바꾸는지의 Contract | 쓰기 범위(local/shared) × lure × 표면 거리 | 학습된 판정 대 oracle 대 random partition | store 규모 아래 간섭 | 자연어·모델 2종 | `ftall`, `adapters` | TR-1A의 간섭(기존 능력의 변화), B5 복귀 |
| B post-training | TR-1A 얇게(공통 checkpoint 위의 추가 학습)가 같은 질문의 첫 형태 | (제안·결정 전) dev 사이드: 같은 계열 Base/Instruct 2종 | – | – | (제안·결정 전) 두 번째 기반의 Base/Instruct 쌍 | `--base-ckpt` 축 | TR-1A(D-52) |
| C 용량(= Joint) | `mel-full` 대 `mel-nostore` + bytes 기록 + 새 학습·보존 쌍 보고 | `adapters`(oracle ID) 용량 일치 | 추론 ID: 형성(create) 대 no-create | B_total·cold-load·store 규모 포함 | 모델 2종 | `adapters` | TR-1B 긴 horizon(저장), B1 인출 |
| D artifact | store 내리기·올리기 왕복 동등 + resume 후 update 동등 Contract | rollback·다 session | 판정 상태의 bundle 포함 | offload/reload 규모·lineage·F12 | migration | `weights-only`(음성 대조) | (Contract) |
| E(= Melete 전체) | 경우별 loop·depth·계산량 측정만 + SE 대 SES 한 번 | loop × depth 격자 × S0/SE/SES | 학습된 판정 대 고정 loop·depth | Sleep 정리 뒤 SES | 운영 지연 | `mel-fixdepth` 등(기존) | TR-1B 장부, B Schema의 「숙고가 직관으로 바뀌었는가」(§5 지표 절) |
| CU | Update(조절: 2×2·정정·ABA) + Create(되묻기 뒤 create, 가정(D-57 추천안)) | 3 family | Create 대 no-create, branch(D-25) | Sleep 뒤 분화 안정성 | – | `nocreate`, `mel-noask` 등 | B2·B3·B4 |
| D(보존·망각) | 망각 측정 지표만 | 용량 제한 망각 곡선 | 장기 유지(A3) | offload-only 대 eviction(내리기 대 지우기) | 압축·폐기 | `evict-*` | TR-1의 A3, TR-1A의 간섭 |
| R | `ctx-full` 대 `mel-full`, wrong-schema swap, store 색인 조회 | oracle/random/key 선택 | 학습된 문맥 head | stale index | rag·근거 확인 Read | `sel-*` | B1, TR-1B의 단순 회수 |

**주의·결정 후보.** (1) 공유 파라미터를 갱신하는 순차 갱신 arm(`ftall`)과 task별 oracle adapter(`adapters`)는 P1의 arm 정의표에 없다. P1 arm은 바꾸지 않고 P2에 추가하는 안이다(`ftall`은 TR-1A의 `ft-full`과 같은 연산이지만 순차 갱신 시나리오에서 쓴다). (2) 실험 B는 P5 「미루는 것」과 P1·P2 상한 이유 「소형 기반」과 충돌하므로 표의 B 행 P2·P5 칸은 제안일 뿐이며 사용자 결정(D-12·N-5 연계) 전에는 §5의 phase 계획에 넣지 않는다. P1의 TR-1A는 실험 B와 같은 질문의 가장 얇은 형태다. (3) P1에 더하는 것은 계측 열(active·total bytes), 왕복 동등 Contract 테스트, 새 학습과 보존의 쌍 보고 서식뿐이며 범위 절삭 순서에 영향이 없다. (4) family 배치: [08-evaluation.md](/home/jimmy/repos/full-continual-learning/docs/08-evaluation.md) §2·§2-1·§2-2에는 F01–F21이 있다. 이 실험들이 쓰는 F13(관계 통합 추론)·F18·F19·F20은 P3에 둔다. F14–F17·F21의 배치는 이번 검토의 범위 밖이다.

## 7. 중단·전환 조건

**PROPOSAL (옛 §4 유지·갱신).** 옛 조건은 그대로 유지한다. 현재 recipe의 비용과 품질이 baseline을 넘지 못하면 원인을 분리한다. 방법을 확장하기 전에 학습 목표, 데이터 식별성, representation capacity, reader/interface, 계산 예산 중 어떤 병목인지 구분한다. 같은 test를 반복해서 보고 새 candidate를 최적화하지 않는다. 같은 조건에서 단순한 pooled/linear/text 방법이 낫다면 그 후보를 유지한다. 제품에 효용이 있어도 Melete의 기제의 독자 기여가 미입증이면 두 상태를 분리 보고한다. 불리한 결과를 이론 전체의 반증으로 확대하지 않되 기준을 낮춰 성공으로 바꾸지도 않는다.

**진입 규칙 (Melete 교훈의 집행).** 다음 phase 진입 = 현재 phase 종료 gate 통과(Contract·Product) + 효용 상태. 효용 상태가 PASS면 다음 phase로 간다. FAIL이나 INCONCLUSIVE면 아래 분기표를 따르고 사용자에게 보고해 결정을 받는다. 구현 PASS를 효용 PASS로 읽고 진행하지 않는다. P0(시험대)의 「효용」은 기준선 곡선이 사전 명세대로 측정됐는가(V0)이고 Melete의 효용이 아니다.

| 상황 | 먼저 할 일 | 허용되는 다음 행동 | 금지 |
|---|---|---|---|
| Contract FAIL | 원인을 고쳐 같은 gate를 다시 검증 | 같은 phase 안에서 수정 | Efficacy 실행으로 진행 |
| Efficacy FAIL(사전 명세 미달) | 병목 분리: 학습 목표·데이터 식별성·representation capacity·reader/interface·계산 예산 중 무엇인가. AI의 원인 설명은 검증 전까지 가설이다 | 가설 1개를 사전 등록한 새 candidate(새 ID·fresh cohort). 사전 등록한 candidate 상한 안에서만 | 같은 recipe 확대, 같은 test를 보고 튜닝, 임계·margin·subset의 사후 변경 |
| INCONCLUSIVE | 표본·식별성·검정력 중 무엇이 부족한지 구분 | 새 protocol·새 manifest·새 fresh cohort | PASS로 읽기, 같은 cohort 재사용 |
| BLOCKED(권한·필수 인프라) | 멈추고 구체적으로 보고(B07) | 사용자 결정 뒤 재개 | 다른 모델·장비·권한으로 바꿔치기 |
| 단순 절제(`mel-nostore`·`mel-untrained`·`mel-alwayswrite`)가 같은 예산에서, 또는 Transformer 방식 arm이 사전 명세한 token·계산 예산 기준에서 같거나 낫다 | 그 후보를 유지하고 두 상태를 분리 보고: 제품 효용 / Melete 기제의 독자 기여 | 그 범위에서 복잡한 구조의 필요성을 주장하지 않고 다음 phase의 범위를 줄이거나 설계를 사용자와 재검토 | 복잡한 구조의 필요성 주장 |
| 보호 지표 퇴행(최초 과제 재평가·ABA·원능력) | 자동 중단 | 원인 분리 뒤 재개 | 평균 향상으로 상쇄 |
| spike 실패 | 실패 원인과 축소 범위를 보고 | 해당 능력은 다음 phase로 이월하고 현 phase는 나머지로 종료(제품은 계속 동작하고 표에는 「없음」을 유지). 다만 P1의 절삭하지 않는 것(세 기제 v0, 되묻기, Sleep 한 번)은 이월하지 않고 사용자 결정을 받는다 | 실패한 능력이 있는 것처럼 문구 유지 |

**2026-12-02에 더한 조건 (PROPOSAL).** 세 군의 사다리에서 생기는 상황이다. 위 분기표와 함께 쓴다.

| 상황 | 먼저 할 일 | 허용되는 다음 행동 | 금지 |
|---|---|---|---|
| Melete가 같은 기반의 HOPE(Sleep)보다 낫지 않다(`mel-full` 대 `hope`, 사전 명세 기준) | 세 기제의 독자 기여를 주장하지 않고 두 상태를 분리 보고: HOPE(Sleep) 위의 제품 효용 / 세 기제의 기여. 절제 arm(`mel-nostore`·`mel-noswitch`·`mel-fixdepth`)으로 어느 기제가 비용만 더했는지 가른다 | 가설 1개를 사전 등록한 새 candidate(예: 단위 정의 D-51의 다른 후보), 또는 다음 phase에서 그 기제의 해상도를 먼저 올리는 재배치를 사용자와 재검토 | 같은 recipe 확대, 대조를 바꿔 PASS로 만들기, 세 기제의 필요성 주장 |
| Melete나 HOPE(Sleep)가 같은 기반의 Transformer 방식보다 낫지 않다(그 기반에서 되는 arm, 같은 N 또는 같은 총 C 기준) | 두 상태를 분리 보고: 지속학습 구조의 기여 / 같은 기반 Transformer 방식의 강함. 어느 분량·과제 종류에서 차이가 없는지 장부로 밝힌다 | 다음 phase의 범위를 사용자와 재검토(예: P5의 같은 기반 agent 대조까지 갈지). 가설 1개의 새 candidate | 다른 기반(P0 층 (i))과의 비교를 통제된 비교로 쓰기, 대조 arm 바꿔치기 |
| 되묻기가 과도하다(되묻기 비율이 사전 명세 상한 [자리표시자]를 넘거나, 동화로 충분한 문맥에서 되묻는다) | 판정 신호와 임계값의 문제인지, store 단위가 너무 잘게 나뉜 것인지, 생성기가 낯선 문맥을 너무 많이 만드는지 분리. `mel-noask`와 비용·이득을 비교하고 사용자 부담을 기록한다 | dev에서만 임계값을 다시 정하고 새 manifest로 봉인. 학습된 판정(P3)으로 해결할 문제면 그렇게 기록 | sealed 결과를 보고 임계값 조정, 되묻기를 끈 결과만 보고 |
| store의 증가가 감당되지 않는다(상주 용량 초과, 적재 지연이 사전 명세 상한을 넘음, 디스크 증가) | 측정값(store 크기·증가율·적재 지연·잘못 올린 비율)을 보고하고 원인(단위 크기, context 분할, 중복 schema)을 분리 | 단위 크기(rank)·분할 규칙을 바꾼 새 candidate, Sleep의 정리·병합(P4의 주제)을 앞당길지 사용자와 재검토 | 조용히 지우기(store는 지우지 않고 내린다. 지우는 정책은 Delete/Retain 결정 N-3를 거친다), 저장 증가를 장부에서 빼기 |
| HOPE(Sleep)의 재현이 되지 않는다(T05·T17·T18에서 함수 보존 실패, NMM·CMS가 학습되지 않음, Sleep이 원능력을 무너뜨림) | 실패한 구성요소와 재현 수준을 보고한다 | 재현 수준을 낮춰 표시하고 범위를 줄인다(예: Sleep 없는 `hope-nosleep`만, NMM 없이 CMS level만). 「HOPE(Sleep) 군」이라는 이름을 쓸 수 있는지는 D-58로 사용자 결정 | 이름만 같은 구현을 HOPE·Sleep이라고 부르기, 실패한 구성요소가 있는 것처럼 문구 유지, 다른 출발점으로 조용히 바꾸기(D-50을 다시 묻는다) |
| 기반이 작아 Transformer 방식 arm이 되지 않는다(예: 135M급의 `agent`) | 그 arm을 「해당 없음」과 이유로 기록 | 같은 기반 비교는 되는 arm으로만 하고, agent 방식 대비 주장은 같은 기반 비교가 가능한 phase(D-55)까지 미룬다 | 다른 기반의 `agent` 결과를 같은 기반 대조처럼 쓰기 |

**외부 consumer 연결의 진입 조건 (B13·B14).** P5의 외부 agent 연결은 TR-1의 핵심 대조(`mel-full` 대 같은 기반의 `hope`와 Transformer 방식)가 등급 3 PASS로 기록된 뒤에만 시작한다. 없으면 연결 구조·interface부터 만들지 않는다. 단순 절제나 Transformer 방식이 이기고 있으면 연결할 대상 자체를 재검토한다.

**프로그램 수준 중단([10-evolution-policy.md](/home/jimmy/repos/full-continual-learning/docs/10-evolution-policy.md) §6).** budget 소진, 반복된 동일 failure, 평가 결함, 비재현, 권한 위반, 보호 family 퇴행, candidate 상한 소진이면 멈추고 사용자에게 보고해 결정을 받는다. 실제 소모한 compute는 실패·취소·재시도를 포함해 합계에 넣는다.

**ARCHIVE:** Melete에서는 N1의 독립 기여가 입증되지 않은 채 N2·N3 구성요소 연구가 진행됐고, J1 FAIL 뒤에야 같은 recipe 확대를 중단했다. 이 표는 그 두 시점을 앞으로 당겨 gate로 만든 것이다.

**P0(시험대)와 ET의 분기.** P0(시험대)의 결과에 따른 분기(어느 Transformer 방식이 성립하지 않을 때, 층 (ii)의 기반에서 arm이 돌지 않을 때 등)는 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §12를 따른다. 아래 표는 ET 쪽 상황을 더한다.

| 상황 | 먼저 할 일 | 허용되는 다음 행동 | 금지 |
|---|---|---|---|
| ET-3p의 절차 계약이 깨진다(P4, [17-einstein-test.md](/home/jimmy/repos/full-continual-learning/docs/17-einstein-test.md) §10.3의 EC-1~EC-7) | 원인(모델 형식·문맥 길이·누수 감사·호출 규칙·채점)을 분리해 보고 | 같은 pilot 대상으로 절차를 고쳐 다시 도는 것(dev). 시간캡슐 모델 교체는 사용자 결정 | Melete를 얹은 ET-3(P5)로 올라가기, 실패한 절차를 통과로 보고 |
| 누수 감사에서 누설도 3 항목, 시간 필터 위반, 시스템 안 현대 모델 호출이 발견된다 | 그 run을 INVALID로 표시하고 원인 분리 | 원인을 고쳐 새 manifest와 새 run으로 다시 시작 | 그 run을 결과에 포함, 소급 수정 |
| ET-4가 FAIL·INCONCLUSIVE·BLOCKED(사료 접근 등)이다 | 어느 가설과 범위를 기각하는지, 표본·식별성·검정력 중 무엇이 부족한지 구분 | 새 protocol·새 manifest·새 fresh cohort, 대안 대상으로의 전환(전환 규칙은 pilot 결과를 보기 전에 선언해 둔 것만) | PASS로 읽기, 같은 봉인 대상 재사용, 임계·대조·subset의 사후 변경, 「아인슈타인 테스트를 통과했다」 문구 |

2026-11-18판의 「학습 arm이 같은 base·같은 예산의 NP arm보다 낫지 않다」 행은 위 「같은 기반의 Transformer 방식보다 낫지 않다」 행에 합쳤다(`np0`는 Transformer 방식 대조군의 하나다).

## 8. 지속적으로 유지할 자산

**PROPOSAL (옛 §5 유지·확장).** 옛 목록을 유지한다: 실패 사례와 negative controls, data generators, source·recipe lineage, state compatibility tests, regression suite, 실제 비용 원장, reference catalog, specification·decision log. 테스트 수·문서량·커밋량을 연구 진전의 대표 지표로 쓰지 않는다.

- arm 정의표와 arm manifest(설정 hash). 세 군의 arm과 2026-11-12판 arm의 대응(§5 P1)
- 봉인 manifest와 evaluator 버전, sealed cohort 사용 기록(어떤 candidate에 썼는가)
- phase별 데모 시나리오 스크립트(UJ0…UJ6)와 실행 기록, 회귀 결과
- 세계 생성기와 split(train/dev/sealed), renderer 두 종류
- 결과 보고 생성기와 문구 검사기
- 이 문서의 capability × phase 표와 변경 기록
- ET의 stream manifest·rubric·probe 은행·누설 어휘 사전·핵심 입력 집합의 봉인 기록과 개봉 기록, 누수 감사 보고서, 모델 호출 원장(allowlist 검사), 사용한 시간캡슐 모델의 revision과 마감 probe 결과
- **(2026-12-02 추가) 시험대:** 정보 D의 원천과 분량 단계, 과제 Q 묶음과 채점기, dev/봉인 분할과 누수 점검 기록, TR-1B 장부 형식(다섯 값과 추가 장부). P1 이후 모든 phase가 같은 시험대를 쓴다
- **(2026-12-02 추가) 대조군:** Transformer 방식 arm의 구현과 설정 hash, 모델 층별 기준선 곡선, phase마다 그 기반으로 다시 돈 결과 기록(같은 기반 대조와 참고선을 구분)
- **(2026-12-02 추가) 재현 수준 표:** HOPE·Sleep의 어느 부분을 옮겼는지(P1-T17)와 그 갱신 이력
- **(2026-12-02 추가) store 형식:** schema 단위의 정의·색인 key·세 층 위치·version의 형식과 호환성 테스트
- ET-0·ET-1의 세계 설계(2026-11-18판 suite S-B·S-C)의 이월 설계 기록([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §11)

## 9. 기존 계획 대응표

**ARCHIVE·PROPOSAL.** 이 표는 옛 계획의 내용·새 위치·바뀐 점·이유를 남겨 숨기지 않기 위한 것이다. 첫 표의 「새 위치」는 2026-12-02판의 phase와 작업 번호로 고쳐 적었다. "새 위치"는 개념·설계·자산이 이어지는 자리이며 **완료의 승계가 아니다.** 옛 PASS/FAIL·실행 산출물을 새 phase의 완료로 이식하지 않는다. 쓸 만한 옛 산출물은 새 phase의 작업으로 다시 실행해 새 run ID로 기록하고, 재실행 전에는 NOT RUN으로 본다. 번호가 같아도 FCL P1–P5와 Melete P1–P4는 다른 계획이다. Melete는 private 저장소이므로 고정 커밋 `1d95136c3a64580ec25bc588c96c191eecb85b41`의 링크로 가리키며 접근 권한이 없으면 읽지 못할 수 있다([12-melete-lineage.md](/home/jimmy/repos/full-continual-learning/docs/12-melete-lineage.md) §5).

| 옛 계획 | 옛 단계 | 내용 | 새 위치(phase·작업) | 바뀐 점 | 이유 |
|---|---|---|---|---|---|
| FCL P0–P6 | P0 연구 계약 | 용어·state clocks·source boundary·baselines·평가 split·budget | P1-T01(용어·시계·source), T02(평가 split), T03(baseline·budget), T06(세계 생성기) | phase가 아니라 P1 앞쪽 작업 | 조사·계약 전용 phase는 실행 가능한 제품이 아니다(B17). 2026-11-03 선형 실험만으로 통합 P0 전체 완료로 부르지 않는 조항은 유지 |
| FCL P0–P6 | P1 얇은 통합 모델 | 작은 pretrained 모델 일부에 Titan sequence path + CMS FFN, 실제 입력·저장·재시작 | P1 전체(T04–T26). Titan sequence path와 CMS는 HOPE(Sleep) 군의 기제(T05·T08) | 모델·저장만이 아니라 CLI 전체 여정 + 세 군 + 대조군 + 망각·표면/구조 평가 + 사전 명세 readout | "분리된 module 테스트만 통과"를 완료로 보지 않는 옛 조항을 종료 gate로 강제 |
| FCL P0–P6 | P2 recursive computation | 같은 core의 1/2/4/… 반복, 중간-depth 출력, causal cache | P1 system 1/2 v0(경우별 r ∈ {1,2}, T21), P2(loop × depth 격자) | 단독 계층 phase가 아니라 같은 여정에 depth 축을 더함. 실패하면 P3로 이월하고 제품은 계속 동작 | 엔진만 만드는 phase 금지. 동일 입력 재호출은 개선이 아니라는 조항 유지 |
| FCL P0–P6 | P3 schema/controller | 문맥 관계 판단 + token routing + 선택적 update + halting | 규칙형 context switch v0와 system 1/2 v0는 P1(T20·T21), 학습된 판정·token routing·halting·선택적 조절은 P3 | 판정을 P1부터 가장 얇게 두고 P3에서 학습된 형태로 깊게 한다. 형성(이전 판의 accommodation)은 P1에서 되묻기로 얇게, P3에서 깊게. 쉬운 사례만 고른 평균 depth 감소 금지는 난이도 층화 요구로 유지 | 부품 완성 후 조립이 아니라 해상도 상승 |
| FCL P0–P6 | P4 experience+Sleep | binding·수정·ABA·replay·통합·deep-to-shallow | 경험·정정·ABA 기본형과 Sleep v0는 P1(UJ1, T18), 예외·ABA 확대는 P2, 형성은 P1(되묻기)·P3, replay 예산·store 정리·deep-to-shallow는 P4 | 한 묶음을 해상도 순서로 분산. 2026-12-02판은 Sleep을 P4에서 P1로 당겼다(출발점 HOPE(Sleep), D-50) | 경험 → 정정이 MVP 여정의 핵심이라 뒤로 미루면 P1이 MVP가 아니다. 저장·재구성 성공을 판단 효용으로 해석하지 않는 조항 유지 |
| FCL P0–P6 | P5 전체 retrofit 확대 | sequence/FFN 전환 범위를 단계적으로 증가 | §4 HOPE 기제 행: P1 일부 layer → P2 확대 → P5 범위·모델 확대 | 마지막에 한꺼번에가 아니라 매 phase 소폭 확대하고 전환마다 회귀 | 부분 layer 결과를 all-layer 성공으로 확대하지 않는 조항 유지 |
| FCL P0–P6 | P6 schema 외부화 | offload·version·retrieval·migration·delete | bundle v0와 삭제는 P1-T10·T13, schema store v0의 내리기·올리기는 P1-T19, store 규모·외부화 v0는 P4, retrieval·migration·multi-user는 P5 | 상태 경계를 P0(시험대)부터, store의 offload를 P1부터 실제로 둠(CORE-4) | 헌장 U10: 전면 구현은 후반이지만 상태 경계는 초기 설계부터. tensor shape/hash만 확인하면 통과가 아니라는 조항 유지 |
| FCL P0–P6 | 옛 §3 초기 실행 순서 8단계 | ① checkpoint·baseline pin ② wrapper 하나씩 ③ state·clock·cache 계약 ④ 고정 depth 재귀 ⑤ 관계 전이·few-shot ⑥ controller·선택적 쓰기 ⑦ 경험 후·Sleep 후 곡선 분리 ⑧ 검증된 범위 확대·외부화 | ①→T04·T06, ②→T05, ③→T01·T10, ④→P1(T21 최소형)·P2, ⑤→P1(T06·T12), ⑥→P1(context switch v0·system 1/2 v0)·P3(학습된 판정·선택적 조절), ⑦→P1(SE 대 SES 한 번)·P2(S0/SE/SES)·P4(Sleep 정리 뒤), ⑧→P4(외부화)·P5 | ⑤를 ④ 앞(P1)으로 당김 | 관계 전이·few-shot이 가장 빨리 검증할 핵심 가치(B02)이고 MVP 여정의 일부다 |
| 11-03 P0–P5 | P0–P5(단계별 내용 미확인) | 11월 3일 외부 fast-model 중심 계획. 원문 위치 미확인 — docs/09 §6 언급만. 이 저장소의 [2026-11-02-baseline.md](/home/jimmy/repos/full-continual-learning/research/2026-11-02-baseline.md), [README.md](/home/jimmy/repos/full-continual-learning/experiments/phase0/README.md), [02-discussion-history.md](/home/jimmy/repos/full-continual-learning/docs/02-discussion-history.md), [12-melete-lineage.md](/home/jimmy/repos/full-continual-learning/docs/12-melete-lineage.md)에는 단계 목록이 없다. [archive-manifest.json](/home/jimmy/repos/full-continual-learning/experiments/phase0/archive-manifest.json)이 원본 ZIP 안의 MELETE_RESEARCH_PLAN.md(22,448 bytes)를 "사용자 통합 모델 정정 이전 phase 포함"으로 지목하지만 원문은 이 저장소에 없다 | 매핑하지 않음 | 새 phase로 이식하지 않음 | 통합 System ONE 정정(U-T07) 이후 별도 fast 모델은 최종 목표가 아니다. 실험용 작은 모형·baseline·외부 teacher는 대조군·teacher로만 허용한다([05-integrated-architecture.md](/home/jimmy/repos/full-continual-learning/docs/05-integrated-architecture.md) §3) |
| 11-03 P0–P5 | P0 실험 산출물(Phase-0) | 합성 Bayesian linear prediction의 공유 연속 prior 실험. 통합 모델 PoC가 아니다([README.md](/home/jimmy/repos/full-continual-learning/experiments/phase0/README.md)) | 완료 승계 없음. 설계 참고만: 대조군 철학(isotropic·pooled·mixture·rotated·oracle)과 negative control → P1-T02·T03·T06 | 옛 PASS를 어느 phase 완료로도 세지 않음 | 선형 실험만으로 통합 P0 전체 완료로 부르지 않는 조항 유지 |
| Melete N0–N5 | N0 | H1–H5 audit + chronology·split·seed·oracle을 고정한 stream dataset + trace schema + baseline evaluator (합성 8개 수치 cue, D1–D8) | P1-T02·T06·T12 | D1–D8의 설계 원칙(split 단위 = history·mechanism·domain, evaluator 전용 oracle, 학습 전 snapshot 평가)을 F01–F12 부분집합과 2×2로 재구성. 효용 판정 없음 원칙 유지 | 측정 계약을 phase가 아니라 P1 앞쪽 작업으로 |
| Melete N0–N5 | N1 | neural memory·ordered trajectory·familiarity·전체 hit 강화·working graph compiler. 학습된 graph의 추가 이득 0.48%(대략 95% 구간 −3.07~4.04%)로 독립 기여 미입증 | P1 `mel-full` arm의 쓰기·읽기와 절제 arm(`mel-untrained`·`mel-nostore`), P1(context switch v0의 동화 경로 = familiarity 기반 빠른 처리), P3(학습된 판정·hit 경로 강화는 gate 후보) | 외부 graph가 아니라 모델 내부 state. 같은 예산 대조를 처음부터 둠 | N1의 meet 미충족인 채 N2·N3로 진행한 선례를 진입 규칙(§7)으로 막음 |
| Melete N0–N5 | N2 | 전체 hidden-state trajectory를 소비하는 latent-to-text reader + frozen LLM prefix. calibration 문장 exact all-state 29/256, terminal 38/256 | P5 외부 consumer 접점의 선택지(source pointer·terminal·all-state·learned interface를 같은 정보·예산으로 비교) | H4의 text interface를 필수 경로로 두지 않는다(정리자 추론, 사용자 확인 대기 — OPEN) | 통합 모델에서는 latent read를 hidden computation에 직접 연결할 수 있다. 전체 hidden-state 전달과 terminal·pointer 대조는 basis로 유지한다([12-melete-lineage.md](/home/jimmy/repos/full-continual-learning/docs/12-melete-lineage.md) §1, [05-integrated-architecture.md](/home/jimmy/repos/full-continual-learning/docs/05-integrated-architecture.md) §10) |
| Melete N0–N5 | N3 | multi-turn runner + 출력 재입력·compatibility·surprise·세 입력 학습·최초 query 재compile·중단 재개(실제 frozen Qwen consumer 3-turn smoke) | P1(반례·정정(조절) → 최초 과제 재평가 → 되묻기 → 재개·복원, 모델 내부 write), P3(compatibility·surprise 기반 학습된 판정. generated는 학습 신호이되 독립 근거가 아님) | 외부 frozen LLM 폐루프가 아니라 같은 모델 안의 write·재평가 | H5의 메커니즘은 계승하고 구조는 정정 |
| Melete N0–N5 | N4 | held-out 이력·도메인, cost-matched controls, causal ablation | P1(대조·인과 개입을 작게 시작), P2(첫 확증), P3(lesion·swap), P5(도메인·모델 확대 반복) | 뒤쪽 단계가 아니라 P1부터 작게 시작하고 P2에서 확증 | 대조 없는 구현 PASS가 효용으로 읽히는 것을 방지 |
| Melete N0–N5 | N5 | 효과가 분리된 구성을 Codex·Prime에서 제한된 실제 task에 연결 | P5 외부 consumer 연결 | 연결 대상이 Melete memory가 아니라 FCL 모델의 session 접점. 진입 조건을 추가 | B13·B14 |
| Melete J0–J5 | J0 측정 계약 | 시간순 경험 dataset, evaluator-only oracle, 식별가능성 audit, baseline, split·seed·예산·통계 protocol. 학습 효용 판정 없음 | P1-T02·T06, 봉인은 P1-T14 | 연구 gate가 아니라 P1 앞쪽 작업 | 측정 계약 전용 단계는 phase가 아니다 |
| Melete J0–J5 | J1 조건부 neural memory | 학습된 memory graph 대 fixed·no-memory-graph. 5pp gate. seed7 pilot에서 학습된 graph가 matched 대조보다 낮았고(−5.08pp·−3.52pp) 이후 후보도 gate 미달, 같은 recipe 확대 중단 | P1 절제 arm(`mel-untrained`·`mel-nostore`·`mel-alwayswrite`)과 사전 명세 readout(T14·T15), §7의 같은 recipe 확대 금지 | 연구 gate를 phase 안의 sealed readout으로 편입하고 진입 gate로 집행. J1의 수치(5pp·표본 계획·보정)는 이식하지 않고 FCL 자체 pilot 분산으로 봉인 | 효용 gate를 집행하지 못한 Melete 교훈 |
| Melete J0–J5 | J2 누적 학습 안정성 | observed·generated·derived 계보, 동일 root 반복, 독립 반례 후 회복, 선호 변화, root budget | P1-T01(계보 규칙), P2(F07 최소: 동일 root 재전송·틀린 generated 해석), P3(자기증폭·hit 강화의 포화·감쇠 진단) | 계보 규칙은 P1부터, 자기증폭 진단은 gate가 생기는 P3 | generated는 학습 신호이되 독립 evidence가 아니다([07-state-and-storage.md](/home/jimmy/repos/full-continual-learning/docs/07-state-and-storage.md) §2) |
| Melete J0–J5 | J3 trajectory readout | all-state·terminal·IR·pointer를 같은 held-out 이력·의미 필드에서 비교 | P5 외부 consumer 접점의 선택지(N2와 같음) | 필수 경로로 두지 않음(OPEN) | H4의 text interface를 필수가 아니라고 본 것은 U-T07 통합 구조에서 정리자가 도출한 추론이며 사용자 확인 대기다([12-melete-lineage.md](/home/jimmy/repos/full-continual-learning/docs/12-melete-lineage.md) §1) |
| Melete J0–J5 | J4 frozen LLM 효용 | raw history·RAG와 동일 consumer·prefix 위치·token/call 예산에서 비교 | P0(시험대)의 Transformer 방식 arm(`ctx-full`·`rag`·`agent`·`np0`)과 층 (i) 강한 frozen LLM 기준선(참고선), P1 같은 기반의 Transformer 방식 arm, P5 같은 기반 agent 대조 | 대조군을 phase 끝이 아니라 P0(시험대)부터 둠 | 외부 frozen LLM 경로를 강한 대조군으로 유지([01-intent-and-charter.md](/home/jimmy/repos/full-continual-learning/docs/01-intent-and-charter.md) §5) |
| Melete J0–J5 | J5 실제 continual 운영 | 제한 Codex·Prime 경로, 삭제 의존성, rollback, capacity·latency 상한 | P5. 삭제는 P1-T13(fast 한정) → P4(측정만) → P5(검증한 범위) | 삭제를 P1부터 얇게 시작 | source/revision·snapshot·root 중복 제어는 가져올 자산이다([12-melete-lineage.md](/home/jimmy/repos/full-continual-learning/docs/12-melete-lineage.md) §4) |
| Melete P1–P4 | P1 실험용 MVP | CLI session + 실제 frozen LLM·reader·저장소·도구, 갱신·재compile·재개·재시작·삭제. 한정된 structured 조건·한 task·짧은 history | FCL P1(Melete MVP). 외부 frozen LLM과 tool의 조합은 P0(시험대)의 `agent` arm(Transformer 방식 대조군) | P1은 외부 frozen LLM과 tool 작업이 아니라 retrofit 모델 자체가 응답하는 질의 여정. 같은 규칙(실제 의존성 E2E, mock 금지)은 유지 | FCL은 모델 제품이다(§1.3) |
| Melete P1–P4 | P2 반복 경험에 적응하는 같은 제품 | 독립 반례·잘못된 해석·동일 root 반복·조건 복귀 | FCL P2(예외·ABA 확대·F07 최소) + P3(형성. 이전 판의 accommodation) | 경험 종류를 넓히는 일과 정정 메커니즘을 나눔 | 정정 메커니즘은 대조할 기준선(P2)이 생긴 뒤에 설계한다 |
| Melete P1–P4 | P3 자연어와 새 상황으로 확장 | 의미 encoder·all-state alignment, 다중 독립 history | FCL P5(자연어 혼합 도메인, 등급 4) | 합성 family 3종 확증이 먼저 | 표면 변이를 분리한 뒤에 자연어로 간다(B16) |
| Melete P1–P4 | P4 제한된 native continual 제품 | Codex·Prime 경로, source 수정·삭제·rollback, coverage·비용 | FCL P5(외부 consumer). 삭제는 P1·P4·P5에서 점진 | 같은 번호라도 FCL P1–P4와 다른 계획이다. 대응은 이 표가 기준 | 관측한 범위만 보장하는 원칙 유지 |

**대응표의 근거 문서.** 옛 FCL 로드맵: [09-roadmap.md](https://github.com/jimmylegendary/full-continual-learning/blob/58613da820656953355ec38beb716206a60e189b/docs/09-roadmap.md)(2026-11-09 커밋). Melete N0–N5: [2026-10-12-neural-validation.md](https://github.com/jimmylegendary/melete/blob/1d95136c3a64580ec25bc588c96c191eecb85b41/docs/superpowers/plans/2026-10-12-neural-validation.md), [2026-10-12-neural-execution.md](https://github.com/jimmylegendary/melete/blob/1d95136c3a64580ec25bc588c96c191eecb85b41/docs/superpowers/plans/2026-10-12-neural-execution.md). Melete J0–J5·P1–P4: [2026-10-15-neural-judgment-roadmap.md](https://github.com/jimmylegendary/melete/blob/1d95136c3a64580ec25bc588c96c191eecb85b41/docs/superpowers/plans/2026-10-15-neural-judgment-roadmap.md). H1–H5: [neural-basis.md](https://github.com/jimmylegendary/melete/blob/1d95136c3a64580ec25bc588c96c191eecb85b41/docs/design/neural-basis.md). J1 진단: [2026-10-21-neural-judgment-j1-diagnostics.md](https://github.com/jimmylegendary/melete/blob/1d95136c3a64580ec25bc588c96c191eecb85b41/docs/implementation/records/2026-10-21-neural-judgment-j1-diagnostics.md). 더 오래된 Melete 학습 로드맵(A1–D3, 2026-10-11)은 N0–N5로 우선순위가 정정된 역사적 계획이라 새 위치를 따로 만들지 않았다: [2026-10-11-learning-roadmap.md](https://github.com/jimmylegendary/melete/blob/1d95136c3a64580ec25bc588c96c191eecb85b41/docs/superpowers/plans/2026-10-11-learning-roadmap.md). 이관 경계: [12-melete-lineage.md](/home/jimmy/repos/full-continual-learning/docs/12-melete-lineage.md).

**이름 충돌 정리 (2026-11-18 작성, 2026-12-02 개정, PROPOSAL).** 저장소에는 P0(시험대)·P6(ET)와 이름이 겹치는 것이 이미 있다. 아래 표는 위 표와 같은 열로 그 충돌을 정리한다. 새 phase는 문서에서 처음 나올 때 「P0(시험대)」, 「P6(ET)」로 쓰고, 2026-11-18판의 무학습 단계는 「P0(NP)」, 2026-11-03 계획은 언제나 「옛(11-03) P0」처럼 쓴다. 옛 PASS/FAIL·산출물을 새 phase의 완료로 옮기지 않는다는 위 원칙은 그대로다.

| 옛 계획 | 옛 단계 | 내용 | 새 위치(phase·작업) | 바뀐 점 | 이유 |
|---|---|---|---|---|---|
| 옛(11-03) P0–P5 | 옛(11-03) P0 | 11월 3일 외부 fast-model 중심 계획(위 「11-03 P0–P5」 행. 단계별 내용 미확인) | 매핑하지 않음. P0(시험대)–P6(ET)와는 이름만 같다 | 새 phase로 이식하지 않음 | 이름 충돌 방지. 옛(11-03) 계획의 이름은 언제나 「옛(11-03) P0」처럼 쓴다 |
| 옛 로드맵 P0–P6 (11-09 커밋) | P0 연구 계약 | 용어·state clocks·source boundary·baselines·평가 split·budget(위 「FCL P0–P6」 행) | P1-T01~T03·T06으로 흡수됨(2026-11-12 개정). 이 작업들은 지금 P0(시험대)가 먼저 구현한다. **P0(NP)와 P0(시험대)는 그 옛 P0를 되살린 것이 아니라 별개다** | 옛 P0는 조사·계약 전용 phase라 폐기됐다. P0(시험대)는 실제 CLI·실제 frozen LLM으로 도는 완결 제품(TR-1B의 시험대와 Transformer 방식 대조군)이다 | 옛 P0는 점진적 해상도 규칙(B17)과 어긋났다. 무학습 단계는 사용자 요청(2026-11-18)에서 왔고 역할은 D-49(2026-12-02)로 정해졌다 |
| 옛 로드맵 P0–P6 (11-09 커밋) | P6 schema 외부화 | offload·version·retrieval·migration·delete(위 「FCL P0–P6」 행) | P1-T10·T13·T19(bundle v0·삭제·store v0), P4(store 규모·외부화 v0), P5(retrieval·migration·multi-user)로 분산됨. P6(ET)와 무관하다 | P6(ET)는 외부화가 아니라 역사 아인슈타인 테스트 최종(ET-4)이다 | 옛 P6는 이미 분산돼 번호가 비었으므로 새 phase가 이름을 쓰되 충돌을 이 행에 남긴다 |
| Synthetic Phase-0 (experiments/phase0, ARCHIVE) | 합성 Bayesian linear prediction | 공유 연속 prior의 표본 효율 실험. 통합 모델 PoC가 아니다([README.md](/home/jimmy/repos/full-continual-learning/experiments/phase0/README.md)) | 완료 승계 없음. P0(NP)·P0(시험대)와 무관하다 | P0(시험대)의 결과를 Phase-0의 PASS로 읽거나 그 반대로 읽지 않는다 | [AGENTS.md](/home/jimmy/repos/full-continual-learning/AGENTS.md)의 「Synthetic Phase-0은 통합 neural model PoC가 아니다」 유지 |
| research/2026-11-09 추적 우선순위 | P0–P2 | 연구 추적 항목의 읽기 우선순위([2026-11-09-sbl-tracking.md](/home/jimmy/repos/full-continual-learning/research/2026-11-09-sbl-tracking.md), [11-research-agenda.md](/home/jimmy/repos/full-continual-learning/docs/11-research-agenda.md)가 인용) | phase가 아니다. 새 phase와 무관하다 | 새 문서에서 가리킬 때는 「추적 우선순위 P0」처럼 쓴다 | 이름 충돌 방지 |
| Melete P1–P4 | 전체 | 위 「Melete P1–P4」 행 | 위 행 그대로. P0(시험대)·P6(ET)와 무관하다 | 바뀐 점 없음 | 같은 번호라도 Melete는 다른 계획이다 |

**2026-11-18판 → 2026-12-02판 (PROPOSAL).** 2026-11-18판의 phase 7개와 원칙이 이번 개정에서 어디로 갔는지, 무엇이 없어졌는지 적는다. 2026-11-18판 본문은 이전 판의 고정 주소([09-roadmap.md](https://github.com/jimmylegendary/full-continual-learning/blob/d8f5ccd26804f7bdebb8077f531d19a3c36cc21b/docs/09-roadmap.md), [18-poc-nonparametric.md](https://github.com/jimmylegendary/full-continual-learning/blob/d8f5ccd26804f7bdebb8077f531d19a3c36cc21b/docs/18-poc-nonparametric.md))에서 읽는다. 아무것도 실행되지 않았으므로 완료의 승계는 없다.

| 옛 계획 | 옛 단계 | 내용 | 새 위치(phase·작업) | 바뀐 점 | 이유 |
|---|---|---|---|---|---|
| 2026-11-18판 | P0(NP) 제품 정의 | System ONE-NP: frozen LLM과 비모수 schema 기억으로 전체 flow(입력 → 인식 → 경로 선택 → 계산 → 출력 → 쓰기 → Sleep → 발견)를 도는 대역 | P0(시험대): TR-1B의 시험대와 Transformer 방식 대조군. `np0`는 그 가운데 가장 강한 대조군 | 제품의 대역이 아니라 대조군의 기준선을 만드는 단계. Melete에 관한 주장 없음 | D-49 (USER 2026-12-02) |
| 2026-11-18판 | P0(NP)의 UJ0 ①–⑭ | UJ1 ①–⑩의 NP arm 실행 + ⑪ Sleep, ⑫ 발견 run(ET-0), ⑬ ET-3p run, ⑭ 보고서 | UJ0을 TR-1B 시험대의 여정으로 다시 정의(단계 번호는 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §2) | UJ1의 상위 집합이 아니다. ⑪~⑬은 아래 행들로 옮겨 감 | D-49 |
| 2026-11-18판 | Sleep-NP | 오프라인 군집·병합·추상화, 재조합 후보, 자가 검사 | [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §11 이월 설계. Sleep은 P1의 HOPE(Sleep) 군에서 실제 Sleep으로 들어옴 | P0의 범위에서 뺌 | 출발점 HOPE(Sleep)(D-50). 무학습 Sleep 대역이 필요 없어졌다 |
| 2026-11-18판 | 발견 run(ET-0, suite S-B) | 합성 미시 발견 세계의 stream과 발견 곡선 | ET-0 도구 준비는 P1(T26), 탐색은 P2. 세계 설계는 docs/18 §11 | P0의 판정 대상에서 탐색으로 | 시험 순서(TR-1 먼저). 가정(D-48 추천안) |
| 2026-11-18판 | suite S-C(ET-1 탐색), suite S-D(선택) | 재분장한 역사 사례, frozen LLM 내부 schema 중첩 관찰 | ET-1 탐색은 P3~P4. S-D는 docs/18 §11 이월 설계(배치 없음) | P0의 범위에서 뺌 | 같은 이유 |
| 2026-11-18판 | ET-3p run | 무학습 NP 시스템을 공개 시간캡슐 모델에 얹은 절차 미리보기 | P4의 탐색(절차 계약). 시스템은 P0(시험대)의 `np0` arm으로 읽는다 | P0에서 P4로. ET-3(P5)의 사전 조건이라는 지위는 유지 | MD-1202-K. 가정(D-48 추천안) |
| 2026-11-18판 | suite S-A | 합성 조건부 판단 세계(2×2 표면/구조, 구조 family 2종) | 생성기는 TR-1B의 통제된 정보 원천으로 다시 쓴다(docs/18 §3). 관계 구조 세계는 P1-T06 | 분량 축에 맞게 키운다 | D-56 |
| 2026-11-18판 | P0(NP) 대조 arm 약 20묶음 | 기억 없음, 전체 이력, dense RAG, 요약 기억, 통찰·개념 기억 계열, 평면 schema, controller·Sleep·생명주기 절제 등 | P0(시험대) arm: `base`, `ctx-full`(← `ctx`), `ctx-compact`(← `summ`), `rag`, `agent`(새), `np0`, 선택 `np1`·`np2`. `insight`·`concept`의 자리는 docs/18 §4 | NP 내부 절제 arm은 대조군의 주 목록에서 빠진다 | MD-1202-C |
| 2026-11-18판 | V0-1~V0-17, P0-T01~T21, R01~R16 | P0(NP)의 검증 목록, 작업 표, 실행 행렬 | 새 번호는 V0-18·P0-T22·R17부터. 옛 번호의 처리(유지 / P1 이후로 이동 / 없앰)는 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §7·§8·§9의 대응표 | 같은 번호로 다른 뜻을 주지 않는다 | MD-1202-O |
| 2026-11-18판 | 대역 교체 원칙(MD-1118-O) | 모든 phase에 모든 feature가 NP 대역 또는 학습 모듈로 있고, 학습 모듈은 같은 예산의 NP arm보다 나을 때만 필요하다 | 없앰. 비교의 규칙(§1.3, MD-1202-I)이 대신한다 | NP는 대조군의 하나다. Melete의 이득은 같은 기반의 HOPE(Sleep)와 Transformer 방식에 대해 주장한다 | 세 군의 사다리(U-T16, CORE 출발점) |
| 2026-11-18판 | 「P1은 MVP」 해석 | P0(NP)가 뼈대와 전체 여정을 먼저 세우고 P1이 첫 학습 해상도 | P1이 Melete MVP. 뼈대는 P0(시험대)부터 | D-15 정리 | D-49 |
| 2026-11-18판 | P1 소형 retrofit(NMM·CMS), 규칙형 controller v0 | fast·learn·deep 경로, Sleep 없음, NP arm을 대조로 | P1 Melete MVP: HOPE(Sleep) 군 + 세 기제 v0(context switch v0의 동화·조절·형성, system 1/2 v0) + Sleep 한 번 | 경로 fast·learn·deep → 동화·조절·형성, hold → 되묻기. 작업 번호 T01~T16 유지, 새 일 T17~T26 | D-50, CORE-4~6 |
| 2026-11-18판 | P2 구조 family × depth | 고정 depth 격자, 첫 확증 | P2 system 1/2의 해상도(loop × depth, 경우별 계산 배분) | 같은 주제에 경우별 배분을 더함 | CORE-6 |
| 2026-11-18판 | P3 학습된 controller, 선택적 write, accommodation | 2026-11-18판 정의 그대로 | P3 context switch의 해상도 | 「accommodation(분기·create)」 → 형성. 조절은 P1부터 | 용어 정렬(CORE-1·5) |
| 2026-11-18판 | P4 Sleep, 세션 간 경험, 외부화 v0 | 2026-11-18판 정의 그대로 | P4 schema store의 해상도. Sleep v0와 store v0는 P1로 당김 | P4는 규모·DRAM offload 실측·Sleep 정리·세션 간·외부화 | CORE-4, 출발점 |
| 2026-11-18판 | P5 더 큰 모델과 시간캡슐 기반, 실제 consumer | 2026-11-18판 정의 그대로 | P5 규모 | 같은 기반의 agent 대조를 P5의 판정에 넣음(D-55에 따라 P1로 당길 수 있다) | 비교의 규칙(같은 기반) |
| 2026-11-18판 | P6(ET) | 시간캡슐 기반 + 봉인 대상 묶음, ET-4 | P6(ET) 유지. 「System ONE」을 「Melete」로 읽는다 | 바뀐 점 없음 | 제품 정의 유지(MD-1202-E) |
| 2026-11-18판 | ET 단 배정 | P0 ET-0 판정, P1 ET-0(학습 arm 대 NP arm), P2 ET-0 깊이 곡선, P3 ET-1, P4 ET-1·ET-2, P5 ET-3, P6 ET-4 | ET-0 P1~P2 탐색, ET-1 P3~P4 탐색, ET-2 P4 탐색, ET-3p P4, ET-3 P5 판정, ET-4 P6 판정 | ET는 TR-1의 판정이 선 뒤에 판정 대상이 된다 | MD-1202-K. 가정(D-48 추천안) |

## 10. 계산 자원과 결정 대기

**PROPOSAL.** 비용이 드는 선택(클라우드 GPU, 유료 API, 큰 모델 다운로드, 장시간 GPU 점유)은 결정 대기로 두고 사용자 결정 전에는 실행하지 않는다. 이 문서는 금액과 GPU-시간을 따로 추정하지 않는다. 계산 추정(**ESTIMATE, NOT RUN**)은 [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md)에 있고, 실측은 P0(시험대)의 spike와 P1-T04에서 한다. 아래 표의 금액은 docs/15의 2026-12-02 개정에서 옮긴 요약이고(ESTIMATE, 근거와 분포는 docs/15), §10-4에 남긴 두 문단은 그 이전 판의 기록이다. 금액은 「USD」로 쓴다.

### 10-1. 계산 자원

| 자원 | 확인된 사실 | 이 로드맵에 대한 판단 |
|---|---|---|
| host | CPU 16코어, RAM 27GB, GPU 없음. 메모리 압박이 잦다(2026-11-12 초안 작성 중 관측: swap 약 10GB 사용) | 무거운 실행은 직렬로 한다. runtime을 CLI와 별도 프로세스로 둬서 runtime만 재기동한다. host는 계약·E2E·회귀 gate(사용자 재현)·세계 생성·소규모 평가의 장소이고 학습 장소가 아니다(ESTIMATE: HOPE 기제 retrofit 135M급 run 1건(학습 1.5억 token 가정)이 host CPU에서 약 50–160시간, [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md) §4.1). P0(시험대)의 종료 gate는 host에서 재현할 수 있어야 한다(1회의 벽시계 17.2 / 28.6 / 54.4시간, P10 / P50 / P90, ESTIMATE, docs/15 §6.4. 회귀 때의 범위는 D-73). 상주(GPU) 층이 없으므로 store의 세 층을 host gate에서 어떻게 실현할지는 D-59 |
| 노트북 GPU | RTX 5070 Ti 12GB, SSH 접근(연결 간헐). **ARCHIVE:** Melete 2026-10-11 기록에서 12227MiB·Torch 2.9.1+cu128·sm_120을 확인했고 이번 개정에서는 재접속·재확인하지 않았다([2026-10-11-learning-roadmap-feedback.md](https://github.com/jimmylegendary/melete/blob/1d95136c3a64580ec25bc588c96c191eecb85b41/docs/implementation/records/2026-10-11-learning-roadmap-feedback.md)) | P1 135M급의 retrofit 학습·개발과 store 상주 층의 기본 후보. 12GB라 1.7B급 기반의 학습은 제한이 크고, 연결이 간헐적이라 checkpoint·재개가 필수다. 장시간 점유는 결정 대기(D-04). 시간 추정은 docs/15 |
| 로컬 llama.cpp의 Qwen3-8B (GGUF) | 추론 전용 양자화 형식 | retrofit 학습 대상으로 부적합하다(GGUF는 autograd 학습과 layer 개조에 쓰기 어렵고, 원본 8B bf16 가중치는 약 16GB라 12GB VRAM에 학습으로 맞지 않는다). P0(시험대) 층 (i)의 후보(D-19)와 세계 난이도 검사 |
| 로컬 llama.cpp의 Qwen3-Embedding-0.6B (GGUF) | 생성 모델이 아닌 embedding 모델 | retrofit 대상이 아니다. 2×2 설계의 표면 거리와 `rag` arm의 검색 보조 후보 |
| SmolLM2-135M(-Instruct) | 134,515,008 parameters. **ARCHIVE:** Melete E5에서 host CPU로 실행([2026-10-07-e5-self-feedback.md](https://github.com/jimmylegendary/melete/blob/1d95136c3a64580ec25bc588c96c191eecb85b41/docs/implementation/records/2026-10-07-e5-self-feedback.md)). Llama 계열 구조로 알려져 있으나 모델 카드·config 확인 필요 | P1 기반 후보(135M급, D-01·D-55)와 P0(시험대) 층 (ii)의 후보. 가중치 확보는 사용자 승인 뒤 |
| 지시를 따르는 1.7B급 이상 | 이 저장소에 있는 후보 이름은 Qwen3-1.7B(D-12의 추가 검토 후보, OPEN)다. 모델 카드·라이선스·도구 호출 지원은 이번 개정에서 확인하지 않았다 | P0(시험대) 층 (ii)의 둘째 후보(같은 기반의 `agent`가 되는 크기인지 확인)와 D-55의 선택지. 가중치 확보는 사용자 승인 뒤 |
| 외부 공식 코드 | Titan-Llama pin `sarahpannn/titans-pytorch@c60b4efaa3a3c6df4deebd57cbccf75947b87cad`. 라이선스 기록이 이 저장소에 없다([catalog.tsv](/home/jimmy/repos/full-continual-learning/references/catalog.tsv) A04). HOPE(A02)와 Sleep(A03)은 2026-12-02 검색 요약 수준의 조회에서 공식 코드와 가중치를 찾지 못했다([20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §6.1) | D-02. 결정 전에는 읽기·인용과 논문 식에서 재구현하는 경로로만 진행한다. HOPE(Sleep) 군의 재현 수준은 P1-T17 |
| runcrate 클라우드 GPU (유료 임대) | **ARCHIVE·스냅샷(2026-11-17·11-18 조회, 가격 변동 가능):** 시간 단위 과금(대부분 초 단위), 부팅은 과금되지 않음, 생성할 때 max runtime·idle shutdown을 지정할 수 있고 terminate는 로컬 디스크를 지운다. 상품 목록은 날마다 바뀐다. 소형 모델 학습 후보는 48GB급 1장 VM 시간당 약 USD 1.2–1.4(RTX 6000 Ada·L40S), 대형은 A100 80GB 약 USD 1.7·H100 약 USD 3.1–3.9(2026-11-17 기준). 현재 쓸 수 있는 키는 다른 프로젝트 계정에 속해 예산이 공유된다(N-11) | 비용 결정 대기(D-04). 위 시간당 가격은 2026-11-17 조회 값이고, docs/15의 2026-12-02 개정은 2026-11-18 스냅샷의 가격으로 계산했다(docs/15 §4). P0(시험대)의 대량 readout과 P1 이후의 학습·readout이 후보이고 host는 gate의 장소다. 사용자 비용 승인 전에는 인스턴스 생성·유료 API·GPU 사용·가중치 다운로드를 하지 않는다 |

### 10-2. 가정 (MD-1202-J)

**PROPOSAL.** 아래 다섯은 사용자가 아직 정하지 않은 결정의 추천안이다. 이 문서는 이 추천안을 가정으로 두고 썼고, 가정에 기대는 주요 자리(절과 표의 머리, 처음 나오는 문장)에 「가정(D-nn 추천안)」을 표시했다. 모든 문장에 붙인 것은 아니므로 오른쪽 열에 드는 내용은 표시가 없어도 가정으로 읽는다. 가정이 바뀌면 오른쪽 열의 곳을 다시 쓴다.

| 가정 | 내용 | 바뀌면 이 문서에서 달라지는 곳 |
|---|---|---|
| D-48 (a) | TR-1이 각 phase의 주 판정이고 ET는 TR-1의 판정이 선 뒤에 판정 대상이 된다. 그 전에는 도구 준비와 탐색이다 | 한눈에 보기, §1.4 phase 표의 「주 판정」·「탐색」 열, §4의 「시험 TR-2」 행, §5 각 phase의 종료 gate (4), §6의 효용 판정 열과 「2026-11-18판과 달라진 점」, §7의 ET 분기, §9의 ET 단 배정 행, P1-T26, D-27·D-39의 상태 |
| D-51 (i) | schema는 context별 low-rank 변화량이다 | §4의 「schema store: 단위와 정의」 행, §5 P1의 목표·T19·T11 OPEN 검사, §7의 「store의 증가」 행, §8의 store 형식 |
| D-52 (a) | TR-1A는 공통 checkpoint 위의 추가 학습 비교부터 한다 | §4의 「시험 TR-1A」 행, §5 P1의 목표·arm 정의표(`ft-full`·`ft-lora`·`ft-replay`)·T24·절삭 순서 4, §6-1의 B 행 |
| D-53 (a) | e2e 시간은 정보 투입 구간과 과제 구간을 따로 잰다 | §2의 budget meter와 장부 문단, §4의 「계산량·장부 측정」 행, §5 P0(시험대)의 깊이 변화 |
| D-57 (되묻기 뒤 create) | 찾지 못했을 때 되묻기 뒤 사용자의 답이나 추가 경험이 오면 새 schema를 만든다 | §1.1 CORE-5·U-T12 행, §2의 context switch 문단, §4의 「되묻기와 형성」 행, §4-1의 Create 행, §5 P1의 UJ1 ⑨·T20, §6-1의 CU 행 |

**새 결정 후보의 추천안도 가정이다 (PROPOSAL).** §10-5의 D-58 ~ D-77은 본문이 추천안을 기본으로 삼아 썼다. 그 가운데 gate의 정의나 수치를 바꾸는 것은 D-59 (a)(host gate에서 세 층의 실현), D-60 (a)(되묻기의 사용자 답을 대본으로 공급), D-62 (a)(삭제 보장은 Sleep 이전 state 한정), D-64 (a)(host gate에서 층 (i)의 served context 8,192), D-69 (b)(PAPER-0b는 P4 직후), D-73의 기본 (a)(정해지기 전에는 회귀에서 UJ0 전체), D-75 (a)(시간캡슐 기반 retrofit을 H200으로 계산)다. 사용자가 다른 선택지를 고르면 「정의」 칸의 문서부터 고친다.

### 10-3. 결정 표

**PROPOSAL.** D-01~D-54는 이전 판의 행을 지우지 않고 옮겼고(문장은 그 판의 것이다), 이번 개정으로 뜻이 바뀐 결정에는 마지막 열에 상태를 적었다. 「대기」는 사용자 결정 전이라는 뜻이다. D-55·D-56·D-57은 이번 개정에서 만들었고, 재편 작업에서 나온 후보 D-58 ~ D-77은 §10-5에 따로 있다. 추천은 PROPOSAL이며 결정된 것이 아니다. 어떤 비용도 승인되지 않았다. 행 안의 「P0」, 「NP arm」, 「V0-n」, 「P0-Tn」은 그 행을 쓴 날의 판(2026-11-12~11-18)의 뜻이다.

| ID | 결정 | 선택지 | 추천 | 비용 발생 | 결정자 | 상태 (2026-12-02) |
|---|---|---|---|---|---|---|
| D-01 | P1 base model | (a) SmolLM2-135M (b) SmolLM2-360M (c) Qwen3-0.6B (d) 1B급 | (a)로 골격·개발. T07·T12의 floor 검사에서 막히면 (b). 2026-11-17 후보 점검: 추천은 바뀌지 않는다. Granite-4.0-350M-Base(dense decoder, 한국어 포함)는 P5 후보, Qwen3.5-0.8B-Base(Gated DeltaNet 하이브리드)는 retrofit base로 부적합해 OPEN 후보로만 둔다([15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md) §6.2) | 가중치 다운로드(작음), 크기가 커지면 학습 시간 증가 | 사용자(크기 상향·다운로드 승인) | 대기. 2026-12-02판에서 「P1 기반」은 세 군의 공통 기반이다. 크기와 두 후보 병행은 D-55와 함께 정한다 |
| D-02 | Titan-Llama 코드 사용 방식 | (a) 라이선스 확인·허가 뒤 코드 사용 (b) 논문 식에서 재구현, 코드는 읽기·인용만 (c) 비공식 구현(lucidrains/titans-pytorch) 참고 | (b). 라이선스가 명시적으로 허용하면 (a) 재검토 | 재구현 공수(금전 비용 없음) | 사용자 | 대기. HOPE·Sleep도 공식 구현이 없어 같은 원칙(읽기·인용과 논문 식에서 재구현)을 따른다(P1-T17) |
| D-03 | P1 구조 family | (a) 역할–결과 규칙 세계 (b) 순서 추론 (c) 쌍 연합·cue→goal (d) 자연어 소규모 관계 그래프 | (a) 단독. (b)는 P2 family 후보 | 없음 | 사용자(방향), 설계 담당(세부) | 대기. P1의 관계 구조 세계는 P0(시험대)의 정보 원천(D-56)과 맞춘다 |
| D-04 | retrofit 학습의 계산 장소·시간 상한 | (a) host CPU만 (b) 노트북 GPU (c) 클라우드 GPU | 2026-11-12 추천(개정 대상): T04 실측 뒤 (b)의 시간 상한을 먼저 승인. (c)는 P5 전까지 보류. **개정 추천 (PROPOSAL·ESTIMATE(NOT RUN)·OPEN. 2026-11-17에 냈고 수치는 2026-12-02의 새 phase 정의로 다시 계산했다):** (b)로 P1 135M급 개발·T09를 시작하되 노트북 시간 상한과 재개 조건을 먼저 승인(135M급의 노트북 합계 P50 약 87.4시간. 1.7B급은 노트북으로 학습할 수 없다). (c)는 둘로 나눠 묻는다: ① P0-T25와 P1-T04의 소액 microbenchmark(ESTIMATE P50 약 USD 4.6 + USD 10, 상한 USD 16)를 승인 요청(한 번에 승인할지는 D-76), ② 학습·readout용 (c)는 microbenchmark로 보정한 phase별 비용 상한을 phase 시작 때 따로 승인(P0(시험대) 포함, N-11). '(c)는 P5 전까지 보류'는 근거가 약해 철회를 제안(클라우드가 먼저 필요해지는 곳은 P0(시험대)의 층 (i) 8B급 readout이다, [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md) §10). 결정은 사용자이고 OPEN | (b) GPU 장시간 점유, (c) 금전 | 사용자 | 대기. 2026-11-17 개정 추천의 수치(T04 P50 약 USD 7.6·상한 USD 12, P2 학습의 노트북 환산 P50 약 82시간)는 이전 phase 정의의 값이라 위 수치로 바꿨다 |
| D-05 | readout 통계 계획 | seed·world 수·candidate 수 상한: pilot 분산 기반 최소 n(구간 폭 계획) 또는 고정 소수 | 분산 기반, 상한만 먼저 승인(Melete J1은 candidate 3개 상한을 썼다, ARCHIVE) | 계산 시간 | 사용자(상한), P1-T14(수치) | 대기. P0(시험대)와 TR-1의 판정 값([자리표시자])도 이 결정의 확정 시점을 따른다 |
| D-06 | P1에 source 삭제 포함 | (a) fast 한정 얇게 포함 (b) P2로 이월 | (a). 저장·원장 뼈대를 P1에서 검증한다 | 작음(재생 공수) | 사용자 | 대기. 뜻이 바뀜: P1에 Sleep이 들어와 삭제 범위가 「fast state 한정」에서 「Sleep 이전 state 한정」으로(D-62) |
| D-07 | P1에서 sealed readout 실행 | (a) P1 종료 gate에 포함 (b) dev pilot까지만 하고 확증은 P2 | (a). 효용 gate를 집행하려면 필요하다 | seed × arm 실행 시간 | 사용자 | 대기. 대상이 TR-1B 같은 기반 세 군 비교와 TR-1A로 바뀜(P1-T15) |
| D-08 | 참고선 Qwen3-8B+raw history 도입 시점 | P1 / P2 / 미도입 | P2 | 로컬 추론 시간 | 설계 담당 제안, 사용자 확인 | 뜻이 바뀜. Qwen3-8B + raw history 참고선은 P0(시험대) 층 (i)의 강한 frozen LLM 기준선(`ctx-full` 등)이 대신한다. 정리 제안(PROPOSAL), 사용자 확인 대기 |
| D-09 | 세계 렌더링 언어 | 영어(SmolLM2) / 한국어(Qwen3 계열) | P1은 영어 합성 세계, 한국어·자연어는 P5 | 없음 | 사용자 | 대기 |
| D-10 | self-evolution 자동화 범위·예산 | 수동 유지 / P3부터 승인된 예산·search space 안에서 자동 | P1–P2는 수동·v1, P3 자동은 별도 승인([10-evolution-policy.md](/home/jimmy/repos/full-continual-learning/docs/10-evolution-policy.md) §6) | 자동 학습·GPU | 사용자 | 대기 |
| D-11 | 외부 agent 연결 대상·방식·시점 | codex / prime agent, tool(MCP) 대 endpoint | P4 종료 재검토에서 결정. 진입 조건은 §7 | 연결 공수 | 사용자 | 대기. P0(시험대)의 `agent` arm은 외부 consumer 연결이 아니다 |
| D-12 | 두 번째 base model·크기 | 다른 크기 / 다른 계열 | P4 종료 재검토에서 결정 | 다운로드·학습(클라우드 가능성. ESTIMATE(NOT RUN): 둘째 기반을 P1~P4 기반의 다음 크기로 가정하면 P5 합계는 P50 USD 4,129(P1~P4 기반 135M급, 둘째 기반 1.7B급)·USD 6,123(P1~P4 기반 1.7B급, 둘째 기반 4B급)이고 대부분이 시간캡슐 기반 retrofit이다, [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md) §6.6). 후보로 Granite-4.0-350M-Base(한국어·dense·Apache-2.0)와 Qwen3-1.7B를 추가 검토(OPEN) | 사용자 | 대기. D-55(같은 기반 agent 비교가 되는 크기)와 연결된다 |
| D-13 | 위상(phase) 조율(D) 실험의 배치 | P3 말미 / P4 / 미도입 | P3 종료 재검토에서 C(event/readiness)를 기준선으로 삼아 결정 | 계산 시간 | 사용자 | 대기(P3 그대로) |
| D-14 | schema 판단 구조(controller)의 최소형을 P1에 넣을지 | (a) P3에 두고 P1은 write 정책 접점만 (b) P1에 규칙형 controller v0(경로 선택만) (c) P1에 학습된 문맥 head | **(b)로 반영(2026-11-12 마스터 설계 판단, 사용자 확인 대기).** U-T07 원문은 핵심 거동을 "익숙하면 매우 빠르게, 덜 익숙하면 rapid learning, 더 낯설면 더 깊은 loop"로 정의하고 "이 과정에서 입력 문맥에 대한 schema판단 mlp나 구조를 넣어서"라고 했다. 점진적 해상도 규칙은 P1이 핵심 여정 전체를 얇게 관통하라고 요구한다. 초안의 추천 (a)는 원인 혼동을 우려했으나 `noctl` 대조 arm으로 경로 선택의 기여를 분리한다. (c)는 P3 | P1 공수 증가(controller v0·r=2 적응 학습·`noctl` arm) | 사용자 확인 | 뜻이 바뀜. 규칙형 controller v0(fast·learn·deep)는 context switch v0(동화·조절·형성과 되묻기)와 system 1/2 v0(경우별 loop·depth)로 나뉘었다. (b)의 방향은 CORE-5·CORE-6으로 유지된다. 사용자 확인 대기 |
| D-15 | phase 구성과 「P1은 MVP」 해석(§1.4 보충 주석) | (a) P0(NP)–P6(ET) 7개 phase. P0(NP)가 뼈대와 전체 여정을 먼저 세우고 P1이 첫 학습 해상도 (b) P0(NP)를 P1 앞쪽 작업으로 흡수(phase 6개, NP arm은 P1의 대조군으로만) (c) P0(NP)와 P1을 한 phase로 합침 | (a). 사용자 원문의 순서(POC를 먼저 하고 그 뒤에 단계별로 구현한다)와 매 phase가 전체 제품이라는 전역 규칙을 함께 만족한다. (b)는 POC가 별도 종료 gate를 가질 수 없다 | 없음 | 사용자 | 확인 대기. D-49(USER 2026-12-02)로 P0의 역할이 바뀐 데 따라 이 문서는 phase 7개, P0(시험대)는 학습 없는 시험대·대조군 단계, P1이 Melete의 MVP라고 읽는다(§1.4, MD-1202-E). 이 읽기는 PROPOSAL이고 사용자가 「P1은 MVP」와의 관계를 따로 정한 것은 아니다 |
| D-16 | P0의 NP 단 범위: NP-2(닫힌 꼴 선형 expert, 파라미터가 있다)를 「비모수」 대역에 포함할지 | (a) 포함 (b) 구현은 선택으로 두되 「비모수」 주장에서는 제외 (c) 제외 | (b). 비모수 주장에는 NP-0·NP-1만 넣는다 | 구현 공수 | 사용자 | 뜻이 바뀜. 「비모수 대역」 주장이 없어져 NP 단은 Transformer 방식 대조군 arm(`np0`, 선택 `np1`·`np2`)의 범위 질문이 됐다. 대기([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §12) |
| D-17 | §3 등급 2의 「실제 갱신」을 P0에서 「실제 비모수 state 쓰기」로 읽을지(§3 보충 주석) | (a) 그렇게 읽고 P0 문구에 「비모수」 태그를 단다 (b) 가중치 갱신이어야 하므로 P0의 상한은 등급 1 | (a) | 없음 | 사용자 | 새 읽기(MD-1202-F): P0에서 「실제 갱신」 = 「실제 LLM 호출과 실제 외부 기억 쓰기」. P0의 주장은 대조군 사이의 비교다. 사용자 확인 대기 |
| D-18 | P0 종료 gate에 sealed readout(등급 3 시도)을 포함할지(D-07의 P0판) | (a) 포함 (b) dev pilot(등급 2)까지만 하고 확증은 P1 이후 | (a). D-07과 같은 이유(효용 gate를 집행하려면 필요) | runcrate 대량 readout(승인 시. [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md)) | 사용자 | 뜻이 바뀜. 판정 대상이 V0-1~V0-17에서 새 V0(V0-18부터)의 기준선 주장으로 바뀌었다. 대기 |
| D-19 | P0의 frozen LLM 주 모델·복제 모델·backend와 가중치 확보 | (a) Qwen3-8B 계열(HF와 GGUF) (b) 다른 계열 8B급 (c) 후보를 더 조사 | (a)로 gate와 readout, 복제 모델은 선택. 후보 확인 뒤 재검토 | HF 가중치(8B bf16 약 16GB)와 시간캡슐 모델 다운로드, runcrate(D-04, N-11) | 사용자 | 대기. P0(시험대) 층 (i)의 모델 선택이다 |
| D-20 | P1 base 크기를 135M급으로 둘지 P0·시간캡슐 모델급(1.7B–4B급)으로 올릴지(D-01의 선택지 (a)–(d)에 상향 안을 더하는 질문) | (a) 135M급 유지 (b) 1.7B–4B급으로 상향 | P0의 V0-16 결과(P1 base급에서 NP-1이 성립하는가)를 본 뒤 결정. 기본은 (a) | 상향 시 P1 학습 비용 증가([15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md)) | 사용자 | D-55로 이어짐. 「V0-16」은 2026-11-18판 번호다. 판단 자료는 P0(시험대) 층 (ii)의 결과와 P1-T04. 대기 |
| D-21 | hold 경로를 P1 controller v0에도 넣을지(D-14와 연결) | (a) P1부터 fast·learn·deep·hold(hold는 쓰기 없이 trace만) (b) P1은 fast·learn·deep만 두고 hold는 P3부터 | 한쪽으로 고르지 않고 P0의 `np0-nohold` 결과를 본 뒤 결정한다. docs/16은 NP arm과 P1 학습 arm의 경로 집합이 같은 (a)를, docs/18은 기본 (b)를 제안했다 | (a)는 P1 공수 소폭(임계값 하나와 trace 필드) | 사용자 | CORE-5로 방향이 정해짐: 되묻기(이전 판의 hold)를 P1 context switch v0에 둔다(선택지 (a)). 사용자가 번호를 들어 확정한 것은 아니므로 확인 대기 |
| D-22 | NP 대조군의 충실도와 NP-0의 생성·판정 분리 | 계열 대조(요약 기억·통찰 기억·개념 기억 계열)와 그래프·연결 기억 계열 arm: (a) 핵심 연산만 구현한 간이판과 원본과의 차이 기록 (b) 대표 방법의 공식 구현 사용. NP-0의 분리: (a) 같은 LLM·같은 prompt 계열 (b) 판정을 로그우도 비교로 한정해 생성과 분리 (c) 별도 frozen 판정 모델 | 선행 연구 조사 결과를 본 뒤 결정. 먼저 간이판, NP-0은 (b) | 공식 구현 사용과 별도 판정 모델은 구현·계산 비용 | 사용자(NP-0 분리는 설계 담당 제안, 사용자 확인) | 뜻이 바뀜. Transformer 방식 대조군(`ctx-compact`, `agent` 등)의 충실도 질문으로 넓어졌다. 대기([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §4) |
| D-23 | 구현 위치와 Melete 파일 이관 방식 | (a) 공개 저장소의 `fcl/` 패키지에 파일 단위로 이관하고 옮기기 전에 비공개 내용을 점검 (b) 별도 저장소 | (a) | 이관 공수 | 사용자 | 대기 |
| D-24 | 이상 청사진의 feature 목록에 BF-D4(응답 형성과 불확실성 표현)를 더한 것의 수용과 기존 문서(docs/05·07·13·14) 용어의 개정 범위 | feature: (a) 32개(BF-D4 포함) (b) 31개(BF-D4를 BF-C2·BF-D1에 흡수). 용어: (a) 개정하지 않고 링크로만 연결 (b) 구현 착수 전에 별도 정합 개정 | feature (a). 용어 (a)이고 (b)는 P1 시작 전에 다시 본다 | (b)는 문서 공수 | 사용자(승인), 설계 담당(세부) | CORE-5로 방향이 정해짐: BF-D4를 수용한다(feature (a)). 확인 대기 |
| D-25 | CRUD 판정에서 branch와 create를 나눠 쓸지([14-schema-lifecycle-crud-and-joint-paper.md](/home/jimmy/repos/full-continual-learning/docs/14-schema-lifecycle-crud-and-joint-paper.md) §3의 「새 expert 할당 또는 분화」 한 칸의 분리. 「못 찾으면 create」의 트리거 해석은 N-4가 맡는다) | (a) 나눈다: branch = 같은 계열의 조건별 version 공존, create = 새 schema 할당 (b) docs/14처럼 create 하나에 분화를 포함 | (a). A→B→A 재방문의 보존과 새 구조 할당은 대조 arm과 평가가 다르다 | 없음 | 사용자 | 대기. branch는 형성의 한 방식으로 둔다(P3) |
| D-26 | 발견 feature 묶음과 가설 H-DISCOVER를 헌장에 올릴지(N-8의 U13 질문과 한 번에 묶을 수 있다) | (a) PROPOSAL·OPEN으로 유지하고 헌장은 개정하지 않는다 (b) 헌장 §4에 세 번째 중심 명제와 새 목표 항목을 더한다 | (a). 근거 문헌이 없고 효용이 NOT RUN이다. P0의 ET-0 결과 뒤에 재검토 | 없음 | 사용자 | 대기 |
| D-27 | 발견 feature(긴장 원장·재조합·후보 원리·통찰 사건·보고)의 학습 모듈을 어느 phase에 둘지 | (a) P3(학습된 hold gate)와 P4(Sleep 재조합·잠복 효과)에 둔다 (b) P5 이후로 미루고 P1–P4는 NP 대역과 측정만 한다 | (a). phase별 ET 단 대응(P3에서 ET-1 판정)을 따르려면 필요하다. P3·P4 공수가 늘고 상한은 그대로다 | P3·P4 공수와 계산([15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md)) | 사용자 | 뜻이 바뀜. ET를 판정 대상으로 두는 시점(D-48)에 따른다. 가정(D-48 추천안)에서는 P3·P4가 ET 탐색이므로 (a)의 근거였던 「P3에서 ET-1 판정」이 없어졌다. 대기 |
| D-28 | ET 대상 묶음(주력·pilot·대안과 묶음의 대상 수), 주력의 기반 checkpoint와 T0, 원문 「1904」의 읽기 | 묶음: (a) 주력 Einstein 1905, pilot Planck 1900과 Chadwick 중성자 1932, 대안 일반상대성 1915와 Turing 1936 (b) 주력을 일반상대성 1915로 교체 (c) 주력 둘(Einstein 1905와 Turing 1936). 기반·T0: (a) 1900년 이전만의 체인 checkpoint, T0 1900-01-01 (b) 표준 판 (c) 1905 마감 기반을 비교로 병행. 연도: 입력 구간의 끝을 구성요소별 발견 진술 시점으로 정의하고 「1904」를 오기(Y1) 또는 입력 구간의 끝(Y2)으로 읽는다 | 묶음 (a), 기반·T0는 (a)에 (c)를 병행, 연도는 구성요소별 정의를 유지. 근거는 [17-einstein-test.md](/home/jimmy/repos/full-continual-learning/docs/17-einstein-test.md) §5와 조사 기록의 후보 매트릭스 | 없음(후속 실행 비용은 docs/15) | 사용자 | 대기 |
| D-29 | 시간캡슐 기반 모델의 확보 방식(P5–P6), 모델별 라이선스 확인, 공개 상태의 재점검 주기 | 확보: (a) 공개 모델 사용 (b) 소형 자체 사전학습 (c) 중형 자체 사전학습. 라이선스: (i) 확인 전에는 그 모델을 쓰는 대안 대상을 보류 (ii) 저자에게 문의(외부 연락이라 이번 범위 밖). 재점검: phase 시작 때마다 1회 / 하지 않는다 | (a)를 기본으로 하고 (b)·(c)는 (a)가 맞지 않을 때의 선택지. 라이선스는 (i), 재점검은 phase 시작 때마다 1회 | (a) 가중치 다운로드, (b)·(c) 사전학습과 corpus 전처리 비용([15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md)의 확보 3안). 사용자 비용 승인 전에는 하지 않는다 | 사용자 | 대기 |
| D-30 | ET의 「입력」을 경험을 받는 학습자(L)로 읽을지 대화하는 동반 AI(C)로 읽을지([17-einstein-test.md](/home/jimmy/repos/full-continual-learning/docs/17-einstein-test.md) §2.4) | (a) L (b) C (c) 둘 다 | (a)를 기본으로 하고 C는 같은 stream 항목의 `render` 변형으로 ET-3 이후에 | 없음 | 사용자 | 대기 |
| D-31 | ET 판정의 사전 명세 선택: 입력 tier의 주 판정 단위, 용량–반응의 판정 x축, 머리 결과 채널(dev pilot 뒤 확정) | tier: A / A+B / 세 곡선 모두. x축: 날짜 / 항목 수 / token 수. 채널: 자발 / 중립 probe / 주제 probe / 과제 probe | 세 곡선을 모두 보고하고 주 판정은 A+B. 판정 x축은 항목 수(또는 token 수)이고 날짜는 기술용. 머리 결과는 중립 probe | 없음 | 사용자(dev pilot 뒤 확정) | 대기 |
| D-32 | T0 이후 세계 지식(W_delta)의 투입 방식과 모의 인물(closed-loop) 도입 | W_delta: (a) 인물이 읽은 것은 인물 stream에 흡수하고 사전 규칙으로 고른 공통 stream을 더함 (b) 주지 않음(원문의 「그 이후 특정 인물의 data」만) (c) 별도 stream만. closed-loop: (a) open-loop만 (b) 모의 인물 도입 | W_delta (a). open-loop로 고정하고 closed-loop는 후속 연구 | 모의 인물을 도입하면 현대 LLM 호출 비용 | 사용자 | 대기 |
| D-33 | ET 채점자 구성 | (a) 사람 전문가 2인 이상(맹검) (b) 사람 1인 + 보조 (c) 현대 LLM 패널만 | (a). 불가하면 등급 3 주장을 쓰지 않는다(등급 2 이하) | 사람 채점자의 시간과 보상 | 사용자 | 대기 |
| D-34 | P6의 등급 상한과 「아인슈타인 테스트 통과」 문구, 판정의 최소 수준 | 상한: 3 확정 / 4를 시도(두 번째 시간캡슐 기반·두 번째 봉인 대상 묶음). 문구: 금지 유지 / 허용. 최소 수준 [L*]: L3 / L4 | 상한 3, 문구 금지 유지, [L*]는 dev pilot 뒤 사용자 승인 | 4를 시도하면 기반과 사료 확보 비용이 늘어난다 | 사용자 | 대기 |
| D-35 | ET 사료의 접근·공개 범위·저작권 | 공개: manifest만 / 이용 조건이 허용하는 본문 / 봉인 중 비공개 후 판정 뒤 공개. 접근: (a) 무료 범위로 주력·pilot의 사료를 먼저 확인하고 구독은 P5 시작 때 결정 (b) 지금 구독 | 봉인 중에는 해시만, 판정 뒤 이용 조건이 허용하는 범위만 공개, 합성 입력은 누수 감사 뒤 공개. 접근은 (a) | 사료 이용 허가·편집판 구독 비용이 있을 수 있다(규모 미확인) | 사용자 | 대기 |
| D-36 | stream 구성에 현대 LLM과 번역을 쓰는 범위 | 현대 LLM 보조: 조건부 허용(입력 tier C 표시·누설도 채점·사람 감사) / 사람만. 영어 전용 기반에서 독일어 사료: (a) 영어 동시대 자료와 당대 영어 요약만 (b) 사람이 한 소멸 저작권의 번역만 (c) 현대 LLM 번역을 시스템 밖 구성 보조로 쓰고 입력 tier C와 누설도 채점을 붙임 | 조건부 허용. 독일어는 (a)와 (b) | 호출 비용 | 사용자 | 대기 |
| D-37 | 참고 영상의 정체 확인 | (a) 사람이 설명란·자막을 확인해 알려준다 (b) needs-resolution 유지 | (b) | 없음 | 사용자 | 대기 |
| D-38 | 논문 전략: 동반 논문 PAPER-0b(ET 절차·benchmark 논문)를 낼지, 논문 핵심 주장에 필요한 등급이 phase 상한보다 높을 때의 처리 | PAPER-0b: 낸다 / 내지 않고 PAPER-0에 흡수 / 나중에 결정. 등급 불일치: (a) 그 phase에 등급 3 조건을 채우는 작업을 더한다 (b) pilot 문구의 논문으로 낸다 | 논문별로 [19-paper-plan.md](/home/jimmy/repos/full-continual-learning/docs/19-paper-plan.md)가 두 안을 나란히 쓴다. PAPER-0b는 계획만 둔다. ET run이 P0(시험대)에서 빠졌으므로 「P0 직후」는 성립하지 않고, 시점은 P4 직후를 가정으로 둔다(D-69). 외부 발송·연락은 범위 밖 | (a)는 해당 phase의 공수·계산 증가 | 사용자 | 대기. 두 안을 나란히 쓰는 방식은 2026-12-02판 논문 계획에서도 유지(MD-1202-L) |
| D-39 | 외부 발견 benchmark 앵커: NP arm을 공개 benchmark(예: NewtonBench·LLM-SRBench) 한 곳에서 한 번 돌려 ET-0의 외부 타당도 증거를 만들지 | (a) P0 말미에 benchmark 1개에서 한 번 (b) 하지 않는다 | (a). 공개 데이터의 접근·라이선스를 확인한 뒤 | 계산 소량(이 run은 [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md)의 실행 행렬에 아직 없다) | 사용자 | 뜻이 바뀜. ET-0가 P0의 범위에서 빠져 「P0 말미」가 「ET-0 도구 준비(P1~P2) 뒤」로 읽힌다. 대기 |
| D-40 | 투고 준비 정책: (i) 제출 4주 전에 가장 가까운 선행 연구를 다시 조회하는 gate(2026-06 이후 preprint는 심사 전이다) (ii) PAPER-0b의 투고 성격 | (i) 둔다 / 두지 않는다. (ii) 평가·데이터 트랙형 / 저널형 / 일반 ML 본 트랙 | (i) 둔다. (ii) 2027 회차 공지를 확인한 뒤 평가·데이터 트랙형을 우선 검토 | 없음 | 사용자 | 대기 |
| D-41 | 외부 공개의 시점: 사전 등록(manifest hash)과 preprint | 사전 등록: (a) 봉인 때 hash만 공개 (b) 제출 때 공개 (c) 결과 공개 후. preprint: (a) 투고와 동시 (b) 결과 확정 뒤 (c) 하지 않음 | 사전 등록은 (a)이고 내용은 제출 때. preprint는 사용자 결정이다. 어느 쪽이든 외부 공개 행위이므로 승인 전에는 게시하지 않는다 | 없음 | 사용자 | 대기 |
| D-42 | 논문 단위 정책: phase마다 1편으로 고정할지, PAPER-0의 범위(주장이 넓다) | 단위: (a) 고정 (b) 인접 phase를 합본 (c) 일부 phase는 기술 보고로 대체. PAPER-0: (a) 한 편 (b) 둘로 분리(구조 전이·간섭·생명주기 / 경로·Sleep·발견·잠재 artifact) | 단위는 (a)로 시작하고 phase 종료 재검토에서 조정한다. PAPER-0은 계획을 한 편으로 쓰고 V0 결과를 본 뒤 분리를 결정한다 | 없음 | 사용자 | 대기. PAPER-0의 범위가 TR-1B 시험대와 기준선 보고로 바뀌어 「주장이 넓다」는 전제가 약해졌다 |
| D-43 | 핵심 주장이 FAIL일 때 negative-result판 논문을 낼지 | (a) 항상 낸다 (b) 핵심 주장 FAIL만 낸다 (c) 내부 기록만 | (b). 투고처는 별도 결정 | 작성 시간 | 사용자 | 대기 |
| D-44 | 논문 공개물의 범위 | (a) 세계 생성기·평가 harness·manifest·원장 요약·stream 목록과 해시 (b) (a)에 retrofit 가중치를 더함 (c) 공개하지 않음 | (a). 사료 원문과 비공개 경로는 제외한다. 가중치는 별도 결정 | 없음 | 사용자 | 대기 |
| D-45 | 논문 제목에 「Einstein」을 쓸지와 「통과」 문구 정책(D-34와 함께 본다) | (a) 쓰지 않는다 (b) 「Einstein-style」 수식어만 쓴다(PAPER-0b 작업 제목) (c) 제한 없이 | (b)는 PAPER-0b에만, PAPER-6 제목은 (a). 「통과했다」는 쓰지 않는다 | 없음 | 사용자 | 대기 |
| D-46 | P0 대량 readout의 서빙 방식과 보조 run의 모델 크기(D-19의 모델 선택과 함께 본다) | (a) HF eager 8B급 (b) 서버형 continuous batching (c) 4B급 복제·보조 run (d) 서버형과 4B급 (e) 서버형과 prefix 캐시 | (b)를 기본으로 검토하되 「같은 CLI·session 프로토콜·runtime 경로」의 동등성, prefix 캐시의 효과, 선택 arm `np1`을 돌릴 때의 hook 호환을 P0-T25에서 확인한 뒤에 정한다. 주 모델은 8B급을 유지한다 | 있음(ESTIMATE(NOT RUN), P0(시험대)의 runcrate P50: (a) USD 427 (b) USD 219 (c) USD 253 (e) USD 182. (d)는 다시 계산하지 않았다. [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md) §6.4) | 사용자 | 대기. 층 (i)의 긴 context 호출이 많아져 서빙 방식의 비중이 커진다. (e)는 2026-12-02에 더한 선택지이고, 확인 작업은 2026-11-18판의 P0-T04에서 P0-T25로 바뀌었다 |
| D-47 | 자체 사전학습용 다중 GPU 노드와 월 약정(D-29에서 소형·중형 자체 사전학습을 고를 때만 해당) | (a) 쓰지 않는다 (b) 소형 자체 사전학습에서만 4장 이상 노드 1개 | (a). D-29에서 자체 사전학습을 택하면 다시 묻는다 | (b)에서 있음([15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md) §6.9) | 사용자 | 대기 |
| D-48 | (2026-12-02) 시험 두 track의 순서와 ET를 판정 대상으로 두는 시점 | (a) TR-1(학습 한계의 확장)을 각 단계의 주 판정으로 하고 ET(TR-2)는 TR-1 통과 뒤에 판정 대상으로 올린다. 그 전에는 도구 준비와 탐색 (b) 지금처럼 P0(NP)부터 ET-0를 판정 대상으로 나란히 둔다 | (a). 원문의 순서(쉬운 시험 다음에 inductive bias 시험)를 따른다. 「통과 뒤」라는 조건과 「각 단계의 주 판정」은 작성자의 해석이다([20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §5) | 없음 | 사용자 | 대기. 이 문서는 추천안 (a)를 가정으로 두고 썼다(§10-2) |
| D-49 | (2026-12-02) 무학습 단계 P0(NP)의 역할 | (a) TR-1B(추론 시점 비교)의 시험대와 Transformer 방식 대조군(다 쓰기, compaction, agent, 그리고 가장 강한 형태로 비모수 schema 기억)을 완성하는 단계로 다시 정의 (b) 지금 정의를 유지하고 TR-1B를 더한다 (c) P0(NP)를 없애고 시험대를 첫 학습 단계의 앞쪽 작업으로 | (a). 학습 없이 만들 수 있고 뒤 단계 전부가 쓰는 대조군이다. D-15와 함께 정한다 | agent 방식 대조군의 호출량만큼 P0 계산이 는다(ESTIMATE(NOT RUN): P0(시험대)의 runcrate P50 USD 427, [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md) §6.4) | 사용자 | **결정 (USER 2026-12-02): (a)**. 사용자에게 물은 문구는 「추론 시점 비교의 시험대와 Transformer 방식 대조군(다 쓰기, compaction, agent)을 완성하는 단계로 다시 정의」였다. 비모수 schema 기억을 「가장 강한 형태」로 대조군에 넣는 것은 이 선택지의 문구에만 있었으므로 PROPOSAL이다(MD-1202-C) |
| D-50 | (2026-12-02) 「HOPE에서 시작」의 뜻과 Sleep의 시점 | (a) pretrained 소형 모델에 HOPE의 기제와 Sleep을 얹는다 (b) HOPE 구조를 작은 규모로 처음부터 학습한다 (c) 둘 다 | (a)를 주 경로로, (b)는 TR-1A에 필요한 범위만. 공식 구현을 찾지 못해 재현 수준을 밝혀야 한다. D-01·D-20과 함께 정한다 | 있음(ESTIMATE(NOT RUN): P1 합계 P50 USD 92(135M급 기반)·USD 399(1.7B급 기반), [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md) §6.5) | 사용자 | **결정 (USER 2026-12-02): (a)**. (b)는 TR-1A에 필요한 범위만 |
| D-51 | (2026-12-02) schema를 weight로 정의하는 첫 방식 | (i) context별 변화량(low-rank) (ii) 활성 기여도로 고른 weight 부분집합 (iii) 선택되는 expert 블록 | (i). HOPE가 이미 갱신하는 대상과 같아 더할 구조가 가장 적다([20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §6.3) | 방식에 따라 저장과 계산이 다르다(미추정) | 사용자 | 대기. 이 문서는 추천안 (i)을 가정으로 두고 썼다(§10-2) |
| D-52 | (2026-12-02) TR-1A(배포 전 학습 비교)의 범위 | (a) 공통 checkpoint 위의 추가 학습 비교만 (b) 작은 규모의 처음부터 학습 비교를 포함 | (a)부터 | (b)는 사전학습 비용이 든다(미추정, docs/15 OPEN-27) | 사용자 | 대기. 이 문서는 추천안 (a)를 가정으로 두고 썼다(§10-2) |
| D-53 | (2026-12-02) TR-1B에서 e2e 시간의 경계 | (a) 정보 투입 구간과 과제 구간을 따로 재고 둘 다 보고 (b) 과제 구간만 | (a) | 없음 | 사용자 | 대기. 이 문서는 추천안 (a)를 가정으로 두고 썼다(§10-2) |
| D-54 | (2026-12-02) 로드맵을 핵심에 맞춘 재편안으로 다시 쓸지 | (a) 다시 쓴다: 첫 학습 단계에 HOPE(Sleep) 기준선과 세 기제를 얇게 두고 로드맵·계산 계획·논문 계획을 함께 고친다 (b) 지금 순서를 유지한다 | (a) ([20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §7) | 재편 뒤 다시 추정했다(docs/15의 2026-12-02 개정. 요약은 §10-4) | 사용자 | **결정 (USER 2026-12-02): (a)**. 이 개정이 그 실행이다 |
| D-55 | (2026-12-02) P1의 기반 크기와, 같은 기반의 agent 방식 비교를 P1에서 할지 P5에서 할지 | (a) 135M급 하나로 P1의 세 군을 돌리고, 그 기반에서 되는 Transformer 방식 arm과만 같은 기반 비교. agent 방식과의 같은 기반 비교는 P5 (b) 135M급과 지시를 따르는 1.7B급 이상을 P1에서 함께 (c) 1.7B급 이상 하나로 P1 | P0(시험대) 층 (ii)의 결과(두 후보에서 어느 arm이 되는가)와 P1-T04의 실측을 본 뒤 정한다. 기본 추천은 (a)(PROPOSAL): 소형 기반에서는 도구를 쓰는 agent가 되지 않을 가능성이 있고 P1의 범위가 이미 크다. (a)를 고르면 P1의 agent 대비 비교는 다른 기반의 참고선이다(§1.3) | (b)·(c)는 P1의 학습·평가 계산 증가(ESTIMATE(NOT RUN), P1 합계 P50: (a) USD 92 (b) USD 485 (c) USD 399. P1~P4 합계 P50: (a) USD 986 (c) USD 4,080. [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md) §6.5) | 사용자 | 새 결정(MD-1202-H). D-01·D-12·D-20과 함께 본다 |
| D-56 | (2026-12-02) TR-1B·TR-1A의 「정해진 분량의 정보」로 무엇을 쓸지 | (a) 합성 조건부 판단 세계(2026-11-18판 suite S-A의 생성기를 분량 축에 맞게 키움) (b) 지어낸 세계의 문서 (c) 외부 공개 자료(모델 지식 마감 뒤의 글 묶음 등) (d) 조합 | 선택 기준표와 추천은 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §3·§12가 소유한다. 외부 후보는 이번 개정의 조사 기록(`research/2026-12-02-roadmap-restructure/`)에 있다 | (c)는 자료 확보·라이선스 확인 공수. 큰 다운로드는 사용자 승인 뒤 | 사용자 | 새 결정(MD-1202-G) |
| D-57 | (2026-12-02) 찾지 못했을 때 되묻기 뒤에 create로 잇는 순서(N-4와 연결) | (a) 되묻기 뒤 사용자의 답이나 추가 경험이 오면 새 schema를 만든다 (b) 되묻기만 하고, create는 구조적 새로움이 확인될 때만(N-4의 다른 해석) (c) 되묻기 없이 곧바로 create | (a). 사용자가 말한 것(못 찾으면 모른다고 밝히고 되묻고 학습 기회를 요구한다)과 2026-11-16의 「못 찾으면 create」를 잇는 읽기다. 이 문서는 (a)를 가정으로 두고 썼다(§10-2). create 트리거의 정의(N-4)는 그대로 열려 있다 | 없음 | 사용자 | 새 결정. 대기 |

**2026-12-02 결정 기록 (USER):** D-54는 (a) 다시 쓴다, D-49는 (a) 추론 시점 비교의 시험대와 Transformer 방식 대조군을 완성하는 단계, D-50은 (a) pretrained 소형 모델에 HOPE의 기제와 Sleep을 얹는 것이 주 경로다(처음부터 학습하는 방식은 TR-1A에 필요한 범위만). CORE-2의 읽기(「그 주관이 인과를 가지고 형성된 schema를 시험이 요구한다」)와 로컬 링크의 절대 경로 표기도 같은 날 정해졌다. 원문은 [2026-12-02-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-02-discussion.md)의 「사용자 원문: 결정」 블록이다. 이 개정이 D-54의 실행이다. D-48, D-51, D-52, D-53, D-57은 대기이고 이 문서는 그 추천안을 가정으로 두고 썼다(§10-2).

**이번 진술로 방향이 정해진 기존 결정 (PROPOSAL, 확인 대기).** 사용자가 번호를 들어 확정한 것은 아니다([20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §8): N-1(「melete」는 통합 모델의 이름으로 읽는다), D-21(되묻기를 P1에 둔다), D-24(BF-D4 수용), D-01·D-20(D-50·D-55와 함께 정한다), D-15(D-49로 정리), D-30(해석 L 쪽에 무게), N-4(되묻기 뒤 create는 D-57, 트리거 정의는 열림).

**새 행을 만들지 않고 기존 번호를 가리킨 것 (2026-11-18 작성, 문장은 그 판의 것):** D-01(P1 base model. D-20이 선택지를 넓힌다), D-04(계산 장소. D-19·D-29의 비용이 연결된다), D-05(통계 계획. P0·ET의 판정 기준 값 [δ]·[ε]·[L*]·seed 수는 D-05의 확정 시점을 따른다), D-07(P1의 sealed readout. D-18이 P0판), D-09(P1은 영어 합성 세계. P0 세계의 언어는 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md)가 밝힌다), D-12(두 번째 base model·크기. P5의 두 번째 base 후보에 시간캡슐 모델이 더해지며 확보 방식은 D-29), D-11(외부 agent 연결. 외부 consumer 접점을 P0부터 얇게 둘지는 이 결정에 합쳤고 추천은 위 §4 그대로 P5부터다), D-14(controller v0. hold는 D-21), N-3(Delete/Retain 정책의 phase), N-4(「못 찾으면 create」의 해석. branch와 create의 분리는 D-25), N-5(F22–F24·새 arm·실험 B), N-8(지속학습의 목적을 헌장 U13으로 올릴지. D-26과 묶을 수 있다), N-10(문서 검사기의 절대 링크 처리), N-11(FCL 전용 runcrate 키·예산), 11-12 감사 §5의 사용자 확인 #7–#11·#17(이상 청사진이 해당 feature에 가리킴). 논문·계산 단계의 후보 가운데 P0 대조군의 구현 출처는 D-22에, PAPER-0b를 낼지와 필요 등급이 phase 상한보다 높을 때의 처리는 D-38에, Ali 공동논문과의 관계는 N-6에, 실험 B의 배치는 N-5에, FCL 전용 키·예산과 P0의 클라우드 상한은 N-11(과 D-04)에, 시간캡슐 기반 확보 안은 D-29에, P1 base 크기는 D-20에 합쳤다. 비용이 드는 새 결정은 D-18·D-19·D-20·D-21·D-22·D-27·D-29·D-33·D-34·D-35·D-39·D-46·D-47이다.

**2026-11-17 갱신 (PROPOSAL, 그 날의 기록):** 11-12 이후의 새 사용자 원문(11-16 블록 2개, 11-17 요청)에 비춰 위 결정을 다시 봤다. 영향이 있는 것은 D-01·D-04·D-12(11-17 요청: runcrate 사용환경을 전제로 한 비용효율·품질 균형 계획)와 D-14(11-16 CRUD 블록: 문맥 기반 schema 탐색과 update/create 분기)다. 나머지 10개는 변화가 없다. 해소된 결정은 없고 전부 OPEN이다. 근거와 11-12 감사 §5의 사용자 확인 19건의 판정은 [2026-11-17-design-review.md](/home/jimmy/repos/full-continual-learning/research/2026-11-17-design-review.md) §7에 있다.

**결정 후보 (2026-11-17 CRUD·간섭 검토, PROPOSAL; 2026-11-18에 N-3·N-4·N-5 등으로 번호가 붙었다):**
- Delete/Retain(기능적 망각/보존)의 정책을 어느 phase에 둘지. 제안: 측정은 P1부터(이미 있음), 정책은 P4(offload·Sleep)에서 얇게, 압축·폐기는 P5. B01과 [2026-11-12-design-audit.md](/home/jimmy/repos/full-continual-learning/research/2026-11-12-design-audit.md) §5 #17이 미해결로 남긴 질문이다. 비용: P4 작업량 증가.
- 사용자 원문 "적합한 schema를 못찾으면 create"를 [14-schema-lifecycle-crud-and-joint-paper.md](/home/jimmy/repos/full-continual-learning/docs/14-schema-lifecycle-crud-and-joint-paper.md) §3처럼 '구조적 새로움이 확인될 때만 create'로 읽어도 되는지. 비용: 없음.
- low-rank expert를 schema 보관 단위의 기본 후보로 올릴지([11-research-agenda.md](/home/jimmy/repos/full-continual-learning/docs/11-research-agenda.md) §2의 열린 문제와의 관계). 비용: 없음.
- 두 가지 '삭제'(기능적 망각/보존 대 source 삭제) 용어 구분의 수용([07-state-and-storage.md](/home/jimmy/repos/full-continual-learning/docs/07-state-and-storage.md) §7). 비용: 없음.
- 신규 arm(`ftall`, `adapters`, `sel-*`)과 신규 family(F22·F23·F24)의 채택, 실험 B(Base/Instruct)의 도입. 비용: P2 계산 증가, 가중치 다운로드(D-01·D-12와 연동).
- expert 수·rank·검색 key·분화 기준·retention budget·압축 손실·commit 단위·정답 접근권([14-schema-lifecycle-crud-and-joint-paper.md](/home/jimmy/repos/full-continual-learning/docs/14-schema-lifecycle-crud-and-joint-paper.md) §9)은 아직 결정 항목이 아니다. self-evolution 탐색 변수에 넣을지는 [10-evolution-policy.md](/home/jimmy/repos/full-continual-learning/docs/10-evolution-policy.md) §3을 따른다.

### 10-4. 비용 문장의 정리

**2026-12-02 기준 (ESTIMATE, NOT RUN).** 새 phase 정의의 추정은 [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md)의 2026-12-02 개정에 있다. 요약은 다음과 같다(P10 / P50 / P90, USD, 가격은 2026-11-18 스냅샷).

| phase | P1~P4 기반 135M급 | P1~P4 기반 1.7B급 |
|---|---|---|
| P0(시험대)의 runcrate | 139 / 427 / 1,372 | 같음 |
| P1 | 44 / 92 / 219 | 171 / 399 / 1,025 |
| P1~P4 합계 | 382 / 986 / 2,988 | 1,624 / 4,080 / 11,178 |
| P5 | 1,136 / 4,129 / 16,610 | 1,834 / 6,123 / 21,913 |
| P6(ET) | 297 / 1,239 / 4,704 | 같음 |
| P0~P6(ET) 합계 | 2,979 / 7,638 / 23,726 | 5,575 / 13,595 / 35,206 |

host의 시간은 비용에 넣지 않았다. P0(시험대)의 종료 gate 1회는 host에서 벽시계 P50 약 28.6시간이다. 근거 없는 어림에서 나온 값이 많아 P90과 P10의 비가 phase에 따라 약 5~16배이고, P0-T25와 P1-T04의 실측으로 고친다. 두 열은 「그 기반을 골랐을 때의 가상 경로」이며 선택된 계획이 아니다(D-55). 값의 근거, 민감도, 「PAPER-k 묶음표」는 docs/15가 가진다(§3, §6.10). 승인된 비용은 없고 D-04·D-19·D-29·D-46·D-55·N-11은 OPEN이다.

아래 두 문단은 이전 판의 비용 문장을 금액 표기만 바꿔(MD-1202-N) 기록으로 남긴 것이다. phase 정의가 바뀌었으므로(특히 Sleep·store가 P1로, P0의 범위가 시험대로) 아래 수치를 새 phase의 추정으로 읽지 않는다. 문단 안의 절 번호(§6.7 ~ §6.11)와 작업 번호(P0-T04)도 2026-11-18판 docs/15·docs/18의 것이다.

- **ESTIMATE (2026-11-17 검토):** 위 비용 선택의 규모를 [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md)에서 가늠했다(NOT RUN). SmolLM2-135M 기준 P1의 클라우드 비용은 P50 약 USD 17(P10–P90 USD 10–35), P1–P4는 P50 약 USD 198(USD 86–516), P5는 두 번째 모델에 따라 P50 USD 205(360M)–USD 548(1.7B)이다. 노트북 환산으로 P2 학습만 P50 약 82시간이라 클라우드 사용 결정은 P2 시작 전에 필요하다. 가격은 2026-11-17 조회 시점이며 변동 가능하다. 어떤 비용도 승인되지 않았고 D-04는 OPEN이다.
- **2026-11-18 갱신 (ESTIMATE, NOT RUN):** 위 ESTIMATE의 수치(P1 P50 약 USD 17, P1–P4 약 USD 198, P5 USD 205–USD 548)는 2026-11-17 기준의 기록이며 고치지 않았다. 2026-11-18에 상품 목록이 192개에서 177개로 바뀌었고(바뀌는 것은 가격이 아니라 목록이다) 11-17 표를 오늘 가격으로 다시 계산하면 변화가 −0.0%에서 +0.3%다. 새 phase와 새 항목의 비용은 [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md)의 2026-11-18 갱신에 있다. P0(NP)는 §6.7, 시간캡슐 기반 확보 3안은 §6.8, 시간캡슐 기반 retrofit과 ET run은 §6.9, P1 base 크기 비교와 phase별 NP arm·ET 단 추가분은 §6.10, 논문별 실행 수·자원·시간·비용은 §6.11의 「PAPER-k 묶음표」다. 위 P5 수치는 두 번째 모델이 소형일 때의 것이며, 시간캡슐 기반 retrofit이 P5에 더해진 뒤의 P5와 P6의 수치는 docs/15가 따로 가진다(수치를 이 절에 복제하지 않는다). 모두 가정에서 나온 ESTIMATE이고 P0-T04 실측 전까지 바뀐다. 승인된 비용은 없고 D-04·D-19·D-29·N-11은 OPEN이다.

### 10-5. 2026-12-02 재편에서 새로 생긴 결정 후보 (D-58 ~ D-77)

**PROPOSAL.** 이번 재편에서 생긴 결정 후보다. 추천은 결정이 아니다. 번호는 이 표가 정하고, 선택지의 배경은 「정의」 칸의 문서에 있다.

| ID | 결정 | 선택지 | 추천 | 비용 발생 | 결정자 | 정의 |
|---|---|---|---|---|---|---|
| D-58 | 「HOPE(Sleep) 군」이라는 이름을 쓸 최소 재현 기준(P1-T17) | (a) 구조와 갱신 규칙을 옮기면 이름을 쓰고 재현 수준 태그를 필수로 단다 (b) Sleep을 포함한 학습 절차까지 옮겨야 이름을 쓰고, 못 미치면 「HOPE식」으로 부른다 (c) 언제나 「HOPE식」으로 부른다 | (a). 공식 구현이 없어 (b)의 확인이 어렵고, 태그와 문구 규칙 2가 과장을 막는다 | 없음 | 사용자 | 이 문서 |
| D-59 | schema store의 세 층(상주·내린 것·보관)을 GPU가 없는 host gate에서 어떻게 실현할지 | (a) host에서는 상주 = runtime 프로세스 안의 활성 영역, 내린 것 = 별도의 host 메모리 저장소, 보관 = 디스크로 실제로 옮기고, 「GPU 상주」에 관한 측정은 노트북·runcrate run에서만 한다 (b) 세 층의 gate를 노트북 GPU에서만 돈다 | (a). 종료 gate를 host에서 재현한다는 원칙을 지킨다. 적재 지연의 수치는 장치별로 따로 보고한다 | (b)는 노트북 점유(D-04) | 사용자 | 이 문서 |
| D-60 | UJ1 ⑨(되묻기)의 사용자 답을 자동 E2E에서 대본 입력으로 공급하는 것을 E2E 증거로 인정할지 | (a) 인정한다. 답 문장은 evaluator가 사전에 쓰고 oracle 비노출 규칙을 지킨다. 사람이 직접 답하는 데모를 phase 종료 때 한 번 기록한다 (b) 사람의 실제 응답만 인정한다 | (a). 실제 CLI·실제 모델·실제 store 쓰기는 그대로이고, 대본은 사용자 입력의 재현 가능한 형태다 | (b)는 사람 시간 | 사용자 | 이 문서 |
| D-61 | Transformer에 Sleep만 적용한 조건(가칭 `tf-sleep`)을 대조로 둘지. 2026-11-22 기록 §2는 Sleep 논문의 표에 Transformer에 Sleep을 적용한 조건이 있다고 정리했다 | (a) P1의 선택 arm (b) P2 이후의 보조 arm (c) 두지 않는다 | (b). Sleep과 HOPE 기억의 기여를 가르는 데 쓸모가 있지만 P1의 범위가 이미 크다. P1에서는 `hope-nosleep`과 `mel-nosleep`이 Sleep의 기여를 가른다 | 학습·평가 계산 소폭 | 사용자 | 이 문서 |
| D-62 | Sleep이 P1에 들어온 뒤의 source 삭제 보장 범위(D-06의 재검토) | (a) Sleep 이전 state 한정으로 보장하고 Sleep 이후의 삭제는 측정만 (b) 삭제 요청이 오면 마지막 Sleep 이전으로 되돌려 남은 source로 다시 재생 (c) P1에서 삭제를 빼고 P2로 | (a). (b)는 Sleep을 다시 도는 계산이 들고, 통합된 parameter에서의 완전 삭제는 P4·P5에서도 약속하지 않는다 | (b)는 재생·Sleep 재실행 계산 | 사용자 | 이 문서 |
| D-63 | 층 (ii)의 1.7B급 모델 | (a) SmolLM2-1.7B-Instruct(135M과 같은 계열) (b) Qwen3-1.7B(층 (i)과 같은 계열) (c) 둘 다 | P1의 기반 계열을 따른다(D-55, D-01과 함께). 그 전에는 (a). 크기만 다른 비교가 되기 때문이다. 두 모델 카드는 이 작업에서 읽지 않았다 | 가중치 다운로드(작음), readout 계산(docs/15) | 사용자 | [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §12.5 |
| D-64 | host 종료 gate에서 층 (i)의 served context 한도 | (a) 8,192로 줄여 gate를 돌리고 모델 카드 한도는 readout에서만 (b) 모델 카드 한도로 gate를 돈다 | (a). gate는 효용 판정이 아니라 전체 여정의 확인이며, (b)는 host 시간과 메모리가 크게 는다(docs/18 §8.4). P0-T25 실측 뒤 다시 본다 | 없음 | 사용자 | [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §12.5 |
| D-65 | 보류·되묻기 응답의 채점 | (a) 추정 답만 채점 (b) 보류·되묻기를 별도 범주로 세고 정답률과 따로 보고하며, 추정 답이 있으면 그것도 채점 (c) 되묻기 뒤 사용자 답을 주고 다시 채점 | (b). 오답과 보류를 섞지 않고 TR-1B의 기본 절차(마지막에 과제)를 유지한다. (c)는 D-57과 함께 P1 이후에 본다 | 없음 | 사용자 | [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §12.5 |
| D-66 | `agent` arm의 충실도 | (a) 고정 도구 묶음의 자체 간이 loop와 설계 차이 기록 (b) 공개 agent 구현 하나를 그대로 사용 (c) 둘 다 | (a)부터. 공개 구현은 조사 기록과 라이선스를 본 뒤 D-22와 함께 다시 본다 | (b)는 구현·계산 비용 | 사용자 | [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §12.5 |
| D-67 | 분량 단계의 기준 | (a) 모델마다의 served 한도 W에 대한 비율 (b) 모든 층에 같은 절대 token 수 | (a)를 주 축으로 하고 층 비교 그림에는 절대 token 축을 함께 낸다. 「그대로 다 쓰기」가 되는지가 모델마다의 한도에 달려 있기 때문이다(작성자의 읽기. 원문이 말한 것은 「매 호출 시 context length」를 재는 것이다) | 없음 | 사용자 | [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §12.5 |
| D-68 | TR-1B의 과제 `recall`(단순 회수)에 대응하는 평가 family | (a) 새 family로 등록한다 (b) B Schema의 B1(인출)과 F03에 흡수한다 | (b)부터. 같은 질문이라 새 번호가 필요한지는 P0(시험대)의 dev pilot을 본 뒤 정한다. family 등록 자체는 N-5와 함께 정한다 | 없음 | 사용자 | [08-evaluation.md](/home/jimmy/repos/full-continual-learning/docs/08-evaluation.md) §11 |
| D-69 | PAPER-0b의 시점과 범위. ET-0·ET-1·ET-3p run이 P0(시험대)에서 빠져 이전 판의 「P0 직후」는 추가 실행 없이는 성립하지 않는다 | (a) P2 직후에 ET-0 benchmark와 절차만 (b) P4 직후에 ET-0·ET-1·ET-3p 전부 (c) PAPER-6과 합본 (d) 내지 않음 (e) 이월 설계의 run(suite S-B·S-C, ET-3p 대상 1개)을 P0 직후에 따로 돌려 먼저 낸다 | (b). 세 단이 모두 갖춰지는 가장 이른 시점이고 가정(D-48 추천안)과 일관된다. (e)는 P0(시험대)의 「Melete에 관한 주장 없음」 범위와 가정에서 벗어난다. D-38과 함께 정한다 | 「PAPER-0b 묶음표」. (b)는 ET 탐색이 P1~P4의 계산에 이미 들어 있어 추가가 없고, (e)는 P50 약 USD 495(ESTIMATE, NOT RUN) | 사용자 | [19-paper-plan.md](/home/jimmy/repos/full-continual-learning/docs/19-paper-plan.md) §13 |
| D-70 | 논문 제목·초록에서 모델 이름을 Melete로 쓸지 | (a) 일반 서술(schema-based model)을 기본으로 하고 본문 첫머리에서만 프로젝트 이름을 밝힌다 (b) 제목에 Melete를 쓴다 | (a). 「melete」가 통합 모델의 이름인지(N-1)가 확인 대기이고 투고 전에 이름을 정해도 늦지 않다 | 없음 | 사용자 | [19-paper-plan.md](/home/jimmy/repos/full-continual-learning/docs/19-paper-plan.md) §13 |
| D-71 | HOPE(Sleep) 재구현(공식 구현이 없다)의 공개 단위와 보고 | (a) PAPER-1의 부록에 재현 수준 표만 싣는다 (b) 재구현 코드와 재현 수준 표를 별도 기술 보고로 공개한다 (c) 공개하지 않는다 | (a). 공개는 D-44의 범위와 라이선스 확인 뒤에 정한다. 커뮤니티 재현의 코드는 가져오지 않는다 | (b)는 정리·검토 공수 | 사용자 | [19-paper-plan.md](/home/jimmy/repos/full-continual-learning/docs/19-paper-plan.md) §13 |
| D-72 | TR-1A(배포 전 학습 비교)의 보고 단위 | (a) PAPER-1의 한 절(C1-17)로 얇게 보고 (b) D-52 (b)를 택해 처음부터 학습하는 비교를 더하면 별도 TR-1A 논문으로 낸다 | (a). 가정(D-52 추천안)과 일관된다 | (b)는 학습 계산 증가(「PAPER-1 묶음표」) | 사용자 | [19-paper-plan.md](/home/jimmy/repos/full-continual-learning/docs/19-paper-plan.md) §13 |
| D-73 | phase마다 앞 phase의 gate를 다시 도는 회귀에서 UJ0(P0(시험대)의 종료 gate)의 범위. UJ0 전체 1회가 host에서 벽시계 P50 약 28.6시간(ESTIMATE)이고 phase마다 더해진다 | (a) 매 phase에서 UJ0 전체(모델 세 종, 핵심 6 arm, 분량 3단계, 과제 4종)를 다시 돈다 (b) P0·P1·P6(ET)의 종료에서만 UJ0 전체를 돌고, 사이 phase에서는 여정 ① ~ ⑦을 층 (ii)의 한 모델과 핵심 arm의 부분집합으로 돈다 (c) 층 (i)을 회귀에서 뺀다 | (b). 다만 「앞 phase의 시나리오는 회귀 gate로 계속 통과한다」는 규칙(§1.2, §6)을 만족하는 부분집합이 무엇인지를 먼저 정해야 하고, 정하기 전의 기본은 (a)다. 어느 선택지에서도 여정 ① ~ ⑦은 끝까지 돈다 | 없음(host 시간) | 사용자 | [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md) §10-1, §6.4 |
| D-74 | 평가 harness의 세션 병렬·질문 배치 실행과, 그 실행이 직렬 실행과 같은 결과를 내는지의 동등성 시험을 P1-T04·P1-T12의 완료 판정에 넣을지 | (a) 넣는다 (b) 넣지 않고 직렬 실행으로 센다 | (a). P1~P4 비용의 가장 큰 레버다(ESTIMATE: 질문 배치가 1이면 P1~P4 합계 P50 USD 1,395(135M급 경로)·5,011(1.7B급 경로), 12이면 USD 814·3,647) | (b)에서 계산 증가 | 사용자 | [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md) §10-1, §3.4 |
| D-75 | 시간캡슐 기반(7.24B급) retrofit의 학습 메모리가 80GB를 넘는 문제(ESTIMATE: P50 약 96GB, P90 약 135GB) | (a) 메모리가 더 큰 GPU(H200) 1장으로 돈다(docs/15의 계산 가정) (b) retrofit하는 layer의 비율을 줄이거나 활성 재계산으로 80GB에 맞춘다(시험하는 질문이 달라진다) (c) 13B급 기반은 제외한다 | (a). 13B급은 H200도 넘을 수 있어 (c)를 함께 본다. D-29와 함께 정한다 | 있음(P5·P6(ET)의 비용을 지배한다) | 사용자 | [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md) §10-1, §6.6 |
| D-76 | P0-T25(서빙 실측)와 P1-T04(microbenchmark)를 한 번의 인스턴스 묶음으로 승인할지 | (a) 한 번에 승인한다(인스턴스 준비를 한 번 줄인다) (b) 따로 승인한다 | (a). 합쳐 P50 약 USD 15다(ESTIMATE). D-04의 ①과 함께 정한다 | 있음 | 사용자 | [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md) §10-1 |
| D-77 | P1의 기본 범위. 사용자 규칙은 「P1은 MVP: 핵심 사용자 여정 전체를 가장 얇게 관통한다」인데 이 문서의 P1은 작업 26개와 여러 절제 arm으로 크다 | (a) 지금의 범위를 두되, P1 안에서 가장 얇은 경로(§5 P1의 「절삭하지 않는 것」)를 먼저 끝까지 통과시킨 뒤 나머지를 더한다. 넘치면 절삭 순서를 따른다 (b) 처음부터 P1을 「절삭하지 않는 것」으로 줄이고 T13·T24·T25·T26과 선택·진단 arm을 P2로 옮긴다 | (a). TR-1A(T24)는 사용자가 든 쉬운 시험의 한 갈래(CORE-3)이고, T24·T25·T26의 계산은 P1 합계의 약 1할이다(ESTIMATE, docs/15 §6.5). 다만 (b)가 규칙의 글자에 더 가깝다 | (a)는 P1의 작업 시간이 더 든다 | 사용자 | 이 문서 §5 P1. 독립 검토(2026-12-02)의 지적에서 나왔다 |

## 11. 로드맵 재검토 규칙

**PROPOSAL (B07·B17).** 계획 상세도는 점진적이다. 이 문서는 P0(시험대)의 요약(작업 단위는 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §9), P1의 작업 묶음, P2~P6(ET)의 목표·gate까지만 쓴다. 상세 계획은 해당 phase를 시작할 때 쓴다.

1. **phase 시작.** 직전 phase의 종료 재검토(아래 4)를 읽고, 그 phase의 상세 계획(작업 단위를 파일·함수·테스트·명령 수준으로)을 별도 계획으로 써서 사용자 검토를 받는다. P1은 이 문서의 작업 묶음을 같은 방식으로 내려 쓴다. 해당 phase 열을 §4 표에서 「계획」에서 「확정 계획」으로 갱신하고 먼 phase는 목표·gate만 유지한다.
2. **phase 중.** 작업 단위마다 완료 판정 한 줄로 self-check한다. spike 결과가 계획을 바꾸면 즉시 §4와 §5를 고치고 변경 기록에 남긴다. 호스트 자원이나 권한 문제로 막히면 우회하지 않고 멈춰 보고한다.
3. **phase 종료: self-feedback 세 질문(B07).**

| 질문 | 무엇과 대조하나 | 판정 |
|---|---|---|
| 의도한 방향인가 | §1.1의 사용자 제약(CORE-1~6 포함), 헌장 U01–U12, 그 phase의 목표·상한 | 어긋나면 멈추고 보고 |
| 의도대로 구현됐는가 | Contract gate·자동 테스트·E2E 기록 | FAIL이면 같은 phase 안에서 개선(§7) |
| 단계 기준을 충족하는가 | 종료 gate 항목별 PASS/FAIL. Efficacy는 결과 상태와 등급을 따로 | PASS면 다음 phase 시작, FAIL이면 §7 분기. 권한·필수 인프라 문제로 막히면 멈추고 보고(BLOCKED) |

4. **로드맵 재검토(phase 종료마다).** (a) §4 표에서 도달한 셀과 계획한 셀을 대조한다. (b) 앞 phase 시나리오의 회귀 결과를 확인한다. (c) 주장별 등급이 상한 안에 있는지 확인한다. (d) 「미루는 것」 목록과 열린 결정(§10)을 갱신하고, §10-2의 가정 가운데 사용자가 정한 것이 있으면 가정 표시를 지우고 그 표의 오른쪽 열을 다시 쓴다. (e) 먼 phase를 쪼개거나 합칠지 결정한다(특히 P5). (f) 변경 기록에 남긴다.
5. **재검토가 막지 못하는 것.** 이 절차는 사용자 승인을 대신하지 않는다. 범위·예산·권한이 바뀌는 변경은 사용자 결정(§10)을 거친다.

**점진적 해상도 자체 점검표 (2026-12-02 개정, PROPOSAL).** phase마다 사용자 전역 규칙(B17)의 네 질문에 답한다. 모든 phase는 「예, 아니오, 아니오, 아니오」여야 하고 하나라도 어긋나면 그 phase를 다시 나눈다. 근거는 각 phase의 종료 gate (1)이다.

| phase | 실제 UI와 실제 의존성으로 끝까지 도는가 | 한 계층만 만드는가 | mock만으로 도는가 | 조사만 하는가 | 근거(종료 gate) |
|---|---|---|---|---|---|
| P0(시험대) | 예. 실제 `fcl` CLI, 실제 frozen 공개 가중치 LLM, 실제 외부 기억 쓰기·저장·재시작으로 UJ0 전체(정보 투입 → 과제 → 채점 → arm 비교 → 복원 → 수정·삭제 뒤 재평가) | 아니오. 시험대만이 아니라 `agent`·`np0` arm이 실제로 정보를 쓰는 기억 시스템이다. 학습이 없을 뿐 여정 전체가 돈다 | 아니오 | 아니오. 정보 원천의 조사와 모델 확인은 앞쪽 작업이다 | §5 P0(시험대) 종료 gate (1), [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §9 |
| P1 | 예. 실제 CLI·실제 pretrained 가중치·실제 test-time 쓰기·실제 store 내리기·올리기·실제 Sleep·실제 재시작으로 UJ1을 세 군에서 | 아니오. 세 기제와 Sleep이 모두 얇게 있고 세 군이 같은 시험대에서 돈다 | 아니오(되묻기의 사용자 답은 대본 입력일 수 있다. D-60) | 아니오. 재현 수준 정하기(T17)는 spike이며 앞쪽 작업이다 | §5 P1 종료 gate (1) |
| P2 | 예. UJ2를 arm × loop·depth 격자로 | 아니오. 세 기제 전부가 돌고 system 1/2가 깊어진다 | 아니오 | 아니오 | P2 종료 gate (1) |
| P3 | 예. UJ3의 학습된 판정 trace와 복원 | 아니오. context switch가 깊어지고 나머지는 유지된다 | 아니오 | 아니오 | P3 종료 gate (1) |
| P4 | 예. 실제 Sleep·store offload/reload·세션 간 재시작(UJ4) | 아니오. store가 깊어지고 나머지는 유지된다 | 아니오 | 아니오 | P4 종료 gate (1) |
| P5 | 예. 실제 agent·더 큰 기반·외부 consumer(UJ5) | 아니오 | 아니오 | 아니오 | P5 종료 gate (1) |
| P6(ET) | 예. 실제 CLI, 실제 시간캡슐 기반 가중치, 봉인된 인물 stream의 시간순 투입(UJ6) | 아니오. 평가만 하는 phase가 아니라 P5까지의 기제가 긴 인물 stream 위에서 도는 제품이다 | 아니오 | 아니오. 사료 조사와 stream 구성은 P6 앞쪽 작업이다 | P6(ET) 종료 gate (1) |

**변경 기록.**

| 날짜 | 변경 | 이유 | 영향 |
|---|---|---|---|
| 2026-11-12 | 점진적 해상도 규칙에 맞춰 로드맵 전면 재구성(초안, PROPOSAL) | 옛 P0–P6가 B17과 어긋남(문서 맨 앞 상자) | 전 절. 옛 §2·§4·§5·§6은 갱신해 유지 |
| 2026-11-12 | 검수 반영: 규칙형 controller v0와 deep 경로(r=2)를 P1에 넣고 `noctl` 대조를 추가(D-14), H4 text interface 서술을 OPEN으로 낮춤, B 번호 기간 정정 | U-T07 원문과 점진적 해상도(핵심 여정 전체를 P1에서), 설계 감사의 H4 판정(정리자 추론) | §1.1·§1.2·§1.4·§2·§4·§5 P1–P3·§6·§9·§10 |
| 2026-11-17 | 델타 설계 반영 감사의 편집 반영: 11-12 감사 이후 동기화 자료(docs/13·14, 11-16~17 기록)와 사용자 공유 링크 연구 카드의 항목별 대조 결과를 §1.1(U-T12·U-T14 행)·§4-1(CRUD 대응)·§5 P1·P2·P4의 주석과 후보 readout·§6-1(간섭·CRUD 실험 배치)·§10(결정 후보·열린 결정 영향)으로 옮김(전부 PROPOSAL·OPEN, 구현·실행 0회) | 사용자 요청(2026-11-17) '오늘 날짜 기준으로 다시 검토해봐'와 '저장소 반영'. 근거: [2026-11-17-design-review.md](/home/jimmy/repos/full-continual-learning/research/2026-11-17-design-review.md) | §1.1·§4-1·§5 P1·P2·P4·§6-1·§10. phase·데모 시나리오·넓이/깊이 변화·보장과 상한·종료 gate·미루는 것은 바뀌지 않음 |
| 2026-11-17 | 계산 자원 계획 추가: runcrate 클라우드 GPU 사용 계획([15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md)) 신설, §10의 자원 표·D-04·D-01·D-12 개정안 제안(전부 OPEN, 비용 승인 없음) | 사용자 요청(2026-11-17): Melete 구현·학습에 runcrate를 과하지도 최소도 아닌 사양으로 쓰는 방법 | §10과 신규 문서. phase·데모 시나리오·넓이/깊이·보장과 상한·종료 gate·미루는 것은 바뀌지 않음 |
| 2026-11-18 | 사용자 요청(2026-11-18)에 따라 phase를 P0(NP)–P6(ET) 7개로 보충: 머리 상자 개정 주석, §1.2·§1.3 주석, §1.4 보충 phase 표와 「P1은 MVP」 해석 주석, §3 상한 보충 행과 「실제 갱신」 읽기, P0(NP) 절·P6(ET) 절 신설(UJ0·UJ6), §4 보충 표(NP 대역 / 학습 모듈), P1–P5 조정 주석, §6 회귀 gate 보충 행, §7·§8·§9 보충, §10 새 결정 후보, §11 점진적 해상도 자체 점검표(전부 PROPOSAL·OPEN, 구현·실행 0회) | 사용자 요청(2026-11-18): 이상 청사진, 모델 학습 없는 비모수 POC 먼저, 단계별 구현·논문 계획, 아인슈타인 테스트 설계. 근거: [2026-11-18-blueprint-et-design.md](/home/jimmy/repos/full-continual-learning/research/2026-11-18-blueprint-et-design.md) | 기존 P1–P5의 데모 시나리오·넓이/깊이 변화·보장과 상한·종료 gate·미루는 것은 바뀌지 않았다(조정 주석만). 앞뒤에 phase가 더해졌고 NP arm이 이후 모든 phase의 영구 대조군이 된다 |
| 2026-11-18 | 통합 보충: §10에 새 결정 D-39~D-47(논문·공개·계산 쪽)을 잇고 기존 번호(N-5·N-6·N-11·D-20·D-22·D-29·D-38)와 겹치는 후보를 합친 것을 적음, 11-17 비용 수치 아래에 「2026-11-18 갱신」 주석을 더함, P6(ET) 종료 gate의 판정 대상 주장을 [19-paper-plan.md](/home/jimmy/repos/full-continual-learning/docs/19-paper-plan.md)의 C6-1~C6-4로 맞춤, 설계 작업의 가칭 결정 번호를 최종 번호로 바꿈(전부 PROPOSAL·OPEN, 구현·실행 0회) | 같은 요청(2026-11-18)의 통합 작업. 근거: [2026-11-18-blueprint-et-design.md](/home/jimmy/repos/full-continual-learning/research/2026-11-18-blueprint-et-design.md) §4–§6 | §10·§5 P6(ET) 종료 gate. 앞 행의 phase·데모 시나리오·넓이/깊이·보장과 상한·종료 gate 구조는 바뀌지 않았다 |
| 2026-12-02 | 사용자의 핵심 재진술(2026-12-02) 반영: 머리 상자에 보충 주석(용어, 시험의 순서, 출발점), §10에 결정 D-48~D-54 추가. phase 표, 종료 gate, 작업 단위, 비용 수치는 바꾸지 않았다 | 사용자가 Melete의 변할 수 없는 핵심(학습 방식, 목표, 시험 2 track, 세 기제)과 HOPE 출발을 밝혔다([2026-12-02-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-02-discussion.md)) | 「accommodation」을 읽는 법이 바뀌었다(본문의 뜻은 schema formation). phase 재편은 D-54 승인 뒤의 작업이다 |
| 2026-12-02 | D-54(USER)의 실행: 로드맵을 하나의 본문으로 다시 썼다. 이전 머리 상자 셋을 경위 한 문단으로 줄임. 세 군의 사다리(Transformer → HOPE(Sleep) → Melete), P0(NP) → P0(시험대)(D-49), P1 = Melete MVP(HOPE(Sleep) 군과 세 기제 v0, Sleep 한 번, D-50), P2~P4를 기제별 해상도로, TR-1을 각 phase의 주 판정으로(가정 D-48), 비교의 규칙(MD-1202-I)이 대역 교체 원칙(MD-1118-O)을 대신함, §2 뼈대에 세 군과 세 기제를 넣음, §3에 보충 둘(MD-1202-F)과 새 상한표, §4 표를 7열·새 행으로 다시 씀(옛 행 이름 대응표 포함), §4-1을 동화·조절·형성 용어로, §5 P1에 `hope-`·`mel-` arm 정의표와 2026-11-12판 arm 대응, 작업 T17~T26과 번호표, 절삭 순서, §6 회귀표 UJ0~UJ6, §6-1에 대응 시험 열, §7에 세 군의 분기 여섯 행, §8에 시험대·대조군 자산, §9에 2026-11-18판 → 2026-12-02판 표, §10에 상태 열·가정 표·D-55~D-57·새 결정 후보 D-58 ~ D-77(§10-5)·새 phase 정의의 비용 요약(§10-4), 금액 표기를 USD로(MD-1202-N), §11 자체 점검표(전부 PROPOSAL·OPEN, 구현·실행 0회) | 사용자의 핵심 재진술과 결정(2026-12-02, [2026-12-02-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-02-discussion.md), [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md)) | 전 절. 절 번호 §1~§11과 결정 번호 D-01~D-54, P1 작업 번호 T01~T16은 유지. 이전 판은 고정 주소(커밋 d8f5ccd)로 남긴다 |

# 15. 계산 계획: runcrate 클라우드 GPU를 과하지도 모자라지도 않게 쓰는 방법

**상태 라벨:** 이 문서는 **PROPOSAL**과 **ESTIMATE**(계산 추정, **NOT RUN**)다. 사용자가 승인한 비용·사양·일정이 아니며, 어떤 인스턴스도 만들지 않았고 GPU·유료 API·가중치 다운로드도 쓰지 않았다. 사용자가 한 말(**USER**)은 §1에 날짜와 함께 따로 적었다. 과거 기록(**ARCHIVE**)은 이번에 재확인하지 않았다. 미해결은 **OPEN**이다. 「가정(D-nn 추천안)」이라고 표시한 문장은 아직 사용자가 정하지 않은 결정의 추천안을 가정으로 둔 것이다(§3.2). 최초 작성 2026-11-17, 2026-11-18 갱신과 2026-12-02 개정을 거쳐 **2026-12-03 개정**(마지막 개정: 2026-12-03. 2026-12-23에 아래 주석과 변경 기록 한 행을 더했고 추정 본문은 다시 계산하지 않았다).

**2026-12-23 주석 (USER 결정의 기록).** 두 가지가 바뀌었다. 첫째, 사용자가 2026-12-08에 「runcrate, oci, blaze를 적극 활용. 노트북 사용 금지」라고 정했다. 그래서 이 문서가 노트북 GPU에 배정한 실행과 노트북 시간 어림, 「P0와 P1의 기본 계획은 클라우드 비용 0」은 유효하지 않다(지우지 않았다). 실제 가중치를 쓰는 실행은 빌린 GPU 인스턴스와 클라우드의 CPU 서버에서 한다. 둘째, 사용자가 2026-12-23에 첫 구간의 상한을 승인했다: 시험대 MVP(P0-1)는 빌린 GPU USD 8과 클라우드 CPU 서버 USD 10, P1a 첫 구간은 빌린 GPU USD 12와 클라우드 CPU 서버 USD 3이다(새 돈을 넣지 않는다). 위 상태 라벨의 「사용자가 승인한 비용·사양·일정이 아니며」는 이 문서의 추정 값에 대한 말이고, 승인된 것은 이 첫 구간의 상한뿐이다. 2026-12-23까지 인스턴스를 만든 적이 없다. 새 장비의 시간과 비용 추정은 첫 실측 뒤에 이 문서를 개정해 적는다. 원문은 [2026-12-08-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-08-discussion.md)와 [2026-12-23-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-23-discussion.md), 요약은 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md)의 「무엇을, 왜 바꿨나 (2026-12-23)」와 §10-4에 있다.

**무엇인가.** [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md)의 phase(P0(시험대), P1~P5, P6(ET))에 계산 자원을 붙이는 **횡단 문서**다. 별도의 「인프라 phase」를 만들지 않으며, phase의 데모 시나리오(UJ0~UJ6)·넓이/깊이 변화·성립하는 보장과 상한·종료 gate·미루는 것을 바꾸지 않는다. 어떤 자원을 쓰든 phase 종료 gate의 E2E는 실제 `fcl` CLI·실제 pretrained 가중치로 돌아야 하고(규칙), 이 문서는 그 일을 어디서 얼마에 돌릴지만 정한다. phase 정의는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md), P0(시험대)의 실행 행렬은 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md)와 [p0-exec-matrix-v2.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/p0-exec-matrix-v2.tsv)(2026-12-03의 기본 계획, P0-R902 ~ R1461. 2026-12-02의 [p0-exec-matrix.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/p0-exec-matrix.tsv)(P0-R17 ~ R901)는 선택 층 O의 행렬이다), P1의 상세 계획은 [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md), stream 규모와 ET 단은 [17-einstein-test.md](/home/jimmy/repos/full-continual-learning/docs/17-einstein-test.md)가 소유하고 이 문서는 그 값을 입력으로 받아 token·GPU-시간·비용을 계산한다. 논문별 비용은 [19-paper-plan.md](/home/jimmy/repos/full-continual-learning/docs/19-paper-plan.md)가 이 문서의 「PAPER-k 묶음표」(§6.10)를 가리킨다.

**가격.** 모든 가격은 **2026-11-18 스냅샷**(상품 목록과 인스턴스 건수만 읽었다)이며 변동 가능하다. 상품은 날마다 바뀌므로 이 문서는 상품을 고정하지 않고 선정 기준을 적는다(§4.2). 계획 문장의 「시간당 가격」은 그날의 상품 목록 값이고, 생성 시점에 다시 확인한다. 금액은 달러 기호 대신 「USD」로 쓴다(달러 기호 한 쌍 사이의 글을 수식으로 그리는 markdown 뷰어에서 문장과 표가 깨지기 때문이다).

**결정은 사용자 몫이다.** 비용은 사용자 결정 gate이며 §9(계정·예산)와 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §10의 D-04·N-11이 그 자리다. 이 문서는 결정을 대신하지 않는다.

## 무엇을, 왜 바꿨나 (2026-12-03)

- **왜.** 사용자가 2026-12-03에 「일단 P0, P1까지 해서 메커니즘의 증명을 해야할듯해」라고 했고(**USER**), 이어 「근데 P0는 학습도 없는데 무슨 비용이 저렇게 들게됨? 우리 지금 사용중인 여러 agent들(codex, claude, agy)써서 해보면 되는거 아님?」이라고 물었다(원문은 [2026-12-03-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-03-discussion.md)). 둘째 문장은 물음의 형태다. 이 문서는 그것을 「구독으로 쓰는 agent 제품을 P0에 쓰자는 제안」으로 읽어 기본 계획에 쓰고, 사용자가 정한 것으로 적지 않는다(결정 후보 D-78).
- **비용의 출처 (ARCHIVE, 2026-12-02판의 계산).** P0의 클라우드 추정(중앙값 약 USD 427)은 8B 공개 모델을 빌린 GPU에서 약 130만 번 호출(입력 약 9.4억 token)하는 층에서 약 93%가 나왔다. 항목별 중앙값의 합 기준으로 약 299 대 22다([compute-p0-by-arm.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/compute-p0-by-arm.tsv)). 비용의 이유는 학습이 아니라 추론 호출의 양이다.
- **무엇을.** 그 층을 선택(층 O)으로 내렸다. 참고 층은 구독 agent 제품(층 R)으로, 통제 층은 P1과 같은 기반의 소형 공개 모델(층 S, host와 노트북)로 두었다([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §6.1). 그래서 **P0의 기본 계획은 클라우드 비용이 0이다.** P1의 기본 계획도 노트북 GPU 12GB와 host CPU만 쓴다([21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md) §10). 두 기본 계획의 수치는 그 문서들의 값을 옮기거나 가리킨 것이고 이 문서가 새로 추정하지 않았다.
- **검토 반영.** P1 상세 계획([21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md))이 독립 기술 검토를 반영해 고쳐져서 P1의 기본 계획 수치를 다시 옮겼다. 노트북 점유는 기준 약 140시간에서 약 254시간으로 늘었고(같은 노출을 받은 적응 arm의 학습과 평가, 개입과 바닥의 질문, OL-1 2차 미분 처리량의 보정), host는 기준 약 34시간에서 약 10시간으로 줄었다(UJ0 몫을 층 S의 값으로 다시 셈). 모두 ESTIMATE이고 새로 추정한 값이 아니다.
- **하지 않은 것.** 2026-12-02의 클라우드 추정을 새 행렬과 새 레시피로 다시 계산하지 않았다. 그 값은 「클라우드로 돌릴 때(2026-12-02의 추정)」로 남겼고 층 O를 열거나 기반을 1.7B급으로 올릴 때의 참고다. P1의 2026-12-02 값은 checkpoint 묶음 6개, Sleep의 RL 단계, r = 2 적응 학습을 센 값이라 새 레시피(seed마다 checkpoint 하나, Sleep은 증류만)와 전제가 다르다(OPEN-35). host와 노트북의 시간, 구독 한도는 USD가 아니라서 비용 표에 넣지 않았다. 구현, 학습, 실험, 비용 지출은 이번 개정에도 0회다(**NOT RUN**).

| 이번 개정에서 | 무엇 |
|---|---|
| 새로 둔 것 | P0와 P1의 「기본 계획」 열과 소절(한눈에 보기, §3.1, §6.4, §6.5의 맨 앞), 층 S의 host·노트북 시간과 층 R의 구독 한도, §3.3의 2026-12-03 변화 표, OPEN-33 ~ 37 |
| 그대로 둔 것 | 2026-12-02의 모든 추정값(P0의 층 O, P1의 클라우드 경로, P2 ~ P6, 합계), 가격 스냅샷, 자원 tier와 선정 기준(§4), 운영 절차(§7), OPEN-1 ~ 32 |
| 뜻을 바꾼 것 | P0-T25(클라우드 microbenchmark에서 로컬의 기반 선택 실험으로), P1-T04(클라우드 측정에서 노트북과 host의 재측정으로), host 사양 표기(「16코어」에서 「8코어 16스레드」로), 배정표의 P0와 P1 행 |
| 가리킨 것 | 구독 한도는 D-78과 D-81, 장비 준비는 D-82다. 정의와 선택지는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §10이 가진다 |

## 무엇을, 왜 바꿨나 (2026-12-02)

- **왜.** 사용자가 2026-12-02에 로드맵을 Melete의 「변할 수 없는 핵심」에 맞춰 다시 쓰기로 정했고(D-54), 무학습 단계 P0를 추론 시점 비교(TR-1B)의 시험대와 Transformer 방식 대조군을 완성하는 단계로(D-49), 「HOPE에서 시작」을 pretrained 소형 모델에 HOPE의 기제와 Sleep을 얹는 것으로(D-50) 정했다(정리는 [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §8, 원문은 [2026-12-02-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-02-discussion.md)). 2026-11-18판의 계산은 P0를 「비모수 대역으로 전체 flow를 도는 phase」(Sleep-NP·발견 run·ET-3p·suite S-B~S-D 포함)로, P1을 「retrofit 2층·20 run」으로 전제했으므로 새 정의와 맞지 않았다. 2026-11-18판은 마지막 OPEN(OPEN-25)에 「재편안이 승인되면 이 문서의 방법으로 다시 계산한다」고 남겼고 이번 개정이 그 계산이다.
- **무엇을.** (1) **P0(시험대)**는 [p0-exec-matrix.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/p0-exec-matrix.tsv)(885행, 27열)에서 다시 계산했다. runcrate 비용은 dev pilot과 sealed readout을 합쳐 USD 139 / 427 / 1,372(P10 / P50 / P90)이고 host의 종료 gate 1회는 벽시계 17.2 / 28.6 / 54.4시간이다(§6.4). (2) **P1**은 새로 계산했다. HOPE 기제 retrofit 학습, Sleep, 세 기제 v0, 세 군의 TR-1B(정보를 시간순으로 넣는 세션 단위), 같은 기반 Transformer 군의 재실행, TR-1A, B Schema, ET-0 도구를 항목으로 두었고 기반이 135M급이면 USD 44 / 92 / 219, 1.7B급이면 USD 171 / 399 / 1,025다(D-55, §6.5). (3) **P2~P6(ET)**는 변화분을 새 phase 정의로 다시 계산했다(§6.6). (4) **PAPER-k 묶음**은 「phase k의 실행 행렬과 종료 gate의 readout에 드는 계산」으로 다시 정의했다(§6.10). (5) 서빙·측정 모델을 세 곳 고쳤다: 긴 context의 attention 비용과 KV cache 한도(§6.4), 80GB를 넘는 학습 메모리의 H200 계산(§6.6, §6.8), 세션 단위 평가 지연(§6.3). (6) 가격 기준을 2026-11-18 스냅샷으로 통일하고 GPU 선정 표를 그 가격으로 다시 만들었다(§4). (7) 금액 표기를 「USD」·「mUSD」로 바꿨다. (8) 이전 판이 가리키던 「docs/18 §10.5」는 지금 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §8.4이고, 실행 행 R01~R16은 R17~R901의 새 묶음으로 바뀌었다(대응은 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §8.5).
- **이전 판의 문장을 겹쳐 남기지 않았다.** 이전 판(커밋 d8f5ccd의 고정 주소): [15-compute-plan.md](https://github.com/jimmylegendary/full-continual-learning/blob/d8f5ccd26804f7bdebb8077f531d19a3c36cc21b/docs/15-compute-plan.md). 대응은 아래 표, §3.3의 「2026-11-18판과 달라진 것」, 변경 기록(§12)에 있다.

| 이번 개정에서 | 무엇 |
|---|---|
| 그대로 옮겨 온 것 | 판단 기준(유효 실험 1건의 총비용, §2), 자원 tier 4종과 상품 선정 기준·운영 사실(§4), gate는 사용자 환경에서·학습과 대량 readout은 싼 곳에서(§5.1), 공식과 분위 함수와 표본(§6.1, §6.7, §6.8), 시간캡슐 기반 확보 3안(§6.9), 운영 절차·승인 gate·정지 규칙·비교 환경 고정(§7), 보정 절차(§8), 계정·예산 결정 대기(§9), OPEN-1~24 |
| 다시 계산한 것 | P0(시험대)의 실행 행렬 비용, P1~P6(ET)의 모든 항목, PAPER-k 묶음표, phase별 자원 배정표, 메모리 표, 개정 추천 요약의 숫자 |
| 뜻을 바꾼 것 | 「PAPER-k 묶음」의 정의, P0의 위치(host gate·노트북·runcrate 배정), 「NP arm 재실행」→「같은 기반 Transformer 군 재실행」, 「ET 단 추가분」→ 이월 설계 행의 재계산(탐색) |
| 없앤 것 | 2026-11-18판 P0(NP)의 실행 행 R01~R16 비용(발견 run, ET-3p gate, suite S-B·S-C·S-D, NP-1 hook 행), 2026-11-17판의 P1~P5 모델별 표(135M·360M·0.6B·1.7B), P1 base 크기 비교표(새 §6.5가 대신한다), 「NP arm」을 phase마다 더하는 방식 |

## 한눈에 보기

**ESTIMATE / NOT RUN.** 모든 수치는 계획용 추정이며 P10 / P50 / P90으로 쓴다(§6.1). 금액은 USD, 가격은 2026-11-18 스냅샷이다. 가정은 §3.2(가정 다섯)와 §6.1·§6.3의 표에 있고 근거 없는 어림은 그렇게 밝혔다. 2026-12-03 개정부터 P0와 P1은 「기본 계획(2026-12-03)」과 「클라우드로 돌릴 때(2026-12-02의 추정)」로 나눠 쓴다.

1. **P0(시험대)의 기본 계획은 클라우드 비용이 0이다(2026-12-03).** 같은 기반의 층 S는 host와 노트북에서 돌고 참고 층 R은 구독 agent 제품의 주간 한도로 돈다. 드는 것은 host·노트북의 시간(층 S 쪽 합계 약 66시간, host 종료 gate는 핵심 arm 중간 약 3.8시간)과 구독 한도다(층 R의 논리 입력 token은 Claude Code 약 0.62억, Codex CLI 약 1.35억. 한도 소비율은 계정의 플랜에 달린 값이라 이 문서에 적지 않고 제품 확인 실험에서 잰다)(ESTIMATE, [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §8.2, §8.4, §14.2). **클라우드로 돌릴 때(2026-12-02의 추정, 선택 층 O):** 층 (i) 8B급 frozen LLM 호출이 대부분이고 dev pilot과 sealed를 합쳐 runcrate USD 139 / 427 / 1,372(과금 113 / 347 / 1,116시간)이다. 서버형 continuous batching(USD 219)과 prefix 캐시(USD 182, 둘 다 P50)로 줄 수 있으나 근거 없는 어림이고 「같은 CLI·session 프로토콜」 동등성(OPEN-11)을 먼저 보여야 한다. 그때 host의 종료 gate는 1회에 벽시계 17.2 / 28.6 / 54.4시간이었다(2026-11-18판은 11.8 / 19.2 / 31.5시간).
2. **P1의 기본 계획도 클라우드 비용이 0이다(2026-12-03).** 노트북 GPU 12GB와 host CPU만 쓴다. 노트북 점유는 기준 약 254시간(낮게 약 75, 높게 약 1,390. over4를 더하면 기준 약 358시간), host는 기준 약 10시간(낮게 약 7, 높게 약 22)이다(ESTIMATE, [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md) §10.1). 학습 대상은 「쓰는 법」으로 줄었고 seed마다 checkpoint 하나를 모든 학습 arm이 함께 쓴다. 같은 노출을 받은 Transformer 적응 arm(rank 6 LoRA)도 같은 token 예산으로 학습한다. OL-1 본 학습의 약 33.5시간은 2차 미분 처리량을 3배 느리게 보정한 값이고 상한이 아니다(OPEN-37). **클라우드로 돌릴 때(2026-12-02의 추정):** P1의 비용은 기반 크기(D-55)가 갈랐다. 135M급 USD 44 / 92 / 219, 1.7B급 USD 171 / 399 / 1,025(P50의 약 4.4배)이고 가장 큰 차이는 HOPE 기제 retrofit 학습(P50 USD 23 대 162)이다. 이 값은 checkpoint 묶음 6개와 Sleep의 RL 단계와 r = 2 적응 학습을 센 것이라 새 레시피로 다시 계산하지 않았다(OPEN-35). 1.7B급은 학습 메모리가 P50 약 30GB라 노트북에 안 들어간다. 그 계산은 근거 없는 어림 하나(학습 token)에 가장 민감했다(§3.4).
3. **P2~P4의 비용은 세션 단위 readout이 지배한다.** 정보를 시간순으로 넣고 Sleep을 거쳐 묻는 TR-1B 세션이 요청 단위 평가보다 크다. P1~P4 합계는 135M급 경로 USD 382 / 986 / 2,988, 1.7B급 경로 USD 1,624 / 4,080 / 11,178이고 가장 불확실한 부분이다(질문 배치와 batch=1 지연이 레버, §3.4).
4. **P5·P6(ET)는 시간캡슐 기반 retrofit이 지배한다.** 7.24B급 retrofit은 학습 메모리가 P50 약 96GB라 80GB 카드에 안 들어가 H200 가격으로 다시 셌다(2026-11-18판은 이를 반영하지 않았다). P5 USD 1,136 / 4,129 / 16,610(135M급 경로)·1,834 / 6,123 / 21,913(1.7B급 경로), P6(ET) USD 297 / 1,239 / 4,704.
5. **GPU 종류별 비용/FLOP은 여전히 거의 평평하다**(§4.3, 2026-11-18 가격). tier는 시간당 가격이 아니라 메모리 헤드룸·vCPU/RAM·VM·벽시계로 고른다. 주력은 48GB급 1장 VM이고 대형 tier(A100 80GB·H100·H200)는 48GB를 넘는 학습, 연산 지배 대형 run, 8B급 참고선에만 쓴다.
6. **병목은 P0에서는 host 시간이고 P1에서는 노트북 점유다.** phase마다 앞 phase의 gate를 다시 돈다. 2026-12-03의 기본 계획에서 P0 종료 gate의 host 시간은 층 S의 핵심 arm이 중간 약 3.8시간(낙관 2.5 ~ 비관 7.6), `agent`가 열리면 약 7.5시간(5.0 ~ 15.0)이다([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §8.4). P1의 host 시간은 중간 점검(기준 약 2.0시간)과 종료 gate(기준 약 8.4시간 = UJ0 층 S 약 3.8 + UJ1 약 4.4 + 재현 확인 0.2)를 합쳐 기준 약 10시간(낮게 약 7, 높게 약 22)이고 `agent`를 열면 약 14시간이다([21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md) §10.1). 검토 반영 전의 약 34시간은 8B 층이 들어 있던 2026-12-02의 gate 값을 옮긴 것이라 줄었다. P1에서 가장 큰 기계 시간은 노트북 점유(기준 약 254시간)이고 host 시간은 그보다 훨씬 작다. 회귀는 층 S만 다시 돈다([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §9.3, §10.4). P0의 2026-12-02 값(17.2 / 28.6 / 54.4시간)은 층 O와 1.7B급 층이 들어 있던 값이라 비교하지 않는다. P1의 host 값은 host 처리량의 근거 없는 어림으로 센 것이다(OPEN-34). 회귀 범위는 D-73이다(§10-1).
7. **D-04 개정 제안은 층 O를 열거나 P2 이후에 다시 본다(2026-12-03).** 기본 계획의 P0와 P1은 클라우드 예산이 필요 없다. 2026-12-02에 제안한 microbenchmark 승인(P0-T25 P50 USD 4.6 + P1-T04 P50 USD 10)은 기본 계획에서 대상이 없어졌다. P0-T25는 로컬의 기반 선택 실험이 됐고 P1-T04는 노트북과 host에서 다시 재는 확인 작업이 됐다([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §9.1, [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md) §1.2). 전용 키·예산(N-11)과 D-04의 ①은 층 O를 열 때, 기반을 1.7B급으로 올릴 때, 또는 P2 이후에 다시 본다. 2026-12-02의 제안 내용은 §10에 그대로 있다. 결정은 사용자다.

**phase별 비용 (P10 / P50 / P90, USD).** 첫 숫자 칸은 기본 계획(2026-12-03)이고 나머지 두 칸은 클라우드로 돌릴 때(2026-12-02의 추정)다. P1~P4의 기반이 135M급인 경로와 1.7B급인 경로를 나란히 둔다(D-55는 아직 정해지지 않았다). P5의 둘째 기반은 각각 1.7B급·4B급이다. 합계는 spike·microbenchmark를 포함한 phase 전체이고, 같은 표본 안에서 더한 값이라 P50의 합과 다를 수 있다.

| phase | 제품 한 줄 | 기본 계획(2026-12-03) | 클라우드로 돌릴 때(2026-12-02), P1~P4 기반 135M급 | 클라우드로 돌릴 때(2026-12-02), P1~P4 기반 1.7B급 | 과금 시간 P50 h (2026-12-02, 135M급 / 1.7B급) |
|---|---|---|---|---|---|
| P0(시험대) | TR-1B 시험대와 Transformer 방식 대조군 | USD 0 (층 O를 열면 139 / 427 / 1,372). host gate 핵심 arm 중간 약 3.8시간. 층 R은 구독 한도 안에서 돈다(논리 입력 token Claude Code 약 0.62억, Codex CLI 약 1.35억) | 139 / 427 / 1,372 (host gate 28.6시간) | 같음 | 347 |
| P1 | Melete MVP: HOPE(Sleep) 군과 Melete 군 | USD 0 (노트북 기준 약 254시간, host 기준 약 10시간). 클라우드로 돌리면 오른쪽 두 열의 값이되 새 레시피로 다시 계산하지 않았다(OPEN-35) | 44 / 92 / 219 | 171 / 399 / 1,025 | 55.3 / 213 |
| P2 | system 1/2의 해상도 | 2026-12-02의 값 그대로(오른쪽 두 열) | 138 / 385 / 1,246 | 516 / 1,441 / 4,162 | 313 / 1,135 |
| P3 | context switch의 해상도 | 2026-12-02의 값 그대로(오른쪽 두 열) | 47 / 148 / 522 | 214 / 604 / 1,895 | 120 / 491 |
| P4 | schema store의 해상도 | 2026-12-02의 값 그대로(오른쪽 두 열) | 108 / 334 / 1,085 | 404 / 1,360 / 4,449 | 263 / 988 |
| P5 | 규모(같은 기반 agent 대조, 시간캡슐 기반, consumer) | 2026-12-02의 값 그대로(오른쪽 두 열) | 1,136 / 4,129 / 16,610 | 1,834 / 6,123 / 21,913 | 1,642 / 2,760 |
| P6(ET) | 시간캡슐 기반 위 Melete의 ET-4 | 2026-12-02의 값 그대로(오른쪽 두 열) | 297 / 1,239 / 4,704 | 같음 | 459 |
| P1~P4 합계 |  | P1이 0이므로 P2 ~ P4의 합. 근사 P50 약 894 / 약 3,681(135M급 경로 / 1.7B급 경로) | 382 / 986 / 2,988 | 1,624 / 4,080 / 11,178 |  |
| P0~P6(ET) 합계 |  | 근사 P50 약 7,119 / 약 12,769(135M급 경로 / 1.7B급 경로) | 2,979 / 7,638 / 23,726 | 5,575 / 13,595 / 35,206 |  |

읽는 법. (1) 노트북·host의 시간은 비용에 넣지 않았다. 2026-12-02판의 P0 노트북 시간은 층 (ii) 135M급의 dev·sealed 벽시계 1.10 / 3.54 / 10.4시간이었고 기본 계획의 노트북 시간은 §6.4에 있다. (2) 이 합계는 「그 기반을 골랐을 때의 가상 경로」이며 선택된 계획이 아니다. (3) D-55의 (b)(두 기반을 P1에서 병행)는 두 경로의 P1을 더한 USD 215 / 485 / 1,225이다(클라우드로 돌릴 때). (4) 합계의 기본 계획 칸은 2026-12-02 합계 행(P0 ~ P6 P50 7,638 / 13,595, P1 ~ P4 P50 986 / 4,080)에서 P0와 P1의 P50(427과 92, 427과 399)을 뺀 근사다. 분위끼리의 뺄셈이라 같은 표본으로 다시 계산한 값이 아니고 P10과 P90은 이렇게 구할 수 없어 내지 않았다(OPEN-36).

## 0. 이번에 한 것과 하지 않은 것

**2026-12-03 개정.**

| 구분 | 내용 |
|---|---|
| 읽음 | [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §8.2, §8.4, §14.2, [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md) §10, 이 문서의 2026-12-02 값 |
| 계산함 | 새 추정은 없다. 두 상세 계획의 값을 옮기고 가리켰다. 합계의 근사는 이 문서의 기존 값끼리의 뺄셈이다 |
| 하지 않음 | runcrate API 호출, 인스턴스 생성, GPU 사용, 유료 API, 가중치 다운로드, 모델 호출. 이 개정에서는 모두 0회다. 이 문서의 모든 수치는 **NOT RUN**이다 |

**2026-12-02 개정.**

| 구분 | 내용 |
|---|---|
| 읽음 | [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §1.4·§5·§6·§10(2026-12-02판), [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §3·§5·§6·§8·§9(2026-12-02판), [p0-exec-matrix.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/p0-exec-matrix.tsv), 2026-11-18판의 입력 표([exec-matrix.tsv](/home/jimmy/repos/full-continual-learning/research/2026-11-18-blueprint-et-design/exec-matrix.tsv)와 [stream-scale.tsv](/home/jimmy/repos/full-continual-learning/research/2026-11-18-blueprint-et-design/stream-scale.tsv)), runcrate 상품 스냅샷 2026-11-18(상품 목록과 인스턴스 건수만 읽음. 인스턴스 0개), 2026-11-17·11-18의 공개 모델 카드·`config.json` 값(이번에 다시 읽지 않음) |
| 계산함 | 2026-11-17·11-18의 작업량 모델(분위 함수, 같은 표본 seed, 공식)을 그대로 다시 돌려 2026-11-18판의 PAPER-k 묶음표와 P0 합계가 재현되는 것을 확인한 뒤, 새 phase 정의의 항목(P0 행렬, P1~P6 항목, PAPER-k 묶음)을 더해 계산했다 |
| 하지 않음 | runcrate API 호출, 키 파일 읽기, 인스턴스 생성·종료, GPU 사용, 모델 가중치·corpus 다운로드, 유료 API, 패키지 설치. HOPE·Sleep 논문의 학습 규모를 이 계획의 값으로 옮겨 쓰지 않았다(확인 수준은 초록·공개 페이지 수준). 이 문서의 모든 수치는 **NOT RUN**이다 |
| 확인하지 못한 것 | Qwen3-8B의 층 수·KV head 수(긴 context의 KV cache 계산에 쓴 값은 가정), 1.7B급 후보 모델의 실제 구조(Qwen3-1.7B의 공개 config로 대표), host CPU의 135M급 처리량(근거 없는 어림), HOPE 기제의 재현 수준(P1-T17이 정한다) |

| ARCHIVE(재확인 안 함) | 내용 |
|---|---|
| 운영 사실 | 같은 날 다른 세션이 남긴 사실이다: 경로에 인스턴스 이름을 넣으면 401이라 항상 id를 쓴다, '중지'는 terminate뿐이라 로컬 디스크가 지워진다, VM에서 Ubuntu 22.04·driver 570.148.08(CUDA 12.8)·Docker `--gpus`·HF 16GB 다운로드 17초를 실측했다 |

**이번 개정이 두는 TSV**(`research/2026-12-02-roadmap-restructure/`, 공개 열만. 상품 id·잔액·키·계정·달러 기호 없음):

| 파일 | 내용 |
|---|---|
| [compute-assumptions.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/compute-assumptions.tsv) | 새 가정 전체(낙관 / 중앙 / 비관, 근거 수준 G·E, 근거) |
| [compute-p0-totals.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/compute-p0-totals.tsv) | P0 위치별 시간·비용 합계 |
| [compute-p0-by-arm.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/compute-p0-by-arm.tsv) | P0 단계 × 모델 층 × arm별 벽시계·비용 |
| [compute-p0-host-gate.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/compute-p0-host-gate.tsv) | host 종료 gate 벽시계(모델 층별, 가정 묶음별) |
| [compute-p0-sensitivity.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/compute-p0-sensitivity.tsv) | P0 서빙 방식·모델 크기·절삭 민감도 |
| [compute-p0-extra.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/compute-p0-extra.tsv) | P0-T25 runcrate 실측(선택)의 비용 |
| [compute-p0-extra2.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/compute-p0-extra2.tsv) | 선택 arm 5개의 비용, dev 반복 배수 고정 시 합계 |
| [compute-host-gate.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/compute-host-gate.tsv) | UJ0·UJ1 종료 gate의 host 벽시계 |
| [compute-phase-items.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/compute-phase-items.tsv) | P1~P6 항목별 시간·비용(두 경로) |
| [compute-p1-base-compare.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/compute-p1-base-compare.tsv) | P1 항목별 135M급 대 1.7B급 비용 |
| [compute-phase-totals.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/compute-phase-totals.tsv) | phase 합계와 PAPER-k 묶음 합계(두 경로) |
| [compute-grand-total.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/compute-grand-total.tsv) | P1, P0 + P1, P1~P4, P0~P4, P0~P6의 합계, D-55 (b) |
| [compute-paper-bundle.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/compute-paper-bundle.tsv) | PAPER-k 묶음표 |
| [compute-sensitivity.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/compute-sensitivity.tsv) | 가정 하나씩 바꾼 P1·P1~P4 민감도 |
| [compute-vs-1118.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/compute-vs-1118.tsv) | 2026-11-18판과의 비교 |
| [compute-memory.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/compute-memory.tsv) | 학습·추론 메모리 표 |

## 1. 사용자 요구

**USER (2026-11-17):** 원문을 문장 경계에서 둘로 나눠 적는다.

- 「오늘 날짜 기준으로 다시 검토해봐. 그리고 full continual learning repo도 업데이트해서 반영.」
- 「그리고 지금 우리 host에 runcrate 사용환경 있을거야. melete를 앞으로 만들고 학습시 사용한다면 어떻게 쓸 수 있을지, 비용효율을 위해서 너무 과도한 사양이 아닌, 그렇다고 minimum으로 품질이나 효율을 떨어트리지 않으면서 쓴다면 어떻게 쓸 수 있을지 계획해봐」

**해석 (PROPOSAL):** 요구의 세 요소를 아래처럼 옮긴다.

| 사용자 말 | 이 문서의 운영 정의 |
|---|---|
| 과도한 사양이 아닌 | 연산이 아니라 메모리·운영 이유가 없는 H100급을 기본으로 쓰지 않는다 |
| minimum으로 품질·효율을 떨어트리지 않으면서 | 메모리 헤드룸 부족으로 인한 OOM 재실행, 사용자 환경에서 재현 못 하는 gate, seed·arm 축소로 인한 근거 약화는 "최소"의 비용으로 센다 |
| 비용효율 | 시간당 가격이 아니라 **유효한 실험 1건을 끝내는 총비용**(§2) |

**USER (2026-11-18):** 이번 갱신의 직접 근거는 아래 한 줄이다(원문은 [2026-11-18-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-11-18-discussion.md)).

- 「당연히 runcrate사용한 실험계획(필요한 단계에서)도 포함되어야함」

**해석 (PROPOSAL, 2026-11-18, 유지):** 어느 일을 host에서 돌리고 어느 일을 runcrate에서 돌리는지 그 비용을 이 문서의 같은 방법(§2의 유효 실험 1건의 총비용, §6의 P10 / P50 / P90)으로 계산한다. 계산 자원을 위한 새 phase는 만들지 않는다.

**USER (2026-12-02):** 로드맵을 핵심에 맞춰 다시 쓰는 것(D-54), 무학습 단계 P0를 추론 시점 비교의 시험대와 Transformer 방식 대조군을 완성하는 단계로 다시 정의하는 것(D-49), 「HOPE에서 시작」을 pretrained 소형 모델에 HOPE의 기제와 Sleep을 얹는 것으로 하는 것(D-50)에 사용자가 「추천대로 동의」했다(원문: [2026-12-02-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-02-discussion.md)의 결정 블록, 정리는 [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §8). D-48·D-51·D-52·D-53과 되묻기 뒤 create의 순서(D-57)는 아직 정해지지 않았다.

**해석 (PROPOSAL):** 새 계산의 단위는 셋이다. (a) P0의 **실행 행렬**(호출 수와 token, 장치별 처리량으로 시간과 비용), (b) HOPE(Sleep) 군과 Melete 군의 **세션**(정보 D를 시간순으로 투입 + Sleep + 과제 Q. 지연이 지배한다), (c) **학습 run**(retrofit 학습, Sleep, TR-1A의 추가 학습). 세 군을 같은 기반에서 같은 시험대로 비교하므로([09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §1.3, MD-1202-I) 같은 기반의 Transformer 군을 새 cohort로 다시 돌리는 계산도 비용에 넣는다. 정해지지 않은 결정(D-48·D-51·D-52·D-53·D-57)은 추천안을 가정으로 두었고(§3.2), P1의 기반 크기(D-55)는 두 값을 나란히 계산했다.

## 2. 판단 기준: 유효한 실험 1건을 끝내는 총비용

**PROPOSAL.** 시간당 가격은 판단 기준이 아니다. 기준은 **유효 실험 1건**(manifest 해시가 맞고 budget 일치 검사를 통과해 INVALID가 아닌 (arm × seed) 결과 하나)을 끝내는 데 든 총비용이다.

    유효 실험 1건의 총비용 = 시간당 가격
        x ( 인스턴스 준비 시간 / 한 인스턴스에서 묶어 돌린 run 수
            + 순수 실행 시간 x 실패·재시작·INVALID 재실행 배수 x (1 + 승인 대기·감시 공백 등 유휴 비율) )

- **준비 시간:** 환경 구성·이미지 pull·모델 다운로드·사전 점검. 부팅 자체는 과금되지 않는다(공개 문서, §7.6). 가정 0.2 / 0.35 / 0.6시간(낙관 / 중앙 / 비관).
- **실패·재시작 배수:** 1.2 / 1.3 / 1.5(ESTIMATE, 이 계획의 가정: 낙관 1.2·중앙 1.3·비관 1.5).
- **유휴:** 5 / 10 / 25%. 사람의 승인 대기와 감시 공백도 과금되는 시간이다.
- **상각:** seed 묶음을 한 인스턴스에서 순차로 돌리면 준비 비용이 나뉜다. HOPE 기제 retrofit 135M급 run 1건(1.5억 token, 4층)은 인스턴스당 1건이면 약 USD 1.19, 5건 묶음이면 약 USD 0.85이다(§4.5).

## 3. 비용 요약, 가정, 2026-11-18판과 달라진 것

### 3.1 phase별 비용과 시간

**ESTIMATE / NOT RUN.** 「기반」은 P1~P4가 쓰는 기반이다(P5의 둘째 기반은 135M급 경로에서 1.7B급, 1.7B급 경로에서 4B급이다). 「묶음」은 §6.10의 PAPER-k 묶음(spike·microbenchmark를 뺀 실행 행렬과 readout)이다. 항목별 값은 [compute-phase-items.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/compute-phase-items.tsv)에 있다.

| phase | 기반 | 과금 시간 h (P10 / P50 / P90) | phase 전체 USD | PAPER-k 묶음 USD |
|---|---|---|---|---|
| P0(시험대) | (2026-12-02: 층 (i) 8B급과 층 (ii) 두 모델. 이번 판의 층 O와 층 S 등) | 113 / 347 / 1,116 | 139 / 427 / 1,372 | 139 / 427 / 1,372 |
| P0(시험대) 기본 계획(2026-12-03) | (층 S 135M급·360M급, 층 R 구독 agent 제품 둘) | 0 | 0 | 0 |
| P1 | 135M급 | 26.8 / 55.3 / 132 | 44 / 92 / 219 | 34 / 81 / 207 |
| P1 기본 계획(2026-12-03) | 135M급(대안 360M급, 노트북과 host) | 0 | 0 | 0 |
| P2 | 135M급 | 112 / 313 / 1,013 | 138 / 385 / 1,246 | 132 / 378 / 1,240 |
| P3 | 135M급 | 38.0 / 120 / 424 | 47 / 148 / 522 | 47 / 148 / 522 |
| P4 | 135M급 | 83.8 / 263 / 850 | 108 / 334 / 1,085 | 108 / 334 / 1,085 |
| P5 | 135M급 | 544 / 1,642 / 5,294 | 1,136 / 4,129 / 16,610 | 1,136 / 4,129 / 16,610 |
| P6(ET) | (기반 무관) | 114 / 459 / 1,669 | 297 / 1,239 / 4,704 | 297 / 1,239 / 4,704 |
| P1 | 1.7B급 | 98.2 / 213 / 471 | 171 / 399 / 1,025 | 142 / 369 / 995 |
| P2 | 1.7B급 | 406 / 1,135 / 3,293 | 516 / 1,441 / 4,162 | 511 / 1,436 / 4,157 |
| P3 | 1.7B급 | 174 / 491 / 1,541 | 214 / 604 / 1,895 | 214 / 604 / 1,895 |
| P4 | 1.7B급 | 284 / 988 / 3,465 | 404 / 1,360 / 4,449 | 404 / 1,360 / 4,449 |
| P5 | 1.7B급 | 957 / 2,760 / 8,258 | 1,834 / 6,123 / 21,913 | 1,834 / 6,123 / 21,913 |

**2026-12-03.** 「기본 계획」 줄은 클라우드 비용(USD)이 0이라는 뜻이다. 층 O를 열거나 P1을 클라우드로 돌리면 그 위 줄(2026-12-02의 추정)이 그때의 참고값이다. host·노트북의 시간과 구독 한도는 USD가 아니므로 이 표에 넣지 않았고 §6.4와 §6.5의 2026-12-03 소절에 있다. 나머지 줄은 2026-12-02의 값 그대로다.

### 3.2 가정 다섯: 바뀌면 이 문서에서 달라지는 곳 (MD-1202-J)

**PROPOSAL.** 아래 다섯은 사용자가 아직 정하지 않은 결정의 추천안이다. 이 문서는 추천안을 가정으로 두었고 가정에 기대는 주요 자리에 「가정(D-nn 추천안)」을 표시했다(모든 문장에 붙인 것은 아니다). D-55(P1의 기반 크기)는 가정이 아니라 두 값을 나란히 계산했다.

| 가정 | 내용 | 바뀌면 이 문서에서 달라지는 곳 |
|---|---|---|
| D-48 (a) | TR-1이 각 phase의 주 판정이고 ET는 TR-1의 판정이 선 뒤에 판정 대상이 된다 | §6.5의 P1-T26(ET-0 도구), §6.6의 ET 항목(P2의 ET-0, P3의 ET-1, P4의 ET-1·ET-2·ET-3p, P5의 ET-3), §6.10의 ET 단 열과 PAPER-0b, §5.2의 ET 배정. ET가 더 일찍 판정 대상이 되면 봉인·sealed readout 비용이 그 phase에 더해진다 |
| D-51 (i) | schema는 context별 low-rank 변화량이다 | §6.3의 내리기·올리기 횟수와 지연(`swaps`, `swap_s`), 판정 고정 지연(`mel_ctl_ms`), §6.6 P4의 store 정리 비용(store 상주 용량의 메모리는 §6.8에 넣지 않았다). 다른 정의면 store 크기와 적재 지연이 바뀐다 |
| D-52 (a) | TR-1A는 공통 checkpoint 위의 추가 학습 비교부터 한다 | §6.5의 P1-T24 행(world 비율, 반복, 방법 3종)과 §6.8의 전체 미세조정 메모리. (b)(작은 규모 처음부터 학습)를 택하면 처음부터 학습 run이 더해지며 이 문서는 그것을 추정하지 않았다(OPEN-27) |
| D-53 (a) | e2e 시간은 정보 투입 구간과 과제 구간을 따로 잰다 | 비용에는 영향이 없다. §6.4와 §6.5의 시간은 두 구간의 합이다. 달라지면 표를 구간별로 나눠야 한다 |
| D-57 (되묻기 뒤 create) | 찾지 못했을 때 되묻기 뒤 사용자의 답이나 추가 경험이 오면 새 schema를 만든다 | §6.3의 형성 경우의 loop·depth 배수(`mel_depth_x`)와 내리기·올리기 횟수. UJ1 ⑨의 사용자 답은 사전에 쓴 대본으로 공급하므로([09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §5 P1 종료 gate) 사람 시간과 추가 호출은 비용에 넣지 않았다 |

### 3.3 2026-11-18판과 달라진 것

**ESTIMATE.** 2026-11-18판의 값은 그 판의 표([paper-bundle.tsv](/home/jimmy/repos/full-continual-learning/research/2026-11-18-blueprint-et-design/paper-bundle.tsv), [p0-totals.tsv](/home/jimmy/repos/full-continual-learning/research/2026-11-18-blueprint-et-design/p0-totals.tsv))에서 가져왔다. 단위는 항목 이름에 적었다. 행 전체는 [compute-vs-1118.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/compute-vs-1118.tsv)에 있다.

| 항목 | 2026-11-18판 P10 / P50 / P90 | 2026-12-02판 P10 / P50 / P90 | 왜 달라졌나 |
|---|---|---|---|
| P0 host 종료 gate 벽시계(h) | 12 / 19 / 32 | 17 / 29 / 54 | 행렬이 다시 짜였다(6 arm x 분량 3단계 x 과제 4종 x 모델 세 종). 층 (i) 8B는 served W 8,192, 층 (ii)에 1.7B급과 135M급이 들어왔고 NP-1·발견 run·ET-3p가 gate에서 빠졌다. 긴 context의 attention 보정이 더해졌다 |
| P0 runcrate 비용(USD) | 395 / 864 / 2,059 | 139 / 427 / 1,372 | 발견 세계 suite S-B의 dev·sealed(R07·R10, 2026-11-18판 합계의 약 절반)와 절제·개입 arm(R06·R09, 약 20%), suite S-C·ET-3p가 P0에서 빠져 줄었고, 층 (ii)의 1.7B급 행과 dev 반복 배수가 더해져 늘었다 |
| P0 runcrate 과금 시간(h) | 321 / 703 / 1,674 | 113 / 347 / 1,116 | 위와 같다 |
| PAPER-1 묶음(USD) | 21 / 38 / 78 | 135M급: 34 / 81 / 207; 1.7B급: 142 / 369 / 995 | 2026-11-12판 P1은 retrofit 2층·run 20개(약 7억 token)였다. 지금은 HOPE 기제 retrofit 약 30 run(약 45억 token)에 Sleep, 세 기제 v0, 세 군 readout(분량 3단계의 세션 단위), TR-1A, B Schema가 들어왔다 |
| PAPER-2 묶음(USD) | 45 / 106 / 288 | 135M급: 132 / 378 / 1,240; 1.7B급: 511 / 1,436 / 4,157 | readout이 요청 단위가 아니라 세션 단위(정보 투입 + 질문 + Sleep)로 바뀌었고 격자 셀 수와 family x seed가 곱해진다 |
| PAPER-3 묶음(USD) | 13 / 30 / 84 | 135M급: 47 / 148 / 522; 1.7B급: 214 / 604 / 1,895 | 같은 이유(세션 단위 readout). 판정 teacher rollout과 공동 미세조정은 2026-11-18판과 같은 식 |
| PAPER-4 묶음(USD) | 18 / 57 / 191 | 135M급: 108 / 334 / 1,085; 1.7B급: 404 / 1,360 / 4,449 | Sleep v1의 갱신 범위를 가정(p4_full_frac)으로 나누고 세션 간 유지 readout이 세션 수에 비례한다. ET-3p 1회가 이 phase로 왔다 |
| PAPER-5 묶음(USD) | 787 / 2,593 / 10,583 | 135M급: 1,136 / 4,129 / 16,610; 1.7B급: 1,834 / 6,123 / 21,913 | 둘째 기반(같은 기반 agent 대조가 되는 크기)의 재학습·복제 readout·Transformer 군 재실행이 더해졌다. 시간캡슐 기반 retrofit은 학습 메모리가 80GB를 넘어 H200 가격으로 다시 셌다 |
| PAPER-6 묶음(USD) | 230 / 1,010 / 3,661 | 135M급: 297 / 1,239 / 4,704; 1.7B급: 297 / 1,239 / 4,704 | 시간캡슐 retrofit이 H200 가격으로 올랐고 ET run에 Sleep 배수(et_sleep_x)가 더해졌다 |
| PAPER-0b 묶음(USD) | 10 / 33 / 124 | 가정(D-69 (b)): 추가 없음. 대안(D-69 (e)): 162 / 495 / 1,570 | 2026-11-18판은 PAPER-0과 겹치는 run을 뺀 추가분이었다. suite S-B가 P0에서 빠졌으므로 가정에서는 ET 탐색이 P1~P4의 계산에 들어 있고, P0 직후에 따로 내는 대안은 이월 설계 실행분 전체(S-B dev·sealed, S-C, ET-3p 1개)다(§6.10) |

읽는 법. 같은 이름의 phase라도 정의가 달라졌으므로 값을 일대일로 비교하면 안 된다. 2026-11-18판의 PAPER-1~4는 NP arm과 retrofit 2층 중심의 135M급 경로였고, 이번 판은 세션 단위의 readout과 HOPE 기제 retrofit·Sleep·세 기제 v0를 계산했다. 가격 기준은 둘 다 같다(주력 48GB급 1장 VM USD 1.23/h).

**2026-12-02판과 2026-12-03 기본 계획의 차이.** 값은 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §8.2, §8.4, §14.2와 [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md) §10.1에서 옮겼다(ESTIMATE). 같은 이름의 항목이라도 행렬과 레시피가 달라서 일대일로 비교하지 않는다.

| 항목 | 2026-12-02판 | 2026-12-03 기본 계획 | 왜 달라졌나 |
|---|---|---|---|
| P0 클라우드 비용(USD, P10 / P50 / P90) | 139 / 427 / 1,372 | 0 | 8B 공개 모델을 빌린 GPU에서 도는 층이 선택(층 O)으로 내려갔다. 그 층이 항목별 중앙값의 합의 약 93%였다 |
| P0 host 종료 gate 벽시계(h) | 17.2 / 28.6 / 54.4 | 층 S 핵심 arm 중간 약 3.8(낙관 2.5 ~ 비관 7.6). `agent`가 열리면 약 7.5(5.0 ~ 15.0) | 8B 층과 1.7B 층이 gate에서 빠졌다. 이전 값과 비교하지 않는다 |
| P0 노트북 시간(h) | 135M급 dev(반복 포함)와 sealed 1.10 / 3.54 / 10.4 | dev 1회 약 22(135M과 360M), sealed 약 38(135M) | 모델이 둘로 늘었고 세계 수(dev 10, sealed 40)와 분량 칸이 다시 정해졌다. 처리량은 근거 없는 어림이다 |
| P0 구독 한도 | 없음 | 층 R이 쓴다(논리 입력 token은 Claude Code 약 0.62억, Codex CLI 약 1.35억. 소비율은 제품 확인 실험에서 잰다) | 층 R이 새로 생겼다. 금전 비용은 0이다 |
| P0 조각 길이 가정 | 평균 100 token | 관측 조각 약 38 token, 문서 약 185 token | 시험 재료의 생성 명세에서 렌더링별로 다시 어림했다. 호출 수가 조각 수에 비례하는 arm의 값이 바뀐다 |
| P1 클라우드 비용(USD, P10 / P50 / P90) | 135M급 44 / 92 / 219, 1.7B급 171 / 399 / 1,025 | 0 | 노트북 12GB와 host만 쓴다. 학습 대상이 「쓰는 법」으로 줄었고 seed마다 checkpoint 하나를 모든 학습 arm이 함께 쓴다 |
| P1 노트북과 host 시간(h, 낮게 / 기준 / 높게) | 135M급 노트북 대안 P50 약 87.4 | 노트북 75 / 254 / 1,390, host 7 / 10 / 22 | 학습은 줄고(checkpoint 공유) 평가는 늘었다(단계식 검증, 세션 14종 × seed 3 × 렌더링 2, 개입과 바닥의 질문 배수, 같은 노출의 적응 arm). OL-1 2차 미분 처리량은 3배 느리게 보정했다. host는 UJ0 몫을 층 S의 값으로 다시 세어 줄었다 |

### 3.4 가장 큰 가정과 근거 수준

**ESTIMATE.** 아래는 한 가정만 바꿔 다시 계산한 P50이다(나머지는 그대로, 같은 표본). 근거 수준: **G** = 근거 없는 어림(실측 대상), **E** = 2026-11-17·11-18판의 가정을 그대로, **P** = 문서의 계획값. 행 전체는 [compute-sensitivity.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/compute-sensitivity.tsv)와 [compute-p0-sensitivity.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/compute-p0-sensitivity.tsv)에 있다.

| 가정을 이렇게 바꾸면 | 근거 수준 | 135M급 경로: P1 / P1~P4 (USD, P50) | 1.7B급 경로: P1 / P1~P4 (USD, P50) | 근거와 메모 |
|---|---|---|---|---|
| 기본 가정 | - | 92 / 986 | 399 / 4,080 | P1 / P1~P4의 P50 |
| HOPE 기제 retrofit 학습 token(`p1_tok`, 4천만 / 1.5억 / 6억 token)을 1/4로 | G | 68 / 959 | 246 / 3,835 | HOPE 논문의 학습 규모를 옮겨 쓰지 않았고 초록 수준의 정리(pretrained backbone에 CMS를 얹어 추가 학습)만 있다. 값은 이 계획의 자리표시 어림이다 |
| 같은 가정을 4배로 | G | 170 / 1,118 | 908 / 4,878 | 위와 같다. P1 비용이 가장 크게 움직이는 가정 |
| 질문 처리의 유효 배치(`q_batch`)를 1로(순차) | G | 125 / 1,395 | 469 / 5,011 | 질문은 commit된 snapshot에서 request-local로 답하므로 겹칠 수 있다고 가정([09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) P1-T08). 순차이면 readout이 늘어난다 |
| 같은 가정을 12로 | G | 78 / 814 | 364 / 3,647 | 위와 같다 |
| batch=1 forward 지연(`t_call_ms`)을 8 ms로 | E | 76 / 792 | 366 / 3,570 | 2026-11-17판의 낙관 값(CUDA graph·compile). 실측은 P1-T04 |
| 병렬 평가 process 수를 2배로 | E | 77 / 710 | 398 / 4,080 | vCPU·RAM이 허용할 때. 1.7B급은 process당 메모리가 커 이미 한도에 가깝다 |
| Sleep의 RL 기반 단계와 고정 지연을 뺌 | G | 85 / 871 | 382 / 3,589 | Sleep 논문이 RL 기반 단계를 둔다는 초록 수준의 정리뿐이다. P1이 그 단계를 옮기지 않으면 이 값이다 |
| Sleep replay 반복(`sleep_ep`)을 15로 | G | 94 / 1,087 | 431 / 5,352 | 위와 같다 |

**P0(시험대)의 가정(P50, runcrate USD).** 기본 427. 서빙 방식이 가장 큰 레버다: 서버형 continuous batching(동시 sequence x4, 호출 지연 x0.5) 219, 서버형 + prefix 캐시(`ctx-full`·`agent` 입력 token의 70% 재사용) 182, 순차에 가까운 harness 681, 층 (i)을 4B급으로 낮추면 253(모두 근거 없는 어림이며 「같은 CLI·session 프로토콜·runtime 경로」 동등성(OPEN-11)을 먼저 보여야 쓸 수 있다). dev pilot 반복 배수(`dev_rep`, 1.5 / 2.5 / 4, 근거 G)를 1로 고정하면 284, 4로 고정하면 559이다. 선택 arm 5개(`np1`, `np2`, `insight`, `concept`, `ctx-trunc`)는 dev pilot의 층 (i) 묶음에만 있고 P50 USD 117를 차지한다([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §9.4의 절삭 순서 1).

## 4. 자원 tier 4종과 선정 기준

### 4.1 tier 개요

| tier | 자원 | 비용 | 쓰는 일 | 못 하는 일 |
|---|---|---|---|---|
| 1 | host CPU(8코어 16스레드, RAM 27GB, GPU 없음, 메모리 압박이 잦음) | 무료 | 계약·자동 테스트, 세계 생성, 소규모 평가, **phase E2E·회귀 gate**(사용자 재현. P0(시험대)의 UJ0 종료 gate 포함), 체크포인트 검증 | 학습(HOPE 기제 retrofit 135M급 run 1건(1.5억 token)이 CPU 유효 0.15–0.5 TFLOPS 가정에서 약 50–160시간, ESTIMATE), 대량 readout 직렬 |
| 2 | 노트북 GPU(RTX 5070 Ti Laptop 12GB, SSH, 간헐적 연결, ARCHIVE) | 무료 | 개발, 짧은 spike, **P0 층 S(135M급·360M급)의 dev·sealed(2026-12-03 기본 계획. 2026-12-02판은 층 (ii) 135M급)**, **P1 135M급 학습·readout(2026-12-03 기본 계획)**(ESTIMATE: HOPE 기제 retrofit 약 30 run에 P50 약 55.0시간, §6.5) | 1.7B급 retrofit은 메모리 P50 약 30GB라 불가, 연결 단절 |
| 3 | runcrate 주력: 48GB급 1장 VM | 시간당 USD 0.8–1.4 | P2~P4의 학습·readout, microbenchmark. P0와 P1은 기본 계획(2026-12-03)에서 쓰지 않고 층 O를 열 때나 P1을 클라우드로 돌릴 때만 쓴다 | 학습 메모리가 48GB를 넘는 일 |
| 4 | runcrate 대형: A100 80GB·H100·H200 | 시간당 USD 1.7–4.7 | 48GB를 넘는 학습(1.7B급 전체 미세조정 약 61GB, 4B급 retrofit), 한 run이 12시간을 넘는 연산 지배 run, 80GB를 넘는 학습(시간캡슐 7.24B급 retrofit은 H200), 8B teacher·참고선 | 소형 모델 평가의 속도 향상(지연 지배) |

### 4.2 고른 상품과 선정 기준 (2026-11-18 스냅샷)

공개 열만 적는다. 같은 tier의 상품은 생성 시점에 가용한 순서로 시도한다(순위 = 표의 순서). 이 문서는 상품 id를 쓰지 않는다(고른 상품의 id는 비공개 운영 메모에만 둔다). **ESTIMATE / NOT RUN.** 스냅샷 2026-11-18의 상품 목록과 인스턴스 건수만 읽었다(177개 상품: GPU 139·CPU 38, vm 157·container 20, 인스턴스 0개).

| 구분 | tier | GPU x 개수 | region (location) | 형태 | port_mapped | vCPU | RAM GB | 디스크 GB | USD/h |
|---|---|---|---|---|---|---|---|---|---|
| 선택 | 3 | RTX 6000 Ada x1 | us/midwest (US Midwest) | vm | false | 12 | 72 | 350 | 1.23 |
| 대안 | 3 | RTX 6000 Ada x1 | kansascity-usa-1 (Kansas City, KS, United States) | vm | false | 12 | 80 | 350 | 1.39 |
| 예산 대안 | 3 | RTX A6000 x1 | desmoines-usa-1 (Des Moines, IA, United States) | vm | false | 12 | 64 | 256 | 0.82 |
| 예산 대안 | 3 | RTX A6000 x1 | wichita-usa-1 (Wichita, KS, United States) | vm | false | 12 | 64 | 256 | 0.82 |
| vCPU 대안 | 3 | RTX 5090 x1 | pl/1 (Gdańsk, Poland) | vm | false | 48 | 88 | 200 | 1.83 |
| 선택(연산 지배 run) | 4 | H100 x1 | us/aus/1 (Austin, TX, United States) | container | true | 19 | 207 | 151 | 3.15 |
| 대안(비교 등급) | 4 | H100 x1 | paris-france-1 (Paris, France) | vm | false | 24 | 240 | 1000 | 4.72 |
| 선택(80GB가 필요한 일) | 4 | A100 80GB x1 | montreal-canada-2 (Montreal, Canada) | vm | false | 28 | 120 | 850 | 1.73 |
| 대안 | 4 | A100 80GB x1 | beltsville-usa-1 (Beltsville, MD, United States) | vm | false | 16 | 160 | 1000 | 1.73 |
| 대안(80GB 초과) | 4 | H200 x1 | ca/yul/1 (Montreal, Canada) | container | true | 63 | 62 | 270 | 4.28 |
| 대안(80GB 초과, VM) | 4 | H200 NVL x1 | gb/bhx (Worcester, United Kingdom) | vm | false | 15 | 267 | 1000 | 4.67 |

**선정 기준과 충족 후보 수.** 기준은 VM 우선, 뉴욕 제외, vCPU·RAM·디스크 하한이다. 후보 수는 2026-11-17 대 2026-11-18이다.

| 기준 | 11-17 후보 수 | 11-18 후보 수 | 11-17 하한 USD/h | 11-18 하한 USD/h |
|---|---|---|---|---|
| 48GB급 RTX 6000 Ada 1장 VM, vCPU 12 이상, RAM 64GB 이상, 디스크 250GB 이상, 뉴욕 제외 | 4 | 3 | USD 1.23 | USD 1.23 |
| 48GB급 L40S 1장 VM, 같은 조건 | 4 | 0 | USD 1.26 | 없음 |
| 48GB급 RTX A6000 1장 VM(예산 대안), 같은 조건 | 6 | 6 | USD 0.82 | USD 0.82 |
| A100 80GB 1장 VM, vCPU 16 이상, RAM 128GB 이상 | 2 | 1 | USD 1.73 | USD 1.73 |
| H100 1장(형태 무관) | 14 | 8 | USD 3.14 | USD 3.15 |
| H100 1장 VM | 6 | 4 | USD 3.91 | USD 4.72 |
| H100 4장 이상 노드(자체 사전학습용) | 0 | 2 | 없음 | USD 23.4 |
| A100 80GB 8장 VM(자체 사전학습 대안) | 4 | 5 | USD 13.84 | USD 13.84 |
| H200 1장(형태 무관) | 10 | 11 | USD 4.67 | USD 4.28 |
| CPU 인스턴스, vCPU 16 이상, RAM 64GB 이상 | 16 | 16 | USD 0.63 | USD 0.68 |

**시간당 최저가 요약.**

| 항목 | 11-17 | 11-18 | 비고 |
|---|---|---|---|
| main(48GB급 VM) 최저가 | USD 1.23 | USD 1.23 | RTX6000Ada |
| A100 80GB VM 최저가 | USD 1.73 | USD 1.73 |  |
| H100 1장 최저가(형태 무관) | USD 3.14 | USD 3.15 | container |
| H100 1장 VM 최저가 | USD 3.91 | USD 4.72 |  |
| H100 4장 이상 노드 GPU당 최저 |  | USD 5.85 |  |
| CPU 인스턴스(16 vCPU 이상, RAM 64GB 이상) 최저가 |  | USD 0.68 | 16 vCPU |

**왜 이것들인가 (PROPOSAL).**

- **48GB 1장 VM이 주력인 이유.** 학습 메모리는 step당 16,384 token 기준 P50 / P90으로 HOPE 기제 retrofit(P1, §6.8) 135M급 약 8.7 / 10.6GB, 1.7B급 약 29.9 / 36.3GB이고 P2 loop·depth 적응은 1.7B급에서 약 37.8 / 47.2GB다. 24GB 카드는 1.7B급에서 부족하거나 활성 재계산(+약 33% 시간)이 필요하고, 병렬 평가 process 6–10개(각 약 2.5GB)도 여유가 작다. 48GB는 이 모든 일을 재계산 없이 담으면서 유효 TFLOP-hour 단가가 대형 GPU와 비슷하다. 80GB를 넘는 일은 §6.8의 표(1.7B급 전체 미세조정, 4B급 이상의 retrofit)에서만 나온다.
- **VM을 고른 이유.** 비교 등급 run은 고정 이미지(digest)와 uv lock으로 부팅해야 하고 VM에서 Docker `--gpus`가 동작한다(ARCHIVE, 재확인 안 함). container는 이미지를 우리가 고정할 수 있는지 공개 문서에 없다(OPEN-3).
- **미국 중서부(Des Moines·Kansas City·US Midwest)를 고른 이유.** 같은 GPU 종류에서 가장 싸다(§4.4). 뉴욕은 제외한다.
- **H100 container를 「연산 지배 run」에만 쓰는 이유.** 유효 FLOP당 최저가 후보지만(1.7B급·10억 token retrofit run 1건 USD 46.27 대 VM USD 69.34) container·port_mapped라 이미지 digest를 고정할 수 없고 디스크가 약 150–175GB다. 비교 등급(H-COMPUTE) run은 VM을 쓰거나, container라면 한 비교의 모든 run을 같은 상품에서 돌리고 driver·torch 버전을 원장에 기록한다(§7.4).
- **CPU 전용 인스턴스(대안, OPEN).** 스냅샷에는 CPU 상품 38개가 있다(예: 16 vCPU·RAM 64GB 이상이 시간당 USD 0.68). 135M급 batch=1 평가는 지연·CPU 지배라 후보가 될 수 있으나 CPU 추론이 GPU eager보다 느릴 가능성이 커서(미측정) T04 microbenchmark의 선택 항목으로만 둔다. 같은 비교 안에서는 CPU와 GPU 실행을 섞지 않는다(§7.4).

### 4.3 GPU 사양과 USD/TFLOP-hour

출처는 NVIDIA 공식 문서다. BF16은 Tensor Core **dense**(희소성 미적용)이며 FP32 누적 기준이다. mUSD = milli-USD(천분의 1 USD). 「유효」는 §6.7의 roofline 추정(SmolLM2-135M, 중앙 가정)이며 **실측 전에는 결론이 아니다**. 가격은 2026-11-18 스냅샷의 GPU 종류별 1장 최저가 listing(뉴욕 제외)이다. L40S는 2026-11-18 스냅샷에 1장 상품이 없어 표에서 뺐다(사양: BF16 362.05, 48GB, 864 GB/s).

| GPU | 최저가 listing | USD/h | BF16 dense TFLOPS | BW GB/s | VRAM | mUSD / peak TFLOP-h | 유효 TFLOPS(추정) | mUSD / 유효 TFLOP-h(추정) |
|---|---|---|---|---|---|---|---|---|
| RTX 6000 Ada | us/midwest vm | 1.23 | 364.2 | 960 | 48GB | 3.38 | 55 | 22.36 |
| RTX A6000 | us/midwest vm | 0.75 | 154.8 | 768 | 48GB | 4.84 | 34 | 22.06 |
| RTX 4090 | de/fra/3 container | 0.58 | 165.2 | 1008 | 24GB | 3.51 | 40 | 14.50 |
| RTX 3090 | de/fra/3 container | 0.42 | 71.2 | 936 | 24GB | 5.90 | 23 | 18.26 |
| RTX 5090 | us/aus/1 container | 1.15 | 209.5 | 1792 | 32GB | 5.49 | 59 | 19.49 |
| RTX PRO 6000 | beltsville-usa-1 vm | 3.14 | 503.8 | 1792 | 96GB | 6.23 | 92 | 34.13 |
| A100 80GB | montreal-canada-2 vm | 1.73 | 312.0 | 1935 | 80GB | 5.54 | 77 | 22.47 |
| A100 40GB | calgary-canada-1 vm | 1.99 | 312.0 | 1555 | 40GB | 6.38 | 69 | 28.84 |
| H100 | us/aus/1 container | 3.15 | 989.5 | 3350 | 80GB | 3.18 | 174 | 18.10 |
| H200 | ca/yul/1 container | 4.28 | 989.5 | 4800 | 141GB | 4.33 | 215 | 19.91 |
| H200 NVL | gb/bhx vm | 4.67 | 835.5 | 4800 | 141GB | 5.59 | 198 | 23.59 |
| B200 | au/syd/1 container | 8.73 | 2250.0 | 8000 | 180GB | 3.88 | 409 | 21.34 |

유효 TFLOP-hour 단가는 GPU 종류에 따라 약 14.5–34.1 mUSD(중앙값 약 22)로 평평하다(2026-11-17 스냅샷에서는 14.5–28.8 mUSD). 그래서 tier는 시간당 가격이 아니라 메모리 헤드룸·vCPU/RAM·VM·벽시계로 고른다.

**사양 출처.** (S1) [NVIDIA RTX Blackwell GPU Architecture 백서](https://images.nvidia.com/aem-dam/Solutions/geforce/blackwell/nvidia-rtx-blackwell-gpu-architecture.pdf) Table 3: RTX 5090 BF16(FP32 누적) 209.5 dense, 32GB GDDR7, 1792 GB/s; RTX 4090 165.2, 24GB, 1008; RTX 3090 71.2, 24GB, 936. (S2) [NVIDIA RTX PRO Blackwell GPU Architecture 백서](https://www.nvidia.com/content/dam/en-zz/Solutions/design-visualization/quadro-product-literature/NVIDIA-RTX-Blackwell-PRO-GPU-Architecture-v1.0.pdf) Table 4: RTX A6000 154.8 / 768 GB/s / 48GB; RTX 6000 Ada 364 / 960 / 48GB; RTX PRO 6000 Blackwell Workstation Edition 503.8, 96GB GDDR7, 1792 GB/s(Max-Q 438.9). (S3) [NVIDIA Ada GPU Architecture(proviz) 백서](https://images.nvidia.com/aem-dam/en-zz/Solutions/technologies/NVIDIA-ADA-GPU-PROVIZ-Architecture-Whitepaper_1.1.pdf) Table 2: RTX 6000 Ada FP16/BF16 Tensor(FP32 누적) 364.2 dense. (S4) [NVIDIA L40S 제품 페이지](https://www.nvidia.com/en-us/data-center/l40s/): BF16 362.05 / 733(sparsity), 48GB GDDR6, 864 GB/s. (S5) [NVIDIA A100 datasheet](https://www.nvidia.com/content/dam/en-zz/Solutions/Data-Center/a100/pdf/nvidia-a100-datasheet-nvidia-us-2188504-web.pdf): BF16 312 / 624(sparsity), 80GB, 1,935(PCIe)·2,039(SXM) GB/s. (S6) NVIDIA [H100](https://www.nvidia.com/en-us/data-center/h100/)·[H200](https://www.nvidia.com/en-us/data-center/h200/) 제품 페이지: BF16 1,979(SXM)·1,671(NVL) **with sparsity**이므로 dense는 그 절반(989.5·835.5)으로 유도했다. H100 3.35 TB/s, H200 141GB·4.8 TB/s. (S7) NVIDIA [HGX](https://www.nvidia.com/en-us/data-center/hgx/)·[DGX B200](https://www.nvidia.com/en-us/data-center/dgx-b200/) 페이지: FP16/BF16 36 PFLOPS(8 GPU, sparsity)·메모리 1,440GB·64 TB/s는 8 GPU 합계라 GPU당 2.25 PFLOPS·180GB·8 TB/s는 **유도치**다.

**확인하지 못한 것 (OPEN-9).** A100 40GB의 대역폭 1,555 GB/s는 40GB 사양서 값이며 이번에 조회하지 않았다. 상품이 어느 변종(H100 SXM/NVL/PCIe, RTX PRO 6000 Workstation/Max-Q/Server)인지는 상품 정보에 없다. L40는 제품 페이지에 BF16 수치가 없고, A10·A40·A4000·A5000·L4·V100·GH200·Gaudi2는 공식 수치를 읽지 못해 비교에서 뺐다. 노트북 GPU(RTX 5070 Ti Laptop: 12GB GDDR7, 192-bit, AI TOPS 992, [NVIDIA 노트북 비교 페이지](https://www.nvidia.com/en-us/geforce/laptops/compare/))의 BF16 약 62 TFLOPS와 대역폭 약 672 GB/s는 AI TOPS와 버스 폭에서 **유도한 가정**이다.

### 4.4 피할 상품 (스냅샷 수치로 직접 검증)

받은 가설 4개를 2026-11-18 스냅샷으로 검증했다(상품 177개).

| 가설 | 스냅샷 수치 | 판정 |
|---|---|---|
| A100 40GB 상품이 A100 80GB보다 비싸다 | A100(40GB) 1장 listing 5개 1.99–4.57 USD/h(중앙 2.85), A100 80GB 14개 1.73–4.70(중앙 2.32). 최저가끼리 1.99 대 1.73 | **검증됨.** 같은 BF16 312 TFLOPS에 메모리는 절반인데 비싸다. 40GB를 고를 이유가 없다 |
| 뉴욕(newyork-usa-1) 지역에 프리미엄이 있다 | 같은 GPU의 비-뉴욕 최저 대 뉴욕: A100 1.99 대 4.57(x2.3), A100 80GB 1.73 대 4.70(x2.7), H100 3.15 대 8.57(x2.7), A6000 0.75 대 2.76(x3.7), A4000 0.22 대 1.15(x5.2), V100 0.36 대 3.35(x9.3). 비교 가능한 7종 모두 뉴욕이 비싸다(x2.3–9.3) | **검증됨.** 뉴욕은 후보에서 제외한다 |
| container는 RAM/vCPU가 적다 | RTX 4090 container vCPU 10·RAM 10GB, RTX 5090 container 7·15GB, RTX 3090 container 8·16GB, A6000 container 5·23–47GB. 같은 GPU의 VM은 RTX 5090 48·88GB, RTX 4090 12·70GB. 그러나 H100 container는 19·207GB로 VM(16–26·200–268GB)과 같거나 많고 H200 container는 15–63·62–251GB | **부분 검증.** GeForce·A6000 container는 RAM이 병렬 평가 process 수를 막을 만큼 적다. H100·H200 container는 아니다. GPU 종류별로 본다 |
| multi-GPU 노드는 소형 모델에 이득이 없다 | GPU당 단가: A100 80GB 1장 1.73 대 다장 1.73, RTX 6000 Ada 1.23 대 1.39, H100 3.15 대 5.85, A6000 0.75 대 0.82. 다장 할인이 없다 | **부분 검증.** 가격 이득은 없다. 소형 모델은 1장에 들어가 DDP 이득이 없고, 벽시계가 필요하면 독립 run을 GPU별로 병렬로 돌리면 된다 |

**그 밖에 피하는 것 (이유 포함).**

| 상품 | 이유 |
|---|---|
| RTX 4090 / RTX 5090 container(RAM 10–15GB, vCPU 7–10) | 병렬 평가 process(각 약 2–3GB RAM)와 HF 적재에 부족하다. 이미지 digest를 고정할 수 없을 수 있다(OPEN-3). 단 24GB·USD 0.58로 135M급 retrofit run의 비용은 가장 싸다(5건 묶음 USD 0.53). 48GB급(USD 0.85) 대비 절감액이 run당 약 USD 0.32로 작아 이 계획은 쓰지 않는다 |
| A100 40GB(1.99–4.57) | A100 80GB가 더 싸다 |
| 뉴욕(newyork-usa-1)의 모든 상품 | 같은 GPU 대비 x2.3–9.3 |
| 다장 노드(2·4·8장) | GPU당 단가 동일, 소형 모델에 이득 없음 |
| B200 1장 USD 8.73(시드니, listing 1개) | 소형 모델은 활용률이 낮아 이득이 없고 단일 listing이라 가용성 위험 |
| GH200 | 상품 정보에 CPU 아키텍처가 없다. Grace(Arm)이면 wheel·이미지 호환 위험(OPEN). 2026-11-18 스냅샷에는 상품이 없다 |
| V100(BF16 하드웨어 미지원) | bf16 retrofit 학습의 비교 환경으로 부적합하다 |

### 4.5 유효 실험 1건의 총비용: GPU 종류별 비교 (ESTIMATE, 중앙 가정)

§2의 식으로 계산했다(2026-11-18 가격). 「run 1건/인스턴스」는 준비 비용을 한 run이 다 지는 경우이고 「5건/인스턴스」는 seed 묶음으로 나눈 경우다. 학습 메모리가 카드 용량의 90%를 넘으면 활성 재계산(+33% 시간)을 넣고, 그래도 안 맞으면 뺐다. 대표 run 3종은 이 문서의 새 phase 항목에서 고른 것이다: 135M급 HOPE 기제 retrofit run(1.5억 token, 4층, P1의 §6.5), 1.7B급 같은 run, 큰 retrofit run(1.7B급, 10억 token, 14층. P5급).

**HOPE 기제 retrofit run 1건 (135M급, 1.5억 token, 4층)**

| GPU | 형태 | USD/h | vCPU / RAM | run 1건/인스턴스 | 5건/인스턴스 | run 시간 h | 추정 MFU | 학습 메모리 GB |
|---|---|---|---|---|---|---|---|---|
| RTX 6000 Ada | vm | 1.23 | 12 / 72GB | USD 1.19 | USD 0.85 | 0.43 | 0.15 | 8.4 |
| RTX A6000 | vm | 0.75 | 6 / 48GB | USD 1.01 | USD 0.80 | 0.69 | 0.22 | 8.4 |
| RTX 4090 | vm | 0.86 | 12 / 70GB | USD 1.02 | USD 0.78 | 0.59 | 0.24 | 8.4 |
| RTX 5090 | container | 1.15 | 7 / 15GB | USD 1.06 | USD 0.74 | 0.40 | 0.28 | 8.4 |
| A100 80GB | vm | 1.73 | 16 / 160GB | USD 1.37 | USD 0.88 | 0.31 | 0.25 | 8.4 |
| H100 | container | 3.15 | 19 / 207GB | USD 1.71 | USD 0.83 | 0.14 | 0.18 | 8.4 |
| H100 | vm | 4.72 | 24 / 240GB | USD 2.57 | USD 1.24 | 0.14 | 0.18 | 8.4 |
| H200 | container | 4.28 | 63 / 62GB | USD 2.17 | USD 0.97 | 0.11 | 0.22 | 8.4 |

**HOPE 기제 retrofit run 1건 (1.7B급, 1.5억 token, 4층)**

| GPU | 형태 | USD/h | vCPU / RAM | run 1건/인스턴스 | 5건/인스턴스 | run 시간 h | 추정 MFU | 학습 메모리 GB |
|---|---|---|---|---|---|---|---|---|
| RTX 6000 Ada | vm | 1.23 | 12 / 72GB | USD 5.56 | USD 5.21 | 2.91 | 0.30 | 29.1 |
| RTX A6000 | vm | 0.75 | 6 / 48GB | USD 6.36 | USD 6.15 | 5.68 | 0.36 | 29.1 |
| RTX 4090 | vm | 0.86 | 12 / 70GB | USD 8.63 | USD 8.39 | 6.78 | 0.37 | 14.9(ckpt) |
| A100 80GB | vm | 1.73 | 16 / 160GB | USD 7.26 | USD 6.77 | 2.69 | 0.38 | 29.1 |
| H100 | container | 3.15 | 19 / 207GB | USD 5.54 | USD 4.66 | 0.99 | 0.32 | 29.1 |
| H100 | vm | 4.72 | 24 / 240GB | USD 8.31 | USD 6.98 | 0.99 | 0.32 | 29.1 |

**큰 retrofit run 1건 (1.7B급, 10억 token, 14층)**

| GPU | 형태 | USD/h | vCPU / RAM | run 1건/인스턴스 | 5건/인스턴스 | run 시간 h | 추정 MFU | 학습 메모리 GB |
|---|---|---|---|---|---|---|---|---|
| RTX 6000 Ada | vm | 1.23 | 12 / 72GB | USD 53.58 | USD 53.23 | 30.21 | 0.30 | 34.5 |
| RTX A6000 | vm | 0.75 | 6 / 48GB | USD 63.49 | USD 63.28 | 58.95 | 0.36 | 34.5 |
| A100 80GB | vm | 1.73 | 16 / 160GB | USD 69.58 | USD 69.10 | 27.88 | 0.38 | 34.5 |
| H100 | container | 3.15 | 19 / 207GB | USD 47.16 | USD 46.27 | 10.22 | 0.32 | 34.5 |
| H100 | vm | 4.72 | 24 / 240GB | USD 70.66 | USD 69.34 | 10.22 | 0.32 | 34.5 |
| H200 | container | 4.28 | 63 / 62GB | USD 58.24 | USD 57.04 | 9.27 | 0.36 | 34.5 |
| RTX 5090 | vm | 1.83 | 48 / 88GB | USD 137.38 | USD 136.87 | 52.25 | 0.40 | 20.3(ckpt) |

**읽는 법.** (1) 135M급과 1.7B급의 4층 retrofit run(1.5억 token)에서는 GPU 종류에 따른 비용 차이가 USD 몇 달러 수준이라 **tier 선택이 총비용을 좌우하지 않는다.** 좌우하는 것은 준비 시간의 상각이다(135M급 RTX 6000 Ada VM에서 run 1건 USD 1.19, 5건 묶음 USD 0.85). (2) 큰 run에서는 48GB급 VM(USD 53.23)과 H100 VM의 비용이 비슷하고 벽시계만 3배 차이다(30시간 대 10시간). 그래서 대형 tier의 이유는 비용이 아니라 **세션 상한·대기 시간**이다. H100 container는 가장 싸지만 이미지를 고정할 수 없다. (3) 32GB RTX 5090은 1.7B급 큰 run에서 활성 재계산이 필요해 1.6–2.6배 비싸다. 5090 VM은 vCPU 48·RAM 88GB가 장점이라 병렬 평가 process가 많을 때만 의미가 있다. (4) 이 표는 추정이다. MFU 가정이 틀리면 순위가 바뀔 수 있다(§6.7, §8).

### 4.6 runcrate 공개 문서에서 확인한 운영 사실

키 없이 공개 웹 문서만 열람했다(2026-11-17). **CONFIRMED**는 원문에 있는 것, **OPEN**은 확인하지 못한 것이다. 문서는 바뀔 수 있다.

| 항목 | 확인 결과 | 출처 |
|---|---|---|
| 과금 단위 | 대부분 초 단위, 일부 GPU는 분 단위 올림(삭제 뒤 teardown 약 30초 포함). **부팅은 과금되지 않는다.** 일부 상품은 최소 과금이 있다(스냅샷에서는 L4 1개가 60분). 인계 전에 실패한 launch는 과금되지 않는다. CONFIRMED | [pricing](https://www.runcrate.ai/pricing), [instances overview](https://www.runcrate.ai/docs/instances/overview.md) |
| 자동 종료 | CLI `--max-runtime`(5분–168시간)과 `--idle-stop`(5분–24시간, "GPU 5% 미만 + 접속자 없음"). 종료는 terminate이며 로컬 디스크가 삭제된다. 둘 다 생략하면 꺼져 있다. API 필드명은 OPEN-5. CONFIRMED(CLI) | [CLI instances](https://www.runcrate.ai/docs/cli/instances) |
| 영구 볼륨 | 10–10,000GB, 0.03 USD/GB-월, `/workspace` 마운트, terminate 뒤 유지, 한 번에 한 인스턴스에만 attach, 백업 아님. 스냅샷은 NOT STATED. vm 지원은 OPEN-4. CONFIRMED | [storage](https://www.runcrate.ai/storage), [storage overview](https://www.runcrate.ai/docs/storage/overview.md) |
| 이미지 | 템플릿(devbox·train·inference)으로 고르고 `launch_script` 옵션이 있다. 사용자 정의 이미지와 driver 선택은 NOT STATED(OPEN-3) | [compute](https://www.runcrate.ai/compute) |
| vm 대 container | 공개 문서는 container로 서술하고 상품은 vm/container를 구분한다(OPEN-1) | [instances overview](https://www.runcrate.ai/docs/instances/overview.md) |
| spot | 개념만 서술(회수 알림 2–60분). 이 계획은 쓰지 않는다(OPEN-6) | 같은 곳 |
| 데이터 전송 | NOT STATED(OPEN-7) | 열람한 모든 페이지 |
| 시작 시간 | launch→running 중앙값 4분 14초, 90%는 6분 50초 이내(449회) | [compute](https://www.runcrate.ai/compute) |
| 월 약정 | 1–12개월 선불, 최대 15% 할인, 취소 불가(스냅샷 1/3/6/12개월 5/8/11/15%) | [pricing](https://www.runcrate.ai/pricing) |
| 잔액 | 1달러 미만이면 자동 충전 시도 후 메일, 실행 중 인스턴스는 15분 뒤(또는 −10달러에 닿으면 더 일찍) 삭제될 수 있다 | [pricing](https://www.runcrate.ai/pricing) |

### 4.7 스냅샷 갱신 이력: 2026-11-17에서 11-18로

상품은 날마다 바뀐다. 2026-11-17 스냅샷(192개)에서 2026-11-18(177개)로 추가 31, 삭제 46, 공통 146(가격이 바뀐 것 1)이었다. 이 문서의 가격과 선정은 2026-11-18 기준이며, 아래는 어제와 달라진 상품군의 기록이다.

| 상품군 | 11-17 | 11-18 | 의미 |
|---|---|---|---|
| L40S 1장 VM | 4개, 하한 USD 1.26 | 0개 | 주력 후보 한 종류가 사라졌다. RTX 6000 Ada 1장 VM(6 → 5개, 하한 USD 1.23)이 남아 주력은 유지된다 |
| H100 1장 VM | 6개, 하한 USD 3.91 | 4개, 하한 USD 4.72 | 11-17의 하한 상품(Des Moines, USD 3.91)이 사라지고 오늘 하한은 Paris, France의 USD 4.72다. 비교 등급 VM run의 가격이 약 21% 오른다 |
| H100 1장 container | 8개, 하한 USD 3.14 | 4개, 하한 USD 3.15 | 유일한 가격 변경(+USD 0.01). 상품 수는 절반 |
| H100 2장 VM · 4장 VM | 2개 · 0개 | 0개 · 2개 | 4장 VM의 GPU당 가격은 USD 5.85다 |
| H200 container | 7개, 하한 USD 5.22 | 9개, 하한 USD 4.28 | 하한이 내려갔다 |
| A100 80GB 8장 VM | 4개, USD 13.84 | 5개, USD 13.84 | 자체 사전학습의 대안 노드(GPU당 USD 1.73) |
| B200 · GH200 | B200 VM 1개, GH200 VM 1개 | B200 container 1개(USD 8.73), GH200 0개 | 참고만. 이 계획은 쓰지 않는다 |

11-17 스냅샷의 가격으로 계산했던 표를 11-18 가격으로 다시 계산했을 때 모든 phase 합계(P50)의 변화는 −0.0% ~ +0.3%였다(2026-11-18판의 확인이며 그 표의 phase 정의는 이번 판과 다르다). 선택 지렛대는 쓰지 않는다: 스냅샷의 상품 대부분(123 / 177)에 1개월 약정 5% 할인 항목이 있다. 약정은 승인과 환불 조건이 필요한 비용 결정이라 이 계획에 넣지 않았다(OPEN-17과 같은 항목).

## 5. phase별 자원 배정

### 5.1 원칙: gate는 사용자 환경에서, 학습과 대량 readout은 싼 곳에서

**PROPOSAL.** 두 가지를 구분한다.

1. **E2E·회귀 gate**([09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §5·§6의 UJ0~UJ6): 사용자가 자기 환경에서 재현할 수 있어야 한다. 그래서 **host CPU(+노트북)** 에서 돈다. 클라우드에서 만든 작은 체크포인트(수십 MB~수 GB)를 host로 가져와 실제 `fcl` CLI·실제 pretrained 가중치·실제 runtime 프로세스 재시작으로 돌린다. 클라우드 GPU에서만 도는 gate는 사용자가 재현할 수 없으므로 gate로 인정하지 않는다.
2. **학습·대량 readout**: 연산·시간이 많이 드는 일은 가장 싼 적합한 tier에서 돌린다.

**장치가 다르면 숫자가 다르다.** GPU에서 학습한 체크포인트를 CPU에서 재현하면 수치가 조금 달라진다(§7.4의 Melete J1 사례: CPU와 CUDA의 확률 차이가 1e-6 수준이었고 판단 범주는 모두 같았지만 원래의 수치 guard는 충족하지 못했다). 그래서 "재시작 전후 응답이 허용오차 안에서 같다"(P1-T10, P0-T31) 같은 Contract gate의 허용오차는 **장치 종류별로 선언**하고, 같은 장치에서 재시작 전후를 비교한다. OPEN-12.

### 5.2 배정표: 작으면 생기는 손해, 크면 낭비인 이유

**ESTIMATE.** 규모는 P50이며 비용은 클라우드 과금만이다(135M급 경로 / 1.7B급 경로, USD). 근거 숫자는 §6.

| phase | 작업 | 배정 | 이보다 작으면 (품질·효율 손해) | 이보다 크면 (낭비인 이유) | 규모 P50 |
|---|---|---|---|---|---|
| P0 | UJ0 종료 gate(층 S, P0-R950 ~ R1035: 핵심 arm × 분량 3칸 × 과제 4종과 되묻기 × 렌더링 둘 × 모델 둘. 2026-12-02판은 P0-R17 ~ R286) | host CPU(층 S의 SmolLM2-135M과 360M, served W 8,192). 층 R의 gate 묶음(P0-R1352 ~ R1361)은 구독 제품 호출(host에서 호출) | 더 줄이면 단계·arm·분량이 빠져 시험대가 전체 제품이 아니게 된다([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §9.4) | 클라우드 전용 gate는 사용자가 재현할 수 없다 | host 중간 약 3.8시간(1회, 핵심 arm). 층 R gate 묶음의 구독 호출은 논리 입력 약 7.16M token. 2026-12-02: 28.6시간 |
| P0 | P0-T25 기반 선택 spike(BS-1 ~ BS-7: 천장, 바닥, 12GB 학습 가능, host gate 시간, 형식 준수, 도구 loop, 읽기 한계) | host와 노트북(로컬만). 2026-12-02판은 host·노트북 먼저, 승인 시 runcrate 1~2 인스턴스 | 실측이 없으면 처리량 가정(§6.4)이 그대로 남는다. 클라우드 실측은 기본 계획에 없다 | 클라우드 비교는 기본 계획에 대상이 없다(층 O를 열 때만) | host·노트북 약 2.4시간. USD 0(2026-12-02: USD 4.6) |
| P0 | dev pilot(층 S dev-S, P0-R1036 ~ R1221. 2026-12-02판은 P0-R287 ~ R631) | 노트북 GPU(층 S의 135M과 360M). 층 O는 선택(runcrate 48GB급 1장. 2026-12-02판은 층 (i) 8B급과 층 (ii) 1.7B급을 runcrate에서) | host 직렬은 층 (i)에서 긴 context라 며칠 단위이고 메모리 압박 속에서 한 대를 점유한다 | 8B bf16은 약 16GB라 48GB에 맞는다. A100·H100은 decode 지배라 이득이 작다 | 노트북 1회 약 22시간. USD 0(2026-12-02: USD 202) |
| P0 | sealed readout(층 S sealed-S, P0-R1222 ~ R1351, D-18. 2026-12-02판은 P0-R632 ~ R901) | 노트북 GPU(층 S 135M. 360M은 병행을 정할 때). 층 O는 선택 | 같음 | 같음 | 노트북 약 38시간(135M). USD 0(2026-12-02: USD 142) |
| P0 | 층 R(P0-R937 ~ R949 제품 spike, P0-R1352 ~ R1413 gate와 readout, P0-R1414 ~ R1431 반복 잡음) | 구독 agent 제품 둘(host에서 호출. 사람이 하는 Antigravity 소수 run은 D-80) | 한도 보호 규칙(D-81, docs/18 §14.4) 없이 돌리면 사용자의 다른 작업을 막는다 | 한도 소비의 대부분이 `agent` arm이다. 한도가 모자라면 docs/18 §9.4의 절삭을 먼저 적용한다 | 구독 한도(논리 입력 token은 Claude Code 약 0.62억, Codex CLI 약 1.35억). 금전 비용 0 |
| P1 | T04 확인: 기반과 자원(뜻 바뀜. 2026-12-02판은 microbenchmark) | 노트북과 host(재측정). 클라우드 2종 측정은 기본 계획에 없다 | 재측정이 없으면 유효 처리율(±2배)·지연 가정이 P1 계산에 그대로 남는다 | 클라우드 비교는 기본 계획에 대상이 없다 | USD 0(2026-12-02: 10 / 10) |
| P1 | T09 쓰는 법 학습(OL-1. seed마다 checkpoint 하나)과 T30 같은 노출의 Transformer 적응 arm 학습. 2026-12-02판은 HOPE 기제 retrofit 학습(checkpoint 묶음 × seed) | 노트북 GPU(기본 계획). 1.7B급으로 올리면 main 1장(메모리 P50 약 30GB). 2026-12-02판: 135M급 노트북 우선, 부족하면 main 1장 | host CPU는 run 1건이 약 50–160시간이라 불가. 노트북 12GB는 135M급만 되고 연결 단절·시간 상한이 위험하다. seed·arm을 줄이면 sealed readout이 INCONCLUSIVE가 되기 쉽다 | H100은 135M급 run을 수 분 줄일 뿐이고 준비 비용이 run 비용을 넘는다 | OL-1 seed 셋 기준 약 33.5시간(낮게 1.3, 높게 112. 2차 미분 처리량의 보정값, 상한 아님)과 적응 arm 학습 약 13.1시간(낮게 2.6, 높게 43.5), USD 0(2026-12-02, 묶음 6개 기준: 23 / 162) |
| P1 | T12·T15 readout(HOPE(Sleep) 군·Melete 군의 세션 14종)과 T23 같은 기반 Transformer 군 재실행, 적응 arm 평가 | 노트북 GPU(기본 계획). 2026-12-02판: main 1장(병렬 process). 135M급은 노트북 대안 | host 직렬은 세션 수만큼 한 대를 점유한다 | readout은 지연·CPU 지배라 GPU를 키워도 빨라지지 않는다. vCPU가 많은 상품이 이득이다 | dev 약 18.9시간, sealed 학습 군 약 96시간(세션 6,720개), 적응 arm 평가 약 15.1시간(기준), USD 0(2026-12-02: 28 / 86) |
| P1 | T24 TR-1A(전체 미세조정·low-rank 적응·replay) | 노트북 GPU(135M `ft-full` 4K token 약 6.5GB, 360M은 checkpointing으로 약 8.3GB). 1.7B급: large 1장(전체 미세조정 약 61GB). 2026-12-02판: 135M급 main 1장(약 13GB) | 48GB에서는 1.7B급 전체 미세조정이 안 맞아 부분 갱신으로 바뀌면 「전체 미세조정」 대조가 약해진다 | H200은 필요 없다 | 약 16.6시간(기준. 출발점 둘 × 방법 3종), USD 0(2026-12-02: 8.1 / 34) |
| P1 | UJ0·UJ1 회귀 gate(T16) | host CPU(회귀는 층 S만, 2026-12-03) | 이미 최소(무료) | 클라우드 전용 gate는 불인정 | host 중간 점검 약 2.0시간과 종료 gate 약 8.4시간, 합 기준 약 10시간(2026-12-02: host 31.2 / 50.2시간) |
| P2 | loop·depth 적응 학습, family × loop·depth 격자 readout | main 1장. 1.7B급은 학습 메모리 P90 약 47GB라 large 가능 | 노트북은 12GB·단절로 불가. seed·arm을 줄이면 등급 3 확증의 검정력이 약해진다 | A100·H100은 비용이 ±15% 안이고 벽시계만 줄인다 | 307 / 1,113 |
| P3 | 판정 teacher rollout, 학습된 context switch 공동 미세조정, readout | main 1장 | 노트북은 단절 위험. 시행착오형 신호는 시도 수가 비용이다 | 비용이 GPU 크기보다 배치 평가 구현과 시도 횟수에 좌우된다 | 139 / 535 |
| P4 | Sleep v1(recipe × seed, teacher 증류), 세션 간 readout, ET-3p | main 1장. 1.7B급 전체 갱신·8B teacher는 large | 48GB 미만이면 전체 갱신이 안 맞아 부분 갱신으로 바뀐다 | ≤0.6B에 H100은 비용이 같고 준비만 늘린다 | 279 / 1,170 |
| P5 | 둘째 기반 재학습·복제 readout·같은 기반 Transformer 군(agent 포함) | main 또는 large(4B급 retrofit 메모리 P50 약 62GB) | 48GB에서는 1.7B급 retrofit이 한계(P90 약 46GB) | H200은 80GB를 넘는 일에서만 | 967 / 2,445 |
| P5 | 시간캡슐 기반(7.24B급) retrofit 학습·ET-3 run·consumer soak | large: H200 1장(retrofit 메모리 P50 약 96GB). ET run·soak는 main 1장 | 80GB 카드에는 안 들어간다 | 다중 GPU 노드는 소형 모델에 이득이 없다(§4.4) | 2,417 (+ ET-3 85, soak 34) |
| P6(ET) | 봉인 recipe retrofit 재학습, ET-4 봉인 run | large(H200) + main 1장 | retrofit을 줄이면 ET-4 기반의 질이 약해진다 | ET run은 write·decode 지연 지배라 GPU를 키워도 빨라지지 않는다 | 798 (+ ET-4 151) |

### 5.3 실험 A–E·결정적 실험의 자리

[13-schema-decomposition-and-interference.md](/home/jimmy/repos/full-continual-learning/docs/13-schema-decomposition-and-interference.md) §10의 실험 A–E와 [14-schema-lifecycle-crud-and-joint-paper.md](/home/jimmy/repos/full-continual-learning/docs/14-schema-lifecycle-crud-and-joint-paper.md) §8의 결정적 실험은 별도 phase가 아니라 기존 phase의 작업이다([09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §6-1이 phase 칸을 정한다). 자원 규모를 가늠하는 참고다(NOT RUN).

| 실험 | 들어갈 phase | 규모 가늠 (ESTIMATE) |
|---|---|---|
| A 간섭 분리 | P1(계측·Contract), P2~P4(쓰기 범위·lure·store 규모 아래 간섭) | 새 arm(`ftall`, `adapters`)은 P2에서 더한다. P2 readout 격자에 arm 2~3개를 더하는 규모이고 §6.6의 P2 readout 비용에 비례한다 |
| B base와 post-training 분기(SFT·RL) | P1의 TR-1A(얇게)가 같은 질문의 첫 형태. 그 밖은 결정 전(P2·P5의 제안) | RL은 시도 횟수가 비용이라 P3 teacher rollout 규모(수백만 rollout)가 최소다. 이 문서는 견적하지 않는다(OPEN) |
| C 용량(= Joint)과 지속학습 | P1~P5 | 모델 복제·adapter 대조는 같은 저장 예산이므로 학습 run 수가 arm 수에 비례한다 |
| D artifact 재사용·기능 보존 | P1(왕복 동등)~P4(offload/reload 규모) | 평가 위주라 계산은 작고 재색인·offload 비용(§6.3의 `swaps`, `swap_s`)이 지배한다 |
| E Melete 계산 효율 | P1(경우별 계측)~P4 | §6.6의 P2 격자와 P4 SE 대 SES readout 자체다 |
| 14 §8 CU / D / R / Joint | P1~P4 | 정책 비교의 arm 수에 비례하고 같은 저장 예산 대조를 포함한다 |

### 5.4 P0(시험대)와 P6(ET), 시간캡슐 기반, 같은 기반 Transformer 군의 자원 배정

**PROPOSAL.** §5.1의 원칙과 §7.4(한 비교의 run은 같은 장치·상품)를 그대로 둔다.

| phase | E2E·회귀 gate(사용자 환경) | 학습·대량 readout | 이유와 한계 |
|---|---|---|---|
| P0(시험대) | host CPU. UJ0 종료 gate(층 S, P0-R950 ~ R1035)가 host에서 재현돼야 한다. 벽시계 1회 핵심 arm 중간 약 3.8시간(낙관 2.5 ~ 비관 7.6)이며 이 처리량은 가정이다(P0-T25에서 측정). 층 R의 gate 묶음(P0-R1352 ~ R1361)은 구독 제품 호출이다. 노트북은 층 S의 dev·sealed(P0-R1036 ~ R1351) | 클라우드 없음(기본 계획, 2026-12-03). 층 S의 dev·sealed는 노트북, 층 R은 구독 한도. 선택 층 O를 열면 runcrate 48GB급 1장 VM에서 8B급 HF bf16 서빙(2026-12-02판의 층 (i)과 층 (ii) 1.7B급, P0-R287 ~ R451 등) | 학습이 없어 메모리 부담은 작다. 한 비교 안의 arm은 같은 장치에서 돈다. 층 S와 층 R의 값은 한 곡선에 겹치지 않는다(docs/18 §7.4). 층 O를 열 때(2026-12-02): 8B bf16 약 16.4GB이고 긴 context 호출은 KV cache가 동시 sequence를 제한한다(§6.4) |
| P1~P4 | host CPU(층 S의 UJ0 회귀 + 그 phase의 UJ. 2026-12-03) | P1: 노트북 GPU(기본 계획, 클라우드 없음). P2~P4: runcrate 48GB급 1장 VM. 1.7B급의 전체 미세조정(TR-1A)과 Sleep v1의 전체 갱신은 large | 같은 기반 Transformer 군은 새 cohort로 그 phase의 기반 크기로 다시 돈다(MD-1202-I). 기반에서 되지 않는 arm은 「해당 없음」이라 비용이 없다 |
| P5 | host CPU | runcrate: 둘째 기반(1.7B급 또는 4B급)의 학습·readout은 main 또는 large, 시간캡슐 기반 retrofit은 H200 | 시간캡슐 7.24B급 retrofit의 학습 메모리 P50 약 96GB는 80GB 카드를 넘는다. 13B급은 더 크다 |
| P6(ET) | host CPU. 소형 시간캡슐 기반(GPT-1900급, 1.7B–3.3B)으로 절차 전체를 재현하는 규모를 gate로 한다. 봉인 최종 판정 run은 gate가 아니다 | runcrate 48GB급 1장 VM. 시간캡슐 7B–13B급 retrofit과 ET-4 run | Talkie 13B는 bf16 약 26GB라 host RAM에 맞지 않는다. 4-bit급 변환본은 충실도가 검증되지 않았다 |
| 시간캡슐 기반 확보 | 해당 없음 | 안 1(공개 모델 사용)은 48GB급 1장. 안 2·3(자체 사전학습)은 4장 이상 노드(H100 4장 VM 또는 A100 80GB 8장 VM) | 중형 자체 사전학습은 한 노드로 약 2.5–4개월이다. 다중 노드 지원은 미확인(OPEN-22) |

## 6. 작업량 추정 (ESTIMATE / NOT RUN)

### 6.1 공식과 가정

모든 가정은 (낙관, 중앙, 비관) 세 값이며 정수 가정은 반올림한다. **낙관 = 그 가정의 10% 분위, 중앙 = 중앙값, 비관 = 90% 분위(나쁜 쪽 기준)** 로 읽는다. 비관값을 전부 곱하면 비현실적으로 넓어지므로 **각 가정을 이 분위 함수(구간별 보간, 배율형 가정은 로그 척도)로 독립 표본 3,000회를 뽑아 항목·phase 합계의 P10/P50/P90을 범위로 쓴다**(seed 고정, 가정끼리 독립으로 가정). 같은 표본 안에서 항목을 더하므로 phase 합계의 P50은 항목 P50의 합과 다르다. 모든 가정을 중앙값으로 둔 결정론 값도 따로 계산했는데, 불확실한 배율이 여럿 곱해지면 중앙값이 올라가므로 표본 P50이 이 값보다 약 1.2–1.5배 크다. P0 실행 행렬은 행의 low / base / high를 같은 분위로 보간한다(단계 × 모델 층의 행 묶음이 하나의 분위 u를 쓴다. world 수와 호출·token이 함께 움직인다).

| 항목 | 공식·가정 |
|---|---|
| 전체 학습 | FLOPs ≈ 6·N·T (TR-1A의 전체 미세조정, P4 student 전체 갱신에 쓴다) |
| frozen base 위 retrofit | 전방 2·N_eff·T + 입력 gradient backward 2·N_eff·T·bwd + 새 모듈 6·N_new·T·omega. N_eff = 본체 + f_logit x lm head. **가정:** 기반은 얼어 있어 weight gradient가 없다. bwd = 0.5 / 1.0 / 1.5, omega = 1.5 / 2 / 3, f_logit = 0.1 / 0.2 / 0.5. HOPE 기제 retrofit(NMM·CMS)에 그대로 쓴다. 기반 전체를 갱신하는 학습은 P1의 주 경로가 아니다(D-50) |
| 새 모듈 크기 | N_new = n_retro x c x d². c = 6 / 8 / 12(NMM의 qkv·out·기억 MLP + CMS 분기). n_retro = P1 2 / 4 / 6층, P2 4–8층, P5 L/4–전 층 |
| 추론 | 2·N_eff·T(+write 5%). 평가 **시간**은 FLOPs가 아니라 지연(요청 수 x 평균 지연 / 병렬 process)이 지배한다 |
| test-time write 오버헤드 | FLOPs 면에서 작다(기억 MLP의 read 2p + update 6p가 NMM 층에만 걸려 전체의 약 5%). **시간 면에서 크다**: chunk를 순차로 갱신하므로 retrofit layer 1개의 학습 시간을 일반 layer의 kappa = 1.5 / 3 / 6배로 가정한다(가설). write 1회 추가 지연 10 / 20 / 40 ms(가설) |
| r=2 deep 경로 | retrofit 블록 n_blk/L를 한 번 더 적용: n_blk = 2 / 2 / 6층. P1에서는 짧은 적응 학습(주 학습 token의 10 / 15 / 25%)만 더한다 |
| P2 depth | 배수 = 1 + (r̄-1)·(n_core/L). r̄ = 1.75 / 2 / 2.5, n_core = 4 / 6 / 8층 |
| MFU(소형 모델) | roofline식: MFU = e_gemm / (1 + t_elem/t_gemm) x sw. e_gemm = 0.70 / 0.55 / 0.40, sw = 1.0 / 0.85 / 0.65. §6.7 |
| 세션 시간(P1~P5) | 한 세션 = 정보 투입 + 질문 + Sleep(해당 arm). 투입 = (D token / chunk) x (forward + write). 질문 = nq x (질문 prefill 200 token + 답 40 token decode) / q_batch. Melete 군은 투입에 chunk마다 판정 지연과 올린 뒤의 예측 오차 forward 일부를 더하고 내리기·올리기 지연과 loop·depth 배수를 더한다. forward는 max(batch=1 지연, FLOPs / (peak x mfu_inf)) |
| Sleep 1회 | replay 학습 = D token x 반복(sleep_ep)에 retrofit 학습식 + RL 기반 단계의 rollout(D token x sleep_rl_x, 낮은 효율의 추론) + 고정 지연 |
| TR-1A run 1건 | ft-full 6·N_eff·T, ft-lora (2 + 2·bwd)·N_eff·T, ft-replay 6·N_eff·2T. T = D token x 반복(ft_ep). 한 run마다 checkpoint 적재·질문·기존 능력 probe. 전체 미세조정 메모리가 44GB를 넘으면 large |
| P0 호출 서빙(frozen LLM) | prefill 처리율 = MFU_pf x 피크 FLOPS / (2N) / attention 보정, decode 처리율(sequence 1개) = 메모리 효율 x 대역폭 / (2N 바이트) / KV 읽기 보정, 동시 sequence = min(conc, KV cache 한도). attention 보정 = 1 + L·qd·n_avg / N, KV 읽기 보정 = 1 + kvB·n_avg / (2N)(n_avg = 호출의 평균 입력 token). 시간 = 입력 / prefill + 출력 / decode + (호출 수 x 고정 지연 + 임베딩) / 병렬 process. 행 묶음마다 인스턴스를 따로 세워 과금한다(보수적) |
| 실패·재시작 배수 | 1.2 / 1.3 / 1.5 |
| 준비 시간 | 인스턴스당 0.2 / 0.35 / 0.6 시간(부팅은 과금 안 됨). 표는 작업 묶음마다 인스턴스를 따로 세므로 같은 phase의 항목을 한 인스턴스에 묶으면 실제 비용은 이보다 작다(보수적) |
| 세션 상한 | 인스턴스 1회 24 / 12 / 6시간(길수록 준비를 상각, 짧을수록 사고 손실이 작다) |

### 6.2 base 후보와 사양

공식 모델 카드·`config.json`만 확인했다(2026-11-17, 가중치 다운로드 없음). 파라미터 수는 config에서 식으로 계산했다(SmolLM2-135M은 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §10의 134,515,008과 일치). 이번 개정은 D-55의 두 후보(135M급, 1.7B급)와 P5의 둘째 기반(1.7B급 또는 4B급)만 계산했다. D-01의 다른 선택지(360M, 0.6B)는 아래 표에 사양만 남긴다.

| 후보 | 구조(config) | 파라미터 | 라이선스·언어 | retrofit 적합성 (docs/05 §6의 Titan-Llama pin 기준) |
|---|---|---|---|---|
| SmolLM2-135M | `LlamaForCausalLM`, 30층, hidden 576, FFN 1536, GQA 9/3, vocab 49,152, tied | 134.5M | Apache-2.0, 영어 중심, 2T token | 적합 1순위: Llama 블록, P1 영어 세계에 맞음, host CPU 실행 이력(ARCHIVE) |
| SmolLM2-360M | `LlamaForCausalLM`, 32층, hidden 960, FFN 2560, GQA 15/5, vocab 49,152 | 361.8M | 같은 계열 | 적합. 세계가 floor에 걸릴 때(D-01 (b)) |
| Qwen3-0.6B | `Qwen3ForCausalLM`, 28층, hidden 1024, FFN 3072, GQA 16/8, head_dim 128, vocab 151,936, QK-norm | 596M(비임베딩 0.44B) | Apache-2.0, 119개 언어(한국어 명시 없음), 36T token. base 카드 `Qwen3-0.6B-Base` 확인 | Llama 블록이 아니다(QK-norm). pin과 호환은 P1-T05 확인 필요. 한국어(D-09)와 묶인 후보 |
| Qwen3-1.7B | `Qwen3ForCausalLM`, 28층, hidden 2048, FFN 6144, GQA 16/8, vocab 151,936 | 약 1.72B | Qwen3 계열(Apache-2.0, 0.6B-Base 카드 기준) | **D-55의 1.7B급 후보의 구조 대표**다. 실제 후보는 SmolLM2-1.7B-Instruct 또는 Qwen3-1.7B이고([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §6.2, D-63) 이 문서는 Qwen3-1.7B의 구조 값으로 계산했다. 다른 1.7B급이면 층 수·vocab 차이로 값이 달라진다(OPEN-29). Llama-3.2-1B는 gated라 config를 읽지 않았다 |
| Qwen3-4B | `Qwen3ForCausalLM`, 36층, hidden 2560, FFN 9728, GQA 32/8, vocab 151,936 | 약 4.02B | Apache-2.0(2026-11-18판이 공개 config로 확인) | 경로 B(P1~P4가 1.7B급)의 P5 둘째 기반 대표. 이번에 다시 읽지 않았다 |
| Qwen3-8B | 층 36, hidden 4096, GQA 32/8(이 문서의 **가정**. 이번에 읽지 않았다) | 약 8.2B | [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §6.2의 층 (i) 후보(2026-12-02판의 이름이고 지금의 선택 층 O다) | 층 (i)(지금의 층 O)의 긴 context KV cache 계산에만 쓴다. KV 크기 약 147KB/token은 이 가정에서 나온 값이다(OPEN-31) |

출처(공식 모델 카드·`config.json`, 2026-11-17 확인): [SmolLM2-135M](https://huggingface.co/HuggingFaceTB/SmolLM2-135M), [SmolLM2-360M](https://huggingface.co/HuggingFaceTB/SmolLM2-360M), [Qwen3-0.6B](https://huggingface.co/Qwen/Qwen3-0.6B), [Qwen3-0.6B-Base](https://huggingface.co/Qwen/Qwen3-0.6B-Base), [Qwen3-1.7B](https://huggingface.co/Qwen/Qwen3-1.7B). SmolLM2-135M 카드는 base와 Instruct를 명시 라벨로 구분하지 않고 Instruct가 별도 저장소라 base로 읽었다(추정). Qwen3-1.7B의 라이선스는 이번에 카드를 읽지 않아 같은 계열의 0.6B 카드 기준이다.

**2026-11-17 새 후보 점검 (OPEN).** 공식 모델 카드·config 기준이며 retrofit 호환은 P1-T05에서만 확인된다.

| 후보 | 확인한 것 | 판단 |
|---|---|---|
| Granite-4.0-350M-Base(IBM, 2025-10-28) | dense decoder-only transformer(HF 클래스는 `GraniteMoeHybridForCausalLM`, μP식 multiplier), 28층, hidden 1024, GQA 16/4, vocab 100,352, Apache-2.0, 약 15T token, 한국어 포함 12개 언어, 32K 문맥. 출처 [huggingface.co/ibm-granite/granite-4.0-350m-base](https://huggingface.co/ibm-granite/granite-4.0-350m-base) | P1 기본을 바꿀 이유는 없다(영어 합성 세계는 SmolLM2-135M으로 충분). **P5 두 번째 모델·한국어 도메인(D-09·D-12)의 유력 후보**다. Llama 클래스가 아니라 adapter 비용이 든다 |
| Qwen3.5-0.8B-Base(Qwen, 2026-02~03) | 하이브리드: Gated DeltaNet 3 : gated attention 1(6 x [3 x (GDN→FFN) → 1 x (GatedAttn→FFN)]), 24층, hidden 1024, vocab 248,320, 비전 인코더 포함, Apache-2.0, 201개 언어. 출처 [huggingface.co/Qwen/Qwen3.5-0.8B-Base](https://huggingface.co/Qwen/Qwen3.5-0.8B-Base) | **retrofit base로는 부적합**(Llama 블록·sequence layer 교체 전제와 다름). 이미 delta-rule 재귀 상태를 가진 모델이라 "비교 대상"으로만 의미가 있다. 별도 OPEN |
| Gemma 4(웹 검색 요약 기준 2026-04) | E2B(유효 2.3B)·E4B(유효 4.5B)·12B·26B A4B·31B가 있다고 검색 요약에 나온다. 공식 model card 주소는 다른 호스트로 리디렉션돼 직접 확인하지 못했다(2차 출처) | 0.3–1B급 변종을 확인하지 못했고 소형이 2B 이상이라 이번 범위 밖 |
| SmolLM3-3B | 3B(2025-07) | D-01 범위(≤1B급)보다 크다 |

판단: **소형(≤1B) 영어 P1에는 SmolLM2-135M을 바꿀 더 나은 후보를 찾지 못했다.** Granite-4.0-350M-Base는 P5의 한국어·두 번째 모델 후보로 D-12에 올린다(§10).

### 6.3 규모 가정: 정보 투입 세션, Sleep, TR-1A, 학습

**ESTIMATE.** P0의 token 수는 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §8.3의 계획값(조각 100 token, 질문 200 token, 답 40 token)이었다. 2026-12-03: [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §8.3은 조각 길이를 관측 약 38 token, 문서 약 185 token으로 바꿨고 이 절의 값은 2026-12-02 그대로다. 아래는 HOPE(Sleep) 군과 Melete 군이 같은 정보 D를 받는 세션의 규모다. 정보 D의 분량 단계는 층 (ii)의 served W = 8,192 기준으로 `in` 2,100 token(조각 21개), `near` 7,000 token(조각 70개), `over` 2W / 4W / 8W(low / base / high, [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §3.3)다. 세션당 질문은 과제 4종 × 6문항 = 24개다.

**조사에서 나온 사실(초록·공개 페이지 수준, 이번에 본문을 읽지 않았다):** HOPE 논문의 지속학습 실험은 pretrained backbone에 CMS를 얹어 추가 학습한다. Sleep은 low-rank expert를 더해 증류하는 단계와 RL 기반 단계로 이뤄진다. 공식 구현과 가중치는 2026-12-02 검색에서 찾지 못했다(검색 요약 수준, [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §6.1). **논문의 학습 규모를 이 계획의 값으로 옮겨 쓰지 않았다.** 아래 G 열의 값은 모두 이 계획의 자리표시 어림이고 P1-T17(재현 수준 정하기)·P1-T04가 교체한다.

| 키 | 뜻 | 낙관 / 중앙 / 비관 | 근거 수준 | 근거와 메모 |
|---|---|---|---|---|
| `chunk` | test-time write 1회가 처리하는 token 수(chunk) | 512 / 256 / 128 | G | Titans·HOPE 계열의 chunk 단위 순차 갱신을 가정. 값은 구현이 정한다(P1-T08) |
| `q_batch` | 한 세션의 질문을 겹쳐 처리하는 유효 배치 | 12 / 4 / 1 | G | 질문은 commit된 snapshot에서 request-local로 답하므로(docs/09 P1-T08) 겹칠 수 있다고 가정. 비관은 1(순차) |
| `mel_ctl_ms` | context switch v0의 chunk당 CPU 측 고정 지연(ms) | 3 / 8 / 25 | G | 정합도 계산·key 조회·trace 기록(가정) |
| `mel_judge_fwd` | 올린 뒤의 예측 오차 신호를 위한 추가 forward 비율(chunk당) | 0.1 / 0.3 / 1.0 | G | docs/09 P1-T20의 두 신호 가운데 하나(가정) |
| `mel_depth_x` | system 1/2 v0의 경우별 loop·depth 평균 배수(질문 구간) | 1.05 / 1.25 / 1.6 | G | r in {1,2}, 동화가 가장 적고 형성이 가장 많다(docs/09 P1-T21). 비율은 가정 |
| `swaps` | 세션당 schema 내리기·올리기 횟수 | 1 / 4 / 12 | G | P1은 상주 용량을 작게 잡아 일부러 내리고 올린다(docs/09 P1-T19). 횟수는 가정 |
| `swap_s` | 내리기·올리기 1회 지연(s) | 0.02 / 0.1 / 0.5 | G | low-rank 변화량 수 MB~수십 MB를 DRAM·디스크에서 적재(가정) |
| `sleep_ep` | Sleep 1회의 replay 반복(정보 D 위의 epoch) | 2 / 5 / 15 | G | HOPE·Sleep 논문의 학습 규모를 옮겨 쓰지 않았다. 이 계획의 자리표시 어림 |
| `sleep_rl_x` | Sleep의 RL 기반 단계의 rollout token(D token 대비 배수) | 0.0 / 1.0 / 4.0 | G | Sleep 논문이 RL 기반 단계를 둔다는 초록 수준의 정리만 있다. 낙관 0은 P1이 그 단계를 옮기지 않는 경우 |
| `sleep_fix_s` | Sleep 1회의 고정 지연(s) | 2 / 5 / 15 | G | optimizer 초기화·state version 기록(가정) |
| `n_ckpt` | HOPE 기제 retrofit을 따로 학습하는 checkpoint 묶음 수 | 4 / 6 / 8 | G | hope·mel-full·mel-nostore·mel-noswitch·mel-alwayswrite·mel-fixdepth(중앙 6). `-nosleep`은 같은 checkpoint의 Sleep 전 state, `mel-untrained`는 학습하지 않는다 |
| `p1_tok` | HOPE 기제 retrofit 학습 run당 token | 4천만 / 1.5억 / 6억 | G | 근거 없는 어림. HOPE 논문의 학습 규모를 옮겨 쓰지 않았다(초록 수준 확인). 이 값이 P1 비용의 가장 큰 가정이다 |
| `p1_nret` | NMM·CMS를 얹는 layer 수 | 2 / 4 / 6 | G | docs/09 P1: 일부 layer의 NMM, CMS level 1~2개. 2026-11-17판은 2층이었다 |
| `dev_seeds` | dev 평가의 seed 수 | 1 / 2 / 3 | G | 봉인 값은 아니다(D-05) |
| `tiers_used` | P2 이후 readout에서 쓰는 분량 단계 수 | 2 / 2 / 3 | G | near와 over를 기본으로 두고 비관은 세 단계 전부(docs/18 §3.3) |
| `tf_rerun` | 같은 기반 Transformer 군을 새 cohort로 다시 돌리는 비율(P0의 층 (ii) dev·sealed 행 대비) | 0.5 / 1.0 / 1.0 | G | 봉인 cohort는 재사용하지 않는다(docs/09 P1-T15). 2026-11-18판의 NP arm 재실행 비율과 같은 폭 |
| `a_frac` | TR-1A에 쓰는 world 비율(TR-1B의 world 수 대비) | 0.25 / 0.5 / 1.0 | G | P1은 TR-1A를 얇게 한다(D-52 추천안) |
| `a_seeds` | TR-1A 추가 학습의 seed 수 | 1 / 2 / 3 | G |  |
| `ft_ep` | TR-1A 추가 학습의 정보 D 반복(epoch) | 3 / 5 / 10 | G | 가정 |
| `ft_load_s` | TR-1A 한 run의 checkpoint 적재·optimizer 초기화(s, 135M 기준. 파라미터 수의 0.6제곱에 비례) | 2 / 4 / 10 | G | 가정 |
| `a_probe` | TR-1A 한 run의 기존 능력(간섭) probe 질문 수 | 50 / 100 / 200 | G | 가정 |
| `bs_worlds` | B Schema B1·B2 탐색의 world 수 | 20 / 40 / 80 | G | docs/09 P1-T25(탐색, 등급 2 이하) |
| `et_tool_frac` | P1의 ET-0 도구 시험 run이 2026-11-18판 suite S-B dev 묶음(R07)에서 차지하는 비율 | 0.05 / 0.1 / 0.25 | G | 「세 군으로 한 번 돌려 본다」(docs/09 P1-T26) |
| `spike_x` | T04 microbenchmark가 두 기반 후보를 재면서 늘어나는 시간 배수 | 1.2 / 1.4 / 1.8 | G | 2026-11-17판은 후보가 하나였다 |
| `spike17_h` | 1.7B급이 P1 기반이면 T05·T17 spike에 더 드는 클라우드 시간(h) | 4 / 8 / 16 | G | 노트북 12GB로는 1.7B의 retrofit 학습 spike가 안 된다(§6.8의 메모리 표) |
| `dev_over` | P2~P5 readout에서 dev 반복·난이도 조정이 봉인 readout 대비 차지하는 비율 | 0.15 / 0.25 / 0.5 | G | P1은 dev를 따로 계산했다(dev_rep). P2 이후는 비율로 둔다 |
| `p4_full_frac` | P4 Sleep v1 recipe 가운데 student 전체 갱신 비율 | 0.0 / 0.5 / 1.0 | G | 나머지는 frozen 기반 위의 low-rank·느린 level 갱신(retrofit식) |
| `p4_sessions` | P4 세션 간 유지 평가의 세션 수 | 3 / 5 / 10 | G | 정보 투입 token과 내리기·올리기가 세션 수에 비례 |
| `et_sleep_x` | ET run에서 Sleep을 checkpoint마다 도는 데 드는 시간 배수 | 1.05 / 1.15 / 1.4 | G | docs/09 P6: Melete의 Sleep이 stream 위에서 돈다 |

근거 수준: **G** = 근거 없는 어림(실측 대상). 2026-11-17·11-18판의 가정(분위 함수의 `e_gemm`, `sw`, `kappa`, `t_call_ms`, `t_write_ms`, `procs`, 서빙의 `pf_mfu`, `dec_eff`, `conc`, `t_ov`, `par_ov`, host 처리량, ET run의 `t_write`·`probe_out`·`par_et`·`depth_x`, P2~P5의 token·run 수)은 그대로 쓰며 값은 [compute-assumptions.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/compute-assumptions.tsv)(근거 수준 E)와 §6.1·§6.4에 있다. 모든 가정의 전체 표는 같은 TSV에 있다.

### 6.4 P0(시험대): 실행 행렬의 token·시간·비용

#### 2026-12-03 기본 계획 (층 S와 층 R)

**ESTIMATE / NOT RUN.** P0의 기본 계획은 클라우드 비용이 0이다. 층 S(같은 기반, host와 노트북)와 층 R(구독 agent 제품 둘)의 호출, token, 시간, 구독 한도를 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §8.2, §8.4, §14.2에서 옮겼다. 규모는 「작게」(dev 세계 10, sealed 세계 40, 층 R readout은 세계 4)이고 행 단위의 값은 [p0-exec-matrix-v2.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/p0-exec-matrix-v2.tsv)(P0-R902 ~ R1461)에 있다. 이 값은 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md)가 소유한다.

| 묶음 | 위치 | 호출 수 | 논리 입력 token | 출력 token | 시간(h) |
|---|---|---|---|---|---|
| 기반 선택 spike | host, 노트북 | 5,146 | 5.96M | 0.23M | 2.4 |
| 층 S gate (UJ0 ① ~ ⑦) | host | 5,258 | 2.67M | 0.16M | 3.8 |
| 층 S dev pilot (세계 10) | 노트북 | 79,274 | 72.80M | 2.74M | 22 |
| 층 S sealed readout (세계 40) | 노트북 | 145,108 | 96.68M | 4.94M | 38 |
| 층 S 반복 잡음 | host, 노트북 | 252 | 0.25M | 10.1K | 0.16 |
| 층 S 쪽 합계(기반 선택 spike 포함) | | 235,038 | 178.36M | 8.08M | 66 |
| 제품 spike | 구독(host에서 호출) | 17 | 0.81M | 6.7K | 0.28 |
| 층 R gate 묶음 | 구독(host에서 호출) | 296 | 7.16M | 46.5K | 1.2 |
| 층 R 규모 S readout (세계 4) | 구독(host에서 호출) | 6,832 | 167.81M | 1.08M | 29 |
| 층 R 반복 잡음 | 구독(host에서 호출) | 944 | 20.61M | 0.15M | 3.8 |
| 층 R 쪽 합계(두 제품 합) | | 8,089 | 196.38M | 1.28M | 34 |

합계 줄의 시간은 장치가 다른 줄의 직렬 합이라 벽시계가 아니다. 층 R의 한도 소비(%p)는 논리 입력 token(백만 단위)에 환산 계수 κ를 곱해 구한다. κ는 계정의 플랜과 제품의 집계 방식에 달린 값이라 이 문서에 적지 않고 제품 확인 실험(P0-T42)에서 잰다. 구독 한도가 token을 어떻게 세는지는 공개돼 있지 않다(OPEN-33).

| 제품 | 세션(또는 프로세스) 수 | 호출 수 | 논리 입력 token | 시간(h) |
|---|---|---|---|---|
| Claude Code | 142 | 4,045 | 61.85M | 12 |
| Codex CLI | 141 | 4,044 | 134.53M | 22 |

`agent` arm이 논리 입력 token의 대부분이다(Codex CLI 약 66%, Claude Code 약 83%). 하루 10%p는 사용자의 다른 작업을 보호하려는 제안값이고 D-81이 정한다([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §14.4).

host의 종료 gate와 노트북의 시간은 아래와 같다. 처리량은 근거 없는 어림이고 노트북은 이번에 접속하지 않았다(ARCHIVE). P0-T25가 실측한다(OPEN-34).

| 항목 | 낙관 | 중간 | 비관 |
|---|---|---|---|
| 층 S gate 1회, 핵심 arm(135M과 360M 합, h) | 2.5 | 3.8 | 7.6 |
| 층 S gate 1회, 핵심 arm과 `agent`(`agent`가 열릴 때, h) | 5.0 | 7.5 | 15.0 |

노트북의 층 S dev 1회(135M과 360M)는 약 22시간이고 dev는 3 ~ 5회 반복하면 약 65 ~ 109시간이다. sealed 1회는 135M이 약 38시간이고 360M을 열면 약 39시간이 더해진다. `agent`가 열리면 sealed에서 135M이 약 54시간, 360M이 약 57시간 더해진다.

**조각 길이 가정이 바뀌었다.** 2026-12-02판은 조각 하나의 평균 길이를 100 token으로 뒀다. 기본 계획은 관측 조각 약 38 token, 문서 약 185 token(렌더링별 식 어림)으로 센다. 조각 수에 호출 수가 비례하는 arm의 값이 이 때문에 달라진다. 아래 「선택 층 O의 계산」은 평균 100 token 가정의 값이다.

#### 선택 층 O의 계산(2026-12-02)

아래는 8B 공개 모델을 빌린 GPU에서 도는 층 (i)(이번 판의 층 O)과 층 (ii) 1.7B급을 센 2026-12-02판의 계산이다. 층 (ii)의 135M급 노트북 행도 그 판의 행렬(P0-R17 ~ R901)로 센 값이라 위 기본 계획의 값과 다르다. 층 O를 열 때만 쓴다.

**ESTIMATE / NOT RUN.** P0는 gradient 학습이 0회이고 frozen 공개 가중치 LLM으로 TR-1B를 돈다([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md)). 비용은 학습 FLOPs가 아니라 **호출 수와 서빙 처리량**이 정한다. 입력은 [p0-exec-matrix.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/p0-exec-matrix.tsv)의 885행(P0-R17~R901)이다. 행의 low / base / high를 이 문서의 P10 / P50 / P90에 대응시켜 같은 분위 함수(§6.1)로 표본을 뽑았다. e2e 시간은 정보 투입 구간과 과제 구간을 따로 재지만(가정(D-53 추천안)) 이 표에서는 합으로 센다. dev pilot은 난이도·prompt 조정 때문에 반복하므로 전체 규모 실행의 환산 횟수(`dev_rep`, 1.5 / 2.5 / 4, 근거 G)를 곱했다.

| 단계 | 모델 층 | 위치 | 행 수 | 호출 low / base / high | 입력 token (base) | 출력 token (base) |
|---|---|---|---|---|---|---|
| TR-1B 종료 gate | (i) 8B급 | host | 90 | 1,388 / 1,388 / 2,787 | 1.27M | 0.07M |
| TR-1B 종료 gate | (ii) 135M급 | host | 90 | 1,146 / 1,146 / 2,303 | 0.58M | 0.04M |
| TR-1B 종료 gate | (ii) 1.7B급 | host | 90 | 1,388 / 1,388 / 2,787 | 1.27M | 0.07M |
| TR-1B dev pilot | (i) 8B급 | runcrate | 165 | 100,347 / 312,524 / 1,072,708 | 198.70M | 17.70M |
| TR-1B dev pilot | (ii) 135M급 | 노트북 | 90 | 13,927 / 39,494 / 125,548 | 20.76M | 1.25M |
| TR-1B dev pilot | (ii) 1.7B급 | runcrate | 90 | 18,507 / 48,974 / 145,788 | 47.63M | 2.41M |
| TR-1B sealed readout | (i) 8B급 | runcrate | 90 | 180,708 / 546,736 / 1,835,312 | 396.02M | 22.83M |
| TR-1B sealed readout | (ii) 135M급 | 노트북 | 90 | 55,708 / 157,976 / 502,192 | 83.05M | 4.99M |
| TR-1B sealed readout | (ii) 1.7B급 | runcrate | 90 | 74,028 / 195,896 / 583,152 | 190.53M | 9.65M |

합계(base): 호출 약 1.31M, 입력 약 0.94B token, 출력 약 59M token([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §8.2와 같다). runcrate 행(층 (i)과 층 (ii) 1.7B급의 dev·sealed)은 호출 약 1.10M건이다.

**서빙 가정(2026-11-18판과 같다).** 아래 처리량은 48GB급 1장(RTX 6000 Ada 사양), HF eager bf16 서빙이다(P10 / P50 / P90 중 좋은 쪽부터). 긴 context의 attention 비용과 KV cache 한도는 이번에 식으로 더했다.

| 모델 | 가중치(bf16) | prefill token/s | decode token/s (sequence 1개) | decode token/s (동시 진행 반영) |
|---|---|---|---|---|
| 8B급 bf16 | 16.4 GB | 9.96K / 7.38K / 4.44K | 38.0 / 29.1 / 17.5 | 474 / 210 / 77 |
| 1.7B급 bf16 | 3.4 GB | 48K / 35.6K / 21.4K | 183.4 / 140.6 / 84.3 | 2.29K / 1.01K / 372 |
| 3.3B급 bf16(GPT-1900 D34) | 6.6 GB | 24.8K / 18.4K / 11.1K | 94.8 / 72.7 / 43.5 | 1.18K / 523 / 192 |
| 7.24B급 bf16(TypewriterLM) | 14.5 GB | 11.3K / 8.35K / 5.03K | 43.1 / 33.0 / 19.8 | 537 / 238 / 87 |
| 13B급 bf16(Talkie) | 26.0 GB | 6.28K / 4.65K / 2.8K | 24.0 / 18.4 / 11.0 | 299 / 132 / 49 |

**KV cache 한도(이번 개정).** 8B급은 token당 KV가 약 147KB(가정)라 입력 약 28K token의 호출(`ctx-full`의 `near`)은 sequence 1개가 약 4GB를 쓴다. 48GB 카드에서 가중치 16.4GB와 여유를 빼면 동시 sequence는 약 6개로 줄어 2026-11-18판의 conc 3 / 8 / 16 가정을 깎는다. 135M급 노트북(12GB)은 KV가 token당 약 23KB라 제약이 작다.

**P0 시간과 비용 (P10 / P50 / P90).** host와 노트북은 벽시계 시간이고 비용에 넣지 않았다.

| 묶음 | 위치 | 시간 h | 비용 USD |
|---|---|---|---|
| host: 종료 gate 1회(UJ0 전체, 세 모델 층) | host | 17.2 / 28.6 / 54.4 | 0 |
| 노트북: 층 (ii) 135M급의 dev(반복 포함)와 sealed | 노트북 | 1.10 / 3.54 / 10.4 | 0 |
| runcrate: dev pilot(층 (i) 8B급과 층 (ii) 1.7B급, 반복 포함) | runcrate | 39.7 / 164 / 797 | 49 / 202 / 980 |
| runcrate: sealed readout(층 (i) 8B급과 층 (ii) 1.7B급) | runcrate | 35.2 / 115 / 437 | 43 / 142 / 538 |
| runcrate 합계(dev + sealed) | runcrate | 113 / 347 / 1,116 | 139 / 427 / 1,372 |

합계 행은 같은 표본 안에서 dev와 sealed를 더한 값의 분위다. dev에만 걸리는 반복 배수(`dev_rep`) 같은 가정 때문에 두 값이 함께 움직이지 않아, 두 행의 분위를 따로 더한 값(P50이면 344)과 다르다.

**host 종료 gate의 벽시계(1회, 세 모델 층 직렬).** 이전 판이 가리킨 「docs/18 §10.5」는 지금 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §8.4다. 그곳의 값(base·중간 약 18.6시간)은 TSV의 token 합을 처리량 가정으로 나눈 결정론 값이고, 아래는 같은 가정에 호출 고정 지연과 표본 분포를 더한 것이다. 「모든 가정이 중앙값」 열은 결정론에 가깝다.

| 모델 층 | 가정 묶음 | 시간 h (P10 / P50 / P90) | 모든 가정이 중앙값일 때 h |
|---|---|---|---|
| i-8b | docs/18 §8.4 처리량 가정 + 호출 고정 지연 | 6.74 / 12.3 / 29.3 | 9.63 |
| i-8b | 위 + 긴 context의 attention 보정 | 6.89 / 12.6 / 30.4 | 9.88 |
| ii-135m | docs/18 §8.4 처리량 가정 + 호출 고정 지연 | 0.41 / 0.84 / 1.97 | 0.55 |
| ii-135m | 위 + 긴 context의 attention 보정 | 0.42 / 0.87 / 2.09 | 0.58 |
| ii-1.7b | docs/18 §8.4 처리량 가정 + 호출 고정 지연 | 5.86 / 11.8 / 30.0 | 8.59 |
| ii-1.7b | 위 + 긴 context의 attention 보정 | 5.98 / 12.0 / 30.9 | 8.77 |
| 합계(세 층 직렬) | docs/18 §8.4 처리량 가정 + 호출 고정 지연 | 16.8 / 28.0 / 52.5 | 18.8 |
| 합계(세 층 직렬) | 위 + 긴 context의 attention 보정 | 17.2 / 28.6 / 54.4 | 19.2 |

읽는 법. (1) 표본 P50이 「모든 가정이 중앙값」보다 큰 것은 §6.1에서 설명한 분포의 꼬리 때문이다. (2) 층 (i) 8B급과 층 (ii) 1.7B급이 거의 같은 시간을 쓴다(각 약 12시간). 두 층의 행은 호출 수와 token이 같고, 8B 4-bit GGUF는 입력 60 / 출력 5 token/s, 1.7B급 HF는 입력 150 / 출력 3 token/s로 처리한다고 가정했기 때문이다(모두 근거 없는 어림). 135M급은 약 1시간이다. (3) arm별로는 `agent`와 `np0`가 대부분이다(아래 표). (4) 이 시간은 **하룻밤을 넘을 수 있다**(P50 약 28.6시간). [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §8.4의 말대로 P0-T25 실측으로 base 규모가 크게 넘으면 gate의 world 크기와 질문 수를 줄이되 단계·핵심 arm·분량 단계·과제 종류는 줄이지 않는다. 회귀 gate가 phase마다 반복되므로 D-73을 둔다(§10-1).

**arm별(P50의 합이라 위 합계와 같지 않다).** 단계·모델 층별 값은 [compute-p0-by-arm.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/compute-p0-by-arm.tsv)에 있다.

| arm | host gate 벽시계 h(세 층 합) | runcrate dev+sealed USD | runcrate 벽시계 h(반복 포함) |
|---|---|---|---|
| `np0` | 8.77 | 101 | 52.5 |
| `agent` | 12.3 | 67 | 34.6 |
| `insight` | 0.00 | 51 | 27.3 |
| `concept` | 0.00 | 40 | 21.0 |
| `ctx-compact` | 1.96 | 22 | 11.2 |
| `ctx-full` | 1.38 | 15 | 7.83 |
| `ctx-trunc` | 0.00 | 9.5 | 4.95 |
| `np1` | 0.00 | 7.9 | 4.19 |
| `np2` | 0.00 | 3.9 | 2.03 |
| `rag` | 0.64 | 2.7 | 1.40 |
| `base` | 0.37 | 1.8 | 0.93 |

**민감도: 서빙 방식과 모델 크기, 절삭이 레버다 (runcrate 합계).** 행 전체는 [compute-p0-sensitivity.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/compute-p0-sensitivity.tsv)에 있다.

| 변형 | 과금 시간 h | 비용 USD |
|---|---|---|
| 기본 가정: HF eager, 동시 sequence 3/8/16(KV cache 한도 적용) | 113 / 347 / 1,116 | 139 / 427 / 1,372 |
| 서버형 continuous batching: 동시 sequence x4, 호출 지연 x0.5 | 61.4 / 178 / 471 | 76 / 219 / 579 |
| 순차에 가까운 harness: 동시 sequence x0.5 | 167 / 554 / 1,805 | 206 / 681 / 2,220 |
| 서버형 + prefix 캐시(`ctx-full`·`agent` 행의 입력 token을 30%로) | 48.9 / 148 / 416 | 60 / 182 / 512 |
| 층 (i)을 4B급으로 낮춤(8B 행의 모델 크기만 반으로, 호출·token 수는 그대로) | 70.3 / 206 / 624 | 86 / 253 / 767 |
| 층 (ii)에서 1.7B급 sealed를 뺌(D-55 이후, 절삭 순서 2) | 100 / 329 / 1,100 | 124 / 405 / 1,353 |
| 선택 arm 5개(`np1`, `np2`, `insight`, `concept`, `ctx-trunc`)의 runcrate 비용(dev pilot의 층 (i) 묶음에만 있다) | - | 24 / 117 / 624 |
| dev pilot 반복 배수를 1로 고정했을 때의 runcrate 합계 | 75.1 / 230 / 641 | 92 / 284 / 788 |
| dev pilot 반복 배수를 4로 고정했을 때의 runcrate 합계 | 149 / 454 / 1,467 | 183 / 559 / 1,805 |

읽는 법. (1) 기본 가정은 HF eager 서빙이고 동시 sequence가 적다. 서버형으로 바꾸면 비용이 약 절반이 되지만 동시 sequence x4·호출 지연 x0.5는 측정이 아닌 가정이며, 서버형 실행이 「같은 CLI·session 프로토콜·runtime 경로」와 동등함을 먼저 보여야 한다(OPEN-11, OPEN-20). (2) prefix 캐시는 `ctx-full`과 `agent`의 질문 사이에서 D의 처리를 재사용하는 효과다. [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §8.6이 말한 대로 이 표의 기본 가정은 캐시를 넣지 않아 그 점에서 보수적이다. (3) 층 (ii)에서 P1이 쓰지 않는 모델의 sealed를 빼는 절삭([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §9.4의 순서 2)은 135M급이면 노트북 시간만 줄고(USD 변화 없음) 1.7B급이면 약 USD 22 줄어든다(P50). (4) 모델·서빙을 바꾸는 결정은 D-46이다.

**P0-T25 runcrate 실측(선택, 승인 시 1~2 인스턴스).** 과금 2.12 / 3.75 / 6.42시간, USD 2.6 / 4.6 / 7.9(P10 / P50 / P90). P0 비용에는 넣지 않았다. P1-T04 microbenchmark(§6.5)와 같은 인스턴스에서 이어서 하면 준비 비용을 한 번 줄일 수 있다(D-76).

### 6.5 P1: HOPE(Sleep) 군과 Melete 군의 계산 (기반 135M급 대 1.7B급, D-55)

#### 2026-12-03 기본 계획 (노트북과 host)

**ESTIMATE / NOT RUN.** P1의 기본 계획은 노트북 GPU 12GB와 host CPU만 쓰고 클라우드 비용이 0이다. 아래는 [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md) §10의 값을 옮긴 것이고 그 문서가 소유한다. 금액은 쓰지 않는다.

**전제(새 레시피, PROPOSAL).** 바깥 loop가 배우는 「쓰는 법」(빠른 가지 A의 초기값과 층별 step 크기, OL-1) 하나를 학습하고 seed마다 checkpoint 하나를 HOPE(Sleep) 군과 Melete 군의 모든 학습 arm이 함께 쓴다. Sleep은 증류만 넣는다(RL 기반 단계와 Dreaming이 없다). system 1/2 v0는 깊이를 줄이지 않으므로 r = 2 적응 학습이 없다(D-84 (a), [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md) §3.6). OL-1은 seed당 0.5억 / 1.5억 / 5억 token이다([21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md) §4.1). Transformer 군에는 같은 노출을 받은 적응 arm 둘(`ctx-full-adapt`, `rag-adapt`)을 두고 같은 학습 세계, 같은 token 예산으로 rank 6 LoRA를 학습한다([21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md) §4.10). 이 값은 학습한 군과 같은 노출을 주려는 비교의 설계다.

| 항목 | 낮게 | 기준 | 높게 |
|---|---|---|---|
| 기제 spike(RUN-1, RUN-2, 노트북 시간 h) | 27 | 49 | 98 |
| OL-1 소규모(RUN-3, h) | 0.4 | 3.7 | 13.9 |
| OL-1 본 학습 seed 셋(RUN-5, h) | 1.3 | 33.5 | 112 |
| 적응 arm 학습(RUN-13, h) | 2.6 | 13.1 | 43.5 |
| dev pilot(RUN-6, RUN-7, h) | 5.2 | 18.9 | 147 |
| sealed 학습 군(RUN-8, RUN-15, h) | 25 | 96 | 812 |
| 학습하지 않은 Transformer arm(RUN-9, h) | 2 | 6 | 20 |
| 적응 arm 평가(RUN-14, h) | 5.0 | 15.1 | 50.4 |
| TR-1A(RUN-10, h) | 5.4 | 16.6 | 87.2 |
| B1·B2(RUN-11, h) | 0.7 | 2.5 | 7 |
| 노트북 합(h) | 75 | 254 | 1,390 |
| 노트북 합(over4를 더할 때, h) | 104 | 358 | 2,130 |
| host: 중간 점검(RUN-4, h) | 1.3 | 2.0 | 4.3 |
| host: 종료 gate(RUN-12, h) | 5.5 | 8.4 | 17.7 |
| host 합(h) | 6.8 | 10.4 | 22.0 |

「높게」 열은 모든 가정을 나쁜 쪽으로 겹친 값이다. 가장 큰 몫은 sealed 학습 군의 평가(기준 약 96시간)와 OL-1 본 학습(기준 약 33.5시간)이다. 평가가 늘어난 것은 단계식 검증의 계산과 세션 14종 × seed 3 × 렌더링 2의 세션 수(sealed 학습 군 6,720개), 개입과 바닥의 질문 배수, 부가 stream, 같은 노출을 받은 적응 arm의 학습과 평가 때문이다. OL-1 본 학습의 약 33.5시간은 모듈 학습의 어림에 2차 미분 처리량을 3배 느리게 보정한 값이고 상한이 아니다(1차 근사면 약 9.7시간). 이 처리량과 메모리의 실측은 SPK-1 (ii)가 한다(OPEN-37). host는 중간 점검과 종료 gate의 두 몫이다. 종료 gate는 UJ0 층 S 몫([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §8.4의 값)과 UJ1 몫과 재현 절차 확인의 합이고, `agent`를 열면 host 합이 약 9.3 / 14.1 / 29.4시간이 된다. 가장 민감한 가정은 forward 한 번의 고정 비용, 동시 process 수, 조각 길이, 노트북의 유효 처리량, 학습 token 수, OL-1 2차 미분의 실제 처리량이고 P1-T04와 SPK-1 (ii)가 잰다(OPEN-34, OPEN-37).

**메모리 적합성(12GB, [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md) §10.2).**

| 작업 | 135M | 360M | 판단 |
|---|---|---|---|
| OL-1, 2차 미분, 에피소드 1K token | 약 2.5GB. 펼친 2차 역전파면 11GB 근처일 수 있다 | 약 4.0GB. 같은 주의 | 모른다. 2.5GB는 모듈 학습의 값이다. SPK-1 (ii)에서 재고, 넘으면 1차 근사, 짧은 에피소드, gradient checkpointing, 안쪽 step 수 줄이기 순으로 줄인다(RSK-16) |
| Sleep 증류(LoRA꼴 학습, 2K token) | 약 3.0GB | 약 4.5GB | 들어간다 |
| TR-1A `ft-full`(4K token) | 6.5GB(checkpointing 4.1GB) | 12.6GB(checkpointing 8.3GB) | 360M은 checkpointing이 필요하다 |
| TR-1A `ft-lora`(4K token) | 4.4GB | 7.0GB | 들어간다 |
| 적응 arm 학습(rank 6 LoRA, 긴 context 4K ~ 8K token) | 4K에서 약 4.4GB, 8K면 약 2배(근거 없는 어림) | 4K에서 약 7.0GB, 8K면 checkpointing이 필요할 수 있다 | P1-T04에서 잰다 |

**클라우드가 필요한 경우([21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md) §10.3).** 기반을 1.7B급으로 올릴 때(D-55 (c), 모듈 학습이 2K token에서 12GB 근처이고 전체 미세조정은 불가), 노트북 점유가 승인한 시간 상한을 넘을 때(D-04, D-82), 360M에서 2차 미분과 8K sequence와 k = 4(18.3GB)를 쓸 때다. 이 계획의 OL-1 에피소드는 약 1K token이라 마지막 조건에 해당하지 않는다. 다만 OL-1의 2차 미분 메모리는 실측 전이다(OPEN-37). 그때의 금액은 아래 2026-12-02의 계산을 새 레시피로 다시 세어야 한다(OPEN-35).

#### 클라우드 경로와 2026-12-02의 레시피 가정

아래는 2026-12-02판의 계산이다. 이 값은 checkpoint 묶음 6개(`hope`, `mel-full`, `mel-nostore`, `mel-noswitch`, `mel-alwayswrite`, `mel-fixdepth`)를 seed마다 학습하고, Sleep에 RL 기반 단계를 세고, `mel-full`의 r = 2 적응 학습을 센 값이다. 새 레시피는 seed마다 checkpoint 하나이고 Sleep은 증류만 넣으며 r = 2 적응 학습이 없다. 그래서 아래 값은 새 레시피의 클라우드 환산이 아니고, 표의 「노트북 대안 약 87.4시간」도 같은 전제의 값이다. 클라우드로 돌려야 할 때는 다시 계산해야 한다(OPEN-35).

**ESTIMATE / NOT RUN.** P1의 항목은 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §5 P1의 작업 묶음을 따른다. 기반 크기(D-55)는 정해지지 않았으므로 두 값을 나란히 계산했다. 항목은 모두 48GB급 1장 VM의 가격으로 센다(135M급은 노트북 대안의 시간을 따로 적는다). 같은 항목의 「묶음」 여부는 §6.10이다.

| 계산 항목 | 무엇을 센 것 |
|---|---|
| T09 HOPE 기제 retrofit 학습 | checkpoint 묶음(중앙 6: `hope`, `mel-full`, `mel-nostore`, `mel-noswitch`, `mel-alwayswrite`, `mel-fixdepth`) × seed(3 / 5 / 10) × run당 token(4천만 / 1.5억 / 6억). 새 모듈은 n_retro 2 / 4 / 6층. `-nosleep`은 같은 checkpoint의 Sleep 전 state, `mel-untrained`는 학습하지 않는다 |
| T21 deep(r=2) 적응 | `mel-full` × seed의 짧은 적응 학습(주 학습 token의 10 / 15 / 25%) |
| T18 Sleep v0 | Sleep 1회(replay 학습 + RL 기반 단계 + 고정 지연)는 Sleep이 있는 arm의 세션마다 들어가므로 아래 dev 평가·sealed readout의 항목에 포함했다. Sleep 절차를 개발하는 동안 도는 별도 run은 dev 반복(`dev_rep`)에 들어 있다(가정) |
| T12·T23 dev 평가 | 9 arm(`hope`, `hope-nosleep`, `mel-full`, 절제 6) × dev seed(1 / 2 / 3) × dev world(10 / 20 / 40) × 분량 3단계의 세션 × dev 반복(§6.4의 `dev_rep`) |
| T15 sealed readout | 같은 9 arm × seed(3 / 5 / 10) × sealed world(40 / 80 / 160) × 분량 3단계의 세션. 한 세션 = 정보 투입 + Sleep(해당 arm) + 질문 24개 |
| T23 Transformer 군 재실행 | 같은 기반의 Transformer 방식 arm을 새 cohort로 다시 돌린다: P0의 층 (ii) dev·sealed 행의 계산에 재실행 비율(0.5 / 1 / 1)을 곱했다. 135M급 기반에서 `agent` 행은 해당 없음(가정)이라 비용이 없고 1.7B급 기반에서는 있다 |
| T24 TR-1A | `ft-full`, `ft-lora`, `ft-replay`의 추가 학습 run: 방법 3 × world(TR-1B world의 0.25 / 0.5 / 1) × 분량 3단계 × seed(1 / 2 / 3) × D 반복(3 / 5 / 10). dev와 sealed. `hope`·`mel-full`은 TR-1B 세션이 맡는다. 가정(D-52 추천안 (a)) |
| T25 B Schema B1·B2 | `hope`와 `mel-full` × 관련·무관 이력 × B1·B2 × world(20 / 40 / 80), 분량 `near` |
| T26 ET-0 도구 | 2026-11-18판 suite S-B dev 묶음(R07)의 5 / 10 / 25%를 그 기반 크기로 다시 계산(이월 설계, 탐색) |
| T04 microbenchmark·spike | 후보 둘을 같은 격자로 재므로 시간 x1.2 / 1.4 / 1.8(2026-11-17판은 후보 하나). 1.7B급이 기반이면 노트북 12GB로 학습 spike를 할 수 없어 클라우드 4 / 8 / 16시간이 더 든다 |

**P1 항목별 비용 (USD, P10 / P50 / P90).** 합계는 아래 표다. 항목별 시간·위치는 [compute-phase-items.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/compute-phase-items.tsv)에 있다.

| 항목 | 기반 135M급 | 기반 1.7B급 | P50 비 (1.7B 대 135M) | 학습 메모리 GB 135M급 | 학습 메모리 GB 1.7B급 |
|---|---|---|---|---|---|
| P1-T04 microbenchmark: 기반 후보 둘의 forward·write·학습 step(클라우드 2종, 승인 시) | 6.8 / 10 / 16 | 6.8 / 10 / 16 | 1.0 | 5.20 | 17.4 |
| P1-T05·T17 spike의 클라우드분(1.7B급이 기반일 때만: 노트북 12GB로는 학습 spike가 안 된다) | 0.00 / 0.00 / 0.00 | 7.8 / 15 / 31 | - | - | - |
| P1-T09 HOPE 기제 retrofit 학습(checkpoint 묶음 x seed) | 5.8 / 23 / 100 | 36 / 162 / 726 | 7.1 | 8.64 | 29.8 |
| P1-T21 system 1/2 v0의 deep(r=2) 짧은 적응 학습(mel-full x seed) | 0.56 / 1.3 / 4.0 | 1.6 / 5.7 / 23 | 4.5 | 9.50 | 32.9 |
| P1-T12·T23 dev 평가: HOPE(Sleep) 군과 Melete 군 9 arm(반복 포함) | 1.4 / 4.3 / 17 | 3.1 / 11 / 41 | 2.5 | - | - |
| P1-T15 sealed readout: 9 arm x seed x world x 분량 3단계 | 5.4 / 20 / 73 | 15 / 53 / 189 | 2.6 | - | - |
| P1-T23 같은 기반 Transformer 군을 새 cohort로 다시 돌림(P0의 층 (ii) 행 기준) | 1.4 / 4.2 / 14 | 7.4 / 22 / 63 | 5.4 | - | - |
| P1-T24 TR-1A: ft-full·ft-lora·ft-replay의 dev와 sealed | 2.8 / 8.1 / 29 | 10 / 34 / 111 | 4.2 | 13.3 | 61.0 |
| P1-T25 B Schema B1·B2 탐색(hope와 mel-full, 관련·무관 이력) | 0.52 / 0.97 / 2.0 | 0.85 / 1.6 / 3.6 | 1.6 | - | - |
| P1-T26 ET-0 도구 시험 run(탐색, 2026-11-18판 suite S-B dev 묶음의 일부) | 0.44 / 0.84 / 1.7 | 0.81 / 1.9 / 5.5 | 2.2 | - | - |

Melete 군의 schema store는 context별 low-rank 변화량 단위이고 세션당 내리기·올리기 횟수(`swaps`)와 지연(`swap_s`)으로 센다(가정(D-51 추천안 (i))). 되묻기 뒤 새 schema 만들기는 별도 호출 없이 loop·depth 배수(`mel_depth_x`)와 내리기·올리기로만 센다(가정(D-57 추천안)). e2e 시간은 정보 투입 구간과 과제 구간을 따로 재지만 비용에는 합으로 들어간다(가정(D-53 추천안)).

**P1 합계.**

| 합계 | 기반 135M급 | 기반 1.7B급 |
|---|---|---|
| 클라우드 과금 시간 h (P10 / P50 / P90) | 26.8 / 55.3 / 132 | 98.2 / 213 / 471 |
| 클라우드 비용 USD (P10 / P50 / P90) | 44 / 92 / 219 | 171 / 399 / 1,025 |
| PAPER-1 묶음 USD(T04·spike 제외) | 34 / 81 / 207 | 142 / 369 / 995 |
| 노트북 대안(135M급만, 비용 0, P50 벽시계 h) | 학습 55.0 + dev 5.63 + sealed 26.8 = 약 87.4 | 불가(학습 메모리 P50 약 30GB) |
| host 종료 gate의 UJ1 1회 벽시계 h (P10 / P50 / P90) | 0.63 / 1.67 / 5.36 | 6.48 / 18.9 / 68.6 |
| host P1 종료 gate(UJ0 회귀 + UJ1) 벽시계 h | 19.1 / 31.2 / 56.8 | 27.5 / 50.2 / 116 |

**135M급과 1.7B급의 차이 (D-55의 입력).**

| 칸 | 135M급 | 1.7B급 | 이유 |
|---|---|---|---|
| HOPE 기제 retrofit 학습 | P50 USD 23, 노트북으로 가능 | P50 USD 162(7.1배), 클라우드 필수 | FLOPs가 모델 크기에 비례하고 메모리 P50이 약 30GB라 노트북 12GB에 안 들어간다 |
| TR-1A의 전체 미세조정 | 약 13GB, 48GB급 | 약 61GB, A100 80GB급 large(P50 USD 34, 4.2배) | 16 byte/param의 optimizer 상태 |
| 같은 기반 Transformer 군 재실행 | P50 USD 4.2. `agent`는 해당 없음(가정) | P50 USD 22(5.4배). `agent`가 돈다 | 도구 호출 loop는 입력 token이 가장 많은 arm이다(§6.4의 arm별 표). D-55 (a)를 고르면 agent 비교는 P5로 간다 |
| 세션 단위 readout | 지연 지배 | 지연 지배(약 2.5배) | forward·write의 batch=1 지연이 모델 크기에 거의 무관하고 process당 메모리가 늘어 병렬 process가 줄어든다(1.7B급 약 3개) |
| host UJ1 gate | P50 1.67시간 | P50 18.9시간 | Sleep의 replay 학습이 host CPU에서 도는 시간이 지배한다 |

**D-55의 선택지별 P1 비용 (P50, USD).** (a) 135M급 하나: 92. (b) 둘 병행: 485(두 경로의 P1을 더하고 T04는 한 번). (c) 1.7B급 하나: 399. P1 이후의 phase(P2~P4)가 같은 기반을 계속 쓰므로 선택의 영향은 §6.6에서 더 커진다(P1~P4 합계 135M급 경로 USD 986, 1.7B급 경로 USD 4,080, P50).

**P1의 비용 구조.** (1) 학습(T09)은 135M급에서 P1 비용의 약 25%, 1.7B급에서 약 41%다(P50의 비). (2) 이 학습 token(`p1_tok`)은 근거 없는 어림이라(§3.4) P1 비용의 불확실성 대부분이 여기서 나온다. (3) readout은 세션 수(arm × seed × world × 분량 단계)와 세션당 지연의 곱이다. (4) Sleep은 세션당 수 초~수십 초이고 모든 가정이 중앙값일 때 P1 세션 시간의 약 33%(135M급)·49%(1.7B급)다. 그 비중은 replay 반복(`sleep_ep`)과 RL 기반 단계의 유무(`sleep_rl_x`)에 달렸다(§3.4의 민감도). **HOPE·Sleep 논문의 학습 규모는 옮겨 쓰지 않았다**(초록 수준 확인, §6.3).

### 6.6 P2~P6(ET)의 변화분

**ESTIMATE / NOT RUN.** 각 phase는 앞 phase의 항목 위에 기제 하나의 해상도를 올린다([09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §5). 아래는 phase마다 **새로 더해지는** 계산이다. 같은 기반 Transformer 군은 각 phase의 기반 크기로 새 cohort에서 다시 돈다([09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §1.3의 비교 규칙). ET 항목은 2026-11-18판 suite S-B·S-C·ET-3p 행의 재계산이고 규모는 그 판의 값이며(이월 설계, [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §11) D-48 추천안의 배정(P1~P2 ET-0, P3~P4 ET-1, P4 ET-2·ET-3p, P5 ET-3, P6 ET-4)을 따른다. 기반 열: P1~P4는 경로 A = 135M급, 경로 B = 1.7B급이고 P5의 둘째 기반은 각각 1.7B급·4B급이다.

**P2 (system 1/2의 해상도).**

| 항목 | 위치 | USD, 기반 135M급 경로 (P10 / P50 / P90) | USD, 기반 1.7B급 경로 | 묶음 |
|---|---|---|---|---|
| P2 spike: loop·depth(recurrence) retrofit 가능성 | runcrate | 3.0 / 5.4 / 10 | 3.0 / 5.4 / 10 | 아니오 |
| P2 loop·depth 적응 학습(arm x seed) | runcrate | 8.6 / 40 / 198 | 57 / 271 / 1,334 | 예 |
| P2 readout: family x loop·depth 격자 x arm x seed(S0·SE·SES) | runcrate | 68 / 267 / 1,080 | 229 / 842 / 3,028 | 예 |
| P2 같은 기반 Transformer 군 재실행(새 cohort) | runcrate | 0.87 / 2.4 / 9.1 | 3.5 / 11 / 43 | 예 |
| P2 B Schema B1·B2·B4(등급 3 시도) | runcrate | 0.78 / 1.6 / 4.0 | 1.5 / 3.4 / 8.8 | 예 |
| P2 ET-0 탐색(2026-11-18판 S-B·S-C 묶음 재계산) | runcrate | 5.1 / 16 / 55 | 18 / 63 / 226 | 예 |

합계(과금 시간 P50 313 / 1,135시간): 경로 A USD 138 / 385 / 1,246, 경로 B USD 516 / 1,441 / 4,162.

**P3 (context switch의 해상도).**

| 항목 | 위치 | USD, 기반 135M급 경로 (P10 / P50 / P90) | USD, 기반 1.7B급 경로 | 묶음 |
|---|---|---|---|---|
| P3 판정 teacher rollout((r,u) 조합 x 시행) | runcrate | 0.69 / 2.0 / 12 | 3.5 / 21 / 150 | 예 |
| P3 학습된 context switch 공동 미세조정 | runcrate | 2.0 / 4.9 / 13 | 11 / 31 / 90 | 예 |
| P3 readout: 학습된 판정 대 규칙형 v0·novelty-only·random(장기 유지 포함) | runcrate | 33 / 132 / 502 | 131 / 483 / 1,744 | 예 |
| P3 같은 기반 Transformer 군 재실행 | runcrate | 0.87 / 2.4 / 9.1 | 3.5 / 11 / 43 | 예 |
| P3 ET-1 탐색(suite S-C) | runcrate | 0.51 / 0.97 / 2.2 | 1.1 / 2.5 / 7.5 | 예 |

합계(과금 시간 P50 120 / 491시간): 경로 A USD 47 / 148 / 522, 경로 B USD 214 / 604 / 1,895.

**P4 (schema store의 해상도).**

| 항목 | 위치 | USD, 기반 135M급 경로 (P10 / P50 / P90) | USD, 기반 1.7B급 경로 | 묶음 |
|---|---|---|---|---|
| P4 Sleep v1: store 정리·병합·replay와 teacher 증류(recipe x seed) | runcrate | 4.1 / 22 / 122 | 24 / 123 / 594 | 예 |
| P4 readout: 세션 간 유지·긴 horizon(저장 증가, 내리기·올리기) | runcrate | 61 / 256 / 968 | 253 / 1,047 / 4,054 | 예 |
| P4 같은 기반 Transformer 군 재실행 | runcrate | 0.87 / 2.4 / 9.1 | 3.5 / 11 / 43 | 예 |
| P4 ET-1·ET-2 탐색(suite S-C 묶음) | runcrate | 0.51 / 0.97 / 2.2 | 1.1 / 2.5 / 7.5 | 예 |
| P4 ET-3p 절차 계약 run 1회(`np0` arm, 시간캡슐 기반 7.24B급 대표) | runcrate | 0.86 / 5.3 / 80 | 0.86 / 5.3 / 80 | 예 |

합계(과금 시간 P50 263 / 988시간): 경로 A USD 108 / 334 / 1,085, 경로 B USD 404 / 1,360 / 4,449.

**P5 (규모).**

| 항목 | 위치 | USD, 기반 135M급 경로 (P10 / P50 / P90) | USD, 기반 1.7B급 경로 | 묶음 |
|---|---|---|---|---|
| P5 둘째 기반(경로 A 1.7B급, 경로 B 4B급) HOPE 기제·Melete 재학습(run 6~20) | runcrate | 92 / 492 / 2,481 | 217 / 1,172 / 6,012 | 예 |
| P5 TR-1 복제 readout(경로 A 1.7B급, 경로 B 4B급, 2 도메인, 새 cohort) | runcrate | 114 / 452 / 1,862 | 344 / 1,229 / 4,916 | 예 |
| P5 같은 기반(경로 A 1.7B급, 경로 B 4B급) Transformer 군(agent 포함) 재실행 | runcrate | 7.4 / 22 / 63 | 14 / 44 / 124 | 예 |
| P5 실제 consumer 서빙 soak | runcrate | 12 / 34 / 101 | 12 / 34 / 101 | 예 |
| P5 시간캡슐 기반(7.24B급 대표) retrofit 학습 | runcrate | 430 / 2,417 / 12,304 | 430 / 2,417 / 12,304 | 예 |
| P5 ET-3 run(시간캡슐 7.24B급, 대상 1개, 축소 설계 run 수) | runcrate | 11 / 85 / 640 | 11 / 85 / 640 | 예 |

합계(과금 시간 P50 1,642 / 2,760시간): 경로 A USD 1,136 / 4,129 / 16,610, 경로 B USD 1,834 / 6,123 / 21,913.

**P6(ET).**

| 항목 | 위치 | 과금 시간 h | USD |
|---|---|---|---|
| P6 봉인 사전 명세 recipe로 retrofit 재학습(P5 학습량의 1/3로 가정) | runcrate | 36.5 / 196 / 988 | 142 / 798 / 4,060 |
| P6 ET-4 봉인 run(대상 1개, 입력 tier 변형·대조 stream 포함) | runcrate | 20.0 / 123 / 874 | 25 / 151 / 1,074 |

합계: 과금 114 / 459 / 1,669시간, USD 297 / 1,239 / 4,704(기반 크기와 무관하다).

**읽는 법.** (1) P2~P4의 readout은 TR-1B 세션을 family(3) × world × seed × arm·셀 × 분량 단계에 걸쳐 다시 돌리는 것이라 phase 비용의 대부분이다. 셀 수(arm × loop·depth)와 world 수를 줄이는 것이 가장 직접적인 레버이고, 줄여도 등급은 오르지 않는다. (2) P4의 세션 간 readout은 세션 수(`p4_sessions`, 3 / 5 / 10)에 비례해 투입 token과 내리기·올리기가 늘어난다. (3) P4의 Sleep v1은 recipe 일부가 student 전체를 갱신한다고 가정했다(`p4_full_frac` 0 / 0.5 / 1). 경로 B(1.7B급)에서 전체 갱신은 약 61GB라 large tier다. (4) P5는 같은 기반 agent 대조가 되는 크기의 둘째 기반 재학습·복제 readout과 시간캡슐 기반(7.24B급을 대표로 둠) retrofit·ET-3를 함께 센다. 시간캡슐 retrofit은 학습 메모리 P50이 약 96GB라 80GB 카드에 안 들어가 **H200 1장 가격**으로 셌다. 2026-11-18판은 이 경우를 A100·H100 가격으로 세어 낮게 나왔다. 13B급(Talkie)과 3.3B급(GPT-1900 D34)의 retrofit은 이번에 다시 계산하지 않았다(OPEN-28). (5) P6의 retrofit은 P5 학습량의 1/3로 가정했고 ET run에는 Sleep 배수(`et_sleep_x` 1.05 / 1.15 / 1.4)를 더했다. ET-4의 대상이 둘이면 ET-4 run 비용이 2배가 된다(대상 수는 OPEN, D-28).

### 6.7 소형 모델의 활용률: 결론이 아니라 가설

**PROPOSAL / ESTIMATE.** 소형 모델은 활용률(MFU)이 낮다. 이유는 세 가지다.

1. **non-GEMM 연산이 큰 비중을 차지한다.** hidden 576–1024에서 RMSNorm·RoPE·SwiGLU·residual은 HBM을 왕복하는 연산이고 GEMM은 작다. SmolLM2-135M에서 층당 token당 non-GEMM HBM 왕복이 학습 pass 기준 약 144KB(전방 48KB + 역방향 96KB)이고 GEMM이 약 14 MFLOP(전방 + 입력 gradient)이라, 대역폭이 낮은 GDDR6 카드(960 GB/s)에서는 non-GEMM 시간(약 150 ns)이 GEMM 시간(약 70 ns)의 약 2배가 된다. 그래서 추정 MFU가 RTX 6000 Ada에서 0.15, A100에서 0.25, H100에서 0.18, RTX 5090에서 0.28이다. 모델이 커질수록 올라간다(1.7B는 0.30–0.40).
2. **새 모듈은 순차다.** NMM의 chunk 단위 inner loop는 이전 chunk의 기억 상태를 기다리므로 GPU를 채우기 어렵다. retrofit layer 1개의 시간을 일반 layer의 1.5 / 3 / 6배로 가정했다(가설, 값은 T04에서 잰다).
3. **batch=1 지연이 세션 시간을 정한다.** test-time write는 chunk 단위 순차 갱신이라 한 세션 안에서 정보 투입을 겹칠 수 없다. 서로 다른 world·session은 독립이라 병렬 process로 처리량을 얻는다. 질문은 commit된 snapshot에서 request-local로 답하므로 한 세션의 질문끼리는 겹칠 수 있다고 가정했다(`q_batch` 12 / 4 / 1). 이 가정과 평가 harness의 배치 실행이 「같은 CLI·같은 session 프로토콜·같은 runtime 경로」와 동등함은 아직 보이지 않았다(OPEN-11, OPEN-27). 그렇지 못하면 요청 수 × 지연이 시간을 정한다.

MFU 가정의 폭이 크므로(e_gemm 0.4–0.7, sw 0.65–1.0 → 중앙의 약 0.5–1.3배) **GPU 종류 간 순위는 실측 전에는 결론이 아니다.** 같은 이유로 H100이 소형에서 이론 FLOPS만큼 빠르지 않다(135M급에서 H100의 추정 유효 TFLOPS 174는 이론 989.5의 18%).

**민감도 (ESTIMATE).** e_gemm·sw만 낙관(0.70·1.0)·비관(0.40·0.65)으로 바꿔 유효 실험 비용(§4.5와 같은 식, 5건/인스턴스, 2026-11-18 가격)을 RTX 6000 Ada VM 대비 비율로 다시 계산했다. 순서는 거의 바뀌지 않는다. 135M급 retrofit run(1.5억 token)은 A6000 VM 0.90–1.00배, RTX 4090 container 0.59–0.67배, H100 container 0.94–1.01배, H100 VM 1.41–1.52배다. 1.7B급 run(1.5억 token)은 H100 container 0.89–0.90배, H100 VM 1.34–1.35배, A100 VM 1.25–1.36배다. 큰 run(1.7B급, 10억 token)은 H100 container 0.86–0.88배, H100 VM 1.29–1.32배, A100 VM 1.24–1.36배다. 즉 MFU 가정이 이 범위 안에서 틀려도 주력(48GB급 VM)을 고른 비용 손해는 대부분 ±15% 안이고, 큰 run에서 H100이 이득인 방향도 유지된다. 다만 MFU가 이 범위 밖이거나 새 모듈의 순차 비용(kappa)이 크면 달라질 수 있어 T04에서 확인한다.

### 6.8 메모리와 GPU 적합성

학습 메모리 = 가중치 2·N_total(bf16) + 새 모듈 16·N_new(fp32 master·grad·Adam) + activation(층 × token × (30d + 6·FFN) × 0.5. 기반이 얼어 weight-gradient용 입력 저장이 필요 없어 0.5를 곱함) + logits(f_logit × token × vocab × 4 × 2) + 1.5GB. 전체 미세조정은 16·N_total + activation(34d·L·token) + 1.5GB. step당 16,384 token 기준(Sleep step은 4,096) P50 / P90 GB이며 [compute-memory.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/compute-memory.tsv)에 있다.

| 항목 | SmolLM2-135M | Qwen3-1.7B(1.7B급 대표) | Qwen3-4B | TypewriterLM(7.24B) |
|---|---|---|---|---|
| 추론(가중치 bf16 + 1.5GB) | 1.77 / 1.77 | 4.94 / 4.94 | 9.54 / 9.54 | 15.7 / 15.7 |
| HOPE 기제 retrofit 학습(P1, 16k token/step) | 8.66 / 10.6 | 29.9 / 36.3 | 49.6 / 58.6 | 69.1 / 80.9 |
| Sleep 학습 step(4k token/step) | 3.62 / 4.12 | 12.8 / 15.0 | 22.0 / 25.3 | 35.0 / 42.0 |
| TR-1A 전체 미세조정(16k token/step) | 13.3 / 13.3 | 61.0 / 61.0 | 117.2 / 117.2 | 188.3 / 188.3 |
| P2 loop·depth 적응(평균 r 배수 반영) | 10.5 / 13.2 | 37.8 / 47.2 | 60.3 / 72.6 | 88.5 / 105.4 |
| P5 넓은 retrofit(L/4~전 층) | 9.19 / 11.3 | 35.8 / 45.7 | 62.3 / 80.7 | 95.9 / 135.0 |

읽는 법. (1) **135M급은 모든 항목이 12GB 노트북에 거의 맞는다**(TR-1A 전체 미세조정 13GB는 batch 축소가 필요). (2) **1.7B급**의 HOPE 기제 retrofit(P1)은 48GB에 들어가지만 노트북은 불가이고, 전체 미세조정(TR-1A)은 61GB라 80GB급이 필요하다. P2 loop·depth 적응은 P90 약 47GB로 48GB의 한계다. (3) **4B급**(경로 B의 P5 둘째 기반)의 retrofit은 P50 약 62GB, P90 약 81GB라 80GB를 넘는 경우가 있다. (4) **시간캡슐 7.24B급** retrofit은 P50 약 96GB, P90 약 135GB로 80GB를 넘고 H200(141GB)도 P90에서 빠듯하다. 활성 재계산이나 retrofit layer 비율을 줄이는 방법이 있으나 그러면 질문이 달라진다(OPEN-28). (5) 이 표가 틀릴 수 있는 곳: vocab가 큰 Qwen3는 logits 메모리가 f_logit(0.1–0.5)에 민감하고, 활성 메모리는 attention 구현·재계산 정책에 따라 2배까지 달라진다. 병렬 평가 process 6–10개는 각각 추론 메모리(약 2–5GB)가 더 든다.

### 6.9 시간캡슐 기반 확보 3안 (P5·P6)

**ESTIMATE / NOT RUN.** 이 절은 2026-11-18판의 계산이며 이번 개정에서 가격과 가정을 바꾸지 않았다(공식 FLOPs = 6·N·D x 보정 등, 값은 그 판의 표와 같다). 시간캡슐 기반(ET-3·ET-4)을 확보하는 안은 셋이다. 규모의 사실(크기·corpus·학습 token)은 조사 기록 [2026-11-18-blueprint-et-design.md](/home/jimmy/repos/full-continual-learning/research/2026-11-18-blueprint-et-design.md)의 시간캡슐 모델 현황표에서 가져왔다.

| 안 | 내용 | 가정한 모델 |
|---|---|---|
| 1. 공개 모델 사용(기본) | 공개된 시간캡슐 모델을 받아 쓴다. 비용은 받아서 점검하는 일(누수 감사·생성 점검)과 볼륨뿐이다 | 13B 이하. 가장 큰 Talkie 13B(bf16 약 26GB)를 상한으로 센다 |
| 2. 소형 자체 사전학습 | GPT-1900 D26급(1.68B)을 22B token corpus로 1–3 epoch 처음부터 학습 | 공개 사례 앵커: GPT-1900 D26은 22B token을 2 epoch(저자 카드) |
| 3. 중형 자체 사전학습 | TypewriterLM급(7.24B)을 54B token corpus로 2.0–3.0 epoch | 공개 사례 앵커: 54B token corpus, 약 140B token 학습(논문) |

**공식.** FLOPs = 6·N·D x 보정(1.0 / 1.08 / 1.2), GPU-시간 = FLOPs / (피크 x MFU 0.45 / 0.35 / 0.25) / 3600, 과금 GPU-시간 = GPU-시간 x 재시작 1.05 / 1.2 / 1.5 x (1 + 유휴) + 인스턴스 준비 x GPU 수. 비용 = 과금 GPU-시간 x GPU당 가격 + 전처리(CPU 인스턴스) + 영구 볼륨(0.03 USD/GB-월) + 누수 감사·평가. 노드는 오늘 스냅샷에서 두 종류를 비교했다: H100 4장 VM(GPU당 USD 5.85)과 A100 80GB 8장 VM(GPU당 USD 1.73). 둘의 FLOP당 비용은 비슷하고(약 0.9배) 벽시계는 A100 노드가 약 1.6배 길다.

| 안 | 파라미터 | corpus token(정제 후) | 학습 token | 노드 | FLOPs P10 / P50 / P90 | 과금 GPU-시간 | 벽시계 일 | 비용 USD | 볼륨 GB | 전처리 CPU 시간 | 전처리 CPU 비용 USD |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1. 공개 모델 사용(기본) | 13B 이하(표 1a) | 0(받아 쓴다) | 0 | - |  | 1.9 / 3.5 / 9.3 |  | USD 4.0 / USD 7.1 / USD 14 | 36.0 / 36.0 / 36.0 |  |  |
| 2. 소형 자체 사전학습(GPT-1900 D26급) | 1.68B | 22B | 22B x epoch 1-3 | H100 4장 VM | 2.45e+20 / 4.66e+20 / 7.30e+20 | 267 / 531 / 958 | 2.7 / 5.3 / 9.7 | USD 1,609 / USD 3,165 / USD 5,647 | 362 / 440 / 537 | 0.46 / 1.20 / 3.18 h | 0.32 / 0.82 / 2.16 |
| 2. 소형 자체 사전학습(GPT-1900 D26급) | 1.68B | 22B | 22B x epoch 1-3 | A100 80GB 8장 VM | 2.45e+20 / 4.66e+20 / 7.30e+20 | 846 / 1,683 / 3,036 | 4.3 / 8.4 / 15.3 | USD 1,511 / USD 2,968 / USD 5,299 | 362 / 440 / 537 | 0.46 / 1.20 / 3.18 h | 0.32 / 0.82 / 2.16 |
| 3. 중형 자체 사전학습(TypewriterLM급) | 7.24B | 54B | 54B x epoch 2.0-3.0 | H100 4장 VM | 5.06e+21 / 6.52e+21 / 7.86e+21 | 5,004 / 7,399 / 11,335 | 50.2 / 74.6 / 114 | USD 29,371 / USD 43,496 / USD 66,566 | 1,021 / 1,271 / 1,585 | 1.14 / 2.96 / 7.80 h | 0.78 / 2.01 / 5.30 |
| 3. 중형 자체 사전학습(TypewriterLM급) | 7.24B | 54B | 54B x epoch 2.0-3.0 | A100 80GB 8장 VM | 5.06e+21 / 6.52e+21 / 7.86e+21 | 15,870 / 23,461 / 35,946 | 79.7 / 118 / 181 | USD 27,595 / USD 40,846 / USD 62,560 | 1,021 / 1,271 / 1,585 | 1.14 / 2.96 / 7.80 h | 0.78 / 2.01 / 5.30 |

**공개 앵커와의 비교.** TimeCapsuleLLM v2(1.22B)는 H100 117시간, 약 USD 341을 썼다고 저자가 적었다(RunPod). 그 corpus(112GB text)를 약 28B token(4바이트/token 가정)의 0.5 epoch로 환산하면 FLOPs가 약 1e20이고, 소형 안의 FLOPs(P50 약 4.7e20)는 그 약 4–5배다. 그래서 소형 안의 GPU-시간(H100 4장 노드 P50 약 531시간)과 이 앵커는 같은 자릿수다. Ranke-4B 사전 공개 노트는 4B 모델 checkpoint 하나를 128 GH200 약 16.5시간(약 2,100 GPU-시간)으로 학습했다고 적었다.

**결론(PROPOSAL).** 안 1이 기본이다. 안 2는 P50 약 USD 3,165으로 승인할 수 있는 규모이고 한 노드로 약 5.3일이다. 안 3은 P50 약 USD 43,496이고 한 노드로 약 74.6일이라 단일 인스턴스로는 비현실적이다. 4장 이상 노드를 여러 개 쓰는 다중 노드 실행이 가능한지는 공개 문서에서 확인하지 못했다(OPEN-22). 안 2·3은 공개 모델의 마감·누수·라이선스 때문에 ET-3·4가 막힐 때만 결정 후보가 된다(D-29).

### 6.10 PAPER-k 묶음표 (2026-12-02)

**ESTIMATE / NOT RUN.** 「PAPER-k 묶음」은 **phase k의 실행 행렬과 종료 gate의 readout에 드는 계산**으로 정의한다(MD-1202-M). 학습 run, 같은 기반 Transformer 군의 재실행, readout, 탐색 run을 포함하고 spike와 microbenchmark(P1-T04, P1-T05·T17의 클라우드분, P2 spike)는 phase 합계(§3.1)에만 있다. P0-T25(2026-12-02판의 선택 작업인 서빙 실측을 가리킨다. 지금의 P0-T25는 필수인 기반 선택 실험이라 뜻이 다르다)는 phase 합계에도 넣지 않았다(§6.4). 논문의 실험 설계는 [19-paper-plan.md](/home/jimmy/repos/full-continual-learning/docs/19-paper-plan.md)가 소유하고 그 표는 이 이름(PAPER-k 묶음표)으로 이 절을 가리킨다. 비용은 P10 / P50 / P90이다. P1~P4의 기반 크기(D-55)에 따라 두 경로를 나란히 둔다. 행 전체는 [compute-paper-bundle.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/compute-paper-bundle.tsv)에 있다.

**2026-12-03.** PAPER-0과 PAPER-1의 기본 계획 비용은 클라우드 0이다. 아래 표의 PAPER-0과 PAPER-1 줄은 클라우드로 돌릴 때(2026-12-02의 추정)의 값이다. PAPER-0의 층 S·층 R과 PAPER-1의 노트북·host 시간은 §6.4와 §6.5의 2026-12-03 소절에 있다.

| 논문 | phase | 시험·ET 단 | 실행(근거) | P1~P4 기반 | 과금 시간 h | 비용 USD | 비고 |
|---|---|---|---|---|---|---|---|
| PAPER-0 | P0(시험대) | TR-1B 기준선(Transformer 방식 대조군) | P0-R287~R901(dev pilot 반복 포함, sealed 1회) | - | 113 / 347 / 1,116 | 139 / 427 / 1,372 | host gate 1회 P50 28.6시간(비용 0)은 별도. 층 (ii) 135M급은 노트북 |
| PAPER-0b | P4 직후(가정, D-69 (b)) | ET 절차·benchmark: ET-0·ET-1 탐색, ET-3p 절차 계약 | P1~P4의 ET 탐색 항목(P1-T26, P2 ET-0 탐색, P3 ET-1 탐색, P4 ET-1·ET-2 탐색, P4 ET-3p 절차 계약 run) | 135M급 / 1.7B급 | PAPER-1~4에 포함 | 추가 없음 | 이 항목들은 PAPER-1~4 묶음에 이미 들어 있다. 항목별 P50을 단순히 더하면 약 USD 24(135M급 경로)·75(1.7B급 경로)이고 분포를 합친 값이 아니다 |
| PAPER-0b 대안 | P0 직후(D-69 (e)) | ET 절차·benchmark(이월 설계를 따로 실행) | 이월 설계 run(2026-11-18판 R07·R10·R11·R15) | - | 131 / 403 / 1,277 | 162 / 495 / 1,570 | 이월 설계의 규모는 2026-11-18판 값이다. 가정(D-48 추천안, D-69 (b))에서 벗어나는 대안이며 phase 합계(§3.1)에 넣지 않았다 |
| PAPER-1 | P1 | TR-1B 세 군 비교, TR-1A 얇게, B1·B2·ET-0 도구(탐색) | §6.5·§6.6의 「묶음 예」 항목 | 135M급 | 22.3 / 50.3 / 125 | 34 / 81 / 207 | phase 합계(spike 포함) USD P50 92 |
| PAPER-2 | P2 | TR-1과 quality–compute, B1·B2·B4, ET-0 탐색 | §6.5·§6.6의 「묶음 예」 항목 | 135M급 | 107 / 308 / 1,008 | 132 / 378 / 1,240 | phase 합계(spike 포함) USD P50 385 |
| PAPER-3 | P3 | TR-1 장기 유지, B3·B5, ET-1 탐색 | §6.5·§6.6의 「묶음 예」 항목 | 135M급 | 38.0 / 120 / 424 | 47 / 148 / 522 | phase 합계(spike 포함) USD P50 148 |
| PAPER-4 | P4 | TR-1 긴 horizon, ET-1·ET-2, ET-3p | §6.5·§6.6의 「묶음 예」 항목 | 135M급 | 83.8 / 263 / 850 | 108 / 334 / 1,085 | phase 합계(spike 포함) USD P50 334 |
| PAPER-5 | P5 | TR-1 복제(같은 기반 agent 포함), ET-3 | §6.5·§6.6의 「묶음 예」 항목 | 135M급 | 544 / 1,642 / 5,294 | 1,136 / 4,129 / 16,610 | phase 합계(spike 포함) USD P50 4,129 |
| PAPER-6 | P6 | ET-4 | §6.5·§6.6의 「묶음 예」 항목 | 135M급 | 114 / 459 / 1,669 | 297 / 1,239 / 4,704 | phase 합계(spike 포함) USD P50 1,239 |
| PAPER-1 | P1 | TR-1B 세 군 비교, TR-1A 얇게, B1·B2·ET-0 도구(탐색) | §6.5·§6.6의 「묶음 예」 항목 | 1.7B급 | 78.3 / 192 / 450 | 142 / 369 / 995 | phase 합계(spike 포함) USD P50 399 |
| PAPER-2 | P2 | TR-1과 quality–compute, B1·B2·B4, ET-0 탐색 | §6.5·§6.6의 「묶음 예」 항목 | 1.7B급 | 403 / 1,131 / 3,289 | 511 / 1,436 / 4,157 | phase 합계(spike 포함) USD P50 1,441 |
| PAPER-3 | P3 | TR-1 장기 유지, B3·B5, ET-1 탐색 | §6.5·§6.6의 「묶음 예」 항목 | 1.7B급 | 174 / 491 / 1,541 | 214 / 604 / 1,895 | phase 합계(spike 포함) USD P50 604 |
| PAPER-4 | P4 | TR-1 긴 horizon, ET-1·ET-2, ET-3p | §6.5·§6.6의 「묶음 예」 항목 | 1.7B급 | 284 / 988 / 3,465 | 404 / 1,360 / 4,449 | phase 합계(spike 포함) USD P50 1,360 |
| PAPER-5 | P5 | TR-1 복제(같은 기반 agent 포함), ET-3 | §6.5·§6.6의 「묶음 예」 항목 | 1.7B급 | 957 / 2,760 / 8,258 | 1,834 / 6,123 / 21,913 | phase 합계(spike 포함) USD P50 6,123 |
| PAPER-6 | P6 | ET-4 | §6.5·§6.6의 「묶음 예」 항목 | 1.7B급 | 114 / 459 / 1,669 | 297 / 1,239 / 4,704 | phase 합계(spike 포함) USD P50 1,239 |

자원 tier(2026-12-02의 클라우드로 돌릴 때. 2026-12-03의 기본 계획에서 P0는 host와 노트북과 구독 한도이고 PAPER-1은 노트북과 host다): P0는 host(gate)·노트북(층 (ii) 135M급)·runcrate 48GB급(층 (i)과 층 (ii) 1.7B급의 대량 readout)이고, PAPER-1 이후는 host(회귀 gate), 노트북 또는 runcrate 48GB급, 큰 run(1.7B급 전체 미세조정, 4B급 이상의 retrofit, 시간캡슐 retrofit)은 large(A100 80GB·H200)다.

읽는 법. (1) PAPER-0의 비용은 P0 실행 행렬의 runcrate 행 전체(dev pilot 반복 포함, 선택 arm 포함)이고 서빙 방식이 가장 큰 레버다(§6.4). host와 노트북 시간은 비용 0이라 따로 있다. (2) PAPER-0b는 두 행이다. 가정(D-69 (b), P4 직후)에서는 ET 탐색 항목이 P1~P4의 phase 항목에 이미 들어 있어 이 논문만을 위한 추가 계산이 없다. 「PAPER-0b 대안」 행은 이월 설계(suite S-B·S-C·ET-3p, [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §11)를 P0 직후에 따로 돌려 먼저 낼 때의 실행분 전체다(D-69 (e)). 2026-11-18판의 PAPER-0b(PAPER-0과 겹치는 run을 뺀 추가분, P50 USD 33)와 정의가 다르므로 그 숫자와 견주지 않는다. 대안 행은 가정(D-48 추천안: ET는 TR-1의 판정 뒤)에서 벗어난다. (3) PAPER-1~4는 같은 기반의 두 경로로 나란히 있고 1.7B급 경로가 135M급 경로의 약 3.8–4.5배다(P50의 비). (4) PAPER-5·6은 시간캡슐 기반 retrofit(H200)과 ET run이 지배하고 PAPER-5는 둘째 기반 항목이 더해진다. 자체 사전학습을 택하면 §6.9의 비용이 PAPER-5 앞에 더해진다. (5) 합계가 한 phase 항목의 P50 합과 다른 것은 같은 표본 안에서 더했기 때문이다. (6) host·노트북 시간은 비용에 넣지 않았다.

## 7. 운영 절차

**PROPOSAL.** 인스턴스 생성·종료는 실험을 실행하는 사람만 한다. 사용자의 비용 승인 없이는 시작하지 않는다.

### 7.1 실행 순서

| 단계 | 하는 일 | 기록·검사 |
|---|---|---|
| ① 사전 검사(host·노트북) | 계약·자동 테스트 통과, 100 step 정도의 smoke run(CPU 또는 노트북)으로 코드 결함을 먼저 잡는다. 클라우드 실패의 대부분은 하드웨어가 아니라 코드·설정이므로 가장 싼 곳에서 먼저 터뜨린다 | 테스트 결과, smoke의 step 시간·메모리 |
| ② 실행 manifest | run ID, 목적(phase·작업), (arm x seed) unit 목록, 코드 git hash, 데이터 hash, 모델 revision, 이미지 digest·uv lock hash, 후보 상품(순서 포함), **예상 GPU-시간·예상 USD, 중단 기준(예상의 1.5배)**, max_runtime·idle 값 | manifest hash를 원장에 먼저 기록 |
| ③ 사용자 비용 승인 gate | 예상 비용과 상한을 사용자에게 보고하고 승인(또는 거절)을 받는다. 승인 범위 밖 지출은 없다 | 승인 기록(날짜·금액 상한) |
| ④ 실험 실행자가 생성 | **max_runtime과 idle_shutdown 지정은 필수**(서버 측 자동 terminate). max_runtime = 예상 과금 시간 x 1.5, idle_shutdown = 30–60분(§7.6). 이름이 아니라 id로 호출한다(ARCHIVE) | 생성 시각, 상품, 시간당 가격 |
| ⑤ 고정 이미지로 부팅 | 이미지 digest와 uv lock으로 환경을 만들고 `nvidia-smi`의 driver·GPU 상품·torch·dtype·flag를 원장에 기록한다. 계획된 smoke 1건으로 정상 여부를 확인한 뒤 본 run을 시작한다 | 환경 지문 |
| ⑥ checkpoint를 N분마다 host로 회수 | 로컬 디스크에 원자적으로 저장(임시 파일 후 rename)하고 백그라운드로 host에 동기화, sha256 대조, 마지막 2개 유지. **terminate가 로컬 디스크를 지우기 때문이다.** N은 §7.2 | 회수 시각·크기·hash |
| ⑦ 결과 회수 | 모든 (arm x seed) 결과·log·ledger·state bundle을 host로 가져와 hash를 확인한다. 회수 확인 전에는 terminate하지 않는다 | |
| ⑧ id로 terminate | 실험 실행자가 id로 종료한다. max_runtime은 안전망일 뿐이며 정상 경로는 수동 종료다 | |
| ⑨ 목록 0개 확인 | 인스턴스 목록을 조회해 0개임을 확인한다. 남으면 시간 과금이 계속된다 | |
| ⑩ 실제 비용을 원장에 기록 | 과금 시작·종료 시각, 시간당 가격, 합계를 run ID에 묶어 쓴다. **실패·취소·재시도 포함**이고 예정 상한을 실행 비용으로 쓰지 않는다([10-evolution-policy.md](/home/jimmy/repos/full-continual-learning/docs/10-evolution-policy.md) §6) | 예상 대 실제 |

**예산이 예상의 1.5배를 넘으면 정지하고 보고한다.** 같은 run의 반복 실패, 평가 결함, 비재현도 중단 조건이다(docs/10 §6, docs/09 §7).

### 7.2 checkpoint 회수 간격 N

잃을 수 있는 작업량과 전송 비용으로 정한다.

- **체크포인트 크기(새 모듈 + Adam 상태).** P1: 135M급 4층 약 130MB, 1.7B급 4층 약 1.6GB. P2: 4–8층이라 135M급 수백 MB, 1.7B급 수 GB. P5의 시간캡슐 7.24B급 retrofit(16층): 약 26GB. 기반 가중치는 revision을 고정해 두므로 회수 대상이 아니다. TR-1A의 전체 미세조정은 run마다 짧아(수 분) 결과만 회수한다.
- **전송 비용.** 이그레스 요금은 공개 문서에 없다(OPEN-7). 소형은 무시할 수 있다고 보고 비동기 복사라 GPU 시간을 쓰지 않는다. 막는 구간(직렬화)만 비용이다.
- **Young–Daly식.** T_opt ≈ √(2·C·M). C = 직렬화로 막히는 시간, M = 인스턴스가 예기치 않게 사라지는 평균 간격. M은 미확인이라 8–72시간으로 두면 C = 5초(수십~수백 MB)에서 약 9–27분, C = 30초(GB급)에서 약 22–66분이다.
- **결정.** N = **15분**(체크포인트 ≤ 약 2GB인 P0~P4), **30분**(GB급 이상인 P5·P6). 각 (arm × seed) unit이 끝날 때마다 추가로 회수한다. 한 번의 사고에서 잃는 최대 비용은 N/60 × 시간당 가격: main(15분) USD 0.31, H100 VM(30분) USD 2.36 정도다.

### 7.3 seed 묶음과 병렬 인스턴스

- **seed 묶음은 한 인스턴스에서 순차 실행해 준비 비용을 상각한다**(§4.5: 135M급 HOPE 기제 retrofit run 1건 USD 1.19 → 5건 USD 0.85). 인스턴스 1회 세션은 6–12시간 이하로 하고 unit 경계마다 재개할 수 있게 한다.
- **병렬 인스턴스는 벽시계 시간이 중요할 때만 쓴다.** 인스턴스를 하나 더 띄우는 추가 비용은 준비 시간 × 시간당 가격이다(main 약 USD 0.43, H100 container 약 USD 1.1). 연산 지배 대형 run(P5·P6의 시간캡슐 retrofit: run당 10시간 이상, 6–20 run)에서는 병렬화의 추가 비용이 run 비용에 비해 작아 대기 시간을 줄이는 데 쓸 만하지만, 소형 run(P1 135M급: run당 약 0.4시간)에서는 상각이 깨져 손해다.
- **한 비교 안의 run은 같은 상품에서.** 병렬화해도 한 비교(H-COMPUTE·quality–compute)의 모든 run은 같은 GPU 상품·driver·torch를 쓴다(§7.4).

### 7.4 비교 환경 고정 (H-COMPUTE·quality–compute)

**PROPOSAL.** [08-evaluation.md](/home/jimmy/repos/full-continual-learning/docs/08-evaluation.md) §6은 batch·sequence length·hardware·warm/cold state를 맞추라고 한다. 이를 확장해 **한 비교 안에서 GPU 상품(listing), driver, torch, dtype, TF32·deterministic 설정, batch 크기를 고정하고 원장에 기록한다.** 시간·계산량 비교는 장치가 다른 run을 섞지 않는다.

**ARCHIVE 근거** (둘 다 private 저장소이므로 인용은 짧게):
- melete@1d95136:docs/implementation/records/2026-10-21-neural-judgment-j1-diagnostics.md — host CPU 실행(Python 3.14.3·Torch 2.9.1+cpu)이 저장된 GPU 실행(Python 3.12.3·Torch 2.9.1+cu128)의 예측을 재현하는 점검에서 G-pair의 확률 차이가 최대 1.37e-6, 448개 중 2개가 절대 1e-6 기준을 넘어 수치 guard가 FAIL이었다(판단 범주 1,792개는 모두 같았다). 장치·런타임·flag를 맞춘 GPU 재현은 최대 4.5e-8~2.4e-7로 통과했다. 원인을 단일 요인으로 확정하지 않았다고 적혀 있다.
- melete@1d95136:docs/implementation/records/2026-10-16-neural-judgment-j1-feedback.md — CPU seed 7과 CUDA seed 11처럼 seed와 장치가 함께 바뀐 두 실험은 그 차이를 순수 seed 효과로 해석하지 않고, 한쪽의 개선이 다른 쪽에서 같은 방향으로 재현되지 않으면 일반 이득을 주장할 수 없다고 적었다.

**적용 (docs/09 §3의 정직한 상한과 일치).** 장치가 다른 run을 한 비교에 섞은 결과에는 등급 상한 문구를 걸고, 같은 장치·같은 상품에서 다시 돌린 것만 H-COMPUTE 근거로 쓴다.

### 7.5 예산 watchdog와 계정 위험

- manifest의 예상 비용을 기준으로 실험 실행자가 정해진 간격으로 과금 누계를 확인한다. 예상의 1.5배에 닿으면 즉시 정지·보고한다. max_runtime은 서버 측 안전망이다.
- 공개 문서에 따르면 잔액이 1달러 아래로 내려가면 자동 충전을 시도하고, 실행 중 인스턴스가 15분 뒤(잔액이 −10달러에 닿으면 더 일찍) 삭제될 수 있다. **같은 계정을 다른 프로젝트와 공유하면 그쪽 지출이 FCL run을 중단시킬 수 있다**(OPEN-13, §9).

### 7.6 자동 종료 설정에서 조심할 것

공개 문서의 idle 종료는 "GPU 사용률 5% 미만이고 접속한 사용자가 없는 상태가 정해진 시간 지속될 때" terminate한다. batch=1 평가와 데이터 준비·rsync 구간은 GPU 사용률이 낮아 **유효한 run을 유휴로 오인해 죽일 수 있다.** 그래서 idle_shutdown은 30–60분으로 길게 잡고, 실행 중에는 ssh 세션을 하나 열어 둔다. 실제 안전망은 max_runtime이다. 부팅은 과금되지 않고(공개 문서) launch→running 중앙값은 4분 14초, 90%는 6분 50초 이내다(449회 관측).

### 7.7 phase별 추가 규칙 (2026-12-02)

운영 절차, 승인 gate, 정지 규칙은 그대로 유지한다. 새로 더해지는 것은 셋이다. (1) P0 UJ0 종료 gate(P0-R17~R286)는 host에서 재현돼야 하고 runcrate는 대량 readout(dev pilot과 sealed) 전용이다. 한 비교 안의 arm은 같은 장치·같은 상품에서 돈다(§7.4). 서빙 방식을 바꾸면(HF eager 대 서버형) 같은 비교에 섞지 않고, 층 (ii) 135M급의 노트북 결과와 runcrate 결과도 한 곡선에 올리지 않는다. (2) P1 이후의 같은 기반 Transformer 군 재실행은 새 sealed cohort를 쓴다(봉인 cohort는 재사용하지 않는다). (3) 시간캡슐 기반 사전학습(안 2·3)은 인스턴스 1회 상한(6–24시간)을 훨씬 넘으므로 checkpoint 회수 간격(§7.2)과 자동 종료(§7.6)가 더 중요하고, 사전학습 시작 전에 승인 gate(§9)를 별도로 통과해야 한다. 새 비용은 모두 사용자 결정 gate다.

## 8. 보정 절차: P0-T25와 P1-T04 실측으로 추정을 고친다

**2026-12-03.** 기본 계획에서 P0-T25는 로컬의 기반 선택 실험(BS-1 ~ BS-7)이고 P1-T04는 노트북과 host에서 다시 재는 확인 작업이다. 아래 1단계(host와 노트북의 실측)는 기본 계획에서도 쓰이지만 층 (i) GGUF와 층 (ii) 두 모델이라는 대상은 2026-12-02의 것이다. 기본 계획의 대상은 층 S의 두 모델(135M과 360M)이고 8B GGUF는 층 O를 열 때만 잰다. 2단계(runcrate microbenchmark)는 층 O를 열거나 P1을 클라우드로 돌리거나 P2 이후에 클라우드를 쓸 때의 절차로 남긴다.

**PROPOSAL.** 이 추정의 폭이 큰 이유는 처리량·지연·MFU·kappa·질문 배치 가정 때문이며 모두 실측할 수 있다. [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §9.1의 P0-T25(spike: 모델·backend·host 처리량)와 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) P1-T04(spike: 기반 모델·자원)의 완료 판정은 바꾸지 않고 측정 항목만 더한다.

**1단계: host와 노트북 실측(무료).** (P0-T25) 층 (i) GGUF와 층 (ii) 두 모델의 CPU 처리량(짧은 context와 0.85W context), prefix 캐시 효과, 결정성 잡음, 도구 호출·요약·판정 형식 준수율. (P1-T04) 135M급·1.7B급(가능하면 중간 크기)에 대해 (a) batch=1 forward 지연(HF eager 대 compile), (b) frozen 기반 + 최소 retrofit stub(T05)의 학습 step 시간과 최대 메모리(step당 8k·16k token), (c) chunk 1개의 test-time write 지연과 `chunk` 크기 효과, (d) Sleep 1회의 지연(replay 학습과 고정 지연), (e) 한 세션의 질문을 겹칠 때의 처리량(`q_batch`), (f) host CPU의 학습·추론 처리율. 결과로 t_call·t_write·kappa·e_gemm·sw·`chunk`·`q_batch`·`sleep_fix_s`·host 처리량을 교체한다.

**2단계: 사용자 비용 승인 뒤 runcrate 후보 GPU 1–2종의 짧은 microbenchmark.**

| 항목 | 내용 |
|---|---|
| 대상 | main tier 1종(48GB급 VM) + large tier 1종(H100 또는 A100 80GB). 필요하면 48GB 대안 1종. 후보 모델 두 개(135M급, 1.7B급)를 같은 격자로 잰다 |
| 측정 | 1단계의 (a)–(e)를 같은 코드·같은 pin으로, 병렬 평가 process 수 1 / 4 / 8 / 12에서 처리량·GPU 사용률, step당 16k token 학습 처리율과 메모리, 인스턴스 준비 시간 실측. P0-T25의 서빙 측정(8B급 bf16 HF 서빙의 prefill·decode 처리량, KV cache 한도, prefix 캐시)을 같은 인스턴스에서 이어서 하면 준비 비용을 한 번 줄일 수 있다(D-76). 선택: CPU 전용 인스턴스(16 vCPU 이상, 시간당 약 USD 0.68)의 batch=1 평가 지연 |
| 예상 시간·비용(ESTIMATE) | P1-T04: 과금 3.32 / 4.98 / 7.94시간, **USD 6.8 / 10 / 16**(P10 / P50 / P90). 상한은 P90 근처인 USD 16으로 두고 인스턴스마다 max_runtime(예상 과금 시간 × 1.5, §7.1 ④)을 둔다. P0-T25: 과금 2.12 / 3.75 / 6.42시간, USD 2.6 / 4.6 / 7.9 |
| 승인 | 사용자 비용 승인 전에는 만들지 않는다. 실패·재시작 포함 실제 비용을 원장에 쓴다 |

**3단계: 표 갱신.** 측정값으로 §6의 가정과 표를 다시 계산하고, 갱신 전 표는 「ESTIMATE v0(2026-12-02)」로 남긴다(지우지 않는다). 측정한 값이 가정의 (낙관, 비관) 범위 안이면 범위를 좁히고, 밖이면 넓히며 원인을 기록한다. GPU 순위가 바뀌면 §4를 고친다. 측정 run ID·환경 지문을 원장에 묶는다.

**판정.** 보정 뒤에도 평가 처리량이 세션 수 × 지연 모델보다 크게 낮으면(예: 병렬 process 수가 vCPU 수를 따라가지 못함) 평가 harness의 배치 실행 설계(OPEN-11)를 다시 검토한다.

## 9. 계정·예산 결정 대기 (사용자 결정)

현재 사용할 수 있는 API 키는 **다른 프로젝트 계정에 속해 예산이 공유된다.** FCL 전용 키·예산을 따로 둘지는 사용자가 정한다. 결정 항목을 용도 / 유료 여부 / 예상 비용 / 무료 planB / planB의 품질 저하로 쓴다.

| 항목 | 내용 |
|---|---|
| 2026-12-03 기본 계획 | P0와 P1은 클라우드 예산이 필요 없다(P0는 층 S와 층 R, P1은 노트북과 host). 위의 용도, 예상 비용, 무료 planB 칸은 층 O를 열 때, P1을 클라우드로 돌릴 때, P2 이후의 값이다. P0-T25는 로컬의 기반 선택 실험이고 P1-T04는 노트북과 host의 재측정이다. 전용 키·예산(N-11)과 D-04의 ①은 층 O를 열 때, 기반을 1.7B급으로 올릴 때, P2 이후에 다시 본다. 구독 한도는 D-78과 D-81, 장비 준비는 D-82가 다룬다 |
| 용도 | FCL의 P0-T25·P1-T04 클라우드 microbenchmark, 이어서 P0의 dev pilot·sealed readout(P0-T36·T37), P1 이후의 학습·readout. P0의 층 (i) 8B급 readout부터 클라우드가 필요하다(§10) |
| 유료 여부 | 유료. 선불 잔액에서 시간 단위(초 단위 과금이 대부분, 일부는 분 단위 올림)로 차감한다. 잔액이 모자라면 실행 중 인스턴스가 삭제될 수 있다(공개 문서) |
| 예상 비용(ESTIMATE, NOT RUN) | microbenchmark: P0-T25 P50 USD 4.6, P1-T04 P50 USD 10(상한 USD 16). P0 dev pilot·sealed P50 USD 427(P10–P90 USD 139–1,372). P1 P50 USD 92(135M급)–399(1.7B급). P1~P4 P50 USD 986–4,080. P5는 둘째 기반과 시간캡슐 retrofit에 따라 P50 USD 4,129–6,123. 이 범위는 실측 전의 추정이며 승인된 상한이 아니다 |
| 무료 planB | host CPU(계약·E2E·소규모 평가. UJ0 종료 gate 1회 P50 약 28.6시간) + 노트북 GPU(12GB, 간헐 연결). P0 층 (ii) 135M급의 dev·sealed와 P1 135M급 학습·readout은 노트북으로 시작할 수 있다(P1 135M급 노트북 합계 P50 약 87.4시간) |
| planB의 품질 저하 | 효율 쪽 손해가 크다: 층 (i) 8B급 readout은 긴 context라 host로 대체할 수 없고(UJ0 종료 gate 하나가 약 1일) 제품 기준선(헤드라인)이 빠져 층 (ii)만 남는다. 1.7B급 기반은 노트북으로 학습할 수 없다. P2 이후는 세션 수가 많아 노트북 환산이 수 주다. 시간에 맞추려고 seed·arm을 줄이면 sealed readout이 INCONCLUSIVE가 되기 쉬워 등급 3 확증이 약해진다. 과학적 내용(실험 설계)은 같다. host 직렬 readout은 호스트 메모리 압박 속에서 한 대를 점유한다 |
| 결정할 것 | (a) P0-T25·P1-T04 microbenchmark 승인 여부와 상한, (b) FCL 전용 키·예산(권장: 클라우드를 쓰기로 하면 전용 키와 상한을 따로 둔다. 공유 잔액에서는 다른 프로젝트 지출이 FCL run을 끊을 수 있고 반대도 가능하다), (c) phase별 클라우드 상한은 microbenchmark 실측 뒤 phase 시작 때 따로 승인(P0 포함, N-11) |

## 10. D-04·D-01·D-12 개정 추천 요약

모두 **OPEN**이며 결정자는 사용자다. 편집안은 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §10에 가리킨다.

**2026-12-03 표시.** 아래 D-04 개정 제안과 D-01·D-12의 비용 숫자는 2026-12-02의 클라우드 경로 기준이다. P0와 P1의 기본 계획은 클라우드 예산이 필요 없으므로(한눈에 보기 7번, §9) 이 제안은 층 O를 열거나 P1을 클라우드로 돌릴 때와 P2 이후에 쓴다.

**D-04 (retrofit 학습·대량 readout의 계산 장소·시간 상한).** 현재 추천은 "T04 실측 뒤 (b)의 시간 상한을 먼저 승인. (c)는 P5 전까지 보류"다. 작업량 추정에 근거해 이렇게 바꿀 것을 제안한다.

- (b) 노트북으로 P1 135M급 개발·T09를 시작하되 시간 상한과 재개(checkpoint) 조건을 승인한다(135M급 노트북 합계 P50 약 87.4시간). 1.7B급은 노트북으로 학습할 수 없다.
- (c)는 두 단계로 나눠 묻는다. ① P0-T25·P1-T04의 소액 microbenchmark(P50 약 USD 4.6 + USD 10, 상한 USD 16)는 지금 승인 요청. ② 학습·readout용 (c)는 microbenchmark로 보정한 **phase별 비용 상한을 phase 시작 때 따로 승인**한다.
- 「P5 전까지 보류」는 근거가 약해 철회를 제안한다. 클라우드가 실질적으로 필요해지는 지점은 P5가 아니라 **P0의 dev pilot(층 (i) 8B급, P50 USD 202)** 이고, 새 phase 정의에서는 P1의 readout과 P2 이후가 그 다음이다.

**D-01 (P1 base model).** 추천 (a) SmolLM2-135M은 바꾸지 않는다. 후보 점검 결과(§6.2)를 근거로 남긴다. D-55와 함께 1.7B급 후보를 계산했고(§6.5), 135M급과 1.7B급의 P1 비용은 P50 USD 92 대 399이다. Granite-4.0-350M-Base·Qwen3.5-0.8B-Base는 P1 후보가 아니라 OPEN 후보다.

**D-12 (두 번째 base model·크기).** 추천(P4 종료 재검토에서 결정)은 바꾸지 않는다. P5의 둘째 기반이 P1~P4의 기반 다음 크기(135M급이면 1.7B급, 1.7B급이면 4B급)라고 가정하면 P5 합계는 P50 USD 4,129(경로 A)·6,123(경로 B)이고 대부분이 시간캡슐 기반 retrofit(§6.6)이다(ESTIMATE). Granite-4.0-350M-Base(한국어·dense·Apache-2.0)는 후보로 남기며 이번에 계산하지 않았다.

### 10-1. 결정 후보와 요약 표

모두 **OPEN**이며 결정자는 사용자다. 번호는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §10의 결정 번호다. 이미 있는 결정과 겹치는 후보는 그 번호(D-46·D-55·D-29·D-47·D-69·N-11)를 쓰고, 이 문서가 새로 낸 후보는 D-73 ~ D-76이다(번호와 정의는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §10-5). 2026-12-03에 다른 문서가 낸 D-78, D-81, D-82는 이 표에 비용 쪽 읽기만 더했다(정의와 선택지는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §10). 아래 D-46, N-11, D-73, D-76 행의 2026-12-03 표시는 기본 계획에서의 영향이다.

| ID | 결정 | 선택지 | 추천 | 비용 발생 | 결정자 |
|---|---|---|---|---|---|
| D-46 | P0 대량 readout의 서빙 방식과 frozen LLM 크기 | (a) HF eager 8B급(P50 USD 427). (b) 서버형 continuous batching(P50 USD 219). (c) 4B급 복제·보조 run(P50 USD 253). (d) 서버형과 4B급(이번에 다시 계산하지 않았다). (e) 서버형 + prefix 캐시(P50 USD 182, 2026-12-02에 더한 선택지) | (b)를 기본 검토하되 「같은 CLI·session 프로토콜·runtime 경로」 동등성(OPEN-11)과 prefix 캐시 효과를 P0-T25에서 확인한 뒤에 정한다. 주 모델은 8B급 유지. **2026-12-03:** 층 O가 선택으로 내려가서 기본 계획에서는 이 결정이 필요 없다. 층 O를 열 때만 위 값을 쓴다 | 있음 | 사용자 |
| N-11 | P0 클라우드 비용 상한과 FCL 전용 키·예산 | (a) P0-T25 실측으로 처리량을 보정한 뒤 phase 상한을 승인. (b) 지금 상한 승인 | (a). 상한 후보는 보정 뒤 P90(P0 USD 1,372). **2026-12-03:** P0와 P1의 기본 계획에는 필요 없다. 층 O를 열 때, 기반을 1.7B급으로 올릴 때, P2 이후에 다시 본다 | 있음 | 사용자 |
| D-29 | 시간캡슐 기반 확보 안 | (a) 공개 모델 사용(P50 약 USD 7). (b) 소형 자체 사전학습(P50 약 USD 3,165, 한 노드 약 5.3일). (c) 중형 자체 사전학습(P50 약 USD 43,496, 한 노드로 비현실적) | (a). (b)(c)는 공개 모델의 마감·누수·라이선스로 ET-3·4가 막힐 때만 | 있음(b, c) | 사용자 |
| D-55 | P1의 기반 크기와 같은 기반 agent 비교의 시점(D-01·D-20과 연결) | (a) 135M급 하나(P1 P50 USD 92, 노트북 가능). (b) 135M급과 1.7B급 병행(P50 USD 485). (c) 1.7B급 하나(P50 USD 399, 노트북 불가). P1~P4 합계 P50: (a) USD 986, (c) USD 4,080 | [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §10의 추천은 (a)다. 이 문서의 계산은 그 추천을 비용 면에서 뒷받침한다(1.7B급은 P1에서 약 4.4배). 같은 기반 agent 비교가 필요하면 P5에서(둘째 기반 1.7B급) | (b)(c)에서 증가 | 사용자 |
| D-47 | 자체 사전학습용 다중 GPU 노드와 월 약정 | (a) 쓰지 않는다. (b) 안 2에서만 4장 이상 노드 1개 | (a). 안 2·3을 택할 때 다시 묻는다 | (b)에서 있음 | 사용자 |
| D-73 | phase마다 앞 phase의 gate를 모두 다시 도는 회귀(UJ0 포함)의 범위와 host 시간 | (a) 매 phase UJ0 전체(세 모델 층, 핵심 6 arm)를 다시 돈다: UJ0 1회 P50 약 28.6시간이 phase마다 더해진다. (b) P0·P1·P6 종료에서만 UJ0 전체, 사이 phase는 층 (ii) 한 모델과 핵심 arm 부분집합. (c) 층 (i)을 회귀에서 뺀다 | (b). 비용은 0이지만 host를 직렬로 점유한다(메모리 압박). 어떤 부분집합이 「앞 phase 시나리오 전부」를 만족하는지는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §6의 회귀 규칙과 맞춰야 한다 **2026-12-03:** 회귀는 층 S만 다시 돈다(docs/18 §9.3, §10.4). 위 UJ0 1회 P50 약 28.6시간은 층 O와 1.7B급 층이 들어 있던 값이고, 기본 계획의 층 S UJ0은 핵심 arm 중간 약 3.8시간이다(docs/18 §8.4). | 없음(host 시간) | 사용자 |
| D-74 | 평가 harness의 세션 병렬·질문 배치 실행과 그 동등성 시험을 P1-T04·T12의 완료 판정에 넣을지(OPEN-11·27) | (a) 넣는다. (b) 넣지 않고 직렬로 센다 | (a). P1~P4 합계의 레버다: 질문 배치를 1로 하면 P50 USD 1,395(135M급 경로)·5,011(1.7B급 경로), 12로 하면 USD 814·3,647 | (b)에서 증가 | 사용자 |
| D-69 | PAPER-0b(ET 절차·benchmark 논문)의 시점과 범위. 정의와 선택지 (a)~(e)는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §10-5가 가지고 이 행은 비용만 더한다 | 가정은 (b)(P4 직후에 ET-0·ET-1·ET-3p 전부): ET 탐색 항목이 P1~P4의 계산에 이미 들어 있어 이 논문만을 위한 추가 계산이 없다. (e)(이월 설계의 run을 P0 직후에 따로 돌려 먼저 낸다): P50 USD 495(P10–P90 USD 162–1,570) | (b). (e)는 P0의 「Melete에 관한 주장 없음」 범위와 가정(D-48 추천안)에서 벗어난다 | (e)에서 있음 | 사용자 |
| D-75 | 시간캡슐 기반 retrofit의 학습 메모리가 80GB를 넘는 문제(P50 약 96GB, P90 약 135GB) | (a) H200 1장 가격으로 계산한다(이 문서의 가정). (b) retrofit layer 비율을 줄이거나 활성 재계산으로 80GB에 맞춘다(질문이 달라진다). (c) 13B급 기반은 제외한다 | (a). 13B급은 H200도 넘을 수 있어 (c)를 함께 본다 | 있음 | 사용자 |
| D-76 | P0-T25와 P1-T04 microbenchmark를 한 번의 인스턴스 묶음으로 승인할지 | (a) 한 번에 승인(준비 비용 한 번 줄임). (b) 따로 | (a). 합쳐 P50 USD 15 안팎이다 **2026-12-03:** 기본 계획에서는 P0-T25와 P1-T04의 클라우드 측정이 없어 이 결정이 필요 없다. 층 O를 열 때 다시 본다. | 있음 | 사용자 |
| D-78 | P0의 참고 층을 구독 agent 제품(층 R)으로 두고 8B 임대 층을 선택으로 내릴지(정의와 선택지는 docs/09 §10, 약관상 위치는 docs/18 §6.5) | docs/09 §10과 docs/18 §12.5의 (a) ~ (c) | (a). 기본 계획의 P0 클라우드 비용이 0이 된다. 층 O를 선택으로 열면 2026-12-02의 값(P50 USD 427)이다 | (a) 구독 한도(금전 비용 없음). 층 O를 열면 있음 | 사용자 |
| D-81 | 제품 한도 근처의 큰 분량 시험(규모 L)과 구독 한도의 하루 상한(정의는 docs/09 §10) | docs/09 §10과 docs/18 §12.5 | 규모 L은 첫 결과를 본 뒤. 규모 L의 양은 논리 입력 token으로 Claude Code 약 55.7M, Codex CLI 약 76.9M이다(ESTIMATE, docs/18 §14.2). 하루 상한의 숫자는 사용자가 정한다 | 구독 한도(금전 비용 없음) | 사용자 |
| D-82 | 로컬 장비 준비: host 설치, 노트북 점유와 전원 설정, Codex CLI의 실험용 설정 폴더(정의는 docs/09 §10) | docs/09 §10과 docs/18 §12.5 | 착수 전에 한 번에 정한다. P0와 P1의 기본 계획은 이 장비로 돈다 | 금전 비용 없음(디스크, 노트북 점유, 전력) | 사용자 |

**D-04·N-11과의 관계.** D-04 개정 추천(위 §10)은 그대로다. P0는 학습이 없지만 클라우드 비용이 가장 먼저 크게 생기는 phase라서 D-04의 「phase 시작 때 따로 승인」 원칙을 P0에도 적용한다(N-11). N-11(FCL 전용 runcrate 키·예산)은 P0에서 더 급하다: 공유 계정에서는 P0의 대량 readout이 다른 프로젝트의 지출과 같은 잔액을 쓴다. **2026-12-03:** 기본 계획의 P0는 클라우드를 쓰지 않으므로 이 문단은 층 O를 열 때만 적용된다.

## 11. OPEN 목록

| ID | 내용 |
|---|---|
| OPEN-1 | 공개 문서(containers)와 상품 정보(vm 164·container 28)가 다르다. VM의 사용자 가시 차이는 미확인. ARCHIVE의 VM 실측(Ubuntu 22.04·driver 570.148.08·Docker `--gpus`)을 재확인하지 않았다 |
| OPEN-2 | `port_mapped`의 의미가 공개 문서에 없다 |
| OPEN-3 | 사용자 정의 Docker 이미지(digest 고정)가 container 상품에서 되는지 미확인 |
| OPEN-4 | 영구 볼륨(10–10,000GB, 0.03 USD/GB-month, `/workspace`, terminate 뒤 유지, 한 번에 한 인스턴스)이 vm 상품에서도 되는지, 입출력 속도. 되면 체크포인트의 2차 사본으로 쓸 수 있다(10GB 볼륨 약 USD 0.3/월) |
| OPEN-5 | API의 자동 종료 필드명. 공개 CLI는 `--max-runtime`(5분–168시간)·`--idle-stop`(5분–24시간)로 같은 기능을 제공한다. API 레퍼런스 페이지는 이번에 읽지 못했다 |
| OPEN-6 | spot 상품의 존재 범위(공개 문서가 개념만 서술). 이 계획은 spot을 쓰지 않는다 |
| OPEN-7 | 데이터 전송·egress 요금은 어떤 공개 문서에도 없다 |
| OPEN-8 | stopped(일시 정지, 자원 유지) 상태의 과금·로컬 디스크 보존 여부. ARCHIVE는 '중지는 terminate뿐'이라고 기록 |
| OPEN-9 | NVIDIA 수치 중 유도치(H100·H200 dense = sparsity/2, B200 per-GPU, 노트북 GPU)·미조회(A100 40GB 대역폭)·미확인(상품 변종, L40 BF16)이 있다. A10·A40·A4000·A5000·L4·V100·GH200·Gaudi2는 비교에서 제외했다 |
| OPEN-10 | 추정의 핵심 가정(forward 지연, write 지연, kappa, MFU, 병렬 process 유효 수)은 모두 미측정이다. T04로 교체한다 |
| OPEN-11 | 대량 readout을 빠르게 하는 배치·병렬 session 실행이 "같은 CLI·같은 session 프로토콜·같은 runtime 경로"와 동등함을 보이는 방법(P1-T12 설계). 단일 session 직렬이면 §6.3의 세션 시간 모델이 시간을 정한다 |
| OPEN-12 | CPU·GPU 장치별 Contract 허용오차(P1-T10 재시작 동등 등)를 어떻게 선언할지 |
| OPEN-13 | 공유 계정에서 잔액 부족 시 인스턴스가 삭제될 수 있다. FCL 전용 키·예산 결정(§9)과 연결 |
| OPEN-14 | seed 수·world 수(D-05), 세계 token 규모(T06), P2 recurrence 학습 규모, P3 시행착오 규모, P4 teacher 크기, P5 token 규모는 가정이다 |
| OPEN-15 | 새 후보 Granite-4.0-350M-Base·Qwen3.5-0.8B-Base와 Titan-Llama pin의 호환(P1-T05에서만 확인), Qwen3 계열(QK-norm)의 pin 호환 |
| OPEN-16 | 이 문서의 표를 만든 계산 스크립트는 저장소에 두지 않았다. 입력·출력 TSV([compute-assumptions.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/compute-assumptions.tsv) 등 16개)만 `research/2026-12-02-roadmap-restructure/`에 있다. 스크립트를 저장소(예: `experiments/compute-plan/`)에 두고 실측으로 갱신할지는 결정 대기(OPEN-24와 같은 항목) |
| OPEN-17 | ARCHIVE 운영 사실(이름 경로 401, terminate만, 월 약정 0–8% 등) 중 스냅샷·공개 문서와 다른 것: 월 약정은 스냅샷 1/3/6/12개월 5/8/11/15%·공개 문서 최대 15%이므로 스냅샷 수치를 쓴다 |

**2026-11-18 갱신 OPEN(2026-12-02 개정으로 고친 것).**

| ID | 내용 |
|---|---|
| OPEN-18 | P0 host 처리량(8B 4-bit GGUF와 1.7B·135M급 HF의 CPU token/s)과 runcrate 8B·1.7B HF 서빙 처리량(prefill MFU, decode 대역폭 효율, 동시 sequence 수)은 모두 가정이다. P0-T25와 microbenchmark로 교체한다. 135M급 host 처리량은 근거 없는 어림이다 |
| OPEN-19 | 선택 arm `np1`(hidden-state 추출·주입)의 hook 비용은 이번 계산에서 행렬의 계획값(호출·token)만 썼고 hook 배수를 따로 쓰지 않았다. llama.cpp의 hidden-state 추출 경로는 확인되지 않았고 HF backend를 전제한다 |
| OPEN-20 | 서버형 continuous batching이 `np0`의 순차 write·`np1`의 hook과 호환되는지, 「같은 CLI·session 프로토콜」 동등성(OPEN-11)을 어떻게 보일지 |
| OPEN-21 | Talkie 13B의 층·hidden 구조를 확인하지 못해 가정했다. GPT-1900 D34는 value embedding 때문에 파라미터 3.29B 중 FLOP에 드는 본체를 약 2.1B로 환산했다(2026-11-18판. 이번 개정에서 이 두 기반의 retrofit·ET 비용은 다시 계산하지 않았다, OPEN-28) |
| OPEN-22 | 4장 이상 노드를 여러 개 묶는 다중 노드 사전학습이 runcrate에서 가능한지(공개 문서 미확인). 오늘 H100은 4장 VM만 있고 8장은 없다. A100 80GB 8장 VM이 대안이다 |
| OPEN-23 | 시간캡슐 기반 모델의 라이선스(TypewriterLM 미명시 등)와 Ranke-4B의 공개 여부는 조사 기록이 다룬다. 비용이 아니라 사용 가능 여부가 ET-3·4의 선결이다 |
| OPEN-24 | 이 절의 계산 스크립트와 TSV를 저장소에 둘지(OPEN-16과 같은 결정) |

**2026-12-02 개정의 OPEN.**

| ID | 내용 |
|---|---|
| OPEN-25 | (해소, 2026-12-02) 2026-11-18판이 남긴 「핵심 재진술에 따른 계산을 추정하지 않았다」는 이번 개정에서 추정했다: HOPE(Sleep) 기준선, Transformer / HOPE(Sleep) / Melete 세 군 비교, 배포 전 학습 비교(TR-1A), agent 방식 대조군(TR-1B). 남은 불확실성은 OPEN-26~32다 |
| OPEN-26 | HOPE 기제 retrofit 학습 token(`p1_tok`)과 Sleep의 규모(`sleep_ep`, `sleep_rl_x`)는 근거 없는 어림이다. HOPE·Sleep 논문의 학습 규모를 옮겨 쓰지 않았다(초록·공개 페이지 수준 확인). P1-T17(재현 수준)·P1-T04로 교체한다. P1 비용의 가장 큰 불확실성이다(§3.4) |
| OPEN-27 | 세션 단위 처리량 가정(`q_batch`, `chunk`, `procs`)과 평가 harness의 질문 배치·세션 병렬 실행의 동등성은 보이지 않았다(OPEN-11의 확장). TR-1A (b)(작은 규모 처음부터 학습, D-52)의 run은 추정하지 않았다 |
| OPEN-28 | 시간캡슐 7.24B급 retrofit의 학습 메모리(P50 약 96GB)가 80GB 카드를 넘는다. H200 가정(D-75). 13B급(Talkie)과 3.3B급(GPT-1900 D34)의 retrofit·ET run은 이번에 다시 계산하지 않았다 |
| OPEN-29 | 1.7B급 후보 모델이 정해지지 않았다(SmolLM2-1.7B-Instruct 또는 Qwen3-1.7B, D-63). 구조는 Qwen3-1.7B의 공개 config로 대표했다. P5 둘째 기반의 4B급도 Qwen3-4B의 값(2026-11-18판 확인)이다 |
| OPEN-30 | host CPU의 135M급 처리량(prefill 600–3,000 token/s, decode 10–40 token/s)과 host 학습 유효 TFLOPS(0.15–0.5)는 근거 없는 어림이다. host gate 벽시계와 노트북 대안의 판단이 이 값에 달렸다 |
| OPEN-31 | Qwen3-8B의 층 수(36)·KV head 수(8)는 이 작업에서 확인하지 않은 가정이다. 긴 context의 KV cache 한도와 attention 보정에만 쓰였다 |
| OPEN-32 | dev 반복 배수(`dev_rep` 1.5 / 2.5 / 4)와 P2 이후의 dev 비율(`dev_over` 0.15 / 0.25 / 0.5)은 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §9.1의 계획 실행 횟수에서 어림했다. dev 반복은 난이도·prompt 조정 횟수이고 dev 상한이 없으면 비용이 늘어난다 |

**2026-12-03 개정의 OPEN.**

| ID | 내용 |
|---|---|
| OPEN-33 | 구독 한도가 token을 어떻게 세는지(cache 읽기의 가중, 5시간 창과 주간 창의 관계)는 공개돼 있지 않다. token을 한도 소비율로 바꾸는 계수는 계정의 플랜에 달린 값이라 이 문서에 적지 않는다. 제품 spike(P0-T42)에서 잰다 |
| OPEN-34 | 노트북의 유효 처리량(prefill·decode token/s, 유효 TFLOPS)을 실측하지 않았다. 노트북에 접속하지 않았다(ARCHIVE). P0의 dev 약 22시간과 sealed 약 38시간, P1의 노트북 기준 약 254시간과 host 기준 약 10시간이 모두 근거 없는 어림에서 나왔다. P0-T25와 P1-T04가 잰다 |
| OPEN-35 | P1의 새 레시피(seed마다 checkpoint 하나, Sleep은 증류만, r = 2 적응 학습 없음, 같은 노출을 받은 Transformer 적응 arm의 학습)로 클라우드 경로의 비용을 다시 계산하지 않았다. 2026-12-02의 P1 값(135M급 USD 44 / 92 / 219, 1.7B급 USD 171 / 399 / 1,025)은 옛 레시피의 값이다. 기반을 1.7B급으로 올리거나 노트북 점유가 상한을 넘을 때만 필요하다 |
| OPEN-36 | P2 ~ P6의 값과 합계는 2026-12-02의 계산이다. P0와 P1의 새 계획이 P2 이후의 계산(같은 기반 Transformer 군 재실행, readout 단위)에 주는 영향은 다시 계산하지 않았다. 한눈에 보기의 합계 근사는 분위끼리의 뺄셈이다 |
| OPEN-37 | OL-1(바깥 loop)의 2차 미분 처리량과 메모리는 실측 전의 보정값이다. 모듈 학습의 어림(base-env-compute.md E3-2, E8-1)을 안쪽 갱신을 통과하는 2차 미분으로 옮기며 처리량을 3배 느리게 보정했고(OL-1 본 학습 기준 약 33.5시간, 1차 근사면 약 9.7시간) 메모리는 약 2.5GB에서 펼친 역전파면 11GB 근처일 수 있다. 이 값은 상한이 아니다. SPK-1 (ii)가 잰다([21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md) §10.1, §10.2, RSK-16) |

**기존 OPEN의 2026-12-03 상태.** 해소된 OPEN은 없다. 아래는 기본 계획에서 해당 범위가 바뀐 것이다.

| ID | 상태 |
|---|---|
| OPEN-11, OPEN-20 | 서버형 continuous batching과 np0·hook의 호환(OPEN-20)은 층 O를 열 때만 해당한다. 질문 배치·세션 병렬의 동등성(OPEN-11)은 층 S와 P1에서도 해당한다(D-74) |
| OPEN-18, OPEN-31 | 8B GGUF와 runcrate 서빙 처리량(OPEN-18), Qwen3-8B의 층 수와 KV head 수(OPEN-31)는 층 O를 열 때만 해당한다 |
| OPEN-26 | HOPE 기제 retrofit 학습 token의 자리를 새 레시피의 OL-1 token(seed당 0.5억 / 1.5억 / 5억)이 대신한다. 클라우드 환산은 OPEN-35 |
| OPEN-29 | 1.7B급 후보는 층 S의 본 행렬에서 빠지고 기반 선택 spike의 확인용이 됐다(docs/18 D-63). P5 둘째 기반의 값은 그대로다 |
| OPEN-30 | host는 8코어 16스레드이고 코어 8개만 쓰는 가정이다(docs/18 §8.4). host의 135M급·360M급 처리량은 여전히 근거 없는 어림이다 |
| OPEN-32 | dev 반복 배수(1.5 / 2.5 / 4)는 층 O의 가정이다. 층 S의 dev 반복은 3 ~ 5회로 어림했다(docs/18 §8.4) |

## 12. 변경 기록

| 날짜 | 변경 | 이유 | 영향 |
|---|---|---|---|
| 2026-11-17 | 이 문서 신설(초안, PROPOSAL/ESTIMATE/NOT RUN) | 사용자 요청: runcrate 클라우드 GPU를 과하지도 모자라지도 않게 쓰는 계획. 판단 기준을 시간당 가격이 아니라 유효 실험 1건의 총비용으로 | 새 문서. [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §10 자원 표·D-04·D-01·D-12·§11 개정안은 별도 편집으로 제안(전부 OPEN) |
| 2026-11-18 | 「2026-11-18 갱신」 표기의 문장·표·절을 더함(스냅샷 갱신, P0·P6 자원 배정, P0 비용, 시간캡슐 기반 확보·retrofit·ET run, PAPER-k 묶음표, 결정 후보 D-46·D-47, OPEN-18~24) | 새 로드맵(P0(NP)–P6(ET), 논문 PAPER-0~6)에 맞춰 계산 자원을 붙임. 사용자 요청: runcrate를 쓰는 실험 계획 포함 | P0·시간캡슐 확보·ET·PAPER-k 비용이 새로 생김. 이 판의 수치는 2026-12-02 개정이 대신한다 |
| 2026-12-02 | 문서를 새 phase 정의(P0(시험대)~P6(ET))로 다시 썼다. 이전 판의 문장을 겹쳐 남기지 않았다(대응은 §3.3). §3 요약·가정 표·민감도, §4 선정 표와 GPU 표를 2026-11-18 가격으로 재작성, §5.2~5.4 배정, §6.3~6.6·6.8·6.10 새 계산(P0 행렬 885행, P1 항목 두 기반, P2~P6 변화분, 세션 단위 readout), §10-1 결정 후보 D-73 ~ D-76과 D-69의 비용, OPEN-25 해소와 OPEN-26~32. 금액 표기를 「USD」·「mUSD」로 바꿨다. TSV 16개를 `research/2026-12-02-roadmap-restructure/`에 두었다 | 결정 D-54·D-49·D-50(USER 2026-12-02)과 이에 따른 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md)·[18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md)의 재편. 2026-11-18판의 OPEN-25가 약속한 재계산 | 모든 phase의 비용·시간 수치가 새 ESTIMATE로 바뀐다(§3.3). 이전 판(커밋 d8f5ccd의 고정 주소): [15-compute-plan.md](https://github.com/jimmylegendary/full-continual-learning/blob/d8f5ccd26804f7bdebb8077f531d19a3c36cc21b/docs/15-compute-plan.md). 어떤 비용도 승인되지 않았고 인스턴스·GPU·유료 API·다운로드는 0회다 |
| 2026-12-03 | P0와 P1의 기본 계획(클라우드 비용 0)을 한눈에 보기, §3.1, §6.4, §6.5의 맨 앞에 더했고 2026-12-02의 추정은 「클라우드로 돌릴 때」·「선택 층 O의 계산」·「클라우드 경로와 2026-12-02의 레시피 가정」으로 남겼다. §0, §3.3, §5.2, §5.4, §6.10, §8, §9, §10, §10-1(D-46, N-11, D-73, D-76의 영향과 D-78, D-81, D-82 줄)을 맞췄다. host를 「16코어」에서 「8코어 16스레드」로 고쳤다. OPEN-33 ~ 37과 기존 OPEN의 상태 표를 더했다. 문서 안의 역할 이름 표기를 「실험 실행자」로 고쳤다. 가격, tier, P2 이후의 값은 바꾸지 않았다 | USER 2026-12-03(U-T19)의 요청과 새 상세 계획([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md), [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md)) | P0와 P1의 기본 계획 비용은 클라우드 0이다. 2026-12-02의 값은 층 O와 클라우드 경로의 추정으로 남는다. 어떤 비용도 승인되지 않았고 인스턴스·GPU·유료 API·다운로드·모델 호출은 0회다 |
| 2026-12-03 | 독립 기술 검토를 반영한 P1 상세 계획([21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md))에 맞춰 P1의 기본 계획 수치를 고쳤다(노트북 기준 약 140에서 약 254시간, host 약 34에서 약 10시간, 시간표의 행 추가). 한눈에 보기 2번과 6번(병목 문장), phase별 비용 표, §3.3, §5.2, §6.5의 시간표와 메모리 표, OPEN-34 ~ 35를 맞췄고 OPEN-37을 더했다. 클라우드로 돌릴 때의 2026-12-02 값은 바꾸지 않았다 | 독립 기술 검토를 반영한 [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md)의 개정 | 노트북 점유가 P1의 가장 큰 기계 시간이다. 구현, 학습, 실험, 비용 지출은 0회다 |
| 2026-12-03 | 구독 한도 소비율(%p)과 환산 계수의 값을 뺐다(계정에 달린 값이라 공개 문서에 적지 않는다. 층 R의 양은 논리 입력 token으로 적는다). 기반 선택 실험의 항목 이름, 2026-12-02판의 층 이름과 P0-T25의 옛 뜻에 표시를 더했다 | 독립 검토(원문 충실도, 문서 간 정합)의 지적([2026-12-03-p0-p1-plan.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan.md) §10) | 한도 예산은 제품 확인 실험(P0-T42) 뒤에 사용자에게 따로 보고한다 |
| 2026-12-23 | 머리에 「2026-12-23 주석」을 더했다(노트북을 쓰지 않는다는 것과 승인된 첫 구간의 상한). 추정 본문은 다시 계산하지 않았다 | 사용자의 2026-12-08 지시와 2026-12-23 승인([2026-12-08-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-08-discussion.md), [2026-12-23-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-23-discussion.md)) | 노트북에 배정한 실행과 「클라우드 비용 0」은 유효하지 않다. 새 장비의 추정은 첫 실측 뒤에 적는다 |

# 20. Melete의 변할 수 없는 핵심과 설계 정합

**상태 라벨:** §2의 핵심 항목의 내용은 **USER**다(원문과 위치: [2026-12-02-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-02-discussion.md)). 사용자가 「변할 수 없는 핵심」이라고 밝힌 내용이다. 항목으로 나누고 번호를 붙인 것은 작성자의 정리다. 그 밖의 용어 대응, 정합 판정, 시험 설계 초안, HOPE 위의 구현 대응, 로드맵 영향은 **PROPOSAL**과 **OPEN**이다. 구현·학습·실험은 **NOT RUN**이다. 비용은 이 문서가 다루지 않는다(계산 계획이 가진다). 문헌 사실은 확인한 수준을 적었다(**LITERATURE**). 작성: 2026-12-02. 2026-12-03에 §4, §5.2, §6, §7.4, §8, §9에 보충을 더했다. 원문 정리인 §2의 핵심 표는 바꾸지 않았다.

## 한눈에 보기

**무엇인가.** 사용자가 2026-12-02에 Melete의 핵심을 다시 밝혔다. 이 문서는 그 핵심을 항목으로 고정하고, 지금까지의 설계 문서가 그 핵심과 맞는지 대조한 결과와 고친 곳을 적는다. 이 문서의 §2는 다른 설계 문서보다 우선한다. 어긋나면 §2를 따르고 그 문서를 고친다.

**이름.** 이 문서에서 Melete는 이 저장소가 만들려는 하나의 통합 모델(System ONE)의 이름으로 읽는다. 사용자가 2026-11-22와 2026-12-02의 원문에서 Transformer, HOPE와 나란히 비교하는 모델의 이름으로 썼기 때문이다. 사용자가 둘이 같다고 직접 말한 것은 아니다(N-1, 확인 필요).

| 핵심 (USER 2026-12-02) | 한 줄 | 지금까지의 설계와의 관계 |
|---|---|---|
| CORE-1 학습 방식 | schema based learning. schema를 동화로 쓰고 조절로 고친다 | 구조는 있었다. 용어가 다르게 붙어 있어 고쳤다(§3) |
| CORE-2 목표 | inductive bias를 극대화해, 평균 추론 함수로는 닿지 못하는 극단의 방향과 경험을 배운다. 직관(매우 강한 주관)을 요구하는 시험의 통과가 목표다 | 헌장 4층의 「유용한 편향」과 아인슈타인 테스트 설계는 있었다. 목표 문장으로는 없었다. 헌장에 올렸다 |
| CORE-3 시험 2 track | 쉬운 시험(학습 한계의 확장)을 먼저, inductive bias 시험(Einstein test류)을 그 뒤에 | 순서와 이름이 없었고 쉬운 시험의 일부가 빠져 있었다. §5에 초안을 썼다 |
| CORE-4 schema store | 추론 때 활성화되는 weight를 모아 schema로 정의하고, 늘어나는 schema를 외부 DRAM에 내렸다가 가져다 쓴다 | offload·version·재적재는 있었다. weight로 정의한다는 점과 DRAM 계층은 없었다 |
| CORE-5 context switch | context에 맞는 schema를 찾는다. 찾으면 동화 또는 조절, 못 찾으면 모른다고 밝히고 되묻는다 | 경로와 판정은 있었다. 못 찾았을 때 되묻는 행동은 흩어져 있었다 |
| CORE-6 system 1/2 통합 추론 | 빠른 판단과 깊은 판단을 한 모델에. loop 수와 depth를 동화·조절·형성에 따라 바꾼다 | 빠르기의 순서는 맞는다. 동화에서 loop와 depth를 줄이는 것은 첫 학습 단계의 설계에 없다 |
| 출발점 (USER 제안) | HOPE(Sleep 포함)에서 시작해 위 기제를 얹는다 | 대조 당시의 로드맵은 Sleep과 schema 외부화를 뒤 단계에 두었다. §7의 재편안이 같은 날 승인돼(D-54) 로드맵을 다시 썼다 |

이 문서는 두 track을 TR-1(쉬운 시험), TR-2(inductive bias 시험)로 부른다(§5).

**이 표의 기준 시점.** 「지금까지의 설계와의 관계」 칸과 §4의 대조표는 재편 전의 설계(커밋 d8f5ccd)를 대조한 결과다. 그 뒤의 재편은 [2026-12-02-roadmap-restructure.md](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure.md)에 기록했고, 지금의 phase 정의는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md)가 가진다.

**2026-12-02에 정해진 것 (USER).** 로드맵을 §7의 재편안으로 다시 쓴다(D-54). 무학습 단계 P0(2026-11-18판의 P0(NP))는 추론 시점 비교의 시험대와 Transformer 방식 대조군을 완성하는 단계로 다시 정의한다(D-49). 「HOPE에서 시작」은 pretrained 소형 모델에 HOPE의 기제와 Sleep을 얹는 것을 주 경로로 한다(D-50). CORE-2의 읽기와 로컬 링크의 절대 경로 표기도 정해졌다. 남은 결정은 §8에 있다.

## 1. 지위와 근거 표기

- **USER:** §2의 항목의 내용. 원문은 출처 기록의 블록에 글자 그대로 있고 여기서는 풀어 썼다. 번호(CORE-n), CORE-3을 3a·3b·3c로 나눈 것, 출발점을 따로 둔 것, 문장 다듬기는 작성자의 정리(PROPOSAL)다. 뜻이 갈릴 수 있는 곳은 OPEN으로 표시했다.
- **PROPOSAL:** §3 이후의 대응, 판정, 설계 초안, 재편안. 사용자가 확정한 것이 아니다.
- **LITERATURE:** HOPE, Sleep, MoR, MoD에 관한 서술. 근거는 [catalog.tsv](/home/jimmy/repos/full-continual-learning/references/catalog.tsv)의 A01·A02·A03·A08·A09와 기존 문서의 정리이고, 2026-12-02의 공개 구현 조회는 검색 요약 수준이다(§6.1).
- **이전 사용자 진술과의 관계:** 헌장 [01-intent-and-charter.md](/home/jimmy/repos/full-continual-learning/docs/01-intent-and-charter.md)의 U01–U12, U-T07(익숙하면 바로 답, 덜 익숙하면 rapid learning 뒤 답, 더 낯설면 더 깊은 loop), 2026-11-16의 CRUD 진술, 2026-11-22의 Ali 지적과 A/B/C 실험 제안은 그대로 유효하다. 이번 핵심은 그것들을 묶는 고정점이다.
- **이 문서가 하지 않는 것:** phase 정의와 비용을 정하지 않는다. phase 정의는 로드맵이, 비용은 계산 계획이 가진다. §7의 재편안은 2026-12-02에 승인돼 그 두 문서에 반영됐다.

## 2. 핵심 항목 (USER 2026-12-02)

| ID | 항목 | 내용 |
|---|---|---|
| CORE-1 | 학습 방식 | schema based learning이다. assimilation(동화)과 accommodation(조절)의 방식으로 schema를 쓰고 고친다 |
| CORE-2 | 목표 | inductive bias를 극대화한다. 평균 추론 함수로는 도달할 수 없는 극단의 방향과 경험을 학습한다. 목표는 Einstein test 같은 시험의 통과다. 원문의 구절은 「einstein test와 같은 직관, 즉 매우 강한 주관인데 해당 주관이 inductive bias로 인과를 가지고 형성된 schema를 요구하는, 이런게 있으면 통과 될거라 생각하는 test」다. 직관은 매우 강한 주관이다. 시험이 요구하는 것은 그 주관이 인과를 가지고 형성된 schema다(읽기는 USER 2026-12-02 결정: 「그 주관이 인과를 가지고 형성된 schema를 시험이 요구한다」) |
| CORE-3 | 시험 2 track | 쉬운 시험을 먼저 하고, 그 뒤에 inductive bias를 평가할 수 있는 시험(Einstein test나 그와 비슷한 시험을 찾거나 만든다)을 한다 |
| CORE-3a | 쉬운 시험의 뜻 | 지속학습의 목표 가운데 하나는 모델의 지능과 지식을 효율적으로, 간섭 없이 넓히는 것이다. 정해진 분량의 정보를 가지고 이것을 잰다. 모델 학습 자체의 한계를 넓힐 수 있는지의 시험이며 더 쉽고 직관적이다 |
| CORE-3b | 쉬운 시험 1: 배포 전 | 배포 전(pretraining, post-training 등의 시점)에 그 정보를 학습시킬 때 Transformer와 Melete의 차이를 본다 |
| CORE-3c | 쉬운 시험 2: 추론 시점 | Transformer는 주어진 정보를 세 방식으로 쓴다. (a) 그대로 다 쓰기 (b) compaction으로 쓰기 (c) agent를 써서 file, RAG 등으로 효율적으로 나눠 쓰기. 이때 LLM 호출 수, 호출마다의 context 길이, e2e 시간, 총 사용 token, 과제 달성 정도를 잰다. Melete는 주어진 정보를 시간축으로 그냥 계속 넣고 마지막에 과제를 요청한다. 과제 달성 정도와 e2e 시간을 비교한다 |
| CORE-4 | 기제 1: schema store | 모델이 추론할 때 활성화되는 weight를 어떤 방식으로 모아 schema로 정의한다. 서로 다른 schema는 시간에 따라 단조 증가한다. 이 schema를 외부 DRAM으로 offload하고 가져다 쓴다 |
| CORE-5 | 기제 2: context switch | 주어진 context에 맞는 schema를 찾는 과정이다. (a) 맞는 schema를 찾았고 더할 정보가 없다: 동화로 추론한다. (b) 맞는 schema를 찾았고 더할 정보가 있다: 조절로 schema를 online update한다. (c) 맞는 schema를 찾지 못했다: AI가 잘 알지 못한다고 밝히고, 가장 비슷한 schema를 바탕으로 추론해 「혹시 이런 것을 말하는 것이냐」고 되묻는다. 주어진 문맥에 익숙해지고 학습할 기회를 사용자에게 요구하는 상황을 만든다 |
| CORE-6 | 기제 3: system 1/2 통합 추론 | system 1의 빠른 판단과 system 2의 느리고 깊은 판단을 통합한다. looped transformer(mixture of recursion)와 mixture of depth의 개념을 구현하는 데서 출발할 수 있다. 동화로 판단되면 loop와 depth가 적은 빠른 판단이고, 조절이 그다음으로 빠르며, schema matching이 실패해 schema formation이 필요한 상황이 가장 느리다. 그때 어떻게 판단하고 forward pass를 어떻게 할지는 해 보면서 정한다. 근간으로 schema formation의 뇌과학 이론을 참고할 수 있다 |

**출발점 (USER 2026-12-02, 핵심 선언 뒤에 덧붙인 제안).** 시작은 HOPE(「model needs sleep」 포함)로 하고, HOPE에 위 기제를 적용하는 방식으로 시작해 볼 수 있다.

## 3. 용어 정렬

사용자의 용어와 지금까지 문서가 쓴 이름을 맞춘다. 이름이 어긋난 곳은 사용자 용어를 따른다.

| 사용자 용어 | 뜻 (CORE-5) | 지금까지 문서의 이름 | 조치 |
|---|---|---|---|
| 동화 (assimilation) | 맞는 schema를 찾았고 더할 정보가 없다. schema를 그대로 써서 추론한다 | 판정 read, 경로 fast | 이름을 병기한다 |
| 조절 (accommodation) | 맞는 schema를 찾았고 더할 정보가 있다. 그 schema를 online update한다 | 판정 update, 경로 learn, feature BF-E1 「online rapid learning(in-place update)」 | 문서들은 accommodation이라는 이름을 「분기·create」에 붙여 왔다. 사용자 정의와 달라서 고쳤다 |
| 형성 (schema formation) | 맞는 schema를 찾지 못했다. 가장 느린 판단이고, 되묻고, 학습 기회를 얻어 새 schema를 만든다 | 판정 create와 branch, 경로 deep, 경로 hold의 일부, feature BF-E2 「accommodation(분기·create)」 | BF-E2의 이름을 「schema formation(분기·create)」으로 바꿨다 |
| context switch | context에 맞는 schema를 찾고 위 셋 가운데 하나로 가는 과정 | context gating(BF-B3), 인식 신호(BF-C1), 경로 선택(BF-C2), 생명주기 판정(BF-B4) | 묶음 이름으로 병기한다 |
| schema store | schema의 정의, 증가, offload, 재적재 | fast·slow 기억(BF-B1·B2), version(BF-B5), offload/reload(BF-G2), 보존 예산(BF-G4), [07-state-and-storage.md](/home/jimmy/repos/full-continual-learning/docs/07-state-and-storage.md)의 residency | 묶음 이름으로 병기하고 정의를 보강한다(§6.3) |
| system 1/2 통합 추론 | 한 모델 안의 빠른 판단과 깊은 판단 | 반복 계산과 깊이(BF-D2), 사고 중 재선택(BF-D3), 예산과 halting(BF-C3), 헌장 U05·U08 | 그대로 둔다 |

세 경우와 경로의 대응은 다음과 같다. U-T07의 세 갈래와 같은 순서다.

| 경우 | 사용자 용어 | 판정 | 경로 | 빠르기 (CORE-6) |
|---|---|---|---|---|
| (a) 찾았고 더할 정보 없음 | 동화 | read | fast | 가장 빠르다. loop와 depth가 적다 |
| (b) 찾았고 더할 정보 있음 | 조절 | update | learn | 그다음으로 빠르다 |
| (c) 찾지 못함 | 형성 | 먼저 되묻기(hold). 그 뒤 create로 잇는 것은 제안이다 | deep | 가장 느리다 |

- **branch의 자리 (PROPOSAL).** 사용자의 세 경우에는 branch가 없다. 문서가 제안한 판정이다(D-25). 형성의 한 방식으로 둔다. 가장 비슷한 schema에서 갈라 새 schema를 만드는 것이며, (c)의 「가장 비슷한 schema를 바탕으로 추론」과 이어진다.
- **hold의 자리 (PROPOSAL).** 지금까지 hold는 근거가 부족할 때의 보류였고 되묻기는 BF-D4(응답 형성과 불확실성 표현)에 있었다. (c)의 정식 행동으로 올린다. 따라서 BF-D4는 핵심의 일부가 되고(D-24), 규칙형 controller에도 처음부터 이 갈래가 있어야 한다(D-21).
- **create와의 관계 (N-4).** 이번 진술이 (c)에 대해 말한 것은 둘이다. 못 찾았을 때 모른다고 밝히고 되묻고 학습 기회를 요구한다는 것, 그리고 schema matching이 실패한 상황이 schema formation이 필요한 상황이며 가장 느린 판단이라는 것이다. 되묻기 뒤에 학습 기회를 얻어 새 schema를 만든다(create)는 순서는 작성자의 제안(PROPOSAL)이다. 2026-11-16의 「못 찾으면 create」와 잇기 위한 읽기다. create의 트리거를 검색 실패로 볼지 구조적 새로움으로 볼지(N-4)는 그대로 열려 있다.

## 4. 정합 대조표

판정은 네 가지다. 일치(그대로 맞는다), 부분(구조는 있으나 빠진 것이 있다), 용어 충돌(같은 말을 다르게 썼다), 순서 차이(있으나 놓인 단계가 다르다).

| 핵심 | 지금까지의 설계에서 해당하는 곳 | 판정 | 조치 |
|---|---|---|---|
| CORE-1 동화·조절 | 경로 fast / learn / deep / hold와 판정 read / update / branch / create([16-ideal-blueprint.md](/home/jimmy/repos/full-continual-learning/docs/16-ideal-blueprint.md) §2), 헌장 U03·U04, U-T07 | 용어 충돌 | docs/16의 BF-E1·BF-E2 이름과 docs/19의 논문 제목·주장 문구를 고쳤다. docs/09의 본문은 그대로 두고 머리 주석으로 읽는 법을 적었다 |
| CORE-2 목표 | 헌장 4층 「경험은 유용한 편향을 만든다」, 가설 H-DISCOVER, [17-einstein-test.md](/home/jimmy/repos/full-continual-learning/docs/17-einstein-test.md), 2026-11-22 기록의 C Bias | 부분 | 헌장에 §2-1을 더해 목표 문장을 올렸다. 「평균 추론 함수 대비」를 재는 지표는 없어서 §5.4에 후보를 적었다(OPEN) |
| CORE-3 2 track | 효율 시험(suite S-A, H-SAMPLE·H-COMPUTE)과 ET를 모든 단계에 나란히 둠. 2026-11-22 기록의 A·B·C | 순서 차이 | §5에 track 이름과 순서를 정했다. ET를 언제부터 판정 대상으로 둘지는 D-48 |
| CORE-3b 배포 전 비교 | [13-schema-decomposition-and-interference.md](/home/jimmy/repos/full-continual-learning/docs/13-schema-decomposition-and-interference.md)의 실험 A·B·C, 2026-11-22 기록 §2의 공통 checkpoint 주의 | 부분 | 명시된 시험이 없었다. §5.3에 초안을 썼다 |
| CORE-3c 추론 시점 비교 | [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md)의 대조군(전체 이력, 요약 기억, dense RAG)과 호출·token·저장 장부, 2026-11-22 기록의 A1·A2·A3 | 부분 | agent 방식의 대조군, 호출마다의 context 길이와 e2e 시간, 「마지막에 과제」 형식이 없었다. §5.2에 초안을 썼다 |
| CORE-4 schema store | 헌장 U10, docs/07의 residency와 offload, BF-B2·B5·G2·G4, 2026-11-16의 low rank expert | 부분, 순서 차이 | 「활성화되는 weight의 모음」이라는 정의와 DRAM 계층이 없었다. 로드맵은 외부화를 P4에 둔다. 정의 후보는 §6.3, 순서는 §7 |
| CORE-5 context switch | 헌장 U09, [05-integrated-architecture.md](/home/jimmy/repos/full-continual-learning/docs/05-integrated-architecture.md) §4의 문맥 head, BF-B3·C1·C2, BF-D4 | 부분 | 세 경우를 정식 정의로 올렸다. (c)의 되묻기를 hold와 BF-D4에 연결했다 |
| CORE-6 system 1/2 | 헌장 U05·U08, docs/05 §7–§9, 규칙형 controller v0(fast는 쓰기 없이 r=1, learn은 쓰기 뒤 r=1, deep은 쓰기 뒤 r=2), P2의 깊이 격자 | 부분 | 빠르기의 순서(동화, 조절, 형성)는 맞는다. 그러나 controller v0에서 fast와 learn은 loop 수가 같고 depth를 줄이는 장치(mixture of depth)는 P2 이후에 있다. 동화에서 loop와 depth가 모두 적다는 정의에는 아직 못 미친다. 형성 때의 forward pass는 사용자도 열어 둔 항목이다(OPEN). 2026-12-03: P1 상세 계획의 system 1/2 v0는 깊이를 줄이지 않고 어려운 경우에 계산을 더한다(D-84, [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md) §3.6) |
| 출발점 HOPE(+Sleep) | docs/05의 USER 최종 방향(sequence layer를 Titan-Llama 계열로, FFN을 CMS로, Sleep으로 통합), 로드맵 P1(Titans식 기억과 CMS 분기), Sleep은 P4 | 순서 차이 | 재료는 같다. Sleep과 schema store를 첫 학습 단계로 당기는 재편안을 §7에 썼다(D-54) |

**그대로 유효한 것.** 하나의 통합 모델(U05), continuous latent schema 우선, 생성물과 관측의 분리, 같은 예산의 대조군 의무, 결과 등급과 문구 규칙, 판정 기준을 미리 봉인하는 절차, 점진적 해상도 규칙. 이번 핵심은 이것들을 바꾸지 않는다.

**읽는 법이 생긴 것.** 「melete」가 무엇을 가리키는지(N-1)는 사용자의 용례로 보아 비교 대상인 통합 모델의 이름으로 읽는다. 별도의 Melete 신경 기억 실험까지 포함하는지는 이번 진술이 답하지 않았다(확인 필요).

## 5. 두 track의 시험 (PROPOSAL)

track 이름은 TR-1(학습 한계의 확장), TR-2(inductive bias)로 쓴다. 이름은 작성자가 붙였고, 로드맵 작업 번호(T01 등)와 겹치지 않게 하려는 것이다. 핵심 항목과는 이렇게 대응한다. TR-1은 CORE-3a이고, 그 안에서 TR-1A가 배포 전 비교(CORE-3b), TR-1B가 추론 시점 비교(CORE-3c)다. TR-2는 CORE-3이 말한 둘째 track이며 CORE-2의 목표를 재는 시험이다. 아래에서는 초안이 더 구체적인 TR-1B를 먼저 쓴다.

### 5.1 2026-11-22 A/B/C와의 대응

| 2026-12-02 | 2026-11-22 ([2026-11-22-ali-abc-evaluation.md](/home/jimmy/repos/full-continual-learning/research/2026-11-22-ali-abc-evaluation.md)) | 관계 |
|---|---|---|
| TR-1 쉬운 시험 | A Basic: 같은 정보에서의 성능(A1), turn 비용(A2), 기준선이 무너진 뒤의 유지(A3) | 같은 질문이다. 12-02가 시점의 구분(배포 전, 추론 시점), Transformer의 사용 방식 3종, 재는 값 5개, Melete 쪽 절차를 더했다 |
| (기제의 증거) | B Schema: environment와 knowledge의 pair | 12-02는 언급하지 않았다. 그대로 유효하다. TR-1에서 이득이 나왔을 때 그 원인이 schema인지 가르는 시험이다 |
| TR-2 inductive bias 시험 | C Bias: Einstein test류, trajectory | 같은 질문이다. 설계는 docs/17이 가진다 |

- **세 군.** 2026-11-22의 사용자 제안은 Transformer / HOPE(Sleep) / Melete의 세 군이다. 12-02의 TR-1 서술은 Transformer와 Melete만 말한다. HOPE(Sleep)는 Melete의 출발 기반이자 중간 대조군으로 계속 둔다(PROPOSAL).
- **정보·계산·저장의 장부.** 2026-11-22 기록 §3의 계약(고유 경험 수, 학습 노출량, 추가 감독, 내부 생성, 계산, 저장을 따로 적는다)을 TR-1에 그대로 쓴다.

### 5.2 TR-1B 추론 시점 시험 (CORE-3c)

**재료.** 정해진 분량의 정보 D(시간순 조각 d_1 … d_T), D를 알아야 풀리는 마지막 과제 묶음 Q, 채점기.

| 군 | 정보를 쓰는 방식 | 재는 값 (USER) |
|---|---|---|
| Transformer (a) 그대로 다 쓰기 | D 전체와 과제를 한 번에 context에 넣는다. context 한도를 넘는 분량은 「불가」로 기록한다 | LLM 호출 수, 호출마다의 context 길이, e2e 시간, 총 사용 token, 과제 달성 정도 |
| Transformer (b) compaction | D를 순서대로 읽으며 요약을 갱신하고, 마지막에 요약과 과제를 준다 | 위와 같음 |
| Transformer (c) agent | 도구(file 읽기·쓰기·검색, RAG)를 가진 agent가 D를 file과 색인으로 나눠 두고 과제 때 찾아 쓴다 | 위와 같음 |
| Melete | d_1 … d_T를 시간순으로 그대로 넣는다. 넣는 동안 online으로 학습한다. 마지막에 과제만 준다 | 과제 달성 정도, e2e 시간 |

사용자 정의에 더하는 제안은 다음과 같다(PROPOSAL, 값은 정하지 않았다).

- **e2e 시간의 경계.** Melete는 정보를 넣는 동안 학습 비용을 쓴다. 정보 투입 구간과 과제 구간을 따로 재고 둘 다 보고한다. 사용자의 「e2e time」이 투입을 포함하는지는 확인이 필요하다(D-53).
- **Melete 쪽 장부.** 사용자가 든 두 값 말고도 투입 중의 계산, Sleep 비용, store의 증가량, offload와 재적재 지연을 적는다. 비교가 한쪽에만 유리하게 읽히지 않게 하려는 것이다.
- **분량의 축.** D의 크기를 여러 단계로 둔다(context 한도 안, 한도 근처, 한도 초과). 어느 분량에서 어느 방식이 무너지는지가 결과다. 무너지는 지점은 결과이지 실험 종료 기준이 아니다(2026-11-22 기록 A3).
- **과제의 종류.** 단순 회수, 여러 조각의 결합, 나중 정보가 앞 정보를 고친 경우, 구조가 같은 새 사례. 한 점수로 섞지 않는다.
- **같은 기반.** Transformer 군의 모델과 Melete의 기반은 같은 checkpoint로 맞춘다. HOPE(Sleep) 군은 Melete와 같은 절차(시간순 투입 뒤 과제)로 돈다.
- **무학습 단계와의 관계.** (a)(b)(c)는 학습이 필요 없다. 대조 당시 docs/18의 P0(NP)에는 전체 이력 arm(= a), 요약 기억 arm(= b), dense RAG arm(c의 일부)이 있었고, agent 방식 arm, 호출마다의 context 길이와 e2e 시간 지표, 「마지막에 과제」 형식이 빠져 있었다. 비모수 schema 기억 arm은 frozen Transformer가 외부 기억을 쓰는 방식이므로 (c) 계열의 가장 강한 대조군으로 읽을 수 있다. 사용자가 D-49를 정한 뒤 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md)를 이 시험대를 완성하는 단계(P0(시험대))로 다시 썼다. 이 절의 초안보다 그 문서의 정의가 우선한다.
- **참고선(2026-12-03, PROPOSAL).** 구독으로 쓰는 agent 제품(Claude Code, Codex CLI)을 같은 시험대에서 돌려 날짜와 버전이 붙은 참고선(층 R)으로 두고, 통제된 비교는 같은 기반의 소형 모델 층(층 S)에서만 한다([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §6.1). 사용자의 물음(「우리 지금 사용중인 여러 agent들(codex, claude, agy)써서 해보면 되는거 아님?」)을 제안으로 읽은 것이고 결정 후보 D-78이다.

### 5.3 TR-1A 배포 전 시험 (CORE-3b)

같은 정보 D를 배포 전에 학습시킨다. Transformer와 Melete의 차이를 본다.

| 항목 | 초안 (PROPOSAL) |
|---|---|
| 비교 조건 | 같은 초기 상태에서 D를 학습시킨다. Transformer 쪽은 전체 미세조정과 강한 변형(low-rank 적응, replay)을 둔다. Melete 쪽은 자기 학습 방식(시간순 경험)으로 D를 겪는다 |
| 재는 값 | D에 대한 과제 달성, D를 배운 뒤 기존 능력의 변화(간섭), 학습에 든 노출량과 계산, D의 분량을 늘릴 때의 곡선 |
| 주의 | 공통 checkpoint 위의 추가 학습 효율과 전체 사전학습 효율은 다른 주장이다(2026-11-22 기록 §2). 어느 쪽을 말하는지 결과마다 밝힌다 |
| 열린 것 | 「pretraining 시점」을 작은 규모의 처음부터 학습으로 실제 비교할지, post-training 비교만 할지(D-52) |
| 기존 문서의 접점 | docs/13의 실험 A(간섭 분리)와 C(용량), [14-schema-lifecycle-crud-and-joint-paper.md](/home/jimmy/repos/full-continual-learning/docs/14-schema-lifecycle-crud-and-joint-paper.md)의 연속 갱신 실험 |

### 5.4 TR-2 inductive bias 시험 (CORE-2, CORE-3)

- **설계의 소유.** docs/17의 경험 조건부 발견 시험(ET)과 사다리 ET-0~ET-4가 TR-2의 설계다. 2026-11-22 기록 §6의 보완(공통 관측과 능동 실험의 구분, trajectory의 감독 수준)도 그대로 쓴다. 이번 핵심으로 ET의 정의를 바꾸지 않는다.
- **이번 핵심이 더한 관점.** 사용자는 이 track을 「inductive bias를 평가 가능한」 시험이라고 했고, 직관을 매우 강한 주관이라고 했으며, 그 시험이 요구하는 것은 그 주관이 인과를 가지고 형성된 schema라고 했다(CORE-2, 읽기는 같은 날 사용자가 정했다). 그래서 이 시험이 재려는 것을 inductive bias로 읽고 발견은 그 결과로 본다. 이 읽기는 작성자의 해석이다.
- **지표의 공백 (OPEN).** 「평균 추론 함수로는 닿지 못한다」를 재려면 평균과의 거리가 필요하다. 후보는 셋이다.

  | 후보 지표 | 뜻 | 지금 설계에 있는가 |
  |---|---|---|
  | 이탈 | 같은 probe에서 기반 모델(경험 stream 없음)의 답과 얼마나 다른가 | 없다. 대조 stream CS0의 곡선을 기준선으로 쓰면 잴 수 있다 |
  | 인과 | 그 이탈이 대조 stream에서는 생기지 않고 핵심 입력을 빼면 줄어드는가 | 있다(대조 stream CS1–CS4, 핵심 입력 제거) |
  | 적중 | 이탈한 방향의 답이 stream에 없던 새 상황에서 맞는가 | 있다(발견 수준 L4) |

- **해석과의 관계.** docs/17의 「입력」 해석 둘(경험을 받는 학습자 L, 대화하는 동반 AI C) 가운데, 시스템 자신이 경험으로 주관을 형성한다는 이번 진술은 L과 더 잘 맞는다. 사용자가 D-30을 확정한 것은 아니다.
- **순서.** TR-2는 TR-1 뒤다. ET 사다리의 얇은 단을 앞 단계에 두는 것은 도구 준비로 유지하되, 판정 대상으로 삼는 시점은 D-48이다.

## 6. 기제를 HOPE 위에 얹는 대응 (PROPOSAL)

### 6.1 재료의 현황 (LITERATURE)

| 재료 | 저장소가 아는 것 | 2026-12-02 조회 (검색 요약 수준, 1차 확인 아님) |
|---|---|---|
| HOPE | Nested Learning 논문의 구조(catalog A02). 자기 수정 sequence model과 갱신 빈도가 다른 CMS의 결합. 레벨과 갱신 빈도는 설계 때 고정이고 schema, 동화, 조절 개념은 없다(docs/05 §1) | 저자나 소속 기관의 공식 코드와 가중치를 찾지 못했다. 커뮤니티 재현이 몇 건 있으나 코드, 라이선스, 충실도는 확인하지 않았다 |
| Sleep | 「Language Models Need Sleep: Learning to Self-Modify and Consolidate Memories」(catalog A03). 2026-11-22 기록은 이 논문의 표에 Transformer에 Sleep을 적용한 조건도 있다고 정리했다. Sleep은 HOPE 전용이 아니다 | 공식 코드를 찾지 못했다. 제목이 비슷한 다른 논문(「Do Language Models Need Sleep?」)이 있어 구분해야 한다 |
| loop와 depth | Mixture-of-Recursions(A09, 저자 코드 있음), Mixture-of-Depths(A08), looped Transformer(A06) | 조회하지 않았다 |

공식 구현이 없으면 HOPE(Sleep) 군은 논문을 보고 다시 만든 것이다. 어느 부분을 옮겼는지(재현 수준)를 결과마다 밝힌다(2026-11-22 기록 §2).

**2026-12-03 보충(본문 전체, [hope-sleep-sources.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/hope-sleep-sources.md) B3-1, B4-5).** HOPE 논문이 pretrained 모델(Llama 계열 3B·8B)에 쓴 것은 attention을 유지하고 MLP를 CMS로 바꾼 형태(Hope-Attention)뿐이고, 자기 수정 Titans는 처음부터 학습한 실험에만 있다. Sleep 논문에서 지식 주입 효과의 대부분은 Dreaming에서 나온다.

### 6.2 기제와 HOPE의 대응

| Melete 기제 | HOPE(Sleep)에 이미 있는 것 | 더해야 하는 것 | 기존 문서의 자리 |
|---|---|---|---|
| schema store (CORE-4) | 추론 중에 갱신되는 기억 weight, 갱신 빈도가 다른 여러 level | context마다 활성화된 weight 묶음을 단위로 잘라 key를 붙이고, 내리고(DRAM), 다시 올리는 것. 늘어나는 store의 색인 | BF-B1·B2·B5, BF-G2·G4, docs/07 |
| context switch (CORE-5) | 없다 | context의 서명으로 store를 조회하고, 세 경우를 판정하고, 맞는 schema를 올리는 것. 못 찾았을 때의 되묻기 | BF-B3, BF-C1·C2, BF-D4, docs/05 §4 |
| system 1/2 (CORE-6) | 고정된 깊이 | 세 경우에 따라 loop 수와 depth를 바꾸는 것(MoR, MoD) | BF-D2·D3, BF-C3, docs/05 §7–§9 |
| Sleep | 단기 기억을 장기 parameter로 옮기는 단계 | 늘어나는 store의 정리와 병합에 연결하는 것 | BF-E3, BF-G4 |

**2026-12-03 보충(본문 전체, [hope-sleep-sources.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/hope-sleep-sources.md) B9-22, B5-7).** 위 표의 「추론 중에 갱신되는 기억 weight」는 자기 수정 Titans에는 맞고, CMS 수준을 추론 시점에 갱신해 평가했는지는 명시 없음이다. Titan-Llama는 신경 기억 모듈이 먼 정보의 유일한 통로일 때 회수가 매우 낮다고 보고한다(부록 C.1 Table 4, single needle 최대 4.7%).

### 6.3 schema를 weight로 정의하는 후보 (OPEN)

사용자는 「어떠한 방식으로 모아서」라고 했고 방식을 정하지 않았다. 후보는 셋이다.

| 후보 | 단위 | 장점 | 약점 |
|---|---|---|---|
| (i) context별 변화량 | HOPE의 빠른 level이 한 context 동안 바뀐 양을 low-rank 변화량으로 떼어 낸다 | HOPE가 이미 갱신하는 대상과 같아 더할 구조가 가장 적다. 단위가 작아 내리고 올리기 쉽다. 2026-11-16의 low rank expert와 맞는다 | 변화량에 잡히지 않는 기존 weight의 기여는 schema 밖에 남는다 |
| (ii) 활성 기여도로 고른 부분집합 | 그 context에서 크게 쓰인 weight를 기여도로 골라 mask로 묶는다 | 「활성화되는 weight」라는 말에 가장 가깝다 | mask가 겹치면 조절이 서로 간섭한다. 기여도 계산 비용이 든다 |
| (iii) 선택되는 expert 블록 | gating이 고르는 expert들의 집합을 schema로 본다 | 선택과 저장 단위가 처음부터 같다 | 블록 수와 크기를 미리 정해야 한다. 단조 증가를 받으려면 블록을 계속 더해야 한다 |

비교 기준은 분리도(간섭), 저장 크기, 적재 지연, online update 가능성, 조합 가능성이다. 첫 구현은 (i)을 추천한다(D-51). 「단조 증가」는 지우지 않고 내린다는 뜻으로 읽는다. docs/07의 원칙(eviction은 폐기가 아니라 offload)과 같다.

### 6.4 context switch의 판정

| 단계 | 내용 (PROPOSAL) |
|---|---|
| 신호 | context의 서명과 store key의 정합도(익숙함), 올린 뒤의 예측 오차(불일치), 후보가 갈리는 정도(모호함) |
| (a) 동화 | 정합도가 높고 오차가 낮다. schema를 올려 그대로 쓴다. 쓰기는 없다 |
| (b) 조절 | 정합도가 높고 오차가 있다. 올린 그 schema만 online update한다. 다른 schema는 건드리지 않는다 |
| (c) 형성 | 정합도가 낮다. 가장 비슷한 schema를 바탕으로 추론하고, 응답에 「잘 모른다는 표시, 가장 비슷한 schema에 근거한 추정, 확인 질문」을 담는다(여기까지가 USER의 내용이다. 그 schema를 임시로 올린다는 것은 구현 쪽 표현이다). 사용자의 답과 추가 경험을 학습 기회로 삼아 새 schema를 만들어 store에 더한다(제안) |
| 열린 것 | 임계값, 형성 때의 forward pass, 형성에 필요한 경험의 양, 되묻기가 잦을 때의 사용자 부담 |

### 6.5 DRAM offload

상주(GPU), 내린 것(host DRAM), 보관(디스크)의 세 층으로 둔다. 재는 값은 적재 지연, 상주 용량 대비 store 크기, context switch의 빈도, 잘못 올린 비율이다. docs/07의 residency 정책과 같은 틀이다. 측정은 하지 않았다(NOT RUN).

## 7. 로드맵에 주는 영향 (재편안. 2026-12-02 사용자 결정 D-54로 로드맵에 반영됨)

### 7.1 세 군의 사다리

Transformer(기반) → HOPE(Sleep)(기반에 다중 시간척도 기억과 Sleep을 더한 것) → Melete(그 위에 세 기제를 더한 것). 각 단은 다음 단의 대조군이다. 2026-11-22의 세 군 비교가 그대로 구현 순서가 된다.

### 7.2 재편 전의 로드맵과 다른 점

| 항목 | 재편 전 (2026-11-18판 로드맵) | 핵심에 맞춘 재편안 |
|---|---|---|
| 첫 학습 단계의 기반 | 소형 pretrained 모델에 Titans식 기억과 CMS 분기를 얹는다. Sleep은 없다 | HOPE(Sleep)를 먼저 세운다. 그 위에 세 기제를 가장 얇게 얹는다 |
| Sleep | P4 | 첫 학습 단계부터. HOPE(Sleep) 기준선의 일부다 |
| schema store | P4의 외부화 v0 | 첫 학습 단계부터 얇게. schema 단위의 저장, 내리기, 올리기 |
| context switch | P1은 규칙형 fast / learn / deep, P3에서 학습 | P1부터 세 경우(동화, 조절, 형성과 되묻기)를 규칙형으로 |
| 주 판정 시험 | suite S-A와 ET-0 | TR-1. TR-1B를 먼저, TR-1A는 학습이 되는 단계부터. TR-2는 그 뒤 |
| 무학습 단계 | P0(NP): 비모수 대역 전체와 ET-0·ET-1·ET-3p | TR-1B의 시험대와 Transformer 쪽 세 방식((a) 다 쓰기, (b) compaction, (c) agent)의 대조군을 여기서 완성한다(재편 뒤의 arm은 여섯이다. docs/18 §4) |

### 7.3 점진적 해상도 규칙과의 관계

핵심 기제가 셋이므로 첫 학습 단계의 제품은 셋을 모두 얇게 가져야 한다. 뒤 단계는 같은 셋의 해상도를 올린다(schema 정의의 정교화, 학습된 판정, 깊이의 폭, store의 규모). 한 기제만 만드는 단계는 두지 않는다.

### 7.4 계산과 비용

이 재편안을 쓸 때는 HOPE(Sleep)의 재현, 세 군 비교, TR-1A의 배포 전 학습을 계산하지 않았다. 승인 뒤 [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md)의 2026-12-02 개정이 새 phase 정의로 다시 추정했다(ESTIMATE). 2026-12-03 개정은 P0와 P1의 기본 계획을 클라우드 비용 0(같은 기반의 소형 모델은 host와 노트북, 참고 층은 구독 agent 제품)으로 옮겼다.

## 8. 사용자 결정

번호는 로드맵 §10의 결정 번호를 잇는다.

| ID | 결정 | 선택지 | 추천 |
|---|---|---|---|
| D-48 | 두 track의 순서와 ET를 판정 대상으로 두는 시점 | (a) TR-1을 각 단계의 주 판정으로 하고 ET는 TR-1 통과 뒤에 판정 대상으로 올린다. 그 전에는 도구 준비와 탐색 (b) 지금처럼 P0부터 ET-0를 판정 대상으로 나란히 둔다 | (a). 원문의 순서(쉬운 시험 다음에 inductive bias 시험)를 따른다. 「통과 뒤」라는 조건과 「각 단계의 주 판정」은 작성자의 해석이다 |
| D-49 | 무학습 단계 P0(2026-11-18판의 P0(NP))의 역할 | (a) TR-1B의 시험대와 Transformer 방식 대조군(다 쓰기, compaction, agent, 그리고 가장 강한 형태로 비모수 schema 기억)을 완성하는 단계로 다시 정의 (b) 지금 정의를 유지하고 TR-1B를 더한다 (c) P0를 없애고 시험대를 첫 학습 단계의 앞쪽 작업으로 | (a). 학습 없이 만들 수 있고, 뒤 단계 전부가 쓰는 대조군이다 |
| D-50 | 「HOPE에서 시작」의 뜻과 Sleep의 시점 | (a) pretrained 소형 모델에 HOPE의 기제와 Sleep을 얹는다 (b) HOPE 구조를 작은 규모로 처음부터 학습한다 (c) 둘 다 | (a)를 주 경로로. (b)는 TR-1A에 필요한 범위만. 공식 구현이 없어 재현 수준을 밝혀야 한다 |
| D-51 | schema를 weight로 정의하는 첫 방식 | (i) context별 변화량 (ii) 활성 기여도로 고른 부분집합 (iii) 선택되는 expert 블록 | (i) |
| D-52 | TR-1A의 범위 | (a) 공통 checkpoint 위의 추가 학습 비교만 (b) 작은 규모의 처음부터 학습 비교를 포함 | (a)부터 |
| D-53 | TR-1B에서 e2e 시간의 경계 | (a) 정보 투입 구간과 과제 구간을 따로 재고 둘 다 보고 (b) 과제 구간만 | (a) |
| D-54 | 로드맵을 §7의 재편안으로 다시 쓸지 | (a) 다시 쓴다. 로드맵, 계산 계획, 논문 계획을 함께 고친다 (b) 지금 순서를 유지한다 | (a) |

**2026-12-02 결정 기록 (USER).** 원문은 [2026-12-02-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-02-discussion.md)의 「사용자 원문: 결정」 블록에 있다.

| 항목 | 결정 | 뒤따르는 일 |
|---|---|---|
| D-54 로드맵 재편 | (a) 다시 쓴다 | 로드맵, 계산 계획, 논문 계획과 그에 딸린 문서를 다시 썼다([2026-12-02-roadmap-restructure.md](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure.md)) |
| D-49 무학습 단계 P0의 역할 | (a) 추론 시점 비교(TR-1B)의 시험대와 Transformer 방식 대조군을 완성하는 단계 | POC 문서를 P0(시험대)로 다시 썼다 |
| D-50 「HOPE에서 시작」의 뜻 | (a) pretrained 소형 모델에 HOPE의 기제와 Sleep을 얹는 것이 주 경로. 처음부터 학습하는 방식은 TR-1A에 필요한 범위만 | 첫 학습 단계(P1)를 Melete MVP로 다시 정의했다 |
| CORE-2의 읽기 | 「그 주관이 인과를 가지고 형성된 schema를 시험이 요구한다」 | §2와 헌장, 아인슈타인 테스트 문서의 문장을 맞췄다 |
| 로컬 링크 표기 | 절대 경로 유지 | 저장소 전체의 로컬 링크를 절대 경로로 되돌리고 [SYNC_POLICY.md](/home/jimmy/repos/full-continual-learning/SYNC_POLICY.md)에 규칙을 적었다 |

아직 정해지지 않은 것은 D-48, D-51, D-52, D-53과, 찾지 못했을 때 되묻기 뒤에 create로 잇는 순서(재편에서 D-57로 번호를 붙였다)다. 재편은 이 다섯의 추천안을 가정으로 두고 썼고 가정이라는 표시를 붙였다. 재편에서 새로 생긴 결정은 D-55(P1의 기반 크기와 같은 기반 agent 비교의 시점), D-56(「정해진 분량의 정보」의 선택), D-57과 그 밖의 후보들이며 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §10에 있다.

이번 진술로 방향이 정해진 기존 결정은 다음과 같다. 사용자가 번호를 들어 확정한 것은 아니므로 확인을 받는다.

| 기존 결정 | 이번 진술과의 관계 |
|---|---|
| N-1 「melete」의 뜻 | 통합 모델의 이름으로 쓰인 것으로 읽는다(확인 필요) |
| D-21 hold 경로를 P1 controller에도 둘지 | (c)의 되묻기가 핵심이므로 둔다 |
| D-24 BF-D4(응답 형성과 불확실성 표현)의 수용 | (c)의 응답 형식이 핵심이므로 수용한다 |
| D-01 P1의 base model, D-20 base 크기 | D-50과 함께 정한다 |
| D-15 무학습 단계를 먼저 두는 구성 | D-49와 함께 정한다 |
| D-30 「입력」의 해석 | 해석 L 쪽에 무게가 실렸다(§5.4) |
| N-4 「못 찾으면 create」의 해석 | 못 찾았을 때 되묻고 학습 기회를 요구한다는 점이 더해졌다. 되묻기 뒤에 create로 잇는 순서는 작성자의 제안이다. 트리거의 정의는 그대로 열려 있다 |

**2026-12-03 (USER, 원문은 [2026-12-03-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-03-discussion.md)).** 사용자가 「일단 P0, P1까지 해서 메커니즘의 증명을 해야할듯해」라고 했고, 학습이 없는 P0의 비용이 왜 큰지 묻고 지금 쓰는 agent들(codex, claude, agy)을 써 보면 되지 않느냐고 물었으며(물음의 형태), P0와 P1의 상세 계획(data, 실험 과정, 환경 통제, 학습 레시피, 모델 구조 등)을 준비하라고 요청했다. 사용자가 정한 결정은 없다. 이에 따라 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md)가 P0(시험대)의 상세 계획으로 개정됐고 [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md)가 새로 생겼다. 「메커니즘의 증명」이 무엇을 통과하면 성립하는지(L0 동작, L1 인과, L2 효용의 첫 판독, 탐색 L3)는 작성자의 제안이다. 새 결정 후보 D-78 ~ D-85가 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §10에 있다. agent 제품에 관한 문장은 물음의 형태라서 확정 결정으로 적지 않았다.

## 9. OPEN과 한계

- CORE-2의 「평균 추론 함수」와 「극단의 방향」을 수치로 옮기는 정의가 없다(§5.4의 이탈 지표는 후보일 뿐이다). 「주관이 인과를 가지고 형성됐다」를 어떻게 확인할지도 정하지 않았다(대조 stream과 핵심 입력 제거가 후보다).
- schema를 weight로 모으는 방식, 형성 때의 forward pass, 되묻기의 형식은 사용자도 열어 둔 항목이다.
- CORE-4의 「단조 증가」를 이 문서는 지우지 않고 내린다는 뜻으로 읽는다(§6.3). 뒤 phase의 Sleep에 의한 정리·병합과 압축·통합·폐기가 그 읽기와 어떻게 맞는지는 정해지지 않았다.
- 「정해진 분량의 정보」로 무엇을 쓸지는 정해지지 않았다. 재편에서 선택지와 추천을 냈다(D-56, docs/18 §3·§12).
- HOPE와 Sleep의 공식 구현 여부는 검색 요약으로만 확인했다. 논문 원문을 다시 읽지 않았다.
- **P1 상세 계획이 원문과 다르게 가는 점(2026-12-03, PROPOSAL).** CORE-6은 동화에서 loop와 depth가 적은 빠른 판단을 말하는데, P1 상세 계획([21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md) §3.6)의 첫 판은 깊이를 줄이지 않고 어려운 경우에 계산을 더해 순서(동화 < 조절 < 형성)만 만든다(D-84). 학습 없는 조기 종료가 소형 모델에서 무너진다는 보고 때문이다. 깊이 줄이기를 P2로 미루는 것은 추천이고 사용자가 정한 것이 아니다. 또 첫 판의 store 단위는 context라 구조가 같은 context를 한 schema로 묶지 못한다. schema를 구조를 공유하는 경험의 단위로 읽는 것은 docs/21 §1.5의 읽기이고, 그 읽기로는 이 점이 원문과 다르게 가는 곳이다. 이 밖에 원문과 다르게 가는 곳은 [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md) §1.5의 표에 있다.
- 이 문서는 설계의 대조와 정리다. 어떤 기제도 구현하거나 측정하지 않았다.

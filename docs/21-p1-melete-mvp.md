# 21. P1 상세 계획: Melete MVP와 메커니즘의 증명

**상태 라벨:** 이 문서 전체는 **PROPOSAL**이다. 사용자가 정한 것(**USER**)은 §1.1에 글자 그대로 옮긴 원문과, 「승인」이 답한 진행안의 항목 가운데 §1.1에 적은 넷뿐이다. 「이 계획의 설계 결정」(MD-1203-11 ~ MD-1203-18)과 이 문서가 더한 설계 결정(LD-1 ~ LD-25, §3.10)도 사용자가 정한 것이 아니다. 구현·학습·실험은 하나도 하지 않았다(**NOT RUN**). 수치는 모두 **ESTIMATE**다. 식이나 출처를 붙였고, 식이 없는 어림은 「근거 없는 어림」이라고 적었다. 문헌 사실은 **LITERATURE**로 표시하고 확인 수준과 조사 기록의 위치를 붙였다. 아직 정해지지 않은 결정의 추천안에 기대는 곳에는 「가정(D-nn 추천안)」을 붙였다(§1.4). 판정의 임계값, 최소 효과, 세계 수, seed 수의 확정값은 [자리표시]다. 금액은 쓰지 않는다. 금액은 [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md)가 가진다. 작성: 2026-12-03. 같은 날 독립 기술 검토의 지적을 반영해 고쳤다(§13). 2026-12-23에 장비 서술, 기반 선택 기준(§3.1), P1a·P1b의 구조와 순서, 가장 얇은 경로(§8.3)를 정리했다(§13). P1a 1단계 착수는 USER 2026-12-23 승인이다(§1.1). P1을 MVP 구간 P1a와 증명 구간 P1b로 나눠 각각 종료 gate로 닫는 D-77의 선택지 (c)는 진행 중인 추천안(PROPOSAL)이고, 이 승인을 (c)의 확정으로 읽지 않는다.

**장비에 관한 주(2026-12-23).** USER 2026-12-08의 지시는 「runcrate, oci, blaze를 적극 활용. 노트북 사용 금지」다. 이에 따라 노트북을 쓰지 않는다. 실제 가중치를 쓰는 실행은 클라우드의 GPU 인스턴스와 CPU 서버에서 한다(둘 사이의 일의 배분은 감독 세션 결정(2026-12-23), PROPOSAL). host에는 가중치 없는 단위 시험용 CPU PyTorch만 둔다(USER 2026-12-23 승인). 장비에 기대던 2026-12-03의 서술과 시간 어림은 지우지 않고 「2026-12-03 어림(노트북 기준)」으로 표시했다. 새 시간 값은 첫 실측(P1a-N2, [n2_first_measurement.md](/home/jimmy/repos/full-continual-learning/experiments/p1/n2_first_measurement.md)) 뒤 다시 낸다.

## 무엇인가

- **왜 쓰나.** 사용자는 2026-12-03에 「일단 P0, P1까지 해서 메커니즘의 증명을 해야할듯해」라고 했다. 같은 원문에서 「P0,P1모두 상세 계획을 준비해야함. data는 어떤걸 쓰고 실험과정은 어떻게 환경 컨트롤, 학습 레시피, 모델구조등등」이라고 했고, 「P1은 또 더 복잡한 준비가 필요할듯해」라고 했다(원문 전체는 §1.1). 지금까지 P1은 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §5에 작업 목록 수준으로만 있었다.
- **무엇을 담나.** 구현자가 이 문서만 보고 P1을 만들고, 학습시키고, 실험을 돌려 「세 기제가 설계대로 동작한다」를 판정할 수 있게 쓴다. 담는 것은 증명의 정의(§2), 모델 구조(§3), 학습 레시피(§4), data(§5), 실험 과정(§6), 환경 통제(§7), 제품과 종료 gate(§8), 작업 표(§9), 계산과 시간(§10), 위험(§11), 결정 후보(§12)다. 「메커니즘의 증명」이 무엇을 통과하면 성립하는지는 이 문서의 제안이다.
- **무엇을 하지 않나.** phase의 정의, 종료 gate의 틀, 작업 번호, `hope-`·`mel-` arm의 정의는 docs/09가 소유한다. 이 문서는 그 상세를 소유한다. docs/09를 바꾸자는 것은 「docs/09 변경 제안」 표(§1.2)에 모은다. P0의 시험대, 대조군의 층, 시험 재료의 생성기는 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md)가 소유한다.

## 한눈에 보기

| 항목 | 한 줄 (모두 PROPOSAL) | 자세히 |
|---|---|---|
| 세 군 | 같은 소형 기반 위에 Transformer 군(정보 사용 방식 arm과, 학습한 군과 같은 학습 세계로 학습시킨 적응 arm 둘), HOPE(Sleep) 군(빠른 low-rank 가지와 Sleep), Melete 군(그 위에 세 기제 v0). 기반은 가정(D-55 추천안)으로 SmolLM2-135M-Instruct, 다음 후보는 360M | §3.1, §3.2, §4.10 |
| HOPE(Sleep) 군 | 원 논문의 재현이 아니라 재구성이다. 기반 FFN이 가장 느린 수준, 전 층 FFN down-projection의 rank 8 가지가 빠른 수준, Sleep은 Knowledge Seeding의 증류만이다. 자기 수정과 Dreaming은 없다 | §3.3 |
| schema store v0 | context마다 빠른 수준의 변화량(rank 8, 135M에서 약 1.0MB)을 떼어 저장하고 한 번에 하나만 올린다. 상주·내린 것·보관의 세 층이고 지우지 않는다 | §3.4 |
| context switch v0 | 조각마다 서명을 얻고 후보 셋을 뽑은 뒤 1순위부터 단계식으로 손실을 검증한다. 임계값 셋의 규칙으로 동화·조절·형성을 판정하고, 형성이면 되묻는다. store의 단위와 판정의 정답 표지는 context다 | §3.5, §5.4 |
| system 1/2 v0 | 깊이를 줄이지 않는다. 어려운 경우에 계산을 더한다(검증 forward, 쓰기 step). 계산량의 순서(동화가 가장 적고 형성이 가장 많다)는 구성으로 성립한다(구성 확인). 같은 평균 계산에서 거꾸로 배정한 대조를 넘을 때만 증명으로 세고, 넘지 못하면 「구성 확인만」이다 | §2.1, §3.6 |
| Sleep v0 | store 항목(Melete) 또는 빠른 상태(HOPE)를 느린 수준의 low-rank expert로 증류한다. store는 지우지 않는다 | §3.7 |
| 증명 | L0 동작(실제 시스템의 결정론 시험)과 L1 인과(빼거나 바꿔 끼우면 예측한 방향으로 달라지는가, 봉인 세계)를 통과하면 「메커니즘의 증명」이다. context switch는 이름 문자열이 없는 칸에서 문자열 라우터를 넘어야 하고, store는 총 용량을 맞춘 대조도 넘어야 한다. 학습한 군의 이득은 바깥 loop 학습만으로 얻는 바닥 위의 값으로 센다. L2 효용의 첫 판독과 L3 탐색은 상태만 보고한다 | §2 |
| 학습 | 바깥 loop는 「쓰는 법」(빠른 가지 A의 초기값과 층별 step 크기)만 배운다. seed마다 checkpoint 하나를 모든 학습 arm이 함께 쓴다. Transformer 군의 적응 arm은 같은 학습 세계, 같은 token 예산, 같은 축의 학습 파라미터 수로 학습한다. 판정·key·응답 틀은 규칙이다 | §4 |
| data | P0의 생성기(지어낸 템플릿 세계, 구조 family F1·F2, 낯선 구조 F3)를 그대로 쓴다. context 단위 정답 표지(`context_case`)와 고유명 점검 자료(`proper_nouns`)는 시험대의 생성기(P0-T26)가 주고, 이 계획(P1-T28)은 같은·다른 표면 질문 쌍, 이웃 context 쌍, 이름 단서를 지운 「단서가 어려운 칸」과 식별 audit, cue span 표지 등을 더한다 | §5, §5.5 |
| 장비와 시간 | 실제 가중치의 학습·평가·쓰기는 GPU 인스턴스에서, forward와 종료 gate는 CPU 서버에서 한다(일의 배분은 감독 세션 결정(2026-12-23), PROPOSAL. 노트북 사용 금지는 USER 2026-12-08, host에 가중치 없는 단위 시험만 두는 것은 USER 2026-12-23 승인). 시간은 첫 실측(P1a-N2) 뒤 다시 낸다. 2026-12-03 어림(노트북 기준)은 ESTIMATE로 노트북 점유 기준 약 254시간(낮게 약 75, 높게 약 1,390), host 기준 약 10시간(낮게 약 7, 높게 약 22)이었다. 작업 시간 합은 약 446 ~ 462시간(근거 없는 어림)이다 | §7, §9, §10 |
| 진행 구조 | P1a(MVP 구간: 가장 얇은 경로로 UJ1 ① ~ ⑬)와 P1b(증명 구간)로 나눠 각각 종료 gate로 닫는다. D-77 (c)는 진행 중인 추천안(PROPOSAL)이다 | §8.3, §9.2 |
| 가장 큰 위험 셋 | (1) 몇 step의 쓰기가 표면이 다른 질문으로 이어지지 않는다 (2) 판정 신호가 이웃 context와 이름 없는 조각을 가르지 못한다 (3) 소형 기반이 근거 조각만 주어도 과제 칸을 풀지 못한다. 비교의 오염(RSK-14)은 설계로 막는다 | §11 |
| 결정 후보 | D-79 증명 수준(추천: L1 핵심 주장에 등급 3 시도), D-83 쓰기 증강(추천: 증강 없이부터 단계식), D-84 깊이 줄이기(추천: P2로 미룸. P1은 계산 배정만 거꾸로 배정 대조로 시험), D-85 HOPE(Sleep) 구성(추천: 기본 구성) | §12 |

- **읽는 순서.** 위 표, §2.1(증명의 정의), §3.2(세 군의 차이), §6.1(단계표), §9.1(작업 표) 순이다.
- **「증명」의 뜻.** 이 계획에서 증명은 기제가 정의대로 돌고 인과 개입에 예측한 방향으로 반응한다는 뜻이다. 효용(이득)의 확증이 아니다. system 1/2가 거꾸로 배정 대조를 넘지 못하면 「세 기제의 증명」이라고 쓰지 않는다(§2.1).
- **상한.** 지어낸 템플릿 세계의 구조 family 둘, 소형 기반 하나, 제한된 seed다. v0의 store 단위는 context라 구조가 같은 context를 한 schema로 묶지 못한다. 「schema가 형성됐다」, 「일반화」, 「빠른 판단」, 「계산 절감」은 쓰지 않는다.
- **근거의 모양.** 세 기제를 이어 붙인 전체를 1B 미만 모델에서 보고한 문헌은 찾지 못했다. pretrained 3B·8B 모델의 Hope(attention 유지형)에 공고화를 붙인 보고는 있으나, 자기 수정까지 포함한 pretrained 조합과 1B 미만에서의 보고는 찾지 못했다. 설계는 부품별 근거 위의 제안이다.

## 1. 지위와 범위

이 절의 결론: 사용자가 정한 것은 §1.1의 원문과, 「승인」이 답한 진행안의 항목 가운데 §1.1에 적은 넷뿐이다. phase·gate·작업 번호·arm 정의는 docs/09의 것이고 이 문서는 상세를 쓴다. 이 문서가 docs/09를 바꾸자고 제안하는 것은 §1.2에 모았다. 원문과 원 논문에서 벗어나는 곳은 §1.5의 표 하나에 모았다.

### 1.1 사용자 원문

**USER (2026-12-03).** 원문은 [2026-12-03-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-03-discussion.md)의 블록이다. 그대로 옮긴다. agent 제품에 관한 둘째 문장은 물음의 형태이고 사용자가 정한 것으로 적지 않는다.

```text
일단 P0, P1까지 해서 메커니즘의 증명을 해야할듯해
근데 P0는 학습도 없는데 무슨 비용이 저렇게 들게됨? 우리 지금 사용중인 여러 agent들(codex, claude, agy)써서 해보면 되는거 아님?
그리고 P0,P1모두 상세 계획을 준비해야함. data는 어떤걸 쓰고 실험과정은 어떻게 환경 컨트롤, 학습 레시피, 모델구조등등. P0는 좀더 쉬울 수 있지만 그거에 맞게 준비하고 P1은 또 더 복잡한 준비가 필요할듯해. 어떤걸 준비할지도 니가 스스로 생각해보고 일단 P0,P1에 대한 상세계획 리서치 및 준비해
```

**USER (2026-12-02).** 원문은 [2026-12-02-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-02-discussion.md)의 「Melete의 핵심」 블록이다. 그 가운데 시험, 세 기제, HOPE 출발의 문장만 그대로 옮긴다(철자도 고치지 않았다). 항목 번호(CORE-1 ~ CORE-6)와 정리는 [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §2에 있다.

```text
  - 더 쉬운 test로는
    - 결국 continual learning의 목표중 하나로 model의 지능, 지식의 효율적인, 비간섭적인 확장을 달성하기 위해서 정해진 분량의 정보를
      1. before deployment time(즉 pretraining, post training등의 시점에)에 해당 정보를 학습시 transformer, melete간 차이 확인
      2. inference time에 transformer는 주어진 정보를 a. 그대로 다 쓰기, b. compaction으로 쓰기, c. agent를 활용해 file, rag등으로 효율적으로 나눠서 쓰기로 분화해서 테스트하고 이때 몇번의 llm 호출, 매 호출 시 context length와 e2e time, total used token과 과제달성 정도를 측정하고 melete의 경우 주어진 정보를 시간축으로 그냥 계속 넣고 마지막 과제 정보를 요청시 과제달성 정도와 e2e time을 비교해서 측정함
    - 위와 같이 측정하는게 model 학습 자체의 한계를 확장가능한지 테스트 하는것이고 이게 더 쉽고 직관적인 테스트로 보임. 이거 이후에 inductive bias를 평가 가능한 einstein test나 그와 유사한 다른 테스트를 찾거나 만들어서 테스트하는 2 track이 필요함
```

```text
- schema based learning을 melete에 적용하는 핵심 mechanism들로는
  1. schema store
    - model이 추론시 활성화되는 weight를 어떠한 방식으로 모아서 schema로 정의하고 서로 다른 schema가 시간축에 따라 단조 증가할텐데 이런 schema를 외부 dram으로 offloading하고 그걸 가져다 쓰는 방식
  2. context switch
    - 주어진 context에 따라 적합한 schema를 찾는 과정으로 a. 적합한 schema를 찾았고 schema에 추가제공할 정보가 없는 상황으로 동화 작용으로 추론, b. 적합한 schema를 찾았고 schema에 추가 제공할 정보가 있는 상황으로 조절 작용으로 schema를 online update, c. 적합한 schema를 찾지 못한 상황으로 AI가 스스로 잘 알지 못한다, 혹시 이런걸 말하는거냐(그래도 가장 유사한 schema를 기반으로 추론해서 질문)와 같이 AI가 주어진 문맥에 익숙해지고 학습할 기회를 user에게 요구하는 상황을 만들어 줄 수 있게 추론되면 될듯.
  3. system 1/2 통합 추론
    - system 1의 빠른 판단, system 2의 느리고 깊은 판단을 통합함. 이건 loop transformer(mixture of recursion), mixture of depth의 개념을 구현하는 것으로 출발 가능해 보임
    - 동화로 판단되면 loop이 적고, depth도 적고 하는 방식으로 빠른 판단이 될거고 조절이 그다음 빠른판단, schema matching이 실패한, 즉 schema formation이 필요한 상황은 가장 느린 판단이 될거야(이때 어떻게 판단하고 forward pass는 어떻게 하고 이런건 해보면서 결정해봐야함. 근간은 schema formation시 뇌과학이론들을 참고해볼 수 있을듯)
```

```text
그리고 이런것들에 대한 시작은 hope(model needs sleep 포함)를 시작으로 hope에 이러한 mechanism을 적용하는 방식으로 시작해볼 수 있을거같아
```

- 마지막 문장은 사용자가 「위의 내용들이 변할수 없는 핵심이야」라고 선언한 뒤에 덧붙인 제안이다. 같은 날 사용자는 「HOPE에서 시작」을 pretrained 소형 모델에 HOPE의 기제와 Sleep을 얹는 것으로 읽는 추천안에 동의했다(D-50 (a), 같은 출처의 「결정」 블록).
- 「메커니즘의 증명」이 무엇을 통과하면 성립하는지는 원문에 없다. §2의 정의는 이 문서의 제안이다.

**USER (2026-12-08).** 장비에 관한 지시다. 원문은 「runcrate, oci, blaze를 적극 활용. 노트북 사용 금지」다. 이 원문을 옮긴 블록은 [2026-12-08-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-08-discussion.md)에 있다.

**USER (2026-12-23).** 원문은 두 건이다: 「승인」, 그리고 「작업은 계획대로 끝까지 진행해봐」(둘째는 그때 보낸 말 가운데 진행에 관한 문장이다). 「승인」은 감독 세션이 2026-12-10에 낸 진행안에 대한 답이다. 사용자의 말의 원문은 [2026-12-23-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-23-discussion.md)에 있다(둘째 말의 앞부분은 거기서도 생략했다). 진행안은 거기에 여섯 항목으로 재구성돼 있고 원문 그대로는 아니다. 진행안의 항목 가운데 이 문서와 관계있는 것은 넷이다(금액은 여기 적지 않는다. 나머지 항목은 클라우드 운영과 시험대(P0)의 세부다).

1. 시험대 MVP(P0-1) 전체와 P1a 1단계의 착수. 여기의 「1단계」는 진행안의 단계 구분이고 §6.1의 단계 번호와 다르다. 1단계는 감독 세션의 세부 계획이 비용을 끊어 잡은 첫 구간이고, 첫 실측(P1a-N2)과 SPK-1의 첫 부분이다. 그 뒤 구간의 유료 실행은 첫 실측으로 어림을 다시 낸 뒤 사용자에게 보고하고 한다.
2. 코드는 공개 저장소의 `fcl/` 패키지에 둔다(D-23의 선택지 (a)). 역할별 branch에서 커밋하고 감독 세션이 검사한 뒤 병합한다.
3. 클라우드 비용은 미리 정한 상한 안에서 쓴다.
4. host에는 가중치 없는 단위 시험용 CPU PyTorch만 둔다.

이 문서가 「USER 2026-12-23 승인」이라고 적는 것은 위 네 항목을 가리킨다. D-77의 선택지 (c)는 진행 중인 추천안(PROPOSAL)이고 두 원문에 나오지 않는다. 항목 1이 P1a를 말하지만 이 승인을 (c)의 확정으로 읽지 않는다(§12.2).

### 1.2 docs/09와의 관계와 변경 제안

**소유의 나눔.** [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §5 P1이 phase 정의, UJ1의 단계 ① ~ ⑬, 성립하는 보장 (1) ~ (11), 상한, 종료 gate의 다섯 항목, 작업 번호 P1-T01 ~ T30, arm 정의표를 소유한다. 이 문서는 그 상세(구조, 레시피, data, 실험, 통제, 작업별 산출물과 완료 판정, 시간)를 소유한다. 둘이 어긋나면 docs/09가 기준이다. 아래 표는 이 문서가 docs/09에 반영하자고 제안한 것이다. docs/09는 2026-12-03에 CP-1 ~ CP-26을 모두 반영했다. 그래서 표의 「반영 전 문장(요지)」 칸은 2026-12-02판 docs/09의 문장이고, 지금의 docs/09는 「제안」 칸과 같다. CP-19 ~ CP-26은 2026-12-03의 독립 기술 검토를 반영하며 더했다. CP-1 ~ CP-26은 2026-12-03 판의 기록이고 거기의 장비 낱말(12GB, host)은 CP-29를 따른다. 2026-12-23에 더한 CP-27 ~ CP-30은 아래의 둘째 표에 있다. docs/09는 이번에 고치지 않아 그 넷은 아직 반영되지 않았다. USER의 지시(2026-12-08의 장비)와 docs/09의 문장이 어긋나는 곳은 지시를 따른다.

| 번호 | docs/09의 자리 | 반영 전 문장(요지) | 제안 | 이유와 근거 |
|---|---|---|---|---|
| CP-1 | §5 P1 목표, 넓이 변화, arm 정의표의 `hope` | HOPE의 기제 = Titans식 자기 수정 기억과 CMS level. `hope` = 기반 + 자기 수정 기억(NMM) + CMS level + Sleep | 기본 구성 = 가장 느린 수준(기반 FFN) + 빠른 수준(전 층 FFN down-projection의 rank 8 가지) + Sleep[KS 증류만]. NMM과 중간 수준 가지는 SPK-6 뒤 선택이고 자기 수정은 없다(D-85) | 원 논문이 pretrained 모델에 쓴 것은 attention 유지형(Hope-Attention)뿐이다(hope-sleep-sources.md B3) |
| CP-2 | §5 P1 깊이 변화 | 쓰기는 Titans식 surprise write 하나와 쓰기 gate, 판정은 두 임계값의 규칙 | 쓰기는 공통 규칙 하나(조각마다 언어모델 손실의 gradient, LD-6). `hope`는 거르지 않고 Melete는 판정이 거른다. 판정의 임계값은 셋이고 질문 경로에 정합 임계 τ_f^q와 답 신뢰 임계 τ_a가 있다. 놀람 상한(임계 둘)은 선택 확장이다 | HOPE의 CMS 갱신에는 쓰기를 거르는 판정이 없다(hope-sleep-sources.md B2-1). 정합 신호가 둘이라 임계가 셋이다(mechanisms.md 4.8, 12.2) |
| CP-3 | P1-T14, P1-T20 | 「두 임계값」 | 「임계값 셋(정합, 설명 이득, 잔여 놀람)과 질문 경로의 임계 둘(정합 τ_f^q, 답 신뢰 τ_a), 선택 놀람 상한」. 임계는 context 단위 정답 표지로 보정한다(CP-20) | 위와 같음(mechanisms.md 12.3 (b)). 질문은 조각보다 짧고 문장 틀이 달라 cosine 분포가 다르다(LD-20) |
| CP-4 | §5 P1 넓이 변화, 상한, P1-T21 | 경우별 loop·depth r ∈ {1,2}, 깊은 경로 r = 2의 짧은 적응 학습 | v0는 깊이를 줄이지 않는다. 경우별 추가 계산(검증 forward, 쓰기 step)으로 순서를 만든다. 형성 경로의 감쇠 loop 창은 SPK-4를 통과할 때만 넣고 그 적응 학습(OL-3)은 선택이다(D-84) | 학습 없는 조기 종료는 소형에서 무너지고 재귀 개조는 10^10 token급이다(mechanisms.md 6.2, 12.3 (a)) |
| CP-5 | P1-T04 | spike: 기반 후보 둘(135M급, 1.7B급) 실측 | 기반 선택 spike는 P0의 앞쪽 작업(P0-T25)으로 옮긴다. P1-T04는 번호를 유지하고 「P0의 결과를 받아 기반을 확정하고, 이 계획의 모듈을 붙인 상태로 12GB 메모리, 학습 속도, 쓰기 지연, 동시 process 수, 잡음 수준을 다시 재는 확인 작업」으로 줄인다 | MD-1203-8. P0 상세 계획이 기반 선택 spike를 앞쪽 작업으로 둔다 |
| CP-6 | §3 P1 상한의 「단일 구조 family」, §5 P1 넓이 「구조 family 1종」, P1-T06 | 구조 family 1종(역할-결과 규칙 세계, D-03 (a)) | 구조 family 둘(F1 역할-결과 규칙, F2 보고선 상속)과 held-out 낯선 구조 F3 | P0의 시험 재료가 F1·F2를 기본으로 쓴다(data-spec.md 3.1, 7.2) |
| CP-7 | §3 phase 상한표의 P1 행 | 최대 등급 2 | D-79 (b)를 고르면 L1 핵심 주장 몇 개에 주장 단위로 등급 3을 시도한다. phase 상한은 「2, 조건을 채운 L1 주장만 3 시도」 | §2.4 |
| CP-8 | P1-T26, 절삭 순서 1 | ET-0 도구 준비가 P1 작업 | P2로 옮긴다(추천) | 사용자가 「일단 P0, P1까지 해서 메커니즘의 증명을 해야할듯해」라고 했다(U-T19). ET-0 도구는 이 문서가 정의한 증명(§2)에 쓰이지 않는다 |
| CP-9 | arm 정의표 | (없음) | 새 arm 제안 셋: 판정을 무작위로 바꾼 `mel-randjudge`, 크기를 맞춘 무작위 변화량을 올리는 진단 `mel-randdelta`, Sleep 대신 같은 예산의 단순 replay인 `replay-only`(P1-T18 본문에는 있고 정의표에는 없다) | §6.4 |
| CP-10 | arm 정의표의 `mel-noswitch` | 모든 입력을 조절 경로로 처리, 되묻기·형성 없음 | 새 항목은 정합 f가 임계 아래일 때만 말없이 만든다. 나머지 입력은 가장 가까운 항목을 올려 조절 경로로 쓴다. 되묻기는 없다(LD-10) | 지금 정의를 그대로 따르면 빈 store에서 시작하는 세계에 항목이 하나만 생겨 `mel-nostore`와 구별되지 않는다 |
| CP-11 | arm 정의표의 `mel-fixdepth` | 경우와 무관하게 같은 loop·depth(조절 경로의 값) | 경우와 무관하게 같은 추론 계산: 모든 조각에서 후보 셋을 다 검증하고(단계식 멈춤 없음) loop 창을 쓰지 않는다. 쓰기는 판정대로 둔다(LD-11) | v0는 깊이를 바꾸지 않으므로 지금 정의로는 `mel-full`과 같아질 수 있다. 쓰기까지 고정하면 `mel-alwayswrite`와 겹친다. 계산 배정의 인과 시험은 같은 평균 계산의 `mel-revalloc`, `mel-randalloc`이 맡고(CP-19, MP-L1-9) `mel-fixdepth`는 기술 비교(MP-L2-11)다 |
| CP-12 | P1-T09 | arm별 checkpoint, 원능력 probe = 일반 텍스트 perplexity·비세계 질문 | seed마다 checkpoint 하나를 모든 학습 arm이 함께 쓴다(`mel-untrained`만 학습 없음). 원능력 probe = 일반 글의 perplexity와 KL, 상식 선택형 넷 | MD-1203-15, mechanisms.md 7.4, 12.3 (c) |
| CP-13 | P1-T05, P1-T08 | 1–2개 layer에 NMM, 1–2개 FFN에 CMS level. write engine은 Titans식 surprise 정책 | P1-T05 = SPK-6(빠른 가지의 함수 보존, 중간 수준 가지와 NMM의 선택 시험). P1-T08의 write engine = 공통 쓰기 규칙 | CP-1, CP-2 |
| CP-14 | P1-T18, P1-T19 | Sleep v0 = 단기 기억을 장기 parameter로 옮김. store v0 = 내리기·올리기 | Sleep[KS 증류만], 대상은 store 항목 또는 빠른 상태. 공고화 표시와 이중 적용 검사를 더한다. store에 상주 용량 규칙과 철회 표시를 더한다(LD-7, LD-12, LD-16) | mechanisms.md 7.3, 12.3 (e) |
| CP-15 | P1-T03 | arm 정의표와 허용오차 | `mel-nostore`의 형성 경우 정의, 예산의 맞춤 축 둘(전방 등가 FLOPs, 학습되는 파라미터 수)을 더한다 | mechanisms.md 9.4, 12.3 (d), base-env-compute.md E7-1 |
| CP-16 | P1-T14 | 봉인 항목 | 증명 판정(L0 전부, L1의 사전 명세)과 D-79 (b)일 때의 독립 검토 기록을 봉인 항목에 더한다 | §2, §6.5 |
| CP-17 | P1 작업 목록 | T01 ~ T26 | 새 작업 P1-T27(기제 spike), P1-T28(시험 재료 보강), P1-T29(중간 점검) | §9.1 |
| CP-18 | 범위 절삭 순서 | 1 ~ 8 | spike 결과에 따른 축소와 평가 규모의 절삭(렌더링, 분량 칸, arm 부분집합)을 더한다. 검토 반영 뒤에는 절삭을 arm 단위로 정한다: L0·L1 주장이 쓰는 arm과 등급 3의 대조 arm은 「절삭하지 않는 것」에 이름으로 적고, 이 문서 초안의 절삭 7번(`mel-randjudge`를 dev에서만)은 없애고, 초안의 8번(2026-12-02판 docs/09의 5번, 지금의 9번)은 `mel-untrained`를 sealed에서 빼는 것으로 줄인다(`mel-alwayswrite`는 절삭하지 않는다). 번호 대응은 §9.4 | §9.4 |
| CP-19 | arm 정의표, P1-T03, P1-T22 | (없음) | 새 arm 제안: 같은 노출을 받은 Transformer 적응 arm `ctx-full-adapt`, `rag-adapt`(TR-1B)와 그 출발점에서 시작하는 `ft-full-adapt`, `ft-lora-adapt`, `ft-replay-adapt`(TR-1A), 문자열 라우터 `mel-lexroute`, 총 용량을 맞춘 `mel-nostore-cap`, 같은 평균 계산의 배정 대조 `mel-revalloc`(거꾸로)과 `mel-randalloc`(무작위). 기반에서 시작한 `ft-*`는 참고로 남긴다 | 2026-12-03 독립 기술 검토의 지적 1·2·4·5. §6.4 |
| CP-20 | P1-T02, P1-T20, P1-T28, 정답 표지의 정의 | 생성기의 정답 표지 하나(규칙표 기준) | 정답 표지를 두 단위로 나눈다. context 단위 표지(새 context의 첫 조각은 형성, 그 context의 앞 조각들로 이미 정해지는 정보뿐이면 동화, 그 밖은 조절)로 판정 채점과 임계 보정을 한다. schema 단위 표지(규칙표 기준)는 L3와 뒤 phase에만 쓴다. P1 v0의 store 단위는 context다 | 검토 지적 3. 규칙표 단위 표지로 보정하면 같은 규칙표의 다른 context가 동화나 조절로 채점되어 store 단위와 어긋난다(§5.4) |
| CP-21 | §5 P1의 목표와 상한, 「세 기제의 증명」의 문구 | 증명 조건이 없다 | 증명 조건은 L0 전부와 L1의 사전 명세 PASS다. context switch의 찾기는 단서가 어려운 칸에서 문자열 라우터를 넘을 때만, 떼어 저장은 `mel-nostore`와 `mel-nostore-cap`을 모두 넘을 때만, system 1/2는 거꾸로 배정을 넘을 때만 성립하고 아니면 「구성 확인만」이다. 학습한 군의 이득은 바닥 위의 값이다 | 검토 지적 2·4·5. §2.1 |
| CP-22 | §5 P1의 TR-1B 비교, §7 분기표의 「같은 기반의 Transformer 방식보다 낫지 않다」 행 | 같은 기반의 Transformer 방식 arm(학습 없음)과 비교한다 | Transformer 쪽 주 비교는 같은 노출을 받은 적응 arm 가운데 dev-B에서 강한 쪽이다. 학습하지 않은 arm은 「그대로」의 참고(형식 E)다. 학습한 군과 적응 arm의 바닥 조건 둘((i) D 없음 (ii) 같은 family의 다른 세계 D)을 재고, 바닥이 높은 칸은 봉인 전에 헤드라인에서 뺀다. TR-1A의 주 비교도 같은 노출의 출발점에서 시작한다 | 검토 지적 1과 범위 밖 1건. 학습한 군만 같은 생성기의 질문-답 감독을 받는다(§4.2) |
| CP-23 | P1-T14, §3 등급 3의 「사전 명세한 충분한 seed」 | seed 수를 정하는 규칙이 없다 | seed 수는 봉인 전에 dev-B의 seed 사이 분산과 검정력으로 정한다(최소 3). 봉인 뒤에는 늘리지 않는다. 구간은 세계와 seed의 두 층 bootstrap이다 | 검토 지적 6·13. §2.3, §4.7 |
| CP-24 | §3 등급 3의 「같은 계산·쓰기 예산의 고정·무구조·항상-갱신 대조」 | P1의 대응이 없다 | 고정(학습하지 않고 고정한 구조) = 내용은 `mel-randdelta`(고정 무작위 변화량), 판정은 `mel-randjudge`(무작위 판정). 무구조(나누지 않은 한 덩어리 기억) = `mel-nostore-cap`과 `mel-nostore`. 항상-갱신 = `mel-alwayswrite`. 쓰기가 없는 `base`와 바닥 조건 (i)은 「갱신 없음」의 참고로 같은 표에 낸다. 예산 허용오차는 검사 축 둘(쓰기 수, 계산량(FLOPs))로 검사한다. 세 낱말은 이 조건의 출처([2026-11-11-sbl-fulltext-review.md](/home/jimmy/repos/full-continual-learning/research/2026-11-11-sbl-fulltext-review.md) §4.1의 「학습 구조 대 고정·무구조 대조」, §5 출발점 2의 「항상 쓰기, 고정 무작위 gate를 같은 쓰기 예산에서」)를 따라 읽었다 | 검토 지적 13. §2.4 |
| CP-25 | P1-T19, P1-T20 | 판정 규칙의 요지 | 빠진 경우의 규칙을 더한다: 항목이 셋보다 적을 때의 후보, 공고화 항목의 읽기 전용과 자식 항목, 대기 context별 형성 버퍼, 문서의 문단 단위 판정, 질문 경로의 정합 임계 τ_f^q(LD-15, LD-17 ~ LD-20) | 검토 지적 11. §3.5 |
| CP-26 | P1 작업 목록, P1-T28 | T01 ~ T29(CP-17) | 새 작업 P1-T30(같은 노출을 받은 적응 Transformer arm의 학습). P1-T28의 산출물에 단서가 어려운 칸과 식별 audit, 고유명 추출기의 점검 자료, 두 단위의 정답 표지, 짝지은 world 목록을 더한다 | §9.1. 주(2026-12-23): P1-T28의 산출물 가운데 context 단위 정답 표지와 고유명 점검 자료는 생성기가 주고 P1-T28은 나머지를 더한다(§5.5) |

**2026-12-23의 추가 변경 제안.** docs/09에는 아직 반영하지 않았다. 셋째 칸은 2026-12-23 시점 docs/09의 문장(요지)이다.

| 번호 | docs/09의 자리 | 지금 docs/09의 문장(요지) | 제안 | 이유와 근거 |
|---|---|---|---|---|
| CP-27 | §3 phase 표의 P1 행, §5 P1의 「P1 안의 순서」, D-77 | P1은 한 phase이고 가장 얇은 경로(P1-T29)를 먼저 통과시킨다. 나눠 끝낼지는 D-77이다 | D-77의 선택지 (c)(P1을 MVP 구간 P1a와 증명 구간 P1b로 나눠 각각 종료 gate로 닫는다)를 추천안(PROPOSAL)으로 진행한다. USER 2026-12-23 승인은 P1a 1단계 착수이고 (c)의 확정으로 읽지 않는다. P1a의 종료 gate는 P1-T29의 통과 조건에 UJ0 층 S 회귀와 사용자 승인을 더한 것이다. P1a에는 확인 실험(기제 spike, SPK-1 ~ SPK-7)이 끝난 시점의 중간 보고가 있고 판정용 실행은 시험대 역할이 돌린다(docs/22, PROPOSAL) | USER 2026-12-23 승인(P1a 1단계 착수). 구조, 종료 gate, 중간 보고는 PROPOSAL. §8.3, §9.2, §12.2 |
| CP-28 | §5 P1의 「P1 안의 순서」, 절삭 순서 | source 삭제(P1-T13), 인과 개입(P1-T11), 증명 보고서(P1-T12)는 가장 얇은 경로 뒤에 더한다 | source 삭제의 최소형(Sleep 이전 state에 한정한 재구성)과 UJ1 ③의 `fcl diff`(P1-T11의 최소 부분), ⑬의 네 arm dev 표와 L0 보고(P1-T12의 최소 부분)를 가장 얇은 경로에 넣는다. 절삭 순서의 「P1-T13을 P2로」는 최소형을 뺀 나머지에만 적용한다 | UJ1 ① ~ ⑬을 통과 조건으로 두면 ③·⑫·⑬이 이 작업들 없이 돌지 않는다. §8.3 |
| CP-29 | §5 P1의 종료 gate, §10-4의 「클라우드 비용 0」, D-04, D-59, D-82 | host에서 도는 gate, 노트북 학습, 클라우드 비용 0 | 실제 가중치를 쓰는 실행을 GPU 인스턴스와 CPU 서버에서 한다. 종료 gate는 CPU 서버에서 돈다(GPU 상주 측정은 GPU 인스턴스). host에는 가중치 없는 단위 시험용 CPU PyTorch만 둔다 | 장비: USER 2026-12-08 「runcrate, oci, blaze를 적극 활용. 노트북 사용 금지」. host의 CPU PyTorch와 상한 안의 클라우드 비용: USER 2026-12-23 승인. 일의 배분: 감독 세션 결정(2026-12-23), PROPOSAL |
| CP-30 | §5 P1의 「순서」 | P1-T04 뒤에 P1-T27·T05·T17을 나란히 두고, 그 뒤에 P1-T01 ~ T03·T06·T28을 둔다. P1-T10은 한 덩어리다 | (1) P1-T04를 세 시점으로 나눈다: (ㄱ) 첫 실측은 P1-T27의 장난감 세계 부분보다 앞, (ㄴ) 기반 확정은 P0-T25의 결과와 SPK-1 첫 부분의 보고 뒤, (ㄷ) 실제 모듈을 붙인 재측정은 P1-T18·T19 뒤이고 P1-T29 앞이다. (2) P1-T27의 장난감 세계 부분(기반 후보 둘, SPK-1부터)은 기반 확정보다 먼저 하고, 생성기 dev 세계의 반복은 기반 확정과 P1-T28의 dev 반복용 몫 뒤에 둔다. 그래서 P1-T01 ~ T03·T06이 dev 세계 반복 앞으로 온다. (3) P1-T10을 빠른 상태 몫(T08 뒤)과 store 몫(T19 뒤)으로 나눈다. 둘 다 P1a다. (4) P1b에서 P1-T28과 P1-T21의 남은 부분은 본 학습과 arm 전부보다 앞, P1-T12의 남은 부분은 P1-T23 뒤다 | docs/22의 순서(기반 선택이 늦으면 후보 둘로 장난감 세계 부분을 먼저 돌릴 수 있다)와 §9.1의 의존. 한 작업에 시점이 다른 일이 섞이면 선행 작업이 끝나지 않은 채 시작하게 된다. §9.2 |

### 1.3 P1이 보이는 것과 보이지 않는 것

이 절의 결론: P1은 세 기제와 Sleep이 정의대로 돌고 인과 개입에 예측한 방향으로 반응하는지를 보인다. 이득의 확증, 깊이를 줄인 빠른 판단, 원 논문의 재현은 보이지 않는다.

| 질문 | 보이는가 | 근거와 상한 |
|---|---|---|
| 세 기제와 Sleep이 실제 시스템에서 정의대로 도는가 | 보인다(L0, 등급 1 계약) | MP-L0-1 ~ MP-L0-9 |
| 기제를 빼거나 바꿔 끼우면 결과가 예측한 방향으로 달라지는가 | 보인다(L1, 등급 2 또는 주장 단위 등급 3, D-79) | MP-L1-1 ~ MP-L1-9. 지어낸 템플릿 세계의 family 둘, 소형 기반. context switch의 찾기는 단서가 어려운 칸에서만, system 1/2는 거꾸로 배정을 넘을 때만 |
| Melete가 같은 기반의 HOPE(Sleep)과 Transformer 방식보다 나은가 | 첫 판독만(L2, 등급 2) | Transformer 쪽 주 비교는 같은 노출을 받은 적응 arm이고 이득은 바닥 위의 값이다. F2의 규칙은 모든 세계에서 같고(data-spec.md 3.3) 값 어휘는 분할 사이에 공유되므로(data-spec.md 7.1) 학습한 쪽은 family 수준의 지식을 배울 수 있다. 「개선」, 「schema 이득」을 쓰지 않는다 |
| 배포 전 학습(TR-1A)에서 군 사이의 차이 | 얇게(L2) | 공통 checkpoint 위의 추가 학습만. 가정(D-52 추천안) |
| 이득의 원인이 schema인가(B1·B2) | 탐색(L3) | 「schema가 형성됐다」를 쓰지 않는다 |
| 정보량(같은 품질에 이르는 정보의 양)과 손익 교차 | 거친 첫 판독(L2, 형식 E) | 세 지점(0.25W, 0.85W, 2W)뿐이다(MP-L2-12, MP-L2-9). 우열을 판정하지 않는다 |
| 구조가 같은 context를 한 schema로 묶는가 | 보이지 않는다 | v0의 store 단위는 context다(§1.5). 가장 비슷한 항목에 근거한 추정의 적중률만 L3 탐색(MP-L3-6) |
| 동화에서 깊이를 줄인 빠른 판단 | 보이지 않는다 | v0에 없다(D-84) |
| 학습된 판정 | 보이지 않는다 | P3 |
| store의 규모, 세션 간 지속, 외부화 | 보이지 않는다 | P4. P1의 내리기는 용량 때문이 아니라 기제 시연이다(§3.4) |
| 다른 기반, 자연어 혼합, 같은 기반의 agent 대조 | 보이지 않는다 | P5 |
| inductive bias(TR-2, ET 사다리) | 보이지 않는다 | 가정(D-48 추천안). ET-0 도구는 P2로(CP-8) |
| 원 논문 HOPE와 Sleep의 재현 | 보이지 않는다 | 재구성이다. 모든 결과에 재현 수준 태그(§3.3) |

### 1.4 가정의 표

이 문서는 아래 추천안을 가정으로 두고 썼다. 가정이 바뀌면 달라지는 곳은 §12.3에 있다.

| 가정 | 내용 |
|---|---|
| D-48 (a) | TR-1이 P1의 주 판정이다. ET는 TR-1의 판정이 선 뒤에 판정 대상이 된다 |
| D-51 (i) | schema는 context별 low-rank 변화량이다 |
| D-52 (a) | TR-1A는 공통 checkpoint 위의 추가 학습 비교다 |
| D-53 (a) | e2e 시간은 정보 투입 구간과 과제 구간을 나눠 잰다 |
| D-55 (a) | P1의 기반은 135M급 하나에서 시작한다. 360M은 그 대안 순서다 |
| D-56 | 정보 D는 같은 생성기의 합성 세계와 지어낸 세계 문서다 |
| D-57 (a) | 찾지 못했을 때 되묻고, 사용자의 답이나 조각 몇 개가 모이면 새 schema를 만든다 |
| D-59 (a), D-60 (a), D-62 (a) | CPU 서버 gate(2026-12-03 판의 host gate)의 세 층 실현, 되묻기 답의 대본 공급, Sleep 이전 state 한정의 삭제 보장 |
| D-79 (b), D-83 (a), D-84 (a), D-85 (a) | 이 문서가 새로 올리는 결정의 추천안(§12.1) |

### 1.5 원문·원 논문과 다른 점

이 절의 결론: 사용자 원문과 원 논문에서 벗어나는 곳을 아래 표에 모았다. 각 행에 이유와 문구의 상한을 붙였다. 범위를 줄인 곳 둘(같은 기반의 agent 방식, 배포 전 학습 비교)도 여기에 적는다.

| 출처 | 원문·원 논문이 말한 것 | 이 계획의 v0 | 이유 | 문구의 상한 |
|---|---|---|---|---|
| 사용자 원문(CORE-3c) | Transformer는 주어진 정보를 세 방식으로 쓴다: (a) 그대로 다 쓰기 (b) compaction으로 쓰기 (c) agent를 써서 file, RAG 등으로 나눠 쓰기 | 같은 기반(135M급)에서는 `agent`가 「해당 없음」이 기본값이라 P1의 같은 기반 비교에는 (a), (b), agent 없는 검색(`rag`), 비모수 schema 기억(`np0`)이 들어간다. (c)는 P0의 층 R(구독 agent 제품, 다른 기반의 참고선)과 P5의 같은 기반 agent 대조에서 본다. 기반 선택 spike(P0-T25의 BS-6)에서 도구 loop가 성립하면 `agent`를 넣는다 | 소형 기반에서는 도구 loop가 성립하지 않을 수 있다(docs/18 §6.3) | `agent`가 같은 기반에서 돌지 않았으면 「agent 방식보다」라는 문구를 쓰지 않는다. 층 R과의 비교는 참고선이다 |
| 사용자 원문(CORE-3b) | 배포 전(pretraining, post-training 등의 시점)에 그 정보를 학습시킬 때 Transformer와 Melete의 차이를 본다 | 공통 checkpoint 위의 추가 학습 비교로 얇게 한다(TR-1A, 가정(D-52 추천안 (a))). 처음부터 학습하는 비교는 하지 않는다 | 처음부터 학습하는 비교는 계산이 크다(D-52) | 「공통 checkpoint 위의 추가 학습」 태그 밖으로 넓히지 않는다 |
| 사용자 원문(CORE-6) | 동화로 판단되면 loop가 적고 depth도 적은 빠른 판단 | 깊이를 줄이지 않는다. 어려운 경우에 계산을 더해 순서를 만든다 | 학습 없는 조기 종료는 소형에서 무너진다(LayerSkip Table 2, 1B 중간 층 perplexity 2.2e5). 재귀·깊이 개조는 10^10 token급이다(mechanisms.md 6.2) | 「계산량이 경우 순서대로 배정되었다」까지. 「빠른 판단」, 「적응 계산」 금지(D-84) |
| 사용자 원문(CORE-6) | loop transformer(mixture of recursion)와 mixture of depth의 개념에서 출발 | MoR·MoD는 없다. 형성 경로의 감쇠 loop 창만 선택으로 둔다 | 135M에서 MoR이 vanilla보다 나쁘다(MoR Table 9, mechanisms.md 6.2) | 「MoR을 구현했다」 금지 |
| 사용자 원문(CORE-6) | 형성 때 어떻게 판단하고 forward pass를 어떻게 할지는 해 보면서 결정 | v0의 형성 규칙은 탐색의 출발점이다 | 원문이 열어 둔 항목이다 | OPEN 유지. 「정해진 설계」라고 쓰지 않는다 |
| 사용자 원문(CORE-4) | 추론 때 활성화되는 weight를 어떤 방식으로 모아 schema로 정의 | 변화량의 입력이 FFN 활성이라 변화량은 활성의 사영으로 쓰인다. 활성 상위 뉴런의 집합을 항목에 기록한다. weight 부분집합을 고르지는 않는다 | 활성으로 고르는 이득이 작다(Locas Table 2: perplexity 0.02 ~ 0.04, mechanisms.md 2.3). 활성 한정 갱신은 SPK-1에서 같은 크기로 비교한다 | 「활성화되는 weight의 모음 그 자체」라고 쓰지 않는다. 가정(D-51 추천안) |
| 사용자 원문(CORE-4, CORE-5) | 서로 다른 schema가 시간축에 따라 단조 증가하고, 주어진 context에 따라 적합한 schema를 찾는다 | store의 단위는 context다(context마다 항목 하나, 가정(D-51 추천안 (i))). 구조가 같은 두 context를 한 항목으로 묶지 못한다. 판정의 정답 표지도 context 단위다(§5.4) | 구조 단위로 묶으려면 판정이 구조의 같음을 알아야 하는데 v0의 판정은 서명과 손실의 규칙이다. schema를 「구조를 공유하는 경험의 단위」로 읽는 것은 이 문서의 읽기이고 원문의 문장이 아니다 | 「구조가 같은 context를 알아본다」, 「schema가 형성됐다」를 쓰지 않는다. 가장 비슷한 항목에 근거한 추정의 적중률은 L3 탐색이다(MP-L3-6) |
| 사용자 원문(CORE-4) | 외부 DRAM으로 offload하고 가져다 쓴다 | CPU 서버 gate에서는 GPU가 없어 상주 = runtime의 활성 영역이다. GPU에서 host DRAM(CPU 메모리)으로의 이동은 GPU 인스턴스 run에서만 잰다 | D-59 (a) | CPU 서버 gate의 결과로 「GPU 상주 schema의 DRAM offload」를 주장하지 않는다 |
| 사용자 원문(CORE-5 (c)) | AI가 문맥에 익숙해지고 학습할 기회를 사용자에게 요구 | 응답의 세 요소(잘 모른다는 표시, 가장 비슷한 schema에 근거한 추정, 확인 질문). 「학습 기회의 요구」를 별도 요소로 검사할지는 열려 있다 | docs/09 P1-T20의 OPEN | OPEN 유지 |
| HOPE 논문(arXiv v1 Eq 97) | Hope = 자기 수정 Titans + CMS | 자기 수정이 없다 | 자기 수정은 처음부터 학습한 실험에만 있고 pretrained 위에서 검증된 적이 없다(hope-sleep-sources.md B3-1) | 엄격한 이름 규칙(hope-sleep-sources.md B7-4)으로 이 구성은 「HOPE」가 아니라 「Hope-Attention형」이다. 군 이름은 유지하고 이 사실을 결과마다 적는다 |
| HOPE 논문(§7.3) | CMS 수준의 초기 상태를 pretrained MLP로 둔다 | 기반 FFN을 그대로 가장 느린 수준으로 둔다. 빠른 수준은 down-projection의 low-rank 가지이고 B = 0에서 시작한다 | §7.3의 MLP가 무엇인지와 함수 보존 여부가 명시 없음이다. 같은 MLP의 사슬은 함수 보존이 아니다(hope-sleep-sources.md B3-2, [05-integrated-architecture.md](/home/jimmy/repos/full-continual-learning/docs/05-integrated-architecture.md) §5) | 재현 수준 태그에 「CMS: down-proj 가지(B = 0)」 |
| HOPE 논문(Eq 71) | chunk마다 한 번 갱신 | 조각마다 k_w step(k_w = 1이면 같은 꼴) | 쓰기 step 수에 따른 일반화는 SPK-1이 정한다 | CMS 수준 2 태그는 k_w = 1일 때만. k_w > 1이면 수준 1과 「반복 적용」 표기 |
| Sleep 논문(§3.2 ~ §3.4) | Sleep = Knowledge Seeding(증류와 Learning to Imitate) + Dreaming | Knowledge Seeding의 증류만 둔다. Learning to Imitate의 보상과 Dreaming이 없다 | Dreaming은 SEAL식 RL이라 크고(SEAL 한 round 750 inner loop) 보상 모델이 명시 없음이다(hope-sleep-sources.md B4-2, B4-3) | Sleep 논문 Table 3에서 지식 주입 효과의 대부분이 Dreaming에서 나온다(빼면 n = 1에서 12.4 point, n = 200에서 8.1 point 낮다, B4-5). 「Sleep의 효과」를 원 논문 수준으로 쓰지 않는다. 이름은 「Sleep[KS 증류만]」 |
| Sleep 논문(KS의 Update 단계) | 공고화 뒤 보내는 쪽의 low-rank expert를 리셋 | `hope`는 따른다. Melete의 store 항목은 지우지 않고 공고화 표시만 단다 | 사용자의 「단조 증가」(CORE-4) | 이중 적용 위험이 생긴다(LD-16, MP-L1-8) |
| Sleep 논문(§4.1, 부록 B.3) | 1B 이상(Llama-3.2-1B, Qwen3-1.7B, 3B·8B의 Hope) | 135M 또는 360M | 1B 미만의 보고는 찾지 못했다 | 「소형 기반」 상한 |
| Titans, Titan-Llama | 신경 기억 모듈(NMM): surprise, momentum, forgetting | 기본 구성에 없다. SPK-6 뒤 선택 | NMM이 먼 정보의 유일한 통로일 때 회수가 매우 낮다(Titan-Llama 부록 C.1 Table 4, single needle 최대 4.7%, hope-sleep-sources.md B5-7) | 넣지 않으면 결과에 「NMM 없음」 |

### 1.6 이 문서의 지역 번호

전역 접두와 겹치지 않게 아래 지역 번호를 쓴다. 조사 기록의 번호는 옮기지 않고 위치로 가리킨다.

| 지역 번호 | 뜻 | 조사 기록의 대응 |
|---|---|---|
| CP-1 ~ CP-30 | docs/09 변경 제안. CP-19부터는 검토 반영 때, CP-27부터는 2026-12-23에 더했다 | 없음 |
| MP-L0-n, MP-L1-n, MP-L2-n, MP-L3-n | 증명 수준별 주장. MP-L2-10 ~ MP-L2-12와 MP-L3-6은 검토 반영 때 더했다 | [mechanisms.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/mechanisms.md) 10.1의 시험표를 수준별로 다시 묶었다 |
| SPK-1 ~ SPK-5 | 기제 spike(하루짜리 다섯) | mechanisms.md 10.2의 spike 표, 순서 그대로 |
| SPK-6, SPK-7 | HOPE 구성요소 spike, 증류 공고화 spike | 재료만 있다(hope-sleep-sources.md B8-4, B8-6, B8-7, mechanisms.md 7.5). 절차는 이 문서의 근거 없는 제안 |
| RSK-1 ~ RSK-5, RSK-6 ~ RSK-17 | 위험 | mechanisms.md 10.2의 위험한 가정 다섯, 순서 그대로. 6부터는 이 문서가 더했고 14부터는 검토 반영 때 더했다 |
| OL-1, OL-2, OL-3 | 바깥 loop가 배우는 것: 쓰는 법, NMM(선택), loop 창(선택) | mechanisms.md 9.3의 바깥 loop 항목 |
| LD-1 ~ LD-25 | 이 문서가 더한 설계 결정. LD-17부터는 검토 반영 때 더했다 | §3.10 |
| EXP-n, RUN-n | 실험, 실행 묶음 | 없음 |

### 1.7 용어와 혼동 금지

이 절의 결론: 세 경우의 판정, store의 층, 여섯 시계, 근거의 출처를 가리키는 낱말의 뜻을 계약 코드(`fcl/model/contracts/terms.py`)가 고정한다. 아래 두 표의 글은 그 코드의 글과 같다.

| 용어 | 코드 이름 | 뜻 | 근거 |
| --- | --- | --- | --- |
| schema | 없음 | context별로 떼어 저장한 빠른 가지의 변화량(A와 B). 한 번에 하나만 활성 slot에 올린다. | 21-p1-melete-mvp.md 3.4절, 1.5절; 20-melete-core.md 2절(CORE-4), 6.3절, 9절(「P1 상세 계획이 원문과 다르게 가는 점」) |
| schema store | 없음 | schema를 두고 늘리고 내리고 다시 가져다 쓰는 곳. 항목은 지우지 않고 세 층 사이를 옮긴다. | 20-melete-core.md 2절(CORE-4), 3절; 21-p1-melete-mvp.md 3.4절 |
| context switch | 없음 | 주어진 context에 맞는 schema를 찾고 동화, 조절, 형성 가운데 하나로 가는 과정. | 20-melete-core.md 2절(CORE-5), 3절 |
| 동화 | assimilate | 맞는 schema를 찾았고 더할 정보가 없다. schema를 그대로 써서 추론한다. | 20-melete-core.md 2절(CORE-5), 3절; 21-p1-melete-mvp.md 3.2절, 3.4절, 3.5절, 3.9절 |
| 조절 | accommodate | 맞는 schema를 찾았고 더할 정보가 있다. 그 schema를 online update한다. | 20-melete-core.md 2절(CORE-5), 3절; 21-p1-melete-mvp.md 3.5절; 18-poc-nonparametric.md 3.9절 |
| 형성 | form | 맞는 schema를 찾지 못했다. 잘 모른다고 밝히고, 가장 비슷한 schema로 추론해 되묻고, 학습할 기회를 얻어 새 schema를 만든다. | 20-melete-core.md 2절(CORE-5), 3절; 21-p1-melete-mvp.md 3.5절 |
| 되묻기 | 없음 | 형성에서 내는 응답. 잘 모른다는 표시, 가장 비슷한 schema에 근거한 추정, 확인 질문의 세 요소를 갖는다. | 20-melete-core.md 2절(CORE-5); 09-roadmap.md 5절 P1의 「성립하는 보장」 (10); 21-p1-melete-mvp.md 3.5절 |
| 정답 표지 | 없음 | 생성기가 조각과 질문에 붙이는 평가자의 표지. 학습자의 판정의 정답이라고 말할 수 없다. | 18-poc-nonparametric.md 3.9절 |
| 활성 slot | 없음 | schema 하나의 변화량을 복사해 올려 추론과 쓰기에 쓰는 자리. 하나뿐이다. | 21-p1-melete-mvp.md 3.4절, 3.5절 |
| 올리기 | 없음 | 텐서를 활성 slot에 복사하는 일. 기반 가중치에 합치지 않는다. | 21-p1-melete-mvp.md 3.4절 |
| 층 이동 | 없음 | 항목을 상주, 내린 것, 보관 사이에서 옮기는 일. 옮겨도 항목의 version과 내용 hash가 그대로다(이 계약이 정한 것). | 21-p1-melete-mvp.md 3.4절, 2.2절(MP-L0-2: 왕복 뒤 텐서 bytes의 hash와 출력이 같다) |
| 상주 | resident | runtime의 활성 영역에 있는 항목의 층. | 21-p1-melete-mvp.md 3.4절 |
| 내린 것 | lowered | 활성 영역 밖의 host 메모리에 있는 항목의 층. | 21-p1-melete-mvp.md 3.4절 |
| 보관 | archived | 디스크에 있는 항목의 층. | 21-p1-melete-mvp.md 3.4절 |
| Sleep | 없음 | store 항목(store가 있는 Melete 군)이나 빠른 상태(HOPE 군과 store가 없는 `mel-nostore`)를 teacher로 두고, 그것을 올리지 않은 student에 느린 수준의 low-rank expert를 더해 증류하는 일. store는 지우지 않는다. | 21-p1-melete-mvp.md 3.7절, 3.2절(표의 Sleep 행) |
| 공고화 표시 | 없음 | Sleep 뒤의 항목에 다는 표시(Sleep version). 표시가 있는 항목은 읽기 전용이다. | 21-p1-melete-mvp.md 3.4절(계보의 「Sleep version과 공고화 표시」), 3.7절의 「뒤처리」 |
| 경험 | 없음 | 외부에서 받은 서로 다른 관측의 수. 같은 조각을 다시 읽어도 늘지 않는다. | 07-state-and-storage.md 1절; 18-poc-nonparametric.md 5.3절의 「외부 고유 경험 N」; source_ledger.py 모듈 설명 |
| root | 없음 | 관측 하나의 출처. 조각의 piece_id와 글의 내용 hash로 가리킨다. | 07-state-and-storage.md 1절; 18-poc-nonparametric.md 2.1절, 2.3절; canon.py root_id; store.py CALLER_KEYS; state_store.py 모듈 설명(bundle manifest v0의 표) |
| 재전송 | 없음 | 이미 받은 것과 piece_id와 글이 같은 입력을 다시 받는 일. 같은 root이고 경험이 늘지 않는다. | 09-roadmap.md 5절 P1의 P1-T01, 5절 P1의 「성립하는 보장」 (1); canon.py root_id |
| token 위치 | 없음 | 실제 token sequence에서의 위치. recursion이 올라도 늘지 않는다. | 07-state-and-storage.md 1절, 3절 |
| recursion index | 없음 | 같은 관측에 대한 내부 계산의 깊이. 0에서 시작하고 한 번 더 계산할 때마다 1 오른다. | 07-state-and-storage.md 1절, 3절; 16-ideal-blueprint.md 5절의 FL-2, 5절의 FL-3; 20-melete-core.md 4절; 21-p1-melete-mvp.md 3.2절, 4.3절 |
| optimizer step | 없음 | 실제로 한 update의 수. forward의 수가 아니다. | 07-state-and-storage.md 1절 |
| sleep 시계 | 없음 | 이 state의 계보에서 끝난 Sleep의 횟수. | 09-roadmap.md 5절 P1의 「성립하는 보장」 (2)와 P1-T01; 21-p1-melete-mvp.md 3.7절 |
| wall time | 없음 | 실제로 걸린 시간. 단조 시계로 재고, 단조 값은 한 프로세스의 것끼리만 뺀다. | 07-state-and-storage.md 1절; 18-poc-nonparametric.md 5.1절(e2e 시간의 행); clock.py 모듈 설명 |
| 관측 | observed | 사용자가 넣은 조각. 근거 root로 세는 것은 이것뿐이다. | 07-state-and-storage.md 2절; 18-poc-nonparametric.md 7.1절(V0-24) |
| 파생 | derived | 관측도 생성도 아닌 표시. 검색 색인, agent 작업 디렉터리의 구조, 사례 record에 붙는다. | 18-poc-nonparametric.md 2.3절의 저장 단위 표; 07-state-and-storage.md 7절(「증거 계보와 색인 재구축」의 제안 문단) |
| 생성 | generated | 모델이 만든 글(요약, 노트, 추상화 문장). 학습 신호로 쓸 수 있지만 관측으로 올리지 않고 독립 근거로 세지 않는다. | 07-state-and-storage.md 2절; 18-poc-nonparametric.md 7.1절(V0-24) |
| replay | 없음 | 이미 받은 조각을 다시 읽는 일. 새 경험이 아니다. | 16-ideal-blueprint.md 2.4절; 21-p1-melete-mvp.md 3.7절; 09-roadmap.md 5절 P1의 「성립하는 보장」 (2)와 (5) |

| 이름 | 섞지 않는 둘 | 막는 검사 |
| --- | --- | --- |
| loop-not-experience | 같은 입력의 내부 계산 / 새 경험 | clocks.check_transition |
| replay-not-experience | replay나 Sleep / 새 경험 | clocks.check_transition |
| loop-not-token | recursion이 오르는 것 / token 위치가 움직이는 것(수가 늘거나 sequence id가 바뀜) | clocks.check_transition |
| recursion-not-observation | recursion의 깊이 / 관측 횟수 | clocks.check_transition, clocks.Clocks |
| forward-not-optimizer | update 없는 forward / optimizer step | clocks.check_transition |
| optimizer-not-sleep | update 한 번(optimizer step) / Sleep 한 번이 끝난 것(sleep 시계) | clocks.check_transition |
| wall-not-count | 시간 / loop 수나 다른 수 | clocks.Clocks, clocks.ticks |
| wall-across-processes | 한 프로세스의 단조 시계의 점 / clock_id가 다르거나 거꾸로 간 점(resume만 clock_id가 달라야 하고 그때는 단조 값이 작아도 된다) | clocks.check_transition, clocks.elapsed_ms |
| token-position-not-cost | 한 sequence에서의 token 위치 / 장부의 token 합 같은 맨 정수나 다른 sequence의 위치 | clocks.ticks, clocks.Clocks |
| layer-not-version | store 층을 옮기는 것 / 항목의 version이나 내용 hash가 바뀌는 것 | placement.check_move |
| layer-not-active | store 층 / 활성 slot에 올라 있음 | placement.Placement |
| consolidation-not-future | 항목의 공고화 표시 / 지금의 sleep 시계보다 뒤의 번호 | placement.check_consolidation |
| resend-not-root | 같은 입력의 재전송 / 새 root | source.Evidence.receive |
| same-id-not-same-root | piece_id가 같고 글이 다른 조각 / 먼저 받은 조각과 같은 root | source.Evidence.receive |
| generated-not-observed | 모델이 만든 글이나 파생물 / 관측 root | source.Evidence.receive |
| internal-not-evidence | observe가 아닌 원인에서 근거 목록에 더하거나 바꾼 root(check_evidence가 막는다)와, replay 자료나 생성물의 계보에 적은 받은 적 없는 root(check_used_roots가 막는다) / 근거 root | source.check_evidence, source.check_used_roots |

문서끼리 다르게 적은 곳과 이 계약이 정한 것은 `python -m fcl.model.contracts.terms`가 용어마다 낸다.

- level clock: CMS 기억마다의 주기다. P1의 기본 구성에 중간 수준 가지가 없고, docs/21 9.1절의 계약 작업이 드는 시계 여섯에 없다.
- schema version: 금지하는 혼동이 「항상 최신이 가장 적합함」이다. 고르는 규칙의 문제라 타입으로 거부할 입력이 없다.
- parameter/representation version: 금지하는 혼동이 「shape가 같으면 호환됨」이다. 시험대의 REVISION_MISMATCH와 뒤의 상태 계약이 맡는다.

## 2. 메커니즘의 증명

이 절의 결론: 「메커니즘의 증명」은 L0 동작의 주장 전부와 L1 인과의 사전 명세 주장이 PASS인 상태로 정의한다. context switch의 주장은 이름 문자열이 없는 「단서가 어려운 칸」에서 문자열 라우터를 넘어야 한다. system 1/2의 주장은 같은 평균 계산에서 거꾸로 배정한 대조를 넘어야 하고, 넘지 못하면 「구성 확인」으로만 보고한다. 학습한 군의 이득은 바깥 loop 학습만으로 얻는 바닥 위의 값으로 센다. L2(효용의 첫 판독)는 결과 상태만 보고하고 L3(원인의 탐색)은 탐색 기록이다. L1을 어느 등급으로 판정할지는 결정 후보 D-79다. 이 정의는 이 계획의 설계 결정(MD-1203-11)을 2026-12-03의 독립 기술 검토에 맞춰 고친 것이다. 모두 PROPOSAL이며 사용자가 정한 것이 아니다.

### 2.1 「증명」의 정의

| 수준 | 무엇을 보이나 | 어디서 | 판정 | 등급 |
|---|---|---|---|---|
| L0 동작 | 기제가 정의대로 돈다. 실제 시스템의 결정론 시험이다. 구성상 참인 항목은 「구성 확인」으로 따로 표시한다 | 실제 CLI, 실제 가중치, dev 세계 | 결정론 시험 PASS(예외 0) | 1 계약 |
| L1 인과 | 기제를 빼거나 바꿔 끼우면 결과가 예측한 방향으로 달라진다 | 봉인 세계(sealed cohort) | 사전 명세한 형식의 PASS | 2, D-79 (b)면 주장 단위로 3 시도 |
| L2 효용의 첫 판독 | 같은 기반의 세 군 비교(TR-1B, 분량 칸별, 다섯 값. Transformer 쪽 주 비교는 같은 노출을 받은 적응 arm)와 배포 전 학습 비교(TR-1A, 얇게), 정보량 곡선과 손익 교차 | 봉인 세계 | 결과 상태(PASS, FAIL, INCONCLUSIVE)를 보고 | 2 |
| L3 탐색 | 이득의 원인이 schema인가(2026-11-22 기록의 B1·B2), 구조가 같은 context에서의 추정 | dev와 봉인 세계의 일부 | 기술 보고 | 2 이하 |

- **증명의 조건.** 「메커니즘의 증명」 = MP-L0-1 ~ MP-L0-9가 모두 PASS + MP-L1-1 ~ MP-L1-9가 모두 사전 명세 판정 PASS.
- **기제별 상태.** store는 MP-L1-1·2·3, context switch는 MP-L1-4·5·6·7, Sleep은 MP-L1-8, system 1/2는 MP-L1-9다. MP-L0-6(장부의 계산량 순서)은 봉인한 구성에서 저절로 성립하므로 「구성 확인」이고 증명의 근거로 세지 않는다.
- **system 1/2가 통과하지 못할 때.** MP-L1-9가 PASS가 아니면(FAIL, INCONCLUSIVE, 대조를 빼서 NOT RUN) system 1/2는 「구성 확인만」으로 보고하고 「세 기제의 증명」이라고 쓰지 않는다. 그때 쓸 수 있는 말은 「store, context switch, Sleep의 증명과 system 1/2의 구성 확인」이다. MP-L1-9가 통과해도 「빠른 판단」은 증명하지 않는다(v0는 깊이를 줄이지 않는다).
- **context switch의 범위.** context switch의 찾기 주장(MP-L1-4)은 단서가 어려운 칸(§5.5)에서만 한다. 단서가 쉬운 칸(장소와 사람 이름이 보이는 조각)에서는 문자열 라우터와 같아도 되고, 그 칸에서는 판정에 관한 주장을 하지 않는다.
- **바닥 위의 이득.** 학습한 군(`hope`, `mel-*`)과 같은 노출을 받은 Transformer 적응 arm은 같은 생성기의 학습 세계로 학습했다. 그래서 정보 D 없이 얻는 점수가 있을 수 있다. 바닥 조건 둘((i) D 없음 (ii) 같은 family의 다른 세계의 D)을 재고(MP-L2-10), 이득은 이 바닥 위의 값으로 보고한다.
- **증명이 성립해도 쓸 수 있는 것.** 「이 지어낸 템플릿 세계의 구조 family 둘, 이 소형 기반, 이 seed 집합에서 세 기제와 Sleep이 정의대로 돌았고 인과 개입에 예측한 방향으로 반응했다」. system 1/2가 통과하지 못하면 위의 좁힌 문장을 쓴다. 등급 3을 받은 주장에는 범위 태그와 함께 「대조군 대비 우위(PASS)」를 쓴다.
- **증명이 성립해도 쓸 수 없는 것.** 「schema가 형성됐다」(docs/09 §3 문구 규칙 6), 「일반화」, 「빠른 판단」, 「계산 절감」, 「자연어 일반」, 「다른 모델에서도」, 「HOPE·Sleep을 재현했다」, 「구조가 같은 context를 알아본다」(v0의 store 단위는 context다, §1.5).

### 2.2 주장과 판정의 표

통과 형식의 기호: 형식 A(대조 우위) = world 단위 쌍 차이의 평균 ≥ [δ]이고 다중 비교 보정 뒤 95% 구간의 하한 > 0. 형식 B(보호·비열등) = 차이의 구간 하한 ≥ −[ε]. 한쪽 검정은 표에 따로 적는다. 형식 C(계약) = 결정론 시험 전부 PASS. 형식 D(비용-품질) = 같은 품질 [q*]에서의 비용 비교. 형식 E(기술) = 수치와 구간만. 이 형식은 [data-spec.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/data-spec.md) 9.2와 docs/18 §7.2의 것이다. 「실패했을 때의 해석」은 [mechanisms.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/mechanisms.md) 10.1을 옮기고 다듬었다. 「맞는 항목」은 context 단위로 정한다(§5.4).

**L0 동작 (dev 세계, 자동 테스트)**

| 번호 | 기제 | 수준 | 개입 또는 시험 | 지표 | 통과의 형식 | 실패했을 때의 해석 | 관련 arm |
|---|---|---|---|---|---|---|---|
| MP-L0-1 | HOPE(Sleep) 구성 | L0 | 빠른 가지(B = 0)와 선택 구성요소를 붙인 직후, slot을 비운 출력을 기반과 비교한다 | 출력 log-prob의 최대 차이, greedy token 일치 | 형식 C: 같은 장치에서 허용오차(§7.6) 안 | 붙이는 방식의 버그다. 계약 FAIL이고 뒤의 결과가 모두 무효다 | 모든 학습 군 arm |
| MP-L0-2 | store | L0 | 내리기에서 올리기까지 왕복(상주, 내린 것, 보관, 다시 상주) | 텐서 bytes hash, 같은 질문의 출력, 층별 적재 지연 | 형식 C: hash와 출력이 같다. 지연은 기록만 | 직렬화나 dtype의 버그다(계약 FAIL). 지연이 크면 파일 열기와 Python 부담이다(측정만 보고) | mel-full, 보장 (8) |
| MP-L0-3 | store | L0 | 투입, 내리기, Sleep, source 철회 전후의 항목 수와 원장 hash chain | 항목 수, 보관 층을 포함한 전체 bytes, chain 검증 | 형식 C(보존의 검사): 같은 실행의 앞뒤를 견주어 항목 수와 bytes가 줄지 않고 chain이 검증된다. 철회된 항목과 그 계보(`parent_versions`, `source_root_ids`)는 철회 표시로 남고 후보 검색에서 빠진다(LD-12). 이 값들은 「그 source 없이 재생한 결과」와 견주지 않는다. 재생과 견주는 범위는 §8.3의 표 (다)다(PROPOSAL) | 조용한 삭제다(docs/09 §7의 금지). 계약 FAIL | mel-full |
| MP-L0-4 | store, context switch | L0 | 항목 A를 조절한 뒤 다른 항목과 전역 상태를 검사한다. 공고화 항목 위의 조절이 자식 항목으로 가는지 본다 | 다른 항목과 공고화 항목의 텐서 hash, key, 통계, optimizer moment, 감쇠가 닿는 상태 | 형식 C: 올린 항목 밖은 byte 단위로 같다. 공고화 항목은 쓰이지 않는다(LD-17) | slot 공유 버그나 전역 상태의 누출이다(docs/09 P1-T11 OPEN). 계약 FAIL | mel-full, 보장 (9) |
| MP-L0-5 | context switch | L0 | 같은 입력과 같은 state로 두 번 판정한다. runtime에서 oracle 경로를 열어 본다 | 경우의 일치, trace 필드(경우, f, G, z, 후보 순위, 올린 항목, 대기 context, 임계 버전, FLOPs)의 완비, 판정 입력의 출처 | 형식 C: 일치 100%, 빠진 필드 0, oracle 접근 0. 고유명 추출기와 문단 나누기도 learner 파일만 읽는다 | 비결정 연산이나 숨은 입력이다. 계약 FAIL | 모든 mel- arm |
| MP-L0-6 | system 1/2 | L0 | 구성 확인: 경우별 계산을 장부와 실측으로 잰다 | 장부 FLOPs, 같은 입력의 wall time 평균과 분위 | 형식 C(구성 확인): 장부의 순서(동화 < 조절 < 형성)는 봉인한 구성(n_f ≥ k_w)에서 저절로 성립한다. 증명의 근거로 세지 않는다. wall time의 순서는 형식 E | 장부의 순서가 깨지면 경우마다 다른 경로를 타지 않는 버그다 | mel-full |
| MP-L0-7 | context switch(형성) | L0 | 형성이나 답 불가로 판정된 입력의 응답 형식을 검사한다 | 세 요소의 존재, evaluator의 보류 정규식 일치 | 형식 C: 100%(틀과 slot으로 만들므로 구성상 성립해야 한다) | 응답 틀의 버그다 | mel-full, mel-nostore |
| MP-L0-8 | Sleep | L0 | Sleep 전후의 state version, 항목의 공고화 표시, Sleep 전 state의 복원 | 계보 필드, 표시, 복원 뒤의 출력 | 형식 C: 계보가 남고 Sleep 전 state를 복원하면 출력이 같다 | 계보 누락이다. 계약 FAIL | hope, mel-full, 보장 (11) |
| MP-L0-9 | 공통 | L0 | 모든 결과의 재현 수준 태그, 원장 합계 대 보고서 합계, 예산 위반 run | 태그 누락 수, 합계 차이, INVALID 처리 | 형식 C: 누락 0, 차이 0, 위반 run은 INVALID | 보고 생성기의 버그다 | 모든 arm |

시험마다 값을 어느 파일의 어느 칸에서 읽는지와 아직 자리가 없는 값은 `fcl/model/contracts/l0.py`에 있다(`python -m fcl.model.contracts.l0`). 아홉 모두 NOT RUN이다.

**L1 인과 (봉인 세계, 사전 명세)**

| 번호 | 기제 | 수준 | 개입 또는 시험 | 지표 | 통과의 형식 | 실패했을 때의 해석 | 관련 arm |
|---|---|---|---|---|---|---|---|
| MP-L1-1 | store | L1 | context i의 질문에 그 context의 항목(맞는 항목) 대신 틀린 항목(이웃 context, 먼 context), 비움, 층별 norm을 맞춘 무작위 변화량을 올린다 | 정답률: 맞는 항목, 틀린 항목, 비움, 무작위 | 형식 A: 맞는 항목 − 비움 ≥ [δ], 맞는 항목 − 이웃 항목 ≥ [δ], 맞는 항목 − 무작위 ≥ [δ]. 한쪽 검정: 무작위 − 비움 ≤ +[ε], 곧 무작위가 돕지 않는다 | 맞는 항목과 틀린 항목이 같으면 내용이 context 특이적이 아니다. 무작위가 비움보다 나으면 이득은 내용이 아니라 분포 이동이다. 무작위가 비움보다 나쁜 것은 실패가 아니다(출력 교란). 맞는 항목이 비움과 같으면 쓰기가 질문에 쓰이지 않는다(RSK-1) | mel-full, mel-randdelta, mel-oracle(진단) |
| MP-L1-2 | store | L1 | 쓴 뒤 그 항목을 store에서 빼고 정규 질문 경로로 답한다. 다른 후보가 올라갈 수 있다(Sleep 전) | 그 context 질문의 정답률 | 형식 A: 항목이 있을 때 − 뺐을 때 ≥ [δ]이고 둘 다 정규 경로다. 뺐을 때와 바닥 (i)의 차이는 형식 E | 빼도 유지되면 지식이 다른 항목, 기반의 사전 지식, 바깥 loop가 배운 family 지식, 질문의 단서에서 왔다 | mel-full |
| MP-L1-3 | store | L1 | 떼어 저장의 유무: `mel-full` 대 `mel-nostore`, 그리고 총 파라미터를 맞춘 `mel-nostore-cap`. A → B → A 재방문과 여러 context의 교대 | A 재방문 정답률(core 문항의 유지), 간섭 delta_int, 원능력 | 형식 A: 재방문 정답률 차이 ≥ [δ]를 두 대조 각각에 대해. 형식 B: 원능력 하락 ≤ [ε] | `mel-nostore`만 이기고 `mel-nostore-cap`을 넘지 못하면 이득은 떼어 저장이 아니라 총 용량에서 왔다. 둘 다 같으면 쓰기 압력이 약하거나 판정이 틀려 `mel-full`도 섞였다(RSK-3). 검증 횟수, 통계, 형성의 차이는 §3.2의 표로 밝힌다 | mel-full, mel-nostore, mel-nostore-cap |
| MP-L1-4 | context switch | L1 | 찾기의 기여: 단서가 어려운 칸(§5.5)에서 `mel-full` 대 `mel-lexroute`(learner 쪽 문자열 라우터). 덧붙여 같은 칸에서 `mel-randjudge`, `mel-noswitch` 대비 | 단서가 어려운 조각에 근거가 있는 문항의 정답률(주), 그 조각이 맞는 항목에 쓰인 비율(기술) | 형식 A: 단서가 어려운 칸에서 mel-full − mel-lexroute ≥ [δ_hard]. mel-randjudge, mel-noswitch와도 형식 A. 단서가 쉬운 칸은 형식 E만 | lexroute와 같으면 찾기의 이득은 이름 문자열 일치를 넘지 않는다. randjudge와만 다르면 판정이 쓰기를 거르는 효과는 있으나 찾기는 문자열 수준이다 | mel-full, mel-lexroute, mel-randjudge, mel-noswitch |
| MP-L1-5 | context switch | L1 | 항상 쓰기: `mel-full` 대 `mel-alwayswrite` | 원능력(일반 글 KL, 상식 선택형), 간섭, 정답률, 쓰기 수 | 형식 A(보호 지표 쪽): alwayswrite의 원능력 하락이나 간섭이 mel-full보다 [δ] 이상 크다. 정답률은 형식 E | 차이가 없으면 쓰기 예산이 작아 해가 보이지 않는다 | mel-full, mel-alwayswrite |
| MP-L1-6 | context switch(조절) | L1 | 나중 정보가 앞 정보를 고친 사건(revise)이 있는 world에서 칸 경계의 문항을 묻는다. 대조: (가) 그 수정 조각만 동화로 강제하고 뒤의 stream은 그대로 흘린 가지(evaluator 개입) (나) `mel-randjudge`. 사건 직전과 직후의 복사본 질문은 기술 지표다 | 고친 사실의 교체율, 옛 값의 비율(stale), 같은 항목의 다른 사실 보존 | 형식 A: 교체율(mel-full) − 교체율(강제 동화 가지) ≥ [δ], 교체율(mel-full) − 교체율(mel-randjudge) ≥ [δ]. 형식 B: 다른 사실의 하락 ≤ [ε]. 다른 항목은 MP-L0-4가 본다. 직전과 직후의 차이는 형식 E | 강제 동화 가지와 같으면 교체가 그 조각의 조절에서 오지 않았다(뒤 조각의 증거나 다른 항목이 새 값을 냈다). randjudge와 같으면 수정 조각을 맞는 항목의 조절로 보내는 판정이 기여하지 않는다. 교체가 안 되면 쓰기 step이나 크기가 부족하다(옛 값을 지우는 쓰기 수는 step 크기에 반비례, mechanisms.md 3.5). 다른 사실이 깨지면 쓰기가 과하다 | mel-full, mel-randjudge |
| MP-L1-7 | context switch(형성) | L1 | 형성 뒤 새 항목: 되묻기, 대본 답 또는 같은 대기 context의 조각 m개, 새 항목(LD-18). 새 항목을 뺀 대조 | 그 context 질문의 정답률(새 항목 있음 대 뺌), 질문 경로가 새 항목을 고른 비율 | 형식 A: 있음 − 뺌 ≥ [δ]. 고른 비율 ≥ [q_route] | 새 항목을 고르지 않으면 key나 질문 경로의 문제다. 정답률이 같으면 쓰기가 질문에 쓰이지 않는다 | mel-full, mel-noask(선택) |
| MP-L1-8 | Sleep | L1 | Sleep의 유무와 Sleep 뒤 항목 제거: `mel-full` 대 `mel-nosleep`, `replay-only`. Sleep 뒤 항목을 올리지 않고 답하게 한다 | 공고화율 R_c, 이중 적용 검사, 원능력 | 형식 A: R_c의 구간 하한 > [r_min]. 형식 B: Sleep 뒤 올림 강제 − 안 올림 ≥ −[ε], 원능력 하락 ≤ [ε] | R_c가 0에 가까우면 증류가 공고화를 못 했다. 올림 강제가 나쁘면 이중 적용이다. replay-only와 같으면 teacher가 기여하지 않는다 | mel-full, mel-nosleep, replay-only, hope, hope-nosleep |
| MP-L1-9 | system 1/2 | L1 | 같은 평균 계산에서 세 배정: 판정 기반(`mel-full`), 무작위 배정(`mel-randalloc`), 거꾸로 배정(`mel-revalloc`). 쓰기 결정(어느 조각을 어느 항목에 쓰는가)은 셋이 같고 계산의 양만 다르다(LD-24) | 과제 유형별 정답률. 평균 FLOPs는 허용오차 [τ_C] 안에서 같게 맞춘다 | 형식 A: mel-full − mel-revalloc ≥ [δ]. 형식 B: mel-full − mel-randalloc ≥ −[ε] | 거꾸로 배정과 같으면 경우에 따른 계산 배정이 품질에 기여하지 않는다. 이때 system 1/2는 「구성 확인만」이다(§2.1) | mel-full, mel-revalloc, mel-randalloc |

공고화율의 식: `R_c = (acc_항목제거 − acc_기반) / (acc_Sleep전_올림 − acc_기반)` (mechanisms.md 7.3). 분모가 [자리표시]보다 작은 world는 계산하지 않고 개수를 보고한다.

**L2 효용의 첫 판독 (봉인 세계, 등급 2)**

| 번호 | 기제 | 수준 | 개입 또는 시험 | 지표 | 통과의 형식 | 실패했을 때의 해석 | 관련 arm |
|---|---|---|---|---|---|---|---|
| MP-L2-1 | 세 군(TR-1B) | L2 | `mel-full` 대 `hope`. 같은 기반, 분량 칸별 | 과제 유형별 정답률(recall, combine, revise, transfer), 다섯 값 | 형식 A(대비마다 Holm). 주 칸은 near(가정) | docs/09 §7의 「Melete가 같은 기반의 HOPE(Sleep)보다 낫지 않다」 행 | mel-full, hope |
| MP-L2-2 | 세 군 | L2 | `mel-full` 대 같은 노출을 받은 Transformer 적응 arm 가운데 가장 강한 것(`ctx-full-adapt`, `rag-adapt` 가운데 dev-B에서 정해 봉인). 학습하지 않은 arm과의 차이는 참고 | 같음 | 형식 A. 학습하지 않은 arm(`base`, `ctx-full`, `ctx-compact`, `rag`, `np0`)과의 차이는 형식 E | docs/09 §7의 「같은 기반의 Transformer 방식보다 낫지 않다」 행 | mel-full, ctx-full-adapt, rag-adapt, base, ctx-full, ctx-compact, rag, np0 |
| MP-L2-3 | 세 군 | L2 | `hope` 대 같은 노출을 받은 Transformer 적응 arm 가운데 가장 강한 것 | 같음 | 형식 A(secondary) | HOPE(Sleep) 구성이 기여하지 않는다 | hope, ctx-full-adapt, rag-adapt |
| MP-L2-4 | 보호 | L2 | unknown 정확도, 답 가능 문항의 spurious_hold, 원능력, 칸 사이 core 문항의 유지, 간섭 | data-spec.md 8.2 ~ 8.4의 정의 | 형식 B | 보호 지표 퇴행은 docs/09 §7의 자동 중단이다 | 학습 arm 전부 |
| MP-L2-5 | TR-1A | L2 | `ft-full-adapt`, `ft-lora-adapt`, `ft-replay-adapt`(같은 노출의 출발점, 주 비교) 대 `hope`, `mel-full`(시간순 경험). 기반에서 시작한 `ft-full`, `ft-lora`, `ft-replay`는 참고 | closed-book 정답률, 간섭 probe, 노출량과 계산 | 형식 D(같은 계산 지점)와 형식 E | 「공통 checkpoint 위의 추가 학습」 태그 밖으로 넓히지 않는다 | 위 arm |
| MP-L2-6 | 학습 레시피 | L2 | `mel-full` 대 `mel-untrained`. 쓰기 일반화의 세 층(같은 표면, 다른 표면, 구조 추론) | 층별 정답률 | 형식 A(secondary) | 같으면 바깥 loop가 기여하지 않는다. 학습된 구조의 이득을 주장하지 않는다 | mel-full, mel-untrained |
| MP-L2-7 | context switch | L2 | 판정 품질: context 단위 표지 대 규칙 판정(이웃 층, 단서가 어려운 칸, 나머지를 따로), 경계 검출, oracle과의 차이. 형성 표지와의 일치율은 버퍼 크기 m과 표지 창의 민감도와 함께 낸다 | macro-F1, 신호별 AUROC, 경계 검출 재현율과 정밀도, mel-oracle − mel-full | 형식 E. 형성 표지 일치율은 L1의 근거로 세지 않는다 | 이웃 층이나 단서가 어려운 칸에서만 무너지면 서명의 한계다(RSK-2) | mel-full, mel-oracle, mel-lexroute |
| MP-L2-8 | 되묻기 | L2 | 되묻기의 과도와 부족 | ask recall과 precision, 불필요한 되묻기율, Composite Risk, 이웃 표지 top-1·top-3, 추정 정확도(mechanisms.md 5.4) | 형식 E. 되묻기 비율이 상한 [자리표시]를 넘으면 docs/09 §7의 「되묻기가 과도하다」 행 | 판정 임계, store 단위의 크기, 생성기 중 무엇의 문제인지 가른다 | mel-full, mel-noask |
| MP-L2-9 | 비용 | L2 | 다섯 값과 Melete 쪽 장부(투입 중 계산, Sleep, store 증가, 적재 지연). 같은 품질에서의 비용. 파생값: 손익 교차(누적 비용 곡선이 `mel-full`과 비교 arm 사이에서 교차하는 조각 수. 준비 비용을 넣은 것과 뺀 것 둘 다) | docs/18 §5의 정의. 손익 교차는 장부에서 계산하고 새 실행이 없다 | 형식 D와 E. stream 안에서 교차하지 않으면 「교차 없음」으로 적는다 | 시간만으로 군의 우열을 결론짓지 않는다(§7.7) | 모든 arm |
| MP-L2-10 | 바닥 | L2 | 학습한 군의 바닥과 누수: `mel-full`, `hope`, 적응 arm에서 (i) D 없음 (ii) 같은 family의 다른 세계 D로 같은 질문을 묻는다. D 없이 묻는 누수 점검을 학습된 checkpoint로도 잰다 | 정답률. 이득은 바닥 위의 값으로 보고한다 | 형식 E. dev에서 바닥이 chance + [ε]를 넘는 칸은 봉인 전에 「바닥 높음」으로 표시하고 헤드라인에서 뺀다 | 바닥이 높으면 바깥 loop나 adapter가 family 수준의 사전 지식(F2의 공통 규칙, 공유된 답 어휘)을 배웠다(RSK-14) | mel-full, hope, ctx-full-adapt, rag-adapt |
| MP-L2-11 | system 1/2 | L2 | 배정의 기술 지표: 배정된 계산량과 독립 난이도(slot을 비운 손실, 생성기의 변화 종류)의 순위 상관. `mel-fixdepth`와의 같은 입력 비교 | 순위 상관, 정답률, FLOPs | 형식 E | 상관이 0에 가까우면 판정이 어려움을 따라 계산을 배정하지 않는다 | mel-full, mel-fixdepth |
| MP-L2-12 | 정보량 | L2 | 정보량 판독: 같은 세계의 stream을 넣는 동안 0.25W, 0.85W, 2W 지점의 state에서 그 칸의 문항을 묻는다(분량 칸이 같은 세계의 앞부분이라 한 stream으로 세 점을 얻는다). 세 군과 같은 노출을 받은 적응 arm | 「목표 품질 q에 처음 이른 칸」(세 수준뿐인 거친 N*)과 그 지점까지의 장부 누적 계산(C*). q는 봉인 때 사전 명세한다(P1-T14) | 형식 E. 우열을 판정하지 않는다. 이르지 못하면 「미도달」, 한도를 넘으면 「불가」로 적는다 | 세 점보다 촘촘한 곡선은 P1에서 약속하지 않는다 | mel-full, hope, ctx-full-adapt, rag-adapt |

**L3 탐색 (dev와 봉인 세계의 일부)**

| 번호 | 기제 | 수준 | 개입 또는 시험 | 지표 | 통과의 형식 | 실패했을 때의 해석 | 관련 arm |
|---|---|---|---|---|---|---|---|
| MP-L3-1 | 원인(B1) | L3 | 같은 경험 뒤 설명을 뺀 인출. teaching 조건 대 induction 조건 | acc(stated) − acc(induced) | 형식 E | 탐색이다 | hope, mel-full |
| MP-L3-2 | 원인(B2) | L3 | 관련 이력 대 무관 이력 대 이력 없음 | G_rel-unrel(n_T), 목표 품질까지의 n_T | 형식 E | 「schema가 형성됐다」를 쓰지 않는다 | hope, mel-full, ctx-full, ctx-full-adapt |
| MP-L3-3 | store 용량 | L3 | context 수 N = 2, 4, 8, 16, 32 | 정답률 대 N | 형식 E | 급락 지점이 용량 한계(rank, key 구분)다 | mel-full |
| MP-L3-4 | context switch | L3 | 정합 임계 τ_f의 스윕 | 잘못 올린 비율 대 품질의 곡선 | 형식 E | 곡선이 평평하면 틀린 항목의 피해가 작아 판정이 덜 중요하다 | mel-full |
| MP-L3-5 | 형성 | L3 | 낯선 구조 F3의 context를 D에 넣는 선택 실험(dev 전용) | 형성 비율, 되묻기 지표 | 형식 E | 설계자가 본 구조이므로 미지의 구조가 아니다(data-spec.md 7.2) | mel-full |
| MP-L3-6 | 구조가 같은 context | L3 | 구조가 같은 context(같은 규칙표의 iso context, 같은 F2 규칙의 새 house)의 첫 조각들에서 가장 비슷한 항목에 근거한 추정이 맞는 비율. schema 단위 표지와의 일치 | 추정 정확도, 일치율 | 형식 E | v0의 store 단위는 context라 구조를 묶지 못한다(§1.5). 이 값은 뒤 phase의 출발점이다 | mel-full |

### 2.3 판정의 통계

이 절의 결론: 반복 단위는 world다. 모든 arm은 같은 world, 같은 문항을 받는다. 구간은 세계와 seed의 두 층으로 낸다. seed 수와 판정 값은 결과를 보기 전에 봉인한다.

- **단위와 쌍.** world 단위 쌍 차이를 쓴다. 렌더링 둘은 world 안에서 평균한다(data-spec.md 9.1).
- **두 층 bootstrap.** 구간은 세계와 seed의 두 층으로 복원 추출해 낸다. 먼저 world를 뽑고, 뽑힌 world 안에서 seed를 뽑는다(B_boot = [10000]). 모든 world가 seed마다 같은 checkpoint를 공유하므로, seed 층을 넣어야 구간이 「이 checkpoint 셋」이 아니라 「이 학습 절차」에 대한 것이 된다. seed가 적으면 seed 층의 분산이 거칠게 추정된다는 한계를 보고한다.
- **seed 수.** 봉인 전에 정한다. dev-B에서 seed 사이 분산을 재고 primary 대비의 검정력으로 seed 수를 고른다(최소 3). 봉인 뒤에는 seed를 늘리지 않는다. Holm 보정에는 bootstrap의 p를 계산에만 쓰고, seed가 3이면 보고 문구에 「유의」를 쓰지 않는다.
- **다중 비교.** L1의 주장 목록(최대 [K_L1]. 새 대조인 문자열 라우터, 총 용량 대조, 거꾸로 배정, 무작위 배정, 강제 동화를 포함)과 L2의 primary 목록을 따로 Holm으로 보정한다. L2 primary의 기본은 `mel-full` 대 `hope`, `mel-full` 대 같은 노출을 받은 가장 강한 적응 arm, 과제 유형 넷, 보호 지표 둘이다(data-spec.md 9.3의 P1 목록을 적응 arm으로 바꾼 것). 그 밖은 secondary(Benjamini-Hochberg, q = [0.10])이거나 「exploratory, 보정 없음」이다.
- **세계 수.** dev pilot의 분산으로 정한다(data-spec.md 9.4). 식은 `n = ceil(((z_{1−α/(2K)} + z_π) × σ_UB / δ)^2)`다. 계획용 예(K = 12, δ = 0.10, σ = 0.19)는 50 world다(data-spec.md 9.4의 어림). 확정값은 [자리표시]이고 P1-T14에서 정한다(D-05).
- **천장 gate와 바닥 gate.** 기반이 근거 조각만 받고도 풀지 못하는 칸은 헤드라인에서 빼고 진단으로 보고한다(data-spec.md 5.7). 학습된 checkpoint가 정보 D 없이도 푸는 칸(바닥 높음, MP-L2-10)도 봉인 전에 헤드라인에서 뺀다. 둘 다 칸 단위로만 거르고 문항을 모델 출력으로 고르지 않는다.
- **자리표시.** [δ], [δ_hard], [ε], [r_min], [q_route], [q*], 정보량 판독의 목표 품질 q, 계산량 허용오차 [τ_C], [K_L1], 되묻기 비율 상한은 dev에서 정해 봉인한다. 이 문서에는 값이 없다.

### 2.4 등급과의 관계와 D-79

이 절의 결론: L0는 등급 1(계약), L2는 등급 2다. L1은 결정 후보 D-79로 올린다. 추천은 (b) L1 핵심 주장 몇 개에 등급 3을 시도하는 것이다.

- **docs/09 §3의 조건.** P1의 최대 등급은 지금 2다. 등급 3은 봉인 manifest, fresh locked cohort, 같은 계산·쓰기 예산의 고정·무구조·항상-갱신 대조, 구조 family 2종 이상(lure 포함), 사전 명세한 충분한 seed, 독립 검토를 모두 요구한다.
- **(a)** L1을 등급 2 안의 인과 판정으로 둔다. 사전 명세와 봉인 readout은 하되 등급 3의 나머지 조건은 P2로 미룬다.
- **(b) 추천.** L1 핵심 주장 [자리표시: 셋 이하]에 주장 단위로 등급 3을 시도한다. 후보는 MP-L1-1(store 내용의 특이성), MP-L1-3(떼어 저장의 기여), MP-L1-4(단서가 어려운 칸의 찾기)다.
- **세 대조.** 이 조건의 출처는 2026-11-11 원문 검토([2026-11-11-sbl-fulltext-review.md](/home/jimmy/repos/full-continual-learning/research/2026-11-11-sbl-fulltext-review.md) §4.1)의 물음 「학습된 구조가 같은 예산의 고정·무구조 대조보다 나은가」다. 그 뜻을 따라 읽는다.
  - 고정 대조 = 학습하지 않고 고정한 구조다. 내용 쪽은 `mel-randdelta`(층별 norm을 맞춘 고정 무작위 변화량), 판정 쪽은 `mel-randjudge`(같은 쓰기 예산의 무작위 판정. 같은 검토 §5의 「고정 무작위 gate」)다.
  - 무구조 대조 = 구조를 나누지 않은 한 덩어리 기억이다. `mel-nostore-cap`(총 용량을 맞춤)과 `mel-nostore`다.
  - 항상-갱신 대조 = `mel-alwayswrite`(같은 총 쓰기 step)다.
  - 주장별 대응: MP-L1-1은 `mel-randdelta`, `mel-nostore-cap`, `mel-alwayswrite`. MP-L1-3은 `mel-randjudge`, `mel-nostore-cap`과 `mel-nostore`(주장 자체의 대조이기도 하다), `mel-alwayswrite`. MP-L1-4는 `mel-randjudge`(와 문자열 라우터 `mel-lexroute`), `mel-nostore-cap`, `mel-alwayswrite`.
  - 쓰기가 없는 `base`와 학습한 checkpoint에서 쓰기를 끈 바닥 조건 (i)은 「갱신 없음」의 참고로 같은 표에 낸다.
  - 대조는 모두 등급 3을 시도하는 주장과 같은 봉인 readout에서 돈다. 이 대응은 이 문서의 읽기다(CP-24).
  - 비교의 형식: 등급 3을 시도하는 주장마다, 그 주장의 지표(그 주장의 문항 집합에서의 정답률)를 `mel-full`과 세 대조 사이에서 형식 A로 견준 표를 같은 봉인 readout에서 낸다. 대조 arm은 이미 sealed에서 도는 arm이라 실행이 늘지 않고 판독만 는다(EXP-2, EXP-3, EXP-4의 판독에 더한다). 이 비교는 증명의 조건(§2.1)에는 들지 않고 등급 3의 조건에만 든다.
- **나머지 조건.** 예산 허용오차는 쓰기 수와 계산량(FLOPs)의 두 축으로 검사한다. 구간은 세계와 seed의 두 층 bootstrap이다. 구조 family는 F1과 F2이고 lure는 근접 이름과 표면 lure다(data-spec.md 3.4). seed 수와 세계 수는 봉인 전에 dev-B의 분산으로 정한다. 독립 검토는 구현자가 아닌 검토자가 manifest를 봉인 전에 검토하고 기록을 남기는 것이다.
- **추천의 이유.** 사용자가 「일단 P0, P1까지 해서 메커니즘의 증명을 해야할듯해」라고 했다(등급을 말한 것은 아니다). 지어낸 세계는 새 cohort를 만드는 비용이 거의 없다. 시험 재료가 이미 구조 family 둘을 쓴다.
- **(b)에서도 문구의 상한.** 등급 3의 한정 확증 문구(「이 합성 family·이 모델·이 seed 집합에서」)까지다. 어느 쪽이든 상한은 「지어낸 템플릿 세계의 family 둘, 소형 기반」이다. (b)를 고르면 docs/09 §3의 P1 상한과 「구조 family 1종」을 바꿔야 한다(CP-6, CP-7, CP-24).

### 2.5 증명이 성립하지 않을 때의 분기

이 절의 결론: 실패한 수준과 기제를 먼저 표시하고 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §7의 분기표를 따른다. 같은 cohort를 다시 쓰거나 임계를 사후에 바꾸지 않는다.

| 상황 | 먼저 할 일 | 허용되는 다음 행동 | 금지 | docs/09 §7의 대응 행 |
|---|---|---|---|---|
| L0 FAIL | 원인을 고쳐 같은 시험을 다시 돈다 | 같은 phase 안의 수정 | L1·L2 실행으로 넘어가기 | Contract FAIL |
| L1의 한 주장이 FAIL | 어느 기제의 어느 주장인지 표시하고 §2.2의 해석으로 병목을 가른다 | 가설 하나를 사전 등록한 새 candidate(새 ID, fresh cohort). spike 전환표(§6.2)의 대안 | 같은 cohort 재사용, 임계의 사후 변경, 그 기제에 「증명」 문구 | Efficacy FAIL |
| L1이 INCONCLUSIVE | 표본, 식별성, 검정력 가운데 무엇이 부족한지 가른다 | 새 protocol, 새 manifest, 새 cohort(세계나 seed를 늘린다) | PASS로 읽기, 같은 cohort에서 seed만 늘려 다시 보기 | INCONCLUSIVE |
| MP-L1-9 FAIL(거꾸로 배정을 넘지 못함) | system 1/2를 「구성 확인만」으로 보고하고 나머지 기제의 상태를 따로 보고한다 | D-84와 P2의 깊이 설계를 사용자와 재검토 | 「세 기제의 증명」, 「빠른 판단」 문구 | 2026-12-03에 더한 표의 「같은 평균 계산의 거꾸로 배정을 넘지 못한다」 행 |
| MP-L1-4 FAIL(단서가 어려운 칸에서 문자열 라우터를 넘지 못함) | context switch의 찾기 주장을 하지 않는다. 쓰기를 거르는 효과(MP-L1-5)는 따로 보고한다 | 서명의 대안(§6.2 SPK-2의 전환)을 새 candidate로, 학습된 판정(P3)의 우선순위를 사용자와 재검토 | 「맞는 schema를 찾는다」 문구 | 2026-12-03에 더한 표의 「단서가 어려운 칸에서 문자열 라우터를 넘지 못한다」 행 |
| 일부 기제만 성립 | 기제별 상태를 따로 보고한다 | 성립하지 않은 기제의 해상도를 다음 phase에서 먼저 올리는 재배치를 사용자와 재검토 | 「세 기제의 증명」이라 쓰기 | 「Melete가 HOPE(Sleep)보다 낫지 않다」, 「단순 절제가 같거나 낫다」 |
| 바닥이 높다(학습된 checkpoint가 D 없이 푼다) | 그 칸을 봉인 전에 헤드라인에서 뺀다 | 바닥 위의 이득만 보고 | 바닥을 빼지 않은 점수로 우열 주장 | (새 조건) |
| L0·L1 PASS, L2 FAIL | 증명과 효용을 나눠 보고한다 | docs/09 §7의 세 군 행을 따른다 | 효용 주장 | 「같은 기반의 Transformer 방식보다 낫지 않다」 |
| spike 반증. 넘길 가지가 없을 때 뒤 실험과 E2E를 마치는 법은 §6.2의 「SPK-1이 넘길 칸 없이 끝났을 때의 경로」에 있다 | §6.2의 전환 조건을 따른다. SPK-1이 모든 전환 단계에서 반증돼도 UJ1 E2E와 L0는 돌린다. 그때 L1과 L2는 FAIL이나 NOT RUN으로 보고하고, P1은 종료 gate의 (1)(2)(3)(5)를 채운 채 (4)의 상태를 그대로 적어 사용자 결정으로 올린다 | 바꾼 설계를 새 candidate로. 기반을 올리는 것(1.7B급)은 사용자 결정이고 비용의 판단이다(§10.3). 「클라우드 비용 0」의 기본 계획은 2026-12-03 어림(노트북 기준)의 전제였다 | 반증된 능력이 있는 것처럼 문구 유지 | spike 실패. 단 세 기제 v0, 되묻기, Sleep 한 번은 이월하지 않고 사용자 결정을 받는다 |
| 보호 지표 퇴행 | 자동 중단 | 원인 분리 뒤 재개 | 평균 향상으로 상쇄 | 보호 지표 퇴행 |

SPK-1의 「중간」과 「판정 불가」에는 이 표에 행이 없다. 그때는 [criteria.md](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/criteria.md) 6절의 분기를 따른다. 넘길 칸 없이 계속하기로 정했을 때의 뒤 실험과 E2E는 §6.2의 「SPK-1이 넘길 칸 없이 끝났을 때의 경로」를 따른다. 전체 판정은 성공이지만 뒤 실험이 쓰는 기반에 넘길 칸이 없는 경우도 같은 경로를 따른다.

## 3. 모델 구조

이 절의 결론: 세 군은 같은 소형 기반을 공유하고 기반 가중치를 바꾸지 않는다. HOPE(Sleep) 군은 기반 FFN을 가장 느린 수준으로, 전 층 FFN down-projection에 붙인 rank 8 가지를 빠른 수준으로 두고 Sleep으로 둘을 잇는다. Melete 군은 같은 빠른 가지를 context마다 떼어 저장하고(store), 조각마다 판정해 거르고(context switch), 어려운 경우에 계산을 더한다(system 1/2). 세 군의 차이는 「판정으로 쓰기를 거르는가」와 「떼어 저장하고 골라 올리는가」 두 곳에서만 난다. 이 구조는 이 계획의 설계 결정(MD-1203-12 ~ MD-1203-14)과 이 문서의 설계 결정(§3.10)이다.

### 3.1 기반 후보와 선택 규칙

**규칙 (MD-1203-12, PROPOSAL).** P0의 기반 선택 spike(P0-T25)가 후보마다 일곱 항목(BS-1 ~ BS-7, docs/18 §6.7)을 잰다: 천장(근거 조각을 주면 푸는가), 바닥(정보 없이 못 푸는가), 학습 메모리(BS-3), gate 시간(BS-4), 형식 준수, 도구 loop, 읽기 한계(앞의 여섯은 [base-env-compute.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/base-env-compute.md) E2의 기준이다). 앞의 넷을 모두 통과한 가장 작은 모델이 P1의 기반이다. 형식 준수와 도구 loop의 실패는 탈락 사유가 아니고, 읽기 한계는 기록 항목이다. 그 기준에 기대는 arm을 「해당 없음」으로 두고 이유를 적는다. 가정(D-55 추천안 (a)). D-55 (a)의 문구는 「135M급 하나」이고 360M은 그 대안 순서다. 기반 가중치는 모든 군에서 고정한다. TR-1A의 미세조정 arm만 예외다.

**BS-3과 BS-4를 읽는 법(2026-12-23의 장비 변경 뒤).** 셋을 나눠 적는다. (가)를 (나)나 (다)로 바꿔 끼우지 않는다.

- **(가) 시험대가 정한 기존 정의(docs/18 §6.7, 2026-12-03 판).** BS-3 「12GB에서 학습이 되는가」는 LoRA(r = 16)와 모듈 stub 두 방법의 forward + backward를 길이 1K, 2K, 4K, 8K에서 1 step씩 하며 메모리 peak와 step 시간을 기록하고, 길이 4K·마이크로 배치 1에서 peak ≤ 0.9 × 사용 가능 VRAM이면 통과다(어디서: 노트북). BS-4 「host CPU에서 gate가 감당할 시간인가」는 같은 조건에서 호출 1회의 prefill과 decode를 2K와 8K에서 5회씩 재고 docs/18 §8.4의 식으로 계산한 gate 1회 ≤ [T_gate] (자리표시이고 하룻밤인 24시간 이하)면 통과다(어디서: host). 두 정의의 소유와 갱신은 시험대 역할에 있고 이 문서는 고치지 않는다.
- **(나) 장비 변경에 따른 변경 제안(PROPOSAL. docs/18의 갱신은 시험대 역할이 한다).** BS-3의 장치를 노트북에서 고른 GPU 인스턴스로 바꾸고 문턱의 꼴(peak ≤ 0.9 × 사용 가능 VRAM)은 둔다. BS-4의 장치를 host CPU에서 CPU 서버로 바꾸고 [T_gate]는 새 장치의 실측으로 정한다. docs/18이 갱신되기 전까지 시험대의 정의는 (가)다. 장치의 VRAM이 커지면 메모리 문턱만으로는 후보가 갈리기 어렵다(근거 없는 어림).
- **(다) P1-T04의 재측정에서 실제 모듈을 붙여 더 확인할 시간·비용 기준(PROPOSAL, 값의 자리는 비워 둔다).** P1-T04의 세 시점(§9.1) 가운데 마지막인 (ㄷ)이다. store(P1-T19)와 Sleep(P1-T18)이 있어야 하므로 기반 확정 때가 아니라 그 둘 뒤, P1-T29(중간 점검) 앞에 잰다. stub이 아니라 이 계획의 모듈(빠른 가지, 쓰기, store, Sleep)을 붙인, 확정한 기반에서 잰다: seed 하나의 본 학습(OL-1)이 [자리표시] 시간 안(소규모 학습 RUN-3의 처리량에 본 학습의 token 수를 넣어 계산한다), 그 비용이 [자리표시] 안(금액은 [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md)), CPU 서버의 UJ1 1회가 [자리표시] 시간 안. 메모리 peak도 이때 함께 재어 (가)의 stub 측정과 나란히 적는다. [자리표시]의 값은 첫 실측(P1a-N2) 뒤, 이 재측정 앞에 정한다. 기준을 넘으면 기반 확정 기록에 그 사실을 더하고 D-55를 다시 묻는다(D-55의 확정 요청은 (ㄴ) 기반 확정 때 이미 올라가 있다). 「앞의 넷을 통과한 가장 작은 모델」의 원칙은 바꾸지 않는다.

| 후보 | 구조(층, hidden, FFN, Q/KV head, head_dim, vocab) | 파라미터 | config의 context 한도 | 라이선스 | 이 계획에서의 자리 | 확인 수준 |
|---|---|---|---|---|---|---|
| SmolLM2-135M-Instruct | 30, 576, 1536, 9/3, 64, 49,152 | 134,515,008 | 8,192 | Apache-2.0 | 기본 후보 | 공개 페이지(base-env-compute.md E1-1, E1-2) |
| SmolLM2-360M-Instruct | 32, 960, 2560, 15/5, 64, 49,152 | 361,821,120 | 8,192 | Apache-2.0 | 다음 후보. 같은 Llama 구조라 모듈과 harness 코드를 그대로 쓴다 | 같음 |
| Qwen3-0.6B | 28, 1024, 3072, 16/8, 128, 151,936 | 596,049,920(Base) | 40,960(Base 32,768) | Apache-2.0 | 병행 후보. head_dim 128과 큰 vocab 때문에 logits 메모리와 모듈 크기가 커진다. thinking을 끄고 greedy로 쓴다 | 같음 |
| Granite-4.0-350M | 28층 전부 attention, 1024, 2048, 16/4, 64, 100,352 | 352,379,904 | 32,768 | Apache-2.0 | 병행 후보. μP 계수가 있어 어댑터 비용이 든다 | 같음(E1-3) |

- **served context 한도.** 모든 후보에서 served W를 8,192로 고정한다(P0 상세 계획의 분량 칸과 같다). 모델 카드의 한도가 더 커도 같다.
- **1.7B급.** P1의 기본 계획에 없다. 2026-12-03 어림(노트북 기준)으로는 노트북 12GB에서 모듈 학습이 사실상 되지 않았다(base-env-compute.md E3-2). GPU 인스턴스에서는 메모리가 아니라 비용의 문제다(§10.3). 1.7B를 기반으로 올리는 것은 사용자 결정이다.

### 3.2 세 군의 구성 차이

이 절의 결론: `hope`에서 `mel-nostore`로 가며 더해지는 것은 판정으로 쓰기를 거르는 것과 경우별 계산이다. `mel-nostore`에서 `mel-full`로 가며 더해지는 것은 context별로 떼어 저장하고 골라 올리는 것이다. 나머지 구성요소는 같다.

| 구성요소 | Transformer 군(P0의 arm) | `hope` | `mel-nostore` | `mel-full` | 차이의 출처 |
|---|---|---|---|---|---|
| 기반 가중치 | 고정, 같은 revision | 같음 | 같음 | 같음 | 없음 |
| 가장 느린 수준(기반 FFN) | 그대로 | 깨어 있는 동안 고정. Sleep에서만 low-rank expert가 더해진다 | 같음 | 같음 | Transformer 군에는 Sleep이 없다 |
| 빠른 수준(전 층 down-proj rank 8 가지) | 없음 | 하나. 모든 조각에서 갱신 | 하나. 판정이 거른 조각만 갱신 | context마다 하나를 떼어 저장. 올린 것만 갱신 | hope → nostore: 판정. nostore → full: 떼어 저장과 올리기 |
| 쓰기 규칙(LD-6) | 없음 | 공통 규칙 | 같음 | 같음 | 없음 |
| 바깥 loop가 배운 쓰는 법(OL-1) | 없음. 적응 arm(`ctx-full-adapt`, `rag-adapt`)만 같은 train 세계와 같은 token 예산으로 학습한 adapter가 있다(§4.10, LD-25) | seed마다 공유 checkpoint | 같음 | 같음 | 없음(`mel-untrained`만 학습 없음) |
| 쓰기를 거르는 판정 | 없음 | 없음(항상 쓰기) | 있음(하나의 state에 대해) | 있음(store에 대해) | hope → nostore |
| 조절 뒤의 검사와 되돌림 | 없음 | 없음 | 있음 | 있음 | hope → nostore |
| 경우별 계산(단계식 검증) | 없음 | 없음 | 있음(후보 하나) | 있음(후보 셋) | hope → nostore |
| 되묻기와 형성 | `np0`의 보류만 | 없음 | 되묻기, 그 하나의 state에 계속 쓰기 | 되묻기, 새 항목 | nostore → full: 새 항목을 만들 곳 |
| context 경계에서의 빠른 상태 | 해당 없음 | 계속 누적 | 계속 누적 | 떼어 저장하고 교체 | nostore → full |
| Sleep | 없음 | 빠른 상태를 증류하고 비운다 | 같음 | 항목마다 증류하고 항목은 남긴다(LD-8, LD-16) | nostore → full: 남기기와 올림 규칙 |
| 과제 때 정보 D의 자리 | arm마다(context, 요약, 색인, 파일) | 가중치뿐(LD-4) | 가중치뿐 | 가중치와 store | 군의 정의 |
| 질문 경로 | arm마다 | 지금의 빠른 상태로 답한다 | 하나의 state와 답 신뢰 임계 | 후보의 단계식 답과 답 신뢰 임계(LD-3) | hope → nostore → full |
| NMM(선택) | 없음 | D-85 (b)일 때만 | 같음 | 같음 | 없음 |
| 형성 경로의 loop 창(선택) | 없음 | 없음(r = 1) | SPK-4를 통과할 때만 | 같음 | hope → nostore |

- **`mel-alwayswrite`는 `hope`와 다르다.** `mel-alwayswrite`는 store와 판정이 있고 동화에서도 쓴다. `hope`에는 store도 판정도 없다. 둘의 차이는 store, 검증 계산, 되묻기다.
- **예산 맞춤.** `mel-nostore`의 빠른 가지 용량은 `mel-full`의 상주 slot 하나(rank 8)와 같다. `mel-full`이 store를 늘린 bytes는 저장 비용으로 장부에 적는다([mechanisms.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/mechanisms.md) 9.4).
- **`mel-nostore-cap`(새 arm 제안, CP-19).** `mel-nostore`는 `mel-full`과 떼어 저장 말고도 여러 곳이 다르다. 그 가운데 총 용량을 따로 가르려고, 변화량 하나의 rank를 store의 총 파라미터에 맞춘 대조를 둔다. rank = 8 × (dev-B에서 `mel-full`이 만든 평균 항목 수)이고 상한은 hidden 폭(135M 576, 360M 960)이다. 상한에 걸리면 그 사실과 맞춘 비율을 보고한다. 나머지는 `mel-nostore`와 같다.

| 다른 곳 | `mel-full` | `mel-nostore` | `mel-nostore-cap` | 어느 대조가 가르나 |
|---|---|---|---|---|
| context마다 떼어 저장하고 골라 올리기 | 있음 | 없음 | 없음 | 두 대조 모두 |
| 쓰기에 쓰는 총 파라미터 | 항목 수 × rank 8 | rank 8 하나 | rank 8 × 평균 항목 수(상한 hidden 폭) | `mel-nostore-cap`이 맞춘다 |
| 조각당 검증 forward | 1순위에서 멈추면 1, 아니면 3까지 | 1(state 하나) | 1 | 맞추지 않는다. 장부로 보고한다 |
| 잔여 놀람의 통계(μ, σ) | 항목마다 | state 하나 | state 하나 | 맞추지 않는다 |
| 형성 때 쓰는 곳 | 새 항목 | 같은 state에 n_f step | 같은 state에 n_f step | 맞추지 않는다 |
| context 경계에서의 빠른 상태 | 떼어 저장하고 교체 | 계속 누적 | 계속 누적 | 두 대조 모두 |

- **읽기.** `mel-nostore`만 넘고 `mel-nostore-cap`을 넘지 못하면 이득은 떼어 저장이 아니라 총 용량에서 왔다고 읽는다(MP-L1-3). 검증 횟수, 통계, 형성의 차이는 두 대조 모두에 남는다. 그래서 MP-L1-3이 성립해도 「떼어 저장과 그에 딸린 검증·통계·형성의 묶음」의 기여라고 쓴다.

### 3.3 HOPE(Sleep) 군: 재구성의 구성요소별 설계

이 절의 결론: HOPE(Sleep) 군은 재현이 아니라 재구성이다(MD-1203-13). 아래에서 「논문이 한 것」과 「이 계획의 해석」을 나눠 쓴다. 모든 결과에 구성요소별 재현 수준 태그를 붙인다.

**논문이 한 것 (LITERATURE, 본문 전체, [hope-sleep-sources.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/hope-sleep-sources.md) B2 ~ B4).** HOPE 논문이 pretrained 모델(Llama 계열 3B·8B)에 쓴 것은 attention을 유지하고 MLP 블록을 다주기 기억 수준(CMS)의 사슬로 바꾼 형태(Hope-Attention)뿐이다(B3-1). 사슬의 MLP를 pretrained MLP로 초기화했다고 쓰지만 그 정체와 함수 보존 여부는 명시 없음이다(B3-2). 자기 수정 Titans는 처음부터 학습한 실험에만 있다(B3-1). Sleep 논문은 그 3B·8B의 Hope에 공고화를 붙였고, Qwen3-1.7B·8B에 공고화만 적용했고, Llama-3.2-1B에도 적용했다(B4-4). 1B 미만에서의 보고는 찾지 못했다. 자기 수정까지 포함한 pretrained 조합의 보고도 찾지 못했다.

**이 계획의 해석 (PROPOSAL, 논문의 방식이 아니다).** 가장 느린 수준은 기반의 FFN이다. 깨어 있는 동안 고정이고 Sleep에서만 low-rank expert로 갱신된다. 빠른 수준은 전 층 FFN down-projection에 붙인 rank 8의 low-rank 가지 하나다. 초기화(B = 0)가 함수를 보존한다. mechanisms.md 9.1의 운반체와 같은 것이다. 깨어 있는 동안의 수준은 이 둘이다. 더 느린 주기로 갱신하는 중간 수준 가지(hope-sleep-sources.md B8-2의 주기 둘, rank 32, 6개 층)는 기본 구성에 넣지 않고 SPK-6의 선택 항목으로 둔다. 두 조사 기록 사이에 층 수와 rank가 다르게 적힌 것(B8-2의 6개 층 rank 32 대 mechanisms.md 9.1의 전 층 rank 8)은 이 결정으로 정리한다.

| 구성요소 | 논문이 한 것(식·표·판본) | 이 계획의 해석 | 재현 수준 태그(목표) | 함수 보존 |
|---|---|---|---|---|
| 가장 느린 수준 | HOPE §7.3: CMS 수준의 초기 상태를 pretrained MLP로 둔다(arXiv v1). 무엇을 복제했는지 명시 없음 | 기반 FFN 그대로. 깨어 있는 동안 고정. Sleep에서만 rank r_s expert가 더해진다(LD-9) | CMS 구조의 일부 | 정확(바꾸지 않는다) |
| 빠른 수준 | Eq 70(사슬)과 Eq 71(chunk 경계마다 갱신). f는 optimizer의 오차 성분이고 논문은 예로 언어모델 손실의 gradient를 든다. 전체 backward인지 지역 신호인지 명시 없음. NeurIPS 본문판에서는 같은 식이 Eq 30–31이다(B9-1) | 전 층 down-proj의 rank 8 가지 하나. 조각마다 언어모델 손실의 gradient로 k_w step(LD-6) | CMS 2(k_w = 1일 때). k_w > 1이면 CMS 1과 「반복 적용」 | 정확(B = 0) |
| 중간 수준 가지(선택) | 수준 수와 주기의 실험값 명시 없음. 그림 7의 lowest freq 512, 2K, 8K | B8-2의 주기 16·128 token, rank 32, 6개 층. 기본 구성에 없다. SPK-6에서 함수 보존과 회수를 본다 | 넣으면 수준 수를 태그에 적는다 | 정확(B = 0) |
| 신경 기억 모듈 NMM(선택) | Titans Eq 8–18. Titan-Llama는 16층 중 0–3층, KV head마다 3층 64×64 MLP와 λ 게이트(B5) | SmolLM2-135M의 0–3층(대안 0–7층). 기본 구성에 없다. SPK-6에서 우리 세계의 회수에 듣는지 본 뒤 D-85로 정한다 | 넣지 않으면 NMM 0 | 게이트 b = −10의 근사, 또는 첫 segment 정확(B8-4) |
| 자기 수정 Titans | Eq 83–93(arXiv v1). 처음부터 학습한 실험에만 있다 | 넣지 않는다 | SM 0 | 해당 없음 |
| Knowledge Seeding | Sleep §3.2–§3.3(v2): compute-consolidate-update. 받는 쪽에 low-rank expert(d_low 명시 없음). teacher = 갱신 전 모델. GKD 꼴의 증류 목적(번호 없음)과 Learning to Imitate의 보상(Eq 3–4). λ, α, γ 명시 없음 | 증류만 쓴다(보상 없음). 받는 쪽 = 기반 FFN down-proj의 rank r_s expert. teacher = 항목(또는 빠른 상태)을 올린 모델. student = slot을 비운 모델과 새 expert(§3.7) | KS 2(목표). 실제로 구현한 단계를 태그에 적는다 | 정확(B = 0에서 시작) |
| Dreaming | §3.4, Eq 5. SEAL식 RL. Table 3에서 지식 주입 효과의 대부분 | 넣지 않는다 | DR 0 | 해당 없음 |

- **쓰기를 거르지 않는다.** HOPE의 CMS에는 쓰기를 거르는 판정이 없다(Eq 71은 chunk 경계마다 갱신한다). 그래서 `hope`는 모든 조각에서 빠른 상태 하나를 갱신한다. 항상 쓰고 떼어 두지 않는다.
- **갱신의 비용.** 갱신 한 번(forward와 backward)은 기반이 고정이면 기반 forward의 약 2배다(입력 gradient만, mechanisms.md 3.4). backward를 forward의 2배로 보면 약 3배다(hope-sleep-sources.md B8-5). 이 갱신은 투입하는 조각마다 backward가 들므로 투입 구간의 비용이 조각마다 k_w × (2 ~ 3)F가 된다(§3.6의 표).
- **재현 수준 태그.** 척도는 hope-sleep-sources.md B7-2의 0 ~ 3(없음, 구조만, 갱신 규칙까지, 학습 절차까지)이고 별도 속성 다섯(base, fn, grad, code, scale)을 함께 적는다. 기본 구성의 태그 예: `Hope-Attention형{NMM:0, CMS:2, SM:0} + Sleep[KS 증류만]{KS:2, DR:0} / base=SmolLM2-135M-Instruct@<revision> / fn=exact / grad=<OL-1의 방식> / code=own / scale=<논문 대비 token 비율>`. 값은 구현한 결과로 채운다. 어느 수준이어도 논문 성능을 재현했다고 쓰지 않는다. Sleep과 OL-1이 없는 `hope-nosleep`의 태그는 `Hope-Attention형{NMM:0, CMS:1(반복 적용), SM:0} + Sleep[없음]{KS:0, DR:0} / base=<id>@<revision> / fn=exact / grad=없음 / code=own / scale=0`이다. k_w = 1이면 CMS는 2다.
- **이름.** 로드맵의 군 이름 「HOPE(Sleep) 군」은 유지한다. 그러나 원 논문 HOPE와 Sleep의 재현이 아니다. hope-sleep-sources.md B7-4의 엄격한 이름 규칙(자기 수정이 있고 CMS가 수준 2 이상일 때만 「HOPE」)으로는 이 구성이 「HOPE」가 아니라 「Hope-Attention형」이다. 결과마다 이 사실을 적는다. 이름의 기준을 정하는 D-58의 선택지에 이 표기를 더하자고 §12.2에 적었다.

### 3.4 schema store v0

이 절의 결론: schema는 context별로 떼어 저장한 빠른 가지의 변화량(A와 B, rank 8)이다. 가정(D-51 추천안 (i)). 한 번에 하나만 활성 slot에 복사해 올리고 기반 가중치에 합치지 않는다. 지우지 않고 세 층 사이를 옮긴다.

| 항목의 필드 | 내용 | 크기(135M) |
|---|---|---|
| key | slot을 비운 forward의 마지막 층 평균 은닉. 무관한 글로 구한 평균을 빼고 정규화한다 | 1.15KB(bf16) |
| 활성 지지 집합 | 층별 평균 FFN 활성의 상위 k = 64 뉴런 index | 약 3.8KB |
| label과 이름 집합 | 그 항목의 조각에서 learner 쪽 고유명 추출기(LD-22)가 뽑은 이름의 집합과 가장 자주 나온 이름(label). 글자만으로 뽑고 정답 표지는 쓰지 않는다. label은 되묻기 응답의 slot에, 이름 집합은 `mel-lexroute`에 쓴다 | 1KB 이하 |
| 층별 A·B | down-proj의 rank 8 변화량 | 1.01MB |
| 통계 | 받아들인 조각의 잔여 놀람 E의 평균 μ와 표준편차 σ, 받아들인 조각 수, 마지막 사용 시각, 사용 횟수 | 1KB 미만 |
| 계보 | 부모 version, source root ID 목록, 만든 경로(형성, 대본 답), Sleep version과 공고화 표시, 철회 표시 | 1KB 미만 |
| hash | 내용 hash(텐서 bytes 포함) | 32B |

- **원문의 「추론시 활성화되는 weight를 어떠한 방식으로 모아서」에 대한 대응.** FFN down-projection의 입력이 FFN 활성이다. 그래서 변화량의 A가 활성을 사영하고 B가 그 사영을 출력으로 보낸다. 변화량은 「활성에서 만든 기록」으로 쓰인다. 활성 상위 뉴런의 집합은 항목에 기록한다. 활성 집합에 한정한 갱신은 SPK-1에서 같은 bytes로 비교한다. 이것은 이 계획의 해석이다(§1.5).
- **세 층.** 상주 = runtime의 활성 영역(GPU 인스턴스에서는 GPU 메모리). 내린 것 = 활성 영역 밖의 host 메모리(CPU 메모리) 저장소. 보관 = 디스크. CPU 서버 gate에는 GPU가 없으므로 상주는 runtime 프로세스 안의 활성 영역이다. 가정(D-59 추천안 (a)).
- **내리기 규칙 (LD-7).** 상주 용량을 [자리표시: 작은 값] K_res개로 둔다. 넘으면 가장 오래 쓰지 않은 항목을 내린다. [자리표시] 조각 동안 쓰지 않은 항목은 보관으로 옮긴다. 2026-12-03 어림(노트북 기준)으로도 12GB에 이론상 1만 개 가까이 상주할 수 있었다(1.0MB × 1만 ≈ 10GB, mechanisms.md 9.1). GPU 인스턴스의 메모리에서도 P1의 내리기는 용량 때문이 아니라 기제의 시연이다.
- **단조 증가.** 항목은 지우지 않는다. source를 철회하면 그 source에 기댄 항목은 보관 층에 「철회」 표시로 남고 후보 검색에서 빠진다. 재구성은 새 version을 만든다(LD-12).
- **올리기.** 텐서를 활성 slot에 복사한다. 기반 가중치에 합치면 bf16 반올림 때문에 「올린 뒤 같다」(보장 (8))가 깨진다. 올린 가지의 forward 추가분은 층당 약 0.5%다(mechanisms.md 9.1).
- **적재 지연.** 1MB를 옮기는 시간은 메모리 복사 0.05 ~ 0.1ms, NVMe 0.3 ~ 1ms, HDD 5 ~ 10ms와 탐색 시간으로 어림한다(대역폭은 근거 없는 가정, mechanisms.md 9.1). 조사 기록은 실제로는 파일 열기와 Python 부담이 지배할 수 있다고 판단했다. P1-T04의 재측정(§9.1의 (ㄷ))과 MP-L0-2가 잰다.
- **commit.** 쓰기가 끝나면 key를 지수 평균으로 갱신하고(`p ← (p + e) / 2`), μ와 σ를 갱신한다. 받아들인 조각이 n_min = 5개 미만이면 전역 기본값을 쓴다(mechanisms.md 4.8). 계보와 hash를 기록하고 내리기 규칙을 적용한다.

### 3.5 context switch v0

이 절의 결론: 조각마다 (1) 빠른 가지를 끈 forward로 서명, 활성 집합, token 손실을 얻고 (2) store key와 cosine으로 후보 셋을 뽑고 (3) 1순위 후보부터 단계식으로 올려 손실로 검증한 뒤 (4) 임계값 셋의 규칙으로 동화·조절·형성을 판정한다(MD-1203-14). 판정은 학습하지 않는다. 임계값은 dev에서 정해 봉인한다.

**조각의 판정 (의사코드).** 판정의 단위는 조각이다. 조각은 한 context의 하루치 관측 기록이고, 문서 렌더링에서는 문서의 문단 하나다(LD-1, LD-19). 기호: ℓ0는 slot을 비운 token 손실, ℓj는 후보 j를 올린 token 손실이다. 공고화 항목은 Sleep 뒤 공고화 표시가 붙은 항목이고 읽기 전용이다(LD-17).

```text
입력: 조각 x, store S, 임계값 τ_f(정합), τ_G(설명 이득), τ_z(잔여 놀람)
      선택: 놀람 상한 τ_cap, τ_f2
1  (h, U, l0) = forward(x, slot=비움)              # 서명 1F: 평균 은닉, 활성 집합, token 손실
2  S가 비었으면: 형성(가장 비슷한 항목 없음, 추정은 slot 비움). 끝       # LD-15
3  C = cosine 상위 min(3, |S|)개(h, S.key); f = 1순위의 cosine           # LD-15. 부모를 대신한 자식은 부모 자리에 든다
4  j1 = C[0]
5  j1이 공고화 항목이고 f >= τ_f 이고 z(l0; j1) <= τ_z 이면:
       동화(올리지 않음). 끝                                                # LD-16, 1F
6  V = C에서 공고화 항목을 뺀 목록(공고화 항목은 올리지도 쓰지도 않는다)    # LD-17
7  j1이 V에 있으면: l1 = forward(x, slot=S[j1]); G1 = mean(l0 - l1); z1 = (q90(l1) - μ[j1]) / σ[j1]
       f >= τ_f 이고 G1 >= τ_G 이고 z1 <= τ_z 이면: 동화(j1). 끝            # 단계식 멈춤, 2F
8  V의 나머지도 올려 검증하고 Gj, zj를 구한다                            # 검증은 모두 |V|회까지, 4F 이하
9  j* = argmax_{j∈V} Gj (V가 비었으면 없음)
10 f >= τ_f 이고 j*가 있고 G[j*] >= τ_G 이면:
       z[j*] <= τ_z 이면: 동화(j*) (늦은 동화). 끝                          # LD-2
       (선택) z[j*] > τ_cap 이고 f < τ_f2 이면: 형성(j*). 끝                  # 놀람 상한
       그 밖: 조절(j*). 끝
11 j1이 공고화 항목이고 f >= τ_f 이면: 조절(j1의 자식). 끝                   # LD-17
12 그 밖: 형성(가장 비슷한 항목 = j*, 없으면 j1)

동화(j):        쓰지 않는다. 사용 횟수만 센다
조절(j):        slot = S[j]. 공통 쓰기 규칙으로 k_w step 쓴다(쓰기 배수 λ = clip(z[j]/z_ref, 0.25, 1))
                쓴 뒤 짧은 probe 4 ~ 8개로 검사하고, 기준을 넘게 나빠지면 쓰기 전으로 되돌린다
조절(j의 자식): 자식 항목을 A0와 B = 0에서 만든다(부모의 변화량을 복사하지 않는다). key, 통계, label,
                이름 집합은 부모에서 물려받고 계보에 부모 version을 적는다. 자식에 조절과 같은 규칙으로 쓴다
                그 뒤 후보 검색에서 자식이 부모를 대신하고 부모는 읽기 전용으로 남는다       # LD-17
형성(j):        slot = S[j]를 임시로 올려 추정한다(j가 공고화 항목이거나 없으면 slot 비움.
                loop 창은 SPK-4를 통과할 때만)
                x를 대기 context의 형성 버퍼에 넣는다: 서명 평균과의 cosine이 τ_f 이상인 대기 버퍼
                가운데 가장 가까운 것에 붙이고, 없으면 새 버퍼를 연다                         # LD-18
                세 요소의 응답은 새 버퍼를 연 조각에서만 낸다
                그 버퍼에 사용자의 답이 오거나, 버퍼가 m = 3개가 되거나, 투입이 끝나면(LD-5)
                버퍼의 조각(과 답)으로 새 항목을 만든다: A0와 B = 0에서 시작해 n_f step 쓴다
commit:         key 지수 평균, μ·σ 갱신, 이름 집합, 계보와 hash, 내리기 규칙
trace:          경우, f, G, z, 후보 순위와 margin, 올린 항목, 대기 버퍼, 임계 버전, 장부 FLOPs
```

**질문의 경로 (LD-3).** 질문에는 쓰기가 없다.

```text
1  (h_q, -, -) = forward(q, slot=비움); C = cosine 상위 min(3, |S|)개; f_q = 1순위의 cosine
2  S가 비었거나 f_q < τ_f^q 이면: 되묻기(가장 비슷한 항목 = C[0])                       # LD-20
3  1순위 항목이 공고화 항목이면 slot을 비운 채 먼저 답하고, 답 신뢰 a0 >= τ_a 이면 채택     # LD-16
4  C의 공고화되지 않은 항목을 순위대로 올려 답한다(16 token 이하, greedy)                  # LD-17
   답 신뢰 a = 답 token의 평균 log-prob
5  첫 항목의 a >= τ_a 이면 채택. 아니면 나머지도 올려 답하고 a가 가장 큰 답을 고른다
6  가장 큰 a도 τ_a 아래면: 세 요소의 응답(잘 모른다는 표시, 그 항목에 근거한 추정, 확인 질문)
```

| 임계 | 쓰는 곳 | 정하는 법 | 출처 |
|---|---|---|---|
| τ_f 정합 | 조각의 후보 cosine, 대기 버퍼 붙이기 | dev-A에서 context 단위 정답 표지(§5.4, LD-21)로 macro-F1 또는 Composite Risk를 최소화하는 격자 탐색. 새 context의 둘째부터 m째 조각은 보정에서 뺀다. 봉인 뒤 고정 | mechanisms.md 4.6, 4.8 |
| τ_G 설명 이득 | 올린 항목이 조각을 더 잘 예측하는 정도 | 같음 | mechanisms.md 4.8 |
| τ_z 잔여 놀람 | 그 항목이 받아들인 조각들에 비해 남는 큰 오차 | 같음 | mechanisms.md 4.8 |
| τ_a 답 신뢰 | 질문 경로의 채택과 보류 | 같음(unknown 문항의 정답 표지를 함께 쓴다) | 이 문서(LD-3) |
| τ_f^q 질문 정합 | 질문 경로의 후보 cosine | dev-A에서 질문의 근거 context 표지(evaluator)로 따로 격자 탐색한다. 봉인 뒤 고정 | 이 문서(LD-20) |
| τ_cap, τ_f2 놀람 상한(선택) | 놀람이 너무 크고 정합이 중간 이하면 조절 대신 형성 | SPK-5에서 혼동 행렬을 개선할 때만 넣는다 | mechanisms.md 4.8. 신경과학 두 갈래에서 온 유추다 |

- **판정의 수.** 조각의 판정 임계는 셋이다. 2026-12-02판 docs/09의 P1-T14·T20은 「두 임계값」이라고 적었고 2026-12-03에 셋으로 고쳤다. 정합 신호가 둘(f와 G)이라 셋이 된다. 질문 경로의 임계 둘(τ_f^q, τ_a)과 선택 놀람 상한 둘은 따로 센다(CP-2, CP-3).
- **되묻기 응답.** 틀과 slot으로 만든다. 묻는지는 규칙이 정한다. 문장의 틀은 manifest에 고정하고 evaluator의 보류 정규식(「not stated」 등)에 맞춘다(data-spec.md 5.1, 5.6). slot은 항목의 label과 그 항목을 올린 모델의 짧은 답이다. 「학습할 기회의 요구」를 별도 요소로 검사할지는 열려 있다(OPEN, docs/09 P1-T20).
- **새 항목 만들기.** 가정(D-57 추천안). 새 항목의 μ와 σ는 버퍼 조각의 E 분포로 정한다. `mel-nostore`에는 새 항목을 만들 곳이 없으므로 형성은 되묻기 응답과 그 하나의 state에 n_f step 쓰기다.
- **판정의 근거.** 모든 입력이 forward 값과 store 값이다. evaluator의 정답 표지는 dev의 임계 보정에만 쓰고 runtime에는 주지 않는다(보장 (7), MP-L0-5).
- **근거와 구분.** 후보, 올림, 손실 검증의 순서와 두 신호는 docs/09 P1-T20과 문헌 셋(CaLLM, CN-DPM, Select-TTT)의 합성이다(mechanisms.md 4.8, 본문 일부). q90과 G·E의 정확한 정의, λ의 식, 놀람 상한은 근거 없는 제안이다.
- **빠진 경우의 규칙 (LD-15, LD-17 ~ LD-20).** 항목이 셋보다 적으면 후보와 검증은 있는 만큼이다. 공고화 항목은 올리지도 쓰지도 않고 새 정보는 자식 항목에 쓴다. 새 context 둘 이상의 조각이 섞여 들어오면 대기 버퍼가 context별로 나뉜다. 두 context를 다루는 문서는 문단마다 따로 판정한다. 한 문단이 두 context를 섞으면 더 가까운 쪽으로 가고 trace에 남는다. 질문 경로의 정합 임계는 조각용과 따로 보정한다. 사용자의 답이 어느 대기 버퍼에 붙는지는 아직 정하지 않았다(OPEN, P1-T20).
- **문자열 라우터 대조 `mel-lexroute` (LD-22, 새 arm 제안).** 판정의 「찾기」를 learner 쪽 고유명 추출기의 문자열 일치로 바꾼 arm이다. 추출기는 대문자로 시작하는 낱말에서 고정 목록(기능어, 요일, 달, 머리글의 「Day」)을 빼고, 고정 영어 낱말 목록([자리표시: 빈도 상위 2만 낱말]) 밖의 낱말을 더해 이름 집합을 만든다. runtime 안에서 돌고 evaluator 파일을 읽지 않는다. 조각의 이름 집합과 겹치는 이름이 가장 많은 항목을 고르고, 동점이면 가장 최근에 쓴 항목, 이름이 없으면 가장 최근에 쓴 항목을 고른다. 이름이 있는데 어느 항목과도 겹치지 않으면 형성이다. 고른 항목에서 동화와 조절을 가르는 것(G와 z의 임계), 쓰기, store, Sleep은 `mel-full`과 같다. 질문 경로도 문항의 이름 집합으로 같은 규칙에 따라 항목을 고른다.
- **단서가 어려운 칸에서의 비교.** 이름 단서를 지운 조각(§5.5)에는 장소, 사람, 사물의 이름이 없다. 그러나 생성기가 지어낸 동사는 남고, 고정 낱말 목록 밖의 낱말이라 위의 규칙으로는 이름 집합에 든다. 그래서 `mel-lexroute`는 이 칸에서도 겹치는 동사로 항목을 고를 수 있다. 평가자 쪽에 조각마다 이 규칙을 글자로 흉내 낸 결과가 맞는지와 가장 최근 항목이 맞는지를 적고, 앞 조각과 context가 같은 조각과 돌아온 조각을 갈라 보고한다. 이 재료에서 두 arm의 차이는 작게 나올 수 있고 그것이 찾기 주장의 상한이다. `mel-full`은 서명과 손실 검증으로 고른다. 찾기의 L1 주장(MP-L1-4)은 이 칸에서만 한다. 단서가 쉬운 칸에서는 둘이 같아도 되고 그 칸에서는 찾기에 관한 주장을 하지 않는다.

### 3.6 system 1/2 v0

이 절의 결론: v0는 깊이를 줄이지 않는다. 어려운 경우에 계산을 더해 동화 < 조절 < 형성의 계산량 순서를 구성으로 만들고 잰다. 순서 자체는 구성으로 성립하므로 「구성 확인」이다. 배정이 품질에 기여하는지는 같은 평균 계산의 거꾸로 배정과 무작위 배정 대조로 시험한다(MP-L1-9). 품질 이득과 「빠른 판단」은 약속하지 않는다(MD-1203-14).

- **근거 (LITERATURE, 본문 일부, mechanisms.md 6.2).** 학습 없는 중간 층 조기 종료는 소형에서 무너진다(LayerSkip Table 2). 재귀·깊이 개조는 10^10 token 이상을 학습한다(RR 520억, RRT 150억 ~ 600억). 135M에서 MoR은 vanilla보다 나쁘다(MoR Table 9). 이 계획의 P1 학습량(10^7 ~ 10^8 token)은 문헌 규모의 1% 이하라 loop의 품질 이득을 기대할 수 없다(mechanisms.md 6.2의 해석).
- **원문과 다른 점.** 사용자 원문의 「동화로 판단되면 loop이 적고, depth도 적고」 가운데 깊이를 줄이는 부분을 v0는 구현하지 않는다. 원문이 「해보면서 결정」으로 열어 둔 형성 때의 판단과 forward pass는 OPEN이다. 이것을 결정 후보 D-84로 올린다(§12.1).
- **loop 창.** 형성 경로의 감쇠 loop 창(가운데 층 3 ~ 4개를 한 번 더 적용)은 SPK-4에서 해롭지 않다고 확인될 때만 넣는다. 반증되면 빼고 계산량의 순서는 검증과 쓰기 step만으로 유지한다.
- **단계식 검증의 재계산.** mechanisms.md 6.3의 계산량 표(동화 약 2F, 조절 약 10F, 형성 약 24F)는 경우를 알기 전에 검증 횟수를 달리 적어 9.2(후보 셋을 모두 검증)와 맞지 않는다. 이 문서는 단계식으로 정하고 아래처럼 다시 계산했다.

| 항목 | 동화(공고화 항목) | 동화(1순위에서 멈춤) | 동화(늦음) | 조절 | 형성 | `hope` |
|---|---|---|---|---|---|---|
| 서명 forward | 1 | 1 | 1 | 1 | 1 | 0 |
| 검증 forward | 0 | 1 | 3 | 3 | 3 | 0 |
| 쓰기 step(1 step = c_w F) | 0 | 0 | 0 | k_w | n_f(새 항목 만들기의 조각당 몫) | k_w |
| 쓴 뒤 검사(probe 6개 × 32 token) | 0 | 0 | 0 | 0.75F | 0.75F | 0 |
| loop 창(선택, w = 4, L = 30) | 0 | 0 | 0 | 0 | 0.13F | 0 |
| 응답 디코딩(64 token) | 0 | 0 | 0 | 0 | 0.25F | 0 |
| 합(c_w = 2, k_w = 3, n_f = 10) | 1F | 2F | 4F | 10.75F | 25.13F | 6F |
| 합(c_w = 3) | 1F | 2F | 4F | 13.75F | 35.13F | 9F |

- **기호.** F는 조각 하나의 forward다. 조각 N token에서 `F = N × 2 × N_eff`이고 token당 135M에서 0.224 GFLOP, 360M에서 0.648 GFLOP다(mechanisms.md 3.4의 어림). c_w는 쓰기 step 한 번의 비용(2 ~ 3F)이다. 형성의 쓰기 몫은 새 항목을 만들 때 n_f step이 버퍼의 조각 m개를 함께 처리하므로 조각마다 n_f × c_w F다.
- **순서의 조건.** 동화 ≤ 4F < 조절은 k_w ≥ 1이면 성립한다. 조절 < 형성은 n_f ≥ k_w이면 성립한다. 그래서 k_w의 상한(5)보다 n_f를 크게 둔다(n_f = 10). 이 조건은 봉인 항목이다.
- **평균.** 경우 비율을 data-spec.md 6.4 목표 범위의 가운데(동화와 중립 0.275, 조절 0.575, 형성 0.15)로 두면 조각당 평균은 약 10.5F이고 `hope`는 6F다(늦은 동화의 비율은 무시했다. ESTIMATE).
- **재는 법.** (1) 분석식 FLOPs를 경우별로 장부에 적는다. (2) 같은 입력의 wall time을 경우별로 잰다. (3) 경우별 평균과 분위를 world bootstrap으로 순서 검정한다(구성 확인). (4) 배정된 계산량과 독립 난이도(slot을 비운 손실, 생성기의 변화 종류)의 순위 상관을 내고 `mel-fixdepth`와 같은 입력으로 비교한다(MP-L2-11, mechanisms.md 6.3 ~ 6.4). (5) 배정의 인과는 아래의 배정 대조로 판정한다(MP-L1-9).
- **배정 대조 (LD-24, 새 arm 제안).** `mel-revalloc`(거꾸로 배정)과 `mel-randalloc`(무작위 배정)은 `mel-full`의 판정과 쓰기 결정(어느 조각을 어느 항목에 어느 경우로 쓰는가)을 그대로 따르고, 경우마다 쓰는 계산의 양만 바꾼다. 거꾸로 배정은 조절에 1 step, 새 항목에 k_w step을 쓰고, 남는 계산은 동화 조각의 검증 forward로 채운다. 무작위 배정은 쓰기 step 수를 경우와 무관하게 `mel-full`의 step 분포에서 뽑는다(seed 고정). 세 arm의 평균 FLOPs는 허용오차 [τ_C] 안에서 같게 맞춘다. 쓰기 결정까지 바꾸면 판정의 대조(`mel-randjudge`)와 겹치므로 바꾸지 않는다.
- **상한 문구.** 「계산량이 경우 순서대로 배정되었다」까지만 쓴다. MP-L1-9가 PASS일 때만 「같은 평균 계산에서 경우에 따른 배정이 거꾸로 배정보다 나았다」를 더한다. 아니면 「구성 확인만」이다. 「절감」, 「빠른 판단」, 「적응 계산」은 쓰지 않는다.

### 3.7 Sleep v0

이 절의 결론: Sleep은 store 항목(Melete)이나 빠른 상태(HOPE)를 teacher로 두고, 그것을 올리지 않은 student에 느린 수준의 low-rank expert 하나를 더해 증류한다. 자료는 원장에 남은 조각의 replay와 teacher의 출력이다. store는 지우지 않는다(MD-1203-14).

- **시점 (LD-8).** TR-1B에서 칸별로 복사본을 재우려면 군이 Sleep 전후 state를 관리하거나 칸마다 run을 연다. runtime의 Sleep은 현재 세션 state에서 돈다. 투입이 끝났다는 표시 전에 돌므로 비용은 그 칸의 투입 구간에 들어간다. UJ1에서는 ⑩의 `fcl sleep`이다. P1은 세션마다 Sleep 한 번이다.
- **teacher와 student.** Melete: 지난 Sleep 뒤에 쓴 항목을 하나씩 올린 모델이 teacher다. HOPE: 빠른 상태를 올린 모델이 teacher다. student는 slot을 비운 모델에 새 expert(기반 FFN down-proj의 rank r_s 가지, B = 0에서 시작, LD-9)를 더한 것이다. 새 expert만 학습한다.
- **자료.** (1) 그 항목에 쓴 조각의 replay(계보의 source root ID로 찾는다). (2) 그 조각의 앞부분을 주고 teacher가 이어 쓴 출력(비율 [자리표시]). (3) 원능력 보존용 일반 글. 한 배치에 여러 항목과 일반 글을 섞는다(교차 replay, mechanisms.md 7.5). 한 항목만 이어서 넣지 않는다.
- **목적.** `L_sleep = Σ_항목 KL(teacher_항목 ‖ student) + β_s × KL(기반 ‖ student; 일반 글)`. 논문의 GKD 꼴에서 on-policy 비율 λ는 0에서 시작하고 dev에서 정한다. Learning to Imitate의 보상은 쓰지 않는다.
- **예산.** replay token에 대한 epoch 수 sleep_ep(격자 2, 5, 15. base-env-compute.md E8-2의 근거 없는 어림)를 dev에서 정한다. `hope`, `mel-full`, `replay-only`에 같은 예산을 준다.
- **뒤처리.** `hope`와 `mel-nostore`는 Sleep 뒤 빠른 상태를 비운다(논문의 보내는 쪽 리셋). `mel-full`의 항목은 지우지 않고 공고화 표시(Sleep version)를 단다. 공고화 표시가 있는 항목은 읽기 전용이다. slot을 비운 상태로 먼저 판정하고(LD-16) 새 정보는 자식 항목에 쓴다(LD-17). 새 임계는 없다.
- **이중 적용 검사.** Sleep 뒤 항목을 올리게 강제한 정답률과 올리지 않은 정답률, Sleep 전 올린 정답률을 비교한다. 올림 강제가 나쁘면 이중 적용이다(mechanisms.md 7.3, MP-L1-8).
- **대조.** `replay-only`는 같은 예산으로 새 expert를 replay 조각의 next-token 손실로만 학습한다(teacher 없음). 증류와 단순 replay를 가른다.
- **논문의 값 (LITERATURE).** Sleep 논문의 하이퍼파라미터 표(부록 Table 5: lr 5e-6, batch 32, Sleep steps 100, LoRA rank 64, alpha 128)는 수학 추론 실험의 값이다. 지식 주입이나 Hope 실험의 값이 아니다(hope-sleep-sources.md B4-6). 출발값의 참고로만 쓴다.
- **비용.** Sleep 한 번 = 증류 자료 크기 N_D × (생성 비용 + 약 3 × forward)와 확장된 student의 추가분이다(hope-sleep-sources.md B8-5). 논문에 N_D가 없어 식으로만 둔다.

### 3.8 추가 파라미터, 메모리, 계산량

이 절의 결론: 135M에서 schema 하나는 약 1.0MB이고 Sleep expert 하나는 약 8.1MB다. OL-1을 뺀 학습은 2026-12-03 어림(노트북 기준)에서 12GB의 안전 한계(11GB) 안에 든다(ESTIMATE). GPU 인스턴스의 peak 메모리는 첫 실측(P1a-N2)에서 잰다. OL-1의 2차 미분 메모리는 어림의 근거가 다른 계산이라 SPK-1 (ii)에서 잰다. 값은 식으로 계산했다.

| 항목 | 135M | 360M | 식 | 출처 |
|---|---|---|---|---|
| 기반 총 파라미터 | 134,515,008 | 361,821,120 | safetensors 합계 | base-env-compute.md E1-1 |
| 빠른 가지(slot 하나, rank 8) | 506,880(1.01MB, 기반의 0.38%) | 901,120(1.80MB, 0.25%) | `L × r × (ffn + d)` | mechanisms.md 9.1 |
| 항목의 나머지 필드 | 약 5 ~ 6KB | 약 6 ~ 7KB | key, 지지 집합, label, 통계, 계보, hash | mechanisms.md 9.1 |
| store 1,000 항목 | 1.01GB | 1.80GB | 항목 수 × 가지 bytes | 이 문서 |
| OL-1이 배우는 A의 초기값 | 368,640 | 655,360 | `L × r × ffn` | 이 문서(LD-14) |
| 적응 arm의 adapter(전 층 down-proj rank 6) | 380,160(OL-1의 368,670과 약 3% 차이) | 675,840(OL-1의 655,392와 약 3% 차이) | `L × 6 × (ffn + d)`. OL-1은 A0와 층별 step 크기(L개) | 이 문서(LD-25) |
| Sleep expert 하나(rank r_s = 64) | 4,055,040(8.1MB, 3.01%) | 7,208,960(14.4MB, 1.99%) | `L × r_s × (ffn + d)` | 이 문서(LD-9). r_s = 64는 Sleep 부록 B의 「차원 64 MLP block」을 읽은 해석에서 왔다(근거 없는 적용) |
| 중간 수준 가지(선택: 수준 2 × 6층, rank 32) | 442,368(0.33%) | 737,280(0.20%) | `2 × 6 × 2 × d × 32` | hope-sleep-sources.md B8-3 |
| NMM(선택, 4층) | 147,456(0.11%). λ 게이트 포함 230,436(저랭크) ~ 1,483,812(전체) | 245,760(0.07%). 391,740 ~ 3,955,260 | B8-3의 식 | hope-sleep-sources.md B8-3 |
| 조각 forward의 token당 FLOPs | 0.224 GFLOP | 0.648 GFLOP | `2 × N_eff`, `N_eff = N_body + 0.2 × N_emb` | mechanisms.md 3.4 |
| 쓰기 step 1회(256 token): 2026-12-03 어림(노트북 기준 / host CPU) | 7.6ms / 0.29s | 15.1ms / 0.83s | 유효 TFLOPS 가정 | mechanisms.md 3.4(처리량은 근거 없는 어림) |
| OL-1 학습 메모리(2차 미분, 1K token) | 약 2.5GB. 상한이 아니다. 안쪽 3 step을 펼친 2차 역전파는 약 3배라 11GB 근처일 수 있다 | 약 4.0GB. 같은 주의 | 모듈 학습 표의 값을 옮겼다. 그 표는 안쪽 갱신을 통과하는 2차 미분을 잰 것이 아니다 | base-env-compute.md E3-2. 실측은 P1-T04의 첫 실측(P1a-N2)과 SPK-1 (ii) |
| TR-1A 전체 미세조정(4K token) | 6.5GB(checkpointing 4.1GB) | 12.6GB(checkpointing 8.3GB) | 메모리 식(가중치, optimizer, activation, logits) | base-env-compute.md E3-2. 360M은 checkpointing이 필요하다 |
| 안전 한계 | 11GB | 11GB | 2026-12-03 어림(노트북 기준): 12,227MiB에서 화면 사용분을 뺀 값. GPU 인스턴스의 한계는 P1a-N2에서 잰다 | base-env-compute.md E3-1 |

### 3.9 조각 하나의 처리 순서

```mermaid
flowchart TD
  x["조각 x 도착"] --> sig["서명 forward, 빠른 가지 끔: 평균 은닉, 활성 집합, token 손실"]
  sig --> empty{"store가 비었는가"}
  empty -- 예 --> formation["형성: 추정, 대기 context의 버퍼에 붙임, 새 버퍼면 세 요소 응답"]
  empty -- 아니오 --> cand["store key와 cosine, 후보 최대 셋"]
  cand --> cons{"1순위가 공고화 항목이고 slot 비움으로 설명되는가"}
  cons -- 예 --> asm0["동화: 올리지 않음"]
  cons -- 아니오 --> v1["공고화되지 않은 1순위 후보를 slot에 올려 검증 forward"]
  v1 --> q1{"정합, 설명 이득, 잔여 놀람이 동화 기준을 채우는가"}
  q1 -- 예 --> asm1["동화: 쓰지 않음"]
  q1 -- 아니오 --> v23["나머지 후보 검증 forward"]
  v23 --> judge{"규칙 판정"}
  judge -- 동화 --> asm2["늦은 동화: 쓰지 않음"]
  judge -- 조절 --> acc["올린 항목만 k_w step 쓰기, 검사, 실패하면 되돌림"]
  judge -- 공고화 항목의 조절 --> child["자식 항목을 만들어 쓰기, 자식이 부모를 대신함"]
  judge -- 형성 --> formation
  formation --> buf{"그 버퍼에 사용자 답, 버퍼 m개, 투입 끝 가운데 하나인가"}
  buf -- 예 --> newitem["새 항목 만들기: n_f step"]
  buf -- 아니오 --> keep["버퍼에 보관"]
  asm0 --> commit["commit: key, 통계, 이름 집합, 계보, hash, 내리기 규칙, trace"]
  asm1 --> commit
  asm2 --> commit
  acc --> commit
  child --> commit
  newitem --> commit
  keep --> commit
```

### 3.10 이 문서가 더한 설계 결정

이 절의 결론: 뼈대(MD-1203-11 ~ 18)만으로는 구현이 정해지지 않는 곳에 아래 결정을 더했다. 모두 PROPOSAL이다. 뼈대와 다르게 간 곳은 LD-2, LD-3, LD-10, LD-11이다. LD-17 ~ LD-25는 2026-12-03의 독립 기술 검토를 반영하며 더했고, LD-1, LD-15, LD-16은 그때 내용을 고쳤다.

| 번호 | 결정 | 이유 | 바뀌면 달라지는 곳 |
|---|---|---|---|
| LD-1 | 판정의 단위는 생성기의 조각(한 context의 하루치 관측)이고, 문서 렌더링에서는 문서의 문단이다(LD-19). 조각의 token 수는 일정하지 않다 | 조각 하나가 context 하나를 담는다. 고정 256 token 묶음은 교대 stream에서 context를 섞는다 | §3.5, §3.6의 F, §10.1의 시간 |
| LD-2 | 단계식 검증에서 1순위가 아닌 후보가 동화 기준을 채우면 그 후보로 동화한다(늦은 동화, 4F). 쓰지 않는다 | cosine 1순위가 이웃 context일 수 있다(같은 영역·다른 내용을 embedding이 못 가른다, mechanisms.md 4.5). 더할 정보가 없는 schema에 쓰면 사용자 정의의 동화와 어긋난다 | §3.5, §3.6, MP-L0-6 |
| LD-3 | 질문의 경로는 후보를 단계식으로 올려 답하고, 답 신뢰 임계 τ_a 아래면 세 요소로 답한다 | 답이 정해지지 않는 문항(data-spec.md 5.6의 u2·u3)에서 지어내지 않게 한다 | §3.5, MP-L2-4, MP-L2-8 |
| LD-4 | 과제 때 정보 D는 context에 없다. HOPE(Sleep) 군과 Melete 군에서 D의 통로는 가중치와 store뿐이다. 최근 창을 남기는 변형은 dev 탐색으로만 둔다 | 기제의 인과 시험이 가장 깨끗하다. 기억만이 먼 정보의 통로일 때 회수가 낮다는 보고가 있다(hope-sleep-sources.md B5-7). 이 위험은 RSK-7이다 | §5.3, §8.1 |
| LD-5 | 투입이 끝나면 형성 버퍼에 남은 조각으로 새 항목을 만든다 | 형성 조각의 정보가 사라지지 않게 하고 계산 장부를 닫는다 | §3.5, §3.6 |
| LD-6 | 공통 쓰기 규칙: 조각마다 언어모델 손실의 gradient로 k_w step, 층별 step 크기(OL-1), 벡터별 norm clip. k_w = 1이면 HOPE Eq 71의 꼴이다. 조절 뒤 검사와 되돌림은 Melete 판정의 몫이고 공통 규칙이 아니다 | 세 군의 차이를 판정과 store에만 남긴다 | §3.2, §3.3, §4.2 |
| LD-7 | 상주 용량 K_res(작은 값)와 미사용 기간으로 내리기와 보관을 실제로 일으킨다 | P1에서는 용량이 남아 내리기가 저절로 일어나지 않는다 | §3.4, MP-L0-2 |
| LD-8 | Sleep은 TR-1B의 칸 경계 snapshot마다 복사본에서 한 번, UJ1에서는 `fcl sleep`으로 돈다. `hope`·`mel-nostore`는 Sleep 뒤 빠른 상태를 비우고 `mel-full`은 항목을 남긴다 | 칸 사이 비교를 같은 조건으로 만든다. 남기기는 store의 정의(CORE-4)다 | §3.7, §10.1 |
| LD-9 | Sleep의 expert는 기반 FFN down-proj의 rank r_s 가지(B = 0에서 시작)이고 Sleep 한 번에 하나다 | 빠른 가지와 같은 자리에 두어 「빠른 수준에서 느린 수준으로 옮긴다」를 같은 운반체로 만든다 | §3.7, §3.8 |
| LD-10 | `mel-noswitch`: 새 항목은 정합 f가 τ_f 아래일 때만 말없이 만든다. 나머지는 가장 가까운 항목에 조절로 쓴다. 되묻기는 없다 | docs/09 정의 그대로면 빈 store에서 항목이 하나만 생겨 `mel-nostore`와 구별되지 않는다(CP-10) | §6.4, MP-L1-4 |
| LD-11 | `mel-fixdepth`: 모든 조각에서 후보 셋을 검증하고(단계식 멈춤 없음) loop 창을 쓰지 않는다. 쓰기는 판정대로 둔다 | v0는 깊이를 바꾸지 않는다. 쓰기까지 고정하면 `mel-alwayswrite`와 겹친다(CP-11) | §6.4, MP-L2-11 |
| LD-12 | source 철회 뒤 그 source에 기댄 항목은 보관 층에 철회 표시로 남고 후보 검색에서 빠진다. store가 없는 arm의 빠른 상태에는 표시로 남길 항목이 없다. source를 철회하거나 바꾸면 A0와 B = 0에서 시작해 남은 조각을 받은 순서대로 다시 쓴다(바꾼 글은 원래 조각의 자리에 선다) | 단조 증가(지우지 않는다)와 삭제 동등(보장 (5))을 함께 지킨다. 철회 표시가 붙은 항목은 재생 쪽에 없으므로 재생과 견주는 범위와 보존을 따로 보는 범위를 나눈다(§8.3의 표 (다)) | §3.4, §8.3, MP-L0-3, P1-T13 |
| LD-13 | HOPE는 arXiv v1(식 70–97)을 기본으로 인용하고 NeurIPS 본문판과의 차이를 주석으로 단다. NMM을 넣으면 α는 유지 계수로 적는다 | 두 판본의 식 번호와 수치가 다르다(hope-sleep-sources.md B9-1). α의 방향이 논문마다 다르다(B9-6) | 인용, 구현 문서 |
| LD-14 | 바깥 loop(OL-1)가 배우는 것은 빠른 가지 A의 초기값 A0와 층별 step 크기다. B의 초기값은 0으로 고정한다 | 새 slot이 언제나 함수를 보존한다. A0가 「활성의 어느 방향을 기록할지」를 정한다 | §4.2 |
| LD-15 | store가 비었을 때(세계의 첫 조각)는 형성이고, 추정은 slot을 비운 기반으로 한다. 항목이 셋보다 적으면 후보와 검증은 있는 항목 전부다 | 가장 비슷한 schema가 없다. 후보 수를 고정하면 빈 자리를 채울 규칙이 따로 필요하다 | §3.5 |
| LD-16 | 공고화 표시가 있는 1순위 후보는 slot을 비운 상태로 먼저 판정한다. 잔여 놀람(조각)이나 답 신뢰(질문)가 기준을 채우면 올리지 않는다. 채우지 못할 때는 LD-17을 따른다 | Sleep 뒤의 이중 적용을 막는다. 기존 임계(τ_z, τ_a)를 다시 쓰므로 새 임계가 없다 | §3.5, §3.7, MP-L1-8 |
| LD-17 | 공고화 항목은 읽기 전용이다. 올리지도 쓰지도 않고 설명 이득을 계산하지 않는다. 1순위가 공고화 항목이고 정합 f ≥ τ_f인데 slot 비움으로 설명되지 않고 다른 후보도 기준을 채우지 못하면 그 항목의 자식 항목에 조절로 쓴다. 자식은 A0와 B = 0에서 시작하고(부모의 변화량을 복사하지 않는다) key, 통계, label, 이름 집합을 물려받는다. 그 뒤 후보 검색에서 자식이 부모를 대신한다 | 공고화된 내용은 Sleep expert에 있으므로 항목을 다시 올리거나 고치면 이중 적용이 된다. 단조 증가를 지키며 새 정보만 자식에 담는다 | §3.5, §3.7, MP-L0-4, MP-L1-8 |
| LD-18 | 형성 버퍼는 대기 context별로 둔다. 형성으로 판정된 조각은 서명 평균과의 cosine이 τ_f 이상인 대기 버퍼 가운데 가장 가까운 것에 붙고, 없으면 새 버퍼를 연다. 세 요소의 응답은 새 버퍼를 연 조각에서 한 번 낸다. 새 항목은 버퍼마다 만든다 | 새 context 둘 이상의 조각이 섞여 들어오면 버퍼 하나로는 두 context가 한 항목에 섞인다. 같은 대기 context에서 되묻기를 되풀이하지 않는다 | §3.5, MP-L1-7, MP-L2-8 |
| LD-19 | 문서 렌더링은 문단 단위로 판정한다. 문단은 빈 줄로 나누고(learner 쪽 규칙) [자리표시: 256] token을 넘으면 문장 경계에서 자른다 | 한 문서가 두 context를 다루면 문서 하나가 한 항목에 쓰인다 | LD-1, §3.5, §5.4 |
| LD-20 | 질문 경로의 정합 임계 τ_f^q는 조각의 τ_f와 따로 dev-A에서 보정한다. 보정의 표지는 질문의 근거 context(evaluator)다 | 질문은 조각보다 짧고 문장 틀이 달라 cosine 분포가 다르다 | §3.5, MP-L2-8 |
| LD-21 | 판정 채점과 임계 보정은 context 단위 정답 표지로 한다(§5.4). 새 context의 둘째부터 m째 조각은 보정에서 빼고 따로 보고한다. 규칙표 단위(schema 단위) 표지는 L3와 뒤 phase에만 쓴다 | v0의 store 단위가 context다. 규칙표 단위로 보정하면 같은 규칙표의 다른 context가 동화나 조절로 채점되어 MP-L1-1의 특이성과 맞지 않는다. 형성 표지를 learner의 버퍼 크기와 무관한 data 쪽 성질로 둔다 | §3.5, §5.4, MP-L2-7 |
| LD-22 | learner 쪽 고유명 추출기와 문자열 라우터 `mel-lexroute`(§3.5의 규칙). 추출기는 runtime 안에 있고 evaluator 파일을 읽지 않는다. SPK-2의 전환안도 cue span 표지 대신 이 추출기를 쓴다 | 관측 조각의 머리글에 장소 이름이 있어 찾기가 문자열 일치로 풀릴 수 있다. 문자열 경로의 대조가 없으면 찾기의 주장이 이름 일치를 넘는지 알 수 없다 | §3.5, §5.5, MP-L1-4, SPK-2 |
| LD-23 | 학습한 군(`hope`, `mel-*`)과 적응 arm의 바닥 조건 둘: (i) 정보 D 없이 묻기 (ii) 같은 split, 같은 family의 짝지은 다른 세계의 state로 묻기. 질문만 더하고 새 투입은 없다. 이득은 바닥 위의 값으로 보고한다 | 학습한 쪽은 같은 생성기의 학습 세계로 질문-답 감독을 받았다. family 수준의 지식(F2의 공통 규칙, 공유된 값 어휘)으로 얻는 점수를 기제의 이득과 가른다 | §2.3, MP-L2-10 |
| LD-24 | 계산 배정의 대조 `mel-revalloc`, `mel-randalloc`은 `mel-full`의 판정과 쓰기 결정을 그대로 따르고 경우마다 쓰는 계산의 양만 바꾼다(§3.6). 평균 FLOPs는 [τ_C] 안에서 맞춘다 | 계산 배정만 바꿔야 배정의 기여를 가른다. 쓰기 결정까지 바꾸면 판정의 대조와 겹친다 | §3.6, MP-L1-9 |
| LD-25 | 같은 노출의 원칙: 학습한 군과 견주는 Transformer 쪽 주 비교는 같은 train 세계, 같은 seed당 token, 같은 축의 학습 파라미터 수(허용오차 [τ_B] 안)로 학습시킨 적응 arm이다. TR-1A의 주 비교도 그 출발점에서 시작한다. 학습하지 않은 arm은 참고로 남긴다 | 학습한 군만 과제 family로 학습하면 L2 비교가 「기제 대 Transformer」가 아니라 「과제 family로 학습한 쪽 대 영점」이 된다 | §4.10, MP-L2-2, MP-L2-3, MP-L2-5 |

## 4. 학습 레시피

이 절의 결론: 기제 자체인 투입 중의 online 쓰기 말고 P1에서 학습하는 것은 넷이다(선택 학습 둘은 따로). 바깥 loop가 배우는 「쓰는 법」(OL-1, 기본), Sleep 중의 증류(느린 수준의 expert), Transformer 군의 같은 노출 적응 arm(새 arm 제안, §4.10), TR-1A의 미세조정 arm이다. 기반 가중치, 판정, key, 응답 틀은 학습하지 않는다. OL-1의 checkpoint는 seed마다 하나이고 HOPE(Sleep) 군과 Melete 군의 모든 학습 arm이 같은 쓰기 규칙으로 함께 쓴다(MD-1203-15). 쓰기 증강은 증강 없이부터 단계식으로 시험한다(D-83).

### 4.1 학습하는 것과 하지 않는 것

| 대상 | 학습하는가 | 방법 | 언제 | 규모 | 근거 |
|---|---|---|---|---|---|
| 기반 가중치 | 하지 않는다(TR-1A의 미세조정 arm만 예외) | 해당 없음 | 해당 없음 | 해당 없음 | MD-1203-12 |
| 쓰는 법: 빠른 가지 A의 초기값 A0와 층별 step 크기(OL-1) | 한다(기본) | 바깥 loop의 메타 학습 | P1-T09 | seed당 0.5억 / 1.5억 / 5억 token(ESTIMATE) | mechanisms.md 9.3은 선택으로 두었다. 이 계획은 기본으로 둔다(MD-1203-15) |
| schema 내용(항목의 A·B) | 바깥 loop가 아니라 투입 중의 online 쓰기로만 | 공통 쓰기 규칙(LD-6) | 투입 중 | 조각당 k_w step | §3.5 |
| 판정, key, 응답 틀, 임계 | 하지 않는다(규칙) | dev-A의 격자 보정 | P1-T20, P1-T14 | 임계 4 ~ 6개의 격자 | mechanisms.md 9.3 |
| loop 창의 감쇠 계수와 진입 adapter(OL-3) | 선택 | 짧은 적응 학습 | SPK-4를 통과할 때만 | seed당 10^7 ~ 10^8 token | mechanisms.md 9.3 |
| NMM(OL-2) | 선택 | Titan-Llama식 outer 학습 | NMM을 넣을 때만(D-85 (b), 또는 (a)에서 SPK-6 뒤에 넣기로 정했을 때) | [자리표시] | hope-sleep-sources.md B8-6 |
| Sleep expert | Sleep 중에만 | 증류(§3.7, §4.4) | 세션마다 Sleep 한 번 | sleep_ep × replay token | §3.7 |
| 같은 노출을 받은 적응 arm `ctx-full-adapt`, `rag-adapt`(새 arm 제안) | 한다 | 기반 전 층 FFN down-proj의 rank 6 LoRA를 「context의 정보를 읽고 질문에 답하기」로 학습(§4.10) | P1-T30 | seed당 OL-1과 같은 token(0.5억 / 1.5억 / 5억), seed 수는 OL-1과 같다 | 이 문서(LD-25) |
| TR-1A의 `ft-full-adapt`, `ft-lora-adapt`, `ft-replay-adapt`(주)와 `ft-full`, `ft-lora`, `ft-replay`(참고) | 정보 D로 학습 | §4.5 | P1-T24 | epoch 격자 1, 3, 10, 30 | data-spec.md 10 |
| 얕은 출구 adapter | 하지 않는다 | 해당 없음 | D-84 (b)일 때만. SPK-4의 탐색에서는 학습 없이 작게 잰다 | 해당 없음 | §12.1 |

### 4.2 바깥 loop OL-1: 쓰는 법

**이 계획의 설계 결정 (MD-1203-15, PROPOSAL).** mechanisms.md 9.3은 이 학습을 「선택」으로 두었다. 이 계획은 기본 학습으로 둔다. 쓰기가 표면이 다른 질문으로 이어지는지가 가장 큰 위험(RSK-1)이고, 증강 없이 그것을 시도하는 첫 수단이기 때문이다(§4.8). `mel-untrained`는 OL-1과 OL-3를 건너뛴 arm이다.

- **배우는 것 (LD-14).** 층별 A0(rank × FFN 폭)와 층별 step 크기(로그 척도)다. B의 초기값은 0으로 고정한다. 새 slot은 언제나 함수를 보존하고, A0가 「활성의 어느 방향을 기록할지」를 정한다. 135M에서 368,640개, 360M에서 655,360개다.
- **에피소드.** (1) train split의 세계 하나에서 context c를 고른다. (2) c의 조각 k개(k ∈ {1, 3}, [자리표시])를 공통 쓰기 규칙으로 쓴다. slot은 A0와 B = 0에서 시작한다. 조각 k개는 두 종류의 창에서 고른다. 이어진 창은 c의 조각을 시간 순으로 한 칸씩 민 것이고, 수정 창은 옛 값을 말한 가장 가까운 앞 조각과 수정 조각을 함께 담은 것이다(수정 질문은 이어진 창에서 거의 나오지 않는다). (3) c에 관한 질문 n개(n = 4, [자리표시])에 답한다. 질문은 조각의 문장 틀과 다른 Q 틀(train의 Qa bank)을 쓴다. 과제 유형은 recall, combine, revise(해당할 때), transfer다. (4) 무관한 일반 글 u로 보존 항을 잰다. u는 perplexity를 재는 일반 글과 같은 규칙으로, 평가에 쓰지 않은 다른 책 둘에서 새로 뽑는다. 평가용 구간은 학습에 넣지 않는다.
- **손실.** `L_outer = mean_q CE(답 ; 질문 q, 쓴 뒤의 slot) + β × KL(기반 ‖ 쓴 뒤의 모델 ; 무관한 글 u)`. 새 slot의 함수 보존은 B = 0으로 정확히 성립하므로 함수 보존 항(mechanisms.md 9.3)은 쓴 뒤의 KL 항으로 줄어든다.
- **gradient 방식.** 안쪽 갱신을 통과하는 gradient(2차 미분)와 안쪽 gradient를 상수로 두는 1차 근사를 SPK-1의 일부와 P1-T09의 dev에서 비교한다. 같은 계산에서 dev-A의 다른 표면 질문 정답률이 높은 쪽을 고른다. 1차 근사는 「무엇을 쓸지」를 정하는 사영이 바깥 손실의 신호를 덜 받는다는 주의가 있다(base-env-compute.md E3-1 (10)). 2차 미분의 메모리와 처리량은 모듈 학습의 어림(§3.8, §10.1)이 상한이 아니므로 SPK-1 (ii)에서 먼저 잰다. 그 실측이 본 학습(RUN-5)의 전제다.
- **이웃 context 문항(선택).** c를 쓴 slot으로 이웃 context c′의 질문에 답하게 해 특이성을 배우게 하는 변형은 dev에서만 비교한다([자리표시]).
- **checkpoint.** seed마다 하나다. 모든 학습 arm이 같은 쓰기 규칙으로 함께 쓴다. arm마다 따로 학습하지 않는다. 계산 규모는 이 전제로 센다(§10.1). 조기 종료의 기준(평가 간격, 지표, patience)은 학습 전에 manifest에 봉인하고 dev-A로만 고른다.
- **일반화의 상한.** OL-1은 같은 구조 family(F1, F2)의 train 세계로 배운다. 그래서 주장 범위는 「이 family의 새 세계」다. 「새 구조에 일반화한다」는 F3에서만 말할 수 있다(data-spec.md 7.2, hope-sleep-sources.md B8-6).

**초매개변수의 출발값.** 값마다 출처의 종류를 적었다. 「논문의 값」은 다른 모델·다른 실험의 값이다. 모든 값은 dev에서 다시 정하고 봉인한다. 임시 값으로 낸 점수는 근거가 아니다. SPK-1 뒤에 바꾼다.

| 항목 | 출발값 | 출처의 종류 | 위치 |
|---|---|---|---|
| 빠른 가지의 자리 | 전 층 FFN down-projection | 조사 기록의 제안. 층·행렬의 선택은 근거 없는 제안 | mechanisms.md 9.1 |
| rank r | 8 | 조사 기록의 제안(문헌 선례: D2L의 down-proj rank 8) | mechanisms.md 9.1 |
| A0의 출발값 | 행렬마다 평균 0, 표준편차 1/√(입력 차원)인 정규 분포. init_seed 0(임시) | 이 문서의 선택 | `fcl/model/fast/branch.py` |
| 조각당 쓰기 step k_w | 3, 상한 5 | 조사 기록의 제안 | mechanisms.md 9.2 |
| 새 항목의 쓰기 step n_f | 10 | 조사 기록의 제안 | mechanisms.md 6.3 |
| 형성 버퍼 m | 3 | 조사 기록의 제안 | mechanisms.md 4.8 |
| 후보 수 | 3 | 조사 기록의 제안(CaLLM 선례) | mechanisms.md 9.2 |
| 쓰기 배수 λ | clip(z / z_ref, 0.25, 1) | 근거 없는 제안 | mechanisms.md 4.8 |
| 쓴 뒤 검사 probe | 4 ~ 8개 × 32 token | 근거 없는 제안 | mechanisms.md 6.3 |
| 통계 초기화 n_min | 5 | 근거 없는 제안 | mechanisms.md 4.8 |
| 상주 용량 K_res | [자리표시] | 근거 없는 제안 | 이 문서(LD-7) |
| 쓰기 손실 | 조각 token의 next-token CE, token 균일 | 조사 기록의 제안(IP-TTT Thm 1) | mechanisms.md 3.5 |
| norm clip | [자리표시]. 지금 쓰는 임시 값 1.0 | 근거 없는 제안(Locas §2.4 계열) | mechanisms.md 3.5 |
| 안쪽 step 크기의 초기값 | [자리표시], dev 격자. 지금 쓰는 임시 값 1.0 | 근거 없는 제안 | 이 문서 |
| KL 무게 β | [자리표시] | 근거 없는 제안 | 이 문서 |
| 에피소드 수 | 5 × 10^4 ~ 5 × 10^5 | 조사 기록의 어림 | mechanisms.md 9.3 |
| 에피소드당 token | 약 896(조각 256 token 셋과 질문 128 token 가정) | 조사 기록의 어림. LD-1의 조각 단위면 더 작다. 생성기의 관측 조각은 약 36 token이다(2026-12-31의 어림). 소규모 학습의 분량은 에피소드 수가 아니라 token 수로 정한다 | mechanisms.md 9.3 |
| seed당 학습 token | 0.5억 / 1.5억 / 5억 | 조사 기록의 근거 없는 어림 | base-env-compute.md E8 |
| 바깥 optimizer | AdamW, lr 5e-4에서 1e-5로 cosine, weight decay 0.01, betas (0.9, 0.95), grad clip 10 | 논문 코드의 값(Titan-Llama, 1B 기준, 소형에서 재탐색 필요) | hope-sleep-sources.md B8-6 |
| seed | 봉인 전에 dev-B의 분산으로 정한다(최소 3). 봉인 뒤 늘리지 않는다 | 조사 기록의 제안(3, 단계 gate로 5)을 검토 반영으로 바꿨다 | base-env-compute.md E7-2, §4.7 |
| Sleep의 lr, batch, steps, rank, alpha | 5e-6, 32, 100, 64, 128 | 논문의 값(Sleep 부록 Table 5, 수학 추론 실험) | hope-sleep-sources.md B4-6 |
| Sleep expert rank r_s | 64 | 논문 서술의 해석(근거 없는 적용) | hope-sleep-sources.md B4-6, B8-2 |
| sleep_ep | 2 / 5 / 15 | 조사 기록의 근거 없는 어림 | base-env-compute.md E8-2 |
| NMM의 층과 구조(선택) | 0–3층, KV head마다 3층 64×64 MLP | 논문 코드의 값(Titan-Llama 16층의 0–3층) | hope-sleep-sources.md B8-2 |
| NMM segment(선택) | 256 또는 512 token | 논문의 값(512 ~ 2048)과 조사 기록의 제안(256) | hope-sleep-sources.md B8-2 |
| NMM 게이트 초기값(선택) | λ 0.05, 또는 게이트 b = −10 | 논문 코드의 값 / 조사 기록의 제안 | hope-sleep-sources.md B8-4 |
| loop 창(선택) | 가운데 층 3 ~ 4개, 반복 2, 감쇠 계수 격자 | 논문의 방식(TFL의 block-mode)과 조사 기록의 제안 | mechanisms.md 6.3, 10.2 |
| TR-1A의 lr, epoch, replay 비율 | §4.5 | 근거 없는 제안과 dev 절차 | 이 문서 |

### 4.3 선택 학습: OL-3(loop 창)과 OL-2(NMM)

- **OL-3.** SPK-4가 해롭지 않은 창을 찾았을 때만 한다. 감쇠 계수와 창 진입 adapter를 언어모델 손실과 KL(r = 1 출력 ‖ 기반)로 seed당 10^7 ~ 10^8 token 학습한다(mechanisms.md 9.3). 같은 seed의 공유 checkpoint에 들어간다. SPK-4가 반증하면 하지 않는다. 품질 이득을 기대하지 않는다(문헌 규모의 1% 이하, mechanisms.md 6.2).
- **OL-2.** NMM을 넣을 때만 한다(D-85 (b), 또는 (a)에서 SPK-6 뒤에 넣기로 정했을 때). NMM의 초기 가중치, 게이트 사영, λ 게이트를 next-token 손실로 학습한다(Titan-Llama의 방식, hope-sleep-sources.md B8-6). 학습 sequence는 segment보다 훨씬 길어야 한다(Titan-Llama는 16K, segment의 32배). 고른 GPU의 메모리에서 되는지는 NMM을 넣기로 정한 뒤 P1-T04의 재측정(§9.1의 (ㄷ))에서 잰다.

### 4.4 Sleep의 증류

- **목적.** 깨어 있는 동안 빠른 수준(Melete는 store 항목)에 쓴 것을 느린 수준의 expert로 옮긴다. 공고화의 시험은 Sleep 뒤 그 항목을 올리지 않고 답하게 하는 것이다(MP-L1-8).
- **자료.** 원장에 남은 조각의 replay, 그 조각의 앞부분을 주고 teacher가 이어 쓴 출력, 일반 글이다(§3.7). 외부 자료와 현대 LLM이 만든 글은 쓰지 않는다.
- **규모.** 한 번의 Sleep은 replay token × sleep_ep만큼 student를 학습한다. teacher forward 한 번과 student forward·backward를 더해 token당 약 1.5배의 학습 비용으로 센다(§10.1의 식). P1은 세션마다 한 번이다.
- **optimizer.** AdamW, 출발값은 Sleep 부록 Table 5의 값을 참고한다(위 표). on-policy 비율 λ는 0에서 시작하고 dev에서 정한다.

### 4.5 TR-1A arm의 레시피와 자료 조건

이 절의 결론: TR-1A는 공통 checkpoint 위의 추가 학습 비교다(가정(D-52 추천안 (a))). Transformer 쪽 주 비교는 같은 노출을 받은 출발점(기반에 그 seed의 `ctx-full-adapt` adapter를 합친 가중치)에서 시작하는 `ft-*-adapt`다(LD-25). 기반에서 바로 시작하는 `ft-*`는 참고다. 미세조정 arm의 학습률, epoch, replay 비율은 조사 기록에 값이 없다. 아래는 근거 없는 출발값과 dev에서 정하는 절차다.

| arm | 정의 | 출발값과 절차 | 근거 |
|---|---|---|---|
| `ft-full-adapt`, `ft-lora-adapt`, `ft-replay-adapt`(주, 새 arm 제안) | 같은 노출을 받은 출발점(기반에 그 seed의 `ctx-full-adapt` adapter를 합친 가중치)에서 아래 `ft-*`와 같은 레시피 | 아래 `ft-*`의 출발값과 절차를 그대로 쓰고 lr은 따로 sweep한다. seed마다 그 seed의 adapter에서 시작한다 | LD-25. 2026-12-03 검토의 범위 밖 지적 |
| `ft-full`(참고) | 기반 checkpoint에서 그 world의 D(raw)로 전체 미세조정 | lr 격자 {1e-5, 3e-5, 1e-4, 3e-4}를 dev-A에서 sweep(근거 없는 제안). 30 epoch까지 한 번 학습하고 1, 3, 10, 30 epoch에서 closed-book 평가. 360M은 gradient checkpointing | data-spec.md 10.1, 10.3. base-env-compute.md E3-2 |
| `ft-lora`(참고) | 기반 checkpoint에서. 7개 선형 행렬 전부에 LoRA, α = 2r | rank는 학습 파라미터 수가 같은 칸에서 `mel-full`이 만든 store 항목의 파라미터 수 합(dev-A 평균)과 같도록 정한다. lr은 따로 sweep한다 | base-env-compute.md E7-1(파라미터 수로 맞춘다, Biderman 2024의 설정) |
| `ft-replay`(참고) | `ft-lora`에 일반 글 replay를 섞는다 | replay 비율 ρ 출발값 0.25(근거 없는 제안. 이웃 문헌 값: LAMOL의 생성 sample 비율은 0.1 ~ 0.3에서 포화, GPT-2 small, mechanisms.md 7.2) | 같음 |
| `hope`, `mel-full` | 자기 방식(시간순 투입과 online 쓰기, Sleep). TR-1B 세션의 상태를 그대로 쓴다 | 과제 때 D가 context에 없으므로(LD-4) TR-1B의 답이 곧 closed-book 답이다 | docs/15 §6.5 |

- **자료 조건.** raw(조각과 문서를 시간 순서대로 next-token 학습)가 주 조건이다. reformat(같은 원자 문장을 프로그램이 다른 틀로 다시 렌더링)은 Transformer의 강한 변형 조건이고, Melete가 증강 단계 (나)·(다)를 쓰면 미세조정 arm에도 같은 조건을 준다. qa(학습용 Qa bank의 질문-답 쌍)는 추가 감독이라 별도 조건 「sup+」이고 헤드라인에 넣지 않는다(data-spec.md 10.1).
- **금지.** 평가 Q bank의 문장이나 평가 문항의 정답을 학습 자료에 쓰는 것. 현대 LLM으로 자료를 만드는 것.
- **world 단위.** world마다 공통 checkpoint에서 따로 학습한다(주). 반복 단위가 world다(data-spec.md 10.1 (가)).
- **문구.** 결과마다 「공통 checkpoint 위의 추가 학습」 태그를 단다. `ft-*-adapt`에는 「같은 노출의 출발점」 태그를 더한다. 전체 사전학습 효율을 말하지 않는다(2026-11-22 기록 §2).

### 4.6 예산 맞춤 규칙

이 절의 결론: 군 사이의 예산은 맞춤 축 둘(전방 등가 FLOPs, 학습되는 파라미터 수)로 맞추고 나머지는 보고만 한다(base-env-compute.md E7-1). 예산이 어긋난 실행을 INVALID로 거르는 검사 축 둘(쓰기 수, 계산량)은 이것과 다른 쌍이다(아래 「같은 쓰기 예산의 절제」). TR-1A의 배포 전 학습 비용과 TR-1B의 추론 중 비용은 한 숫자로 합치지 않는다.

- **맞춤 축 1, 전방 등가 FLOPs.** D를 받아들이는 데 쓴 학습, 추론 중 쓰기, Sleep의 계산을 합친다. 전방 2N_eff, 입력 gradient 2N_eff, 가중치 gradient 2N_eff로 센다. 문헌의 관행(Prabhu 2023: 전방 비용 = 후방의 1/2로 환산해 예산을 맞춘다)과 같은 방향이다.
- **맞춤 축 2, 학습되는 파라미터 수.** D로 바뀌는 파라미터 수다. `ft-lora`의 rank를 이것으로 정한다. `ft-full`은 이 축을 맞추지 않는 상한 대조다.
- **같은 노출 (LD-25).** 적응 arm은 OL-1과 같은 train 세계, 같은 seed당 token, 같은 학습 파라미터 축으로 학습한다. 135M에서 전 층 down-proj rank 6 LoRA는 380,160개로 OL-1(A0 368,640개와 층별 step 크기 30개)과 약 3% 차이다. 360M은 675,840개 대 655,392개다. 허용오차 [τ_B] 안인지 P1-T03이 검사한다.
- **맞추지 않고 보고하는 것.** 본 token 수, 갱신 step 수, 벽시계.
- **같은 쓰기 예산의 절제.** `mel-alwayswrite`는 같은 world에서 `mel-full`이 쓴 총 쓰기 step 수를 모든 조각에 고르게 나눠 쓴다. docs/09의 「예산이 허용하는 만큼」을 이 뜻으로 읽는다. 등급 3의 「같은 계산·쓰기 예산의 항상-갱신 대조」를 채우기 위해서다. `mel-nostore`, `mel-nostore-cap`, `mel-untrained`, `mel-lexroute`는 같은 쓰기 규칙을 쓰고 쓰기 수의 차이를 허용오차 [τ_B] 안에서 검사한다. `mel-revalloc`, `mel-randalloc`은 평균 FLOPs를 [τ_C] 안에서 맞춘다(LD-24). 벗어난 run은 INVALID다. 쓰기 수(허용오차 [τ_B])와 계산량(FLOPs, 허용오차 [τ_C])이 검사 축이다. 등급 3을 시도하는 주장(D-79 (b))은 두 검사 축을 함께 검사한다(CP-24).
- **준비 비용.** OL-1의 메타 학습은 HOPE(Sleep) 군과 Melete 군의 준비 비용이고, 적응 arm의 학습은 그 arm의 준비 비용이다. 장부에 따로 적고 생애 비용에 넣는다. 메타 학습을 한쪽에만 더하고 online의 새 정보만 비교한 결과를 전체 정보 효율이라고 부르지 않는다(2026-11-22 기록 §3).

### 4.7 seed와 checkpoint 선택

- **seed.** OL-1과 적응 arm의 seed 수는 봉인 전에 정한다. dev-B에서 seed 사이 분산을 재고 primary 대비의 검정력으로 고른다(최소 3). 조사 기록의 단계 gate(3 seed의 차이 구간이 0을 품으면 5로, base-env-compute.md E7-2)는 봉인 전 dev-B에서만 쓴다. 봉인 뒤에는 결과를 보고 seed를 늘리지 않는다. 초기화 seed와 순서 seed를 따로 기록하고(§7.4) seed별 값을 모두 보고한다.
- **고르는 자료.** 학습률, checkpoint, 임계, 조기 종료는 dev-A로만 고른다. dev-B는 최종 후보의 비교와 세계 수를 정하는 분산에만 쓴다. sealed는 고르기가 끝난 뒤 한 번만 읽는다(base-env-compute.md E7-3).
- **조정의 공정성.** arm마다 같은 dev 조정 횟수 상한을 두고 실제 횟수를 원장에 남긴다(docs/18 §4.2의 규칙과 같다).

### 4.8 쓰기 증강의 방침 (D-83)

이 절의 결론: 조사 기록은 규칙 증강을 권한다. 이 계획은 다르게 간다. 증강 없이 바깥 loop로 학습한 쓰기부터 시험하고, 필요할 때만 한 단계씩 증강을 더한다. 템플릿 지식을 쓰는 증강에서만 기준을 넘으면 그 사실을 결과 문구의 상한으로 적는다. 결정 후보 D-83이다.

- **조사 기록의 보고 (LITERATURE, 본문 일부, mechanisms.md 3).** 문장을 그대로 몇 step 쓰면 질문으로의 일반화가 약하다(SEAL Table 2: +0.8pp). 증강한 뒤에는 크게 오른다(Physics of LM Fig 3의 9.7%에서 96.6%는 증강한 뒤다). 소형 모델이 스스로 만든 증강은 0.6B에서 약하다. 조사 기록은 규칙 증강을 권했다(mechanisms.md 12.2).
- **다르게 가는 이유.** 규칙 증강은 학습자가 세계 생성기의 템플릿 지식을 쓰는 것이다. evaluator의 생성기를 학습자가 빌리면 「쓰기 기제가 정보를 질문으로 옮긴다」는 주장이 약해진다.
- **미리 정한 순서.** (가) 증강 없이 OL-1로 학습한 쓰기. (나) 템플릿 지식이 없는 일반 증강을 더한다(조각 안 문장 순서 섞기, 조각을 이어 붙인 변형). (다) 템플릿 지식을 쓰는 규칙 증강(train split의 틀로 다시 렌더링). SPK-1이 어느 단계에서 기준을 넘는지로 정한다. (다)에서만 넘으면 결과 문구에 「생성기의 템플릿 지식을 쓴 쓰기 증강 아래에서」를 붙인다.
- **SPK-1 등록의 단계와의 관계.** [criteria.md](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/criteria.md) 5.2절의 등록은 증강과 쓰기 방식을 따로 둔다. 「증강 없음」 아래에 학습 없는 쓰기(단계 1)와 OL-1로 학습한 쓰기(단계 2)가 있고, 이 절의 (가)는 그 둘을 합친 것에 해당한다. 그래서 단계 1의 결과만으로 (가)가 실패했다고 읽지 않는다. 이 절의 (나)가 든 「조각을 이어 붙인 변형」은 SPK-1의 등록 밖이다. 등록의 증강 (나)는 조각 안 문장 순서 섞기뿐이고(criteria.md 5.2절), 이어 붙인 변형을 돌리면 「탐색」으로 적는다. 등록에서 증강은 조각당 갱신 횟수를 늘리지 않는다(한 갱신의 기울기가 그 조각의 변형들의 손실 평균의 기울기다).
- **하지 않는 것.** 모델이 스스로 만드는 증강은 P1에서 하지 않는다.
- **장부.** 증강에 든 계산은 투입 구간의 비용으로 적는다. 같은 증강 조건을 TR-1A의 미세조정 arm에도 준다(mechanisms.md 3.5 (f)).

### 4.9 원능력 보존 probe

- **기준 묶음 (mechanisms.md 7.4).** 일반 글의 perplexity와 KL(기반 ‖ 모델, token 평균), 상식 선택형 넷(HellaSwag, ARC, PIQA, OpenBookQA)이다. SmolLM2-135M base 카드의 값은 42.1, 43.9, 68.4, 34.6이다(공개 페이지). 1,000문항의 표준오차가 약 1.6pp이므로 짝지은 비교와 합 3,000문항 이상을 권한다. MMLU(31.5, 우연 25%에 가깝다), TriviaQA(4.1), GSM8K(1.4)는 소형에서 바닥이라 뺀다.
- **대안.** base-env-compute.md E7-4의 묶음(perplexity 2종, HellaSwag·ARC-Challenge·Winogrande 각 500문항, 형식 지시 100개, 세계 무관 질문, 형식 준수)과 data-spec.md 10.2의 묶음(일반 손실, cloze 지식, 문맥 안 사용 능력, world 사이 망각, 사전 편향, 형식)은 대안으로 둔다. TR-1A에서는 미세조정이 깨뜨릴 수 있는 문맥 안 사용 능력과 형식(data-spec.md 10.2의 P-c, P-f)을 더한다.
- **재는 때.** OL-1 뒤(checkpoint 대 기반), Sleep마다, 세션 끝(복사본)이다. 임계 [ε]는 dev에서 정해 봉인한다. 퇴행하면 docs/09 §7에 따라 자동 중단한다.

### 4.10 같은 노출을 받은 Transformer arm (새 arm 제안)

이 절의 결론: 학습한 군은 바깥 loop 학습(OL-1)에서 같은 생성기의 train 세계로 질문-답 감독을 받는다. Transformer 군에도 같은 노출을 주려고 적응 arm 둘을 둔다(LD-25). L2의 Transformer 쪽 주 비교는 이 arm이고, 학습하지 않은 arm은 「그대로」의 참고다.

| 항목 | `ctx-full-adapt` | `rag-adapt` | 근거 |
|---|---|---|---|
| 추론 때 정보 D의 자리 | `ctx-full`과 같다(D 전체를 context에, W 안에서) | `rag`와 같다(검색한 조각을 context에) | P0 정의(docs/18 §4) |
| 학습하는 것 | 기반 전 층 FFN down-proj의 rank 6 LoRA(α = 2r) | 같음 | 학습 파라미터 축을 OL-1에 맞춘다(§4.6) |
| 학습 자료 | OL-1과 같은 train 세계, context, 조각, 질문(Qa bank). 그 조각을 같은 world의 다른 조각 사이에 끼워 W 안의 context로 넣는다 | 같은 자료를 그 arm의 검색으로 고른 조각과 함께 넣는다 | §4.2, §5.3 |
| 손실 | `mean_q CE(답) + β × KL(기반 ‖ 모델 ; 무관한 글)` | 같음 | OL-1의 손실과 같은 꼴 |
| 예산 | seed당 OL-1과 같은 token(0.5억 / 1.5억 / 5억), seed 수는 OL-1과 같다 | 같음 | LD-25 |
| optimizer | AdamW, lr은 dev-A에서 격자 {1e-4, 3e-4, 1e-3}(근거 없는 제안) | 같음 | 이 문서 |
| 조기 종료와 checkpoint | OL-1과 같은 규칙. dev-A로만 고른다 | 같음 | §4.7 |
| 바닥 | (i) D 없이 묻기 (ii) 짝지은 다른 세계의 D로 묻기 | 같음 | LD-23, MP-L2-10 |

- **주 비교의 고정.** 두 arm 가운데 dev-B에서 강한 쪽을 「같은 노출을 받은 가장 강한 Transformer arm」으로 봉인한다(MP-L2-2, MP-L2-3).
- **TR-1A의 출발점.** `ft-*-adapt`는 기반에 그 seed의 `ctx-full-adapt` adapter를 합친 가중치에서 시작한다(§4.5).
- **같게 맞추는 것과 아닌 것.** 같게 맞추는 것은 학습 자료, token, 학습 파라미터 수다. 정보 D를 받아들이는 방식(context, 검색)은 Transformer 방식 그대로이고 test-time 쓰기, store, Sleep은 없다. 같은 token이면 context가 긴 만큼 본 질문 수는 OL-1보다 적다. 질문 수는 장부에 따로 적는다.
- **상한.** 적응 arm이 OL-1보다 더 잘 또는 덜 맞춰졌을 수 있다. 두 학습에 같은 dev 조정 횟수 상한을 두고 원장에 남긴다(§4.7).

## 5. data

이 절의 결론: P1은 P0의 시험 재료(같은 생성기의 지어낸 템플릿 세계)를 그대로 쓴다. P1이 더하는 것은 바깥 loop와 적응 arm의 학습 에피소드, 이웃 context 쌍, 같은·다른 표면 질문 쌍, 이름 단서를 지운 칸, 짝지은 world, 형성 대본, 진단용 cue span 표지, SPK-1의 dev 세계 반복에 쓰는 묶음과 짝 관계다. context 단위 정답 표지와 고유명 점검 자료는 P0의 생성기(P0-T26)가 준다(§5.5). train, dev-A, dev-B, sealed는 seed, 이름 어휘, 문장 틀, 규칙표 모양까지 나눈다. 세계 수의 확정값은 pilot 분산으로 정하는 [자리표시]다.

### 5.1 P0 재료의 재사용

P0의 시험 재료는 [data-spec.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/data-spec.md)의 명세이고 P0 상세 계획([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md))이 소유한다. 예시는 [data-examples.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/data-examples.md)에 있다. P1이 그대로 쓰는 것은 다음과 같다.

- 한 생성기가 지어낸 세계를 관측 조각 열과 문서의 두 렌더링으로 만든다. 문장은 템플릿으로만 만든다(data-spec.md 3.1, 4).
- 구조 family F1(역할-결과 규칙표)과 F2(보고선 상속), held-out 낯선 구조 F3(순서)다(data-spec.md 3.2 ~ 3.3, 7.2).
- 과제 넷(recall, combine, revise, transfer)과 되묻기 문항 unknown(u1-far, u1-near, u2, u3, u4)이다(data-spec.md 5).
- 선택지 없는 생성과 결정론 매칭이 헤드라인이다. 보류 범주(hold_clean, hold_askback, hold_estimate)를 오답과 섞지 않는다(data-spec.md 5.1, 5.6. D-65 (b)).
- 천장 gate로 기반마다 헤드라인 칸을 정한다(data-spec.md 5.7).
- 분량 칸은 같은 세계의 앞부분을 자른다(in 0.25W, near 0.85W, over2 2W). 이 세 칸이 P1의 기본 계획이다. over4(4W)는 조사 기록의 규모 「기준」에 든 칸이고 P1에서는 선택 칸으로 둔다(§5.9). W는 8,192로 고정한다(data-spec.md 5.8, 12.1).
- 생성기의 정답 표지(동화·조절·형성, 규칙표 단위)는 evaluator만 갖는다(data-spec.md 6.2, 6.5). P1의 판정 채점은 이것과 따로 context 단위 표지를 쓴다(§5.4).
- 구조 family F2의 규칙(RULE-INHERIT)은 모든 세계에서 같다(data-spec.md 3.3). 값 어휘(role 6, outcome 12, badge 10)는 분할 사이에 공유된다(data-spec.md 7.1). 그래서 train 세계로 학습한 쪽(학습한 군과 적응 arm)은 정보 D 없이도 family 수준의 지식으로 일부 문항을 맞힐 수 있다. 이 몫은 바닥 조건(LD-23, MP-L2-10)으로 재고 이득에서 뺀다(RSK-14).

### 5.2 학습용, 개발, 봉인 세계의 분리

| 나누는 것 | train(OL-1) | dev-A | dev-B | sealed | 규칙 |
|---|---|---|---|---|---|
| world seed | 서로소 범위 | 서로소 범위 | 서로소 범위 | manifest hash에서 파생 | 같은 seed는 한 split에만(data-spec.md 7.1, 9.6) |
| 이름 어휘 | 집합 A | 집합 B | 집합 B | 집합 C | 세 집합은 서로소 |
| D 문장 틀 bank | A | B | B | C | 문장 틀이 다르다 |
| Q 문장 틀 bank | Qa | Qb | Qb | Qc | D bank와도 다르다 |
| 규칙표와 그래프 모양의 canonical hash | 목록 | 목록 | 목록 | 목록 | split 사이의 겹침 금지 |
| 구조 family | F1, F2 | F1, F2, F3 | F1, F2, F3 | F1, F2, F3(u4) | F3은 train에 절대 넣지 않는다 |
| 쓰임 | OL-1과 적응 arm의 에피소드, 일반 증강의 학습 | 임계 보정, lr·checkpoint 선택, 천장 gate, 바닥 점검 | 최종 후보 비교, 세계 수와 seed 수를 정하는 분산, 「같은 노출을 받은 가장 강한 Transformer arm」의 고정 | 한 번만 읽는다 | base-env-compute.md E7-3 |

- dev를 둘로 나누는 이유: 같은 dev 세계를 반복해 고르면 dev에 과적합한다(base-env-compute.md E7-3).
- 누수 점검 열두 항목(data-spec.md 7.3)은 dev에서 먼저 돌리고 결과를 manifest에 넣는다. 정보 D 없이 묻는 누수 점검은 기반뿐 아니라 학습된 checkpoint(OL-1, 적응 arm)로도 잰다(MP-L2-10).
- 일반 글(보존 KL과 probe)은 생성기가 아니라 공개 말뭉치의 보류 구간에서 고른다. perplexity를 재는 일반 글의 출처는 감독 세션이 정했다(2026-12-23): Standard Ebooks 판 두 권, Jane Austen 『Pride and Prejudice』(저장소 `standardebooks/jane-austen_pride-and-prejudice`, commit `91ffbebc833e7e4d06730afbb81a6024dc92e7cc`)와 Charles Darwin 『The Origin of Species』(저장소 `standardebooks/charles-darwin_the-origin-of-species`, commit `89ee3f1a6fb4eaa9c67fc80444ec69d12e0b4716`)다. 원문은 저자 사후 100년이 넘었고 판본의 기여분은 CC0다(두 저장소의 `LICENSE.md`). 책마다 16구간, 합 32구간이고 구간마다 앞 256 token을 쓴다. 공개 저장소의 고정 commit에서 받고 비용이 없다. 고르는 규칙, 만든 파일과 그 sha256, 만드는 스크립트는 `experiments/p1/spk1/general_text/`에 있다(규칙 문서는 그 폴더의 `RULES.md`).

### 5.3 에피소드와 세션의 형식

- **OL-1 에피소드.** 필드: train world id, context id, 조각 목록(piece id, 본문), 창의 종류(`window`: `run`, `revision`), 증강 변형(D-83의 단계에 따라), 질문 목록(문항 id, 표면 id, 과제 유형, 정답, 근거 조각 id), 무관한 글 id, (선택) 이웃 context 문항. 적응 arm의 에피소드는 같은 world·context·조각·질문을 그 arm의 방식(context에 넣기, 검색)으로 렌더링한다(§4.10).
- **TR-1B 세션.** data-spec.md 6.1의 인터페이스(begin_world, feed(session), end_feed, ask, fork_probe)를 쓴다. HOPE(Sleep) 군과 Melete 군은 조각을 하나씩 online으로 소비한다. 과제는 end_feed 뒤에만 열린다. 과제 때 D는 context에 없다(LD-4).
- **snapshot.** 전체 시간선을 가장 큰 칸까지 한 번 읽고, 칸 경계마다 state를 복사해 Sleep(해당 arm)과 그 칸의 과제를 돈다(data-spec.md 8.3, 12.3). 인과적 처리이므로 snapshot의 결과는 그 칸의 D만 읽은 결과와 같다.
- **UJ1 대본 세션.** context 둘 셋과 A → B → A 재방문, store에 없는 context(⑨), evaluator가 미리 쓴 사용자 답(가정(D-60 추천안 (a)))을 담는다. 답 문장은 oracle을 드러내지 않는다.
- **복사본 질문.** 유지(근거가 g 세션 이상 오래된 문항, g = 1, 2, 4, 8)와 간섭(조절 사건 전후)은 fork_probe로 잰다(data-spec.md 8.3 (나), 8.4).

### 5.4 정답 표지와 판정 채점

이 절의 결론: 정답 표지는 두 단위다(LD-21). P1의 판정 채점과 임계 보정은 context 단위 표지만 쓴다. 생성기의 규칙표 단위(schema 단위) 표지는 L3와 뒤 phase의 평가에만 쓴다.

- **context 단위 표지(P1의 기준).** 조각마다 생성기가 계산하고 evaluator만 갖는다. 새 context의 첫 조각은 형성이다. 그 밖의 조각은 그 context의 앞 조각들(과 그 context 안에서 드러난 규칙)로 이미 정해지는 정보뿐이면 동화, 아니면 조절이다. 형성 표지는 learner의 버퍼 크기(m)와 무관한 data 쪽 성질이다. 새 context의 둘째부터 m째 조각은 learner의 버퍼에 따라 맞는 경우가 달라지므로 임계 보정에서 빼고 따로 보고한다. 문서 렌더링에서는 문단마다 같은 규칙으로 계산한다(LD-19).
- **schema 단위 표지(L3와 뒤 phase).** data-spec.md 6.2의 규칙이다. 규칙표가 이전 context와 같거나(F1의 iso) 규칙이 이미 드러났으면(F2) 새 context도 조절이다. 문장마다 계산하고 조각의 표지는 가장 높은 것(형성 > 조절 > 동화 > 없음)이다. form_window는 3이고 2와 4의 민감도를 보고한다(data-spec.md 6.2). v0의 store는 구조가 같은 context를 한 항목으로 묶지 않으므로 이 표지로 v0의 판정을 채점하지 않는다. MP-L3-6과 뒤 phase의 평가에 쓴다.
- **판정 채점.** 규칙 판정 대 context 단위 표지의 혼동 행렬을 이웃 층, 단서가 어려운 칸, 나머지로 나눠 낸다. macro-F1, 신호별(f, G, z) AUROC, context 전환과 복귀의 검출 재현율과 정밀도(정답 경계와 조각 하나 이내)를 낸다(data-spec.md 6.3). 형성 표지와의 일치율은 기술 지표이고 L1의 근거로 세지 않는다. 버퍼 크기 m과 표지 창의 민감도를 dev에서 함께 보고한다.
- **표지만으로 읽히는지.** 「처음 나오는 장소 이름이면 형성」 같은 글자만의 규칙(new-name-rule)으로 표지를 맞힌 정확도를 함께 낸다. 0.8 이상이면 별칭 칸(data-spec.md 4.3)과 단서가 어려운 칸(§5.5)을 따로 본다(data-spec.md 6.5). 같은 일을 learner 쪽에서 하는 arm이 `mel-lexroute`다(LD-22).
- **주의.** 표지는 평가자의 정의이고 학습자의 내부 판정의 정답이라고 말할 수 없다(data-spec.md 6.2).
- **답의 채점.** 생성 모드와 결정론 매칭, 보류 범주(data-spec.md 5.1, 5.6), D-65 (b)를 따른다.

### 5.5 이 계획이 더하는 시험 재료 (PROPOSAL)

이 절의 결론: data-spec.md에는 이웃 context 쌍, 같은·다른 표면 질문 쌍, 이름 단서를 모두 지운 칸, context 단위 정답 표지가 없다(mechanisms.md 12.2가 요청한 항목과 2026-12-03 검토의 지적). 판정 신호의 시험, 찾기와 문자열 일치의 구별, 쓰기 일반화의 시험에 필요하므로 여기서 정의한다. 이 가운데 context 단위 정답 표지와 이름 목록은 P0의 생성기가 계산해 주고(docs/22 C1) 나머지는 P1-T28이 만든다. 무엇이 언제까지 필요한지는 이 절 끝의 「P1-T28의 몫」에 나눠 적었다. P0의 생성기(P0-T26)는 P1-T28이 더할 수 있게 렌더링과 표지를 모듈로 나눠 둔다([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §3.9). P0의 생성기에 미리 반영하면 P1-T28이 줄어든다.

| 재료 | 정의 | 누가 보나 | 쓰는 곳 |
|---|---|---|---|
| 단서가 어려운 칸 | F1 세계에서 context의 첫 조각이 아닌 조각의 [자리표시: 0.2]를 골라 이름 단서를 지운다. 머리글에서 장소 이름을 빼고(「[Day n]」만 남김), 사람은 role 낱말(직책)로 부르고, 사물 이름은 일반 명사로 바꾼다. 관계와 결과만 남는다. 모델 역할의 확장(P1-T28)이 식별 가능성을 audit한다: 지운 뒤에 남은 (role, verb) 칸이 앞의 조각에서 이미 드러났고, 그 결과가 맞는 context가 정확히 하나인가. 규칙표가 같은 context가 앞에 더 있으면 고르지 않는다. 식별할 수 없는 조각은 고르지 않는다. 지운 세계는 바탕 세계와 다른 폴더에 두고 바탕의 hash를 함께 적는다. 연속 조각(바로 앞과 같은 context)과 복귀 조각(앞서 떠난 context로 돌아옴)을 stream의 자연 비율로 고른다. 문항은 정식 이름을 쓴다 | 조각은 learner가 본다. 「단서가 어려움」 표지와 audit 결과는 evaluator만 | MP-L1-4의 주 칸, MP-L2-7의 층, SPK-2 |
| context 단위 정답 표지 | §5.4의 규칙 | evaluator만 | 판정 채점과 임계 보정(LD-21) |
| 고유명 점검 자료 | dev 조각마다 생성기가 아는 이름(장소, 사람, 사물)의 목록 | evaluator만 | learner 쪽 추출기의 재현율과 정밀도를 dev에서 보고한다(`mel-lexroute`가 약한 대조가 아닌지 확인) |
| 이웃 context 쌍(구조 이웃) | 두 종류를 이름을 달리해 담는다. `structure`는 같은 구조(F1에서 같은 role과 verb 집합)이고 결과 규칙이 다른 두 context다. `structure-shared-cell`은 같은 (role, verb) 칸을 함께 갖고 그 가운데 결과가 다른 칸이 있는 두 context다. 쓰는 곳의 기본은 뒤의 것이다(앞의 것은 대부분의 세계에서 한 쌍도 나오지 않는다) | evaluator | 판정의 이웃 층(MP-L2-7), 틀린 항목 끼우기의 이웃 항목(MP-L1-1), 간섭 쌍(§5.6) |
| 이웃 context 쌍(개체 이웃) | 같은 규칙표(iso context)이고 개체가 다른 두 context | evaluator | 같은 규칙표를 다시 쓰는 경우. context 단위 표지로는 새 context의 첫 조각이 형성이고 schema 단위 표지로는 조절이다(data-spec.md 6.2). 두 표지의 차이, MP-L3-6, MP-L3-2 |
| 같은·다른 표면 질문 쌍 | 같은 근거와 같은 정답에 대해 (i) 조각의 문장 틀과 같은 틀의 질문 (ii) 다른 Q 틀의 질문 (iii) 구조 추론이 필요한 질문 | learner는 질문만 본다. 쌍 표지는 evaluator | 쓰기 일반화의 세 층(SPK-1, MP-L2-6). (i)은 의도적으로 문장 틀이 겹치므로 진단 부분집합으로만 쓰고 헤드라인과 틀 누수 점검(data-spec.md 7.3)에서 뺀다 |
| 짝지은 world | 같은 split, 같은 family의 world 둘을 짝짓는 목록 | evaluator | 바닥 (ii)(LD-23, MP-L2-10) |
| 형성 대본 | ⑨용으로 store에 없는 context의 조각과 미리 쓴 사용자 답(아니라는 말과 장소 이름. 새 곳이라고 말하지 않는다). 새 context 둘의 조각이 섞여 들어오는 대본을 포함한다 | evaluator가 쓴다 | MP-L1-7, UJ1 ⑨(D-60), LD-18의 시험 |
| OL-1과 적응 arm의 에피소드 | §5.3의 형식으로 train split에서 만든다 | 학습 프로세스 | §4.2, §4.10 |
| cue span 표지(진단) | 조각 안에서 context를 가리키는 글자 구간(장소 이름, 별칭, 사람 이름의 첫 등장)의 시작과 끝 offset(글자 단위. 끝은 그다음 글자의 자리다) | evaluator만. dev의 진단 조건에서만 learner에 준다(상한 측정). runtime 경로와 SPK-2의 전환안에는 쓰지 않는다(LD-22) | SPK-2의 진단 조건, 판정 분석의 층화 |

- **별칭 칸과의 관계.** data-spec.md 4.3의 cue-hard 칸(별칭 비율 0.3)은 장소 이름만 별칭으로 바꾸고 사람 이름을 남긴다. 그래서 문자열 라우터가 사람 이름으로 풀 수 있어 위의 칸을 대신하지 못한다. 별칭 칸은 「단서가 중간인 칸」으로 형식 E에서만 보고한다.
- **F1만 쓰는 이유.** F2의 관계(보고선, badge)는 사람 이름 없이 문장이 성립하지 않는다.
- **비율과 검정력.** [자리표시: 0.2]는 출발값이다. dev에서 식별 audit을 통과한 조각 수로 MP-L1-4의 검정력을 계산해 봉인 전에 정한다(RSK-17).

**P1-T28의 몫 (PROPOSAL).** P1a의 몫은 둘이고 나머지는 P1b다. 생성기 dev 세계의 반복(P1-T27의 두 번째 부분)은 확인 실험을 dev 세계에서 되풀이하므로, 그 재료는 반복보다 앞서 있어야 한다. 주는 쪽과 더하는 쪽의 나눔은 [22-p0-p1-contract.md](/home/jimmy/repos/full-continual-learning/docs/22-p0-p1-contract.md) C1과 C6을 따른다.

| 몫 | 무엇 | 언제까지 | 쓰는 곳 |
|---|---|---|---|
| 시험대의 생성기(P0-T26)가 주는 것 | dev 세계와 분할의 정의, 관측 조각과 문서의 렌더링, 기본 질문(과제 넷과 되묻기 문항)과 근거 조각 목록, 조각마다의 `schema_case`, `context_case`(context 단위 정답 표지), `proper_nouns`(고유명 점검 자료), `cue_hard`(기본값 false), 학습용 세계의 재료. 모델 역할은 P1-T06에서 이것을 받아 잇는다 | P1-T06 앞 | 모든 확인 실험의 dev 세계 반복, P1-T07 |
| P1-T28의 dev 반복용 몫(P1a) | 같은·다른 표면 질문 쌍(세 층), 이웃 context 쌍(구조 이웃과 개체 이웃), 단서가 어려운 칸의 렌더링과 식별 audit(`cue_hard=true`), cue span 표지, SPK-1의 이름 판정에 쓰는 묶음(이름만 다른 질문 n개와 서로 다른 정답)과 짝 관계의 재료. 생성기가 준 `context_case`와 `proper_nouns`가 이름을 지운 조각에서도 맞는지의 확인을 포함한다 | P1-T27의 dev 세계 반복 앞 | SPK-1(질문 쌍, 묶음과 짝 관계), SPK-2(이웃 쌍, 단서가 어려운 칸, cue span의 진단 조건), SPK-3(틀린 가지가 될 이웃), SPK-5(다른 context 조각과 이웃 표지) |
| P1-T28의 가장 얇은 경로용 몫(P1a) | 형성 대본(섞여 드는 새 context 포함), OL-1 에피소드의 최소(소규모 학습 RUN-3의 몫) | P1-T09(소규모)와 P1-T20 앞 | UJ1 ⑨, RUN-3 |
| P1-T28의 남은 부분(P1b) | 짝지은 world 목록, OL-1 본 학습과 적응 arm의 에피소드 | P1-T09(본 학습)와 P1-T30 앞 | MP-L2-10, RUN-5, RUN-13 |

- **SPK-1의 dev 세계 반복에 쓰는 묶음 (PROPOSAL).** SPK-1의 등록한 판정([criteria.md](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/criteria.md) 1절)은 이름만 다른 질문 n개가 서로 다른 정답을 갖는 묶음과, 같은 개체가 같은 어휘의 값 둘을 갖는 짝 관계를 쓴다. 생성기의 관측 조각은 이 모양을 보장하지 않는다([data-spec.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/data-spec.md) 4.1, 4.4, 7.1: 관측 조각 하나에 묶는 문장은 1 ~ 4개이고 값 어휘는 role 6, outcome 12, badge 10이다). 그래서 P1-T28의 dev 반복용 몫이 dev 세계의 조각과 질문에서 묶음을 만든다(조각을 다시 짜거나 묶음이 되는 질문만 고른다). 묶음을 만드는 규칙, 묶음의 크기 n, 이름 없는 바닥 max(acc_base, 1/n), 짝 관계, 표본 수는 dev 반복을 돌리기 전에 `experiments/p1/spk1/dev_repeat.md`에 등록한다(criteria.md 5.3절의 「성공의 상한」). 등록 전에는 SPK-1의 dev 반복을 돌리지 않는다. 묶음을 만들 수 없는 과제 유형의 결과는 ρ와 ρ_내용만 내고 「이름 연결 미확인」을 붙이며 설계 확정의 근거로 쓰지 않는다. 짝 관계(`rival`이 정의되는 쌍 관계)가 없는 과제에서는 R_관계를 정의하지 않는다. 그 칸은 성공으로 세지 않고 「관계 구별 미확인」이라고 적으며 그 과제를 설계 확정에 쓰지 않는다(criteria.md 5.3절). 이 일로 P1-T28의 작업 시간이 늘 수 있다(작업 시간은 바꾸지 않았다. 근거 없는 어림).
- **재료를 더하지 않는 확인 실험.** SPK-4는 일반 글과 공개 선택형 문항, SPK-1의 질문을 쓴다. SPK-7은 SPK-1의 항목과 일반 글을 쓴다. SPK-5의 중복·새 사실·정정 조각은 생성기의 조각을 `context_case`와 근거 목록으로 골라 쓴다.
- **학습한 쓰기(SPK-1의 (ii))의 dev 세계 반복.** 장난감 세계 부분이 장난감 세계의 학습 분할에서 배운 checkpoint를 그대로 쓴다. 그래서 생성기로 만든 OL-1 에피소드는 dev 반복용 몫에 넣지 않았다. 생성기의 train split으로 다시 배운 쓰기를 dev 세계에서 재기로 하면, 가장 얇은 경로용 몫의 OL-1 에피소드를 그 실행보다 먼저 만든다. 기반 선택(P0-T25의 결과와 P1-T04의 기반 확정)이 장난감 세계 부분을 돈 두 후보(SmolLM2-135M-Instruct, SmolLM2-360M-Instruct)가 아닌 기반을 고르면 그 기반의 checkpoint와 장난감 세계 결과가 없다. 그때는 그 기반으로 장난감 세계 부분부터 새 이름의 새 등록으로 하고(PROPOSAL. §6.2의 「SPK-1이 넘길 칸 없이 끝났을 때의 경로」, criteria.md 5.3절) 그 뒤에 dev 세계 반복을 한다. 작업 시간은 바꾸지 않았지만 이 경우에는 시간이 더 든다.
- **추출기.** SPK-2가 재는 learner 쪽 고유명 추출기는 재료가 아니라 코드다. §3.5의 규칙을 P1-T27의 실험 코드로 먼저 쓰고, P1-T20이 runtime에 넣는다.

### 5.6 간섭을 재는 반사실 쌍

- **반사실 stream (data-spec.md 8.4).** 간섭 쌍(A, B)은 B가 A의 표면 lure를 가진 context 쌍이다(F1에서 같은 role과 verb에 다른 결과, F2에서 근접 이름). B 쪽 조각을 같은 크기의 표면이 서로소인 context B′로 바꾼 stream D′를 만든다. `delta_int(A) = acc_A(D) − acc_A(D′)`이고 음수이면 간섭이다. world의 1/4에서만 돌린다.
- **P1의 직접 측정.** B에서 조절이 일어나기 전과 뒤에 복사본으로 A의 문항을 묻는다. 일반 망각이 섞이므로 반사실 쌍과 함께 쓴다.
- **쓰는 곳.** MP-L1-3, MP-L2-4.

### 5.7 TR-1A 자료

- §4.5의 자료 조건(raw 주 조건, reformat, qa = sup+)과 금지를 따른다(data-spec.md 10.1).
- 평가는 같은 문항을 D 없이 묻는 closed-book 생성 모드가 헤드라인이고 선택 모드는 보조다. 열린 책(D를 context에 함께 줌)은 참조로만 낸다.
- 노출량 장부: 외부 고유 경험 N(조각 수, 문장 수, token 수), 본 token 수, epoch, optimizer step, replay 비율, 학습 파라미터 수, 조건 표지, 추가 감독 여부, 계산, 모델 선택 예산(data-spec.md 10.3).

### 5.8 B1·B2 자료

- **B1.** 규칙이 진술된 조건(stated)의 recall과 combine 문항이다. 새 문항이 필요 없다. teaching 대 induction을 가르려면 dev 전용의 두 칸(관측과 stated, 문서와 induced)이 필요하다(data-spec.md 11.1).
- **B2.** F1 단일 family의 짧은 세계다. 이력 context H(관측 12개, role 2개 × verb 3개), 대상 context T(모든 표면이 새것, 같은 규칙 유형), T의 관측 수 n_T ∈ {0, 1, 2, 4}, n_T마다 world당 4문항이다. 조건은 관련 이력, 무관 이력(같은 이름 어휘, 같은 문장 틀, 같은 길이), 이력 없음 셋이다(data-spec.md 11.2). 관측만으로 정답이 정해지지 않는 문항은 「prior 의존」으로 표시해 따로 센다.

### 5.9 규모

| 항목 | 계획값(ESTIMATE. 확정값은 [자리표시]) | 식과 출처 |
|---|---|---|
| dev-A, dev-B 세계 | 각 10 | data-spec.md 12.3의 규모 「기준」의 dev 20을 반씩 |
| sealed 세계 | [자리표시]. 계획 40 / 80 / 160 | pilot 분산으로 정한다(data-spec.md 9.4). 계획용 예는 50 |
| 분량 칸 | in 2,048, near 6,963, over2 16,384 token의 세 칸이 기본 계획이다. over4 32,768은 선택 칸이다. 시간 어림(§10.1)은 세 칸의 값이고 over4를 연 값을 따로 적는다 | W = 8,192(data-spec.md 12.1) |
| 칸별 문항 수(관측 축) | 28, 47, 66(over4 85) | data-spec.md 5.8 |
| 렌더링 | 관측과 문서 둘 | data-spec.md 3.1 |
| world당 투입 token(전체 시간선을 한 번, 렌더링 둘) | 2 × 16,384 = 32,768(over4면 65,536) | data-spec.md 12.3의 snapshot |
| 학습 군 세션 수(sealed) | world × 렌더링 2 × seed 3 × 세션 14종(`mel-full` 세션이 개입과 바닥의 질문을 함께 묻는다, §6.6) | 80 world면 6,720(§10.1) |
| 반사실 stream | world의 1/4 | data-spec.md 8.4 |
| 강제 동화 가지 | revise 사건이 있는 world 전부, 사건부터 가장 큰 칸까지 | MP-L1-6(이 문서) |
| 단서가 어려운 조각 | F1 세계에서 첫 조각이 아닌 조각의 [자리표시: 0.2] | §5.5(이 문서) |
| B2 stream | world당 3개, 각 약 300 token | data-spec.md 11.2 |
| OL-1 에피소드 | 5 × 10^4 ~ 5 × 10^5 | mechanisms.md 9.3 |
| OL-1 token(seed당) | 0.5억 / 1.5억 / 5억 | base-env-compute.md E8 |
| 적응 arm token(seed당, arm마다) | OL-1과 같다 | LD-25 |
| 원능력 상식 선택형 | 넷의 합 3,000문항 이상 | mechanisms.md 7.4 |

## 6. 실험 과정

이 절의 결론: P1은 아홉 단계로 간다. 기제 spike 일곱으로 가장 위험한 가정을 먼저 확인하고, 계약과 뼈대 위에 HOPE(Sleep) 군을 세우고, 가장 얇은 경로로 UJ1을 한 번 끝까지 통과시킨 뒤(중간 점검), 본 학습과 넓히기, dev pilot, 봉인, sealed readout, 종료로 닫는다. L1과 L2는 같은 sealed 세션에서 다른 질문과 probe로 읽는다. 세션을 주장마다 따로 돌리지 않는다.

### 6.1 전체 순서

| 단계 | 하는 일 | 작업 | 끝나는 조건 | 실행 묶음 |
|---|---|---|---|---|
| 0 P0에서 받기 | 기반 확정 자료(P0-T25), 생성기(P0-T26), 뼈대 E2E(P0-T27), 계약(P0-T22 ~ T24), 상태 계약(P0-T31), harness(P0-T33), P1 접점 계약 테스트(P0-T38), 층 S 기준선 | 없음(P0의 작업) | P0 종료 gate의 기록 | 없음 |
| 1 기제 spike | 첫 실측, SPK-1 ~ SPK-7, 기반 확정, 재현 수준 표. 순서: ① 첫 실측(P1-T04의 (ㄱ)) ② 장난감 세계 부분(SPK-1부터. 0단계의 P0-T25를 기다리지 않고 기반 후보 둘로) ③ 기반 확정(P1-T04의 (ㄴ). P0-T25의 결과와 SPK-1 첫 부분의 보고 뒤) ④ 생성기 dev 세계의 반복(2단계의 P1-T06과 P1-T28의 dev 반복용 몫 뒤), SPK-6, 재현 수준 표. 끝에 중간 보고 | P1-T04(첫 실측, 기반 확정), P1-T27, P1-T05, P1-T17 | spike마다 성공·반증·전환의 기록(§6.2) | RUN-1, RUN-2 |
| 2 계약과 시험 재료 | 용어·시계, 평가 계약, 장부·대조군, 정보 원천, 시험 재료 보강의 P1a 몫 둘(§5.5) | P1-T01 ~ T03, P1-T06, P1-T28(dev 반복용 몫, 가장 얇은 경로용 몫) | 계약 테스트와 생성기 결정론 재생 | 없음 |
| 3 뼈대와 HOPE(Sleep) 군 | 뼈대에 군 자리, HOPE(Sleep) runtime, Sleep v0, 상태 계약 확장의 빠른 상태 몫 | P1-T07, P1-T08, P1-T18, P1-T10의 빠른 상태 몫(T08 뒤) | `--group hope`가 UJ1의 ①·②·⑩·⑪을 돈다 | 없음 |
| 4 중간 점검(가장 얇은 경로) | OL-1 소규모(seed 1), store·switch·system 1/2 v0의 최소형, `mel-full`, 같은 기반 TR-1B 비교, source 삭제의 최소형, `fcl diff`, 네 arm의 dev 표와 L0 보고, 상태 계약 확장의 store 몫으로 UJ1 ① ~ ⑬을 한 번. 그 앞에 실제 모듈을 붙인 재측정 | P1-T19, P1-T20, P1-T21(장부만), P1-T22(`mel-full`만), P1-T10의 store 몫(T19 뒤), P1-T09(소규모), P1-T23(dev, in·near), P1-T11 ~ T13(최소형), P1-T04의 재측정(ㄷ), P1-T29 | §8.3의 통과 조건(P1a의 종료 gate) | RUN-3, RUN-4 |
| 5 본 학습 | 시험 재료의 남은 부분(에피소드 생성 포함), system 1/2의 남은 부분(배정 대조의 계산 맞춤, 선택 loop 창), OL-1(seed 수는 §4.7), OL-3(선택), 같은 노출의 적응 arm 학습 | P1-T28(남은 부분), P1-T21(남은 부분), P1-T09(본 학습), P1-T30 | checkpoint와 adapter, 원능력 probe와 학습된 checkpoint의 누수 점검 기록 | RUN-5, RUN-13 |
| 6 넓히기와 dev pilot | 모든 절제와 새 arm, 관찰과 인과 개입의 전부, harness와 증명 표, source 삭제의 나머지, TR-1B 연결, TR-1A, B1·B2 | P1-T22(전부), P1-T11·T13(남은 부분), P1-T23(전부), P1-T12(남은 부분), P1-T24, P1-T25, dev pilot | dev-A·dev-B의 모든 EXP가 돌고 보고서가 나온다 | RUN-6, RUN-7 |
| 7 사전 명세와 봉인 | manifest, 독립 검토(D-79 (b)), 사용자 승인, hash 봉인 | P1-T14 | 봉인 시각이 sealed cohort 생성보다 앞선다 | 없음 |
| 8 sealed readout | L1과 L2를 한 번 읽는다 | P1-T15 | manifest의 모든 주장이 상태와 함께 보고된다 | RUN-8 ~ RUN-11, RUN-14, RUN-15 |
| 9 종료 | 종료 gate 다섯 항목, self-feedback | P1-T16 | §8.4 | RUN-12 |

0 ~ 4단계가 P1a(MVP 구간)이고 5 ~ 9단계가 P1b(증명 구간)다. 이 구분은 D-77 (c)의 추천안(PROPOSAL)이다(§8.3). 1단계와 2단계는 겹친다: 2단계의 계약(P1-T01 ~ T03), P1-T06, P1-T28의 dev 반복용 몫은 1단계의 ④보다 먼저 끝난다. 작업 단위의 순서는 §9.2가 정한다.

### 6.2 spike 표

이 절의 결론: 하루짜리 다섯(SPK-1 ~ SPK-5)은 조사 기록에 절차와 성공·반증·전환이 있다(mechanisms.md 10.2). 합쳐 약 20시간은 2026-12-03 어림(노트북 기준)이다. 나머지 둘(SPK-6 HOPE 구성요소, SPK-7 증류 공고화)은 조사 기록에 재료만 있고 성공 기준이 없다. 검토 반영 때 SPK-1에 OL-1 2차 미분의 실측, SPK-2에 문자열 라우팅 대조, SPK-3에 총 용량 대조를 더했다(이 문서의 제안). 이 둘의 절차와 판정 형식은 이 문서의 근거 없는 제안이다(MD-1203-16). 모든 임계값은 [자리표시]이고, 조사 기록이 낸 값은 출발점으로만 괄호에 적었다(근거 없는 제안). spike는 장난감 세계에서 먼저 돌고, 같은 절차를 생성기의 dev 세계에서 되풀이한다. 장난감 세계 부분은 P1-T04의 첫 실측 뒤에 시작하고 기반 확정을 기다리지 않는다. dev 세계 반복은 기반 확정과 P1-T28의 dev 반복용 몫(§5.5) 뒤다(§9.2). 표의 「시간」 칸은 2026-12-03 어림(노트북 기준)이고 새 값은 첫 실측(P1a-N2) 뒤 다시 낸다.

| spike | 위험한 가정 | 절차 | 장치 | 시간 | 성공의 형식 | 반증의 형식 | 반증됐을 때의 전환 |
|---|---|---|---|---|---|---|---|
| SPK-1 쓰기 일반화 | RSK-1: 몇 step의 쓰기가 표면이 다른 질문으로 이어진다 | 기반 후보(135M, 360M)에 down-proj 전 층 가지 r ∈ {4, 8, 16}과 위치 변형(매 5층 r = 16, 7행렬 r = 8)을 붙인다. 장난감 세계(nonce 개체 200 × 사실 4종, 조건 A·B 규칙)의 조각을 k ∈ {1, 3, 10} step 쓴다. 증강 (가) 없음 (나) 문장 순서 섞기 (다) 학습용 틀 변형. 쓰기 (i) 학습 없음 (ii) OL-1 소규모(1차와 2차 미분. 2차 미분의 메모리와 처리량을 실측한다. 본 학습 RUN-5의 전제다). 질문은 같은 표면, 다른 표면, 2-hop 결합, 정정. 비교는 `base`, `ctx-full`. 덧붙여 활성 지지 집합에 한정한 갱신을 같은 bytes로 비교 | GPU 인스턴스 | 약 6시간 + OL-1 소규모와 gradient 비교, 메모리·처리량 실측 약 3 ~ 6시간 | 다른 표면 질문에서 `ρ = (acc_쓰기 − acc_base) / (acc_ctxfull − acc_base)` ≥ [자리표시: 0.5]이고 일반 글 perplexity 변화 ≤ [자리표시: +1%]. 넘은 증강 단계를 기록. 판정에 쓰는 정확한 규칙은 [criteria.md](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/criteria.md)에 등록했다(표 아래 「SPK-1의 사전 등록」) | 모든 단계에서 k ≤ 10이고 ρ < [자리표시: 0.25] | (가)에서 넘으면 증강 없음. (나)·(다)에서만 넘으면 그 단계와 문구 상한(D-83). 모두 반증이면 360M, 대안(활성 희소 갱신, KV prefix), 기반 상향(1.7B, 비용의 문제)의 순서로 사용자 결정. 증강 없이도 같으면 세계가 쉬우므로 어려운 세계로 재시험(등록에서는 진단 실행으로 둔다. criteria.md 6절). 쓰기 3 step이 조각 forward의 5배를 넘고 닫힌형 쓰기가 이득의 80% 이상이면 닫힌형으로 전환(mechanisms.md 9.5). 주: 앞 조건(3 step이 조각 forward의 5배를 넘는가)에 이 문서의 두 어림이 다르게 답한다. 첫째, 쓰기 step 하나가 forward와 backward이므로 §3.6의 c_w = 2 ~ 3으로는 3 step = 조각 forward의 6 ~ 9배라 참이다. 둘째, §10.1의 시간 매개변수(2026-12-03 어림(노트북 기준), 낮게 / 기준 / 높게: t_l = 10 / 20 / 35ms, t_tok = 1/6000 / 1/3000 / 1/1500초, t_w = 25 / 60 / 150ms)로는 256 token 조각에서 `t_fwd(n) = t_l + n × t_tok`, `3 step ÷ forward = 3 × (t_fwd(256) + t_w) ÷ t_fwd(256)`이다. t_fwd(256) = 52.7 / 105.3 / 205.7ms이므로 4.4 / 4.7 / 5.2배로 5배 근처다(같은 식으로 128 token이면 5.4 / 5.9 / 6.7배). 두 어림은 서로 다르고 둘 다 근거 없는 어림이다. 이 조건이 참인지는 첫 실측(P1a-N2의 쓰기 step 비용)이 정한다 |
| SPK-2 판정 분리도 | RSK-2: 규칙 신호가 이웃 context와 이름 없는 조각을 가른다 | 세계 20(dev-A 열, dev-B 열) × 조각 10(이웃 쌍과 단서가 어려운 조각 포함, §5.5)에서 서명 넷(평균 은닉, 중심화 평균 은닉, 활성 지지 집합의 Jaccard, cue span 위치는 진단 조건)을 비교한다. 손실 검증은 SPK-1이 만든 항목 8개로 한다. 같은 조각에서 learner 쪽 고유명 추출기의 문자열 라우팅(`mel-lexroute`의 규칙)과 추출기의 재현율을 함께 잰다. 서명과 임계는 dev-A에서 고르고 dev-B는 되풀이의 확인에만 쓴다 | CPU 서버(forward만) | 약 4시간 | 이웃 쌍 AUROC(손실 검증 포함) ≥ [자리표시: 0.8], 판정 macro-F1 ≥ [자리표시: 0.7], 단서가 어려운 조각에서 맞는 항목을 고른 비율이 문자열 라우팅보다 [자리표시] 이상 높다 | 이웃 쌍 AUROC가 [자리표시: 0.55] 근처이거나, 단서가 어려운 조각에서 문자열 라우팅과 같다 | cosine 임계를 빼고 손실 검증만 쓰거나, learner 쪽 고유명 추출기의 이름 집합을 key에 더한다(LD-22. cue span 표지는 evaluator 전용이라 쓰지 않는다). 그래도 미달이면 판정의 한계를 명시하고 `mel-oracle` 중심으로 보고하며 MP-L1-4의 찾기 주장을 하지 않는다 |
| SPK-3 떼어 저장의 이득 | RSK-3: 분리 저장이 한 변화량에 누적하는 것보다 낫고 항목끼리 섞이지 않는다 | SPK-1의 context별 가지 8개로 (i) 맞는 가지 (ii) 한 가지에 순차 누적 (iii) 틀린 가지 (iv) 합산 K = 2, 4, 8 (v) 변화량의 코사인 행렬 (vi) rank를 가지 8개의 총 파라미터에 맞춘 한 가지에 순차 누적(`mel-nostore-cap`의 축소판)을 잰다 | GPU 인스턴스 또는 CPU 서버 | 약 5시간 | 맞는 가지 − 누적 ≥ [자리표시: 15pp]이고 맞는 가지 − 용량을 맞춘 누적 ≥ [자리표시], 합산의 하락이 재현된다 | 누적이나 용량을 맞춘 누적이 맞는 가지와 같다 | 누적이 분리의 [자리표시: 90%] 이상이면 store 이득을 주장하지 않고 쓰기 압력(context 수를 늘리고 rank를 줄임)을 올려 재시험. 용량을 맞춘 누적만 분리와 같으면 이득을 총 용량의 것으로 적고 떼어 저장의 주장을 하지 않는다. 변화량 코사인 > [자리표시: 0.3]이나 합성 붕괴면 활성 희소 갱신을 시험 |
| SPK-4 loop 무해성 | RSK-4: 학습 없는 감쇠 loop 창이 해롭지 않다 | TFL의 block-mode 감쇠 loop를 기반 후보에 적용한다. 창 크기 {2, 3, 4, 6}, 위치 전체, 반복 2, 감쇠 계수 격자. 일반 글 perplexity, HellaSwag·ARC 부분집합, SPK-1 질문으로 잰다. (탐색, D-84) 학습 없는 층별 조기 출구의 KL과 정답률을 동화 조각에서 잰다 | CPU 서버 또는 GPU 인스턴스(추론만) | 약 3시간 + 탐색 약 1시간 | perplexity 악화 ≤ [자리표시: +1%]인 창이 있다 | 모든 창에서 악화 | loop 창을 형성 경로에서 뺀다. 계산 순서는 검증과 쓰기 step으로만 만든다(§3.6). OL-3를 하지 않는다 |
| SPK-5 더할 정보 신호 | RSK-5: 설명 이득과 잔여 놀람이 동화와 조절을 가르고, 놀람 상한과 형성 응답 틀이 쓸 만하다 | SPK-1의 항목 위에 중복 조각, 새 사실 조각, 정정 조각, 다른 context 조각을 흘려 G·E·z 분포, 동화/조절 AUROC, 놀람 상한 유무의 혼동 행렬, 형성 응답의 이웃 표지 top-1·top-3을 잰다 | CPU 서버 | 약 4시간 | 동화/조절 AUROC ≥ [자리표시: 0.8]이고 놀람 상한이 혼동 행렬을 개선 | AUROC가 [자리표시: 0.5] 근처 | 놀람 상한이 개선하지 못하면 뺀다. AUROC가 낮으면 판정을 정합 신호만으로 단순화한 새 candidate를 두고 MP-L1-4의 해석 상한을 적는다 |
| SPK-6 HOPE 구성요소 | RSK-7: 구성요소가 함수를 보존하고 우리 세계의 회수에 듣는다(근거 없는 제안) | (a) 빠른 가지(B = 0)를 전 층에 붙여 출력 동일을 확인한다. (b) 중간 수준 가지(주기 16·128, rank 32, 6층)와 (c) NMM(0–3층, 게이트 b = −10)을 따로 붙여 함수 보존을 확인한다. 작은 학습(10^7 token)을 한 뒤 D가 context에 없는 회수 질문을 장난감 세계와 dev 세계에서 잰다. 비교: 빠른 가지만, 중간 수준 더함, NMM 더함, 둘 다 | GPU 인스턴스 | 약 6 ~ 10시간(근거 없는 어림) | 함수 보존이 허용오차 안(필수). 더한 구성요소의 회수 정답률이 빠른 가지만보다 [자리표시] 이상 높고 원능력 하락 ≤ [자리표시] | 함수 보존 실패, 또는 회수 차이 ≤ [자리표시] | 함수 보존에 실패한 구성요소는 「없음」(재현 수준 0)으로 두고 보고한다. 회수에 듣지 않으면 기본 구성(D-85 (a))을 유지하고 결과에 「NMM 없음」, 「중간 수준 없음」을 적는다. 빠른 가지 자체가 실패하면 계약 FAIL로 고친다 |
| SPK-7 증류 공고화 | RSK-8: 증류로 공고화가 되고 원능력을 깎지 않는다(근거 없는 제안) | SPK-1의 context별 가지 8개를 teacher로 §3.7의 증류를 한 번 돈다(sleep_ep 2와 5). 대조는 같은 예산의 replay-only와 한 가지를 낮은 계수로 W에 더하는 병합(mechanisms.md 7.2). 공고화율 R_c, 이중 적용 검사, 일반 글 perplexity와 KL을 잰다 | GPU 인스턴스 | 약 4시간(근거 없는 어림) | R_c 구간 하한 > [자리표시], 원능력 하락 ≤ [자리표시], 이중 적용 없음 | R_c가 0에 가깝거나 원능력이 [자리표시] 넘게 하락 | KL 무게와 교차 replay를 늘려 한 번 재시험한다. 그래도 반증이면 Sleep은 한 번 돌리되 「공고화 없음」으로 적고 효과를 주장하지 않는다. Dreaming(D-85 (c))은 P2 이후에 다시 본다. Sleep 한 번은 절삭하지 않는 것이므로 사용자에게 보고한다 |

- **SPK-1의 사전 등록.** 판정에 쓰는 정확한 규칙은 [criteria.md](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/criteria.md)에, 절차는 [README.md](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/README.md)에 실행 전에 등록했다(NOT RUN). 위 행의 [자리표시] 값과 격자는 그대로다. 등록이 정한 것은 다음과 같다.
  - 주 판독은 조각 직후(조각 하나를 빈 가지에 쓴 바로 뒤)의 다른 표면 질문이다. 누적 판독은 보조다.
  - 대조는 셋이다: 쓰기 없음, 문맥에 그대로 넣기, 틀린 조각을 쓴 경우.
  - 이름 없는 바닥은 acc_바닥 = max(acc_base, 0.20)이다(0.20은 이름을 보지 않는 방법이 낼 수 있는 정답률의 상한이고 장난감 세계의 구성에서 나온다). D_이름 = acc_ctx − acc_바닥과 ρ_이름 = (acc_쓰기 − acc_바닥) ÷ D_이름이 이 바닥을 쓴다. 판정은 ρ, ρ_내용, ρ_이름의 최솟값(ρ_판정)으로 한다(criteria.md 1절).
  - 「중간」과 「판정 불가」의 규칙이 있다.
  - 판정에 쓰는 발산은 쓰기 단계의 유한하지 않은 값과 필수 본 판정 생성의 첫 답 자리 logit으로만 정한다(criteria.md 3절). 그 밖의 생성에서만 나온 유한하지 않은 logit은 그 질문 하나만 형식 실패로 센다.
  - 증강은 조각당 갱신 횟수를 늘리지 않고 k는 실제 갱신 횟수다. `ctx`는 모든 단계에서 원문 조각을 받는다(criteria.md 5.2절).
  - 개수에서 나온 통계의 비교는 유리수로 하고 bootstrap 구간은 보간 없는 순서 통계로 정한다(criteria.md의 「셈의 방법」).
  - 단계 1 ~ 4의 필수 칸(합 58칸)을 고정했다.
  - 보정 단계의 관문을 통과한 기반이 있으면 단계 2의 OL-1 칸과 OL-1 소규모의 메모리·처리량 측정은 단계 1의 결과와 상관없이 돌고, rank와 자리의 칸은 단계 1의 예비 성공의 되풀이가 모두 끝난 뒤에 단계 1에 확인된 성공이 없으면 돈다. OL-1의 칸과 측정은 그 되풀이를 기다리지 않는다. 한 기반의 단계 1 칸 셋 모두에서 바닥, 분모, 천장의 조건 가운데 하나 이상이 참이면 그 기반의 뒤 단계 칸은 돌리지 않고 「판정 불가(base·ctx)」로 적는다. OL-1의 측정은 그때도 돈다(criteria.md 5.2절).
  - 성공은 그 단계의 되풀이 세계에서 다시 성공해야 한다.
  - 전체 판정은 전 층 자리의 필수 칸에서의 성공과 자리 변형(매 5층, 7행렬)에서만의 성공을 나눈다. 뒤의 것은 원 가설의 성공으로 적지 않고 설계 D-51의 (i)을 바꾸자는 제안으로 사용자에게 올린다.
  - 판정 불가 뒤의 새 등록은 예비 세계를 먼저 쓰고(모자라는 세계는 새 등록이 world_seed 2020 이상으로 정한다) 앞의 결과와 합치지 않는다.
  - 대안 기제(활성 희소 갱신, KV prefix)와 기반 상향(1.7B급)은 SPK-1의 판정 밖이고 사용자 결정 뒤에 따로 등록한다.
  - 기반은 Instruct 모델이다(SmolLM2-135M-Instruct, SmolLM2-360M-Instruct). 360M은 위 행에서 전환의 한 단계로 적혀 있지만 격자에 처음부터 있으므로 모든 단계에서 135M과 함께 본다.
- **의존.** SPK-2, SPK-3, SPK-5, SPK-7은 SPK-1이 만든 항목을 쓴다. SPK-1, SPK-4, SPK-6은 서로 독립이다. P1-T27(SPK-1 ~ SPK-5, SPK-7)의 장난감 세계 부분은 첫 실측 뒤에 시작하고 기반 확정을 기다리지 않는다(둘 다 P1-T04). 그 가운데 SPK-1 첫 부분의 보고는 기반 확정의 입력이다. 생성기 dev 세계의 반복은 기반 확정 뒤다. dev 세계의 반복이 쓰는 재료는 §5.5의 「P1-T28의 몫」에 있다. SPK-6(P1-T05)은 기반 확정 뒤다(§9.2).
- **SPK-1이 넘길 칸 없이 끝났을 때의 경로 (PROPOSAL).** SPK-1의 등록한 단계가 끝났는데 뒤 실험에 넘길 칸(뒤 실험이 쓰는 기반의, 전 층 자리에서 되풀이까지 성공한 칸)이 없으면 바로 사용자에게 보고한다([criteria.md](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/criteria.md) 5.3절, 6절). 이 경로를 쓰는 경우는 전체 반증, 중간, 판정 불가, 자리 변형에서만 성공, 그리고 전체 판정은 성공이지만 뒤 실험이 쓰는 기반에 넘길 칸이 없는 경우다. 다른 기반의 가지는 넘기지 않는다(criteria.md 6절, toy_world_spec.md 9.2절). 사용자가 P1a를 계속하기로 정하면 아래의 (1) ~ (7)을 따르고, 번호가 없는 두 항목은 계속 여부와 상관없이 따른다. 다만 자리 변형에서만 성공했고 사용자가 설계 D-51의 (i)을 바꾸기로 정해 그 칸의 가지를 넘기는 경우([toy_world_spec.md](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/toy_world_spec.md) 9.2. 그때도 뒤 실험이 쓰는 기반의 칸이어야 한다)는 넘길 가지가 있으므로 여기에 들지 않는다.
  - (1) SPK-2, SPK-3, SPK-5, SPK-7 가운데 SPK-1의 가지에 기대는 부분은 「NOT RUN(SPK-1에 넘길 가지가 없음)」으로 적는다. SPK-1의 가지를 쓰지 않는 부분은 그대로 돈다. SPK-2는 SPK-1의 항목을 손실 검증에만 쓰므로 손실 검증과 그것에 기대는 지표(손실 검증을 넣은 이웃 쌍 AUROC와 판정 macro-F1)가 NOT RUN이고, 서명 비교, 문자열 라우팅, 추출기의 재현율은 돈다. SPK-3, SPK-5, SPK-7은 절차 전체가 SPK-1의 가지를 쓰므로 전부 NOT RUN이다.
  - (2) P1-T27의 완료 판정은 그 NOT RUN과 사유의 기록으로 채운다. D-83의 증강 단계는 「정해지지 않음」으로 적는다.
  - (3) P1-T18은 SPK-7이 NOT RUN임을 적고 Sleep을 기제로만 구현한다(증류가 한 번 돌고 계보와 diff가 남는다). 공고화의 효과를 주장하지 않는다.
  - (4) UJ1 E2E의 쓰기는 runtime의 공통 쓰기 규칙(LD-6)으로 그대로 돈다. SPK-1의 가지를 넘겨받지 않는다. 결과 문구에 쓰기 능력의 성공을 주장하지 않고 SPK-1의 전체 판정을 함께 적는다.
  - (5) L1과 L2는 §2.5의 「spike 반증」 행대로 FAIL이나 NOT RUN으로 보고한다. 전체 판정은 성공인데 뒤 실험이 쓰는 기반에 넘길 칸이 없는 경우에는 「NOT RUN(그 기반에 넘길 가지 없음)」이고 FAIL이 아니며, 보고서에 전체 판정이 다른 기반에서의 성공임을 적는다(criteria.md 6절).
  - (6) SPK-1 자신의 dev 세계 되풀이는 뒤 실험이 쓰는 기반의 확인된 성공 칸에만 한다. 다른 기반의 확인된 성공 칸은 「NOT RUN(넘기는 기반이 아님)」이라고 적는다. 확인된 성공 칸이 없으면 「NOT RUN(되풀이할 칸 없음)」이라고 적는다(criteria.md 5.3절).
  - (7) (PROPOSAL) SPK-1이 OL-1의 메모리·처리량 측정 없이 끝나면(보정 단계의 관문을 통과한 기반이 없어 단계 2를 돌지 못한 경우) P1-T27의 완료 판정이 기다리는 「OL-1 본 학습의 방식(1차·2차)」을 정할 결과가 없다. 그때는 1차 근사로 시작하고 「근거 없는 기본값」이라고 적는다(두 방식이 같을 때 1차 근사를 고르는 규칙(criteria.md 5.2절)과 같은 방향이다). 사용자에게 보고한다.
  - **두 후보가 아닌 기반 (PROPOSAL).** 기반 선택에서 두 후보(135M, 360M)가 아닌 기반이 뽑히면 장난감 세계 부분은 새 이름의 새 등록으로 한다. 세계는 그 등록이 criteria.md 5.3절의 「새 등록의 세계」의 규칙대로 따로 정하고, 판정의 식과 임계는 같으며, 이 등록의 결과와 합치지 않는다.
  - **적히지 않은 끝과 읽기 갈림.** SPK-1이 이 절과 등록에 적히지 않은 상태로 끝나거나 다음에 할 일이 적혀 있지 않으면 기본값으로 이어 가지 않고 멈춰 사용자에게 보고한다(criteria.md의 「적히지 않은 끝」). 판정 실행 뒤에 등록의 문장이 두 가지로 읽히고 두 읽기의 판정이 갈리면 그 칸(전체 판정이면 전체)은 「판정 불가(읽기 갈림)」이다(criteria.md의 「읽기가 갈릴 때」).
- **비용.** 유료 API는 없다. 실제 가중치를 쓰는 실행은 GPU 인스턴스와 CPU 서버에서 하므로 인스턴스 비용이 든다. 금액은 docs/15가 관리하고 승인한 상한 안에서만 쓴다. 가중치는 인스턴스가 공개 저장소의 고정 revision에서 받는다. host에서는 가중치를 쓰는 실행을 하지 않는다. 감독 세션은 이 다운로드를 USER 2026-12-23 승인의 항목 1(P1a 1단계의 착수, §1.1)에 드는 일로 읽었다(감독 세션의 해석, PROPOSAL. 사용자가 다운로드를 따로 말한 것은 아니다). 2026-12-03 어림(노트북 기준)의 전제는 「GPU 임대와 유료 API가 없다. 노트북과 host만 쓴다」였다.
- **조사 기록과의 관계.** 장난감 세계의 결과는 일차 확인이다. 생성기의 세계에서 되풀이한 결과가 설계를 정한다(mechanisms.md 10.2의 한계).

### 6.3 실험표

| 실험 | 질문 | arm | 세계와 칸 | 지표 | 통계와 판정 | 주장 |
|---|---|---|---|---|---|---|
| EXP-1 L0 계약 묶음 | 세 기제와 Sleep이 정의대로 도는가 | 모든 학습 arm | dev-A | §2.2 L0 표의 지표 | 형식 C, 자동 테스트 | MP-L0-1 ~ MP-L0-9 |
| EXP-2 store 내용의 특이성과 제거 | 항목의 내용이 context 특이적이고, 빼면 사라지는가 | mel-full(개입), mel-randdelta, mel-oracle | sealed, 주 칸 near, 부 칸 in·over2 | 개입별 정답률 | 형식 A(한쪽 검정 포함), L1의 Holm | MP-L1-1, MP-L1-2 |
| EXP-3 떼어 저장의 기여 | 재방문과 간섭에서 분리가 기여하고, 그 기여가 총 용량 때문만이 아닌가 | mel-full, mel-nostore, mel-nostore-cap | sealed의 재방문이 있는 world, 반사실 stream은 1/4 | 재방문 정답률, delta_int, 원능력 | 형식 A(두 대조 각각)·B | MP-L1-3 |
| EXP-4 판정의 기여 | 찾기가 이름 문자열 일치를 넘고, 판정이 쓰기를 걸러 이득이 나는가 | mel-full, mel-lexroute, mel-randjudge, mel-noswitch, mel-alwayswrite | sealed. 찾기는 단서가 어려운 칸이 주 칸 | 정답률(단서가 어려운 칸과 나머지), 맞는 항목에 쓰인 비율, 쓰기 수, FLOPs, 원능력 | 형식 A | MP-L1-4, MP-L1-5 |
| EXP-5 조절의 기여와 국소성 | 고친 사실의 교체가 그 조각의 조절에서 오고 다른 사실은 남는가 | mel-full과 강제 동화 가지, mel-randjudge | sealed의 revise 문항. 강제 동화 가지는 revise 사건이 있는 모든 world | 교체율, stale 비율, 다른 사실의 보존 | 형식 A·B | MP-L1-6 |
| EXP-6 형성과 되묻기 | 되묻기 뒤 새 항목으로 답하는가 | mel-full, (선택) mel-noask | sealed의 형성 대본 세션과 unknown 문항 | 새 항목 유무의 정답률, 고른 비율, 되묻기 지표 | 형식 A, E | MP-L1-7, MP-L2-8 |
| EXP-7 계산 배정 | 계산량의 순서(구성 확인)와, 같은 평균 계산에서 판정 기반 배정이 거꾸로·무작위 배정보다 나은가 | mel-full, mel-revalloc, mel-randalloc, mel-fixdepth | dev-A(순서), sealed(배정 대조) | 장부 FLOPs, wall time, 과제 유형별 정답률, 배정과 독립 난이도의 순위 상관 | 형식 C(구성 확인), A, B, E | MP-L0-6, MP-L1-9, MP-L2-11 |
| EXP-8 Sleep의 공고화 | Sleep 뒤 항목 없이 답하는가 | mel-full, mel-nosleep, replay-only, hope, hope-nosleep | sealed, 칸별 snapshot | R_c, 이중 적용, 원능력 | 형식 A·B | MP-L1-8 |
| EXP-9 판정 품질과 학습 레시피 | context 단위 표지에 대한 판정의 혼동 행렬, 바깥 loop의 기여, 쓰기 일반화의 층 | mel-full, mel-oracle, mel-lexroute, mel-untrained | sealed(진단 층) | macro-F1, AUROC, 경계 검출, 층별 정답률 | 형식 E, A(secondary) | MP-L2-6, MP-L2-7 |
| EXP-10 TR-1B 세 군 | 같은 기반에서 세 군이 어떻게 다른가 | mel-full, hope, 같은 노출을 받은 적응 arm(ctx-full-adapt, rag-adapt. 주 비교), 같은 기반의 학습하지 않은 Transformer arm(base, ctx-full, ctx-compact, rag, np0, 되는 경우 agent. 참고), oracle-ctx(진단) | sealed, in·near·over2(over4는 선택 칸) | 과제 유형별 정답률, 다섯 값, 보호 지표, 비용, 정보량(세 지점의 N*, C*) | 형식 A(primary 8 + 보호 2, Holm), D, E | MP-L2-1 ~ MP-L2-4, MP-L2-9, MP-L2-12 |
| EXP-11 TR-1A 얇게 | 배포 전 학습에서 군 사이의 차이 | ft-full-adapt, ft-lora-adapt, ft-replay-adapt(주), ft-full, ft-lora, ft-replay(참고), hope, mel-full | sealed 40(자리표시), in·near·over2 | closed-book 정답률, 간섭 probe, 노출량과 FLOPs | 형식 D, E | MP-L2-5 |
| EXP-12 B1·B2 | 이득의 원인이 schema인가 | hope, mel-full, ctx-full, ctx-full-adapt | dev와 sealed 40의 B2 stream | G_rel-unrel(n_T), teaching 대 induction | 형식 E | MP-L3-1, MP-L3-2 |
| EXP-13 탐색 묶음 | 용량, 정합 임계의 스윕, F3에서의 형성, 구조가 같은 context에서의 추정 | mel-full | dev(MP-L3-6은 sealed의 일부도) | 정답률 대 context 수, 곡선, 형성 비율, 가장 비슷한 항목에 근거한 추정의 적중률 | 형식 E | MP-L3-3 ~ MP-L3-6 |
| EXP-14 바닥과 누수 | 학습한 군과 적응 arm이 정보 D 없이 얼마나 푸는가 | mel-full, hope, ctx-full-adapt, rag-adapt | dev(봉인 전 헤드라인 거르기)와 sealed | 바닥 (i)·(ii)의 정답률, 학습된 checkpoint의 누수 점검 | 형식 E. dev에서 바닥이 높은 칸은 봉인 전에 헤드라인에서 뺀다 | MP-L2-10 |

- **같은 세션에서 읽기.** EXP-2 ~ EXP-10과 EXP-14는 RUN-8의 sealed 세션을 공유한다. 개입(EXP-2), 복사본 질문(EXP-8), 바닥(EXP-14)은 그 세션의 state에 질문을 더하는 것이다. `mel-nosleep`, `replay-only`, `mel-randdelta`도 투입을 따로 돌리지 않는다(Sleep 전 snapshot이나 같은 state에 묻고, `replay-only`는 복사본에서 Sleep 대신 replay만 한다). `hope-nosleep`은 따로 투입한다(감독 세션이 정했다, 2026-12-31. 짝을 이루는 두 run이 서로의 투입에 기대지 않게 한다). 따로 도는 것은 `hope-nosleep`과 다른 `mel-` arm 열둘의 세션, 형성 대본 세션(EXP-6의 일부), 반사실 stream(EXP-3의 일부), 강제 동화 가지(EXP-5), 적응 arm(EXP-10), TR-1A(EXP-11), B2 stream(EXP-12)이다.

### 6.4 arm 표

`hope-`·`mel-` arm의 정의는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §5 P1의 정의표가 소유한다. 아래는 그 표와의 대응과 이 문서의 구현 요지다. 「새 arm 제안」과 「정의 보완 제안」은 2026-12-03에 docs/09의 정의표에 반영됐다(CP-9 ~ CP-11, CP-19). 셋째 칸은 반영 전(2026-12-02판) 정의표와의 대응이다. `oracle-ctx`는 P0 문서의 진단 arm이다. 지금 정의한 arm의 정의와 설정의 칸은 `fcl/model/contracts/arms.py`가 hash로 고정한다(`python -m fcl.model.contracts.arms`).

| arm | 군 | docs/09 정의표와의 대응 | 이 문서의 구현(요지) | 무엇을 가르나 | 쓰는 실험 |
|---|---|---|---|---|---|
| `mel-full` | Melete | 같음 | §3.4 ~ §3.7 전부 | 대상 | 전부 |
| `mel-nostore` | Melete 절제 | 같음(형성 정의를 T03에 명시, CP-15) | 빠른 가지 하나, 판정과 되묻기 있음, 형성 = 되묻기와 같은 state에 n_f step, Sleep 뒤 비움 | 떼어 저장의 기여 | EXP-3 |
| `mel-noswitch` | Melete 절제 | 정의 보완 제안(LD-10, CP-10) | 새 항목은 f < τ_f일 때만 말없이 만든다. 나머지는 조절. 되묻기 없음 | 세 경우 판정의 기여 | EXP-4 |
| `mel-alwayswrite` | Melete 절제 | 같음(예산의 읽기는 §4.6) | 판정은 하되 `mel-full`의 총 쓰기 step을 모든 조각에 고르게 나눠 쓴다 | 동화에서 쓰지 않는 것의 기여 | EXP-4 |
| `mel-fixdepth` | Melete 절제 | 정의 보완 제안(LD-11, CP-11) | 모든 조각에서 후보 셋 검증, loop 창 없음, 쓰기는 판정대로 | 같은 입력에서 고정 계산과의 기술 비교(MP-L2-11) | EXP-7 |
| `mel-nosleep` | Melete 절제 | 같음 | Sleep 없음 | Melete 안에서 Sleep의 기여 | EXP-8 |
| `mel-untrained` | Melete 절제 | 같음 | OL-1과 OL-3 없음. A0는 표준 LoRA 초기화, step 크기는 기본값 | 학습된 쓰는 법의 기여 | EXP-9 |
| `mel-noask` | Melete 절제(선택) | 같음 | 형성에서 되묻지 않고 바로 답하며 새 항목을 곧바로 만든다 | 되묻기의 비용과 이득 | EXP-6 |
| `mel-oracle` | 진단 | 같음 | evaluator가 맞는 항목을 알려 준다. 승패에서 제외 | 판정의 상한 | EXP-2, EXP-9 |
| `hope` | HOPE(Sleep) | 정의 변경 제안(CP-1) | 빠른 가지 하나, 모든 조각에 공통 쓰기 규칙, r = 1, Sleep 뒤 비움 | Melete 세 기제의 기여 | EXP-8, EXP-10 ~ EXP-12 |
| `hope-nosleep` | HOPE(Sleep) | 같음 | `hope`에서 Sleep을 뺀다 | HOPE 안에서 Sleep의 기여 | EXP-8 |
| `base`, `ctx-full`, `ctx-compact`, `rag`, `agent`, `np0`(선택 `np1`, `np2`) | Transformer(TR-1B) | 같음(P0 정의) | 같은 기반에서 P0의 정의대로. 135M에서 `agent`는 「해당 없음」이 기본값 | Transformer 방식의 참고(형식 E). `base`는 등급 3을 시도하는 주장의 「갱신 없음」 참고이기도 하다(§2.4) | EXP-10 |
| `oracle-ctx` | 진단(P0) | P0 문서의 진단 arm | 근거 조각만 준 천장 | 천장 | EXP-10 |
| `ft-full`, `ft-lora`, `ft-replay` | Transformer(TR-1A, 참고) | 같음 | §4.5. 기반에서 시작한다 | 배포 전 학습 비교의 참고 | EXP-11 |
| `mel-randjudge` | Melete 절제(새 arm 제안) | 없음 | 판정을 끄고 경우를 무작위로 배정한다. 경우 비율은 `mel-full`의 dev-B 비율로 봉인한다. 배정된 경우의 행동과 계산을 그대로 따른다 | 판정이 「맞게 배정해서」인지 「같은 비율과 같은 평균 계산을 써서」인지 | EXP-4, EXP-5 |
| `mel-randdelta` | 진단(새 arm 제안) | 없음 | 투입은 `mel-full`과 같다. 과제 때 고른 항목 대신 층별 norm을 맞춘 무작위 low-rank 변화량을 올린다. 승패에서 제외 | 이득이 내용에서 오는지 분포 이동에서 오는지 | EXP-2 |
| `replay-only` | Sleep 대조(새 arm 제안. P1-T18 본문에는 있다) | 정의표에 없음 | Sleep 대신 같은 예산으로 새 expert를 replay 조각의 next-token 손실로만 학습한다 | 증류와 단순 replay | EXP-8 |
| `mel-nostore-cap` | Melete 절제(새 arm 제안) | 없음 | 변화량 하나의 rank를 store의 총 파라미터에 맞춘다(8 × dev-B의 평균 항목 수, 상한 hidden 폭). 나머지는 `mel-nostore`와 같다(§3.2) | 떼어 저장의 기여와 총 용량의 기여 | EXP-3 |
| `mel-lexroute` | Melete 절제(새 arm 제안) | 없음 | learner 쪽 고유명 추출기의 이름 집합으로 항목을 고른다(LD-22). 동화와 조절의 구분, 쓰기, store, Sleep은 `mel-full`과 같다 | 찾기가 이름 문자열 일치를 넘는가 | EXP-4, EXP-9 |
| `mel-revalloc` | Melete 절제(새 arm 제안) | 없음 | `mel-full`의 판정과 쓰기 결정을 따르되 계산을 거꾸로 배정한다: 조절 1 step, 새 항목 k_w step, 남는 계산은 동화 조각의 검증 forward(LD-24) | 경우에 따른 계산 배정이 품질에 기여하는가 | EXP-7 |
| `mel-randalloc` | Melete 절제(새 arm 제안) | 없음 | 같은 판정과 쓰기 결정에서 쓰기 step 수를 경우와 무관하게 `mel-full`의 step 분포에서 뽑는다(LD-24) | 배정이 경우를 따르는 것의 기여 | EXP-7 |
| `ctx-full-adapt`, `rag-adapt` | Transformer(TR-1B, 새 arm 제안) | 없음 | 추론은 `ctx-full`, `rag`와 같고 기반에 같은 노출로 학습한 rank 6 adapter를 붙인다(§4.10) | 같은 노출에서 Transformer 방식 대비(주 비교) | EXP-10, EXP-12, EXP-14 |
| `ft-full-adapt`, `ft-lora-adapt`, `ft-replay-adapt` | Transformer(TR-1A, 새 arm 제안) | 없음 | 기반에 `ctx-full-adapt` adapter를 합친 가중치에서 §4.5의 레시피 | 같은 노출의 출발점에서 배포 전 학습 비교(주 비교) | EXP-11 |

### 6.5 사전 명세와 봉인의 절차

이 절의 결론: 결과를 보기 전에 L0·L1 주장, L2 primary 대비, 판정 형식과 값, 임계, 쓰기 규칙, 세계 수를 manifest에 쓰고 hash로 봉인한다. sealed cohort는 봉인 hash에서만 만들 수 있다. 절차는 data-spec.md 9.6과 docs/09 P1-T14를 따른다.

1. dev-A에서 임계, 학습률, checkpoint, 천장 gate, 누수 점검을 끝낸다.
2. dev-B에서 최종 후보를 비교한다. primary 대비의 world 단위 분산으로 세계 수 n을, seed 사이 분산으로 seed 수(최소 3)를 정한다. 「같은 노출을 받은 가장 강한 Transformer arm」을 고정한다. 천장 gate를 통과하지 못한 칸과 바닥이 높은 칸을 헤드라인에서 뺀다. 절삭(§9.4)을 했으면 그 목록을 적는다.
3. manifest 초안을 쓴다. data-spec.md 9.6의 열한 항목(가설과 대비, 생성기, 분할, 프롬프트와 채점, arm 설정, gate 결과, 통계, 지표 정의, 누수 기록, 분석 코드와 금지 문구, 유효 범위)에 P1의 항목을 더한다: L0·L1 주장 목록과 형식과 값([δ], [δ_hard], [ε], [r_min], [q_route]), 판정 임계(τ_f, τ_G, τ_z, τ_f^q, τ_a, 선택 놀람 상한), 쓰기 규칙의 값(k_w, n_f, m, λ, clip), 상주 용량 K_res, Sleep 예산(sleep_ep, 증류 자료의 비율), OL-1 checkpoint의 id와 hash, 재현 수준 태그, D-79 (b)일 때 등급 3을 시도할 주장 목록, 맞춤 축 둘의 맞춤 규칙과 검사 축 둘의 허용오차(쓰기 수 [τ_B], 계산량 [τ_C]), 되묻기 비율 상한, 쓰기 증강의 단계(D-83), seed 수, 적응 arm의 설정과 adapter hash, 단서가 어려운 칸의 목록, 정보량 판독의 목표 품질 q, 절삭한 항목(§9.4).
4. 구현자와 다른 검토자가 검토하고 기록을 남긴다. D-79 (b)를 고르면 이 기록이 등급 3의 조건이다. 사용자가 승인한다.
5. manifest를 정규 JSON(UTF-8, 키 정렬)으로 직렬화하고 SHA-256을 구해 공개 저장소의 commit에 올린다. commit 시각이 봉인 시각이다.
6. sealed seed를 manifest hash에서 파생한다(`sealed_seed_i = SHA-256(manifest_hash + "sealed" + i)`의 앞 8바이트). sealed cohort는 봉인 뒤에만 만들 수 있다(data-spec.md 9.6).
7. evaluator는 manifest hash가 맞지 않으면 sealed 실행을 거부한다.
8. sealed readout은 한 번이다. 새 주장에는 새 manifest와 새 cohort가 필요하다.

결과를 본 뒤 바꾸면 안 되는 것(primary 대비, 판정 형식과 값, gate 칸의 정의, 문항의 포함과 제외, arm 설정, 프롬프트 틀, 답 추출 규칙, 세계 수와 칸, seed 수, bootstrap 설정, 유지와 간섭의 정의)은 data-spec.md 9.7의 표를 따른다. 고치면 새 gate id를 만들고 이전 것은 FAIL이나 INCONCLUSIVE로 남긴다.

### 6.6 실행 규모

이 절의 결론: 아래 값과 실행 묶음 표, [p1-exec-matrix.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/p1-exec-matrix.tsv)는 2026-12-03 어림(노트북 기준)이다. 2026-12-23의 장비 변경 전에 낸 것이라 「장치」 칸의 노트북 GPU와 host는 지금의 GPU 인스턴스와 CPU 서버로 옮겨 읽고 시간 값은 첫 실측(P1a-N2) 뒤 다시 낸다. 그날의 어림으로 노트북 점유의 기준은 약 254시간이고 그 가운데 sealed 평가(RUN-8 ~ RUN-11, RUN-14, RUN-15)가 약 136시간이다. 검토 반영 전의 판(약 140시간)보다 는 것은 새 arm과 개입의 질문 배수, 같은 노출의 적응 arm, OL-1 2차 미분 처리량의 보정 때문이다(ESTIMATE, NOT RUN).

- **세션 수.** 학습 군 세션 = world × 렌더링 2 × seed 3 × 세션 15종(2026-12-31에 `hope-nosleep`의 세션을 더했다. 이 절의 표와 §5.9, §10.1의 수와 시간은 14종으로 낸 2026-12-03의 어림이고, 첫 실측 뒤 다시 낼 때 15종으로 센다. 세션은 투입을 따로 도는 단위다. §8.4의 종료 gate가 도는 「학습 군 arm 열넷」과는 다른 묶음이다). `hope` 세션은 바닥 둘의 질문을 함께 묻는다(질문 3배. 위의 어림에서는 `hope-nosleep`까지 4배였다). `hope-nosleep`은 제 세션을 돈다. `mel-full` 세션은 `mel-nosleep`, `replay-only`(Sleep 하나 더), `mel-randdelta`, 끼우기 넷, 뺌, Sleep 뒤 올림 강제와 안 올림, 유지 복사본, 바닥 둘의 질문을 함께 묻는다(정규 경로 질문 7배, 강제 올림 질문 7배). 나머지 열둘은 각자 세션을 돈다(`mel-nostore`, `mel-nostore-cap`, `mel-noswitch`, `mel-alwayswrite`, `mel-fixdepth`, `mel-untrained`, `mel-randjudge`, `mel-lexroute`, `mel-revalloc`, `mel-randalloc`, `mel-oracle`, `mel-noask`). 부가 stream(반사실 셋, 강제 동화 가지, 형성 대본)은 따로 센다(RUN-15). 학습하지 않은 Transformer arm은 greedy라 seed 1이고, 적응 arm은 seed마다 adapter가 달라 seed 수만큼 돈다. TR-1A run = world × 칸 3 × 방법 6 × seed 3이고 30 epoch까지 한 번 학습하며 네 번 평가한다.
- **seed의 가정.** seed는 최소값 3으로 셌다. dev-B의 분산이 더 많은 seed를 요구하면 RUN-5, RUN-8, RUN-10, RUN-13 ~ RUN-15가 seed 수에 비례해 는다.
- **token.** 학습 군 세션 하나는 렌더링마다 전체 시간선(over2까지 16,384 token)을 한 번 읽는다. Melete의 투입 계산은 조각당 평균 약 10.5F, `hope`는 6F다(§3.6).
- **시간의 식.** §10.1에 있다.

| 실행 묶음 | 단계 | 실험 | 장치(2026-12-03 판) | 시간 낮게 / 기준 / 높게(h, 2026-12-03 어림) |
|---|---|---|---|---|
| RUN-1 | 1 | SPK-1 ~ SPK-5, SPK-7 | 노트북 GPU, host | 23 / 41 / 78 |
| RUN-2 | 1 | SPK-6 | 노트북 GPU | 4 / 8 / 20 |
| RUN-3 | 4 | OL-1 소규모(seed 1) | 노트북 GPU | 0.4 / 3.7 / 13.9 |
| RUN-4 | 4 | UJ1 가장 얇은 경로 | host, 노트북 GPU | 1.3 / 2.0 / 4.3 |
| RUN-5 | 5 | OL-1 본 학습(seed 3) | 노트북 GPU | 1.3 / 33.5 / 112 |
| RUN-13 | 5 | 적응 Transformer arm 학습(arm 2 × seed 3) | 노트북 GPU | 2.6 / 13.1 / 43.5 |
| RUN-6 | 6 | EXP-1 ~ EXP-14의 dev 판(반복 1회 포함) | 노트북 GPU | 4.2 / 15.9 / 135 |
| RUN-7 | 6 | TR-1A의 dev(lr sweep, 출발점 둘) | 노트북 GPU | 1 / 3 / 12 |
| RUN-8 | 8 | EXP-2 ~ EXP-10, EXP-14의 sealed 학습 군 세션 | 노트북 GPU | 23 / 88 / 758 |
| RUN-15 | 8 | 부가 stream(반사실 stream, 강제 동화 가지, 형성 대본) | 노트북 GPU | 2.1 / 7.4 / 53.7 |
| RUN-9 | 8 | EXP-10의 학습하지 않은 Transformer arm(참고) | 노트북 GPU, host | 2 / 6 / 20 |
| RUN-14 | 8 | EXP-10의 적응 Transformer arm(바닥 포함) | 노트북 GPU | 5.0 / 15.1 / 50.4 |
| RUN-10 | 8 | EXP-11 TR-1A(출발점 둘) | 노트북 GPU | 5.4 / 16.6 / 87.2 |
| RUN-11 | 8 | EXP-12 B1·B2 | 노트북 GPU | 0.7 / 2.5 / 7 |
| RUN-12 | 9 | 종료 gate(UJ1과 UJ0 층 S 회귀) | host | 5.5 / 8.4 / 17.7 |

### 6.7 보고서의 형식

- **증명 판정 표.** 주장마다 번호, 수준, 기제, 결과 상태(PASS, FAIL, INCONCLUSIVE, BLOCKED, NOT RUN), 등급, 범위 태그, 재현 수준 태그, 값과 구간, manifest hash, run id를 적는다.
- **기제별 증명 상태.** store, context switch, system 1/2, Sleep마다 「성립」, 「성립하지 않음」, 「판정 못 함」 가운데 하나와 근거 주장 번호를 적는다. 넷이 모두 성립할 때만 「세 기제와 Sleep의 증명」이라고 쓴다. system 1/2가 「구성 확인만」이면 「store, context switch, Sleep의 증명과 system 1/2의 구성 확인」이라고 쓴다(§2.1).
- **L2 표.** data-spec.md 8.2의 표 8-A ~ 8-D 형식(행 키: 기반, arm, 분량 칸, 렌더링, 범위)을 쓴다. 「불가(한도 초과)」, 「INVALID」, 「N/A(gate 미통과)」는 0으로 쓰지 않는다. 학습한 군과 적응 arm의 이득은 바닥 위의 값(MP-L2-10)을 함께 적는다.
- **비용 장부.** 다섯 값, Melete 쪽 장부(투입 중 계산, Sleep, store 증가, 적재 지연), 준비 비용(OL-1), 실패와 취소를 포함한 실제 계산.
- **문구 검사.** 등급별 허용 문구와 금지 문구(docs/09 §3)와 이 문서 §2.1의 금지 목록을 검사기가 막는다(P1-T12).
- **머리의 요약.** 결과 보고의 머리에 §1.5(원문·원 논문과 다른 점)의 요약과 재현 수준 태그를 둔다.

## 7. 환경 통제

이 절의 결론: 실제 가중치를 쓰는 실행은 클라우드의 GPU 인스턴스(학습, 평가, 쓰기)와 CPU 서버(forward와 gate)에서 하고 host에는 가중치 없는 단위 시험용 CPU PyTorch만 둔다. 노트북을 쓰지 않는 것은 USER 2026-12-08의 지시, host의 CPU PyTorch는 USER 2026-12-23 승인, GPU 인스턴스와 CPU 서버의 일의 배분은 감독 세션 결정(2026-12-23, PROPOSAL)이다. 2026-12-03 판의 「노트북 GPU 12GB와 host CPU에서만」(MD-1203-17)은 2026-12-08의 지시로 바뀌었다. 같은 장치 안에서는 bitwise 재현을 목표로 하고, 장치 사이에서는 판정 일치율로 약속한다. 허용오차는 실제로 잰 잡음 수준 ν보다 작게 약속하지 않는다. 주 지표는 결정적인 값(호출, token, FLOPs)이고, 시간은 같은 장치와 같은 조건에서 통제한 값을 함께 보고한다. 이 절은 [base-env-compute.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/base-env-compute.md) E5, E6, E10을 P1에 맞춰 정리한 것이다.

### 7.1 장비

| 장치 | 확인된 사실 | P1에서의 쓰임 | 결정 |
|---|---|---|---|
| host | 개발용 host. 2026-12-03 확인: CPU 8코어 16스레드, RAM 27GB, GPU 없음(2026-12-02판까지의 「16코어」는 16스레드였다). 그때 PyTorch, transformers, llama.cpp가 없었고 루트 디스크 여유는 약 70GB였다(base-env-compute.md E6-3) | 편집, 문서, 가중치 없는 단위 시험(CPU PyTorch), 세계 생성. 실제 가중치를 돌리지 않는다 | CPU PyTorch만 두는 것: USER 2026-12-23 승인. 그 밖의 일의 배분: 감독 세션 결정(2026-12-23), PROPOSAL |
| CPU 서버 | 클라우드의 CPU 서버. 사양과 forward 속도는 아직 확인하지 않았다 | 실제 가중치의 계약·E2E·회귀 gate, forward만 하는 spike(SPK-2, SPK-5), 종료 gate | 장비: USER 2026-12-08. 일의 배분: 감독 세션 결정(2026-12-23), PROPOSAL |
| GPU 인스턴스 | 클라우드의 GPU 인스턴스. 사양은 첫 실측(P1a-N2)에서 정한다 | OL-1 학습, 학습 군의 평가, TR-1A, 쓰기가 있는 spike | 장비: USER 2026-12-08. 일의 배분: 감독 세션 결정(2026-12-23), PROPOSAL. 비용은 미리 정한 상한 안(USER 2026-12-23 승인). 상한은 D-04(2026-12-03 판에서 클라우드는 1.7B급으로 올릴 때만이었다) |
| 노트북(2026-12-03 판) | RTX 5070 Ti Laptop 12GB(12,227MiB), Windows와 WSL2, torch 2.9.1+cu128, sm_120. **ARCHIVE**(2026-10의 기록) | 쓰지 않는다(USER 2026-12-08 「노트북 사용 금지」) | D-82의 노트북 부분은 없어졌다 |

### 7.2 환경 고정

- **의존성.** host, CPU 서버, GPU 인스턴스가 같은 lock 파일 하나를 쓴다. 후보는 Python 3.12.x, torch 2.9.1(host와 CPU 서버는 cpu, GPU 인스턴스는 그 GPU에 맞는 CUDA 변종), transformers 4.57.6, safetensors 0.6.2다(base-env-compute.md E5-1. 과거 노트북 기록과 같은 조합이고 cu128은 노트북 기준이었다). 변종별 hash와 lock 파일의 sha256을 manifest에 적는다.
- **코드.** git commit hash와 작업 트리의 깨끗함(diff hash)을 적는다. 깨끗하지 않으면 실행을 거부하거나 INVALID로 표시한다.
- **모델.** revision(commit sha), 가중치 파일 sha256, tokenizer 파일 sha256, chat template 문자열의 sha256, special token 표를 적는다. revision을 고정하고 로컬 파일만 읽게 해 네트워크로 바뀌지 않게 한다.
- **가중치 불변.** 세션 전후 기반 가중치의 hash가 같아야 한다(TR-1A의 미세조정 arm은 예외).
- **환경 변수.** `PYTHONHASHSEED=0`, CUDA의 cuBLAS workspace 설정, OMP와 MKL의 스레드 수, `TOKENIZERS_PARALLELISM=false`를 manifest에 적는다.
- **decode.** greedy(temperature 0)다. 최대 출력 token과 종료 조건을 arm마다 고정한다. Qwen3 후보는 thinking을 끈다. harness의 prompt 틀 hash를 따로 적는다.

### 7.3 결정성과 그 한계

- **공식 문서의 서술 (공개 페이지, base-env-compute.md E5-2).** PyTorch는 release, commit, platform 사이의 완전한 재현을 보장하지 않는다. 같은 seed에서도 CPU와 GPU의 결과는 다를 수 있다.
- **설정.** torch, Python, numpy의 seed를 모두 정한다. 결정적 알고리즘 강제, cuDNN benchmark 끔, DataLoader worker의 seed 고정을 쓴다. 결정적 연산은 느릴 수 있다.
- **흔들리는 곳.** CPU 스레드 수와 batch 구성(크기, padding, 길이)이 부동소수점 결과를 바꿀 수 있다. 스레드 수를 고정하고, 질문 batch나 병렬 세션을 바꿀 때마다 직렬 실행과의 동등성을 시험한다(D-74).
- **약속.** 같은 장치, 같은 환경, 같은 batch 구성이면 bitwise 재현을 목표로 한다. CPU와 GPU 사이에는 bitwise를 약속하지 않고 판정 일치율로 약속한다(§7.6).
- **ARCHIVE의 예.** Melete J1에서 host CPU가 GPU의 예측을 재현했을 때 확률의 최대 차이는 1.37e-6이고 판단 범주는 모두 같았다(docs/15 §7.4).
- **잡음 수준 ν.** docs/09 P1-T10의 OPEN에 따라, 봉인 전에 바꾸지 않은 checkpoint를 batch 구성, 순서, 장치만 바꿔 다시 돌려 ν를 잰다. 이 측정을 P1-T04의 기반 확정(§9.1의 (ㄴ))에 넣는다. 허용오차는 ν보다 작게 약속하지 않는다. 쓰기 집합 밖의 state가 byte 단위로 같은지의 hash 검사는 수치 비결정성과 무관하게 정확히 할 수 있다.

### 7.4 seed의 범위

| seed | 제어하는 것 | 비고 |
|---|---|---|
| world_seed | 세계 생성, D와 Q의 생성과 분할(train, dev, sealed는 서로소 대역. sealed는 manifest hash에서 파생) | 생성 결과의 hash를 함께 적는다 |
| init_seed | 새 모듈의 초기화(OL-1의 A0 출발값, 적응 arm의 adapter, Sleep expert, 선택 모듈) | B = 0이면 출력에 주는 영향이 작다 |
| order_seed | 학습 자료의 순서와 마이크로 배치 구성 | DataLoader generator |
| sample_seed | 학습 중의 sampling(Sleep teacher의 이어 쓰기 생성 포함) | 평가는 greedy라 없어야 한다 |
| harness_seed | 질문 순서, 세션 순서, bootstrap | 결과 해석과 분리 |

- 초기화의 변동과 자료 순서의 변동은 비슷한 크기라 따로 제어해야 한다(Dodge 2020, 본문 일부, base-env-compute.md E5-3). 그래서 둘을 하나의 「seed」로 묶지 않는다. 「학습 seed」 하나는 (init_seed, order_seed)의 쌍이다. 학습 seed의 수는 봉인 전에 정한다(최소 3, §4.7).

### 7.5 manifest 필드

- **run manifest(실행이 어떻게 만들어졌는가).** run id, 상위 run id(재개·재실행), 시작과 종료 시각(UTC), 의도(가설 id, 봉인 id), 코드 commit과 diff hash, lock 파일 hash, 장치(CPU, GPU, driver, CUDA, compute capability, 스레드 수와 고정 코어), 라이브러리 버전, 환경 변수, 모델 id·revision·파일 hash·dtype, tokenizer·template hash, seed 다섯, 생성기 버전·세계 hash·분할 id, decode 설정, harness 설정(batch 구성, 질문 batch, 조각 단위, served W), 군·arm·checkpoint id, 예산(token, step, FLOPs), 입력과 출력 파일의 hash 목록, 종료 상태(OK, INVALID, FAILED와 이유), 실행 장비의 상태(load average, PSI, MemAvailable, GPU 클럭과 온도의 요약)(base-env-compute.md E5-5).
- **P1이 더하는 필드.** OL-1 checkpoint의 id와 sha256은 기존 run manifest의 선택 `execution.checkpoint`에 들어간다. 더할 필드는 재현 수준 태그, 판정 임계의 버전, store 설정(K_res, 보관 이동 규칙), Sleep 설정(sleep_ep, 증류 자료 비율, r_s), 쓰기 증강의 단계(D-83), 예산 두 축의 값.
- **bundle manifest(저장된 상태가 무엇이고 어떻게 다시 읽는가).** store 항목과 Sleep expert는 [07-state-and-storage.md](/home/jimmy/repos/full-continual-learning/docs/07-state-and-storage.md) §5의 bundle이다. 채우는 필드: artifact_id, parent_versions, source_root_ids, base_model_revision, tokenizer_revision, layer_bindings(층별 down-proj), parameter_shapes(r × FFN 폭, hidden × r), norm/adapter_contract(B = 0 시작, rank), fast_weights(항목의 A·B), slow_weights_or_deltas(Sleep expert), optimizer_moments(쓰기 optimizer에 상태가 있으면), update_counters, consolidation_state(공고화 표시), applicability(key와 활성 지지 집합), confidence_calibration(μ와 σ), validation_scope(읽기 충분성만 검증했음), serialization_format, content_hashes, replay_recipe, retention_policy(지우지 않음, 세 층), deletion_dependencies(source root에서 항목으로), migration_status.
- **관계.** run manifest의 출력 목록이 bundle의 artifact_id와 content hash를 가리킨다. 두 manifest를 한 파일로 합치지 않는다. 겹치는 필드는 같은 이름과 같은 값을 쓴다(base-env-compute.md E10-2).

### 7.6 장치가 다를 때의 허용오차

값은 모두 [자리표시]이고 ν를 잰 뒤 정한다. 괄호 안은 조사 기록의 출발값(근거 없는 제안)이다(base-env-compute.md E6-3).

| 비교 | 기준 | 쓰는 곳 |
|---|---|---|
| 같은 장치, 같은 환경의 재실행 | 출력 token id 완전 일치, log-prob bitwise 또는 ≤ ν_same | 재시작 동등(보장 (3)), store 왕복(보장 (8)), 함수 보존(MP-L0-1) |
| 같은 장치, 스레드나 batch 구성만 다름 | 판정 일치율 ≥ [자리표시: 99.9%], log-prob 최대 차이 ≤ [자리표시: 1e-4] | 질문 batch와 병렬 세션의 동등성(D-74) |
| CPU(fp32)와 GPU(fp32) | 판정 일치율 ≥ [자리표시: 99.5%], log-prob 최대 차이 ≤ [자리표시: 1e-3] | GPU 인스턴스에서 학습한 것을 CPU 서버 gate에서 재현 |
| bf16이 섞인 비교 | 판정 일치율만 약속하고 값은 측정 뒤 정한다 | bf16 학습과 fp32 평가 |

- 재시작 동등은 같은 장치에서 판정한다. 장치를 바꾸는 복원은 CPU와 GPU의 fp32 행을 기준으로 삼는다(docs/15 OPEN-12에 대한 답의 제안).

### 7.7 시간 측정의 통제

- **단위.** 호출마다 단조 시계로 잰다. 세션의 e2e는 정보 투입 구간과 과제 구간으로 나눠 잰다(가정(D-53 추천안 (a))). 쓰기, 검증, Sleep, 내리기·올리기의 시간은 투입 구간의 하위 항목으로 따로 보인다.
- **통제.** 실행 전후에 PSI(cpu, memory), MemAvailable, load average를 적는다. 임계([자리표시: some avg10 > 0.1, MemAvailable < 8GB])를 넘으면 그 구간에 「오염」을 표시한다. CPU 서버에서는 물리 코어에 고정한다. 같은 실행을 3번 이상 반복해 중앙값과 최소·최대를 낸다. 첫 warmup 1회는 버린다.
- **보정.** 일정 간격마다 고정 microbenchmark를 돌려 장치 속도의 흔들림을 기록하고, 보정한 시간과 원래 시간을 둘 다 보고한다.
- **GPU 인스턴스.** 60초 간격으로 GPU 클럭, 전력, 온도, 메모리를 기록해 성능 저하를 사후에 판정한다.
- **결론의 규칙.** 호출, token, FLOPs는 결정적이고 장치와 무관하다. 시간은 CORE-3c가 사용자 지정 값으로 든 것이라 함께 보고한다. 군의 우열은 두 축이 같은 방향일 때만 쓴다. 시간만으로 결론짓지 않는다(base-env-compute.md E5-8).

### 7.8 원격 인스턴스 운영

2026-12-03 판의 이 절은 노트북 원격 운영(WSL keepalive, 절전과 덮개 설정, 연결 단절, host로 옮기기)이었다. 2026-12-23의 장비 변경에 맞춰 아래로 고쳤다. 시간 값은 [자리표시]이고 첫 실측(P1a-N2) 뒤 정한다.

- **자동 종료.** 인스턴스는 최대 실행 시간 [자리표시]와 유휴 종료 [자리표시]를 걸고 띄운다.
- **주기 회수.** [자리표시] 시간보다 긴 실행은 그 간격마다 중간 결과를 회수해, 자동 종료나 장애가 나도 잃는 것이 한 간격을 넘지 않게 한다. 회수하는 것은 설정과 manifest, 로그, 호출별 장부, checkpoint, sha256 목록이다.
- **종료 확인.** 실행 묶음이 끝나면 결과 회수, sha256 대조, 인스턴스 id로 종료, 그 실행이 만든 인스턴스가 0개인지 목록 확인을 순서대로 한다. 자기가 만들지 않은 인스턴스는 건드리지 않는다.
- **작업 단위.** 한 단위 = (arm, seed) 또는 (spike, 구성)이다. 같은 manifest면 같은 결과를 내고, 끝나면 출력 hash를 적은 완료 표식을 남긴다. 러너는 완료된 단위를 건너뛰고 한 번에 하나씩 직렬로 돈다. 무거운 실행은 메모리 압박 때문에 직렬로 한다(docs/09 §5). 한 인스턴스 안의 동시 process 수는 P1-T04의 첫 실측이 재고, 실제 모듈을 붙인 재측정에서 다시 본다(§9.1).
- **checkpoint.** 15분 또는 500 step 가운데 먼저 오는 때에 쓴다. 임시 파일에 쓰고 fsync 뒤 이름을 바꾼다(원자적 쓰기). sha256과 step을 적은 작은 json을 함께 둔다. 재개에는 모듈, optimizer, scheduler, RNG 상태, 자료 순서의 위치, 장부를 저장한다.
- **재개 시험(첫 spike에 넣는다).** (가) 200 step 연속 실행과 100 step 뒤 재개한 100 step의 loss 곡선과 최종 가중치 hash가 같다(같은 장치, 결정성 설정). (나) 쓰는 도중 프로세스를 강제로 죽여도 직전 checkpoint에서 재개한다. (다) 재개한 run의 manifest가 상위 run id를 가진다.
- **연결 단절 시험.** 첫 spike에서 학습을 시작한 뒤 접속을 일부러 끊고 5분 뒤 다시 붙어 진행과 로그를 확인한다. 실행은 접속이 끊겨도 이어지는 방식으로 띄운다.
- **CPU 서버로 옮기기.** checkpoint와 sha256 목록을 만들고, 내용 대조 복사로 가져와 hash를 다시 대조한 뒤 CPU 서버에서 평가만 돌려 장치 허용오차 표(§7.6)를 채운다.
- **시작 전 점검(읽기만).** 인스턴스의 GPU와 VRAM, 시스템 메모리, 디스크 여유를 읽어 manifest에 적는다.

### 7.9 run 기록 구조

```text
experiments/p1/runs/<run_id>/
  manifest.json     실행 전에 쓰고 봉인한다(sha256을 ledger에)
  events.jsonl      append-only 사건(시작, step 요약, checkpoint, 재개, 오염 표시, 종료)
  metrics.jsonl     학습 곡선, 호출별 시간과 token 수, 경우별 계산
  model_records.jsonl  모델 쪽 군의 기록: arm의 정의, 조각마다의 판정과 쓰기, store의 이동, Sleep, 질문
  placeholder.json     군의 자리가 비어 있다는 표지. 이 파일이 있는 run은 결과가 아니다
  outputs/          원시 출력(질문별 prompt hash, 출력 token id, 문자열, 상위 log-prob)의 hash와 경로 규칙
  result.json       채점기의 출력(원시 출력만 읽어 만든다)
  DONE              종료 상태와 출력 hash 목록
experiments/p1/ledger.tsv      run마다 한 줄. 앞 줄의 sha256을 넣는 hash chain
experiments/p1/results/*.tsv   ledger와 result.json에서 스크립트가 만든 표. 손으로 고치지 않는다
experiments/p1/seals/<id>.json 판정 기준의 봉인
```

- 결과표의 모든 숫자는 run id를 가리킨다. ledger는 줄을 더하기만 한다. INVALID와 FAILED run도 지우지 않는다(base-env-compute.md E10-1).
- `model_records.jsonl`의 줄과 칸은 `fcl/model/contracts/records.py`가, 줄끼리의 규칙과 `metrics.jsonl`과의 대조는 `fcl/model/contracts/record_checks.py`가 정한다. 두 모듈을 `python -m`으로 부르면 규칙과 한계를 평문으로 낸다. 합계는 언제나 `metrics.jsonl`에서 낸다.
- 인스턴스에서 회수한 checkpoint, 원시 출력, store 항목 같은 큰 산출물은 host의 큰 디스크에 두고 저장소에는 hash와 경로 규칙만 둔다. host 루트 디스크에 두는 것은 phase당 5GB 이하로 한다(base-env-compute.md E6-3).

## 8. 제품: UJ1, CLI, 중간 점검, 종료 gate

이 절의 결론: P1의 제품은 실제 `fcl` CLI에서 실제 가중치로 UJ1 ① ~ ⑬을 끝까지 도는 Melete MVP다. 세 군이 같은 CLI, 같은 session 프로토콜, 같은 장부로 돈다. 가장 얇은 경로로 UJ1을 먼저 한 번 통과시키는 중간 점검을 두고 나머지를 더한다(MD-1203-18). 이 중간 점검이 P1a의 종료 gate이고(D-77 (c), PROPOSAL) §8.4는 P1 전체의 종료 gate다. 종료 gate는 docs/09의 다섯 항목이고 앞 phase의 회귀는 UJ0의 층 S만이다.

### 8.1 UJ1과 CLI

UJ1의 단계 ① ~ ⑬은 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §5 P1의 「데모 시나리오」가 정의한다. 아래는 단계마다의 CLI(가칭)와 이 문서의 구현이다.

| 단계 | CLI(가칭) | 실제로 일어나는 일 | 관련 주장 |
|---|---|---|---|
| ① 세션 시작 | `fcl session start --group melete --base <id> --arm mel-full --state <dir>` | 군, 기반 revision, arm, state version, OL-1 checkpoint hash, 재현 수준 태그를 표시한다 | MP-L0-9 |
| ② 경험 입력 | `fcl experience add`, 또는 `fcl eval`의 투입 단계 | 조각마다 판정(§3.5)과 실제 쓰기 | MP-L0-5 |
| ③ 상태 변화 관찰 | `fcl diff` | 층별 변화량, store 항목, 시계, 쓰기 수, 같은 probe 질문의 전후 응답 | MP-L0-4 |
| ④ 새 개체 질문 | `fcl ask --trace` | 응답마다 경우, 신호값, 올린 항목, 계산(검증 수, 쓰기 step, loop 창), 예산 | MP-L0-5, MP-L0-6 |
| ⑤ 반례와 정정 | `fcl experience add` | 조절(올린 항목만 갱신), 쓴 뒤 검사와 되돌림 | MP-L1-6, MP-L0-4 |
| ⑥ 최초 과제 재평가 | `fcl ask`(같은 질문 묶음) | 망각의 측정 | MP-L2-4 |
| ⑦ 이전 조건 재방문 | 같은 묶음(A → B → A) | 재방문 정답률 | MP-L1-3 |
| ⑧ schema 내리기와 올리기 | `fcl store ls`, `fcl store show <id>`, `fcl store offload <id>`, `fcl store load <id>` | 상주 용량 규칙으로 내려간 항목과 다시 올라오는 항목, 층별 적재 지연 | MP-L0-2, MP-L0-3 |
| ⑨ 찾지 못한 문맥에서 되묻기 | `fcl ask`, 이어서 대본 답(`fcl experience add --kind user-answer`) | 세 요소의 응답, 답 뒤의 새 항목 | MP-L0-7, MP-L1-7 |
| ⑩ Sleep 한 번 | `fcl sleep` | 증류, 공고화 표시, Sleep 전후 계보 | MP-L0-8, MP-L1-8 |
| ⑪ 저장, 종료, 재시작, 복원 | `fcl save`, runtime 종료, 재시작, `fcl restore` | 세 층의 위치를 포함한 동등 | 보장 (3) |
| ⑫ source 삭제 | `fcl source retract --root <id>` | Sleep 이전 state에 한정한 재구성, 철회 표시(LD-12). 검사 state는 §8.3 | 보장 (5), MP-L0-3 |
| ⑬ 군과 arm을 바꿔 반복 | `fcl eval --suite tr1b --groups transformer,hope,melete --worlds dev` | 세 군의 보고서와 다섯 값 | MP-L2-1 ~ MP-L2-3 |

- **더하는 명령(가칭).** `fcl train outer --seed <s>`(OL-1, GPU 인스턴스), `fcl probe swap --item <id>`와 `fcl probe remove --item <id>`(인과 개입, P1-T11), `fcl report --proof`(증명 판정 표).
- **대본 답.** ⑨의 사용자 답은 evaluator가 미리 쓴 대본으로 공급한다(가정(D-60 추천안 (a))). 사람이 직접 답하는 데모를 종료 때 한 번 기록한다.

### 8.2 프로세스 경계와 저장

- **그대로 쓰는 뼈대.** CLI와 runtime은 별도 프로세스이고 stdio JSON-lines의 session 프로토콜로 잇는다. state store, 분리된 evaluator, 증거 원장도 P0의 뼈대 그대로다([09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §2, docs/18 §2).
- **runtime에 더하는 것.** P0가 비워 둔 군 어댑터 자리에 `hope`와 `melete` 어댑터를 넣는다. 기반 가중치와 활성 slot, store 관리자(세 층), write engine(commit된 snapshot에서 요청 단위 작업 state를 만들고 commit), 판정과 trace, 예산 계량기(경우별 FLOPs, 쓰기 step)다. Sleep은 runtime 안에서 돌고 비용은 같은 장부에 들어간다.
- **별도 프로세스.** OL-1의 학습기(GPU 인스턴스)와 evaluator다. evaluator만 oracle 파일(정답, 정답 표지, 근거)을 읽는다. runtime은 그 경로를 열 수 없다(data-spec.md 6.5).
- **저장.** store의 세 층(CPU 서버 gate에서는 가정(D-59 추천안 (a))), bundle manifest(§7.5), append-only source ledger, hash가 붙은 OL-1 checkpoint, run 기록(§7.9).

### 8.3 중간 점검: 가장 얇은 경로

이 절의 결론: 세 군의 E2E, 세 기제 v0, 내리기와 올리기, 되묻기, Sleep 한 번, source 삭제의 최소형, 같은 기반 TR-1B 비교로 UJ1 ① ~ ⑬을 먼저 끝까지 통과시킨다(arm마다 도는 단계는 아래 표 (가)). 그 뒤에 나머지를 더한다. 이 중간 점검이 사용자 규칙의 「P1은 MVP」에 해당하는 가장 얇은 경로이고 P1의 첫 구간(P1a)의 종료 gate로 둔다(PROPOSAL). P1a 1단계 착수는 USER 2026-12-23 승인이다(§1.1). P1을 MVP 구간 P1a와 증명 구간 P1b로 나눠 각각 종료 gate로 닫는 D-77의 선택지 (c)는 진행 중인 추천안(PROPOSAL)이고, 이 승인을 (c)의 확정으로 읽지 않는다. (c)가 채택되지 않아도 작업과 순서는 같다(D-77).

- **arm.** `base`, `ctx-full`(Transformer 군), `hope`, `mel-full`. OL-1은 소규모 seed 1이다(RUN-3). `hope-nosleep`은 P1-T08이 `hope`보다 먼저 만드는 arm이다. 통과 조건이 요구하는 네 arm에는 들지 않지만 같은 CLI로 돈다.
- **작업.** P1-T01 ~ T03, P1-T04(세 시점 모두, §9.1), P1-T05(SPK-6. 종료 gate가 요구하는 것은 빠른 가지의 함수 보존이다), P1-T06, P1-T07, P1-T08, P1-T09(소규모), P1-T10(두 몫 모두. 빠른 상태 몫은 T08 뒤, store 몫은 T19 뒤), P1-T11(`fcl diff`의 최소 작업), P1-T12(네 arm의 dev 표와 L0 보고의 최소 작업), P1-T13(source 삭제의 최소형), P1-T17, P1-T18, P1-T19, P1-T20, P1-T21(장부만), P1-T22(`mel-full`만), P1-T23(dev, in·near), P1-T27, P1-T28(dev 반복용 몫과 가장 얇은 경로용 몫, §5.5), P1-T29.
- **세 최소 작업이 필요한 이유.** ③은 `fcl diff`(P1-T11), ⑫는 source 철회와 재구성(P1-T13), ⑬은 네 arm의 dev 표와 L0 보고(P1-T12)가 있어야 돈다.
- **arm마다 도는 단계 (PROPOSAL).** 네 arm이 UJ1 ① ~ ⑬을 모두 도는 것은 아니다. 군에 없는 기제의 단계는 요구하지 않는다. 아래 표 (가)는 §3.2와 §3.3의 구성, §8.1의 단계, §8.4가 적은 Transformer 군의 단계에서 끌어냈다.

표 (가) P1a에서 arm마다 도는 단계

| arm | 도는 단계 | 돌지 않는 단계와 이유 | 단계를 읽는 법 |
|---|---|---|---|
| `base` | ① ② ④ ⑥ ⑦ ⑪ ⑬ | ③ ⑤ ⑧ ⑨ ⑩ ⑫. 쓰기, store, 되묻기, Sleep이 없다. 정보 수정·삭제 뒤의 재평가는 UJ0 층 S 회귀(§8.5)가 덮는다 | ④는 답과 장부만 남긴다(판정 trace가 없다). ⑪은 군 어댑터의 state를 저장·복원한다 |
| `ctx-full` | ① ② ④ ⑥ ⑦ ⑪ ⑬ | `base`와 같다 | `base`와 같다. ②는 정보 D를 context에 더하는 투입이다 |
| `hope` | ① ② ③ ④ ⑤ ⑥ ⑦ ⑩ ⑪ ⑫ ⑬ | ⑧ ⑨. store와 판정, 되묻기가 없다 | ②와 ⑤는 판정 없이 모든 조각에 쓴다(조절의 구분과 되돌림이 없다). ③은 층별 변화량, 시계, 쓰기 수, probe 응답만 보인다. ④의 trace에는 경우, 신호값, 올린 항목이 없다. ⑩은 빠른 상태를 증류하고 비운다. ⑫는 표 (다)에서 빠른 상태와 출력만 견준다 |
| `hope-nosleep`(통과 조건에 들지 않는다) | ① ② ③ ④ ⑤ ⑥ ⑦ ⑪ ⑫ ⑬ | ⑧ ⑨ ⑩. store와 판정, 되묻기, Sleep이 없다 | `hope`에서 ⑩을 뺀 것이다. ⑫는 빠른 상태를 처음부터 다시 만든다(LD-12) |
| `mel-full` | ① ~ ⑬ 전부 | 없음 | §8.1의 표 그대로다 |

표 (나) MP-L0 검사마다의 대상 arm. §2.2의 「관련 arm」에서 P1a에 있는 것만 P1a의 대상이다.

| 검사 | P1a의 대상 | P1b에서 더하는 arm | P1a의 통과 조건인가 |
|---|---|---|---|
| MP-L0-1 | `hope`, `mel-full` | 나머지 학습 군 arm | 그렇다 |
| MP-L0-2 | `mel-full` | 없음 | 그렇다 |
| MP-L0-3 | `mel-full` | 없음 | 그렇다 |
| MP-L0-4 | `mel-full` | 없음 | 그렇다 |
| MP-L0-5 | `mel-full` | 나머지 `mel-` arm | 그렇다 |
| MP-L0-6 | 없음(P1-T21의 장부만 남긴다) | `mel-full` | 아니다(구성 확인이고 P1b에서 판정한다) |
| MP-L0-7 | `mel-full` | `mel-nostore` | 그렇다 |
| MP-L0-8 | `hope`, `mel-full` | 없음 | 그렇다 |
| MP-L0-9 | 없음(재현 수준 태그와 장부는 네 arm 모두 남긴다) | 모든 arm | 아니다(P1b에서 판정한다) |

- **UJ1 ⑫의 검사 state와 범위 (PROPOSAL).** UJ1은 ⑩ Sleep, ⑪ 복원 뒤에 ⑫ source 삭제를 한다. 「Sleep 이전 state 한정」은 ⑩ Sleep 직전의 state를 따로 보존해(P1-T10), 거기서 철회·재구성한 결과를 그 source 없이 같은 순서로 재생한 결과와 견주어 검사한다. 철회 표시가 붙은 항목과 계보는 보관 층에 남고(LD-12) 재생 쪽에는 처음부터 없으므로, 전체 state를 통째로 견주지 않고 표 (다)처럼 나눈다. Sleep 이후 가중치의 완전 삭제는 보장하지 않는다(D-62 (a)).

표 (다) ⑫에서 견주는 것과 견주지 않는 것 (PROPOSAL)

| 구분 | 필드 | 검사 |
|---|---|---|
| 재생과 견준다 | 철회 표시가 없는 store 항목의 집합과 그 가중치(층별 A·B). 지금 올라와 있는 빠른 상태(활성 slot, `hope`에서는 하나뿐인 빠른 상태). 실행 전에 정해 둔 probe 질문 묶음에 대한 후보 검색의 결과(후보 순위와 올린 항목)와 출력(답과 log-prob) | 허용오차([자리표시], §7.6) 안에서 같다. 항목은 version 번호가 아니라 `source_root_ids`(철회한 root를 뺀 것)와 내용으로 짝짓는다. 후보 순위와 올린 항목은 그 짝으로 읽는다 |
| 보존을 따로 검사한다(재생 쪽에는 없다) | 철회 표시가 붙은 항목과 그 계보(`parent_versions`, `source_root_ids`). 보관 층의 bytes. 원장의 hash chain | 철회 앞뒤로 표시와 계보가 남아 있고 bytes가 줄지 않으며 chain이 검증된다(MP-L0-3). 철회 표시가 붙은 항목은 후보 검색에 나오지 않는다 |
| 견주지 않는다 | 원장 전체의 hash, 항목 수, version 번호, 시각 | 철회 쪽에는 철회된 항목과 새 version이 더 있어 재생 쪽과 같을 수 없다. 값은 기록만 한다 |

- **통과 조건.** 위 네 arm이 표 (가)의 단계를 실제 CLI, 실제 가중치, 실제 저장과 재시작으로, 그 arm에 있는 만큼의 실제 쓰기, 실제 store 이동, 실제 Sleep으로 자동 E2E 스크립트에서 끝까지 돈다. UJ1 ① ~ ⑬ 전부는 `mel-full`이 돈다. 그 단계에 해당하는 trace와 장부 필드가 빠짐없다. MP-L0-1, 2, 3, 4, 5, 7, 8이 표 (나)의 P1a 대상 arm에서 dev PASS다. P1a에 없는 arm의 PASS는 요구하지 않는다. 네 arm의 TR-1B dev 표(in·near)가 나온다. 표의 값은 판정하지 않는다.
- **P1a의 종료 gate에 더하는 것.** UJ0 층 S 회귀(§8.5)와 사용자 승인이다. 확인 실험(기제 spike, SPK-1 ~ SPK-7)이 끝난 시점에 중간 보고를 낸다. 판정용 실행은 시험대 역할이 돌린다([22-p0-p1-contract.md](/home/jimmy/repos/full-continual-learning/docs/22-p0-p1-contract.md), PROPOSAL).
- **그 뒤에 더하는 것(P1b).** 나머지 절제와 새 arm, 인과 개입의 전부(P1-T11의 남은 부분), 증명 보고서(P1-T12의 남은 부분), source 수정과 Sleep 뒤 삭제의 측정(P1-T13의 남은 부분), TR-1A(P1-T24), B1·B2(P1-T25), P1-T28의 남은 부분(짝지은 world 목록, OL-1 본 학습과 적응 arm의 에피소드), P1-T21의 남은 부분(배정 대조의 계산 맞춤, 선택 loop 창과 OL-3), OL-1 본 학습, 적응 arm의 학습(P1-T30), dev pilot, 봉인, readout.
- **ET-0 도구(P1-T26).** 증명에 필요하지 않으므로 P2로 옮기는 것을 추천한다(CP-8).

### 8.4 종료 gate의 상세

docs/09 §5 P1의 다섯 항목을 아래처럼 채운다. 이것은 P1 전체(P1b의 끝)의 종료 gate이고 P1a의 종료 gate는 §8.3이다(PROPOSAL).

1. **실제 인터페이스와 실제 의존성의 E2E.** UJ1 ① ~ ⑬을 학습 군 arm 열넷(`hope`, `hope-nosleep`, `mel-full`, `mel-nostore`, `mel-nostore-cap`, `mel-noswitch`, `mel-alwayswrite`, `mel-fixdepth`, `mel-nosleep`, `mel-untrained`, `mel-randjudge`, `mel-lexroute`, `mel-revalloc`, `mel-randalloc`)으로 CPU 서버에서 끝까지 돈다. 판정용 실행은 시험대 역할이 돌린다(docs/22, PROPOSAL). `mel-randdelta`(질문 때의 개입)와 `replay-only`(Sleep 단계의 대조)는 따로 세션이 없고 `mel-full`의 실행 안에서 돈다. Transformer 군은 `base`, `ctx-full`과 같은 노출을 받은 적응 arm 둘(`ctx-full-adapt`, `rag-adapt`)이 그 군에 해당하는 단계(①②④⑥⑦⑪⑬)를 돈다. 나머지 Transformer arm(`ctx-compact`, `rag`, `np0`, 되는 경우 `agent`)은 2번의 UJ0 층 S 회귀가 같은 CLI로 덮는다. 진단 arm `mel-oracle`과 선택 arm `mel-noask`는 넣지 않는다. 실제 pretrained 가중치, 실제 test-time 쓰기, 실제 store 이동(가정(D-59 추천안 (a))), 실제 Sleep, 실제 디스크 저장, 실제 runtime 재시작이다. GPU에 상주하는 schema의 측정은 GPU 인스턴스 run에서만 한다(D-59 (a)). ⑨는 대본 답(가정(D-60 추천안 (a)))이고 사람이 답한 데모를 한 번 기록한다. 자동 E2E 스크립트가 증거 원장에 남긴다. mock만으로 돈 결과는 완료가 아니다. 시간은 첫 실측(P1a-N2) 뒤 다시 낸다. 2026-12-03 어림(노트북 기준)으로는 §10.1의 식에서 host 기준 약 4.4시간이었다(ESTIMATE).
2. **앞 phase의 회귀.** UJ0을 층 S(P1과 같은 기반)로 최신 코드에서 다시 돈다(§8.5).
3. **자동 테스트.** 보장 (1) ~ (11), MP-L0-1 ~ MP-L0-9, manifest 봉인 검사, 판정이 관측 state에만 근거한다는 검사, 재현 수준 태그 검사가 모두 PASS다.
4. **효용 readout의 상태.** 증명 판정 표(L0 전부와 L1의 사전 명세 판정의 상태), L2의 등급 2 보고서, L3의 탐색 기록이 있다. PASS가 아니면 §2.5와 docs/09 §7의 분기를 따르고 사용자에게 보고한다.
5. **self-feedback.** B07 세 질문과 capability 표의 재검토를 기록한다(docs/09 §11).

- 재현 절차 문서(설치, 가중치 확보, 실행)를 새 디렉터리에서 그대로 따라 UJ1이 도는지도 확인한다(docs/09 P1-T16).

### 8.5 회귀

- **UJ0은 층 S만.** P1과 같은 기반 모델의 Transformer 방식 arm으로 UJ0을 CPU 서버에서 다시 돈다. 판정용 실행은 시험대 역할이 돌리고(docs/22, PROPOSAL) P1a의 종료 gate에도 같은 회귀가 들어간다(§8.3). 범위는 D-73의 기본 (a)(정해지기 전에는 층 S의 UJ0 전체)를 따른다.
- **층 R은 회귀에 넣지 않는다.** 구독 agent 제품(층 R)의 결과는 P0의 참고선이다. P1은 층 R을 다시 돌리지 않는다. 대신 P0에서 층 R이 돈 세계 넷에서도 P1의 세 군을 돌려 같은 정보에서 참고선과 나란히 놓은 표를 낸다(등급 없음, 「참고선」 표지. §12.1의 설계 기본값). 새 봉인 세계에서 제품을 다시 돌리는 것은 구독 한도를 쓰는 일이라 D-81의 하루 상한 안에서만 한다. 선택 층 O도 회귀에 넣지 않는다.
- **뒤 phase의 회귀.** UJ1은 P2 이후의 회귀 gate가 된다(docs/09 §6).

## 9. 작업 표

이 절의 결론: P1-T01 ~ T26을 하나씩 산출물과 완료 판정으로 쓰고, 새 작업 넷(P1-T27 기제 spike, P1-T28 시험 재료 보강, P1-T29 중간 점검, P1-T30 같은 노출의 적응 arm)을 더한다. 작업 시간의 합은 약 446 ~ 462시간이다(근거 없는 어림). 기계 시간(§10)은 따로다. docs/09와 뜻이 달라진 작업에는 변경 제안 번호를 붙였다. 작업은 P1a(가장 얇은 경로, §8.3)와 P1b(증명 구간)로 나뉜다(D-77 (c)의 추천안, PROPOSAL). 작업 번호 30개와 작업 시간의 합은 2026-12-03 판과 같다.

### 9.1 작업 표

「작업 시간」은 사람이나 agent의 작업 시간이고 기계 시간을 넣지 않았다(근거 없는 어림). 「P0가 먼저 만드는 것」은 P0 상세 계획의 작업이며 P1이 이어받는다(docs/18 §10.3의 「P1이 다시 쓰는 것」 표가 재료다). docs/09 작업 표의 「P0 먼저」 열은 설계를 P0가 먼저 쓰는 작업만 「예」로 적고, 이 칸은 산출물을 이어받는 P0 작업을 모두 적으므로 더 넓다. 「위치」의 host는 가중치 없는 편집과 단위 시험(CPU PyTorch), CPU 서버는 실제 가중치의 forward와 gate, GPU 인스턴스는 학습·평가·쓰기 실행이다(2026-12-23 개정. 2026-12-03 판의 「노트북」은 GPU 인스턴스로, 가중치를 쓰던 「host」는 CPU 서버로 바꿨다). 「구간」은 그 작업이 P1a(§8.3의 가장 얇은 경로)에 드는지를 적는다. 「P1a」로 적은 작업도 남은 몫은 P1b에서 채울 수 있다(PROPOSAL).

| 작업 | 산출물 | 완료 판정 | 작업 시간 h | 위치 | 의존 | P0가 먼저 만드는 것 | 구간 |
|---|---|---|---|---|---|---|---|
| P1-T01 계약: 용어·시계·source 경계 | 시계 필드(경험, token, recursion, optimizer, sleep, wall)와 store 층 위치 필드, 동화·조절·형성의 용어표, 실패부터 쓰는 테스트 목록 | 시계 혼동 금지 항목마다 실패하는 테스트가 있고 용어표가 문서에 있다 | 8 | host | 없음 | P0-T22(용어·시계·장부 필드) | P1a |
| P1-T02 계약: 평가 | TR-1B 형식, B1·B2 조건, 판정 혼동 행렬과 경계 검출의 정의, 증명 판정 형식(A ~ E, 한쪽 검정 포함), 결과 상태와 등급 어휘, 같은·다른 표면 질문 쌍의 규칙, 두 단위 정답 표지의 채점 규칙(LD-21), 바닥 조건 둘의 형식(LD-23) | 무정보 learner(상수, 무작위)가 chance 수준이고 oracle 누수 audit이 0건이며 증명 판정 표의 서식이 테스트로 고정된다. 두 단위 표지가 따로 채점된다 | 14 | host | P1-T01 | P0-T23(평가 계약) | P1a |
| P1-T03 계약: 장부·대조군 | 세 군 arm의 구현 정의(새 arm과 정의 보완 포함, §6.4), 맞춤 축 둘의 맞춤 규칙과 검사 축 둘의 허용오차(쓰기 수 [τ_B], 계산량 [τ_C]), 같은 노출의 맞춤(LD-25), `mel-nostore`의 형성 정의, `mel-nostore-cap`의 rank 규칙, 배정 대조의 계산 맞춤(LD-24), `mel-alwayswrite`의 쓰기 예산 규칙(CP-15) | arm 정의와 허용오차가 hash로 고정되고, 예산이 어긋난 실행을 evaluator가 INVALID로 거부하는 테스트가 있다 | 16 | host | P1-T01, T02 | P0-T24(예산·arm manifest) | P1a |
| P1-T04 확인: 기반과 자원(뜻 바뀜, CP-5) | 세 시점으로 나눈다. **(ㄱ) 첫 실측(P1a-N2, [n2_first_measurement.md](/home/jimmy/repos/full-continual-learning/experiments/p1/n2_first_measurement.md)):** 인스턴스의 읽기 점검, 호출의 고정 비용, 빠른 가지만 붙인 쓰기 step 지연과 그 GPU peak 메모리, 동시 process 수, OL-1 1차·2차 미분의 학습 속도와 메모리. **(ㄴ) 기반 확정:** P0의 기반 선택 결과를 받은 기반 확정 기록, D-55의 확정 요청, 정한 기반에서의 잡음 수준 ν(§7.3)와 질문 batch 동등성(D-74), CPU 서버의 forward 비용(첫 실측에서 미룬 항목), 적응 arm 학습의 메모리(§10.2). **(ㄷ) 실제 모듈을 붙인 재측정(§3.1의 (다)):** 빠른 가지, 쓰기, store, Sleep을 모두 붙인 GPU peak 메모리, 쓰기 step 지연, 적재 지연, 동시 process 수, 본 학습 seed 하나의 시간과 비용, CPU 서버의 UJ1 1회 시간(§9.2의 6번에서 모인 단계를 한 번 이어 돌려 본 값) | (ㄱ) 실측 표가 원장에 있고 §10의 어림을 그 값으로 고친 판이 있다. (ㄴ) 기반 확정 기록과 ν, batch 동등성의 값이 원장에 있고 D-55의 확정 요청이 올라가 있다. (ㄷ) 재측정 표가 (ㄱ)의 값, §3.1 (가)의 stub 측정과 나란히 있고, §3.1 (다)의 기준마다 넘었는지가 적혀 있으며 §10을 다시 고친 판이 있다 | 8 | GPU 인스턴스, CPU 서버 | (ㄱ) 없음. (ㄴ) P0-T25, P1-T27 장난감 세계 부분 가운데 SPK-1 첫 부분의 보고. (ㄷ) P1-T18, P1-T19. 본 학습 시간은 P1-T09(소규모), UJ1 1회 시간은 P1-T10 ~ T13과 P1-T20 ~ T23의 P1a 몫까지 | P0-T25(기반 선택 spike) | P1a |
| P1-T05 spike: 최소 retrofit = SPK-6(뜻 바뀜, CP-13) | 빠른 가지의 함수 보존 테스트, 중간 수준 가지와 NMM의 시험 결과, D-85의 판단 자료 | 세 검사(함수 보존, 새 모듈이 freeze되지 않음, 쓰기가 state를 바꿈)가 자동 테스트로 PASS하거나, 실패 원인과 축소 범위가 보고되고 재현 수준 태그에 반영된다 | 16 | GPU 인스턴스 | P1-T04의 (ㄴ) 기반 확정. dev 세계에서 재는 부분: P1-T06 | 없음 | P1a |
| P1-T06 정보 원천과 세계 생성기 | P0 생성기의 P1 연결(train split, OL-1 에피소드의 원천, sealed 파생) | seed에서 같은 hash로 결정론 재생, 관측 수별 식별 가능 질의 비율 보고, 누수 audit 0건 | 4 | host | P1-T02 | P0-T26(정보 원천 생성기) | P1a |
| P1-T07 뼈대 E2E | 실제 가중치로 `base`·`ctx-full`이 UJ1의 ①·②·④·⑪을 돌고 `--group hope`·`--group melete`의 자리가 열린다 | mock 없는 E2E 스크립트의 원장 기록, 재시작 전후 프로세스 ID 변경, dev 천장·바닥 보고 | 8 | CPU 서버 | P1-T06 | P0-T27(뼈대 E2E), P0-T38(P1 접점 계약 테스트) | P1a |
| P1-T08 HOPE(Sleep) 군 runtime | 빠른 가지와 공통 쓰기 규칙(LD-6)의 write engine, 조각 시계, 예산 계량기, `hope`와 `hope-nosleep` | `--group`과 `--arm`만 바꿔 Transformer 군과 HOPE(Sleep) 군이 같은 CLI로 돌고, arm별 쓰기 수·step·FLOPs가 같은 단위로 남고, arm이 P1-T03 정의와 일치하는 테스트가 PASS다 | 24 | GPU 인스턴스, CPU 서버 | P1-T05, T07 | P0-T27의 session 프로토콜 | P1a |
| P1-T09 바깥 loop 학습 OL-1(뜻 일부 바뀜, CP-12) | OL-1 학습기, 소규모 checkpoint(seed 1), 본 checkpoint(seed 수는 §4.7, 최소 3), (선택) OL-3, 원능력 probe 기록, gradient 방식의 선택 기록, 학습된 checkpoint의 누수 점검(바닥) | seed별 학습 예산과 곡선이 원장에 있고, 학습 뒤 원능력 probe(§4.9)와 D 없이 묻는 누수 점검이 기반 대비 값으로 기록된다(임계 판정은 봉인 뒤) | 24 | GPU 인스턴스 | P1-T08, T27(SPK-1 (ii)의 메모리·처리량 실측), T28(소규모는 가장 얇은 경로용 몫, 본 학습은 남은 부분) | 없음 | P1a(소규모) · P1b(본 학습) |
| P1-T10 상태 계약 구현 | bundle manifest의 확장을 두 몫으로 나눈다. 빠른 상태 몫(T08 뒤): 빠른 state, Sleep 전후 version, OL-1 checkpoint 참조. store 몫(T19 뒤): store 항목(세 층 위치). 두 몫 모두 ⑩ Sleep 직전 state를 따로 보존하는 것을 포함한다(UJ1 ⑫의 검사, §8.3, PROPOSAL). 이 두 몫이 산출물의 전부이고 둘 다 P1a에 든다. P1b에 남는 몫은 없다. P1b에서 더하는 arm은 같은 서식으로 저장한다 | 빠른 상태 몫: 저장, 종료, 복원 뒤 같은 질문의 응답과 log-prob이 허용오차 안에서 같고 최소 상태 회귀가 PASS다. store 몫: 내린 항목이 올린 뒤 같고, store를 넣은 저장·복원에서도 앞의 두 판정이 성립한다. 두 몫 모두: ⑩ Sleep 직전의 state를 따로 보존하고, Sleep과 재시작 뒤에도 그 state를 다시 읽을 수 있다 | 16 | CPU 서버 | 빠른 상태 몫: P1-T08, P1-T18(Sleep 전후 version과 Sleep 직전 보존의 확인). store 몫: P1-T19 | P0-T31(상태 계약) | P1a |
| P1-T11 관찰과 인과 개입 | `fcl diff`, 개입(틀린 항목 끼우기, 비움, 무작위 변화량, store에서 항목 빼기, 수정 조각의 강제 동화 가지), 바닥 조건의 질문(D 없음, 짝지은 world), 「바뀌면 안 되는 state」의 검사(optimizer moment, 감쇠, 공유 통계 포함). 최소 부분(P1a)은 `fcl diff`(층별 변화량, store 항목, 시계, 쓰기 수, 같은 probe 질문의 전후 응답)다 | arm 정의가 바뀌어야 한다거나 바뀌면 안 된다고 한 state 집합의 diff가 그대로 관측된다는 테스트가 PASS다(관찰 가능성 검사) | 18 | CPU 서버, GPU 인스턴스 | P1-T22 | 없음 | P1a(`fcl diff`) · P1b(나머지) |
| P1-T12 평가 harness와 보고서 | 세 군 보고서, 증명 판정 표와 기제별 증명 상태(「구성 확인만」 포함, §6.7), 다섯 값과 Melete 장부, 바닥 위의 이득 표, 정보량 판독(N*, C*)과 손익 교차, 같은 기반과 참고선의 구분, 금지 문구 검사기, 재현 수준 태그. 최소 부분(P1a)은 네 arm의 TR-1B dev 표와 L0 보고다 | 모든 arm이 같은 형식의 보고서를 내고 등급 필드가 찍히며 금지 문구 검사기가 시험 문서에서 작동한다. dev의 천장·바닥 판정이 보고서에 있다 | 24 | host | P1-T11, T23 | P0-T33(평가 harness) | P1a(dev 표와 L0 보고) · P1b(나머지) |
| P1-T13 source 수정·삭제(얇게) | 철회와 재구성, 철회 표시(LD-12). 최소형(P1a)은 source 철회와 Sleep 이전 state의 재구성, 철회 표시, UJ1 ⑫의 자동 실행이다. 나머지(P1b)는 수정(삭제 뒤 같은 위치에 다시 삽입)과 Sleep 뒤 삭제의 측정(D-62)이다 | (PROPOSAL) Sleep 이전 state(⑩ 직전에 보존한 것)에서 철회·재구성한 결과가 그 source 없이 재생한 결과와 §8.3 표 (다)의 「재생과 견준다」 필드(철회 표시가 없는 항목의 집합과 가중치, 올라와 있는 빠른 상태, probe 질문의 후보 검색 결과와 출력)에서 허용오차 안에서 같다. 「보존을 따로 검사한다」 필드(철회된 항목과 계보, 보관 층 bytes, hash chain)의 검사가 PASS다. 원장 전체의 hash, 항목 수, version 번호, 시각은 견주지 않는다. 철회 항목이 후보 검색에서 빠지고, UJ1 ⑫로 자동 실행된다 | 12 | CPU 서버 | P1-T10, T19 | P0-T32(재투입 재구성의 원리) | P1a(삭제 최소형) · P1b(나머지) |
| P1-T14 사전 명세와 봉인 | manifest(§6.5), seed 수와 세계 수의 결정 기록, 절삭 기록, 독립 검토 기록(D-79 (b)), 사용자 승인 기록, hash | 봉인 hash의 시각이 sealed cohort 생성보다 앞서고, hash가 맞지 않으면 실행을 거부한다. 선행 조건은 P1-T07·T12의 천장 gate와 학습된 checkpoint의 바닥 점검, `mel-untrained`가 바닥이 아님의 dev 확인, seed 수가 dev-B 분산으로 정해진 기록이다 | 14 | host | dev pilot(P1-T22 ~ T25, P1-T30) | P0-T36(봉인 절차) | P1b |
| P1-T15 sealed readout | L1과 L2의 결과(상태와 등급), 실제 비용. 판정용 실행은 시험대 역할이 돌린다(docs/22, PROPOSAL) | 보고서가 manifest의 모든 주장을 상태와 함께 담고, 사후에 임계나 subset을 바꾼 흔적이 없음을 원장이 보인다 | 8 | GPU 인스턴스, CPU 서버 | P1-T14 | P0-T37(sealed readout 절차) | P1b |
| P1-T16 종료 | 종료 gate 다섯 항목의 기록, 재현 절차 문서 | §8.4의 전 항목이 PASS로 기록되거나, FAIL 항목이 §2.5의 분기에 올라가 있다 | 12 | CPU 서버 | P1-T15 | P0-T39(UJ0 회귀의 기준) | P1b |
| P1-T17 재현 수준 정하기 | §3.3의 태그 표와 결과 태그의 강제 | 태그 표와 문구가 문서에 있고 원장이 모든 run에 태그를 남긴다. D-58의 판단 자료가 있다 | 6 | host | P1-T05 | 없음 | P1a |
| P1-T18 Sleep v0 | Sleep[KS 증류만]과 그 절차(§3.7), `fcl sleep`, `replay-only`, 공고화 표시, 이중 적용 검사 | Sleep 전후 diff와 계보, Sleep 직전·직후의 품질과 시점, Sleep 뒤의 원능력이 보고서에 있다. SPK-7의 결과가 반영돼 있다. SPK-1이 넘길 칸 없이 끝났으면 §6.2의 「SPK-1이 넘길 칸 없이 끝났을 때의 경로」를 따른다 | 20 | GPU 인스턴스, CPU 서버 | P1-T08, T27 | 없음 | P1a |
| P1-T19 schema store v0 | 항목 서식(§3.4, 이름 집합 포함), 세 층, 내리기 규칙(LD-7), key와 commit, 공고화 항목의 읽기 전용과 자식 항목(LD-17) | 왕복 동등(MP-L0-2), 단조 증가(MP-L0-3), 조절의 격리(MP-L0-4) 테스트가 PASS이고, 자식 항목이 부모를 대신해도 부모 텐서가 바뀌지 않는 테스트가 PASS이며, 적재 지연과 store 크기와 상주 용량이 장부에 남는다 | 22 | CPU 서버, GPU 인스턴스 | P1-T08 | 없음 | P1a |
| P1-T20 context switch v0와 되묻기 | §3.5의 판정과 질문 경로(τ_f^q), 응답 틀, 대기 context별 형성 버퍼와 새 항목, 문서의 문단 단위 판정, learner 쪽 고유명 추출기, trace | 세 경우 각각과 빠진 경우(항목 셋 미만, 공고화 항목, 섞여 드는 새 context, 두 context의 문서)의 대본 시나리오가 CLI에서 재현되고, 판정이 관측 state에만 근거한다는 테스트와 세 요소 형식 검사가 PASS다 | 28 | CPU 서버, GPU 인스턴스 | P1-T19, P1-T28(형성 대본, 가장 얇은 경로용 몫) | 없음 | P1a |
| P1-T21 system 1/2 v0(뜻 바뀜, CP-4) | 경우별 계산의 장부(§3.6), 배정 대조의 계산 맞춤(LD-24), (선택) loop 창과 OL-3 | 경우별 계산이 trace와 장부에 일치해 남고, MP-L0-6의 장부 순서 테스트(구성 확인), `mel-fixdepth`와 같은 경로로 비교되는 테스트, `mel-revalloc`·`mel-randalloc`의 평균 FLOPs가 [τ_C] 안이라는 테스트가 PASS다. 품질 이득은 약속하지 않는다 | 12 | CPU 서버, GPU 인스턴스 | P1-T20, SPK-4 | 없음 | P1a(장부) · P1b(나머지) |
| P1-T22 Melete 군 통합과 절제 arm | `--group melete`의 `mel-` arm 전부(새 arm 제안 `mel-randjudge`, `mel-randdelta`, `mel-nostore-cap`, `mel-lexroute`, `mel-revalloc`, `mel-randalloc` 포함) | 모든 `mel-` arm이 `--arm`만 바꿔 같은 CLI로 돌고 P1-T03 정의와 일치하는 테스트가 PASS다 | 24 | CPU 서버, GPU 인스턴스 | P1-T18 ~ T21 | 없음 | P1a(`mel-full`) · P1b(전부) |
| P1-T23 TR-1B 연결: 세 군을 시험대 위에서 | 세 군이 시험대에서 snapshot으로 돌고, 같은 기반의 Transformer arm과 같은 노출의 적응 arm을 새 cohort로 돈다 | dev에서 세 군이 같은 정보 D로 끝까지 돌고, 분량 칸별로 「불가」까지 장부가 채워지며, 정보량 판독의 세 지점이 나온다 | 16 | GPU 인스턴스, CPU 서버 | P1-T22, P1-T30(P1b 몫만) | P0의 시험대 전체, P0-T34(층 S 기준선) | P1a(dev, in·near) · P1b(전부) |
| P1-T24 TR-1A 얇게 | `ft-*-adapt`(주)와 `ft-*`(참고)의 레시피(§4.5), lr sweep, 예산 두 축 | dev pilot의 결과와 장부가 있고 결과에 「공통 checkpoint 위의 추가 학습」 태그와 출발점 태그가 붙는다 | 20 | GPU 인스턴스 | P1-T23, P1-T30 | 없음 | P1b |
| P1-T25 B Schema B1·B2 탐색 | B2 stream의 생성과 세 조건, B1 지표 | 탐색 보고(등급 2 이하)가 있고 「schema가 형성됐다」는 문구가 없다 | 8 | GPU 인스턴스 | P1-T23 | 없음 | P1b |
| P1-T26 ET-0 도구 준비(P2로 옮김을 추천, CP-8) | P1에 남기면 미시 발견 세계의 생성기와 채점기 | 생성기와 채점기의 결정론 재생, 누수 audit 0건, 한 번의 run 기록. 판정 문구가 없다 | 16(P1에 남길 때만) | CPU 서버 | P1-T23 | 없음 | P2로 옮김 추천 |
| P1-T27 기제 spike(새 작업) | SPK-1 ~ SPK-5, SPK-7의 결과와 전환 기록(§6.2), SPK-1 (ii)의 OL-1 메모리·처리량 실측(등록의 단계 2의 첫 일이다. SPK-1이 이 측정 없이 끝나면 §6.2의 「SPK-1이 넘길 칸 없이 끝났을 때의 경로」의 OL-1 기본값(PROPOSAL)을 쓴다), SPK-2의 문자열 라우팅 비교, SPK-3의 총 용량 대조, 재개 시험과 연결 단절 시험. 두 부분이다: ① 장난감 세계 부분(SPK-1부터, 기반 후보 둘. P1-T04의 첫 실측 뒤, 기반 확정 앞) ② 생성기 dev 세계의 반복(기반 확정과 P1-T28의 dev 반복용 몫 뒤). 작업 시간 20h는 두 부분의 합이다 | spike마다 성공·반증·전환이 원장과 문서에 있고, D-83의 증강 단계가 정해지며, OL-1 본 학습의 방식(1차·2차)과 메모리가 실측으로 정해진다. SPK-1이 넘길 칸 없이 끝났으면 §6.2의 「SPK-1이 넘길 칸 없이 끝났을 때의 경로」를 따른다 | 20 | GPU 인스턴스, CPU 서버 | 장난감 세계 부분: P1-T04의 (ㄱ) 첫 실측(기반 확정은 기다리지 않는다). dev 세계 반복: P1-T04의 (ㄴ) 기반 확정, P0-T26의 생성기, P1-T06, P1-T28의 dev 반복용 몫 | 없음 | P1a |
| P1-T28 시험 재료 보강(새 작업) | P0-T26의 생성기가 주는 것(dev 세계, 기본 질문, context 단위 정답 표지, 고유명 점검 자료) 위에 아래를 더한다(§5.5). **dev 반복용 몫(P1a):** 같은·다른 표면 질문 쌍, 이웃 context 쌍, 단서가 어려운 칸과 식별 audit, 진단용 cue span 표지, SPK-1의 dev 세계 반복에 쓰는 묶음(이름만 다른 질문 n개와 서로 다른 정답)과 짝 관계의 재료(§5.5. 작업 시간은 늘 수 있다). **가장 얇은 경로용 몫(P1a):** 형성 대본(섞여 드는 새 context 포함), OL-1 에피소드의 최소. **남은 부분(P1b):** 짝지은 world 목록, OL-1 본 학습과 적응 arm의 에피소드 | 몫마다 결정론 재생, 누수 audit 0건, 표지가 learner 파일에 없다. dev 반복용 몫은 단서가 어려운 조각이 식별 audit을 통과하고, 생성기가 준 context 단위 표지와 이름 목록이 그 조각에서도 맞는다 | 20 | host | P1-T06 | P0-T26. P0의 생성기에 반영하면 이 작업이 줄어든다 | P1a(dev 반복용 몫, 가장 얇은 경로용 몫) · P1b(남은 부분) |
| P1-T29 중간 점검(새 작업) | 가장 얇은 경로의 UJ1 자동 E2E 기록(§8.3), P1a의 종료 gate 기록(UJ0 층 S 회귀, 사용자 승인. 판정용 실행은 시험대 역할이 돌린다. docs/22, PROPOSAL) | §8.3의 통과 조건 | 8 | CPU 서버, GPU 인스턴스 | P1-T04의 (ㄷ) 재측정, P1-T07, T08, T10(두 몫), T11 ~ T13(최소), T17 ~ T23의 최소형, T27, RUN-3 | 없음 | P1a |
| P1-T30 같은 노출의 적응 Transformer arm(새 작업) | `ctx-full-adapt`, `rag-adapt`의 학습기, seed별 adapter, `ft-*-adapt`의 출발점 가중치(§4.10) | 학습 token, train 세계, 학습 파라미터 수가 OL-1과 허용오차 안이라는 장부와, 원능력 probe와 D 없이 묻는 누수 점검(바닥)의 기록이 있다 | 16 | GPU 인스턴스 | P1-T07, P1-T09(같은 예산의 기준), P1-T28(남은 부분) | 없음 | P1b |

### 9.2 순서

0번부터 7번까지가 P1a(MVP 구간, §8.3)이고 8번과 9번이 P1b(증명 구간)다. 이 구분은 D-77 (c)의 추천안(PROPOSAL)이며 작업 번호와 작업 시간의 합은 바꾸지 않는다. 번호 안의 작업은 적힌 순서로 하되, 서로 기대지 않는 일은 겹쳐 할 수 있다. 3번은 host의 일이라 1번, 2번과 겹칠 수 있다.

0. P1-T04의 (ㄱ) 첫 실측(P1a-N2). 앞선 작업이 없다.
1. P1-T27의 장난감 세계 부분(SPK-1부터, 기반 후보 135M과 360M 둘). 기반 확정(P1-T04의 (ㄴ))을 기다리지 않는다(docs/22). SPK-2, SPK-3, SPK-5, SPK-7은 SPK-1이 만든 항목을 쓴다(§6.2).
2. P1-T04의 (ㄴ) 기반 확정. P0-T25의 결과와 SPK-1 첫 부분([criteria.md](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/criteria.md) 5.1절)의 보고를 받는다. 1번의 나머지 확인 실험이 다 끝나지 않아도 된다.
3. P1-T01 ~ T03, P1-T06(P0-T26의 생성기를 받는다), P1-T28의 dev 반복용 몫, 이어서 P1-T28의 가장 얇은 경로용 몫(이 몫은 4번과 겹쳐도 된다).
4. P1-T27의 생성기 dev 세계 반복(기반 확정과 P1-T28의 dev 반복용 몫 뒤), P1-T05(SPK-6), P1-T17을 나란히(P1-T17은 P1-T05의 결과를 받아 마친다). SPK-6은 SPK-1의 dev 반복과 겹치지 않게 직렬로 둔다. 확인 실험(SPK-1 ~ SPK-7)이 끝나면 중간 보고를 낸다.
5. P1-T07, P1-T08, P1-T18, P1-T10의 빠른 상태 몫(T08 뒤. Sleep에 관한 확인은 T18 뒤).
6. P1-T19, P1-T20, P1-T21(장부만), P1-T22(`mel-full`만), P1-T10의 store 몫(T19 뒤), P1-T09(소규모, RUN-3), P1-T23(dev, in·near), P1-T13(source 삭제의 최소형), P1-T11(`fcl diff`), P1-T12(네 arm의 dev 표와 L0 보고), P1-T04의 (ㄷ) 실제 모듈을 붙인 재측정.
7. P1-T29 중간 점검. P1a의 종료 gate다(UJ0 층 S 회귀와 사용자 승인을 더하고 판정용 실행은 시험대 역할이 돌린다. docs/22, PROPOSAL).
8. P1-T28(남은 부분), P1-T21(남은 부분), P1-T09(본 학습), P1-T30, P1-T22(전부), P1-T11·T13(남은 부분), P1-T23(전부), P1-T12(남은 부분), P1-T24, P1-T25, dev pilot(RUN-6, RUN-7).
9. P1-T14 봉인, P1-T15 readout, P1-T16 종료.

주: P1-T21의 완료 판정은 `mel-fixdepth`, `mel-revalloc`, `mel-randalloc`을 쓰는 시험을 요구하는데, 그 arm은 P1-T21에 기대는 P1-T22(전부)가 만든다. 두 작업의 경계는 P1b 상세 계획에서 정한다.

가장 불확실한 작업은 P1-T27의 SPK-1(쓰기가 표면이 다른 질문으로 이어지는가, OL-1의 2차 미분이 GPU 메모리에 드는가), P1-T20(규칙 판정이 dev에서 세 경우를 가르는가), P1-T05와 P1-T18(HOPE 구성요소와 증류 공고화가 소형 기반에서 성립하는가)이다.

### 9.3 기간의 어림

- **작업 시간.** 합은 약 462시간이고 P1-T26을 P2로 옮기면 약 446시간이다(근거 없는 어림). 검토 반영 전(398시간, 382시간)보다 64시간 늘었다: 새 작업 P1-T30(16), 새 arm의 구현(P1-T22 +8), 시험 재료(P1-T28 +8), 판정의 빠진 경우와 공고화 규칙(P1-T20 +4, P1-T19 +2), 계약·harness·개입(P1-T02 +2, P1-T03 +4, P1-T11 +2, P1-T12 +4, P1-T14 +2), 연결과 TR-1A(P1-T23 +4, P1-T24 +4), spike의 실측(P1-T27 +4).
- **기계 시간.** 첫 실측(P1a-N2) 뒤 다시 낸다. 2026-12-03 어림(노트북 기준)은 노트북 약 254시간(기준), host 약 10시간(기준)이었다(§10.1, ESTIMATE).
- **달력.** 2026-12-03 어림(노트북 기준)으로는 작업을 하루 8시간으로 보면 작업 시간만 약 56 ~ 58일이다. 노트북의 학습과 평가 대부분은 밤과 작업 사이에 겹칠 수 있다고 보았다. 겹치지 않는 부분(봉인 뒤의 sealed readout 약 136시간, host 종료 gate 약 8시간)이 달력에 더해진다. 기준 어림은 약 12 ~ 14주였다(근거 없는 어림). 검토 반영 전의 어림(약 10 ~ 12주)보다 늘었다. 새 값은 P1-T04의 첫 실측(P1a-N2) 뒤에 내고 재측정 뒤에 고친다.

### 9.4 범위 절삭 순서

이 절의 결론: 일정이나 계산이 넘치면 아래 순서로 줄인다. 절삭은 봉인 전에만 하고 manifest에 적는다. 줄여도 등급은 오르지 않는다. L0·L1 주장이 쓰는 arm과 등급 3 조건의 대조 arm은 절삭하지 않는다(아래 「절삭하지 않는 것」). docs/09와 다르게 제안하는 것은 「(이 문서)」로 표시했다.

1. P1-T26 ET-0 도구를 P2로 옮긴다. (이 문서) 절삭이 아니라 처음부터 옮기기를 추천한다(CP-8).
2. 선택·진단 arm(`mel-noask`, `mel-oracle`, `np1`, `np2`)을 뺀다. MP-L2-7의 `mel-oracle` 차이와 MP-L2-8의 `mel-noask` 비교가 NOT RUN이 된다.
3. (이 문서) dev에서 정보량 곡선을 세 지점보다 촘촘하게 보는 선택 작업을 하지 않는다. 봉인 판독의 세 지점(MP-L2-12)은 남는다.
4. (이 문서) 기반에서 시작한 TR-1A 참고 arm(`ft-full`, `ft-lora`, `ft-replay`)을 뺀다. 주 비교(`ft-*-adapt`)는 남는다.
5. (이 문서) 적응 arm 가운데 dev-B에서 약한 쪽을 sealed에서 뺀다. MP-L2-2와 MP-L2-3의 주 비교는 dev-B에서 고정한 강한 쪽이라 그대로다. 약한 쪽의 바닥(MP-L2-10)과 정보량(MP-L2-12) 칸이 NOT RUN이 된다.
6. (이 문서) 선택 칸 over4를 열었다면 먼저 닫는다. 기본 계획은 in·near·over2의 세 칸이고 2026-12-03 어림(노트북 기준)의 §10.1 기준(노트북 약 254시간)이 그 값이다. over4를 열면 그 어림에서 약 358시간이 된다.
7. (이 문서) sealed의 렌더링을 하나(관측 조각)로 줄이고 문서 렌더링은 dev에서만 돈다. 세션 수가 절반이 된다.
8. P1-T25 B Schema 탐색을 B1만으로 줄인다.
9. (이 문서) `mel-untrained`를 sealed에서 뺀다(dev의 확인은 남긴다). 이 arm을 쓰는 주장은 L2의 MP-L2-6뿐이고, 그 주장이 NOT RUN이 된다.
10. P1-T24 TR-1A를 `ft-lora-adapt`와 `hope`·`mel-full`로 줄이고, 그래도 넘치면 P2로 옮긴다. MP-L2-5가 줄거나 NOT RUN이 된다.
11. P1-T13 가운데 가장 얇은 경로의 최소형(§8.3)을 뺀 나머지를 P2로 옮긴다(D-06). 최소형은 UJ1 ⑫의 통과 조건이라 절삭하지 않는다.
12. 두 번째 기반을 병행하기로 했다면(D-55) 그것을 P5로 옮긴다.
13. (이 문서) dev-B의 분산이 seed 넷 이상을 요구해도 최소인 셋으로 봉인한다(등급은 2로 유지). 검정력이 모자란 주장은 INCONCLUSIVE가 될 수 있다. D-79 (b)와 함께 쓸 수 없다.
14. (이 문서) 같은 노출을 받은 적응 arm 둘(`ctx-full-adapt`, `rag-adapt`)과 그 학습(P1-T30, RUN-13, RUN-14)을 뺀다. L2의 Transformer 대비 문구(MP-L2-2, MP-L2-3)를 쓰지 못하고, 학습하지 않은 Transformer arm과의 차이만 참고(형식 E)로 낸다. TR-1A의 주 비교 출발점도 없어지므로 TR-1A(MP-L2-5)는 P2로 옮긴다.

**번호의 대응.** 검토 반영 때 번호를 다시 붙였다. 이전 1·2·3·4·5·6·8·9·10·11은 새 1·2·6·7·8·10·9·11·12·13이다. 이전 8은 `mel-untrained`만 남겼다(`mel-alwayswrite`는 절삭하지 않는다). 이전 7(`mel-randjudge`를 dev에서만)은 없앴다. `mel-randjudge`가 MP-L1-4와 MP-L1-6의 대조라서다. 새 항목은 3·4·5·14다.

**절삭하지 않는 것.** docs/09의 목록(MD-1202-H)을 그대로 둔다: 세 군의 E2E, 세 기제 각각의 가장 얇은 형태, 내리기와 올리기의 실제 수행, 되묻기, Sleep 한 번, 같은 기반 TR-1B 비교, 실제 CLI E2E, `hope`·`hope-nosleep`·`mel-nostore`·`mel-noswitch`·`mel-fixdepth`·`mel-nosleep`, 망각과 표면/구조 평가. (이 문서) P1의 목표가 메커니즘의 증명이므로 아래도 절삭하지 않는다.

- L0 전부(MP-L0-1 ~ MP-L0-9)와 L1의 증명 주장(MP-L1-1 ~ MP-L1-9).
- L1 주장이 쓰는 arm과 개입: `mel-full`, `mel-randdelta`(MP-L1-1), `mel-nostore-cap`(MP-L1-3), `mel-lexroute`와 `mel-randjudge`(MP-L1-4, MP-L1-6), `mel-alwayswrite`(MP-L1-5), `replay-only`(MP-L1-8), `mel-revalloc`과 `mel-randalloc`(MP-L1-9), 끼우기·뺌·강제 동화의 개입, 단서가 어려운 칸.
- 등급 3 조건의 대조(D-79 (b), §2.4): 고정 = `mel-randdelta`와 `mel-randjudge`, 무구조 = `mel-nostore-cap`과 `mel-nostore`, 항상-갱신 = `mel-alwayswrite`. `base`는 「갱신 없음」의 참고다.
- source 삭제의 최소형(P1-T13)과 UJ1 ③·⑬의 최소 작업(P1-T11의 `fcl diff`, P1-T12의 네 arm dev 표와 L0 보고).
- 바닥 조건 둘(MP-L2-10). 질문만 더하므로 비용이 작고, 없으면 학습한 군의 이득을 바닥 위의 값으로 셀 수 없다.
- MP-L1-9의 대조(`mel-revalloc`, `mel-randalloc`)를 그래도 빼야 하면 절삭 순서가 아니라 사용자 결정으로 한다. 그때 MP-L1-9는 NOT RUN이고 system 1/2는 「구성 확인만」으로 보고하며 「세 기제의 증명」을 쓰지 못한다(§2.1).

## 10. 계산과 시간

이 절의 결론: 장비가 바뀌었다(USER 2026-12-08의 지시). 학습·평가·쓰기는 GPU 인스턴스, forward와 종료 gate는 CPU 서버에서 한다(일의 배분: 감독 세션 결정(2026-12-23), PROPOSAL). 시간은 첫 실측(P1a-N2) 뒤 다시 낸다. 금액은 쓰지 않는다. 금액은 [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md)가 가진다. 아래의 수치는 2026-12-03 어림(노트북 기준)이고 지우지 않았다(ESTIMATE, NOT RUN). 그날의 결론은 「기본 계획은 노트북 GPU와 host CPU만 쓰고 클라우드 비용이 없다(클라우드 비용 0)」였다. 분량 칸 in·near·over2로 셀 때 노트북 점유는 기준 약 254시간(낮게 약 75, 높게 약 1,390), host는 기준 약 10시간(낮게 약 7, 높게 약 22)이었다. over4를 더하면 노트북은 기준 약 358시간이었다. 가장 큰 몫은 sealed 평가였다. 검토 반영 전의 판(노트북 약 140시간, host 약 34시간)보다 노트북은 늘었고(새 arm과 개입의 질문 배수, 같은 노출의 적응 arm, OL-1 2차 미분 처리량의 보정) host는 줄었다(종료 gate를 이 계획의 host 처리량으로 다시 셈).

### 10.1 벽시계 어림

**2026-12-03 어림(노트북 기준).** 아래의 식, 매개변수 표, 결과 표는 2026-12-23의 장비 변경 전 가정(노트북 GPU와 host CPU)에서 낸 것이다. 여기의 「host」는 당시 개발 host의 CPU이고 지금 그 자리는 CPU 서버다. 「노트북」 행은 GPU 인스턴스의 첫 실측(P1a-N2) 뒤 다시 낸다.

**세션 시간의 식.** 학습 군의 세션 하나는 투입, 질문, Sleep의 합이다. 개입과 바닥은 세션을 새로 돌리지 않고 질문을 더한다. 식은 계산 스크립트로 계산했다(ESTIMATE).

```text
t_fwd(n)           = t_l + n × t_tok                     # 짧은 입력의 forward 1회(고정 비용 + token 비용)
투입(Melete)       = 조각 수 × [ (1 + E[검증] + E[검사]) × t_fwd(n)
                                 + p_조절 × k_w × (t_fwd(n) + t_w)
                                 + p_형성 × (n_f / m) × (t_fwd(m × n) + t_w)
                                 + p_형성 × 16 × t_l ]
                     E[검증] = p_동화 × 1 + (1 − p_동화) × 3,  E[검사] = 1 − p_동화
투입(hope)         = 조각 수 × k_w × (t_fwd(n) + t_w)
질문(정규)         = 문항 수 × (t_fwd(n_q) + k_q × (t_fwd(n_q) + 16 × t_l)) / q_batch
질문(강제)         = 문항 수 × (t_fwd(n_q) + 16 × t_l) / q_batch      # 한 항목을 강제로 올리거나 hope
Sleep              = Σ_칸 ( sleep_ep × D_칸 × 1.5 / r_학습 + 0.1 × D_칸 × t_l / 16 )
세션(mel-full)     = 투입(Melete) + 7 × 질문(정규) + 7 × 질문(강제) + 2 × Sleep
세션(hope)         = 투입(hope) + 4 × 질문(강제) + Sleep
세션(다른 mel arm) = 투입(Melete) + 질문(정규) + Sleep                  # 열둘
부가 stream        = (0.25 × 3 + 1.0 × 0.5 + 0.25 × 0.1) × 세션(다른 mel arm)
벽시계             = world × 렌더링 2 × seed 3 × (세션 14종의 합 + 부가 stream) / 동시 process p
```

| 매개변수 | 낮게 / 기준 / 높게 | 출처 |
|---|---|---|
| t_l(forward 한 번의 고정 비용, batch 1) | 10 / 20 / 35 ms | base-env-compute.md E8-2의 decode 시간 |
| t_tok(token당 prefill) | 1/6000 / 1/3000 / 1/1500 s | base-env-compute.md E8-2 |
| t_w(쓰기 step의 추가분) | 25 / 60 / 150 ms | base-env-compute.md E8-2 |
| q_batch | 12 / 4 / 1 | base-env-compute.md E8-2 |
| sleep_ep | 2 / 5 / 15 | base-env-compute.md E8-2(근거 없는 어림) |
| r_학습(Sleep 증류의 학습 token/s) | 53.2K / 31.9K / 17.0K | base-env-compute.md E3-3(LoRA, 135M) |
| 동시 process p | 6 / 4 / 2 | 근거 없는 어림(P1-T04의 첫 실측이 재고 재측정에서 다시 본다) |
| 조각 n, 질문 n_q | 50 token, 120 token | 근거 없는 어림 |
| 질문당 올리는 후보 k_q | 1 / 1.5 / 3 | 근거 없는 어림(단계식) |
| 경우 비율(동화, 조절, 형성) | 0.275, 0.575, 0.15 | data-spec.md 6.4 목표 범위의 가운데 |
| k_w, n_f, m | 3, 10, 3 | §4.2 |
| OL-1 처리량 | 1차 근사 33.1K / 2차 미분 3.7K / 2차 미분 1.0K token/s | base-env-compute.md E8-1의 실효 값(1차 43.0K / 16.8K / 4.5K, 2차 34.9K / 11.2K / 3.0K)을 1차는 1.3, 2차는 3으로 나눴다(근거 없는 어림, 아래 OL-1 항목). SPK-1 (ii)가 잰다 |
| 적응 arm의 학습 처리량 | r_학습 × 0.6 | 긴 context 계수 0.6(근거 없는 어림) |

첫 실측(24GB 급 GPU 한 대, 2026-12-29, fp32)의 값이다. 출처는 [n2_first_measurement.md](/home/jimmy/repos/full-continual-learning/experiments/p1/n2_first_measurement.md)다. 위의 표는 2026-12-03의 어림 그대로이고, 아래의 결과 표는 첫 실측 값으로 다시 셈하지 않았다.

| 매개변수 | 첫 실측 값(135M / 360M) | 어느 측정 |
|---|---|---|
| t_l | 34.37 / 36.06 ms | M3(batch 1) |
| t_tok | 0.002043 / 0.01039 ms | M3(batch 1) |
| t_w | 73.56 / 78.35 ms | M4(쓰기 step 1번 − 같은 길이의 forward) |
| 동시 process p | 12 / 8 | M5가 고른 p. 135M의 p = 12는 CPU 한도에 걸린 값이고, 360M의 p = 12는 OOM이다 |
| OL-1 처리량, 2차 미분 | 325.1 / 304.8 token/s | M6(조각 3개 에피소드, eager) |
| OL-1 처리량, 1차 근사 | 756.3 / 715.6 token/s | M6(조각 3개 에피소드, sdpa) |

- **세션 하나(135M, in·near·over2).** 다른 `mel-` arm의 세션은 1.2 / 2.9 / 10.5분, `hope` 세션(질문 4배)은 0.9 / 2.6 / 10.6분, `mel-full` 세션(질문 14배와 Sleep 둘)은 1.8 / 6.8 / 52.5분이다. (world, 렌더링, seed) 하나에 세션 14종과 부가 stream을 합치면 18.8 / 47.8 / 202.9분이다.
- **OL-1.** base-env-compute.md E3-3과 E8-1의 2차 미분 처리량(135M 기준 11.2K token/s)은 모듈 학습의 어림이고, 안쪽 갱신을 통과하는 2차 미분의 상한이 아니다. 안쪽 3 step을 펼친 2차 역전파는 token당 약 36 N_eff, 모듈 학습의 어림은 약 12 N_eff로 보고 약 3배 느린 3.7K token/s로 셌다(근거 없는 어림). 그러면 seed 셋 × 1.5억 token이 약 33.5시간이다. 1차 근사(E8-1 값 ÷ 1.3, 12.9K token/s)면 약 9.7시간이다. 메모리도 같은 이유로 상한이 아니다(§10.2). 이 처리량과 메모리의 실측(P1-T04의 첫 실측, SPK-1 (ii))이 본 학습(RUN-5)의 전제다.

| 항목 | 낮게 | 기준 | 높게 | 식과 근거 |
|---|---|---|---|---|
| 기제 spike(RUN-1, RUN-2) | 27 | 49 | 98 | mechanisms.md 10.2의 합 약 20시간 + SPK-6·SPK-7 + 생성기 세계에서의 반복 + SPK-1 (ii)의 OL-1 실측, SPK-2의 문자열 라우팅, SPK-3의 총 용량 대조(근거 없는 어림) |
| OL-1 소규모(RUN-3) | 0.4 | 3.7 | 13.9 | 5천만 token, seed 1. 낮게는 1차 근사, 기준과 높게는 보정한 2차 미분 처리량 |
| OL-1 본 학습(RUN-5) | 1.3 | 33.5 | 112 | seed 셋 × 1.5억 token ÷ 3.7K token/s. 높게는 5억 token, 낮게는 5천만 token 1차 근사 |
| 적응 arm 학습(RUN-13) | 2.6 | 13.1 | 43.5 | arm 2 × seed 3 × OL-1과 같은 token ÷ (r_학습 × 0.6) |
| dev pilot(RUN-6, RUN-7) | 5.2 | 18.9 | 147 | dev 20 world × 렌더링 2 × 세션 14종 × 2회와 부가 stream, TR-1A lr sweep(출발점 둘) |
| sealed 학습 군(RUN-8, RUN-15) | 25 | 96 | 812 | 80 world(자리표시) × 렌더링 2 × seed 3 × 세션 14종 = 6,720 세션과 부가 stream |
| 학습하지 않은 Transformer arm(RUN-9) | 2 | 6 | 20 | P0 층 S 행렬을 세계 수의 비율로 환산(근거 없는 어림) |
| 적응 arm 평가(RUN-14) | 5.0 | 15.1 | 50.4 | RUN-9의 arm당 시간 × arm 2 × seed 3 × 2.1(정규와 바닥 둘, 근거 없는 어림) |
| TR-1A(RUN-10) | 5.4 | 16.6 | 87.2 | 40 world × 칸 3 × 방법 6 × seed 3, 30 epoch까지 한 번 학습하고 네 번 평가. 출발점 둘이라 이전 판의 2배 |
| B1·B2(RUN-11) | 0.7 | 2.5 | 7 | world당 짧은 stream 셋 |
| 노트북 합 | 75 | 254 | 1,390 | 위 행의 합. 분량 칸 in·near·over2 |
| 노트북 합(over4를 더할 때) | 104 | 358 | 2,130 | RUN-6, RUN-8, RUN-15의 평가 몫을 늘림 |
| host: 중간 점검(RUN-4) | 1.3 | 2.0 | 4.3 | dev 2 world × UJ1(`base`, `ctx-full`, `hope`, `mel-full`), 아래 host 식 |
| host: 종료 gate(RUN-12) | 5.5 | 8.4 | 17.7 | UJ0 층 S 몫 2.5 / 3.8 / 7.6(docs/18 §8.4의 값, `agent` 제외) + UJ1 몫 2.9 / 4.4 / 9.6(아래 host 식) + 재현 절차 확인 0.2 / 0.2 / 0.5 |
| host 합 | 6.8 | 10.4 | 22.0 | 위 두 행의 합. `agent`를 열면 UJ0 몫이 5.0 / 7.5 / 15.0이 되어 약 9.3 / 14.1 / 29.4다 |

**host 시간의 식 (근거 없는 어림).** 종료 gate는 두 몫의 합이다. UJ0 층 S 몫은 P0 상세 계획의 값을 쓴다(docs/18 §8.4: 층 S gate 1회는 `agent`를 제외한 핵심 arm이 중간 약 3.8시간, 낙관 2.5 ~ 비관 7.6). UJ1 몫은 이 계획의 host 처리량으로 센다. runtime이 test-time 쓰기를 하므로 host의 backend는 HF PyTorch CPU다.

```text
h_fwd(n)           = h_l + n × h_tok
host 쓰기 step     = 3 × h_fwd(n)                                     # 역전파 약 2배
UJ1(Melete arm)    = 2 × 조각 수 × [ (1 + E[검증] + E[검사]) × h_fwd(n)
                                     + p_조절 × k_w × 3 × h_fwd(n)
                                     + p_형성 × (n_f / m) × 3 × h_fwd(m × n) + p_형성 × 16 × h_l ]
                     + 6 × 75 × ((1 + 3) × h_fwd(n_q) + 16 × h_l)       # 질문 패스 6, 후보 검증 셋까지
                     + sleep_ep × D × 1.5 / r_host
UJ1(hope)          = 2 × 조각 수 × k_w × 3 × h_fwd(n) + 6 × 75 × (h_fwd(n_q) + 16 × h_l) + Sleep
UJ1(Transformer)   = 6 × 75 × (h_fwd(c + n_q) + 16 × h_l)               # c = 0, 문항별 context 평균 5,128, 검색 1,024
RUN-12             = UJ0 층 S + Σ_arm UJ1 + UJ1(mel-full) 1회(재현 절차 확인)
RUN-4              = 2 world × Σ_{base, ctx-full, hope, mel-full} UJ1
```

| 매개변수 | 낮게 / 기준 / 높게 | 출처 |
|---|---|---|
| h_l(forward 한 번의 고정 비용) | 27 / 40 / 80 ms | base-env-compute.md E4-3의 135M HF CPU decode 25 token/s. 범위는 E4-3처럼 속도 × 1.5 / × 0.5 |
| h_tok(token당 prefill) | 1/2250 / 1/1500 / 1/750 s | E4-3의 prefill 1,500 token/s, 같은 범위 |
| r_host(host Sleep 학습 token/s) | 1,300 / 880 / 440 | mechanisms.md 3.4의 host 쓰기 step 0.29초(256 token), 같은 범위 |
| UJ1 한 번의 규모 | dev world 하나, 렌더링 하나, in·near(D 6,963 token, 조각 139), 문항 75(28 + 47), 투입 2회(②와 ⑫의 재투입), 질문 패스 6, Sleep 1회 | 근거 없는 어림 |
| UJ1 arm | 학습 군 열넷과 Transformer 넷(`base`, `ctx-full`, `ctx-full-adapt`, `rag-adapt`) | §8.4 |
| prefix 재사용 | 없음(문항마다 context를 다시 prefill) | 보수적 가정. 같은 CLI·session 프로토콜의 동등성 문제 때문(base-env-compute.md E4-4) |

- **arm 하나의 UJ1(기준).** Melete arm 약 14분, `hope` 약 10분, `ctx-full` 계열 약 31분, `base` 약 6분, 검색 계열 약 11분이다.
- **이전 판의 참고값.** 검토 반영 전의 host 합(20 / 34 / 65시간)은 docs/15 2026-12-02판의 host P1 종료 gate(P10 / P50 / P90 = 19.1 / 31.2 / 56.8시간)를 옮긴 값이다. 그 값의 UJ0 회귀 몫은 8B 층과 1.7B 층이 들어 있던 P0 gate(중간 약 28.6시간)에서 왔다(docs/18 §8.4). 이제는 참고로만 둔다.
- **「높게」 열.** 모든 가정을 나쁜 쪽으로 겹친 값이다. 현실적 상한이 아니다(base-env-compute.md E8과 같은 읽기).
- **가장 민감한 가정.** forward 한 번의 고정 비용(t_l)과 동시 process 수(p), 조각의 길이, GPU 인스턴스의 유효 처리량(2026-12-03 어림(노트북 기준)에서 노트북의 유효 TFLOPS였던 자리), 학습 token 수, OL-1 2차 미분의 실제 처리량이다. GPU 인스턴스의 유효 처리량은 첫 실측(P1a-N2)과 SPK-1 (ii)가 잰다. 나머지는 P1-T04(시점은 §9.1)와 SPK-1 (ii)가 잰다.
- **이전 어림과의 차이.** base-env-compute.md E8(노트북 기준 약 57시간)과 docs/15 §6.5의 노트북 대안(P50 약 87.4시간)은 checkpoint 묶음 여섯 개를 seed마다 학습한다는 전제가 섞여 있다. 이 계획은 seed마다 checkpoint 하나를 모든 학습 arm이 공유한다. 대신 단계식 검증의 계산, 세션 14종 × seed 3 × 렌더링 2, 개입과 바닥의 질문 배수, 같은 노출의 적응 arm, OL-1 2차 미분의 처리량 보정을 넣었다. 검토 반영 전의 판(노트북 약 140시간)은 arm 10만 세고 개입의 질문 배수와 `replay-only`, `mel-oracle`, `mel-noask`를 빠뜨렸다.

### 10.2 메모리 적합성

아래 메모리 값은 모델과 방식에 대한 어림이다. 「들어간다」, 「여유가 크다」의 판단은 2026-12-03의 12GB 기준(노트북)이고 GPU 인스턴스의 peak는 P1-T04의 첫 실측(P1a-N2)과 실제 모듈을 붙인 재측정이 잰다.

| 작업 | 135M | 360M | 판단 |
|---|---|---|---|
| OL-1, 2차 미분, 에피소드 1K token | 약 2.5GB. 펼친 2차 역전파면 11GB 근처일 수 있다 | 약 4.0GB. 같은 주의 | 모른다. base-env-compute.md E3-2의 값은 모듈 학습을 잰 것이고 안쪽 갱신을 통과하는 2차 미분의 상한이 아니다. SPK-1 (ii)에서 재고, GPU 메모리를 넘으면 1차 근사, 짧은 에피소드, gradient checkpointing 순으로 줄인다(RSK-16). 첫 실측 M6(24GB 급, 2차 미분, 조각 3개 에피소드 896 token, fp32)의 peak 할당 / 예약은 135M 10.20 / 10.70 GiB, 360M 16.80 / 17.59 GiB이고 둘 다 들어간다. 이 값은 SPK-1 (ii)의 측정을 대신하지 않는다 |
| runtime 추론(기반 bf16 + 상주 slot K_res개 + KV) | 0.27GB + 1.0MB × K_res | 0.72GB + 1.8MB × K_res | 여유가 크다 |
| Sleep 증류(LoRA꼴 학습, 2K token) | 약 3.0GB | 약 4.5GB | 들어간다(E3-2의 LoRA 값) |
| TR-1A `ft-full`(4K token) | 6.5GB(checkpointing 4.1GB) | 12.6GB(checkpointing 8.3GB) | 360M은 checkpointing이 필요하다 |
| TR-1A `ft-lora`(4K token) | 4.4GB | 7.0GB | 들어간다 |
| 적응 arm 학습(rank 6 LoRA, 긴 context 4K ~ 8K token) | 4K에서 `ft-lora`와 비슷한 약 4.4GB, 8K면 약 2배(근거 없는 어림) | 4K에서 약 7.0GB, 8K면 checkpointing이 필요할 수 있다 | P1-T04의 기반 확정(§9.1의 (ㄴ))에서 잰다 |
| 선택 NMM 학습(긴 sequence) | 측정 필요 | 측정 필요 | NMM을 넣을 때만 P1-T04의 재측정에서 잰다 |
| 동시 process p개 | p × 위의 값 | p × 위의 값 | p는 P1-T04의 첫 실측에서 정하고 재측정에서 다시 본다 |
| host의 내린 것 층(2026-12-03 host 기준. CPU 서버는 따로 잰다) | RAM 27GB 가운데 가용 약 20GB. 1GB면 135M 항목 약 1,000개 | 1GB면 약 550개 | 충분하다(mechanisms.md 9.1) |

### 10.3 1.7B급 기반은 비용의 문제

2026-12-03 판의 이 절(「클라우드가 필요한 경우」)은 모든 실행이 GPU 인스턴스와 CPU 서버에서 도는 지금은 뜻이 없다. 1.7B급 기반은 메모리가 아니라 비용의 문제다.

- **1.7B급으로 올릴 때(D-55 (c)).** 2026-12-03 어림(노트북 기준)으로는 모듈 학습이 2K token에서 12GB 근처이고 전체 미세조정이 불가했다(base-env-compute.md E3-2, E9). GPU 인스턴스에서는 메모리 대신 시간당 값과 시간이 늘어난다. SPK-1이 135M과 360M 모두에서 반증될 때의 전환이고 사용자 결정이다.
- **(2026-12-03 판, 적용하지 않음) 노트북 점유가 승인한 시간 상한을 넘을 때(D-04, D-82).** 같은 135M 학습을 24GB급에서 돌린다. 속도 이득은 근거 없는 어림이다. 지금은 노트북을 쓰지 않고 인스턴스의 자동 종료와 승인한 비용 상한으로 관리한다(§7.8).
- **360M에서 2차 미분과 8K sequence와 k = 4(18.3GB).** 이 계획의 OL-1 에피소드는 약 1K token이라 이 조건에 해당하지 않는다(ESTIMATE). NMM을 넣으면(D-85 (b)) 다시 본다.
- **금액.** docs/15가 가진다. docs/15 §6.5의 P1 항목은 checkpoint 묶음 여섯과 Sleep의 RL 단계를 센다. 이 계획의 전제(seed마다 checkpoint 하나, Sleep은 증류만)로 다시 세야 한다.

## 11. 위험과 전환 조건

이 절의 결론: 가장 큰 위험 셋은 쓰기가 표면이 다른 질문으로 이어지지 않는 것(RSK-1), 판정 신호가 이웃 context를 가르지 못하는 것(RSK-2), 소형 기반이 근거만 주어도 과제 칸을 풀지 못하는 것(RSK-6)이다. 셋 모두 P1의 앞쪽(기제 spike와 P0의 기반 선택 spike)에서 가장 싸게 확인한다. RSK-1 ~ RSK-5는 mechanisms.md 10.2의 위험한 가정 다섯을 순서대로 옮겼고 RSK-6부터는 이 문서가 더했다. RSK-14 ~ RSK-17은 2026-12-03의 독립 기술 검토를 반영하며 더했다.

| 위험 | 근거(문헌 위치) | 조기 신호 | 전환 |
|---|---|---|---|
| RSK-1 몇 step의 쓰기가 표면이 다른 질문으로 이어지지 않는다 | 문장을 그대로 쓰면 일반화가 약하다(SEAL Table 2: +0.8pp). 증강 뒤에만 크게 오른다(Physics of LM Fig 3). 소형 모델의 자기 증강은 약하다. 1B 미만의 test-time 쓰기 보고는 perplexity 수준뿐이다(mechanisms.md 3.2, 10.2, 본문 일부) | SPK-1의 ρ가 모든 증강 단계에서 [자리표시] 미만이다. dev에서 MP-L1-1의 맞는 항목이 비움과 같다 | D-83의 단계, 360M, 대안(활성 희소 갱신, KV prefix), 기반 상향(1.7B, 비용의 문제, 사용자 결정) 순. 이 위험이 풀리기 전에는 store와 context switch의 L1 주장을 판정할 수 없다 |
| RSK-2 판정 신호가 이웃 context를 가르지 못하거나 이름 문자열 일치를 넘지 못한다 | 같은 영역·다른 내용에서 embedding 거리의 AUROC가 0.550이다(UPP Table 2, mechanisms.md 4.5). 소형에서 손실 신호의 분리도 보고는 찾지 못했다. 관측 조각의 머리글에 장소 이름이 있어 찾기가 문자열 일치로 풀릴 수 있다(data-spec.md 6.5의 new-name-rule) | SPK-2의 이웃 AUROC가 [자리표시] 근처. 글자 규칙 baseline이 0.8 이상(data-spec.md 6.5). 단서가 어려운 조각에서 문자열 라우팅과 같다 | 손실 검증만 쓰기, learner 쪽 고유명 추출기를 key에 더하기(LD-22), 판정의 한계 명시와 `mel-oracle` 중심 보고. MP-L1-4가 FAIL이면 찾기 주장을 하지 않는다(§2.5). 학습된 판정은 P3 |
| RSK-6 소형 기반이 근거 조각만 주어도 많은 칸을 풀지 못한다 | SmolLM2-135M-Instruct 카드의 IFEval 29.9, GSM8K 1.4(공개 페이지). 소형 모델의 긴 context 평가 보고가 없다(data-spec.md 5.7, 13.1) | P0 기반 선택 spike의 천장 시험, 천장 gate를 통과하지 못한 칸의 비율 | 평가 방식(선택 모드), 규칙 진술 변형, 360M, 1.7B(비용의 문제, §10.3) 순. 줄어든 헤드라인은 결과가 아니라 설계의 상한으로 적는다 |
| RSK-3 떼어 저장이 한 변화량에 누적하는 것보다 낫지 않다 | 0.5B에서 한 adapter에 누적하면 무너지고 context별 adapter는 유지된다(CDM Table 1·2). 상대 규모와 쓰기 압력이 달라 같아질 수 있다(mechanisms.md 10.2) | SPK-3에서 누적이 분리의 [자리표시] 이상 | 쓰기 압력을 올린 재시험. 그래도 같으면 store 이득을 주장하지 않는다(MP-L1-3 FAIL로 처리) |
| RSK-4 감쇠 loop 창이 해롭다 | 감쇠 없는 loop는 무너지고(TFL 부록 G.1), 창이 크면 나빠지며(TFL Table 2), 135M에서 MoR은 vanilla보다 나쁘다(MoR Table 9) | SPK-4의 모든 창에서 perplexity 악화 | loop 창을 뺀다. 계산 순서는 검증과 쓰기 step으로만 만든다 |
| RSK-5 설명 이득과 잔여 놀람이 동화와 조절을 가르지 못한다 | 문헌의 신호는 3B 이상에서 보고됐다. 놀람 상한의 근거는 신경과학의 유추뿐이다(mechanisms.md 10.2) | SPK-5의 동화/조절 AUROC가 [자리표시] 근처 | 놀람 상한 삭제, 정합 신호만으로 판정하는 새 candidate, MP-L1-4와 MP-L2-7의 해석 상한 |
| RSK-7 빠른 가중치만이 D의 통로일 때 회수가 낮다 | NMM이 유일한 장거리 경로일 때 single needle이 최대 4.7%다(Titan-Llama 부록 C.1 Table 4, hope-sleep-sources.md B5-7, 본문 전체) | SPK-6과 SPK-1에서 D가 context에 없는 회수 질문의 정답률 | NMM을 넣지 않는다(D-85 (a)). 최근 창 변형을 dev에서만 탐색한다(LD-4, §12.1의 설계 기본값). 회수에 관한 주장의 범위를 줄인다 |
| RSK-8 증류가 공고화를 못 하거나 원능력을 깎는다 | Sleep 논문 Table 3에서 지식 주입 효과의 대부분이 Dreaming에서 나온다. 원능력을 재는 지표가 논문에 없다(hope-sleep-sources.md B4-5, B4-8). 고정 rank의 병합은 손실이 크다(mechanisms.md 7.2) | SPK-7의 R_c, 일반 글 perplexity와 KL | KL 무게와 교차 replay를 늘려 재시험, Sleep을 「공고화 없음」으로 기록, D-85 (c)는 P2 이후 |
| RSK-9 바깥 loop가 학습 세계의 틀에 맞춰진다 | 같은 family의 train 세계로 배운다(hope-sleep-sources.md B8-6, data-spec.md 7.2) | train과 dev(다른 문장 틀) 사이의 정답률 격차 | 문구의 상한(「이 family의 새 세계」), 학습 문장 틀의 다양화 |
| RSK-10 원격 인스턴스의 중단(접속 끊김, 조기 종료)이 학습과 평가를 멈추거나, 종료되지 않은 인스턴스가 비용을 쌓는다. 2026-12-03 판의 이 위험은 노트북의 가용성(연결 끊김, 열 제한, 절전)이었다 | 인스턴스를 종료하면 그 디스크의 산출물이 사라질 수 있다. 2026-12-03의 근거는 WSL 유휴 종료와 노트북 GPU의 지속 부하 클럭 하락(base-env-compute.md E6, 2차 출처)이었다 | 재개 시험의 실패, 회수하지 못한 산출물, 종료 확인에서 남은 인스턴스 | 단위 재개, 주기 회수, 자동 종료와 종료 확인(§7.8), D-04 |
| RSK-11 평가 시간이 어림보다 크다 | 호출의 고정 비용이 지배한다(§10.1, base-env-compute.md E8-5) | P1-T04의 실측 | 절삭 순서(over4, 렌더링, arm 부분집합), 세계 수는 분산으로, 세션 병렬(D-74) |
| RSK-12 되묻기가 과도하거나 부족하다 | docs/09 §7의 「되묻기가 과도하다」 행 | dev의 불필요한 되묻기율과 ask recall | dev에서만 임계를 다시 정하고 새 manifest로 봉인. `mel-noask`와 비교 |
| RSK-13 D-79 (b)의 등급 3 조건을 채우지 못한다 | 등급 3은 충분한 seed와 독립 검토를 요구한다(docs/09 §3) | pilot 분산으로 계산한 세계 수와 seed가 시간 예산을 넘거나, 검토자가 없다 | 그 주장은 등급 2로 보고한다(D-79 (a)로 물러남) |
| RSK-14 학습한 군만 과제 family로 학습해 비교가 오염된다 | 학습한 군은 OL-1에서 같은 생성기의 train 세계로 질문-답 감독을 받는다. F2의 규칙은 모든 세계에서 같고(data-spec.md 3.3) 값 어휘는 분할 사이에 공유된다(data-spec.md 7.1). 학습하지 않은 Transformer arm에는 이런 노출이 없다 | 바닥 조건(MP-L2-10)이 chance보다 높다. 학습된 checkpoint의 누수 점검에서 D 없이 푸는 칸이 있다 | 같은 노출을 받은 적응 arm을 주 비교로 둔다(LD-25). 이득은 바닥 위의 값으로 보고한다(LD-23). 바닥이 높은 칸은 봉인 전에 헤드라인에서 뺀다. 그래도 차이가 바닥 안이면 효용을 주장하지 않는다 |
| RSK-15 정답 표지의 단위와 store의 단위가 어긋난다 | 생성기의 표지는 규칙표(schema) 단위이고(data-spec.md 6.2) v0의 store는 context 단위다 | context 단위 표지와 schema 단위 표지로 낸 판정 macro-F1의 차이가 크다. 새 context의 둘째부터 m째 조각에서 판정이 흔들린다 | P1은 context 단위 표지로만 채점하고 보정한다(LD-21). 구조 단위의 묶기는 뒤 phase로 미루고 §1.5에 한계로 적는다 |
| RSK-16 OL-1의 2차 미분이 고른 GPU의 메모리에 들지 않거나 어림보다 느리다 | base-env-compute.md E3-2·E8-1의 값은 모듈 학습의 어림이고 안쪽 갱신을 통과하는 2차 미분이 아니다. 펼친 2차 역전파는 약 3배다(근거 없는 어림). 첫 실측 M6의 2차 미분(조각 3개 에피소드)은 24GB 급에 들어간다: peak 예약이 135M 10.70 GiB, 360M 17.59 GiB이고 처리량은 325.1, 304.8 token/s다 | SPK-1 (ii)의 메모리 실측이 [자리표시]를 넘거나(2026-12-03 판의 자리표시는 노트북 기준 10GB) 처리량이 [자리표시] 아래다 | 1차 근사, 짧은 에피소드, gradient checkpointing, 안쪽 step 수 줄이기 순. 바꾼 방식은 재현 수준 태그의 grad에 적는다 |
| RSK-17 단서가 어려운 칸이 식별 가능한 조각을 충분히 남기지 못하거나 기반이 풀지 못한다 | 이름을 지우면 관계만 남고, 같은 규칙표의 context(iso)는 관계로도 가를 수 없다(data-spec.md 6.2). 소형 기반의 관계 추론은 약할 수 있다(RSK-6) | dev에서 식별 audit을 통과한 조각이 [자리표시]보다 적거나, 그 칸의 천장(근거 조각을 준 기반)이 낮다 | 단서가 어려운 조각의 비율을 올리거나 F1의 규칙표가 덜 겹치게 만든다(생성기 변경은 새 manifest). 그래도 모자라면 MP-L1-4를 INCONCLUSIVE로 보고하고 찾기 주장을 하지 않는다 |

## 12. 결정 후보와 가정

이 절의 결론: 이 문서는 사용자 결정 후보 넷(D-79, D-83, D-84, D-85)을 새로 올린다. 추천은 결정이 아니다. 기존 결정 열일곱에 주는 영향은 §12.2에, 가정이 바뀌면 달라지는 곳은 §12.3에 있다. 결정 번호를 붙이지 않은 설계 기본값 둘은 §12.1의 끝에 있다.

### 12.1 새 결정 후보

| ID | 결정 | 선택지 | 추천 | 비용 발생 | 결정자 | 정의 |
|---|---|---|---|---|---|---|
| D-79 | P1의 증명 수준: L1을 어느 등급으로 판정하나 | (a) L1을 등급 2 안의 인과 판정으로 둔다. 사전 명세와 봉인 readout은 하되 등급 3의 나머지 조건은 P2 (b) L1의 핵심 주장 몇 개(MP-L1-1, MP-L1-3, MP-L1-4)에 주장 단위로 등급 3을 시도한다. 대조는 고정 = `mel-randdelta`(내용)와 `mel-randjudge`(판정), 무구조 = `mel-nostore-cap`과 `mel-nostore`, 항상-갱신 = `mel-alwayswrite`이고(쓰기가 없는 `base`는 「갱신 없음」의 참고), 예산 허용오차는 검사 축 둘(쓰기 수, FLOPs), 구간은 세계와 seed의 두 층 bootstrap이다 | (b). 사용자가 「일단 P0, P1까지 해서 메커니즘의 증명을 해야할듯해」라고 했고(등급을 말한 것은 아니다), 지어낸 세계는 새 cohort를 만드는 비용이 거의 없고, 시험 재료가 이미 구조 family 둘을 쓴다. 문구는 등급 3의 한정 확증까지다 | (b)는 독립 검토의 사람 시간과, 세계·seed가 늘 때의 평가 시간(RUN-8은 세계 수와 seed 수에 비례한다) | 사용자 | 이 문서 §2.4. (b)를 고르면 docs/09 §3과 §5 P1을 고친다(CP-6, CP-7, CP-24) |
| D-83 | 쓰기 증강의 방침 | (a) 이 계획의 순서: 증강 없이 OL-1의 쓰기, 템플릿 지식이 없는 일반 증강, 템플릿 지식을 쓰는 규칙 증강. 마지막 단계에서만 넘으면 문구 상한 (b) 조사 기록의 권고대로 규칙 증강을 기본 (c) 증강 없이만, 실패하면 기반 상향 | (a). 규칙 증강은 학습자가 생성기의 템플릿 지식을 빌리는 것이라 기제의 주장을 약하게 한다. 순서를 미리 정하므로 사후 선택이 아니다 | 없음(spike 안의 계산). (c)는 기반 상향 때의 계산 비용 | 사용자 | 이 문서 §4.8 |
| D-84 | system 1/2에서 깊이를 줄이는 시점 | (a) v0는 어려울수록 계산을 더 쓰는 순서만 보이고 깊이 줄이기는 P2 (b) P1에 얕은 출구 adapter를 학습해 동화의 깊이를 실제로 줄이는 시도를 더한다 | (a)와 작은 spike(SPK-4의 탐색: 학습 없는 층별 출구의 KL과 정답률). 학습 없는 조기 종료는 소형에서 무너지고 학습된 깊이 개조는 10^9 ~ 10^10 token급이다 | (b)는 출구 학습과 평가의 계산(미추정) | 사용자 | 이 문서 §3.6. 원문의 「depth도 적고」를 v0가 구현하지 않음을 밝힌다. 어느 쪽이든 P1은 같은 평균 계산의 거꾸로·무작위 배정 대조(MP-L1-9)로 배정의 기여를 시험하고, 통과하지 못하면 system 1/2를 「구성 확인만」으로 보고한다 |
| D-85 | HOPE(Sleep) 군의 구성 | (a) 기본 구성: 가장 느린 수준(기반 FFN), 빠른 수준(전 층 down-proj rank 8 가지), Sleep[KS 증류만]. NMM과 중간 수준은 SPK-6 뒤 선택 (b) NMM을 처음부터 포함 (c) Dreaming까지 | (a). 원 논문의 pretrained 실험은 attention 유지형뿐이고, NMM만이 통로일 때 회수가 낮다는 보고가 있으며, Dreaming은 RL이라 크다 | (b)는 NMM 학습(OL-2)과 긴 sequence의 메모리. (c)는 SEAL식 RL(미추정) | 사용자 | 이 문서 §3.3 |

**결정 번호를 따로 붙이지 않은 설계 기본값.** 아래 둘은 이 계획이 정한 기본값이고 사용자가 바꿀 수 있다.

| 설계 기본값 | 내용 | 다르게 할 때 |
|---|---|---|
| 참고 층과 나란히 놓는 표 | P1은 구독 agent 제품(층 R)을 다시 돌리지 않는다. 대신 P0에서 층 R이 돈 세계 넷에서도 P1의 세 군을 돌려, 같은 정보 D에서 제품의 참고선과 나란히 놓은 표를 낸다. 통제 비교가 아니므로 등급을 주지 않고 「참고선」 표지를 단다. 구독 한도를 더 쓰지 않는다 | P1의 새 봉인 세계에서 제품을 다시 돌리려면 D-81의 하루 상한 안에서 작은 규모로 한다(구독 한도 소비) |
| 과제 때 최근 창을 남기는 변형(LD-4) | dev 탐색으로만 본다. 기제의 인과 시험은 가중치만이 통로인 조건이 가장 깨끗하다 | 봉인 판독의 보조 지표로 올리면 세션 수가 는다 |

### 12.2 기존 결정에 주는 영향

| 결정 | 이번 계획이 주는 영향 |
|---|---|
| D-01 P1의 기반 | 후보에 Granite-4.0-350M이 더해지고 선택 규칙(천장, 바닥, 학습 메모리(BS-3), gate 시간(BS-4)을 모두 통과한 가장 작은 모델. 장비 변경에 따른 BS-3·BS-4의 읽기는 §3.1)이 정해졌다. 기본은 135M이고 P0-T25의 결과로 정한다 |
| D-02 Titan-Llama 코드 | 조사 기록이 코드의 라이선스가 MIT임을 확인했다(hope-sleep-sources.md B5). 기본 구성에 NMM이 없으므로(D-85 (a)) NMM을 넣을 때만 다시 묻는다. HOPE와 Sleep은 공식 코드가 없어 논문 식에서 재구현한다 |
| D-03 P1의 구조 family | 시험 재료가 F1·F2 둘과 held-out F3을 쓰므로 「(a) 단독」 추천이 바뀐다. D-79 (b)의 조건이기도 하다(CP-6) |
| D-04 계산 장소 | 장비가 바뀌었다(USER 2026-12-08 「노트북 사용 금지」). 학습·평가·쓰기는 GPU 인스턴스, forward와 gate는 CPU 서버다(일의 배분: 감독 세션 결정(2026-12-23), PROPOSAL). 비용 상한은 승인 절차와 docs/15가 관리한다. 2026-12-03 어림(노트북 기준)의 상태: 노트북 GPU가 기본이고 클라우드는 1.7B 기반일 때만, 노트북 점유의 기준 어림 약 254시간(§10.1, 분량 칸 over2까지) |
| D-05 readout 통계 | 세계와 seed의 두 층 bootstrap, Holm, pilot 분산으로 세계 수를 정하는 식(data-spec.md 9.4)을 쓴다. seed 수도 봉인 전에 dev-B의 분산으로 정하고(최소 3) 봉인 뒤 늘리지 않는다. D-79 (b)를 고르면 세계 수와 seed가 늘 수 있다 |
| D-07 P1 sealed readout | (a)를 전제로 한다. 대상에 증명 판정(L1)이 더해졌다 |
| D-51 schema의 정의 | 가정 (i)을 「전 층 FFN down-proj의 rank 8 가지 변화량」으로 구체화했다. 활성 지지 집합을 함께 기록하고, 활성 한정 갱신은 SPK-1에서 비교한다. store의 단위는 context이고 판정의 정답 표지도 context 단위다(LD-21). 구조가 같은 context를 묶는 것은 v0 밖이다(§1.5) |
| D-52 TR-1A의 범위 | 가정 (a)를 쓰되 Transformer 쪽 주 비교는 같은 노출을 받은 출발점에서 시작한다(`ft-*-adapt`, LD-25). 기반에서 시작한 `ft-*`는 참고다 |
| D-55 P1의 기반 크기 | 가정 (a)를 쓰고 360M을 대안 순서로 둔다. spike는 135M과 360M에서 먼저 하고, 1.7B는 RSK-1이 둘 다에서 반증될 때만 사용자 결정으로 올린다 |
| D-57 되묻기 뒤 create | 가정 (a)를 쓰고, 새 항목을 만드는 계기에 「버퍼 m개」와 「투입 끝」(LD-5)을 더했다 |
| D-58 HOPE 이름의 기준 | 이 구성은 hope-sleep-sources.md B7-4의 규칙으로 「Hope-Attention형 + Sleep[KS 증류만]」이다. 선택지에 (d) 「군 이름은 유지하고 결과에는 이 엄격한 표기를 단다」를 더하자고 제안한다 |
| D-59 gate의 세 층 실현 | 가정 (a)를 유지하고 host gate는 CPU 서버 gate로 읽는다. GPU에 상주하는 schema의 측정은 GPU 인스턴스 run에서만 한다. 내리기를 실제로 일으키려고 상주 용량 규칙(LD-7)을 더했다 |
| D-60 되묻기 답의 대본 | 가정 (a)를 유지한다. MP-L1-7의 일부가 대본 답 세션을 쓴다 |
| D-61 `tf-sleep` | (b) P2를 유지한다. P1에서 Sleep의 기여는 `hope-nosleep`, `mel-nosleep`, `replay-only`가 가른다 |
| D-62 삭제 범위 | 가정 (a)를 유지한다. 철회 표시 규칙(LD-12)으로 단조 증가와 함께 지킨다 |
| D-77 P1 범위 | 검토 반영으로 P1이 커졌다(작업 약 446 ~ 462시간, 학습 군 arm 열넷). docs/09의 D-77에 선택지 (c)(P1을 MVP 구간 P1a와 증명 구간 P1b로 나눠 끝낸다)와 (d)(증명의 범위를 줄인다)가 더해졌고 추천은 (c)다. 지금 (c)를 추천안(PROPOSAL)으로 두고 진행 중이다. USER 2026-12-23 승인(§1.1)은 P1a 1단계 착수이고 (c)의 확정으로 읽지 않는다. P1-T26은 P2로 옮기기를 추천한다. 순서는 §9.2이고 2026-12-03 판과 다른 점은 다섯이다: (1) P1-T04를 첫 실측, 기반 확정, 실제 모듈을 붙인 재측정의 세 시점으로 나누고 P1-T27의 장난감 세계 부분을 첫 실측 뒤, 기반 확정 앞에 두었다. (2) P1-T28의 dev 반복용 몫과 그것이 기대는 P1-T01 ~ T03·T06을 생성기 dev 세계의 반복 앞으로 옮겼다. (3) P1-T10을 빠른 상태 몫(T08 뒤)과 store 몫(T19 뒤)으로 나눠 둘 다 P1a에 두었다. (4) 가장 얇은 경로에 source 삭제의 최소형, `fcl diff`, dev 표를 넣었다. (5) P1b에서 P1-T28과 P1-T21의 남은 부분은 본 학습과 arm 전부 앞, P1-T12의 남은 부분은 P1-T23(전부) 뒤다 |
| D-82 로컬 장비의 준비 | 노트북 부분은 없어졌다(USER 2026-12-08 「노트북 사용 금지」). host에는 가중치 없는 단위 시험용 CPU PyTorch만 둔다(USER 2026-12-23 승인) |

### 12.3 가정이 바뀌면 달라지는 곳

| 가정 | 바뀌면 이 문서에서 달라지는 곳 |
|---|---|
| D-48 (a) | §1.3, §2.1(TR-1을 주 판정으로 두는 읽기), P1-T26의 자리, §9.4 |
| D-51 (i) | §3.4 전체, §3.8, MP-L1-1 ~ MP-L1-3, SPK-1, SPK-3, §5.9의 store 크기, §5.4의 표지 단위(LD-21), §1.5 |
| D-52 (a) | §4.5, §4.6, §4.10의 출발점, MP-L2-5, EXP-11, P1-T24, RUN-10 |
| D-53 (a) | §7.7, MP-L2-9, 보고서의 e2e 열 |
| D-55 (a) | §3.1, §3.8, §7.1, §10 전체, D-04와 D-82의 무게 |
| D-56 | §5 전체, 주장의 세계와 칸, spike의 생성기 세계 |
| D-57 (a) | §3.5의 형성, MP-L1-7, EXP-6, UJ1 ⑨ |
| D-59 (a), D-60 (a), D-62 (a) | §3.4의 세 층, §8.1의 ⑨, §8.3의 ⑫ 검사 state, P1-T13 |
| D-79 (b) | §2.4, §6.5의 독립 검토, §9.4의 「절삭하지 않는 것」(등급 3의 대조)과 13번, CP-6, CP-7, CP-24 |
| D-83 (a) | §4.8, SPK-1, §4.5의 reformat 조건 |
| D-84 (a) | §3.6, CP-4, P1-T21, SPK-4의 탐색, MP-L1-9 |
| D-85 (a) | §3.2, §3.3, §3.8, SPK-6, OL-2, CP-1 |

## 13. 변경 기록

| 날짜 | 판 | 내용 | 근거 |
|---|---|---|---|
| 2026-12-03 | 새 문서 | P1의 상세 계획을 처음 썼다. 증명의 세 수준(L0, L1, L2)과 탐색 L3의 정의, 세 군의 구조, HOPE(Sleep) 군의 재구성(논문이 한 것과 이 계획의 해석을 나눔), 세 기제 v0와 Sleep v0, 학습 레시피, data, spike 일곱, 실험표, arm 표(새 arm 제안 셋, 정의 보완 둘), 환경 통제, 제품과 종료 gate, 작업 표(P1-T27 ~ T29를 더함), 계산과 시간, 위험, 결정 후보 D-79·D-83·D-84·D-85, docs/09 변경 제안 CP-1 ~ CP-18. 실행 묶음 표 [p1-exec-matrix.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/p1-exec-matrix.tsv)를 함께 만들었다 | USER 2026-12-03(U-T19)의 요청, 2026-12-03의 조사 기록 다섯([mechanisms.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/mechanisms.md), [hope-sleep-sources.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/hope-sleep-sources.md), [base-env-compute.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/base-env-compute.md), [data-spec.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/data-spec.md), [agent-backends.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/agent-backends.md)), 이 계획의 설계 결정 MD-1203-11 ~ MD-1203-18 |
| 2026-12-03 | 검토 반영 | 독립 기술 검토의 지적(반드시 고칠 것 4건, 고치는 편이 좋은 것 9건, 범위 밖 1건)을 반영했다. 같은 노출을 받은 Transformer 적응 arm과 TR-1A의 출발점, 학습한 군의 바닥 조건, 문자열 라우터 `mel-lexroute`와 단서가 어려운 칸, 정답 표지의 두 단위, system 1/2의 거꾸로·무작위 배정 대조와 「구성 확인만」의 분기, 총 용량 대조 `mel-nostore-cap`, seed 수를 봉인 전에 정하는 규칙, MP-L1-1의 한쪽 검정, MP-L1-2·MP-L1-6의 대조, 판정의 빠진 경우(LD-15, LD-17 ~ LD-20), 등급 3의 대조, 정보량 판독(MP-L2-12)과 손익 교차(MP-L2-9의 파생값), 시간의 재계산(노트북 기준 약 140 → 254시간, host 약 34 → 10시간, 작업 398 → 462시간), 절삭 순서의 arm 단위 재정리(이전 1·2·3·4·5·6·8·9·10·11 → 새 1·2·6·7·8·10·9·11·12·13, 이전 7은 없앰, 새 3·4·5·14). 새 번호: arm 아홉(`ctx-full-adapt`, `rag-adapt`, `ft-full-adapt`, `ft-lora-adapt`, `ft-replay-adapt`, `mel-lexroute`, `mel-nostore-cap`, `mel-revalloc`, `mel-randalloc`), MP-L2-10 ~ MP-L2-12, MP-L3-6, EXP-14, RUN-13 ~ RUN-15, RSK-14 ~ RSK-17, LD-17 ~ LD-25, CP-19 ~ CP-26, P1-T30. 실행 묶음 표도 함께 고쳤다 | 2026-12-03의 독립 기술 검토, USER 2026-12-02의 시험 1(「before deployment time」과 「inference time」의 비교) |
| 2026-12-03 | 검토 둘 반영 | 원문 충실도 검토와 문서 간 정합 검토(둘)의 지적을 반영했다. §1.5에 범위를 줄인 곳 둘(같은 기반의 agent 방식, 배포 전 학습 비교)을 더했다. 예산의 맞춤 축과 검사 축을 이름으로 나눴다. 등급 3 세 대조의 읽기를 출처에 맞추고 비교의 형식을 적었다(§2.4). 분량 칸의 기본 계획을 in·near·over2로 밝혔다. docs/09가 반영을 마친 뒤의 서술로 고쳤다. spike가 반증돼도 phase가 제품으로 끝나는 경로(§2.5), 가장 얇은 경로와 D-77의 관계(§8.3), 번호와 가리킴의 어긋남을 고쳤다 | [2026-12-03-p0-p1-plan.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan.md) §10 |
| 2026-12-23 | 장비와 순서 정리 | (1) 장비: USER 2026-12-08의 「runcrate, oci, blaze를 적극 활용. 노트북 사용 금지」에 따라 실제 가중치를 쓰는 실행을 GPU 인스턴스와 CPU 서버로 바꾸고 host에는 가중치 없는 단위 시험용 CPU PyTorch만 두게 했다(GPU 인스턴스와 CPU 서버의 일의 배분은 감독 세션 결정, PROPOSAL). 2026-12-03의 노트북 기준 어림과 「클라우드 비용 0」 가정은 지우지 않고 표시했다. (2) §3.1의 기반 선택 기준을 시험대의 기존 정의, 장비 변경에 따른 변경 제안, P1-T04의 확인 기준으로 나눴다. (3) P1a·P1b의 구조(D-77 (c), 진행 중인 추천안)와 P1-T27의 두 부분 순서를 §6.1, §9, §12.2에 반영했다. (4) §8.3의 가장 얇은 경로에 source 삭제의 최소형과 P1-T11·P1-T12의 최소 작업을 넣고 UJ1 ⑫의 검사 state를 적었다(PROPOSAL). 작업 번호와 시간의 합은 바꾸지 않았다. (5) P1-T10을 빠른 상태 몫(T08 뒤)과 store 몫(T19 뒤)으로 나눠 §6.1, §9.1, §9.2를 맞추고, 남은 부분의 순서(P1-T28, P1-T21은 본 학습과 arm 전부의 앞, P1-T12는 P1-T23 뒤)를 §9.1의 의존에 맞췄다. 새 번호: CP-27 ~ CP-30 | USER 2026-12-08, USER 2026-12-23 승인(P1a 1단계 착수와 host의 CPU PyTorch), 감독 세션 결정(2026-12-23, 일의 배분). 순서와 gate의 정리는 PROPOSAL. [22-p0-p1-contract.md](/home/jimmy/repos/full-continual-learning/docs/22-p0-p1-contract.md) |
| 2026-12-23 | 출처 정리와 SPK-1 등록 반영 | USER 2026-12-23의 원문 두 건과 승인된 네 항목(이 문서와 관계있는 것)을 §1.1에 적고, 네 항목 밖의 서술은 감독 세션 결정이나 PROPOSAL로 출처를 바로잡았다(§7 장비 표의 일의 배분, 앞 행의 근거 칸 포함). SPK-1의 사전 등록을 §2.5, §4.8, §6.2에 가리키고 §5.2의 일반 글 출처와 §10.1의 가장 민감한 가정의 장비를 고쳤으며, 작업 번호·작업 시간·CP·LD·D 번호는 바꾸지 않았다 | USER 2026-12-23 승인, 감독 세션 결정(2026-12-23), [criteria.md](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/criteria.md) |
| 2026-12-23 | 작업 순서와 P1a 종료 gate의 수리 | 의존과 순서가 맞지 않던 곳을 고쳤다(모두 PROPOSAL). (1) P1-T04의 산출물과 완료 판정을 세 시점(첫 실측, 기반 확정, 실제 모듈을 붙인 재측정)으로 나눠 §3.1 (다), §6.1, §6.2, §9.1, §9.2와 그 밖의 가리킴을 맞췄다. (2) P1-T28의 P1a 몫을 dev 반복용과 가장 얇은 경로용으로 나누고, dev 반복용 몫을 생성기 dev 세계의 반복 앞에 두었다. 생성기(P0-T26)가 주는 것과 P1-T28이 더하는 것을 §5.5에 나눠 적었다. (3) §8.3에 arm마다 도는 UJ1 단계의 표와 MP-L0 검사마다의 대상 arm 표를 두고 통과 조건이 그 표를 가리키게 했다. (4) source 철회의 검사를 재생과 견주는 필드, 보존을 따로 검사하는 필드, 견주지 않는 필드로 나눴다(§8.3, MP-L0-3, LD-12, P1-T13). (5) P1-T10의 두 몫이 산출물 전부임을 밝혀 P1b의 나머지를 없애고, Sleep 직전 state의 보존을 완료 판정에 넣었다. §6.1과 §9.2의 P1b 작업 목록을 같게 하고, P1-T21과 P1-T22의 경계는 P1b 상세 계획에서 정한다고 적었다. CP-30과 D-77 행을 지금의 순서로 고쳤다. 작업 번호와 수(30), 작업 시간의 합, CP·LD·D 번호는 바꾸지 않았다 | §9.1의 의존과 §9.2의 순서 대조, [22-p0-p1-contract.md](/home/jimmy/repos/full-continual-learning/docs/22-p0-p1-contract.md). 정리는 PROPOSAL |
| 2026-12-23 | 남은 기록의 정리와 넘길 가지가 없을 때의 경로 | §1.1의 진행안 항목 서술과 「1단계」의 뜻, §6.2의 가중치 다운로드·5배 주·SPK-1 사전 등록 요약, §1.2·§2.5·§4.8·§5·§8.3·§9.1의 서술을 지금의 등록과 나눔에 맞췄다. SPK-1의 dev 세계 반복에 쓰는 묶음의 재료(§5.5)와 SPK-1이 넘길 칸 없이 끝났을 때의 경로(§6.2, PROPOSAL)를 더했고 작업 번호·작업 시간·CP·LD·D 번호는 바꾸지 않았다 | [criteria.md](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/criteria.md), [toy_world_spec.md](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/toy_world_spec.md), [data-spec.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/data-spec.md). 감독 세션의 정리, PROPOSAL |
| 2026-12-23 | SPK-1 사전 등록의 세 번째 수리에 맞춤 | 실행 전에 고친 SPK-1 사전 등록(발산의 범위, 셈의 방법, 증강과 갱신 횟수, 단계 2의 시작 조건, 넘길 칸이 없는 경우)과 이 문서의 요약이 다른 말을 하지 않게 §2.5, §4.8, §5.5, §6.2, §9.1을 맞췄다. §6.2의 경로에는 OL-1 측정이 없을 때의 기본값과 두 후보가 아닌 기반의 새 등록(PROPOSAL)을 더했다. 작업 번호·작업 시간·CP·LD·D 번호는 바꾸지 않았다 | [criteria.md](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/criteria.md), [toy_world_spec.md](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/toy_world_spec.md). 감독 세션의 정리, PROPOSAL |
| 2026-12-23 | SPK-1 전체를 읽는 규칙과 원문 기록의 자리 | 실행 전에 고친 SPK-1 사전 등록에 §5.5와 §6.2를 맞췄다: rank·자리 칸의 시작 조건을 보는 때, 「판정 불가(base·ctx)」로 적고 돌리지 않는 칸, dev 되풀이의 대상과 이름 없는 바닥의 식, 다른 기반에서만 성공했을 때의 L1·L2. §1.1에 USER 2026-12-08과 2026-12-23의 원문이 있는 파일을 적었다. 작업 번호·작업 시간·CP·LD·D 번호는 바꾸지 않았다 | [criteria.md](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/criteria.md), [2026-12-08-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-08-discussion.md), [2026-12-23-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-23-discussion.md). 감독 세션의 정리, PROPOSAL |
| 2027-01-01 | 계약 코드와 시험 재료의 설계에 맞춤 | §1.7 용어와 혼동 금지 표. §2.2 L0 항목의 계약 위치. §3.3 `hope-nosleep` 재현 수준 태그. §3.5 단서 제거 조각의 문자열 라우팅과 대기 버퍼. §3.10 LD-12의 빠른 상태 재구성. §4.2 OL-1의 에피소드 창과 임시값. §5.3 OL-1 에피소드의 창 필드. §5.5 단서 제거 audit과 이웃 쌍·cue span·형성 대본. §6.2 SPK-2의 dev-A 선택과 dev-B 확인. §6.3 `hope-nosleep` 별도 투입. §6.4 arm 정의와 설정 계약. §6.6 세션 수와 질문 배수. §7.9 모델 기록과 자리 표지. §8.3 `hope-nosleep`의 실행 단계와 통과 조건. 작업 번호·작업 시간·CP·LD·D 번호는 바꾸지 않았다. 1.7절을 새로 뒀다 | 감독 세션 결정(2026-12-31), `fcl/model/contracts` |

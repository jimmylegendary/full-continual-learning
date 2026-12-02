# 2026-12-02 논의: Melete의 변할 수 없는 핵심

이 문서는 2026-12-02에 사용자가 입력한 진술의 원문과 이번 작업의 범위를 보존하는 기록이다. 형식은 [2026-11-18-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-11-18-discussion.md)와 [SYNC_POLICY.md](/home/jimmy/repos/full-continual-learning/SYNC_POLICY.md)를 따른다. 아래 블록은 문구를 그대로 옮겼다(「accomodation」 같은 철자도 고치지 않았다). 다른 세션의 메시지나 전체 대화 export가 아니다.

## 사용자 원문: Melete의 핵심, 두 track의 시험, 세 기제, HOPE 출발

```text
melete의 핵심 다시 짚어줄게
- schema based learning에 assimilation/accomodation방식으로 schema에 대한 사용과 update를 함
- 목표는 결국 inductive bias를 극대화 하여 평균추론함수로는 도달할 수 없는 극단의 방향,경험을 학습하여 einstein test와 같은 직관, 즉 매우 강한 주관인데 해당 주관이 inductive bias로 인과를 가지고 형성된 schema를 요구하는, 이런게 있으면 통과 될거라 생각하는 test의 통과를 목표로 한다
  - 더 쉬운 test로는
    - 결국 continual learning의 목표중 하나로 model의 지능, 지식의 효율적인, 비간섭적인 확장을 달성하기 위해서 정해진 분량의 정보를
      1. before deployment time(즉 pretraining, post training등의 시점에)에 해당 정보를 학습시 transformer, melete간 차이 확인
      2. inference time에 transformer는 주어진 정보를 a. 그대로 다 쓰기, b. compaction으로 쓰기, c. agent를 활용해 file, rag등으로 효율적으로 나눠서 쓰기로 분화해서 테스트하고 이때 몇번의 llm 호출, 매 호출 시 context length와 e2e time, total used token과 과제달성 정도를 측정하고 melete의 경우 주어진 정보를 시간축으로 그냥 계속 넣고 마지막 과제 정보를 요청시 과제달성 정도와 e2e time을 비교해서 측정함
    - 위와 같이 측정하는게 model 학습 자체의 한계를 확장가능한지 테스트 하는것이고 이게 더 쉽고 직관적인 테스트로 보임. 이거 이후에 inductive bias를 평가 가능한 einstein test나 그와 유사한 다른 테스트를 찾거나 만들어서 테스트하는 2 track이 필요함
- schema based learning을 melete에 적용하는 핵심 mechanism들로는
  1. schema store
    - model이 추론시 활성화되는 weight를 어떠한 방식으로 모아서 schema로 정의하고 서로 다른 schema가 시간축에 따라 단조 증가할텐데 이런 schema를 외부 dram으로 offloading하고 그걸 가져다 쓰는 방식
  2. context switch
    - 주어진 context에 따라 적합한 schema를 찾는 과정으로 a. 적합한 schema를 찾았고 schema에 추가제공할 정보가 없는 상황으로 동화 작용으로 추론, b. 적합한 schema를 찾았고 schema에 추가 제공할 정보가 있는 상황으로 조절 작용으로 schema를 online update, c. 적합한 schema를 찾지 못한 상황으로 AI가 스스로 잘 알지 못한다, 혹시 이런걸 말하는거냐(그래도 가장 유사한 schema를 기반으로 추론해서 질문)와 같이 AI가 주어진 문맥에 익숙해지고 학습할 기회를 user에게 요구하는 상황을 만들어 줄 수 있게 추론되면 될듯.
  3. system 1/2 통합 추론
    - system 1의 빠른 판단, system 2의 느리고 깊은 판단을 통합함. 이건 loop transformer(mixture of recursion), mixture of depth의 개념을 구현하는 것으로 출발 가능해 보임
    - 동화로 판단되면 loop이 적고, depth도 적고 하는 방식으로 빠른 판단이 될거고 조절이 그다음 빠른판단, schema matching이 실패한, 즉 schema formation이 필요한 상황은 가장 느린 판단이 될거야(이때 어떻게 판단하고 forward pass는 어떻게 하고 이런건 해보면서 결정해봐야함. 근간은 schema formation시 뇌과학이론들을 참고해볼 수 있을듯)

위의 내용들이 변할수 없는 핵심이야. 그런게 지금 니가 알고있는거랑 내가 얘기한거랑 일치, 포괄하는지 확인 및 update해봐
그리고 이런것들에 대한 시작은 hope(model needs sleep 포함)를 시작으로 hope에 이러한 mechanism을 적용하는 방식으로 시작해볼 수 있을거같아
```

출처: Claude Code 세션에서 사용자가 입력한 원문이다. ChatGPT의 hourly 「FCL 연구 기록 동기화」 작업이 읽을 수 있는 대화가 아니므로 이 내용은 이번 커밋으로만 저장소에 들어온다. 발화 시각은 확인하지 못했고 날짜(2026-12-02)는 작업 날짜다. 사용자 진술 목록의 번호는 U-T17([user-statements.md](/home/jimmy/repos/full-continual-learning/sources/user-statements.md))이다.

## 원문의 구성

사용자는 「위의 내용들이 변할수 없는 핵심」이라고 밝혔다. HOPE에서 시작하자는 마지막 문장은 그 선언 뒤에 덧붙인 제안이다.

| 원문 | 사용자가 말한 것 | 처리 |
|---|---|---|
| 학습 방식 | schema based learning에 assimilation / accommodation 방식으로 schema를 쓰고 update한다 | [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) CORE-1, 용어 정렬 §3 |
| 목표 | inductive bias를 극대화해 평균 추론 함수로는 도달할 수 없는 극단의 방향과 경험을 학습한다. Einstein test 같은 시험의 통과가 목표다. 원문은 그 시험을 「직관, 즉 매우 강한 주관인데 해당 주관이 inductive bias로 인과를 가지고 형성된 schema를 요구하는」 시험이라고 했다 | CORE-2. 헌장 [01-intent-and-charter.md](/home/jimmy/repos/full-continual-learning/docs/01-intent-and-charter.md) §2-1 |
| 더 쉬운 시험 | 정해진 분량의 정보로 (1) 배포 전 학습에서 Transformer와 Melete의 차이 (2) 추론 시점에서 Transformer의 세 방식(다 쓰기, compaction, agent로 file·RAG 등에 효율적으로 나눠 쓰기)과 Melete(시간축으로 계속 넣고 마지막에 과제)를 비교. 그 뒤 inductive bias 시험. 2 track | CORE-3, 시험 초안 §5 |
| 기제 1 schema store | 추론 때 활성화되는 weight를 모아 schema로 정의, 시간에 따라 단조 증가, 외부 DRAM으로 offload하고 가져다 쓴다 | CORE-4, §6.3·§6.5 |
| 기제 2 context switch | context에 맞는 schema를 찾는다. 찾았으면 동화 또는 조절(online update), 못 찾으면 모른다고 밝히고 가장 비슷한 schema로 추론해 되묻고 학습 기회를 요구한다 | CORE-5, §6.4 |
| 기제 3 system 1/2 통합 추론 | loop transformer(mixture of recursion)와 mixture of depth에서 출발. 동화가 가장 빠르고 조절이 그다음, schema formation이 가장 느리다 | CORE-6 |
| 출발점 | HOPE(「model needs sleep」 포함)에서 시작해 HOPE에 위 기제를 적용 | 재편안 §7, 결정 D-50·D-54 |

## 사용자 원문: 결정 (같은 날 뒤이은 메시지)

assistant가 대조 결과를 보고하면서 다섯 가지를 물었고, 사용자가 아래와 같이 답했다. 번호는 그 다섯 질문의 번호다.

```text
1,2,3 추천대로 동의
4. 그 주관이 인과를 가지고 형성된 schema를 시험이 요구한다.
5. 절대경로 유지
```

| 번호 | assistant가 물은 것 | 사용자의 답 | 반영 |
|---|---|---|---|
| 1 | 로드맵을 핵심에 맞춘 재편안으로 다시 쓸지(D-54). 추천: 다시 쓴다 | 추천대로 동의 | D-54 (a) 결정. 로드맵, 계산 계획, 논문 계획을 다시 쓴다 |
| 2 | 무학습 단계 P0(NP)의 역할(D-49). 추천: 추론 시점 비교의 시험대와 Transformer 방식 대조군(다 쓰기, compaction, agent)을 완성하는 단계로 다시 정의 | 추천대로 동의 | D-49 (a) 결정 |
| 3 | 「HOPE에서 시작」의 뜻(D-50). 추천: pretrained 소형 모델에 HOPE 기제와 Sleep을 얹는다 | 추천대로 동의 | D-50 (a) 결정. 처음부터 학습하는 방식은 배포 전 비교에 필요한 범위만 |
| 4 | 목표 문장 「해당 주관이 … schema를 요구하는」의 읽기 둘 가운데 어느 쪽인지 | 「그 주관이 인과를 가지고 형성된 schema를 시험이 요구한다」 | [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) CORE-2의 읽기 확정 |
| 5 | 저장소의 로컬 링크를 절대 경로로 둘지 상대 경로로 둘지 | 절대경로 유지 | 저장소 전체의 로컬 링크를 절대 경로로 되돌리고 [SYNC_POLICY.md](/home/jimmy/repos/full-continual-learning/SYNC_POLICY.md)에 규칙을 적었다 |

4번 질문에는 둘째 물음(찾지 못했을 때 되묻고 학습 기회를 얻은 뒤 새 schema를 만드는 순서로 이어도 되는지)이 함께 있었다. 사용자의 답은 첫째 물음에 대한 것이고 둘째 물음에는 답이 없다. 그 순서는 계속 assistant의 제안(PROPOSAL)이다. 사용자 진술 목록의 번호는 U-T18이다.

## 해석과 한계

- 사용자가 말한 것은 원문의 문장이다. 그 내용을 항목으로 나누고 번호(CORE-1 ~ CORE-6)를 붙인 것, track 이름(TR-1, TR-2), 세 경우와 경로·판정의 대응, 되묻기 뒤에 create로 잇는 순서, schema를 weight로 정의하는 후보, 로드맵 재편안은 모두 assistant의 **PROPOSAL**이다.
- 목표 문장의 「해당 주관이 … schema를 요구하는」은 두 가지로 읽혔다(그 주관이 그런 schema를 요구한다 / 그 주관이 인과를 가지고 형성된 schema를 시험이 요구한다). 사용자가 같은 날 둘째 읽기라고 답했다(위 「결정」 블록).
- 원문의 「accomodation」은 accommodation(조절)으로 읽었다. 「model needs sleep」은 저장소 catalog의 A03(「Language Models Need Sleep: Learning to Self-Modify and Consolidate Memories」)으로 읽었다. 둘 다 사용자 확인을 받지 않았다.
- 사용자는 2026-11-22에 Ali의 지적과 A/B/C 실험을 따로 남겼다([2026-11-22-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-11-22-discussion.md)). 이번 진술의 「더 쉬운 시험」은 그때의 A Basic과, inductive bias 시험은 C Bias와 같은 질문으로 읽었다. B Schema는 이번 원문에 나오지 않는다.
- 이번 작업은 설계 문서의 대조와 수정이다. 구현, 학습, 실험, 비용 지출은 없다.

## 대응 문서

| 문서 | 이번에 한 일 |
|---|---|
| [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) | 핵심 항목, 용어 정렬, 정합 대조표, 두 track의 시험 초안, HOPE 위의 구현 대응, 로드맵 재편안, 결정 D-48~D-54 |
| [2026-12-02-core-conformance.md](/home/jimmy/repos/full-continual-learning/research/2026-12-02-core-conformance.md) | 대조 방법, 본 범위, 고친 곳의 목록, 검증 |
| 헌장, 아키텍처, 평가, 로드맵, 계산 계획, 청사진, 아인슈타인 테스트, POC, 논문 계획 | 「2026-12-02」 표기의 보충과 이름 수정. 목록은 위 대조 기록에 있다 |
